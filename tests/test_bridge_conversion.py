"""
Bridges that convert (bug report of 25/11/2026).

A bridge takes an amount of one thing from the background and gives one
unit of something else, as FLCAC's own bridges and the Day 2 course
model do: 1 Item(s) of a chemical factory takes 6,300,000 USD of
Manufacturing buildings; 35.4 MJ of heat takes 1 m3 of natural gas.
"""

import olca_schema as o
import pytest

from fake_client import _impacts, seed_ecoinvent_like
from olcabasic import Session
from olcabasic.parser import ParseError, parse
from test_currency_units import BUILDINGS, _currencies
from test_interpreter_lca import SETUP

GAS = "Natural gas; combusted in industrial boiler"
WASTE = "treatment of test waste, sanitary landfill | test waste | Cutoff, U"


@pytest.fixture
def c():
    client = seed_ecoinvent_like()
    _currencies(client)
    gas = client.add_flow(GAS, "Volume")
    client.add_background_process(GAS, gas, "m3", category="USLCI/energy",
                                  impacts=_impacts(gwp=2.0))
    return client


@pytest.fixture
def s(c):
    return Session(client=c)


def _exchanges(c, name):
    p = c.by_name(o.Process, name)[0]
    return {("in" if x.is_input else "out"): x for x in p.exchanges}, p


def _gwp(s, product, bridge, amount, unit):
    r = s.run(SETUP + f'''MAKE PROCESS "{product}"
  OUTPUT MAKE FLOW "{product}", 1, Item(s), PRODUCT
  INPUT USE PROCESS "{bridge}", {amount}, {unit}
END PROCESS
MAKE SYSTEM "{product}"
CALCULATE "{product}" USING "EF v3.1"''')
    assert r.ok, r.errors
    row = next(line for line in r.text.splitlines()
               if line.strip().startswith("Climate change  "))
    return float(row.split()[2])


FACTORY = f'''MAKE BRIDGE "Chemical factory", Item(s)
  PROVIDER "{BUILDINGS}"
  INPUT 6300000 USD
END BRIDGE
'''


def test_money_in_items_out(s, c):
    r = s.run(SETUP + FACTORY)
    assert r.ok, r.errors
    assert "1 Item(s) of the bridge takes 6300000 USD of the provider" in \
        r.text
    x, _ = _exchanges(c, "BRIDGE | Chemical factory | Item(s)")
    assert (x["out"].amount, x["out"].unit.name,
            x["out"].flow_property.name) == (1.0, "Item(s)", "Number of items")
    assert (x["in"].amount, x["in"].unit.name, x["in"].flow_property.name) == \
        (6300000.0, "USD", "Producer price, USD 2012")
    # one millionth of a factory, at 0.5 kg CO2-Eq per USD
    assert _gwp(s, "Part", "BRIDGE | Chemical factory | Item(s)",
                0.000001, "Item(s)") == pytest.approx(3.15)


def test_heat_from_gas_with_the_output_amount(s, c):
    r = s.run(SETUP + f'''MAKE BRIDGE "Heat", MJ
  PROVIDER "{GAS}"
  OUTPUT 35.4
  INPUT 1 m3
END BRIDGE''')
    assert r.ok, r.errors
    x, _ = _exchanges(c, "BRIDGE | Heat | MJ")
    assert (x["out"].amount, x["out"].unit.name,
            x["out"].flow_property.name) == (35.4, "MJ", "Energy")
    assert (x["in"].amount, x["in"].unit.name) == (1.0, "m3")
    # 35.4 MJ takes 1 m3 at 2 kg CO2-Eq: 1 MJ is 2 / 35.4
    assert _gwp(s, "Kiln", "BRIDGE | Heat | MJ", 35.4, "MJ") == \
        pytest.approx(2.0)


def test_a_let_in_the_block_is_a_parameter_with_its_formula(s, c):
    r = s.run(SETUP + f'''MAKE BRIDGE "Heat", MJ
  PROVIDER "{GAS}"
  PARAMETER gas_lhv_mj_per_m3 = 35.4
  INPUT 1 / gas_lhv_mj_per_m3 m3
END BRIDGE''')
    assert r.ok, r.errors
    x, p = _exchanges(c, "BRIDGE | Heat | MJ")
    assert x["in"].amount == pytest.approx(1 / 35.4)
    assert x["in"].amount_formula == "(1 / gas_lhv_mj_per_m3)"
    assert [(q.name, q.value, q.parameter_scope) for q in p.parameters] == \
        [("gas_lhv_mj_per_m3", 35.4, o.ParameterScope.PROCESS_SCOPE)]
    assert _gwp(s, "Kiln", "BRIDGE | Heat | MJ", 35.4, "MJ") == \
        pytest.approx(2.0)


def test_a_global_variable_in_the_conversion_is_a_global_parameter(s, c):
    r = s.run(SETUP + f'''PARAMETER usd_per_factory = 6300000
MAKE BRIDGE "Chemical factory", Item(s)
  PROVIDER "{BUILDINGS}"
  INPUT usd_per_factory, USD
END BRIDGE''')
    assert r.ok, r.errors
    x, _ = _exchanges(c, "BRIDGE | Chemical factory | Item(s)")
    assert x["in"].amount_formula == "usd_per_factory"
    assert any(q.name == "usd_per_factory"
               and q.parameter_scope == o.ParameterScope.GLOBAL_SCOPE
               for q in c.store["Parameter"].values())


def test_running_again_changes_nothing_or_updates_the_conversion(s, c):
    assert s.run(SETUP + FACTORY).ok
    r = s.run(SETUP + FACTORY)
    assert r.ok and "Bridge exists: BRIDGE | Chemical factory" in r.text
    r = s.run(SETUP + FACTORY.replace("6300000", "7000000"))
    assert r.ok, r.errors
    assert "its conversion updated" in r.text
    x, _ = _exchanges(c, "BRIDGE | Chemical factory | Item(s)")
    assert x["in"].amount == 7000000.0
    assert len(c.by_name(o.Process, "BRIDGE | Chemical factory | Item(s)")) \
        == 1


def test_units_that_differ_without_input_say_how_to_fix_it(s):
    r = s.run(SETUP + f'MAKE BRIDGE "Factory", Item(s)\n  PROVIDER "{BUILDINGS}"\n'
                      'END BRIDGE')
    assert not r.ok
    assert "The bridge is in Item(s)" in r.errors[0]["message"]
    assert "INPUT 1 USD" in r.errors[0]["hint"]


def test_the_input_unit_must_be_the_providers(s):
    r = s.run(SETUP + FACTORY.replace("6300000 USD", "6300000 kg"))
    assert not r.ok
    assert "has no unit kg" in r.errors[0]["message"]


def test_a_waste_bridge_sends_its_output(s, c):
    r = s.run(SETUP + f'''MAKE BRIDGE "Scrap", Item(s) WASTE
  PROVIDER "{WASTE}"
  OUTPUT 12.5 kg
END BRIDGE''')
    assert r.ok, r.errors
    assert "1 Item(s) of the bridge sends 12.5 kg" in r.text
    x, _ = _exchanges(c, "BRIDGE | Scrap | Item(s)")
    assert x["in"].is_quantitative_reference and x["in"].unit.name == \
        "Item(s)"
    assert (x["out"].amount, x["out"].unit.name) == (12.5, "kg")


@pytest.mark.parametrize("block, words", [
    ('  INPUT 5\n', "INPUT needs the unit of the provider's flow"),
    ('  INPUT 5 kg\n  OUTPUT 2 m3\n', "OUTPUT is the bridge's own flow"),
    ('  OUTPUT 2\n', "there is no INPUT line"),
    ('  INPUT 1 kg\n  INPUT 2 kg\n', "two INPUT lines"),
])
def test_conversion_lines_are_checked(block, words):
    with pytest.raises(ParseError) as e:
        parse(f'MAKE BRIDGE "x", MJ\n  PROVIDER "p"\n{block}END BRIDGE')
    assert words in str(e.value)


def test_a_let_needs_an_input_line(s):
    r = s.run(SETUP + f'MAKE BRIDGE "Heat", MJ\n  PROVIDER "{GAS}"\n'
                      '  PARAMETER lhv = 35.4\nEND BRIDGE')
    assert not r.ok
    assert "has no INPUT line" in r.errors[0]["message"]


def test_a_conversion_needs_a_provider(s):
    r = s.run(SETUP + 'MAKE BRIDGE "Heat", MJ\n  INPUT 1 m3\nEND BRIDGE')
    assert not r.ok
    assert "names no PROVIDER" in r.errors[0]["message"]


def test_one_to_one_bridges_are_as_before(s, c):
    r = s.run(SETUP + f'MAKE BRIDGE "Gas", m3\n  PROVIDER "{GAS}"\nEND BRIDGE')
    assert r.ok, r.errors
    x, p = _exchanges(c, "BRIDGE | Gas | m3")
    assert (x["out"].amount, x["in"].amount) == (1.0, 1.0)
    assert not p.parameters
    assert "of the bridge takes" not in r.text


def test_show_process_shows_the_conversion(s):
    assert s.run(SETUP + FACTORY).ok
    r = s.run('SHOW PROCESS "BRIDGE | Chemical factory | Item(s)"')
    assert "Conversion: 1 Item(s) of the bridge takes 6,300,000 USD of " \
           "'Manufacturing buildings'" in r.text


def test_edit_process_amounts_can_use_the_processs_parameters(s, c):
    r = s.run(SETUP + f'''MAKE BRIDGE "Gas", m3
  PROVIDER "{GAS}"
END BRIDGE
MAKE PROCESS "Heat from gas"
  PARAMETER gas_lhv_mj_per_m3 = 35.4
  OUTPUT MAKE FLOW "Heat", 1, MJ, PRODUCT
END PROCESS
EDIT PROCESS "Heat from gas"
  ADD INPUT USE PROCESS "BRIDGE | Gas | m3", 1 / gas_lhv_mj_per_m3, m3
END EDIT''')
    assert r.ok, r.errors
    x, _ = _exchanges(c, "Heat from gas")
    assert x["in"].amount_formula == "(1 / gas_lhv_mj_per_m3)"
    r = s.run('EDIT PROCESS "Heat from gas"\n  UPDATE INPUT "BRIDGE | Gas | m3", '
              '2 / gas_lhv_mj_per_m3, m3\nEND EDIT')
    assert r.ok, r.errors
    x, _ = _exchanges(c, "Heat from gas")
    assert x["in"].amount_formula == "(2 / gas_lhv_mj_per_m3)"
    assert x["in"].amount == pytest.approx(2 / 35.4)
    assert not any(q.name == "gas_lhv_mj_per_m3"
                   for q in c.store["Parameter"].values())   # not global


def test_a_mistyped_name_gets_a_suggestion(s):
    assert s.run(SETUP + 'MAKE PROCESS "Practice part; at plant"\n'
                         '  OUTPUT MAKE FLOW "Practice part", 1, kg, PRODUCT\n'
                         'END PROCESS').ok
    r = s.run('SHOW PROCESS "Pratice part; at plant"')
    assert not r.ok
    said = r.errors[0]["message"] + " " + r.errors[0].get("hint", "")
    assert "Did you mean 'Practice part; at plant'?" in said
    r = s.run('SHOW FLOW "Practise part"')
    said = r.errors[0]["message"] + " " + r.errors[0].get("hint", "")
    assert "Did you mean 'Practice part'?" in said


def test_a_dry_run_knows_the_parameters_of_a_bridge_block():
    """Found running the course's rebuild scripts dry (02/12/2026)."""
    from olcabasic import Session
    r = Session(offline=True).run(f'''MAKE BRIDGE "Heat", MJ
  PROVIDER "{GAS}"
  PARAMETER gas_lhv_mj_per_m3 = 35.4
  INPUT 1 / gas_lhv_mj_per_m3 m3
END BRIDGE''', dry_run=True)
    assert r.ok, r.errors
