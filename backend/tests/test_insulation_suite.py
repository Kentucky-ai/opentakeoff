"""The Insulation trade: batts, roof board and spray foam quantities, R-value and thickness on the line, nothing assumed."""
import math

import pytest

import suites
import trade_catalog
from suites import insulation
from suites import trade_math as tm


def test_wall_batts_are_lf_times_the_height_less_openings_with_waste():
    q = tm.insulation_quantities("wall_batt", lf=100.0, height_ft=9.0, openings_sf=21.0, r_value=13, thickness_in=3.5, waste_pct=5)
    assert q["gross_sf"] == 900.0 and q["net_sf"] == 879.0 and q["order_sf"] == 922.95 and q["needs"] == []


def test_a_wall_without_a_height_figures_nothing_and_says_what_it_needs():
    q = tm.insulation_quantities("wall_batt", lf=100.0)
    assert q["net_sf"] == 0 and q["order_sf"] == 0 and q["needs"] == ["wall height (typed, or the wall type's)"]
    assert insulation.rows(q) == []


def test_roof_board_takes_openings_off_the_plan_then_applies_the_slope():
    q = tm.insulation_quantities("roof_board", area_sf=9155.212593, openings_sf=23.60325, pitch=4, r_value=26, thickness_in=4)
    assert q["net_sf"] == round((9155.212593 - 23.60325) * math.sqrt(1 + (4 / 12) ** 2), 2) == 9625.56
    assert q["order_sf"] == round(q["net_sf"] * 1.10, 2)


def test_roof_board_without_a_pitch_is_not_guessed():
    q = tm.insulation_quantities("roof_board", area_sf=1000.0)
    assert q["net_sf"] == 0 and q["needs"] == ["pitch (rise per 12)"]


def test_spray_foam_is_area_and_board_feet_by_thickness():
    q = tm.insulation_quantities("spray_foam", area_sf=1995.86, thickness_in=3, r_value=19.8, waste_pct=12)
    assert q["net_sf"] == 1995.86 and q["board_feet"] == 5987.58 and q["order_board_feet"] == 6706.09
    assert tm.insulation_quantities("spray_foam", area_sf=10.0)["needs"] == ["thickness (in)"]


def test_the_rows_carry_r_value_and_thickness_in_the_item_text():
    q = tm.insulation_quantities("roof_board", area_sf=1000.0, pitch=4, r_value=26, thickness_in=4)
    by = {r["row"]: r for r in insulation.rows(q)}
    assert by["material"]["item"] == "Rigid roof insulation board (4 in, R-26)" and by["material"]["qty"] == q["order_sf"]
    assert by["install"]["role"] == "labor" and by["install"]["qty"] == q["net_sf"]


def test_unknown_kind_is_refused():
    with pytest.raises(ValueError):
        tm.insulation_quantities("fiberglass_blanket", area_sf=1.0)


def test_insulation_is_a_catalog_trade_with_its_own_suite():
    assert trade_catalog.find("insulation").id == "insulation" and trade_catalog.find("spray foam").id == "insulation"
    assert trade_catalog.find("dampproofing").id == "waterproofing"
    assert "insulation" in suites.KNOWN and "insulation" in trade_catalog.suites_for(["insulation"])


def test_spray_foam_makes_two_priced_rows_board_feet_are_not_a_row():
    # found in the browser bid: a third, unpriced "board feet" row left the estimate "Not priced"
    q = tm.insulation_quantities("spray_foam", area_sf=1995.86, thickness_in=3, r_value=19.8)
    assert [r["row"] for r in insulation.rows(q)] == ["material", "install"] and q["order_board_feet"] > 0


def test_a_condition_priced_by_lines_added_from_its_takeoff_has_no_empty_placeholder_line():
    # pass 2 insulation: DM-1 (area and perimeter both measured, no build-up) kept a "needs quantity" line beside the
    # removal and disposal lines the estimator added from its takeoff, so the bid read "Not priced"
    from modules.estimator_guide.engines import takeoff
    from modules.estimator_guide.model import EstimateAddon as Addon, Measure, ScopeItem, WorksheetModel

    def lines(addons):
        m = WorksheetModel(project_id="p", scope_items=[ScopeItem(id="s-DM-1", finish_tag="DM-1", trade="general",
                           measure=Measure(area_sf=6562.67, perimeter_lf=371.1, source="canvas"))], addons=addons)
        return [l.recipe for l in takeoff.run_takeoff(m).estimate_lines]
    assert lines([]) == ["_needs_takeoff"]
    own = Addon(id="a", name="Remove existing attic insulation", qty=6562.67, unit="sf", unit_cost=0.62, section="labor", qty_from="s-DM-1:area_sf")
    assert lines([own]) == []
    typed = Addon(id="b", name="Fasteners", qty=10, unit="sf", unit_cost=0.1, section="material")
    assert lines([typed]) == ["_needs_takeoff"]          # a typed number is not the condition's price


def test_readiness_warns_when_the_slope_would_count_twice():
    import readiness
    cond = {"finish_tag": "RI-1", "trade": "insulation", "multiplier": 1.0541, "trade_inputs": {"pitch": "4/12"}}
    assert readiness.slope_counts_twice(cond)
    assert not readiness.slope_counts_twice({**cond, "multiplier": 1})
    assert not readiness.slope_counts_twice({**cond, "trade_inputs": {}})                       # no pitch typed: no slope applied
    assert not readiness.slope_counts_twice({**cond, "trade_inputs": {"pitch": "4/12", "kind": "spray_foam"}})
    from types import SimpleNamespace
    r = readiness.compute(SimpleNamespace(estimate_lines=[], scope_items=[]), {}, {"slope_twice": ["RI-1"]})
    check = next(c for c in r["checks"] if c["key"] == "slope_twice")
    assert check["status"] == "warn" and "multiplier" in check["detail"]
