"""Drawing-level revision compare and slip-sheet carry-forward (revisions P1).

Premium's own implementation of the behaviour OpenTakeoff ships as its visual
revision overlay and slip-sheet (#579): no OpenTakeoff source is copied here
(that code post-dates the AGPL relicensing; THIRD-PARTY-NOTICES.md). Design and
verification: docs/design/REVISION_OVERLAY.md.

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

# A count marker has no area; it is tested as a small disc this wide (canvas px)
COUNT_RADIUS_PX = 6.0
# A linear run is tested as a band this wide around its centreline
LINEAR_BAND_PX = 2.0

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
        return {**al, "refined": False}
    out = dict(al)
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
            prefix: str = "crg") -> list[dict]:
    """Changed segments grouped into regions: a grid union-find joins segments
    whose boxes are within ``dist``, then groups whose boxes are within
    ``dist`` merge until none are. A group with both kinds is "modified".
    Linear in the segment count for a typical addendum (5 000 changed lines
    stay interactive)."""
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
        g = groups.setdefault(find(i), {"box": list(boxes[i]), "kinds": set(), "n": 0, "first": i})
        b = boxes[i]
        g["box"] = [min(g["box"][0], b[0]), min(g["box"][1], b[1]), max(g["box"][2], b[2]), max(g["box"][3], b[3])]
        g["kinds"].add(kind)
        g["n"] += 1
    merged = sorted(groups.values(), key=lambda g: g["first"])
    changed = True
    while changed:   # the group-box flood: a group near another group's box joins it
        changed = False
        out: list[dict] = []
        for g in merged:
            for h in out:
                gx, gy = _gap(g["box"], h["box"])
                if gx <= dist and gy <= dist:
                    h["box"] = [min(h["box"][0], g["box"][0]), min(h["box"][1], g["box"][1]),
                                max(h["box"][2], g["box"][2]), max(h["box"][3], g["box"][3])]
                    h["kinds"] |= g["kinds"]
                    h["n"] += g["n"]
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
        regions.append({"id": f"{prefix}-{k}", "type": typ, "bounds": box, "hull": bbox_polygon(box, pad),
                        "segment_count": g["n"]})
    return regions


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
    regions = cluster([(s, "removed") for s in removed] + [(s, "added") for s in added])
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
    regions = cluster(items, dist=0.5 * to_canvas, pad=2.0 * to_canvas, prefix="crg-r")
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

def shape_geometry(shape: dict, w_px: float, h_px: float):
    """The shapely geometry a shape occupies on its sheet, in canvas px:
    polygons (with holes) as areas, linear runs as a thin band, counts as a
    small disc. Every kind is tested: a base or wall run along a moved wall
    must be flagged as surely as the room it bounds."""
    from shapely.geometry import LineString, MultiPoint, Point, Polygon
    verts = shape.get("verts_norm") or []
    pts = [(float(p[0]) * w_px, float(p[1]) * h_px) for p in verts if isinstance(p, (list, tuple)) and len(p) >= 2]
    if not pts:
        return None
    role = shape.get("measure_role") or ""
    if role == "count" or len(pts) == 1:
        return (MultiPoint(pts) if len(pts) > 1 else Point(pts[0])).buffer(COUNT_RADIUS_PX)
    if role in ("linear", "surface_area", "wall") or len(pts) == 2 or shape.get("open"):
        return LineString(pts).buffer(LINEAR_BAND_PX)
    holes = [[(float(p[0]) * w_px, float(p[1]) * h_px) for p in h] for h in shape.get("verts_norm_holes") or []
             if isinstance(h, list) and len(h) >= 3]
    poly = Polygon(pts, holes or None)
    if not poly.is_valid:
        poly = poly.buffer(0)
    return poly


def regions_hit(shape: dict, regions: list[dict], w_px: float, h_px: float) -> list[dict]:
    from shapely.geometry import Polygon
    geom = shape_geometry(shape, w_px, h_px)
    if geom is None or geom.is_empty:
        return []
    gx0, gy0, gx1, gy1 = geom.bounds
    out = []
    for r in regions:
        b = r["bounds"]
        if b[0] - HULL_PAD_PX > gx1 or b[2] + HULL_PAD_PX < gx0 or b[1] - HULL_PAD_PX > gy1 or b[3] + HULL_PAD_PX < gy0:
            continue
        if geom.intersects(Polygon(r["hull"])):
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
        hits = regions_hit(s, regions, *base_px)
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
