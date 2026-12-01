"""Transitions at doorways where the floor finish changes: one threshold per doorway location.

Live 2026-11-05 (customer test): no transition was placed on any job. derive_transitions proposes only butt joints
(two finishes meeting inside one open space); where two rooms of different finishes meet across a wall it withheld the
run as a question ("a threshold in a doorway nothing here can locate"). Most finish changes in a building are exactly
that: a door between the corridor carpet and the unit's plank, between the lobby LVT and the restroom tile.

Each doorway is its own location (sticks: 1). Whether the estimate then buys one whole stick per location (offcuts never
carried to another doorway, some contractors' rule) or pools the LF is the project's transition_sticks estimating rule
(pipeline.ESTIMATING_RULES), defaulting to the company's Settings.

Here, per pair of floor rings of two different finishes on a sheet, a doorway is a door swing's span (hinge to the closed
leaf end, the span derive_base cuts out of base: main._sheet_doorways) whose middle lies within REACH_FT of BOTH rings:
the door opens from one room straight into the other. The leaves of a pair of doors (two spans end to end) are ONE
doorway. Feet on the sheet (the visual frame); no model call.

    thresholds(doorways, rings_a, rings_b) -> [{a, b, p, q, width_ft, sticks}]
"""
from __future__ import annotations

import math

REACH_FT = 1.25          # a doorway's middle this close to a room's floor ring opens into that room (wall + slack)
JOIN_FT = 0.75           # two leaves whose spans end this close are one doorway (a pair of doors)
MIN_W_FT = 1.5           # narrower than this is no door (a swing symbol in a detail, a cabinet door)
MAX_W_FT = 12.0          # wider than this is an overhead or storefront opening, not one stick


def _merge(doorways: list) -> list:
    """Doorway spans with the leaves of a pair joined: [(p, q)] (feet)."""
    spans = [((float(a[0]), float(a[1])), (float(b[0]), float(b[1]))) for a, b in doorways]
    merged = True
    while merged:
        merged = False
        for i in range(len(spans)):
            for j in range(i + 1, len(spans)):
                ends_i, ends_j = spans[i], spans[j]
                if min(math.dist(p, q) for p in ends_i for q in ends_j) <= JOIN_FT:
                    pts = [*ends_i, *ends_j]
                    far = max(((p, q) for p in pts for q in pts), key=lambda pq: math.dist(*pq))
                    spans[i] = far
                    spans.pop(j)
                    merged = True
                    break
            if merged:
                break
    return spans


def thresholds(doorways: list, rings_a: list, rings_b: list) -> list[dict]:
    """[{a, b, p, q, width_ft, sticks}]: each doorway between a ring of finish A and a ring of finish B. rings_*:
    [(id, shapely Polygon in feet)]. A doorway opens between the ring of A and the ring of B nearest its middle."""
    from shapely.geometry import Point
    out = []
    for p, q in _merge(doorways):
        w = math.dist(p, q)
        if not MIN_W_FT <= w <= MAX_W_FT:
            continue
        mid = Point((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        near_a = min(((g.distance(mid), rid) for rid, g in rings_a if g is not None and not g.is_empty), default=None)
        near_b = min(((g.distance(mid), rid) for rid, g in rings_b if g is not None and not g.is_empty), default=None)
        if near_a is None or near_b is None or near_a[0] > REACH_FT or near_b[0] > REACH_FT or near_a[1] == near_b[1]:
            continue
        out.append({"a": near_a[1], "b": near_b[1], "p": p, "q": q, "width_ft": round(w, 2), "sticks": 1})
    return out
