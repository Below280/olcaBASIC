"""Running a .baslca file from the command line prints the error's line
and hint, not just its message (found 30/11/2026: the 'how to fix it'
of a refused BRIDGE was not on screen)."""

import subprocess
import sys


def test_a_program_file_error_prints_its_line_and_hint(tmp_path):
    program = tmp_path / "p.baslca"
    program.write_text('LET a = 1\nPRINT MIN(3, 2)\n', encoding="utf-8")
    run = subprocess.run([sys.executable, "-m", "olcabasic", "--no-connect",
                          "run", str(program)],
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 1
    assert "Line 2:" in run.stdout
    assert "For example: MIN(a; b)" in run.stdout


def test_a_runtime_error_prints_its_hint(tmp_path):
    program = tmp_path / "p.baslca"
    program.write_text('LET e = 1\nFIND PROCESS "x"\n', encoding="utf-8")
    run = subprocess.run([sys.executable, "-m", "olcabasic", "--no-connect",
                          "run", str(program)],
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 1
    error = next(ln for ln in run.stdout.splitlines()
                 if ln.startswith("Error:"))
    assert "Line 2:" in error and len(error.split(". ")) > 1
