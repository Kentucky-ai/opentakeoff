"""One-Click's flood fill (one_click, detect_rooms) is off the AGENT surface, as on the open-source server (owner,
founder retest 2026-11-28: detect_rooms ran 3 min 15 s and answered 40 bogus rooms). The person's canvas tools stay."""
import agent_tools
import pytest
from agent_core import registry


def names(**kw):
    return {s["name"] for s in agent_tools.schemas(True, **kw)}


def test_gated_tools_are_not_listed_anywhere_an_agent_looks():
    for kw in ({}, {"include_legacy_geometry": True}, {"include_unavailable": True, "include_legacy_geometry": True}):
        assert not (names(**kw) & set(agent_tools.GATED_TOOLS))
    assert "trace_room" in names(include_unavailable=True)


def test_the_mcp_catalog_does_not_list_them():
    import mcp_api
    assert not ({t["name"] for t in mcp_api.catalog()} & set(agent_tools.GATED_TOOLS))


@pytest.mark.parametrize("tool", ["one_click", "detect_rooms"])
def test_a_call_is_refused_with_the_tools_that_work(tool):
    with pytest.raises(agent_tools.ToolError) as e:
        agent_tools.run_tool_v1("p1", tool, {"sheet_id": "a.pdf#1"}, "http://x")
    for word in ("trace_room", "floor_takeoff", "measure_polygon"):
        assert word in str(e.value)


def test_the_registry_refuses_it_the_same_way(monkeypatch):
    reg = registry.Registry.__new__(registry.Registry)
    out = reg.execute("detect_rooms", {})
    assert out["is_error"] and "floor_takeoff" in str(out["json"])


def test_the_lab_switch_lifts_the_gate(monkeypatch):
    monkeypatch.setenv("OPENTAKEOFF_ONE_CLICK", "1")
    assert {"one_click", "detect_rooms"} <= names(include_unavailable=True, include_legacy_geometry=True)


def test_the_engine_stays_for_the_persons_canvas():
    """Only the agent surface is gated: the browser's One-Click (frontend/src/lib) and the engine route are not removed."""
    import pathlib
    root = pathlib.Path(__file__).parents[1]
    assert "canvas/agent-one-click" in (root / "main.py").read_text()
    assert (pathlib.Path(__file__).parents[2] / "frontend/src/lib/reading/candidates/detectRooms.ts").exists()
