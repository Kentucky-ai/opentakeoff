"""Base minus doors (coordinator decision, flooring trade check 2026-11-21): the door openings of a room come off the
base run that traces the room's perimeter, by the door's width, with every deduction cited and nothing guessed.

A base run is a room's perimeter when it closes on itself (its ends meet). Its room is the record's room whose tag
on the same sheet sits inside the loop. The room's doors are, in order of trust:
  1. doors placed on the same sheet within the room (the record's door_placed whose span lies on or inside the loop);
  2. otherwise the door schedule's room / from / to column naming the room;
  3. otherwise the same door placed on another sheet AT THE SAME ROOM (its located_in room), never by position.
A door's width is its door schedule row's (by mark); a door with no mark or no sized row deducts the record's own
drawn width. A pair deducts its frame's total opening, once per side that bounds a based room (each room's loop takes
it once). Nothing comes off more than the run. A loop whose room has no door found deducts nothing and says why; an open
run is not a perimeter; a run a person deducted by hand (openings_by "hand") is never touched.

Pure: shapes, conditions, the record and the schedule rows in; one result per base run out. The canvas writes the
results onto the runs (origin.derived.openings_lf, as derive_base does), and lib/shapeMetrics re-subtracts them."""
from __future__ import annotations

import math
import re

from shapely.geometry import Point, Polygon

CLOSE_FT = 1.0      # a run whose ends meet within a foot closes on itself: a room's perimeter
NEAR_FT = 1.0       # a door whose span sits within a foot of the loop opens into the room (half a partition)
_PAIR = re.compile(r"\b(DOUBLE|PAIR|BI-?PARTING)\b", re.I)


def _norm_room(text) -> str:
    return re.sub(r"[^0-9A-Z]", "", str(text or "").upper())


def _center(box) -> tuple[float, float] | None:
    try:
        x0, y0, x1, y1 = (float(v) for v in box)
    except (TypeError, ValueError):
        return None
    return (x0 + x1) / 2, (y0 + y1) / 2


def _rooms_on(record: dict, sheet: str) -> list[tuple[str, str, tuple[float, float]]]:
    """[(room number, label, tag centre in page fractions)] of the record's rooms tagged on ``sheet``."""
    out = []
    for e in (record.get("entities") or {}).values():
        if e.get("kind") != "room":
            continue
        number = str((e.get("facts") or {}).get("number") or e.get("key") or "")
        for s in e.get("sources") or []:
            if s.get("sheet_id") == sheet and s.get("via") in ("drawn_tag", "graph_room_record"):
                c = _center(s.get("bbox_norm"))
                if c:
                    out.append((number, e.get("label") or number, c))
                    break
    return out


def _located_in(record: dict) -> dict:
    out: dict = {}
    ents = record.get("entities") or {}
    for lk in (record.get("links") or {}).values():
        if lk.get("rel") == "located_in" and str(lk.get("to", "")).startswith("room:") and lk.get("to") in ents:
            out.setdefault(lk["from"], []).append(_norm_room((ents[lk["to"]].get("facts") or {}).get("number") or ents[lk["to"]].get("key")))
    return out


def _door_width(door: dict, row: dict | None) -> tuple[float | None, str]:
    """(opening width in feet, its source): the schedule row's width by mark, else the record's drawn width. A pair
    takes its frame's total opening."""
    f = door.get("facts") or {}
    h = f.get("header") or {}
    pair = f.get("kind") == "pair" or bool(_PAIR.search(" ".join(str(v) for v in ((row or {}).get("cells") or {}).values())))
    drawn_in = h.get("nominal_width_in") or h.get("schedule_width_in") or sum(
        float(x.get("width_in") or 0) for x in f.get("leaves") or [] if isinstance(x, dict)) or None
    if row and row.get("w_ft"):
        w = float(row["w_ft"])
        panel = any("PANEL" in k.upper() and "WIDTH" in k.upper() for k in (row.get("cells") or {}))
        if pair and panel:
            # a pair's schedule states each panel: the frame's opening is both, or the drawn total when the plan has it
            w = float(drawn_in) / 12 if drawn_in and float(drawn_in) / 12 > w * 1.5 else 2 * w
        return round(w, 3), row.get("ref") or f"door schedule row {row.get('mark')}"
    if drawn_in:
        return round(float(drawn_in) / 12, 3), "the plan's drawn door"
    return None, ""


def _schedule_rows_for(rows: list[dict], room: str) -> list[dict]:
    key = _norm_room(room)
    out = []
    for r in rows:
        cells = r.get("cells") or {}
        names = [r.get("location")] + [v for k, v in cells.items() if re.search(r"\b(ROOM|FROM|TO)\b", str(k), re.I)]
        if key and any(_norm_room(n) == key for n in names if n):
            out.append(r)
    return out


def _run_feet(verts, fx: float, fy: float) -> list[tuple[float, float]]:
    return [(float(p[0]) * fx, float(p[1]) * fy) for p in verts or [] if isinstance(p, (list, tuple)) and len(p) >= 2]


def deductions(shapes: list[dict], conditions: list[dict], record: dict, schedule_rows: list[dict],
               sheet_ft: dict, condition_id: str = "") -> list[dict]:
    """One result per base run (a linear shape of a base condition, or only ``condition_id``'s):
    {shape_id, sheet_id, room, doors: [{mark, width_ft, source, how}], openings_lf, note, deducted}.
    ``sheet_ft`` is {sheet_id: (feet per page width, feet per page height)}; a sheet without it cannot be measured."""
    base = {c.get("id") for c in conditions or [] if str(c.get("flooring_type") or c.get("run_type") or "").lower() == "base"
            and (not condition_id or c.get("id") == condition_id)}
    by_mark = {str(r.get("mark") or "").upper(): r for r in schedule_rows or [] if r.get("mark")}
    placed = [e for e in (record.get("entities") or {}).values() if e.get("kind") == "door_placed"]
    rooms_of = _located_in(record)
    out = []
    for s in shapes or []:
        if s.get("condition_id") not in base or s.get("measure_role") != "linear":
            continue
        derived = (s.get("origin") or {}).get("derived") or {}
        res = {"shape_id": s.get("id"), "sheet_id": s.get("sheet_id"), "room": "", "doors": [], "openings_lf": 0.0,
               "deducted": False, "note": ""}
        out.append(res)
        if derived.get("openings_by") == "hand":
            res["note"] = "deducted by hand: kept as you set it"
            continue
        ft = sheet_ft.get(s.get("sheet_id"))
        pts = _run_feet(s.get("verts_norm"), *ft) if ft else []
        if not ft:
            res["note"] = "the sheet has no scale: not deducted"
            continue
        if len(pts) < 4 or math.dist(pts[0], pts[-1]) > CLOSE_FT:
            res["note"] = "an open run, not a room's perimeter: not deducted (deduct a doorway by hand)"
            continue
        loop = Polygon(pts).buffer(0)
        length = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
        inside = [(n, label) for n, label, c in _rooms_on(record, s.get("sheet_id"))
                  if loop.contains(Point(c[0] * ft[0], c[1] * ft[1]))]
        if len(inside) != 1:
            res["note"] = ("no room tag inside this run: not deducted" if not inside else
                           f"{len(inside)} room tags inside this run ({', '.join(l for _, l in inside[:3])}): not deducted")
            continue
        number, label = inside[0]
        res["room"] = label
        doors = []
        # 1. placed on this sheet, in the room: the span on (or inside) the loop
        for d in placed:
            f = d.get("facts") or {}
            if f.get("sheet") != s.get("sheet_id"):
                continue
            span = (f.get("header") or {}).get("span_norm")
            mid = ((span[0][0] + span[1][0]) / 2, (span[0][1] + span[1][1]) / 2) if span and len(span) == 2 else _center(f.get("box_norm"))
            if not mid or loop.exterior.distance(Point(mid[0] * ft[0], mid[1] * ft[1])) > NEAR_FT \
                    and not loop.contains(Point(mid[0] * ft[0], mid[1] * ft[1])):
                continue
            mark = str(f.get("mark") or "").upper()
            w, src = _door_width(d, by_mark.get(mark))
            if w:
                doors.append({"mark": mark or "door (no mark)", "width_ft": w, "source": src, "how": "placed in the room"})
        # 2. the schedule's room column
        if not doors:
            for r in _schedule_rows_for(schedule_rows or [], number):
                if r.get("w_ft"):
                    w, src = _door_width({"facts": {}}, r)
                    doors.append({"mark": str(r.get("mark")), "width_ft": w, "source": src, "how": "the schedule names the room"})
        # 3. the same door placed on another sheet at this room (by room number, never by position)
        if not doors:
            key = _norm_room(number)
            for d in placed:
                f = d.get("facts") or {}
                if f.get("sheet") == s.get("sheet_id") or key not in rooms_of.get(d.get("id"), []):
                    continue
                mark = str(f.get("mark") or "").upper()
                w, src = _door_width(d, by_mark.get(mark))
                if w:
                    doors.append({"mark": mark or "door (no mark)", "width_ft": w, "source": src,
                                  "how": f"placed at {label} on {f.get('sheet')}"})
        if not doors:
            listed = _schedule_rows_for(schedule_rows or [], number)
            res["note"] = (f"{len(listed)} door{'s' if len(listed) != 1 else ''} in {label} per the schedule "
                           f"{'are' if len(listed) != 1 else 'is'} not placed on this sheet: not deducted" if listed else
                           f"no door is placed in {label} on this sheet and no schedule row names the room: not deducted "
                           "(deduct a doorway by hand)")
            continue
        total = sum(d["width_ft"] for d in doors)
        res["doors"] = doors
        res["openings_lf"] = round(min(total, length), 2)
        res["deducted"] = True
        if total > length:
            res["note"] = f"the doors ({total:.2f} LF) are longer than the run: the run's {length:.2f} LF comes off, no more"
    return out
