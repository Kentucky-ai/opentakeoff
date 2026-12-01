"""Agent roll_setup knob (the #147 contract on the canvas condition model).

Contract pinned here:
- agent-only (403 without the agent token), 404s on unknown project/condition;
- flooring_type gates it: the roll-goods opt-in IS the flooring_type
  (isRollType), so a non-roll condition 422s naming the type — roll_setup on
  carpet_tile would be config that silently does nothing;
- the stored object must be COMPLETE (the MCP client merges defaults/patches;
  defaults live in frontend/src/lib/rollgoods.js ONLY) and field-validated —
  unknown keys, missing keys, width 0, bad direction/price_unit all 422;
- null clears the stored spec (panel reverts to defaultRollSetup) — never an
  error on a condition that had none;
- a valid write persists verbatim and bumps rev (a second identical write is
  just another write — config, not a proposal, so no pending/409 machinery).
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
FULL = {"roll_width_ft": 12, "roll_length_ft": 0, "seam_allowance_in": 2,
        "wall_overage_in": 3, "doorway_overage_in": 1, "direction": "auto", "price_unit": "sy"}


def _seed(tmp):
    doc = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": "plan.pdf#16", "units_per_px": 0.05}],
        "conditions": [
            {"id": "c1", "finish_tag": "CPT-01", "flooring_type": "carpet"},
            {"id": "c2", "finish_tag": "CT-01", "flooring_type": "carpet_tile"},
        ],
        "shapes": [],
    }
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(doc))


def _read_doc(tmp):
    return json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    _seed(tmp_path)
    c = TestClient(main.app)
    c.cookies.clear()   # the agent calls: agent header only, no human session
    return c, tmp_path


def _post(client, body, headers=HDR):
    return client.post("/api/projects/p1/canvas/roll-setup", json=body, headers=headers)


def test_agent_only(ws):
    human = TestClient(main.app)   # a signed-in manager, no agent token
    r = human.post("/api/projects/p1/canvas/roll-setup", json={"condition_id": "c1", "roll_setup": FULL})
    assert r.status_code == 403


def test_flooring_type_gate(ws):
    c, _ = ws
    r = _post(c, {"condition_id": "c2", "roll_setup": FULL})
    assert r.status_code == 422
    assert "carpet_tile" in r.json()["detail"]


def test_validation(ws):
    c, _ = ws
    assert _post(c, {"condition_id": "nope", "roll_setup": FULL}).status_code == 404
    assert _post(c, {"condition_id": "c1", "roll_setup": {**FULL, "bogus": 1}}).status_code == 422
    partial = dict(FULL); partial.pop("direction")
    assert _post(c, {"condition_id": "c1", "roll_setup": partial}).status_code == 422
    assert _post(c, {"condition_id": "c1", "roll_setup": {**FULL, "roll_width_ft": 0}}).status_code == 422
    assert _post(c, {"condition_id": "c1", "roll_setup": {**FULL, "direction": "up"}}).status_code == 422
    assert _post(c, {"condition_id": "c1", "roll_setup": {**FULL, "price_unit": "usd"}}).status_code == 422


def test_write_clear_roundtrip(ws):
    c, tmp = ws
    r = _post(c, {"condition_id": "c1", "roll_setup": {**FULL, "roll_width_ft": 6, "direction": "ns"}})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] and body["flooring_type"] == "carpet"
    assert body["roll_setup"]["roll_width_ft"] == 6 and body["roll_setup"]["direction"] == "ns"
    stored = next(x for x in _read_doc(tmp)["conditions"] if x["id"] == "c1")
    assert stored["roll_setup"]["roll_width_ft"] == 6

    r2 = _post(c, {"condition_id": "c1", "roll_setup": None})
    assert r2.status_code == 200
    assert r2.json()["roll_setup"] is None
    stored = next(x for x in _read_doc(tmp)["conditions"] if x["id"] == "c1")
    assert "roll_setup" not in stored
    # clearing an already-clear condition is a no-op write, not an error
    assert _post(c, {"condition_id": "c1", "roll_setup": None}).status_code == 200


def test_stale_setup_and_clear_survive_whole_document_save(ws):
    c, tmp = ws
    assert _post(c, {"condition_id": "c1", "roll_setup": FULL}).status_code == 200
    stale = _read_doc(tmp)
    revised = {**FULL, "seam_allowance_in": 3, "doorway_overage_in": 0}
    assert _post(c, {"condition_id": "c1", "roll_setup": revised}).status_code == 200
    stale['base_rev'] = _read_doc(tmp)['rev']
    assert c.put('/api/projects/p1/canvas/annotations', headers=HDR, json=stale).status_code == 200
    saved = _read_doc(tmp)
    assert saved['conditions'][0]['roll_setup'] == revised
    # Once observed, ordinary panel edits still work.
    saved['base_rev'] = saved['rev']
    saved['conditions'][0]['roll_setup']['wall_overage_in'] = 4
    assert c.put('/api/projects/p1/canvas/annotations', headers=HDR, json=saved).status_code == 200
    assert _read_doc(tmp)['conditions'][0]['roll_setup']['wall_overage_in'] == 4
    assert _post(c, {"condition_id": "c1", "roll_setup": None}).status_code == 200
    saved['base_rev'] = _read_doc(tmp)['rev']
    assert c.put('/api/projects/p1/canvas/annotations', headers=HDR, json=saved).status_code == 200
    assert 'roll_setup' not in _read_doc(tmp)['conditions'][0]


# ── pattern repeat (patterned broadloom, 2026-09-24) ─────────────────────────
PATTERN = {"pattern_repeat_length_in": 140.6, "pattern_repeat_width_in": 72, "pattern_match": "half_drop"}


def test_pattern_fields_persist_verbatim(ws):
    c, tmp = ws
    r = _post(c, {"condition_id": "c1", "roll_setup": {**FULL, **PATTERN}})
    assert r.status_code == 200
    assert {k: r.json()["roll_setup"][k] for k in PATTERN} == PATTERN
    stored = next(x for x in _read_doc(tmp)["conditions"] if x["id"] == "c1")
    assert {k: stored["roll_setup"][k] for k in PATTERN} == PATTERN


def test_pattern_fields_are_optional(ws):
    """A spec written before the pattern fields existed is still COMPLETE — absent
    reads as no repeat (rollgoods.js rollConfigFromSetup), and nothing is invented."""
    c, tmp = ws
    assert _post(c, {"condition_id": "c1", "roll_setup": FULL}).status_code == 200
    stored = next(x for x in _read_doc(tmp)["conditions"] if x["id"] == "c1")
    assert stored["roll_setup"] == FULL
    # a partial pattern (length only) is fine too
    r = _post(c, {"condition_id": "c1", "roll_setup": {**FULL, "pattern_repeat_length_in": 96}})
    assert r.status_code == 200 and r.json()["roll_setup"]["pattern_repeat_length_in"] == 96
    assert "pattern_match" not in r.json()["roll_setup"]


def test_pattern_field_validation(ws):
    c, _ = ws
    for bad in ({"pattern_repeat_length_in": -1}, {"pattern_repeat_width_in": -0.5},
                {"pattern_repeat_length_in": "140.6"}, {"pattern_repeat_width_in": True},
                {"pattern_match": "quarter_drop"}, {"pattern_match": None}):
        r = _post(c, {"condition_id": "c1", "roll_setup": {**FULL, **bad}})
        assert r.status_code == 422, bad
        assert "pattern" in r.json()["detail"]
    # 0 = no repeat is valid
    zero = {"pattern_repeat_length_in": 0, "pattern_repeat_width_in": 0, "pattern_match": "straight"}
    assert _post(c, {"condition_id": "c1", "roll_setup": {**FULL, **zero}}).status_code == 200


def test_pattern_match_scope(ws):
    """"all" (every drop matched), "seamed" (only the drops of a room that seams) or "centered"
    (the corridor match: runs centered on a repeat column, border bands packed) — optional, so
    a spec stored before it existed stays complete and reads as "all"."""
    c, tmp = ws
    for scope in ("all", "centered", "seamed"):
        r = _post(c, {"condition_id": "c1", "roll_setup": {**FULL, **PATTERN, "pattern_match_scope": scope}})
        assert r.status_code == 200 and r.json()["roll_setup"]["pattern_match_scope"] == scope
    stored = next(x for x in _read_doc(tmp)["conditions"] if x["id"] == "c1")
    assert stored["roll_setup"]["pattern_match_scope"] == "seamed"
    for bad in ("some", "", None, 1, "center", "CENTERED"):
        r = _post(c, {"condition_id": "c1", "roll_setup": {**FULL, "pattern_match_scope": bad}})
        assert r.status_code == 422, bad
        assert "pattern_match_scope" in r.json()["detail"]


# ── one piece to the roll width (roll engine P1, 2026-09-27; decision D1-A) ────
def test_one_piece_to_roll_width(ws):
    """Optional bool: stored verbatim when sent; absent (a spec stored before it existed)
    stays absent — rollgoods.js reads that as false, the shipped rule."""
    c, tmp = ws
    for v in (True, False):
        r = _post(c, {"condition_id": "c1", "roll_setup": {**FULL, "one_piece_to_roll_width": v}})
        assert r.status_code == 200 and r.json()["roll_setup"]["one_piece_to_roll_width"] is v
    stored = next(x for x in _read_doc(tmp)["conditions"] if x["id"] == "c1")
    assert stored["roll_setup"]["one_piece_to_roll_width"] is False
    assert _post(c, {"condition_id": "c1", "roll_setup": FULL}).status_code == 200
    stored = next(x for x in _read_doc(tmp)["conditions"] if x["id"] == "c1")
    assert "one_piece_to_roll_width" not in stored["roll_setup"]
    for bad in ("true", 1, 0, None, "yes"):
        r = _post(c, {"condition_id": "c1", "roll_setup": {**FULL, "one_piece_to_roll_width": bad}})
        assert r.status_code == 422, bad
        assert "one_piece_to_roll_width" in r.json()["detail"]


# ── drop / stagger match (roll engine P3, 2026-09-27) ────────────────────────
def test_drop_and_stagger_match(ws):
    """drop (progressive) and stagger (alternating) join straight / half_drop; the fraction is
    optional (absent reads ½ in rollgoods.js) and must sit strictly between 0 and 1."""
    c, tmp = ws
    for match in ("drop", "stagger", "half_drop", "straight"):
        r = _post(c, {"condition_id": "c1", "roll_setup": {**FULL, **PATTERN, "pattern_match": match, "pattern_drop_fraction": 0.25}})
        assert r.status_code == 200 and r.json()["roll_setup"]["pattern_match"] == match
        assert r.json()["roll_setup"]["pattern_drop_fraction"] == 0.25
    r = _post(c, {"condition_id": "c1", "roll_setup": {**FULL, **PATTERN, "pattern_match": "drop"}})
    assert r.status_code == 200 and "pattern_drop_fraction" not in r.json()["roll_setup"]
    for bad in (0, 1, -0.25, 1.5, "0.25", True, None):
        r = _post(c, {"condition_id": "c1", "roll_setup": {**FULL, **PATTERN, "pattern_match": "drop", "pattern_drop_fraction": bad}})
        assert r.status_code == 422, bad
        assert "pattern_drop_fraction" in r.json()["detail"]
    r = _post(c, {"condition_id": "c1", "roll_setup": {**FULL, "pattern_match": "quarter_drop"}})
    assert r.status_code == 422
