"""
Which folders hold background data.

olcaBASIC treats as its own the folders a program builds in (SET
PROCESS FOLDER, SET FLOW FOLDER, CDIR, MKDIR, the EPD's FOLDER). That
alone would let a program declare a background folder its own, and then
use, edit, move or delete background data as if it were the model's.

Background databases file their datasets under classification codes:
ecoinvent and the databases built like it (EN15804GD, HiQLCD, BAFU)
under ISIC sections, 'A:Agriculture...' to 'U:...'; the US databases
(LCA Commons, US LCI) under NAICS sectors, '11: ...' to '92: ...'. A top
folder named like that is background, whatever a program says, and
olcaBASIC does not build in it, edit it, move things into or out of it,
or delete from it. ecoinvent's 'Recycled content cut-off' folder is
background too. Model folders such as '00: My model' are not
classification codes ('00' is no NAICS sector).
"""

import re

# openLCA does not tell folder names apart by case alone, so neither
# does this
_ISIC = re.compile(r"^[A-U]\s*:", re.IGNORECASE)
# Top folders of background databases that carry no classification code
# (ecoinvent files its cut-off dummies for recycled content here).
_NAMED = {"recycled content cut-off"}

# FLCAC's library folders, which carry no classification code either
# (decided 30/11/2026): background on an FLCAC database only, so a model
# folder with one of these names elsewhere is the model's
_FLCAC_LIBRARY = {"bridge processes", "equipment", "proxy processes",
                  "other activities", "demands"}
_library = set()     # the library folders of the database in use


def set_database_family(family: str) -> None:
    """The database family the engine detected (or was told): on FLCAC
    its library folders are background."""
    _library.clear()
    if (family or "").lower() == "flcac":
        _library.update(_FLCAC_LIBRARY)
_NAICS = re.compile(r"^(1[1-9]|[2-9]\d)(\s*-\s*\d{2})?\s*:")


def in_folder(have: str, want: str) -> bool:
    """True when the folder path HAVE is WANT or a folder inside it,
    compared by whole folder names and whatever their case (openLCA
    does not tell folder names apart by case): '00: Model/Bridges' is in
    '00: Model', '000: Model 2' is not. A blank WANT matches any folder."""
    def norm(x):
        return "/".join(seg.strip().lower()
                        for seg in (x or "").strip().strip("/").split("/"))
    w = norm(want)
    if not w:
        return True
    h = norm(have)
    return h == w or h.startswith(w + "/")


def top_folder(category: str) -> str:
    return (category or "").strip().strip("/").split("/")[0].strip()


def is_background_folder(category: str) -> bool:
    """True when the top folder of `category` is a classification code
    of a background database."""
    top = top_folder(category)
    return bool(top) and bool(_ISIC.match(top) or _NAICS.match(top)
                              or top.lower() in _NAMED
                              or top.lower() in _library)


REFUSAL_HINT = ("Background data is filed under classification codes "
                "(ISIC 'A:' to 'U:', NAICS '11:' to '92:'), and olcaBASIC "
                "does not change it. Build in a folder of your own, such as "
                "'00: My model', and reach background data through a "
                "BRIDGE.")


_BRIDGE_WORD = re.compile(r"\bbridges?\b", re.IGNORECASE)


def is_bridge(name: str, category: str = "") -> bool:
    """A bridge, by the conventions in use: named "BRIDGE | ..."
    (olcaBASIC's own), named "... (bridge)", or kept in a folder with
    "bridge" or "bridges" in its name ("Bridges", "bridge processes",
    FLCAC's "Bridge Processes/USLCI to USEEIO")."""
    # a bridge in the background data (FLCAC's 'Bridge Processes') is
    # background: a model reaches it through a bridge of its own
    if is_background_folder(category or ""):
        return False
    plain = (name or "").strip()
    if plain.upper().replace(" ", "").startswith("BRIDGE|"):
        return True
    if plain.lower().endswith("(bridge)"):
        return True
    return any(_BRIDGE_WORD.search(seg)
               for seg in (category or "").split("/"))
