"""
DELETE FOLDER "path" WITH CONTENTS (report of 30/11/2026): clearing the
Day 4 practice folder took about four minutes, and students had to name
every system, process and flow in the right order.
"""

import olca_schema as o
import pytest

from fake_client import _impacts, seed_ecoinvent_like
from olcabasic import Session

PRACTICE = '''CONFIRM DELETE ON
SET PROCESS FOLDER "00: olcaBASIC practice"
SET FLOW FOLDER "00: olcaBASIC practice/flows"
PARAMETER resin_mass = 2
MAKE BRIDGE "Bracket steel", kg
  FOLDER "00: olcaBASIC practice/bridges"
  PROVIDER "hot rolled steel"
END BRIDGE
MAKE PROCESS "Steel bracket production"
  OUTPUT MAKE FLOW "steel bracket", 1, Item(s), PRODUCT
  INPUT USE PROCESS "BRIDGE | Bracket steel | kg", resin_mass, kg
END PROCESS
MAKE SYSTEM "Steel bracket production"
'''


@pytest.fixture
def c():
    client = seed_ecoinvent_like()
    flow = client.add_flow("hot rolled steel", "Mass")
    client.add_background_process("hot rolled steel", flow, "kg",
                                  impacts=_impacts(gwp=2.0))
    return client


@pytest.fixture
def s(c):
    s = Session(client=c)
    r = s.run(PRACTICE)
    assert r.ok, r.errors
    return s


def _in_practice(c, kind):
    return [d for d in c.store[kind].values()
            if (d.category or "").startswith("00: olcaBASIC practice")]


def test_everything_goes_in_the_right_order(s, c):
    processes = len(c.store["Process"])
    r = s.run('CONFIRM DELETE ON\n'
              'DELETE FOLDER "00: olcaBASIC practice" WITH CONTENTS')
    assert r.ok, r.errors
    assert "Deleted 1 product system, 2 processes, 2 flows" in r.text
    for kind in ("ProductSystem", "Process", "Flow"):
        assert not _in_practice(c, kind)
    assert len(c.store["Process"]) == processes - 2
    assert not c.store["ProductSystem"]
    assert "Deleted process folder: 00: olcaBASIC practice" in r.text
    # the global parameter is not in a folder: say so, and how
    assert 'DELETE PARAMETER "resin_mass"' in r.text


def test_each_process_outside_is_read_once(s, c):
    c.calls.clear()
    r = s.run('CONFIRM DELETE ON\n'
              'DELETE FOLDER "00: olcaBASIC practice" WITH CONTENTS')
    assert r.ok, r.errors
    reads = [x for x in c.calls if x[0] == "get" and x[1] == "Process"]
    assert len(reads) == len({x[2] for x in reads})


def test_a_process_outside_that_uses_it_stops_everything(s, c):
    r = s.run('SET PROCESS FOLDER "00: Training/composite example"\n'
              'MAKE PROCESS "Composite part"\n'
              '  OUTPUT MAKE FLOW "Composite part", 1, Item(s), PRODUCT\n'
              '  INPUT USE PROCESS "BRIDGE | Bracket steel | kg", 1, kg\n'
              'END PROCESS')
    assert r.ok, r.errors
    before = {k: len(v) for k, v in c.store.items()}
    r = s.run('CONFIRM DELETE ON\n'
              'DELETE FOLDER "00: olcaBASIC practice" WITH CONTENTS')
    assert not r.ok
    message = r.errors[0]["message"]
    assert "nothing was deleted" in message
    assert "process 'Composite part' (in 00: Training/composite example)" \
        in message
    assert {k: len(v) for k, v in c.store.items()} == before


def test_it_needs_confirm(s, c):
    r = s.run('CONFIRM DELETE OFF\n'
              'DELETE FOLDER "00: olcaBASIC practice" WITH CONTENTS')
    assert not r.ok
    assert "CONFIRM DELETE ON" in (r.errors[0].get("hint") or "")
    assert _in_practice(c, "Process")


def test_other_kinds_in_the_folder_stop_it(s, c):
    c.put(o.Source(id="src", name="My notes",
                   category="00: olcaBASIC practice"))
    r = s.run('CONFIRM DELETE ON\n'
              'DELETE FOLDER "00: olcaBASIC practice" WITH CONTENTS')
    assert not r.ok
    assert "source 'My notes'" in r.errors[0]["message"]
    assert _in_practice(c, "Process")


def test_background_folders_are_refused(s):
    r = s.run('CONFIRM DELETE ON\nDELETE FOLDER "C:Manufacturing" '
              'WITH CONTENTS')
    assert not r.ok
    assert "background data" in r.errors[0]["message"]


def test_something_deleted_meanwhile_counts_as_gone(s, c):
    """Found live: another session cleared the same folder while this
    one read it, and openLCA said 404 for a process already gone."""
    real_delete = c.delete
    gone = next(p for p in c.store["Process"].values()
                if p.name == "Steel bracket production")

    def delete(entity):
        if entity.id == gone.id:
            c.store["Process"].pop(gone.id, None)
            return None              # what olca-ipc returns on a 404
        return real_delete(entity)
    c.delete = delete
    r = s.run('CONFIRM DELETE ON\n'
              'DELETE FOLDER "00: olcaBASIC practice" WITH CONTENTS')
    assert r.ok, r.errors
    assert not _in_practice(c, "Process")
