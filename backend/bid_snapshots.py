"""Named bid snapshots: "Bid v1 as submitted" frozen as it was — totals, every priced line, the model behind them and
a reference to the takeoff state — to compare against the estimate now (estimate_diff, ref ``snap_…``).

A snapshot is a file beside the bid ledger (projects/{id}/bid_snapshots/{snap_id}.json), sealed like a bid freeze so an
accidental edit is visible. It works with or without collaboration storage. Restore is deliberately not offered here:
putting an old estimate back is the existing, audited estimate-restore path's job.
"""
from __future__ import annotations
import durable

import hashlib
import json
import os
import re
import tempfile
import threading
from datetime import datetime, timezone

from fastapi import HTTPException

import store

ID = re.compile(r"snap_[0-9a-f]{12}_[0-9a-f]{6}")
MAX_SNAPSHOTS = 50   # hand-saved ones; the automatic "as submitted" ones never count against it
_LOCK = threading.RLock()


def _dir(project_id):
    if not store.is_safe_id(project_id):
        raise HTTPException(404, "project not found")
    return store.PROJECTS_DIR / project_id / "bid_snapshots"


def _bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def seal(value):
    return hashlib.sha256(_bytes({k: v for k, v in value.items() if k != "seal"})).hexdigest()


def _takeoff_ref(project_id):
    """Which takeoff the numbers came from: the canvas revision, its size and, with collaboration storage, the
    change-log sequence (history can replay the project to exactly that point)."""
    ref = {}
    try:
        import main
        if main._annotations_exist(project_id):
            ann = main._read_annotations(project_id)
            ref = {"ann_rev": ann.get(main._ANN_REV_KEY), "shapes": len(ann.get("shapes") or []),
                   "conditions": len(ann.get("conditions") or [])}
    except Exception:   # noqa: BLE001 - a reference, never a reason to refuse the snapshot
        ref = {}
    try:
        from collab import config
        if config.enabled():
            import db
            with db.read_connection() as conn:
                row = conn.execute("select seq from projects where id=%s", (project_id,)).fetchone()
            if row:
                ref["seq"] = row["seq"]
    except Exception:   # noqa: BLE001
        pass
    return ref


def summary(value):
    totals = (value.get("priced") or {}).get("totals") or {}
    return {"id": value["id"], "name": value["name"], "created_at": value["created_at"], "created_by": value.get("created_by", ""),
            "auto": value.get("auto") or None, "bid_number": value.get("bid_number"), "bid_total": totals.get("bid_total"),
            "currency": (value.get("priced") or {}).get("currency") or "USD", "lines": len((value.get("priced") or {}).get("lines") or []),
            "takeoff": value.get("takeoff") or {}, "verified": value.get("seal") == seal(value)}


def read(project_id, snapshot_id):
    if not ID.fullmatch(snapshot_id or ""):
        raise HTTPException(404, "snapshot not found")
    path = _dir(project_id) / f"{snapshot_id}.json"
    if not path.exists():
        raise HTTPException(404, "snapshot not found")
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise HTTPException(409, "This snapshot is unreadable") from exc
    if value.get("seal") != seal(value):
        raise HTTPException(409, "This snapshot's seal does not match — it was edited outside the app")
    return value


def listing(project_id, limit=50):
    rows = []
    directory = _dir(project_id)
    for path in directory.glob("snap_*.json") if directory.is_dir() else []:
        try:
            rows.append(summary(json.loads(path.read_text())))
        except (OSError, ValueError, KeyError):
            continue
    rows.sort(key=lambda row: row["created_at"], reverse=True)
    return rows[:limit]


def save(project_id, name, *, actor="", actor_id="", auto=None, bid_number=None, priced=None, model=None):
    """Freeze the estimate as it stands (or, for an automatic "as submitted" one, the bid ledger's own priced copy)."""
    import bid_freeze
    from modules.estimator_guide import pipeline
    name = " ".join(str(name or "").split())[:120]
    if not name:
        raise HTTPException(400, "Name the snapshot (1–120 characters)")
    with _LOCK:
        if store.get_project(project_id) is None:
            raise HTTPException(404, "project not found")
        if not auto and sum(1 for row in listing(project_id, 10_000) if not row["auto"]) >= MAX_SNAPSHOTS:
            raise HTTPException(409, f"This project already has {MAX_SNAPSHOTS} saved snapshots — delete an older one to save another")
        if model is None:
            model = pipeline.load_model(project_id)
            if model is None:
                raise HTTPException(409, "No estimate to snapshot yet — build the estimate first")
        if priced is None:
            priced = bid_freeze.priced_for(project_id, live=True, model=model)
        if priced.get("library_unavailable"):
            raise HTTPException(503, "The company cost library could not be read, so these prices are incomplete. Try again once it is back.")
        now = datetime.now(timezone.utc)
        dump = model.model_dump(by_alias=True) if hasattr(model, "model_dump") else model
        value = {"id": f"snap_{int(now.timestamp() * 1000):012x}_{os.urandom(3).hex()}", "name": name,
                 "created_at": now.isoformat(), "created_by": actor or "", **({"created_by_id": actor_id} if actor_id else {}),
                 "auto": auto, "bid_number": bid_number,
                 "priced": {k: priced.get(k) for k in ("lines", "totals", "currency", "source", "stub", "costbook_revision", "alternates") if k in priced},
                 "model": dump, "model_sha256": hashlib.sha256(_bytes(dump)).hexdigest(), "takeoff": _takeoff_ref(project_id)}
        value["seal"] = seal(value)
        directory = _dir(project_id)
        directory.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as output:
                output.write(_bytes(value))
                output.flush()
                os.fsync(output.fileno())
            durable.replace(temporary, directory / f"{value['id']}.json")
        except BaseException:
            if os.path.exists(temporary):
                os.unlink(temporary)
            raise
        return summary(value)


def auto_as_submitted(project_id, frozen, actor=""):
    """On mark-submitted: one named snapshot per bid freeze ("Bid v2 as submitted"), from the freeze's own sealed
    copy. Idempotent: a retried submit that reused its freeze reuses its snapshot. Never raises."""
    try:
        number = frozen.get("number")
        existing = [row for row in listing(project_id, 10_000) if row["auto"] == "as_submitted"]
        same = next((row for row in existing if row.get("bid_number") == number), None)
        if same:
            return same
        return save(project_id, f"Bid v{len(existing) + 1} as submitted", actor=actor or frozen.get("created_by") or "",
                    auto="as_submitted", bid_number=number, priced=frozen["priced"], model=frozen["model"])
    except Exception:   # noqa: BLE001 - the bid still went out; the ledger freeze stands on its own
        import logging
        logging.getLogger(__name__).exception("as-submitted snapshot failed for %s", project_id)
        return None


def delete(project_id, snapshot_id):
    value = read(project_id, snapshot_id)
    if value.get("auto"):
        raise HTTPException(409, "An automatic snapshot of a submitted bid is part of the bid record and is kept")
    (_dir(project_id) / f"{snapshot_id}.json").unlink()
    return {"ok": True}
