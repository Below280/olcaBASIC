"""
COPY, RENAME and IMPORT (0.5.1).

COPY reads an entity (data/get) and writes it again (data/put) with a
new UUID and a new name. RENAME writes the same entity, same UUID, with
a new name. IMPORT reads openLCA JSON-LD (one .json file, or a .zip as
openLCA exports it) and writes each object with data/put.

The interpreter decides where a copy goes and refuses background data;
the engine only reads and writes.
"""

import json
import os
import re
import uuid
import zipfile
from typing import Any, Dict, List, Optional, Tuple

import olca_schema as o

from .entities import ENTITY_TYPES, OWN_TAG, _plural
from .fields import _Refused
from .validators import validate_category as _validate_category
from ..background import is_background_folder

# The order IMPORT writes in, so that what a thing points at is there
# first. Unit groups and flow properties point at each other: unit
# groups are written again at the end, with their default property.
IMPORT_ORDER = (
    o.Actor, o.Source, o.Currency, o.Location, o.UnitGroup, o.FlowProperty,
    o.DQSystem, o.Flow, o.SocialIndicator, o.Parameter, o.Process,
    o.ImpactCategory, o.ImpactMethod, o.ProductSystem, o.Project, o.Result,
    o.Epd)
_BY_NAME = {cls.__name__: cls for cls in IMPORT_ORDER}
# the folders of an openLCA JSON-LD zip
_FOLDERS = {
    "actors": o.Actor, "sources": o.Source, "currencies": o.Currency,
    "locations": o.Location, "unit_groups": o.UnitGroup,
    "flow_properties": o.FlowProperty, "dq_systems": o.DQSystem,
    "flows": o.Flow, "social_indicators": o.SocialIndicator,
    "parameters": o.Parameter, "processes": o.Process,
    "lcia_categories": o.ImpactCategory, "lcia_methods": o.ImpactMethod,
    "product_systems": o.ProductSystem, "projects": o.Project,
    "results": o.Result, "epds": o.Epd,
}
# what changes on every save, and is not a difference between two copies
_STAMPS = ("version", "lastChange")


def _new_ids(d: Dict, key: str) -> None:
    """New UUIDs for the objects a copy owns (a process's parameters, a
    unit group's units): two entities cannot share them."""
    for item in d.get(key) or []:
        if isinstance(item, dict) and "@id" in item:
            item["@id"] = str(uuid.uuid4())


def _same(a: Dict, b: Dict) -> bool:
    a = {k: v for k, v in a.items() if k not in _STAMPS}
    b = {k: v for k, v in b.items() if k not in _STAMPS}
    return a == b


class CopyingMixin:

    def _names_taken(self, word: str, name: str) -> List[str]:
        cls = self._entity_class(word)
        return [d.id for d in self._get_descriptors(cls) if d.name == name]

    def copy_entity(self, word: str, ref: str, new_name: str,
                    folder: Optional[str]) -> Dict:
        """A copy of an entity with a new UUID and name, in `folder`
        (or the folder of the original when folder is None). A copied
        impact method gets copies of its categories, so that editing
        the copy leaves the original alone; a copied method or category
        is tagged as olcaBASIC's own."""
        try:
            if not new_name or not new_name.strip():
                return {"error": "The name of the copy cannot be empty."}
            if folder:
                err = _validate_category(folder)
                if err:
                    return {"error": err}
            entity, err = self._get_one(word, ref)
            if err:
                return err
            label = ENTITY_TYPES[word][1]
            if self._names_taken(word, new_name):
                return {"error": f"A {label} called '{new_name}' exists "
                                 f"already.",
                        "hint": "Give the copy a name of its own."}
            cls = type(entity)
            d = entity.to_dict()
            for key in _STAMPS:
                d.pop(key, None)
            d["@id"] = str(uuid.uuid4())
            d["name"] = new_name
            if folder is not None:
                d["category"] = folder
            target = folder if folder is not None else (d.get("category")
                                                        or "")
            if word == "UNITS":
                _new_ids(d, "units")
            if word in ("PROCESS", "CATEGORY"):
                _new_ids(d, "parameters")
            categories = 0
            if word in ("METHOD", "CATEGORY"):
                tags = list(d.get("tags") or [])
                if OWN_TAG not in tags:
                    d["tags"] = tags + [OWN_TAG]
            if word == "METHOD":
                categories = self._copy_categories(d, target)
            copy = cls.from_dict(d)
            self.client.put(copy)
            self._cache.pop(cls.__name__, None)
            if word in ("UNITS", "PROPERTY"):
                self._unit_cache_built = False
            out = {"copied": True, "type": word, "label": label,
                   "from": entity.name, "from_id": entity.id,
                   "id": copy.id, "name": new_name, "folder": target}
            if categories:
                out["categories"] = categories
            if word == "PROCESS":
                product = next(
                    (x.flow.name for x in entity.exchanges or []
                     if x.is_quantitative_reference and x.flow), "")
                out["product"] = product
            return out
        except _Refused as e:
            return {"error": e.message, "hint": e.hint}
        except Exception as ex:
            return {"error": str(ex)}

    def _copy_categories(self, method: Dict, folder: str) -> int:
        """Copy each category of a method dict, point the method (and
        its normalisation and weighting sets) at the copies. Returns
        how many were copied."""
        new_ids = {}
        refs = []
        for r in method.get("impactCategories") or []:
            cat = self.client.get(o.ImpactCategory, r["@id"])
            if cat is None:
                refs.append(r)
                continue
            c = cat.to_dict()
            for key in _STAMPS:
                c.pop(key, None)
            c["@id"] = new_ids[r["@id"]] = str(uuid.uuid4())
            c["category"] = folder
            tags = list(c.get("tags") or [])
            if OWN_TAG not in tags:
                c["tags"] = tags + [OWN_TAG]
            _new_ids(c, "parameters")
            self.client.put(o.ImpactCategory.from_dict(c))
            refs.append(dict(r, **{"@id": c["@id"]}))
        method["impactCategories"] = refs
        for nw in method.get("nwSets") or []:
            nw["@id"] = str(uuid.uuid4())
            for f in nw.get("factors") or []:
                cat = f.get("impactCategory") or {}
                if cat.get("@id") in new_ids:
                    cat["@id"] = new_ids[cat["@id"]]
        self._cache.pop("ImpactCategory", None)
        return len(new_ids)

    def rename_entity(self, word: str, ref: str, new_name: str) -> Dict:
        """The same entity, same UUID, with a new name."""
        try:
            if not new_name or not new_name.strip():
                return {"error": "The new name cannot be empty."}
            entity, err = self._get_one(word, ref)
            if err:
                return err
            label = ENTITY_TYPES[word][1]
            if new_name == entity.name:
                return {"error": f"The {label} is called '{new_name}' "
                                 f"already."}
            if [i for i in self._names_taken(word, new_name)
                    if i != entity.id]:
                return {"error": f"A {label} called '{new_name}' exists "
                                 f"already.",
                        "hint": "Two of the same name can only be told "
                                "apart by UUID: choose another name."}
            rewritten = []
            if word == "PARAMETER":
                users = self._formula_users(entity)
                # as openLCA does: the formulas that name it follow it
                for e, d, _ in users:
                    _rename_in(d, entity.name, new_name)
                    self.client.put(type(e).from_dict(d))
                    self._cache.pop(type(e).__name__, None)
                    rewritten.append(f"{e.name} ({type(e).__name__})")
            old = entity.name
            entity.name = new_name
            self.client.put(entity)
            self._cache.pop(type(entity).__name__, None)
            out = {"renamed": True, "type": word, "label": label,
                   "id": entity.id, "from": old, "name": new_name,
                   "folder": getattr(entity, "category", "") or ""}
            if rewritten:
                out["formulas_in"] = rewritten
            if word == "PROCESS":
                out["product"] = next(
                    (x.flow.name for x in entity.exchanges or []
                     if x.is_quantitative_reference and x.flow), "")
            return out
        except _Refused as e:
            return {"error": e.message, "hint": e.hint}
        except Exception as ex:
            return {"error": str(ex)}

    def _formula_users(self, param) -> List[Tuple[Any, Dict, str]]:
        """[(entity, its JSON, its folder)] for every entity whose
        formulas or parameter redefinitions name a global parameter.
        A process or category with a parameter of its own of that name
        is left out: its formulas mean its own. Background processes are
        not read: there are thousands, reading them all takes many
        minutes, and olcaBASIC does not change them."""
        pattern = _name_pattern(param.name)
        low = param.name.lower()
        found = []

        def check(e):
            if e is None or e.id == param.id:
                return
            d = e.to_dict()
            own = [q for q in d.get("parameters") or []
                   if isinstance(q, dict) and "parameterScope" in q
                   and (q.get("name") or "").lower() == low]
            if own:
                return
            if _names(d, pattern, low):
                found.append((e, d, d.get("category") or ""))

        url = getattr(self.client, "url", None)
        import threading
        local = threading.local()

        def get_process(desc):
            client = self.client
            if url is not None:
                if not hasattr(local, "c"):
                    from .ipc_client import Client
                    local.c = Client(url)
                client = local.c
            return client.get(o.Process, desc.id)

        descs = [d for d in self.client.get_descriptors(o.Process)
                 if not is_background_folder(getattr(d, "category", "")
                                             or "")]
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8 if url else 1) as pool:
            for proc in pool.map(get_process, descs):
                check(proc)
        # impact categories: only those of methods olcaBASIC made (a
        # licensed method's categories hold thousands of factors each,
        # and are not the model's to change)
        own_cats = set()
        for m in self.client.get_all(o.ImpactMethod):
            if OWN_TAG in (m.tags or []):
                own_cats.update(c.id for c in m.impact_categories or [])
        for cid in own_cats:
            check(self.client.get(o.ImpactCategory, cid))
        for cls in (o.ProductSystem, o.Project):
            for d in self.client.get_descriptors(cls):
                if not is_background_folder(getattr(d, "category", "")
                                            or ""):
                    check(self.client.get(cls, d.id))
        for e in self.client.get_all(o.Parameter):
            check(e)
        return found

    # ── IMPORT ───────────────────────────────────────────────

    @staticmethod
    def read_json_ld(path: str) -> Tuple[List[Tuple[Any, Dict]], List[str]]:
        """[(class, dict)] from a .json file (one object or a list) or a
        JSON-LD .zip, and the names of entries that were skipped."""
        objects, skipped = [], []

        def add(d, where, folder_cls=None):
            if not isinstance(d, dict):
                skipped.append(where)
                return
            cls = _BY_NAME.get(d.get("@type", "")) or folder_cls
            if cls is None or not d.get("@id"):
                skipped.append(where)
                return
            objects.append((cls, d))

        if path.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                for info in z.infolist():
                    name = info.filename
                    if info.is_dir() or not name.lower().endswith(".json"):
                        continue
                    top = name.split("/")[0]
                    if "/" not in name:
                        # olca-schema.json and the like: not data
                        continue
                    folder_cls = _FOLDERS.get(top)
                    if folder_cls is None:
                        skipped.append(name)
                        continue
                    try:
                        d = json.loads(z.read(info).decode("utf-8-sig"))
                    except ValueError:
                        skipped.append(name)
                        continue
                    add(d, name, folder_cls)
        else:
            with open(path, encoding="utf-8-sig") as f:
                data = json.load(f)
            for i, d in enumerate(data if isinstance(data, list) else [data]):
                add(d, f"item {i + 1}")
        return objects, skipped

    def import_plan(self, objects: List[Tuple[Any, Dict]]) -> Dict:
        """What IMPORT would do: new objects, objects that are there
        and the same, and objects that are there and differ."""
        new, same, differ = [], [], []
        for cls, d in objects:
            have = self.client.get(cls, d["@id"])
            if have is None:
                new.append((cls, d))
            elif _same(have.to_dict(), cls.from_dict(d).to_dict()):
                same.append((cls, d, have))
            else:
                differ.append((cls, d, have))
        return {"new": new, "same": same, "differ": differ}

    def import_objects(self, objects: List[Tuple[Any, Dict]]) -> Dict:
        """data/put each object, in IMPORT_ORDER."""
        order = {cls: i for i, cls in enumerate(IMPORT_ORDER)}
        objects = sorted(objects, key=lambda p: order[p[0]])
        counts: Dict[str, int] = {}
        try:
            for cls, d in objects:
                self.client.put(cls.from_dict(d))
                counts[cls.__name__] = counts.get(cls.__name__, 0) + 1
            # unit groups again, now that their default property is there
            for cls, d in objects:
                if cls is o.UnitGroup and d.get("defaultFlowProperty"):
                    self.client.put(cls.from_dict(d))
        except Exception as ex:
            return {"error": f"openLCA refused an object: {ex}",
                    "written": counts}
        for cls in counts:
            self._cache.pop(cls, None)
        self._unit_cache_built = False
        return {"imported": True, "written": counts}


def _name_pattern(name: str):
    """A parameter's name as a whole word in a formula. openLCA does
    not tell parameter names apart by case."""
    return re.compile(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])",
                      re.IGNORECASE)


_FORMULA_KEYS = ("formula", "amountFormula", "costFormula")


def _redefs(d: Dict):
    """The parameter redefinitions in an entity's JSON: a product
    system's parameter sets, a project's variants, anything's
    parameterRedefs."""
    for key, value in d.items():
        if key == "parameterRedefs" and isinstance(value, list):
            yield from (r for r in value if isinstance(r, dict))
        elif key == "parameterSets" and isinstance(value, list):
            for ps in value:
                if isinstance(ps, dict):
                    yield from (r for r in ps.get("parameters") or []
                                if isinstance(r, dict))
        elif isinstance(value, dict):
            yield from _redefs(value)
        elif isinstance(value, list):
            for v in value:
                if isinstance(v, dict):
                    yield from _redefs(v)


def _formulas(d, out):
    """(dict, key) for each formula in an entity's JSON."""
    if isinstance(d, dict):
        for key, value in d.items():
            if key in _FORMULA_KEYS and isinstance(value, str):
                out.append((d, key))
            else:
                _formulas(value, out)
    elif isinstance(d, list):
        for v in d:
            _formulas(v, out)
    return out


def _global_redef(r: Dict, low: str) -> bool:
    return (r.get("name") or "").lower() == low and not r.get("context")


def _names(d: Dict, pattern, low: str) -> bool:
    return (any(pattern.search(holder[key])
                for holder, key in _formulas(d, []))
            or any(_global_redef(r, low) for r in _redefs(d)))


def _rename_in(d: Dict, old: str, new: str) -> None:
    """Rename a global parameter in an entity's formulas and in its
    redefinitions of it, in place."""
    pattern = _name_pattern(old)
    for holder, key in _formulas(d, []):
        holder[key] = pattern.sub(new, holder[key])
    for r in _redefs(d):
        if _global_redef(r, old.lower()):
            r["name"] = new


def type_label(cls) -> str:
    """'Process' -> 'process', for the messages."""
    for cls2, label in ENTITY_TYPES.values():
        if cls2 is cls:
            return label
    return cls.__name__


def plural(cls, n: int) -> str:
    label = type_label(cls)
    return f"{n} {label if n == 1 else _plural(label)}"
