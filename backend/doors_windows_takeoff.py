"""Doors & windows takeoff, deterministic (no model call): the door schedule's rows grouped by type and size, matched to the
door tags drawn on the plan sheets, and the window schedule's types counted from the window tags.

Why (owner, 2026-10-18: "we need doors and windows"): the schedule readers and the tag reader already exist for the painter
(wall_openings: schedule_rows, door_tags, tag_symbol). This module reads them once for the whole job and answers what a
door/frame/hardware or glazing estimator prices: EA per door type and size, frames per frame type, doors per hardware set
where the schedule names sets, windows per type, each item citing its schedule row, and what the documents leave open.

A scheduled door NUMBER counts once (rows, not tags: a mark drawn twice on a plan is one door; a mark the plans never tag is
still a door the schedule lists, carried from the schedule and listed in needs_you). Window schedules list TYPES, so a
window type counts once per tag drawn on the plans, checked against the schedule's QTY when it has one.
"""
from __future__ import annotations
import contextvars
import durable

import math
import re
from collections import Counter, defaultdict
from pathlib import Path

import wall_openings as wo

SHEETS_MAX = 10                # plan sheets read for tags, the ones adding the most marks first
SHEETS_MIN = 6                 # read at least these many when they tag marks at all (a mark's best sheet may be a later one)
MIN_MARKS_ON_SHEET = 2         # a sheet that tags fewer distinct schedule marks is a detail or a note, not a plan
_PLAN_LETTER = re.compile(r"^(A|AE|AD|AS|I|ID|G)", re.I)     # architectural / interiors; other disciplines skip
_TYPE_HEADS = ("DOOR TYPE", "TYPE", "TYPE DOOR", "DR TYPE", "PANEL 1 TYPE", "PANEL TYPE")
_FRAME_HEADS = ("FRAME TYPE", "FRAME", "FRAME TYPE/MATERIAL", "MAT'L FRAME", "FRAME MATERIAL", "FRAME MAT")
_HW_HEADS = ("HARDWARE SET", "HDW SET", "HW SET", "HARDWARE", "HDW", "HW", "HARDWARE GROUP", "HDW GROUP", "HW GROUP", "SET",
             "DOOR HARDWARE", "HARDWARE SET NO", "HDW. SET", "HDWR SET", "HDWR")
_RATING_HEADS = ("FIRE RATING", "RATING", "PANEL RATING", "DOOR RATING", "LABEL")
_MATERIAL_HEADS = ("DOOR MATERIAL", "MAT'L DOOR", "PANEL MATERIAL", "MATERIAL", "DOOR MAT")
_QTY_HEADS = ("QTY", "QUANTITY", "COUNT", "NO. REQ", "REQ")
_DESC_HEADS = ("DESCRIPTION", "REMARKS", "NOTES", "NOTE", "OPERATION")
_NONE = re.compile(r"^\s*(-+|N/?A|NONE|NO|—)?\s*$", re.I)


def _words(head: str) -> list[str]:
    return [w[:-1] if len(w) > 3 and w.endswith("S") else w for w in re.findall(r"[A-Z0-9'#]+", head.upper())]


def _cell(row: dict, heads, *, contains=()) -> str:
    cells = row["cells"]
    for h in heads:
        v = cells.get(h, "")
        if v and not _NONE.match(v):
            return v.strip()
    # a two-row header the index joined ("DOOR NOMINAL TYPE", "HARDWARE SETS": mo004 A-601, every door typed "-" and no
    # hardware set read): a head of two or more words matches a header holding those words in order, plurals aside
    for h in heads:
        want = _words(h)
        if len(want) < 2:
            continue
        for head, v in cells.items():
            have = iter(_words(head))
            if v and not _NONE.match(v) and all(w in have for w in want):
                return v.strip()
    for needle in contains:
        v = wo._pick(cells, needle)
        if v and not _NONE.match(v):
            return v.strip()
    return ""


def _size_label(row: dict) -> str:
    w, h = row.get("w_ft"), row.get("h_ft")
    if w and h:
        pair = "PR " if re.match(r"\s*(PR|PAIR)\b", row.get("size_text") or "", re.I) else ""   # "PR 3'-0\"": two leaves
        return f"{pair}{_ft(w)} x {_ft(h)}"
    return (row.get("size_text") or "").strip() or "size not stated"


def _ft(v: float) -> str:
    feet = int(v + 1e-6)
    inches = round((v - feet) * 12, 1)
    if inches >= 12:
        feet, inches = feet + 1, 0
    inches = int(inches) if float(inches).is_integer() else inches
    return f"{feet}'-{inches}\""


def leaves_per_door(group: dict) -> int:
    """2 when the group is pair doors: the size printed "P" / "PR" / "PAIR" (the schedule's "PR 3'-0\"", a swing read as two
    leaves, door_swings.width_label), "pair" in the type, or a schedule row naming two leaves; else 1."""
    size, typ = str(group.get("size") or ""), str(group.get("type") or "")
    if re.match(r"\s*(P|PR|PAIR)\b", size, re.I) or re.search(r"\bPAIR\b", typ, re.I):
        return 2
    # a type followed by its leaf count: "F 2", "FG 2" at 6'-0" (E2E 2026-12-03, a public bid set's A611: doors 100A and
    # 108 were counted 1 each against "20 door leaves"); a type written "F2" is a type name, never a count
    if re.fullmatch(r"\s*[A-Z]{1,3}(?:\s*,\s*[A-Z0-9]+)*\s+2\s*", typ, re.I):
        return 2
    try:
        return 2 if int(group.get("leaves") or 1) == 2 else 1
    except (TypeError, ValueError):
        return 1


def door_group_key(row: dict) -> tuple:
    # a type schedule's marks sit in a TYPE column ("U12") beside its DOOR TYPE ("D1"): the mark is not the door's type,
    # so a row with no door type (a cased opening) is typed "-" (a multifamily A6.00's U12)
    cells = {k: v for k, v in row["cells"].items() if v != row.get("mark")}
    return (_cell({**row, "cells": cells}, _TYPE_HEADS) or "-", _size_label(row))


def group_doors(rows: list[dict]) -> dict:
    """Door rows (not existing-to-remain) grouped by (type, size); frames and hardware sets alongside.

    -> {"groups": [{type, size, count, marks, frames, hardware_sets, rating, material, refs}], "frames": {type: n},
        "hardware_sets": {set: n}, "existing": [mark], "duplicate_marks": [mark]}"""
    groups: dict = {}
    frames, sets = Counter(), Counter()
    existing, dups = [], []
    existing_rows: dict[str, dict] = {}
    for r in rows:
        if r.get("existing"):
            existing.append(r["mark"])
            existing_rows[r["mark"]] = {
                "mark": r["mark"],
                "type": door_group_key(r)[0],
                "size": _size_label(r),
                "frame": _cell(r, _FRAME_HEADS, contains=("FRAME",)),
                "material": _cell(r, _MATERIAL_HEADS),
                "hw_set": _cell(r, _HW_HEADS, contains=("HARDWARE", "HDW")),
                "reason": r.get("existing_reason") or "existing to remain",
            }
            continue
        if r.get("duplicate_mark") and r["mark"] not in dups:
            dups.append(r["mark"])
        key = door_group_key(r)
        g = groups.setdefault(key, {"type": key[0], "size": key[1], "count": 0, "marks": [], "frames": Counter(),
                                    "hardware_sets": Counter(), "ratings": Counter(), "materials": Counter(), "refs": []})
        g["count"] += 1
        g["marks"].append(r["mark"])
        g["refs"].append(r["ref"])
        frame = _cell(r, _FRAME_HEADS, contains=("FRAME", ))
        hw = _cell(r, _HW_HEADS, contains=("HARDWARE", "HDW"))
        rating = _cell(r, _RATING_HEADS)
        material = _cell(r, _MATERIAL_HEADS)
        if frame:
            g["frames"][frame] += 1
            frames[frame] += 1
        if hw:
            g["hardware_sets"][hw] += 1
            sets[hw] += 1
        if rating:
            g["ratings"][rating] += 1
        if material:
            g["materials"][material] += 1
    out = []
    for g in sorted(groups.values(), key=lambda g: (g["type"], g["size"])):
        out.append({**g, "frames": dict(g["frames"]), "hardware_sets": dict(g["hardware_sets"]),
                    "ratings": dict(g["ratings"]), "materials": dict(g["materials"])})
    return {"groups": out, "frames": dict(frames), "hardware_sets": dict(sets), "existing": existing,
            "duplicate_marks": dups, "_existing_rows": existing_rows}


def group_windows(rows: list[dict]) -> list[dict]:
    """Window schedule rows by mark: one row per TYPE; repeated identical rows are one type (listed in `repeats`)."""
    types: dict = {}
    for r in rows:
        t = types.get(r["mark"])
        if t is None:
            qty = _cell(r, _QTY_HEADS)
            types[r["mark"]] = {"mark": r["mark"], "size": _size_label(r), "w_ft": r.get("w_ft"), "h_ft": r.get("h_ft"),
                                "description": _cell(r, _DESC_HEADS)[:160], "qty": int(qty) if qty.isdigit() else None,
                                "ref": r["ref"], "sheet": r.get("sheet"), "repeats": 0, "existing": bool(r.get("existing"))}
        else:
            t["repeats"] += 1
    return list(types.values())


# ── tags on the plans ────────────────────────────────────────────────────────────────────────────────────────────────

def _shape(mark: str) -> str:
    return re.sub(r"[A-Z]", "A", re.sub(r"\d", "9", mark.upper()))


def unscheduled_candidates(source_dir: Path, sheet: str, marks: set) -> list[str]:
    """Words on the sheet written like the schedule's marks (3 digits, D + digits ...) that no schedule row has: the
    candidates for 'a door tag with no schedule row'. door_tags keeps only those drawn inside the door symbol."""
    import served_reading
    import sheet_image
    shapes = {_shape(m) for m in marks}
    fname, page_no = sheet_image._parse_key(sheet)
    words = [(0, 0, 0, 0, w["text"]) for w in served_reading.native_words(Path(source_dir) / Path(fname).name, page_no)]
    out = []
    for w in words:
        t = str(w[4]).strip(sheet_image._TAG_STRIP).upper()
        if t and t not in marks and _shape(t) in shapes and len(t) >= 2 and t not in out:
            out.append(t)
    return out[:400]


# a takeoff on one page reads that page only (owner 2026-12-03: "If you run a door takeoff why would it not just RUN A DOOR
# TAKEOFF ON THE PAGE YOU ARE ON"): set by the route for takeoff(doors | windows) on a sheet; the whole-set read is minutes
ONE_SHEET: contextvars.ContextVar = contextvars.ContextVar("dwt_one_sheet", default="")


def sheet_candidates(project_dir: Path, graph: dict, marks: list[str], numbers: dict, prefer: list[str]) -> list[dict]:
    """Plan sheets that tag the schedule's marks outside its schedules, most distinct marks first (text scan only)."""
    import sheet_image
    import pdfdoc
    from floor_model_check import SCHEDULE_TITLE
    source = Path(project_dir) / "source"
    tables_by_sheet: dict = defaultdict(list)
    for t in (graph or {}).get("tables") or []:
        if t.get("region") and t.get("sheet") and not (t.get("kind") == "reference" and not SCHEDULE_TITLE.search(wo._title(t))):
            tables_by_sheet[t["sheet"]].append(t["region"])
    import json
    import plan_index
    from modules.estimator_guide import doc_locate
    plans = plan_index.plan_pdf_names(project_dir)
    one = ONE_SHEET.get()
    mark_needles = [str(m).strip().upper() for m in marks if str(m).strip()]
    out = []
    for path in sorted(source.glob("*.pdf")):
        if plans and path.name not in plans:
            continue                          # a spec book is not a plan (mo004: 826 pages read, a door "tag" on page 815)
        try:
            with pdfdoc.open_pdf(path) as doc:
                pages = doc.page_count
        except Exception:   # noqa: BLE001 - an unreadable file is skipped, the rest still count
            continue
        # On multi-sheet scans, pre-filter with the Plan Indexer's local page_texts cache so a 25-65 page set
        # does not fire dozens of serial remote find_tags() HTTP calls on pages that never even contain any mark.
        cached_texts = None
        if not one and mark_needles:
            try:
                tpath = doc_locate._texts_cache(path)
                if tpath.is_file():
                    raw_texts = json.loads(tpath.read_text())
                    if isinstance(raw_texts, list) and len(raw_texts) == pages:
                        cached_texts = raw_texts
            except (OSError, ValueError):
                cached_texts = None
        for page in range(1, pages + 1):
            key = path.name if page == 1 else f"{path.name}#{page}"
            if one and key != one:
                continue
            number = (numbers.get(key) or "").strip().upper()
            if number and not _PLAN_LETTER.match(number) and key not in prefer:
                continue
            if cached_texts is not None:
                ptxt = str(cached_texts[page - 1] or "").upper()
                if ptxt and not any(m in ptxt for m in mark_needles):
                    continue
            try:
                found = sheet_image.find_tags(source, key, marks, linework=False, max_line_words=3)
            except Exception:   # noqa: BLE001
                continue
            zones = tables_by_sheet.get(key, [])
            outside = {m: [h for h in hs if not any(z[0] <= h["center_norm"][0] <= z[2] and z[1] <= h["center_norm"][1] <= z[3]
                                                    for z in zones)] for m, hs in found["marks"].items()}
            kinds = {m for m, hs in outside.items() if hs}
            # a room's label (a name stacked over the number) is no door tag: a ceiling plan labels every room and tags no
            # door, so the sheets are ranked by the marks they write unlabelled first (a multifamily set's ceiling plans
            # outranked its floor plans: 147 room labels against 127 hits)
            tagged = {m for m, hs in outside.items() if any(not h.get("label_above") for h in hs)}
            if len(kinds) >= (1 if ONE_SHEET.get() else min(MIN_MARKS_ON_SHEET, len(marks))):
                out.append({"sheet_id": key, "marks": len(kinds), "tagged": len(tagged), "number": number, "_set": tagged})
    # a schedule sheet tags its own marks in the type drawings beside the table (E2E 2026-12-03: W6 counted 1 off the
    # SKYLIGHT type drawing on A611, the schedule's own sheet, against QTY 2): read only when no plan sheet tags them
    roles = {x.get("key"): x.get("role") for x in (graph or {}).get("sheets") or [] if isinstance(x, dict)}
    if any(roles.get(r["sheet_id"]) != "schedule" for r in out):
        out = [r for r in out if roles.get(r["sheet_id"]) != "schedule" or r["sheet_id"] in prefer]
    out.sort(key=lambda r: (r["sheet_id"] not in prefer, -r["tagged"], -r["marks"]))
    # the sheets read are chosen for the marks they add: a set whose unit plans all tag the same unit doors must still
    # reach its clubhouse plan (a multifamily set: six unit plans took every slot and the clubhouse's 12 doors went unread)
    chosen, covered = [], set()
    pool = list(out)
    while pool and len(chosen) < SHEETS_MAX:
        pool.sort(key=lambda r: (r["sheet_id"] not in prefer, -len(r["_set"] - covered), -r["tagged"], -r["marks"]))
        best = pool.pop(0)
        if chosen and not (best["_set"] - covered) and len(chosen) >= SHEETS_MIN:
            break
        chosen.append(best)
        covered |= best["_set"]
    return [{k: v for k, v in r.items() if k != "_set"} for r in chosen]


def _column_rows(rs: list[dict]) -> list[dict]:
    """The hits written down one straight column or row, one per mark, that make up (most of) a class: a schedule's mark
    column the index did not map, not tags on a plan (the same reading count_takeoff makes of an unindexed schedule). Only
    those hits go; a stray hit of the same class stays."""
    for axis in (0, 1):
        order = sorted(rs, key=lambda r: r["at"][axis])
        run: list = []
        for r in order + [None]:
            if run and (r is None or r["at"][axis] - run[-1]["at"][axis] > 0.01):
                if (len(run) >= max(4, 0.8 * len(rs)) and run[-1]["at"][axis] - run[0]["at"][axis] <= 0.03
                        and len({x["mark"] for x in run}) >= 0.8 * len(run) and _row_pitch(run, 1 - axis)):
                    return run
                run = []
            if r is not None:
                run.append(r)
    return []


SCHEDULE_PITCH = 0.02    # a schedule's rows sit closer than this (page fraction) one under the next


def _row_pitch(run: list[dict], axis: int) -> bool:
    """The hits sit one schedule row apart along ``axis``: a mark column, not door tags lined up along a corridor (live
    2026-10-28, an office plan: four offices' turned door tags at one height, 0.03-0.07 of the sheet apart, were taken
    for a schedule column and the four doors were never placed)."""
    at = sorted(r["at"][axis] for r in run)
    gaps = sorted(b - a for a, b in zip(at, at[1:]))
    return bool(gaps) and gaps[len(gaps) // 2] <= SCHEDULE_PITCH


_DEMO_SHEET = re.compile(r"^(AD|D|ED|MD|PD)[-.\s]?\d", re.I)     # demolition plans: AD2.01, D-101
LETTERED_DOOR = re.compile(r"^[A-Z]{1,3}\d{2,4}[A-Z]$")   # "A104G": building letter, room, door letter (never a plain "103")
LABELLED_ROOMS = 5          # room labels read by their stacked names before an unlabelled number may be a door tag
SUFFIXED_DOOR = re.compile(r"^\d{2,4}[A-Z]$")    # "100A": a room's second door; rooms are numbered without the letter


def main_plan_boxes(source, sheet: str) -> list[dict]:
    """The sheet's main floor plan boxes when it also draws a finish plan, a ceiling plan or details of the same floor
    (plan_views.main_plan_boxes); [] when it does not or its titles cannot be read."""
    import plan_views
    return plan_views.main_plan_boxes(plan_views.sheet_views(source, sheet))


def on_main_plan(items: list, boxes: list[dict], at=lambda x: x) -> list:
    """The items on the main plan (Porterville ADU A3-101, 2026-12-03: four doors of the GROUND FLOOR FINISH PLAN counted
    again beside the GROUND FLOOR PLAN's). All of them when the sheet has no main plan box or none would be left."""
    import plan_views
    if not boxes:
        return items
    kept = [x for x in items if plan_views.in_boxes(at(x), boxes)]
    return kept or items


def pick_tags(found: dict, allowed: dict, skip: str | None = None) -> tuple[list[dict], str | None]:
    """The tags of one sheet: the outline class around the schedule marks that is drawn once per door/window, never a
    schedule's mark column, never a named room's tag. Live 2026-10-18, Office AE-100: the door tags carry no outline the
    ink reader sees (symbol "none") while the unmapped schedule column reads as boxes, so the plain door_tags choice kept
    the column and lost every door; here the column is dropped first and an outline-less class may stand in."""
    # a hit in the room tags' outline is a room's number, except where the same mark's room tag was read apart on this
    # sheet: then it is the door's own tag drawn in a like outline (live 2026-10-22, a bank plan's A-101: the door ovals read as
    # "box" like the room boxes, so 109-114, 117 and 119 were taken off the elevations instead)
    # A door numbered after its room with a letter ("100A", "106C") is never a room number either (the public demo set's
    # A101: its door tags sit in their doorways, the door frame reads as the same "box" as the room boxes, and 100A-C,
    # 106A-C and 111A-B were taken for rooms). A plain number with no room tag read apart stays a room's.
    # Where the sheet labels its rooms by name (a name stacked over each number, read on at least LABELLED_ROOMS of them), a
    # number in the room outline with no name over it is a door's tag too (live 2026-10-28, a multifamily A-1.1: closet doors
    # tagged once, their rooms labelled on another sheet, were taken for room numbers).
    roomed = {r["mark"] for r in found.get("rows") or [] if r["room"]}
    labelled = sum(1 for r in found.get("rows") or [] if r.get("labelled")) >= LABELLED_ROOMS
    # a single letter with no outline round it is text, never a door tag ("R" of a spaced-out title, "W" of "W/ MICRO",
    # "X" of 24"X36": a multifamily set's type marks E-X were all "found" so on its unit plans)
    found = {**found, "rows": [r for r in found.get("rows") or [] if not (len(r["mark"]) == 1 and r["symbol"] == "none")]}
    rows = [r for r in found.get("rows") or [] if not r["room"]
            and (r["symbol"] != found.get("room_symbol") or r["mark"] in roomed or SUFFIXED_DOOR.match(r["mark"])
                 or (labelled and LETTERED_DOOR.match(r["mark"])))]
    classes: dict = defaultdict(list)
    for r in rows:
        classes[r["symbol"]].append(r)
    score = {}
    classes.pop(skip, None)     # the other schedule's tags (shared_tag_class): never this schedule's
    for sym in list(classes):
        column = _column_rows(classes[sym])
        classes[sym] = [r for r in classes[sym] if not any(r is c for c in column)]
    for sym, rs in classes.items():
        if not rs:
            continue
        per = Counter(r["mark"] for r in rs)
        excess = sum(max(0, n - allowed.get(m, 1)) for m, n in per.items())
        score[sym] = (len(per) - excess, -excess)
    outlined = {k: v for k, v in score.items() if k != "none" and v[0] > 0}
    best = max(outlined, key=outlined.get) if outlined else None
    bare = score.get("none")
    if bare and bare[0] > 0 and (best is None or outlined[best][0] < 0.5 * bare[0]):
        best = "none"
    if not best:
        return [], None
    tags = list(classes[best])
    # a door whose tag the ink read as another outline (one hit of Office D05.2 read "box" beside 19 "none"): its own hit on
    # this sheet still counts when no tag of the chosen class carries its mark
    have = {t["mark"] for t in tags}
    for sym, rs in classes.items():
        if sym != best and sym in score:
            tags += [r for r in rs if r["mark"] not in have and not have.add(r["mark"])]
    return tags, best


UNCAPPED = 99         # a mark counted per tag drawn (a window type), not once per schedule row
GRID_REACH = 0.6      # a tag whose centre is within this many bubble diameters of a column grid bubble's is that bubble


def grid_bubbles(source, sheet: str) -> list[tuple]:
    """The column grid bubbles of a sheet (grids.read_grids): [(label, x, y, rx, ry)] in page fractions of the visual frame
    (rx, ry: GRID_REACH bubble diameters across, as fractions). [] when the sheet cannot be read or draws no grid."""
    import grids
    import pdfdoc
    import sheet_image
    fname, page_no = sheet_image._parse_key(sheet)
    try:
        with pdfdoc.open_pdf(Path(source) / Path(fname).name) as doc:
            page = doc[page_no]
            W, H = page.rect.width, page.rect.height
            m = page.rotation_matrix if page.rotation else None
            out = []
            for g in grids.read_grids(page, keep_bubbles=True):
                for bx, by, bd in g.get("bubbles") or []:
                    q = pdfdoc.Point(bx, by) * m if m is not None else pdfdoc.Point(bx, by)
                    out.append((str(g.get("label") or "").upper(), q.x / W, q.y / H, GRID_REACH * bd / W, GRID_REACH * bd / H))
            return out
    except Exception:   # noqa: BLE001 - no grid read: every tag stands as before
        return []


def on_grid_bubble(at, mark: str, bubbles: list[tuple]) -> bool:
    """The hit sits in a column grid bubble (MF5 A-101, 2026-12-03: the door schedule's mark "A" was "found" in the grid
    bubbles A at both ends of grid line A, and the doors takeoff placed its only two markers there): a grid's label is
    never a door or window tag. A bubble whose label was not read counts only for a one- or two-character mark (a grid
    label's shape)."""
    if not bubbles or not at:
        return False
    m = str(mark or "").upper()
    for label, x, y, rx, ry in bubbles:
        if (label == m or (not label and len(m) <= 2)) and abs(at[0] - x) <= rx and abs(at[1] - y) <= ry:
            return True
    return False


def drop_grid_bubbles(found: dict, bubbles: list[tuple]) -> dict:
    """door_tags' answer with every hit that is a column grid bubble taken out (rows, tags and unscheduled alike)."""
    if not bubbles:
        return found
    keep = lambda rs: [r for r in rs or [] if not on_grid_bubble(r.get("at"), r.get("mark"), bubbles)]  # noqa: E731
    out = {**found, "rows": keep(found.get("rows")), "tags": keep(found.get("tags")),
           "unscheduled": keep(found.get("unscheduled"))}
    out["grid_bubbles_dropped"] = len(found.get("rows") or []) - len(out["rows"])
    return out


def locate(project_dir: Path, graph: dict, marks: list[str], allowed: dict, numbers: dict, prefer: list[str],
           *, with_unscheduled: bool, skip: dict | None = None) -> dict:
    """Tags of the schedule marks on the plan sheets: {"located": {mark: (sheet, [at...])}, "sheets": [...],
    "unscheduled": [{mark, sheet_id, at}]}. Each mark is placed on the one sheet that tags it most (a door is drawn on
    one floor plan; the same number on an enlarged plan or an elevation is not another door). ``skip``: {sheet: outline
    class} that is another schedule's tags on that sheet (shared_tag_class)."""
    source = Path(project_dir) / "source"
    sheets = sheet_candidates(project_dir, graph, marks, numbers, prefer)
    best: dict = {}
    stats, extra = [], []
    for s in sheets:
        try:
            cand = unscheduled_candidates(source, s["sheet_id"], set(marks)) if with_unscheduled else []
            found = wo.door_tags(source, s["sheet_id"], marks, graph, allowed, extra_marks=cand)
        except (FileNotFoundError, IndexError):
            continue
        if any(len(str(r.get("mark") or "")) <= 3 for r in found.get("rows") or []):
            # a short mark ("A", "B.1", "3") is how a column grid is labelled: its bubbles are no tags
            found = drop_grid_bubbles(found, grid_bubbles(source, s["sheet_id"]))
        per: dict = defaultdict(list)
        tags, symbol = pick_tags(found, allowed, (skip or {}).get(s["sheet_id"]))
        tags = on_main_plan(tags, main_plan_boxes(source, s["sheet_id"]), lambda t: t["at"])
        for t in tags:
            per[t["mark"]].append(t["at"])
        stats.append({"sheet_id": s["sheet_id"], "number": s["number"], "tags": len(tags),
                      "tag_symbol": symbol, "room_symbol": found.get("room_symbol")})
        # a mark is placed on the sheet that tags it most; a tie goes to the sheet whose tags have an outline (a floor plan,
        # not a code sheet that happens to print the number), then to the sheet with more tags (PF G100 vs A110)
        for mark, ats in per.items():
            cur = best.get(mark)
            # hits past the schedule's count are not more evidence: an elevation sheet printing the number twice must not
            # outrank the floor plan that tags the door once (the public demo set: 100B and 106C went to A301)
            # and a demolition plan only when no other plan tags the door (a renovation tags its kept doors on both: live
            # 2026-10-28, a bank's AD2.01 and A2.01; the floor plan is where the work is)
            rank = (min(len(ats), max(1, allowed.get(mark, 1))), not _DEMO_SHEET.match(s["number"] or ""),
                    symbol not in (None, "none"), len(tags))
            # a window type (counted per tag, no cap) goes to the sheet that tags most of the schedule's types: the floor
            # plan, not an elevation that draws one type three times (Porterville ADU, 2026-12-14: window 3 counted 3 off
            # A3-204's elevations while A3-101's plan tags windows 1-8 once each)
            if allowed.get(mark, 1) >= UNCAPPED:
                rank = (len(per),) + rank
            if cur is None or rank > cur[2]:
                best[mark] = (s["sheet_id"], ats, rank)
        extra += [{**u, "sheet_id": s["sheet_id"]} for u in found.get("unscheduled") or [] if u["symbol"] == symbol]
    located = {}
    for mark, (sheet, ats, _rank) in best.items():
        located[mark] = (sheet, ats[:max(1, allowed.get(mark, 1))] if allowed.get(mark) else ats)
    return {"located": located, "sheets": stats, "unscheduled": extra}


# ── the takeoff ──────────────────────────────────────────────────────────────────────────────────────────────────────

# ── no schedule to read: doors and windows off the plan's own linework (live 2026-10-19, Bank: the door &
#    frame schedule is blank in the preliminary set; the chat reported "no doors" over 56 drawn swings) ───────────────────

DOOR_MARK = re.compile(r"^[A-Z]{0,3}[-.]?\d{1,4}[A-Z]{0,2}(?:[-.]\d{1,2}[A-Z]?)?$|^[A-Z]{1,2}\d?$", re.I)
# ...and in a table whose rows are door numbers, a three-letter mark is a door too (a multifamily set's DOOR SCHEDULE -
# SERVICE: "FRR", the fire riser room). Never alone: as a tag on a plan, or in a table of header words, it is a word.
ROW_MARK = re.compile(r"^[A-Z]{3}\d?$", re.I)
MIN_SWINGS = 3            # a sheet with fewer swings is a detail or an elevation, not a floor plan
SAME_DRAWING = 0.6        # a sheet whose swings sit where a kept sheet's do is the same floors drawn again (A-1.0 / A-1.1)
TAGGED_SHARE = 0.5        # where most swings carry a door tag, an untagged swing is a stall, cabinet or gate: listed apart
WINDOW_TAG = re.compile(r"^(SF|SFR|WIN|W)[- ]?(\d{1,2}[A-Z]?)$", re.I)     # never "WT": a wall type (Bank A-121 "WT 12")


def _plan_fpp(source: Path, key: str, scale_for) -> float | None:
    """Feet per page point: the sheet's set scale, else the smallest scale printed under a plan title on it."""
    upp = scale_for(key) if scale_for else None
    if upp:
        return 2.0 * upp
    import sheet_image
    try:
        views = sheet_image.find_tags(source, key, [], linework=False)["views"]
    except Exception:   # noqa: BLE001 - no title read: the sheet is skipped
        return None
    scales = [v["scale"] for v in views if v.get("kind") == "plan" and v.get("scale")]
    if not scales:
        # no titled plan view read: the scale notes printed on the page; the plan is the sheet's smallest-scale drawing
        # (Bank A-1.0: "SCALE: 1/8"=1'-0"" under titles the view reader does not take as plan titles)
        import plan_views
        import served_reading
        fname, page_no = sheet_image._parse_key(key)
        try:
            text = served_reading.plain_text(source / Path(fname).name, page_no)
        except Exception:   # noqa: BLE001
            return None
        scales = [s for s in (plan_views._scale(m.group(0)) for m in plan_views.SCALE_VALUE.finditer(text.replace(" ", ""))) if s]
    return 1.0 / (72.0 * min(scales)) if scales else None


def _page_words(page, lines: list) -> list:
    """(x0, y0, x1, y1, text) in page space: the text layer, plus the index's OCR lines for outlined lettering. The lines
    are read before the document is opened: pdfdoc holds its lock until close, and the index reader opens it again."""
    import pdfdoc as fitz
    import served_reading
    words = [tuple(w[:5]) for w in served_reading.words(served_reading.of_page(page)[0], page)]
    if lines:
        W, H = page.rect.width, page.rect.height
        inv = page.derotation_matrix if page.rotation else None
        for ln in lines:
            b = ln.get("bbox") or []
            if len(b) != 4:
                continue
            r = fitz.Rect(b[0] * W, b[1] * H, b[2] * W, b[3] * H)
            if inv is not None:
                r = r * inv
                r.normalize()
            for t in str(ln.get("text") or "").split():
                words.append((r.x0, r.y0, r.x1, r.y1, t))
    return words


PLAN_DOORS_BUDGET_S = 40.0     # seconds of swing reading per call (a dense CAD page's drawings take seconds each)


OPENING_HALF_FT = 0.5   # a drawn door's box reaches this far either side of its opening line (as door_detect.predict)


def opening_box(points, pad_x: float, pad_y: float) -> list | None:
    """The box (page fractions) of a door's opening: its jamb-to-jamb line (or a pair's two leaves' lines), padded by
    pad_x / pad_y either side, so it covers the wall the door sits in. Live 2026-12-03: doors read by the free drawn-door
    reader were shaded as a tiny box at the hinge, never over the opening."""
    pts = [p for p in points or [] if p is not None]
    if len(pts) < 2:
        return None
    xs, ys = [float(p[0]) for p in pts], [float(p[1]) for p in pts]
    if max(xs) - min(xs) <= 0 and max(ys) - min(ys) <= 0:
        return None
    return [round(max(0.0, min(1.0, v)), 6) for v in (min(xs) - pad_x, min(ys) - pad_y, max(xs) + pad_x, max(ys) + pad_y)]


def plan_doors(project_dir, numbers: dict, prefer: list[str], *, lines_for=None, scale_for=None, pages=None) -> dict:
    """Doors read off the plan sheets' swings when no door schedule rows exist.
    -> {"doors": [{sheet_id, at, leaves, width_in, tag}], "untagged": [...], "sheets": [...], "skipped": [{sheet_id, why}]}
    ``at`` is in page fractions of the visual frame. ``pages`` limits the keys read (tests)."""
    import door_swings
    import pdfdoc
    import plan_index
    import served_reading
    source = Path(project_dir) / "source"
    plans = plan_index.plan_pdf_names(Path(project_dir))
    read = []
    keys = []
    for path in sorted(source.glob("*.pdf")):
        if plans and path.name not in plans:
            continue
        try:
            with pdfdoc.open_pdf(path) as doc:
                count = doc.page_count
        except Exception:   # noqa: BLE001 - an unreadable file is skipped
            continue
        for page in range(count):
            key = path.name if page == 0 else f"{path.name}#{page + 1}"
            if pages is not None and key not in pages:
                continue
            if ONE_SHEET.get() and key != ONE_SHEET.get():
                continue
            number = (numbers.get(key) or "").strip().upper()
            if number and not _PLAN_LETTER.match(number) and key not in prefer:
                continue
            keys.append((path, page, key))
    # The picked sheet first, then the sheets with a scale set, within a reading budget (live 2026-10-19, Coffee Shop Georgetown:
    # no door schedule, the swings of every plan-lettered page of a 72 MB set were read, 159 s, and the chat's call timed
    # out with no doors). A page not reached is listed in skipped, never silently dropped.
    import time
    keys.sort(key=lambda k: (k[2] not in prefer, not (scale_for and scale_for(k[2]))))
    stop = time.monotonic() + PLAN_DOORS_BUDGET_S
    from project_record import doors_placed
    for n, (path, page, key) in enumerate(keys):
        indexed = doors_placed.cached_read(project_dir, key)    # read when the set was indexed: no PDF is opened here
        if indexed:
            from project_record.door_suite import reviewed_read
            indexed = reviewed_read(project_dir, key, indexed)
            read.append({"sheet_id": key, "doors": doors_placed.plan_door_rows(indexed), "fpp": indexed["fpp"], "W": indexed["page_pt"][0], "H": indexed["page_pt"][1]})
            continue
        if time.monotonic() > stop and read:
            for _p, _pg, rest in keys[n:]:
                read.append({"sheet_id": rest, "doors": [], "why": "not read in this call (out of time): its doors are "
                                                                     "not in these counts; say so"})
            break
        fpp = _plan_fpp(source, key, scale_for)
        if not fpp:
            read.append({"sheet_id": key, "doors": [], "why": "no scale set or printed under a plan title"})
            continue
        lines = lines_for(key) if lines_for else []
        # the swings are the Plan Indexer's read (door_swings.doors with the page's words and these lines), asked before
        # the document is opened here: pdfdoc holds its lock until close
        found = served_reading.door_swings_doors(path, page, fpp, lines or [])
        try:
            doc = pdfdoc.open_pdf(path)
        except Exception:   # noqa: BLE001
            continue
        try:
            pg = doc[page]
            W, H = pg.rect.width, pg.rect.height
            m = pg.rotation_matrix if pg.rotation else None
            for d in found:
                q = pdfdoc.Point(*d["at"]) * m if m is not None else pdfdoc.Point(*d["at"])
                d["at_norm"] = [round(q.x / W, 6), round(q.y / H, 6)]
                jamb = d.get("jamb")
                if isinstance(jamb, list) and len(jamb) == 2:
                    ends = [pdfdoc.Point(*e) * m if m is not None else pdfdoc.Point(*e) for e in jamb]
                    d["opening_norm"] = opening_box([(e.x / W, e.y / H) for e in ends], OPENING_HALF_FT / fpp / W,
                                                    OPENING_HALF_FT / fpp / H)
        finally:
            doc.close()
        read.append({"sheet_id": key, "doors": found, "fpp": fpp, "W": W, "H": H})
    plans_read = [r for r in read if len(r["doors"]) >= MIN_SWINGS]
    skipped = [{"sheet_id": r["sheet_id"], "why": r["why"]} for r in read if r.get("why")]
    # enlarged plans (drawn at a larger scale than the main plans) repeat doors the main plan already shows
    # a G-sheet (life-safety or code plan) repeats the architectural floor plans with furniture, egress routes and
    # wheelchair circles drawn over them, often at another scale: with an architectural plan read it is set aside (live
    # 2026-10-22, a bank plan: G-100 won on arcs that were not doors and A-100 / A-121 were dropped as its copies)
    arch = [r for r in plans_read if not (numbers.get(r["sheet_id"]) or "").strip().upper().startswith("G")]
    if arch:
        for r in plans_read:
            if r not in arch:
                skipped.append({"sheet_id": r["sheet_id"], "why": "a code / life-safety plan: its doors are on the architectural plans"})
        plans_read = arch
    if plans_read:
        main_fpp = max(r["fpp"] for r in plans_read)
        for r in plans_read:
            if r["fpp"] < 0.75 * main_fpp:
                skipped.append({"sheet_id": r["sheet_id"], "why": "an enlarged plan (larger scale than the main plans): its doors are on the main plan"})
        plans_read = [r for r in plans_read if r["fpp"] >= 0.75 * main_fpp]
    kept = []
    for r in sorted(plans_read, key=lambda r: -len(r["doors"])):
        same = next((k for k in kept if door_swings.same_doors(
            [{"at": d["at_norm"]} for d in r["doors"]], [{"at": d["at_norm"]} for d in k["doors"]], 1.0, 1.0) >= SAME_DRAWING), None)
        if same:
            skipped.append({"sheet_id": r["sheet_id"], "why": f"the same floors as {same['sheet_id']} drawn again"})
            continue
        kept.append(r)
    doors, untagged = [], []
    for r in kept:
        r["doors"] = on_main_plan(r["doors"], main_plan_boxes(Path(project_dir) / "source", r["sheet_id"]), lambda d: d["at_norm"])
        tagged = sum(1 for d in r["doors"] if d["tag"])
        apart = tagged >= TAGGED_SHARE * len(r["doors"])
        for d in r["doors"]:
            item = {"sheet_id": r["sheet_id"], "at": d["at_norm"], "leaves": d["leaves"], "width_in": d["width_in"], "tag": d["tag"],
                    "kind": d.get("kind", "swing"), **({"opening_norm": d["opening_norm"]} if d.get("opening_norm") else {}),
                    "page_ft": [r["W"] * r["fpp"], r["H"] * r["fpp"]]}
            (untagged if apart and not d["tag"] else doors).append(item)
    return {"doors": doors, "untagged": untagged, "sheets": [r["sheet_id"] for r in kept], "skipped": skipped}


def group_plan_doors(doors: list[dict]) -> dict:
    """Plan doors by leaf width (pairs apart) in the group_doors shape: type '' (no schedule says it), "sliding" for a
    sliding door's panel."""
    import door_swings
    groups: dict = {}
    for i, d in enumerate(doors):
        size = door_swings.width_label(d["width_in"], d["leaves"])
        typ = "sliding" if d.get("kind") == "sliding" else ""
        g = groups.setdefault((typ, size), {"type": typ, "size": size, "count": 0, "marks": [], "frames": {}, "hardware_sets": {},
                                            "ratings": {}, "materials": {}, "refs": [], "from_plan": True})
        g["count"] += 1
        g["marks"].append(d["tag"] or f"swing {i + 1}")
    out = sorted(groups.values(), key=lambda g: (-g["count"], g["size"]))
    return {"groups": out, "frames": {}, "hardware_sets": {}, "existing": [], "duplicate_marks": []}


def plan_window_tags(project_dir, sheets: list[str], *, lines_for=None) -> dict:
    """Window / storefront tags drawn on the plan sheets ("SF 7", "W3"), counted per type: {type: [(sheet_id, at_norm)]}."""
    import pdfdoc
    import sheet_image
    source = Path(project_dir) / "source"
    out: dict = defaultdict(list)
    for key in sheets:
        fname, page_no = sheet_image._parse_key(key)
        lines = lines_for(key) if lines_for else []
        try:
            doc = pdfdoc.open_pdf(source / Path(fname).name)
        except Exception:   # noqa: BLE001
            continue
        try:
            pg = doc[page_no]
            W, H = pg.rect.width, pg.rect.height
            m = pg.rotation_matrix if pg.rotation else None
            words = sorted(_page_words(pg, lines), key=lambda w: (round(w[1]), w[0]))
            used = set()
            for i, w in enumerate(words):
                if i in used:
                    continue
                text, box = str(w[4]).strip("()[]{},.:"), w
                if not WINDOW_TAG.match(text):          # "SF" + "7" written as two words on one line
                    j = next((j for j in range(i + 1, min(i + 4, len(words))) if j not in used
                              and abs(words[j][1] - w[1]) < 0.6 * max(w[3] - w[1], 1) and 0 <= words[j][0] - w[2] < 1.5 * max(w[3] - w[1], 1)), None)
                    if j is None or not WINDOW_TAG.match(text + " " + str(words[j][4]).strip("()[]{},.:")):
                        continue
                    text = text + " " + str(words[j][4]).strip("()[]{},.:")
                    box = (w[0], min(w[1], words[j][1]), words[j][2], max(w[3], words[j][3]))
                    used.add(j)
                mm = WINDOW_TAG.match(text)
                c = pdfdoc.Point((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
                c = c * m if m is not None else c
                out[f"{mm.group(1).upper()} {mm.group(2).upper()}"].append((key, [round(c.x / W, 6), round(c.y / H, 6)]))
        finally:
            doc.close()
    import plan_views
    boxes = {k: main_plan_boxes(source, k) for k in {k for hits in out.values() for k, _ in hits}}
    for t in list(out):
        out[t] = [(k, a) for k, a in out[t] if not boxes[k] or plan_views.in_boxes(a, boxes[k])] or out[t]
    return dict(out)


def condition_tag(prefix: str, key: tuple) -> str:
    """DR-B 3-0x7-0: the type, then the size without its foot and inch marks (tags carry no quotes)."""
    typ, size = key
    short = size.replace("'-", "-").replace("'", "").replace('"', "").replace(" x ", "x").strip()
    head = prefix if typ == "" else f"{prefix}-{typ}"        # a door read off the plan (no type at all): "DR 3-0"
    return head + (f" {short}" if short and not short.startswith("size not") else "")


WINDOW_TAG_CLASSES = ("diamond", "polygon")    # a window's tag outline by drafting convention; a door's is round or a box


def shared_tag_class(door_sheets: list[dict], window_sheets: list[dict]) -> tuple[dict, dict]:
    """Where the door and window schedules number alike (both 1-8) and both took the same tag outline on a sheet, the
    outline each must leave to the other: ({sheet: class the doors skip}, {sheet: class the windows skip}). A diamond or
    hexagon is the window's (Porterville ADU A3-101, 2026-12-03: doors 1-8 in ovals, windows 1-8 in diamonds; the door
    ovals read 7 marks and one box, so the doors took the diamonds too and every door marker sat on a window tag); a
    circle, ellipse or box is the door's."""
    wins = {x["sheet_id"]: x.get("tag_symbol") for x in window_sheets or [] if x.get("tags")}
    door_skip, win_skip = {}, {}
    for x in door_sheets or []:
        sym = x.get("tag_symbol")
        if not x.get("tags") or sym in (None, "none") or wins.get(x["sheet_id"]) != sym:
            continue
        (door_skip if sym in WINDOW_TAG_CLASSES else win_skip)[x["sheet_id"]] = sym
    return door_skip, win_skip


def _schedule_graph(project_dir: Path) -> dict:
    """The plan index's graph with its door and window schedules, read off the sheets' own text layer when the Plan
    Indexer has none (free, on this computer)."""
    import plan_index
    try:
        graph = plan_index.graph(project_dir) or {}
    except Exception as e:   # noqa: BLE001
        if type(e).__name__ != "PaidFeatureLocked":
            raise
        graph = {}
    if not graph.get("tables"):
        # no Plan Indexer read: the door and window schedules are found on the sheets' own text layer, free, on this
        # computer (owner 2026-11-21: anything the agent could do itself is not gated); tags come from the plans
        try:
            from reading.text_tables import project_tables
            tables, _read = project_tables(project_dir.name)
            if tables:
                graph = {**graph, "tables": tables, "available": True}
        except Exception:   # noqa: BLE001 - the plans' swings and tags still answer
            pass
    try:
        graph = _recover_rows(project_dir, graph)
    except Exception:   # noqa: BLE001 - the index's rows stand
        pass
    return graph


def _door_rows(drows: list[dict]) -> tuple[list[dict], bool]:
    """The rows of each door schedule read as door numbers, and whether the schedules read only as header words."""
    read = len(drows)
    tables: dict = defaultdict(list)
    for r in drows:
        tables[(r.get("sheet"), r.get("title"))].append(r)
    out = []
    for rs in tables.values():
        marks = [r for r in rs if DOOR_MARK.match(str(r.get("mark") or "").strip())]
        if len(marks) >= 0.5 * len(rs):
            # a table read as door numbers keeps its lettered service doors too ("FRR", the fire riser room)
            out += [r for r in rs if DOOR_MARK.match(str(r.get("mark") or "").strip())
                    or ROW_MARK.match(str(r.get("mark") or "").strip())]
    return out, bool(read) and not out      # only header words: the schedule was not read, not empty


def _locate_both(project_dir, graph, dmarks, d_allowed, wmarks, w_allowed, numbers, prefer) -> tuple[dict, dict]:
    """The door tags and the window tags of the plans, each schedule leaving the other the outline it tags with where
    both number alike (shared_tag_class)."""
    empty = {"located": {}, "sheets": [], "unscheduled": []}
    doors = locate(project_dir, graph, dmarks, d_allowed, numbers, prefer, with_unscheduled=True) if dmarks else dict(empty)
    wins = locate(project_dir, graph, wmarks, w_allowed, numbers, prefer, with_unscheduled=False) if wmarks else dict(empty)
    if set(dmarks) & set(wmarks):
        door_skip, win_skip = shared_tag_class(doors["sheets"], wins["sheets"])
        if door_skip:
            doors = locate(project_dir, graph, dmarks, d_allowed, numbers, prefer, with_unscheduled=True, skip=door_skip)
        if win_skip:
            wins = locate(project_dir, graph, wmarks, w_allowed, numbers, prefer, with_unscheduled=False, skip=win_skip)
    return doors, wins


def analyze(project_dir, numbers: dict | None = None, sheet: str = "", *, lines_for=None, scale_for=None,
            glass_for=None, doors_only: bool = False) -> dict:
    """The whole doors & windows reading of one project. Pure: nothing is written.

    -> {status, doors: {...group_doors..., "scheduled", "located", "unlocated"}, windows: [...], sheets, needs_you,
        "schedules"}. With no door schedule rows the doors come off the plans' swings and the windows off their tags or
    the glass in the rooms' walls (``status`` "from_plans"); "nothing_found" only when the plans show no door either.
    ``lines_for(key)``: the index's text lines of a sheet (outlined lettering); ``scale_for(key)``: its set units per px;
    ``glass_for(keys)``: glazing stretches along the rooms on those sheets."""
    project_dir = Path(project_dir)
    graph = _schedule_graph(project_dir)
    drows, dsched = wo.schedule_rows(graph, "door")
    if not drows:
        # the index read no door schedule: read one from the sheets' words where a sheet names it (its region keeps the
        # schedule's own marks from being taken for tags on that sheet)
        try:
            extra = _schedule_from_words(project_dir, numbers or {})
        except Exception:   # noqa: BLE001 - the plans' swings still answer
            extra = []
        if extra:
            graph = {**graph, "tables": [*(graph.get("tables") or []), *extra]}
            drows, dsched = wo.schedule_rows(graph, "door")
    # a door number is short and number-like ("101", "100A", "D3", "A"); a header word read as a mark is no door (live
    # 2026-10-19, USDA Mt Sterling: an OCR'd schedule gave "MAT'L.", "DETAIL JAMB", "HGT." ... as 16 doors)
    # judged per schedule: one table of header words, or another table read in with the doors, never sets a readable
    # door schedule aside (live 2026-10-22, a bank plan: the 13-row DOOR SCHEDULE went with 74 hardware rows read as doors)
    drows, unreadable = _door_rows(drows)
    wrows, wsched = wo.schedule_rows(graph, "window")
    schedules = dsched + wsched
    numbers = numbers or {}
    prefer = [sheet] if sheet else []
    needs: list[dict] = []
    out: dict = {"status": "done", "schedules": schedules, "needs_you": needs}
    if not drows:
        # no door schedule rows (absent, blank or unread): the doors are on the plans anyway
        if unreadable:
            needs.append({"kind": "door_schedule_unreadable",
                          "why": f"the door schedule read as {read} row(s) of header words, not door numbers: counted from the plans"})
        return _from_plans(project_dir, graph, wrows, numbers, prefer, out, lines_for=lines_for, scale_for=scale_for,
                           glass_for=glass_for, doors_only=doors_only)

    from project_record.door_suite import excluded_marks
    excluded = excluded_marks(project_dir)
    drows = [r for r in drows if str(r["mark"]).upper() not in excluded]
    out["excluded_by_review"] = sorted(excluded)
    dmarks = list(dict.fromkeys(r["mark"] for r in drows))
    wmarks = list(dict.fromkeys(r["mark"] for r in wrows))
    # For doors-only panel reads, skip window tag scanning unless door and window schedules share mark strings
    # (where shared_tag_class needs both outline classes to tell door ovals from window diamonds).
    scan_wmarks = wmarks if (not doors_only or (set(dmarks) & set(wmarks))) else []
    d_allowed = Counter(r["mark"] for r in drows)
    w_allowed = {m: UNCAPPED for m in scan_wmarks}
    doors, wins = _locate_both(project_dir, graph, dmarks, d_allowed, scan_wmarks, w_allowed, numbers, prefer)

    grouped = group_doors(drows)
    existing_rows = grouped.pop("_existing_rows", {})
    by_mark = defaultdict(list)
    for r in drows:
        by_mark[r["mark"]].append(r)
    for g in grouped["groups"]:
        g["located"] = sum(1 for m in dict.fromkeys(g["marks"]) if m in doors["located"])
        g["unlocated"] = [m for m in dict.fromkeys(g["marks"]) if m not in doors["located"]]
        g["tag_sheets"] = sorted({doors["located"][m][0] for m in dict.fromkeys(g["marks"]) if m in doors["located"]})
    scheduled = sum(g["count"] for g in grouped["groups"])
    unlocated = [m for g in grouped["groups"] for m in g["unlocated"]]
    out["doors"] = {**grouped, "scheduled": scheduled, "located": scheduled - len(unlocated), "unlocated": unlocated,
                    "rows": len(drows), "sheets": doors["sheets"]}
    out["_existing_rows"] = existing_rows
    if ONE_SHEET.get() and unlocated:
        # one sheet read: a door tagged on another sheet is not missing, it is that sheet's takeoff
        needs.append({"kind": "doors_on_other_sheets", "count": len(unlocated), "marks": unlocated[:40],
                      "why": f"{len(unlocated)} door(s) of the schedule have no tag on this sheet: not placed here; run "
                             "the takeoff on the sheet that shows them"})
        unlocated_needs = []
    else:
        unlocated_needs = unlocated
    for m in unlocated_needs:
        r = by_mark[m][0]
        needs.append({"kind": "door_not_on_plans", "mark": m, "ref": r["ref"],
                      "why": "listed in the door schedule, no tag found on the plan sheets read: counted from the schedule, no marker placed"})
    for m in grouped["duplicate_marks"]:
        needs.append({"kind": "duplicate_door_mark", "mark": m, "ref": by_mark[m][0]["ref"],
                      "why": "the schedule lists this door number more than once (different rooms?): each row counted"})
    for m in grouped["existing"]:
        needs.append({"kind": "existing_door", "mark": m, "ref": by_mark[m][0]["ref"],
                      "why": "existing to remain: not counted, no marker"})
    _door_hands(project_dir, doors["located"], grouped["groups"], out["doors"], scale_for=scale_for)
    if not doors_only:
        _hardware_and_install(project_dir, drows, dsched, numbers, out, needs)
    unsched = {}
    for u in doors["unscheduled"]:
        if str(u["mark"]).upper() in excluded:
            continue
        unsched.setdefault((u["mark"], u["sheet_id"]), u)
    out["doors"]["tags_without_schedule_row"] = [{"mark": m, "sheet_id": s, "at": u["at"]} for (m, s), u in unsched.items()]
    for (m, s), u in unsched.items():
        needs.append({"kind": "tag_without_schedule_row", "mark": m, "sheet_id": s, "at": u["at"],
                      "why": "a door tag on the plan has no row in the door schedule: not counted; ask or add the row"})
    if not drows and not excluded:
        needs.append({"kind": "no_door_schedule", "why": "no door schedule in the plan index"})
    drawn = _drawn_not_scheduled(project_dir, numbers, doors, unsched, set(dmarks) | excluded, unlocated, lines_for=lines_for,
                                 scale_for=scale_for)
    if drawn["doors"]:
        grouped_drawn = group_plan_doors(drawn["doors"])
        for g in grouped_drawn["groups"]:
            g.update(located=g["count"], unlocated=[], tag_sheets=[drawn["sheet"]], not_scheduled=True)
            out["doors"]["groups"].append(g)
        out["doors"]["drawn_not_scheduled"] = len(drawn["doors"])
        doors["located"].update({d["mark"]: (drawn["sheet"], [d["at"]]) for d in drawn["doors"]})
        doors.setdefault("openings", {}).update({d["mark"]: [d["opening_norm"]] for d in drawn["doors"] if d.get("opening_norm")})
        sliding = sum(1 for d in drawn["doors"] if d.get("kind") == "sliding")
        needs.append({"kind": "drawn_door_not_scheduled", "count": len(drawn["doors"]), "sliding": sliding,
                      "sheet_id": drawn["sheet"],
                      "why": (f"{len(drawn['doors'])} door(s) drawn on {drawn['sheet']} with no door schedule tag beside them "
                              f"(booths, offices, doors the schedule leaves out"
                              + (f"; {sliding} sliding, read from the panel beside its wall" if sliding else "")
                              + "): counted as doors at their drawn width. Carried option A: type, frame and hardware as "
                              "the project's standard door (Decision)")})
    if drawn.get("walkin"):
        out["doors"]["walkin_box_doors"] = len(drawn["walkin"])
        needs.append({"kind": "walkin_box_door", "count": len(drawn["walkin"]), "sheet_id": drawn["sheet"],
                      "at": [w["at"] for w in drawn["walkin"]],
                      "why": f"{len(drawn['walkin'])} walk-in box door(s) (usually by the equipment vendor): not counted"})
    if drawn["narrow"]:
        needs.append({"kind": "untagged_swings", "count": drawn["narrow"],
                      "why": (f"{drawn['narrow']} narrow untagged swing(s) (under {DRAWN_DOOR_MIN_IN}\"): toilet partition "
                              "stalls, cabinets or gates, not counted as doors")})

    if doors_only:
        out["windows"] = {"types": [], "scheduled_types": 0, "total": 0, "sheets": []}
        out["_located"] = {"doors": doors["located"], "windows": {}, "openings": doors.get("openings") or {}}
        return out

    types = group_windows(wrows)
    if not wrows:
        # the plan sheets that tag the doors are where the window / storefront tags are (Restaurant A110: SF 1..SF 7)
        tag_sheets = [x["sheet_id"] for x in doors["sheets"] if x.get("tags")] or [x["sheet_id"] for x in doors["sheets"]]
        types = _windows_without_schedule(project_dir, tag_sheets[:2] or prefer, needs, lines_for=lines_for, glass_for=glass_for)
        wins = {"located": {t["mark"]: (t["tag_sheet"], t["located_at"]) for t in types if t.get("located_at")},
                "sheets": doors["sheets"]}
    for t in (types if wrows else []):
        sheet_id, ats = wins["located"].get(t["mark"], (None, []))
        t["tags"] = len(ats)
        t["tag_sheet"] = sheet_id
        t["located_at"] = ats
        t["count"] = len(ats) if ats else (t["qty"] or 0)
        t["counted_from"] = "tags on the plans" if ats else ("schedule QTY" if t["qty"] else "nothing found")
        if t["qty"] is not None and ats and t["qty"] != len(ats):
            needs.append({"kind": "window_count_differs", "mark": t["mark"], "ref": t["ref"],
                          "why": f"{t['mark']}: {len(ats)} tag(s) on the plans vs QTY {t['qty']} in the schedule: carried {len(ats)}, the plan count"})
        if not ats:
            needs.append({"kind": "window_not_on_plans", "mark": t["mark"], "ref": t["ref"],
                          "why": ("listed in the window schedule, no tag found on the plan sheets read: "
                                  + (f"carried the schedule QTY {t['qty']}, no marker placed" if t["qty"] else "no count; find it on the elevations"))})
        if t["repeats"]:
            needs.append({"kind": "window_row_repeated", "mark": t["mark"], "ref": t["ref"],
                          "why": f"the window schedule lists {t['mark']} {t['repeats'] + 1} times: read as one type (counts come from tags)"})
    out["windows"] = {"types": types, "scheduled_types": len(types), "total": sum(t["count"] for t in types),
                      "sheets": wins["sheets"]}
    out["_located"] = {"doors": doors["located"], "windows": wins["located"], "openings": doors.get("openings") or {}}
    return out


_GLAZING_HEADS = ("GLAZING", "GLASS", "GLAZING TYPE", "GLASS TYPE", "LITE", "VISION LITE")
_REMARK_HEADS = ("COMMENTS", "REMARKS", "NOTES", "NOTE", "ACCESS CONTROL")
_LEGEND_LINE = re.compile(r"^\s*((?:GL|G|GT|GLZ)-?\d{1,2}[A-Z]?)\s+(\S.{3,80})$", re.I)
_SPLIT_REMARK = re.compile(r"\s*[,;]\s*(?=[A-Z0-9])")


_SCHED_HEAD_WORDS = {"TYPE", "SIZE", "WIDTH", "HEIGHT", "DOOR", "FRAME", "HARDWARE", "HDW", "FINISH", "MATERIAL", "REMARKS",
                     "LOCATION", "RATING", "GLAZING", "ROOM"}
_SCHED_PAGE = re.compile(r"\bDOOR\s+(?:AND\s+HARDWARE\s+)?SCHEDULES?\b", re.I)


def _recover_rows(project_dir, graph: dict) -> dict:
    """Door schedule rows the index's table dropped, read back from the page's words inside that table: each line between
    the header and the table's last row whose MARK-column word is a door mark the table does not have, its words put
    under the table's own column heads by position. The index keys a reference table's rows by at most three digits, so a
    four-digit door number fell out (a multifamily set's DOOR SCHEDULE - SERVICE: "7575 SPRINKLER ROOM", while "FRR" two
    lines under it was kept). Only door tables whose head cells carry their boxes; nothing else is touched."""
    import pdfdoc
    import sheet_image
    source = Path(project_dir) / "source"
    tables, words_of = [], {}
    for t in graph.get("tables") or []:
        heads = t.get("header_cells") or {}
        mark_h = next((h for h in heads if str(h).strip().upper() in ("MARK", "DOOR", "DOOR NO", "DOOR NO.", "NO.",
                                                                       "DOOR NUMBER", "DOOR #", "NUMBER")), None)
        if not (mark_h and t.get("region") and wo._is_door_table(t)):
            tables.append(t)
            continue
        sheet = t.get("sheet")
        if sheet not in words_of:
            import served_reading
            fname, page_no = sheet_image._parse_key(sheet)
            words_of[sheet] = [(*w["bbox"], str(w["text"]))
                               for w in served_reading.native_words(source / Path(fname).name, page_no)]
        have = {str(r.get("key") or "").strip().upper() for r in t.get("rows") or []}
        # each column's span: its head's box, widened by the boxes the table's own rows give that column (a tiered head
        # carries a box for its top words only)
        hb = {h: list((c or {}).get("bbox")) for h, c in heads.items() if (c or {}).get("bbox")}
        for r in t.get("rows") or []:
            for h, c in (r.get("cells") or {}).items():
                b = (c or {}).get("bbox") if isinstance(c, dict) else None
                if b:
                    hb[h] = [min(hb[h][0], b[0]), hb[h][1], max(hb[h][2], b[2]), hb[h][3]] if h in hb else list(b)
        if mark_h not in hb:
            tables.append(t)
            continue
        x0, y0, x1, y1 = t["region"]
        top = max(((c or {}).get("bbox") or [0, 0, 0, 0])[3] for c in heads.values())
        mx0, _, mx1, _ = hb[mark_h]
        rows_y = [((r.get("cells") or {}).get(mark_h) or {}).get("bbox") for r in t.get("rows") or []]
        rows_y = [b for b in rows_y if b]
        if not rows_y:
            tables.append(t)
            continue
        # between the head and the table's own last row only: a legend or notes printed under a schedule are no rows
        # (the office set's GL-1 CLEAR ... glazing lines under its door schedule)
        bottom = max(b[3] for b in rows_y) + 0.002
        filled = sorted(sum(1 for c in (r.get("cells") or {}).values() if isinstance(c, dict) and str(c.get("text") or "").strip())
                        for r in t.get("rows") or [])
        need = max(3, filled[len(filled) // 2] // 2)     # a row fills about as many columns as the table's own rows
        lines: dict = {}
        for w in words_of[sheet]:
            cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
            if x0 <= cx <= x1 and top < cy <= bottom:
                lines.setdefault(round(cy, 3), []).append(w)
        added = []
        for _y, ws in sorted(lines.items()):
            marks = [w for w in ws if mx0 - 0.002 <= (w[0] + w[2]) / 2 <= mx1 + 0.002]
            if len(marks) != 1:
                continue
            mark = marks[0][4].strip().upper()
            if mark in have or not (DOOR_MARK.match(mark) or ROW_MARK.match(mark)):
                continue
            cells: dict = {}
            last = None
            for w in sorted(ws, key=lambda w: w[0]):
                cx = (w[0] + w[2]) / 2
                h = min((h for h, b in hb.items() if b[0] - 0.002 <= cx <= b[2] + 0.002),
                        key=lambda h: hb[h][2] - hb[h][0], default=None)
                if h is None and last and w[0] - cells[last]["bbox"][2] <= 1.5 * (w[3] - w[1]):
                    h = last                    # a cell's next word, run on past its column's box ("SPRINKLER ROOM")
                if h:
                    c = cells.setdefault(h, {"text": "", "bbox": list(w[:4])})
                    c["text"] = (c["text"] + " " + w[4]).strip()
                    c["bbox"][2] = max(c["bbox"][2], w[2])
                    last = h
            if sum(1 for c in cells.values() if c["text"].strip()) < need:
                continue
            added.append({"key": mark, "sheet": sheet, "cells": cells, "source_keys": [mark], "recovered": True})
            have.add(mark)
        tables.append({**t, "rows": [*(t.get("rows") or []), *added]} if added else t)
    return {**graph, "tables": tables}


def _schedule_from_words(project_dir, numbers: dict) -> list[dict]:
    """Door schedules the plan index did not read as tables, read from the sheet's words by position (a retail A2.4: its
    DOOR SCHEDULE sat beside the hardware tables and the index read only those): the header line (MARK and three door
    column words), its cells split at the gaps, and every line under it whose MARK cell is a door number. Same shape as
    the index's tables (title, sheet, region, rows of cells), so schedule_rows reads them as it reads the index's."""
    import hardware_sets
    import pdfdoc
    import plan_index
    source = Path(project_dir) / "source"
    plans = plan_index.plan_pdf_names(project_dir)
    out = []
    for path in sorted(source.glob("*.pdf")):
        if plans and path.name not in plans:
            continue
        try:
            import served_reading
            with pdfdoc.open_pdf(path) as doc:
                sizes = [(doc[p].rect.width, doc[p].rect.height) for p in range(doc.page_count)]
            for p, (W, H) in enumerate(sizes):
                if True:
                    if not _SCHED_PAGE.search(served_reading.plain_text(path, p) or ""):
                        continue
                    words = [(w["bbox"][0] * W, w["bbox"][1] * H, w["bbox"][2] * W, w["bbox"][3] * H, w["text"])
                             for w in served_reading.native_words(path, p)]
                    key = path.name if p == 0 else f"{path.name}#{p + 1}"
                    out += _word_tables(hardware_sets._lines(words, W, H), W, H, key)
        except Exception:   # noqa: BLE001 - an unreadable file adds no schedule
            continue
    return out


def _word_tables(lines: list[dict], W: float, H: float, sheet: str) -> list[dict]:
    out = []
    for i, ln in enumerate(lines):
        upper = [str(w[4]).upper().strip(".:#") for w in ln["words"]]
        for mi in [k for k, u in enumerate(upper) if u in ("MARK", "NO", "NUMBER")]:
            h = ln["h"]
            # the header's cells: words left to right from MARK, split where the gap is wider than a word space
            cells, cur = [], [ln["words"][mi]]
            for w in ln["words"][mi + 1:]:
                if str(w[4]).endswith(":"):
                    break               # "REMARKS:" over a notes list beside the table: the table ended
                if w[0] - cur[-1][2] > 0.45 * h:     # a word space is about a quarter of the height
                    cells.append(cur)
                    cur = []
                    if w[0] - (cells[-1][-1][2]) > 12 * h:
                        break           # past the table
                cur.append(w)
            if cur:
                cells.append(cur)
            # "HARDWARE REMARKS" set a hair apart: a header of known column words is one column per word
            split = []
            for c in cells:
                if len(c) > 1 and all(str(w[4]).upper().strip(".:#") in _SCHED_HEAD_WORDS | {"MARK", "NO"} for w in c):
                    split += [[w] for w in c]
                else:
                    split.append(c)
            cells = split
            names = [" ".join(str(w[4]) for w in c).upper() for c in cells]
            if sum(1 for n in names for t in n.split() if t in _SCHED_HEAD_WORDS) < 3 or len(cells) < 4:
                continue
            edges = [c[0][0] for c in cells]
            bounds = [(edges[k] - 0.6 * h if k == 0 else (cells[k - 1][-1][2] + edges[k]) / 2,
                       (cells[k][-1][2] + edges[k + 1]) / 2 if k + 1 < len(cells) else cells[k][-1][2] + 4 * h)
                      for k in range(len(cells))]
            x_lo, x_hi = bounds[0][0], bounds[-1][1]
            # rows: each door number in the MARK column anchors one; a row's cells may sit on lines a little above or
            # below it (sizes, "SEE DOOR / TYPE" written over two lines), so each word goes to the nearest anchor
            band, last_y = [], ln["y1"]
            for o in lines[i + 1:]:
                cw = [w for w in o["words"] if x_lo <= (w[0] + w[2]) / 2 < x_hi]
                if not cw:
                    continue
                if o["y0"] - last_y > 6 * h:
                    break
                if any(bounds[0][0] <= (w[0] + w[2]) / 2 < bounds[0][1] and DOOR_MARK.match(str(w[4]).strip("()")) for w in cw):
                    last_y = o["y1"]
                band.append((o, cw))
            anchors = []
            for o, cw in band:
                for w in cw:
                    if bounds[0][0] <= (w[0] + w[2]) / 2 < bounds[0][1] and DOOR_MARK.match(str(w[4]).strip("()")):
                        anchors.append({"y": (w[1] + w[3]) / 2, "mark": str(w[4]).strip("()"), "words": []})
            if len(anchors) < 2:
                continue
            pitch = sorted(b["y"] - a["y"] for a, b in zip(anchors, anchors[1:]))[0] if len(anchors) > 1 else 2 * h
            for o, cw in band:
                for w in cw:
                    cy = (w[1] + w[3]) / 2
                    a = min(anchors, key=lambda a: abs(a["y"] - cy))
                    if abs(a["y"] - cy) <= 0.6 * pitch:
                        a["words"].append(w)
            centres = [(c[0][0] + c[-1][2]) / 2 for c in cells]
            rows = []
            for a in anchors:
                # a cell's words make a phrase ("(2) 3'-0\" x 7'-0\" x 1 3/4\""); the phrase goes to the column whose
                # header is nearest its centre (cells are centred under their headers, not cut at the midpoints)
                vals = {n: [] for n in names[1:]}
                for line in _phrases(a["words"], h):
                    cx = (line[0][0] + line[-1][2]) / 2
                    k = min(range(1, len(cells)), key=lambda k: abs(centres[k] - cx))
                    vals[names[k]].append(" ".join(str(w[4]) for w in line))
                vals = {k_: " ".join(v).strip() for k_, v in vals.items()}
                rows.append({"key": a["mark"], "cells": {names[0]: {"text": a["mark"]}, **{n: {"text": v} for n, v in vals.items()}}})
            if len(rows) >= 2:
                title = next((" ".join(str(w[4]) for w in o["words"]) for o in lines[max(0, i - 3):i]
                              if _SCHED_PAGE.search(" ".join(str(w[4]) for w in o["words"]))), "DOOR SCHEDULE")
                out.append({"sheet": sheet, "kind": "reference", "title": {"text": "DOOR SCHEDULE"}, "from_words": True,
                            "region": [x_lo / W, ln["y0"] / H, x_hi / W, (last_y + h) / H], "rows": rows,
                            "title_read": title})
    return out


def _phrases(words: list, h: float) -> list[list]:
    """Words of one schedule row in reading order, cut into phrases where the gap is wider than a word space (or the
    line changes); the row's MARK word is left out by the caller's columns."""
    out: list = []
    for w in sorted(words, key=lambda w: (round((w[1] + w[3]) / 2 / (0.5 * h)), w[0])):
        if out and abs((out[-1][-1][1] + out[-1][-1][3]) / 2 - (w[1] + w[3]) / 2) <= 0.4 * h and w[0] - out[-1][-1][2] <= 0.45 * h:
            out[-1].append(w)
        else:
            out.append([w])
    return out


def _hardware_and_install(project_dir, drows: list[dict], dsched: list[dict], numbers: dict, out: dict, needs: list) -> None:
    """What goes in with the doors beyond the leaf and frame (owner 2026-10-28: "identifying door type, hardware, and
    additional needed items for install"): each hardware set's items totalled over the doors the schedule puts on it, and
    the install items the schedule states per door: glazing per type, fire-rated (labelled) openings, the comments column
    (ADA thresholds, undercuts, solid-core slabs ...), finishes, and the parts of existing openings that stay. Every line
    cites the schedule rows or set it came from; what the drawings do not state stays not stated."""
    import hardware_sets
    new = [r for r in drows if not r.get("existing")]
    # doors are counted by row: a mark the schedule lists twice is two leaves (the bank's 100E, both vestibule doors on
    # set 1), and a count by mark billed set 1 for two doors where the schedule puts three on it
    set_of, per_set = {}, Counter()
    for r in new:
        v = _cell(r, _HW_HEADS, contains=("HARDWARE", "HDW"))
        if v:
            set_of[r["mark"]] = v
            per_set[v] += 1
    try:
        sets = hardware_sets.read(project_dir, [s["sheet"] for s in dsched if s.get("sheet")], numbers)
    except Exception:   # noqa: BLE001 - the counts stand without the set contents; said below
        sets = []
    hw = hardware_sets.bill(sets, per_set, set_of)
    hw["doors_without_set"] = [r["mark"] for r in new if r["mark"] not in set_of]
    out["hardware"] = hw
    if set_of and not sets:
        needs.append({"kind": "hardware_sets_not_on_drawings",
                      "why": (f"the door schedule names {len(set(set_of.values()))} hardware set(s) and the drawings print no "
                              "set contents: read them from the hardware specification (08 71 00); set counts are carried")})
    for k in hw["missing"]:
        if sets:
            needs.append({"kind": "hardware_set_not_defined", "set": k,
                          "why": f"the door schedule uses hardware set {k} and no set {k} is printed with the others"})
    for k in hw.get("duplicate_set_numbers") or []:
        needs.append({"kind": "hardware_set_number_repeated", "set": k,
                      "why": f"hardware set {k} is printed twice with different contents: both listed in hardware.printed; "
                             "ask which applies"})
    for c in hw["tag_conflicts"]:
        needs.append({"kind": "hardware_set_tag_conflict", "mark": c["mark"],
                      "why": (f"hardware set {c['listed_in']} lists door {c['mark']}, which the door schedule "
                              + (f"puts on set {c['scheduled']}" if c["scheduled"] else "does not list (a misprinted number?)"))})
    # install items stated per door
    glazing, legend, remarks, ratings, finishes, kept = Counter(), {}, Counter(), Counter(), Counter(), Counter()
    marks_of = defaultdict(list)
    for r in new:
        g = _cell(r, _GLAZING_HEADS)
        if g:
            for code in re.findall(r"[A-Z]{1,3}-?\d{1,2}[A-Z]?|TEMPERED|LAMINATED|INSULATED|WIRE", g.upper())[:1] or [g.upper()]:
                glazing[code] += 1
                marks_of[("glazing", code)].append(r["mark"])
        rating = _cell(r, _RATING_HEADS)
        if rating:
            ratings[rating.upper()] += 1
            marks_of[("rating", rating.upper())].append(r["mark"])
        for h in _REMARK_HEADS:
            v = r["cells"].get(h, "")
            if v and not _NONE.match(v):
                for part in _SPLIT_REMARK.split(v.strip()):
                    part = part.strip().upper()
                    if part and not _NONE.match(part):
                        remarks[part] += 1
                        marks_of[("remark", part)].append(r["mark"])
        for head, v in r["cells"].items():
            if "FINISH" in head.upper() and v and not _NONE.match(v) and len(v) > 2:
                part = "frame" if "FRAME" in head.upper() else "door"
                finishes[(part, v.strip().upper())] += 1
    for r in drows:
        for part in r.get("existing_parts") or []:
            if not r.get("existing"):
                kept[part] += 1
                marks_of[("kept", part)].append(r["mark"])
    sheets = {r.get("sheet") for r in drows if r.get("sheet")}
    try:
        import pdfdoc
        import sheet_image
        source = Path(project_dir) / "source"
        for key in sorted(sheets):
            fname, page_no = sheet_image._parse_key(key)
            import served_reading
            if True:
                for line in (served_reading.plain_text(source / Path(fname).name, page_no) or "").splitlines():
                    m = _LEGEND_LINE.match(line.strip())
                    if m and m.group(1).upper().replace(" ", "") in {c.replace(" ", "") for c in glazing}:
                        legend.setdefault(m.group(1).upper(), m.group(2).strip())
    except Exception:   # noqa: BLE001 - the glazing codes stand without their legend text
        pass
    items = []
    for code, n in glazing.most_common():
        items.append({"item": "glazing", "type": code, "description": legend.get(code, ""), "openings": n,
                      "marks": marks_of[("glazing", code)]})
    for rating, n in ratings.most_common():
        items.append({"item": "fire-rated opening (labelled door and frame)", "type": rating, "openings": n,
                      "marks": marks_of[("rating", rating)]})
    for part, n in remarks.most_common():
        items.append({"item": "schedule remark", "type": part, "openings": n, "marks": marks_of[("remark", part)]})
    for (part, fin), n in finishes.most_common():
        items.append({"item": f"{part} finish", "type": fin, "openings": n})
    for part, n in kept.most_common():
        items.append({"item": f"existing {part} kept", "type": "existing", "openings": n, "marks": marks_of[("kept", part)]})
    out["install_items"] = items
    # the same facts per opening, split into the trades that price them (door_trades)
    import door_trades
    plain = []
    for r in new:
        v = set_of.get(r["mark"])
        plain.append({
            "mark": r["mark"], "leaf": _cell(r, _MATERIAL_HEADS), "frame": _cell(r, _FRAME_HEADS, contains=("FRAME", )),
            "rating": _cell(r, _RATING_HEADS), "glazing": _cell(r, _GLAZING_HEADS),
            "finishes": {("frame" if "FRAME" in h.upper() else "door"): c for h, c in r["cells"].items()
                         if "FINISH" in h.upper() and c and not _NONE.match(c)},
            "remarks": [p.strip().upper() for h in _REMARK_HEADS for p in _SPLIT_REMARK.split(r["cells"].get(h, "").strip())
                        if p.strip() and not _NONE.match(p)],
            "kept": r.get("existing_parts") or [], "set": v, "set_key": hardware_sets.norm_set(v) if v else None})
    out["trades"] = door_trades.split(plain, {s["key"]: s for s in sets if not s.get("duplicate_of")})


DRAWN_DOOR_MIN_IN = 32          # an untagged swing this wide is a door the schedule leaves out; narrower is a stall or cabinet
DRAWN_TAG_REACH_FT = 6.0        # a swing this close to a door tag is that tag's door


HANDS_BUDGET_S = 40.0          # seconds of swing reading for the hands (a dense CAD page's drawings take seconds each)
HAND_CONVENTION = ("LH/RH as seen from the push side (the side the door swings away from), hinges on the left = LH; "
                   "ordering states the hand from the outside (corridor, exterior or key side), where a door that swings "
                   "toward you is the reverse of the other hand (LH from its push side = RHR from the other side)")


def _hands_of(swings: list, tags: list, fx: float, fy: float, of: dict) -> None:
    """Each tag to its nearest swing, nearest pairs first (a restroom's door and the door beside it both lie near)."""
    pairs = sorted((math.hypot((sx - at[0]) * fx, (sy - at[1]) * fy), i, k)
                   for i, (sx, sy, _h) in enumerate(swings) for k, (_m, at) in enumerate(tags))
    done_s, done_t = set(), set()
    for dist, i, k in pairs:
        if dist > DRAWN_TAG_REACH_FT:
            break
        if i in done_s or k in done_t:
            continue
        done_s.add(i)
        done_t.add(k)
        if swings[i][2]:
            of.setdefault(tags[k][0], swings[i][2])


def _door_hands(project_dir, located: dict, groups: list, out: dict, *, scale_for=None) -> None:
    """Each placed door's hand, read off the swing drawn at its tag (door_swings.hand): out["hands"] = {by_hand, of,
    not_read, convention} and each group's "hands". A tag whose swing is not read (no swing within DRAWN_TAG_REACH_FT, the
    leaf's open end not drawn, the sheet not reached in time) is "not read": never a guessed hand. A pair is "pair"."""
    import time
    import door_swings
    import pdfdoc
    import served_reading
    import sheet_image
    source = Path(project_dir) / "source"
    by_sheet = defaultdict(list)
    for mark, (sheet, ats) in located.items():
        for at in ats:
            by_sheet[sheet].append((mark, at))
    of, stop = {}, time.monotonic() + HANDS_BUDGET_S
    from project_record import doors_placed
    for sheet in sorted(by_sheet, key=lambda k: -len(by_sheet[k])):
        indexed = doors_placed.cached_read(project_dir, sheet)  # read when the set was indexed: no PDF is opened here
        if indexed:
            W, H, fpp = indexed["page_pt"][0], indexed["page_pt"][1], indexed["fpp"]
            swings = [(d["at_norm"][0], d["at_norm"][1], d.get("hand")) for d in doors_placed.plan_door_rows(indexed) if d["kind"] == "swing"]
            _hands_of(swings, by_sheet[sheet], W * fpp, H * fpp, of)
            continue
        if time.monotonic() > stop:
            break
        fpp = _plan_fpp(source, sheet, scale_for)
        if not fpp:
            continue
        fname, page_no = sheet_image._parse_key(sheet)
        try:
            found = served_reading.door_swings_doors(source / Path(fname).name, page_no, fpp)   # the Plan Indexer's read
            with pdfdoc.open_pdf(source / Path(fname).name) as doc:
                pg = doc[page_no]
                W, H = pg.rect.width, pg.rect.height
                m = pg.rotation_matrix if pg.rotation else None     # page.rect is the visual frame (as plan_doors)
                swings = []
                for d in found:
                    if d["kind"] != "swing":
                        continue
                    q = pdfdoc.Point(*d["at"]) * m if m is not None else pdfdoc.Point(*d["at"])
                    swings.append((q.x / W, q.y / H, d.get("hand")))
        except Exception:   # noqa: BLE001 - the counts stand without the hands
            continue
        _hands_of(swings, by_sheet[sheet], W * fpp, H * fpp, of)
    for g in groups:
        g["hands"] = dict(Counter(of.get(mk, "not read") for mk in g["marks"]))
    out["hands"] = {"by_hand": dict(Counter(of.get(mk, "not read") for g in groups for mk in g["marks"])),
                    "of": of, "convention": HAND_CONVENTION}


def _drawn_not_scheduled(project_dir, numbers: dict, doors: dict, unsched: dict, marks: set, unlocated: list, *,
                         lines_for=None, scale_for=None) -> dict:
    """Door swings on the plan that carries the schedule's tags with no tag beside them: {"doors": [...], "narrow": n,
    "sheet"}. Live 2026-10-22, a bank plan's A-101: the schedule lists 13 doors and the plan also swings the booth doors, which the
    estimator counts; a swing beside a scheduled tag is that door, beside an unscheduled tag it is in needs_you already."""
    per_sheet = Counter(sh for sh, _ in doors["located"].values())
    one = ONE_SHEET.get()
    if one:
        # one sheet read (takeoff on the page the person is on): the doors drawn on it are read whatever the schedule's
        # other doors do. A door tagged on another sheet is that sheet's takeoff, never a marker here, so a swing here is
        # not counted twice (MF5 A-101, 2026-12-03: the unit doors are tagged on the unit plans, the ground floor plan's
        # swings were never read and the takeoff placed two markers, both on grid bubbles)
        if any(sh != one for sh in per_sheet):
            return {"doors": [], "narrow": 0, "sheet": None}
        sheet = one
    # only where the whole schedule is placed on one plan: a scheduled door whose tag was read on another sheet (or not
    # at all) still swings on this one, and would be counted twice (the public demo set's A101: 111B, 106A, 102, 103 and
    # 104 are tagged in rotated hexagons the reader placed on the elevations instead)
    elif len(per_sheet) != 1 or unlocated:
        return {"doors": [], "narrow": 0, "sheet": None}
    else:
        sheet = next(iter(per_sheet))
    try:
        pd = plan_doors(project_dir, numbers, [sheet], lines_for=lines_for, scale_for=scale_for, pages={sheet})
    except Exception:   # noqa: BLE001 - the schedule's count stands without them
        return {"doors": [], "narrow": 0, "sheet": sheet}
    tags = [a for sh, ats in doors["located"].values() if sh == sheet for a in ats]
    tags += [u["at"] for (m, sh), u in unsched.items() if sh == sheet]
    screened = _screened_ends(project_dir, sheet)
    walkin_words = _walkin_words(project_dir, sheet)
    out, narrow, walkin = [], 0, []
    for d in pd["doors"] + pd["untagged"]:
        fx, fy = d["page_ft"]
        if _screened_swing(d, screened):
            continue                    # drawn screened (light grey): existing or not in contract, background to the work
        if d.get("tag") in marks or any(math.hypot((d["at"][0] - t[0]) * fx, (d["at"][1] - t[1]) * fy) <= DRAWN_TAG_REACH_FT
                                        for t in tags):
            continue                    # a scheduled door: its number is written beside the swing, read or not as a tag
        if d["width_in"] < DRAWN_DOOR_MIN_IN and d["leaves"] == 1:
            narrow += 1
            continue
        if _near_walkin(d, walkin_words):
            walkin.append({"at": d["at"], "width_in": d["width_in"]})
            continue                    # a walk-in cooler / freezer box door: the box vendor's, not a building door
        mark = f"drawn {len(out) + 1}"
        out.append({**d, "tag": mark, "mark": mark})
    return {"doors": out, "narrow": narrow, "sheet": sheet, "walkin": walkin}


# Walk-in cooler / freezer boxes come with their own doors from the refrigeration vendor (live 2026-12-03: a restaurant's
# walk-in box doors were counted as building doors under the project's standard type, frame and hardware). A drawn
# swing whose hinge is within WALKIN_REACH_FT of a COOLER / FREEZER / WALK-IN label goes to needs_you, not the count.
WALKIN_REACH_FT = 8.0
_WALKIN = re.compile(r"^(?:COOLER|FREEZER|WALK-?IN)S?\b", re.I)


def _walkin_words(project_dir, sheet: str) -> list[tuple[float, float]]:
    """Centres (page fractions, visual frame) of the sheet's COOLER / FREEZER / WALK-IN words."""
    import pdfdoc
    import sheet_image
    fname, page_no = sheet_image._parse_key(sheet)
    out = []
    try:
        with pdfdoc.open_pdf(Path(project_dir) / "source" / Path(fname).name) as doc:
            page = doc[page_no]
            m = page.rotation_matrix if page.rotation else None
            W, H = (page.rect.width, page.rect.height)
            for w in page.get_text("words"):
                if not _WALKIN.match(str(w[4]).strip()):
                    continue
                q = pdfdoc.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)
                q = q * m if m is not None else q
                out.append((q.x / W, q.y / H))
    except Exception:   # noqa: BLE001 - no words read: every swing stands
        return []
    return out


def _near_walkin(d: dict, spots: list) -> bool:
    fx, fy = d["page_ft"]
    return any(math.hypot((d["at"][0] - x) * fx, (d["at"][1] - y) * fy) <= WALKIN_REACH_FT for x, y in spots)


def _screened_ends(project_dir, sheet: str) -> list[tuple[float, float]]:
    """Ends of the strokes a sheet draws in light grey or dark ink: (x, y, grey) in page fractions, visual frame. A swing
    whose arc is drawn grey is screened background, existing or not in contract, not a door of the work (the public demo set's A101: a grey swing among the
    dispatch workstations counted as an unscheduled door once every scheduled door was placed there)."""
    import pdfdoc
    import sheet_image
    fname, page_no = sheet_image._parse_key(sheet)
    out = []
    try:
        with pdfdoc.open_pdf(Path(project_dir) / "source" / Path(fname).name) as doc:
            page = doc[page_no]
            W, H = page.rect.width, page.rect.height
            m = page.rotation_matrix if page.rotation else None
            for dr in page.get_drawings():
                col = dr.get("color")
                if not col or len(col) < 3:
                    continue
                grey = min(col[:3]) >= 0.45 and max(col[:3]) - min(col[:3]) <= 0.12
                if not grey and max(col[:3]) > 0.3:
                    continue                    # coloured ink is neither: only light grey against dark counts
                for it in dr["items"]:
                    for q in (it[1], it[-1]):
                        if hasattr(q, "x"):
                            q = pdfdoc.Point(q.x, q.y) * m if m is not None else q
                            out.append((q.x / W, q.y / H, grey))
    except Exception:   # noqa: BLE001 - nothing screened read: every swing stands
        return []
    return out


SCREENED_ARC_ENDS = 4     # grey stroke ends lying on a swing's arc (its leaf's radius from the hinge) that make it a grey swing


def _screened_swing(d: dict, ends: list) -> bool:
    """The swing's arc is drawn in light grey: at least SCREENED_ARC_ENDS grey stroke ends lie on the circle of the leaf's
    radius around the hinge and they outnumber the dark ones there (a black swing's own arc ends are dark; a hatch or grey
    furniture ending by it is not its arc: an office plan's crosshatch, the demo set's workstations)."""
    fx, fy = d["page_ft"]
    r = d["width_in"] / 12.0
    hx, hy = d["at"]
    box = 1.2 * r
    grey = dark = 0
    for q in ends:
        dx, dy = (q[0] - hx) * fx, (q[1] - hy) * fy
        if abs(dx) > box or abs(dy) > box:
            continue
        if abs(math.hypot(dx, dy) - r) <= 0.06 * r:
            if q[2]:
                grey += 1
            else:
                dark += 1
    return grey >= SCREENED_ARC_ENDS and grey > 3 * dark      # demo A101: grey swings 32:0 and 34:10, door 107 79:30 (a dashed line)


def _windows_without_schedule(project_dir, sheets: list[str], needs: list, *, lines_for=None, glass_for=None) -> list[dict]:
    """No window schedule rows: window / storefront tags on the plans per type, else the glazed openings in the rooms'
    walls (Restaurant A110 tags its storefronts "SF 1".."SF 7"; Bank's tags are outlined lettering, its glass is drawn)."""
    types = []
    wtags = plan_window_tags(project_dir, sheets, lines_for=lines_for) if sheets else {}
    for mark, spots in sorted(wtags.items()):
        types.append({"mark": mark, "size": "size not stated", "description": "", "qty": None, "ref": None, "sheet": None,
                      "repeats": 0, "existing": False, "tags": len(spots), "tag_sheet": spots[0][0],
                      "located_at": [a for k, a in spots if k == spots[0][0]], "count": len(spots),
                      "counted_from": "tags on the plans"})
    if types:
        needs.append({"kind": "window_sizes_not_scheduled",
                      "why": "no window schedule rows: types counted from the window / storefront tags on the plans; "
                             "sizes from the elevations or storefront details (Decision)"})
        return types
    glass = glass_for(sheets) if (glass_for and sheets) else None
    if glass and glass.get("stretches"):
        types.append({"mark": "GLAZING", "size": f"{glass['lf']} LF of glazing", "description": "glass read in the rooms' walls",
                      "qty": None, "ref": None, "sheet": None, "repeats": 0, "existing": False,
                      "tags": 0, "tag_sheet": None, "located_at": [], "count": len(glass["stretches"]),
                      "counted_from": "glass in the walls", "lf": glass["lf"]})
        needs.append({"kind": "windows_from_glass",
                      "why": (f"no window schedule or window tags read: {len(glass['stretches'])} glazed opening(s), "
                              f"{glass['lf']} LF, read as glass in the room walls; types and heights from the elevations (Decision)")})
    elif glass is not None:
        needs.append({"kind": "no_windows_read", "why": glass.get("why") or "no window schedule, tags or glass read"})
    return types


def _from_plans(project_dir, graph, wrows, numbers, prefer, out, *, lines_for=None, scale_for=None, glass_for=None,
                doors_only: bool = False) -> dict:
    needs = out["needs_you"]
    pd = plan_doors(project_dir, numbers, prefer, lines_for=lines_for, scale_for=scale_for)
    grouped = group_plan_doors(pd["doors"])
    total = len(pd["doors"])
    located = {}
    openings: dict = {}
    for i, d in enumerate(pd["doors"]):
        located.setdefault(d["tag"] or f"swing {i + 1}", (d["sheet_id"], []))[1].append(d["at"])
        openings.setdefault(d["tag"] or f"swing {i + 1}", []).append(d.get("opening_norm"))
    for g in grouped["groups"]:
        g["located"] = g["count"]
        g["unlocated"] = []
        g["tag_sheets"] = sorted({located[m][0] for m in g["marks"] if m in located})
    out["status"] = "from_plans" if total else "nothing_found"
    out["doors"] = {**grouped, "scheduled": 0, "from_plans": total, "located": total, "unlocated": [], "rows": 0,
                    "sheets": pd["sheets"], "untagged_swings": len(pd["untagged"]), "skipped_sheets": pd["skipped"]}
    if total:
        needs.append({"kind": "door_types_not_scheduled",
                      "why": (f"no door schedule rows (absent or blank): {total} door(s) counted from the swings drawn on "
                              f"{', '.join(pd['sheets'])}, sized by leaf width. Carried option A: the type, frame and "
                              "hardware per door are not given; price them as the project's standard door until a schedule "
                              "is issued (Decision)")})
    if pd["untagged"]:
        needs.append({"kind": "untagged_swings", "count": len(pd["untagged"]),
                      "why": (f"{len(pd['untagged'])} swing(s) carry no door tag on a plan that tags its doors: toilet "
                              "partition stalls, cabinets or gates, not counted as doors")})
    # the hardware sets the documents print still stand without a readable door schedule (a hotel's A8.01: the schedule
    # is a scanned image, its 28 hardware sets are text)
    if not doors_only:
        _hardware_and_install(project_dir, [], [], numbers, out, needs)
    # windows: the window schedule's types when it has rows, else window/storefront tags, else the glass in the walls
    if doors_only:
        types = []
    elif wrows:
        types = group_windows(wrows)
        for t in types:
            t.update(tags=0, tag_sheet=None, located_at=[], count=t["qty"] or 0,
                     counted_from="schedule QTY" if t["qty"] else "nothing found")
    else:
        types = _windows_without_schedule(project_dir, pd["sheets"] or prefer, needs, lines_for=lines_for, glass_for=glass_for)
    out["windows"] = {"types": types, "scheduled_types": len(types), "total": sum(t["count"] for t in types),
                      "sheets": pd["sheets"]}
    out["_located"] = {"doors": located,
                       "windows": {t["mark"]: (t["tag_sheet"], t["located_at"]) for t in types if t.get("located_at")},
                       "openings": {k: v for k, v in openings.items() if any(v)}}
    return out


def compact(result: dict) -> dict:
    """The reply the model/person reads: no coordinates, groups and totals with their citations."""
    r = {k: v for k, v in result.items() if k != "_located"}
    if "windows" in r:
        r["windows"] = {**r["windows"], "types": [{k: v for k, v in t.items() if k != "located_at"} for t in r["windows"]["types"]]}
    return r


MODEL_MARKS = 24       # door marks shown per group / install item in the model's view; the rest are counted


def model_view(reply: dict, limit: int) -> str | None:
    """The doors & windows reply as the model reads it when the whole of it is over its allowance (a multifamily set:
    43k characters, 16k of them shape ids): every count, type, hardware set and item, install item and needs_you kind
    kept; long mark lists cut to their first MODEL_MARKS with the rest counted, refs to the first three, shape ids to their
    count. None when even that does not fit (the generic view takes over)."""
    import json

    def cut(xs, n=MODEL_MARKS):
        xs = list(xs or [])
        return xs[:n] + ([f"... {len(xs) - n} more"] if len(xs) > n else [])
    v = {k: reply[k] for k in ("status", "proposed_count", "conditions_created", "next") if k in reply}
    v["shapes_placed"] = len(reply.get("shape_ids") or [])
    d = reply.get("doors") or {}
    v["doors"] = {**{k: d[k] for k in ("scheduled", "located", "rows", "frames", "hardware_sets", "drawn_not_scheduled")
                     if k in d},
                  "unlocated": cut(d.get("unlocated")), "existing": cut(d.get("existing")),
                  "groups": [{**{k: g[k] for k in g if k not in ("marks", "refs", "unlocated", "tag_sheets")},
                              "marks": cut(g.get("marks")), "refs": cut(g.get("refs"), 3),
                              "unlocated": cut(g.get("unlocated"))} for g in d.get("groups") or []]}
    if "hardware" in reply:
        v["hardware"] = {**reply["hardware"], "doors_without_set": cut(reply["hardware"].get("doors_without_set"))}
    if "install_items" in reply:
        v["install_items"] = [{**i, **({"marks": cut(i["marks"])} if "marks" in i else {})} for i in reply["install_items"]]
    if "trades" in reply:
        v["trades"] = reply["trades"]
    w = reply.get("windows") or {}
    v["windows"] = {**{k: w[k] for k in w if k != "types"}, "types": [{k: t[k] for k in t if k != "located_at"}
                                                                       for t in w.get("types") or []]}
    needs = reply.get("needs_you") or []
    kinds = Counter(n.get("kind") for n in needs)
    shown, per = [], Counter()
    for n in needs:
        per[n.get("kind")] += 1
        if per[n.get("kind")] <= 6:
            shown.append({k: n[k] for k in n if k != "at"})
    v["needs_you"] = shown
    v["needs_you_by_kind"] = dict(kinds)
    text = json.dumps(v, separators=(",", ":"), default=str)
    return text if len(text) <= limit else None


# ── finished analyses, kept on disk ──────────────────────────────────────────
# analyze() reads every plan sheet's tags and door swings: about a minute on the demo set (2026-10-25), paid again by every
# call and every copy of the project (the demo's visitors). The result is kept under the project's index folder, keyed by
# the source files, the sheet numbers, the scales and the sheet asked for.
def located_swing_boxes(project_dir, sheet: str, located: dict, pair_marks: set | None = None) -> dict:
    """Exact visual-frame [x0, y0, x1, y1] bounding boxes for located door marks from the sheet's vector swing arcs.
    Abutting twin arcs (double doors like D200 / E112) are merged into ONE combined bounding box spanning both leaves
    together so double-door overlays always enclose the entire pair."""
    import pdfdoc
    import sheet_image
    if not located or not sheet:
        return {}
    fname, page_no = sheet_image._parse_key(sheet)
    path = Path(project_dir) / "source" / Path(fname).name
    if not path.is_file():
        return {}
    try:
        with pdfdoc.open_pdf(path) as doc:
            pg = doc[page_no]
            W, H = float(pg.rect.width or 0), float(pg.rect.height or 0)
            if W <= 0 or H <= 0:
                return {}
            m = pg.rotation_matrix if pg.rotation else None
            arcs = []
            for dr in pg.get_drawings():
                if not any(it[0] == "c" for it in dr.get("items") or ()):
                    continue
                pts = []
                for it in dr["items"]:
                    for q in it[1:]:
                        if hasattr(q, "x"):
                            pt = q * m if m is not None else q
                            pts.append((pt.x / W, pt.y / H))
                if not pts:
                    continue
                xs = [q[0] for q in pts]
                ys = [q[1] for q in pts]
                x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
                bw, bh = x1 - x0, y1 - y0
                if 0.0035 <= bw <= 0.035 and 0.0035 <= bh <= 0.035 and 0.4 <= (bw * W) / max(bh * H, 1e-6) <= 2.5:
                    arcs.append([x0, y0, x1, y1])
    except Exception:   # noqa: BLE001 - vector read optional; fallback boxes still render
        return {}
    if not arcs:
        return {}
    # Deduplicate overlapping arcs painted twice (e.g. fill + stroke) before pairing
    dedup = []
    for a in arcs:
        if any(max(abs(a[k] - b[k]) for k in range(4)) < 0.0008 for b in dedup):
            continue
        dedup.append(a)
    used: set[int] = set()
    groups: list[tuple[list[float], bool]] = []
    for i, a in enumerate(dedup):
        if i in used:
            continue
        best_j, best_d = None, 1e9
        aw, ah = a[2] - a[0], a[3] - a[1]
        for j in range(i + 1, len(dedup)):
            if j in used:
                continue
            b = dedup[j]
            bw, bh = b[2] - b[0], b[3] - b[1]
            if abs(aw - bw) > 0.4 * max(aw, bw) or abs(ah - bh) > 0.4 * max(ah, bh):
                continue
            v_align = abs(a[0] - b[0]) <= 0.35 * max(aw, bw) and abs(a[2] - b[2]) <= 0.35 * max(aw, bw)
            v_touch = min(abs(a[3] - b[1]), abs(b[3] - a[1])) <= 0.25 * max(ah, bh)
            h_align = abs(a[1] - b[1]) <= 0.35 * max(ah, bh) and abs(a[3] - b[3]) <= 0.35 * max(ah, bh)
            h_touch = min(abs(a[2] - b[0]), abs(b[2] - a[0])) <= 0.25 * max(aw, bw)
            if (v_align and v_touch) or (h_align and h_touch):
                d = math.hypot((a[0] + a[2] - b[0] - b[2]) / 2, (a[1] + a[3] - b[1] - b[3]) / 2)
                if d < best_d:
                    best_d, best_j = d, j
        if best_j is not None:
            used.add(i)
            used.add(best_j)
            b = dedup[best_j]
            groups.append(([min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])], True))
        else:
            used.add(i)
            groups.append((a, False))
    pairs = pair_marks or set()
    out: dict[str, dict] = {}
    for mark, ats in located.items():
        if not ats or not isinstance(ats[0], (list, tuple)) or len(ats[0]) < 2:
            continue
        tx, ty = float(ats[0][0]), float(ats[0][1])
        want_pair = mark in pairs
        best = None
        best_score = 1e9
        for box, is_pair in groups:
            cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            d = math.hypot(cx - tx, cy - ty)
            if d > 0.025:
                continue
            # Prefer a combined twin-arc pair box when the schedule marks this door as a pair
            score = d * (0.65 if (want_pair and is_pair) else 1.0)
            if score < best_score:
                best_score = score
                best = (box, is_pair)
        if best is not None:
            out[mark] = {"bbox": [round(v, 6) for v in best[0]], "pair": best[1]}
    return out


RESULT_VERSION = "2026-12-07-existing-etr"   # renovation E/EX existing-to-remain doors and existing_rows details (was: 2026-12-03-grid-bubbles)


def result_key(project_dir, numbers: dict, sheet: str, scales: dict) -> str:
    import hashlib
    import json as _json
    from pathlib import Path as _Path
    files = sorted((p.name, p.stat().st_size) for p in (_Path(project_dir) / "source").glob("*.pdf"))
    from project_record import doors_placed, door_suite
    review = door_suite.read_answers(project_dir)
    model = [doors_placed.SUITE_VERSION, doors_placed.published(project_dir)] if doors_placed.enabled() else None
    payload = [RESULT_VERSION, files, sorted((numbers or {}).items()), sheet or "",
               sorted((k, v) for k, v in (scales or {}).items() if k)]
    if review or model:
        payload.append({"review": review, "model": model})
    blob = _json.dumps(payload, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


def stored_result(project_dir, key: str) -> dict | None:
    import json as _json
    from pathlib import Path as _Path
    try:
        data = _json.loads((_Path(project_dir) / "index" / "doors_windows" / f"result-{key}.json").read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("status") else None


def store_result(project_dir, key: str, result: dict) -> None:
    import json as _json
    import os
    from pathlib import Path as _Path
    path = _Path(project_dir) / "index" / "doors_windows" / f"result-{key}.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(_json.dumps(result, default=str))
        durable.replace(tmp, path)
    except (OSError, TypeError, ValueError):
        pass


def _used_sheets(result: dict) -> set:
    """The sheets a result located its tags on: the only sheets whose scale it measured with."""
    used = set()
    for group in ((result or {}).get("_located") or {}).values():
        for where in (group or {}).values():
            if isinstance(where, (list, tuple)) and where and isinstance(where[0], str):
                used.add(where[0])
    return used


def note_scales(project_dir, numbers: dict, sheet: str, key: str, result: dict, scales: dict) -> None:
    """Remember which kept result answers this set whatever the scale of a sheet it did not measure on."""
    import json as _json
    from pathlib import Path as _Path
    base = result_key(project_dir, numbers, sheet, {})
    note = {"key": key, "scales": {s: (scales or {}).get(s) for s in sorted(_used_sheets(result))}}
    try:
        path = _Path(project_dir) / "index" / "doors_windows" / f"base-{base}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_json.dumps(note))
    except OSError:
        pass


def stored_for_scales(project_dir, numbers: dict, sheet: str, scales: dict) -> dict | None:
    """The kept result for these sources and sheet numbers when the sheets it measured on still have the scales it
    used. A visitor's canvas setting a scale on another sheet changed the whole key and re-ran the takeoff from scratch
    (benchmark 2026-10-26: 94-110 s for "how many windows of each type?")."""
    import json as _json
    from pathlib import Path as _Path
    base = result_key(project_dir, numbers, sheet, {})
    try:
        note = _json.loads((_Path(project_dir) / "index" / "doors_windows" / f"base-{base}.json").read_text())
    except (OSError, ValueError):
        return _unnoted_for_scales(project_dir, numbers, sheet, scales)
    if any((scales or {}).get(s) != upp for s, upp in (note.get("scales") or {}).items()):
        return None
    return stored_result(project_dir, note.get("key") or "")


UNNOTED_RESULTS = 8
UNNOTED_EXTRA_SHEETS = 4


def _unnoted_for_scales(project_dir, numbers: dict, sheet: str, scales: dict) -> dict | None:
    """A kept result with no scale note yet (kept before the notes existed, as a sandbox template's warmed result was):
    it answers when its key is these scales less some sheets it never measured on. Held-out set 15 (2026-10-26): a scale
    set on A531 earlier in the chat, then "what's door type F and how many" re-ran the takeoff for 65 s beside the kept
    result. The match is exact (the key is recomputed); the note is written on a match, so the search runs once."""
    from itertools import combinations
    from pathlib import Path as _Path
    folder = _Path(project_dir) / "index" / "doors_windows"
    scaled = {k: v for k, v in (scales or {}).items() if k and v}
    for path in sorted(folder.glob("result-*.json"))[:UNNOTED_RESULTS]:
        key = path.stem.removeprefix("result-")
        kept = stored_result(project_dir, key)
        if kept is None:
            continue
        used = _used_sheets(kept)
        extra = sorted(k for k in scaled if k not in used)
        if len(extra) > UNNOTED_EXTRA_SHEETS:
            continue
        for n in range(len(extra) + 1):
            for dropped in combinations(extra, n):
                # with and without the canvas's unscaled sheets (an opened sheet is listed with no scale)
                for base_scales in (scales or {}, scaled):
                    trial = {k: v for k, v in base_scales.items() if k not in dropped}
                    if result_key(project_dir, numbers, sheet, trial) == key:
                        note_scales(project_dir, numbers, sheet, key, kept, scales)
                        return kept
    return None


SWING_R_MIN, SWING_R_MAX = 0.003, 0.06   # a leaf's radius as a share of the page diagonal (a 2'-0" closet to a 4'-0" leaf at 1/8")
SWING_CHORDS = 3                           # chords on one circle around the hinge that make a flattened arc
SWING_ROUND = 0.08                         # an arc's two ends lie at the same radius from the hinge, within this share


def swing_boxes(project_dir, sheet: str, ats: list) -> list:
    """The box each plan door's swing covers, measured from the arc drawn around its hinge: [x0, y0, x1, y1] page
    fractions (visual frame), one per ``at`` (the hinge as the swing reader placed it), None where no arc is drawn there.
    The canvas shades this box as the door, so the swing itself is what lights up, not a marker on its hinge
    (owner, 2026-12-02). Free: vector linework only."""
    import pdfdoc
    import sheet_image
    fname, page_no = sheet_image._parse_key(sheet)
    arcs = []
    try:
        with pdfdoc.open_pdf(Path(project_dir) / "source" / Path(fname).name) as doc:
            page = doc[page_no]
            W, H = page.rect.width, page.rect.height
            m = page.rotation_matrix if page.rotation else None
            for dr in page.get_drawings(styles=False):
                for it in dr.get("items") or ():
                    if it[0] == "c" and len(it) >= 5:
                        ps = [pdfdoc.Point(q.x, q.y) * m if m is not None else q for q in it[1:5]]
                        mid = (0.125 * ps[0].x + 0.375 * ps[1].x + 0.375 * ps[2].x + 0.125 * ps[3].x,
                               0.125 * ps[0].y + 0.375 * ps[1].y + 0.375 * ps[2].y + 0.125 * ps[3].y)
                        arcs.append(("c", (ps[0].x, ps[0].y), mid, (ps[3].x, ps[3].y)))
                    elif it[0] == "l" and len(it) >= 3:
                        # CAD exports often flatten an arc into short chords: each is a piece of the swing when both
                        # its ends sit on the leaf's circle and it is short against the radius
                        a, b = (pdfdoc.Point(q.x, q.y) * m if m is not None else q for q in it[1:3])
                        arcs.append(("l", (a.x, a.y), ((a.x + b.x) / 2, (a.y + b.y) / 2), (b.x, b.y)))
    except Exception:   # noqa: BLE001 - no linework read: the doors keep their points
        return [None] * len(ats)
    diag = math.hypot(W, H) or 1.0
    out = []
    for at in ats:
        hx, hy = at[0] * W, at[1] * H
        best = []
        for kind, a, mid, b in arcs:
            r1, r2, rm = (math.hypot(q[0] - hx, q[1] - hy) for q in (a, b, mid))
            r = max(r1, r2)
            if not (SWING_R_MIN * diag <= r <= SWING_R_MAX * diag) or abs(r1 - r2) > SWING_ROUND * r or abs(rm - r) > SWING_ROUND * r:
                continue
            if kind == "l" and math.hypot(b[0] - a[0], b[1] - a[1]) > 0.6 * r:
                continue
            best.append((r, kind, (a, mid, b)))
        # the swing is the nearest radius drawn as a curve, or as at least SWING_CHORDS chords (one stray line on the
        # circle is not an arc)
        radii = sorted({round(r, 3) for r, _, _ in best})
        pts = None
        for r0 in radii:
            near = [(k, seg) for r, k, seg in best if abs(r - r0) <= SWING_ROUND * r0]
            if any(k == "c" for k, _ in near) or len(near) >= SWING_CHORDS:
                pts = [(hx, hy)] + [q for _, seg in near for q in seg]
                break
        if not pts:
            out.append(None)
            continue
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        box = [min(xs) / W, min(ys) / H, max(xs) / W, max(ys) / H]
        out.append([round(max(0.0, min(1.0, v)), 5) for v in box] if box[2] > box[0] and box[3] > box[1] else None)
    return out


# ── the Schedules panel's plan counts (schedule-reconciliation) ──────────────────────────────────────────────────────

_WINDOW_TITLE = re.compile(r"\b(WINDOWS?|GLAZING|STOREFRONTS?)\b", re.I)
TAG_BOX = 0.006         # half the side of the box drawn round a located tag for the panel (page fraction)


def _latest_kept(project_dir) -> dict | None:
    """The newest kept doors & windows result that located tags (index/doors_windows/result-*.json)."""
    import json as _json
    folder = Path(project_dir) / "index" / "doors_windows"
    try:
        paths = sorted(folder.glob("result-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return None
    for path in paths:
        try:
            data = _json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and (data.get("_located") or {}).get("doors") is not None:
            return data
    return None


TAGS_VERSION = "2026-12-14-schedule-tags"


def located_tags(project_dir, numbers: dict) -> dict | None:
    """The door and window schedules' mark tags located on the plan sheets, without the rest of the takeoff (no swings,
    hands, hardware or windows from glass): {"schedules", "_located": {"doors", "windows"}}, kept per sources, sheet
    numbers and schedule marks under index/doors_windows/tags-<key>.json. The tags are the marks drawn inside the door
    ovals and window diamonds (door_tags classes each hit by the outline round it), read off the sheets' text layer:
    free, no model.
    None when the plans have no door or window schedule rows."""
    import hashlib
    import json as _json
    project_dir = Path(project_dir)
    graph = _schedule_graph(project_dir)
    drows, dsched = wo.schedule_rows(graph, "door")
    drows, _unreadable = _door_rows(drows)
    wrows, wsched = wo.schedule_rows(graph, "window")
    if not drows and not wrows:
        return None
    dmarks = list(dict.fromkeys(r["mark"] for r in drows))
    wmarks = list(dict.fromkeys(r["mark"] for r in wrows))
    # kept per sources, sheet numbers and the schedules' marks: a re-read schedule is located afresh
    files = sorted((p.name, p.stat().st_size) for p in (project_dir / "source").glob("*.pdf"))
    key = hashlib.sha256(_json.dumps([TAGS_VERSION, files, sorted((numbers or {}).items()), dmarks, wmarks,
                                      [(s.get("sheet"), s.get("title")) for s in dsched + wsched]], default=str).encode()).hexdigest()[:32]
    path = project_dir / "index" / "doors_windows" / f"tags-{key}.json"
    try:
        data = _json.loads(path.read_text())
        if isinstance(data, dict) and "_located" in data:
            return data
    except (OSError, ValueError):
        pass
    doors, wins = _locate_both(project_dir, graph, dmarks, Counter(r["mark"] for r in drows), wmarks,
                               {m: UNCAPPED for m in wmarks}, numbers or {}, [])
    out = {"status": "tags", "schedules": dsched + wsched,
           "_located": {"doors": doors["located"], "windows": wins["located"]}}
    store = path.with_suffix(".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        store.write_text(_json.dumps(out, default=str))
        durable.replace(store, path)
    except (OSError, TypeError, ValueError):
        pass
    return out


def _tag_tables(summary: dict) -> bool:
    """A door or window schedule in the reconciliation with a row the index saw no tag of."""
    return any(_DOOR_OR_WINDOW_TITLE.search(str(t.get("title") or "")) and any(not r.get("plan") for r in (t.get("rows") or {}).values())
               for t in (summary or {}).get("tables") or [])


_DOOR_OR_WINDOW_TITLE = re.compile(r"\b(DOORS?|WINDOWS?|GLAZING|STOREFRONTS?|OPENINGS?)\b", re.I)


def fill_reconciliation(project_dir, summary: dict, numbers: dict | None = None) -> dict:
    """The door and window schedule rows the plan index saw no tag of, counted where the doors & windows takeoff located
    their tags (its kept result): the Schedules panel and the takeoff read one count. Live 2026-12-03, Porterville ADU
    A3-101: the index links a bare number ("1".."8", printed by both schedules) to no row, so every DOOR and WINDOW
    SCHEDULE row said "Not found on plans" while the takeoff had circled each tag. A row the index did see, or one the
    takeoff did not locate, is left as the index read it.

    With no takeoff kept, the schedules' tags are located on the plans here (located_tags, given ``numbers``): live
    2026-12-14, the same sheet before any takeoff ran still said "Not found on plans" for every door and window row,
    though the floor plan draws doors 1-8 in ovals and windows 1-8 in diamonds."""
    if not summary or not summary.get("tables"):
        return summary
    kept = _latest_kept(project_dir)
    if not kept and numbers is not None and _tag_tables(summary):
        try:
            kept = located_tags(project_dir, numbers)
        except Exception:   # noqa: BLE001 - the index's observations stand
            kept = None
    if not kept:
        return summary
    norm = lambda s: str(s or "").removesuffix("#1")  # noqa: E731
    ours = {(norm(s.get("sheet")), str(s.get("title") or "").upper().strip()) for s in kept.get("schedules") or []}
    located = kept.get("_located") or {}
    for table in summary["tables"]:
        title = str(table.get("title") or "").upper().strip()
        if (norm(table.get("sheet")), title) not in ours:
            continue
        found = located.get("windows" if _WINDOW_TITLE.search(title) else "doors") or {}
        for key, row in (table.get("rows") or {}).items():
            where = found.get(key) or found.get(str(key).strip())
            if row.get("plan") or not (isinstance(where, (list, tuple)) and len(where) == 2 and where[1]):
                continue
            sheet, ats = where[0], [a for a in where[1] if isinstance(a, (list, tuple)) and len(a) == 2]
            if not ats:
                continue
            row.update({"plan": len(ats), "by_sheet": {sheet: len(ats)},
                        "boxes": [[sheet, [round(x - TAG_BOX, 6), round(y - TAG_BOX, 6), round(x + TAG_BOX, 6),
                                           round(y + TAG_BOX, 6)]] for x, y in ats],
                        "recognition": sorted({*(row.get("recognition") or []), "doors_windows_takeoff"})})
    return summary


# ── which source found each door, and whether the paid door model ran (bug #25, 2026-12-03) ──────────────────────────
# A live reply called the takeoff's DR-CHECK finds "the door detector" with no word of where the other doors came from, or
# of whether the Kentucky AI door model ran at all. The receipt names both.
DOOR_SOURCES = ("schedule tag", "drawn door reader", "Kentucky AI door model")


def door_sources(shapes: list) -> dict:
    """Count markers per source: a door-model find (sweep method door_model:*), a door read off its drawn swing (label
    "drawn n" / "swing n"), else a schedule tag on the plan."""
    out = {k: 0 for k in DOOR_SOURCES}
    for sh in shapes or []:
        method = str((sh.get("sweep") or {}).get("method") or "")
        label = str(sh.get("label") or "")
        if method.startswith("door_model"):
            out["Kentucky AI door model"] += 1
        elif re.match(r"^(?:drawn|swing) \d+$", label):
            out["drawn door reader"] += 1
        else:
            out["schedule tag"] += 1
    return out


def door_model_line(door_model: dict) -> str:
    """One plain sentence: the Kentucky AI door model ran (on which sheets, how many new doors) or did not, and why."""
    dm = door_model or {}
    if dm.get("ran"):
        sheets = [x for x in dm.get("sheets") or [] if isinstance(x, dict)]
        bad = [x for x in sheets if x.get("status") not in (None, "ok")]
        ok = [x for x in sheets if x.get("status") in (None, "ok")]
        if not ok:
            why = "; ".join(f"{x.get('sheet_id')}: {x.get('why') or x.get('status')}" for x in bad) or "no sheet read"
            return f"The Kentucky AI door model did not run ({why})."
        line = (f"The Kentucky AI door model ran on {', '.join(str(x.get('sheet_id')) for x in ok)}: "
                f"{int(dm.get('found') or 0)} door(s) the plan read did not have")
        if bad:
            line += "; not on " + ", ".join(f"{x.get('sheet_id')} ({x.get('why') or x.get('status')})" for x in bad)
        return line + "."
    why = str(dm.get("note") or "").strip().rstrip(".")
    if dm.get("needs_ok"):
        why = "its cost was not approved for this turn"
    return f"The Kentucky AI door model did not run ({why or 'not available on this account'})."
