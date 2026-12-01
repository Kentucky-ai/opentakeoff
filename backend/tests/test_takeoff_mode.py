"""Quick takeoff mode — a per-project view flag (docs/design/QUICK_TAKEOFF_MODE.md).

Pins: create can start a project in Quick; the switch endpoint flips it both ways;
a bad mode is refused; an unknown project 404s; the flag never touches the canvas
document (everything drawn is kept across a switch). No Claude, no network.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    return TestClient(main.app), tmp_path


def test_create_quick_project(client):
    c, _ = client
    rec = c.post("/api/projects", json={"name": "Quick Kilwins", "takeoff_mode": "quick"}).json()
    assert rec["takeoff_mode"] == "quick"
    assert c.get(f"/api/projects/{rec['id']}").json()["takeoff_mode"] == "quick"


def test_create_default_is_full_and_leaves_record_untouched(client):
    c, _ = client
    rec = c.post("/api/projects", json={"name": "Full job"}).json()
    assert "takeoff_mode" not in rec          # absent == full: existing projects read as before
    rec2 = c.post("/api/projects", json={"name": "Odd", "takeoff_mode": "turbo"}).json()
    assert "takeoff_mode" not in rec2         # an unknown value is ignored on create, never stored


def test_switch_both_ways_keeps_the_drawing(client):
    c, _ = client
    pid = c.post("/api/projects", json={"name": "Switch me", "takeoff_mode": "quick"}).json()["id"]
    doc = {"conditions": [{"id": "cnd1", "finish_tag": "CPT-1"}],
           "shapes": [{"id": "s1", "condition_id": "cnd1", "sheet_id": "A.pdf", "measure_role": "floor_area",
                       "verts_norm": [[0, 0], [0.1, 0], [0.1, 0.1]], "computed": {"area_sf": 120}}]}
    assert put_ann(c, doc, project_id=pid).status_code == 200
    r = c.post(f"/api/projects/{pid}/takeoff-mode", json={"mode": "full"})
    assert r.status_code == 200 and r.json() == {"ok": True, "takeoff_mode": "full"}
    assert c.get(f"/api/projects/{pid}").json()["takeoff_mode"] == "full"
    ann = c.get(f"/api/projects/{pid}/canvas/annotations").json()
    assert [x["finish_tag"] for x in ann["conditions"]] == ["CPT-1"]
    assert [s["id"] for s in ann["shapes"]] == ["s1"]
    assert c.post(f"/api/projects/{pid}/takeoff-mode", json={"mode": "Quick "}).json()["takeoff_mode"] == "quick"


def test_bad_mode_and_unknown_project(client):
    c, _ = client
    pid = c.post("/api/projects", json={"name": "X"}).json()["id"]
    assert c.post(f"/api/projects/{pid}/takeoff-mode", json={"mode": "turbo"}).status_code == 400
    assert c.post("/api/projects/nope-000000/takeoff-mode", json={"mode": "quick"}).status_code == 404
    assert c.post("/api/projects/..%2Fetc/takeoff-mode", json={"mode": "quick"}).status_code in (404, 405)   # never a write
