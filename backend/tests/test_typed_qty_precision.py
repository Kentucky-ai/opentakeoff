"""A quantity typed on the Estimate is kept as typed (tester 2026-12-15, item 11c: "12.345 is stored as 12.35"): the edit
route stores 12.345 for a line's own quantity and for an add-on's, and the priced estimate hands 12.345 back to the cell
(scripts/test_estimate_typed_qty_precision.mjs: the cell now shows it). Fictional project."""
import json

import pytest
from fastapi.testclient import TestClient

import main
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import takeoff
from modules.estimator_guide.model import EstimateLine, FlooringType, Measure, ScopeItem, WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "projects/p1").mkdir(parents=True)
    (tmp_path / "projects/p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional Annex"}))
    m = WorksheetModel(project_id="p1")
    m.scope_items = [ScopeItem(id="s1", finish_tag="SV-1", flooring_type=FlooringType.sheet_vinyl, measure=Measure(area_sf=500.0))]
    m.estimate_lines = [EstimateLine(id="EL1", item="Fictional sheet vinyl", role="finish", unit="sq ft", qty=500.0,
                                     finish_tag="SV-1", scope_item_ref="s1")]
    takeoff.run_takeoff(m)
    pipeline.save_model("p1", m)
    return TestClient(main.app)


def test_a_typed_quantity_keeps_its_decimals(client):
    line = client.get("/api/projects/p1/priced-estimate").json()["lines"][0]
    r = client.post("/api/projects/p1/edit", json={"target": "line_override", "id": line["line_key"], "fields": {"qty": 12.345}})
    assert r.status_code == 200, r.text
    assert pipeline.load_model("p1").line_overrides[line["line_key"]]["qty"] == 12.345
    again = next(l for l in client.get("/api/projects/p1/priced-estimate").json()["lines"] if l["line_key"] == line["line_key"])
    assert again["qty"] == 12.345 and again["qty_override"]
    r = client.post("/api/projects/p1/edit", json={"target": "addon_add", "id": "sup", "fields": {"name": "Supervision", "qty": 12.345,
                                                                                               "unit": "hr", "unit_cost": 10}})
    assert r.status_code == 200, r.text
    assert next(a for a in pipeline.load_model("p1").addons if a.id == "sup").qty == 12.345
    addon = next(l for l in client.get("/api/projects/p1/priced-estimate").json()["lines"] if l.get("addon"))
    assert addon["qty"] == 12.345
