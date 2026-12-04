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


def duplicate_of(shape: dict, existing: list) -> str | None:
    """The id of an existing shape (same sheet, same condition, same role: linear or count) this one repeats."""
    role = shape.get("measure_role")
    if role not in ("linear", "count"):
        return None
    for x in existing:
        if (x.get("sheet_id") == shape.get("sheet_id") and x.get("condition_id") == shape.get("condition_id")
                and (x.get("measure_role") or "") == role and coincides(shape.get("verts_norm") or [], x.get("verts_norm") or [])):
            return x.get("id") or "this batch"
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
