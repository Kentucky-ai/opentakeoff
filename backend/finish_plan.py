"""The floor FINISH plan that goes with a picked plan sheet of the same floor.

owner 2026-10-21, open-model eval Restaurant: the person picked A120 FURNITURE & EQUIPMENT PLAN and the floors
are defined on A601 FLOOR FINISH PLAN (BUILDING B): the room finish schedule and the drawn finish boundaries (carpet
fields, the vinyl border, the counter and kitchen tile). The model went to A601, the turn's floor lock refused it four
times and nothing landed: "model should go to A601 for sure". Floor work on a picked plan sheet therefore goes to its
finish-plan companion.

Deterministic, from the plan index only (sheet titles, the drawing-title lines read on each page, room tags; no model
call). A sheet's titles are its title-block title plus the view titles printed on it ("1 FLOOR FINISH PLAN (BUILDING
B)"): the index's title-block reader names every Restaurant sheet "Restaurant". A companion is the ONE sheet that
  - is titled as a floor finish plan (not a wall finish plan, a ceiling/RCP plan, an enlarged plan or details),
  - covers every building/level/area/zone the picked sheet's titles name,
  - and carries EVERY room tag the picked sheet carries (the same rooms, so the same floor, all of it). A finish plan
    missing a room drops that room's floor: Office A801 has no room 110, the owner's A801 key is 3,088 SF against his
    A100 key's 3,668 SF, and taking A100's floors off A801 scored 84.5 against main's 96.2. A picked sheet with too few
    room tags to compare has no companion either: a finish plan is never assumed without that evidence.
The picked sheet must itself be an architectural plan of the floor (not MEP, structural, life safety, RCP, roof...).
When no single sheet qualifies there is no companion and floor work stays on the picked sheet.
"""
from __future__ import annotations

import re

FINISH_PLAN = re.compile(r"\b(?:FLOOR\s+FINISH(?:ES)?|FINISH(?:ES)?\s+FLOOR|FLOORING|FINISH(?:ES)?)\s+PLANS?\b", re.I)
NOT_FLOOR = re.compile(r"\bWALL\b|\bCEILING\b|\bREFLECTED\b|\bRCP\b|\bENLARGED?\b|\bDETAILS?\b|\bELEVATIONS?\b|\bSITE\b"
                       r"|\bUNIT\b|\bBASE\b|\bPER\b", re.I)      # "BASE (PER FLOOR FINISH PLAN)" is a note, not a title
PLAN = re.compile(r"\bPLANS?\b", re.I)
NOT_A_FLOOR_PLAN = re.compile(r"\bREFLECTED\b|\bRCP\b|\bCEILING\b|\bROOF\b|\bSITE\b|\bENLARGED?\b|\bDETAILS?\b|"
                              r"\bELEVATIONS?\b|\bSECTIONS?\b|\bFOUNDATION\b", re.I)
NOT_ARCH = re.compile(r"\b(?:PLUMBING|SANITARY|MECHANICAL|HVAC|DUCT|ELECTRICAL|LIGHTING|POWER|SYSTEMS?|LIFE\s+SAFETY|"
                      r"FIRE|EGRESS|CODE|STRUCTURAL|FRAMING|FOUNDATION|PENETRATION|DEMOLITION|DEMO|ROOF|SITE|CIVIL|"
                      r"LANDSCAPE|KEY|ENGINE|TELECOM|TECHNOLOGY|DATA|SECURITY|AUDIO|SIGNAGE)\b", re.I)
NORTH_LABEL = re.compile(r"^\s*(?:TRUE|PLAN)\s+(?:PLAN|NORTH)\b|\bNORTH\s*$")   # north-arrow labels ("TRUE PLAN", "PLAN NORTH")
MEP_SHEET = re.compile(r"^(?:P|M|E|EL|EP|FP|FA|T|S|C|L|PME|MP|MEP)[-.]?\d", re.I)
TITLE_LINE = re.compile(r"^\s*(?:[A-Z]?\d{1,2}\s+)?([A-Z][A-Z0-9 &/\-(),'#]*\bPLANS?\b[A-Z0-9 &/\-(),'#]*)$")
SHEET_NO_LEAD = re.compile(r"^\s*[A-Z]{1,3}-?\d+[.\-]\d")   # "A1.1 FINISH FLOOR PLAN": a drawing list, not a view title
COVER_TITLES = 6        # a page printing more plan titles than this is a drawing list / cover sheet
NOT_TITLE = re.compile(r"\b(?:NOTES?|LEGEND|SCHEDULE|SEE|REFER|FOR|TO|OF|WITH|ARE|IS|ALL|PROVIDE|VERIFY)\b", re.I)
_ORD = {"FIRST": "1", "SECOND": "2", "THIRD": "3", "FOURTH": "4", "FIFTH": "5", "GROUND": "G", "BASEMENT": "B"}
LEVEL = re.compile(r"\b(?:(BUILDING|BLDG\.?|LEVEL|LVL\.?|AREA|WING|ZONE)\s+([A-Z0-9]{1,3})\b|"
                   r"\b(FIRST|SECOND|THIRD|FOURTH|FIFTH|GROUND|BASEMENT|[1-9](?:ST|ND|RD|TH))\s+(?:FLOOR|LEVEL)\b)", re.I)
MIN_TAGS = 3            # fewer room tags than this on the picked sheet: no evidence, no companion
TAG_SHARE = 1.0         # every room tag on the picked sheet must be on the companion (a missing room is missing floor)


def is_finish_plan(title: str) -> bool:
    return bool(FINISH_PLAN.search(title or "")) and not NOT_FLOOR.search(title or "")


def view_titles(lines) -> list[str]:
    """Drawing titles printed on a page: a short line that is a plan's name, alone or after its view number
    ("1 FLOOR FINISH PLAN (BUILDING B)", "FURNITURE & EQUIPMENT PLAN"); notes that mention a plan are not titles."""
    out = []
    for ln in lines or []:
        if isinstance(ln, (list, tuple)) and ln:
            text = str(ln[0])
        elif isinstance(ln, dict):
            text = str(ln.get("text") or "")
        else:
            text = str(ln or "")
        text = " ".join(text.split()).upper()
        if SHEET_NO_LEAD.match(text) or "KEY PLAN" in text or NORTH_LABEL.search(text):
            continue
        m = TITLE_LINE.match(text)
        if not m or len(text.split()) > 9 or NOT_TITLE.search(m.group(1)):
            continue
        if m.group(1) not in out:
            out.append(m.group(1))
    return [] if len(out) > COVER_TITLES else out


def _levels(title: str) -> set[str]:
    out = set()
    for m in LEVEL.finditer(title or ""):
        if m.group(1):
            kind = m.group(1).upper().rstrip(".").replace("BLDG", "BUILDING").replace("LVL", "LEVEL")
            out.add(f"{kind}:{m.group(2).upper()}")
        else:
            word = m.group(3).upper()
            out.add("LEVEL:" + _ORD.get(word, re.sub(r"(ST|ND|RD|TH)$", "", word)))
    return out


def _titles(row: dict) -> list[str]:
    return [t for t in [str(row.get("title") or ""), *(row.get("titles") or [])] if t]


def _finish(row: dict) -> bool:
    return any(is_finish_plan(t) for t in _titles(row))


def _all_levels(row: dict) -> set[str]:
    return set().union(*(_levels(t) for t in _titles(row))) if _titles(row) else set()


def companion(sheets: list[dict], tags_on: dict, sheet_id: str) -> dict | None:
    """``sheets``: the plan index's sheet rows (sheet_id, sheet_no, title, titles = view titles read on the page,
    superseded_by); ``tags_on``: sheet_id -> the room tags drawn on that sheet. The finish-plan sheet that goes with
    ``sheet_id``, as {sheet_id, sheet_no, title, why}, or None."""
    rows = {s.get("sheet_id"): s for s in sheets if s.get("sheet_id")}
    picked = rows.get(sheet_id)
    if picked is None or _finish(picked) or MEP_SHEET.match(str(picked.get("sheet_no") or "")):
        return None
    plans = [t for t in _titles(picked) if PLAN.search(t)]
    if not plans or any(NOT_ARCH.search(t) for t in plans) or all(NOT_A_FLOOR_PLAN.search(t) for t in plans):
        return None                                         # not a floor plan of the building (RCP, MEP, life safety...)
    cands = [s for s in rows.values() if s.get("sheet_id") != sheet_id and not s.get("superseded_by") and _finish(s)]
    want = _all_levels(picked)
    if want:
        # a candidate naming its building/level/zone must cover every one the picked sheet shows (A224 draws zones 5 and
        # 6: a zone-5 finish plan would drop zone 6); one naming none may still be this floor's
        cands = [s for s in cands if not _all_levels(s) or want <= _all_levels(s)]
    mine = {str(t).strip().upper() for t in tags_on.get(sheet_id) or [] if str(t).strip()}
    if len(mine) < MIN_TAGS:
        return None
    scored = []
    for s in cands:
        theirs = {str(t).strip().upper() for t in tags_on.get(s["sheet_id"]) or []}
        share = len(mine & theirs) / len(mine)
        if share >= TAG_SHARE and len(mine & theirs) >= MIN_TAGS:
            scored.append((share, s))
    if not scored:
        return None
    scored.sort(key=lambda x: -x[0])
    if len(scored) > 1 and scored[1][0] == scored[0][0]:
        return None                                         # two finish plans with the same rooms: not ours to pick
    share, best = scored[0]
    why = f"all {len(mine)} room tags on {picked.get('sheet_no') or sheet_id} are on it"
    title = next((t for t in _titles(best) if is_finish_plan(t)), best.get("title") or "")
    return {"sheet_id": best["sheet_id"], "sheet_no": best.get("sheet_no") or "", "title": title, "why": why}


def _page_lines(project_id: str) -> dict:
    """sheet_id -> the text lines the plan index read on that page."""
    import plan_index
    import store
    record = store.get_project(project_id) or {}
    project_dir = store.PROJECTS_DIR / project_id
    out = {}
    for f in plan_index.plan_files(project_dir, record):
        for p in plan_index.pages_for(project_dir, f["sha256"]) or []:
            out[plan_index.sheet_key(f["name"], int(p["page"]))] = p.get("lines") or []
    return out


def for_project(project_id: str, sheet_id: str) -> dict | None:
    """``companion`` read from the project's plan index. None when the index is not ready or nothing qualifies."""
    import plan_index
    import store
    import floor_model_check
    try:
        summary = plan_index.summary(project_id, sheets=True)
        project_dir = store.PROJECTS_DIR / project_id
        graph = plan_index.graph(project_dir)
        sheets = [dict(s) for s in summary.get("sheets") or []]
        if not sheets or not graph:
            return None
        lines = _page_lines(project_id)
        for s in sheets:
            s["titles"] = view_titles(lines.get(s.get("sheet_id")) or [])
        tags_on = {}
        for s in sheets:
            sid = s.get("sheet_id")
            if sid == sheet_id or _finish(s):
                idx = floor_model_check.sheet_index(project_dir, sid, graph)
                tags_on[sid] = [t["tag"] for t in (idx[0] if idx else [])]
    except Exception:   # noqa: BLE001 - an unreadable index names no companion
        return None
    from metering import same_sheet
    hit = next((s["sheet_id"] for s in sheets if same_sheet(str(s.get("sheet_id")), str(sheet_id))), sheet_id)
    return companion(sheets, tags_on, hit)


def companions(project_id: str, sheet_ids) -> dict:
    """picked sheet -> its companion sheet id, for every picked sheet that has one."""
    out = {}
    for sid in list(sheet_ids or [])[:20]:
        c = for_project(project_id, sid)
        if c:
            out[sid] = c["sheet_id"]
    return out
