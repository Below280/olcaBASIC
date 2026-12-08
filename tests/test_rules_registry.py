"""The rule registry (0.6): every refusal by a rule names it, and every
name used in the code is in the registry."""

import pathlib
import re

import pytest

import shortcut_cases as sc
from olcabasic import Session, rules
from olcabasic.workflows.epd import EpdWorkflow

# the rule each shortcut case is refused by
EXPECTED = {
    "background process straight in a process": "BR-01",
    "background process added with EDIT PROCESS": "BR-01",
    "background process added with LINK": "BR-01",
    "background process straight in an EPD module": "BR-01",
    "a process name that several processes share": "NM-01",
    "a flow name that several flows share": "NM-02",
    "a method name that is nearly right": "NM-03",
    "a changed block run again": "CB-01",
    "a changed block that would make a new flow": "CB-01",
    "a bridge block that now names another provider": "CB-02",
    "a calculation on a stale system": "ST-01",
    "a calculation after a failed VALIDATE": "VA-01",
    "a failed VALIDATE, then RESET": "VA-01",
    "a failed VALIDATE, then a new session": "VA-01",
    "an input added, then RESET": "ST-01",
    "an input added, then a new session": "ST-01",
    "a module using another module's process": "EPD-08",
    "EPD CHECK SKIP under a programme": "EPD-15",
    "consumption-mix electricity in A3": "EPD-14",
    "a proxy share over 10%": "EPD-16",
    "the C and D exemption with biogenic carbon": "EPD-04",
    "an OUTPUT that creates a flow by itself": "FL-01",
    "a new emission with no characterisation factor": "FA-01",
    "Monte Carlo with nothing uncertain": "UN-01",
    "allocation without factors": "AL-01",
    "PARAMETERISE ... ALL": "PE-01",
    "editing a method olcaBASIC did not make": "PE-02",
    "editing such a method with CONFIRM": "PE-02",
    "SENSITIVITY without BY": "DF-01",
    "MAKE FLOW without a database family": "DF-02",
}


@pytest.fixture(autouse=True)
def fixed_date(monkeypatch):
    monkeypatch.setattr(EpdWorkflow, "today", staticmethod(lambda: sc.TODAY))


def test_every_case_has_an_expected_rule():
    assert set(EXPECTED) == {c.key for c in sc.CASES}


@pytest.mark.parametrize("case", sc.CASES, ids=[c.key for c in sc.CASES])
def test_the_refusal_names_its_rule(case):
    client = sc.database(case.database)
    session = Session(client=client)
    try:
        reply = sc.play(case, client, session,
                        lambda code: session.run(code).to_dict())
    finally:
        session.close()
    assert reply["errors"][0].get("rule") == EXPECTED[case.key]


def test_every_rule_id_in_the_code_is_in_the_registry():
    root = pathlib.Path(rules.__file__).parent
    used = set()
    for f in root.rglob("*.py"):
        if f.name == "rules.py":
            continue
        used |= set(re.findall(r'rule="([A-Z]+-\d+)"|"rule": "([A-Z]+-\d+)"',
                               f.read_text(encoding="utf-8"))
                    and [a or b for a, b in re.findall(
                        r'rule="([A-Z]+-\d+)"|"rule": "([A-Z]+-\d+)"',
                        f.read_text(encoding="utf-8"))] or [])
    assert used, "no rule IDs found in the code"
    assert used <= set(rules.BY_ID), sorted(used - set(rules.BY_ID))


def test_registry_entries_are_complete():
    ids = [r.id for r in rules.RULES]
    assert len(ids) == len(set(ids))
    for r in rules.RULES:
        assert r.category in (rules.REFUSES, rules.CHECKS, rules.PROTECTS)
        assert r.source in (rules.BELOW280, rules.OPENLCA, rules.STANDARD)
        assert r.rule and r.where and r.in_v1 and r.group
        # the database's own protections are never relaxed
        if r.category == rules.PROTECTS:
            assert not r.relaxable


def test_an_ordinary_error_has_no_rule():
    reply = Session(client=sc.database("standard")).run(
        'FIND PROCES "x"').to_dict()
    assert reply["errors"] and "rule" not in reply["errors"][0]


def test_help_rules_lists_every_rule_and_one_rule_alone():
    from olcabasic import registry
    text = registry.render("RULES")
    for r in rules.RULES:
        assert r.id in text
    one = registry.render('RULE "br-01"')
    assert "BR-01" in one and "NM-01" not in one
    assert "There is no rule" in registry.render("RULE ZZ-1")


def test_the_printed_error_names_the_rule():
    case = next(c for c in sc.CASES if c.key == "an OUTPUT that creates a "
                "flow by itself")
    client = sc.database(case.database)
    session = Session(client=client)
    for step in case.setup:
        session.run(step) if isinstance(step, str) else step(client, session)
    result = session.run(case.program)
    assert "(rule FL-01)" in result.text
    assert "(rule" not in result.errors[0]["message"]


def test_no_database_open_is_said_so(monkeypatch):
    """openLCA's IPC server answering with no database open looked like
    an unknown database family (0.6.0)."""
    client = sc.database("standard")
    session = Session(client=client)
    engine = session.bridge.engine
    monkeypatch.setattr(type(engine), "database_family",
                        property(lambda self: "unknown"))
    monkeypatch.setattr(client, "get_descriptors", lambda cls: [])
    r = session.run('SET PROCESS FOLDER "00: T"\n'
                    'MAKE FLOW "x", kg, PRODUCT')
    assert not r.ok
    assert "no database is open" in r.errors[0]["message"]
    assert "rule" not in r.errors[0]
