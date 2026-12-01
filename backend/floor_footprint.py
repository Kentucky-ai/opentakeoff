"""The building's footprint on a sheet, read from its own walls: floor outside every footprint is not this job's floor.

Live 2026-10-20, Sierra Trading Post A8.1: the floor model proposed pieces past the building, a dumpster pad (34.6 SF)
in the yard beyond the host building's north wall, a 48 SF piece and the 522 SF bay between that wall and the store,
open to the east, and base was then derived around them. floor_review's 'detached' check missed them because they touch
the building's shape group, and floor_outside only cuts edges back to an exterior wall, never a whole room.

The footprint, once per sheet:

  1. the sheet's wall lines, the one wall pipeline every consumer shares (wall_boxes.wall_lines via
     floor_notches.wall_index: heavy strokes, paired thin runs, the wall network, door gaps up to wall_boxes.GAP_MAX_FT
     bridged, free-standing counters demoted), each widened by CLOSE_FT so lines that stop short of a corner still meet;
  2. each connected network with its holes filled (the rooms, a courtyard) and shrunk back by CLOSE_FT is a candidate;
     a network spanning FRAME_SPAN of the page both ways is the sheet's border and title block, not a building;
  3. the footprints are the candidates of at least max(MIN_FOOTPRINT_SF, KEEP_FRAC x the largest): several when a sheet
     draws more than one building or the same plan twice (Hotel A1.5), never a truck, a dumpster or a tag box.
  When the wall lines give no reliable footprint, the sheet's wall-weight strokes (floor_outside.Beyond, every
  direction, no hatch-free test) are tried the same way: Restaurant A110 draws its exterior wall too light for the wall
  pipeline and closes from its strokes.

A footprint is used only when it is reliable, otherwise nothing is flagged or dropped:
  * the sheet has no match line (a partial plan reaches the cut with no exterior wall);
  * at least MIN_INSIDE_SHARE of the sheet's floor area lies inside the footprints. An exterior opening wider than the
    bridged gap (a storefront drawn light) lets the outside in and leaves the rooms outside: Ice Cream Shop A115 and Coffee Shop A-1.0
    read 2% and 19% and are left alone; Sierra A8.1 reads 98%.

Deterministic, no model call. Feet on the sheet (page fractions x fx, fy) unless named _norm.

    sheet_footprints(source_dir, sheet_id, ft_per_pt, floor_polys_norm, words) -> Footprints | None
    drop_sheet_rows(project_dir, sheet_id, rows, ft_per_pt) -> report (rows changed in place)
"""
from __future__ import annotations

import functools
import re
from pathlib import Path

CLOSE_FT = 1.5             # wall lines this close meet (a corner drawn short, a jamb stub); wider gaps are openings
FRAME_SPAN = 0.85          # a network this wide AND tall (share of the page) is the sheet border with its title block
MIN_FOOTPRINT_SF = 150.0   # a smaller enclosure is a dumpster, a tag box or a column, never a building
KEEP_FRAC = 0.05           # ...and so is one under this share of the largest footprint (the truck drawn at the dock)
MIN_INSIDE_SHARE = 0.8     # the footprints must hold this share of the sheet's floor area, or they are not the building
OUTSIDE_FLAG = 0.5         # floor_review: a shape with more than this share of its area outside every footprint
OUTSIDE_DROP = 0.95        # the floor model cleanup: a room this far outside is dropped before it is proposed
MATCH_LINE = re.compile(r"^MATCH\s*-?\s*LINE", re.I)


def candidates(lines, fx: float, fy: float) -> list:
    """Footprint candidates (Polygons, feet) from wall lines (LineStrings, feet), the sheet frame left out, largest first."""
    import shapely
    from shapely.geometry import Polygon
    if not lines:
        return []
    walls = shapely.union_all(shapely.buffer(list(lines), CLOSE_FT, cap_style="square", join_style="mitre"))
    out = []
    for p in getattr(walls, "geoms", [walls]):
        if p.geom_type != "Polygon" or p.is_empty:
            continue
        x0, y0, x1, y1 = p.bounds
        if x1 - x0 >= FRAME_SPAN * fx and y1 - y0 >= FRAME_SPAN * fy:
            continue
        f = Polygon(p.exterior).buffer(-CLOSE_FT, join_style="mitre")
        for g in getattr(f, "geoms", [f]):
            if g.geom_type == "Polygon" and not g.is_empty:
                out.append(g)
    return sorted(out, key=lambda g: -g.area)


def keep(cands: list) -> list:
    """The candidates that are buildings (step 3)."""
    if not cands:
        return []
    floor = max(MIN_FOOTPRINT_SF, KEEP_FRAC * cands[0].area)
    return [g for g in cands if g.area >= floor]


def has_match_line(words) -> bool:
    texts = [str(w.get("text") or "").strip().upper() for w in words or []]
    return any(MATCH_LINE.match(t) or (t == "MATCH" and i + 1 < len(texts) and texts[i + 1].startswith("LINE"))
               for i, t in enumerate(texts))


class Footprints:
    """The sheet's building footprints (feet) and how to ask what share of a floor shape lies outside all of them."""

    def __init__(self, polys, fx: float, fy: float, source: str):
        from shapely.ops import unary_union
        from shapely.prepared import prep
        self.polys, self.fx, self.fy, self.source = polys, fx, fy, source
        self.union = unary_union(polys)
        self._prep = prep(self.union)

    def outside(self, poly) -> float:
        """Share of a polygon (feet) outside every footprint, 0..1."""
        if poly is None or poly.is_empty or poly.area <= 0:
            return 0.0
        if self._prep.contains(poly):
            return 0.0
        return max(0.0, min(1.0, poly.difference(self.union).area / poly.area))

    def outside_norm(self, verts_norm, holes_norm=None) -> float:
        g = to_feet(verts_norm, holes_norm, self.fx, self.fy)
        return self.outside(g) if g is not None else 0.0

    def norm(self) -> list:
        """The footprints as rings in page fractions (for an overlay)."""
        return [[[x / self.fx, y / self.fy] for x, y in list(p.exterior.coords)[:-1]] for p in self.polys]


def to_feet(verts_norm, holes_norm, fx: float, fy: float):
    from shapely.geometry import Polygon
    try:
        g = Polygon([(x * fx, y * fy) for x, y in verts_norm or []],
                    [[(x * fx, y * fy) for x, y in h] for h in holes_norm or [] if len(h) >= 3]).buffer(0)
    except (TypeError, ValueError):
        return None
    return None if g.is_empty else g


TIERS = ("wall_lines", "wall_strokes")


@functools.lru_cache(maxsize=8)
def _tier(path: str, mtime_ns: int, sheet_id: str, ft_per_pt: float, tier: str) -> tuple:
    """(fx, fy, candidates) of one tier for the sheet, cached per source file version (the review and the cleanup of one
    sheet read it once)."""
    from shapely.geometry import LineString
    import sheet_image
    source_dir = Path(path).parent
    w, h, _rot = sheet_image.sheet_page_pt(source_dir, sheet_id)
    fx, fy = w * ft_per_pt, h * ft_per_pt
    if tier == "wall_lines":
        import floor_notches
        got = floor_notches.wall_index(source_dir, sheet_id, ft_per_pt)
        return fx, fy, (candidates(got[0].lines, fx, fy) if got is not None else [])
    import floor_outside
    beyond = floor_outside.Beyond(source_dir, sheet_id, fx, fy)
    return fx, fy, candidates([LineString([(a, b), (c, d)]) for a, b, c, d in beyond.segs], fx, fy)


def sheet_footprints(source_dir, sheet_id: str, ft_per_pt: float, floor_polys_norm: list, words=None):
    """The sheet's reliable footprints for its floor shapes (rings in page fractions, holes ignored), or None."""
    import canvas_export
    if not ft_per_pt or not floor_polys_norm or has_match_line(words):
        return None
    fname, _page = canvas_export._parse_key(sheet_id)
    path = Path(source_dir) / Path(fname).name
    for tier in TIERS:
        try:
            fx, fy, cands = _tier(str(path), path.stat().st_mtime_ns, sheet_id, float(ft_per_pt), tier)
        except (FileNotFoundError, IndexError, ValueError, OSError):
            return None
        polys = keep(cands)
        if not polys:
            continue
        floors = [g for v in floor_polys_norm if len(v or []) >= 3 and (g := to_feet(v, None, fx, fy)) is not None]
        total = sum(g.area for g in floors)
        if total <= 0:
            return None
        fp = Footprints(polys, fx, fy, tier)
        if sum(g.area * (1.0 - fp.outside(g)) for g in floors) >= MIN_INSIDE_SHARE * total:
            return fp
    return None


def drop_rows(rows: list, fp: "Footprints", tags: list) -> list:
    """Drop floor-model rows (verts_norm / holes_norm) lying wholly outside every footprint, in place -> report. A row
    holding one of the sheet's room tags is left for floor_review to flag (the plan names it a room; Sierra A8.1's
    EGRESS HALL 115 tag sits out in the bay with a leader to the corridor): never dropped unseen."""
    from shapely.geometry import Point
    report, kept = [], []
    for r in rows:
        g = to_feet(r.get("verts_norm"), r.get("holes_norm"), fp.fx, fp.fy)
        share = fp.outside(g) if g is not None else 0.0
        tagged = g is not None and any(g.contains(Point(t["x"] * fp.fx, t["y"] * fp.fy)) for t in tags or [])
        if share < OUTSIDE_DROP or tagged:
            kept.append(r)
            continue
        sf = round(float(r.get("area_sf_model") or g.area), 1)
        report.append({"index": r.get("index"), "sf": sf, "outside": round(share, 3),
                       "why": "outside the building: no exterior wall encloses it (a yard, a dock apron, a pad or a "
                              "bay of a building the plan does not close); not floor of this job"})
    rows[:] = kept
    return report


def drop_sheet_rows(project_dir, sheet_id: str, rows: list, ft_per_pt: float) -> list:
    """drop_rows for one sheet of a project; [] (rows untouched) without a reliable footprint. A single row (a clicked
    room) is never judged alone: its own area cannot show the footprint holds the floor."""
    import floor_model_check
    if len(rows) < 2 or not ft_per_pt:
        return []
    project_dir = Path(project_dir)
    words = floor_model_check.native_words(project_dir / "source", sheet_id)
    fp = sheet_footprints(project_dir / "source", sheet_id, ft_per_pt, [r.get("verts_norm") for r in rows], words)
    if fp is None:
        return []
    index = floor_model_check.sheet_index(project_dir, sheet_id)
    tags = (index or ([], [], {}))[0]
    return drop_rows(rows, fp, tags)
