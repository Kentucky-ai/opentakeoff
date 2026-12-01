"""Wall finish areas drawn on an interior ELEVATION sheet: the tiled face of a wall (WT-1 to 4'-0" over the lavatory,
full height in the shower) taken off where the elevation draws it, as wall SF.

Live 2026-11-05, Coffee Shop: "WT-1 and WT-2 are drawn on the A610 interior elevations - trace the tiled area on each
elevation as a wall area". The assistant refused twice ("the wall-tile routine reads rooms off a floor plan; A610 is an
elevation sheet with no rooms") and offered an RFI for extents the set draws.

Two halves, no model:
  find     the finish tag's places on the sheet and, from each, the face it marks: the smallest rectangle of drawn lines
           around the tag's leader end (or the tag itself), at the sheet's scale. Candidates only; nothing is written.
  field    the tile itself: the coursing lines the tile is drawn with (a family of parallel strokes at one spacing),
           bounded by the line each edge course stops at (the top-of-tile line, the top of the base, an opening), as the
           union of the courses, measured at the view's own scale (the SCALE under the view's title). Every view a tag
           points into is reported with its total, and same-pattern fields no tag reaches are listed beside them.
  region   a tiled face's outline (corners on the elevation's lines, checked like every agent floor ring) becomes one
           SURFACE AREA run: its width along the floor line, at the height that gives the outline's area. Wall SF is
           width x height, the same measure wall_finish_takeoff's runs use, so it prices with the other wall tile.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

MIN_SIDE_FT = 1.0           # a face narrower or lower than this is a tag box or a trim line, not a tiled area
MAX_FACE_SF = 3000.0        # ...and one larger than this is the sheet border or a whole view frame
AXIS_TOL_PT = 0.6           # a stroke this close to level / plumb is horizontal / vertical
LEADER_REACH = 1.6          # a leader starts within this many tag heights of the tag
NUDGE_PT = 2.0              # a leader's far end is moved this far on, onto the face it points at


def ft_per_pt(units_per_px: float) -> float:
    """The canvas draws 2 px per PDF point; units_per_px is feet per canvas pixel."""
    return 2.0 * float(units_per_px)


def shoelace(verts: list) -> float:
    n = len(verts)
    return abs(sum(verts[i][0] * verts[(i + 1) % n][1] - verts[(i + 1) % n][0] * verts[i][1] for i in range(n))) / 2.0


def region_run(verts: list, W: float, H: float, units_per_px: float) -> dict:
    """One tiled face's outline (normalized [x, y], y down) -> {run, height_ft, width_ft, sf}: the run is the face's
    bottom edge from its leftmost to its rightmost corner (the floor line, or the top of the base), and height_ft is
    the face's area over that width, so run x height is exactly the outline's area (a stepped face keeps its SF)."""
    f = ft_per_pt(units_per_px)
    xs, ys = [p[0] for p in verts], [p[1] for p in verts]
    width_ft = (max(xs) - min(xs)) * W * f
    sf = shoelace([[p[0] * W * f, p[1] * H * f] for p in verts])
    if width_ft <= 0 or sf <= 0:
        raise ValueError("the outline has no width or no area")
    bottom = max(ys)
    return {"run": [[round(min(xs), 6), round(bottom, 6)], [round(max(xs), 6), round(bottom, 6)]],
            "width_ft": round(width_ft, 2), "height_ft": round(sf / width_ft, 3), "sf": round(sf, 2),
            "rect": abs(sf - width_ft * (max(ys) - min(ys)) * H * f) < 0.01 * sf}


def _axis_segments(segs) -> tuple[list, list]:
    """(horizontals [(y, x0, x1)], verticals [(x, y0, y1)]) in points from the page's strokes."""
    hs, vs = [], []
    for x0, y0, x1, y1 in segs:
        if abs(y1 - y0) <= AXIS_TOL_PT and abs(x1 - x0) > AXIS_TOL_PT:
            hs.append(((y0 + y1) / 2, min(x0, x1), max(x0, x1)))
        elif abs(x1 - x0) <= AXIS_TOL_PT and abs(y1 - y0) > AXIS_TOL_PT:
            vs.append(((x0 + x1) / 2, min(y0, y1), max(y0, y1)))
    return hs, vs


def enclosing_rect(px: float, py: float, hs: list, vs: list) -> tuple | None:
    """The smallest rectangle of drawn lines around (px, py): the nearest level line above and below that spans it,
    the nearest plumb line left and right that spans it. (x0, y0, x1, y1) in points, or None."""
    up = max((y for y, a, b in hs if y < py and a - 1 <= px <= b + 1), default=None)
    down = min((y for y, a, b in hs if y > py and a - 1 <= px <= b + 1), default=None)
    left = max((x for x, a, b in vs if x < px and a - 1 <= py <= b + 1), default=None)
    right = min((x for x, a, b in vs if x > px and a - 1 <= py <= b + 1), default=None)
    if None in (up, down, left, right):
        return None
    return left, up, right, down


def _tag_hits(words: list, code: str) -> list:
    """The finish tag's places on the sheet: one word that reads the code, or two neighbours that do ("WT-" "1")."""
    import floor_auto
    want = floor_auto._norm(code)
    out = []
    for i, w in enumerate(words):
        text = floor_auto._norm(w[4])
        if text == want:
            out.append(tuple(w[:4]))
        elif text and want.startswith(text) and i + 1 < len(words):
            nxt = words[i + 1]
            if floor_auto._norm(str(w[4]) + str(nxt[4])) == want and abs(nxt[1] - w[1]) < (w[3] - w[1]):
                out.append((min(w[0], nxt[0]), min(w[1], nxt[1]), max(w[2], nxt[2]), max(w[3], nxt[3])))
    return out


LEADER_HOPS = 3             # a leader drawn as a few joined strokes (level off the tag, then on the slant) is followed


def _follow(nx: float, ny: float, fx: float, fy: float, segs) -> tuple:
    """A leader stroke continued through the strokes joined end to end with it, while the way on is unambiguous
    (Coffee Shop A610: WT-1's leader runs level off the tag, then up on the slant to its dot in the tile)."""
    for _ in range(LEADER_HOPS):
        nxt = []
        for a0, b0, a1, b1 in segs:
            for (px, py), (qx, qy) in (((a0, b0), (a1, b1)), ((a1, b1), (a0, b0))):
                if abs(px - fx) <= 0.6 and abs(py - fy) <= 0.6 and math.hypot(qx - nx, qy - ny) > math.hypot(fx - nx, fy - ny) + 1:
                    nxt.append((qx, qy))
        if len(nxt) != 1:
            break
        nx, ny = fx, fy
        fx, fy = nxt[0]
    return nx, ny, fx, fy


def _leader_ends(box: tuple, segs, slanted_first: bool = False) -> list:
    """The far ends of strokes that start at the tag (its leader), nudged on along the stroke onto the face. With
    slanted_first, slanted strokes (a leader is drawn on the slant; the floor line a tag sits on is level) come first,
    nearest the tag's box first."""
    x0, y0, x1, y1 = box
    reach = LEADER_REACH * max(1.0, y1 - y0)
    out = []
    for a0, b0, a1, b1 in segs:
        for (nx, ny), (fx, fy) in (((a0, b0), (a1, b1)), ((a1, b1), (a0, b0))):
            near = (x0 - reach <= nx <= x1 + reach) and (y0 - reach <= ny <= y1 + reach)
            far_out = not (x0 - reach <= fx <= x1 + reach and y0 - reach <= fy <= y1 + reach)
            if near and far_out:
                if slanted_first:
                    nx, ny, fx, fy = _follow(nx, ny, fx, fy, segs)
                L = math.hypot(fx - nx, fy - ny) or 1.0
                end = (fx + (fx - nx) / L * NUDGE_PT, fy + (fy - ny) / L * NUDGE_PT)
                level = abs(fx - nx) <= AXIS_TOL_PT or abs(fy - ny) <= AXIS_TOL_PT
                # the tag's own leader starts at its box; a stacked tag's leader (FTB-2 under WT-2) starts further off
                gap = math.hypot(max(x0 - nx, 0.0, nx - x1), max(y0 - ny, 0.0, ny - y1))
                out.append(((level, round(gap, 1)) if slanted_first else (0, 0), len(out), end))
    return [end for _k, _i, end in sorted(out)]


# ── the tiled field ──────────────────────────────────────────────────────────────────────────────────────────────────
# Live 2026-11-06, Coffee Shop A610: a tag's leader box was the face (WT-1 25.58 LF x 6'-10" = 174 SF; WT-2 79.5 SF from one
# box, 139.3 from another; the estimator's key 193.76 and 167.80). The tile is drawn: its courses run edge to edge of the
# tiled field, around the pass-through window, up to the top-of-tile line and down to the top of the base. The field is
# the union of those courses, not the rectangle around a leader end.

HATCH_MIN_LINES = 4         # a coursing pattern is at least this many parallel lines at one spacing
HATCH_MAX_COURSE_FT = 2.5   # ...a course (or a joint) every 2'-6" or closer
MIN_COURSE_FT = 0.3         # a stroke shorter than this (a tick, a letter's stroke) is no course; a base's hatch is longer
SPACING_TOL = 0.15          # neighbours within 15% of the pattern's spacing are the same pattern
BRIDGE_FT = 1.5             # a course broken for less than this (a receptacle, a text mask, a dashed box) is one course
EDGE_REACH = 1.25           # an edge course reaches the boundary line within this many spacings of it
NEAR_SEED_FT = 1.0          # a leader end this close to a field points into it
WRAP_GAP_FT = 4.0           # a same-pattern field this close beside it, on the same floor line, is the same view's wall
MIN_FIELD_SF = 4.0
TITLE_REACH_PT = 240.0      # a view's title sits under it within this many points
_TITLE = re.compile(r"\bELEVATION\b|@", re.I)
_DIM = re.compile(r"^\d{1,2}'\s*-?\s*\d{1,2}(?:\s*\d/\d)?\"$")


def page_strokes(pv: dict) -> list:
    """[(x0, y0, x1, y1, style)] in points: the page's stroked segments (fills, clips and white masks left out), style =
    (stroke width, grey or black) so one pattern's lines are told from the walls and dimensions around them."""
    import numpy as np
    PW, PH = pv["W"], pv["H"]
    segs = (np.asarray(pv["segs"], dtype=np.float64).reshape(-1, 4) * np.array([PW, PH, PW, PH])).tolist()
    flags = pv.get("flags") or [0] * len(segs)
    widths = pv.get("widths") or [0.0] * len(segs)
    lum = pv.get("lum") or [0] * len(segs)
    out = []
    for i, (x0, y0, x1, y1) in enumerate(segs):
        if int(flags[i]) & 6 or int(lum[i]) >= 250:      # SEG_CLIP | SEG_FILLONLY; a white mask hides, it is no line
            continue
        # one pattern is drawn in several greys where the wall steps (Coffee Shop A610 view 1: the coffee-line tile at grey
        # 190, the pier at 120, the face behind the menu boards at 212): grey or black, not the exact grey
        out.append((x0, y0, x1, y1, (round(float(widths[i]), 2), "grey" if int(lum[i]) > 0 else "black")))
    return out


def _merge(ivs: list, gap: float) -> list:
    out: list = []
    for a, b in sorted(ivs):
        if out and a <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _cut(ivs: list, other: list) -> list:
    """ivs less other (both merged interval lists)."""
    out = []
    for a, b in ivs:
        x = a
        for c, d in other:
            if d <= x or c >= b:
                continue
            if c > x:
                out.append((x, c))
            x = max(x, d)
        if x < b:
            out.append((x, b))
    return out


def _meet(ivs: list, other: list) -> list:
    return [(max(a, c), min(b, d)) for a, b in ivs for c, d in other if min(b, d) > max(a, c)]


def _length(ivs: list) -> float:
    return sum(b - a for a, b in ivs)


def _courses(strokes: list, axis: str, bridge: float) -> list:
    """Level (axis 'h') or plumb ('v') strokes as courses [(c, merged intervals, style)], in a frame where the course
    runs along x (a plumb stroke is turned onto its side)."""
    groups: dict = {}
    for x0, y0, x1, y1, style in strokes:
        if axis == "v":
            x0, y0, x1, y1 = y0, x0, y1, x1
        if abs(y1 - y0) > AXIS_TOL_PT or abs(x1 - x0) <= AXIS_TOL_PT:
            continue
        groups.setdefault((style, round((y0 + y1) / 2 * 4)), []).append((min(x0, x1), max(x0, x1)))
    # one course per run of ink: a line at the same level in the next view, or past a window, is another course
    return [(k / 4, [iv], style) for (style, k), ivs in groups.items() for iv in _merge(ivs, bridge)]


def _patterns(courses: list, smax: float, min_len: float = 0.0) -> list:
    """Families of one style's courses at one regular spacing: [{style, spacing, lines: [(c, ivs)]}]. A course's
    neighbours are its nearest overlapping course above and below; neighbour pairs whose gaps agree within SPACING_TOL
    chain into one family (the top-of-tile line half a course above the last joint pairs at its own gap, alone, and
    stays a boundary). Courses shorter than min_len (a tick, a letter's stroke) take no part."""
    by_style: dict = {}
    for c, ivs, style in courses:
        if _length(ivs) >= min_len:
            by_style.setdefault(style, []).append((c, ivs))
    out = []
    for style, lines in by_style.items():
        lines.sort(key=lambda t: t[0])
        n = len(lines)
        if n < HATCH_MIN_LINES:
            continue
        lens = [_length(ivs) for _c, ivs in lines]
        pairs = set()
        for i in range(n):
            seen_below = False
            for j in range(i + 1, n):
                g = lines[j][0] - lines[i][0]
                if g > smax:
                    break
                if g >= 0.5 and _length(_meet(lines[i][1], lines[j][1])) >= 0.5 * min(lens[i], lens[j]):
                    if not seen_below:
                        pairs.add((i, j))          # i's nearest below
                        seen_below = True
            for j in range(i - 1, -1, -1):
                g = lines[i][0] - lines[j][0]
                if g > smax:
                    break
                if g >= 0.5 and _length(_meet(lines[i][1], lines[j][1])) >= 0.5 * min(lens[i], lens[j]):
                    pairs.add((j, i))              # i's nearest above
                    break
        edges = sorted((lines[j][0] - lines[i][0], i, j) for i, j in pairs)
        # the gaps, clustered: one cluster per spacing drawn on the sheet
        clusters: list = []
        for g, i, j in edges:
            if clusters and g - clusters[-1][0][0] <= SPACING_TOL * clusters[-1][0][0]:
                clusters[-1].append((g, i, j))
            else:
                clusters.append([(g, i, j)])
        for cl in clusters:
            if len(cl) < HATCH_MIN_LINES - 1:
                continue
            parent: dict = {}

            def root(k):
                parent.setdefault(k, k)
                while parent[k] != k:
                    parent[k] = parent[parent[k]]
                    k = parent[k]
                return k
            for _g, i, j in cl:
                parent[root(i)] = root(j)
            members: dict = {}
            for k in list(parent):
                members.setdefault(root(k), set()).add(k)
            for idx in members.values():
                if len(idx) >= HATCH_MIN_LINES:
                    gs = sorted(g for g, i, _j in cl if i in idx)
                    out.append({"style": style, "spacing": gs[len(gs) // 2], "lines": [lines[k] for k in sorted(idx)]})
    return out


def _field(pattern: dict, barriers: list) -> tuple:
    """(core, edges, open length) of one pattern's tiled field, frame: courses along x. core = the band between each
    course and its neighbour; edges = past the edge courses to the line the tile stops at (a barrier course within
    EDGE_REACH spacings: the top-of-tile line, the top of the base, the head of an opening); open = the edge length that
    found no line to stop at (left at the last course)."""
    from shapely.geometry import box
    from shapely.ops import unary_union
    s, lines = pattern["spacing"], pattern["lines"]
    core, edges, open_len = [], [], 0.0
    for c, ivs in lines:
        for sign in (-1, 1):            # -1: the course above (smaller y), +1: below
            nb = [(c2, iv2) for c2, iv2 in lines if 0.5 * s <= sign * (c2 - c) <= 1.5 * s]
            covered = _merge([iv for _c2, iv2 in nb for iv in iv2], 0.0)
            if sign > 0:
                for c2, iv2 in nb:
                    for a, b in _meet(ivs, iv2):
                        core.append(box(a, c, b, c2))
            for a, b in _cut(ivs, covered):
                if b - a < 0.5:
                    continue
                stop = None
                for y, (p, q) in barriers:
                    d = sign * (y - c)
                    if 0.2 < d <= EDGE_REACH * s and min(b, q) - max(a, p) >= 0.5 * (b - a):
                        stop = y if stop is None or abs(y - c) < abs(stop - c) else stop
                if stop is None:
                    open_len += b - a
                    continue
                edges.append(box(a, min(c, stop), b, max(c, stop)))
    return unary_union(core) if core else None, unary_union(edges) if edges else None, open_len


def _turn(geom, axis: str):
    if axis == "h" or geom is None:
        return geom
    from shapely.affinity import affine_transform
    return affine_transform(geom, [0, 1, 1, 0, 0, 0])       # (x, y) -> (y, x)


def tiled_fields(strokes: list, ft_per_pt_: float) -> list:
    """Every coursed (tiled) field on the page: [{poly (shapely, points), axis, spacing_pt, style, lines, open_pt}],
    one per connected piece. ft_per_pt_ sets what a course spacing and a bridged gap may be. An edge course's reach to
    its boundary never crosses into another pattern (the base's hatch below the tile's last course: Coffee Shop A610 view 1
    draws the top of the base at the tile's own course spacing)."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    smax = HATCH_MAX_COURSE_FT / ft_per_pt_
    bridge = BRIDGE_FT / ft_per_pt_
    found = []
    for axis in ("h", "v"):
        courses = _courses(strokes, axis, bridge)
        for pat in _patterns(courses, smax, MIN_COURSE_FT / ft_per_pt_):
            mine = {(c, tuple(ivs[0]), pat["style"]) for c, ivs in pat["lines"]}
            barriers = [(c, ivs[0]) for c, ivs, st in courses if (c, tuple(ivs[0]), st) not in mine]
            core, edges, open_len = _field(pat, sorted(barriers))
            if core is not None:
                found.append((pat, axis, _turn(core, axis), _turn(edges, axis), open_len))
    out = []
    for k, (pat, axis, core, edges, open_len) in enumerate(found):
        geom = core
        if edges is not None:
            # the other patterns' cores: not this tile's other joint direction (that one covers this core), a neighbour
            others = [c2 for j, (_p, _a, c2, _e, _o) in enumerate(found) if j != k
                      and c2.distance(core) < 1.0 and c2.intersection(core).area < 0.2 * min(c2.area, core.area)]
            geom = unary_union([core, edges.difference(unary_union(others)) if others else edges])
        geom = geom.buffer(0.25, join_style=2).buffer(-0.25, join_style=2).simplify(0.1)
        for poly in getattr(geom, "geoms", [geom]):
            if isinstance(poly, Polygon) and poly.area * ft_per_pt_ ** 2 >= MIN_FIELD_SF:
                out.append({"poly": poly, "axis": axis, "spacing_pt": pat["spacing"], "style": pat["style"],
                            "lines": len(pat["lines"]), "open_pt": open_len})
    return out


def _pieces(poly) -> list:
    """A field with openings in it (a window in the tile) as hole-free pieces, cut plumb through each opening: each
    piece is one outline a region can carry, its own area."""
    from shapely.geometry import LineString, Polygon
    from shapely.ops import split
    pieces, done = [poly], []
    for _ in range(64):
        if not pieces:
            break
        p = pieces.pop()
        if not p.interiors:
            done.append(p)
            continue
        hx0, _hy0, hx1, _hy1 = p.interiors[0].bounds
        x = (hx0 + hx1) / 2
        _x0, y0, _x1, y1 = p.bounds
        parts = [g for g in split(p, LineString([(x, y0 - 1), (x, y1 + 1)])).geoms if isinstance(g, Polygon) and g.area > 0.5]
        if len(parts) < 2:
            done.append(p)          # cannot cut it: carried whole (its SF is its area, holes left out)
            continue
        pieces.extend(parts)
    return done + pieces


def _text_lines(words: list, sx: float, sy: float) -> list:
    grouped: dict = {}
    for w in words:
        grouped.setdefault((w[5], w[6]) if len(w) > 6 else (round(w[1]), 0), []).append(w)
    out = []
    for ws in grouped.values():
        ws.sort(key=lambda w: w[0])
        out.append({"text": " ".join(str(w[4]) for w in ws), "x0": min(w[0] for w in ws) * sx,
                    "y0": min(w[1] for w in ws) * sy, "x1": max(w[2] for w in ws) * sx, "y1": max(w[3] for w in ws) * sy})
    return out


def view_of(lines: list, bounds: tuple) -> dict:
    """The view a drawn field belongs to, from the title printed under it: {title, scale, ft_per_pt} (any may be
    missing). Its SCALE line is the nearest one at or below the title, starting left of the field's right end."""
    import electrical_circuits
    x0, y0, x1, y1 = bounds
    below = [ln for ln in lines if y1 - 2 <= ln["y0"] <= y1 + TITLE_REACH_PT and ln["x0"] <= x1]
    # the view's title: an ELEVATION / '@' line in the tallest lettering under it (a note's "ELEVATIONS," is not), the
    # one starting nearest left of the field's right end (a face at the right of a wide view is still that view's)
    titles = sorted((ln for ln in below if _TITLE.search(ln["text"]) and "SCALE" not in ln["text"].upper()),
                    key=lambda ln: (-round(ln["y1"] - ln["y0"]), -ln["x0"], ln["y0"]))
    out: dict = {}
    anchor = y1
    if titles:
        out["title"] = titles[0]["text"][:120]
        anchor = titles[0]["y0"]
    scales = sorted((ln for ln in below if "SCALE" in ln["text"].upper() and ln["y0"] >= anchor - 4),
                    key=lambda ln: (round(ln["y0"]), -ln["x0"]))
    for ln in scales:
        f = electrical_circuits.scale_ft_per_pt(ln["text"])
        if f:
            out.update(scale=ln["text"].split(":", 1)[-1].strip()[:40], ft_per_pt=f)
            break
    return out


def _printed_dims(lines: list, bounds: tuple) -> list:
    """Feet-inch dimensions printed beside the field (its tile height is usually one of them)."""
    x0, y0, x1, y1 = bounds
    return sorted({ln["text"] for ln in lines if _DIM.match(ln["text"].strip())
                   and x0 - 60 <= (ln["x0"] + ln["x1"]) / 2 <= x1 + 60 and y0 - 30 <= (ln["y0"] + ln["y1"]) / 2 <= y1 + 30})


def _wraps(seed: dict, fields: list, f: float) -> list:
    """The tagged field and the same-pattern fields beside it on the same floor line (a wall wrapping a corner, a
    pier): chained within WRAP_GAP_FT."""
    gap = WRAP_GAP_FT / f
    same = [x for x in fields if x["axis"] == seed["axis"] and x["style"] == seed["style"]
            and abs(x["spacing_pt"] - seed["spacing_pt"]) <= SPACING_TOL * seed["spacing_pt"]]
    group = [seed]
    grew = True
    while grew:
        grew = False
        for x in same:
            if any(x is g for g in group):
                continue
            for g in group:
                gx0, gy0, gx1, gy1 = g["poly"].bounds
                xx0, xy0, xx1, xy1 = x["poly"].bounds
                if abs(xy1 - gy1) <= 1.0 / f and (xx0 - gx1 <= gap and gx0 - xx1 <= gap):
                    group.append(x)
                    grew = True
                    break
    return group


def _face_report(group: list, lines: list, f_sheet: float, PW: float, PH: float) -> dict:
    """One view's tiled field: its faces (hole-free outlines) with SF at the view's scale, and the total."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    union = unary_union([g["poly"] for g in group])
    bounds = union.bounds
    view = view_of(lines, bounds)
    f = view.get("ft_per_pt") or f_sheet
    faces = []
    for g in group:
        for p in _pieces(g["poly"]):
            px0, py0, px1, py1 = p.bounds
            sf = p.area * f * f
            w = (px1 - px0) * f
            faces.append({"verts_norm": [[round(x / PW, 6), round(y / PH, 6)] for x, y in list(p.exterior.coords)[:-1]],
                          "sf": round(sf, 2), "width_ft": round(w, 2), "height_ft": round(sf / w, 3) if w else 0.0})
    faces.sort(key=lambda x: min(v[0] for v in x["verts_norm"]))
    seed = group[0]
    holes = sum(Polygon(r).area for g in group for r in g["poly"].interiors)
    return {"view": view.get("title", ""), "scale": view.get("scale", ""),
            "scale_from": "the view title" if view.get("ft_per_pt") else "the sheet",
            **({"sheet_scale_differs": True} if view.get("ft_per_pt") and abs(view["ft_per_pt"] - f_sheet) > 0.02 * f_sheet
               else {}),
            "total_sf": round(sum(x["sf"] for x in faces), 2), "faces": faces,
            "openings_sf": round(holes * f * f, 2),
            "coursing": {"along": "level" if seed["axis"] == "h" else "plumb",
                         "spacing_in": round(seed["spacing_pt"] * f * 12, 1), "lines": sum(g["lines"] for g in group)},
            **({"open_edge_ft": round(sum(g["open_pt"] for g in group) * f, 1)} if any(g["open_pt"] for g in group) else {}),
            "printed_dims": _printed_dims(lines, bounds),
            "bounds_norm": [round(bounds[0] / PW, 5), round(bounds[1] / PH, 5), round(bounds[2] / PW, 5),
                            round(bounds[3] / PH, 5)]}


def _seed_field(points: list, fields: list, f: float):
    """The field a tag points into: one containing a leader end (level courses first), else the nearest within
    NEAR_SEED_FT; earlier points (slanted leaders) before later ones, the tag itself (the last point) last."""
    from shapely.geometry import Point
    best = None
    for rank, (px, py) in enumerate(points):
        pt = Point(px, py)
        for x in fields:
            d = x["poly"].distance(pt)
            if d * f <= NEAR_SEED_FT:
                key = (d > 0, rank, x["axis"] != "h", d)
                if best is None or key < best[0]:
                    best = (key, x)
    return best[1] if best else None


def find(source_dir: Path, sheet_id: str, code: str, units_per_px: float) -> dict:
    """{tags: [{at, field?, candidates: [{verts_norm, width_ft, height_ft, sf, from}]}], untagged_fields, sheet_w_pt,
    sheet_h_pt}: where the code is tagged on the elevation sheet, the whole tiled field of the view each tag points into
    (faces and total at the view's scale) and, as a fallback, the rectangle of lines around each leader end. Nothing is
    written."""
    import plan_words
    import sheet_image
    words, W, H = plan_words.sheet_words(Path(source_dir), sheet_id)
    pv = sheet_image._page_vectors(Path(source_dir), sheet_id, include_luminance=True)
    PW, PH = pv["W"], pv["H"]
    strokes = page_strokes(pv)
    segs = [s[:4] for s in strokes]
    sx, sy = PW / W if W else 1.0, PH / H if H else 1.0
    hs, vs = _axis_segments(segs)
    f = ft_per_pt(units_per_px) if units_per_px else 0.0
    fields = tiled_fields(strokes, f) if f else []
    lines = _text_lines(words, sx, sy)
    tags, used = [], []
    for box in _tag_hits(words, code):
        box = (box[0] * sx, box[1] * sy, box[2] * sx, box[3] * sy)
        seeds = [(p, "the tag's leader") for p in _leader_ends(box, segs)]
        seeds.append((((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), "the tag"))
        found, seen = [], set()
        for (px, py), why in seeds:
            r = enclosing_rect(px, py, hs, vs)
            if r is None:
                continue
            key = tuple(round(v, 1) for v in r)
            if key in seen:
                continue
            seen.add(key)
            w_ft, h_ft = (r[2] - r[0]) * f, (r[3] - r[1]) * f
            # the tag's own box: drawn around the letters, not a face
            if f and (w_ft < MIN_SIDE_FT or h_ft < MIN_SIDE_FT or w_ft * h_ft > MAX_FACE_SF):
                continue
            if r[0] <= box[0] and r[2] >= box[2] and r[1] <= box[1] and r[3] >= box[3] and why == "the tag" and found:
                continue        # the tag's face is already found through its leader
            verts = [[r[0] / PW, r[1] / PH], [r[2] / PW, r[1] / PH], [r[2] / PW, r[3] / PH], [r[0] / PW, r[3] / PH]]
            found.append({"verts_norm": [[round(x, 6), round(y, 6)] for x, y in verts], "from": why,
                          **({"width_ft": round(w_ft, 2), "height_ft": round(h_ft, 2), "sf": round(w_ft * h_ft, 2)} if f else {})})
        tag = {"at": [round((box[0] + box[2]) / 2 / PW, 5), round((box[1] + box[3]) / 2 / PH, 5)]}
        ends = _leader_ends(box, segs, slanted_first=True) + [((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)]
        seed = _seed_field(ends, fields, f) if fields else None
        if seed is not None:
            group = _wraps(seed, fields, f)
            twin = next((i for i, t in enumerate(tags) if any(g is u for g in group for u in t.get("_group", []))), None)
            if twin is not None:
                tag["field"] = {"same_as_tag": twin}         # a second tag on the same view's field: counted once
            else:
                tag["field"] = _face_report(group, lines, f, PW, PH)
                tag["_group"] = group
                used.extend(group)
        tag["candidates"] = found[:3]
        tags.append(tag)
    # the same coursing, drawn where no tag of this code points: maybe the same finish, maybe another (the legend says)
    untagged = []
    sigs = [(t["_group"][0]["axis"], t["_group"][0]["style"], t["_group"][0]["spacing_pt"]) for t in tags if t.get("_group")]
    rest = [x for x in fields if not any(x is u for u in used)
            and any(x["axis"] == a and x["style"] == st and abs(x["spacing_pt"] - sp) <= SPACING_TOL * sp for a, st, sp in sigs)]
    while rest:
        group = _wraps(rest[0], rest, f)
        rep = _face_report(group, lines, f, PW, PH)
        untagged.append({k: rep[k] for k in ("view", "scale", "total_sf", "bounds_norm", "printed_dims")})
        rest = [x for x in rest if not any(x is g for g in group)]
    for t in tags:
        t.pop("_group", None)
    return {"tags": tags, "untagged_fields": untagged[:12], "sheet_w_pt": PW, "sheet_h_pt": PH}


# ── step 2 helpers ───────────────────────────────────────────────────────────────────────────────────────────────────

def sheet_lines(source_dir: Path, sheet_id: str) -> list:
    """The sheet's text lines in page points (for view_of)."""
    import plan_words
    import sheet_image
    words, W, H = plan_words.sheet_words(Path(source_dir), sheet_id)
    PW, PH, _rot = sheet_image.sheet_page_pt(Path(source_dir), sheet_id)
    return _text_lines(words, PW / W if W else 1.0, PH / H if H else 1.0)


def bounds_pt(verts: list, W: float, H: float) -> tuple:
    xs, ys = [p[0] * W for p in verts], [p[1] * H for p in verts]
    return min(xs), min(ys), max(xs), max(ys)


def at_view_scale(run: dict, view_ft_per_pt: float | None, ft_per_pt: float) -> dict:
    """region_run's measure at the view's own scale when its title prints one that differs from the sheet's (a detail
    at 1/2" on a 1/4" sheet): {sf, width_ft, height_ft, height_ft_run, view_scale}. height_ft_run is the height the
    run carries so the canvas's width (at the sheet's scale) x height gives the view's SF."""
    if not view_ft_per_pt or abs(view_ft_per_pt - ft_per_pt) <= 0.02 * ft_per_pt:
        return {"sf": run["sf"], "width_ft": run["width_ft"], "height_ft": run["height_ft"], "height_ft_run": run["height_ft"]}
    k = view_ft_per_pt / ft_per_pt
    sf = round(run["sf"] * k * k, 2)
    width = round(run["width_ft"] * k, 2)
    return {"sf": sf, "width_ft": width, "height_ft": round(sf / width, 3) if width else 0.0,
            "height_ft_run": round(sf / run["width_ft"], 3) if run["width_ft"] else 0.0, "view_scale": True}


def same_ring(a: list, b: list, tol: float = 1e-5) -> bool:
    """The same outline (same corners in the same order, any start)."""
    if not isinstance(a, list) or not isinstance(b, list) or len(a) != len(b) or not a:
        return False
    n = len(a)
    for k in range(n):
        if all(abs(a[i][0] - b[(i + k) % n][0]) <= tol and abs(a[i][1] - b[(i + k) % n][1]) <= tol for i in range(n)):
            return True
    return False


def rings_overlap(a: list, b, W: float, H: float, frac: float = 0.05) -> bool:
    """Two face outlines (normalized) cover the same wall: their overlap is more than frac of the smaller one."""
    from shapely.geometry import Polygon
    if not isinstance(b, list) or len(b) < 3 or len(a) < 3:
        return False
    try:
        pa = Polygon([(x * W, y * H) for x, y in a]).buffer(0)
        pb = Polygon([(x * W, y * H) for x, y in b]).buffer(0)
    except (TypeError, ValueError):
        return False
    small = min(pa.area, pb.area)
    return small > 0 and pa.intersection(pb).area > frac * small
