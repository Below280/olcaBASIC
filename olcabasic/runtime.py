"""
Runtime state for olcaBASIC.

Manages variables, scopes, the DATA queue, SUB/FUNCTION
definitions, and results storage.
"""

from typing import Any, Dict, List, Optional
from collections import deque


class NameDict(dict):
    """A dict of variable or parameter names that ignores case, as
    openLCA does, and keeps each name as it was first spelt."""

    def _key(self, name):
        if isinstance(name, str):
            low = name.lower()
            for k in dict.keys(self):
                if isinstance(k, str) and k.lower() == low:
                    return k
        return name

    def __getitem__(self, name):
        return dict.__getitem__(self, self._key(name))

    def __setitem__(self, name, value):
        dict.__setitem__(self, self._key(name), value)

    def __delitem__(self, name):
        dict.__delitem__(self, self._key(name))

    def __contains__(self, name):
        return dict.__contains__(self, self._key(name))

    def get(self, name, default=None):
        return dict.get(self, self._key(name), default)

    def pop(self, name, *default):
        return dict.pop(self, self._key(name), *default)


class Scope:
    """A variable scope (global or local).

    Names ignore case, as openLCA's parameter names do: Mass and mass are
    one variable, kept under the spelling it was first given."""

    def __init__(self, parent: Optional["Scope"] = None):
        self.variables: Dict[str, Any] = {}
        self._spelling: Dict[str, str] = {}    # lower case -> spelling
        self.parent = parent

    def own(self, name: str) -> Optional[str]:
        """The spelling NAME has in this scope, if it is here."""
        return self._spelling.get(name.lower())

    def spelling(self, name: str) -> Optional[str]:
        """The spelling NAME has in this scope or an outer one."""
        own = self.own(name)
        if own is not None:
            return own
        return self.parent.spelling(name) if self.parent else None

    def get(self, name: str) -> Any:
        own = self.own(name)
        if own is not None:
            return self.variables[own]
        if self.parent:
            return self.parent.get(name)
        raise NameError(f"Variable '{name}' is not defined")

    def set(self, name: str, value: Any):
        own = self.own(name)
        if own is None:
            self._spelling[name.lower()] = own = name
        self.variables[own] = value

    def delete(self, name: str):
        own = self._spelling.pop(name.lower(), None)
        if own is not None:
            self.variables.pop(own, None)

    def has(self, name: str) -> bool:
        if self.own(name) is not None:
            return True
        if self.parent:
            return self.parent.has(name)
        return False

    def all_variables(self) -> Dict[str, Any]:
        """Get all variables visible from this scope."""
        result = {}
        if self.parent:
            result.update(self.parent.all_variables())
        for k in list(result):
            if self.own(k) is not None and self.own(k) != k:
                del result[k]
        result.update(self.variables)
        return result


class Runtime:
    """Runtime state for the olcaBASIC interpreter."""

    def __init__(self):
        self.global_scope = Scope()
        self.current_scope = self.global_scope

        # Default folders for created entities
        self.process_folder: str = ""
        self.flow_folder: str = ""
        # SET IF EXISTS (0.5.2), and what MAKE ... RENAME renamed in
        # this run: later lines naming the old one get the new one
        self.if_exists: str = ""
        self.renamed: Dict[str, Dict[str, str]] = {"process": {},
                                                   "system": {},
                                                   "flow": {}}
        self.previous_folder: str = ""  # for BACK command

        # Navigation mode and per-tree folder tracking
        self.navigation_mode: str = "PROCESSES"  # PROCESSES, FLOWS, METHODS, SYSTEMS
        self.nav_folders: Dict[str, str] = {
            "PROCESSES": "", "FLOWS": "", "METHODS": "", "SYSTEMS": "",
        }
        self.nav_previous: Dict[str, str] = {
            "PROCESSES": "", "FLOWS": "", "METHODS": "", "SYSTEMS": "",
        }

        # DATA queue for DATA/READ statements
        self.data_queue: deque = deque()

        # SUB and FUNCTION definitions
        self.subs: Dict[str, Any] = {}      # name → SubDef node
        self.functions: Dict[str, Any] = {}  # name → FunctionDef node

        # Most recent calculation results
        self.last_results: Optional[Dict] = None
        self.last_results_type: str = ""  # calculate, scenarios, etc.
        self.impact_results = (None, "")  # what RESULT() reads

        # Expressions for variables defined from other variables
        # (LET water_mass = cement_mass * ratio). These become
        # formula parameters in openLCA so they follow scenarios.
        self.var_exprs: Dict[str, Any] = NameDict()

        # Names made with PARAMETER at the top level: these, and only
        # these, become openLCA global parameters. A LET variable is the
        # program's own.
        self.parameters: Dict[str, bool] = NameDict()
        # LET variables already noted as written as fixed numbers
        self.let_noted: set = set()

        # Global parameters already written to openLCA this session:
        # name -> ("value", v) or ("formula", f)
        self.synced_globals: Dict[str, tuple] = NameDict()

        # UNCERTAINTY given on top-level LETs (name -> {"kind", "values"}
        # or None), and what has been written to openLCA so far
        self.var_uncertainty: Dict[str, Any] = {}
        self.synced_uncertainty: Dict[str, Any] = {}

        # The last numbered list (FIND PROCESS, FIND SYSTEM and so on):
        # {"kind": "PROCESS", "items": [{"name", "id", ...}], "line": n}.
        # INPUT ... FROM LIST picks from it.
        self.last_list: Optional[Dict] = None
        # The impacts of each result CALCULATE opened ("" is the current
        # one, else the AS name), for RESULT("category"; name)
        self.result_impacts: Dict[str, list] = {}

        # Scenario accumulator
        self.scenarios: Dict[str, Dict[str, float]] = {}

        # Confirm delete flag
        self.confirm_delete: bool = False

        # Deprecation notes already shown this session
        self.deprecation_shown: set = set()

        # Error handling mode
        self.error_mode: str = "STOP"  # STOP, PRINT, SKIP

        # Last VALIDATE result per product system id (this session)
        self.validation: Dict[str, Dict] = {}

        # Product systems that are out of date because a process in
        # them changed: id -> {"name", "process", "why"}; and the names
        # of systems that must pass VALIDATE again once rebuilt
        self.stale_systems: Dict[str, Dict] = {}
        # (name, reference process id) of systems to check again once
        # rebuilt; changes whose systems could not be read yet
        self.revalidate: set = set()
        self.unmarked_changes: list = []

        # Elementary flows olcaBASIC created (id -> name), the flows
        # already looked at, and the (method, flow id) pairs accepted
        # with IGNORE FACTORS
        self.own_elementary: Dict[str, str] = {}
        self.checked_elementary: set = set()
        self.accepted_no_factors: set = set()

        # Defaults already stated this session
        self.defaults_shown: set = set()

        # Folders created with CDIR or MKDIR that hold nothing yet
        # (openLCA only knows a folder once something is in it)
        self.pending_folders: set = set()
        # which tree each of those was made in (processes, flows, ...):
        # a flow folder is not shown, or found, among the processes
        self.pending_folder_trees: dict = {}
        # Processes this session built (or found already built by an
        # identical block): they are the program's own, wherever they sit
        self.built_processes: set = set()

        # Source of every program run without error, for SAVE PROGRAM
        self.program_history: List[str] = []

        # The active EPD definition, if any (see workflows/epd.py)
        self.epd = None
        self.epd_module: str = ""
        # The data quality registers of the EPDs assessed in this
        # session: product name -> rows (EPD DQ TABLE reads them all)
        self.dq_register: dict = {}

        # Results held open in openLCA: name -> {handle, system, method,
        # line}. "" is the current result (see interp_results.py). The
        # interpreter disposes them; reset() only forgets the names.
        self.open_results: Dict[str, Dict] = {}

    def push_scope(self) -> Scope:
        """Create a new local scope."""
        new_scope = Scope(parent=self.current_scope)
        self.current_scope = new_scope
        return new_scope

    def pop_scope(self):
        """Return to the parent scope."""
        if self.current_scope.parent:
            self.current_scope = self.current_scope.parent

    def get_var(self, name: str) -> Any:
        return self.current_scope.get(name)

    def set_var(self, name: str, value: Any):
        self.current_scope.set(name, value)

    def has_var(self, name: str) -> bool:
        return self.current_scope.has(name)

    def canonical(self, name: str) -> str:
        """NAME as the variable it means was first spelt (names ignore
        case, as in openLCA), or NAME itself if there is none."""
        return self.current_scope.spelling(name) or name

    def is_local(self, name: str) -> bool:
        """True if the name is a variable of a SUB or FUNCTION that is
        running (a parameter, or a variable set inside it), not a
        top-level variable."""
        scope = self.current_scope
        while scope is not None and scope is not self.global_scope:
            if scope.own(name) is not None:
                return True
            scope = scope.parent
        return False

    def get_global_vars(self) -> Dict[str, Any]:
        """Get all global-scope variables (for parameter export)."""
        return dict(self.global_scope.variables)

    def get_numeric_globals(self) -> Dict[str, float]:
        """Get global variables that are numeric."""
        return {
            k: v for k, v in self.global_scope.variables.items()
            if isinstance(v, (int, float)) and not k.endswith("$")
        }

    def is_parameter(self, name: str) -> bool:
        """True if NAME was made with PARAMETER at the top level."""
        return name in self.parameters

    # ── DATA queue ───────────────────────────────────────

    def push_data(self, *values):
        """Add values to the DATA queue."""
        for v in values:
            self.data_queue.append(v)

    def read_data(self) -> Any:
        """Read one value from the DATA queue."""
        if not self.data_queue:
            raise RuntimeError("No more DATA to READ")
        return self.data_queue.popleft()

    def has_data(self) -> bool:
        return len(self.data_queue) > 0

    def clear_data(self):
        self.data_queue.clear()

    # ── Results ──────────────────────────────────────────

    def store_results(self, results: Dict, results_type: str = ""):
        self.last_results = results
        self.last_results_type = results_type
        # what RESULT() reads: the last CALCULATE or RUN SCENARIOS, kept
        # while RESULT queries, trees and SAVE come and go (0.5.2)
        if results_type in ("calculate", "scenarios"):
            self.impact_results = (results, results_type)

    # ── Reset ────────────────────────────────────────────

    def reset(self):
        """Clear all state (for NEW command)."""
        self.global_scope = Scope()
        self.current_scope = self.global_scope
        self.process_folder = ""
        self.flow_folder = ""
        self.if_exists = ""
        self.renamed = {"process": {}, "system": {}, "flow": {}}
        self.previous_folder = ""
        self.navigation_mode = "PROCESSES"
        self.nav_folders = {
            "PROCESSES": "", "FLOWS": "", "METHODS": "", "SYSTEMS": "",
        }
        self.nav_previous = {
            "PROCESSES": "", "FLOWS": "", "METHODS": "", "SYSTEMS": "",
        }
        self.data_queue.clear()
        self.subs.clear()
        self.functions.clear()
        self.last_results = None
        self.last_results_type = ""
        self.impact_results = (None, "")
        self.scenarios.clear()
        self.var_exprs.clear()
        self.parameters.clear()
        self.let_noted.clear()
        self.last_list = None
        self.result_impacts.clear()
        self.synced_globals.clear()
        self.var_uncertainty.clear()
        self.synced_uncertainty.clear()
        self.confirm_delete = False
        self.validation.clear()
        self.defaults_shown.clear()
        self.deprecation_shown.clear()
        self.pending_folders.clear()
        self.pending_folder_trees.clear()
        self.built_processes.clear()
        self.program_history.clear()
        self.epd = None
        self.epd_module = ""
        self.dq_register = {}
        self.open_results.clear()
