"""Exports of a takeoff nobody indexed (founder retest 2026-11-28): export_takeoff, export_bidsheet, export_condition_report,
export_proposal and build_estimate answered "no model — run parse first" for a project that was drawn by hand (or by the
person's agent) and never indexed, because the estimate model is made by the parse. Only the Plan Indexer is paid: the
model is now seeded from the canvas takeoff (its conditions and ACCEPTED shapes, in the company's units and currency) the
first time something needs it. Nothing drawn at all still answers as before."""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from modules.estimator_guide import pipeline

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
RING = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3]]


def _shape(sid, cond, role, computed, reviewed=True, **extra):
    return {"id": sid, "gid": f"g-{sid}", "sheet_id": "plan.pdf", "condition_id": cond, "measure_role": role,
            "verts_norm": [list(p) for p in RING] if role != "count" else [[0.2, 0.2]], "computed": computed,
            "origin": {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": reviewed}, **extra}


@pytest.fixture
def drawn(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    d = tmp_path / "p1"
    (d / "takeoff_canvas").mkdir(parents=True)
    (d / "project.json").write_text(json.dumps({"id": "p1", "name": "Hand Drawn Clinic"}))
    doc = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": "plan.pdf", "units_per_px": 0.05, "scale_origin": {"confirmed": True, "actor": "human"}}],
        "conditions": [
            {"id": "c1", "finish_tag": "CPT-1", "flooring_type": "carpet", "measure_kind": "area"},
            {"id": "c2", "finish_tag": "RB-1", "flooring_type": "base", "measure_kind": "linear"},
            {"id": "c3", "finish_tag": "FD-1", "measure_kind": "count"},
        ],
        "shapes": [
            _shape("s1", "c1", "floor_area", {"area_sf": 400.0, "perimeter_lf": 80.0}),
            _shape("s2", "c1", "floor_area", {"area_sf": 250.5, "perimeter_lf": 66.0}),
            _shape("s3", "c1", "floor_area", {"area_sf": 999.0, "perimeter_lf": 120.0}, reviewed=False),   # pencil: never sent
            _shape("s4", "c2", "linear", {"perimeter_lf": 120.0}),
            _shape("s5", "c3", "count", {"count": 1}),
            _shape("s6", "c3", "count", {"count": 1}),
        ],
    }
    (d / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    c = TestClient(main.app)
    c.cookies.clear()
    assert pipeline.load_model("p1") is None, "a project nobody indexed has no model"
    return c, tmp_path


def _measures(model):
    return {si.finish_tag: si.measure for si in model.scope_items}


def test_every_export_and_build_estimate_work_on_a_takeoff_nobody_indexed(drawn):
    client, tmp = drawn
    r = client.get("/api/projects/p1/exports/takeoff.json", headers=HDR)
    assert r.status_code == 200, r.text
    data = r.json()
    assert pipeline.load_model("p1") is not None, "the model was seeded from the canvas"
    by_tag = {m["finish_tag"]: m for m in data["measures"]}
    assert by_tag["CPT-1"]["area_sf"] == 650.5            # the two accepted rooms; the pencil one (999 SF) is not sent
    assert by_tag["RB-1"]["perimeter_lf"] == 120.0
    assert by_tag["FD-1"]["count"] == 2
    # the company's units and currency, as a parsed model starts with
    import settings
    model = pipeline.load_model("p1")
    assert model.units_system == (settings.get_settings().get("units_system") or "imperial")
    assert model.currency == (settings.get_settings().get("currency") or "")
    assert model.project_name == "Hand Drawn Clinic"
    # the other documents, each from the same seeded model
    for path, kind in (("/api/projects/p1/bidsheet", "spreadsheetml"), ("/api/projects/p1/condition-report", "spreadsheetml"),
                       ("/api/projects/p1/exports/takeoff.xlsx", "spreadsheetml"), ("/api/projects/p1/exports/takeoff.csv", "csv"),
                       ("/api/projects/p1/proposal?format=html", "html")):
        got = client.get(path, headers=HDR)
        assert got.status_code == 200, (path, got.text[:300])
        assert kind in got.headers["content-type"], (path, got.headers["content-type"])
        assert len(got.content) > 200
    built = client.post("/api/projects/p1/estimate", json={}, headers=HDR)
    assert built.status_code == 200, built.text
    lines = {ln["finish_tag"]: ln for ln in built.json()["estimate_lines"]}
    assert set(lines) == {"CPT-1", "RB-1", "FD-1"}
    assert lines["RB-1"]["qty"] == 120.0 and lines["RB-1"]["unit"] == "lf"


def test_build_estimate_alone_seeds_the_model_too(drawn):
    client, _ = drawn
    r = client.post("/api/projects/p1/estimate", json={}, headers=HDR)
    assert r.status_code == 200, r.text
    assert {ln["finish_tag"] for ln in r.json()["estimate_lines"]} == {"CPT-1", "RB-1", "FD-1"}
    assert _measures(pipeline.load_model("p1"))["CPT-1"].area_sf == 650.5


def test_an_existing_model_is_never_replaced_by_the_seed(drawn):
    client, _ = drawn
    client.post("/api/projects/p1/estimate", json={}, headers=HDR)
    before = pipeline.model_bytes("p1")
    assert client.get("/api/projects/p1/bidsheet", headers=HDR).status_code == 200
    assert pipeline.model_bytes("p1") == before


def test_nothing_drawn_still_answers_no_model(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p2").mkdir()
    (tmp_path / "p2" / "project.json").write_text(json.dumps({"id": "p2", "name": "Empty"}))
    client = TestClient(main.app)
    client.cookies.clear()
    for path in ("/api/projects/p2/bidsheet", "/api/projects/p2/condition-report", "/api/projects/p2/exports/takeoff.json"):
        r = client.get(path, headers=HDR)
        assert r.status_code == 404 and "no model" in r.json()["detail"], (path, r.text)
    assert pipeline.load_model("p2") is None, "nothing was seeded"
    assert client.post("/api/projects/p2/estimate", json={}, headers=HDR).status_code == 409
