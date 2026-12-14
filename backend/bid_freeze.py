"""Submitted dollars are an immutable ledger, separate from the working estimate.

All project pricing consumers enter through priced_for. Old projects with no ledger
remain live. Seals detect accidental/tampered edits; they are not signatures.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile
import threading
from datetime import datetime, timezone

from fastapi import HTTPException

import pricing as pricing_mod
import settings
import store
from project_lock import project_write_lock
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel

_LOCK = threading.RLock()


def _bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def seal(value):
    return hashlib.sha256(_bytes({k: v for k, v in value.items() if k != "seal"})).hexdigest()


def _dir(project_id):
    if not store.is_safe_id(project_id):
        raise HTTPException(404, "project not found")
    return store.PROJECTS_DIR / project_id / "bids"


def latest(project_id):
    paths = [p for p in _dir(project_id).glob("*.json") if p.stem.isdigit()]
    if not paths:
        return None
    path = max(paths, key=lambda p: int(p.stem))
    return read(project_id, int(path.stem))


def read(project_id, number):
    if not isinstance(number, int) or isinstance(number, bool) or number < 1:
        raise HTTPException(400, "Bid number must be a positive integer")
    path = _dir(project_id) / f"{number}.json"
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text())
        verified = value.get("number") == int(path.stem) and value.get("seal") == seal(value)
        # An unreadable priced payload must never become a different live bid.
        if not isinstance(value.get("priced", {}).get("totals", {}).get("bid_total"), (int, float)):
            raise ValueError("missing bid total")
    except (ValueError, TypeError, AttributeError, OSError) as exc:
        raise HTTPException(409, "Bid freeze is unreadable — restore its audited file before pricing") from exc
    return {**value, "verified": verified}


def _info(value):
    out = {k: value.get(k) for k in ("number", "created_at", "reason", "seal", "model_sha256",
                                    "estimate_snapshot_id", "verified")}
    if value.get("addendum_id"):
        out["addendum_id"] = value["addendum_id"]
    return out


def load_or_seed(project_id):
    """The project's estimate model; a takeoff drawn by hand with none yet is seeded from the canvas (main.seed_model_from_canvas:
    its conditions and accepted shapes, in the company's units and currency), so every document that prices the project
    exports it without the Plan Indexer. None only when nothing is drawn."""
    model = pipeline.load_model(project_id)
    if model is not None:
        return model
    import main
    return main.seed_model_from_canvas(project_id)


def priced_for(project_id, live=False, *, model=None, pricing=None, offline=False):
    """One project pricing boundary. An explicit live view never replaces the ledger."""
    rec = store.get_project(project_id) or {}
    frozen = latest(project_id) if pipeline.bid_is_locked(rec) else None
    if frozen and not live:
        return {**copy.deepcopy(frozen["priced"]), "freeze": _info(frozen)}
    model = model or load_or_seed(project_id)
    if model is None:
        raise HTTPException(404, "no model — run parse first")
    if pricing is None and offline:
        pricing = pricing_mod.load_pricing(offline=True)
    result = pricing_mod.price_model(model, pricing)
    if frozen:
        result["freeze"] = {**_info(frozen), "live": True,
                            "frozen_bid_total": frozen["priced"]["totals"]["bid_total"],
                            "delta": round(result["totals"]["bid_total"] - frozen["priced"]["totals"]["bid_total"], 2)}
    return result


def model_for(project_id, *, model=None, live=False):
    """Exports use the model that produced their dollars, including quantities."""
    rec = store.get_project(project_id) or {}
    frozen = latest(project_id) if not live and pipeline.bid_is_locked(rec) else None
    if frozen:
        return WorksheetModel.model_validate(frozen["model"])
    return model or load_or_seed(project_id)


def settings_for(project_id):
    rec = store.get_project(project_id) or {}
    frozen = latest(project_id) if pipeline.bid_is_locked(rec) else None
    return copy.deepcopy(frozen["settings"]) if frozen else settings.get_settings()


def context_for(project_id, *, model=None, pricing=None, live=False, offline=False):
    """One locked read of the model, dollars and settings used by a document."""
    with project_write_lock(project_id):
        priced = priced_for(project_id, live=live, model=model, pricing=pricing, offline=offline)
        effective = model_for(project_id, model=model, live=live)
        company = settings.get_settings() if live else settings_for(project_id)
        return effective, priced, company


def write(project_id, reason, *, snapshot_hook, actor="server", force=False, addendum_id=None):
    """Atomically publish N once. A retry of submit/award reuses its first freeze."""
    with project_write_lock(project_id), _LOCK:
        if store.get_project(project_id) is None:
            raise HTTPException(404, "project not found")
        prior = latest(project_id)
        if prior and not prior["verified"]:
            raise HTTPException(409, "Bid freeze seal does not match — restore before repricing")
        if prior and not force:
            return prior
        model = pipeline.load_model(project_id)
        if model is None:
            raise HTTPException(409, "No estimate to freeze — build the estimate first")
        raw = pipeline.model_bytes(project_id)
        priced = pricing_mod.price_model(model)
        if priced.get("library_unavailable"):
            raise HTTPException(503, {"code": "library_unavailable", "message":
                "The company cost library could not be read, so these prices are incomplete. "
                "Restore the library before saving or repricing the bid."})
        number = prior["number"] + 1 if prior else 1
        snapshot = snapshot_hook(project_id, f"Bid #{number} — {reason}", auto="bid_freeze",
                                 model_bytes=raw, saved_by=actor)
        value = {"number": number, "created_at": datetime.now(timezone.utc).isoformat(),
                 "reason": reason, "created_by": actor, "priced": priced,
                 # ``stub`` here is whether any line went out at the $1.00 placeholder (stub_lines), the rule every reader
                 # of a priced estimate uses; the source list is kept beside it (verify-b H06-15)
                 "pricing_source": {**{k: priced.get(k) for k in ("source", "currency", "costbook_revision")},
                                    "stub": bool(priced.get("stub_lines", priced.get("stub"))),
                                    "stub_lines": priced.get("stub_lines")},
                 "settings": settings.get_settings(), "model": model.model_dump(by_alias=True),
                 "model_sha256": hashlib.sha256(raw).hexdigest(), "estimate_snapshot_id": snapshot["id"]}
        if addendum_id:
            value["addendum_id"] = str(addendum_id)   # "Reprice bid from this addendum": the freeze says which one
        value["seal"] = seal(value)
        directory = _dir(project_id)
        directory.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as output:
                output.write(_bytes(value))
                output.flush()
                os.fsync(output.fileno())
            # Hard-link publication is atomic and fails if N already exists.
            os.link(name, directory / f"{number}.json")
        finally:
            os.unlink(name)
        return {**value, "verified": True}


def reprice(project_id, reason, *, snapshot_hook, actor="server", actor_record: dict, expected_number=None,
            addendum_id=None, addendum_label=None):
    reason = str(reason or "").strip()
    if not reason or len(reason) > 2000:
        raise HTTPException(400, "Reprice requires a reason (1–2000 characters)")
    if expected_number is not None and (type(expected_number) is not int or expected_number < 1):
        raise HTTPException(400, "Expected bid number must be a positive integer")
    if not pipeline.bid_is_locked(store.get_project(project_id)):
        raise HTTPException(409, "Submit the bid before repricing its freeze")
    with project_write_lock(project_id), _LOCK:
        prior = latest(project_id)
        # Bind a reviewed browser action to its displayed bid, including when a
        # successful response is lost and the caller retries the same action.
        if expected_number is not None and (not prior or prior["number"] != expected_number):
            raise HTTPException(409, {"code": "bid_changed", "message": "Saved bid changed. Reload the bid before repricing."})
        value = write(project_id, reason, snapshot_hook=snapshot_hook, actor=actor, force=True, addendum_id=addendum_id)
        # A bid submitted before the ledger existed has no earlier saved total to differ from.
        delta = round(value["priced"]["totals"]["bid_total"] - prior["priced"]["totals"]["bid_total"], 2) if prior else 0.0
        fields = {"reason": reason, "delta": delta, "by": actor}
        if addendum_id:
            fields.update({"addendum_id": str(addendum_id), "addendum_label": str(addendum_label or addendum_id)})
        pipeline.append_decision(project_id, {"target": "bid_reprice", "id": str(value["number"]), "fields": fields},
                                actor=actor_record)
        return {"freeze": _info(value), "delta": delta, "priced": value["priced"]}


def guard_locked(project_id, locked_ok=False):
    rec = store.get_project(project_id) or {}
    if pipeline.bid_is_locked(rec) and locked_ok:
        from agent_runtime.request_policy import check_locked_override
        check_locked_override(project_id)
    if pipeline.bid_is_locked(rec) and not locked_ok:
        raise HTTPException(423, {"code": "bid_locked", "status": rec.get("status") or "",
                                  "submitted_at": rec.get("submitted_at") or "",
                                  "message": "Submitted bid — estimate locked. Confirm an estimate change to continue."})
