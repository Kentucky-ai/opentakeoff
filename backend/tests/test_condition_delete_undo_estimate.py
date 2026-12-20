"""Undo of a priced condition's delete (live test 79): the canvas restores the condition and its takeoff, and its
resend must put the same lines and dollars back in the estimate the delete's send took out — the price set on the
estimate (keyed by the material, not by the removed scope line) included."""
import json

import pytest
from fastapi.testclient import TestClient

import main
import store
from conftest import put_ann
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional clinic"}))
    pipeline.save_model("p1", WorksheetModel(project_id="p1", labor_margin_pct=0, material_margin_pct=0,
                                             tax_rate_pct=0, freight_rate_pct=0))
    return TestClient(main.app)


COND = {"id": "c1", "finish_tag": "P-1", "trade": "general", "measure_kind": "area", "params": {}, "color": "#336699",
        "buildup": [{"key": "b1", "item": "Fictional paint", "role": "finish", "unit": "sf", "waste_pct": 0}]}
SHAPES = [{"id": "s1", "condition_id": "c1", "measure_role": "floor_area", "computed": {"area_sf": 400, "perimeter_lf": 80},
           "origin": {"reviewed": True}}]


def _send(client, conditions):
    r = client.post("/api/projects/p1/canvas/commit", json={"fingerprints": {c["id"]: "fp" for c in conditions}})
    assert r.status_code == 200, r.text
    return r.json()


def _total(client):
    return client.post("/api/projects/p1/priced-estimate").json()["totals"]["bid_total"]


def test_delete_then_undo_puts_the_priced_lines_back(client):
    assert put_ann(client, {"conditions": [COND], "shapes": SHAPES}).status_code == 200
    _send(client, [COND])
    assert client.post("/api/projects/p1/edit", json={"target": "finish_price", "id": "",
                                                       "fields": {"label": "Fictional paint", "price": 2}}).status_code == 200
    priced = _total(client)
    assert priced > 0
    before = client.get("/api/projects/p1/canvas/annotations").json()["conditions"]
    assert before[0].get("committed_fp")
    # the delete's send: the condition leaves the estimate
    assert put_ann(client, {"conditions": [], "shapes": []}).status_code == 200
    _send(client, [])
    assert _total(client) == 0
    assert not pipeline.load_model("p1").estimate_lines
    # undo: the canvas puts the condition back as it was (its committed stamp included) and resends it
    assert put_ann(client, {"conditions": before, "shapes": SHAPES}).status_code == 200
    out = _send(client, before)
    assert "c1" in {cid for row in out["committed"] for cid in row.get("cond_ids") or []}, "the resend commits it"
    assert _total(client) == priced


def test_each_send_answers_priced_and_records_the_headline(client):
    """Tester 2026-12-15: after a condition delete and its undo were sent, the top bar, the Estimate and the project list
    kept the post-delete total. A send re-priced nothing: the stored headline (estimate_summary) moved only when someone
    read priced-estimate. Each send now answers with the estimate it left, priced, and records that headline; no
    priced-estimate read happens between the sends below."""
    import estimate_summary
    assert put_ann(client, {"conditions": [COND], "shapes": SHAPES}).status_code == 200
    _send(client, [COND])
    assert client.post("/api/projects/p1/edit", json={"target": "finish_price", "id": "",
                                                       "fields": {"label": "Fictional paint", "price": 2}}).status_code == 200
    first = _send(client, [COND])
    full = first["priced"]["totals"]["bid_total"]
    assert full > 0 and first["model_rev"] == pipeline.load_model("p1").rev == first["priced"]["rev"]
    assert estimate_summary.read("p1")["bid_total"] == full
    before = client.get("/api/projects/p1/canvas/annotations").json()["conditions"]
    assert put_ann(client, {"conditions": [], "shapes": []}).status_code == 200
    gone = _send(client, [])
    assert gone["priced"]["totals"]["bid_total"] == 0
    assert estimate_summary.read("p1")["bid_total"] == 0, "the delete's send records the post-delete headline"
    assert put_ann(client, {"conditions": before, "shapes": SHAPES}).status_code == 200
    back = _send(client, before)
    assert back["priced"]["totals"]["bid_total"] == full, "the undo's send answers the restored total"
    assert estimate_summary.read("p1")["bid_total"] == full, "and the headline is no longer the post-delete total"
    listed = {p["id"]: p for p in client.get("/api/projects").json()}
    assert listed["p1"]["estimate_summary"]["bid_total"] == full
    assert _total(client) == full


def test_a_dry_run_prices_nothing(client):
    import estimate_summary
    assert put_ann(client, {"conditions": [COND], "shapes": SHAPES}).status_code == 200
    out = client.post("/api/projects/p1/canvas/commit", json={"dry_run": True}).json()
    assert "priced" not in out and estimate_summary.read("p1") is None
