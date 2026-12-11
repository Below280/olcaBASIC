"""
Interpreter for olcaBASIC.

Walks the AST and dispatches each statement to the bridge
(for openLCA operations) or handles it locally (variables,
control flow, output).
"""

import dataclasses
import os
import re
import math
import time as _time
from typing import Any, Dict, List, Optional
import olca_schema as o

from .ast_nodes import *
from . import maths
from .runtime import Runtime
from .bridge import LCABridge
from .output import OutputSink, PrintSink, NoInteraction
from .parser import parse, parse_line, ParseError
from .background import (REFUSAL_HINT as BACKGROUND_HINT,
                         is_background_folder, in_folder)
from .errors import BasicError, explain_connection, split_hint
from .enforce import EnforcementMixin
from .enforce_model import ModelRulesMixin
from .interp_results import ResultsInterpMixin
from .interp_entities import EntitiesInterpMixin
from .interp_fields import FieldsInterpMixin
from .interp_exists import ExistsMixin, RebuildAs, UseExisting
from .formatting_reports import (format_audit, format_extract,
                                 format_process_quality, format_system_links,
                                 format_validation)
from .workflows.epd import (
    EpdWorkflow, TAG_PREFIX, LOCATION_SWITCH, provenance_tags,
    provenance_documentation, tag_value,
)
from .workflows import en15804
from .workflows.epd_toolkit import rating_tags
from .engine.compare import MAX_DIFFERENCES
from .formatting import (
    format_impacts, format_scenarios, format_sensitivity,
    format_processes, format_methods, format_systems,
    format_process_details, format_database_info, format_params,
    format_generic, format_chemical, format_flows, format_table, format_tree, results_to_csv,
    format_dq_systems, exchange_amount, param_values_of, format_flow_details,
    process_extras_summary,
)


# Commands about the program in memory: running them does not add to it.
PROGRAM_COMMANDS = (SaveProgramStmt, HelpStmt, LoadStmt, ListStmt,
                    RunMemoryStmt)


def source_that_ran(source: str, statements: list, ran: set,
                    stopped_at: int = 0) -> str:
    """The lines of a program whose top-level statements in `ran` ran
    without an error, for SAVE PROGRAM. A program that failed partway
    may have changed the database before the error; leaving it all out
    made the saved file rebuild the model as it was before (0.6.2). A
    statement that failed is left out, with a REM saying where."""
    lines = source.splitlines()
    tops = [st for st in statements if st is not None]
    if not any(i in ran and not isinstance(st, PROGRAM_COMMANDS)
               for i, st in enumerate(tops)):
        return ""
    kept = []
    for i, st in enumerate(tops):
        start = (st.line - 1) if i else 0
        end = (tops[i + 1].line - 1) if i + 1 < len(tops) else len(lines)
        if i in ran:
            kept.extend(lines[start:end])
        elif stopped_at and st.line == stopped_at:
            kept.append(f"REM SAVE PROGRAM: line {stopped_at} gave an error "
                        f"here, so it and the lines after it are left out.")
            break
        else:
            kept.append(f"REM SAVE PROGRAM: a line here gave an error and "
                        f"is left out.")
    return "\n".join(kept) + "\n"

# A flow named by its UUID in place of its name (USE FLOW "uuid").
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{12}$")

# Category prefixes used to find elementary flows. Matched
# case-insensitively as a prefix, so "Elementary flows/resource"
# covers in ground, in water, in air, land and biotic.
# Databases name compartments differently: ecoinvent-style trees
# use "Emission to air", FLCAC/FEDEFL uses "emission/air" and calls
# soil "ground". Each direction lists every known form.
COMPARTMENT_CATEGORIES = {
    "AIR": ["Elementary flows/emission to air",
            "Elementary flows/emission/air"],
    "WATER": ["Elementary flows/emission to water",
              "Elementary flows/emission/water"],
    "SOIL": ["Elementary flows/emission to soil",
             "Elementary flows/emission/soil",
             "Elementary flows/emission/ground"],
    "NATURE": ["Elementary flows/resource"],
}


def _fmt_num(v):
    """Print whole-number floats without a trailing .0"""
    if isinstance(v, float):
        if v.is_integer() and abs(v) < 1e15:
            return str(int(v))
        return format(v, ".12g")   # 800.1, not 800.0999999999999
    return str(v)


class _QuietSink(OutputSink):
    """Swallows output during a look-up-only pass, keeping the line."""

    def __init__(self, real: OutputSink):
        self.real = real
        self.line = real.line
        self.interactive = real.interactive

    def write(self, text: str = "") -> None:
        pass

    def ask(self, prompt: str) -> str:
        return self.real.ask(prompt)


_ENTITY_HANDLERS = {
    "EpdSensitivityStmt": "_exec_epd_sensitivity",
    "EpdDocumentStmt": "_exec_epd_document",
    "EntityFindStmt": "_exec_entity_find",
    "EntityShowStmt": "_exec_entity_show",
    "EntityDeleteStmt": "_exec_entity_delete",
    "EntityMoveStmt": "_exec_entity_move",
    "EntityExportStmt": "_exec_entity_export",
    "MakeEntityStmt": "_exec_make_entity", "MethodStmt": "_exec_method",
    "ProjectStmt": "_exec_project",
    "CalculateProjectStmt": "_exec_calculate_project",
    "SaveResultAsStmt": "_exec_save_result_as",
    "ShutdownStmt": "_exec_shutdown",
    "CopyStmt": "_exec_copy", "RenameStmt": "_exec_rename",
    "ImportStmt": "_exec_import",
    "SetIfExistsStmt": "_exec_set_if_exists",
}

_ENTITY_COMMANDS = {
    "EpdSensitivityStmt": "EPD SENSITIVITY",
    "EpdDocumentStmt": "EPD DOCUMENT",
    "EntityFindStmt": "FIND", "EntityShowStmt": "SHOW",
    "EntityDeleteStmt": "DELETE", "EntityMoveStmt": "MOVE",
    "EntityExportStmt": "EXPORT", "MakeEntityStmt": "MAKE",
    "MethodStmt": "MAKE METHOD", "ProjectStmt": "MAKE PROJECT",
    "CalculateProjectStmt": "CALCULATE PROJECT",
    "SaveResultAsStmt": "STORE RESULT", "ShutdownStmt": "SHUTDOWN SERVER",
}


def _command_word(stmt) -> str:
    """CalculateStmt -> CALCULATE, RunScenariosStmt -> RUN SCENARIOS."""
    name = type(stmt).__name__
    if name in _ENTITY_COMMANDS:
        word = _ENTITY_COMMANDS[name]
        if name == "MakeEntityStmt":
            word = (f"{'EDIT' if stmt.editing else 'MAKE'} "
                    f"{stmt.entity_type}")
        elif name == "MethodStmt" and stmt.editing:
            word = "EDIT METHOD"
        return word
    for suffix in ("Stmt", "Def"):
        if name.endswith(suffix):
            name = name[:-len(suffix)]
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).upper()


# A loop that runs more often than this is stopped: in a Session (the
# MCP) nothing else can run until it ends.
LOOP_LIMIT = 1_000_000
# Where a program builds when it sets no folder (0.5.2)
DEFAULT_FOLDER = "00: Default folder"
# The statements that make something in openLCA: the first of them in a
# program that set no folder puts it in DEFAULT_FOLDER
_MAKES_SOMETHING = (ProcessStmt, FlowStmt, BridgeStmt, SystemStmt,
                    MakeEntityStmt, CopyStmt)

# Folders whose names start with this are the user's own: their
# processes link to each other directly, with no bridge (0.5.2)
OWN_PREFIX = "00:"

# Statements that write nothing of their own, so a line left open by
# PRINT ...; stays open across them (a loop that prints along one line).
_KEEPS_PRINT_OPEN = (PrintExprStmt, PrintStmt, LetStmt, CommentStmt,
                     IfStmt, ForStmt, ForEachStmt, WhileStmt, SubDef,
                     SubCall, FunctionDef)


def read_program_file(path: str, what: str = "Include file") -> str:
    """The text of a program file: UTF-8 (with or without a byte order
    mark), or, failing that, the Windows code page Notepad used to save
    in. A missing file, a folder or an unreadable file is a plain
    error."""
    if os.path.isdir(path):
        raise BasicError(f"'{path}' is a folder, not a program file.")
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        raise BasicError(f"{what} not found: {path}")
    except OSError as e:
        raise BasicError(f"Could not read '{path}': {e.strerror or e}.")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise BasicError(f"'{path}' is not a text file olcaBASIC can read.")


def _arity(kind: str, name: str, params, args, line: int = 0):
    if len(args) != len(params):
        want = ", ".join(params) or "nothing"
        raise BasicError(
            f"{kind} {name} takes {len(params)} value"
            f"{'s' if len(params) != 1 else ''} ({want}), and was given "
            f"{len(args)}.", line)


def _kind(value) -> str:
    if isinstance(value, bool):
        return "a true/false value"
    if isinstance(value, (int, float)):
        return f"the number {value:g}"
    if isinstance(value, str):
        return f"the text \"{value[:30]}\""
    return f"'{value}'"


def _val(text):
    """VAL("12.5") is 12.5. Text that is not a number is an error."""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return float(text)
    try:
        return float(str(text).strip())
    except ValueError:
        raise ValueError("the text is not a number")


# how many values each of olcaBASIC's own functions takes: (fewest,
# most); None is no limit. openLCA's functions are in maths.FUNCTIONS.
BUILTIN_ARITY = {
    "LEN": (1, 1), "VAL": (1, 1), "LEFT$": (2, 2), "RIGHT$": (2, 2),
    "MID$": (2, 3), "INSTR": (2, 2), "SGN": (1, 1), "STR$": (1, 1),
    "RESULT": (1, 2),
    "TRIM$": (1, 1), "UCASE$": (1, 1), "LCASE$": (1, 1),
}
BUILTIN_ARITY.update({k: (v[1], v[2]) for k, v in maths.FUNCTIONS.items()})


def _formula_number(value) -> str:
    """A number as it is written in an openLCA formula: 3, not 3.0."""
    value = float(value)
    if value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return repr(value)


def _count(n, what: str = "a count") -> int:
    if isinstance(n, str):
        raise ValueError(f"{what} is a number, not text")
    if n < 0:
        raise ValueError(f"{what} cannot be below 0")
    return int(n)


def _start(n) -> int:
    if isinstance(n, str):
        raise ValueError("the start is a number, not text")
    if n < 1:
        raise ValueError("the start is 1 or more (the first character)")
    return int(n)


def _why(e: Exception) -> str:
    text = str(e)
    if "must be real number" in text or "not supported between" in text \
            or "unsupported operand" in text:
        return "it needs a number"
    return {"math domain error": "outside the range the function takes",
            "math range error": "the result is too large"}.get(text, text)


class Interpreter(ResultsInterpMixin, FieldsInterpMixin, EntitiesInterpMixin,
                  ExistsMixin, ModelRulesMixin, EnforcementMixin):
    """Executes olcaBASIC AST nodes."""

    def __init__(self, bridge: Optional[LCABridge] = None,
                 out: Optional[OutputSink] = None,
                 runtime: Optional[Runtime] = None):
        self.bridge = bridge
        self.deadline: Optional[float] = None    # time.monotonic() value
        self.time_limit: Optional[float] = None  # seconds, for the message
        self.runtime = runtime or Runtime()
        self.out = out or PrintSink()      # where output goes
        self._stop_requested = False
        # True for a program run from a file (python -m olcabasic run):
        # INPUT takes its DEFAULT instead of waiting for the keyboard
        self.unattended = False
        # python -m olcabasic run --if-exists (0.5.2)
        self.if_exists_default = ""
        self._line = 0                     # line being executed
        self._command = ""                 # command word of that line
        self._print_open = ""              # a line PRINT ...; left open

        # Register built-in math functions
        # openLCA's functions, with openLCA's meanings (maths.py)
        self._builtins = {k: v[3] for k, v in maths.FUNCTIONS.items()}
        self._builtins.update({
            "LEN": len,
            "VAL": _val,
            "LEFT$": lambda s, n: str(s)[:_count(n)],
            "RIGHT$": lambda s, n: str(s)[-_count(n):] if _count(n) else "",
            "MID$": lambda s, start, n=None: (
                str(s)[_start(start) - 1:]
                if n is None else
                str(s)[_start(start) - 1:_start(start) - 1 + _count(n)]),
            "INSTR": lambda s, find: str(s).find(str(find)) + 1,
            "SGN": lambda x: (x > 0) - (x < 0),
            "STR$": lambda v: _fmt_num(v) if isinstance(v, float) else str(v),
            "TRIM$": str.strip,
            "UCASE$": str.upper,
            "LCASE$": str.lower,
        })

    # ── Program execution ────────────────────────────────

    def run_program(self, source: str, filename: str = ""):
        """Parse and execute a complete program."""
        # Handle INCLUDE before parsing
        source = self._process_includes(source, filename)

        try:
            statements = parse(source)
        except ParseError as e:
            self.out.write(f"Parse error: {e}")
            return False     # so a program run from a file exits with 1

        self._stop_requested = False
        try:
            self._execute_block(statements)
            self._flush_print()
        finally:
            # the end of a RUN: nothing is left open in openLCA
            self.close_results()

    # ── Output helpers ───────────────────────────────────

    def _emit(self, call: str, result):
        """Hand a structured engine result to the sink (Session.run
        returns these as RunResult.data). Failures are reported as
        errors, not as data."""
        if isinstance(result, dict) and "error" in result:
            return
        self.out.data(self._command, call, result)

    def _ask(self, prompt: str, line: int = 0, hint: str = "",
             rule: str = "") -> str:
        """Ask the person at the terminal. In a Session nobody is
        there, so the program has to say what it wants instead."""
        try:
            return self.out.ask(prompt)
        except NoInteraction:
            raise BasicError(
                "This needs an answer from the keyboard "
                f"({prompt.strip()}), and nobody is there to give one "
                "when a program runs through a Session.",
                line, hint=hint or "Run it in the olcaBASIC terminal, or "
                                   "give the value in the program.",
                rule=rule)

    def run_line(self, text: str) -> bool:
        """Execute a single line (REPL mode). Returns False to quit."""
        text = text.strip()
        if not text:
            return True

        # Quick check for EXIT/QUIT
        if text.upper() in ("EXIT", "QUIT"):
            return False

        try:
            statements = parse(text)
        except ParseError as e:
            self.out.write(f"  Error: {e}")
            return True

        ran = set()
        tops = [st for st in statements if st is not None]
        for i, stmt in enumerate(tops):
            if isinstance(stmt, ExitStmt):
                return False
            try:
                self._execute(stmt)
                ran.add(i)
            except BasicError as e:
                self.out.write(f"  Error: {e}")
            except RuntimeError as e:
                self.out.write(f"  Error: {e}")
            except Exception as e:
                message, hint = explain_connection(str(e))
                self.out.write(f"  Error: {' '.join(p for p in (message, hint) if p)}")
        self._flush_print()
        if len(ran) == len(tops):
            if not all(isinstance(st, PROGRAM_COMMANDS) for st in tops):
                self.runtime.program_history.append(text)
        else:
            kept = source_that_ran(text, tops, ran)
            if kept:
                self.runtime.program_history.append(kept)

        return True

    # ── Include processing ───────────────────────────────

    def _process_includes(self, source: str, base_path: str,
                          _seen=None) -> str:
        """Process INCLUDE directives (textual inclusion)."""
        seen = set(_seen or ())
        if base_path:
            seen.add(os.path.abspath(base_path))
        lines = source.split("\n")
        result = []
        base_dir = os.path.dirname(os.path.abspath(base_path)) if base_path else "."

        for line in lines:
            stripped = line.strip().upper()
            if re.match(r"INCLUDE\b", stripped):
                # Extract filename
                parts = line.strip().split('"')
                if len(parts) >= 2:
                    inc_file = parts[1]
                    if not inc_file.strip():
                        raise BasicError("INCLUDE needs a file name.",
                                         hint='For example: INCLUDE '
                                              '"bridges.baslca"')
                    inc_path = os.path.join(base_dir, inc_file)
                    if os.path.abspath(inc_path) in seen:
                        raise BasicError(
                            f"INCLUDE loop: {inc_file} includes itself")
                    inc_source = read_program_file(inc_path)
                    # Recursive includes
                    inc_source = self._process_includes(
                        inc_source, inc_path, seen)
                    result.append(inc_source)
                    continue
            result.append(line)

        return "\n".join(result)

    # ── Block execution ──────────────────────────────────

    def _execute_block(self, statements: List[Statement]):
        """Execute a list of statements in order."""
        for stmt in statements:
            if self._stop_requested:
                break
            if stmt is None:
                continue
            self._execute(stmt)

    # ── Statement dispatch ───────────────────────────────

    def _execute(self, stmt: Statement):
        """Execute a single statement. An error raised without a line
        number (from deep inside an expression, say) gets the line of
        the statement, or of the line inside a block, being run."""
        if self.deadline is not None and _time.monotonic() > self.deadline:
            raise BasicError(
                f"The program has run past its time limit of "
                f"{self.time_limit:g} seconds, so it was stopped before "
                f"this line.", stmt.line,
                hint="Run it in smaller parts. The limit is set by "
                     "whoever started olcaBASIC (for the MCP: "
                     "OLCA_MCP_RUN_TIMEOUT).")
        outer = (self._line, self._command)
        self._line = stmt.line or self._line
        self._command = _command_word(stmt)
        self.out.line = self._line
        if isinstance(stmt, _MAKES_SOMETHING):
            self._default_build_folder(stmt)
        if self._print_open and not isinstance(stmt, _KEEPS_PRINT_OPEN):
            self._flush_print()
        try:
            self._dispatch(stmt)
        except BasicError as e:
            self._flush_print()
            if not e.line and self._line:
                raise e.at(self._line) from None
            raise
        except BaseException:
            self._flush_print()
            raise
        finally:
            self._line, self._command = outer
            self.out.line = self._line

    def _at(self, line: int):
        """Note the line being worked on inside a block."""
        if line:
            self._line = line
            self.out.line = line

    def _dispatch(self, stmt: Statement):
        if isinstance(stmt, CommentStmt):
            return

        handler = _ENTITY_HANDLERS.get(type(stmt).__name__)
        if handler:
            return getattr(self, handler)(stmt)

        elif isinstance(stmt, LetStmt):
            self._exec_let(stmt)

        elif isinstance(stmt, PrintStmt):
            self._exec_print(stmt)

        elif isinstance(stmt, PrintResultsStmt):
            self._exec_print_results()

        elif isinstance(stmt, BelowStmt):
            self.out.write("  280")

        elif isinstance(stmt, PrintExprStmt):
            self._print_items([self._eval(stmt.expr)], [], False)

        elif isinstance(stmt, DataStmt):
            self._exec_data(stmt)

        elif isinstance(stmt, InputStmt):
            self._exec_input(stmt)

        elif isinstance(stmt, FlowStmt):
            self._exec_flow(stmt)

        elif isinstance(stmt, BridgeStmt):
            self._exec_bridge(stmt)

        elif isinstance(stmt, ProcessStmt):
            self._exec_process(stmt)

        elif isinstance(stmt, SystemStmt):
            self._exec_system(stmt)

        elif isinstance(stmt, CalculateStmt):
            self._exec_calculate(stmt)

        elif isinstance(stmt, ResultQueryStmt):
            self._exec_result_query(stmt)

        elif isinstance(stmt, CloseResultStmt):
            self._exec_close_result(stmt)



        elif isinstance(stmt, MonteCarloStmt):
            self._exec_montecarlo(stmt)

        elif isinstance(stmt, ScenarioStmt):
            self._exec_scenario(stmt)

        elif isinstance(stmt, RunScenariosStmt):
            self._exec_run_scenarios(stmt)

        elif isinstance(stmt, SensitivityStmt):
            self._exec_sensitivity(stmt)

        elif isinstance(stmt, ValidateStmt):
            self._exec_validate(stmt)


        elif isinstance(stmt, ExtractStmt):
            self._exec_extract(stmt)

        elif isinstance(stmt, AuditStmt):
            self._exec_audit(stmt)

        elif isinstance(stmt, SaveResultsStmt):
            self._exec_save_results(stmt)

        elif isinstance(stmt, DeleteStmt):
            self._exec_delete(stmt)

        elif isinstance(stmt, FindStmt):
            self._exec_find(stmt)

        elif isinstance(stmt, IfStmt):
            self._exec_if(stmt)

        elif isinstance(stmt, ForStmt):
            self._exec_for(stmt)

        elif isinstance(stmt, ForEachStmt):
            self._exec_for_each(stmt)

        elif isinstance(stmt, WhileStmt):
            self._exec_while(stmt)

        elif isinstance(stmt, SubDef):
            self.runtime.subs[stmt.name] = stmt

        elif isinstance(stmt, FunctionDef):
            self.runtime.functions[stmt.name] = stmt

        elif isinstance(stmt, SubCall):
            self._exec_sub_call(stmt)

        elif isinstance(stmt, RunFileStmt):
            self._exec_run_file(stmt)

        elif isinstance(stmt, LoadStmt):
            self._exec_load(stmt)

        elif isinstance(stmt, ListStmt):
            self._exec_list(stmt)

        elif isinstance(stmt, RunMemoryStmt):
            self._exec_run_memory(stmt)

        elif isinstance(stmt, EditProcessStmt):
            self._exec_edit_process(stmt)

        elif isinstance(stmt, EditFlowStmt):
            self._exec_edit_flow(stmt)

        elif isinstance(stmt, EditSystemStmt):
            self._exec_edit_system(stmt)

        elif isinstance(stmt, UpdateParamStmt):
            self._exec_update_param(stmt)

        elif isinstance(stmt, ShowStmt):
            self._exec_show(stmt)

        elif isinstance(stmt, LinkStmt):
            self._exec_link(stmt)

        elif isinstance(stmt, NavigateStmt):
            self._exec_navigate(stmt)


        elif isinstance(stmt, MoveStmt):
            self._exec_move(stmt)

        elif isinstance(stmt, ConfirmDeleteStmt):
            self.runtime.confirm_delete = stmt.enabled

        elif isinstance(stmt, SetFolderStmt):
            folder = "/".join(
                part.strip()
                for part in self._eval_str(stmt.folder).strip().strip(
                    "/").split("/"))
            if any(not part for part in folder.split("/")) and folder:
                raise BasicError(f"'{folder}' has an empty folder name in "
                                 f"it.", stmt.line,
                                 hint="Folders are separated by one /.")
            self._refuse_background_folder(
                folder, f"SET {stmt.target or 'PROCESS'} FOLDER", stmt.line)
            if not folder.strip().strip("/"):
                raise BasicError(
                    f"SET {stmt.target or 'PROCESS'} FOLDER needs a folder "
                    f"name.", stmt.line,
                    hint='For example: SET PROCESS FOLDER "00: My model"')
            if stmt.target == "FLOW":
                self.runtime.flow_folder = folder
                self.out.write(f"  Flow folder set: {folder}")
            else:
                self.runtime.previous_folder = self.runtime.process_folder
                self.runtime.process_folder = folder
                self.out.write(f"  Process folder set: {folder}")

        elif isinstance(stmt, HelpStmt):
            self._exec_help(stmt)

        elif isinstance(stmt, CatStmt):
            self._exec_cat(stmt)

        elif isinstance(stmt, DirStmt):
            self._exec_dir_nav(stmt)

        elif isinstance(stmt, CdStmt):
            self._exec_dir_nav(stmt)  # undocumented alias

        elif isinstance(stmt, PwdStmt):
            mode = self.runtime.navigation_mode
            here = self.runtime.nav_folders.get(mode, "") or "(root)"
            # with none set, MAKE builds in '00: Default folder' (0.5.2)
            unset = f"{DEFAULT_FOLDER} (none set)"
            pf = self.runtime.process_folder or unset
            ff = (self.runtime.flow_folder
                  or (f"{self.runtime.process_folder} (the process folder)"
                      if self.runtime.process_folder else unset))
            self.out.write(f"  Browsing:         [{mode.title()}] {here}")
            self.out.write(f"  Build processes:  {pf}")
            self.out.write(f"  Build flows:      {ff}")

        elif isinstance(stmt, UpStmt):
            self._exec_up()

        elif isinstance(stmt, BackStmt):
            self._exec_back()

        elif isinstance(stmt, CdirStmt):
            self._exec_cdir(stmt)

        elif isinstance(stmt, MkdirStmt):
            self._exec_mkdir(stmt)

        elif isinstance(stmt, SaveProgramStmt):
            self._exec_save_program(stmt)

        elif isinstance(stmt, EpdStmt):
            EpdWorkflow.define(self, stmt)

        elif isinstance(stmt, ModuleStmt):
            self._require_bridge(stmt.line)
            self._require_epd(stmt.line, f"MODULE {stmt.code}").run_module(stmt)

        elif isinstance(stmt, EpdCommandStmt):
            self._exec_epd_command(stmt)

        elif isinstance(stmt, NewFromTemplateStmt):
            self._exec_new_from_template(stmt)

        elif isinstance(stmt, ParameteriseStmt):
            self._exec_parameterise(stmt)

        elif isinstance(stmt, ClearStmt):
            self.out.clear_screen()

        elif isinstance(stmt, RefreshStmt):
            if self.bridge:
                self.bridge.refresh_caches()
                self.out.write("  Caches cleared.")

    # ── Expression evaluation ────────────────────────────

    def _eval(self, expr: Expr) -> Any:
        """Evaluate an expression and return its value."""
        if expr is None:
            return None

        if isinstance(expr, NumberLiteral):
            return expr.value

        if isinstance(expr, StringLiteral):
            return expr.value

        if isinstance(expr, Identifier):
            name = expr.name
            if self.runtime.has_var(name):
                return self.runtime.get_var(name)
            # An undefined name used to evaluate to its own text,
            # which turned typos into strings. Refuse it instead.
            if name.upper() in ("PI", "E"):
                raise BasicError(
                    f"'{name}' is not a defined variable.",
                    hint=f"pi and e are written {name.upper()}(), as in "
                         f"openLCA, where a bare {name.lower()} is a "
                         f"parameter name.")
            raise BasicError(
                f"'{name}' is not a defined variable. If you meant "
                f"a name, put it in quotes: \"{name}\"")

        if isinstance(expr, BinOp):
            left = self._eval(expr.left)
            right = self._eval(expr.right)
            try:
                if expr.op == "+":
                    value = left + right
                elif expr.op == "-":
                    value = left - right
                elif expr.op == "*":
                    value = left * right
                elif expr.op == "/":
                    if right == 0:
                        raise BasicError("Division by zero", 0)
                    value = left / right
                elif expr.op == "^":
                    value = left ** right
                elif expr.op == "DIV":
                    value = maths.int_divide(left, right)
                elif expr.op == "MOD":
                    value = maths.modulo(left, right)
                else:
                    value = None
            except ZeroDivisionError:
                raise BasicError("Division by zero", 0)
            except (TypeError, ValueError):
                raise BasicError(
                    f"'{expr.op}' cannot work on {_kind(left)} and "
                    f"{_kind(right)}.", 0,
                    hint="Text joins with +; arithmetic needs numbers. "
                         "VAL(\"3\") turns text into a number.")
            except OverflowError:
                raise BasicError("The result is too large for a number.", 0)
            if isinstance(value, complex):
                raise BasicError(
                    f"{left} ^ {right} has no real value.", 0)
            if isinstance(value, float) and not math.isfinite(value):
                raise BasicError("The result is too large for a number.", 0)
            if value is not None:
                return value

        if isinstance(expr, UnaryOp):
            val = self._eval(expr.operand)
            if expr.op == "-":
                return -val
            if expr.op == "NOT":
                return 0.0 if val else 1.0

        if isinstance(expr, StringConcat):
            left = str(self._eval(expr.left))
            right = str(self._eval(expr.right))
            return left + right

        if isinstance(expr, Comparison):
            left = self._eval(expr.left)
            right = self._eval(expr.right)
            if expr.op in ("<", ">", "<=", ">=") and (
                    isinstance(left, str) != isinstance(right, str)):
                raise BasicError(
                    f"'{expr.op}' cannot compare {_kind(left)} with "
                    f"{_kind(right)}.", 0)
            # a comparison is a number, 1 or 0, as openLCA's if() takes
            # it, so PRINT, arithmetic and IF( agree with openLCA
            result = {"=": lambda a, b: a == b, "<>": lambda a, b: a != b,
                      "<": lambda a, b: a < b, ">": lambda a, b: a > b,
                      "<=": lambda a, b: a <= b,
                      ">=": lambda a, b: a >= b}[expr.op](left, right)
            return 1.0 if result else 0.0

        if isinstance(expr, LogicalOp):
            left = self._eval(expr.left)
            if expr.op == "AND":
                return 1.0 if (left and self._eval(expr.right)) else 0.0
            elif expr.op == "OR":
                return 1.0 if (left or self._eval(expr.right)) else 0.0
            elif expr.op == "XOR":
                return 1.0 if bool(left) != bool(self._eval(expr.right)) \
                    else 0.0

        if isinstance(expr, FuncCall):
            return self._eval_func(expr)

        return str(expr)

    def _eval_str(self, expr: Expr) -> str:
        """Evaluate an expression and return it as a string."""
        val = self._eval(expr)
        return str(val) if val is not None else ""

    def _eval_func(self, expr: FuncCall) -> Any:
        """Evaluate a function call."""
        name_upper = expr.name.upper()
        if name_upper == "IF":
            # only the branch that is taken is worked out, as in openLCA
            cond, then, other = expr.args
            return self._eval(then if self._eval(cond) else other)
        if name_upper in ("TRUE", "FALSE") and not expr.args:
            return 1.0 if name_upper == "TRUE" else 0.0
        if name_upper == "RESULT" and "RESULT" not in self.runtime.functions:
            return self._result_value(expr)
        args = [self._eval(a) for a in expr.args]

        # Built-in functions
        if name_upper in self._builtins:
            low, high = BUILTIN_ARITY.get(name_upper, (0, None))
            if len(args) < low or (high is not None and len(args) > high):
                takes = (f"{low}" if low == high else
                         f"{low} or more" if high is None else
                         f"{low} or {high}")
                raise BasicError(
                    f"{name_upper} takes {takes} "
                    f"value{'' if takes == '1' else 's'}, and was given "
                    f"{len(args)}.", 0)
            try:
                value = self._builtins[name_upper](*args)
            except (ValueError, OverflowError, TypeError, ZeroDivisionError) \
                    as e:
                shown = ", ".join(repr(a) if isinstance(a, str) else f"{a:g}"
                                  if isinstance(a, float) else str(a)
                                  for a in args)
                raise BasicError(f"{name_upper}({shown}) has no value: "
                                 f"{_why(e)}.", 0)
            if isinstance(value, float) and not math.isfinite(value):
                raise BasicError(f"{name_upper} gives a number too large to "
                                 f"use.", 0)
            return value

        # User-defined functions
        if expr.name in self.runtime.functions:
            func_def = self.runtime.functions[expr.name]
            _arity("FUNCTION", expr.name, func_def.params, args)
            self.runtime.push_scope()
            try:
                for param, arg in zip(func_def.params, args):
                    self.runtime.set_var(param, arg)
                self._execute_block(func_def.body)
                # The value is in a variable named after the function
                result = (self.runtime.get_var(expr.name)
                          if self.runtime.has_var(expr.name) else None)
            finally:
                self.runtime.pop_scope()
            if result is None:
                raise BasicError(
                    f"FUNCTION {expr.name} gave no value: set it with "
                    f"LET {expr.name} = ... inside the function.")
            return result

        raise BasicError(f"Unknown function: {expr.name}")

    def _result_value(self, expr: FuncCall) -> float:
        """RESULT("category") reads the last CALCULATE or RUN SCENARIOS;
        RESULT("category"; name) the result kept AS name, or the scenario
        of that name. The program's own, like SGN: not for openLCA."""
        if not 1 <= len(expr.args) <= 2:
            raise BasicError(
                f"RESULT takes 1 or 2 values, and was given "
                f"{len(expr.args)}.", self._line,
                hint='RESULT("category") or RESULT("category"; name)')
        category = self._eval_str(expr.args[0])
        which = None
        if len(expr.args) == 2:
            arg = expr.args[1]
            # RESULT("AR6-100"; base): a name, as CALCULATE ... AS base
            if isinstance(arg, Identifier) and not self.runtime.has_var(
                    arg.name):
                which = arg.name
            else:
                which = self._eval_str(arg)
        last, kind = self.runtime.impact_results
        impacts, where = None, ""
        if which is not None:
            if kind == "scenarios" and last and which in (
                    last.get("results") or {}):
                impacts, where = last["results"][which], f"scenario '{which}'"
            elif which in self.runtime.result_impacts:
                impacts, where = (self.runtime.result_impacts[which],
                                  f"result '{which}'")
            else:
                kept = [n for n in self.runtime.result_impacts if n]
                scen = (list((last or {}).get("results") or {})
                        if kind == "scenarios" else [])
                raise BasicError(
                    f"There is no result or scenario called '{which}'.",
                    self._line,
                    hint=("Results kept with AS: " + ", ".join(kept) + ". "
                          if kept else "")
                    + ("Scenarios of the last RUN SCENARIOS: "
                       + ", ".join(scen) + "." if scen else ""))
        elif kind == "calculate" and last:
            impacts, where = last.get("impacts", []), "the last CALCULATE"
        elif kind == "scenarios" and last:
            runs = last.get("results") or {}
            if len(runs) != 1:
                raise BasicError(
                    f"The last RUN SCENARIOS ran {len(runs)} scenarios, so "
                    f"RESULT needs to know which.", self._line,
                    hint=f'RESULT("{category}"; "{next(iter(runs), "name")}")'
                         f' (scenarios: {", ".join(runs)})')
            (sname, impacts), = runs.items()
            where = f"scenario '{sname}'"
        else:
            raise BasicError(
                "RESULT( reads the last CALCULATE or RUN SCENARIOS, and "
                "there is none yet.", self._line,
                hint='CALCULATE "system" USING "method" first.')
        by_lower = {i.get("category", "").lower(): i for i in impacts}
        hit = by_lower.get(category.strip().lower())
        if hit is None:
            import difflib
            near = difflib.get_close_matches(category.lower(), list(by_lower),
                                             n=3, cutoff=0.6)
            names = [i.get("category", "") for i in impacts]
            said = (" Did you mean " + " or ".join(
                f"'{by_lower[n]['category']}'" for n in near) + "?"
                    ) if near else ""
            raise BasicError(
                f"{where[0].upper() + where[1:]} has no impact category "
                f"'{category}'.{said}", self._line,
                hint="Its categories: " + ", ".join(names[:20]) + ".")
        return float(hit.get("amount", 0.0))

    @staticmethod
    def _uses_result(expr) -> bool:
        if isinstance(expr, FuncCall) and expr.name.upper() == "RESULT":
            return True
        subs = [getattr(expr, k, None) for k in ("left", "right", "operand")]
        subs += list(getattr(expr, "args", None) or [])
        return any(Interpreter._uses_result(e) for e in subs
                   if e is not None)

    # a comparison, AND, OR or NOT outside the condition of IF(...)
    _NOT_A_NUMBER_HINT = (
        "openLCA's formulas take a comparison only as the condition of "
        "if(); used as a number openLCA refuses it ('does not evaluate to "
        "a number') and keeps the old amount. Write IF(condition; 1; 0), "
        "for example IF(switch = 0; 1; 0), so openLCA decides; or decide "
        "with IF ... THEN in the program.")

    def _expr_to_formula(self, expr: Expr, condition: bool = False) -> str:
        """Write an expression as an openLCA formula. Every function and
        operator has the same name and meaning in both, so the formula
        reads as the program does. Named variables become parameter
        references; numbers stay numbers. condition is True inside the
        condition of IF(...): only there can a comparison, AND, OR or
        NOT go, as in openLCA."""
        if isinstance(expr, (StringLiteral, StringConcat)):
            raise BasicError(
                "Text cannot go into an openLCA formula: an amount or a "
                "parameter is a number.", self._line, rule="FM-03")
        if condition:
            if isinstance(expr, Comparison):
                return (f"{self._expr_to_formula(expr.left)} {expr.op} "
                        f"{self._expr_to_formula(expr.right)}")
            if isinstance(expr, LogicalOp) and expr.op == "XOR":
                # openLCA has xor only as an operator
                return (f"({self._expr_to_formula(expr.left, True)} xor "
                        f"{self._expr_to_formula(expr.right, True)})")
            if isinstance(expr, LogicalOp):
                return (f"{expr.op.lower()}("
                        f"{self._expr_to_formula(expr.left, True)}; "
                        f"{self._expr_to_formula(expr.right, True)})")
            if isinstance(expr, UnaryOp) and expr.op == "NOT":
                return f"not({self._expr_to_formula(expr.operand, True)})"
            if isinstance(expr, FuncCall) and expr.name.upper() in (
                    "TRUE", "FALSE"):
                return f"{expr.name.lower()}()"
            raise BasicError(
                "The condition of IF( must be a comparison (=, <>, <, >, "
                "<=, >=), joined with AND, OR or NOT if needed: openLCA's "
                "if() does not take a number as true or false.", self._line,
                hint="For example: IF(switch = 0; 1; 0)", rule="FM-02")
        if isinstance(expr, FuncCall) and expr.name.upper() in maths.IF_NAMES:
            cond, then, other = expr.args
            return (f"if({self._expr_to_formula(cond, True)}; "
                    f"{self._expr_to_formula(then)}; "
                    f"{self._expr_to_formula(other)})")
        if isinstance(expr, NumberLiteral):
            return _formula_number(expr.value)
        if isinstance(expr, Identifier):
            # A LET inside the PROCESS block being built is a parameter
            # of that process, so it stays a name
            block = getattr(self, "_process_params", {})
            if expr.name.lower() in block:
                return block[expr.name.lower()]
            # A variable of a running SUB is a value, not a parameter:
            # the SUB may run again with another value, and openLCA has
            # no parameter of that name.
            if self.runtime.is_local(expr.name):
                value = self.runtime.get_var(expr.name)
                if isinstance(value, (int, float)) \
                        and not isinstance(value, bool):
                    return _formula_number(value)
            # A LET variable is the program's own: openLCA gets its value
            if (self.runtime.has_var(expr.name)
                    and not self.runtime.is_parameter(expr.name)):
                value = self.runtime.get_var(expr.name)
                if isinstance(value, (int, float)) \
                        and not isinstance(value, bool):
                    self._let_note(expr.name, "formula")
                    return _formula_number(value)
            return self.runtime.canonical(expr.name)
        if isinstance(expr, BinOp):
            if expr.op not in ("+", "-", "*", "/", "^", "DIV", "MOD"):
                raise BasicError(
                    f"'{expr.op}' cannot go into an openLCA formula.",
                    self._line, rule="FM-01")
            left = self._expr_to_formula(expr.left)
            right = self._expr_to_formula(expr.right)
            return f"({left} {expr.op.lower()} {right})"
        if isinstance(expr, UnaryOp):
            if expr.op != "-":
                raise BasicError(
                    f"{expr.op} gives true or false, which an openLCA "
                    f"formula cannot use as a number.", self._line,
                    hint=self._NOT_A_NUMBER_HINT, rule="FM-01")
            operand = self._expr_to_formula(expr.operand)
            return f"(-{operand})"
        if isinstance(expr, (Comparison, LogicalOp)):
            raise BasicError(
                f"'{expr.op}' gives true or false, which an openLCA formula "
                f"cannot use as a number.", self._line,
                hint=self._NOT_A_NUMBER_HINT, rule="FM-01")
        if isinstance(expr, FuncCall):
            name = expr.name.upper()
            if name in ("TRUE", "FALSE"):
                raise BasicError(
                    f"{name}() is true or false, which an openLCA formula "
                    f"cannot use as a number.", self._line,
                    hint=self._NOT_A_NUMBER_HINT, rule="FM-01")
            spec = maths.FUNCTIONS.get(name)
            if spec is None:
                raise BasicError(
                    f"{expr.name}() cannot go into an openLCA formula: it "
                    f"is not one of openLCA's functions.", self._line,
                    hint="Work the value out with LET first, or use one of "
                         "openLCA's functions (HELP FUNCTION lists them).", rule="FM-03")
            if name in ("RANDOM", "RAND"):
                self.out.write(
                    f"  NOTE: {name}() is a new random number in openLCA "
                    f"every time it calculates, so the amount here is only "
                    f"one draw.")
            # openLCA separates the values of a function with ;
            args = "; ".join(self._expr_to_formula(a) for a in expr.args)
            return f"{spec[0]}({args})"
        # Fallback: evaluate and return as string
        return str(self._eval(expr))

    def _let_note(self, name: str, where: str = "amount"):
        """Say once that a LET variable went to openLCA as its value."""
        if isinstance(self.out, _QuietSink):
            return
        name = self.runtime.canonical(name)
        if name.lower() in self.runtime.let_noted:
            return
        self.runtime.let_noted.add(name.lower())
        value = _fmt_num(self.runtime.get_var(name))
        said = ("the amount is the fixed number" if where == "amount" else
                "the formula has the fixed number")
        self.out.write(
            f"  NOTE: {name} is a program variable, not a PARAMETER, so {said} "
            f"{value}. Use PARAMETER {name} = {value} to keep it as a "
            f"parameter.")

    def _note_let_values(self, expr: Expr, where: str = "amount"):
        """Note each LET variable in an amount written as a number."""
        if isinstance(expr, Identifier):
            if (expr.name.lower() not in getattr(self, "_process_params", {})
                    and self.runtime.has_var(expr.name)
                    and not self.runtime.is_local(expr.name)
                    and not self.runtime.is_parameter(expr.name)):
                value = self.runtime.get_var(expr.name)
                if isinstance(value, (int, float)) \
                        and not isinstance(value, bool):
                    self._let_note(expr.name, where)
            return
        for part in ("left", "right", "operand"):
            sub = getattr(expr, part, None)
            if sub is not None:
                self._note_let_values(sub, where)
        for a in getattr(expr, "args", None) or []:
            self._note_let_values(a, where)

    def _expr_is_variable(self, expr: Expr) -> bool:
        """Check if an expression references an openLCA parameter: one
        made with PARAMETER at the top level, or a parameter of the block
        being built. A LET variable, and a variable of a running SUB, is
        a plain value."""
        if isinstance(expr, Identifier):
            if expr.name.lower() in getattr(self, "_process_params", {}):
                return True
            return (self.runtime.has_var(expr.name)
                    and not self.runtime.is_local(expr.name)
                    and self.runtime.is_parameter(expr.name))
        if isinstance(expr, BinOp):
            return (self._expr_is_variable(expr.left)
                    or self._expr_is_variable(expr.right))
        if isinstance(expr, UnaryOp):
            return self._expr_is_variable(expr.operand)
        if isinstance(expr, FuncCall):
            return any(self._expr_is_variable(a) for a in expr.args)
        if isinstance(expr, (Comparison, LogicalOp)):
            return (self._expr_is_variable(expr.left)
                    or self._expr_is_variable(expr.right))
        return False

    # ── Statement executors ──────────────────────────────

    def _exec_let(self, stmt: LetStmt):
        top = self.runtime.current_scope is self.runtime.global_scope
        if stmt.parameter and not top:
            raise BasicError(
                "PARAMETER makes an openLCA global parameter, so it goes at "
                "the top level of a program, not inside a SUB or FUNCTION.",
                stmt.line,
                hint="Inside a SUB, LET makes a variable; a value it passes "
                     "to a process is written as a number.")
        if stmt.parameter and self._uses_result(stmt.expr):
            raise BasicError(
                "RESULT( is the program's own: a parameter is openLCA's, "
                "and its value cannot come from a result.", stmt.line,
                hint=f"LET value = RESULT(...), then PARAMETER {stmt.name} "
                     f"= value: the parameter gets the number.", rule="FM-03")
        if not stmt.parameter and stmt.uncertainty != "unset":
            raise BasicError(
                "UNCERTAINTY belongs to a parameter, and LET makes a "
                "program variable.", stmt.line,
                hint=f"PARAMETER {stmt.name} = ... UNCERTAINTY ...")
        value = self._eval(stmt.expr)
        # names ignore case, as in openLCA: LET MASS changes mass
        name = self.runtime.canonical(stmt.name)
        if stmt.parameter:
            if (self.runtime.has_var(name)
                    and not self.runtime.is_parameter(name)
                    and name.lower() in self.runtime.let_noted):
                self.out.write(
                    f"  NOTE: {name} was a program variable, and "
                    f"amounts already written with it have the fixed "
                    f"number. From here it is a parameter.")
            self.runtime.parameters[name] = True
        synced = self.runtime.synced_globals.get(name)
        if (synced is not None and synced[0] == "value"
                and self.runtime.current_scope is self.runtime.global_scope
                and isinstance(value, (int, float))
                and not isinstance(value, bool)
                and float(value) != synced[1]
                and not getattr(self, "_in_update_param", False)):
            self.out.write(
                f"  NOTE: {name} is a global parameter in openLCA, "
                f"where it is {_fmt_num(synced[1])}. This line changes the "
                f"program's copy only, until a PROCESS that uses it is "
                f"built again. UPDATE PARAMETER {name} = ... writes it "
                f"to openLCA now.")
        self.runtime.set_var(name, value)
        # Top-level variables defined from other variables keep their
        # expression, so they become formula parameters in openLCA
        if top and self.runtime.is_parameter(name):
            if self._expr_is_variable(stmt.expr):
                self.runtime.var_exprs[name] = stmt.expr
            else:
                self.runtime.var_exprs.pop(name, None)
        self._let_uncertainty(stmt)

    def _exec_data(self, stmt: DataStmt):
        for val_expr in stmt.values:
            val = self._eval(val_expr)
            self.runtime.push_data(val)

    @staticmethod
    def _typed(response):
        """An answer as a number if it is one, else as text."""
        if isinstance(response, str):
            try:
                value = float(response)
            except ValueError:
                return response
        else:
            value = response
        if isinstance(value, float) and value.is_integer():
            return int(value)
        return value

    def _pick(self, answer, line: int):
        """The item of the last numbered list that ANSWER names: its
        number, or its name. The item's name is what the variable gets
        (its UUID if the list holds the name twice)."""
        lst = self.runtime.last_list
        items = lst["items"]
        kind = lst["kind"].lower()
        answer = self._typed(answer)
        item = None
        if isinstance(answer, (int, float)) and not isinstance(answer, bool):
            if answer == int(answer) and 1 <= answer <= len(items):
                item = items[int(answer) - 1]
            else:
                raise BasicError(
                    f"{_fmt_num(answer)} is not on the list: the {kind} "
                    f"list from line {lst['line']} runs from 1 to "
                    f"{len(items)}.", line)
        else:
            text = str(answer).strip().lower()
            hits = [i for i in items if i.get("name", "").lower() == text]
            if hits:
                item = hits[0]
            else:
                import difflib
                names = [i.get("name", "") for i in items]
                near = difflib.get_close_matches(
                    str(answer), names, n=3, cutoff=0.6)
                said = (" Did you mean " + " or ".join(f"'{n}'" for n in near)
                        + "?") if near else ""
                raise BasicError(
                    f"'{answer}' is not on the {kind} list from line "
                    f"{lst['line']}.{said}", line,
                    hint=f"Give its number, 1 to {len(items)}, or its name.")
        name = item.get("name", "")
        if sum(1 for i in items if i.get("name") == name) > 1 \
                and item.get("id"):
            return item["id"]
        return name

    def _exec_input(self, stmt: InputStmt):
        if stmt.from_list and not self.runtime.last_list:
            raise BasicError(
                "INPUT ... FROM LIST picks from the last numbered list, and "
                "there is none yet.", stmt.line,
                hint='FIND PROCESS "" TOP 5, FIND SYSTEM "" or FIND METHOD "" '
                     'first.')
        attended = (getattr(self.out, "interactive", False)
                    and not self.unattended)
        if not attended:
            if stmt.default is None:
                raise BasicError(
                    f"INPUT waits for an answer ({stmt.prompt.strip()}), and "
                    f"nobody is there to give one when a program runs "
                    f"unattended, from a Session or the MCP.", stmt.line,
                    hint=f'Give it a DEFAULT: INPUT "{stmt.prompt}", '
                         f'{stmt.variable} DEFAULT ...')
            answer = self._eval(stmt.default)
            value = (self._pick(answer, stmt.line) if stmt.from_list
                     else self._typed(answer))
            picked = (f" ({value})" if stmt.from_list
                      and str(value) != str(answer) else "")
            self.out.write(
                f"  NOTE: nobody to ask, so {stmt.variable} is the DEFAULT, "
                f"{_fmt_num(answer) if not isinstance(answer, str) else answer}"
                f"{picked}.")
            self.runtime.set_var(stmt.variable, value)
            return
        shown = ""
        if stmt.default is not None:
            d = self._eval(stmt.default)
            shown = f"[{_fmt_num(d) if not isinstance(d, str) else d}] "
        while True:
            response = self._ask(f"  {stmt.prompt} {shown}", stmt.line)
            if response.strip() == "" and stmt.default is not None:
                response = self._eval(stmt.default)
            if not stmt.from_list:
                value = self._typed(response)
                break
            try:
                value = self._pick(response, stmt.line)
                break
            except BasicError as e:
                # at the keyboard a wrong answer is asked again
                self.out.write(f"  {e.message}"
                               + (f" {e.hint}" if e.hint else ""))
        self.runtime.set_var(stmt.variable, value)

    def _require_bridge(self, line: int = 0):
        if not self.bridge or not self.bridge.connected:
            raise BasicError(
                "Not connected to openLCA.", line,
                hint="Open a database in openLCA, start the IPC server "
                     "(Tools > Developer Tools > IPC Server), then run "
                     "this again.")

    def _top(self, expr, line: int) -> int:
        """TOP n as a whole number of 1 or more; 0 when not given."""
        if expr is None:
            return 0
        value = self._eval(expr)
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or value != int(value) or value < 1):
            raise BasicError(f"TOP takes a whole number of 1 or more, not "
                             f"{value!r}.", line)
        return int(value)

    @staticmethod
    def _first(result: Dict, key: str, top: int) -> Dict:
        """The first TOP items of a listing, in openLCA's order."""
        if top and isinstance(result, dict) and key in result:
            result = dict(result, **{key: result[key][:top]})
        return result

    def _save_table(self, path_expr, headers, rows, line: int):
        """SAVE "file.csv" on a listing: the rows as CSV."""
        if path_expr is None:
            return
        import csv
        filename = self._eval_str(path_expr)
        try:
            with open(filename, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(headers)
                w.writerows(rows)
        except OSError as e:
            raise BasicError(f"Could not save {filename}: {e.strerror}.",
                             line)
        self.out.write(f"  Saved to {filename}")

    def _save_list(self, path_expr, kind: str, items: list, line: int):
        """SAVE on FIND or a PRINT list: number, name and what the list
        shows of each."""
        if path_expr is None:
            return
        keys = {"PROCESS": ["name", "location", "category", "id"],
                "FLOW": ["name", "flow_type", "ref_unit", "category"],
                "SYSTEM": ["name", "id"], "METHOD": ["name", "id"]}[kind]
        rows = [[n] + [str(i.get(k, "") or "") for k in keys]
                for n, i in enumerate(items, 1)]
        self._save_table(path_expr, ["#"] + keys, rows, line)

    def _param_table(self, system: str, names, line: int):
        """name, value, scope and formula of a system's parameters, or of
        NAMES (looked up in the system's parameters, then the global
        ones; a name found in neither is NOT FOUND)."""
        result = self.bridge.get_system_parameters(system)
        self._emit("get_system_parameters", result)
        if "error" in result:
            raise BasicError(result["error"], line, rule=result.get("rule", ""))
        glob = self.bridge.get_global_parameters("", 100000)
        formulas = {q["name"].lower(): q for q in glob.get("parameters", [])}
        found = {}
        for q in result.get("parameters", []):
            found.setdefault(q["name"].lower(), q)
        rows = []

        def row(q, scope=None):
            g = formulas.get(q["name"].lower()) if scope == "global" \
                or q.get("scope") == "global" else None
            value = q.get("value")
            return [q["name"], _fmt_num(float(value))
                    if isinstance(value, (int, float)) else str(value or ""),
                    scope or q.get("scope", ""),
                    (g or {}).get("formula") or ""]

        if names is None:
            return [row(q) for q in result.get("parameters", [])]
        for name in names:
            q = found.get(name.lower())
            if q is not None:
                rows.append(row(q))
            elif name.lower() in formulas:
                rows.append(row(formulas[name.lower()], "global"))
            else:
                rows.append([name, "NOT FOUND", "", ""])
        return rows

    @staticmethod
    def _names_from_csv(filename: str, line: int) -> list:
        """The first column of a CSV file, without its header row."""
        import csv
        try:
            with open(filename, newline="", encoding="utf-8-sig") as f:
                cells = [r[0].strip() for r in csv.reader(f) if r]
        except OSError as e:
            raise BasicError(f"Could not read {filename}: {e.strerror}.",
                             line)
        names = [c for c in cells[1:] if c]
        if not names:
            raise BasicError(
                f"{filename} has no names under its header row.", line,
                hint="The names go in the first column, one per row, "
                     "under a header such as 'name'.")
        return names

    def _save_globals(self, path_expr, result: Dict, line: int):
        if path_expr is None:
            return
        rows = [[q["name"], _fmt_num(float(q["value"]))
                 if isinstance(q.get("value"), (int, float)) else "",
                 "global", q.get("formula") or ""]
                for q in result.get("parameters", [])]
        self._save_table(path_expr, ["name", "value", "scope", "formula"],
                         rows, line)

    def _keep_list(self, kind: str, items: list, line: int):
        """Remember a numbered list, for INPUT ... FROM LIST."""
        self.runtime.last_list = {"kind": kind, "line": line,
                                  "items": [dict(i) for i in items]}

    def _exec_print(self, stmt: PrintStmt):
        sub = stmt.sub_command.upper()
        if sub != "EXPR":
            self._flush_print()

        if sub == "DATABASE":
            self._require_bridge(stmt.line)
            result = self.bridge.database_info()
            self._emit("database_info", result)
            self.out.write(format_database_info(result))

        elif sub == "FAMILY":
            self._require_bridge(stmt.line)
            args = [self._eval_str(a) for a in stmt.args]
            family = args[0] if args else ""
            result = self.bridge.set_database_family(family)
            self._emit("set_database_family", result)
            self.out.write(format_generic(result))

        elif sub == "EXPR":
            self._print_items([self._eval(a) for a in stmt.args],
                              stmt.seps, stmt.keep_open)

        else:
            self.out.write(f"  Unknown PRINT sub-command: {sub}")

    def _print_items(self, vals, seps, keep_open: bool):
        """PRINT a, b; c: a comma puts two spaces between items and a
        semicolon nothing. A line that ends with ; stays open, and the
        next PRINT carries on along it."""
        text = self._print_open or "  "
        for i, v in enumerate(vals):
            if i:
                text += "" if seps[i - 1] == ";" else "  "
            text += _fmt_num(v)
        self._print_open = ""
        if keep_open:
            self._print_open = text
        else:
            self.out.write(text.rstrip() if not vals and text == "  "
                           else text)

    def _flush_print(self):
        """Write a line a PRINT ...; left open, before anything else
        is written."""
        if self._print_open:
            text, self._print_open = self._print_open, ""
            self.out.write(text)

    def _exec_print_results(self):
        results = self.runtime.last_results
        if not results:
            self.out.write("  No results to display. Run a calculation first.")
            return

        rtype = self.runtime.last_results_type
        if rtype == "calculate":
            self.out.write(format_impacts(results))
        elif rtype == "scenarios":
            self.out.write(format_scenarios(results))
        elif rtype == "sensitivity":
            self.out.write(format_sensitivity(results))
        else:
            self.out.write(format_generic(results))

    def _exec_flow(self, stmt: FlowStmt):
        self._require_bridge(stmt.line)
        name = self._eval_str(stmt.name)
        # FOLDER on the line, else the flow folder, else the process
        # folder, as for a flow made inside a process block (0.5.2)
        folder = (self._eval_str(stmt.folder) if stmt.folder
                  else self.runtime.flow_folder or self.runtime.process_folder)
        self._refuse_background_folder(folder or "", "FOLDER", stmt.line)

        ft = stmt.flow_type.lower()
        if stmt.direction:
            ft = "elementary"

        # Map direction to category path
        search_cat = ""
        if stmt.direction:
            search_cat = COMPARTMENT_CATEGORIES[stmt.direction]
            if stmt.direction == "NATURE":
                folder = folder or "Elementary flows/resource/in ground"
            else:
                folder = folder or search_cat[0]

        prop = (self._eval_str(stmt.flow_property)
                if stmt.flow_property is not None else None)
        if stmt.is_new:
            # NEW: always create
            self._require_family(stmt.line, "MAKE FLOW")
            result = self.bridge.create_flow(name, stmt.unit, folder, ft,
                                             flow_property=prop)
            self._emit("create_flow", result)
            if "error" in result:
                raise BasicError(result["error"], stmt.line,
                                 hint=result.get("hint"), rule=result.get("rule", ""))
            existed = result.get("already_existed", False)
            if existed:
                choice = self._on_exists(
                    "flow", name, result.get("category") or folder or "",
                    stmt.line, self._exists_policy(stmt))
                if choice == "RENAME":
                    new = self._new_name(
                        "flow", name,
                        lambda n: bool(self.bridge.flow_candidates(n, "")),
                        stmt.line)
                    self.out.write(f"  Flow '{name}' exists: this one is "
                                   f"made as '{new}'.")
                    self._remember_rename("flow", name, new)
                    name = new
                    result = self.bridge.create_flow(
                        name, stmt.unit, folder, ft, flow_property=prop)
                    self._emit("create_flow", result)
                    if "error" in result:
                        raise BasicError(result["error"], stmt.line,
                                         hint=result.get("hint"), rule=result.get("rule", ""))
                    existed = result.get("already_existed", False)
            status = "exists" if existed else "created"
            self.out.write(f"  Flow {status}: {name} ({stmt.unit}, {ft})")
            if ft == "elementary":
                if existed:
                    self._note_elementary(result.get("flow_id"), name)
                else:
                    self._own_emission(result.get("flow_id"), name)
            self._flow_fields(stmt, result.get("flow_id"), existed)
        else:
            # Default: find existing
            found = self.bridge.find_flow(
                name, stmt.unit, search_cat, strict=bool(search_cat))
            if found:
                self.out.write(f"  Flow found: {found['flow_name']}")
            else:
                # Not found: create it
                self._require_family(stmt.line, "FLOW")
                result = self.bridge.create_flow(name, stmt.unit, folder, ft,
                                                 flow_property=prop)
                self._emit("create_flow", result)
                if "error" in result:
                    raise BasicError(result["error"], stmt.line,
                                     hint=result.get("hint"), rule=result.get("rule", ""))
                self.out.write(f"  Flow created: {name} ({stmt.unit}, {ft})")
                if ft == "elementary":
                    self._own_emission(result.get("flow_id"), name)
                self._flow_fields(stmt, result.get("flow_id"), False)

    def _flow_fields(self, stmt, flow_id, existed: bool):
        """CAS, FORMULA, SYNONYMS, DESCRIPTION, LOCATION and
        INFRASTRUCTURE on a MAKE FLOW line."""
        if not stmt.fields or not flow_id:
            return
        if existed:
            self.out.write(
                "  NOTE: the flow existed already, so the CAS, FORMULA, "
                "SYNONYMS, DESCRIPTION, LOCATION and INFRASTRUCTURE on "
                "this line were not written. EDIT FLOW changes them.")
            return
        values = {k: (v if isinstance(v, bool) else self._eval_str(v))
                  for k, v in stmt.fields.items()}
        done = self.bridge.set_flow_fields(flow_id, values)
        self._emit("set_flow_fields", done)
        if "error" in done:
            raise BasicError(done["error"], stmt.line,
                             hint=done.get("hint", ""), rule=done.get("rule", ""))
        for c in done.get("changes", []):
            self.out.write(f"    {c}")

    def _exec_bridge(self, stmt: BridgeStmt):
        self._require_bridge(stmt.line)
        given = self._eval_str(stmt.name)
        name = self._bridge_name(given, stmt.unit, stmt.line)
        epd = self.runtime.epd
        if stmt.folder:
            folder = "/".join(
                part.strip()
                for part in self._eval_str(stmt.folder).strip().strip(
                    "/").split("/"))
            if any(not part for part in folder.split("/")) and folder:
                raise BasicError(f"'{folder}' has an empty folder name in "
                                 f"it.", stmt.line,
                                 hint="Folders are separated by one /.")
            self._refuse_background_folder(folder, "BRIDGE ... FOLDER",
                                           stmt.line)
        elif epd is not None:
            folder = epd.bridges_folder     # the EPD keeps its bridges together
        else:
            folder = self.runtime.process_folder
        self._require_family(stmt.line, "BRIDGE")
        if stmt.electricity and stmt.country is None:
            raise BasicError(
                f"ELECTRICITY {stmt.electricity} needs the country the "
                f"electricity is used in.", stmt.line,
                hint='Add COUNTRY "code" inside the block, for example '
                     'COUNTRY "GB".', rule="EPD-13")
        if not stmt.electricity and (stmt.country is not None
                                     or stmt.region is not None
                                     or stmt.energy_source is not None
                                     or stmt.location_based_provider is not None):
            raise BasicError(
                "COUNTRY, REGION, ENERGY SOURCE and LOCATION BASED PROVIDER "
                "describe an electricity bridge, and this one has no "
                "ELECTRICITY line.", stmt.line,
                hint="Add ELECTRICITY CONTRACT, ELECTRICITY RESIDUAL or "
                     "ELECTRICITY CONSUMPTION.")
        if stmt.location_based_provider is not None and \
                stmt.electricity == "CONSUMPTION":
            raise BasicError(
                "A consumption-mix bridge is location-based already, so it "
                "takes no LOCATION BASED PROVIDER.", stmt.line,
                hint="Remove the LOCATION BASED PROVIDER line.")
        # A bridge made before 0.4.0 may carry the plain name: reuse it
        # rather than building a second one beside it.
        if name != given:
            old = [c for c in self.bridge.process_candidates(given)
                   if not folder or folder in c["category"]]
            if old:
                self.out.write(
                    f"  NOTE: a bridge called '{given}' already exists and "
                    f"is reused. New bridges are named '{name}'.")
                name = given
        # IF EXISTS on the line, or SET IF EXISTS, decides before
        # anything is built (0.5.2)
        policy = self._exists_policy(stmt) if epd is None else ""
        if policy in ("USE", "PAUSE", "RENAME") and any(
                in_folder(c["category"], folder)
                for c in self.bridge.process_candidates(name)):
            choice = self._on_exists("bridge", name, folder, stmt.line,
                                     policy)
            if choice == "USE":
                self.out.write(f"  Bridge exists: {name}. Used as it is "
                               f"(IF EXISTS USE): the block was not "
                               f"compared with it.")
                return
            return self._rename_bridge(stmt, name, folder)
        provider_id = None

        if stmt.provider and stmt.provider_location is not None:
            # PROVIDER "name" LOCATION "code": one of several processes
            # with the same name
            prov_str = self._eval_str(stmt.provider)
            where = self._eval_str(stmt.provider_location)
            found = self.bridge.process_candidates(prov_str, where)
            if len(found) > 1:
                self._ambiguous_process(prov_str, where, stmt.line, found)
            if not found:
                others = sorted({c["location"] for c in
                                 self.bridge.process_candidates(prov_str)
                                 if c["location"]})
                raise BasicError(
                    f"No process is called '{prov_str}' at LOCATION "
                    f"\"{where}\".", stmt.line,
                    hint=("It exists at: " + ", ".join(others) + "."
                          if others else
                          f"FIND PROCESS \"{prov_str}\" lists what "
                          f"matches."))
            provider_id = found[0]["id"]
        elif stmt.provider:
            prov_str = self._eval_str(stmt.provider)
            prov = self.bridge.resolve_process_strict(prov_str)
            if "error" in prov:
                hint = (" Or add LOCATION \"code\" after the name."
                        if prov.get("ambiguous") else "")
                raise BasicError(prov["error"] + hint, stmt.line, rule=prov.get("rule", ""))
            provider_id = prov["process_id"]

        second_id = None
        if stmt.location_based_provider is not None:
            prov = self.bridge.resolve_process_strict(
                self._eval_str(stmt.location_based_provider))
            if "error" in prov:
                raise BasicError(f"LOCATION BASED PROVIDER: {prov['error']}",
                                 stmt.line, rule=prov.get("rule", ""))
            second_id = prov["process_id"]
        if epd is not None:
            info = (self.bridge.describe_process(provider_id)
                    if provider_id else None)
            epd.check_bridge(stmt, name, info["name"] if info else "")

        provider_flow_id = None
        if stmt.provider_flow:
            provider_flow_id = self._eval_str(stmt.provider_flow)

        conversion = self._bridge_conversion(stmt)
        if conversion and not (provider_id or provider_flow_id):
            raise BasicError(
                f"{'OUTPUT' if stmt.is_waste else 'INPUT'} says how much "
                f"of the provider the bridge takes, and the block names no "
                f"PROVIDER.", stmt.line,
                hint='Add PROVIDER "process name or uuid".')
        result = self.bridge.create_bridge(
            name, stmt.unit, folder, provider_id,
            provider_flow_id, stmt.is_waste,
            flow_property=(self._eval_str(stmt.flow_property)
                           if stmt.flow_property is not None else None),
            flow_name=(self._eval_str(stmt.bridge_flow)
                       if stmt.bridge_flow is not None else None),
            **conversion)
        self._emit("create_bridge", result)

        if "error" in result:
            raise BasicError(result["error"], stmt.line,
                             hint=result.get("hint"), rule=result.get("rule", ""))

        existed = result.get("already_existed", False)
        if result.get("elsewhere"):
            # the same bridge, in another model's folder: used, and left
            # as it is
            self.out.write(
                f"  Bridge exists: {name} ({stmt.unit}), in "
                f"{result['category']}, with the same provider. Using it.")
            if epd is not None:
                epd._reset_progress()
            return
        if existed:
            if (policy in ("", "ASK") and self._attended()):
                try:
                    self._bridge_must_match(result["process_id"], name,
                                            provider_id, second_id,
                                            stmt.line)
                    matches, differences = True, []
                except BasicError as e:
                    matches, differences = False, [e.message]
                choice = self._on_exists(
                    "bridge", name, result.get("category") or folder,
                    stmt.line, "ASK", matches, differences)
                if choice == "RENAME":
                    return self._rename_bridge(stmt, name, folder)
                if not matches:
                    self.out.write(f"  Bridge exists: {name}. Used as it "
                                   f"is.")
                    return
            else:
                self._bridge_must_match(result["process_id"], name,
                                        provider_id, second_id, stmt.line)
        status = "exists" if existed else "created"
        if existed and conversion:
            # run again with a conversion: the bridge takes the block's
            done = self.bridge.set_bridge_conversion(
                result["process_id"], stmt.unit, **conversion)
            if "error" in done:
                raise BasicError(done["error"], stmt.line,
                                 hint=done.get("hint"), rule=done.get("rule", ""))
            if done.get("changed"):
                status = "exists, its conversion updated"
        self.out.write(f"  Bridge {status}: {name} ({stmt.unit})")
        if stmt.bridge_flow is not None:
            self.out.write(f"    Its flow: {result.get('flow_name')}, which "
                           f"other bridges and processes can make too")
        if conversion:
            ours = conversion["own_formula"] or _formula_number(
                conversion["own_amount"])
            theirs = conversion["provider_formula"] or _formula_number(
                conversion["provider_amount"])
            self.out.write(
                f"    {ours} {stmt.unit} of the bridge "
                f"{'sends' if stmt.is_waste else 'takes'} {theirs} "
                f"{conversion['provider_unit']} of the provider")
        if result.get("note"):
            self.out.write(f"  NOTE: this bridge has no provider yet. Add "
                           f"PROVIDER \"process name or uuid\" to the MAKE "
                           f"BRIDGE block, or it supplies nothing.")
        if result.get("warning"):
            self.out.write(f"  WARNING: {result['warning']}")

        # What the block declares about the data and the electricity
        tags = provenance_tags(stmt.provenance, self._eval_str)
        tags.update(self._rating_tags(stmt.ratings))
        if stmt.electricity:
            tags["electricity"] = stmt.electricity
            tags["country"] = tag_value(self._eval_str(stmt.country)).upper()
            tags["region"] = (tag_value(self._eval_str(stmt.region))
                              if stmt.region is not None else None)
            tags["energy_source"] = (
                tag_value(self._eval_str(stmt.energy_source))
                if stmt.energy_source is not None else None)
        if second_id:
            done = self.bridge.set_switched_provider(
                result["process_id"], second_id, LOCATION_SWITCH)
            if "error" in done:
                raise BasicError(f"LOCATION BASED PROVIDER: {done['error']}",
                                 stmt.line, rule=done.get("rule", ""))
            tags["switch"] = LOCATION_SWITCH
            if not done.get("already_set"):
                self.out.write(
                    f"  Location-based provider set. The bridge uses it "
                    f"when the global parameter {LOCATION_SWITCH} is 1 "
                    f"(EPD REPORT ... LOCATION BASED does that).")
        if tags or epd is not None:
            tags["role"] = "bridge"
            done = self.bridge.set_process_tags(
                result["process_id"], tags, TAG_PREFIX,
                provenance_documentation(stmt.provenance))
            if "error" in done:
                raise BasicError(done["error"], stmt.line, rule=done.get("rule", ""))
            if existed and (stmt.provenance or stmt.electricity):
                self.out.write("  Declarations on the bridge updated.")
        if epd is not None:
            epd._reset_progress()

    def _shared_flow_note(self, details: Dict) -> str:
        """For a bridge whose flow other processes make too: 'Its flow is
        shared with: ...'."""
        from .background import is_bridge
        if not is_bridge(details.get("name", ""),
                         details.get("category", "") or ""):
            return ""
        own = next((x for x in details.get("exchanges", [])
                    if x.get("is_qref") and x.get("flow_id")), None)
        if own is None:
            return ""
        others = [n for n in self.bridge.providers_of(own["flow_id"])
                  if n != details.get("name")]
        if not others:
            return ""
        return (f"  Its flow, {own['flow']}, is shared with: "
                f"{', '.join(others)}")

    def _bridge_conversion(self, stmt: BridgeStmt) -> Dict:
        """The conversion a BRIDGE block states, as keyword arguments for
        the engine: the amounts with their formulas, and the block's LETs
        as process parameters. {} for a 1:1 bridge."""
        if stmt.provider_amount is None:
            if stmt.local_params:
                raise BasicError(
                    "A PARAMETER in a BRIDGE block is a parameter of the "
                    "conversion, and the block has no "
                    f"{'OUTPUT' if stmt.is_waste else 'INPUT'} line.",
                    stmt.local_params[0].line)
            return {}
        outer = getattr(self, "_process_params", {})
        self._process_params = {}
        self.runtime.push_scope()
        try:
            formulas, values = {}, {}
            for let in stmt.local_params:
                self._at(let.line)
                if let.name.lower() in self._process_params:
                    raise BasicError(f"'{let.name}' is set twice in the "
                                     f"block.", let.line)
                value = self._eval(let.expr)
                if not isinstance(value, (int, float)) \
                        or isinstance(value, bool):
                    raise BasicError(f"Parameter '{let.name}' must be a "
                                     f"number", let.line)
                self.runtime.set_var(let.name, value)
                values[let.name] = float(value)
                if self._expr_is_variable(let.expr):
                    formulas[let.name] = self._expr_to_formula(let.expr)
                self._process_params[let.name.lower()] = let.name

            def amount(expr, what):
                self._at(stmt.line)
                value = self._eval(expr)
                if not isinstance(value, (int, float)) \
                        or isinstance(value, bool):
                    raise BasicError(f"The {what} amount must be a number.",
                                     stmt.line)
                if value <= 0:
                    raise BasicError(
                        f"The {what} amount is {value}: a bridge passes on "
                        f"a positive amount.", stmt.line, rule="BR-06")
                formula = (self._expr_to_formula(expr)
                           if self._expr_is_variable(expr) else None)
                if formula is None:
                    self._note_let_values(expr)
                return float(value), formula

            provider_amount, provider_formula = amount(stmt.provider_amount,
                                                       "provider's")
            own_amount, own_formula = (
                amount(stmt.own_amount, "bridge's")
                if stmt.own_amount is not None else (1.0, None))
        finally:
            self.runtime.pop_scope()
            self._process_params = outer
        # globals the formulas use become openLCA global parameters
        names = {k.lower() for k in values}
        for formula in [provider_formula, own_formula, *formulas.values()]:
            for var in self._referenced_globals(formula or ""):
                if var.lower() not in names:
                    self._sync_global(var, stmt.line)
        return {
            "provider_amount": provider_amount,
            "provider_unit": stmt.provider_unit,
            "provider_formula": provider_formula,
            "own_amount": own_amount,
            "own_formula": own_formula,
            "parameters": [dict({"name": n, "value": values[n]},
                                **({"formula": formulas[n]}
                                   if n in formulas else {}))
                           for n in values],
        }

    def _rename_bridge(self, stmt, name: str, folder: str):
        """MAKE BRIDGE ... RENAME: the block again, under a new short
        name ('BRIDGE | Cement (2) | kg')."""
        parts = [p.strip() for p in name.split("|")]
        short = parts[1] if len(parts) >= 3 else name
        new_short = self._new_name(
            "bridge", short,
            lambda n: bool(self.bridge.process_candidates(
                self._bridge_name(n, stmt.unit, stmt.line))), stmt.line)
        new = self._bridge_name(new_short, stmt.unit, stmt.line)
        self.out.write(f"  '{name}' exists in {folder or '(root)'}: this "
                       f"one is made as '{new}'.")
        self._remember_rename("bridge", name, new)
        return self._exec_bridge(dataclasses.replace(
            stmt, name=StringLiteral(new), if_exists=""))

    def _bridge_must_match(self, bridge_id: str, name: str, provider_id,
                           second_id, line: int):
        """A BRIDGE block run again leaves the bridge as it is. If the
        block now names another provider, the bridge would go on
        passing the old one through without a word: that is an error,
        as for a changed PROCESS block."""
        wanted = [p for p in (provider_id, second_id) if p]
        if not wanted:
            return
        st = self.bridge.process_structure(bridge_id)
        if "error" in st:
            # could not be checked: the bridge is not used (0.6.3)
            raise BasicError(
                f"MAKE BRIDGE \"{name}\": the bridge exists, and which "
                f"provider it passes on could not be read ({st['error']}).",
                line, hint="Check that openLCA is running, then run the "
                           "block again.", rule="CB-02")
        have = {link["provider_id"]: link["provider"]
                for link in st["links"]}
        missing = [p for p in wanted if p not in have]
        if not missing:
            return

        def label(pid):
            info = self.bridge.describe_process(pid)
            if info is None:
                return pid
            where = f" [{info['location']}]" if info.get("location") else ""
            return f"'{info['name']}'{where}"

        now = (", ".join(label(p) for p in have) if have else "no provider")
        raise BasicError(
            f"MAKE BRIDGE \"{name}\": the bridge exists and passes on {now}, "
            f"not {' and '.join(label(p) for p in missing)} as this block "
            f"says.", line,
            hint=f"The bridge was not changed. To point it at another "
                 f"process: EDIT PROCESS \"{name}\" / UPDATE INPUT \"flow "
                 f"name\" PROVIDER \"{missing[0]}\" / END EDIT (each / is "
                 f"a new line; SHOW PROCESS \"{name}\" shows the flow "
                 f"name). Or CONFIRM DELETE ON, DELETE PROCESS \"{name}\" "
                 f"and run the block again. Either way, build the product "
                 f"systems that use the bridge again and VALIDATE them.", rule="CB-02")

    def _exec_process(self, stmt: ProcessStmt):
        self._require_bridge(stmt.line)
        name = self._eval_str(stmt.name)
        folder = self._eval_str(stmt.folder) if stmt.folder else self.runtime.process_folder
        self._refuse_background_folder(folder or "", "FOLDER", stmt.line)
        description = self._eval_str(stmt.description) if stmt.description else ""
        location = self._eval_str(stmt.location) if stmt.location else None
        flow_schema = self._eval_str(stmt.flow_schema) if stmt.flow_schema else None
        process_schema = self._eval_str(stmt.process_schema) if stmt.process_schema else None
        epd = self.runtime.epd if self.runtime.epd_module else None
        if epd is not None:
            name, folder = epd.begin_process(stmt, name)

        # Handle READ INPUTS FROM DATA. Work on a copy so running the
        # same PROCESS twice (e.g. in a loop) doesn't pile up exchanges.
        ex_list = list(stmt.exchanges)
        if stmt.read_data:
            while self.runtime.has_data():
                flow_name = self.runtime.read_data()
                amount = self.runtime.read_data()
                unit = self.runtime.read_data()
                ex = ExchangeDef(
                    direction="INPUT",
                    flow_name=StringLiteral(str(flow_name)),
                    amount=NumberLiteral(float(amount)),
                    unit=str(unit),
                )
                ex_list.append(ex)

        # Is it there already? IF EXISTS on the line, or SET IF EXISTS,
        # decides before anything is built (0.5.2)
        self._exists_choice = None
        policy = self._exists_policy(stmt) if epd is None else ""
        if policy in ("USE", "PAUSE", "RENAME") and self._process_there(
                name, folder):
            choice = self._on_exists("process", name, folder, stmt.line,
                                     policy)
            if choice == "USE":
                self.out.write(f"  Process exists: {name} in "
                               f"{folder or '(root)'}. Used as it is (IF "
                               f"EXISTS USE): the block was not compared "
                               f"with it.")
                return
            name = self._rename_process(name, folder, stmt.line)
        # Local LETs inside the PROCESS block must be visible to the
        # exchange amounts, so evaluate them into a temporary scope.
        self._flows_made = []
        self._direct_background = []
        self._last_created = None
        self._exists_stmt = stmt if epd is None else None
        try:
            try:
                done = self._exec_process_body(
                    stmt, name, folder, description, location, flow_schema,
                    process_schema, ex_list)
            except UseExisting:
                self.out.write(f"  Process exists: {name}. Used as it is.")
                return
            except RebuildAs as again:
                self._exists_stmt = None
                self._flows_made = []
                self._last_created = None
                name = again.name
                done = self._exec_process_body(
                    stmt, name, folder, description, location, flow_schema,
                    process_schema, ex_list)
            self._lint_direct_background()
            created = self._last_created
            if epd is not None:
                epd.end_process(stmt, created)
            elif created and not created.get("already_existed"):
                self._declare(created["process_id"], stmt)
            return done
        except BasicError as e:
            self._direct_background = None
            self._exists_stmt = None
            if self._flows_made:
                made = ", ".join(f'"{n}"' for n in self._flows_made)
                note = (f"The process was not created. Flows this block "
                        f"had already created stay in the database "
                        f"({made}); running the block again reuses them.")
                raise BasicError(e.message, e.line or stmt.line,
                                 hint=f"{e.hint} {note}".strip(),
                                 rule=e.rule) from None
            raise

    def _process_folder_of(self, name: str):
        """The folder of the process a system is made from, or None if
        it can't be told (the engine then reports what is wrong)."""
        try:
            found = self.bridge.resolve_process_strict(name)
            if "error" in found:
                return None
            info = self.bridge.describe_process(found["process_id"])
        except Exception:
            return None
        category = ((info or {}).get("category") or "").strip("/")
        return category or None

    def _default_build_folder(self, stmt):
        """With no SET PROCESS FOLDER (or SET FOLDER), what a program
        makes goes in '00: Default folder', not at the top of the
        database, and a NOTE says so once. A FOLDER on the line, or
        an EPD (which has its own), is left as it is."""
        rt = self.runtime
        if rt.process_folder or getattr(stmt, "folder", None) is not None \
                or getattr(rt, "epd", None):
            return
        if isinstance(stmt, SystemStmt):
            return      # a system goes with its process (0.6.2)
        rt.process_folder = DEFAULT_FOLDER
        if not rt.flow_folder:
            rt.flow_folder = DEFAULT_FOLDER
        self.out.write(f'  NOTE: No folder specified, so in "{DEFAULT_FOLDER}". '
                       f'SET FOLDER "00: My model" puts it in a folder of '
                       f'your own.')

    def _process_there(self, name: str, folder: str) -> bool:
        return any(in_folder(c["category"], folder)
                   for c in self.bridge.process_candidates(name))

    def _rename_process(self, name: str, folder: str, line: int) -> str:
        """The new name for a process MAKE ... RENAME builds. Its
        product flow, named like the process, is renamed with it, so the
        two processes do not make the same product."""
        new = self._new_name(
            "process", name,
            lambda n: bool(self.bridge.process_candidates(n)
                           or self.bridge.flow_candidates(n, "")), line)
        self.out.write(f"  '{name}' exists in {folder or '(root)'}: this "
                       f"one is made as '{new}'.")
        self._remember_rename("process", name, new)
        return new

    def _process_exists_choice(self, name, folder, line, matches,
                               differences):
        """At the point a block is found to match, or differ from, the
        process that is there: USE stops the block, RENAME starts it
        again under a new name, PAUSE (or one that differs, where nobody
        can be asked) is an error."""
        stmt = getattr(self, "_exists_stmt", None)
        if stmt is None:
            if matches is False:
                self._block_differs_error(name, folder, differences, line)
            return
        self._exists_stmt = None
        policy = self._exists_policy(stmt)
        if (matches is False and policy in ("", "ASK")
                and not self._attended()):
            self._block_differs_error(name, folder, differences, line)
        choice = self._on_exists("process", name, folder, line, policy,
                                 matches, differences)
        if choice == "RENAME":
            raise RebuildAs(self._rename_process(name, folder, line))
        if matches is False:
            raise UseExisting()

    def _exec_process_body(self, stmt, name, folder, description, location,
                           flow_schema, process_schema, ex_list):
        self.runtime.push_scope()
        outer_params = getattr(self, "_process_params", {})
        self._process_params = {}    # lower case -> spelling
        local_formulas = {}
        try:
            for let_stmt in stmt.local_params:
                self._at(let_stmt.line)
                first = self._process_params.get(let_stmt.name.lower())
                if first is not None and first != let_stmt.name:
                    raise BasicError(
                        f"'{let_stmt.name}' and '{first}' are one parameter "
                        f"in openLCA, which ignores case.", let_stmt.line,
                        hint=f"Spell it '{first}' each time.")
                self.runtime.set_var(let_stmt.name,
                                     self._eval(let_stmt.expr))
                # A LET that uses another parameter (of this block, or a
                # global one) is a dependent parameter: openLCA works it
                # out from its formula, so a scenario on the parameter it
                # uses changes it too
                if self._expr_is_variable(let_stmt.expr):
                    local_formulas[let_stmt.name] = self._expr_to_formula(
                        let_stmt.expr)
                self._process_params[let_stmt.name.lower()] = let_stmt.name
            plan = {}

            def before_writing(checked):
                plan.update(self._make_process_fields(stmt, ex_list,
                                                      checked))
                self._no_new_flows_for_an_existing_process(
                    stmt, name, folder, ex_list, checked)

            exchanges = self._build_exchanges(
                stmt, folder, ex_list, fields_check=before_writing)
            local_values = {n: self.runtime.get_var(n) for n in
                            (l.name for l in stmt.local_params)}
        finally:
            self.runtime.pop_scope()
            self._process_params = outer_params

        # Build parameter dicts from local LET statements
        parameters = []
        param_names = set()
        for let_stmt in stmt.local_params:
            val = local_values[let_stmt.name]
            if not isinstance(val, (int, float)):
                raise BasicError(
                    f"Parameter '{let_stmt.name}' must be a number",
                    let_stmt.line or stmt.line)
            entry = {"name": let_stmt.name, "value": float(val)}
            if let_stmt.name in local_formulas:
                entry["formula"] = local_formulas[let_stmt.name]
            parameters.append(entry)
            param_names.add(let_stmt.name)

        # Top-level variables used in exchange formulas become openLCA
        # GLOBAL parameters (not per-process copies), so a variable
        # shared by several processes is one parameter, and scenarios
        # and sensitivity change it everywhere. Local LETs above stay
        # process-scope and take precedence inside this process.
        ex_lines = [ex.line or stmt.line for ex in ex_list]
        uses = [(ex_dict.get("formula", ""), ex_line)
                for ex_dict, ex_line in zip(exchanges, ex_lines)]
        uses += [(local_formulas[l.name], l.line or stmt.line)
                 for l in stmt.local_params if l.name in local_formulas]
        for formula, use_line in uses:
            if formula:
                self._at(use_line)
                for var_name in self._referenced_globals(formula):
                    if var_name not in param_names:
                        self._sync_global(var_name, use_line)
        self._at(stmt.line)

        done = self._create_process(
            stmt, name, folder, exchanges, parameters, description,
            location, flow_schema, process_schema, ex_lines=ex_lines,
            param_lines=[l.line or stmt.line for l in stmt.local_params])
        created = self._last_created
        if plan and created and not created.get("already_existed"):
            self._write_process_fields(created["process_id"], plan,
                                       stmt.line)
        if created and created.get("already_existed"):
            # The block must still say what the database holds
            self._block_must_match(
                created["process_id"], name, folder, exchanges, parameters,
                description, location, flow_schema, process_schema,
                plan, stmt)
        return done

    def _no_new_flows_for_an_existing_process(self, stmt, name, folder,
                                              ex_list, checked):
        """Called after the look-up pass and before anything is
        written. If the process exists and the block would create a
        flow that is not in the database, the block has changed: say
        so now, before the flow is made."""
        same = [c for c in self.bridge.process_candidates(name)
                if in_folder(c["category"], folder)]
        if not same:
            return
        new = []
        for ex, ex_dict in zip(ex_list, checked):
            if ex_dict.get("flow_id") != "(to be created)":
                continue
            flow_name = ex_dict.get("flow_name", "")
            if self.bridge.flow_candidates(
                    flow_name, ex_dict.get("new_flow_folder", "")):
                continue                      # MAKE FLOW will reuse it
            word = "INPUT" if ex_dict.get("is_input") else "OUTPUT"
            new.append(f'{word} MAKE FLOW "{flow_name}" would create a flow '
                       f'that is not in the database, so it is not in the '
                       f'process either.')
        if new:
            self._block_differs(name, folder, new, stmt.line)

    def _block_differs(self, name, folder, differences, line,
                       what="MAKE PROCESS"):
        if what == "MAKE PROCESS":
            self._process_exists_choice(name, folder, line, False,
                                        differences)
            return
        self._block_differs_error(name, folder, differences, line, what)

    def _block_differs_error(self, name, folder, differences, line,
                             what="MAKE PROCESS"):
        shown = differences[:MAX_DIFFERENCES]
        listing = "\n".join(f"    - {d}" for d in shown)
        if len(differences) > len(shown):
            listing += (f"\n    ... and {len(differences) - len(shown)} "
                        f"more")
        n = len(differences)
        raise BasicError(
            f"{what} \"{name}\": a process of that name exists in "
            f"{folder or '(root)'} and differs from this block in "
            f"{n} place{'s' if n != 1 else ''}:\n{listing}", line,
            hint=f"The process was not changed. To change it, use EDIT "
                 f"PROCESS \"{name}\" ... END EDIT. To build it again from "
                 f"this block, CONFIRM DELETE ON and DELETE PROCESS "
                 f"\"{name}\" first, then build its product systems again. "
                 f"IF EXISTS USE on the MAKE line uses the one that is "
                 f"there; IF EXISTS RENAME makes this one under a new "
                 f"name.", rule="CB-01")

    def _block_must_match(self, process_id, name, folder, exchanges,
                          parameters, description, location, flow_schema,
                          process_schema, fields, stmt, what="MAKE PROCESS",
                          line=None):
        """A block run again for a process that exists is a quiet no-op
        when nothing in it has changed, and an error that lists the
        differences when something has. (It used to warn and leave the
        old process, so the results came from a model the program no
        longer described.)"""
        line = line or stmt.line
        documentation = (provenance_documentation(stmt.provenance)
                         if stmt is not None else None)
        result = self.bridge.process_block_differences(
            process_id, name, folder, exchanges, parameters or None,
            description, location, flow_schema, process_schema,
            fields or None, documentation)
        if "error" in result:
            raise BasicError(
                f"{what} \"{name}\": the process exists, and the block "
                f"could not be compared with it: {result['error']}", line,
                rule="CB-01")
        differences = list(result["differences"])
        if stmt is not None:
            differences += self._declared_differences(process_id, stmt)
        if not differences:
            if what == "MAKE PROCESS":
                self._process_exists_choice(name, folder, line, True, [])
            self.out.write(f"  Process exists and matches this block: "
                           f"{name} (nothing changed)")
            return
        self._block_differs(name, folder, differences, line, what)

    def _declared_differences(self, process_id: str, stmt) -> list:
        """The DATA, CONTROL and RATING lines of a block against what
        the stored process declares."""
        tags = provenance_tags(stmt.provenance, self._eval_str)
        tags.update(self._rating_tags(stmt.ratings))
        if getattr(stmt, "control", None):
            tags["control"] = stmt.control
        if not tags:
            return []
        got = self.bridge.get_process_tags(process_id, TAG_PREFIX)
        stored = got.get("tags", {}) if "error" not in got else {}
        norm = lambda v: None if v in (None, "") else str(v).replace(",", ";")
        words = {"data": "DATA", "source": "DATA ... SOURCE",
                 "provider": "DATA ... PROVIDER", "year": "DATA ... YEAR",
                 "reason": "DATA ... REASON", "share": "DATA ... SHARE",
                 "control": "CONTROL"}
        out = []
        for key, value in tags.items():
            if norm(value) == norm(stored.get(key)):
                continue
            if key.startswith("rating_"):
                aspect = key[len("rating_"):]
                label = ("RATING " + aspect.replace("_reason", "").upper()
                         + (" ... REASON" if key.endswith("_reason") else ""))
            else:
                label = words.get(key, key)
            out.append(f"{label}: {norm(stored.get(key)) or 'nothing'} in "
                       f"the database and {norm(value) or 'nothing'} in the "
                       f"block.")
        return out

    def _referenced_globals(self, formula: str) -> list:
        """Top-level variables named in a formula (whole words only,
        so 'mass' doesn't match 'cement_mass')."""
        names = {n for n in self.runtime.get_numeric_globals()
                 if self.runtime.is_parameter(n)} | set(
            self.runtime.var_exprs)
        return [n for n in sorted(names)
                if re.search(rf"(?<![A-Za-z0-9_]){re.escape(n)}(?![A-Za-z0-9_])",
                             formula, re.IGNORECASE)]

    def _sync_global(self, name: str, line: int, _chain=(), force=False):
        """Create or update the openLCA global parameter for a
        top-level variable. Derived variables become formula
        parameters, with their inputs synced first."""
        if name in _chain:
            raise BasicError(
                f"Circular definition: {' -> '.join(_chain + (name,))}", line)

        expr = self.runtime.var_exprs.get(name)
        if expr is not None:
            formula = self._expr_to_formula(expr)
            for dep in self._referenced_globals(formula):
                if dep != name:
                    self._sync_global(dep, line, _chain + (name,))
            desired = ("formula", formula)
        else:
            val = self.runtime.get_var(name)
            if not isinstance(val, (int, float)) or isinstance(val, bool):
                raise BasicError(
                    f"'{name}' is used in an exchange but isn't a number",
                    line)
            desired = ("value", float(val))

        previous = self.runtime.synced_globals.get(name)
        if previous == desired and not force:
            self._sync_uncertainty(name, line)
            return

        if desired[0] == "formula":
            result = self.bridge.create_global_parameter(
                name, formula=desired[1])
            self._emit("create_global_parameter", result)
        else:
            result = self.bridge.create_global_parameter(
                name, value=desired[1])
            self._emit("create_global_parameter", result)
        if "error" in result:
            raise BasicError(f"Global parameter '{name}': "
                             f"{result['error']}", line,
                             hint=result.get("hint", ""))
        if result.get("renamed_from") is not None:
            self.out.write(
                f"  NOTE: the global parameter '{result['renamed_from']}' "
                f"is now spelt '{name}', as the program spells it (openLCA "
                f"ignores case, and a space at the end of a name is easy to "
                f"miss). The same parameter: its id is unchanged.")

        # Warn when overwriting a global this session didn't create:
        # it may belong to another model in the same database
        prev = result.get("previous") or {}
        norm = lambda f: re.sub(r"\s+", "", f or "")
        if desired[0] == "formula":
            really_changed = norm(prev.get("formula")) != norm(desired[1])
        else:
            really_changed = (bool(prev.get("formula"))
                              or prev.get("value") != desired[1])
        if (previous is None and result.get("already_existed")
                and really_changed):
            was = prev.get("formula") or prev.get("value")
            self.out.write(f"  NOTE: global parameter '{name}' already existed "
                  f"(was {was}) and has been updated. Other models in "
                  f"this database that use it will change too.")
        self.runtime.synced_globals[name] = desired
        self._sync_uncertainty(name, line)
        # the EPD's results were worked out with the old value
        epd = self.runtime.epd
        if previous is not None and previous != desired and epd is not None \
                and epd.results:
            epd._reset_progress()
            self.out.write(f"  NOTE: the EPD '{epd.name}' was calculated "
                           f"with the old value of {name}. Its checks and "
                           f"results are set aside: run EPD CHECK and EPD "
                           f"CALCULATE again.")

    def _check_overridable(self, names, what: str, line: int):
        """Derived variables are calculated by openLCA; point users at
        the inputs instead of silently ignoring the override."""
        for n in names:
            expr = self.runtime.var_exprs.get(n)
            if expr is not None:
                deps = self._referenced_globals(self._expr_to_formula(expr))
                raise BasicError(
                    f"'{n}' is calculated from {' and '.join(deps)}, so it "
                    f"can't be set in a {what}. Change "
                    f"{' or '.join(deps)} instead.", line, rule="PS-01")

    def _build_exchanges(self, stmt: ProcessStmt, folder: str,
                         ex_list: list, fields_check=None) -> list:
        """Resolve the exchanges of a PROCESS or EDIT block.

        Done twice: a first pass that looks everything up but creates
        nothing, so a wrong name on any line stops the block before a
        single flow is written; then the real pass. fields_check is
        called between the two with the exchanges as the first pass
        found them, to check the block's other lines (uncertainty,
        costs, allocation and so on) before anything is written."""
        if (fields_check is not None
                or any(ex.is_new or not ex.direction_compartment
                       for ex in ex_list)):
            real_out, self.out = self.out, _QuietSink(self.out)
            try:
                checked = self._resolve_exchanges(stmt, folder, ex_list,
                                                  check_only=True)
                if fields_check is not None:
                    fields_check(checked)
            finally:
                self.out = real_out
        return self._resolve_exchanges(stmt, folder, ex_list)

    def _resolve_exchanges(self, stmt, folder: str, ex_list: list,
                           check_only: bool = False) -> list:
        exchanges = []
        for ex in ex_list:
            # errors below report this exchange's own line
            line = ex.line or stmt.line
            self._at(line)
            if (ex.legacy_new and not check_only
                    and "NEW" not in self.runtime.deprecation_shown):
                self.runtime.deprecation_shown.add("NEW")
                self.out.write("  NOTE: INPUT NEW and OUTPUT NEW are deprecated. Use "
                      "INPUT MAKE FLOW and OUTPUT MAKE FLOW instead; the old "
                      "form will be removed in a future version.")
            given = self._eval_str(ex.flow_name)
            flow_name = self._renamed("flow", given)
            if flow_name == given:
                # a process's product flow is renamed with it
                flow_name = self._renamed("process", given)
            unit = ex.unit

            # Determine flow type. New foreground flows go in the
            # SET FLOW FOLDER if one is set, else the process folder.
            flow_type = "product"
            category = self.runtime.flow_folder or folder
            if ex.is_product:
                flow_type = "product"
            elif ex.is_waste:
                flow_type = "waste"
            elif ex.direction_compartment:
                flow_type = "elementary"
                search_cats = COMPARTMENT_CATEGORIES[ex.direction_compartment]
                category = search_cats[0]   # where a NEW flow is created
            elif ex.direction == "OUTPUT":
                flow_type = "product"

            # Resolve the flow: find existing or create new
            flow_id = None
            provider_id = None

            if ex.is_new and check_only:
                self._require_family(line, "MAKE FLOW")
                flow_id = "(to be created)"

            elif ex.is_new:
                # NEW keyword: always create a fresh flow
                prop = ex.extras.get("property") if ex.extras else None
                flow_result = self.bridge.create_flow(
                    flow_name, unit, category, flow_type,
                    flow_property=(self._eval_str(prop)
                                   if prop is not None else None))
                if "error" in flow_result:
                    raise BasicError(
                        f"Flow '{flow_name}': {flow_result['error']}",
                        line, hint=flow_result.get("hint"))
                flow_id = flow_result["flow_id"]
                if not flow_result.get("already_existed"):
                    self._made_flow(flow_name)
                    if flow_type == "elementary":
                        self._own_emission(flow_id, flow_name)
                elif flow_type == "elementary":
                    self._note_elementary(flow_id, flow_name)

            elif ex.direction_compartment:
                # Elementary flow (TO AIR, TO WATER, etc.)
                # Never try process lookup; search flows by category
                flow_match = self.bridge.find_flow(
                    flow_name, unit, search_cats, strict=True)
                if flow_match:
                    flow_id = flow_match["flow_id"]
                    if not check_only:
                        self._note_elementary(flow_id, flow_name)
                    if flow_match.get("ambiguous"):
                        self.out.write(f"  NOTE: '{flow_name}' exists in "
                              f"{flow_match['ambiguous']} sub-compartments; "
                              f"using {flow_match['category']}")
                else:
                    raise BasicError(
                        f"Elementary flow '{flow_name}' not found under "
                        f"{' or '.join(repr(c) for c in search_cats)}. "
                        f"FIND FLOW \"{flow_name}\" shows the names and "
                        f"categories in your database. Check the name matches your "
                        f"database, or use NEW to create it (note: "
                        f"new elementary flows have no characterisation "
                        f"factors and will contribute zero to impacts).",
                        line)

            else:
                # Product/waste flow: find existing process or flow.
                # USE FLOW skips the process lookup; USE PROCESS
                # insists on one (it's how you get a provider).
                location_filter = (self._eval_str(ex.location)
                                   if ex.location else "")
                flow_folder = (self._eval_str(ex.flow_folder)
                               if ex.flow_folder else "")
                if flow_folder and ex.use_type != "FLOW":
                    raise BasicError(
                        "FOLDER picks between flows, so it goes with "
                        "USE FLOW", line,
                        hint=("Write INPUT USE FLOW \"name\", amount, unit "
                              "FOLDER \"path\". To pick between processes "
                              "use LOCATION or PROVIDER."))
                if ex.use_type == "FLOW":
                    if location_filter:
                        raise BasicError(
                            "LOCATION picks between processes, so it "
                            "can't be used with USE FLOW", line)
                    proc_match = None
                else:
                    proc_match = self.bridge.find_process_qref_flow(
                        flow_name, location_filter)
                if proc_match and "error" in proc_match:
                    raise BasicError(proc_match["error"], line, rule=proc_match.get("rule", ""))
                if not proc_match and ex.use_type == "PROCESS":
                    raise BasicError(
                        f"No process found matching '{flow_name}'. "
                        f"FIND PROCESS shows the names in your database, "
                        f"or use USE FLOW to link a flow without a "
                        f"provider.", line)
                if proc_match:
                    flow_id = proc_match["flow_id"]
                    provider_id = proc_match["process_id"]
                    if proc_match.get("ambiguous") and not ex.provider:
                        # Never pick between same-named processes
                        self._ambiguous_process(
                            proc_match["process_name"], location_filter,
                            line, self.bridge.process_candidates(
                                proc_match["process_name"], location_filter))
                    if not ex.provider:
                        self._note_provider(provider_id, folder, line,
                                            check_only, ex.unit or "")
                else:
                    # Try to find a flow by name directly: a UUID,
                    # then FOLDER if given, then by name.
                    flow_match = (self.bridge.flow_by_id(flow_name)
                                  if _UUID_RE.match(flow_name) else None)
                    if flow_match:
                        pass
                    elif flow_folder:
                        flow_match = self.bridge.find_flow_in_folder(
                            flow_name, flow_folder)
                        if "error" in flow_match:
                            raise BasicError(
                                flow_match["error"], line,
                                hint=(f"FIND FLOW \"{flow_name}\" shows "
                                      f"which folders it is in."))
                    else:
                        flow_match = self.bridge.find_flow(
                            flow_name, unit, category)
                    if flow_match and flow_match.get("ambiguous"):
                        # Never pick between same-named flows
                        scope = flow_folder
                        cands = self.bridge.flow_candidates(
                            flow_name, flow_folder)
                        if not flow_folder and category:
                            local = self.bridge.flow_candidates(
                                flow_name, category)
                            if len(local) > 1:
                                cands, scope = local, category
                        self._ambiguous_flow(flow_name, scope, line, cands)
                    if flow_match and location_filter:
                        raise BasicError(
                            f"LOCATION was given, but '{flow_name}' "
                            f"matched a flow rather than a process, so "
                            f"there is no provider to choose between",
                            line)
                    if flow_match:
                        flow_id = flow_match["flow_id"]
                        self._refuse_background_only_flow(
                            flow_id, flow_name, folder, line, ex.unit or "")
                    else:
                        # Nothing found
                        if ex.direction == "INPUT":
                            raise BasicError(
                                f"No process or flow found matching "
                                f"'{flow_name}'. Check the spelling, "
                                f"or use INPUT MAKE FLOW to create a "
                                f"new flow.",
                                line)
                        else:
                            # An OUTPUT that matches nothing used to
                            # create the flow with a note. A misspelt
                            # name then made a second flow without a
                            # word, so it is an error, as for INPUT.
                            kind = (", PRODUCT" if ex.is_product
                                    else ", WASTE" if ex.is_waste else "")
                            raise BasicError(
                                f"No flow is called '{flow_name}', and an "
                                f"OUTPUT line does not create one.", line,
                                hint=f"To create it, write OUTPUT MAKE FLOW "
                                     f"\"{flow_name}\", amount, "
                                     f"{unit or 'unit'}{kind}. If the flow "
                                     f"should exist already, FIND FLOW "
                                     f"\"{flow_name}\" shows the names in "
                                     f"the database.", rule="FL-01")

            # Build exchange dict
            ex_dict = {
                "flow_id": flow_id,
                "flow_name": flow_name,
                "unit": unit,
                "is_input": ex.direction == "INPUT",
                "is_qref": ex.is_product,
            }
            if check_only:
                # where a MAKE FLOW line would put its flow
                ex_dict["new_flow_folder"] = category
                # the kind of flow, for the checks on the block's
                # other lines: a flow that exists says so itself
                known = (self.bridge.flow_info(flow_id)
                         if flow_id and flow_id != "(to be created)" else {})
                ex_dict["flow_type"] = known.get("type") or flow_type
                ex_dict["view_name"] = known.get("name") or flow_name

            # Set provider if we found a matching process
            if provider_id:
                ex_dict["provider_id"] = provider_id

            # Pedigree scores (checked against the FLOW SCHEMA by the
            # engine) and a per-line comment, both optional
            if ex.pedigree is not None:
                ex_dict["dq_entry"] = (ex.pedigree if isinstance(ex.pedigree, str)
                                       else "(" + ";".join(str(n) for n in ex.pedigree) + ")")
            if ex.comment is not None:
                ex_dict["comment"] = self._eval_str(ex.comment)

            # Handle amount: explicit formula, variable reference, or bare number
            if ex.formula:
                ex_dict["formula"] = self._eval_str(ex.formula)
                given = self._eval(ex.amount)
                if isinstance(given, (int, float)):
                    ex_dict["amount"] = float(given)
            elif self._expr_is_variable(ex.amount):
                # Expression contains variables: pass as formula, with
                # the value it has now as the amount openLCA shows until
                # it works the formula out again
                ex_dict["formula"] = self._expr_to_formula(ex.amount)
                now = self._eval(ex.amount)
                if isinstance(now, (int, float)):
                    ex_dict["amount"] = float(now)
            else:
                # Bare number: auto-parametrised by the engine
                ex_dict["amount"] = float(self._eval(ex.amount))
                self._note_let_values(ex.amount)

            # Explicit provider overrides auto-detected one. It must
            # identify exactly one process (UUID or unique name).
            if ex.provider:
                prov_str = self._eval_str(ex.provider)
                prov = self.bridge.resolve_process_strict(prov_str)
                if "error" in prov:
                    hint = (" Or use LOCATION \"code\" on this line instead "
                            "of PROVIDER." if prov.get("ambiguous") else "")
                    raise BasicError(f"PROVIDER: {prov['error']}{hint}",
                                     line, rule=prov.get("rule", ""))
                ex_dict["provider_id"] = prov["process_id"]
                self._note_provider(prov["process_id"], folder, line,
                                    check_only, ex.unit or "")

            exchanges.append(ex_dict)
        return exchanges

    def _build_folders(self, folder: str = "") -> list:
        """The folders this program builds in: the process folder, the
        flow folder, the folders made with CDIR or MKDIR, and the
        folder of the active EPD. A process outside them (and not a
        bridge) is a background process."""
        rt = self.runtime
        tops = []
        for path in (folder, rt.process_folder, rt.flow_folder):
            if path:
                tops.append(path.strip("/").split("/")[0].lower())
        tops.extend(p.strip("/").lower() for p in rt.pending_folders if p)
        epd = getattr(rt, "epd", None)
        if epd is not None:
            tops.append(epd.folder.strip("/").lower())
        # a background folder is never the program's own
        return [t for t in tops if not is_background_folder(t)]

    def _refuse_background_folder(self, folder: str, command: str,
                                  line: int):
        if "\\" in folder:
            raise BasicError(
                f"{command}: '{folder}' has a \\ in it. openLCA folders are "
                f"separated by /, and a \\ would become part of a folder's "
                f"name.", line, hint='For example: "00: My model/bridges"')
        if any(part.strip() in (".", "..") for part in folder.split("/")):
            raise BasicError(
                f"{command}: '{folder}' has a . or .. folder in it. openLCA "
                f"has no such folders: give the whole path from the top.",
                line, hint='For example: "00: My model/bridges"')
        if is_background_folder(folder):
            raise BasicError(
                f"{command} refused: '{folder}' is a background folder.",
                line, hint=BACKGROUND_HINT, rule="DB-01")

    def _refuse_background_entity(self, etype: str, entity_id: str,
                                  name: str, command: str, line: int):
        """Background data is not edited, linked into, moved or deleted.
        (PARAMETERISE may change a background process, with CONFIRM: it
        is for varying a market mix's shares, and changes no result until
        a parameter is varied. EDIT FLOW may add a flow property.)"""
        import olca_schema as o
        cls = {"process": o.Process, "flow": o.Flow,
               "product_system": o.ProductSystem}.get(etype.lower())
        if cls is None:
            cls = getattr(o, "".join(w.capitalize() for w in
                                     etype.replace("_", " ").split()), None)
        if cls is None or not entity_id:
            return
        try:
            d = self.bridge.client.get_descriptor(cls, entity_id)
        except Exception as e:
            # not known whether it is background: nothing is changed
            # (0.6.3: a failed read let the change go ahead)
            raise BasicError(
                f"{command} refused: whether '{name}' is background data "
                f"could not be read ({e}).", line,
                hint="Check that openLCA is running, then try again.",
                rule="DB-02") from None
        if d is None:
            # 0.6.4: not found, so not known to be the model's
            raise BasicError(
                f"{command} refused: '{name}' could not be read, so whether "
                f"it is background data is not known.", line,
                hint="Check the name with FIND, then try again.",
                rule="DB-02")
        category = getattr(d, "category", "") or ""
        if is_background_folder(category):
            raise BasicError(
                f"{command} refused: '{name}' is background data, in "
                f"'{category}'.", line, hint=BACKGROUND_HINT, rule="DB-02")

    def _is_own_process(self, info: dict, folder: str = "") -> bool:
        """True for a bridge, a process this session built, or a
        process in one of the program's build folders."""
        if self._is_bridge(info["name"], info["category"]):
            return True
        if info["id"] in self.runtime.built_processes:
            return True
        if is_background_folder(info["category"] or ""):
            return False
        # a model's own folders start with '00:' (the course and the
        # templates name them so): a process in any of them can feed
        # another directly, whichever folder this program builds in
        # (0.5.2)
        if (info["category"] or "").strip("/").startswith(OWN_PREFIX):
            return True
        category = (info["category"] or "").strip("/").lower()
        tops = self._build_folders(folder)
        if not (folder or self.runtime.process_folder):
            # no process folder: the program builds at the top level
            if not category:
                return True
        return any(category == top or category.startswith(top + "/")
                   for top in tops)

    def _require_bridged(self, provider_id: str, folder: str, line: int,
                         unit: str = ""):
        """Every background input goes through a bridge. There is no
        opt-out: a bridge keeps each background choice in one place and
        named, and the data quality split depends on it."""
        info = self.bridge.describe_process(provider_id)
        if info is None:
            return info
        if self._is_own_process(info, folder):
            self._note_other_own_folder(info, folder)
            return info
        if getattr(self, "_editing_bridge", False):
            return info
        unit = unit or "unit"
        raise BasicError(
            f"'{info['name']}' is a background process: it is outside the "
            f"folders this program builds in, and not in a folder of your "
            f"own (one whose name starts with '{OWN_PREFIX}'). Every "
            f"background input goes through a bridge.", line,
            hint=f"Write the bridge first, then use it: MAKE BRIDGE \"short "
                 f"name\", {unit} / PROVIDER \"{info['id']}\" / END BRIDGE, "
                 f"then INPUT USE PROCESS \"BRIDGE | short name | {unit}\", "
                 f"amount, {unit}. (Each / is a new line.) HELP BRIDGE has "
                 f"the details.", rule="BR-01")

    def _note_other_own_folder(self, info: dict, folder: str = ""):
        """A process from another of the user's 00: folders links
        directly, which is easy to do by mistake (a name that matches
        someone else's model): say so, once for each process (0.6.1)."""
        if info["id"] in self.runtime.built_processes:
            return
        if self._is_bridge(info["name"], info["category"]):
            return
        theirs = (info["category"] or "").strip("/")
        if not theirs.startswith(OWN_PREFIX):
            return
        low = theirs.lower()
        tops = self._build_folders(folder) or [DEFAULT_FOLDER.lower()]
        if any(low == top or low.startswith(top + "/") for top in tops):
            return
        here = (folder or self.runtime.process_folder
                or DEFAULT_FOLDER).strip("/")
        if isinstance(self.out, _QuietSink):
            return      # the look-up pass; the real pass says it
        noted = self.__dict__.setdefault("_noted_other_folders", set())
        if info["id"] in noted:
            return
        noted.add(info["id"])
        self.out.write(
            f"  NOTE: '{info['name']}' is in '{theirs}', another of your "
            f"00: folders, so it is used directly (no bridge). If you "
            f"meant a process of your own in '{here}', check the name.")

    def _refuse_background_only_flow(self, flow_id: str, flow_name: str,
                                     folder: str, line: int, unit: str = ""):
        """USE FLOW names a flow with no provider, and SYSTEM links it to
        whatever process makes it. If only background processes make
        it, that is a background input with no bridge, so it is refused
        as INPUT USE PROCESS of a background process is."""
        if getattr(self, "_editing_bridge", False):
            return
        try:
            import olca_schema as o
            providers = self.bridge.client.get_providers(
                o.Ref(id=flow_id, ref_type=o.RefType.Flow))
        except Exception as e:
            # not known who makes it: not linked unchecked (0.6.4)
            raise BasicError(
                f"Which processes make '{flow_name}' could not be read "
                f"({e}), so whether USE FLOW would link background data "
                f"with no bridge is not known.", line,
                hint="Check that openLCA is running, then try again.",
                rule="BR-02") from None
        if not providers:
            return
        for tf in providers:
            prov = getattr(tf, "provider", None)
            if prov is None:
                continue
            info = self.bridge.describe_process(prov.id)
            if info is None:
                continue            # not read: not taken as your own
            if self._is_own_process(info, folder):
                return              # one of your own processes makes it
        unit = unit or "unit"
        first = providers[0].provider
        raise BasicError(
            f"'{flow_name}' is made only by background processes "
            f"({len(providers)}, such as '{first.name}'). With USE FLOW, "
            f"SYSTEM would link one of them straight into your process, "
            f"with no bridge.", line,
            hint=f"Write a bridge to the provider you mean: MAKE BRIDGE \"short "
                 f"name\", {unit} / PROVIDER \"uuid\" / END BRIDGE, then "
                 f"INPUT USE PROCESS \"BRIDGE | short name | {unit}\", "
                 f"amount, {unit}. FIND PROCESS lists the providers. (Each "
                 f"/ is a new line.)", rule="BR-02")

    def _note_provider(self, provider_id: str, folder: str, line: int,
                       check_only: bool, unit: str = ""):
        """Check the provider an INPUT or OUTPUT line names: a
        background process has to come through a bridge, and inside an
        EPD module the EPD's own rules apply as well (see
        workflows/epd.py)."""
        epd = getattr(self.runtime, "epd", None)
        if epd is not None and self.runtime.epd_module:
            info = self.bridge.describe_process(provider_id)
            if info is not None:
                epd.check_provider(info, line)
            return
        editing = getattr(self, "_editing_process", None)
        if epd is not None and editing and self._epd_check_into(
                editing, provider_id, line):
            return
        self._require_bridged(provider_id, folder, line, unit)

    def _epd_check_into(self, process_id: str, provider_id: str,
                        line: int) -> bool:
        """EDIT PROCESS and LINK give a process of an EPD's module a new
        provider: the EPD's provider rules (EPD-08, EPD-14) apply as
        inside its MODULE block (0.6.4). True when they were applied."""
        epd = getattr(self.runtime, "epd", None)
        if epd is None:
            return False
        info = self.bridge.describe_process(process_id)
        if info is None or not epd.in_folder(info["category"]):
            return False
        from .workflows.epd import MODULE_ORDER
        code = info["category"].strip("/").split("/")[-1].upper()
        if code not in MODULE_ORDER:
            return False
        provider = self.bridge.describe_process(provider_id)
        if provider is None:
            return False
        control = epd._tags(process_id).get("control", "")
        direct = epd._control_of(code, control)
        saved = (self.runtime.epd_module, epd.current)
        self.runtime.epd_module = code
        epd.current = {"module": code, "name": info["name"],
                       "direct": direct,
                       "control": "DIRECT" if direct else "NONE"}
        try:
            epd.check_provider(provider, line)
        finally:
            self.runtime.epd_module, epd.current = saved
        return True

    def _lint_direct_background(self):
        """Kept for callers: background inputs are errors now, so there
        is nothing left to note."""
        self._direct_background = None

    @staticmethod
    def _engine_error_line(message: str, ex_lines, param_lines, default: int) -> int:
        """The engine numbers the exchange or parameter it objects to
        ("Exchange 2: ..."). Turn that into the line it was written on."""
        m = re.match(r"(Exchange|Parameter) (\d+)\b", message or "")
        if m:
            lines = ex_lines if m.group(1) == "Exchange" else param_lines
            index = int(m.group(2))
            if lines and 0 <= index < len(lines):
                return lines[index]
        return default

    def _made_flow(self, name: str):
        made = getattr(self, "_flows_made", None)
        if made is not None and name not in made:
            made.append(name)

    def _create_process(self, stmt, name, folder, exchanges, parameters,
                        description, location, flow_schema,
                        process_schema, ex_lines=None, param_lines=None):
        result = self.bridge.create_process(
            name, folder, exchanges, parameters or None,
            description, location, flow_schema, process_schema)
        self._emit("create_process", result)

        if "error" in result:
            # Put the engine's wording into olcaBASIC terms
            msg = result["error"].replace(
                "Set flow_schema.",
                'Add a FLOW SCHEMA "name" line to the PROCESS block '
                '(FIND DQ SYSTEM "" lists the names).')
            raise BasicError(msg, self._engine_error_line(
                result["error"], ex_lines, param_lines, stmt.line),
                rule=result.get("rule", ""))

        self._last_created = result
        if result.get("process_id"):
            self.runtime.built_processes.add(result["process_id"])
        if result.get("already_existed", False):
            # _block_must_match says what happens next
            return
        ex_count = result.get("exchange_count", 0)
        p_count = result.get("parameter_count", 0)
        self.out.write(f"  Process created: {name} "
              f"({ex_count} exchanges, {p_count} parameters)")

    def _declare(self, process_id: str, stmt) -> bool:
        """Store what the DATA and CONTROL lines of a PROCESS or EDIT
        block declare, as tags on the process. True if there were any."""
        tags = provenance_tags(stmt.provenance, self._eval_str)
        tags.update(self._rating_tags(stmt.ratings))
        if stmt.control:
            tags["control"] = stmt.control
        if not tags:
            return False
        done = self.bridge.set_process_tags(
            process_id, tags, TAG_PREFIX,
            provenance_documentation(stmt.provenance))
        if "error" in done:
            raise BasicError(done["error"], stmt.line, rule=done.get("rule", ""))
        return True

    def _rating_tags(self, ratings) -> dict:
        """The tags RATING lines become, checked against the scale of
        the active EPD's programme (EN 15804+A2 Annex E otherwise)."""
        if not ratings:
            return {}
        epd = self.runtime.epd
        levels, clause = en15804.DQ_LEVELS, en15804.CLAUSE_DQ_SCHEME
        if epd is not None and epd.profile is not None:
            levels = epd.profile.dq_levels
        return rating_tags(ratings, self._eval_str, levels, clause)

    def _exec_epd_sensitivity(self, stmt):
        self._require_bridge(stmt.line)
        epd = self._require_epd(stmt.line, "EPD SENSITIVITY")
        if self.runtime.epd_module:
            raise BasicError(
                f"EPD SENSITIVITY cannot run inside MODULE "
                f"{self.runtime.epd_module}.", stmt.line,
                hint="Close the module with END MODULE first.")
        groups = [{"name": self._eval_str(g["name"]), "params": g["params"],
                   "line": g["line"]} for g in stmt.groups]
        epd.sensitivity(stmt.line, stmt.percent, groups,
                        self._eval_str(stmt.save)
                        if stmt.save is not None else "")

    def _exec_epd_document(self, stmt):
        self._require_bridge(stmt.line)
        epd = self._require_epd(stmt.line, "EPD DOCUMENT")
        if self.runtime.epd_module:
            raise BasicError(
                f"EPD DOCUMENT cannot run inside MODULE "
                f"{self.runtime.epd_module}.", stmt.line,
                hint="Close the module with END MODULE first.")

        def number(expr, key, ln):
            value = self._eval(expr)
            try:
                return float(value)
            except (TypeError, ValueError):
                raise BasicError(f"{key} needs a number, got '{value}'.", ln)

        lines = []
        for e in stmt.lines:
            key, ln = e["key"], e["line"]
            args = []
            for n, arg in enumerate(e["args"]):
                if isinstance(arg, (bool, float, int)) or arg == "NONE":
                    args.append(arg)          # parsed already
                elif key in ("CONTENT", "PACKAGING") and n == 1:
                    args.append(number(arg, key, ln))
                elif key in ("MASS PER UNIT", "AREA DENSITY", "THICKNESS",
                             "LINEAR DENSITY", "DENSITY"):
                    args.append(number(arg, key, ln))
                else:
                    args.append(self._eval_str(arg))
            lines.append(dict(e, args=args))
        epd.document(stmt.line, self._eval_str(stmt.filename), lines)

    # ── EPD workflow ─────────────────────────────────────

    def _require_epd(self, line: int, command: str):
        epd = self.runtime.epd
        if epd is None:
            raise BasicError(
                f"{command} needs an EPD, and none is defined in this "
                f"session.", line,
                hint='Define one first: EPD "name" ... END EPD. HELP EPD '
                     'shows the block, and NEW FROM TEMPLATE '
                     '"epd_skeleton" AS "my_epd.baslca" writes a starting '
                     'point.')
        return epd

    def _exec_epd_command(self, stmt):
        command = stmt.command
        if command == "CLOSE":
            if self.runtime.epd is None:
                self.out.write("  No EPD is active.")
            else:
                self.out.write(f"  EPD '{self.runtime.epd.name}' closed. "
                               f"What it built stays in the database.")
            self.runtime.epd = None
            self.runtime.epd_module = ""
            return
        if command == "STATUS" and self.runtime.epd is None:
            self.out.write("  No EPD is active. EPD \"name\" ... END EPD "
                           "defines one.")
            return
        self._require_bridge(stmt.line)
        epd = self._require_epd(stmt.line, f"EPD {command}")
        if self.runtime.epd_module:
            raise BasicError(
                f"EPD {command} cannot run inside MODULE "
                f"{self.runtime.epd_module}.", stmt.line,
                hint="Close the module with END MODULE first.")
        if command == "SYSTEMS":
            epd.systems(stmt.line)
        elif command == "CHECK":
            epd.check(stmt.line, stmt.skip,
                      self._eval_str(stmt.argument) if stmt.skip else "")
        elif command == "CALCULATE":
            epd.calculate(stmt.line)
        elif command == "DATA QUALITY":
            epd.data_quality(
                stmt.line,
                self._eval_str(stmt.parameter_set)
                if stmt.parameter_set is not None else "",
                self._eval_str(stmt.from_file)
                if stmt.from_file is not None else "")
        elif command == "DQ SHEET":
            epd.dq_sheet(stmt.line, self._eval_str(stmt.argument))
        elif command == "DQ TABLE":
            epd.dq_table(stmt.line, self._eval_str(stmt.argument))
        elif command == "EXPORT MODEL":
            epd.export_model(stmt.line, self._eval_str(stmt.argument))
        elif command == "REPORT":
            epd.report(stmt.line, self._eval_str(stmt.argument),
                       stmt.location_based)
        elif command == "SAVE":
            epd.save(stmt.line, stmt.replace,
                     {k: self._eval_str(v) for k, v in stmt.options.items()})
        elif command == "STATUS":
            epd.status()

    BACKUP_WARNING = (
        "This changes the process in the database for good. It cannot be "
        "undone without restoring a backup of the database.")

    ALL_NEEDS_A_PERSON = (
        "PARAMETERISE ... ALL asks twice before it writes anything, so it "
        "only runs in the olcaBASIC terminal with a person there to "
        "answer. Without ALL, elementary flows are left alone and CONFIRM "
        "is enough.")

    def _confirm_parameterise_all(self, name: str, n: int, elementary: int,
                                  line: int):
        """ALL rewrites every fixed amount, emissions and resources
        included. It asks twice, and only a person can answer: in a
        Session (and so through the MCP) it is refused."""
        self.out.write(
            f"  PARAMETERISE ... ALL will replace {n} fixed amounts in "
            f"'{name}' with parameters, {elementary} of them elementary "
            f"flows (emissions and resources).")
        self.out.write(f"  {self.BACKUP_WARNING}")
        first = self._ask("  Are you sure? Type YES to go on: ", line,
                          self.ALL_NEEDS_A_PERSON, rule="PE-01")
        if first.strip().upper() != "YES":
            raise BasicError("PARAMETERISE ... ALL cancelled. Nothing was "
                             "changed.", line)
        self.out.write(
            f"  All {n} amounts will be rewritten in the database, and "
            f"there is no going back without a backup.")
        second = self._ask("  Are you really sure? Type PARAMETERISE to go "
                           "ahead: ", line, self.ALL_NEEDS_A_PERSON,
                           rule="PE-01")
        if second.strip().upper() not in ("PARAMETERISE", "PARAMETERIZE"):
            raise BasicError("PARAMETERISE ... ALL cancelled. Nothing was "
                             "changed.", line)

    def _exec_parameterise(self, stmt):
        """PARAMETERISE PROCESS "name" CONFIRM: turn the fixed amounts
        of a process into parameters. Refused without CONFIRM."""
        self._require_bridge(stmt.line)
        ref = self._eval_str(stmt.target)
        location = self._eval_str(stmt.location) if stmt.location else ""
        candidates = self.bridge.process_candidates(ref, location)
        if len(candidates) > 1:
            self._ambiguous_process(ref, location, stmt.line, candidates)
        if candidates:
            process_id, name = candidates[0]["id"], candidates[0]["name"]
        else:
            found = self.bridge.describe_process(ref)       # a UUID
            if found is None:
                where = f" at LOCATION \"{location}\"" if location else ""
                raise BasicError(
                    f"No process is called '{ref}'{where}.", stmt.line,
                    hint=f"Give the full name or the UUID. FIND PROCESS "
                         f"\"{ref}\" lists what matches.")
            process_id, name = found["id"], found["name"]

        plan = self.bridge.parameterise_process(process_id, True,
                                                stmt.all_flows)
        if "error" in plan:
            raise BasicError(plan["error"], stmt.line, rule=plan.get("rule", ""))
        n = plan["parameterised"]
        if n == 0:
            kinds = ("exchange" if stmt.all_flows
                     else "product or waste exchange")
            self.out.write(f"  Nothing to parameterise in '{name}': it has no "
                           f"{kinds} with a fixed amount.")
            return
        amounts = f"{n} fixed amount{'s' if n != 1 else ''}"
        if not stmt.confirm:
            location_part = f' LOCATION "{location}"' if location else ""
            all_part = " ALL" if stmt.all_flows else ""
            raise BasicError(
                f"PARAMETERISE PROCESS refused without CONFIRM. It would "
                f"replace {amounts} in '{name}' with parameters. "
                f"{self.BACKUP_WARNING}", stmt.line,
                hint=f"Back up the database in openLCA first. Then: "
                     f"PARAMETERISE PROCESS \"{ref}\"{location_part}"
                     f"{all_part} CONFIRM", rule="PE-01")
        if stmt.all_flows:
            elementary = sum(1 for p in plan["parameters"]
                             if p.get("elementary"))
            self._confirm_parameterise_all(name, n, elementary, stmt.line)
        self.out.write(f"  WARNING: {self.BACKUP_WARNING}")
        result = self.bridge.parameterise_process(process_id, False,
                                                  stmt.all_flows)
        self._emit("parameterise_process", result)
        if "error" in result:
            raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))
        self.out.write(f"  Parameterised: {name}")
        self._mark_stale(process_id, name, "PARAMETERISE")
        self.out.write(f"  {amounts} replaced with parameters. Each "
                       f"parameter holds the amount it replaced, so results "
                       f"are unchanged until one is varied.")
        for p in result["parameters"][:20]:
            self.out.write(f"    {p['name']} = {_fmt_num(p['value'])} "
                           f"({p['flow']}, {p['unit']})")
        if n > 20:
            self.out.write(f"    ... and {n - 20} more (SHOW PROCESS "
                           f"\"{name}\" PARAMS lists them all)")
        left = []
        if result["already_formula"]:
            left.append(f"{result['already_formula']} already had a formula")
        if result["elementary_left"]:
            left.append(f"{result['elementary_left']} elementary flows are "
                        f"left as fixed amounts")
        if left:
            self.out.write("  Not changed: " + "; ".join(left) + ".")
        self.bridge.refresh_caches()

    def _exec_new_from_template(self, stmt):
        """NEW FROM TEMPLATE "name" AS "file": copy a template that
        ships with olcaBASIC into the working folder."""
        from . import templates
        name = self._eval_str(stmt.template).strip()
        target = self._eval_str(stmt.filename).strip()
        source = templates.read(name)
        if source is None:
            raise BasicError(
                f"There is no template called '{name}'.", stmt.line,
                hint="Templates: " + ", ".join(
                    f'"{n}"' for n in templates.names()) + ".")
        if not target:
            raise BasicError("NEW FROM TEMPLATE needs a file name after AS.",
                             stmt.line)
        if "." not in os.path.basename(target):
            target += ".baslca"
        if os.path.exists(target):
            raise BasicError(
                f"'{target}' already exists, and NEW FROM TEMPLATE does "
                f"not write over a file.", stmt.line,
                hint="Choose another name, or remove the file first.")
        with open(target, "w", encoding="utf-8", newline="\n") as f:
            f.write(source)
        self.out.write(f"  Template '{name}' copied to {target}")
        self.out.write(f"  Edit it, then: RUN \"{target}\"")

    def _exec_system(self, stmt: SystemStmt):
        self._require_bridge(stmt.line)
        rebuilt = ""
        proc_ref = self._renamed("process",
                                 self._eval_str(stmt.process_ref))
        folder = self._eval_str(stmt.folder) if stmt.folder else None
        self._refuse_background_folder(folder or "", "FOLDER", stmt.line)
        if folder is None:
            # with no FOLDER on the line the system goes in its
            # process's folder, said explicitly so openLCA does not
            # choose (0.6.2: with no folder set, a rebuilt system was
            # said to go in '00: Default folder', away from its process)
            folder = self._process_folder_of(proc_ref)
        linking = stmt.linking.lower()
        target_amount = float(self._eval(stmt.target_amount)) if stmt.target_amount else 1.0
        target_unit = stmt.target_unit or None
        target_prop = self._eval_str(stmt.target_property) if stmt.target_property else None

        self._defaults(stmt)
        self.out.write(f"  Creating product system from: {proc_ref}...")
        sets, groups = self._system_specs(stmt.parameter_sets,
                                          stmt.analysis_groups)
        cutoff = None
        if stmt.cutoff is not None:
            cutoff = self._number(stmt.cutoff, "CUTOFF", stmt.line)
            if not 0 <= cutoff < 1:
                raise BasicError(
                    f"CUTOFF is a fraction from 0 to below 1 (got "
                    f"{cutoff:g}).", stmt.line,
                    hint="For example CUTOFF 0.001 leaves out supply "
                         "chains that give less than 0.1% of the product.")
        result = self.bridge.create_system(
            proc_ref, linking, target_amount, target_unit,
            target_prop, folder, prefer=stmt.prefer.lower() or None,
            cutoff=cutoff)
        self._emit("create_system", result)

        if "error" in result:
            if result.get("partial"):
                # openLCA made the system but the engine could not
                # finish setting it up
                raise BasicError(
                    f"The product system for '{proc_ref}' was created, but "
                    f"setting it up did not finish ({result['error']}).",
                    stmt.line,
                    hint=f"Run VALIDATE \"{proc_ref}\" to see what state "
                         f"it is in. If it is not usable: DELETE SYSTEM "
                         f"\"{proc_ref}\", then MAKE SYSTEM \"{proc_ref}\" "
                         f"again.")
            raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))

        sys_name = result.get("system_name", proc_ref)
        renamed = False
        if result.get("already_existed", False):
            policy = self._exists_policy(stmt)
            choice = self._on_exists("system", sys_name,
                                     result.get("category", ""), stmt.line,
                                     policy or "")
            if choice == "RENAME":
                taken = {d.name for d in self.bridge.client.get_descriptors(
                    o.ProductSystem)}
                new = self._new_name("system", sys_name,
                                     lambda n: n in taken, stmt.line)
                self.out.write(f"  Product system '{sys_name}' exists: this "
                               f"one is made as '{new}'.")
                self._remember_rename("system", sys_name, new)
                result = self.bridge.create_system(
                    proc_ref, linking, target_amount, target_unit,
                    target_prop, folder, prefer=stmt.prefer.lower() or None,
                    cutoff=cutoff, system_name=new)
                self._emit("create_system", result)
                if "error" in result:
                    raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))
                sys_name = result.get("system_name", new)
                renamed = True
        if result.get("already_existed", False):
            if policy == "USE" or self._attended():
                self.out.write(f"  Product system exists: {sys_name}. Used "
                               f"as it is. VALIDATE \"{sys_name}\" checks "
                               f"it.")
            else:
                self.out.write(
                    f"  WARNING: product system '{sys_name}' already exists "
                    f"and was reused as it is. If the process changed, "
                    f"DELETE SYSTEM \"{sys_name}\" first to rebuild it, or "
                    f"put IF EXISTS RENAME on the MAKE SYSTEM line. "
                    f"VALIDATE \"{sys_name}\" checks the one that is there.")
        else:
            self.out.write(f"  System created: {sys_name}")
            if sys_name != proc_ref and not renamed:
                self.out.write(
                    f"  NOTE: openLCA named the system '{sys_name}', not "
                    f"'{proc_ref}'. Use that name in VALIDATE, CALCULATE "
                    f"and the rest.")
            self._forget_validation(result.get("system_id", ""))
            self._system_rebuilt(result.get("system_id", ""))
            rebuilt = result.get("system_id", "")
        if result.get("warnings"):
            for w in result["warnings"]:
                self.out.write(f"  WARNING: {w}")
        if sets or groups:
            try:
                self._write_system_fields(
                    result.get("system_id") or sys_name, stmt.line,
                    parameter_sets=sets or None,
                    analysis_groups=groups or None)
            except BasicError as e:
                raise BasicError(
                    e.message, e.line,
                    hint=(f"{e.hint} The product system '{sys_name}' "
                          f"exists; its parameter sets and analysis groups "
                          f"were not written. Correct the block and put "
                          f"them in EDIT SYSTEM \"{sys_name}\" ... END "
                          f"EDIT.").strip(), rule=e.rule) from None
        if rebuilt and self._revalidate_entry(sys_name, rebuilt) is not None:
            self._validate_rebuilt(rebuilt, sys_name)

    def _validate_rebuilt(self, system_id: str, name: str):
        """A system built again after one of its processes changed is
        checked straight away, so CALCULATE need not wait for VALIDATE."""
        result = self._validate(system_id, False, "rebuilt after a change")
        if "error" in result:
            return          # CALCULATE asks for VALIDATE, as before
        self._record_validation(result)
        if result.get("valid", True):
            self.out.write(f"  NOTE: '{name}' was built again after a "
                           f"change, so VALIDATE ran: passed.")
            return
        problems = "; ".join(
            f["message"] for f in result.get("findings", [])
            if f.get("severity") == "error") or "it has errors"
        self.out.write(f"  WARNING: '{name}' was built again after a "
                       f"change, so VALIDATE ran: did not pass "
                       f"({problems}). Calculations on it are refused "
                       f"until it is fixed.")

    def _exec_montecarlo(self, stmt: MonteCarloStmt):
        self._require_bridge(stmt.line)
        system = self._renamed("system", self._eval_str(stmt.system))
        method = self._method(self._eval_str(stmt.method), stmt.line)
        self._require_valid(system, stmt.line, "MONTECARLO",
                            method=method, allocation=stmt.allocation)
        self._defaults(stmt, RUNS=stmt.runs)
        # With nothing uncertain in the foreground, two trial runs that
        # agree mean every run would: that is refused before the runs.
        has = self._foreground_uncertainty(system, stmt.line)
        self.out.write(f"  Monte Carlo ({stmt.runs} runs): {system}...")
        result = self.bridge.monte_carlo(
            system, method, stmt.runs, stmt.allocation,
            trial=not has["has_uncertainty"])
        self._emit("monte_carlo", result)
        if result.get("no_uncertainty"):
            raise BasicError(
                f"MONTECARLO refused: nothing in '{system}' is uncertain. "
                f"No exchange or parameter of its {has['processes']} "
                f"foreground process{'es' if has['processes'] != 1 else ''} "
                f"has an uncertainty distribution, and two trial runs gave "
                f"the same results, so every run would be the same.",
                stmt.line,
                hint="Give the uncertain amounts a distribution: add "
                     "UNCERTAINTY LOGNORMAL gm, gsd (or NORMAL mean, sd; "
                     "TRIANGLE min, mode, max; UNIFORM min, max) to an "
                     "INPUT or OUTPUT line, or to a PARAMETER. HELP MAKE PROCESS "
                     "has the details.", rule="UN-01")
        if "error" in result:
            raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))
        self.runtime.store_results(result, "montecarlo")
        self._write_montecarlo(result, has.get("has_uncertainty", False))

    def _write_montecarlo(self, result: Dict, foreground_uncertain: bool):
        """The statistics as a table, with what the reader needs to know
        about them: too few runs for percentiles, and where the spread
        comes from."""
        stats = result.get("statistics") or {}
        n = result.get("iterations", 0)
        self.out.write(f"  System: {result.get('system', '')}   Method: "
                       f"{result.get('method', '')}   Runs: {n}")

        def num(v):
            return "-" if v is None else f"{v:.4g}"
        head = (f"  {'Impact category':<50}  {'Unit':<12}  {'Mean':>10}  "
                f"{'SD':>10}  {'CV %':>6}  {'Min':>10}  {'P5':>10}  "
                f"{'Median':>10}  {'P95':>10}  {'Max':>10}")
        self.out.write(head)
        self.out.write("  " + "-" * (len(head) - 2))
        for name in sorted(stats):
            st = stats[name]
            shown = name if len(name) <= 50 else name[:47] + "..."
            self.out.write(
                f"  {shown:<50}  {str(st.get('unit', ''))[:12]:<12}  "
                f"{num(st.get('mean')):>10}  {num(st.get('std_dev')):>10}  "
                f"{st.get('cv_pct', 0):>6.1f}  {num(st.get('min')):>10}  "
                f"{num(st.get('p5')):>10}  {num(st.get('median')):>10}  "
                f"{num(st.get('p95')):>10}  {num(st.get('max')):>10}")
        if n < 20:
            self.out.write(f"  NOTE: P5 and P95 need 20 runs or more; "
                           f"{n} runs give only a rough idea of the spread.")
        elif n < 1000:
            self.out.write(f"  NOTE: {n} runs. For results you report, "
                           f"1,000 or more is usual.")
        if not foreground_uncertain:
            self.out.write("  NOTE: nothing in your own processes has an "
                           "uncertainty distribution, so all of this spread "
                           "comes from the background database.")
        if result.get("warning"):
            self.out.write(f"  WARNING: {result['warning']}")

    def _exec_scenario(self, stmt: ScenarioStmt):
        """Accumulate a scenario definition."""
        overrides = {}
        for let_stmt in stmt.overrides:
            self._at(let_stmt.line)
            self._check_overridable([let_stmt.name], "SCENARIO",
                                    let_stmt.line or stmt.line)
            val = self._eval(let_stmt.expr)
            if not isinstance(val, (int, float)) or isinstance(val, bool):
                raise BasicError(
                    f"'{let_stmt.name}' must be set to a number in a "
                    f"SCENARIO, not {val!r}.", let_stmt.line or stmt.line)
            overrides[let_stmt.name] = float(val)
        self.runtime.scenarios[stmt.name] = overrides

    def _exec_run_scenarios(self, stmt: RunScenariosStmt):
        self._require_bridge(stmt.line)
        system = self._renamed("system", self._eval_str(stmt.system))
        method = self._method(self._eval_str(stmt.method), stmt.line)
        self._require_valid(system, stmt.line, "RUN SCENARIOS",
                            method=method, allocation=stmt.allocation)
        self._defaults(stmt)

        shown = self._shown_categories(stmt.categories, method, stmt.line)
        if stmt.from_system:
            self._run_stored_scenarios(stmt, system, method, shown)
            return

        if stmt.from_csv:
            # CSV-based scenarios
            csv_path = self._eval_str(stmt.from_csv)
            save_to = self._eval_str(stmt.save_to) if stmt.save_to else ""
            self.out.write(f"  Running scenarios from {csv_path}...")
            result = self.bridge.run_scenarios_csv(
                system, method, csv_path, save_to, stmt.allocation)
            self._emit("run_scenarios_csv", result)
        else:
            # Use accumulated SCENARIO blocks
            scenarios = self.runtime.scenarios
            if not scenarios:
                raise BasicError(
                    "No scenarios defined. Use SCENARIO blocks before "
                    "RUN SCENARIOS.", stmt.line)
            self.out.write(f"  Running {len(scenarios)} scenarios...")
            result = self.bridge.run_scenarios(
                system, method, scenarios, stmt.allocation)
            self._emit("run_scenarios", result)

        if "error" in result:
            raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))

        self.runtime.store_results(result, "scenarios")
        self.out.write(format_scenarios(result, shown))

        # Clear accumulated scenarios after running
        self.runtime.scenarios.clear()

    def _exec_sensitivity(self, stmt: SensitivityStmt):
        self._require_bridge(stmt.line)
        system = self._renamed("system", self._eval_str(stmt.system))
        method = self._method(self._eval_str(stmt.method), stmt.line)
        self._require_valid(system, stmt.line, "SENSITIVITY",
                            method=method, allocation=stmt.allocation)
        self._defaults(stmt)
        shown = self._shown_categories(stmt.categories, method, stmt.line)

        if stmt.from_csv:
            csv_path = self._eval_str(stmt.from_csv)
            save_to = self._eval_str(stmt.save_to) if stmt.save_to else ""
            self.out.write(f"  Running sensitivity from {csv_path}...")
            result = self.bridge.run_sensitivity_csv(
                system, method, csv_path, stmt.variation_pct,
                save_to, stmt.allocation)
            self._emit("run_sensitivity_csv", result)
        else:
            params = list(stmt.parameters)
            lines = list(stmt.parameter_lines or [])
            for name, line in self._vary_all(stmt, system):
                if name.lower() not in {p.lower() for p in params}:
                    params.append(name)
                    lines.append(line)
            for i, pname in enumerate(params):
                self._check_overridable(
                    [pname], "SENSITIVITY",
                    lines[i] if i < len(lines) else stmt.line)
            self.out.write(f"  Sensitivity +/-{stmt.variation_pct}% on "
                  f"{len(params)} parameters...")
            result = self.bridge.run_sensitivity(
                system, method, params, stmt.variation_pct,
                stmt.allocation)
            self._emit("run_sensitivity", result)

        if "error" in result:
            raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))

        self.runtime.store_results(result, "sensitivity")
        self.out.write(format_sensitivity(result, shown))

    def _vary_all(self, stmt: SensitivityStmt, system: str) -> list:
        """The parameters VARY ALL IN PROCESS "name" and VARY ALL "text"
        stand for: the system's input parameters of that process, or
        whose names contain the text. Those at 0 are left out (20% of 0
        is 0), and olcaBASIC's own numbered amounts (p01_...) too."""
        if not stmt.vary_all:
            return []
        result = self.bridge.get_system_parameters(system)
        if "error" in result:
            raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))
        every = [q for q in result.get("parameters", [])
                 if not re.match(r"^p\d{2}_", q["name"])]
        out, zero = [], []
        for spec in stmt.vary_all:
            line = spec["line"]
            if "process" in spec:
                proc = self._eval_str(spec["process"])
                hits = [q for q in every
                        if q.get("scope", "").lower() == proc.lower()]
                if not hits:
                    names = sorted({q["scope"] for q in every
                                    if q.get("scope") != "global"})
                    raise BasicError(
                        f"No process in '{system}' called '{proc}' has a "
                        f"parameter.", line,
                        hint=("The processes with parameters: "
                              + "; ".join(names[:10])) if names else "")
                what = f"process '{proc}'"
            else:
                text = self._eval_str(spec["text"])
                hits = [q for q in every if text.lower() in q["name"].lower()]
                if not hits:
                    raise BasicError(f"No parameter of '{system}' has "
                                     f"'{text}' in its name.", line)
                what = f"names with '{text}'"
            for q in hits:
                value = q.get("value") or 0.0
                if value == 0:
                    if q["name"] not in zero:
                        zero.append(q["name"])
                    continue
                if q["name"].lower() not in {n.lower() for n, _ in out}:
                    out.append((q["name"], line))
        if zero:
            self.out.write(f"  NOTE: left out, at 0 ({stmt.variation_pct:g}% of 0 is 0): "
                           f"{', '.join(zero)}")
        if not out:
            raise BasicError("Every parameter VARY ALL found is 0, so there "
                             "is nothing to vary.", stmt.line)
        return out

    def _exec_validate(self, stmt: ValidateStmt):
        self._require_bridge(stmt.line)
        ref = self._renamed("system", self._eval_str(stmt.system))
        self.out.write(f"  Validating: {ref}...")
        result = self._validate(ref, stmt.with_calc, "VALIDATE")
        self._emit("validate_system", result)
        if "error" in result:
            raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))
        # the bridge rule, read from the database, as CALCULATE reads it:
        # a system that would be refused there does not pass here
        sid = result.get("system_id")
        if sid:
            loose = self.bridge.system_unbridged(sid, self._build_folders())
            if "error" in loose:
                # not known whether it keeps the bridge rule: it does
                # not pass (0.6.4: it passed)
                result["valid"] = False
                self.out.write(f"  Whether background processes are linked "
                               f"with no bridge could not be read "
                               f"({loose['error']}).")
            elif loose.get("unbridged"):
                result["valid"] = False
                shown = loose["unbridged"][:5]
                more = len(loose["unbridged"]) - len(shown)
                self.out.write("  Background processes linked straight into "
                               "your own, with no bridge:")
                for u in shown:
                    self.out.write(f"    {u}")
                if more > 0:
                    self.out.write(f"    ... and {more} more")
        self._record_validation(result)
        self.out.write(format_validation(result))
        if not result.get("valid", True):
            self.out.write(
                f"  WARNING: '{result.get('system', ref)}' did not pass. "
                f"Calculations on it are refused in this session until it "
                f"is fixed (or deleted and rebuilt) and VALIDATE passes.")
        else:
            self.out.write(
                "  The model is structurally sound; whether its results "
                "are plausible is for a person to judge.")

    def _exec_extract(self, stmt: ExtractStmt):
        self._require_bridge(stmt.line)
        folder = self._eval_str(stmt.folder)
        self.out.write(f"  Extracting: {folder}...")
        result = self.bridge.extract_model(folder)
        self._emit("extract_model", result)
        if "error" in result:
            raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))
        self.out.write(format_extract(result))

    def _exec_audit(self, stmt: AuditStmt):
        self._require_bridge(stmt.line)
        folder = self._eval_str(stmt.folder)
        self.out.write(f"  Auditing: {folder}...")
        result = self.bridge.audit_model(folder)
        self._emit("audit_model", result)
        if "error" in result:
            raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))
        self.out.write(format_audit(result))

    def _exec_save_results(self, stmt: SaveResultsStmt):
        if not self.runtime.last_results:
            self.out.write("  No results to save.")
            return
        filename = self._eval_str(stmt.filename)
        csv_str = results_to_csv(
            self.runtime.last_results,
            self.runtime.last_results_type)
        kept = getattr(self.runtime, "impact_results", None)
        if not csv_str.strip() and kept and kept[0]:
            # after RESULT TREE (or another listing SAVE RESULTS can't
            # write) save the impacts of the last CALCULATE, which is
            # what the results are to a reader (0.6.2)
            shown = self.runtime.last_results_type or "the last listing"
            csv_str = results_to_csv(*kept)
            if csv_str.strip():
                self.out.write(
                    f"  NOTE: SAVE RESULTS writes impacts; the {shown} "
                    f"result is not saved, so these are the impacts of the "
                    f"last {'RUN SCENARIOS' if kept[1] == 'scenarios' else 'CALCULATE'}.")
        if not csv_str.strip():
            raise BasicError(
                f"SAVE RESULTS doesn't support "
                f"{self.runtime.last_results_type} results yet", stmt.line)
        # newline="" stops Windows writing blank rows between lines
        with open(filename, "w", newline="", encoding="utf-8") as f:
            f.write(csv_str)
        self.out.write(f"  Results saved to {filename}")

    def _exec_delete(self, stmt: DeleteStmt):
        self._require_bridge(stmt.line)
        ref = self._eval_str(stmt.ref)
        if not stmt.entity_type:
            raise BasicError("Say what to delete.", stmt.line,
                             hint='DELETE PROCESS "name", DELETE SYSTEM '
                                  '"name" or DELETE FLOW "name"')
        if stmt.entity_type == "FOLDER":
            if stmt.with_contents:
                self._clear_folder(ref, stmt.line)
            self._delete_folder(ref, stmt.line)
            return
        etype = stmt.entity_type.lower()
        if etype == "system":
            etype = "product_system"

        # The engine deletes by UUID, so resolve the name first.
        # (Passing the name always came back 'not found'.)
        target = self.bridge.resolve_entity_strict(etype, ref)
        if "error" in target:
            raise BasicError(target["error"], stmt.line, rule=target.get("rule", ""))
        if target.get("not_found"):
            self.out.write(f"  Not found: {ref} (nothing to delete)")
            return
        if etype in ("process", "flow"):
            self._refuse_background_entity(etype, target.get("id", ""),
                                           target.get("name", ref), "DELETE",
                                           stmt.line)
        if etype == "process":
            # A system that holds the process would link to nothing
            held = self.bridge.systems_containing(target["id"])
            if "error" in held:
                # not known whether a system holds it (0.6.4: it was
                # deleted anyway)
                raise BasicError(
                    f"Could not check which product systems hold "
                    f"'{target['name']}' ({held['error']}), so it was not "
                    f"deleted.", stmt.line,
                    hint="Check that openLCA is running, then try again.",
                    rule="DB-04")
            names = [s["name"] for s in held.get("systems", [])]
            if names:
                listed = ", ".join(f'"{n}"' for n in names[:5]) + (
                    f" and {len(names) - 5} more" if len(names) > 5 else "")
                raise BasicError(
                    f"'{target['name']}' is in product system"
                    f"{'s' if len(names) != 1 else ''} {listed}, so it was "
                    f"not deleted: {'they' if len(names) != 1 else 'it'} "
                    f"would link to a process that no longer exists.",
                    stmt.line,
                    hint="Delete the system first (CONFIRM DELETE ON, "
                         f"DELETE SYSTEM \"{names[0]}\"), or build it "
                         "again without the process.", rule="DB-03")

        slow_asked = False
        if etype == "flow":
            # Deleting a flow that is still used leaves processes and
            # impact categories broken, so look for uses first. A flow of
            # the user's own (one olcaBASIC made, or a product or waste
            # flow in a model folder) is looked for in the user's own
            # processes and methods only: background data was there
            # first and is not edited, so it cannot hold one. A
            # background flow is looked for everywhere, which is slow.
            own_flow = self.bridge.is_own_entity("FLOW", target["id"])
            if not own_flow:
                if not self._slow_delete_ok("flow", target["name"],
                                            stmt.line):
                    return
                slow_asked = self._attended()
            self.out.write(
                f"  Checking where '{target['name']}' is used (this reads "
                + ("your own processes and methods"
                   if own_flow else "every process and impact category "
                   "in the database: some minutes on a large one") + ")...")
            usage = self.bridge.find_flow_usage(
                target["id"], 1, prefer_categories=[
                    f for f in (self.runtime.process_folder,
                                self.runtime.flow_folder) if f],
                skip_background=own_flow)
            self._emit("find_flow_usage", usage)
            if "error" in usage:
                raise BasicError(
                    f"Could not check where '{target['name']}' is used "
                    f"({usage['error']}), so it was not deleted.", stmt.line, rule="DB-04")
            if usage["in_use"]:
                users = usage["used_by_processes"] + [
                    f"{c} (impact category)"
                    for c in usage["used_in_impact_categories"]
                ] + list(usage.get("used_elsewhere", []))
                raise BasicError(
                    f"Flow '{target['name']}' is still used by "
                    f"{', '.join(users)}, so it was not deleted.", stmt.line,
                    hint=f"Remove it from there first. SHOW FLOW "
                         f"\"{target['name']}\" USAGE lists every use.", rule="DB-03")

        if slow_asked:
            pass                # asked already, before the long check
        elif not self.runtime.confirm_delete:
            confirm = self._ask(
                f"  Delete {stmt.entity_type} '{target['name']}'? (yes/no) ",
                stmt.line,
                'Put CONFIRM DELETE ON before the DELETE line.')
            if confirm.lower() not in ("yes", "y"):
                self.out.write("  Cancelled.")
                return
        else:
            self.out.write(f"  Deleting {stmt.entity_type} '{target['name']}'...")

        if etype == "flow":
            # the usage was checked just above, completely
            result = self.bridge.delete_entity(etype, target["id"], True)
        else:
            result = self.bridge.delete_entity(etype, target["id"])
        self._emit("delete_entity", result)
        if "error" in result:
            raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))
        self.out.write(f"  Deleted: {result.get('name', ref)}")
        if self.runtime.epd is not None:
            self.runtime.epd._reset_progress()
        if etype == "flow":
            self.runtime.own_elementary.pop(target["id"], None)
        if etype == "product_system":
            self._forget_validation(target["id"])
            self._system_rebuilt(target["id"])     # gone: no longer stale
        self.bridge.refresh_caches()

    def _clear_folder(self, path: str, line: int):
        """DELETE FOLDER "path" WITH CONTENTS, before the folders go: the
        product systems of its processes, its processes and its flows,
        in that order, once nothing outside the folder uses them."""
        if is_background_folder(path):
            raise BasicError(
                f"'{path}' is a folder of background data, and olcaBASIC "
                f"does not change background data.", line,
                hint=BACKGROUND_HINT, rule="DB-02")
        self.out.write(f"  Reading what is in '{path}' and what uses it "
                       f"(each process outside it once)...")
        start = _time.time()
        plan = self.bridge.clear_folder_plan(path)
        if "error" in plan:
            raise BasicError(plan["error"], line, rule=plan.get("rule", ""))
        if plan["others"]:
            shown = plan["others"][:8]
            raise BasicError(
                f"'{path}' holds more than systems, processes and flows: "
                + "; ".join(shown)
                + (f"; and {len(plan['others']) - 8} more"
                   if len(plan["others"]) > 8 else "")
                + ". WITH CONTENTS clears only those three, so nothing was "
                  "deleted.", line,
                hint="Delete the others first (HELP DELETE lists the "
                     "types), then run this again.")
        if plan["blockers"]:
            shown = plan["blockers"][:8]
            raise BasicError(
                f"Something outside '{path}' uses what is in it, so nothing "
                f"was deleted: " + "; ".join(shown)
                + (f"; and {len(plan['blockers']) - 8} more"
                   if len(plan["blockers"]) > 8 else "") + ".", line,
                hint="Take it out of there first, or delete it too.", rule="DB-03")
        counts = [(len(plan["systems"]), "product system"),
                  (len(plan["processes"]), "process"),
                  (len(plan["flows"]), "flow")]
        listed = ", ".join(f"{n} {w}{'es' if w == 'process' and n != 1 else 's' if n != 1 else ''}"
                           for n, w in counts if n)
        if not listed:
            return      # only empty folders: DELETE FOLDER does the rest
        if not self.runtime.confirm_delete:
            for kind in ("systems", "processes", "flows"):
                for d in plan[kind]:
                    self.out.write(f"    {kind[:-1] if kind != 'processes' else 'process'}: "
                                   f"{d['name']}")
            confirm = self._ask(
                f"  Delete {listed} from '{path}'? (yes/no) ", line,
                'Put CONFIRM DELETE ON before the DELETE line.')
            if confirm.lower() not in ("yes", "y"):
                raise BasicError("Cancelled: nothing was deleted.", line)
        result = self.bridge.clear_folder(plan)
        self._emit("clear_folder", result)
        if "error" in result:
            raise BasicError(result["error"], line, rule=result.get("rule", ""))
        self.out.write(f"  Deleted {listed} "
                       f"({_time.time() - start:.0f} s; read "
                       f"{plan['read']} processes outside the folder).")
        for d in plan["systems"]:
            self._forget_validation(d["id"])
            self._system_rebuilt(d["id"])
        if plan["globals"]:
            self.out.write(
                "  Global parameters are not in a folder, so these, which "
                "only the deleted processes used, are still there:")
            for n in plan["globals"]:
                self.out.write(f"    DELETE PARAMETER \"{n}\"")
        self.bridge.refresh_caches()

    def _delete_folder(self, path: str, line: int):
        """DELETE FOLDER "path": the folder and the empty folders inside
        it, in every tree that has one (processes, flows, ...), when
        nothing is left in them."""
        if is_background_folder(path):
            raise BasicError(
                f"'{path}' is a folder of background data, and olcaBASIC "
                f"does not change background data.", line,
                hint=BACKGROUND_HINT, rule="DB-02")
        found = self.bridge.folder_contents(path)
        if "error" in found:
            raise BasicError(found["error"], line, rule=found.get("rule", ""))
        if not found["folders"]:
            self.out.write(f"  Not found: folder {path} (nothing to delete)")
            return
        if found["inside"]:
            shown = found["inside"][:8]
            more = len(found["inside"]) - len(shown)
            raise BasicError(
                f"The folder '{path}' still holds "
                f"{len(found['inside'])} thing"
                f"{'s' if len(found['inside']) != 1 else ''}, so it was not "
                f"deleted: " + "; ".join(shown)
                + (f"; and {more} more" if more > 0 else "") + ".", line,
                hint="Delete or move them first (CAT shows a folder).")
        trees = sorted({f["type"] for f in found["folders"]})
        if not self.runtime.confirm_delete:
            confirm = self._ask(
                f"  Delete folder '{path}' ({len(found['folders'])} empty "
                f"folder{'s' if len(found['folders']) != 1 else ''}, in the "
                f"{', '.join(trees)} tree{'s' if len(trees) != 1 else ''})? "
                f"(yes/no) ", line,
                'Put CONFIRM DELETE ON before the DELETE line.')
            if confirm.lower() not in ("yes", "y"):
                self.out.write("  Cancelled.")
                return
        result = self.bridge.delete_folders(found["folders"])
        self._emit("delete_folders", result)
        if "error" in result:
            raise BasicError(result["error"], line, rule=result.get("rule", ""))
        for f in result["deleted"]:
            self.out.write(f"  Deleted {f['type']} folder: {f['path']}")
        self.bridge.refresh_caches()

    def _exec_find(self, stmt: FindStmt):
        self._require_bridge(stmt.line)
        term = self._eval_str(stmt.search_term)
        etype = stmt.entity_type.upper()

        top = self._top(stmt.top, stmt.line)
        if etype == "PROCESS":
            loc = self._eval_str(stmt.location) if stmt.location else ""
            cat = self._eval_str(stmt.category) if stmt.category else ""
            result = self.bridge.search_processes(term, cat, loc,
                                                  top or 20, True)
            self._emit("search_processes", result)
            if "error" in result:
                raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))
            self._keep_list("PROCESS", result.get("processes", []),
                            stmt.line)
            self.out.write(format_processes(result, True, top))
            self._save_list(stmt.save_to, "PROCESS",
                            result.get("processes", []), stmt.line)
        elif etype == "SYSTEM":
            result = self._first(self.bridge.list_systems(term), "systems",
                                 top)
            self._emit("list_systems", result)
            self._keep_list("SYSTEM", result.get("systems", []), stmt.line)
            self.out.write(format_systems(result, True))
            self._save_list(stmt.save_to, "SYSTEM",
                            result.get("systems", []), stmt.line)
        elif etype == "FLOW":
            cat = self._eval_str(stmt.category) if stmt.category else ""
            result = self.bridge.search_flows(term, cat, top or 20)
            self._emit("search_flows", result)
            if "error" in result:
                raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))
            self._keep_list("FLOW", result.get("flows", []), stmt.line)
            self.out.write(format_flows(result, True, top))
            self._save_list(stmt.save_to, "FLOW",
                            result.get("flows", []), stmt.line)
        elif etype == "METHOD":
            result = self._first(self.bridge.list_methods(term), "methods",
                                 top)
            self._emit("list_methods", result)
            self._keep_list("METHOD", result.get("methods", []), stmt.line)
            self.out.write(format_methods(result, True))
            self._save_list(stmt.save_to, "METHOD",
                            result.get("methods", []), stmt.line)
        elif etype == "CHEMICAL":
            result = self.bridge.chemical_synonyms(term)
            self._emit("chemical_synonyms", result)
            self.out.write(format_chemical(result))
        elif etype == "UNIT":
            result = self.bridge.find_unit(term)
            self._emit("find_unit", result)
            self.out.write(self._unit_text(result))
        else:
            self.out.write(f"  Unknown FIND type: {etype}")

        # Store result if assigned to a variable
        if stmt.assign_to:
            self.runtime.set_var(stmt.assign_to, result)

    @staticmethod
    def _unit_text(result: dict) -> str:
        """FIND UNIT in a sentence, not field names and a Python list
        (0.6.2)."""
        if "error" in result:
            sample = ", ".join(result.get("available_sample") or [])
            return (f"  {result['error']}."
                    + (f" Units in the database include: {sample}." if
                       sample else ""))
        name = result.get("unit_name", "")
        prop = result.get("flow_property_name") or "no flow property"
        others = [p for p in result.get("flow_properties") or []
                  if p != prop]
        text = f"  {name} is a unit of {prop}"
        if others:
            text += f" (also of {', '.join(others)}: PROPERTY \"...\" picks one)"
        return text + f".\n  Unit UUID: {result.get('unit_id', '')}"

    # ── Control flow ─────────────────────────────────────

    def _exec_if(self, stmt: IfStmt):
        condition = self._eval(stmt.condition)
        if condition:
            self._execute_block(stmt.then_body)
        else:
            self._execute_block(stmt.else_body)

    def _exec_for(self, stmt: ForStmt):
        def number(expr, what):
            value = self._eval(expr)
            if isinstance(value, str):
                raise BasicError(f"FOR needs a number for {what}, and was "
                                 f"given the text \"{value}\".", stmt.line)
            return float(value)
        start = number(stmt.start, "the start")
        end = number(stmt.end, "the end (TO)")
        step = number(stmt.step, "STEP") if stmt.step else 1.0

        if step == 0:
            raise BasicError("FOR loop STEP cannot be 0", stmt.line)
        if not all(math.isfinite(v) for v in (start, end, step)):
            raise BasicError("FOR needs finite numbers.", stmt.line)
        # Count iterations up front so float steps (0.1) don't drift
        n = int(math.floor((end - start) / step + 1e-9)) + 1
        if n > LOOP_LIMIT:
            raise BasicError(
                f"This FOR loop would run {n:,} times; the limit is "
                f"{LOOP_LIMIT:,}.", stmt.line,
                hint="Check the bounds and the STEP.")
        whole = all(float(v).is_integer() for v in (start, step))
        for k in range(max(n, 0)):
            i = start + k * step
            self.runtime.set_var(stmt.variable, int(i) if whole else i)
            self._execute_block(stmt.body)
            if self._stop_requested:
                break

    def _exec_for_each(self, stmt: ForEachStmt):
        values = [self._eval(v) for v in stmt.values]
        for val in values:
            self.runtime.set_var(stmt.variable, val)
            self._execute_block(stmt.body)
            if self._stop_requested:
                break

    def _exec_while(self, stmt: WhileStmt):
        rounds = 0
        while self._eval(stmt.condition):
            rounds += 1
            if rounds > LOOP_LIMIT:
                raise BasicError(
                    f"This WHILE loop has run {LOOP_LIMIT:,} times and its "
                    f"condition is still true, so it was stopped.",
                    stmt.line,
                    hint="Make sure something in the loop changes the "
                         "condition.")
            self._execute_block(stmt.body)
            if self._stop_requested:
                break

    def _exec_sub_call(self, stmt: SubCall):
        name = stmt.name
        if name not in self.runtime.subs:
            from .registry import COMMANDS
            words = {c.name.split()[0] for c in COMMANDS}
            if name.upper() in words:
                raise BasicError(
                    f"{name.upper()} does not stand on its own here: it "
                    f"goes inside a block or needs more after it.",
                    stmt.line, hint=f"HELP {name.upper()} shows where it "
                                    f"goes.")
            raise BasicError(
                f"'{name}' is not a command, and no SUB has that name.",
                stmt.line, hint="HELP lists the commands; SUB name ... "
                                "END SUB defines one of your own.")

        sub_def = self.runtime.subs[name]
        args = [self._eval(a) for a in stmt.args]
        _arity("SUB", name, sub_def.params, args, stmt.line)

        self.runtime.push_scope()
        try:
            for param, arg in zip(sub_def.params, args):
                self.runtime.set_var(param, arg)
            self._execute_block(sub_def.body)
        finally:
            self.runtime.pop_scope()

    def _exec_load(self, stmt: LoadStmt):
        """LOAD "file": the program in memory becomes the file, as on a
        BBC Micro. Nothing runs until RUN. A file that does not parse is
        refused and the program in memory stays as it was."""
        filename = self._eval_str(stmt.filename)
        try:
            source = read_program_file(filename)
        except BasicError as e:
            raise BasicError(e.message.replace("Include file not found",
                                               "File not found"), stmt.line)
        try:
            parse(self._process_includes(source, filename))
        except ParseError as e:
            raise BasicError(
                f"{filename} was not loaded: {e}", stmt.line,
                hint="Fix the file and LOAD it again. The program in "
                     "memory has not changed.")
        self.runtime.program_history[:] = [source]
        lines = len(source.rstrip("\n").splitlines())
        self.out.write(f"  Loaded {filename} ({lines} lines). "
                       f"LIST shows it, RUN runs it.")

    def _memory_text(self) -> str:
        return "\n".join(part.rstrip("\n")
                         for part in self.runtime.program_history)

    def _exec_list(self, stmt: ListStmt):
        """LIST: the program in memory, numbered for reference (the
        numbers are not part of the program)."""
        text = self._memory_text()
        if not text.strip():
            self.out.write("  No program in memory. LOAD \"file\" puts one "
                           "there; so does anything you run.")
            return
        lines = text.splitlines()
        width = len(str(len(lines)))
        for i, row in enumerate(lines, 1):
            self.out.write(f"  {i:>{width}}  {row}")

    def _exec_run_memory(self, stmt: RunMemoryStmt):
        """RUN on its own: run the program in memory."""
        text = self._memory_text()
        if not text.strip():
            raise BasicError(
                "There is no program in memory to run.", stmt.line,
                hint='LOAD "file.baslca" then RUN, or RUN "file.baslca".')
        try:
            statements = parse(self._process_includes(text, ""))
        except ParseError as e:
            raise BasicError(f"The program in memory does not parse: {e}",
                             stmt.line)
        self._stop_requested = False
        self._execute_block(statements)

    def _exec_run_file(self, stmt: RunFileStmt):
        filename = self._eval_str(stmt.filename)
        try:
            source = read_program_file(filename)
        except BasicError as e:
            raise BasicError(e.message.replace("Include file not found",
                                               "File not found"), stmt.line)
        # run inside this program: a parse error stops it, and the
        # results it has open stay open (0.6.4: run_program printed the
        # error, went on, and closed the caller's results)
        source = self._process_includes(source, filename)
        try:
            statements = parse(source)
        except ParseError as e:
            raise BasicError(f"RUN \"{filename}\": parse error: {e}",
                             stmt.line) from None
        self._execute_block(statements)
        self._flush_print()

    def _exec_update_param(self, stmt: UpdateParamStmt):
        """UPDATE PARAMETER: set the variable, and write the openLCA
        global parameter straight away (PARAMETER only writes it when a
        PROCESS, LINK or EDIT uses it)."""
        self._require_bridge(stmt.line)
        if self.runtime.current_scope is not self.runtime.global_scope:
            raise BasicError("UPDATE PARAMETER only works at the top level "
                             "of a program, not inside a SUB or FUNCTION",
                             stmt.line)
        before = (self.runtime.get_var(stmt.name)
                  if self.runtime.has_var(stmt.name) else None)
        self._in_update_param = True
        try:
            self._exec_let(LetStmt(line=stmt.line, name=stmt.name,
                                   expr=stmt.expr, parameter=True))
        finally:
            self._in_update_param = False
        self._sync_global(stmt.name, stmt.line, force=True)
        expr = self.runtime.var_exprs.get(stmt.name)
        now = self.runtime.get_var(stmt.name)
        shown = (f"{self._expr_to_formula(expr)} (currently {_fmt_num(now)})"
                 if expr is not None else _fmt_num(now))
        was = f" (was {_fmt_num(before)})" if before is not None else ""
        self.out.write(f"  Global parameter {stmt.name} = {shown}{was}")

    def _exec_edit_flow(self, stmt: EditFlowStmt):
        """EDIT FLOW: add or update flow properties, set the reference."""
        self._require_bridge(stmt.line)
        target = self._eval_str(stmt.target)
        found = self.bridge.find_flow(target, "", "")
        if not found:
            raise BasicError(self.bridge.not_found("Flow", target, o.Flow),
                             stmt.line)
        if found.get("ambiguous"):
            raise BasicError(f"'{target}' matches {found['ambiguous']} flows. "
                             f"Give the exact name of the one you mean.",
                             stmt.line)
        # Adding a flow property to a background flow (so that a unit
        # converts) changes no amount: allowed, with a note. Anything else
        # on background data is refused.
        if any(op["op"] != "add" for op in stmt.operations):
            self._refuse_background_entity("flow", found.get("flow_id", ""),
                                           target, "EDIT FLOW", stmt.line)
        ops = []
        sets = {}
        for op in stmt.operations:
            if op["op"] == "set":
                value = op["value"]
                sets[op["field"]] = (value if value is None
                                     or isinstance(value, bool)
                                     else self._eval_str(value))
                continue
            entry = {"op": op["op"], "property": self._eval_str(op["property"])}
            if op["op"] in ("add", "update"):
                amount = self._eval(op["amount"])
                if not isinstance(amount, (int, float)) or isinstance(amount, bool):
                    raise BasicError("The amount in a property relation must "
                                     "be a number", op.get("line", stmt.line))
                entry.update(amount=float(amount), unit=op["unit"],
                             per_unit=op["per_unit"])
            ops.append(entry)

        if ops or not sets:
            result = self.bridge.edit_flow(found["flow_id"], ops)
            self._emit("edit_flow", result)
            if "error" in result:
                raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))
        else:
            result = {"flow_name": found.get("flow_name", target),
                      "changes": []}
        self.out.write(f"  Edited flow: {result.get('flow_name', target)}")
        for c in result.get("changes", []):
            self.out.write(f"    {c}")
        if sets:
            done = self.bridge.set_flow_fields(found["flow_id"], sets)
            self._emit("set_flow_fields", done)
            if "error" in done:
                raise BasicError(done["error"], stmt.line,
                                 hint=done.get("hint", ""), rule=done.get("rule", ""))
            for c in done.get("changes", []):
                self.out.write(f"    {c}")
        # A flow outside your own folders is shared with other models
        cat = (result.get("category") or found.get("category") or "").lower()
        mine = [f.lower().rstrip("/") for f in (self.runtime.flow_folder,
                                                self.runtime.process_folder) if f]
        if not any(cat == m or cat.startswith(m + "/") for m in mine):
            self.out.write(f"  NOTE: '{target}' isn't in your build folders, so this "
                  f"change affects every model that uses it.")

    def _exec_edit_process(self, stmt: EditProcessStmt):
        """EDIT PROCESS: add, remove and update exchanges and
        parameters, and set description, folder and location."""
        self._require_bridge(stmt.line)
        target = self._eval_str(stmt.target)
        found = self.bridge.resolve_process_strict(target)
        if "error" in found:
            raise BasicError(found["error"], stmt.line, rule=found.get("rule", ""))
        proc_id = found["process_id"]
        self._refuse_background_entity("process", proc_id, target,
                                       "EDIT PROCESS", stmt.line)
        proc = self.bridge.get_process_object(proc_id)
        if proc is None:
            raise BasicError(f"Could not load process '{target}'", stmt.line)
        current = list(proc.exchanges or [])
        # A bridge is where a background process is named, so editing
        # one may point it at another background process.
        self._editing_bridge = self._is_bridge(
            proc.name, getattr(proc, "category", "") or "")
        self._editing_process = proc_id
        # The process's own parameters can be used in the block's amounts,
        # as in a PROCESS block: an amount that uses one keeps its formula
        outer = getattr(self, "_process_params", {})
        self._process_params = {}
        self.runtime.push_scope()
        for q in proc.parameters or []:
            if q.name and not re.match(r"^p\d{2}_", q.name):
                self.runtime.set_var(q.name, float(q.value or 0.0))
                self._process_params[q.name.lower()] = q.name
        for let in getattr(stmt, "add_params", None) or []:
            self._process_params[let.name.lower()] = let.name
            try:
                self.runtime.set_var(let.name, self._eval(let.expr))
            except BasicError:
                pass    # reported where the parameter is added
        try:
            return self._edit_process(stmt, target, proc_id, proc, current)
        finally:
            self.runtime.pop_scope()
            self._process_params = outer
            self._editing_bridge = False
            self._editing_process = None

    def _edit_process(self, stmt, target, proc_id, proc, current):

        def describe(ex, n):
            prov = ex.default_provider
            where = ""
            if prov is not None:
                loc = getattr(prov, "location", "") or ""
                where = f", provider {prov.name}" + (f" [{loc}]" if loc else "")
            amount = ex.amount_formula or _fmt_num(ex.amount)
            unit = ex.unit.name if ex.unit else ""
            return f"    INDEX {n}: {amount} {unit}{where}"

        def find_exchange(spec, action):
            """One exchange matching a flow or provider name. If the
            name matches several, PROVIDER, LOCATION, AMOUNT or INDEX
            on the line says which."""
            self._at(spec.get("line", stmt.line))
            name = self._eval_str(spec["name"])
            want = spec["direction"]
            lname = name.lower()
            hits = [ex for ex in current
                    if (not want or ex.is_input == (want == "INPUT"))
                    and ((ex.flow and ex.flow.name.lower() == lname) or
                         (ex.default_provider and ex.default_provider.name
                          and ex.default_provider.name.lower() == lname))]
            line = spec.get("line", stmt.line)
            if not hits:
                names = sorted({ex.flow.name for ex in current if ex.flow})
                raise BasicError(
                    f"'{target}' has no {want.lower() or 'exchange'} called "
                    f"'{name}'. Its exchanges are: {', '.join(names)}", line)
            everything = list(hits)
            # REMOVE reads PROVIDER, LOCATION and AMOUNT as "which one";
            # UPDATE reads them as new values, so it only takes INDEX.
            if action == "remove":
                if "provider" in spec:
                    wanted = self._eval_str(spec["provider"]).lower()
                    hits = [ex for ex in hits if ex.default_provider and wanted in (
                        (ex.default_provider.name or "").lower(),
                        ex.default_provider.id.lower())]
                if "location" in spec:
                    wanted = self._eval_str(spec["location"]).lower()
                    hits = [ex for ex in hits if ex.default_provider and (
                        getattr(ex.default_provider, "location", "") or ""
                    ).lower() == wanted]
                if "amount" in spec:
                    amount = self._eval(spec["amount"])
                    values = {p.name: p.value for p in (proc.parameters or [])}

                    def value_of(ex):
                        if ex.amount_formula in values:
                            return values[ex.amount_formula]
                        return ex.amount

                    hits = [ex for ex in hits if value_of(ex) is not None
                            and abs(value_of(ex) - amount) <= 1e-9 * max(
                                1.0, abs(amount))]
            if "index" in spec:
                n = spec["index"]
                if not 1 <= n <= len(everything):
                    raise BasicError(
                        f"INDEX {n} is out of range: '{name}' appears "
                        f"{len(everything)} time(s) in '{target}'.", line,
                        hint=f"Use INDEX 1 to {len(everything)}.")
                hits = [ex for ex in hits if ex is everything[n - 1]]
            if not hits:
                listing = "\n".join(describe(ex, i + 1)
                                    for i, ex in enumerate(everything))
                raise BasicError(
                    f"None of the {len(everything)} exchanges called "
                    f"'{name}' in '{target}' fits what the line asks for:\n"
                    f"{listing}", line,
                    hint="Pick one with INDEX n.")
            if len(hits) > 1:
                same_flow = len({ex.flow.id for ex in hits if ex.flow}) == 1
                if not same_flow or "index" in spec:
                    raise BasicError(
                        f"'{name}' matches {len(hits)} exchanges in "
                        f"'{target}'. Say INPUT or OUTPUT to pick one.", line)
                listing = "\n".join(describe(ex, everything.index(ex) + 1)
                                    for ex in hits)
                extra = (" (or PROVIDER, LOCATION or AMOUNT)"
                         if action == "remove" else "")
                raise BasicError(
                    f"'{name}' appears {len(hits)} times in '{target}':\n"
                    f"{listing}", line,
                    hint=f"Add INDEX n to the line to say which{extra}.")
            return name, hits[0], line

        def is_repeated(ex):
            return sum(1 for e in current
                       if e.flow and ex.flow and e.flow.id == ex.flow.id) > 1

        # Removals. The engine removes by flow, so a flow that appears
        # more than once can't be removed on its own.
        remove_ids = []
        removed_internal = set()
        for spec in stmt.remove_exchanges:
            name, ex, line = find_exchange(spec, "remove")
            removed_internal.add(ex.internal_id)
            if getattr(ex, "is_quantitative_reference", False):
                raise BasicError(
                    f"'{name}' is the reference product of '{target}' and "
                    f"can't be removed. Delete the process instead.", line)
            if is_repeated(ex):
                # one of several exchanges of the same flow
                remove_ids.append({"flow_id": ex.flow.id,
                                   "internal_id": ex.internal_id})
            else:
                remove_ids.append(ex.flow.id)

        # Updates
        updates = []
        field_exchanges = []
        for spec in stmt.update_exchanges:
            name, ex, line = find_exchange(spec, "update")
            extras = self._exchange_extras(spec.get("extras") or {}, line)
            if extras:
                field_exchanges.append(dict(
                    extras, internal_id=ex.internal_id, where=line))
            upd = {"flow_id": ex.flow.id}
            if is_repeated(ex):
                upd["internal_id"] = ex.internal_id
            if "amount" in spec:
                if self._expr_is_variable(spec["amount"]):
                    formula = self._expr_to_formula(spec["amount"])
                    for var_name in self._referenced_globals(formula):
                        if var_name.lower() not in self._process_params:
                            self._sync_global(var_name, line)
                    upd["formula"] = formula
                    upd["amount"] = float(self._eval(spec["amount"]))
                else:
                    upd["amount"] = float(self._eval(spec["amount"]))
                    self._note_let_values(spec["amount"])
            if "formula" in spec:
                upd["formula"] = self._eval_str(spec["formula"])
                # its program variables become global parameters, as in
                # a MAKE PROCESS block (0.6.4)
                for var_name in self._referenced_globals(upd["formula"]):
                    if var_name.lower() not in self._process_params:
                        self._sync_global(var_name, line)
            if "unit" in spec:
                upd["unit"] = spec["unit"]
            if "pedigree" in spec:
                ped = spec["pedigree"]
                upd["dq_entry"] = (ped if isinstance(ped, str)
                                   else "(" + ";".join(str(n) for n in ped) + ")")
            if "comment" in spec:
                upd["comment"] = self._eval_str(spec["comment"])
            if "provider" in spec:
                prov = self.bridge.resolve_process_strict(
                    self._eval_str(spec["provider"]))
                if "error" in prov:
                    raise BasicError(f"PROVIDER: {prov['error']}", line, rule=prov.get("rule", ""))
                self._require_bridged(prov["process_id"],
                                      self.runtime.process_folder, line)
                upd["provider_id"] = prov["process_id"]
            if "location" in spec:
                # Same product, supplied from another location
                prov_name = (ex.default_provider.name
                             if ex.default_provider else name)
                match = self.bridge.find_process_qref_flow(
                    prov_name, self._eval_str(spec["location"]))
                if not match:
                    raise BasicError(f"No process '{prov_name}' to relink",
                                     line)
                if "error" in match:
                    raise BasicError(match["error"], line, rule=match.get("rule", ""))
                if match["flow_id"] != ex.flow.id:
                    raise BasicError(
                        f"The '{prov_name}' at that location makes a "
                        f"different product, so it can't supply '{name}'",
                        line)
                self._require_bridged(match["process_id"],
                                      self.runtime.process_folder, line)
                upd["provider_id"] = match["process_id"]
            if len(upd) > 1 + ("internal_id" in upd):
                updates.append(upd)

        # The block's other lines (uncertainty, costs, allocation,
        # documentation and so on) are checked against the exchanges
        # the process will have, before anything is written.
        fields = self._process_fields(stmt.fields)
        for name, (spec, ln) in stmt.param_uncertainty.items():
            fields.setdefault("parameters", {})[name] = {
                "uncertainty": self._uncertainty(spec, ln), "where": ln}
        for let_stmt in stmt.add_params:
            if let_stmt.uncertainty != "unset":
                ln = let_stmt.line or stmt.line
                fields.setdefault("parameters", {})[let_stmt.name] = {
                    "uncertainty": self._uncertainty(let_stmt.uncertainty,
                                                     ln), "where": ln}
        for which, ln in stmt.remove_allocation:
            for kind in ([which] if which else
                         ["PHYSICAL", "ECONOMIC", "CAUSAL"]):
                fields.setdefault("allocation", {}).setdefault(kind, [])
        if stmt.remove_social:
            fields["remove_social"] = [self._eval_str(e)
                                       for e, _ in stmt.remove_social]

        def check_fields(checked):
            views = [v for v in self.bridge.exchange_views(proc_id)
                     if v["internal_id"] not in removed_internal]
            next_id = max([proc.last_internal_id or 0]
                          + [e.internal_id or 0 for e in current])
            for ex_def, ex_dict in zip(stmt.add_exchanges, checked):
                next_id += 1
                ln = ex_def.line or stmt.line
                self._at(ln)
                views.append({
                    "internal_id": next_id,
                    "flow_id": ex_dict.get("flow_id"),
                    "flow_name": ex_dict.get("view_name", ""),
                    "aliases": [ex_dict.get("flow_name", "")],
                    "is_input": ex_dict.get("is_input", True),
                    "is_qref": False,
                    "flow_type": ex_dict.get("flow_type", "product"),
                    "avoided": False})
                extras = self._exchange_extras(ex_def.extras, ln)
                if extras:
                    field_exchanges.append(dict(
                        extras, internal_id=next_id, where=ln))
            if field_exchanges:
                fields["exchanges"] = field_exchanges
            if fields:
                self._at(stmt.line)
                done = self.bridge.check_process_fields(fields, views)
                if "error" in done:
                    self._fields_error(done, stmt.line)

        # Additions use exactly the same resolution as PROCESS
        folder = self.runtime.process_folder
        added = self._build_exchanges(stmt, folder, stmt.add_exchanges,
                                      fields_check=check_fields)
        add_lines = [ex.line or stmt.line for ex in stmt.add_exchanges]
        for ex_dict, ex_line in zip(added, add_lines):
            for var_name in self._referenced_globals(ex_dict.get("formula", "")):
                self._sync_global(var_name, ex_line)
        self._at(stmt.line)

        add_params = []
        for let_stmt in stmt.add_params:
            self._at(let_stmt.line)
            val = self._eval(let_stmt.expr)
            if not isinstance(val, (int, float)) or isinstance(val, bool):
                raise BasicError(f"Parameter '{let_stmt.name}' must be a "
                                 f"number", let_stmt.line or stmt.line)
            add_params.append({"name": let_stmt.name, "value": float(val)})
        upd_params = {}
        for pname, expr in stmt.update_params.items():
            upd_params[pname] = float(self._eval(expr))

        kwargs = {}
        if added:
            kwargs["add_exchanges"] = added
        if remove_ids:
            kwargs["remove_exchanges"] = remove_ids
        if updates:
            kwargs["update_exchanges"] = updates
        if add_params:
            kwargs["add_parameters"] = add_params
        if upd_params:
            kwargs["update_parameters"] = upd_params
        if stmt.set_description is not None:
            kwargs["description"] = self._eval_str(stmt.set_description)
        if stmt.set_category is not None:
            kwargs["category"] = self._eval_str(stmt.set_category)
            # 0.6.4: a process is not moved into background data
            self._refuse_background_folder(kwargs["category"], "EDIT PROCESS",
                                           stmt.line)
        if stmt.set_location is not None:
            kwargs["location"] = self._eval_str(stmt.set_location)
        if not kwargs and not fields:
            if self._declare(proc_id, stmt):
                self.out.write(f"  Edited process: {target}")
                self.out.write("    data declaration updated")
                if self.runtime.epd is not None:
                    self.runtime.epd._reset_progress()
            else:
                self.out.write(f"  Nothing to change in '{target}'.")
            return

        if kwargs:
            result = self.bridge.edit_process(proc_id, **kwargs)
            self._emit("edit_process", result)
            if "error" in result:
                raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))
        else:
            result = {"changes": []}
        changes = result.get("changes", [])
        warnings = [c for c in changes if str(c).startswith("WARNING")]
        self.out.write(f"  Edited process: {target}")
        for c in changes:
            if c not in warnings:
                self.out.write(f"    {c}")
        self._write_process_fields(proc_id, fields, stmt.line)
        if self._declare(proc_id, stmt):
            self.out.write("    data declaration updated")
        if self.runtime.epd is not None:
            self.runtime.epd._reset_progress()
        for w in warnings:
            self.out.write(f"  {w}")
        if (stmt.set_location is not None and
                not any("location set" in str(c) for c in changes)):
            self.out.write(f"  WARNING: location '{kwargs['location']}' wasn't found, "
                  f"so the location is unchanged.")
        self.bridge.refresh_caches()
        # Anything but a new description or documentation changes what
        # a product system holding this process would calculate.
        if (set(kwargs) - {"description"}
                or set(fields or {}) - {"document", "document_where"}):
            self._mark_stale(proc_id, proc.name, "EDIT PROCESS")

    def _exec_show(self, stmt: ShowStmt):
        """SHOW PROCESS/FLOW/PARAMETER with optional sub-command."""
        self._require_bridge(stmt.line)
        ref = self._eval_str(stmt.ref) if stmt.ref is not None else ""
        sub = stmt.sub_command.upper()
        etype = stmt.entity_type.upper()
        flt = self._eval_str(stmt.filter) if stmt.filter is not None else ""

        if etype == "GLOBAL_PARAMS":
            result = self.bridge.get_global_parameters(flt)
            self._emit("get_global_parameters", result)
            self.out.write(format_params(result))
            self._save_globals(stmt.save_to, result, stmt.line)
            return

        if sub == "JSON":
            return self._show_json(etype, ref, stmt.line)
        if sub == "USAGE" and etype != "FLOW":
            return self._show_usage(etype, ref, stmt.line)

        if etype == "SYSTEM":
            if sub == "LINKS":
                result = self.bridge.get_system_links(ref, flt)
                self._emit("get_system_links", result)
                if "error" in result:
                    raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))
                self.out.write(format_system_links(result))
            elif sub == "PARAMS" and (stmt.from_csv is not None
                                      or stmt.save_to is not None):
                names = (self._names_from_csv(self._eval_str(stmt.from_csv),
                                              stmt.line)
                         if stmt.from_csv is not None else None)
                rows = self._param_table(ref, names, stmt.line)
                if flt and names is None:
                    rows = [r for r in rows if flt.lower() in r[0].lower()]
                headers = ["name", "value", "scope", "formula"]
                missing = sum(1 for r in rows if r[1] == "NOT FOUND")
                self.out.write(f"  {len(rows)} parameters"
                               + (f", {missing} NOT FOUND" if missing else ""))
                self.out.write(format_table(
                    ["Name", "Value", "Scope", "Formula"], rows,
                    max_widths=[45, 14, 40, 60]))
                self._save_table(stmt.save_to, headers, rows, stmt.line)
            elif sub == "PARAMS":
                result = self.bridge.get_system_parameters(ref, flt)
                self._emit("get_system_parameters", result)
                if "error" in result:
                    raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))
                self.out.write(format_params(result))
            elif sub in ("SETS", "GROUPS"):
                self._show_system_fields(ref, sub, stmt.line)
            else:
                desc = self.bridge.find_system(ref)
                if desc is None:
                    raise BasicError(
                        f"Product system not found: {ref}", stmt.line,
                        hint=f"FIND SYSTEM \"{ref}\" searches by part of "
                             f"a name.")
                last = self.runtime.validation.get(desc.id)
                state = ("not validated in this session" if last is None
                         else "passed VALIDATE" if last.get("valid")
                         else "FAILED VALIDATE")
                self.out.write(f"  Name:      {desc.name}")
                self.out.write(f"  Folder:    "
                               f"{getattr(desc, 'category', '') or '(root)'}")
                self.out.write(f"  UUID:      {desc.id}")
                self.out.write(f"  Validated: {state}")
                self.out.write(f"  SHOW SYSTEM \"{desc.name}\" PARAMS, "
                               f"... LINKS [\"text\"], ... SETS and "
                               f"... GROUPS show more.")
            return

        if etype == "PROCESS" and sub == "QUALITY":
            result = self.bridge.get_data_quality(ref)
            self._emit("get_data_quality", result)
            if "error" in result:
                raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))
            self.out.write(format_process_quality(result))
            return

        if etype == "PROCESS":
            proc = self.bridge.resolve_process_strict(ref)
            if "error" in proc:
                raise BasicError(proc["error"], stmt.line, rule=proc.get("rule", ""))
            result = self.bridge.get_process_details(proc["process_id"])
            self._emit("get_process_details", result)
            if "error" in result:
                raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))

            if sub in ("DOCUMENT", "ALLOCATION", "SOCIAL", "FIELDS"):
                self._show_process_fields(proc["process_id"], sub, stmt.line)
            elif not sub:
                self.out.write(format_process_details(result))
                shared = self._shared_flow_note(result)
                if shared:
                    self.out.write(shared)
                extra = self.bridge.get_process_fields(proc["process_id"])
                summary = ("" if "error" in extra
                           else process_extras_summary(extra))
                if summary:
                    self.out.write(
                        f"  Also set: {summary}. SHOW PROCESS "
                        f"\"{result.get('name', ref)}\" FIELDS shows them.")
            elif sub == "INPUTS":
                exchanges = result.get("exchanges", [])
                inputs = [e for e in exchanges if e.get("is_input")]
                if not inputs:
                    self.out.write(f"  {result.get('name', ref)}: no inputs")
                else:
                    self.out.write(f"  {result.get('name', ref)}: "
                          f"{len(inputs)} inputs")
                    headers = ["Flow", "Amount", "Unit", "Provider"]
                    rows = []
                    values = param_values_of(result)
                    for e in inputs:
                        amt = exchange_amount(e, values)
                        rows.append([
                            e.get("flow", "?"), amt,
                            e.get("unit", ""),
                            e.get("provider", "") or "",
                        ])
                    self.out.write(format_table(headers, rows,
                                       max_widths=[45, 30, 8, 30]))
            elif sub == "OUTPUTS":
                exchanges = result.get("exchanges", [])
                outputs = [e for e in exchanges if not e.get("is_input")]
                if not outputs:
                    self.out.write(f"  {result.get('name', ref)}: no outputs")
                else:
                    self.out.write(f"  {result.get('name', ref)}: "
                          f"{len(outputs)} outputs")
                    headers = ["Flow", "Amount", "Unit", "QRef"]
                    rows = []
                    values = param_values_of(result)
                    for e in outputs:
                        amt = exchange_amount(e, values)
                        qref = "*" if e.get("is_qref") else ""
                        rows.append([
                            e.get("flow", "?"), amt,
                            e.get("unit", ""), qref,
                        ])
                    self.out.write(format_table(headers, rows,
                                       max_widths=[45, 30, 8, 4]))
            elif sub == "LOCATION":
                self.out.write(f"  {result.get('location', '(none)')}")
            elif sub == "DESCRIPTION":
                desc = result.get("description", "(none)")
                self.out.write(f"  {desc}")
            elif sub == "PARAMS":
                params = result.get("parameters", [])
                if not params:
                    self.out.write(f"  {result.get('name', ref)}: no parameters")
                else:
                    headers = ["Name", "Value", "Formula"]
                    rows = [[p.get("name", "?"),
                             str(p.get("value", "")),
                             p.get("formula", "") or ""]
                            for p in params]
                    self.out.write(format_table(headers, rows))

        elif etype == "FLOW":
            found = self.bridge.find_flow(ref, "", "")
            if not found:
                raise BasicError(self.bridge.not_found("Flow", ref, o.Flow),
                                 stmt.line)
            if found.get("ambiguous"):
                raise BasicError(f"'{ref}' matches {found['ambiguous']} flows. "
                                 f"Give the exact name of the one you mean.",
                                 stmt.line)
            if sub == "USAGE":
                limit = stmt.limit or 10
                if not stmt.limit:
                    self._default("USAGE LIMIT", limit)
                self.out.write(f"  Looking for uses of '{found['flow_name']}' "
                               f"(this reads processes until {limit} uses "
                               f"are found)...")
                usage = self.bridge.find_flow_usage(
                    found["flow_id"], limit, prefer_categories=[
                        f for f in (self.runtime.process_folder,
                                    self.runtime.flow_folder) if f])
                self._emit("find_flow_usage", usage)
                if "error" in usage:
                    raise BasicError(usage["error"], stmt.line, rule=usage.get("rule", ""))
                users = usage["used_by_processes"]
                cats = usage["used_in_impact_categories"]
                other = usage.get("used_elsewhere", [])
                if not usage["in_use"]:
                    self.out.write(
                        f"  Not used anywhere ({usage['processes_checked']} "
                        f"of {usage['processes_total']} processes checked).")
                for u in users:
                    self.out.write(f"    [P]    {u}")
                for c in cats:
                    self.out.write(f"    [I]    {c} (impact category)")
                for x in other:
                    self.out.write(f"    [O]    {x}")
                if usage["in_use"]:
                    total = len(users) + len(cats) + len(other)
                    tail = ("" if usage["complete"] else
                            f" The search stopped at LIMIT {limit}: there "
                            f"may be more.")
                    self.out.write(f"  {total} use(s) found.{tail}")
                return
            flow = self.bridge.get_flow_details(found["flow_id"])
            if "error" in flow:
                raise BasicError(flow["error"], stmt.line, rule=flow.get("rule", ""))
            if sub == "DESCRIPTION":
                self.out.write(f"  {flow['description'] or '(none)'}")
            elif sub == "FIELDS":
                extra = self.bridge.get_flow_fields(found["flow_id"])
                self._emit("get_flow_fields", extra)
                if "error" in extra:
                    raise BasicError(extra["error"], stmt.line, rule=extra.get("rule", ""))
                self.out.write(f"  {extra['flow_name']}")
                for label, key in (("CAS", "cas"), ("FORMULA", "formula"),
                                   ("SYNONYMS", "synonyms"),
                                   ("LOCATION", "location"),
                                   ("DESCRIPTION", "description")):
                    self.out.write(f"    {label:<14} "
                                   f"{extra[key] or '(none)'}")
                self.out.write(
                    f"    {'INFRASTRUCTURE':<14} "
                    f"{'YES' if extra['infrastructure'] else 'NO'}")
            else:
                self.out.write(format_flow_details(flow, units_only=(sub == "UNITS")))

        elif etype == "PARAMETER":
            result = self.bridge.get_global_parameters(ref)
            self._emit("get_global_parameters", result)
            params = result.get("parameters", [])
            if not params:
                raise BasicError(f"Parameter not found: {ref}", stmt.line)
            exact = [q for q in params if q.get("name") == ref]
            if not exact and len(params) > 1:
                names = ", ".join(q.get("name", "?") for q in params[:10])
                raise BasicError(f"'{ref}' matches several parameters: "
                                 f"{names}", stmt.line)
            p = (exact or params)[0]
            if not sub or sub == "VALUE":
                name = p.get("name", "?")
                if p.get("formula"):
                    # openLCA stores 0 as the value of a formula parameter,
                    # so show the formula and olcaBASIC's current value
                    now = (self.runtime.get_var(name)
                           if self.runtime.has_var(name) else None)
                    now_txt = f"  (currently {_fmt_num(now)})" if now is not None else ""
                    self.out.write(f"  {name} = {p['formula']}{now_txt}")
                else:
                    self.out.write(f"  {name} = {_fmt_num(p.get('value', '?'))}")
            elif sub == "DESCRIPTION":
                self.out.write(f"  {p.get('description', '(none)')}")

    def _exec_link(self, stmt: LinkStmt):
        """LINK PROCESS "source" TO PROCESS "target" WITH amount, unit.
        Adds an input exchange to the target process using the source's
        output flow."""
        self._require_bridge(stmt.line)
        source_name = self._eval_str(stmt.source)
        target_name = self._eval_str(stmt.target)

        # Both ends must identify exactly one process
        src = self.bridge.resolve_process_strict(source_name)
        if "error" in src:
            raise BasicError(f"Source: {src['error']}", stmt.line,
                             rule=src.get("rule", ""))
        tgt = self.bridge.resolve_process_strict(target_name)
        if "error" in tgt:
            raise BasicError(f"Target: {tgt['error']}", stmt.line,
                             rule=tgt.get("rule", ""))
        # LINK adds an input to the target: never to background data
        # (0.6.3; found in a review by Gemini)
        self._refuse_background_entity("process", tgt["process_id"],
                                       target_name, "LINK", stmt.line)
        if self._epd_check_into(tgt["process_id"], src["process_id"],
                                stmt.line):
            pass        # the EPD's rules for its modules (0.6.4)
        elif not self._is_bridge(tgt.get("process_name", target_name),
                                 tgt.get("category", "")):
            self._require_bridged(src["process_id"],
                                  self.runtime.process_folder, stmt.line,
                                  stmt.unit or "")

        # The source's reference flow is what the target takes in
        source_info = self.bridge.find_process_qref_flow(src["process_id"])
        if not source_info or "error" in source_info:
            raise BasicError(
                f"Source process '{source_name}' has no reference flow "
                f"to link", stmt.line)

        unit = stmt.unit or source_info.get("unit", "")
        exchange = {
            "flow_id": source_info["flow_id"],
            "unit": unit,
            "is_input": True,
            "provider_id": src["process_id"],
        }
        # Variables stay live as formulas, exactly as in PROCESS
        if stmt.amount is not None and self._expr_is_variable(stmt.amount):
            formula = self._expr_to_formula(stmt.amount)
            for var_name in self._referenced_globals(formula):
                self._sync_global(var_name, stmt.line)
            exchange["formula"] = formula
            amount = formula
        else:
            amount = float(self._eval(stmt.amount)) if stmt.amount else 1.0
            exchange["amount"] = amount
            if stmt.amount is not None:
                self._note_let_values(stmt.amount)

        # Add exchange to target
        result = self.bridge.edit_process(
            tgt["process_id"], add_exchanges=[exchange])
        self._emit("edit_process", result)

        if "error" in result:
            raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))

        self.out.write(f"  Linked: {source_name} -> {target_name} "
              f"({amount} {unit})")
        self._mark_stale(tgt["process_id"], target_name, "LINK")

    def _active_folder(self) -> str:
        """Get the folder for the active navigation tree."""
        mode = self.runtime.navigation_mode
        return self.runtime.nav_folders.get(mode, "")

    def _set_active_folder(self, path: str):
        """Set the browsing folder for the active tree, saving previous.
        Browsing never changes where new processes and flows are built:
        only SET PROCESS FOLDER, SET FLOW FOLDER and CDIR do that."""
        mode = self.runtime.navigation_mode
        self.runtime.nav_previous[mode] = self.runtime.nav_folders[mode]
        self.runtime.nav_folders[mode] = path

    def _nav_entity_type(self) -> str:
        """Map navigation mode to entity type for list_category_contents."""
        mode = self.runtime.navigation_mode
        return {"PROCESSES": "PROCESSES", "FLOWS": "FLOWS",
                "METHODS": "", "SYSTEMS": "SYSTEMS"}.get(mode, "")

    def _exec_navigate(self, stmt: NavigateStmt):
        """NAVIGATE — switch browsing context."""
        if stmt.target:
            self.runtime.navigation_mode = stmt.target
            self.out.write(f"  Now browsing: {stmt.target.title()}")
        else:
            # Show menu
            modes = ["PROCESSES", "FLOWS", "METHODS", "SYSTEMS"]
            labels = ["Processes", "Flows", "Methods and parameters",
                      "Product systems"]
            self.out.write("  Browse:")
            for i, label in enumerate(labels, 1):
                marker = " *" if modes[i-1] == self.runtime.navigation_mode else ""
                self.out.write(f"    {i}. {label}{marker}")
            try:
                choice = self._ask("\n  : ", stmt.line, "Say which: NAVIGATE PROCESSES, NAVIGATE FLOWS, NAVIGATE METHODS or NAVIGATE SYSTEMS.").strip()
                if choice.isdigit() and 1 <= int(choice) <= 4:
                    self.runtime.navigation_mode = modes[int(choice) - 1]
                    self.out.write(f"  Now browsing: {labels[int(choice) - 1]}")
                elif choice.upper() in modes:
                    self.runtime.navigation_mode = choice.upper()
                    self.out.write(f"  Now browsing: {choice.title()}")
            except (EOFError, KeyboardInterrupt):
                pass

    def _exec_cat(self, stmt):
        """CAT/LS — list category contents in the active tree."""
        self._require_bridge(stmt.line)
        if stmt.path:
            path = self._eval_str(stmt.path)
        else:
            path = self._active_folder()

        # Use entity_type from statement if given, otherwise from nav mode
        entity_type = stmt.entity_type or self._nav_entity_type()

        result = self.bridge.list_category_contents(path, entity_type)
        self._emit("list_category_contents", result)
        known = {sf.lower() for sf in result["subfolders"]}
        created = [p for p in self._pending_subfolders(path, entity_type)
                   if p.lower() not in known]
        if created:
            result = dict(result)
            result["subfolders"] = sorted(result["subfolders"] + created)
            result["subfolder_count"] = len(result["subfolders"])

        from fnmatch import fnmatch
        pattern = stmt.filter_pattern.lower() if stmt.filter_pattern else ""

        mode_label = self.runtime.navigation_mode.title()
        if pattern:
            self.out.write(f"  [{mode_label}] {result['path']}  "
                  f"(filter: {stmt.filter_pattern})")
        else:
            self.out.write(f"  [{mode_label}] {result['path']}")
        self.out.write()

        shown_folders = 0
        if result["subfolders"]:
            for sf in result["subfolders"]:
                last = sf.split("/")[-1]
                if pattern and not fnmatch(last.lower(), pattern):
                    continue
                self.out.write(f"    [DIR]  {last}/")
                shown_folders += 1

        shown_entities = 0
        if result["entities"]:
            for e in result["entities"]:
                if pattern and not fnmatch(e["name"].lower(), pattern):
                    continue
                tag = e["type"][0].upper()
                self.out.write(f"    [{tag}]    {e['name']}")
                shown_entities += 1

        if shown_folders == 0 and shown_entities == 0:
            if pattern:
                self.out.write(f"    No matches for {stmt.filter_pattern}")
            else:
                self.out.write("    (empty)")

        self.out.write()
        if pattern:
            self.out.write(f"  {shown_folders} folders, "
                  f"{shown_entities} entities (filtered)")
        else:
            self.out.write(f"  {result['subfolder_count']} folders, "
                  f"{result['entity_count']} entities")

    def _exec_dir_nav(self, stmt):
        """DIR "path" — navigate within the active tree."""
        if stmt.path is None:
            mode = self.runtime.navigation_mode
            folder = self._active_folder() or "(root)"
            self.out.write(f"  {mode.title()}: {folder}")
            return

        path = self._eval_str(stmt.path)

        if path == "/" or path == "":
            self._set_active_folder("")
        else:
            self._require_bridge(stmt.line)
            entity_type = self._nav_entity_type()
            current = self._active_folder()
            relative = (current.rstrip("/") + "/" + path) if current else path
            # Relative first (DIR "subfolder"), then absolute
            if current and self._folder_exists(relative, entity_type):
                self._set_active_folder(relative)
            elif self._folder_exists(path, entity_type):
                self._set_active_folder(path)
            else:
                # Don't invent a folder: that silently sends later
                # PROCESS and CDIR commands somewhere that isn't there
                raise BasicError(
                    f"Folder not found: '{path}'. Use CAT (or LS) to list "
                    f"folders, CDIR to create one and go into it, or MKDIR "
                    f"to create one and stay where you are.", stmt.line)

        folder = self._active_folder() or "(root)"
        self.out.write(f"  {folder}")

    def _folder_exists(self, path: str, entity_type: str) -> bool:
        """A folder exists if openLCA has something in it, or if CDIR or
        MKDIR created it in this session."""
        wanted = path.strip("/").lower()
        for pending in self._pending_in_tree(entity_type):
            p = pending.lower()
            if p == wanted or p.startswith(wanted + "/"):
                return True
        return self.bridge.folder_exists(path, entity_type)

    def _add_pending_folder(self, path: str):
        self.runtime.pending_folders.add(path)
        self.runtime.pending_folder_trees.setdefault(path, set()).add(
            self._nav_entity_type())

    def _pending_in_tree(self, entity_type: str) -> list:
        """The folders made this session in one tree (all of them when
        the tree is not known)."""
        trees = self.runtime.pending_folder_trees
        return [p for p in self.runtime.pending_folders
                if not entity_type or p not in trees
                or entity_type in trees[p]]

    def _pending_subfolders(self, path: str, entity_type: str = "") -> list:
        """Folders created this session in this tree, directly under
        path, that openLCA does not hold yet."""
        base = path.strip("/")
        out = set()
        for pending in self._pending_in_tree(entity_type):
            if base:
                if not pending.lower().startswith(base.lower() + "/"):
                    continue
                rest = pending[len(base) + 1:]
            else:
                rest = pending
            if rest:
                out.add((base + "/" if base else "") + rest.split("/")[0])
        return sorted(out)

    def _exec_mkdir(self, stmt):
        """MKDIR "name": create a folder and stay where you are (the
        Linux meaning). CDIR creates it and goes in (the Acorn one)."""
        name = "/".join(part.strip() for part in
                        self._eval_str(stmt.name).strip().strip("/").split("/"))
        if not name:
            raise BasicError("MKDIR needs a folder name.", stmt.line,
                             hint='For example: MKDIR "00: My model"')
        current = self._active_folder()
        new_path = (current.rstrip("/") + "/" + name) if current else name
        if any(not part.strip() for part in new_path.split("/")):
            raise BasicError(f"'{new_path}' has an empty folder name in it.",
                             stmt.line, hint="Folders are separated by one /.")
        if self.bridge and self.bridge.connected and self.bridge.folder_exists(
                new_path, self._nav_entity_type()):
            self.out.write(f"  Folder already exists: {new_path}")
            return
        self._refuse_background_folder(new_path, "MKDIR", stmt.line)
        self._add_pending_folder(new_path)
        self.out.write(f"  Created: {new_path}")
        self.out.write("  You are still in: "
                       f"{current or '(root)'}. The folder shows in openLCA "
                       "once something is built in it.")

    def _exec_save_program(self, stmt):
        """SAVE "file.baslca": write out the programs run so far in
        this session, so the work can be repeated with RUN."""
        filename = self._eval_str(stmt.filename)
        history = self.runtime.program_history
        if not history:
            raise BasicError(
                "There is nothing to save yet: no program has run "
                "without an error in this session.", stmt.line)
        text = "\n".join(part.rstrip("\n") for part in history) + "\n"
        with open(filename, "w", newline="\n", encoding="utf-8") as f:
            f.write(text)
        self.out.write(f"  Program saved to {filename} "
                       f"({len(text.splitlines())} lines). "
                       f"RUN \"{filename}\" repeats it.")
        if any(part.startswith("REM SAVE PROGRAM:") or
               "\nREM SAVE PROGRAM:" in part for part in history):
            self.out.write("  NOTE: a program that stopped with an error "
                           "is saved up to the error, because what ran "
                           "before it changed the model. The file has a "
                           "REM where each error was.")
        self._note_lookups_saved(text)

    def _note_lookups_saved(self, text: str):
        """The file repeats everything that ran, the looking up and the
        slow analyses too: say so, so a person who wants only the model
        knows which lines to take out (0.6.2)."""
        try:
            statements = parse(text)
        except Exception:
            return
        names = [type(st).__name__ for st in statements if st is not None]
        lookups = sum(n in ("FindStmt", "ShowStmt", "DirStmt", "PwdStmt")
                      for n in names)
        slow = sum(n in ("MonteCarloStmt", "SensitivityStmt") for n in names)
        parts = []
        if lookups:
            parts.append(f"{lookups} FIND, SHOW, DIR or PWD line"
                         f"{'s' if lookups != 1 else ''}")
        if slow:
            parts.append(f"{slow} MONTECARLO or SENSITIVITY run"
                         f"{'s' if slow != 1 else ''}")
        if parts:
            self.out.write(f"  NOTE: it keeps {' and '.join(parts)}, which "
                           f"RUN repeats. Delete them from the file to keep "
                           f"only what builds and calculates the model.")

    def _exec_up(self):
        """UP — go up one level in the active tree."""
        current = self._active_folder()
        if "/" in current:
            self._set_active_folder(current.rsplit("/", 1)[0])
        else:
            self._set_active_folder("")
        folder = self._active_folder() or "(root)"
        self.out.write(f"  {folder}")

    def _exec_back(self):
        """BACK — toggle to previous folder in the active tree."""
        mode = self.runtime.navigation_mode
        prev = self.runtime.nav_previous.get(mode, "")
        self.runtime.nav_previous[mode] = self.runtime.nav_folders[mode]
        self.runtime.nav_folders[mode] = prev
        folder = prev or "(root)"
        self.out.write(f"  {folder}")

    def _exec_cdir(self, stmt):
        """CDIR — create and enter a folder in the active tree."""
        name = self._eval_str(stmt.name)
        current = self._active_folder()
        if current:
            new_path = current.rstrip("/") + "/" + name
        else:
            new_path = name
        self._set_active_folder(new_path)
        if is_background_folder(new_path):
            # browsing background data is fine; building in it is not
            self.out.write(f"  In: {new_path}")
            self.out.write("  This is a background folder: you can look "
                           "around, but nothing is built here. New "
                           "processes still go to "
                           f"{self.runtime.process_folder or '(root)'}.")
            return
        self._add_pending_folder(new_path)
        # A folder is created to put things in, so it becomes the
        # build folder for this tree
        mode = self.runtime.navigation_mode
        if mode == "FLOWS":
            self.runtime.flow_folder = new_path
            what = "New flows"
        else:
            self.runtime.previous_folder = self.runtime.process_folder
            self.runtime.process_folder = new_path
            what = "New processes"
        self.out.write(f"  Created and moved to: {new_path}")
        self.out.write(f"  {what} will be built here.")

    def _exec_move(self, stmt: MoveStmt):
        """MOVE PROCESS/FLOW/SYSTEM to a different folder."""
        self._require_bridge(stmt.line)
        ref = self._eval_str(stmt.ref)
        etype = stmt.entity_type.upper()

        if stmt.destination:
            dest = self._eval_str(stmt.destination)
        else:
            # MOVE ... TO FOLDER uses current SET folder
            if etype == "FLOW":
                dest = self.runtime.flow_folder
            else:
                dest = self.runtime.process_folder

        if not dest:
            raise BasicError(
                "No destination folder. Use MOVE ... TO \"path\" "
                "or SET PROCESS FOLDER first.", stmt.line)

        if not etype:
            raise BasicError("Say what to move.", stmt.line,
                             hint='MOVE PROCESS "name" TO "folder", MOVE FLOW '
                                  '... or MOVE SYSTEM ...')
        kind = {"PROCESS": "process", "FLOW": "flow",
                "SYSTEM": "product_system"}[etype]
        # Strict: moving the wrong one of two same-named entries could
        # pull a background dataset out of its folder
        if etype == "PROCESS":
            proc = self.bridge.resolve_process_strict(ref)
            if "error" in proc:
                raise BasicError(proc["error"], stmt.line, rule=proc.get("rule", ""))
            found = {"id": proc["process_id"]}
        else:
            found = self.bridge.resolve_entity_strict(kind, ref)
        if "error" in found:
            raise BasicError(
                found["error"].replace("Nothing was deleted. Delete by UUID "
                                       "instead.", "Nothing was moved."),
                stmt.line, hint="Use the UUID instead of the name "
                                f"(FIND {etype} shows it).")
        if found.get("not_found"):
            raise BasicError(f"No {etype.lower()} is called '{ref}'.",
                             stmt.line,
                             hint=f"FIND {etype} \"{ref}\" searches by "
                                  f"part of a name.")
        self._refuse_background_folder(dest, "MOVE", stmt.line)
        self._refuse_background_entity(kind, found["id"], ref, "MOVE",
                                       stmt.line)
        result = self.bridge.move_entity(kind, found["id"], dest)
        self._emit("move_entity", result)
        if "error" in result:
            raise BasicError(result["error"], stmt.line, rule=result.get("rule", ""))

        self.out.write(f"  Moved {etype.lower()} '{ref}' to '{dest}'")
        self.bridge.refresh_caches()
        if etype == "PROCESS":
            self._mark_stale(found["id"], ref, "MOVE")

    def _exec_help(self, stmt):
        """HELP, HELP <topic>, HELP <command>: all from the registry."""
        from . import registry
        self.out.write(registry.render(stmt.topic))
