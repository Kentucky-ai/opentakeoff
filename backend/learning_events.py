"""Consented committed-action records. No models, raw drawings, prices or network.

The only ingestion seam is collab.apply within its authoritative transaction.
Neither a browser event nor a model's claimed approval is an ingestion API.
Existing audit/capture data is never backfilled into this private store.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import math
import os
import uuid

from fastapi import HTTPException
from optional_deps import Jsonb  # psycopg's, imported on first use

import db
from collab import context, identity

# learning-2: the consent text changed, so a consent given to the earlier text is asked again
CONSENT_VERSION = "learning-2"
CONSENT_TEXT = (
    "Save a private record of my completed measurement and condition edits to help "
    "identify reusable workflows. Records include action types, private object references "
    "and supported settings, but not drawing contents, room names, prices or chat text. "
    "Records expire within the company-selected 7–90 day window. I can pause, export or delete "
    "these records at any time."
)
MAX_EVENTS = 10000
MAX_SESSION_EVENTS = 100
IDLE_SECONDS = 600
LEASE_SECONDS = 90
SESSION_SECONDS = 2700
DRAFT_DAYS = 7
TRADES = {"general", "flooring", "paint", "drywall", "ceiling", "wallcovering", "casework"}
ROLES = {"floor_area", "wall_area", "ceiling_area", "perimeter", "linear", "count", "area", "surface"}
EVENT_TYPES = {
    "measurement.created", "measurement.corrected", "measurement.removed",
    "condition.created", "condition.removed", "condition.waste_changed",
    "condition.finish_changed", "condition.assembly_changed",
}


def now():
    return datetime.now(timezone.utc)


def storage_ready():
    from collab.config import mode
    return db.enabled() and mode() == "postgres"


def available():
    return os.getenv("OTP_LEARNING_ENABLED") == "1" and storage_ready()


def _person(user):
    if user.get("role") not in ("estimator", "lead", "precon_manager", "owner"):
        raise HTTPException(403, "Learning controls require a signed-in personal seat")
    uid = identity.user_id(user)
    if not uid:
        raise HTTPException(403, "Learning requires a stable account identity")
    return uid


def _require_available(*, allow_disabled=False):
    if not (storage_ready() if allow_disabled else available()):
        raise HTTPException(409, "Learning is not enabled for this workspace")


def _policy(conn, *, exclusive=False):
    row = conn.execute("SELECT * FROM learning_policy WHERE singleton FOR " +
                       ("UPDATE" if exclusive else "SHARE")).fetchone()
    if row:
        # Prevent a database attached to a different tenant from collecting/serving data.
        pin = os.getenv("OTP_ORG_ID", "").strip()
        if pin and row["org_id"] != pin:
            raise HTTPException(409, "Learning storage belongs to a different organization")
    return row


def _setting(conn, policy, uid, *, lock=False):
    if not policy:
        return None
    return conn.execute("SELECT * FROM learning_settings WHERE org_id=%s AND user_id=%s" +
                        (" FOR UPDATE" if lock else ""), (policy["org_id"], uid)).fetchone()


def _metric(name):
    """Learning metrics stay in this app: no product analytics leave the machine."""
    return None


def _pause(conn, org, uid, reason, *, project=None):
    conn.execute("UPDATE teaching_sessions SET state='PAUSED_AUTO',stop_reason=%s "
                 "WHERE org_id=%s AND user_id=%s AND state='RECORDING'" +
                 (" AND project_id<>%s" if project else ""),
                 (reason, org, uid, project) if project else (reason, org, uid))


def _expire(conn, stamp, org=None, uid=None):
    # Run on every relevant request and by a bounded, local maintenance task.
    scope = " AND org_id=%s" if org is not None else ""
    args = (org,) if org is not None else ()
    if uid is not None:
        scope += " AND user_id=%s"
        args += (uid,)
    conn.execute("""UPDATE teaching_sessions SET state='PAUSED_AUTO', stop_reason=CASE
        WHEN deadline_at<=%s THEN 'duration_limit' WHEN lease_expires_at<=%s THEN 'lease_expired'
        ELSE 'idle' END WHERE id IN (SELECT id FROM teaching_sessions WHERE state='RECORDING' AND
        (deadline_at<=%s OR lease_expires_at<=%s OR last_activity_at<=%s)""" + scope +
        (" LIMIT 1000 FOR UPDATE SKIP LOCKED)" if uid is None else ")"),
        (stamp, stamp, stamp, stamp, stamp-timedelta(seconds=IDLE_SECONDS)) +
        args)


def maintenance():
    if not storage_ready():
        return
    with db.transaction() as conn:
        stamp = now()
        policy = _policy(conn)
        if not policy:
            return
        org = policy["org_id"]
        _expire(conn, stamp, org)
        # SKIP LOCKED bounds each sweep and cannot stall an active edit.
        conn.execute("""DELETE FROM learning_events WHERE id IN
            (SELECT id FROM learning_events WHERE retention_until<=%s AND org_id=%s LIMIT 1000 FOR UPDATE SKIP LOCKED)""", (stamp, org))
        conn.execute("""DELETE FROM teaching_sessions WHERE id IN
            (SELECT id FROM teaching_sessions WHERE expires_at<=%s AND org_id=%s LIMIT 1000 FOR UPDATE SKIP LOCKED)""", (stamp, org))
        import learning_workflows
        learning_workflows.prune(conn, org, stamp)
        import learning_memory
        learning_memory.prune(conn,org,stamp)


async def scheduler(stop):
    from starlette.concurrency import run_in_threadpool
    while not stop.is_set():
        try:
            await run_in_threadpool(maintenance)
            import learning_patterns
            await run_in_threadpool(learning_patterns.maintenance)
        except Exception:
            import logging
            logging.getLogger(__name__).warning("Learning maintenance unavailable")
        try:
            await asyncio.wait_for(stop.wait(), timeout=60)
        except asyncio.TimeoutError:
            pass


def settings(user):
    import learning_memory
    import learning_agent
    uid = _person(user)
    base = {"available": available(), "recording_available": available(), "consent_version": CONSENT_VERSION, "consent_text": CONSENT_TEXT,
            "state": "DISABLED", "revision": 0, "company_enabled": False, "policy_revision": 0,
            "retention_days": 30, "event_count": 0, "event_limit": MAX_EVENTS, "global_sharing": False,
            "can_manage": user.get("role") == "precon_manager", "sessions": [],
            "suggestions_enabled": False, "analysis_status": "idle", "memory_available":learning_memory.available(),
            "agent_available":learning_agent.available()}
    if not storage_ready():
        return base
    with db.transaction() as conn:
        policy = _policy(conn)
        if not policy:
            return base
        base["available"] = True  # Privacy controls survive the recording kill switch.
        base.update(company_enabled=policy["enabled"], policy_revision=policy["revision"],
                    retention_days=policy["retention_days"])
        saved = _setting(conn, policy, uid)
        if saved:
            base.update(state=saved["state"], revision=saved["revision"], suggestions_enabled=saved["suggestions_enabled"],
                        analysis_status="needs_retry" if saved["analysis_failures"] >= 5 else "scheduled")
        _expire(conn, now(), policy["org_id"], uid)
        base["event_count"] = conn.execute("SELECT count(*) AS n FROM learning_events WHERE org_id=%s "
            "AND user_id=%s AND retention_until>%s", (policy["org_id"], uid, now())).fetchone()["n"]
        from project_access import can_access
        sessions = conn.execute("SELECT * FROM teaching_sessions WHERE org_id=%s AND user_id=%s "
            "AND state IN ('RECORDING','PAUSED_AUTO','FINISHED_DRAFT') AND expires_at>%s "
            "ORDER BY started_at DESC LIMIT 10", (policy["org_id"], uid, now())).fetchall()
        base["sessions"] = [public_session(s) for s in sessions if can_access(s["project_id"], user, "edit")]
        return base


def set_policy(user, enabled, retention_days, revision):
    uid = _person(user)
    if user.get("role") != "precon_manager":
        raise HTTPException(403, "Only a company administrator can permit learning")
    _require_available()
    with db.transaction() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('learning-policy',0))")
        policy = _policy(conn, exclusive=True)
        if revision != (policy["revision"] if policy else 0):
            raise HTTPException(409, "Company learning policy changed; reload before saving")
        org = policy["org_id"] if policy else os.getenv("OTP_ORG_ID", "").strip() or str(uuid.uuid4())
        stamp = now()
        conn.execute("""INSERT INTO learning_policy(singleton,org_id,enabled,retention_days,updated_by,updated_at)
            VALUES (true,%s,%s,%s,%s,%s) ON CONFLICT(singleton) DO UPDATE SET enabled=excluded.enabled,
            retention_days=excluded.retention_days,updated_by=excluded.updated_by,updated_at=excluded.updated_at,
            revision=learning_policy.revision+1""", (org, enabled, retention_days, uid, stamp))
        # Shortening retention applies to existing records too, never extends them.
        conn.execute("UPDATE learning_events SET retention_until=LEAST(retention_until,occurred_at+%s) WHERE org_id=%s",
                     (timedelta(days=retention_days), org))
        conn.execute("UPDATE learning_pattern_dismissals SET expires_at=LEAST(expires_at,created_at+%s) WHERE org_id=%s",
                     (timedelta(days=retention_days), org))
        conn.execute("UPDATE learning_workflows SET expires_at=LEAST(expires_at,created_at+%s) WHERE org_id=%s",
                     (timedelta(days=retention_days), org))
        for table in ('learning_preferences','learning_company_standards','learning_publication_requests'):
            conn.execute('UPDATE '+table+' SET expires_at=LEAST(expires_at,created_at+%s) WHERE org_id=%s',
                         (timedelta(days=retention_days),org))
        if not enabled:
            conn.execute("UPDATE teaching_sessions SET state='PAUSED_AUTO',stop_reason='company_disabled' "
                         "WHERE org_id=%s AND state='RECORDING'", (org,))
    return settings(user)


def company_summary(user):
    _person(user)
    if user.get("role") != "precon_manager":
        raise HTTPException(403, "Only a company administrator can export its summary")
    _require_available(allow_disabled=True)
    with db.transaction() as conn:
        policy = _policy(conn)
        if not policy:
            return {"events": 0, "sessions": 0}
        args = (policy["org_id"], now())
        return {"events": conn.execute("SELECT count(*) AS n FROM learning_events WHERE org_id=%s AND retention_until>%s", args).fetchone()["n"],
                "sessions": conn.execute("SELECT count(*) AS n FROM teaching_sessions WHERE org_id=%s AND expires_at>%s", args).fetchone()["n"],
                "retention_days": policy["retention_days"], "global_sharing": False}


def delete_company_records(user, revision):
    uid = _person(user)
    if user.get("role") != "precon_manager":
        raise HTTPException(403, "Only a company administrator can delete company learning records")
    _require_available(allow_disabled=True)
    with db.transaction() as conn:
        policy = _policy(conn, exclusive=True)
        if not policy or policy["revision"] != revision:
            raise HTTPException(409, "Company learning policy changed; reload before deleting")
        org, stamp = policy["org_id"], now()
        import learning_patterns
        learning_patterns.clear(conn, org)
        import learning_workflows
        learning_workflows.clear(conn, org)
        import learning_memory
        learning_memory.clear(conn,org)
        conn.execute("DELETE FROM learning_events WHERE org_id=%s", (org,))
        conn.execute("DELETE FROM teaching_sessions WHERE org_id=%s", (org,))
        conn.execute("UPDATE learning_settings SET state='REVOKED',revision=revision+1,updated_at=%s,suggestions_enabled=false,"
                     "suggestion_after=NULL,suggestion_source_after=NULL,analysis_failures=0,analysis_error=NULL WHERE org_id=%s", (stamp, org))
        conn.execute("UPDATE learning_policy SET enabled=false,revision=revision+1,updated_at=%s,updated_by=%s WHERE org_id=%s", (stamp, uid, org))
    return settings(user)


def set_state(user, state, revision, consent_version):
    uid = _person(user)
    if state == "ENABLED" and user.get("role") == "owner":
        raise HTTPException(403, "A read-only seat cannot enable learning")
    _require_available(allow_disabled=state != "ENABLED")
    with db.transaction() as conn:
        policy = _policy(conn)
        if not policy:
            raise HTTPException(409, "The company must permit learning first")
        # Serialize a first insert as well as subsequent per-owner changes.
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("learning:"+policy["org_id"]+":"+uid,))
        saved = _setting(conn, policy, uid, lock=True)
        if revision != (saved["revision"] if saved else 0):
            if saved and saved["state"] == state:
                return settings(user)
            raise HTTPException(409, "Your learning settings changed; reload before saving")
        if state == "ENABLED" and (not policy["enabled"] or consent_version != CONSENT_VERSION):
            raise HTTPException(409, "Company permission and current explicit consent are required")
        stamp = now()
        consent = CONSENT_VERSION if state == "ENABLED" else saved["consent_version"] if saved else None
        conn.execute("""INSERT INTO learning_settings(org_id,user_id,state,consent_version,consent_at,updated_at)
            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(org_id,user_id) DO UPDATE SET state=excluded.state,
            revision=learning_settings.revision+1,consent_version=excluded.consent_version,
            consent_at=CASE WHEN excluded.state='ENABLED' THEN excluded.consent_at ELSE learning_settings.consent_at END,
            updated_at=excluded.updated_at""", (policy["org_id"], uid, state, consent, stamp if state == "ENABLED" else None, stamp))
        if state != "ENABLED":
            _pause(conn, policy["org_id"], uid, "learning_"+state.lower())
        if state == "REVOKED":
            import learning_patterns
            learning_patterns.clear(conn, policy["org_id"], uid)
            import learning_workflows
            learning_workflows.clear(conn, policy["org_id"], uid)
            import learning_memory
            learning_memory.clear(conn,policy['org_id'],uid)
            conn.execute("UPDATE learning_settings SET suggestions_enabled=false,analysis_after=NULL,"
                         "suggestion_after=NULL,suggestion_source_after=NULL,analysis_failures=0,analysis_error=NULL WHERE org_id=%s AND user_id=%s",
                         (policy["org_id"], uid))
            conn.execute("DELETE FROM learning_events WHERE org_id=%s AND user_id=%s", (policy["org_id"], uid))
            conn.execute("DELETE FROM teaching_sessions WHERE org_id=%s AND user_id=%s", (policy["org_id"], uid))
        _metric({"ENABLED": "learning_enabled", "PAUSED": "learning_paused", "REVOKED": "learning_revoked"}[state])
    return settings(user)


def _enum(value, choices):
    return value if isinstance(value, str) and value in choices else "unspecified"


def summarize(kind, operation, before, after):
    """Return only an explicit vocabulary and typed non-financial settings."""
    before, after = before or {}, after or {}
    source = before if operation == "delete" else after
    if kind == "shape":
        origin = source.get("origin") or {}
        if not isinstance(origin, dict) or origin.get("reviewed") is False:
            return []
        if operation == "create":
            event = "measurement.created"
        elif operation == "delete":
            event = "measurement.removed"
        elif operation in ("update", "accept") and (any(before.get(k) != after.get(k) for k in
                ("verts_norm", "points", "condition_id", "measure_role")) or
                isinstance(before.get("origin"), dict) and before["origin"].get("reviewed") is False and origin.get("reviewed") is True):
            event = "measurement.corrected"
        else:
            return []
        return [(event, {"measure_role": _enum(source.get("measure_role"), ROLES)})]
    if kind != "condition":
        return []
    params = {"trade": _enum(source.get("trade"), TRADES)}
    if operation in ("create", "delete"):
        return [("condition.created" if operation == "create" else "condition.removed", params)]
    if operation not in ("update", "accept"):
        return []
    events = []
    # Raw finish/product names, catalog IDs, prices and per-room text are never parameters.
    if any(before.get(k) != after.get(k) for k in ("finish_tag", "flooring_type", "surface")):
        events.append(("condition.finish_changed", {**params, "changed_fields": [k for k in
            ("finish_tag", "flooring_type", "surface") if before.get(k) != after.get(k)]}))
    if before.get("assembly_id") != after.get("assembly_id"):
        events.append(("condition.assembly_changed", params))
    old_rows, new_rows = before.get("buildup"), after.get("buildup")
    if isinstance(old_rows, list) and isinstance(new_rows, list):
        old = {r.get("key"): r.get("waste_pct") for r in old_rows if isinstance(r, dict)}
        for row in new_rows:
            if not isinstance(row, dict) or row.get("key") not in old:
                continue
            value = row.get("waste_pct")
            if value != old[row["key"]] and type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1:
                events.append(("condition.waste_changed", {**params, "waste_percent": round(value*100, 6)}))
                break  # One action summary, not raw per-product rows.
    return events


def capture(conn, project_id, changes, actor):
    if not changes or not available() or actor.get("actor_kind") != "user" or any(
            actor.get(k) for k in ("derived", "history", "historical_import")):
        return
    from background_jobs import current as background_job
    if background_job() is not None:
        return  # A human-started parse/job is still automated work, not a demonstration.
    verified = context.ACTOR.get() or {}
    user = verified.get("user") or {}
    if user.get("role") not in ("estimator", "lead", "precon_manager") or not identity.same_actor(actor, verified):
        return
    uid = identity.user_id(user)
    if not uid:
        return
    policy = _policy(conn)
    if not policy or not policy["enabled"]:
        return
    saved = _setting(conn, policy, uid, lock=True)
    if not saved or saved["state"] != "ENABLED" or saved["consent_version"] != CONSENT_VERSION:
        return
    stamp = now()
    org = policy["org_id"]
    _expire(conn, stamp, org, uid)
    _pause(conn, org, uid, "project_changed", project=project_id)
    count = conn.execute("SELECT count(*) AS n FROM learning_events WHERE org_id=%s AND user_id=%s "
                         "AND retention_until>%s", (org, uid, stamp)).fetchone()["n"]
    session = conn.execute("SELECT * FROM teaching_sessions WHERE org_id=%s AND user_id=%s AND state='RECORDING' "
                           "AND project_id=%s FOR UPDATE", (org, uid, project_id)).fetchone()
    for event, before, after in changes:
        for event_type, params in summarize(event["kind"], event["op"], before, after):
            if count >= MAX_EVENTS:
                _pause(conn, org, uid, "record_limit")
                return
            assert event_type in EVENT_TYPES
            identifier = uuid.uuid5(uuid.NAMESPACE_URL, f"learning:{org}:{project_id}:{event['seq']}:{event_type}")
            sid = session["id"] if session else None
            row = conn.execute("""INSERT INTO learning_events(id,org_id,user_id,project_id,project_seq,event_type,
                parameters,entity_id,occurred_at,retention_until,consent_version,teaching_session_id,capture_scope)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
                (identifier, org, uid, project_id, event["seq"], event_type, Jsonb(params), event["entity_id"], stamp,
                 stamp+timedelta(days=policy["retention_days"]), CONSENT_VERSION, sid,
                 f"{policy['revision']}:{saved['revision']}")).fetchone()
            if not row:
                continue
            count += 1
            if session:
                session["action_count"] += 1
                capped = session["action_count"] >= MAX_SESSION_EVENTS
                conn.execute("UPDATE teaching_sessions SET action_count=%s,last_activity_at=%s,state=%s,stop_reason=%s WHERE id=%s",
                    (session["action_count"], stamp, "PAUSED_AUTO" if capped else "RECORDING", "event_limit" if capped else None, sid))
                if capped:
                    session = None


def public_session(row):
    return {k: str(row[k]) if k == "id" else row[k] for k in
            ("id", "project_id", "state", "action_count", "stop_reason", "started_at", "last_activity_at", "lease_expires_at", "deadline_at", "expires_at")}


def teach(user, session_id, action, project_id):
    uid = _person(user)
    if user.get("role") == "owner":
        raise HTTPException(403, "Teach requires an editing seat")
    _require_available(allow_disabled=action in ("pause", "finish", "discard"))
    from project_access import can_access
    from project_lock import project_write_lock
    with project_write_lock(project_id), db.transaction() as conn:
        if not can_access(project_id, user, "edit"):
            raise HTTPException(403, "Project edit permission required")
        policy = _policy(conn)
        saved = _setting(conn, policy, uid, lock=True)
        if not policy or not saved:
            raise HTTPException(409, "Enable private learning before starting Teach")
        stamp = now()
        _expire(conn, stamp, policy["org_id"], uid)
        row = conn.execute("SELECT * FROM teaching_sessions WHERE id=%s AND org_id=%s AND user_id=%s FOR UPDATE",
                           (session_id, policy["org_id"], uid)).fetchone()
        if row and row["expires_at"] <= stamp:
            raise HTTPException(404, "Teaching session not found")
        if row and row["project_id"] != project_id:
            raise HTTPException(404, "Teaching session not found")
        if action in ("start", "resume", "heartbeat") and (not policy["enabled"] or saved["state"] != "ENABLED"):
            raise HTTPException(409, "Current company permission and personal consent are required")
        if action == "start":
            if row:
                return public_session(row)  # Lost-response retry cannot restart an old session.
            retained = conn.execute("SELECT count(*) AS n FROM teaching_sessions WHERE org_id=%s AND user_id=%s AND expires_at>%s",
                                    (policy["org_id"], uid, stamp)).fetchone()["n"]
            if retained >= 50:
                raise HTTPException(429, "Fifty recent demonstrations are retained. Delete your learning records or wait for expiry.")
            _pause(conn, policy["org_id"], uid, "new_session")
            row = conn.execute("""INSERT INTO teaching_sessions(id,org_id,user_id,project_id,state,started_at,
                last_activity_at,lease_expires_at,deadline_at,expires_at) VALUES (%s,%s,%s,%s,'RECORDING',%s,%s,%s,%s,%s)
                ON CONFLICT DO NOTHING RETURNING *""", (session_id, policy["org_id"], uid, project_id, stamp, stamp,
                stamp+timedelta(seconds=LEASE_SECONDS), stamp+timedelta(seconds=SESSION_SECONDS), stamp+timedelta(days=DRAFT_DAYS))).fetchone()
            if not row:
                raise HTTPException(404, "Teaching session not found")
            _metric("teaching_started")
        elif not row:
            raise HTTPException(404, "Teaching session not found")
        elif action == "heartbeat" and row["state"] == "RECORDING":
            conn.execute("UPDATE teaching_sessions SET lease_expires_at=%s WHERE id=%s",
                         (min(stamp+timedelta(seconds=LEASE_SECONDS), row["deadline_at"]), session_id))
        elif action == "resume":
            if row["state"] != "PAUSED_AUTO" or row["action_count"] >= MAX_SESSION_EVENTS or stamp >= row["deadline_at"]:
                raise HTTPException(409, "Start a new Teach session after its limit or final decision")
            _pause(conn, policy["org_id"], uid, "new_session")
            conn.execute("UPDATE teaching_sessions SET state='RECORDING',stop_reason=NULL,last_activity_at=%s,lease_expires_at=%s WHERE id=%s",
                         (stamp, min(stamp+timedelta(seconds=LEASE_SECONDS), row["deadline_at"]), session_id))
        elif action in ("finish", "discard", "pause"):
            target = {"finish": "FINISHED_DRAFT", "discard": "DISCARDED", "pause": "PAUSED_AUTO"}[action]
            if row["state"] in ("FINISHED_DRAFT", "DISCARDED", "EXPIRED") and row["state"] != target:
                raise HTTPException(409, "Teaching session is already finished")
            conn.execute("UPDATE teaching_sessions SET state=%s,stop_reason=%s WHERE id=%s", (target, action, session_id))
            # Discard the selected demo subset; independent continuous records remain private.
            if action == "discard":
                conn.execute("UPDATE learning_events SET teaching_session_id=NULL WHERE teaching_session_id=%s", (session_id,))
        row = conn.execute("SELECT * FROM teaching_sessions WHERE id=%s", (session_id,)).fetchone()
        return public_session(row)


def export(user):
    uid = _person(user)
    _require_available(allow_disabled=True)
    from project_access import can_access
    with db.transaction() as conn:
        policy = _policy(conn)
        if not policy:
            return {"consent_version": CONSENT_VERSION, "events": [], "sessions": [], "patterns": [], "workflows": [], "workflow_executions": []}
        rows = conn.execute("SELECT id,project_id,project_seq,event_type,action_version,parameters,entity_id,occurred_at,"
            "retention_until,consent_version,teaching_session_id FROM learning_events WHERE org_id=%s AND user_id=%s "
            "AND retention_until>%s ORDER BY occurred_at,project_id,project_seq,event_type,id LIMIT %s",
            (policy["org_id"], uid, now(), MAX_EVENTS)).fetchall()
        cache = {}
        def visible(pid):
            if pid not in cache:
                cache[pid] = can_access(pid, user, "read")
            return cache[pid]
        sessions = conn.execute("SELECT * FROM teaching_sessions WHERE org_id=%s AND user_id=%s AND expires_at>%s",
                                (policy["org_id"], uid, now())).fetchall()
        import learning_patterns
        import learning_workflows
        import learning_execution
        import learning_memory
        return {"consent_version": CONSENT_VERSION, "events": [r for r in rows if visible(r["project_id"])],
                "sessions": [public_session(r) for r in sessions if visible(r["project_id"])],
                "patterns": learning_patterns.listing(user, include_dismissed=True),
                "workflows": learning_workflows.listing(user, history=True),
                "workflow_executions": learning_execution.export(conn, policy, uid, user),
                "preferences":learning_memory.preferences(user,history=True),
                "publication_requests":learning_memory.requests(user)}
