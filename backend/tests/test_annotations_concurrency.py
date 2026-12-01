"""Annotations optimistic concurrency (#93) — the whole-document PUT can no
longer silently clobber a concurrent writer.

The incident this pins, 2026-07-21: while an agent takeoff was proposing shapes
on a sheet, a recovery import PUT the whole annotations document built from a
snapshot taken BEFORE those proposals existed. Both requests returned 200. Eight
of fourteen pending ``agent:mcp`` proposals were gone, with no error on either
side, and were only noticed because the proposing agent re-read the document.

Contract pinned here:

- the document carries a monotonic ``rev``, bumped on every write;
- a PUT declares the rev it was built from as ``base_rev``;
- base_rev == current → written, rev bumps;
- base_rev != current → 409, nothing written, the caller is told the real rev;
- base_rev absent against an existing document → 428 (a blind whole-doc replace
  is indistinguishable from the incident);
- base_rev absent against a document that does not exist yet → allowed, because
  there is nothing to clobber;
- the rev is derived from disk, never from the caller's body, so a stale writer
  cannot rewind the counter;
- the server-side read-modify-write routes (agent append, add/remove condition)
  bump the rev too — which is what makes a canvas save built before them stale.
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


def _agent():
    """The MCP agent: token header and no human session (a cookie would win)."""
    c = TestClient(main.app)
    c.cookies.clear()
    c.headers.update(AGENT)
    return c


def _seed(client, **extra):
    """First write — no document on disk yet, so no base_rev is required."""
    body = {"sheets": [{"sheet_id": "plan.pdf#1", "units_per_px": 0.25}],
            "conditions": [{"id": "cnd-1", "finish_tag": "CPT-1"}], "shapes": []}
    body.update(extra)
    r = client.put(ANN, json=body)
    assert r.status_code == 200, r.text
    return r.json()["rev"]


def _shape(sid, cond="cnd-1"):
    return {"id": sid, "sheet_id": "plan.pdf#1", "condition_id": cond,
            "measure_role": "floor_area", "verts_norm": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]]}


def test_first_write_needs_no_base_rev_and_starts_at_rev_1(ws):
    assert _seed(ws) == 1
    assert ws.get(ANN).json()["rev"] == 1


def test_matching_base_rev_writes_and_bumps(ws):
    rev = _seed(ws)
    r = ws.put(ANN, json={"shapes": [_shape("shp-a")], "base_rev": rev})
    assert r.status_code == 200
    assert r.json()["rev"] == rev + 1
    assert ws.get(ANN).json()["rev"] == rev + 1


def test_missing_base_rev_against_existing_doc_is_428(ws):
    _seed(ws)
    r = ws.put(ANN, json={"shapes": []})
    assert r.status_code == 428
    assert "base_rev" in r.json()["detail"]


def test_stale_base_rev_is_409_and_writes_nothing(ws):
    rev = _seed(ws)
    ws.put(ANN, json={"shapes": [_shape("shp-a")], "base_rev": rev})   # someone else moves it
    r = ws.put(ANN, json={"shapes": [], "base_rev": rev})              # we are behind
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["error"] == "stale_base_rev" and d["base_rev"] == rev and d["current_rev"] == rev + 1
    # the losing write did NOT land — shp-a survives
    assert [s["id"] for s in ws.get(ANN).json()["shapes"]] == ["shp-a"]


def test_non_integer_base_rev_is_400(ws):
    rev = _seed(ws)
    assert ws.put(ANN, json={"shapes": [], "base_rev": str(rev)}).status_code == 400


def test_base_rev_is_not_persisted_into_the_document(ws):
    rev = _seed(ws)
    ws.put(ANN, json={"shapes": [], "base_rev": rev})
    assert "base_rev" not in ws.get(ANN).json()


def test_caller_cannot_rewind_the_counter_by_sending_a_low_rev_field(ws):
    """rev comes from disk, not from the body — otherwise a stale writer could
    reset the counter and re-open the clobber window on the next request."""
    rev = _seed(ws)
    ws.put(ANN, json={"shapes": [], "base_rev": rev, "rev": 0})
    assert ws.get(ANN).json()["rev"] == rev + 1


def test_the_2026_07_21_incident_is_now_rejected(ws):
    """A recovery import built from a pre-proposal snapshot can no longer eat
    the agent's pending proposals."""
    rev = _seed(ws)
    import_snapshot = ws.get(ANN).json()          # the import reads the doc…

    # …meanwhile the agent proposes through its own append lane
    r = _agent().post("/api/projects/p1/canvas/agent-shapes", json={"shapes": [
        {"sheet_id": "plan.pdf#1", "condition_id": "cnd-1", "measure_role": "floor_area",
         "verts_norm": [[0.3, 0.3], [0.4, 0.3], [0.4, 0.4]]}]})
    assert r.status_code == 200
    proposed_id = r.json()["shape_ids"][0]
    assert r.json()["rev"] == rev + 1             # the append moved the doc

    # the import replays its stale whole-document snapshot — previously a 200
    # that dropped the proposal; now it is refused
    import_snapshot["shapes"] = [_shape("shp-imported")]
    import_snapshot["base_rev"] = import_snapshot.pop("rev")
    assert ws.put(ANN, json=import_snapshot).status_code == 409

    # the pending proposal is still on the canvas
    live = ws.get(ANN).json()
    assert proposed_id in [s["id"] for s in live["shapes"]]

    # and the correct behaviour — merge onto the current doc — still works
    live["shapes"] = live["shapes"] + [_shape("shp-imported")]
    live["base_rev"] = live.pop("rev")
    assert ws.put(ANN, json=live).status_code == 200
    ids = [s["id"] for s in ws.get(ANN).json()["shapes"]]
    assert proposed_id in ids and "shp-imported" in ids


def test_agent_withdraw_bumps_the_rev(ws):
    _seed(ws)
    r = _agent().post("/api/projects/p1/canvas/agent-shapes", json={"shapes": [
        {"sheet_id": "plan.pdf#1", "condition_id": "cnd-1", "measure_role": "floor_area",
         "verts_norm": [[0.3, 0.3], [0.4, 0.3], [0.4, 0.4]]}]})
    sid = r.json()["shape_ids"][0]
    before = ws.get(ANN).json()["rev"]
    r = _agent().post("/api/projects/p1/canvas/agent-shapes/withdraw", json={"shape_ids": [sid]})
    assert r.status_code == 200, r.text
    assert ws.get(ANN).json()["rev"] == before + 1


def test_add_condition_moves_the_rev_so_a_pre_add_save_is_stale(ws):
    """The orphan-conditions gotcha: add-condition mutates the same document, so
    a canvas save built before it must not be allowed to erase the new
    condition (and orphan any shapes traced against it)."""
    rev = _seed(ws)
    r = ws.post("/api/projects/p1/canvas/add-condition", json={"tag": "LVT-2", "flooring_type": "lvt"})
    assert r.status_code == 200
    assert ws.get(ANN).json()["rev"] > rev
    assert ws.put(ANN, json={"shapes": [], "conditions": [], "base_rev": rev}).status_code == 409
    assert any(c["finish_tag"] == "LVT-2" for c in ws.get(ANN).json()["conditions"])


def test_remove_condition_moves_the_rev(ws):
    _seed(ws)
    ws.post("/api/projects/p1/canvas/add-condition", json={"tag": "LVT-2", "flooring_type": "lvt"})
    before = ws.get(ANN).json()["rev"]
    ws.post("/api/projects/p1/canvas/remove-condition", json={"tag": "LVT-2"})
    assert ws.get(ANN).json()["rev"] == before + 1


def test_legacy_document_without_a_rev_reads_as_zero_and_accepts_base_rev_zero(ws):
    """Documents written before #93 have no rev field — they must not require a
    migration step, and must not be writable blind either."""
    d = store.PROJECTS_DIR / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(
        {"schema": "spline.takeoff_canvas.v1", "project_id": "p1",
         "sheets": [], "conditions": [], "shapes": [_shape("shp-old")]}))
    assert ws.get(ANN).json()["rev"] == 0
    assert ws.put(ANN, json={"shapes": []}).status_code == 428          # still not blind
    assert ws.put(ANN, json={"shapes": [], "base_rev": 0}).status_code == 200
    assert ws.get(ANN).json()["rev"] == 1
