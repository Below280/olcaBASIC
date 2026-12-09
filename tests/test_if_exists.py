"""
What MAKE does when what it makes is there already (0.5.2): IF EXISTS
USE | PAUSE | RENAME | ASK on the MAKE line, SET IF EXISTS for the rest
of the program, and asking at the terminal when neither is given. And
processes in any of your own 00: folders link to each other directly.
"""

import olca_schema as o
import pytest

from fake_client import seed_ecoinvent_like
from olcabasic import Session
from olcabasic.parser import ParseError, parse
from test_interpreter_lca import B_STEEL, BRIDGES, SETUP

BRACKET = f'''MAKE PROCESS "Bracket"{{clause}}
  OUTPUT MAKE FLOW "Bracket", 1, kg, PRODUCT
  INPUT USE PROCESS "{B_STEEL}", {{amount}}, kg
END PROCESS
'''


def bracket(clause="", amount=2):
    return BRACKET.format(clause=clause, amount=amount)


@pytest.fixture
def c():
    return seed_ecoinvent_like()


@pytest.fixture
def s(c):
    session = Session(client=c)
    assert session.run(SETUP + BRIDGES + bracket()).ok
    return session


def named(c, cls, name):
    return [e for e in c.store[cls.__name__].values() if e.name == name]


def steel(c, proc):
    """The steel amounts of a process (a bare number is written as a
    parameter of the process)."""
    p, = named(c, o.Process, proc)
    values = {q.name: q.value for q in p.parameters or []}
    return [values.get(x.amount_formula, x.amount) for x in p.exchanges
            if "steel" in x.flow.name.lower()]


# ── parsing ──────────────────────────────────────────────────

def test_if_exists_parses_on_every_make_line():
    for code, cls in ((bracket(" IF EXISTS RENAME"), "ProcessStmt"),
                      ('MAKE SYSTEM "a" IF EXISTS USE', "SystemStmt"),
                      ('MAKE FLOW "x", kg, PRODUCT IF EXISTS PAUSE',
                       "FlowStmt"),
                      ('MAKE BRIDGE "Heat", MJ IF EXISTS ASK\n  PROVIDER '
                       '"x"\nEND BRIDGE', "BridgeStmt")):
        stmt = parse(code)[0]
        assert type(stmt).__name__ == cls and stmt.if_exists


def test_set_if_exists_and_its_errors():
    assert parse("SET IF EXISTS RENAME")[0].policy == "RENAME"
    with pytest.raises(ParseError, match="needs USE, PAUSE, RENAME or ASK"):
        parse("SET IF EXISTS MAYBE")
    with pytest.raises(ParseError, match="needs USE, PAUSE, RENAME or ASK"):
        parse('MAKE SYSTEM "a" IF EXISTS')


# ── nobody to ask: as before ─────────────────────────────────

def test_unattended_a_matching_block_is_used(s):
    r = s.run(SETUP + bracket())
    assert r.ok and "matches this block" in r.text


def test_unattended_a_changed_block_pauses(s, c):
    r = s.run(SETUP + bracket(amount=3))
    assert not r.ok and "differs from this block" in r.errors[0]["message"]
    assert "IF EXISTS RENAME" in r.errors[0]["hint"]
    assert steel(c, "Bracket") == [2.0]


# ── IF EXISTS on the line ────────────────────────────────────

def test_use_takes_what_is_there(s, c):
    r = s.run(SETUP + bracket(" IF EXISTS USE", amount=3))
    assert r.ok, r.errors
    assert "Used as it is (IF EXISTS USE)" in r.text
    assert steel(c, "Bracket") == [2.0]


def test_pause_stops_even_when_it_matches(s):
    r = s.run(SETUP + bracket(" IF EXISTS PAUSE") + 'PRINT "after"')
    assert not r.ok and "Paused here" in r.errors[0]["message"]
    assert "after" not in r.text


def test_rename_makes_a_second_one_and_later_lines_follow(s, c):
    r = s.run(SETUP + bracket(" IF EXISTS RENAME", amount=3) + '''
MAKE PROCESS "Frame"
  OUTPUT MAKE FLOW "Frame", 1, kg, PRODUCT
  INPUT USE PROCESS "Bracket", 4, kg
END PROCESS
MAKE SYSTEM "Bracket"''')
    assert r.ok, r.errors
    assert steel(c, "Bracket") == [2.0] and steel(c, "Bracket (2)") == [3.0]
    # its product is renamed with it, so it is not a second provider
    assert named(c, o.Flow, "Bracket (2)")
    frame, = named(c, o.Process, "Frame")
    assert [x.flow.name for x in frame.exchanges if x.is_input] \
        == ["Bracket (2)"]
    assert named(c, o.ProductSystem, "Bracket (2)")
    assert "later lines that name 'Bracket' get 'Bracket (2)'" in r.text


def test_set_if_exists_is_for_every_make_after_it(s, c):
    r = s.run(SETUP + "SET IF EXISTS USE\n" + bracket(amount=3))
    assert r.ok and steel(c, "Bracket") == [2.0]
    # the line's own IF EXISTS wins
    r = s.run(SETUP + "SET IF EXISTS USE\n"
              + bracket(" IF EXISTS RENAME", amount=3))
    assert r.ok and named(c, o.Process, "Bracket (2)")


def test_a_system_that_is_there(s, c):
    assert s.run('MAKE SYSTEM "Bracket"').ok
    r = s.run('MAKE SYSTEM "Bracket" IF EXISTS PAUSE')
    assert not r.ok and "Paused here" in r.errors[0]["message"]
    r = s.run('MAKE SYSTEM "Bracket" IF EXISTS RENAME\n'
              'CALCULATE "Bracket" USING "EF v3.1"')
    assert r.ok, r.errors
    assert len(named(c, o.ProductSystem, "Bracket (2)")) == 1
    assert "Bracket (2)" in r.text


def test_a_flow_that_is_there(s, c):
    r = s.run(SETUP + 'MAKE FLOW "Bracket", kg, PRODUCT IF EXISTS RENAME')
    assert r.ok and named(c, o.Flow, "Bracket (2)")
    r = s.run(SETUP + 'MAKE FLOW "Bracket", kg, PRODUCT IF EXISTS PAUSE')
    assert not r.ok


def test_a_bridge_that_is_there(s, c):
    code = (SETUP + f'MAKE BRIDGE "steel", kg IF EXISTS RENAME\n  PROVIDER '
            f'"market for test steel, low-alloyed"\nEND BRIDGE')
    r = s.run(code)
    assert r.ok, r.errors
    assert named(c, o.Process, "BRIDGE | steel (2) | kg")


# ── asking at the terminal ───────────────────────────────────

def test_the_terminal_asks_and_enter_uses_a_matching_one(s, capsys):
    from olcabasic.output import PrintSink
    i = s.interpreter
    i.out = PrintSink()
    i.unattended = False
    typed = [""]
    i.out.ask = lambda prompt: (print(prompt), typed.pop(0))[1]
    i.run_program(SETUP + bracket())
    out = capsys.readouterr().out
    assert "exists in 00: Test and matches this block" in out
    assert "Use it (U), make this one under a new name (R), or pause (P)? " \
           "[U]" in out


def test_the_terminal_asks_and_r_renames(s, c, capsys):
    from olcabasic.output import PrintSink
    i = s.interpreter
    i.out = PrintSink()
    i.unattended = False
    typed = ["r", "Bracket, thicker"]
    i.out.ask = lambda prompt: typed.pop(0)
    i.run_program(SETUP + bracket(amount=3))
    out = capsys.readouterr().out
    assert "differs from this block in 1 place" in out
    assert steel(c, "Bracket, thicker") == [3.0]
    assert steel(c, "Bracket") == [2.0]


def test_the_terminal_p_pauses(s, c):
    from olcabasic.errors import BasicError
    from olcabasic.output import PrintSink
    i = s.interpreter
    i.out = PrintSink()
    i.unattended = False
    i.out.ask = lambda prompt: "p"
    with pytest.raises(BasicError, match="Paused here"):
        i.run_program(SETUP + bracket(amount=3))


# ── 00: folders ──────────────────────────────────────────────

def test_a_process_in_another_00_folder_links_directly(s, c):
    r = s.run('SET PROCESS FOLDER "00: Day 5"\nSET FLOW FOLDER "00: Day 5"\n'
              'MAKE PROCESS "Frame"\n'
              '  OUTPUT MAKE FLOW "Frame", 1, kg, PRODUCT\n'
              '  INPUT USE PROCESS "Bracket", 4, kg\n'
              'END PROCESS')
    assert r.ok, r.errors


def test_a_system_using_another_00_folder_calculates(s, c):
    """The bridge rule at CALCULATE (BR-03) read a process in another
    00: folder as background, so MAKE PROCESS let it in and CALCULATE
    refused it (0.6.0, found live 09/12/2026)."""
    assert s.run(SETUP + bracket()).ok
    r = s.run('SET PROCESS FOLDER "00: Day 5"\nSET FLOW FOLDER "00: Day 5"\n'
              'MAKE PROCESS "Frame"\n'
              '  OUTPUT MAKE FLOW "Frame", 1, kg, PRODUCT\n'
              '  INPUT USE PROCESS "Bracket", 4, kg\n'
              'END PROCESS\n'
              'MAKE SYSTEM "Frame"\n'
              'CALCULATE "Frame" USING "EF v3.1"')
    assert r.ok, r.errors


def test_a_process_from_another_00_folder_gets_a_note(s, c):
    """A name that matches a process in someone else's 00: folder links
    to it directly; say so (0.6.1)."""
    later = Session(client=c)
    frame = ('MAKE PROCESS "Frame"\n'
             '  OUTPUT MAKE FLOW "Frame", 1, kg, PRODUCT\n'
             '  INPUT USE PROCESS "Bracket", 4, kg\n'
             'END PROCESS\n')
    r = later.run('SET FOLDER "00: Day 5"\n' + frame)
    assert r.ok, r.errors
    assert r.text.count("NOTE: 'Bracket' is in") == 1
    assert "another of your 00: folders" in r.text
    bracket_folder, = {p.category for p in named(c, o.Process, "Bracket")}
    again = Session(client=c)
    r = again.run(f'SET FOLDER "{bracket_folder}"\n'
                  + frame.replace("Frame", "Frame2"))
    assert r.ok, r.errors
    assert "NOTE: 'Bracket' is in" not in r.text


def test_a_process_outside_00_folders_still_needs_a_bridge(s, c):
    r = s.run(SETUP + 'MAKE PROCESS "Frame"\n'
              '  OUTPUT MAKE FLOW "Frame", 1, kg, PRODUCT\n'
              '  INPUT USE PROCESS "market for test steel, low-alloyed", 1, '
              'kg\nEND PROCESS')
    assert not r.ok and "starts with '00:'" in r.errors[0]["message"]


def test_with_no_folder_set_it_builds_in_the_default_folder(c):
    s = Session(client=c)
    r = s.run(f'MAKE PROCESS "Loose"\n'
              f'  OUTPUT MAKE FLOW "Loose", 1, kg, PRODUCT\nEND PROCESS')
    assert r.ok, r.errors
    assert r.text.count('No folder specified, so in "00: Default folder"') == 1
    p, = named(c, o.Process, "Loose")
    f, = named(c, o.Flow, "Loose")
    assert p.category == f.category == "00: Default folder"


def test_a_system_made_with_no_folder_set_goes_with_its_process(s, c):
    """It was said to go in '00: Default folder' (0.6.2)."""
    r = Session(client=c).run('MAKE SYSTEM "Bracket"')
    assert r.ok, r.errors
    assert "00: Default folder" not in r.text
    system, = named(c, o.ProductSystem, "Bracket")
    process, = named(c, o.Process, "Bracket")
    assert system.category == process.category


def test_a_folder_path_under_00_counts_as_your_own(s, c):
    r = s.run('SET FOLDER "00:training/composites/infrastructure"\n'
              'MAKE PROCESS "Deck"\n'
              '  OUTPUT MAKE FLOW "Deck", 1, kg, PRODUCT\n'
              '  INPUT USE PROCESS "Bracket", 2, kg\n'
              'END PROCESS\n'
              'MAKE PROCESS "Span"\n'
              '  OUTPUT MAKE FLOW "Span", 1, kg, PRODUCT\n'
              '  INPUT USE PROCESS "Deck", 2, kg\n'
              'END PROCESS')
    assert r.ok, r.errors
    deck, = named(c, o.Process, "Deck")
    assert deck.category == "00:training/composites/infrastructure"
