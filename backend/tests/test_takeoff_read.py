"""takeoff_read: what a server takeoff tool read, on the result; and the per-turn sheet-image cap.

The replays use the repo's scripted-model harness (tests/test_assistant_fake_transport.py): the model's decisions are
scripted, the tool loop, validation, budgets and result projection are the real ones, and the backend tool results are
canned. A scripted model follows a rule; it is not live model behaviour. They show what the loop and the result give a
model, not what Sonnet does with it."""
import json

import agent_tools
import plan_index
import takeoff_read

SHEET = "plan.pdf#1"


def _graph():
    def row(key, floor, base, walls, ht):
        return {"key": key, "cells": {"ROOM NO": {"text": key}, "FLOOR": {"text": floor}, "BASE": {"text": base},
                                      "WALLS": {"text": walls}, "CLG HT": {"text": ht}}}
    return {"tables": [{"sheet": "A601.pdf#1", "kind": "room-finish", "title": {"text": "ROOM FINISH SCHEDULE"},
                        "region": [0.1, 0.1, 0.5, 0.5],
                        "rows": [row("101", "CPT-1", "RB-1", "P-1", "9'-0\""), row("102", "LVT-1", "RB-2", "P-1/P-2", "9'-0\""),
                                 row("103", "", "", "", "")]}],
            "rooms": [{"sheet": SHEET, "tag": t, "name": "ROOM", "bbox": [x, 0.6, x + 0.05, 0.65]}
                      for t, x in (("101", 0.1), ("102", 0.3), ("103", 0.5), ("999", 0.7))]}


def test_floor_note_names_the_schedule_the_matches_and_what_is_unresolved(monkeypatch, tmp_path):
    monkeypatch.setattr(plan_index, "graph", lambda _d: _graph())
    payload = {"status": "done", "sheet_id": SHEET, "needs_you": [{"room": "open area: 103", "why": "x"}]}
    n = takeoff_read.note(tmp_path, "floor_takeoff", {"sheet_id": SHEET}, payload)
    assert n["schedule"] == [{"sheet": "A601.pdf#1", "title": "ROOM FINISH SCHEDULE", "rows": 3}]
    assert n["matched"] == "101=CPT-1/RB-1;102=LVT-1/RB-2"
    assert n["room_tags_on_sheet"] == 4 and n["settled"] is False
    assert any("103" in u and "999" in u for u in n["unresolved"]) and "open area: 103" in n["unresolved"]


def test_a_clean_floor_takeoff_is_settled(monkeypatch, tmp_path):
    g = _graph()
    g["rooms"] = g["rooms"][:2]
    monkeypatch.setattr(plan_index, "graph", lambda _d: g)
    n = takeoff_read.note(tmp_path, "floor_takeoff", {"sheet_id": SHEET}, {"status": "done", "needs_you": []})
    assert n["settled"] is True and n["unresolved"] == []


def test_wall_note_lists_wall_codes_and_heights(monkeypatch, tmp_path):
    monkeypatch.setattr(plan_index, "graph", lambda _d: _graph())
    n = takeoff_read.note(tmp_path, "wall_finish_takeoff", {"sheet_id": SHEET}, {"status": "done", "needs_you": []})
    assert n["matched"] == "101=P-1@9'-0\";102=P-1/P-2@9'-0\""


def test_count_trade_and_derive_notes(tmp_path):
    c = takeoff_read.note(tmp_path, "count_takeoff", {}, {"status": "done", "counts": [{"mark": "P-1", "tags": 4},
                          {"mark": "P-2", "tags": 0}], "marks_not_on_sheet": ["P-2"]})
    assert c["counted"] == "P-1=4" and c["unresolved"] == ["P-2 not on this sheet"] and c["settled"] is False
    t = takeoff_read.note(tmp_path, "trade_takeoff", {}, {"status": "done", "marks_not_tagged": []})
    assert t["settled"] is True
    d = takeoff_read.note(tmp_path, "derive_base", {}, {"ok": True, "rooms": [{}, {}], "total_lf": 120.5, "withheld": []})
    assert d["settled"] is True and "2 room ring" in d["basis"]
    assert takeoff_read.note(tmp_path, "floor_takeoff", {}, {"status": "running"}) is None
    assert takeoff_read.note(tmp_path, "get_annotations", {}, {"status": "done"}) is None


def test_derive_base_note_drops_the_standing_overlay_instruction():
    out = takeoff_read.soften("derive_base", {"note": "Base runs trace x. Verify with a get_sheet_image overlay — an estimator's Accept"})
    assert "get_sheet_image" not in out["note"]


def test_added_fields_stay_small(monkeypatch, tmp_path):
    """A 27-room schedule (run 410f5c had 27 room rows): the read block is a few hundred tokens at most."""
    g = {"tables": [{"sheet": "A601.pdf#1", "kind": "room-finish", "title": {"text": "ROOM FINISH SCHEDULE"},
                     "region": [0.1, 0.1, 0.5, 0.5],
                     "rows": [{"key": str(100 + i), "cells": {"FLOOR": {"text": "CPT-1"}, "BASE": {"text": "RB-1"}}} for i in range(27)]}],
         "rooms": [{"sheet": SHEET, "tag": str(100 + i), "name": "R", "bbox": [0.05 + (i % 9) * 0.1, 0.6 + (i // 9) * 0.1,
                                                                              0.09 + (i % 9) * 0.1, 0.65 + (i // 9) * 0.1]}
                   for i in range(27)]}
    monkeypatch.setattr(plan_index, "graph", lambda _d: g)
    n = takeoff_read.note(tmp_path, "floor_takeoff", {"sheet_id": SHEET}, {"status": "done", "needs_you": []})
    text = json.dumps(n, separators=(",", ":"))
    print("read block chars:", len(text))
    assert len(text) < 1200          # ~300 tokens at 4 chars/token; the use sentence is ~45 of them


# ── replay through the scripted-model harness ───────────────────────────────

FLOOR_RESULT = {"status": "done", "sheet_id": SHEET, "proposed_count": 2, "needs_you": [], "decisions_raised": [],
                "proposed": [{"condition_id": "c1", "finish": "CPT-1", "rooms": ["101"]}], "next": "report"}


def _patch_tools(monkeypatch, tmp_path, calls):
    monkeypatch.setattr(plan_index, "graph", lambda _d: _graph())
    monkeypatch.setattr(agent_tools, "_service_ready", lambda spec: True)

    def fake(project_id, name, args, base_url, token="", attachments=None, revisions=None):
        calls.append(name)
        if name == "floor_takeoff":
            return {"json": dict(FLOOR_RESULT)}
        if name == "get_sheet_image":
            return {"json": {"sheet_id": SHEET}, "image": {"media_type": "image/png", "data": "iVBORw0KGgo="}}
        return {"json": {"ok": True}}
    monkeypatch.setattr(agent_tools, "_run_tool", fake)


# What run 410f5c did after floor_takeoff said done, restricted to the reading/looking tools this harness offers the model
# (search_drawings, read_room_finish_schedule and read_sheet_text are filtered out of its tool list here, so they would not
# execute; the real trace had them too: 9 reads/looks in all).
OLD_AFTER_FLOOR = ["get_sheet_image", "get_annotations", "query_table", "get_sheet_image", "get_sheet_image", "get_sheet_image"]


def _settled_graph():
    g = _graph()
    g["rooms"] = g["rooms"][:2]            # rooms 101 and 102 only: both have schedule rows with floor codes
    return g


def _last_user_text(req):
    c = req["messages"][-1]["content"]
    return c if isinstance(c, str) else " ".join(b.get("text", "") for b in c if isinstance(b, dict))


