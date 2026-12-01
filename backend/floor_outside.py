"""Floor stops at the inside face of the building's exterior walls.

Live 2026-10-19, owner: "dont count grey band outside". The floor model's outline of an open area sometimes runs on the
OUTSIDE face of an exterior wall or storefront (Office A801: the lobby's west storefront and south wall, the wall body
counted as floor, plus a wedge hanging past the south wall by the ITM), and the edge straightening (floor_edges) keeps an
edge on whatever face it was already on.

Per room outline, after the straightening:

  0. a band of the outline narrower than BAND_FT and at least BAND_MIN_LEN_FT long is a wall's body, not floor: an open
     area's outline wraps the walls around the rooms it merged with or ran past (Office A801: 74 SF of exterior wall,
     office fronts and storefront in the lobby; none of it in the owner's key). A doorway seal strip is shorter;
  1. every edge is read at STEP_FT with glazing.Reader.what, the same probe derive-base uses to keep base off the outside
     of the building: 'outside' = the edge rides the far face of a wall, both faces on the room's side, nothing past it.
     For floor that is not enough: a partition with a room nobody has taken off behind it reads the same (Office AE-102,
     Print 200.17.2 against Management Analyst 200.18), so a sample only counts when no wall-weight line stands within
     BEYOND_FT past the wall either;
  2. a stretch of at least MIN_STRETCH_FT that reads 'outside' is cut back to that wall's inside face (the innermost
     parallel line within glazing.FAR_FACE_IN_FT), and everything of the room past the wall along the wall's drawn length
     goes with it (the wedge);
  3. the room keeps its largest piece. A room is only changed when it stays one valid polygon that loses no more than
     MAX_CUT_FRAC of its area; otherwise it stays as drawn.

Deterministic, no model call. Feet on the sheet (page points x ft_per_pt) unless named _norm.

    pull_in_sheet_rows(source_dir, sheet_id, rows, ft_per_pt) -> report (rows changed in place)
"""
from __future__ import annotations

import math

STEP_FT = 0.5             # sample spacing along an edge
MIN_EDGE_FT = 1.0         # shorter edges are corners and jogs, read through their neighbours
MIN_STRETCH_FT = 1.5      # an 'outside' reading shorter than this is a corner or a jamb, not a wall the outline rode
OUTSIDE_SHARE = 0.6       # the share of a stretch's samples that must read 'outside'
WALL_GAP_FT = 6.0         # the wall's own line runs on across gaps this short (an exterior door) for the wedge cut
OUT_REACH_FT = 40.0       # how far past the wall the cut reaches
MIN_PIECE_SF = 1.0        # a scrap left over after the cut
MAX_CUT_FRAC = 0.25       # a cut that would take more of the room than this is not a wall band: the room stays as drawn
BEYOND_FT = (1.5, 15.0)   # past the wall, no wall-weight line this far out: outside the building, not a room nobody took off
BEYOND_MIN_FT = 2.0       # shorter heavy marks past the wall (a column, a bollard, a tag) are not a wall
HEAVY_FRAC = 0.6          # a wall-weight line: at least this share of the sheet's wall stroke
BAND_FT = 1.2             # a part of an outline narrower than this is a wall body (opening at BAND_FT / 2, square corners)
BAND_MIN_LEN_FT = 4.0     # ...when it runs at least this long; shorter is a doorway's seal strip or a jamb
FACE_SUPPORT = 0.6        # the inside face is a line this share of a stretch's samples cross...
FACE_TOL_FT = 0.06        # ...at one depth, to this tolerance (an edge not parallel to the wall finds none and is left)


def _edge_samples(a, b):
    L = math.dist(a, b)
    n = max(1, int(L / STEP_FT))
    return [(a[0] + (b[0] - a[0]) * (k + 0.5) / n, a[1] + (b[1] - a[1]) * (k + 0.5) / n, (k + 0.5) / n) for k in range(n)]


def _stretches(marks):
    """Runs of consecutive samples [(i0, i1)] where most read 'outside' (a lone 'wall' reading inside a long outside run, a
    mullion or a tag leader, does not break it)."""
    out, i, n = [], 0, len(marks)
    while i < n:
        if marks[i][0] != "outside":
            i += 1
            continue
        j, last = i, i
        while j + 1 < n and (marks[j + 1][0] == "outside" or (j + 2 < n and marks[j + 2][0] == "outside")):
            j += 1
            if marks[j][0] == "outside":
                last = j
        seg = marks[i:last + 1]
        if sum(1 for m in seg if m[0] == "outside") >= OUTSIDE_SHARE * len(seg):
            out.append((i, last))
        i = last + 1
    return out


def _inside_face(per_sample):
    """The wall's inside face for a stretch: the deepest line (offset into the room) that at least FACE_SUPPORT of the
    samples cross within FACE_TOL_FT. Lines that only some samples cross are furniture, tags and finish lines (Office
    A801's lobby west storefront: 0.33 / 0.42 / 0.72 ft, the last at only a few samples). None when no line qualifies."""
    if not per_sample:
        return None
    for c in sorted({round(d, 2) for ds in per_sample for d in ds}, reverse=True):
        if sum(1 for ds in per_sample if any(abs(d - c) <= FACE_TOL_FT for d in ds)) >= FACE_SUPPORT * len(per_sample):
            return c
    return None


def _wall_span(strokes, a, b, t0, t1):
    """The edge's parameter span [t0, t1] widened to the drawn length of the line it rides (gaps up to WALL_GAP_FT bridged),
    for an axis edge; unchanged otherwise."""
    import floor_edges
    orient, off = floor_edges._orient(a, b)
    if strokes is None or off > floor_edges.STRAIGHT_DEG:
        return t0, t1
    ax = 0 if orient == "H" else 1
    c = (a[1 - ax] + b[1 - ax]) / 2
    L = b[ax] - a[ax]
    if abs(L) < 1e-9:
        return t0, t1
    lo, hi = sorted((a[ax] + t0 * L, a[ax] + t1 * L))
    pieces = sorted((x0, x1) for cc, x0, x1 in strokes.near(orient, c, 0.08))
    merged = []
    for x0, x1 in pieces:
        if merged and x0 <= merged[-1][1] + WALL_GAP_FT:
            merged[-1][1] = max(merged[-1][1], x1)
        else:
            merged.append([x0, x1])
    for x0, x1 in merged:
        if x0 <= lo + STEP_FT and x1 >= hi - STEP_FT:
            lo, hi = min(lo, x0), max(hi, x1)
            break
    u0, u1 = (lo - a[ax]) / L, (hi - a[ax]) / L
    return min(u0, u1), max(u0, u1)


class Beyond:
    """The sheet's wall-weight lines, page-wide, for asking what stands past a wall."""

    def __init__(self, source_dir, sheet_id: str, fx: float, fy: float):
        import numpy as np
        import glazing
        segs, flags, widths, white = glazing._segments(source_dir, sheet_id, (0.0, 0.0, 1.0, 1.0), fx, fy)
        L = np.hypot(segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1]) if len(segs) else np.zeros(0)
        long_w = widths[L >= 3.0]
        wall_w = float(np.percentile(long_w, 75)) if len(long_w) else 0.0
        # wall-weight strokes only: no swing or arc, no clip path, no fill outline (a shaded band outside is no wall)
        keep = ((flags & 7) == 0) & ~white & (L >= BEYOND_MIN_FT) & (widths >= HEAVY_FRAC * wall_w)
        self.segs = segs[keep]

    def clear(self, p, n_out) -> bool:
        """Nothing wall-weight crosses the probe BEYOND_FT out from p along n_out."""
        import numpy as np
        if not len(self.segs):
            return True
        a = np.asarray(p) + BEYOND_FT[0] * np.asarray(n_out)
        pv = np.asarray(n_out) * (BEYOND_FT[1] - BEYOND_FT[0])
        P, D = self.segs[:, :2], self.segs[:, 2:] - self.segs[:, :2]
        den = pv[0] * D[:, 1] - pv[1] * D[:, 0]
        diff = P - a
        with np.errstate(divide="ignore", invalid="ignore"):
            s = (diff[:, 0] * D[:, 1] - diff[:, 1] * D[:, 0]) / den
            r = (diff[:, 0] * pv[1] - diff[:, 1] * pv[0]) / den
        return not bool(((np.abs(den) > 1e-12) & (s >= 0) & (s <= 1) & (r >= 0) & (r <= 1)).any())


def drop_wall_bands(poly):
    """(polygon without its wall-body bands, SF dropped)."""
    from shapely.ops import unary_union
    core = poly.buffer(-BAND_FT / 2, join_style=2).buffer(BAND_FT / 2, join_style=2)
    if core.is_empty:
        return poly, 0.0
    bands = []
    for g in getattr(poly.difference(core), "geoms", [poly.difference(core)]):
        if g.geom_type != "Polygon" or g.area < 0.5:
            continue
        c = list(g.minimum_rotated_rectangle.exterior.coords)
        if max(math.dist(c[0], c[1]), math.dist(c[1], c[2])) >= BAND_MIN_LEN_FT:
            bands.append(g)
    if not bands:
        return poly, 0.0
    new = poly.difference(unary_union(bands))
    parts = sorted((g for g in getattr(new, "geoms", [new]) if g.geom_type == "Polygon" and g.area >= MIN_PIECE_SF), key=lambda g: -g.area)
    if not parts or not parts[0].is_valid:
        return poly, 0.0
    return parts[0], poly.area - parts[0].area


def pull_in_polygon(reader, poly, strokes=None, beyond=None):
    """(new polygon, info) or (poly, None) when no edge rides the outside of the building."""
    import numpy as np
    from shapely.geometry import Point, Polygon
    from shapely.ops import unary_union
    import glazing
    if poly.is_empty or not poly.is_valid or poly.geom_type != "Polygon":
        return poly, None
    orig = poly
    poly, band_sf = drop_wall_bands(poly)
    if band_sf > MAX_CUT_FRAC * orig.area:
        poly, band_sf = orig, 0.0
    reader.room = poly
    ring = list(poly.exterior.coords)[:-1]
    cuts, lf = [], 0.0
    for i in range(len(ring)):
        a, b = ring[i], ring[(i + 1) % len(ring)]
        L = math.dist(a, b)
        if L < MIN_EDGE_FT:
            continue
        u = np.array(((b[0] - a[0]) / L, (b[1] - a[1]) / L))
        n_out = np.array((-u[1], u[0]))
        if poly.contains(Point(a[0] + (b[0] - a[0]) / 2 + 0.3 * n_out[0], a[1] + (b[1] - a[1]) / 2 + 0.3 * n_out[1])):
            n_out = -n_out
        marks = []
        for x, y, t in _edge_samples(a, b):
            try:
                kind = reader.what((x, y), u)
            except Exception:   # noqa: BLE001 - an unreadable probe is no evidence
                kind = "wall"
            depth = None
            if kind == "outside":
                inside = reader._parallel_offsets((x, y), u, n_out, -glazing.FAR_FACE_IN_FT, -0.05)
                depth = [-o for o in inside] or None
                if depth is None or (beyond is not None and not beyond.clear((x, y), n_out)):
                    kind = "wall"
            marks.append((kind, t, depth))
        for i0, i1 in _stretches(marks):
            t0, t1 = marks[i0][1] - 0.5 / max(1, len(marks)), marks[i1][1] + 0.5 / max(1, len(marks))
            if (t1 - t0) * L < MIN_STRETCH_FT:
                continue
            depth = _inside_face([m[2] for m in marks[i0:i1 + 1] if m[0] == "outside"])
            if depth is None:
                continue        # no one line runs along the stretch: not parallel to the wall (Set G A130's slanted north wall)
            # an outside stretch that reaches an end of the edge runs on to the end (the corner is on the same wall)
            t0 = 0.0 if t0 * L <= 2 * STEP_FT else t0
            t1 = 1.0 if (1 - t1) * L <= 2 * STEP_FT else t1
            w0, w1 = _wall_span(strokes, a, b, t0, t1)
            p0 = np.array(a) + w0 * (np.array(b) - np.array(a))
            p1 = np.array(a) + w1 * (np.array(b) - np.array(a))
            inner = -depth * n_out
            far = OUT_REACH_FT * n_out
            cuts.append(Polygon([tuple(p0 + inner), tuple(p1 + inner), tuple(p1 + far), tuple(p0 + far)]))
            lf += (t1 - t0) * L
    new = poly
    if cuts:
        cut = poly.difference(unary_union(cuts))
        parts = sorted((g for g in getattr(cut, "geoms", [cut]) if g.geom_type == "Polygon" and g.area >= MIN_PIECE_SF),
                       key=lambda g: -g.area)
        if parts and parts[0].is_valid and poly.area - parts[0].area <= MAX_CUT_FRAC * orig.area - band_sf:
            new = parts[0]
        else:
            lf = 0.0
    lost = orig.area - new.area
    if lost <= 0.05:
        return orig, None
    new = new.simplify(0.02, preserve_topology=True)
    return new, {"sf": round(-lost, 2), "wall_band_sf": round(band_sf, 1), "outside_lf": round(lf, 1)}


def pull_in_rows(rows: list, source_dir, sheet_id: str, ft_per_pt: float, fx: float, fy: float, strokes=None, beyond=None) -> list:
    """Cut floor-model rows (verts_norm / holes_norm, normalized) back to the inside of the building, in place -> report."""
    import glazing
    import floor_edges
    from shapely.geometry import Polygon
    rings = [r.get("verts_norm") or [] for r in rows]
    report = []
    for k, r in enumerate(rows):
        v = rings[k]
        if len(v) < 3:
            continue
        try:
            poly = Polygon([(x * fx, y * fy) for x, y in v], [[(x * fx, y * fy) for x, y in h] for h in r.get("holes_norm") or []])
            if not poly.is_valid:
                continue
            reader = glazing.Reader(source_dir, sheet_id, v, ft_per_pt).with_rooms([g for j, g in enumerate(rings) if j != k and len(g) >= 3])
            reader.room = poly.buffer(0)
            new, info = pull_in_polygon(reader, poly, strokes, beyond)
        except Exception:   # noqa: BLE001 - one unreadable room never stops the rest
            continue
        if info is None:
            continue
        holes = [[[x / fx, y / fy] for x, y in list(h.coords)[:-1]] for h in new.interiors]
        stored = floor_edges._stored_form(Polygon(new.exterior), holes, fx, fy)
        if stored is None:
            continue
        ext, hs = stored
        r["verts_norm"] = ext
        if hs:
            r["holes_norm"] = hs
        else:
            r.pop("holes_norm", None)
        rings[k] = ext
        if r.get("area_sf_model"):
            r["area_sf_model"] = round(float(r["area_sf_model"]) + info["sf"], 2)
        r["note"] = ((r.get("note") + "; ") if r.get("note") else "") + (
            f"wall bodies and the outside of the building taken out of the outline ({info['sf']:+} SF: wall bands "
            f"{info['wall_band_sf']} SF, {info['outside_lf']} LF of exterior wall cut back to its inside face)")
        report.append({"index": r.get("index"), **info})
    return report


def pull_in_sheet_rows(source_dir, sheet_id: str, rows: list, ft_per_pt: float) -> list:
    """pull_in_rows for one sheet; [] (rows untouched) when the sheet has no readable linework."""
    import sheet_image
    import floor_edges
    if not rows or not ft_per_pt:
        return []
    try:
        meta = sheet_image.extract_sheet_vectors(source_dir, sheet_id, crop=(0, 0, 0.001, 0.001))
    except (FileNotFoundError, IndexError, ValueError, OSError):
        return []
    w, h = meta["page_pt"]
    fx, fy = w * ft_per_pt, h * ft_per_pt
    strokes = floor_edges.sheet_strokes(source_dir, sheet_id, fx, fy)
    if strokes is None:
        return []
    try:
        beyond = Beyond(source_dir, sheet_id, fx, fy)
    except (FileNotFoundError, IndexError, ValueError, OSError):
        return []
    return pull_in_rows(rows, source_dir, sheet_id, ft_per_pt, fx, fy, strokes, beyond)
