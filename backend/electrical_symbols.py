"""Device symbols from the sheet's OWN legend, counted on messy plans (electrical_takeoff, 2026-10-18).

owner, 2026-10-18: "for electrical symbol detection and really any symbol we need it to work in messy plans".
Untagged devices (receptacles, GFCI, switches, data, floor boxes, j-boxes, disconnects) carry no schedule
mark, so trade_takeoff cannot count them.

WHY NOT THE EXISTING SWEEP ENGINE. symbolsweep.js matches seed SEGMENT ENDPOINTS. Measured on Set G
Columbia E201 against the E101 legend: the legend's duplex circle is 32 bezier chords, most plan duplexes are
10-chord polygons of the same circle, so 6 of the sheet's duplexes scored >= 0.92 and the rest scored 0.3-0.5
(the same device, tessellated differently). The legend READER (legendlearn.ts) is sound and is reused as is
(reading_cli `legend-rows`); the MATCHING here is tessellation-invariant instead: ink is rasterised from the
PDF's own vectors (never a rendered picture: PDF text, which is not linework, cannot occlude a symbol), and a
template placement is scored by how much of the template's ink lands on sheet ink (coverage) and how much
unexplained sheet ink sits INSIDE the template's hull (extra) — the same two numbers the sweep engine reports,
the same 0.92 / 0.75 / 0.30 bars.

Messy-plan rules, each from a live case:
- PEN BAND. PF E201's receptacles sit on screened treadmill equipment: 5.9k black segments among 131k. A
  template only meets sheet ink within PEN_TOL luminance of its own legend glyph, so the gray background is
  neither coverage nor extra ink. Ink at INVISIBLE_LUM (white wipeouts; PF E101's alarm-panel glyph carried
  a white box that matched every rectangle) never draws.
- 90° rotations x mirror: all eight placements are searched (symmetric templates collapse to their distinct
  ones). Small scale differences: endpoint tolerance TOL_PX plus a per-sheet ratio probe (SCALE_LADDER; 1:1
  wins ties and any other ratio is disclosed).
- Touching walls / other linework: extra ink only counts strictly inside the template's hull, beyond TOL_PX
  of the template's own ink, so a wall the symbol is drawn against does not demote it.
- Arbitration: a duplex template is contained in a quad / GFCI symbol, so one device can match several legend
  rows. The richest row (most template ink) that matches keeps the spot; others are `superseded`, winner named.
- Exclusions: the legend block on its own sheet and every schedule/table region are zones; placements there are
  listed in `excluded`, never counted. Withheld near-matches are listed with coordinates, never dropped.

Pure geometry plus one Node call (legend rows); no model, no network.
"""
from __future__ import annotations

import math
import re
import threading
from pathlib import Path

PX = 2.0                 # canvas image px per PDF point (RENDER_SCALE 2) — tolerances mean what they mean on the canvas
COARSE = 0.5             # coarse search raster = 1 px per point
TOL_PX = 2.0             # endpoint/ink tolerance, canvas px (the sweep engine's SWEEP_TOL_PX)
SCORE_HIGH = 0.92        # coverage commit bar (SWEEP_SCORE_HIGH)
SCORE_LOW = 0.75         # withheld floor (SWEEP_SCORE_LOW)
EXTRA_MAX = 0.30         # richer-variant bar (SWEEP_EXTRA_MAX)
COARSE_MIN = 0.62        # coarse coverage that earns a fine look (the coarse grid loses ~1 px of alignment)
PEN_TOL = 48
INVISIBLE_LUM = 250
SCALE_LADDER = (0.8, 1.25, 0.6, 1.6)   # whole-sheet retries when 1:1 finds nothing at all
RATIO_LADDER = tuple(round(0.5 + 0.05 * i, 2) for i in range(21))   # 0.5 … 1.5: per-placement ratio re-fit
RATIO_SEED_COVER = 0.85   # 1:1 near-matches this good seed the ratio estimate
RATIO_MAX_PROBES = 60
RATIO_FIT_MIN = 0.85      # coverage x precision of a re-fit that counts as evidence
RATIO_MIN_SUPPORT = 3
RATIO_MIN_DELTA = 0.08
COARSE_BUCKETS = (24.0, 36.0, 54.0, 81.0, 122.0, 183.0, 275.0)   # local-ink limits of the coarse rasters
PROBE_MIN = 3
PROBE_GAIN = 1.3
PROBE_COVER = 0.97
PROBE_PRECISION = 0.9
MAX_CANDIDATES = 6000    # per template per transform per sheet; overflow is reported, never silent
MATCH_THREADS = 4         # legend rows matched concurrently (cv2 and numpy release the GIL)
MIN_TEMPLATE_PX = 24.0   # a template with less ink than this (canvas px) is a tick, not a symbol
# ORIENTED coverage: a template point is covered only by sheet ink running the same way (4 bins of 45°, sheet
# strokes credited to every bin within BIN_SOFT of their angle). PF E201, first cut without it: the legend's
# "$" switch glyph (an S on a vertical stroke) scored >= 0.92 on 773 plain double wall lines — the S is within
# 2 px of a line everywhere. A 10-chord polygon still covers a 32-chord circle (chords differ < 20°).
BINS = 8
BIN_SOFT = 32.0
# PER-PART coverage: every connected part of the template (a circle, the letter J inside it, a triangle) must be
# covered on its own. PF E201: the J-box template (circle + J) took 11 data outlets (circle + triangle) on whole-
# template coverage alone, the circle being most of the ink.
PART_COVER = 0.80
MIN_PART_PX = 6
# FILLS. PF E101's SPECIAL RECEPTACLE is a duplex-sized circle with a FILLED triangle on a stem; outline-only
# matching read 7 plain duplexes on E201 as specials (the inscribed triangle's sides sit within 2 px of the
# circle). Solid fills are read from the PDF's own filled paths (sheet_image page walk: drawing_filled) and
# scored like ink: a template's fill core must land on sheet fill (FILL_COVER), and sheet fill inside the
# template's hull where the legend symbol is OPEN is extra (FILL_EXTRA_MAX).
FILL_COVER = 0.8
FILL_EXTRA_MAX = 0.40
MIN_FILL_PX = 8
FILL_SHARE_MIN = 0.12
# SURROUND. A symbol is a figure on paper: solid ink packed around a placement means it sits inside a bigger
# solid shape (Multi-Trade E2.0: the title-block logo's thick letters held nine "telephone outlets", a filled
# triangle). The ring just outside the template's hull may be at most this share solid.
SURROUND_MAX = 0.25
# LOCAL INK (2026-10-22). Ink only counts for a symbol when it comes from a stroke no longer than the symbol
# (stroke_extent): a wall drawn THROUGH a receptacle's circle is not extra ink inside it (USDA E-101: the duplexes on
# the lab's partition withheld for "extra linework"), and the end of a strip fixture or a wire is not the symbol
# (Bank E-201: 651 timer switches on strip and wire ends).
# EDGE RUN-ON (2026-10-22). A symbol's straight edges stop at its own corners; a match whose edges run on, in the same
# direction, into longer linework is the end of something else drawn alike: USDA E-201's wall-end caps read as
# "WALL MOUNTED FIXTURE" 29 times; Bank E-201's timer-switch row fired on strip-fixture and wire ends 651 times.
RUNON_MIN_EDGE = 0.25    # edges at least this share of the footprint are probed
RUNON_REACH = TOL_PX + 3.0   # px past the edge's end
RUNON_MAX = 0.34         # more than a third of the probed edge ends running on: not a symbol
RUNON_STEPS = 4          # probes per edge end, from RUNON_REACH out to RUNON_SPAN x the footprint
RUNON_SPAN = 0.45
PRECISION_MIN = 0.80    # share of the sheet's local ink at a placement the template explains
TEXT_AS_SYMBOL = 0.4     # a text line this tall (x template footprint) is lettering, not a mark inside a symbol
FIT_PENALTY = 2.0        # arbitration: explained sheet ink minus this x the unexplained
NODE_SNAP = 0.5          # canvas px: segment ends this close are one node
SMOOTH_TURN_DEG = 50.0   # a join turning less than this continues the stroke (a 8-chord circle turns 45°)
LOCAL_FACTOR = 1.25
LOCAL_PAD_PX = 4.0


def _np():
    import numpy as np
    return np


def _cv():
    import cv2
    return cv2


# ── ink ──────────────────────────────────────────────────────────────────────

def sheet_ink(source_dir: Path, sheet_key: str) -> dict:
    """The sheet's WHOLE vector linework in canvas px with per-segment luminance, flags and solid fills:
    {"segs": (N,4) float32, "lum": (N,) uint8|None, "page_pt": (W,H), "flags", "fills"}. Read once per source file
    (electrical_cache). The page walk is sheet_image._page_vectors directly: the 60k-segment window cap exists for
    API replies, and PF E201 alone is 131k segments."""
    import electrical_cache
    return electrical_cache.sheet_ink(source_dir, sheet_key)


def _fills(s, flags, pv) -> list:
    """Solid filled paths as [(rings [(K,2) float32 canvas px], fill luminance)], from the page walk's
    per-drawing fill record. Rings are the drawing's own segments chained end to start."""
    np = _np()
    filled = pv.get("drawing_filled") or {}
    info = pv.get("drawing_fill") or {}
    want = {k for k, v in filled.items() if v and (info.get(k) or {}).get("fill_rgb") is not None
            and float((info.get(k) or {}).get("fill_opacity") or 1.0) >= 0.5}
    if not want or not len(s):
        return []
    d = np.asarray(pv["seg_drawing"])
    sel = np.nonzero(np.isin(d, list(want)) & ((flags & 2) == 0))[0]
    out = []
    if not len(sel):
        return out
    dk = d[sel]
    cuts = np.nonzero(np.diff(dk))[0] + 1
    for grp in np.split(sel, cuts):
        k = int(d[grp[0]])
        rgb = info[k]["fill_rgb"]
        lum = int(round(255 * (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]))) if len(rgb) >= 3 else int(255 * rgb[0])
        if lum >= INVISIBLE_LUM:
            continue
        seg = s[grp]
        rings, cur = [], [seg[0, :2], seg[0, 2:]]
        for a in seg[1:]:
            if abs(a[0] - cur[-1][0]) <= 0.5 and abs(a[1] - cur[-1][1]) <= 0.5:
                cur.append(a[2:])
            else:
                rings.append(np.asarray(cur, dtype=np.float32))
                cur = [a[:2], a[2:]]
        rings.append(np.asarray(cur, dtype=np.float32))
        rings = [r for r in rings if len(r) >= 3]
        if rings:
            out.append((rings, lum))
    return out


def stroke_extent(segs):
    """Per segment, the extent (bbox diagonal, canvas px) of the drawn STROKE it belongs to: segments joined end to
    end at a node no third segment meets, turning less than SMOOTH_TURN_DEG there, are one stroke. A wire arc drawn
    as 2-5 px chords (PF E201), a wall, a strip fixture's long side or a grid line is one long stroke; a receptacle's
    circle (10-32 chords) is one stroke the size of the symbol. A stroke longer than a symbol cannot be part of it
    (Bank E-201, 2026-10-22: the timer-switch row fired 651 times on strip-fixture and wire ends)."""
    np = _np()
    n = len(segs)
    if not n:
        return np.zeros(0, dtype=np.float32)
    s = np.asarray(segs, dtype=np.float32)
    ends = np.concatenate([s[:, :2], s[:, 2:]])                       # end e of segment e % n
    q = np.rint(ends / NODE_SNAP).astype(np.int64)
    key = q[:, 0] * 4_000_003 + q[:, 1]
    _u, node, deg = np.unique(key, return_inverse=True, return_counts=True)
    node = node.reshape(-1)
    two = deg[node] == 2
    idx = np.nonzero(two)[0]
    order = idx[np.argsort(node[idx], kind="stable")]
    a, b = order[0::2], order[1::2]                                   # the two ends meeting at each degree-2 node
    parent = np.arange(n)
    if len(a):
        # direction pointing AWAY from the node along each segment
        def away(e):
            seg = e % n
            p0 = np.where((e < n)[:, None], s[seg, :2], s[seg, 2:])
            p1 = np.where((e < n)[:, None], s[seg, 2:], s[seg, :2])
            d = p1 - p0
            return d / np.maximum(np.hypot(d[:, 0], d[:, 1]), 1e-6)[:, None]
        da, db = away(a), away(b)
        # smooth continuation: the two away-directions point nearly opposite
        smooth = (da * db).sum(1) <= -math.cos(math.radians(SMOOTH_TURN_DEG))
        sa, sb = a[smooth] % n, b[smooth] % n
        # union-find with path halving over the smooth joins
        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for x, y in zip(sa.tolist(), sb.tolist()):
            rx, ry = find(x), find(y)
            if rx != ry:
                parent[rx] = ry
        for i in range(n):
            parent[i] = find(i)
    lo = np.full((n, 2), np.inf, dtype=np.float32)
    hi = np.full((n, 2), -np.inf, dtype=np.float32)
    mn = np.minimum(s[:, :2], s[:, 2:])
    mx = np.maximum(s[:, :2], s[:, 2:])
    np.minimum.at(lo, parent, mn)
    np.maximum.at(hi, parent, mx)
    ext = hi - lo
    return np.hypot(ext[:, 0], ext[:, 1])[parent].astype(np.float32)


def local_limit(footprint: float) -> float:
    """The longest stroke that can belong to a symbol of this footprint (canvas px)."""
    return footprint * LOCAL_FACTOR + LOCAL_PAD_PX


def pen_mask(ink: dict, pen: int | None):
    np = _np()
    n = len(ink["segs"])
    if ink["lum"] is None:
        return np.ones(n, dtype=bool)
    lum = ink["lum"].astype(np.int16)
    visible = lum < INVISIBLE_LUM
    if pen is None:
        return visible
    m = visible & (np.abs(lum - int(pen)) <= PEN_TOL)
    return m if m.any() else visible


def fills_in_pen(ink: dict, pen: int | None) -> list:
    return [r for r, lum in ink.get("fills") or [] if pen is None or abs(lum - int(pen)) <= PEN_TOL]


def _fill_raster(rings_list, w: int, h: int):
    np, cv2 = _np(), _cv()
    img = np.zeros((h, w), dtype=np.uint8)
    for rings in rings_list:
        cv2.fillPoly(img, [np.rint(r).astype(np.int32) for r in rings], 1)
    return img


def _solid(img):
    """Solid regions: filled paths AND areas drawn solid with dense strokes. Multi-Trade E2.0's isolated-ground
    receptacles are half-discs of packed parallel strokes where the E1.0 legend glyph is a filled path; both
    read the same here. A closing joins strokes 1-2 px apart; the opening that follows drops plain lines."""
    cv2, np = _cv(), _np()
    closed = cv2.morphologyEx(img, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    # a 1-px diagonal stroke closes into a 2-3 px staircase; only regions at least 5 px thick are solid
    return cv2.morphologyEx(closed, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))


def _raster(segs, w: int, h: int, scale: float, ox: float = 0.0, oy: float = 0.0):
    np, cv2 = _np(), _cv()
    img = np.zeros((h, w), dtype=np.uint8)
    if len(segs):
        p = np.rint((segs - np.array([ox, oy, ox, oy], dtype=np.float32)) * scale).astype(np.int32)
        for x1, y1, x2, y2 in p:
            cv2.line(img, (int(x1), int(y1)), (int(x2), int(y2)), 1, 1)
    return img


# ── templates ────────────────────────────────────────────────────────────────

_XFORMS = [(r, m) for m in (False, True) for r in (0, 90, 180, 270)]


def _xf(pts, rot: int, mirrored: bool):
    """Image-space transform (y down): mirror about the vertical axis, then rotate CW by rot."""
    np = _np()
    p = pts.copy()
    if mirrored:
        p[:, 0] = -p[:, 0]
    if rot == 90:
        p = np.stack([-p[:, 1], p[:, 0]], axis=1)
    elif rot == 180:
        p = -p
    elif rot == 270:
        p = np.stack([p[:, 1], -p[:, 0]], axis=1)
    return p


def _sample(segs, step: float = 1.0):
    """Points every `step` px along each segment (endpoints included), with each point's stroke
    direction as a unit vector: (points (M,2), dirs (M,2))."""
    np = _np()
    out, dirs = [], []
    for x1, y1, x2, y2 in segs:
        L = math.hypot(x2 - x1, y2 - y1)
        n = max(1, int(L / step))
        t = np.linspace(0, 1, n + 1, dtype=np.float32)
        out.append(np.stack([x1 + (x2 - x1) * t, y1 + (y2 - y1) * t], axis=1))
        d = ((x2 - x1) / L, (y2 - y1) / L) if L > 0 else (1.0, 0.0)
        dirs.append(np.tile(np.array(d, dtype=np.float32), (n + 1, 1)))
    if not out:
        return np.zeros((0, 2), dtype=np.float32), np.zeros((0, 2), dtype=np.float32)
    return np.concatenate(out), np.concatenate(dirs)


def _angle(d):
    """Undirected stroke angle in degrees, [0, 180)."""
    np = _np()
    return np.degrees(np.arctan2(d[..., 1], d[..., 0])) % 180.0


def _bin_of(a):
    np = _np()
    return (np.rint(a / (180.0 / BINS)).astype(np.int32) % BINS).astype(np.uint8)


def build_template(segs, k: float = 1.0, fills=(), *, fill_paths_only: bool = False) -> dict | None:
    """Template from a legend glyph's own segments (canvas px), at ratio k: per distinct transform the fine
    ink offsets, the 'should be empty' hull offsets, and a coarse raster for the search."""
    np, cv2 = _np(), _cv()
    if not len(segs):
        return None
    segs = np.asarray(segs, dtype=np.float32)
    lens = np.hypot(segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1])
    total = float(lens.sum()) * k
    if total < MIN_TEMPLATE_PX:
        return None
    mid = np.stack([(segs[:, 0] + segs[:, 2]) / 2, (segs[:, 1] + segs[:, 3]) / 2], axis=1)
    c = (mid * lens[:, None]).sum(0) / max(1e-6, lens.sum())
    rel = (segs - np.array([c[0], c[1], c[0], c[1]], dtype=np.float32)) * k
    pts0, dir0 = _sample(rel, 0.5)
    frings = [(np.asarray(r, dtype=np.float32) - c) * k for rings in fills for r in rings]
    # EDGE RUN-ON probes: past each end of the template's longer straight strokes, a little outside the symbol, in
    # the stroke's own direction (scored in match_template)
    fp = float(math.hypot(*np.ptp(pts0, axis=0))) if len(pts0) else 0.0
    probes, pdirs = [], []
    for x1, y1, x2, y2 in rel:
        L = math.hypot(x2 - x1, y2 - y1)
        if L < max(4.0, RUNON_MIN_EDGE * fp):
            continue
        ux, uy = (x2 - x1) / L, (y2 - y1) / L
        for (ex, ey, sx, sy) in ((x2, y2, ux, uy), (x1, y1, -ux, -uy)):
            # the run-on must CONTINUE: RUNON_STEPS probes out to RUNON_SPAN of the footprint, all on ink in the
            # edge's direction. A strip's side, a wire or a wall runs on; a receptacle's leader lines drawn out to
            # its wall (Reid Hall E2.0) stop within a few px, and a wall's far face crossed at right angles is one
            # probe, not a run.
            for q in range(RUNON_STEPS):
                d = RUNON_REACH + (RUNON_SPAN * fp - RUNON_REACH) * q / max(1, RUNON_STEPS - 1)
                probes.append((ex + sx * d, ey + sy * d))
                pdirs.append((sx, sy))
    probes = np.asarray(probes, dtype=np.float32).reshape(-1, 2)
    pdirs = np.asarray(pdirs, dtype=np.float32).reshape(-1, 2)
    xfs, seen = [], set()
    for rot, mir in _XFORMS:
        p = _xf(pts0, rot, mir)
        b = _bin_of(_angle(_xf(dir0, rot, mir)))
        both = np.unique(np.concatenate([np.rint(p).astype(np.int32), b[:, None].astype(np.int32)], axis=1), axis=0)
        ip, pb = both[:, :2], both[:, 2].astype(np.uint8)
        sig = both.tobytes()
        if sig in seen:
            continue
        seen.add(sig)
        r = int(np.abs(ip).max()) + 4
        size = 2 * r + 1
        canvas = np.zeros((size, size), dtype=np.uint8)
        canvas[ip[:, 1] + r, ip[:, 0] + r] = 1
        # parts: 8-connected components of the template's own ink (crossings join, separate marks don't)
        _n, lab = cv2.connectedComponents(canvas, connectivity=8)
        part = lab[ip[:, 1] + r, ip[:, 0] + r]
        sizes = np.bincount(part)
        part = np.where(sizes[part] >= MIN_PART_PX, part, 0)
        order = np.argsort(part, kind="stable")
        ip, pb, part = ip[order], pb[order], part[order]
        starts = np.nonzero(np.r_[True, np.diff(part) != 0])[0]
        parts = [(int(a), int(b)) for a, b in zip(starts, np.r_[starts[1:], len(part)]) if part[a] != 0]
        dist = cv2.distanceTransform((1 - canvas).astype(np.uint8), cv2.DIST_L2, 3)
        hull = np.zeros_like(canvas)
        cv2.fillConvexPoly(hull, cv2.convexHull((ip + r).astype(np.int32)), 1)
        hull = cv2.erode(hull, np.ones((3, 3), np.uint8))
        ey, ex = np.nonzero(hull & (dist > TOL_PX + 0.5))
        fm = np.zeros_like(canvas)
        if frings:
            cv2.fillPoly(fm, [np.rint(_xf(fr, rot, mir) + r).astype(np.int32) for fr in frings], 1)
        fm = _solid(canvas | fm)
        core = cv2.erode(fm, np.ones((3, 3), np.uint8))
        # a solid part must be a real share of the symbol: the closing also seals a triangle's acute corners
        # against its circle (Multi-Trade E1.0 SPECIAL OUTLET), which is not a fill to look for
        # (12% of the symbol's ink: Reid Hall's SWITCHED DUPLEX is a duplex whose left third is hatched solid — a
        # 4-5 px half-disc that is all that tells it from a plain duplex)
        if core.sum() < max(MIN_FILL_PX, FILL_SHARE_MIN * len(ip)):
            core = np.zeros_like(core)
        if fill_paths_only and not frings:
            # a seed the user marquee'd with no filled path in it: the "solid" the closing finds is only concentric
            # rings and hatching 2-3 px apart (USDA AE121's curb: a double ring round a fan), which rasterise a pixel
            # differently at every placement. It is not a fill to demand of the next instance.
            core = np.zeros_like(core)
        fy, fx = np.nonzero(core)
        near_fill = cv2.dilate(fm, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
        oy_, ox_ = np.nonzero(hull & (1 - near_fill))
        fden = float(max(int(fm.sum()), int(0.25 * hull.sum()), 1))
        big = cv2.dilate(hull, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
        ring = big & (1 - cv2.dilate(hull, np.ones((5, 5), np.uint8)))
        ry_, rx_ = np.nonzero(ring)
        # SHEET-SIDE zone: the hull grown by TOL_PX + 1, split into pixels near the template's ink (explained when
        # sheet ink lies there) and the rest (unexplained). Scored on the sheet's local ink, so rows and ratios
        # compare in the same currency: sheet ink explained vs left over.
        tnear = cv2.dilate(canvas, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(2 * TOL_PX + 1),) * 2))
        hz = np.zeros_like(canvas)
        cv2.fillConvexPoly(hz, cv2.convexHull((ip + r).astype(np.int32)), 1)
        hz = cv2.dilate(hz, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(2 * TOL_PX + 3),) * 2)) | tnear
        iy, ix = np.nonzero(hz & tnear)
        uy, ux = np.nonzero(hz & (1 - tnear))
        # coarse raster: the same ink at COARSE scale, centred
        cp = np.unique(np.rint(p * COARSE).astype(np.int32), axis=0)
        cr = int(np.abs(cp).max()) + 1
        coarse = np.zeros((2 * cr + 1, 2 * cr + 1), dtype=np.float32)
        coarse[cp[:, 1] + cr, cp[:, 0] + cr] = 1.0
        if len(probes):
            pp = np.rint(_xf(probes, rot, mir)).astype(np.int32)
            pbits = (1 << _bin_of(_angle(_xf(pdirs, rot, mir)))).astype(np.uint8)
        else:
            pp, pbits = np.zeros((0, 2), np.int32), np.zeros(0, np.uint8)
        xfs.append({"rotation": rot, "mirrored": mir, "pts": ip, "bits": (1 << pb).astype(np.uint8), "parts": parts,
                    "runon": pp, "runon_bits": pbits,
                    "fcore": np.stack([fx - r, fy - r], axis=1), "fopen": np.stack([ox_ - r, oy_ - r], axis=1), "fden": fden,
                    "ring": np.stack([rx_ - r, ry_ - r], axis=1),
                    "empty": np.stack([ex - r, ey - r], axis=1),
                    "zin": np.stack([ix - r, iy - r], axis=1), "zout": np.stack([ux - r, uy - r], axis=1),
                    "coarse": coarse, "coarse_r": cr})
    bb = np.ptp(pts0, axis=0)
    return {"xfs": xfs, "length_px": total, "footprint": float(math.hypot(*bb)), "k": k}


# ── matching ─────────────────────────────────────────────────────────────────

class SheetRaster:
    """One sheet's ink in one pen band at the fine (canvas px) and coarse scales."""

    def __init__(self, segs, page_pt, fills=(), ext=None):
        np, cv2 = _np(), _cv()
        W, H = page_pt
        self.w, self.h = int(math.ceil(W * PX)) + 2, int(math.ceil(H * PX)) + 2
        self.fill = None                                  # set below, once the ink raster exists
        self.ink = _raster(segs, self.w, self.h, 1.0)
        k = int(2 * TOL_PX + 1)
        disk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
        # per pixel, the shortest stroke drawn there (and within TOL_PX of it): local ink is ext <= a symbol's limit
        self.ext = np.full((self.h, self.w), 65535, dtype=np.uint16)
        if len(segs):
            e = np.minimum(np.asarray(ext if ext is not None else np.zeros(len(segs)), dtype=np.float32), 65534)
            p = np.rint(segs).astype(np.int32)
            for i in np.argsort(-e, kind="stable"):
                x1, y1, x2, y2 = p[i]
                cv2.line(self.ext, (int(x1), int(y1)), (int(x2), int(y2)), int(e[i]), 1)
        self.ext_near = cv2.erode(self.ext, disk)
        # one byte per pixel, bit b set when ink running in orientation bin b lies within TOL_PX
        self.near = np.zeros((self.h, self.w), dtype=np.uint8)
        if len(segs):
            ang = _angle(np.stack([segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1]], axis=1))
            for b in range(BINS):
                c = b * 180.0 / BINS
                dev = np.abs((ang - c + 90.0) % 180.0 - 90.0)
                layer = cv2.dilate(_raster(segs[dev <= BIN_SOFT], self.w, self.h, 1.0), disk)
                self.near |= (layer << b)
                del layer
        self.fill = _solid(self.ink | _fill_raster(fills, self.w, self.h))
        cw, ch = int(math.ceil(self.w * COARSE)) + 1, int(math.ceil(self.h * COARSE)) + 1
        c = _raster(segs, cw, ch, COARSE)
        self.coarse_near = cv2.dilate(c, np.ones((3, 3), np.uint8)).astype(np.float32)
        self._segs, self._ext, self._coarse = segs, (np.asarray(ext, np.float32) if ext is not None else None), {}
        self._lock = __import__("threading").Lock()

    def coarse_for(self, limit):
        """The coarse search raster of LOCAL ink (strokes no longer than the bucket at or above limit): the walls,
        wires and grid lines of a dense plan seed no candidates, so far fewer reach the fine scoring."""
        np, cv2 = _np(), _cv()
        if self._ext is None:
            return self.coarse_near
        b = next((v for v in COARSE_BUCKETS if v >= limit), None)
        if b is None:
            return self.coarse_near
        with self._lock:
            if b not in self._coarse:
                cw, ch = self.coarse_near.shape[1], self.coarse_near.shape[0]
                c = _raster(self._segs[self._ext <= b], cw, ch, COARSE)
                self._coarse[b] = cv2.dilate(c, np.ones((3, 3), np.uint8)).astype(np.float32)
            return self._coarse[b]

    def _look(self, img, off, at):
        """img at every (position + offset): one flat gather (a pixel past the page edge reads its row neighbour,
        which is blank paper)."""
        np = _np()
        lin = (at[:, 1].astype(np.int64) * self.w + at[:, 0])[:, None] + (off[:, 1].astype(np.int64) * self.w + off[:, 0])[None, :]
        return np.take(img.reshape(-1), lin, mode="clip")

    def _hits(self, xf: dict, at, limit):
        hits = (self._look(self.near, xf["pts"], at) & xf["bits"][None, :]) > 0
        if limit is not None:
            hits &= self._look(self.ext_near, xf["pts"], at) <= limit
        return hits

    def coverage(self, xf: dict, at, limit=None):
        """Fraction of the template's ink within TOL_PX of sheet ink (local ink when limit is given: strokes no
        longer than limit px), per integer fine position (M,2)."""
        np = _np()
        return self._hits(xf, at, limit).mean(1, dtype=np.float32)

    def surround(self, xf: dict, at):
        """Share of the ring just outside the template's hull that is solid ink."""
        np = _np()
        if not len(xf["ring"]) or not len(at):
            return np.zeros(len(at), dtype=np.float32)
        return self._look(self.fill, xf["ring"], at).mean(1, dtype=np.float32)

    def letters_near(self, at, foot: float) -> int:
        """Small separate ink marks (letter-sized connected pieces) within one footprint around a placement.
        Lettering drawn as strokes is dozens of them; a device among walls and wiring has few."""
        np, cv2 = _np(), _cv()
        r = int(max(12, foot))
        x, y = int(at[0]), int(at[1])
        win = self.ink[max(0, y - r):y + r, max(0, x - r):x + r]
        if not win.size:
            return 0
        n, _lab, st, _c = cv2.connectedComponentsWithStats(win, connectivity=8)
        w, h = st[1:, cv2.CC_STAT_WIDTH], st[1:, cv2.CC_STAT_HEIGHT]
        return int(((w <= 14) & (h <= 14) & (np.maximum(w, h) >= 3)).sum())

    def ring_ink(self, xf: dict, at):
        """Share of the ring just outside the template's hull carrying any ink (lettering density)."""
        np = _np()
        if not len(xf["ring"]) or not len(at):
            return np.zeros(len(at), dtype=np.float32)
        return self._look(self.ink, xf["ring"], at).mean(1, dtype=np.float32)

    def part_min(self, xf: dict, at, limit=None):
        """The worst-covered template part's coverage, per position."""
        np = _np()
        hits = self._hits(xf, at, limit)
        if not xf["parts"]:
            return hits.mean(1, dtype=np.float32)
        return np.min(np.stack([hits[:, a:b].mean(1, dtype=np.float32) for a, b in xf["parts"]], axis=1), axis=1)

    def fill_scores(self, xf: dict, at):
        """(fill coverage, fill extra) per position: the template's fill core on sheet fill; sheet fill in the
        template's hull where the legend symbol is open."""
        np = _np()
        n = len(at)
        cov = (self._look(self.fill, xf["fcore"], at).mean(1, dtype=np.float32) if len(xf["fcore"])
               else np.ones(n, dtype=np.float32))
        ext = (self._look(self.fill, xf["fopen"], at).sum(1, dtype=np.float32) / xf["fden"] if len(xf["fopen"])
               else np.zeros(n, dtype=np.float32))
        return cov, ext

    def runon(self, xf: dict, at):
        """Share of the template's longer edges whose line runs on past the symbol in the same direction (any ink,
        not only local: a wall's face, a strip fixture's side, a wire)."""
        np = _np()
        if not len(xf["runon"]) or not len(at):
            return np.zeros(len(at), dtype=np.float32)
        hit = (self._look(self.near, xf["runon"], at) & xf["runon_bits"][None, :]) > 0
        # an edge end runs on only when every one of its RUNON_STEPS probes is on ink
        return hit.reshape(len(at), -1, RUNON_STEPS).all(2).mean(1, dtype=np.float32)

    def sheet_fit(self, xf: dict, at, limit):
        """(explained, unexplained) sheet local-ink pixels in the template's zone, per position."""
        np = _np()
        if not len(at):
            return np.zeros(0, np.float32), np.zeros(0, np.float32)
        e = (self._look(self.ext, xf["zin"], at) <= limit).sum(1, dtype=np.float32)
        u = (self._look(self.ext, xf["zout"], at) <= limit).sum(1, dtype=np.float32) if len(xf["zout"]) \
            else np.zeros(len(at), np.float32)
        return e, u

    def extra(self, xf: dict, at, limit=None):
        """Sheet ink strictly inside the template hull and off its ink, as a fraction of template ink. With limit,
        only ink of strokes no longer than limit px: a wall or wire drawn through the symbol is not its content."""
        np = _np()
        if not len(xf["empty"]) or not len(at):
            return np.zeros(len(at), dtype=np.float32)
        inside = self._look(self.ink, xf["empty"], at)
        if limit is not None:
            inside = inside * (self._look(self.ext, xf["empty"], at) <= limit)
        return inside.sum(1, dtype=np.float32) / max(1, len(xf["pts"]))


def match_template(sr: SheetRaster, tpl: dict, coarse_min: float = COARSE_MIN, low: float = SCORE_LOW) -> dict:
    """Every placement of one template on one sheet raster: matches and withheld, fine-px positions. A ratio probe
    raises coarse_min and low: it wants clean placements only, and most rows it tries are not on the sheet at all."""
    np, cv2 = _np(), _cv()
    found, capped = [], False
    limit = local_limit(tpl["footprint"])
    for xf in tpl["xfs"]:
        T = xf["coarse"]
        cn = sr.coarse_for(limit)
        if T.shape[0] >= cn.shape[0] or T.shape[1] >= cn.shape[1]:
            continue
        cov = cv2.matchTemplate(cn, T, cv2.TM_CCORR) / float(T.sum())
        r = max(1, int(tpl["footprint"] * COARSE / 4))
        peak = cv2.dilate(cov, np.ones((2 * r + 1, 2 * r + 1), np.uint8))
        ys, xs = np.nonzero((cov >= coarse_min) & (cov >= peak - 1e-6))
        if len(xs) > MAX_CANDIDATES:
            capped = True
            o = np.argsort(-cov[ys, xs])[:MAX_CANDIDATES]
            ys, xs = ys[o], xs[o]
        if not len(xs):
            continue
        base = np.stack([(xs + xf["coarse_r"]) / COARSE, (ys + xf["coarse_r"]) / COARSE], axis=1).astype(np.int32)
        # refine on the fine grid: a coarse cell is 2 fine px, so step 2 over ±2, then ±1 around the best
        best_c = np.full(len(base), -1.0)
        best_at = base.copy()
        for step_offsets, centre in ((((-2, -2), (-2, 0), (-2, 2), (0, -2), (0, 0), (0, 2), (2, -2), (2, 0), (2, 2)), None),
                                     (((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)), True)):
            origin = best_at.copy() if centre else base
            for dx, dy in step_offsets:
                at = origin + np.array([dx, dy], dtype=np.int32)
                c = sr.coverage(xf, at, limit)
                better = c > best_c + 1e-9
                best_c = np.where(better, c, best_c)
                best_at[better] = at[better]
        keep = best_c >= low
        best_c, best_at = best_c[keep], best_at[keep]
        best_e = sr.extra(xf, best_at, limit)
        fc, fe = sr.fill_scores(xf, best_at)
        pm = sr.part_min(xf, best_at, limit)
        sur = sr.surround(xf, best_at)
        rink = sr.ring_ink(xf, best_at)
        ex_, un_ = sr.sheet_fit(xf, best_at, limit)
        ro = sr.runon(xf, best_at)
        for i in range(len(best_c)):
            found.append({"at": (float(best_at[i][0]), float(best_at[i][1])), "coverage": float(best_c[i]),
                          "precision": float(ex_[i] / max(1.0, ex_[i] + un_[i])), "fit": float(ex_[i] - FIT_PENALTY * un_[i]),
                          "runon": float(ro[i]),
                          "extra": float(best_e[i]), "fill_coverage": float(fc[i]), "fill_extra": float(fe[i]), "part_min": float(pm[i]), "surround": float(sur[i]), "ring_ink": float(rink[i]),
                          "rotation": xf["rotation"], "mirrored": xf["mirrored"]})
    # one placement per spot: the best-scoring transform wins (symmetric symbols read under several)
    found.sort(key=lambda f: -f["fit"])
    kept: list[dict] = []
    rad = max(4.0, tpl["footprint"] / 2)
    grid: dict = {}             # kept placements by rad-sized cell: a spot's rivals lie in its 3x3 cells
    for f in found:
        cx, cy = int(f["at"][0] // rad), int(f["at"][1] // rad)
        if any(math.hypot(f["at"][0] - g["at"][0], f["at"][1] - g["at"][1]) < rad
               for gx in (cx - 1, cx, cx + 1) for gy in (cy - 1, cy, cy + 1) for g in grid.get((gx, gy), ())):
            continue
        kept.append(f)
        grid.setdefault((cx, cy), []).append(f)
    def fill_ok(f):
        return f["fill_coverage"] >= FILL_COVER and f["fill_extra"] <= FILL_EXTRA_MAX
    kept = [f for f in kept if f["surround"] <= SURROUND_MAX]       # inside a solid shape: not a symbol at all
    matches = [f for f in kept if f["coverage"] >= SCORE_HIGH and f["extra"] <= EXTRA_MAX and fill_ok(f)
               and f["part_min"] >= PART_COVER and f["precision"] >= PRECISION_MIN and f["runon"] <= RUNON_MAX]
    withheld = []
    for f in kept:
        if f in matches:
            continue
        if f["coverage"] >= SCORE_HIGH and f["extra"] <= EXTRA_MAX and fill_ok(f) and f["part_min"] >= PART_COVER \
                and f["precision"] >= PRECISION_MIN:
            f["reason"] = (f"the legend symbol is all there but {round(f['runon'] * 100)}% of its straight edges run on "
                           "past it into longer linework — the end of a wall, a strip fixture or a wire drawn the same "
                           "way, not a placed symbol; look before counting it")
        elif f["coverage"] >= SCORE_HIGH and f["extra"] <= EXTRA_MAX and fill_ok(f) and f["part_min"] >= PART_COVER:
            f["reason"] = (f"the legend symbol is all there but only {round(f['precision'] * 100)}% of the drawing at "
                           f"this spot is the symbol (bar {round(PRECISION_MIN * 100)}%) — it sits inside a bigger "
                           "or different mark; look before counting it")
        elif f["coverage"] >= SCORE_HIGH and f["extra"] <= EXTRA_MAX and fill_ok(f):
            f["reason"] = (f"most of the legend symbol matches but one of its parts is only "
                           f"{round(f['part_min'] * 100)}% present (bar {round(PART_COVER * 100)}%) — a different mark "
                           "inside the same outline; look before counting it")
        elif f["coverage"] >= SCORE_HIGH and f["extra"] <= EXTRA_MAX:
            f["reason"] = (f"the outline matches but the solid fill does not ({round(f['fill_coverage'] * 100)}% of the "
                           f"legend symbol's fill found, {round(f['fill_extra'] * 100)}% fill where the legend symbol is "
                           "open) — a filled/open variant; look before counting it")
        elif f["coverage"] >= SCORE_HIGH:
            f["reason"] = (f"reproduces {round(f['coverage'] * 100)}% of the legend symbol but carries ~"
                           f"{round(f['extra'] * 100)}% extra linework inside it (bar {round(EXTRA_MAX * 100)}%) — "
                           "likely a richer variant or text over the symbol; look before counting it")
        else:
            f["reason"] = (f"matched {round(f['coverage'] * 100)}% of the legend symbol's ink (bar "
                           f"{round(SCORE_HIGH * 100)}%) — a variant, a partial or an overlapped instance; look before counting it")
        withheld.append(f)
    return {"matches": matches, "withheld": withheld, "capped": capped}


def ocr_spans(source_dir: Path, sheet_key: str, box_norm) -> list[dict]:
    """OCR words (canvas px spans) of one page region. For lettering drawn as strokes: Set R E1.0's symbol list
    captions are SHX-style linework with no text layer and no AutoCAD comments, so neither the PDF text nor the ink
    reader sees them. The Plan Indexer reads them (served_reading.ocr_spans: the render and engine the app ran)."""
    import served_reading
    import sheet_image
    fname, page_no = sheet_image._parse_key(sheet_key)
    return served_reading.ocr_spans(Path(source_dir) / Path(fname).name, page_no, box_norm)


def _letters(t: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(t or "").upper())


def sheet_words(source_dir: Path, sheet_key: str) -> list:
    """Short text runs (<= 4 characters, the lettering inside symbols) as (text, x, y) canvas px centres."""
    import sheet_image
    from electrical_circuits import all_lines
    W, H, _rot = sheet_image.sheet_page_pt(source_dir, sheet_key)
    out = []
    for ln in all_lines(source_dir, sheet_key, split_columns=True):
        if 0 < len(_letters(ln["text"])) <= 4:
            b = ln["bbox"]
            out.append((ln["text"], (b[0] + b[2]) / 2 * W * PX, (b[1] + b[3]) / 2 * H * PX))
    return out


def _norm(at, page_pt):
    return [round(at[0] / (page_pt[0] * PX), 6), round(at[1] / (page_pt[1] * PX), 6)]


def _inside(p, r):
    return r[0] <= p[0] <= r[2] and r[1] <= p[1] <= r[3]


def drawing_frame(ink: dict):
    """The sheet's border (page fractions) or None: on each side the innermost long border line — a stroke, or a
    filled bar (USDA ARS draws its border as four filled bars) — running most of the page within FRAME_BAND of that
    edge, ignoring anything at the paper's very edge."""
    if "frame" in ink:
        return ink["frame"]
    np = _np()
    W, H = ink["page_pt"]
    sx, sy = W * PX, H * PX
    s = ink["segs"][pen_mask(ink, None)]
    boxes = [np.stack([np.minimum(s[:, 0], s[:, 2]), np.minimum(s[:, 1], s[:, 3]),
                       np.maximum(s[:, 0], s[:, 2]), np.maximum(s[:, 1], s[:, 3])], axis=1)] if len(s) else []
    for rings, _l in ink.get("fills") or []:
        for r in rings:
            boxes.append(np.array([[r[:, 0].min(), r[:, 1].min(), r[:, 0].max(), r[:, 1].max()]], dtype=np.float32))
    if not boxes:
        ink["frame"] = None
        return None
    bx = np.concatenate(boxes) / np.array([sx, sy, sx, sy], dtype=np.float32)
    w, h = bx[:, 2] - bx[:, 0], bx[:, 3] - bx[:, 1]
    vert = (h >= 0.6) & (w <= 0.01)
    hori = (w >= 0.6) & (h <= 0.01)
    edge = 0.003
    lefts = bx[vert & (bx[:, 2] <= FRAME_BAND) & (bx[:, 0] >= edge), 2]
    rights = bx[vert & (bx[:, 0] >= 1 - FRAME_BAND) & (bx[:, 2] <= 1 - edge), 0]
    tops = bx[hori & (bx[:, 3] <= FRAME_BAND) & (bx[:, 1] >= edge), 3]
    bots = bx[hori & (bx[:, 1] >= 1 - FRAME_BAND) & (bx[:, 3] <= 1 - edge), 1]
    if not (len(lefts) or len(rights) or len(tops) or len(bots)):
        ink["frame"] = None
        return None
    out = [float(lefts.max()) + 0.002 if len(lefts) else 0.0, float(tops.max()) + 0.002 if len(tops) else 0.0,
           float(rights.min()) - 0.002 if len(rights) else 1.0, float(bots.min()) - 0.002 if len(bots) else 1.0]
    ink["frame"] = out
    return out


FRAME_BAND = 0.08
SCALE_TEXT = re.compile(r"SCALE|\d\s*/\s*\d+\s*\"?\s*=|=\s*1\s*'\s*-?\s*0|\bFEET\b|\bMETERS?\b", re.I)


def scale_bars(ink: dict) -> list:
    """Graphic scale bars as page-fraction boxes: three or more filled cells of one height touching edge to edge or
    corner to corner (a checker, or a row; USDA draws each cell as two filled triangles), spanning three cell heights,
    with a scale label within a few cell heights (USDA E-101/E-201: a 0.6-ratio duplex and the plain-circle fixture read
    inside the checkerboard). Nothing in a scale bar is a device."""
    if "scale_bars" in ink:
        return ink["scale_bars"]
    np = _np()
    W, H = ink["page_pt"]
    sx, sy = W * PX, H * PX
    seen = set()
    for rings, _l in ink.get("fills") or []:
        for r in rings:
            x0, y0, x1, y1 = float(r[:, 0].min()), float(r[:, 1].min()), float(r[:, 0].max()), float(r[:, 1].max())
            # an axis-aligned box or half of one: every vertex on a corner of its bounding box
            corner = (np.minimum(np.abs(r[:, 0] - x0), np.abs(r[:, 0] - x1)) <= 0.75) & \
                     (np.minimum(np.abs(r[:, 1] - y0), np.abs(r[:, 1] - y1)) <= 0.75)
            if x1 - x0 >= 2 and y1 - y0 >= 2 and corner.all():
                seen.add((round(x0), round(y0), round(x1), round(y1)))
    cells = sorted(seen)
    out = []
    if len(cells) >= 3:
        n = len(cells)
        parent = list(range(n))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        c = np.array(cells, dtype=np.float32)
        ch = c[:, 3] - c[:, 1]
        for i in range(n):
            touch = np.nonzero((np.abs(ch - ch[i]) <= 0.15 * ch[i]) & (c[:, 0] <= c[i, 2] + 1.5) & (c[:, 2] >= c[i, 0] - 1.5)
                               & (c[:, 1] <= c[i, 3] + 1.5) & (c[:, 3] >= c[i, 1] - 1.5))[0]
            for j in touch:
                parent[find(int(j))] = find(i)
        groups: dict = {}
        for i in range(n):
            groups.setdefault(find(i), []).append(i)
        labels = [ln["bbox"] for ln in ink.get("lines") or [] if SCALE_TEXT.search(ln["text"])]
        for g in groups.values():
            if len(g) < 3:
                continue
            x0, y0, x1, y1 = c[g, 0].min(), c[g, 1].min(), c[g, 2].max(), c[g, 3].max()
            hh = float(np.median(ch[g]))
            if x1 - x0 < 3 * hh:
                continue
            box = [(x0 - hh) / sx, (y0 - 4 * hh) / sy, (x1 + hh) / sx, (y1 + 4 * hh) / sy]
            # a checker (cells meeting only corner to corner, in two rows) is a scale bar by itself; any other row of
            # cells needs its scale label (USDA draws its labels as glyph outlines: the checker alone tells there)
            ys = sorted({(round(float(c[i, 1])), round(float(c[i, 3]))) for i in g})
            checker = len(ys) >= 2 and any(abs(a[1] - b[0]) <= 1.5 for a in ys for b in ys)
            if checker or any(b[0] <= box[2] and b[2] >= box[0] and b[1] <= box[3] and b[3] >= box[1] for b in labels):
                out.append([round(float(v), 6) for v in box])
    ink["scale_bars"] = out
    return out


_TEMPLATES: dict = {}
_TEMPLATES_LOCK = threading.Lock()
_TEMPLATES_MAX = 4000


def _template_cached(t: dict, k: float):
    """build_template of a legend row at ratio k, once per row glyph and ratio across every sheet and pass of a set
    (each build rasterises every rotation and mirror: ~0.1 s a row)."""
    key = (id(t["segs"]), id(t.get("fills")), k)
    hit = _TEMPLATES.get(key)
    if hit is not None and hit[0] is t["segs"] and hit[1] is t.get("fills"):
        return hit[2]
    tp = build_template(t["segs"], k, t.get("fills") or (), fill_paths_only=bool(t.get("fill_paths_only")))
    with _TEMPLATES_LOCK:
        if len(_TEMPLATES) >= _TEMPLATES_MAX:
            _TEMPLATES.clear()
        _TEMPLATES[key] = (t["segs"], t.get("fills"), tp)
    return tp


def sweep_sheet(ink: dict, templates: list[dict], zones: list, *, scale: float | None = None,
                ratio: float | None = None, row_ratios: dict | None = None, evidence: bool = False,
                probe: bool = False) -> dict:   # scale: one ratio, or a tuple of them swept side by side
    """All legend templates on one sheet. templates: [{row, caption, segs (canvas px), pen}]. zones:
    [[x0,y0,x1,y1,label]] page fractions. Returns matches/withheld/excluded/superseded + the ratio used."""
    np = _np()
    page_pt = ink["page_pt"]
    if ink.get("ext") is None or len(ink["ext"]) != len(ink["segs"]):
        ink["ext"] = stroke_extent(ink["segs"])
        ink.pop("_rasters", None)
    # the sheet's rasters outlive one sweep: a set's evidence pass, ratio probes and final pass all reuse them
    rasters: dict = ink.setdefault("_rasters", {})

    def raster_for(pen):
        key = None if pen is None else int(pen) // 8
        if key not in rasters:
            m = pen_mask(ink, pen)
            rasters[key] = SheetRaster(ink["segs"][m], page_pt, fills_in_pen(ink, pen), ext=ink["ext"][m])
        return rasters[key]

    def zone_of(n):
        if frame and not _inside(n, frame):
            return [*frame, "outside the drawing frame"]
        bar = next((b for b in bars if _inside(n, b)), None)
        if bar:
            return [*bar, "graphic scale bar"]
        return next((z for z in zones if _inside(n, z)), None)

    words = ink.get("text") or []
    # THE DRAWING FRAME: nothing outside the sheet's border rectangle is a device (USDA E-201: the border's zone ticks
    # read as a small boxed fixture at a 0.6 ratio)
    frame = drawing_frame(ink)
    bars = scale_bars(ink)
    # TEXT IS NOT A SYMBOL (USDA E-101, 2026-10-22: the keyed notes are drawn as filled glyph outlines, and every
    # filled "O" and "e" read as a ceiling receptacle). A placement inside a text line of 3+ letters is lettering —
    # unless that text is the legend symbol's own lettering.
    # Short text (USDA E-201's "C4" fixture tags: a stroked C reads as a receptacle's circle) blocks too when its
    # letters stand as tall as the symbol: a letter drawn INSIDE a real symbol is much smaller than it.
    tl = [(ln["bbox"], _letters(ln["text"])) for ln in ink.get("lines") or [] if _letters(ln["text"])]

    def in_text(n, own, foot):
        own = _letters(own or "")
        for b, w in tl:
            pad = 0.15 * (b[3] - b[1])
            if not (b[0] - pad <= n[0] <= b[2] + pad and b[1] - pad <= n[1] <= b[3] + pad) or (own and w == own):
                continue
            if len(w) >= 3 or (b[3] - b[1]) * page_pt[1] * PX >= TEXT_AS_SYMBOL * foot:
                return True
        return False

    def sub_near(want, at, foot):
        """The row's subscript written just below-right of a placement."""
        w = _letters(want)
        return any(_letters(t) == w and at[0] <= x <= at[0] + foot and at[1] - 0.1 * foot <= y <= at[1] + foot
                   for t, x, y in words)

    def sibling_subs(t):
        """Subscripts of other rows drawn with this row's glyph (same strokes within 15%)."""
        return {u["subscript"] for u in templates if u is not t and u.get("subscript")
                and abs(u.get("segments", 0) - t.get("segments", 0)) <= max(2, 0.15 * t.get("segments", 0))
                and abs(u.get("length_px", 0) - t.get("length_px", 0)) <= 0.15 * max(1.0, t.get("length_px", 0))}

    def text_near(want, at, foot):
        w = _letters(want)
        return any(_letters(t) == w and math.hypot(x - at[0], y - at[1]) <= max(6.0, foot / 2) for t, x, y in words)

    def other_text_near(want, at, foot):
        w = _letters(want)
        return any(_letters(t) and _letters(t) != w and math.hypot(x - at[0], y - at[1]) <= max(6.0, foot / 2) for t, x, y in words)

    def tpl_at(t, k):
        return _template_cached(t, k)

    text_rows = [t for t in templates if t.get("text_key")]
    templates = [t for t in templates if not t.get("text_key")]

    def _with_text(out):
        if text_rows and ink.get("lines"):
            found = text_symbol_matches(ink["lines"], text_rows, zones, page_pt)
            out["matches"] = out["matches"] + lettering_apart(found, out["matches"], templates, page_pt)
        return out

    def run_at(ks):
        """Every template at every ratio in ks, then one placement per spot (arbitration)."""
        raw, withheld, excluded, capped = [], [], [], []
        order = sorted(templates, key=lambda t: -t["length_px"])
        jobs = [(t, k, tpl_at(t, k)) for t in order for k in ((row_ratios or {}).get(t["row"]) or ks)]
        jobs = [j for j in jobs if j[2]]
        for t in order:                               # rasters built once, before the threads share them
            raster_for(t["pen"])
        # OpenCV's matchTemplate and numpy's gathers release the GIL: the legend rows match side by side
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=MATCH_THREADS) as pool:
            results = list(pool.map(lambda j: match_template(raster_for(j[0]["pen"]), j[2], *(
                (PROBE_COARSE, SCORE_HIGH) if probe else ())), jobs))
        for (t, k, tp), res in zip(jobs, results):
            if res["capped"]:
                capped.append(t["row"])
            for m in res["matches"]:
                n = _norm(m["at"], page_pt)
                z = zone_of(n)
                if not z and t.get("inner_text") and not text_near(t["inner_text"], m["at"], tp["footprint"]):
                    if other_text_near(t["inner_text"], m["at"], tp["footprint"]):
                        excluded.append({"row": t["row"], "at_norm": n, "zone": "lettering"})
                    else:
                        withheld.append({**m, "row": t["row"], "at_norm": n, "foot": tp["footprint"], "no_lettering": True,
                                         "scale": k,
                                         "reason": f"the outline matches but the legend symbol's own lettering "
                                                   f"\"{t['inner_text']}\" is not drawn in it — a different device in the "
                                                   "same outline; look before counting it"})
                    continue
                if not z and in_text(n, t.get("inner_text"), tp["footprint"]):
                    excluded.append({"row": t["row"], "at_norm": n, "zone": "text"})
                    continue
                if not z and t.get("subscript") and not sub_near(t["subscript"], m["at"], tp["footprint"]):
                    continue                  # the plain symbol, or another variant: its own row claims it
                if not z and not t.get("subscript") and any(sub_near(u, m["at"], tp["footprint"]) for u in sibling_subs(t)):
                    continue                  # a sibling row's subscript is written beside it: that row claims it
                if z:
                    excluded.append({"row": t["row"], "at_norm": n, "zone": z[4] if len(z) > 4 else "excluded"})
                else:
                    raw.append({**m, "row": t["row"], "at_norm": n, "foot": tp["footprint"], "scale": k,
                                "explained": m["fit"]})
            for w in res["withheld"]:
                n = _norm(w["at"], page_pt)
                if not zone_of(n) and not in_text(n, t.get("inner_text"), tp["footprint"]):
                    if t.get("inner_text") and not text_near(t["inner_text"], w["at"], tp["footprint"]) and other_text_near(t["inner_text"], w["at"], tp["footprint"]):
                        excluded.append({"row": t["row"], "at_norm": n, "zone": "lettering"})
                        continue
                    withheld.append({**w, "row": t["row"], "at_norm": n, "foot": tp["footprint"], "scale": k})
        # arbitration: the row that EXPLAINS the most ink at a spot (matched template ink minus the sheet ink it
        # leaves unexplained) keeps it. PF E201: a plain-circle J-box glyph (its J is text) covered every data
        # outlet's circle and was the longer template; the data glyph explains the triangle too.
        # Fit QUALITY ranks first (coverage x precision, to 0.02): a simpler glyph swept larger (Reid E-201: the
        # SIMPLEX row at 1.25 over every duplex) explains more pixels by being bigger, not by fitting better.
        accepted, superseded = [], []
        for r in sorted(raw, key=lambda r: (-round(r["coverage"] * r["precision"] / 0.02), -r["explained"])):
            win = next((a for a in accepted if math.hypot(a["at"][0] - r["at"][0], a["at"][1] - r["at"][1])
                        < min(a["foot"], r["foot"]) / 2), None)
            if win:
                if win["row"] != r["row"]:            # the same row found again at another ratio is not news
                    superseded.append({"row": r["row"], "at_norm": r["at_norm"], "by_row": win["row"]})
            else:
                accepted.append(r)
        held: list = []
        for w in sorted(withheld, key=lambda w: -w["coverage"]):
            if any(math.hypot(a["at"][0] - w["at"][0], a["at"][1] - w["at"][1]) < max(a["foot"], w["foot"]) / 2
                   for a in accepted + held):
                continue
            held.append(w)
        # one excluded entry per row and spot: a row swept at two ratios finds the legend's own glyph twice
        cells: dict = {}
        kept_ex = []
        for e in excluded:
            cx, cy = int(e["at_norm"][0] / 0.004), int(e["at_norm"][1] / 0.004)
            if any(abs(o["at_norm"][0] - e["at_norm"][0]) < 0.004 and abs(o["at_norm"][1] - e["at_norm"][1]) < 0.004
                   for gx in (cx - 1, cx, cx + 1) for gy in (cy - 1, cy, cy + 1) for o in cells.get((e["row"], gx, gy), ())):
                continue
            cells.setdefault((e["row"], cx, cy), []).append(e)
            kept_ex.append(e)
        excluded = kept_ex
        clean = lambda d: {f: (round(v, 3) if isinstance(v, float) else v) for f, v in d.items() if f not in ("at", "foot")}
        return {"scale": ks[-1] if len(ks) > 1 else ks[0], "matches": [clean(a) for a in accepted],
                "withheld": [clean(w) for w in held], "excluded": excluded, "superseded": superseded,
                **({"capped_rows": sorted(set(capped))} if capped else {})}

    if scale is not None:
        return _with_text(run_at(tuple(scale) if isinstance(scale, (tuple, list)) else (scale,)))   # several ratios: one pool
    if row_ratios is not None:
        # each legend row at its own ratios, learned across the set's sheets (electrical_takeoff)
        return _with_text({**run_at((1.0,)), "scale_from": "rows"})
    if ratio is not None:
        # the set's ratio, probed once for every plan sheet (set_ratio): 1:1 always alongside it
        out = run_at((1.0,) if ratio == 1.0 else (1.0, ratio))
        return _with_text({**out, "scale_from": "set"})
    out = run_at((1.0,))
    if evidence:
        # pass 1 of a set: the 1:1 sweep and, per legend row, the ratios its near-matches fit best
        pool = [m for m in out["matches"]] + [w for w in out["withheld"] if w.get("coverage", 0) >= RATIO_SEED_COVER]
        _k, ev = estimate_ratio(pool, {t["row"]: t for t in templates}, tpl_at, raster_for, page_pt)
        return _with_text({**out, "row_wins": ev.get("by_row", {})})
    # the plan's symbols may be drawn at another size than the legend's glyphs (USDA E-101's duplexes at 0.8 of the
    # E-002 legend's): the strong 1:1 placements are re-fitted over a fine ladder of ratios, on the spot, and the
    # sheet is swept again at their median best ratio when it clearly differs
    pool = [m for m in out["matches"]] + [w for w in out["withheld"] if w.get("coverage", 0) >= RATIO_SEED_COVER]
    k, evidence = estimate_ratio(pool, {t["row"]: t for t in templates}, tpl_at, raster_for, page_pt)
    if k is None and not out["matches"]:
        # nothing at 1:1 to learn from: the coarse ladder, a ratio taken only for a real clean population
        tally, best = {"1.0": 0}, None
        for kk in SCALE_LADDER:
            r = run_at((kk,))
            clean = [m for m in r["matches"] if m["coverage"] >= PROBE_COVER and m["precision"] >= PROBE_PRECISION]
            tally[str(kk)] = len(clean)
            if len(clean) >= PROBE_MIN and (best is None or len(clean) > tally[str(best["scale"])]):
                best = r
        return _with_text({**(best or out), "scale_tally": tally})
    if k is not None:
        out = run_at((1.0, k))
        out["scale_evidence"] = evidence
    return _with_text(out)


def plan_row_ratios(row_wins: dict, rows_found: set, rows: list[dict]) -> tuple[dict, list]:
    """Per legend row, the ratios to sweep at: 1:1, plus the ratio its own near-matches fit best across the set
    (two or more agreeing). -> ({row: ratios}, rows with no evidence and no placement at all: candidates for
    probe_rows, the set's commonest ratio when RATIO_MIN_SUPPORT placements agree on one, else None)."""
    allw = [k for ks in row_wins.values() for k in ks]
    set_k = None
    if len(allw) >= RATIO_MIN_SUPPORT:
        mode = max(set(allw), key=allw.count)
        if allw.count(mode) >= RATIO_MIN_SUPPORT and abs(mode - 1.0) >= RATIO_MIN_DELTA:
            set_k = mode
    out, blind = {}, []
    for t in rows:
        ks = {1.0}
        own = row_wins.get(t["row"]) or []
        if own:
            mode = max(set(own), key=own.count)
            if own.count(mode) >= 2 and abs(mode - 1.0) >= RATIO_MIN_DELTA:
                ks.add(mode)
        if plain_circle(t["segs"]):
            out[t["row"]] = (1.0,)
            continue
        out[t["row"]] = tuple(sorted(ks, key=lambda k: (k != 1.0, k)))
        # a row found at 1:1 with no near-match fitting another size is drawn at 1:1; a row with no evidence at all
        # is probed (probe_rows), the set's commonest ratio first
        if not own and t["row"] not in rows_found:
            blind.append(t)
    return out, blind, set_k


def probe_rows(ink: dict, rows: list[dict], zones: list, set_k: float | None = None) -> dict:
    """Rows that found nothing and fit nothing at 1:1, swept on one sheet at each ratio of PROBE_LADDER with every
    gate (USDA's exit-sign glyph is drawn at 1/0.6 of the plan's block and has no 1:1 near-match to learn from).
    -> {row: {ratio: clean placements}}, summed over the set's sheets by pick_probed."""
    found: dict = {}
    ladder = PROBE_LADDER if not set_k or set_k in PROBE_LADDER else (set_k, *(k for k in PROBE_LADDER if abs(k - set_k) > 0.02))
    for k in ladder:
        r = sweep_sheet(ink, rows, zones, scale=k, probe=True)
        for m in r["matches"]:
            if m.get("precision", 0) >= PROBE_PRECISION:
                per = found.setdefault(m["row"], {})
                per[k] = per.get(k, 0) + 1
    return found


def pick_probed(probed: list[dict]) -> dict:
    """The ratio with the most clean placements of each probed row across the set, when it has PROBE_ROW_MIN."""
    tot: dict = {}
    for found in probed:
        for row, per in found.items():
            for k, n in per.items():
                tot.setdefault(row, {})[k] = tot.get(row, {}).get(k, 0) + n
    out = {}
    for row, per in tot.items():
        k = max(per, key=lambda kk: (per[kk], kk == 0.8))
        if per[k] >= PROBE_ROW_MIN:
            out[row] = k
    return out


PROBE_LADDER = (0.8, 0.6, 1.25)
PROBE_COARSE = 0.75
PROBE_ROW_MIN = 2
SET_RATIO_LADDER = (1.0, 0.8, 0.65, 0.5, 1.25, 1.5)
SET_RATIO_ROWS = 8


def set_ratio(ink: dict, templates: list[dict], zones: list) -> tuple[float, dict]:
    """The plan-symbol / legend-glyph ratio of a SET, probed on one plan sheet: the most distinctive rows swept at each
    ratio of SET_RATIO_LADDER with every gate (precision, edge run-on, lettering, drawing frame, zones), CLEAN
    placements tallied. CAD symbol blocks plot at one paper size whatever the view, so a set has one ratio (USDA:
    the E-002 legend glyphs are drawn larger than the plans' blocks; its exit signs only match at 0.6). A ratio other
    than 1:1 needs PROBE_MIN clean placements and PROBE_GAIN times 1:1's."""
    rows = [t for t in templates if not t.get("text_key") and not t.get("tagged_type") and t.get("segments", 0) >= 8]
    rows = sorted(rows, key=lambda t: -t.get("segments", 0))[:SET_RATIO_ROWS]
    tally: dict = {}
    if not rows:
        return 1.0, tally
    for k in SET_RATIO_LADDER:
        r = sweep_sheet(ink, rows, zones, scale=k)
        tally[str(k)] = sum(1 for m in r["matches"] if m.get("coverage", 0) >= PROBE_COVER - 0.02
                            and m.get("precision", 0) >= PROBE_PRECISION - 0.05)
    best = max(SET_RATIO_LADDER, key=lambda k: (tally[str(k)], k == 1.0))
    if best != 1.0 and tally[str(best)] >= max(PROBE_MIN, PROBE_GAIN * tally["1.0"] + 1):
        return best, tally
    return 1.0, tally


def estimate_ratio(pool, rows: dict, tpl_at, raster_for, page_pt) -> tuple[float | None, dict]:
    """The plan-symbol / legend-glyph ratio from placements found at 1:1: each re-fitted at every ratio of
    RATIO_LADDER within a few px of where it was found; the ratio with the best fit wins per placement. -> (median
    winning ratio when at least RATIO_MIN_SUPPORT placements agree and it differs from 1:1 by RATIO_MIN_DELTA,
    else None; evidence)."""
    np = _np()
    W, H = page_pt
    wins = []
    by_row: dict = {}
    pool = sorted(pool, key=lambda m: -m.get("coverage", 0))[:RATIO_MAX_PROBES]
    offs = np.array([[dx, dy] for dx in range(-3, 4) for dy in range(-3, 4)], dtype=np.int32)
    for m in pool:
        t = rows.get(m["row"])
        if t is None:
            continue
        sr = raster_for(t["pen"])
        at0 = np.array([int(m["at_norm"][0] * W * PX), int(m["at_norm"][1] * H * PX)], dtype=np.int32)
        best = None
        for k in RATIO_LADDER:
            tp = tpl_at(t, k)
            if not tp:
                continue
            lim = local_limit(tp["footprint"])
            for xf in tp["xfs"]:
                if xf["rotation"] != m.get("rotation") or xf["mirrored"] != m.get("mirrored"):
                    continue
                at = at0[None, :] + offs
                c = sr.coverage(xf, at, lim)
                e, u = sr.sheet_fit(xf, at, lim)
                q = c * (e / np.maximum(1.0, e + u))
                i = int(np.argmax(q))
                if best is None or q[i] > best[0] + 1e-6:
                    best = (float(q[i]), k)
        if best and best[0] >= RATIO_FIT_MIN:
            wins.append(best[1])
            by_row.setdefault(m["row"], []).append(best[1])
    ev = {"placements": len(wins), "ratios": {str(k): wins.count(k) for k in sorted(set(wins))}, "by_row": by_row}
    if len(wins) < RATIO_MIN_SUPPORT:
        return None, ev
    k = float(np.median(wins))
    k = min(RATIO_LADDER, key=lambda r: abs(r - k))
    if abs(k - 1.0) < RATIO_MIN_DELTA:
        return None, ev
    return k, ev


# ── legend ───────────────────────────────────────────────────────────────────

# Legend rows that draw WIRING, not a device: home-run arrows, conduit-run line styles, track. They are read
# for the circuit pass, never counted as EA devices (PF E101 rows "ELECTRICAL HOMERUN, …"; Multi-Trade E1.0
# "CONDUIT RUN 2#12 & 1#12 GRD.-1/2\"C.").
WIRING_CAPTION = re.compile(r"HOME\s*-?\s*RUN|CONDUIT\s*RUN|\bCONDUIT\b.*\b(CONCEALED|EXPOSED|UNDER)|^TRACK\b(?!\s+HEAD)"
                            r"|WIRING\s*(CONCEALED|EXPOSED)|CIRCUIT\s*RUN", re.I)


def unique_strokes(segs, tol: float = 1.0) -> int:
    """Strokes in a sample counted once: a filled shape's outline and its fill edges walk the same lines (Office Building
    E001A: a leader's arrowhead, a solid triangle, read as 6 segments)."""
    seen = set()
    for x0, y0, x1, y1 in (tuple(map(float, s)) for s in segs):
        a, b = (round(x0 / tol), round(y0 / tol)), (round(x1 / tol), round(y1 / tol))
        seen.add((a, b) if a <= b else (b, a))
    return len(seen)


# a legend sample that is only a few strokes with no lettering (a box, a triangle, a leader's arrowhead) is every such
# mark on a plan: Office Building E001A took the arrowhead on the "NEMA STARTER SIZE" leader as a row's sample, and the sweep
# counted 107 leader arrows and keynote hexagon corners, 29 of them on the demolition plans' "area to be demolished"
# arrows (2026-10-28)
BARE_OUTLINE = "a bare outline (<= 4 strokes, no lettering) — every box, arrowhead or keynote corner on the plan " \
               "matches it; count it from its schedule tag (trade_takeoff) or with a marquee"


def bare_outline(segs, has_text: bool) -> str | None:
    return BARE_OUTLINE if not has_text and len(segs) and unique_strokes(segs) <= 4 else None


def _solid_block(segs, _unused=None) -> str | None:
    """A glyph that is mostly one solid block (Multi-Trade E1.0 BRANCH CIRCUIT PANEL: a box packed with 25 strokes)
    matches every hatched or filled box on a plan."""
    np, cv2 = _np(), _cv()
    s = np.asarray(segs, dtype=np.float32)
    x0, y0 = s[:, [0, 2]].min(), s[:, [1, 3]].min()
    w = int(s[:, [0, 2]].max() - x0) + 3
    h = int(s[:, [1, 3]].max() - y0) + 3
    img = _raster(s, w, h, 1.0, x0 - 1, y0 - 1)
    hull = np.zeros_like(img)
    pts = np.argwhere(img > 0)[:, ::-1].astype(np.int32)
    if len(pts) < 3:
        return None
    cv2.fillConvexPoly(hull, cv2.convexHull(pts), 1)
    solid = _solid(img)
    if hull.sum() and solid.sum() / hull.sum() >= 0.75:
        return "the legend glyph is a solid block with no lettering — it matches every hatched or filled box on a plan"
    return None


def plain_circle(segs, tol: float = 0.08) -> bool:
    """A glyph that is only a round outline (every stroke end within tol of one radius from the box centre). A plain
    circle means one thing only at its own size: at another ratio it is the ring of every larger round symbol (USDA's
    RECESSED CEILING FIXTURE at 0.6 matched inside exit signs and the graphic scale bar). It is swept at 1:1 only."""
    np = _np()
    s = np.asarray(segs, dtype=np.float32)
    if len(s) < 6:
        return False
    pts = np.concatenate([s[:, :2], s[:, 2:]])
    cx, cy = (pts[:, 0].min() + pts[:, 0].max()) / 2, (pts[:, 1].min() + pts[:, 1].max()) / 2
    w, h = np.ptp(pts[:, 0]), np.ptp(pts[:, 1])
    if min(w, h) <= 0 or abs(w - h) > tol * max(w, h):
        return False
    R = (w + h) / 4
    r = np.hypot(pts[:, 0] - cx, pts[:, 1] - cy)
    # the strokes' midpoints too: a circle-X or a duplex's diameter ends on the ring but crosses its middle
    mid = (s[:, :2] + s[:, 2:]) / 2
    rm = np.hypot(mid[:, 0] - cx, mid[:, 1] - cy)
    return bool(np.abs(r - R).max() <= tol * R and np.abs(rm - R).max() <= 1.5 * tol * R)


def plain_rectangle(segs, tol: float = 1.5) -> bool:
    """A glyph that is only a rectangle outline, axis-aligned (every stroke on one of its bounding box's four sides;
    a double outline still counts), or that outline with at most two straight lines across it."""
    np = _np()
    s = np.asarray(segs, dtype=np.float32)
    if len(s) < 4:
        return False
    x0, x1 = s[:, [0, 2]].min(), s[:, [0, 2]].max()
    y0, y1 = s[:, [1, 3]].min(), s[:, [1, 3]].max()
    if x1 - x0 < 2 * tol or y1 - y0 < 2 * tol:
        return False
    hor_line = np.abs(s[:, 1] - s[:, 3]) <= tol
    ver_line = np.abs(s[:, 0] - s[:, 2]) <= tol
    hor = hor_line & ((np.abs(s[:, 1] - y0) <= 2 * tol) | (np.abs(s[:, 1] - y1) <= 2 * tol))
    ver = ver_line & ((np.abs(s[:, 0] - x0) <= 2 * tol) | (np.abs(s[:, 0] - x1) <= 2 * tol))
    side = hor | ver
    if not (hor.any() and ver.any()):
        return False
    # a box with at most two straight lines across its inside ("WALL MOUNTED FIXTURE": a bar with one lamp line) is no
    # more distinctive than the box: at a plan's ratio it is every wall cap and border tick (USDA E-201, 29 hits)
    inner = ~side
    if not inner.any():
        return True
    lines = s[inner]
    if not (hor_line[inner] | ver_line[inner]).all():
        return False
    keys = {(round(float(min(a[1], a[3])) / 2), "h") if abs(a[1] - a[3]) <= tol else (round(float(min(a[0], a[2])) / 2), "v")
            for a in lines}
    return len(keys) <= 2


def inner_mark(segs) -> bool:
    """A glyph with a separate mark inside its outline (a letter in a box: Set R's F, CH, J)."""
    np, cv2 = _np(), _cv()
    s = np.asarray(segs, dtype=np.float32)
    if not len(s):
        return False
    x0, y0 = s[:, [0, 2]].min(), s[:, [1, 3]].min()
    img = _raster(s, int(s[:, [0, 2]].max() - x0) + 3, int(s[:, [1, 3]].max() - y0) + 3, 1.0, x0 - 1, y0 - 1)
    n, _lab, st, _c = cv2.connectedComponentsWithStats(img, connectivity=8)
    boxes = [(st[i, 0], st[i, 1], st[i, 0] + st[i, 2], st[i, 1] + st[i, 3]) for i in range(1, n) if st[i, 4] >= 4]
    return any(a != b and b[0] <= a[0] and b[1] <= a[1] and a[2] <= b[2] and a[3] <= b[3] for a in boxes for b in boxes)


def distinctive(segs) -> str | None:
    """None when the glyph can identify a symbol; else why not. The sweep engine's own seed rule
    (assertDistinctiveSymbolSeed): fewer than 3 segments, or 3-5 open strokes with no closed body,
    occur hundreds of times in linework and lettering."""
    n = len(segs)
    if n < 3:
        return f"the legend glyph is {n} segment(s) — too little geometry to identify a symbol"
    if n > 5:
        return None
    nodes: list = []

    def node(x, y):
        for i, (a, b) in enumerate(nodes):
            if math.hypot(a - x, b - y) <= TOL_PX:
                return i
        nodes.append((x, y))
        return len(nodes) - 1
    parent: dict = {}

    def find(i):
        while parent.setdefault(i, i) != i:
            i = parent[i]
        return i
    for x1, y1, x2, y2 in segs:
        a, b = node(float(x1), float(y1)), node(float(x2), float(y2))
        if a == b:
            continue
        ra, rb = find(a), find(b)
        if ra == rb:
            return None                   # a closed body
        parent[ra] = rb
    return f"the legend glyph is {n} open strokes with no closed body — a line style or tick, not a countable symbol"

TEXT_KEY = re.compile(r"^\$|^[A-Z]{1,3}\d?$")


def _text_key(lines: list[dict], x0, y0, x1, y1, W, H):
    """(key, subscript) of a text symbol whose glyph rect (canvas px) holds text runs: "$" and "3" -> ("$", "3");
    "$ O" -> ("$", "O"). None when the rect holds no symbol-like text."""
    runs = []
    for ln in lines:
        b = ln["bbox"]
        cx, cy = (b[0] + b[2]) / 2 * W * PX, (b[1] + b[3]) / 2 * H * PX
        if x0 - 2 <= cx <= x1 + 2 and y0 - 2 <= cy <= y1 + 2 and str(ln["text"]).strip():
            runs.append((b[1], b[0], str(ln["text"]).strip()))
    if not runs:
        return None
    runs.sort()
    raw = " ".join(r[2] for r in runs).split()
    # a lower-case letter alone is a placeholder subscript ("S" with "a": "SUBSCRIPT INDICATES ITEM CONTROLLED"), the S
    # drawn as linework outside the glyph's text: as a key it matched every fixture tag "A" (Office Building E301A/E302A: 51
    # single-pole switches where the plans draw none)
    if raw and re.fullmatch(r"[a-z]{1,2}", raw[0]):
        return None
    toks = [t.upper() for t in raw]
    if not toks or not TEXT_KEY.match(toks[0]):
        return None
    key, sub = toks[0], ""
    if key.startswith("$") and len(key) > 1:
        key, sub = "$", key[1:]
    if len(toks) > 1 and re.fullmatch(r"[A-Z0-9]{1,2}", toks[1]):
        sub = toks[1]
    return key, sub


def text_symbol_matches(lines: list[dict], rows: list[dict], zones: list, page_pt) -> list[dict]:
    """Text-symbol devices on a plan: a run reading the row's key ("$") with its subscript ("3") written just
    below-right of it, or both in one run ("$3"); a bare key matches only the row whose subscript is empty. Runs in
    excluded zones (legend, schedules) are skipped. -> matches like sweep_sheet's, method "text"."""
    W, H = page_pt
    toks = []
    for ln in lines:
        t = str(ln["text"]).strip().upper()
        if t:
            toks.append((t, ln["bbox"]))
    out = []
    by_key = {}
    for r in rows:
        by_key.setdefault(r["text_key"], {})[r["text_sub"]] = r
    for t, b in toks:
        key, sub = (("$", t[1:].strip()) if t.startswith("$") else (t, ""))
        if key not in by_key:
            continue
        h = b[3] - b[1]
        if not sub:
            near = [u for u, c in toks if c is not b and re.fullmatch(r"[A-Z0-9]{1,2}", u)
                    and b[0] - 0.2 * h <= c[0] <= b[2] + 0.8 * h and b[1] + 0.3 * h <= c[1] <= b[3] + 0.8 * h]
            sub = near[0] if near else ""
        row = by_key[key].get(sub)
        if row is None:
            continue
        n = [round((b[0] + b[2]) / 2, 6), round((b[1] + b[3]) / 2, 6)]
        if any(_inside(n, z) for z in zones):
            continue
        out.append({"row": row["row"], "at_norm": n, "coverage": 1.0, "precision": 1.0, "rotation": 0,
                    "mirrored": False, "method": "text", "text": t})
    return out


def lettering_apart(text_matches: list[dict], glyph_matches: list[dict], templates: list[dict], page_pt) -> list[dict]:
    """Text-symbol matches that are not some matched glyph's own lettering. A ceiling occupancy sensor is a circle
    lettered "OS"; the wall OS-switch row's key is "OS" too, so every sensor was counted twice (Office Building E302A). A text
    run within half a matched glyph's footprint of its centre, reading that glyph's inner lettering, is the glyph."""
    W, H = page_pt
    lettered = []
    by_row = {t["row"]: t for t in templates}
    for g in glyph_matches:
        t = by_row.get(g["row"]) or {}
        segs = t.get("segs")
        if t.get("inner_text") and segs is not None and len(segs):
            foot = max(float(segs[:, [0, 2]].max() - segs[:, [0, 2]].min()),
                       float(segs[:, [1, 3]].max() - segs[:, [1, 3]].min())) * float(g.get("scale") or 1.0)
            lettered.append((g["at_norm"][0] * W * PX, g["at_norm"][1] * H * PX, 0.5 * foot,
                             _letters(t["inner_text"])))
    if not lettered:
        return text_matches
    keep = []
    for m in text_matches:
        x, y = m["at_norm"][0] * W * PX, m["at_norm"][1] * H * PX
        if any(math.hypot(x - gx, y - gy) <= r and _letters(m.get("text") or "") == w for gx, gy, r, w in lettered):
            continue
        keep.append(m)
    return keep


def _split_variants(glyphs: list[dict], segs) -> list[dict]:
    """A legend row drawing its symbol twice side by side (Reid Hall E0.1: "DUPLEX RECEPTACLE … FILLED CENTER
    INDICATES GFCI DEVICE" shows the plain and the filled duplex; a double duplex and its GFCI twin): one template of
    the union is two symbols and matches neither on a plan. The row's ink is cut at clear vertical gaps (no stroke
    crosses them, a gap at least 8% of the row's width); when that leaves two or three parts of a size (the smaller at
    least half the larger's area) each holding real linework, each part becomes a row of its own — the first keeps the
    caption, the others say which drawn variant they are. A symbol drawn in disconnected pieces with no clear gap,
    or beside a much smaller mark, stays whole."""
    np = _np()
    out = []
    for g in glyphs:
        if g.get("kind") not in ("symbol", "symbol_group") or not g.get("rect"):
            out.append(g)
            continue
        (x0, y0), (x1, y1) = g["rect"]
        ins = ((segs[:, 0] >= x0 - 1) & (segs[:, 2] >= x0 - 1) & (segs[:, 0] <= x1 + 1) & (segs[:, 2] <= x1 + 1)
               & (segs[:, 1] >= y0 - 1) & (segs[:, 3] >= y0 - 1) & (segs[:, 1] <= y1 + 1) & (segs[:, 3] <= y1 + 1))
        s = segs[ins]
        if len(s) < 12 or x1 - x0 < 1.6 * (y1 - y0):
            out.append(g)
            continue
        iv = sorted(zip(np.minimum(s[:, 0], s[:, 2]).tolist(), np.maximum(s[:, 0], s[:, 2]).tolist()))
        cuts, reach = [], iv[0][1]
        for lo, hi in iv[1:]:
            if lo - reach >= max(2.0, 0.08 * (x1 - x0)):
                cuts.append((reach + lo) / 2)
            reach = max(reach, hi)
        if not 1 <= len(cuts) <= 2:
            out.append(g)
            continue
        edges = [x0 - 1, *cuts, x1 + 1]
        parts = []
        for lo, hi in zip(edges, edges[1:]):
            m = (np.minimum(s[:, 0], s[:, 2]) >= lo) & (np.maximum(s[:, 0], s[:, 2]) <= hi)
            p = s[m]
            if len(p):
                parts.append((float(p[:, [0, 2]].min()), float(p[:, [1, 3]].min()), float(p[:, [0, 2]].max()),
                              float(p[:, [1, 3]].max()), int(len(p))))
        areas = [max(1.0, (q[2] - q[0]) * (q[3] - q[1])) for q in parts]
        if len(parts) < 2 or min(areas) < 0.5 * max(areas) or min(q[4] for q in parts) < 6:
            out.append(g)
            continue
        for n, q in enumerate(parts):
            out.append({**g, "rect": [[q[0], q[1]], [q[2], q[3]]], "kind": "symbol", "seedable": True,
                        "caption": g["caption"] if n == 0 else f"{g['caption']} (drawn variant {n + 1})"})
    return out


LEGEND_HEAD = ("SYMBOL LEGEND", "SYMBOL LIST", "SYMBOLS LEGEND", "ELECTRICAL LEGEND", "ELECTRICAL SYMBOLS",
               "LEGEND", "SYMBOLS")


def legend_rows(source_dir: Path, sheet_key: str, ink: dict | None = None, extra_spans: list | None = None,
                region=None) -> dict:
    """The sheet's symbol legend: legendlearn.ts rows (glyph rect + caption) through reading_cli, then each
    seedable row's own segments and pen as a template. -> {status, templates, unseeded, box_norm}."""
    import sheet_image
    from reading.tools import run_node
    np = _np()
    ink = ink or sheet_ink(source_dir, sheet_key)
    W, H = ink["page_pt"]
    vis = pen_mask(ink, None)
    if region is not None:
        # only the band around the legend's own title goes to the reader (Set R E1.0 is 104k segments; the
        # reader's time grows with the ink it is handed, the rows it finds do not)
        rx0, ry0, rx1, ry1 = (region[0] * W * PX, region[1] * H * PX, region[2] * W * PX, region[3] * H * PX)
        sg = ink["segs"]
        vis = vis & (sg[:, 0] >= rx0) & (sg[:, 2] >= rx0) & (sg[:, 0] <= rx1) & (sg[:, 2] <= rx1) \
            & (sg[:, 1] >= ry0) & (sg[:, 3] >= ry0) & (sg[:, 1] <= ry1) & (sg[:, 3] <= ry1)
    segs, lum = ink["segs"][vis], (ink["lum"][vis] if ink["lum"] is not None else None)
    from electrical_circuits import all_lines
    text = {"lines": all_lines(source_dir, sheet_key)}
    if extra_spans:                       # OCR of a legend whose captions are drawn as strokes (Set R E1.0)
        text["lines"] = text["lines"] + [{"text": sp["text"], "bbox": [sp["x0"] / (W * PX), sp["y0"] / (H * PX),
                                                                        sp["x1"] / (W * PX), sp["y1"] / (H * PX)]}
                                         for sp in extra_spans]
    spans = [{"text": ln["text"], "x0": ln["bbox"][0] * W * PX, "y0": ln["bbox"][1] * H * PX,
              "x1": ln["bbox"][2] * W * PX, "y1": ln["bbox"][3] * H * PX} for ln in text["lines"]]
    out = run_node("legend-rows", {"segs": [round(float(v), 2) for v in segs.reshape(-1)], "spans": spans},
                   timeout_s=60)
    templates, unseeded, text_rows = [], [], []
    box = None
    for i, g in enumerate(_split_variants(out.get("glyphs") or [], segs)):
        (x0, y0), (x1, y1) = g["rect"]
        (cx0, cy0), (cx1, cy1) = g["caption_bbox"]
        rect_n = [x0 / (W * PX), y0 / (H * PX), x1 / (W * PX), y1 / (H * PX)]
        cap_n = [cx0 / (W * PX), cy0 / (H * PX), cx1 / (W * PX), cy1 / (H * PX)]
        b = [min(rect_n[0], cap_n[0]), min(rect_n[1], cap_n[1]), max(rect_n[2], cap_n[2]), max(rect_n[3], cap_n[3])]
        box = b if box is None else [min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3])]
        row = {"glyph": i, "caption": g["caption"], "kind": g["kind"], "rect_norm": [round(v, 6) for v in rect_n]}
        if not g.get("seedable"):
            key = _text_key(text["lines"], x0, y0, x1, y1, W, H) if g.get("kind") == "symbol" else None
            if key and not WIRING_CAPTION.search(g["caption"] or ""):
                # a symbol that IS text (USDA E-002's switches: "$", "$" over "3"): counted from the plans' own text
                # runs, key and subscript both (text_symbol_matches)
                text_rows.append({**row, "text_key": key[0], "text_sub": key[1], "segs": np.zeros((0, 4), np.float32),
                                  "pen": None, "fills": [], "inner_text": None, "length_px": 0.0, "segments": 0})
                continue
            unseeded.append({**row, "reason": g.get("seed_warning") or f"{g['kind']} row is not a countable glyph"})
            continue
        inside = ((segs[:, 0] >= x0 - 1) & (segs[:, 2] >= x0 - 1) & (segs[:, 0] <= x1 + 1) & (segs[:, 2] <= x1 + 1)
                  & (segs[:, 1] >= y0 - 1) & (segs[:, 3] >= y0 - 1) & (segs[:, 1] <= y1 + 1) & (segs[:, 3] <= y1 + 1))
        ts = segs[inside]
        if WIRING_CAPTION.search(g["caption"] or ""):
            unseeded.append({**row, "wiring": True, "reason": "wiring line style (home run / conduit run), read for "
                                                               "circuits, not counted as a device"})
            continue
        has_text = any(_letters(ln["text"]) for ln in text["lines"]
                       if x0 - 2 <= (ln["bbox"][0] + ln["bbox"][2]) / 2 * W * PX <= x1 + 2
                       and y0 - 2 <= (ln["bbox"][1] + ln["bbox"][3]) / 2 * H * PX <= y1 + 2)
        why = distinctive(ts) or (None if has_text else _solid_block(ts))
        if why:
            unseeded.append({**row, "reason": why})
            continue
        length = float(np.hypot(ts[:, 2] - ts[:, 0], ts[:, 3] - ts[:, 1]).sum()) if len(ts) else 0.0
        if length < MIN_TEMPLATE_PX or len(ts) < 3:
            unseeded.append({**row, "reason": f"the legend glyph holds {len(ts)} segment(s) / {length:.0f} px of ink — "
                                              "too little to identify a symbol"})
            continue
        pen = int(np.median(lum[inside])) if lum is not None else None
        if not has_text and plain_rectangle(ts):
            # a plain rectangle (USDA E-002 "SURFACE MOUNTED/SUSPENDED LINEAR FIXTURE", Chase's L-500 strips): it is
            # every wall stub, door jamb and casework end on the plan (10 false hits at E-201's freezer doors), so it
            # is counted from the fixture tags beside it (tagged_shapes), never swept as a shape
            unseeded.append({**row, "plain_rectangle": True, "reason": "a plain rectangle — wall stubs and casework "
                                                                         "match it; counted from its fixture tags"})
            continue
        if bare_outline(ts, has_text):
            # a bare box/triangle with no lettering (PF E101 "TROFFER OR LIGHTING PANEL": a 4-segment box; Multi-Trade
            # E1.0 "BRANCH CIRCUIT PANEL": a solid box) matches every such box on the plan, filled or not
            unseeded.append({**row, "reason": BARE_OUTLINE})
            continue
        inner = [ln["text"] for ln in text["lines"]
                 if x0 - 2 <= (ln["bbox"][0] + ln["bbox"][2]) / 2 * W * PX <= x1 + 2
                 and y0 - 2 <= (ln["bbox"][1] + ln["bbox"][3]) / 2 * H * PX <= y1 + 2 and _letters(ln["text"])]
        fills = [rings for rings, fl in ink.get("fills") or []
                 if (pen is None or abs(fl - pen) <= PEN_TOL)
                 and all(x0 - 1 <= rg[:, 0].min() and rg[:, 0].max() <= x1 + 1 and y0 - 1 <= rg[:, 1].min()
                         and rg[:, 1].max() <= y1 + 1 for rg in rings)]
        # a subscript written just below-right of the glyph (VA 589A4: "S" and "S" with a "3" are single-pole and
        # three-way switches; the S is drawn, the 3 is text) is part of the row's identity
        gh = y1 - y0
        sub = [ln["text"].strip() for ln in text["lines"]
               if re.fullmatch(r"[A-Za-z0-9]{1,2}", ln["text"].strip())
               and x1 - 0.2 * gh <= (ln["bbox"][0] + ln["bbox"][2]) / 2 * W * PX <= x1 + 0.9 * gh
               and y0 + 0.35 * gh <= (ln["bbox"][1] + ln["bbox"][3]) / 2 * H * PX <= y1 + 0.7 * gh
               and ln["text"] not in inner]
        templates.append({**row, "row": len(templates), "segs": ts, "pen": pen, "fills": fills,
                          "inner_text": " ".join(inner)[:12] or None, "length_px": round(length, 1),
                          "segments": int(len(ts)), **({"subscript": sub[0].upper()} if len(sub) == 1 else {})})
    for t in text_rows:
        templates.append({**t, "row": len(templates)})
    pad = 0.004
    return {"status": out.get("status"), "note": out.get("note"), "templates": templates, "unseeded": unseeded,
            "box_norm": [round(box[0] - pad, 6), round(box[1] - pad, 6), round(box[2] + pad, 6), round(box[3] + pad, 6)]
            if box else None}
