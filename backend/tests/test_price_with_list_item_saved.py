""""Price with" a price-list item (R11, fictional): the picker showed the item's price and the condition read empty after a
reload. The condition the canvas saves names the item ("list:<id>") with its rows; it is kept by the save, by a reload
and by a send to the estimate, and the estimate prices the condition from that item."""
import json

import pytest
from fastapi.testclient import TestClient

import config
import costbook
import main
import store
from conftest import put_ann
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel

ROWS = [{"item": "Fictional carpet tile", "role": "finish", "unit": "sf", "basis": "area_sf", "cost_item_ref": "cpt",
         "cost_category": "material", "waste_pct": 0.05, "waste_src": "condition", "key": "bu_cpt",
         "origin": {"method": "company_assembly_v1", "assembly_id": "list:cpt", "reviewed": True}},
        {"item": "Fictional carpet tile labor", "role": "labor", "unit": "sf", "basis": "area_sf", "cost_item_ref": "cptl",
         "cost_category": "labor", "waste_pct": 0, "waste_src": "condition", "key": "bu_cptl",
         "origin": {"method": "company_assembly_v1", "assembly_id": "list:cpt", "reviewed": True}}]
# the patch lib/assemblyPatch.js makes for this item (scripts/test_price_with_save.mjs pins the same shape)
PATCH = {"trade": "", "measure_kind": "area", "params": {}, "assembly_id": "list:cpt", "assembly_name": "C-10 Fictional carpet tile",
         "assembly_rev": 1, "buildup": ROWS}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "projects/p1").mkdir(parents=True)
    (tmp_path / "projects/p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional suite"}))
    pipeline.save_model("p1", WorksheetModel(project_id="p1"))
    costbook.put("items", "cpt", {"name": "Fictional carpet tile", "unit": "sf", "unit_cost": 3, "category": "material", "code": "C-10"})
    costbook.put("items", "cptl", {"name": "Fictional carpet tile labor", "unit": "sf", "unit_cost": 1, "category": "labor", "code": "C-10"})
    return TestClient(main.app)


def _cond(client):
    return client.get("/api/projects/p1/canvas/annotations").json()["conditions"][0]


def test_a_price_list_item_chosen_for_a_condition_is_saved_reloaded_and_priced(client):
    cond = {"id": "c1", "finish_tag": "CPT-1", "flooring_type": "carpet_tile", "measure_kind": "area", "params": {}, "color": "#123456",
            "buildup": [{"key": "a", "item": "CPT-1", "role": "finish", "unit": "sf"}]}
    shapes = [{"id": "s1", "condition_id": "c1", "measure_role": "floor_area", "computed": {"area_sf": 400, "perimeter_lf": 80},
               "origin": {"reviewed": True}}]
    assert put_ann(client, {"conditions": [cond], "shapes": shapes}).status_code == 200
    client.post("/api/projects/p1/canvas/commit", json={"fingerprints": {"c1": "fp1"}})
    doc = client.get("/api/projects/p1/canvas/annotations").json()
    # Apply: the canvas saves the condition with the picker's patch
    assert put_ann(client, {**doc, "conditions": [{**doc["conditions"][0], **PATCH}]}).status_code == 200
    saved = _cond(client)                                        # a reload reads it back
    assert saved["assembly_id"] == "list:cpt" and [r["cost_item_ref"] for r in saved["buildup"]] == ["cpt", "cptl"]
    assert client.post("/api/projects/p1/canvas/commit", json={"fingerprints": {"c1": "fp2"}}).status_code == 200
    saved = _cond(client)                                        # and a send to the estimate keeps it
    assert saved["assembly_id"] == "list:cpt" and saved["assembly_name"] == "C-10 Fictional carpet tile"
    lines = {l["item"]: l for l in client.get("/api/projects/p1/priced-estimate").json()["lines"]}
    assert lines["Fictional carpet tile"]["unit_price"] == 3 and lines["Fictional carpet tile"]["matched_by"] == "costbook_ref"
    assert lines["Fictional carpet tile labor"]["unit_price"] == 1


def _list_patch(item_id, code, name, unit, measure_kind, basis, trade=""):
    """The patch lib/assemblyPatch.js makes when Enter applies a typed price-list item (scripts/test_price_with_enter.mjs)."""
    row = {"item": name, "role": "finish", "unit": unit, "basis": basis, "cost_item_ref": item_id, "cost_category": "material",
           "waste_pct": 0, "waste_src": "condition", "key": f"k-{item_id}",
           "origin": {"method": "company_assembly_v1", "assembly_id": f"list:{item_id}", "reviewed": True, "waste_pct": 0}}
    return {"trade": trade, "measure_kind": measure_kind, "params": {}, "assembly_id": f"list:{item_id}",
            "assembly_name": f"{code} {name}", "assembly_rev": 1, "buildup": [row]}


@pytest.mark.parametrize("tag,measure,trade,role,computed,item,qty", [
    # QA 2026-12-15: the three that read "needs a price" after a reload (two counts, one area) and the one that saved
    ("CT", "count", "", "count", {"count": 1}, ("ts01", "TS-01", "Fictional wall tile setter set", "ea", 42), 2),
    ("CPT", "area", "", "floor_area", {"area_sf": 100, "perimeter_lf": 40}, ("cpt1", "CPT-1", "Fictional broadloom carpet", "sf", 3.1), 200),
    ("DR-A", "count", "doors", "count", {"count": 1}, ("drwd", "DR-WD-3068", "Fictional wood door 3068", "ea", 385), 2),
    ("LVT", "area", "", "floor_area", {"area_sf": 100, "perimeter_lf": 40}, ("lvt1", "LVT-1", "Fictional luxury vinyl tile", "sf", 4.25), 200),
])
def test_a_typed_item_saves_and_prices_counts_and_areas(client, tag, measure, trade, role, computed, item, qty):
    item_id, code, name, unit, cost = item
    costbook.put("items", item_id, {"name": name, "code": code, "unit": unit, "unit_cost": cost, "category": "material"})
    cond = {"id": "c1", "finish_tag": tag, "measure_kind": measure, "trade": trade, "params": {}, "color": "#123456", "buildup": []}
    shapes = [{"id": f"s{i}", "condition_id": "c1", "measure_role": role, "computed": computed, "origin": {"reviewed": True}} for i in range(2)]
    assert put_ann(client, {"conditions": [cond], "shapes": shapes}).status_code == 200
    client.post("/api/projects/p1/canvas/commit", json={"fingerprints": {"c1": "fp1"}})
    doc = client.get("/api/projects/p1/canvas/annotations").json()
    basis = "count" if measure == "count" else "area_sf"
    assert put_ann(client, {**doc, "conditions": [{**doc["conditions"][0], **_list_patch(item_id, code, name, unit, measure, basis, trade)}]}).status_code == 200
    assert client.post("/api/projects/p1/canvas/commit", json={"fingerprints": {"c1": "fp2"}}).status_code == 200
    saved = _cond(client)
    assert saved["assembly_id"] == f"list:{item_id}" and saved["measure_kind"] == measure
    assert [r["cost_item_ref"] for r in saved["buildup"]] == [item_id]
    line = next(l for l in client.get("/api/projects/p1/priced-estimate").json()["lines"] if l["item"] == name)
    assert line["unit_price"] == cost and line["matched_by"] == "costbook_ref", f"{tag}: priced from {code}, not 'needs a price'"
    assert line["qty"] == qty and line["extended"] == round(qty * cost, 2)
