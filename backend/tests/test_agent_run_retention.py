import json

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import db
import main
import users
from agent_runtime import runs
from test_agent_runs import files, events
from test_db import database

PRIVATE = "fixture-private-diagnostic-words"


@pytest.fixture(params=["files", "postgres"])
def retained(request, monkeypatch):
    request.getfixturevalue("files")
    if request.param == "postgres":
        request.getfixturevalue("database")
        monkeypatch.setenv("OTP_COLLAB_STORE", "postgres")
        db.migrate()
        import otp_users
        from conftest import TEST_ROSTER
        monkeypatch.setattr(otp_users, "load", lambda: [
            {"email": f"{name.split()[0].lower()}@example.invalid", "name": name, "role": role}
            for name, role in TEST_ROSTER.items()])
    calls = []
    def chat(*args, on_event=None, **kwargs):
        calls.append(args)
        runs.intent("", "create_project", {"name": PRIVATE}, PRIVATE)
        runs.report({"json": {"operation_id": "fixture-operation"}})
        on_event("delta", {"text": PRIVATE})
        return {"reply": PRIVATE, "actions": [], "stopped": False}
    monkeypatch.setattr(main, "_chat_entry", lambda: chat)
    client = TestClient(main.app)
    body = {"message": PRIVATE, "turn_id": "retention-turn-one"}
    response = client.post("/api/assistant/stream", json=body)
    assert response.status_code == 200, response.text
    start = events(response)[0]
    return client, body, start["run_id"], calls


def test_summary_is_allowlisted_and_removal_keeps_idempotency_without_private_content(retained, monkeypatch):
    client, body, run_id, calls = retained
    base = f"/api/assistant/runs/{run_id}"
    before = client.get(base + "/summary").json()
    assert before["tool_intents"] == 1 and before["tools"] == {"create_project": 1}
    assert PRIVATE not in json.dumps(before) and "arguments" not in before
    assert before["verification"] == "not_graded" and before["automatic_execution_resume"] is False
    removed = client.post(base + "/redact", json={"confirm": True})
    removed.raise_for_status()
    assert removed.json()["diagnostic_content_removed"] is True
    page = client.get(base + "/events").json()
    assert page["state"] == "redacted" and page["events"] == []
    assert PRIVATE not in json.dumps(page) and "call_id" not in page["intents"][0]
    assert page["intents"][0]["references"]["operation_id"] == "fixture-operation"
    monkeypatch.setattr(main, "_chat_entry", lambda: lambda *_a, **_k: pytest.fail("redaction restarted execution"))
    replay = client.post("/api/assistant/stream", json=body)
    assert replay.status_code == 409 and replay.json()["detail"]["code"] == "run_exists"
    assert client.post("/api/assistant/stream", json={**body, "message": "changed"}).status_code == 409
    assert len(calls) == 1
    assert client.post(base + "/redact", json={"confirm": True}).json() == removed.json()
    # Tombstone data and duplicate protection survive closing the SQL pool.
    db.close()
    assert client.get(base + "/summary").json()["diagnostic_content_removed"] is True


def test_other_seats_agents_and_unconfirmed_requests_cannot_remove_evidence(retained):
    import agent_tokens
    client, _, run_id, _ = retained
    path = f"/api/assistant/runs/{run_id}/redact"
    for body in ({}, {"confirm": "true"}, {"confirm": 1}, {"confirm": False}, {"confirm": True, "extra": "bad"}):
        assert client.post(path, json=body).status_code == 422
    other = TestClient(main.app); other.cookies.set("spline_session", users.make_token("Lee Lead"))
    assert other.post(path, json={"confirm": True}).status_code == 404
    assert other.get(path.replace("/redact", "/summary")).status_code == 404
    agent = TestClient(main.app); agent.cookies.clear()
    agent.headers["X-Spline-Agent-Token"] = agent_tokens.mint_turn("Pat Manager")
    assert agent.post(path, json={"confirm": True}).status_code in (403, 404)
    assert client.get(path.replace("/redact", "/summary")).json()["diagnostic_content_removed"] is False


def test_queued_or_active_worker_evidence_cannot_be_removed_and_tombstones_cannot_be_reopened(files):
    record, _ = runs.claim("pending-retention-turn", "Pat Manager", None, "request")
    with pytest.raises(HTTPException) as error:
        runs.redact(record["run_id"], "Pat Manager")
    assert error.value.status_code == 409
    runs.append(record["run_id"], "Pat Manager", "final", {"reply": PRIVATE})
    runs.redact(record["run_id"], "Pat Manager")
    for callback in (lambda: runs.start(record["run_id"], "Pat Manager", "c"),
                     lambda: runs.append(record["run_id"], "Pat Manager", "delta", {"text": PRIVATE})):
        with pytest.raises(runs.RunStorageFailure): callback()
    same, fresh = runs.claim("pending-retention-turn", "Pat Manager", None, "request")
    assert not fresh and same["state"] == "redacted" and PRIVATE not in json.dumps(same)
