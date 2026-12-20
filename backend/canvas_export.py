"""Marked-set PDF export — burn the takeoff canvas onto the source sheets.

Distribution artifact: PMs, estimators, or a GC get the sheets exactly as
marked — every condition's shapes drawn in its own color/hatch with the same
quantity labels the canvas shows, notes/clouds/callouts in instrument cobalt,
plus a legend page of per-condition totals. No login needed to read it.
Geometry + quantities only; dollars never appear here (same law as the canvas).

Coordinate law (verified empirically): shapes store verts_norm in the VISUAL
(rotated) page space that pdf.js renders. PyMuPDF draw/insert calls take
UNROTATED mediabox coordinates, so every visual point is mapped through
page.derotation_matrix; text passes rotate=page.rotation to stay horizontal.
"""
from __future__ import annotations

import re
import base64
import binascii
import math
from datetime import datetime
from pathlib import Path

import pdfdoc as fitz
from condition_height import condition_height_ft

COBALT = (0x1F / 255, 0x3F / 255, 0xC7 / 255)  # instrument cobalt — markups + brand accents
INK = (0.12, 0.14, 0.18)
MUTED = (0.45, 0.47, 0.52)
DEDUCT_RED = (0.86, 0.15, 0.15)
# dark (negative-print) palette — sheets invert like the canvas dark mode;
# chrome is styled dark natively, cobalt lightens so it carries on near-black
COBALT_BRIGHT = (0x7C / 255, 0x93 / 255, 0xF5 / 255)
BG_DARK = (0x10 / 255, 0x14 / 255, 0x1B / 255)
INK_DARK = (0.90, 0.92, 0.95)
MUTED_DARK = (0.60, 0.63, 0.70)
RED_DARK = (0.95, 0.45, 0.42)

# Mirrors the canvas HATCHES list. Line hatches: per-family (angle°, pitch pt)
# pairs so a family can carry its own pitch (brick courses ≠ brick joints); the
# decorative styles map to their nearest geometric read — the legend names the
# real style, so identity survives even where the print approximates it.
# Pitches follow the 2026-07 canvas redesign (even rhythms, quieter density).
_HATCH_LINES = {
    "diag": [(45, 8.5)], "diag2": [(135, 8.5)], "cross": [(45, 8.5), (135, 8.5)],
    "diagdense": [(45, 4.2)], "horiz": [(0, 8)], "vert": [(90, 8)],
    "grid": [(0, 10), (90, 10)], "brick": [(0, 8), (90, 16)], "plank": [(0, 8)],
    "herring": [(45, 8.5), (135, 8.5)], "basket": [(0, 9), (90, 9)],
    "checker": [(45, 6)], "wave": [(0, 9)],
}
_HATCH_DOTS = {"dots": 8.5, "speckle": 12, "fleur": 16}
_HATCH_LABELS = {
    "solid": "Solid", "diag": "Diagonal", "diag2": "Diagonal reverse",
    "cross": "Crosshatch", "diagdense": "Diagonal dense", "horiz": "Horizontal",
    "vert": "Vertical", "grid": "Square / tile", "brick": "Brick / running bond",
    "plank": "Plank / wood", "herring": "Herringbone", "basket": "Basketweave",
    "checker": "Checker", "wave": "Wave / scallop", "dots": "Sand / dots",
    "speckle": "Terrazzo / speckle", "fleur": "Fleur-de-lis",
    "chevron": "Chevron", "hexagon": "Hex tile", "penny": "Penny round",
    "octagondot": "Octagon & dot", "pinwheel": "Pinwheel / hopscotch",
    "harlequin": "Harlequin / diamond", "woodgrain": "Wood grain",
    "concrete": "Concrete / stipple",
}

# Tiled-geometry hatches (2026-07 drafting-set additions). These carry real
# tile geometry that (angle, pitch) line families can't express — hex lattices,
# penny rounds, pinwheel courses — so the print keeps pattern identity instead
# of approximating everything to diagonals. Primitives are authored in the
# canvas SVG tile units and scaled by _TILE_K at draw time to match the
# export's quieter density.
_TILE_K = 0.75


def _bez_pts(p0, p1, p2, p3, n=6):
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        pts.append((u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
                    u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1]))
    return pts


def _chain_segs(pts):
    return [(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]) for i in range(len(pts) - 1)]


def _hex_segs(cx, cy, s=5.0):
    h = 0.8660 * s
    p = [(cx - s, cy), (cx - s / 2, cy - h), (cx + s / 2, cy - h),
         (cx + s, cy), (cx + s / 2, cy + h), (cx - s / 2, cy + h)]
    return [(p[i][0], p[i][1], p[(i + 1) % 6][0], p[(i + 1) % 6][1]) for i in range(6)]


# Per-tile primitives: segs = stroked segments (clipped exactly), rings =
# stroked circles, dots = filled circles, fills = filled polygons (both
# emitted only when inside the shape). Corner-anchored primitives are emitted
# once per tile — the neighbor tile supplies the wrapped copy.
_HATCH_TILED = {
    "chevron": {"w": 16, "h": 8, "segs": _chain_segs([(0, 6), (4, 2), (8, 6), (12, 2), (16, 6)])},
    "hexagon": {"w": 15, "h": 8.6603, "segs": _hex_segs(0, 0) + _hex_segs(7.5, 4.3301)},
    "penny": {"w": 14, "h": 12, "rings": [(3.5, 3, 3.2), (10.5, 3, 3.2), (0, 9, 3.2), (7, 9, 3.2)]},
    "octagondot": {
        "w": 14, "h": 14,
        "segs": _chain_segs([(4.5, 0), (9.5, 0), (14, 4.5), (14, 9.5), (9.5, 14), (4.5, 14), (0, 9.5), (0, 4.5), (4.5, 0)]),
        "fills": [[(0, -1.8), (1.8, 0), (0, 1.8), (-1.8, 0)]],
    },
    "pinwheel": {"w": 16, "h": 16, "segs": [(0, 0, 16, 0), (0, 0, 0, 16), (0, 6, 10, 6), (6, 10, 16, 10), (10, 0, 10, 10), (6, 6, 6, 16)]},
    "harlequin": {"w": 10, "h": 16, "segs": _chain_segs([(5, 0), (10, 8), (5, 16), (0, 8), (5, 0)])},
    "woodgrain": {
        "w": 24, "h": 18,
        "segs": (_chain_segs(_bez_pts((0, 4), (6, 7), (18, 1), (24, 4)))
                 + _chain_segs(_bez_pts((0, 9), (6, 6.5), (18, 11.5), (24, 9)))
                 + _chain_segs(_bez_pts((0, 14), (6, 17), (18, 11), (24, 14)))),
        "rings": [(12, 9, 1.7)],
    },
    "concrete": {
        "w": 20, "h": 20,
        "segs": (_chain_segs([(12, 6.8), (13.6, 9.4), (10.4, 9.4), (12, 6.8)])
                 + _chain_segs([(4, 16.8), (5.7, 19.4), (2.3, 19.4), (4, 16.8)])),
        "dots": [(3, 4), (9, 2), (15, 6), (6, 10), (17, 13), (11, 16), (2, 15)],
    },
}


def _hex_rgb(h, default=(0.4, 0.42, 0.47)):
    try:
        h = (h or "").lstrip("#")
        return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except (ValueError, IndexError):
        return default


def _num(v, d=1):
    s = f"{float(v):,.{d}f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


# ── unit-system display edge (mirrors frontend lib/units.js) ─────────────────
# All stored quantities are feet/SF; a metric project converts at format time
# only. m²/· are latin-1, so the base-14 fonts render them.
_M_PER_FT = 0.3048
_M2_PER_SF = 0.09290304


def _fmt_area(sf: float, units: str, d=1) -> str:
    return f"{_num(sf * _M2_PER_SF, d)} m²" if units == "metric" else f"{_num(sf, d)} SF"


def _fmt_len(lf: float, units: str, d=1) -> str:
    return f"{_num(lf * _M_PER_FT, d)} m" if units == "metric" else f"{_num(lf, d)} LF"


def _parse_key(key: str):
    """Canvas sheet key → (pdf name, 0-based page). Page 1 is the bare name."""
    if "#" in key:
        name, _, n = key.rpartition("#")
        if name and n.isdigit():
            return name, max(0, int(n) - 1)
    return key, 0


# ── match-line stitches (frontend lib/stitches.js twin) ──────────────────────
# A stitch is a persisted composite working surface: members placed at px
# offsets in the canvas's baseline raster frame. The Marked Set burns it as ONE
# page at its composite dimensions — the honest rendering of what was measured
# (shapes were traced on the composite; a room crossing the match line is one
# ring with one quantity). Offsets/extents arrive in image px at the canvas's
# RENDER_SCALE; PDF points are px / _STITCH_PX_PER_PT.

_STITCH_PREFIX = "stitch:"
_STITCH_PX_PER_PT = 2.0   # frontend sheets.js RENDER_SCALE — matched pair


def _stitch_index(ann: dict) -> dict:
    """id → sanitized stitch ({name, members:[{key, dx, dy}]}); malformed
    entries are dropped (the frontend hydrate-gate rule, one corrupt entry
    never takes the export down)."""
    out = {}
    for e in ann.get("stitches") or []:
        if not isinstance(e, dict):
            continue
        sid = e.get("id")
        members = e.get("members")
        if not (isinstance(sid, str) and sid.startswith(_STITCH_PREFIX)
                and isinstance(members, list) and len(members) >= 2):
            continue
        ms = []
        for m in members:
            if not isinstance(m, dict):
                break
            key, dx, dy = m.get("key"), m.get("dx"), m.get("dy")
            if not (isinstance(key, str) and key
                    and isinstance(dx, (int, float)) and isinstance(dy, (int, float))
                    and math.isfinite(dx) and math.isfinite(dy)):
                break
            ms.append({"key": key, "dx": float(dx), "dy": float(dy)})
        else:
            seams = e.get("seams")
            ok = (isinstance(seams, list) and 0 < len(seams) < len(ms)
                  and all(v is None or (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v))
                          for v in seams))
            out[sid] = {"name": e.get("name") or "Stitched sheets", "members": ms,
                        **({"seams": [None if v is None else float(v) for v in seams]} if ok else {})}
    return out


def _stitch_seam_clips(boxes: list[tuple], seams: list | None = None):
    """Per-member visible boxes: where members overlap along the dominant
    chain axis, the overlap splits at a seam — same rule as the canvas
    (lib/stitches.js seamClips), so ink never double-draws at the match line.
    The seam is the stitch's verified one for that joint (`seams[k]`, #642:
    where the linework meets), kept inside the page overlap, else the midline.
    boxes = [(x0, y0, x1, y1)] in stitch-local px; returns the clipped copies."""
    seams = seams or []

    def at(k, lo, hi):
        v = seams[k] if k < len(seams) else None
        v = v if isinstance(v, (int, float)) and math.isfinite(v) else (lo + hi) / 2
        return max(lo, min(hi, v))
    clips = [list(b) for b in boxes]
    if len(boxes) < 2:
        return clips
    cxs = [(b[0] + b[2]) / 2 for b in boxes]
    cys = [(b[1] + b[3]) / 2 for b in boxes]
    horizontal = (max(cxs) - min(cxs)) >= (max(cys) - min(cys))
    order = sorted(range(len(boxes)), key=lambda i: boxes[i][0] if horizontal else boxes[i][1])
    for k in range(len(order) - 1):
        i, j = order[k], order[k + 1]
        if horizontal and boxes[j][0] < boxes[i][2]:
            seam = at(k, boxes[j][0], boxes[i][2])
            clips[i][2] = min(clips[i][2], seam)
            clips[j][0] = max(clips[j][0], seam)
        elif not horizontal and boxes[j][1] < boxes[i][3]:
            seam = at(k, boxes[j][1], boxes[i][3])
            clips[i][3] = min(clips[i][3], seam)
            clips[j][1] = max(clips[j][1], seam)
    return clips


def _describe(s: dict, cond: dict | None, units: str = "imperial") -> str:
    """The shape's on-canvas chip text (latin-1 safe for the base-14 fonts)."""
    tag = (cond or {}).get("finish_tag") or "?"
    c = s.get("computed") or {}
    a = c.get("area_sf") or 0
    lf = c.get("perimeter_lf") or 0
    role = s.get("measure_role")
    if role == "count":
        return f"{tag} · {_num(c.get('count') or 1, 0)} EA"
    if role == "deduct":
        return f"{tag} · -{_fmt_area(a, units)} deduct"
    if role == "surface_area":
        h = s.get("height_ft") or condition_height_ft(cond) or 0
        # the height in the chip's own units: "8.7 m² wall (7.2 m × 1.22 m)", never "× 4'" beside metres (QA)
        hh = float(h or 0)
        height = f"{_num(hh * _M_PER_FT, 2)} m" if units == "metric" else f"{_num(hh, 2)}'"
        return f"{tag} · {_fmt_area(a, units)} wall ({_fmt_len(lf, units)} × {height})"
    if role == "linear":
        return f"{tag} · {_fmt_len(lf, units)}" + (f" · {_fmt_area(a, units)} border" if a > 0 else "")
    return f"{tag} · {_fmt_area(a, units)}"


# ── geometry helpers (all in visual space; transformed only at draw time) ─────

def _dedupe_ring(pts):
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    return pts


def _centroid(poly):
    a = cx = cy = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        cr = x1 * y2 - x2 * y1
        a += cr
        cx += (x1 + x2) * cr
        cy += (y1 + y2) * cr
    if abs(a) < 1e-9:
        return (sum(p[0] for p in poly) / n, sum(p[1] for p in poly) / n)
    a *= 0.5
    return (cx / (6 * a), cy / (6 * a))


def _line_poly_spans(p0, p1, poly):
    """Sub-segments of p0→p1 inside a simple polygon (even-odd pairing)."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    ts = []
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        ex, ey = bx - ax, by - ay
        den = dx * ey - dy * ex
        if abs(den) < 1e-12:
            continue
        t = ((ax - p0[0]) * ey - (ay - p0[1]) * ex) / den
        u = ((ax - p0[0]) * dy - (ay - p0[1]) * dx) / den
        if 0 <= u < 1 and 0 <= t <= 1:
            ts.append(t)
    ts.sort()
    spans = []
    for i in range(0, len(ts) - 1, 2):
        t0, t1 = ts[i], ts[i + 1]
        if t1 - t0 > 1e-6:
            spans.append(((p0[0] + dx * t0, p0[1] + dy * t0),
                          (p0[0] + dx * t1, p0[1] + dy * t1)))
    return spans


def _in_poly(x, y, poly):
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _star_pts(cx, cy, R, points=4, inner=0.38):
    """The brand star (the canvas vertex mark) as a polygon point list."""
    pts = []
    for i in range(points * 2):
        a = math.pi * i / points - math.pi / 2
        rad = R if i % 2 == 0 else R * inner
        pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    return pts



_QUARTERS = ("", "\u00bc", "\u00bd", "\u00be")


def dim_readout(feet: float) -> str:
    """A dimension string's length to the nearest quarter inch, 13.7917 -> 13'-9\u00bd" (the canvas's lib/units.js
    dimReadout; live test r30, item 17c: it read 13'-9"). The fractions are in WinAnsi, so helv prints them."""
    q = int(math.floor(abs(feet) * 48 + 0.5))   # half up, as the canvas's Math.round
    ft, rem = divmod(q, 48)
    return f"{'-' if feet < 0 and q else ''}{ft}'-{rem // 4}{_QUARTERS[rem % 4]}\""


class _PageCtx:
    """Visual-space drawing surface over a (possibly rotated) fitz page."""

    def __init__(self, page, dark=False, units="imperial"):
        self._legacy_input=not isinstance(page,fitz.Page)
        page = self.page = fitz.adapt_page(page)
        self.dark = dark
        self.units = units
        self.W = page.rect.width
        self.H = page.rect.height
        self._m = page.derotation_matrix if page.rotation else None
        self._run_boxes = []      # the run labels already on this page (label(avoid=True))

    def pt(self, x, y):
        p = fitz.Point(x, y)
        q=p * self._m if self._m else p
        return fitz.legacy_point(q) if self._legacy_input else q

    def text(self, x, y, s, size=7, color=INK, font="helv"):
        self.page.insert_text(self.pt(x, y), s, fontsize=size, fontname=font,
                              color=color, rotate=self.page.rotation)

    # A label WRAPS at this fraction of the sheet width, and stops after this many
    # lines. Before that it was one unbounded line: a real note ("movement joints per
    # TCNA EJ171: 1/4in min at every wall, column and change of plane; …")
    # rendered as a single streak clear across the sheet, straight over
    # the room finish schedule it was drawn next to. A marked set that one long note
    # can obliterate is not a deliverable.
    _LABEL_WRAP_FRAC = 0.22
    _LABEL_MAX_LINES = 10

    def _wrap(self, s, size):
        """Greedy word wrap to _LABEL_WRAP_FRAC of the sheet width. A single word
        longer than the line is left whole rather than broken — a product code or a
        dimension string is worth an over-wide line; a paragraph is not."""
        limit = self.W * self._LABEL_WRAP_FRAC
        words, lines, cur = str(s).split(), [], ""
        for word in words:
            trial = f"{cur} {word}".strip()
            if cur and fitz.get_text_length(trial, fontname="helv", fontsize=size) > limit:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        if cur:
            lines.append(cur)
        if len(lines) > self._LABEL_MAX_LINES:
            lines = lines[:self._LABEL_MAX_LINES]
            # ASCII "...", not U+2026 — helv is WinAnsi and prints the real
            # ellipsis as a stray middot (the same trap the dimension label's
            # feet-inches string already dodges).
            lines[-1] = lines[-1].rstrip(" ,;.") + " ..."
        return lines or [""]

    def label(self, x, y, s, size=7, color=INK, border=None, avoid=False):
        """Text chip with a translucent white halo, centered on (x, y). Long text
        wraps into a block (see _wrap) instead of running off across the drawing.
        ``avoid``: a run's label that would land on another run's label is left off (the
        sheet's legend carries every condition's total): a wall network taken off branch by
        branch stacked dozens of "WALL S6B · 0.7 LF" chips over each other (triage
        2026-12-02, an EOC plan A101). Returns whether the label was drawn."""
        lines = self._wrap(s, size)
        lh = size * 1.28
        w = max(fitz.get_text_length(ln, fontname="helv", fontsize=size) for ln in lines)
        h = lh * len(lines)
        pad = 2.6
        x0, y0 = x - w / 2 - pad, y - h / 2 - pad
        x1, y1 = x + w / 2 + pad, y + h / 2 + pad
        if avoid:
            if any(x0 < b[2] and b[0] < x1 and y0 < b[3] and b[1] < y1 for b in self._run_boxes):
                return False
            self._run_boxes.append((x0, y0, x1, y1))
        ring = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        sh = self.page.new_shape()
        sh.draw_polyline([self.pt(*c) for c in ring] + [self.pt(*ring[0])])
        sh.finish(color=border, fill=(1, 1, 1), fill_opacity=0.82, width=0.7,
                  closePath=True)
        sh.commit()
        for i, ln in enumerate(lines):
            lw = fitz.get_text_length(ln, fontname="helv", fontsize=size)
            self.text(x - lw / 2, y0 + pad + lh * i + size * 0.92, ln, size=size, color=color)
        return True


def _hatch_tiled(ctx: _PageCtx, poly, spec, color):
    """Draw a _HATCH_TILED pattern clipped to the polygon: segments clip
    exactly via _line_poly_spans; rings/dots/fills gate on point-in-poly."""
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    w, h = spec["w"] * _TILE_K, spec["h"] * _TILE_K
    x0 = math.floor(min(xs) / w) * w
    y0 = math.floor(min(ys) / h) * h
    stroke = ctx.page.new_shape()
    fills = ctx.page.new_shape()
    drew_s = drew_f = False
    ty = y0
    while ty < max(ys) + h:
        tx = x0
        while tx < max(xs) + w:
            for sx0, sy0, sx1, sy1 in spec.get("segs", ()):
                p0 = (tx + sx0 * _TILE_K, ty + sy0 * _TILE_K)
                p1 = (tx + sx1 * _TILE_K, ty + sy1 * _TILE_K)
                for a, b in _line_poly_spans(p0, p1, poly):
                    stroke.draw_line(ctx.pt(*a), ctx.pt(*b))
                    drew_s = True
            for cx, cy, r in spec.get("rings", ()):
                x, y = tx + cx * _TILE_K, ty + cy * _TILE_K
                if _in_poly(x, y, poly):
                    stroke.draw_circle(ctx.pt(x, y), r * _TILE_K)
                    drew_s = True
            for cx, cy in spec.get("dots", ()):
                x, y = tx + cx * _TILE_K, ty + cy * _TILE_K
                if _in_poly(x, y, poly):
                    fills.draw_circle(ctx.pt(x, y), 0.7)
                    drew_f = True
            for ring in spec.get("fills", ()):
                pts = [(tx + px * _TILE_K, ty + py * _TILE_K) for px, py in ring]
                if all(_in_poly(x, y, poly) for x, y in pts):
                    fills.draw_polyline([ctx.pt(*p) for p in pts] + [ctx.pt(*pts[0])])
                    drew_f = True
            tx += w
        ty += h
    op = 0.8 if ctx.dark else 0.55
    if drew_s:
        stroke.finish(color=color, width=0.5, stroke_opacity=op)
        stroke.commit()
    if drew_f:
        fills.finish(color=None, fill=color, fill_opacity=op, closePath=True)
        fills.commit()


def _hatch(ctx: _PageCtx, poly, hatch, color):
    """Approximate the condition's hatch pattern, clipped to the polygon."""
    tiled = _HATCH_TILED.get(hatch)
    if tiled:
        _hatch_tiled(ctx, poly, tiled, color)
        return
    spec = _HATCH_LINES.get(hatch)
    if spec:
        xs = [p[0] for p in poly]
        ys = [p[1] for p in poly]
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        half = math.hypot(max(xs) - min(xs), max(ys) - min(ys)) / 2
        sh = ctx.page.new_shape()
        drew = False
        for ang, sp in spec:
            reach = half + sp
            rad = math.radians(ang)
            ux, uy = math.cos(rad), math.sin(rad)
            nx, ny = -uy, ux
            for i in range(-int(reach / sp) - 1, int(reach / sp) + 2):
                ox, oy = cx + nx * sp * i, cy + ny * sp * i
                p0 = (ox - ux * reach * 2, oy - uy * reach * 2)
                p1 = (ox + ux * reach * 2, oy + uy * reach * 2)
                for a, b in _line_poly_spans(p0, p1, poly):
                    sh.draw_line(ctx.pt(*a), ctx.pt(*b))
                    drew = True
        if drew:
            sh.finish(color=color, width=0.5,
                      stroke_opacity=0.8 if ctx.dark else 0.55)
            sh.commit()
        return
    sp = _HATCH_DOTS.get(hatch)
    if sp:
        xs = [p[0] for p in poly]
        ys = [p[1] for p in poly]
        sh = ctx.page.new_shape()
        drew = False
        y = min(ys) + sp / 2
        row = 0
        while y < max(ys):
            x = min(xs) + sp / 2 + (sp / 2 if row % 2 else 0)
            while x < max(xs):
                if _in_poly(x, y, poly):
                    sh.draw_circle(ctx.pt(x, y), 0.8)
                    drew = True
                x += sp
            y += sp
            row += 1
        if drew:
            sh.finish(color=None, fill=color,
                      fill_opacity=0.8 if ctx.dark else 0.55)
            sh.commit()


WHITE_RING = (1, 1, 1)
COUNT_DIAMETER_MIN_PT, COUNT_DIAMETER_MAX_PT = 1.0, 288.0   # frontend/src/lib/countDisplay.js


def count_diameter_pt(cond: dict | None) -> float | None:
    """A condition's optional count ring diameter in PDF points (display only), or None for the standard pin.
    The same rule as the canvas (lib/countDisplay.js countDiameterPt): a real number from 1 to 288 pt, else the pin."""
    v = (cond or {}).get("count_diameter_pt")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v) if COUNT_DIAMETER_MIN_PT <= v <= COUNT_DIAMETER_MAX_PT else None


def _along(pts, t: float):
    """The point a fraction ``t`` of the way along a polyline."""
    segs = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
    total = sum(segs)
    if total <= 0:
        return pts[0]
    goal = total * t
    for (a, b), d in zip(zip(pts, pts[1:]), segs):
        if goal <= d and d > 0:
            f = goal / d
            return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
        goal -= d
    return pts[-1]


def _draw_shape(ctx: _PageCtx, s: dict, cond: dict | None):
    verts = s.get("verts_norm") or []
    pts = [(float(x) * ctx.W, float(y) * ctx.H) for x, y in verts]
    if not pts:
        return
    color = _hex_rgb((cond or {}).get("color"))
    role = s.get("measure_role") or "floor_area"
    label = _describe(s, cond, ctx.units)

    if role == "count":
        x, y = pts[0]
        ring = count_diameter_pt(cond)
        if ring is not None:
            # the condition's paper-space ring (OpenTakeoff #660): the same printed size the canvas draws, hollow so
            # the symbol it counts shows through; a white underlay keeps it legible on dark linework
            r = ring / 2
            sh = ctx.page.new_shape()
            sh.draw_circle(ctx.pt(x, y), r)
            sh.finish(color=WHITE_RING, width=min(2.5, r / 2))
            sh.commit()
            sh = ctx.page.new_shape()
            sh.draw_circle(ctx.pt(x, y), r)
            sh.finish(color=color, width=min(1.2, r / 3))
            sh.commit()
            return
        sh = ctx.page.new_shape()
        sh.draw_circle(ctx.pt(x, y), 5)
        sh.finish(color=color, fill=color, fill_opacity=0.22, width=1.4)
        sh.commit()
        sh = ctx.page.new_shape()
        sh.draw_circle(ctx.pt(x, y), 1.1)
        sh.finish(color=None, fill=color)
        sh.commit()
        return

    if role in ("linear", "surface_area"):
        if len(pts) < 2:
            return
        sh = ctx.page.new_shape()
        sh.draw_polyline([ctx.pt(*p) for p in pts])
        # closePath=False: PyMuPDF closes a path by default, which drew a stray line from every open run's end back to
        # its start (live 2026-10-18, Multi-Trade A1.1: diagonal gold/teal lines across the rooms on the marked set)
        sh.finish(color=color, width=2.0, stroke_opacity=0.9, closePath=False,
                  dashes="[6 3] 0" if role == "surface_area" else None)
        sh.commit()
        # the label at the middle of the run's length (a two-point run's "middle vertex" was its end), left off where
        # another run's label already sits
        mx, my = _along(pts, 0.5)
        ctx.label(mx, my - 9, label, border=color, avoid=True)
        return

    # closed shapes: floor_area / deduct
    poly = _dedupe_ring(pts)
    if len(poly) < 3:
        return
    ring = [ctx.pt(*p) for p in poly] + [ctx.pt(*poly[0])]
    hatch = (cond or {}).get("hatch") or "solid"
    fill_hex = (cond or {}).get("fill")
    if role == "deduct":
        _hatch(ctx, poly, "diag", DEDUCT_RED)
        sh = ctx.page.new_shape()
        sh.draw_polyline(ring)
        sh.finish(color=color, width=1.2, dashes="[4 3] 0", closePath=True)
        sh.commit()
    else:
        fill = _hex_rgb(fill_hex) if fill_hex and fill_hex != "none" else None
        if fill:
            sh = ctx.page.new_shape()
            sh.draw_polyline(ring)
            # matches the canvas: 0.18 pattern background, 0.2 for solid fills
            # (dark mode boosts alphas the way the canvas patterns do)
            base = 0.2 if hatch == "solid" else 0.18
            sh.finish(color=None, fill=fill, closePath=True,
                      fill_opacity=base + (0.12 if ctx.dark else 0))
            sh.commit()
        if hatch != "solid":
            _hatch(ctx, poly, hatch, color)
        sh = ctx.page.new_shape()
        sh.draw_polyline(ring)
        sh.finish(color=color, width=1.2, stroke_opacity=0.95, closePath=True)
        sh.commit()
    cx, cy = _centroid(poly)
    ctx.label(cx, cy, label, border=color)


def _chisel_ribbon(pts, w, nib_deg=45.0):
    """Mirror of the canvas chiselRibbon: fixed-nib offsets forward, reversed back —
    a closed polygon. Built in visual space; the caller maps through ctx.pt (an
    isometry, so the ribbon survives page rotation)."""
    a = math.radians(nib_deg)
    vx, vy = math.cos(a) * w / 2, -math.sin(a) * w / 2
    return [(x + vx, y + vy) for x, y in pts] + [(x - vx, y - vy) for x, y in reversed(pts)]


def _arc_to_bezier(x0, y0, x1, y1, r, laf, sf):
    """One SVG elliptical arc (equal radii `r`, no x-rotation) from (x0,y0) to
    (x1,y1), approximated by a single cubic bezier — direct transliteration of
    the canvas lib/geometry.js arcToBezier (endpoint→center per SVG F.6.5, then
    alpha = 4/3·tan(Δθ/4)). Returns (c1x, c1y, c2x, c2y); the end point stays
    the caller's (x1,y1). Control points are plain points, so the scallop
    survives ctx.pt's page transform (an `A` arc would not)."""
    dx, dy = (x0 - x1) / 2.0, (y0 - y1) / 2.0
    rr = abs(r) or 1.0
    lam = (dx * dx + dy * dy) / (rr * rr)
    if lam > 1:
        rr *= math.sqrt(lam)                  # F.6.6.2: grow r to reach the chord
    sign = 1.0 if bool(laf) != bool(sf) else -1.0
    num = rr ** 4 - rr * rr * dy * dy - rr * rr * dx * dx
    den = rr * rr * dy * dy + rr * rr * dx * dx
    coef = sign * math.sqrt(max(0.0, 0.0 if den == 0 else num / den))
    cxp, cyp = coef * dy, -coef * dx          # center in the primed frame

    def ang(ux, uy, vx, vy):
        dot = ux * vx + uy * vy
        ln = (math.hypot(ux, uy) * math.hypot(vx, vy)) or 1.0
        a = math.acos(max(-1.0, min(1.0, dot / ln)))
        return -a if ux * vy - uy * vx < 0 else a

    th1 = ang(1.0, 0.0, (dx - cxp) / rr, (dy - cyp) / rr)
    dth = ang((dx - cxp) / rr, (dy - cyp) / rr, (-dx - cxp) / rr, (-dy - cyp) / rr)
    if not sf and dth > 0:
        dth -= 2 * math.pi
    if sf and dth < 0:
        dth += 2 * math.pi
    th2 = th1 + dth
    alpha = (4.0 / 3.0) * math.tan(dth / 4.0)  # signed with dth → correct sweep
    return (
        x0 - alpha * rr * math.sin(th1), y0 + alpha * rr * math.cos(th1),
        x1 + alpha * rr * math.sin(th2), y1 - alpha * rr * math.cos(th2),
    )


def _cloud_bezier(x0, y0, x1, y1):
    """Revision cloud as cubic-bezier scallops — transliteration of the canvas
    lib/geometry.js cloudBezier, same radius clamp(6, 22, (w+h)/22) and same
    per-edge arc count len/(r*1.6), so the export matches what the screen
    shows. Returns (start, segments) with segments = [((c1x,c1y), (c2x,c2y),
    (endx,endy)), …], a closed loop (last end ≈ start). Built in visual space;
    the caller maps every point through ctx.pt (an isometry, so rotated sheets
    stay correct)."""
    ax0, ay0, ax1, ay1 = min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)
    r = max(6.0, min(22.0, (ax1 - ax0 + ay1 - ay0) / 22.0))
    segments = []
    px, py = ax0, ay0

    def edge(fx, fy, tx, ty):
        nonlocal px, py
        # JS Math.round (half-up), not Python banker's rounding
        n = max(1, int(math.floor(math.hypot(tx - fx, ty - fy) / (r * 1.6) + 0.5)))
        for i in range(1, n + 1):
            qx, qy = fx + (tx - fx) * (i / n), fy + (ty - fy) * (i / n)
            c1x, c1y, c2x, c2y = _arc_to_bezier(px, py, qx, qy, r, 0, 1)
            segments.append(((c1x, c1y), (c2x, c2y), (qx, qy)))
            px, py = qx, qy

    edge(ax0, ay0, ax1, ay0)
    edge(ax1, ay0, ax1, ay1)
    edge(ax1, ay1, ax0, ay1)
    edge(ax0, ay1, ax0, ay0)
    return (ax0, ay0), segments


_IMAGE_MIN_W, _IMAGE_MAX_W = 0.02, 2.0   # markupImage.js clampImageWidth rails, mirrored


def _image_placed_box(w, aspect, sheet_w):
    """Twin of markupImage.imagePlacedBox: width-anchored (bw = w·W, bh = bw·aspect),
    `w` clamped to the same rails so a corrupt record can't mint a giant box; a
    degenerate input is (0, 0) and the caller draws nothing."""
    try:
        w, aspect = float(w), float(aspect)
    except (TypeError, ValueError):
        return 0.0, 0.0
    if not (w > 0 and aspect > 0 and math.isfinite(w) and math.isfinite(aspect) and math.isfinite(sheet_w)):
        return 0.0, 0.0
    bw = min(_IMAGE_MAX_W, max(_IMAGE_MIN_W, w)) * sheet_w
    return bw, bw * aspect


def _image_bytes(src) -> bytes | None:
    """Only a PNG/JPEG DATA url embeds (the canvas and the store mint nothing
    else); an http(s) src or a foreign type is a clean skip, never a fetch."""
    if not isinstance(src, str):
        return None
    if not (src.startswith("data:image/png") or src.startswith("data:image/jpeg")):
        return None
    head, sep, payload = src.partition(",")
    if not sep or ";base64" not in head:
        return None
    try:
        return base64.b64decode(payload, validate=True)
    except (ValueError, binascii.Error):
        return None


def _draw_image_markup(ctx: _PageCtx, m: dict):
    """A raster image markup (marquee capture or upload) burned at its placed
    box. The box is built in VISUAL space and mapped through ctx.pt like every
    other markup, so on a rotated source page it lands where the canvas showed
    it; insert_image takes the page-space rect and `rotate` counters the page
    rotation so the pixels read upright. A corrupt record or bad image data must
    never fail the whole marked set — one skipped image, exported set intact."""
    raw = _image_bytes(m.get("src"))
    if raw is None:
        return
    bw, bh = _image_placed_box(m.get("w"), m.get("aspect"), ctx.W)
    if not (bw > 0 and bh > 0):
        return
    try:
        cx, cy = float(m["at"][0]) * ctx.W, float(m["at"][1]) * ctx.H
    except (TypeError, ValueError, IndexError, KeyError):
        return
    x0, y0 = cx - bw / 2, cy - bh / 2
    corners = [ctx.pt(x0, y0), ctx.pt(x0 + bw, y0), ctx.pt(x0 + bw, y0 + bh), ctx.pt(x0, y0 + bh)]
    rect = fitz.Rect(min(c.x for c in corners), min(c.y for c in corners),
                     max(c.x for c in corners), max(c.y for c in corners))
    if rect.is_empty:
        return
    try:
        ctx.page.insert_image(rect, stream=raw, rotate=ctx.page.rotation, keep_proportion=False)
    except (RuntimeError, ValueError):
        return
    # the canvas's permanent frame — a placed screenshot overlays its own source
    # and is invisible without it (white + slate double stroke reads on both prints)
    ring = [(x0, y0), (x0 + bw, y0), (x0 + bw, y0 + bh), (x0, y0 + bh)]
    for color, width in (((1, 1, 1), 1.6), ((0x2A / 255, 0x35 / 255, 0x50 / 255), 0.7)):
        sh = ctx.page.new_shape()
        sh.draw_polyline([ctx.pt(*c) for c in ring] + [ctx.pt(*ring[0])])
        sh.finish(color=color, width=width, closePath=True)
        sh.commit()
    # source caption (captures only, when the estimator switched it on): the
    # FROZEN origin label stamped at capture time — the same string the canvas
    # shows, so screen and PDF can never disagree
    if m.get("source") == "capture" and m.get("source_label") and m.get("src_sheet_id"):
        label = m.get("src_label")
        if not isinstance(label, str) or not label:
            label = Path(str(m["src_sheet_id"]).split("#", 1)[0]).stem
        page_no = _sheet_key_page(m["src_sheet_id"])
        cap = f"Source: {label} · p.{page_no}" if page_no else f"Source: {label}"
        ctx.label(cx, y0 - 8, cap, size=7, color=INK, border=INK)


def _sheet_key_page(key) -> int:
    """`file.pdf#3` → 3 (the canvas sheet-key codec); a bare file key or a stitch
    key → 0, which drops the "· p.N" clause like the canvas does."""
    if not isinstance(key, str) or key.startswith("stitch:"):
        return 0
    _f, sep, p = key.partition("#")
    if not sep:
        return 0
    try:
        n = int(p)
    except ValueError:
        return 0
    return n if n > 0 else 0


def _draw_premium_markup(ctx: _PageCtx, m: dict):
    from annotation_tools import annotation_scene
    scene = annotation_scene(m, ctx.W, ctx.H, _cloud_bezier)
    for ink in scene["paths"]:
        shape = ctx.page.new_shape()
        start = current = None
        for command in ink["commands"]:
            verb, *coords = command
            points = [ctx.pt(coords[i], coords[i + 1]) for i in range(0, len(coords), 2)]
            if verb == "M":
                start = current = points[0]
            elif verb == "L":
                shape.draw_line(current, points[0])
                current = points[0]
            elif verb == "C":
                shape.draw_bezier(current, *points)
                current = points[-1]
            elif verb == "Z" and current != start:
                shape.draw_line(current, start)
                current = start
        shape.finish(color=_hex_rgb(ink["stroke"]) if ink.get("stroke") else None,
                     fill=_hex_rgb(ink["fill"]) if ink.get("fill") else None,
                     width=ink.get("width", 1), closePath=bool(ink.get("fill")), lineCap=1, lineJoin=1,
                     stroke_opacity=ink["opacity"], fill_opacity=ink["opacity"],
                     blend_mode=ink.get("blend"),
                     dashes=("[" + " ".join(str(n) for n in ink["dash"]) + "] 0") if ink.get("dash") else None)
        shape.commit()
    for ink in scene["texts"]:
        if ink["text"]:
            ctx.text(ink["x"], ink["y"], ink["text"], size=ink["size"], color=_hex_rgb(ink["color"]))


_SVG_TOKEN = re.compile(r"[MLCQZmlcqz]|-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def svg_path_segments(d: str) -> list:
    """The open-source svgpath.js normalized path (absolute M/L/C/Q/Z only; svgToStamp writes nothing else) as
    subpaths of segments: [("L", p0, p1) | ("C", p0, c1, c2, p1)], a quadratic raised to its cubic. Anything else ends
    the read (a hand-edited record never raises)."""
    toks = _SVG_TOKEN.findall(d or "")
    out, cur, start, pos, i, cmd = [], [], None, None, 0, None

    def num():
        nonlocal i
        v = float(toks[i])
        i += 1
        return v
    try:
        while i < len(toks):
            if toks[i].isalpha():
                cmd = toks[i].upper()
                i += 1
                if cmd == "Z":
                    if pos and start and pos != start:
                        cur.append(("L", pos, start))
                    pos = start
                    continue
            if cmd == "M":
                if cur:
                    out.append(cur)
                cur = []
                pos = start = (num(), num())
                cmd = "L"                                   # implicit lineto after a moveto's first pair
            elif cmd == "L":
                p1 = (num(), num())
                cur.append(("L", pos, p1))
                pos = p1
            elif cmd == "C":
                c1, c2, p1 = (num(), num()), (num(), num()), (num(), num())
                cur.append(("C", pos, c1, c2, p1))
                pos = p1
            elif cmd == "Q":
                q, p1 = (num(), num()), (num(), num())
                c1 = (pos[0] + 2 / 3 * (q[0] - pos[0]), pos[1] + 2 / 3 * (q[1] - pos[1]))
                c2 = (p1[0] + 2 / 3 * (q[0] - p1[0]), p1[1] + 2 / 3 * (q[1] - p1[1]))
                cur.append(("C", pos, c1, c2, p1))
                pos = p1
            else:
                break
    except (IndexError, ValueError, TypeError):
        pass
    if cur:
        out.append(cur)
    return out


def _draw_svg_markup(ctx: _PageCtx, m: dict, accent):
    """A vector symbol (an imported .svg stamp, the open-source svgImport): the canvas's placement — a uniform scale
    off the longer viewBox extent, w a fraction of the sheet width, centred on ``at`` — in the symbol's own fill."""
    try:
        vw, vh = float(m["vb"][0]), float(m["vb"][1])
        w = float(m.get("w") or 0.08)
    except (TypeError, ValueError, IndexError):
        return
    longest = max(vw, vh)
    if not (longest > 0) or not (w > 0):
        return
    s = w * ctx.W / longest
    x0, y0 = m["at"][0] * ctx.W - vw * s / 2, m["at"][1] * ctx.H - vh * s / 2

    def at(p):
        return ctx.pt(x0 + p[0] * s, y0 + p[1] * s)
    ink = _hex_rgb(m.get("color"), default=accent) if m.get("color") else accent
    fill = _hex_rgb(m.get("fill")) if isinstance(m.get("fill"), str) and m["fill"] not in ("", "none") else None
    for sub in svg_path_segments(m["path"]):
        sh = ctx.page.new_shape()
        for seg in sub:
            if seg[0] == "L":
                sh.draw_line(at(seg[1]), at(seg[2]))
            else:
                sh.draw_bezier(at(seg[1]), at(seg[2]), at(seg[3]), at(seg[4]))
        sh.finish(color=ink, width=1.2, fill=fill, fill_opacity=0.9 if fill else 1, closePath=False, lineJoin=1)
        sh.commit()


def _draw_markup(ctx: _PageCtx, m: dict, cond: dict | None = None):
    """Draw one annotation.

    Colour precedence mirrors the canvas exactly (TakeoffCanvas.jsx): an
    explicit per-markup colour wins, then the LINKED CONDITION's colour, then
    the cobalt accent. It has to mirror it, or the burned set stops looking
    like the screen it was reviewed on — the one thing a marked set owes.
    `cond` is the markup's condition (markup.condition_id), or None when the
    note is unattached, which is a legitimate state.
    """
    if m.get("annotation_style") and m.get("type") in {"arrow", "highlight", "cloud", "callout", "text"}:
        _draw_premium_markup(ctx, m)
        return
    accent = COBALT_BRIGHT if ctx.dark else COBALT
    if cond and cond.get("color"):
        accent = _hex_rgb(cond.get("color"), default=accent)
    t = m.get("type")
    text = (m.get("text") or "").strip()
    if t == "highlight" and len(m.get("pts") or []) >= 2:
        # honest ink both modes — dark boosts opacity only (matches the canvas alphas)
        ink = _hex_rgb(m.get("color"), default=(accent if cond else (1.0, 0.84, 0.04)))
        pts = [(nx * ctx.W, ny * ctx.H) for nx, ny in m["pts"]]
        w = float(m.get("w") or 0.01) * ctx.W
        alpha = 0.45 if ctx.dark else 0.35
        sh = ctx.page.new_shape()
        if m.get("tip") == "chisel":
            ribbon = _chisel_ribbon(pts, w)
            sh.draw_polyline([ctx.pt(*c) for c in ribbon] + [ctx.pt(*ribbon[0])])
            sh.finish(color=None, fill=ink, fill_opacity=alpha, closePath=True)
        else:
            sh.draw_polyline([ctx.pt(*c) for c in pts])
            sh.finish(color=ink, width=w, stroke_opacity=alpha, lineCap=1, lineJoin=1, closePath=False)
        sh.commit()
    elif t == "text" and m.get("at"):
        x, y = m["at"][0] * ctx.W, m["at"][1] * ctx.H
        ctx.label(x, y, text or "note", size=8, color=accent, border=accent)
    elif t == "svg" and m.get("at") and isinstance(m.get("path"), str) and isinstance(m.get("vb"), list):
        _draw_svg_markup(ctx, m, accent)
    elif t == "image" and m.get("at"):
        _draw_image_markup(ctx, m)
    elif t == "cloud" and m.get("rect"):
        (ax, ay), (bx, by) = m["rect"]
        x0, x1 = sorted((ax * ctx.W, bx * ctx.W))
        y0, y1 = sorted((ay * ctx.H, by * ctx.H))
        # scalloped outline matching the canvas cloudPath (was a plain rectangle)
        p0, segs = _cloud_bezier(x0, y0, x1, y1)
        sh = ctx.page.new_shape()
        for c1, c2, p1 in segs:
            sh.draw_bezier(ctx.pt(*p0), ctx.pt(*c1), ctx.pt(*c2), ctx.pt(*p1))
            p0 = p1
        # solid scallops — the canvas cloud strokes with no dash, and OT's
        # export defaults solid; the old dash belonged to the rectangle stand-in
        sh.finish(color=accent, width=1.6, closePath=True)
        sh.commit()
        if text:
            ctx.label((x0 + x1) / 2, y0 - 8, text, size=8, color=accent, border=accent)
    elif t == "callout" and m.get("at") and m.get("target"):
        ax, ay = m["at"][0] * ctx.W, m["at"][1] * ctx.H
        tx, ty = m["target"][0] * ctx.W, m["target"][1] * ctx.H
        sh = ctx.page.new_shape()
        sh.draw_line(ctx.pt(ax, ay), ctx.pt(tx, ty))
        sh.finish(color=accent, width=1.2)
        sh.commit()
        # filled arrowhead at the target — same proportions as the canvas
        # arrowheadPath (tip at target, base center `size` back along the
        # leader, half-width size*0.5); was a two-stroke open V
        dx, dy = tx - ax, ty - ay
        ln = math.hypot(dx, dy)
        dx, dy = (0.0, 1.0) if ln < 1e-6 else (dx / ln, dy / ln)
        size = 7.0
        bcx, bcy = tx - dx * size, ty - dy * size     # base center
        nx, ny, half = -dy, dx, size * 0.5            # perpendicular half-width
        tri = [(tx, ty), (bcx + nx * half, bcy + ny * half),
               (bcx - nx * half, bcy - ny * half)]
        sh = ctx.page.new_shape()
        sh.draw_polyline([ctx.pt(*c) for c in tri] + [ctx.pt(*tri[0])])
        sh.finish(color=None, fill=accent, closePath=True)
        sh.commit()
        if text:
            ctx.label(ax, ay - 9, text, size=8, color=accent, border=accent)
    elif t == "arrow" and m.get("from") and m.get("to"):
        # stamp-placed leader: shaft + filled arrowhead at the `to` end — same
        # proportions as the canvas arrowheadPath (and the callout arm above).
        # Stamps mint arrows with their own ink (a seam-direction arrow is red
        # + dashed), so color/line_style/weight are honored — honest ink both
        # modes, like the highlighter. Points are plain pairs mapped through
        # ctx.pt (an isometry), so rotated sheets stay correct.
        fx, fy = m["from"][0] * ctx.W, m["from"][1] * ctx.H
        tx, ty = m["to"][0] * ctx.W, m["to"][1] * ctx.H
        ink = _hex_rgb(m.get("color")) if m.get("color") else accent
        try:
            wt = float(m.get("weight") or 1.0)
        except (TypeError, ValueError):
            wt = 1.0
        wt = wt if wt > 0 else 1.0
        sh = ctx.page.new_shape()
        sh.draw_line(ctx.pt(fx, fy), ctx.pt(tx, ty))
        sh.finish(color=ink, width=1.4 * wt, lineCap=1,
                  dashes="[4 3] 0" if m.get("line_style") == "dashed" else None)
        sh.commit()
        dx, dy = tx - fx, ty - fy
        ln = math.hypot(dx, dy)
        dx, dy = (0.0, 1.0) if ln < 1e-6 else (dx / ln, dy / ln)
        size = 8.0
        bcx, bcy = tx - dx * size, ty - dy * size     # base center
        nx, ny, half = -dy, dx, size * 0.5            # perpendicular half-width
        tri = [(tx, ty), (bcx + nx * half, bcy + ny * half),
               (bcx - nx * half, bcy - ny * half)]
        sh = ctx.page.new_shape()
        sh.draw_polyline([ctx.pt(*c) for c in tri] + [ctx.pt(*tri[0])])
        sh.finish(color=None, fill=ink, closePath=True)
        sh.commit()
        if text:
            ctx.label((fx + tx) / 2, (fy + ty) / 2 - 8, text, size=8,
                      color=ink, border=ink)
    elif t == "dimension" and m.get("from") and m.get("to"):
        # standalone dimension string: shaft + perpendicular end ticks + the
        # measured length (len_ft, snapshotted at the sheet's scale when it was
        # placed) as a haloed label. ASCII feet-inches deliberately — helv is
        # WinAnsi, where the canvas's primes would print as `?`. Mirrors the
        # canvas renderer exactly, like every branch above.
        fx, fy = m["from"][0] * ctx.W, m["from"][1] * ctx.H
        tx, ty = m["to"][0] * ctx.W, m["to"][1] * ctx.H
        ink = _hex_rgb(m.get("color")) if m.get("color") else accent
        try:
            wt = float(m.get("weight") or 1.0)
        except (TypeError, ValueError):
            wt = 1.0
        wt = wt if wt > 0 else 1.0
        dl = math.hypot(tx - fx, ty - fy) or 1.0
        dnx, dny = -(ty - fy) / dl, (tx - fx) / dl   # unit normal
        tick = 6.0
        sh = ctx.page.new_shape()
        sh.draw_line(ctx.pt(fx, fy), ctx.pt(tx, ty))
        sh.draw_line(ctx.pt(fx - dnx * tick, fy - dny * tick), ctx.pt(fx + dnx * tick, fy + dny * tick))
        sh.draw_line(ctx.pt(tx - dnx * tick, ty - dny * tick), ctx.pt(tx + dnx * tick, ty + dny * tick))
        sh.finish(color=ink, width=1.4 * wt,
                  dashes="[4 3] 0" if m.get("line_style") == "dashed" else None)
        sh.commit()
        try:
            len_ft = float(m.get("len_ft") or 0.0)
        except (TypeError, ValueError):
            len_ft = 0.0
        lbl = ""
        if len_ft > 0:
            if ctx.units == "metric":
                lbl = f"{len_ft * _M_PER_FT:.2f} m"
            else:
                lbl = dim_readout(len_ft)
        dim_text = " · ".join([s for s in (lbl, text) if s])
        if dim_text:
            ctx.label((fx + tx) / 2 + dnx * 10, (fy + ty) / 2 + dny * 10,
                      dim_text, size=8, color=ink, border=ink)
    elif t == "joint" and m.get("from") and m.get("to"):
        # TCNA EJ171 movement joint: a dashed run with perpendicular end ticks and a
        # standing "EJ" tag. Mirrors the canvas renderer, like every branch here —
        # always dashed, and labelled by TEXT not length: a joint says WHERE the field
        # is broken, and nobody orders against its own length.
        fx, fy = m["from"][0] * ctx.W, m["from"][1] * ctx.H
        tx, ty = m["to"][0] * ctx.W, m["to"][1] * ctx.H
        ink = _hex_rgb(m.get("color")) if m.get("color") else accent
        try:
            wt = float(m.get("weight") or 1.0)
        except (TypeError, ValueError):
            wt = 1.0
        wt = wt if wt > 0 else 1.0
        dl = math.hypot(tx - fx, ty - fy) or 1.0
        dnx, dny = -(ty - fy) / dl, (tx - fx) / dl   # unit normal
        tick = 6.0
        sh = ctx.page.new_shape()
        sh.draw_line(ctx.pt(fx, fy), ctx.pt(tx, ty))
        sh.draw_line(ctx.pt(fx - dnx * tick, fy - dny * tick), ctx.pt(fx + dnx * tick, fy + dny * tick))
        sh.draw_line(ctx.pt(tx - dnx * tick, ty - dny * tick), ctx.pt(tx + dnx * tick, ty + dny * tick))
        sh.finish(color=ink, width=1.4 * wt, dashes="[6 4] 0")
        sh.commit()
        ctx.label((fx + tx) / 2 + dnx * 10, (fy + ty) / 2 + dny * 10,
                  text or "EJ", size=8, color=ink, border=ink)
    elif t == "bubble" and m.get("at"):
        # stamp-placed reference bubble: a labeled circle (pattern origin "PO",
        # keynote numbers). r is normalized to sheet WIDTH like the canvas;
        # draw_circle survives ctx.pt because the derotation is an isometry.
        bx, by = m["at"][0] * ctx.W, m["at"][1] * ctx.H
        try:
            r = float(m.get("r") or 0.0)
        except (TypeError, ValueError):
            r = 0.0
        r = (r if r > 0 else 0.02) * ctx.W
        ink = _hex_rgb(m.get("color")) if m.get("color") else accent
        sh = ctx.page.new_shape()
        sh.draw_circle(ctx.pt(bx, by), r)
        sh.finish(color=ink, width=1.4, fill_opacity=0.85,
                  fill=BG_DARK if ctx.dark else (1, 1, 1))
        sh.commit()
        if text:
            # centered in the disc, sized to fit it (the canvas clamp)
            size = max(4.0, min(9.0, r * 0.9))
            w = fitz.get_text_length(text, fontname="helv", fontsize=size)
            ctx.text(bx - w / 2, by + size * 0.36, text, size=size, color=ink)


# ── legend page ───────────────────────────────────────────────────────────────

def _cond_totals(cond: dict, shapes: list[dict], units: str = "imperial") -> str:
    mult = float(cond.get("multiplier") or 1)
    sf = lf = ea = wall = border = 0.0
    for s in shapes:
        c = s.get("computed") or {}
        role = s.get("measure_role")
        if role == "floor_area":
            sf += c.get("area_sf") or 0
        elif role == "deduct":
            # A RECONCILED deduct (cuts_shape_id set) was boolean-subtracted
            # into its parent at commit time — the parent's area_sf already
            # nets the hole out, so subtracting the deduct's own area here
            # would double-deduct. Mirrors frontend lib/totals.js.
            if not s.get("cuts_shape_id"):
                sf -= c.get("area_sf") or 0
        elif role == "linear":
            lf += c.get("perimeter_lf") or 0
            border += c.get("area_sf") or 0
        elif role == "surface_area":
            wall += c.get("area_sf") or 0
        elif role == "count":
            ea += c.get("count") or 1
    parts = []
    depth = (cond.get("params") or {}).get("depth_ft", cond.get("depth_ft"))
    if abs(sf) > 1e-9 and cond.get("measure_kind") == "volume" and isinstance(depth, (int, float)) and depth > 0:
        # a volume condition's quantity is its CY (footprint x depth), the SF beside it (concrete trade check 2026-11-21:
        # the legend read a footing as "400 SF")
        cy = sf * mult * float(depth) / 27.0
        parts.append(f"{_num(cy * 0.764554857984, 2)} m³" if units == "metric" else f"{_num(cy, 2)} CY")
        parts.append(_fmt_area(sf * mult, units))
    elif abs(sf) > 1e-9:
        parts.append(_fmt_area(sf * mult, units))
    if lf > 1e-9:
        parts.append(_fmt_len(lf * mult, units))
    if border > 1e-9:
        parts.append(f"{_fmt_area(border * mult, units)} border")
    if wall > 1e-9:
        parts.append(f"{_fmt_area(wall * mult, units)} wall")
    if ea > 1e-9:
        parts.append(f"{_num(ea * mult, 0)} EA")
    return " · ".join(parts) or "—"


def suggested(shape: dict) -> bool:
    """An AI suggestion nobody kept yet — the same test the canvas uses (origin.reviewed is exactly False)."""
    return (shape.get("origin") or {}).get("reviewed") is False


def pending_note(pending: list[dict], conditions: list[dict]) -> str:
    """The legend line for the suggestions a marked set leaves out: how many, on how many sheets, under which
    conditions. "" when there are none."""
    if not pending:
        return ""
    tags = {c.get("id"): c.get("finish_tag") or "?" for c in conditions}
    sheets = {s.get("sheet_id") for s in pending}
    names = sorted({tags.get(s.get("condition_id"), "?") for s in pending})
    n = len(pending)
    return (f"{n} suggested shape{'s' if n != 1 else ''} on {len(sheets)} sheet{'s' if len(sheets) != 1 else ''} "
            f"({', '.join(names[:8])}{f' and {len(names) - 8} more' if len(names) > 8 else ''}) are not drawn or totalled here: they are not in "
            "the bid until someone keeps them on the canvas.")


def unreviewed_note(shapes: list[dict]) -> str:
    """The legend line when suggestions ARE drawn (include_pencil): the open-source marked set printed the agent's
    unreviewed shapes and said so. "" when there are none."""
    n = len(shapes)
    scale = (" Their sheet scale is not yet confirmed either."
             if any((s.get("computed") or {}).get("scale_unconfirmed") for s in shapes) else "")
    return (f"{n} shape{'s' if n != 1 else ''} in this set {'were' if n != 1 else 'was'} traced by an agent and not yet reviewed "
            "by the estimator: drawn and totalled here, not in the bid until someone keeps them on the canvas." + scale) if n else ""


def _legend(out, record: dict, conditions: list[dict], shapes: list[dict],
            marked: list, skipped: list[str],
            prepared_by: str | None = None, dark: bool = False,
            units: str = "imperial", labels: dict | None = None, pending: list[dict] | None = None,
            unreviewed: list[dict] | None = None):
    ink = INK_DARK if dark else INK
    muted = MUTED_DARK if dark else MUTED
    accent = COBALT_BRIGHT if dark else COBALT
    W, LM, RM = 612, 48, 564

    def new_col_page():
        pg = out.new_page(width=612, height=792)
        if dark:
            pg.draw_rect(pg.rect, color=None, fill=BG_DARK)
        return pg

    page = new_col_page()

    y = 54
    import company_library
    import settings
    company = settings.get_settings()
    logo = company_library.letterhead_data_uri()
    logo_ok = False
    if logo:
        try:
            data = base64.b64decode(logo.split(",", 1)[1], validate=True)
            if logo.startswith("data:image/svg+xml"):
                with fitz.open(stream=data, filetype="svg") as svg:
                    with fitz.open(stream=svg.convert_to_pdf(), filetype="pdf") as image:
                        data = image[0].get_pixmap().tobytes("png")
            page.insert_image(fitz.Rect(LM, y - 18, LM + 55, y + 6), stream=data)
            logo_ok = True
        except Exception:
            pass  # invalid legacy logos do not break the marked-set export
    if not logo_ok:
        star = _star_pts(LM + 7, y - 4, 7.5)
        sh = page.new_shape()
        sh.draw_polyline([fitz.Point(*p) for p in star] + [fitz.Point(*star[0])])
        sh.finish(color=None, fill=accent, closePath=True)
        sh.commit()
    page.insert_text((LM + (65 if logo_ok else 21), y), company.get("company_name") or "OpenTakeoff",
                     fontsize=12.5, fontname="hebo", color=accent)
    y += 28
    page.insert_text((LM, y), record.get("name") or record.get("id") or "Project",
                     fontsize=16, fontname="hebo", color=ink)
    y += 18
    page.insert_text((LM, y), "MARKED TAKEOFF SET", fontsize=9,
                     fontname="hebo", color=accent)
    y += 14
    now = datetime.now()
    stamp = f"{now:%B} {now.day}, {now:%Y}"   # the day unpadded from .day: the glibc-only dash flag is refused on Windows
    meta = f"{len(marked)} marked sheet{'s' if len(marked) != 1 else ''} · generated {stamp}"
    meta += f" · prepared by {prepared_by}" if prepared_by else " · OpenTakeoff"
    page.insert_text((LM, y), meta, fontsize=8.5, fontname="helv", color=muted)
    y += 12
    sh = page.new_shape()
    sh.draw_line(fitz.Point(LM, y), fitz.Point(RM, y))
    sh.finish(color=accent, width=1.1)
    sh.commit()
    y += 22

    note = pending_note(pending or [], conditions) or unreviewed_note(unreviewed or [])
    if note:
        # dashed box, the canvas's "suggested" look: what this set leaves out (or prints unreviewed), said before any total
        page.insert_text((LM, y), "SUGGESTED, NOT IN BID" if pending else "NOT YET REVIEWED", fontsize=8, fontname="hebo",
                         color=accent)   # base-14 fonts have no em dash
        y += 6
        box = fitz.Rect(LM, y, RM, y + 30)
        sh = page.new_shape()
        sh.draw_rect(box)
        sh.finish(color=accent, width=0.8, dashes="[3 2] 0")
        sh.commit()
        page.insert_textbox(fitz.Rect(LM + 8, y + 5, RM - 8, y + 30), note, fontsize=8.5, fontname="helv", color=ink)
        y += 52

    by_cond: dict[str, list[dict]] = {}
    for s in shapes:
        by_cond.setdefault(s.get("condition_id") or "", []).append(s)
    for cond in conditions:
        rows = by_cond.get(cond.get("id"))
        if not rows:
            continue
        if y > 720:
            page = new_col_page()
            y = 62
        color = _hex_rgb(cond.get("color"))
        fill_hex = cond.get("fill")
        sh = page.new_shape()
        sh.draw_rect(fitz.Rect(LM, y - 9, LM + 30, y + 7))
        sh.finish(color=color, width=1.1,
                  fill=_hex_rgb(fill_hex) if fill_hex and fill_hex != "none" else None,
                  fill_opacity=0.22)
        sh.commit()
        sh = page.new_shape()
        sh.draw_line(fitz.Point(LM + 2, y + 5), fitz.Point(LM + 12, y - 7))
        sh.draw_line(fitz.Point(LM + 12, y + 5), fitz.Point(LM + 22, y - 7))
        sh.finish(color=color, width=0.6, stroke_opacity=0.6)
        sh.commit()
        page.insert_text((LM + 40, y), cond.get("finish_tag") or "?",
                         fontsize=10.5, fontname="hebo", color=ink)
        qty = _cond_totals(cond, rows, units)
        qw = fitz.get_text_length(qty, fontname="helv", fontsize=9.5)
        page.insert_text((RM - qw, y), qty, fontsize=9.5, fontname="helv", color=ink)
        sub = []
        ft = cond.get("flooring_type")
        if ft and ft != "unknown":
            sub.append(str(ft))
        elif cond.get("trade") and str(cond["trade"]).strip().lower() not in ("general", "flooring"):
            from trade_labels import display_name
            sub.append(display_name(cond["trade"]))
        # the fill pattern names what a FILLED shape shows; runs and counts carry none (review 2026-12-03: the legend
        # called framing walls and wall base "Square / tile")
        if any((s.get("measure_role") or "floor_area") in ("floor_area", "deduct") for s in rows):
            sub.append(_HATCH_LABELS.get(cond.get("hatch") or "solid", "Solid"))
        mult = float(cond.get("multiplier") or 1)
        if mult != 1:
            sub.append(f"×{_num(mult, 2)}")
        sub.append(f"{len(rows)} shape{'s' if len(rows) != 1 else ''}")
        page.insert_text((LM + 40, y + 11), " · ".join(sub),
                         fontsize=7.5, fontname="helv", color=muted)
        y += 30

    if y > 700:
        page = new_col_page()
        y = 62
    y += 8
    page.insert_text((LM, y), "BY SHEET", fontsize=8, fontname="hebo", color=muted)
    y += 13
    by_sheet: dict[tuple[str, int], dict[str, list[dict]]] = {}
    for s in shapes:
        f, p = _parse_key(s.get("sheet_id") or "")
        if f:
            by_sheet.setdefault((f, p), {}).setdefault(
                s.get("condition_id") or "", []).append(s)
    for fname, p0, n_items in marked:
        if y > 740:
            page = new_col_page()
            y = 62
        line = (labels or {}).get((fname, p0)) or f"{fname} · p.{p0 + 1}"
        page.insert_text((LM, y), line, fontsize=8.5,
                         fontname="hebo", color=ink)
        tail = f"{n_items} item{'s' if n_items != 1 else ''}"
        tw = fitz.get_text_length(tail, fontname="helv", fontsize=8.5)
        page.insert_text((RM - tw, y), tail, fontsize=8.5, fontname="helv", color=muted)
        y += 12
        groups = by_sheet.get((fname, p0)) or {}
        for cond in conditions:
            rows = groups.get(cond.get("id"))
            if not rows:
                continue
            if y > 750:
                page = new_col_page()
                y = 62
            color = _hex_rgb(cond.get("color"))
            sh = page.new_shape()
            sh.draw_rect(fitz.Rect(LM + 14, y - 6, LM + 22, y + 2))
            sh.finish(color=color, width=0.8, fill=color, fill_opacity=0.25)
            sh.commit()
            page.insert_text((LM + 28, y), cond.get("finish_tag") or "?",
                             fontsize=8.5, fontname="helv", color=ink)
            qty = _cond_totals(cond, rows, units)
            qw = fitz.get_text_length(qty, fontname="helv", fontsize=8.5)
            page.insert_text((RM - qw, y), qty, fontsize=8.5, fontname="helv", color=ink)
            y += 12
        y += 4
    if skipped:
        y += 8
        page.insert_text((LM, y), "Not rendered (source sheet missing): " + ", ".join(skipped),
                         fontsize=7.5, fontname="helv",
                         color=RED_DARK if dark else DEDUCT_RED)


# ── entry point ───────────────────────────────────────────────────────────────

def _void_mark(page, dark: bool = False) -> None:
    """A large diagonal VOID across a voided sheet's page (its marks stay, uncounted)."""
    r = page.rect
    size = min(r.width, r.height) / 6
    page.insert_text((r.width * 0.12, r.height * 0.62), "VOID", fontsize=size, rotate=0,
                     color=(0.85, 0.15, 0.15), fill_opacity=0.25, overlay=True)


def build_marked_set(record: dict, source_dir: Path, ann: dict,
                     prepared_by: str | None = None, dark: bool = False, include_pencil: bool = False):
    """Render the marked takeoff set. Returns (pdf bytes | None, skipped keys).

    prepared_by stamps the legend header ("prepared by ..."). dark renders the
    negative print: legend chrome styled dark natively, each sheet's base
    rasterized and inverted (like the canvas dark mode) with the condition
    overlays drawn in their true colors on top, alphas boosted.

    None means nothing could be rendered (no shapes/markups, or every
    referenced source sheet is missing from disk).
    """
    conditions = ann.get("conditions") or []
    units = "metric" if ann.get("units") == "metric" else "imperial"
    cond_by_id = {c.get("id"): c for c in conditions}
    stitch_by_id = _stitch_index(ann)
    drawn = [s for s in (ann.get("shapes") or []) if s.get("verts_norm")]
    # Suggestions nobody kept (origin.reviewed is False) are not takeoff: the estimate and the proposal leave them
    # out, so the marked set does too — not drawn, not totalled — and its legend says how many were left out
    # (UI rewrite 2026-10-30, audit #4: canvas, estimate, marked set and proposal agree).
    pending = [s for s in drawn if suggested(s)]
    shapes = [s for s in drawn if not suggested(s)]
    # include_pencil (the open-source MCP's marked set, run headless with no estimator to keep anything): the
    # suggestions are drawn and totalled, and the legend says they are unreviewed (MCP audit 2026-12-02, ask 4)
    unreviewed = pending if include_pencil else []
    if include_pencil:
        shapes, pending = drawn, []
    # Voided sheets (voided.py): their marks are drawn under a VOID watermark but never totalled, the rule the estimate commit uses
    import voided
    void_map = voided.voided_map(record)
    counted = voided.counting(shapes, void_map)
    # live {{qty}} in a note linked to a condition, resolved for the print only (note_fields.py; the stored text keeps the
    # template). The set prints kept work, so the quantity is the kept shapes' (pending suggestions are left out above).
    import note_fields
    labels = note_fields.qty_labels(conditions, counted, units)
    markups = [note_fields.resolve_markup(m, labels) for m in (ann.get("markups") or [])
               if m.get("sheet_id") and not m.get("reference_only")]
    if not shapes and not markups:
        return None, []

    by_page: dict[tuple[str, int], dict] = {}
    for s in shapes:
        f, p = _parse_key(s.get("sheet_id") or "")
        if f:
            by_page.setdefault((f, p), {"shapes": [], "markups": []})["shapes"].append(s)
    for m in markups:
        f, p = _parse_key(m.get("sheet_id") or "")
        if f:
            by_page.setdefault((f, p), {"shapes": [], "markups": []})["markups"].append(m)
    if not by_page:
        return None, []

    out = fitz.open()
    srcs: dict[str, fitz.Document | None] = {}
    marked, skipped = [], []
    legend_labels: dict[tuple, str] = {}

    def _src_for(fname: str):
        if fname not in srcs:
            path = source_dir / Path(fname).name
            srcs[fname] = fitz.open(path) if path.exists() else None
        return srcs[fname]

    try:
        keys = sorted(by_page.keys())
        for fname, p0 in keys:
            if fname.startswith(_STITCH_PREFIX):
                st = stitch_by_id.get(fname)
                ok = st is not None
                if ok:
                    for m in st["members"]:
                        mf, mp = _parse_key(m["key"])
                        msrc = _src_for(mf)
                        if msrc is None or mp >= msrc.page_count:
                            ok = False
                            break
                if not ok:
                    skipped.append((st or {}).get("name") or fname)
                    continue
                bucket = by_page[(fname, p0)]
                marked.append((fname, p0, len(bucket["shapes"]) + len(bucket["markups"])))
                legend_labels[(fname, p0)] = f"{st['name']} · stitched composite ({len(st['members'])} sheets)"
                continue
            src = _src_for(fname)
            if src is None or p0 >= src.page_count:
                skipped.append(f"{fname} p.{p0 + 1}")
                continue
            bucket = by_page[(fname, p0)]
            marked.append((fname, p0, len(bucket["shapes"]) + len(bucket["markups"])))
        if not marked:
            return None, skipped

        # legend first (it needs the marked-sheet list), then the sheets
        _legend(out, record, conditions, counted, marked, skipped,
                prepared_by=prepared_by, dark=dark, units=units,
                labels=legend_labels, pending=pending, unreviewed=unreviewed)
        for fname, p0, _n in marked:
            if fname.startswith(_STITCH_PREFIX):
                # Stitched composite (OT #200 port): ONE page at the composite
                # extent — members placed at their aligned offsets, each showing
                # its own half up to the seam, shapes drawn once in the frame
                # they were measured in.
                st = stitch_by_id[fname]
                members, boxes = [], []
                for m in st["members"]:
                    mf, mp = _parse_key(m["key"])
                    spage = srcs[mf][mp]
                    w_px = spage.rect.width * _STITCH_PX_PER_PT
                    h_px = spage.rect.height * _STITCH_PX_PER_PT
                    members.append((spage, mf, mp, m["dx"], m["dy"], w_px, h_px))
                    boxes.append((m["dx"], m["dy"], m["dx"] + w_px, m["dy"] + h_px))
                clips = _stitch_seam_clips(boxes, st.get("seams"))
                ext_w = max(b[2] for b in boxes) / _STITCH_PX_PER_PT
                ext_h = max(b[3] for b in boxes) / _STITCH_PX_PER_PT
                page = out.new_page(width=ext_w, height=ext_h)
                if dark:
                    page.draw_rect(page.rect, color=None, fill=BG_DARK)
                for (spage, mf, mp, dx, dy, w_px, h_px), clip in zip(members, clips):
                    # target = the member's VISIBLE (seam-clipped) box on the
                    # composite; clip = the same box in the member's own frame
                    target = fitz.Rect(clip[0] / _STITCH_PX_PER_PT, clip[1] / _STITCH_PX_PER_PT,
                                       clip[2] / _STITCH_PX_PER_PT, clip[3] / _STITCH_PX_PER_PT)
                    mclip = fitz.Rect((clip[0] - dx) / _STITCH_PX_PER_PT, (clip[1] - dy) / _STITCH_PX_PER_PT,
                                      (clip[2] - dx) / _STITCH_PX_PER_PT, (clip[3] - dy) / _STITCH_PX_PER_PT)
                    if target.is_empty or mclip.is_empty:
                        continue
                    if dark:
                        z = min(3.0, max(1.25, 5200 / max(spage.rect.width, spage.rect.height)))
                        pix = spage.get_pixmap(matrix=fitz.Matrix(z, z), clip=mclip)
                        pix.invert_irect(pix.irect)
                        page.insert_image(target, pixmap=pix)
                    else:
                        page.show_pdf_page(target, srcs[mf], mp, clip=mclip)
                ctx = _PageCtx(page, dark=dark, units=units)
                bucket = by_page[(fname, p0)]
                for s in bucket["shapes"]:
                    _draw_shape(ctx, s, cond_by_id.get(s.get("condition_id")))
                for m in bucket["markups"]:
                    _draw_markup(ctx, m, cond_by_id.get(m.get("condition_id")))
                stamp = f"{st['name']} · stitched composite ({len(st['members'])} sheets) · OpenTakeoff marked set"
                sw = fitz.get_text_length(stamp, fontname="helv", fontsize=7)
                ctx.label(ctx.W - sw / 2 - 16, 14, stamp, size=7, color=MUTED)
                continue
            src = srcs[fname]
            if dark:
                # negative print: rasterize the source page in visual
                # orientation, invert it, and lay it as an unrotated image
                # page — verts_norm then map straight in, no derotation.
                spage = src[p0]
                z = min(3.0, max(1.25, 5200 / max(spage.rect.width,
                                                  spage.rect.height)))
                pix = spage.get_pixmap(matrix=fitz.Matrix(z, z))
                pix.invert_irect(pix.irect)
                page = out.new_page(width=spage.rect.width,
                                    height=spage.rect.height)
                page.insert_image(page.rect, pixmap=pix)
            else:
                out.insert_pdf(src, from_page=p0, to_page=p0)
                page = out[out.page_count - 1]
            ctx = _PageCtx(page, dark=dark, units=units)
            bucket = by_page[(fname, p0)]
            for s in bucket["shapes"]:
                _draw_shape(ctx, s, cond_by_id.get(s.get("condition_id")))
            for m in bucket["markups"]:
                _draw_markup(ctx, m, cond_by_id.get(m.get("condition_id")))
            if voided.canon(f"{fname}#{p0 + 1}" if p0 else fname) in void_map:
                _void_mark(page, dark)
            stem = Path(fname).stem
            stamp = f"{stem} · p.{p0 + 1} · OpenTakeoff marked set"
            sw = fitz.get_text_length(stamp, fontname="helv", fontsize=7)
            ctx.label(ctx.W - sw / 2 - 16, 14, stamp, size=7, color=MUTED)
        return out.tobytes(deflate=True, garbage=3), skipped
    finally:
        out.close()
        for d in srcs.values():
            if d is not None:
                d.close()
