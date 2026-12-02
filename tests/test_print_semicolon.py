"""
PRINT takes ; with the BBC BASIC meaning (0.5.1): a ; joins two items
with no gap, a , keeps its two spaces, and a ; at the end of the line
keeps the line open for the next PRINT.
"""

import pytest

from fake_client import seed_ecoinvent_like
from olcabasic import Session


@pytest.fixture
def s():
    return Session(client=seed_ecoinvent_like())


@pytest.mark.parametrize("code, text", [
    ('LET x = 3\nPRINT "Total: "; x', "  Total: 3"),
    ('PRINT "a", 2; "b"', "  a  2b"),
    ('PRINT "Cement:", 300', "  Cement:  300"),
    ('FOR i = 1 TO 3\n  PRINT i; ",";\nNEXT\nPRINT " done"', "  1,2,3, done"),
    ('PRINT "a";\nLET y = 1\nPRINT "b"', "  ab"),
    ('PRINT "open";', "  open"),
    ('PRINT "a";\nPRINT\nPRINT "b"', "  a\n  b"),
    ('PRINT MIN(3; 2); "!"', "  2!"),
])
def test_print_items(s, code, text):
    r = s.run(code)
    assert r.ok, r.errors
    assert r.text == text


def test_an_open_line_is_written_before_other_output(s):
    r = s.run('PRINT "x";\nFIND METHOD "no such method"')
    assert r.ok, r.errors
    assert r.text.splitlines()[0] == "  x"


def test_an_open_line_is_written_before_an_error(s):
    r = s.run('PRINT "x";\nPRINT 1 / 0')
    assert not r.ok
    assert r.text.splitlines()[0] == "  x"


def test_an_open_line_does_not_carry_into_the_next_run(s):
    s.run('PRINT "first";')
    assert s.run('PRINT "second"').text == "  second"
