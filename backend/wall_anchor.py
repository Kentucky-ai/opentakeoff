"""Wall anchoring for model-drawn floor areas: every corner must sit on the plan's own linework.

The chat proposes a room the way an estimator draws one: it reads the wall runs with
get_sheet_vectors and types each corner from those coordinates. This module is the server's
check that it did: a corner farther than ``tol_in`` (real inches, at the sheet's calibration)
from any drawn stroke is refused, because nothing on the drawing puts a corner there. Hairline
hatch and fixture strokes are ignored (``MIN_WIDTH_PT``), so a plank or tile grid never anchors a
guess. A door or cased opening is crossed on the wall line, so its corners sit at the jambs,
within half a wall of a drawn stroke.

The check reads geometry only. It never moves a vertex: snapping is the model's job, done
from the numbers get_sheet_vectors returns, and a refused corner comes back with the nearest
stroke so the model can fix it.
"""
from __future__ import annotations

import functools
import math
import os
import re
from pathlib import Path

import numpy as np

import sheet_image

MIN_WIDTH_PT = 0.3      # walls, door frames and finish lines; drops 0.24 pt hatch and fixture hairlines
MIN_LEN_FT = 0.5        # drops hatch ticks and lettering strokes
DEFAULT_TOL_IN = 8.0    # measured: 89-100% of an estimator's accepted rings pass per vector sheet (10 jobs)
HAIRLINE_REACH_IN = 24.0  # no wall-weight stroke this close to a corner = a plan drawn in hairline
RASTER_FRAC = 0.3       # page share covered by placed images...
RASTER_MAX_SEGS = 20000 # ...with fewer vector strokes than this: the plan is a picture with a few
                        # dimension/text strokes over it (measured: 6-7k on such sheets; a CAD plan
                        # that also carries a full-page image, 66-76k)


# A corner may sit only on a WALL FACE. Door leaves, swing arcs, casework fronts and floor hatch are drawn at wall weight
# too, and an AI corner anchored to one of them is how outlines end up bound to door swings (tester, Office Building finish plan,
# 2026-11-01). Curve segments (arcs) never anchor; on a layered PDF, door / casework / hatch layers never anchor.
# OTP_ANCHOR_WALL_FACES=0 restores the old any-stroke rule.
WALL_FACES = os.environ.get("OTP_ANCHOR_WALL_FACES", "1") == "1"
NOT_WALL_LAYER = re.compile(r"DOOR|DR\b|SWING|CASE|MILL|CAB|COUNTER|FURN|EQUIP|PATT|HATCH|FLOR|FLOOR|FINISH|ANNO|TEXT|DIM|GRID|"
                            r"FIXT|PLUMB|APPL|SYMB|IDEN|NOTE|CLNG|CEIL|LITE|LIGHT|ELEC|MECH|HVAC|SPRK|ROOF|TOPO|SITE|TAG|LABEL",
                            re.I)


@functools.lru_cache(maxsize=4)
def _strokes(source_dir: str, sheet_key: str, mtime_ns: int, ft_per_pt: float):
    """The page's long wall-face strokes in points, split heavy / all, from the cached page walk."""
    pv = sheet_image._page_vectors(Path(source_dir), sheet_key)
    W, H = pv["W"], pv["H"]
    s = np.asarray(pv["segs"], dtype=np.float64).reshape(-1, 4) * np.array([W, H, W, H])
    w = np.asarray(pv["widths"], dtype=np.float64)
    keep = np.hypot(s[:, 2] - s[:, 0], s[:, 3] - s[:, 1]) * ft_per_pt >= MIN_LEN_FT
    if WALL_FACES:
        flags = np.asarray(pv.get("flags") or [], dtype=np.int64)
        if len(flags) == len(w):
            keep &= (flags & sheet_image.SEG_CURVE) == 0            # an arc is a door swing, never a wall face
        names = pv.get("layer_names") or []
        sl = pv.get("seg_layers") or []
        if names and len(sl) == len(w):
            bad = np.array([bool(NOT_WALL_LAYER.search(n or "")) for n in names] + [False])   # index -1 -> unattributed
            keep &= ~bad[np.asarray(sl, dtype=np.int64)]
    picture = float(pv.get("image_frac") or 0) >= RASTER_FRAC and len(w) < RASTER_MAX_SEGS
    return W, H, picture, s[keep & (w >= MIN_WIDTH_PT)], s[keep]


def _nearest(px: float, py: float, s: np.ndarray):
    """Distance (points) and foot point of the nearest segment in ``s`` to (px, py)."""
    if not len(s):
        return math.inf, None
    a, b = s[:, :2], s[:, 2:]
    d = b - a
    L = (d * d).sum(1)
    t = np.clip(np.where(L > 0, ((px - a[:, 0]) * d[:, 0] + (py - a[:, 1]) * d[:, 1]) / np.where(L > 0, L, 1), 0), 0, 1)
    q = a + d * t[:, None]
    dist = np.hypot(q[:, 0] - px, q[:, 1] - py)
    k = int(dist.argmin())
    return float(dist[k]), (float(q[k, 0]), float(q[k, 1]))


def check_ring(source_dir: Path, sheet_id: str, verts: list, units_per_px: float,
               tol_in: float = DEFAULT_TOL_IN) -> dict:
    """{ok, max_off_in, off: [{index, vertex, off_in, nearest}], hairline_sheet, raster} for one
    ring in the normalized frame.

    ``units_per_px`` is the canvas calibration (feet per canvas pixel; the canvas draws 2 px per
    PDF point). Raises ValueError on an uncalibrated sheet: inches mean nothing without it.
    Corners are measured against the page's cached linework (sheet_image._page_vectors), so a
    dense sheet never truncates the read. Where the strokes near a corner are all hairline (some
    plans draw walls at hatch weight) every long stroke counts, and ``hairline_sheet`` says so.
    A plan placed as a picture has no strokes near its corners: ``raster``, and nothing anchors."""
    if not units_per_px or units_per_px <= 0:
        raise ValueError("sheet has no scale; set it before proposing measured areas")
    ft_per_pt = 2.0 * units_per_px
    fname, _ = sheet_image._parse_key(sheet_id)
    path = Path(source_dir) / Path(fname).name
    if not path.exists():
        raise FileNotFoundError(f"source sheet missing: {fname}")
    W, H, picture, heavy, every = _strokes(str(source_dir), sheet_id, path.stat().st_mtime_ns, ft_per_pt)
    if picture:
        # the plan is a picture: its few strokes are dimensions and text, not walls
        return {"ok": True, "max_off_in": None, "off": [], "hairline_sheet": False, "raster": True}
    reach = HAIRLINE_REACH_IN / 12.0 / ft_per_pt     # points
    off, worst, thin = [], 0.0, False
    for i, (x, y) in enumerate(verts):
        px, py = x * W, y * H
        best, near = _nearest(px, py, heavy)
        if best > reach:
            # no wall-weight stroke anywhere near: this part of the plan is drawn in hairline
            best, near = _nearest(px, py, every)
            thin = thin or near is not None
        d_in = best * ft_per_pt * 12 if near else math.inf
        worst = max(worst, d_in)
        if d_in > tol_in:
            off.append({"index": i, "vertex": [round(x, 5), round(y, 5)],
                        "off_in": None if math.isinf(d_in) else round(d_in, 1),
                        "nearest": None if near is None else [round(near[0] / W, 5), round(near[1] / H, 5)]})
    return {"ok": not off, "max_off_in": None if math.isinf(worst) else round(worst, 1), "off": off,
            "hairline_sheet": thin, "raster": False}


# ── edges: does each side of a ring sit ON a wall face? ──────────────────────────────────────────────────────────────
# check_ring proves the corners touch linework; a ring whose corners sit on lines can still cut across a room (a corner on
# a door leaf, the next on a hatch line) or run inside the wall. The tracing method every estimator uses puts each EDGE on
# a wall face (or across a door / cased opening on the wall line). check_edges reads that per edge and, where a parallel
# wall face lies close beside an off edge, offers the ring moved onto it (suggested_verts) for revise_proposal. Advisory:
# it never moves or refuses anything itself.
EDGE_TOL_IN = 2.0       # a point of an edge is on a face when a parallel wall stroke passes this close (under half a
                        # partition: a side on the wall CENTERLINE is not on a face)
EDGE_ON_SHARE = 0.6     # ...and the edge is on a face when this share of its length is
OPENING_MAX_FT = 8.0    # an off edge this short between two anchored corners may cross a door or cased opening
SNAP_REACH_IN = 18.0    # a parallel face this close beside an off edge, overlapping half of it, is offered as its fix
PARALLEL_COS = 0.995    # ~5.7 degrees


def _parallel_strokes(a: np.ndarray, b: np.ndarray, s: np.ndarray, reach: float) -> np.ndarray:
    """Strokes of ``s`` parallel to a->b whose box comes within ``reach`` (points) of the segment's box."""
    if not len(s):
        return s
    lo, hi = np.minimum(a, b) - reach, np.maximum(a, b) + reach
    box = ((np.maximum(s[:, 0], s[:, 2]) >= lo[0]) & (np.minimum(s[:, 0], s[:, 2]) <= hi[0])
           & (np.maximum(s[:, 1], s[:, 3]) >= lo[1]) & (np.minimum(s[:, 1], s[:, 3]) <= hi[1]))
    c = s[box]
    if not len(c):
        return c
    u = (b - a) / max(float(np.hypot(*(b - a))), 1e-9)
    d = c[:, 2:] - c[:, :2]
    n = np.hypot(d[:, 0], d[:, 1])
    cos = np.abs(d @ u) / np.where(n > 0, n, 1)
    return c[(n > 0) & (cos >= PARALLEL_COS)]


def _point_seg_dist(p: np.ndarray, s: np.ndarray) -> np.ndarray:
    """(len(p), len(s)) distances from points to segments."""
    a, d = s[:, :2], s[:, 2:] - s[:, :2]
    L = (d * d).sum(1)
    t = ((p[:, None, 0] - a[None, :, 0]) * d[None, :, 0] + (p[:, None, 1] - a[None, :, 1]) * d[None, :, 1]) / np.where(L > 0, L, 1)
    t = np.clip(t, 0, 1)
    qx, qy = a[None, :, 0] + d[None, :, 0] * t, a[None, :, 1] + d[None, :, 1] * t
    return np.hypot(qx - p[:, None, 0], qy - p[:, None, 1])


def _edge_share(a: np.ndarray, b: np.ndarray, cand: np.ndarray, tol: float, length_ft: float) -> float:
    if not len(cand):
        return 0.0
    n = int(min(64, max(4, round(length_ft * 2))))
    t = (np.arange(n) + 0.5) / n
    pts = a[None, :] + (b - a)[None, :] * t[:, None]
    return float((_point_seg_dist(pts, cand).min(1) <= tol).mean())


def _snap_shift(a: np.ndarray, b: np.ndarray, cand: np.ndarray, tol: float, reach: float):
    """The perpendicular shift (points, as a vector) that puts a->b on the nearest parallel face beside it, or None."""
    L = float(np.hypot(*(b - a)))
    if not len(cand) or L <= 0:
        return None
    u = (b - a) / L
    nrm = np.array([-u[1], u[0]])
    best = None
    for x0, y0, x1, y1 in cand:
        p0, p1 = np.array([x0, y0]), np.array([x1, y1])
        off0, off1 = float((p0 - a) @ nrm), float((p1 - a) @ nrm)
        off = (off0 + off1) / 2
        if abs(off) <= tol or abs(off) > reach:
            continue
        t0, t1 = sorted((float((p0 - a) @ u), float((p1 - a) @ u)))
        if min(t1, L) - max(t0, 0.0) < 0.5 * L:
            continue
        if best is None or abs(off) < abs(best):
            best = off
    return None if best is None else nrm * best


def _intersect(p, d, q, e):
    cross = d[0] * e[1] - d[1] * e[0]
    if abs(cross) < 1e-9:
        return None
    t = ((q[0] - p[0]) * e[1] - (q[1] - p[1]) * e[0]) / cross
    return p + d * t


def check_edges(source_dir: Path, sheet_id: str, verts: list, units_per_px: float,
                tol_in: float = EDGE_TOL_IN) -> dict:
    """{raster, on_share, off_edges: [{index, from, to, length_ft, on_share, snap_in?}], openings: [index],
    suggested_verts?} for one ring in the normalized frame. Edge ``index`` runs from vertex index to index+1.

    An edge is on a wall face when ``EDGE_ON_SHARE`` of its length lies within ``tol_in`` of a PARALLEL wall-weight stroke
    (the strokes check_ring anchors to: no arcs, no door/casework/hatch layers). An off edge no longer than
    ``OPENING_MAX_FT`` whose two corners are anchored is listed under ``openings`` (a door or cased opening crossed on the
    wall line has no line of its own), not as off. ``suggested_verts`` is the ring with every off edge moved onto the
    nearest parallel face beside it (within ``SNAP_REACH_IN``), corners re-solved where the moved sides meet."""
    if not units_per_px or units_per_px <= 0:
        raise ValueError("sheet has no scale; set it before checking edges")
    ft_per_pt = 2.0 * units_per_px
    fname, _ = sheet_image._parse_key(sheet_id)
    path = Path(source_dir) / Path(fname).name
    if not path.exists():
        raise FileNotFoundError(f"source sheet missing: {fname}")
    W, H, picture, heavy, every = _strokes(str(source_dir), sheet_id, path.stat().st_mtime_ns, ft_per_pt)
    if picture or len(verts) < 3:
        return {"raster": bool(picture), "on_share": None, "off_edges": [], "openings": []}
    to_pt = lambda in_: in_ / 12.0 / ft_per_pt   # noqa: E731
    tol, reach, corner_tol = to_pt(tol_in), to_pt(SNAP_REACH_IN), to_pt(DEFAULT_TOL_IN)
    pts = [np.array([float(x) * W, float(y) * H]) for x, y in verts]
    n = len(pts)
    off_edges, openings, shifts = [], [], [None] * n
    total = on = 0.0
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        length_ft = float(np.hypot(*(b - a))) * ft_per_pt
        if length_ft <= 0:
            continue
        cand = _parallel_strokes(a, b, heavy, reach)
        if not len(cand):                       # a plan drawn in hairline here: every long stroke counts
            cand = _parallel_strokes(a, b, every, reach)
        share = _edge_share(a, b, cand, tol, length_ft)
        total += length_ft
        on += share * length_ft
        if share >= EDGE_ON_SHARE:
            continue
        if length_ft <= OPENING_MAX_FT and all(_nearest(p[0], p[1], heavy if len(heavy) else every)[0] <= corner_tol
                                               for p in (a, b)):
            openings.append(i)
            continue
        row = {"index": i, "from": [round(a[0] / W, 5), round(a[1] / H, 5)], "to": [round(b[0] / W, 5), round(b[1] / H, 5)],
               "length_ft": round(length_ft, 1), "on_share": round(share, 2)}
        shift = _snap_shift(a, b, cand, tol, reach)
        if shift is not None:
            shifts[i] = shift
            row["snap_in"] = round(float(np.hypot(*shift)) * ft_per_pt * 12, 1)
        off_edges.append(row)
    out = {"raster": False, "on_share": round(on / total, 2) if total else None, "off_edges": off_edges,
           "openings": openings}
    if any(s is not None for s in shifts):
        lines = [(pts[i] + (shifts[i] if shifts[i] is not None else 0), pts[(i + 1) % n] - pts[i]) for i in range(n)]
        moved = []
        for i in range(n):
            (p, d), (q, e) = lines[i - 1], lines[i]
            x = _intersect(p, d, q, e)
            if x is None or float(np.hypot(*(x - pts[i]))) > 2 * reach:
                # collinear (or nearly) sides: the corner moves with whichever side moved
                x = pts[i] + next((s for s in (shifts[i], shifts[i - 1]) if s is not None), np.zeros(2))
            moved.append([round(float(min(1.0, max(0.0, x[0] / W))), 5), round(float(min(1.0, max(0.0, x[1] / H))), 5)])
        out["suggested_verts"] = moved
    return out
