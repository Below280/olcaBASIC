"""
python -m olcabasic run file.baslca asks INPUT at a terminal (0.5.1), as
RUN does at the > prompt; with --unattended, or with no terminal, it
takes the DEFAULT.
"""

import sys

import pytest

from olcabasic import __main__ as cli


@pytest.fixture
def program(tmp_path):
    f = tmp_path / "ask.baslca"
    f.write_text('INPUT "How many", n DEFAULT 1\nPRINT "n is "; n\n')
    return f


def _run(monkeypatch, capsys, argv, terminal, answer="7"):
    monkeypatch.setattr(sys, "argv", ["olcabasic"] + argv)
    monkeypatch.setattr(cli, "_at_a_terminal", lambda: terminal)
    monkeypatch.setattr("builtins.input", lambda prompt="": answer)
    cli.main()
    return capsys.readouterr().out


def test_at_a_terminal_input_asks(monkeypatch, capsys, program):
    out = _run(monkeypatch, capsys, ["run", str(program), "--no-connect"],
               terminal=True)
    assert "n is 7" in out and "nobody to ask" not in out


def test_unattended_takes_the_default(monkeypatch, capsys, program):
    out = _run(monkeypatch, capsys,
               ["run", str(program), "--no-connect", "--unattended"],
               terminal=True)
    assert "n is 1" in out and "nobody to ask" in out


def test_with_no_terminal_it_takes_the_default(monkeypatch, capsys, program):
    out = _run(monkeypatch, capsys, ["run", str(program), "--no-connect"],
               terminal=False)
    assert "n is 1" in out


def test_running_a_program_starts_with_one_line(monkeypatch, capsys,
                                                program):
    out = _run(monkeypatch, capsys, ["run", str(program), "--no-connect"],
               terminal=False)
    assert out.splitlines()[0] == \
        "=====running code in olcaBASIC on openLCA====="
    assert "Below280" not in out and "Ready." not in out
