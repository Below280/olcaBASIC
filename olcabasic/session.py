"""
Session: one openLCA connection, one engine, and the state of the
olcaBASIC programs run on it.

    from olcabasic import Session

    s = Session(port=8080)            # or Session(offline=True)
    r = s.run('FIND PROCESS "cement"')
    r.ok          # bool
    r.text        # what a terminal user would have seen
    r.data        # structured results (dicts) from engine calls
    r.errors      # [{line, message, hint}]
    r.warnings    # [{line, message, level}]

State persists between run() calls: variables, folders, scenarios, the
last results, CONFIRM DELETE and the calculation results that are open
in openLCA. run() holds a lock for its whole duration, so two programs
can never write to openLCA at once (openLCA corrupts product systems
that are created concurrently).

A Session that has calculated holds results open in openLCA (CALCULATE
keeps its result so that RESULT can read from it). close() disposes
them; so do reset(), leaving a `with Session(...)` block, and the end of
the Python process.
"""

import atexit
import threading
import time
import weakref
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .bridge import LCABridge
from .errors import BasicError, error_dict
from .interpreter import source_that_ran, Interpreter
from .output import RecordingSink
from .parser import ParseError, parse
from .runtime import Runtime
from . import dryrun
from .trace import (CALCULATIONS, Tracer, TracingClient, calculation_summary,
                    database_record)


@dataclass
class RunResult:
    """What one Session.run() call produced."""

    ok: bool = True
    text: str = ""
    data: List[Dict[str, Any]] = field(default_factory=list)
    errors: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"ok": self.ok, "text": self.text, "data": self.data,
                "errors": self.errors, "warnings": self.warnings}

    def __bool__(self) -> bool:
        return self.ok


class Session:
    """One connection to openLCA and the state that goes with it."""

    def __init__(self, port: int = 8080, offline: bool = False,
                 client=None, engine=None, trace=None):
        """port: openLCA's IPC port.
        offline: no connection at all; BASIC still runs, anything that
        needs openLCA is refused.
        client / engine: use an existing olca_ipc.Client (or anything
        with the same methods) or an existing Engine.
        trace: a file name (or a Tracer) to record each run in, one JSON
        object a line; without it, the OLCABASIC_TRACE environment
        variable names the file, and with neither there is no trace."""
        self.port = port
        self.offline = offline
        self.lock = threading.RLock()
        self.runtime = Runtime()
        self.bridge: Optional[LCABridge] = None
        if engine is None and client is not None:
            from .engine import Engine
            engine = Engine(client)
        if engine is not None:
            self.bridge = LCABridge(port=port, engine=engine)
        self.interpreter = Interpreter(self.bridge, out=RecordingSink(),
                                       runtime=self.runtime)
        if isinstance(trace, str):
            trace = Tracer(trace)
        self.tracer = trace if trace is not None else \
            Tracer.from_environment()
        self.interpreter.tracer = self.tracer
        self._runs = 0
        self._database_traced = False
        if self.tracer is not None:
            self._trace_writes()
        if not offline and self.bridge is None:
            self.connect()
        atexit.register(_close_at_exit, weakref.ref(self))

    # ── connection ───────────────────────────────────────────

    def connect(self) -> bool:
        """Connect (or reconnect) to openLCA. Returns True if it answers.
        Called on creation and again by run() while there is no
        connection, so openLCA can be started after the Session."""
        if self.offline:
            return False
        if self.connected:
            return True
        bridge = LCABridge(port=self.port)
        if bridge.connect():
            self.bridge = bridge
            self.interpreter.bridge = bridge
            if getattr(self, "tracer", None) is not None:
                self._trace_writes()
            return True
        return False

    @property
    def connected(self) -> bool:
        return self.bridge is not None and self.bridge.connected

    @property
    def engine(self):
        """The Engine, or None when there is no connection."""
        return self.bridge.engine if self.bridge is not None else None

    @property
    def client(self):
        """The olca_ipc.Client the engine uses, or None."""
        engine = self.engine
        return engine.client if engine is not None else None

    # ── running programs ─────────────────────────────────────

    def run(self, code: str, dry_run: bool = False,
            filename: str = "",
            time_limit: Optional[float] = None) -> RunResult:
        """Run olcaBASIC code. The program stops at its first error.

        dry_run=True parses the program and checks what can be checked
        without openLCA (names, blocks, files, things that would need
        an answer from the keyboard). Nothing is executed.

        time_limit (seconds) stops the program before the first line
        that starts after the limit. A single long openLCA calculation
        is not cut short: it finishes, and the next line is refused.
        """
        with self.lock:
            tracer = self.tracer
            if tracer is None:
                return self._run(code, dry_run, filename, time_limit)
            self._runs += 1
            started = time.monotonic()
            tracer.write("run", run=self._runs, code=code, dry_run=dry_run,
                         filename=filename)
            result = self._run(code, dry_run, filename, time_limit)
            for e in result.errors:
                if e.get("rule"):
                    tracer.write("rule", run=self._runs, rule=e["rule"],
                                 line=e.get("line", 0), outcome="refused",
                                 message=e.get("message", ""),
                                 hint=e.get("hint", ""))
            tracer.write("run_end", run=self._runs, ok=result.ok,
                         errors=result.errors,
                         warnings=len(result.warnings),
                         seconds=round(time.monotonic() - started, 3))
            return result

    def _run(self, code: str, dry_run: bool, filename: str,
             time_limit: Optional[float]) -> RunResult:
        # each program reads the product systems it checks afresh
        self.interpreter.__dict__.pop("_systems_reread", None)
        with self.lock:
            sink = RecordingSink()
            interp = self.interpreter
            interp.out = sink
            errors: List[Dict] = []
            try:
                source = interp._process_includes(code, filename)
                statements = parse(source)
            except ParseError as e:
                errors.append(error_dict(e.message, e.line, e.hint,
                                         getattr(e, "rule", "")))
                sink.write(f"Parse error: {e}")
                return self._result(sink, errors)
            except BasicError as e:
                errors.append(e.as_dict())
                sink.write(f"  Error: {e}")
                return self._result(sink, errors)
            except RecursionError:
                errors.append(error_dict(
                    "The program nests too deeply to read (brackets, "
                    "expressions or blocks inside one another, thousands "
                    "deep).", 0, "Split the expression with LET."))
                sink.write(f"Parse error: {errors[-1]['message']}")
                return self._result(sink, errors)

            if dry_run:
                try:
                    report = dryrun.check(statements, self.runtime,
                                          connected=self.connected)
                except RecursionError:
                    errors.append(error_dict(
                        "The program nests too deeply to check (an "
                        "expression thousands of terms long).", 0,
                        "Split the expression with LET."))
                    sink.write(f"  Error: {errors[-1]['message']}")
                    return self._result(sink, errors)
                sink.lines.extend(report.text_lines())
                sink.line = 0
                sink.data("DRY RUN", "dry_run", report.summary())
                sink.warnings.extend(report.warnings)
                return self._result(sink, report.errors)

            if not self.offline and not self.connected:
                self.connect()
            # What a program reads about product systems is read again
            # for each run: a system can be relinked between two runs in
            # the openLCA app or by another tool, and the gates at
            # CALCULATE and VALIDATE must see it as it is now.
            engine = self.engine
            if engine is not None and hasattr(engine,
                                               "forget_system_members"):
                engine.forget_system_members()

            interp._stop_requested = False
            # a run inside a run (session.run from python_exec) keeps the
            # outer run's limit if that ends sooner
            outer_limit = (interp.deadline, interp.time_limit)
            if time_limit and (interp.deadline is None or
                               time.monotonic() + time_limit
                               < interp.deadline):
                interp.time_limit = time_limit
                interp.deadline = time.monotonic() + time_limit
            # a program always starts at the top level, whatever the last
            # one was doing when it stopped
            interp.runtime.current_scope = interp.runtime.global_scope
            ran = set()
            tops = [st for st in statements if st is not None]
            for index, stmt in enumerate(tops):
                if interp._stop_requested:
                    break
                step = time.monotonic()
                seen = len(sink.results)
                try:
                    interp._execute(stmt)
                except BasicError as e:
                    errors.append(e.as_dict())
                    sink.write(f"  Error: {e}")
                    self._trace_line(stmt, "error", step, sink, seen,
                                     e.rule)
                    break
                except RecursionError:
                    line = sink.line or getattr(stmt, "line", 0)
                    err = error_dict(
                        "This line nests too deeply to work out (an "
                        "expression thousands of terms long, or a SUB or "
                        "FUNCTION that calls itself without end).", line,
                        "Split the expression with LET, or give the "
                        "recursion a way to stop.")
                    errors.append(err)
                    sink.write(f"  Error: Line {line}: {err['message']}")
                    self._trace_line(stmt, "error", step, sink, seen)
                    break
                except Exception as e:  # engine or openLCA failure
                    line = sink.line or getattr(stmt, "line", 0)
                    err = error_dict(str(e) or type(e).__name__, line)
                    errors.append(err)
                    shown = " ".join(p for p in (err["message"],
                                                 err["hint"]) if p)
                    sink.write(f"  Error: Line {line}: {shown}")
                    self._trace_line(stmt, "error", step, sink, seen)
                    break
                else:
                    ran.add(index)
                    self._trace_line(stmt, "ok", step, sink, seen)
            interp._flush_print()   # a last PRINT ...; is still written
            interp.deadline, interp.time_limit = outer_limit
            if not errors and not all(
                    type(st).__name__ in ("SaveProgramStmt", "HelpStmt",
                                          "LoadStmt", "ListStmt",
                                          "RunMemoryStmt")
                    for st in statements):
                self.runtime.program_history.append(code)
            elif errors and len(ran) < len(tops):
                # what ran before the error may have changed the model,
                # so the saved program keeps it (0.6.2)
                stopped = tops[len(ran)].line if ran == set(
                    range(len(ran))) else 0
                kept = source_that_ran(source, tops, ran, stopped)
                if kept:
                    self.runtime.program_history.append(kept)
            return self._result(sink, errors)

    def _trace_writes(self) -> None:
        """Put the openLCA client behind one that records every write,
        and record once what database this is."""
        engine = getattr(self.bridge, "engine", None)
        if engine is None or self.tracer is None:
            return
        if not isinstance(engine.client, TracingClient):
            engine.client = TracingClient(
                engine.client, self.tracer,
                lambda: getattr(self.interpreter, "_line", 0))
        if not self._database_traced:
            self._database_traced = True
            try:
                self.tracer.write("database", **database_record(engine))
            except Exception as e:
                self.tracer.write("database", error=str(e))

    def _trace_line(self, stmt, outcome: str, started: float,
                    sink: RecordingSink, seen: int, rule: str = "") -> None:
        """One top-level statement in the trace (a block counts as one,
        at its first line), and the calculations it made."""
        tracer = self.tracer
        if tracer is None:
            return
        fields = {"run": self._runs, "line": getattr(stmt, "line", 0),
                  "command": type(stmt).__name__.replace("Stmt", ""),
                  "outcome": outcome,
                  "seconds": round(time.monotonic() - started, 3)}
        if rule:
            fields["rule"] = rule
        tracer.write("line", **fields)
        for item in sink.results[seen:]:
            if item.get("call") in CALCULATIONS:
                tracer.write("calculation", run=self._runs,
                             line=item.get("line", 0),
                             **calculation_summary(item["call"],
                                                   item.get("result")))

    @staticmethod
    def _result(sink: RecordingSink, errors: List[Dict]) -> RunResult:
        return RunResult(ok=not errors, text=sink.text(), data=sink.results,
                         errors=errors, warnings=sink.warnings)

    def reset(self) -> None:
        """Clear the session's state: variables, SUBs, folders,
        scenarios, last results, CONFIRM DELETE. Results that were open
        in openLCA are disposed. The database is not touched and the
        connection stays open."""
        with self.lock:
            self.interpreter.close_results()
            self.runtime.reset()

    def close(self) -> int:
        """Dispose every calculation result this session holds open in
        openLCA. Returns how many there were. The session stays usable."""
        with self.lock:
            return self.interpreter.close_results()

    def __enter__(self) -> "Session":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    @property
    def open_results(self) -> List[str]:
        """Names of the results that are open ("" is the current one)."""
        return list(self.runtime.open_results)

    # ── state, for callers that want to look ─────────────────

    @property
    def variables(self) -> Dict[str, Any]:
        return self.runtime.get_global_vars()

    @property
    def last_results(self):
        return self.runtime.last_results


def _close_at_exit(ref) -> None:
    session = ref()
    if session is not None:
        try:
            session.interpreter.close_results()
        except Exception:
            pass
