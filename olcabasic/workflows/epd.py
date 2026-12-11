"""
The EPD workflow: EN 15804+A2 as commands.

    EPD "name" ... END EPD        the definition, checked as it is read
    MODULE A1 ... TOTAL ... END MODULE
    EPD SYSTEMS                   one product system per module
    EPD CHECK                     validate, and list what is missing
    EPD CALCULATE                 every module with the EPD method
    EPD DATA QUALITY              the programme's data quality arithmetic
    EPD REPORT "file.csv"         indicator by module, with the header

The rules of the standard are enforced here. The rules a programme
operator adds are in a profile (workflows/programmes), chosen with
PROGRAMME in the EPD block.

Clause numbers are given so each rule can be looked up. None of the
text of EN 15804, of a programme's instructions or of a PCR is
reproduced in this file: they are copyright.

Where the data sits in openLCA
------------------------------
What a DATA, CONTROL or ELECTRICITY line declares is stored on the
process as tags of the form "epd:key=value" (epd:data=PRIMARY,
epd:year=2025, epd:electricity=RESIDUAL and so on). olca_schema's
process documentation has no field for a data category or a source
type, so tags are the one place that holds all of it and can be read
back. The reference year also goes into the documentation's own
"valid from" and "valid until" dates, which is the field openLCA has
for it. openLCA separates tags with commas, so a comma inside a value
is stored as a semicolon.
"""

import csv
import datetime
import re
import olca_schema as o
from typing import Dict, List, Optional, Tuple

from ..errors import BasicError
from . import en15804, programmes
from .epd_document import DocumentMixin
from .epd_toolkit import EpdToolkitMixin

MODULE_ORDER = ["A1", "A2", "A3", "A4", "A5",
                "B1", "B2", "B3", "B4", "B5", "B6", "B7",
                "C1", "C2", "C3", "C4", "D"]
PRODUCT_STAGE = ("A1", "A2", "A3")
END_OF_LIFE = ("C1", "C2", "C3", "C4")
C_AND_D = END_OF_LIFE + ("D",)
OPTIONS = ("A4", "A5")
USE_STAGE = ("B1", "B2", "B3", "B4", "B5", "B6", "B7")

# The EN 15804+A2 method in openLCA's LCIA packs, and its size.
EPD_METHOD = "EN15804+A2 (EF 3.1)"
EXPECTED_CATEGORIES = 38
# The method of that family with the shorter indicator list.
SHORT_METHOD = "Environment | EN15804+A2 (EF v3.1)"

CLAUSE_MODULES = "EN 15804+A2, clause 5.2"

TAG_PREFIX = "epd"
BRIDGES_FOLDER = "bridges"
# Global parameter that switches bridges to their location-based provider
LOCATION_SWITCH = "epd_location_based"
# Modules whose processes are under direct control when no programme
# profile says otherwise
DEFAULT_DIRECT_CONTROL = frozenset({"A3"})

# The five EPD types, named as in EN 15804+A2 clause 5.2 (with a hyphen
# for the module ranges).
TYPE_GATE_CD = "Cradle to gate with modules C1-C4 and module D"
TYPE_OPTIONS_CD = ("Cradle to gate with options, modules C1-C4, and "
                   "module D")
TYPE_GRAVE = "Cradle to grave and module D"
TYPE_GATE = "Cradle to gate"
TYPE_GATE_OPTIONS = "Cradle to gate with options"

CHECK_CAVEAT = (
    "  EPD CHECK looks at structure and declarations only: it does not "
    "show that the amounts or the results are right.")


def _norm(text: str) -> str:
    return re.sub(r"[\s+_-]", "", (text or "").lower())


def _fmt(value: float) -> str:
    if value == 0:
        return "0"
    if abs(value) >= 1e5 or abs(value) < 1e-3:
        return f"{value:.4e}"
    return f"{value:.5g}"


def _pct(value: float) -> str:
    return f"{value:.1f}%"


def tag_value(text) -> str:
    """A value as it is stored in a tag (openLCA splits tags at commas)."""
    return str(text).replace(",", ";").replace("\n", " ").strip()


def provenance_tags(prov: Optional[Dict], eval_str) -> Dict[str, str]:
    """The tags a DATA line becomes."""
    if not prov:
        return {}
    tags = {"data": prov["category"],
            "source": tag_value(eval_str(prov["source"])),
            "provider": tag_value(eval_str(prov["provider"])),
            "year": str(int(prov["year"])),
            "reason": None, "share": None}
    if "reason" in prov:
        tags["reason"] = tag_value(eval_str(prov["reason"]))
    if "share" in prov:
        tags["share"] = f"{prov['share']:g}"
    return tags


def provenance_documentation(prov: Optional[Dict]) -> Optional[Dict]:
    if not prov:
        return None
    year = int(prov["year"])
    return {"valid_from": f"{year}-01-01", "valid_until": f"{year}-12-31"}


# ── the definition ───────────────────────────────────────────

def epd_type(modules: List[str], exempt: bool) -> str:
    """The EPD type that follows from the declared modules."""
    has = set(modules)
    options = any(m in has for m in OPTIONS)
    use = any(m in has for m in USE_STAGE)
    if exempt:
        return TYPE_GATE_OPTIONS if options else TYPE_GATE
    if all(m in has for m in OPTIONS + USE_STAGE):
        return TYPE_GRAVE
    if options or use:
        return TYPE_OPTIONS_CD
    return TYPE_GATE_CD


def check_definition(name: str, f: Dict, lines: Dict, line: int) -> Dict:
    """Check everything about an EPD block that does not need openLCA.

    f holds the fields of the block with their expressions already
    turned into values; lines maps each field to its line. Returns the
    definition as a dictionary, or raises BasicError at the line of
    the field that is wrong."""
    def at(key):
        return lines.get(key, line)

    if not (name or "").strip():
        raise BasicError("The EPD needs a name.", line,
                         hint='For example: EPD "Concrete block"')

    required = (
        ("unit_kind", "DECLARED UNIT", "DECLARED UNIT 1, m3"),
        ("method", "METHOD", f'METHOD "{EPD_METHOD}"'),
        ("folder", "FOLDER", f'FOLDER "00: {name} EPD"'),
        ("modules", "MODULES", "MODULES A1, A2, A3, C1, C2, C3, C4, D"),
        ("biogenic", "BIOGENIC CARBON", "BIOGENIC CARBON NO (or YES)"),
    )
    for key, label, example in required:
        if key not in f:
            raise BasicError(
                f"The EPD block has no {label} line.", line,
                hint=f"Add it before END EPD. For example: {example}")

    # Modules
    modules = [m.upper() for m in f["modules"]]
    for m in modules:
        if m not in MODULE_ORDER:
            raise BasicError(
                f"'{m}' is not a module.", at("modules"),
                hint="Modules are A1 to A5, B1 to B7, C1 to C4 and D.")
    repeated = sorted({m for m in modules if modules.count(m) > 1})
    if repeated:
        raise BasicError(
            f"MODULES names {', '.join(repeated)} more than once.",
            at("modules"), hint="Name each module once.")
    modules = [m for m in MODULE_ORDER if m in modules]
    missing_a = [m for m in PRODUCT_STAGE if m not in modules]
    if missing_a:
        raise BasicError(
            f"MODULES leaves out {', '.join(missing_a)}. Every EPD declares "
            f"A1, A2 and A3 ({CLAUSE_MODULES}).", at("modules"),
            hint="Add them to the MODULES line.", rule="EPD-01")

    exempt = f.get("exempt")
    declared_cd = [m for m in C_AND_D if m in modules]
    if exempt:
        if declared_cd:
            raise BasicError(
                f"EXEMPT C AND D is given, but MODULES declares "
                f"{', '.join(declared_cd)}. The exemption covers C1 to C4 "
                f"and D together ({CLAUSE_MODULES}).", exempt.get("line", line),
                hint="Either take C1 to C4 and D out of MODULES, or remove "
                     "the EXEMPT block and declare all five.", rule="EPD-03")
        wanted = (("integrated", "INTEGRATED"),
                  ("not_identifiable", "NOT IDENTIFIABLE"),
                  ("eol_scenarios", "END OF LIFE SCENARIOS"))
        for key, label in wanted:
            if not str(exempt.get(key, "")).strip():
                raise BasicError(
                    f"EXEMPT C AND D needs {label} \"text\" "
                    f"({CLAUSE_MODULES}).", exempt.get("line", line),
                    hint="The exemption needs all three: INTEGRATED \"why "
                         "the product cannot be separated at end of life\", "
                         "NOT IDENTIFIABLE \"why it is no longer "
                         "identifiable\" and END OF LIFE SCENARIOS \"where "
                         "they can be found\".", rule="EPD-03")
        if f["biogenic"]:
            raise BasicError(
                f"A product that contains biogenic carbon cannot leave out "
                f"C1 to C4 and D ({CLAUSE_MODULES}).", at("biogenic"),
                hint="Remove the EXEMPT block and declare C1, C2, C3, C4 "
                     "and D.", rule="EPD-04")
        used = [m for m in USE_STAGE if m in modules]
        if used:
            raise BasicError(
                f"MODULES declares {', '.join(used)} with EXEMPT C AND D. "
                f"The exempt EPD types cover A1 to A3, with A4 and A5 as "
                f"options ({CLAUSE_MODULES}).", at("modules"),
                hint="Take the B modules out, or remove the EXEMPT block "
                     "and declare C1 to C4 and D.", rule="EPD-05")
    elif len(declared_cd) != len(C_AND_D):
        missing = [m for m in C_AND_D if m not in modules]
        if declared_cd:
            raise BasicError(
                f"MODULES declares {', '.join(declared_cd)} but not "
                f"{', '.join(missing)}. C1 to C4 and D are declared "
                f"together or not at all ({CLAUSE_MODULES}).", at("modules"),
                hint="Add the missing modules to the MODULES line.", rule="EPD-02")
        raise BasicError(
            f"MODULES leaves out C1 to C4 and D. Every EPD declares them "
            f"unless the product meets the exemption ({CLAUSE_MODULES}).",
            at("modules"),
            hint="Add C1, C2, C3, C4, D to the MODULES line. If the "
                 "product meets all the conditions of the exemption, add "
                 "an EXEMPT C AND D block instead (HELP EPD).", rule="EPD-03")

    kind = epd_type(modules, bool(exempt))

    # Declared or functional unit
    if f["unit_kind"] == "FUNCTIONAL" and kind in (TYPE_GATE_CD, TYPE_GATE):
        raise BasicError(
            f"FUNCTIONAL UNIT is not allowed for this EPD type "
            f"({kind.lower()}): it takes a declared unit "
            f"({CLAUSE_MODULES}).", at("unit_kind"),
            hint=f"Write DECLARED UNIT {f.get('unit_amount', 1):g}, "
                 f"{f.get('unit', 'kg')} instead.", rule="EPD-05")
    amount = f.get("unit_amount")
    if not isinstance(amount, (int, float)) or amount <= 0:
        raise BasicError(
            "The amount of the declared unit must be a number above zero.",
            at("unit_kind"), hint="For example: DECLARED UNIT 1, m3")

    # Programme
    profile = None
    programme = str(f.get("programme", "")).strip()
    if programme:
        profile = programmes.get(programme)
        if profile is None:
            raise BasicError(
                f"There is no programme profile called '{programme}'.",
                at("programme"),
                hint="Profiles: " + ", ".join(
                    f'PROGRAMME "{n}"' for n in programmes.names())
                     + ". Leave the line out to apply EN 15804+A2 alone.")
        gpi = str(f.get("gpi", "")).strip()
        if gpi and gpi not in profile.gpi_versions:
            raise BasicError(
                f"The {profile.name} profile holds the rules of GPI "
                f"{', '.join(profile.gpi_versions)}, not {gpi}.",
                at("programme"),
                hint=f'Write PROGRAMME "{profile.name}" GPI '
                     f'"{profile.gpi_versions[-1]}". Rules from another '
                     f'version are not checked.')

    # Method, by name
    method = str(f["method"]).strip()
    if _norm(method).endswith(_norm("EN15804+A2 (EF v3.1)")):
        raise BasicError(
            f"'{method}' is not the EPD method: it holds a shorter list of "
            f"indicators than an EPD reports.", at("method"),
            hint=f'Use METHOD "{EPD_METHOD}".', rule="EPD-07")
    if "en15804" not in _norm(method):
        raise BasicError(
            f"'{method}' is not an EN 15804+A2 method, and an EPD is "
            f"calculated with one.", at("method"),
            hint=f'Use METHOD "{EPD_METHOD}". FIND METHOD "EN15804" lists '
                 f'what the database holds.', rule="EPD-07")
    expected = f.get("expected_categories", EXPECTED_CATEGORIES)
    if not isinstance(expected, int) or expected < 1:
        raise BasicError("CATEGORIES needs a whole number above zero.",
                         at("method"))

    # Cut-offs
    cutoffs = []
    sums: Dict[str, float] = {}
    for c in f.get("cutoffs", []):
        module = c["module"].upper()
        if module not in modules:
            raise BasicError(
                f"CUTOFF names module {module}, which is not in MODULES.",
                c["line"], hint="Cut-offs are declared per declared module.")
        if not 0 <= c["percent"] <= 100:
            raise BasicError("A cut-off is a percentage between 0 and 100.",
                             c["line"])
        sums[module] = sums.get(module, 0.0) + c["percent"]
        cutoffs.append({"module": module, "item": str(c["item"]),
                        "percent": float(c["percent"]), "line": c["line"]})
    if profile is not None:
        for module, total in sums.items():
            if total > profile.cutoff_limit_pct:
                first = next(c for c in cutoffs if c["module"] == module)
                raise BasicError(
                    f"The cut-offs declared for {module} add up to "
                    f"{total:g}%, above the limit of "
                    f"{profile.cutoff_limit_pct:g}% per module "
                    f"({profile.clause('cutoff')}).", first["line"],
                    hint="Model more of what was left out until the "
                         "declared cut-offs are within the limit.", rule="EPD-11")

    biogenic_content, biogenic_exports = _check_biogenic(f, modules, at)

    from ..background import REFUSAL_HINT, is_background_folder
    if is_background_folder(str(f["folder"])):
        raise BasicError(f"The EPD's FOLDER '{f['folder']}' is a background "
                         f"folder.", at("folder"), hint=REFUSAL_HINT, rule="DB-01")

    return {
        "biogenic_content": biogenic_content,
        "biogenic_exports": biogenic_exports,
        "name": name.strip(), "modules": modules, "type": kind,
        "unit_kind": f["unit_kind"], "unit_amount": float(amount),
        "unit": f["unit"], "method": method, "expected_categories": expected,
        "folder": str(f["folder"]).strip("/ "), "biogenic": bool(f["biogenic"]),
        "exempt": ({k: str(v) for k, v in exempt.items() if k != "line"}
                   if exempt else None),
        "programme": profile.name if profile else "",
        "gpi": (str(f.get("gpi", "")).strip()
                or (profile.gpi_versions[-1] if profile else "")),
        "pcr": str(f.get("pcr", "")).strip(),
        "pcr_version": str(f.get("pcr_version", "")).strip(),
        "database": str(f.get("database", "")).strip(),
        "database_version": str(f.get("database_version", "")).strip(),
        "cutoffs": cutoffs,
        "gwp_indicator": str(f.get("gwp_indicator", "")).strip(),
    }


def _check_biogenic(f: Dict, modules: List[str], at):
    """The biogenic carbon content and the co-products that carry
    carbon out of A1 to A3, as declared in the EPD block."""
    content = f.get("biogenic_content")
    exports = f.get("biogenic_exports") or []
    if not f["biogenic"]:
        if content or exports:
            line = content["line"] if content else exports[0]["line"]
            raise BasicError(
                "BIOGENIC CONTENT and BIOGENIC EXPORT belong with BIOGENIC "
                "CARBON YES, and the block says BIOGENIC CARBON NO.", line,
                hint="Say BIOGENIC CARBON YES if the product or its "
                     "packaging contains biogenic carbon; otherwise remove "
                     "the line.")
        return None, []
    if not content:
        raise BasicError(
            f"BIOGENIC CARBON YES needs the biogenic carbon content of "
            f"the product ({en15804.CLAUSE_BIOGENIC_CONTENT}).",
            at("biogenic"),
            hint="Add BIOGENIC CONTENT PRODUCT n kg C [PACKAGING n kg C] "
                 "per declared unit, or BIOGENIC CONTENT PRODUCT FROM MASS "
                 "n kg DRY to work it out from the oven-dry mass of wood.", rule="EPD-06")
    out = {"line": content["line"], "packaging": 0.0}
    for part in ("product", "packaging"):
        given = content.get(part)
        if given is None:
            continue
        if "dry_mass" in given:
            mass = given["dry_mass"]
            if not isinstance(mass, (int, float)) or mass < 0:
                raise BasicError(
                    "The oven-dry mass is a number of kg, zero or more.",
                    content["line"], rule="EPD-06")
            out[part] = float(mass) * en15804.CARBON_FRACTION_OF_DRY_WOOD
            out[part + "_from_mass"] = float(mass)
        else:
            carbon = given["carbon"]
            if not isinstance(carbon, (int, float)) or carbon < 0:
                raise BasicError(
                    "The biogenic carbon content is a number of kg C, zero "
                    "or more.", content["line"], rule="EPD-06")
            out[part] = float(carbon)
    if out["product"] + out["packaging"] <= 0:
        raise BasicError(
            "BIOGENIC CARBON YES, but the declared content is zero.",
            content["line"],
            hint="Give the kg of biogenic carbon in the product (and the "
                 "packaging) per declared unit, or say BIOGENIC CARBON NO.", rule="EPD-06")
    checked = []
    for x in exports:
        if x["module"] not in PRODUCT_STAGE:
            raise BasicError(
                f"BIOGENIC EXPORT names module {x['module']}. It declares "
                f"co-products that leave the product stage, so the module "
                f"is A1, A2 or A3.", x["line"],
                hint="Carbon that leaves at end of life is an emission in "
                     "the C module where it leaves; it needs no line here.", rule="EPD-06")
        if not isinstance(x["carbon"], (int, float)) or x["carbon"] <= 0:
            raise BasicError(
                "The carbon a co-product carries out is a number of kg C "
                "above zero.", x["line"], rule="EPD-06")
        checked.append({"module": x["module"], "item": str(x["item"]),
                        "carbon": float(x["carbon"])})
    return out, checked


def field_values(stmt, eval_str, eval_num) -> Dict:
    """The fields of an EpdStmt with their expressions evaluated."""
    f = dict(stmt.fields)
    out = {}
    for key, value in f.items():
        if key in ("modules", "biogenic", "unit_kind", "unit",
                   "expected_categories"):
            out[key] = value
        elif key == "unit_amount":
            out[key] = eval_num(value)
        elif key == "exempt":
            out[key] = {k: (v if k == "line" else eval_str(v))
                        for k, v in value.items()}
        elif key == "biogenic_content":
            content = {"line": value["line"]}
            for part in ("product", "packaging"):
                if part in value:
                    content[part] = {k: eval_num(v)
                                     for k, v in value[part].items()}
            out[key] = content
        elif key == "biogenic_exports":
            out[key] = [{"module": x["module"], "item": eval_str(x["item"]),
                         "carbon": eval_num(x["carbon"]), "line": x["line"]}
                        for x in value]
        elif key == "cutoffs":
            out[key] = [{"module": c["module"], "item": eval_str(c["item"]),
                         "percent": c["percent"], "line": c["line"]}
                        for c in value]
        else:
            out[key] = eval_str(value)
    return out


# ── the workflow ─────────────────────────────────────────────


_ELECTRICITY_WORDS = __import__("re").compile(
    r"electric|\bpower\b|\bgrid\b|photovolta|\bpv\b|wind ?power|"
    r"wind turbine|hydro ?power|hydroelectric", __import__("re").IGNORECASE)

class EpdWorkflow(EpdToolkitMixin, DocumentMixin):
    """The active EPD of a session: its definition and how far the
    work has got. Held in runtime.epd."""

    today = staticmethod(datetime.date.today)

    def __init__(self, interp, definition: Dict, categories: List[Dict]):
        self.i = interp
        self.d = definition
        self.profile = (programmes.get(definition["programme"])
                        if definition["programme"] else None)
        self.categories = categories
        self.modules: Dict[str, Dict] = {}
        self.check_state = ""           # "", "passed", "failed", "skipped"
        self.check_reason = ""
        self.check_date = ""
        self.results: Dict[str, Dict[str, float]] = {}
        self.units = {c["name"]: c["unit"] for c in categories}
        self.dq: Optional[Dict] = None
        self.biogenic: Optional[Dict] = None     # the carbon balances
        self.reported = False           # EPD REPORT has passed
        self.current: Optional[Dict] = None      # process being built
        self._notes: List[str] = []
        self.gwp_indicator = self._find_gwp(definition["gwp_indicator"])

    # ── small helpers ────────────────────────────────────────

    @property
    def name(self) -> str:
        return self.d["name"]

    @property
    def folder(self) -> str:
        return self.d["folder"]

    @property
    def bridge(self):
        return self.i.bridge

    @property
    def out(self):
        return self.i.out

    def module_folder(self, code: str) -> str:
        return f"{self.folder}/{code}"

    @property
    def bridges_folder(self) -> str:
        return f"{self.folder}/{BRIDGES_FOLDER}"

    def in_folder(self, category: str) -> bool:
        cat = (category or "").strip("/").lower()
        base = self.folder.lower()
        return cat == base or cat.startswith(base + "/")

    def _find_gwp(self, given: str) -> str:
        names = [c["name"] for c in self.categories]
        if given:
            return given if given in names else ""
        # by the code in brackets at the end of the name, then by name
        code = (self.profile.gwp_ghg_code if self.profile is not None
                else "GWP-GHG")
        by_code = self.category_with_code(code)
        if by_code:
            return by_code
        hits = [n for n in names if "gwp-ghg" in n.lower()
                or re.search(r"\bghg\b", n.lower())]
        return hits[0] if len(hits) == 1 else ""

    def _tags(self, process_id: str) -> Dict[str, str]:
        got = self.bridge.get_process_tags(process_id, TAG_PREFIX)
        return got.get("tags", {}) if "error" not in got else {}

    def _control_of(self, module: str, control: str) -> bool:
        if self.profile is not None:
            return self.profile.is_direct_control(module, control)
        control = (control or "").upper()
        if control in ("DIRECT", "NONE"):
            return control == "DIRECT"
        return module in DEFAULT_DIRECT_CONTROL

    def _reset_progress(self):
        """Anything built or changed makes earlier checks and results
        out of date."""
        self.check_state = ""
        self.check_reason = ""
        self.results = {}
        self.dq = None
        self.reported = False

    # ── EPD ... END EPD ──────────────────────────────────────

    @classmethod
    def define(cls, interp, stmt):
        interp._require_bridge(stmt.line)
        name = interp._eval_str(stmt.name)
        fields = field_values(stmt, interp._eval_str,
                              lambda e: interp._eval(e))
        d = check_definition(name, fields, stmt.lines, stmt.line)
        at = lambda key: stmt.lines.get(key, stmt.line)   # noqa: E731

        # The method must exist under exactly that name and be the
        # size an EN 15804+A2 indicator set is.
        interp._at(at("method"))
        d["method"] = interp._method(d["method"], at("method"))
        cats = interp.bridge.get_method_categories(d["method"])
        if "error" in cats:
            raise BasicError(cats["error"], at("method"), rule=cats.get("rule", ""))
        if cats["count"] != d["expected_categories"]:
            raise BasicError(
                f"'{d['method']}' has {cats['count']} impact categories; "
                f"the EPD indicator set has {d['expected_categories']}.",
                at("method"),
                hint=f'Use METHOD "{EPD_METHOD}". If this method is the '
                     f'full indicator set under another name, say how many '
                     f'categories to expect: METHOD "{d["method"]}" '
                     f'CATEGORIES {cats["count"]}.', rule="EPD-07")
        if d["gwp_indicator"] and d["gwp_indicator"] not in [
                c["name"] for c in cats["categories"]]:
            raise BasicError(
                f"GWP INDICATOR '{d['gwp_indicator']}' is not a category of "
                f"'{d['method']}'.", at("gwp_indicator"),
                hint="Give the category's full name. SHOW METHOD "
                     f"\"{d['method']}\" lists them.")

        # the declared unit has to be a unit openLCA knows, or the first
        # module would fail on it long after the EPD block
        try:
            known = interp.bridge.knows_unit(d["unit"])
        except Exception:
            known = True        # cannot tell: leave it to the build
        if not known:
            raise BasicError(
                f"'{d['unit']}' is not a unit openLCA knows, so it cannot "
                f"be the {d['unit_kind']} unit.", at("unit"),
                hint="FIND UNIT \"name\" searches the units, for example "
                     "kg, m2, m3, piece.")

        old = interp.runtime.epd
        epd = cls(interp, d, cats["categories"])
        interp.runtime.epd = epd
        interp.runtime.epd_module = ""
        # The folder tree: one folder per declared module, and bridges.
        pending = interp.runtime.pending_folders
        pending.add(epd.bridges_folder)
        for code in d["modules"]:
            pending.add(epd.module_folder(code))

        out = interp.out
        if old is not None:
            out.write(f"  NOTE: this replaces the EPD '{old.name}' that was "
                      f"active. Its checks and results are set aside.")
        out.write(f"  EPD: {d['name']}")
        out.write(f"  Type: {d['type']}")
        out.write(f"  {d['unit_kind'].capitalize()} unit: "
                  f"{d['unit_amount']:g} {d['unit']}")
        out.write(f"  Method: {d['method']} ({cats['count']} categories)")
        out.write(f"  Modules: {', '.join(d['modules'])}")
        out.write(f"  Folders: {d['folder']}/ "
                  + ", ".join(d["modules"] + [BRIDGES_FOLDER]))
        if epd.profile is not None:
            out.write(f"  Programme: {epd.profile.title} "
                      f"(GPI {d['gpi']}). Its rules are errors, with no "
                      f"override.")
        else:
            out.write("  NOTE: no PROGRAMME line, so only the rules of "
                      "EN 15804+A2 are applied. A programme operator adds "
                      "its own.")
        if d["exempt"]:
            out.write("  C1 to C4 and D are left out under the exemption; "
                      "the justification goes in the report.")
        interp._emit("epd_define", {k: v for k, v in d.items()})
        return epd

    # ── PROCESS inside MODULE ────────────────────────────────

    def begin_process(self, stmt, name: str):
        """Called before a PROCESS inside a MODULE block is built.
        Returns the name and folder it gets."""
        code = self.i.runtime.epd_module
        if stmt.folder is not None:
            raise BasicError(
                f"FOLDER is not used inside MODULE {code}: the EPD puts "
                f"the process in '{self.module_folder(code)}'.", stmt.line,
                hint="Remove the FOLDER line.")
        plain = name.strip()
        m = re.match(r"^([A-D]\d?)\s*([|:])\s*(.+)$", plain)
        if m and m.group(1).upper() in MODULE_ORDER:
            if m.group(1).upper() != code or m.group(2) == ":":
                raise BasicError(
                    f"'{plain}' already carries a module prefix. Inside "
                    f"MODULE {code} the name is given without one.",
                    stmt.line,
                    hint=f"Write MAKE PROCESS \"{m.group(3)}\": it becomes "
                         f"\"{code} | {m.group(3)}\".")
            plain = m.group(3).strip()
        control = stmt.control or ""
        direct = self._control_of(code, control)
        if self.profile is not None:
            if not stmt.provenance:
                raise BasicError(
                    f"The process '{plain}' has no DATA line. Under "
                    f"PROGRAMME \"{self.profile.name}\" every process and "
                    f"bridge declares where its data comes from "
                    f"({self.profile.clause('data_quality')}).", stmt.line,
                    hint='Add a line inside the block, for example: DATA '
                         'PRIMARY SOURCE "Collected" PROVIDER "EPD owner" '
                         'YEAR 2025', rule="EPD-12")
            if direct and stmt.provenance["category"] != "PRIMARY":
                raise BasicError(
                    f"'{plain}' is under the manufacturer's direct control "
                    f"and declares DATA {stmt.provenance['category']}. "
                    f"Processes under direct control take primary data "
                    f"({self.profile.clause('primary_for_own_processes')}).",
                    stmt.provenance.get("line", stmt.line),
                    hint="Declare DATA PRIMARY with the collected data, or "
                         "mark the process CONTROL NONE if the "
                         "manufacturer does not control it.", rule="EPD-17")
        self._notes = []
        self.current = {"module": code, "name": plain, "direct": direct,
                        "control": "DIRECT" if direct else "NONE"}
        return f"{code} | {plain}", self.module_folder(code)

    def check_provider(self, info: Dict, line: int):
        """Called for every provider a PROCESS inside a MODULE names."""
        code = self.i.runtime.epd_module
        bridged = self.i._is_bridge(info["name"], info["category"])
        if not bridged and not self.in_folder(info["category"]):
            raise BasicError(
                f"'{info['name']}' is a background process. Inside MODULE "
                f"{code} an input comes from a bridge, or from a process "
                f"in the EPD folder '{self.folder}'.", line,
                hint=f"Make a bridge to it first: MAKE BRIDGE \"short name\", "
                     f"unit ... PROVIDER \"{info['id']}\" ... END BRIDGE. "
                     f"Then INPUT USE PROCESS \"BRIDGE | short name | "
                     f"unit\".", rule="BR-01")
        if not bridged:
            seg = info["category"].strip("/").split("/")[-1].upper()
            if seg in MODULE_ORDER and seg != code:
                # One module's process inside another module is
                # counted in both, so it is refused (it was a warning).
                raise BasicError(
                    f"MODULE {code} uses '{info['name']}', which belongs "
                    f"to module {seg}. Its impacts would be counted in "
                    f"both modules.", line,
                    hint=f"If {code} needs the same supply, give it its "
                         f"own input: a bridge to the background process, "
                         f"or a process of its own inside MODULE {code}. "
                         f"If the process belongs in {code}, build it "
                         f"there and not in {seg}.", rule="EPD-08")
            return
        tags = self._tags(info["id"])
        current = self.current or {}
        if (self.profile is not None
                and tags.get("electricity") == "CONSUMPTION"
                and current.get("direct")
                and code in self.profile.product_stage):
            raise BasicError(
                f"'{info['name']}' is a consumption-mix electricity bridge, "
                f"and '{current.get('name', 'this process')}' in {code} is "
                f"under the manufacturer's direct control. A consumption "
                f"mix is not allowed there "
                f"({self.profile.clause('electricity_hierarchy')}).", line,
                hint="Use a bridge declared ELECTRICITY CONTRACT (a "
                     "contractual instrument) or ELECTRICITY RESIDUAL (the "
                     "residual mix of the market). If the manufacturer "
                     "does not control this process, mark it CONTROL NONE.", rule="EPD-14")

    def end_process(self, stmt, result: Optional[Dict]):
        """Called after a PROCESS inside a MODULE has been built."""
        current, self.current = self.current, None
        notes, self._notes = self._notes, []
        for text in notes:
            self.out.write(text)
        if not result or not current:
            return
        code = current["module"]
        state = self.modules.setdefault(code, {"subs": []})
        entry = {"id": result["process_id"], "name": result["process_name"]}
        if entry not in state["subs"]:
            state["subs"].append(entry)
        if not result.get("already_existed"):
            tags = {"module": code, "role": "process",
                    "control": current["control"]}
            tags.update(provenance_tags(stmt.provenance, self.i._eval_str))
            tags.update(self.i._rating_tags(stmt.ratings))
            done = self.bridge.set_process_tags(
                result["process_id"], tags, TAG_PREFIX,
                provenance_documentation(stmt.provenance))
            if "error" in done:
                raise BasicError(done["error"], stmt.line, rule=done.get("rule", ""))
        self._reset_progress()

    # ── BRIDGE while an EPD is active ────────────────────────

    def check_bridge(self, stmt, name: str, provider_name: str):
        """Programme rules for a BRIDGE block."""
        if self.profile is None:
            return
        p = self.profile
        if not stmt.provenance:
            raise BasicError(
                f"The bridge '{name}' has no DATA line. Under PROGRAMME "
                f"\"{p.name}\" every process and bridge declares where its "
                f"data comes from ({p.clause('data_quality')}).", stmt.line,
                hint='Add a line inside the block, for example: DATA '
                     'SECONDARY SOURCE "Database" PROVIDER "ecoinvent 3.11" '
                     'YEAR 2024', rule="EPD-12")
        looks = self._looks_like_electricity(f"{name} {provider_name}")
        if looks and not stmt.electricity:
            raise BasicError(
                f"The bridge '{name}' supplies electricity but does not say "
                f"how it is modelled ({p.clause('electricity')}).",
                stmt.line,
                hint='Add ELECTRICITY CONTRACT, ELECTRICITY RESIDUAL or '
                     'ELECTRICITY CONSUMPTION, and COUNTRY "code", inside '
                     'the block.', rule="EPD-13")
        if not stmt.electricity:
            return
        country = self.i._eval_str(stmt.country).strip().upper()
        region = (self.i._eval_str(stmt.region).strip()
                  if stmt.region is not None else "")
        if (stmt.electricity in ("RESIDUAL", "CONSUMPTION")
                and p.needs_subnational_mix(country) and not region):
            raise BasicError(
                f"The bridge '{name}' uses a national electricity mix for "
                f"{country}. For that country the market is a sub-national "
                f"grid ({p.clause('electricity')}).", stmt.line,
                hint='Point the bridge at the mix of the grid region and '
                     'name it: REGION "name of the grid region".', rule="EPD-13")

    # ── MODULE ... END MODULE ────────────────────────────────

    def run_module(self, stmt):
        code = stmt.code.upper()
        if code not in MODULE_ORDER:
            raise BasicError(
                f"'{stmt.code}' is not a module.", stmt.line,
                hint="Modules are A1 to A5, B1 to B7, C1 to C4 and D.")
        if code not in self.d["modules"]:
            raise BasicError(
                f"MODULE {code} is not declared in the EPD "
                f"'{self.name}' (MODULES {', '.join(self.d['modules'])}).",
                stmt.line,
                hint=f"Add {code} to the MODULES line of the EPD block, or "
                     f"remove this MODULE block.")
        if stmt.total is None:
            raise BasicError(
                f"MODULE {code} has no TOTAL line.", stmt.line,
                hint=f'Add TOTAL "name" before END MODULE: it builds the '
                     f'process "{code}: name" that adds the module up.')
        if stmt.net_flows and code != "D":
            raise BasicError(
                f"NET FLOW belongs in MODULE D, not MODULE {code}.",
                stmt.net_flows[0]["line"],
                hint="Net flows are what leaves the product system and is "
                     "credited in module D.", rule="EPD-09")
        net_flows = []
        for net in stmt.net_flows:
            row = {"flow": self.i._eval_str(net["flow"]),
                   "amount": float(self.i._eval(net["amount"])),
                   "unit": net["unit"], "quality": net.get("quality")}
            low, high = (self.profile.quality_factor_range
                         if self.profile else (0.0, 100.0))
            if row["quality"] is not None and not low <= row["quality"] <= high:
                raise BasicError(
                    f"QUALITY {row['quality']:g}% is outside {low:g} to "
                    f"{high:g}%.", net["line"],
                    hint="The quality factor is a percentage.")
            net_flows.append(row)
        if code == "D" and self.profile is not None and not net_flows:
            raise BasicError(
                f"MODULE D declares no NET FLOW. Under PROGRAMME "
                f"\"{self.profile.name}\" module D states the net flow it "
                f"credits ({self.profile.clause('module_d')}).", stmt.line,
                hint='Add a line such as: NET FLOW "Steel scrap", 12, kg '
                     'QUALITY 80%', rule="EPD-09")

        runtime = self.i.runtime
        if runtime.epd_module:
            raise BasicError(
                f"MODULE {code} starts inside MODULE {runtime.epd_module}.",
                stmt.line, hint="Close the first with END MODULE.")
        self.modules[code] = {"subs": [], "net_flows": net_flows}
        runtime.epd_module = code
        self.out.write(f"  Module {code}:")
        try:
            self.i._execute_block(stmt.body)
        finally:
            runtime.epd_module = ""
            self.current = None
        self.i._at(stmt.total["line"])
        self._build_total(code, stmt)
        self._reset_progress()

    def _build_total(self, code: str, stmt):
        total = stmt.total
        line = total["line"]
        plain = self.i._eval_str(total["name"]).strip()
        m = re.match(rf"^{code}\s*:\s*(.+)$", plain, re.IGNORECASE)
        if m:
            plain = m.group(1).strip()
        name = f"{code}: {plain}"
        folder = self.module_folder(code)
        state = self.modules[code]

        if "flow" in total:
            flow_name = self.i._eval_str(total["flow"])
            amount = float(self.i._eval(total["amount"]))
            unit = total["unit"]
        else:
            flow_name, amount, unit = name, self.d["unit_amount"], self.d["unit"]

        # Sub-processes that feed another sub-process of the module are
        # already counted through it.
        structures = []
        for sub in state["subs"]:
            st = self.bridge.process_structure(sub["id"])
            if "error" in st:
                raise BasicError(st["error"], line, rule=st.get("rule", ""))
            structures.append(st)
        ids = {st["id"] for st in structures}
        fed = {link["flow_id"] for st in structures for link in st["links"]
               if link["provider_id"] in ids}
        exchanges = []
        self.i._require_family(line, "TOTAL")
        made = self.bridge.create_flow(flow_name, unit, folder, "product")
        if "error" in made:
            raise BasicError(f"TOTAL flow '{flow_name}': {made['error']}", line)
        exchanges.append({"flow_id": made["flow_id"], "flow_name": flow_name,
                          "unit": unit, "is_input": False, "is_qref": True,
                          "amount": amount})
        used, skipped = [], []
        for st in structures:
            q = st["qref"]
            if q is None:
                raise BasicError(
                    f"'{st['name']}' has no reference product, so TOTAL "
                    f"cannot add it up.", line,
                    hint="Give the process an OUTPUT ... PRODUCT line.")
            if q["flow_id"] in fed:
                skipped.append(st["name"])
                continue
            ex = {"flow_id": q["flow_id"], "flow_name": q["flow"],
                  "unit": q["unit"], "is_input": not q["is_input"],
                  "is_qref": False, "provider_id": st["id"]}
            formula = q["formula"]
            # openLCA's parameter names are the same whatever their
            # case (0.6.4)
            own = {n.lower(): v for n, v in st["parameters"].items()}
            if formula and formula.strip().lower() in own:
                ex["amount"] = float(own[formula.strip().lower()])
            elif formula:
                local = [n for n in st["parameters"]
                         if re.search(rf"\b{re.escape(n)}\b", formula,
                                      re.IGNORECASE)]
                if local:
                    raise BasicError(
                        f"The output of '{st['name']}' is the formula "
                        f"'{formula}', which uses the process's own "
                        f"parameter {local[0]}. TOTAL cannot carry that "
                        f"into the total process.", line,
                        hint="Give the output a plain number, or a "
                             "variable defined outside the PROCESS block.")
                ex["formula"] = formula
            else:
                ex["amount"] = float(q["amount"] or 0.0)
            exchanges.append(ex)
            used.append(st["name"])

        description = (
            f"Total of module {code} of the EPD '{self.name}': adds up the "
            f"processes of the module. Built by olcaBASIC.")
        result = self.bridge.create_process(
            name, folder, exchanges, None, description)
        self.i._emit("create_process", result)
        if "error" in result:
            raise BasicError(result["error"], line, rule=result.get("rule", ""))
        state["total"] = {"id": result["process_id"], "name": name,
                          "amount": amount, "unit": unit}
        if result.get("already_existed"):
            # the total must still add up what the module holds now
            self.i._block_must_match(
                result["process_id"], name, folder, exchanges, None,
                description, None, None, None, None, None,
                what="TOTAL", line=line)
        else:
            tags = {"module": code, "role": "total"}
            for n, net in enumerate(state.get("net_flows", []), 1):
                q = "" if net["quality"] is None else f"{net['quality']:g}"
                tags[f"netflow{n}"] = tag_value(
                    f"{net['flow']}|{net['amount']:g}|{net['unit']}|{q}")
            done = self.bridge.set_process_tags(result["process_id"], tags,
                                                TAG_PREFIX)
            if "error" in done:
                raise BasicError(done["error"], line, rule=done.get("rule", ""))
            self.out.write(
                f"  Total created: {name} ({len(used)} "
                f"process{'es' if len(used) != 1 else ''}, "
                f"{amount:g} {unit})")
        if skipped:
            self.out.write(
                f"  NOTE: not added to the total, because another process "
                f"of {code} already takes their output: "
                + ", ".join(skipped) + ".")
        if not state["subs"]:
            self.out.write(
                f"  NOTE: MODULE {code} has no processes, so its results "
                f"will be zero.")
        listed = {s["name"] for s in state["subs"]} | {name}
        strays = [p["name"] for p in self.bridge.processes_in_folder(
            folder, deep=False) if p["name"] not in listed]
        if strays:
            self.out.write(
                f"  NOTE: '{folder}' also holds "
                + ", ".join(f"'{s}'" for s in strays[:5])
                + (" and more" if len(strays) > 5 else "")
                + ". They are not in this MODULE block, so they are not "
                  "in the total.")

    # ── finding what an earlier run built ────────────────────

    def _total_of(self, code: str) -> Optional[Dict]:
        state = self.modules.setdefault(code, {"subs": []})
        if state.get("total"):
            return state["total"]
        found = [p for p in self.bridge.processes_in_folder(
            self.module_folder(code), deep=False)
            if p["name"].upper().startswith(f"{code}:")]
        if len(found) != 1:
            return None
        st = self.bridge.process_structure(found[0]["id"])
        q = st.get("qref") if "error" not in st else None
        if not q:
            return None
        amount = q["amount"]
        if q["formula"] and q["formula"] in st["parameters"]:
            amount = st["parameters"][q["formula"]]
        state["total"] = {"id": found[0]["id"], "name": found[0]["name"],
                          "amount": float(amount or 0.0), "unit": q["unit"]}
        return state["total"]

    def _system_of(self, code: str) -> Optional[Dict]:
        state = self.modules.setdefault(code, {"subs": []})
        if state.get("system"):
            return state["system"]
        total = self._total_of(code)
        if not total:
            return None
        # by its reference process, not by name: two products of one
        # study have module systems with the same names
        found = self.bridge.system_for_process(total["id"])
        if found is None:
            return None
        state["system"] = {"id": found["id"], "name": found["name"]}
        return state["system"]

    def _require_systems(self, line: int, command: str) -> Dict[str, Dict]:
        systems, missing = {}, []
        for code in self.d["modules"]:
            system = self._system_of(code)
            if system is None:
                missing.append(code)
            else:
                systems[code] = system
        if missing:
            raise BasicError(
                f"{command} needs a product system for every declared "
                f"module; there is none for {', '.join(missing)}.", line,
                hint="Build each module with MODULE ... TOTAL ... END "
                     "MODULE, then run EPD SYSTEMS.")
        return systems

    # ── EPD SYSTEMS ──────────────────────────────────────────

    def systems(self, line: int):
        missing = [c for c in self.d["modules"] if self._total_of(c) is None]
        if missing:
            raise BasicError(
                f"EPD SYSTEMS needs the total process of every declared "
                f"module; there is none for {', '.join(missing)}.", line,
                hint="Each declared module needs a block: MODULE code ... "
                     "TOTAL \"name\" ... END MODULE. A module with nothing "
                     "in it still gets a TOTAL line.")
        self.i._default("LINKING")
        made = []
        # One at a time: openLCA does not take product systems in parallel.
        for code in self.d["modules"]:
            total = self._total_of(code)
            self.out.write(f"  Creating product system for {total['name']}...")
            result = self.bridge.create_system(
                total["id"], "prefer_defaults", total["amount"],
                total["unit"], None, self.folder)
            self.i._emit("create_system", result)
            if "error" in result:
                raise BasicError(
                    f"Module {code}: {result['error']}", line,
                    hint=f"VALIDATE \"{total['name']}\" shows the state of "
                         f"a system that was left behind.")
            name = result.get("system_name", total["name"])
            self.modules[code]["system"] = {"id": result.get("system_id", ""),
                                            "name": name}
            if result.get("already_existed"):
                self.out.write(
                    f"  WARNING: product system '{name}' already exists and "
                    f"was reused as it is. If the module changed, DELETE "
                    f"SYSTEM \"{name}\" first, then EPD SYSTEMS again.")
            else:
                self.i._forget_validation(result.get("system_id", ""))
                self.i._system_rebuilt(result.get("system_id", ""))
            for w in result.get("warnings") or []:
                self.out.write(f"  WARNING: {w}")
            self._group_module(code, line)
            made.append(name)
        self._reset_progress()
        self.out.write(f"  {len(made)} product systems ready. Next: EPD CHECK")

    def _group_module(self, code: str, line: int):
        """One analysis group per module on the module's system, named
        after the module and holding the module's own processes, so
        openLCA shows results by module (and RESULT ... BY GROUP reads
        them). What the module's processes buy in is counted with
        them."""
        system = self.modules[code]["system"]
        own = [p["id"] for p in self.bridge.processes_in_folder(
            self.module_folder(code), deep=True)]
        done = self.bridge.set_analysis_group(system["id"], code, own)
        if "error" in done:
            raise BasicError(
                f"Module {code}: could not set the analysis group on "
                f"'{system['name']}': {done['error']}", line)

    # ── EPD CHECK ────────────────────────────────────────────

    def _foreground(self) -> List[Dict]:
        """Every process in the EPD folder, with its structure and tags."""
        rows = []
        for p in self.bridge.processes_in_folder(self.folder):
            st = self.bridge.process_structure(p["id"])
            if "error" in st:
                continue
            tags = {}
            for tag in st["tags"]:
                if tag.startswith(TAG_PREFIX + ":"):
                    key, sep, value = tag[len(TAG_PREFIX) + 1:].partition("=")
                    if sep:
                        tags[key] = value
            seg = st["category"].strip("/").split("/")[-1]
            st["epd"] = tags
            st["is_bridge"] = self.i._is_bridge(st["name"], st["category"])
            st["module"] = tags.get("module") or (
                seg.upper() if seg.upper() in MODULE_ORDER else "")
            st["is_total"] = (tags.get("role") == "total" or bool(
                st["module"] and st["name"].upper().startswith(
                    st["module"] + ":")))
            rows.append(st)
        return rows

    @staticmethod
    def _looks_like_electricity(text: str) -> bool:
        """A bridge that supplies electricity, by its name or its
        provider's: the word, or power, grid, photovoltaic, PV, wind or
        hydro power (0.6.3: only the word 'electricity' was looked for,
        so 'Power, grid mix' or 'Solar PV, kWh' slipped through)."""
        return bool(_ELECTRICITY_WORDS.search(text or ""))

    def _programme_findings(self, rows: List[Dict]) -> List[Tuple[str, str]]:
        """What the programme profile objects to in the model as built,
        as (rule, text) pairs."""
        p = self.profile
        problems = []
        by_id = {r["id"]: r for r in rows}
        for r in rows:
            tags = r["epd"]
            if r["is_total"]:
                continue
            if not tags.get("data"):
                problems.append(("EPD-12",
                    f"'{r['name']}' has no data declaration "
                    f"({p.clause('data_quality')}). Add one with EDIT "
                    f"PROCESS \"{r['name']}\" ... DATA ... END EDIT."))
            if r["is_bridge"]:
                providers = " ".join(l["provider"] for l in r["links"])
                looks = self._looks_like_electricity(f"{r['name']} {providers}")
                kind = tags.get("electricity")
                if looks and not kind:
                    problems.append(("EPD-13",
                        f"'{r['name']}' supplies electricity but does not "
                        f"say how it is modelled ({p.clause('electricity')})."))
                if kind in ("RESIDUAL", "CONSUMPTION") and \
                        p.needs_subnational_mix(tags.get("country", "")) \
                        and not tags.get("region"):
                    problems.append(("EPD-13",
                        f"'{r['name']}' uses a national electricity mix for "
                        f"{tags.get('country')}, where the market is a "
                        f"sub-national grid ({p.clause('electricity')})."))
                continue
            direct = p.is_direct_control(r["module"], tags.get("control", ""))
            if direct and tags.get("data") and tags["data"] != "PRIMARY":
                problems.append(("EPD-17",
                    f"'{r['name']}' is under direct control but declares "
                    f"{tags['data'].lower()} data "
                    f"({p.clause('primary_for_own_processes')})."))
            if direct and r["module"] in p.product_stage:
                for link in r["links"]:
                    other = by_id.get(link["provider_id"])
                    if other and other["epd"].get("electricity") == "CONSUMPTION":
                        problems.append(("EPD-14",
                            f"'{r['name']}' is under direct control and "
                            f"takes electricity from the consumption-mix "
                            f"bridge '{other['name']}' "
                            f"({p.clause('electricity_hierarchy')})."))
        return problems

    def check(self, line: int, skip: bool = False, reason: str = ""):
        systems = self._require_systems(line, "EPD CHECK")
        today = self.today().strftime("%d/%m/%Y")
        if skip:
            if self.profile is not None:
                raise BasicError(
                    f"EPD CHECK SKIP is not allowed under PROGRAMME "
                    f"\"{self.profile.name}\": an EPD for a programme is "
                    f"checked, with no exceptions.", line,
                    hint="Run EPD CHECK and fix what it finds.", rule="EPD-15")
            if not reason.strip():
                raise BasicError("EPD CHECK SKIP needs a reason.", line)
            self.check_state, self.check_reason = "skipped", reason.strip()
            self.check_date = today
            self.out.write(f"  EPD CHECK skipped: {reason.strip()}")
            self.out.write("  The reason is written into the EPD report.")
            self.i._emit("epd_check", {"state": "skipped", "reason": reason})
            return

        problems, notes = [], []
        for code, system in systems.items():
            result = self.i._validate(system["id"], False, "EPD CHECK")
            if "error" in result:
                raise BasicError(f"Module {code}: {result['error']}", line)
            self.i._record_validation(result)
            # out of date, or background linked with no bridge: as
            # CALCULATE would refuse it (0.6.4)
            stale = self.i.runtime.stale_systems.get(system["id"])
            if stale:
                problems.append(("ST-01",
                    f"{code}: the product system is out of date: "
                    f"'{stale['process']}' changed ({stale['why']}) after "
                    f"it was built."))
            loose = self.bridge.system_unbridged(
                system["id"], self.i._build_folders())
            if "error" in loose:
                raise BasicError(
                    f"Module {code}: whether background processes are "
                    f"linked with no bridge could not be read "
                    f"({loose['error']}).", line, rule="BR-03")
            for u in loose.get("unbridged", [])[:5]:
                problems.append(("BR-03",
                    f"{code}: background process linked with no bridge: "
                    f"{u}"))
            for finding in result.get("findings", []):
                text = f"{code}: {finding['message']}"
                if finding.get("severity") == "error":
                    problems.append(("VA-01", text))
                elif finding.get("severity") == "warning":
                    notes.append(text)

        rows = self._foreground()
        no_pedigree, no_docs = [], []
        for r in rows:
            if r["is_bridge"] and not r["links"]:
                problems.append(("",
                    f"The bridge '{r['name']}' has no provider, so it "
                    f"supplies nothing."))
            if r["is_total"]:
                continue
            if r["exchanges_without_pedigree"]:
                no_pedigree.append(
                    f"{r['name']} ({r['exchanges_without_pedigree']} of "
                    f"{max(r['exchange_count'] - 1, 0)} exchanges)")
            if not r["is_bridge"] and not r["description"].strip():
                no_docs.append(r["name"])
        if self.profile is not None:
            problems.extend(self._programme_findings(rows))

        self.out.write(f"  EPD CHECK: {self.name}")
        self.out.write(f"  Product systems validated: {len(systems)}")
        for rule, text in problems:
            self.out.write(f"  ERROR: {text}"
                           + (f" (rule {rule})" if rule else ""))
        for text in notes:
            self.out.write(f"  WARNING: {text}")
        if no_pedigree:
            self.out.write(f"  Missing pedigree scores ({len(no_pedigree)} "
                           f"processes):")
            for text in no_pedigree:
                self.out.write(f"    {text}")
            self.out.write("  Add them with PEDIGREE on the exchange lines, "
                           "or in openLCA.")
        if no_docs:
            self.out.write(f"  Missing description ({len(no_docs)} "
                           f"processes): " + ", ".join(no_docs))
        self.out.write(CHECK_CAVEAT)
        self.check_date = today
        self.i._emit("epd_check", {
            "state": "failed" if problems else "passed",
            "problems": [t for _, t in problems],
            "rules": [r for r, _ in problems], "warnings": notes,
            "missing_pedigree": no_pedigree, "missing_description": no_docs})
        if problems:
            self.check_state = "failed"
            ruled = [r for r, _ in problems if r]
            raise BasicError(
                f"EPD CHECK found {len(problems)} "
                f"problem{'s' if len(problems) != 1 else ''} (listed above"
                + (f"; rules {', '.join(dict.fromkeys(ruled))}"
                   if len(set(ruled)) > 1 else "") + ").",
                line,
                hint="Fix them, run EPD SYSTEMS again if a process changed, "
                     "then EPD CHECK.", rule=ruled[0] if ruled else "")
        self.check_state, self.check_reason = "passed", ""
        self.out.write("  EPD CHECK passed. Next: EPD CALCULATE")

    # ── EPD CALCULATE ────────────────────────────────────────

    def calculate(self, line: int):
        if self.check_state not in ("passed", "skipped"):
            why = ("failed" if self.check_state == "failed"
                   else "has not been run since the model last changed")
            hint = ("Run EPD CHECK first." if self.profile is not None
                    else "Run EPD CHECK first. To calculate without it, "
                         "say why: EPD CHECK SKIP \"reason\".")
            raise BasicError(
                f"EPD CALCULATE refused: EPD CHECK {why}.", line, hint=hint, rule="EPD-10")
        systems = self._require_systems(line, "EPD CALCULATE")
        self.i._default("ALLOCATE")
        names = [c["name"] for c in self.categories]
        biogenic_category = ""
        if self.d["biogenic"]:
            biogenic_category = self.category_with_code(
                en15804.GWP_BIOGENIC_CODE)
            if not biogenic_category:
                raise BasicError(
                    f"The GWP-biogenic indicator of '{self.d['method']}' "
                    f"could not be picked out: no category name ends with "
                    f"({en15804.GWP_BIOGENIC_CODE}).", line,
                    hint="BIOGENIC CARBON YES checks the carbon balance on "
                         "that indicator. openLCA's EN 15804 method packs "
                         "name it 'Climate change - Biogenic "
                         "(GWP-biogenic)'.", rule="EPD-07")
        results = {}
        bio_split = {}
        for code, system in systems.items():
            self.i._require_valid(system["id"], line, "EPD CALCULATE",
                                  method=self.d["method"])
            self.out.write(f"  Calculating {code}: {system['name']}...")
            if biogenic_category:
                split = self.bridge.flow_split(
                    system["id"], self.d["method"], biogenic_category,
                    en15804.BIOGENIC_CO2_FLOW_NAME)
                if "error" in split:
                    raise BasicError(f"Module {code}: {split['error']}", line)
                bio_split[code] = split
                got = split["impacts"]
            else:
                result = self.bridge.calculate(system["id"],
                                               self.d["method"], "")
                if "error" in result:
                    raise BasicError(f"Module {code}: {result['error']}",
                                     line)
                got = {i["category"]: i["amount"] for i in result["impacts"]}
            lost = [n for n in names if n not in got]
            if lost:
                raise BasicError(
                    f"Module {code}: the calculation returned no value for "
                    f"{len(lost)} of the method's categories (first: "
                    f"'{lost[0]}').", line)
            results[code] = got
        self.dq = None
        self.reported = False
        self.biogenic = None
        self.out.write(self._table_text(results))
        if biogenic_category:
            found = self.biogenic_check(line, bio_split)
            self._biogenic_print(found, biogenic_category)
            if not found["passed"]:
                self.results = {}
                self.i._emit("epd_biogenic", found)
                n = len(found["problems"])
                raise BasicError(
                    f"EPD CALCULATE: the biogenic carbon of the model does "
                    f"not balance ({n} problem{'s' if n != 1 else ''}, "
                    f"listed above). The results are not kept.", line,
                    hint="Correct the model (the uptake in A1 to A3, the "
                         "carbon co-products carry out, the release or "
                         "export at end of life, module D), then run EPD "
                         "SYSTEMS, EPD CHECK and EPD CALCULATE again.", rule="EPD-18")
            self.biogenic = found
        self.results = results
        self.out.write("  Module D is shown on its own: it is never part of "
                       "a total.")
        nxt = ("EPD DATA QUALITY" if self.profile is not None
               else 'EPD REPORT "file.csv"')
        self.out.write(f"  Next: {nxt}")
        self.i._emit("epd_calculate", {
            "epd": self.name, "method": self.d["method"],
            "modules": results, "units": self.units,
            "A1-A3": self._stage_total(results)})

    def _biogenic_print(self, found: Dict, category: str):
        out = self.out
        d = self.d
        co2 = found["biogenic_co2"]
        out.write(f"  Biogenic carbon ('{category}', the CO2 in it):")
        out.write("    " + "  ".join(f"{c} {_fmt(co2[c])}"
                                     for c in d["modules"]))
        out.write(
            f"    Declared content: {found['content_product_kg_c']:g} kg C "
            f"in the product, {found['content_packaging_kg_c']:g} kg C in "
            f"the packaging = {_fmt(found['stored_kg_co2'])} kg CO2. "
            f"A1 to A3: {_fmt(found['uptake_a1_a3'])} (expected "
            f"{_fmt(found['expected_a1_a3'])}). A to C: "
            f"{_fmt(found['sum_a_to_c'])}.")
        for x in found["exports"]:
            out.write(f"    Co-product leaving {x['module']}: {x['item']}, "
                      f"{x['carbon']:g} kg C")
        for text in found["problems"]:
            out.write(f"  ERROR: {text}")
        if found["passed"]:
            out.write("    The balances close.")

    def _stage_total(self, results: Dict) -> Dict[str, float]:
        return {c["name"]: sum(results[m][c["name"]] for m in PRODUCT_STAGE)
                for c in self.categories}

    def _columns(self) -> List[str]:
        cols = []
        for code in self.d["modules"]:
            cols.append(code)
            if code == "A3":
                cols.append("A1-A3")
        return cols

    def _table_rows(self, results: Dict) -> List[List]:
        stage = self._stage_total(results)
        rows = []
        for c in self.categories:
            row = [c["name"], c["unit"]]
            for col in self._columns():
                value = (stage[c["name"]] if col == "A1-A3"
                         else results[col][c["name"]])
                # ten significant figures: enough for any result, and
                # it keeps floating-point noise out of the report
                row.append(float(f"{value:.10g}"))
            rows.append(row)
        return rows

    def _table_text(self, results: Dict) -> str:
        cols = self._columns()
        width = max(len(c["name"]) for c in self.categories) + 2
        lines = ["  " + "Indicator".ljust(width) + "Unit".ljust(18)
                 + "".join(col.rjust(12) for col in cols)]
        for row in self._table_rows(results):
            lines.append("  " + row[0].ljust(width) + (row[1] or "").ljust(18)
                         + "".join(_fmt(v).rjust(12) for v in row[2:]))
        return "\n".join(lines)

    # ── EPD DATA QUALITY ─────────────────────────────────────

    # ── EPD REPORT ───────────────────────────────────────────

    def _electricity_rows(self, line: int) -> List[Dict]:
        """Electricity bridges used by processes under direct control,
        each with its GWP-GHG per kWh (from running the bridge)."""
        rows = self._foreground()
        by_id = {r["id"]: r for r in rows}
        wanted = []
        for r in rows:
            if r["is_bridge"] or r["is_total"]:
                continue
            if not self._control_of(r["module"], r["epd"].get("control", "")):
                continue
            for link in r["links"]:
                other = by_id.get(link["provider_id"])
                if other and other["epd"].get("electricity") \
                        and other not in wanted:
                    wanted.append(other)
        out = []
        for b in wanted:
            tags = b["epd"]
            value = None
            if self.gwp_indicator:
                self.out.write(f"  Running {b['name']} for 1 kWh...")
                value = self._gwp_per_kwh(b, line)
            approach = {"CONTRACT": "Contractual instrument",
                        "RESIDUAL": "Residual mix",
                        "CONSUMPTION": "Consumption mix"}[tags["electricity"]]
            out.append({
                "bridge": b["name"], "approach": approach,
                "energy_source": tags.get("energy_source", ""),
                "country": tags.get("country", ""),
                "region": tags.get("region", ""), "gwp_per_kwh": value})
        return out

    def _gwp_per_kwh(self, b: Dict, line: int):
        """GWP-GHG of 1 kWh from an electricity bridge. A product system
        is made for it and deleted again afterwards (0.6.3: EPD REPORT
        and EPD DOCUMENT left one in the database for each electricity
        bridge). A system of the bridge that was there already is used
        and kept, and its result is divided by its own amount."""
        # no folder: a system put in a folder makes the folder, and the
        # folder would stay when the system is deleted (0.6.4)
        made = self.bridge.create_system(
            b["id"], "prefer_defaults", 1.0, "kWh", None, None)
        if "error" in made:
            raise BasicError(
                f"Electricity bridge '{b['name']}': {made['error']}", line,
                hint="The climate impact per kWh comes from running the "
                     "bridge for 1 kWh, so its unit has to convert to kWh.")
        system_id = made.get("system_id")
        ours = not made.get("already_existed")
        per = 1.0
        try:
            if not ours:
                system = self.bridge.client.get(o.ProductSystem, system_id)
                unit = getattr(getattr(system, "target_unit", None),
                               "name", "") or ""
                amount = getattr(system, "target_amount", None) or 0.0
                if unit.lower() != "kwh" or amount <= 0:
                    raise BasicError(
                        f"Electricity bridge '{b['name']}': its product "
                        f"system '{made.get('system_name')}' is for "
                        f"{amount:g} {unit or '?'}, so the climate impact "
                        f"per kWh can't be read from it.", line,
                        hint="Give that system a target in kWh, or delete "
                             "it: EPD REPORT makes its own and deletes it.")
                per = amount
            result = self.bridge.calculate(
                system_id or made.get("system_name", b["name"]),
                self.d["method"], "")
            if "error" in result:
                raise BasicError(
                    f"Electricity bridge '{b['name']}': {result['error']}",
                    line)
            value = next((i["amount"] for i in result["impacts"]
                          if i["category"] == self.gwp_indicator), None)
            return value / per if value is not None else None
        finally:
            if ours and system_id:
                self.bridge.delete_entity("product_system", system_id)

    def _location_based(self, line: int) -> Dict:
        """The results with every electricity bridge on its
        location-based provider."""
        rows = [r for r in self._foreground()
                if r["is_bridge"] and r["epd"].get("electricity")]
        lacking = [r["name"] for r in rows
                   if r["epd"]["electricity"] != "CONSUMPTION"
                   and r["epd"].get("switch") != LOCATION_SWITCH]
        if lacking:
            raise BasicError(
                "LOCATION BASED needs a consumption-mix provider on every "
                "electricity bridge that is not one already; "
                + ", ".join(f"'{n}'" for n in lacking)
                + (" has" if len(lacking) == 1 else " have") + " none.", line,
                hint='Add LOCATION BASED PROVIDER "process name or uuid" '
                     'to the BRIDGE block, DELETE the bridge and the '
                     'processes built on it, and build them again.')
        systems = self._require_systems(line, "EPD REPORT")
        switched = any(r["epd"].get("switch") == LOCATION_SWITCH for r in rows)
        results = {}
        for code, system in systems.items():
            got = None
            if switched:
                got = self.bridge.process_contributions(
                    system["id"], self.d["method"],
                    parameters={LOCATION_SWITCH: 1.0})
                if "error" in got and "not found in the system" in got["error"]:
                    got = None          # no switched bridge in this module
                elif "error" in got:
                    raise BasicError(f"Module {code}: {got['error']}", line)
            results[code] = got["totals"] if got else self.results[code]
        return results

    def report(self, line: int, filename: str, location_based: bool = False):
        if not self.results:
            raise BasicError(
                "EPD REPORT needs the results.", line,
                hint="Run EPD CALCULATE first.")
        p = self.profile
        if p is not None and not (self.dq and self.dq["passed"]):
            raise BasicError(
                f"EPD REPORT refused: under PROGRAMME \"{p.name}\" the data "
                f"quality rules have to pass first "
                f"({p.clause('data_quality')}).", line,
                hint="Run EPD DATA QUALITY.", rule="EPD-16")
        if not filename.strip():
            raise BasicError("EPD REPORT needs a file name.", line,
                             hint='For example: EPD REPORT "results.csv"')
        d = self.d
        from .. import __version__
        electricity = self._electricity_rows(line)
        second = self._location_based(line) if location_based else None

        rows: List[List] = []
        add = rows.append
        add(["EPD results"])
        add(["Product", d["name"]])
        add(["EPD type", d["type"]])
        add([f"{d['unit_kind'].capitalize()} unit",
             f"{d['unit_amount']:g} {d['unit']}"])
        add(["Method", d["method"]])
        add(["Impact categories", len(self.categories)])
        add(["Database family", self.bridge.database_family])
        add(["olcaBASIC version", __version__])
        add(["Date", self.today().strftime("%d/%m/%Y")])
        if p is not None:
            add(["Programme", f"{p.title} (GPI {d['gpi']})"])
        else:
            add(["Programme", "None named: EN 15804+A2 rules only"])
        add(["PCR", " ".join(x for x in (d["pcr"], d["pcr_version"]) if x)
             or "Not stated"])
        add(["Database", " ".join(x for x in (d["database"],
                                             d["database_version"]) if x)
             or "Not stated"])
        add(["Biogenic carbon in the product", "Yes" if d["biogenic"] else "No"])
        if d["biogenic"]:
            content = d["biogenic_content"]
            add(["Biogenic carbon content in product (kg C)",
                 f"{content['product']:g}"])
            add(["Biogenic carbon content in packaging (kg C)",
                 f"{content['packaging']:g}"])
            if "product_from_mass" in content:
                add(["Biogenic carbon content worked out from",
                     f"{content['product_from_mass']:g} kg oven-dry mass at "
                     f"{en15804.CARBON_FRACTION_OF_DRY_WOOD:g} kg C per kg "
                     f"({en15804.CLAUSE_BIOGENIC_UPTAKE})"])
            for x in d["biogenic_exports"]:
                add([f"Biogenic carbon leaving {x['module']} in co-products "
                     f"(kg C)", f"{x['carbon']:g}", x["item"]])
            add(["Biogenic carbon balance",
                 "Checked: the biogenic CO2 of GWP-biogenic is the declared "
                 "content in A1 to A3, sums to zero over A to C and is zero "
                 f"in D ({self._biogenic_clause(en15804.CLAUSE_BIOGENIC_FACTORS)})"])
        add(["Modules declared", ", ".join(d["modules"])])
        if d["exempt"]:
            add(["Modules C1 to C4 and D",
                 f"Not declared, under the exemption of {CLAUSE_MODULES}"])
            add(["Integrated with other products", d["exempt"]["integrated"]])
            add(["Not identifiable at end of life",
                 d["exempt"]["not_identifiable"]])
            add(["End of life scenarios", d["exempt"]["eol_scenarios"]])
        if self.check_state == "skipped":
            add(["Model check", f"Skipped on {self.check_date}: "
                                f"{self.check_reason}"])
        else:
            add(["Model check", f"Passed on {self.check_date} (structure "
                                f"and declarations only)"])
        add(["Totals", "A1-A3 is the only total. Module D is reported on "
                       "its own and is not part of any total."])
        if self.dq:
            add([f"Share of primary data ({self.dq['indicator']}, A1-A3)",
                 self.dq["primary_share_text"]])
            add(["Programme statement",
                 f"The EPD has to carry the programme's statement on how "
                 f"the share of primary data is calculated "
                 f"({p.clause('primary_share_statement')})."])

        add([])
        add(["Cut-offs declared"])
        if d["cutoffs"]:
            add(["Module", "Item", "Share (%)"])
            for c in d["cutoffs"]:
                add([c["module"], c["item"], c["percent"]])
        else:
            add(["None declared"])

        add([])
        add(["Electricity in processes under direct control"])
        if electricity:
            unit = self.units.get(self.gwp_indicator, "") or "kg CO2 eq."
            add(["Bridge", "Modelling approach", "Energy source", "Country",
                 "Region", f"{self.gwp_indicator or 'GWP-GHG'} "
                           f"({unit} per kWh)"])
            for e in electricity:
                add([e["bridge"], e["approach"], e["energy_source"],
                     e["country"], e["region"],
                     "" if e["gwp_per_kwh"] is None else e["gwp_per_kwh"]])
        else:
            add(["No electricity bridge is used by a process under direct "
                 "control"])

        if "D" in d["modules"]:
            add([])
            add(["Module D: net flows"])
            nets = self._net_flows()
            if nets:
                add(["Flow", "Net amount", "Unit", "Quality factor (%)"])
                for n in nets:
                    add([n["flow"], n["amount"], n["unit"],
                         "Not stated" if n["quality"] is None else n["quality"]])
            else:
                add(["None declared"])

        if self.dq:
            add([])
            add([f"Data sources: processes above "
                 f"{p.gwp_row_threshold_pct:g}% of {self.dq['indicator']} "
                 f"in A1-A3"])
            add(["Process", "Modules", "Source type", "Source",
                 "Reference year", "Data category",
                 "Share of result (%)", "Share from primary data (%)"])
            for r in self.dq["rows"]:
                add([r["process"], " ".join(r["modules"]), r["source_type"],
                     r["source"], r["year"] or "", r["category"].lower(),
                     round(r["share_of_gwp"], 2), round(r["primary_share"], 2)])
            o = self.dq["others"]
            if o["count"]:
                add([f"Other processes ({o['count']})", "", "", "", "", "",
                     round(o["share"], 2), round(o["primary"], 2)])
            add(["Total share of primary data", "", "", "", "", "", "",
                 self.dq["primary_share_text"]])
            if self.dq.get("a3_years"):
                add([])
                add(["Reference years of the other A3 (core) processes"])
                add(["Process", "Reference year"])
                for r in self.dq["a3_years"]:
                    add([r["process"], r["year"] or ""])
            if self.dq.get("downstream"):
                add([])
                add([f"Processes after A3 above "
                     f"{p.gwp_row_threshold_pct:g}% of "
                     f"{self.dq['indicator']} over all declared stages"])
                add(["Process", "Modules", "Source type", "Source",
                     "Share of result (%)"])
                for r in self.dq["downstream"]:
                    add([r["process"], " ".join(r["modules"]),
                         r["source_type"], r["source"],
                         round(r["share_of_gwp"], 2)])
            add([])
            add([f"Data quality assessment: processes that give "
                 f"{p.coverage_pct:g}% of each indicator (modules A to C)"])
            add(["Process", "Indicators it is needed for"])
            for c in self.dq["coverage"]:
                add([c["process"], c["indicators"]])

        add([])
        add(["Results (market-based electricity)" if second is not None
             else "Results"])
        add(["Indicator", "Unit"] + self._columns())
        rows.extend(self._table_rows(self.results))
        if second is not None:
            add([])
            add(["Location-based results (consumption mixes for all "
                 "electricity)"])
            add(["Indicator", "Unit"] + self._columns())
            rows.extend(self._table_rows(second))

        try:
            # newline="" stops Windows writing blank rows between lines
            with open(filename, "w", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerows(rows)
        except OSError as e:
            raise BasicError(f"Could not write '{filename}': {e}", line)
        self.reported = True
        self.out.write(f"  EPD report saved to {filename}")
        self.out.write(f"  {len(self.categories)} indicators, modules "
                       f"{', '.join(self._columns())}.")
        self.i._emit("epd_report", {
            "file": filename, "epd": d["name"], "type": d["type"],
            "modules": self.results,
            "A1-A3": self._stage_total(self.results),
            "electricity": electricity,
            "location_based": second})

    # ── EPD SAVE ─────────────────────────────────────────────

    RESULTS_FOLDER = "Results"

    def save(self, line: int, replace: bool = False,
             options: Optional[Dict] = None):
        """Write the EPD into openLCA: one stored Result per declared
        module and the Epd entity that points at them."""
        if not self.reported:
            why = ("EPD REPORT has not been run" if not self.results
                   else "EPD REPORT has not passed since the results were "
                        "last calculated")
            raise BasicError(
                f"EPD SAVE refused: {why}.", line,
                hint='Run EPD REPORT "file.csv" first. EPD SAVE stores '
                     'what the report declares, so the report has to '
                     'pass.')
        d = self.d
        systems = self._require_systems(line, "EPD SAVE")
        found = self.bridge.resolve_one("EPD", d["name"])
        if "id" in found and not replace:
            raise BasicError(
                f"An EPD called '{d['name']}' is in the database already.",
                line, hint="EPD SAVE REPLACE writes over it and over its "
                           "stored results.")
        if "id" not in found and not found.get("not_found"):
            raise BasicError(found["error"], line,
                             hint=found.get("hint", ""), rule=found.get("rule", ""))
        folder = f"{self.folder}/{self.RESULTS_FOLDER}"
        modules = []
        for code, system in systems.items():
            self.i._require_valid(system["id"], line, "EPD SAVE",
                                  method=self.d["method"])
            self.out.write(f"  Storing the result of {code}: "
                           f"{system['name']}...")
            opened = self.bridge.open_result(system["id"], d["method"],
                                             temporary=True)
            if "error" in opened:
                raise BasicError(f"Module {code}: {opened['error']}", line)
            try:
                got = {i["category"]: i["amount"]
                       for i in opened["impacts"]}
                for cat, want in self.results[code].items():
                    have = got.get(cat)
                    scale = max(abs(want), abs(have or 0.0), 1e-300)
                    if have is None or abs(have - want) / scale > 1e-9:
                        raise BasicError(
                            f"Module {code}: '{cat}' is now "
                            f"{_fmt(have or 0.0)}, but EPD CALCULATE and "
                            f"the report gave {_fmt(want)}. The model has "
                            f"changed since.", line,
                            hint="Run EPD CHECK, EPD CALCULATE and EPD "
                                 "REPORT again, then EPD SAVE.", rule="ST-02")
                name = f"{d['name']} | {code}"
                saved = self.bridge.save_result(
                    opened["handle"], name, folder,
                    description=f"Module {code} of the EPD '{d['name']}', "
                                f"per {d['unit_amount']:g} {d['unit']}. "
                                f"Stored by olcaBASIC EPD SAVE on "
                                f"{self.today().strftime('%d/%m/%Y')}.",
                    replace=True)
                if "error" in saved:
                    raise BasicError(f"Module {code}: {saved['error']}",
                                     line)
            finally:
                self.bridge.close_result(opened["handle"])
            modules.append({"name": code, "result_id": saved["id"],
                            "result": name})
        product_module = next((c for c in ("A3", "A1") if c in systems),
                              next(iter(systems)))
        product = next(m for m in modules if m["name"] == product_module)
        fields = dict(options or {})
        if "description" not in fields:
            fields["description"] = (
                f"{d['type']}. {d['unit_kind'].capitalize()} unit: "
                f"{d['unit_amount']:g} {d['unit']}. Method: {d['method']}. "
                f"Modules: {', '.join(d['modules'])}. "
                + (f"Programme: {self.profile.title} (GPI {d['gpi']}). "
                   if self.profile is not None else "")
                + (f"PCR: {d['pcr']} {d['pcr_version']}. ".replace(" .", ".")
                   if d["pcr"] else "")
                + f"Written by olcaBASIC EPD SAVE on "
                  f"{self.today().strftime('%d/%m/%Y')}.")
        result = self.bridge.save_epd(
            d["name"], self.folder, modules, product["result_id"],
            d["unit_amount"], d["unit"], fields, replace=replace)
        if "error" in result:
            raise BasicError(result["error"], line,
                             hint=result.get("hint") or "", rule=result.get("rule", ""))
        self.i._emit("epd_save", dict(result, results=modules,
                                      folder=self.folder))
        verb = "replaced" if result.get("replaced") else "saved"
        self.out.write(
            f"  EPD {verb} in openLCA: {d['name']} ({len(modules)} modules, "
            f"product flow '{result['product']}', "
            f"{d['unit_amount']:g} {d['unit']})")
        self.out.write(f"  Stored results are in {folder}. SHOW EPD "
                       f"\"{d['name']}\" shows it.")
        self.bridge.refresh_caches()

    def _net_flows(self) -> List[Dict]:
        state = self.modules.get("D", {})
        if state.get("net_flows"):
            return state["net_flows"]
        total = self._total_of("D")
        out = []
        if total:
            tags = self._tags(total["id"])
            for key in sorted(k for k in tags if k.startswith("netflow")):
                # a flow's name may hold a | itself (0.6.4)
                flow, amount, unit, quality = (
                    tags[key].rsplit("|", 3) + [""] * 4)[:4]
                out.append({"flow": flow, "amount": float(amount or 0),
                            "unit": unit,
                            "quality": float(quality) if quality else None})
        return out

    # ── EPD STATUS ───────────────────────────────────────────

    def status(self):
        d = self.d
        out = self.out
        out.write(f"  EPD: {d['name']} ({d['type']})")
        out.write(f"  {d['unit_kind'].capitalize()} unit: "
                  f"{d['unit_amount']:g} {d['unit']}; method: {d['method']}")
        out.write("  Programme: " + (f"{self.profile.title} (GPI {d['gpi']})"
                                     if self.profile else "none named"))
        for code in d["modules"]:
            total = self._total_of(code)
            system = self._system_of(code) if total else None
            out.write(f"    {code:<3} total: "
                      f"{total['name'] if total else 'not built':<40} "
                      f"system: {'yes' if system else 'no'}")
        steps = [
            ("EPD CHECK", self.check_state or "not run"),
            ("EPD CALCULATE", "done" if self.results else "not run"),
        ]
        if self.profile is not None:
            steps.append(("EPD DATA QUALITY",
                          "not run" if self.dq is None else
                          ("passed" if self.dq["passed"] else "failed")))
        steps.append(("EPD REPORT", "passed" if self.reported else "not run"))
        for label, state in steps:
            out.write(f"  {label}: {state}")
