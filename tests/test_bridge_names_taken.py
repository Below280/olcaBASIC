"""
A new bridge must not join another model's bridge without saying so
(report of 30/11/2026). On Day 4 every student's database holds the two
training models, so 'Steel' and 'Electricity' are taken already.
"""

import olca_schema as o
import pytest

from fake_client import _impacts, seed_ecoinvent_like
from olcabasic import Session

MICROALGAE = '''CONFIRM DELETE ON
SET PROCESS FOLDER "00: Training/microalgae example"
SET FLOW FOLDER "00: Training/microalgae example"
MAKE BRIDGE "Steel", kg
  FOLDER "00: Training/microalgae example/bridges/materials"
  PROVIDER "hot rolled steel"
END BRIDGE
'''
COMPOSITE = '''SET PROCESS FOLDER "00: Training/composite example"
SET FLOW FOLDER "00: Training/composite example"
MAKE BRIDGE "Electricity grid", MJ
  FOLDER "00: Training/composite example/bridges/energy"
  PROVIDER "grid power"
  FLOW "BRIDGE | Electricity | MJ"
END BRIDGE
MAKE BRIDGE "Electricity solar", MJ
  FOLDER "00: Training/composite example/bridges/energy"
  PROVIDER "solar power"
  FLOW "BRIDGE | Electricity | MJ"
END BRIDGE
'''
PRACTICE = '''SET PROCESS FOLDER "00: olcaBASIC practice"
SET FLOW FOLDER "00: olcaBASIC practice"
'''


@pytest.fixture
def c():
    client = seed_ecoinvent_like()
    for name, prop, unit, gwp in (
            ("hot rolled steel", "Mass", "kg", 2.0),
            ("cold rolled steel", "Mass", "kg", 2.5),
            ("grid power", "Energy", "MJ", 1.0),
            ("solar power", "Energy", "MJ", 0.1)):
        flow = client.add_flow(name, prop)
        client.add_background_process(name, flow, unit,
                                      impacts=_impacts(gwp=gwp))
    return client


@pytest.fixture
def s(c):
    s = Session(client=c)
    r = s.run(MICROALGAE + COMPOSITE)
    assert r.ok, r.errors
    return s


def _named(c, name):
    return [p for p in c.store["Process"].values() if p.name == name]


def test_the_same_bridge_elsewhere_is_used(s, c):
    r = s.run(PRACTICE + '''MAKE BRIDGE "Steel", kg
  FOLDER "00: olcaBASIC practice/bridges"
  PROVIDER "hot rolled steel"
END BRIDGE
MAKE PROCESS "Steel bracket production"
  OUTPUT MAKE FLOW "steel bracket", 1, Item(s), PRODUCT
  INPUT USE PROCESS "BRIDGE | Steel | kg", 2, kg
END PROCESS''')
    assert r.ok, r.errors
    assert ("Bridge exists: BRIDGE | Steel | kg (kg), in 00: Training/"
            "microalgae example/bridges/materials, with the same provider. "
            "Using it."
            in r.text)
    assert len(_named(c, "BRIDGE | Steel | kg")) == 1


def test_a_different_provider_is_refused(s, c):
    r = s.run(PRACTICE + '''MAKE BRIDGE "Steel", kg
  FOLDER "00: olcaBASIC practice/bridges"
  PROVIDER "cold rolled steel"
END BRIDGE''')
    assert not r.ok
    said = r.errors[0]["message"] + " " + r.errors[0]["hint"]
    assert ("There is already a BRIDGE | Steel | kg in 00: Training/"
            "microalgae example/bridges/materials, linked to 'hot rolled "
            "steel'") in said
    assert 'Give this bridge another name, such as BRIDGE "My steel", kg.' \
        in said
    assert len(_named(c, "BRIDGE | Steel | kg")) == 1


def test_a_different_conversion_is_refused(s):
    r = s.run(PRACTICE + '''MAKE BRIDGE "Steel", kg
  FOLDER "00: olcaBASIC practice/bridges"
  PROVIDER "hot rolled steel"
  INPUT 1.05 kg
END BRIDGE''')
    assert not r.ok
    assert "with another conversion" in r.errors[0]["message"]


def test_a_flow_others_make_is_not_joined_without_flow(s, c):
    r = s.run(PRACTICE + '''MAKE BRIDGE "Electricity", MJ
  FOLDER "00: olcaBASIC practice/bridges"
  PROVIDER "grid power"
END BRIDGE''')
    assert not r.ok
    said = r.errors[0]["message"] + " " + r.errors[0]["hint"]
    assert ("The flow BRIDGE | Electricity | MJ is already made by "
            "BRIDGE | Electricity grid | MJ and BRIDGE | Electricity solar "
            "| MJ (00: Training/composite example/bridges/energy)") in said
    assert 'add FLOW "BRIDGE | Electricity | MJ"' in said
    assert not _named(c, "BRIDGE | Electricity | MJ")


def test_with_flow_it_is_shared_on_purpose(s, c):
    r = s.run(PRACTICE + '''MAKE BRIDGE "Electricity", MJ
  FOLDER "00: olcaBASIC practice/bridges"
  PROVIDER "grid power"
  FLOW "BRIDGE | Electricity | MJ"
END BRIDGE''')
    assert r.ok, r.errors
    flow = next(f for f in c.store["Flow"].values()
                if f.name == "BRIDGE | Electricity | MJ")
    assert len(c.get_providers(flow)) == 3


def test_deleting_a_bridge_leaves_a_shared_flow(s, c):
    r = s.run('CONFIRM DELETE ON\nDELETE PROCESS "BRIDGE | Electricity grid '
              '| MJ"\nDELETE FLOW "BRIDGE | Electricity | MJ"')
    assert not r.ok
    assert "still used by" in r.errors[0]["message"]
    assert any(f.name == "BRIDGE | Electricity | MJ"
               for f in c.store["Flow"].values())


def test_names_of_their_own_build_as_before(s, c):
    r = s.run(PRACTICE + '''MAKE BRIDGE "Bracket steel", kg
  FOLDER "00: olcaBASIC practice/bridges"
  PROVIDER "hot rolled steel"
END BRIDGE
MAKE BRIDGE "Bracket electricity", MJ
  FOLDER "00: olcaBASIC practice/bridges"
  PROVIDER "grid power"
END BRIDGE''')
    assert r.ok, r.errors
    assert "Bridge created: BRIDGE | Bracket steel | kg" in r.text
