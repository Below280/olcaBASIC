"""
Writing to the database: flows, bridges, processes, product systems,
parameters, and the edits, moves and deletions of them.

Part of olcabasic.engine.Engine (see engine.py).
"""

from olca_ipc import Client
import math
import olca_schema as o
from typing import Dict, List, Optional, Any
import logging
import time
import csv
import os
import uuid
import urllib.request
import urllib.parse
import json as json_module
import re
import threading

# openLCA keeps the tags of an entity in one column of 255 characters,
# joined by commas. A save that overruns it is refused whole.
TAGS_LIMIT = 255

# One logger for the whole engine, under the name it has always had.
logger = logging.getLogger("olcabasic.engine.engine")

from . import ratings_block
from ..background import in_folder
from .validators import (
    validate_category as _validate_category,
    validate_param_name as _validate_param_name,
    validate_formula as _validate_formula,
    validate_uuid as _validate_uuid,
)


class BuildMixin:
    """Writing to the database: flows, bridges, processes, product systems,"""

    def create_global_parameter(self, name: str,
                                value: Optional[float] = None,
                                formula: Optional[str] = None,
                                description: str = "") -> Dict:
        """
        Create or update a global (database-level) parameter.

        Give a value for an input parameter, or a formula for a
        dependent parameter that openLCA calculates from others
        (e.g. formula="cement_mass * water_ratio"). Any process
        formula in the database can reference a global parameter by
        name, and scenarios and sensitivity redefine it once for the
        whole model.

        If a global parameter with this name already exists it is
        updated in place (same ID) and the previous value/formula is
        returned, so callers can tell when they've changed something
        another model may also use.
        """
        err = _validate_param_name(name, 0)
        if err:
            return {"error": err.replace("Parameter 0: ", "")}
        if (value is None) == (not formula):
            return {"error": "Give exactly one of value (input parameter) "
                             "or formula (dependent parameter)."}
        if formula:
            ferr = _validate_formula(formula, 0)
            if ferr:
                return {"error": ferr.replace("Exchange 0: ", "")}
            if re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])",
                         formula):
                return {"error": f"Formula for '{name}' refers to itself."}

        try:
            # openLCA ignores case in parameter names, and a name typed in
            # its editor can keep a space at the end: 'mass ' is mass
            key = name.strip().lower()
            matches = []
            for desc in self._get_descriptors(o.Parameter):
                if (desc.name or "").strip().lower() == key:
                    found = self.client.get(o.Parameter, desc.id)
                    if found is not None and self._is_global(found):
                        matches.append(found)
            if len(matches) > 1:
                listed = "; ".join(f"'{q.name}' ({q.id})" for q in matches)
                return {"error": f"The database has {len(matches)} global "
                                 f"parameters called {name}: {listed}. A "
                                 f"formula that uses {name} could mean any "
                                 f"of them.",
                        "hint": "Delete the ones that are not used (CONFIRM "
                                "DELETE ON, DELETE PARAMETER \"id\"), then "
                                "run this again."}
            existing = matches[0] if matches else None
            renamed_from = None

            if existing:
                previous = {"value": existing.value,
                            "formula": existing.formula or None,
                            "is_input": bool(existing.is_input_parameter)}
                param = existing
                if existing.name != name:
                    renamed_from = existing.name
                    param.name = name
            else:
                previous = None
                param = o.Parameter()
                param.id = str(uuid.uuid4())
                param.name = name
                param.parameter_scope = o.ParameterScope.GLOBAL_SCOPE
                # olcaBASIC's own: DELETE PARAMETER then reads only the
                # user's data for uses of it
                param.tags = ["olcaBASIC"]

            if formula:
                param.formula = formula
                param.value = None
                param.is_input_parameter = False
            else:
                param.value = float(value)
                param.formula = None
                param.is_input_parameter = True
            if description:
                param.description = description

            ref = self.client.put(param)
            self._cache.pop("Parameter", None)

            result = {
                "parameter_id": ref.id,
                "name": name,
                "scope": "global",
                "is_input": formula is None,
                "value": None if formula else float(value),
                "formula": formula or None,
                "already_existed": existing is not None,
            }
            if renamed_from is not None:
                result["renamed_from"] = renamed_from
            if previous:
                result["previous"] = previous
                # openLCA stores a calculated value on formula
                # parameters, so compare formulas for those and
                # values only for input parameters
                norm = lambda f: re.sub(r"\s+", "", f or "")
                if formula:
                    changed = (previous["is_input"]
                               or norm(previous["formula"]) != norm(formula))
                else:
                    changed = (not previous["is_input"]
                               or previous["value"] != float(value))
                if changed:
                    result["changed"] = True
            return result
        except Exception as ex:
            return {"error": str(ex)}

    @staticmethod
    def _clean_param_segment(text: str, length: int = 10) -> str:
        """Normalise one segment of an auto-parameter name.

        Every character that isn't a letter, digit, or underscore
        is replaced with an underscore, repeated underscores collapse,
        and the result is truncated to ``length`` characters.

        Previous versions only handled commas and spaces, letting
        semicolons, hyphens, parentheses, and slashes through.
        FLCAC flow names like 'Steel; sections; at plant' produced
        parameter names containing ';' which broke formula evaluation.
        """
        text = (text or "").strip()
        text = re.sub(r'[^a-zA-Z0-9_]', '_', text)
        while "__" in text:
            text = text.replace("__", "_")
        return text.strip("_")[:length]

    def _make_param_name(self, index: int, process_name: str,
                         flow_name: str, unit_name: str,
                         used_names: Optional[set] = None) -> str:
        """Build an auto-parameter name in Below280's convention:

            pNN_processname__flowname_unit

        pNN is a letter-prefixed zero-padded two-digit index
        (guarantees uniqueness within the process and produces a
        valid identifier — openLCA's formula evaluator requires
        names to start with a letter or underscore, not a digit),
        the process and unit segments are truncated to 10 characters
        and the flow segment to 20 (flow names like 'BRIDGE |
        Steel sections | kg' need the extra room), with
        non-alphanumeric characters normalised to underscores, and
        the process/flow segments are joined with a DOUBLE underscore
        so the process-name/flow-name boundary stays visually
        distinct from the other single-underscore joins.
        """
        base = (
            f"p{index:02d}_{self._clean_param_segment(process_name)}"
            f"__{self._clean_param_segment(flow_name, 20)}"
            f"_{self._clean_param_segment(unit_name)}"
        )
        name = base
        if used_names is not None:
            suffix = 1
            while name in used_names:
                name = f"{base}_{suffix}"
                suffix += 1
            used_names.add(name)
        return name

    def _exchange_unit(self, flow_id: str, unit_name: str) -> tuple:
        """The flow property and unit for an exchange of this flow in
        this unit: (property Ref, unit Ref, None) or (None, None, error).

        An exchange must name the flow property its unit belongs to.
        Left unset, openLCA uses the flow's reference property, and a
        unit that isn't in it is silently replaced by that property's
        reference unit (so 0.2 m3 of a mass-referenced flow became
        0.2 kg). Matching here means the unit is kept or refused.
        """
        flow = self.client.get(o.Flow, flow_id)
        if flow is None:
            return None, None, f"flow {flow_id} not found"
        options = []
        for f in flow.flow_properties or []:
            if not f.flow_property:
                continue
            key = ("fp_units", f.flow_property.id)
            if key not in self._cache:
                fp = self.client.get(o.FlowProperty, f.flow_property.id)
                ug = (self.client.get(o.UnitGroup, fp.unit_group.id)
                      if fp and fp.unit_group else None)
                self._cache[key] = (fp.name if fp else f.flow_property.name,
                                    list(ug.units or []) if ug else [])
            fp_name, units = self._cache[key]
            for u in units:
                if u.name == unit_name or unit_name in (u.synonyms or []):
                    return (o.Ref(id=f.flow_property.id, name=fp_name,
                                  ref_type=o.RefType.FlowProperty),
                            o.Ref(id=u.id, name=u.name, ref_type=o.RefType.Unit),
                            None)
            options.append(f"{fp_name}: " + ", ".join(u.name for u in units[:8]))
        return None, None, (
            f"unit '{unit_name}' isn't available for flow '{flow.name}'. "
            f"Its properties allow " + "; ".join(options) +
            ". Add a property with EDIT FLOW if another unit is needed.")

    @staticmethod
    def _parse_dq_entry(value) -> tuple:
        """Normalise pedigree scores to openLCA's dq_entry string.

        Accepts a list/tuple of ints or a string such as "(1;2;1;1;3)"
        or "1,2,1,1,3". Returns (entry, None) or (None, error).
        """
        if isinstance(value, (list, tuple)):
            parts = list(value)
        else:
            parts = str(value).strip().strip("()").replace(",", ";").split(";")
        scores = []
        for part in parts:
            try:
                n = int(str(part).strip())
            except ValueError:
                return None, f"pedigree score '{part}' is not a whole number"
            if not 1 <= n <= 5:
                return None, f"pedigree scores run from 1 to 5, got {n}"
            scores.append(n)
        if not scores:
            return None, "no pedigree scores given"
        return "(" + ";".join(str(n) for n in scores) + ")", None

    def _dq_indicator_names(self, dq_ref) -> List[str]:
        """Indicator names of a DQ system, in position order."""
        if dq_ref is None:
            return []
        key = ("dq_names", dq_ref.id)
        if key in self._cache:
            return self._cache[key]
        dq = self.client.get(o.DQSystem, dq_ref.id)
        names = [i.name for i in sorted(dq.indicators or [],
                                        key=lambda i: i.position or 0)] if dq else []
        self._cache[key] = names
        return names

    def _check_dq_entries(self, ex_defs, dq_ref) -> Optional[str]:
        """Every exchange with pedigree scores needs a flow schema, and
        the right number of scores for it. Normalises dq_entry in place."""
        for i, ex_def in enumerate(ex_defs or []):
            if not ex_def.get("dq_entry"):
                continue
            entry, err = self._parse_dq_entry(ex_def["dq_entry"])
            if err:
                return f"Exchange {i} ({ex_def.get('flow_name', '')}): {err}"
            if dq_ref is None:
                return (f"Exchange {i} ({ex_def.get('flow_name', '')}) has "
                        f"pedigree scores but the process has no flow "
                        f"(exchange) data quality system. Set flow_schema.")
            names = self._dq_indicator_names(dq_ref)
            n = entry.count(";") + 1
            if names and n != len(names):
                return (f"Exchange {i} ({ex_def.get('flow_name', '')}) has "
                        f"{n} pedigree scores, but '{dq_ref.name}' has "
                        f"{len(names)} indicators ({', '.join(names)}).")
            ex_def["dq_entry"] = entry
        return None

    def _resolve_dq_system(self, name_or_id: str):
        """Internal: resolve a DQ system by name or UUID. Returns Ref or None."""
        for desc in self.client.get_descriptors(o.DQSystem):
            if desc.id == name_or_id or desc.name == name_or_id:
                return o.Ref(
                    id=desc.id, name=desc.name,
                    ref_type=o.RefType.DQSystem,
                )
        # Substring fallback
        lower = name_or_id.lower()
        for desc in self.client.get_descriptors(o.DQSystem):
            if lower in desc.name.lower():
                return o.Ref(
                    id=desc.id, name=desc.name,
                    ref_type=o.RefType.DQSystem,
                )
        return None

    def knows_unit(self, unit_name: str) -> bool:
        """True when openLCA has a flow property for this unit."""
        return self._get_fp_ref(unit_name) is not None

    def _fp_candidates(self, unit_name: str) -> List:
        """Every flow property whose unit group holds this unit (by name
        or synonym), as Refs. USD, for one, sits in two unit groups on
        FLCAC ('Currencies' and 'Units of currency')."""
        key = ("fp_candidates", unit_name)
        if key not in self._cache:
            groups = {g.id for g in self.client.get_all(o.UnitGroup)
                      if any(u.name == unit_name
                             or unit_name in (u.synonyms or [])
                             for u in g.units or [])}
            self._cache[key] = [
                o.Ref(id=p.id, name=p.name, ref_type=o.RefType.FlowProperty)
                for p in self.client.get_all(o.FlowProperty)
                if p.unit_group is not None and p.unit_group.id in groups]
        return self._cache[key]

    def fp_problem(self, unit_name: str) -> Dict:
        """Why no flow property was found for a unit: an error with a
        hint naming the candidates, for PROPERTY "..."."""
        names = sorted(c.name for c in self._fp_candidates(unit_name))
        if len(names) > 1:
            return {"error": f"{unit_name} is a unit of more than one flow "
                             f"property in this database ("
                             + "; ".join(names) + "), and olcaBASIC cannot "
                             "tell which is meant.",
                    "hint": f'Name it: PROPERTY "{names[0]}".'}
        return {"error": f"olcaBASIC found no flow property for the unit "
                         f"{unit_name} in this database.",
                "hint": "FIND UNIT shows the units there are; MAKE UNIT GROUP and "
                        "MAKE FLOW PROPERTY make new ones; PROPERTY \"...\" names "
                        "the property."}

    def _get_fp_ref(self, unit_name: str, prefer: Optional[str] = None):
        """Internal: get flow property Ref for a unit.

        PREFER, a flow property's name (PROPERTY "..."), wins if the
        unit is one of its units. Otherwise the auto-detected database
        family picks the flow property name: ecoinvent uses 'Time',
        'Mass transport'; FLCAC uses 'Duration', 'Goods transport
        (mass*distance)'. Otherwise the one flow property that has the
        unit.
        """
        self._ensure_unit_cache()
        if prefer:
            return next((c for c in self._fp_candidates(unit_name)
                         if c.name.lower() == prefer.lower()), None)
        # The name the family's table gives, then the other family's,
        # if the database has a flow property of that name. Databases
        # do not keep to one family: an ecoinvent 3.9.1 database can
        # carry openLCA's own names ("Duration", "Goods transport
        # (mass*distance)"), so the table is a preference, not a rule.
        for table in (self.UNIT_FP_MAP, self.ECOINVENT_FP_MAP,
                      self.FLCAC_FP_MAP):
            fp_name = table.get(unit_name)
            if fp_name and fp_name in self._fp_lookup:
                return self._fp_lookup[fp_name]
        # Otherwise the database says: the default flow property of the
        # one unit group that holds the unit, or the one flow property
        # that has the unit at all
        own = self._fp_of_own_unit(unit_name)
        if own is not None:
            return own
        candidates = self._fp_candidates(unit_name)
        return candidates[0] if len(candidates) == 1 else None

    def system_for_process(self, process_id: str) -> Optional[Dict]:
        """The product system built from a process: {"id", "name",
        "category"}, or None. Looked up by the system's reference
        process, not by name, so that two processes with the same name
        (in two folders) each find their own."""
        process = next((d for d in self._get_descriptors(o.Process)
                        if d.id == process_id), None)
        if process is None:
            return None
        for ps in self._get_descriptors(o.ProductSystem):
            if ps.name != process.name:
                continue
            full = self.client.get(o.ProductSystem, ps.id)
            if full is not None and full.ref_process is not None \
                    and full.ref_process.id == process_id:
                return {"id": ps.id, "name": ps.name,
                        "category": getattr(ps, "category", "") or ""}
        return None

    def _fp_of_own_unit(self, unit_name: str):
        """The flow property of a unit the built-in table does not
        know (one made with MAKE UNIT GROUP): the unit must be in exactly
        one unit group, and that group must have a default flow
        property or be used by exactly one."""
        groups = [g for g in self.client.get_all(o.UnitGroup)
                  if any(u.name == unit_name for u in g.units or [])]
        if len(groups) != 1:
            return None
        group = groups[0]
        props = [p for p in self.client.get_all(o.FlowProperty)
                 if p.unit_group is not None and p.unit_group.id == group.id]
        if group.default_flow_property is not None:
            props = [p for p in props
                     if p.id == group.default_flow_property.id] or props
        if len(props) != 1:
            return None
        return o.Ref(id=props[0].id, name=props[0].name,
                     ref_type=o.RefType.FlowProperty)

    def parameterise_process(self, process_id: str,
                             dry_run: bool = False,
                             include_elementary: bool = False) -> Dict:
        """Replace the fixed amounts of a process with parameters.

        Each product or waste exchange that has a fixed amount (no
        formula) and is not the reference exchange gets a process
        parameter holding that amount, and the exchange gets the
        parameter's name as its formula. Results do not change; the
        amounts can then be varied by scenarios and sensitivity.
        Elementary flows are left as they are unless
        include_elementary is True (PARAMETERISE ... ALL).

        This changes the process for good: there is no undo short of
        restoring a backup of the database. dry_run=True reports what
        would change and writes nothing.

        Returns {"process_id", "process_name", "parameters": [{"name",
        "value", "flow", "unit", "is_input"}], "parameterised",
        "already_formula", "elementary_left", "written"}."""
        try:
            process = self.client.get(o.Process, process_id)
            if not process:
                return {"error": f"Process not found: {process_id}"}
            used = {p.name for p in process.parameters or []}
            made, new_params = [], []
            already = elementary = 0
            flow_types: Dict[str, Any] = {}
            for index, ex in enumerate(process.exchanges or []):
                if getattr(ex, "is_quantitative_reference", False) or not ex.flow:
                    continue
                if ex.amount_formula:
                    already += 1
                    continue
                flow_type = getattr(ex.flow, "flow_type", None)
                if flow_type is None:
                    if ex.flow.id not in flow_types:
                        flow = self.client.get(o.Flow, ex.flow.id)
                        flow_types[ex.flow.id] = getattr(flow, "flow_type", None)
                    flow_type = flow_types[ex.flow.id]
                is_elementary = flow_type == o.FlowType.ELEMENTARY_FLOW
                if is_elementary and not include_elementary:
                    elementary += 1
                    continue
                unit = ex.unit.name if ex.unit else ""
                name = self._make_param_name(
                    index, process.name, ex.flow.name or "", unit, used)
                made.append({"name": name, "value": ex.amount,
                             "flow": ex.flow.name or "", "unit": unit,
                             "is_input": bool(ex.is_input),
                             "elementary": is_elementary})
                if dry_run:
                    continue
                param = o.Parameter()
                param.id = str(uuid.uuid4())
                param.name = name
                param.value = ex.amount
                param.parameter_scope = o.ParameterScope.PROCESS_SCOPE
                param.is_input_parameter = True
                new_params.append(param)
                ex.amount_formula = name
            written = False
            if new_params:
                process.parameters = list(process.parameters or []) + new_params
                self.client.put(process)
                written = True
            return {"process_id": process.id, "process_name": process.name,
                    "parameters": made, "parameterised": len(made),
                    "already_formula": already, "elementary_left": elementary,
                    "written": written}
        except Exception as ex:
            return {"error": str(ex)}

    def create_flow(self, name: str, unit_name: str,
                    category: str = "",
                    flow_type: str = "product",
                    flow_property: Optional[str] = None) -> Dict:
        """
        Create a flow, or return the existing one if a flow with
        the same name and category already exists. FLOW_PROPERTY names
        the flow property it is measured in (PROPERTY "..."), for a
        unit that more than one property has.
        """
        # B01: Reject empty or whitespace-only names
        if not name or not name.strip():
            return {"error": "Flow name cannot be empty or whitespace-only."}

        # V01: Reject path traversal in category
        cat_err = _validate_category(category)
        if cat_err:
            return {"error": cat_err}

        # W04: Length limits
        if len(name) > 250:
            return {
                "error": f"Flow name is {len(name)} characters (max 250). "
                         f"Use a shorter name.",
            }

        # Pre-flight: check if this flow already exists
        existing = self._get_descriptors(o.Flow)
        for f in existing:
            f_cat = getattr(f, "category", "") or ""
            # openLCA matches folder names whatever their case: a flow
            # asked for in "Elementary flows/emission to air" lands in
            # "Elementary flows/Emission to air". Compare the same way,
            # or every run makes another flow of the same name.
            if f.name == name and in_folder(f_cat, category):
                have = getattr(f, "flow_type", None)
                have = getattr(have, "value", have) or ""
                want = {"product": "PRODUCT_FLOW", "waste": "WASTE_FLOW",
                        "elementary": "ELEMENTARY_FLOW"}.get(
                            (flow_type or "").lower(), "")
                if have and want and str(have).upper() != want:
                    kind = str(have).replace("_FLOW", "").lower()
                    return {"error": f"A flow called '{name}' already exists "
                                     f"in {f_cat or 'the top folder'} as a "
                                     f"{kind} flow, not a "
                                     f"{flow_type.lower()} flow. Give the "
                                     f"new one another name."}
                return {
                    "flow_id": f.id,
                    "flow_name": f.name,
                    "unit": unit_name,
                    "flow_type": flow_type,
                    "category": f_cat,
                    "already_existed": True,
                }

        # A bridge's flow ("BRIDGE | what | unit") is one flow wherever it
        # is asked for: a switch process that makes the flow its bridges
        # share, from another folder, takes that flow, not a copy of it
        if name.replace(" ", "").upper().startswith("BRIDGE|"):
            same = [f for f in existing if f.name == name]
            if len(same) == 1:
                have = getattr(same[0], "flow_type", None)
                have = str(getattr(have, "value", have) or "").upper()
                want = {"product": "PRODUCT_FLOW",
                        "waste": "WASTE_FLOW"}.get((flow_type or "").lower())
                if not have or have == want:
                    return {"flow_id": same[0].id, "flow_name": name,
                            "unit": unit_name, "flow_type": flow_type,
                            "category": getattr(same[0], "category", "")
                            or "",
                            "already_existed": True}

        fp_ref = self._get_fp_ref(unit_name, prefer=flow_property)
        if not fp_ref:
            if flow_property:
                return {"error": f"'{flow_property}' is not a flow property "
                                 f"with the unit {unit_name}.",
                        "hint": "FIND FLOW PROPERTY shows the flow properties; "
                                "each has the units of one unit group."}
            return self.fp_problem(unit_name)

        type_map = {
            "product": o.FlowType.PRODUCT_FLOW,
            "waste": o.FlowType.WASTE_FLOW,
            "elementary": o.FlowType.ELEMENTARY_FLOW,
        }
        ft = type_map.get(flow_type)
        if not ft:
            return {"error": f"Invalid flow_type: {flow_type}. Use product/waste/elementary"}

        try:
            f = o.Flow()
            f.id = str(uuid.uuid4())
            f.name = name
            f.category = category
            f.flow_type = ft
            # The tag marks the flow as the user's own. For a new
            # elementary flow, which has no characterisation factor in
            # any method, it lets a later session find it and check that
            # before calculating (soundness.py); for every flow it lets
            # DELETE FLOW read only the user's own data (0.5.2).
            f.tags = ["olcaBASIC"]
            f.flow_properties = [o.FlowPropertyFactor(
                flow_property=fp_ref,
                conversion_factor=1.0,
                is_ref_flow_property=True,
            )]
            ref = self.client.put(f)
            # Clear flow cache so new flow is findable immediately
            self._cache.pop("Flow", None)
            return {
                "flow_id": ref.id,
                "flow_name": ref.name,
                "unit": unit_name,
                "flow_property": fp_ref.name,
                "flow_type": flow_type,
                "category": category,
            }
        except Exception as ex:
            return {"error": str(ex)}

    def create_bridge(self, name: str, unit_name: str,
                      category: str = "",
                      provider_id: Optional[str] = None,
                      provider_flow_id: Optional[str] = None,
                      waste: bool = False,
                      flow_property: Optional[str] = None,
                      provider_amount: Optional[float] = None,
                      provider_unit: Optional[str] = None,
                      provider_formula: Optional[str] = None,
                      own_amount: float = 1.0,
                      own_formula: Optional[str] = None,
                      parameters: Optional[List[Dict]] = None,
                      flow_name: Optional[str] = None) -> Dict:
        """
        Create a bridge flow AND bridge process in one call.

        FLOW_NAME names the bridge's own flow, when it is not the
        bridge's name: several bridges (and a switch process) can make
        one flow, so a process can take it from any of them. A flow of
        that name is used if there is one, and made if not.

        Without a conversion (PROVIDER_UNIT None), the bridge is 1:1 and
        its flow is measured in the provider flow's own flow property
        that has the unit (USD on a USEEIO flow: 'Producer price, USD
        2012'), or in FLOW_PROPERTY if one is named.

        With one, OWN_AMOUNT of the bridge flow (in UNIT_NAME, measured
        in that unit's own flow property) takes PROVIDER_AMOUNT of the
        provider's flow in PROVIDER_UNIT, which must be a unit of that
        flow: 1 Item(s) of a chemical factory takes 6,300,000 USD of
        Manufacturing buildings; 35.4 MJ of heat takes 1 m3 of natural
        gas. The formulas and PARAMETERS (process parameters, as LET in
        a PROCESS block) go into openLCA with them.

        A bridge connects the foreground model to a background
        database process. The bridge process has TWO exchanges:

        For product bridges:
          OUTPUT: the bridge flow (quantitative reference)
          INPUT:  the background flow from the provider process

        For waste bridges (waste=True):
          INPUT:  the bridge flow (quantitative reference)
          OUTPUT: the background waste flow to the treatment process

        If provider_id is given, the function looks up the provider
        process, finds its quantitative reference flow, and creates
        the input exchange automatically. If provider_flow_id is
        also given, it uses that flow instead of auto-detecting.
        """
        # B01: Reject empty or whitespace-only names
        if not name or not name.strip():
            return {"error": "Bridge name cannot be empty or whitespace-only."}

        # V01: Reject path traversal in category
        cat_err = _validate_category(category)
        if cat_err:
            return {"error": cat_err}

        # V05: Validate provider_id is a valid UUID
        if provider_id:
            uuid_err = _validate_uuid(provider_id, "provider_id")
            if uuid_err:
                return {"error": uuid_err}

        # W04: Length limits
        if len(name) > 250:
            return {
                "error": f"Bridge name is {len(name)} characters (max 250). "
                         f"Use a shorter name.",
            }

        # Pre-flight: check if a bridge process with this name exists
        existing = self._get_descriptors(o.Process)
        for p in existing:
            p_cat = getattr(p, "category", "") or ""
            if p.name == name and in_folder(p_cat, category):
                # Bridge process exists, find its bridge flow too
                bridge_flow_id = None
                proc = self.client.get(o.Process, p.id)
                if proc and proc.exchanges:
                    for ex in proc.exchanges:
                        if getattr(ex, "is_quantitative_reference", False) and ex.flow:
                            bridge_flow_id = ex.flow.id
                            bridge_flow_name = ex.flow.name
                            break
                if flow_name and bridge_flow_id and \
                        bridge_flow_name != flow_name:
                    return {"rule": "BR-05", "error": (
                        f"The bridge '{name}' exists already, and its flow "
                        f"is '{bridge_flow_name}', not '{flow_name}'. A "
                        f"bridge keeps the flow it was made with, because "
                        f"the processes that use it are linked to that "
                        f"flow."),
                        "hint": f'DELETE PROCESS "{name}" and run the block '
                                f'again to make it with the new FLOW.'}
                return {
                    "flow_id": bridge_flow_id,
                    "flow_name": flow_name or name,
                    "process_id": p.id,
                    "process_name": p.name,
                    "category": p_cat,
                    "already_existed": True,
                }

        # A bridge of this name in another folder (another model's): two
        # processes with one name can't be told apart by the lines that
        # use them, so the bridge there is used if it is the same bridge,
        # and the block is refused if it is not
        elsewhere = [p for p in existing if p.name == name]
        if elsewhere:
            return self._same_bridge_elsewhere(
                name, elsewhere, provider_id,
                1.0 if provider_amount is None else float(provider_amount),
                float(own_amount), flow_name)

        # Without FLOW, a bridge makes a flow of its own: one that other
        # processes make already is shared only on purpose, with FLOW
        if not flow_name:
            taken = self._flow_made_by_others(name)
            if taken:
                return taken

        # The background flow, found before anything is written, so that
        # a unit the provider cannot be measured in stops the bridge
        # before its flow exists
        bg_flow_ref = None
        bg_flow_name = None
        bg_fp_ref = None
        if provider_id:
            if provider_flow_id:
                bg_flow = self.client.get(o.Flow, provider_flow_id)
            else:
                bg_flow = None
                provider_proc = self.client.get(o.Process, provider_id)
                for ex in (provider_proc.exchanges or []) if provider_proc \
                        else []:
                    if getattr(ex, "is_quantitative_reference", False):
                        if ex.flow:
                            bg_flow = self.client.get(o.Flow, ex.flow.id)
                        break
            if bg_flow is not None:
                bg_flow_ref = o.Ref(id=bg_flow.id, name=bg_flow.name,
                                    ref_type=o.RefType.Flow)
                bg_flow_name = bg_flow.name
                factors = bg_flow.flow_properties or []
                if provider_unit:
                    # a converting bridge: the provider's side is in a
                    # unit of the provider's flow, the bridge's own flow
                    # in its own unit's property
                    match_fp, _, _ = self._exchange_unit(bg_flow.id,
                                                         provider_unit)
                    if match_fp is None:
                        have = ", ".join(sorted(
                            f.flow_property.name or "?" for f in factors
                            if f.flow_property))
                        return {"rule": "BR-04", "error": (
                            f"The provider's flow '{bg_flow.name}' has no "
                            f"unit {provider_unit}: it is measured in "
                            f"{have or 'nothing'}."),
                            "hint": "The amount of the provider is in one "
                                    "of its own units: FIND PROCESS shows "
                                    "its unit."}
                    bg_fp_ref = match_fp
                    factors = []    # nothing more to check
                # the provider flow's own property that has the unit,
                # or the one named
                match_fp, _, _ = (None, None, None) if provider_unit \
                    else self._exchange_unit(bg_flow.id, unit_name)
                if flow_property and match_fp is not None \
                        and match_fp.name.lower() != flow_property.lower():
                    named = next((f for f in factors if f.flow_property
                                  and (f.flow_property.name or "").lower()
                                  == flow_property.lower()), None)
                    match_fp = (o.Ref(id=named.flow_property.id,
                                      name=named.flow_property.name,
                                      ref_type=o.RefType.FlowProperty)
                                if named is not None else None)
                if match_fp is None and factors:
                    ref_fp = next((f for f in factors
                                   if f.is_ref_flow_property), factors[0])
                    can = ", ".join(
                        (f.flow_property.name or "?")
                        for f in factors if f.flow_property)
                    ref_name = (ref_fp.flow_property.name
                                if ref_fp.flow_property else "?")
                    return {"rule": "BR-04", "error": (
                        f"The bridge is in {unit_name}, but the provider's "
                        f"flow '{bg_flow.name}' is measured in "
                        f"{ref_name}"
                        + (f" (it also has: {can})" if len(factors) > 1
                           else "")
                        + (f", and none of them is '{flow_property}'"
                           if flow_property else
                           f", which has no unit {unit_name}")
                        + f". 1 {unit_name} of the bridge would be taken as "
                          f"1 of the provider's unit."),
                        "hint": (
                            f"Add a line such as INPUT 1 "
                            f"{self._ref_unit_name(bg_flow) or 'unit'} to "
                            f"say how much of the provider one {unit_name} "
                            f"of the bridge takes (for a waste bridge, "
                            f"OUTPUT).")}
                if match_fp is not None and not provider_unit:
                    bg_fp_ref = match_fp
                    # the bridge flow is measured as the provider's is
                    flow_property = match_fp.name

        # Create the bridge flow, or take the shared one FLOW names
        flow_type = "waste" if waste else "product"
        shared = None
        if flow_name:
            shared = self._shared_bridge_flow(flow_name, unit_name,
                                              category, flow_type)
            if "error" in shared:
                return shared
        if shared and shared.get("flow_id"):
            flow_result = shared
        else:
            flow_result = self.create_flow(flow_name or name, unit_name,
                                           category, flow_type,
                                           flow_property=flow_property)
        if "error" in flow_result:
            return flow_result

        flow_id = flow_result["flow_id"]
        # the unit of the flow's own property: a unit name such as USD
        # can sit in two unit groups, as two units
        qref_fp, unit_ref, _ = self._exchange_unit(flow_id, unit_name)
        if unit_ref is None:
            unit_ref = self._get_unit_ref(unit_name)

        # Build the bridge flow exchange (quantitative reference)
        qref_x = o.Exchange()
        qref_x.flow = o.Ref(id=flow_id, name=flow_name or name,
                            ref_type=o.RefType.Flow)
        qref_x.amount = float(own_amount)
        if own_formula:
            qref_x.amount_formula = own_formula
        qref_x.unit = unit_ref
        if qref_fp is not None:
            qref_x.flow_property = qref_fp
        qref_x.is_input = waste  # waste enters, product leaves
        qref_x.is_quantitative_reference = True
        qref_x.is_avoided_product = False
        qref_x.internal_id = 1

        exchanges = [qref_x]

        if bg_flow_ref:
            bg_x = o.Exchange()
            bg_x.flow = bg_flow_ref
            bg_x.amount = (float(provider_amount)
                           if provider_amount is not None else 1.0)
            if provider_formula:
                bg_x.amount_formula = provider_formula
            _, bg_unit, _ = self._exchange_unit(
                bg_flow_ref.id, provider_unit or unit_name)
            bg_x.unit = bg_unit or unit_ref
            if bg_fp_ref is not None:
                # 1 unit of the bridge is converted to the provider's
                # reference unit with the flow's own factor
                bg_x.flow_property = bg_fp_ref
            # For product: background flow is INPUT to bridge
            # For waste: background flow is OUTPUT from bridge
            bg_x.is_input = not waste
            bg_x.is_quantitative_reference = False
            bg_x.is_avoided_product = False
            bg_x.default_provider = o.Ref(
                id=provider_id, ref_type=o.RefType.Process,
            )
            bg_x.internal_id = 2
            exchanges.append(bg_x)

        # Build the bridge process
        try:
            p = o.Process()
            p.id = str(uuid.uuid4())
            p.name = name
            p.category = category
            p.process_type = o.ProcessType.UNIT_PROCESS
            p.description = (
                "Bridge process: connects foreground model to background database."
            )
            p.last_internal_id = len(exchanges)
            p.quantitative_reference = qref_x
            p.exchanges = exchanges
            if parameters:
                p.parameters = self._process_parameters(parameters)

            proc_ref = self.client.put(p)

            # Clear caches so new flow and process are findable
            self._cache.pop("Flow", None)
            self._cache.pop("Process", None)

            result = {
                "flow_id": flow_id,
                "flow_name": flow_name or name,
                "process_id": proc_ref.id,
                "process_name": proc_ref.name,
                "unit": unit_name,
                "waste": waste,
                "provider_id": provider_id,
                "category": category,
                "exchange_count": len(exchanges),
            }
            if bg_flow_name:
                result["background_flow"] = bg_flow_name
            if not provider_id:
                result["note"] = (
                    "No provider set. Add the background input exchange "
                    "manually in openLCA or use edit_process."
                )
            elif len(exchanges) == 1:
                result["warning"] = (
                    "Could not find the provider's quantitative reference "
                    "flow. Bridge has no background input. Set provider_flow_id "
                    "explicitly or add the input exchange manually."
                )
            return result
        except Exception as ex:
            return {"error": str(ex)}

    @staticmethod
    def _process_parameters(parameters: List[Dict]) -> List:
        """Process parameters from {"name", "value", "formula"} dicts: a
        formula makes a dependent parameter, which openLCA works out."""
        out = []
        for pd in parameters:
            param = o.Parameter()
            param.id = str(uuid.uuid4())
            param.name = pd["name"]
            param.parameter_scope = o.ParameterScope.PROCESS_SCOPE
            if pd.get("formula"):
                param.formula = pd["formula"]
                param.value = float(pd.get("value", 0.0))
                param.is_input_parameter = False
            else:
                param.value = float(pd.get("value", 0.0))
                param.is_input_parameter = True
            param.description = pd.get("description", "")
            out.append(param)
        return out

    def _ref_unit_name(self, flow) -> Optional[str]:
        """The reference unit of a flow's reference flow property."""
        fp = next((f for f in flow.flow_properties or []
                   if f.is_ref_flow_property), None)
        if fp is None or fp.flow_property is None:
            return None
        prop = self.client.get(o.FlowProperty, fp.flow_property.id)
        if prop is None or prop.unit_group is None:
            return None
        group = self.client.get(o.UnitGroup, prop.unit_group.id)
        unit = next((u for u in (group.units if group else []) or []
                     if u.is_ref_unit), None)
        return unit.name if unit else None

    # openLCA's model types: the class, its key in a folder's id, and
    # the word for it
    _FOLDER_TYPES = (
        ("Process", "process", "process"), ("Flow", "flow", "flow"),
        ("ProductSystem", "product_system", "product system"),
        ("ImpactMethod", "impact_method", "impact method"),
        ("ImpactCategory", "impact_category", "impact category"),
        ("Parameter", "parameter", "parameter"),
        ("Actor", "actor", "actor"), ("Source", "source", "source"),
        ("UnitGroup", "unit_group", "unit group"),
        ("FlowProperty", "flow_property", "flow property"),
        ("Currency", "currency", "currency"),
        ("Location", "location", "location"),
        ("SocialIndicator", "social_indicator", "social indicator"),
        ("DQSystem", "dq_system", "data quality system"),
        ("Project", "project", "project"), ("Result", "result", "result"),
        ("Epd", "epd", "EPD"))

    def folder_contents(self, path: str) -> Dict:
        """The folders called PATH, in every tree that has one, with the
        folders inside them, and what is still in them.

        {"folders": [{"id", "type", "path"}], deepest first,
         "inside": ["process 'x' (in path)", ...]}. openLCA keys a
        folder by KeyGen of 'type/path' in lower case, and lists folders
        by name only, so the tree is found by trying each folder name
        under each folder found."""
        from .locations import key_of
        path = path.strip().strip("/")
        known, err = self.client.rpc_call("data/get/descriptors",
                                          {"@type": "Category"})
        if err:
            return {"error": f"openLCA did not list its folders: {err}"}
        names = {}
        for d in known or []:
            names[d.get("@id")] = d.get("name") or ""
        child_names = sorted(set(names.values()))
        folders, inside = [], []
        for cls, kind, word in self._FOLDER_TYPES:
            root = key_of(f"{kind}/{path.lower()}")
            if root not in names:
                continue
            found, todo, seen = [], [(root, path)], {root}
            while todo:
                fid, fpath = todo.pop()
                found.append({"id": fid, "type": word, "path": fpath})
                for n in child_names:
                    cid = key_of(f"{kind}/{fpath.lower()}/{n.lower()}")
                    # 'Bridges' and 'bridges' are one folder: the id is
                    # of the lower-case path
                    if cid in names and cid not in seen:
                        seen.add(cid)
                        todo.append((cid, f"{fpath}/{names[cid]}"))
            folders += sorted(found, key=lambda f: -f["path"].count("/"))
            model = getattr(o, cls, None)
            if model is None:
                continue
            low = path.lower()
            try:
                for d in self.client.get_descriptors(model):
                    cat = (getattr(d, "category", "") or "").lower()
                    if cat == low or cat.startswith(low + "/"):
                        inside.append(f"{word} '{d.name}' (in "
                                      f"{getattr(d, 'category', '')})")
            except Exception:
                continue
        return {"folders": folders, "inside": inside}

    def clear_folder_plan(self, path: str) -> Dict:
        """What DELETE FOLDER ... WITH CONTENTS would delete, and what
        stops it, read once:

        {"systems", "processes", "flows": [{"id", "name", "category"}],
         "blockers": ["process 'x' (in ...) uses flow 'y'", ...],
         "others": ["source 'z' (in ...)", ...]  (kinds it does not clear),
         "globals": ["resin_mass", ...]  (global parameters the folder's
                    processes use, which no other process does),
         "read": n  (processes outside the folder that were read)}

        Each product system is read once, each process outside the
        folder (and outside the background folders, which cannot use a
        flow made later) once, not once per flow."""
        from ..background import is_background_folder
        path = path.strip().strip("/")
        low = path.lower()

        def inside(d):
            cat = (getattr(d, "category", "") or "").lower()
            return cat == low or cat.startswith(low + "/")

        def row(d):
            return {"id": d.id, "name": d.name,
                    "category": getattr(d, "category", "") or ""}

        self._cache.pop("Process", None)
        self._cache.pop("Flow", None)
        procs = self.client.get_descriptors(o.Process)
        flows = self.client.get_descriptors(o.Flow)
        mine_p = [row(d) for d in procs if inside(d)]
        mine_f = [row(d) for d in flows if inside(d)]
        p_ids = {d["id"] for d in mine_p}
        f_ids = {d["id"]: d["name"] for d in mine_f}
        blockers, systems = [], []

        # product systems: those of the folder's processes go; another
        # that holds one of them stops it. Only systems in the folder, or
        # named after one of its processes (as SYSTEM names them), are
        # read: a system elsewhere can hold one of the folder's processes
        # only through a process outside the folder that links to it,
        # and the processes outside are all read below. (The course's
        # composite system holds 1,426 processes, and reading it was
        # most of the time this took.)
        p_names = {d["name"] for d in mine_p}
        # A system is named after its process when it is made, but keeps
        # its name when the process is renamed (RENAME PROCESS): so a
        # system is skipped only when its name is that of a process
        # outside the folder, which is then its reference process. One
        # named after no process there is read: its process may be one
        # of the folder's under a new name.
        outside_names = {d.name for d in procs if not inside(d)}
        for d in self.client.get_descriptors(o.ProductSystem):
            if (not inside(d) and d.name not in p_names
                    and d.name in outside_names):
                continue
            sysm = self.client.get(o.ProductSystem, d.id)
            if sysm is None:
                continue
            ref = sysm.ref_process.id if sysm.ref_process else None
            members = {r.id for r in sysm.processes or []}
            if ref in p_ids or inside(d):
                systems.append(row(d))
            elif members & p_ids:
                used = sorted(m["name"] for m in mine_p
                              if m["id"] in members)
                where = getattr(d, "category", "") or "the top folder"
                blockers.append(f"product system '{d.name}' (in {where}) "
                                f"holds {', '.join(used[:3])}")

        # every process outside the folder that could use what is in it,
        # read once
        read, used_globals, outside_formulas = 0, set(), []
        mine_full = []
        for d in procs:
            if inside(d):
                full = self.client.get(o.Process, d.id)
                if full is not None:
                    mine_full.append(full)
                continue
            if is_background_folder(getattr(d, "category", "") or ""):
                continue
            full = self.client.get(o.Process, d.id)
            read += 1
            if full is None:
                continue
            for ex in full.exchanges or []:
                hit = None
                if ex.flow is not None and ex.flow.id in f_ids:
                    hit = f"flow '{f_ids[ex.flow.id]}'"
                elif ex.default_provider is not None \
                        and ex.default_provider.id in p_ids:
                    hit = f"process '{ex.default_provider.name}'"
                if hit:
                    blockers.append(
                        f"process '{d.name}' (in "
                        f"{getattr(d, 'category', '') or 'the top folder'})"
                        f" uses {hit}")
                    break
                if ex.amount_formula:
                    outside_formulas.append(ex.amount_formula)
            outside_formulas += [q.formula for q in full.parameters or []
                                 if q.formula]

        # flows of the folder used by impact categories (characterisation
        # factors): only elementary flows can be
        if any(getattr(d, "flow_type", None) is not None and "ELEMENTARY"
               in str(getattr(d.flow_type, "value", d.flow_type)).upper()
               for d in flows if d.id in f_ids):
            for d in self.client.get_descriptors(o.ImpactCategory):
                cat = self.client.get(o.ImpactCategory, d.id)
                for f in (cat.impact_factors or []) if cat else []:
                    if f.flow is not None and f.flow.id in f_ids:
                        blockers.append(f"impact category '{d.name}' has a "
                                        f"factor for '{f_ids[f.flow.id]}'")
                        break

        # what else is in the folder: not cleared here
        others = []
        for cls, _, word in self._FOLDER_TYPES:
            if cls in ("Process", "Flow", "ProductSystem"):
                continue
            model = getattr(o, cls, None)
            try:
                for d in self.client.get_descriptors(model) if model else []:
                    if inside(d):
                        others.append(f"{word} '{d.name}' (in "
                                      f"{getattr(d, 'category', '')})")
            except Exception:
                continue

        # global parameters the folder's processes use and no other does
        import re as _re
        names = {q.name for q in self.client.get_descriptors(o.Parameter)
                 if getattr(q, "parameter_scope", None) in (
                     None, o.ParameterScope.GLOBAL_SCOPE)}
        local = {q.name.lower() for p in mine_full
                 for q in p.parameters or []}
        mine_formulas = [x.amount_formula for p in mine_full
                         for x in p.exchanges or [] if x.amount_formula]
        mine_formulas += [q.formula for p in mine_full
                          for q in p.parameters or [] if q.formula]

        def uses(formulas, n):
            pat = _re.compile(rf"(?<![A-Za-z0-9_]){_re.escape(n)}"
                              rf"(?![A-Za-z0-9_])", _re.IGNORECASE)
            return any(pat.search(f) for f in formulas)
        globals_ = sorted(n for n in names
                          if n.lower() not in local
                          and uses(mine_formulas, n)
                          and not uses(outside_formulas, n))
        return {"systems": systems, "processes": mine_p, "flows": mine_f,
                "blockers": blockers, "others": others,
                "globals": globals_, "read": read}

    def clear_folder(self, plan: Dict) -> Dict:
        """Delete what clear_folder_plan found: the systems, then the
        processes, then the flows. The folders go after (delete_folders).
        """
        deleted = []
        for kind, cls in (("systems", o.ProductSystem),
                          ("processes", o.Process), ("flows", o.Flow)):
            for d in plan[kind]:
                ref = o.Ref(id=d["id"], name=d["name"],
                            ref_type=getattr(o.RefType, cls.__name__))
                try:
                    done = self.client.delete(ref)
                except Exception as ex:
                    done, why = None, str(ex)
                else:
                    why = "it said no"
                if done is None:
                    # gone already (deleted elsewhere meanwhile) is gone
                    try:
                        still = self.client.get(cls, d["id"])
                    except Exception:
                        still = None
                    if still is not None:
                        return {"error": f"openLCA did not delete "
                                         f"'{d['name']}' ({why}).",
                                "deleted": deleted}
                deleted.append((kind, d["name"]))
        for name in ("Process", "Flow", "ProductSystem"):
            self._cache.pop(name, None)
        return {"deleted": deleted}

    def delete_folders(self, folders: List[Dict]) -> Dict:
        """Delete the folders folder_contents found, deepest first."""
        deleted = []
        for f in folders:
            _, err = self.client.rpc_call(
                "data/delete", {"@type": "Category", "@id": f["id"]})
            if err:
                return {"error": f"openLCA did not delete the {f['type']} "
                                 f"folder '{f['path']}': {err}",
                        "deleted": deleted}
            deleted.append(f)
        self.refresh_caches() if hasattr(self, "refresh_caches") else None
        return {"deleted": deleted}

    def _same_bridge_elsewhere(self, name: str, found: List, provider_id,
                               provider_amount: float, own_amount: float,
                               flow_name: Optional[str]) -> Dict:
        """The bridge NAME in another folder: used if it takes the same
        provider with the same conversion (and, with FLOW, makes that
        flow); otherwise an error saying how to fix it."""
        def close(a, b):
            return abs((a or 0.0) - b) <= 1e-9 * max(1.0, abs(b))

        reasons = []
        for d in found:
            proc = self.client.get(o.Process, d.id)
            if proc is None:
                continue
            own = next((x for x in proc.exchanges or []
                        if x.is_quantitative_reference), None)
            others = [x for x in proc.exchanges or []
                      if not x.is_quantitative_reference]
            linked = (others[0].default_provider
                      if len(others) == 1 else None)
            where = getattr(d, "category", "") or "the top folder"
            if len(others) != 1:
                reasons.append(f"in {where}, with {len(others)} inputs")
                continue
            if provider_id and (linked is None or linked.id != provider_id):
                reasons.append(f"in {where}, linked to "
                               f"'{linked.name if linked else 'nothing'}'")
                continue
            if not (close(others[0].amount, provider_amount)
                    and close(own.amount if own else 1.0, own_amount)):
                reasons.append(
                    f"in {where}, with another conversion "
                    f"({own.amount if own else 1:g} of the bridge per "
                    f"{others[0].amount:g} of the provider)")
                continue
            if flow_name and own is not None and own.flow is not None \
                    and own.flow.name != flow_name:
                reasons.append(f"in {where}, making the flow "
                               f"'{own.flow.name}'")
                continue
            return {
                "flow_id": own.flow.id if own and own.flow else None,
                "flow_name": own.flow.name if own and own.flow else name,
                "process_id": d.id, "process_name": d.name,
                "category": getattr(d, "category", "") or "",
                "already_existed": True, "elsewhere": True,
            }
        parts = [x.strip() for x in name.split("|")]
        short, unit = ((parts[1], parts[2]) if len(parts) >= 3
                       else (name, "unit"))
        return {"rule": "BR-05", "error": (
            f"There is already a {name} "
            + "; and one ".join(reasons) + ". Two bridges with one name "
            f"can't be told apart where they are used."),
            "hint": f'Give this bridge another name, such as BRIDGE '
                    f'"My {short.lower()}", {unit}.'}

    def _flow_made_by_others(self, name: str) -> Dict:
        """An error if processes already make a flow called NAME, which a
        new bridge of that name would otherwise share without saying so;
        {} if none do."""
        flows = [f for f in self._get_descriptors(o.Flow) if f.name == name]
        makers = []
        for f in flows:
            makers += self.providers_of(f.id)
        if not makers:
            return {}
        folders = sorted({getattr(d, "category", "") or ""
                          for d in self._get_descriptors(o.Process)
                          if d.name in makers})
        listed = (", ".join(makers[:-1]) + " and " + makers[-1]
                  if len(makers) > 1 else makers[0])
        return {"rule": "BR-05", "error": (
            f"The flow {name} is already made by {listed}"
            + (f" ({'; '.join(f for f in folders if f)})"
               if any(folders) else "") + "."),
            "hint": f'Give this bridge another name, or add FLOW "{name}" '
                    f'to the block to share the flow on purpose.'}

    def _shared_bridge_flow(self, flow_name: str, unit_name: str,
                            category: str, flow_type: str) -> Dict:
        """The flow FLOW "name" names in a BRIDGE block, if one has that
        name: {"flow_id"}; {} if there is none, so it is made; or an
        error when the flow cannot be measured in the bridge's unit, or
        is of another kind, or more than one has the name."""
        want = {"product": "PRODUCT_FLOW", "waste": "WASTE_FLOW"}[flow_type]
        same = [f for f in self._get_descriptors(o.Flow)
                if f.name == flow_name]
        if not same:
            return {}
        if len(same) > 1:
            here = [f for f in same if category and in_folder(
                getattr(f, "category", "") or "", category)]
            if len(here) != 1:
                return {"rule": "NM-02",
                        "error": f"{len(same)} flows are called "
                                 f"'{flow_name}', so FLOW cannot tell which "
                                 f"one the bridges share.",
                        "hint": "Give the shared flow a name of its own."}
            same = here
        flow = same[0]
        have = getattr(flow, "flow_type", None)
        have = str(getattr(have, "value", have) or "").upper()
        if have and have != want:
            return {"error": f"'{flow_name}' is a "
                             f"{have.replace('_FLOW', '').lower()} flow, and "
                             f"this bridge makes a "
                             f"{want.replace('_FLOW', '').lower()} flow."}
        _, unit, _ = self._exchange_unit(flow.id, unit_name)
        if unit is None:
            full = self.client.get(o.Flow, flow.id)
            units = []
            for fp in (full.flow_properties or []) if full else []:
                prop = (self.client.get(o.FlowProperty, fp.flow_property.id)
                        if fp.flow_property else None)
                group = (self.client.get(o.UnitGroup, prop.unit_group.id)
                         if prop and prop.unit_group else None)
                units += [u.name for u in (group.units or [])] \
                    if group else []
            return {"rule": "BR-04", "error": (
                f"The flow '{flow_name}' has no unit {unit_name}: its units "
                f"are {', '.join(units[:12]) or 'none'}"
                + (", ..." if len(units) > 12 else "") + "."),
                "hint": "Make the bridge in one of the flow's units, or "
                        "name another FLOW."}
        return {"flow_id": flow.id, "flow_name": flow.name,
                "already_existed": True}

    def providers_of(self, flow_id: str) -> List[str]:
        """The names of the processes that make a flow."""
        try:
            return sorted({tf.provider.name for tf in
                           self.client.get_providers(
                               o.Ref(id=flow_id, ref_type=o.RefType.Flow))
                           if tf.provider is not None and tf.provider.name})
        except Exception:
            return []

    def set_bridge_conversion(self, process_id: str, unit_name: str,
                              provider_amount: float, provider_unit: str,
                              provider_formula: Optional[str] = None,
                              own_amount: float = 1.0,
                              own_formula: Optional[str] = None,
                              parameters: Optional[List[Dict]] = None
                              ) -> Dict:
        """Set the conversion of a bridge that exists: the amounts of its
        two exchanges and its parameters. {"changed": bool} or an
        error."""
        proc = self.client.get(o.Process, process_id)
        if proc is None:
            return {"error": f"Process {process_id} not found."}
        qref = next((x for x in proc.exchanges or []
                     if x.is_quantitative_reference), None)
        others = [x for x in proc.exchanges or []
                  if not x.is_quantitative_reference]
        if qref is None or len(others) != 1:
            return {"error": "The bridge does not have one input from one "
                             "provider, so its conversion cannot be set "
                             "here.",
                    "hint": "EDIT PROCESS changes a bridge with several "
                            "providers."}
        bg = others[0]
        bg_fp, bg_unit, _ = self._exchange_unit(bg.flow.id, provider_unit)
        if bg_unit is None:
            return {"error": f"The provider's flow '{bg.flow.name}' has no "
                             f"unit {provider_unit}."}
        own_fp, own_unit, _ = self._exchange_unit(qref.flow.id, unit_name)

        def same(x, amount, formula, unit):
            return (abs((x.amount or 0.0) - amount) <= 1e-12 * max(
                        1.0, abs(amount))
                    and (x.amount_formula or None) == (formula or None)
                    and (unit is None or x.unit is None
                         or x.unit.id == unit.id))

        new_params = self._process_parameters(parameters or [])
        old_params = {(q.name, q.formula or None, q.value)
                      for q in proc.parameters or []}
        if same(qref, own_amount, own_formula, own_unit) \
                and same(bg, provider_amount, provider_formula, bg_unit) \
                and old_params == {(q.name, q.formula or None, q.value)
                                   for q in new_params}:
            return {"changed": False}
        qref.amount, qref.amount_formula = float(own_amount), own_formula
        bg.amount, bg.amount_formula = float(provider_amount), \
            provider_formula
        bg.unit = bg_unit
        if bg_fp is not None:
            bg.flow_property = bg_fp
        if own_unit is not None:
            qref.unit = own_unit
        keep = {q.name.lower(): q for q in proc.parameters or []}
        for q in new_params:
            if q.name.lower() in keep:
                q.id = keep[q.name.lower()].id
        proc.parameters = new_params or None
        self.client.put(proc)
        self._cache.pop("Process", None)
        return {"changed": True}

    def _find_location(self, location: str):
        """(descriptor, error) for a location given by code, name or
        UUID (engine/locations.py). Nothing found is an error, not a
        silent blank."""
        from .locations import find
        return find(list(self.client.get_descriptors(o.Location)), location)

    def create_process(self, name: str, category: str,
                       exchanges: List[Dict],
                       parameters: Optional[List[Dict]] = None,
                       description: str = "",
                       location: Optional[str] = None,
                       flow_schema: Optional[str] = None,
                       process_schema: Optional[str] = None,
                       _build_only: bool = False) -> Dict:
        """
        Create a process, or return the existing one if a process
        with the same name and category already exists.

        If the process exists, returns its ID with already_existed=True
        so the assistant can use edit_process to modify it.

        _build_only is for the engine itself (process_block_differences):
        the process is put together and returned as {"process": ...}
        without looking for an existing one and without saving it.
        """
        try:
            # B01: Reject empty or whitespace-only process names
            if not name or not name.strip():
                return {"error": "Process name cannot be empty or whitespace-only."}

            # V01: Reject path traversal in category
            cat_err = _validate_category(category)
            if cat_err:
                return {"error": cat_err}

            # W04: Length limits on name and category
            if len(name) > 250:
                return {
                    "error": f"Process name is {len(name)} characters "
                             f"(max 250). Use a shorter name.",
                }
            if category and category.count("/") > 6:
                return {
                    "error": f"Category has {category.count('/') + 1} "
                             f"levels (max 7). Use a shallower path.",
                }

            # B02: Require at least one exchange
            if not exchanges:
                return {
                    "error": "At least one exchange is required. "
                             "Include a quantitative reference (is_qref=True) "
                             "as the process output.",
                }

            # B04: Exactly one quantitative reference
            qref_count = sum(1 for ex in exchanges if ex.get("is_qref"))
            if qref_count == 0:
                return {
                    "error": "No quantitative reference found. Exactly one "
                             "exchange must have is_qref=True.",
                }
            if qref_count > 1:
                return {
                    "error": f"Found {qref_count} quantitative references "
                             f"but exactly one is required. Mark only the "
                             f"main output exchange with is_qref=True.",
                }

            # V02: Validate parameter names
            if parameters:
                for i, pd in enumerate(parameters):
                    param_err = _validate_param_name(pd.get("name", ""), i)
                    if param_err:
                        return {"error": param_err}
                    if pd.get("formula"):
                        formula_err = _validate_formula(pd["formula"], i)
                        if formula_err:
                            return {"error": formula_err.replace(
                                "Exchange", "Parameter", 1)}
                    elif "value" not in pd:
                        return {"error": f"Parameter {i}: give either a "
                                         f"value or a formula."}

            # V03: Reject negative or zero amounts on quantitative
            # references (zero cannot be scaled), and amounts that are
            # not finite anywhere
            for i, ex_def in enumerate(exchanges):
                if ex_def.get("formula") or "amount" not in ex_def:
                    continue
                try:
                    amt = float(ex_def.get("amount", 0.0))
                except (ValueError, TypeError):
                    continue  # caught later in B06
                if not math.isfinite(amt):
                    return {"error": f"Exchange {i}: the amount ({amt}) is "
                                     f"not a finite number."}
                if ex_def.get("is_qref") and amt <= 0:
                    word = "negative" if amt < 0 else "zero"
                    return {"rule": "QR-01",
                        "error": f"Exchange {i}: quantitative reference "
                                 f"amount ({amt:g}) cannot be {word}. "
                                 f"Use a positive value."
                    }

            # Pre-flight: check if this process already exists
            existing = [] if _build_only else self._get_descriptors(o.Process)
            for p in existing:
                p_cat = getattr(p, "category", "") or ""
                if p.name == name and in_folder(p_cat, category):
                    return {
                        "process_id": p.id,
                        "process_name": p.name,
                        "category": p_cat,
                        "already_existed": True,
                        "hint": (
                            "Process already exists. Use edit_process to "
                            "add exchanges or parameters, or use a different name."
                        ),
                    }

            # Validate all flow_ids and provider_ids exist in this database
            flow_lookup: Dict[str, Any] = {}
            for i, ex_def in enumerate(exchanges):
                fid = ex_def.get("flow_id")
                if fid:
                    flow_check = self.client.get(o.Flow, fid)
                    if not flow_check:
                        return {
                            "error": f"Exchange {i}: flow_id '{fid}' not found in connected database. "
                                     f"Check that the ID is from this database, not a previous session.",
                        }
                    flow_lookup[fid] = flow_check
                pid = ex_def.get("provider_id")
                if pid:
                    prov_check = self.client.get(o.Process, pid)
                    if not prov_check:
                        return {
                            "error": f"Exchange {i}: provider_id '{pid}' not found in connected database.",
                        }

            p = o.Process()
            p.id = str(uuid.uuid4())
            p.name = name
            p.category = category
            p.process_type = o.ProcessType.UNIT_PROCESS
            if description:
                p.description = description

            # Set location if provided
            if location:
                loc_ref, loc_err = self._find_location(location)
                if loc_err:
                    return {"error": loc_err}
                if loc_ref:
                    p.location = o.Ref(
                        id=loc_ref.id, name=loc_ref.name,
                        ref_type=o.RefType.Location,
                    )

            # B05/B06/B11: Pre-validate exchange definitions
            exchange_warnings = []
            for i, ex_def in enumerate(exchanges):
                # B05: the unit must belong to one of the flow's
                # properties, or openLCA would silently swap it
                fp_ref, u_ref, u_err = self._exchange_unit(
                    ex_def["flow_id"], ex_def.get("unit", "kg"))
                if u_err:
                    return {"error": f"Exchange {i}: {u_err}"}
                ex_def["_flow_property"], ex_def["_unit"] = fp_ref, u_ref

                # B06: Warn on extreme amounts
                formula_check = ex_def.get("formula")
                if not formula_check:
                    try:
                        amt = float(ex_def.get("amount", 0.0))
                        if abs(amt) > 1e15:
                            exchange_warnings.append(
                                f"Exchange {i}: amount {amt:.2e} is "
                                f"extremely large (>1e15). Verify this "
                                f"is intentional."
                            )
                    except (ValueError, TypeError):
                        return {
                            "error": f"Exchange {i}: amount "
                                     f"'{ex_def.get('amount')}' is not "
                                     f"a valid number.",
                        }

                # B11/V04: Formula validation
                if formula_check:
                    formula_err = _validate_formula(formula_check, i)
                    if formula_err:
                        return {"error": formula_err}
                    # Warn on very long formulas
                    if len(formula_check) > 500:
                        exchange_warnings.append(
                            f"Exchange {i}: formula is {len(formula_check)} "
                            f"chars long. openLCA may truncate or reject it."
                        )

            # Build exchanges. Every exchange is fully parametrised:
            # a bare amount becomes a process-scoped parameter named
            # NN_processname__flowname_unit (Below280 convention), and
            # the exchange references it via amount_formula. An
            # exchange that already carries an explicit formula is
            # left as-is, since it's already parametrised by design
            # (it may reference shared or global parameters).
            used_param_names = {pd["name"] for pd in (parameters or [])}
            auto_param_objects = []
            exchange_objects = []
            for i, ex_def in enumerate(exchanges, start=1):
                x = o.Exchange()
                x.internal_id = i
                fid = ex_def["flow_id"]
                flow_name = ex_def.get("flow_name") or getattr(
                    flow_lookup.get(fid), "name", "") or ""
                x.flow = o.Ref(
                    id=fid,
                    name=flow_name,
                    ref_type=o.RefType.Flow,
                )

                # Unit and the flow property it belongs to (checked above)
                unit_name = ex_def.get("unit", "kg")
                x.flow_property = ex_def.pop("_flow_property")
                x.unit = ex_def.pop("_unit")

                # Amount: an explicit formula is respected as-is;
                # a bare amount is auto-parametrised.
                formula = ex_def.get("formula")
                if formula:
                    x.amount = float(ex_def.get("amount", 0.0))
                    x.amount_formula = formula
                else:
                    amount = float(ex_def.get("amount", 0.0))
                    param_name = self._make_param_name(
                        i - 1, name, flow_name, unit_name, used_param_names)
                    auto_param = o.Parameter()
                    auto_param.id = str(uuid.uuid4())
                    auto_param.name = param_name
                    auto_param.value = amount
                    auto_param.parameter_scope = o.ParameterScope.PROCESS_SCOPE
                    auto_param.is_input_parameter = True
                    auto_param_objects.append(auto_param)

                    x.amount = 0.0
                    x.amount_formula = param_name

                x.is_input = ex_def.get("is_input", True)
                x.is_quantitative_reference = ex_def.get("is_qref", False)
                x.is_avoided_product = False

                # Provider
                prov_id = ex_def.get("provider_id")
                if prov_id:
                    x.default_provider = o.Ref(
                        id=prov_id, ref_type=o.RefType.Process,
                    )

                # Comment/description
                comment = ex_def.get("comment") or ex_def.get("description")
                if comment:
                    x.description = comment

                exchange_objects.append(x)

            p.last_internal_id = len(exchange_objects)
            p.exchanges = exchange_objects

            # Set quantitative reference
            qref = next((x for x in exchange_objects
                         if x.is_quantitative_reference), None)
            if qref:
                p.quantitative_reference = qref

            # Build parameters: explicitly-provided ones plus the
            # auto-generated ones from bare-amount exchanges above.
            param_objects = list(auto_param_objects)
            if parameters:
                param_objects += self._process_parameters(parameters)
            if param_objects:
                p.parameters = param_objects

            # Set DQ systems (flow schema / process schema) if provided
            dq_info = {}
            flow_dq_ref = (self._resolve_dq_system(flow_schema)
                           if flow_schema else None)
            if flow_schema and not flow_dq_ref and any(
                    e.get("dq_entry") for e in exchanges):
                return {"error": f"Data quality system '{flow_schema}' not "
                                 f"found, and the exchanges carry pedigree "
                                 f"scores that need it."}
            dq_err = self._check_dq_entries(exchanges, flow_dq_ref)
            if dq_err:
                return {"error": dq_err}
            for x, ex_def in zip(exchange_objects, exchanges):
                if ex_def.get("dq_entry"):
                    x.dq_entry = ex_def["dq_entry"]
            if flow_schema:
                dq_ref = flow_dq_ref
                if dq_ref:
                    p.exchange_dq_system = dq_ref
                    dq_info["flow_schema"] = dq_ref.name
                else:
                    dq_info["flow_schema_warning"] = (
                        f"DQ system '{flow_schema}' not found, skipped."
                    )
            if process_schema:
                dq_ref = self._resolve_dq_system(process_schema)
                if dq_ref:
                    p.dq_system = dq_ref
                    dq_info["process_schema"] = dq_ref.name
                else:
                    dq_info["process_schema_warning"] = (
                        f"DQ system '{process_schema}' not found, skipped."
                    )

            if _build_only:
                return {"process": p}
            ref = self.client.put(p)

            # Clear process cache so create_system can find it
            self._cache.pop("Process", None)
            result = {
                "process_id": ref.id,
                "process_name": ref.name,
                "category": category,
                "exchange_count": len(exchange_objects),
                "parameter_count": len(param_objects),
                "auto_parametrised": len(auto_param_objects),
            }
            result.update(dq_info)
            if exchange_warnings:
                result["warnings"] = exchange_warnings
            return result

        except Exception as ex:
            return {"error": str(ex)}

    def edit_process(self, process_id: str,
                     add_exchanges: Optional[List[Dict]] = None,
                     update_exchanges: Optional[List[Dict]] = None,
                     remove_exchanges: Optional[List[str]] = None,
                     add_parameters: Optional[List[Dict]] = None,
                     update_parameters: Optional[Dict[str, float]] = None,
                     description: Optional[str] = None,
                     category: Optional[str] = None,
                     location: Optional[str] = None) -> Dict:
        """
        Edit an existing process in place.

        update_exchanges now supports provider_id in addition to
        amount, formula, and unit.
        """
        # V01: Reject path traversal in category
        if category is not None:
            cat_err = _validate_category(category)
            if cat_err:
                return {"error": cat_err}

        # V02: Validate parameter names on add_parameters
        if add_parameters:
            for i, pd in enumerate(add_parameters):
                param_err = _validate_param_name(pd.get("name", ""), i)
                if param_err:
                    return {"error": param_err}

        # V04: Validate formulas on update_exchanges
        if update_exchanges:
            for i, upd in enumerate(update_exchanges):
                formula = upd.get("formula")
                if formula:
                    formula_err = _validate_formula(formula, i)
                    if formula_err:
                        return {"error": formula_err}

        # V04: Validate formulas on add_exchanges
        if add_exchanges:
            for i, ex_def in enumerate(add_exchanges):
                formula = ex_def.get("formula")
                if formula:
                    formula_err = _validate_formula(formula, i)
                    if formula_err:
                        return {"error": formula_err}

        try:
            process = self.client.get(o.Process, process_id)
            if process is not None:
                dq_err = self._check_dq_entries(
                    add_exchanges, getattr(process, "exchange_dq_system", None))
                if not dq_err and update_exchanges:
                    dq_err = self._check_dq_entries(
                        update_exchanges,
                        getattr(process, "exchange_dq_system", None))
                if dq_err:
                    return {"error": dq_err}
            if not process:
                return {"error": f"Process not found: {process_id}"}

            changes = []
            added_ids = []

            # Update description
            if description is not None:
                # the data quality ratings stay with the process
                process.description = ratings_block.carry(
                    process.description, description)
                changes.append("description updated")

            # Update category
            if category is not None:
                process.category = category
                changes.append(f"category set to '{category}'")

            # Update location
            if location is not None:
                loc_ref, loc_err = self._find_location(location)
                if loc_err:
                    return {"error": loc_err}
                if loc_ref:
                    process.location = o.Ref(
                        id=loc_ref.id, name=loc_ref.name,
                        ref_type=o.RefType.Location,
                    )
                    changes.append(f"location set to '{loc_ref.name}'")

            # Remove exchanges by flow_id. An entry may also be a dict
            # {"flow_id": ..., "internal_id": n}, which removes only that
            # one exchange when a flow appears more than once.
            single = [r for r in (remove_exchanges or []) if isinstance(r, dict)]
            remove_exchanges = [r for r in (remove_exchanges or [])
                                if not isinstance(r, dict)] or (
                                    None if not single else [])
            if single and process.exchanges:
                wanted = {(r.get("flow_id"), r.get("internal_id")) for r in single}
                kept, removed_one = [], 0
                for ex in process.exchanges:
                    key = (ex.flow.id if ex.flow else None,
                           getattr(ex, "internal_id", None))
                    if key in wanted:
                        wanted.discard(key)
                        removed_one += 1
                    else:
                        kept.append(ex)
                process.exchanges = kept
                if removed_one:
                    changes.append(f"{removed_one} exchange(s) removed")
                if wanted:
                    changes.append(
                        f"WARNING: {len(wanted)} exchange(s) to remove were "
                        f"not found in the process.")

            if remove_exchanges and process.exchanges:
                remove_set = set(remove_exchanges)
                # B09: Track which flow_ids were actually found
                found_ids = {
                    ex.flow.id for ex in process.exchanges
                    if ex.flow and ex.flow.id in remove_set
                }
                not_found = remove_set - found_ids
                before = len(process.exchanges)
                process.exchanges = [
                    ex for ex in process.exchanges
                    if not (ex.flow and ex.flow.id in remove_set)
                ]
                removed = before - len(process.exchanges)
                if removed:
                    changes.append(f"{removed} exchange(s) removed")
                if not_found:
                    changes.append(
                        f"WARNING: {len(not_found)} flow_id(s) not "
                        f"found in process exchanges: "
                        f"{', '.join(sorted(not_found)[:5])}"
                    )
            elif remove_exchanges and not process.exchanges:
                changes.append(
                    "WARNING: remove_exchanges specified but process "
                    "has no exchanges."
                )

            # Update existing exchanges (match by flow_id)
            if update_exchanges and process.exchanges:
                for upd in update_exchanges:
                    target_fid = upd.get("flow_id")
                    if not target_fid:
                        continue
                    matched = False
                    target_internal = upd.get("internal_id")
                    for ex in process.exchanges:
                        if (target_internal is not None and
                                getattr(ex, "internal_id", None) != target_internal):
                            continue
                        if ex.flow and ex.flow.id == target_fid:
                            matched = True
                            if "formula" in upd and upd["formula"]:
                                # the formula, with the value it has now
                                ex.amount = float(upd.get("amount", 0.0))
                                ex.amount_formula = upd["formula"]
                                changes.append(
                                    f"exchange '{ex.flow.name}' formula set to '{upd['formula']}'")
                            elif "amount" in upd:
                                # an amount made into a parameter when the
                                # process was built keeps its parameter:
                                # the parameter gets the new value, so a
                                # scenario or sensitivity on it still works
                                own = next((
                                    q for q in process.parameters or []
                                    if q.name == (ex.amount_formula or "")
                                    and q.is_input_parameter
                                    and re.match(r"^p\d{2}_", q.name or "")),
                                    None)
                                ex.amount = float(upd["amount"])
                                if own is not None:
                                    own.value = float(upd["amount"])
                                    changes.append(
                                        f"exchange '{ex.flow.name}' amount "
                                        f"set to {upd['amount']} (parameter "
                                        f"{own.name})")
                                else:
                                    ex.amount_formula = None
                                    changes.append(
                                        f"exchange '{ex.flow.name}' amount set to {upd['amount']}")
                            if "unit" in upd:
                                fp_ref, u_ref, u_err = self._exchange_unit(
                                    ex.flow.id, upd["unit"])
                                if u_err:
                                    return {"error": u_err}   # nothing written yet
                                ex.flow_property, ex.unit = fp_ref, u_ref
                                changes.append(
                                    f"exchange '{ex.flow.name}' unit set to '{upd['unit']}'")
                            if upd.get("dq_entry"):
                                ex.dq_entry = upd["dq_entry"]
                                changes.append(
                                    f"exchange '{ex.flow.name}' pedigree set to {upd['dq_entry']}")
                            if upd.get("comment"):
                                ex.description = upd["comment"]
                                changes.append(
                                    f"exchange '{ex.flow.name}' comment updated")
                            if "provider_id" in upd:
                                ex.default_provider = o.Ref(
                                    id=upd["provider_id"],
                                    ref_type=o.RefType.Process,
                                )
                                changes.append(
                                    f"exchange '{ex.flow.name}' provider updated")
                            break
                    # B09: Warn if the flow_id wasn't found
                    if not matched:
                        changes.append(
                            f"WARNING: update_exchanges flow_id "
                            f"'{target_fid}' not found in process."
                        )

            # Update existing parameter values
            if update_parameters and process.parameters:
                found_params = set()
                for param in process.parameters:
                    if param.name in update_parameters:
                        old_val = param.value
                        param.value = float(update_parameters[param.name])
                        found_params.add(param.name)
                        changes.append(
                            f"parameter '{param.name}': {old_val} -> {param.value}")
                # B09: Report parameters that weren't found
                not_found_params = set(update_parameters.keys()) - found_params
                if not_found_params:
                    changes.append(
                        f"WARNING: parameter(s) not found in process: "
                        f"{', '.join(sorted(not_found_params)[:10])}"
                    )
            elif update_parameters and not process.parameters:
                changes.append(
                    "WARNING: update_parameters specified but process "
                    "has no parameters."
                )

            # Add new parameters
            if add_parameters:
                if not process.parameters:
                    process.parameters = []
                for pd in add_parameters:
                    param = o.Parameter()
                    param.id = str(uuid.uuid4())
                    param.name = pd["name"]
                    param.value = float(pd.get("value", 0.0))
                    param.parameter_scope = o.ParameterScope.PROCESS_SCOPE
                    param.is_input_parameter = True
                    param.description = pd.get("description", "")
                    process.parameters.append(param)
                    changes.append(f"parameter '{pd['name']}' added")

            # Add new exchanges. Bare amounts are auto-parametrised in
            # the same NN_processname__flowname_unit convention used by
            # create_process; an explicit formula is left as-is.
            if add_exchanges:
                if not process.exchanges:
                    process.exchanges = []
                if not process.parameters:
                    process.parameters = []

                # Find the next internal_id
                max_id = process.last_internal_id or 0
                if process.exchanges:
                    existing_ids = [
                        getattr(x, "internal_id", 0) or 0
                        for x in process.exchanges
                    ]
                    if existing_ids:
                        max_id = max(max_id, max(existing_ids))

                used_param_names = {p.name for p in process.parameters}
                next_param_index = len(process.parameters)

                for ex_def in add_exchanges:
                    max_id += 1
                    x = o.Exchange()
                    x.internal_id = max_id
                    fid = ex_def["flow_id"]
                    flow_name = ex_def.get("flow_name", "")
                    if not flow_name:
                        flow_check = self.client.get(o.Flow, fid)
                        flow_name = getattr(flow_check, "name", "") or ""
                    x.flow = o.Ref(
                        id=fid,
                        name=flow_name,
                        ref_type=o.RefType.Flow,
                    )

                    unit_name = ex_def.get("unit", "kg")
                    fp_ref, u_ref, u_err = self._exchange_unit(fid, unit_name)
                    if u_err:
                        return {"error": f"'{flow_name}': {u_err}"}   # nothing written yet
                    x.flow_property, x.unit = fp_ref, u_ref

                    formula = ex_def.get("formula")
                    if formula:
                        x.amount = float(ex_def.get("amount", 0.0))
                        x.amount_formula = formula
                    else:
                        amount = float(ex_def.get("amount", 0.0))
                        param_name = self._make_param_name(
                            next_param_index, process.name, flow_name,
                            unit_name, used_param_names)
                        next_param_index += 1
                        auto_param = o.Parameter()
                        auto_param.id = str(uuid.uuid4())
                        auto_param.name = param_name
                        auto_param.value = amount
                        auto_param.parameter_scope = o.ParameterScope.PROCESS_SCOPE
                        auto_param.is_input_parameter = True
                        process.parameters.append(auto_param)
                        changes.append(f"parameter '{param_name}' added")

                        x.amount = 0.0
                        x.amount_formula = param_name

                    x.is_input = ex_def.get("is_input", True)
                    x.is_quantitative_reference = ex_def.get("is_qref", False)
                    x.is_avoided_product = False

                    prov_id = ex_def.get("provider_id")
                    if prov_id:
                        x.default_provider = o.Ref(
                            id=prov_id, ref_type=o.RefType.Process,
                        )

                    comment = ex_def.get("comment") or ex_def.get("description")
                    if comment:
                        x.description = comment
                    if ex_def.get("dq_entry"):
                        x.dq_entry = ex_def["dq_entry"]

                    process.exchanges.append(x)
                    added_ids.append(max_id)
                    changes.append(f"exchange '{flow_name}' added")

                process.last_internal_id = max_id

            # Save
            self.client.put(process)
            self._cache.pop("Process", None)

            return {
                "process_id": process.id,
                "process_name": process.name,
                "changes": changes,
                "added_internal_ids": added_ids,
                "exchange_count": len(process.exchanges) if process.exchanges else 0,
                "parameter_count": len(process.parameters) if process.parameters else 0,
            }

        except Exception as ex:
            return {"error": str(ex)}

    def edit_flow(self, flow_id: str, operations: List[Dict]) -> Dict:
        """
        Add or update a flow's properties, or change its reference
        property. Properties are never removed here: openLCA's IPC has
        no usage query, and removing a property that exchanges use
        breaks them, so removal is left to openLCA's flow editor.

        operations, applied in order:
          {"op": "add" | "update", "property": "Mass",
           "amount": 2400, "unit": "kg", "per_unit": "m3"}
              meaning 1 m3 = 2400 kg. Either unit may belong to the named
              property; the other must belong to a property already on
              the flow. Written either way round, it means the same.
          {"op": "reference", "property": "Mass"}
              make Mass the reference; every factor is rescaled so all
              exchanges keep their meaning.

        Conversion factors follow openLCA: the amount of each property
        per one reference unit of the reference property (which is 1).
        """
        try:
            flow = self.client.get(o.Flow, flow_id)
            if flow is None:
                return {"error": f"Flow not found: {flow_id}"}
            factors = list(flow.flow_properties or [])
            changes = []
            groups = {}

            def prop_ref(name_or_id):
                descs = self._get_descriptors(o.FlowProperty)
                hit = [d for d in descs if d.id == name_or_id]
                if not hit:
                    hit = [d for d in descs
                           if (d.name or "").lower() == str(name_or_id).lower()]
                if not hit:
                    return None, (f"Flow property '{name_or_id}' not found. "
                                  f"Available include: " + ", ".join(
                                      sorted({d.name for d in descs})[:15]))
                if len(hit) > 1:
                    return None, f"'{name_or_id}' matches {len(hit)} flow properties"
                return hit[0], None

            def units_of(prop_id):
                if prop_id not in groups:
                    fp = self.client.get(o.FlowProperty, prop_id)
                    ug = (self.client.get(o.UnitGroup, fp.unit_group.id)
                          if fp and fp.unit_group else None)
                    groups[prop_id] = {u.name: (u.conversion_factor or 1.0)
                                       for u in (ug.units if ug else []) or []}
                return groups[prop_id]

            def factor_of(prop_id):
                for f in factors:
                    if f.flow_property and f.flow_property.id == prop_id:
                        return f
                return None

            def label(pid):
                f = factor_of(pid)
                return f.flow_property.name if f and f.flow_property else pid

            for i, op in enumerate(operations or []):
                kind = op.get("op")
                desc, err = prop_ref(op.get("property", ""))
                if err:
                    return {"error": f"Operation {i}: {err}"}
                existing = factor_of(desc.id)

                if kind == "reference":
                    if existing is None:
                        return {"error": f"Operation {i}: '{desc.name}' is not a "
                                         f"property of '{flow.name}'. Add it first."}
                    if existing.is_ref_flow_property:
                        changes.append(f"'{desc.name}' is already the reference")
                        continue
                    base = existing.conversion_factor
                    if not base:
                        return {"error": f"Operation {i}: '{desc.name}' has a zero "
                                         f"conversion factor"}
                    for f in factors:
                        f.conversion_factor = (f.conversion_factor or 0.0) / base
                        f.is_ref_flow_property = False
                    existing.conversion_factor = 1.0
                    existing.is_ref_flow_property = True
                    changes.append(f"reference property set to '{desc.name}' "
                                   f"(all factors rescaled)")
                    continue

                if kind not in ("add", "update"):
                    return {"error": f"Operation {i}: unknown op '{kind}'"}
                try:
                    amount = float(op["amount"])
                except (KeyError, TypeError, ValueError):
                    return {"error": f"Operation {i}: amount must be a number"}
                if amount <= 0:
                    return {"error": f"Operation {i}: amount must be positive"}
                u1, u2 = op.get("unit", ""), op.get("per_unit", "")

                # Relation: 1 u2 (property X) = amount u1 (property Y).
                # One of X, Y is the named property A; the other is B,
                # a property already on the flow.
                a_units = units_of(desc.id)
                others = [f for f in factors if f.flow_property
                          and f.flow_property.id != desc.id]

                def owner(unit):
                    return [f for f in others if unit in units_of(f.flow_property.id)]

                if u1 in a_units and owner(u2):
                    a_is_y, b = True, owner(u2)[0]
                elif u2 in a_units and owner(u1):
                    a_is_y, b = False, owner(u1)[0]
                else:
                    have = ", ".join(sorted(label(f.flow_property.id) for f in others)) or "none"
                    return {"error": (
                        f"Operation {i}: one of '{u1}' and '{u2}' must be a unit "
                        f"of '{desc.name}' and the other a unit of a property "
                        f"already on '{flow.name}' (others on it: {have}).")}
                b_units = units_of(b.flow_property.id)
                cf1 = (a_units if a_is_y else b_units)[u1]
                cf2 = (b_units if a_is_y else a_units)[u2]
                ratio = amount * cf1 / cf2          # f_Y / f_X
                f_b = b.conversion_factor or 0.0

                if kind == "add":
                    new_f = ratio * f_b if a_is_y else f_b / ratio
                    if existing is not None:
                        same = (existing.conversion_factor and abs(
                            existing.conversion_factor - new_f)
                            <= 1e-9 * max(abs(new_f), 1e-300))
                        if same or existing.is_ref_flow_property and abs(
                                (ratio * f_b if a_is_y else f_b / ratio) - 1.0) < 1e-9:
                            changes.append(f"'{desc.name}' already present with "
                                           f"this conversion, unchanged")
                            continue
                        return {"error": (
                            f"Operation {i}: '{desc.name}' is already a property "
                            f"of '{flow.name}' with a different conversion. Use "
                            f"UPDATE PROPERTY to change it.")}
                    factors.append(o.FlowPropertyFactor(
                        flow_property=o.Ref(id=desc.id, name=desc.name,
                                            ref_type=o.RefType.FlowProperty),
                        conversion_factor=new_f, is_ref_flow_property=False))
                    changes.append(f"'{desc.name}' added: 1 {u2} = {amount:g} {u1} "
                                   f"(factor {new_f:.6g})")
                else:
                    if existing is None:
                        return {"error": f"Operation {i}: '{desc.name}' is not a "
                                         f"property of '{flow.name}'. Use ADD."}
                    if existing.is_ref_flow_property:
                        # The reference stays at 1, so move the other one
                        if b.is_ref_flow_property:
                            return {"error": f"Operation {i}: both units belong "
                                             f"to the reference property"}
                        b.conversion_factor = 1.0 / ratio if a_is_y else ratio
                        changes.append(f"'{label(b.flow_property.id)}' factor set to "
                                       f"{b.conversion_factor:.6g} (1 {u2} = {amount:g} {u1})")
                    else:
                        existing.conversion_factor = ratio * f_b if a_is_y else f_b / ratio
                        changes.append(f"'{desc.name}' factor set to "
                                       f"{existing.conversion_factor:.6g} "
                                       f"(1 {u2} = {amount:g} {u1})")

            flow.flow_properties = factors
            self.client.put(flow)
            self._cache.pop("Flow", None)
            return {"flow_id": flow_id, "flow_name": flow.name,
                    "category": getattr(flow, "category", "") or "",
                    "changes": changes,
                    "properties": [{"name": f.flow_property.name,
                                    "factor": f.conversion_factor,
                                    "reference": bool(f.is_ref_flow_property)}
                                   for f in factors if f.flow_property]}
        except Exception as ex:
            return {"error": str(ex)}

    def set_process_tags(self, process_id: str, tags: Dict[str, Any],
                         prefix: str = "",
                         documentation: Optional[Dict[str, str]] = None) -> Dict:
        """Set 'prefix:key=value' tags on a process, replacing any tag
        with the same prefix and key. A value of None removes the tag.
        Tags the call does not name are left alone.

        The data quality ratings (keys rating_geography, rating_technology,
        rating_time and their _reason) are not written as tags: openLCA
        keeps 255 characters of tags for a process, which three reasons
        overrun. They go in a marked block at the end of the process
        description, where openLCA shows them, and get_process_tags
        reads them back under the same keys.

        documentation, if given, sets fields of openLCA's process
        documentation: valid_from, valid_until (dates, YYYY-MM-DD),
        time_description, data_collection_description,
        technology_description, geography_description."""
        allowed_docs = ("valid_from", "valid_until", "time_description",
                        "data_collection_description",
                        "technology_description", "geography_description")
        try:
            process = self.client.get(o.Process, process_id)
            if not process:
                return {"error": f"Process not found: {process_id}"}
            tags = dict(tags)
            rated = {k: tags.pop(k) for k in list(tags)
                     if k in ratings_block.KEYS}
            if rated:
                process.description = ratings_block.write(
                    process.description, rated)
            lead = f"{prefix}:" if prefix else ""
            kept = []
            for tag in process.tags or []:
                key = tag[len(lead):].partition("=")[0] if tag.startswith(lead) else None
                if key is not None and (key in tags
                                        or key in ratings_block.KEYS):
                    continue
                kept.append(tag)
            for key, value in tags.items():
                if value is None:
                    continue
                text = str(value).replace("\n", " ").replace(",", ";").strip()
                kept.append(f"{lead}{key}={text}")
            length = len(",".join(kept))
            if length > TAGS_LIMIT:
                longest = max(kept, key=len)
                return {"error": (
                    f"The declarations on '{process.name}' come to {length} "
                    f"characters, and openLCA keeps no more than "
                    f"{TAGS_LIMIT} for a process. Nothing was saved. "
                    f"Shorten the text after SOURCE, PROVIDER or REASON "
                    f"(the longest is '{longest[:60]}').")}
            process.tags = kept
            if documentation:
                doc = process.process_documentation or o.ProcessDocumentation()
                for field_name, value in documentation.items():
                    if field_name not in allowed_docs:
                        return {"error": f"Unknown documentation field "
                                         f"'{field_name}'. Use: "
                                         f"{', '.join(allowed_docs)}"}
                    setattr(doc, field_name, value)
                process.process_documentation = doc
            self.client.put(process)
            return {"process_id": process.id, "process_name": process.name,
                    "tags": sorted(kept)}
        except Exception as ex:
            return {"error": str(ex)}

    def set_switched_provider(self, process_id: str, provider_id: str,
                              parameter: str) -> Dict:
        """Give a bridge a second provider that a global parameter
        switches to.

        The bridge's existing input keeps its provider and gets the
        amount formula "1 - parameter"; a second input, from
        provider_id, gets the formula "parameter". With the parameter
        at 0 (its value in the database) the bridge behaves as before;
        a calculation that redefines it to 1 draws on the second
        provider instead. Doing it twice changes nothing."""
        try:
            process = self.client.get(o.Process, process_id)
            if not process:
                return {"error": f"Process not found: {process_id}"}
            second = self.client.get(o.Process, provider_id)
            if not second:
                return {"error": f"Process not found: {provider_id}"}
            linked = [ex for ex in process.exchanges or []
                      if not getattr(ex, "is_quantitative_reference", False)
                      and getattr(ex, "default_provider", None) is not None]
            if any(ex.default_provider.id == provider_id
                   and ex.amount_formula == parameter for ex in linked):
                return {"process_id": process.id, "already_set": True}
            if len(linked) != 1:
                return {"error": f"'{process.name}' has {len(linked)} linked "
                                 f"inputs; a second provider can only be "
                                 f"added to a bridge with one."}
            first = linked[0]
            flow_ref = None
            for ex in second.exchanges or []:
                if getattr(ex, "is_quantitative_reference", False) and ex.flow:
                    flow_ref = o.Ref(id=ex.flow.id, name=ex.flow.name,
                                     ref_type=o.RefType.Flow)
                    break
            if flow_ref is None:
                return {"error": f"'{second.name}' has no reference flow."}
            # the second provider must be measurable in the bridge's unit
            fp = getattr(first, "flow_property", None)
            if fp is None:
                fp = self._get_fp_ref(getattr(first.unit, "name", "") or "")
            flow2 = self.client.get(o.Flow, flow_ref.id)
            if fp is not None and flow2 is not None and not any(
                    f.flow_property and f.flow_property.id == fp.id
                    for f in flow2.flow_properties or []):
                return {"rule": "BR-04", "error": (
                    f"'{second.name}' gives '{flow2.name}', which openLCA "
                    f"cannot measure in {getattr(first.unit, 'name', '?')}, "
                    f"the bridge's unit; 1 of one would be taken as 1 of "
                    f"the other.")}
            made = self.create_global_parameter(
                parameter, value=0.0,
                description="Switch used by olcaBASIC: 0 for the main "
                            "provider of a bridge, 1 for its second one.")
            if "error" in made:
                return made
            first.amount_formula = f"1 - {parameter}"
            first.amount = 1.0
            extra = o.Exchange()
            extra.flow = flow_ref
            extra.amount = 0.0
            extra.amount_formula = parameter
            extra.unit = first.unit
            if fp is not None:
                extra.flow_property = o.Ref(id=fp.id, name=fp.name,
                                            ref_type=o.RefType.FlowProperty)
            extra.is_input = first.is_input
            extra.is_quantitative_reference = False
            extra.is_avoided_product = False
            extra.default_provider = o.Ref(id=provider_id,
                                           ref_type=o.RefType.Process)
            process.last_internal_id = (process.last_internal_id or
                                        len(process.exchanges)) + 1
            extra.internal_id = process.last_internal_id
            process.exchanges.append(extra)
            self.client.put(process)
            self._cache.pop("Process", None)
            return {"process_id": process.id, "provider_id": provider_id,
                    "parameter": parameter}
        except Exception as ex:
            return {"error": str(ex)}

    def move_entity(self, entity_type: str, entity_id: str,
                    category: str) -> Dict:
        """
        Move a process, flow or product system to another folder.

        entity_type: 'process', 'flow', or 'product_system'
        category: the folder path to move it to

        Only the folder changes. Exchanges, links and parameters that
        point at the entity do so by UUID and are unaffected.
        """
        type_map = {
            "process": o.Process,
            "flow": o.Flow,
            "product_system": o.ProductSystem,
        }
        olca_type = type_map.get(entity_type)
        if not olca_type:
            return {
                "error": f"Unknown entity type: {entity_type}. "
                         f"Use: {', '.join(type_map.keys())}",
            }
        cat_err = _validate_category(category)
        if cat_err:
            return {"error": cat_err}
        if category and category.count("/") > 6:
            return {"error": f"Category has {category.count('/') + 1} "
                             f"levels (max 7). Use a shallower path."}
        try:
            entity = self.client.get(olca_type, entity_id)
            if not entity:
                return {"error": f"{entity_type} not found: {entity_id}"}
            previous = getattr(entity, "category", "") or ""
            entity.category = category
            self.client.put(entity)
            self._cache.pop(olca_type.__name__, None)
            return {
                "moved": True,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "name": getattr(entity, "name", entity_id),
                "from": previous,
                "to": category,
            }
        except Exception as ex:
            return {"error": str(ex)}

    def delete_entity(self, entity_type: str, entity_id: str,
                      usage_checked: bool = False,
                      prefer_categories=None) -> Dict:
        """
        Delete a process, flow, or product system from the database.

        entity_type: 'process', 'flow', or 'product_system'
        entity_id: UUID of the entity to delete
        """
        type_map = {
            "process": o.Process,
            "flow": o.Flow,
            "product_system": o.ProductSystem,
        }
        olca_type = type_map.get(entity_type)
        if not olca_type:
            return {
                "error": f"Unknown entity type: {entity_type}. "
                         f"Use: {', '.join(type_map.keys())}",
            }

        try:
            # Verify it exists first
            entity = self.client.get(olca_type, entity_id)
            if not entity:
                return {"error": f"{entity_type} not found: {entity_id}"}

            name = getattr(entity, "name", entity_id)

            # openLCA deletes a flow even while exchanges or
            # characterisation factors still point at it, which leaves
            # those processes and methods broken. Refuse instead.
            if entity_type == "flow" and not usage_checked:
                # One use is enough to refuse, so stop at the first
                from ..background import is_background_folder
                own_flow = self._is_own_entity(o.Flow, entity_id)
                usage = self.find_flow_usage(
                    entity_id, max_hits=1,
                    prefer_categories=prefer_categories,
                    skip_background=own_flow)
                if "error" in usage:
                    return usage
                if (not usage["in_use"] and usage["processes_checked"]
                        < usage["processes_total"]):
                    return {"rule": "DB-04", "error": (
                        f"Only {usage['processes_checked']} of "
                        f"{usage['processes_total']} processes could be "
                        f"checked for uses of flow '{name}', so it was "
                        f"not deleted.")}
                if usage["in_use"]:
                    where = usage["used_by_processes"] + [
                        f"{c} (impact category)"
                        for c in usage["used_in_impact_categories"]
                    ] + list(usage.get("used_elsewhere", []))
                    more = "" if usage["complete"] else " (and possibly others)"
                    return {"rule": "DB-03", "error": (
                        f"Flow '{name}' is still used by "
                        f"{', '.join(where)}{more}. Remove it from those "
                        f"first; deleting it now would leave them broken."),
                        "in_use": True}

            self.client.delete(entity)

            # Clear relevant cache
            cache_key = olca_type.__name__
            self._cache.pop(cache_key, None)

            return {
                "deleted": True,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "name": name,
            }
        except Exception as ex:
            return {"error": str(ex)}

    # ── product system creation ─────────────────────────────

    def create_product_system(self, process_ref: str,
                              linking: str = "prefer_defaults",
                              target_amount: Optional[float] = None,
                              target_unit: Optional[str] = None,
                              target_flow_property: Optional[str] = None,
                              category: Optional[str] = None,
                              prefer: Optional[str] = None,
                              cutoff: Optional[float] = None,
                              system_name: Optional[str] = None) -> Dict:
        """
        Create a product system from a process.

        system_name: the system's name, when it is not the process's
        (MAKE SYSTEM ... IF EXISTS RENAME).

        linking options:
          'prefer_defaults' - use default providers where set (recommended)
          'only_defaults'   - only link where default providers exist
                              ('only_link_providers' is the same thing,
                              in the words of openLCA's dialogue)
          'ignore_defaults' - ignore default providers; openLCA picks a
                              provider for every input itself

        prefer: 'unit' (default) or 'system': which kind of process
        openLCA takes when several can supply an input and no default
        provider decides. cutoff: leave out supply chains whose
        contribution to the product is below this fraction.

        Optional: set target_amount, target_unit (e.g. 'm3', 'kg'),
        target_flow_property (e.g. 'Volume', 'Mass'), and category
        after creation. Same pattern as EB_full_products.py.
        """
        # V01: Reject path traversal in category
        if category:
            cat_err = _validate_category(category)
            if cat_err:
                return {"error": cat_err}

        process = self._resolve_process(process_ref)
        if not process:
            return {"error": f"Process not found: {process_ref}"}

        # BUG-06: Pre-flight duplicate check
        # A system "exists already" when it was built from this very
        # process. A system of the same name built from another process
        # (two products with the same module names, say) is a different
        # system: reusing it would calculate the wrong model.
        wanted = system_name or process.name
        existing = self._get_descriptors(o.ProductSystem)
        for ps in existing:
            ps_cat = getattr(ps, "category", "") or ""
            if ps.name != wanted:
                continue
            full = self.client.get(o.ProductSystem, ps.id)
            ref = full.ref_process if full is not None else None
            if ref is not None and ref.id != process.id:
                if category and ps_cat.strip("/") != category.strip("/"):
                    continue        # the same name in another folder
                return {
                    "error": (
                        f"A product system called '{ps.name}' exists "
                        f"already, built from another process of that name"
                        + (f" (in folder '{ps_cat}')" if ps_cat else "")
                        + ". A system takes the name of its process, so "
                          "the two cannot be told apart by name."),
                    "hint": "Rename one of the two processes, or give the "
                            "new system its own folder: MAKE SYSTEM "
                            "\"process\" ... FOLDER \"path\" ... END "
                            "SYSTEM.",
                }
            return {
                "system_id": ps.id,
                "system_name": ps.name,
                "category": ps_cat,
                "already_existed": True,
                "hint": (
                    "Product system already exists for this process. "
                    "Use list_systems or validate_system to inspect it, "
                    "or delete_entity to remove it before recreating."
                ),
            }

        # B07: Validate target_amount if provided
        if target_amount is not None:
            if target_amount <= 0:
                return {"rule": "SY-01", 
                    "error": f"target_amount must be positive, got "
                             f"{target_amount}. Use a positive value "
                             f"representing the functional unit quantity.",
                }
            if abs(target_amount) > 1e15:
                return {
                    "error": f"target_amount {target_amount:.2e} is "
                             f"unreasonably large (>1e15).",
                }

        # B07: Validate target_unit if provided
        if target_unit:
            unit_check = self._get_unit_ref(target_unit)
            if not unit_check:
                return {
                    "error": f"target_unit '{target_unit}' not found "
                             f"in this database.",
                }

        # B03: Verify the source process has a quantitative reference
        # before attempting system creation; without one, openLCA
        # returns a NoneType error.
        try:
            source_proc = self.client.get(o.Process, process.id)
            if source_proc:
                has_qref = False
                if source_proc.exchanges:
                    for ex in source_proc.exchanges:
                        if getattr(ex, "is_quantitative_reference", False):
                            has_qref = True
                            break
                if not has_qref:
                    return {
                        "error": (
                            f"Process '{process.name}' has no quantitative "
                            f"reference exchange. A product system requires "
                            f"the source process to have exactly one output "
                            f"exchange marked as quantitative reference "
                            f"(is_qref=True). Edit the process first."
                        ),
                    }
        except Exception:
            pass  # proceed and let openLCA report the error if any

        # Set up linking config
        modes = {"prefer_defaults": o.ProviderLinking.PREFER_DEFAULTS,
                 "only_defaults": o.ProviderLinking.ONLY_DEFAULTS,
                 "only_link_providers": o.ProviderLinking.ONLY_DEFAULTS,
                 "ignore_defaults": o.ProviderLinking.IGNORE_DEFAULTS}
        provider = modes.get((linking or "prefer_defaults").lower())
        if provider is None:
            return {"error": f"Unknown linking option '{linking}'. Use "
                             f"prefer_defaults, only_defaults or "
                             f"ignore_defaults."}
        if prefer is not None and prefer.lower() not in ("unit", "system"):
            return {"error": f"prefer must be 'unit' or 'system', not "
                             f"'{prefer}'."}
        if cutoff is not None and not 0 <= cutoff < 1:
            return {"error": f"cutoff must be a fraction from 0 to below 1 "
                             f"(got {cutoff})."}

        config = o.LinkingConfig(
            prefer_unit_processes=(prefer or "unit").lower() == "unit",
            provider_linking=provider,
        )
        if cutoff:
            config.cutoff = float(cutoff)

        # The target unit must belong to a property of the reference
        # flow, or openLCA would swap it for another unit. Checked before
        # the system is made, so a wrong unit leaves no system behind
        # (0.6.4: it left one)
        target_fp_ref = target_u_ref = None
        if target_unit:
            full = self.client.get(o.Process, process.id)
            qref = next((ex for ex in ((full.exchanges if full else None) or [])
                         if getattr(ex, "is_quantitative_reference", False)
                         and ex.flow), None)
            if qref is None:
                return {"error": "the process has no reference flow "
                                 "to apply target_unit to"}
            target_fp_ref, target_u_ref, u_err = self._exchange_unit(
                qref.flow.id, target_unit)
            if u_err:
                return {"error": f"target_unit: {u_err}"}

        system_id = None
        warnings = []

        # BUG-02: Serialise product system creation to prevent
        # concurrent IPC crashes in openLCA
        with self._system_lock:
            try:
                system_ref = self.client.create_product_system(process, config)
                system_id = system_ref.id

                # Always read back the system for post-creation fixes
                system = self.client.get(o.ProductSystem, system_ref.id)

                # openLCA adds the location to a system's name ("... -
                # US"); the system keeps its process's name, the name the
                # program uses for it and the one it is found by
                if wanted and system.name != wanted:
                    system.name = wanted

                # BUG-01: Default target_amount to qref amount when IPC
                # returns 0 (the IPC default). Read the source process to
                # find its quantitative reference amount.
                current_amount = getattr(system, "target_amount", 0) or 0
                if target_amount is not None:
                    system.target_amount = target_amount
                elif current_amount == 0:
                    qref_amount = 1.0  # safe fallback
                    try:
                        source_proc = self.client.get(o.Process, process.id)
                        if source_proc and source_proc.exchanges:
                            for ex in source_proc.exchanges:
                                if getattr(ex, "is_quantitative_reference", False):
                                    qref_amount = ex.amount or 1.0
                                    break
                    except Exception:
                        pass
                    system.target_amount = qref_amount
                    warnings.append(
                        f"target_amount was 0 after creation; "
                        f"defaulted to quantitative reference amount "
                        f"({qref_amount})"
                    )

                if category:
                    system.category = category

                # Say how the system was linked, so that later checks
                # know which providers it was meant to pick
                from .soundness import LINKING_TAG
                system.tags = [t for t in (system.tags or [])
                               if not t.startswith(LINKING_TAG)] + [
                    f"{LINKING_TAG}{(linking or 'prefer_defaults').lower()}"]

                if target_flow_property:
                    self._ensure_unit_cache()
                    fp = self._fp_lookup.get(target_flow_property)
                    if fp:
                        system.target_flow_property = o.Ref(
                            id=fp.id, name=fp.name,
                            ref_type=o.RefType.FlowProperty,
                        )

                if target_unit:
                    system.target_unit = target_u_ref
                    if not target_flow_property:
                        system.target_flow_property = target_fp_ref

                self.client.put(system)

                # Read back the system to report which providers were linked
                linked_system = self.client.get(o.ProductSystem, system_ref.id)
                links = self._extract_links(linked_system)

                # B08: Warn about self-referencing links
                root_id = process.id
                self_links = [
                    lnk for lnk in links
                    if lnk.get("provider_id") == root_id
                    and lnk.get("receiving_process_id") == root_id
                ]
                if self_links:
                    warnings.append(
                        f"Detected {len(self_links)} self-referencing "
                        f"link(s) where the root process is both "
                        f"provider and receiver. This creates a "
                        f"circular dependency that may cause "
                        f"calculation errors."
                    )

                # BUG-03: Warn when only_defaults links zero providers
                if not links and linking == "only_defaults":
                    warnings.append(
                        "No providers were linked. 'only_defaults' links "
                        "only processes with a default provider set. Try "
                        "'prefer_defaults' to auto-link all exchanges."
                    )

                result = {
                    "system_id": system_ref.id,
                    "system_name": system.name,
                    "source_process": process.name,
                    "linking": linking,
                    "linked_providers": links,
                    "target_amount": system.target_amount,
                }
                if target_unit:
                    result["target_unit"] = target_unit
                if target_flow_property:
                    result["target_flow_property"] = target_flow_property
                if warnings:
                    result["warnings"] = warnings
                return result

            except Exception as e:
                # BUG-04/05: If the system was created but post-processing
                # failed, still return the system_id so it isn't orphaned
                if system_id:
                    return {
                        "error": str(e),
                        "system_id": system_id,
                        "partial": True,
                        "hint": (
                            "Product system was created but post-processing "
                            "failed (possibly a timeout on a large database). "
                            "The system exists in openLCA and can be inspected "
                            "with validate_system or get_system_links."
                        ),
                    }
                return {"error": str(e)}
            finally:
                # BUG-07: Always invalidate the ProductSystem cache after
                # a creation attempt. Previously this was only inside the
                # try block's success path, so a timeout that still created
                # the system on the Java side left the cache stale — the
                # next call's duplicate check wouldn't see it and would
                # create another copy.
                self._cache.pop("ProductSystem", None)
