"""'Run a doors takeoff on this sheet' stays on that sheet (owner 2026-12-02): on a demolition plan with no door tags the
run took the doors off A101A and the schedules instead, so nothing appeared on the sheet the person was looking at. With
only_these the Assistant's run_takeoff keeps to the sheets asked for (the engine's strict_sheets, as the AI takeoff
launcher does); "this sheet" is the one on screen."""
import agent_tools
import floor_auto
from procedures import engine


def _capture(monkeypatch):
    seen = {}
    monkeypatch.setattr(floor_auto, "TurnCaller", lambda *a, **k: object())
    monkeypatch.setattr(agent_tools, "_base_is_derived", lambda *a: None)
    monkeypatch.setattr(agent_tools, "_floors_need_tracing", lambda *a: None)

    def fake_run(project_id, trade, sheets, _x, options):
        seen.update(trade=trade, sheets=sheets, strict=options.get("strict_sheets", False), screen=options.get("screen_sheet"))
        return {"status": "none_proposed", "text": ""}
    monkeypatch.setattr(engine, "run", fake_run)
    return seen


def test_this_sheet_keeps_the_run_on_the_sheet_on_screen(monkeypatch):
    seen = _capture(monkeypatch)
    agent_tools._h_run_takeoff("p1", {"trade": "doors_windows", "screen_sheet": "set.pdf#4", "only_these": True}, "http://x", "t", [])
    assert seen["sheets"] == ["set.pdf#4"] and seen["strict"] is True


def test_named_sheets_with_only_these_are_strict(monkeypatch):
    seen = _capture(monkeypatch)
    agent_tools._h_run_takeoff("p1", {"trade": "doors_windows", "sheets": ["set.pdf#2"], "only_these": True}, "http://x", "t", [])
    assert seen["sheets"] == ["set.pdf#2"] and seen["strict"] is True


def test_without_only_these_the_record_may_pick(monkeypatch):
    seen = _capture(monkeypatch)
    agent_tools._h_run_takeoff("p1", {"trade": "doors_windows", "screen_sheet": "set.pdf#4"}, "http://x", "t", [])
    assert seen["sheets"] is None and seen["strict"] is False and seen["screen"] == "set.pdf#4"


def test_the_tool_offers_only_these():
    tool = next(t for t in agent_tools.TOOLS if t["name"] == "run_takeoff")
    assert "only_these" in tool["input_schema"]["properties"]
