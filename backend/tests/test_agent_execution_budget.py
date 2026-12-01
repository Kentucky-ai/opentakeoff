"""A model batch and a composite handler cannot evade turn execution limits."""
import json
from types import SimpleNamespace as Block

import httpx
import pytest

import agent_tools
from agent_runtime.budget import BudgetExceeded, ExecutionBudget, budget_scope, current_budget


def test_each_composite_http_request_consumes_the_shared_operation_budget(monkeypatch):
    real_client = httpx.Client
    requests, created = [], []

    def respond(request):
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(200, json=[])
        if request.url.path == "/api/projects":
            created.append(json.loads(request.content)["name"])
            return httpx.Response(200, json={"id": "p1", "name": "Sample"})
        pytest.fail("header mutation must not run after the two-request budget")

    monkeypatch.setattr(httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(respond), **kw))
    budget = ExecutionBudget(10, 3, 2, clock=lambda: 0)
    with budget_scope(budget), pytest.raises(agent_tools.ToolError, match="earlier effects.*may have completed"):
        agent_tools.run_tool("", "create_project", {"name": "Sample", "address": "Test address"}, "http://local")
    assert len(requests) == 2 and created == ["Sample"]
    assert budget.operations == 2
    assert current_budget() is None


def test_request_timeout_is_bounded_by_remaining_time(monkeypatch):
    observed = []
    real_client = httpx.Client

    def client(**kw):
        observed.append(kw["timeout"])
        return real_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})), **kw)

    monkeypatch.setattr(httpx, "Client", client)
    with budget_scope(ExecutionBudget(10, 2, 2, clock=lambda: 8)):
        agent_tools.run_tool("p1", "get_annotations", {}, "http://local")
    assert observed == [2]


def test_stop_and_scope_cleanup_do_not_leak_budget_to_another_turn():
    budget = ExecutionBudget(10, 1, 1, clock=lambda: 0, stopped=lambda: True)
    with budget_scope(budget):
        with pytest.raises(BudgetExceeded, match="stopped by the person"):
            budget.begin_operation(30)
    assert current_budget() is None and budget.operations == 0
    other = ExecutionBudget(10, 1, 1, clock=lambda: 0)
    with budget_scope(other):
        other.begin_tool()
        assert current_budget() is other
    assert other.tool_calls == 1


def test_analysis_allows_one_identical_retry_then_requires_a_changed_input():
    budget=ExecutionBudget(100,20,100,clock=lambda:0)
    args={'sheet_id':'fictional.pdf','region':[0,0,.5,.5]}
    budget.begin_tool('detect_rooms',args,'fictional')
    budget.begin_tool('detect_rooms',dict(reversed(list(args.items()))),'fictional')
    with pytest.raises(BudgetExceeded,match='identical analysis input'):
        budget.begin_tool('detect_rooms',args,'fictional')
    budget.begin_tool('detect_rooms',{**args,'region':[.5,0,1,.5]},'fictional')
    budget.begin_tool('detect_rooms',args,'other-project')


def test_budget_exceptions_carry_the_deferred_marker_only_for_unspent_budget():
    from agent_runtime.budget import BudgetDeferred
    assert BudgetDeferred("x").deferred is True and BudgetExceeded("x").deferred is False
    b = ExecutionBudget(deadline=0.0, max_tool_calls=1, max_operations=1, clock=lambda: 1.0)
    with pytest.raises(BudgetExceeded) as e:
        b.begin_tool()
    assert e.value.deferred
