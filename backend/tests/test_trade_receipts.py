"""Honest write receipts for every takeoff tool (audit 2026-10-27, batch 4b; batch 1 fixed floor_takeoff alone).

Every takeoff/write tool answers status "done" only when it proposed something ("none_proposed" or its own specific
status otherwise), with proposed_count, `refused` (writes the server refused, with why) apart from needs_you (gaps in
the drawings) and `errors` (the server's own failures: a condition it could not create); its step line counts what it
proposed. Its writes survive the chat turn's end (its own run token, main._outlives_turn), and a tag on two conditions
(General and the trade's package) resolves to the trade's. Fictional fixtures only.

Regressions from live failures referenced, not duplicated:
- Office Building A161A, the cut-short "FINISH SCHEDULE AND FINISH" title picked over A101A FLOOR PLAN:
  (a finish plan with a cut title is picked over a floor plan).
- floor_takeoff's condition refused at creation: test_floor_model_check
  .test_a_condition_the_server_could_not_create_is_reported_refused_and_nothing_proposed_is_not_done.
"""
import json

import pytest

import agent_tokens
import agent_tools
import config
import main
import plan_index
from fastapi import HTTPException
from test_agent_shapes import HDR, _read_doc, _seed_annotations, ws  # noqa: F401 — ws is a fixture
from test_count_takeoff import MARKS, SHEET, URL, plan  # noqa: F401 — plan is a fixture
from test_floor_model import env  # noqa: F401 — env is a fixture

REVOKED = HTTPException(401, "invalid agent token")


@pytest.fixture(autouse=True)
def _tool_markers_on(monkeypatch):
    monkeypatch.setattr(main, "TOOL_COUNT_MARKERS", True)


def _refuse(*a, **k):
    raise REVOKED


# ── every write tool: one receipt shape and an honest step line ──


def test_refused_writes_and_server_errors_are_listed_apart_from_needs_you_and_counted_in_the_step_line():
    out = main._receipt({"status": "done", "proposed_count": 0, "needs_you": [{"room": "101", "why": "no WALL code"}]},
                        [{"step": "propose", "count": 12, "why": "invalid agent token (401)"}],
                        [{"step": "add_condition", "code": "P-1", "why": "invalid agent token (401)"}], "marker")
    assert out["status"] == "none_proposed" and len(out["needs_you"]) == 1
    assert out["refused"][0]["count"] == 12 and out["errors"][0]["code"] == "P-1"
    assert "12 marker(s) were not proposed because the server refused a write" in out["next"]
    line = agent_tools.summarize("count_takeoff", {}, {"json": out})
    assert line == "count_takeoff — 0 proposed as pencil, 13 refused by the server"
    # a specific status that already says nothing landed stays; a read-only call is no news; a running job is no receipt
    assert main._receipt({"status": "already_placed", "proposed_count": 0})["status"] == "already_placed"
    quiet = main._receipt({"status": "done", "proposed_count": 0, "next": "x"}, read_only=True)
    assert quiet["status"] == "none_proposed" and quiet["next"] == "x"
    assert agent_tools.summarize("doors_windows_takeoff", {"propose": False}, {"json": quiet}) == \
        "doors_windows_takeoff — read only, 0 proposed"
    assert agent_tools.summarize("doors_windows_takeoff", {}, {"json": {"status": "running", "proposed_count": 0}}) == \
        "doors_windows_takeoff — still running on the server"


def test_a_refused_batch_is_a_refused_row_and_a_server_bug_still_raises(monkeypatch):
    import asyncio

    async def append(*a, **k):
        raise REVOKED
    monkeypatch.setattr(main, "_append_agent_shapes", append)
    refused = []
    assert asyncio.run(main._propose_or_refuse("p1", [{}, {}], None, {}, refused)) == []
    assert refused == [{"step": "propose", "count": 2, "why": "invalid agent token (401)"}]

    async def broken(*a, **k):
        raise HTTPException(422, "shapes[0]: bad vertex")
    monkeypatch.setattr(main, "_append_agent_shapes", broken)
    with pytest.raises(HTTPException):
        asyncio.run(main._propose_or_refuse("p1", [{}], None, {}, refused))
    errors = []
    monkeypatch.setattr(main, "_add_condition_for", _refuse)
    assert main._trade_condition("p1", main.AddConditionBody(tag="P-1", trade="plumbing"), {}, errors) is None
    assert errors == [{"step": "add_condition", "code": "P-1", "why": "invalid agent token (401)"}]


def test_plain_proposal_routes_carry_the_same_receipt_words():
    assert main._shapes_receipt({"proposed": 0, "refused": [{"index": 0}]}) == {
        "proposed": 0, "refused": [{"index": 0}], "status": "none_proposed", "proposed_count": 0}
    assert main._shapes_receipt({"proposed": 2})["status"] == "done"


# ── count_takeoff / trade_takeoff (plumbing, lighting, mechanical) ──

def test_count_takeoff_with_every_write_refused_is_none_proposed_with_refused_not_needs_you(plan, monkeypatch):
    """(b) live 2026-10-27 pattern on a count trade: the markers' write is refused (a revoked token)."""
    client, root = plan

    async def append(*a, **k):
        raise REVOKED
    monkeypatch.setattr(main, "_append_agent_shapes", append)
    out = client.post(URL, json={"sheet_id": SHEET, "trade": "plumbing", "marks": MARKS}, headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    assert out["status"] == "none_proposed" and out["proposed_count"] == 0
    assert out["refused"] == [{"step": "propose", "count": 3, "why": "invalid agent token (401)"}]
    assert out["next"].startswith("NOTHING WAS PROPOSED") and "3 marker(s) were not proposed" in out["next"]
    assert "needs_you" not in out or not any("token" in json.dumps(n) for n in out["needs_you"])
    assert not [s for s in _read_doc(root)["shapes"] if s["measure_role"] == "count"]


def test_count_takeoff_whose_condition_could_not_be_created_lists_it_as_an_error(plan, monkeypatch):
    """(c) a condition the server could not create is an error and its tags refused, never 'no condition'."""
    client, root = plan
    monkeypatch.setattr(main, "_add_condition_for", _refuse)
    out = client.post(URL, json={"sheet_id": SHEET, "trade": "plumbing", "marks": MARKS}, headers=HDR).json()
    assert out["status"] == "none_proposed"
    assert {e["code"] for e in out["errors"]} == {"P-1", "P-1A"}
    assert sorted((r["mark"], r["count"]) for r in out["refused"]) == [("P-1", 2), ("P-1A", 1)]
    line = agent_tools.summarize("count_takeoff", {}, {"json": out})
    assert line == "count_takeoff — 0 proposed as pencil, 5 refused by the server"


def _packages(root, active="general"):
    """A project with General and Plumbing packages (General active), and P-1 on both (live A7 pattern)."""
    rec = json.loads((root / "p1" / "project.json").read_text())
    rec.update(work_packages=[{"id": "general", "label": "General", "trade": "general"},
                              {"id": "plumbing", "label": "Plumbing", "trade": "plumbing"}],
               active_work_package_id=active, work_package_version=1)
    (root / "p1" / "project.json").write_text(json.dumps(rec))
    doc = _read_doc(root)
    doc["conditions"] = [{"id": "c-gen", "finish_tag": "P-1", "trade": "general", "measure_kind": "count",
                          "work_package_id": "general"},
                         {"id": "c-plb", "finish_tag": "P-1", "trade": "plumbing", "measure_kind": "count",
                          "work_package_id": "plumbing"}]
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))


def test_a_tag_on_general_and_the_trade_package_counts_under_the_trades_condition(plan):
    """(e) the duplicate tag resolves to the trade's own condition, and a condition the takeoff creates is the trade's."""
    client, root = plan
    _packages(root)
    out = client.post(URL, json={"sheet_id": SHEET, "trade": "plumbing", "marks": MARKS}, headers=HDR).json()
    assert out["status"] == "done" and out["proposed_count"] == 3
    doc = _read_doc(root)
    by_id = {c["id"]: c for c in doc["conditions"]}
    marks = [s for s in doc["shapes"] if s["measure_role"] == "count"]
    assert sorted(by_id[s["condition_id"]]["finish_tag"] for s in marks) == ["P-1", "P-1", "P-1A"]
    assert {s["condition_id"] for s in marks if s["label"] == "P-1"} == {"c-plb"}
    made = next(c for c in doc["conditions"] if c["finish_tag"] == "P-1A")
    assert made["work_package_id"] == "plumbing"


def test_the_trade_pick_helper_prefers_the_takeoffs_package_then_its_trade_for_every_trade():
    conds = [{"id": "g", "trade": "general", "work_package_id": "general"},
             {"id": "e", "trade": "electrical", "work_package_id": "electrical"},
             {"id": "e2", "trade": "electrical", "work_package_id": "other"},
             {"id": "f", "work_package_id": "general"},                       # a document-built (flooring) condition
             {"id": "f2", "trade": "flooring", "work_package_id": "flooring"}]
    among = main._trade_condition_among
    assert among(conds, ["g", "e"], "electrical", "") == "e"
    assert among(conds, ["g", "e", "e2"], "electrical", "electrical") == "e"
    assert among(conds, ["g", "e", "e2"], "electrical", "") is None          # two of the trade, no package: a decision
    assert main._floor_condition_among(conds, ["g", "f", "f2"], "flooring") == "f2"
    assert among(conds, ["g"], "paint", "") is None


# ── a background job keeps writing after the turn token is revoked ──

def test_every_takeoff_route_works_with_its_own_run_token():
    """(d) doors/windows, painter trim and the v2 trade pipelines call these routes; each is wrapped."""
    for fn in ("agent_count_takeoff", "agent_trade_takeoff", "agent_framing_takeoff",
               "agent_wall_finish_takeoff", "agent_ceiling_takeoff", "agent_painter_trim_takeoff",
               "agent_doors_windows_takeoff"):
        assert getattr(getattr(main, fn), "__wrapped__", None) is not None, fn


def test_a_count_takeoff_keeps_writing_after_its_turn_token_is_revoked_mid_call(plan, monkeypatch):
    """(d) the turn ends (its token revoked) while the takeoff is still reading: the sheet still opens, the conditions are
    still made and the markers still land, with the same person; afterwards the run token is gone too."""
    import otp_users
    import sheet_image
    from conftest import TEST_ROSTER
    client, root = plan
    monkeypatch.setattr(otp_users, "roster", lambda: dict(TEST_ROSTER))
    monkeypatch.setitem(config.ROSTER, "Pat Manager", TEST_ROSTER["Pat Manager"])
    turn = agent_tokens.mint_turn("Pat Manager")
    real = sheet_image.find_tags
    seen = {}

    def ending_turn(*a, **k):
        agent_tokens.revoke_turn(turn)                       # the chat's turn ended while the takeoff still reads
        return real(*a, **k)
    monkeypatch.setattr(sheet_image, "find_tags", ending_turn)
    real_open = main.agent_open_sheet

    async def opened(project_id, body, request):
        seen["token"] = request.headers.get("X-Spline-Agent-Token")
        return await real_open(project_id, body, request)
    monkeypatch.setattr(main, "agent_open_sheet", opened)
    out = client.post(URL, json={"sheet_id": "plan.pdf#3", "trade": "plumbing", "marks": MARKS},
                      headers={"X-Spline-Agent-Token": turn})
    assert out.status_code == 200, out.text
    assert agent_tokens.lookup(turn) is None and seen["token"] != turn
    assert agent_tokens.lookup(seen["token"]) is None                  # revoked once the call ended


# ── wall finishes / ceilings ──

def test_wall_finish_runs_refused_are_none_proposed_never_already_placed(ws, monkeypatch):  # noqa: F811
    from test_wall_finish_takeoff import GRAPH, LOBBY, ROOM
    client, root = ws
    _seed_annotations(root, shapes=[ROOM, LOBBY])
    monkeypatch.setattr(plan_index, "graph", lambda d: GRAPH)

    async def append(*a, **k):
        raise REVOKED
    real = main._append_agent_shapes
    monkeypatch.setattr(main, "_append_agent_shapes", append)
    url = "/api/projects/p1/canvas/wall-finish-takeoff"
    out = client.post(url, json={"sheet_id": SHEET}, headers=HDR).json()
    assert out["status"] == "none_proposed" and out["refused"][0]["count"] == 2
    monkeypatch.setattr(main, "_append_agent_shapes", real)
    monkeypatch.setattr(main, "_add_condition_for", _refuse)
    out = client.post(url, json={"sheet_id": SHEET}, headers=HDR).json()
    assert out["status"] == "none_proposed" and {e["code"] for e in out["errors"]} == {"GWB-01", "P-01"}
    assert {(r["room"], r["code"]) for r in out["refused"]} == {("101", "GWB-01"), ("101", "P-01")}
    assert not any("could not be created" in n["why"] for n in out["needs_you"])


def test_ceilings_measured_but_not_drawn_say_so_in_the_step_line(ws, monkeypatch):  # noqa: F811
    from test_wall_finish_takeoff import LOBBY, ROOM
    client, root = ws
    _seed_annotations(root, shapes=[ROOM, LOBBY])
    monkeypatch.setattr(plan_index, "graph", lambda d: {"rooms": [], "tables": []})
    out = client.post("/api/projects/p1/canvas/ceiling-takeoff", json={"sheet_id": SHEET}, headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    assert out["status"] == "none_proposed" and out["total_sf"] == 200.0 and not out["next"].startswith("NOTHING")
    assert agent_tools.summarize("ceiling_takeoff", {}, {"json": out}) == \
        "ceiling_takeoff — 0 proposed as pencil, 200 SF measured, not drawn"


# ── floor_takeoff: "31 rooms found, 0 proposed" (live 2026-10-27, Office Building A161A) ──

def test_a_floor_run_whose_every_proposal_is_refused_is_none_proposed_with_its_rooms_refused(env, monkeypatch):  # noqa: F811
    from test_floor_model import HDR as FHDR, SHEET as FSHEET, fc
    from test_floor_model_check import SMALL, tag
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {
        "tables": [{"sheet": "plan.pdf#3", "kind": "room-finish", "region": [0, 0, 1, 1], "rows": [
            {"key": "401", "cells": {"FLOOR": {"text": "VCT-1"}}}]}],
        "rooms": [tag("401", "OFFICE", .75, .2, sheet=FSHEET)]})

    async def append(*a, **k):
        raise REVOKED
    monkeypatch.setattr(main, "_append_agent_shapes", append)
    calls["click"] = {"feature": None}
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SMALL])}
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": FSHEET}, headers=FHDR)
    assert out.status_code == 200, out.text
    out = out.json()
    assert out["status"] == "none_proposed" and out["proposed_count"] == 0 and out["refused"]
    assert all("token" in json.dumps(r) for r in out["refused"])
    assert not any("token" in json.dumps(n) for n in out["needs_you"])
    assert agent_tools.summarize("floor_takeoff", {}, {"json": out}).startswith("floor_takeoff — 0 proposed as pencil, ")


# ── conditions under another package are hidden on the canvas, never "no conditions" (A7) ──

def test_conditions_booked_to_another_package_are_named_with_their_package(plan):
    from agent_runtime import turn_context
    client, root = plan
    _packages(root)
    doc = _read_doc(root)
    doc["conditions"].append({"id": "c-cpt", "finish_tag": "CPT-1", "work_package_id": "flooring"})
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    text = turn_context.takeoff_state("p1")
    assert "plumbing (Plumbing)" in text
    assert "shows only the active package (General)" in text and "1 condition(s) under Plumbing" in text
    assert "hidden there, not missing" in text
    view = agent_tools._view_annotations({**doc, "project_id": "p1"}, {"summary": True})
    assert view["work_packages"] == {"general": "General", "plumbing": "Plumbing"}
    assert "1 condition(s) under Plumbing" in view["packages_note"]
    assert "flooring" in view["packages_note"]                         # an unknown package is named by its id
