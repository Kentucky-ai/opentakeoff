"""Interaction event stream sink (capture v4, Phase 2) — gesture-level canvas
telemetry, one append-only JSONL per estimator session:

    workspace/projects/{id}/events/{session_id}.jsonl

The session id is the SAME client-minted ``ses_…`` that Phase 1 stamps on every
annotation payload (and every takeoff_labels row carries as ``session_id``) —
THE join key across channels. One writer per file, sessions self-rotate, and a
closed session's file never changes again (rsync-friendly); training globs the
directory and reads the JSONL directly.

Events are SUPPLEMENTARY and NOT replay-foldable — annotations.json stays the
sole state authority. Losing a batch loses telemetry, never takeoff state, so
everything here is best-effort: malformed events are skipped (counted), never
an error back to the canvas.

Local disk only — deliberately NO synced-share mirror and NO _bounded_share_call:
event volume runs 100-1000× the label corpus, and live appends into a synced
share breed conflict copies and wedge the process. The
nightly backup_workspace.sh rsync covers durability with zero changes.

Dollar-free like every capture surface: a tripwire regex drops any event whose
serialized JSON smells like pricing (the financials-out rule).
"""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

import store

# One process-wide lock serializes appends — uvicorn runs sync routes in a
# threadpool, so two batches landing together must interleave whole-batch,
# never mid-line. Disk appends are microseconds; one lock is plenty.
_LOCK = threading.Lock()

# Matches Phase 1's client mint (`ses_{base36 time}_{4 rand}` in sessionRef) —
# loose enough for clock drift, tight enough that nothing path-shaped passes.
_SID_RE = re.compile(r"^ses_[a-z0-9]{4,12}_[a-z0-9]{3,8}$")

MAX_BATCH_EVENTS = 500                  # events accepted per batch
MAX_BATCH_BYTES = 1024 * 1024           # request-body cap (endpoint enforces)
MAX_SESSION_BYTES = 32 * 1024 * 1024    # runaway-emitter backstop per session
_DOLLAR_RE = re.compile(r"(price|cost|usd|\$\d)", re.IGNORECASE)


def _events_dir(project_id: str) -> Path:
    return store.PROJECTS_DIR / project_id / "events"


def append_events(project_id: str, session_id: str, events: list, actor: str = "") -> dict:
    """Append a batch of client events to the session's JSONL, folding the
    server-resolved ``actor`` and a ``srv_ts`` into each event. Best-effort:
    events that aren't dicts, don't serialize, or trip the dollar regex are
    skipped and counted in ``dropped`` — never an error. Raises ValueError on
    a bad project/session id (the one client mistake that can't be partially
    honored: it names the file). Returns {ok, appended, dropped}."""
    if not store.is_safe_id(project_id):
        raise ValueError("bad project id")
    if not _SID_RE.fullmatch(session_id or ""):
        raise ValueError("bad session id")
    srv_ts = datetime.now(timezone.utc).isoformat()
    events = events if isinstance(events, list) else []
    dropped = max(0, len(events) - MAX_BATCH_EVENTS)
    lines: list[str] = []
    for ev in events[:MAX_BATCH_EVENTS]:
        if not isinstance(ev, dict):
            dropped += 1
            continue
        try:
            line = json.dumps({**ev, "actor": actor, "srv_ts": srv_ts})
        except (TypeError, ValueError):
            dropped += 1
            continue
        if _DOLLAR_RE.search(line):
            dropped += 1   # dollar tripwire — pricing never enters a capture channel
            continue
        lines.append(line)
    if not lines:
        return {"ok": True, "appended": 0, "dropped": dropped}
    path = _events_dir(project_id) / f"{session_id}.jsonl"
    from collab import workspace
    if workspace.enabled():
        appended=workspace.append_events(path,[json.loads(line) for line in lines],MAX_SESSION_BYTES)
        return {"ok":True,"appended":appended,"dropped":dropped+len(lines)-appended}
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        if size >= MAX_SESSION_BYTES:
            # Past the cap the session goes write-only-void — silently (ok:true),
            # so a runaway client never sees an error it would retry into a storm.
            return {"ok": True, "appended": 0, "dropped": dropped + len(lines)}
        with path.open("a") as fh:
            fh.write("\n".join(lines) + "\n")
    return {"ok": True, "appended": len(lines), "dropped": dropped}


def summary(project_id: str) -> dict:
    """Stream growth counters (the takeoff-labels summary idiom): session
    count, total events, bytes on disk, newest server timestamp."""
    d = _events_dir(project_id)
    from collab import workspace
    if workspace.enabled():
        import db
        with db.read_connection() as conn:
            result=conn.execute("select count(distinct path) as sessions,count(*) as events,coalesce(sum(bytes),0) as bytes,max(data->>'srv_ts') as last_ts from workspace_events where starts_with(path,%s)",(workspace.key(d)+"/",)).fetchone()
        return result
    if not d.is_dir():
        return {"sessions": 0, "events": 0, "bytes": 0, "last_ts": None}
    sessions = events = size = 0
    last_ts = None
    for p in sorted(d.glob("ses_*.jsonl")):
        try:
            text = p.read_text()
            size += p.stat().st_size
        except OSError:
            continue
        sessions += 1
        tail = None
        for line in text.splitlines():
            if line.strip():
                events += 1
                tail = line
        if tail:
            try:
                ts = json.loads(tail).get("srv_ts")
                if ts and (last_ts is None or ts > last_ts):
                    last_ts = ts
            except ValueError:
                pass
    return {"sessions": sessions, "events": events, "bytes": size, "last_ts": last_ts}
