"""Wall-following room polygons — flood the CELLS between the walls, not the pixels.

The box tracer answers every room with a rectangle, and 75% of the rooms an estimator
commits are not rectangles: L-shapes, jamb notches, alcoves, a corridor wrapping
a core. Measured on the 167-room corpus, that single limitation is 47 rooms
wrong by 25–100%, and it is why the rectangle tier tops out around a quarter of
the takeoff no matter how well the walls are found.

This is the arbitrary rectilinear ring instead. The detected wall lines already
form an arrangement — every vertical line is an x, every horizontal line a y —
so the plan is a GRID of cells, each cell either inside a room or inside a wall.
Flood the cells from the seed, stop at any edge a wall covers, trace the outline
of what filled. The result follows the walls exactly, because its every edge IS
a wall line.

WHY THE FIRST ATTEMPT LEAKED, AND WHAT CHANGED. This was prototyped in August
and abandoned: 10 of 25 seeds flooded straight out to the window edge, scoring
0.425 against the box's 0.729. The diagnosis then was openings — a cased opening
leaves a real gap in the ink, the flood pours through it, and the room merges
with the corridor. The conclusion was that cap-to-cap door seals had to be built
first.

They do not, and the reason is the grid. A cell edge here is not a pixel — it is
the whole span between two perpendicular walls, typically the entire side of a
room. A 3 ft doorway in a 12 ft wall leaves that edge 75% covered. So the
question to ask is not "is this edge sealed" (which openings break) but "is most
of this edge wall" (which openings do not) — `COVER` below. The opening seals
itself, because on the scale a room is measured at, a door is a minority of the
wall it sits in.

That leaves the case the coverage test cannot save: a room that genuinely opens
onto another across most of its width. Those SHOULD merge — that is what the
drawing says — and the refusal below catches the ones that run away.

    trace_cells(tiles, seed_norm) -> {"status": "ok", "verts_norm": [...]}

Pure geometry, no raster, no node. Same payload contract as wall_boxes.trace_box.
"""
from __future__ import annotations

import wall_boxes

# A cell edge counts as WALL when this much of its length sits inside the sealed
# coverage of its grid line. Swept on the 167-room corpus: 0.55 and 0.35 both
# leak (13.8% / 14.4% of rooms inside ±5%), 0.20 is the knee at 19.8%, and 0.10
# buys nothing further — by then the leaks left are not coverage failures.
COVER = 0.20

# THE OPENING SEAL. A gap in a grid line's wall coverage that is no wider than a
# door is a door, and a flood may not pour through it. This is the mechanism the
# first prototype was missing, and it has to run at the GRID LINE, not per cell:
# the grid is the full arrangement of every wall line in the window, so a cell
# edge is a few feet at most and a 3 ft doorway covers several of them
# completely — a per-cell coverage test cannot see that the gap is short,
# because from inside the gap everything is gap. Along the whole line the same
# doorway is an obvious 3 ft hole between two long runs of wall, and closing it
# is unambiguous.
#
# 8 ft is a double door plus casing. A genuine opening between two spaces is
# wider than that, stays open, and the rooms merge — which is what the drawing
# says. Gaps at the ENDS of a line are never sealed: that is where the wall
# actually stops.
DOOR_MAX_FT = 8.0

# THE FINISH LINE. Where a floor stops and where BASE goes are two different
# questions, and answering only the second is what put a kitchen half its size.
# Example: the partition between a dish room and a kitchen is 8.2 ft of a 17.3 ft
# boundary — the rest is an open pass-through, too wide for any door seal. The
# estimator's ring runs the full 17.3 ft anyway, because the FINISH changes on
# that line whether or not a wall is standing on it, and the drawing says so:
# a light 15.8 ft stroke lies collinear with the partition, carrying the line
# across the opening to the far wall.
#
# So a grid line that already carries a real wall may have that line CONTINUED
# by light ink lying on it. The wall is the licence — pure hatch never becomes a
# boundary this way, because a line with no wall on it gets nothing. What this
# does NOT do is claim base: base rides wall-backed runs only (ring_wall_runs),
# which is why derive_base still puts base on the 8.2 ft of partition and not
# across the opening.
CONTINUE_TOL_FT = 0.30    # how close light ink must lie to the wall's own line
CONTINUE_MIN_FT = 2.0     # ...and how long, before it may carry a boundary
CONTINUE_TOUCH_FT = 1.5   # ...and how near a wall's END it must start, to be CONTINUING it

# Two wall lines closer together than this are the two FACES of one wall, and the
# sliver between them is not a room. Kept as separate grid lines on purpose (the
# flood simply never enters a cell whose every edge is wall), but coordinates
# nearer than this collapse — they are the same face drawn twice.
SNAP_FT = 0.08

# A flood that fills more than this many cells has escaped into the building.
MAX_CELLS = 4000

# A flood that swallows this share of the whole grid did not find a room, it
# found the building. (The grid's own border is NOT an escape test: the grid is
# built out of the wall lines, so its outermost edge IS a wall, and a room
# against the outside wall touches it legitimately. Testing the border was the
# first version of this and it refused 146 of 167 rooms.)
#
# 0.9, not 0.5. Half the grid sounds generous until the room IS half the
# building: one dining room filled 120 cells against a budget of 119 and
# was refused for it, and so was the service area beside it — the two biggest
# spaces on the sheet, refused for being big. The real leak test is the ring
# leaving the drawing it was seeded in (escaped_region, in the detect drive),
# which knows where the estimator is working; this is only a backstop against a
# flood with nothing bounding it at all.
MAX_GRID_FRAC = 0.9


def _axis(lines, lo, hi, snap):
    """Sorted, de-duplicated grid coordinates from one axis's wall lines.

    `snap` is NORMALIZED, not feet: every coordinate in this module is a
    fraction of the sheet, and mixing the two collapsed a 144 ft sheet's whole
    arrangement into a 5x6 grid on the first run."""
    cs = sorted({m.c for m in lines if lo <= m.c <= hi})
    out = []
    for c in cs:
        if not out or c - out[-1] > snap:
            out.append(c)
    return out


class _Run:
    """A (c, lo, hi) the sealing pass can treat like a wall line."""
    __slots__ = ("c", "lo", "hi")

    def __init__(self, c, lo, hi):
        self.c, self.lo, self.hi = c, lo, hi


def _light_faces(payload_tiles, fx, fy):
    """Axial LIGHT ink, as (c, lo, hi) runs — the candidate continuations."""
    import wall_network
    V, H, _fx, _fy = wall_network.collect_faces(payload_tiles)
    cv = wall_network.chain_faces(V, fy, fx)
    ch = wall_network.chain_faces(H, fx, fy)
    return ([f for f in cv if f.w < wall_network.HEAVY_PT],
            [f for f in ch if f.w < wall_network.HEAVY_PT])


def _continued(lines, light, c, tol, ctol, min_len, touch):
    """The wall runs on this grid line, plus the light ink that CARRIES THEM ON.

    Two guards, both learned the hard way. The line must already have a wall on
    it — the wall is the licence, so pure hatch contributes nothing. And the
    light run must actually touch a wall's END: merely lying on the same line is
    not continuing it, and admitting that cut a 469 SF office in half on the
    first pass, because some light stroke halfway across the room shared the
    line with a wall at the far side."""
    walls = [m for m in lines if abs(m.c - c) <= tol]
    if not walls:
        return lines
    ends = [m.lo for m in walls] + [m.hi for m in walls]
    out = list(lines)
    for f in light:
        if abs(f.c - c) > ctol or (f.hi - f.lo) < min_len:
            continue
        if any(abs(f.lo - e) <= touch or abs(f.hi - e) <= touch for e in ends):
            out.append(_Run(c, f.lo, f.hi))
    return out


def _sealed_runs(lines, c, tol, door_max):
    """The wall coverage of one grid line, with its doorways closed.

    Union the wall intervals sitting on this line, then fill every interior gap
    up to `door_max`. Returns a sorted list of (lo, hi) runs."""
    ivs = sorted((m.lo, m.hi) for m in lines if abs(m.c - c) <= tol)
    if not ivs:
        return []
    merged = [list(ivs[0])]
    for a, b in ivs[1:]:
        if a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    sealed = [merged[0]]
    for a, b in merged[1:]:
        if a - sealed[-1][1] <= door_max:      # a door, not the end of the wall
            sealed[-1][1] = max(sealed[-1][1], b)
        else:
            sealed.append([a, b])
    return [(a, b) for a, b in sealed]


def _inside_len(runs, lo, hi):
    """How much of [lo, hi] lies inside `runs`."""
    tot = 0.0
    for a, b in runs:
        x, y = max(lo, a), min(hi, b)
        if y > x:
            tot += y - x
    return tot


def _contour(cells, xs, ys):
    """Outline of a set of grid cells as a closed rectilinear ring.

    Every cell contributes the sides its neighbours do not cover, wound
    clockwise in screen space (y down), and the sides chain end-to-start into
    loops. The longest loop is the room; the rest are holes (a column, a shaft)
    and are dropped — a floor polygon with a hole in it is not something the
    canvas or the bid can carry today.
    """
    edges = {}
    for (i, j) in cells:
        x0, x1 = xs[i], xs[i + 1]
        y0, y1 = ys[j], ys[j + 1]
        if (i, j - 1) not in cells:
            edges[(x0, y0)] = (x1, y0)
        if (i + 1, j) not in cells:
            edges[(x1, y0)] = (x1, y1)
        if (i, j + 1) not in cells:
            edges[(x1, y1)] = (x0, y1)
        if (i - 1, j) not in cells:
            edges[(x0, y1)] = (x0, y0)
    loops = []
    while edges:
        start = next(iter(edges))
        loop = [start]
        cur = edges.pop(start)
        while cur != start:
            loop.append(cur)
            nxt = edges.pop(cur, None)
            if nxt is None:                      # open chain — malformed, drop it
                loop = []
                break
            cur = nxt
        if loop:
            loops.append(loop)
    if not loops:
        return []
    ring = max(loops, key=len)
    out = []
    n = len(ring)
    for k in range(n):
        ax, ay = ring[(k - 1) % n]
        bx, by = ring[k]
        cx, cy = ring[(k + 1) % n]
        # drop a vertex that continues straight through
        if (ax == bx == cx) or (ay == by == cy):
            continue
        out.append([bx, by])
    return out


def trace_cells(payload_tiles, seed_norm, *, min_w=wall_boxes.MIN_W_PT, network=True,
                cover=COVER, max_cells=MAX_CELLS, max_grid_frac=MAX_GRID_FRAC,
                door_max=DOOR_MAX_FT):
    """Seed → wall-following rectilinear ring from tiled sheet-vectors payloads."""
    mv, mh, fx, fy, meta = wall_boxes.wall_lines(payload_tiles, min_w=min_w, network=network)
    if meta.get("status"):
        return {"status": meta["status"]}
    sx, sy = seed_norm
    tol_x, tol_y = SNAP_FT / fx, SNAP_FT / fy

    # the grid spans the fetched window, so its border is the window's border
    x_lo = min([m.c for m in mv], default=sx)
    x_hi = max([m.c for m in mv], default=sx)
    y_lo = min([m.c for m in mh], default=sy)
    y_hi = max([m.c for m in mh], default=sy)
    xs = _axis(mv, x_lo, x_hi, tol_x)
    ys = _axis(mh, y_lo, y_hi, tol_y)
    if len(xs) < 2 or len(ys) < 2:
        return {"status": "open", "reason": "no wall grid", "v_lines": len(mv), "h_lines": len(mh)}
    if not (xs[0] <= sx <= xs[-1] and ys[0] <= sy <= ys[-1]):
        return {"status": "open", "reason": "seed outside the wall grid"}

    def cell_of(x, y):
        i = max(0, min(len(xs) - 2, _bisect(xs, x)))
        j = max(0, min(len(ys) - 2, _bisect(ys, y)))
        return i, j

    si, sj = cell_of(sx, sy)
    nx, ny = len(xs) - 1, len(ys) - 1

    # Each grid line's sealed coverage, computed once — the flood asks about the
    # same lines thousands of times, and sealing is a sort per line.
    lv, lh = _light_faces(payload_tiles, fx, fy)
    vruns = [_sealed_runs(_continued(mv, lv, x, tol_x, CONTINUE_TOL_FT / fx,
                                     CONTINUE_MIN_FT / fy, CONTINUE_TOUCH_FT / fy),
                          x, tol_x, door_max / fy) for x in xs]
    hruns = [_sealed_runs(_continued(mh, lh, y, tol_y, CONTINUE_TOL_FT / fy,
                                     CONTINUE_MIN_FT / fx, CONTINUE_TOUCH_FT / fx),
                          y, tol_y, door_max / fx) for y in ys]

    def v_blocked(i, j):
        """the vertical grid line at xs[i], alongside cell row j"""
        lo, hi = ys[j], ys[j + 1]
        span = hi - lo
        return span <= 0 or _inside_len(vruns[i], lo, hi) >= cover * span

    def h_blocked(i, j):
        lo, hi = xs[i], xs[i + 1]
        span = hi - lo
        return span <= 0 or _inside_len(hruns[j], lo, hi) >= cover * span

    filled = set()
    stack = [(si, sj)]
    budget = min(max_cells, max(4, int(nx * ny * max_grid_frac)))
    while stack:
        i, j = stack.pop()
        if (i, j) in filled:
            continue
        filled.add((i, j))
        if len(filled) > budget:
            return {"status": "open", "reason": "flood ran away", "cells": len(filled),
                    "grid": [nx, ny]}
        if i > 0 and not v_blocked(i, j):
            stack.append((i - 1, j))
        if i < nx - 1 and not v_blocked(i + 1, j):
            stack.append((i + 1, j))
        if j > 0 and not h_blocked(i, j):
            stack.append((i, j - 1))
        if j < ny - 1 and not h_blocked(i, j + 1):
            stack.append((i, j + 1))
    ring = _contour(filled, xs, ys)
    if len(ring) < 4:
        return {"status": "open", "reason": "no contour", "cells": len(filled)}
    x0 = min(p[0] for p in ring); x1 = max(p[0] for p in ring)
    y0 = min(p[1] for p in ring); y1 = max(p[1] for p in ring)
    return {"status": "ok", "verts_norm": ring, "cells": len(filled),
            "v_lines": len(mv), "h_lines": len(mh),
            "bbox_ft": [round((x1 - x0) * fx, 2), round((y1 - y0) * fy, 2)]}


def _bisect(arr, v):
    """index i such that arr[i] <= v < arr[i+1] (clamped by the caller)"""
    lo, hi = 0, len(arr) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if arr[mid] <= v:
            lo = mid
        else:
            hi = mid - 1
    return lo
