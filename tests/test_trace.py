"""The trace (0.6): one JSON object a line, recording each run, each
top-level line with its outcome, the rule that refused, validations
with their time and the calculations, without changing what runs."""

import json

from olcabasic import Session
from olcabasic.trace import Tracer
from test_interpreter_lca import WIDGET

EF = "EF v3.1"


def records(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def test_no_trace_unless_asked(client, tmp_path, monkeypatch):
    monkeypatch.delenv("OLCABASIC_TRACE", raising=False)
    s = Session(client=client)
    assert s.tracer is None
    assert s.run('PRINT 1').ok


def test_a_run_is_traced(client, tmp_path):
    path = tmp_path / "trace.jsonl"
    s = Session(client=client, trace=str(path))
    assert s.run(WIDGET).ok
    r = s.run(f'CALCULATE "Widget" USING "{EF}"')
    assert r.ok, r.errors
    recs = records(path)
    kinds = [x["event"] for x in recs]
    assert kinds[0] == "start" and recs[0]["versions"]["olcabasic"]
    assert kinds.count("run") == 2 and kinds.count("run_end") == 2
    lines = [x for x in recs if x["event"] == "line"]
    assert all(x["outcome"] == "ok" for x in lines)
    assert any(x["command"] == "Calculate" for x in lines)
    calc = [x for x in recs if x["event"] == "calculation"]
    assert calc and calc[0]["call"] == "calculate"
    assert any(i.get("amount") is not None for i in calc[0]["impacts"])
    # the first calculation of a system validates it, timed on its own
    val = [x for x in recs if x["event"] == "validate"]
    assert val and val[0]["why"] == "before calculating"
    assert "seconds" in val[0] and val[0]["valid"] is True
    # times only go up
    ts = [x["t"] for x in recs]
    assert ts == sorted(ts)


def test_a_refusal_is_traced_with_its_rule(client, tmp_path):
    path = tmp_path / "trace.jsonl"
    s = Session(client=client, trace=str(path))
    r = s.run('SET PROCESS FOLDER "00: T"\nMAKE PROCESS "Odd"\n'
              '  OUTPUT USE FLOW "no such flow anywhere", 1, kg\n'
              'END PROCESS')
    assert not r.ok
    recs = records(path)
    rule = [x for x in recs if x["event"] == "rule"]
    assert rule and rule[0]["rule"] == "FL-01"
    assert rule[0]["outcome"] == "refused" and rule[0]["line"] == 3
    bad = [x for x in recs if x["event"] == "line" and x["outcome"] != "ok"]
    assert bad[-1]["rule"] == "FL-01"
    end = [x for x in recs if x["event"] == "run_end"][-1]
    assert end["ok"] is False and end["errors"][0]["rule"] == "FL-01"


def test_the_environment_names_the_file_and_the_context(client, tmp_path,
                                                         monkeypatch):
    path = tmp_path / "env.jsonl"
    monkeypatch.setenv("OLCABASIC_TRACE", str(path))
    monkeypatch.setenv("OLCABASIC_TRACE_CONTEXT",
                       '{"run_id": "r1", "arm": "C", "task": "T01"}')
    s = Session(client=client)
    assert s.run("PRINT 2").ok
    start = records(path)[0]
    assert start["context"] == {"run_id": "r1", "arm": "C", "task": "T01"}


def test_the_trace_does_not_change_what_runs(tmp_path):
    import shortcut_cases as sc
    code = WIDGET + f'\nCALCULATE "Widget" USING "{EF}"'
    a = Session(client=sc.database("standard")).run(code).to_dict()
    b = Session(client=sc.database("standard"),
                trace=str(tmp_path / "t.jsonl")).run(code).to_dict()
    assert a["ok"] and b["ok"], (a["errors"], b["errors"])
    assert a["text"] == b["text"] and a["warnings"] == b["warnings"]


def test_writes_the_database_and_system_ids_are_traced(tmp_path):
    import shortcut_cases as sc
    path = tmp_path / "w.jsonl"
    s = Session(client=sc.database("standard"), trace=str(path))
    assert s.run(WIDGET + f'\nCALCULATE "Widget" USING "{EF}"').ok
    recs = records(path)
    db = [x for x in recs if x["event"] == "database"]
    assert len(db) == 1 and db[0]["processes"] > 0
    assert len(db[0]["fingerprint"]) == 64
    writes = [x for x in recs if x["event"] == "write"]
    made = {(w["type"], w["name"]) for w in writes if w["op"] == "create"}
    assert ("Process", "Widget") in made
    systems = [w for w in writes if w["type"] == "ProductSystem"]
    assert systems and systems[0]["id"]
    calc = [x for x in recs if x["event"] == "calculation"][0]
    assert calc["system_id"] == systems[-1]["id"]
    assert all(w["line"] > 0 for w in writes)
    # an edit is an update, a deletion a delete
    s.run('EDIT PROCESS "Widget"\n  SET DESCRIPTION "x"\nEND EDIT\n'
          'CONFIRM DELETE ON\nDELETE SYSTEM "Widget"')
    later = [x for x in records(path) if x["event"] == "write"][len(writes):]
    ops = {(w["op"], w["type"]) for w in later}
    assert ("update", "Process") in ops
    assert any(op == "delete" for op, _ in ops)


def test_the_same_database_gives_the_same_fingerprint(tmp_path):
    import shortcut_cases as sc
    from olcabasic.trace import database_record
    a = Session(client=sc.database("standard"))
    b = Session(client=sc.database("standard"))
    fa = database_record(a.bridge.engine)["fingerprint"]
    assert fa == database_record(b.bridge.engine)["fingerprint"]
    a.run('SET PROCESS FOLDER "00: T"\nMAKE FLOW "new thing", kg, PRODUCT')
    a.bridge.engine._cache.clear()
    assert database_record(a.bridge.engine)["fingerprint"] != fa
