"""Kept wall-surface quantities reach the estimate whatever the condition's trade or flooring type (beta.2 2026-11-21:
FRP-1 showed 193 SF wall on the canvas from 9 kept surface_area runs, and its estimate line said "Needs quantity")."""
from modules.estimator_guide.engines import takeoff as T
from modules.estimator_guide.model import BuildupComponent, Measure, ScopeItem, WorksheetModel


def _lines(trade, basis="area_sf", unit=None, **measure):
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="FRP-1", trade=trade, measure=Measure(source="takeoff", **measure),
                               buildup=[BuildupComponent(key="b1", item="FRP panel", role="material", unit=unit or {"perimeter_lf": "lf", "count": "ea"}.get(basis, "sf"), basis=basis)])]
    T.run_takeoff(m)
    return [l for l in m.estimate_lines if l.item == "FRP panel"]


def test_a_wall_only_condition_prices_its_sf_row_on_the_wall_sf_in_any_trade():
    for trade in ("general", "", "flooring", "painting"):
        [ln] = _lines(trade, wall_sf=193.0)
        assert not ln.needs_qty and round(ln.base_qty, 2) == 193.0 and ln.unit.lower() == "sf", (trade, ln)


def test_each_measure_kind_reaches_its_line():
    cases = [("area_sf", {"area_sf": 120.0}, 120.0), ("perimeter_lf", {"perimeter_lf": 44.0}, 44.0),
             ("wall_sf", {"wall_sf": 80.0}, 80.0), ("count", {"count": 6.0}, 6.0)]
    for basis, measure, want in cases:
        [ln] = _lines("general", basis=basis, **measure)
        assert not ln.needs_qty and round(ln.base_qty, 2) == want, (basis, ln)


def test_an_area_row_with_neither_area_nor_wall_still_says_it_needs_a_quantity():
    [ln] = _lines("general", perimeter_lf=10.0)
    assert ln.needs_qty


def test_a_wall_surface_condition_with_no_build_up_is_priced_per_sf_not_needs_quantity():
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="FRP-1", trade="general",
                               measure=Measure(source="canvas", wall_sf=193.0, perimeter_lf=48.25))]
    T.run_takeoff(m)
    [ln] = [l for l in m.estimate_lines if l.scope_item_ref == "s1"]
    assert not ln.needs_qty and ln.unit == "sf" and ln.base_qty == 193.0
