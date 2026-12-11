"""
The rules olcaBASIC enforces, one entry each (0.6).

A rule is a refusal of a program that could have been carried out but
would give a wrong model or a wrong number, or harm the database. An
error is a program that cannot be carried out as written (bad syntax, a
name that does not exist); errors are not listed here.

Every refusal by a rule carries its ID (BasicError.rule, the "rule" key
of an error in Session.run and olcabasic_run), and the trace records it.
HELP RULES and the README's table are made from this list.

Fields:
  id          used in refusals, traces and the paper
  category    "refuses before writing", "checks a result" or
              "protects the database"
  rule        what it holds, in a sentence
  source      "Below280 convention", "openLCA requirement" or "standard"
  reference   a clause or section, only once checked against the
              standard's text; empty until then
  where       the code that enforces it
  messages    fragments of the NOTEs and warnings the rule writes in
              normal output (not refusals), so they can be found
  relaxable   whether an experiment build may log the rule instead of
              enforcing it; the released olcaBASIC enforces every rule
  in_v1       what MCP 1.16.0's code did in the same situation, which
              is what a relaxed rule does instead
"""

import textwrap
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

REFUSES = "refuses before writing"
CHECKS = "checks a result"
PROTECTS = "protects the database"

BELOW280 = "Below280 convention"
OPENLCA = "openLCA requirement"
STANDARD = "standard"
PROGRAMME = "standard"          # an EPD programme's rules (IES GPI)


@dataclass(frozen=True)
class Rule:
    id: str
    category: str
    rule: str
    source: str
    where: str
    in_v1: str
    relaxable: bool
    reference: str = ""
    messages: Tuple[str, ...] = field(default_factory=tuple)
    group: str = ""


RULES: List[Rule] = [
    # ── bridges and ownership ─────────────────────────────────
    Rule("BR-01", REFUSES,
         "A background process is never an input of the user's process "
         "directly (USE PROCESS, PROVIDER, ADD INPUT, UPDATE ... PROVIDER, "
         "LINK, or in an EPD module): it goes through a bridge. Processes "
         "in any 00: folder are the user's and link directly.",
         BELOW280, "interpreter._require_bridged; workflows/epd (MODULE)",
         "any provider_id was accepted, background included", True,
         group="Bridges"),
    Rule("BR-02", REFUSES,
         "USE FLOW of a flow that only background processes make, which "
         "product system linking would connect straight into the user's "
         "process.",
         BELOW280, "interpreter._refuse_background_only_flow",
         "a flow with no provider was linked by openLCA when the system "
         "was built", True, group="Bridges"),
    Rule("BR-03", CHECKS,
         "A product system is not calculated if a process of the user's "
         "takes an input straight from a background process (read from "
         "the database, however the system was built).",
         BELOW280, "enforce_model._require_fresh",
         "no check", True, group="Bridges"),
    Rule("BR-04", REFUSES,
         "A bridge's unit is one its provider's flow can be measured in, "
         "and a bridge that converts says how much of the provider it "
         "takes (1 kg is not 1 m3).",
         OPENLCA, "engine/build.create_bridge, add_second_provider",
         "one unit of the provider was taken per unit of the bridge, "
         "whatever the units", True, group="Bridges"),
    Rule("BR-05", REFUSES,
         "A new bridge does not join another bridge of the same name with "
         "a different provider, flow or unit.",
         BELOW280, "engine/build.create_bridge; interpreter._bridge_must_match",
         "create_bridge returned the existing bridge", True,
         group="Bridges"),
    Rule("BR-06", REFUSES,
         "A bridge passes on a positive amount of its provider (a waste "
         "bridge says OUTPUT, not a negative INPUT).",
         BELOW280, "interpreter._bridge_conversion",
         "a bridge always took 1.0 of the provider: no way to give "
         "another amount", False, group="Bridges"),

    # ── names ─────────────────────────────────────────────────
    Rule("NM-01", REFUSES,
         "A process name that several processes share is told apart "
         "(LOCATION, or the PROVIDER's UUID).",
         BELOW280, "enforce._ambiguous_process",
         "the first exact match was taken", True, group="Names"),
    Rule("NM-02", REFUSES,
         "A flow name that several flows share is told apart (FOLDER, "
         "IN).",
         BELOW280, "enforce._ambiguous_flow",
         "the first exact match was taken", True, group="Names"),
    Rule("NM-03", REFUSES,
         "An impact method is named in full.",
         BELOW280, "enforce._method",
         "an exact name, or a part of a name matching one method only; "
         "otherwise not found", True, group="Names"),

    # ── changed blocks ────────────────────────────────────────
    Rule("CB-01", REFUSES,
         "A MAKE PROCESS block that differs from the process already "
         "there is neither ignored nor applied quietly: with nobody to "
         "ask, the program pauses.",
         BELOW280, "interpreter._block_differs_error; interp_exists",
         "create_process returned the existing process unchanged", True,
         group="Changed blocks"),
    Rule("CB-02", REFUSES,
         "The same for MAKE BRIDGE (a bridge that now names another "
         "provider), MAKE SYSTEM and MAKE FLOW.",
         BELOW280, "interpreter._bridge_must_match; interp_exists",
         "the existing one was returned", True, group="Changed blocks"),

    # ── out-of-date systems and validation ────────────────────
    Rule("ST-01", CHECKS,
         "A product system with a process changed since it was built "
         "(edited, linked, moved, parameterised) is not calculated until "
         "it is built again; this holds after RESET and in a new "
         "session.",
         BELOW280, "enforce_model._require_fresh, _mark_stale",
         "no check", True,
         messages=("is now out of date",),
         group="Out-of-date systems"),
    Rule("ST-02", CHECKS,
         "A result calculated before its model changed is closed, so no "
         "number from the old model is read.",
         BELOW280, "interp_results._system_changed",
         "results stayed open until disposed", True,
         messages=("it was calculated before",),
         group="Out-of-date systems"),
    Rule("VA-01", CHECKS,
         "A product system that failed VALIDATE is not calculated (also "
         "after RESET or in a new session).",
         BELOW280, "enforce._require_valid",
         "no check", True, group="Validation"),
    Rule("VA-02", CHECKS,
         "A product system not checked in the session is validated "
         "before its first calculation, and when MAKE SYSTEM builds it "
         "again after a change; it is refused if it fails.",
         BELOW280, "enforce._require_validated; "
         "interpreter._validate_rebuilt",
         "no automatic check", True,
         messages=("had not been checked in this session",
                   "was built again after a change, so VALIDATE ran"),
         group="Validation"),

    # ── flows, factors and calculations ───────────────────────
    Rule("FL-01", REFUSES,
         "An OUTPUT naming a flow that does not exist does not create "
         "one: only OUTPUT MAKE FLOW does.",
         BELOW280, "interpreter._exec_process",
         "exchanges needed a flow_id; a flow was made only by "
         "create_flow", False, group="Flows and calculations"),
    Rule("FA-01", CHECKS,
         "A new elementary flow that the method has no factor for is not "
         "calculated silently: it is named, and accepted with CALCULATE "
         "... IGNORE FACTORS \"flow\".",
         BELOW280, "enforce_model._accept_no_factors, _require_factors",
         "no check", True,
         messages=("no characterisation factor in",),
         group="Flows and calculations"),
    Rule("AL-01", CHECKS,
         "Allocation is not calculated when the processes have no "
         "factors for it.",
         BELOW280, "enforce_model._require_allocation_factors",
         "no check", True, group="Flows and calculations"),
    Rule("UN-01", CHECKS,
         "Monte Carlo is refused when nothing in the system's own "
         "processes is uncertain.",
         BELOW280, "interpreter._exec_montecarlo; engine/calculate",
         "it ran, and warned that the statistics were not meaningful",
         True, group="Flows and calculations"),
    Rule("DF-01", REFUSES,
         "SENSITIVITY says how far to vary (BY): no silent percentage.",
         BELOW280, "parser (SENSITIVITY)",
         "variation_pct defaulted to 20%", True,
         group="Flows and calculations"),
    Rule("DF-02", REFUSES,
         "MAKE FLOW needs the database family (ecoinvent or FLCAC) to be "
         "known, for the names of its flow properties.",
         OPENLCA, "enforce._require_family",
         "the family was detected or set; no default", False,
         group="Flows and calculations"),
    Rule("PS-01", REFUSES,
         "A parameter calculated from a formula is not set in a "
         "scenario.",
         OPENLCA, "engine/analysis; interpreter._check_overridable",
         "refused as well", False, group="Flows and calculations"),
    Rule("QR-01", REFUSES,
         "A process's reference amount is above zero.",
         OPENLCA, "engine/build.create_process",
         "a negative amount was refused; zero was allowed", False,
         group="Flows and calculations"),
    Rule("SY-01", REFUSES,
         "A product system's target amount is above zero.",
         OPENLCA, "engine/build.create_product_system",
         "refused as well", False, group="Flows and calculations"),
    Rule("PJ-01", REFUSES,
         "A project variant's amount is above zero.",
         OPENLCA, "engine/entities (projects)",
         "no project tools", False, group="Flows and calculations"),

    # ── formulas ──────────────────────────────────────────────
    Rule("FM-01", REFUSES,
         "A comparison goes only in the condition of IF(...): anywhere "
         "else openLCA would work it out differently.",
         OPENLCA, "interpreter._expr_to_formula",
         "formulas were passed to openLCA as text, unchecked", True,
         group="Formulas"),
    Rule("FM-02", REFUSES,
         "The condition of IF( is a comparison, not a number.",
         OPENLCA, "interpreter._expr_to_formula",
         "formulas were passed to openLCA as text, unchecked", True,
         group="Formulas"),
    Rule("FM-03", REFUSES,
         "Text, RESULT(...) and functions that are not openLCA's do not "
         "go into a formula.",
         OPENLCA, "interpreter._expr_to_formula; _exec_let",
         "nothing openLCA could be given", False, group="Formulas"),

    # ── protects the database ─────────────────────────────────
    Rule("DB-01", PROTECTS,
         "Nothing is built in a background folder.",
         BELOW280, "interpreter._refuse_background_folder",
         "no check", False, group="The database"),
    Rule("DB-02", PROTECTS,
         "Background data is not edited, linked into, renamed, moved or "
         "deleted, and a background folder is not deleted. Two "
         "exceptions change no result: EDIT FLOW can add a flow property "
         "(a unit conversion) to a background flow, and PARAMETERISE, "
         "with CONFIRM (PE-01), can turn a background process's amounts "
         "into parameters to be varied.",
         BELOW280, "interpreter._refuse_background_entity (EDIT, LINK, "
         "MOVE, DELETE); interp_entities; DELETE FOLDER",
         "no check", False, group="The database"),
    Rule("DB-03", PROTECTS,
         "Nothing still in use is deleted: a process in a product system, "
         "a flow in a process or an impact category, anything used from "
         "outside a folder being cleared.",
         BELOW280, "interpreter._exec_delete, _clear_folder; "
         "engine/entities.delete_any; engine/build.delete_entity",
         "refused for a flow still used; no check for processes", False,
         group="The database"),
    Rule("DB-04", PROTECTS,
         "If the check of where something is used cannot finish, nothing "
         "is deleted.",
         BELOW280, "interpreter._exec_delete; engine/build.delete_entity",
         "refused, for flows", False, group="The database"),

    # ── needs a person ────────────────────────────────────────
    Rule("PE-01", REFUSES,
         "PARAMETERISE (amounts of a process rewritten as parameters) "
         "needs CONFIRM, and with ALL a person's yes at the terminal.",
         BELOW280, "interpreter._confirm_parameterise_all",
         "no such tool", False, group="Needs a person"),
    Rule("PE-02", REFUSES,
         "Changing an impact method olcaBASIC did not make needs a "
         "person's yes.",
         BELOW280, "interp_entities._confirm_foreign",
         "no such tool", False, group="Needs a person"),
    Rule("PE-03", REFUSES,
         "SHUTDOWN SERVER needs a person's yes.",
         BELOW280, "interp_entities (SHUTDOWN SERVER)",
         "no such tool", False, group="Needs a person"),

    # ── EPDs (EN 15804+A2 and the International EPD System) ───
    Rule("EPD-01", REFUSES, "An EPD declares A1, A2 and A3.",
         STANDARD, "workflows/epd (MODULES)", "no EPD workflow", False,
         group="EPDs"),
    Rule("EPD-02", REFUSES,
         "C1 to C4 and D are declared together, or not at all.",
         STANDARD, "workflows/epd (MODULES)", "no EPD workflow", False,
         group="EPDs"),
    Rule("EPD-03", REFUSES,
         "C1 to C4 and D are declared unless the product meets the "
         "exemption, which needs all three of its statements and no "
         "C or D module.",
         STANDARD, "workflows/epd (EXEMPT C AND D)", "no EPD workflow",
         False, group="EPDs"),
    Rule("EPD-04", REFUSES,
         "A product containing biogenic carbon does not take the C and D "
         "exemption.",
         STANDARD, "workflows/epd (EXEMPT C AND D)", "no EPD workflow",
         False, group="EPDs"),
    Rule("EPD-05", REFUSES,
         "An exempt EPD declares A1 to A3, with A4 and A5 as options, "
         "and a declared unit; the EPD type decides between declared and "
         "functional unit.",
         STANDARD, "workflows/epd (MODULES, UNIT)", "no EPD workflow",
         False, group="EPDs"),
    Rule("EPD-06", REFUSES,
         "BIOGENIC CARBON YES gives the biogenic carbon content, above "
         "zero; carbon carried out by co-products leaves from A1 to A3.",
         STANDARD, "workflows/epd (BIOGENIC)", "no EPD workflow", False,
         group="EPDs"),
    Rule("EPD-07", REFUSES,
         "The impact method has the EPD's indicator set.",
         STANDARD, "workflows/epd (METHOD)", "no EPD workflow", False,
         group="EPDs"),
    Rule("EPD-08", REFUSES,
         "A module does not use another module's process (its impacts "
         "would be counted twice).",
         BELOW280, "workflows/epd (MODULE)", "no EPD workflow", False,
         group="EPDs"),
    Rule("EPD-09", REFUSES,
         "NET FLOW goes in module D only; under a programme, module D "
         "states its net flow.",
         STANDARD, "workflows/epd (MODULE D)", "no EPD workflow", False,
         group="EPDs"),
    Rule("EPD-10", CHECKS,
         "EPD CALCULATE needs EPD CHECK to have passed for the model as "
         "it is.",
         BELOW280, "workflows/epd (EPD CALCULATE)", "no EPD workflow",
         False, group="EPDs"),
    Rule("EPD-11", REFUSES,
         "Under a programme, the cut-offs declared for a module stay "
         "within the programme's limit.",
         PROGRAMME, "workflows/epd (CUTOFF)", "no EPD workflow", False,
         group="EPDs"),
    Rule("EPD-12", REFUSES,
         "Under a programme, every process and bridge has a DATA line "
         "(where its data comes from).",
         PROGRAMME, "workflows/epd (DATA)", "no EPD workflow", False,
         group="EPDs"),
    Rule("EPD-13", REFUSES,
         "Under a programme, an electricity bridge says how the "
         "electricity is modelled, and the country it is used in.",
         PROGRAMME, "workflows/epd; interpreter (ELECTRICITY bridges)",
         "no EPD workflow", False, group="EPDs"),
    Rule("EPD-14", REFUSES,
         "Under a programme, consumption-mix electricity is not used in "
         "the manufacturing module A3.",
         PROGRAMME, "workflows/epd (MODULE A3)", "no EPD workflow", False,
         group="EPDs"),
    Rule("EPD-15", REFUSES,
         "Under a programme, EPD CHECK is not skipped.",
         PROGRAMME, "workflows/epd (EPD CHECK SKIP)", "no EPD workflow",
         False, group="EPDs"),
    Rule("EPD-16", CHECKS,
         "Under a programme, proxy data stays within the programme's "
         "share of any impact indicator, and the data quality checks "
         "pass.",
         PROGRAMME, "workflows/epd_toolkit (EPD DATA QUALITY)",
         "no EPD workflow", False, group="EPDs"),
    Rule("EPD-17", REFUSES,
         "Under a programme, a process under the manufacturer's direct "
         "control takes primary data.",
         PROGRAMME, "workflows/epd (MAKE PROCESS in a MODULE; EPD CHECK)",
         "no EPD workflow", False, group="EPDs"),
    Rule("EPD-18", CHECKS,
         "With biogenic carbon, the model's biogenic carbon balances: the "
         "uptake in A1 to A3 matches the carbon declared in the product "
         "and packaging, A to C add up to zero, and D is zero.",
         STANDARD, "workflows/epd_toolkit (EPD CALCULATE)",
         "no EPD workflow", False, group="EPDs"),
    Rule("EPD-19", REFUSES,
         "Under a programme, EPD DOCUMENT is refused while anything the "
         "programme requires in the document is missing or wrong.",
         PROGRAMME, "workflows/epd_document (EPD DOCUMENT)",
         "no EPD workflow", False, group="EPDs"),
]

BY_ID: Dict[str, Rule] = {r.id: r for r in RULES}


def rule(rule_id: str) -> Rule:
    return BY_ID[rule_id]


def groups() -> List[Tuple[str, List[Rule]]]:
    out: Dict[str, List[Rule]] = {}
    for r in RULES:
        out.setdefault(r.group, []).append(r)
    return list(out.items())


def help_text(rule_id: str = "") -> str:
    """HELP RULES, or HELP RULE "ID"."""
    if rule_id:
        r = BY_ID.get(rule_id.upper())
        if r is None:
            raise KeyError(rule_id)
        lines = textwrap.wrap(f"{r.id}  {r.rule}", 76,
                              initial_indent="  ",
                              subsequent_indent="  " + " " * (len(r.id) + 2))
        lines += [f"    {r.category}; {r.source}"
                 + (f", {r.reference}" if r.reference else ""),
                 f"    enforced in {r.where}"]
        return "\n".join(lines)
    lines = ["  olcaBASIC's rules. A refusal by one of them names it, for "
             "example (rule BR-01).", "  HELP RULE \"BR-01\" shows one.", ""]
    for name, rules in groups():
        lines.append(f"  {name}")
        for r in rules:
            lines.extend(textwrap.wrap(r.rule, 76,
                                       initial_indent=f"    {r.id:<7} ",
                                       subsequent_indent=" " * 12))
        lines.append("")
    return "\n".join(lines).rstrip()


def markdown_table() -> str:
    """The README's table."""
    out = ["| ID | Category | Rule | Source |", "|---|---|---|---|"]
    for r in RULES:
        src = r.source + (f", {r.reference}" if r.reference else "")
        out.append(f"| {r.id} | {r.category} | {r.rule} | {src} |")
    return "\n".join(out)
