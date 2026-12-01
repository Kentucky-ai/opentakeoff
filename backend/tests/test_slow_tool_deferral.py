"""A slow tool is never started when the turn cannot let it finish (live 2026-10-19, Restaurant: electrical_takeoff
started with 13 s left, timed out "outcome unknown" and showed a red step; the same call ran clean next round)."""
import pytest

import agent_tools
from agent_runtime.budget import BudgetDeferred, ExecutionBudget, budget_scope


def _budget(left: float) -> ExecutionBudget:
    return ExecutionBudget(deadline=1000.0 + left, max_tool_calls=50, max_operations=50, clock=lambda: 1000.0)


def test_a_slow_tool_with_too_little_turn_left_is_deferred_not_failed():
    with budget_scope(_budget(13.0)):
        with pytest.raises(BudgetDeferred) as e:
            agent_tools._defer_if_too_late("electrical_takeoff", 120.0)
    assert e.value.deferred and "call it again then" in str(e.value)


def test_enough_time_quick_tools_and_self_waiting_tools_run():
    with budget_scope(_budget(80.0)):
        agent_tools._defer_if_too_late("electrical_takeoff", 120.0)
    with budget_scope(_budget(5.0)):
        agent_tools._defer_if_too_late("get_annotations", 30.0)       # quick: the API default, never deferred here
        agent_tools._defer_if_too_late("floor_takeoff", 75.0)         # bounds its own wait (wait_s)
    agent_tools._defer_if_too_late("electrical_takeoff", 120.0)       # no turn budget (MCP path): never deferred


def test_a_sheet_image_is_never_deferred_by_its_ceiling(monkeypatch):
    """Live 2026-10-19, Church: get_sheet_image (90 s default ceiling, usually seconds) was deferred with 45 s left."""
    calls = []
    monkeypatch.setattr(agent_tools, "_defer_if_too_late", lambda name, timeout: calls.append(name))
    monkeypatch.setattr(agent_tools, "_service_ready", lambda spec: True)
    monkeypatch.setattr(agent_tools, "suite_allows", lambda spec, pid: True)
    monkeypatch.setattr(agent_tools, "_loopback", lambda *a, **k: (_ for _ in ()).throw(agent_tools.ToolError("stop here")))
    with budget_scope(_budget(45.0)):
        with pytest.raises(agent_tools.ToolError):
            agent_tools._run_tool("p1", "get_sheet_image", {"sheet_id": "s.pdf"}, "http://x", token="t")
    assert calls == []


def test_a_deferral_ends_the_time_segment_so_the_turn_continues_in_a_fresh_one():
    """Live 2026-10-19, Bank: drywall and ceilings deferred with 13 s left and the reply asked for "continue"; the
    turn has continuation segments, so the deferral ends this one and the tool runs in the next, same turn."""
    b = _budget(13.0)
    with budget_scope(b):
        with pytest.raises(BudgetDeferred):
            agent_tools._defer_if_too_late("ceiling_takeoff", 120.0)
    assert b.exhausted()


