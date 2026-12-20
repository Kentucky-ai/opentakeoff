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


def _in_region(region, x: float, y: float) -> bool:
    return region is None or (region[0] <= x <= region[2] and region[1] <= y <= region[3])


def text_room_tags(source_dir: Path, sheet_id: str, tables, region=None, repeats: bool = False) -> list:
    """Room-number-like words of the page's own text layer, as sheet_index tags ({tag, name, x, y}, page fractions): the
    fallback when the plan index holds no room tags for the sheet. Words on a table / schedule region are left out, and
    a number printed in two places far apart (a door tag series, a detail number) is left out too. With ``region``
    ([x0, y0, x1, y1]: the one copy kept of a plan drawn twice) only the words inside it are read, so the other copy's
    numbers do not make every number "printed twice"."""
    from shapely.geometry import Point
    try:
        numbers = _page_cached(source_dir, sheet_id, "numbers",
                               lambda: _number_words_uncached(native_words(source_dir, sheet_id)))
    except Exception:   # noqa: BLE001 - no text layer, no tags
        return []
    spots: dict = {}
    for text, x, y in numbers:
        if not _in_region(region, x, y) or any(reg.contains(Point(x, y)) for _, reg in tables):
            continue
        spots.setdefault(text, []).append((round(x, 4), round(y, 4)))
    out = []
    for text, pts in spots.items():
        if repeats:         # every place it is printed (plan_copies reads a plan drawn twice from them)
            out += [{"tag": text, "name": "", "x": x, "y": y, "source": "text"} for x, y in pts]
            continue
        if any(abs(a[0] - b[0]) + abs(a[1] - b[1]) > TEXT_TAG_REPEAT for i, a in enumerate(pts) for b in pts[i + 1:]):
            continue
        x, y = pts[0]
        out.append({"tag": text, "name": "", "x": x, "y": y, "source": "text"})   # the check reads these; the tag-click pass does not
    return out


def _number_words_uncached(words: list) -> list:
    """[(text, x, y)] the room-number-like words of a page (page fractions), area labels ("208 SF") left out."""
    boxes = [(str(w.get("text") or "").strip().upper(), w.get("bbox") or []) for w in words]
    units = [b for t, b in boxes if len(b) == 4 and t.rstrip(".") in AREA_UNITS]
    out = []
    for w in words:
        text = str(w.get("text") or "").strip()
        b = w.get("bbox") or []
        if len(b) != 4 or not TEXT_TAG_NUMBER.match(text):
            continue
        x, y = (float(b[0]) + float(b[2])) / 2, (float(b[1]) + float(b[3])) / 2
        h = max(1e-4, float(b[3]) - float(b[1]))
        if any(abs((float(u[1]) + float(u[3])) / 2 - y) < h and 0 <= float(u[0]) - float(b[2]) < 3 * h for u in units):
            continue                                            # "208 SF": an area label, not a room number
        out.append((text, x, y))
    return out


_PAGE_CACHE: dict = {}
_PAGE_CACHE_MAX = 32


def _page_cached(source_dir: Path, sheet_id: str, kind: str, build):
    """``build()`` once per page file version: the room numbers and name lines read off a sheet's words. Round 4 (live):
    "sheet tags and schedule read" took 6.9 s, the words taken apart again for every look at the sheet (the whole sheet,
    the copies, each copy, the re-check), 1.5 s a pass on a dense sheet. A read that fails is not kept."""
    from canvas_export import _parse_key
    path = Path(source_dir) / Path(_parse_key(sheet_id)[0]).name
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return build()
    key = (str(path), stamp, sheet_id, kind)
    if key in _PAGE_CACHE:
        return _PAGE_CACHE[key]
    value = build()
    if len(_PAGE_CACHE) >= _PAGE_CACHE_MAX:
        _PAGE_CACHE.pop(next(iter(_PAGE_CACHE)))
    _PAGE_CACHE[key] = value
    return value


def clear_page_cache() -> None:
    _PAGE_CACHE.clear()


def floor_graph(project_dir: Path) -> dict | None:
    """The sheet graph the floor model's room check reads: the Plan Indexer's when it reads this project, else the
    schedules read from the sheets' own text layer (free_reading.graph_or_free, the takeoffs' free reader; owner
    2026-12-03), with the room numbers printed on the plan (text_room_tags). Live 2026-12-16 (ADU3, no Plan Indexer): the
    check had no graph, so every room came back unnamed under UNASSIGNED FLOOR though the sheet prints its room numbers
    and a room finish schedule. None when neither answers (sheet_index then asks the Plan Indexer, as before)."""
    try:
        from free_reading import graph_or_free
        return graph_or_free(project_dir)[0] or None
    except Exception:   # noqa: BLE001 - no reader answered: the caller's default stands
        return None


def sheet_index(project_dir: Path, sheet_id: str, graph: dict | None = None, region=None) -> tuple[list, list, dict] | None:
    """(room tags drawn on the plan, table regions on the sheet, room -> {floor, base} codes) from the plan index;
    None when the sheet has no index yet. ``region`` ([x0, y0, x1, y1], visual_norm): only the room tags inside it (the
    copy kept of a plan drawn twice); tables and schedule rows are read from the whole sheet."""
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
        if not _in_region(region, x, y):
            continue                                            # the other copy of a plan drawn twice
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
        tags = text_room_tags(project_dir / "source", sheet_id, tables, region)

    # Room -> finish codes from the indexed room-finish schedules (any sheet: a schedule rarely sits on the plan).
    schedule: dict = {}
    for t in graph.get("tables") or []:
        if t.get("kind") != "room-finish" and not room_keyed(t):
            continue
        for r in t.get("rows") or []:
            key = str(r.get("key") or "").strip().upper()
            if not key or key in schedule:
                continue
            cells = {column: str((cell or {}).get("text") or "").strip() if isinstance(cell, dict) else ""
                     for column, cell in (r.get("cells") or {}).items()}
            codes = {surface.lower(): text[:40] for surface in ("FLOOR", "BASE") if (text := surface_text(cells, surface))}
            if codes:
                name = next((v for k, v in cells.items() if str(k).strip().upper() in ROOM_COLUMNS and v
                             and not ROOM_NUMBER.match(v)), "")
                schedule[key] = {**codes, **({"name": name[:60]} if name else {})}
    if schedule and any(t.get("source") == "text" for t in tags):
        # a number-like word the room finish schedule does not list is no room number here: a window or door tag ("A06")
        # printed in the room (live run 2026-12-16, A2-101: rooms named "A06", none filed)
        tags = [t for t in tags if t.get("source") != "text" or str(t["tag"]).strip().upper() in schedule]
    tags = tags + name_tags(project_dir / "source", sheet_id, tables, schedule, tags, region)
    return tags, tables, schedule


NAME_NEAR_TAG = 0.03        # page fraction: a room name this close to a room number is that number's name, not a tag
ROOM_COLUMNS = ("ROOM", "ROOM NAME", "NAME", "ROOM NO.", "ROOM NO", "ROOM #", "NO.", "NO", "SPACE", "SPACE NAME", "AREA")
FLOOR_HEAD = re.compile(r"^FLOOR(?:ING)?(?:\s+FINISH)?$", re.I)


def room_keyed(table: dict) -> bool:
    """A schedule whose first column names or numbers the rooms and that has a FLOOR column is a room finish schedule,
    whatever its title or kind (round 4, live A2-101: the sheet's FINISH SCHEDULE, keyed by room name, was read as a
    finish legend, so no room had a schedule row)."""
    heads = [str(h).strip().upper() for h in (table.get("headers") or table.get("columns") or [])]
    if not heads:
        heads = [str(k).strip().upper() for r in (table.get("rows") or [])[:1] for k in (r.get("cells") or {})]
    return bool(heads) and heads[0] in ROOM_COLUMNS and any(FLOOR_HEAD.match(h) for h in heads[1:])


# words a plan and its schedule write differently for the same room ("LIVING RM." / "LIVING ROOM", "BDRM #1" / "BEDROOM 1")
_NAME_WORDS = {"RM": "ROOM", "BDRM": "BEDROOM", "BEDRM": "BEDROOM", "BR": "BEDROOM", "KIT": "KITCHEN", "KITCH": "KITCHEN",
               "LIV": "LIVING", "BA": "BATH", "BTH": "BATH", "BATHROOM": "BATH", "CLO": "CLOSET", "CLOS": "CLOSET",
               "CL": "CLOSET", "LDRY": "LAUNDRY", "LNDRY": "LAUNDRY", "DIN": "DINING", "MSTR": "MASTER", "PRI": "PRIMARY",
               "WIC": "WALK IN CLOSET", "PWDR": "POWDER", "STOR": "STORAGE", "UTIL": "UTILITY", "MECH": "MECHANICAL",
               "GAR": "GARAGE", "FAM": "FAMILY", "ENT": "ENTRY", "HALLWAY": "HALL", "CORR": "CORRIDOR"}


def _name_key(text) -> str:
    """A room name as words to compare: upper case, marks and punctuation gone, abbreviations spelled out, and the
    word ROOM left out ("LIVING RM." -> "LIVING", "BEDROOM #1" -> "BEDROOM 1", "Bath Room" -> "BATH")."""
    words = []
    text = re.sub(r"\bW\.I\.C\b\.?", "WIC", str(text or "").upper())
    for w in re.sub(r"[^A-Z0-9]+", " ", text).split():
        words += _NAME_WORDS.get(w, w).split()
    return " ".join(w for w in words if w != "ROOM")


def _name_lines(segs: list) -> list:
    """[(text, box)] each text segment of a page, and each with the segment right under it: a name broken over two
    lines ("MASTER" / "BEDROOM") is read as one."""
    lines = [(seg["text"], seg) for seg in segs]
    for i, a in enumerate(segs):
        for b in segs[i + 1:]:
            if b["y0"] - a["y1"] > 1.2 * a["h"]:
                break
            if b["y0"] >= a["y1"] - 0.2 * a["h"] and min(a["x1"], b["x1"]) > max(a["x0"], b["x0"]):
                lines.append((a["text"] + " " + b["text"], {"x0": min(a["x0"], b["x0"]), "x1": max(a["x1"], b["x1"]),
                                                            "y0": a["y0"], "y1": b["y1"]}))
    return lines


def _room_name_lines(source_dir, sheet_id):
    return _page_cached(source_dir, sheet_id, "name_lines",
                        lambda: _name_lines(_word_segments(native_words(source_dir, sheet_id), names=True)))


def unscheduled_service_rooms(source_dir, sheet_id, rows, summary):
    """An enclosed service room can have a name but no finish row. Keep it
    visible for a decision without turning every stray word into a room tag."""
    from shapely.geometry import Point, Polygon
    if not summary or not summary.get("scheduled_rooms"):
        return {}
    unknown = [r for r in rows if summary["checks"].get(r["index"], {}).get("verdict") == "untagged"]
    if not unknown:
        return {}
    names = [(text.strip().upper(), Point((seg["x0"] + seg["x1"]) / 2, (seg["y0"] + seg["y1"]) / 2))
             for text, seg in _room_name_lines(source_dir, sheet_id)
             if text.strip().upper() in {"UTILITY", "MECHANICAL", "ELECTRICAL", "LAUNDRY", "STORAGE"}]
    found = {}
    if names:
        for r in unknown:
            shape = Polygon(r["verts_norm"], r.get("holes_norm") or None)
            hits = [name for name, pt in names if shape.is_valid and shape.contains(pt)]
            if len(hits) == 1:
                found[r["index"]] = hits[0]
    return found


def name_tags(source_dir: Path, sheet_id: str, tables, schedule: dict, tags: list, region=None) -> list:
    """Room names printed on the plan that name exactly one room finish schedule row, as tags of that row's number
    ({tag, name, x, y, source: "name"}): a plan that prints names and no numbers (live run 2026-12-16, A2-101: the floor
    plan says LIVING, BEDROOM..., the numbers are on the finish plan beside it) still names and files its rooms. Not a
    name on a schedule or table, outside ``region``, or beside a room number already read (that number's own name)."""
    from shapely.geometry import Point
    by_name: dict = {}
    for key, row in schedule.items():
        n = _name_key(row.get("name"))
        if n:
            by_name.setdefault(n, []).append(key)
    # A repeated name isn't a room number. Only collapse aliases that are themselves
    # names, and whose floor AND base agree. Never pick between numbered rooms.
    def same_finish(name, keys):
        if not all(_name_key(k) == name for k in keys):
            return False
        return len({(schedule[k].get("floor"), schedule[k].get("base")) for k in keys}) == 1

    by_name = {n: keys[0] for n, keys in by_name.items() if len(keys) == 1 or same_finish(n, keys)}
    if not by_name:
        return []
    try:
        lines = _room_name_lines(source_dir, sheet_id)
    except Exception:   # noqa: BLE001 - no text layer: no names
        return []
    out = []
    for text, seg in lines:
        key = by_name.get(_name_key(text))
        if not key:
            continue
        x, y = (seg["x0"] + seg["x1"]) / 2, (seg["y0"] + seg["y1"]) / 2
        if not _in_region(region, x, y) or any(reg.contains(Point(x, y)) for _, reg in tables):
            continue
        if any(abs(t["x"] - x) + abs(t["y"] - y) < NAME_NEAR_TAG for t in tags):
            continue
        out.append({"tag": key, "name": str(schedule[key].get("name") or seg["text"]), "x": round(x, 4), "y": round(y, 4),
                    "source": "name"})
    return out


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


def check(project_dir: Path, sheet_id: str, rows: list[dict], *, repair_bridges=False) -> dict | None:
    graph = floor_graph(project_dir)
    index = sheet_index(project_dir, sheet_id, graph)
    if index is None:
        return None
    copies = plan_copies(project_dir, sheet_id, graph)
    if not copies:
        return check_index(index, rows)
    # a plan drawn twice: each room against the numbers printed in its own copy (each is printed once per copy, and a
    # number printed twice is read as no room number)
    out = check_index(index, [])
    for box in copies:
        part = [r for r in rows if _centre_in(box, r.get("verts_norm"))]
        sub = sheet_index(project_dir, sheet_id, graph, box)
        if part and sub:
            got = check_index(sub, part)
            out["checks"].update(got["checks"])
    out["counts"] = {v: sum(c["verdict"] == v for c in out["checks"].values()) for v in ("room", "merged", "not_a_room", "untagged")}
    if repair_bridges and out["counts"]["merged"]:
        shift = copy_offset(project_dir, sheet_id, graph, copies)
        if shift:
            fixed = split_copy_bridges(rows, out["checks"], copies, shift)
            if fixed:
                # Verify the new pieces before publishing. Never change the input
                # until both pieces check as individual rooms on this copy.
                checked = check(project_dir, sheet_id, fixed)
                if checked and all(checked["checks"].get(r["index"], {}).get("verdict") == "room"
                                   for r in fixed if r.get("copy_split")):
                    rows[:] = fixed
                    return checked
    tagged = {t["tag"] for c in out["checks"].values() for t in c["tags"]}
    out["tags_without_a_room"] = sorted({t["tag"] for t in index[0]} - tagged)
    return out


def split_copy_bridges(rows, checks, copies, shift):
    """Split a thin connection between two rooms only when the other view
    independently separates the same labels. Cut the selected polygon itself,
    so its exterior and total area are preserved. Return [] if nothing qualifies."""
    from shapely.affinity import translate
    from shapely.geometry import LineString, Point, Polygon
    from shapely.ops import split

    by_tag = {}
    targets = []
    for row in rows:
        c = checks.get(row["index"], {})
        tags = c.get("tags", [])
        side = next((i for i, b in enumerate(copies) if _centre_in(b, row["verts_norm"])), None)
        if side is None or row.get("holes_norm") or row.get("source") == "face":
            continue
        if c.get("verdict") == "room" and len(tags) == 1:
            by_tag.setdefault((side, tags[0]["tag"]), []).append((row, c.get("schedule") or {}))
        elif c.get("verdict") == "merged" and len(tags) == 2 and tags[0]["tag"] != tags[1]["tag"]:
            targets.append((side, row, tags))

    replacements = {}
    next_id = max((r["index"] for r in rows if isinstance(r["index"], int)), default=-1) + 1
    for side, row, tags in targets:
        hits = [by_tag.get((1 - side, t["tag"]), []) for t in tags]
        if not all(len(h) == 1 for h in hits):
            continue
        codes = [h[0][1].get("floor") for h in hits]
        if not all(codes) or codes[0] == codes[1]:
            continue
        dx, dy = shift if side else (-shift[0], -shift[1])
        other = [translate(Polygon(h[0][0]["verts_norm"]), dx, dy) for h in hits]
        merged = Polygon(row["verts_norm"])
        if not all(g.is_valid and g.area > 0 for g in [merged, *other]):
            continue
        for axis in (0, 1):
            a, b = sorted(other, key=lambda g: g.bounds[axis])
            lo, hi = a.bounds[axis + 2], b.bounds[axis]
            if hi <= lo:
                continue
            mid = (lo + hi) / 2
            cut = LineString([(mid, -1), (mid, 2)] if axis == 0 else [(-1, mid), (2, mid)])
            # A hairline at the end of a wall, never an open doorway.
            if not 0 < merged.intersection(cut).length <= 0.02 * min(
                    g.bounds[3 - axis] - g.bounds[1 - axis] for g in other):
                continue
            parts = list(split(merged, cut).geoms)
            if len(parts) != 2 or not all(p.is_valid and p.area > 0 for p in parts):
                continue
            if abs(sum(p.area for p in parts) - merged.area) > merged.area * 1e-8:
                continue
            # Each piece must contain its own label and match the opposite outline.
            parts.sort(key=lambda g: g.bounds[axis])
            pairs = sorted(zip(other, tags), key=lambda pair: pair[0].bounds[axis])
            if not all(p.contains(Point(t["x"], t["y"])) and
                       p.intersection(g).area >= 0.96 * p.union(g).area
                       for p, (g, t) in zip(parts, pairs)):
                continue
            replacements[row["index"]] = [
                {**row, "index": next_id + i, "verts_norm": [list(x) for x in p.exterior.coords[:-1]],
                 "area_sf_model": (row.get("area_sf_model") or 0) * p.area / merged.area,
                 "copy_split": True, "note": "Thin bridge split using the other plan copy. Review the dividing wall."}
                for i, p in enumerate(parts)]
            next_id += 2
            break
    return [piece for r in rows for piece in replacements.get(r["index"], [r])] if replacements else []


def _centre_in(box, verts) -> bool:
    pts = [p for p in verts or [] if isinstance(p, (list, tuple)) and len(p) == 2]
    if not pts:
        return False
    x = (min(p[0] for p in pts) + max(p[0] for p in pts)) / 2
    y = (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def check_index(index: tuple, rows: list[dict]) -> dict:
    """The room check of ``rows`` ({index, verts_norm, holes_norm?}) against one sheet_index answer."""
    from shapely.geometry import Point, Polygon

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


def _word_segments(words: list, *, names: bool = False) -> list:
    """The page's words as text segments: one row of words at one height, split where the gap is wider than two letter
    heights (side-by-side key columns stay apart). [{text, x0, y0, x1, y1, h}] in reading order."""
    rows: list = []
    for w in sorted(words, key=lambda w: ((w["bbox"][1] + w["bbox"][3]) / 2, w["bbox"][0])):
        x0, y0, x1, y1 = w["bbox"]
        h, cy = y1 - y0, (y0 + y1) / 2
        # Room names sit among outlet marks and sometimes a diagonal watermark.
        # Keep different type sizes on separate lines and avoid joining across
        # a wide gap. The wider spacing of legend columns stays unchanged.
        row = next((r for r in rows if abs(r["cy"] - cy) <= 0.5 * max(h, r["h"])
                    and (not names or min(h, r["h"]) >= 0.8 * max(h, r["h"]))), None)
        if row is None:
            rows.append({"cy": cy, "h": h, "words": [w]})
        else:
            row["words"].append(w)
    out = []
    for r in rows:
        seg = None
        for w in sorted(r["words"], key=lambda w: w["bbox"][0]):
            x0, y0, x1, y1 = w["bbox"]
            if seg is not None and x0 - seg["x1"] <= (0.65 if names else 2.0) * r["h"]:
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


def room_label(tag, tags: list, schedule: dict) -> str:
    """A room's name as the sheet gives it: its number and the name printed with it on the plan or given by its schedule
    row ("103 BATH"); the bare number when neither names it."""
    key = str(tag or "").strip()
    up = key.upper()
    name = next((str(t.get("name") or "").strip() for t in tags if str(t.get("tag") or "").strip().upper() == up
                 and str(t.get("name") or "").strip()), "") or str((schedule.get(up) or {}).get("name") or "").strip()
    if name and _norm(name) == _norm(key):
        return name
    return f"{key} {name}" if name and name.upper() not in up else key


COPY_MIN_PAIRS = 3       # room numbers printed once in each of two copies before a sheet is read as a plan drawn twice
COPY_SHARE = 0.6         # ...and that share of the sheet's room numbers
COPY_GAP = 0.01          # clear paper between the two copies' numbers (page fraction)
COPY_MIN_SHARE = 0.25    # each copy the card offers holds this share of the run's area, and COPY_MIN_PAIRS of its rooms


def plan_copies(project_dir: Path, sheet_id: str, graph: dict | None = None) -> list:
    """[top-or-left box, bottom-or-right box] ([x0, y0, x1, y1], visual_norm) when the sheet draws its floor plan twice
    (a finish plan above the floor plan, say), read from the sheet's own room numbers: most of them printed exactly twice,
    once on each side of a clear line across the sheet. [] otherwise. Live check 2026-12-16 (A3-101): the card knew a plan
    drawn twice only from the model's rooms looking alike; the finish plan's copy came back with living and kitchen as one
    room, the card saw no second copy and added both by itself."""
    index = sheet_index(project_dir, sheet_id, graph)
    if index is None:
        return []
    tags, tables, schedule = index
    tags = [t for t in tags if t.get("source") != "name"]       # names are printed on every drawing of a room
    if not tags or all(t.get("source") == "text" for t in tags):
        tags = text_room_tags(project_dir / "source", sheet_id, tables, repeats=True)
        if schedule:            # numbers the schedule lists only: window and door tags are printed on both plans too
            tags = [t for t in tags if str(t["tag"]).strip().upper() in schedule]
    # each schedule room's name printed on the plan counts as well: a floor plan may print names only and the finish
    # plan beside it the numbers (live, A2-101). A name beside its own number is the same place, not a second drawing.
    tags = tags + name_tags(project_dir / "source", sheet_id, tables, schedule, [], None)
    spots: dict = {}
    for t in tags:
        pts = spots.setdefault(str(t.get("tag") or "").strip().upper(), [])
        p = (float(t["x"]), float(t["y"]))
        if not any(abs(q[0] - p[0]) + abs(q[1] - p[1]) < NAME_NEAR_TAG for q in pts):
            pts.append(p)
    pairs = [pts for pts in spots.values() if len(pts) == 2]
    if len(pairs) < COPY_MIN_PAIRS or len(pairs) < COPY_SHARE * len(spots):
        return []
    best = None
    for axis in (0, 1):
        lo = max(min(p[0][axis], p[1][axis]) for p in pairs)
        hi = min(max(p[0][axis], p[1][axis]) for p in pairs)
        if hi - lo >= COPY_GAP and (best is None or hi - lo > best[1]):
            best = (axis, hi - lo, (lo + hi) / 2)
    if best is None:
        return []
    axis, _gap, mid = best
    mid = round(mid, 4)
    return [[0.0, 0.0, mid, 1.0], [mid, 0.0, 1.0, 1.0]] if axis == 0 else [[0.0, 0.0, 1.0, mid], [0.0, mid, 1.0, 1.0]]


def copy_offset(project_dir: Path, sheet_id: str, graph: dict | None, copies: list) -> tuple | None:
    """(dx, dy): how far the second copy of a plan drawn twice sits from the first (the median shift of the room numbers
    and names printed in both, page fractions); None when it cannot be told."""
    if len(copies) != 2:
        return None
    index = sheet_index(project_dir, sheet_id, graph)
    if index is None:
        return None
    tags, tables, schedule = index
    tags = [t for t in tags if t.get("source") != "name"]
    if not tags or all(t.get("source") == "text" for t in tags):
        tags = text_room_tags(project_dir / "source", sheet_id, tables, repeats=True)
        if schedule:
            tags = [t for t in tags if str(t["tag"]).strip().upper() in schedule]
    tags = tags + name_tags(project_dir / "source", sheet_id, tables, schedule, [], None)
    a, b = copies
    first: dict = {}
    second: dict = {}
    for t in tags:
        key, x, y = str(t.get("tag") or "").strip().upper(), float(t["x"]), float(t["y"])
        if _in_region(a, x, y):
            first.setdefault(key, []).append((x, y))
        elif _in_region(b, x, y):
            second.setdefault(key, []).append((x, y))
    shifts = [(q[0][0] - p[0][0], q[0][1] - p[0][1]) for k, p in first.items() for q in [second.get(k)] if q
              and len(p) == 1 and len(q) == 1]
    if len(shifts) < COPY_MIN_PAIRS:
        return None
    xs, ys = sorted(d[0] for d in shifts), sorted(d[1] for d in shifts)
    return xs[len(xs) // 2], ys[len(ys) // 2]


def tags_from_other_copy(rooms_geo: dict, copies: list, offset: tuple, tags: list) -> dict:
    """{candidate_id: tag} for rooms that hold no room number or name of their own: the one tag of the other copy that
    falls in the room moved onto that copy (the copies are the same plan, one shifted by ``offset``). Round 5 (live,
    A3-101): the floor plan's copy left its bath unlabelled, the bath was carried the neighbour's floor and the ceramic
    tile was lost; the finish plan's copy names it."""
    from shapely import affinity
    from shapely.geometry import Point
    out = {}
    a, b = copies
    for cid, g in rooms_geo.items():
        c = g.representative_point()
        if _in_region(a, c.x, c.y):
            moved, other = affinity.translate(g, offset[0], offset[1]), b
        elif _in_region(b, c.x, c.y):
            moved, other = affinity.translate(g, -offset[0], -offset[1]), a
        else:
            continue
        hits = {str(t["tag"]) for t in tags if _in_region(other, t["x"], t["y"]) and moved.contains(Point(t["x"], t["y"]))}
        if len(hits) == 1:
            out[cid] = hits.pop()
    return out


def copy_tag_counts(project_dir: Path, sheet_id: str, graph, copies: list) -> list:
    """How many of the schedule's room numbers each copy prints (names left out): the finish plan's copy prints them, a
    floor plan beside it often only names. The card opens on that copy. [0, 0] when nothing reads."""
    out = []
    for box in copies:
        try:
            tags = (sheet_index(project_dir, sheet_id, graph, box) or ([], [], {}))[0]
        except Exception:   # noqa: BLE001 - not known
            tags = []
        out.append(len({str(t["tag"]).strip().upper() for t in tags if t.get("source") != "name"}))
    return out


def _repeated_room_layout(rooms: list) -> list:
    """A conservative fallback for plans without repeated room numbers.

    A split or missed room can defeat a majority vote. Require clear paper, comparable
    floor area, aligned plan extents and at least three one-to-one room matches after
    translation. Only ask which view to use, never discard a room by inference.
    """
    data = []
    for room in rooms:
        box = _box(room.get("box"))
        try:
            sf = float(room.get("sf") or 0)
        except (ValueError, TypeError):
            continue
        if box and sf > 0:
            data.append((box, sf))
    if len(data) < 2 * COPY_MIN_PAIRS:
        return []
    for axis in (0, 1):
        ordered = sorted(data, key=lambda item: item[0][axis])
        reach = 0.0
        gaps = []
        for i, (box, _) in enumerate(ordered[:-1], 1):
            reach = max(reach, box[axis + 2])
            start = ordered[i][0][axis]
            if start - reach >= 4 * COPY_GAP and COPY_MIN_PAIRS <= i <= len(data) - COPY_MIN_PAIRS:
                gaps.append((start - reach, i, (reach + start) / 2))
        if not gaps:
            continue
        _, split, mid = max(gaps)
        left, right = ordered[:split], ordered[split:]
        totals = [sum(sf for _, sf in side) for side in (left, right)]
        if min(totals) < 0.85 * max(totals):
            continue
        def bounds(side):
            return [fn(b[k] for b, _ in side) for k, fn in enumerate((min, min, max, max))]
        a, b = bounds(left), bounds(right)
        shift = [b[k] - a[k] for k in (0, 1)]
        if any(abs(b[k + 2] - a[k + 2] - shift[k]) > COPY_GAP for k in (0, 1)):
            continue
        # Match translated corners, not room IDs (which can restart per view).
        free = list(right)
        matches = 0
        for box, sf in left:
            for j, (other, area) in enumerate(free):
                if abs(sf - area) > 0.03 * max(sf, area):
                    continue
                if all(abs(other[k] - box[k] - shift[k % 2]) <= COPY_GAP for k in range(4)):
                    free.pop(j)
                    matches += 1
                    break
        if matches >= max(COPY_MIN_PAIRS, COPY_SHARE * min(len(left), len(right))):
            cut = round(mid, 4)
            return ([[0, 0, cut, 1], [cut, 0, 1, 1]] if axis == 0 else
                    [[0, 0, 1, cut], [0, cut, 1, 1]])
    return []


def copies_worth_asking(copies: list, rooms: list) -> list:
    """[{box, count, sf}] per copy of a plan drawn twice with the run's rooms ({box, sf}) centred in each, when the model
    traced both: each copy holds COPY_MIN_PAIRS rooms or more and COPY_MIN_SHARE of the area; [] otherwise (one plan
    traced: there is no copy to choose). Fresh run 2026-12-16 (A2-101): "Right copy 1 rooms · 13 SF" was offered."""
    rooms = [r for r in rooms or [] if not r.get("held")]
    if not copies:
        copies = _repeated_room_layout(rooms)
    if len(copies) != 2:
        return []
    out = []
    for b in copies:
        inside = [r for r in rooms or [] if isinstance(r.get("box"), list) and len(r["box"]) == 4
                  and b[0] <= (r["box"][0] + r["box"][2]) / 2 <= b[2] and b[1] <= (r["box"][1] + r["box"][3]) / 2 <= b[3]]
        out.append({"box": b, "count": len(inside), "sf": round(sum(float(r.get("sf") or 0) for r in inside), 1),
                    "_area": sum(max(0.0, (r["box"][2] - r["box"][0]) * (r["box"][3] - r["box"][1])) for r in inside)})
    # the share by SF, or by the rooms' extent when no SF is known yet (a job not stored: round 4, live, the first run's
    # rooms had no SF and no copy was ever offered)
    weight = "sf" if sum(c["sf"] for c in out) > 0 else "_area"
    total = sum(c[weight] for c in out)
    if total <= 0 or any(c["count"] < COPY_MIN_PAIRS or c[weight] < COPY_MIN_SHARE * total for c in out):
        return []
    return [{k: v for k, v in c.items() if k != "_area"} for c in out]


FINISH_PLAN_TITLE = re.compile(r"\bFINISH(?:ES)?\s+PLAN\b", re.I)
NOT_A_TITLE = re.compile(r"\b(SCHEDULE|LEGEND|NOTES?|SEE|REFER|KEY)\b", re.I)


def finish_plan_copies(source_dir: Path, sheet_id: str, copies: list) -> list:
    """Per copy of a plan drawn twice: whether a title printed in it names a FINISH PLAN ("1 GROUND FLOOR FINISH PLAN"
    against "2 GROUND FLOOR PLAN"). The card opens on that copy. Round 5 (live, A3-101): both copies print the room
    numbers, so their count did not tell the finish plan from the floor plan and the card fell back to the copy with
    more rooms. [False, ...] when the page has no text."""
    try:
        lines = _room_name_lines(source_dir, sheet_id)
    except Exception:   # noqa: BLE001 - no text: no title
        return [False for _ in copies]
    out = []
    for box in copies:
        out.append(any(FINISH_PLAN_TITLE.search(text) and not NOT_A_TITLE.search(text)
                       and _in_region(box, (seg["x0"] + seg["x1"]) / 2, (seg["y0"] + seg["y1"]) / 2) for text, seg in lines))
    return out

