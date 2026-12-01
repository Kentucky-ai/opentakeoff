"""The estimate's headline as of the last time it was priced — for the project list and the Bids board (audit #44).

Pricing a project on every list read would be slow, so the priced-estimate route records the few numbers a list row
shows (bid total, currency, how many lines are unpriced or at the $1 placeholder, when) in the project's folder. A
row that was never priced shows nothing rather than a guess. The file is a cache: deleting it loses nothing.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone

import store

FILE = "estimate_summary.json"


def _path(project_id: str):
    return store.PROJECTS_DIR / project_id / FILE


def summarize(priced: dict) -> dict:
    totals = priced.get("totals") or {}
    lines = priced.get("lines") or []
    placeholder = sum(1 for line in lines if line.get("matched_by") == "stub")
    unpriced = sum(1 for line in lines if line.get("extended") is None and not line.get("by_owner")
                   and not line.get("by_others") and line.get("matched_by") != "stub")
    pending_review = sum(1 for line in lines if line.get("line_key") and not (line.get("review") or {}).get("current"))
    if placeholder:
        state = "placeholder"
    elif unpriced:
        state = "incomplete"
    elif lines:
        state = "priced"
    else:
        state = "empty"
    return {"bid_total": totals.get("bid_total"), "currency": priced.get("currency") or "USD", "state": state,
            "placeholder_lines": placeholder, "unpriced_lines": unpriced, "lines": len(lines),
            "unreviewed_lines": pending_review,
            "frozen": bool(isinstance(priced.get("freeze"), dict) and not priced["freeze"].get("live")),
            "priced_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def record(project_id: str, priced: dict) -> None:
    """Best effort: a failed write never fails pricing."""
    try:
        if not store.is_safe_id(project_id):
            return
        folder = store.PROJECTS_DIR / project_id
        if not folder.is_dir():
            return
        value = summarize(priced)
        fd, name = tempfile.mkstemp(dir=folder, suffix=".tmp")
        with os.fdopen(fd, "w") as out:
            json.dump(value, out)
        os.replace(name, _path(project_id))
    except (OSError, TypeError, ValueError):
        pass


def read(project_id: str) -> dict | None:
    try:
        return json.loads(_path(project_id).read_text())
    except (OSError, ValueError):
        return None
