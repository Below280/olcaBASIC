"""
AST node types for olcaBASIC.

Each node represents a parsed statement. The interpreter walks
these and dispatches the appropriate engine calls.
"""

from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any


# ── Expressions ──────────────────────────────────────────

@dataclass
class Expr:
    """Base class for expressions."""
    pass


@dataclass
class NumberLiteral(Expr):
    value: float


@dataclass
class StringLiteral(Expr):
    value: str


@dataclass
class Identifier(Expr):
    name: str


@dataclass
class BinOp(Expr):
    left: Expr
    op: str  # +, -, *, /
    right: Expr


@dataclass
class UnaryOp(Expr):
    op: str  # -, NOT
    operand: Expr


@dataclass
class FuncCall(Expr):
    name: str
    args: List[Expr]


@dataclass
class StringConcat(Expr):
    left: Expr
    right: Expr


@dataclass
class Comparison(Expr):
    left: Expr
    op: str  # =, <>, <, >, <=, >=
    right: Expr


@dataclass
class LogicalOp(Expr):
    left: Expr
    op: str  # AND, OR
    right: Expr


# ── Statements ───────────────────────────────────────────

@dataclass
class Statement:
    """Base class for statements."""
    line: int = 0
    # Optional arguments the program left out, so the interpreter can
    # say which defaults it applied (e.g. ["TOP", "ALLOCATE"]).
    defaulted: tuple = ()


@dataclass
class CommentStmt(Statement):
    text: str = ""


@dataclass
class LetStmt(Statement):
    """LET name = expression (a program variable), or PARAMETER name =
    expression [UNCERTAINTY distribution numbers] (an openLCA parameter)"""
    name: str = ""
    expr: Expr = None
    uncertainty: Any = "unset"   # {"kind", "values"}; None removes it
    parameter: bool = False      # written PARAMETER (or PARAM)


@dataclass
class PrintStmt(Statement):
    """PRINT with various sub-commands."""
    sub_command: str = ""  # DATABASE, PROCESSES, METHODS, etc.
    args: List[Expr] = field(default_factory=list)
    top: Expr = None       # TOP n on a list
    save_to: Expr = None   # SAVE "file.csv"
    seps: List[str] = field(default_factory=list)  # "," or ";" between args
    keep_open: bool = False  # the line ended with ;


@dataclass
class PrintResultsStmt(Statement):
    """PRINT RESULTS"""
    pass


@dataclass
class PrintExprStmt(Statement):
    """PRINT expression (plain print)"""
    expr: Expr = None


# ── Data input ───────────────────────────────────────────

@dataclass
class DataStmt(Statement):
    """DATA "name", amount, unit [, PROVIDER "x"]"""
    values: List[Any] = field(default_factory=list)


@dataclass
class InputStmt(Statement):
    """INPUT "prompt", variable [FROM LIST] [DEFAULT value]"""
    prompt: str = ""
    variable: str = ""
    from_list: bool = False   # picks an item of the last numbered list
    default: Expr = None      # the answer when nobody is there to ask


# ── Flow creation ────────────────────────────────────────

@dataclass
class FlowStmt(Statement):
    """MAKE FLOW "name", unit, type [, FOLDER "path"]"""
    if_exists: str = ""      # IF EXISTS USE | PAUSE | RENAME | ASK
    name: Expr = None
    unit: str = ""
    flow_type: str = "PRODUCT"
    folder: Expr = None
    direction: str = ""  # AIR, WATER, SOIL, NATURE (for elementary)
    is_new: bool = False  # NEW marker: always create
    fields: Dict = field(default_factory=dict)  # CAS, FORMULA, SYNONYMS...
    flow_property: Expr = None   # PROPERTY "name", for a unit two have


# ── Exchange (inside a process) ──────────────────────────

@dataclass
class ExchangeDef:
    """An INPUT or OUTPUT line inside a PROCESS block."""
    direction: str = "INPUT"   # INPUT or OUTPUT
    flow_name: Expr = None
    amount: Expr = None        # number, variable, or expression
    unit: str = ""
    is_new: bool = False       # MAKE FLOW: create flow
    is_product: bool = False   # PRODUCT marker (qref)
    is_waste: bool = False     # WASTE marker
    use_type: str = ""         # "PROCESS" or "FLOW" from USE keyword
    legacy_new: bool = False   # written as INPUT NEW / OUTPUT NEW (deprecated)
    pedigree: Any = None       # list of ints, or a string like "(1;2;1;1;3)"
    comment: Expr = None       # COMMENT "text"
    direction_compartment: str = ""  # TO AIR, TO WATER, etc.
    provider: Expr = None      # PROVIDER "name-or-uuid"
    formula: Expr = None       # explicit FORMULA "expr"
    location: Expr = None      # LOCATION "code" for disambiguation
    flow_folder: Expr = None   # FOLDER "path": USE FLOW looks only there
    line: int = 0              # source line of this exchange
    extras: Dict = field(default_factory=dict)  # UNCERTAINTY, AVOIDED,
                                                # COST, SITE, PROPERTY


# ── Bridge ───────────────────────────────────────────────

@dataclass
class BridgeStmt(Statement):
    """BRIDGE block or single-line bridge."""
    if_exists: str = ""      # IF EXISTS USE | PAUSE | RENAME | ASK
    name: Expr = None
    unit: str = ""
    is_waste: bool = False
    folder: Expr = None
    provider: Expr = None
    provider_flow: Expr = None
    provenance: Dict = None        # DATA PRIMARY|SECONDARY|PROXY ...
    electricity: str = ""          # CONTRACT, RESIDUAL or CONSUMPTION
    country: Expr = None           # COUNTRY "GB"
    region: Expr = None            # REGION "name" (sub-national grid)
    energy_source: Expr = None     # ENERGY SOURCE "wind"
    location_based_provider: Expr = None   # LOCATION BASED PROVIDER "uuid"
    ratings: Dict = field(default_factory=dict)   # RATING aspect "level" ...
    provider_location: Expr = None  # PROVIDER "name" LOCATION "code"
    flow_property: Expr = None     # PROPERTY "name", for a unit two have
    # the conversion: how much of the provider one bridge unit takes
    # (INPUT for a product bridge, OUTPUT for a waste bridge), in the
    # provider's unit, and how much of the bridge flow that is for
    provider_amount: Expr = None
    provider_unit: str = ""
    own_amount: Expr = None
    local_params: List = field(default_factory=list)   # PARAMETER in the block
    bridge_flow: Expr = None   # FLOW "name": a flow several bridges share


# ── Process ──────────────────────────────────────────────

@dataclass
class ProcessStmt(Statement):
    """PROCESS block with exchanges and local parameters."""
    if_exists: str = ""      # IF EXISTS USE | PAUSE | RENAME | ASK
    name: Expr = None
    location: Expr = None
    folder: Expr = None
    description: Expr = None
    flow_schema: Expr = None
    process_schema: Expr = None
    exchanges: List[ExchangeDef] = field(default_factory=list)
    local_params: List[LetStmt] = field(default_factory=list)
    read_data: bool = False  # READ INPUTS FROM DATA
    provenance: Dict = None  # DATA PRIMARY|SECONDARY|PROXY ...
    control: str = ""        # CONTROL DIRECT|NONE
    fields: Dict = field(default_factory=dict)  # ALLOCATION, DOCUMENT, ...
    ratings: Dict = field(default_factory=dict)  # RATING aspect "level" ...


# ── Edit process ─────────────────────────────────────────

@dataclass
class EditProcessStmt(Statement):
    """EDIT PROCESS block."""
    target: Expr = None  # name or UUID
    add_exchanges: List[ExchangeDef] = field(default_factory=list)
    update_exchanges: List[Dict] = field(default_factory=list)
    remove_exchanges: List[Dict] = field(default_factory=list)
    add_params: List[LetStmt] = field(default_factory=list)
    update_params: Dict[str, float] = field(default_factory=dict)
    set_description: Expr = None
    set_category: Expr = None
    set_location: Expr = None
    provenance: Dict = None  # DATA PRIMARY|SECONDARY|PROXY ...
    control: str = ""        # CONTROL DIRECT|NONE
    update_param_lines: Dict[str, int] = field(default_factory=dict)
    fields: Dict = field(default_factory=dict)  # ALLOCATION, DOCUMENT, ...
    param_uncertainty: Dict = field(default_factory=dict)  # name -> spec
    remove_allocation: List = field(default_factory=list)
    remove_social: List = field(default_factory=list)
    ratings: Dict = field(default_factory=dict)  # RATING aspect "level" ...


@dataclass
class EditSystemStmt(Statement):
    """EDIT SYSTEM "name" ... END EDIT: parameter sets and analysis
    groups stored on a product system."""
    target: Expr = None
    parameter_sets: List[Dict] = field(default_factory=list)
    analysis_groups: List[Dict] = field(default_factory=list)
    remove_parameter_sets: List = field(default_factory=list)
    remove_analysis_groups: List = field(default_factory=list)
    set_description: Expr = None


# ── Edit flow / update parameter ─────────────────────

@dataclass
class EditFlowStmt(Statement):
    """EDIT FLOW "name" ... END EDIT"""
    target: Expr = None
    operations: List[Dict] = field(default_factory=list)


@dataclass
class UpdateParamStmt(Statement):
    """UPDATE PARAMETER name = expr (writes the global parameter now)"""
    name: str = ""
    expr: Expr = None


# ── System ───────────────────────────────────────────────

@dataclass
class SystemStmt(Statement):
    """SYSTEM block — create a product system."""
    if_exists: str = ""      # IF EXISTS USE | PAUSE | RENAME | ASK
    process_ref: Expr = None
    linking: str = "PREFER_DEFAULTS"
    target_amount: Expr = None
    target_unit: str = ""
    target_property: Expr = None
    folder: Expr = None
    parameter_sets: List[Dict] = field(default_factory=list)
    analysis_groups: List[Dict] = field(default_factory=list)
    prefer: str = ""            # UNIT or SYSTEM (PREFER ... PROCESSES)
    cutoff: Expr = None


# ── Calculation ──────────────────────────────────────────

@dataclass
class CalculateStmt(Statement):
    """CALCULATE "system" USING "method" [ALLOCATE x] [AMOUNT n unit
    [PROPERTY "x"]] [WITH COSTS] [WITH REGIONALISATION] [NW SET "name"]
    [PARAMETER SET "name"] [IGNORE FACTORS "flow"] [AS name]"""
    system: Expr = None
    method: Expr = None
    allocation: str = ""
    amount: Expr = None
    unit: str = ""
    flow_property: Expr = None
    with_costs: bool = False
    with_regionalisation: bool = False
    nw_set: Expr = None
    parameter_set: Expr = None
    ignore_factors: List[Expr] = field(default_factory=list)
    result_name: str = ""     # AS name: keep open under this name
    categories: List[Expr] = field(default_factory=list)  # CATEGORY: shown


@dataclass
class ResultQueryStmt(Statement):
    """RESULT <query> ... [IN name] [TOP n] [SAVE "file"]: read one
    thing from an open result."""
    query: str = ""                      # engine query name
    args: Dict[str, Any] = field(default_factory=dict)   # Expr or plain
    result_name: str = ""                # IN name; "" is the current result
    top: int = 0
    save: Expr = None
    words: str = ""                      # the command as typed, for messages


@dataclass
class CloseResultStmt(Statement):
    """CLOSE RESULT [name | ALL]"""
    name: str = ""
    all: bool = False


@dataclass
class MonteCarloStmt(Statement):
    """MONTECARLO "system" USING "method" RUNS n"""
    system: Expr = None
    method: Expr = None
    runs: int = 1000
    allocation: str = ""


# ── Scenarios ────────────────────────────────────────────

@dataclass
class ScenarioDef:
    """A SCENARIO block."""
    name: str = ""
    overrides: Dict[str, Expr] = field(default_factory=dict)


@dataclass
class ScenarioStmt(Statement):
    """SCENARIO "name" ... END SCENARIO (accumulated by interpreter)."""
    name: str = ""
    overrides: List[LetStmt] = field(default_factory=list)


@dataclass
class RunScenariosStmt(Statement):
    """RUN SCENARIOS ON "system" USING "method" [FROM csv] [SAVE csv]"""
    system: Expr = None
    method: Expr = None
    from_csv: Expr = None
    save_to: Expr = None
    allocation: str = ""
    from_system: bool = False   # FROM SYSTEM: the stored parameter sets
    categories: List[Expr] = field(default_factory=list)  # CATEGORY: shown


# ── Sensitivity ──────────────────────────────────────────

@dataclass
class SensitivityStmt(Statement):
    """SENSITIVITY block."""
    system: Expr = None
    method: Expr = None
    variation_pct: float = 20.0
    parameters: List[str] = field(default_factory=list)
    from_csv: Expr = None
    save_to: Expr = None
    allocation: str = ""
    parameter_lines: List[int] = field(default_factory=list)  # one per VARY name
    categories: List[Expr] = field(default_factory=list)  # CATEGORY: shown
    # VARY ALL IN PROCESS "name" / VARY ALL "text": {"process"|"text": Expr,
    # "line": n}, worked out from the system's parameters when it runs
    vary_all: List[Dict] = field(default_factory=list)


# ── Audit / validation ──────────────────────────────────

@dataclass
class ValidateStmt(Statement):
    """VALIDATE "system" [WITH CALCULATION]"""
    system: Expr = None
    with_calc: bool = False


@dataclass
class ExtractStmt(Statement):
    """EXTRACT FOLDER "path" """
    folder: Expr = None


@dataclass
class AuditStmt(Statement):
    """AUDIT FOLDER "path" """
    folder: Expr = None


# ── Delete ───────────────────────────────────────────────

@dataclass
class DeleteStmt(Statement):
    """DELETE PROCESS/SYSTEM "ref" (flows are deleted in openLCA)"""
    entity_type: str = ""  # PROCESS, FLOW, SYSTEM, FOLDER
    ref: Expr = None
    with_contents: bool = False   # DELETE FOLDER "x" WITH CONTENTS


# ── Output ───────────────────────────────────────────────

@dataclass
class SaveResultsStmt(Statement):
    """SAVE RESULTS "filename" """
    filename: Expr = None


@dataclass
class IfStmt(Statement):
    """IF condition THEN ... [ELSE ...] END IF"""
    condition: Expr = None
    then_body: List[Statement] = field(default_factory=list)
    else_body: List[Statement] = field(default_factory=list)


@dataclass
class ForStmt(Statement):
    """FOR var = start TO end [STEP n] ... NEXT"""
    variable: str = ""
    start: Expr = None
    end: Expr = None
    step: Expr = None
    body: List[Statement] = field(default_factory=list)


@dataclass
class ForEachStmt(Statement):
    """FOR EACH var IN val1, val2 ... NEXT"""
    variable: str = ""
    values: List[Expr] = field(default_factory=list)
    body: List[Statement] = field(default_factory=list)


@dataclass
class WhileStmt(Statement):
    """WHILE condition ... WEND"""
    condition: Expr = None
    body: List[Statement] = field(default_factory=list)


# ── Subroutines ──────────────────────────────────────────

@dataclass
class SubDef(Statement):
    """SUB name(params) ... END SUB"""
    name: str = ""
    params: List[str] = field(default_factory=list)
    body: List[Statement] = field(default_factory=list)


@dataclass
class SubCall(Statement):
    """name arg1, arg2, ..."""
    name: str = ""
    args: List[Expr] = field(default_factory=list)


@dataclass
class FunctionDef(Statement):
    """FUNCTION name(params) AS type ... END FUNCTION"""
    name: str = ""
    params: List[str] = field(default_factory=list)
    body: List[Statement] = field(default_factory=list)


# ── File operations ──────────────────────────────────────

@dataclass
class RunFileStmt(Statement):
    """RUN "filename.baslca" """
    filename: Expr = None


@dataclass
class LoadStmt(Statement):
    """LOAD "file.baslca": put a program in memory without running it"""
    filename: Expr = None


@dataclass
class ListStmt(Statement):
    """LIST: show the program in memory"""


@dataclass
class RunMemoryStmt(Statement):
    """RUN on its own: run the program in memory"""


@dataclass
class IncludeStmt(Statement):
    """INCLUDE "filename.baslca" """
    filename: Expr = None


# ── Find ─────────────────────────────────────────────────

@dataclass
class FindStmt(Statement):
    """LET var = FIND PROCESS/FLOW/METHOD/CHEMICAL "term" [AT "loc"]"""
    entity_type: str = ""  # PROCESS, FLOW, METHOD, CHEMICAL
    search_term: Expr = None
    location: Expr = None
    category: Expr = None
    assign_to: str = ""  # variable name to store result
    top: Expr = None     # TOP n: the first n, numbered
    save_to: Expr = None  # SAVE "file.csv"


# ── Show ─────────────────────────────────────────────────

@dataclass
class ShowStmt(Statement):
    """SHOW PROCESS/FLOW/PARAMETER "name" [INPUTS|OUTPUTS|LOCATION|...]"""
    entity_type: str = ""   # PROCESS, FLOW, PARAMETER
    ref: Expr = None
    sub_command: str = ""   # INPUTS, OUTPUTS, LOCATION, DESCRIPTION, UNITS, VALUE, or empty (all)
    filter: Expr = None     # text filter (SHOW SYSTEM ... LINKS "text" or PARAMS "text")
    limit: int = 0          # SHOW FLOW ... USAGE LIMIT n
    from_csv: Expr = None   # PARAMS FROM "names.csv": the names to look up
    save_to: Expr = None    # PARAMS ... SAVE "values.csv"


# ── Link ─────────────────────────────────────────────────

@dataclass
class LinkStmt(Statement):
    """LINK PROCESS "source" TO PROCESS "target" WITH amount, unit"""
    source_type: str = "PROCESS"
    source: Expr = None
    target_type: str = "PROCESS"
    target: Expr = None
    amount: Expr = None
    unit: str = ""


# ── Navigate ─────────────────────────────────────────────

@dataclass
class NavigateStmt(Statement):
    """NAVIGATE [PROCESSES|FLOWS|METHODS|SYSTEMS]"""
    target: str = ""  # empty = show menu


# ── Tree ─────────────────────────────────────────────────

@dataclass
class MoveStmt(Statement):
    """MOVE PROCESS/FLOW/SYSTEM "ref" TO "folder" """
    entity_type: str = ""   # PROCESS, FLOW, SYSTEM
    ref: Expr = None
    destination: Expr = None  # folder path, or None for current SET folder


# ── REPL commands ────────────────────────────────────────

@dataclass
class SetFolderStmt(Statement):
    """SET PROCESS FOLDER / SET FLOW FOLDER"""
    folder: Expr = None
    target: str = "PROCESS"  # PROCESS or FLOW


@dataclass
class CatStmt(Statement):
    """CAT/LS [path] [*pattern*] — list category contents"""
    path: Expr = None
    entity_type: str = ""  # FLOWS, PROCESSES, SYSTEMS, or empty
    filter_pattern: str = ""  # wildcard filter like *concrete*


@dataclass
class DirStmt(Statement):
    """DIR "path" — navigate to folder"""
    path: Expr = None


@dataclass
class CdStmt(Statement):
    """CD [path] — alias for DIR (undocumented)"""
    path: Expr = None


@dataclass
class UpStmt(Statement):
    """UP — go up one level"""
    pass


@dataclass
class PwdStmt(Statement):
    """PWD — show current folders"""
    pass


@dataclass
class BackStmt(Statement):
    """BACK — toggle to previous directory"""
    pass


@dataclass
class CdirStmt(Statement):
    """CDIR "name" — create a category folder"""
    name: Expr = None


# ── EPD workflow ─────────────────────────────────────────

@dataclass
class EpdStmt(Statement):
    """EPD "name" ... END EPD: the definition of an EPD."""
    name: Expr = None
    fields: Dict[str, Any] = field(default_factory=dict)
    lines: Dict[str, int] = field(default_factory=dict)   # field -> line


@dataclass
class ModuleStmt(Statement):
    """MODULE A1 ... TOTAL "name" ... END MODULE"""
    code: str = ""
    body: List[Statement] = field(default_factory=list)
    total: Dict = None                 # {"name", "flow", "amount", "unit", "line"}
    net_flows: List[Dict] = field(default_factory=list)


@dataclass
class EpdCommandStmt(Statement):
    """EPD SYSTEMS | CHECK | CALCULATE | DATA QUALITY | REPORT | STATUS | CLOSE"""
    command: str = ""
    argument: Expr = None              # report file, or the SKIP reason
    skip: bool = False                 # EPD CHECK SKIP "reason"
    location_based: bool = False       # EPD REPORT ... LOCATION BASED
    replace: bool = False              # EPD SAVE REPLACE
    parameter_set: Expr = None         # EPD DATA QUALITY PARAMETER SET "x"
    from_file: Expr = None             # EPD DATA QUALITY FROM "file.csv"
    options: Dict = field(default_factory=dict)   # EPD SAVE: who and when


@dataclass
class NewFromTemplateStmt(Statement):
    """NEW FROM TEMPLATE "name" AS "file" """
    template: Expr = None
    filename: Expr = None


@dataclass
class ParameteriseStmt(Statement):
    """PARAMETERISE PROCESS "name" [LOCATION "code"] [ALL] CONFIRM"""
    target: Expr = None
    location: Expr = None
    all_flows: bool = False    # ALL: elementary flows too
    confirm: bool = False


@dataclass
class MkdirStmt(Statement):
    """MKDIR "name": create a folder without entering it (Linux form)"""
    name: Expr = None


@dataclass
class SaveProgramStmt(Statement):
    """SAVE "file.baslca" / SAVE PROGRAM "file": save what has been run"""
    filename: Expr = None


@dataclass
class HelpStmt(Statement):
    topic: str = ""


@dataclass
class ClearStmt(Statement):
    pass


@dataclass
class RefreshStmt(Statement):
    pass


@dataclass
class ExitStmt(Statement):
    pass


@dataclass
class ConfirmDeleteStmt(Statement):
    """CONFIRM DELETE ON/OFF"""
    enabled: bool = True


# ── Every entity type (olcaBASIC 0.4.0) ──────────────────

@dataclass
class EntityFindStmt(Statement):
    """FIND <type> ["term"] [IN "folder"] for the types FIND did not
    cover before 0.4.0."""
    entity_type: str = ""
    term: Expr = None
    folder: Expr = None
    top: Expr = None       # TOP n
    save_to: Expr = None   # SAVE "file.csv"


@dataclass
class EntityShowStmt(Statement):
    """SHOW <type> "name" [JSON | USAGE]"""
    entity_type: str = ""
    ref: Expr = None
    mode: str = ""              # "", "JSON", "USAGE"


@dataclass
class EntityDeleteStmt(Statement):
    """DELETE <type> "name" [CONFIRM]"""
    entity_type: str = ""
    ref: Expr = None
    confirm: bool = False


@dataclass
class EntityMoveStmt(Statement):
    """MOVE <type> "name" TO "folder" """
    entity_type: str = ""
    ref: Expr = None
    destination: Expr = None


@dataclass
class EntityExportStmt(Statement):
    """EXPORT <type> "name" TO "file.zip" (JSON-LD, written by
    openLCA)."""
    entity_type: str = ""
    ref: Expr = None
    filename: Expr = None


@dataclass
class SetIfExistsStmt(Statement):
    """SET IF EXISTS USE | PAUSE | RENAME | ASK (0.5.2): what MAKE does
    when the process, flow, bridge or system is there already"""
    policy: str = ""


@dataclass
class CopyStmt(Statement):
    """COPY <type> "name" AS "new name" [FOLDER "path"] (0.5.1)"""
    entity_type: str = ""
    ref: Expr = None
    new_name: Expr = None
    folder: Expr = None


@dataclass
class RenameStmt(Statement):
    """RENAME <type> "name" AS "new name" (0.5.1): same UUID"""
    entity_type: str = ""
    ref: Expr = None
    new_name: Expr = None


@dataclass
class ImportStmt(Statement):
    """IMPORT "file.json" | "file.zip" [OVERWRITE] (0.5.1): JSON-LD.
    The database wins a conflict unless OVERWRITE says the file does."""
    filename: Expr = None
    overwrite: bool = False


@dataclass
class BelowStmt(Statement):
    """Below"""


@dataclass
class MakeEntityStmt(Statement):
    """MAKE or EDIT ACTOR | SOURCE | CURRENCY | LOCATION | UNITS |
    PROPERTY | SOCIAL INDICATOR | DQ SYSTEM "name" ... END.

    fields: [(key, expr-or-value, line)]; items: the units of a unit
    group ({"name", "factor", "reference", "synonyms", "line"}) or the
    indicators of a data quality system ({"name", "line", "scores":
    [{"position", "label", "description", "uncertainty"}]}); None when
    the block has none."""
    entity_type: str = ""
    name: Expr = None
    folder: Expr = None
    fields: List = field(default_factory=list)
    items: Optional[List] = None
    editing: bool = False


@dataclass
class MethodStmt(Statement):
    """MAKE METHOD "name" ... END METHOD, EDIT METHOD "name" [CONFIRM]
    ... END EDIT.

    categories: [{"name", "unit", "direction", "code", "description",
    "parameters": [{"name", "value", "formula"}], "factors": [{"flow",
    "compartment", "value", "formula", "unit", "location",
    "uncertainty", "line"}], "remove_factors": [...], "line"}]
    nw_sets: [{"name", "unit", "factors": [{"category",
    "normalisation", "weighting", "line"}], "line"}]"""
    name: Expr = None
    folder: Expr = None
    description: Expr = None
    source: Expr = None
    code: Expr = None
    categories: List[Dict] = field(default_factory=list)
    nw_sets: List[Dict] = field(default_factory=list)
    remove_categories: List = field(default_factory=list)
    remove_nw_sets: List = field(default_factory=list)
    editing: bool = False
    confirm: bool = False


@dataclass
class ProjectStmt(Statement):
    """MAKE PROJECT "name" ... END PROJECT.

    variants: [{"name", "system", "amount", "unit", "allocation",
    "disabled", "description", "values": [{"name", "value", "process",
    "line"}], "line"}]"""
    name: Expr = None
    folder: Expr = None
    method: Expr = None
    nw_set: Expr = None
    description: Expr = None
    with_costs: bool = False
    with_regionalisation: bool = False
    variants: List[Dict] = field(default_factory=list)


@dataclass
class CalculateProjectStmt(Statement):
    """CALCULATE PROJECT "name" """
    name: Expr = None


@dataclass
class SaveResultAsStmt(Statement):
    """STORE RESULT "name" [FOLDER "path"] [REPLACE] [IN name]"""
    name: Expr = None
    folder: Expr = None
    description: Expr = None
    replace: bool = False
    result_name: str = ""


@dataclass
class ShutdownStmt(Statement):
    """SHUTDOWN SERVER CONFIRM"""
    confirm: bool = False


# ── EPD toolkit (olcaBASIC 0.4.0) ────────────────────────

@dataclass
class EpdDocumentStmt(Statement):
    """EPD DOCUMENT "file.md" ... END EPD DOCUMENT"""
    filename: Expr = None
    lines: List[Dict] = field(default_factory=list)
    # each {"key", "args": [Expr], "options": {word: Expr}, "modules":
    # [codes], "unit": str, "line"}


@dataclass
class EpdSensitivityStmt(Statement):
    """EPD SENSITIVITY BY n% ... GROUP "name" VARY a, b ... END EPD
    SENSITIVITY"""
    percent: float = 0.0
    groups: List[Dict] = field(default_factory=list)  # {"name", "params", "line"}
    save: Expr = None
