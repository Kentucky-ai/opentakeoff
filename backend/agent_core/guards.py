"""Pre-call guards shared by every caller of the app's tools: the in-app agent (agent_core.registry) and the MCP server
(mcp_api). A guard answers why a call must not run, or None.

wrong_floor_sheet: a floor takeoff on a sheet that is clearly not a floor plan (a schedule, RCP, elevation or another
trade's sheet) is refused with where the rooms are. Live 2026-10-26 (Set E A631 FINISH SCHEDULE): "take off the wall
finishes on A631" ran floor_takeoff on the schedule page and made one 53,348 SF "carpet" shape. (Moved from agent v2's
pipelines when its chat stack was removed.)
"""
from __future__ import annotations

import logging
import re

log = logging.getLogger("spline")

_NOT_FLOOR = ("OVERALL", "ENLARGED", "DEMO", "ROOF", "CEILING", "REFLECTED", "RCP", "SITE", "POWER", "LIGHTING",
              "ELECTRICAL", "PLUMBING", "MECHANICAL", "HVAC", "FIRE", "STRUCTURAL", "FOUNDATION", "FRAMING", "SCHEDULE",
              "DETAIL", "ELEVATION", "SECTION")


def _is_floor_title(title: str) -> bool:
    """A floor or finish plan: not a schedule, RCP, roof, enlarged, demolition or another trade's plan. A sheet that is
    both a finish schedule and finish plans (Office Building A161A: FINISH SCHEDULE AND FINISH PLANS) counts."""
    t = (title or "").upper()
    if "FLOOR PLAN" not in t and "FINISH PLAN" not in t and not re.search(r"\bFLOOR\b.*\bPLAN", t):
        return False
    bad = [w for w in _NOT_FLOOR if w in t]
    if re.search(r"\bFLOOR\b", t):
        # a combined sheet ("FLOOR & CEILING PLAN", College A-101) is still the floor plan
        bad = [w for w in bad if w not in ("CEILING", "REFLECTED", "RCP")]
    if "FINISH PLAN" in t and "SCHEDULE" in bad:
        bad.remove("SCHEDULE")
    return not bad


_NEVER_FLOORS = ("REFLECTED", "CEILING", "RCP", "ROOF", "ELEVATION", "SECTION", "DETAIL", "SITE", "ELECTRICAL", "POWER",
                 "LIGHTING", "MECHANICAL", "PLUMBING", "HVAC", "FIRE ", "STRUCTURAL", "FOUNDATION", "FRAMING", "TELECOM")
FLOOR_TOOLS = ("floor_takeoff", "floor_model_start")


def wrong_floor_sheet(project_id: str, name: str, args) -> str | None:
    """Why a floor takeoff must not run on this sheet, or None. A ceiling plan, schedule, elevation or another trade's
    sheet has no floors to take off: run there, the model outlines the page itself (Set E A631 FINISH SCHEDULE,
    2026-10-26: "take off the wall finishes on A631" made v1 and a handed-over v2 turn alike run floor_takeoff on the
    schedule page, one 53,348 SF "carpet" shape). Enlarged and overall plans stay allowed; an unknown title is
    allowed."""
    if name not in FLOOR_TOOLS or not isinstance(args, dict) or not args.get("sheet_id"):
        return None
    try:
        import plan_index
        sheets = {s["sheet_id"]: s for s in (plan_index.summary(project_id, sheets=True) or {}).get("sheets") or []}
    except Exception:   # noqa: BLE001 - no index: the tool decides, as in v1
        return None
    sid = args["sheet_id"]
    row = sheets.get(sid) or sheets.get(sid.removesuffix("#1")) or sheets.get(sid + "#1")
    title = ((row or {}).get("title") or "").upper()
    if not title:
        return None
    if not _clearly_not_floor(title) or rooms_on(project_id).get(row["sheet_id"]):
        return None
    if is_floor_sheet({**row, "titles": _view_titles(project_id).get(row["sheet_id"]) or []}):
        return None         # a finish plan printed on the sheet (its view titles) makes it the floor's sheet
    plan, _ = floor_plan_for(project_id, None)
    label = (sheets.get(plan) or {}).get("sheet_no") or plan
    return (f"{name}: not run. {(row or {}).get('sheet_no') or sid} is {title.title()}, not a floor plan: it has no floors "
            f"to take off. The rooms are on {label}" + (f" ({sheets[plan]['title'].title()})" if plan in sheets else "")
            + "; read heights, types and tags from this sheet as text instead.")


def _clearly_not_floor(title: str) -> bool:
    """A title that is certainly not a floor plan: a ceiling, roof, elevation or another trade's sheet, a schedule with
    no plan on it ("FINISH SCHEDULE"), a cover, index, notes or legend sheet. A title cut short by the index
    ("FINISH SCHEDULE AND FINISH" for "... FINISH PLANS", Office Building A161A) or unclear is not certain."""
    t = (title or "").upper().strip()
    if re.search(r"\bFLOOR\b.*\bPLAN", t) and not re.search(r"\b(DEMO\w*|ROOF|FRAMING|FOUNDATION)\b", t):
        return False        # names a floor plan, alone or combined with a ceiling plan
    if any(w in t for w in _NEVER_FLOORS):
        return True
    if re.search(r"SCHEDULES?$", t) and "PLAN" not in t:
        return True
    return bool(re.search(r"\b(COVER|INDEX|GENERAL NOTES|LEGEND|ABBREVIATIONS|SPECIFICATIONS?)\b", t)) and "PLAN" not in t


def rooms_on(project_id: str) -> dict:
    """sheet -> how many floor shapes the canvas holds on it (rooms already taken off show where the floor plan is)."""
    try:
        import main
        with main.project_write_lock(project_id), main._ANN_LOCK:
            ann = main._read_annotations(project_id)
    except Exception:   # noqa: BLE001
        return {}
    out: dict = {}
    for sh in ann.get("shapes") or []:
        if isinstance(sh, dict) and sh.get("measure_role") == "floor_area" and len(sh.get("verts_norm") or []) >= 3:
            out[sh.get("sheet_id")] = out.get(sh.get("sheet_id"), 0) + 1
    return out


def _view_titles(project_id: str) -> dict:
    """sheet_id -> the drawing titles printed on that page (finish_plan.view_titles over the plan index's text lines):
    the title-block title the index keeps can be cut short or name only the project. {} when the index cannot be read."""
    try:
        import finish_plan
        return {k: finish_plan.view_titles(v) for k, v in finish_plan._page_lines(project_id).items()}
    except Exception:   # noqa: BLE001 - the title-block titles still rank the sheets
        log.warning("agent v2: view titles unreadable for %s", project_id, exc_info=True)
        return {}


def _views(row: dict) -> list[str]:
    """The view titles that may speak for a sheet: none on another trade's, a ceiling or a roof sheet by its title block
    ("FIRST FLOOR PLAN - POWER" on an E sheet is not the floor plan)."""
    title = (row.get("title") or "").upper()
    return [] if any(w in title for w in _NEVER_FLOORS) else list(row.get("titles") or [])


def _is_finish(row: dict) -> bool:
    """A floor FINISH plan by its title or a view title printed on it (finish_plan.is_finish_plan)."""
    import finish_plan
    return any(finish_plan.is_finish_plan(t) for t in [row.get("title") or "", *_views(row)])


def _cut_finish(row: dict) -> bool:
    """A title-block title the index cut short mid-name after FINISH ("FINISH SCHEDULE AND FINISH" for "... FINISH
    PLANS", Office Building A161A), on a sheet whose view titles could not be read to settle it."""
    return not row.get("titles") and bool(re.search(r"\bAND FINISH(ES)?$|\bFINISH (PL\w*|P)$",
                                                       (row.get("title") or "").upper().strip()))


def is_floor_sheet(row: dict) -> bool:
    """A floor or finish plan by every title the index has for it: the title block, the view titles printed on the
    page (finish_plan) or a title cut short after FINISH."""
    return (_is_finish(row) or _cut_finish(row)
            or any(_is_floor_title(t) for t in [row.get("title") or "", *_views(row)]))


def _sheet_rows(project_id: str) -> list[dict]:
    import plan_index
    sheets = [dict(s) for s in (plan_index.summary(project_id, sheets=True) or {}).get("sheets") or []]
    views = _view_titles(project_id) if sheets else {}
    for s in sheets:
        s["titles"] = views.get(s.get("sheet_id")) or []
    return sheets


def floor_plan_for(project_id: str, sheet: str | None) -> tuple[str | None, str]:
    """(the floor/finish plan a floor-based takeoff runs on, why). The sheet asked for when it is one (by its
    title-block title, the view titles printed on it, or the rooms on it); else the sheet holding rooms, else the set's
    finish plan, else its floor plan (A631 FINISH SCHEDULE -> A101 FLOOR PLAN). The why is what the index says, never a
    reason nothing checked."""
    sheets = _sheet_rows(project_id)
    by_key = {s["sheet_id"]: s for s in sheets}
    keys = [sheet, sheet.removesuffix("#1") if sheet else None, (sheet + "#1") if sheet and "#" not in sheet else None]
    asked = next((by_key[k] for k in keys if k and k in by_key), None)
    rooms = rooms_on(project_id)
    if asked and (is_floor_sheet(asked) or rooms.get(asked["sheet_id"])):
        return asked["sheet_id"], ""
    # the sheet that already holds the rooms, then finish plans (title or view titles), titles cut short after FINISH,
    # floor plans by title, then a title the index cut short that may be one (it names FINISH or PLAN and is not
    # clearly something else)
    current = [s for s in sheets if not s.get("superseded_by")]
    held = sorted((k for k in rooms if k in by_key and not by_key[k].get("superseded_by")), key=lambda k: -rooms[k])
    plans = [by_key[k] for k in held]
    page = lambda s: s.get("page") or 0   # noqa: E731
    for test in (_is_finish, _cut_finish, is_floor_sheet):
        plans += sorted((s for s in current if s not in plans and test(s)), key=page)
    plans += [s for s in current if s not in plans and re.search(r"\b(FINISH|PLAN)\b", (s.get("title") or "").upper())
              and not _clearly_not_floor(s.get("title"))]
    if not plans:
        return sheet, ""
    pick = plans[0]
    there = f"{pick.get('sheet_no') or pick['sheet_id']}" + (f" ({pick['title']})" if pick.get("title") else "")
    if asked is None:
        return pick["sheet_id"], f"ran on {pick.get('sheet_no') or pick['sheet_id']} {pick.get('title') or ''}".strip()
    name = asked.get("sheet_no") or sheet
    title = asked.get("title") or ""
    if asked.get("superseded_by"):
        why = f"{name} is a superseded revision"
    elif title or asked.get("titles"):
        shown = "; ".join([t for t in [title, *(asked.get("titles") or [])] if t][:3])
        why = f"{name} ({shown}) is not titled as a floor or finish plan and has no floor shapes on the canvas"
    else:
        why = f"the plan index has no title for {name} and it has no floor shapes on the canvas"
    return pick["sheet_id"], f"{why}, so this ran on {there}"


def check(project_id: str | None, name: str, args) -> str | None:
    """Why this call must not run, or None. Never raises: a guard that cannot tell lets the tool decide."""
    if not project_id:
        return None
    try:
        return wrong_floor_sheet(project_id, name, args)
    except Exception:   # noqa: BLE001
        return None
