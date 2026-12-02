"""Platform guards from the open-model eval (2026-10-20, DeepSeek V4.1 Flash, 88 runs): the segment clock counts tool
time on the stream, floor-model rooms are not cut or withdrawn on the model's word alone, floor takeoff stays on the
sheets the person picked, floor_takeoff's conditions do not depend on a live turn token, and the floor model is collected
inside the turn."""
import json
from types import SimpleNamespace as Block

import httpx
import pytest

import agent_tokens
import agent_tools
import config
import main
import metering
import plan_index
from agent_runtime.budget import ExecutionBudget, budget_scope
from test_floor_model import env, ws, BASE, SHEET, HDR, SQUARE, fc  # noqa: F401  (fixtures)


# ── 1. the segment clock ─────────────────────────────────────────────────────


# ── 2. floor-model rooms: cuts and withdrawals ───────────────────────────────

def _model_room(client, calls):
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE])}
    room = client.get(BASE + "/sh_1", headers=HDR).json()["rooms"][0]["candidate_id"]
    return client.post("/api/projects/p1/canvas/agent-candidates/propose", json={"candidate_ids": [room], "condition_id": "c1"},
                       headers=HDR).json()["shape_ids"][0]


def test_a_candidate_that_cuts_a_model_room_needs_its_new_corners_on_the_drawing(env, monkeypatch):
    """Set R A1.1 (82.8% -> worse): a re-cut took 16% off the floor model's 982.8 SF room."""
    from agent_runtime import candidates
    import wall_anchor
    client, root, calls = env
    sid = _model_room(client, calls)
    half = [[0.1, 0.1], [0.25, 0.1], [0.25, 0.3], [0.1, 0.3]]            # half the room, two new corners
    sliver = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.29], [0.1, 0.29]]          # 5% off
    outline = {"geometry": half}
    monkeypatch.setattr(candidates, "fetch", lambda *a, **kw: outline)
    checked = []

    def ring(src, sheet, verts, upp, tol):
        checked.append(verts)
        return {"off": [{"index": 1, "vertex": verts[1], "off_in": 30.0}]}
    monkeypatch.setattr(wall_anchor, "check_ring", ring)
    out = main._model_room_cut_check("p1", [{"shape_id": sid, "candidate_id": "cand_x"}], "scope")
    assert "removes 50%" in out[0] and "corner 1 is 30.0 in from the nearest line" in out[0]
    outline["geometry"] = sliver
    checked.clear()
    assert main._model_room_cut_check("p1", [{"shape_id": sid, "candidate_id": "cand_x"}], "scope") == {} and not checked
    outline["geometry"] = half                                           # a cut along drawn walls is a real fix
    monkeypatch.setattr(wall_anchor, "check_ring", lambda *a: {"off": []})
    assert main._model_room_cut_check("p1", [{"shape_id": sid, "candidate_id": "cand_x"}], "scope") == {}


def test_a_wall_line_cut_inside_the_building_is_refused_and_a_leak_trim_outside_is_not(env, monkeypatch):
    """Live 2026-11-01, CLE 43e: the review recut a 226.9 SF living room into a clean L on drawn walls; nothing else held the
    removed floor and area F1 fell 0.616 -> 0.492. A wall-line cut is for floor that leaked outside the building."""
    from agent_runtime import candidates
    import wall_anchor
    client, root, calls = env
    sid = _model_room(client, calls)
    half = [[0.1, 0.1], [0.25, 0.1], [0.25, 0.3], [0.1, 0.3]]
    monkeypatch.setattr(candidates, "fetch", lambda *a, **kw: {"geometry": half})
    monkeypatch.setattr(wall_anchor, "check_ring", lambda *a: {"off": []})          # every new corner on a drawn wall

    class FP:
        def __init__(self, outside): self.o = outside
        def outside_norm(self, verts, holes=None): return self.o
    import floor_footprint
    monkeypatch.setattr(floor_footprint, "sheet_footprints", lambda *a, **k: FP(0.0))     # removed part inside the building
    out = main._model_room_cut_check("p1", [{"shape_id": sid, "candidate_id": "cand_x"}], "scope")
    assert "inside the building" in out[0]
    monkeypatch.setattr(floor_footprint, "sheet_footprints", lambda *a, **k: FP(1.0))     # a leak outside: the trim stands
    assert main._model_room_cut_check("p1", [{"shape_id": sid, "candidate_id": "cand_x"}], "scope") == {}
    monkeypatch.setattr(floor_footprint, "sheet_footprints", lambda *a, **k: None)        # no footprint: judged as before
    assert main._model_room_cut_check("p1", [{"shape_id": sid, "candidate_id": "cand_x"}], "scope") == {}


def test_a_model_room_named_as_a_no_floor_space_may_be_withdrawn_with_a_reason(env, monkeypatch):
    client, root, calls = env
    sid = _model_room(client, calls)
    monkeypatch.setattr(main, "_floor_review", lambda pid, sheet: {"flags": [], "actionable": 0, "totals": {}})
    doc = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    next(s for s in doc["shapes"] if s["id"] == sid)["label"] = "ELEVATOR SHAFT"
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    w = client.post("/api/projects/p1/canvas/agent-shapes/withdraw",
                    json={"shape_ids": [sid], "reason": "the elevator shaft has no floor finish"}, headers=HDR).json()
    assert w["results"][sid] == "withdrawn"


# ── 3. floor takeoff stays on the picked sheets ──────────────────────────────

def test_floor_area_lands_only_on_picked_or_named_sheets_while_other_trades_follow_their_sheets(monkeypatch):
    """Coffee Shop I105 (85.5% -> 0) and Restaurant A120: rooms redrawn on I104 and A110, sheets nobody picked."""
    caller = {"role": "agent", "turn": True, "turn_sheets": None, "turn_floor_lock": ["plan.pdf#16"]}
    token = metering.CALLER.set(caller)
    try:
        floor = {"id": "s1", "sheet_id": "plan.pdf#3", "measure_role": "floor_area", "verts_norm": SQUARE[:4]}
        with pytest.raises(main.HTTPException) as refused:
            metering.check_write("p1", {"shapes": []}, {"shapes": [floor]})
        assert refused.value.status_code == 403 and refused.value.detail["code"] == "floor_sheet_not_picked"
        metering.check_write("p1", {"shapes": []}, {"shapes": [{**floor, "sheet_id": "plan.pdf#16"}]})
        count = {"id": "s2", "sheet_id": "plan.pdf#3", "measure_role": "count", "verts_norm": [[0.2, 0.2]]}
        metering.check_write("p1", {"shapes": []}, {"shapes": [count]})       # a plumbing count on the P-sheet lands
    finally:
        metering.CALLER.reset(token)


def test_floor_takeoff_on_an_unpicked_sheet_is_refused_before_the_floor_model_runs(env, monkeypatch):
    import otp_users
    from conftest import TEST_ROSTER
    client, root, calls = env
    monkeypatch.setattr(otp_users, "roster", lambda: dict(TEST_ROSTER))
    monkeypatch.setitem(config.ROSTER, "Pat Manager", TEST_ROSTER["Pat Manager"])
    token = agent_tokens.mint_turn("Pat Manager", sheets=[SHEET])
    agent_tokens.lock_turn_sheets(token, [SHEET])
    try:
        r = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": "plan.pdf#3"},
                        headers={"X-Spline-Agent-Token": token})
        assert r.status_code == 403 and r.json()["detail"]["code"] == "floor_sheet_not_picked" and calls["start"] == []
        assert agent_tokens.locked_out(token, ["plan.pdf#3", SHEET]) == ["plan.pdf#3"]
        assert agent_tokens.add_turn_sheets(token, ["plan.pdf#3"]) == [SHEET, "plan.pdf#3"]   # open_sheet still joins
    finally:
        agent_tokens.revoke_turn(token)
    assert agent_tokens.turn_lock(token) is None


# ── 4. floor_takeoff's conditions ────────────────────────────────────────────

def test_floor_takeoff_creates_its_conditions_without_rereading_the_turn_token(env, monkeypatch):
    """Delta hotel: the handler outlived its turn, every UNASSIGNED FLOOR add failed "invalid agent token" and none of
    the floor model's 75 rooms (17,166 SF) landed."""
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {"tables": [], "rooms": []})

    def revoked(*a, **kw):
        raise main.HTTPException(401, "invalid agent token")
    monkeypatch.setattr(main, "add_condition_from_schedule", revoked)
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE])}
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    assert "UNASSIGNED FLOOR" in out["conditions_created"] and out["proposed_count"] == 1


# ── 5. the floor model collected inside the turn ─────────────────────────────

def test_on_the_stream_floor_takeoff_collects_the_same_job_until_done(monkeypatch):
    monkeypatch.setattr(__import__("floor_model"), "mode", lambda: "gateway")
    """Delta hotel: 14 floor_takeoff and 6 floor_model_status calls across segments for one dense sheet."""
    real_client = httpx.Client
    answers, seen = [{"status": "running"}, {"status": "running"}, {"status": "done", "proposed_count": 75}], []

    def respond(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=answers[min(len(seen), len(answers)) - 1])

    monkeypatch.setattr(httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(respond), **kw))
    now = [0.0]
    budget = ExecutionBudget(10.0, 24, 64, clock=lambda: now[0], streamed=True)
    with budget_scope(budget):
        res = agent_tools.run_tool("p1", "floor_takeoff", {"sheet_id": SHEET}, "http://local")
    assert res["json"]["status"] == "done" and len(seen) == 3 and all(b["wait_s"] == 55.0 for b in seen)
    assert budget.remaining() == 10.0 and budget.floor_until == 0.0      # the wait spent none of the segment
    seen.clear()
    with budget_scope(ExecutionBudget(100.0, 24, 64, clock=lambda: 0.0)):
        res = agent_tools.run_tool("p1", "floor_takeoff", {"sheet_id": SHEET}, "http://local")
    assert res["json"]["status"] == "running" and len(seen) == 1           # the blocking route answers "running"
    seen.clear()
    with budget_scope(ExecutionBudget(10.0, 24, 64, clock=lambda: 0.0, stopped=lambda: True, streamed=True)):
        with pytest.raises(agent_tools.ToolError):
            agent_tools.run_tool("p1", "floor_takeoff", {"sheet_id": SHEET}, "http://local")
    assert seen == []                                                       # Stop is checked before each collect


def test_near_miss_arguments_are_fixed_and_named_never_loosened():
    """Open-model eval v4: raise_decision refused for a 5-number bbox_norm (ref-delta-base) and an extra 'rationale' key
    (ref-multifamily-walltile). The schema stays strict; the near miss is fixed, named, and then validated as usual."""
    from agent_runtime.validation import ContractViolation, normalize_arguments, validate_arguments
    schema = agent_tools.BY_NAME["raise_decision"]["input_schema"]
    args = {"title": "Wall tile height", "rationale": "the elevation says 6'-8\"",
            "options": [{"label": "6'-8\" AFF"}, {"label": "Full height"}],
            "citations": [{"sheet_id": "a.pdf#9", "bbox_norm": [0.1, 0.2, 0.3, 0.4, 0.5]}]}
    with pytest.raises(ContractViolation):
        validate_arguments(schema, args)
    fixed, notes = normalize_arguments(schema, args)
    validate_arguments(schema, fixed)
    assert "rationale" not in fixed and fixed["citations"][0]["bbox_norm"] == [0.1, 0.2, 0.3, 0.4]
    assert any("rationale" in n for n in notes) and any("cut to the first 4" in n for n in notes)
    # a real error stays an error: too few options is not a near miss
    bad, _notes = normalize_arguments(schema, {"title": "x", "options": [{"label": "only one"}]})
    with pytest.raises(ContractViolation):
        validate_arguments(schema, bad)


def test_options_sent_as_json_text_are_read_as_the_list():
    """Eval 2026-10-21, ref-lnfcu-general: one host sent raise_decision's options as the TEXT of a valid array; refused,
    the model resent the same options as a list. The text is read as the list it is, named in the notes."""
    import json
    from agent_runtime.validation import normalize_arguments, validate_arguments
    schema = agent_tools.BY_NAME["raise_decision"]["input_schema"]
    options = [{"key": "A", "label": "price the groups as read"}, {"key": "B", "label": "re-type the runs"}]
    args = {"title": "Partition types", "options": json.dumps(options),
            "citations": [{"sheet_id": "a.pdf#17", "bbox_norm": [0.75, 0.77, 0.9, 0.94]}]}
    fixed, notes = normalize_arguments(schema, args)
    validate_arguments(schema, fixed)
    assert fixed["options"] == options and any("JSON text read as its list" in n for n in notes)
    # text that is not the expected shape stays text, and stays refused
    bad, _ = normalize_arguments(schema, {**args, "options": '{"key": "A"}'})
    assert bad["options"] == '{"key": "A"}' 


def test_a_mistyped_candidate_id_is_named_with_its_one_near_match_and_nothing_outside_scope():
    """Open-model eval 2026-10-21, ref-woodspring-floors: one candidate ID with a "U" dropped refused seven
    propose_candidates batches (9 -> 5 -> 2 -> 1 IDs) with a 404 that named no ID; ~40 good rooms were never proposed."""
    from fastapi import HTTPException
    from agent_runtime import candidates
    good = ["cand_emYqbQVHyR5shKU4IxWq9w", "cand_aaaaaaaaaaaaaaaaaaaaaa", "cand_bbbbbbbbbbbbbbbbbbbbbb"]
    ann = {candidates.KEY: {
        **{cid: {"project_id": "p1", "owner": "me"} for cid in good},
        # one character from the typo too, but another owner's: never offered, never named
        "cand_emYqbQVHyR5shKX4IxWq9w": {"project_id": "p1", "owner": "someone else"}}}
    typo = "cand_emYqbQVHyR5shK4IxWq9w"
    candidates.require_visible("p1", ann, good, "me")    # all visible: no refusal
    with pytest.raises(HTTPException) as caught:
        candidates.require_visible("p1", ann, good + [typo], "me")
    detail = caught.value.detail
    assert caught.value.status_code == 404 and "1 of 4 candidate IDs" in detail
    assert typo in detail and "did you mean cand_emYqbQVHyR5shKU4IxWq9w?" in detail
    assert "KX4" not in detail and "cand_aaaa" not in detail
    with pytest.raises(HTTPException) as caught:
        candidates.fetch("p1", ann, "shp-12", "me")
    assert "canvas shape ID" in caught.value.detail and "not visible" in caught.value.detail
    # two near matches in scope: no guess
    ann[candidates.KEY]["cand_emYqbQVHyR5shKV4IxWq9w"] = {"project_id": "p1", "owner": "me"}
    with pytest.raises(HTTPException) as caught:
        candidates.fetch("p1", ann, "cand_emYqbQVHyR5shKW4IxWq9w", "me")
    assert "did you mean" not in caught.value.detail


def test_long_option_keys_resolve_recommended_and_carried_and_never_collide():
    """Open-model eval 2026-10-21: keys over 3 characters were cut to 3 but `recommended` was not (5 of 5 such
    raise_decision calls refused, skyline-a120-floors: "recommended must be one of ['CAR', 'HOL']"), and
    carry_a / carry_b refused as a duplicate CAR."""
    from modules.estimator_guide.questions import validate_raise
    cite = [{"sheet_id": "a.pdf#2", "bbox_norm": [0.1, 0.1, 0.2, 0.2]}]
    clean, warnings = validate_raise({"title": "Tile T2", "citations": cite, "recommended": "carry_t2",
                                      "options": [{"key": "carry_t2", "label": "Carry T2"}, {"key": "hold", "label": "Hold"}]})
    assert [o["key"] for o in clean["options"]] == ["CAR", "HOL"] and clean["recommended"] == clean["carried"] == "CAR"
    assert "CARRY_T2->CAR" in warnings[0]
    clean, _w = validate_raise({"title": "Two carries", "citations": cite, "carried": "carry_b",
                                "options": [{"key": "carry_a", "label": "A"}, {"key": "carry_b", "label": "B"}]})
    assert [o["key"] for o in clean["options"]] == ["CAR", "CA2"] and clean["recommended"] == "CAR" and clean["carried"] == "CA2"
    # coffee-shop-floors: the recommended option sent as its key and label; an exact label also resolves
    clean, _w = validate_raise({"title": "Palette", "citations": cite, "recommended": "B — Cool palette (C)",
                                "carried": "Warm palette",
                                "options": [{"key": "A", "label": "Warm palette"}, {"key": "B", "label": "Cool palette"}]})
    assert clean["recommended"] == "B" and clean["carried"] == "A"
    with pytest.raises(ValueError):
        validate_raise({"title": "x", "citations": cite, "recommended": "BOGUS",
                        "options": [{"key": "A", "label": "a"}, {"key": "B", "label": "b"}]})


# ── a floor-lock refusal is not retried in the same turn ─────────────────────

def test_the_floor_lock_refusal_names_the_picked_sheet_and_the_next_call():
    """Restaurant A120 (open-model eval 2026-10-21): the person picked the furniture plan, the finishes are drawn on A601,
    and the model retried A601 four times; floor_takeoff on the picked sheet scores 99.5."""
    text = metering.floor_lock_message("plans.pdf#27", ["plans.pdf#14"], "Not run: floor takeoff")
    assert "Do not retry plans.pdf#27 in this turn" in text
    assert "floor_takeoff with sheet_id 'plans.pdf#14'" in text and "read_sheet_text" in text
    assert "say so in your reply" in text


def _lock_refusal(sheet, picked="plans.pdf#14"):
    error = agent_tools.ToolError(f"floor_takeoff: 403 POST /x — {metering.floor_lock_message(sheet, [picked], 'Not run')}")
    error.code, error.sheets = "floor_sheet_not_picked", [sheet]
    return error


def test_a_revision_that_takes_most_of_a_model_room_off_the_takeoff_is_refused(env, monkeypatch):
    """CV-on eval 2026-10-22, Sierra A8.1 with thinking off: SALES (~13,000 SF) was revised to another candidate and the
    floor left the takeoff (98.8% -> 24.7%). On drawn walls or not, a cut of more than half needs the rest held elsewhere."""
    from agent_runtime import candidates
    import wall_anchor
    client, root, calls = env
    sid = _model_room(client, calls)
    corner = [[0.1, 0.1], [0.15, 0.1], [0.15, 0.15], [0.1, 0.15]]       # a small corner of the room
    outline = {"geometry": corner}
    monkeypatch.setattr(candidates, "fetch", lambda *a, **kw: outline)
    monkeypatch.setattr(wall_anchor, "check_ring", lambda *a: {"off": []})   # every corner on a drawn line
    out = main._model_room_cut_check("p1", [{"shape_id": sid, "candidate_id": "cand_x"}], "scope")
    assert "no other floor shape holds that part" in out[0]
    # the same cut after the rest was proposed as its own room (a split) is allowed
    doc = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    room = next(s for s in doc["shapes"] if s["id"] == sid)
    doc["shapes"].append({**room, "id": "shp-rest", "verts_norm": room["verts_norm"]})
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    assert main._model_room_cut_check("p1", [{"shape_id": sid, "candidate_id": "cand_x"}], "scope") == {}
