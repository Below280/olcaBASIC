"""
Runtime state for olcaBASIC.

Manages variables, scopes, the DATA queue, SUB/FUNCTION
definitions, and results storage.
"""

from typing import Any, Dict, List, Optional
from collections import deque


class Scope:
    """A variable scope (global or local)."""

    def __init__(self, parent: Optional["Scope"] = None):
        self.variables: Dict[str, Any] = {}
        self.parent = parent

    def get(self, name: str) -> Any:
        if name in self.variables:
            return self.variables[name]
        if self.parent:
            return self.parent.get(name)
        raise NameError(f"Variable '{name}' is not defined")

    def set(self, name: str, value: Any):
        self.variables[name] = value

    def has(self, name: str) -> bool:
        if name in self.variables:
            return True
        if self.parent:
            return self.parent.has(name)
        return False

    def all_variables(self) -> Dict[str, Any]:
        """Get all variables visible from this scope."""
        result = {}
        if self.parent:
            result.update(self.parent.all_variables())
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

        # Expressions for variables defined from other variables
        # (LET water_mass = cement_mass * ratio). These become
        # formula parameters in openLCA so they follow scenarios.
        self.var_exprs: Dict[str, Any] = {}

        # Global parameters already written to openLCA this session:
        # name -> ("value", v) or ("formula", f)
        self.synced_globals: Dict[str, tuple] = {}

        # UNCERTAINTY given on top-level LETs (name -> {"kind", "values"}
        # or None), and what has been written to openLCA so far
        self.var_uncertainty: Dict[str, Any] = {}
        self.synced_uncertainty: Dict[str, Any] = {}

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
        self.revalidate: set = set()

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

    def is_local(self, name: str) -> bool:
        """True if the name is a variable of a SUB or FUNCTION that is
        running (a parameter, or a variable set inside it), not a
        top-level variable."""
        scope = self.current_scope
        while scope is not None and scope is not self.global_scope:
            if name in scope.variables:
                return True
            scope = scope.parent
        return False

    def get_global_vars(self) -> Dict[str, Any]:
        """Get all global-scope variables (for parameter export)."""
        return dict(self.global_scope.variables)

    def get_numeric_globals(self) -> Dict[str, float]:
        """Get global variables that are numeric (for openLCA parameters)."""
        return {
            k: v for k, v in self.global_scope.variables.items()
            if isinstance(v, (int, float)) and not k.endswith("$")
        }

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

    # ── Reset ────────────────────────────────────────────

    def reset(self):
        """Clear all state (for NEW command)."""
        self.global_scope = Scope()
        self.current_scope = self.global_scope
        self.process_folder = ""
        self.flow_folder = ""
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
        self.scenarios.clear()
        self.var_exprs.clear()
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
