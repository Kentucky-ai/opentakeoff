"""Record corrections the assistant proposes (correct_record): pending until a signed-in person confirms one.

A request is stored in projects/<id>/record_correction_requests.json and returned as a review card: what the entity
says now, what would change, why, and the sources. Confirming it (POST /record/correct with request_id, a person's
session only) applies it through api.correct, which stores it in record_corrections.json and replays it on every
rebuild. Nothing here writes the record itself.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path

from . import api, storage

MAX_PENDING = 200


def _path(project_dir: Path) -> Path:
    return Path(project_dir) / "record_correction_requests.json"


def _read(project_dir: Path) -> list[dict]:
    from .inputs import _workspace_json
    data = _workspace_json(_path(project_dir), None)
    rows = (data or {}).get("requests") if isinstance(data, dict) else None
    return [r for r in rows or [] if isinstance(r, dict)]


def _write(project_dir: Path, rows: list[dict]) -> None:
    payload = {"version": 1, "requests": rows[-MAX_PENDING:]}
    try:
        from collab import workspace
        workspace.write_json(_path(project_dir), payload)
        return
    except ImportError:
        pass
    tmp = _path(project_dir).with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False))
    os.replace(tmp, _path(project_dir))


def propose(project_id: str, entity_id: str, field: str, value, reason: str, by: str, *,
            project_dir: Path | None = None) -> dict:
    project_dir = api._dir(project_id, project_dir)
    record = storage.ensure_or_empty(project_dir)
    e = api._find(record, entity_id)
    if e is None:
        raise KeyError(f"no record entity {entity_id}")
    field = str(field or "").strip()
    if not re.fullmatch(r"[a-z_][a-z0-9_.]{0,59}", field):
        raise ValueError("field must be a short lower-case name")
    if isinstance(value, str) and ":" in value and value not in record["entities"]:
        target = api._find(record, value)
        value = target["id"] if target else value
    now = e["facts"].get(field)
    if now is None and field in ("defined_by", "finish", "hardware", "specified_in", "references", "code", "condition"):
        rel = {"finish": "located_in", "code": "defined_by", "condition": "measured_as"}.get(field, field)
        now = [record["entities"].get(lk_other, {}).get("label") for lk_other in
               (lk["to"] if lk["from"] == e["id"] else lk["from"] for lk in
                (record["links"].get(lid) for lid in e["links"]) if lk and lk["rel"] == rel)][:6]
    resolves = next((u["id"] for u in record.get("unresolved") or [] if u["entity_id"] == e["id"]
                     and field in _fields_for(u["kind"])), "")
    req = {"id": "rcr_" + uuid.uuid4().hex[:12], "entity_id": e["id"], "label": e["label"], "field": field,
           "value": value, "now": now, "reason": str(reason or "")[:400], "by": str(by or "")[:80], "at": time.time(),
           "resolves": resolves, "status": "pending"}
    with storage._lock(project_dir):
        rows = [r for r in _read(project_dir) if r.get("status") == "pending"
                and not (r["entity_id"] == req["entity_id"] and r["field"] == field and r.get("value") == value)]
        rows.append(req)
        _write(project_dir, rows)
    value_label = record["entities"].get(value, {}).get("label") if isinstance(value, str) else None
    return {"status": "awaiting_confirmation", "request_id": req["id"],
            "review_card": {"kind": "record_correction", "request_id": req["id"], "entity": e["label"],
                            "entity_id": e["id"], "field": field, "now": now, "proposed": value_label or value,
                            "reason": req["reason"], "resolves": resolves,
                            "sources": e["sources"][:3]},
            "say": (f"Proposed: {e['label']} {field} → {value_label or value}. Nothing changes until you confirm it on "
                    "the review card."),
            "applied": False}


def _fields_for(kind: str) -> tuple:
    from .marks import RESOLVES
    return tuple(f for f, kinds in RESOLVES.items() if kind in kinds)


def pending(project_id: str, *, project_dir: Path | None = None) -> list[dict]:
    return [r for r in _read(api._dir(project_id, project_dir)) if r.get("status") == "pending"]


def take(project_id: str, request_id: str, *, project_dir: Path | None = None) -> dict | None:
    """The pending request, marked confirmed (the caller applies it)."""
    project_dir = api._dir(project_id, project_dir)
    with storage._lock(project_dir):
        rows = _read(project_dir)
        hit = next((r for r in rows if r.get("id") == request_id and r.get("status") == "pending"), None)
        if hit is None:
            return None
        hit["status"] = "confirmed"
        hit["confirmed_at"] = time.time()
        _write(project_dir, rows)
    return hit
