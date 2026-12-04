"""Fixes from the 0.5.1 knowledge-base report (0.5.2): ordering of
flows in different units, and a compartment named in full."""

from types import SimpleNamespace as NS

from olcabasic.interp_results import ResultsInterpMixin
from olcabasic.engine.results import ResultsMixin


def test_flows_in_different_units_put_masses_first_in_kg():
    rows = [
        {"flow": "Tritium", "amount": 4.969e14, "unit": "kBq"},
        {"flow": "Radium-226", "amount": 2.07e7, "unit": "kBq"},
        {"flow": "Methane", "amount": 9000.0, "unit": "g"},
        {"flow": "Carbon dioxide", "amount": 3.5, "unit": "kg"},
        {"flow": "Water", "amount": 40.0, "unit": "m3"},
    ]
    result = {"columns": ["flow", "amount", "unit"], "rows": rows}
    ResultsInterpMixin._cut(result, 4)
    assert [r["flow"] for r in result["rows"]] == [
        "Methane", "Carbon dioxide", "Tritium", "Radium-226"]
    assert result["row_count"] == 5


def test_flows_in_one_unit_are_ordered_by_size_as_before():
    rows = [{"flow": "a", "amount": 1.0, "unit": "kg"},
            {"flow": "b", "amount": -5.0, "unit": "kg"}]
    result = {"columns": ["flow", "amount", "unit"], "rows": rows}
    ResultsInterpMixin._cut(result, 0)
    assert [r["flow"] for r in result["rows"]] == ["b", "a"]


def _flows(*categories):
    return [NS(flow=NS(id=f"id{i}", name="Carbon dioxide", category=c))
            for i, c in enumerate(categories)]


class _R(ResultsMixin):
    def __init__(self, flows):
        self._f = flows

    def _envi_flows_of(self, r):
        return self._f


def test_a_compartment_named_in_full_wins_over_its_sub_folders():
    r = _R(_flows("Elementary flows/emission/air",
                  "Elementary flows/emission/air/troposphere/rural",
                  "Elementary flows/emission/air/urban"))
    ef, err = r._find_envi_flow(None, "Carbon dioxide", "emission/air")
    assert err is None and ef.flow.id == "id0"
    ef, err = r._find_envi_flow(None, "Carbon dioxide", "air/urban")
    assert err is None and ef.flow.id == "id2"
    # the last folder named is enough
    ef, err = r._find_envi_flow(None, "Carbon dioxide", "air")
    assert err is None and ef.flow.id == "id0"
    # a folder that is not the end of any path still has to pick one
    ef, err = r._find_envi_flow(None, "Carbon dioxide", "emission")
    assert ef is None and "matches 3" in err["error"]
