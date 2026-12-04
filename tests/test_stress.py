"""
What a hard stress run on 13-14/11/2026 found. Each case was a crash
(a Python error reaching the user), a hang, a rule that could be got
round, or something accepted that should not have been. Each now gives
a plain error, or works.
"""

import datetime

import olca_schema as o
import pytest

from fake_client import STEEL, seed_ecoinvent_like
from olcabasic import Session
from olcabasic.workflows.epd import EpdWorkflow
from test_interpreter_lca import B_STEEL, BRIDGES, SETUP, WIDGET

EF = "EF v3.1"


@pytest.fixture
def s(client):
    return Session(client=client)


def refused(r, *words):
    assert not r.ok, r.text
    text = r.errors[0]["message"] + " " + r.errors[0].get("hint", "")
    for w in words:
        assert w in text, f"{w!r} not in {text!r}"
    return text


# ── arithmetic and expressions ───────────────────────────────

@pytest.mark.parametrize("code, words", [
    ("PRINT 10^400", "too large for a number"),
    ("PRINT SQRT(-1)", "SQRT(-1) has no value"),
    ("PRINT LOG(0)", "LOG(0) has no value"),
    ('PRINT "a" * 3', "'*' cannot work on the text \"a\" and the number 3"),
    ('PRINT "a" - 1', "'-' cannot work on"),
    ('IF "a" < 1 THEN PRINT 1', "'<' cannot compare the text"),
    ('PRINT VAL("12abc")', "the text is not a number"),
    ("PRINT (-8) ^ 0.5", "has no real value"),
    ("PRINT " + "(" * 2000 + "1" + ")" * 2000, "nests too deeply"),
    ("PRINT " + "+".join(["1"] * 20000), "nests too deeply"),
])
def test_bad_arithmetic_is_a_plain_error(s, code, words):
    refused(s.run(code), words)


def test_string_functions(s):
    r = s.run('PRINT LEFT$("abcdef"; 2)\nPRINT RIGHT$("abcdef"; 3)\n'
              'PRINT MID$("abcdef"; 2; 3)\nPRINT INSTR("abcdef"; "cd")\n'
              'PRINT SGN(-4)')
    assert r.ok, r.errors
    assert r.text.split() == ["ab", "def", "bcd", "3", "-1"]


# ── programs that never end, and recursion ───────────────────

def test_a_while_loop_that_never_ends_is_stopped(s, monkeypatch):
    import olcabasic.interpreter as interp
    monkeypatch.setattr(interp, "LOOP_LIMIT", 1000)
    refused(s.run("LET i = 0\nWHILE 1\n  LET i = i + 1\nWEND"),
            "has run 1,000 times")


def test_a_huge_for_loop_is_refused_before_it_starts(s):
    refused(s.run("FOR i = 1 TO 1e12\nNEXT i"), "would run")


def test_a_sub_that_calls_itself_forever(s):
    refused(s.run("SUB F\n  F\nEND SUB\nF"), "calls itself")
    # and the session still works at the top level afterwards
    r = s.run("PARAMETER a = 1 UNCERTAINTY UNIFORM 0.5, 2")
    assert r.ok, r.errors


def test_call_name_calls_the_sub(s):
    r = s.run('SUB Hello\n  PRINT "hi"\nEND SUB\nCALL Hello')
    assert r.ok and "hi" in r.text


@pytest.mark.parametrize("code, words", [
    ("FUNCTION F(a; b)\n  F = a + b\nEND FUNCTION\nPRINT F(1)",
     "FUNCTION F takes 2 values (a, b), and was given 1"),
    ("FUNCTION F(a)\n  F = a\nEND FUNCTION\nPRINT F(1; 2)",
     "and was given 2"),
    ("SUB S(a)\n  PRINT a\nEND SUB\nS", "SUB S takes 1 value (a)"),
    ("mystery 1", "'mystery' is not a command"),
])
def test_calls_with_the_wrong_values(s, code, words):
    refused(s.run(code), words)


# ── text that came from somewhere else ───────────────────────

def test_a_byte_order_mark_is_ignored(s):
    assert s.run("﻿PRINT 1").ok


def test_a_doubled_quote_is_a_quote(s, client):
    r = s.run(SETUP + 'MAKE PROCESS "Bob""s widget"\n  OUTPUT MAKE FLOW '
              '"Bob""s widget", 1, kg, PRODUCT\nEND PROCESS')
    assert r.ok, r.errors
    assert client.by_name(o.Process, 'Bob"s widget')


# ── amounts and limits ───────────────────────────────────────

@pytest.mark.parametrize("amount, words", [
    ("0", "cannot be zero"), ("-1", "cannot be negative")])
def test_a_reference_amount_is_above_zero(s, amount, words):
    refused(s.run(SETUP + f'MAKE PROCESS "A"\n  OUTPUT MAKE FLOW "A", '
                          f'{amount}, kg, PRODUCT\nEND PROCESS'), words)


def test_an_infinite_amount_is_refused(s):
    refused(s.run(SETUP + 'MAKE PROCESS "A"\n  OUTPUT MAKE FLOW "A", 1, kg, '
                          'PRODUCT\n  OUTPUT "Carbon dioxide, fossil", '
                          '1e308*10, kg TO AIR\nEND PROCESS'),
            "too large for a number")


@pytest.mark.parametrize("tail, words", [
    ('CALCULATE "Widget" USING "' + EF + '"\nRESULT CONTRIBUTION BY PROCESS TOP 0',
     "TOP needs a number above 0"),
    (f'MONTECARLO "Widget" USING "{EF}" RUNS 100000000',
     "more than the limit of 100,000"),
    (f'SENSITIVITY ON "Widget" USING "{EF}" BY 150%\n  VARY elec\n'
     f'END SENSITIVITY', "down to zero or below"),
])
def test_limits(s, tail, words):
    refused(s.run(WIDGET + 'VALIDATE "Widget"\n' + tail), words)


def test_a_value_outside_its_own_range(s):
    refused(s.run("PARAMETER a = 10 UNCERTAINTY UNIFORM 1, 2"),
            "outside its own UNIFORM range 1 to 2")


@pytest.mark.parametrize("year", [0, 1899, datetime.date.today().year + 1])
def test_a_reference_year_is_a_real_year(s, year):
    refused(s.run(SETUP + f'MAKE PROCESS "T"\n  DATA PRIMARY SOURCE "x" '
                          f'PROVIDER "y" YEAR {year}\n  OUTPUT MAKE FLOW "T",'
                          f' 1, kg, PRODUCT\nEND PROCESS'),
            "is not a reference year")


def test_an_unknown_location_is_refused(s):
    refused(s.run(SETUP + 'MAKE PROCESS "T"\n  LOCATION "XX-NOPE"\n  OUTPUT '
                          'MAKE FLOW "T", 1, kg, PRODUCT\nEND PROCESS'),
            "No location has the code, name or UUID 'XX-NOPE'")


def test_a_flow_of_another_type_is_not_reused(s):
    refused(s.run(SETUP + 'MAKE FLOW "Q", kg, PRODUCT\nMAKE FLOW "Q", kg, '
                          'WASTE'), "already exists", "as a product flow")


# ── scenarios and sensitivity with a name that is not there ──

def test_a_scenario_with_a_parameter_the_system_lacks(s):
    refused(s.run(WIDGET + f'VALIDATE "Widget"\nSCENARIO "s"\n  PARAMETER nope = 1'
                           f'\nEND SCENARIO\nRUN SCENARIOS ON "Widget" USING'
                           f' "{EF}"'),
            "no input parameter called 'nope'")


def test_sensitivity_with_a_parameter_the_system_lacks(s, client):
    refused(s.run(WIDGET + f'VALIDATE "Widget"\nSENSITIVITY ON "Widget" '
                           f'USING "{EF}" BY 10%\n  VARY elec, nope\n'
                           f'END SENSITIVITY'),
            "no input parameter called 'nope'")


# ── EPD ──────────────────────────────────────────────────────

def test_an_epd_unit_that_openlca_does_not_know(monkeypatch):
    import test_epd_toolkit as t
    monkeypatch.setattr(EpdWorkflow, "today",
                        staticmethod(lambda: datetime.date(2026, 11, 12)))
    c = t.add_epd_methods(seed_ecoinvent_like())
    s = Session(client=c)
    s.run('DATABASE FAMILY "ecoinvent"')
    refused(s.run(t.block().replace("DECLARED UNIT 1, kg",
                                    "DECLARED UNIT 1, bananas")),
            "'bananas' is not a unit openLCA knows")


# ── the rules ────────────────────────────────────────────────

def test_deleting_a_bridge_a_system_uses_is_refused(s, client):
    assert s.run(WIDGET + 'VALIDATE "Widget"').ok
    refused(s.run(f'DELETE PROCESS "{B_STEEL}"'), 'product system "Widget"')


def test_calculating_a_background_process_on_its_own_is_allowed(s):
    """Looking at a background dataset's own results is not a breach of
    the bridge rule: there is no model of yours in it."""
    r = s.run(f'MAKE SYSTEM "{STEEL}"\nCALCULATE "{STEEL}" USING "{EF}"')
    assert r.ok, r.errors


def _epd_calculated(monkeypatch):
    import test_epd_toolkit as t
    monkeypatch.setattr(EpdWorkflow, "today",
                        staticmethod(lambda: datetime.date(2026, 11, 12)))
    c = t.add_epd_methods(seed_ecoinvent_like())
    s = Session(client=c)
    s.run('DATABASE FAMILY "ecoinvent"')
    r = s.run(t.PARAMS + t.block() + t.bridges(c) + t.modules() + t.STEPS)
    assert r.ok, r.text
    return s


def test_a_parameter_written_after_epd_calculate_sets_the_results_aside(
        monkeypatch, tmp_path):
    s = _epd_calculated(monkeypatch)
    r = s.run("UPDATE PARAMETER kiln_kwh = 99")
    assert "was calculated with the old value of kiln_kwh" in r.text
    refused(s.run(f'EPD DATA QUALITY\nEPD REPORT "{tmp_path / "r.csv"}"'),
            "needs the results")


def test_let_on_a_global_says_openlca_still_has_the_old_value(monkeypatch):
    s = _epd_calculated(monkeypatch)
    r = s.run("PARAMETER kiln_kwh = 99")
    assert r.ok
    assert "kiln_kwh is a global parameter in openLCA, where it is 2" in r.text


@pytest.mark.parametrize("folder, background", [
    ("C:Manufacturing/24:Manufacture of basic metals", True),
    ("E:Water supply; sewerage, waste management and remediation "
     "activities", True),
    ("31-33: Manufacturing", True), ("21: Mining", True),
    ("Recycled content cut-off", True),
    ("00: My model", False), ("00: olcaBASIC live test/Bridges", False),
    ("My model", False), ("Examples", False), ("", False),
])
def test_which_folders_are_background(folder, background):
    from olcabasic.background import is_background_folder
    assert is_background_folder(folder) is background


def test_a_dry_run_of_a_huge_expression(s):
    r = s.run("PRINT " + "+".join(["1"] * 20000), dry_run=True)
    assert not r.ok and "nests too deeply" in r.errors[0]["message"]


def test_include_with_no_name_or_a_folder(s, tmp_path):
    refused(s.run('INCLUDE ""'), "INCLUDE needs a file name")
    refused(s.run(f'INCLUDE "{tmp_path}"'), "is a folder")


def test_a_program_file_saved_by_notepad_in_cp1252(s, tmp_path):
    path = tmp_path / "old.baslca"
    path.write_bytes('PRINT "caf\xe9"\n'.encode("cp1252"))
    r = s.run(f'RUN "{path}"')
    assert r.ok and "café" in r.text
    path.write_bytes(b"\xef\xbb\xbfPRINT 7\n")          # UTF-8 with a BOM
    r = s.run(f'INCLUDE "{path}"')
    assert r.ok and "7" in r.text


def test_a_number_too_large_to_hold_is_refused(s):
    refused(s.run("PRINT 1e400"), "too large for a number")
    assert s.run("PRINT 1.7e308").ok


# ── EPD DOCUMENT with awkward lines ──────────────────────────

def _document(monkeypatch, tmp_path, old, new, out="epd.md"):
    import test_epd_document as td
    import test_epd_toolkit as t
    monkeypatch.setattr(EpdWorkflow, "today",
                        staticmethod(lambda: datetime.date(2026, 11, 12)))
    c = t.add_epd_methods(seed_ecoinvent_like())
    s = Session(client=c)
    s.run('DATABASE FAMILY "ecoinvent"')
    t.ready(s, c)
    assert s.run(f'EPD DATA QUALITY\nEPD REPORT "{tmp_path / "r.csv"}"').ok
    block = td.full_block(tmp_path, out=out)
    assert old in block
    return s.run(block.replace(old, new))


@pytest.mark.parametrize("old, new, words", [
    ('CONTENT "Timber", 1 kg BIOGENIC 100%',
     'CONTENT "Timber", 0 kg BIOGENIC 100%', "needs a mass above 0"),
    ('CONTENT "Timber", 1 kg BIOGENIC 100%',
     'CONTENT "Timber", 5 kg BIOGENIC 100%', "the materials add up to 5 kg"),
    ('SVHC NONE', 'SVHC NONE\n  PACKAGING "Wrap", 0 kg',
     "PACKAGING 'Wrap'"),
    ('GEOGRAPHY A1, A2, A3, C1, C2, C3, C4, D "GB"',
     'GEOGRAPHY A1, A2, A3, C1, C2, C3, C4, D "GB"\n  GEOGRAPHY A1 "FR"',
     "module A1 is on line"),
])
def test_document_lines_that_do_not_add_up(monkeypatch, tmp_path, old, new,
                                           words):
    refused(_document(monkeypatch, tmp_path, old, new), words)


@pytest.mark.parametrize("out", ["epd.md", "epd.docx"])
def test_free_text_that_looks_like_markup_stays_text(monkeypatch, tmp_path,
                                                     out):
    import zipfile
    r = _document(monkeypatch, tmp_path, 'OWNER DESCRIPTION "A sawmill."',
                  'OWNER DESCRIPTION "# Not a heading\x01"', out)
    assert r.ok, r.errors
    if out == "epd.md":
        assert "\\# Not a heading" in (tmp_path / out).read_text("utf-8")
    else:
        xml = zipfile.ZipFile(tmp_path / out).read(
            "word/document.xml").decode("utf-8")
        assert '<w:t xml:space="preserve"># Not a heading</w:t>' in xml
        assert "\x01" not in xml


# ── SUB and FUNCTION heads that used to hang the parser ──────

@pytest.mark.parametrize("code, words", [
    ("SUB A(1)\nEND SUB", "the values it takes are names"),
    ("SUB A(x\nPRINT 1", "got the end of the line"),
    ("FUNCTION F(1; 2)\nEND FUNCTION", "the values it takes are names"),
    ("SUB 5\nEND SUB", "SUB needs a name"),
    ("SUB A(x; x)\nEND SUB", "names 'x' twice"),
    ("SUB A\nEND FUNCTION", "ends with END SUB"),
    ("FUNCTION F(x) AS\nEND FUNCTION", "AS needs a type name"),
])
def test_a_bad_sub_or_function_head_is_an_error_not_a_hang(s, code, words):
    refused(s.run(code), words)


@pytest.mark.parametrize("code, words", [
    ("PRINT ABS(1", "missing its closing )"),
    ("PRINT ABS(1 2)", "expected ; or )"),
    ("PRINT ABS(", "The line ends where a value was expected"),
    ("PRINT SQRT(4; 5)", "SQRT takes 1 value, and was given 2"),
    ("PRINT ABS()", "ABS takes 1 value, and was given 0"),
    ('PRINT MID$("abc"; 0; 2)', "the start is 1 or more"),
    ('PRINT LEFT$("abc"; -1)', "cannot be below 0"),
    ('FOR i = "a" TO 3\nNEXT i', 'FOR needs a number for the start'),
])
def test_function_calls_and_loops_with_wrong_values(s, code, words):
    refused(s.run(code), words)


@pytest.mark.parametrize("folder, words", [
    ("00: A/../B", "has a . or .. folder in it"),
    ("00: A\\B", "has a \\ in it"),
    ("c:manufacturing", "is a background folder"),
    ("00: A//B", "has an empty folder name"),
])
def test_folder_paths_that_would_mislead(s, folder, words):
    refused(s.run(f'SET PROCESS FOLDER "{folder}"'), words)
    refused(s.run(f'MKDIR "{folder}"'), words)


def test_folder_paths_are_tidied(s):
    r = s.run('SET PROCESS FOLDER "/00: A/ B /"\nMKDIR " 00: C / D "\nPWD')
    assert r.ok, r.errors
    assert "Build processes:  00: A/B" in r.text
    assert "Created: 00: C/D" in r.text


def test_a_program_past_its_time_limit_is_stopped(s):
    r = s.run("LET i = 0\nWHILE i < 500000\n  LET i = i + 1\nWEND\nPRINT i",
              time_limit=0.05)
    refused(r, "past its time limit of 0.05 seconds")
    # the next run has no limit left over
    assert s.run("PRINT 1").ok
    assert s.interpreter.deadline is None


def test_powers_are_read_as_openlca_reads_them(s):
    # a sign binds tighter than ^, and ^ goes left to right
    r = s.run("PRINT 2 ^ 3 ^ 2\nPRINT 2 ^ (3 ^ 2)\nPRINT -2 ^ 2\n"
              "PRINT -(2 ^ 2)\nPRINT 2 ^ -1")
    assert r.ok and r.text.split() == ["64", "512", "4", "-4", "0.5"]


# ── formulas written to openLCA: every name means what it means in
#    openLCA (olca-formula 2.0.1), so a formula reads the same in both ──

def _formula(s, client, amount):
    r = s.run(SETUP + f'PARAMETER x = 4\nMAKE PROCESS "F"\n  OUTPUT MAKE FLOW '
                      f'"F", 1, kg, PRODUCT\n  OUTPUT "Carbon dioxide, '
                      f'fossil", {amount}, kg TO AIR\nEND PROCESS')
    if not r.ok:
        return r
    p = client.by_name(o.Process, "F")[0]
    return next(e for e in p.exchanges if not e.is_quantitative_reference)


@pytest.mark.parametrize("amount, formula", [
    ("SQR(x)", "sqr(x)"),
    ("SQRT(x)", "sqrt(x)"),
    ("LOG(x)", "log(x)"),
    ("LN(x)", "ln(x)"),
    ("INT(-x / 3)", "int(((-x) / 3))"),
    ("FLOOR(-x / 3)", "floor(((-x) / 3))"),
    ("MIN(x; 2)", "min(x; 2)"),
    ("ROUND(x / 8)", "round((x / 8))"),
    ("x MOD 3", "(x mod 3)"),
    ("x DIV 3", "(x div 3)"),
    ("PI() * x", "(pi() * x)"),
    ("-x ^ 2", "((-x) ^ 2)"),
    ("E() ^ x", "(e() ^ x)"),
    ("IPOWER(x; 2)", "ipower(x; 2)"),
    ("AVG(x; 1; 2)", "avg(x; 1; 2)"),
    ("IF(TRUE(); x; 0)", "if(true(); x; 0)"),
    ("IIF(x <> 4 & x != 5; 1; 2)", "if(and(x <> 4; x <> 5); 1; 2)"),
])
def test_functions_are_written_with_openlcas_names(s, client, amount,
                                                   formula):
    assert _formula(s, client, amount).amount_formula == formula


@pytest.mark.parametrize("amount, words", [
    ("SGN(x)", ("SGN() cannot go into an openLCA formula",)),
    ("(x > 2)", ("'>' gives true or false", "IF(condition; 1; 0)")),
    ("(x > 2) AND (x < 9)", ("gives true or false",)),
    ("NOT (x > 2)", ("NOT gives true or false",)),
])
def test_what_openlca_would_refuse_is_refused(s, client, amount, words):
    refused(_formula(s, client, amount), *words)


def test_round_rounds_halves_up_as_openlca_does(s):
    r = s.run("PRINT ROUND(2.5)\nPRINT ROUND(-2.5)\nPRINT ROUND(12.5) / 10")
    assert r.text.split() == ["3", "-2", "1.3"]


def test_a_comma_between_function_values_in_a_formula_is_refused():
    from olcabasic.engine.validators import validate_formula
    assert "separates the values" in validate_formula("min(a,b)")
    assert validate_formula("min(a; b) * 2") is None
    assert validate_formula("if(a > 0; 1; 0)") is None


def test_a_location_is_found_by_its_code_without_reading_its_geometry():
    """openLCA's descriptors carry no code, so 'GB' is found from the
    UUID openLCA's KeyGen gives it (checked on 2.7.0)."""
    from olcabasic.engine.locations import find, key_of
    assert key_of("gb") == "7885444a-f42e-3b30-8518-c5be17c8850b"
    uk = o.Ref(id=key_of("gb"), name="United Kingdom of Great Britain and "
                                       "Northern Ireland (the)")
    other = o.Ref(id=key_of("de"), name="Germany")
    assert find([uk, other], "GB")[0] is uk
    assert find([uk, other], "gb")[0] is uk
    assert find([uk, other], "germany")[0] is other
    assert find([uk, other], "XX")[0] is None


def test_a_bridge_in_a_unit_its_provider_cannot_be_measured_in(s, client):
    """Found by the agent test: a kg bridge onto a provider measured in
    m3 was accepted, and 1 kg was taken as 1 m3 (a result 150 times too
    big, with a clean VALIDATE)."""
    r = s.run(SETUP + f'MAKE BRIDGE "steel by energy", kWh\n  PROVIDER "{STEEL}"'
                      f'\nEND BRIDGE')
    refused(r, "The bridge is in kWh", "which has no unit kWh")
    assert not client.by_name(o.Flow, "BRIDGE | steel by energy | kWh")


def test_a_bridge_input_carries_the_flow_property_of_its_unit(s, client):
    assert s.run(SETUP + f'MAKE BRIDGE "steel", kg\n  PROVIDER "{STEEL}"\n'
                         f'END BRIDGE').ok
    p = client.by_name(o.Process, "BRIDGE | steel | kg")[0]
    bg = next(e for e in p.exchanges if e.is_input)
    assert bg.flow_property is not None and bg.flow_property.name == "Mass"


def _qref_flow_name(client, process_name):
    p = client.by_name(o.Process, process_name)[0]
    return next(e.flow.name for e in p.exchanges if e.is_quantitative_reference)


def test_use_flow_of_a_background_product_is_refused(s, client):
    """Found by the agent test: INPUT USE FLOW of a flow only background
    processes make went round the bridge rule, and SYSTEM linked an
    ecoinvent provider straight in."""
    steel = _qref_flow_name(client, STEEL)
    r = s.run(SETUP + f'MAKE PROCESS "Direct"\n  OUTPUT MAKE FLOW "Direct", 1, '
                      f'kg, PRODUCT\n  INPUT USE FLOW "{steel}", 1, kg\n'
                      f'END PROCESS')
    refused(r, "is made only by background processes", "BRIDGE")


def test_validate_fails_a_system_with_a_background_link_and_no_bridge(
        s, client):
    """A system relinked outside olcaBASIC: VALIDATE now reads the bridge
    rule from the database, as CALCULATE does."""
    assert s.run(WIDGET + 'VALIDATE "Widget"').ok
    sysd = client.by_name(o.ProductSystem, "Widget")[0]
    bridge = client.by_name(o.Process, B_STEEL)[0]
    steel = client.by_name(o.Process, STEEL)[0]
    for link in sysd.process_links:
        if link.provider and link.provider.id == bridge.id:
            link.provider = o.Ref(id=steel.id, name=steel.name,
                                  ref_type=o.RefType.Process)
    client.put(sysd)
    s.engine.clear_caches()
    r = s.run('VALIDATE "Widget"')
    assert "with no bridge" in r.text
    assert "did not pass" in r.text


def test_a_second_flow_usage_check_does_not_read_the_background_again(
        s, client):
    """Found by the agent test: six DELETE FLOW lines read the whole
    database six times and held the MCP for over half an hour."""
    from fake_client import STEEL as _S
    assert s.run(SETUP + 'MAKE FLOW "Spare one", kg, PRODUCT\n'
                         'MAKE FLOW "Spare two", kg, PRODUCT').ok
    one = client.by_name(o.Flow, "Spare one")[0].id
    two = client.by_name(o.Flow, "Spare two")[0].id
    background = client.by_name(o.Process, _S)[0].id
    client.calls.clear()
    assert not s.engine.find_flow_usage(one)["in_use"]
    first = [c for c in client.calls if c[:2] == ("get", "Process")]
    assert ("get", "Process", background) in first
    client.calls.clear()
    assert not s.engine.find_flow_usage(two)["in_use"]
    second = [c for c in client.calls if c[:2] == ("get", "Process")]
    assert ("get", "Process", background) not in second


def test_deleting_a_flow_of_a_model_folder_does_not_read_the_background(
        s, client):
    """ecoinvent has 26,500 processes: reading them all for one DELETE
    FLOW took about an hour (the agent test)."""
    from fake_client import STEEL as _S
    assert s.run(SETUP + 'MAKE FLOW "Spare", kg, PRODUCT').ok
    background = client.by_name(o.Process, _S)[0].id
    client.calls.clear()
    r = s.run('CONFIRM DELETE ON\nDELETE FLOW "Spare"')
    assert r.ok, r.errors
    assert "your own processes and methods" in r.text
    assert ("get", "Process", background) not in client.calls
    assert not client.by_name(o.Flow, "Spare")


# ── found on an ecoinvent 3.9.1 database (24/11/2026) ────────

def test_ecoinvent_is_known_by_its_folders_whatever_its_property_names():
    """An ecoinvent database that carries openLCA's own flow property
    names ("Duration", "Goods transport (mass*distance)") was taken for
    FLCAC. Its ISIC folders say ecoinvent; and t*km still finds the
    property that is there."""
    from fake_client import FakeClient
    c = seed_ecoinvent_like(FakeClient())
    fp = next(f for f in c.store["FlowProperty"].values()
              if f.name == "Mass transport")
    fp.name = "Goods transport (mass*distance)"
    tm = next(f for f in c.store["FlowProperty"].values() if f.name == "Time")
    tm.name = "Duration"
    s = Session(client=c)
    assert s.engine.database_family == "ecoinvent"
    assert s.engine._get_fp_ref("t*km").name == \
        "Goods transport (mass*distance)"
    assert s.engine._get_fp_ref("h").name == "Duration"


def test_a_location_filter_matches_a_code_or_a_name():
    """A database can carry a process's location as a code or a name,
    and the filter can be either: both mean the same location."""
    s = Session(client=seed_ecoinvent_like())
    ids = lambda r: {p["id"] for p in r["processes"]}
    by_code = s.engine.search_processes("electricity", location_filter="GB")
    by_name = s.engine.search_processes("electricity",
                                        location_filter="United Kingdom")
    assert by_code["total_matches"] == 1
    assert ids(by_name) == ids(by_code)


# ── the course models (bug report of 25/11/2026) ─────────────

@pytest.mark.parametrize("name, folder, bridge", [
    ("BRIDGE | Cement | kg", "00: Model", True),
    ("composite model: carbon fibre (bridge)", "00: Model", True),
    ("carbon fibre", "00: Training/bridge processes/composite", True),
    ("x", "Bridge Processes/USLCI to USEEIO", True),
    ("x", "00: Model/Bridges", True),
    ("bridge deck", "00: Model", False),
    ("x", "00: Model/Bridgewater plant", False),
])
def test_bridges_by_the_conventions_in_use(name, folder, bridge):
    from olcabasic.background import is_bridge
    assert is_bridge(name, folder) is bridge


def _switch(s, client):
    from fake_client import ELECTRICITY
    ids = [p.id for p in client.store["Process"].values()
           if p.name == ELECTRICITY]
    return s.run(SETUP + f'''MAKE BRIDGE "Grid", kWh
  PROVIDER "{ids[0]}"
END BRIDGE
MAKE BRIDGE "Solar", kWh
  PROVIDER "{ids[1]}"
END BRIDGE
MAKE PROCESS "electricity_switch"
  PARAMETER composite_part_electricity_switch = 0
  PARAMETER grid = IF(composite_part_electricity_switch = 0; 1; 0)
  PARAMETER solar = IF(composite_part_electricity_switch = 1; 1; 0)
  OUTPUT MAKE FLOW "electricity (bridge)", 1, kWh, PRODUCT
  INPUT USE PROCESS "BRIDGE | Grid | kWh", grid, kWh
  INPUT USE PROCESS "BRIDGE | Solar | kWh", solar, kWh
END PROCESS''')


def test_the_course_electricity_switch(s, client):
    """IF(...) becomes openLCA's if(...; ...; ...), and a LET in the
    PROCESS block that uses another is a dependent process parameter."""
    r = _switch(s, client)
    assert r.ok, r.errors
    p = client.by_name(o.Process, "electricity_switch")[0]
    params = {q.name: q for q in p.parameters}
    assert params["composite_part_electricity_switch"].is_input_parameter
    assert params["composite_part_electricity_switch"].value == 0
    assert params["grid"].formula == \
        "if(composite_part_electricity_switch = 0; 1; 0)"
    assert params["solar"].formula == \
        "if(composite_part_electricity_switch = 1; 1; 0)"
    assert not params["grid"].is_input_parameter
    amounts = {e.flow.name: (e.amount, e.amount_formula)
               for e in p.exchanges}
    assert amounts["BRIDGE | Grid | kWh"] == (1.0, "grid")
    assert amounts["BRIDGE | Solar | kWh"] == (0.0, "solar")


@pytest.mark.parametrize("code, out", [
    ("LET a = 3\nPRINT IF(a > 2; 10; 20)", "10"),
    ("LET a = 3\nPRINT IF(a > 2 & NOT(a = 5); 1; IF(a < 1; 2; 3))", "1"),
    ("LET a = 0\nPRINT IF(a < 1; 1; IF(a < 20; 2; 3))", "1"),
    ("LET a = 3\nPRINT (a = 3) + 1", "2"),
    ("LET a = 3\nPRINT a = 4", "0"),
    ('IF 1 = 1 THEN PRINT "yes" ELSE PRINT "no"', "yes"),
])
def test_if_as_a_function_and_comparisons_as_numbers(s, code, out):
    r = s.run(code)
    assert r.ok, r.errors
    assert r.text.split()[-1] == out


def test_if_in_a_formula_nested_and_with_logic(s, client):
    r = s.run(SETUP + 'PARAMETER x = 5\nMAKE PROCESS "N"\n  OUTPUT MAKE FLOW "N", 1, '
                      'kg, PRODUCT\n  OUTPUT "Carbon dioxide, fossil", '
                      'IF(x < 10 && NOT(x = 3); 1; IF(x < 20 || x > 90; 2; 3)),'
                      ' kg TO AIR\nEND PROCESS')
    assert r.ok, r.errors
    p = client.by_name(o.Process, "N")[0]
    e = next(e for e in p.exchanges if e.flow.name == "Carbon dioxide, fossil")
    assert e.amount_formula == ("if(and(x < 10; not(x = 3)); 1; "
                                "if(or(x < 20; x > 90); 2; 3))")
    assert e.amount == 1.0


@pytest.mark.parametrize("amount, words", [
    ("(x = 0)", "IF(condition; 1; 0)"),
    ("(x > 1) AND (x < 9)", "IF(condition; 1; 0)"),
    ("IF(x; 1; 0)", "The condition of IF( is a comparison"),
    ('IF(x = 0; "a"; 0)', "Text cannot go into an openLCA formula"),
])
def test_conditions_outside_if_are_still_refused(s, amount, words):
    r = s.run(SETUP + f'PARAMETER x = 0\nMAKE PROCESS "R"\n  OUTPUT MAKE FLOW "R", '
                      f'1, kg, PRODUCT\n  OUTPUT "Carbon dioxide, fossil", '
                      f'{amount}, kg TO AIR\nEND PROCESS')
    refused(r, words)


def test_if_takes_three_values(s):
    refused(s.run("PRINT IF(1 = 1; 2)"), "IF( takes 3 values")


def test_find_parameter_finds_globals_behind_many_process_params(
        s, client):
    """On a large database openLCA lists process parameters among the
    parameter descriptors first; a cap taken before picking out the
    globals left none."""
    for i in range(80):
        client.put(o.Parameter(id=f"pp{i:03d}", name=f"composite_p{i}",
                               value=1.0, parameter_scope=o.ParameterScope
                               .PROCESS_SCOPE))
    client.put(o.Parameter(id="zz-global", name="factory_lifetime",
                           value=20.0,
                           parameter_scope=o.ParameterScope.GLOBAL_SCOPE))
    r = s.run('FIND PARAMETER ""')
    assert r.ok and "factory_lifetime" in r.text
    assert "composite_p1" not in r.text


def test_show_process_shows_a_parameter_an_amount_follows(s, client):
    assert s.run(SETUP + 'MAKE PROCESS "W"\n  PARAMETER composite_part_water = '
                         '0.35\n  OUTPUT MAKE FLOW "W", 1, kg, PRODUCT\n  '
                         'OUTPUT "Carbon dioxide, fossil", composite_part_water'
                         ', kg TO AIR\nEND PROCESS').ok
    r = s.run('SHOW PROCESS "W"')
    assert "composite_part_water = 0.35" in r.text


def test_cat_lists_only_the_folders_of_its_own_tree(s):
    r = s.run('NAVIGATE FLOWS\nCDIR "00: T/microalgae model"\n'
              'NAVIGATE PROCESSES\nCAT "00: T"')
    assert r.ok, r.errors
    assert "microalgae model" not in r.text.split("[Processes]")[-1]


def test_deleting_your_own_elementary_flow_reads_only_your_own_data(
        s, client):
    """An elementary flow olcaBASIC made can only be in the user's own
    processes and methods: the licensed methods' categories (thousands
    of factors each) are not read (0.5.2)."""
    assert s.run(SETUP + 'MAKE FLOW "Test emission", kg TO AIR').ok
    licensed = [d.id for d in client.get_descriptors(o.ImpactCategory)]
    client.calls.clear()
    r = s.run('CONFIRM DELETE ON\nDELETE FLOW "Test emission"')
    assert r.ok, r.errors
    assert not [c for c in client.calls
                if c[0] == "get" and c[1] == "ImpactCategory"
                and c[2] in licensed]
    assert not client.by_name(o.Flow, "Test emission")


def test_a_background_elementary_flow_is_still_looked_for_everywhere(
        s, client):
    r = s.run('CONFIRM DELETE ON\nDELETE FLOW "Methane, fossil"')
    assert not r.ok and "(impact category)" in r.errors[0]["message"]


def test_deleting_your_own_global_parameter_reads_only_your_own_data(
        s, client):
    from fake_client import STEEL as _S
    assert s.run(SETUP + BRIDGES + 'PARAMETER spare_kg = 2\n'
                 'MAKE PROCESS "Uses it"\n'
                 '  OUTPUT MAKE FLOW "Uses it", 1, kg, PRODUCT\n'
                 f'  INPUT USE PROCESS "{B_STEEL}", spare_kg, kg\n'
                 'END PROCESS').ok
    p = client.by_name(o.Parameter, "spare_kg")[0]
    assert "olcaBASIC" in (p.tags or [])
    background = client.by_name(o.Process, _S)[0].id
    client.calls.clear()
    r = s.run('CONFIRM DELETE ON\nDELETE PARAMETER "spare_kg"')
    assert not r.ok and "Uses it" in r.errors[0]["message"]
    assert ("get", "Process", background) not in client.calls


def test_an_untagged_parameter_in_a_folder_of_the_database_is_not_own(
        s, client):
    """A database's own global parameters sit in folders such as
    'independent', and the background uses them: only the tag or a 00:
    folder makes one the user's (0.5.2)."""
    eng = s.bridge.engine
    theirs = o.Parameter(id="p-db", name="db_param", value=1.0,
                         is_input_parameter=True, category="independent",
                         parameter_scope=o.ParameterScope.GLOBAL_SCOPE)
    mine = o.Parameter(id="p-mine", name="my_param", value=1.0,
                       is_input_parameter=True, category="00: T",
                       parameter_scope=o.ParameterScope.GLOBAL_SCOPE)
    client.put(theirs)
    client.put(mine)
    assert not eng.is_own_entity("PARAMETER", "p-db")
    assert eng.is_own_entity("PARAMETER", "p-mine")


def _db_param(client):
    client.put(o.Parameter(id="p-db2", name="db_param", value=1.0,
                           is_input_parameter=True, category="independent",
                           parameter_scope=o.ParameterScope.GLOBAL_SCOPE))


def _terminal(s, typed):
    from olcabasic.output import PrintSink
    i = s.interpreter
    i.out = PrintSink()
    i.unattended = False
    i.out.ask = lambda prompt: (print(prompt), typed.pop(0))[1]
    return i


def test_at_a_terminal_a_slow_delete_asks_first_and_n_stops_it(
        s, client, capsys):
    _db_param(client)
    i = _terminal(s, ["n"])
    client.calls.clear()
    i.run_program('CONFIRM DELETE ON\nDELETE PARAMETER "db_param"')
    out = capsys.readouterr().out
    assert "15 minutes or more" in out and "[y/n]" in out
    assert "Not deleted: db_param" in out
    assert not [c for c in client.calls if c[0] == "get"
                and c[1] in ("Process", "ImpactCategory")]
    assert client.by_name(o.Parameter, "db_param")


def test_at_a_terminal_y_deletes_after_the_full_check(s, client, capsys):
    _db_param(client)
    i = _terminal(s, ["y"])
    i.run_program('DELETE PARAMETER "db_param"')
    out = capsys.readouterr().out
    assert "Delete it with olcaBASIC anyway?" in out
    assert "(yes/no)" not in out      # asked once, not twice
    assert not client.by_name(o.Parameter, "db_param")


def test_a_background_flow_asks_too(s, client, capsys):
    i = _terminal(s, ["n"])
    i.run_program('CONFIRM DELETE ON\nDELETE FLOW "Methane, fossil"')
    out = capsys.readouterr().out
    assert "openLCA itself deletes a flow far quicker" in out
    assert "Not deleted: Methane, fossil" in out


def test_in_a_program_a_slow_delete_goes_ahead_without_asking(s, client):
    _db_param(client)
    r = s.run('CONFIRM DELETE ON\nDELETE PARAMETER "db_param"')
    assert r.ok, r.errors
    assert "every process and impact category" in r.text
    assert not client.by_name(o.Parameter, "db_param")


def test_a_background_flow_y_is_the_only_question(s, client, capsys):
    client.put(o.Flow(id="f-untagged", name="Untagged gas",
                      flow_type=o.FlowType.ELEMENTARY_FLOW,
                      category="Elementary flows/emission/air"))
    i = _terminal(s, ["y"])
    i.run_program('DELETE FLOW "Untagged gas"')
    out = capsys.readouterr().out
    assert "[y/n]" in out and "(yes/no)" not in out
    assert not client.by_name(o.Flow, "Untagged gas")
