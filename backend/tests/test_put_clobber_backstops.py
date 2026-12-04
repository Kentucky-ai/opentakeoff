"""Server-side backstops on the whole-document annotations PUT (2026-08-17).

The client-side merge (annReconcile) is the first line; these guards hold when
the client doesn't — a stale tab, an old client, an import replay. One evening's
takeoffs hit all three failure shapes:

- a stale tab's PUT RESURRECTED proposals the agent had withdrawn (and the
  agent's re-proposals then read as duplicates);
- the same PUT arrived without the ``rejected_proposals`` it never learned,
  ERASING the withdrawal tombstones — the only evidence of the first guard;
- a condition serialized by a session that never opened the Roll panel arrived
  without ``roll_setup``, WIPING the spec an agent had configured.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store

TOKEN = "test-agent-token"
AGENT = {"X-Spline-Agent-Token": TOKEN}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    return TestClient(main.app)


ANN = "/api/projects/p1/canvas/annotations"
SHAPES = "/api/projects/p1/canvas/agent-shapes"


def _agent():
    """The MCP agent: token header and no human session (a cookie would win)."""
    c = TestClient(main.app)
    c.cookies.clear()
    c.headers.update(AGENT)
    return c


def _seed(client):
    body = {"sheets": [{"sheet_id": "plan.pdf#1", "units_per_px": 0.25}],
            "conditions": [{"id": "cnd-1", "finish_tag": "CPT-1", "flooring_type": "carpet"}],
            "shapes": []}
    r = client.put(ANN, json=body)
    assert r.status_code == 200, r.text
    return r.json()["rev"]


def _propose(client, verts=((0.1, 0.1), (0.2, 0.1), (0.2, 0.2))):
    r = _agent().post(SHAPES, json={
        "shapes": [{"sheet_id": "plan.pdf#1", "condition_id": "cnd-1",
                    "measure_role": "floor_area",
                    "verts_norm": [list(v) for v in verts]}]})
    assert r.status_code == 200, r.text
    return r.json()["shape_ids"][0]


def _withdraw(client, sid):
    r = _agent().post(f"{SHAPES}/withdraw", json={"shape_ids": [sid]})
    assert r.status_code == 200 and r.json()["results"][sid] == "withdrawn", r.text


def _doc(client):
    return client.get(ANN).json()


def test_a_withdrawn_pencil_cannot_ride_back_in(ws):
    _seed(ws)
    sid = _propose(ws)
    stale = _doc(ws)                      # tab's copy: still holds the pencil
    _withdraw(ws, sid)
    cur = _doc(ws)
    # the stale tab merges nothing, retries at the fresh rev (the legal clobber)
    stale["base_rev"] = cur["rev"]
    r = ws.put(ANN, json=stale)
    assert r.status_code == 200, r.text
    assert r.json().get("dropped_withdrawn") == 1
    after = _doc(ws)
    assert sid not in [s["id"] for s in after["shapes"]], "withdrawn stays withdrawn"


def test_tombstones_survive_a_put_that_never_learned_them(ws):
    _seed(ws)
    sid = _propose(ws)
    _withdraw(ws, sid)
    cur = _doc(ws)
    assert cur.get("rejected_proposals"), "precondition: the withdrawal tombstoned"
    naked = {k: v for k, v in cur.items() if k != "rejected_proposals"}
    naked["base_rev"] = cur["rev"]
    r = ws.put(ANN, json=naked)
    assert r.status_code == 200, r.text
    after = _doc(ws)
    tombs = after.get("rejected_proposals") or []
    assert [t["shape_id"] for t in tombs] == [sid], "the tombstone persists with the doc"


def test_an_accepted_shape_with_a_recycled_id_is_not_stripped(ws):
    # the guard keys on the incoming copy still being a PENCIL and the id being
    # gone server-side; an accepted (reviewed) shape is ink and always lands
    _seed(ws)
    sid = _propose(ws)
    _withdraw(ws, sid)
    cur = _doc(ws)
    ink = {"id": sid, "sheet_id": "plan.pdf#1", "condition_id": "cnd-1",
           "measure_role": "floor_area", "verts_norm": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]],
           "origin": {"actor": "agent:mcp", "method": "mcp_agent_v1", "reviewed": True}}
    body = {**cur, "shapes": [ink], "base_rev": cur["rev"]}
    r = ws.put(ANN, json=body)
    assert r.status_code == 200
    assert "dropped_withdrawn" not in r.json()
    assert [s["id"] for s in _doc(ws)["shapes"]] == [sid]


def test_a_condition_without_roll_setup_does_not_wipe_the_stored_one(ws):
    _seed(ws)
    rs = {"roll_width_ft": 6, "roll_length_ft": 100, "seam_allowance_in": 3,
          "wall_overage_in": 2, "doorway_overage_in": 2, "direction": "auto",
          "price_unit": "sy"}
    r = _agent().post("/api/projects/p1/canvas/roll-setup",
                      json={"condition_id": "cnd-1", "roll_setup": rs})
    assert r.status_code == 200, r.text
    cur = _doc(ws)
    stale_cond = {"id": "cnd-1", "finish_tag": "CPT-1", "flooring_type": "carpet"}
    body = {**cur, "conditions": [stale_cond], "base_rev": cur["rev"]}
    assert ws.put(ANN, json=body).status_code == 200
    after = _doc(ws)
    assert after["conditions"][0].get("roll_setup") == rs, "the spec survives the stale PUT"


def test_an_explicit_roll_setup_edit_still_lands(ws):
    _seed(ws)
    rs = {"roll_width_ft": 6, "roll_length_ft": 100, "seam_allowance_in": 3,
          "wall_overage_in": 2, "doorway_overage_in": 2, "direction": "auto",
          "price_unit": "sy"}
    _agent().post("/api/projects/p1/canvas/roll-setup",
                  json={"condition_id": "cnd-1", "roll_setup": rs})
    cur = _doc(ws)
    edited = dict(cur["conditions"][0])
    edited["roll_setup"] = {**rs, "roll_width_ft": 12}
    body = {**cur, "conditions": [edited], "base_rev": cur["rev"]}
    assert ws.put(ANN, json=body).status_code == 200
    assert _doc(ws)["conditions"][0]["roll_setup"]["roll_width_ft"] == 12


def test_agent_write_warns_while_a_canvas_session_is_live(ws):
    _seed(ws)
    cur = _doc(ws)
    ws.put(ANN, json={**cur, "session": {"id": "ses_x"}, "base_rev": cur["rev"]})
    r = _agent().post(SHAPES, json={"shapes": [{
        "sheet_id": "plan.pdf#1", "condition_id": "cnd-1",
        "measure_role": "floor_area", "verts_norm": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]]}]})
    assert r.status_code == 200, r.text
    assert r.json().get("canvas_session_live") is True
    assert "canvas tab" in r.json().get("warning", "")


def test_agent_write_stays_quiet_with_no_recent_canvas_save(ws):
    _seed(ws)   # the seed PUT carries no session dict → no heartbeat stamped
    r = _agent().post(SHAPES, json={"shapes": [{
        "sheet_id": "plan.pdf#1", "condition_id": "cnd-1",
        "measure_role": "floor_area", "verts_norm": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]]}]})
    assert r.status_code == 200
    assert "canvas_session_live" not in r.json()


def test_an_agent_whole_doc_put_does_not_stamp_the_heartbeat(ws):
    _seed(ws)
    cur = _doc(ws)
    r = _agent().put(ANN,
                     json={**cur, "session": {"id": "ses_agent"}, "base_rev": cur["rev"]})
    assert r.status_code == 200
    assert "last_canvas_put_ts" not in (_doc(ws).get("session") or {})


# ── removed build-up rows stay removed ──────────────────────────────────────

ROW_A = {"key": "bld-a", "item": "Ultrabond ECO 399", "role": "adhesive", "unit": "gal", "basis": "area_sf"}
ROW_B = {"key": "bld-b", "item": "Shaw 4200", "role": "adhesive", "unit": "gal", "basis": "area_sf"}


def _seed_rows(client):
    body = {"sheets": [{"sheet_id": "plan.pdf#1", "units_per_px": 0.25}],
            "conditions": [{"id": "cnd-1", "finish_tag": "LVP-1", "flooring_type": "lvt", "buildup": [ROW_A, ROW_B]}],
            "shapes": []}
    r = client.put(ANN, json=body)
    assert r.status_code == 200, r.text
    return r.json()["rev"]


def test_a_removed_row_cannot_ride_back_in_from_a_stale_tab(ws):
    _seed_rows(ws)
    stale = _doc(ws)                       # tab B: still holds both rows
    cur = _doc(ws)                         # tab A removes ECO 399 and tombstones it
    cur["conditions"][0]["buildup"] = [ROW_B]
    cur["removed_buildup"] = [{"cond_id": "cnd-1", "key": "bld-a", "removed_ts": "t", "actor": "human:accept"}]
    cur["base_rev"] = cur["rev"]
    r = ws.put(ANN, json=cur)
    assert r.status_code == 200, r.text
    # tab B saves at the fresh rev with the row it never saw removed and no tombstones
    stale["base_rev"] = r.json()["rev"]
    r = ws.put(ANN, json=stale)
    assert r.status_code == 200, r.text
    assert r.json().get("dropped_removed_rows") == 1
    after = _doc(ws)
    assert [x["key"] for x in after["conditions"][0]["buildup"]] == ["bld-b"], "removed stays removed"
    assert [t["key"] for t in after["removed_buildup"]] == ["bld-a"], "the tombstone persists with the doc"


def test_row_tombstones_union_across_sessions(ws):
    _seed_rows(ws)
    cur = _doc(ws)
    cur["conditions"][0]["buildup"] = [ROW_B]
    cur["removed_buildup"] = [{"cond_id": "cnd-1", "key": "bld-a", "removed_ts": "t1"}]
    cur["base_rev"] = cur["rev"]
    assert ws.put(ANN, json=cur).status_code == 200
    other = _doc(ws)                       # a second session removes the other row
    other["conditions"][0]["buildup"] = []
    other["removed_buildup"] = [{"cond_id": "cnd-1", "key": "bld-b", "removed_ts": "t2"}]   # sends only its own
    other["base_rev"] = other["rev"]
    assert ws.put(ANN, json=other).status_code == 200
    after = _doc(ws)
    assert sorted(t["key"] for t in after["removed_buildup"]) == ["bld-a", "bld-b"]
    assert after["conditions"][0]["buildup"] == []


def test_a_doc_without_row_tombstones_round_trips_without_the_key(ws):
    _seed_rows(ws)
    cur = _doc(ws)
    cur["base_rev"] = cur["rev"]
    assert ws.put(ANN, json=cur).status_code == 200
    assert "removed_buildup" not in _doc(ws)


def _tombstone(cid):
    ann = main._read_annotations("p1")
    ann["conditions"] = [c for c in ann.get("conditions") or [] if c.get("id") != cid]
    ann["removed_conditions"] = [cid]
    main._write_annotations("p1", ann)


def test_a_removed_condition_cannot_ride_back_in_from_a_stale_tab(ws):
    """UI review 2026-12-04: removed conditions came back a minute later from an open canvas tab."""
    rev = _seed(ws)
    stale = _doc(ws)
    stale["conditions"].append({"id": "cnd-2", "finish_tag": "EL-1", "flooring_type": "other"})
    stale["base_rev"] = rev
    r = ws.put(ANN, json=stale)
    assert r.status_code == 200, r.text
    stale = _doc(ws)                                  # the open tab holds cnd-2
    _tombstone("cnd-2")                               # remove-condition / a run's empty-condition cleanup
    stale["base_rev"] = _doc(ws)["rev"]
    stale.pop("removed_conditions", None)
    r = ws.put(ANN, json=stale)
    assert r.status_code == 200, r.text
    after = _doc(ws)
    assert [c["id"] for c in after["conditions"]] == ["cnd-1"], "removed stays removed"
    assert after["removed_conditions"] == ["cnd-2"], "the tombstone persists with the doc"


def test_a_tombstoned_condition_with_shapes_under_it_is_kept(ws):
    rev = _seed(ws)
    _tombstone("cnd-1")
    body = {"sheets": [{"sheet_id": "plan.pdf#1", "units_per_px": 0.25}],
            "conditions": [{"id": "cnd-1", "finish_tag": "CPT-1", "flooring_type": "carpet"}],
            "shapes": [{"id": "s1", "sheet_id": "plan.pdf#1", "condition_id": "cnd-1", "type": "polygon",
                        "verts_norm": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]]}],
            "base_rev": _doc(ws)["rev"]}
    r = ws.put(ANN, json=body)
    assert r.status_code == 200, r.text
    assert [c["id"] for c in _doc(ws)["conditions"]] == ["cnd-1"], "a condition a shape still uses is never dropped"


def test_a_condition_a_run_created_and_left_empty_is_removed_at_the_end(ws):
    """24 empty electrical conditions came back on every run (2026-12-04)."""
    from types import SimpleNamespace
    from procedures import engine
    _seed(ws)
    ann = main._read_annotations("p1")
    ann["conditions"] += [{"id": "cnd-used", "finish_tag": "EL-A"}, {"id": "cnd-empty", "finish_tag": "P-925"}]
    ann["shapes"] = [{"id": "s1", "sheet_id": "plan.pdf#1", "condition_id": "cnd-used", "type": "count", "verts_norm": [[0.1, 0.1]]}]
    main._write_annotations("p1", ann)
    run = SimpleNamespace(project_id="p1", _ann={}, created_conditions=[("cnd-used", "EL-A", "electrical"), ("cnd-empty", "P-925", "electrical")])
    engine._drop_empty_created(run)
    after = main._read_annotations("p1")
    assert sorted(c["id"] for c in after["conditions"]) == ["cnd-1", "cnd-used"], "only the empty one the run made goes"
    assert after["removed_conditions"] == ["cnd-empty"] and run._ann is None
