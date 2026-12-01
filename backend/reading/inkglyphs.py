#!/usr/bin/env python3
# Ported from Kentucky AI research opentakeoff/bakeoff/inkglyphs.py @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
"""Glyph templates for lettering drawn as strokes (#564), built from the drawings' own words.

AutoCAD plots text in an SHX font as linework: every letter is a stroked path, and the PDF's text layer holds none of
it. Some exports keep the words anyway, as an "AutoCAD SHX Text" comment laid over each string (pdfiumtext.shx_words
reads them); most do not, and a sheet lettered that way says nothing to a text reader (pn016's SITE CONTROLS BAS
ARCHITECTURE DIAGRAM, 17_FL's and 22_GA's ink-lettered schedules).

The comments are a labelled sample of the fonts: under each one lie the strokes of exactly the string it holds. This
harvests them, document by document, and keeps a glyph only where the pairing is plain:

  STRINGS. A comment of one line and two characters or more (one character alone could be upright or on end); the
  strokes whose centres lie in its box, set in the string's own frame (a string on end reads up the sheet when its
  first stroke is its lowest, down it otherwise).

  GLYPHS. Strokes (each polyline of a path: AutoCAD packs one letter's strokes and the next's into one path object)
  that overlap along the line, or touch where one is a bare upright, are one glyph (glyph_groups); an underline is
  set aside. The string is kept when its glyphs are as many as its characters, each glyph then paired with its
  character.

  CLEANING. A glyph is set in units of the string's height, from its own left edge and the string's baseline. A
  sample far from its character's typical width or height is a piece of a glyph, or two, that the count paired by
  coincidence, and is dropped.

  TEMPLATES. Each character's samples, taken from every document in turn so that no document's font crowds out
  another's, are clustered at the reader's own tolerance (CLUSTER): a font's shape is one template. A template stands
  on three samples from two strings, and on two documents or six samples: a pairing's mistake repeats one document's
  strings, a font repeats across drawings. A small template unlike its character's main one (a symbol paired with a
  letter) is dropped, and so is one another character's larger cluster explains.

VOCABULARY. The words of three letters or more that two or more documents' own text prints, and the words of letters
and digits together (CO2, 1ST) that three or more print: an O or an I is a letter, a 0 or a 1 a digit, where its word
is one of them (inktext.Reader.resolve_pairs).

Walled documents are never read: the caller passes OPEN documents only (mcp/scripts/ink-glyphs-build.mjs checks the
wall), and the output names each document it learned glyphs from.

    python inkglyphs.py --glyphs glyph_docs.tsv --vocabulary word_docs.tsv --out ink_glyphs.json
        (each line: <pdf path>\\t<name>)
"""
from __future__ import annotations

import bisect
import collections
import ctypes
import hashlib
import json
import math
import statistics
import sys
from pathlib import Path

import numpy as np
try: import pdfium_guard  # noqa: F401,E401  PDFium is not thread-safe: one lock per process (pdfium_guard.py)
except ImportError: from backend import pdfium_guard  # noqa: F401
import pypdfium2 as pdfium
import pypdfium2.raw as raw

SHX_TITLE = "AutoCAD SHX Text"
STEP = 0.04            # resampling step along a stroke, in units of the string's height
CLUSTER = 0.012        # chamfer distance two samples of one font's glyph stay within
STEM = 0.15            # a stem drawn by its outline: its two edges this share of the lettering's height apart, at most
OUTLINE_SEAM = 0.01    # a filled glyph's pieces closed across seams this share of the height wide (outline_groups)
OUTLINE_WIDE = 1.3     # a shape of several pieces wider than this many heights may be letters that touch (outline_groups)
OUTLINE_SPECK = 0.04   # a piece or a hole narrower than this share of the height is no part of a glyph's topology
OUTLINE_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-./():&#,'\"%+=@*!?$;<>[]_|\u00b0\u00b1\u00d8\u00bd\u00bc\u00be\u00b2\u00b3"
GX, GY = 12, 16        # the coarse descriptor's grid over x in [-0.1, 1.3], y in [-0.4, 1.2]


# ---------------------------------------------------------------- geometry

def resample(strokes, step: float = STEP):
    """Points every step along a glyph's strokes (each stroke a flat [x, y, x, y, ...]) and its segments."""
    pts, segs = [], []
    for s in strokes:
        xy = list(zip(s[0::2], s[1::2]))
        for (x0, y0), (x1, y1) in zip(xy, xy[1:]):
            segs.append((x0, y0, x1, y1))
            n = max(1, int(math.hypot(x1 - x0, y1 - y0) / step))
            for k in range(n):
                pts.append((x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n))
        if xy:
            pts.append(xy[-1])
        if len(xy) == 1:
            segs.append((xy[0][0], xy[0][1], xy[0][0], xy[0][1]))
    return np.array(pts, float).reshape(-1, 2), np.array(segs, float).reshape(-1, 4)


def descriptor(pts):
    """A glyph's points counted on a coarse grid, each cell's mass shared with its neighbours, unit length: a cheap
    first look that picks the templates worth an exact comparison."""
    g = np.zeros((GY, GX))
    ix = np.clip(((pts[:, 0] + 0.1) / 1.4 * GX).astype(int), 0, GX - 1)
    iy = np.clip(((pts[:, 1] + 0.4) / 1.6 * GY).astype(int), 0, GY - 1)
    np.add.at(g, (iy, ix), 1.0)
    b = g.copy()
    b[1:, :] += 0.5 * g[:-1, :]
    b[:-1, :] += 0.5 * g[1:, :]
    b[:, 1:] += 0.5 * g[:, :-1]
    b[:, :-1] += 0.5 * g[:, 1:]
    v = b.ravel()
    n = np.linalg.norm(v)
    return v / n if n else v


def _pt_seg(p, s):
    x0, y0, x1, y1 = s[:, 0], s[:, 1], s[:, 2], s[:, 3]
    dx, dy = x1 - x0, y1 - y0
    l2 = dx * dx + dy * dy
    px = p[:, 0:1] - x0
    py = p[:, 1:2] - y0
    t = np.where(l2 > 0, np.clip((px * dx + py * dy) / np.where(l2 > 0, l2, 1), 0, 1), 0)
    ex = px - t * dx
    ey = py - t * dy
    return np.sqrt(ex * ex + ey * ey)


def chamfer(a, b):
    """Mean distance of each glyph's points to the other's strokes, both ways, halved."""
    (pa, sa), (pb, sb) = a, b
    return 0.5 * (_pt_seg(pa, sb).min(axis=1).mean() + _pt_seg(pb, sa).min(axis=1).mean())


def hausdorff(a, b):
    """The farthest any point of either glyph lies from the other's strokes: an extra or a missing stroke."""
    (pa, sa), (pb, sb) = a, b
    return max(_pt_seg(pa, sb).min(axis=1).max(), _pt_seg(pb, sa).min(axis=1).max())


def distances(g, templates: list) -> tuple:
    """chamfer() and hausdorff() of one glyph against several templates at once (two distance matrices, not two a
    template): (chamfer, hausdorff), arrays in the templates' order."""
    pg, sg = g
    tp = [t[0] for t in templates]
    ts = [t[1] for t in templates]
    seg_at = np.cumsum([0] + [len(x) for x in ts[:-1]])
    pt_at = np.cumsum([0] + [len(x) for x in tp[:-1]])
    to_t = _pt_seg(pg, np.concatenate(ts))                 # glyph points to every template's segments
    near_t = np.minimum.reduceat(to_t, seg_at, axis=1)       # (glyph points, templates)
    to_g = _pt_seg(np.concatenate(tp), sg).min(axis=1)      # every template point to the glyph's segments
    counts = np.array([len(x) for x in tp], float)
    mean_g = np.add.reduceat(to_g, pt_at) / counts
    max_g = np.maximum.reduceat(to_g, pt_at)
    return 0.5 * (near_t.mean(axis=0) + mean_g), np.maximum(near_t.max(axis=0), max_g)


def glyph(strokes, step: float = STEP):
    pts, segs = resample(strokes, step)
    return {"geo": (pts, segs), "d": descriptor(pts), "w": float(np.ptp(pts[:, 0])) if len(pts) else 0.0,
            "top": float(pts[:, 1].max()) if len(pts) else 0.0, "bot": float(pts[:, 1].min()) if len(pts) else 0.0}


# ---------------------------------------------------------------- the PDF's strokes

def _matrix(obj):
    m = raw.FS_MATRIX()
    if not raw.FPDFPageObj_GetMatrix(obj, ctypes.byref(m)):
        return (1, 0, 0, 1, 0, 0)
    return (m.a, m.b, m.c, m.d, m.e, m.f)


def _mul(m1, m2):
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (a1 * a2 + b1 * c2, a1 * b2 + b1 * d2, c1 * a2 + d1 * c2, c1 * b2 + d1 * d2,
            e1 * a2 + f1 * c2 + e2, e1 * b2 + f1 * d2 + f2)


CURVE_STEPS = 4         # a filled glyph's curve is followed at this many points (a stroke font's are its own polylines)


def _curve(p0, c1, c2, p3, steps: int = CURVE_STEPS) -> list:
    """A cubic Bezier's points after its start, steps of them, its end the last."""
    out = []
    for k in range(1, steps + 1):
        t = k / steps
        u = 1 - t
        out.append((u * u * u * p0[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t * t * t * p3[0],
                    u * u * u * p0[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t * t * t * p3[1]))
    return out


def path_lines(obj, m: tuple, curves: bool = False) -> list:
    """A path object's polylines in page space (m: its matrix to the page): each subpath's points, a closed subpath
    ending where it began; a curve as its control points, or (curves) followed along it (_curve)."""
    lines, cur, ctrl = [], [], []
    a, b, c, d, e, f = m
    x, y = ctypes.c_float(), ctypes.c_float()
    for s in range(raw.FPDFPath_CountSegments(obj)):
        seg = raw.FPDFPath_GetPathSegment(obj, s)
        raw.FPDFPathSegment_GetPoint(seg, ctypes.byref(x), ctypes.byref(y))
        pt = (a * x.value + c * y.value + e, b * x.value + d * y.value + f)
        kind = raw.FPDFPathSegment_GetType(seg)
        if kind == raw.FPDF_SEGMENT_MOVETO:
            if len(cur) > 1:
                lines.append(cur)
            cur, ctrl = [pt], []
        elif curves and kind == raw.FPDF_SEGMENT_BEZIERTO and cur:
            ctrl.append(pt)
            if len(ctrl) == 3:
                cur += _curve(cur[-1], *ctrl)
                ctrl = []
        else:
            cur.append(pt)
        if raw.FPDFPathSegment_GetClose(seg) and cur:
            cur.append(cur[0])
    if len(cur) > 1:
        lines.append(cur)
    return lines


def stroked_objects(page, filled: bool = False) -> list:
    """Every stroked, unfilled path object on the page in content order (form objects entered), or with filled every
    filled one: (object, its matrix to the page, its box on the page as PDFium bounds it, a stroke's width
    included)."""
    out = []
    fill, stroke = ctypes.c_int(), ctypes.c_int()
    l, b, r, t = ctypes.c_float(), ctypes.c_float(), ctypes.c_float(), ctypes.c_float()

    def walk(count, get, parent):
        for i in range(count):
            o = get(i)
            kind = raw.FPDFPageObj_GetType(o)
            if kind == raw.FPDF_PAGEOBJ_FORM:
                walk(raw.FPDFFormObj_CountObjects(o), lambda k, o=o: raw.FPDFFormObj_GetObject(o, k), _mul(_matrix(o), parent))
            elif kind == raw.FPDF_PAGEOBJ_PATH:
                raw.FPDFPath_GetDrawMode(o, ctypes.byref(fill), ctypes.byref(stroke))
                if (not fill.value) if filled else (fill.value or not stroke.value):
                    continue
                raw.FPDFPageObj_GetBounds(o, ctypes.byref(l), ctypes.byref(b), ctypes.byref(r), ctypes.byref(t))
                pa, pb, pc, pd, pe, pf = parent
                xs = [pa * u + pc * v + pe for u, v in ((l.value, b.value), (r.value, t.value), (l.value, t.value), (r.value, b.value))]
                ys = [pb * u + pd * v + pf for u, v in ((l.value, b.value), (r.value, t.value), (l.value, t.value), (r.value, b.value))]
                out.append((o, _mul(_matrix(o), parent), (min(xs), min(ys), max(xs), max(ys))))

    walk(raw.FPDFPage_CountObjects(page.raw), lambda k: raw.FPDFPage_GetObject(page.raw, k), (1, 0, 0, 1, 0, 0))
    return out


def stroked_paths(page):
    """Every stroked, unfilled path on the page in content order (form objects entered), each a list of polylines in
    page space (PDF user space, y up)."""
    return [lines for lines in (path_lines(o, m) for o, m, _ in stroked_objects(page)) if lines]


def bbox(lines):
    xs = [x for line in lines for x, _ in line]
    ys = [y for line in lines for _, y in line]
    return (min(xs), min(ys), max(xs), max(ys))


def line_box(line) -> tuple:
    """One stroke's (polyline's) box."""
    us = [u for u, _ in line]
    vs = [v for _, v in line]
    return (min(us), min(vs), max(us), max(vs))


def _band(boxes: list):
    """(foot, head) of a string's lettering from its strokes' boxes in its reading frame: the commonest foot and head
    of its upright strokes (those at least half as tall as the tallest), or None."""
    tall = max((b[3] - b[1] for b in boxes), default=0.0)
    if tall <= 0:
        return None
    up = [b for b in boxes if b[3] - b[1] >= 0.5 * tall]
    feet = [round(b[1], 1) for b in up]
    heads = [round(b[3], 1) for b in up]
    return max(set(feet), key=feet.count), max(set(heads), key=heads.count)


def grid_step(points: list) -> float:
    """The step of the grid a drawing's coordinates stand on (AutoCAD plots on one: 0.24 pt at 300 dpi), from a run's
    points, along and across, each its own: the least gap between two of the coordinates, or a half or a third of it,
    where nearly every gap is a whole number of it (pn016 plots its lines' heights on 0.12 pt, gaps of 0.24 and 0.36,
    and their lengths on none), the two steps' mean, an axis on no grid counting none; 0.0 where neither stands on
    one. Coordinates within GRID_NOISE of one another are one (a page's matrix leaves a grid's points a thousandth of
    a point apart)."""
    steps = []
    for axis in (0, 1):
        groups: list = []
        for v in sorted(p[axis] for p in points):
            if groups and v - groups[-1][-1] <= GRID_NOISE:
                groups[-1].append(v)
            else:
                groups.append([v])
        means = [sum(g) / len(g) for g in groups]
        gaps = [b - a for a, b in zip(means, means[1:])]
        if len(gaps) < 8:
            continue
        for k in (1, 2, 3):
            q = min(gaps) / k
            if sum(1 for g in gaps if abs(g / q - round(g / q)) < 0.15) >= 0.9 * len(gaps):
                steps.append(q)
                break
        else:
            steps.append(0.0)   # coordinates along this axis stand on no grid: nothing moved them
    return sum(steps) / len(steps) if steps else 0.0


GRID_NOISE = 0.02   # pt: coordinates this close stand at one point of a drawing's grid (grid_step)


def glyph_groups(lines: list) -> tuple:
    """A string's strokes (polylines in its reading frame: along the line, then up) as glyphs, with the string's
    baseline and height: (groups [{"lines", "box", "members"}] left to right, base, h), or ([], 0, 0).

    AutoCAD plots an SHX string as strokes and packs them into path objects as it goes, a path's strokes running on
    from one letter into the next (one object holding an A's crossbar and an H's three strokes), so glyphs are made
    from strokes, never from path objects. An underline or overline (%%u, %%o) is a straight stroke along the line
    below the lettering's foot or above its head, as long as a letter is wide or longer: set aside. The other strokes
    are taken left to right by their middles; a stroke joins the glyph before it when they overlap along the line by
    more than 0.3 of the narrower one's width, or, where either is as thin as a stroke (an H's or a T's upright,
    zero wide), when it lies within the glyph or touches it; two bare uprights within STEM of each other are one stem
    a bold font draws by its outline."""
    boxes = [line_box(line) for line in lines]
    band = _band(boxes)
    if band is None:
        return [], 0.0, 0.0
    foot, head = band
    tall = head - foot
    if tall <= 0:
        return [], 0.0, 0.0
    tol = 0.05 * tall

    def rule(i):
        line = lines[i]
        if len(line) != 2:
            return False
        (u0, v0), (u1, v1) = line
        du, dv = abs(u1 - u0), abs(v1 - v0)
        return du >= 0.8 * tall and dv <= 0.05 * du and (max(v0, v1) < foot - tol or min(v0, v1) > head + tol)

    groups: list = []
    for i in sorted((i for i in range(len(lines)) if not rule(i)), key=lambda i: (boxes[i][0] + boxes[i][2]) / 2):
        a0, b0, a1, b1 = boxes[i]
        if groups:
            g = groups[-1]
            g0, _, g1, _ = g["box"]
            overlap = min(g1, a1) - max(g0, a0)
            thin = min(a1 - a0, g1 - g0) <= 2 * tol
            # Two bare uprights a stroke's width apart are one stem drawn by its outline (a bold font's E).
            both = max(a1 - a0, g1 - g0) <= 2 * tol
            if (overlap >= -STEM * tall if both else overlap >= -tol) if thin else (overlap > 0.3 * min(a1 - a0, g1 - g0)):
                g["lines"].append(lines[i])
                g["members"].append(i)
                gb = g["box"]
                g["box"] = (min(gb[0], a0), min(gb[1], b0), max(gb[2], a1), max(gb[3], b1))
                continue
        groups.append({"lines": [lines[i]], "box": boxes[i], "members": [i]})
    if not groups:
        return [], 0.0, 0.0
    # The lettering's band, the commonest foot and head: a bracket or a parenthesis (narrow, and taller than the
    # letters) reaches past it and has no say, and of feet or heads as common the letters' (the higher foot, the lower
    # head) wins: "(F-1)" is as many parentheses as letters.
    wide = sorted(g["box"][3] - g["box"][1] for g in groups if g["box"][2] - g["box"][0] > 0.45 * (g["box"][3] - g["box"][1]))
    usual = wide[len(wide) // 2] if wide else None
    core = [g for g in groups if usual is None or not (g["box"][2] - g["box"][0] <= 0.45 * (g["box"][3] - g["box"][1])
                                                       and g["box"][3] - g["box"][1] > 1.1 * usual)] or groups
    feet = [round(g["box"][1], 1) for g in core]
    tops = [round(g["box"][3], 1) for g in core]
    base = max(sorted(set(feet), reverse=True), key=feet.count)
    return groups, base, max(sorted(set(tops)), key=tops.count) - base


def piece_polygon(rings: list):
    """A filled path's shape (shapely): its subpaths filled even-odd, as a glyph's outline fills its counters; None
    where it encloses nothing."""
    from shapely.geometry import Polygon

    shape = None
    for ring in rings:
        if len(ring) < 3:
            continue
        poly = Polygon(ring)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.is_empty or poly.area <= 0:
            continue
        shape = poly if shape is None else shape.symmetric_difference(poly)
    return shape


def topology(shape, size: float) -> tuple:
    """A filled glyph's pieces and holes (an i is two pieces, a B one piece with two holes): what a font's design
    keeps whatever its weight or style, where outlines alone are near (an S and a B, a 5 and a 6). Specks and pinholes
    under OUTLINE_SPECK of size across are not counted."""
    pieces = holes = 0
    least = (OUTLINE_SPECK * size) ** 2
    for poly in (getattr(shape, "geoms", None) or [shape]):
        if poly.geom_type != "Polygon" or poly.is_empty or poly.area < least:
            continue
        pieces += 1
        holes += sum(1 for r in poly.interiors if abs(_ring_area(r.coords)) >= least)
    return pieces, holes


def _ring_area(coords) -> float:
    pts = list(coords)
    return 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))


def outline_groups(units: list) -> tuple:
    """A string's filled pieces (each a filled path's subpaths, in the string's reading frame) as glyphs, with the
    string's baseline and height: (groups [{"lines": the glyph's outline rings, "topo": its topology(), "box",
    "members"}] left to right, base, h), or ([], 0, 0). A glyph turned to shapes can come in pieces (a printer's or a plotter's decomposition: an O in
    two halves, a W in four bands); pieces that touch are one glyph, and their union, its seams closed (OUTLINE_SEAM
    of the height), is its outline."""
    from shapely.ops import unary_union

    shapes = [piece_polygon(u) for u in units]
    idx = [i for i, sh in enumerate(shapes) if sh is not None and not sh.is_empty]
    if not idx:
        return [], 0.0, 0.0
    boxes = {i: shapes[i].bounds for i in idx}
    band = _band([boxes[i] for i in idx])
    if band is None:
        return [], 0.0, 0.0
    foot, head = band
    tall = head - foot
    if tall <= 0:
        return [], 0.0, 0.0
    # Pieces that touch (within a seam) are one glyph: a decomposed glyph's pieces share their edges, and a kerned
    # neighbour (a T's bar over an A) only overhangs. A glyph of separate parts (an i's dot, a colon) is several,
    # which the reader joins as it joins a stroke font's.
    seam = OUTLINE_SEAM * tall
    grown = {i: shapes[i].buffer(seam, join_style=2) for i in idx}
    parent = {i: i for i in idx}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a in range(len(idx)):
        i = idx[a]
        bi = grown[i].bounds
        for j in idx[a + 1:]:
            bj = grown[j].bounds
            if bj[0] > bi[2] or bj[2] < bi[0] or bj[1] > bi[3] or bj[3] < bi[1]:
                continue
            if find(i) != find(j) and grown[i].intersects(grown[j]):
                parent[find(i)] = find(j)
    comps: dict = {}
    for i in idx:
        comps.setdefault(find(i), []).append(i)
    groups = []
    for members in comps.values():
        bs = [boxes[i] for i in members]
        groups.append({"members": sorted(members), "box": (min(b[0] for b in bs), min(b[1] for b in bs),
                                                         max(b[2] for b in bs), max(b[3] for b in bs))})
    least = (OUTLINE_SPECK * tall) ** 2
    made = []
    for g in groups:
        u = unary_union([grown[i] for i in g["members"]]).buffer(-seam, join_style=2)
        polys = [poly for poly in (getattr(u, "geoms", None) or [u]) if poly.geom_type == "Polygon" and not poly.is_empty]
        # Pieces that only came near (a kerned R's leg under an A) stand apart again once the seam is taken back: each
        # is a glyph of its own. A decomposed glyph's pieces, which share their edges, stay one.
        parts = [poly for poly in polys if poly.area >= least]
        if len(parts) > 1 and len(g["members"]) > 1:
            for poly in parts:
                members = [i for i in g["members"] if shapes[i].intersects(poly)]
                if members:
                    made.append({"members": members, "box": poly.bounds, "shape": poly})
            continue
        made.append({**g, "shape": u})
    def outlined(g, u):
        rings = []
        for poly in (getattr(u, "geoms", None) or [u]):
            if poly.geom_type != "Polygon" or poly.is_empty:
                continue
            rings.append(list(poly.exterior.coords))
            rings += [list(r.coords) for r in poly.interiors]
        g["lines"] = rings
        g["topo"] = topology(u, tall)
        return g

    groups = [outlined(g, g.pop("shape")) for g in sorted(made, key=lambda g: (g["box"][0] + g["box"][2]) / 2)]
    groups = [g for g in groups if g["lines"]]
    if not groups:
        return [], 0.0, 0.0
    # Letters whose outlines touch are one shape that no template reads. In SET32-01's serif title FOUNDATION, the U's
    # serif overlaps the N's by 0.2pt. A shape of several pieces wider than any one character carries its pieces'
    # left/right partitions, for the reader to try where the whole reads as nothing (Reader.reading).
    for g in groups:
        if len(g["members"]) < 2 or g["box"][2] - g["box"][0] <= OUTLINE_WIDE * tall:
            continue
        order = sorted(g["members"], key=lambda i: (boxes[i][0] + boxes[i][2]) / 2)
        splits = []
        for k in range(1, len(order)):
            halves = []
            for members in (order[:k], order[k:]):
                u = unary_union([grown[i] for i in members]).buffer(-seam, join_style=2)
                if u.is_empty:
                    break
                halves.append(outlined({"members": sorted(members), "box": u.bounds}, u))
            if len(halves) == 2 and all(h["lines"] for h in halves):
                splits.append(tuple(halves))
        if splits:
            g["splits"] = splits
    # A TrueType glyph's foot and head are its own: an O's overshoot passes an H's flat head. The baseline and the
    # height are the medians of the tall glyphs' feet and heads (a dash's or a comma's are not the lettering's).
    tallest = max(g["box"][3] - g["box"][1] for g in groups)
    tall_groups = [g for g in groups if g["box"][3] - g["box"][1] >= 0.6 * tallest]
    base = statistics.median(g["box"][1] for g in tall_groups)
    return groups, base, statistics.median(g["box"][3] for g in tall_groups) - base


NARROW = 0.82          # Helvetica Narrow is Helvetica set at this share of its width (as PostScript defines it)


def font_outline_templates(fonts=(b"Helvetica", b"Helvetica-Bold", b"Times-Roman", b"Times-Bold"), chars: str = OUTLINE_CHARS,
                           narrow=(b"Helvetica", b"Helvetica-Bold")) -> list:
    """Glyph templates for lettering turned to filled shapes: the outlines of PDFium's own standard fonts (a sans and a
    serif, each in its regular and bold weights), each glyph's contours in units of the font's cap height from its
    left edge and baseline, as outline_groups sets a drawing's glyphs, with its topology and its side bearings ("lb",
    "rb": the room the font leaves either side of it); the narrow fonts' too (Helvetica Narrow, a drawing's condensed
    title-block lettering: the font at NARROW of its width). Made when asked; nothing of a font is stored."""
    try: import pdfium_guard  # noqa: F401,E401  PDFium is not thread-safe: one lock per process (pdfium_guard.py)
    except ImportError: from backend import pdfium_guard  # noqa: F401
    import pypdfium2 as pdfium

    with pdfium.PdfDocument.new() as doc:
        out = []
        px, py = ctypes.c_float(), ctypes.c_float()
        for name in fonts:
            font = raw.FPDFText_LoadStandardFont(doc.raw, name)
            if not font:
                continue

            try:
                def contours(ch, *, font=font):
                    gp = raw.FPDFFont_GetGlyphPath(font, ord(ch), 100.0)
                    n = raw.FPDFGlyphPath_CountGlyphSegments(gp) if gp else 0
                    lines, cur, ctrl = [], [], []
                    for k in range(n):
                        seg = raw.FPDFGlyphPath_GetGlyphPathSegment(gp, k)
                        raw.FPDFPathSegment_GetPoint(seg, px, py)
                        pt = (px.value * 100.0, py.value * 100.0)
                        kind = raw.FPDFPathSegment_GetType(seg)
                        if kind == raw.FPDF_SEGMENT_MOVETO:
                            if len(cur) > 1:
                                lines.append(cur)
                            cur, ctrl = [pt], []
                        elif kind == raw.FPDF_SEGMENT_BEZIERTO and cur:
                            ctrl.append(pt)
                            if len(ctrl) == 3:
                                cur += _curve(cur[-1], *ctrl)
                                ctrl = []
                        else:
                            cur.append(pt)
                        if raw.FPDFPathSegment_GetClose(seg) and cur:
                            cur.append(cur[0])
                    if len(cur) > 1:
                        lines.append(cur)
                    return lines

                h_lines = contours("H")
                if not h_lines:
                    continue
                cap = max(y for line in h_lines for _, y in line) - min(y for line in h_lines for _, y in line)
                for ch in chars:
                    lines = contours(ch)
                    if not lines:
                        continue
                    shape = piece_polygon(lines)
                    if shape is None:
                        continue
                    rings = []
                    for poly in (getattr(shape, "geoms", None) or [shape]):
                        if poly.geom_type == "Polygon":
                            rings.append(list(poly.exterior.coords))
                            rings += [list(r.coords) for r in poly.interiors]
                    x0 = min(x for ring in rings for x, _ in ring)
                    x1 = max(x for ring in rings for x, _ in ring)
                    advance = ctypes.c_float()
                    raw.FPDFFont_GetGlyphWidth(font, ord(ch), 100.0, ctypes.byref(advance))
                    # A slash narrowed stands as steep as an italic I: a narrow font's slash is read by the font's own.
                    for squeeze in ((1.0, NARROW) if name in narrow and ch != "/" else (1.0,)):
                        out.append({"ch": ch, "strokes": [[v for x, y in ring for v in (squeeze * (x - x0) / cap, y / cap)] for ring in rings],
                                    "topo": topology(shape, cap), "lb": round(squeeze * x0 / cap, 3),
                                    "rb": round(squeeze * (advance.value - x1) / cap, 3)})
            finally:
                raw.FPDFFont_Close(font)
    return out


def annotation_text(a, key):
    n = raw.FPDFAnnot_GetStringValue(a, key.encode(), None, 0)
    if n <= 2:
        return ""
    buf = ctypes.create_string_buffer(n)
    raw.FPDFAnnot_GetStringValue(a, key.encode(), ctypes.cast(buf, ctypes.POINTER(raw.FPDF_WCHAR)), n)
    return buf.raw.decode("utf-16-le", "ignore").rstrip("\x00")


# ---------------------------------------------------------------- harvest

def harvest(pdf_path: str, name: str) -> tuple[list, dict]:
    """Labelled glyphs under one document's SHX comments: [{doc, ch, text, strokes}], and how many strings did what."""
    doc = pdfium.PdfDocument(pdf_path)
    stats = collections.Counter()
    out = []
    for i in range(len(doc)):
        page = doc[i]
        comments = []
        for j in range(raw.FPDFPage_GetAnnotCount(page.raw)):
            a = raw.FPDFPage_GetAnnot(page.raw, j)
            if annotation_text(a, "T") == SHX_TITLE:
                r = raw.FS_RECTF()
                raw.FPDFAnnot_GetRect(a, ctypes.byref(r))
                comments.append((annotation_text(a, "Contents"), (min(r.left, r.right), min(r.bottom, r.top),
                                                                  max(r.left, r.right), max(r.bottom, r.top))))
            raw.FPDFPage_CloseAnnot(a)
        if not comments:
            continue
        strokes = [line for path in stroked_paths(page) for line in path]
        boxes = [line_box(line) for line in strokes]
        by_x = sorted(range(len(boxes)), key=lambda k: boxes[k][0] + boxes[k][2])
        mids = [boxes[k][0] + boxes[k][2] for k in by_x]
        for text, (x0, y0, x1, y1) in comments:
            stats["comments"] += 1
            chars = [c for c in text if not c.isspace()]
            if "\n" in text.strip() or "\r" in text.strip() or len(chars) < 2:
                stats["several lines, or one character"] += 1
                continue
            pad = 0.15 * min(x1 - x0, y1 - y0)
            span = by_x[bisect.bisect_left(mids, 2 * (x0 - pad)):bisect.bisect_right(mids, 2 * (x1 + pad))]
            inside = sorted(k for k in span if y0 - pad <= (boxes[k][1] + boxes[k][3]) / 2 <= y1 + pad
                            and (boxes[k][2] - boxes[k][0]) <= (x1 - x0) + pad and (boxes[k][3] - boxes[k][1]) <= (y1 - y0) + pad)
            if not inside:
                stats["no strokes"] += 1
                continue
            if y1 - y0 > x1 - x0:
                cy = [(boxes[k][1] + boxes[k][3]) / 2 for k in inside]
                frame = (lambda x, y: (y, -x)) if cy[0] <= cy[-1] else (lambda x, y: (-y, x))
            else:
                frame = lambda x, y: (x, y)  # noqa: E731
            glyphs, base, h = glyph_groups([[frame(x, y) for x, y in strokes[k]] for k in inside])
            if len(glyphs) != len(chars):
                stats["glyphs and characters differ"] += 1
                continue
            if h <= 0.5:
                continue
            stats["strings paired"] += 1
            for ch, g in zip(chars, glyphs):
                gx = g["box"][0]
                out.append({"doc": name, "ch": ch, "text": text,
                            "strokes": [[round(v, 4) for x, y in line for v in ((x - gx) / h, (y - base) / h)]
                                        for line in g["lines"]]})
    return out, dict(stats)


# ---------------------------------------------------------------- templates

def build(samples: list) -> list:
    """Templates from labelled glyph samples (see the module's TEMPLATES)."""
    gl = []
    for s in samples:
        g = glyph(s["strokes"])
        if len(g["geo"][0]):
            gl.append({**g, "ch": s["ch"], "doc": s["doc"], "text": s["text"], "strokes": s["strokes"]})
    by = collections.defaultdict(list)
    for g in gl:
        by[g["ch"]].append(g)
    kept = []
    for ch, gs in by.items():
        mw = statistics.median(g["w"] for g in gs)
        mh = statistics.median(g["top"] - g["bot"] for g in gs)
        kept += [g for g in gs if abs(g["w"] - mw) <= max(0.08, 0.3 * mw) and abs((g["top"] - g["bot"]) - mh) <= max(0.08, 0.2 * mh)]
    per_char = collections.defaultdict(lambda: collections.defaultdict(list))
    for g in kept:
        per_char[g["ch"]][g["doc"]].append(g)
    temps = []
    for ch, docs in per_char.items():
        pool, lists = [], [v[:80] for v in docs.values()]
        for k in range(80):
            for v in lists:
                if k < len(v):
                    pool.append(v[k])
        meds = []
        for g in pool[:2000]:
            for m in meds:
                if abs(m["w"] - g["w"]) < 0.1 and chamfer(m["geo"], g["geo"]) < CLUSTER:
                    m["n"] += 1
                    m["texts"].add(g["text"])
                    m["docs"].add(g["doc"])
                    break
            else:
                meds.append({**g, "n": 1, "texts": {g["text"]}, "docs": {g["doc"]}})
        temps += [m for m in meds if m["n"] >= 3 and len(m["texts"]) >= 2 and (len(m["docs"]) >= 2 or m["n"] >= 6)]
    main = {}
    for t in temps:
        if t["n"] > main.get(t["ch"], {"n": 0})["n"]:
            main[t["ch"]] = t
    temps = [t for t in temps if t["n"] >= 10 or t is main[t["ch"]] or chamfer(t["geo"], main[t["ch"]]["geo"]) <= 0.15]
    out = []
    for t in temps:
        if any(o["ch"] != t["ch"] and o["n"] > 2 * t["n"] and abs(o["w"] - t["w"]) < 0.1 and chamfer(o["geo"], t["geo"]) < 0.02
               for o in temps):
            continue
        out.append({"ch": t["ch"], "n": t["n"], "docs": len(t["docs"]), "strokes": t["strokes"]})
    out.sort(key=lambda t: (t["ch"], -t["n"]))
    return out


CONFUSABLE = {"O": "0", "0": "O", "I": "1", "1": "I"}
DOMINANT = 3           # a spelling printed by this many times the documents of another it could be read as wins


def _variants(word: str) -> list:
    """The spellings a word could be read as where a font draws O and 0, or I and 1, alike (the word itself left
    out): each confusable character either way."""
    at = [i for i, c in enumerate(word) if c in CONFUSABLE]
    out = []
    for bits in range(1, 1 << min(len(at), 8)):
        chars = list(word)
        for n, i in enumerate(at[:8]):
            if (bits >> n) & 1:
                chars[i] = CONFUSABLE[chars[i]]
        out.append("".join(chars))
    return out


def vocabulary(documents: list, min_documents: int = 2, min_mixed_documents: int = 3) -> tuple:
    """Words of three letters or more the documents' own text prints, upper-cased, each kept when at least
    min_documents documents print it, and words of letters and digits together (CO2, 1ST) kept when min_mixed_documents
    do: the drawings' vocabulary, for the reader to tell an O or an I (a letter) from a 0 or a 1. A word is left out
    where another spelling it could be read as (an O for a 0, an I for a 1; a number or a word of two letters among
    them, which the vocabulary does not hold) is printed by DOMINANT times as many documents: C02 (a slip for CO2), 1O
    (for 10) and 0F (for OF) teach the reader nothing but its own mistakes. Returns (the vocabulary, the words of two
    letters min_documents print, kept apart: the reader takes them as a spelling a word could have, FO beside F0, and
    never as a reason to read a letter; and each vocabulary word's count of documents, for the reader to tell the
    word a glyph it learns most likely spells: WATER, not CATER)."""
    import re

    counts: dict = {}
    alphabetic: set = set()
    for path in documents:
        try:
            doc = pdfium.PdfDocument(path)
        except Exception:
            continue
        words: set = set()
        terms: set = set()
        numbers: set = set()
        short: set = set()
        try:
            for i in range(len(doc)):
                page = doc[i]
                try:
                    tp = page.get_textpage()
                    try:
                        text = tp.get_text_range()
                        words.update(w.upper() for w in re.findall(r"[A-Za-z]{3,}", text))
                        terms.update(w.upper() for w in re.findall(r"\b(?=[A-Za-z]*\d)(?=\d*[A-Za-z])[A-Za-z0-9]{2,6}\b", text))
                        numbers.update(re.findall(r"\b\d{1,6}\b", text))
                        short.update(w.upper() for w in re.findall(r"\b[A-Za-z]{2}\b", text))
                    finally:
                        tp.close()
                finally:
                    page.close()
        finally:
            doc.close()
        alphabetic |= words
        for w in words | terms | numbers | short:
            counts[w] = counts.get(w, 0) + 1
    out, short = [], []
    for w, n in counts.items():
        two = len(w) < 3 and w.isalpha()
        if w.isdigit() or n < (min_documents if w in alphabetic or two else min_mixed_documents):
            continue
        if any(counts.get(v, 0) >= DOMINANT * n for v in _variants(w)):
            continue
        (short if two else out).append(w)
    return sorted(out), sorted(short), {w: counts[w] for w in out}


def _documents(path: str) -> list:
    out = []
    for line in Path(path).read_text().splitlines():
        if line.strip():
            file, name = line.split("\t")[:2]
            out.append((file, name))
    return out


def main() -> int:
    """inkglyphs.py --glyphs <documents.tsv> --vocabulary <documents.tsv> --out ink_glyphs.json [--vocabulary-only]
    (each line: <pdf path>\\t<name>; OPEN documents only, the caller checks the wall). --vocabulary-only keeps the
    templates --out already holds and builds the vocabulary again."""
    args = sys.argv[1:]
    out_path = args[args.index("--out") + 1]
    samples, sources = [], []
    if "--vocabulary-only" in args:
        # The templates as the last build left them (the harvest is the slow part, and gives the same glyphs again).
        kept = json.loads(Path(out_path).read_text())
        temps, sources = kept["templates"], kept["sources"]
        samples = [None] * sum(s.get("glyphs", 0) for s in sources)
    else:
        for path, name in _documents(args[args.index("--glyphs") + 1]):
            got, stats = harvest(path, name)
            samples += got
            sources.append({"document": name, "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
                            "glyphs": len(got), **stats})
            print(f"{name}: {len(got)} glyphs {json.dumps(stats)}", file=sys.stderr, flush=True)
        temps = build(samples)
    vocab_docs = _documents(args[args.index("--vocabulary") + 1])
    words, short, word_counts = vocabulary([p for p, _ in vocab_docs])
    Path(out_path).write_text(json.dumps({
        "schema": "opentakeoff.ink_glyphs.v1",
        "about": "Stroke-glyph templates for lettering drawn as linework (SHX fonts), learned from the AutoCAD SHX "
                 "Text comments of open corpus documents, and the words two or more open documents print "
                 "(bakeoff/inkglyphs.py, mcp/scripts/ink-glyphs-build.mjs). Each glyph's strokes are in units of its "
                 "string's height, from the glyph's left edge and the string's baseline.",
        "sources": sources,
        "vocabulary_documents": len(vocab_docs),
        "templates": temps,
        "vocabulary": words,
        "short_words": short,
        "word_counts": [word_counts[w] for w in words],
    }, separators=(",", ":")))
    print(f"{len(temps)} templates from {len(samples)} glyphs of {len(sources)} documents; {len(words)} words from "
          f"{len(vocab_docs)} documents", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
