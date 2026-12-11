"""
Every entity type, in the language: the generic FIND, SHOW, DELETE,
MOVE, EXPORT, COPY, RENAME and IMPORT, the MAKE and EDIT blocks, methods, projects, stored
results and SHUTDOWN SERVER.

Part of olcabasic.interpreter.Interpreter.
"""

import json
import os
import zipfile
from typing import Dict, List, Optional

from .ast_nodes import StringLiteral
from .background import REFUSAL_HINT as BACKGROUND_HINT, is_background_folder
from .engine.copying import IMPORT_ORDER, plural
from .errors import BasicError
from .formatting import (
    format_dq_systems,
    format_entities, format_entity, format_project_results, format_table,
)

FOREIGN_BACKUP = (
    "Methods from ecoinvent or openLCA Nexus are licensed and shared by "
    "every model in the database; a change cannot be undone without a "
    "backup. Back the database up first (in openLCA: right-click the "
    "database, Backup).")
FOREIGN_NEEDS_A_PERSON = (
    "Changing a method that olcaBASIC did not make needs a person at the "
    "olcaBASIC terminal to answer YES; it cannot be done through a "
    "Session or the MCP. COPY METHOD \"name\" AS \"new name\" makes a "
    "copy of your own, which EDIT METHOD changes freely.")


def _json_category(d: Dict) -> str:
    """The folder of a JSON-LD object: a path (openLCA 2) or a Category
    reference (openLCA 1.x)."""
    cat = d.get("category") or ""
    if isinstance(cat, dict):
        cat = cat.get("name") or ""
    return str(cat)


class EntitiesInterpMixin:

    # ── helpers ──────────────────────────────────────────────

    def _engine_fail(self, result: Dict, line: int):
        """Raise the error an engine call returned, at the line it
        names when it names one."""
        where = result.get("where")
        at = where if isinstance(where, int) and where else line
        raise BasicError(result["error"], at, hint=result.get("hint") or "",
                         rule=result.get("rule", ""))

    def _text(self, expr) -> Optional[str]:
        return None if expr is None else self._eval_str(expr)

    def _refuse_flow_map(self, stmt):
        if stmt.entity_type == "FLOW MAP":
            raise BasicError(
                "olcaBASIC cannot reach flow maps: openLCA's IPC server "
                "has no method for them, and they are not stored as "
                "entities of the database.", stmt.line,
                hint="Flow maps are made and used in openLCA's import "
                     "dialogues.")

    def _build_folder(self, given, line: int) -> str:
        """The folder a new entity goes into: the one on the line, or
        the process folder (said once)."""
        if given is not None:
            folder = self._eval_str(given)
            self._refuse_background_folder(folder, "FOLDER", line)
            return folder
        folder = self.runtime.process_folder
        if folder:
            self._default("FOLDER", folder)
        return folder or ""

    # ── FIND ─────────────────────────────────────────────────

    def _exec_entity_find(self, stmt):
        self._require_bridge(stmt.line)
        self._refuse_flow_map(stmt)
        term = self._text(stmt.term) or ""
        folder = self._text(stmt.folder)
        top = self._top(stmt.top, stmt.line)
        if stmt.entity_type == "PARAMETER" and folder is None:
            return self._find_parameters(term, top, stmt)
        result = self.bridge.find_entities(stmt.entity_type, term, folder,
                                           top or 200)
        self._emit("find_entities", result)
        if "error" in result:
            self._engine_fail(result, stmt.line)
        rows = result.get("entities") or []
        self._keep_list(stmt.entity_type, rows, stmt.line)
        self.out.write(format_entities(result, numbered=True))
        if stmt.save_to is not None:
            extra = next((k for k in ("location", "unit")
                          if rows and k in rows[0]), None)
            keys = ["name"] + ([extra] if extra else []) + ["folder", "id"]
            self._save_table(stmt.save_to, ["#"] + keys,
                             [[n] + [str(r.get(k, "") or "") for k in keys]
                              for n, r in enumerate(rows, 1)], stmt.line)

    def _find_parameters(self, term: str, top: int, stmt):
        """FIND PARAMETER: the global parameters, with their values and
        formulas, numbered."""
        result = self.bridge.get_global_parameters(term, top or 100000)
        if "error" not in result:
            # the same keys as FIND of every other type
            result = dict(result, type="PARAMETER",
                          label="global parameter", term=term,
                          entities=[{"name": q.get("name"),
                                     "id": q.get("id", ""),
                                     "folder": q.get("category", "") or ""}
                                    for q in result.get("parameters", [])])
        self._emit("get_global_parameters", result)
        if "error" in result:
            self._engine_fail(result, stmt.line)
        params = result.get("parameters", [])
        self._keep_list("PARAMETER", params, stmt.line)
        if not params:
            self.out.write(f"  No global parameter matches '{term}'."
                           if term else "  This database has no global "
                                        "parameters.")
        else:
            rows = [[str(n), q["name"],
                     format(float(q["value"]), ".10g")
                     if isinstance(q.get("value"), (int, float)) else "",
                     q.get("formula") or ""]
                    for n, q in enumerate(params, 1)]
            total = result.get("total_matches", len(params))
            self.out.write(f"  {len(params)} global parameters"
                           + (f" (of {total})" if total > len(params) else ""))
            self.out.write(format_table(["#", "Name", "Value", "Formula"],
                                        rows, max_widths=[5, 45, 14, 60]))
        self._save_globals(stmt.save_to, result, stmt.line)

    # ── SHOW ─────────────────────────────────────────────────

    def _show_json(self, etype: str, ref: str, line: int):
        result = self.bridge.entity_json(etype, ref)
        if "error" in result:
            self._engine_fail(result, line)
        self._emit("entity_json", result)
        self.out.write(json.dumps(result["json"], indent=2,
                                  ensure_ascii=False))

    def _what_is_read(self, etype: str, entity_id: str) -> str:
        """What a usage check reads: for the user's own entity only the
        user's own data, which is quick; otherwise every process."""
        if self.bridge.is_own_entity(etype, entity_id):
            return "this reads your own processes and methods"
        return ("it was not made by olcaBASIC (no olcaBASIC tag, not in a "
                "00: folder), so every process and impact category is read "
                "to be sure nothing uses it: some minutes on a large "
                "database")

    def _slow_delete_ok(self, label: str, name: str, line: int) -> bool:
        """Before a delete that has to read the whole database: at a
        terminal, say how long it can take and ask; in a program, go on
        (the note above says why it is slow)."""
        if not self._attended():
            return True
        self.out.write(
            f"  '{name}' was not made by olcaBASIC (no olcaBASIC tag, not "
            f"in a 00: folder), so olcaBASIC has to read every process and "
            f"impact category to be sure nothing uses it before deleting "
            f"it. That can take 15 minutes or more on a large database; "
            f"openLCA itself deletes a {label} far quicker.")
        answer = self._ask(
            "  Delete it with olcaBASIC anyway? [y/n] ", line
        ).strip().lower()
        if answer in ("y", "yes"):
            return True
        self.out.write(f"  Not deleted: {name}")
        return False

    def _usage_progress(self):
        """Say how far a long usage check has got, every fifth."""
        shown = {"step": 0}

        def progress(done: int, total: int):
            if total < 400:
                return
            step = done * 5 // total
            if step > shown["step"] and done < total:
                shown["step"] = step
                self.out.write(f"    read {done} of {total}...")
        return progress

    def _show_usage(self, etype: str, ref: str, line: int):
        found = self.bridge.resolve_one(etype, ref)
        if "id" not in found:
            self._engine_fail(found, line)
        if not self.bridge.ipc_supports("data/get/usage") and etype in (
                "ACTOR", "SOURCE", "CURRENCY", "LOCATION", "DQ SYSTEM",
                "SOCIAL INDICATOR", "PARAMETER"):
            self.out.write(f"  Checking where '{found['name']}' is used "
                           f"({self._what_is_read(etype, found['id'])})...")
        usage = self.bridge.entity_usage(etype, found["id"], found["name"],
                                         max_hits=50,
                                         progress=self._usage_progress())
        if "error" in usage:
            raise BasicError(
                usage["error"], line,
                hint="It needs openLCA's IPC server to answer "
                     "data/get/usage, which openLCA 2.7.0 does not "
                     "yet." if etype in (
                         "PROCESS", "SYSTEM") else "")
        usage = dict(usage, type=etype, name=found["name"], id=found["id"])
        self._emit("entity_usage", usage)
        label = self.bridge.entity_label(etype)
        if not usage["in_use"]:
            self.out.write(f"  Nothing uses the {label} '{found['name']}' "
                           f"({usage['how']}).")
            return
        self.out.write(f"  The {label} '{found['name']}' is used by:")
        for user in usage["users"]:
            self.out.write(f"    {user}")
        if not usage["complete"]:
            self.out.write("    ... and possibly more: the search stopped "
                           "at 50.")

    def _exec_entity_show(self, stmt):
        self._require_bridge(stmt.line)
        self._refuse_flow_map(stmt)
        ref = self._eval_str(stmt.ref)
        if stmt.mode == "JSON":
            return self._show_json(stmt.entity_type, ref, stmt.line)
        if stmt.mode == "USAGE":
            return self._show_usage(stmt.entity_type, ref, stmt.line)
        result = self.bridge.show_entity(stmt.entity_type, ref)
        if "error" in result:
            self._engine_fail(result, stmt.line)
        self._emit("show_entity", result)
        self.out.write(format_entity(result))
        if stmt.entity_type == "DQ SYSTEM" and not stmt.mode:
            self._show_dq_layout(result.get("name") or ref, stmt.line)

    def _show_dq_layout(self, name: str, line: int):
        """The indicators in position order: the order of the scores in
        PEDIGREE (1;2;4;1;3)."""
        listed = self.bridge.list_dq_systems()
        if "error" in listed:
            self._engine_fail(listed, line)
        mine = [d for d in listed.get("dq_systems", [])
                if d.get("name", "").lower() == name.lower()]
        if mine:
            text = format_dq_systems({"dq_systems": mine})
            # the count line is for a list; one system needs no count
            self.out.write("\n".join(text.splitlines()[2:]))

    # ── DELETE ───────────────────────────────────────────────

    def _confirm_foreign(self, what: str, name: str, factors: int,
                         confirmed: bool, line: int, command: str):
        """The PARAMETERISE rule for a method or category olcaBASIC did
        not make: refused without CONFIRM, and with it a person has to
        answer."""
        if not confirmed:
            # Through a Session or the MCP nobody can answer the
            # question CONFIRM leads to, so the hint does not send the
            # program there: it says where the command can be run.
            ahead = f"{FOREIGN_BACKUP} Then add CONFIRM: {command} CONFIRM."
            if not getattr(self.out, "interactive", False):
                ahead = f"{FOREIGN_NEEDS_A_PERSON} In the terminal: {ahead}"
            raise BasicError(
                f"'{name}' was not made by olcaBASIC, and {command} would "
                f"{what} {factors} characterisation "
                f"factor{'s' if factors != 1 else ''}.", line, hint=ahead, rule="PE-02")
        self.out.write(
            f"  '{name}' was not made by olcaBASIC. This will {what} "
            f"{factors} characterisation factor{'s' if factors != 1 else ''}"
            f" that every model using the method relies on.")
        self.out.write(f"  {FOREIGN_BACKUP}")
        answer = self._ask("  Are you sure? Type YES to go on: ", line,
                           FOREIGN_NEEDS_A_PERSON, rule="PE-02")
        if answer.strip().upper() != "YES":
            raise BasicError(f"{command} cancelled. Nothing was changed.",
                             line)

    def _refuse_background_found(self, found: Dict, command: str,
                                 line: int):
        """An actor, source, location or other entity filed in a
        background folder is background data: not edited, moved or
        deleted (0.6.4)."""
        folder = found.get("folder") or ""
        if is_background_folder(folder):
            raise BasicError(
                f"{command} refused: '{found.get('name', '')}' is background "
                f"data, in '{folder}'.", line, hint=BACKGROUND_HINT,
                rule="DB-02")

    def _exec_entity_delete(self, stmt):
        self._require_bridge(stmt.line)
        self._refuse_flow_map(stmt)
        etype = stmt.entity_type
        ref = self._eval_str(stmt.ref)
        label = self.bridge.entity_label(etype)
        found = self.bridge.resolve_one(etype, ref)
        if found.get("not_found"):
            self.out.write(f"  Not found: {ref} (nothing to delete)")
            return
        if "id" not in found:
            self._engine_fail(found, stmt.line)
        name = found["name"]
        self._refuse_background_found(found, "DELETE", stmt.line)

        foreign = False
        slow_asked = False
        if etype in ("METHOD", "CATEGORY"):
            probe = self.bridge.delete_probe(etype, found["id"])
            if "error" in probe:
                self._engine_fail(probe, stmt.line)
            if not probe["own"]:
                foreign = True
                self._confirm_foreign(
                    "delete", name, probe["factors"], stmt.confirm,
                    stmt.line, f'DELETE {etype} "{name}"')

        if not self.bridge.ipc_supports("data/get/usage") and etype in (
                "ACTOR", "SOURCE", "CURRENCY", "LOCATION", "DQ SYSTEM",
                "SOCIAL INDICATOR", "PARAMETER"):
            if not self.bridge.is_own_entity(etype, found["id"]):
                if not self._slow_delete_ok(label, name, stmt.line):
                    return
                slow_asked = self._attended()
            self.out.write(f"  Checking where '{name}' is used "
                           f"({self._what_is_read(etype, found['id'])})...")
        if not foreign and not slow_asked:
            if not self.runtime.confirm_delete:
                answer = self._ask(
                    f"  Delete {label} '{name}'? (yes/no) ", stmt.line,
                    "Put CONFIRM DELETE ON before the DELETE line.")
                if answer.lower() not in ("yes", "y"):
                    self.out.write("  Cancelled.")
                    return
            else:
                self.out.write(f"  Deleting {label} '{name}'...")
        result = self.bridge.delete_any(etype, found["id"],
                                        confirm_foreign=foreign,
                                        progress=self._usage_progress())
        if "error" in result:
            if result.get("in_use"):
                raise BasicError(
                    result["error"].rstrip(".") + ", so it was not deleted.",
                    stmt.line, hint=result.get("hint", ""), rule=result.get("rule", "DB-03"))
            self._engine_fail(result, stmt.line)
        self._emit("delete_any", result)
        extra = (f" and {result['categories_deleted']} of its categories"
                 if result.get("categories_deleted") else "")
        self.out.write(f"  Deleted: {name}{extra}")
        self.bridge.refresh_caches()

    # ── MOVE ─────────────────────────────────────────────────

    def _exec_entity_move(self, stmt):
        self._require_bridge(stmt.line)
        self._refuse_flow_map(stmt)
        ref = self._eval_str(stmt.ref)
        dest = self._eval_str(stmt.destination)
        self._refuse_background_folder(dest, "MOVE", stmt.line)
        found = self.bridge.resolve_one(stmt.entity_type, ref)
        if "id" not in found:
            self._engine_fail(found, stmt.line)
        self._refuse_background_found(found, "MOVE", stmt.line)
        result = self.bridge.move_any(stmt.entity_type, found["id"], dest)
        if "error" in result:
            self._engine_fail(result, stmt.line)
        self._emit("move_any", result)
        label = self.bridge.entity_label(stmt.entity_type)
        self.out.write(f"  Moved {label} '{result['name']}' to '{dest}'")
        self.bridge.refresh_caches()

    # ── COPY, RENAME, IMPORT (0.5.1) ─────────────────────────

    def _copy_folder(self, stmt, info: Dict):
        """Where a copy goes: the FOLDER on the line, else the build
        folder (the flow folder for a flow), else beside the original.
        A copy of background data never goes beside it."""
        if stmt.folder is not None:
            return self._build_folder(stmt.folder, stmt.line)
        rt = self.runtime
        folder = (rt.flow_folder if stmt.entity_type == "FLOW" else "") \
            or rt.process_folder
        if folder:
            self._default("FOLDER", folder)
            return folder
        if is_background_folder(info.get("folder") or ""):
            raise BasicError(
                f"'{info['name']}' is background data, in "
                f"'{info['folder']}', so its copy goes in your build folder, "
                f"and none is set.", stmt.line,
                hint='Add FOLDER "00: My model" to the line, or SET PROCESS '
                     'FOLDER first.')
        return None

    def _exec_copy(self, stmt):
        self._require_bridge(stmt.line)
        self._refuse_flow_map(stmt)
        ref = self._eval_str(stmt.ref)
        new_name = self._eval_str(stmt.new_name)
        info = self.bridge.resolve_one(stmt.entity_type, ref)
        if "id" not in info:
            self._engine_fail(info, stmt.line)
        folder = self._copy_folder(stmt, info)
        result = self.bridge.copy_entity(stmt.entity_type, info["id"],
                                         new_name, folder)
        if "error" in result:
            self._engine_fail(result, stmt.line)
        self._emit("copy_entity", result)
        where = f" in '{result['folder']}'" if result["folder"] else ""
        self.out.write(f"  Copied {result['label']} '{result['from']}' to "
                       f"'{result['name']}'{where} (a new UUID)")
        if result.get("categories"):
            self.out.write(
                f"  Its {result['categories']} impact categories were "
                f"copied with it, so EDIT METHOD \"{result['name']}\" "
                f"changes the copy and leaves '{result['from']}' alone.")
        if stmt.entity_type == "PROCESS":
            self.runtime.built_processes.add(result["id"])
            if result.get("product"):
                self.out.write(
                    f"  NOTE: the copy makes the same product as the "
                    f"original, '{result['product']}', so two processes now "
                    f"provide it. Name the one you mean in INPUT USE PROCESS "
                    f"and MAKE SYSTEM.")
        self.bridge.refresh_caches()

    def _exec_rename(self, stmt):
        self._require_bridge(stmt.line)
        self._refuse_flow_map(stmt)
        ref = self._eval_str(stmt.ref)
        new_name = self._eval_str(stmt.new_name)
        info = self.bridge.resolve_one(stmt.entity_type, ref)
        if "id" not in info:
            self._engine_fail(info, stmt.line)
        if is_background_folder(info.get("folder") or ""):
            raise BasicError(
                f"RENAME refused: '{info['name']}' is background data, in "
                f"'{info['folder']}'.", stmt.line,
                hint=f"COPY {stmt.entity_type} \"{info['name']}\" AS "
                     f"\"{new_name}\" makes a copy of your own under the "
                     f"new name. " + BACKGROUND_HINT, rule="DB-02")
        result = self.bridge.rename_entity(stmt.entity_type, info["id"],
                                           new_name)
        if "error" in result:
            self._engine_fail(result, stmt.line)
        self._emit("rename_entity", result)
        self.out.write(f"  Renamed {result['label']} '{result['from']}' to "
                       f"'{result['name']}' (same UUID, so whatever links "
                       f"to it is unchanged)")
        users = result.get("formulas_in") or []
        if users:
            shown = ", ".join(users[:5]) + (
                f" and {len(users) - 5} more" if len(users) > 5 else "")
            self.out.write(f"  The formulas that name it were changed to "
                           f"match, in {len(users)} "
                           f"entit{'ies' if len(users) != 1 else 'y'}: "
                           f"{shown}")
        if stmt.entity_type == "PROCESS" and result.get("product"):
            self.out.write(f"  Its product keeps its name, "
                           f"'{result['product']}': RENAME FLOW changes it.")
        self.bridge.refresh_caches()

    def _exec_import(self, stmt):
        self._require_bridge(stmt.line)
        path = self._eval_str(stmt.filename)
        if not path.lower().endswith((".json", ".zip")):
            raise BasicError(
                f"'{path}' is not a .json or .zip file. IMPORT reads "
                f"openLCA JSON-LD: one object in a .json file, or a .zip as "
                f"EXPORT and openLCA write it.", stmt.line)
        full = os.path.abspath(path)
        if not os.path.isfile(full):
            raise BasicError(f"There is no file '{full}'.", stmt.line)
        try:
            objects, skipped = self.bridge.read_json_ld(full)
        except (ValueError, OSError, zipfile.BadZipFile) as e:
            raise BasicError(f"'{full}' could not be read as JSON-LD: {e}",
                             stmt.line)
        if not objects:
            raise BasicError(
                f"'{full}' holds no openLCA objects (each needs an @type "
                f"and an @id).", stmt.line)
        plan = self.bridge.import_plan(objects)
        differ = plan["differ"]
        background = [p for p in differ if is_background_folder(
            getattr(p[2], "category", "") or "")]
        changed = [p for p in differ if p not in background]
        # 0.6.4: nothing new is written into a background folder
        into_bg = [d for _, d in plan["new"]
                   if is_background_folder(_json_category(d))]
        if into_bg:
            names = ", ".join(f"'{d.get('name', d['@id'])}' "
                              f"({_json_category(d)})" for d in into_bg[:5])
            more = (f" and {len(into_bg) - 5} more"
                    if len(into_bg) > 5 else "")
            raise BasicError(
                f"IMPORT refused: {len(into_bg)} new "
                f"object{'s' if len(into_bg) != 1 else ''} in the file "
                f"would go into background folders: {names}{more}. Nothing "
                f"was imported.", stmt.line, hint=BACKGROUND_HINT,
                rule="DB-01")
        write = [(cls, d) for cls, d in plan["new"]]
        if stmt.overwrite:
            write += [(cls, d) for cls, d, _ in changed]
        if write:
            result = self.bridge.import_objects(write)
            if "error" in result:
                self._engine_fail(result, stmt.line)
            self._emit("import_json_ld", result)
            counts = {}
            for cls, _ in write:
                counts[cls] = counts.get(cls, 0) + 1
            listed = ", ".join(plural(cls, counts[cls])
                               for cls in IMPORT_ORDER if cls in counts)
            self.out.write(f"  Imported from {full}: {listed}")
            if changed and stmt.overwrite:
                self.out.write(f"  ({len(changed)} of them written over "
                               f"what the database had.)")
                # 0.6.4: a process written over changes the systems
                # that hold it, and an EPD's checks
                for cls, d, _ in changed:
                    if cls.__name__ == "Process":
                        self._mark_stale(d["@id"], d.get("name", d["@id"]),
                                         "IMPORT OVERWRITE")
            if self.runtime.epd is not None:
                self.runtime.epd._reset_progress()
        else:
            self.out.write(f"  Nothing to import from {full}.")
        if changed and not stmt.overwrite:
            names = ", ".join(f"'{d.get('name', d['@id'])}'"
                              for _, d, _ in changed[:5])
            more = (f" and {len(changed) - 5} more"
                    if len(changed) > 5 else "")
            self.out.write(
                f"  NOTE: {len(changed)} "
                f"{'differs' if len(changed) == 1 else 'differ'} from what "
                f"is in the database and "
                f"{'was' if len(changed) == 1 else 'were'} left as the "
                f"database has {'it' if len(changed) == 1 else 'them'}: "
                f"{names}{more}. IMPORT \"{path}\" OVERWRITE writes the "
                f"file's version over them.")
        if plan["same"]:
            self.out.write(f"  {len(plan['same'])} already in the database "
                           f"and unchanged.")
        if background:
            self.out.write(
                f"  NOTE: {len(background)} "
                f"{'differs' if len(background) == 1 else 'differ'} from "
                f"background data in the database and "
                f"{'was' if len(background) == 1 else 'were'} not written: "
                f"olcaBASIC does not change background data.")
        if skipped:
            self.out.write(f"  NOTE: {len(skipped)} entries of the file are "
                           f"not openLCA objects and were skipped.")
        self.bridge.refresh_caches()

    # ── EXPORT ───────────────────────────────────────────────

    def _exec_entity_export(self, stmt):
        self._require_bridge(stmt.line)
        self._refuse_flow_map(stmt)
        ref = self._eval_str(stmt.ref)
        path = self._eval_str(stmt.filename)
        if not path.lower().endswith(".zip"):
            raise BasicError(
                f"'{path}' is not a .zip file name: openLCA writes JSON-LD "
                f"as a zip file.", stmt.line,
                hint=f'EXPORT {stmt.entity_type} "{ref}" TO "{path}.zip"')
        full = os.path.abspath(path)
        result = self.bridge.export_json_ld(stmt.entity_type, ref, full)
        if "error" in result:
            self._engine_fail(result, stmt.line)
        self._emit("export_json_ld", result)
        self.out.write(f"  Exported '{result['name']}' and what it depends "
                       f"on to {full}")
        self.out.write("  (openLCA wrote the file, on the machine openLCA "
                       "runs on.)")

    # ── MAKE / EDIT simple types ─────────────────────────────

    def _exec_make_entity(self, stmt):
        self._require_bridge(stmt.line)
        etype = stmt.entity_type
        name = self._eval_str(stmt.name)
        label = self.bridge.entity_label(etype)
        fields: Dict = {}
        where: Dict = {}
        for key, value, ln, kind in stmt.fields:
            self._at(ln)
            if kind == "number":
                fields[key] = self._number(value, key.replace("_", " "), ln)
            elif kind in ("yesno", "word"):
                fields[key] = value
            else:
                fields[key] = self._eval_str(value)
            where[key] = ln
        items = None
        if stmt.items is not None:
            items = []
            for item in stmt.items:
                ln = item["line"]
                self._at(ln)
                if etype == "UNITS":
                    items.append({
                        "name": self._eval_str(item["name"]),
                        "factor": self._number(item["factor"],
                                               "The factor of a unit", ln),
                        "reference": item["reference"],
                        "synonyms": self._text(item.get("synonyms")),
                        "description": self._text(item.get("description")),
                        "where": ln})
                else:
                    scores = []
                    for s in item["scores"]:
                        scores.append({
                            "position": s["position"],
                            "label": self._text(s["label"]) or "",
                            "description": self._text(s["description"]),
                            "uncertainty": (
                                None if s["uncertainty"] is None
                                else self._number(s["uncertainty"],
                                                  "UNCERTAINTY", s["line"])),
                        })
                    items.append({"name": self._eval_str(item["name"]),
                                  "scores": scores, "where": ln})
        self._at(stmt.line)
        folder = None
        if not stmt.editing:
            folder = self._build_folder(stmt.folder, stmt.line) or None
        else:
            found = self.bridge.resolve_one(etype, name)
            if "id" in found:
                self._refuse_background_found(found, f"EDIT {etype}",
                                              stmt.line)
        fields["__where__"] = where
        result = self.bridge.make_entity(etype, name, folder, fields, items,
                                         editing=stmt.editing)
        if "error" in result:
            self._engine_fail(result, stmt.line)
        self._emit("make_entity", result)
        if result.get("already_existed"):
            self.out.write(
                f"  {label.capitalize()} exists already: {name} (left as "
                f"it is; EDIT {etype} \"{name}\" changes it)")
        elif stmt.editing:
            self.out.write(f"  Edited {label}: {name}")
        else:
            where_to = f" in {result['folder']}" if result.get("folder") \
                else ""
            self.out.write(f"  Created {label}: {name}{where_to}")
        if result.get("attached"):
            self.out.write(f"    attached file: {result['attached']}")
        if result.get("attach_error"):
            raise BasicError(
                f"The source '{name}' was saved, but its file was not "
                f"attached: {result['attach_error']}", where.get("attach",
                                                                 stmt.line),
                hint=result.get("attach_hint") or "")
        self.bridge.refresh_caches()

    # ── methods ──────────────────────────────────────────────

    def _factor_spec(self, f: Dict) -> Dict:
        ln = f["line"]
        self._at(ln)
        return {
            "flow": self._eval_str(f["flow"]),
            "compartment": self._text(f["compartment"]),
            "value": (None if f["value"] is None
                      else self._number(f["value"], "A factor", ln)),
            "formula": self._text(f["formula"]),
            "unit": f["unit"],
            "location": self._text(f["location"]),
            "uncertainty": self._uncertainty(f["uncertainty"], ln),
            "where": ln}

    def _category_specs(self, categories: List[Dict]) -> List[Dict]:
        out = []
        for c in categories:
            ln = c["line"]
            self._at(ln)
            params = []
            for p in c["parameters"]:
                params.append({
                    "name": p["name"],
                    "value": (None if p["value"] is None else self._number(
                        p["value"], f"PARAM {p['name']}", p["line"])),
                    "formula": self._text(p["formula"])})
            out.append({
                "name": self._eval_str(c["name"]),
                "unit": self._text(c["unit"]),
                "direction": c["direction"], "code": self._text(c["code"]),
                "description": self._text(c["description"]),
                "parameters": params,
                "factors": [self._factor_spec(f) for f in c["factors"]],
                "remove_factors": [
                    {"flow": self._eval_str(f["flow"]),
                     "compartment": self._text(f["compartment"]),
                     "where": f["line"]} for f in c["remove_factors"]],
                "where": ln})
        return out

    def _nw_specs(self, nw_sets: List[Dict]) -> List[Dict]:
        out = []
        for s in nw_sets:
            rows = []
            for r in s["factors"]:
                ln = r["line"]
                self._at(ln)
                rows.append({
                    "category": self._eval_str(r["category"]),
                    "normalisation": (
                        None if r["normalisation"] is None else self._number(
                            r["normalisation"], "A normalisation factor",
                            ln)),
                    "weighting": (
                        None if r["weighting"] is None else self._number(
                            r["weighting"], "A weighting factor", ln)),
                    "where": ln})
            out.append({"name": self._eval_str(s["name"]),
                        "unit": self._text(s["unit"]),
                        "description": self._text(s["description"]),
                        "factors": rows, "where": s["line"]})
        return out

    def _exec_method(self, stmt):
        self._require_bridge(stmt.line)
        name = self._eval_str(stmt.name)
        categories = self._category_specs(stmt.categories)
        nw_sets = self._nw_specs(stmt.nw_sets)
        self._at(stmt.line)
        if not stmt.editing:
            folder = self._build_folder(stmt.folder, stmt.line) or None
            result = self.bridge.make_method(
                name, folder, categories, nw_sets,
                description=self._text(stmt.description),
                source=self._text(stmt.source), code=self._text(stmt.code))
            if "error" in result:
                self._engine_fail(result, stmt.line)
            self._emit("make_method", result)
            if result.get("already_existed"):
                self.out.write(
                    f"  Impact method exists already: {name} (left as it "
                    f"is; EDIT METHOD \"{name}\" changes it)")
            else:
                self.out.write(
                    f"  Created impact method: {name} "
                    f"({result['categories']} categories, "
                    f"{result['factors']} factors, {result['nw_sets']} NW "
                    f"sets)")
                if result.get("source_dropped"):
                    self.out.write(
                        "  WARNING: openLCA did not keep the SOURCE of the "
                        "method: its IPC server does not store a method's "
                        "source. Everything else was written. Set the "
                        "source in openLCA itself (the method's General "
                        "information tab).")
            self.bridge.refresh_caches()
            return

        if stmt.source is not None or stmt.code is not None:
            raise BasicError(
                "EDIT METHOD changes categories, factors, NW sets and the "
                "description; SOURCE and CODE are set when the method is "
                "made.", stmt.line)
        args = dict(
            categories=categories,
            remove_categories=[self._eval_str(e)
                               for e, _ in stmt.remove_categories],
            nw_sets=nw_sets,
            remove_nw_sets=[self._eval_str(e) for e, _ in stmt.remove_nw_sets],
            description=self._text(stmt.description))
        plan = self.bridge.edit_method(name, dry_run=True,
                                       confirm_foreign=True, **args)
        if "error" in plan:
            self._engine_fail(plan, stmt.line)
        if not plan["changes"]:
            self.out.write(f"  Nothing to change in '{plan['name']}'.")
            return
        if not plan["own"]:
            self._confirm_foreign(
                "change", plan["name"], plan["factors_changed"],
                stmt.confirm, stmt.line, f'EDIT METHOD "{plan["name"]}"')
        result = self.bridge.edit_method(name, confirm_foreign=True, **args)
        if "error" in result:
            self._engine_fail(result, stmt.line)
        self._emit("edit_method", result)
        self.out.write(f"  Edited impact method: {result['name']}")
        for change in result["changes"]:
            self.out.write(f"    {change}")
        self.bridge.refresh_caches()

    # ── projects ─────────────────────────────────────────────

    def _exec_project(self, stmt):
        self._require_bridge(stmt.line)
        name = self._eval_str(stmt.name)
        method = self._method(self._eval_str(stmt.method), stmt.line)
        variants = []
        for v in stmt.variants:
            ln = v["line"]
            self._at(ln)
            amount = None
            if v["amount"] is not None:
                amount = self._number(v["amount"], "AMOUNT", ln)
            variants.append({
                "name": self._eval_str(v["name"]),
                "system": self._eval_str(v["system"]),
                "amount": amount, "unit": v["unit"],
                "allocation": v["allocation"] or None,
                "disabled": v["disabled"],
                "description": self._text(v["description"]),
                "values": [
                    {"name": x["name"],
                     "value": self._number(x["value"], x["name"], x["line"]),
                     "process": self._text(x["process"]),
                     "where": x["line"]} for x in v["values"]],
                "where": ln})
        self._at(stmt.line)
        folder = self._build_folder(stmt.folder, stmt.line) or None
        result = self.bridge.make_project(
            name, folder, method, variants, nw_set=self._text(stmt.nw_set),
            with_costs=stmt.with_costs,
            with_regionalisation=stmt.with_regionalisation,
            description=self._text(stmt.description))
        if "error" in result:
            self._engine_fail(result, stmt.line)
        self._emit("make_project", result)
        if result.get("already_existed"):
            self.out.write(
                f"  Project exists already: {name} (left as it is; DELETE "
                f"PROJECT \"{name}\" and make it again to change it)")
        else:
            self.out.write(f"  Created project: {name} "
                           f"({result['variants']} variants)")
        self.bridge.refresh_caches()

    def _exec_calculate_project(self, stmt):
        self._require_bridge(stmt.line)
        name = self._eval_str(stmt.name)
        # every variant goes through the same gate as CALCULATE
        plan = self.bridge.project_systems(name)
        if "error" in plan:
            # its systems can't be checked, so it is not calculated
            # (0.6.4: it was calculated unchecked)
            raise BasicError(
                f"CALCULATE PROJECT refused: the product systems of "
                f"'{name}' could not be read to check them "
                f"({plan['error']}).", stmt.line,
                hint="Check the project's name with FIND PROJECT, and that "
                     "openLCA is running.", rule="VA-02")
        for v in plan["variants"]:
            self._require_valid(
                v["system_id"], stmt.line, "CALCULATE PROJECT",
                method=plan["method"],
                allocation=("" if v["allocation"] in ("", "AS_DEFINED")
                            else v["allocation"]))
        self.out.write(f"  Calculating project: {name}...")
        result = self.bridge.calculate_project(name)
        if "error" in result:
            self._engine_fail(result, stmt.line)
        self._emit("calculate_project", result)
        self.runtime.store_results(result, "scenarios")
        self.out.write(format_project_results(result))

    # ── STORE RESULT ─────────────────────────────────────────

    def _exec_save_result_as(self, stmt):
        self._require_bridge(stmt.line)
        info = self._open_result_info(stmt.result_name, stmt.line)
        name = self._eval_str(stmt.name)
        folder = self._build_folder(stmt.folder, stmt.line) or None
        result = self.bridge.save_result(
            info["handle"], name, folder,
            description=self._text(stmt.description), replace=stmt.replace)
        if "error" in result:
            self._engine_fail(result, stmt.line)
        self._emit("save_result", result)
        verb = "Replaced" if result.get("replaced") else "Saved"
        self.out.write(
            f"  {verb} stored result: {name} ({result['impact_results']} "
            f"impact results, {result['flow_results']} flows)")
        self.bridge.refresh_caches()

    # ── SHUTDOWN SERVER ──────────────────────────────────────

    def _exec_shutdown(self, stmt):
        self._require_bridge(stmt.line)
        if not stmt.confirm:
            raise BasicError(
                "SHUTDOWN SERVER stops openLCA's IPC server and closes its "
                "database: nothing can reach openLCA afterwards until the "
                "server is started again by hand.", stmt.line,
                hint="If that is what you want: SHUTDOWN SERVER CONFIRM.", rule="PE-03")
        answer = self._ask(
            "  Stop openLCA's IPC server? Type YES to go on: ", stmt.line,
            "SHUTDOWN SERVER needs a person at the olcaBASIC terminal; it "
            "cannot be done through a Session or the MCP.", rule="PE-03")
        if answer.strip().upper() != "YES":
            raise BasicError("SHUTDOWN SERVER cancelled.", stmt.line)
        self.close_results()
        result = self.bridge.shutdown_server()
        if "error" in result:
            self._engine_fail(result, stmt.line)
        self.out.write("  openLCA's IPC server has stopped.")
