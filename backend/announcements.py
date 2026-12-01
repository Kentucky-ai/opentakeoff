"""In-app announcements — a "what's new / heads-up" note shown to a user when they
log in, until they dismiss it. Server-driven so we control who sees what and when.

Stored in ``workspace/announcements.json``:
    {"items": [{id, title, body, audience, by, active, created_at}], "acks": {id: [names]}}
- ``audience`` is a list of user names; an empty list means everyone.
- ``acks`` records who dismissed each item so it never nags again.
"""
from __future__ import annotations
import durable

import hashlib
import json
from datetime import datetime, timezone

from config import WORKSPACE_DIR

_PATH = WORKSPACE_DIR / "announcements.json"


from collab.workspace import synchronized


def _load() -> dict:
    from collab import workspace
    if workspace.enabled(): return workspace.read_json(_PATH,{"items":[],"acks":{}})
    if not _PATH.exists():
        return {"items": [], "acks": {}}
    try:
        d = json.loads(_PATH.read_text())
        d.setdefault("items", [])
        d.setdefault("acks", {})
        return d
    except json.JSONDecodeError:
        return {"items": [], "acks": {}}


def _save(d: dict) -> None:
    from collab import workspace
    if workspace.enabled(): return workspace.write_json(_PATH,d)
    _PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = _PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(d, indent=2))
    durable.replace(tmp, _PATH)


def list_for(name: str) -> list[dict]:
    """Active announcements this user hasn't dismissed (newest first)."""
    d = _load()
    acks = d.get("acks", {})
    out = []
    for a in d.get("items", []):
        if not a.get("active", True):
            continue
        aud = a.get("audience") or []
        if aud and name not in aud:
            continue
        if name and name in acks.get(a["id"], []):
            continue
        out.append({k: a.get(k) for k in ("id", "title", "body", "by", "created_at")})
    out.sort(key=lambda a: a.get("created_at", ""), reverse=True)
    return out


@synchronized("announcements")
def ack(item_id: str, name: str) -> bool:
    d = _load()
    if not any(a.get("id") == item_id for a in d.get("items", [])):
        return False
    acks = d.setdefault("acks", {}).setdefault(item_id, [])
    if name and name not in acks:
        acks.append(name)
    _save(d)
    return True


@synchronized("announcements")
def add(*, title: str, body: str, audience: list[str] | None = None,
        by: str = "", item_id: str = "") -> dict:
    """Create (or replace, by id) an announcement. Idempotent when item_id is given."""
    d = _load()
    aid = item_id or ("ann_" + hashlib.sha1(f"{title}|{by}".encode(), usedforsecurity=False).hexdigest()[:10])
    item = {
        "id": aid, "title": title, "body": body,
        "audience": audience or [], "by": by, "active": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    d["items"] = [a for a in d.get("items", []) if a.get("id") != aid] + [item]
    _save(d)
    return item
