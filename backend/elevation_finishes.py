"""What the interior elevations say each room's walls get: the wall tile and its height, the paint above it, the trim at
its top. From the elevation sheets' own text, by position; no model.

Office Building A261A (2026-10-27): each restroom has four interior elevations titled "INTER. ELEV. - MEN A203 - (N)"; each
labels PAINT PTL-2 above, PWT-1 below a SCHULTER TOP TRIM (PTB-1) line, PTB-1 at the floor, and a vertical 4'-0"
dimension for the tile; the lavatory wall adds PWT-2 "TILE BEHIND". Asked for paint and wall tile, the assistant had no
height and placed nothing.
"""
from __future__ import annotations

import re

TITLE = re.compile(r"\b(?:INT(?:ER(?:IOR)?)?\.?\s*ELEV(?:ATION)?S?\.?|ELEVATION)\b[\s\-–—:]*(?P<name>.*?)\b(?P<room>[A-Z]?\d{3}[A-Z]?)\b"
                   r"(?:\s*[-–—]?\s*\((?P<wall>[NSEW])\))?", re.I)
DIM_FT = re.compile(r"^(\d{1,2})'$")
DIM_FULL = re.compile(r"(\d{1,2})\s*'\s*-?\s*(\d{1,2})\s*\"")
VIEW_W = 0.24       # an elevation view is at most this share of the sheet wide (four to a row on A261A)
VIEW_H = 0.24       # ... and drawn within this share of the sheet's height above its title


def _feet(words: list, i: int) -> float | None:
    """A dimension that starts at word i: "4'" (then "-", "0"" or "0") or "4' - 0"" in one word."""
    text = str(words[i][4])
    m = DIM_FULL.search(text)
    if m:
        return int(m.group(1)) + int(m.group(2)) / 12
    m = DIM_FT.match(text)
    if not m:
        return None
    inches = 0
    for w in words[i + 1:i + 4]:
        t = str(w[4]).strip().rstrip('"').strip("-– ")
        if t.isdigit():
            inches = int(t)
            break
    return int(m.group(1)) + inches / 12


def read(words: list, W: float, H: float, legend: dict) -> list[dict]:
    """[{room, wall, view, wall_tile: {code: height_ft | None}, paint: [code], trim: [code]}] per elevation view on a
    sheet. words: (x0, y0, x1, y1, text, ...) page points (plan_words.sheet_words)."""
    import floor_auto
    import plan_words
    lines = plan_words.lines(words)
    views = []
    for l in lines:
        m = TITLE.search(l["text"])
        if m and len(l["text"]) <= 80:
            views.append({"room": m.group("room").upper(), "wall": (m.group("wall") or "").upper(), "view": l["text"].strip(),
                          "tx": l["x0"], "ty": l["y0"], "x0": l["x0"] - 0.03 * W, "x1": l["x0"] + VIEW_W * W, "y1": l["y0"], "y0": l["y0"] - VIEW_H * H})
    out = []
    for v in views:
        inside = [(i, w) for i, w in enumerate(words) if v["x0"] <= (w[0] + w[2]) / 2 <= v["x1"] and v["y0"] <= w[1] <= v["y1"]]
        tile, paint, trim, heights = {}, [], [], []
        for i, w in inside:
            row = legend.get(floor_auto._norm(w[4]))
            if row and row.get("role") == "wall_tile":
                tile.setdefault(row["code"], None)
            elif row and row.get("role") == "paint":
                paint.append(row["code"])
            elif row and row.get("role") == "base" and any("TRIM" in str(x[4]).upper() or "SCHLUTER" in str(x[4]).upper()
                                                          or "SCHULTER" in str(x[4]).upper()
                                                          for _, x in inside if abs(x[1] - w[1]) <= 30):
                trim.append(row["code"])
            ft = _feet(words, i)
            # never a scale note's own numbers ("1/4" = 1'-0"" under each view)
            in_scale_note = any("=" in str(x[4]) for _, x in inside if abs(x[1] - w[1]) <= 3 and abs(x[0] - w[0]) <= 80)
            if ft and 1 <= ft <= 12 and not in_scale_note:
                heights.append(ft)
        if not (tile or paint):
            continue
        if tile and len(set(heights)) == 1:
            for code in tile:
                tile[code] = heights[0]
        out.append({"room": v["room"], "wall": v["wall"], "view": v["view"], "wall_tile": tile,
                    "paint": sorted(set(paint)), "trim": sorted(set(trim)), "heights": heights,
                    "ref": _view_ref(words, v)})
    return out


REF = re.compile(r"^[A-Z]{0,3}\d{1,3}[A-Z]?$")
REF_NEAR_TITLE = 160.0      # pt: a view's number bubble sits left of its title, on or just below its line
CALLOUT_NEAR = 48.0         # pt: a plan callout's view numbers sit round the elevation sheet number at its centre


def _view_ref(words: list, v: dict) -> str:
    """The view's number as its bubble prints it beside the title (Office Building A261A: "A13" left of "INTER. ELEV. - MEN A102 -
    (N)"), '' when none reads. The same number labels the plan's elevation callout, which is how a view finds its wall."""
    best, bd = "", None
    for w in words:
        t = str(w[4]).strip()
        if not REF.match(t):
            continue
        dx, dy = v["tx"] - w[2], w[1] - v["ty"]          # left of the title, on or just below its line
        if 0 <= dx <= REF_NEAR_TITLE and -15 <= dy <= 40:
            d = dx + abs(dy)
            if bd is None or d < bd:
                best, bd = t.upper(), d
    return best


def plan_callouts(words: list, sheet_numbers) -> dict:
    """{view number: (dx, dy)} the plan's interior elevation callouts give: each callout prints the elevation sheet's
    number with the view numbers round it, each on the side of the room it looks at (Office Building A461A: A261A with A18 above,
    A13 left, A9 right, A4 below). (dx, dy) is that side as a unit step on the page (y down). Independent of north."""
    keys = {re.sub(r"[^A-Z0-9]", "", str(s or "").upper()) for s in sheet_numbers or []} - {""}
    out: dict = {}
    if not keys:
        return out
    for w in words:
        if re.sub(r"[^A-Z0-9]", "", str(w[4]).upper()) not in keys:
            continue
        cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
        for x in words:
            t = str(x[4]).strip().upper()
            if x is w or not REF.match(t):
                continue
            dx, dy = (x[0] + x[2]) / 2 - cx, (x[1] + x[3]) / 2 - cy
            if (dx * dx + dy * dy) ** 0.5 > CALLOUT_NEAR or max(abs(dx), abs(dy)) < 4:
                continue
            step = (1 if dx > 0 else -1, 0) if abs(dx) >= abs(dy) else (0, 1 if dy > 0 else -1)
            out.setdefault(t, step)
    return out


def wall_directions(rooms: dict, callouts: dict) -> dict:
    """{room: {wall letter: (dx, dy)}}: each elevation's wall as a side of the room on the plan, from the callout that
    carries its view number; a wall whose callout does not read takes the side the same letter has in the set's other
    rooms when they all agree (one drawing convention per set: Office Building' plans put N on the left, E on top). Never assumes
    north is up."""
    votes: dict = {}
    out: dict = {}
    for room, r in rooms.items():
        for wall, ref in (r.get("refs") or {}).items():
            if wall and ref in callouts:
                out.setdefault(room, {})[wall] = callouts[ref]
                votes.setdefault(wall, set()).add(callouts[ref])
    convention = {wall: next(iter(s)) for wall, s in votes.items() if len(s) == 1}
    for room, r in rooms.items():
        for wall in r.get("walls") or ():
            if wall and wall not in out.get(room, {}) and wall in convention:
                out.setdefault(room, {})[wall] = convention[wall]
    return out


def by_room(views: list[dict]) -> dict:
    """{room: {"walls": {N,E,..}, "tile": {code: {"height": ft | None, "walls": {..}}}, "paint": {code}, "trim": {code},
    "views": [titles]}}."""
    rooms: dict = {}
    for v in views:
        r = rooms.setdefault(v["room"], {"walls": set(), "tile": {}, "paint": set(), "trim": set(), "views": [], "refs": {}})
        r["walls"].add(v["wall"])
        r["views"].append(v["view"])
        r["paint"].update(v["paint"])
        r["trim"].update(v["trim"])
        if v.get("ref") and v["wall"]:
            r["refs"].setdefault(v["wall"], v["ref"])
        for code, h in v["wall_tile"].items():
            t = r["tile"].setdefault(code, {"height": None, "walls": set(), "seen": []})
            t["walls"].add(v["wall"])
            t["seen"] += [h] if h else v.get("heights") or []
    for r in rooms.values():
        for t in r["tile"].values():
            seen = t.pop("seen")
            # the height most of the room's views dimension the tile to (a lavatory wall adds its own dimensions)
            t["height"] = max(set(seen), key=seen.count) if seen else None
    return rooms
