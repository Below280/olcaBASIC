"""
PARAMETER makes openLCA parameters; LET is a program variable (0.5.0).

Before, LET did both jobs: a top-level variable used as an amount became
a global parameter, so a loop counter or a helper value could end up in
the user's database. Now the line that writes to openLCA says so.
"""

import olca_schema as o
import pytest

from fake_client import seed_ecoinvent_like
from olcabasic import Session
from olcabasic.parser import ParseError, parse
from olcabasic.registry import render
from test_interpreter_lca import B_ELEC, B_STEEL, BRIDGES, SETUP, process


@pytest.fixture
def c():
    return seed_ecoinvent_like()


@pytest.fixture
def s(c):
    return Session(client=c)


def _exchange(c, proc, word):
    return next(x for x in process(c, proc).exchanges
                if word in x.flow.name)


def _amount(c, proc, word):
    """An exchange's amount: a bare number is written as a parameter of
    the process (p01_...), as before."""
    x = _exchange(c, proc, word)
    for q in process(c, proc).parameters:
        if q.name == x.amount_formula:
            return q.value
    return x.amount


def _globals(c):
    return {q.name: q for q in c.store["Parameter"].values()
            if q.parameter_scope == o.ParameterScope.GLOBAL_SCOPE}


def _bracket(amount_line):
    return SETUP + BRIDGES + amount_line + f'''
MAKE PROCESS "Bracket"
  OUTPUT MAKE FLOW "Bracket", 1, kg, PRODUCT
  INPUT USE PROCESS "{B_STEEL}", bracket_steel, kg
END PROCESS'''


def test_a_let_variable_goes_in_as_a_fixed_number_and_says_so(s, c):
    r = s.run(_bracket("LET bracket_steel = 2"))
    assert r.ok, r.errors
    assert ("NOTE: bracket_steel is a program variable, not a PARAMETER, so "
            "the amount is the fixed number 2. Use PARAMETER bracket_steel = "
            "2 to keep it as a parameter.") in r.text
    x = _exchange(c, "Bracket", "steel")
    assert _amount(c, "Bracket", "steel") == 2.0
    assert "bracket_steel" not in (x.amount_formula or "")
    assert "bracket_steel" not in _globals(c)


def test_a_parameter_is_a_global_parameter_with_its_formula(s, c):
    r = s.run(_bracket("PARAMETER bracket_steel = 2"))
    assert r.ok, r.errors
    assert "program variable" not in r.text
    assert _exchange(c, "Bracket", "steel").amount_formula == "bracket_steel"
    assert _globals(c)["bracket_steel"].value == 2.0


def test_param_is_the_short_form(s, c):
    assert s.run(_bracket("PARAM bracket_steel = 2")).ok
    assert "bracket_steel" in _globals(c)


def test_a_let_in_a_formula_with_a_parameter_goes_in_as_its_value(s, c):
    r = s.run(_bracket("PARAMETER per_part = 0.5\nLET parts = 4\n"
                       "LET bracket_steel = 0").replace(
        "bracket_steel, kg", "per_part * parts, kg"))
    assert r.ok, r.errors
    x = _exchange(c, "Bracket", "steel")
    assert x.amount_formula == "(per_part * 4)" and x.amount == 2.0
    assert ("parts is a program variable, not a PARAMETER, so the formula "
            "has the fixed number 4") in r.text
    assert set(_globals(c)) == {"per_part"}


def test_a_derived_parameter_keeps_its_formula_and_a_let_does_not(s, c):
    r = s.run(SETUP + BRIDGES + f'''PARAMETER parts_per_year = 10000
PARAMETER per_part = 1 / parts_per_year
LET helper = 1 / parts_per_year
MAKE PROCESS "Share"
  OUTPUT MAKE FLOW "Share", 1, kg, PRODUCT
  INPUT USE PROCESS "{B_ELEC}", per_part, kWh
  INPUT USE PROCESS "{B_STEEL}", helper, kg
END PROCESS''')
    assert r.ok, r.errors
    g = _globals(c)
    assert g["per_part"].formula == "(1 / parts_per_year)"
    assert "helper" not in g
    assert _amount(c, "Share", "steel") == pytest.approx(0.0001)


def test_a_loop_that_builds_processes_writes_no_parameter(s, c):
    r = s.run(SETUP + BRIDGES + f'''FOR EACH n IN 1, 2, 3
  MAKE PROCESS "Part " + STR$(n)
    OUTPUT MAKE FLOW "Part " + STR$(n), 1, kg, PRODUCT
    INPUT USE PROCESS "{B_STEEL}", n, kg
  END PROCESS
NEXT''')
    assert r.ok, r.errors
    assert [_amount(c, f"Part {n}", "steel") for n in (1, 2, 3)] \
        == [1.0, 2.0, 3.0]
    assert _globals(c) == {}
    assert r.text.count("is a program variable") == 1


@pytest.mark.parametrize("block, where", [
    ('MAKE PROCESS "P"\n  LET a = 1\n  OUTPUT MAKE FLOW "P", 1, kg, PRODUCT'
     '\nEND PROCESS', "Inside a process"),
    ('MAKE BRIDGE "Heat", MJ\n  PROVIDER "x"\n  LET lhv = 35.4\n  INPUT 1 m3\n'
     'END BRIDGE', "Inside a BRIDGE block"),
    ('SCENARIO "S"\n  LET a = 1\nEND SCENARIO', "Inside a SCENARIO"),
])
def test_let_is_refused_inside_blocks_that_build_in_openlca(block, where):
    with pytest.raises(ParseError) as e:
        parse(block)
    assert f"{where}, parameters are written PARAMETER name = value." in \
        str(e.value)


def test_parameter_inside_a_process_is_a_process_parameter(s, c):
    r = s.run(SETUP + BRIDGES + f'''MAKE PROCESS "P"
  PARAMETER steel_kg = 3
  OUTPUT MAKE FLOW "P", 1, kg, PRODUCT
  INPUT USE PROCESS "{B_STEEL}", steel_kg, kg
END PROCESS''')
    assert r.ok, r.errors
    p = process(c, "P")
    assert [(q.name, q.value) for q in p.parameters
            if q.name == "steel_kg"] == [("steel_kg", 3.0)]
    assert _globals(c) == {}


def test_a_scenario_value_can_come_from_a_variable(s):
    r = s.run('PARAMETER elec = 2\nLET e = 7\nSCENARIO "S"\n'
              '  PARAMETER elec = e * 2\nEND SCENARIO')
    assert r.ok, r.errors
    assert s.interpreter.runtime.scenarios["S"] == {"elec": 14.0}


def test_uncertainty_needs_a_parameter(s):
    r = s.run("LET a = 1 UNCERTAINTY UNIFORM 0.5, 2")
    assert not r.ok
    assert "UNCERTAINTY belongs to a parameter" in r.errors[0]["message"]
    assert "PARAMETER a = ... UNCERTAINTY" in r.errors[0]["hint"]


def test_parameter_goes_at_the_top_level(s):
    r = s.run("SUB setup(x)\n  PARAMETER a = x\nEND SUB\nsetup 1")
    assert not r.ok
    assert "goes at the top level" in r.errors[0]["message"]


def test_a_let_variable_made_a_parameter_later_says_so(s, c):
    r = s.run(_bracket("LET bracket_steel = 2") +
              "\nPARAMETER bracket_steel = 3")
    assert r.ok, r.errors
    assert "bracket_steel was a program variable" in r.text


def test_update_parameter_writes_a_parameter(s, c):
    r = s.run("UPDATE PARAMETER cement_mass = 320")
    assert r.ok, r.errors
    assert _globals(c)["cement_mass"].value == 320.0


def test_help_says_which_writes_to_openlca():
    let = render("LET")
    assert "LET never writes to openLCA" in let and "HELP PARAMETER" in let
    par = render("PARAMETER")
    assert "global parameter" in par and "PARAM" in par
