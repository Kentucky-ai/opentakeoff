"""read_room_finish_schedule / reconcile_rooms on the agent surface.

The two MCP tools have backend routes that run the SAME JS reader the canvas's schedule
marquee runs (frontend/src/lib/roomFinishTools.js, via mcp/scripts/engine_cli.mjs
`room-schedule`). Fixtures are the real PDFs the node suite reads (scripts/fixtures).
Pinned: the schedule is read with every value cited; reconcile names the plan rooms no row
answers for; a wall-clock deadline reports the sheets it did not reach in `remaining`;
the routes are agent-only; the assistant tool layer reaches them. Skipped without node.
"""
import json
import os
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import agent_tools
import config
import main
import store

pytestmark = pytest.mark.skipif(
    not (shutil.which("node") or os.path.exists("/opt/homebrew/bin/node")),
    reason="node not on this host — the endpoints 503 by design")

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
FIX = Path(__file__).resolve().parents[2] / "scripts" / "fixtures"
READ = "/api/projects/p1/canvas/room-finish-schedule"
RECON = "/api/projects/p1/canvas/reconcile-rooms"


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({
        "id": "p1", "name": "Sample",
        "source_files": [{"name": "schedule.pdf", "sha256": "x", "pages": 1},
                         {"name": "set.pdf", "sha256": "y", "pages": 2}]}))
    shutil.copy(FIX / "room-finish-schedule.pdf", src / "schedule.pdf")
    shutil.copy(FIX / "room-plan-set.pdf", src / "set.pdf")
    c = TestClient(main.app)
    c.cookies.clear()
    return c


def test_routes_are_agent_only(ws):
    assert ws.post(READ, json={"sheet_id": "schedule.pdf"}).status_code == 401
    assert ws.post(RECON, json={}).status_code == 401


def test_the_schedule_is_read_with_every_value_cited(ws):
    r = ws.post(READ, headers=HDR, json={"sheet_id": "schedule.pdf"})
    assert r.status_code == 200, r.text
    out = r.json()
    rooms = {x["number"]: x for x in out["tables"][0]["rooms"]}
    assert set(rooms) == {"101", "102", "103", "104", "105"}
    assert rooms["101"]["floor"] == ["CPT-1"] and rooms["101"]["base"] == ["RB-1"]
    assert rooms["103"]["floor"] == ["CPT-1", "VCT-1"]
    assert rooms["101"]["cells_norm"]["floor"] and len(rooms["101"]["cells_norm"]["floor"]) == 4
    assert {f["tag"] for f in out["finishes"]} >= {"CPT-1", "RB-1", "P-1"}
    assert "not parsed" in out["note"]


def test_a_sheet_with_no_schedule_says_so_and_a_missing_sheet_is_404(ws):
    r = ws.post(READ, headers=HDR, json={"sheet_id": "set.pdf"})
    assert r.status_code == 200 and r.json()["tables"] == [] and "no room finish schedule" in r.json()["note"]
    assert ws.post(READ, headers=HDR, json={"sheet_id": "nope.pdf"}).status_code == 404


def test_reconcile_names_the_rooms_no_row_answers_for(ws):
    r = ws.post(RECON, headers=HDR, json={"sheet_ids": ["set.pdf", "set.pdf#2"]})
    assert r.status_code == 200, r.text
    out = r.json()
    # the open-source sheet graph (frontend/src/lib/os, OS parity) reads the numbered schedule; the typical-rooms table
    # beside it is not one of its tables, so room 130 is a named gap rather than covered by a typical row
    assert out["schedules"] == 1
    assert sorted(x["room"] for x in out["resolved"]) == ["101", "102", "103"]
    assert [(x["room"], x["name"]) for x in out["unmatched"]] == [("120", "STAIR"), ("130", "PATIENT")]
    assert [x["room"] for x in out["not_drawn"]] == ["104"]
    assert out["typical"] == []
    assert "remaining" not in out


def test_reconcile_deadline_reports_the_sheets_not_reached(ws, monkeypatch):
    monkeypatch.setattr(main, "_RECONCILE_DEADLINE_S", -1.0)      # already expired: one sheet, the rest named
    out = ws.post(RECON, headers=HDR, json={"sheet_ids": ["set.pdf", "set.pdf#2"]}).json()
    assert out["sheets_read"] == 1 and out["remaining"] == ["set.pdf#2"]
    assert "NOT read yet" in out["note"] and "remaining" in out["note"]


def test_reconcile_cap_without_sheet_ids_lists_the_rest(ws):
    out = ws.post(RECON, headers=HDR, json={"max_sheets": 1}).json()
    assert out["sheets_read"] <= 1 and out["remaining"], out


class _Loop:
    """httpx.Client stand-in that loops the assistant's HTTP calls back into the TestClient."""
    def __init__(self, tc, *a, **kw):
        self.tc = tc

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def request(self, method, url, **kw):
        return self.tc.request(method, url, **kw)


def test_the_assistant_runs_both_tools(ws, monkeypatch):
    import httpx
    import agent_tokens
    import otp_users
    from conftest import TEST_ROSTER
    monkeypatch.setattr(otp_users, "roster", lambda: dict(TEST_ROSTER))
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _Loop(ws))
    store.update_project("p1", owner="Sam Estimator")
    tok = agent_tokens.mint_turn("Sam Estimator")
    try:
        read = agent_tools.run_tool("p1", "read_room_finish_schedule", {"sheet_id": "schedule.pdf"},
                                    "http://127.0.0.1:1", token=tok)
        assert len(read["json"]["tables"][0]["rooms"]) == 5
        assert "5 room row(s)" in agent_tools.summarize("read_room_finish_schedule", {}, read)
        rec = agent_tools.run_tool("p1", "reconcile_rooms", {"sheet_ids": ["set.pdf", "set.pdf#2"]},
                                   "http://127.0.0.1:1", token=tok)
        assert rec["json"]["unmatched"][0]["room"] == "120"
    finally:
        agent_tokens.revoke_turn(tok)


# ── the plan index answers first (live 2026-10-18, AE-102) ────────────────────────────────────────────────────────
# The index read the room finish schedule from its drawn grid, one cell per column, under the grouped headers the set
# prints (FLOOR FINISHES / MATERIAL, WALL FINISHES N E S W). The text re-read put "RB1" in every room number and left
# every floor blank, so the agent reported the takeoff unreconciled. Both tools now answer from the index.

def _cell(text, x0):
    return {"text": text, "bbox": [x0, 0.30, x0 + 0.04, 0.31]}


INDEX = {
    "sheets": [{"key": "schedule.pdf", "role": "schedule", "sheet_no": "AE-601"},
               {"key": "set.pdf", "role": "plan", "sheet_no": "AE-102"},
               {"key": "set.pdf#2", "role": "plan", "sheet_no": "M-102"}],
    "rooms": [{"tag": "200.05", "name": "CONFERENCE", "sheet": "set.pdf", "bbox": [0.4, 0.4, 0.42, 0.41]},
              {"tag": "200Q", "name": "BREAK ROOM", "sheet": "set.pdf", "bbox": [0.5, 0.4, 0.52, 0.41]},
              {"tag": "200.07", "name": "OFFICE", "sheet": "set.pdf", "bbox": [0.6, 0.4, 0.62, 0.41]},
              {"tag": "200.05", "name": "CONFERENCE", "sheet": "set.pdf#2", "bbox": [0.4, 0.4, 0.42, 0.41]}],
    "unmatched_tags": [{"tag": "07", "name": "", "sheet": "set.pdf", "bbox": [0.7, 0.1, 0.71, 0.11]},
                       {"tag": "200.99", "name": "STORAGE", "sheet": "set.pdf", "bbox": [0.8, 0.4, 0.82, 0.41]}],
    "tables": [{"kind": "room-finish", "sheet": "schedule.pdf", "title": {"text": "ROOM FINISH SCHEDULE"},
                "headers": ["ROOM NO.", "ROOM NAME", "FLOOR FINISHES MATERIAL", "BASE", "WALL FINISHES N", "CEILING"],
                "rows": [{"key": k, "sheet": "schedule.pdf", "cells": {
                    "ROOM NO.": _cell(k, 0.1), "ROOM NAME": _cell(n, 0.15), "FLOOR FINISHES MATERIAL": _cell(f, 0.2),
                    "BASE": _cell("RB1", 0.25), "WALL FINISHES N": _cell("PT1", 0.3), "CEILING": _cell("ACT1", 0.35)}}
                    for k, n, f in (("200.05", "CONFERENCE", "CPT2"), ("200Q", "BREAK ROOM", "LVT2"),
                                    ("200.07", "OFFICE", "CPT2"))]}],
}


def test_the_schedule_is_read_from_the_index_with_its_grouped_headers(ws, monkeypatch):
    monkeypatch.setattr(main.plan_index, "graph", lambda d: INDEX)
    out = ws.post(READ, headers=HDR, json={"sheet_id": "schedule.pdf"}).json()
    assert out["source"] == "plan_index"
    rooms = {x["number"]: x for x in out["tables"][0]["rooms"]}
    assert rooms["200.05"]["floor"] == ["CPT2"] and rooms["200Q"]["floor"] == ["LVT2"]
    assert rooms["200.05"]["base"] == ["RB1"] and rooms["200.05"]["walls"] == {"N": ["PT1"]}
    assert rooms["200.05"]["cells_norm"]["floor"] == [0.2, 0.3, 0.24, 0.31]
    # a sheet the index has no schedule for still reads its text
    assert ws.post(READ, headers=HDR, json={"sheet_id": "set.pdf"}).json()["source"] == "sheet_text"


def test_reconcile_answers_from_the_index_on_the_finish_plans(ws, monkeypatch):
    monkeypatch.setattr(main.plan_index, "graph", lambda d: INDEX)
    out = ws.post(RECON, headers=HDR, json={}).json()
    assert out["source"] == "plan_index"
    assert {x["sheet_id"] for x in out["resolved"]} == {"set.pdf"}, "the architectural plan, not the M-sheet repeat"
    room = next(x for x in out["resolved"] if x["room"] == "200.05")
    assert room["status"] == "resolved" and room["finishes"][0]["code"] == "CPT2"
    assert room["finishes"][0]["surface"].startswith("FLOOR"), "the floor column leads, as the resolver ranks it"
    assert [u["room"] for u in out["unmatched"]] == ["200.99"], "a room number no row answers for"
    assert out["ignored_tags"] == 1, "the keyed-note bubble 07 is not an unscheduled room"


def test_while_the_index_rebuilds_the_schedule_tools_wait_instead_of_reading_the_text(ws, tmp_path):
    """Live 2026-10-19, Office AE-102 right after a deploy re-indexed the set: the text fallback garbled the schedule
    (0 rooms reconciled, 66 "unmatched") and the chat said no room finish schedule existed."""
    import plan_index
    state = plan_index._state_path(tmp_path / "p1")
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"version": 1, "state": "indexing", "progress": {"stage": "grid", "done": 3, "total": 13}}))
    for url, body in ((RECON, {}), (READ, {"sheet_id": "schedule.pdf"})):
        out = ws.post(url, headers=HDR, json=body).json()
        assert out["status"] == "index_building" and "call this tool again" in out["next"]
        assert "do not tell the person a schedule is missing" in out["next"].lower()
    # a crop is an explicit ask to read a region's text: it still reads
    r = ws.post(READ, headers=HDR, json={"sheet_id": "schedule.pdf", "crop": {"x0": 0, "y0": 0, "x1": 1, "y1": 1}})
    assert r.status_code == 200 and r.json().get("status") != "index_building"
    state.write_text(json.dumps({"version": 1, "state": "ready"}))
    assert ws.post(RECON, headers=HDR, json={}).json().get("status") != "index_building"
