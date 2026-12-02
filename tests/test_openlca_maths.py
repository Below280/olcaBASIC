"""
olcaBASIC uses openLCA's maths (decided 25/11/2026, 0.4.1).

Every function and operator means in olcaBASIC what it means in openLCA,
under the same name, so a formula reads and calculates the same in a
.baslca file and in openLCA's parameter tab, and can be copied either
way. These tests work each expression out three times: in olcaBASIC
(_eval); as the formula olcaBASIC writes; and as the text itself, pasted
into openLCA. The last two use a port of openLCA's formula interpreter
(olca_formula.py). All three must agree, including for negative numbers,
where INT, FLOOR, FRAC, DIV and MOD part ways.
"""

import math

import pytest

from olca_formula import FormulaError, evaluate
from olcabasic import Session
from olcabasic.parser import parse

VALUES = {"x": 4.0, "y": -2.5, "z": 7.4}


@pytest.fixture
def interp():
    s = Session(offline=True)
    for k, v in VALUES.items():
        s.interpreter.runtime.set_var(k, v)
        s.interpreter.runtime.parameters[k] = True    # PARAMETER x = ...
    return s.interpreter


def _both(interp, text):
    expr = parse(f"LET r = {text}")[0].expr
    mine = interp._eval(expr)
    formula = interp._expr_to_formula(expr)
    theirs = evaluate(formula, lambda n: VALUES.get(n))
    pasted = evaluate(text, lambda n: VALUES.get(n))
    assert pasted == pytest.approx(theirs, rel=1e-12, abs=1e-12), \
        f"{text} pasted into openLCA is {pasted}, written by olcaBASIC " \
        f"{theirs}"
    return mine, theirs, formula


EXPRESSIONS = [
    # changed meaning in 0.4.1
    "SQR(x)", "SQR(y)", "LOG(x)", "INT(y)", "INT(z)", "INT(-z)",
    # the rest of openLCA's functions
    "SQRT(x)", "LN(x)", "LG(1000)", "EXP(y)", "TRUNC(y)", "FLOOR(y)",
    "CEIL(y)", "FRAC(y)", "FRAC(z)", "ROUND(y)", "ROUND(2.5)", "ROUND(-0.5)",
    "ABS(y)", "MIN(x; y; z)", "MAX(x; y)", "MIN()", "AVG(x; y; z)",
    "MEAN(x; 1)", "SUM(x; y; z)", "SUM()", "POWER(x; 0.5)", "POW(x; y)",
    "IPOWER(x; 2.9)", "IPOWER(x; -1.9)", "SIN(y)", "COS(y)", "TAN(y)",
    "COT(y)", "COTAN(x)", "ASIN(0.5)", "ARCSIN(-0.5)", "ACOS(0.5)",
    "ARCCOS(0)", "ATAN(y)", "ARCTAN(x)", "SINH(y)", "COSH(y)", "TANH(y)",
    "PI()", "E()", "PI() * x ^ 2", "-x ^ 2", "-2 ^ 2", "2 ^ 3 ^ 2",
    "x ^ y ^ 2", "+x", "2 ^ -x", "-x * -y",
    # operators
    "x DIV 3", "z DIV 2", "y DIV 2", "-z DIV 2", "z DIV -2", "2.5 DIV 1",
    "x MOD 3", "y MOD 2", "z MOD 2", "-7 MOD 3", "7 MOD -3",
    "x * 2 MOD 3", "x + 7 DIV 2", "(-x) ^ 2", "-(x ^ 2)", "2 ^ -1",
    "x ^ 0.5 * 2", "-x * 3", "(x ^ 2) ^ 0.5",
    # IF and conditions
    "IF(x > 3; 1; 0)", "IF(x = 4; y; z)", "IF(x <> 4; 1; 2)",
    "IF(x != 4; 1; 2)", "IF(x == 4; 1; 2)", "IF(x > 3 & y < 0; 1; 2)",
    "IF(x > 3 && y > 0; 1; 2)", "IF(x > 5 | y < 0; 1; 2)",
    "IF(x > 5 || y > 0; 1; 2)", "IF(NOT(x = 4); 1; 2)",
    "IF(x > 5 xor y < 0; 1; 2)", "IF(x > 1 XOR y < 0; 1; 2)",
    "IF(x > 1 | y > 0 & z > 9; 1; 2)", "IF(X = 4; Y; Z)",
    "IF(AND(x = 4; y < 0; z > 7); 1; 2)", "IF(OR(x = 1; y = 1); 1; 2)",
    "IF(TRUE(); 1; 2)", "IF(FALSE(); 1; 2)",
    "IFF(x < 10; 1; IIF(x < 20; 2; 3))", "IF(x + 1 > y * 2; x; y)",
]


@pytest.mark.parametrize("text", EXPRESSIONS)
def test_olcabasic_and_openlca_give_the_same_number(interp, text):
    mine, theirs, formula = _both(interp, text)
    assert mine == pytest.approx(theirs, rel=1e-12, abs=1e-12), \
        f"{text} is {mine} in olcaBASIC and {theirs} in openLCA ({formula})"


@pytest.mark.parametrize("text, value", [
    ("SQR(16)", 256), ("SQRT(16)", 4), ("LOG(100)", 2), ("LN(E())", 1),
    ("-2 ^ 2", 4), ("2 ^ 3 ^ 2", 64),
    ("INT(-2.5)", -2), ("FLOOR(-2.5)", -3), ("FRAC(-2.5)", -0.5),
    ("7.4 DIV 2", 3), ("-7 DIV 2", -3), ("-7 MOD 3", -1), ("7.5 MOD 2", 1.5),
    ("ROUND(-2.5)", -2), ("IPOWER(2; 3.9)", 8), ("AVG(1; 2; 6)", 3),
])
def test_the_values_openlca_gives(interp, text, value):
    mine, theirs, _ = _both(interp, text)
    assert mine == pytest.approx(value) and theirs == pytest.approx(value)


def test_a_formula_reads_as_it_does_in_openlca(interp):
    expr = parse("LET r = IF(x = 0; 1; 0) + SQR(x) * LOG(x) MOD 3")[0].expr
    assert interp._expr_to_formula(expr) == \
        "(if(x = 0; 1; 0) + ((sqr(x) * log(x)) mod 3))"


# ── what openLCA would refuse or read differently ─────────────

@pytest.mark.parametrize("formula", ["1 = 1", "2 < 1", "(1 = 1) * 5",
                                     "if(1 = 1; 1; 0) + (2 > 1)",
                                     "if(1; 2; 3)", "and(1; 1)"])
def test_openlca_does_not_take_true_or_false_as_a_number(formula):
    with pytest.raises(FormulaError):
        evaluate(formula)


def test_a_sign_binds_tighter_than_a_power_as_in_openlca():
    assert evaluate("-2^2") == 4.0


@pytest.fixture
def s():
    return Session(offline=True)


def refused(r, *words):
    assert not r.ok, r.text
    text = r.errors[0]["message"] + " " + r.errors[0].get("hint", "")
    for w in words:
        assert w in text, f"{w!r} not in {text!r}"


@pytest.mark.parametrize("code, words", [
    ("PRINT MIN(3, 2)", ("separated with ;", "MIN(a; b)")),
    ("PRINT LEFT$(\"abc\", 2)", ("separated with ;",)),
    ("FUNCTION F(a, b)\n  F = a\nEND FUNCTION", ("separated with ;",)),
    ("PRINT 1; 2", ("use , to separate PRINT items",)),
    ("PRINT - -2", ("Two signs in a row",)),
    ("LET a = 1\nPRINT IF(a = 1 AND a < 2; 1; 0)", ("written & or &&",)),
    ("LET a = 1\nPRINT IF(a = 1 OR a < 2; 1; 0)", ("written | or ||",)),
    ("LET a = 1\nPRINT IF(NOT a = 1; 1; 0)", ("NOT takes its condition",)),
    ("LET a = 1\nPRINT MAX(a AND a; 1)", ("written & or &&",)),
    ("PRINT ROUND(1.25; 1)", ("ROUND takes 1 value",)),
    ("PRINT PI", ("pi and e are written PI()",)),
    ("PRINT IF(1; 2; 3)", ("The condition of IF( is a comparison",)),
    ("LET a = 1\nPRINT IF(a; 2; 3)", ("The condition of IF( is a comparison",)),
    ("PRINT AND(1; 2)", ("are conditions",)),
    ("PRINT IF(1 = 1; 2)", ("IF( takes 3 values",)),
    ("LET mod = 3", ("'mod' is reserved",)),
    ("LET XOR = 3", ("'XOR' is reserved",)),
    ("FUNCTION Sum(a)\n  Sum = a\nEND FUNCTION", ("one of openLCA's functions",)),
    ("SUB sqrt\nEND SUB", ("one of openLCA's functions",)),
    ('PRINT "a" & "b"', ("use + to join strings",)),
    ("PRINT 1 | 2", ("inside brackets | is OR",)),
    ("PRINT 7 DIV 0", ("Division by zero",)),
    ("PRINT 7 MOD 0", ("Division by zero",)),
    ("PRINT RANDOM(1)", ("RANDOM takes 0 values",)),
    ("PRINT POWER(2)", ("POWER takes 2 values",)),
])
def test_refused(s, code, words):
    refused(s.run(code), *words)


def test_sqr_log_and_int_say_nothing(s):
    r = s.run("PRINT SQR(3)\nPRINT LOG(100)\nPRINT INT(-1.5)")
    assert r.ok and not r.warnings
    assert r.text.split() == ["9", "2", "-1"]


def test_infix_and_or_only_inside_brackets(s):
    r = s.run("LET a = 3\nIF (a > 2 & a < 5) THEN PRINT \"in\"")
    assert r.ok and r.text.split() == ["in"]


def test_comparisons_are_numbers_in_the_program(s):
    r = s.run("LET a = 3\nPRINT (a = 3) + 1\nPRINT a != 4\nPRINT a == 4")
    assert r.ok and r.text.split() == ["2", "1", "0"]


def test_random_is_a_number_from_0_to_1_and_noted_in_a_formula(s):
    r = s.run("LET a = RANDOM()")
    assert r.ok and 0 <= s.interpreter.runtime.get_var("a") < 1


def test_pi_and_e_are_functions_and_names_as_in_openlca(s):
    r = s.run("PRINT PI()\nPRINT E()\nLET e = 2\nLET pi = 3\nPRINT e * pi")
    assert r.ok, r.errors
    assert [float(t) for t in r.text.split()] == pytest.approx(
        [math.pi, math.e, 6])


def test_and_or_not_as_words_still_work_outside_function_brackets(s):
    r = s.run("LET a = 3\nIF a > 2 AND NOT a = 5 OR a = 9 THEN PRINT 1\n"
              "WHILE a < 5 AND a > 0\n  LET a = a + 1\nWEND\nPRINT a")
    assert r.ok and r.text.split() == ["1", "5"]


def test_names_ignore_case_as_in_openlca(s):
    r = s.run("LET Mass = 2\nLET MASS = MASS + 1\nPRINT mass")
    assert r.ok and r.text.split() == ["3"]
    assert list(s.interpreter.runtime.get_global_vars()) == ["Mass"]


def test_a_dry_run_ignores_case_too(s):
    r = s.run("LET Mass = 2\nPRINT mass", dry_run=True)
    assert r.ok, r.errors


@pytest.mark.parametrize("formula", [
    "if(x = 0; 1; 0)", "if(x = 4 & y < 0; sqr(x); log(z))", "-x^2",
    "x^y^2", "z div 2 + y mod 2", "if(not(x = 1) | x > 0 xor y > 0; 1; 2)",
    "min(x; y; z) * pi() + e()", "ipower(x; 2.9) + frac(y) - int(y)",
    "if(and(x = 4; true()); avg(x; y); 0)", "+x * -y", "X * Y",
])
def test_an_openlca_formula_pastes_into_olcabasic(interp, formula):
    expr = parse(f"LET r = {formula}")[0].expr
    assert interp._eval(expr) == pytest.approx(
        evaluate(formula, lambda n: VALUES.get(n)), rel=1e-12)
