"""A proposed run or count that coincides with one already on the sheet under the same condition (owner UI test
2026-12-04: re-running "do a wall takeoff" stacked a second set of model wall runs: "17 possible double counts")."""
from __future__ import annotations

import math

TOL = 0.004          # normalized page units (~0.4% of the page): the same drawn wall / symbol


def _seg_dist(p, a, b) -> float:
    ax, ay, bx, by, px, py = a[0], a[1], b[0], b[1], p[0], p[1]
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _to_line(p, verts) -> float:
    if len(verts) == 1:
        return math.hypot(p[0] - verts[0][0], p[1] - verts[0][1])
    return min(_seg_dist(p, verts[i], verts[i + 1]) for i in range(len(verts) - 1))


def coincides(a: list, b: list, tol: float = TOL) -> bool:
    """Two polylines (or points) are the same run: every vertex of each lies within tol of the other."""
    if not a or not b:
        return False
    return all(_to_line(p, b) <= tol for p in a) and all(_to_line(p, a) <= tol for p in b)


def _length(verts) -> float:
    return sum(math.hypot(verts[i + 1][0] - verts[i][0], verts[i + 1][1] - verts[i][1]) for i in range(len(verts) - 1))


def _samples(verts, step: float):
    """Points along a polyline every `step` (its vertices included)."""
    out = []
    for i in range(len(verts) - 1):
        a, b = verts[i], verts[i + 1]
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        n = max(1, int(math.ceil(d / step)))
        out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n)]
    if verts:
        out.append(tuple(verts[-1]))
    return out


def covered(a: list, others: list, tol: float = TOL) -> float:
    """The share (0..1) of polyline a's length lying within tol of any of the polylines in others."""
    if len(a) < 2 or not others:
        return 0.0
    pts = _samples(a, tol / 2)
    near = [p for p in pts if any(len(o) >= 2 and _to_line(p, o) <= tol for o in others)]
    return len(near) / len(pts)


def overlap_share(a: list, b: list, tol: float = TOL) -> float:
    """How much two runs are the same wall: the share of the SHORTER run lying along the other within tol (0..1).
    Collinear runs that overlap with slightly different ends or vertices still read as the same line."""
    if len(a) < 2 or len(b) < 2:
        return 0.0
    short, long_ = (a, b) if _length(a) <= _length(b) else (b, a)
    return covered(short, [long_], tol)


SAME_RUN = 0.9       # share of a new run already drawn under the condition: a repeat (slightly different vertices)


def duplicate_of(shape: dict, existing: list) -> str | None:
    """The id of an existing shape (same sheet, same condition, same role: linear or count) this one repeats."""
    role = shape.get("measure_role")
    if role not in ("linear", "count"):
        return None
    mine = [x for x in existing if x.get("sheet_id") == shape.get("sheet_id") and x.get("condition_id") == shape.get("condition_id")
            and (x.get("measure_role") or "") == role]
    v = shape.get("verts_norm") or []
    for x in mine:
        if coincides(v, x.get("verts_norm") or []):
            return x.get("id") or "this batch"
    if role == "linear" and len(v) >= 2 and mine:
        # the same run drawn with slightly different vertices, or split / joined differently by a re-read (the A1.0
        # lobby south wall, 2026-12-04): most of its length already lies on runs of the condition
        lines = [x.get("verts_norm") or [] for x in mine]
        if covered(v, lines) >= SAME_RUN:
            best = max(mine, key=lambda x: overlap_share(v, x.get("verts_norm") or []))
            return best.get("id") or "this batch"
    return None


def double_counts(shapes: list) -> list[tuple[str, str]]:
    """(older id, newer id) pairs of coinciding runs / counts already on the canvas, in canvas order."""
    out, seen = [], []
    for s in shapes:
        hit = duplicate_of(s, seen)
        if hit:
            out.append((hit, s.get("id")))
        else:
            seen.append(s)
    return out


LEG_SHARE = 0.5      # share of one leg lying on a wall already drawn: that leg (or its overlapping part) is the wall twice


def covered_legs(verts: list, lines: list, tol: float = TOL) -> list[int]:
    """The legs (segment indexes) of a multi-leg run that half or more lie on other runs within tol. A long run of which
    only one leg repeats a wall already drawn is not a repeat as a whole (duplicate_of misses it) but that leg's
    overlap is the same wall twice (A1.0 lobby south wall, 2026-12-04)."""
    if len(verts) < 2 or not lines:
        return []
    return [i for i in range(len(verts) - 1) if covered([verts[i], verts[i + 1]], lines, tol) >= LEG_SHARE]


def _cut_end(a, b, lines, tol):
    """Walking from b back toward a, the first point not on lines: where the leg a->b stops being the wall twice."""
    pts = _samples([b, a], tol / 2)
    for p in pts:
        if not any(len(o) >= 2 and _to_line(p, o) <= tol for o in lines):
            # snap to the drawn run's own end (projected on this leg) so the two meet instead of overlapping by tol
            ends = [q for o in lines for q in (o[0], o[-1]) if _seg_dist(q, a, b) <= tol and math.dist(q, p) <= 2 * tol]
            if ends:
                q = min(ends, key=lambda q: math.dist(q, p))
                dx, dy = b[0] - a[0], b[1] - a[1]
                L = dx * dx + dy * dy or 1.0
                t = max(0.0, min(1.0, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / L))
                p = (a[0] + t * dx, a[1] + t * dy)
            return [round(p[0], 6), round(p[1], 6)]
    return None


def trim_legs(verts: list, lines: list, tol: float = TOL) -> list | None:
    """The run with the overlapping part of its covered END legs cut back to where the drawn wall ends; None when a
    covered leg sits in the middle (two pieces: flagged, not trimmed) or nothing would be left."""
    legs = covered_legs(verts, lines, tol)
    n = len(verts) - 1
    if not legs or any(0 < i < n - 1 for i in legs) or (n == 1):
        return None
    out = [list(p) for p in verts]
    if n - 1 in legs:
        end = _cut_end(out[-2], out[-1], lines, tol)
        if end is None:
            out.pop()
        else:
            out[-1] = end
    if 0 in legs and len(out) >= 2:
        start = _cut_end(out[1], out[0], lines, tol)
        if start is None:
            out.pop(0)
        else:
            out[0] = start
    return out if len(out) >= 2 and _length(out) > tol else None

def wall_lines(shapes: list, sheet_id) -> list:
    """The wall runs (linear shapes with a wall band, any condition) on one sheet."""
    return [x.get("verts_norm") or [] for x in shapes if x.get("sheet_id") == sheet_id
            and x.get("measure_role") == "linear" and x.get("wall_band") and len(x.get("verts_norm") or []) >= 2]
