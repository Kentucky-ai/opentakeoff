"""Drawing-level revision compare and slip-sheet carry-forward (revisions P1).

Premium's own implementation of the behaviour OpenTakeoff ships as its visual
revision overlay and slip-sheet (#579). The ink-level takeoff test, the revision
cloud, the rescaled re-issue, the text-layer diff and the revision delta ledger
port OpenTakeoff #677 (Pallavi Kumari, AGPL-3.0, credited in
THIRD-PARTY-NOTICES.md). Design and verification: docs/design/REVISION_OVERLAY.md.

Pure geometry: no FastAPI, no file IO, no model call. ``main.py`` reads the
segments (``sheet_image.extract_sheet_vectors``) or renders the pages
(``sheet_image.render_sheet_image``) and hands them here.

Frames. Every coordinate in this module is a CANVAS PIXEL of the BASE sheet:
page points × 2 (the canvas renders at RENDER_SCALE 2, and the
tolerances — 1 px endpoint match, 30 px clustering — are in that unit).
``alignment`` maps an INCOMING point into the base frame:

    p_base = scale · R(rotation) · p_incoming + (dx, dy)

The rules it keeps (the open-source design's, docs/design/REVISION_OVERLAY.md):

* never guess a sheet pair — a sheet number shared by two pages on either side
  is ambiguous and is never paired automatically;
* a carried shape whose outline, run or point crosses changed linework is a
  pencil suggestion for review, never a silent edit: the kept original stays
  on its sheet and keeps counting until the estimator keeps the suggestion;
* raster (pixel) compare is the fallback for scans, and says so.
"""
from __future__ import annotations

import math
import re
from typing import Iterable

PX_PER_PT = 2.0

MATCH_TOL_PX = 1.0       # endpoint tolerance for "the same line" (half a point)
CLUSTER_PX = 30.0        # changed lines this close join one region (15 pt ≈ 5 in at 1/4" scale)
HULL_PAD_PX = 4.0        # a region's outline sits this far outside its lines
GRID_PX = 25.0           # spatial grid cell for the line match
COVER_TOL_PX = 1.5       # a line lying this close along the other sheet's linework is not a change
MIN_PIECE_PX = 3.0       # a leftover stretch of a mostly-covered line shorter than this is noise, not a change

# Markups: a note's anchor is tested as a small disc this wide, a stroke as a band this wide (canvas px)
COUNT_RADIUS_PX = 6.0
LINEAR_BAND_PX = 2.0
# Takeoff shapes are tested against the changed INK of a region (its changed lines, its hot raster cells), not its box:
# a slab inside the box of a long changed dashed line is not on the change (OpenTakeoff #677). A count mark is a
# marker drawn ~8 pt across, so ink within 16 px of its point touches it; a run within 6 px of changed ink; a polygon
# whose outline or inside holds changed ink (or lies within 4 px of it).
COUNT_HIT_PX = 16.0
LINEAR_HIT_PX = 6.0
POLY_HIT_PX = 4.0

# Auto vector/raster choice: a sheet with no linework, or one mostly covered by
# placed pictures with little linework (a scan wrapper: the image plus its
# frame), is treated as a scan. A sparse but real vector sheet stays vector.
SCAN_MAX_SEGS = 2000
SCAN_IMAGE_FRAC = 0.5

REVIEW_REASON = "Check after revision"


# ── alignment ────────────────────────────────────────────────────────────────

def identity() -> dict:
    return {"dx": 0.0, "dy": 0.0, "scale": 1.0, "rotation": 0.0, "confidence": 0.1, "method": "identity",
            "details": "no offset"}


def normalize_alignment(a: dict | None) -> dict:
    a = dict(a or {})
    scale = a.get("scale")
    out = {"dx": float(a.get("dx") or 0.0), "dy": float(a.get("dy") or 0.0),
           "scale": 1.0 if scale is None else float(scale), "rotation": float(a.get("rotation") or 0.0)}
    if not all(math.isfinite(v) for v in out.values()) or out["scale"] <= 0:
        raise ValueError("alignment must be finite with a positive scale")
    for k in ("confidence", "method", "details"):
        if k in a:
            out[k] = a[k]
    return out


def apply(al: dict, x: float, y: float) -> tuple[float, float]:
    """incoming → base"""
    s, r = al.get("scale", 1.0) or 1.0, math.radians(al.get("rotation", 0.0) or 0.0)
    c, n = math.cos(r) * s, math.sin(r) * s
    return c * x - n * y + al.get("dx", 0.0), n * x + c * y + al.get("dy", 0.0)


def invert(al: dict, x: float, y: float) -> tuple[float, float]:
    """base → incoming"""
    s, r = al.get("scale", 1.0) or 1.0, math.radians(al.get("rotation", 0.0) or 0.0)
    x, y = x - al.get("dx", 0.0), y - al.get("dy", 0.0)
    c, n = math.cos(-r) / s, math.sin(-r) / s
    return c * x - n * y, n * x + c * y


def is_identity(al: dict) -> bool:
    return (abs(al.get("dx", 0)) < 1e-9 and abs(al.get("dy", 0)) < 1e-9
            and abs((al.get("scale") or 1) - 1) < 1e-12 and abs(al.get("rotation") or 0) < 1e-12)


def segments_extent(segs: list) -> dict | None:
    """Bounding box of a list of segments."""
    if not segs:
        return None
    xs = [v for s in segs for v in (s[0], s[2])]
    ys = [v for s in segs for v in (s[1], s[3])]
    mnx, mxx, mny, mxy = min(xs), max(xs), min(ys), max(ys)
    return {"minX": mnx, "minY": mny, "maxX": mxx, "maxY": mxy, "width": mxx - mnx, "height": mxy - mny}


def prominent_orthogonal_lines(segs: list, min_length: float = 200.0) -> tuple[list, list]:
    """Long horizontal and vertical lines (sheet borders, grid lines) → (horizontal, vertical)."""
    hz, vt = [], []
    for s in segs:
        dx, dy = abs(s[2] - s[0]), abs(s[3] - s[1])
        if dy < 1.0 and dx >= min_length:
            hz.append(s)
        elif dx < 1.0 and dy >= min_length:
            vt.append(s)
    return hz, vt


def auto_align(base: list, incoming: list, page_w: float, page_h: float) -> dict:
    """A translation that puts the incoming sheet on the base: by the extent of
    the drawing when the two extents agree in size, else by the long border
    lines; identity (confidence 0.1) when neither holds."""
    if not base or not incoming:
        return {**identity(), "details": "empty segments"}
    eb, ei = segments_extent(base), segments_extent(incoming)
    if eb and ei:
        dw, dh = abs(eb["width"] - ei["width"]), abs(eb["height"] - ei["height"])
        if dw <= eb["width"] * 0.03 and dh <= eb["height"] * 0.03:
            dx, dy = eb["minX"] - ei["minX"], eb["minY"] - ei["minY"]
            if abs(dx) <= page_w * 0.25 and abs(dy) <= page_h * 0.25:
                return {"dx": dx, "dy": dy, "scale": 1.0, "rotation": 0.0, "confidence": 0.9,
                        "method": "auto_frame", "details": f"aligned by drawing frame (dx={dx:.1f}, dy={dy:.1f})"}
    lim = min(page_w, page_h) * 0.25
    bh, bv = prominent_orthogonal_lines(base, lim)
    ih, iv = prominent_orthogonal_lines(incoming, lim)
    if bh and ih and bv and iv:
        dx = min(s[0] for s in bv) - min(s[0] for s in iv)
        dy = min(s[1] for s in bh) - min(s[1] for s in ih)
        if abs(dx) <= page_w * 0.25 and abs(dy) <= page_h * 0.25:
            return {"dx": dx, "dy": dy, "scale": 1.0, "rotation": 0.0, "confidence": 0.8,
                    "method": "auto_linework", "details": f"aligned by prominent border lines (dx={dx:.1f}, dy={dy:.1f})"}
    return {**identity(), "details": "default zero offset"}


def auto_align_rescaled(base: list, incoming: list, al: dict) -> dict:
    """A re-issue plotted at another size (a half-size set, a re-plot to another paper): the two drawing extents keep
    their proportions (within 2 %) but differ in size by more than 3 %. The uniform scale and offset that lay one
    extent on the other are kept only when more of the linework coincides under them than under ``al`` (a sheet that
    grew on two sides by an added detail is not a re-plot). Returns ``al`` unchanged otherwise."""
    eb, ei = segments_extent(base), segments_extent(incoming)
    if not eb or not ei or ei["width"] <= 50 or ei["height"] <= 50:
        return al
    sx, sy = eb["width"] / ei["width"], eb["height"] / ei["height"]
    if abs(sx - sy) > 0.02 or abs(sx - 1.0) <= 0.03:
        return al
    s = (sx + sy) / 2
    cand = {"dx": eb["minX"] - ei["minX"] * s, "dy": eb["minY"] - ei["minY"] * s, "scale": s, "rotation": 0.0,
            "confidence": 0.85, "method": "auto_frame",
            "details": f"aligned by the drawing frame at another plot size (scale {s:.3f})"}
    before, after = match_count(base, incoming, al), match_count(base, incoming, cand)
    if after <= before or after < 8:
        return al
    return cand


def match_count(base: list, incoming: list, al: dict, sample: int = 1500) -> int:
    """How many of a sample of the incoming lines land on a base line under ``al`` (1 px endpoints)."""
    a = normalize_alignment(al)
    idx: dict = {}
    for s in base:
        k = canonical(*s)
        idx.setdefault((round(k[0]), round(k[1])), []).append(k)
    n = 0
    for s in incoming[::max(1, len(incoming) // sample)]:
        x0, y0 = apply(a, s[0], s[1])
        x1, y1 = apply(a, s[2], s[3])
        k = canonical(x0, y0, x1, y1)
        n += any(segments_match(b, k, MATCH_TOL_PX) for gx in (round(k[0]) - 1, round(k[0]), round(k[0]) + 1)
                 for gy in (round(k[1]) - 1, round(k[1]), round(k[1]) + 1) for b in idx.get((gx, gy), ()))
    return n


def refine_alignment(base: list, incoming: list, al: dict, *, reach: float = 4.0, step: float = 0.5,
                     sample: int = 3000) -> dict:
    """Nudge a translation onto the linework: try offsets within ``reach`` px of ``al`` (``step`` apart) and keep the
    one under which the most incoming segments land on a base segment. Frame alignment reads extents that a revision
    cloud or a re-drawn border shifts by a few pixels; on a real re-issue (942 Olive A1.1, Addendum 1) a 0.5 px
    error turns a third of the unchanged linework red. A sample of the incoming segments is enough, and an endpoint
    hash makes each try a few thousand lookups. Scale and rotation are kept; only dx, dy move."""
    if not base or not incoming:
        return al
    al = normalize_alignment(al)
    idx: dict = {}
    for s in base:
        c = canonical(*s)
        idx.setdefault((round(c[0]), round(c[1])), []).append(c)
    tight = min(MATCH_TOL_PX, step * 0.6)   # sharper than the step, or every offset within 1 px ties
    stride = max(1, len(incoming) // sample)
    pts = []
    for s in incoming[::stride]:
        x0, y0 = apply(al, s[0], s[1])
        x1, y1 = apply(al, s[2], s[3])
        pts.append(canonical(x0, y0, x1, y1))

    def score(ox, oy):
        n = 0
        for c in pts:
            t = (c[0] + ox, c[1] + oy, c[2] + ox, c[3] + oy)
            kx, ky = round(t[0]), round(t[1])
            hit = False
            for gx in (kx - 1, kx, kx + 1):
                for gy in (ky - 1, ky, ky + 1):
                    for b in idx.get((gx, gy), ()):
                        if segments_match(b, t, tight):
                            hit = True
                            break
                    if hit:
                        break
                if hit:
                    break
            n += hit
        return n

    base_score = score(0.0, 0.0)
    best = (base_score, 0.0, 0.0)
    k = int(round(reach / step))
    for i in range(-k, k + 1):
        for j in range(-k, k + 1):
            if i == 0 and j == 0:
                continue
            sc = score(i * step, j * step)
            if sc > best[0] or (sc == best[0] and abs(i) + abs(j) < abs(best[1]) + abs(best[2])):
                best = (sc, i * step, j * step)
    if best[0] <= base_score:
        return {**al, "refined": False, "match_ratio": round(base_score / max(1, len(pts)), 4)}
    out = dict(al)
    out["match_ratio"] = round(best[0] / max(1, len(pts)), 4)     # the share of sampled lines that coincide
    out["dx"] = al["dx"] + best[1]
    out["dy"] = al["dy"] + best[2]
    out["refined"] = True
    out["details"] = (str(al.get("details") or "") + f"; refined on the linework by ({best[1]:+.1f}, {best[2]:+.1f}) px — "
                      f"{best[0]} of {len(pts)} sampled lines match, {base_score} before").lstrip("; ")
    return out


def refine_similarity(base: list, incoming: list, al: dict, *, rounds: tuple = (8.0, 5.0, 3.0, 2.0, 1.5, 1.0),
                      sample: int = 4000) -> dict:
    """Tighten a hand-picked alignment on the linework (ICP on segment endpoints). Two points clicked on a screen
    are good to a pixel or two each; over a 4 000 px sheet that is a 0.1 % scale and a 0.05° rotation error, enough
    to turn every line of the sheet into a removed + an added pair (942 Olive and a half-size re-plot both did).
    Each round matches every sampled incoming endpoint to the nearest base endpoint within a shrinking reach and
    solves the similarity (scale, rotation, translation) that best lays one on the other (Umeyama). Kept only when
    more of the lines coincide afterwards."""
    import numpy as np
    al = normalize_alignment(al)
    if not base or not incoming:
        return al
    B = np.array([(s[0], s[1]) for s in base] + [(s[2], s[3]) for s in base], dtype=float)
    stride = max(1, len(incoming) // sample)
    I = np.array([(s[0], s[1]) for s in incoming[::stride]] + [(s[2], s[3]) for s in incoming[::stride]], dtype=float)
    cell = max(rounds)
    grid: dict = {}
    for j, (x, y) in enumerate(B):
        grid.setdefault((int(x // cell), int(y // cell)), []).append(j)

    def nearest(pts, reach):
        out_i, out_j = [], []
        for i, (x, y) in enumerate(pts):
            cx, cy = int(x // cell), int(y // cell)
            best, bj = reach * reach, -1
            for gx in (cx - 1, cx, cx + 1):
                for gy in (cy - 1, cy, cy + 1):
                    for j in grid.get((gx, gy), ()):
                        d = (B[j][0] - x) ** 2 + (B[j][1] - y) ** 2
                        if d < best:
                            best, bj = d, j
            if bj >= 0:
                out_i.append(i)
                out_j.append(bj)
        return np.array(out_i, dtype=int), np.array(out_j, dtype=int)

    def matched(a):
        c = []
        for s in incoming[::max(1, len(incoming) // 1500)]:
            x0, y0 = apply(a, s[0], s[1])
            x1, y1 = apply(a, s[2], s[3])
            c.append((x0, y0, x1, y1))
        idx: dict = {}
        for s in base:
            k = canonical(*s)
            idx.setdefault((round(k[0]), round(k[1])), []).append(k)
        n = 0
        for t in c:
            k = canonical(*t)
            n += any(segments_match(b, k, MATCH_TOL_PX) for gx in (round(k[0]) - 1, round(k[0]), round(k[0]) + 1)
                     for gy in (round(k[1]) - 1, round(k[1]), round(k[1]) + 1) for b in idx.get((gx, gy), ()))
        return n

    cur = dict(al)
    for reach in rounds:
        P = np.array([apply(cur, x, y) for x, y in I])
        mi, mj = nearest(P, reach)
        if len(mi) < 8:
            break
        d = np.hypot(*(P[mi] - B[mj]).T)
        keep = d <= np.quantile(d, 0.8) + 1e-9           # trim the worst fifth: changed linework matches nothing
        A, T = P[mi][keep], B[mj][keep]
        ma, mt = A.mean(0), T.mean(0)
        a0, t0 = A - ma, T - mt
        var = (a0 ** 2).sum() / len(a0)
        if var < 1e-6:
            break
        U, S, Vt = np.linalg.svd(t0.T @ a0 / len(a0))
        R = U @ Vt
        if np.linalg.det(R) < 0:
            break
        sc = S.sum() / var
        rot = math.degrees(math.atan2(R[1, 0], R[0, 0]))
        tr = mt - sc * (R @ ma)
        # compose: cur' = D ∘ cur, with D(p) = sc·R·p + tr
        s0 = cur["scale"]
        cur = {**cur, "scale": s0 * sc, "rotation": cur["rotation"] + rot,
               "dx": sc * (math.cos(math.radians(rot)) * cur["dx"] - math.sin(math.radians(rot)) * cur["dy"]) + tr[0],
               "dy": sc * (math.sin(math.radians(rot)) * cur["dx"] + math.cos(math.radians(rot)) * cur["dy"]) + tr[1]}
    cur = {k: (float(v) if isinstance(v, (int, float, np.floating)) and not isinstance(v, bool) else v) for k, v in cur.items()}
    cur["rotation"] = (cur["rotation"] + 180.0) % 360.0 - 180.0
    before, after = matched(al), matched(cur)
    if after <= before:
        return {**al, "refined": False}
    cur["refined"] = True
    cur["details"] = (f"your two points, settled on the linework: scale {cur['scale']:.4f}, rotation {cur['rotation']:.2f}° — "
                      f"{after} of the sampled lines match, {before} with the points as picked")
    return cur


def manual_one_point(base_pt, inc_pt) -> dict:
    """ONE pair of matching points (one on each sheet): a pure translation."""
    dx, dy = base_pt[0] - inc_pt[0], base_pt[1] - inc_pt[1]
    return {"dx": dx, "dy": dy, "scale": 1.0, "rotation": 0.0, "confidence": 1.0, "method": "manual",
            "details": f"manual point match ({base_pt[0]}, {base_pt[1]}) -> ({inc_pt[0]}, {inc_pt[1]})"}


def manual_two_point(base_pts, inc_pts) -> dict:
    """Two pairs of matching points (A and B, picked on each sheet): the
    similarity transform — translation, uniform scale and rotation — that maps
    the incoming pair onto the base pair. A re-issued sheet plotted at a
    different size or nudged by a degree aligns exactly."""
    (b1, b2), (i1, i2) = base_pts, inc_pts
    vbx, vby = b2[0] - b1[0], b2[1] - b1[1]
    vix, viy = i2[0] - i1[0], i2[1] - i1[1]
    lb, li = math.hypot(vbx, vby), math.hypot(vix, viy)
    if lb < 1e-6 or li < 1e-6:
        raise ValueError("pick two points apart from each other on each sheet")
    s = lb / li
    rot = math.degrees(math.atan2(vby, vbx) - math.atan2(viy, vix))
    rot = (rot + 180.0) % 360.0 - 180.0
    al = {"dx": 0.0, "dy": 0.0, "scale": s, "rotation": rot}
    x, y = apply(al, i1[0], i1[1])
    al.update(dx=b1[0] - x, dy=b1[1] - y, confidence=1.0, method="manual_two_point",
              details=f"two-point match: scale {s:.4f}, rotation {rot:.2f}°")
    return al


# ── vector diff ──────────────────────────────────────────────────────────────

def canonical(x0, y0, x1, y1) -> tuple:
    """A segment with its endpoints ordered, (x0, y0) <= (x1, y1), so direction never matters."""
    if x0 < x1 or (abs(x0 - x1) < 1e-5 and y0 <= y1):
        return (x0, y0, x1, y1)
    return (x1, y1, x0, y0)


def segments_match(a, b, tol: float = MATCH_TOL_PX) -> bool:
    """The same line: both endpoints within ``tol``, in either direction."""
    if (abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol
            and abs(a[2] - b[2]) <= tol and abs(a[3] - b[3]) <= tol):
        return True
    return (abs(a[0] - b[2]) <= tol and abs(a[1] - b[3]) <= tol
            and abs(a[2] - b[0]) <= tol and abs(a[3] - b[1]) <= tol)


class _Grid:
    """Segments bucketed by the grid cells their box covers; find_and_take
    claims the first unclaimed match, so each base line matches once."""

    def __init__(self, segs: list, cell: float = GRID_PX):
        self.segs, self.cell, self.cells = segs, cell, {}
        for i, s in enumerate(segs):
            for key in self._keys(min(s[0], s[2]), min(s[1], s[3]), max(s[0], s[2]), max(s[1], s[3])):
                self.cells.setdefault(key, []).append(i)

    def _keys(self, x0, y0, x1, y1):
        c = self.cell
        for cx in range(math.floor(x0 / c), math.floor(x1 / c) + 1):
            for cy in range(math.floor(y0 / c), math.floor(y1 / c) + 1):
                yield (cx, cy)

    def find_and_take(self, t, taken: bytearray, tol: float) -> int:
        for key in self._keys(min(t[0], t[2]) - tol, min(t[1], t[3]) - tol,
                              max(t[0], t[2]) + tol, max(t[1], t[3]) + tol):
            for i in self.cells.get(key, ()):
                if not taken[i] and segments_match(self.segs[i], t, tol):
                    taken[i] = 1
                    return i
        return -1


def _pt_seg_d2(px, py, s) -> float:
    ax, ay, bx, by = s
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L <= 1e-12 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    qx, qy = ax + t * dx - px, ay + t * dy - py
    return qx * qx + qy * qy


def covered(segs: list, others: list, tol: float = COVER_TOL_PX, cell: float = GRID_PX) -> list[bool]:
    """For each of ``segs``: does it lie along linework in ``others``? Both endpoints and the midpoint within ``tol``
    of some segment of the other sheet. A re-issue re-exported from CAD splits a wall into two lines, re-flattens an
    arc into other chords or re-draws a bold tag outline half a point over; none of that is a change to the drawing,
    and endpoint equality alone calls all of it removed + added (942 Olive A1.1: every wall-type tag red)."""
    if not segs or not others:
        return [False] * len(segs)
    grid: dict = {}
    for j, o in enumerate(others):
        for cx in range(math.floor((min(o[0], o[2]) - tol) / cell), math.floor((max(o[0], o[2]) + tol) / cell) + 1):
            for cy in range(math.floor((min(o[1], o[3]) - tol) / cell), math.floor((max(o[1], o[3]) + tol) / cell) + 1):
                grid.setdefault((cx, cy), []).append(j)
    t2 = tol * tol
    out = []
    for s in segs:
        ok = True
        for px, py in ((s[0], s[1]), ((s[0] + s[2]) / 2, (s[1] + s[3]) / 2), (s[2], s[3])):
            near = grid.get((math.floor(px / cell), math.floor(py / cell)), ())
            if not any(_pt_seg_d2(px, py, others[j]) <= t2 for j in near):
                ok = False
                break
        out.append(ok)
    return out


def trim_covered(segs: list, others: list, tol: float = COVER_TOL_PX, cell: float = GRID_PX,
                 min_piece: float = MIN_PIECE_PX) -> tuple[list, list]:
    """Split each of ``segs`` into the stretches that lie along collinear linework in ``others`` and the stretches
    that do not → (uncovered pieces, covered pieces). A wall run drawn as one long line and re-issued longer (the
    usual "extend the wall" revision) is the same line over its old length: only the extension is a change. Without
    this the whole line is called added, its region reaches back over every room it bounds, and the takeoff in those
    unchanged rooms is flagged "Check after revision". A segment with no collinear neighbour comes back whole.
    Leftover stretches shorter than ``min_piece`` are noise (an end re-cut by a point or two) and count as covered."""
    if not segs:
        return [], []
    if not others:
        return list(segs), []
    grid: dict = {}
    for j, o in enumerate(others):
        for cx in range(math.floor((min(o[0], o[2]) - tol) / cell), math.floor((max(o[0], o[2]) + tol) / cell) + 1):
            for cy in range(math.floor((min(o[1], o[3]) - tol) / cell), math.floor((max(o[1], o[3]) + tol) / cell) + 1):
                grid.setdefault((cx, cy), []).append(j)
    unc: list = []
    cov: list = []
    for s in segs:
        ax, ay, bx, by = s
        L = math.hypot(bx - ax, by - ay)
        if L < min_piece * 1.5:
            unc.append(s)
            continue
        ux, uy = (bx - ax) / L, (by - ay) / L
        seen: set = set()
        spans = []
        for cx in range(math.floor((min(ax, bx) - tol) / cell), math.floor((max(ax, bx) + tol) / cell) + 1):
            for cy in range(math.floor((min(ay, by) - tol) / cell), math.floor((max(ay, by) + tol) / cell) + 1):
                for j in grid.get((cx, cy), ()):
                    if j in seen:
                        continue
                    seen.add(j)
                    o = others[j]
                    d0 = abs((o[0] - ax) * uy - (o[1] - ay) * ux)
                    d1 = abs((o[2] - ax) * uy - (o[3] - ay) * ux)
                    if d0 > tol or d1 > tol:
                        continue            # not collinear with this line
                    t0 = (o[0] - ax) * ux + (o[1] - ay) * uy
                    t1 = (o[2] - ax) * ux + (o[3] - ay) * uy
                    lo, hi = max(0.0, min(t0, t1)), min(L, max(t0, t1))
                    if hi - lo > 0:
                        spans.append((lo, hi))
        if not spans:
            unc.append(s)
            continue
        spans.sort()
        merged = [list(spans[0])]
        for lo, hi in spans[1:]:
            if lo <= merged[-1][1] + tol:
                merged[-1][1] = max(merged[-1][1], hi)
            else:
                merged.append([lo, hi])
        pos, pieces_unc, pieces_cov = 0.0, [], []
        for lo, hi in merged:
            if lo - pos > 0:
                pieces_unc.append((pos, lo))
            pieces_cov.append((lo, hi))
            pos = hi
        if L - pos > 0:
            pieces_unc.append((pos, L))
        # noise: a leftover stretch that short is covered too (join it to its neighbour)
        real = [(a, b) for a, b in pieces_unc if b - a >= min_piece]
        if len(real) == 1 and real[0] == (0.0, L):
            unc.append(s)
            continue
        at = lambda t: (ax + ux * t, ay + uy * t)
        for a, b in real:
            (x0, y0), (x1, y1) = at(a), at(b)
            unc.append((x0, y0, x1, y1))
        real_set = set(real)
        for a, b in pieces_cov + [p for p in pieces_unc if p not in real_set]:
            if b - a > 0:
                (x0, y0), (x1, y1) = at(a), at(b)
                cov.append((x0, y0, x1, y1))
    return unc, cov


def bbox_polygon(box, pad: float = HULL_PAD_PX) -> list:
    x0, y0, x1, y1 = box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _gap(a, b) -> tuple[float, float]:
    return (max(0.0, a[0] - b[2], b[0] - a[2]), max(0.0, a[1] - b[3], b[1] - a[3]))


def cluster(items: list[tuple[tuple, str]], dist: float = CLUSTER_PX, pad: float = HULL_PAD_PX,
            prefix: str = "crg", keep: str | None = None) -> list[dict]:
    """Changed segments grouped into regions: a grid union-find joins segments
    whose boxes are within ``dist``, then groups whose boxes are within
    ``dist`` merge until none are. A group with both kinds is "modified".
    Linear in the segment count for a typical addendum (5 000 changed lines
    stay interactive). ``keep`` names the key each region keeps its own items
    under ("segments" for changed lines, "cells" for hot raster cells): the
    takeoff test reads that ink, not the region's box."""
    if not items:
        return []
    boxes = [(min(s[0], s[2]), min(s[1], s[3]), max(s[0], s[2]), max(s[1], s[3])) for s, _ in items]
    parent = list(range(len(items)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    cell = max(dist, 1.0)
    grid: dict = {}
    for i, b in enumerate(boxes):
        for cx in range(math.floor(b[0] / cell), math.floor(b[2] / cell) + 1):
            for cy in range(math.floor(b[1] / cell), math.floor(b[3] / cell) + 1):
                grid.setdefault((cx, cy), []).append(i)
    for i, b in enumerate(boxes):
        for cx in range(math.floor((b[0] - dist) / cell), math.floor((b[2] + dist) / cell) + 1):
            for cy in range(math.floor((b[1] - dist) / cell), math.floor((b[3] + dist) / cell) + 1):
                for j in grid.get((cx, cy), ()):
                    if j <= i:
                        continue
                    gx, gy = _gap(b, boxes[j])
                    if gx <= dist and gy <= dist:
                        ri, rj = find(i), find(j)
                        if ri != rj:
                            parent[rj] = ri
    groups: dict[int, dict] = {}
    for i, (seg, kind) in enumerate(items):
        g = groups.setdefault(find(i), {"box": list(boxes[i]), "kinds": set(), "n": 0, "first": i, "items": [], "item_kinds": []})
        g["items"].append(seg)
        g["item_kinds"].append(kind)
        b = boxes[i]
        g["box"] = [min(g["box"][0], b[0]), min(g["box"][1], b[1]), max(g["box"][2], b[2]), max(g["box"][3], b[3])]
        g["kinds"].add(kind)
        g["n"] += 1
    merged = sorted(groups.values(), key=lambda g: g["first"])
    changed = True
    area = lambda b: max(1.0, (b[2] - b[0])) * max(1.0, (b[3] - b[1]))
    while changed:   # the group-box flood: a group near another group's box joins it
        changed = False
        out: list[dict] = []
        for g in merged:
            for h in out:
                gx, gy = _gap(g["box"], h["box"])
                if gx <= dist and gy <= dist:
                    if keep == "segments" and (gx > 0 or gy > 0):
                        # changed linework joins by its ink, not by a box that grew: two groups whose boxes only come
                        # near each other merge when the merged box is not mostly empty (a long changed line's box
                        # swallowed every change along it)
                        u = [min(h["box"][0], g["box"][0]), min(h["box"][1], g["box"][1]),
                             max(h["box"][2], g["box"][2]), max(h["box"][3], g["box"][3])]
                        if area(u) > 4.0 * (area(g["box"]) + area(h["box"]) + dist * dist):
                            continue
                    h["box"] = [min(h["box"][0], g["box"][0]), min(h["box"][1], g["box"][1]),
                                max(h["box"][2], g["box"][2]), max(h["box"][3], g["box"][3])]
                    h["kinds"] |= g["kinds"]
                    h["n"] += g["n"]
                    h["items"] += g["items"]
                    h["item_kinds"] += g["item_kinds"]
                    changed = True
                    break
            else:
                out.append(g)
        merged = out
    regions = []
    for k, g in enumerate(merged, 1):
        kinds = g["kinds"]
        typ = "modified" if len(kinds) > 1 else next(iter(kinds))
        box = [round(v, 3) for v in g["box"]]
        reg = {"id": f"{prefix}-{k}", "type": typ, "bounds": box, "hull": bbox_polygon(box, pad), "segment_count": g["n"]}
        if keep:
            reg[keep] = [tuple(v) for v in g["items"]]
            if keep == "segments":
                reg["kinds"] = list(g["item_kinds"])    # removed / added per segment (the moved-object test reads it)
            if keep == "segments" and typ == "added" and is_revision_cloud(g["items"], box):
                reg["cloud"] = True
        regions.append(reg)
    return regions


def is_revision_cloud(segs: list, bounds) -> bool:
    """A cluster of added lines that is a revision cloud: many short arc chords chained round a perimeter with the
    inside empty. A takeoff inside a cloud is on the change even where no changed line touches it (OpenTakeoff #677)."""
    if len(segs) < 12:
        return False
    w, h = bounds[2] - bounds[0], bounds[3] - bounds[1]
    if w < 30 or h < 30:
        return False
    margin = max(12.0, min(w, h) * 0.18)
    total, near = 0.0, 0
    for s in segs:
        total += math.hypot(s[2] - s[0], s[3] - s[1])
        mx, my = (s[0] + s[2]) / 2, (s[1] + s[3]) / 2
        if min(abs(mx - bounds[0]), abs(bounds[2] - mx), abs(my - bounds[1]), abs(bounds[3] - my)) <= margin:
            near += 1
    return total / len(segs) <= 40 and total >= 2 * (w + h) * 0.7 and near / len(segs) >= 0.65


def diff_vector(base: list, incoming: list, alignment: dict | None = None, tol: float = MATCH_TOL_PX,
                cover: bool = True) -> dict:
    """Base and incoming linework sorted into unchanged / removed (base only) /
    added (incoming only), the incoming moved into the base frame through the
    alignment first; plus the changed regions."""
    al = normalize_alignment(alignment)
    bs = [canonical(*s) for s in base]
    if is_identity(al):
        ins = [canonical(*s) for s in incoming]
    else:
        ins = []
        for s in incoming:
            x0, y0 = apply(al, s[0], s[1])
            x1, y1 = apply(al, s[2], s[3])
            ins.append(canonical(x0, y0, x1, y1))
    taken = bytearray(len(bs))
    # fast path: identical endpoints after rounding to the tolerance
    exact: dict = {}
    for i, s in enumerate(bs):
        exact.setdefault(tuple(round(v / tol) for v in s), []).append(i)
    grid = None
    unchanged, added = [], []
    for s in ins:
        hit = -1
        for i in exact.get(tuple(round(v / tol) for v in s), ()):
            if not taken[i] and segments_match(bs[i], s, tol):
                taken[i], hit = 1, i
                break
        if hit < 0:
            if grid is None:
                grid = _Grid(bs)
            hit = grid.find_and_take(s, taken, tol)
        (unchanged if hit >= 0 else added).append(s)
    removed = [s for i, s in enumerate(bs) if not taken[i]]
    # second pass: lines re-split, re-flattened or re-stroked along the same linework are not changes
    if cover and (removed or added):
        rk, ak = covered(removed, ins), covered(added, bs)
        unchanged += [s for s, c in zip(added, ak) if c]
        removed = [s for s, c in zip(removed, rk) if not c]
        added = [s for s, c in zip(added, ak) if not c]
    # third pass: a line re-issued longer or shorter than the same line is a change only over the stretch that has no
    # collinear partner (extending a wall run must not redden the rooms along its old length)
    if cover and (removed or added):
        if added:
            added, acov = trim_covered(added, bs)
            unchanged += acov
        if removed:
            removed, _ = trim_covered(removed, ins)
    regions = cluster([(s, "removed") for s in removed] + [(s, "added") for s in added], keep="segments")
    return {"method": "vector", "unchanged": unchanged, "removed": removed, "added": added,
            "regions": regions,
            "stats": {"base_count": len(bs), "incoming_count": len(ins), "unchanged_count": len(unchanged),
                      "removed_count": len(removed), "added_count": len(added)}}


# ── raster diff (scans) ──────────────────────────────────────────────────────

RASTER_TOL_PX = 1        # ink within this many raster pixels on the other page is the same ink (anti-aliasing, a half-pixel nudge)
RASTER_SHIFT_FRAC = 0.04  # the residual shift estimated for a scan pair is searched within this share of the page


def _dilate_dark(a, r: int):
    """Darkest value within ``r`` pixels (a minimum filter): ink grown by r, so a one-pixel wobble is not a change."""
    import numpy as np
    h, w = a.shape
    pad = np.pad(a, r, mode="edge")
    out = a.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dx or dy:
                np.minimum(out, pad[r + dy:r + dy + h, r + dx:r + dx + w], out=out)
    return out


def estimate_shift(base_px: bytes, inc_px: bytes, width: int, height: int, frac: float = RASTER_SHIFT_FRAC):
    """The whole-pixel translation (sx, sy) that, applied to the incoming page, lays its ink on the base page's:
    the peak of the FFT cross-correlation of the two ink maps within ``frac`` of the page. A re-scanned or re-plotted
    issue is rarely at the same offset as the earlier one; compared at zero offset every line of the sheet is a change
    (one region over the whole page). Returns (0, 0) when no shift improves on zero."""
    import numpy as np
    total = width * height
    a = np.frombuffer(bytes(base_px), dtype=np.uint8)[:total].astype(np.float32).reshape(height, width)
    b = np.frombuffer(bytes(inc_px), dtype=np.uint8)[:total].astype(np.float32).reshape(height, width)

    def ink(x):
        x = np.clip(np.median(x) - x, 0, None)
        k = x.copy()                       # 3x3 box blur: thin anti-aliased lines still correlate
        k[1:-1, 1:-1] = sum(x[1 + dy:height - 1 + dy, 1 + dx:width - 1 + dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1)) / 9.0
        return k
    A, B = ink(a), ink(b)
    if not A.any() or not B.any():
        return 0, 0
    corr = np.fft.irfft2(np.fft.rfft2(A) * np.conj(np.fft.rfft2(B)), s=A.shape)
    my, mx = max(1, int(height * frac)), max(1, int(width * frac))
    best, bs = -1.0, (0, 0)
    zero = float(corr[0, 0])
    for sy in range(-my, my + 1):
        row = corr[sy % height]
        for_sx = np.concatenate([row[-mx:], row[:mx + 1]])      # sx = -mx .. mx
        i = int(np.argmax(for_sx))
        if for_sx[i] > best:
            best, bs = float(for_sx[i]), (i - mx, sy)
    return bs if best > zero * 1.02 else (0, 0)


def diff_raster(base_px: bytes | list, inc_px: bytes | list, width: int, height: int, *,
                dpi: float = 150, threshold: int = 30, min_blob: int = 4, bin_size: int = 32,
                to_canvas: float = 1.0, tol_px: int = RASTER_TOL_PX) -> dict:
    """Pixel compare of two equal-size 8-bit grayscale buffers (scans). Pixels
    differing by more than ``threshold`` are changed; a ``bin_size`` cell with
    at least ``min_blob`` of them is hot, and touching hot cells merge into one
    region (one per cell would list hundreds on a re-scanned sheet).
    ``to_canvas`` scales raster-pixel bounds into base canvas px."""
    total = width * height
    ink_px = None
    try:
        import numpy as np
        a = np.frombuffer(bytes(base_px), dtype=np.uint8)[:total].astype(np.int16)
        b = np.frombuffer(bytes(inc_px), dtype=np.uint8)[:total].astype(np.int16)
        a2, b2 = a.reshape(height, width), b.reshape(height, width)
        if tol_px > 0:   # ink on one page counts only where the other page has none within tol_px
            # ink on one page that the other page has (nearly) none of within tol_px: the other page's strongest ink
            # nearby is under half this page's. A line nudged by half a pixel stays ink on both, however its
            # anti-aliasing falls, and is not a change.
            ia, ib = 255 - a2, 255 - b2
            iad, ibd = 255 - _dilate_dark(a2, tol_px), 255 - _dilate_dark(b2, tol_px)
            mask = (((ib - iad) > threshold) & (iad * 2 < ib)) | (((ia - ibd) > threshold) & (ibd * 2 < ia))
        else:
            mask = np.abs(a2 - b2) > threshold
        changed = int(mask.sum())
        ink_px = int(((a2 < 255 - threshold) | (b2 < 255 - threshold)).sum())
        rows, cols = -(-height // bin_size), -(-width // bin_size)
        padded = np.zeros((rows * bin_size, cols * bin_size), dtype=np.int32)
        padded[:height, :width] = mask
        counts = padded.reshape(rows, bin_size, cols, bin_size).sum(axis=(1, 3))
        hot = [(int(r), int(c), int(counts[r, c])) for r, c in zip(*np.nonzero(counts >= min_blob))]
    except ImportError:   # pragma: no cover — numpy is a backend requirement
        mask = [1 if abs(base_px[i] - inc_px[i]) > threshold else 0 for i in range(total)]
        changed = sum(mask)
        rows, cols = -(-height // bin_size), -(-width // bin_size)
        cnt: dict = {}
        for i, m in enumerate(mask):
            if m:
                k = ((i // width) // bin_size, (i % width) // bin_size)
                cnt[k] = cnt.get(k, 0) + 1
        hot = [(r, c, n) for (r, c), n in sorted(cnt.items()) if n >= min_blob]
    items, centres = [], []
    for r, c, n in hot:
        x0, y0 = c * bin_size, r * bin_size
        x1, y1 = min(width, x0 + bin_size), min(height, y0 + bin_size)
        items.append(((x0 * to_canvas, y0 * to_canvas, x1 * to_canvas, y1 * to_canvas), "modified"))
        centres.append(((x0 + x1) / 2 * to_canvas, (y0 + y1) / 2 * to_canvas, n))
    try:   # touching hot bins are one region: a labelling of the bin grid (the generic cluster is quadratic on noise)
        import numpy as np
        import revision_raster
        rows, cols = -(-height // bin_size), -(-width // bin_size)
        grid = np.zeros((rows, cols), dtype=bool)
        cnt = np.zeros((rows, cols), dtype=np.int64)
        for r, c, n in hot:
            grid[r, c] = True
            cnt[r, c] = n
        regions = revision_raster.cells_to_regions(grid, cnt, bin_size, width, height, to_canvas)
    except ImportError:   # pragma: no cover — numpy is a backend requirement
        regions = cluster(items, dist=0.5 * to_canvas, pad=2.0 * to_canvas, prefix="crg-r", keep="cells")
    for reg in regions:   # segment_count = changed pixels under the region
        x0, y0, x1, y1 = reg["bounds"]
        reg["segment_count"] = sum(n for cx, cy, n in centres if x0 <= cx <= x1 and y0 <= cy <= y1)
    return {"method": "raster", "dpi": dpi, "regions": regions,
            "stats": {"total_pixels": total, "changed_pixels": changed,
                      "change_ratio": (changed / total) if total else 0.0,
                      "ink_pixels": ink_px}}


# ── sheet pairing ────────────────────────────────────────────────────────────

def normalize_sheet_number(num: str | None) -> str:
    """Sheet-number identity, as sheet_index.norm_sheet_no: case, spaces,
    dashes and underscores fold (A-101 == A101); the dot stays."""
    return re.sub(r"[\s\-_]", "", (num or "").upper())


def match_sheet_sets(base: list[dict], incoming: list[dict]) -> dict:
    """Pair pages 1-to-1 by title-block number, never a guess. Entries:
    {key, sheet_no, ...}. A number on two pages of either side is ambiguous; a
    page with no number is unmatched (the person pairs it by hand)."""
    by_b: dict[str, list] = {}
    by_i: dict[str, list] = {}
    un_b, un_i = [], []
    for s in base:
        n = normalize_sheet_number(s.get("sheet_no"))
        (by_b.setdefault(n, []).append(s) if n else un_b.append(s))
    for s in incoming:
        n = normalize_sheet_number(s.get("sheet_no"))
        (by_i.setdefault(n, []).append(s) if n else un_i.append(s))
    matched, ambiguous = [], []
    for n, bl in by_b.items():
        il = by_i.get(n) or []
        if not il:
            un_b.extend(bl)
        elif len(bl) == 1 and len(il) == 1:
            matched.append({"sheet_no": n, "base": bl[0], "incoming": il[0]})
        else:
            ambiguous.append({"sheet_no": n, "base": bl, "incoming": il})
            un_b.extend(bl)
            un_i.extend(il)
    for n, il in by_i.items():
        if n not in by_b:
            un_i.extend(il)
    return {"matched": matched, "unmatched_base": un_b, "unmatched_incoming": un_i, "ambiguous": ambiguous}


# ── shapes against changed regions ───────────────────────────────────────────

def _shape_kind(shape: dict, pts: list) -> str:
    role = shape.get("measure_role") or ""
    if role == "count" or len(pts) == 1:
        return "count"
    if role in ("linear", "surface_area", "wall") or len(pts) == 2 or shape.get("open"):
        return "linear"
    return "area"


def shape_geometry(shape: dict, w_px: float, h_px: float, pad: bool = False):
    """The shapely geometry a shape occupies on its sheet, in canvas px: polygons (with holes) as areas, linear runs
    (2-point runs included) as a band, count marks (1-vertex marks included) as a disc. Every kind is tested: a base or
    wall run along a moved wall must be flagged as surely as the room it bounds. ``pad`` widens each kind by the
    distance at which changed ink touches it (COUNT_HIT_PX, LINEAR_HIT_PX, POLY_HIT_PX)."""
    from shapely.geometry import LineString, MultiPoint, Point, Polygon
    verts = shape.get("verts_norm") or []
    pts = [(float(p[0]) * w_px, float(p[1]) * h_px) for p in verts if isinstance(p, (list, tuple)) and len(p) >= 2]
    if not pts:
        return None
    kind = _shape_kind(shape, pts)
    if kind == "count":
        return (MultiPoint(pts) if len(pts) > 1 else Point(pts[0])).buffer(COUNT_HIT_PX if pad else COUNT_RADIUS_PX)
    if kind == "linear":
        return LineString(pts).buffer(LINEAR_HIT_PX if pad else LINEAR_BAND_PX)
    holes = [[(float(p[0]) * w_px, float(p[1]) * h_px) for p in h] for h in shape.get("verts_norm_holes") or []
             if isinstance(h, list) and len(h) >= 3]
    poly = Polygon(pts, holes or None)
    if not poly.is_valid:
        poly = poly.buffer(0)
    return poly.buffer(POLY_HIT_PX) if pad else poly


def region_ink(region: dict):
    """What a takeoff must touch to be on a region: its changed lines (vector), its hot cells (raster), else its
    outline (a text change, a revision cloud — a cloud encloses its change)."""
    from shapely.geometry import MultiLineString, Polygon, box
    from shapely.ops import unary_union
    if region.get("cloud") or region.get("text"):
        return Polygon(region["hull"])
    segs = region.get("segments")
    if segs:
        lines = [((s[0], s[1]), (s[2], s[3])) for s in segs if (s[0], s[1]) != (s[2], s[3])]
        if lines:
            return MultiLineString(lines)
    cells = region.get("cells")
    if cells:
        return unary_union([box(*c) for c in cells])
    return Polygon(region["hull"])


def region_inks(regions: list[dict]) -> list:
    """region_ink for each region, prepared once for a sheet's many shapes."""
    from shapely.prepared import prep
    return [prep(region_ink(r)) for r in regions]


def regions_hit(shape: dict, regions: list[dict], w_px: float, h_px: float, inks: list | None = None) -> list[dict]:
    """The changed regions whose ink the shape touches (see shape_geometry / region_ink). A region that only frames
    the shape — the box of a long changed line running round it — is not a hit."""
    geom = shape_geometry(shape, w_px, h_px, pad=True)
    if geom is None or geom.is_empty:
        return []
    if inks is None:
        inks = region_inks(regions)
    gx0, gy0, gx1, gy1 = geom.bounds
    out = []
    for r, ink in zip(regions, inks):
        b = r["bounds"]
        if b[0] - HULL_PAD_PX > gx1 or b[2] + HULL_PAD_PX < gx0 or b[1] - HULL_PAD_PX > gy1 or b[3] + HULL_PAD_PX < gy0:
            continue
        if ink.intersects(geom):
            out.append({"id": r["id"], "type": r["type"], "bounds": r["bounds"]})
    return out


def carry_vertices(verts: list, alignment: dict, base_px: tuple[float, float], inc_px: tuple[float, float]) -> list:
    """Base-sheet verts_norm → incoming-sheet verts_norm through the alignment."""
    (bw, bh), (iw, ih) = base_px, inc_px
    if is_identity(alignment) and abs(bw - iw) < 1e-6 and abs(bh - ih) < 1e-6:
        return [[float(p[0]), float(p[1])] for p in verts]     # the same page, the same geometry: carry it raw
    out = []
    for p in verts:
        x, y = invert(alignment, float(p[0]) * bw, float(p[1]) * bh)
        out.append([round(x / iw, 12), round(y / ih, 12)])     # rounding is for display and pricing, not for carrying
    return out


def uncarry_vertices(verts: list, alignment: dict, base_px: tuple[float, float], inc_px: tuple[float, float]) -> list:
    """Incoming-sheet verts_norm → base-sheet verts_norm: the inverse of carry_vertices."""
    (bw, bh), (iw, ih) = base_px, inc_px
    if is_identity(alignment) and abs(bw - iw) < 1e-6 and abs(bh - ih) < 1e-6:
        return [[float(p[0]), float(p[1])] for p in verts]
    out = []
    for p in verts:
        x, y = apply(alignment, float(p[0]) * iw, float(p[1]) * ih)
        out.append([round(x / bw, 12), round(y / bh, 12)])
    return out


def uncarry_markup(m: dict, base_key: str, alignment: dict, base_px: tuple[float, float], inc_px: tuple[float, float]) -> dict:
    """A carried markup put back on the sheet it came from (the inverse of carry_markup)."""
    al = normalize_alignment(alignment)
    cp = {k: v for k, v in m.items() if k != "carried"}
    cp["sheet_id"] = base_key
    move = lambda p: uncarry_vertices([p], al, base_px, inc_px)[0]
    for k in MARKUP_POINTS:
        p = m.get(k)
        if isinstance(p, (list, tuple)) and len(p) >= 2:
            cp[k] = move(p)
    for k in MARKUP_LISTS:
        if isinstance(m.get(k), list):
            cp[k] = [move(p) if isinstance(p, (list, tuple)) and len(p) >= 2 else p for p in m[k]]
    if isinstance(m.get("w"), (int, float)):
        cp["w"] = round(float(m["w"]) * al["scale"] * inc_px[0] / base_px[0], 7)
    return cp


def carry_shapes(shapes: Iterable[dict], base_key: str, inc_key: str, regions: list[dict],
                 alignment: dict, base_px: tuple[float, float], inc_px: tuple[float, float]) -> dict:
    """Copies of a sheet's takeoff shapes for the sheet that re-issues it.

    Every KEPT shape on ``base_key`` gets a copy on ``inc_key`` (verts moved
    through the alignment). A copy whose geometry crosses a changed region is
    FLAGGED: ``flagged_for_revision`` with the regions it hit. Pending
    suggestions (``origin.reviewed is False``) are not carried — the
    estimator decides them on the sheet they were drawn on.

    Returns {"carried": [{"shape": original, "copy": new, "hits": [...]}],
    "flagged": n, "clean": n, "skipped": [{"id", "reason"}]}. The caller
    decides what lands (main.py: clean copies move, flagged copies are pencil
    suggestions replacing the original)."""
    al = normalize_alignment(alignment)
    out = {"carried": [], "flagged": 0, "clean": 0, "skipped": []}
    inks = region_inks(regions)
    for s in shapes:
        if not isinstance(s, dict) or s.get("sheet_id") != base_key:
            continue
        o = s.get("origin") or {}
        if o.get("reviewed") is False:
            out["skipped"].append({"id": s.get("id"), "reason": "a suggestion still waiting for review"})
            continue
        if not s.get("verts_norm"):
            out["skipped"].append({"id": s.get("id"), "reason": "no geometry"})
            continue
        hits = regions_hit(s, regions, *base_px, inks=inks)
        cp = {k: v for k, v in s.items()}
        cp["sheet_id"] = inc_key
        cp["verts_norm"] = carry_vertices(s["verts_norm"], al, base_px, inc_px)
        if s.get("verts_norm_holes"):
            cp["verts_norm_holes"] = [carry_vertices(h, al, base_px, inc_px) for h in s["verts_norm_holes"]]
        out["carried"].append({"shape": s, "copy": cp, "hits": hits})
        out["flagged" if hits else "clean"] += 1
    return out


# Markup geometry (canvas_export.py draws the same keys): single points and point lists, page fractions.
MARKUP_POINTS = ("at", "target", "from", "to", "tip")
MARKUP_LISTS = ("pts", "points", "rect")


def _markup_pts(m: dict) -> list:
    out = []
    for k in MARKUP_POINTS:
        p = m.get(k)
        if isinstance(p, (list, tuple)) and len(p) >= 2 and all(isinstance(v, (int, float)) for v in p[:2]):
            out.append((float(p[0]), float(p[1])))
    for k in MARKUP_LISTS:
        for p in m.get(k) or []:
            if isinstance(p, (list, tuple)) and len(p) >= 2 and all(isinstance(v, (int, float)) for v in p[:2]):
                out.append((float(p[0]), float(p[1])))
    return out


def markup_hits(m: dict, regions: list[dict], w_px: float, h_px: float) -> list[dict]:
    """The changed regions a markup's ink crosses: a cloud's box as an area, a stroke or arrow as a band, a note's
    anchor as a disc."""
    from shapely.geometry import LineString, Point, Polygon, box
    pts = [(x * w_px, y * h_px) for x, y in _markup_pts(m)]
    if not pts:
        return []
    rect = m.get("rect")
    if m.get("type") == "cloud" and isinstance(rect, list) and len(rect) == 2:
        (ax, ay), (bx, by) = rect
        geom = box(min(ax, bx) * w_px, min(ay, by) * h_px, max(ax, bx) * w_px, max(ay, by) * h_px)
    elif len(pts) >= 2:
        geom = LineString(pts).buffer(LINEAR_BAND_PX)
    else:
        geom = Point(pts[0]).buffer(COUNT_RADIUS_PX)
    return [{"id": r["id"], "type": r["type"], "bounds": r["bounds"]} for r in regions if geom.intersects(Polygon(r["hull"]))]


def carry_markup(m: dict, inc_key: str, alignment: dict, base_px: tuple[float, float], inc_px: tuple[float, float]) -> dict:
    """A copy of a markup on the new sheet: every point through the alignment; an image's width scaled with it."""
    al = normalize_alignment(alignment)
    cp = {k: v for k, v in m.items()}
    cp["sheet_id"] = inc_key
    move = lambda p: carry_vertices([p], al, base_px, inc_px)[0]
    for k in MARKUP_POINTS:
        p = m.get(k)
        if isinstance(p, (list, tuple)) and len(p) >= 2:
            cp[k] = move(p)
    for k in MARKUP_LISTS:
        if isinstance(m.get(k), list):
            cp[k] = [move(p) if isinstance(p, (list, tuple)) and len(p) >= 2 else p for p in m[k]]
    if isinstance(m.get("w"), (int, float)):
        cp["w"] = round(float(m["w"]) * base_px[0] / (al["scale"] * inc_px[0]), 7)
    return cp


def to_px_segments(flat: list, w_px: float, h_px: float) -> list[tuple]:
    """sheet-vectors' flat normalized [ax, ay, bx, by, …] → canvas-px tuples"""
    return [(flat[i] * w_px, flat[i + 1] * h_px, flat[i + 2] * w_px, flat[i + 3] * h_px)
            for i in range(0, len(flat) - 3, 4)]


def is_scan(vec: dict) -> bool:
    segs = int(vec.get("seg_total") or 0)
    return segs == 0 or (float(vec.get("image_frac") or 0) >= SCAN_IMAGE_FRAC and segs < SCAN_MAX_SEGS)


# ── text layer (OpenTakeoff #677) ────────────────────────────────────────────
# The linework compare and the pixel supplement say WHERE a note, a tag or a date changed; the page's own text says
# WHAT it changed from and to. Two PDF writers split one printed line into different runs ("07/16/2025" as "07/" +
# "16/2025"), so runs are joined into printed lines first and compared without their spaces: re-chunked text is no
# change. Runs are {str, x0, y0, x1, y1, rot?} in a sheet's canvas px; nothing here reads a file.

TEXT_POS_TOL_PX = 28.0    # the same line re-issued within this distance (canvas px) is the same place
TEXT_JOIN_PAD_PX = 18.0   # a text change this close to a changed region belongs to it


def coalesce_text_lines(runs: list[dict]) -> list[dict]:
    """Text runs → printed lines {text, x0, y0, x1, y1, rot}: runs on one baseline (per quarter-turn rotation) and of
    one height join, split where the gap is over 1.2 text heights; a faux-bold duplicate run is dropped."""
    by_rot: dict[int, list] = {}
    for r in runs or []:
        t = str(r.get("str") or "").strip()
        if not t:
            continue
        try:
            box = [float(r["x0"]), float(r["y0"]), float(r["x1"]), float(r["y1"])]
        except (KeyError, TypeError, ValueError):
            continue
        rot = int(round(float(r.get("rot") or 0) / 90.0)) * 90 % 360
        by_rot.setdefault(rot, []).append((t, box))
    lines = []
    for rot, items in by_rot.items():
        def axis(b):
            x0, y0, x1, y1 = b
            if rot == 90:
                return y0, y1, (x0 + x1) / 2, max(1.0, x1 - x0)
            if rot == 270:
                return -y1, -y0, (x0 + x1) / 2, max(1.0, x1 - x0)
            if rot == 180:
                return -x1, -x0, (y0 + y1) / 2, max(1.0, y1 - y0)
            return x0, x1, (y0 + y1) / 2, max(1.0, y1 - y0)
        it = sorted(((t, b, axis(b)) for t, b in items), key=lambda v: (v[2][2], v[2][0]))
        rows: list[list] = []
        for v in it:
            if rows:
                ref = rows[-1][0][2]
                if abs(v[2][2] - ref[2]) <= 0.35 * min(ref[3], v[2][3]) and abs(ref[3] - v[2][3]) <= 0.4 * max(ref[3], v[2][3]):
                    rows[-1].append(v)
                    continue
            rows.append([v])
        for row in rows:
            row.sort(key=lambda v: v[2][0])
            text, box, prev = row[0][0], list(row[0][1]), row[0]
            for cur in row[1:]:
                h = max(prev[2][3], cur[2][3])
                gap = cur[2][0] - prev[2][1]
                if cur[0] == prev[0] and gap < -0.5 * (prev[2][1] - prev[2][0]):
                    continue
                if gap <= 1.2 * h:
                    text += (" " if gap > 0.12 * h else "") + cur[0]
                    box = [min(box[0], cur[1][0]), min(box[1], cur[1][1]), max(box[2], cur[1][2]), max(box[3], cur[1][3])]
                else:
                    lines.append({"text": " ".join(text.split()), "x0": box[0], "y0": box[1], "x1": box[2], "y1": box[3], "rot": rot})
                    text, box = cur[0], list(cur[1])
                prev = cur
            lines.append({"text": " ".join(text.split()), "x0": box[0], "y0": box[1], "x1": box[2], "y1": box[3], "rot": rot})
    return [ln for ln in lines if ln["text"]]


def _text_key(t: str) -> str:
    return "".join(t.split())


def diff_text(base_runs: list[dict], inc_runs: list[dict], alignment: dict | None = None,
              pos_tol: float = TEXT_POS_TOL_PX) -> dict:
    """Printed lines of two sheets compared in the BASE frame (the incoming moved through the alignment): the same
    text at the same place is unchanged; other text at the same place is retyped ("modified", before → after);
    the rest is removed or added. → {unchanged_count, items: [{id, type, before?, after?, bounds}]}."""
    al = normalize_alignment(alignment)
    return diff_text_lines(coalesce_text_lines(base_runs), lines_to_base(coalesce_text_lines(inc_runs), al), pos_tol)


def lines_to_base(lines: list[dict], alignment: dict | None) -> list[dict]:
    """Printed lines of the incoming sheet moved into the base frame through the alignment (boxes stay upright)."""
    al = normalize_alignment(alignment)
    il = []
    for ln in lines:
        (ax, ay), (bx, by) = apply(al, ln["x0"], ln["y0"]), apply(al, ln["x1"], ln["y1"])
        il.append({**ln, "x0": min(ax, bx), "y0": min(ay, by), "x1": max(ax, bx), "y1": max(ay, by)})
    return il


def diff_text_lines(bl: list[dict], il: list[dict], pos_tol: float = TEXT_POS_TOL_PX) -> dict:
    """diff_text on printed lines already coalesced, both in the base frame."""
    centre = lambda l: ((l["x0"] + l["x1"]) / 2, (l["y0"] + l["y1"]) / 2)
    near = lambda a, b, pad: a["x0"] - pad <= b["x1"] and a["x1"] + pad >= b["x0"] and a["y0"] - pad <= b["y1"] and a["y1"] + pad >= b["y0"]
    grid: dict = {}
    cell = 200.0
    for j, ln in enumerate(il):
        cx, cy = centre(ln)
        grid.setdefault((int(cx // cell), int(cy // cell)), []).append(j)

    def candidates(ln):
        cx, cy = centre(ln)
        gx, gy = int(cx // cell), int(cy // cell)
        reach = 1 + int(max(ln["x1"] - ln["x0"], ln["y1"] - ln["y0"]) // cell)
        for x in range(gx - reach - 1, gx + reach + 2):
            for y in range(gy - reach - 1, gy + reach + 2):
                yield from grid.get((x, y), ())

    bm, im = [False] * len(bl), [False] * len(il)
    unchanged = 0
    items_mod: list = []
    same_boxes: list = []
    for same_text in (True, False):
        for i, b in enumerate(bl):
            if bm[i]:
                continue
            bc = centre(b)
            best, bj = math.inf, -1
            for j in candidates(b):
                if im[j]:
                    continue
                inc = il[j]
                if same_text and _text_key(b["text"]) != _text_key(inc["text"]):
                    continue
                d = math.dist(bc, centre(inc))
                if (d <= pos_tol or near(b, inc, 10 if same_text else 8)) and d < best:
                    best, bj = d, j
            if bj < 0:
                continue
            bm[i], im[bj] = True, True
            if same_text:
                unchanged += 1
                inc = il[bj]
                same_boxes.append([min(b["x0"], inc["x0"]), min(b["y0"], inc["y0"]), max(b["x1"], inc["x1"]), max(b["y1"], inc["y1"])])
            else:
                inc = il[bj]
                items_mod.append((b, inc))
    items = []
    for b, inc in items_mod:
        items.append({"type": "modified", "before": b["text"], "after": inc["text"],
                      "bounds": [min(b["x0"], inc["x0"]), min(b["y0"], inc["y0"]), max(b["x1"], inc["x1"]), max(b["y1"], inc["y1"])]})
    items += [{"type": "removed", "before": b["text"], "bounds": [b["x0"], b["y0"], b["x1"], b["y1"]]} for b, m in zip(bl, bm) if not m]
    items += [{"type": "added", "after": t["text"], "bounds": [t["x0"], t["y0"], t["x1"], t["y1"]]} for t, m in zip(il, im) if not m]
    for k, it in enumerate(items, 1):
        it["id"] = f"txt-{k}"
        it["bounds"] = [round(v, 3) for v in it["bounds"]]
    return {"unchanged_count": unchanged, "items": items, "base_lines": len(bl), "incoming_lines": len(il),
            "unchanged_boxes": same_boxes}


def drop_text_noise(regions: list[dict], unchanged_boxes: list, pad: float = 6.0) -> tuple[list, int]:
    """Pixel-only regions (``ink``) centred on text the page's text says is unchanged — the same words re-split into
    other runs, re-kerned, re-rendered — are noise, not edits (OpenTakeoff #677). The pixel compare's cells (~40 canvas
    px) are coarser than a line of text, so a blob is judged by its centre and by being mostly that text's band.
    A retyped line is never dropped (it has a text change); nor is shading beside text. → (kept, dropped)."""
    if not unchanged_boxes:
        return regions, 0
    from shapely.geometry import Point, box
    from shapely.ops import unary_union
    same = unary_union([box(b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad) for b in unchanged_boxes])
    kept, dropped = [], 0
    for r in regions:
        b = r["bounds"]
        rb = box(*b)
        if (r.get("ink") and not r.get("text_changes") and same.contains(Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))
                and same.intersection(rb).area >= 0.4 * max(rb.area, 1e-9)):
            dropped += 1
            continue
        kept.append(r)
    return kept, dropped


def attach_text_changes(regions: list[dict], items: list[dict], pad: float = TEXT_JOIN_PAD_PX) -> list[dict]:
    """Each text change joins the changed region it lies on (``text_changes``); one that lies on none becomes its own
    region (``text: True``), so a retyped tag with no linework change is still a change a takeoff can sit on."""
    out = [dict(r) for r in regions]
    n = 0
    for it in items:
        b = it["bounds"]
        near = [r for r in out if not r.get("text") and b[0] - pad <= r["bounds"][2] and b[2] + pad >= r["bounds"][0]
                and b[1] - pad <= r["bounds"][3] and b[3] + pad >= r["bounds"][1]]
        if near:
            hit = near[0]
            # the pixel compare splits one retyped line into blobs: the blobs that show this one change are one region
            for other in [r for r in near[1:] if r.get("ink") and hit.get("ink")]:
                hb, ob = hit["bounds"], other["bounds"]
                hit["bounds"] = [min(hb[0], ob[0]), min(hb[1], ob[1]), max(hb[2], ob[2]), max(hb[3], ob[3])]
                hit["hull"] = bbox_polygon(hit["bounds"], HULL_PAD_PX)
                hit["cells"] = list(hit.get("cells") or []) + list(other.get("cells") or [])
                hit["segment_count"] = (hit.get("segment_count") or 0) + (other.get("segment_count") or 0)
                hit["text_changes"] = list(hit.get("text_changes") or []) + list(other.get("text_changes") or [])
                out.remove(other)
            hit["text_changes"] = list(hit.get("text_changes") or []) + [it]
            continue
        n += 1
        box = [round(v, 3) for v in b]
        out.append({"id": f"crg-t-{n}", "type": it["type"], "bounds": box, "hull": bbox_polygon(box, HULL_PAD_PX),
                    "segment_count": 0, "text": True, "text_changes": [it]})
    return out


# ── revision delta ledger (OpenTakeoff #677) ─────────────────────────────────
# Which drawing change moved which takeoff quantity, for one earlier sheet (base) and the sheet that re-issues it.
# "before" is what the takeoff counted on the earlier issue, "after" what the estimate counts now for the same takeoff
# on the revised sheet. A takeoff is one LINE: a shape kept on the earlier sheet, the same shape moved by the
# slip-sheet (same id), or the suggestion that replaced it once kept (origin.carried.from_shape names the original).
# A carried suggestion still waiting for review does not count yet: its original keeps counting where it was, so the
# line's after is the original's quantity until the person keeps it (status "review"). Before anything is carried
# onto the revised sheet nothing is measured there: an entry's quantity is EXPOSURE (at risk), not a delta.
# Per sheet and unit, delta = attributed + unattributed: each line is attributed to the first change it touches, and a
# quantity that moved where the drawing did not is named in an "unattributed" entry. Read-only: nothing here writes.

LEDGER_UNITS = ("SF", "LF", "EA", "CY")


def shape_quantity(shape: dict, cond: dict | None = None) -> tuple:
    """(quantity, unit) one shape contributes in its condition's priced unit, unrounded (revision_quantity: the one
    quantity function); (None, "") with nothing measured (no scale)."""
    import revision_quantity
    return revision_quantity.priced_quantity(shape, cond)


def _r2(v):
    return None if v is None else round(v + 0.0, 2) + 0.0


def _canon_key(k) -> str:
    return str(k or "").removesuffix("#1")


def build_ledger(regions: list[dict], shapes: list[dict], conditions: list[dict], base: str, incoming: str,
                 alignment: dict, base_px: tuple, inc_px: tuple, *, scale_differs: bool = False,
                 before_by_condition: dict | None = None) -> dict:
    """Which drawing change moved which takeoff quantity, before → after, by CONDITION in its priced unit (plan 2.5:
    roof and floor SF, two fixture types, a slab's CY are separate rows). ``before_by_condition``: the condition totals
    on the earlier sheet when it was carried (the slip-sheet run log), so a carried takeoff deleted and redrawn since
    still has its before (B32)."""
    al = normalize_alignment(alignment)
    (bw, bh), (iw, ih) = base_px, inc_px
    conds = {c.get("id"): c for c in conditions or [] if isinstance(c, dict)}
    b_key, i_key = _canon_key(base), _canon_key(incoming)

    def cond_name(cid):
        c = conds.get(cid) or {}
        return c.get("name") or c.get("finish_tag") or c.get("label") or cid or ""

    def in_base_frame(s):   # an incoming-sheet shape laid on the base sheet through the alignment
        cp = dict(s)
        cp["verts_norm"] = uncarry_vertices(s.get("verts_norm") or [], al, base_px, inc_px)
        if s.get("verts_norm_holes"):
            cp["verts_norm_holes"] = [uncarry_vertices(h, al, base_px, inc_px) for h in s["verts_norm_holes"]]
        return cp

    lines: dict = {}

    def line(key, s):
        if key not in lines:
            lines[key] = {"key": key, "shape_id": s.get("id"), "condition_id": s.get("condition_id"),
                          "condition": cond_name(s.get("condition_id")), "label": s.get("label") or "",
                          "measure_role": s.get("measure_role") or "floor_area", "unit": "", "before": None,
                          "after": None, "state": "", "geoms": [], "pending_id": None, "proposed": None,
                          "before_recorded": True}
        return lines[key]

    measured = False
    pend = []
    for s in shapes or []:
        if not isinstance(s, dict) or not s.get("verts_norm"):
            continue
        sheet = _canon_key(s.get("sheet_id"))
        o = s.get("origin") or {}
        c = o.get("carried") if isinstance(o.get("carried"), dict) else None
        q, unit = shape_quantity(s, conds.get(s.get("condition_id")))
        if sheet == b_key:
            if o.get("reviewed") is False:
                continue                               # a suggestion on the earlier sheet: decided where it was drawn
            ln = line(s.get("id"), s)
            ln.update(before=q, unit=unit or ln["unit"], state="on_earlier")
            ln["geoms"].append(s)
        elif sheet == i_key:
            measured = True
            from_base = c is not None and _canon_key(c.get("from_sheet")) == b_key
            if o.get("reviewed") is False:
                pend.append((s, q, unit, from_base))
                continue
            # a kept piece a new wall split off shares its room's from_shape: it is its own line, new (0 → its area),
            # so the room's line and the piece's add up instead of one overwriting the other (H07 verify)
            split = from_base and bool(c.get("split"))
            key = (c.get("from_shape") or s.get("id")) if from_base and not split else s.get("id")
            ln = line(key, s)
            ln.update(after=q, unit=unit or ln["unit"], shape_id=s.get("id"), condition_id=s.get("condition_id"),
                      condition=cond_name(s.get("condition_id")), label=s.get("label") or ln["label"])
            ln["geoms"].append(in_base_frame(s))
            if split:
                ln["before"], ln["state"] = 0.0, "new"
            elif from_base:
                rec = c.get("before") if isinstance(c.get("before"), dict) else None
                if rec is not None and (rec.get("qty") is None or isinstance(rec.get("qty"), (int, float))):
                    ln["before"] = rec.get("qty")
                    ln["unit"] = ln["unit"] or rec.get("unit") or ""
                elif ln["before"] is None:
                    ln["before"], ln["before_recorded"] = q, False    # carried before the ledger kept the quantity
                ln["state"] = "replaced" if c.get("from_shape") else "moved"
            else:
                ln["state"] = "new"
    for s, q, unit, from_base in pend:
        orig = (s.get("origin") or {}).get("replaces_shape_id")
        fit = ((s.get("origin") or {}).get("refit") or {}).get("state")
        if from_base and orig in lines:
            ln = lines[orig]
            ln.update(pending_id=s.get("id"), proposed=q, state="review", fit=fit)
            ln["geoms"].append(in_base_frame(s))
        elif from_base and fit == "new":
            # a room a new wall split off: proposed, counts nothing yet (before 0, after 0, proposed its area)
            ln = line(s.get("id"), s)
            ln.update(before=0.0, after=0.0, unit=unit, pending_id=s.get("id"), proposed=q, state="review", fit="new")
            ln["geoms"].append(in_base_frame(s))
    for ln in lines.values():
        if ln["state"] == "on_earlier":
            # not carried (or its suggestion dismissed): it keeps counting from the earlier sheet
            ln["after"] = ln["before"] if measured else None
        elif ln["state"] == "review":
            ln["after"] = ln["before"]
        if ln["state"] == "new" and ln["before"] is None:
            ln["before"] = 0.0
        if not measured:
            ln["after"] = None

    inks = region_inks(regions)
    touched: dict[int, list] = {}
    owner: dict = {}
    for key, ln in lines.items():
        hit_idx = set()
        for g in ln["geoms"]:
            for h in regions_hit(g, regions, bw, bh, inks=inks):
                hit_idx.add(h["id"])
        for i, r in enumerate(regions):
            if r["id"] in hit_idx:
                touched.setdefault(i, []).append(key)
                owner.setdefault(key, i)

    def delta(ln):
        if ln["after"] is None or ln["before"] is None:
            return None
        return ln["after"] - ln["before"]

    def line_out(ln, shared=False):
        d = delta(ln)
        out = {k: ln[k] for k in ("key", "shape_id", "condition_id", "condition", "label", "measure_role", "unit", "state")}
        out.update(before=_r2(ln["before"]), after=_r2(ln["after"]), delta=_r2(d), shared=shared)
        if ln["pending_id"]:
            out.update(pending_id=ln["pending_id"], proposed=_r2(ln["proposed"]))
            if ln.get("fit"):
                out["fit"] = ln["fit"]
        if not ln["before_recorded"]:
            out["before_recorded"] = False
        return out

    def sums(keys, touched_only=False):
        """Per condition (in its priced unit): before, after, delta — or, before the carry, the quantity at risk."""
        out = []
        groups: dict = {}
        for k in keys:
            ln = lines[k]
            if not ln["unit"]:
                continue
            groups.setdefault((ln["condition_id"], ln["unit"]), []).append(ln)
        for (cid, unit), ls in sorted(groups.items(), key=lambda kv: (LEDGER_UNITS.index(kv[0][1]) if kv[0][1] in LEDGER_UNITS else 9, str(kv[1][0]["condition"]))):
            before = sum(l["before"] or 0.0 for l in ls)
            after = sum(l["after"] or 0.0 for l in ls) if measured else None
            out.append({"condition_id": cid, "condition": ls[0]["condition"], "unit": unit, "before": _r2(before),
                        "after": _r2(after), "delta": _r2(after - before) if measured else None,
                        "exposure": _r2(0.0 if measured else before)})
        return out

    entries = []
    for i, r in enumerate(regions):
        keys = touched.get(i, [])
        own = [k for k in keys if owner.get(k) == i]
        ls = [lines[k] for k in keys]
        reasons = []
        kinds = {_shape_kind(l["geoms"][0], l["geoms"][0].get("verts_norm") or [0]) for l in ls if l["geoms"]}
        if "count" in kinds:
            reasons.append("count")
        if "linear" in kinds:
            reasons.append("linear")
        if "area" in kinds:
            reasons.append("cloud" if r.get("cloud") else "area")
        if r.get("text_changes"):
            reasons.append("text")
        if scale_differs and ls:
            reasons.append("scale")
        if not ls:
            reasons.append("no_takeoff")
        q = sums(own)
        if not ls:
            status = "no_takeoff"
        elif not measured:
            status = "exposure"
        elif any(lines[k]["state"] == "review" for k in keys):
            status = "review"
        elif any(abs(delta(lines[k]) or 0.0) >= 0.01 for k in keys):
            status = "changed"
        else:
            status = "unchanged"
        kind = ("cloud" if r.get("cloud") else "text" if r.get("text") else "ink" if r.get("ink")
                else "mixed" if r.get("text_changes") else "linework")
        x0, y0, x1, y1 = r["bounds"]
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        ix, iy = invert(al, cx, cy)
        entries.append({
            "id": r["id"], "key": f"{r['type']}:{round(cx / bw * 200)}:{round(cy / bh * 200)}", "kind": kind,
            "change_type": r["type"], "segment_count": r.get("segment_count") or 0,
            "bounds_norm": [round(x0 / bw, 5), round(y0 / bh, 5), round(x1 / bw, 5), round(y1 / bh, 5)],
            "at_incoming": [round(min(1.0, max(0.0, ix / iw)), 5), round(min(1.0, max(0.0, iy / ih)), 5)],
            "text_changes": [{k: t.get(k) for k in ("type", "before", "after") if t.get(k) is not None}
                             for t in r.get("text_changes") or []][:20],
            "lines": [line_out(lines[k], shared=owner.get(k) != i) for k in keys],
            "quantities": q, "status": status, "reasons": reasons})

    unattributed = [k for k, ln in lines.items() if k not in owner and measured and abs(delta(ln) or 0.0) >= 0.01]
    if unattributed:
        entries.append({"id": "unattributed", "key": "unattributed", "kind": "unattributed",
                        "change_type": "unattributed", "segment_count": 0, "bounds_norm": None, "at_incoming": None,
                        "text_changes": [], "lines": [line_out(lines[k]) for k in unattributed],
                        "quantities": sums(unattributed), "status": "unattributed", "reasons": ["unattributed"]})
    recon = []
    groups: dict = {}
    for k, ln in lines.items():
        if ln["unit"]:
            groups.setdefault((ln["condition_id"], ln["unit"]), []).append(k)
    snap = before_by_condition or {}
    seen_conds = set()
    for (cid, unit), keys in sorted(groups.items(), key=lambda kv: (LEDGER_UNITS.index(kv[0][1]) if kv[0][1] in LEDGER_UNITS else 9,
                                                                    str(lines[kv[1][0]]["condition"]))):
        ls = [lines[k] for k in keys]
        name = ls[0]["condition"]
        seen_conds.add(str(cid))
        before = sum(l["before"] or 0.0 for l in ls)
        touched_keys = [k for k in keys if k in owner]
        if not measured:
            # at risk: only the takeoffs a change touches (B40: untouched rooms are not exposure)
            risk = sum(lines[k]["before"] or 0.0 for k in touched_keys)
            recon.append({"condition_id": cid, "condition": name, "unit": unit, "before": _r2(before), "after": None,
                          "delta": None, "attributed": None, "unattributed": None, "reconciles": True, "exposure": _r2(risk)})
            continue
        rec = snap.get(str(cid)) if isinstance(snap.get(str(cid)), dict) else None
        gone = 0.0
        if rec is not None and rec.get("unit") == unit and isinstance(rec.get("qty"), (int, float)):
            # carried shapes deleted since the carry take their "before" with them: the run's own total keeps it
            gone = max(0.0, float(rec["qty"]) - before)
            before += gone
        after = sum(l["after"] or 0.0 for l in ls)
        attr = sum(delta(l) or 0.0 for k, l in zip(keys, ls) if k in owner)
        unat = sum(delta(l) or 0.0 for k, l in zip(keys, ls) if k not in owner) - gone
        d = after - before
        row = {"condition_id": cid, "condition": name, "unit": unit, "before": _r2(before), "after": _r2(after),
               "delta": _r2(d), "attributed": _r2(attr), "unattributed": _r2(unat),
               "reconciles": abs(_r2(attr) + _r2(unat) - _r2(d)) <= 0.011, "exposure": 0.0}
        if gone >= 0.01:
            row["before_from_carry"] = _r2(gone)
        recon.append(row)
    for cid, rec in snap.items():
        # a condition whose every carried shape was deleted since the carry still shows what it was
        if cid in seen_conds or not isinstance(rec, dict) or not measured or not rec.get("unit"):
            continue
        q = float(rec.get("qty") or 0.0)
        if q < 0.01:
            continue
        name = (conds.get(cid) or {}).get("name") or (conds.get(cid) or {}).get("finish_tag") or cid
        recon.append({"condition_id": cid, "condition": name, "unit": rec["unit"], "before": _r2(q), "after": 0.0,
                      "delta": _r2(-q), "attributed": 0.0, "unattributed": _r2(-q), "reconciles": True, "exposure": 0.0,
                      "before_from_carry": _r2(q)})
    unmeasured = sorted(k for k, l in lines.items() if not l["unit"])
    return {"base": base, "incoming": incoming, "measured": measured, "entries": entries, "reconciliation": recon,
            "lines": len(lines), "pending": sum(1 for l in lines.values() if l["state"] == "review"),
            "unmeasured": unmeasured[:50], "scale_differs": bool(scale_differs)}
