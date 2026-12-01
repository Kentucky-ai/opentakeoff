"""Proposal receipts live in the same atomic document/transaction as their effects."""
from __future__ import annotations

import copy
import hashlib
import json
import re

from fastapi import HTTPException, Request

KEY = "_agent_receipts"
MAX_RECEIPTS = 10000
ID_PATTERN = r"^[A-Za-z0-9_-]{1,128}$"


def operation_id(request: Request) -> str | None:
    value = request.headers.get("x-agent-operation-id")
    if value is not None and not re.fullmatch(ID_PATTERN, value):
        raise HTTPException(422, "X-Agent-Operation-ID must be 1..128 letters, digits, underscores or hyphens")
    return value


def owner(request: Request, user: dict) -> str:
    # Personal seats retain access across short-lived turn-token renewal.
    # Shared credentials lack a seat identity and remain credential-scoped.
    person_id, person = user.get("on_behalf_of_id"), user.get("on_behalf_of")
    identity = ["seat_id", person_id] if person_id else ["seat_name", person] if person else [
        "shared_agent", request.headers.get("x-spline-agent-token", "")]
    return hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()


def digest(payload) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def replay(ann: dict, op_id: str | None, scope: str, payload: dict) -> dict | None:
    if not op_id:
        return None
    record = ann.get(KEY, {}).get(op_id)
    if record:
        if record["owner"] != scope or record["request_hash"] != digest(payload):
            raise HTTPException(409, "operation ID already used by a different actor or request; do not retry it")
        return {**copy.deepcopy(record["result"]), "replayed": True}
    if len(ann.get(KEY, {})) >= MAX_RECEIPTS:
        raise HTTPException(409, "proposal receipt capacity reached; no write ran; an administrator must extend or archive the ledger")
    return None


def stamp(ann: dict, op_id: str | None, scope: str, payload: dict, result: dict, ts: str) -> None:
    if op_id:
        ann.setdefault(KEY, {})[op_id] = {"owner": scope, "request_hash": digest(payload),
                                        "committed_at": ts, "result": copy.deepcopy(result)}


def lookup(ann: dict, op_id: str, scope: str) -> dict:
    record = ann.get(KEY, {}).get(op_id)
    if not record or record["owner"] != scope:
        # Absence does not prove a timed-out request has stopped running.
        raise HTTPException(404, "no committed receipt visible; a timed-out request may still be running")
    return {"operation_id": op_id, "status": "committed", "committed_at": record["committed_at"],
            "result": copy.deepcopy(record["result"])}
