"""a tester's sandbox 2026-10-22 ("the assistant is looping trying to put together an estimate"): on 7ff27833, with #779's
speed fix live, his estimate turns spent their rounds on refusals the server could answer itself.

- derive_base sent four times with one identical "no sheet is in this takeoff run yet. Open each sheet ... with
  open_sheet, then retry", then derive_base and derive_transitions four more times each;
- send_takeoff_to_estimate refused "Read the estimate first" before its first send;
- estimate_summary "not available in this turn" on follow-ups with no estimating word, each paying a discover_tools round.
"""
import json

import httpx

import agent_tools
from agent_runtime import tool_catalog
from test_agent_model_revision import _mock


def test_a_write_refused_for_an_unopened_sheet_opens_it_and_runs_once(monkeypatch):
    sent = []

    def handle(request):
        sent.append(request.url.path)
        if request.url.path.endswith("/agent-open-sheet"):
            assert json.loads(request.content) == {"sheet_id": "plan.pdf#35"}
            return httpx.Response(200, json={"opened": True, "sheet_id": "plan.pdf#35"})
        if sum(not p.endswith("/agent-open-sheet") for p in sent) == 1:
            return httpx.Response(409, json={"detail": {"code": "sheets_not_picked", "sheets": ["plan.pdf#35"], "message": (
                "Not written: no sheet is in this takeoff run yet. Open each sheet the work is on with open_sheet "
                "(it joins this run), then retry.")}})
        return httpx.Response(200, json={"runs": 3})

    _mock(monkeypatch, handle)
    out = agent_tools.run_tool("p1", "derive_base", {"source_condition": "CPT-1", "condition": "RB-1"}, "http://local", token="t")
    assert not out.get("is_error")
    assert [p.endswith("/agent-open-sheet") for p in sent] == [False, True, False]     # refused, opened, ran


def test_the_floor_lock_on_the_persons_picked_sheets_is_never_opened_around(monkeypatch):
    sent = []

    def handle(request):
        sent.append(request.url.path)
        return httpx.Response(403, json={"detail": {"code": "floor_sheet_not_picked", "sheets": ["plan.pdf#9"],
                                                    "message": "Not written: floor area on plan.pdf#9"}})

    _mock(monkeypatch, handle)
    try:
        agent_tools.run_tool("p1", "derive_base", {"source_condition": "CPT-1", "condition": "RB-1"}, "http://local", token="t")
    except agent_tools.ToolError as error:
        assert error.code == "floor_sheet_not_picked"
    assert not any(p.endswith("/agent-open-sheet") for p in sent) and len(sent) == 1


def test_sending_the_takeoff_reads_the_revision_itself(monkeypatch):
    def handle(request):
        if request.method == "GET":
            assert request.url.path.endswith("/cross-reference")
            return httpx.Response(200, json={"rev": 4})
        assert request.url.path.endswith("/canvas/commit") and request.headers["If-Match"] == "4"
        return httpx.Response(200, json={"committed": []}, headers={"X-Model-Revs": "p1:5"})

    seen = _mock(monkeypatch, handle)
    revisions = {}
    agent_tools.run_tool("p1", "send_takeoff_to_estimate", {}, "http://local", token="t", revisions=revisions)
    assert [r.method for r in seen] == ["GET", "POST"] and revisions == {"p1": 5}


def test_every_project_turn_offers_the_estimates_three_steps():
    assert {"estimate_summary", "build_estimate", "send_takeoff_to_estimate"} <= tool_catalog.BASE


