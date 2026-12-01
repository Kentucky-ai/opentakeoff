"""Put floor-model room edges on the drawn linework, straight.

Live 2026-10-18, Office Finance Center AE-102: the floor model returns raster outlines. Along the chief offices' storefront
fronts the edge slanted from one end of the storefront to the other instead of running on its face, every straight wall
carried a vertex every foot or two, and 200.14 lost a corner along a herringbone hatch line. owner: "still wish there
was somwthing we could do about the lines being more accurate and straight".

Per room outline, after the notch fill:

  1. drop the vertices that only wobble (Douglas-Peucker at SIMPLIFY_FT);
  2. an edge within AXIS_DEG of horizontal / vertical goes onto the drawn stroke parallel to it that covers the most of its
     run within SNAP_FT (the wall face, storefront face, seal line the model was tracing). With no stroke under it, an edge
     that is only a hair off axis (STRAIGHT_DEG) is made exactly axis at its own mean; anything else is left alone;
  3. corners are rebuilt from the lines of the edges that meet there, so a corner sits exactly where two faces cross;
     a step between two parallel faces stays a step;
  4. a short slanted edge (at most CHAMFER_FT) between two locked faces whose own strokes run to the corner they would
     make is a corner the model cut along hatch: it is squared to that corner.

A room is only changed when the result is a valid polygon whose area moved by no more than MOVE_FT x its perimeter and that
does not grow into another room; otherwise it stays as the model drew it. Hole rings get the same treatment; diagonal walls and curves are not touched.

    straighten_sheet_rows(source_dir, sheet_id, rows, ft_per_pt) -> report (rows changed in place)
"""
from __future__ import annotations

import math
import os
import re

SIMPLIFY_FT = 0.15      # a vertex within ~2" of the line through its neighbours is a wobble, not a corner
# Floor-model rooms keep the stroke CENTRELINE. Measured 2026-11-20 (evals/mcp-workflow-bench/model_faces_proxy.py, a proxy
# of model outlines against the 19 estimator references): the face snap fixed the single-line-wall control (+1.67% -> 0)
# but moved the real sheets' rooms away from the references (mean |error| 0.96% -> 1.45%, within 0.75%: 58 -> 41 of 100).
MODEL_FACES = False
# Agent rings that miss the linework (main._straighten_agent_floors), measured 2026-11-20 on 19 estimator references
# offset 0.12-0.3 ft (evals/mcp-workflow-bench/agent_snap_proxy.py): a tighter snap only made it worse; the face on the
# room's side (nearest the ring's centroid) and a wider area guard helped (mean |error| 10.30% -> 9.94%, within 0.75%:
# 6 -> 12 of 100). Most such rings still cannot be put right from the drawing alone: those are flagged for review
# (off_line_in), never reshaped silently.
AGENT_SNAP_FT = None    # None: SNAP_FT (0.25 / 0.2 / 0.15 measured worse)
AGENT_ROOM_SIDE = True
AGENT_MOVE_FT = 0.35    # the area guard for agent rings (MOVE_FT is the model rooms')
AGENT_ON_FT = 0.05      # an agent edge is ON a stroke within half its width plus this (ON_FT 0.1 let a ring traced
#                         2-3" past a thick single line, or on a wall's far face, pass as drawn)
AXIS_DEG = 10.0         # an edge this close to horizontal / vertical may lock to an axis stroke
STRAIGHT_DEG = 3.0      # with no stroke under it, only an edge this close to an axis is squared at its mean
SNAP_FT = 0.4           # how far an edge may move onto a stroke (~5"; the model's raster error is ~1-3")
COVER_FRAC = 0.4        # the stroke(s) at one offset must run along this share of the edge
ON_FT = 0.1             # an edge this close (~1") to a drawn line along ON_COVER_FRAC of it is already on it: it stays
ON_COVER_FRAC = 0.15
SEAL_SPREAD_FT = 0.04   # an edge straighter than this (1/2") that runs inside a wall is a seal, never moved to a face
WALL_MAX_FT = 1.2       # the two faces of one wall (or a storefront / door frame band) are no farther apart than this
MIN_EDGE_FT = 0.4       # shorter edges take their line from their neighbours
STROKE_MIN_FT = 0.3     # strokes shorter than this are text / hatch ticks
STROKE_AXIS_DEG = 0.5
SAME_LINE_FT = 0.03     # two locked edges this close are one face
DASH_MIN_PIECES = 4     # this many short broken pieces at one offset is a dash pattern, not a wall face
DASH_MAX_FT = 3.0
JOG_FT = 0.3            # two drawn lines this close (<4") along one wall are one face; a 4" column wrap is wider and stays
JOG_LINK_FT = 0.6       # the short connector(s) the outline used to hop between them
OPENING_FT = 1.8        # an undrawn stretch of a face this long is a door / cased opening: the edge keeps its seal there
CHAMFER_FT = 3.0
CORNER_REACH_FT = 0.5   # a face's strokes must run to within this of the corner they make
TOOTH_FT = 1.2          # a slanted edge shorter than this is a tooth the model bit into a floor hatch (Office Building A206)
TOOTH_RUN_EDGE_FT = 3.0 # the flats between teeth along one wall are shorter than this
TOOTH_BAND_FT = 0.6     # the teeth of one run stay within this (~7") of the wall face they run along
TOOTH_MIN_RUN_FT = 0.5     # one tooth beside a symbol counts too (Office Building A214, at the PTL-2 accent arrow)
TOOTH_COVER_FRAC = 0.5  # the face stroke(s) run along this share of the toothed stretch
MOVE_FT = 0.25          # |area change| <= MOVE_FT * perimeter, or the room is left as drawn
GROW_CORNERS, GROW_RATIO = 8, 1.5   # a straightened ring may gain at most this many corners (or 50%): more is snapping to hatch
OVERLAP_SF = 0.5
SLIVER_SF = 20.0        # a floor piece smaller than this is never the neighbour that stops a room straightening, and when the
                        # straightened room covers it (COVERED_FRAC) it was the model's hatch fragment in a swing zone: dropped
COVERED_FRAC = 0.9
OVERLAP_FRAC = 0.1      # ... or a tenth of what the room gained: a sliver next door is not a reason to keep the saw-tooth
SCALLOP_EDGE_FT = 3.2   # a door swing drawn as a polyline is a run of edges shorter than this (a 3-ft leaf flattens to 1-3 ft chords; walls are long edges)
SCALLOP_MIN_EDGES = 4
SCALLOP_DEV_FT = (1.5, 5.0)   # the bump reaches this far off its chord: a leaf, 2'-4'6" (hatch teeth are inches, alcoves are long edges)
SCALLOP_COVER_FRAC = 0.2      # the face stroke(s) run along this share of the run: closet fronts between doors are short
SCALLOP_BASE_FT = 0.5         # the drawn face is this close to the run's outer line


class Strokes:
    """Axis-aligned drawn strokes, in feet: horizontals (y, x0, x1) and verticals (x, y0, y1), sorted by offset."""

    def __init__(self, h, v, widths=None):
        import bisect
        self._bisect = bisect
        self.h = sorted(h)
        self.v = sorted(v)
        self._hk = [s[0] for s in self.h]
        self._vk = [s[0] for s in self.v]
        # (orient, round(offset, 4)) -> the widest stroke drawn at that offset, in feet (0 when unknown)
        self.widths = widths or {}

    def width(self, orient: str, c: float) -> float:
        return self.widths.get((orient, round(c, 4)), 0.0)

    def near(self, orient: str, c: float, dist: float):
        arr, keys = (self.h, self._hk) if orient == "H" else (self.v, self._vk)
        i = self._bisect.bisect_left(keys, c - dist)
        j = self._bisect.bisect_right(keys, c + dist)
        return arr[i:j]


def strokes_from_segments(segs, flags, fx: float, fy: float, widths=None, ft_per_pt: float | None = None) -> Strokes:
    """segs: flat [ax, ay, bx, by, ...] in the normalized sheet frame (sheet_image.extract_sheet_vectors); widths: each
    segment's stroke width in points, with ft_per_pt, so an edge can sit on the room-side FACE of a thick line."""
    import sheet_image
    h, v = [], []
    wmap: dict = {}
    skip = sheet_image.SEG_CURVE | sheet_image.SEG_CLIP
    tan = math.tan(math.radians(STROKE_AXIS_DEG))
    for k in range(len(flags)):
        if flags[k] & skip:
            continue
        ax, ay, bx, by = segs[4 * k] * fx, segs[4 * k + 1] * fy, segs[4 * k + 2] * fx, segs[4 * k + 3] * fy
        dx, dy = abs(bx - ax), abs(by - ay)
        if max(dx, dy) < STROKE_MIN_FT:
            continue
        w = float(widths[k]) * ft_per_pt if widths is not None and ft_per_pt and k < len(widths) and widths[k] else 0.0
        if dy <= dx * tan:
            h.append(((ay + by) / 2, min(ax, bx), max(ax, bx)))
            key = ("H", round((ay + by) / 2, 4))
        elif dx <= dy * tan:
            v.append(((ax + bx) / 2, min(ay, by), max(ay, by)))
            key = ("V", round((ax + bx) / 2, 4))
        else:
            continue
        if w > wmap.get(key, 0.0):
            wmap[key] = w
    return Strokes(h, v, wmap)


def _descallop(pts, strokes):
    """The ring without the door swings it followed when the swings are drawn as short straight pieces (a flattened PDF has
    no curve flags: Office Building #10, 20,282 lines, no layers; the boardroom's edge rode five closet doors and never came
    back to the wall between them). A maximal run of SCALLOP_MIN_EDGES+ edges shorter than SCALLOP_EDGE_FT, all within
    SCALLOP_DEV_FT[1] of the run's outer line (the side away from the room), is laid onto the drawn face found at that
    line -- the wall the doors hang in, which has a stroke along SCALLOP_COVER_FRAC of the run (openings are the gaps) --
    when the run bites into the room at least SCALLOP_DEV_FT[0] deep. Walls are long edges; hatch teeth are inches deep
    (_detooth); an alcove is three long edges; a run with no face drawn at its outer line stays as the model drew it."""
    from shapely.geometry import Point, Polygon
    n = len(pts)
    if n < SCALLOP_MIN_EDGES + 2:
        return pts
    short = [math.dist(pts[i], pts[(i + 1) % n]) < SCALLOP_EDGE_FT for i in range(n)]
    if all(short) or sum(short) < SCALLOP_MIN_EDGES:
        return pts
    try:
        poly = Polygon(pts)
    except (ValueError, TypeError):
        return pts
    if not poly.is_valid:
        return pts
    start = next(i for i in range(n) if not short[i])
    replace, taken = {}, set()
    i = start
    for _ in range(n):
        i = (i + 1) % n
        if not short[i]:
            continue
        j = i
        while short[(j + 1) % n] and (j + 1) % n != start:
            j = (j + 1) % n
        run = [(i + m) % n for m in range((j - i) % n + 2)]      # vertices i .. j+1
        i = j
        if len(run) - 1 < SCALLOP_MIN_EDGES or taken & set(run):
            continue
        seg = [pts[k] for k in run]
        if sum(1 for u, w in zip(seg, seg[1:]) if _orient(u, w)[1] > AXIS_DEG) < SCALLOP_MIN_EDGES:
            continue                        # a swing is slanted pieces; a column wrap or wall jog is square (Bank I.T. 128)
        a, b = seg[0], seg[-1]
        orient, _off = _orient(a, b)
        ax, across = (0, 1) if orient == "H" else (1, 0)
        offs = [q[across] for q in seg]
        if max(offs) - min(offs) > SCALLOP_DEV_FT[1]:
            continue
        lo_a, hi_a = min(q[ax] for q in seg), max(q[ax] for q in seg)
        mid_c, mid_a = (min(offs) + max(offs)) / 2, (lo_a + hi_a) / 2
        probe = (mid_a, mid_c + 0.5) if orient == "H" else (mid_c + 0.5, mid_a)
        out = -1.0 if poly.contains(Point(probe)) else 1.0       # +1: the wall lies toward larger offsets
        edge = max(offs) if out > 0 else min(offs)
        depth = max(abs(o - edge) for o in offs)
        if depth < SCALLOP_DEV_FT[0] or hi_a - lo_a < 1e-6:
            continue
        best = None
        for c, s0, s1 in strokes.near(orient, edge, SCALLOP_BASE_FT):
            if s1 <= lo_a or s0 >= hi_a or (c - edge) * out < -SCALLOP_BASE_FT:
                continue
            # the frames between the doors are short pieces at one offset, which _cover reads as a dash pattern: sum them
            if sum(b1 - a1 for a1, b1 in _pieces(strokes, orient, c, lo_a, hi_a)) < SCALLOP_COVER_FRAC * (hi_a - lo_a):
                continue
            if best is None or abs(c - edge) < abs(best - edge):
                best = c
        if best is None:
            continue
        put = (lambda q, c=best: (q[0], c)) if orient == "H" else (lambda q, c=best: (c, q[1]))
        new = [put(seg[0]), put(seg[-1])]
        if abs(seg[0][across] - best) > ON_FT:
            new.insert(0, seg[0])
        if abs(seg[-1][across] - best) > ON_FT:
            new.append(seg[-1])
        # a swing zone is floor the model left OUT: filling it only ever adds area. A run laid onto a line that takes floor
        # away was no swing (validation 2026-11-01, Coffee Shop I205 Workroom: the alcove beside the door, -19 SF)
        inner = set(run[1:-1])
        try:
            cand = [q for k, q in enumerate(pts) if k not in inner]
            idx0 = cand.index(pts[run[0]]); cand[idx0:idx0 + 2] = new
            tp = Polygon(cand)
        except (ValueError, TypeError):
            continue
        if not tp.is_valid or tp.area < poly.area - 1e-6:
            continue
        replace[run[0]] = (run[-1], new)
        taken |= set(run)
    if not replace:
        return pts
    out_pts, skip = [], set()
    for s0, (e, _new) in replace.items():
        m = s0
        while m != e:
            skip.add(m)
            m = (m + 1) % n
        skip.add(e)
    for k in range(n):
        if k in replace:
            out_pts += replace[k][1]
        elif k not in skip:
            out_pts.append(pts[k])
    return out_pts if len(out_pts) >= 3 else pts


# CAD layers whose lines are never a wall face. Live 2026-11-01, Office Building #10 (tester): room edges snapped to door leaves,
# casework fronts and the LVT plank hatch, so outlines came out jagged and bound to door swings. On a layered PDF these are
# dropped before any snapping; geometry alone can't tell a leaf from a thin wall (a first geometric filter, validated on
# the owner's 18 graded jobs, left outlines with 3-4x the vertices). OTP_EDGE_SKIP_LAYERS=0 turns it off.
SKIP_LAYERS = os.environ.get("OTP_EDGE_SKIP_LAYERS", "1") == "1"
NOT_WALL_LAYER = re.compile(r"DOOR|DR\b|SWING|CASE|MILL|CAB|COUNTER|FURN|EQUIP|PATT|HATCH|FLOR|FLOOR|FINISH|ANNO|TEXT|DIM|GRID|"
                            r"FIXT|PLUMB|APPL|SYMB|IDEN|NOTE|CLNG|CEIL|LITE|LIGHT|ELEC|MECH|HVAC|SPRK|ROOF|TOPO|SITE|TAG|LABEL",
                            re.I)


def sheet_strokes(source_dir, sheet_id: str, fx: float, fy: float) -> Strokes | None:
    import sheet_image
    segs, flags, widths, seen = [], [], [], set()
    ft_per_pt = None
    try:
        for i in range(2):
            for j in range(2):
                crop = (max(0.0, i / 2 - 0.02), max(0.0, j / 2 - 0.02), min(1.0, (i + 1) / 2 + 0.02), min(1.0, (j + 1) / 2 + 0.02))
                d = sheet_image.extract_sheet_vectors(source_dir, sheet_id, crop=crop)
                s, f = d.get("segs") or [], d.get("flags") or []
                ws = d.get("widths") or []
                pp = d.get("page_pt") or []
                if ft_per_pt is None and len(pp) == 2 and pp[0] and pp[1]:
                    ft_per_pt = math.sqrt(fx * fy / (float(pp[0]) * float(pp[1])))   # isotropic: a rotated page's swap cancels
                names = [x.get("name") or "" for x in d.get("layers") or []]
                sl = d.get("seg_layers") or []
                for k in range(len(f)):
                    if SKIP_LAYERS and names and k < len(sl) and 0 <= sl[k] < len(names) and NOT_WALL_LAYER.search(names[sl[k]]):
                        continue        # a door, casework, hatch ... layer: never a wall face
                    key = tuple(round(x, 7) for x in s[4 * k:4 * k + 4])
                    if key in seen:
                        continue
                    seen.add(key)
                    segs.extend(s[4 * k:4 * k + 4])
                    flags.append(f[k])
                    widths.append(ws[k] if k < len(ws) else 0.0)
    except (FileNotFoundError, IndexError, ValueError, OSError):
        return None
    if not flags:
        return None      # a scan: no linework to put edges on
    return strokes_from_segments(segs, flags, fx, fy, widths, ft_per_pt)


def _orient(p, q):
    """('H'|'V', degrees off that axis) for an edge."""
    dx, dy = q[0] - p[0], q[1] - p[1]
    ang = math.degrees(math.atan2(abs(dy), abs(dx)))      # 0 = horizontal, 90 = vertical
    return ("H", ang) if ang <= 45 else ("V", 90 - ang)


def _pieces(strokes, orient, c, lo, hi):
    """The merged drawn pieces of the line at offset c (within SAME_LINE_FT) inside [lo, hi]."""
    out = []
    for a, b in sorted((max(lo, a), min(hi, b)) for cc, a, b in strokes.near(orient, c, SAME_LINE_FT) if b > lo and a < hi):
        if out and a <= out[-1][1] + 0.02:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _cover(strokes, orient, c, lo, hi):
    """How much of [lo, hi] the strokes at offset c run along; 0 for a dashed line (match, overhead, hidden or property
    line: Office Work Room 111's edge was pulled onto one, -3.5%), which is never a face."""
    pieces = _pieces(strokes, orient, c, lo, hi)
    if len(pieces) >= DASH_MIN_PIECES and max(b - a for a, b in pieces) < DASH_MAX_FT:
        return 0.0
    return sum(b - a for a, b in pieces)


def _lock(p, q, strokes, snap=SNAP_FT, toward=None):
    """(orient, offset, on_stroke) for an edge, or None to leave it as drawn. ``snap``: how far it may move onto a
    stroke; ``toward``: a point (the ring's centroid) — among the strokes in reach, the one nearest it wins (the room's
    own face of a wall), coverage only breaking ties."""
    L = math.dist(p, q)
    if L < MIN_EDGE_FT:
        return None
    orient, off = _orient(p, q)
    if off > AXIS_DEG:
        return None
    if orient == "H":
        mean, lo, hi = (p[1] + q[1]) / 2, min(p[0], q[0]), max(p[0], q[0])
        spread = abs(p[1] - q[1]) / 2
    else:
        mean, lo, hi = (p[0] + q[0]) / 2, min(p[1], q[1]), max(p[1], q[1])
        spread = abs(p[0] - q[0]) / 2
    # An edge already ON a drawn line stays on that line, even where another line runs along more of it: a seal across a
    # doorway sits on the threshold / centerline, not the wall face beside it (Office Vestibule 109: both door seals
    # were pulled back onto the faces, -5 SF).
    if spread <= ON_FT:
        on = [(abs(c - mean), c) for c, a, b in strokes.near(orient, mean, ON_FT)
              if b > lo and a < hi and _cover(strokes, orient, c, lo, hi) >= ON_COVER_FRAC * (hi - lo)]
        if on:
            return orient, min(on)[1], True
    # A straight edge running INSIDE a wall, between its two drawn faces, is a seal through the wall (a door or opening
    # crossed on its centerline, Office Vestibule 109): it stays on its own line, made exactly straight.
    if spread <= SEAL_SPREAD_FT:
        cov = lambda c: _cover(strokes, orient, c, lo, hi) >= COVER_FRAC * (hi - lo)   # noqa: E731
        below = [c for c, a, b in strokes.near(orient, mean, WALL_MAX_FT) if c < mean - ON_FT and b > lo and a < hi and cov(c)]
        above = [c for c, a, b in strokes.near(orient, mean, WALL_MAX_FT) if c > mean + ON_FT and b > lo and a < hi and cov(c)]
        if below and above and min(above) - max(below) <= WALL_MAX_FT:
            return orient, mean, False
    best = None
    for c, a, b in strokes.near(orient, mean, snap + spread):
        if b <= lo or a >= hi:
            continue
        cov = _cover(strokes, orient, c, lo, hi)
        if cov < COVER_FRAC * (hi - lo):
            continue
        # the edge's both ends must be within SNAP_FT of it, so a slanted edge is never dragged a long way
        ends = (p[1], q[1]) if orient == "H" else (p[0], q[0])
        if max(abs(e - c) for e in ends) > snap:
            continue
        if toward is not None:
            key = (-abs(c - (toward[1] if orient == "H" else toward[0])), cov)
        else:
            key = (cov, -abs(c - mean))
        if best is None or key > best[0]:
            best = (key, c)
    if best is not None:
        return orient, best[1], True
    if off <= STRAIGHT_DEG:
        return orient, mean, False
    return None



# ── agent rings: a ring that already sits on the drawn lines needs no cleanup (owner's rule: fix what is wrong) ──────────
# Bench 2026-11-20 (evals/mcp-workflow-bench): every agent ring went through the model-room cleanup, which moved a
# single-line 3 pt wall's ring onto the stroke centreline (+1.67%) and straightened door-jamb notches the estimator drew
# (Porterville PANTRY -7.8%, CL. -3.5%). An agent traces linework; where every edge already sits on it, it stays.

def _on_point(strokes, x: float, y: float, tol: float = None) -> bool:
    """Is (x, y) on a drawn stroke (within tol of its line and its run)?"""
    tol = ON_FT if tol is None else tol
    for c, a, b in strokes.near("H", y, tol + strokes.width("H", round(y, 4)) / 2):
        if a - tol <= x <= b + tol and abs(c - y) <= tol + strokes.width("H", c) / 2:
            return True
    for c, a, b in strokes.near("V", x, tol + strokes.width("V", round(x, 4)) / 2):
        if a - tol <= y <= b + tol and abs(c - x) <= tol + strokes.width("V", c) / 2:
            return True
    return False


def _edge_covered(strokes, p, q, tol: float = None, toward=None) -> bool:
    """A drawn line within tol (ON_FT; plus its half width) runs along ON_COVER_FRAC of the edge. With ``toward`` (the
    ring's centroid): not a line the edge lies past the centre of, away from the room, nor one with another covering
    line between it and the room within a wall's thickness (the wall's far face)."""
    tol = ON_FT if tol is None else tol
    orient, off = _orient(p, q)
    if off > STRAIGHT_DEG:
        return False
    if orient == "H":
        mean, lo, hi = (p[1] + q[1]) / 2, min(p[0], q[0]), max(p[0], q[0])
    else:
        mean, lo, hi = (p[0] + q[0]) / 2, min(p[1], q[1]), max(p[1], q[1])
    reach = tol + 0.5 * max([strokes.width(orient, c) for c, a, b in strokes.near(orient, mean, tol + 0.1)] or [0.0])
    for c, a, b in strokes.near(orient, mean, reach):
        if b > lo and a < hi and abs(c - mean) <= tol + strokes.width(orient, c) / 2 \
                and _cover(strokes, orient, c, lo, hi) >= ON_COVER_FRAC * (hi - lo):
            if toward is not None:
                room = toward[1] if orient == "H" else toward[0]
                side = 1 if room > c else -1
                if side * (mean - c) < -tol:
                    continue                 # past the line's centre, away from the room: in or beyond the wall
                inner = [cc for cc, aa, bb in strokes.near(orient, c + side * WALL_MAX_FT / 2, WALL_MAX_FT / 2)
                         if side * (cc - c) > tol + strokes.width(orient, c) and bb > lo and aa < hi
                         and _cover(strokes, orient, cc, lo, hi) >= COVER_FRAC * (hi - lo)]
                if inner:
                    continue                 # a line of this wall nearer the room: this is its far face
            return True
    return False


def on_linework(ring, strokes, tol: float = None, room_side: bool = False) -> bool:
    """Every edge of the ring sits on the drawing: covered by a drawn line, or both its ends on drawn lines (a chamfer
    along a drawn diagonal), or a jamb return (square, no longer than a wall is thick, an end on a line), or the seal
    across an opening between two jamb returns (the estimator's door notch to the wall centreline). A hatch tooth, whose
    apex sits on no line, never is."""
    pts = [tuple(p) for p in ring]
    n = len(pts)
    if n < 3:
        return False
    toward = (sum(x for x, _ in pts) / n, sum(y for _, y in pts) / n) if room_side else None
    on = [_on_point(strokes, x, y, tol) for x, y in pts]
    ok = []
    for i in range(n):
        p, q = pts[i], pts[(i + 1) % n]
        L = math.dist(p, q)
        square = _orient(p, q)[1] <= STRAIGHT_DEG     # a jamb return is square to its wall; a hatch tooth is not
        ok.append(_edge_covered(strokes, p, q, tol, toward) or (on[i] and on[(i + 1) % n])
                  or (L <= WALL_MAX_FT and square and (on[i] or on[(i + 1) % n])))
    for i in range(n):
        if ok[i]:
            continue
        prev_i, next_i = (i - 1) % n, (i + 1) % n
        short = lambda k: math.dist(pts[k], pts[(k + 1) % n]) <= WALL_MAX_FT   # noqa: E731
        if short(prev_i) and short(next_i) and on[prev_i] and on[(i + 2) % n] and _orient(pts[i], pts[next_i])[1] <= STRAIGHT_DEG:
            ok[i] = True
    return all(ok)


def off_line_in(ring, strokes, reach_ft: float = 1.0) -> float | None:
    """About how far (inches) a ring's square edges sit from the nearest parallel drawn line along them: the median over
    its edges that have one within reach_ft. None when no edge has a line near it."""
    pts = [tuple(p) for p in ring]
    gaps = []
    for i in range(len(pts)):
        p, q = pts[i], pts[(i + 1) % len(pts)]
        orient, off = _orient(p, q)
        if off > STRAIGHT_DEG or math.dist(p, q) < MIN_EDGE_FT:
            continue
        if orient == "H":
            mean, lo, hi = (p[1] + q[1]) / 2, min(p[0], q[0]), max(p[0], q[0])
        else:
            mean, lo, hi = (p[0] + q[0]) / 2, min(p[1], q[1]), max(p[1], q[1])
        near = [abs(c - mean) for c, a, b in strokes.near(orient, mean, reach_ft)
                if b > lo and a < hi and _cover(strokes, orient, c, lo, hi) >= COVER_FRAC * (hi - lo)]
        if near:
            gaps.append(min(near))
    if not gaps:
        return None
    gaps.sort()
    return round(gaps[len(gaps) // 2] * 12, 1)


def _simplify_off_line(pts, strokes):
    """Drop only the wobble vertices that sit on no drawn line: a jog the drawing shows (a door-jamb notch, a column
    wrap) keeps its corners."""
    pts = list(pts)
    changed = True
    while changed and len(pts) > 3:
        changed = False
        for k in range(len(pts)):
            a, b, c = pts[k - 1], pts[k], pts[(k + 1) % len(pts)]
            span = math.dist(a, c)
            dev = abs((c[0] - a[0]) * (a[1] - b[1]) - (a[0] - b[0]) * (c[1] - a[1])) / span if span > 1e-9 else math.dist(a, b)
            if dev <= SIMPLIFY_FT and not _on_point(strokes, *b):
                pts.pop(k)
                changed = True
                break
    return pts


def _room_side(ring, p, q, orient: str) -> int:
    """+1 when the room lies on the larger-offset side of the edge p-q, -1 when on the smaller side, 0 when unclear."""
    from shapely.geometry import Point, Polygon
    try:
        poly = Polygon(ring)
    except (ValueError, TypeError):
        return 0
    if not poly.is_valid:
        return 0
    mx, my = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
    d = 0.05
    plus = Point(mx, my + d) if orient == "H" else Point(mx + d, my)
    minus = Point(mx, my - d) if orient == "H" else Point(mx - d, my)
    a, b = poly.contains(plus), poly.contains(minus)
    return 1 if a and not b else -1 if b and not a else 0


def _to_faces(edges, lines, strokes, ring):
    """An agent edge locked onto a drawn stroke goes to the stroke's room-side FACE (half its width toward the room),
    never its centreline: a single-line 3 pt wall at 1/4" scale is an inch of floor along every side. (Floor-model rooms
    keep the centreline for now: their outlines and published candidates are pinned to it.)"""
    for i, line in enumerate(lines):
        if not isinstance(line, tuple) or not line[2]:
            continue
        orient, c, _ = line
        w = strokes.width(orient, c)
        if w <= 0:
            continue
        side = _room_side(ring, *edges[i], orient)
        if side:
            lines[i] = (orient, c + side * w / 2, True)

def _gaps(strokes, orient, c, lo, hi):
    """The stretches of [lo, hi] the strokes at offset c leave undrawn, at least OPENING_FT long: door and cased openings."""
    spans = sorted((max(lo, a), min(hi, b)) for cc, a, b in strokes.near(orient, c, SAME_LINE_FT) if b > lo and a < hi)
    out, end = [], lo
    for a, b in spans:
        if a - end >= OPENING_FT:
            out.append((end, a))
        end = max(end, b)
    if hi - end >= OPENING_FT:
        out.append((end, hi))
    return out


def _split_openings(pts, strokes):
    """Insert vertices where an edge about to be snapped onto a face crosses an opening in that face, so the stretch across
    the opening keeps its own line (the seal) and only the drawn stretches go onto the face; corners at the jambs."""
    n, out = len(pts), []
    for i in range(n):
        p, q = pts[i], pts[(i + 1) % n]
        out.append(p)
        lk = _lock(p, q, strokes)
        if not lk or not lk[2]:
            continue
        orient, c = lk[0], lk[1]
        ax = 0 if orient == "H" else 1                     # the coordinate that runs along the edge
        lo, hi = sorted((p[ax], q[ax]))
        span = q[ax] - p[ax]
        cuts = []
        for g0, g1 in _gaps(strokes, orient, c, lo, hi):
            for t in (g0, g1):
                f = (t - p[ax]) / span
                if 1e-6 < f < 1 - 1e-6:
                    pt = (p[0] + f * (q[0] - p[0]), p[1] + f * (q[1] - p[1]))
                    if abs(pt[1 - ax] - c) > ON_FT:          # only where moving onto the face would move the seal
                        cuts.append((f, pt))
        out += [pt for f, pt in sorted(cuts)]
    return out


def _meet(a, b, v):
    """The corner(s) where edge line a (before vertex v) meets edge line b (after it)."""
    if a and b:
        if a[0] != b[0]:
            h, vv = (a, b) if a[0] == "H" else (b, a)
            return [(vv[1], h[1])]
        if abs(a[1] - b[1]) <= SAME_LINE_FT:
            return []                                      # one face: the vertex goes
        if a[0] == "H":
            return [(v[0], a[1]), (v[0], b[1])]            # a step between two parallel faces stays a step
        return [(a[1], v[1]), (b[1], v[1])]
    line = a or b
    if line:
        return [(v[0], line[1])] if line[0] == "H" else [(line[1], v[1])]
    return [v]


def _reaches(strokes, line, corner) -> bool:
    """Does the face's own stroke run to (within CORNER_REACH_FT of) the corner?"""
    orient, c, on = line
    if not on:
        return False
    t = corner[0] if orient == "H" else corner[1]
    return any(a - CORNER_REACH_FT <= t <= b + CORNER_REACH_FT for cc, a, b in strokes.near(orient, c, SAME_LINE_FT))


def _merge_jogs(edges, lines):
    """A face drawn as two lines a few inches apart (finish line + wall line) makes the outline hop between them, with a
    short diagonal or square connector per hop (Office Conference 200.05: 33 vertices on a six-sided room). Two parallel
    edges, BOTH on drawn lines no more than JOG_FT apart, joined only by short connectors (each at most JOG_LINK_FT, all
    together at most 2 x JOG_LINK_FT), become one face at the offset of the longer edge and the connectors go. A seal (not
    on a drawn line) and a real step (a column wrap, wider than JOG_FT) stay."""
    n = len(lines)
    if n < 4:
        return
    L = [math.dist(*e) for e in edges]
    for _ in range(n):
        changed = False
        for i in range(n):
            a = lines[i]
            if not a or a == "drop" or not a[2]:
                continue
            k, links, tot = (i + 1) % n, [], 0.0
            while k != i and L[k] <= JOG_LINK_FT and (lines[k] is None or (lines[k] != "drop" and lines[k][0] != a[0])):
                links.append(k)
                tot += L[k]
                k = (k + 1) % n
            c = lines[k]
            if not links or k == i or tot > 2 * JOG_LINK_FT or not c or c == "drop" or c[0] != a[0] or not c[2]:
                continue
            if not SAME_LINE_FT < abs(a[1] - c[1]) <= JOG_FT:
                continue
            keep = a[1] if L[i] >= L[k] else c[1]
            lines[i], lines[k] = (a[0], keep, True), (c[0], keep, True)
            for m in links:
                lines[m] = "drop"
            changed = True
        if not changed:
            break


def _tooth_runs(pts, orient):
    """Maximal stretches (i, j) of the ring -- edges i..j-1, vertices i..j -- that saw-tooth along one `orient` wall:
    every edge short, at least two of them slanted teeth, all vertices within TOOTH_BAND_FT across."""
    n = len(pts)
    ax = 0 if orient == "H" else 1          # along-wall coordinate
    across = 1 - ax
    runs, i = [], 0
    while i < n:
        j, lo, hi, teeth = i, pts[i][across], pts[i][across], 0
        while j - i < n:
            p, q = pts[j % n], pts[(j + 1) % n]
            L = math.dist(p, q)
            c = q[across]
            if L >= TOOTH_RUN_EDGE_FT or max(hi, c) - min(lo, c) > TOOTH_BAND_FT:
                break
            o, off = _orient(p, q)
            if o != orient and off <= AXIS_DEG and L >= JOG_FT:
                break                       # a real step across the wall (Office Building A213, at the column), never a tooth
            if L < TOOTH_FT and off > AXIS_DEG:
                teeth += 1
            lo, hi, j = min(lo, c), max(hi, c), j + 1
        span = abs(pts[j % n][ax] - pts[i][ax])
        if teeth >= 2 and span >= TOOTH_MIN_RUN_FT:
            runs.append((i, j))
            i = j
        else:
            i += 1
    return runs


def _detooth(pts, strokes):
    """The ring with every toothed stretch laid onto the wall face it runs along; stretches with no drawn face stay."""
    from shapely.geometry import Point, Polygon
    try:
        poly = Polygon(pts)
    except (ValueError, TypeError):
        return pts
    if not poly.is_valid:
        return pts
    n = len(pts)
    replace = {}                            # start index -> (end index, [new vertices])
    taken = set()
    for orient in ("H", "V"):
        ax, across = (0, 1) if orient == "H" else (1, 0)
        for i, j in _tooth_runs(pts, orient):
            idx = [k % n for k in range(i, j + 1)]
            if taken & set(idx[1:-1]) or len(idx) > n:
                continue
            seg = [pts[k] for k in idx]
            lo_a, hi_a = min(p[ax] for p in seg), max(p[ax] for p in seg)
            cs = [p[across] for p in seg]
            mid_c, mid_a = (min(cs) + max(cs)) / 2, (lo_a + hi_a) / 2
            probe = (mid_a, mid_c + 0.5) if orient == "H" else (mid_c + 0.5, mid_a)
            out = -1.0 if poly.contains(Point(probe)) else 1.0       # +1: the wall lies toward larger offsets
            edge = max(cs) if out > 0 else min(cs)                    # the teeth's tips, on the wall side
            best = None
            for c, a, b in strokes.near(orient, edge, TOOTH_BAND_FT):
                if b <= lo_a or a >= hi_a or (c - edge) * out < -0.15 or (c - edge) * out > 0.25:
                    continue
                if _cover(strokes, orient, c, lo_a, hi_a) < TOOTH_COVER_FRAC * (hi_a - lo_a):
                    continue
                if best is None or abs(c - edge) < abs(best - edge):
                    best = c
            if best is None:
                continue
            put = (lambda p, c=best: (p[0], c)) if orient == "H" else (lambda p, c=best: (c, p[1]))

            def holds(a, b, c=best, orient=orient):
                # the stretch meets a long run along the same wall at another line (Office Building A213: the edge over the column
                # base, then down to the face): that corner stays and steps square onto the face
                o, off = _orient(a, b)
                return (o == orient and off <= AXIS_DEG and math.dist(a, b) >= TOOTH_RUN_EDGE_FT
                        and abs(b[across] - c) > ON_FT)

            new = [put(seg[0]), put(seg[-1])]
            if holds(pts[(i - 1) % n], seg[0]):
                new.insert(0, seg[0])
            if holds(pts[(j + 1) % n], seg[-1]):
                new.append(seg[-1])
            replace[i % n] = (j % n, new)
            taken |= set(idx)
    if not replace:
        return pts
    out_pts, skip = [], set()
    for s, (e, _new) in replace.items():
        m = s
        while m != e:
            skip.add(m)
            m = (m + 1) % n
        skip.add(e)
    for k in range(n):
        if k in replace:
            out_pts += replace[k][1]
        elif k not in skip:
            out_pts.append(pts[k])
    return out_pts if len(out_pts) >= 3 else pts


def _prepared(ring, strokes, swings=True, agent=False):
    """The ring simplified and rid of what is never a floor edge: door swings (_descallop, when `swings`) and hatch teeth
    (_detooth). None when there is nothing left to work with."""
    from shapely.geometry import LineString
    pts = list(ring)
    if len(pts) < 3:
        return None
    if agent:
        # an agent ring is a handful of corners it put on the drawing: keep every corner on a line (rule: real offsets stay)
        simple = _simplify_off_line(pts, strokes)
    else:
        simple = list(LineString(pts + [pts[0]]).simplify(SIMPLIFY_FT, preserve_topology=False).coords)[:-1]
    if len(simple) < 3:
        return None
    # teeth the model bit into a floor hatch along a wall (Office Building A206, live 2026-10-27: 41 vertices, the CPT-2 hex hatch
    # pulled the edge 3-4" off the face every foot; none of them is within AXIS_DEG, so nothing below locked them)
    if swings:
        simple = _descallop(simple, strokes)
    return _detooth(simple, strokes)


def straighten_ring(ring, strokes, swings=True, agent=False):
    """New ring (list of (x, y) in feet), or None when nothing changes."""
    simple = _prepared(ring, strokes, swings, agent)
    if simple is None:
        return None
    simple = _split_openings(simple, strokes)
    n = len(simple)
    edges = [(simple[i], simple[(i + 1) % n]) for i in range(n)]
    if agent:
        cx = sum(x for x, _ in simple) / n
        cy = sum(y for _, y in simple) / n
        lines = [_lock(p, q, strokes, AGENT_SNAP_FT or SNAP_FT, (cx, cy) if AGENT_ROOM_SIDE else None) for p, q in edges]
    else:
        lines = [_lock(p, q, strokes) for p, q in edges]
    # a short slanted edge between two locked faces whose strokes run to their corner: the model cut it along hatch
    for i in range(n):
        if lines[i] is not None:
            continue
        p, q = edges[i]
        a, b = lines[i - 1], lines[(i + 1) % n]
        if not (a and b) or a[0] == b[0] or math.dist(p, q) > CHAMFER_FT:
            continue
        h, v = (a, b) if a[0] == "H" else (b, a)
        corner = (v[1], h[1])
        if _reaches(strokes, a, corner) and _reaches(strokes, b, corner):
            lines[i] = "drop"
    _merge_jogs(edges, lines)
    if agent or MODEL_FACES:
        _to_faces(edges, lines, strokes, simple)
    if all(x == "drop" for x in lines):
        return None
    out = []
    for i in range(n):
        b = lines[i]
        if b == "drop":
            continue
        p = (i - 1) % n
        while lines[p] == "drop":                 # the last edge kept before this one
            p = (p - 1) % n
        out += _meet(lines[p], b, simple[i])
    clean = []
    for p in out:
        if not clean or math.dist(p, clean[-1]) > 1e-6:
            clean.append(p)
    while len(clean) > 1 and math.dist(clean[0], clean[-1]) <= 1e-6:
        clean.pop()
    # a vertex in the middle of a straight run is no corner
    k = 0
    while len(clean) > 3 and k < len(clean):
        a, b, c = clean[k - 1], clean[k], clean[(k + 1) % len(clean)]
        if abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) <= 1e-6 * max(1.0, math.dist(a, c)):
            clean.pop(k)
        else:
            k += 1
    if len(clean) < 3:
        return None
    return clean


def straighten_polygon(poly, strokes, others, agent=False):
    """(new polygon, info) or (poly, None) when it stays as drawn. The swing-aware pass first; when its result fails a
    guard, the plain pass (no swing removal) is tried before the ring is left as drawn, so a swing misread never costs
    a room the straightening it had (Bank I.T. 128: a 2-ft wall jog read as a swing left a 178-corner ring)."""
    if poly.is_empty or not poly.is_valid:
        return poly, None
    if agent and on_linework(list(poly.exterior.coords)[:-1], strokes, AGENT_ON_FT, True) \
            and all(on_linework(list(h.coords)[:-1], strokes, AGENT_ON_FT) for h in poly.interiors):
        return poly, None                      # an agent ring already on the drawing: exactly as drawn
    for swings in (True, False):
        new, info = _straighten_attempt(poly, strokes, others, swings, agent)
        if info is not None:
            return new, info
        if info is None and new is False:
            return poly, None                  # nothing to do at all (no linework, already straight)
    return poly, None


def _straighten_attempt(poly, strokes, others, swings, agent=False):
    """(new polygon, info); (poly, None) when a guard refused; (False, None) when there is nothing to change."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    ring = list(poly.exterior.coords)[:-1]
    new_ring = straighten_ring(ring, strokes, swings, agent)
    # the holes too: a slab opening, a stair or a hatched area the model cut out is a ring like any other, and left as
    # drawn it is the saw-tooth the person sees (live 2026-11-01, Togal 236: a 12-corner room with a 532-corner hole)
    holes_in = [list(h.coords)[:-1] for h in poly.interiors]
    holes_out, holes_changed = [], False
    for h in holes_in:
        hr = straighten_ring(h, strokes, swings, agent) if len(h) >= 3 else None
        if hr is not None and len(hr) >= 3:
            hp, h0 = Polygon(hr), Polygon(h)
            if hp.is_valid and not hp.is_empty and abs(hp.area - h0.area) <= MOVE_FT * h0.length:
                holes_out.append(hr)
                holes_changed = True
                continue
        holes_out.append(h)
    if new_ring is None and not holes_changed:
        return False, None
    if new_ring is None:
        new_ring = ring
    new = Polygon(new_ring, holes_out)
    if not new.is_valid:
        # a rebuilt corner can cross itself in a tiny bow-tie (Set G's 11,941 SF gym, 1,373 -> 132 vertices, one
        # crossing): repair it and keep the largest piece; the area and neighbour guards below still decide
        import shapely
        fixed = shapely.make_valid(new)
        parts = [g for g in getattr(fixed, "geoms", [fixed]) if g.geom_type == "Polygon"]
        new = max(parts, key=lambda g: g.area) if parts else new
        new_ring = list(new.exterior.coords)[:-1] if new.geom_type == "Polygon" else new_ring
    if not new.is_valid or new.is_empty or new.geom_type != "Polygon":
        return poly, None
    moved = new.symmetric_difference(poly).area
    if len(new_ring) == len(ring) and not holes_changed and moved < 1e-4:
        return False, None                     # already straight on its lines: nothing to say
    if len(new_ring) > max(len(ring) + GROW_CORNERS, int(len(ring) * GROW_RATIO)):
        # Straightening simplifies. A result with many MORE corners than the model drew snapped to the wrong lines (door
        # leaves, casework, hatch; validation 2026-11-01 on the owner's graded jobs: a 108-corner room came back with 1,448
        # and its edge wandered into a chase). A few extra corners (a hole folded in, a jog onto a face) are fine.
        return poly, None
    # the movement guards measure the snapping, not the door swings the rules above took out of the ring on purpose
    # (Office Building #10 boardroom: five closet-door swings are 55 SF of floor the model left out)
    base = poly
    if swings:
        pre = _prepared(ring, strokes, True, agent)
        base = Polygon(pre) if pre and len(pre) >= 3 else poly
        if not base.is_valid:
            import shapely
            parts = [g for g in getattr(shapely.make_valid(base), "geoms", [shapely.make_valid(base)]) if g.geom_type == "Polygon"]
            base = max(parts, key=lambda g: g.area) if parts else poly
        if base.is_empty:
            base = poly
        moved = new.symmetric_difference(base).area
    move_ft = AGENT_MOVE_FT if agent else MOVE_FT
    if abs(new.area - base.area) > move_ft * poly.length or moved > 2 * move_ft * poly.length:
        return poly, None
    if others:
        grown = new.difference(poly)
        if not grown.is_empty:
            # only the rooms whose box meets the grown strip can overlap it: unioning every other room on the sheet for each
            # room made this quadratic (CLE 280, 471 rooms: 27 s of unions in one floor cleanup)
            gx0, gy0, gx1, gy1 = grown.bounds
            near = [q for q in others if not (q.bounds[2] < gx0 or q.bounds[0] > gx1 or q.bounds[3] < gy0 or q.bounds[1] > gy1)]
            # Live 2026-11-01, Office Building #10 (tester): a 224-corner boardroom straightened to 66 and was then refused for
            # 0.8 SF of overlap with a 65 SF hatch sliver next door. The guard is for rooms growing INTO a neighbour.
            if near and grown.intersection(unary_union(near)).area > max(OVERLAP_SF, OVERLAP_FRAC * grown.area):
                return poly, None
    info = {"vertices": [len(ring), len(new_ring)], "sf": round(new.area - poly.area, 2)}
    if holes_changed:
        info["hole_vertices"] = [sum(len(h) for h in holes_in), sum(len(h) for h in holes_out)]
    return new, info


def straighten_rows(rows: list, strokes, fx: float, fy: float, agent: bool = False) -> list:
    """Straighten floor-model rows (verts_norm / holes_norm, normalized) in place -> what changed, per room. ``agent``:
    the rows are an agent's own rings (main._straighten_agent_floors) — a ring already on the drawing is left exactly as
    drawn, and simplification keeps every corner that sits on a line."""
    from shapely.geometry import Polygon
    polys = {}
    for k, r in enumerate(rows):
        v = r.get("verts_norm") or []
        if len(v) >= 3:
            try:
                p = Polygon([(x * fx, y * fy) for x, y in v], [[(x * fx, y * fy) for x, y in h] for h in r.get("holes_norm") or []])
                polys[k] = p if p.is_valid else None
            except (ValueError, TypeError):
                polys[k] = None
    report = []
    was_off = []      # (row, inches) for the agent rings that are not on the drawing as submitted
    if agent:
        for k, r in enumerate(rows):
            p = polys.get(k)
            if r.get("index") is None or p is None:
                continue
            ring = list(p.exterior.coords)[:-1]
            if not on_linework(ring, strokes, AGENT_ON_FT, True):
                was_off.append((r, off_line_in(ring, strokes)))
    for k, r in enumerate(rows):
        p = polys.get(k)
        if p is None:
            continue
        others = [q for j, q in polys.items() if j != k and q is not None and q.area >= SLIVER_SF]
        new, info = straighten_polygon(p, strokes, others, agent)
        if info is None:
            continue
        stored = _stored_form(new, [[[x / fx, y / fy] for x, y in list(h.coords)[:-1]] for h in new.interiors], fx, fy)
        if stored is None:
            continue
        ext, holes = stored
        back = Polygon([(x * fx, y * fy) for x, y in ext], [[(x * fx, y * fy) for x, y in h] for h in holes])
        r["verts_norm"] = ext
        if holes:
            r["holes_norm"] = holes
        else:
            r.pop("holes_norm", None)
        polys[k] = back
        if r.get("area_sf_model"):
            r["area_sf_model"] = round(float(r["area_sf_model"]) + (back.area - p.area), 2)
        r["note"] = ((r.get("note") + "; ") if r.get("note") else "") + (
            f"edges put on the drawn linework ({info['vertices'][0]} -> {info['vertices'][1]} vertices, {info['sf']:+} SF)")
        report.append({"index": r.get("index"), **info})
    if agent:
        # an agent ring that was off the drawing is flagged for review, reshaped or not: on the proxy a third of the rings
        # the cleanup put back ON lines were on the wrong ones (a wall's far face), so "on the lines now" proves nothing
        moved_idx = {x.get("index") for x in report if "vertices" in x}
        for r, off in was_off:
            report.append({"index": r.get("index"), "review": (
                f"traced off the wall line by about {off:g} in" if off is not None else "not on the drawn wall lines")
                + ("; the cleanup reshaped it" if r.get("index") in moved_idx else "")
                + " — check it against the drawing", "off_in": off})
    # slivers a straightened room now covers (Office Building #10: a 14 SF hatch fragment inside the closet-door swing zone)
    covered = set()
    for k, p in polys.items():
        if p is None or p.area >= SLIVER_SF or p.area <= 0:
            continue
        for j, q in polys.items():
            if j != k and q is not None and q.area >= SLIVER_SF and q.intersection(p).area >= COVERED_FRAC * p.area:
                covered.add(k)
                report.append({"index": rows[k].get("index"), "dropped": "covered", "sf": round(p.area, 2)})
                break
    if covered:
        rows[:] = [r for k, r in enumerate(rows) if k not in covered]
    return report


def _stored_form(new, holes_norm: list, fx: float, fy: float):
    """(exterior, holes) as the row stores them (page fractions, 6 places) when that is a valid polygon with area, the same
    rule the candidate contract applies (agent_runtime/candidates._holes); else None and the row keeps the model's outline.
    A hole the straightened outline now touches (Office Conference 200.05: a column cut-out against the wall face, live
    2026-10-18, withheld as "candidate polygon with holes is not valid") is folded into the outline as a notch."""
    import shapely
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    norm = lambda ring: [[round(x / fx, 6), round(y / fy, 6)] for x, y in ring]   # noqa: E731
    ext = norm(list(new.exterior.coords)[:-1])
    holes = [[list(map(float, pt)) for pt in h] for h in holes_norm]

    def ok(e, hs):
        try:
            g = Polygon(e, hs)
        except (ValueError, TypeError):
            return False
        return g.is_valid and g.area > 0

    if ok(ext, holes):
        return ext, holes
    try:
        folded = shapely.set_precision(Polygon(ext).difference(unary_union([Polygon(h) for h in holes])), 1e-6)
    except Exception:  # noqa: BLE001 - a geometry the fold cannot settle stays as the model drew it
        return None
    parts = [g for g in getattr(folded, "geoms", [folded]) if g.geom_type == "Polygon" and g.area > 0]
    if len(parts) != 1:
        return None
    e2 = [[round(x, 6), round(y, 6)] for x, y in list(parts[0].exterior.coords)[:-1]]
    h2 = [[[round(x, 6), round(y, 6)] for x, y in list(i.coords)[:-1]] for i in parts[0].interiors]
    return (e2, h2) if ok(e2, h2) else None


def straighten_sheet_rows(source_dir, sheet_id: str, rows: list, ft_per_pt: float) -> list:
    """sheet_strokes + straighten_rows for one sheet; [] (rows untouched) when the sheet has no readable linework."""
    import sheet_image
    if not rows or not ft_per_pt:
        return []
    try:
        meta = sheet_image.extract_sheet_vectors(source_dir, sheet_id, crop=(0, 0, 0.001, 0.001))
    except (FileNotFoundError, IndexError, ValueError, OSError):
        return []
    w, h = meta["page_pt"]            # visual (rotation-aware), the frame verts_norm and segs are in
    fx, fy = w * ft_per_pt, h * ft_per_pt
    strokes = sheet_strokes(source_dir, sheet_id, fx, fy)
    if strokes is None:
        return []
    return straighten_rows(rows, strokes, fx, fy)
