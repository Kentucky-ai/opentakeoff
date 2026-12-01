"""A room's floor stops at the transition line its drawings point at.

Live 2026-10-19, owner on Bank A-121 Manual Transactions 109 ("this over extended"): the floor model ran the carpet
room up through its open side to the tile beyond, past the solid line an FTS-3 transition tag points at (1'-0" off the
wall stub). About 50 SF of the open area's tile was booked as carpet. The line is a finish break drawn across an opening,
not a wall, so neither the straightening nor the exterior cut stops at it.

Per transition tag (TRANSITION, read from the page's text layer):

  * its arrow is a drawn stroke leaving the tag (one end within ARROW_NEAR_FT of the text, the other at least
    ARROW_MIN_FT out, at most ARROW_MAX_FT long);
  * the line it points at is a drawn stroke at least LINE_MIN_FT long, within TIP_FT of the arrow's tip and square to the
    arrow (RIGHT_DEG), joined with its collinear pieces. Dashed lines are pieces shorter than that and are never read;
  * a line with like lines (HATCH_LEN of its length) at one spacing on both sides is a floor pattern's line, never a
    transition (Chase T-402: an FTS-4 arrow ends on the tile pattern);
  * a room that line cuts into two parts (each at least MIN_PART_SF; the line runs on EXTEND_FT past its ends to reach
    the wall faces either side) keeps the part that holds a room number, else its larger part. The other part goes to
    the neighbouring room it shares the longest border with (at least MIN_SHARED_FT), and only when that neighbour
    stays one clean polygon. With no such neighbour the room stays as drawn.

Deterministic, no model call. Feet on the sheet unless named _norm.

    cut_sheet_rows(source_dir, sheet_id, rows, ft_per_pt) -> report (rows changed in place)
"""
from __future__ import annotations

import math
import re

TRANSITION = re.compile(r"^(?:FTS|TS|TR|TH|TRANS)-?\d{1,3}[A-Z]?$")
ROOM_NUMBER = re.compile(r"^\d{2,4}[A-Z]?$")
ARROW_NEAR_FT = 0.4     # the arrow leaves the tag's outline, which sits about 0.2 ft off the text
ARROW_MIN_FT = 0.5
ARROW_MAX_FT = 6.0
TIP_FT = 0.35           # the arrowhead's point reaches past the shaft
RIGHT_DEG = 15.0
LINE_MIN_FT = 2.0
SAME_LINE_FT = 0.03
EXTEND_FT = 0.3
MIN_PART_SF = 2.0
MIN_SHARED_FT = 1.0
HATCH_FT = (0.3, 3.0)   # a line with a like line at one spacing on BOTH sides is one of a pattern's lines (tile, plank)
HATCH_LEN = 0.8


def _unit(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    return (dx / L, dy / L, L) if L > 0 else (0.0, 0.0, 0.0)


def _box_dist(p, box) -> float:
    x0, y0, x1, y1 = box
    dx = max(x0 - p[0], 0.0, p[0] - x1)
    dy = max(y0 - p[1], 0.0, p[1] - y1)
    return math.hypot(dx, dy)


def transition_lines(tags: list, segs: list) -> list:
    """[(tag text, (x0, y0, x1, y1))]: the line each transition tag's arrow points at. ``tags`` = [(text, box in feet)];
    ``segs`` = drawn segments in feet."""
    from shapely.geometry import LineString, Point
    from shapely.strtree import STRtree
    lines = [LineString([(s[0], s[1]), (s[2], s[3])]) for s in segs]
    tree = STRtree(lines) if lines else None
    if tree is None:
        return []
    out = []
    cos_right = math.sin(math.radians(RIGHT_DEG))
    for text, box in tags:
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        near = Point(cx, cy).buffer(max(box[2] - box[0], box[3] - box[1]) / 2 + ARROW_MAX_FT)
        best = None
        for i in tree.query(near):
            s = segs[i]
            a, b = (s[0], s[1]), (s[2], s[3])
            da, db = _box_dist(a, box), _box_dist(b, box)
            if da > db:
                a, b, da, db = b, a, db, da
            ux, uy, L = _unit(a, b)
            if not (da <= ARROW_NEAR_FT and db >= ARROW_MIN_FT and L <= ARROW_MAX_FT):
                continue
            tip = Point(b)
            for j in tree.query(tip.buffer(TIP_FT)):
                t = segs[j]
                vx, vy, M = _unit(t[:2], t[2:])
                if M < LINE_MIN_FT or abs(vx * ux + vy * uy) > cos_right or lines[j].distance(tip) > TIP_FT:
                    continue
                d = lines[j].distance(tip)
                if best is None or d < best[0]:
                    best = (d, j)
        if best is not None:
            line = _joined(segs, best[1])
            if not _patterned(segs, line):
                out.append((text, line))
    return out


def _patterned(segs: list, line) -> bool:
    """Like lines at one spacing on both sides of ``line``: one of a floor pattern's lines."""
    ux, uy, L = _unit(line[:2], line[2:])
    nx, ny = -uy, ux
    c = line[0] * nx + line[1] * ny
    lo, hi = sorted((line[0] * ux + line[1] * uy, line[2] * ux + line[3] * uy))
    offs = []
    for t in segs:
        vx, vy, M = _unit(t[:2], t[2:])
        if M < HATCH_LEN * L or abs(vx * ux + vy * uy) < 0.999:
            continue
        o = t[0] * nx + t[1] * ny - c
        a, b = sorted((t[0] * ux + t[1] * uy, t[2] * ux + t[3] * uy))
        if HATCH_FT[0] <= abs(o) <= HATCH_FT[1] and min(b, hi) - max(a, lo) >= HATCH_LEN * L:
            offs.append(o)
    return any(o > 0 and any(abs(o + q) <= 0.05 for q in offs if q < 0) for o in offs)


def _joined(segs: list, k: int):
    """Segment k run on through its collinear touching pieces."""
    s = segs[k]
    ux, uy, _ = _unit(s[:2], s[2:])
    nx, ny = -uy, ux
    c = s[0] * nx + s[1] * ny
    lo, hi = sorted((s[0] * ux + s[1] * uy, s[2] * ux + s[3] * uy))
    pieces = []
    for t in segs:
        vx, vy, M = _unit(t[:2], t[2:])
        if M < 0.05 or abs(vx * ux + vy * uy) < 0.999:
            continue
        if abs(t[0] * nx + t[1] * ny - c) > SAME_LINE_FT or abs(t[2] * nx + t[3] * ny - c) > SAME_LINE_FT:
            continue
        pieces.append(tuple(sorted((t[0] * ux + t[1] * uy, t[2] * ux + t[3] * uy))))
    grown = True
    while grown:
        grown = False
        for a, b in pieces:
            if a <= hi + SAME_LINE_FT and b >= lo - SAME_LINE_FT and (a < lo or b > hi):
                lo, hi = min(lo, a), max(hi, b)
                grown = True
    return (lo * ux + c * nx, lo * uy + c * ny, hi * ux + c * nx, hi * uy + c * ny)


def _split(poly, line):
    from shapely.ops import split
    import floor_notches
    try:
        return [g for g in floor_notches._polys(split(poly, line)) if g.area > 0]
    except (ValueError, TypeError):
        return [poly]


def cut_polygons(polys: dict, cuts: list, numbers: list, trace=None) -> list:
    """Cut room polygons {k: Polygon} (feet) at transition lines, in place -> [{"from", "to", "sf", "tag"}].
    ``numbers`` = room-number word centres (feet)."""
    import shapely
    from shapely.geometry import LineString, Point
    from shapely.ops import unary_union
    import floor_notches
    moved = []
    for tag, (x0, y0, x1, y1) in cuts:
        ux, uy, L = _unit((x0, y0), (x1, y1))
        line = LineString([(x0 - ux * EXTEND_FT, y0 - uy * EXTEND_FT), (x1 + ux * EXTEND_FT, y1 + uy * EXTEND_FT)])
        for k in list(polys):
            p = polys[k]
            if p is None or not p.intersects(line):
                continue
            parts = _split(p, line)
            if len(parts) < 2:
                continue
            big = [g for g in parts if g.area >= MIN_PART_SF]
            if len(big) < 2:
                continue
            numbered = [g for g in parts if any(g.contains(Point(n)) for n in numbers)]
            keep = numbered[0] if len(numbered) == 1 else max(parts, key=lambda g: g.area)
            rest = unary_union([g for g in parts if g is not keep])
            for piece in floor_notches._polys(rest):
                if piece.area < MIN_PART_SF:
                    continue
                shared = []
                for j, q in polys.items():
                    if j == k or q is None:
                        continue
                    b = piece.boundary.intersection(q.buffer(0.05)).length
                    if b >= MIN_SHARED_FT:
                        shared.append((b, j))
                if not shared:
                    if trace is not None:
                        trace.append((tag, k, round(piece.area, 1), "no neighbour"))
                    continue
                _, j = max(shared)
                merged = floor_notches._polys(unary_union([polys[j], shapely.snap(piece, polys[j], 0.05)]))
                if len(merged) != 1:      # a hairline between the two: close it square, so no area is lost
                    merged = floor_notches._polys(unary_union(merged).buffer(0.02, join_style=2).buffer(-0.02, join_style=2))
                if len(merged) != 1 or not merged[0].is_valid:
                    if trace is not None:
                        trace.append((tag, k, round(piece.area, 1), "neighbour would split"))
                    continue
                rest_k = floor_notches._polys(polys[k].difference(piece))
                rest_k = max(rest_k, key=lambda g: g.area) if rest_k else None
                if rest_k is None or not rest_k.is_valid:
                    continue
                polys[k], polys[j] = rest_k, merged[0]
                moved.append({"from": k, "to": j, "sf": round(piece.area, 1), "tag": tag})
    return moved


def cut_rows(rows: list, cuts: list, numbers: list, fx: float, fy: float, trace=None) -> list:
    """cut_polygons on floor-model rows (verts_norm / holes_norm, normalized), in place -> report."""
    import shapely
    from shapely import affinity
    from shapely.geometry import Polygon
    import floor_notches
    polys = {}
    for k, r in enumerate(rows):
        v = r.get("verts_norm") or []
        if len(v) >= 3:
            try:
                p = Polygon([(x * fx, y * fy) for x, y in v], [[(x * fx, y * fy) for x, y in h] for h in r.get("holes_norm") or []])
                polys[k] = p if p.is_valid else None
            except (ValueError, TypeError):
                polys[k] = None
    before = {k: (p.area if p is not None else 0.0) for k, p in polys.items()}
    moved = cut_polygons(polys, cuts, numbers, trace)
    if not moved:
        return []
    changed = {m["from"] for m in moved} | {m["to"] for m in moved}
    new_rows = {}
    for k in changed:
        snapped = shapely.set_precision(affinity.scale(polys[k], 1 / fx, 1 / fy, origin=(0, 0)), 1e-6)
        parts = floor_notches._polys(snapped)
        if not parts:
            return []
        g = max(parts, key=lambda q: q.area)
        ext = [[round(x, 6), round(y, 6)] for x, y in list(g.exterior.coords)[:-1]]
        holes = [[[round(x, 6), round(y, 6)] for x, y in list(i.coords)[:-1]] for i in g.interiors]
        back = Polygon([(x * fx, y * fy) for x, y in ext], [[(x * fx, y * fy) for x, y in h] for h in holes])
        if not back.is_valid:
            return []      # all or nothing: a piece moved out of one room has to land in the other
        new_rows[k] = (ext, holes, back.area)
    for k, (ext, holes, area) in new_rows.items():
        r = rows[k]
        r["verts_norm"] = ext
        if holes:
            r["holes_norm"] = holes
        else:
            r.pop("holes_norm", None)
        delta = round(area - before[k], 1)
        if r.get("area_sf_model"):
            r["area_sf_model"] = round(float(r["area_sf_model"]) + delta, 2)
        tags = sorted({m["tag"] for m in moved if k in (m["from"], m["to"])})
        r["note"] = ((r.get("note") + "; ") if r.get("note") else "") + (
            f"{'cut back to' if delta < 0 else 'carried past'} the {'/'.join(tags)} transition line ({delta:+} SF)")
    return [{"index": rows[m["from"]].get("index"), "to": rows[m["to"]].get("index"), "sf": m["sf"], "tag": m["tag"]}
            for m in moved]


def cut_sheet_rows(source_dir, sheet_id: str, rows: list, ft_per_pt: float) -> list:
    """cut_rows for one sheet; [] (rows untouched) when the sheet has no text layer or no linework."""
    import glazing
    import sheet_image
    import floor_model_check
    if not rows or not ft_per_pt:
        return []
    words = floor_model_check.native_words(source_dir, sheet_id)
    tags = [w for w in words if TRANSITION.match(w["text"].strip())]
    if not tags:
        return []
    try:
        meta = sheet_image.extract_sheet_vectors(source_dir, sheet_id, crop=(0, 0, 0.001, 0.001))
        w, h = meta["page_pt"]
        fx, fy = w * ft_per_pt, h * ft_per_pt
        segs, flags, _, white = glazing._segments(source_dir, sheet_id, (0.0, 0.0, 1.0, 1.0), fx, fy)
    except (FileNotFoundError, IndexError, ValueError, OSError, KeyError):
        return []
    keep = ((flags & 3) == 0) & ~white        # no arcs, no clip paths, no white masks
    segs = segs[keep].tolist()
    ft = lambda b: (b[0] * fx, b[1] * fy, b[2] * fx, b[3] * fy)
    cuts = transition_lines([(t["text"].strip(), ft(t["bbox"])) for t in tags], segs)
    if not cuts:
        return []
    numbers = [((x["bbox"][0] + x["bbox"][2]) / 2 * fx, (x["bbox"][1] + x["bbox"][3]) / 2 * fy)
               for x in words if ROOM_NUMBER.match(x["text"].strip())]
    return cut_rows(rows, cuts, numbers, fx, fy)
