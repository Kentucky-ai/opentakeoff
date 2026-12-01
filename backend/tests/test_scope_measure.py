"""Manual quantities: validated, replayable, and subject to the bid lock."""
import json

import pytest
from fastapi.testclient import TestClient

import main
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import Measure, ScopeItem, WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional"}))
    model = WorksheetModel(project_id="p1", scope_items=[ScopeItem(id="s", measure=Measure(perimeter_lf=12),
                           buildup=[{"item": "Labor", "role": "labor", "unit": "sf"}])])
    pipeline.save_model("p1", model)
    return TestClient(main.app)


@pytest.mark.parametrize("field", ["area_sf", "perimeter_lf", "wall_sf", "joint_lf"])
@pytest.mark.parametrize("value", [-1, "NaN", "Infinity", "-Infinity"])
def test_reject_invalid_measure(client, field, value):
    before = pipeline.model_path("p1").read_bytes()
    response = client.post("/api/projects/p1/scope-measure", json={"scope_item_id": "s", field: value})
    assert response.status_code == 400
    assert pipeline.model_path("p1").read_bytes() == before
    assert pipeline.load_decisions("p1") == []


def test_measure_is_logged_and_replayed(client):
    response = client.post("/api/projects/p1/scope-measure", json={"scope_item_id": "s", "area_sf": 100})
    assert response.status_code == 200
    assert response.json()["scope_items"][0]["measure"]["perimeter_lf"] == 12
    decisions = pipeline.load_decisions("p1")
    assert decisions[-1]["target"] == "scope_measure"
    fresh = WorksheetModel(project_id="p1", scope_items=[ScopeItem(id="s")])
    pipeline._apply_decisions(fresh, decisions)
    assert fresh.scope_items[0].measure.area_sf == 100
    assert fresh.scope_items[0].measure.source == "manual"


def test_locked_measure_requires_override(client):
    store.update_project("p1", status="submitted")
    body = {"scope_item_id": "s", "area_sf": 100}
    assert client.post("/api/projects/p1/scope-measure", json=body).status_code == 423
    assert client.post("/api/projects/p1/scope-measure", json={**body, "locked_ok": True}).status_code == 200


@pytest.mark.parametrize("target,fields", [
    ("margin", {"labor_margin_pct": "NaN"}), ("margin", {"tax_rate_pct": -1}),
    ("travel", {"one_way_miles": "Infinity"}), ("travel", {"crew": -1}),
    ("addon_add", {"qty": -1}), ("addon_add", {"unit_cost": -1}),
    ("addon_add", {"unit_cost": "NaN", "credit": True}),
    ("labor_override", {"label": "Labor", "rate": "Infinity"}),
    ("finish_price", {"label": "Material", "price": -1}),
])
def test_edit_rejects_bad_numbers_before_logging(client, target, fields):
    assert client.post("/api/projects/p1/edit", json={"target": target, "id": "x", "fields": fields}).status_code == 400
    assert pipeline.load_decisions("p1") == []


def test_credit_survives_decision_projection(client):
    body = {"target": "addon_add", "id": "credit", "fields": {"name": "Credit", "qty": 2, "unit_cost": -5, "credit": True}}
    response = client.post("/api/projects/p1/edit", json=body)
    assert response.status_code == 200
    assert response.json()["addons"][0]["unit_cost"] == -5
    priced = client.post("/api/projects/p1/priced-estimate").json()
    assert next(line for line in priced["lines"] if line.get("addon"))["extended"] == -10


def test_replay_ignores_nonfinite_margin():
    model = WorksheetModel(project_id="p", labor_margin_pct=25)
    pipeline._dispatch_decision(model, {"target": "margin", "fields": {"labor_margin_pct": "NaN"}})
    assert model.labor_margin_pct == 25


@pytest.mark.parametrize("body", [{"award_total": -1}, {"award_total": "NaN"}, {"award_date": "2026-02-30"}, {"award_date": "20261012"}])
def test_invalid_award_is_not_saved(client, body):
    assert client.post("/api/projects/p1/accept-bid", json=body).status_code == 400
    assert "award" not in store.get_project("p1")


def test_award_records_difference(client):
    bid = client.post("/api/projects/p1/priced-estimate").json()["totals"]["bid_total"]
    assert client.post("/api/projects/p1/accept-bid", json={"award_total": 100, "award_date": "2026-10-12"}).status_code == 200
    assert store.get_project("p1")["award"]["vs_bid"] == round(100 - bid, 2)
