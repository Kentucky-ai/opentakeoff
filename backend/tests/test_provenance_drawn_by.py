"""The Source tab names who drew a shape on a computer with no team workspace (retest 2026-12-16: a shape just drawn read
"Measured by: unknown (before tracking)"). The canvas save stamps each new shape with who saved it (main._stamp_drawn_by)
and the provenance reads that stamp where the team change log has nothing. Fictional project."""
import json

import pytest
from fastapi.testclient import TestClient

import estimate_record_api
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
    pipeline.save_model("p1", WorksheetModel(project_id="p1"))
    return TestClient(main.app)


def _shape(sid):
    return {"id": sid, "condition_id": "c1", "sheet_id": "plan.pdf#1", "measure_role": "floor_area",
            "computed": {"area_sf": 100, "perimeter_lf": 40}, "origin": {"reviewed": True}}


def test_a_shape_just_drawn_names_who_drew_it(client):
    cond = {"id": "c1", "finish_tag": "CPT-1", "trade": "flooring", "measure_kind": "area", "params": {}, "buildup": []}
    assert put_ann(client, {"conditions": [cond], "shapes": []}).status_code == 200
    doc = client.get("/api/projects/p1/canvas/annotations").json()
    assert put_ann(client, {**doc, "shapes": [_shape("s-new")]}).status_code == 200
    stored = client.get("/api/projects/p1/canvas/annotations").json()["shapes"]
    stamp = stored[0]["drawn_by"]
    assert stamp["name"] and stamp["actor_kind"] == "user" and stamp["at"]
    # a later save that leaves the stamp off (an older tab) keeps it; the stamp is never moved to whoever saves next
    again = {**stored[0]}
    again.pop("drawn_by")
    doc = client.get("/api/projects/p1/canvas/annotations").json()
    assert put_ann(client, {**doc, "shapes": [again, _shape("s-two")]}).status_code == 200
    stored = {s["id"]: s for s in client.get("/api/projects/p1/canvas/annotations").json()["shapes"]}
    assert stored["s-new"]["drawn_by"] == stamp
    r = client.post("/api/projects/p1/canvas/commit", json={"fingerprints": {}})
    assert r.status_code == 200, r.text
    out = estimate_record_api.provenance("p1")
    (row,) = [x for x in out["lines"].values() if x.get("shapes")]
    assert [p["name"] for p in row["measured_by"]] == [stamp["name"]]
    assert row["measured_by"][0]["count"] == 2 and row["unknown"] == 0


def test_an_unstamped_shape_stays_unknown():
    assert estimate_record_api._drawn_by({"id": "x"}) is None
    assert estimate_record_api._drawn_by({"id": "x", "drawn_by": {"name": " "}}) is None
    assert estimate_record_api._drawn_by({"id": "x", "drawn_by": {"name": "Pat", "actor_kind": "agent", "at": "t"}})["actor_kind"] == "agent"
