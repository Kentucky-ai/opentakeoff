"""Finish zones inside one room: where the plan draws a finish change across a space, split the room along it.

Live 2026-10-20, Retail Store A3.1: SALES AREA 101 is tile in bands across the store, each band labeled on the plan
("TILE / CT-3", "TILE / CT-4", "TILE / CT-2") and hatched its own way (CT-4 with x marks over the grid, CT-2 the plain
grid). The floor model returns the space as one room, so one finish was carried over all of it.

A room is split only when the plan itself says so, read deterministically from the sheet's own text and linework:

  1. two or more DIFFERENT floor codes are printed inside the room, each with a floor material word stacked on or
     beside it (TILE, CARPET, LVT ...), so a wall or paint code (PT-1 on a wall callout) never splits a floor;
  2. the labels line up across the room (side by side: the zones run across x; stacked: across y);
  3. between two neighbouring labels the hatch changes: the room is sliced into thin strips across that axis, each strip
     counts its short strokes by direction, and the cut goes where the left and right profiles differ most. A drawn line
     across the room within SNAP_FT of that place (a transition line, the hatch's own edge) is taken instead;
  4. no clear change (the profiles on both sides alike) means no cut: the labels may be notes, not zones.

Each piece takes the code printed inside it. Page fractions of the sheet as shown (verts_norm, the words' boxes, the
page vectors), feet only for the tolerances. No model call.

    zones(room_verts_norm, words, segs_norm, page_w_pt, page_h_pt, ft_per_pt) -> [{"code", "verts_norm"}] or []
"""
from __future__ import annotations

import math
import re

# a finish code: hyphenated ("CT-4", "PT-10") or one or two digits ("CPT1", "T10"); never a sheet number ("A600")
CODE = re.compile(r"^[A-Z]{1,4}-\d{1,3}[A-Z]?$|^[A-Z]{1,4}\d{1,2}[A-Z]?$")
# the material word stacked with a floor code; never FLOOR itself ("AT FLOOR", "SEE FLOOR PATTERN A600" are notes)
FLOOR_WORDS = frozenset({"TILE", "CARPET", "CPT", "LVT", "LVP", "VCT", "VINYL", "RESILIENT", "RUBBER", "WOOD", "CONC",
                         "CONCRETE", "EPOXY", "TERRAZZO", "SEALED", "POLISHED", "STONE", "QUARRY", "SHEET", "PORCELAIN",
                         "CERAMIC", "LAMINATE", "MARBLE", "SLATE"})
STRIP_FT = 0.5           # strip width across the split axis
MARK_PT = 8.0            # a stroke this short (points) is a hatch mark (an x, a dot, a dash)
MIN_CONTRAST = 0.6       # the two sides' mark profiles must differ by this share of their total, or there is no change
SNAP_FT = 0.5            # a drawn line across the room this close to the hatch edge is the boundary
MIN_PIECE_SF = 15.0      # a smaller piece is a label box or a sliver, not a zone


def floor_labels(room, words: list[dict], floor_codes: set | None = None) -> list[dict]:
    """[{code, x, y}] for each floor code printed inside the room with a floor material word stacked on or beside it, or
    whose code the sheet's own room-finish schedule names as a FLOOR code (floor_codes). Live 2026-11-01, Office Building finish
    plan: the callout stacks read "PTL-1 / WD-1 / CPT-2" with no material word, so the break room and the collaborative area
    (CPT-2) were never split from the LVT-1 corridor they open onto and carried LVT."""
    from shapely.geometry import Point
    inside = []
    for w in words:
        b = w.get("bbox") or []
        if len(b) != 4:
            continue
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if room.contains(Point(cx, cy)):
            inside.append((str(w.get("text") or "").strip().upper(), cx, cy, b[3] - b[1], b))
    out = []
    for text, cx, cy, h, b in inside:
        if not CODE.match(text) or not re.search(r"\d", text):
            continue
        near = [t for t, x, y, hh, bb in inside if t.strip(".,:;") in FLOOR_WORDS and abs(y - cy) <= 2.6 * max(h, hh)
                and abs(x - cx) <= 6 * max(h, hh) + (bb[2] - bb[0])]
        if near or (floor_codes and text in floor_codes):
            out.append({"code": text, "x": cx, "y": cy, "h": h})
    return out


def _marks(segs_norm, room, W: float, H: float):
    """Hatch marks inside the room's box: (x, y, direction bin) per short stroke, page fractions."""
    x0, y0, x1, y1 = room.bounds
    out = []
    for a, b, c, d in segs_norm:
        mx, my = (a + c) / 2, (b + d) / 2
        if not (x0 <= mx <= x1 and y0 <= my <= y1):
            continue
        dx, dy = (c - a) * W, (d - b) * H
        if math.hypot(dx, dy) > MARK_PT:
            continue
        ang = math.degrees(math.atan2(dy, dx)) % 180
        out.append((mx, my, int(((ang + 22.5) % 180) // 45)))          # 0 horizontal, 1 /, 2 vertical, 3 \
    return out


def _profile(marks, axis: int, lo: float, hi: float, step: float, room, other_lo: float, other_hi: float):
    """Per strip from lo to hi along axis: mark counts by direction, per unit of the room's depth in that strip."""
    n = max(1, int(math.ceil((hi - lo) / step)))
    rows = [[0.0, 0.0, 0.0, 0.0] for _ in range(n)]
    for m in marks:
        p = m[axis]
        if lo <= p < hi:
            rows[min(n - 1, int((p - lo) / step))][m[2]] += 1
    return rows


def _cut_between(a: dict, b: dict, axis: int, marks, room, step: float):
    """The place between two labels where the mark profile changes most, or None when it does not change clearly."""
    lo, hi = sorted((a["xy"][axis], b["xy"][axis]))
    rows = _profile(marks, axis, lo, hi, step, room, 0, 0)
    if len(rows) < 4:
        return None
    best, best_k = 0.0, None
    for k in range(2, len(rows) - 1):
        left = [sum(r[i] for r in rows[:k]) / k for i in range(4)]
        right = [sum(r[i] for r in rows[k:]) / (len(rows) - k) for i in range(4)]
        total = sum(left) + sum(right)
        if total <= 0:
            continue
        contrast = sum(abs(left[i] - right[i]) for i in range(4)) / total
        if contrast > best:
            best, best_k = contrast, k
    if best_k is None or best < MIN_CONTRAST:
        return None
    # The profile's step only says which strip; the hatch's own edge is exact: the last mark of the denser side, plus half
    # its mark spacing (a hatch stops half a pattern short of its boundary). Ties past the edge (all-empty strips) land
    # anywhere in the empty side, so the edge, not the strip, is the cut.
    cut = lo + best_k * step
    left = [sum(r[i] for r in rows[:best_k]) / best_k for i in range(4)]
    right = [sum(r[i] for r in rows[best_k:]) / (len(rows) - best_k) for i in range(4)]
    dense_left = sum(left) >= sum(right)
    dense = left if dense_left else right
    bins = {i for i in range(4) if dense[i] >= 0.25 * sum(dense)}          # the hatch's own mark directions (an x: / and \)
    side = sorted({round(m[axis], 5) for m in marks if m[2] in bins and lo <= m[axis] <= hi
                   and ((m[axis] < cut) if dense_left else (m[axis] > cut))})
    if len(side) >= 2:
        gaps = sorted(b - a for a, b in zip(side, side[1:]) if b - a > 1e-6)
        half = gaps[len(gaps) // 2] / 2 if gaps else 0.0
        edge = side[-1] + half if dense_left else side[0] - half
        if lo < edge < hi:
            cut = edge
    return cut


LINE_CONTRAST = 0.4      # a hatch change this clear, with a drawn line across the room at the edge, is a zone boundary
LINE_SPAN = 0.4          # that line spans at least this share of the room across the axis (an opening's width, not the room's)


def _cut_whole(axis: int, marks, room, step: float, lo: float, hi: float, segs_norm, W: float, H: float, ft_per_pt: float):
    """The clearest hatch change across the WHOLE room along axis, accepted only when a drawn line crosses the room there
    (within SNAP_FT) and the contrast clears LINE_CONTRAST. None otherwise."""
    other_lo, other_hi = (room.bounds[1], room.bounds[3]) if axis == 0 else (room.bounds[0], room.bounds[2])
    rows = _profile(marks, axis, lo, hi, step, room, other_lo, other_hi)
    if len(rows) < 4:
        return None
    best, best_k = 0.0, None
    for k in range(2, len(rows) - 1):
        left = [sum(r[i] for r in rows[:k]) / k for i in range(4)]
        right = [sum(r[i] for r in rows[k:]) / (len(rows) - k) for i in range(4)]
        total = sum(left) + sum(right)
        if total <= 0:
            continue
        contrast = sum(abs(left[i] - right[i]) for i in range(4)) / total
        if contrast > best:
            best, best_k = contrast, k
    if best_k is None or best < LINE_CONTRAST:
        return None
    cut = lo + best_k * step
    # the transition line is as long as the opening it closes, not the whole room (Office Building: 17 ft across a 31 ft room)
    snapped = _snap(cut, axis, segs_norm, room, W, H, ft_per_pt, min_span=LINE_SPAN)
    return snapped if snapped != cut else None      # no drawn line at the edge: the hatch alone is not enough here


def _snap(cut: float, axis: int, segs_norm, room, W: float, H: float, ft_per_pt: float, min_span: float = 0.6):
    """A drawn line across the room near the cut (perpendicular to the split axis, spanning most of the room)."""
    x0, y0, x1, y1 = room.bounds
    span = (y1 - y0) if axis == 0 else (x1 - x0)
    tol = SNAP_FT / ft_per_pt / (W if axis == 0 else H)
    best = None
    for a, b, c, d in segs_norm:
        if axis == 0 and abs(a - c) * W < 1.0 and abs(a - cut) <= tol and abs(d - b) >= min_span * span:
            pos = (a + c) / 2
        elif axis == 1 and abs(b - d) * H < 1.0 and abs(b - cut) <= tol and abs(c - a) >= min_span * span:
            pos = (b + d) / 2
        else:
            continue
        if best is None or abs(pos - cut) < abs(best - cut):
            best = pos
    return best if best is not None else cut


def zones(room_verts_norm, words: list[dict], segs_norm, page_w_pt: float, page_h_pt: float, ft_per_pt: float,
          holes_norm=None, floor_codes: set | None = None) -> list[dict]:
    """The room split into the finish zones the plan draws: [{code, verts_norm, holes_norm?, sf}], or [] when the plan
    draws none. The room's cutouts (columns, chases) stay cut out of the piece that holds them."""
    from shapely.geometry import Polygon, box
    try:
        room = Polygon(room_verts_norm, holes_norm or None).buffer(0)
    except (TypeError, ValueError):
        return []
    if room.is_empty or not ft_per_pt:
        return []
    labels = floor_labels(room, words, floor_codes)
    by_code: dict = {}
    for lab in labels:
        by_code.setdefault(lab["code"], lab)
    if len(by_code) < 2:
        return []
    labs = [{"code": c, "xy": (v["x"], v["y"])} for c, v in by_code.items()]
    xs = [l["xy"][0] for l in labs]
    ys = [l["xy"][1] for l in labs]
    axis = 0 if (max(xs) - min(xs)) * page_w_pt >= (max(ys) - min(ys)) * page_h_pt else 1
    labs.sort(key=lambda l: l["xy"][axis])
    W, H = page_w_pt, page_h_pt
    step = STRIP_FT / ft_per_pt / (W if axis == 0 else H)
    marks = _marks(segs_norm, room, W, H)
    cuts = []
    lo_r, hi_r = (room.bounds[0], room.bounds[2]) if axis == 0 else (room.bounds[1], room.bounds[3])
    for a, b in zip(labs, labs[1:]):
        cut = _cut_between(a, b, axis, marks, room, step)
        if cut is None:
            # Labels printed near each other (a callout stack by the door; Office Building 2026-11-01: LVT-1 and CPT-2 25 pt
            # apart in a 30 ft room) leave no room between them for the hatch to change. Search the whole room along the
            # axis instead, and take the cut only where a drawn line crosses the room at the contrast edge: the plan's own
            # transition line. The contrast bar is lower there (LINE_CONTRAST) because the line, not the hatch, decides.
            cut = _cut_whole(axis, marks, room, step, lo_r, hi_r, segs_norm, W, H, ft_per_pt)
            if cut is None:
                return []
            cuts.append(cut)
            continue
        cuts.append(_snap(cut, axis, segs_norm, room, W, H, ft_per_pt))
    x0, y0, x1, y1 = room.bounds
    edges = [x0 - 1 if axis == 0 else y0 - 1] + cuts + [x1 + 1 if axis == 0 else y1 + 1]
    sf_per = (W * ft_per_pt) * (H * ft_per_pt)
    out = []
    for lab, lo, hi in zip(labs, edges, edges[1:]):
        cutter = box(lo, y0 - 1, hi, y1 + 1) if axis == 0 else box(x0 - 1, lo, x1 + 1, hi)
        piece = room.intersection(cutter)
        parts = [g for g in getattr(piece, "geoms", [piece]) if g.geom_type == "Polygon" and not g.is_empty]
        for g in parts:
            if g.area * sf_per < MIN_PIECE_SF:
                continue
            ring = lambda r: [[round(x, 6), round(y, 6)] for x, y in list(r.coords)[:-1]]  # noqa: E731
            out.append({"code": lab["code"], "verts_norm": ring(g.exterior), "sf": round(g.area * sf_per, 1),
                        **({"holes_norm": [ring(h) for h in g.interiors]} if g.interiors else {})})
    return out if len({p["code"] for p in out}) >= 2 else []
