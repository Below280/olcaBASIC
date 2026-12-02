"""
Live test: a formula olcaBASIC writes comes out in openLCA as olcaBASIC
works it out itself.

From 0.4.1 every function and operator means in olcaBASIC what it means
in openLCA (olca-formula 2.0.1): SQR squares, LOG is base 10, INT cuts
towards zero, round takes halves up, div and mod follow Java, and the
values of a function are separated with ;. This test calculates each
case in openLCA and compares, including negative numbers, where INT,
FLOOR, FRAC, DIV and MOD part ways.

The system and the process are deleted at the end; the flows and the
global parameter stay and are reused by the next run.
"""

import olca_schema as o
import pytest

pytestmark = pytest.mark.live

FOLDER = "00: olcaBASIC live formulas"
NAME = "olcaBASIC live formulas product"
X = "olcabasic_live_formula_x"
Y = "olcabasic_live_formula_y"
CASES = {
    "sqr": f"SQR({X})", "sqrt": f"SQRT({X})", "log": f"LOG({X})",
    "lg": f"LG({X})", "ln": f"LN({X})", "exp": f"EXP({X} / 4)",
    "int": f"INT({Y})", "trunc": f"TRUNC({Y})", "floor": f"FLOOR({Y})",
    "ceil": f"CEIL({Y})", "frac": f"FRAC({Y})", "round": f"ROUND({Y})",
    "round2": f"ROUND({X} / 8)", "abs": f"ABS({Y})",
    "min": f"MIN({X}; 2; {Y})", "max": f"MAX({X}; 9)",
    "avg": f"AVG({X}; {Y}; 1)", "mean": f"MEAN({X}; 2)",
    "sum": f"SUM({X}; {Y})", "power": f"POWER({X}; 0.5)",
    "pow": f"POW({X}; 3)", "ipower": f"IPOWER({X}; 2.7)",
    "caret": f"(-{X}) ^ 2", "caret2": f"-({X} ^ 2)",
    "div": f"{Y} DIV 2", "div2": f"7.4 DIV {X}", "mod": f"{Y} MOD 2",
    "mod2": f"7.5 MOD {X}", "pi": f"PI() * {X}", "e": f"E() ^ 2",
    "sin": f"SIN({X})", "cos": f"COS({X})", "tan": f"TAN({X})",
    "cot": f"COT({X})", "asin": f"ASIN(0.5)", "acos": f"ACOS(0.5)",
    "atan": f"ATAN({X})", "sinh": f"SINH(1)", "cosh": f"COSH(1)",
    "tanh": f"TANH(1)",
    "if": f"IF({X} > 3 && {Y} < 0; 10; 20)",
    "if2": f"IIF({X} = 4 || NOT({Y} <> -2.5); IF({Y} >= 0; 1; 2); 3)",
    "and": f"IF(AND({X} = 4; {Y} = -2.5; TRUE()); 5; 6)",
    "nested": f"ABS(SQRT({X}) - EXP(1)) * {X}",
}


def flow(key):
    return f"olcaBASIC live formula {key}"


def test_formulas_come_out_in_openlca_as_in_olcabasic(runner):
    lines = "\n".join(f'  OUTPUT MAKE FLOW "{flow(k)}", {v}, kg TO AIR'
                      for k, v in CASES.items())
    expected = {}
    s = runner.session
    try:
        r = s.run(f'SET PROCESS FOLDER "{FOLDER}"\nSET FLOW FOLDER '
                  f'"{FOLDER}"\nLET {X} = 4\nLET {Y} = -2.5\n'
                  f'MAKE PROCESS "{NAME}"\n  OUTPUT MAKE FLOW "{NAME}", 1, '
                  f'kg, PRODUCT\n{lines}\nEND PROCESS\nMAKE SYSTEM "{NAME}"\n'
                  + "\n".join(f"PRINT {v}" for v in CASES.values()))
        assert r.ok, r.errors
        printed = [float(t) for t in r.text.splitlines()[-len(CASES):]]
        expected = dict(zip(CASES, printed))
        client = s.client
        system = next(d for d in client.get_descriptors(o.ProductSystem)
                      if d.name == NAME)
        result = client.calculate(o.CalculationSetup(
            target=o.Ref(id=system.id, ref_type=o.RefType.ProductSystem)))
        result.wait_until_ready()
        got = {}
        for v in result.get_total_flows():
            name = v.envi_flow.flow.name
            for k in CASES:
                if name == flow(k):
                    got[k] = v.amount
        result.dispose()
        for k in CASES:
            assert got.get(k) == pytest.approx(expected[k], rel=1e-9), \
                f"{k}: {CASES[k]} is {expected[k]} in olcaBASIC, " \
                f"{got.get(k)} in openLCA"
    finally:
        s.run(f'CONFIRM DELETE ON\nDELETE SYSTEM "{NAME}"\n'
              f'DELETE PROCESS "{NAME}"\n'
              + "\n".join(f'DELETE FLOW "{flow(k)}"' for k in CASES))


SWITCH = "olcaBASIC live switch product"


def test_an_if_switch_is_decided_by_openlca(runner):
    """IF(...) in a PROCESS block becomes openLCA's if(...; ...; ...):
    calculated with the switch at 0 and then redefined to 1, the two
    outputs swap. Checks that openLCA reads the formulas olcaBASIC
    writes (=, and(), the ; between values)."""
    s = runner.session
    names = {"grid": "olcaBASIC live switch grid",
             "solar": "olcaBASIC live switch solar"}
    try:
        r = s.run(
            f'SET PROCESS FOLDER "{FOLDER}"\nSET FLOW FOLDER "{FOLDER}"\n'
            f'MAKE PROCESS "{SWITCH}"\n'
            f'  LET live_switch = 0\n'
            f'  LET grid = IF(live_switch = 0; 1; 0)\n'
            f'  LET solar = IF(live_switch = 1 && NOT(live_switch = 5); 2; 0)\n'
            f'  OUTPUT MAKE FLOW "{SWITCH}", 1, kg, PRODUCT\n'
            f'  OUTPUT MAKE FLOW "{names["grid"]}", grid, kg TO AIR\n'
            f'  OUTPUT MAKE FLOW "{names["solar"]}", solar, kg TO AIR\n'
            f'END PROCESS\nMAKE SYSTEM "{SWITCH}"')
        assert r.ok, r.errors
        client = s.client
        system = next(d for d in client.get_descriptors(o.ProductSystem)
                      if d.name == SWITCH)
        process = next(d for d in client.get_descriptors(o.Process)
                       if d.name == SWITCH)

        def totals(value):
            setup = o.CalculationSetup(
                target=o.Ref(id=system.id, ref_type=o.RefType.ProductSystem),
                parameters=[o.ParameterRedef(
                    name="live_switch", value=value,
                    context=o.Ref(id=process.id,
                                  ref_type=o.RefType.Process))])
            result = client.calculate(setup)
            result.wait_until_ready()
            got = {k: 0.0 for k in names}
            for v in result.get_total_flows():
                for k, n in names.items():
                    if v.envi_flow.flow.name == n:
                        got[k] = v.amount
            result.dispose()
            return got

        assert totals(0) == pytest.approx({"grid": 1.0, "solar": 0.0})
        assert totals(1) == pytest.approx({"grid": 0.0, "solar": 2.0})
    finally:
        s.run(f'CONFIRM DELETE ON\nDELETE SYSTEM "{SWITCH}"\n'
              f'DELETE PROCESS "{SWITCH}"\n'
              + "\n".join(f'DELETE FLOW "{n}"' for n in names.values()))


BARE = "olcaBASIC live bare comparisons"


def test_openlca_does_not_take_a_comparison_as_a_number(runner):
    """olcaBASIC refuses a comparison used as a number. This records what
    openLCA itself does with one, written through FORMULA "..." with a
    stored amount of 7: if openLCA took true as 1, the totals would be
    1, 0, 5 and 2. olca-formula's own source says it refuses them ('does
    not evaluate to a number', 'Non-decimal argument for numeric
    operator'), and on 2.7.0 such an amount kept its stored value."""
    s = runner.session
    formulas = {"eq": "1 = 1", "lt": "2 < 1", "times": "(1 = 1) * 5",
                "plus": "if(1 = 1; 1; 0) + (2 > 1)"}
    as_number = {"eq": 1.0, "lt": 0.0, "times": 5.0, "plus": 2.0}
    names = {k: f"olcaBASIC live bare {k}" for k in formulas}
    try:
        lines = "\n".join(
            f'  OUTPUT MAKE FLOW "{names[k]}", 7, kg TO AIR FORMULA "{f}"'
            for k, f in formulas.items())
        r = s.run(f'SET PROCESS FOLDER "{FOLDER}"\nSET FLOW FOLDER '
                  f'"{FOLDER}"\nMAKE PROCESS "{BARE}"\n  OUTPUT MAKE FLOW '
                  f'"{BARE}", 1, kg, PRODUCT\n{lines}\nEND PROCESS\n'
                  f'MAKE SYSTEM "{BARE}"')
        assert r.ok, r.errors
        client = s.client
        system = next(d for d in client.get_descriptors(o.ProductSystem)
                      if d.name == BARE)
        result = client.calculate(o.CalculationSetup(
            target=o.Ref(id=system.id, ref_type=o.RefType.ProductSystem)))
        result.wait_until_ready()
        got = {k: None for k in formulas}
        for v in result.get_total_flows():
            for k, n in names.items():
                if v.envi_flow.flow.name == n:
                    got[k] = v.amount
        result.dispose()
        print("openLCA gave:", {formulas[k]: got[k] for k in formulas})
        for k in formulas:
            assert got[k] is None or got[k] != pytest.approx(as_number[k]), \
                f"openLCA took {formulas[k]} as the number {got[k]}"
    finally:
        s.run(f'CONFIRM DELETE ON\nDELETE SYSTEM "{BARE}"\n'
              f'DELETE PROCESS "{BARE}"\n'
              + "\n".join(f'DELETE FLOW "{n}"' for n in names.values()))
