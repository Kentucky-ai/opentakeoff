"""Team-wide product feedback store.

Every page in the app carries a "Report bug / Recommend / Question" widget. Submissions
land here as append-only JSON lines in ``workspace/feedback.jsonl`` — a dollar-free,
team-visible corpus the precon manager reviews and that feeds product iteration. No
project data is required (feedback can be filed from any screen); when a project is in
context we capture its id/name for routing.
"""
from __future__ import annotations
import durable

from collab import workspace as shared_workspace

import base64
import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

from config import WORKSPACE_DIR

KINDS = ("bug", "recommend", "question")
STATUSES = ("open", "triaged", "planned", "done", "wontfix")

# Guards the jsonl against an append (add) interleaving with the full read-rewrite
# (set_status) — without it, a report filed mid-rewrite is silently lost.
from collab.workspace import Lock
_LOCK = Lock("feedback")

_PATH = WORKSPACE_DIR / "feedback.jsonl"
_ATT_DIR = WORKSPACE_DIR / "feedback_attachments"


def _short_id(seed: str) -> str:
    import hashlib

    return "fb_" + hashlib.sha1(seed.encode(), usedforsecurity=False).hexdigest()[:10]


def _ext_for(media_type: str) -> str:
    mt = (media_type or "").lower()
    return {"image/png": ".png", "image/jpeg": ".jpg", "image/jpg": ".jpg",
            "image/gif": ".gif", "image/webp": ".webp",
            "application/pdf": ".pdf"}.get(mt, ".bin")


def _save_attachments(item_id: str, attachments: list[dict] | None) -> list[dict]:
    """Decode base64 screenshots/PDFs to disk under feedback_attachments/<id>/ and
    return lightweight metadata (no base64 in the jsonl, which the manager queue reads
    whole). Returns [] on any decode error so a bad attachment never blocks the report."""
    if not attachments:
        return []
    out: list[dict] = []
    dest = _ATT_DIR / item_id
    for idx, a in enumerate(attachments[:6]):
        mt = (a.get("media_type") or "").lower()
        if not (mt.startswith("image/") or mt == "application/pdf"):
            continue
        try:
            raw = base64.b64decode(a.get("data") or "", validate=False)
        except Exception:
            continue
        if not raw:
            continue
        dest.mkdir(parents=True, exist_ok=True)
        fname = f"{idx}{_ext_for(mt)}"
        shared_workspace.write_bytes(dest / fname,raw)
        out.append({
            "name": (a.get("name") or fname)[:120],
            "kind": "pdf" if mt == "application/pdf" else "image",
            "media_type": mt, "file": fname,
        })
    return out


def attachment_path(item_id: str, file_name: str) -> Path | None:
    """Resolve a stored attachment file, guarding against path traversal."""
    if not re.fullmatch(r"[0-9]+\.[a-z]+", file_name or ""):
        return None
    p = (_ATT_DIR / item_id / file_name).resolve()
    from collab import workspace
    if not str(p).startswith(str(_ATT_DIR.resolve())): return None
    if workspace.enabled():
        try: return workspace.materialize(p)
        except FileNotFoundError: return None
    if not p.is_file():
        return None
    return p


def add(*, kind: str, message: str, page: str, by: str, role: str,
        project_id: str = "", project_name: str = "",
        attachments: list[dict] | None = None) -> dict:
    kind = kind if kind in KINDS else "question"
    ts = datetime.now(timezone.utc).isoformat()
    item_id = _short_id(f"{ts}|{by}|{message}")
    entry = {
        "id": item_id,
        "ts": ts, "kind": kind, "status": "open",
        "message": message.strip()[:4000], "page": page.strip()[:300],
        "by": by, "role": role,
        "project_id": project_id.strip(), "project_name": project_name.strip(),
        "attachments": _save_attachments(item_id, attachments),
    }
    from collab import workspace
    if workspace.enabled():
        with _LOCK: workspace.append_events(_PATH,[entry])
        return entry
    _PATH.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK, _PATH.open("a") as fh:
        fh.write(json.dumps(entry) + "\n")
    return entry


def all_items() -> list[dict]:
    from collab import workspace
    if workspace.enabled(): return sorted(workspace.events(_PATH),key=lambda row:row.get("ts",""),reverse=True)
    if not _PATH.exists():
        return []
    out: list[dict] = []
    for line in _PATH.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    out.sort(key=lambda e: e.get("ts", ""), reverse=True)
    return out


def set_status(item_id: str, status: str) -> dict | None:
    """Rewrite the log with the one item's status changed. Append-only file, but
    status edits are infrequent and the corpus is small — a full rewrite is fine."""
    if status not in STATUSES:
        return None
    # Hold the lock across the read→rewrite so a concurrent add() append isn't lost.
    with _LOCK:
        items = all_items()
        hit = None
        for e in items:
            if e.get("id") == item_id:
                e["status"] = status
                hit = e
        if hit is None:
            return None
        from collab import workspace
        if workspace.enabled():
            import db
            from psycopg.types.json import Jsonb
            with db.transaction() as conn: conn.execute("update workspace_events set data=%s where path=%s and data->>'id'=%s",(Jsonb(hit),workspace.key(_PATH),item_id))
            return hit
        # preserve original (chronological) order on disk. Written to a temporary file and swapped in: all_items()
        # reads without the lock, and an in-place rewrite let it see an empty or half-written log while a status
        # changed (the feedback list came back empty for a moment; e2e ui-dashboard-controls).
        items.sort(key=lambda e: e.get("ts", ""))
        _PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _PATH.with_name(f"{_PATH.name}.{threading.get_ident()}.tmp")
        try:
            with tmp.open("w") as fh:
                for e in items:
                    fh.write(json.dumps(e) + "\n")
            durable.replace(tmp, _PATH)
        finally:
            tmp.unlink(missing_ok=True)
    return hit
