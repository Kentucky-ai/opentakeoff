"""Agent write path — append-only proposals + self-withdrawal (#93 + the
iterate-until-right loop).

Contract pinned here:
- both routes are agent-only: a signed-in manager gets 403 — this is the agent's write surface, not a human API;
- append is ADD-ONLY and server-stamped: origin {method mcp_agent_v1, actor
  agent:mcp, reviewed False, frozen proposed_*} is written by the BACKEND — a
  forged client origin is ignored, everything already in the doc rides through;
- geometry is rejected, never clamped: an off-sheet vertex, an unknown
  condition/sheet id, or a 2-vertex polygon is a 422 naming the shape index;
- withdraw removes ONLY the agent's own unreviewed proposals (triple gate) and
  leaves a rejected_proposals tombstone with reject_mode "withdrawn_by_agent"
  — the corpus banks agent self-correction through the same pipeline as a
  human pre-review delete, distinguishable and never conflated;
- the capture layer sees both writes exactly like a canvas PUT (ai_proposal
  rows with the agent actor), because they share the same save seam.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
VERTS = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3]]


def _seed_annotations(tmp, shapes=()):
    doc = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": "plan.pdf#16", "units_per_px": 0.05}],
        "conditions": [{"id": "c1", "finish_tag": "CPT-01", "flooring_type": "carpet"}],
        "shapes": list(shapes),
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
    _seed_annotations(tmp_path)
    c = TestClient(main.app)
    c.cookies.clear()   # the agent calls: agent header only, no human session
    return c, tmp_path


def _append(client, shapes, headers=HDR):
    return client.post("/api/projects/p1/canvas/agent-shapes",
                       json={"shapes": shapes}, headers=headers)


def _withdraw(client, ids, headers=HDR):
    return client.post("/api/projects/p1/canvas/agent-shapes/withdraw",
                       json={"shape_ids": ids}, headers=headers)


# ── auth: agent-only surface ──────────────────────────────────────────────────

def test_append_is_agent_only_even_with_gate_open(ws):
    client, _ = ws
    human = TestClient(main.app)   # a signed-in manager, no agent token
    shape = {"sheet_id": "plan.pdf#16", "condition_id": "c1", "verts_norm": VERTS}
    # a signed-in manager can PUT annotations, but NOT this route
    assert _append(human, [shape], headers={}).status_code == 403
    assert _withdraw(human, ["x"], headers={}).status_code == 403
    assert _append(client, [shape]).status_code == 200


# ── append: server-stamped, add-only ──────────────────────────────────────────

def test_append_stamps_origin_server_side_ignoring_forged_origin(ws):
    client, tmp = ws
    r = _append(client, [{
        "sheet_id": "plan.pdf#16", "condition_id": "c1", "verts_norm": VERTS,
        "label": "BR 304",
        "origin": {"method": "human", "actor": "Pat Manager", "reviewed": True},  # forged
    }])
    assert r.status_code == 200
    body = r.json()
    assert body["proposed"] == 1 and body["pending_review"] is True
    assert body["actor"] == "agent:mcp"
    s = _read_doc(tmp)["shapes"][-1]
    assert s["id"] == body["shape_ids"][0] and s["gid"]
    assert s["label"] == "BR 304"
    o = s["origin"]
    assert o["method"] == "mcp_agent_v1" and o["actor"] == "agent:mcp"
    assert o["reviewed"] is False
    assert o["proposed_verts_norm"] == VERTS and o["proposed_condition_id"] == "c1"


def test_append_never_touches_existing_shapes(ws):
    client, tmp = ws
    ink = {"id": "shp-human", "sheet_id": "plan.pdf#16", "condition_id": "c1",
           "measure_role": "floor_area", "verts_norm": VERTS}
    _seed_annotations(tmp, [ink])
    r = _append(client, [{"sheet_id": "plan.pdf#16", "condition_id": "c1", "verts_norm": VERTS}])
    assert r.status_code == 200
    doc = _read_doc(tmp)
    assert doc["shapes"][0] == ink               # rode through byte-identical
    assert len(doc["shapes"]) == 2
    assert r.json()["shapes_total"] == 2


@pytest.mark.parametrize("shape,needle", [
    ({"sheet_id": "plan.pdf#16", "condition_id": "nope", "verts_norm": VERTS}, "condition_id"),
    ({"sheet_id": "ghost.pdf#1", "condition_id": "c1", "verts_norm": VERTS}, "sheet_id"),
    ({"sheet_id": "plan.pdf#16", "condition_id": "c1",
      "verts_norm": [[0.1, 0.1], [1.4, 0.1], [0.4, 0.3]]}, "off-sheet"),
    ({"sheet_id": "plan.pdf#16", "condition_id": "c1",
      "verts_norm": [[0.1, 0.1], [0.4, 0.3]]}, "at least 3"),
    ({"sheet_id": "plan.pdf#16", "condition_id": "c1", "verts_norm": VERTS,
      "curved": True}, "curved"),
    ({"sheet_id": "plan.pdf#16", "condition_id": "c1", "verts_norm": VERTS,
      "measure_role": "volume"}, "measure_role"),
])
def test_append_rejects_bad_shapes_naming_the_index(ws, shape, needle):
    client, tmp = ws
    r = _append(client, [shape])
    assert r.status_code == 422
    assert "shapes[0]" in r.json()["detail"] and needle in r.json()["detail"]
    assert len(_read_doc(tmp)["shapes"]) == 0    # rejected batch writes nothing


def test_append_banks_ai_proposal_row_with_agent_actor(ws):
    client, tmp = ws
    _append(client, [{"sheet_id": "plan.pdf#16", "condition_id": "c1", "verts_norm": VERTS}])
    rows = [json.loads(l) for l in (tmp / "p1" / "takeoff_labels.jsonl").read_text().splitlines()]
    props = [x for x in rows if x.get("row_type") == "ai_proposal"]
    assert props and props[0]["actor"] == "agent:mcp"


# ── withdraw: triple-gated self-correction ────────────────────────────────────

def test_withdraw_removes_own_pending_and_banks_tombstone(ws):
    client, tmp = ws
    sid = _append(client, [{"sheet_id": "plan.pdf#16", "condition_id": "c1",
                            "verts_norm": VERTS}]).json()["shape_ids"][0]
    r = _withdraw(client, [sid])
    assert r.status_code == 200
    assert r.json()["withdrawn"] == 1 and r.json()["results"][sid] == "withdrawn"
    doc = _read_doc(tmp)
    assert all(s["id"] != sid for s in doc["shapes"])
    t = doc["rejected_proposals"][-1]
    assert t["shape_id"] == sid and t["reject_mode"] == "withdrawn_by_agent"
    assert t["kind"] == "mcp_agent" and t["origin"]["actor"] == "agent:mcp"
    # and the corpus banked the rejection through the standard tombstone path
    rows = [json.loads(l) for l in (tmp / "p1" / "takeoff_labels.jsonl").read_text().splitlines()]
    rej = [x for x in rows if x.get("row_type") == "ai_proposal"
           and x.get("reject_mode") == "withdrawn_by_agent"]
    assert rej and rej[0]["actor"] == "agent:mcp"


def test_withdraw_refuses_human_ink_and_reviewed_proposals(ws):
    client, tmp = ws
    human = {"id": "shp-human", "sheet_id": "plan.pdf#16", "condition_id": "c1",
             "measure_role": "floor_area", "verts_norm": VERTS}
    accepted = {"id": "shp-accepted", "sheet_id": "plan.pdf#16", "condition_id": "c1",
                "measure_role": "floor_area", "verts_norm": VERTS,
                "origin": {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": True}}
    _seed_annotations(tmp, [human, accepted])
    r = _withdraw(client, ["shp-human", "shp-accepted", "shp-ghost"])
    assert r.status_code == 200
    res = r.json()["results"]
    assert res["shp-human"] == "refused_not_agent_proposal"
    assert res["shp-accepted"] == "refused_already_reviewed"
    assert res["shp-ghost"] == "not_found"
    assert r.json()["withdrawn"] == 0
    assert {s["id"] for s in _read_doc(tmp)["shapes"]} == {"shp-human", "shp-accepted"}


# ── revise: the propose→look→fix loop without a withdraw round-trip ──────────

def _revise(client, body, headers=HDR):
    return client.post("/api/projects/p1/canvas/agent-shapes/revise",
                       json=body, headers=headers)


def test_revise_is_agent_only(ws):
    human = TestClient(main.app)   # a signed-in manager, no agent token
    assert _revise(human, {"shape_id": "x", "label": "y"}, headers={}).status_code == 403


def test_revise_moves_geometry_and_refreshes_the_frozen_proposal(ws):
    client, tmp = ws
    sid = _append(client, [{"sheet_id": "plan.pdf#16", "condition_id": "c1",
                            "verts_norm": VERTS, "label": "BR 304"}]).json()["shape_ids"][0]
    v2 = [[0.1, 0.1], [0.25, 0.1], [0.25, 0.3], [0.1, 0.3]]
    r = _revise(client, {"shape_id": sid, "verts_norm": v2})
    assert r.status_code == 200
    body = r.json()
    assert body["revised"] == sid and body["changed"] == ["verts_norm"]
    assert body["agent_edits"] == 1
    s = next(x for x in _read_doc(tmp)["shapes"] if x["id"] == sid)
    assert s["verts_norm"] == v2
    o = s["origin"]
    # the reviewer grades against what they SEE — the final revision, not the draft
    assert o["proposed_verts_norm"] == v2
    assert o["reviewed"] is False and o["actor"] == "agent:mcp"
    assert o["agent_edits"] == 1 and o["revised_ts"]
    assert s["label"] == "BR 304"                 # untouched fields ride through

    # a second revision bumps the tally and keeps refreshing the freeze
    r2 = _revise(client, {"shape_id": sid, "condition_id": "c1", "measure_role": "deduct"})
    assert r2.status_code == 200
    assert r2.json()["agent_edits"] == 2
    s = next(x for x in _read_doc(tmp)["shapes"] if x["id"] == sid)
    assert s["measure_role"] == "deduct"


def test_revise_validates_the_merged_shape_like_a_fresh_proposal(ws):
    client, tmp = ws
    sid = _append(client, [{"sheet_id": "plan.pdf#16", "condition_id": "c1",
                            "verts_norm": VERTS}]).json()["shape_ids"][0]
    # off-sheet geometry is refused, and the shape is untouched
    bad = _revise(client, {"shape_id": sid, "verts_norm": [[0.1, 0.1], [1.4, 0.1], [0.4, 0.3]]})
    assert bad.status_code == 422 and "off-sheet" in bad.json()["detail"]
    # a role flip to floor_area with too few verts is refused as the MERGED shape
    line = _revise(client, {"shape_id": sid, "verts_norm": [[0.1, 0.1], [0.4, 0.3]]})
    assert line.status_code == 422 and "at least 3" in line.json()["detail"]
    # unknown condition
    assert _revise(client, {"shape_id": sid, "condition_id": "nope"}).status_code == 422
    s = next(x for x in _read_doc(tmp)["shapes"] if x["id"] == sid)
    assert s["verts_norm"] == VERTS and s["origin"].get("agent_edits") is None


def test_revise_refuses_ink_reviewed_and_ghosts(ws):
    client, tmp = ws
    human = {"id": "shp-human", "sheet_id": "plan.pdf#16", "condition_id": "c1",
             "measure_role": "floor_area", "verts_norm": VERTS}
    accepted = {"id": "shp-accepted", "sheet_id": "plan.pdf#16", "condition_id": "c1",
                "measure_role": "floor_area", "verts_norm": VERTS,
                "origin": {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": True}}
    _seed_annotations(tmp, [human, accepted])
    assert _revise(client, {"shape_id": "shp-human", "label": "x"}).status_code == 403
    assert _revise(client, {"shape_id": "shp-accepted", "label": "x"}).status_code == 409
    assert _revise(client, {"shape_id": "shp-ghost", "label": "x"}).status_code == 404
    # nothing moved
    doc = _read_doc(tmp)
    assert doc["shapes"][0] == human


def test_revise_empty_patch_is_422(ws):
    client, _ = ws
    sid = _append(client, [{"sheet_id": "plan.pdf#16", "condition_id": "c1",
                            "verts_norm": VERTS}]).json()["shape_ids"][0]
    r = _revise(client, {"shape_id": sid})
    assert r.status_code == 422 and "nothing to revise" in r.json()["detail"]


# ── a floor ring the agent draws goes onto the wall faces like a model room (Office Building A161A, 2026-10-27) ─────────────

def _teeth_ring_norm(fx, fy):
    """A 12 x 10 ft office at (2, 2) ft whose bottom edge bites a floor hatch 0.35 ft deep every foot, in page fractions."""
    x0, y0 = 2.0, 2.0
    pts = [(x0, y0), (x0 + 12, y0), (x0 + 12, y0 + 10)]
    x = 12.0
    while x - 1.0 > 0:
        pts += [(x0 + x - 0.3, y0 + 10), (x0 + x - 0.5, y0 + 9.65), (x0 + x - 0.7, y0 + 10)]
        x -= 1.0
    pts.append((x0, y0 + 10))
    return [[round(px / fx, 6), round(py / fy, 6)] for px, py in pts]


@pytest.fixture
def faces(monkeypatch):
    import floor_edges
    import sheet_image
    # units_per_px 0.05 -> 0.1 ft per pt; a 200 x 150 pt page is 20 x 15 ft
    monkeypatch.setattr(sheet_image, "sheet_page_pt", lambda src, sid: (200.0, 150.0, 0))
    st = floor_edges.Strokes([(2.0, 2, 14), (12.0, 2, 14), (12.5, 2, 14)], [(2.0, 2, 12), (14.0, 2, 12)])
    monkeypatch.setattr(floor_edges, "sheet_strokes", lambda src, sid, fx, fy: st)
    return 20.0, 15.0


def test_a_floor_ring_the_agent_drew_off_a_hatch_goes_onto_the_wall_face(ws, faces):
    # the agent's correction pass re-drew A206 from the model's toothed outline: 41 vertices along the CPT-2 hatch
    client, tmp = ws
    fx, fy = faces
    ring = _teeth_ring_norm(fx, fy)
    r = _append(client, [{"sheet_id": "plan.pdf#16", "condition_id": "c1", "verts_norm": ring, "label": "A206"}])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["straightened"][0]["label"] == "A206"
    assert body["straightened"][0]["vertices"][0] == len(ring) and body["straightened"][0]["vertices"][1] == 4
    s = _read_doc(tmp)["shapes"][-1]
    want = sorted([[0.1, 2 / 15], [0.7, 2 / 15], [0.7, 0.8], [0.1, 0.8]])
    assert all(abs(a - b) < 1e-5 for p, q in zip(sorted(s["verts_norm"]), want) for a, b in zip(p, q))
    assert s["origin"]["proposed_verts_norm"] == s["verts_norm"]    # Accept grades against what was proposed


def test_a_square_agent_ring_and_other_roles_are_left_as_drawn(ws, faces):
    client, tmp = ws
    r = _append(client, [{"sheet_id": "plan.pdf#16", "condition_id": "c1", "verts_norm": VERTS},
                         {"sheet_id": "plan.pdf#16", "condition_id": "c1", "measure_role": "linear",
                          "verts_norm": [[0.1, 0.1], [0.4, 0.1]]}])
    assert r.status_code == 200, r.text
    assert "straightened" not in r.json()
    doc = _read_doc(tmp)["shapes"]
    assert doc[-2]["verts_norm"] == VERTS and doc[-1]["verts_norm"] == [[0.1, 0.1], [0.4, 0.1]]


def test_an_agent_ring_traced_off_the_walls_comes_back_flagged_for_review(ws, faces):
    # 3 in inside every face of the fixture's room (walls at x 2 / 14, y 2 / 12): the reply says so, it is not hidden
    client, tmp = ws
    fx, fy = faces
    ring = [[round(x / fx, 6), round(y / fy, 6)] for x, y in ((2.25, 2.25), (13.75, 2.25), (13.75, 11.75), (2.25, 11.75))]
    r = _append(client, [{"sheet_id": "plan.pdf#16", "condition_id": "c1", "verts_norm": ring, "label": "A207"}])
    assert r.status_code == 200, r.text
    review = r.json()["review"]
    assert review[0]["label"] == "A207" and review[0]["off_in"] == 3.0
    assert "traced off the wall line by about 3 in" in review[0]["review"]


def test_a_single_page_sheet_is_one_sheet_with_or_without_its_page_suffix(ws):
    """"A101.pdf" and "A101.pdf#1" are the same page: a shape sent under either lands on the annotations doc's own key and
    is never refused as an unknown sheet_id."""
    client, root = ws
    doc = _read_doc(root)
    doc["sheets"] = [{"sheet_id": "A101.pdf#1", "units_per_px": 0.05}]
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = _append(client, [{"sheet_id": "A101.pdf", "condition_id": "c1", "verts_norm": VERTS}])
    assert r.status_code == 200, r.text
    assert [s["sheet_id"] for s in _read_doc(root)["shapes"]] == ["A101.pdf#1"]
    doc = _read_doc(root)
    doc["sheets"] = [{"sheet_id": "A101.pdf", "units_per_px": 0.05}]
    doc["shapes"] = []
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    assert _append(client, [{"sheet_id": "A101.pdf#1", "condition_id": "c1", "verts_norm": VERTS}]).status_code == 200
    assert [s["sheet_id"] for s in _read_doc(root)["shapes"]] == ["A101.pdf"]
    bad = _append(client, [{"sheet_id": "A101.pdf#2", "condition_id": "c1", "verts_norm": VERTS}])
    assert bad.status_code == 422 and "unknown sheet_id" in bad.text           # page 2 is a different sheet
