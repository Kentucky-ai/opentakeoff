"""Agent write path — condition build-up proposals (#91).

Contract pinned here, mirroring test_agent_shapes.py's shapes contract:
- both routes are agent-only (403 for a signed-in human, 401 for anonymous);
- propose is add/remove/patch as PENCIL, never ink: an add appends a new row
  stamped origin {method mcp_agent_v1, actor agent:mcp, reviewed False, op};
  a remove/patch marks the EXISTING row pending without deleting or applying
  anything — only Accept (a human, client-side) actually mutates the row;
- validated all-or-nothing: a bad op anywhere 422s/404s/409s the WHOLE
  request before anything is written;
- withdraw removes ONLY the agent's own unreviewed proposals (triple gate):
  a withdrawn add is deleted outright, a withdrawn remove/patch just clears
  the pending origin back to the row's prior state.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}


def _seed_annotations(tmp, buildup=()):
    doc = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": "plan.pdf#16", "units_per_px": 0.05}],
        "conditions": [{"id": "c1", "finish_tag": "CPT-01", "flooring_type": "carpet",
                         "buildup": list(buildup)}],
        "shapes": [],
    }
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(doc))
    return doc


def _read_cond(tmp):
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    return doc["conditions"][0]


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    _seed_annotations(tmp_path, buildup=[
        {"key": "bld-1", "item": "Broadloom Carpet Labor", "role": "labor", "unit": "sy", "basis": "area_sf"},
        {"key": "bld-2", "item": "Traxx tack strip", "role": "trim", "unit": "lf", "basis": "perimeter_lf"},
    ])
    c = TestClient(main.app)
    c.cookies.clear()   # the agent calls: agent header only, no human session
    return c, tmp_path


def _propose(client, body, headers=HDR):
    return client.post("/api/projects/p1/canvas/propose-condition-edit", json=body, headers=headers)


def _withdraw(client, condition_id, keys, headers=HDR):
    return client.post("/api/projects/p1/canvas/propose-condition-edit/withdraw",
                       json={"condition_id": condition_id, "keys": keys}, headers=headers)


# ── auth: agent-only surface ──────────────────────────────────────────────────

def test_propose_and_withdraw_are_agent_only(ws):
    client, _ = ws
    human = TestClient(main.app)   # a signed-in manager, no agent token
    assert _propose(human, {"condition_id": "c1", "add": [{"item": "Foo"}]}, headers={}).status_code == 403
    assert _withdraw(human, "c1", ["bld-1"], headers={}).status_code == 403
    assert _propose(client, {"condition_id": "c1", "add": [{"item": "Foo"}]}, headers={}).status_code == 401
    assert _withdraw(client, "c1", ["bld-1"], headers={}).status_code == 401
    assert _propose(client, {"condition_id": "c1", "add": [{"item": "Foo"}]}).status_code == 200


# ── add: pending row, never ink ────────────────────────────────────────────────

def test_add_appends_pending_row_not_ink(ws):
    client, tmp = ws
    r = _propose(client, {"condition_id": "c1", "add": [
        {"item": "NuBroadlok Broadloom Adhesive", "role": "adhesive", "unit": "gal", "coverage": 72},
    ]})
    assert r.status_code == 200
    body = r.json()
    assert len(body["proposed"]["added"]) == 1
    new_key = body["proposed"]["added"][0]
    cond = _read_cond(tmp)
    row = next(x for x in cond["buildup"] if x["key"] == new_key)
    assert row["item"] == "NuBroadlok Broadloom Adhesive" and row["coverage"] == 72
    assert row["origin"]["reviewed"] is False and row["origin"]["op"] == "add"
    assert row["origin"]["actor"] == "agent:mcp" and row["origin"]["method"] == "mcp_agent_v1"
    # still 3 rows total — the original 2 untouched, the proposal is additive
    assert len(cond["buildup"]) == 3


def test_add_rejects_blank_item(ws):
    client, _ = ws
    r = _propose(client, {"condition_id": "c1", "add": [{"item": "  "}]})
    assert r.status_code == 422


@pytest.mark.parametrize("op", [{"add": [{"item": "Carpet tile", "waste_pct": 5.0}]},
                                {"patch": [{"key": "bld-2", "fields": {"waste_pct": 5.0}}]},
                                {"patch": [{"key": "bld-2", "fields": {"waste_pct": -0.1}}]}])
def test_waste_over_100_percent_is_refused(ws, op):
    # waste_pct is a fraction: 5.0 is 500% (flooring trade check 2026-11-21: 500% was taken and priced the finish 6x)
    client, tmp = ws
    before = _read_cond(tmp)
    r = _propose(client, {"condition_id": "c1", **op})
    assert r.status_code == 422 and "waste_pct" in r.text
    assert _read_cond(tmp) == before


# ── remove: marks pending, does NOT delete ─────────────────────────────────────

def test_remove_marks_pending_row_survives(ws):
    client, tmp = ws
    r = _propose(client, {"condition_id": "c1", "remove": ["bld-2"]})
    assert r.status_code == 200
    assert r.json()["proposed"]["marked_remove"] == ["bld-2"]
    cond = _read_cond(tmp)
    assert len(cond["buildup"]) == 2   # still there
    row = next(x for x in cond["buildup"] if x["key"] == "bld-2")
    assert row["origin"]["reviewed"] is False and row["origin"]["op"] == "remove"


def test_remove_unknown_key_404s_whole_request(ws):
    client, tmp = ws
    r = _propose(client, {"condition_id": "c1", "remove": ["bld-1", "bld-nope"]})
    assert r.status_code == 404
    # all-or-nothing: bld-1 must NOT have been marked either
    cond = _read_cond(tmp)
    assert "origin" not in cond["buildup"][0]


def test_remove_already_pending_conflicts(ws):
    client, _ = ws
    _propose(client, {"condition_id": "c1", "remove": ["bld-1"]})
    r = _propose(client, {"condition_id": "c1", "remove": ["bld-1"]})
    assert r.status_code == 409


# ── patch: marks pending with the proposed fields, does NOT apply them ────────

def test_patch_marks_pending_without_applying(ws):
    client, tmp = ws
    r = _propose(client, {"condition_id": "c1", "patch": [
        {"key": "bld-1", "fields": {"waste_pct": 0.1, "spec": "verify"}},
    ]})
    assert r.status_code == 200
    assert r.json()["proposed"]["marked_patch"] == ["bld-1"]
    cond = _read_cond(tmp)
    row = next(x for x in cond["buildup"] if x["key"] == "bld-1")
    # unapplied — the live value is untouched, the proposal rides in origin.patch
    assert row.get("waste_pct") != 0.1
    assert row["origin"]["op"] == "patch" and row["origin"]["patch"] == {"waste_pct": 0.1, "spec": "verify"}


def test_patch_rejects_unknown_field(ws):
    client, _ = ws
    r = _propose(client, {"condition_id": "c1", "patch": [{"key": "bld-1", "fields": {"price": 5}}]})
    assert r.status_code == 422


def test_propose_unknown_condition_404s(ws):
    client, _ = ws
    r = _propose(client, {"condition_id": "c-nope", "add": [{"item": "Foo"}]})
    assert r.status_code == 404


def test_propose_empty_body_422s(ws):
    client, _ = ws
    assert _propose(client, {"condition_id": "c1"}).status_code == 422


# ── withdraw: agent's own pending proposals only ───────────────────────────────

def test_withdraw_add_deletes_the_row(ws):
    client, tmp = ws
    added_key = _propose(client, {"condition_id": "c1", "add": [{"item": "Foo"}]}).json()["proposed"]["added"][0]
    r = _withdraw(client, "c1", [added_key])
    assert r.status_code == 200 and r.json()["results"][added_key] == "withdrawn"
    cond = _read_cond(tmp)
    assert not any(x["key"] == added_key for x in cond["buildup"])
    assert len(cond["buildup"]) == 2   # back to the original two
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    tomb = next(t for t in doc["removed_buildup"] if t["key"] == added_key)
    assert tomb["cond_id"] == "c1" and tomb["actor"] == "agent:mcp"
    # A stale browser PUT must not resurrect the withdrawn proposal.
    stale = dict(doc)
    stale["base_rev"] = doc["rev"]
    stale["removed_buildup"] = []
    stale["conditions"][0]["buildup"].append({"key": added_key, "item": "Foo"})
    response = TestClient(main.app).put("/api/projects/p1/canvas/annotations", json=stale)
    assert response.status_code == 200
    assert not any(x["key"] == added_key for x in _read_cond(tmp)["buildup"])


def test_withdraw_remove_reverts_the_row(ws):
    client, tmp = ws
    _propose(client, {"condition_id": "c1", "remove": ["bld-2"]})
    r = _withdraw(client, "c1", ["bld-2"])
    assert r.status_code == 200 and r.json()["results"]["bld-2"] == "withdrawn"
    cond = _read_cond(tmp)
    row = next(x for x in cond["buildup"] if x["key"] == "bld-2")
    assert "origin" not in row   # exactly as it was before the proposal


def test_withdraw_refuses_non_agent_row(ws):
    client, tmp = ws
    # bld-1 has no origin at all (ordinary human/recipe row)
    r = _withdraw(client, "c1", ["bld-1"])
    assert r.status_code == 200
    assert r.json()["results"]["bld-1"] == "refused_not_agent_proposal"
    cond = _read_cond(tmp)
    assert any(x["key"] == "bld-1" for x in cond["buildup"])   # untouched, still there


def test_withdraw_refuses_already_reviewed(ws):
    client, tmp = ws
    _propose(client, {"condition_id": "c1", "remove": ["bld-1"]})
    cond = _read_cond(tmp)
    row = next(x for x in cond["buildup"] if x["key"] == "bld-1")
    row["origin"]["reviewed"] = True   # simulate Accept having already run
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    doc["conditions"][0] = cond
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = _withdraw(client, "c1", ["bld-1"])
    assert r.json()["results"]["bld-1"] == "refused_already_reviewed"


def test_withdraw_unknown_key_is_not_found(ws):
    client, _ = ws
    r = _withdraw(client, "c1", ["bld-nope"])
    assert r.status_code == 200 and r.json()["results"]["bld-nope"] == "not_found"


@pytest.mark.parametrize("buildup", ["missing", None, []])
def test_withdraw_empty_condition_is_a_read_only_noop(ws, buildup):
    client, tmp = ws
    path = tmp / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(path.read_text())
    if buildup == "missing":
        doc["conditions"][0].pop("buildup")
    else:
        doc["conditions"][0]["buildup"] = buildup
    path.write_text(json.dumps(doc))
    before = path.read_bytes()
    response = _withdraw(client, "c1", ["nonexistent"])
    assert response.status_code == 200
    assert response.json()["withdrawn"] == 0
    assert response.json()["results"] == {"nonexistent": "not_found"}
    assert response.json()["buildup"] == []
    assert path.read_bytes() == before


def test_manual_qty_is_a_proposable_field(ws):
    """The agent can state a manual row's quantity — as a patch on an existing row
    and on a new row — and it rides the row like any other field (2026-09-23)."""
    client, tmp = ws
    _seed_annotations(tmp, buildup=[{"key": "r1", "item": "Schluter JOLLY", "role": "trim",
                                     "unit": "lf", "basis": "manual"}])
    r = client.post("/api/projects/p1/canvas/propose-condition-edit", headers=HDR, json={
        "condition_id": "c1",
        "patch": [{"key": "r1", "fields": {"manual_qty": 119}}],
        "add": [{"item": "Nosing end caps", "role": "trim", "unit": "ea", "basis": "manual", "manual_qty": 10}],
    })
    assert r.status_code == 200, r.text
    rows = {x["key"]: x for x in r.json()["buildup"]}
    assert rows["r1"]["origin"]["patch"] == {"manual_qty": 119}
    added = next(x for x in r.json()["buildup"] if x["item"] == "Nosing end caps")
    assert added["manual_qty"] == 10 and added["basis"] == "manual"


def test_the_rationale_rides_each_pending_row(ws):
    # review 2026-12-03: propose_condition_edit dropped its rationale
    import agent_tools
    from agent_runtime.validation import normalize_arguments
    client, tmp = ws
    r = _propose(client, {"condition_id": "c1", "add": [{"item": "Seam sealer", "role": "sundry", "unit": "ea", "basis": "count"}],
                          "patch": [{"key": "bld-2", "fields": {"waste_pct": 0.05}}], "rationale": "spec 09 68 13 2.3"})
    assert r.status_code == 200, r.text
    assert r.json()["rationale"] == "spec 09 68 13 2.3"
    rows = _read_cond(tmp)["buildup"]
    pending = [row for row in rows if (row.get("origin") or {}).get("reviewed") is False]
    assert len(pending) == 2 and {row["origin"].get("rationale") for row in pending} == {"spec 09 68 13 2.3"}
    _, notes = normalize_arguments(agent_tools.BY_NAME["propose_condition_edit"]["input_schema"],
                                   {"condition_id": "c1", "rationale": "x"})
    assert notes == []
