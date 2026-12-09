"""Estimate quantities that blocked addendum deltas (revisions plan 0.15; audit B14, B38, B35). Fictional clinic data.

- a VOLUME condition with no build-up (FTG-F2, depth 1 ft, 15 footings of 16 SF) is one 8.89 CY line waiting for a price,
  not "Needs quantity" (its area and outline are only how the CY was measured);
- Wall-area runs on an Area condition (TILE-1, 208 SF of wall) are one 208 SF line;
- a Linear condition with a height and params.sides = 2 (GWB-1, 392 LF × 9 ft) is 7,056 SF, both faces; an assembly
  that reads `sides` in its own formula is not doubled;
- the proposal's plan date, architect and owner are read from the bid set, never from an addendum file that sorts
  ahead of it by name.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    path = tmp_path / "projects/p1"
    path.mkdir(parents=True)
    (path / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Street Clinic", "status": "in_review"}))
    pipeline.save_model("p1", WorksheetModel(project_id="p1", labor_margin_pct=0, material_margin_pct=0,
                                            freight_rate_pct=0, tax_rate_pct=0))
    return TestClient(main.app)


def commit(client, ann):
    assert put_ann(client, ann).status_code == 200
    r = client.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200, r.text
    return pipeline.load_model("p1")


def _line(model):
    (line,) = model.estimate_lines
    return line


def test_a_footing_volume_condition_is_one_cy_line_that_takes_a_price(client):
    cond = {"id": "c", "finish_tag": "FTG-F2", "trade": "concrete", "measure_kind": "volume", "params": {"depth_ft": 1}, "buildup": []}
    shapes = [{"id": f"f{i}", "condition_id": "c", "measure_role": "floor_area", "computed": {"area_sf": 16, "perimeter_lf": 16}}
              for i in range(15)]
    line = _line(commit(client, {"conditions": [cond], "shapes": shapes}))
    assert (line.unit, round(line.qty, 2), line.needs_qty, line.basis) == ("cy", 8.89, False, "volume_cy")
    assert "CY measured on the canvas, priced per CY" in line.rationale


@pytest.mark.parametrize("trade", ["flooring", "tile"])
def test_wall_area_runs_on_an_area_condition_are_one_wall_sf_line(client, trade):
    cond = {"id": "c", "finish_tag": "TILE-1", "trade": trade, "measure_kind": "area", "height_ft": 8, "buildup": []}
    shapes = [{"id": "w", "condition_id": "c", "measure_role": "surface_area", "computed": {"area_sf": 208, "perimeter_lf": 26}}]
    line = _line(commit(client, {"conditions": [cond], "shapes": shapes}))
    assert (line.unit, line.qty, line.needs_qty, line.basis) == ("sf", 208, False, "wall_sf")


def test_a_floor_and_a_wall_on_one_condition_still_wait_for_the_choice(client):
    cond = {"id": "c", "finish_tag": "TILE-1", "trade": "tile", "measure_kind": "area", "height_ft": 8, "buildup": []}
    shapes = [{"id": "w", "condition_id": "c", "measure_role": "surface_area", "computed": {"area_sf": 208}},
              {"id": "f", "condition_id": "c", "measure_role": "floor_area", "computed": {"area_sf": 160, "perimeter_lf": 52}}]
    line = _line(commit(client, {"conditions": [cond], "shapes": shapes}))
    assert line.needs_qty                       # 368 SF of tile is two measures (floor + wall): the documents decide


def test_drywall_sides_two_doubles_the_wall_sf_of_a_line_with_no_build_up(client):
    cond = {"id": "c", "finish_tag": "GWB-1", "trade": "drywall", "measure_kind": "linear", "height_ft": 9,
            "params": {"sides": 2, "height_ft": 9}, "buildup": []}
    shapes = [{"id": "w", "condition_id": "c", "measure_role": "linear", "computed": {"perimeter_lf": 392}}]
    model = commit(client, {"conditions": [cond], "shapes": shapes})
    line = _line(model)
    assert (line.unit, line.qty, line.basis) == ("sf", 7056, "wall_sf") and "2 sides" in line.rationale
    assert model.scope_items[0].measure.wall_sf == 3528          # the measure stays one face; the line buys both
    # +18 LF of new wall in an addendum is +324 SF, both sides
    shapes.append({"id": "w2", "condition_id": "c", "measure_role": "linear", "computed": {"perimeter_lf": 18}})
    assert _line(commit(client, {"conditions": [cond], "shapes": shapes})).qty == 7056 + 324


@pytest.mark.parametrize("sides", [1, 0, 2.5, "two", 40])
def test_odd_sides_values_count_one_face(client, sides):
    cond = {"id": "c", "finish_tag": "GWB-1", "trade": "drywall", "measure_kind": "linear", "height_ft": 9,
            "params": {"height_ft": 9, **({"sides": sides} if sides != "two" else {})}, "buildup": []}
    shapes = [{"id": "w", "condition_id": "c", "measure_role": "linear", "computed": {"perimeter_lf": 10}}]
    assert _line(commit(client, {"conditions": [cond], "shapes": shapes})).qty == 90


def test_an_assembly_that_reads_sides_itself_is_not_doubled(client):
    row = {"item": "Fictional board", "role": "finish", "unit": "sf", "basis": "formula", "qty_formula": "wall_sf * sides",
           "formula_dimension": "area", "formula_unit": "ft2"}
    cond = {"id": "c", "finish_tag": "GWB-1", "trade": "drywall", "measure_kind": "linear", "height_ft": 9,
            "params": {"sides": 2, "height_ft": 9}, "buildup": [row]}
    shapes = [{"id": "w", "condition_id": "c", "measure_role": "linear", "computed": {"perimeter_lf": 10}}]
    assert _line(commit(client, {"conditions": [cond], "shapes": shapes})).qty == 180


def _pdf(path, date):
    import pdf_fixtures as fitz
    doc = fitz.open()
    pg = doc.new_page(width=2592, height=1728)
    pg.insert_text((2300, 1500), "DATE", fontsize=10)
    pg.insert_text((2300, 1515), date, fontsize=10)
    doc.save(path)
    doc.close()


def test_the_plan_date_comes_from_the_bid_set_not_an_addendum_that_sorts_first(tmp_path):
    import title_block
    src = tmp_path / "source"
    src.mkdir()
    _pdf(src / "clinic_bid_set.pdf", "2026-11-02")
    _pdf(src / "addendum_01.pdf", "2026-11-09")
    _pdf(src / "addendum_02.pdf", "2026-11-16")
    rows = [{"name": "clinic_bid_set.pdf"}, {"name": "addendum_01.pdf"}, {"name": "addendum_02.pdf"}]
    (tmp_path / "project.json").write_text(json.dumps({"source_files": rows}))
    first = title_block.project_sheets(tmp_path)
    assert first[0] == "clinic_bid_set.pdf#1"                   # upload order: the set came in first
    key_before = title_block.plans_key(tmp_path)
    # recorded addenda go last whatever the upload order says (an addendum uploaded before the set was re-sent)
    (tmp_path / "project.json").write_text(json.dumps({"source_files": [rows[1], rows[0], rows[2]], "addendum_records": [
        {"id": "addendum-1", "files": ["addendum_01.pdf"]}, {"id": "addendum-2", "files": ["addendum_02.pdf"]}]}))
    assert title_block.project_sheets(tmp_path) == ["clinic_bid_set.pdf#1"] + ["addendum_01.pdf#1"]
    assert title_block.plans_key(tmp_path) != key_before        # the cached read follows the record
