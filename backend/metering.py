"""Selected-sheet authorization for AI geometry writes.

This module keeps turn scope enforcement at the shared annotations write seam; manual edits are never metered. A picked sheet never grants permission to write to a different sheet.
"""
from __future__ import annotations

import hashlib
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Optional

from fastapi import HTTPException

import store

CALLER: ContextVar[Optional[dict]] = ContextVar("otp_caller", default=None)
_EXEMPT: ContextVar[str] = ContextVar("otp_meter_exempt", default="")

AI_ROLES = ("agent", "service")

_CHARGED: set[tuple[str, int]] = set()     # (doc_sha256, page) seen
_CHARGED_LOCK = threading.Lock()


@contextmanager
def exempt(reason: str):
    """A write that moves work which already exists (restoring a project from its own
    archive) rather than landing new AI takeoff. Each use is named in
    tests/test_takeoff_meter.py."""
    tok = _EXEMPT.set(reason or "exempt")
    try:
        yield
    finally:
        _EXEMPT.reset(tok)


def is_ai_caller(u: Optional[dict]) -> bool:
    return bool(u) and u.get("role") in AI_ROLES


def split_key(sheet_id: str) -> tuple[str, int]:
    """``file.pdf#3`` → (``file.pdf``, 3); a bare name is page 1 (sheet_index.sheet_key)."""
    k = str(sheet_id or "")
    i = k.rfind("#")
    if i > 0 and k[i + 1:].isdigit():
        return k[:i], int(k[i + 1:])
    return k, 1


def same_sheet(a: str, b: str) -> bool:
    return split_key(a) == split_key(b)


def touched_sheets(old_doc: dict, new_doc: dict, roles: tuple | None = None) -> list[str]:
    """Sheets where this write lands takeoff geometry: shapes that are new, or whose
    sheet or vertices changed. Deletions and untouched shapes land nothing. ``roles``
    limits it to area shapes (3+ corners) that measure one of those roles (a shape with no role measures floor_area)."""
    old = {s.get("id"): s for s in (old_doc.get("shapes") or []) if isinstance(s, dict)}
    out: list[str] = []
    for s in new_doc.get("shapes") or []:
        if not isinstance(s, dict) or not s.get("sheet_id"):
            continue
        if roles is not None and ((s.get("measure_role") or "floor_area") not in roles
                                  or len(s.get("verts_norm") or []) < 3):
            continue
        o = old.get(s.get("id"))
        if o is None or o.get("sheet_id") != s.get("sheet_id") or o.get("verts_norm") != s.get("verts_norm"):
            if not any(same_sheet(s["sheet_id"], x) for x in out):
                out.append(str(s["sheet_id"]))
    return out


# ── sheet → page identity ────────────────────────────────────────────────────

def _file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve(project_id: str, sheet_id: str, ann: Optional[dict] = None) -> dict:
    """{sheet_id, doc_sha256, page, sheet_label} for one canvas sheet key. Documents are
    keyed by content hash, so the same PDF in two projects is the same page upstream."""
    import plan_index
    name, page = split_key(sheet_id)
    record = store.get_project(project_id) or {}
    project_dir = store.PROJECTS_DIR / project_id
    sha = ""
    for f in plan_index.plan_files(project_dir, record):
        if f.get("name") == Path(name).name:
            sha = f.get("sha256") or ""
            break
    if not sha:
        path = project_dir / "source" / Path(name).name
        try:
            sha = _file_sha(path)
        except OSError:
            # no file behind the key (a stale sheet entry): still a stable identity
            sha = hashlib.sha256(f"{project_id}/{name}".encode()).hexdigest()
    label = ""
    try:
        label = plan_index.sheet_numbers(project_dir, sha).get(page, "")
    except Exception:  # noqa: BLE001 — a label is a nicety, never a reason to refuse
        label = ""
    if not label and ann:
        for sh in ann.get("sheets") or []:
            if isinstance(sh, dict) and same_sheet(str(sh.get("sheet_id", "")), sheet_id):
                label = str(sh.get("sheet_number") or sh.get("label") or sh.get("name") or "")
                break
    return {"sheet_id": sheet_id, "doc_sha256": sha, "page": page, "sheet_label": (label or sheet_id)[:60]}


# ── refusals the assistant and the MCP relay verbatim ────────────────────────

def _refuse(status: int, code: str, message: str, **extra: Any) -> HTTPException:
    detail = {"code": code, "message": message, **extra}
    return HTTPException(status_code=status, detail=detail)


def floor_lock_message(sheet: str, picked: list, lead: str) -> str:
    """The floor-lock refusal with the exact next call. Open-model eval 2026-10-21, Restaurant A120: the person picked the
    furniture plan, the finishes are drawn on A601, and the model retried A601 four times across two turns (scored 0,
    while floor_takeoff on the picked sheet scores 99.5)."""
    to = picked[0] if picked else ""
    nxt = (f" Next: floor_takeoff with sheet_id {to!r}, the picked sheet. Finish codes printed on {sheet} can still be "
           f"read there (read_sheet_text, find_text, query_table) and they apply to the rooms on the picked sheet." if to else "")
    return (f"{lead} on {sheet}, which is not one of the sheets the person picked or named for this takeoff "
            f"({', '.join(picked) or 'none'}). Do not retry {sheet} in this turn.{nxt} If the floor is drawn only on "
            f"{sheet}, say so in your reply and the person can pick it.")


def check_write(project_id: str, old_doc: dict, new_doc: dict, *, allow_remote: bool = True) -> None:
    """Called by the annotations write seam before it writes. Raises HTTPException
    (402 sheets_exhausted, 403/409 sheet picker, 503 meter unavailable) to stop the
    write; returns quietly when the write may go ahead."""
    u = CALLER.get()
    if not is_ai_caller(u) or _EXEMPT.get():
        return
    sheets = touched_sheets(old_doc, new_doc)
    if not sheets:
        return
    scope = u.get("turn_sheets")
    if scope is not None:
        outside = [s for s in sheets if not any(same_sheet(s, x) for x in scope)]
        if outside:
            raise _refuse(403, "sheet_not_picked", (
                f"Not written: {', '.join(outside)} is not in this takeoff run. Open it with open_sheet "
                "(it joins this run), then retry."),
                sheets=outside)
    lock = u.get("turn_floor_lock")
    if lock is not None:
        floors = [s for s in touched_sheets(old_doc, new_doc, roles=("floor_area",)) if not any(same_sheet(s, x) for x in lock)]
        if floors:
            raise _refuse(403, "floor_sheet_not_picked", floor_lock_message(", ".join(floors), list(lock), "Not written: floor area"),
                          sheets=floors, picked=list(lock))


def charge(project_id: str, sheets: list[str], ann: Optional[dict] = None) -> list[dict]:
    """Compatibility seam: sheet selection is no longer a billable operation."""
    return []


def reset_cache() -> None:
    with _CHARGED_LOCK:
        _CHARGED.clear()
