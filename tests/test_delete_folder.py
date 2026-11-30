"""
DELETE FOLDER (report of 30/11/2026): after the practice exercise and
its clean-up, each student was left with an empty '00: olcaBASIC
practice' folder, which only openLCA itself could remove.
"""

import pytest

from fake_client import seed_ecoinvent_like
from olcabasic import Session
from olcabasic.engine.locations import key_of

PRACTICE = '''SET PROCESS FOLDER "00: olcaBASIC practice"
SET FLOW FOLDER "00: olcaBASIC practice/Flows"
MAKE PROCESS "Practice part"
  OUTPUT MAKE FLOW "Practice part", 1, kg, PRODUCT
END PROCESS
'''


@pytest.fixture
def c():
    return seed_ecoinvent_like()


@pytest.fixture
def s(c):
    return Session(client=c)


def _folders(c):
    return set(c.folders)


def test_an_empty_folder_and_the_empty_ones_inside_go(s, c):
    assert s.run(PRACTICE).ok
    r = s.run('CONFIRM DELETE ON\nDELETE PROCESS "Practice part"\n'
              'DELETE FLOW "Practice part"')
    assert r.ok, r.errors
    assert key_of("flow/00: olcabasic practice/flows") in c.folders
    r = s.run('CONFIRM DELETE ON\nDELETE FOLDER "00: olcaBASIC practice"')
    assert r.ok, r.errors
    assert "Deleted flow folder: 00: olcaBASIC practice/Flows" in r.text
    assert "Deleted process folder: 00: olcaBASIC practice" in r.text
    assert not [i for i in c.folders if i in {
        key_of("process/00: olcabasic practice"),
        key_of("flow/00: olcabasic practice"),
        key_of("flow/00: olcabasic practice/flows")}]
    # the inner folder goes before the outer one
    lines = [ln.strip() for ln in r.text.splitlines()]
    assert lines.index("Deleted flow folder: 00: olcaBASIC practice/Flows") \
        < lines.index("Deleted flow folder: 00: olcaBASIC practice")


def test_a_folder_with_something_in_it_is_refused(s, c):
    assert s.run(PRACTICE).ok
    r = s.run('CONFIRM DELETE ON\nDELETE FOLDER "00: olcaBASIC practice"')
    assert not r.ok
    message = r.errors[0]["message"]
    assert "still holds 2 things" in message
    assert "process 'Practice part'" in message and "flow 'Practice part'" \
        in message
    assert key_of("process/00: olcabasic practice") in c.folders


def test_it_asks_without_confirm(s):
    assert s.run(PRACTICE).ok
    s.run('CONFIRM DELETE ON\nDELETE PROCESS "Practice part"\n'
          'DELETE FLOW "Practice part"\nCONFIRM DELETE OFF')
    r = s.run('DELETE FOLDER "00: olcaBASIC practice"')
    assert not r.ok
    assert "CONFIRM DELETE ON" in (r.errors[0].get("hint") or "")


def test_a_folder_that_is_not_there(s):
    r = s.run('CONFIRM DELETE ON\nDELETE FOLDER "00: Nothing here"')
    assert r.ok and "Not found: folder 00: Nothing here" in r.text


def test_background_folders_are_refused(s):
    r = s.run('CONFIRM DELETE ON\nDELETE FOLDER "C:Manufacturing"')
    assert not r.ok
    assert "background data" in r.errors[0]["message"]


def test_a_folder_name_spelt_two_ways_is_one_folder(s, c):
    """openLCA lists folders by name, and 'Bridges' (in one tree) and
    'bridges' (in another) have one id under a path: it was deleted twice
    and the second time openLCA said 404 (found live, 30/11/2026)."""
    s.run('SET PROCESS FOLDER "00: Other/Bridges"\nMAKE PROCESS "x"\n'
          '  OUTPUT MAKE FLOW "x", 1, kg, PRODUCT\nEND PROCESS\n'
          'SET PROCESS FOLDER "00: olcaBASIC practice/bridges"\n'
          'MAKE PROCESS "y"\n  OUTPUT MAKE FLOW "y", 1, kg, PRODUCT\n'
          'END PROCESS\nCONFIRM DELETE ON\nDELETE PROCESS "y"\n'
          'DELETE FLOW "y"')
    r = s.run('CONFIRM DELETE ON\nDELETE FOLDER "00: olcaBASIC practice"')
    assert r.ok, r.errors
    assert r.text.count("Deleted process folder: 00: olcaBASIC practice/") \
        == 1
