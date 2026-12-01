"""Agent estimate writes are checked against the revision the agent READ, and conflicts
come back intact.

Before: the executor fetched /model/rev right before each write, so the check only covered
the milliseconds between that fetch and the write. An agent that read the estimate, then
wrote after a person had changed it, sent the person's NEW revision and overwrote the change.
"""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

import agent_tools
import config
import main
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateAddon, Measure, ScopeItem, WorksheetModel

WRITES = [
    ("set_alternate", {"label": "ALT 1"}),
    ("log_correction", {"corrections": [{"tag": "P-1", "action": "confirmed"}]}),
    ("scope_merge", {"keep_id": "s", "drop_ids": ["old"]}),
    ("create_rfi", {"title": "Check tile"}),
    ("resolve_rfi", {"rfi_id": "r"}),
    ("delete_rfi", {"rfi_id": "r"}),
    ("build_estimate", {}),
    ("raise_decision", {"title": "Check tile", "options": [{"label": "Option A"}, {"label": "Option B"}]}),
]


def _mock(monkeypatch, handle):
    seen = []
    real_client = httpx.Client

    def record(request):
        seen.append(request)
        return handle(request)

    monkeypatch.setattr(httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(record), **kw))
    return seen


@pytest.mark.parametrize("name,args", WRITES)
def test_estimate_writes_send_the_revision_the_agent_read(monkeypatch, name, args):
    def handle(request):
        assert request.headers[agent_tools.AGENT_TOKEN_HEADER] == "synthetic-turn-token"
        assert not request.url.path.endswith("/model/rev"), "the write must not re-read the CURRENT revision"
        assert request.headers["If-Match"] == "7"
        if request.content:
            assert json.loads(request.content)["base_rev"] == 7
        return httpx.Response(200, json={"rfis": [], "estimate_lines": [], "questions": []},
                              headers={"X-Model-Revs": "p1:8"})

    seen = _mock(monkeypatch, handle)
    revisions = {"p1": 7}
    out = agent_tools.run_tool("p1", name, args, "http://local", token="synthetic-turn-token", revisions=revisions)
    assert len(seen) == 1 and seen[0].method == agent_tools.BY_NAME[name]["method"]
    assert revisions == {"p1": 8}          # its own save is the only revision in between
    if isinstance(out["json"], dict):
        assert out["json"]["rev"] == 8


@pytest.mark.parametrize("name,args", [w for w in WRITES if w[0] not in agent_tools.SELF_READ_WRITES])
def test_a_write_without_a_read_is_refused_unsent(monkeypatch, name, args):
    seen = _mock(monkeypatch, lambda request: pytest.fail("nothing may be sent"))
    with pytest.raises(agent_tools.ToolError, match="Read the estimate first: call estimate_summary, then call " + name):
        agent_tools.run_tool("p1", name, args, "http://local", revisions={"other-project": 3})
    assert seen == []


@pytest.mark.parametrize("name,args", [
    ("get_project_model", {}), ("list_rfis", {}), ("list_alternates", {}), ("list_decisions", {}),
    ("estimate_summary", {}), ("scope_duplicates", {}),
])
def test_estimate_reads_record_and_show_their_revision(monkeypatch, name, args):
    _mock(monkeypatch, lambda request: httpx.Response(200, json={
        "rev": 4, "rfis": [], "alternates": [], "questions": [], "groups": [], "tags": [], "counts": {},
        "lines": [], "totals": {"bid_total": 0}}))
    revisions = {}
    out = agent_tools.run_tool("p1", name, args, "http://local", revisions=revisions)
    assert revisions == {"p1": 4}
    assert out["json"]["rev"] == 4


def test_a_write_answered_with_someone_elses_revision_keeps_the_read_baseline(monkeypatch):
    """Rev 8 was somebody else's, rev 9 ours: the agent has not seen 8, so it stays on 7 and
    its next whole-model write is refused instead of silently building on a change it never read."""
    _mock(monkeypatch, lambda request: httpx.Response(200, json={"rfis": []}, headers={"X-Model-Revs": "p1:9"}))
    revisions = {"p1": 7}
    agent_tools.run_tool("p1", "create_rfi", {"title": "Check tile"}, "http://local", revisions=revisions)
    assert revisions == {"p1": 7}


@pytest.fixture
def live(tmp_path, monkeypatch):
    """A real backend behind the agent's loopback, and a person editing in a browser."""
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", "synthetic-agent-revisions")
    pid = store.create_project("Maple Clinic")["id"]
    pipeline.save_model(pid, WorksheetModel(project_id=pid, addons=[EstimateAddon(id="a", name="Site allowance", qty=1)],
                                            scope_items=[ScopeItem(id="s", finish_tag="LVT-1", measure=Measure(area_sf=20)),
                                                         ScopeItem(id="old", finish_tag="lvt-1")]))
    agent = TestClient(main.app)

    def handle(request):
        response = agent.request(request.method, request.url.path, params=request.url.params,
                                 content=request.content, headers=dict(request.headers))
        return httpx.Response(response.status_code, content=response.content, headers=dict(response.headers))

    seen = _mock(monkeypatch, handle)
    return pid, TestClient(main.app), seen


@pytest.mark.parametrize("name,args", [("build_estimate", {}), ("scope_merge", {"keep_id": "s", "drop_ids": ["old"]})])
def test_agent_write_after_a_person_changed_the_estimate_is_refused(live, name, args):
    """The #44 repro: the agent reads (rev 1), the person sets the add-on qty (rev 2), the agent
    writes. Before the fix the write carried rev 2 (read just before writing) and went through."""
    pid, human, seen = live
    revisions = {}
    agent_tools.run_tool(pid, "get_project_model", {}, "http://local", revisions=revisions)
    assert revisions == {pid: 1}
    human.post(f"/api/projects/{pid}/edit", json={"target": "addon_update", "id": "a", "fields": {"qty": 2},
                                                  "base_rev": 1}).raise_for_status()
    result = agent_tools.run_tool(pid, name, args, "http://local", revisions=revisions)
    assert result["is_error"] is True
    detail = result["json"]["detail"]
    assert result["json"]["status"] == 409 and detail["error"] == "stale_model_rev"
    assert (detail["base_rev"], detail["current_rev"]) == (1, 2)
    assert "changed since you read it" in result["json"]["message"] and "Re-read" in result["json"]["message"]
    assert "do not retry" in result["json"]["message"]
    model = pipeline.load_model(pid)
    assert model.rev == 2 and model.addons[0].qty == 2 and len(model.scope_items) == 2
    # the refusal never re-read on its own: re-reading is the agent's next step, then it may retry
    calls = len(seen)
    agent_tools.run_tool(pid, "get_project_model", {}, "http://local", revisions=revisions)
    assert revisions == {pid: 2} and len(seen) == calls + 1
    ok = agent_tools.run_tool(pid, name, args, "http://local", revisions=revisions)
    assert not ok.get("is_error") and revisions == {pid: 3}
    assert pipeline.load_model(pid).addons[0].qty == 2


def test_agent_consecutive_writes_advance_across_its_own_saves(live):
    pid, _human, _seen = live
    revisions = {}
    agent_tools.run_tool(pid, "list_rfis", {}, "http://local", revisions=revisions)
    agent_tools.run_tool(pid, "create_rfi", {"title": "Confirm base height"}, "http://local", revisions=revisions)
    assert revisions == {pid: 2}
    out = agent_tools.run_tool(pid, "build_estimate", {}, "http://local", revisions=revisions)   # whole-model: base 2 == current
    assert not out.get("is_error") and revisions == {pid: 3}


def test_field_conflict_details_are_returned_untruncated(monkeypatch):
    detail = {"error": "field_conflict", "base_rev": 7, "current_rev": 8, "conflicts": [
        {"field": "unit_cost", "yours": 5, "theirs": 8, "changed_by": "Dana", "changed_at": "2026-10-12"} for _ in range(30)
    ]}
    seen = _mock(monkeypatch, lambda request: httpx.Response(409, json={"detail": detail}))
    result = agent_tools.run_tool("p1", "set_alternate", {"label": "ALT 1"}, "http://local", revisions={"p1": 7})
    assert result["json"]["detail"] == detail
    assert result["is_error"] is True
    assert "do not retry" in result["json"]["message"] and "both values" in result["json"]["message"]
    assert len(seen) == 1


def test_a_question_raised_without_a_read_reads_the_current_revision_itself(monkeypatch):
    """raise_decision only appends a question, so the server reads the revision for it (open-model eval v4: 4 of 24
    pilot failures were "checked against the revision you last read"). The write still carries that revision."""
    args = next(a for n, a in WRITES if n == "raise_decision")

    def handle(request):
        if request.method == "GET":
            assert request.url.path.endswith("/cross-reference")
            return httpx.Response(200, json={"rev": 11})
        assert request.headers["If-Match"] == "11"
        return httpx.Response(200, json={"questions": []}, headers={"X-Model-Revs": "p1:12"})

    seen = _mock(monkeypatch, handle)
    revisions = {}
    agent_tools.run_tool("p1", "raise_decision", args, "http://local", token="t", revisions=revisions)
    assert [r.method for r in seen] == ["GET", "POST"] and revisions == {"p1": 12}
