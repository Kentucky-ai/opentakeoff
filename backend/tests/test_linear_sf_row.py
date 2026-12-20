"""A linear condition priced by an item or assembly part sold per SF (tester, schedules-to-conditions 3b).

The canvas measured a run in LF; its build-up row is per SF on the area. The Estimate left the line without a quantity,
saying it "needs a floor area measure" of a condition that is a run and has none. A run with a stated height is a wall:
its SF row takes run x height. With no height the SF cannot come from the LF, and the line says so with the unit
mismatch the Estimate already shows for a row sold in another unit ("sold per SF, measured in LF", Needs coverage).
Fictional data only."""
import pytest

import costbook
from test_generic_canvas import client, commit  # noqa: F401  (the canvas-commit fixture)

ROW = {"item": "Fictional trim board", "role": "finish", "unit": "sf", "basis": "area_sf", "cost_item_ref": "tr"}


def _price(client, params, kind="linear"):
    costbook.put("items", "tr", {"name": "Fictional trim board", "unit": "sf", "unit_cost": 2, "category": "material"})
    ann = {"conditions": [{"id": "c", "finish_tag": "TR-1", "trade": "trim", "measure_kind": kind, "params": params,
                           "buildup": [dict(ROW)]}],
           "shapes": [{"id": "s", "condition_id": "c", "measure_role": "linear", "computed": {"perimeter_lf": 50}}]}
    commit(client, ann)
    [line] = client.post("/api/projects/p1/priced-estimate").json()["lines"]
    return line


def test_an_sf_row_on_a_run_with_a_height_takes_the_runs_wall_area(client):
    line = _price(client, {"height_ft": 4})
    assert (line["qty"], line["unit"], line.get("needs_qty")) == (200.0, "sf", False)
    assert line["extended"] == 400.0


def test_an_sf_row_on_a_run_with_no_height_says_the_units_do_not_convert(client):
    line = _price(client, {})
    assert line["qty"] is None and line["needs_qty"]
    assert line.get("coverage_needed"), "the Estimate's unit-mismatch message (Needs coverage), not a silent blank"
    path = line["quantity_path"]["rationale"]
    assert "floor area" not in path and "measured in LF" in path, path
    assert "order 50 sf" not in path


def test_an_sf_list_item_on_a_run_no_longer_claims_an_order(client):
    """The list-item path (basis perimeter_lf, unit sf) already waited on coverage, but its rationale read
    "Qty from perimeter → order 50 sf" beside no quantity."""
    costbook.put("items", "tr", {"name": "Fictional trim board", "unit": "sf", "unit_cost": 2, "category": "material"})
    ann = {"conditions": [{"id": "c", "finish_tag": "TR-1", "trade": "trim", "measure_kind": "linear", "params": {},
                           "buildup": [{**ROW, "basis": "perimeter_lf"}]}],
           "shapes": [{"id": "s", "condition_id": "c", "measure_role": "linear", "computed": {"perimeter_lf": 50}}]}
    commit(client, ann)
    [line] = client.post("/api/projects/p1/priced-estimate").json()["lines"]
    assert line["qty"] is None and line.get("coverage_needed")
    assert "order 50 sf" not in line["quantity_path"]["rationale"]


def test_an_sf_row_on_a_run_with_its_coverage_stated_is_ordered_off_the_run(client):
    """What the message asks for: how many LF one SF covers. Stated, the row is ordered from the run."""
    costbook.put("items", "tr", {"name": "Fictional trim board", "unit": "sf", "unit_cost": 2, "category": "material"})
    ann = {"conditions": [{"id": "c", "finish_tag": "TR-1", "trade": "trim", "measure_kind": "linear", "params": {},
                           "buildup": [{**ROW, "coverage": 2}]}],
           "shapes": [{"id": "s", "condition_id": "c", "measure_role": "linear", "computed": {"perimeter_lf": 50}}]}
    commit(client, ann)
    [line] = client.post("/api/projects/p1/priced-estimate").json()["lines"]
    assert (line["qty"], line["unit"], line.get("needs_qty")) == (25.0, "sf", False)
