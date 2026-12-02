"""
FLCAC's library folders are background on an FLCAC database (decided
30/11/2026): 'Bridge Processes', 'Equipment', 'Proxy Processes', 'Other
Activities' and 'demands'. Their top folders carry no NAICS code, so
olcaBASIC took them for a model's own: DELETE FLOW, DELETE PARAMETER and
DELETE FOLDER ... WITH CONTENTS read every process in them (about 300 on
Commons Merged Hybrid).

1. Only on FLCAC: folders with those names elsewhere are a model's.
2. A model's own process cannot name one: it goes through a bridge.
3. A bridge's PROVIDER can name one (the microalgae model's citric acid
   bridge takes 'Citric acid Bridge; USLCI to USEEIO').
"""

import pytest

from fake_client import FakeClient, _impacts
from olcabasic import Session, background

CITRIC = "Citric acid Bridge; USLCI to USEEIO"
SETUP = '''CONFIRM DELETE ON
SET PROCESS FOLDER "00: Training/microalgae example"
SET FLOW FOLDER "00: Training/microalgae example"
'''


def _flcac():
    c = FakeClient()
    mass = c.add_unit_group("Units of mass", {"kg": 1.0}, "kg")
    usd = c.add_unit_group("Units of currency", {"USD": 1.0}, "USD")
    items = c.add_unit_group("Units of items", {"Item(s)": 1.0}, "Item(s)")
    for name, group in (("Mass", mass), ("Goods transport (mass*distance)",
                                         mass),
                        ("Duration", mass),
                        ("Producer price, USD 2012", usd),
                        ("Number of items", items)):
        c.add_flow_property(name, group)
    chem = c.add_flow("Other basic organic chemicals", "Producer price, "
                      "USD 2012", category="31-33: Manufacturing")
    c.add_background_process("Other basic organic chemicals", chem, "USD",
                             category="31-33: Manufacturing/325",
                             impacts=_impacts(gwp=0.8))
    citric = c.add_flow("Citric acid; at plant", "Mass",
                        category="Bridge Processes/USLCI to USEEIO")
    c.add_background_process(CITRIC, citric, "kg",
                             category="Bridge Processes/USLCI to USEEIO",
                             impacts=_impacts(gwp=1.8))
    return c


def test_only_on_flcac():
    assert not background.is_background_folder("Equipment/pumps")
    assert background.is_bridge("x", "Bridge Processes/USLCI to USEEIO")
    background.set_database_family("flcac")
    for top in ("Bridge Processes", "Equipment", "Proxy Processes",
                "Other Activities", "demands", "equipment"):
        assert background.is_background_folder(f"{top}/x")
    assert not background.is_bridge("x", "Bridge Processes/USLCI to USEEIO")
    assert background.is_bridge("BRIDGE | Steel | kg", "00: Model/bridges")
    background.set_database_family("ecoinvent")
    assert not background.is_background_folder("Equipment/pumps")


def test_the_session_sets_it_from_the_database():
    s = Session(client=_flcac())
    assert s.engine._detect_database_family() == "flcac"
    assert background.is_background_folder("Bridge Processes/x")


def test_a_process_cannot_name_an_flcac_bridge_process():
    s = Session(client=_flcac())
    r = s.run(SETUP + f'''MAKE PROCESS "Microalgae"
  OUTPUT MAKE FLOW "Microalgae", 1, kg, PRODUCT
  INPUT USE PROCESS "{CITRIC}", 0.1, kg
END PROCESS''')
    assert not r.ok
    assert "background process" in r.errors[0]["message"]


def test_a_bridge_can_name_one_as_its_provider():
    c = _flcac()
    s = Session(client=c)
    r = s.run(SETUP + f'''MAKE BRIDGE "Citric acid", kg
  FOLDER "00: Training/microalgae example/bridges/chemicals"
  PROVIDER "{CITRIC}"
END BRIDGE
MAKE PROCESS "Microalgae"
  OUTPUT MAKE FLOW "Microalgae", 1, kg, PRODUCT
  INPUT USE PROCESS "BRIDGE | Citric acid | kg", 0.1, kg
END PROCESS
MAKE SYSTEM "Microalgae"
VALIDATE "Microalgae"''')
    assert r.ok, r.errors
    assert "no bridge" not in r.text


def test_delete_folder_with_contents_reads_no_library_process():
    c = _flcac()
    for i in range(5):
        f = c.add_flow(f"pump {i}", "Mass", category="Equipment/pumps")
        c.add_background_process(f"pump {i}", f, "kg",
                                 category="Equipment/pumps",
                                 impacts=_impacts(gwp=1.0))
    s = Session(client=c)
    assert s.run('SET PROCESS FOLDER "00: olcaBASIC practice"\n'
                 'MAKE PROCESS "x"\n  OUTPUT MAKE FLOW "x", 1, kg, PRODUCT\n'
                 'END PROCESS').ok
    c.calls.clear()
    r = s.run('CONFIRM DELETE ON\n'
              'DELETE FOLDER "00: olcaBASIC practice" WITH CONTENTS')
    assert r.ok, r.errors
    assert "read 0 processes outside the folder" in r.text
