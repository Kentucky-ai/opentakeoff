"""Floor runs straight across door and window openings.

Live 2026-10-19, the owner's screenshots of Bank A-121 (WB-402 storefront entry, PCS 7 window, the T-402 window): at an
opening in a wall the floor model's outline bevels into the room (two diagonals and a flat between them, about 0.8 ft
deep) instead of running on along the wall face. The edge straightening (floor_edges) only moves an edge onto a drawn
face, and the notch fill (floor_notches) leaves these alone: the bevel is wider than its closing and the glazing lines in
the opening read as wall lines there.

Per room outline, after the exterior cut:

  * two edges of the outline on one wall face (parallel within PARALLEL_DEG, offset within LINE_TOL_FT, each at least
    SHOULDER_FT long: the face on either side of the opening), at most GAP_FT apart along it, every vertex between them
    within DEPTH_FT of it and cutting MIN_DEPTH_FT into the room past it. Failing that, the nearest such edge on a second face within STEP_TOL_FT (Chase PCS 7: a
    storefront's inside line, then a column's face);
  * the outline between them has an oblique edge (OBLIQUE_DEG off the wall and off its normal, at least OBLIQUE_FT long)
    and no oblique edge follows a drawn line: that is the model's bevel. A pilaster, a bump-out, a door seal or an
    angled wall is square or drawn, and stays. Line weight does not tell walls here: on Bank A-121 the room pattern
    lines are drawn at the wall's weight, so a crossing test reads every hatched room as walled;
  * the outline between them is replaced by the wall face, straight (the owner's key for Bank A-121 runs the face line
    across each opening). On two faces the outer one runs on until a drawn line across it (a column's face) and steps;
  * only when what this adds overlaps no other room and what it takes off (the model's flat out in a door opening)
    touches no other room.

Deterministic, no model call. Feet on the sheet unless named _norm.

    fill_sheet_rows(source_dir, sheet_id, rows, ft_per_pt) -> report (rows changed in place)
"""
from __future__ import annotations

import math

LINE_TOL_FT = 0.2       # two edges this close to one line are on one wall face
STEP_TOL_FT = 0.5       # ...or on two faces this far apart: a storefront's inside line against a column (Chase PCS 7)
PARALLEL_DEG = 2.0
SHOULDER_FT = 0.3       # the wall face beside an opening, as the straightening leaves it (Chase T-402: 0.4 ft)
DEPTH_FT = 1.5          # a bevel deeper than this is a room feature, not the model cutting the corner of an opening
MIN_DEPTH_FT = 0.4      # ...and shallower is a wall face between two door seals (Set G A130: 0.2 ft); Chase 0.5-0.8
GAP_FT = 24.0           # widest opening read (a storefront bay)
MAX_RUN = 12            # vertices between the two shoulders
MIN_SF = 0.3
OBLIQUE_DEG = 20.0      # an edge this far off the wall's direction, and off its normal, is a bevel candidate
OBLIQUE_FT = 0.5       # Chase bevels: 0.77 to 1.73 ft; a door jamb's chamfer is shorter
RIDE_FT = 0.1           # an edge sample this close to a drawn line within RIDE_DEG of the edge's direction lies on it
RIDE_DEG = 10.0
RIDE_SHARE = 0.5
STEP_FT = 0.25


def _unit(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    return (dx / L, dy / L, L) if L > 0 else (0.0, 0.0, 0.0)


def _off(p, a, u):
    """Signed distance of p from the line through a along unit u."""
    return (p[0] - a[0]) * u[1] - (p[1] - a[1]) * u[0]


def runs(ring: list) -> list:
    """[(i, k, one_face)]: ring[i]->ring[i+1] and ring[i+k]->ring[i+k+1] are shoulders on one face (else the nearest on a
    second face within STEP_TOL_FT), the outline between them cutting into the room at least MIN_DEPTH_FT past both and
    never deeper than DEPTH_FT. One-face runs first. ``ring`` is the open exterior ring (no repeated first point)."""
    n = len(ring)
    out = []
    cos_tol = math.cos(math.radians(PARALLEL_DEG))
    area2 = sum(ring[j][0] * ring[(j + 1) % n][1] - ring[(j + 1) % n][0] * ring[j][1] for j in range(n))
    s_in = -1.0 if area2 > 0 else 1.0      # the room's side of an edge, in _off's sign (left of travel when CCW)
    for i in range(n):
        a, b = ring[i], ring[(i + 1) % n]
        ux, uy, L = _unit(a, b)
        if L < SHOULDER_FT:
            continue
        u = (ux, uy)
        same = stepped = None
        for k in range(2, min(MAX_RUN, n - 1)):
            p, q = ring[(i + k) % n], ring[(i + k + 1) % n]
            vx, vy, M = _unit(p, q)
            d = abs(_off(p, a, u))
            gap = (p[0] - b[0]) * ux + (p[1] - b[1]) * uy
            if gap > GAP_FT:
                break
            if (M >= SHOULDER_FT and vx * ux + vy * uy >= cos_tol and gap > 0
                    and abs(_off(q, a, u) - _off(p, a, u)) <= LINE_TOL_FT):
                mid = [ring[(i + m) % n] for m in range(2, k)]
                # the bevel cuts into the room past both faces (a step between the faces is no bevel)
                off_face = any(min(s_in * _off(m, a, u), s_in * _off(m, p, u)) >= MIN_DEPTH_FT for m in mid)
                if d <= LINE_TOL_FT and off_face:
                    same = k
                    break
                if d <= STEP_TOL_FT and off_face and stepped is None:
                    stepped = k
            if d > DEPTH_FT:
                break
        if same or stepped:
            out.append((i, same or stepped, bool(same)))
    return sorted(out, key=lambda r: not r[2])      # one face before two: Chase T-402's window, not the jog above it


def bevels(path: list, u) -> list:
    """The oblique edges of a path between two shoulders on a line along unit u."""
    lo, hi = math.sin(math.radians(OBLIQUE_DEG)), math.cos(math.radians(OBLIQUE_DEG))
    out = []
    for a, b in zip(path, path[1:]):
        ux, uy, L = _unit(a, b)
        if L >= OBLIQUE_FT and lo <= abs(ux * u[0] + uy * u[1]) <= hi:
            out.append((a, b))
    return out


class Lines:
    """The sheet's drawn segments (no white masks, no clip paths) with a spatial index, in feet."""

    def __init__(self, segs):
        from shapely.geometry import LineString
        from shapely.strtree import STRtree
        self.segs = [tuple(map(float, s)) for s in segs if math.hypot(s[2] - s[0], s[3] - s[1]) > 0.05]
        self.lines = [LineString([(s[0], s[1]), (s[2], s[3])]) for s in self.segs]
        self.tree = STRtree(self.lines) if self.lines else None

    def crossing(self, geom, u) -> list:
        """The pieces inside geom of drawn lines more than 45 degrees off unit u."""
        if self.tree is None or geom.is_empty:
            return []
        out = []
        for i in self.tree.query(geom):
            vx, vy, M = _unit(self.segs[i][:2], self.segs[i][2:])
            if M and abs(vx * u[0] + vy * u[1]) < math.sqrt(0.5) and self.lines[i].intersects(geom):
                out.append(self.lines[i].intersection(geom))
        return out

    def rides(self, a, b) -> bool:
        """The edge a-b lies on drawn linework of its own direction for RIDE_SHARE of its samples."""
        from shapely.geometry import LineString, Point
        if self.tree is None:
            return False
        ux, uy, L = _unit(a, b)
        cos_tol = math.cos(math.radians(RIDE_DEG))
        cand = []
        for i in self.tree.query(LineString([a, b]).buffer(RIDE_FT)):
            s = self.segs[i]
            vx, vy, M = _unit(s[:2], s[2:])
            if M and abs(vx * ux + vy * uy) >= cos_tol:
                cand.append(self.lines[i])
        if not cand:
            return False
        n = max(1, int(L / STEP_FT))
        pts = [Point(a[0] + (b[0] - a[0]) * (j + 0.5) / n, a[1] + (b[1] - a[1]) * (j + 0.5) / n) for j in range(n)]
        return sum(1 for p in pts if any(c.distance(p) <= RIDE_FT for c in cand)) / n >= RIDE_SHARE


def straightened(ring: list, i: int, k: int, lines=None) -> list:
    """The ring with the outline between shoulders ring[i]->ring[i+1] and ring[i+k]->ring[i+k+1] replaced by the wall
    face: straight on one face. On two, the outer face runs on from its shoulder until a drawn line across the strip
    between the faces (Chase PCS 7: the storefront's inside line runs to the column's face), else to the other shoulder,
    and steps to the inner face there."""
    n = len(ring)
    a0, a1 = ring[(i + 1) % n], ring[(i + k) % n]
    ux, uy, _ = _unit(ring[i], a0)
    nv = (uy, -ux)

    def xy(t, off):
        return (a0[0] + t * ux + off * nv[0], a0[1] + t * uy + off * nv[1])

    body = [ring[(i + k + m) % n] for m in range(n - k + 2)]      # a1 ... round to ... a0
    n1 = _off(a1, a0, (ux, uy))
    if abs(n1) <= LINE_TOL_FT:
        return body
    path = [ring[(i + m) % n] for m in range(1, k + 1)]
    deep = max(path[1:-1], key=lambda m: abs(_off(m, a0, (ux, uy))))
    inward = 1.0 if _off(deep, a0, (ux, uy)) > 0 else -1.0
    t1 = (a1[0] - a0[0]) * ux + (a1[1] - a0[1]) * uy
    outer0 = n1 * inward > 0                 # a1's face is further into the room: a0's is the outer one
    ts = t1 if outer0 else 0.0
    if lines is not None:
        from shapely.geometry import Polygon
        lo, hi = sorted((0.0, n1))
        strip = Polygon([xy(0, lo), xy(t1, lo), xy(t1, hi), xy(0, hi)]).buffer(-0.03)
        hits = [(g.centroid.x - a0[0]) * ux + (g.centroid.y - a0[1]) * uy for g in lines.crossing(strip, (ux, uy))]
        if hits:
            ts = min(hits) if outer0 else max(hits)
    return body + [xy(ts, 0.0), xy(ts, n1)]


def fill_polygon(poly, lines, others_u=None, trace=None):
    """(polygon, [{"sf", "gap_ft", "at_ft"}]) for one room polygon in feet. ``others_u`` = the other rooms: a geometry
    (their union) or anything with .intersects(geometry), such as fill_rows' _Near."""
    from shapely.geometry import Polygon
    import floor_notches
    if not poly.is_valid:
        return poly, []
    done, tried = [], set()
    cur = poly
    for _ in range(16):
        ring = list(cur.exterior.coords)[:-1]
        step = None
        for i, k, _ in runs(ring):
            path = [ring[(i + m) % len(ring)] for m in range(1, k + 1)]
            key = (tuple(path[0]), tuple(path[-1]))
            if key in tried:
                continue
            tried.add(key)
            ux, uy, _ = _unit(ring[i], ring[(i + 1) % len(ring)])
            obl = bevels(path, (ux, uy))
            if not obl or any(lines.rides(a, b) for a, b in obl):
                if trace is not None:
                    trace.append((None, "square" if not obl else "drawn"))
                continue
            try:
                new = Polygon(straightened(ring, i, k, lines), [r.coords for r in cur.interiors]).buffer(0)
            except (ValueError, TypeError):
                continue
            parts = floor_notches._polys(new)
            if len(parts) != 1 or not parts[0].is_valid:
                continue
            new = parts[0]
            added, taken = new.difference(cur), cur.difference(new)
            why = None
            if others_u is not None and (others_u.intersects(added.buffer(-0.05)) or
                                         (taken.area > 0.01 and others_u.intersects(taken.buffer(0.1)))):
                why = "neighbour"
            if trace is not None:
                trace.append((round(added.area - taken.area, 2), why))
            if why is None:
                step = (new, added, taken, path)
                break
        if step is None:
            break
        new, added, taken, path = step
        c = (added if added.area else new).representative_point()
        done.append({"sf": round(added.area - taken.area, 2), "gap_ft": round(math.dist(path[0], path[-1]), 1),
                     "at_ft": [round(c.x, 1), round(c.y, 1)]})
        cur = new
    return cur, done


class _Near:
    """The other rooms, asked "does this piece touch any of you?" one room at a time, only the rooms whose box meets the
    piece. Was: the union of every other room on the sheet, built once per room (CLE 280, 471 rooms: 13 s of unions in one
    floor cleanup); a union meets a piece exactly when one of its rooms does."""
    def __init__(self, polys):
        self.polys = polys

    def intersects(self, g) -> bool:
        if g.is_empty:
            return False
        x0, y0, x1, y1 = g.bounds
        return any(q.intersects(g) for q in self.polys
                   if not (q.bounds[2] < x0 or q.bounds[0] > x1 or q.bounds[3] < y0 or q.bounds[1] > y1))


def fill_rows(rows: list, lines, fx: float, fy: float, trace=None) -> list:
    """Square floor-model rows (verts_norm / holes_norm, normalized) across openings, in place -> what was added, per room.
    A row that cannot be read, or whose result would not be one clean polygon, is left as it was."""
    import shapely
    from shapely import affinity
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    import floor_notches
    polys = {}
    for k, r in enumerate(rows):
        v = r.get("verts_norm") or []
        if len(v) >= 3:
            try:
                p = Polygon([(x * fx, y * fy) for x, y in v], [[(x * fx, y * fy) for x, y in h] for h in r.get("holes_norm") or []])
                polys[k] = p if p.is_valid else None
            except (ValueError, TypeError):
                polys[k] = None
    report = []
    for k, r in enumerate(rows):
        p = polys.get(k)
        if p is None:
            continue
        others = [q for j, q in polys.items() if j != k and q is not None]
        new, done = fill_polygon(p, lines, _Near(others) if others else None,
                                 trace=None if trace is None else trace.setdefault(k, []))
        if not done:
            continue
        # snap to the stored 6-place grid in the normalized frame, so what is measured is what is stored
        snapped = shapely.set_precision(affinity.scale(new, 1 / fx, 1 / fy, origin=(0, 0)), 1e-6)
        parts = floor_notches._polys(snapped)
        if not parts:
            continue
        snapped = max(parts, key=lambda g: g.area)
        ext = [[round(x, 6), round(y, 6)] for x, y in list(snapped.exterior.coords)[:-1]]
        holes = [[[round(x, 6), round(y, 6)] for x, y in list(i.coords)[:-1]] for i in snapped.interiors]
        back = Polygon([(x * fx, y * fy) for x, y in ext], [[(x * fx, y * fy) for x, y in h] for h in holes])
        if not back.is_valid or (others and _Near(others).intersects(back.buffer(-0.05))):
            continue
        r["verts_norm"] = ext
        if holes:
            r["holes_norm"] = holes
        else:
            r.pop("holes_norm", None)
        polys[k] = back
        gained = round(back.area - p.area, 1)
        if r.get("area_sf_model"):
            r["area_sf_model"] = round(float(r["area_sf_model"]) + gained, 2)
        r["note"] = ((r.get("note") + "; ") if r.get("note") else "") + (
            f"run straight across {len(done)} opening{'s' if len(done) != 1 else ''} ({gained:+} SF): "
            "the outline cut the corner of a door or window")
        report.append({"index": r.get("index"), "openings": done, "sf": gained})
    return report


def fill_sheet_rows(source_dir, sheet_id: str, rows: list, ft_per_pt: float) -> list:
    """fill_rows for one sheet; [] (rows untouched) when the sheet has no readable linework."""
    import glazing
    import sheet_image
    if not rows or not ft_per_pt:
        return []
    try:
        meta = sheet_image.extract_sheet_vectors(source_dir, sheet_id, crop=(0, 0, 0.001, 0.001))
        w, h = meta["page_pt"]
        fx, fy = w * ft_per_pt, h * ft_per_pt
        segs, flags, _, white = glazing._segments(source_dir, sheet_id, (0.0, 0.0, 1.0, 1.0), fx, fy)
    except (FileNotFoundError, IndexError, ValueError, OSError, KeyError):
        return []
    keep = ((flags & 2) == 0) & ~white       # no clip paths, no white masks
    if not keep.any():
        return []       # a scan: no linework to tell a drawn edge from a bevel
    return fill_rows(rows, Lines(segs[keep].tolist()), fx, fy)
