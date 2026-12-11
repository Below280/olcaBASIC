"""
What MAKE does when the process, flow, bridge or system is there
already (0.5.2).

    MAKE PROCESS "Bracket" IF EXISTS USE       use the one that is there
    MAKE PROCESS "Bracket" IF EXISTS PAUSE     stop the program here
    MAKE PROCESS "Bracket" IF EXISTS RENAME    make this one, under a new name
    MAKE PROCESS "Bracket" IF EXISTS ASK       ask (the default at a terminal)

SET IF EXISTS sets it for every MAKE that follows, and
python -m olcabasic run --if-exists for the whole run. A MAKE line's
own IF EXISTS wins over SET, and SET over --if-exists. With none of
them, MAKE asks at a terminal; where nobody can be asked it uses one
that matches the block and pauses at one that differs, as before.

RENAME remembers the new name for the rest of the run: a later line
that names the old process (INPUT USE PROCESS, MAKE SYSTEM, CALCULATE)
gets the renamed one.
"""

from typing import Callable, List, Optional

from .errors import BasicError

ANSWERS = {"U": "USE", "USE": "USE", "R": "RENAME", "RENAME": "RENAME",
           "P": "PAUSE", "PAUSE": "PAUSE"}
WORDS = {"process": "Process", "flow": "Flow", "bridge": "Bridge",
         "system": "Product system"}


class UseExisting(Exception):
    """MAKE uses the one that is there: the block stops here."""


class RebuildAs(Exception):
    """MAKE makes this one under a new name: the block starts again."""

    def __init__(self, name: str):
        super().__init__(name)
        self.name = name


class ExistsMixin:

    def _attended(self) -> bool:
        return (getattr(self.out, "interactive", False)
                and not getattr(self, "unattended", False))

    def _exists_policy(self, stmt) -> str:
        """IF EXISTS on the line, else SET IF EXISTS, else
        --if-exists, else nothing ("")."""
        return ((getattr(stmt, "if_exists", "") or "")
                or self.runtime.if_exists
                or getattr(self, "if_exists_default", "") or "")

    def _exec_set_if_exists(self, stmt):
        self.runtime.if_exists = stmt.policy
        said = {"USE": "MAKE uses what is there already",
                "PAUSE": "MAKE stops the program at anything there already",
                "RENAME": "MAKE makes a new one under another name when "
                          "the name is taken",
                "ASK": "MAKE asks when something is there already"}
        self.out.write(f"  IF EXISTS {stmt.policy}: {said[stmt.policy]}.")

    # ── names ─────────────────────────────────────────────────

    def _renamed(self, kind: str, name: str) -> str:
        """The name a MAKE ... RENAME earlier in the run gave it."""
        return self.runtime.renamed.get(kind, {}).get(name, name)

    def _remember_rename(self, kind: str, old: str, new: str):
        if kind in ("process", "bridge"):
            self.runtime.renamed["process"][old] = new
        # a flow's new name is for the lines that name a flow, not for
        # those that name a process (0.6.4)
        if kind == "flow":
            self.runtime.renamed.setdefault("flow", {})[old] = new
        # a system takes its process's name, so it follows too
        if kind in ("process", "system"):
            self.runtime.renamed["system"][old] = new
        self.out.write(f"  NOTE: later lines that name '{old}' get "
                       f"'{new}'.")

    def _new_name(self, kind: str, old: str, taken: Callable[[str], bool],
                  line: int) -> str:
        """A free name: asked at a terminal (Enter takes 'name (2)'),
        else the first of 'name (2)', 'name (3)'... that is free."""
        n = 2
        while taken(f"{old} ({n})"):
            n += 1
        suggested = f"{old} ({n})"
        if not self._attended():
            return suggested
        while True:
            answer = self._ask(f"  New name for the {kind} [{suggested}] ",
                               line).strip() or suggested
            if not taken(answer):
                return answer
            self.out.write(f"  '{answer}' is taken too.")

    # ── the choice ────────────────────────────────────────────

    def _on_exists(self, kind: str, name: str, where: str, line: int,
                   policy: str, matches: Optional[bool] = None,
                   differences: Optional[List[str]] = None,
                   what: str = "") -> str:
        """USE or RENAME, or a BasicError for PAUSE. `matches` is None
        when the block was not compared with what is there."""
        what = what or f"MAKE {kind.upper()} \"{name}\""
        place = f" in {where}" if where else ""
        if policy in ("USE", "RENAME"):
            return policy
        if policy != "PAUSE" and self._attended():
            return self._ask_on_exists(kind, name, place, line, matches,
                                       differences or [])
        if policy == "PAUSE" or matches is False:
            self._pause(kind, name, place, line, differences or [], what,
                        explicit=policy == "PAUSE")
        return "USE"

    def _ask_on_exists(self, kind, name, place, line, matches,
                       differences) -> str:
        head = f"  {WORDS[kind]} '{name}' exists{place}"
        if matches is True:
            self.out.write(head + " and matches this block.")
        elif matches is False:
            self.out.write(head + " and differs from this block in "
                           f"{len(differences)} place"
                           f"{'s' if len(differences) != 1 else ''}:")
            for d in differences[:10]:
                self.out.write(f"    - {d}")
            if len(differences) > 10:
                self.out.write(f"    ... and {len(differences) - 10} more")
        else:
            self.out.write(head + ".")
        default = "P" if matches is False else "U"
        while True:
            answer = self._ask(
                f"  Use it (U), make this one under a new name (R), or "
                f"pause (P)? [{default}] ", line).strip().upper() or default
            if answer in ANSWERS:
                choice = ANSWERS[answer]
                if choice == "PAUSE":
                    self._pause(kind, name, place, line, differences,
                                f"MAKE {kind.upper()} \"{name}\"",
                                explicit=True)
                return choice
            self.out.write("  U, R or P.")

    def _pause(self, kind, name, place, line, differences, what,
               explicit: bool):
        if differences:
            shown = "\n".join(f"    - {d}" for d in differences[:10])
            more = (f"\n    ... and {len(differences) - 10} more"
                    if len(differences) > 10 else "")
            body = (f"{what}: a {kind} of that name exists{place} and "
                    f"differs from this block in {len(differences)} place"
                    f"{'s' if len(differences) != 1 else ''}:\n"
                    f"{shown}{more}")
        else:
            body = f"{what}: a {kind} of that name exists{place}."
        raise BasicError(
            body + ("" if not explicit else
                    " Paused here, as IF EXISTS PAUSE says."), line,
            hint=f"Nothing was changed. To go on: IF EXISTS USE on the "
                 f"MAKE line uses the one that is there, IF EXISTS RENAME "
                 f"makes this one under a new name, and SET IF EXISTS sets "
                 f"either for the whole program."
                 + (f" To change the {kind} that is there, EDIT "
                    f"{'PROCESS' if kind in ('process', 'bridge') else kind.upper()} "
                    f"\"{name}\" ... END EDIT." if kind in
                    ("process", "bridge") else ""),
            rule="CB-01" if kind == "process" else "CB-02")
