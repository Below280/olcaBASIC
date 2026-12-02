"""
USD on FLCAC: bug report of 25/11/2026.

Every USEEIO v2.0 flow is measured in 'Producer price, USD 2012', and
FLCAC holds USD in two unit groups ('Currencies' and 'Units of
currency'). olcaBASIC found no flow property for USD, so no bridge to
USEEIO could be built: the course's chemical factory (6,300,000 USD of
Manufacturing buildings) and phosphate rock (0.185 USD per kg).
"""

import olca_schema as o
import pytest

from fake_client import _impacts, seed_ecoinvent_like
from olcabasic import Session
from test_interpreter_lca import SETUP

BUILDINGS = "Manufacturing buildings"


def _currencies(c, provider_property="Producer price, USD 2012"):
    """Two unit groups that both hold a unit called USD, as FLCAC has
    them, three flow properties on them, and a USEEIO-like process."""
    currencies = o.UnitGroup(id="ug-currencies", name="Currencies", units=[
        o.Unit(id="u-usd-a", name="USD", conversion_factor=1.0,
               is_ref_unit=True),
        o.Unit(id="u-eur-a", name="EUR", conversion_factor=1.1)])
    units_of = o.UnitGroup(id="ug-units-of-currency",
                           name="Units of currency", units=[
        o.Unit(id="u-usd-b", name="USD", conversion_factor=1.0,
               is_ref_unit=True)])
    c.put(currencies)
    c.put(units_of)
    for fid, name, group in (
            ("fp-market", "Market value", currencies),
            ("fp-producer", "Producer price, USD 2012", units_of),
            ("fp-purchaser", "Purchaser price, USD 2017", units_of)):
        c.put(o.FlowProperty(id=fid, name=name, unit_group=o.Ref(
            id=group.id, name=group.name, ref_type=o.RefType.UnitGroup)))
    flow = c.add_flow(BUILDINGS, provider_property)
    proc = c.add_background_process(
        BUILDINGS, flow, "USD", category="31-33: Manufacturing/USEEIO",
        impacts=_impacts(gwp=0.5))
    # the unit of the provider's exchange is its own property's USD
    proc.exchanges[0].unit = o.Ref(
        id="u-usd-b" if provider_property != "Market value" else "u-usd-a",
        name="USD", ref_type=o.RefType.Unit)
    c.put(proc)
    return proc


@pytest.fixture
def c():
    client = seed_ecoinvent_like()
    _currencies(client)
    return client


def _bridge(prop_line=""):
    return (SETUP + f'MAKE BRIDGE "{BUILDINGS}", USD\n  PROVIDER "{BUILDINGS}"\n'
            f'{prop_line}END BRIDGE\n')


def _property_of(client, flow_name):
    flow = client.by_name(o.Flow, flow_name)[0]
    return flow.flow_properties[0].flow_property.name


def test_usd_finds_the_useeio_property(c):
    s = Session(client=c)
    assert s.engine._get_fp_ref("USD").name == "Producer price, USD 2012"
    found = s.engine.find_unit("USD")
    assert found["flow_property_name"] == "Producer price, USD 2012"
    assert found["flow_properties"] == [
        "Market value", "Producer price, USD 2012",
        "Purchaser price, USD 2017"]


def test_a_bridge_to_a_useeio_process_builds_and_calculates(c):
    s = Session(client=c)
    r = s.run(_bridge() + f'''MAKE PROCESS "Chemical factory"
  OUTPUT MAKE FLOW "Chemical factory", 1, Item(s), PRODUCT
  INPUT USE PROCESS "BRIDGE | {BUILDINGS} | USD", 6300000, USD
END PROCESS
MAKE SYSTEM "Chemical factory"
CALCULATE "Chemical factory" USING "EF v3.1"''')
    assert r.ok, r.errors
    assert _property_of(c, f"BRIDGE | {BUILDINGS} | USD") == \
        "Producer price, USD 2012"
    bridge = c.by_name(o.Process, f"BRIDGE | {BUILDINGS} | USD")[0]
    for ex in bridge.exchanges:
        # each exchange's USD is the unit of its own flow property
        assert ex.unit.id == "u-usd-b"
    # 6,300,000 USD at 0.5 kg CO2-Eq per USD
    assert "Climate change              3.1500e+06" in r.text


def test_the_bridge_takes_the_providers_property_whatever_it_is_called():
    """A USD property that the built-in table does not name: the
    provider's flow says which one."""
    client = seed_ecoinvent_like()
    _currencies(client, provider_property="Purchaser price, USD 2017")
    s = Session(client=client)
    r = s.run(_bridge())
    assert r.ok, r.errors
    assert _property_of(client, f"BRIDGE | {BUILDINGS} | USD") == \
        "Purchaser price, USD 2017"


def test_property_in_a_bridge_names_the_flow_property(c):
    s = Session(client=c)
    r = s.run(_bridge('  PROPERTY "Producer price, USD 2012"\n'))
    assert r.ok, r.errors
    r = s.run(SETUP + f'MAKE BRIDGE "Buildings again", USD\n  PROVIDER '
                      f'"{BUILDINGS}"\n  PROPERTY "Market value"\nEND BRIDGE')
    assert not r.ok
    assert "none of them is 'Market value'" in r.errors[0]["message"]


def test_a_unit_two_properties_have_needs_property_to_make_a_flow():
    client = seed_ecoinvent_like()
    _currencies(client)
    del client.store["FlowProperty"]["fp-producer"]   # the table's choice
    s = Session(client=client)
    r = s.run(SETUP + 'MAKE FLOW "Licence fee", USD, PRODUCT')
    assert not r.ok
    message = r.errors[0]["message"] + " " + r.errors[0]["hint"]
    assert "more than one flow property" in message
    assert "Market value; Purchaser price, USD 2017" in message
    assert 'PROPERTY "Market value"' in message
    r = s.run(SETUP + 'MAKE FLOW "Licence fee", USD, PRODUCT '
                      'PROPERTY "Market value"')
    assert r.ok, r.errors
    assert _property_of(client, "Licence fee") == "Market value"


def test_property_on_an_exchange_line_makes_the_flow_in_it(c):
    s = Session(client=c)
    r = s.run(SETUP + '''MAKE PROCESS "Licensing"
  OUTPUT MAKE FLOW "Licensing", 1, USD, PRODUCT PROPERTY "Market value"
END PROCESS''')
    assert r.ok, r.errors
    assert _property_of(c, "Licensing") == "Market value"


def test_a_property_without_the_unit_is_refused(c):
    s = Session(client=c)
    r = s.run(SETUP + 'MAKE FLOW "Odd", kg, PRODUCT PROPERTY "Market value"')
    assert not r.ok
    assert "'Market value' is not a flow property with the unit kg" in \
        r.errors[0]["message"]


def test_bridge_with_property_parses():
    from olcabasic.parser import parse
    stmt = parse('MAKE BRIDGE "x", USD\n  PROPERTY "Producer price, USD 2012"\n'
                 'END BRIDGE')[0]
    assert stmt.flow_property.value == "Producer price, USD 2012"


def test_a_system_keeps_its_processs_name_whatever_its_location(c):
    """openLCA added ' - US' to a system made from a process in the US,
    and later commands that used the program's name failed."""
    c.add_location("US", "United States")
    s = Session(client=c)
    r = s.run(SETUP + 'MAKE PROCESS "Boiler"\n  LOCATION "US"\n'
                      '  OUTPUT MAKE FLOW "Heat", 1, MJ, PRODUCT\n'
                      'END PROCESS\nMAKE SYSTEM "Boiler"\nVALIDATE "Boiler"')
    assert r.ok, r.errors
    assert [p.name for p in c.store["ProductSystem"].values()] == ["Boiler"]
    assert "openLCA named the system" not in r.text
