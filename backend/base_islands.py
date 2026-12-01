"""The wall faces inside a room that its floor outline does not show: free-standing columns, piers and chases.

Base runs on every wall face of a room, and a column standing in the floor has faces all round (live 2026-11-06, Coffee Shop
A601: the dining room's PT-3 column enclosures carry FTB-1 tile base, about 13 LF each, and derive_base followed only
the outer ring, FTB-1 166 LF against the estimator's 204). A floor ring that goes AROUND an attached pier already has
those faces; an island inside the ring needs its own closed run.

An island is found from the sheet's own ink, never guessed:
  core    a solid (non-white) wall fill lying wholly inside the room, clear of its outline (wall_fills.wall_polygons: the
          sheet's poché, without text blocks and arrowheads), no bigger than a column.
  shell   the figures drawn around that core (furring and casing drawn as white or grey fills, closed outlines), joined
          while they touch it: the face the base sits on. A floor hole the outline carries around the core wins: that is
          the outline someone already drew.
An island that reaches the room's outline (an attached pier) or grows past ISLAND_MAX_SF is not one.
Everything is in feet on the sheet (page points x ft_per_pt) unless named _norm.
"""
from __future__ import annotations

from pathlib import Path

CORE_SF = (0.2, 16.0)         # a column's poché: bigger than a glyph, no bigger than a 4 ft square
ISLAND_MAX_SF = 60.0          # a column enclosure; bigger is a room inside the room, not an island
EDGE_CLEAR_FT = 0.5           # an island this close to the room's outline is attached to its wall
TOUCH_FT = 0.04               # figures this close are one drawing (half a point at 1/4")
SIMPLIFY_FT = 0.02

_CACHE: dict = {}
_CACHE_MAX = 8


def sheet_figures(source_dir: Path, sheet_id: str, ft_per_pt: float) -> dict | None:
    """The sheet's poché (`dark`) and every filled or closed figure (`shells`), shapely polygons in feet with an STRtree
    each, read once per (file, sheet, scale). None when the sheet cannot be read."""
    import shapely
    from shapely import affinity
    from shapely.geometry import Polygon
    from shapely.validation import make_valid
    import sheet_image
    import wall_fills
    from canvas_export import _parse_key
    try:
        st = (Path(source_dir) / Path(_parse_key(sheet_id)[0]).name).stat()
    except (OSError, TypeError, ValueError):
        return None
    key = (str(Path(source_dir).resolve()), sheet_id, st.st_mtime_ns, round(float(ft_per_pt), 9))
    if key in _CACHE:
        return _CACHE[key]
    try:
        ink = sheet_image.extract_sheet_ink(source_dir, sheet_id)
    except (FileNotFoundError, IndexError, ValueError):
        return None
    feet = lambda g: affinity.scale(g, ft_per_pt, ft_per_pt, origin=(0, 0))  # noqa: E731
    dark = [feet(g) for g in wall_fills.wall_polygons(ink, ft_per_pt)[0]]
    shells, poche = [], []
    for sp, pts in wall_fills._figures(ink):
        if len(pts) < 4 or not (sp.get("filled") or sp.get("closed") or sp.get("flags", 0) & wall_fills.SEG_FILLONLY):
            continue
        g = Polygon(pts)
        if not g.is_valid:
            g = make_valid(g)
        g = feet(g)
        if g.is_empty or g.area <= 0:
            continue
        if wall_fills.has_visible_fill(sp):
            poche.append(g)         # every solid fill: a thick wall's poché is not a text block to a probe beside it
        if g.area <= ISLAND_MAX_SF:
            shells.append(g)
    out = {"dark": dark, "dark_tree": shapely.STRtree(dark) if dark else None,
           "poche": poche, "poche_tree": shapely.STRtree(poche) if poche else None,
           "shells": shells, "shell_tree": shapely.STRtree(shells) if shells else None}
    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = out
    return out


def poche_at(figs: dict | None, x: float, y: float) -> bool:
    """Is the point (feet) inside the sheet's solid wall poché?"""
    if not figs or figs["poche_tree"] is None:
        return False
    from shapely.geometry import Point
    p = Point(x, y)
    return any(figs["poche"][i].contains(p) for i in figs["poche_tree"].query(p))


def _outer(g):
    """The biggest polygon of a geometry."""
    parts = list(getattr(g, "geoms", [g]))
    parts = [q for q in parts if q.geom_type == "Polygon" and not q.is_empty]
    return max(parts, key=lambda q: q.area) if parts else None


def islands(figs: dict | None, ring_ft: list, holes_ft: list | None = None) -> list[list]:
    """Closed rings (feet, first point repeated) of the free-standing wall bodies inside a room ring."""
    if not figs or figs["dark_tree"] is None or len(ring_ft) < 3:
        return []
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    room = Polygon(ring_ft).buffer(0)
    if room.is_empty:
        return []
    clear = room.buffer(-EDGE_CLEAR_FT, join_style=2)
    holes = []
    for h in holes_ft or []:
        try:
            hp = Polygon(h).buffer(0)
        except (TypeError, ValueError):
            continue
        if not hp.is_empty:
            holes.append(hp)
    found: list = []
    for i in figs["dark_tree"].query(clear):
        core = figs["dark"][i]
        if not (CORE_SF[0] <= core.area <= CORE_SF[1]) or not clear.contains(core):
            continue
        if any(f.intersects(core) for f in found):
            continue                                    # one island, several poché pieces
        hole = next((h for h in holes if h.intersects(core)), None)
        if hole is not None:
            isl = hole
        else:
            isl = core
            for _ in range(8):                          # the figures drawn around the core, while they touch it
                reach = isl.buffer(TOUCH_FT)
                near = [figs["shells"][j] for j in (figs["shell_tree"].query(reach) if figs["shell_tree"] is not None else [])]
                near = [g for g in near if g.intersects(reach)]
                grown = unary_union([isl] + near).buffer(TOUCH_FT, join_style=2).buffer(-TOUCH_FT, join_style=2)
                grown = _outer(grown)
                if grown is None or grown.area <= isl.area + 1e-6:
                    break
                isl = Polygon(grown.exterior)
                if isl.area > ISLAND_MAX_SF:
                    break
        if isl.area > ISLAND_MAX_SF or not clear.contains(isl):
            continue                                    # attached to the room's wall, or a room inside the room
        found.append(isl)
    out = []
    for isl in found:
        g = Polygon(isl.exterior).simplify(SIMPLIFY_FT)
        pts = [list(p) for p in g.exterior.coords]
        if len(pts) >= 4:
            out.append(pts)
    return out
