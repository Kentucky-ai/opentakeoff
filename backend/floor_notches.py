"""Fill the notches the floor model cuts into a room along hatch gaps.

Live 2026-10-18, Office Finance Center AE-102: the model followed the white gaps in the CPT herringbone hatch beside the
corridor wall and returned the open-office outline with diagonal slits (S1/S5 tag run), booked as is. The floor runs under
those gaps; an outline edge belongs on a drawn wall, a door seal or another room, never on a hatch gap.

A notch is a piece of the room's closing (buffer out then back by CLOSE_FT) that the outline left out. It is filled only
when ALL of these hold, so the fill can never cross a wall, enter a neighbour or grow past the walls:

  * its area is at most MAX_NOTCH_SF (the measured notches are far under it; an alcove that big is a room feature);
  * no drawn wall line runs through its interior;
  * none of the room edges that bound it lie along a wall line (a wall-bounded pocket is a real cut-out);
  * it does not overlap another room's floor.

Interior holes follow the same rule (a hole bounded by no wall line: a hatch gap inside the room). Columns, chases and
other wall-bounded holes keep their drawn linework on the hole edge and stay.

    wall_index(source_dir, sheet_id, ft_per_pt) -> WallIndex | None
    fill_rows(rows, walls, fx, fy) -> list of what was filled (rows are changed in place)
"""
from __future__ import annotations

import threading
from pathlib import Path

CLOSE_FT = 3.0          # a notch is narrower than 2*CLOSE_FT (Office AE-102 strips measure about 1 to 2 ft wide)
MIN_NOTCH_SF = 0.3      # below this it is a hairline gap between drawn lines, not a notch: left as drawn
MAX_NOTCH_SF = 40.0     # one notch, filled or not; measured Office AE-102 notches are all below this
WALL_NEAR_FT = 0.7      # an outline edge this close to a wall line is on that wall (wall_boxes.ring_wall_runs near_ft)
WALLED_FRAC = 0.25      # a notch with this share of its outline edges on walls is wall-bounded, kept
CROSS_FT = 0.15         # a wall line has to enter the notch by more than this to count as crossing it
STEP_FT = 0.25


class WallIndex:
    """The sheet's wall lines (wall_boxes pipeline) in feet, with a spatial index."""

    def __init__(self, mv, mh, fx, fy):
        from shapely.geometry import LineString
        from shapely.strtree import STRtree
        self.lines = ([LineString([(m.c * fx, m.lo * fy), (m.c * fx, m.hi * fy)]) for m in mv]
                      + [LineString([(m.lo * fx, m.c * fy), (m.hi * fx, m.c * fy)]) for m in mh])
        self.tree = STRtree(self.lines) if self.lines else None

    def near(self, geom, dist):
        if self.tree is None:
            return []
        return [self.lines[i] for i in self.tree.query(geom.buffer(dist))
                if self.lines[i].distance(geom) <= dist]


def wall_index(source_dir, sheet_id: str, ft_per_pt: float):
    """The whole sheet's wall lines, or None when the sheet cannot be read (scan, no scale): the caller leaves rooms as they
    are. Kept per sheet and scale: one floor takeoff asked for it three times, ~6 s each (live 2026-10-29, Office Building A161A)."""
    import sheet_image
    if not ft_per_pt:
        return None
    try:
        fname, _ = sheet_image._parse_key(sheet_id)
        st = (Path(source_dir) / Path(fname).name).stat()
    except (OSError, ValueError):
        return _wall_index(source_dir, sheet_id, ft_per_pt)
    key = (str(source_dir), sheet_id, st.st_mtime_ns, st.st_size, float(ft_per_pt))
    with _WALLS_GUARD:
        lock = _WALLS_LOCKS.setdefault(key, threading.Lock())
    with lock:      # a second caller waits for the first one's build instead of building it again
        if key not in _WALLS:
            _WALLS[key] = _wall_index(source_dir, sheet_id, ft_per_pt)
            while len(_WALLS) > 6:
                _WALLS.pop(next(iter(_WALLS)))
        return _WALLS[key]


_WALLS: dict = {}
_WALLS_LOCKS: dict = {}
_WALLS_GUARD = threading.Lock()


def _wall_index(source_dir, sheet_id: str, ft_per_pt: float):
    import sheet_image
    import wall_boxes
    try:
        tiles = []
        for i in range(2):
            for j in range(2):
                crop = (max(0.0, i / 2 - 0.02), max(0.0, j / 2 - 0.02), min(1.0, (i + 1) / 2 + 0.02), min(1.0, (j + 1) / 2 + 0.02))
                d = sheet_image.extract_sheet_vectors(source_dir, sheet_id, crop=crop)
                d["ft_per_pt"] = ft_per_pt
                tiles.append(d)
        mv, mh, fx, fy, meta = wall_boxes.wall_lines(tiles)
    except (FileNotFoundError, IndexError, ValueError, OSError):
        return None
    if meta.get("status") or not (mv or mh):
        return None
    return WallIndex(mv, mh, fx, fy), fx, fy


def fill_sheet_rows(source_dir, sheet_id: str, rows: list, ft_per_pt: float) -> list:
    """wall_index + fill_rows for one sheet; [] (rows untouched) when the sheet's walls cannot be read."""
    if not rows or not ft_per_pt:
        return []
    got = wall_index(source_dir, sheet_id, ft_per_pt)
    if got is None:
        return []
    widx, fx, fy = got
    return fill_rows(rows, widx, fx, fy)


def _samples(line, step):
    from shapely.geometry import MultiLineString
    parts = list(line.geoms) if isinstance(line, MultiLineString) or hasattr(line, "geoms") else [line]
    out = []
    for p in parts:
        if p.geom_type not in ("LineString", "LinearRing") or p.length <= 0:
            continue
        n = max(1, int(p.length / step))
        out += [p.interpolate((k + 0.5) / n, normalized=True) for k in range(n)]
    return out


def _walled_share(walls, edge_geom) -> float:
    pts = _samples(edge_geom, STEP_FT)
    if not pts:
        return 1.0     # nothing to judge by: treat as walled, i.e. leave it
    near = sum(1 for p in pts if walls.near(p, WALL_NEAR_FT))
    return near / len(pts)


def _polys(g):
    return [g] if g.geom_type == "Polygon" else [p for part in getattr(g, "geoms", []) for p in _polys(part)]


def fill_polygon(poly, walls, others, *, close_ft=CLOSE_FT, max_sf=MAX_NOTCH_SF, trace=None):
    """(filled polygon, [{"kind","sf","at"}]) for one room polygon in feet. ``others`` = the other rooms' polygons."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    filled = []
    cur = poly
    if not cur.is_valid:
        return poly, filled
    ext = Polygon(cur.exterior)      # holes are judged on their own below
    closed = ext.buffer(close_ft, join_style=2).buffer(-close_ft, join_style=2)
    cand = [("notch", a) for a in _polys(closed.difference(ext)) if a.area > 0.05]
    cand += [("hole", Polygon(r)) for r in cur.interiors]
    others_u = unary_union(others) if others else None
    take = []
    for kind, a in cand:
        sf = a.area
        why = None
        if sf > max_sf or sf < MIN_NOTCH_SF:
            why = "size"
        if why:
            if trace is not None:
                trace.append((kind, round(sf, 2), why))
            continue
        if kind == "notch":
            # the outline edges that bound it, and nothing else
            edge = cur.exterior.intersection(a.buffer(0.2))
        else:
            edge = a.exterior
        inner = a.buffer(-CROSS_FT)
        if _walled_share(walls, edge) >= WALLED_FRAC:
            why = "wall-bounded"
        elif not inner.is_empty and any(l.intersects(inner) for l in walls.near(inner, 0.0)):
            why = "wall crosses"
        elif others_u is not None and a.buffer(-0.05).intersects(others_u):
            why = "neighbour"
        if why:
            if trace is not None:
                trace.append((kind, round(sf, 2), why))
            continue
        take.append((kind, a))
    if not take:
        return poly, filled
    out = unary_union([cur] + [a for k, a in take])
    out = max(_polys(out), key=lambda p: p.area) if not out.is_empty else cur
    for k, a in take:
        c = a.representative_point()
        filled.append({"kind": k, "sf": round(a.area, 2), "at_ft": [round(c.x, 1), round(c.y, 1)]})
    return out, filled


def fill_rows(rows: list, widx, fx: float, fy: float, trace=None) -> list:
    """Fill notches and holes in floor-model rows (verts_norm / holes_norm, normalized) in place -> what was filled,
    per room. A row that cannot be read, or whose fill would not make a clean polygon, is left as the model returned it."""
    from shapely.geometry import Polygon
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
        new, filled = fill_polygon(p, widx, others, trace=None if trace is None else trace.setdefault(k, []))
        if not filled or not new.is_valid or new.area < p.area:
            continue
        # snap to the stored 6-place grid in the normalized frame, so what is measured is what is stored
        import shapely
        from shapely import affinity
        snapped = shapely.set_precision(affinity.scale(new, 1 / fx, 1 / fy, origin=(0, 0)), 1e-6)
        parts = _polys(snapped)
        if not parts:
            continue
        snapped = max(parts, key=lambda g: g.area)
        ext = [[round(x, 6), round(y, 6)] for x, y in list(snapped.exterior.coords)[:-1]]
        holes = [[[round(x, 6), round(y, 6)] for x, y in list(i.coords)[:-1]] for i in snapped.interiors]
        back = Polygon([(x * fx, y * fy) for x, y in ext], [[(x * fx, y * fy) for x, y in h] for h in holes])
        if not back.is_valid or back.area < p.area:
            continue
        r["verts_norm"] = ext
        if holes:
            r["holes_norm"] = holes
        else:
            r.pop("holes_norm", None)
        gained = round(new.area - p.area, 1)
        if r.get("area_sf_model"):
            r["area_sf_model"] = round(float(r["area_sf_model"]) + gained, 2)
        r["note"] = ((r.get("note") + "; ") if r.get("note") else "") + (
            f"{len(filled)} notch/hole{'s' if len(filled) != 1 else ''} on no wall filled (+{gained} SF): the outline followed hatch gaps")
        report.append({"index": r.get("index"), "filled": filled, "sf": gained})
    return report
