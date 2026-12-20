"""Possible double counts: the project list, the check at the moment of drawing, and the reviews that clear them.

Reads the canvas annotations (files or collaboration storage, through main._read_annotations), the plan index's
printed sheet numbers (a revision or a repeated page shares one) and each page's proportions, then runs the pure
overlap_guard. A review ("it's intentional") is its own record, never a field on a shape, so a canvas autosave
cannot drop it: an ``overlap_review`` entity in collaboration storage (attributed and in the activity feed like
every operation), or ``takeoff_canvas/overlap_reviews.json`` with its own audit trail in a files workspace.

Nothing here blocks drawing: the check is a read, the canvas calls it after the shape is already on the sheet.
"""
from __future__ import annotations
import durable

import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

import overlap_guard
import store
from deps import current_user, require_auth
from project_access import can_access
from project_lock import project_write_lock

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/projects/{project_id}/overlaps", dependencies=[Depends(require_auth)])

_CACHE: dict = {}          # project -> (signature, pairs)
_SHEETS: dict = {}         # project -> (time, {sheet_id: plan-index row})
_RATES: dict = {}          # project -> (signature, rates)
_LOCK = threading.Lock()
SHEET_TTL_S = 60.0
RATES_TTL_S = 120.0
MAX_CHECK_SHAPES = 50
MAX_POINTS = 5000


def _require(project_id: str, user: dict, need: str) -> None:
    if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="project not found")
    if not can_access(project_id, user, need):
        raise HTTPException(status_code=403, detail="You don't have access to this project." if need == "read"
                            else "Your project role can't change takeoff reviews.")


# ── inputs ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _plan_rows(project_id: str) -> dict:
    now = time.monotonic()
    hit = _SHEETS.get(project_id)
    if hit and now - hit[0] < SHEET_TTL_S:
        return hit[1]
    rows: dict = {}
    try:
        import plan_index
        for row in (plan_index.summary(project_id, sheets=True) or {}).get("sheets") or []:
            rows[row["sheet_id"]] = row
    except Exception:   # noqa: BLE001 - no index: sheets are compared only with themselves
        log.info("overlaps: plan index unavailable for %s", project_id, exc_info=True)
    _SHEETS[project_id] = (now, rows)
    return rows


def _page_label(sheet_id: str) -> str:
    tail = str(sheet_id).rsplit("#", 1)
    return f"p.{tail[1]}" if len(tail) == 2 and tail[1].isdigit() else "p.1"


def sheet_info(project_id: str, ann: dict, sheet_ids) -> dict:
    """{sheet_id: {group, label, aspect, height_pt, ft_per_unit, superseded}} for the sheets the shapes are on."""
    import sheet_image
    rows = _plan_rows(project_id)
    upp = {s.get("sheet_id"): s.get("units_per_px") for s in ann.get("sheets") or [] if isinstance(s, dict)}
    try:   # an addendum page that re-issues a sheet supersedes it, whatever the Plan Indexer knows (plan 0.4)
        import addenda
        lineage = addenda.lineage(store.get_project(project_id) or {})
    except Exception:   # noqa: BLE001 - lineage is a supplement
        lineage = {}
    source = store.PROJECTS_DIR / project_id / "source"
    out = {}
    for sid in sorted({str(s) for s in sheet_ids if s}):
        row = rows.get(sid) or {}
        number = " ".join(str(row.get("sheet_no") or "").upper().split())
        info: dict[str, Any] = {"group": f"no:{number}" if number else f"id:{sid}", "label": number or _page_label(sid),
                                "superseded": bool(row.get("superseded_by") or (lineage.get(sid) or lineage.get(f"{sid}#1") or {}).get("superseded_by"))}
        try:
            w, h, _rot = sheet_image.sheet_page_pt(source, sid)
            if w > 0 and h > 0:
                info["aspect"] = w / h
                info["height_pt"] = h   # a count marker's symbol is sized on paper (overlap_guard._symbol_reach)
                scale = float(upp.get(sid) or 0)
                if scale > 0:
                    info["ft_per_unit"] = 2.0 * h * scale   # one page height in feet (pages render at 2 px a point)
        except (FileNotFoundError, IndexError, ValueError, OSError):
            pass
        except Exception:   # noqa: BLE001 - an unreadable page is compared on its own shapes' measures
            log.info("overlaps: page size unreadable for %s %s", project_id, sid, exc_info=True)
        out[sid] = info
    return out


def authors(project_id: str, shapes: list[dict]) -> dict:
    """{shape_id: {user_id, name}}: who drew each shape — the operation log in collaboration storage, the shape's
    origin otherwise (an AI draft names itself)."""
    from collab.config import read_enabled
    out: dict = {}
    for s in shapes:
        origin = s.get("origin") if isinstance(s.get("origin"), dict) else {}
        if str(origin.get("actor") or "").startswith("agent:"):
            out[s.get("id")] = {"user_id": "agent", "name": "AI draft"}
    if not read_enabled(project_id):
        return out
    import db
    from collab import identity
    directory = {p["user_id"]: p["name"] for p in identity.people()}
    with db.read_connection() as conn:
        # The FIRST create is the author, as the live roster (collab.team.live_api.shape_authors) says: a teammate restoring a
        # deleted shape does not become the person whose work it overlaps.
        rows = conn.execute("""select distinct on (entity_id) entity_id, actor, actor_id, actor_kind, on_behalf_of, on_behalf_of_id
            from change_log where project_id=%s and kind='shape' and op in ('create','propose') order by entity_id, seq""",
                            (project_id,)).fetchall()
    for row in rows:
        if row["actor_kind"] == "agent":
            owner = row["on_behalf_of_id"] or ""
            out[row["entity_id"]] = {"user_id": "agent", "name": f"AI for {directory.get(owner) or row['on_behalf_of'] or 'the team'}"}
        elif row["actor_kind"] == "user":
            uid = row["actor_id"] or ""
            out[row["entity_id"]] = {"user_id": uid, "name": directory.get(uid) or row["actor"]}
    return out


def _rates(project_id: str, ann: dict, *, compute: bool) -> dict:
    """Cost per measured unit per condition, from the priced estimate. Cached per estimate and canvas revision;
    ``compute=False`` (the moment of drawing) never prices, it reuses what the list last priced."""
    record = store.get_project(project_id) or {}
    # unit prices move with the estimate, not with each canvas save (a lump line's share does, a little: refreshed
    # within RATES_TTL_S)
    sig = record.get("updated_at")
    hit = _RATES.get(project_id)
    if hit and ((hit[0] == sig and time.monotonic() - hit[2] < RATES_TTL_S) or not compute):
        return hit[1]
    if not compute:
        return {}
    rates: dict = {}
    try:
        import bid_freeze
        _model, priced, _settings = bid_freeze.context_for(project_id, offline=True)
        rates = overlap_guard.condition_rates((priced or {}).get("lines") or [], ann.get("shapes") or [], ann.get("conditions") or [])
    except Exception:   # noqa: BLE001 - no estimate yet: quantities without money
        log.info("overlaps: no priced estimate for %s", project_id, exc_info=True)
    _RATES[project_id] = (sig, rates, time.monotonic())
    return rates


# ── reviews ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _reviews_path(project_id: str) -> Path:
    return store.PROJECTS_DIR / project_id / "takeoff_canvas" / "overlap_reviews.json"


def load_reviews(project_id: str) -> dict:
    from collab.config import read_enabled
    if read_enabled(project_id):
        import db
        with db.read_connection() as conn:
            rows = conn.execute("select id, data from entities where project_id=%s and kind='overlap_review' and not deleted",
                                (project_id,)).fetchall()
        return {row["id"]: row["data"] for row in rows}
    path = _reviews_path(project_id)
    try:
        data = json.loads(path.read_text()) if path.exists() else {}
    except (OSError, ValueError):
        log.warning("overlaps: unreadable review file for %s", project_id)
        return {}
    return data.get("reviews", {}) if isinstance(data, dict) else {}


def _save_review(project_id: str, key: str, record: dict) -> None:
    from collab import context
    from collab.config import read_enabled
    if read_enabled(project_id):
        import db
        from collab.team_gate import team
        apply_ops = team("engine").apply_ops
        with db.read_connection() as conn:
            row = conn.execute("select deleted from entities where project_id=%s and kind='overlap_review' and id=%s",
                               (project_id, key)).fetchone()
        op = "update" if row and not row["deleted"] else "create"
        apply_ops(project_id, [{"kind": "overlap_review", "id": key, "op": op, "fields": record}],
                  actor=context.actor(), base_seq=None)
        return
    path = _reviews_path(project_id)
    data = {"reviews": {}, "log": []}
    if path.exists():
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            raise HTTPException(status_code=503, detail="The takeoff review record could not be read. Restore it before marking more.")
    data.setdefault("reviews", {})[key] = record
    data.setdefault("log", []).append({**record, "key": key})
    data["log"] = data["log"][-2000:]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    durable.replace(tmp, path)


# ── the computation ──────────────────────────────────────────────────────────────────────────────────────────────
def _read(project_id: str) -> dict:
    import main
    return main._read_annotations(project_id)


def pairs_for(project_id: str, ann: dict | None = None, *, rates: dict | None = None) -> tuple[list[dict], dict]:
    """(every pair with its review status, the summary) for the project as stored. Cached per canvas revision and
    review set."""
    ann = ann if ann is not None else _read(project_id)
    reviews = load_reviews(project_id)
    shapes = ann.get("shapes") or []
    sig = (ann.get("rev"), len(shapes), json.dumps(reviews, sort_keys=True, default=str))
    with _LOCK:
        hit = _CACHE.get(project_id)
    if hit and hit[0] == sig:
        found = hit[1]
    else:
        sheets = sheet_info(project_id, ann, [s.get("sheet_id") for s in shapes if isinstance(s, dict)])
        found = overlap_guard.find_overlaps(shapes, ann.get("conditions") or [], sheets,
                                            authors=authors(project_id, shapes), metric=ann.get("units") == "metric")
        with _LOCK:
            _CACHE[project_id] = (sig, found)
    pairs = overlap_guard.apply_reviews([dict(p) for p in found], reviews)
    summary = overlap_guard.summarize(pairs, rates if rates is not None else _rates(project_id, ann, compute=False))
    return pairs, summary


def readiness_input(project_id: str, ann: dict, priced: dict | None) -> dict | None:
    """What readiness needs: the open pairs, never raising (a broken page must not break the bid check)."""
    try:
        rates = overlap_guard.condition_rates((priced or {}).get("lines") or [], ann.get("shapes") or [], ann.get("conditions") or [])
        pairs, summary = pairs_for(project_id, ann, rates=rates)
    except Exception:   # noqa: BLE001
        log.warning("overlaps: readiness check skipped for %s", project_id, exc_info=True)
        return None
    examples = list(dict.fromkeys(f"{p['newer']['tag']} on {p['newer']['sheet_label']}" for p in pairs if p["status"] == "open"))
    return {**summary, "examples": examples[:3]}


# ── routes ───────────────────────────────────────────────────────────────────────────────────────────────────────
@router.get("")
def list_overlaps(project_id: str, request: Request) -> dict:
    user = current_user(request)
    _require(project_id, user, "read")
    ann = _read(project_id)
    rates = _rates(project_id, ann, compute=True)
    pairs, summary = pairs_for(project_id, ann, rates=rates)
    return {"overlaps": pairs, "summary": summary, "rev": ann.get("rev"),
            "units": ann.get("units") or "imperial", "can_review": can_access(project_id, user, "edit")}


class _Shape(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str = Field(min_length=1, max_length=256)
    sheet_id: str = Field(min_length=1, max_length=512)
    condition_id: str = Field(min_length=1, max_length=256)
    measure_role: str = Field(min_length=1, max_length=64)
    verts_norm: list[list[float]] = Field(max_length=MAX_POINTS)


class CheckBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    shapes: list[_Shape] = Field(min_length=1, max_length=MAX_CHECK_SHAPES)
    conditions: list[dict] = Field(default_factory=list, max_length=20)


@router.post("/check")
async def check_overlaps(project_id: str, body: CheckBody, request: Request) -> dict:
    """The shapes just drawn against everything already on the takeoff — the warning at the moment of drawing.
    A read: it never saves, never refuses the shape."""
    user = current_user(request)
    await run_in_threadpool(_require, project_id, user, "read")
    return await run_in_threadpool(_check, project_id, [s.model_dump() for s in body.shapes], body.conditions)


def _check(project_id: str, drawn: list[dict], extra_conditions: list[dict]) -> dict:
    ann = _read(project_id)
    ids = {s["id"] for s in drawn}
    shapes = [s for s in ann.get("shapes") or [] if isinstance(s, dict) and s.get("id") not in ids] + drawn
    conditions = list(ann.get("conditions") or [])
    known = {c.get("id") for c in conditions if isinstance(c, dict)}
    conditions += [c for c in extra_conditions if isinstance(c, dict) and c.get("id") and c.get("id") not in known]
    sheets = sheet_info(project_id, ann, [s.get("sheet_id") for s in shapes])
    groups = {(sheets.get(s.get("sheet_id")) or {}).get("group") for s in drawn}
    # only the drawn sheets and their repeats: the check stays proportional to one sheet, not the project
    nearby = [s for s in shapes if s.get("id") in ids or (sheets.get(s.get("sheet_id")) or {}).get("group") in groups]
    found = overlap_guard.find_overlaps(nearby, conditions, sheets, authors=authors(project_id, nearby), only=ids,
                                        metric=ann.get("units") == "metric")
    pairs = overlap_guard.apply_reviews(found, load_reviews(project_id))
    summary = overlap_guard.summarize(pairs, _rates(project_id, ann, compute=False))
    return {"overlaps": pairs, "summary": summary, "rev": ann.get("rev")}


class ReviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["intentional", "open"]
    note: str = Field(default="", max_length=500)


@router.put("/{key}/review")
def review_overlap(project_id: str, key: str, body: ReviewBody, request: Request) -> dict:
    """Mark one pair intentional (both kept on purpose: two layers, an alternate, a deliberate repeat) or open it
    again. The note says why; the quantity is recorded so an overlap that later grows asks again."""
    user = current_user(request)
    _require(project_id, user, "edit")
    if user.get("role") in ("agent", "service", "system"):
        raise HTTPException(status_code=403, detail="Only a person can mark a double count intentional.")
    if body.status == "intentional" and len(body.note.strip()) < 3:
        raise HTTPException(status_code=422, detail="Say why both measurements stay (a few words).")
    with project_write_lock(project_id):
        pairs, _summary = pairs_for(project_id)
        pair = next((p for p in pairs if p["key"] == key), None)
        if pair is None:
            raise HTTPException(status_code=409, detail={"error": "overlap_gone", "message": "These two measurements no longer overlap."})
        from deps import actor_fields
        actor = actor_fields(user)
        record = {"status": body.status, "note": body.note.strip(), "quantity": pair["quantity"], "unit": pair["unit"],
                  "shapes": sorted([pair["older"]["shape_id"], pair["newer"]["shape_id"]]),
                  "label": f"{pair['newer']['tag']} on {pair['newer']['sheet_label']}",
                  "by": actor.get("actor_id") or actor["by"], "by_name": user.get("name") or actor["by"],
                  "at": datetime.now(timezone.utc).isoformat()}
        _save_review(project_id, key, record)
    pairs, summary = pairs_for(project_id)
    return {"overlap": next((p for p in pairs if p["key"] == key), None), "summary": summary}
