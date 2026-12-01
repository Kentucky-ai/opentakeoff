"""Voided sheets: a sheet an addendum deleted (or the estimator voided by hand). Its takeoff stays exactly where it is
(never deleted), but stops counting in quantities and the bid until the sheet is un-voided. Free.

Two sources, one derived set (no second copy to drift):
* ``voided_sheets`` on project.json — {sheet_id: {by, ts, reason}} set by hand;
* an addendum row linked over a prior page with ``voided: True`` (the addendum page is marked VOID / DELETED): the prior
  page it supersedes is voided. Deleting that addendum record un-voids it, with no extra step.
Kept out of the canvas annotations doc for the reason addenda.py gives: a stale tab's whole-document PUT cannot drop it."""
from __future__ import annotations

from datetime import datetime, timezone


def canon(key) -> str:
    return str(key or "").removesuffix("#1")


def voided_map(record: dict | None) -> dict[str, dict]:
    """canonical sheet key -> {by, ts, reason, source, addendum_id?}"""
    record = record or {}
    out: dict[str, dict] = {}
    for k, v in (record.get("voided_sheets") or {}).items():
        out[canon(k)] = {**(v if isinstance(v, dict) else {}), "source": "hand"}
    for a in record.get("addendum_records") or []:
        if not isinstance(a, dict):
            continue
        for r in a.get("pages") or []:
            if isinstance(r, dict) and r.get("status") == "linked" and r.get("voided") and r.get("revises"):
                out[canon(r["revises"])] = {"by": (r.get("match") or {}).get("actor") or "", "ts": (r.get("match") or {}).get("ts") or "",
                                            "reason": f"voided by {a.get('label') or a.get('id')}", "source": "addendum",
                                            "addendum_id": a.get("id")}
    return out


def counting(shapes: list, voided: dict | set) -> list:
    """The shapes that still count: those not on a voided sheet."""
    if not voided:
        return list(shapes)
    return [s for s in shapes if not (isinstance(s, dict) and canon(s.get("sheet_id")) in voided)]


def held(shapes: list, voided: dict | set) -> dict[str, int]:
    """canonical voided sheet -> how many takeoffs (not suggestions) sit on it."""
    out: dict[str, int] = {}
    for s in shapes or []:
        if not isinstance(s, dict) or (s.get("origin") or {}).get("reviewed") is False or not s.get("verts_norm"):
            continue
        k = canon(s.get("sheet_id"))
        if k in voided:
            out[k] = out.get(k, 0) + 1
    return out


def set_void(cur: dict, sheet_id: str, void: bool, actor: str, reason: str = "") -> None:
    m = dict(cur.get("voided_sheets") or {})
    k = canon(sheet_id)
    for key in [x for x in m if canon(x) == k]:
        m.pop(key)
    if void:
        m[k] = {"by": actor, "ts": datetime.now(timezone.utc).isoformat(), "reason": reason[:200]}
    cur["voided_sheets"] = m
