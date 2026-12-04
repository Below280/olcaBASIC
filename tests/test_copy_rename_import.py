"""
COPY, RENAME and IMPORT (0.5.1).

COPY <type> "x" AS "y" writes a new entity with a new UUID; a copy of
background data goes in the build folder. RENAME keeps the UUID and is
refused on background data. IMPORT reads openLCA JSON-LD and does not
write over anything that differs without OVERWRITE.
"""

import json
import zipfile

import olca_schema as o
import pytest

from fake_client import STEEL, seed_ecoinvent_like
from olcabasic import Session
from olcabasic.parser import ParseError, parse
from test_interpreter_lca import B_STEEL, BRIDGES, SETUP, process

PRACTICE = 'SET PROCESS FOLDER "00: olcaBASIC practice"\n'
WIDGET = SETUP + BRIDGES + f'''MAKE PROCESS "Widget"
  OUTPUT MAKE FLOW "Widget", 1, kg, PRODUCT
  INPUT USE PROCESS "{B_STEEL}", 2, kg
END PROCESS
'''


@pytest.fixture
def c():
    return seed_ecoinvent_like()


@pytest.fixture
def s(c):
    return Session(client=c)


def named(c, cls, name):
    return [e for e in c.store[cls.__name__].values() if e.name == name]


# ── parsing ──────────────────────────────────────────────────

def test_the_forms_parse():
    a, b, i = parse('COPY UNIT GROUP "Units of mass" AS "Mass 2" FOLDER '
                    '"00: X"\nRENAME FLOW "a" AS "b"\nIMPORT "m.zip" OVERWRITE')
    assert (a.entity_type, a.folder.value) == ("UNITS", "00: X")
    assert b.entity_type == "FLOW" and b.new_name.value == "b"
    assert i.filename.value == "m.zip" and i.overwrite


@pytest.mark.parametrize("code, words", [
    ('COPY PROCESS "a"', "COPY needs AS"),
    ('RENAME PROCESS "a" "b"', "RENAME needs AS"),
    ('COPY UNITS "a" AS "b"', "renamed UNIT GROUP"),
    ('IMPORT "m.zip" CONFIRM', "takes OVERWRITE"),
])
def test_parse_errors(code, words):
    with pytest.raises(ParseError, match=words):
        parse(code)


def test_the_words_stay_usable_as_names():
    assert parse("copy = 2\nIMPORT = 3")[0].name == "copy"


# ── COPY ─────────────────────────────────────────────────────

def test_copy_a_process_is_a_new_process_with_the_same_exchanges(s, c):
    assert s.run(WIDGET).ok
    r = s.run('COPY PROCESS "Widget" AS "Widget B"')
    assert r.ok, r.errors
    a, = named(c, o.Process, "Widget")
    b, = named(c, o.Process, "Widget B")
    assert a.id != b.id
    assert b.category == a.category
    assert [x.flow.name for x in b.exchanges] == \
        [x.flow.name for x in a.exchanges]
    assert "Copied process 'Widget' to 'Widget B'" in r.text
    assert "two processes now provide it" in r.text


def test_a_copy_of_background_data_goes_in_the_build_folder(s, c):
    r = s.run(PRACTICE + f'COPY PROCESS "{STEEL}" AS "My steel"')
    assert r.ok, r.errors
    copy, = named(c, o.Process, "My steel")
    assert copy.category == "00: olcaBASIC practice"
    assert len(named(c, o.Process, STEEL)) == 1


def test_with_no_folder_set_a_copy_goes_in_the_default_folder(s, c):
    r = s.run(f'COPY PROCESS "{STEEL}" AS "My steel"')
    assert r.ok, r.errors
    assert 'No folder specified, so in "00: Default folder"' in r.text
    copy, = named(c, o.Process, "My steel")
    assert copy.category == "00: Default folder"

def test_copy_into_a_background_folder_is_refused(s, c):
    r = s.run(f'COPY PROCESS "{STEEL}" AS "x" FOLDER "C:Test"')
    assert not r.ok and "background folder" in r.errors[0]["message"]


def test_copy_refuses_a_name_that_is_taken(s, c):
    assert s.run(WIDGET).ok
    r = s.run(f'COPY PROCESS "Widget" AS "{B_STEEL}"')
    assert not r.ok and "exists already" in r.errors[0]["message"]


def test_a_copied_unit_group_has_units_of_its_own(s, c):
    r = s.run(PRACTICE + 'COPY UNIT GROUP "Units of mass" AS "Mass copy"')
    assert r.ok, r.errors
    a, = named(c, o.UnitGroup, "Units of mass")
    b, = named(c, o.UnitGroup, "Mass copy")
    assert {u.id for u in a.units}.isdisjoint(u.id for u in b.units)


def test_a_copied_method_has_categories_of_its_own(s, c):
    r = s.run(PRACTICE + 'COPY METHOD "IPCC 2021" AS "My IPCC"')
    assert r.ok, r.errors
    a, = named(c, o.ImpactMethod, "IPCC 2021")
    b, = named(c, o.ImpactMethod, "My IPCC")
    assert {x.id for x in a.impact_categories}.isdisjoint(
        x.id for x in b.impact_categories)
    assert len(b.impact_categories) == len(a.impact_categories)
    assert "olcaBASIC" in (b.tags or [])
    assert "leaves 'IPCC 2021' alone" in r.text
    # so EDIT METHOD treats it as olcaBASIC's own
    assert s.bridge.method_is_own("My IPCC")["own"]


# ── RENAME ───────────────────────────────────────────────────

def test_rename_keeps_the_uuid(s, c):
    assert s.run(WIDGET).ok
    before, = named(c, o.Process, "Widget")
    r = s.run('RENAME PROCESS "Widget" AS "Widget v2"')
    assert r.ok, r.errors
    after, = named(c, o.Process, "Widget v2")
    assert after.id == before.id and not named(c, o.Process, "Widget")
    assert "Its product keeps its name, 'Widget'" in r.text


def test_rename_is_refused_on_background_data(s, c):
    r = s.run(f'RENAME PROCESS "{STEEL}" AS "Steel"')
    assert not r.ok
    assert "is background data" in r.errors[0]["message"]
    assert 'COPY PROCESS' in r.errors[0]["hint"]
    assert named(c, o.Process, STEEL)


def test_rename_refuses_a_name_that_is_taken(s, c):
    assert s.run(WIDGET + 'MAKE PROCESS "Gadget"\n'
                 '  OUTPUT MAKE FLOW "Gadget", 1, kg, PRODUCT\n'
                 'END PROCESS').ok
    r = s.run('RENAME PROCESS "Gadget" AS "Widget"')
    assert not r.ok and "exists already" in r.errors[0]["message"]


def test_renaming_a_global_parameter_renames_it_in_formulas(s, c):
    assert s.run(SETUP + BRIDGES + f'''PARAMETER steel_kg = 2
PARAMETER double_steel = steel_kg * 2
MAKE PROCESS "P"
  OUTPUT MAKE FLOW "P", 1, kg, PRODUCT
  INPUT USE PROCESS "{B_STEEL}", STEEL_KG + double_steel, kg
END PROCESS
MAKE PROCESS "Q"
  PARAMETER steel_kg = 5
  OUTPUT MAKE FLOW "Q", 1, kg, PRODUCT
  INPUT USE PROCESS "{B_STEEL}", steel_kg, kg
END PROCESS''').ok
    r = s.run('RENAME PARAMETER "steel_kg" AS "steel_mass"')
    assert r.ok, r.errors
    p, = named(c, o.Process, "P")
    assert [x.amount_formula for x in p.exchanges
            if "steel" in (x.amount_formula or "")] == ["(steel_mass + double_steel)"]
    g, = named(c, o.Parameter, "double_steel")
    assert g.formula == "(steel_mass * 2)"
    # Q has a steel_kg of its own: its formula means that one
    q, = named(c, o.Process, "Q")
    assert any(x.amount_formula == "steel_kg" for x in q.exchanges)
    assert "The formulas that name it were changed to match, in 2" in r.text
    assert named(c, o.Parameter, "steel_mass")


# ── IMPORT ───────────────────────────────────────────────────

def _actor(name="Importer Ltd", **more):
    return dict({"@type": "Actor", "@id": "a0000000-0000-0000-0000-000000"
                 "000001", "name": name, "category": "00: olcaBASIC practice"},
                **more)


def test_import_a_json_file(s, c, tmp_path):
    path = tmp_path / "actor.json"
    path.write_text(json.dumps(_actor()))
    r = s.run(f'IMPORT "{path.as_posix()}"')
    assert r.ok, r.errors
    assert named(c, o.Actor, "Importer Ltd")
    assert "1 actor" in r.text
    # the same again changes nothing
    r = s.run(f'IMPORT "{path.as_posix()}"')
    assert r.ok, r.errors
    assert "1 already in the database and unchanged" in r.text


def test_the_database_wins_unless_overwrite(s, c, tmp_path):
    path = tmp_path / "actor.json"
    path.write_text(json.dumps(_actor()))
    assert s.run(f'IMPORT "{path.as_posix()}"').ok
    path.write_text(json.dumps(_actor("Importer plc")))
    r = s.run(f'IMPORT "{path.as_posix()}"')
    assert r.ok, r.errors
    assert "1 differs from what is in the database" in r.text
    assert "OVERWRITE" in r.text
    assert named(c, o.Actor, "Importer Ltd")
    r = s.run(f'IMPORT "{path.as_posix()}" OVERWRITE')
    assert r.ok, r.errors
    assert named(c, o.Actor, "Importer plc")


def test_import_a_zip_in_dependency_order(s, c, tmp_path):
    path = tmp_path / "model.zip"
    flow = {"@type": "Flow", "@id": "f0000000-0000-0000-0000-000000000001",
            "name": "Imported flow", "flowType": "PRODUCT_FLOW",
            "category": "00: olcaBASIC practice"}
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("olca-schema.json", "{}")
        z.writestr(f"flows/{flow['@id']}.json", json.dumps(flow))
        z.writestr(f"actors/{_actor()['@id']}.json", json.dumps(_actor()))
    r = s.run(f'IMPORT "{path.as_posix()}"')
    assert r.ok, r.errors
    assert named(c, o.Flow, "Imported flow") and named(c, o.Actor,
                                                         "Importer Ltd")
    assert "1 actor, 1 flow" in r.text


def test_import_never_writes_over_background_data(s, c, tmp_path):
    steel, = named(c, o.Process, STEEL)
    d = steel.to_dict()
    d["description"] = "changed"
    path = tmp_path / "steel.json"
    path.write_text(json.dumps(d))
    r = s.run(f'IMPORT "{path.as_posix()}" OVERWRITE')
    assert r.ok, r.errors
    assert "does not change background data" in r.text
    assert named(c, o.Process, STEEL)[0].description != "changed"


@pytest.mark.parametrize("name, words", [
    ("model.txt", "not a .json or .zip file"),
    ("missing.json", "There is no file"),
])
def test_import_refusals(s, tmp_path, name, words):
    r = s.run(f'IMPORT "{(tmp_path / name).as_posix()}"')
    assert not r.ok and words in r.errors[0]["message"]


def test_below(s):
    r = s.run("Below")
    assert r.ok and r.text == "  280"
    assert s.run("below = 3\nPRINT below").text == "  3"


# ── the spec's checks: a copy calculates, a rename keeps links ─────

def test_a_copied_process_builds_and_calculates_the_same(s, c):
    assert s.run(WIDGET + 'MAKE SYSTEM "Widget"').ok
    a = s.run('CALCULATE "Widget" USING "EF v3.1"\nRESULT IMPACTS')
    assert a.ok, a.errors
    r = s.run('COPY PROCESS "Widget" AS "Widget B"\nMAKE SYSTEM "Widget B"\n'
              'CALCULATE "Widget B" USING "EF v3.1"\nRESULT IMPACTS')
    assert r.ok, r.errors
    assert r.data[-1]["result"]["rows"] == a.data[-1]["result"]["rows"]


def test_a_renamed_process_keeps_its_system(s, c):
    assert s.run(WIDGET + 'MAKE SYSTEM "Widget"').ok
    before = s.run('CALCULATE "Widget" USING "EF v3.1"\nRESULT IMPACTS')
    r = s.run('RENAME PROCESS "Widget" AS "Widget v2"\nVALIDATE "Widget"\n'
              'CALCULATE "Widget" USING "EF v3.1"\nRESULT IMPACTS')
    assert r.ok, r.errors
    assert r.data[-1]["result"]["rows"] == before.data[-1]["result"]["rows"]


def test_find_parameter_gives_the_keys_every_find_gives(s, c):
    assert s.run(SETUP + BRIDGES + f'''PARAMETER steel_kg = 2
MAKE PROCESS "P"
  OUTPUT MAKE FLOW "P", 1, kg, PRODUCT
  INPUT USE PROCESS "{B_STEEL}", steel_kg, kg
END PROCESS''').ok
    got = s.run("FIND PARAMETER").data[-1]["result"]
    assert got["type"] == "PARAMETER"
    assert "steel_kg" in [e["name"] for e in got["entities"]]


# ── found writing the knowledge base (03/12/2026) ────────────

def test_clearing_a_folder_deletes_the_system_of_a_renamed_process(s, c):
    r = s.run(SETUP + BRIDGES + '''SET FOLDER "00: Tutorial"
SET FLOW FOLDER "00: Tutorial"
MAKE PROCESS "Light bracket"
  OUTPUT MAKE FLOW "Light bracket", 1, kg, PRODUCT
  INPUT USE PROCESS "''' + B_STEEL + '''", 1, kg
END PROCESS
MAKE SYSTEM "Light bracket"
RENAME PROCESS "Light bracket" AS "Lighter bracket"''')
    assert r.ok, r.errors
    r = s.run('CONFIRM DELETE ON\nDELETE FOLDER "00: Tutorial" WITH CONTENTS')
    assert r.ok, r.errors
    assert not named(c, o.ProductSystem, "Light bracket")
    assert not named(c, o.Process, "Lighter bracket")


def test_validate_fails_a_system_whose_process_was_deleted(s, c):
    assert s.run(WIDGET + 'MAKE SYSTEM "Widget"').ok
    p, = named(c, o.Process, "Widget")
    c.delete(p)                     # deleted outside olcaBASIC
    r = s.run('VALIDATE "Widget"')
    assert "Did not pass" in r.text and "not in the database" in r.text
    r = s.run('CALCULATE "Widget" USING "EF v3.1"')
    assert not r.ok


def test_validate_fails_a_system_with_no_reference_process(s, c):
    assert s.run(WIDGET + 'MAKE SYSTEM "Widget"').ok
    ps, = named(c, o.ProductSystem, "Widget")
    ps.ref_process = None          # as openLCA leaves it
    r = s.run('VALIDATE "Widget"')
    assert "Did not pass" in r.text and "no reference process" in r.text
