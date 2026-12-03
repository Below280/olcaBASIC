"""
Live tests: rebuild the reference model in openLCA and check that every
result matches what the v1.16.0 engine produced before the rebuild.

They need openLCA running with the IPC server on port 8080 and a
database a baseline was captured from, and they are run with

    pytest -m live

A baseline holds results derived from licensed data, so none is in this
repository. Baselines are found through the OLCA_LIVE_BASELINE
environment variable (one file), or by looking in the parent folders
for REBUILD_PLAN/live_baseline.json and
REBUILD_PLAN_2/live_baseline_*.json. The one captured from the database
that is open is used; if none matches, the tests skip and say why.

Everything the tests create goes in the folder "00: olcaBASIC live test"
and the product system and the process are deleted at the end. The
product flow is deleted too if OLCA_LIVE_DELETE_FLOW=1 is set (slow: see
the fixture). The global parameter the model uses stays: openLCA
parameters have no folder and olcaBASIC has no command to delete one.
"""

import os
import re

import pytest

from live_support import see_through

pytestmark = pytest.mark.live

# The fixtures (runner, baseline, names, tol, live) are in conftest.py:
# the reference model is built once for the whole live run.


def close(a, b, tol):
    if a == b:
        return True
    if a is None or b is None:
        return False
    return abs(a - b) <= tol * max(abs(a), abs(b))


def rename(text, baseline, names):
    """Baseline text with the reference names swapped for the test names."""
    ref = baseline["reference_names"]
    for key in ("name", "folder", "param"):
        text = text.replace(ref[key], names[key])
    return text


def test_process_matches_the_baseline(live, baseline, names):
    found = live.engine.search_processes(names["name"])["processes"]
    assert len(found) == 1
    # The baseline was captured before bridges were required: each
    # input is compared with what its bridge passes on.
    got = see_through(live.engine,
                      live.engine.get_process_details(found[0]["id"]))
    assert len(live.bridges) == sum(
        1 for ex in got["exchanges"] if ex["is_input"])
    want = baseline["process_details"]
    assert got["category"] == names["folder"]

    def exchanges(details, swap):
        """Exchange rows with auto-parameter formulas replaced by their
        values. (Auto-parameter names contain part of the product's
        name, which differs between the reference and the test model.)"""
        values = {p["name"]: p["value"] for p in details["parameters"]}
        rows = set()
        for ex in details["exchanges"]:
            formula = ex["formula"] or ""
            flow = ex["flow"]
            amount = values.get(formula, formula)
            if swap:
                flow = rename(flow, baseline, names)
                if isinstance(amount, str):
                    amount = rename(amount, baseline, names)
            rows.add((flow, amount, ex["unit"], bool(ex["is_input"]),
                      bool(ex["is_qref"]), ex["provider"]))
        return rows

    assert exchanges(got, False) == exchanges(want, True)
    assert (sorted(p["value"] for p in got["parameters"])
            == sorted(p["value"] for p in want["parameters"]))


def test_system_validates_like_the_baseline(live, baseline, names):
    got = live.engine.validate_system(names["name"])
    want = baseline["validate"]
    assert got["valid"] == want["valid"]
    assert got["summary"] == want["summary"]
    # The number of process links must be the same. The parameter count
    # is not compared: openLCA lists every global parameter in the
    # database with each system, and the test model adds one.
    # 0.4.0: the model has one more link for each bridge (the bridge to
    # its provider), and nothing else may differ.
    def links(result, extra=0):
        found = [f["message"] for f in result["findings"]
                 if f["check"] in ("links_present", "no_links")]
        assert len(found) == 1
        number = int(re.search(r"has (\d+) process links", found[0]).group(1))
        return number + extra

    assert links(got) == links(want, extra=len(live.bridges))


def test_flow_in_use_cannot_be_deleted(live, names):
    """DELETE FLOW must refuse while the process still uses the flow."""
    result = live.session.run(f'CONFIRM DELETE ON\nDELETE FLOW "{names["name"]}"')
    assert not result.ok
    assert "is still used by" in result.errors[0]["message"]
    found = live.engine.search_flows(names["name"])["flows"]
    assert len(found) == 1


def test_near_miss_method_name_is_refused(live, baseline, names):
    miss = baseline.get("near_miss_method",
                        {"typed": "EF 3.1", "offered": "EF v3.1"})
    result = live.session.run(
        f'CALCULATE "{names["name"]}" USING "{miss["typed"]}"')
    assert not result.ok
    assert (f"No impact method is called '{miss['typed']}'"
            in result.errors[0]["message"])
    assert f'"{miss["offered"]}"' in result.errors[0]["hint"]


def test_ambiguous_background_name_is_refused(live, baseline):
    """The electricity market exists once per location: without
    LOCATION the program must stop and list them."""
    ambiguous = baseline["program_template"].split("USE PROCESS ")[1].split('"')[1]
    result = live.session.run(
        'SET PROCESS FOLDER "00: olcaBASIC live test"\n'
        'MAKE PROCESS "olcaBASIC live test ambiguity"\n'
        '  OUTPUT MAKE FLOW "olcaBASIC live test ambiguity", 1, kg, PRODUCT\n'
        f'  INPUT USE PROCESS "{ambiguous}", 1, kWh\n'
        'END PROCESS')
    assert not result.ok
    error = result.errors[0]
    assert error["line"] == 4 and "matches" in error["message"]
    assert "LOCATION" in error["hint"]
    # nothing was written: not the process, not its flow
    assert live.engine.search_processes(
        "olcaBASIC live test ambiguity")["total_matches"] == 0
    assert live.engine.search_flows(
        "olcaBASIC live test ambiguity")["count"] == 0


def test_calculate_matches_the_baseline(live, baseline, names, tol):
    """Every method the baseline holds (EF v3.1 and IPCC 2021 for the
    ecoinvent test database; EN15804+A2 for the EN 15804 add-on)."""
    assert baseline["calculate"]
    for method, want in baseline["calculate"].items():
        got = live.run(f'CALCULATE "{names["name"]}" USING "{method}"')
        assert got["method"] == want["method"]
        got_by = {i["category"]: i for i in got["impacts"]}
        want_by = {i["category"]: i for i in want["impacts"]}
        assert set(got_by) == set(want_by)
        for cat, w in want_by.items():
            g = got_by[cat]
            assert g["unit"] == w["unit"], cat
            assert close(g["amount"], w["amount"], tol), (
                f"{method} / {cat}: {g['amount']!r} is not {w['amount']!r}")


def live_parameter(live, names, ref_param, baseline):
    """The live model's name for a parameter of the baseline. A global
    keeps its name. An automatic parameter (pNN_process__input_unit) is
    named after its input, which is now a bridge, so it is found by its
    number: the inputs are in the same order."""
    m = re.match(r"p(\d\d)_", ref_param)
    if not m:
        return rename(ref_param, baseline, names)
    found = live.engine.search_processes(names["name"])["processes"]
    details = live.engine.get_process_details(found[0]["id"])
    hits = [p["name"] for p in details["parameters"]
            if p["name"].startswith(m.group(0))]
    assert len(hits) == 1, (ref_param, hits)
    return hits[0]


def test_sensitivity_matches_the_baseline(live, baseline, names, tol):
    spec = baseline["sensitivity"]
    params = [live_parameter(live, names, p, baseline)
              for p in spec["parameters"]]
    vary = "\n".join(f"  VARY {p}" for p in params)
    got = live.run(
        f'SENSITIVITY ON "{names["name"]}" USING "{spec["method"]}" '
        f'BY {spec["variation_pct"]}%\n{vary}\nEND SENSITIVITY')
    want = spec["result"]
    assert got["tested"] == params and got["missing"] == []
    for cat, w in want["baseline"].items():
        assert close(got["baseline"][cat]["amount"], w["amount"], tol), cat
    for ref_param, w in want["sensitivity"].items():
        g = got["sensitivity"][live_parameter(live, names, ref_param,
                                              baseline)]
        assert close(g["baseline_value"], w["baseline_value"], tol)
        for side in ("minus", "plus"):
            assert set(g[side]) == set(w[side])
            for cat, amount in w[side].items():
                assert close(g[side][cat], amount, tol), (
                    f"{ref_param} {side} / {cat}: {g[side][cat]!r} is not "
                    f"{amount!r}")


@pytest.mark.slow
def test_contribution_matches_the_baseline(live, baseline, names, tol):
    """Slow: the engine asks openLCA about every process in the system
    (about six minutes on the ecoinvent test database)."""
    spec = baseline["contribution"]
    want = spec["result"]
    # RESULT CONTRIBUTION ranks processes by everything upstream of them,
    # so a bridge sits in the list beside the process it passes on, with
    # the same amount, and the system's own process heads it. The
    # baseline (taken with CONTRIBUTION, removed in 0.5.1) has no
    # bridges: ask for more rows and leave the extras out before
    # comparing.
    top = spec["top"] + len(live.bridges) + 1
    live.run(f'CALCULATE "{names["name"]}" USING "{spec["method"]}"')
    got = {"categories": {}}
    for cat in spec["categories"]:
        r = live.run(f'RESULT CONTRIBUTION BY PROCESS CATEGORY "{cat}" '
                     f'TOP {top}')
        rows = [{"process": x["process"], "amount": x["amount"],
                 "pct": x["share_pct"]} for x in r["rows"]]
        first = (want["categories"].get(cat, {}).get("contributors")
                 or [{}])[0].get("process")
        if first != names["name"]:
            rows = [x for x in rows if x["process"] != names["name"]]
        got["categories"][cat] = {"total": r["total"], "unit": r["unit"],
                                  "contributors": rows}
    assert set(got["categories"]) == set(want["categories"])
    for cat, w in want["categories"].items():
        g = got["categories"][cat]
        assert close(g["total"], w["total"], tol), cat
        assert g["unit"] == w["unit"]
        g["contributors"] = [c for c in g["contributors"]
                             if c["process"] not in live.bridges
                             ][:len(w["contributors"])]
        assert len(g["contributors"]) == len(w["contributors"]), cat
        gs, ws = g["contributors"], w["contributors"]
        # Every amount, in rank order, matches to the tolerance.
        for gc, wc in zip(gs, ws):
            assert close(gc["amount"], wc["amount"], tol), (
                f"{cat} / {wc['process']}: {gc['amount']!r} is not "
                f"{wc['amount']!r}")
            assert abs(gc["pct"] - wc["pct"]) <= 0.011, cat
        # Every name matches. Processes whose amounts are equal to the
        # tolerance may come in either order: a market with one supplier
        # passes on everything upstream of it, so the two tie, and which
        # is ranked first is floating-point noise (seen on 12/11/2026:
        # 1.384078928112377e-08 against 1.3840789281123769e-08).
        i = 0
        while i < len(ws):
            j = i
            while j + 1 < len(ws) and close(ws[j + 1]["amount"],
                                            ws[i]["amount"], tol):
                j += 1
            got_names = sorted((c["process"], c["flow"]) for c in gs[i:j + 1])
            want_names = sorted((rename(c["process"], baseline, names),
                                 rename(c["flow"], baseline, names))
                                for c in ws[i:j + 1])
            assert got_names == want_names, (cat, i, j)
            i = j + 1
