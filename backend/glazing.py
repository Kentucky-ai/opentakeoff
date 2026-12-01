"""Glazing behind a room's edge: where base must not run.

Live 2026-10-18, Restaurant Multi-Trade A1.1: the lobby's vinyl base B-M2 came out 55.7 LF against the human takeoff's
26.77 LF. The wall hug (wall_boxes.ring_wall_runs) keeps every ring edge with a wall line behind it, and a storefront is
drawn with wall-like lines. Base never runs along a storefront, a window wall or glazing in a wall, so this module reads
what is behind each stretch of a base run from the sheet's own vectors, and the run is cut where it is glass.

The test, at every half foot along a run, looks out of the room ACROSS the wall with a short probe:
  glass   three or more lines parallel to the edge inside a band no deeper than GLASS_BAND_FT (frame faces and the glass
          line between them: Multi-Trade's storefront reads 0.0 / 0.19 / 0.38 ft), and nothing in that band that marks a
          built wall: no hatch line crossing at an angle (a hatched partition), no filled poché, no curve (insulation).
  wall    anything else: a hatched or filled wall, a two-line stud partition, a deep multi-wythe wall, an open edge.
A stretch of glass shorter than GLASS_MIN_FT is a mullion or jamb detail, not glazing, and stays base.

Deterministic, no model call. Everything is in feet on the sheet (page points x ft_per_pt) unless named _norm.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import numpy as np

STEP_FT = 0.5                  # sample spacing along a run
SLIVER_FT = 1.5               # a part of a room narrower than this is a wall body inside a merged area, not floor
SLIVER_SNAP_FT = 0.25          # an edge this far from the room's core boundary belongs to such a sliver
WHITE_LUM = 240               # a stroke this light is a white mask, not a line
FAR_FACE_BAND_FT = 0.15      # lines this close outside the edge are its own face's (doubled / sill)
FAR_FACE_IN_FT = 1.0          # a wall this close on the room's side of an edge, with nothing outside: its far face
OPEN_MIN_FT = 1.0             # an open or sliver reading shorter than this is a corner, not an opening
DOOR_REACH_FT = 4.0           # a door's swing lies within this of its opening
OPEN_FACES_FT = 0.6           # a wall between two rooms shows both its faces this close to the edge
WALL_FACES_MIN_FT = 0.2        # a wall's two faces are at least this far apart (2.4"): closer lines are a finish break's
POCHE_PROBE_FT = (0.25, 0.4)   # depths outside an edge read for a wall's solid fill
OPEN_PROBE_FT = 0.12           # another room's floor this close outside an edge: no wall between them
PROBE_IN_FT = 0.25             # the probe starts this far inside the room (the ring sits on the wall face, give or take)
PROBE_OUT_FT = 1.2             # and reaches this far out across the wall
GLASS_BAND_FT = 0.8            # frame + glass lines all inside a band this deep
GLASS_FIRST_FT = 0.35          # the first line of the band no farther than this from the ring
GLASS_MIN_LINES = 3
GLASS_MIN_FT = 1.5             # a shorter glass stretch is a jamb or mullion detail
DOOR_BRIDGE_FT = 4.0           # a wall reading this short between two glass stretches is a storefront door
COUNTER_DEPTH_FT = (0.5, 4.0)  # a counter's front face, this far in front of the hairline it backs onto
BAND_GAP_FT = 0.25             # an open gap this wide ends the wall or frame behind the edge
SILL_GAP_FT = 0.35             # ...except after one lone line on the edge itself: a sill or inside finish line with the frame
                               # this close behind it (Office A801's storefront from its inside face: 0.0 / 0.30 / 0.57 /
                               # 0.65 / 0.72). A face drawn doubled is never that line (Set G A130: 0.0 / 0.05 /
                               # 0.36 / 0.48 is a partition)
BEHIND_FT = 0.5               # hatch this close behind the far face makes it a built-up wall
JOG_FT = 0.3                  # a ring edge shorter than this is a jog; longer ones are read (a ring stepping
                               # mullion to mullion is read through its neighbours)
MULLION_REACH_FT = 6.0        # a frame shows a mullion or stop at least this often along its length
# A storefront set INTO the wall's depth, read bay by bay (live 2026-10-20, Restaurant A110: the dining room's
# north storefront SF 2 sits 0.33-0.75 ft out from the room's edge, behind a light head line on the edge, and the band
# read never reached it: 0.0 / 0.05 / 0.33 / 0.61 / 0.69 / 0.75). Each bay's frame faces and glass lines run from one
# mullion to the next and stop there; a wall's faces run on past the ticks and studs drawn in it.
STOREFRONT_TAG = re.compile(r"^(SF|S\.F\.|CW|C\.W\.)(-?\d+[A-Z]?)?$|^STOREFRONTS?$|^CURTAIN$")
STOREFRONT_TAG_FT = 12.0     # a storefront bay's tag is printed this close to it
BAY_FT = (0.75, 8.0)           # one bay, mullion to mullion
BAY_STOP_FT = 0.05             # a bay line ends this close to the mullion that stops it
BAY_DEPTH_FT = 1.0             # a mullion (a stroke across the frame) is no longer than this
MULLION_W_FT = (0.05, 0.6)     # a mullion drawn as a box: its other side this far on, or the next bay starting there
BAY_MIN_LINES = 3              # frame faces and glass between, stopped by the same two mullions
BAY_HATCH_MIN = 3              # parallel hatch strokes across a bay that make it a built wall, not a tag drawn over glass
FACE_PAIR_FT = 0.08            # two lines this close are one face drawn doubled
MIN_RUN_FT = 0.75              # a piece of base left alone between two cuts, shorter than this, is a mullion, a jamb face or
                               # a corner stub, not a run anyone installs (live 2026-10-19: Office A801's 0.5 LF pieces
                               # between storefront glass, Set R's 0.06 / 0.08 LF corner bits; owner: "base where
                               # it needs to be and no where else")
CASEWORK_W = 0.35              # pt: a band of only these hairlines is casework, a counter or equipment, not a wall
PARALLEL_DEG = 10.0
HATCH_DEG = (15.0, 75.0)
SEG_CURVE, SEG_FILLONLY = 1, 4
PAD_FT = 3.0
NEAR_PAD_FT = 0.05              # a probe's box is widened by this before asking the index (endpoint tolerance)


def _box(*pts, pad: float = NEAR_PAD_FT) -> tuple:
    """The bounding box of points (feet), padded."""
    xs, ys = [float(p[0]) for p in pts], [float(p[1]) for p in pts]
    return min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad


_TAG_CACHE: dict = {}           # (file, sheet, mtime, size) -> storefront tag centres, page fractions


_RAISED_CACHE: dict = {}        # (file, sheet, mtime, size) -> centres of tags whose type elevation shows a sill


def _raised_tags_norm(source_dir, sheet_id: str) -> np.ndarray:
    """Centres (page fractions) of the storefront tags on the sheet whose TYPE ELEVATION stands the glass on a wall (a sill
    dimensioned above the floor, storefront_sill): base runs on under those (live 2026-11-06, restaurant A110 / A500:
    SF1 and SF 2 sit 1'-7" and 1'-8" above LEVEL 01, and their dining base was cut)."""
    import floor_model_check
    import sheet_image
    import storefront_sill
    from canvas_export import _parse_key
    try:
        st = (Path(source_dir) / Path(_parse_key(sheet_id)[0]).name).stat()
        ck = (str(Path(source_dir).resolve()), sheet_id, st.st_mtime_ns, st.st_size)
    except (OSError, TypeError, ValueError):
        ck = None
    if ck is not None and ck in _RAISED_CACHE:
        return _RAISED_CACHE[ck]
    pts = []
    try:
        # The sheet's own storefront tags first: the type-elevation read (storefront_sill.sills) opens every page of the
        # set (4.4 s and ~1.4 GB on a 56-page restaurant set, bench 2026-11-07), so it runs only for a sheet that has one.
        w, h, _rot = sheet_image.sheet_page_pt(source_dir, sheet_id)
        words = [(b[0] * w, b[1] * h, b[2] * w, b[3] * h, str(x.get("text") or ""))
                 for x in floor_model_check.native_words(source_dir, sheet_id)
                 for b in [x.get("bbox") or []] if len(b) == 4]
        tags = list(storefront_sill.tags_in_words(words))
        if tags and storefront_sill.sills(source_dir):
            for k, b in tags:
                if storefront_sill.above_floor(source_dir, k):
                    pts.append(((b[0] + b[2]) / 2 / w, (b[1] + b[3]) / 2 / h))
    except Exception:   # noqa: BLE001 - no type read: the plan's tag stands (storefront to the floor)
        pts = []
    out = np.asarray(pts, dtype=float) if pts else np.zeros((0, 2))
    if ck is not None:
        if len(_RAISED_CACHE) >= 32:
            _RAISED_CACHE.pop(next(iter(_RAISED_CACHE)))
        _RAISED_CACHE[ck] = out
    return out


def _storefront_tags_norm(source_dir, sheet_id: str) -> np.ndarray:
    """Centres (page fractions) of the storefront / curtain wall tags printed on the sheet, read once per page file.
    Every room's Reader asked for the page's words again (live 2026-10-21, Delta #5: 61 text reads, 13 of a click's 20 s)."""
    import floor_model_check
    from canvas_export import _parse_key
    try:
        st = (Path(source_dir) / Path(_parse_key(sheet_id)[0]).name).stat()
        key = (str(Path(source_dir).resolve()), sheet_id, st.st_mtime_ns, st.st_size)
    except (OSError, TypeError, ValueError):
        key = None
    if key is not None and key in _TAG_CACHE:
        return _TAG_CACHE[key]
    pts = []
    try:
        for w in floor_model_check.native_words(source_dir, sheet_id):
            b = w.get("bbox") or []
            if len(b) == 4 and STOREFRONT_TAG.match(str(w.get("text") or "").strip().upper()):
                pts.append(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))
    except Exception:   # noqa: BLE001 - no words read: no storefront is known
        pts = []
    out = np.asarray(pts, dtype=float) if pts else np.zeros((0, 2))
    if key is not None:
        if len(_TAG_CACHE) >= 32:
            _TAG_CACHE.pop(next(iter(_TAG_CACHE)))
        _TAG_CACHE[key] = out
    return out


def _segments(source_dir: Path, sheet_id: str, bbox_norm, fx: float, fy: float):
    """(N x 4 segments in feet, flags, stroke widths in pt, white mask) around a box."""
    s, flags, widths, lum = segments_lum(source_dir, sheet_id, bbox_norm, fx, fy)
    return s, flags, widths, lum >= WHITE_LUM


def segments_lum(source_dir: Path, sheet_id: str, bbox_norm, fx: float, fy: float):
    """_segments with each segment's luminance (0 black .. 255 white) in place of the white mask: a fill's grey
    (existing walls drawn as poche) is told from a white mask and from black ink"""
    import sheet_image
    x0, y0, x1, y1 = bbox_norm
    px, py = PAD_FT / fx, PAD_FT / fy
    crop = (max(0.0, x0 - px), max(0.0, y0 - py), min(1.0, x1 + px), min(1.0, y1 + py))
    parts = []

    def take(box, depth=0):
        # The extractor stops at its segment cap; a big room's box on a stippled sheet passes it (live 2026-10-18,
        # Set G A130's gym: its concrete stipple hid the free-standing L wall, read as no wall at all), so a
        # truncated box is read again in quarters (the page walk is cached: each pass is a filter).
        d = sheet_image.extract_sheet_vectors(source_dir, sheet_id, crop=box, include_luminance=True)
        if d.get("truncated") and depth < 6:
            bx0, by0, bx1, by1 = box
            mx, my = (bx0 + bx1) / 2, (by0 + by1) / 2
            for q in ((bx0, by0, mx, my), (mx, by0, bx1, my), (bx0, my, mx, by1), (mx, my, bx1, by1)):
                take(q, depth + 1)
            return
        n = len(d.get("segs") or [])
        if n:
            parts.append((np.asarray(d["segs"], dtype=float).reshape(-1, 4), np.asarray(d.get("flags") or [0] * n, dtype=int),
                          np.asarray(d.get("widths") or [0.0] * n, dtype=float), np.asarray(d.get("lum") or [0] * n, dtype=int)))
    take(crop)
    if not parts:
        return np.zeros((0, 4)), np.zeros(0, dtype=int), np.zeros(0), np.zeros(0, dtype=int)
    s, flags, widths, lum = (np.concatenate([q[i] for q in parts]) for i in range(4))
    if len(parts) > 1:              # a segment with one end in each of two quarters came back twice
        # a line drawn twice in one place (a white fill's edge under the black stroke: Jefferson Barracks A-401's CMU
        # walls) keeps its visible copy, never only the white one, which is then dropped as a mask
        order = np.argsort(lum >= WHITE_LUM, kind="stable")
        _, first = np.unique(np.round(s[order], 7), axis=0, return_index=True)
        first = np.sort(order[first])
        s, flags, widths, lum = s[first], flags[first], widths[first], lum[first]
    s = s * np.array([fx, fy, fx, fy])
    # white strokes and fills are masks drawn over the plan (Office A801 has 1,684): kept for the glass read (panes and
    # mullion fills are often white), never counted as a line someone can see outside a wall
    return s, flags, widths, lum


class Reader:
    """The sheet's linework around one room, for probing what is behind its edges."""

    def __init__(self, source_dir: Path, sheet_id: str, ring_norm: list, ft_per_pt: float):
        import sheet_image
        from shapely.geometry import Polygon
        w, h, _rot = sheet_image.sheet_page_pt(source_dir, sheet_id)
        self.fx, self.fy = w * ft_per_pt, h * ft_per_pt
        xs, ys = [p[0] for p in ring_norm], [p[1] for p in ring_norm]
        self.segs, self.flags, self.widths, self.white = _segments(source_dir, sheet_id, (min(xs), min(ys), max(xs), max(ys)),
                                                                   self.fx, self.fy)
        d = self.segs[:, 2:] - self.segs[:, :2]
        self.len = np.hypot(d[:, 0], d[:, 1])
        keep = self.len > 1e-6
        self.segs, self.flags, self.len, d = self.segs[keep], self.flags[keep], self.len[keep], d[keep]
        self.widths, self.white = self.widths[keep], self.white[keep]
        self.dir = d / self.len[:, None] if len(d) else d
        long_w = self.widths[self.len >= 3.0]
        self.wall_w = float(np.percentile(long_w, 75)) if len(long_w) else 0.0   # the sheet's wall stroke, roughly
        self.room = Polygon([(p[0] * self.fx, p[1] * self.fy) for p in ring_norm]).buffer(0)
        self.core, self.neighbours = None, None
        self._source_dir, self._sheet_id, self._sf_pts = source_dir, sheet_id, None
        self._tree = None
        self.ft_per_pt, self._figs = ft_per_pt, None

    def _near(self, box) -> np.ndarray:
        """Indices (ascending) of the segments whose bounding box meets `box` (feet). Every probe below is a short
        segment or a small region, and a segment it can hit has its bounding box inside the probe's: asking an index
        for those, instead of testing every segment of the room's crop, gives the same hits in the same order (Delta #5:
        ~1,900 probes per click against the whole crop each time)."""
        if getattr(self, "_tree", None) is None:
            import shapely
            self._tree = shapely.STRtree(shapely.linestrings(self.segs.reshape(-1, 2, 2))) if len(self.segs) else False
        if self._tree is False:
            return np.zeros(0, dtype=int)
        import shapely
        return np.sort(self._tree.query(shapely.box(*box)))

    def with_rooms(self, others_norm: list) -> "Reader":
        """Read open sides and slivers too: `others_norm` are the other floor rings on the sheet (page fractions)."""
        from shapely.geometry import Polygon
        from shapely.prepared import prep
        core = self.room.buffer(-SLIVER_FT / 2, join_style=2).buffer(SLIVER_FT / 2, join_style=2)
        self.core = core if not core.is_empty else None
        polys = []
        for ring in others_norm:
            try:
                g = Polygon([(p[0] * self.fx, p[1] * self.fy) for p in ring]).buffer(0)
            except (TypeError, ValueError):
                continue
            if g.is_empty or g.distance(self.room) > 2 * OPEN_PROBE_FT:
                continue
            g = g.buffer(-SLIVER_FT / 2, join_style=2).buffer(SLIVER_FT / 2, join_style=2)   # its floor, not its slivers
            if not g.is_empty:
                polys.append(prep(g))
        self.neighbours = polys
        return self

    def _counter_in_front(self, p, u, n_out) -> bool:
        """A hairline parallel to the edge 0.5-3 ft INTO the room: the front of the counter the edge is the back of."""
        n = -np.asarray(n_out)
        a = np.asarray(p)
        span = COUNTER_DEPTH_FT[1]
        pv = n * span
        k = self._near(_box(a, a + pv))
        seg = self.segs[k]
        P, D = seg[:, :2], seg[:, 2:] - seg[:, :2]
        den = pv[0] * D[:, 1] - pv[1] * D[:, 0]
        diff = P - a
        with np.errstate(divide="ignore", invalid="ignore"):
            s = (diff[:, 0] * D[:, 1] - diff[:, 1] * D[:, 0]) / den
            r = (diff[:, 0] * pv[1] - diff[:, 1] * pv[0]) / den
        hit = (np.abs(den) > 1e-12) & (s * span >= COUNTER_DEPTH_FT[0]) & (s <= 1) & (r >= 0) & (r <= 1)
        if not hit.any():
            return False
        ang = np.degrees(np.arccos(np.clip(np.abs(self.dir[k][hit] @ np.asarray(u)), 0, 1)))
        return bool(((ang <= PARALLEL_DEG) & (self.widths[k][hit] <= CASEWORK_W)).any())

    def what(self, p, u) -> str:
        """What is behind the point p (feet) of an edge running along unit vector u: 'glass', 'wall', 'casework', 'open',
        'sliver', 'door', 'line' (no wall), or 'outside' (the edge runs on the outer face of an exterior wall)."""
        from shapely.geometry import Point
        n = np.array([-u[1], u[0]])
        if self.room.contains(Point(p[0] + 0.3 * n[0], p[1] + 0.3 * n[1])):
            n = -n                                          # look OUT of the room
        kind = self._behind(p, u, n)
        # a ring a hair inside the wall face (live 2026-11-06, Coffee Shop A601: the floor ring 1.5" in from the dining room's
        # poché walls, its face line inside FAR_FACE_BAND_FT and the tile grid read as the wall's two faces) is not on the
        # outside of the building when the wall's solid poché is right behind it
        if kind in ("wall", "line") and self._far_face(p, u, n) and not self._poche_beyond(p, u, n):
            if not self._floor_beyond(p, n):
                return "outside"    # the wall is on the room's side of the edge: its far face, the outside of the building
            # a partition whose far face the outline rides, another room beyond (Office A801: the open area's outline
            # on the office side of the GF-01 office fronts): read that partition itself, from the room's side of it
            inside = self._parallel_offsets(p, u, n, -FAR_FACE_IN_FT, -0.05)
            if self._behind(np.asarray(p) + (inside[0] - PROBE_IN_FT / 2) * np.asarray(n), u, n, plain=True) == "glass":
                return "glass"
        return kind

    def _behind(self, p, u, n, plain: bool = False) -> str:
        from shapely.geometry import Point
        if not plain and getattr(self, "core", None) is not None and self.core.boundary.distance(Point(p)) > SLIVER_SNAP_FT:
            return "sliver"         # a part of the room narrower than a wall: the wall's own body (Office A801's open area)
        # another room's floor right outside the edge: open unless a wall stands between (rooms traced to a partition's
        # centreline meet there too, and their partition still carries base on both sides)
        beside = False
        if not plain and getattr(self, "neighbours", None):
            q = Point(p[0] + OPEN_PROBE_FT * n[0], p[1] + OPEN_PROBE_FT * n[1])
            beside = any(g.contains(q) for g in self.neighbours)
        a = np.asarray(p) - PROBE_IN_FT * n
        span = PROBE_IN_FT + PROBE_OUT_FT
        if not len(self.segs):
            return "wall"
        # probe a + s*n*span (s in 0..1) against every segment P + r*D (r in 0..1) near it
        pv = n * span
        k = self._near(_box(a, a + pv))
        seg = self.segs[k]
        P, D = seg[:, :2], seg[:, 2:] - seg[:, :2]
        den = pv[0] * D[:, 1] - pv[1] * D[:, 0]
        ok = np.abs(den) > 1e-12
        diff = P - a
        with np.errstate(divide="ignore", invalid="ignore"):
            s = (diff[:, 0] * D[:, 1] - diff[:, 1] * D[:, 0]) / den
            r = (diff[:, 0] * pv[1] - diff[:, 1] * pv[0]) / den
        hit = ok & (s >= 0) & (s <= 1) & (r >= -1e-6) & (r <= 1 + 1e-6)
        if not hit.any():
            # nothing at all behind the edge: no wall (the floor model's outline cutting across open ground, Office A801
            # by the ITM; the wall hug keeps every diagonal edge as a wall)
            return "open" if beside else ("door" if self._swing_near(p) else "line")
        off = s[hit] * span - PROBE_IN_FT                   # distance out from the ring
        ang = np.degrees(np.arccos(np.clip(np.abs(self.dir[k][hit] @ np.asarray(u)), 0, 1)))
        flags = self.flags[k][hit]
        widths = self.widths[k][hit]
        order = np.argsort(off)
        lines: list = []                                    # [offset, widest stroke] of each parallel line, deduped
        for i in order:
            if ang[i] > PARALLEL_DEG:
                continue
            if lines and off[i] - lines[-1][0] <= 0.03:
                lines[-1][1] = max(lines[-1][1], float(widths[i]))
            else:
                lines.append([float(off[i]), float(widths[i])])
        if not lines and not beside and not ((flags & SEG_CURVE) > 0).any():
            # linework behind the edge but none of it along it: the floor model's outline cutting a corner across a wall
            # (Office A801: the open area's ring across the ITM's west wall), not a wall face anyone runs base on
            return "door" if self._swing_near(p) else "line"
        faces = [ln for ln in lines if -PROBE_IN_FT <= ln[0] <= OPEN_FACES_FT]
        if beside and not self._wall_between(p, u, n, faces):
            # no wall between the rooms: a door seal, a finish break, an inset (Office' teller)
            return "open"
        if len(faces) < 2 and self._swing_near(p):
            return "door"           # no wall here and a door swing beside it: the doorway
        bay_lines = (ang <= PARALLEL_DEG) & (self.len[k][hit] >= BAY_FT[0]) & (self.len[k][hit] <= BAY_FT[1])
        if bay_lines.sum() >= BAY_MIN_LINES and self._storefront_tag_near(p) and self._glass_bay(p, u, n):
            return "glass"          # a storefront bay set into the wall, mullion to mullion (Restaurant A110)
        if not lines or lines[0][0] > GLASS_FIRST_FT:
            return "wall"
        # the wall or frame behind the edge: its lines up to the first open gap (the next room's linework is not it)
        band = [lines[0]]
        for ln in lines[1:]:
            if ln[0] - band[-1][0] > BAND_GAP_FT or ln[0] - lines[0][0] > GLASS_BAND_FT:
                break
            band.append(ln)
        if len(band) == 1 and len(lines) > 1 and abs(lines[0][0]) <= 0.05 and lines[1][0] - lines[0][0] <= SILL_GAP_FT:
            band = [lines[1]]           # the sill line on the edge: read the frame behind it
            for ln in lines[2:]:
                if ln[0] - band[-1][0] > BAND_GAP_FT or ln[0] - lines[1][0] > GLASS_BAND_FT:
                    break
                band.append(ln)
        if self.wall_w >= 0.5 and all(w <= CASEWORK_W for _, w in band):
            # hairlines only behind the edge (a knee wall, the back of a counter). With the counter's own body in front of
            # it, on the room side, base does not run there (Multi-Trade A1.1 lobby: the service counter); with open floor in
            # front it stays base (the kitchen side of that same knee wall carries tile base in the human takeoff)
            return "casework" if self._counter_in_front(p, u, n) else "wall"
        if len(lines) == 1 and band[0][1] < max(0.5, 0.8 * self.wall_w) and not (
                (np.abs(off - band[0][0]) <= 0.03) & ((flags & SEG_FILLONLY) > 0)).any():
            return "line"           # one light line and nothing behind it: a canopy or site line, not a wall (Office A801)
        depth = band[-1][0] - band[0][0]
        if len(band) < GLASS_MIN_LINES or depth < 0.10:
            return "wall"
        # the two faces, each drawn single or doubled (Multi-Trade and Set G partitions 0.0 / 0.05 ... 0.35 / 0.40;
        # Office draws its faces as thin filled strips), and what lies between them
        near = 1 + (band[1][0] - band[0][0] <= FACE_PAIR_FT and len(band) >= 4)
        far = 1 + (band[-1][0] - band[-2][0] <= FACE_PAIR_FT and len(band) - near >= 3)
        inner_lo, inner_hi = band[near - 1][0], band[-far][0]
        between = (off > inner_lo + 0.02) & (off < inner_hi - 0.02)
        built = between & (((ang >= HATCH_DEG[0]) & (ang <= HATCH_DEG[1])) | ((flags & SEG_FILLONLY) > 0)
                           | ((flags & SEG_CURVE) > 0))
        if built.any():
            return "wall"                                   # hatch, poché or insulation between the faces: built
        behind = (off > band[-1][0] + 0.02) & (off <= band[-1][0] + BEHIND_FT) & (ang >= HATCH_DEG[0]) & (
            ang <= HATCH_DEG[1]) & ((flags & SEG_CURVE) == 0)               # hatch, not a door swing
        if behind.any():
            return "wall"           # hatched layers right behind (Set G A130's insulated exterior wall): built-up
        inner = band[near:len(band) - far]
        middle = (inner if near + far > 2 else          # between doubled faces, wherever the panes sit (Office A801)
                  [ln for ln in inner if 0.3 <= (ln[0] - band[0][0]) / depth <= 0.7])
        # a frame with its faces doubled needs two glass lines to be glass (Office A801's office fronts: four panes'
        # lines between filled strips); one stray line inside a doubled-face partition is a fixture (Set G A130)
        if not middle or (near + far > 2 and len(middle) < 2):
            return "wall"
        if self.wall_w >= 0.5 and (band[0][1] <= CASEWORK_W or band[-1][1] <= CASEWORK_W):
            return "wall"                                   # a frame is drawn in real strokes; hairline bands are patterns
        if self._in_fill(np.asarray(p) + np.asarray(n) * (band[-1][0] + 0.1), u):
            return "wall"           # solid poché right behind the lines: finish layers on a filled wall (Set G A130)
        if not self._mullion_near(p, u, n, band[0][0], band[-1][0]):
            return "wall"           # no mullion across the frame nearby: layered finishes or a tile grid (Set G A130)
        if self._raised_type_near(p):
            return "wall"           # its type elevation stands the glass on a knee wall: base runs on under it
        return "glass"

    def _wall_between(self, p, u, n, faces) -> bool:
        """With another room's floor right outside the edge, is there a wall between the two? Its solid poché, or its two
        faces astride the edge (rooms traced to a partition's centreline). Lines all on one side are the finish break's
        own linework, a hatch edge and the floor pattern (live 2026-11-06, Coffee Shop A601: the dining/service split, a hatch
        edge 0.07 ft out with tile grid lines behind it, kept 46 LF of base on no wall)."""
        if len(faces) >= 2 and faces[0][0] <= -WALL_FACES_MIN_FT / 2 + 0.02 and faces[-1][0] >= WALL_FACES_MIN_FT / 2 - 0.02 \
                and faces[-1][0] - faces[0][0] >= WALL_FACES_MIN_FT:
            return True
        return self._poche_beyond(p, u, n)

    def _poche_beyond(self, p, u, n) -> bool:
        """Solid (non-white) poché just outside the edge: the body of a wall drawn filled (base_islands' figures)."""
        import base_islands
        if getattr(self, "_figs", None) is None:
            src = getattr(self, "_source_dir", None)
            self._figs = (base_islands.sheet_figures(src, self._sheet_id, self.ft_per_pt) if src is not None else None) or {}
        return any(base_islands.poche_at(self._figs, p[0] + d * n[0], p[1] + d * n[1]) for d in POCHE_PROBE_FT)

    def _in_fill(self, q, u) -> bool:
        """Is the point inside a filled (poché) region? Even-odd count of the fill outlines a ray along the wall crosses."""
        if not ((self.flags & SEG_FILLONLY) > 0).any():
            return False
        rv = np.asarray(u) * 200.0
        k = self._near(_box(np.asarray(q), np.asarray(q) + rv))
        k = k[(self.flags[k] & SEG_FILLONLY) > 0]
        P, D = self.segs[k, :2], self.segs[k, 2:] - self.segs[k, :2]
        den = rv[0] * D[:, 1] - rv[1] * D[:, 0]
        diff = P - np.asarray(q)
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (diff[:, 0] * D[:, 1] - diff[:, 1] * D[:, 0]) / den
            r = (diff[:, 0] * rv[1] - diff[:, 1] * rv[0]) / den
        hit = (np.abs(den) > 1e-12) & (t > 0) & (t <= 1) & (r >= 0) & (r < 1)
        return bool(hit.sum() % 2)

    def _parallel_offsets(self, p, u, n, lo: float, hi: float) -> list:
        """Offsets (feet along n from p) of the distinct lines parallel to the edge that a probe from lo to hi crosses."""
        a = np.asarray(p) + lo * np.asarray(n)
        pv = np.asarray(n) * (hi - lo)
        k = self._near(_box(a, a + pv))
        seg = self.segs[k]
        P, D = seg[:, :2], seg[:, 2:] - seg[:, :2]
        den = pv[0] * D[:, 1] - pv[1] * D[:, 0]
        diff = P - a
        with np.errstate(divide="ignore", invalid="ignore"):
            s = (diff[:, 0] * D[:, 1] - diff[:, 1] * D[:, 0]) / den
            r = (diff[:, 0] * pv[1] - diff[:, 1] * pv[0]) / den
        hit = (np.abs(den) > 1e-12) & (s >= 0) & (s <= 1) & (r >= -1e-6) & (r <= 1 + 1e-6) & ~self.white[k]
        ang = np.degrees(np.arccos(np.clip(np.abs(self.dir[k][hit] @ np.asarray(u)), 0, 1)))
        offs = np.sort(lo + s[hit][ang <= PARALLEL_DEG] * (hi - lo))
        return [float(o) for k, o in enumerate(offs) if k == 0 or o - offs[k - 1] > 0.03]

    def _floor_beyond(self, p, n) -> bool:
        """Another room's floor out past the edge (0.5-1.5 ft): the wall is a partition, whose far face is that room's."""
        from shapely.geometry import Point
        return any(g.contains(Point(p[0] + d * n[0], p[1] + d * n[1])) for g in (getattr(self, "neighbours", None) or [])
                   for d in (0.5, 1.0, 1.5))

    def _far_face(self, p, u, n) -> bool:
        """The edge runs on the far face of a wall from the room: a wall's two faces just inside the room and nothing
        outside (Office A801: the open area's outline on the outside of the lobby's south wall)."""
        if not len(self.segs):
            return False
        if self._parallel_offsets(p, u, n, FAR_FACE_BAND_FT, PROBE_OUT_FT):
            return False                                    # a wall (or anything) outside: the ordinary case
        # (a line within FAR_FACE_BAND_FT outside is the face itself drawn doubled or its sill: Office A801's lobby
        # storefront, outer face at 0.0 / +0.10 ft)
        inside = self._parallel_offsets(p, u, n, -FAR_FACE_IN_FT, -0.05)
        on_edge = self._parallel_offsets(p, u, n, -0.05, 0.05)
        # both faces inside the room, or the edge on one face with the other face just inside
        return len(inside) >= 2 or (len(inside) >= 1 and bool(on_edge))

    def _swing_near(self, p) -> bool:
        """A door swing (curve strokes) within DOOR_REACH_FT of the point."""
        if not ((self.flags & 1) > 0).any():
            return False
        p0 = np.asarray(p)
        k = self._near(_box(p0 - DOOR_REACH_FT, p0 + DOOR_REACH_FT))   # a midpoint within reach: its segment's box meets this
        k = k[(self.flags[k] & 1) > 0]
        mids = (self.segs[k, :2] + self.segs[k, 2:]) / 2
        return bool((np.hypot(*(mids - np.asarray(p)).T) <= DOOR_REACH_FT).any())

    def _mullion_near(self, p, u, n, lo, hi) -> bool:
        """A short stroke ACROSS the band (a mullion or frame stop: both ends inside the band, at least a third of its
        depth) within MULLION_REACH_FT along the edge. A tile grid's cross lines run on past the band; wall layers have none."""
        # a stroke that qualifies has both ends inside the band (across the edge) and lies within 15 deg of square to it,
        # so its ends sit within reach + a quarter of the band's depth along the edge: a box that holds every one
        p0, n0, u0 = np.asarray(p), np.asarray(n), np.asarray(u)
        o_lo, o_hi = min(lo, hi) - 0.06, max(lo, hi) + 0.06
        reach = MULLION_REACH_FT + 0.27 * (o_hi - o_lo) + 0.01
        k = self._near(_box(*(p0 + o * n0 + s * u0 for o in (o_lo, o_hi) for s in (-reach, reach))))
        seg = self.segs[k]
        q0, q1 = seg[:, :2] - p0, seg[:, 2:] - p0
        o0, o1 = q0 @ n0, q1 @ n0
        a0, a1 = q0 @ u0, q1 @ u0
        across = np.degrees(np.arccos(np.clip(np.abs(self.dir[k] @ u0), 0, 1))) >= 75.0
        inside = (np.minimum(o0, o1) >= lo - 0.06) & (np.maximum(o0, o1) <= hi + 0.06)
        deep = np.abs(o1 - o0) >= max(0.05, (hi - lo) / 3.0)
        near = np.abs((a0 + a1) / 2) <= MULLION_REACH_FT
        return bool((across & inside & deep & near).any())

    def _hatched_bay(self, o0, o1, a0, a1, mid: float, span) -> bool:
        """Hatch across a bay: BAY_HATCH_MIN or more parallel strokes at a hatch angle crossing the bay's middle line
        between its two mullions. A tag drawn over the frame (Restaurant A110's SF 2 / SF 3 hexagons) crosses it with one or
        two edges per direction, never a run of them."""
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (mid - o0) / (o1 - o0)
        along = a0 + (a1 - a0) * t
        diag = ~self.white & (t >= 0) & (t <= 1) & (along >= span[0]) & (along <= span[1])
        if diag.sum() < BAY_HATCH_MIN:
            return False
        ang = np.degrees(np.arctan2(o1 - o0, a1 - a0)) % 180.0                 # direction across the bay, signed
        tilt = np.minimum(ang, 180.0 - ang)
        d = ang[diag & (tilt >= HATCH_DEG[0]) & (tilt <= HATCH_DEG[1])]
        return any(int((np.abs(d - x) <= 5.0).sum()) >= BAY_HATCH_MIN for x in d)

    def _storefront_tag_near(self, p) -> bool:
        """A storefront / curtain wall tag printed within STOREFRONT_TAG_FT: only glass that reaches the floor carries no
        base. In plan a punched window with a sill draws the same mullioned bay, and base runs on under it (live
        2026-10-20, Bank A-1.1: the bay rule alone cut 93 LF under 15 offices' windows)."""
        if getattr(self, "_sf_pts", None) is None:
            norm = _storefront_tags_norm(getattr(self, "_source_dir", None), getattr(self, "_sheet_id", ""))
            self._sf_pts = norm * np.array([self.fx, self.fy]) if len(norm) else np.zeros((0, 2))
            raised = (_raised_tags_norm(getattr(self, "_source_dir", None), getattr(self, "_sheet_id", ""))
                      if len(norm) else np.zeros((0, 2)))
            self._sf_raised = raised * np.array([self.fx, self.fy]) if len(raised) else np.zeros((0, 2))
        if not len(self._sf_pts):
            return False
        d = np.hypot(*(self._sf_pts - np.asarray(p)).T)
        return bool((d <= STOREFRONT_TAG_FT).any()) and not self._raised_type_near(p)

    def _raised_type_near(self, p) -> bool:
        """The storefront tag nearest p (within STOREFRONT_TAG_FT) is a type whose elevation dimensions its glass above the
        floor (storefront_sill): a window on a knee wall, and base runs on under it (live 2026-11-06, restaurant A110 /
        A500: SF1 and SF 2 at 1'-7" / 1'-8")."""
        if getattr(self, "_sf_pts", None) is None:
            self._storefront_tag_near(p)
        raised = getattr(self, "_sf_raised", None)
        if getattr(self, "_sf_pts", None) is None:
            return False
        if raised is None or not len(raised) or not len(self._sf_pts):
            return False
        d = np.hypot(*(self._sf_pts - np.asarray(p)).T)
        if d.min() > STOREFRONT_TAG_FT:
            return False
        nearest = self._sf_pts[int(np.argmin(d))]
        return bool((np.hypot(*(raised - nearest).T) <= 0.75).any())

    def _glass_bay(self, p, u, n) -> bool:
        """Is p in front of a storefront bay: BAY_MIN_LINES or more lines parallel to the edge, out across the wall,
        that all run from the same mullion to the same next one (both short strokes across the frame), at least one of
        them a mullion with the frame going on past it (its box's other side, or the next bay), a glass line inside the
        frame faces drawn as a real stroke, nothing built (hatch, poché, insulation) in the bay, and no wall face (a
        stroke as heavy as the sheet's walls) between the room and the bay. The frame's own depth sets nothing: a
        storefront may sit on the inside face, mid-wall or at the outside face."""
        if not len(self.segs):
            return False
        p, u, n = np.asarray(p), np.asarray(u), np.asarray(n)
        q0, q1 = self.segs[:, :2] - p, self.segs[:, 2:] - p
        o0, o1, a0, a1 = q0 @ n, q1 @ n, q0 @ u, q1 @ u
        cos_u = np.abs(self.dir @ u)
        fill = (self.flags & SEG_FILLONLY) > 0
        lo, hi = np.minimum(a0, a1), np.maximum(a0, a1)
        off = (o0 + o1) / 2
        par = (cos_u >= math.cos(math.radians(PARALLEL_DEG))) & (lo < 0) & (hi > 0) & (off >= -PROBE_IN_FT) & (
            off <= PROBE_OUT_FT) & (hi - lo >= BAY_FT[0]) & (hi - lo <= BAY_FT[1])
        if par.sum() < BAY_MIN_LINES:
            return False
        across = (cos_u <= math.cos(math.radians(75.0))) & (self.len <= BAY_DEPTH_FT) & (np.abs(lo) <= BAY_FT[1])
        ai = np.where(across)[0]
        if not len(ai):
            return False
        at = (a0[ai] + a1[ai]) / 2                                   # each stroke's place along the edge
        omin, omax = np.minimum(o0[ai], o1[ai]), np.maximum(o0[ai], o1[ai])
        bays: dict = {}                                              # (mullion, next mullion) -> the lines between them
        for i in np.where(par)[0]:
            on = (omin - 0.02 <= off[i]) & (off[i] <= omax + 0.02)
            ks_lo = ai[on & (np.abs(at - lo[i]) <= BAY_STOP_FT)]
            ks_hi = ai[on & (np.abs(at - hi[i]) <= BAY_STOP_FT)]
            for kl in ks_lo:
                for kh in ks_hi:
                    bays.setdefault((int(kl), int(kh)), []).append(int(i))
        real = ~self.white & ~fill
        for (kl, kh), members in bays.items():
            offs = sorted({round(float(off[i]), 2) for i in members})
            if len(offs) < BAY_MIN_LINES:
                continue
            # the frame faces (each maybe drawn doubled) and what lies between: the glass, a real stroke
            f_lo, f_hi = offs[0], offs[-1]
            inner = [o for o in offs[1:-1] if o - f_lo > FACE_PAIR_FT and f_hi - o > FACE_PAIR_FT]
            glass = [i for i in members if real[i] and any(abs(off[i] - o) <= 0.01 for o in inner)]
            if not glass:
                continue
            # at least one stop is a mullion: the box's other side, or the next bay's line, just past it
            def mullion(k, side):
                ka = (a0[k] + a1[k]) / 2
                box = across & (side * ((a0 + a1) / 2 - ka) >= MULLION_W_FT[0]) & (
                    side * ((a0 + a1) / 2 - ka) <= MULLION_W_FT[1]) & (np.minimum(o0, o1) <= f_lo + 0.02) & (
                    np.maximum(o0, o1) >= f_hi - 0.02)
                start = np.where(side > 0, lo, hi)
                nxt = (cos_u >= math.cos(math.radians(PARALLEL_DEG))) & (np.abs(off - off[glass[0]]) <= 0.02) & (
                    side * (start - ka) >= 0) & (side * (start - ka) <= MULLION_W_FT[1])
                return bool(box.any() or nxt.any())
            if not (mullion(kl, -1.0) or mullion(kh, 1.0)):
                continue
            # nothing built in the bay, and no wall face between the room and it
            crossing = (lo <= 0) & (hi >= 0)
            with np.errstate(divide="ignore", invalid="ignore"):     # where each stroke crosses the probe
                ox = np.where(np.abs(a1 - a0) > 1e-9, o0 + (o1 - o0) * (0 - a0) / (a1 - a0), off)
            band = crossing & (ox > f_lo + 0.02) & (ox < f_hi - 0.02)
            if (band & ((~self.white & fill) | ((self.flags & SEG_CURVE) > 0))).any():
                continue
            if self._hatched_bay(o0, o1, a0, a1, (f_lo + f_hi) / 2, sorted((float(at[ai == kl][0]), float(at[ai == kh][0])))):
                continue
            front = crossing & real & (cos_u >= math.cos(math.radians(PARALLEL_DEG))) & (off >= -PROBE_IN_FT) & (
                off < f_lo - 0.02)
            if self.wall_w > 0 and (self.widths[front] >= self.wall_w).any():
                continue
            return True
        return False


def split_run(reader: Reader, run_norm: list, *, cut_casework: bool = True) -> tuple[list, dict, list]:
    """A base run (polyline, page fractions) -> (the runs left with the glass and casework stretches cut out,
    {glass, casework: LF}, the stretches [{kind, at, lf, cut}]). Casework is an edge backed by hairlines only with a
    counter's front in front of it (Reader.what). A door in a storefront (a stretch shorter than DOOR_BRIDGE_FT with glass
    on both sides along the same line) is glass too."""
    fx, fy = reader.fx, reader.fy
    pts = [np.array((p[0] * fx, p[1] * fy)) for p in run_norm]
    samples = []                     # [seg, t0, t1, mark] along the run in order
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        L = float(np.hypot(*(b - a)))
        if L <= 1e-9:
            continue
        if L < JOG_FT:
            samples.append([i, 0.0, L, "x"])           # a jog: follows its neighbours
            continue
        u = (b - a) / L
        k = max(1, int(L // STEP_FT))
        for j in range(k):
            samples.append([i, j * L / k, (j + 1) * L / k, reader.what(a + u * ((j + 0.5) * L / k), u)])
    cutting = {"glass", "open", "sliver", "door", "line", "outside"} | ({"casework"} if cut_casework else set())
    marks = [m[3] for m in samples]
    # jogs take the mark of the stretch they sit in
    for j, m in enumerate(marks):
        if m == "x":
            prev = next((marks[q] for q in range(j - 1, -1, -1) if marks[q] != "x"), "wall")
            nxt = next((marks[q] for q in range(j + 1, len(marks)) if marks[q] != "x"), "wall")
            marks[j] = prev if prev == nxt else "wall"
    # a door in a storefront: a short wall stretch with glass on both sides
    j = 0
    while j < len(marks):
        if marks[j] != "glass":
            e = j
            while e + 1 < len(marks) and marks[e + 1] != "glass":
                e += 1
            # measured on what was read, not on the jogs between (the frame's own short returns)
            length = sum(samples[q][2] - samples[q][1] for q in range(j, e + 1) if samples[q][3] != "x")
            if j > 0 and e + 1 < len(marks) and marks[j - 1] == "glass" and marks[e + 1] == "glass" and length <= DOOR_BRIDGE_FT:
                for q in range(j, e + 1):
                    marks[q] = "glass"
            j = e + 1
        else:
            j += 1
    # stretches of one kind, kept only when long enough
    spans, j = [], 0
    while j < len(marks):
        e = j
        while e + 1 < len(marks) and marks[e + 1] == marks[j]:
            e += 1
        length = sum(samples[q][2] - samples[q][1] for q in range(j, e + 1))
        if (marks[j] in ("glass", "casework") and length < GLASS_MIN_FT) or (marks[j] in ("open", "sliver", "door", "line", "outside") and length < OPEN_MIN_FT):
            for q in range(j, e + 1):
                marks[q] = "wall"
        elif marks[j] in ("glass", "casework", "open", "sliver", "door", "line", "outside"):
            spans.append((j, e, marks[j], length))
        j = e + 1
    found = {"glass": 0.0, "casework": 0.0, "open": 0.0, "sliver": 0.0, "door": 0.0, "line": 0.0, "outside": 0.0}
    where = []
    for j, e, kind, length in spans:
        found[kind] += length
        mid = samples[(j + e) // 2]
        a, b = pts[mid[0]], pts[mid[0] + 1]
        u = (b - a) / max(float(np.hypot(*(b - a))), 1e-9)
        c = a + u * (mid[1] + mid[2]) / 2
        where.append({"kind": kind, "at": [round(c[0] / fx, 4), round(c[1] / fy, 4)], "lf": round(length, 1),
                      "cut": kind in cutting})
    # rebuild the run without the cut stretches
    out, cur = [], [list(run_norm[0])]

    def at(i, t):
        a, b = pts[i], pts[i + 1]
        L = float(np.hypot(*(b - a)))
        q = a + (b - a) * (t / L if L else 0)
        return [round(q[0] / fx, 6), round(q[1] / fy, 6)]
    last_seg = 0
    for (i, t0, t1, _), m in zip(samples, marks):
        while last_seg < i:                        # vertices passed while keeping
            if cur is not None:
                cur.append(list(run_norm[last_seg + 1]))
            last_seg += 1
        if m in cutting:
            if cur is not None:
                cur.append(at(i, t0))
                if len(cur) >= 2:
                    out.append(cur)
                cur = None
        elif cur is None:
            cur = [at(i, t0)]
    while last_seg < len(pts) - 1:
        if cur is not None:
            cur.append(list(run_norm[last_seg + 1]))
        last_seg += 1
    if cur is not None and len(cur) >= 2:
        out.append(cur)
    out = [[p for k, p in enumerate(r) if k == 0 or p != r[k - 1]] for r in out]
    out = [r for r in out if len(r) >= 2 and run_lf(r, fx, fy) >= MIN_RUN_FT]
    return out, {k: round(v, 1) for k, v in found.items()}, where


def _cross2(a, b) -> float:
    return float(a[0] * b[1] - a[1] * b[0])


RAISED_COVER_FT = 0.2          # a ring point this close to a kept base run is already on it


def raised_back(reader: Reader, ring_norm: list, runs_norm: list) -> list:
    """The ring's stretches along a storefront whose type elevation stands it on a knee wall (Reader._raised_type_near)
    that no base run keeps, as runs (page fractions): the wall hug drops them because only glazing lines are drawn behind
    the edge, but the knee wall under the glass carries base (live 2026-11-06, restaurant A110: SF 2, 1'-8" above the
    floor on A500, 7'-7" of dining base missing)."""
    from shapely.geometry import LineString, Point
    fx, fy = reader.fx, reader.fy
    if len(ring_norm) < 3 or getattr(reader, "_source_dir", None) is None or not hasattr(reader, "_raised_type_near"):
        return []
    reader._raised_type_near((0.0, 0.0))          # reads the sheet's storefront tags once
    if not len(getattr(reader, "_sf_raised", None) if getattr(reader, "_sf_raised", None) is not None else []):
        return []                    # no storefront here stands on a knee wall: nothing to put back
    kept = [LineString([(p[0] * fx, p[1] * fy) for p in r]) for r in runs_norm if len(r) >= 2]
    pts = [np.array((p[0] * fx, p[1] * fy)) for p in ring_norm] + [np.array((ring_norm[0][0] * fx, ring_norm[0][1] * fy))]
    out, cur = [], []
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        L = float(np.hypot(*(b - a)))
        if L <= 1e-9:
            continue
        u = (b - a) / L
        k = max(1, int(L // STEP_FT))
        for j in range(k):
            t0, t1 = j * L / k, (j + 1) * L / k
            c = a + u * (t0 + t1) / 2
            back = (not any(r.distance(Point(*c)) <= RAISED_COVER_FT for r in kept) and reader._raised_type_near(c)
                    and reader.what(c, u) == "wall")
            if back:
                q0, q1 = a + u * t0, a + u * t1
                if cur and float(np.hypot(*(cur[-1] - q0))) <= 1e-6:
                    cur.append(q1)
                else:
                    if len(cur) >= 2:
                        out.append(cur)
                    cur = [q0, q1]
            elif len(cur) >= 2:
                out.append(cur)
                cur = []
    if len(cur) >= 2:
        out.append(cur)
    runs = []
    for r in out:
        if sum(float(np.hypot(*(r[i + 1] - r[i]))) for i in range(len(r) - 1)) < GLASS_MIN_FT:
            continue                 # a corner or a jamb, not the knee wall under a bay
        simple = [r[0]] + [r[i] for i in range(1, len(r) - 1)
                           if abs(_cross2(r[i] - r[i - 1], r[i + 1] - r[i])) > 1e-6] + [r[-1]]
        runs.append([[round(float(q[0]) / fx, 6), round(float(q[1]) / fy, 6)] for q in simple])
    return runs


def run_lf(run_norm: list, fx: float, fy: float) -> float:
    return sum(math.hypot((run_norm[i + 1][0] - run_norm[i][0]) * fx, (run_norm[i + 1][1] - run_norm[i][1]) * fy)
               for i in range(len(run_norm) - 1))


def _debug_probe(reader: Reader, p, u):
    """(offset, angle, flags, width?) of every line the probe crosses: for tuning only."""
    from shapely.geometry import Point
    n = np.array([-u[1], u[0]])
    if reader.room.contains(Point(p[0] + 0.3 * n[0], p[1] + 0.3 * n[1])):
        n = -n
    a = np.asarray(p) - PROBE_IN_FT * n
    span = PROBE_IN_FT + PROBE_OUT_FT
    P, D = reader.segs[:, :2], reader.segs[:, 2:] - reader.segs[:, :2]
    pv = n * span
    den = pv[0] * D[:, 1] - pv[1] * D[:, 0]
    diff = P - a
    with np.errstate(divide="ignore", invalid="ignore"):
        s = (diff[:, 0] * D[:, 1] - diff[:, 1] * D[:, 0]) / den
        r = (diff[:, 0] * pv[1] - diff[:, 1] * pv[0]) / den
    hit = (np.abs(den) > 1e-12) & (s >= 0) & (s <= 1) & (r >= -1e-6) & (r <= 1 + 1e-6)
    ang = np.degrees(np.arccos(np.clip(np.abs(reader.dir[hit] @ np.asarray(u)), 0, 1)))
    return sorted(zip(np.round(s[hit] * span - PROBE_IN_FT, 3).tolist(), np.round(ang, 0).tolist(), reader.flags[hit].tolist(),
                      np.round(reader.len[hit], 2).tolist(), reader.widths[hit].tolist()))
