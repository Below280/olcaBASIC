"""
What the Day 4 Python scripts did, in olcaBASIC (spec of 01/12/2026):
numbered lists with TOP (scripts 1 and 3), parameter values read from
a file and saved (script 2), INPUT that works unattended and picks from
a list (scripts 3 to 5), VARY ALL IN PROCESS (script 7), and RESULT(...)
into a variable, so a loop can use what it calculated.
"""

import csv

import pytest

from olcabasic import Session
from olcabasic.parser import ParseError, parse
from test_interpreter_lca import B_ELEC, B_STEEL, BRIDGES, SETUP, WIDGET

FOSSIL = "Climate change: fossil - Global warming potential (GWP100)"

# a system with parameters of its process (as the course's composite part)
PART = SETUP + BRIDGES + f'''
PARAMETER parts_per_year = 10000
MAKE PROCESS "Part"
  PARAMETER part_elec = 2
  PARAMETER part_steel = 0.5
  PARAMETER part_end_of_life = 0
  OUTPUT MAKE FLOW "Part", 1, kg, PRODUCT
  INPUT USE PROCESS "{B_ELEC}", part_elec + part_end_of_life, kWh
  INPUT USE PROCESS "{B_STEEL}", part_steel * parts_per_year / 10000, kg
END PROCESS
MAKE SYSTEM "Part"
'''


@pytest.fixture
def s(client):
    return Session(client=client)


def _csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


# ── 1.1 numbered lists and TOP ───────────────────────────────

def test_find_process_top_numbers_the_first_n(s):
    r = s.run('FIND PROCESS "" TOP 3')
    assert r.ok, r.errors
    lines = [ln.split()[0] for ln in r.text.splitlines()[3:]]
    assert lines == ["1", "2", "3"]
    assert "3 results (of" in r.text and "Narrow the search" not in r.text
    kept = s.interpreter.runtime.last_list
    assert kept["kind"] == "PROCESS" and len(kept["items"]) == 3


def test_find_method_and_system_lists_are_numbered(s):
    r = s.run(WIDGET + 'FIND METHOD "" TOP 2\nFIND SYSTEM ""')
    assert r.ok, r.errors
    assert "2 methods (of 7)" in r.text
    assert any(ln.split()[:2] == ["1", "Widget"] for ln in r.text.splitlines())
    assert s.interpreter.runtime.last_list["kind"] == "SYSTEM"


def test_top_must_be_a_whole_number(s):
    r = s.run('FIND PROCESS "" TOP 0')
    assert not r.ok and "TOP takes a whole number" in r.errors[0]["message"]


def test_find_of_any_type_takes_top_and_save(s, tmp_path):
    out = tmp_path / "dq.csv"
    r = s.run(f'FIND DQ SYSTEM "" TOP 1 SAVE "{out.as_posix()}"')
    assert r.ok, r.errors
    rows = _csv(out)
    assert rows[0] == ["#", "name", "folder", "id"] and len(rows) == 2
    assert s.interpreter.runtime.last_list["kind"] == "DQ SYSTEM"


def test_find_saves_its_list(s, tmp_path):
    out = tmp_path / "methods.csv"
    r = s.run(f'FIND METHOD "EF" TOP 2 SAVE "{out.as_posix()}"')
    assert r.ok, r.errors
    rows = _csv(out)
    assert rows[0] == ["#", "name", "id"] and [x[0] for x in rows[1:]] == \
        ["1", "2"]


# ── 1.2 parameter values from a file ────────────────────────

def test_params_from_a_file_and_saved(s, tmp_path):
    names = tmp_path / "parameters.csv"
    names.write_text("name\npart_elec\nparts_per_year\npart_end_of_life\n"
                     "no_such_parameter\n", encoding="utf-8")
    out = tmp_path / "parameters_values.csv"
    r = s.run(PART + f'SHOW SYSTEM "Part" PARAMS FROM "{names.as_posix()}"\n'
                     f'  SAVE "{out.as_posix()}"')
    assert r.ok, r.errors
    assert "4 parameters, 1 NOT FOUND" in r.text
    assert _csv(out) == [
        ["name", "value", "scope", "formula"],
        ["part_elec", "2", "Part", ""],
        ["parts_per_year", "10000", "global", ""],
        ["part_end_of_life", "0", "Part", ""],
        ["no_such_parameter", "NOT FOUND", "", ""]]


def test_a_global_parameter_with_a_formula_is_found_too(s, tmp_path):
    names = tmp_path / "p.csv"
    names.write_text("name\nper_part\n", encoding="utf-8")
    r = s.run(PART + "PARAMETER per_part = 1 / parts_per_year\n"
              "UPDATE PARAMETER per_part = 1 / parts_per_year\n"
              f'SHOW SYSTEM "Part" PARAMS FROM "{names.as_posix()}"')
    assert r.ok, r.errors
    row = next(ln for ln in r.text.splitlines() if ln.startswith("per_part")
               or ln.strip().startswith("per_part"))
    assert "global" in row and "(1 / parts_per_year)" in row


def test_find_parameter_numbers_and_saves(s, tmp_path):
    out = tmp_path / "g.csv"
    r = s.run(PART + "UPDATE PARAMETER parts_per_year = 10000\n"
              f'FIND PARAMETER "" TOP 5 SAVE "{out.as_posix()}"')
    assert s.interpreter.runtime.last_list["kind"] == "PARAMETER"
    assert r.ok, r.errors
    assert ["parts_per_year", "10000", "global", ""] in _csv(out)


def test_a_file_with_no_names_is_refused(s, tmp_path):
    names = tmp_path / "empty.csv"
    names.write_text("name\n", encoding="utf-8")
    r = s.run(PART + f'SHOW SYSTEM "Part" PARAMS FROM "{names.as_posix()}"')
    assert not r.ok and "has no names" in r.errors[0]["message"]


# ── 1.3 INPUT: DEFAULT, and picking from a list ─────────────

def test_unattended_input_takes_the_default_and_says_so(s):
    r = s.run('INPUT "How many runs?", n DEFAULT 100\nPRINT n * 2')
    assert r.ok, r.errors
    assert "NOTE: nobody to ask, so n is the DEFAULT, 100." in r.text
    assert r.text.strip().endswith("200")


def test_unattended_input_without_a_default_stops(s):
    r = s.run('INPUT "How many runs?", n')
    assert not r.ok
    assert "nobody is there to give one" in r.errors[0]["message"]
    assert "DEFAULT" in r.errors[0]["hint"]


def test_from_list_picks_by_number_and_the_system_builds(s, client):
    r = s.run(WIDGET + 'DELETE SYSTEM "Widget"\nFIND PROCESS "Widget" TOP 5\n'
              'INPUT "Pick a process (number)", choice FROM LIST DEFAULT 1\n'
              'MAKE SYSTEM choice\nPRINT choice')
    assert r.ok, r.errors
    assert "so choice is the DEFAULT, 1 (Widget)." in r.text
    assert r.text.strip().endswith("Widget")


def test_from_list_takes_a_name_and_says_did_you_mean(s):
    assert s.run('FIND METHOD "IPCC"').ok
    r = s.run('INPUT "Method?", m FROM LIST DEFAULT "IPCC 2021"\nPRINT m')
    assert r.ok and r.text.strip().endswith("IPCC 2021")
    r = s.run('INPUT "Method?", m FROM LIST DEFAULT "IPCC 2012"')
    assert not r.ok and "Did you mean" in r.errors[0]["message"]
    assert "'IPCC 2013'" in r.errors[0]["message"]
    r = s.run('INPUT "Method?", m FROM LIST DEFAULT 9')
    assert not r.ok and "runs from 1 to 3" in r.errors[0]["message"]


def test_from_list_needs_a_list(s):
    r = s.run('INPUT "Pick", x FROM LIST DEFAULT 1')
    assert not r.ok and "there is none yet" in r.errors[0]["message"]


def test_at_the_terminal_a_wrong_answer_is_asked_again(run, interp):
    answers = iter(["7", "IPCC 2012", "2"])
    interp.unattended = False
    interp.out.ask = lambda prompt: next(answers)       # the keyboard
    out = run('FIND METHOD "IPCC"\nINPUT "Method?", m FROM LIST\nPRINT m')
    assert "runs from 1 to 3" in out and "Did you mean" in out
    assert out.strip().endswith("IPCC 2021 no LT")


def test_at_the_terminal_enter_takes_the_default(run, interp):
    interp.unattended = False
    interp.out.ask = lambda prompt: ""
    out = run('INPUT "Runs?", n DEFAULT 5\nPRINT n')
    assert out.strip().endswith("5") and "nobody to ask" not in out


def test_a_program_run_from_a_file_takes_the_default(run, interp):
    interp.unattended = True
    assert "nobody to ask" in run('INPUT "Runs?", n DEFAULT 5\nPRINT n')


def test_input_clauses_parse():
    stmt = parse('INPUT "x", y FROM LIST DEFAULT 2')[0]
    assert stmt.from_list and stmt.default.value == 2


# ── 1.4 VARY ALL ─────────────────────────────────────────────

def test_vary_all_in_process_varies_its_parameters_but_not_zeros(s):
    r = s.run(PART + f'''SENSITIVITY ON "Part" USING "IPCC 2021" BY 20% CATEGORY "{FOSSIL}"
  VARY ALL IN PROCESS "Part"
END SENSITIVITY''')
    assert r.ok, r.errors
    assert "Sensitivity +/-20.0% on 2 parameters" in r.text
    assert "NOTE: left out, at 0 (20% of 0 is 0): part_end_of_life" in r.text
    table = r.text.split("Baseline")[-1]
    rows = {ln.split()[0] for ln in table.splitlines()
            if ln.strip().startswith("part_")}
    assert rows == {"part_elec", "part_steel"}      # not the global one


def test_vary_all_text_matches_names(s):
    r = s.run(PART + '''SENSITIVITY ON "Part" USING "IPCC 2021" BY 10%
  VARY ALL "steel"
END SENSITIVITY''')
    assert r.ok, r.errors
    assert "on 1 parameters" in r.text


def test_bare_vary_all_is_refused():
    with pytest.raises(ParseError) as e:
        parse('SENSITIVITY ON "S" USING "M" BY 10%\n  VARY ALL\n'
              'END SENSITIVITY')
    assert "VARY ALL IN PROCESS" in str(e.value)


def test_vary_all_in_a_process_the_system_lacks(s):
    r = s.run(PART + '''SENSITIVITY ON "Part" USING "IPCC 2021" BY 10%
  VARY ALL IN PROCESS "Nothing"
END SENSITIVITY''')
    assert not r.ok
    assert "No process in 'Part' called 'Nothing'" in r.errors[0]["message"]
    assert "Part" in r.errors[0]["hint"]


# ── 1.5 RESULT(...) into a variable ──────────────────────────

def test_result_reads_the_last_calculation(s):
    r = s.run(WIDGET + f'CALCULATE "Widget" USING "IPCC 2021"\n'
                       f'LET gwp = RESULT("{FOSSIL}")\nPRINT gwp')
    assert r.ok, r.errors
    assert float(r.text.split()[-1]) == pytest.approx(2.5 * 0.25 + 0.8 * 2
                                                       + 0.5)


def test_result_of_a_kept_result_and_a_misspelt_category(s):
    r = s.run(WIDGET + 'CALCULATE "Widget" USING "IPCC 2021" AS base\n'
                       f'PRINT RESULT("{FOSSIL.lower()}"; base)')
    assert r.ok, r.errors
    r = s.run('PRINT RESULT("Climate change: fosil - Global warming '
              'potential (GWP100)")')
    assert not r.ok and "Did you mean" in r.errors[0]["message"]


def test_a_loop_uses_what_it_calculated(s):
    """Part 0 and 1.5 together: the spec's loop."""
    r = s.run(WIDGET + f'''FOR EACH e IN 2.5, 4
  SCENARIO "Run"
    PARAMETER elec = e
  END SCENARIO
  RUN SCENARIOS ON "Widget" USING "IPCC 2021" CATEGORY "{FOSSIL}"
  LET gwp = RESULT("{FOSSIL}")
  PRINT e, gwp
NEXT''')
    assert r.ok, r.errors
    printed = [ln.split() for ln in r.text.splitlines()
               if ln.split()[:1] in (["2.5"], ["4"])]
    assert [(float(a), float(b)) for a, b in printed] == pytest.approx(
        [(2.5, 2.725), (4, 3.1)])


def test_result_after_several_scenarios_needs_a_name(s):
    r = s.run(WIDGET + 'SCENARIO "Low"\n  PARAMETER elec = 1\nEND SCENARIO\n'
              'SCENARIO "High"\n  PARAMETER elec = 5\nEND SCENARIO\n'
              'RUN SCENARIOS ON "Widget" USING "IPCC 2021"\n'
              f'PRINT RESULT("{FOSSIL}"; "High")\nPRINT RESULT("{FOSSIL}")')
    assert not r.ok
    assert "ran 2 scenarios" in r.errors[0]["message"]
    printed = [ln for ln in r.text.splitlines()
               if ln.strip().replace(".", "", 1).isdigit()]
    assert float(printed[-1]) == pytest.approx(5 * 0.25 + 1.6 + 0.5)


def test_result_goes_into_a_let_not_a_parameter(s):
    r = s.run(WIDGET + 'CALCULATE "Widget" USING "IPCC 2021"\n'
              f'PARAMETER g = RESULT("{FOSSIL}")')
    assert not r.ok and "RESULT( is the program's own" in \
        r.errors[0]["message"]


def test_result_with_nothing_calculated(s):
    r = s.run('PRINT RESULT("x")')
    assert not r.ok and "there is none yet" in r.errors[0]["message"]


# ── 0.5.1: SHOW DQ SYSTEM has the PEDIGREE order ─────────────

def test_show_dq_system_numbers_its_indicators(s):
    r = s.run('SHOW DQ SYSTEM "Test Process Quality System"')
    assert r.ok, r.errors
    assert "    1. Indicator 1" in r.text and "    4. Indicator 4" in r.text
    assert "PEDIGREE (...) takes one score per indicator" in r.text
    assert "Indicator 5" not in r.text
