"""Agent verdict endpoints — the machine half of the approval family, server-side.

The structural guarantee this file exists to pin: `actor` is the string literal
"agent" at the ONE line that constructs the record — there is no actor input
anywhere on this path, so no argument can mint the estimator's APPROVED seal,
and the estimator's ink can never be lifted from here (403). Also pinned:

- one agent mark per shape (409 — delete_verdict to re-sign);
- the anchor is the Python port of mcp/anchor.js verdictAnchor: area shapes get
  the ring's AREA centroid (an L-room's average vertex sits outside the room),
  linear gets the true on-path midpoint, count gets its own point;
- the stored record passes lib/approvals.js sanitizeApprovals' field contract
  (apr- id, actor, sheet_id, at pair, ts) so the canvas load gate accepts it;
- off-sheet `at` rejected, never clamped; unknown sheet 422 / shape 404.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}

# an L-shaped room: the average of the vertices lands OUTSIDE the L; the area
# centroid stays inside — the exact case the anchor rule exists for
L_RING = [[0.1, 0.1], [0.5, 0.1], [0.5, 0.3], [0.3, 0.3], [0.3, 0.5], [0.1, 0.5]]


def _seed(tmp, shapes=(), approvals=()):
    doc = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": "plan.pdf#16", "units_per_px": 0.05},
                   {"sheet_id": "plan.pdf#17", "units_per_px": 0.05}],
        "conditions": [{"id": "c1", "finish_tag": "CPT-01", "flooring_type": "carpet"}],
        "shapes": list(shapes), "approvals": list(approvals),
    }
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(doc))
    return doc


def _read_doc(tmp):
    return json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    _seed(tmp_path, shapes=[
        {"id": "s-room", "sheet_id": "plan.pdf#16", "condition_id": "c1",
         "measure_role": "floor_area", "verts_norm": L_RING},
        {"id": "s-run", "sheet_id": "plan.pdf#16", "condition_id": "c1",
         "measure_role": "linear", "verts_norm": [[0.1, 0.8], [0.5, 0.8], [0.5, 0.9]]},
    ])
    c = TestClient(main.app)
    c.cookies.clear()   # the agent calls: agent header only, no human session
    return c, tmp_path


def _mark(client, body, headers=HDR):
    return client.post("/api/projects/p1/canvas/agent-verdicts", json=body, headers=headers)


def _withdraw(client, body, headers=HDR):
    return client.post("/api/projects/p1/canvas/agent-verdicts/withdraw", json=body, headers=headers)


def _inside_L(pt):
    x, y = pt
    return (0.1 <= x <= 0.5 and 0.1 <= y <= 0.3) or (0.1 <= x <= 0.3 and 0.1 <= y <= 0.5)


def test_verdicts_are_agent_only(ws):
    client, _ = ws
    body = {"sheet_id": "plan.pdf#16", "at": [0.5, 0.5]}
    human = TestClient(main.app)   # a signed-in manager, no agent token
    assert _mark(human, body, headers={}).status_code == 403
    assert _withdraw(human, {"approval_id": "apr-x"}, headers={}).status_code == 403
    assert _mark(client, body, headers={}).status_code == 401   # anonymous


def test_actor_is_a_literal_and_the_record_passes_the_load_gate(ws):
    client, tmp = ws
    # no actor argument exists; try to smuggle one anyway — it must be ignored
    r = _mark(client, {"sheet_id": "plan.pdf#16", "shape_id": "s-room",
                       "actor": "estimator", "note": "x" * 200})
    assert r.status_code == 200
    v = r.json()["verdict"]
    assert v["actor"] == "agent"
    assert v["id"].startswith("apr-") and v["ts"] and v["sheet_id"] == "plan.pdf#16"
    assert v["shape_id"] == "s-room"
    assert len(v["note"]) == 140                       # sliced, mirroring the tool
    assert isinstance(v["at"], list) and len(v["at"]) == 2
    (stored,) = _read_doc(tmp)["approvals"]
    assert stored == v                                 # byte-identical persistence


def test_area_anchor_is_the_area_centroid_not_the_vertex_average(ws):
    client, _ = ws
    r = _mark(client, {"sheet_id": "plan.pdf#16", "shape_id": "s-room"})
    at = r.json()["verdict"]["at"]
    assert _inside_L(at), f"anchor {at} must land INSIDE the L"
    # exact hand arithmetic: rect [0.1-0.5]×[0.1-0.3] (A=.08, c=(.3,.2)) +
    # rect [0.1-0.3]×[0.3-0.5] (A=.04, c=(.2,.4)) → centroid (4/15, 4/15).
    # The vertex AVERAGE is (0.3, 0.3) — the notch corner — so an
    # average-implementation fails this pin while the area centroid passes.
    assert abs(at[0] - 4 / 15) < 1e-6 and abs(at[1] - 4 / 15) < 1e-6


def test_linear_anchor_is_the_on_path_midpoint(ws):
    client, _ = ws
    at = _mark(client, {"sheet_id": "plan.pdf#16", "shape_id": "s-run"}).json()["verdict"]["at"]
    # path length 0.4 + 0.1 → midpoint 0.25 along = [0.35, 0.8]
    assert abs(at[0] - 0.35) < 1e-6 and abs(at[1] - 0.8) < 1e-6


def test_one_mark_per_shape_409(ws):
    client, _ = ws
    assert _mark(client, {"sheet_id": "plan.pdf#16", "shape_id": "s-room"}).status_code == 200
    r = _mark(client, {"sheet_id": "plan.pdf#16", "shape_id": "s-room"})
    assert r.status_code == 409 and "one mark per" in r.json()["detail"]


def test_wrong_sheet_unknown_shape_offsheet_at(ws):
    client, _ = ws
    r = _mark(client, {"sheet_id": "plan.pdf#17", "shape_id": "s-room"})
    assert r.status_code == 422 and "is on sheet" in r.json()["detail"]
    assert _mark(client, {"sheet_id": "plan.pdf#16", "shape_id": "s-gone"}).status_code == 404
    r = _mark(client, {"sheet_id": "plan.pdf#16", "at": [1.5, 0.5]})
    assert r.status_code == 422 and "off-sheet" in r.json()["detail"]
    assert _mark(client, {"sheet_id": "plan.pdf#16"}).status_code == 422


def test_withdraw_lifts_own_mark_and_refuses_the_estimators_seal(ws):
    client, tmp = ws
    apr_id = _mark(client, {"sheet_id": "plan.pdf#16", "shape_id": "s-room"}).json()["verdict"]["id"]
    # seed the estimator's ink beside it
    doc = _read_doc(tmp)
    doc["approvals"].append({"id": "apr-human", "actor": "estimator", "ts": "t",
                             "sheet_id": "plan.pdf#16", "at": [0.2, 0.2]})
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))

    r = _withdraw(client, {"approval_id": "apr-human"})
    assert r.status_code == 403 and "human's ink" in r.json()["detail"]
    r = _withdraw(client, {"approval_id": apr_id})
    assert r.status_code == 200 and r.json()["deleted"]["id"] == apr_id
    assert r.json()["verdict_count"] == 0
    left = _read_doc(tmp)["approvals"]
    assert [a["id"] for a in left] == ["apr-human"]     # the seal survives, untouched
    assert _withdraw(client, {"approval_id": "apr-gone"}).status_code == 404


def test_a_shape_names_its_own_sheet_and_the_schema_says_so(ws):
    # review 2026-12-03: mark_verdict required sheet_id though a shape_id names its sheet, and the schema did not say
    # that a bare point needs one
    import agent_tools
    client, _ = ws
    r = _mark(client, {"shape_id": "s-room"})
    assert r.status_code == 200, r.text
    assert r.json()["verdict"]["sheet_id"] == "plan.pdf#16"
    assert _mark(client, {"at": [0.5, 0.5]}).status_code == 422
    schema = agent_tools.BY_NAME["mark_verdict"]["input_schema"]
    assert not schema.get("required") and "sheet_id" in schema["properties"]["at"]["description"]
