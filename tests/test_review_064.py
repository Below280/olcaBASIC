"""0.6.4: the fixes from Gemini's Master Fix Specification (December
2026), one or more tests each. All data here is synthetic."""

import json
import uuid

import pytest
import olca_schema as o

from olcabasic import Session
from olcabasic.background import in_folder
from olcabasic.engine.validators import validate_category
from olcabasic.trace import CALCULATIONS, TracingClient
from test_interpreter_lca import SETUP, WIDGET, B_ELEC

EF = "EF v3.1"
BG = "C:Test manufacturing"


@pytest.fixture
def session(client):
    s = Session(client=client)
    assert s.run(SETUP).ok
    return s


def ok(session, code):
    r = session.run(code)
    assert r.ok, f"{r.errors}\n{r.text}"
    return r


def err(session, code):
    r = session.run(code)
    assert not r.ok, r.text
    return r.errors[0]


def engine_of(session):
    return session.bridge.engine


# ── 1: background actors and folders ─────────────────────────

def bg_actor(client, name="Background maker"):
    client.put(o.Actor(id=str(uuid.uuid4()), name=name, category=BG))
    return name


@pytest.mark.parametrize("code", [
    'MOVE ACTOR "Background maker" TO "00: Test"',
    'DELETE ACTOR "Background maker"',
    'EDIT ACTOR "Background maker"\n  CITY "York"\nEND EDIT',
])
def test_background_actors_are_not_changed(session, client, code):
    bg_actor(client)
    e = err(session, code)
    assert e["rule"] == "DB-02" and "background data" in e["message"]
    a = client.by_name(o.Actor, "Background maker")[0]
    assert a.category == BG and a.city is None


def test_own_actors_still_move(session, client):
    ok(session, 'MAKE ACTOR "Mine"\nEND ACTOR')
    ok(session, 'MOVE ACTOR "Mine" TO "00: Elsewhere"')
    assert client.by_name(o.Actor, "Mine")[0].category == "00: Elsewhere"


def test_edit_process_does_not_move_into_background(session, client):
    ok(session, WIDGET)
    e = err(session, f'EDIT PROCESS "Widget"\n  SET CATEGORY "{BG}"\nEND EDIT')
    assert e["rule"] == "DB-01"
    w = client.by_name(o.Process, "Widget")[0]
    assert w.category == "00: Test"


def test_an_unreadable_descriptor_refuses(session, client, monkeypatch):
    ok(session, WIDGET)
    monkeypatch.setattr(type(client), "get_descriptor",
                        lambda self, cls, uid: None)
    e = err(session, 'EDIT PROCESS "Widget"\n  SET DESCRIPTION "x"\nEND EDIT')
    assert e["rule"] == "DB-02" and "could not be read" in e["message"]


# ── 2: IMPORT ────────────────────────────────────────────────

def test_import_writes_nothing_new_into_background(session, client,
                                                   tmp_path):
    path = tmp_path / "bg.json"
    path.write_text(json.dumps({
        "@type": "Actor", "@id": str(uuid.uuid4()), "name": "Planted",
        "category": BG}))
    e = err(session, f'IMPORT "{path.as_posix()}"')
    assert e["rule"] == "DB-01" and "Nothing was imported" in e["message"]
    assert not client.by_name(o.Actor, "Planted")


def test_import_overwrite_marks_systems_out_of_date(session, client,
                                                    tmp_path):
    ok(session, WIDGET + f'VALIDATE "Widget"\nCALCULATE "Widget" USING "{EF}"')
    w = client.by_name(o.Process, "Widget")[0].to_dict()
    w["description"] = "changed in the file"
    path = tmp_path / "w.json"
    path.write_text(json.dumps(w))
    r = ok(session, f'IMPORT "{path.as_posix()}" OVERWRITE')
    assert "now out of date" in r.text
    e = err(session, f'CALCULATE "Widget" USING "{EF}"')
    assert "out of date" in e["message"]


# ── 3: DELETE when the systems can't be read ─────────────────

def test_delete_process_refused_when_its_systems_cannot_be_read(
        session, client, monkeypatch):
    ok(session, WIDGET + 'DELETE SYSTEM "Widget"')
    monkeypatch.setattr(type(engine_of(session)), "systems_containing",
                        lambda self, pid: {"error": "IPC timed out"})
    e = err(session, 'DELETE PROCESS "Widget"')
    assert e["rule"] == "DB-04"
    assert client.by_name(o.Process, "Widget")


# ── 5: a raw FORMULA in UPDATE makes its global parameter ────

def test_update_with_a_raw_formula_makes_the_global(session, client):
    ok(session, WIDGET)
    ok(session, 'PARAMETER k = 3\nEDIT PROCESS "Widget"\n'
                f'  UPDATE INPUT "{B_ELEC}" FORMULA "k * 2"\n'
                'END EDIT')
    assert any(p.name == "k" for p in client.store["Parameter"].values())


# ── 6: CALCULATE PROJECT; the trace ──────────────────────────

def test_calculate_project_refused_when_its_systems_cannot_be_read(
        session, monkeypatch):
    monkeypatch.setattr(type(engine_of(session)), "project_systems",
                        lambda self, ref: {"error": "IPC timed out"})
    e = err(session, 'CALCULATE PROJECT "Anything"')
    assert e["rule"] == "VA-02"


def test_a_project_calculation_is_traced():
    assert "calculate_project" in CALCULATIONS


# ── 7, 8: fail closed ────────────────────────────────────────

def test_use_flow_refused_when_its_makers_cannot_be_read(session, client,
                                                         monkeypatch):
    def boom(self, ref):
        raise RuntimeError("IPC timed out")
    monkeypatch.setattr(type(client), "get_providers", boom)
    e = err(session, 'MAKE PROCESS "Gadget"\n'
                     '  OUTPUT MAKE FLOW "Gadget", 1, kg, PRODUCT\n'
                     '  INPUT USE FLOW "test steel, low-alloyed", 1, kg\n'
                     'END PROCESS')
    assert e["rule"] == "BR-02"


def test_validate_fails_when_the_bridge_rule_cannot_be_read(
        session, monkeypatch):
    ok(session, WIDGET)
    monkeypatch.setattr(type(engine_of(session)), "system_unbridged",
                        lambda self, sid, folders=None: {"error": "timed out"})
    r = session.run('VALIDATE "Widget"')
    assert "did not pass" in r.text and "could not be read" in r.text


# ── 9: FA-01 in a new session ────────────────────────────────

def test_a_flow_without_a_factor_is_refused_in_a_new_session(client):
    first = Session(client=client)
    ok(first, WIDGET.replace(
        'END PROCESS',
        '  OUTPUT MAKE FLOW "Mystery gas", 0.1, kg TO AIR\nEND PROCESS'))
    second = Session(client=client)
    e = err(second, f'CALCULATE "Widget" USING "{EF}"')
    assert e["rule"] == "FA-01" and "Mystery gas" in e["message"]


# ── 10: an EPD is reset by any change ────────────────────────

def test_mark_stale_resets_the_epd(session):
    class Epd:
        reset = 0

        def _reset_progress(self):
            Epd.reset += 1
    interp = session.interpreter
    ok(session, WIDGET)
    interp.runtime.epd = Epd()
    try:
        interp._mark_stale(client_widget_id(session), "Widget", "LINK")
    finally:
        interp.runtime.epd = None
    assert Epd.reset >= 1


def client_widget_id(session):
    return session.bridge.engine.client.by_name(o.Process, "Widget")[0].id


# ── 12: folders by whole names ───────────────────────────────

def test_folders_match_by_whole_names():
    assert in_folder("00: Model/Bridges", "00: Model")
    assert in_folder("00: model", "00: Model ")
    assert in_folder("anything", "")
    assert not in_folder("000: Model 2", "00: Model")
    assert not in_folder("00: Model 2/Bridges", "00: Model")


def test_a_process_in_a_longer_folder_is_not_reused(session, client):
    ok(session, 'SET PROCESS FOLDER "00: Test 2"\n' + WIDGET.replace(
        'SET PROCESS FOLDER "00: Test"', 'SET PROCESS FOLDER "00: Test 2"'))
    ok(session, WIDGET)
    folders = sorted(p.category for p in client.by_name(o.Process, "Widget"))
    assert folders == ["00: Test", "00: Test 2"]


# ── 13: a wrong target unit leaves no system ─────────────────

def test_a_wrong_target_unit_leaves_no_system(session, client):
    ok(session, WIDGET.replace('MAKE SYSTEM "Widget"\n', ""))
    before = len(client.store.get("ProductSystem", {}))
    done = engine_of(session).create_product_system("Widget",
                                                    target_unit="kWh")
    assert "error" in done
    assert len(client.store.get("ProductSystem", {})) == before


# ── 17: renames and RUN ──────────────────────────────────────

def test_a_flow_rename_is_not_a_process_rename(session):
    interp = session.interpreter
    interp._remember_rename("flow", "Thing", "Thing (2)")
    assert interp._renamed("flow", "Thing") == "Thing (2)"
    assert interp._renamed("process", "Thing") == "Thing"


def test_run_stops_at_a_parse_error_in_the_file(session, tmp_path):
    bad = tmp_path / "bad.olca"
    bad.write_text('PRINT "one"\nPRINT (\n')
    r = session.run(f'RUN "{bad.as_posix()}"\nPRINT "after"')
    assert not r.ok
    assert "parse error" in r.errors[0]["message"]
    assert "after" not in r.text


# ── 18: folder paths ─────────────────────────────────────────

@pytest.mark.parametrize("path", ["a/./b", "../x", "a/..", "a\\b", "a\tb"])
def test_bad_folder_paths(path):
    assert validate_category(path)


def test_good_folder_paths():
    assert validate_category("00: Model/Bridges") is None
    assert validate_category("00: Model/v1.2") is None


# ── tags ─────────────────────────────────────────────────────

def test_a_changed_block_pauses_under_its_rule(session):
    ok(session, WIDGET)
    e = err(session, WIDGET.replace("0.8, kg", "0.9, kg").replace(
        'MAKE PROCESS "Widget"', 'MAKE PROCESS "Widget" IF EXISTS PAUSE'))
    assert e["rule"] == "CB-01"


# ── the trace records raw writes ─────────────────────────────

def test_the_trace_records_raw_deletes():
    written = []

    class Tracer:
        def write(self, kind, **kw):
            written.append((kind, kw))

    class Raw:
        def rpc_call(self, method, params=None):
            return None, None

    t = TracingClient(Raw(), Tracer(), lambda: 7)
    t.rpc_call("data/delete", {"@type": "Category", "@id": "c1"})
    t.rpc_call("data/get", {"@type": "Process", "@id": "p1"})
    assert written == [("write", {"line": 7, "op": "delete",
                                  "type": "Category", "id": "c1",
                                  "name": None})]


# ── 4: an EPD's provider rules hold for LINK and EDIT ────────

def test_link_across_epd_modules_is_refused():
    from fake_client import add_epd_methods, seed_ecoinvent_like
    import test_epd_toolkit as t
    client = add_epd_methods(seed_ecoinvent_like())
    s = Session(client=client)
    assert s.run('DATABASE FAMILY "ecoinvent"').ok
    t.build(s, client)
    e = err(s, 'LINK PROCESS "A1 | Forestry and sawing" TO PROCESS '
               '"A3 | Kilning and planing" WITH 1, kg')
    assert e["rule"] == "EPD-08"
    e = err(s, 'EDIT PROCESS "A3 | Kilning and planing"\n'
               '  ADD INPUT USE PROCESS "A1 | Forestry and sawing", 1, kg\n'
               'END EDIT')
    assert e["rule"] == "EPD-08"


# ── a dry run catches a background folder named outright ─────

@pytest.mark.parametrize("code, said", [
    ('SET PROCESS FOLDER "C:Manufacturing"', "SET FOLDER refused"),
    ('MOVE PROCESS "x" TO "11: Crops"', "MOVE refused"),
    ('MAKE FLOW "x", kg, PRODUCT FOLDER "A:Agriculture"',
     "MAKE FLOW refused"),
])
def test_a_dry_run_refuses_a_background_folder(code, said):
    r = Session(offline=True).run(code, dry_run=True).to_dict()
    assert r["errors"] and said in r["errors"][0]["message"]
    assert "(rule DB-01)" in r["errors"][0]["message"]


def test_a_dry_run_lets_a_model_folder_through():
    r = Session(offline=True).run('SET PROCESS FOLDER "00: Mine"',
                                  dry_run=True).to_dict()
    assert not r["errors"]


def test_a_dry_run_lists_edit_system_as_a_write(session):
    r = session.run('EDIT SYSTEM "Widget"\n  SET DESCRIPTION "x"\nEND EDIT',
                    dry_run=True).to_dict()
    assert "EDIT SYSTEM" in r["text"] and "Would write" in r["text"]
