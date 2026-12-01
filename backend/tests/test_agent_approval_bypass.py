"""Adversarial approval attempts: wrong seat, expiry after grant, altered payloads, replays, cross-project."""
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import agent_tokens
import main
import users
from agent_runtime import approvals
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import ScopeItem, Measure

from test_agent_approvals import env, pending  # noqa: F401  (fixtures and helper)


def seat(name):
    client = TestClient(main.app)
    client.cookies.clear()
    client.cookies.set("spline_session", users.make_token(name))
    return client


def expire(pid, approval_id):
    ann = main._read_annotations(pid)
    ann[approvals.KEY][approval_id]["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    main._write_annotations(pid, ann, server_state=True)


def merged(pid):
    return len(pipeline.load_model(pid).scope_items) == 1


def test_another_editing_seat_cannot_decide_someone_elses_request(env):
    user, agent, pid = env
    path, args, url, record = pending(env)
    for name in ("Sam Estimator", "Lee Lead"):
        other = seat(name)
        assert other.post(url + "/decision", json={"approve": True}).status_code in (403, 404)
        assert other.get(url).status_code in (403, 404)
    assert user.get(url).json()["state"] == "pending"
    assert agent.post(path, json={**args, "approval_id": record["approval_id"]}).status_code == 409
    assert not merged(pid)


def test_read_only_and_signed_out_callers_cannot_decide(env):
    user, agent, pid = env
    path, args, url, record = pending(env)
    assert seat("Olive Owner").post(url + "/decision", json={"approve": True}).status_code in (403, 404)
    anon = TestClient(main.app); anon.cookies.clear()
    assert anon.post(url + "/decision", json={"approve": True}).status_code in (401, 403)
    assert user.get(url).json()["state"] == "pending" and not merged(pid)


def test_approval_that_expires_after_the_grant_cannot_run(env):
    user, agent, pid = env
    path, args, url, record = pending(env)
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    expire(pid, record["approval_id"])
    response = agent.post(path, json={**args, "approval_id": record["approval_id"]})
    assert response.status_code == 409 and "expired" in response.text.lower()
    assert not merged(pid)


@pytest.mark.parametrize("alter", [
    {"drop_ids": ["drop", "extra"]}, {"keep_id": "drop", "drop_ids": ["keep"]}, {"locked_ok": True}, {"drop_ids": []}])
def test_altered_payload_cannot_borrow_an_approval(env, alter):
    user, agent, pid = env
    path, args, url, record = pending(env)
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    response = agent.post(path, json={**args, **alter, "approval_id": record["approval_id"]})
    assert response.status_code in (400, 409, 422, 403, 404), response.text
    assert not merged(pid)
    assert user.get(url).json()["state"] == "approved", "a refused attempt leaves the grant unspent"


def test_approval_id_in_header_and_body_agree_and_pending_cannot_run(env):
    user, agent, pid = env
    path, args, url, record = pending(env)
    pending_try = agent.post(path, json={**args, "approval_id": record["approval_id"]})
    assert pending_try.status_code == 409 and not merged(pid), "undecided grant must not execute"
    pending_header = agent.post(path, json=args, headers={"X-Agent-Approval-ID": record["approval_id"]})
    assert pending_header.status_code == 409 and not merged(pid)


def test_approval_is_not_portable_to_another_project_or_seat(env):
    import store
    user, agent, pid = env
    path, args, url, record = pending(env)
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    other = store.create_project("Fictional Second Project")["id"]
    pipeline.save_model(other, pipeline.load_model(pid).model_copy(update={"project_id": other}))
    response = agent.post(f"/api/projects/{other}/scope/merge", json={**args, "approval_id": record["approval_id"]})
    assert response.status_code == 404
    sam = TestClient(main.app); sam.cookies.clear()
    sam.headers["X-Spline-Agent-Token"] = agent_tokens.mint_turn("Sam Estimator")
    assert sam.post(path, json={**args, "approval_id": record["approval_id"]}).status_code in (403, 404)
    assert not merged(pid)


def test_decision_is_single_shot_and_strict(env):
    user, agent, pid = env
    path, args, url, record = pending(env)
    for bad in ({"approve": "true"}, {"approve": 1}, {"approve": True, "approval_id": "x"}, {}):
        assert user.post(url + "/decision", json=bad).status_code == 422
    user.post(url + "/decision", json={"approve": False}).raise_for_status()
    assert user.post(url + "/decision", json={"approve": True}).status_code == 409, "a decline cannot be flipped"
    assert agent.post(path, json={**args, "approval_id": record["approval_id"]}).status_code == 409
    assert not merged(pid)


def test_racing_approve_and_decline_leave_one_consistent_decision(env):
    user, agent, pid = env
    path, args, url, record = pending(env)
    with ThreadPoolExecutor(max_workers=4) as pool:
        codes = list(pool.map(lambda v: seat("Pat Manager").post(url + "/decision", json={"approve": v}).status_code,
                              [True, False, True, False]))
    assert codes.count(200) == 1 and codes.count(409) == 3, codes
    state = user.get(url).json()["state"]
    response = agent.post(path, json={**args, "approval_id": record["approval_id"]})
    assert (response.status_code == 200) == (state == "approved") and merged(pid) == (state == "approved")


def test_committed_approval_replays_but_never_reexecutes_or_widens(env):
    user, agent, pid = env
    path, args, url, record = pending(env)
    user.post(url + "/decision", json={"approve": True}).raise_for_status()
    payload = {**args, "approval_id": record["approval_id"]}
    assert agent.post(path, json=payload).status_code == 200
    model = pipeline.load_model(pid)
    model.scope_items.append(ScopeItem(id="drop", finish_tag="p-1", trade="paint", measure=Measure(area_sf=5)))
    pipeline.save_model(pid, model)
    again = agent.post(path, json=payload)
    assert again.status_code == 200 and again.json().get("replayed") is True
    assert len(pipeline.load_model(pid).scope_items) == 2, "replay of a committed grant must not merge again"
    assert agent.post(path, json={**payload, "drop_ids": ["drop", "keep"], "keep_id": "other"}).status_code in (409, 422)


def test_files_mode_seat_with_account_id_can_decide_its_own_agents_request(env, monkeypatch):
    """The signed-in cookie carries the account ID; a files-mode personal agent token carries only the
    seat name. Both must resolve to the same seat or the review card cannot load the person's own request."""
    import collab.identity as identity
    user, agent, pid = env
    monkeypatch.setattr(identity, "by_name", lambda name: {"user_id": "pat@example.com", "name": name} if name == "Pat Manager" else None)
    me = seat("Pat Manager")
    me.cookies.set("spline_session", users.make_token("Pat Manager", user_id="pat@example.com"))
    path, args, url, record = pending(env)
    assert me.get(url).status_code == 200, "the requester's own signed-in seat must see its request"
    me.post(url + "/decision", json={"approve": True}).raise_for_status()
    assert agent.post(path, json={**args, "approval_id": record["approval_id"]}).status_code == 200 and merged(pid)
