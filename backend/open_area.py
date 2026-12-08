"""Large open areas traced from the drawing's own wall linework, deterministic, no model and no flood fill.

Live 2026-11-06 (restaurant set, A110/A601): the floor model's rooms came back bad and the assistant traced the small rooms
but refused DINING / SERVICE / DRIVE THRU / PREP KITCHEN as "one open sweep ... guesswork". An estimator traces that sweep
from the walls: the polygon sits on the innermost wall faces, crosses doors and cased openings on the wall centerline, runs
straight past windows and storefront, wraps columns, ignores casework, fixtures and hatch; then it is split where the finish
changes. This module does that from the walls the page draws:

  walls      the Plan Indexer's placed wall runs (two faces a wall's thickness apart, joined across their openings) as bands between their
             faces, plus the poché fills (wall_fills.wall_polygons). Casework, fixtures, hatch, door leaves and swings are
             never walls here, so nothing in a room can cut it.
  openings   a door or opening in a run is closed on the run's CENTERLINE; a window or storefront stays wall (the outline runs
             straight along the face). A run that stops short of another wall (a cased opening, a pass-through) is closed on
             its centerline to that wall when the gap is no wider than ``open_max_ft``.
  boundaries lines the caller gives (a transition / finish line read off the drawing, or the person's own) stop the area.
  area       the open floor reached from the seed without crossing any of that: a set operation on exact geometry, its
             every side a wall face, a closure (named, with its width) or a given boundary line.

trace() reports each side's source; a side the drawing gives no line for is listed (``closed_without_line``), never hidden.
split() cuts an outline along lines (a drawn finish line, the person's line) or along the finish plan's hatch extents
(hatch_fields: each floor pattern's own extent, read from where its lines stop).
Points are page points in the VISUAL (rotation applied) frame internally; the API is the verts_norm frame (page fractions).
"""
from __future__ import annotations

import functools
import math
import re
from pathlib import Path

from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import split as _split, unary_union

OPEN_MAX_FT = 10.0          # a wall end this close to another wall, pointing at it, is a cased opening: closed on its centerline
END_MIN_RUN_FT = 2.0        # ...only from a run at least this long (a jamb return or a stub does not close space)
CLOSE_IN = 3.0              # barrier pieces this close (half the gap) are one: a face that stops a hair short of its corner
COLUMN_MIN_IN, COLUMN_MAX_FT, COLUMN_ASPECT = 6.0, 4.0, 2.5   # an isolated fill this size and squareness is a column: wrapped
FRAME_FT = 6.0              # the search frame: the walls' extent plus this; an area touching it escaped the building
MIN_AREA_SF = 4.0
SIMPLIFY_IN = 0.5
PAIR_T_IN = (2.0, 16.0)     # two wall-pen faces this far apart are one wall
PAIR_MIN_FT = 1.0
LEAF_FT = (1.5, 4.5)       # a slanted pair this long, tied to a wall at one end only, is an open door leaf
PAIR_MIXED_MIN_FT = 6.0    # a wall-pen face paired with a lighter line: at least this long
PAIR_PARTNER_MIN_W = 0.3   # ...the lighter line at least this heavy (hatch and screened lines are lighter)
PEN_MIN_SHARE = 0.03       # wall_pens with no runs: a pen drawing this share of the lines may be the wall pen...
PEN_PAIR_MIN_FT = 40.0     # ...when its strokes pair into at least this much wall
PEN_KEEP_SHARE = 0.35      # ...and every pen pairing at least this share of the best one's length draws walls too
PAIR_RAY_MIN_FT = 4.0
THROUGH_FT = 3.0            # lines across a gap that run on this far over open floor past it are not the gap's
WINDOW_MAX_FT = 16.0        # a gap in a wall this long with lines drawn across it, the wall going on past it: a window
JOIN_IN = 12.0              # a closure end this close to a wall is tied to it
CORNER_JOIN_IN = 8.0        # two wall bands' flat ends this close (and within their thickness) meet at a corner: joined
SEAL_IN = 0.25              # closures and given lines are this wide (half each side): they bound, they take no floor
OUTSIDE_WORDS = {"DECK", "PORCH", "BREEZEWAY", "CANOPY", "COURTYARD", "TERRACE", "SIDEWALK", "PARKING", "DRIVEWAY",
                 "LANDSCAPE", "LAWN", "PLAZA", "STOOP", "PATIO", "BALCONY", "LANAI", "VERANDA"}    # printed inside an outline: it ran out of the building
FILL_THICK_IN = 30.0        # a fill's part thicker than this is a tone (screened units, a shaded background), never a wall...
FILL_CORE_MAX_SF = 25.0     # ...unless that part is column-sized: a filled column or a small solid chase still bounds
PARTITION_MAX_IN = 2.5      # a filled bar thinner than this is a toilet partition, a panel or glass, never a wall (walls are
PARTITION_MIN_FT = 2.0      # 3.5 in and up): the floor runs under it. Shorter bits are jambs and mullions and still bound


def _num(x):
    return round(float(x), 5)


@functools.lru_cache(maxsize=4)
def _sheet(path_str: str, page_no: int, mtime_ns: int, ft_per_pt: float) -> dict:
    """One page's wall evidence in the visual frame (page points), cached per file version and scale:
    {W, H, runs, fills, leaves, words, segs (N x 4), widths, curve}."""
    import numpy as np
    import pdfdoc
    import served_reading
    import sheet_image
    import wall_fills
    path = Path(path_str)
    key = path.name + f"#{page_no + 1}"
    with pdfdoc.open_pdf(path_str) as doc:
        page = doc[page_no]
        W, H = float(page.rect.width), float(page.rect.height)

    def vis(p):                         # page fractions of the visual page -> page points of the visual page
        return (float(p[0]) * W, float(p[1]) * H)

    # the walls and doors the Plan Indexer placed on this page, and its words (served: nothing is read here)
    walls = served_reading.placed(path, page_no, "walls", ft_per_pt) or {}
    read_fpp = float(walls.get("fpp") or ft_per_pt)
    runs = [{**r, "p": vis(r["p_norm"]), "q": vis(r["q_norm"]),
             "thickness_pt": float(r["thickness_in"]) / 12.0 / read_fpp}
            for r in walls.get("runs") or [] if r.get("p_norm") and r.get("q_norm")]
    try:
        doors = (served_reading.placed(path, page_no, "doors", ft_per_pt) or {}).get("doors") or []
    except served_reading.NotIndexed:   # the openings fall back to the walls' own gaps
        doors = []
    leaves = [{"hinge": vis(lf["hinge_norm"]), "ends": [vis(e) for e in lf["ends_norm"][:2]], "kind": d.get("kind") or "door",
               "tip": vis(lf["tip_norm"]) if lf.get("tip_norm") else None}
              for d in doors for lf in d.get("leaves") or [] if lf.get("hinge_norm") and len(lf.get("ends_norm") or []) >= 2]
    # no placed door read on this page (the Plan Indexer did not read it, or the account has none): the open-source door
    # reader's swings, each closed jamb to jamb (Wellington A100 unit 116, 2026-12-04: with no leaves no door was closed,
    # and one trace took in the whole unit, the patio and the storage room through their doors)
    jambs = [] if leaves else _free_door_jambs(path, page_no, W, H, ft_per_pt)
    words = []
    for w in served_reading.native_words(path, page_no):
        x0, y0, x1, y1 = w["bbox"]
        words.append((str(w["text"]), x0 * W, y0 * H, x1 * W, y1 * H))
    pv = sheet_image._page_vectors(path.parent, key, include_luminance=True)
    segs = np.asarray(pv["segs"], dtype=float).reshape(-1, 4) * np.array([W, H, W, H])
    widths = np.asarray(pv["widths"], dtype=float)
    flags = np.asarray(pv["flags"], dtype=np.int64)
    try:
        ink = sheet_image.extract_sheet_ink(path.parent, key)
        fills = [g for g in wall_fills.wall_polygons(ink, ft_per_pt)[0] if not g.is_empty]
    except Exception:   # noqa: BLE001 - a sheet with no readable fills is walls from runs only
        fills = []
    # a swing the reader passed over (Wellington A100, 2026-12-04: the bath door of each mirrored unit, its arc overlapping
    # the closet door's beside it) is read from the drawn arc itself, on a page the reader did read
    swings = drawn_swings(segs, ft_per_pt, jambs, widths) if jambs else []
    return {"W": W, "H": H, "runs": runs, "fills": fills, "leaves": leaves, "jambs": jambs, "swings": swings, "words": words,
            "segs": segs, "widths": widths,
            "curve": (flags & sheet_image.SEG_CURVE) != 0, "fillonly": (flags & sheet_image.SEG_FILLONLY) != 0,
            "lum": np.asarray(pv.get("lum") or [0] * len(widths), dtype=np.int64)}


FREE_DOOR_MIN_CONF = 0.4     # the open-source door reader's swings at or above this confidence close their openings
FREE_DOOR_FT = (1.5, 8.0)   # ...when the opening is a door's width


def _free_door_jambs(path: Path, page_no: int, W: float, H: float, fpp: float) -> list:
    """[(a, b)] page points of the visual page: each door swing the open-source door reader finds, its opening jamb to
    jamb. [] when the reader cannot run here. The reader reads in the unrotated page's frame: on a rotated page each
    jamb is turned into the visual frame (2026-12-04: nine of ten test sheets were rotated 90/270, no door was closed,
    and the traces ran out through every door)."""
    import os_reading
    import pdfdoc
    try:
        with pdfdoc.open_pdf(str(path)) as doc:
            page = doc[page_no]
            rot = int(page.rotation or 0) % 360
            u = pdfdoc.unrotated_rect(page)
            uw, uh = float(u.width), float(u.height)
            m = pdfdoc.rotation_matrix(page) if rot else None
        key = path.name if page_no == 0 else f"{path.name}#{page_no + 1}"
        got = os_reading.doors(path.parent.parent.name, key, fpp or None)
    except Exception:   # noqa: BLE001 - no Node, no packages, not a project file: the doors stay open as before
        return []

    def vis(p):
        if m is None:
            return (p[0] * W, p[1] * H)
        q = pdfdoc.Point(p[0] * uw, p[1] * uh) * m
        return (float(q.x), float(q.y))
    out = []
    for d in got.get("doors") or []:
        jl = d.get("jamb_line_norm") or []
        if len(jl) != 2 or float(d.get("confidence") or 0) < FREE_DOOR_MIN_CONF or d.get("stall"):
            continue
        a, b = vis(jl[0]), vis(jl[1])
        if FREE_DOOR_FT[0] <= math.dist(a, b) * fpp <= FREE_DOOR_FT[1]:
            out.append((a, b))
    return out


JAMB_SKEW_DEG = 25.0         # a jamb line up to this far off an axis is squared onto it (the reader's line runs corner to
                            # corner across the jambs: Wellington A100 unit 116 STORAGE 14 deg, unit 125 bedroom CL 8 deg);
                            # further off, it is a door in an angled wall and stays as read


def _square_jamb(a, b, walls_g):
    """A skewed jamb line squared onto its dominant axis, through the end that sits on a wall (else the midpoint)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    ang = math.degrees(math.atan2(abs(dy), abs(dx)))
    off = min(ang, 90.0 - ang)
    if off < 0.5 or off > JAMB_SKEW_DEG:
        return a, b
    if walls_g is not None and not walls_g.is_empty:
        pa, pb = walls_g.distance(Point(a)), walls_g.distance(Point(b))
        o = a if pa < pb else b if pb < pa else ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    else:
        o = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    if abs(dx) >= abs(dy):                     # runs across: horizontal at the anchor's y
        return (a[0], o[1]), (b[0], o[1])
    return (o[0], a[1]), (o[0], b[1])            # runs up and down: vertical at the anchor's x


def _through_glazing(sh: dict, end, d, walls_g, fpp: float):
    """A door's jamb end carried on along the door's line to the next wall when what lies between is drawn glazing (two
    or more lines along it: a sidelight, a storefront panel), so the closure runs straight past it as a window does
    (Wellington A100 unit 116: the living room ran out onto the PATIO through the sidelight beside the patio door)."""
    if walls_g is None or walls_g.is_empty:
        return end
    reach = WINDOW_MAX_FT / fpp
    ray = LineString([end, (end[0] + d[0] * reach, end[1] + d[1] * reach)])
    hit = ray.intersection(walls_g)
    if hit.is_empty:
        return end
    dist = Point(end).distance(hit)
    if dist * fpp * 12 <= 4.0:
        return end                              # at a wall already: the tie in area_geometry closes it
    tip = (end[0] + d[0] * dist, end[1] + d[1] * dist)
    if _lines_across(sh, LineString([end, tip]), 6.0 / 12 / fpp) >= 2:
        return tip
    return end


JAMB_WALL_MAX_IN = 12.0      # a wall band thicker than this beside a jamb is a crossing wall or a corner, not the door's


def _on_centerline(a, b, walls_g, fpp: float, sh: dict | None = None):
    """The jamb line moved onto its wall's centreline: the reader draws it on one face (the hinge face), so the room on
    the other side stopped at its own face and the wall's thickness in the doorway belonged to neither room
    (Wellington A100 unit 116, bath / hall). The wall is read just past each jamb, across the line."""
    if walls_g is None or walls_g.is_empty:
        return a, b
    L = math.dist(a, b)
    if L <= 0:
        return a, b
    u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
    n = (-u[1], u[0])
    probe, span = 2.0 / 12 / fpp, JAMB_WALL_MAX_IN / 12 / fpp
    mids = []
    for p, sgn in ((a, -1.0), (b, 1.0)):
        for k in (0.5, 1.0, 2.0, 3.0):          # a jamb return can be an inch wide: read it close in first
            q = (p[0] + sgn * u[0] * probe * k / 2, p[1] + sgn * u[1] * probe * k / 2)
            cut = LineString([(q[0] - n[0] * span, q[1] - n[1] * span), (q[0] + n[0] * span, q[1] + n[1] * span)])
            near = [g for g in _parts_lines(cut.intersection(walls_g)) if g.distance(Point(p)) <= probe * 2]
            if not near:
                continue
            g = min(near, key=lambda g: g.distance(Point(q)))
            offs = [(x - q[0]) * n[0] + (y - q[1]) * n[1] for x, y in g.coords]
            lo, hi = min(offs), max(offs)
            if 2.0 <= (hi - lo) * fpp * 12 <= JAMB_WALL_MAX_IN and lo <= 0.5 / 12 / fpp and hi >= -0.5 / 12 / fpp:
                mids.append((lo + hi) / 2)      # a wall a door's thickness, the jamb line on or in it
                break
    if not mids and sh is not None:
        m = _jamb_face_mid(sh, a, b, u, n, fpp)
        if m is not None:
            mids.append(m)
    if not mids:
        return a, b
    m = sum(mids) / len(mids)
    return (a[0] + n[0] * m, a[1] + n[1] * m), (b[0] + n[0] * m, b[1] + n[1] * m)


def _jamb_face_mid(sh: dict, a, b, u, n, fpp: float):
    """Offset (along n) of the middle of a wall drawn only as its jamb returns (no band read there: Wellington A100 unit
    116 MECH): the strokes parallel to the jamb line at each jamb end, within a wall's thickness of it, on one side."""
    import numpy as np
    reach = JAMB_WALL_MAX_IN / 12 / fpp
    along = 4.0 / 12 / fpp
    offs = []
    for p, sgn in ((a, -1.0), (b, 1.0)):
        x0, x1 = sorted((p[0] - n[0] * reach, p[0] + n[0] * reach + sgn * u[0] * along))
        y0, y1 = sorted((p[1] - n[1] * reach, p[1] + n[1] * reach + sgn * u[1] * along))
        x0, y0, x1, y1 = min(x0, p[0] - reach), min(y0, p[1] - reach), max(x1, p[0] + reach), max(y1, p[1] + reach)
        ix = _near_segs(sh, x0, y0, x1, y1)
        seg = sh["segs"][ix][~sh["curve"][ix]]
        for sx0, sy0, sx1, sy1 in seg:
            d = np.array([sx1 - sx0, sy1 - sy0])
            dl = float(np.hypot(*d))
            if dl <= 0 or abs(d[0] * u[0] + d[1] * u[1]) < 0.995 * dl:
                continue
            t0 = (sx0 - p[0]) * u[0] + (sy0 - p[1]) * u[1]
            t1 = (sx1 - p[0]) * u[0] + (sy1 - p[1]) * u[1]
            lo_t, hi_t = sorted((t0 * sgn, t1 * sgn))
            if hi_t < -0.25 / 12 / fpp or lo_t > along:
                continue                        # not at this jamb (inside the opening, or past the jamb)
            o = (sx0 - p[0]) * n[0] + (sy0 - p[1]) * n[1]
            if abs(o) <= reach:
                offs.append(o)
    if not offs:
        return None
    on = [o for o in offs if abs(o) <= 0.5 / 12 / fpp]
    pos = [o for o in offs if o > 0.5 / 12 / fpp]
    neg = [o for o in offs if o < -0.5 / 12 / fpp]
    if not on or (pos and neg) or not (pos or neg):
        return None                             # the jamb line is not on a face, or faces both ways: leave it
    far = max(pos) if pos else min(neg)
    if not 2.0 <= abs(far) * fpp * 12 <= JAMB_WALL_MAX_IN:
        return None
    return far / 2


def _parts_lines(g):
    if g.is_empty:
        return []
    return list(g.geoms) if hasattr(g, "geoms") else [g]


SWING_R_FT = (1.5, 4.5)      # a drawn swing's radius (the leaf's width)
SWING_SWEEP_DEG = (75.0, 105.0)
SWING_FIT = 0.04            # every arc point within this share of the radius of the fitted circle


SWING_PEN_MAX = 0.6         # swings are drawn in a light pen: a wall's heavier face strokes never join an arc


def drawn_swings(segs, fpp: float, jambs=(), widths=None) -> list:
    """[(hinge, tip, tip)] page points: each quarter-circle door swing drawn as a chain of short strokes (a flattened curve
    or a polyline) that no reader jamb in ``jambs`` already has its hinge at. Which tip is the closed leaf is decided
    against the walls (swing_jamb)."""
    import numpy as np
    if fpp <= 0 or len(segs) == 0:
        return []
    L = np.hypot(segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1])
    light = np.ones(len(segs), bool) if widths is None else (np.asarray(widths) <= SWING_PEN_MAX)
    idx = np.nonzero((L > 1e-6) & (L <= 0.8 / fpp) & light)[0]
    q = 0.15                                    # stroke ends this close (points) are one point
    ends: dict = {}
    for i in idx:
        for e in (0, 1):
            ends.setdefault((round(segs[i, 2 * e] / q), round(segs[i, 2 * e + 1] / q)), []).append((int(i), e))

    def links(i, e):
        x, y = segs[i, 2 * e], segs[i, 2 * e + 1]
        kx, ky = round(x / q), round(y / q)
        return [(j, f) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for j, f in ends.get((kx + dx, ky + dy), ())
                if j != i and math.hypot(segs[j, 2 * f] - x, segs[j, 2 * f + 1] - y) <= q]

    seen, out = set(), []
    for i in idx:
        i = int(i)
        if i in seen:
            continue
        chain, tips = [i], []
        seen.add(i)
        for e0 in (1, 0):                       # walk each way while the chain runs on from one stroke to one next
            cur, ce = i, e0
            while True:
                nb = links(cur, ce)
                if len(nb) != 1 or nb[0][0] in seen:
                    break
                j, f = nb[0]
                # an arc turns a little at each stroke: a sharp turn is a leaf, a jamb or a wall corner, not the arc
                d0 = segs[cur, 2:4] - segs[cur, 0:2] if ce == 1 else segs[cur, 0:2] - segs[cur, 2:4]
                d1 = segs[j, 2:4] - segs[j, 0:2] if f == 0 else segs[j, 0:2] - segs[j, 2:4]
                cosang = float(d0 @ d1) / max(float(np.hypot(*d0) * np.hypot(*d1)), 1e-12)
                if cosang < math.cos(math.radians(35.0)):
                    break
                seen.add(j)
                if e0 == 1:
                    chain.append(j)
                else:
                    chain.insert(0, j)
                cur, ce = j, 1 - f
            tips.append((float(segs[cur, 2 * ce]), float(segs[cur, 2 * ce + 1])))
        if len(chain) < 4:
            continue
        pts = np.vstack([segs[chain, 0:2], segs[chain, 2:4]])
        A = np.c_[2 * pts, np.ones(len(pts))]
        cx, cy, c = np.linalg.lstsq(A, (pts ** 2).sum(1), rcond=None)[0]
        r = math.sqrt(max(c + cx * cx + cy * cy, 0.0))
        if not SWING_R_FT[0] <= r * fpp <= SWING_R_FT[1]:
            continue
        if np.abs(np.hypot(pts[:, 0] - cx, pts[:, 1] - cy) - r).max() > SWING_FIT * r:
            continue
        t1, t2 = tips
        sweep = abs((math.degrees(math.atan2(t2[1] - cy, t2[0] - cx) - math.atan2(t1[1] - cy, t1[0] - cx)) + 180) % 360 - 180)
        if not SWING_SWEEP_DEG[0] <= sweep <= SWING_SWEEP_DEG[1]:
            continue
        h = (float(cx), float(cy))
        if any(min(math.dist(h, a), math.dist(h, b)) < 0.3 * r for a, b in jambs):
            continue                            # the reader has this door
        out.append((h, t1, t2))
    return out


def swing_jamb(swing, walls_g, fpp: float):
    """(hinge, closed tip) of a drawn swing: the closed leaf's line runs across the opening, a wall at both ends and open
    floor between; the open leaf stands in the room. None when the walls do not say which (a detail, a title mark)."""
    if walls_g is None or walls_g.is_empty:
        return None
    h, t1, t2 = swing
    near = 4.0 / 12 / fpp
    ok = []
    for t in (t1, t2):
        if walls_g.distance(Point(h)) > near or walls_g.distance(Point(t)) > near:
            continue
        ln = LineString([h, t])
        mid = LineString([ln.interpolate(0.2, normalized=True), ln.interpolate(0.8, normalized=True)])
        if mid.intersection(walls_g).length > 0.1 * mid.length:
            continue                            # runs in a wall: not an opening
        ok.append(t)
    return (h, ok[0]) if len(ok) == 1 else None


def jamb_closures(sh: dict, fpp: float, walls_g=None) -> list:
    """The free reader's door openings (sh["jambs"]), and the drawn swings it passed over (sh["swings"]), as door
    closures, square to the wall, carried a few inches into both jambs so they seal."""
    out = []
    ext = 3.0 / 12 / fpp
    extra = [j for j in (swing_jamb(s, walls_g, fpp) for s in sh.get("swings") or []) if j is not None]
    extra = [j for j in extra if FREE_DOOR_FT[0] <= math.dist(*j) * fpp <= FREE_DOOR_FT[1]]
    for a, b in list(sh.get("jambs") or []) + extra:
        a, b = _on_centerline(*_square_jamb(a, b, walls_g), walls_g, fpp, sh)
        L = math.dist(a, b)
        if L <= 0:
            continue
        u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
        a = _through_glazing(sh, a, (-u[0], -u[1]), walls_g, fpp)
        b = _through_glazing(sh, b, u, walls_g, fpp)
        L = math.dist(a, b)
        out.append({"kind": "door", "line": LineString([(a[0] - u[0] * ext, a[1] - u[1] * ext),
                                                       (b[0] + u[0] * ext, b[1] + u[1] * ext)]),
                    "width_ft": round(L * fpp, 2)})
    return out


def _parts(g):
    if g is None or g.is_empty:
        return []
    if isinstance(g, Polygon):
        return [g]
    return [p for p in getattr(g, "geoms", []) if isinstance(p, Polygon)]


def _near_segs(sh: dict, x0, y0, x1, y1):
    """Indices of the strokes whose bounding box meets [x0, x1] x [y0, y1], from an STRtree kept with the stroke array (a
    sliced copy of the sheet builds its own). The callers' exact tests run on these alone: a 218,000-stroke plan scanned in
    full for each of ~5,000 lookups was a third of its wall read (bench 2026-11-07)."""
    import numpy as np
    import shapely
    from shapely.strtree import STRtree
    segs = sh["segs"]
    got = sh.get("_segidx")
    if got is None or got[0] is not segs:
        boxes = shapely.box(np.minimum(segs[:, 0], segs[:, 2]), np.minimum(segs[:, 1], segs[:, 3]),
                            np.maximum(segs[:, 0], segs[:, 2]), np.maximum(segs[:, 1], segs[:, 3]))
        got = (segs, STRtree(boxes))
        sh["_segidx"] = got
    return np.sort(got[1].query(shapely.box(x0, y0, x1, y1)))


def wall_pens(sh: dict, fpp: float) -> list:
    """The pen widths the sheet draws its wall faces with: the stroke widths lying along the reader's runs' faces."""
    import numpy as np
    s, w = sh["segs"], sh["widths"]
    ok = ~sh["curve"] & ~sh["fillonly"] & (w > 0)
    tally: dict = {}
    for r in sh["runs"]:
        p, q = np.array(r["p"]), np.array(r["q"])
        L = float(np.hypot(*(q - p)))
        if L * fpp < 3.0:
            continue
        u = (q - p) / L
        n = np.array([-u[1], u[0]])
        half = float(r.get("thickness_pt") or r["thickness_in"] / 12 / fpp) / 2
        m = half + 1.0
        ix = _near_segs(sh, min(p[0], q[0]) - m, min(p[1], q[1]) - m, max(p[0], q[0]) + m, max(p[1], q[1]) + m)
        a, b = s[ix, :2] - p, s[ix, 2:] - p
        oa, ob = a @ n, b @ n
        ta, tb = a @ u, b @ u
        on = ok[ix] & (np.abs(np.abs(oa) - half) < 1.0) & (np.abs(oa - ob) < 0.5) & (np.maximum(ta, tb) > 0) & (np.minimum(ta, tb) < L)
        for wi, li in zip(w[ix][on], np.abs(ta - tb)[on]):
            tally[round(float(wi), 3)] = tally.get(round(float(wi), 3), 0.0) + float(li)
    if not tally:
        # no runs read: the heaviest pen that draws a real share of the sheet's straight lines
        L = np.hypot(s[:, 2] - s[:, 0], s[:, 3] - s[:, 1])
        for wi in np.unique(np.round(w[ok], 3)):
            tally[float(wi)] = float(L[ok & (np.round(w, 3) == wi)].sum())
        tot = sum(tally.values())
        heavy = [k for k, v in tally.items() if k >= 0.3 and tot and v >= 0.1 * tot]
        # the pen that draws the walls is the one whose strokes pair a wall's thickness apart, not merely the heaviest
        # common one (2026-12-04: a civic plan drew its walls in a 1.2 pt pen, 9.7% of its lines, and read no walls at all;
        # a clinic plan's heaviest common pen was one exterior line, its partitions in a lighter pen)
        cands = sorted(k for k, v in tally.items() if k >= 0.3 and tot and v >= PEN_MIN_SHARE * tot)
        got = {}
        for k in cands:
            pairs = pen_pairs(sh, fpp, [k])
            got[k] = sum(math.dist(x["p"], x["q"]) for x in pairs)
        best = max(got.values(), default=0.0)
        if heavy and got.get(max(heavy), 0.0) >= PEN_KEEP_SHARE * best:
            return [max(heavy)]                 # the heaviest common pen draws the walls: as before
        if best * fpp >= PEN_PAIR_MIN_FT:
            return sorted(k for k, v in got.items() if v >= PEN_KEEP_SHARE * best)
        return [max(heavy)] if heavy else []
    tot = sum(tally.values())
    common = [k for k, v in tally.items() if tot and v >= 0.15 * tot]
    # the wall pen is the heaviest common one: a wall's faces are drawn heavier than the lines inside it (studs, layers,
    # hatch) and than casework and fixtures
    return sorted(k for k in common if k >= 0.75 * max(common)) if common else []


def _drop_open_leaves(pairs, bands, fills, fpp):
    """Pairs that are an open door leaf drawn as a slanted box in the wall pen: off the page's axes, a door's length,
    meeting the walls at the hinge end only. Read as wall, every unit's entry leaf was cut out of the floor and left a
    45 degree notch in the ring (building plans at 1/8", 2026-12-04: 17-20 rooms a sheet). A slanted wall meets walls at
    both ends and stays."""
    out = []
    for x in pairs:
        p, q = x["p"], x["q"]
        L = math.dist(p, q)
        ang = math.degrees(math.atan2(q[1] - p[1], q[0] - p[0])) % 90.0
        if L <= 0 or min(ang, 90.0 - ang) <= 3.0 or not LEAF_FT[0] <= L * fpp <= LEAF_FT[1]:
            out.append(x)
            continue
        others = [g for g in bands + fills + [y["band"] for y in pairs if y is not x]]
        reach = x["half"] + 1.5 / 12 / fpp
        tied = sum(any(g.distance(Point(e)) <= reach for g in others) for e in (p, q))
        if tied >= 2:
            out.append(x)
    return out


def pen_pairs(sh: dict, fpp: float, pens: list, partners: tuple = ()) -> list:
    """Walls the reader's runs missed (a partition broken by its inner layer lines, a short return): two parallel strokes in the
    wall pen a wall's thickness apart, as the band between them over their common length. Casework, fixtures, hatch and door
    leaves are other pens, so they never pair here."""
    import numpy as np
    if not pens:
        return []
    s, w = sh["segs"], sh["widths"]
    L = np.hypot(s[:, 2] - s[:, 0], s[:, 3] - s[:, 1])
    inpen = np.isin(np.round(w, 3), pens)
    keep = ~sh["curve"] & ~sh["fillonly"] & (inpen | np.isin(np.round(w, 3), list(partners))) & (L * fpp >= PAIR_MIN_FT)
    s, L, inpen = s[keep], L[keep], inpen[keep]
    if not len(s) or len(s) > 40000:
        return []
    ang = np.degrees(np.arctan2(s[:, 3] - s[:, 1], s[:, 2] - s[:, 0])) % 180.0
    centers = np.array([((w_[1] + w_[3]) / 2, (w_[2] + w_[4]) / 2) for w_ in sh["words"]] or [(-1e9, -1e9)])
    tmin, tmax = PAIR_T_IN[0] / 12 / fpp, PAIR_T_IN[1] / 12 / fpp
    out = []
    for b in np.unique(np.round(ang)):
        idx = np.where(np.abs(((ang - b + 90) % 180) - 90) <= 0.6)[0]
        if len(idx) < 2:
            continue
        th = math.radians(float(b))
        u = np.array([math.cos(th), math.sin(th)])
        n = np.array([-u[1], u[0]])
        seg = s[idx]
        wp = inpen[idx]
        c = (seg[:, :2] @ n + seg[:, 2:] @ n) / 2
        t0 = np.minimum(seg[:, :2] @ u, seg[:, 2:] @ u)
        t1 = np.maximum(seg[:, :2] @ u, seg[:, 2:] @ u)
        order = np.argsort(c)
        c, t0, t1, wp = c[order], t0[order], t1[order], wp[order]
        for i in range(len(c)):
            j = i + 1
            while j < len(c) and c[j] - c[i] <= tmax:
                if c[j] - c[i] >= tmin and (wp[i] or wp[j]):
                    lo, hi = max(t0[i], t0[j]), min(t1[i], t1[j])
                    # a face in the wall pen paired with a lighter line (an existing wall drawn as one heavy line and
                    # its thin inner face, 2026-12-04 clinic plan): only a wall's length, never a jamb or a counter
                    need = PAIR_MIN_FT if (wp[i] and wp[j]) else PAIR_MIXED_MIN_FT
                    if (hi - lo) * fpp >= need:
                        # nothing in the wall pen between the two faces over that length: one wall, not two
                        mid = (c > c[i] + 0.3) & (c < c[j] - 0.3) & (t0 < hi) & (t1 > lo)
                        if not mid.any():
                            # at a corner the outer face runs on past the inner one by up to the wall's thickness (a
                            # mitre): the band runs on with it, or the corner is a gap the floor leaks through (live
                            # 2026-11-06, a column's angled wall surround: the floor ran inside the surround and its base
                            # hugged the column instead of the surround's faces)
                            t = c[j] - c[i]
                            lo = max(min(t0[i], t0[j]), lo - t)
                            hi = min(max(t1[i], t1[j]), hi + t)
                            pts = [u * lo + n * c[i], u * hi + n * c[i], u * hi + n * c[j], u * lo + n * c[j]]
                            band = Polygon([tuple(p) for p in pts])
                            if not any(band.contains(Point(x, y)) for x, y in centers[(centers[:, 0] >= band.bounds[0]) &
                                       (centers[:, 0] <= band.bounds[2]) & (centers[:, 1] >= band.bounds[1]) &
                                       (centers[:, 1] <= band.bounds[3])]):   # a tag box or a schedule rule frames text
                                cm = (c[i] + c[j]) / 2
                                out.append({"band": band, "p": tuple(u * lo + n * cm), "q": tuple(u * hi + n * cm),
                                            "half": (c[j] - c[i]) / 2})
                j += 1
    return out


def _seg_cover(sh, line: LineString, reach: float, *, pens=None, fills=False) -> float:
    """Share of ``line`` with a drawn straight stroke parallel to it within ``reach`` (points) beside it."""
    import numpy as np
    (ax, ay), (bx, by) = line.coords[0], line.coords[-1]
    L = math.hypot(bx - ax, by - ay)
    if L <= 0:
        return 0.0
    u = np.array([(bx - ax) / L, (by - ay) / L])
    n = np.array([-u[1], u[0]])
    lo = np.array([min(ax, bx), min(ay, by)]) - reach
    hi = np.array([max(ax, bx), max(ay, by)]) + reach
    ix = _near_segs(sh, lo[0], lo[1], hi[0], hi[1])
    s = sh["segs"][ix]
    ok = ~sh["curve"][ix] & (fills | ~sh["fillonly"][ix])
    if pens is not None:
        ok &= np.isin(np.round(sh["widths"][ix], 3), pens)
    ok &= (np.maximum(s[:, 0], s[:, 2]) >= lo[0]) & (np.minimum(s[:, 0], s[:, 2]) <= hi[0])
    ok &= (np.maximum(s[:, 1], s[:, 3]) >= lo[1]) & (np.minimum(s[:, 1], s[:, 3]) <= hi[1])
    c = s[ok]
    if not len(c):
        return 0.0
    p = np.array([ax, ay])
    a, b = c[:, :2] - p, c[:, 2:] - p
    d = b - a
    dl = np.hypot(d[:, 0], d[:, 1])
    par = np.abs(d @ u) >= 0.995 * np.where(dl > 0, dl, 1)
    near = (np.abs(a @ n) <= reach) & (np.abs(b @ n) <= reach)
    iv = sorted((max(0.0, min(x, y)), min(L, max(x, y))) for x, y in zip((a @ u)[par & near], (b @ u)[par & near]))
    got, cur = 0.0, None
    for x, y in iv:
        if y <= x:
            continue
        if cur is None or x > cur[1]:
            if cur:
                got += cur[1] - cur[0]
            cur = [x, y]
        else:
            cur[1] = max(cur[1], y)
    if cur:
        got += cur[1] - cur[0]
    return got / L


def door_closures(sh: dict, fpp: float, pens: list, walls_g=None) -> list:
    """Each drawn door leaf closed across its opening, on the wall's CENTERLINE. The closed position is the arc end that runs
    along the wall at the hinge (a wall run, or a wall-pen stroke beside the hinge, in that direction); where both ends do
    (a door in a corner), the end away from the drawn open leaf. The line moves onto the run's centerline when a run lies along
    it and is carried a few inches into both jambs so it seals."""
    out = []
    runs = sh["runs"]
    near = 14.0 / 12 / fpp
    grown = None                           # walls_g grown 4 in, made once on the first leaf that needs it
    for lf in sh["leaves"]:
        h = lf["hinge"]
        cands = []
        for e in lf["ends"]:
            L = math.dist(h, e)
            if L * fpp < 1.0:
                continue
            u = ((e[0] - h[0]) / L, (e[1] - h[1]) / L)
            run = None
            for r in runs:
                p, q = r["p"], r["q"]
                RL = math.dist(p, q)
                if RL <= 0:
                    continue
                v = ((q[0] - p[0]) / RL, (q[1] - p[1]) / RL)
                if abs(u[0] * v[0] + u[1] * v[1]) < 0.99:
                    continue
                off = abs((h[0] - p[0]) * v[1] - (h[1] - p[1]) * v[0])
                if off * fpp * 12 > max(14.0, float(r["thickness_in"])):
                    continue
                t0 = ((h[0] - p[0]) * v[0] + (h[1] - p[1]) * v[1]) / RL
                t1 = ((e[0] - p[0]) * v[0] + (e[1] - p[1]) * v[1]) / RL
                slack = 3.0 / fpp / RL
                if max(t0, t1) < -slack or min(t0, t1) > 1 + slack:
                    continue
                if run is None or off < run[0]:
                    run = (off, p, v, RL, t0, t1)
            # a closed leaf spans an opening IN a wall: the wall goes on behind the hinge and past the strike, on its line
            behind = LineString([h, (h[0] - u[0] * 1.5 / fpp, h[1] - u[1] * 1.5 / fpp)])
            past = LineString([e, (e[0] + u[0] * 1.5 / fpp, e[1] + u[1] * 1.5 / fpp)])
            if walls_g is not None and not walls_g.is_empty:
                if grown is None:
                    grown = walls_g.buffer(4.0 / 12 / fpp)
                score = (behind.intersection(grown).length + past.intersection(grown).length) / (behind.length + past.length)
            else:
                score = 0.0
            wall_behind = _seg_cover(sh, behind, near, pens=pens or None) >= 0.2
            if run is not None or wall_behind or score >= 0.5:
                cands.append({"e": e, "u": u, "L": L, "run": run, "score": score})
        if not cands:
            continue                       # neither arc end runs along a wall: not a door in a wall we can close
        if len(cands) > 1:
            tip = lf.get("tip")
            near_tip = (lambda c: math.dist(tip, c["e"]) <= 0.2 * c["L"]) if tip is not None else (lambda c: False)
            cands.sort(key=lambda c: (-round(c["score"], 1), near_tip(c), c["run"] is None))
        c = cands[0]
        e, u, L, run = c["e"], c["u"], c["L"], c["run"]
        a, b = h, e
        if run is not None:
            _off, p, v, RL, t0, t1 = run
            a = (p[0] + v[0] * t0 * RL, p[1] + v[1] * t0 * RL)
            b = (p[0] + v[0] * t1 * RL, p[1] + v[1] * t1 * RL)
        ext = 3.0 / 12 / fpp
        out.append({"kind": "door", "line": LineString([(a[0] - u[0] * ext, a[1] - u[1] * ext), (b[0] + u[0] * ext, b[1] + u[1] * ext)]),
                    "width_ft": round(L * fpp, 2)})
    return out


def thin_fill(f, fpp):
    """The wall part of a fill: a screen or tone drawn as a fill (the units shaded grey on a corridor finish plan, a shaded
    background behind the plan) covers whole rooms, so its parts thicker than any wall are dropped and the thin rest kept.
    A multifamily corridor finish plan (ruler 2026-11-07): two fills 17,000 and 22,000 SF covered 97% of the rooms and every trace came back on_wall."""
    e = FILL_THICK_IN / 2 / 12 / fpp
    core = f.buffer(-e, join_style=2)
    if core.is_empty:
        return f
    thick = core.buffer(e, join_style=2)
    if thick.area * fpp * fpp <= FILL_CORE_MAX_SF:
        return f
    big = unary_union([g.buffer(e, join_style=2) for g in _parts(core) if g.buffer(e, join_style=2).area * fpp * fpp
                       > FILL_CORE_MAX_SF])
    return f.difference(big.buffer(0.5, join_style=2))


def is_partition(f, fpp) -> bool:
    """A long filled bar thinner than any wall: the 1 in toilet partitions of a restroom plan (a 1.5 pt bar at 1/4"), a glass
    panel, a screen. Read as walls they shut the stalls out of the room and cut the room at the stall fronts (restroom plan
    2026-11-07: a 10'-7" x 15'-9" restroom traced at 104 SF instead of 167 SF)."""
    if f.length <= 0 or 2 * f.area / f.length * fpp * 12 > PARTITION_MAX_IN:
        return False                           # thicker than a partition (area / half-perimeter ~ a bar's thickness): cheap out
    r = f.minimum_rotated_rectangle
    if r.is_empty or r.geom_type != "Polygon":
        return False
    xs = list(r.exterior.coords)
    a, b = math.dist(xs[0], xs[1]), math.dist(xs[1], xs[2])
    short, long_ = min(a, b), max(a, b)
    return (short * fpp * 12 <= PARTITION_MAX_IN and long_ * fpp >= PARTITION_MIN_FT
            and f.area >= 0.8 * r.area)


def walls(sh: dict, fpp: float, *, open_max_ft=OPEN_MAX_FT):
    """(barrier geometry, closures [{kind, line, width_ft}]) from the reader's runs, the wall-pen outlines, the poché fills and
    the door leaves. Cached on the sheet record: a sheet's second trace reuses its walls."""
    memo = sh.setdefault("_walls", {})
    key = (round(float(fpp), 9), float(open_max_ft))
    if key not in memo:
        memo[key] = _walls(sh, fpp, open_max_ft=open_max_ft)
    walls_g, closures = memo[key]
    return walls_g, [dict(c) for c in closures]


def _walls(sh: dict, fpp: float, *, open_max_ft=OPEN_MAX_FT):
    runs = sh["runs"]
    fills = [g for f in sh["fills"] for g in _parts(thin_fill(f, fpp)) if g.area > 0 and not is_partition(g, fpp)]
    pens = wall_pens(sh, fpp)
    bands, closures, caps = [], [], []
    for r in runs:
        p, q = r["p"], r["q"]
        L = math.dist(p, q)
        if L <= 0:
            continue
        half = max(float(r.get("thickness_pt") or (r["thickness_in"] / 12 / fpp)), 1.0) / 2
        cuts = sorted((max(0.0, min(1.0, o["at"][0])), max(0.0, min(1.0, o["at"][1])), o.get("kind") or "opening",
                       o.get("width_ft")) for o in r.get("openings") or [] if o.get("kind") != "window")
        at = 0.0
        pt = lambda t: (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)   # noqa: E731
        for a, b, kind, width in cuts:
            if a > at:
                bands.append(LineString([pt(at), pt(a)]).buffer(half, cap_style=2, join_style=2))
                caps.append((pt(at), pt(a), half))
            if b > a:
                closures.append({"kind": kind if kind in ("door", "opening") else "opening", "line": LineString([pt(a), pt(b)]),
                                 "width_ft": round((b - a) * L * fpp, 2)})
            at = max(at, b)
        if at < 1.0:
            bands.append(LineString([pt(at), pt(1.0)]).buffer(half, cap_style=2, join_style=2))
            caps.append((pt(at), pt(1.0), half))
    pairs = pen_pairs(sh, fpp, pens)
    if pens and not runs:
        import numpy as np
        lighter = sorted({round(float(x), 3) for x in np.unique(sh["widths"]) if PAIR_PARTNER_MIN_W <= x < min(pens)})
        if lighter:
            have = unary_union([x["band"] for x in pairs]) if pairs else Polygon()
            near = have.buffer(0.75) if not have.is_empty else None
            for x in pen_pairs(sh, fpp, pens, tuple(lighter)):
                if near is not None and (x["band"].intersection(have).area >= 0.5 * x["band"].area or
                                         x["band"].exterior.intersection(near).length >= 0.3 * x["band"].length):
                    continue    # its heavy face is already a wall's face: the lighter line beside it is a stud wall,
                                # a finish or a furring line inside the room, never the same wall
                pairs.append(x)
    pairs = _drop_open_leaves(pairs, bands, fills, fpp)
    bands += [x["band"] for x in pairs]
    bands += corner_joins(caps + [(x["p"], x["q"], x["half"]) for x in pairs], fpp)
    from shapely.strtree import STRtree
    tree = STRtree(bands) if bands else None
    walls_g = unary_union(bands + [f for f in fills if not _isolated(f, bands, fpp, tree)]) if bands or fills else Polygon()
    for _pass in range(2):                     # an envelope band met by another envelope band (a corner) is met by walls
        env = envelope_pairs(sh, fpp, walls_g)
        if not env:
            break
        walls_g = unary_union([walls_g] + env)
    boxes = jamb_boxes(sh, fpp, pens, walls_g)
    if boxes:
        walls_g = unary_union([walls_g] + boxes)
    jclose = jamb_closures(sh, fpp, walls_g)
    closures = door_closures(sh, fpp, pens, walls_g) + jclose + closures
    door_g = unary_union([c["line"].buffer(6.0 / 12 / fpp, cap_style=2) for c in jclose]) if jclose else None
    # a wall that stops short of another wall, pointing at it, with a line drawn across the gap (a header, a threshold, a
    # finish line): a cased opening or a pass-through, closed on its centerline. With nothing drawn across, the floor runs on.
    reach = max(open_max_ft, WINDOW_MAX_FT) / fpp
    pieces = [(r["p"], r["q"], float(r.get("thickness_pt") or (r["thickness_in"] / 12 / fpp)) / 2) for r in runs]
    axes = _axes_array(pieces + [(x["p"], x["q"], x["half"]) for x in pairs])
    # a paired wall the reader did not run (an exterior wall it took for the drawing's frame) casts too, when it is a
    # wall's length and not a pilaster or a jamb
    pieces += [(x["p"], x["q"], x["half"]) for x in pairs if math.dist(x["p"], x["q"]) * fpp >= PAIR_RAY_MIN_FT]
    # a shorter paired piece (a wall's length, END_MIN_RUN_FT and up) casts for a window only: the exterior wall between a
    # bedroom's corner and its window is often under 4 ft (Wellington A100, 2026-12-04: four bedrooms and storage rooms
    # ran out through their windows onto the site)
    n_full = len(pieces)
    pieces += [(x["p"], x["q"], x["half"]) for x in pairs if END_MIN_RUN_FT <= math.dist(x["p"], x["q"]) * fpp < PAIR_RAY_MIN_FT]
    tile = 40.0 / fpp
    wtiles = _Tiles(walls_g, tile)
    solid = []
    walls_buf = None                           # walls_g.buffer(1.0), made once on the first gap that needs it
    for k, (p, q, half) in enumerate(pieces):
        window_only = k >= n_full
        L = math.dist(p, q)
        if L * fpp < END_MIN_RUN_FT:
            continue
        u = ((q[0] - p[0]) / L, (q[1] - p[1]) / L)
        for end, d in ((q, u), (p, (-u[0], -u[1]))):
            start = (end[0] + d[0] * 1.5, end[1] + d[1] * 1.5)          # past the wall's own band end
            ray = LineString([start, (end[0] + d[0] * reach, end[1] + d[1] * reach)])
            hit = ray.intersection(wtiles.around(ray))
            if hit.is_empty:
                continue                       # nothing ahead within reach: the wall ends in open floor
            gap = _first_gap(hit, end, d, half, walls_g, fpp)
            if gap is None:
                continue                       # meets a wall already
            open_from, dist = gap
            if open_from > 0:                  # the wall runs on past the run's end: the gap starts where it stops
                end = (end[0] + d[0] * open_from, end[1] + d[1] * open_from)
                dist -= open_from
            tip = (end[0] + d[0] * dist, end[1] + d[1] * dist)
            line = LineString([end, tip])
            if _seg_cover(sh, line, half + 2.0 / 12 / fpp, fills=True) < 0.5:
                continue                       # nothing drawn across the gap: the floor runs on
            if walls_buf is None:
                walls_buf = _Tiles(walls_g.buffer(1.0), tile)
            if _through_line(sh, walls_g, end, tip, d, half, fpp, walls_buf):
                continue                       # the line across is a grid, dimension or column line running on past the gap
            # the wall goes on past the gap on the same line (a collinear wall piece takes the ray in): a window or storefront
            # in it, so the wall stays solid and the floor runs straight along its face
            if door_g is not None and line.intersection(door_g).length >= 0.6 * line.length:
                continue                       # a door closes this gap already (its threshold lines are not a window)
            if (dist * fpp <= WINDOW_MAX_FT and _collinear_piece(axes, tip, d, half)
                    and _lines_across(sh, line, half + 1.0 / 12 / fpp) >= 2):
                solid.append(line.buffer(half, cap_style=2))
                closures.append({"kind": "window", "line": line, "width_ft": round(dist * fpp, 2), "half": half})
            elif dist * fpp <= open_max_ft and not window_only:
                closures.append({"kind": "cased_opening", "line": line, "width_ft": round(dist * fpp, 2)})
    if solid:
        walls_g = unary_union([walls_g] + solid)
    return walls_g, closures


ENV_MIN_FT = 12.0          # envelope_pairs: two light lines this long, pieced along one line each...
ENV_T_IN = (4.0, 16.0)     # ...a wall's thickness apart...
ENV_GAP_IN = 1.5           # ...each pieced across gaps up to this (a window's frame, a mullion)
ENV_WALLS_MIN = 2          # ...with at least this many walls running into it


def envelope_pairs(sh: dict, fpp: float, walls_g) -> list:
    """Exterior walls drawn in a light pen with windows / storefront set in them: two long lines a wall's thickness apart,
    each pieced at the window frames, with the partitions running into them. Read as one band, windows and all, so the
    floor runs straight past the glazing (a clinic plan, 2026-12-04: the offices along a windowed exterior wall drawn in
    0.36 / 0.24 pt lines escaped through it; the wall pen pairs never saw it, and the window units between the faces
    broke every pair)."""
    import numpy as np
    s, w = sh["segs"], sh["widths"]
    if not len(s) or walls_g.is_empty:
        return []
    ok = ~sh["curve"] & ~sh["fillonly"] & (w > 0)
    dx, dy = s[:, 2] - s[:, 0], s[:, 3] - s[:, 1]
    L = np.hypot(dx, dy)
    gap, tmin, tmax = ENV_GAP_IN / 12 / fpp, ENV_T_IN[0] / 12 / fpp, ENV_T_IN[1] / 12 / fpp
    need = ENV_MIN_FT / fpp
    out = []
    centers = [((w_[1] + w_[3]) / 2, (w_[2] + w_[4]) / 2) for w_ in sh["words"]]
    for horiz in (True, False):
        sel = ok & (L > 0) & ((np.abs(dy) <= 0.01 * L) if horiz else (np.abs(dx) <= 0.01 * L))
        if not sel.any():
            continue
        seg = s[sel]
        off = (seg[:, 1] + seg[:, 3]) / 2 if horiz else (seg[:, 0] + seg[:, 2]) / 2
        a = np.minimum(seg[:, 0], seg[:, 2]) if horiz else np.minimum(seg[:, 1], seg[:, 3])
        b = np.maximum(seg[:, 0], seg[:, 2]) if horiz else np.maximum(seg[:, 1], seg[:, 3])
        chains = []                                 # (offset, start, end) of lines pieced across small gaps
        key = np.round(off * 2) / 2
        for k in np.unique(key):
            ix = np.where(key == k)[0]
            ix = ix[np.argsort(a[ix])]
            c0, c1 = a[ix[0]], b[ix[0]]
            for i in ix[1:]:
                if a[i] <= c1 + gap:
                    c1 = max(c1, b[i])
                else:
                    if c1 - c0 >= need:
                        chains.append((float(k), float(c0), float(c1)))
                    c0, c1 = a[i], b[i]
            if c1 - c0 >= need:
                chains.append((float(k), float(c0), float(c1)))
        chains.sort()
        for i in range(len(chains)):
            for j in range(i + 1, len(chains)):
                d = chains[j][0] - chains[i][0]
                if d > tmax:
                    break
                if d < tmin:
                    continue
                lo, hi = max(chains[i][1], chains[j][1]), min(chains[i][2], chains[j][2])
                if hi - lo < need:
                    continue
                o0, o1 = chains[i][0], chains[j][0]
                # the same spacing repeated past either line is a grid or a hatch, not a wall's two faces
                if any(k not in (i, j) and min(abs(c[0] - (o1 + d)), abs(c[0] - (o0 - d))) <= 0.75
                       and min(c[2], hi) - max(c[1], lo) >= 0.5 * (hi - lo) for k, c in enumerate(chains)):
                    continue
                band = box(lo, o0, hi, o1) if horiz else box(o0, lo, o1, hi)
                if any(band.contains(Point(c)) for c in centers):
                    continue                        # a schedule rule or a tag box frames text
                if band.intersection(walls_g).area >= 0.5 * band.area:
                    continue                        # a wall read already
                # the walls that run into it: separate pieces of wall where they meet its faces (the walls are one
                # joined geometry, so the meeting places are counted, not the parts)
                hits = _parts(band.buffer(1.0).intersection(walls_g).buffer(0.01))
                if len(hits) >= ENV_WALLS_MIN:
                    out.append(band)
    return out


JAMB_BOX_SF = (0.1, 3.0)    # a closed box in the wall pen this size against a wall band is wall: a jamb return, a stub
JAMB_BOX_MIN_IN = 3.0       # ...at least this thick (a door leaf is thinner)
JAMB_BOX_MAX_FT = 2.5       # ...and no longer than this
JAMB_BOX_SEEDS_MAX = 4000   # more box-sized faces against the walls than this is a hatched or toned plan: not read (time)
JAMB_BOX_PIECES = 24        # ...drawn in at most this many faces (more is a hatch or a tone, never a box)


def jamb_boxes(sh: dict, fpp: float, pens: list, walls_g) -> list:
    """Wall ends drawn as small closed boxes in the wall pen that no pair of faces reads as a band (a U-shaped jamb
    return, an L stub where a wall widens at a door): each face the wall-pen strokes and the walls' own outline close
    around, small, near rectangular, touching the walls and not already in them (Wellington A100, 2026-12-04: the MECH
    jamb return was read as floor, and the storage room's jamb stub left a gap it escaped through onto the patio)."""
    import numpy as np
    from shapely.ops import polygonize
    if not pens or walls_g is None or walls_g.is_empty:
        return []
    import shapely
    s, w = sh["segs"], sh["widths"]
    L = np.hypot(s[:, 2] - s[:, 0], s[:, 3] - s[:, 1])
    keep = ~sh["curve"] & ~sh["fillonly"] & (w > 0) & (L > 0.05)
    if not keep.any() or keep.sum() > 60000:
        return []
    lines = [LineString([(a, b), (c, d)]) for a, b, c, d in s[keep]]
    pen = np.isin(np.round(w[keep], 3), pens)
    bd = walls_g.boundary
    wall_lines = list(getattr(bd, "geoms", [bd]))
    heavy_lines = [ln for ln, k in zip(lines, pen) if k] + [
        LineString([c[i], c[i + 1]]) for ln in _flat_lines(wall_lines) for c in [list(ln.coords)] for i in range(len(c) - 1)]
    from shapely.strtree import STRtree as _T

    hl = np.array(heavy_lines, dtype=object)
    htree = _T(hl)

    def on_heavy(g) -> float:
        """Length of g within 0.6 pt of a wall-pen stroke or the walls' outline (a layer line beside a face counts),
        read every 0.25 pt along it."""
        L = g.length
        if L <= 0:
            return 0.0
        parts = [x for x in getattr(g, "geoms", [g]) if x.length > 0]
        pts = np.concatenate([shapely.line_interpolate_point(x, np.arange(0.125, x.length, 0.25)) for x in parts
                              if x.geom_type in ("LineString", "LinearRing")] or [np.array([], dtype=object)])
        if not len(pts):
            return 0.0
        hit = np.unique(htree.query(pts, predicate="dwithin", distance=0.6)[0])
        return L * len(hit) / len(pts)
    lines += wall_lines
    centers = [Point((x0 + x1) / 2, (y0 + y1) / 2) for _t, x0, y0, x1, y1 in sh["words"]]
    touch = 1.0 / 12 / fpp
    out = []
    from shapely.strtree import STRtree
    import shapely
    # snapped to a tenth of a point: a face stroke that stops 0.04 pt short of the walls' outline leaves the box open
    from shapely.geometry import MultiLineString
    snapped = shapely.set_precision(MultiLineString([list(ln.coords) for ln in _flat_lines(lines)]), 0.1)
    faces = np.array([f for f in polygonize(unary_union(snapped)) if f.area * fpp * fpp <= JAMB_BOX_SF[1]], dtype=object)
    if not len(faces):
        return []
    b = shapely.bounds(faces)
    faces = faces[np.maximum(b[:, 2] - b[:, 0], b[:, 3] - b[:, 1]) * fpp <= JAMB_BOX_MAX_FT]   # a box's pieces are box-sized
    if not len(faces):
        return []
    shapely.prepare(walls_g)
    touch_m = shapely.dwithin(faces, walls_g, 1.0 / 12 / fpp)
    inwall = shapely.contains(walls_g, shapely.point_on_surface(faces))   # a face of the wall's own inside
    seeds = [int(i) for i in np.nonzero(touch_m & ~inwall)[0]]
    if len(seeds) > JAMB_BOX_SEEDS_MAX:
        return []                               # a hatch or a tone along the walls: no box read here
    tree = STRtree(faces)
    lim = JAMB_BOX_SF[1] / fpp / fpp
    groups, taken = [], set()
    # a box drawn with layer lines inside it is several faces: from each face against a wall, the faces sharing a side drawn
    # in a lighter pen are the same box (a side in the wall pen, or the walls' own outline, parts two things)
    for i in seeds:
        if i in taken:
            continue
        g, todo, area = [i], [i], faces[i].area
        taken.add(i)
        while todo and area <= lim and len(g) <= JAMB_BOX_PIECES:
            k = todo.pop()
            for j in tree.query(faces[k], predicate="touches"):
                j = int(j)
                if j in taken or inwall[j]:
                    continue
                shared = faces[k].boundary.intersection(faces[j].boundary)
                if shared.length > 0 and on_heavy(shared) < 0.5 * shared.length:
                    taken.add(j)
                    g.append(j)
                    todo.append(j)
                    area += faces[j].area
        if area <= lim and len(g) <= JAMB_BOX_PIECES:
            groups.append([faces[x] for x in g])
        else:
            taken.difference_update(g[1:])      # too big to be a box: its faces stay free for another wall's box
    for g in groups:
        f = g[0] if len(g) == 1 else unary_union(g)
        if isinstance(f, Polygon):
            f = Polygon(f.exterior)             # a layer line's own loop inside the box is box too
        if not isinstance(f, Polygon) or not JAMB_BOX_SF[0] <= f.area * fpp * fpp <= JAMB_BOX_SF[1]:
            continue
        mrr = f.minimum_rotated_rectangle
        if mrr.area <= 0 or f.area < 0.85 * mrr.area:
            continue                            # a slanted sliver or a triangle: not a drawn box
        xs = list(mrr.exterior.coords)
        e = sorted(math.dist(xs[i], xs[i + 1]) for i in range(2))
        if e[0] * fpp * 12 < JAMB_BOX_MIN_IN or e[1] * fpp > JAMB_BOX_MAX_FT:
            continue
        if walls_g.distance(f) > touch or f.intersection(walls_g).area > 0.5 * f.area:
            continue
        if any(f.contains(c) for c in centers):
            continue                            # a tag box
        if on_heavy(mrr.exterior) < 0.75 * mrr.exterior.length:
            continue                            # drawn in lighter pens: casework, a fixture, a symbol against the wall
        out.append(f)
    return out


def _flat_lines(lines) -> list:
    out = []
    for ln in lines:
        out += [g for g in getattr(ln, "geoms", [ln]) if g.geom_type in ("LineString", "LinearRing") and len(g.coords) >= 2]
    return out


def corner_joins(pieces, fpp) -> list:
    """The corners where two wall bands meet at an angle with flat ends (a mitred surround, a wall turning 45 degrees): the
    hull of the two end caps when they lie within a wall's thickness of each other, so the corner is solid. Flat-capped
    bands leave a wedge there that the floor leaked through (live 2026-11-06, restaurant A110: a column's new wall surround
    read as walls, the floor ran inside it and the base hugged the column). A door opening is feet wide: never joined."""
    from shapely.strtree import STRtree
    ends = []
    for k, (p, q, half) in enumerate(pieces):
        L = math.dist(p, q)
        if L <= 0 or half <= 0:
            continue
        n = (-(q[1] - p[1]) / L * half, (q[0] - p[0]) / L * half)
        for e in (p, q):
            ends.append((k, LineString([(e[0] + n[0], e[1] + n[1]), (e[0] - n[0], e[1] - n[1])]), half))
    if len(ends) < 2:
        return []
    import numpy as np
    import shapely
    caps = [c for _k, c, _h in ends]
    tree = STRtree(caps)
    cap_in = CORNER_JOIN_IN / 12 / fpp
    # every pair of caps within reach at once (bench 2026-11-07: one union + hull per pair was 9 of a 26 s wall read on a
    # 1,355-run plan); the hull of two caps is the hull of their four end points
    I, J = tree.query(shapely.buffer(np.array(caps, dtype=object), cap_in))
    k = np.array([e[0] for e in ends])
    h = np.array([e[2] for e in ends])
    keep = (J > I) & (k[J] != k[I])
    I, J = I[keep], J[keep]
    if not len(I):
        return []
    arr = np.array(caps, dtype=object)
    dist = shapely.distance(arr[I], arr[J])
    keep = dist <= np.minimum(cap_in, 1.5 * (h[I] + h[J]))
    I, J = I[keep], J[keep]
    # two parallel bands side by side, one stepped off the other's line (a furring jog, a wall thickening at a corner):
    # their caps' hull is a slanted wedge over open floor, not a corner (Wellington A100 unit 116 entry, 2026-12-04: a 3 x 5
    # in notch cut out of the floor at the furring corner). Collinear pieces and angled meets join as before.
    u = np.array([((q[0] - p[0]) / max(math.dist(p, q), 1e-9), (q[1] - p[1]) / max(math.dist(p, q), 1e-9))
                  for p, q, _h in pieces])
    mid = np.array([((p[0] + q[0]) / 2, (p[1] + q[1]) / 2) for p, q, _h in pieces])
    ui, uj = u[k[I]], u[k[J]]
    par = np.abs(ui[:, 0] * uj[:, 1] - ui[:, 1] * uj[:, 0]) < 0.17
    dv = mid[k[J]] - mid[k[I]]
    off = np.abs(dv[:, 0] * -ui[:, 1] + dv[:, 1] * ui[:, 0])
    keep = ~(par & (off > 0.5 * np.minimum(h[I], h[J])))
    I, J = I[keep], J[keep]
    if not len(I):
        return []
    pts = np.array([[c.coords[0], c.coords[-1]] for c in caps])
    hulls = shapely.convex_hull(shapely.multipoints(np.concatenate([pts[I], pts[J]], axis=1)))
    return [g for g in hulls if isinstance(g, Polygon) and not g.is_empty]


class _Tiles:
    """A large barrier cut once into square tiles, so a short line meets only the barrier around it: ``around(line)`` is the
    barrier inside the tiles the line's box touches, re-joined. A building's barrier is one connected polygon, so an index of
    its parts cannot narrow it, and each ray or gap test against the whole was ~0.3 ms (14,000 of them on a 1,355-run plan)."""

    def __init__(self, geom, size):
        import shapely
        from shapely.strtree import STRtree
        self.geom = geom
        if geom.is_empty:                      # a sheet with no walls (a scan, a roof plan of lines): nothing to tile
            self.parts, self.tree = [], None
            return
        x0, y0, x1, y1 = geom.bounds
        x1, y1 = max(x1, x0 + 1e-6), max(y1, y0 + 1e-6)     # a clip rectangle must have area
        nx, ny = max(1, math.ceil((x1 - x0) / size)), max(1, math.ceil((y1 - y0) / size))
        cells = [(x0 + i * size, y0 + j * size, min(x1, x0 + (i + 1) * size), min(y1, y0 + (j + 1) * size))
                 for i in range(nx) for j in range(ny)]
        parts = [shapely.clip_by_rect(geom, *c) for c in cells]
        self.parts = [g for g in parts if not g.is_empty]
        self.tree = STRtree([box(*g.bounds) for g in self.parts]) if self.parts else None

    def around(self, line):
        if self.tree is None:
            return Polygon()
        near = self.tree.query(box(*line.bounds))
        if not len(near):
            return Polygon()
        if len(near) == 1:
            return self.parts[int(near[0])]
        return unary_union([self.parts[int(k)] for k in near])


def _first_gap(hit, end, d, half, walls_g, fpp):
    """(open_from, distance) from a wall end to the next wall ahead, or None when the end already meets one. A piece within
    0.75 ft that stays inside the wall's own thickness (a jamb, a frame, a sill block, or the wall itself running on past a
    break in the reader's run) is passed over; one reaching past either face is a crossing wall the end meets. ``open_from``
    is where the open stretch starts: the run's end, or the far end of a passed-over piece longer than 0.75 ft (the wall
    goes on there, so the gap and whatever is drawn across it are measured from where it really stops: a restroom plan
    2026-11-07, a break in a stub's face line put the stub's own 3.9 ft into the "gap" and its lines counted as a header,
    closing a 9 ft cased opening across the room)."""
    spans = sorted((min(math.dist(end, c) for c in g.coords), max(math.dist(end, c) for c in g.coords))
                   for g in getattr(hit, "geoms", [hit]) if not g.is_empty)
    n = (-d[1], d[0])
    side = half + 12.0 / 12 / fpp
    open_from = 0.0
    for a, b in spans:
        if a * fpp >= 0.75 and a > open_from:
            return open_from, a
        long_piece = (b - a) * fpp > 0.75
        # a long piece is the wall running on: it meets a crossing wall where it stops when that wall reaches past its
        # faces there (a unit demising wall T-ing into the corridor wall), so the far end is tested too, not just the middle
        for m in ((a + b) / 2, b - 1.0) if long_piece else ((a + b) / 2,):
            c = (end[0] + d[0] * m, end[1] + d[1] * m)
            if any(walls_g.covers(Point(c[0] + n[0] * k * side, c[1] + n[1] * k * side)) for k in (-1, 1)):
                return None
        if long_piece or open_from > 0:
            open_from = max(open_from, b)
    return None


def _lines_across(sh, line: LineString, reach: float) -> int:
    """How many distinct drawn lines (by their offset beside ``line``) run along at least half of it: a window or storefront
    in a wall is drawn as two or more (glass, frame, sill); a header or a dimension line is one."""
    import numpy as np
    (ax, ay), (bx, by) = line.coords[0], line.coords[-1]
    L = math.hypot(bx - ax, by - ay)
    if L <= 0:
        return 0
    u = np.array([(bx - ax) / L, (by - ay) / L])
    n = np.array([-u[1], u[0]])
    lo = np.array([min(ax, bx), min(ay, by)]) - reach
    hi = np.array([max(ax, bx), max(ay, by)]) + reach
    ix = _near_segs(sh, lo[0], lo[1], hi[0], hi[1])
    s = sh["segs"][ix]
    ok = ~sh["curve"][ix]
    ok &= (np.maximum(s[:, 0], s[:, 2]) >= lo[0]) & (np.minimum(s[:, 0], s[:, 2]) <= hi[0])
    ok &= (np.maximum(s[:, 1], s[:, 3]) >= lo[1]) & (np.minimum(s[:, 1], s[:, 3]) <= hi[1])
    c = s[ok]
    if not len(c):
        return 0
    p = np.array([ax, ay])
    a, b = c[:, :2] - p, c[:, 2:] - p
    d = b - a
    dl = np.hypot(d[:, 0], d[:, 1])
    par = (np.abs(d @ u) >= 0.995 * np.where(dl > 0, dl, 1)) & (np.abs(a @ n) <= reach) & (np.abs(b @ n) <= reach)
    groups: dict = {}
    for off, t0, t1 in zip(((a @ n + b @ n) / 2)[par], (a @ u)[par], (b @ u)[par]):
        groups.setdefault(round(float(off) / 0.75), []).append((max(0.0, min(t0, t1)), min(L, max(t0, t1))))
    count = 0
    for iv in groups.values():
        got, cur = 0.0, None
        for x, y in sorted(iv):
            if y <= x:
                continue
            if cur is None or x > cur[1]:
                got += (cur[1] - cur[0]) if cur else 0.0
                cur = [x, y]
            else:
                cur[1] = max(cur[1], y)
        got += (cur[1] - cur[0]) if cur else 0.0
        count += got >= 0.5 * L
    return count


def _axes_array(axes):
    """(p, unit v, L, half) arrays of the wall pieces with length, for _collinear_piece."""
    import numpy as np
    A = np.array([(p[0], p[1], q[0], q[1], h) for p, q, h in axes], dtype=float).reshape(-1, 5)
    L = np.hypot(A[:, 2] - A[:, 0], A[:, 3] - A[:, 1])
    A, L = A[L > 0], L[L > 0]
    V = (A[:, 2:4] - A[:, 0:2]) / L[:, None]
    return A[:, 0:2], V, L, A[:, 4]


def _collinear_piece(axes, tip, d, half) -> bool:
    """A wall piece on the ray's own line, as thick within half again, takes the ray in at ``tip``. ``axes`` is a list of
    (p, q, half) or _axes_array()'s arrays."""
    if isinstance(axes, tuple):
        import numpy as np
        P, V, L, Hh = axes
        ok = (np.abs(V[:, 0] * d[0] + V[:, 1] * d[1]) >= 0.99) & (0.5 * half <= Hh) & (Hh <= 1.5 * half + 1.0)
        x = tip[0] + d[0] * 2.0 - P[:, 0]
        y = tip[1] + d[1] * 2.0 - P[:, 1]
        t = x * V[:, 0] + y * V[:, 1]
        ok &= (-1.0 <= t) & (t <= L + 1.0) & (np.abs(x * V[:, 1] - y * V[:, 0]) <= np.maximum(Hh, 1.0))
        return bool(ok.any())
    for p, q, h in axes:
        L = math.dist(p, q)
        if L <= 0:
            continue
        v = ((q[0] - p[0]) / L, (q[1] - p[1]) / L)
        if abs(v[0] * d[0] + v[1] * d[1]) < 0.99 or not 0.5 * half <= h <= 1.5 * half + 1.0:
            continue
        x, y = tip[0] + d[0] * 2.0 - p[0], tip[1] + d[1] * 2.0 - p[1]
        t = x * v[0] + y * v[1]
        if -1.0 <= t <= L + 1.0 and abs(x * v[1] - y * v[0]) <= max(h, 1.0):
            return True
    return False


def _through_line(sh, walls_g, end, tip, d, half, fpp, walls_buf=None) -> bool:
    """True when the strokes across a gap also run on over OPEN floor past either side of it (within THROUGH_FT): a grid,
    dimension or column line, not a header, threshold or glazing line, which stops at the jambs. ``walls_buf`` is
    walls_g.buffer(1.0), made once by the caller (bench 2026-11-07: buffering the whole wall geometry on each of ~29 calls
    was most of walls()' time on a restaurant plan)."""
    far = THROUGH_FT / fpp
    if walls_buf is None:
        walls_buf = walls_g.buffer(1.0)
    for a, b in ((end, (end[0] - d[0] * far, end[1] - d[1] * far)), (tip, (tip[0] + d[0] * far, tip[1] + d[1] * far))):
        seg = LineString([a, b])
        open_part = seg.difference(walls_buf.around(seg) if isinstance(walls_buf, _Tiles) else walls_buf)
        for g in getattr(open_part, "geoms", [open_part]):
            if g.is_empty or g.length * fpp < 1.0:
                continue
            if _seg_cover(sh, LineString([g.coords[0], g.coords[-1]]), half + 2.0 / 12 / fpp, fills=True) >= 0.5:
                return True
    return False


def _isolated(f, bands, fpp, tree=None):
    """A fill touching no wall that is not column-shaped (a black fixture, a symbol) is not a wall. ``tree`` is an STRtree of
    ``bands`` (bench 2026-11-07: every fill against every band was 19 of a 64 s wall read on a 970-fill plan)."""
    x0, y0, x1, y1 = f.bounds
    w, h = (x1 - x0) * fpp, (y1 - y0) * fpp
    if max(w, h) > COLUMN_MAX_FT:
        return False
    if tree is not None:
        if len(tree.query(f, predicate="dwithin", distance=1.0)):
            return False
    elif any(b.distance(f) <= 1.0 for b in bands):
        return False
    return not (min(w, h) * 12 >= COLUMN_MIN_IN and max(w, h) / max(min(w, h), 1e-9) <= COLUMN_ASPECT)


def find_label(words, label: str):
    """Center (pt) of the label's text on the page: a room number or a name (several words, in order on one line)."""
    want = [t for t in re.split(r"\s+", str(label or "").strip().upper()) if t]
    if not want:
        return None
    up = [(w[0].upper().strip(".,:"), w) for w in words]
    for i, (t, w) in enumerate(up):
        if t != want[0]:
            continue
        got = [w]
        for k in range(1, len(want)):
            nxt = next((v for s, v in up if s == want[k] and abs(v[2] - w[2]) < (w[4] - w[2]) and 0 < v[1] - got[-1][3] < 3 * (w[4] - w[2])), None)
            if nxt is None:
                break
            got.append(nxt)
        if len(got) == len(want):
            return ((got[0][1] + got[-1][3]) / 2, (got[0][2] + got[-1][4]) / 2)
    return None


def _component(free, pt):
    p = Point(pt)
    for g in _parts(free):
        if g.covers(p):
            return g
    best = min(_parts(free), key=lambda g: g.distance(p), default=None)
    return best if best is not None and best.distance(p) <= 6.0 else None


def _tie(end: Point, prev, walls_g, reach: float):
    """The closure carried on along its own line (else square to it, else the nearer axis) to the first wall within
    ``reach``: a tie to the nearest wall point ran on a slant and left a diagonal side (Wellington A100 unit 116: the
    entry and patio door corners)."""
    dx, dy = end.x - prev[0], end.y - prev[1]
    L = math.hypot(dx, dy)
    dirs = []
    if L > 0:
        u = (dx / L, dy / L)
        dirs += [u, (-u[1], u[0]), (u[1], -u[0])]
    dirs += [(1, 0), (-1, 0), (0, 1), (0, -1)]
    best = None
    for ux, uy in dirs:
        ray = LineString([(end.x, end.y), (end.x + ux * reach, end.y + uy * reach)])
        hit = ray.intersection(walls_g)
        if hit.is_empty:
            continue
        d = end.distance(hit)
        if best is None or d < best[0] - 1e-6:
            best = (d, (end.x + ux * d, end.y + uy * d))
        if best is not None and (ux, uy) == dirs[0]:
            break                               # along its own line wins when it gets there
    return LineString([(end.x, end.y), best[1]]) if best and best[0] > 0 else None


def area_geometry(walls_g, closures, boundaries, seed, fpp, exclude_pts=()):
    """(polygon or None, why, escaped) — the open floor reached from ``seed`` (pt)."""
    from shapely.ops import nearest_points
    seal = SEAL_IN / 12 / fpp / 2
    lines = [c["line"] for c in closures if c["kind"] != "window"] + list(boundaries)
    # a closure or a given line that stops just short of a wall (a jamb drawn in another pen, a line drawn to the face's
    # neighbour) is tied to the nearest wall, so the floor cannot slip past its end
    reach = JOIN_IN / 12 / fpp
    for ln in list(lines):
        ends = ((Point(ln.coords[0]), ln.coords[1]), (Point(ln.coords[-1]), ln.coords[-2]))
        for end, prev in ends:
            d = walls_g.distance(end)
            if 0 < d <= reach:
                lines.append(_tie(end, prev, walls_g, reach) or LineString([end, nearest_points(end, walls_g)[1]]))
    barrier = unary_union([walls_g] + [ln.buffer(seal, cap_style=2) for ln in lines])
    g = CLOSE_IN / 12 / fpp
    barrier = barrier.buffer(g, join_style=2).buffer(-g, join_style=2)
    if barrier.is_empty:
        return None, "no walls read on this sheet", False
    x0, y0, x1, y1 = barrier.bounds
    pad = FRAME_FT / fpp
    frame = box(x0 - pad, y0 - pad, x1 + pad, y1 + pad)
    free = frame.difference(barrier)
    comp = _component(free, seed)
    if comp is None:
        return None, "the seed sits on a wall or a closure line; move it onto open floor", False
    escaped = comp.exterior.distance(frame.exterior) < 1.0
    if escaped:
        return comp, "the area is not closed by walls: it reaches the edge of the drawing", True
    for e in exclude_pts:
        if comp.covers(Point(e)):
            return comp, "an excluded room lies inside this area with no wall between", False
    return comp, "", False


def _poly_norm(poly, W, H):
    ext = [[_num(x / W), _num(y / H)] for x, y in list(poly.exterior.coords)[:-1]]
    holes = [[[_num(x / W), _num(y / H)] for x, y in list(r.coords)[:-1]] for r in poly.interiors]
    return ext, holes


def sides(sh, poly, closures, boundaries, fpp):
    """The outline's boundary in runs by source: wall_face (a drawn face), window (a window / storefront in a wall, run
    straight along its face), door / opening / cased_opening (closed on the wall centerline; ``closure`` indexes it),
    boundary (a given line), or closed_without_line (nothing drawn there: say so). Read every half foot along each side."""
    import numpy as np
    W, H = sh["W"], sh["H"]
    tol = 1.5 / 12 / fpp + SEAL_IN / 12 / fpp
    face = 1.5 / 12 / fpp
    step = 0.5 / fpp
    x0, y0, x1, y1 = poly.buffer(2.0 / fpp).bounds
    s = sh["segs"]
    near = (np.maximum(s[:, 0], s[:, 2]) >= x0) & (np.minimum(s[:, 0], s[:, 2]) <= x1) & \
           (np.maximum(s[:, 1], s[:, 3]) >= y0) & (np.minimum(s[:, 1], s[:, 3]) <= y1)
    local = {**sh, "segs": s[near], "curve": sh["curve"][near], "fillonly": sh["fillonly"][near], "widths": sh["widths"][near]}
    local.pop("_segidx", None)
    from shapely.strtree import STRtree
    ctree = STRtree([c["line"] for c in closures]) if closures else None
    cmax = tol + max([c.get("half", 0.0) for c in closures] or [0.0])
    wruns = _window_runs(sh)

    def what(pt, u):
        P = Point(pt)
        k = None
        if ctree is not None:
            hits = sorted(int(i) for i in ctree.query(P, predicate="dwithin", distance=cmax))
            k = next((i for i in hits if closures[i]["line"].distance(P) <= tol + closures[i].get("half", 0.0)), None)
        if k is not None:
            return closures[k]["kind"], k
        if any(ln.distance(P) <= tol for ln in boundaries):
            return "boundary", None
        bit = LineString([(pt[0] - u[0] * step / 2, pt[1] - u[1] * step / 2), (pt[0] + u[0] * step / 2, pt[1] + u[1] * step / 2)])
        if _seg_cover(local, bit, face, fills=True) >= 0.5:
            return ("window" if _in_window(wruns, P, fpp) else "wall_face"), None
        return ("window" if _in_window(wruns, P, fpp) else "closed_without_line"), None

    out = []
    pts = list(poly.exterior.coords)
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        L = math.dist(a, b)
        if L * fpp <= 0.05:
            continue
        u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
        n = max(1, int(math.ceil(L / step)))
        marks = [what((a[0] + u[0] * L * (j + 0.5) / n, a[1] + u[1] * L * (j + 0.5) / n), u) for j in range(n)]
        j = 0
        while j < n:
            k = j
            while k + 1 < n and marks[k + 1] == marks[j]:
                k += 1
            p0 = (a[0] + u[0] * L * j / n, a[1] + u[1] * L * j / n)
            p1 = (a[0] + u[0] * L * (k + 1) / n, a[1] + u[1] * L * (k + 1) / n)
            row = {"from": [_num(p0[0] / W), _num(p0[1] / H)], "to": [_num(p1[0] / W), _num(p1[1] / H)],
                   "length_ft": round(math.dist(p0, p1) * fpp, 2), "source": marks[j][0]}
            if marks[j][1] is not None:
                row["closure"] = marks[j][1]
            out.append(row)
            j = k + 1
    return out


def _window_runs(sh):
    """The reader's runs with a window in them (the only ones _in_window can answer from), kept with the sheet."""
    got = sh.get("_window_runs")
    if got is None or got[0] is not sh["runs"]:
        got = (sh["runs"], [r for r in sh["runs"] if any(o.get("kind") == "window" for o in r.get("openings") or [])])
        sh["_window_runs"] = got
    return got[1]


def _in_window(runs, mid, fpp):
    for r in runs:
        p, q = r["p"], r["q"]
        L = math.dist(p, q)
        if L <= 0 or not any(o.get("kind") == "window" for o in r.get("openings") or []):
            continue
        half = float(r.get("thickness_pt") or (r["thickness_in"] / 12 / fpp)) / 2
        cl = LineString([p, q])
        if abs(cl.distance(mid) - half) > 2.0 / 12 / fpp:
            continue
        t = cl.project(mid) / L
        if any(o.get("kind") == "window" and o["at"][0] - 0.01 <= t <= o["at"][1] + 0.01 for o in r["openings"]):
            return True
    return False


def _sf(poly, fpp):
    return poly.area * fpp * fpp


def labels_inside(poly, words):
    """Words printed inside the outline that look like room names or numbers (the rooms the area takes in)."""
    found = []
    for t, x0, y0, x1, y1 in words:
        tt = t.strip(".,:").upper()
        if not re.fullmatch(r"[A-Z][A-Z\-/]{2,}|\d{3}[A-Z]?", tt):
            continue
        if poly.covers(Point((x0 + x1) / 2, (y0 + y1) / 2)):
            found.append(tt)
    return list(dict.fromkeys(found))[:40]


def _seed(sh, seed_norm, label):
    if seed_norm is not None:
        return (float(seed_norm[0]) * sh["W"], float(seed_norm[1]) * sh["H"])
    return find_label(sh["words"], label)


def trace(path: Path, sheet_id: str, ft_per_pt: float, *, seed_norm=None, label=None, boundaries_norm=(),
          exclude_labels=(), exclude_seeds_norm=(), open_max_ft=OPEN_MAX_FT) -> dict:
    """{status, verts_norm, holes_norm, sf, sides, closed_without_line, openings_closed, labels_inside, ...} for the open area
    at the seed (or the label's text). status: ok | escaped | not_found | no_walls | on_wall | excluded_inside."""
    import sheet_image
    _fname, page_no = sheet_image._parse_key(sheet_id)
    sh = _sheet(str(path), page_no, path.stat().st_mtime_ns, float(ft_per_pt))
    W, H, fpp = sh["W"], sh["H"], float(ft_per_pt)
    seed = _seed(sh, seed_norm, label)
    if seed is None:
        return {"status": "not_found", "reason": f"no text {label!r} on this sheet; pass seed_norm (a point on its open floor)"}
    walls_g, closures = walls(sh, fpp, open_max_ft=open_max_ft)
    if walls_g.is_empty:
        return {"status": "no_walls", "reason": "no vector walls on this sheet (a scan or a picture): trace it by eye"}
    bounds = [LineString([(x * W, y * H) for x, y in ln]) for ln in boundaries_norm or [] if len(ln) >= 2]
    ex = [find_label(sh["words"], t) for t in exclude_labels or []]
    missing = [t for t, e in zip(exclude_labels or [], ex) if e is None]
    ex = [e for e in ex if e is not None] + [(x * W, y * H) for x, y in exclude_seeds_norm or []]
    poly, why, escaped = area_geometry(walls_g, closures, bounds, seed, fpp)
    here = [_num(seed[0] / W), _num(seed[1] / H)]
    if poly is None:
        return {"status": "on_wall", "reason": why, "seed_norm": here}
    if escaped:
        return {"status": "escaped", "seed_norm": here,
                "reason": why + "; pass boundaries (the drawn line that closes it: a storefront, a finish line) and trace again"}
    removed = []
    for e in ex:
        if poly.covers(Point(e)):
            sub, _w, esc = area_geometry(walls_g, closures, bounds, e, fpp)
            if sub is None or esc or sub.area >= poly.area * 0.9:
                return {"status": "excluded_inside", "seed_norm": here, "reason": "an excluded room lies inside this area with "
                        "no wall between; pass boundaries that close it off"}
            poly = poly.difference(sub)
            removed.append(round(_sf(sub, fpp), 2))
    poly = poly.simplify(SIMPLIFY_IN / 12 / fpp, preserve_topology=True)
    if isinstance(poly, MultiPolygon):
        poly = max(poly.geoms, key=lambda g: g.area)
    poly = square_chamfers(poly, walls_g, fpp)
    poly = square_jogs(poly, fpp)
    poly = Polygon(poly.exterior, [r for r in poly.interiors if Polygon(r).area * fpp * fpp >= 1.0])
    if _sf(poly, fpp) < MIN_AREA_SF:
        return {"status": "on_wall", "seed_norm": here, "reason": "the area at the seed is a sliver; move the seed onto open floor"}
    got = describe(sh, poly, closures, bounds, fpp)
    out_words = [w for w in got["labels_inside"] if w in OUTSIDE_WORDS]
    if out_words and all(w in OUTSIDE_WORDS or not w.isalpha() or len(w) <= 3 for w in got["labels_inside"]):
        # the area IS the patio / balcony (Michael 2026-11-24: balconies and patios are not floor): never proposed
        got["check"] = (f"the area is the {out_words[0]}: outside the building, not floor. Do not propose it; trace the "
                        "rooms inside the walls")
    elif out_words:
        # a senior-living plan (ruler 2026-11-07): the community room ran out its deck door and took in the DECK, 43% of it
        got["check"] = (f"the outline takes in {', '.join(out_words)}: it ran out of the room through an opening. Close "
                        "it with boundaries_norm along that wall, or trace the room with propose_floor_from_walls")
    return {"status": "ok", "seed_norm": here, **got,
            **({"excluded_sf": removed} if removed else {}), **({"excludes_not_found": missing} if missing else {}),
            "_poly": poly}


ROOMS_MAX = 16              # trace_rooms: at most this many rooms from one call
ROOM_STEP_FT = 1.0          # ...each next room seeded this far past the middle of the door it lies behind


def trace_rooms(path: Path, sheet_id: str, ft_per_pt: float, *, seed_norm=None, label=None, max_rooms=ROOMS_MAX,
                open_max_ft=OPEN_MAX_FT) -> list:
    """The room at the seed, then each room behind one of its closed doors (and behind theirs), each its own outline:
    [trace() result] in the order found, the seed's room first. A room is taken behind a door only when it traces closed,
    is not outside (a patio, a deck: area.check), and is no larger than the seed's room (so a unit's main room hands back
    its bedrooms, bath, closets and MECH but not the corridor through its entry door). Cased / frameless openings are not
    doors: rooms open to each other stay one outline. Wellington A100, 2026-12-04: the Assistant traced a unit one call per
    room or as one ring; one call now returns each closed room."""
    import sheet_image
    first = trace(path, sheet_id, ft_per_pt, seed_norm=seed_norm, label=label, open_max_ft=open_max_ft)
    if first.get("status") != "ok" or first.get("_poly") is None:
        return [first]
    _fname, page_no = sheet_image._parse_key(sheet_id)
    sh = _sheet(str(path), page_no, path.stat().st_mtime_ns, float(ft_per_pt))
    W, H, fpp = sh["W"], sh["H"], float(ft_per_pt)
    out, polys = [first], [first["_poly"]]
    cap = first["_poly"].area * 1.02
    queue = list(first.get("openings_crossed") or [])
    seen_doors = set()
    while queue and len(out) < max_rooms:
        o = queue.pop(0)
        if o.get("kind") != "door":
            continue
        a, b = (o["from"][0] * W, o["from"][1] * H), (o["to"][0] * W, o["to"][1] * H)
        key = (round((a[0] + b[0]) / 2, 0), round((a[1] + b[1]) / 2, 0))
        if key in seen_doors:
            continue
        seen_doors.add(key)
        L = math.dist(a, b)
        if L <= 0:
            continue
        m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        n = (-(b[1] - a[1]) / L, (b[0] - a[0]) / L)
        step = ROOM_STEP_FT / fpp
        for sgn in (1.0, -1.0):
            p = (m[0] + sgn * n[0] * step, m[1] + sgn * n[1] * step)
            if any(g.buffer(0.5 / 12 / fpp).contains(Point(p)) for g in polys):
                continue                        # this side is a room traced already
            r = trace(path, sheet_id, ft_per_pt, seed_norm=[p[0] / W, p[1] / H], open_max_ft=open_max_ft)
            g = r.get("_poly")
            if r.get("status") != "ok" or g is None or g.area > cap:
                continue                        # open to the outside, or the bigger space past the entry
            if any(g.intersection(q).area > 0.5 * min(g.area, q.area) for q in polys):
                continue
            if r.get("check"):
                # a patio / balcony is never floor, but the storage room off it is (two unit plans,
                # 2026-12-04: the storage closet whose only door opens to the patio was never reached): walk through
                # the patio's doors without handing the patio back
                polys.append(g)
                queue += list(r.get("openings_crossed") or [])
                break
            out.append(r)
            polys.append(g)
            queue += list(r.get("openings_crossed") or [])
            break
    return out


JOG_MAX_IN = 2.0            # a step this small between two parallel sides is a drawing jog (a furring line, a frame or
JOG_SKEW = 0.09            # a side within 5 degrees of an axis is square here
JOG_SIDE_MAX_FT = 8.0       # ...a trim offset at a door corner): the shorter side, up to this long, moves onto the longer


def square_jogs(poly, fpp: float):
    """Small V wedges (two short slanted sides) off a square side are cut off. Then each step of at most JOG_MAX_IN between two parallel square sides taken out: the shorter side is moved onto the
    longer side's line, and the corner before it slides along its own side, so every side stays square (a garden-unit plan,
    2026-12-04: the patio-door corner and the entry furring of a unit came back with 1/2 to 2 in jogs; 62 of 127 rooms
    on that sheet had one)."""
    if not isinstance(poly, Polygon) or poly.is_empty:
        return poly
    jog, side = JOG_MAX_IN / 12 / fpp, JOG_SIDE_MAX_FT / fpp
    spike = CHAMFER_MAX_IN / 12 / fpp           # 2026-12-04: an 8 in wedge at an exterior corner

    def axis(a, b):
        dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
        if dx == 0 and dy == 0:
            return None
        if dy <= JOG_SKEW * dx:
            return "h"
        if dx <= JOG_SKEW * dy:
            return "v"
        return None

    pts = [tuple(p) for p in list(poly.exterior.coords)[:-1]]
    k = 0                                       # straight-through vertices (a side split in two) first
    while len(pts) > 4 and k < len(pts):
        a, b, c = pts[k - 1], pts[k], pts[(k + 1) % len(pts)]
        if axis(a, b) is not None and axis(a, b) == axis(b, c) and \
                (b[0] - a[0]) * (c[0] - b[0]) + (b[1] - a[1]) * (c[1] - b[1]) > 0 and \
                LineString([a, c]).distance(Point(b)) * fpp * 12 <= 0.5:
            pts.pop(k)
            k = max(0, k - 1)
        elif axis(a, b) is None and axis(b, c) is None and math.dist(a, b) <= spike and math.dist(b, c) <= spike \
                and axis(a, c) is not None and len(pts) > 4:
            pts.pop(k)                          # a small V wedge off a square side (two short slants): the side runs on
            k = max(0, k - 1)
        else:
            k += 1
    for _ in range(len(pts)):
        n = len(pts)
        if n < 6:
            break
        done = False
        for i in range(n):
            a, b, c, d = pts[i], pts[(i + 1) % n], pts[(i + 2) % n], pts[(i + 3) % n]
            ab, bc, cd = axis(a, b), axis(b, c), axis(c, d)
            if ab is None or bc is None or ab != cd or ab == bc:
                continue
            if not 0 < math.dist(b, c) <= jog:
                continue
            if (b[0] - a[0]) * (d[0] - c[0]) + (b[1] - a[1]) * (d[1] - c[1]) <= 0:
                continue                        # a U-turn (a notch or a stub), not a step
            sh = (c[0] - b[0], c[1] - b[1])
            if math.dist(a, b) <= math.dist(c, d):
                if math.dist(a, b) > side:
                    continue
                new = [(a[0] + sh[0], a[1] + sh[1])]
                idx = [i, (i + 1) % n, (i + 2) % n]
            else:
                if math.dist(c, d) > side:
                    continue
                new = [(d[0] - sh[0], d[1] - sh[1])]
                idx = [(i + 1) % n, (i + 2) % n, (i + 3) % n]
            keep = [pts[k] for k in range(n) if k not in idx]
            at = min(idx) if not (0 in idx and n - 1 in idx) else 0
            cand = keep[:at] + new + keep[at:] if at <= len(keep) else keep + new
            g = Polygon(cand)
            if not g.is_valid or abs(g.area - Polygon(pts).area) * fpp * fpp > 2.0:
                continue
            pts = cand
            done = True
            break
        if not done:
            break
    out = Polygon(pts, list(poly.interiors))
    return out if out.is_valid else poly


CHAMFER_MAX_IN = 12.0       # a slanted side this short between two square sides is a cut corner, never drawn


def square_chamfers(poly, walls_g, fpp: float):
    """Each short slanted side between two square (axis) sides turned back into the square corner it cut: the corner
    that takes in open floor when that floor is clear of the walls, else the one that leaves the wall out. The walls'
    end caps and closure ties left 4-8 in diagonal cuts at door and furring corners (Wellington A100 unit 116, 2026-12-04;
    his rule: no diagonal shortcuts)."""
    if not isinstance(poly, Polygon) or poly.is_empty:
        return poly
    pts = list(poly.exterior.coords)[:-1]
    n = len(pts)
    if n < 4:
        return poly
    lim = CHAMFER_MAX_IN / 12 / fpp
    tol = 0.05 / 12 / fpp

    def axis(a, b):                             # square to the page within 2 degrees (or a hair long)
        dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
        return min(dx, dy) <= max(tol, 0.035 * max(dx, dy))

    out, changed = [], False
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        out.append(a)
        if axis(a, b) or math.dist(a, b) > lim:
            continue
        if not (axis(pts[i - 1], a) and axis(b, pts[(i + 2) % n])):
            continue                                # a real slanted wall, not a cut corner between square sides
        best = None
        for c in ((a[0], b[1]), (b[0], a[1])):
            tri = Polygon([a, c, b])
            if tri.area <= 0:
                continue
            adds = not poly.buffer(-tol).contains(Point(c))
            on_wall = tri.intersection(walls_g).area / tri.area if not walls_g.is_empty else 0.0
            if adds and on_wall > 0.1:
                continue                            # the square corner would run into the wall: take the other
            score = (adds, -on_wall)
            if best is None or score > best[0]:
                best = (score, c)
        if best is not None:
            out.append(best[1])
            changed = True
    if not changed:
        return poly
    sq = Polygon(out, [r for r in poly.interiors]).buffer(0)
    return sq if isinstance(sq, Polygon) and not sq.is_empty and abs(sq.area - poly.area) < 0.05 * poly.area else poly


SHORT_MIN_SF = 10.0         # the walls around a hand-written ring enclose this much more than it...
SHORT_MIN_SHARE = 0.08      # ...and this share of the walls' area: the ring stops short of the walls
SIDE_ON_IN = 3.0            # a side point this close to the wall barrier or a door / opening closure is on a wall
SIDE_ON_SHARE = 0.6
SIDE_MIN_FT = 2.0


def room_check(path: Path, sheet_id: str, ft_per_pt: float, verts_norm) -> dict:
    """The walls' own read of a room ring the model wrote corner by corner (propose_floor_from_walls): {short_of_walls?,
    sides_not_on_walls}. A corner check passes a ring whose sides lie on any drawn line, so a restroom (2026-11-07) went in
    at 105 SF with its north side on the toilet-partition line and its south side on a dimension extension line, 5'-9" and
    4'-5" short of the walls, and the reply called it "corners within 0.1 in of the drawn walls". Here the room is traced
    from the walls at the ring's own floor: when the walls enclose clearly more, ``short_of_walls`` carries the walls'
    outline (``walls_verts_norm``) to revise to; ``sides_not_on_walls`` are the sides on no wall and no door or opening
    (a partition, a fixture, a dimension line). Empty when the sheet has no vector walls or the trace escapes."""
    import sheet_image
    _fname, page_no = sheet_image._parse_key(sheet_id)
    sh = _sheet(str(path), page_no, path.stat().st_mtime_ns, float(ft_per_pt))
    W, H, fpp = sh["W"], sh["H"], float(ft_per_pt)
    ring = Polygon([(x * W, y * H) for x, y in verts_norm]).buffer(0)
    if ring.is_empty or ring.area <= 0:
        return {}
    walls_g, closures = walls(sh, fpp)
    if walls_g.is_empty:
        return {}
    out = {"sides_not_on_walls": []}
    seal = unary_union([walls_g.boundary] + [c["line"] for c in closures])
    reach = SIDE_ON_IN / 12 / fpp
    pts = [(x * W, y * H) for x, y in verts_norm]
    for i, a in enumerate(pts):
        b = pts[(i + 1) % len(pts)]
        L = math.dist(a, b)
        if L * fpp < SIDE_MIN_FT:
            continue
        n = max(4, int(L * fpp))                      # a sample a foot
        on = sum(seal.distance(Point(a[0] + (b[0] - a[0]) * (k + 0.5) / n, a[1] + (b[1] - a[1]) * (k + 0.5) / n)) <= reach
                 for k in range(n))
        if on / n < SIDE_ON_SHARE:
            out["sides_not_on_walls"].append({"index": i, "from": [_num(a[0] / W), _num(a[1] / H)],
                                              "to": [_num(b[0] / W), _num(b[1] / H)], "length_ft": round(L * fpp, 1),
                                              "on_wall_share": round(on / n, 2)})
    seed = ring.representative_point()
    poly, _why, escaped = area_geometry(walls_g, closures, [], (seed.x, seed.y), fpp)
    if poly is not None and not escaped:
        poly = poly.simplify(SIMPLIFY_IN / 12 / fpp, preserve_topology=True)
        if isinstance(poly, MultiPolygon):
            poly = max(poly.geoms, key=lambda g: g.area)
        extra = poly.difference(ring).area * fpp * fpp
        inside = ring.difference(poly.buffer(reach)).area <= 0.05 * ring.area
        if inside and extra >= SHORT_MIN_SF and extra >= SHORT_MIN_SHARE * poly.area * fpp * fpp:
            out["short_of_walls"] = {"ring_sf": round(_sf(ring, fpp), 1), "walls_sf": round(_sf(poly, fpp), 1),
                                     "missing_sf": round(extra, 1), "walls_verts_norm": _poly_norm(poly, W, H)[0]}
    return out


HATCH_BAND_IN = (2.0, 16.0)  # two parallel faces this far apart with diagonal hatch between them are a wall band
HATCH_BAND_MIN = 4           # ...at least this many hatch strokes between the same two faces
CLIP_MIN_SF = 0.5            # a ring over the walls by less than this is left as drawn


def hatched_bands(sh: dict, fpp: float) -> list:
    """Wall bands drawn as two parallel axis-aligned faces with diagonal hatch between them (a stud wall, an S.S. panel
    wall drawn hatched), as polygons in page points. The Plan Indexer's runs can miss these thin hatched walls (Pizza Hut
    A1.0 2026-12-04: the kitchen's 3-5/8" and 6" stud walls), and a floor ring then ran over them. Each band spans the
    stretch both faces run. Cached on the sheet record."""
    import numpy as np
    memo = sh.setdefault("_hatched", {})
    key = round(float(fpp), 9)
    if key in memo:
        return memo[key]
    segs = sh["segs"]
    out = []
    if len(segs):
        d = segs[:, 2:] - segs[:, :2]
        L = np.hypot(d[:, 0], d[:, 1])
        tmin, tmax = HATCH_BAND_IN[0] / 12 / fpp, HATCH_BAND_IN[1] / 12 / fpp
        ang = np.degrees(np.arctan2(np.abs(d[:, 1]), np.abs(d[:, 0])))
        diag = np.where((L > 0) & (L <= tmax * 1.6) & (ang >= 20) & (ang <= 70))[0]
        long_min = PARTITION_MIN_FT / fpp
        for axis in (0, 1):                     # 0: horizontal faces (bands run along x), 1: vertical faces
            along, across = (0, 1) if axis == 0 else (1, 0)
            flat = (np.abs(d[:, across]) <= 0.02 * np.maximum(L, 1e-9)) & (L >= long_min)
            fi = np.where(flat)[0]
            if not len(fi) or not len(diag):
                continue
            pos = (segs[fi, across] + segs[fi, across + 2]) / 2
            lo = np.minimum(segs[fi, along], segs[fi, along + 2])
            hi = np.maximum(segs[fi, along], segs[fi, along + 2])
            order = np.argsort(pos)
            pos_s = pos[order]
            groups: dict = {}

            def face(x, y):
                # the flat faces passing within 0.8 pt of the point
                k0, k1 = np.searchsorted(pos_s, y - 0.8), np.searchsorted(pos_s, y + 0.8)
                ks = order[k0:k1]
                return [int(k) for k in ks if lo[k] - 0.8 <= x <= hi[k] + 0.8]

            for i in diag:
                p, q = segs[i, :2], segs[i, 2:]
                gap = abs(p[across] - q[across])
                if not tmin <= gap <= tmax:
                    continue
                fa, fb = face(p[along], p[across]), face(q[along], q[across])
                if not fa or not fb:
                    continue
                ka, kb = fa[0], fb[0]
                if ka == kb:
                    continue
                k = (min(ka, kb), max(ka, kb))
                g = groups.setdefault(k, [math.inf, -math.inf, 0])
                g[0] = min(g[0], p[along], q[along])
                g[1] = max(g[1], p[along], q[along])
                g[2] += 1
            for (ka, kb), (a0, a1, cnt) in groups.items():
                if cnt < HATCH_BAND_MIN:
                    continue
                a0, a1 = max(lo[ka], lo[kb]), min(hi[ka], hi[kb])     # the stretch both faces run: the wall
                c0, c1 = sorted((pos[ka], pos[kb]))
                if a1 - a0 <= 0:
                    continue
                out.append(box(a0, c0, a1, c1) if axis == 0 else box(c0, a0, c1, a1))
    memo[key] = out
    return out


def clip_to_walls(path: Path, sheet_id: str, ft_per_pt: float, verts_norm) -> dict:
    """A hand-written floor ring with the drawn wall bands taken out of it (floor never runs over a wall): the walls the
    traces use plus the hatched wall bands (hatched_bands). When the ring loses CLIP_MIN_SF or more, returns
    {verts_norm, over_walls_sf, dropped_sf}: the largest piece left (a tab past a wall, cut off by it, is dropped and
    counted in dropped_sf). {} when the ring is clear of the walls, the sheet has no vector walls, or the clip would
    leave a ring with holes or nothing."""
    import sheet_image
    _fname, page_no = sheet_image._parse_key(sheet_id)
    sh = _sheet(str(path), page_no, path.stat().st_mtime_ns, float(ft_per_pt))
    W, H, fpp = sh["W"], sh["H"], float(ft_per_pt)
    ring = Polygon([(x * W, y * H) for x, y in verts_norm]).buffer(0)
    if ring.is_empty or ring.area <= 0 or not isinstance(ring, Polygon):
        return {}
    walls_g, _closures = walls(sh, fpp)
    bands = hatched_bands(sh, fpp)
    wall_all = unary_union([walls_g] + bands) if bands else walls_g
    if wall_all.is_empty:
        return {}
    over = ring.intersection(wall_all).area * fpp * fpp
    if over < CLIP_MIN_SF:
        return {}
    left = ring.difference(wall_all)
    pieces = [g for g in _parts(left) if g.area > 0]
    if not pieces:
        return {}
    keep = max(pieces, key=lambda g: g.area)
    keep = Polygon(keep.exterior).simplify(SIMPLIFY_IN / 12 / fpp / 4, preserve_topology=True)
    if not isinstance(keep, Polygon) or keep.is_empty or keep.area < 0.5 * ring.area:
        return {}                               # the walls would eat most of the room: leave it for the checks to name
    dropped = sum(g.area for g in pieces if g is not max(pieces, key=lambda g: g.area)) * fpp * fpp
    coords = list(keep.exterior.coords)[:-1]
    return {"verts_norm": [[_num(x / W), _num(y / H)] for x, y in coords],
            "over_walls_sf": round(over, 1), "dropped_sf": round(dropped, 1)}


def from_outline(path: Path, sheet_id: str, ft_per_pt: float, verts_norm, holes_norm=()) -> dict:
    """trace()'s reply for an outline already drawn (a shape on the canvas to split), its sides read the same way."""
    import sheet_image
    _fname, page_no = sheet_image._parse_key(sheet_id)
    sh = _sheet(str(path), page_no, path.stat().st_mtime_ns, float(ft_per_pt))
    W, H, fpp = sh["W"], sh["H"], float(ft_per_pt)
    poly = Polygon([(x * W, y * H) for x, y in verts_norm], [[(x * W, y * H) for x, y in h] for h in holes_norm or []]).buffer(0)
    if not isinstance(poly, Polygon) or poly.is_empty:
        return {"status": "bad_outline", "reason": "the shape's outline is not one valid polygon"}
    _walls, closures = walls(sh, fpp)
    c = poly.representative_point()
    return {"status": "ok", "seed_norm": [_num(c.x / W), _num(c.y / H)], **describe(sh, poly, closures, [], fpp), "_poly": poly}


def describe(sh, poly, closures, bounds, fpp) -> dict:
    """verts_norm, holes_norm, sf, perimeter, sides and their sources, the closures crossed, the room labels inside."""
    W, H = sh["W"], sh["H"]
    ext, hn = _poly_norm(poly, W, H)
    sd = sides(sh, poly, closures, bounds, fpp)
    used = sorted({s["closure"] for s in sd if "closure" in s})
    crossed = []
    for k in used:
        c = closures[k]
        if c["kind"] == "window":
            continue
        (ax, ay), (bx, by) = c["line"].coords[0], c["line"].coords[-1]
        crossed.append({"kind": c["kind"], "width_ft": c["width_ft"], "from": [_num(ax / W), _num(ay / H)],
                        "to": [_num(bx / W), _num(by / H)]})
    for s in sd:
        s.pop("closure", None)
    tally: dict = {}
    for s in sd:
        tally[s["source"]] = round(tally.get(s["source"], 0.0) + s["length_ft"], 2)
    return {"verts_norm": ext, "holes_norm": hn, "sf": round(_sf(poly, fpp), 2),
            "holes_sf": [round(Polygon(r).area * fpp * fpp, 2) for r in poly.interiors],
            "perimeter_lf": round(poly.exterior.length * fpp, 2), "side_lf_by_source": tally,
            "closed_without_line": [s for s in sd if s["source"] == "closed_without_line"],
            "openings_crossed": crossed, "labels_inside": labels_inside(poly, sh["words"]), "sides": sd}


# ── split: along drawn / given lines, or by the finish plan's hatch extents ─────────────────────────────────────────────────
HATCH_MIN_LINES = 4         # a floor pattern: this many parallel lines at one pitch
HATCH_PITCH_IN = (2.0, 72.0)
HATCH_MIN_LF = 40.0
HATCH_SAME = 0.6            # two line families overlapping this share of the smaller one draw one finish (a grid's two ways)


def _families(sh, fpp, room):
    """Parallel hairline families inside ``room`` (a floor pattern's lines, one pen: angle, width and grey):
    [{angle, pen, pitch_in, region, lf}]."""
    import numpy as np
    s, w, lum = sh["segs"], sh["widths"], sh["lum"]
    pens = wall_pens(sh, fpp)
    thin = (w < min(pens)) if pens else (w <= 0.3)
    x0, y0, x1, y1 = room.bounds
    keep = ~sh["curve"] & ~sh["fillonly"] & thin
    keep &= (np.maximum(s[:, 0], s[:, 2]) >= x0) & (np.minimum(s[:, 0], s[:, 2]) <= x1)
    keep &= (np.maximum(s[:, 1], s[:, 3]) >= y0) & (np.minimum(s[:, 1], s[:, 3]) <= y1)
    idx0 = np.where(keep)[0]
    if not len(idx0):
        return []
    s, w, lum = s[idx0], np.round(w[idx0], 3), lum[idx0]
    L = np.hypot(s[:, 2] - s[:, 0], s[:, 3] - s[:, 1])
    ang = np.round(np.degrees(np.arctan2(s[:, 3] - s[:, 1], s[:, 2] - s[:, 0])) % 180.0) % 180
    pmin, pmax = HATCH_PITCH_IN[0] / 12 / fpp, HATCH_PITCH_IN[1] / 12 / fpp
    out = []
    keys = {}
    for i, k in enumerate(zip(ang.tolist(), w.tolist(), lum.tolist())):
        keys.setdefault(k, []).append(i)
    for (a, pw, lu), idx in keys.items():
        idx = np.asarray(idx)
        if len(idx) < HATCH_MIN_LINES or L[idx].sum() * fpp < HATCH_MIN_LF:
            continue
        th = math.radians(a)
        u, n = np.array([math.cos(th), math.sin(th)]), np.array([-math.sin(th), math.cos(th)])
        seg = s[idx]
        c = (seg[:, :2] @ n + seg[:, 2:] @ n) / 2
        offs = np.unique(np.round(c, 1))
        gaps = np.diff(offs)
        gaps = gaps[(gaps >= pmin) & (gaps <= pmax)]
        if len(gaps) < HATCH_MIN_LINES - 1:
            continue
        p = float(np.median(gaps))
        t0, t1 = np.minimum(seg[:, :2] @ u, seg[:, 2:] @ u), np.maximum(seg[:, :2] @ u, seg[:, 2:] @ u)
        strips = [LineString([tuple(u * t0[i] + n * c[i]), tuple(u * t1[i] + n * c[i])]).buffer(p * 1.05, cap_style=2)
                  for i in range(len(c)) if t1[i] > t0[i]]
        region = unary_union(strips).intersection(room)
        if region.area * fpp * fpp >= 10.0:
            out.append({"angle": float(a), "pen": (float(pw), int(lu)), "pitch_in": round(p * fpp * 12, 1), "region": region,
                        "lf": round(float(L[idx].sum() * fpp), 1)})
    return out


def hatch_fields(sh, fpp, room) -> list:
    """The floor patterns drawn inside ``room``, each its own extent: [{region, hatch: [{angle, pitch_in}], sf}].
    A pattern's extent is read from where its lines stop: each family of parallel lines covers out to one pitch beside its
    lines and exactly to their ends, so a grid's two ways (or a grid and its diagonal) meet at the true edge where they are
    intersected. Families that overlap are one finish."""
    fams = _families(sh, fpp, room)
    groups: list = []
    for f in sorted(fams, key=lambda f: -f["region"].area):
        for g in groups:
            ref = g[0]["region"]
            if g[0]["pen"] == f["pen"] and ref.intersection(f["region"]).area >= HATCH_SAME * min(ref.area, f["region"].area):
                g.append(f)
                break
        else:
            groups.append([f])
    out = []
    for g in groups:
        big = max(x["region"].area for x in g)
        main = [x for x in g if x["region"].area >= 0.7 * big]
        region = main[0]["region"]
        for x in main[1:]:
            region = region.intersection(x["region"])
        if region.area * fpp * fpp < 10.0:
            continue
        if len(g) < 2 and len(fams) > 1:
            continue                       # one way of lines alone over the room is a leader or casework run, not a pattern
        out.append({"region": region, "hatch": sorted({(x["angle"], x["pitch_in"]) for x in g}), "sf": region.area * fpp * fpp})
    return sorted(out, key=lambda r: -r["sf"])


def _pieces_from_fields(room, fields, fpp):
    """Disjoint pieces of ``room`` per field; floor no pattern covers (under casework, a masked label) goes to the piece it
    shares the longest edge with. Returns ([(poly, field index)], sf given to neighbours)."""
    taken = Polygon()
    pieces = []
    for k, f in enumerate(fields):
        g = f["region"].intersection(room).difference(taken)
        g = g.buffer(0)
        if g.area * fpp * fpp >= 1.0:
            pieces.append([g, k])
            taken = taken.union(g)
    rest = room.difference(taken)
    moved = 0.0
    for r in _parts(rest):
        if not pieces:
            break
        best = max(pieces, key=lambda pk: r.buffer(1.0).intersection(pk[0]).area)
        if r.buffer(1.0).intersection(best[0]).area <= 0:
            continue
        best[0] = best[0].union(r).buffer(0)
        moved += r.area * fpp * fpp
    return pieces, moved


def split_by_lines(room, lines):
    """``room`` cut along each line (extended a little past both ends so a line drawn to a wall face reaches it)."""
    pieces = [room]
    for ln in lines:
        (ax, ay), (bx, by) = ln.coords[0], ln.coords[-1]
        L = math.hypot(bx - ax, by - ay)
        if L <= 0:
            continue
        ux, uy = (bx - ax) / L, (by - ay) / L
        ext = LineString([(ax - ux * 6, ay - uy * 6)] + list(ln.coords)[1:-1] + [(bx + ux * 6, by + uy * 6)])
        nxt = []
        for p in pieces:
            try:
                nxt += [g for g in _split(p, ext).geoms if isinstance(g, Polygon) and g.area > 0]
            except Exception:   # noqa: BLE001 - a line that does not cross this piece leaves it whole
                nxt.append(p)
        pieces = nxt
    return pieces


TAG = re.compile(r"^[A-Z]{1,4}-?\d{1,3}[A-Z]?$")
REGISTER_MIN = 0.3          # share of the floor plan's wall length the finish plan's walls must overlay


def tags_inside(poly, words):
    """Finish / base tags printed inside (FT-1, FTB-2, CPT-3): the evidence for which finish a pattern is."""
    found = []
    for t, x0, y0, x1, y1 in words:
        tt = t.strip(".,:").upper()
        for part in tt.split(","):
            if TAG.match(part) and poly.covers(Point((x0 + x1) / 2, (y0 + y1) / 2)):
                found.append(part)
    return sorted(set(found))


def split(path: Path, sheet_id: str, ft_per_pt: float, *, verts_norm, holes_norm=(), lines_norm=(), by_hatch=False,
          hatch_path: Path | None = None, hatch_sheet_id: str | None = None) -> dict:
    """{status, pieces: [{verts_norm, holes_norm, sf, hatch?, labels_inside}], ...}: one outline cut along lines (a transition
    or finish line read off the drawing, or the person's line) or by the sheet's floor patterns (by_hatch)."""
    import sheet_image
    _fname, page_no = sheet_image._parse_key(sheet_id)
    sh = _sheet(str(path), page_no, path.stat().st_mtime_ns, float(ft_per_pt))
    W, H, fpp = sh["W"], sh["H"], float(ft_per_pt)
    room = Polygon([(x * W, y * H) for x, y in verts_norm], [[(x * W, y * H) for x, y in h] for h in holes_norm or []]).buffer(0)
    if room.is_empty or room.area <= 0:
        return {"status": "bad_outline", "reason": "verts_norm is not a valid outline"}
    out, moved, unmatched = [], 0.0, None
    if by_hatch:
        from shapely import affinity
        hs, reg = sh, None
        if hatch_sheet_id and hatch_sheet_id != sheet_id:
            # the finish plan is its own sheet: lay this outline on it by the walls both sheets draw (same scale)
            _f, hp = sheet_image._parse_key(hatch_sheet_id)
            hs = _sheet(str(hatch_path), hp, hatch_path.stat().st_mtime_ns, float(ft_per_pt))
            reg = register(sh, hs, fpp)
            if reg["score"] < REGISTER_MIN:
                return {"status": "not_registered", "registration": reg, "reason": "the finish plan's walls do not overlay "
                        "this sheet's at one scale: split on the finish plan itself (trace there and split_by_hatch)"}
        room_h = affinity.translate(room, reg["dx"], reg["dy"]) if reg else room
        fields = hatch_fields(hs, fpp, room_h)
        if reg:
            for f in fields:
                f["tags"] = tags_inside(f["region"], hs["words"])
                f["region"] = affinity.translate(f["region"], -reg["dx"], -reg["dy"])
        else:
            for f in fields:
                f["tags"] = tags_inside(f["region"], hs["words"])
        if len(fields) < 2:
            return {"status": "one_pattern" if fields else "no_pattern",
                    "reason": ("one floor pattern covers the whole outline: it is one finish, propose it whole under that "
                               "finish (pattern_tags / the legend say which)") if fields else
                              ("no floor pattern drawn inside the outline on this sheet: name the finish plan as "
                               "split_hatch_sheet_id, or pass the drawn finish line as split_lines_norm"),
                    **({"registration": reg} if reg else {}),
                    "patterns": [{"hatch": [{"angle": a, "pitch_in": p} for a, p in f["hatch"]], "sf": round(f["sf"], 2),
                                  "pattern_tags": f.get("tags") or []} for f in fields]}
        pieces, moved = _pieces_from_fields(room, fields, fpp)
        for g, k in pieces:
            for part in _parts(g.simplify(SIMPLIFY_IN / 12 / fpp, preserve_topology=True)):
                if part.area * fpp * fpp < 1.0:
                    continue
                ext, hn = _poly_norm(part, W, H)
                out.append({"verts_norm": ext, "holes_norm": hn, "sf": round(_sf(part, fpp), 2), "pattern": k,
                            "hatch": [{"angle": a, "pitch_in": p} for a, p in fields[k]["hatch"]],
                            "pattern_tags": fields[k].get("tags") or [],
                            "labels_inside": labels_inside(part, sh["words"]), "_poly": part})
    else:
        lines = [LineString([(x * W, y * H) for x, y in ln]) for ln in lines_norm or [] if len(ln) >= 2]
        if not lines:
            return {"status": "no_lines", "reason": "pass lines_norm (the drawn finish / transition line) or by_hatch:true"}
        for part in split_by_lines(room, lines):
            ext, hn = _poly_norm(part, W, H)
            out.append({"verts_norm": ext, "holes_norm": hn, "sf": round(_sf(part, fpp), 2),
                        "labels_inside": labels_inside(part, sh["words"]), "_poly": part})
        unmatched = [i for i, ln in enumerate(lines) if not room.buffer(-1.0).intersects(ln)]
    return {"status": "ok", "pieces": sorted(out, key=lambda r: -r["sf"]), "total_sf": round(_sf(room, fpp), 2),
            **({"registration": reg} if by_hatch and reg else {}),
            **({"unhatched_sf_given_to_neighbours": round(moved, 2)} if moved else {}),
            **({"lines_not_crossing": unmatched} if unmatched else {})}


# ── registration: the same building drawn on two sheets at one scale (floor plan -> finish plan) ───────────────────────
def register(sa: dict, sb: dict, fpp: float) -> dict:
    """The translation (points) that lays sheet A's walls on sheet B's: votes over pairs of parallel wall runs of like length
    (horizontal runs give dy, vertical runs dx), then the share of A's run length landing on a B run. {dx, dy, score}."""
    from collections import Counter

    def axis_runs(sh):
        hs, vs = [], []
        for r in sh["runs"]:
            (px, py), (qx, qy) = r["p"], r["q"]
            L = math.hypot(qx - px, qy - py)
            if L * fpp < 3.0:
                continue
            if abs(qy - py) <= 0.01 * L:
                hs.append(((py + qy) / 2, min(px, qx), max(px, qx), L))
            elif abs(qx - px) <= 0.01 * L:
                vs.append(((px + qx) / 2, min(py, qy), max(py, qy), L))
        return hs, vs

    ha, va = axis_runs(sa)
    hb, vb = axis_runs(sb)
    tol = 1.0 / fpp

    def vote(A, B):
        c = Counter()
        for a in A:
            for b in B:
                if abs(a[3] - b[3]) <= tol:
                    c[round(b[0] - a[0])] += min(a[3], b[3])
        return c

    cy, cx = vote(ha, hb), vote(va, vb)
    if not cy or not cx:
        return {"dx": 0.0, "dy": 0.0, "score": 0.0}
    # the along-axis shift agreeing with the across-axis vote: pick the (dx, dy) pair whose runs overlay best
    best = None
    for dy, _w in cy.most_common(6):
        for dx, _w2 in cx.most_common(6):
            sc = _overlay(ha, va, hb, vb, dx, dy)
            if best is None or sc > best[2]:
                best = (dx, dy, sc)
    dx, dy, sc = best
    return {"dx": float(dx), "dy": float(dy), "score": round(sc, 2)}


def _overlay(ha, va, hb, vb, dx, dy, tol=3.0):
    tot = got = 0.0
    for A, B, sa, sb in ((ha, hb, dy, dx), (va, vb, dx, dy)):
        for c, lo, hi, L in A:
            tot += L
            for c2, lo2, hi2, _ in B:
                if abs(c + sa - c2) <= tol:
                    got += max(0.0, min(hi + sb, hi2) - max(lo + sb, lo2))
    return got / tot if tot else 0.0
