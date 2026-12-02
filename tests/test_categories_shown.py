"""
CATEGORY on CALCULATE, RUN SCENARIOS and SENSITIVITY, and readable
sensitivity tables (report of 30/11/2026, before the Day 4 course).

CATEGORY only limits what is printed: the result keeps every category,
so RESULT and SAVE work as before.
"""

import pytest

from olcabasic.formatting import format_sensitivity, plain_number
from olcabasic.parser import parse
from test_interpreter_lca import WIDGET

FOSSIL = "Climate change: fossil - Global warming potential (GWP100)"
TOTAL = "Climate change: total - Global warming potential (GWP100)"


def _rows(out, first):
    return [ln for ln in out.splitlines() if ln.strip().startswith(first)]


def test_calculate_prints_the_category_asked_for(run, interp):
    out = run(WIDGET + f'\nCALCULATE "Widget" USING "IPCC 2021" '
                       f'CATEGORY "{FOSSIL.lower()}"')
    table = out.split("Method: IPCC 2021")[-1]
    assert "Climate change: fossil" in table
    assert "Climate change: total" not in table
    # the result keeps every category
    cats = {i["category"] for i in interp.runtime.last_results["impacts"]}
    assert TOTAL in cats


def test_categories_takes_several_in_their_order(run):
    out = run(WIDGET + f'\nCALCULATE "Widget" USING "IPCC 2021" '
                       f'CATEGORIES "{TOTAL}", "{FOSSIL}"')
    table = out.split("Method: IPCC 2021")[-1]
    assert table.index("Climate change: total") < \
        table.index("Climate change: fossil")
    assert "biogenic" not in table


def test_a_misspelt_category_says_did_you_mean(run, interp):
    from olcabasic.errors import BasicError
    run(WIDGET)
    with pytest.raises(BasicError) as e:
        interp.run_program('CALCULATE "Widget" USING "IPCC 2021" CATEGORY '
                           '"Climate change: fosil - Global warming potential '
                           '(GWP100)"')
    assert f"Did you mean '{FOSSIL}'" in str(e.value)
    assert "Its categories:" in (e.value.hint or "")


def test_run_scenarios_with_category(run, interp):
    out = run(WIDGET + f'''
SCENARIO "Low"
  PARAMETER elec = 1
END SCENARIO
SCENARIO "High"
  PARAMETER elec = 5
END SCENARIO
RUN SCENARIOS ON "Widget" USING "IPCC 2021" CATEGORY "{FOSSIL}"''')
    table = out.split("Scenarios: 2")[-1]
    assert _rows(table, "Climate change: fossil") and TOTAL not in table
    assert len(interp.runtime.last_results["results"]["Low"]) > 1


def test_sensitivity_with_a_category_is_one_row_per_parameter(run, interp):
    out = run(WIDGET + f'''
SENSITIVITY ON "Widget" USING "IPCC 2021" BY 10% CATEGORY "{FOSSIL}"
  VARY elec
  VARY p02_Widget__BRIDGE_steel_kg_kg
END SENSITIVITY''')
    assert f"Sensitivity +/-10% of {FOSSIL}" in out
    table = out.split("Baseline")[-1]
    rows = [ln.split()[0] for ln in table.splitlines()
            if ln.strip().startswith(("elec", "p02_"))]
    # steel (0.08 x 2.0 = 0.16) moves it more than electricity (0.0625)
    assert rows == ["p02_Widget__BRIDGE_steel_kg_kg", "elec"]
    assert "e+0" not in out and "e-0" not in out
    assert len(interp.runtime.last_results["baseline"]) > 1


def test_category_can_also_go_inside_the_sensitivity_block(run):
    out = run(WIDGET + f'''
SENSITIVITY ON "Widget" USING "IPCC 2021" BY 10%
  VARY elec
  CATEGORY "{FOSSIL}"
END SENSITIVITY''')
    assert f"Sensitivity +/-10% of {FOSSIL}" in out


def test_sensitivity_without_a_category_has_plain_decimals():
    result = {"system": "S", "method": "M", "variation_pct": 20,
              "tested": ["a"],
              "baseline": {"AR6-100": {"amount": 159.0234, "unit": "kg"}},
              "sensitivity": {"a": {"minus": {"AR6-100": 154.89},
                                    "plus": {"AR6-100": 163.14}}}}
    out = format_sensitivity(result)
    assert "159.02" in out and "154.89 (-2.6%)" in out
    assert "e+02" not in out


def test_the_course_example_reads_as_the_slide():
    result = {"system": "S", "method": "IPCC", "variation_pct": 20.0,
              "tested": ["composite_part_electricity",
                         "composite_part_carbon_fibre"],
              "baseline": {"AR6-100": {"amount": 159.02,
                                       "unit": "kg CO2 eq"}},
              "sensitivity": {
                  "composite_part_electricity": {
                      "minus": {"AR6-100": 154.89},
                      "plus": {"AR6-100": 163.14}},
                  "composite_part_carbon_fibre": {
                      "minus": {"AR6-100": 148.40},
                      "plus": {"AR6-100": 169.64}}}}
    out = format_sensitivity(result, ["AR6-100"])
    assert ("Sensitivity +/-20% of AR6-100 (kg CO2 eq). Baseline 159.02"
            in out)
    rows = [ln.split() for ln in out.splitlines()
            if ln.strip().startswith("composite_part")]
    assert rows == [
        ["composite_part_carbon_fibre", "148.40", "-6.7%", "169.64", "+6.7%"],
        ["composite_part_electricity", "154.89", "-2.6%", "163.14", "+2.6%"]]


@pytest.mark.parametrize("value, text", [
    (159.0234, "159.02"), (4.966515, "4.9665"), (0.069876, "0.069876"),
    (12.44, "12.440"), (0.0005, "5.0000e-04"), (6300000.0, "6.3000e+06"),
    (0, "0"), (-2.5, "-2.5000"),
])
def test_plain_numbers(value, text):
    assert plain_number(value) == text


def test_parse_category_on_each_command():
    calc = parse('CALCULATE "s" USING "m" CATEGORY "AR6-100"')[0]
    assert [c.value for c in calc.categories] == ["AR6-100"]
    run = parse('RUN SCENARIOS ON "s" USING "m" CATEGORIES "a", "b"\n'
                '  FROM CSV "x.csv"\nEND RUN')[0]
    assert [c.value for c in run.categories] == ["a", "b"]
    sens = parse('SENSITIVITY ON "s" USING "m" BY 20% CATEGORY "a"\n'
                 '  VARY x\nEND SENSITIVITY')[0]
    assert [c.value for c in sens.categories] == ["a"]


def test_a_heading_is_never_cut_so_its_underline_matches():
    from olcabasic.formatting import format_table
    out = format_table(["Impact Category", "End of life included"],
                       [["AR6-100", "163.27"]], max_widths=[40, 18])
    heading, rule = out.splitlines()[:2]
    assert rule.split("  ")[-1] == "-" * len("End of life included")


def test_stored_parameter_sets_run_baseline_first(run, interp, client):
    import olca_schema as o
    run(WIDGET + '\nMAKE SYSTEM "Widget"')
    system = next(iter(client.store["ProductSystem"].values()))
    system.parameter_sets = [
        o.ParameterRedefSet(name="Solar", is_baseline=False,
                            parameters=[]),
        o.ParameterRedefSet(name="Baseline", is_baseline=True,
                            parameters=[])]
    client.put(system)
    out = run('RUN SCENARIOS ON "Widget" USING "IPCC 2021" FROM SYSTEM')
    heading = next(ln for ln in out.splitlines()
                   if ln.strip().startswith("Impact Category"))
    assert heading.index("Baseline") < heading.index("Solar")


def test_from_system_inside_the_block(run, interp, client):
    """Day 4 slide 77 writes FROM SYSTEM inside the block; it was read as
    a variable called SYSTEM (found 30/11/2026)."""
    import olca_schema as o
    run(WIDGET + '\nMAKE SYSTEM "Widget"')
    system = next(iter(client.store["ProductSystem"].values()))
    system.parameter_sets = [o.ParameterRedefSet(
        name="Baseline", is_baseline=True, parameters=[])]
    client.put(system)
    out = run('RUN SCENARIOS ON "Widget" USING "IPCC 2021"\n'
              '  FROM SYSTEM\nEND RUN')
    assert "Running the parameter sets stored on the system" in out
