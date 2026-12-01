"""Room rings from the FILLED walls — the tier for plans that draw walls as poché.

Revit and most current CAD exports do not draw a wall as two lines: they draw it
as a filled polygon, one figure per wall run, and the room's finish boundary is
the inner edge of that fill. That edge is exact CAD geometry, and a ring built
from it lands on the wall face without any pen-weight guess, which is where the
line-based tiers (`wall_boxes`, `wall_cells`, the net engine) spend their
effort and lose their accuracy. Measured on one finish plan: the net engine enclosed 25 of 30 rooms and put 11 within 5 % of
the estimator's rings; this tier put all 30 within 1 %.

Mechanism, in order:

  walls     every fill-only figure becomes a polygon; three kinds of fill are
            NOT walls and are dropped by shape alone — a room label printed as
            one solid block (a solid rectangle taller than a wall is thick),
            a leader arrowhead (a small triangle, half its bounding box), and
            casework inside a room (fills wholly inside a caller-stated
            exclude rect; the finish runs under casework).
  doors     a door is drawn as a quarter-circle swing: its center is the hinge
            jamb on the wall line, one arc end is the strike jamb, the other is
            the leaf tip. The opening H→S is SEALED on the wall CENTERLINE (the
            seal is H→S shifted by half the wall thickness into the wall band),
            so the ring crosses the doorway on the centerline and the two rooms
            sharing the door share that segment — the estimator's convention.
            Swings drawn as bezier arcs or as polyline arcs both count.
  splits    heavy stroked lines (>= SPLIT_MIN_PT) are finish-change lines — the
            CC symbol's line, a carpet-inset box — and bound a ring like a wall.
            A caller may add explicit split segments for the edges a drawing
            leaves undrawn (a lobby that becomes a corridor with no line).
  flood     the free space around the seed, bounded by walls + seals + splits,
            is the room. Exact polygon geometry (shapely), no raster: the ring's
            vertices are the fill edges themselves.

Every ring comes back PENCIL, with its non-wall edges named so the caller can
state base openings and ask the split questions. Nothing here writes ink.

    build(ink, ft_per_pt, splits=..., excludes=...) -> FillSheet
    FillSheet.trace(seed_norm) -> {"status": "ok", "verts_norm": [...], ...}
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

try:  # shapely is the geometry kernel; the import is deferred so the rest of the backend loads without it
    from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
    from shapely.ops import unary_union
    from shapely.prepared import prep
    from shapely.strtree import STRtree
    from shapely.validation import make_valid
    HAVE_SHAPELY = True
except Exception:  # pragma: no cover - exercised only where shapely is missing
    HAVE_SHAPELY = False

SEG_CURVE, SEG_CLIP, SEG_FILLONLY = 1, 2, 4

# ── thresholds, in FEET unless named otherwise (ft_per_pt turns them into points) ──
TEXT_MIN_DIM_FT = 1.15       # a solid fill thicker than this in BOTH axes is a printed block, not a wall
TEXT_MAX_SF = 25.0           # ...unless it is big enough to be a poché slab
TEXT_SOLID_RATIO = 0.85      # solid rectangle test: area / bbox area
ARROW_MAX_SF = 1.3           # a leader arrowhead: tiny and half its bbox
ARROW_MAX_RATIO = 0.75
DOOR_R_FT = (1.5, 6.5)       # swing radius = door width, 1'-6" to 6'-6"
DOOR_SWEEP_DEG = (70.0, 110.0)
DOOR_AXIS_TOL_FT = 0.35      # a swing leg must be axis-aligned to this
DOOR_PROBE_FT = (0.11, 0.22, 0.4, 0.6, 0.85)   # distances past a jamb we look for the wall (a jamb block can sit 8 in off the swing)
DOOR_BAND_FT = 1.7           # half-width of the perpendicular scan for the wall band
SPLIT_MIN_PT = 1.0           # stroked lines at least this heavy are finish splits
BARRIER_PAD_PT = 0.3         # seals/splits are widened by this before subtracting
TOUCH_PT = 1.6               # a seal/split passing this close to a fill is thickened to TOUCH it —
                             # a wall fill stops a hairline short of the glass line it meets, and a
                             # 0.3 pt barrier leaves a channel a flood pours through
CLOSE_PT = 0.8               # fill-to-fill hairline gaps (< 2×CLOSE_PT) are closed; a doorway is 25+ pt
SIMPLIFY_PT = 0.6            # ring simplification (a tenth of a wall's thickness)
HOLE_MIN_SF = 6.0            # interior holes smaller than this are glyphs, not islands
MAX_ROOM_SF = 8000.0         # bigger than this is a flood that ran away
PAINTED_MIN_FILLS = 25       # a sheet with this many wall fills PAINTS its walls: an estimator's ring
                             # there with few walls behind it is an open-plan room, not an unreadable sheet


@dataclass
class FillSheet:
    """One sheet's barrier geometry, built once and traced many times."""
    W: float
    H: float
    ft_per_pt: float
    walls: object            # shapely (Multi)Polygon, page points
    free: object             # shapely MultiPolygon of the free space
    doors: list = field(default_factory=list)      # [{"hinge":[x,y], "strike":[x,y], "width_ft":w}] in points
    meta: dict = field(default_factory=dict)
    frame: object = None     # the flood's outer frame (the drawn ink's extent + a margin)
    _walls_prep: object = None

    def trace(self, seed_norm, *, hole_min_sf: float = HOLE_MIN_SF,
              max_room_sf: float = MAX_ROOM_SF) -> dict:
        """Seed (page fractions) → the ring of free space containing it."""
        sx, sy = seed_norm[0] * self.W, seed_norm[1] * self.H
        p = Point(sx, sy)
        hit = None
        for g in _parts(self.free):
            if g.contains(p):
                hit = g
                break
        if hit is None:
            where = "on a wall or a drawn fill" if self._walls_prep.contains(p) else "on a seal or split line"
            return {"status": "tiny", "reason": f"the seed sits {where} — move it to open floor"}
        sf = hit.area * self.ft_per_pt ** 2
        # a space that reaches the frame is OUTSIDE the building: the seed's room
        # is not enclosed (an unpainted wall, an undrawn open-plan edge)
        escaped = self.frame is not None and hit.intersects(self.frame.exterior)
        if sf > max_room_sf or escaped:
            return {"status": "open", "reason": ("flood ran away to the sheet's edge" if escaped else
                    f"the space around this seed is {sf:,.0f} SF — bigger than any room") +
                    " — the space around this seed is not enclosed by walls, seals or split lines",
                    "area_sf": round(sf, 1)}
        g = hit.simplify(SIMPLIFY_PT)
        ring = [[round(x / self.W, 6), round(y / self.H, 6)] for x, y in g.exterior.coords[:-1]]
        holes = []
        for r in g.interiors:
            hp = Polygon(r)
            if hp.area * self.ft_per_pt ** 2 >= hole_min_sf:
                holes.append([[round(x / self.W, 6), round(y / self.H, 6)] for x, y in r.coords[:-1]])
        open_edges = self._open_edges(g)
        per = g.exterior.length * self.ft_per_pt
        return {"status": "ok", "verts_norm": ring, "holes_norm": holes,
                "area_sf": round(Polygon(g.exterior).area * self.ft_per_pt ** 2 - sum(
                    Polygon(h).area for h in g.interiors) * self.ft_per_pt ** 2, 2),
                "perimeter_lf": round(per, 2),
                "open_edges": open_edges,
                "open_lf": round(sum(e["lf"] for e in open_edges), 2),
                "doors_crossed": sum(1 for e in open_edges if e["kind"] == "door")}

    def _open_edges(self, g) -> list:
        """Ring edges with no wall behind them: doors (seal segments), and open
        sides — split lines, glazing drawn as strokes, or nothing at all."""
        out = []
        for e in self.ring_edges(list(g.exterior.coords)[:-1]):
            if e["backed"] or e["short"]:
                continue
            a, b, door = e["a"], e["b"], e["door"]
            out.append({"kind": "door" if door else "open", "lf": e["lf"],
                        **({"width_ft": door["width_ft"]} if door else {}),
                        "from_norm": [round(a[0] / self.W, 6), round(a[1] / self.H, 6)],
                        "to_norm": [round(b[0] / self.W, 6), round(b[1] / self.H, 6)]})
        return out

    def ring_edges(self, coords, *, split: bool = False, door_tol_pt: float | None = None) -> list:
        """Every edge of a closed ring (page points, first vertex not repeated),
        in order, with the painted-wall verdict behind it: ``backed`` when a wall
        fill lies within the jamb probe of the edge, else open (a door seal —
        ``door`` names it — or an open side). The flood's own ring is already
        cut at every barrier, so an edge is one verdict; a ring an ESTIMATOR
        drew runs straight past its doorways, and ``split`` cuts each edge
        where the wall behind it stops and starts (gaps under a foot are wall
        junctions, not openings). That is how derive_base reads a room's
        openings off the plan instead of asking."""
        out = []
        n_pts = len(coords)
        if n_pts < 3:
            return out
        g = Polygon(coords)
        if not g.is_valid:
            g = g.buffer(0)
        probe = [d / self.ft_per_pt for d in DOOR_PROBE_FT]
        step = 0.25 / self.ft_per_pt if split else 0.5 / self.ft_per_pt
        # a stretch that runs along a door's SEAL is the doorway whatever is
        # painted behind it — a storefront head or track drawn as a band right
        # across the opening is not a wall; the swing arc is the stronger fact
        seals = []
        if door_tol_pt:
            for d in self.doors:
                (p0x, p0y), (p1x, p1y) = d["seal"]
                sl = math.hypot(p1x - p0x, p1y - p0y)
                if sl > 0:
                    seals.append((p0x, p0y, (p1x - p0x) / sl, (p1y - p0y) / sl, sl))

        def on_seal(x, y):
            # within door_tol of the seal's LINE and inside its extent — never
            # the foot beyond a jamb
            for p0x, p0y, ux, uy, sl in seals:
                t = (x - p0x) * ux + (y - p0y) * uy
                if 0.0 <= t <= sl and abs((x - p0x) * uy - (y - p0y) * ux) <= door_tol_pt:
                    return True
            return False
        min_gap = 1.0 / self.ft_per_pt
        for i in range(n_pts):
            a, b = coords[i], coords[(i + 1) % n_pts]
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            if L < 2 * BARRIER_PAD_PT:
                out.append({"a": a, "b": b, "lf": round(L * self.ft_per_pt, 2), "backed": True,
                            "door": None, "short": True})
                continue
            dx, dy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
            nx, ny = dy, -dx
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            if g.contains(Point(mx + nx * probe[0], my + ny * probe[0])):
                nx, ny = -nx, -ny
            n = max(3, int(L / step))
            flags = []
            for k in range(n):
                t = (k + 0.5) / n
                x, y = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
                if seals and on_seal(x, y):
                    flags.append(False)
                    continue
                flags.append(any(self._walls_prep.contains(Point(x + nx * d, y + ny * d)) for d in probe))
            if not split:
                pieces = [(0.0, 1.0, sum(flags) / n >= 0.5)]
            else:
                # runs of one verdict along the edge; an unbacked run under a
                # foot is a junction hairline and rejoins the wall
                runs = []
                for k, f in enumerate(flags):
                    if runs and runs[-1][2] == f:
                        runs[-1][1] = k + 1
                    else:
                        runs.append([k, k + 1, f])
                merged = []
                for r in runs:
                    if not r[2] and (r[1] - r[0]) * (L / n) < min_gap and merged:
                        r[2] = True
                    if merged and merged[-1][2] == r[2]:
                        merged[-1][1] = r[1]
                    else:
                        merged.append(r)
                if len(merged) > 1 and not merged[0][2] and (merged[0][1] - merged[0][0]) * (L / n) < min_gap:
                    merged[0][2] = True
                    if len(merged) > 1 and merged[1][2]:
                        merged[1][0] = merged[0][0]; merged.pop(0)
                pieces = [(r[0] / n, r[1] / n, r[2]) for r in merged]
            for t0, t1, backed in pieces:
                pa = (a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0)
                pb = (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1)
                e = {"a": pa, "b": pb, "lf": round(L * (t1 - t0) * self.ft_per_pt, 2),
                     "backed": backed, "door": None, "short": False}
                if not backed:
                    e["door"] = self._on_seal(pa, pb, tol=door_tol_pt)
                out.append(e)
        return out

    def wall_runs(self, ring_norm) -> dict | None:
        """An estimator's floor ring → the wall-backed RUNS of its boundary and
        the openings between them, read off the painted walls: what derive_base
        subtracts, with the door widths from the swing arcs. None when the
        sheet does not paint its walls (fewer than half the ring's edges are
        backed AND the sheet has few wall fills) — the caller falls back, never
        guesses. On a painted plan a ring with little wall behind it is an
        open-plan room (a workstation area open to the corridor), and its base
        IS the little wall — that is the answer, not a refusal."""
        pts = [(float(x) * self.W, float(y) * self.H) for x, y in ring_norm]
        if len(pts) < 3:
            return None
        edges = self.ring_edges(pts, split=True, door_tol_pt=1.0 / self.ft_per_pt)
        kept = sum(e["lf"] for e in edges if e["backed"])
        skipped = sum(e["lf"] for e in edges if not e["backed"])
        if kept + skipped <= 0:
            return None
        if kept < 0.5 * (kept + skipped) and self.meta.get("wall_fills", 0) < PAINTED_MIN_FILLS:
            return None      # a sheet that paints little: the walls behind this ring are lines, not fills
        n = len(edges)
        # start at an open edge so a run never splits at vertex 0
        start = next((i for i in range(n) if not edges[i]["backed"]), 0)
        runs, cur = [], []
        for k in range(n):
            e = edges[(start + k) % n]
            if e["backed"]:
                if not cur:
                    cur.append(e["a"])
                cur.append(e["b"])
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        if skipped <= 0 and len(runs) == 1:     # fully backed: a closed ring, as drawn
            runs[0] = runs[0][:-1] + [runs[0][0]] if runs[0][0] != runs[0][-1] else runs[0]
        norm = lambda p: [round(p[0] / self.W, 6), round(p[1] / self.H, 6)]  # noqa: E731
        openings = []
        for e in edges:
            if e["backed"] or e["short"]:
                continue
            openings.append({"kind": "door" if e["door"] else "open", "lf": e["lf"],
                             **({"width_ft": e["door"]["width_ft"]} if e["door"] else {}),
                             "at": norm(((e["a"][0] + e["b"][0]) / 2, (e["a"][1] + e["b"][1]) / 2))})
        return {"runs": [[norm(p) for p in r] for r in runs], "kept_lf": round(kept, 2),
                "skipped_lf": round(skipped, 2), "openings": openings,
                "doors": sum(1 for o in openings if o["kind"] == "door")}

    def _on_seal(self, a, b, tol=None):
        """The door whose seal this edge runs along, else None. The edge is the
        seal's buffered side, so its length carries the pad and the jamb reach;
        the door's own width_ft is the number to price. With ``tol`` (an
        estimator's ring on the wall FACE, the seal on the centerline) the seal
        may sit that far off the edge, but must still overlap it along its run."""
        m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        edge = LineString([a, b])
        for d in self.doors:
            seg = LineString([d["seal"][0], d["seal"][1]])
            if tol is None:
                if seg.distance(Point(m)) <= 2.5 * BARRIER_PAD_PT:
                    return d
                continue
            sm = ((d["seal"][0][0] + d["seal"][1][0]) / 2, (d["seal"][0][1] + d["seal"][1][1]) / 2)
            if edge.distance(Point(sm)) <= tol and seg.distance(Point(m)) <= tol + seg.length / 2:
                return d
        return None


def _parts(g):
    if g is None or g.is_empty:
        return []
    return list(g.geoms) if hasattr(g, "geoms") else [g]


def _polys(g):
    """Every Polygon inside g, however nested (make_valid returns collections of collections)."""
    if g is None or g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g]
    if hasattr(g, "geoms"):
        out = []
        for part in g.geoms:
            out.extend(_polys(part))
        return out
    return []


def _circle3(a, b, c):
    ax, ay = a; bx, by = b; cx, cy = c
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-9:
        return None
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    return ux, uy, math.hypot(ax - ux, ay - uy)


def _figures(ink):
    """Yield (subpath, points[pt]) with points in page POINTS, chained in draw order."""
    segs = ink["segs"]; W, H = ink["page_pt"]
    for sp in ink.get("subpaths") or []:
        i0, i1 = sp["i0"], sp["i1"]
        pts = []
        for si in range(i0, i1):
            i = si * 4
            a = (segs[i] * W, segs[i + 1] * H)
            b = (segs[i + 2] * W, segs[i + 3] * H)
            if not pts or (abs(pts[-1][0] - a[0]) > 1e-6 or abs(pts[-1][1] - a[1]) > 1e-6):
                pts.append(a)
            pts.append(b)
        yield sp, pts


def has_visible_fill(path):
    """Exclude observed white masks and transparent paint, retaining legacy unknowns.

    A white room-label background is a PDF fill but supplies no wall evidence.
    This classifies paint only, not the construction meaning of a dark figure.
    """
    if not (path.get("filled") or path.get("flags", 0) & SEG_FILLONLY):
        return False
    rgb = path.get("fill_rgb")
    opacity = path.get("fill_opacity")
    return not ((rgb is not None and len(rgb) == 3 and min(rgb) >= .999)
                or (opacity is not None and opacity <= 0))


def wall_polygons(ink, ft_per_pt, excludes=None):
    """Fill-only figures → wall polygons (page points), minus text blocks,
    arrowheads and stated casework."""
    ex = []
    W, H = ink["page_pt"]
    for r in excludes or []:
        ex.append((r[0] * W, r[1] * H, r[2] * W, r[3] * H))
    polys, dropped = [], {"text": 0, "arrow": 0, "casework": 0, "degenerate": 0}
    for sp, pts in _figures(ink):
        if not has_visible_fill(sp) or len(pts) < 4:
            continue
        pg = Polygon(pts)
        if not pg.is_valid:
            # a COMPOUND figure — several rectangles (wall pieces, jamb blocks)
            # drawn as one path — self-touches as a single ring. buffer(0) keeps
            # only the odd-even remainder; make_valid keeps every loop it encloses,
            # which is what the painter filled. 101 of one plan's 681 fills are such.
            parts = [g for g in _polys(make_valid(pg)) if g.area > 0]
            if not parts:
                pg = pg.buffer(0)
                if pg.is_empty:
                    dropped["degenerate"] += 1
                    continue
            else:
                pg = unary_union(parts)
        if pg.is_empty or pg.area <= 0:
            dropped["degenerate"] += 1
            continue
        bx0, by0, bx1, by1 = pg.bounds
        bw, bh = (bx1 - bx0) * ft_per_pt, (by1 - by0) * ft_per_pt
        sf = pg.area * ft_per_pt ** 2
        ratio = pg.area / max(1e-9, (bx1 - bx0) * (by1 - by0))
        if min(bw, bh) > TEXT_MIN_DIM_FT and sf < TEXT_MAX_SF and ratio > TEXT_SOLID_RATIO:
            dropped["text"] += 1
            continue
        if sf < ARROW_MAX_SF and ratio < ARROW_MAX_RATIO:
            dropped["arrow"] += 1
            continue
        if any(bx0 >= r[0] and by0 >= r[1] and bx1 <= r[2] and by1 <= r[3] for r in ex):
            dropped["casework"] += 1
            continue
        polys.append(pg)
    return polys, dropped


def stroke_index(ink, ft_per_pt, min_len_ft=1.0):
    """Axis-aligned stroked segments at least min_len_ft long, as an STRtree —
    the walls a plan draws as LINES (glazing, storefront, a thin partition)
    that a door can hang on even though no fill backs them."""
    segs, flags = ink["segs"], ink["flags"]
    W, H = ink["page_pt"]
    lines = []
    for si in range(len(flags)):
        if flags[si] & (SEG_FILLONLY | SEG_CLIP | SEG_CURVE):
            continue
        i = si * 4
        a = (segs[i] * W, segs[i + 1] * H); b = (segs[i + 2] * W, segs[i + 3] * H)
        dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
        if max(dx, dy) * ft_per_pt < min_len_ft or min(dx, dy) > 0.02 * max(dx, dy):
            continue
        lines.append(LineString([a, b]))
    return STRtree(lines) if lines else None, lines


def _barrier_beyond(pt, ux, uy, probes, side, walls_prep, tree, lines):
    """Is there wall fill, or a stroke running ALONG (ux,uy), just past pt?"""
    for k in probes:
        for j in side:
            if walls_prep.contains(Point(pt[0] + ux * k - uy * j, pt[1] + uy * k + ux * j)):
                return True
    if tree is None:
        return False
    x0 = pt[0] + ux * probes[0] - abs(uy) * side[-1]; x1 = pt[0] + ux * probes[-1] + abs(uy) * side[-1]
    y0 = pt[1] + uy * probes[0] - abs(ux) * side[-1]; y1 = pt[1] + uy * probes[-1] + abs(ux) * side[-1]
    q = box(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
    for idx in tree.query(q):
        ls = lines[int(idx)]
        (ax, ay), (bx, by) = ls.coords[0], ls.coords[-1]
        along = abs(bx - ax) >= abs(by - ay)
        if along == (abs(ux) >= abs(uy)) and ls.intersects(q):
            return True
    return False


def door_seals(ink, ft_per_pt, walls_prep, tree=None, lines=None, *, sweep_degrees=None):
    """Swing arcs → centerline seals across each doorway (page points)."""
    rmin, rmax = DOOR_R_FT[0] / ft_per_pt, DOOR_R_FT[1] / ft_per_pt
    axis_tol = DOOR_AXIS_TOL_FT / ft_per_pt
    probes = [d / ft_per_pt for d in DOOR_PROBE_FT]
    band = int(round(DOOR_BAND_FT / ft_per_pt))
    doors, skipped = [], {"no_wall_end": 0, "no_band": 0}
    for sp, pts in _figures(ink):
        if sp.get("filled") or sp["flags"] & SEG_FILLONLY or len(pts) < 4:
            continue
        a, m, c = pts[0], pts[len(pts) // 2], pts[-1]
        cc = _circle3(a, m, c)
        if not cc:
            continue
        cx, cy, r = cc
        if not (rmin <= r <= rmax):
            continue
        # every point on the circle (a swing is one arc, not a fillet chain)
        if any(abs(math.hypot(p[0] - cx, p[1] - cy) - r) > 0.03 * r for p in pts):
            continue
        ang = abs(math.degrees(math.atan2(a[1] - cy, a[0] - cx) - math.atan2(c[1] - cy, c[0] - cx)))
        ang = min(ang, 360 - ang)
        sweep = sweep_degrees or DOOR_SWEEP_DEG
        if not (sweep[0] <= ang <= sweep[1]):
            continue
        hinge = (cx, cy)
        best = None
        for E in (a, c):
            dx, dy = E[0] - hinge[0], E[1] - hinge[1]
            if abs(dx) > axis_tol and abs(dy) > axis_tol:
                continue
            ux, uy = ((1 if dx > 0 else -1), 0) if abs(dx) > abs(dy) else (0, (1 if dy > 0 else -1))
            side = [j * (0.06 / ft_per_pt) for j in range(-5, 6)]
            hit = _barrier_beyond(E, ux, uy, probes, side, walls_prep, tree, lines)
            hit_h = _barrier_beyond(hinge, -ux, -uy, probes, side, walls_prep, tree, lines)
            if hit and hit_h:
                best = (E, ux, uy)
        if best is None:
            skipped["no_wall_end"] += 1
            continue
        (Sx, Sy), ux, uy = best
        nx, ny = -uy, ux
        step = 0.05 / ft_per_pt          # scan the wall band in 0.6-inch steps
        kc = None
        for past in (0.28, 0.55):        # a little past the strike jamb, then a little more
            px, py = Sx + ux * past / ft_per_pt, Sy + uy * past / ft_per_pt
            ks = [k for k in range(-band, band + 1) if walls_prep.contains(Point(px + nx * k * step, py + ny * k * step))]
            if ks:
                ks.sort(key=abs)
                k0 = ks[0]
                run = {k0}
                for k in range(k0 + 1, band + 1):
                    if walls_prep.contains(Point(px + nx * k * step, py + ny * k * step)):
                        run.add(k)
                    else:
                        break
                for k in range(k0 - 1, -band - 1, -1):
                    if walls_prep.contains(Point(px + nx * k * step, py + ny * k * step)):
                        run.add(k)
                    else:
                        break
                kc = (min(run) + max(run)) / 2 * step
                break
        if kc is None:
            # a wall drawn as a LINE (glazing, storefront, a thin partition): seal on
            # the nearest stroke that runs along the door's axis, else on the arc line
            kc = 0.0
            skipped["no_band"] += 1
            if tree is not None:
                reach = 0.6 / ft_per_pt
                px, py = Sx + ux * 0.4 / ft_per_pt, Sy + uy * 0.4 / ft_per_pt
                q = box(px - reach, py - reach, px + reach, py + reach)
                best_off = None
                for idx in tree.query(q):
                    ls = lines[int(idx)]
                    (ax, ay), (bx, by) = ls.coords[0], ls.coords[-1]
                    along = abs(bx - ax) >= abs(by - ay)
                    if along != (abs(ux) >= abs(uy)) or not ls.intersects(q):
                        continue
                    off = ((ax - px) * nx + (ay - py) * ny)      # signed perpendicular offset to the line
                    if abs(off) <= reach and (best_off is None or abs(off) < abs(best_off)):
                        best_off = off
                if best_off is not None:
                    kc = best_off
        ext = 0.12 / ft_per_pt
        seal = [(hinge[0] + nx * kc - ux * ext, hinge[1] + ny * kc - uy * ext),
                (Sx + nx * kc + ux * ext, Sy + ny * kc + uy * ext)]
        doors.append({"hinge": list(hinge), "strike": [Sx, Sy], "seal": seal,
                      "width_ft": round(math.hypot(Sx - hinge[0], Sy - hinge[1]) * ft_per_pt, 2)})
    return doors, skipped


def split_lines(ink, ft_per_pt, min_pt=SPLIT_MIN_PT):
    """Heavy stroked segments → finish-split lines (page points)."""
    segs, flags, widths = ink["segs"], ink["flags"], ink["widths"]
    W, H = ink["page_pt"]
    out = []
    for si in range(len(flags)):
        if flags[si] & (SEG_FILLONLY | SEG_CLIP):
            continue
        if (widths[si] or 0) < min_pt:
            continue
        i = si * 4
        out.append(LineString([(segs[i] * W, segs[i + 1] * H), (segs[i + 2] * W, segs[i + 3] * H)]))
    return out


def build(ink: dict, ft_per_pt: float, *, splits=None, excludes=None,
          split_min_pt: float = SPLIT_MIN_PT) -> "FillSheet":
    """Whole-sheet ink (sheet_image.extract_sheet_ink) → a traceable FillSheet.

    ``splits``   explicit finish-split segments, normalized [[x0,y0],[x1,y1]]
    ``excludes`` rects [x0,y0,x1,y1] (normalized) whose interior fills are
                 casework/appliances, not walls
    """
    if not HAVE_SHAPELY:
        raise RuntimeError("wall_fills needs shapely (pip install shapely)")
    if not ft_per_pt or ft_per_pt <= 0:
        raise ValueError("wall_fills needs the sheet scale (ft_per_pt)")
    W, H = ink["page_pt"]
    polys, dropped = wall_polygons(ink, ft_per_pt, excludes)
    walls = unary_union(polys) if polys else Polygon()
    if not walls.is_empty:
        # morphological CLOSE with mitred joins: two wall runs drawn a hairline
        # apart become one, corners stay square, a doorway stays open
        walls = walls.buffer(CLOSE_PT, join_style=2).buffer(-CLOSE_PT, join_style=2)
    wprep = prep(walls)
    tree, tlines = stroke_index(ink, ft_per_pt)
    doors, dskip = door_seals(ink, ft_per_pt, wprep, tree, tlines)
    lines = split_lines(ink, ft_per_pt, split_min_pt)
    extra = [LineString([(s[0][0] * W, s[0][1] * H), (s[1][0] * W, s[1][1] * H)]) for s in splits or []]
    seal_ls = [LineString(d["seal"]) for d in doors]
    pieces = [walls]
    near_walls = walls.buffer(TOUCH_PT) if not walls.is_empty else None
    for ls in seal_ls + lines + extra:
        pieces.append(ls.buffer(BARRIER_PAD_PT))
        if near_walls is not None:
            touch = ls.intersection(near_walls)   # only the stretch that runs beside a fill
            if not touch.is_empty:
                pieces.append(touch.buffer(TOUCH_PT))
    barrier = unary_union(pieces)
    # the drawn ink's extent bounds the flood: outside the building is not a room
    ink_bounds = walls.bounds if not walls.is_empty else (0, 0, W, H)
    pad = 2.0 / ft_per_pt
    frame = box(max(0, ink_bounds[0] - pad), max(0, ink_bounds[1] - pad),
                min(W, ink_bounds[2] + pad), min(H, ink_bounds[3] + pad))
    free = frame.difference(barrier)
    if not hasattr(free, "geoms"):
        free = MultiPolygon([free]) if not free.is_empty else MultiPolygon()
    meta = {"wall_fills": len(polys), "dropped": dropped, "doors": len(doors), "door_skips": dskip,
            "split_lines": len(lines), "explicit_splits": len(extra), "free_parts": len(free.geoms),
            "ink_sf": frame.area * ft_per_pt ** 2}
    return FillSheet(W=W, H=H, ft_per_pt=ft_per_pt, walls=walls, free=free, doors=doors,
                     meta=meta, frame=frame, _walls_prep=wprep)


def trace_fills(ink, seed_norm, ft_per_pt, **kw) -> dict:
    """One-shot: build and trace a single seed (detect_rooms builds once and
    calls FillSheet.trace per label instead)."""
    return build(ink, ft_per_pt, **kw).trace(seed_norm)
