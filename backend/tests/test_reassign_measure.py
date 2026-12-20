"""A takeoff never moves to a condition of another measure (W2).

An area outline moved under a linear condition summed on the rail as "768 SF · 175 LF". The canvas refuses the move
(frontend lib/measurePolicy.js reassignBlock); the save refuses it too, for a client that did not: a shape whose
condition changed in this save must be a measure its new condition takes. A shape that stays where it is saves as
before, even an old record that already disagrees (refusing those would lock a project out of saving).
"""
import json

import pytest
from fastapi.testclient import TestClient

import main
import store

ANN = "/api/projects/p1/canvas/annotations"
CONDS = [
    {"id": "area", "finish_tag": "GYP-A", "trade": "drywall", "measure_kind": "area"},
    {"id": "area2", "finish_tag": "GYP-B", "trade": "drywall", "measure_kind": "area"},
    {"id": "lin", "finish_tag": "TRIM-1", "trade": "drywall", "measure_kind": "linear"},
    {"id": "wb", "finish_tag": "WB-1", "flooring_type": "base"},
    {"id": "ct", "finish_tag": "CT-1", "flooring_type": "ceramic"},
]


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    main._REV_CACHE.clear()
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    return TestClient(main.app)


def _shape(sid, cond, role="floor_area"):
    verts = [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]] if role != "linear" else [[0.1, 0.1], [0.3, 0.1]]
    return {"id": sid, "sheet_id": "plan.pdf#1", "condition_id": cond, "measure_role": role, "verts_norm": verts}


def _put(ws, shapes, base_rev=None):
    body = {"sheets": [{"sheet_id": "plan.pdf#1", "units_per_px": 0.25}], "conditions": CONDS, "shapes": shapes}
    if base_rev is not None:
        body["base_rev"] = base_rev
    return ws.put(ANN, json=body)


def _seed(ws, shapes):
    r = _put(ws, shapes)
    assert r.status_code == 200, r.text
    return r.json()["rev"]


def test_an_area_outline_moved_under_a_linear_condition_is_refused(ws):
    rev = _seed(ws, [_shape("s1", "area")])
    r = _put(ws, [_shape("s1", "lin")], rev)
    assert r.status_code == 422, r.text
    detail = json.dumps(r.json())
    assert "TRIM-1" in detail and "LF" in detail and "s1" in detail
    stored = ws.get(ANN).json()
    assert [s["condition_id"] for s in stored["shapes"]] == ["area"]


def test_a_run_moved_under_an_area_condition_or_a_floor_under_base_is_refused(ws):
    rev = _seed(ws, [_shape("r1", "lin", "linear"), _shape("f1", "area")])
    assert _put(ws, [_shape("r1", "area", "linear"), _shape("f1", "area")], rev).status_code == 422
    assert _put(ws, [_shape("r1", "lin", "linear"), _shape("f1", "wb")], rev).status_code == 422


def test_moves_between_conditions_of_the_same_measure_save(ws):
    rev = _seed(ws, [_shape("s1", "area"), _shape("r1", "lin", "linear")])
    r = _put(ws, [_shape("s1", "area2"), _shape("r1", "ct", "linear")], rev)
    assert r.status_code == 200, r.text


def test_a_shape_that_stays_put_saves_even_when_its_record_already_disagrees(ws):
    # an old record: a floor outline already under the linear condition, from before the rule
    main._write_annotations("p1", {"sheets": [{"sheet_id": "plan.pdf#1", "units_per_px": 0.25}], "conditions": CONDS,
                                   "shapes": [_shape("old", "lin")]})
    rev = ws.get(ANN).json()["rev"]
    r = _put(ws, [_shape("old", "lin"), _shape("new", "area")], rev)
    assert r.status_code == 200, r.text


def test_the_agents_revise_cannot_move_its_proposal_to_another_measure(ws, monkeypatch):
    import config
    monkeypatch.setattr(config, "AGENT_TOKEN", "test-agent-token")
    _seed(ws, [])
    agent = TestClient(main.app)
    agent.cookies.clear()
    agent.headers.update({"X-Spline-Agent-Token": "test-agent-token"})
    r = agent.post("/api/projects/p1/canvas/agent-shapes", json={"shapes": [
        {"sheet_id": "plan.pdf#1", "condition_id": "area", "verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3]]}]})
    assert r.status_code == 200, r.text
    sid = r.json()["shape_ids"][0]
    bad = agent.post("/api/projects/p1/canvas/agent-shapes/revise", json={"shape_id": sid, "condition_id": "lin"})
    assert bad.status_code == 422 and "TRIM-1" in bad.text, bad.text
    assert next(s for s in ws.get(ANN).json()["shapes"] if s["id"] == sid)["condition_id"] == "area"
    ok = agent.post("/api/projects/p1/canvas/agent-shapes/revise", json={"shape_id": sid, "condition_id": "area2"})
    assert ok.status_code == 200, ok.text
