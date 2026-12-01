"""Durable evidence and replay are independent of planner prose or live credentials."""
import chat_runtime
import copy
from conftest import hosted_models_on
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

import config
import llm
import main
import otp_users
import store
import users
from agent_runtime import runs
from agent_runtime.receipts import digest
from test_cerebras_provider import Wire, provider
from test_db import database
from conftest import TEST_ROSTER


@pytest.fixture
def files(monkeypatch, tmp_path):
    monkeypatch.setenv("OTP_COLLAB_STORE", "files")
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(llm, "assistant_configured", lambda: True)
    monkeypatch.setattr(config, "AGENT_TOKEN", "fictional-run-token")
    monkeypatch.setattr(otp_users, "roster", lambda: dict(TEST_ROSTER))
    return tmp_path


def events(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def test_file_claim_survives_a_fresh_process_and_conflicting_payload_is_refused(files):
    record, fresh = runs.claim("stable-turn", "Pat Manager", None, "request-one")
    assert fresh
    with runs.bind(record["run_id"], "Pat Manager"):
        runs.intent("", "create_project", {"name": "Fictional new project"}, "pending-call")
    code = """import json,sys; from pathlib import Path; import config; from agent_runtime import runs
config.WORKSPACE_DIR=Path(sys.argv[1])
record,fresh=runs.claim('stable-turn','Pat Manager',None,'request-one')
print(json.dumps({'fresh':fresh,'intents':record['intents'],'resume':record['automatic_execution_resume']}))
"""
    process = subprocess.run([sys.executable, "-c", code, str(files)], cwd=Path(__file__).resolve().parents[1],
                             check=True, capture_output=True, text=True)
    observed = json.loads(process.stdout.splitlines()[-1])
    assert not observed["fresh"] and observed["intents"][0]["state"] == "prepared"
    assert observed["resume"] is False
    with pytest.raises(Exception) as error:
        runs.claim("stable-turn", "Pat Manager", None, "different-request")
    assert error.value.status_code == 409
    with pytest.raises(Exception) as error:
        runs.get(record["run_id"], "Lee Lead")
    assert error.value.status_code == 404


def test_sql_claim_events_and_references_survive_reconnect(database, monkeypatch):
    import db
    monkeypatch.setenv("OTP_COLLAB_STORE", "postgres")
    db.migrate()
    record, fresh = runs.claim("sql-stable-turn", "fictional-seat-id", None, "request")
    assert fresh
    runs.start(record["run_id"], "fictional-seat-id", None)
    with runs.bind(record["run_id"], "fictional-seat-id"):
        runs.intent("", "propose_candidates", {"candidate_ids": ["cand_fixture"], "condition_id": "c1"}, "call")
        runs.report({"json": {"operation_id": "fixture-operation", "shape_ids": ["fixture-shape"], "proposed": 1}})
    runs.append(record["run_id"], "fictional-seat-id", "final", {"reply": "Pending proposal.", "actions": [], "stopped": False})
    db.close()
    saved, new = runs.claim("sql-stable-turn", "fictional-seat-id", None, "request")
    assert not new and saved["state"] == "completed"
    assert saved["intents"][0]["references"]["operation_id"] == "fixture-operation"
    assert runs.page(saved)["verification"] == "not_graded"


@pytest.mark.parametrize("legacy_name", ["0003_agent_chat_runs.sql", "0008_agent_chat_runs.sql"])
def test_sql_adopts_old_draft_journal_without_changing_its_rows_or_checksum(database, monkeypatch, legacy_name):
    import hashlib
    import db
    monkeypatch.setenv("OTP_COLLAB_STORE", "postgres")
    old = (db.MIGRATIONS_DIR / "0016_agent_chat_runs.sql").read_text().replace(" IF NOT EXISTS", "")
    checksum = hashlib.sha256(old.encode()).hexdigest()
    with db.transaction() as conn:
        conn.execute("create table schema_migrations (name text primary key, checksum text not null, applied_at timestamptz not null default now())")
        conn.execute(old, prepare=False)
        conn.execute("insert into schema_migrations (name, checksum) values (%s, %s)", (legacy_name, checksum))
    saved, _ = runs.claim("old-draft-run", "fictional-seat", None, "request")
    applied = db.migrate()
    assert "0016_agent_chat_runs.sql" in applied
    assert runs.get(saved["run_id"], "fictional-seat") == saved
    with db.transaction() as conn:
        row = conn.execute("select checksum from schema_migrations where name = %s", (legacy_name,)).fetchone()
        assert row["checksum"] == checksum
    assert db.migrate() == []


def test_ui_replay_and_cursor_reads_never_call_the_planner_twice(files, monkeypatch):
    calls = []
    def chat(*args, on_event=None, **kwargs):
        calls.append(args)
        on_event("thinking", {"turn": 0})
        on_event("delta", {"text": "Checked the current state."})
        return {"reply": "Checked the current state.", "actions": [], "stopped": False}
    monkeypatch.setattr(main, "_chat_entry", lambda: chat)
    client = TestClient(main.app)
    body = {"message": "Check the current state.", "turn_id": "durable-turn-one"}
    first = events(client.post("/api/assistant/stream", json=body))
    replay = events(client.post("/api/assistant/stream", json=body))
    assert len(calls) == 1 and replay[0]["replayed"] is True
    assert first[1:] == replay[1:]
    run_id = first[0]["run_id"]
    page1 = client.get(f"/api/assistant/runs/{run_id}/events", params={"limit": 1}).json()
    page2 = client.get(f"/api/assistant/runs/{run_id}/events", params={"after": page1["next_cursor"], "limit": 100}).json()
    assert page1["has_more"] and page2["events"][-1]["kind"] == "final"
    assert len(calls) == 1
    assert client.post("/api/assistant/stream", json={**body, "message": "A different request"}).status_code == 409
    other = TestClient(main.app)
    other.cookies.set("spline_session", users.make_token("Lee Lead"))
    assert other.get(f"/api/assistant/runs/{run_id}/events").status_code == 404
    assert client.get(f"/api/assistant/runs/{run_id}/events", params={"after": -1}).status_code == 422


def test_current_project_access_is_rechecked_for_saved_run_evidence(files, monkeypatch):
    pid = store.create_project("Fictional run project")["id"]
    monkeypatch.setattr(main, "_chat_entry", lambda: lambda *a, **kw: {"reply": "Read.", "actions": [], "stopped": False})
    client = TestClient(main.app)
    initial = events(client.post("/api/assistant/stream", json={"project_id": pid, "message": "Read.", "turn_id": "project-run-one"}))
    run_id = initial[0]["run_id"]
    monkeypatch.setattr(main, "can_access", lambda *a, **kw: False)
    assert client.get(f"/api/assistant/runs/{run_id}/events").status_code == 403


def test_worker_loss_is_explicitly_uncertain_and_event_read_does_not_resume(files, monkeypatch):
    record, _ = runs.claim("lost-worker-turn", "Pat Manager", None, "request")
    with runs.bind(record["run_id"], "Pat Manager"):
        runs.intent("", "create_project", {"name": "Fictional project"}, "pending")
    monkeypatch.setattr(runs, "PROCESS", "new-worker-process")
    monkeypatch.setattr(llm, "assistant_client", lambda: pytest.fail("replay attempted a model call"))
    result = TestClient(main.app).get(f"/api/assistant/runs/{record['run_id']}/events").json()
    assert result["state"] == "interrupted" and result["uncertain_effects"] is True
    assert result["automatic_execution_resume"] is False
    assert "arguments" not in result["intents"][0]


def test_reconnect_during_initialization_waits_without_dispatching(files, monkeypatch):
    record, _ = runs.claim("initializing-turn", "Pat Manager", None, "request")
    monkeypatch.setattr(llm, "assistant_client", lambda: pytest.fail("replay attempted a model call"))
    client = TestClient(main.app)
    path = f"/api/assistant/runs/{record['run_id']}/events"
    assert client.get(path).json()["state"] == "queued"
    monkeypatch.setattr("agent_runtime.run_api.time.time", lambda: record["updated"] + 6)
    assert client.get(path).json()["state"] == "interrupted"


def test_active_id_collision_cannot_replace_another_persons_stop_handle():
    original = chat_runtime.register_turn("active-collision-id", "Pat Manager")
    try:
        with pytest.raises(ValueError):
            chat_runtime.register_turn("active-collision-id", "Lee Lead")
        assert not chat_runtime.request_stop("active-collision-id", "Lee Lead")
        assert chat_runtime.request_stop("active-collision-id", "Pat Manager") and original.is_set()
    finally:
        chat_runtime.finish_turn("active-collision-id")


def test_running_count_sees_live_runs_and_ignores_stale_ones(tmp_path, monkeypatch):
    """Walkthrough #63: a deploy waits for runs in progress; a run record left 'running' by a dead process is not waited for."""
    import json, os, time
    import config
    from agent_runtime import runs
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    d = tmp_path / "assistant_runs"; d.mkdir()
    (d / "live.json").write_text(json.dumps({"state": "running"}))
    (d / "done.json").write_text(json.dumps({"state": "completed"}))
    stale = d / "stale.json"; stale.write_text(json.dumps({"state": "running"}))
    os.utime(stale, (time.time() - 3600, time.time() - 3600))
    assert runs.running_count() == 1
