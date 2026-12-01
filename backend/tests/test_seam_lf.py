"""Weld rod / seam tape by the FIGURED seam length.

Roll goods (broadloom carpet, heat-welded sheet vinyl) need weld rod or seam tape bought by the
linear foot of seam, so the estimate has to know how many feet of seam the layout makes.

It was a guess before, in two different ways: sheet vinyl's heat-weld rod was
`basis: perimeter_lf, seam_factor: 0.30` (30% of the perimeter, with a note saying "measure/
estimate seam length"), and carpet's seam tape was `basis: manual` — hand-entered. Neither is
derivable from area, because seams are a property of the CUT LAYOUT: a 14-ft room off a 12-ft roll
seams once down its length, and the same area as two 7-ft rooms seams not at all.

The layout is figured in the canvas (`lib/rollgoods.js`, the only place the packing engine lives),
so the canvas persists the figured seam LF per condition as top-level `roll_seams` — the same way
`shape.computed` rides the payload — and the commit turns it into `Measure.seam_lf`. The engine
reads a basis off `Measure` by NAME, so `basis: seam_lf` needed no engine change at all.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import (
    BuildupComponent, FlooringType, Measure, ScopeItem, ScopeStatus, WorksheetModel,
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Grasslands"}))
    return TestClient(main.app), tmp_path


_DOC = {
    "roll_seams": {"c1": 128.5, "c2": 40.0},
    "conditions": [
        {"id": "c1", "finish_tag": "SV-1", "flooring_type": "sheet_vinyl",
         "roll_setup": {"roll_width_ft": 12, "seam_allowance_in": 2, "wall_overage_in": 3,
                        "doorway_overage_in": 1, "direction": "auto", "price_unit": "sf"},
         "buildup": [
             {"key": "b1", "item": "Sheet vinyl field material", "role": "finish", "unit": "sf",
              "basis": "area_sf", "waste_pct": 0.10},
             {"key": "b2", "item": "Heat-weld rod", "role": "weld_rod", "unit": "lf",
              "basis": "seam_lf", "waste_pct": 0.05},
             {"key": "b3", "item": "Sheet Vinyl Labor", "role": "labor", "unit": "sf", "basis": "area_sf"},
         ]},
        {"id": "c2", "finish_tag": "CPT-B", "flooring_type": "carpet", "multiplier": 2,
         "buildup": [
             {"key": "b4", "item": "Broadloom carpet", "role": "finish", "unit": "sf",
              "basis": "area_sf", "waste_pct": 0.05},
             {"key": "b5", "item": "Carpet seam tape", "role": "weld_rod", "unit": "lf",
              "basis": "seam_lf", "waste_pct": 0.0},
         ]},
        {"id": "c3", "finish_tag": "LVT-1", "flooring_type": "lvt",
         "buildup": [{"key": "b6", "item": "LVT", "role": "finish", "unit": "sf", "basis": "area_sf"}]},
    ],
    "shapes": [
        {"id": "s1", "condition_id": "c1", "sheet_id": "A.pdf#1", "measure_role": "floor_area",
         "computed": {"area_sf": 2400, "perimeter_lf": 200}},
        {"id": "s2", "condition_id": "c2", "sheet_id": "A.pdf#1", "measure_role": "floor_area",
         "computed": {"area_sf": 900, "perimeter_lf": 120}},
        {"id": "s3", "condition_id": "c3", "sheet_id": "A.pdf#1", "measure_role": "floor_area",
         "computed": {"area_sf": 500, "perimeter_lf": 90}},
    ],
}


def _model(c):
    return c.get("/api/projects/p1/model").json()


def test_commit_turns_the_figured_seam_length_into_a_measure(client):
    c, _ = client
    put_ann(c, _DOC)
    assert c.post("/api/projects/p1/canvas/commit").status_code == 200
    items = {si["finish_tag"]: si for si in _model(c)["scope_items"]}
    assert items["SV-1"]["measure"]["seam_lf"] == 128.5
    # ×N applies like every reported quantity — N identical units are N cuttings of the layout
    assert items["CPT-B"]["measure"]["seam_lf"] == 80.0
    # a condition that is not roll goods has no seam at all, and must not get a zero-that-looks-real
    assert items["LVT-1"]["measure"]["seam_lf"] is None


def test_the_weld_rod_line_prices_off_the_seam_not_the_perimeter(client):
    """The whole point: 200 LF of perimeter would have guessed 60 LF of rod at the old 30%
    factor. The figured layout says 128.5, and that is what the rod line carries."""
    c, _ = client
    put_ann(c, _DOC)
    c.post("/api/projects/p1/canvas/commit")
    lines = _model(c)["estimate_lines"]
    rod = next(l for l in lines if l["item"] == "Heat-weld rod")
    assert rod["basis"] == "seam_lf"
    assert rod["base_qty"] == pytest.approx(128.5, abs=0.01)
    assert rod["qty"] == pytest.approx(128.5 * 1.05, abs=0.01), "waste on top of the figured seam"
    assert rod["unit"] == "lf"
    assert not rod["needs_qty"]
    assert rod["base_qty"] != pytest.approx(200 * 0.30, abs=1), "not a fraction of the perimeter"
    tape = next(l for l in lines if l["item"] == "Carpet seam tape")
    assert tape["base_qty"] == pytest.approx(80.0, abs=0.01)


def test_an_unfigured_roll_condition_flags_instead_of_guessing(client):
    """No roll spec set, no figured layout → no seam. The row must say so (needs_qty) rather
    than inventing a percentage, which is exactly the behaviour being replaced."""
    c, _ = client
    doc = json.loads(json.dumps(_DOC))
    doc.pop("roll_seams")
    put_ann(c, doc)
    c.post("/api/projects/p1/canvas/commit")
    model = _model(c)
    assert next(si for si in model["scope_items"] if si["finish_tag"] == "SV-1")["measure"]["seam_lf"] is None
    rod = next(l for l in model["estimate_lines"] if l["item"] == "Heat-weld rod")
    assert rod["needs_qty"] is True
    assert rod["qty"] is None, "a missing basis is reported, never priced at 0"


def test_re_sending_replaces_the_seam_length(client):
    """Like every other measure write: re-figuring a layout must not accumulate."""
    c, _ = client
    put_ann(c, _DOC)
    c.post("/api/projects/p1/canvas/commit")
    doc = json.loads(json.dumps(_DOC))
    doc["roll_seams"]["c1"] = 96.0
    put_ann(c, doc)
    c.post("/api/projects/p1/canvas/commit")
    items = {si["finish_tag"]: si for si in _model(c)["scope_items"]}
    assert items["SV-1"]["measure"]["seam_lf"] == 96.0


def test_a_malformed_roll_seams_payload_cannot_break_a_commit(client):
    c, _ = client
    for bad in ("nope", ["c1"], {"c1": "lots"}, {"c1": None}):
        doc = json.loads(json.dumps(_DOC))
        doc["roll_seams"] = bad
        put_ann(c, doc)
        r = c.post("/api/projects/p1/canvas/commit")
        assert r.status_code == 200, (bad, r.text)
        sv = next(si for si in _model(c)["scope_items"] if si["finish_tag"] == "SV-1")
        assert sv["measure"]["seam_lf"] in (None, 0, 0.0)


def test_a_seam_lf_row_survives_the_recipe_path_too(monkeypatch):
    """A scope item with no hand build-up explodes from the recipe — a rod row a company adds to
    its recipe must still come out on the seam basis, and flag when the measure has no seam.
    (The shipped recipes carry labor only, so the rod row is the company's own.)"""
    recipes = dict(takeoff_engine.load_recipes())
    sv = dict(recipes["sheet_vinyl"])
    sv["components"] = list(sv.get("components") or []) + [
        {"item": "Heat-weld rod", "role": "weld_rod", "unit": "lf", "basis": "seam_lf", "waste": 0.05}]
    recipes["sheet_vinyl"] = sv
    monkeypatch.setattr(takeoff_engine, "load_recipes", lambda: recipes)
    m = WorksheetModel(project_id="p1")
    m.scope_items = [ScopeItem(id="SI-1", finish_tag="SV-9", flooring_type=FlooringType.sheet_vinyl,
                               status=ScopeStatus.present,
                               measure=Measure(area_sf=1000, perimeter_lf=140, seam_lf=64.0))]
    takeoff_engine.run_takeoff(m)
    rod = next(l for l in m.estimate_lines if l.item == "Heat-weld rod")
    assert rod.basis == "seam_lf"
    assert rod.base_qty == pytest.approx(64.0, abs=0.01)
    assert rod.qty == pytest.approx(64.0 * 1.05, abs=0.01)
    # and with no seam figured, it flags
    m.scope_items[0].measure.seam_lf = None
    takeoff_engine.run_takeoff(m)
    rod2 = next(l for l in m.estimate_lines if l.item == "Heat-weld rod")
    assert rod2.needs_qty and rod2.qty is None
