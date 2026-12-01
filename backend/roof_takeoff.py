"""Roof takeoff from a roof plan's own vectors: deterministic, no model call. Withholding is an answer.

Live 2026-10-27 (owner: plumbing, electrical, roof and framing takeoffs "working" by morning, fast replies, deterministic
code first). OTP had no roof takeoff: a roof ask ran the general model loop, which hand-copied facet corners into
propose_floor_from_walls and verified nothing.

Two roofs, one reader:

1. LOW-SLOPE (membrane, "1/4" PER FOOT", parapets, crickets, drains). The roof field is the largest closed face of one
   stroke pen on the sheet (snapped endpoints, collinear gaps bridged, then polygonized). When a second loop of the same pen
   rings it a few inches to a few feet outside, that ring is the parapet: parapet LF is the field's own perimeter (inner
   face) and its thickness is ring area / ring length. Other closed areas of that pen outside the field (canopies, mansards,
   standing-seam awnings) are reported as separate roof areas in plan SF; their slope is not on a low-slope plan, so their
   sloped SF is withheld. Drains, overflows, scuppers, downspouts, crickets, curbs, RTUs and walk pads are counted from short
   text tags on the plan, and from keynote hexagon tags when the sheet's KEY NOTES name them (a keynote tag can point at
   several items: those counts are TAGS, said so). Real sheet, 2026-10-27: a restaurant conversion's A3.1 (1/4" = 1'-0",
   single-ply membrane in a parapet ring, Berridge standing-seam canopies, gutters/downspouts, no roof drains).

2. PITCHED (hip / gable / valley). The faces of the roof pen are planes; each one falls in one of the four directions square
   to the building (rotated with its longest outline edge). Every outline edge is an eave (level, z = 0) or a rake (runs
   downslope); every shared edge is continuous; a depth-first search with those local checks finds the assignment, and it
   must be unique or nothing is typed. Edge type then comes from heights: level + convex = ridge, sloped + convex = hip,
   concave = valley, outline z = 0 = eave, sloped outline = rake, against a face left out as a wall (a flat parapet roof) =
   headwall / sidewall. The direction solve does not need the pitch; true lengths of hips, valleys and rakes and the sloped
   SF (plan x sec theta) do, so without a readable "x/12" (SHX stroke lettering is not text) they are withheld until a pitch
   is given. Ported and generalized from the owner's standalone roof solver (extract.py, snapfaces.py, solve.py,
   model.py, 2026-10-26), which on a residential metal-roof set's A-1.4 at 4/12 matched a commercial roof report: ridge
   111.42/111.47, hip 112.72/112.73, valley 55.09/55.09, rake 89.03/89.00 LF. That code hard-coded the pen, regions and the
   parapet box; here the pen is chosen by trial and the wall face is found by trial.

Live evidence 2026-10-27 (keys written by eye from the vectors before the first run):
- restaurant A3.1 (low-slope): field 5,703.97 SF plan vs key 5,712.3 (the inside-parapet polygon; -8.4 SF is a stone tower
  box drawn in the parapet pen across the vestibule corner), perimeter 326.75 / 326.74 LF, parapet 325.05 LF + 1.70 LF of
  edge, 1'-0" thick (key 1'-0"); standing-seam canopies 298.8 / ~298, 803.3 / ~816, 124.5 / ~121, 103.8 / ~121 SF plan;
  keynote tags crickets 5/5, gutter downspouts 6/6, existing downspouts 3/3, walk pads 6/6, vents 3/3, ladder 1/1; no roof
  drains (none drawn: edge drainage). 0.6 s.
- residential A-1.4 (pitched, 4/12 given): ridge 111.42, hip 112.72, valley 55.09, rake 89.03 LF, 4,418.60 SF sloped,
  identical to the standalone solver and within 0.05 LF of the roof report (porch not drawn: not taken). 1.6 s.

Coordinates: points (pt) in UNROTATED page space internally; every polygon handed back is in visual-frame page fractions
(origin top-left), the frame the canvas and verts_norm use.
"""
from __future__ import annotations

import collections
import itertools
import math
import re

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import polygonize, unary_union

SNAP_PT = 1.5                 # endpoints this close are one point (~1" at 1/4" = 1'-0")
GAP_FT = 1.5                  # a collinear gap this short between two dangling ends is a break line, bridged
MIN_FIELD_SF = 300.0          # a low-slope field smaller than this is a curb, a tag box or a detail
MIN_AREA_SF = 40.0            # another roof area smaller than this is a curb or equipment
PARAPET_FT = (0.2, 3.0)       # a ring of the same pen this thick around the field is the parapet
MIN_FACE_SF = 4.0             # pitched faces smaller than this are dropped (leader loops, tag boxes)
MAX_PEN_SEGS = 6000
RIDGE_BAND_FT = 1.5           # a ridge vent / cap band this wide between two gable planes is still one ridge
PANEL_STRIPS = 5              # a panel roof outside the field shows at least this many seam strips
MAX_SOLUTIONS = 2             # the pitched solve stops at the second valid assignment: ambiguous = withheld
Z_TOL = 3.0                   # plane heights (pt of run) agree within drafting drift (a ridge 1 pt off level = 2 pt)

_SCALE = re.compile(r"(\d+(?:\s*-?\s*\d+/\d+)?|\d+/\d+)\s*(?:\"|”|'')\s*=\s*1\s*['’]\s*-?\s*0\s*(?:\"|”)?", re.I)
_PITCH = re.compile(r"\b(\d{1,2}(?:\.\d+)?)\s*(?:/|:|\bIN\b)\s*12\b")
_LOW = re.compile(r"(1/8|1/4|3/8|1/2)\s*(?:\"|”|IN\.?|INCH)?\s*(?:PER\s+(?:FOOT|FT\.?)|/\s*(?:FT|FOOT)\b|:\s*12\b|/\s*12\b)", re.I)

# what a tag or a keynote names -> the item it counts
ITEMS = (
    ("overflow drain", re.compile(r"\b(OVERFLOW\s+(ROOF\s+)?DRAINS?|O\.?D\.?|OFD|ORD)\b", re.I)),
    ("roof drain", re.compile(r"\b(ROOF\s+DRAINS?|R\.?D\.?|PRIMARY\s+DRAINS?)\b", re.I)),
    ("scupper", re.compile(r"\bSCUPPERS?\b", re.I)),
    ("downspout", re.compile(r"\b(DOWNSPOUTS?|D\.?S\.?|LEADERS?)\b", re.I)),
    ("gutter", re.compile(r"\bGUTTERS?\b", re.I)),
    ("cricket", re.compile(r"\bCRICKETS?\b", re.I)),
    ("curb / RTU", re.compile(r"\b(RTU-?\s?\d*|CURBS?|ROOF\s*TOP\s+UNITS?|ROOFTOP\s+CURB)\b", re.I)),
    ("walk pad", re.compile(r"\bWALK\s*PADS?\b", re.I)),
    # a reroof labels the vents it works around as "EXISTING VENT / PENETRATION" (roofing trade check, 2026-11-21)
    ("roof vent / jack", re.compile(r"\b(ROOF\s+VENTS?|VENT\s+PIPES?|ROOF\s+JACKS?|VTR|EXISTING\s+VENTS?|"
                                    r"VENT\s+PENETRATIONS?)\b", re.I)),
    ("roof hatch / ladder", re.compile(r"\b(ROOF\s+HATCH|ROOF\s+LADDER|R\.?H\.?)\b", re.I)),
)


# ----------------------------------------------------------------------------------------------------------------- read
def read_scale(page) -> dict:
    """pt per ft from the sheet's printed scale: the one nearest a ROOF PLAN title, else the only scale printed."""
    lines = _lines(page)
    found = []
    for (x0, y0, x1, y1), t in lines:
        for m in _SCALE.finditer(t):
            inch = _inches(m.group(1))
            if inch:
                found.append(((x0 + x1) / 2, (y0 + y1) / 2, inch * 72.0, t.strip()))
    if not found:
        return {"pt_per_ft": None, "why": "no printed scale (\"x\" = 1'-0\"\") in the sheet's text"}
    titles = [((x0 + x1) / 2, (y0 + y1) / 2) for (x0, y0, x1, y1), t in lines if re.search(r"\bROOF\s+PLAN\b", t, re.I)]
    if titles:
        best = min(found, key=lambda f: min(math.dist(f[:2], c) for c in titles))
        return {"pt_per_ft": best[2], "text": best[3], "how": "printed scale nearest the ROOF PLAN title"}
    if len({round(f[2], 3) for f in found}) == 1:
        return {"pt_per_ft": found[0][2], "text": found[0][3], "how": "the only scale printed on the sheet"}
    return {"pt_per_ft": None, "why": "several different scales printed and no ROOF PLAN title to pick one"}


def _inches(s: str) -> float | None:
    s = s.strip().replace(" ", "-")
    try:
        if "/" in s:
            whole, _, frac = s.rpartition("-") if "-" in s else ("0", "", s)
            n, d = frac.split("/")
            return float(whole or 0) + float(n) / float(d)
        return float(s)
    except (ValueError, ZeroDivisionError):
        return None


def read_slopes(page) -> dict:
    """Slopes printed as live text: pitched "x/12" (only next to SLOPE / PITCH) and low-slope "1/4" PER FOOT"."""
    pitched, low = [], []
    for _, t in _lines(page):
        u = t.upper()
        for m in _LOW.finditer(u):
            low.append({"in_per_ft": _inches(m.group(1)), "text": t.strip()[:80]})
        if re.search(r"SLOPE|PITCH", u):
            for m in _PITCH.finditer(u):
                v = float(m.group(1))
                if 1.0 <= v <= 24.0:
                    pitched.append({"rise_in_12": v, "text": t.strip()[:80]})
    return {"pitched": pitched, "low": low}


def _lines(page) -> list:
    """(bbox in unrotated pt, text) per text line: pdfdoc's line bboxes are already in the unrotated frame, the same
    frame get_drawings reports."""
    import served_reading
    out = []
    for ln, t in served_reading.line_texts(*served_reading.of_page(page)):
        if t.strip():
            x0, y0, x1, y1 = ln["bbox"]
            out.append(((x0, y0, x1, y1), t))
    return out


def segments(page) -> list:
    """Stroked segments in unrotated pt: (ax, ay, bx, by, pen) with pen = (rgb, width, dashed)."""
    out = []
    for d in page.get_drawings():
        col = d.get("color")
        if col is None:
            continue
        pen = (tuple(round(v, 2) for v in col), round(d.get("width") or 0, 2), bool((d.get("dashes") or "[] 0").strip("[] 0")))
        for it in d["items"]:
            if it[0] == "l":
                out.append((it[1].x, it[1].y, it[2].x, it[2].y, pen))
            elif it[0] == "re":
                r = it[1]
                for a, b in (((r.x0, r.y0), (r.x1, r.y0)), ((r.x1, r.y0), (r.x1, r.y1)), ((r.x1, r.y1), (r.x0, r.y1)),
                             ((r.x0, r.y1), (r.x0, r.y0))):
                    out.append((*a, *b, pen))
            elif it[0] == "qu":
                q = it[1]
                pts = [q.ul, q.ur, q.lr, q.ll, q.ul]
                out.extend((a.x, a.y, b.x, b.y, pen) for a, b in zip(pts, pts[1:]))
    out += _sliver_lines(page)
    # PDF transforms (rotated pages) are already applied by get_drawings in unrotated page space
    return [s for s in out if math.dist(s[:2], s[2:4]) > 0.3]


SLIVER_PT = 0.6       # a filled path this thin is a drawn line (agent_tools._SLIVER_PT, mcp/vectors.js)


def _sliver_lines(page) -> list:
    """Linework some CAD exports draw as thin FILLED slivers with no stroke (a Revit export: the roof edges, ridge and
    rakes of a real roof plan, 2026-11-21): each axis-aligned fill-only path at most SLIVER_PT thick and at least four
    times as long becomes its centerline, the fill colour and the thickness as its pen. Without this the roof is
    invisible and the largest thing that solves is the general-notes table (roofing trade check, 2026-11-21)."""
    out = []
    for d in page.get_drawings():
        if d.get("color") is not None or d.get("fill") is None or not d.get("rect"):
            continue
        r = d["rect"]
        w, h = r.x1 - r.x0, r.y1 - r.y0
        t = min(w, h)
        if t > SLIVER_PT or max(w, h) < max(2.0, 4 * t):
            continue
        pen = (tuple(round(v, 2) for v in d["fill"]), round(max(t, 0.01), 2), False)
        if w >= h:
            out.append((r.x0, (r.y0 + r.y1) / 2, r.x1, (r.y0 + r.y1) / 2, pen))
        else:
            out.append(((r.x0 + r.x1) / 2, r.y0, (r.x0 + r.x1) / 2, r.y1, pen))
    return out


# ------------------------------------------------------------------------------------------------------------- geometry
def snap(segs: list, tol: float = SNAP_PT) -> list:
    """Endpoints within tol become one point; endpoints within tol of another segment's interior land on it (T)."""
    segs = [[[s[0], s[1]], [s[2], s[3]]] for s in segs]
    pts = [p for s in segs for p in s]
    cell = collections.defaultdict(list)
    for p in pts:
        k = (int(p[0] // tol), int(p[1] // tol))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for q in cell.get((k[0] + dx, k[1] + dy), ()):
                    if math.dist(p, q) < tol:
                        p[0], p[1] = q[0], q[1]
                        break
                else:
                    continue
                break
            else:
                continue
            break
        cell[k].append(p)
    lines = [LineString(s) for s in segs]
    from shapely.strtree import STRtree
    tree = STRtree(lines)
    for i, s in enumerate(segs):
        for p in s:
            P = Point(p)
            for j in tree.query(P.buffer(tol)):
                if j == i:
                    continue
                L = lines[j]
                dd = L.distance(P)
                if 0 < dd < tol:
                    q = L.interpolate(L.project(P))
                    p[0], p[1] = q.x, q.y
                    break
    return [s for s in segs if math.dist(*s) > 0.05]


def bridge(segs: list, gap_pt: float) -> list:
    """Join two dangling ends that face each other along one line, at most gap_pt apart (a break line / section cut)."""
    deg = collections.Counter()
    for a, b in segs:
        deg[tuple(map(lambda v: round(v, 2), a))] += 1
        deg[tuple(map(lambda v: round(v, 2), b))] += 1
    dang = []
    for a, b in segs:
        for p, q in ((a, b), (b, a)):
            if deg[tuple(round(v, 2) for v in p)] == 1:
                L = math.dist(p, q)
                dang.append((p, ((p[0] - q[0]) / L, (p[1] - q[1]) / L)))
    used, add = set(), []
    for i, (p, u) in enumerate(dang):
        if i in used:
            continue
        for j in range(i + 1, len(dang)):
            if j in used:
                continue
            q, v = dang[j]
            d = math.dist(p, q)
            if not 0 < d <= gap_pt or u[0] * v[0] + u[1] * v[1] > -0.995:
                continue
            w = ((q[0] - p[0]) / d, (q[1] - p[1]) / d)
            if w[0] * u[0] + w[1] * u[1] > 0.995:
                add.append([list(p), list(q)])
                used.update((i, j))
                break
    return segs + add


def faces(segs: list, min_area_pt2: float) -> list:
    noded = unary_union([LineString(s) for s in segs])
    return [p for p in polygonize(noded) if p.area >= min_area_pt2]


# ------------------------------------------------------------------------------------------------------------ low slope
def _on_frame(bounds: tuple, page_wh: tuple | None) -> bool:
    """A shape that spans most of the sheet or runs into its border: the sheet frame, the title block, a notes column."""
    if not page_wh:
        return False
    W, H = page_wh
    x0, y0, x1, y1 = bounds
    return x1 - x0 > 0.85 * W or y1 - y0 > 0.85 * H or x0 < 0.02 * W or y0 < 0.02 * H or x1 > 0.98 * W or y1 > 0.98 * H


_VIEW_TITLE = re.compile(r"\bPLAN\b", re.I)
_DEMO_VIEW = re.compile(r"\b(DEMO(LITION)?|EXISTING|REMOVAL)\b", re.I)


def view_titles(page) -> list:
    """(bbox, is_demolition) for each short view title naming a PLAN on the sheet (unrotated pt)."""
    return [(b, bool(_DEMO_VIEW.search(t))) for b, t in _lines(page) if len(t) <= 60 and _VIEW_TITLE.search(t)]


def in_demolition_view(poly, titles: list | None) -> bool:
    """True when the view title nearest the shape is a demolition / existing plan's (a reroof sheet draws the same roof
    twice: the new ROOF PLAN and the ROOF DEMOLITION PLAN; the takeoff is the new one)."""
    if not titles:
        return False
    from shapely.geometry import box
    near = min(titles, key=lambda t: poly.distance(box(*t[0])))
    return near[1]


def gable_halves(field: Polygon, others: list, pt_per_ft: float) -> dict | None:
    """A rectangular gable drawn as its two planes either side of a ridge band (a ridge vent or cap drawn as a double
    line, up to RIDGE_BAND_FT wide), which the plane solve cannot join: two halves of near equal area that close into
    one rectangle, split along its long side. Returns the outline, the other half and the rectangle's sides (pt)."""
    for g in others:
        gap = field.distance(g)
        if gap > RIDGE_BAND_FT * pt_per_ft:
            continue
        e = gap / 2 + 0.5
        u = unary_union([field.buffer(e, join_style=2), g.buffer(e, join_style=2)]).buffer(-e, join_style=2)
        if u.geom_type != "Polygon" or abs(field.area - g.area) > 0.1 * u.area:
            continue
        rect = u.minimum_rotated_rectangle
        if u.area < 0.98 * rect.area:
            continue
        c = list(rect.exterior.coords)
        a, b = math.dist(c[0], c[1]), math.dist(c[1], c[2])
        long_, short = max(a, b), min(a, b)
        fr = list(field.minimum_rotated_rectangle.exterior.coords)
        if abs(max(math.dist(fr[0], fr[1]), math.dist(fr[1], fr[2])) - long_) > 0.02 * long_:
            continue        # split across the short side: two roofs end to end, not a gable
        return {"outline": Polygon(u.exterior), "other": g, "long": long_, "short": short}
    return None


def low_slope(segs: list, pt_per_ft: float, page_wh: tuple, titles: list | None = None) -> dict | None:
    """The best roof field over all solid pens: the largest closed face away from the sheet frame, with its parapet ring
    and the other closed roof areas of the same pen."""
    W, H = page_wh
    by_pen = collections.defaultdict(list)
    for s in segs:
        if not s[4][2]:
            by_pen[s[4]].append(s)
    best = None
    sf = pt_per_ft ** 2
    for pen, ss in by_pen.items():
        if len(ss) > MAX_PEN_SEGS or sum(math.dist(s[:2], s[2:4]) for s in ss) < 100 * pt_per_ft:
            continue
        sn = bridge(snap(ss), GAP_FT * pt_per_ft)
        fs = faces(sn, MIN_FIELD_SF * sf * 0.5)
        for f in fs:
            x0, y0, x1, y1 = f.bounds
            if _on_frame((x0, y0, x1, y1), (W, H)):
                continue            # the sheet frame, the title block
            if f.interiors and max(Polygon(r).area for r in f.interiors) > 0.5 * Polygon(f.exterior).area:
                continue            # a ring (a parapet's two faces): its hole is the field, found on its own
            field = Polygon(f.exterior)
            if field.area < MIN_FIELD_SF * sf or field.area / (field.length ** 2) < 0.02:
                continue            # too small, or a long sliver (a dimension band, a gutter)
            # the new roof plan before the demolition plan of the same roof, then the larger
            rank = (not in_demolition_view(field, titles), field.area)
            if best is None or rank > best["rank"]:
                best = {"pen": pen, "field": field, "segs": sn, "holes": len(f.interiors), "rank": rank}
    if best is None:
        return None
    field, sn = best["field"], best["segs"]
    # the parapet: walk the field's edge every foot and look straight out for a parallel stroke of the same pen
    # PARAPET_FT away (its outside face). A downspout, a tower or a break line interrupts the ring's faces, never this.
    ring = _parapet(field, sn, pt_per_ft)
    # the parapet's own band (its thickness plus a few inches) is not another roof
    near = field.buffer(((ring or {}).get("thickness_ft", 0.0) + 0.3) * pt_per_ft, join_style=2)
    small = faces(sn, 0.05 * sf)
    others = [f for f in small if not near.contains(f) and not field.buffer(1.0).contains(f)]
    groups, skipped = [], []
    if others:
        u = unary_union([o.buffer(0.6, join_style=2) for o in others]).buffer(-0.6, join_style=2)
        for g in getattr(u, "geoms", [u]):
            if g.area < MIN_AREA_SF * sf or g.geom_type != "Polygon":
                continue
            # a panel roof (standing seam, corrugated) is drawn as its seams: at least PANEL_STRIPS long thin strips.
            # A closed box with a line or two across it is equipment, a curb or a tower: reported, never proposed.
            members = [o for o in others if g.buffer(1.0).contains(o)]
            if sum(1 for o in members if _aspect(o)[0] >= 3.0) < PANEL_STRIPS:
                skipped.append(Polygon(g.exterior))
                continue
            # the roof is its seam strips: a wall's double line touching the canopy (a band much narrower than a panel,
            # straight or L-shaped, mean width 2A/P) is not roof; double seam lines (1-2 pt apart) are dropped the same
            # way and closed again by a 2.5 pt closing
            seams = sorted(2 * o.area / o.length for o in members if _aspect(o)[0] >= 3.0)
            panel = seams[len(seams) // 2]
            # ...and a tower box or curb hanging off the canopy reaches outside the seams' own rectangle
            rect = unary_union([o for o in members if _aspect(o)[0] >= 3.0]).minimum_rotated_rectangle.buffer(1.5)
            keep = [o for o in members if 2 * o.area / o.length >= 0.6 * panel and rect.contains(o)]
            u2 = unary_union([o.buffer(2.5, join_style=2) for o in keep]).buffer(-2.5, join_style=2)
            for g2 in getattr(u2, "geoms", [u2]):
                if g2.geom_type == "Polygon" and g2.area >= MIN_AREA_SF * sf:
                    groups.append(Polygon(g2.exterior))
    return {"pen": best["pen"], "field": field, "ring": ring, "holes": best["holes"], "others": groups,
            "not_roof": skipped}


def _aspect(f: Polygon) -> tuple:
    """(long / short side, short side) of the face's minimum rotated rectangle."""
    r = f.minimum_rotated_rectangle
    c = list(r.exterior.coords)
    a, b = math.dist(c[0], c[1]), math.dist(c[1], c[2])
    return max(a, b) / max(1e-6, min(a, b)), min(a, b)


def _parapet(field: Polygon, segs: list, pt_per_ft: float) -> dict | None:
    from shapely.strtree import STRtree
    lines = [LineString(s) for s in segs]
    tree = STRtree(lines)
    ext = field.exterior
    hit_lf, miss_lf, ts = 0.0, 0.0, []
    coords = list(ext.coords)
    for a, b in zip(coords, coords[1:]):
        L = math.dist(a, b)
        if L < 0.1:
            continue
        u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
        n = (-u[1], u[0])
        mid = ((a[0] + b[0]) / 2 + n[0] * 0.5, (a[1] + b[1]) / 2 + n[1] * 0.5)
        if field.contains(Point(mid)):
            n = (-n[0], -n[1])
        k = max(1, int(L / pt_per_ft))
        for i in range(k):
            f = (i + 0.5) / k
            p = (a[0] + u[0] * L * f, a[1] + u[1] * L * f)
            ray = LineString([(p[0] + n[0] * 0.3, p[1] + n[1] * 0.3),
                              (p[0] + n[0] * PARAPET_FT[1] * pt_per_ft, p[1] + n[1] * PARAPET_FT[1] * pt_per_ft)])
            best = None
            for j in tree.query(ray):
                ln = lines[j]
                c = list(ln.coords)
                dx, dy = c[1][0] - c[0][0], c[1][1] - c[0][1]
                ll = math.hypot(dx, dy)
                if ll < 1e-6 or abs(dx * u[1] - dy * u[0]) / ll > 0.05:
                    continue                                    # not parallel to this edge
                x = ray.intersection(ln)
                if x.is_empty:
                    continue
                d = Point(p).distance(x)
                if PARAPET_FT[0] * pt_per_ft <= d and (best is None or d < best):
                    best = d
            if best is None:
                miss_lf += L / k
            else:
                hit_lf += L / k
                ts.append(best / pt_per_ft)
    if not ts or hit_lf < 0.5 * (hit_lf + miss_lf):
        return None
    ts.sort()
    return {"lf": hit_lf / pt_per_ft, "edge_lf": miss_lf / pt_per_ft, "thickness_ft": ts[len(ts) // 2]}


# -------------------------------------------------------------------------------------------------------------- pitched
def _edges(f: Polygon) -> list:
    c = list(f.exterior.coords)
    return [(c[i], c[i + 1]) for i in range(len(c) - 1) if math.dist(c[i], c[i + 1]) > 0.05]


def _key(p) -> tuple:
    return (round(p[0], 1), round(p[1], 1))


def solve_planes(F: list, wall: Polygon | None = None, axis: float = 0.0) -> dict:
    """Each face's downslope direction (one of the four square to ``axis``, radians) and height offset per unit run, for
    a slope of 1 per plan unit. Unique or nothing: {"ok": False, "why"} when there is no assignment or more than one."""
    n = len(F)
    ca, sa = math.cos(axis), math.sin(axis)
    DIRS = [(ca, sa), (-ca, -sa), (-sa, ca), (sa, -ca)]
    E = {}
    for i, f in enumerate(F):
        for a, b in _edges(f):
            E.setdefault(tuple(sorted([_key(a), _key(b)])), []).append((i, a, b))
    shared = [v for v in E.values() if len(v) == 2]
    onwall = (lambda a, b: wall is not None and wall.exterior.buffer(1.0).contains(LineString([a, b])))
    outer = collections.defaultdict(list)
    for v in E.values():
        if len(v) == 1 and not onwall(v[0][1], v[0][2]):
            outer[v[0][0]].append(v[0][1:])
    nb = collections.defaultdict(list)
    for (i, a, b), (j, _, _) in shared:
        nb[i].append((j, a, b))
        nb[j].append((i, a, b))

    def local(i, di):
        """Outline edges of face i with direction di: eaves (square to di) must agree on one height offset."""
        c = None
        for a, b in outer[i]:
            t = (b[0] - a[0], b[1] - a[1])
            L = math.hypot(*t)
            dot = abs(t[0] * di[0] + t[1] * di[1]) / L
            if dot < 0.02:
                ci = -(di[0] * a[0] + di[1] * a[1])
                if c is not None and abs(c - ci) > Z_TOL:
                    return False, None
                c = ci
            elif dot <= 0.98:
                return False, None
        return True, c

    order = sorted(range(n), key=lambda i: -len(outer[i]))
    seen, q = [], []
    for s in order:            # BFS order over adjacency, best-constrained first
        if s in seen:
            continue
        q = [s]
        seen.append(s)
        while q:
            i = q.pop(0)
            for j, _, _ in nb[i]:
                if j not in seen:
                    seen.append(j)
                    q.append(j)
    order = seen
    sols = []
    d = [None] * n

    def dfs(k):
        if len(sols) >= MAX_SOLUTIONS:
            return
        if k == n:
            r = _heights(F, d, outer, shared)
            if r is not None:
                sols.append((list(d), r))
            return
        i = order[k]
        for di in DIRS:
            ok, _ = local(i, di)
            if not ok:
                continue
            good = True
            for j, a, b in nb[i]:
                if d[j] is not None:
                    Lab = math.dist(a, b)
                    if abs((di[0] - d[j][0]) * (b[0] - a[0]) + (di[1] - d[j][1]) * (b[1] - a[1])) / Lab > 0.02:
                        good = False
                        break
            if good:
                d[i] = di
                dfs(k + 1)
                d[i] = None
    dfs(0)
    if not sols:
        return {"ok": False, "why": "no plane assignment fits (every outline edge an eave or a rake, shared edges continuous)"}
    if len(sols) > 1:
        return {"ok": False, "why": "more than one plane assignment fits the linework: slopes are ambiguous"}
    return {"ok": True, "d": sols[0][0], "c": sols[0][1], "outer": outer, "shared": shared, "E": E}


def _heights(F, d, outer, shared) -> list | None:
    n = len(F)
    c = [None] * n
    for i in range(n):
        for a, b in outer[i]:
            t = (b[0] - a[0], b[1] - a[1])
            if abs(t[0] * d[i][0] + t[1] * d[i][1]) / math.hypot(*t) < 0.02:
                c[i] = -(d[i][0] * a[0] + d[i][1] * a[1])
                break
    z = (lambda p, i: d[i][0] * p[0] + d[i][1] * p[1] + c[i])
    changed = True
    while changed:
        changed = False
        for (i, a, b), (j, _, _) in shared:
            zi = (lambda p, f: d[f][0] * p[0] + d[f][1] * p[1])
            if c[i] is not None and c[j] is None:
                c[j] = c[i] + zi(a, i) - zi(a, j)
                changed = True
            elif c[j] is not None and c[i] is None:
                c[i] = c[j] + zi(a, j) - zi(a, i)
                changed = True
            elif c[i] is not None and c[j] is not None and (abs(z(a, i) - z(a, j)) > Z_TOL or abs(z(b, i) - z(b, j)) > Z_TOL):
                return None
    if any(x is None for x in c):
        return None
    for i in range(n):
        if min(z(p, i) for p in F[i].exterior.coords) < -Z_TOL:
            return None
    return c


def classify(F: list, sol: dict, wall: Polygon | None) -> list:
    """Every roof edge typed from the plane heights (slope 1 per plan unit; scale by the pitch for true lengths)."""
    d, c = sol["d"], sol["c"]
    z = (lambda p, i: d[i][0] * p[0] + d[i][1] * p[1] + c[i])
    out = []
    for v in sol["E"].values():
        i, a, b = v[0]
        dz = z(b, i) - z(a, i)
        level = abs(dz) < 0.02 * max(1.0, math.dist(a, b))
        if len(v) == 2:
            j = v[1][0]
            if d[i] == d[j] and abs(c[i] - c[j]) < 0.5:
                continue                                   # a coplanar split: not a roof edge
            rp = F[i].representative_point()
            convex = z((rp.x, rp.y), j) > z((rp.x, rp.y), i)
            typ = ("ridge" if level else "hip") if convex else "valley"
        elif wall is not None and wall.exterior.buffer(1.0).contains(LineString([a, b])):
            typ = "headwall" if level else "sidewall"
        elif level and abs(z(a, i)) < 0.5:
            typ = "eave"
        elif not level:
            typ = "rake"
        else:
            typ = "high edge"
        out.append({"type": typ, "a": a, "b": b, "plan": math.dist(a, b), "rise": abs(dz)})
    return out


def pitched(segs: list, pt_per_ft: float, page_wh: tuple | None = None, titles: list | None = None) -> dict | None:
    """Try each solid pen: its faces, grouped into connected roofs, must solve uniquely (optionally with one face left
    out as a wall). The pen whose solved roofs cover the most area wins."""
    by_pen = collections.defaultdict(list)
    for s in segs:
        if not s[4][2]:
            by_pen[s[4]].append(s)
    best = None
    sf = pt_per_ft ** 2
    _PT_FT[0] = pt_per_ft
    # a roof is often drawn in two pens (planes in one, the outline or a ridge heavier): each pen alone, then each pen
    # with every heavier pen of the same colour
    small = [k for k, v in by_pen.items() if len(v) <= 1500]
    trials = [(k,) for k in small]
    trials += [(a, b) for a in small for b in small if a[0] == b[0] and b[1] > a[1]]
    for pens in trials:
        ss = [s for k in pens for s in by_pen[k]]
        pen = pens
        if sum(math.dist(s[:2], s[2:4]) for s in ss) < 60 * pt_per_ft:
            continue
        fs = faces(snap(ss), MIN_FACE_SF * sf)
        fs = [f for f in fs if not f.interiors]
        fs = [f for f in fs if f.area / (f.length ** 2) > 0.004]      # no long slivers (a fascia double line)
        if len(fs) < 2:
            continue
        roofs = []
        for comp in _components(fs):
            if len(comp) < 2 or len(comp) > 40 or sum(f.area for f in comp) < 150 * sf:
                continue
            outline = unary_union(comp)
            if _on_frame(outline.bounds, page_wh) or in_demolition_view(outline, titles):
                continue        # a notes column's rows "solve" as planes; the demolition plan is not the new roof
            got = _solve_component(comp)
            if got:
                roofs.append(got)
        area = sum(sum(f.area for f in r["faces"]) for r in roofs)
        if roofs and (best is None or area > best["area"]):
            best = {"pen": pen, "roofs": roofs, "area": area}
    return best


def _components(fs: list, wall: Polygon | None = None) -> list:
    """Faces joined by a shared edge. With a wall: an edge in line with one of the wall's sides and touching it is a
    step between two roofs, not a join."""
    keys = [set(_key(p) for p in f.exterior.coords) for f in fs]
    parent = list(range(len(fs)))
    wall_sides = []
    if wall is not None:
        c = list(wall.exterior.coords)
        wall_sides = [LineString([c[i], c[i + 1]]) for i in range(len(c) - 1) if math.dist(c[i], c[i + 1]) > 1.0]

    def step(i, j) -> bool:
        common = fs[i].exterior.intersection(fs[j].exterior)
        if common.length < 1.0:
            return False
        segs = getattr(common, "geoms", [common])
        for sg in segs:
            if sg.length < 1.0:
                continue
            a, b = sg.coords[0], sg.coords[-1]
            for side in wall_sides:
                p, q = side.coords[0], side.coords[-1]
                L = math.dist(p, q)
                cross_a = abs((q[0] - p[0]) * (a[1] - p[1]) - (q[1] - p[1]) * (a[0] - p[0])) / L
                cross_b = abs((q[0] - p[0]) * (b[1] - p[1]) - (q[1] - p[1]) * (b[0] - p[0])) / L
                if cross_a < 1.0 and cross_b < 1.0 and (side.distance(Point(a)) < 1.0 or side.distance(Point(b)) < 1.0):
                    return True
        return False

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for i, j in itertools.combinations(range(len(fs)), 2):
        if len(keys[i] & keys[j]) >= 2 and not (wall_sides and step(i, j)):
            parent[find(i)] = find(j)
    g = collections.defaultdict(list)
    for i in range(len(fs)):
        g[find(i)].append(fs[i])
    return list(g.values())


def _axis(fs: list) -> float:
    o = unary_union(fs)
    ring = (o if o.geom_type == "Polygon" else max(o.geoms, key=lambda g: g.area)).exterior.coords
    a, b = max(zip(ring, ring[1:]), key=lambda e: math.dist(*e))
    ax = math.atan2(b[1] - a[1], b[0] - a[0]) % (math.pi / 2)
    return 0.0 if min(ax, math.pi / 2 - ax) < math.radians(1.0) else ax      # square to the sheet: exactly


def _solve_component(comp: list) -> dict | None:
    """Solve a connected group of faces as one roof; failing that, leave out a WALL and solve what is left: a flat roof
    boxed by a parapet (a face ringed by thin faces, the parapet's two lines) or, failing that, any single face."""
    ax = _axis(comp)
    sol = solve_planes(comp, None, ax)
    if sol["ok"]:
        return {"faces": comp, "wall": None, "sol": sol, "axis": ax}
    walls = []
    for f in comp:
        ring = [g for g in comp if g is not f and 2 * g.area / g.length < 1.0 * _PT_FT[0] and g.distance(f) < 0.5]
        if ring and f.exterior.intersection(unary_union(ring).buffer(0.75)).length >= 0.9 * f.length:
            walls.append(unary_union([f] + ring))
    walls += [f for f in sorted(comp, key=lambda g: g.area)]
    tries = [w for w in walls]
    # a parapet box often leaves one more non-roof face beside it (the low roof, a gap between two roofs): the box plus
    # each other face in turn
    tries += [unary_union([w, g]) for w in walls[:len(walls) - len(comp)] for g in sorted(comp, key=lambda g: g.area)
              if not w.buffer(0.5).contains(g) and g.distance(w) < 0.5]
    best = None                             # every wall that leaves a unique solve; the smallest one wins (most roof)
    for w in tries:
        if w.geom_type != "Polygon" or (best is not None and w.area >= best["wall"].area):
            continue
        wall = Polygon(w.exterior)
        rest = [g for g in comp if not wall.buffer(0.5).contains(g)]
        if len(rest) < 2:
            continue
        sol = solve_planes(rest, wall, ax)
        if sol["ok"]:
            best = {"faces": rest, "wall": wall, "sol": sol, "axis": ax}
            continue
        # the wall separates two roofs (or a step down runs on in line with one of its sides): each must solve alone
        parts = _components(rest, wall)
        if len(parts) > 1:
            solved = [solve_planes(p, wall, _axis(p)) if len(p) > 1 else {"ok": False} for p in parts]
            if all(x["ok"] for x in solved):
                best = {"faces": rest, "wall": wall, "parts": [(p, x) for p, x in zip(parts, solved)], "axis": ax}
    return best


_PT_FT = [18.0]   # pt per ft of the sheet being solved (set by pitched())


# ------------------------------------------------------------------------------------------------------------- counting
def count_tags(page, region=None) -> dict:
    """Short text tags on the plan naming roof items, and keynote hexagon tags when KEY NOTES name them."""
    lines = _lines(page)
    tags = collections.Counter()
    mentions = collections.Counter()
    for bb, t in lines:
        if region is not None and not region.contains(Point((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)):
            continue
        for name, rx in ITEMS:
            if rx.search(t):
                (tags if len(t.split()) <= 3 else mentions)[name] += 1
                break
    # keynotes: "9." then "GUTTER DOWNSPOUT ..." (or "9. GUTTER ...")
    keyed = {}
    texts = [t.strip() for _, t in lines]
    for i, t in enumerate(texts):
        m = re.match(r"^(\d{1,2})\.\s*(.*)$", t)
        if not m:
            continue
        body = m.group(2) or (texts[i + 1] if i + 1 < len(texts) else "")
        for name, rx in ITEMS:
            if rx.search(body):
                keyed[m.group(1)] = (name, body[:90])
                break
    key_tags = collections.Counter()
    if keyed:
        hexes = _small_closed(page)
        for bb, t in lines:
            n = t.strip()
            if n in keyed:
                c = Point((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)
                if region is not None and not region.contains(c):
                    continue
                if any(h.contains(c) for h in hexes):
                    key_tags[n] += 1
    return {"tags": dict(tags), "mentions": dict(mentions),
            "keynotes": [{"keynote": k, "item": v[0], "text": v[1], "tags_on_plan": key_tags.get(k, 0)}
                         for k, v in sorted(keyed.items(), key=lambda kv: int(kv[0]))]}


def _small_closed(page) -> list:
    """Bounding boxes of small line-only drawings 8-45 pt across (keynote hexagons, stacked pairs of them, diamonds)."""
    from shapely.geometry import box
    out = []
    for d in page.get_drawings():
        its = d["items"]
        if not 4 <= len(its) <= 18 or any(it[0] != "l" for it in its):
            continue
        x0, y0, x1, y1 = d["rect"]
        if 8 <= x1 - x0 <= 45 and 8 <= y1 - y0 <= 45:
            out.append(box(x0, y0, x1, y1))
    return out


# ----------------------------------------------------------------------------------------------------------- the takeoff
def takeoff_page(page, pt_per_ft: float | None = None, pitch_in_12: float | None = None) -> dict:
    """The roof takeoff of one sheet. Every quantity is either measured or listed in ``withheld`` with its reason."""
    withheld = []
    sc = read_scale(page)
    if not pt_per_ft:
        pt_per_ft = sc.get("pt_per_ft")
        scale_src = sc.get("how") and f"{sc['how']}: {sc.get('text')}"
    else:
        scale_src = "the sheet's calibrated scale"
    if not pt_per_ft:
        return {"ok": False, "why": "no scale: " + sc.get("why", "set the sheet's scale first"), "withheld": []}
    slopes = read_slopes(page)
    if pitch_in_12 is None and slopes["pitched"]:
        vals = sorted({s["rise_in_12"] for s in slopes["pitched"]})
        if len(vals) == 1:
            pitch_in_12 = vals[0]
        else:
            withheld.append({"what": "pitch", "why": f"several pitches printed ({', '.join(f'{v:g}/12' for v in vals)}); "
                                                     "which plane has which is not read"})
    import pdfdoc
    W, H = page.rect.width, page.rect.height
    if pdfdoc.rotation(page) in (90, 270):
        W, H = H, W                                        # unrotated page space
    segs = segments(page)
    titles = view_titles(page)
    sf = pt_per_ft ** 2
    rm, vw, vh = pdfdoc.rotation_matrix(page), page.rect.width, page.rect.height

    def norm(poly) -> list:
        out = []
        for x, y in list(poly.exterior.coords)[:-1]:
            p = pdfdoc.Point(x, y) * rm
            out.append([round(p.x / vw, 6), round(p.y / vh, 6)])
        return out

    res = {"ok": True, "scale": {"pt_per_ft": round(pt_per_ft, 4), "source": scale_src}, "slopes": slopes,
           "areas": [], "edges_lf": {}, "withheld": withheld}
    kind = None
    ls = None
    if not slopes["low"]:
        p = pitched(segs, pt_per_ft, (W, H), titles)
        if p:
            # two cells of a table also "solve" as a gable: a pitched read must cover at least half of what a low-slope
            # read of the same sheet would call the roof
            ls = low_slope(segs, pt_per_ft, (W, H), titles)
            if ls is not None and p["area"] < 0.5 * ls["field"].area:
                withheld.append({"what": "pitched planes", "why": f"only {p['area'] / sf:,.0f} SF of faces solve as planes "
                                                                  "beside a larger closed roof outline: read as low-slope"})
                p = None
        if p:
            kind = "pitched"
            k = (pitch_in_12 or 0) / 12.0
            sec = math.sqrt(1 + k * k)
            lf = collections.defaultdict(float)
            plan_lf = collections.defaultdict(float)
            for r in p["roofs"]:
                for fs_, sol_ in (r.get("parts") or [(r["faces"], r["sol"])]):
                    for e in classify(fs_, sol_, r["wall"]):
                        plan_lf[e["type"]] += e["plan"] / pt_per_ft
                        lf[e["type"]] += math.hypot(e["plan"], e["rise"] * k) / pt_per_ft
                for i, f in enumerate(r["faces"]):
                    a = f.area / sf
                    res["areas"].append({"kind": "roof plane", "plan_sf": round(a, 2),
                                         "sloped_sf": round(a * sec, 2) if pitch_in_12 else None, "verts_norm": norm(f)})
            res["plan_sf"] = round(sum(a["plan_sf"] for a in res["areas"]), 2)
            if pitch_in_12:
                res["pitch_in_12"] = pitch_in_12
                res["sloped_sf"] = round(res["plan_sf"] * sec, 2)
                res["edges_lf"] = {t: round(v, 2) for t, v in sorted(lf.items())}
            else:
                res["edges_lf"] = {t: round(v, 2) for t, v in sorted(plan_lf.items()) if t in ("ridge", "eave", "headwall")}
                res["edges_plan_lf"] = {t: round(v, 2) for t, v in sorted(plan_lf.items())}
                withheld.append({"what": "sloped SF, hip / valley / rake / sidewall true LF",
                                 "why": "no pitch printed as text (SHX stroke lettering is not text); give pitch_in_12"})
            res["planes"] = sum(len(r["faces"]) for r in p["roofs"])
            if any(r["wall"] is not None for r in p["roofs"]):
                res["walls_left_out"] = [round(r["wall"].area / sf, 2) for r in p["roofs"] if r["wall"] is not None]
    if kind is None:
        ls = ls or low_slope(segs, pt_per_ft, (W, H), titles)
        if ls is None:
            return {**res, "ok": False, "why": "no closed roof outline on any one pen of this sheet (scan, raster, or "
                                                "an outline drawn in broken pieces)"}
        kind = "low-slope"
        field = ls["field"]
        gable = (gable_halves(field, ls["others"] + ls["not_roof"], pt_per_ft)
                 if (pitch_in_12 and not slopes["low"]) else None)
        if gable:
            # a pitched gable read from its outline: ridge the long side, two eaves, two gable ends of two rakes each
            kind = "pitched"
            field = gable["outline"]
            ls = {**ls, "others": [g for g in ls["others"] if g is not gable["other"]], "ring": None,
                  "not_roof": [g for g in ls["not_roof"] if g is not gable["other"]]}
            sec = math.sqrt(1 + (pitch_in_12 / 12) ** 2)
            L, S = gable["long"] / pt_per_ft, gable["short"] / pt_per_ft
            res["planes"] = 2
            res["edges_plan_lf"] = {"eave": round(2 * L, 2), "rake": round(2 * S, 2), "ridge": round(L, 2)}
            res["edges_lf"] = {"eave": round(2 * L, 2), "rake": round(2 * S * sec, 2), "ridge": round(L, 2)}
            res["gable"] = {"how": "two planes of the same pitch either side of a ridge band, closing into one rectangle"}
            withheld[:] = [w for w in withheld if w["what"] != "pitched planes"]
        a = field.area / sf
        res["areas"].append({"kind": "roof (gable, 2 planes)" if gable else "roof field", "plan_sf": round(a, 2),
                             "verts_norm": norm(field), "perimeter_lf": round(field.length / pt_per_ft, 2),
                             **({"sloped_sf": round(a * sec, 2)} if gable else {})})
        res["plan_sf"] = round(a, 2)
        if slopes["low"]:
            s = max(x["in_per_ft"] or 0 for x in slopes["low"])
            res["low_slope_in_per_ft"] = s
            res["sloped_sf"] = round(a * math.sqrt(1 + (s / 12) ** 2), 2)
        elif gable:
            res["pitch_in_12"] = pitch_in_12
            res["sloped_sf"] = round(a * sec, 2)
        elif pitch_in_12:
            # a pitched roof whose planes did not solve (its ridge drawn, its planes not closed): the outline's plan SF
            # at the printed pitch is still its sloped SF when every plane has that pitch; the edges are not typed
            res["pitch_in_12"] = pitch_in_12
            res["sloped_sf"] = round(a * math.sqrt(1 + (pitch_in_12 / 12) ** 2), 2)
            withheld.append({"what": "ridge / eave / rake LF", "why": "the roof outline reads but its planes do not solve: "
                                                                     "edge types are not read; measure them on the plan"})
        res["perimeter_lf"] = round(field.length / pt_per_ft, 2)
        if gable:
            pass
        elif ls["ring"]:
            pp = ls["ring"]
            res["parapet"] = {"lf": round(pp["lf"], 2), "thickness_ft": round(pp["thickness_ft"], 2),
                              "how": "field edge with a parallel stroke of the same pen just outside it (the parapet's "
                                     "outside face), sampled every foot"}
            if pp["edge_lf"] > 0.5:
                res["parapet"]["edge_without_parapet_lf"] = round(pp["edge_lf"], 2)
        else:
            withheld.append({"what": "parapet LF", "why": "no parallel outside face of the roof pen along the field edge: "
                                                          "edge type (parapet, gravel stop, eave) not drawn as a parapet"})
        for g in ls["others"]:
            res["areas"].append({"kind": "panel roof area (seams drawn; slope not on this plan)", "plan_sf": round(g.area / sf, 2),
                                 "verts_norm": norm(g)})
        if ls["not_roof"]:
            res["closed_areas_not_read_as_roof"] = [{"plan_sf": round(g.area / sf, 2), "at_norm": norm(g)[0]}
                                                    for g in ls["not_roof"]]
        if ls["others"]:
            withheld.append({"what": "sloped SF of the other roof areas",
                             "why": "their slope is not printed on the roof plan (canopy / mansard): plan SF only"})
        region = field.buffer(4 * pt_per_ft)
        for g in ls["others"]:
            region = region.union(g.buffer(2 * pt_per_ft))
        # keynote tags sit out past the roof edge with their leaders: the plan's own footprint grown 10 ft
        res["counts"] = count_tags(page, region.buffer(10 * pt_per_ft))
        if not res["counts"]["tags"].get("roof drain") and not any(k["item"] == "roof drain" for k in res["counts"]["keynotes"]):
            res["counts"]["note"] = "no roof drain tag or keynote on the sheet: drainage reads as edge (gutters / scuppers) or is on plumbing sheets"
    res["kind"] = kind
    return res


def takeoff(source_dir, sheet_key: str, ft_per_pt: float | None = None, pitch_in_12: float | None = None) -> dict:
    """takeoff_page on a project sheet ("plans.pdf#12")."""
    import pdfdoc
    from pathlib import Path
    from canvas_export import _parse_key
    fname, page_no = _parse_key(sheet_key)
    path = Path(source_dir) / Path(fname).name
    if not path.exists():
        return {"ok": False, "why": "sheet not found in this project's plans", "withheld": []}
    doc = pdfdoc.open_pdf(path)
    try:
        if page_no >= pdfdoc.page_count(doc):
            return {"ok": False, "why": "sheet not found in this project's plans", "withheld": []}
        return takeoff_page(doc[page_no], (1.0 / ft_per_pt) if ft_per_pt else None, pitch_in_12)
    finally:
        doc.close()


# ------------------------------------------------------------------------------------------------------------ the sheet
_ROOF_TITLE = re.compile(r"\bROOF\s+PLAN\b", re.I)
_NOT_ROOF_TITLE = re.compile(r"\b(DETAILS?|FRAMING|STRUCTURAL|DRAINAGE\s+CALC|SECTIONS?|DEMO(LITION)?)\b", re.I)


def is_roof_plan_title(title: str) -> bool:
    return bool(_ROOF_TITLE.search(title or "")) and not _NOT_ROOF_TITLE.search(title or "")


def find_roof_sheet(source_dir, names: list, max_pages: int = 400) -> str | None:
    """The first page whose text prints a ROOF PLAN title within reach of a "x" = 1'-0"" scale (a sheet that only
    says REFER TO ROOF PLAN has no scale beside the words)."""
    import pdfdoc
    import served_reading
    from pathlib import Path
    seen = 0
    for name in names:
        path = Path(source_dir) / Path(name).name
        if not path.exists():
            continue
        doc = pdfdoc.open_pdf(path)
        try:
            for i in range(pdfdoc.page_count(doc)):
                page = doc[i]
                seen += 1
                if seen > max_pages:
                    return None
                if not _ROOF_TITLE.search(served_reading.plain_text(path, i)):
                    continue
                lines = _lines(page)
                titles = [b for b, t in lines if _ROOF_TITLE.search(t) and not re.search(r"REFER|SEE\s", t, re.I)]
                scales = [b for b, t in lines if _SCALE.search(t)]
                if any(math.dist((a[0], a[1]), (b[0], b[1])) < 60 for a in titles for b in scales):
                    return f"{name}#{i + 1}" if i else name
        finally:
            doc.close()
    return None


def condition_tag(kind: str) -> str:
    """One canvas condition per kind of roof area."""
    if kind.startswith("roof field"):
        return "ROOF - LOW-SLOPE FIELD"
    if kind.startswith("panel roof"):
        return "ROOF - PANEL ROOF AREA"
    return "ROOF - PLANES"
