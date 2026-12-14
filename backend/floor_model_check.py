"""Room check: the floor model's rooms against the drawing index, before the assistant sees them.

Deterministic and free (no model call). For every room the floor model returns on a sheet it reads two things the plan
index already knows about that sheet:
  - the ROOM TAGS drawn on the plan (graph["rooms"]: tag, name, box), skipping tags that sit inside a schedule table
    (those are schedule rows, not rooms on the plan);
  - the TABLES / SCHEDULES drawn on the sheet (graph["tables"][...]["region"]).
and labels the room:
  room        exactly one room tag inside: a real room, with its number and name
  merged      two or more room tags inside: rooms joined at open doorways (sometimes one room with a tagged
              sub-space, e.g. a toilet inside a break room: the walls between the tags decide)
  not_a_room  at least half of it lies on a schedule / table region
  untagged    no room tag inside: may be real floor without a tag (closet, alcove) or a fragment; look before proposing
Everything is in the floor model's visual_norm frame (0..1 of the page as shown), the same frame as the index boxes.
Returns None when the sheet has no index yet, so the caller keeps its old behaviour."""
from __future__ import annotations

import functools
import os
import re
from pathlib import Path

TABLE_SHARE = 0.5      # a room this much on a table region is the table, not floor
# A "reference" table (the reader's catch-all) counts only when its title names a schedule-like panel.
SCHEDULE_TITLE = re.compile(r"\b(SCHEDULES?|LEGENDS?|KEYS?|SPECIFICATIONS?|NOTES?|ABBREVIATIONS?)\b", re.I)
NOTE_TITLE = re.compile(r"^\s*(REFER|SEE|PROVIDE|VERIFY|COORDINATE|CONTRACTOR)\b", re.I)
# A matrix schedule checks a column per material and gives the code in its own column (Sierra A8.1: FLOOR "■" under
# VCT/LVT, "131 / 132" under FINISH NO.). A cell of marks only is the check, never the finish code.
MARK_ONLY = re.compile(r"^[\s■□▪▫◼◻◾●○•✓✔✗✘√*xX]+$")


def surface_text(cells: dict, surface: str) -> str:
    """The first FLOOR / BASE cell (in column order) that says more than a check mark, '' when none does."""
    for column, text in cells.items():
        if text and str(column).strip().upper().startswith(surface) and not MARK_ONLY.match(text):
            return text
    return ""


def _box(b) -> tuple[float, float, float, float] | None:
    try:
        x0, y0, x1, y1 = (float(v) for v in b)
    except (TypeError, ValueError):
        return None
    if not (x1 > x0 and y1 > y0) or min(x0, y0) < -0.25 or max(x1, y1) > 1.25:
        return None
    # A table read as running off the page edge is still that table (live 2026-10-18, Set G P001: the plumbing
    # fixture schedule's region ended at y 1.059, was dropped, and trade_takeoff counted its mark column as 9 fixtures).
    return max(0.0, x0), max(0.0, y0), min(1.0, x1), min(1.0, y1)


TEXT_TAG_NUMBER = re.compile(r"^[A-Z]?\d{2,3}[A-Z]?$")   # 101, 101A, A217, B12; four digits are dimensions
AREA_UNITS = {"SF", "S.F", "SQFT", "SQ", "SY", "LF", "NSF", "GSF"}
TEXT_TAG_REPEAT = 0.03                                 # the same number printed twice this far apart is no room number


def text_room_tags(source_dir: Path, sheet_id: str, tables) -> list:
    """Room-number-like words of the page's own text layer, as sheet_index tags ({tag, name, x, y}, page fractions): the
    fallback when the plan index holds no room tags for the sheet. Words on a table / schedule region are left out, and
    a number printed in two places far apart (a door tag series, a detail number) is left out too."""
    from shapely.geometry import Point
    try:
        words = native_words(source_dir, sheet_id)
    except Exception:   # noqa: BLE001 - no text layer, no tags
        return []
    spots: dict = {}
    boxes = [(str(w.get("text") or "").strip().upper(), w.get("bbox") or []) for w in words]
    units = [b for t, b in boxes if len(b) == 4 and t.rstrip(".") in AREA_UNITS]
    for w in words:
        text = str(w.get("text") or "").strip()
        b = w.get("bbox") or []
        if len(b) != 4 or not TEXT_TAG_NUMBER.match(text):
            continue
        x, y = (float(b[0]) + float(b[2])) / 2, (float(b[1]) + float(b[3])) / 2
        if any(reg.contains(Point(x, y)) for _, reg in tables):
            continue
        h = max(1e-4, float(b[3]) - float(b[1]))
        if any(abs((float(u[1]) + float(u[3])) / 2 - y) < h and 0 <= float(u[0]) - float(b[2]) < 3 * h for u in units):
            continue                                            # "208 SF": an area label, not a room number
        spots.setdefault(text, []).append((round(x, 4), round(y, 4)))
    out = []
    for text, pts in spots.items():
        if any(abs(a[0] - b[0]) + abs(a[1] - b[1]) > TEXT_TAG_REPEAT for i, a in enumerate(pts) for b in pts[i + 1:]):
            continue
        x, y = pts[0]
        out.append({"tag": text, "name": "", "x": x, "y": y, "source": "text"})   # the check reads these; the tag-click pass does not
    return out


def sheet_index(project_dir: Path, sheet_id: str, graph: dict | None = None) -> tuple[list, list, dict] | None:
    """(room tags drawn on the plan, table regions on the sheet, room -> {floor, base} codes) from the plan index;
    None when the sheet has no index yet."""
    import kentucky_ai
    import plan_index
    from shapely.geometry import Point, box

    if graph is None:
        try:
            graph = plan_index.graph(project_dir)   # a caller scanning many sheets loads it once
        except kentucky_ai.PaidFeatureLocked:
            return None
    if not graph or not sheet_id:
        return None
    tables = []
    for t in graph.get("tables") or []:
        r = _box(t.get("region")) if t.get("sheet") == sheet_id else None
        if r:
            title = (t.get("title") or {}).get("text") if isinstance(t.get("title"), dict) else None
            if t.get("kind") == "reference" and not SCHEDULE_TITLE.search(title or ""):
                continue      # a callout/note cluster read as a table (live 2026-10-17, Office A100: "OPEN POSITION-",
                              # "BIKE RACKS-" spanning most of the plan made 11 real rooms "not_a_room" and hid their tags)
            if NOTE_TITLE.search(title or ""):
                continue      # a cross-reference sentence is no schedule's title (live 2026-10-19, Bank A-121: a "finish"
                              # table titled "REFER TO FINISH SCHEDULE." over the plan's lower half dropped the open area
                              # and its rooms as "on a schedule" and hid 13 of 18 room tags)
            tables.append((title or t.get("kind") or "schedule", box(*r)))
    tags, seen = [], set()
    for r in graph.get("rooms") or []:
        b = _box(r.get("bbox")) if r.get("sheet") == sheet_id else None
        if not b or not str(r.get("tag") or "").strip():
            continue
        x, y = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if any(reg.contains(Point(x, y)) for _, reg in tables):
            continue                                            # a schedule row, not a tag on the plan
        k = (str(r["tag"]), round(x, 3), round(y, 3))
        if k in seen:
            continue
        seen.add(k)
        tags.append({"tag": str(r["tag"]), "name": str(r.get("name") or ""), "x": round(x, 4), "y": round(y, 4)})

    if not tags:
        # No indexed room tags (a plan set with no finish schedule, or one the index did not read): the room numbers
        # printed on the plan are the tags. Without them every model room is "untagged", a proposal holding two rooms is
        # never "merged", and the wall-cell split never runs (Kamai AEC bench 2026-11-01: 115 of 196 lost rooms were two
        # or more rooms in one shape).
        tags = text_room_tags(project_dir / "source", sheet_id, tables)

    # Room -> finish codes from the indexed room-finish schedules (any sheet: a schedule rarely sits on the plan).
    schedule: dict = {}
    for t in graph.get("tables") or []:
        if t.get("kind") != "room-finish":
            continue
        for r in t.get("rows") or []:
            key = str(r.get("key") or "").strip().upper()
            if not key or key in schedule:
                continue
            cells = {column: str((cell or {}).get("text") or "").strip() if isinstance(cell, dict) else ""
                     for column, cell in (r.get("cells") or {}).items()}
            codes = {surface.lower(): text[:40] for surface in ("FLOOR", "BASE") if (text := surface_text(cells, surface))}
            if codes:
                name = next((v for k, v in cells.items() if str(k).strip().upper() in ("ROOM", "ROOM NAME", "NAME") and v
                             and not ROOM_NUMBER.match(v)), "")
                schedule[key] = {**codes, **({"name": name[:60]} if name else {})}
    return tags, tables, schedule


def _name_words(text: str) -> set[str]:
    return set(re.findall(r"[A-Z]{3,}", str(text or "").upper().replace("'", ""))) - {"ROOM", "THE", "AND"}


def names_agree(a: str, b: str) -> bool:
    """Two room names that could be the same room ("MEN'S" / "MEN'S TOILET", "CONF." / "CONFERENCE"): some word of one
    starts like a word of the other. Nothing to compare counts as agreeing."""
    wa, wb = _name_words(a), _name_words(b)
    if not wa or not wb:
        return True
    return any(x[:min(4, len(x), len(y))] == y[:min(4, len(x), len(y))] for x in wa for y in wb)


def schedule_name_conflicts(tags: list, schedule: dict) -> dict:
    """{room key: (plan name, schedule name)} for the plan's room tags whose schedule row names another room, when MOST
    named tags do: the plan and the schedule number the rooms differently (a revision). Live 2026-10-19, Sierra Trading
    Post A8.1: the plan's 108 ASM, 110 L.P. OFFICE and 111 MEN'S are the schedule's 108 MEN'S TOILET, 110 JANITOR'S CLOSET
    and 111 L.P. OFFICE; by number the 17,000 SF sales floor took the toilets' tile. One misread name never counts."""
    pairs = {}
    for t in tags:
        key = str(t.get("tag") or "").strip().upper()
        row = schedule.get(key) or {}
        if key and t.get("name") and row.get("name") and _name_words(t["name"]) and _name_words(row["name"]):
            pairs[key] = (str(t["name"]), str(row["name"]))
    off = {k: v for k, v in pairs.items() if not names_agree(*v)}
    return off if len(off) >= max(3, 0.5 * len(pairs)) else {}


REPEAT_APART = 0.02     # page fractions: one tag read twice where it is printed once stays one tag


def check(project_dir: Path, sheet_id: str, rows: list[dict]) -> dict | None:
    from shapely.geometry import Point, Polygon

    index = sheet_index(project_dir, sheet_id)
    if index is None:
        return None
    tags, tables, schedule = index
    # A number printed at two or more places is no room number: on USDA Mt Sterling A1.1 (live 2026-10-19) the index read
    # the room AREA labels ("OFFICE 120 SF" five times, "RESTROOM 155 SF" twice) as tags, and the open office area, which
    # holds two of them, came back "merged" and was withheld. Such tags still name a room; they never make one "merged".
    spots: dict = {}
    for t in tags:
        spots.setdefault(t["tag"].strip().upper(), []).append((t["x"], t["y"]))
    repeated = {k for k, pts in spots.items()
                if any(abs(a[0] - b[0]) + abs(a[1] - b[1]) > REPEAT_APART for i, a in enumerate(pts) for b in pts[i + 1:])}
    checks: dict = {}
    for row in rows:
        try:
            poly = Polygon(row["verts_norm"], row.get("holes_norm") or None).buffer(0)
        except (KeyError, TypeError, ValueError):
            continue
        if poly.is_empty or poly.area <= 0:
            continue
        inside = [t for t in tags if poly.contains(Point(t["x"], t["y"]))]
        on_table = next((title for title, reg in tables if poly.intersection(reg).area >= TABLE_SHARE * poly.area), None)
        if on_table:
            verdict, why = "not_a_room", f"lies on the {on_table} on this sheet; not floor"
        elif len(inside) == 1:
            verdict, why = "room", f"room {inside[0]['tag']}" + (f" {inside[0]['name']}" if inside[0]["name"] else "")
        elif len([t for t in inside if t["tag"].strip().upper() not in repeated]) == 1:
            one = next(t for t in inside if t["tag"].strip().upper() not in repeated)
            verdict, why = "room", f"room {one['tag']}" + (f" {one['name']}" if one["name"] else "")
            inside = [one]
        elif inside and len([t for t in inside if t["tag"].strip().upper() not in repeated]) == 0:
            verdict, why = "untagged", (f"holds only numbers printed elsewhere too ({', '.join(t['tag'] for t in inside)}): "
                                        "area labels, not room tags; look at it")
            inside = []
        elif len(inside) > 1:
            verdict, why = "merged", (f"holds {len(inside)} room tags ({', '.join(t['tag'] for t in inside)}): rooms joined at "
                                      "open doorways, or one room with a tagged sub-space; the walls between the tags decide")
        else:
            verdict, why = "untagged", "no room tag inside: look at it; real floor without a tag (closet, alcove) or a fragment"
        checks[row.get("index")] = {"verdict": verdict, "why": why, "tags": inside}
        if verdict == "room" and schedule.get(inside[0]["tag"].strip().upper()):
            checks[row.get("index")]["schedule"] = schedule[inside[0]["tag"].strip().upper()]
    counts = {v: sum(c["verdict"] == v for c in checks.values()) for v in ("room", "merged", "not_a_room", "untagged")}
    tagged = {t["tag"] for c in checks.values() for t in c["tags"]}
    missing = sorted({t["tag"] for t in tags} - tagged)
    return {"room_tags_on_sheet": len({t["tag"] for t in tags}), "counts": counts, "checks": checks,
            "tags_without_a_room": missing, "scheduled_rooms": len(schedule)}


# A floor finish code as plans print it inside a room: "F-F1", "F-T2", "CPT-01", "LVT1", "VCT-2", "SC-1", "RF-1", "T-02" ...
# never a transition tag ("FTS-4", "TS-1", "TR-2": live 2026-10-19, Bank A-121's restrooms were booked as FTS-4) and never
# FRP (a wall panel; Ice Cream Shop Fishers A115, 2026-10-19: the kitchen came back as 276 SF of floor under FRP-01)
FLOOR_CODE = re.compile(r"^(?!FTS|TS-?\d|TR-?\d|FRP)(?:F(?:L|LR)?-?[A-Z]{0,3}-?\d{1,2}[A-Z]?|(?:CPT|LVT|VCT|VT|CT|PT|QT|RF|SC|EP|SV|RES|PC|ST|SVT|LVP|WD|TL|RS|T)"
                        r"-?\d{1,2}[A-Z]?)$")
# The legend line printed beside a code names what it is: "PT-02 PAINT SHERWIN ...", "FRP-01 FRP CRANE ...", "T-02 QUARRY
# TILE ...". A code whose legend line names a wall or ceiling finish and no floor is no floor code, whatever its prefix.
LEGEND_NOT_FLOOR = re.compile(r"\b(PAINT|FRP|FIBERGLASS|WALL\s*COVERING|WALLCOVERING|VINYL\s+WALL|WAINSCOT|CEILING|ACOUSTIC)\b", re.I)
LEGEND_FLOOR = re.compile(r"\bFLOOR", re.I)
LEGEND_ROW_W = 0.18     # page fractions right of the code read as its legend line


def _legend_lines(words: list, code_words: list) -> list[str]:
    """The text on the same line to the right of each place a code is printed (its legend or schedule entry)."""
    out = []
    for b in code_words:
        cy, h = (b[1] + b[3]) / 2, max(b[3] - b[1], 1e-4)
        row = [w for w in words if len(w.get("bbox") or []) == 4 and abs((w["bbox"][1] + w["bbox"][3]) / 2 - cy) < 0.6 * h
               and b[2] <= w["bbox"][0] <= b[2] + LEGEND_ROW_W]
        out.append(" ".join(str(w.get("text") or "") for w in sorted(row, key=lambda w: w["bbox"][0])))
    return out


def native_words(source_dir: Path, sheet_id: str) -> list:
    """The page's own text-layer words ({text, bbox} in the visual frame, page fractions); [] for outlined lettering or
    a scan. The plan index keeps fewer (Bank A-121: 449 lines, without the floor plan key's labels). Kept per file
    version: the floor takeoff's page prewarm reads them first, so the takeoff never waits on PDFium behind the long
    linework parse (Office Building A161A: over two minutes after the model answered; live 2026-10-29)."""
    from canvas_export import _parse_key
    import served_reading
    fname, page_no = _parse_key(sheet_id)
    path = Path(source_dir) / Path(fname).name
    if not path.is_file():
        return []
    return served_reading.native_words(path, page_no)


KEY_HEAD = re.compile(r"^(FLOORS?|FLOORING|BASES?)\s*:?$", re.I)
KEY_ITEM = re.compile(r"^(\d{1,2})\s*[.)]\s*(\S.*)$")


def _word_segments(words: list) -> list:
    """The page's words as text segments: one row of words at one height, split where the gap is wider than two letter
    heights (side-by-side key columns stay apart). [{text, x0, y0, x1, y1, h}] in reading order."""
    rows: list = []
    for w in sorted(words, key=lambda w: ((w["bbox"][1] + w["bbox"][3]) / 2, w["bbox"][0])):
        x0, y0, x1, y1 = w["bbox"]
        h, cy = y1 - y0, (y0 + y1) / 2
        row = next((r for r in rows if abs(r["cy"] - cy) <= 0.5 * max(h, r["h"])), None)
        if row is None:
            rows.append({"cy": cy, "h": h, "words": [w]})
        else:
            row["words"].append(w)
    out = []
    for r in rows:
        seg = None
        for w in sorted(r["words"], key=lambda w: w["bbox"][0]):
            x0, y0, x1, y1 = w["bbox"]
            if seg is not None and x0 - seg["x1"] <= 2.0 * r["h"]:
                seg.update(text=seg["text"] + " " + w["text"], x1=max(seg["x1"], x1), y1=max(seg["y1"], y1))
            else:
                seg = {"text": w["text"], "x0": x0, "y0": y0, "x1": x1, "y1": y1, "h": r["h"]}
                out.append(seg)
    return sorted(out, key=lambda s: (s["y0"], s["x0"]))


def numbered_keys(source_dir: Path, sheet_id: str) -> dict:
    """{"FLOOR": {"1": "TILE", ...}, "BASE": {"1": "WOOD (WB-1)", ...}}: a finish key that numbers the materials a room
    finish schedule's cells then name by number (live 2026-10-20, Retail Store A3.1: FLR. 1 / BASE 2 in the schedule,
    "BASES: 1. WOOD (WB-1) 2. RESILIENT 3. TILE (CT-2) 4. EXISTING" under it; base came out 0 LF). Each heading's
    numbered items are the lines below it in its own column. {} when the sheet prints none."""
    segs = _word_segments(native_words(source_dir, sheet_id))
    out: dict = {}
    for i, head in enumerate(segs):
        m = KEY_HEAD.match(head["text"].strip())
        if not m:
            continue
        surface = "BASE" if m.group(1).upper().startswith("BASE") else "FLOOR"
        items: dict = {}
        last, y = None, head["y1"]
        for s in segs[i + 1:]:
            if s["y0"] - y > 3.0 * head["h"]:
                break
            if not (head["x0"] - 2 * head["h"] <= s["x0"] <= head["x0"] + 4 * head["h"]):
                if last is not None and s["x0"] > items[last][1] and s["x0"] <= head["x0"] + 8 * head["h"] and s["y0"] - y <= 1.6 * head["h"]:
                    items[last] = (items[last][0] + " " + s["text"].strip(), items[last][1])
                    y = s["y1"]
                continue
            if KEY_HEAD.match(s["text"].strip()):
                break
            it = KEY_ITEM.match(s["text"].strip())
            if it:
                last = it.group(1)
                # the next column's item on the same row, read into this segment ("WOOD (WB-1) 1. PAINTED GYPSUM")
                items[last] = (re.split(r"\s+\d{1,2}[.)]\s+", it.group(2).strip())[0], s["x0"])
                y = s["y1"]
            elif last is not None and s["y0"] - y <= 1.6 * head["h"]:
                items[last] = (items[last][0] + " " + s["text"].strip(), items[last][1])
                y = s["y1"]
        if len(items) >= 2 and surface not in out:
            out[surface] = {k: v[0] for k, v in items.items()}
    return out


ROOM_NUMBER = re.compile(r"^\d{2,4}[A-Z]?$")
STACK_CODE = re.compile(r"^[A-Z]{1,4}(?:-?\d{1,4}[A-Z]?)?\*?$")
KEY_ROWS = ("ROOM", "WALL", "FLOOR", "BASE")
TRANSITION_CODE = re.compile(r"^(?:FTS|TS|TR)-?\d")


def stacked_tag_codes(words: list, tags: list, schedule: dict) -> dict:
    """Room tag -> {"floor": code, "base": code} from room tags drawn as a STACK under the room number (number / wall /
    floor / base), in the order the sheet's own floor plan key gives (live 2026-10-19, Bank A-121: "106 / PT-500 /
    CPT-420 / WB-402", key "000 ROOM NUMBER, XX-000 WALL FINISH, XX-000 FLOOR FINISH, WB-000 BASE FINISH"). Without such
    a key on the sheet nothing is read: the position of each line is the key's, never a guess. "base" is there only when
    its line reads as a code. words: {text, bbox} page fractions."""
    def center(w):
        b = w["bbox"]
        return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, b[3] - b[1]
    up = [(str(w.get("text") or "").upper(), w) for w in words or [] if len(w.get("bbox") or []) == 4]
    # the key: "<ROW> NUMBER|FINISH" labels stacked one under another, the four of them close together
    rows = {}
    for text, w in up:
        if text not in KEY_ROWS:
            continue
        x, y, h = center(w)
        nxt = [t for t, v in up if t in ("NUMBER", "FINISH") and abs(center(v)[1] - y) <= h and 0 < center(v)[0] - x <= 12 * h]
        if nxt:
            rows.setdefault(text, []).append((x, y, h))
    order = None
    for x, y, h in rows.get("FLOOR", []):
        near = {k: min(((abs(xx - x) + abs(yy - y)), yy) for xx, yy, _ in v) for k, v in rows.items() if v}
        if all(k in near and near[k][0] <= 12 * h for k in ("ROOM", "WALL", "BASE")):
            ys = sorted(((near[k][1] if k != "FLOOR" else y), k) for k in KEY_ROWS)
            order = [k for _, k in ys]
            break
    if not order or order[0] != "ROOM":
        return {}
    pos = order.index("FLOOR")
    # the index's room tags, and every other number on the page with a full stack under it: the index can miss tags
    # (live 2026-10-19, Bank A-121: it listed 13 of 20, none of 101-107)
    seen = {(str(t["tag"]).strip().upper(), round(t["x"], 2), round(t["y"], 2)) for t in tags}
    found = [dict(t) for t in tags] + [{"tag": text, "x": center(w)[0], "y": center(w)[1]} for text, w in up
                                       if ROOM_NUMBER.match(text) and (text, round(center(w)[0], 2), round(center(w)[1], 2)) not in seen]
    out = {}
    for t in found:
        key = str(t["tag"]).strip().upper()
        if (schedule.get(key) or {}).get("floor") or key in out:
            continue
        num = [w for text, w in up if text == key and abs(center(w)[0] - t["x"]) < 0.01 and abs(center(w)[1] - t["y"]) < 0.01]
        if not num:
            continue
        x, y, h = center(num[0])
        stack = sorted((center(w)[1], text) for text, w in up
                       if STACK_CODE.match(text) and abs(center(w)[0] - x) <= 1.5 * h and 0 < center(w)[1] - y <= (len(order) + 0.5) * 1.6 * h)
        if len(stack) == len(order) - 1:          # a full stack only: a missing line shifts every code under it (Chase 118)
            code = stack[pos - 1][1].rstrip("*")
            if len(code) >= 2 and "XX" not in code:   # the key's own sample stack ("000 / XX-000 / ..."); a lone letter
                out[key] = {"floor": code, "from": "tag", "x": round(x, 5), "y": round(y, 5)}
                # the base line only when it sits at the stack's own line pitch: a stack without a base line takes in
                # whatever is printed further down (Chase 113/114: an FTS-4 transition callout below the restroom tags)
                b = order.index("BASE") - 1
                pitch = stack[0][0] - y
                base = stack[b][1].rstrip("*")
                if (stack[b][0] - (stack[b - 1][0] if b else y) <= 1.5 * pitch and len(base) >= 2 and "XX" not in base
                        and not base.endswith("-000") and not TRANSITION_CODE.match(base)):
                    out[key]["base"] = base
    return out


OCR_MAX_ROOMS = 16           # rooms read per call (the biggest first): a floor sheet's rooms without a schedule row
OCR_MAX_PX = 12_000_000      # pixels per room crop; a big room renders at a lower zoom


OCR_THREADS = max(1, min(6, (os.cpu_count() or 2) // 2))


def ocr_floor_codes(source_dir: Path, sheet_id: str, rooms: list) -> list:
    """[(code, Point)] for the floor finish codes OCR reads inside `rooms` (shapely polygons, page fractions): the Plan
    Indexer's page-ocr, which reads each room again at up to 4x (the index's own OCR skips small boxed labels). [] for
    no rooms."""
    import served_reading
    from canvas_export import _parse_key
    from shapely.geometry import Point
    rings = [[[float(x), float(y)] for x, y in g.exterior.coords] for g in rooms if not g.is_empty][:400]
    if not rings:
        return []
    fname, page_no = _parse_key(sheet_id)
    path = Path(source_dir) / Path(fname).name
    if not path.is_file():
        return []
    return [(code, Point(*xy)) for code, xy in served_reading.ocr_floor_codes(path, page_no, rings)]


def inline_floor_codes(words: list, tags: list, rooms: dict, schedule: dict, read: list | None = None) -> dict:
    """Room tag -> {"floor": code} from the floor finish codes printed INSIDE the rooms, for the tags the room finish
    schedule has no row for. Live 2026-10-19, Restaurant A120 (a fresh trial upload): no room schedule, each
    room carries its floor code as a boxed label ("F-F1" in the dining room, "F-F3" in the kitchen) defined in the
    sheet's own finish legend; every room came back UNASSIGNED. A code counts only when the same code is also printed
    somewhere outside every room (its legend or schedule entry), so a stray note never becomes a finish. A room with
    one code gives it to every tag in it; with several, each tag takes the code nearest to it.

    words: the plan index's words for the sheet ({text, bbox} in page fractions; text layer and OCR alike, since many
    plans draw their lettering as outlines). rooms: candidate_id -> shapely polygon (page fractions). read: more
    [(code, Point)] labels inside the rooms (ocr_floor_codes), held to the same legend test."""
    from shapely.geometry import Point
    polys = [g for g in rooms.values() if g is not None and not g.is_empty]
    labels, outside = [], {}
    for w in words or []:
        b = w.get("bbox") or []
        text = str(w.get("text") or "").strip(".,;:()[]").upper()
        if len(b) != 4 or not FLOOR_CODE.match(text):
            continue
        c = Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        if any(g.contains(c) for g in polys):
            labels.append((text, c))
        else:
            outside.setdefault(text, []).append(b)
    not_floor = {code for code, boxes in outside.items()
                 if any(LEGEND_NOT_FLOOR.search(line) and not LEGEND_FLOOR.search(line) for line in _legend_lines(words, boxes))}
    labels = [(code, c) for code, c in labels + list(read or []) if code in outside and code not in not_floor]
    out = {}
    for t in tags:
        key = str(t["tag"]).strip().upper()
        if (schedule.get(key) or {}).get("floor"):
            continue
        p = Point(t["x"], t["y"])
        room = next((g for g in polys if g.contains(p)), None)
        if room is None:
            continue
        mine = [(code, c) for code, c in labels if room.contains(c)]
        if not mine:
            continue
        code = mine[0][0] if len({m[0] for m in mine}) == 1 else min(mine, key=lambda m: m[1].distance(p))[0]
        out[key] = {"floor": code, "from": "inline"}
    return out


def _norm(v) -> str:
    return "".join(ch for ch in str(v or "").upper() if ch.isalnum())


def describe_open_area(piece, tags: list, schedule: dict, conditions: list[dict]) -> dict:
    """The room tags inside one open-area piece (shapely polygon, page fractions), their schedule floor codes, and the
    one existing condition when every tag shares a single floor code."""
    from shapely.geometry import Point
    inside = [t for t in tags if piece.contains(Point(t["x"], t["y"]))]
    floors = sorted({(schedule.get(t["tag"].strip().upper()) or {}).get("floor") for t in inside} - {None})
    by_floor: dict = {}         # floor code -> the tags inside that use it (a mixed piece carries the most-used one)
    for t in inside:
        code = (schedule.get(t["tag"].strip().upper()) or {}).get("floor")
        if code:
            by_floor.setdefault(code, []).append(t["tag"])
    out = {"tags": [f"{t['tag']} {t['name']}".strip() for t in inside], "floor": floors, "by_floor": by_floor}
    if len(floors) == 1:
        ids = [c["id"] for c in conditions if isinstance(c, dict) and c.get("id")
               and _norm(c.get("finish_tag") or c.get("tag")) == _norm(floors[0])]
        if len(ids) == 1:
            out["condition_id"] = ids[0]
    return out


def match_conditions(checks: dict, conditions: list[dict]) -> None:
    """A checked room whose schedule FLOOR code is exactly one existing condition's finish tag gets that condition_id
    (identity-normalized: case and spaces/dashes); several or none leave it for the chat to choose or create."""
    norm = _norm
    by_tag: dict = {}
    for c in conditions:
        if isinstance(c, dict) and c.get("id"):
            by_tag.setdefault(norm(c.get("finish_tag") or c.get("tag")), []).append(c["id"])
    for check in checks.values():
        code = norm((check.get("schedule") or {}).get("floor"))
        if code and len(by_tag.get(code, [])) == 1:
            check["condition_id"] = by_tag[code][0]


def next_steps(summary: dict) -> str:
    """What the assistant does with a checked result: act, don't ask."""
    c = summary["counts"]
    parts = [f"Room check against the drawing index (deterministic): {c['room']} room(s) carry exactly one room tag, "
             f"{c['merged']} hold several tags, {c['not_a_room']} lie on a schedule/table, {c['untagged']} have no tag."]
    parts.append("Act on it without asking the person to choose a method: "
                 "(1) verdict room: propose it under its condition_id column (the existing condition whose tag is the "
                 "room's schedule floor code); with no match, add_condition that floor code first, or use the finish the "
                 "plan tag names. "
                 "(2) verdict not_a_room: do not propose it; say it was dropped and why. "
                 "(3) verdict merged: split it. Run detect_rooms with region set to the merged room's box (engine cells on a "
                 "vector plan): it seeds from each room-number label and steps off the number bubble. Keep the rings for this "
                 "room's tags, clip each to the merged room with combine_candidates op intersection, check them with "
                 "get_candidate_image, then propose each piece under its own finish. A tag detect_rooms cannot close: "
                 "trace_room on open floor beside the tag, clipped the same way. Two tags the plan draws as one space (no wall "
                 "between them) stay one room. What is LEFT of the merged room after the enclosed rooms come out is the open "
                 "area (a lobby, a corridor, a teller line): once the enclosed rooms are proposed, floor_model_status returns it "
                 "ready as open_areas (the server cuts the merged room minus every floor shape on the sheet); propose it under "
                 "its tag's finish, splitting again only where the plan draws a wall or finish line. "
                 "(4) verdict untagged: look at it on the image; propose real floor, leave fragments unproposed. ")
    if summary.get("tags_without_a_room"):
        parts.append(f"Room tags with no model room: {', '.join(summary['tags_without_a_room'][:30])}; "
                     "floor_model_click or trace_room each one.")
    parts.append("Keep going in this request until every tagged room has a proposed floor shape or a stated reason it has "
                 "none; do not stop to offer the next step. Carry a reasonable assumption on an ambiguous split (say which and "
                 "flag it for review) instead of asking. Finish by reporting room count and SF per finish condition.")
    return " ".join(parts)
