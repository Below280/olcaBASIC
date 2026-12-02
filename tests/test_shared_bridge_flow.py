"""
FLOW in a BRIDGE block: bridges that share one flow (report of
30/11/2026). In the Day 2 course model the grid bridge, the solar bridge
and electricity_switch all make 'electricity (bridge)', so the main
process can take electricity from any of them: openLCA only offers
providers that make the same flow.
"""

import olca_schema as o
import pytest

from fake_client import _impacts, seed_ecoinvent_like
from olcabasic import Session
from test_interpreter_lca import SETUP

SHARED = "BRIDGE | Electricity | MJ"
BRIDGES = f'''MAKE BRIDGE "Electricity grid", MJ
  PROVIDER "grid power"
  FLOW "{SHARED}"
END BRIDGE
MAKE BRIDGE "Electricity solar", MJ
  PROVIDER "solar power"
  FLOW "{SHARED}"
END BRIDGE
'''
SWITCH = f'''MAKE PROCESS "electricity_switch"
  PARAMETER sw = 0
  PARAMETER grid = IF(sw = 0; 1; 0)
  PARAMETER solar = IF(sw = 1; 1; 0)
  OUTPUT MAKE FLOW "{SHARED}", 1, MJ, PRODUCT
  INPUT USE PROCESS "BRIDGE | Electricity grid | MJ", grid, MJ
  INPUT USE PROCESS "BRIDGE | Electricity solar | MJ", solar, MJ
END PROCESS
'''


@pytest.fixture
def c():
    client = seed_ecoinvent_like()
    for name, gwp in (("grid power", 1.0), ("solar power", 0.1)):
        flow = client.add_flow(name, "Energy")
        client.add_background_process(name, flow, "MJ",
                                      impacts=_impacts(gwp=gwp))
    return client


@pytest.fixture
def s(c):
    return Session(client=c)


def _flow_of(c, process):
    p = c.by_name(o.Process, process)[0]
    return next(x.flow for x in p.exchanges if x.is_quantitative_reference)


def test_two_bridges_and_the_switch_make_one_flow(s, c):
    r = s.run(SETUP + BRIDGES + SWITCH)
    assert r.ok, r.errors
    flows = [f for f in c.store["Flow"].values() if f.name == SHARED]
    assert len(flows) == 1
    for p in ("BRIDGE | Electricity grid | MJ",
              "BRIDGE | Electricity solar | MJ", "electricity_switch"):
        assert _flow_of(c, p).id == flows[0].id
    providers = {tf.provider.name for tf in c.get_providers(flows[0])}
    assert providers == {"BRIDGE | Electricity grid | MJ",
                         "BRIDGE | Electricity solar | MJ",
                         "electricity_switch"}


def test_show_process_names_the_others_that_make_the_flow(s):
    assert s.run(SETUP + BRIDGES + SWITCH).ok
    r = s.run('SHOW PROCESS "BRIDGE | Electricity grid | MJ"')
    assert (f"Its flow, {SHARED}, is shared with: "
            "BRIDGE | Electricity solar | MJ, electricity_switch") in r.text


def test_a_main_process_can_take_it_from_the_switch(s, c):
    r = s.run(SETUP + BRIDGES + SWITCH + f'''MAKE PROCESS "Part"
  OUTPUT MAKE FLOW "Part", 1, Item(s), PRODUCT
  INPUT USE PROCESS "electricity_switch", 10, MJ
END PROCESS
MAKE SYSTEM "Part"
CALCULATE "Part" USING "EF v3.1" CATEGORY "Climate change"''')
    assert r.ok, r.errors
    row = next(ln for ln in r.text.splitlines()
               if ln.strip().startswith("Climate change "))
    assert float(row.split()[2]) == pytest.approx(10.0)   # all grid


def test_without_flow_each_bridge_has_its_own(s, c):
    r = s.run(SETUP + BRIDGES.replace(f'  FLOW "{SHARED}"\n', ""))
    assert r.ok, r.errors
    assert _flow_of(c, "BRIDGE | Electricity grid | MJ").name == \
        "BRIDGE | Electricity grid | MJ"
    assert not [f for f in c.store["Flow"].values() if f.name == SHARED]


def test_the_shared_flow_must_have_the_bridges_unit(s):
    r = s.run(SETUP + BRIDGES + '''MAKE BRIDGE "Electricity by mass", kg
  PROVIDER "grid power"
  INPUT 3.6 MJ
  FLOW "BRIDGE | Electricity | MJ"
END BRIDGE''')
    assert not r.ok
    assert "has no unit kg: its units are" in r.errors[0]["message"]
    assert "MJ" in r.errors[0]["message"]


def test_a_bridge_keeps_the_flow_it_was_made_with(s):
    assert s.run(SETUP + BRIDGES).ok
    r = s.run(SETUP + BRIDGES.replace(SHARED, "BRIDGE | Power | MJ"))
    assert not r.ok
    assert "its flow is 'BRIDGE | Electricity | MJ'" in r.errors[0]["message"]


def test_running_the_blocks_again_changes_nothing(s, c):
    assert s.run(SETUP + BRIDGES + SWITCH).ok
    r = s.run(SETUP + BRIDGES + SWITCH)
    assert r.ok, r.errors
    assert len([f for f in c.store["Flow"].values() if f.name == SHARED]) == 1
    assert len(c.by_name(o.Process, "BRIDGE | Electricity grid | MJ")) == 1


def test_the_switch_takes_the_shared_flow_from_another_folder(c):
    s = Session(client=c)
    r = s.run('SET PROCESS FOLDER "00: Test/bridges"\n'
              'SET FLOW FOLDER "00: Test/bridges"\n' + BRIDGES
              + 'SET PROCESS FOLDER "00: Test"\nSET FLOW FOLDER "00: Test flows"\n'
              + SWITCH)
    assert r.ok, r.errors
    assert len([f for f in c.store["Flow"].values() if f.name == SHARED]) == 1
