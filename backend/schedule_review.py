"""A person's review of the drawing schedules the plan index read (door, window, fixture, equipment, finish …).

Per cell: verified / needs attention, or a corrected value; per row: excluded from quantities. Every entry keeps who
and when, and the source text it was made against (its fingerprint): when a re-index reads different text for that
cell, the entry is reported stale instead of silently applying to new source text. A short history per key is the
cell's provenance. Nothing here changes takeoff quantities or prices by itself; it is the review record the Schedules
workspace shows and exports, and that conditions created from a schedule use for their names.

Stored per project in schedule_review.json (workspace-backed like the assistant history)."""
from __future__ import annotations

import threading
import time
from pathlib import Path

import store

VERSION = 1
CELL_STATES = ("verified", "attention")
HISTORY_PER_KEY = 8
MAX_ITEMS = 500
_LOCK = threading.Lock()


def _text(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def key(sheet: str, table_title: str, row_key: str, column: str = "") -> str:
    parts = [_text(sheet, 200).removesuffix("#1"), _text(table_title, 120).upper(), _text(row_key, 60).upper(), _text(column, 60).upper()]
    return "|".join(parts)


def _path(project_id: str) -> Path:
    return store.PROJECTS_DIR / project_id / "schedule_review.json"


def _read(project_id: str) -> dict:
    from collab import workspace
    p = _path(project_id)
    if workspace.enabled():
        data = workspace.read_json(p)
    else:
        try:
            import json
            data = json.loads(p.read_text())
        except (OSError, ValueError):
            data = None
    if not isinstance(data, dict) or data.get("version") != VERSION:
        data = {"version": VERSION, "cells": {}, "rows": {}, "history": {}}
    for part in ("cells", "rows", "history"):
        data.setdefault(part, {})
    return data


def _write(project_id: str, data: dict) -> None:
    import json
    from collab import workspace
    p = _path(project_id)
    if workspace.enabled():
        workspace.write_json(p, data)
        return
    workspace.atomic_write(p, json.dumps(data, ensure_ascii=False).encode())


def read(project_id: str) -> dict:
    data = _read(project_id)
    return {"version": VERSION, "cells": data["cells"], "rows": data["rows"], "history": data["history"]}


def apply(project_id: str, items: list[dict], actor: str) -> dict:
    """Apply review items; returns the stored record. Each item names a schedule cell (sheet, table_title, row_key,
    column) with any of: state (verified | attention | clear), value (a corrected text; "" clears the correction),
    excluded (row-level, column omitted), fingerprint (the source text the person reviewed)."""
    if not isinstance(items, list) or not items or len(items) > MAX_ITEMS:
        raise ValueError(f"1 to {MAX_ITEMS} review items are required")
    now = time.time()
    who = _text(actor, 80)
    with _LOCK:
        data = _read(project_id)
        for item in items:
            if not isinstance(item, dict) or not _text(item.get("row_key"), 60) or not _text(item.get("sheet"), 200):
                raise ValueError("each item names its sheet and row_key")
            column = _text(item.get("column"), 60)
            k = key(item.get("sheet"), item.get("table_title"), item.get("row_key"), column)
            fingerprint = _text(item.get("fingerprint"), 400)
            change = {}
            if "excluded" in item:
                if column:
                    raise ValueError("excluded applies to a whole row (no column)")
                rk = key(item.get("sheet"), item.get("table_title"), item.get("row_key"))
                if item["excluded"]:
                    data["rows"][rk] = {"excluded": True, "reason": _text(item.get("reason"), 200), "actor": who, "at": now}
                else:
                    data["rows"].pop(rk, None)
                change["excluded"] = bool(item["excluded"])
                k = rk
            if column and ("state" in item or "value" in item):
                cell = dict(data["cells"].get(k) or {})
                state = item.get("state")
                if state == "clear":
                    cell.pop("state", None)
                elif state is not None:
                    if state not in CELL_STATES:
                        raise ValueError(f"state must be one of {CELL_STATES} or clear")
                    cell["state"] = state
                if "value" in item:
                    value = _text(item.get("value"), 400)
                    if value:
                        cell["value"] = value
                    else:
                        cell.pop("value", None)
                    change["value"] = value
                if state is not None:
                    change["state"] = state
                if cell.get("state") or cell.get("value"):
                    cell.update(fingerprint=fingerprint, actor=who, at=now)
                    data["cells"][k] = cell
                else:
                    data["cells"].pop(k, None)
            if not change:
                raise ValueError("each item changes a state, a value or a row exclusion")
            history = data["history"].setdefault(k, [])
            history.append({**change, "fingerprint": fingerprint, "actor": who, "at": now})
            data["history"][k] = history[-HISTORY_PER_KEY:]
        _write(project_id, data)
    return read(project_id)
