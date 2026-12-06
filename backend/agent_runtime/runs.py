"""Private durable UI run evidence. Replay reads never restart tool execution.

Files use flock + fsync + atomic replacement; opted-in collaboration uses SQL.
Record validated intent before dispatch and result references afterward. An
unfinished writer remains uncertain; this is not automatic mutation recovery.
No private reasoning, credentials, binary images or full provider replies enter
this store. Public streamed words are already displayed conversation evidence.
"""
from contextlib import contextmanager
import durable
from contextvars import ContextVar
import copy
from platform_compat import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import time

from fastapi import HTTPException

import config
from agent_runtime.receipts import digest

MAX_EVENTS = 12000
MAX_BYTES = 8_000_000
MAX_INTENT_BYTES = 128000
PROCESS = secrets.token_hex(16)
_ID = re.compile(r"run_[0-9a-f]{32}\Z")
_CURRENT = ContextVar("agent_run_evidence", default=None)


class RunStorageFailure(RuntimeError):
    pass


def _owner(user):
    return hashlib.sha256(user.encode()).hexdigest()


def valid_id(run_id):
    return isinstance(run_id, str) and bool(_ID.fullmatch(run_id))


def _root():
    return Path(config.WORKSPACE_DIR) / "assistant_runs"


def _encoded(record):
    value = json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(value.encode()) > MAX_BYTES:
        raise RunStorageFailure("Run evidence capacity reached; no further tools may run")
    return value


@contextmanager
def _transaction(run_id):
    if not valid_id(run_id):
        raise HTTPException(404, "run not found")
    from collab.config import enabled
    if enabled():
        import db
        from psycopg.types.json import Jsonb
        with db.transaction() as conn:
            # Lock also serializes two attempts to claim an absent run row.
            conn.execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))", (run_id,))
            row = conn.execute("select data from agent_chat_runs where run_id = %s for update", (run_id,)).fetchone()
            box = [copy.deepcopy(row["data"]) if row else None]
            before = copy.deepcopy(box[0])
            yield box
            if box[0] != before:
                record = box[0]
                _encoded(record)
                conn.execute("""insert into agent_chat_runs (run_id, owner_key, request_hash, data)
                    values (%s, %s, %s, %s) on conflict (run_id) do update
                    set data = excluded.data, updated_at = now()""",
                    (run_id, record["owner"], record["request_hash"], Jsonb(record)))
        return
    root = _root()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(root / (run_id + ".lock"), os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = root / (run_id + ".json")
        try:
            previous = json.loads(path.read_text()) if path.exists() else None
        except (OSError, ValueError) as error:
            raise RunStorageFailure("Run evidence is unreadable; execution must not restart") from error
        box = [copy.deepcopy(previous)]
        yield box
        if box[0] != previous:
            text = _encoded(box[0])
            fd, temporary = tempfile.mkstemp(prefix="run-save-", dir=root)
            try:
                with os.fdopen(fd, "w") as output:
                    output.write(text)
                    output.flush()
                    os.fsync(output.fileno())
                # durable.replace fsyncs the folder where the system allows it. Opening a folder directly fails on
                # Windows, which stopped every Assistant turn there ("Paused to keep your work safe").
                durable.replace(temporary, path)
            finally:
                Path(temporary).unlink(missing_ok=True)


def claim(turn_id, user, project_id, request_hash):
    owner = _owner(user)
    run_id = "run_" + digest([owner, turn_id])[:32]
    with _transaction(run_id) as box:
        if box[0] is not None:
            record = box[0]
            if record["owner"] != owner or record["request_hash"] != request_hash:
                raise HTTPException(409, {"code": "turn_conflict", "message": "Turn ID belongs to a different request; no new work started"})
            return copy.deepcopy(record), False
        now = time.time()
        record = {"version": 1, "run_id": run_id, "turn_id": turn_id, "owner": owner,
                  "initial_project_id": project_id, "project_ids": [project_id] if project_id else [],
                  "request_hash": request_hash, "process": PROCESS, "created": now, "updated": now,
                  "state": "queued", "events": [], "intents": [], "verification": "not_graded",
                  "automatic_execution_resume": False}
        box[0] = record
        return copy.deepcopy(record), True


def _owned(record, user):
    if not record or record.get("owner") != _owner(user):
        raise HTTPException(404, "run not found")
    return record


def get(run_id, user):
    with _transaction(run_id) as box:
        return copy.deepcopy(_owned(box[0], user))


def _update(run_id, user, change):
    try:
        with _transaction(run_id) as box:
            record = _owned(box[0], user)
            if record.get("state") == "redacted":
                raise RunStorageFailure("Redacted run evidence cannot be reopened or executed")
            change(record)
            record["updated"] = time.time()
            return copy.deepcopy(record)
    except HTTPException:
        raise
    except RunStorageFailure:
        raise
    except Exception as error:
        raise RunStorageFailure("Run evidence could not be saved; stop before further work") from error


def start(run_id, user, conversation_id):
    def change(record):
        record.update(state="running", conversation_id=conversation_id)
    return _update(run_id, user, change)


def append(run_id, user, kind, data):
    def change(record):
        if len(record["events"]) >= MAX_EVENTS:
            raise RunStorageFailure("Run event limit reached; stop before further work")
        event = {"kind": kind, **copy.deepcopy(data), "cursor": len(record["events"]) + 1}
        record["events"].append(event)
        if kind == "project" and data.get("project_id") and data["project_id"] not in record["project_ids"]:
            record["project_ids"].append(data["project_id"])
        if kind == "error":
            record["state"] = "failed"
        if kind == "final":
            record["state"] = "cancelled" if data.get("stopped") else (
                "waiting_for_approval" if any((a.get("link") or {}).get("kind") == "approval" for a in data.get("actions", []))
                else "completed")
            record["completion_scope"] = "conversation_turn"
    record = _update(run_id, user, change)
    return record["events"][-1]


@contextmanager
def bind(run_id, user):
    token = _CURRENT.set({"run_id": run_id, "user": user, "pending": None, "budget": None})
    try:
        yield
    finally:
        _CURRENT.reset(token)


def current_id():
    scope=_CURRENT.get()
    return scope['run_id'] if scope else None


def configuration(client):
    scope = _CURRENT.get()
    if scope:
        _update(scope["run_id"], scope["user"], lambda r: r.update(planner={
            "provider": getattr(client, "provider", "anthropic"), "model": getattr(client, "model", None),
            **({"advisor":client.advisor,"advisor_cache":client.cache_ttl,
                "advisor_consultations":client.state.max_consultations,"advisor_output_tokens":client.advisor_output} if getattr(client,"native_advisor",False) is True else {}),
            **({"effort":client.effort} if getattr(client,"effort",None) else {}),
            "evidence": "scripted_runtime" if getattr(client, "scripted", False) else "not_graded"}))


def budget(value):
    scope = _CURRENT.get()
    if scope:
        scope["budget"] = value


def intent(project_id, tool, arguments, call_id):
    scope = _CURRENT.get()
    if scope is None:
        return
    if len(json.dumps(arguments, allow_nan=False).encode()) > MAX_INTENT_BYTES:
        raise RunStorageFailure("Validated tool intent exceeds the evidence limit; no tool ran")
    def change(record):
        entry = {"ordinal": len(record["intents"]), "project_id": project_id, "tool": tool,
                 "call_id": call_id, "arguments": copy.deepcopy(arguments), "state": "prepared"}
        from agent_runtime.tool_effects import effects_for
        entry["changes_domain"] = effects_for(tool, arguments).changes_domain
        value = scope["budget"]
        if value:
            entry["budget"] = {"tool_calls": value.tool_calls, "operations": value.operations,
                               "remaining_seconds": value.remaining(), "max_tool_calls": value.max_tool_calls,
                               "max_operations": value.max_operations}
        record["intents"].append(entry)
        if project_id and project_id not in record["project_ids"]:
            record["project_ids"].append(project_id)
    record = _update(scope["run_id"], scope["user"], change)
    scope["pending"] = len(record["intents"]) - 1


def report(result=None, *, error=False, waiting=False):
    scope = _CURRENT.get()
    if scope is None or scope["pending"] is None:
        return
    ordinal = scope["pending"]
    def change(record):
        entry = record["intents"][ordinal]
        entry["state"] = "waiting_for_approval" if waiting else "reported_error" if error else "reported_result"
        payload = (result or {}).get("json")
        if isinstance(payload, dict):
            entry["references"] = {k: copy.deepcopy(payload[k]) for k in (
                "operation_id", "analysis_id", "candidate_ids", "shape_ids", "rev", "replayed", "proposed", "pending_review",
                "artifact_id", "verification_scope", "completion_allowed") if k in payload}
    _update(scope["run_id"], scope["user"], change)
    scope["pending"] = None


def page(record, after=0, limit=200):
    events = record["events"][after:after + limit]
    cursor = events[-1]["cursor"] if events else min(after, len(record["events"]))
    result = {"run_id": record["run_id"], "turn_id": record["turn_id"], "conversation_id": record.get("conversation_id"),
            "state": record["state"], "events": copy.deepcopy(events), "next_cursor": cursor,
            "has_more": cursor < len(record["events"]), "automatic_execution_resume": False,
            "verification": "not_graded", "completion_scope": record.get("completion_scope"),
            "uncertain_effects": any(i["state"] in ("prepared", "reported_error") and i.get("changes_domain")
                                     for i in record["intents"])}
    if record.get("state") == "redacted":
        result["message"] = "Diagnostic content was removed. Review saved project work; this run cannot execute again."
    return result


def summary(record):
    """Allowlisted routine evidence: no words, arguments, quantities or prices."""
    if record.get("state") == "redacted":
        return {**copy.deepcopy(record["retained_summary"]), "state": "redacted", "diagnostic_content_removed": True}
    tools, states = {}, {}
    for intent in record["intents"]:
        tools[intent["tool"]] = tools.get(intent["tool"], 0) + 1
        states[intent["state"]] = states.get(intent["state"], 0) + 1
    planner = record.get("planner") or {}
    return {"run_id": record["run_id"], "state": record["state"],
            "provider": planner.get("provider"), "model": planner.get("model"),
            "tool_intents": len(record["intents"]), "tools": tools, "intent_states": states,
            "uncertain_effects": any(i["state"] in ("prepared", "reported_error") and i.get("changes_domain")
                                     for i in record["intents"]), "verification": "not_graded",
            "completion_scope": record.get("completion_scope"), "automatic_execution_resume": False,
            "diagnostic_content_removed": False}


def redact(run_id, user):
    """Keep an idempotency tombstone so deletion never authorizes a new run."""
    with _transaction(run_id) as box:
        record = _owned(box[0], user)
        if record["state"] in ("queued", "running"):
            raise HTTPException(409, "Active run evidence cannot be removed")
        if record["state"] == "redacted":
            return summary(record)
        retained = summary(record)
        kept = {key: copy.deepcopy(record[key]) for key in (
            "version", "run_id", "turn_id", "owner", "initial_project_id", "project_ids", "request_hash",
            "process", "created", "conversation_id", "completion_scope", "verification", "automatic_execution_resume") if key in record}
        kept["intents"] = [{**{key: copy.deepcopy(intent[key]) for key in (
            "ordinal", "project_id", "tool", "state", "changes_domain", "references") if key in intent},
            "argument_hash": digest(intent.get("arguments", {}))} for intent in record["intents"]]
        kept.update(events=[], state="redacted", retained_summary=retained, redacted_at=time.time(), updated=time.time())
        box[0] = kept
        return summary(kept)


def running_count(fresh_s: float = 180.0) -> int:
    """Runs this workspace is still working on (state running, written to in the last ``fresh_s`` seconds); a stale
    'running' record is a run that died with an earlier process and is not waited for."""
    import json
    import time
    now = time.time()
    n = 0
    for path in _root().glob("*.json"):
        try:
            if now - path.stat().st_mtime > fresh_s:
                continue
            if json.loads(path.read_text()).get("state") == "running":
                n += 1
        except (OSError, ValueError):
            continue
    return n
