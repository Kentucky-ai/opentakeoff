"""Exact-action approvals: only a real project user can decide; agents can request."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import secrets

from fastapi import HTTPException, Request

from agent_runtime.receipts import digest
from deps import current_user
from project_lock import project_write_lock

KEY = "_agent_approvals"
TTL_SECONDS = 3600   # an hour: a card waiting while the person checks the plans stays usable (live 2026-11-05)
MAX_RECORDS = 10000


def _now():
    return datetime.now(timezone.utc)


def _local_pricing_seat(action, arguments):
    """The person a shared agent token may ask on a local install, for set_pricing only (Michael 2026-12-03: set_pricing
    with the local agent token answered "Protected actions require a personal agent identity"). OTP_LOCAL=1 has one
    person on this computer (local_mode.identity); a price-only propose_estimate_changes (what set_pricing sends) is
    still only a REQUEST: the approval card waits for that person's signed-in decision and nothing applies before it.
    Any other action, or a submitted-bid override, still needs a personal agent identity."""
    if action != "propose_estimate_changes" or not isinstance(arguments, dict) or arguments.get("locked_ok"):
        return None
    changes = arguments.get("changes")
    if not isinstance(changes, list) or not changes or any(not isinstance(c, dict) or c.get("kind") != "price" for c in changes):
        return None
    import local_mode
    return local_mode.identity() if local_mode.enabled() else None


def seat(user, action=None, arguments=None):
    if user.get("role") == "agent":
        name, identity = user.get("on_behalf_of"), user.get("on_behalf_of_id")
        if not name:
            local = _local_pricing_seat(action, arguments)
            if local is not None:
                return seat(local)
            raise HTTPException(403, "Protected actions require a personal agent identity; a shared token cannot obtain approvals")
    else:
        name, identity = user.get("name"), user.get("user_id")
    if not identity and name:
        # A files-mode personal agent token carries only the seat name while the
        # signed-in cookie carries the account ID; resolve both to the same account
        # or the person's own approval card cannot find the request.
        from collab.identity import by_name
        person = by_name(name)
        identity = person["user_id"] if person else ""
    return digest(["seat_id", identity] if identity else ["seat_name", name])


def public(record):
    return {k: copy.deepcopy(record[k]) for k in ("approval_id", "project_id", "action", "arguments", "preview",
            "state", "created_at", "expires_at", "decided_at", "result") if k in record}


def snapshot(project_id, model, annotations, extra=None):
    import store
    # Private ledger writes increment annotation rev but do not change the preview.
    business = {k: v for k, v in annotations.items() if not k.startswith("_agent_") and k not in
                ("_rev", "rev", "updated_at", "updated_by")}
    # Opening the canvas changes presence/heartbeat metadata even when no
    # takeoff changed. Preserve every unknown session field, but do not make
    # an exact price preview impossible to approve merely by reopening it.
    if isinstance(business.get("session"), dict):
        session = {k: v for k, v in business["session"].items()
                   if k not in ("id", "started_ts", "client", "last_canvas_put_ts")}
        if session:
            business["session"] = session
        else:
            business.pop("session")
    record = store.get_project(project_id) or {}
    return digest({"model": model.model_dump(mode="json", by_alias=True) if model else None,
                   "annotations": business, "project": {k: record.get(k) for k in
                   ("status", "materials", "library", "takeoff", "source_files", "work_packages",
                    "active_work_package_id", "work_package_version", "opened_suites", "closed_suites")}, "extra": extra})


def _save(project_id, ann):
    import main
    main._write_annotations(project_id, ann, server_state=True)


def _find(ann, approval_id, user):
    record = ann.get(KEY, {}).get(approval_id)
    if not record or record["owner"] != seat(user, record.get("action"), record.get("arguments")):
        raise HTTPException(404, "approval not found")
    return record


def replay(project_id, request, action, arguments, approval_id):
    if current_user(request).get("role") != "agent" or not approval_id:
        return None
    import main
    record = _find(main._read_annotations(project_id), approval_id, current_user(request))
    if record["action"] != action or record["arguments"] != arguments:
        raise HTTPException(409, "Approval belongs to different action arguments")
    if record["state"] in ("executing", "outcome_unknown", "declined"):
        raise HTTPException(409, "Approval is not executable; declined or uncertain actions cannot run")
    if record["state"] != "committed" and _now() >= datetime.fromisoformat(record["expires_at"]):
        raise HTTPException(409, "Approval expired; request a fresh preview")
    return copy.deepcopy(record.get("result")) if record["state"] == "committed" else None


def authorize(project_id, request: Request, action, arguments, preview, dependencies, approval_id=None):
    """Caller holds project lock. Return approved record or raise a concrete preview.

    Human route calls preserve the existing permission/revision rules. No model
    boolean, metadata annotation or chat text counts as an approval decision.
    """
    user = current_user(request)
    if user.get("role") != "agent":
        return None
    import main
    ann = main._read_annotations(project_id)
    scope = seat(user, action, arguments)
    if arguments.get("locked_ok") and user.get("person_role") != "precon_manager":
        raise HTTPException(403, "Submitted-bid override requires a current personal manager agent identity")
    fingerprint = digest({"action": action, "arguments": arguments, "dependencies": dependencies})
    supplied = request.headers.get("x-agent-approval-id", "") or approval_id
    if supplied:
        record = _find(ann, supplied, user)
        if record["request_hash"] != fingerprint:
            raise HTTPException(409, "Approval inputs changed; inspect a fresh preview and request a new decision")
        if record["state"] == "committed":
            return record
        if record["state"] != "approved" or _now() >= datetime.fromisoformat(record["expires_at"]):
            raise HTTPException(409, "Approval is not executable; pending, declined, expired or uncertain actions cannot run")
        return record
    records = ann.setdefault(KEY, {})
    record = next((r for r in records.values() if r["owner"] == scope and r["request_hash"] == fingerprint
                   and r["state"] == "pending" and _now() < datetime.fromisoformat(r["expires_at"])), None)
    if record is None:
        if len(records) >= MAX_RECORDS:
            raise HTTPException(409, "Approval ledger capacity reached; an administrator must archive or extend it")
        now = _now()
        record = {"approval_id": "approval_" + secrets.token_urlsafe(24), "owner": scope,
                  "project_id": project_id, "action": action, "arguments": copy.deepcopy(arguments),
                  "preview": copy.deepcopy(preview), "dependencies": dependencies, "request_hash": fingerprint,
                  "state": "pending", "created_at": now.isoformat(),
                  "expires_at": (now + timedelta(seconds=TTL_SECONDS)).isoformat()}
        records[record["approval_id"]] = record
        _save(project_id, ann)
    return record


def decision(project_id, approval_id, request, approve, dependencies):
    import main
    user = current_user(request)
    if user.get("role") not in ("estimator", "lead", "precon_manager"):
        raise HTTPException(403, "Only a signed-in editing seat can decide an agent approval")
    with project_write_lock(project_id):
        ann = main._read_annotations(project_id)
        record = _find(ann, approval_id, user)
        if record["state"] != "pending" or _now() >= datetime.fromisoformat(record["expires_at"]):
            raise HTTPException(409, "This request has already been decided or expired")
        if record["dependencies"] != dependencies(record):
            raise HTTPException(409, "Project or template changed; request a fresh preview before deciding")
        if record["arguments"].get("locked_ok") and user.get("role") != "precon_manager":
            raise HTTPException(403, "Only a signed-in manager can authorize a submitted-bid override")
        record.update(state="approved" if approve else "declined", decided_at=_now().isoformat(),
                      decided_by=user.get("user_id") or user["name"])
        _save(project_id, ann)
        return public(record)


def lookup(project_id, approval_id, user):
    import main
    with project_write_lock(project_id):
        return public(_find(main._read_annotations(project_id), approval_id, user))


def stamp(project_id, record, state, result=None):
    if record is None:
        return
    import main
    ann = main._read_annotations(project_id)
    stored = ann[KEY][record["approval_id"]]
    stored.update(state=state)
    if result is not None:
        stored["result"] = copy.deepcopy(result)
    _save(project_id, ann)

