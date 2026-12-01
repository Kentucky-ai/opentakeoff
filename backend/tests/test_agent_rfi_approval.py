"""Destructive RFI authority is enforced at the domain route, not in prose."""
import copy
from conftest import hosted_models_on
import json
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import agent_tokens
import main
import store
from agent_runtime import approvals
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import RFI, ScopeStatus
from test_agent_approvals import env
from test_agent_approval_bypass import seat, expire
try:
    from test_collab_routes import workspace  # noqa: F401
except ImportError:   # the open-source build has no Team code (its tests skip there)
    workspace = None
from test_db import database
from test_collab_file_guard import primary_file_guard


def seed(pid):
    model = pipeline.load_model(pid)
    model.scope_items[0].status = ScopeStatus.missing
    model.rfis = [RFI(id="r1", title="Fictional finish clarification", rationale="Confirm the finish specification",
                      relates_to={"scope_items": [model.scope_items[0].id]}),
                  RFI(id="r2", title="Another independent question")]
    pipeline.save_model(pid, model)


def pending_delete(env):
    user, agent, pid = env[:3]
    seed(pid)
    path = f"/api/projects/{pid}/rfi/r1"
    before = pipeline.load_model(pid).model_dump(mode="json")
    response = agent.delete(path)
    assert response.status_code == 409, response.text
    record = response.json()["detail"]["approval"]
    assert record["preview"]["removed_rfi"]["id"] == "r1"
    assert record["preview"]["scope_status_changes"][0]["to"] == "present"
    assert pipeline.load_model(pid).model_dump(mode="json") == before
    return path, f"/api/projects/{pid}/agent-approvals/{record['approval_id']}", record


def test_only_signed_in_exact_decision_deletes_once_and_replays_after_rfi_is_gone(env):
    user, agent, pid = env
    path, url, record = pending_delete(env)
    assert agent.post(url + "/decision", json={"approve": True}).status_code == 403
    assert seat("Sam Estimator").post(url + "/decision", json={"approve": True}).status_code in (403, 404)
    assert agent.delete(path, params={"approval_id": record["approval_id"]}).status_code == 409
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    params = {"approval_id": record["approval_id"]}
    with ThreadPoolExecutor(max_workers=3) as pool:
        replies = list(pool.map(lambda _: agent.delete(path, params=params), range(3)))
    assert all(r.status_code == 200 for r in replies), [r.text for r in replies]
    assert sum(r.json().get("replayed") is True for r in replies) == 2
    assert [r.id for r in pipeline.load_model(pid).rfis] == ["r2"]
    assert pipeline.load_model(pid).scope_items[0].status == ScopeStatus.present
    assert user.get(url).json()["state"] == "committed"


@pytest.mark.parametrize("fault", ["different_rfi", "changed_model", "expired", "declined", "different_references"])
def test_refused_deletions_preserve_both_rfis_and_leave_no_effect(env, fault):
    user, agent, pid = env
    path, url, record = pending_delete(env)
    user.post(url + "/decision", json={"approve": fault != "declined"}).raise_for_status()
    params, headers = {"approval_id": record["approval_id"]}, {}
    if fault == "different_rfi": path = path[:-2] + "r2"
    if fault == "changed_model":
        model = pipeline.load_model(pid); model.rfis[0].title = "Changed question"; pipeline.save_model(pid, model)
    if fault == "expired": expire(pid, record["approval_id"])
    if fault == "different_references": headers["X-Agent-Approval-ID"] = "approval_different"
    before = pipeline.load_model(pid).model_dump(mode="json")
    response = agent.delete(path, params=params, headers=headers)
    assert response.status_code == 409, response.text
    assert pipeline.load_model(pid).model_dump(mode="json") == before


def test_preview_keeps_a_scope_hold_when_another_open_rfi_still_holds_it(env):
    user, agent, pid = env
    seed(pid)
    model = pipeline.load_model(pid)
    model.rfis[1].relates_to = copy.deepcopy(model.rfis[0].relates_to)
    pipeline.save_model(pid, model)
    response = agent.delete(f"/api/projects/{pid}/rfi/r1")
    record = response.json()["detail"]["approval"]
    assert record["preview"]["scope_status_changes"] == []
    url = f"/api/projects/{pid}/agent-approvals/{record['approval_id']}"
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    agent.delete(f"/api/projects/{pid}/rfi/r1", params={"approval_id": record["approval_id"]}).raise_for_status()
    assert pipeline.load_model(pid).scope_items[0].status == ScopeStatus.missing


def test_submitted_bid_override_requires_the_exact_manager_decision(env):
    user, agent, pid = env
    seed(pid)
    store.update_project(pid, status="submitted")
    path = f"/api/projects/{pid}/rfi/r1"
    response = agent.delete(path, params={"locked_ok": True})
    assert response.status_code == 409
    record = response.json()["detail"]["approval"]
    assert record["preview"]["submitted_bid_override"] is True
    url = f"/api/projects/{pid}/agent-approvals/{record['approval_id']}"
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    assert agent.delete(path, params={"approval_id": record["approval_id"]}).status_code == 409
    agent.delete(path, params={"approval_id": record["approval_id"], "locked_ok": True}).raise_for_status()
    assert [r.id for r in pipeline.load_model(pid).rfis] == ["r2"]


@pytest.mark.parametrize("sql", [False, True])
def test_lost_reply_cannot_repeat_deletion_with_an_uncertain_file_outcome_or_sql_rollback(request, monkeypatch, sql):
    if sql:
        pytest.importorskip("collab.team.store")   # Team storage: the private build only
        workspace = request.getfixturevalue("workspace")
        fixture = (workspace[0], TestClient(main.app), workspace[2])
    else:
        fixture = request.getfixturevalue("env")
    user, agent, pid = fixture
    agent.cookies.clear(); agent.headers["X-Spline-Agent-Token"] = agent_tokens.mint_turn("Pat Manager")
    path, url, record = pending_delete(fixture)
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    original = pipeline.record_and_project
    def lost(*a, **kw):
        original(*a, **kw)
        raise OSError("lost deletion response")
    monkeypatch.setattr(pipeline, "record_and_project", lost)
    params = {"approval_id": record["approval_id"]}
    with pytest.raises(OSError): agent.delete(path, params=params)
    monkeypatch.setattr(pipeline, "record_and_project", original)
    if sql:
        assert [r.id for r in pipeline.load_model(pid).rfis] == ["r1", "r2"]
        assert user.get(url).json()["state"] == "approved"
        agent.delete(path, params=params).raise_for_status()
    else:
        assert [r.id for r in pipeline.load_model(pid).rfis] == ["r2"]
        assert user.get(url).json()["state"] == "outcome_unknown"
        assert agent.delete(path, params=params).status_code == 409


