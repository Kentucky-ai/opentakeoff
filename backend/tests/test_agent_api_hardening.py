"""Agent write-surface hardening.

- A `role:` typo on a proposal used to be silently ignored — measure_role
  defaulted to floor_area and a set of PTB base RUNS landed as floor POLYGONS.
  Unknown keys 422, on propose and revise alike.
- ``raster_traced`` is stamped into origin on the server path (the MCP schema
  always promised it; only the legacy fallback kept the promise).
- A revise that moves geometry DROPS stale ``computed`` rather than letting a
  headless reader price the pre-revision figure.
- The sheet-vectors crop keeps a segment that CROSSES the window — walls are
  long lines whose endpoints sit far outside a room-sized fetch (dropping them
  lost whole demising faces from a tiled re-fetch).
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from sheet_image import _seg_in_box

TOKEN = "test-agent-token"
AGENT = {"X-Spline-Agent-Token": TOKEN}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    human = TestClient(main.app)   # the estimator's canvas: signed in
    human.put("/api/projects/p1/canvas/annotations", json={
        "sheets": [{"sheet_id": "plan.pdf#1", "units_per_px": 0.25}],
        "conditions": [{"id": "cnd-1", "finish_tag": "PTB-1", "flooring_type": "base"}],
        "shapes": []})
    c = TestClient(main.app)
    c.cookies.clear()   # the agent calls: agent header only, no human session
    return c


SHAPES = "/api/projects/p1/canvas/agent-shapes"
TRI = [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]]


def _shape(**kw):
    return {"sheet_id": "plan.pdf#1", "condition_id": "cnd-1",
            "measure_role": "floor_area", "verts_norm": TRI, **kw}


def test_role_typo_422s_with_a_hint(ws):
    r = ws.post(SHAPES, headers=AGENT, json={"shapes": [
        {"sheet_id": "plan.pdf#1", "condition_id": "cnd-1", "role": "linear",
         "verts_norm": [[0.1, 0.1], [0.5, 0.1]]}]})
    assert r.status_code == 422
    assert "role" in r.text and "measure_role" in r.text


def test_any_unknown_key_422s(ws):
    r = ws.post(SHAPES, headers=AGENT, json={"shapes": [_shape(area_sf=100)]})
    assert r.status_code == 422 and "area_sf" in r.text


def test_known_keys_still_propose(ws):
    r = ws.post(SHAPES, headers=AGENT, json={"shapes": [
        _shape(label="Phase 1", raster_traced=True)]})
    assert r.status_code == 200, r.text


def test_raster_traced_lands_in_origin(ws):
    ws.post(SHAPES, headers=AGENT, json={"shapes": [_shape(raster_traced=True)]})
    doc = ws.get("/api/projects/p1/canvas/annotations", headers=AGENT).json()
    assert doc["shapes"][0]["origin"].get("raster_traced") is True
    # and its absence stays absent — no false disclosure
    ws.post(SHAPES, headers=AGENT, json={"shapes": [_shape()]})
    doc = ws.get("/api/projects/p1/canvas/annotations", headers=AGENT).json()
    assert "raster_traced" not in doc["shapes"][1]["origin"]


def test_revise_unknown_key_422s(ws):
    sid = ws.post(SHAPES, headers=AGENT, json={"shapes": [_shape()]}).json()["shape_ids"][0]
    r = ws.post(f"{SHAPES}/revise", headers=AGENT,
                json={"shape_id": sid, "role": "linear"})
    assert r.status_code == 422 and "measure_role" in r.text


def test_revise_drops_stale_computed_on_geometry_change(ws):
    sid = ws.post(SHAPES, headers=AGENT, json={"shapes": [_shape()]}).json()["shape_ids"][0]
    # canvas wrote computed (simulated through the signed-in doc PUT, as its autosave does)
    doc = ws.get("/api/projects/p1/canvas/annotations", headers=AGENT).json()
    doc["shapes"][0]["computed"] = {"area_sf": 52.1, "perimeter_lf": 28.9}
    doc["base_rev"] = doc["rev"]
    assert TestClient(main.app).put("/api/projects/p1/canvas/annotations", json=doc).status_code == 200
    r = ws.post(f"{SHAPES}/revise", headers=AGENT,
                json={"shape_id": sid, "verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.4]]})
    assert r.status_code == 200, r.text
    doc = ws.get("/api/projects/p1/canvas/annotations", headers=AGENT).json()
    assert "computed" not in doc["shapes"][0], "stale area must not survive a geometry revise"


def test_revise_of_label_alone_keeps_computed(ws):
    import pdfdoc
    source = store.PROJECTS_DIR / 'p1' / 'source'
    source.mkdir()
    with pdfdoc.open() as pdf:
        pdf.new_page(width=200, height=300)
        pdf.save(source / 'plan.pdf')
    sid = ws.post(SHAPES, headers=AGENT, json={"shapes": [_shape()]}).json()["shape_ids"][0]
    doc = ws.get("/api/projects/p1/canvas/annotations", headers=AGENT).json()
    doc["shapes"][0]["computed"] = {"area_sf": 52.1, "perimeter_lf": 28.9}
    doc["base_rev"] = doc["rev"]
    assert TestClient(main.app).put("/api/projects/p1/canvas/annotations", json=doc).status_code == 200
    saved = ws.get("/api/projects/p1/canvas/annotations", headers=AGENT).json()["shapes"][0]["computed"]
    # Independent 10 ft by 15 ft triangle; save must reject the forged hints.
    assert saved["area_sf"] == pytest.approx(75)
    assert saved["perimeter_lf"] == pytest.approx(25 + 325**.5, abs=1e-6)       # kept at full precision
    response = ws.post(f"{SHAPES}/revise", headers=AGENT, json={"shape_id": sid, "label": "Phase 2"})
    assert response.status_code == 200, response.text
    doc = ws.get("/api/projects/p1/canvas/annotations", headers=AGENT).json()
    assert doc["shapes"][0].get("computed") == saved
    assert doc["shapes"][0]["label"] == "Phase 2"


# ── segment/window intersection (sheet-vectors crop) ─────────────────────────


def test_a_wall_crossing_the_window_is_kept():
    # horizontal wall spanning the whole sheet; window is one room in the middle
    assert _seg_in_box(0.0, 5.0, 100.0, 5.0, 40.0, 0.0, 60.0, 10.0)


def test_a_diagonal_cross_is_kept():
    assert _seg_in_box(0.0, 0.0, 10.0, 10.0, 4.0, 4.0, 6.0, 6.0)


def test_an_endpoint_inside_is_kept():
    assert _seg_in_box(5.0, 5.0, 100.0, 5.0, 0.0, 0.0, 10.0, 10.0)


def test_a_segment_fully_outside_is_dropped():
    assert not _seg_in_box(20.0, 20.0, 30.0, 20.0, 0.0, 0.0, 10.0, 10.0)


def test_a_near_miss_diagonal_is_dropped():
    # passes by the corner without entering
    assert not _seg_in_box(11.0, 0.0, 22.0, 11.0, 0.0, 0.0, 10.0, 10.0)


def test_degenerate_point_segment():
    assert _seg_in_box(5.0, 5.0, 5.0, 5.0, 0.0, 0.0, 10.0, 10.0)
    assert not _seg_in_box(15.0, 15.0, 15.0, 15.0, 0.0, 0.0, 10.0, 10.0)
