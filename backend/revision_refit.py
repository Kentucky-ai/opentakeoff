"""Carry with re-fit (revisions plan 2.6; research §4.7, D10 §5): a takeoff carried onto a re-issued sheet follows the
new linework instead of keeping the earlier sheet's outline.

Pure geometry and text, like revision_compare.py / revision_classify.py: no FastAPI, no file IO, no model call, nothing
paid. Every coordinate is a CANVAS PIXEL of the EARLIER (base) sheet: the caller hands the incoming sheet's drawing lines
already moved into the base frame through the alignment (revision_explain.vector_compare ``i_lw``), and turns the
answer back into the new sheet's page fractions (revision_compare.carry_vertices).

What it does per takeoff (an area, a run or a count the compare found on changed ink):

1. **support test**: each edge (a run's leg) is *anchored* when most of its length lies on a drawn line of the earlier
   sheet — a single line (a footing's outline: the edge is ON the line) or a wall's centre line (two parallel faces a
   wall's thickness apart: the edge is between them, as rooms are taken off to wall centres). Which one is the takeoff's
   own convention, kept per edge;
2. an anchored edge whose line is gone from the new sheet is *orphaned*; it is moved to the nearest parallel line of the
   same kind the new sheet adds (else one it keeps) within a capped band, and the outline is rebuilt by intersecting the
   edges' lines (a wall moved 6 ft east moves the two rooms' shared edge 6 ft east, nothing else);
3. a new wall across the (re-fitted) area splits it: the piece holding the room's own number keeps the takeoff, a piece
   with another room number is proposed as a NEW takeoff (Addendum 2's 109 → 109 + 111);
4. **cross-check**: every edge anchored before must be anchored after; for wall-centre takeoffs the closed face of the
   new sheet's wall centre lines around the room (a flood of the new linework, door openings bridged) must agree
   (IoU ≥ 0.9). Disagreement leaves the proposal ``uncertain``;
5. counts look for their symbol's linework where the mark was (``moved``), close by (``refit``) or not at all
   (``removed``); ``possible_new`` sweeps the added linework for more of each counted symbol.

States: ``moved`` (still on its linework: nothing to re-fit), ``refit`` (re-fitted and cross-checked), ``uncertain``
(a proposal the estimator must look at: an edge on nothing, a flood that disagrees, a split with no room number),
``lost`` (an edge's line is gone and nothing replaces it within the band: redraw), ``removed`` (a count's symbol is gone),
``new`` (a split-off piece). A freehand takeoff on no linework is never silently re-fitted.
"""
from __future__ import annotations

import math
import re

# tolerances in FEET on the sheet (turned into px through the sheet's scale; 1/8" = 1'-0" when there is none)
ANCHOR_TOL_FT = 0.35          # an edge this close to a line lies on it (a wall face is 0.25 ft off a 6" wall's centre)
ANCHOR_MIN_COVER = 0.5        # share of an edge's length the line must cover
AFTER_MIN_COVER = 0.6         # after the re-fit, the same share must lie on the new sheet's lines
BAND_FT = 12.0                # an orphaned edge looks this far either side for its new line
WALL_MIN_FT, WALL_MAX_FT = 0.3, 1.25   # a wall's thickness (face to face)
WALL_MIN_OVERLAP_FT = 1.5     # two faces that run side by side this long are one wall
DOOR_GAP_FT = 4.5             # collinear wall pieces this far apart are one wall with a door in it
WALL_EXT_FT = 0.75            # a wall centre line reaches through the junction it stops at
SPLIT_MIN_SPAN = 0.35         # a new wall crossing this share of the room (or SPLIT_MIN_FT) may split it
SPLIT_MIN_FT, SPLIT_ABS_FT = 3.5, 6.0   # never one shorter than 3.5 ft (a tag box); 6 ft inside always counts
SPLIT_MIN_PIECE = 0.03        # a piece smaller than this share of the room is a sliver, not a room
FLOOD_IOU = 0.9
PARALLEL_DEG = 3.0
COUNT_RADIUS_FT = 2.5         # a count's symbol: the drawn lines within this of the mark
COUNT_SEARCH_FT = 6.0
COUNT_MATCH = 0.7             # share of the symbol's linework (by length) that must be found again
DEFAULT_PX_PER_FT = 18.0      # 1/8" = 1'-0" at 2 canvas px per point
MAX_SHAPES = 400

ROOM_NO = re.compile(r"^[A-Z]{0,2}-?\d{2,4}[A-Z]?$")


# ── lines ─────────────────────────────────────────────────────────────────────

class Line:
    """A drawn line (``face``) or a wall centre line (``centre``) in the base frame: direction angle th in [0, pi),
    offset c along the normal, extent [t0, t1] along the direction."""
    __slots__ = ("th", "u", "n", "c", "t0", "t1", "kind", "fresh")

    def __init__(self, th, c, t0, t1, kind="face"):
        self.th = th % math.pi
        self.u = (math.cos(self.th), math.sin(self.th))
        self.n = (-self.u[1], self.u[0])
        self.c, self.t0, self.t1, self.kind = c, min(t0, t1), max(t0, t1), kind
        self.fresh = False

    @classmethod
    def of_seg(cls, s, kind="face"):
        dx, dy = s[2] - s[0], s[3] - s[1]
        if dx == 0 and dy == 0:
            return None
        th = math.atan2(dy, dx) % math.pi
        u = (math.cos(th), math.sin(th))
        n = (-u[1], u[0])
        c = n[0] * s[0] + n[1] * s[1]
        return cls(th, c, u[0] * s[0] + u[1] * s[1], u[0] * s[2] + u[1] * s[3], kind)

    @property
    def length(self):
        return self.t1 - self.t0

    def coords(self):
        return [self.point(self.t0), self.point(self.t1)]

    def point(self, t):
        return (self.u[0] * t + self.n[0] * self.c, self.u[1] * t + self.n[1] * self.c)


def _parallel(a: float, b: float, deg: float = PARALLEL_DEG) -> bool:
    d = abs(a - b) % math.pi
    return min(d, math.pi - d) <= math.radians(deg)


def _in_frame(line: Line, th: float, c_ref_n) -> tuple[float, float, float]:
    """``line`` expressed in another line's frame (direction th): (offset along that normal, t0, t1)."""
    u = (math.cos(th), math.sin(th))
    n = (-u[1], u[0])
    pts = line.coords()
    ts = [u[0] * p[0] + u[1] * p[1] for p in pts]
    cs = [n[0] * p[0] + n[1] * p[1] for p in pts]
    return sum(cs) / 2, min(ts), max(ts)


def _union_len(spans: list[tuple[float, float]]) -> float:
    total, cur = 0.0, None
    for a, b in sorted(spans):
        if cur is None or a > cur[1]:
            if cur:
                total += cur[1] - cur[0]
            cur = [a, b]
        else:
            cur[1] = max(cur[1], b)
    if cur:
        total += cur[1] - cur[0]
    return total


class LineSet:
    """Lines bucketed by direction for the parallel queries the re-fit makes."""

    def __init__(self, lines: list[Line]):
        self.lines = [ln for ln in lines if ln is not None and ln.length > 0]
        self.buckets: dict[int, list[Line]] = {}
        for ln in self.lines:
            self.buckets.setdefault(self._b(ln.th), []).append(ln)

    @staticmethod
    def _b(th: float) -> int:
        return int(round(math.degrees(th))) % 180

    def parallel(self, th: float):
        b = self._b(th)
        for k in range(b - 4, b + 5):
            for ln in self.buckets.get(k % 180, ()):
                if _parallel(ln.th, th):
                    yield ln

    def _index(self):
        """Per bucket: its lines sorted by midpoint offset along the bucket's own normal (about the set's centre), the
        offsets, and the set's radius: near() bisects a window there instead of walking every parallel line."""
        if getattr(self, "_idx", None) is None:
            mids = [((ln.coords()[0][0] + ln.coords()[1][0]) / 2, (ln.coords()[0][1] + ln.coords()[1][1]) / 2)
                    for ln in self.lines]
            ox = sum(m[0] for m in mids) / len(mids) if mids else 0.0
            oy = sum(m[1] for m in mids) / len(mids) if mids else 0.0
            rad = max((math.hypot(m[0] - ox, m[1] - oy) for m in mids), default=0.0)
            mid_of = {id(ln): m for ln, m in zip(self.lines, mids)}
            idx = {}
            for k, group in self.buckets.items():
                a = math.radians(k)
                n = (-math.sin(a), math.cos(a))
                rows = sorted(((n[0] * (mid_of[id(ln)][0] - ox) + n[1] * (mid_of[id(ln)][1] - oy), ln) for ln in group),
                              key=lambda r: r[0])
                idx[k] = ([r[0] for r in rows], [r[1] for r in rows])
            self._idx = (idx, ox, oy, rad)
        return self._idx

    def near(self, th: float, c: float, tol: float, buckets=None):
        """The parallel lines whose offset in direction th's frame may lie within tol of c (a superset: callers keep
        their exact test). ``buckets`` narrows to those direction buckets."""
        import bisect
        idx, ox, oy, rad = self._index()
        b = self._b(th)
        u = (math.cos(th), math.sin(th))
        n_th = (-u[1], u[0])
        c0 = c - (n_th[0] * ox + n_th[1] * oy)
        for k in (buckets if buckets is not None else range(b - 4, b + 5)):
            k %= 180
            if k not in idx:
                continue
            a = math.radians(k)
            n_k = (-math.sin(a), math.cos(a))
            dot = n_th[0] * n_k[0] + n_th[1] * n_k[1]
            sgn = 1.0 if dot >= 0 else -1.0
            gap = math.hypot(sgn * n_th[0] - n_k[0], sgn * n_th[1] - n_k[1])   # how far the two frames turn
            w = tol + gap * rad + 1e-6
            offs, lines = idx[k]
            for ln in lines[bisect.bisect_left(offs, sgn * c0 - w):bisect.bisect_right(offs, sgn * c0 + w)]:
                if _parallel(ln.th, th):
                    yield ln

    def cover(self, th: float, c: float, a: float, b: float, tol: float, only_fresh: bool = False) -> float:
        """Share of the span [a, b] along direction th at offset c that lines of this set cover within tol."""
        if b - a <= 1e-9:
            return 0.0
        spans = []
        for ln in self.near(th, c, tol):
            if only_fresh and not ln.fresh:
                continue
            lc, l0, l1 = _in_frame(ln, th, None)
            if abs(lc - c) <= tol and l1 > a and l0 < b:
                spans.append((max(a, l0), min(b, l1)))
        return _union_len(spans) / (b - a)


def centre_lines(lines: list[Line], ftpx: float) -> list[Line]:
    """Wall centre lines: two parallel faces a wall's thickness apart running side by side long enough."""
    tmin, tmax, ov = WALL_MIN_FT * ftpx, WALL_MAX_FT * ftpx, WALL_MIN_OVERLAP_FT * ftpx
    out: list[Line] = []
    byb: dict[int, list[Line]] = {}
    for ln in lines:
        if ln.kind == "face" and ln.length >= ov:
            byb.setdefault(LineSet._b(ln.th), []).append(ln)
    ls = LineSet([x for g in byb.values() for x in g])
    seen = set()
    for b, group in byb.items():
        cand = group + [x for k in (b - 1, b + 1) for x in byb.get(k % 180, ())]
        order = {id(x): i for i, x in enumerate(cand)}
        for a in group:
            # only the faces within a wall's thickness of a (a window of the offset-sorted bucket), in cand's order
            near = sorted((x for x in ls.near(a.th, a.c, tmax, buckets=(b - 1, b, b + 1)) if id(x) in order),
                          key=lambda x: order[id(x)])
            for o in near:
                if o is a or id(o) in seen or not _parallel(a.th, o.th):
                    continue
                oc, o0, o1 = _in_frame(o, a.th, None)
                gap = abs(oc - a.c)
                if not (tmin <= gap <= tmax):
                    continue
                lo, hi = max(a.t0, o0), min(a.t1, o1)
                if hi - lo < ov:
                    continue
                out.append(Line(a.th, (a.c + oc) / 2, lo, hi, "centre"))
            seen.add(id(a))
    return _dedupe(out, 0.05 * ftpx)


def _dedupe(lines: list[Line], tol: float) -> list[Line]:
    out: list[Line] = []
    for ln in sorted(lines, key=lambda x: (LineSet._b(x.th), x.c, x.t0)):
        hit = next((o for o in out[-12:] if _parallel(o.th, ln.th) and abs(o.c - ln.c) <= tol and ln.t0 <= o.t1 + tol), None)
        if hit is not None:
            hit.t1 = max(hit.t1, ln.t1)
            hit.t0 = min(hit.t0, ln.t0)
        else:
            out.append(Line(ln.th, ln.c, ln.t0, ln.t1, ln.kind))
    return out


def join_gaps(lines: list[Line], gap: float, tol: float) -> list[Line]:
    """Collinear pieces of one wall with a door between them (gap ≤ ``gap``) become one line."""
    out: list[Line] = []
    for ln in sorted(lines, key=lambda x: (LineSet._b(x.th), round(x.c / max(tol, 1e-6)), x.t0)):
        last = out[-1] if out else None
        if last is not None and _parallel(last.th, ln.th) and abs(last.c - ln.c) <= tol and ln.t0 - last.t1 <= gap:
            last.t1 = max(last.t1, ln.t1)
            last.fresh = last.fresh or ln.fresh
        else:
            nl = Line(ln.th, ln.c, ln.t0, ln.t1, ln.kind)
            nl.fresh = ln.fresh
            out.append(nl)
    return out


# ── the sheets around the takeoffs ───────────────────────────────────────────

class Sheets:
    """The two sheets' drawing lines near the takeoffs, in the base frame, with wall centre lines found once."""

    def __init__(self, base_segs: list, inc_segs: list, ftpx: float, box=None):
        self.ftpx = ftpx
        pad = (BAND_FT + 2) * ftpx

        def near(s):
            if box is None:
                return True
            return not (max(s[0], s[2]) < box[0] - pad or min(s[0], s[2]) > box[2] + pad
                        or max(s[1], s[3]) < box[1] - pad or min(s[1], s[3]) > box[3] + pad)
        bf = [ln for ln in (Line.of_seg(s) for s in base_segs if near(s)) if ln is not None]
        inf = [ln for ln in (Line.of_seg(s) for s in inc_segs if near(s)) if ln is not None]
        self.tol = ANCHOR_TOL_FT * ftpx
        self.base = {"face": LineSet(bf), "centre": LineSet(centre_lines(bf, ftpx))}
        self.inc = {"face": LineSet(inf), "centre": LineSet(centre_lines(inf, ftpx))}
        # a line of the new sheet is fresh when the earlier sheet has no line of its kind there
        for kind in ("face", "centre"):
            for ln in self.inc[kind].lines:
                ln.fresh = self.base[kind].cover(ln.th, ln.c, ln.t0, ln.t1, 0.1 * ftpx + 1.0) < 0.5


# ── edges ─────────────────────────────────────────────────────────────────────

def _edge(p, q):
    dx, dy = q[0] - p[0], q[1] - p[1]
    th = math.atan2(dy, dx) % math.pi
    u = (math.cos(th), math.sin(th))
    n = (-u[1], u[0])
    c = n[0] * p[0] + n[1] * p[1]
    a, b = u[0] * p[0] + u[1] * p[1], u[0] * q[0] + u[1] * q[1]
    return {"th": th, "c": c, "a": min(a, b), "b": max(a, b), "len": math.hypot(dx, dy)}


def _anchor(e: dict, sh: Sheets) -> dict | None:
    """The line an edge lies on in the earlier sheet: {kind, off (line offset minus edge offset)} or None."""
    best = None
    for kind in ("centre", "face"):
        for ln in sh.base[kind].parallel(e["th"]):
            lc, l0, l1 = _in_frame(ln, e["th"], None)
            off = lc - e["c"]
            if abs(off) > sh.tol or l1 <= e["a"] or l0 >= e["b"]:
                continue
            cov = sh.base[kind].cover(e["th"], lc, e["a"], e["b"], 0.15 * sh.tol + 0.5)
            if cov < ANCHOR_MIN_COVER:
                continue
            key = (round(abs(off), 1), 0 if kind == "centre" else 1)
            if best is None or key < best[0]:
                best = (key, {"kind": kind, "off": off, "cover": cov})
    return best[1] if best else None


def _still_there(e: dict, anc: dict, sh: Sheets) -> bool:
    return sh.inc[anc["kind"]].cover(e["th"], e["c"] + anc["off"], e["a"], e["b"], 0.15 * sh.tol + 0.5) >= ANCHOR_MIN_COVER


def _new_offset(e: dict, anc: dict, sh: Sheets) -> float | None:
    """How far the orphaned edge moves: to the nearest parallel line of its kind that the new sheet adds (else keeps)
    within the band, overlapping the edge. None: nothing there."""
    band = BAND_FT * sh.ftpx
    base_c = e["c"] + anc["off"]
    cands = []
    for ln in sh.inc[anc["kind"]].parallel(e["th"]):
        lc, l0, l1 = _in_frame(ln, e["th"], None)
        s = lc - base_c
        if abs(s) <= sh.tol or abs(s) > band + sh.tol:
            continue
        ov = min(e["b"], l1) - max(e["a"], l0)
        if ov < 0.5 * min(e["len"], l1 - l0):
            continue
        cands.append((0 if ln.fresh else 1, abs(s), s))
    if not cands:
        return None
    cands.sort()
    return cands[0][2]


def _intersect(l1, l2):
    """Point where two (th, c) lines cross, or None when parallel."""
    (t1, c1), (t2, c2) = l1, l2
    n1 = (-math.sin(t1), math.cos(t1))
    n2 = (-math.sin(t2), math.cos(t2))
    det = n1[0] * n2[1] - n1[1] * n2[0]
    if abs(det) < 1e-6:
        return None
    return ((c1 * n2[1] - c2 * n1[1]) / det, (n1[0] * c2 - n2[0] * c1) / det)


def _shift_ring(pts: list, closed: bool, sh: Sheets) -> dict:
    """Edges of one ring (or one run's legs) tested and the orphaned ones moved; the ring rebuilt from the edges'
    lines. → {pts, anchored, orphaned, moved, lost, unanchored}."""
    n = len(pts)
    m = n if closed else n - 1
    edges, info = [], []
    for i in range(m):
        p, q = pts[i], pts[(i + 1) % n]
        if math.hypot(q[0] - p[0], q[1] - p[1]) < 1e-6:
            edges.append(None)
            info.append({"state": "degenerate"})
            continue
        e = _edge(p, q)
        anc = _anchor(e, sh)
        if anc is None:
            edges.append(e)
            info.append({"state": "unanchored"})
            continue
        if _still_there(e, anc, sh):
            edges.append(e)
            info.append({"state": "kept", "anc": anc, "s": 0.0})
            continue
        s = _new_offset(e, anc, sh)
        edges.append(e)
        info.append({"state": "lost", "anc": anc} if s is None else {"state": "moved", "anc": anc, "s": s})
    lines = [None if e is None else (e["th"], e["c"] + info[i].get("s", 0.0)) for i, e in enumerate(edges)]
    out = []
    for i in range(n):
        p = pts[i]
        prev_i, next_i = (i - 1) % m if (closed or i > 0) else None, i if i < m else None
        lp = lines[prev_i] if prev_i is not None and prev_i < m else None
        ln = lines[next_i] if next_i is not None else None
        sp = info[prev_i].get("s", 0.0) if lp is not None else 0.0
        sn = info[next_i].get("s", 0.0) if ln is not None else 0.0
        if not sp and not sn:
            out.append(tuple(p))
            continue
        x = _intersect(lp, ln) if (lp is not None and ln is not None) else None
        if x is None:
            # an end of a run, or two collinear edges: move the vertex with the edge(s) that moved
            th, s = (lp[0], sp) if sp else (ln[0], sn)
            nrm = (-math.sin(th), math.cos(th))
            x = (p[0] + nrm[0] * s, p[1] + nrm[1] * s)
        out.append(x)
    states = [x["state"] for x in info]
    return {"pts": out, "anchored": sum(1 for s in states if s in ("kept", "moved", "lost")),
            "orphaned": sum(1 for s in states if s in ("moved", "lost")), "moved": sum(1 for s in states if s == "moved"),
            "lost": sum(1 for s in states if s == "lost"), "unanchored": sum(1 for s in states if s == "unanchored"),
            "edges": m, "info": info}


def _after_cover(pts: list, closed: bool, before: list, sh: Sheets) -> float:
    """Worst share of an edge anchored before that lies on the new sheet's lines of its kind after the re-fit."""
    n = len(pts)
    worst = 1.0
    for i, inf in enumerate(before):
        if "anc" not in inf:
            continue
        p, q = pts[i], pts[(i + 1) % n]
        if math.hypot(q[0] - p[0], q[1] - p[1]) < 1e-6:
            continue
        e = _edge(p, q)
        worst = min(worst, sh.inc[inf["anc"]["kind"]].cover(e["th"], e["c"] + inf["anc"]["off"], e["a"], e["b"],
                                                           0.15 * sh.tol + 0.5))
    return worst


def _translation(pts: list, closed: bool, info: list, sh: Sheets, max_cands: int = 8):
    """A moved object (a box carried 10 ft south): one translation T that lays every anchored edge on the new sheet's
    lines of its kind again, the new (fresh) lines preferred. Candidates come from two non-parallel orphaned edges'
    parallel lines; each T is scored by the worst after-cover of all anchored edges. → (T, cover, fresh share) or
    (None, 0, 0): fresh share is how much of the moved outline lies on lines the new sheet ADDS (a repeated grid of
    identical rooms lines up with any bay's width; a moved object lands on new ink)."""
    n = len(pts)
    edges = []
    for i, inf in enumerate(info):
        if "anc" not in inf:
            continue
        p, q = pts[i], pts[(i + 1) % n]
        if math.hypot(q[0] - p[0], q[1] - p[1]) < 1e-6:
            continue
        edges.append((_edge(p, q), inf["anc"], inf["state"] in ("moved", "lost")))
    orphan = [x for x in edges if x[2]]
    if not orphan:
        return None, 0.0, 0.0
    band = BAND_FT * sh.ftpx

    def offsets(e, anc):
        out = []
        for ln in sh.inc[anc["kind"]].parallel(e["th"]):
            lc, l0, l1 = _in_frame(ln, e["th"], None)
            s = lc - (e["c"] + anc["off"])
            if abs(s) <= band + sh.tol:
                out.append((0 if ln.fresh else 1, abs(s), s))
        out.sort()
        return [o[2] for o in out[:max_cands]]
    cands = []
    for a in range(len(edges)):
        for b in range(a + 1, len(edges)):
            ea, eb = edges[a][0], edges[b][0]
            if _parallel(ea["th"], eb["th"], 20.0):
                continue
            na = (-math.sin(ea["th"]), math.cos(ea["th"]))
            nb = (-math.sin(eb["th"]), math.cos(eb["th"]))
            det = na[0] * nb[1] - na[1] * nb[0]
            if abs(det) < 1e-6:
                continue
            for sa in offsets(ea, edges[a][1]):
                for sb in offsets(eb, edges[b][1]):
                    T = ((sa * nb[1] - sb * na[1]) / det, (na[0] * sb - nb[0] * sa) / det)
                    if math.hypot(*T) > sh.tol and math.hypot(*T) <= band * 1.5:
                        cands.append(T)
        if len(cands) > 400:
            break
    best = (None, 0.0, 0.0)
    for T in cands:
        worst, fresh = 1.0, 0.0
        for e, anc, _o in edges:
            nrm = (-math.sin(e["th"]), math.cos(e["th"]))
            u = (math.cos(e["th"]), math.sin(e["th"]))
            dc, dt = nrm[0] * T[0] + nrm[1] * T[1], u[0] * T[0] + u[1] * T[1]
            cov = sh.inc[anc["kind"]].cover(e["th"], e["c"] + anc["off"] + dc, e["a"] + dt, e["b"] + dt, 0.15 * sh.tol + 0.5)
            worst = min(worst, cov)
            fresh += sh.inc[anc["kind"]].cover(e["th"], e["c"] + anc["off"] + dc, e["a"] + dt, e["b"] + dt, 0.15 * sh.tol + 0.5, only_fresh=True)
            if worst < AFTER_MIN_COVER:
                break
        if worst >= AFTER_MIN_COVER and (worst, fresh, -math.hypot(*T)) > (best[1], best[2], -math.hypot(*best[0]) if best[0] else -1e18):
            best = (T, worst, fresh)
    return best[0], best[1], (best[2] / len(edges) if best[0] is not None and edges else 0.0)


# ── splits and the flood cross-check ─────────────────────────────────────────

def _texts_in(lines, poly):
    from shapely.geometry import Point
    out = []
    for ln in lines or []:
        t = str(ln.get("text") or "").strip().upper()
        if not ROOM_NO.match(t):
            continue
        cx, cy = (ln["x0"] + ln["x1"]) / 2, (ln["y0"] + ln["y1"]) / 2
        if poly.contains(Point(cx, cy)):
            out.append({"text": t, "x": cx, "y": cy, "h": abs(ln["y1"] - ln["y0"])})
    return out


def _room_tag(texts, poly, label: str | None):
    """The room number a takeoff is: its own label when the sheet prints it inside, else the biggest number inside
    (a room tag is printed larger than the door tags around it), nearest the middle."""
    if not texts:
        return None
    if label:
        lab = str(label).strip().upper()
        mine = [t for t in texts if t["text"] == lab]
        if mine:
            return mine[0]
    c = poly.representative_point()
    return sorted(texts, key=lambda t: (-round(t["h"], 0), math.hypot(t["x"] - c.x, t["y"] - c.y)))[0]


def _cuts(poly, lines, sh: Sheets) -> list:
    """The walls among ``lines`` that run across ``poly`` far enough to divide it (a tag box or a stub wall does not)."""
    from shapely.geometry import LineString
    if not lines:
        return []
    joined = join_gaps(lines, DOOR_GAP_FT * sh.ftpx, 0.1 * sh.ftpx + 0.5)
    ext = WALL_EXT_FT * sh.ftpx
    inner = poly.buffer(-sh.tol)
    if inner.is_empty:
        return []
    cuts = []
    x0, y0, x1, y1 = poly.bounds
    for ln in joined:
        a, b = ln.point(ln.t0 - ext), ln.point(ln.t1 + ext)
        seg = LineString([a, b])
        if not seg.intersects(inner):
            continue
        inside = seg.intersection(poly)
        # the room's extent along the wall's direction
        span = abs(ln.u[0]) * (x1 - x0) + abs(ln.u[1]) * (y1 - y0)
        if inside.length < max(SPLIT_MIN_FT * sh.ftpx, min(SPLIT_MIN_SPAN * span, SPLIT_ABS_FT * sh.ftpx)):
            continue
        cuts.append(seg)
    return cuts


def spans_walls(poly, sh: Sheets, kind: str) -> bool:
    """True when the EARLIER sheet's own walls already run across ``poly``: the takeoff was drawn over several rooms on
    purpose (a slab, a ceiling, a whole suite's floor), so a wall that moves inside it moves no edge of it and splits
    nothing (verify-b, H05: a slab over 104 + 105 was split at the moved 104/105 wall)."""
    return bool(_cuts(poly, sh.base[kind].lines, sh))


def _split(poly, sh: Sheets, kind: str):
    """Pieces of ``poly`` the new sheet's NEW walls (lines of ``kind``) cut it into; [] when no new wall crosses it."""
    from shapely.ops import polygonize, unary_union
    fresh = [ln for ln in sh.inc[kind].lines if ln.fresh]
    if not fresh:
        return []
    cuts = _cuts(poly, fresh, sh)
    if not cuts:
        return []
    pieces = [p for p in polygonize(unary_union([poly.exterior] + cuts))
              if poly.contains(p.representative_point()) and p.area >= SPLIT_MIN_PIECE * poly.area]
    if len(pieces) < 2:
        return []
    out = []
    for p in pieces:
        q = p.intersection(poly)
        if q.geom_type == "Polygon" and not q.is_empty:
            out.append(q)
    return out if len(out) >= 2 else []


def _flood(poly, seed, sh: Sheets):
    """The closed face of the new sheet's wall centre lines that holds ``seed`` (door openings bridged, centre lines
    reaching through their junctions): One-click's flood on the new linework. None when the walls do not close."""
    from shapely.geometry import LineString, Point, box
    from shapely.ops import polygonize, unary_union
    x0, y0, x1, y1 = poly.bounds
    pad = BAND_FT * sh.ftpx
    win = box(x0 - pad, y0 - pad, x1 + pad, y1 + pad)
    cl = [ln for ln in sh.inc["centre"].lines]
    if not cl:
        return None
    ext = WALL_EXT_FT * sh.ftpx
    segs = []
    for ln in join_gaps(cl, DOOR_GAP_FT * sh.ftpx, 0.1 * sh.ftpx + 0.5):
        s = LineString([ln.point(ln.t0 - ext), ln.point(ln.t1 + ext)])
        if s.intersects(win):
            segs.append(s)
    if len(segs) < 3:
        return None
    pt = Point(seed)
    for face in polygonize(unary_union(segs)):
        if face.contains(pt):
            return face
    return None


def _iou(a, b) -> float:
    try:
        u = a.union(b).area
        return a.intersection(b).area / u if u > 0 else 0.0
    except Exception:   # noqa: BLE001 — a broken geometry is no agreement
        return 0.0


# ── per takeoff ───────────────────────────────────────────────────────────────

def _kind(shape: dict, n: int) -> str:
    role = shape.get("measure_role") or ""
    if role == "count" or n == 1:
        return "count"
    if role in ("linear", "surface_area", "wall") or n == 2 or shape.get("open"):
        return "linear"
    return "area"


def _px(verts, w, h):
    return [(float(p[0]) * w, float(p[1]) * h) for p in verts if isinstance(p, (list, tuple)) and len(p) >= 2]


def _norm(pts, w, h):
    return [[round(p[0] / w, 9), round(p[1] / h, 9)] for p in pts]


def refit_area(shape: dict, sh: Sheets, w: float, h: float, base_text=None, inc_text=None) -> dict:
    from shapely.geometry import Polygon
    pts = _px(shape.get("verts_norm") or [], w, h)
    if len(pts) >= 2 and pts[0] == pts[-1]:
        pts = pts[:-1]
    holes = [_px(r, w, h) for r in shape.get("verts_norm_holes") or [] if isinstance(r, list) and len(r) >= 3]
    try:
        old = Polygon(pts, holes or None)
        if not old.is_valid:
            old = old.buffer(0)
    except Exception:   # noqa: BLE001
        return {"state": "uncertain", "why": "the outline is not a closed area"}
    if old.is_empty or old.area <= 0:
        return {"state": "uncertain", "why": "the outline is not a closed area"}
    ring = _shift_ring(pts, True, sh)
    hole_rings = [_shift_ring(hp, True, sh) for hp in holes]
    if not ring["anchored"]:
        return {"state": "moved", "why": "drawn on no linework: kept as drawn (check it by eye)", "anchored": 0}
    tag = _room_tag(_texts_in(base_text, old), old, shape.get("label"))
    try:
        new = Polygon(ring["pts"], [r["pts"] for r in hole_rings] or None)
        if not new.is_valid:
            new = new.buffer(0)
    except Exception:   # noqa: BLE001
        new = None
    bad = new is None or new.is_empty or new.geom_type != "Polygon" or not (0.2 * old.area <= new.area <= 5 * old.area)
    if ring["moved"] or ring["lost"]:
        # the whole outline may have moved (a box carried 10 ft south): one translation that lays every anchored edge on
        # NEW ink wins over moving the edges one by one (each would snap to the nearest new line, its own or another's)
        T, cov, fresh = _translation(pts, True, ring["info"], sh)
        if T is not None and fresh >= 0.5:
            moved_pts = [(p[0] + T[0], p[1] + T[1]) for p in pts]
            mholes = [[(p[0] + T[0], p[1] + T[1]) for p in hp] for hp in holes]
            return {"state": "uncertain" if ring["unanchored"] else "refit", "verts": _norm(moved_pts, w, h),
                    "holes": [_norm(hp, w, h) for hp in mholes], "anchored": ring["anchored"], "after_cover": round(cov, 3),
                    "area_ratio": 1.0, "new": [], "moved_by_px": [round(T[0], 2), round(T[1], 2)],
                    "why": "moved with its outline" + ("; part of it is on no linework" if ring["unanchored"] else "")}
    if bad:
        return {"state": "uncertain", "why": "the re-fitted outline did not close; check the takeoff against the new walls"}
    kind = next((x["anc"]["kind"] for x in ring["info"] if "anc" in x), "centre")
    # a new wall across the room — unless the earlier sheet's walls already crossed it (an area over several rooms)
    pieces = [] if spans_walls(old, sh, kind) else _split(new, sh, kind)
    extra = []
    keep = new
    split_note = None
    if pieces:
        itexts = inc_text or []
        tagged = [(p, _texts_in(itexts, p)) for p in pieces]
        mine = None
        if tag is not None:
            mine = next((p for p, ts in tagged if any(t["text"] == tag["text"] and abs(t["h"] - tag["h"]) <= 0.35 * tag["h"] + 1 for t in ts)), None)
        if mine is None:
            return {"state": "uncertain", "verts": _norm(ring["pts"], w, h), "anchored": ring["anchored"],
                    "why": "a new wall crosses this area and no room number says which side it is; check the takeoff"}
        keep = mine
        for p, ts in tagged:
            if p is mine:
                continue
            other = sorted([t for t in ts if t["text"] != tag["text"]], key=lambda t: -t["h"])
            if other:
                extra.append({"verts": _norm(list(p.exterior.coords)[:-1], w, h), "label": other[0]["text"],
                              "area_px": p.area})
            else:
                split_note = "a piece split off by a new wall has no room number; it is not proposed"
    changed = ring["moved"] or ring["lost"] or pieces or any(r["moved"] or r["lost"] for r in hole_rings)
    if not changed:
        return {"state": "moved", "anchored": ring["anchored"], "why": "its walls are where they were"}
    verts = _norm(list(keep.exterior.coords)[:-1], w, h)
    holes_out = [_norm(list(r.coords)[:-1], w, h) for r in keep.interiors]
    out = {"verts": verts, "holes": holes_out, "anchored": ring["anchored"], "edges_moved": ring["moved"],
           "area_ratio": round(keep.area / old.area, 4), "new": extra}
    if ring["lost"]:
        out.update(state="lost", why=f"{ring['lost']} edge{'s' if ring['lost'] != 1 else ''} lost {'their' if ring['lost'] != 1 else 'its'} "
                                     "wall and no new wall is close: redraw it (the original keeps counting)")
        return out
    after = _after_cover(ring["pts"], True, ring["info"], sh)
    flood_iou = None
    if kind == "centre":
        seed = None
        if tag is not None:
            hit = next((t for t in _texts_in(inc_text or [], keep) if t["text"] == tag["text"]), None)
            if hit:
                seed = (hit["x"], hit["y"])
        if seed is None:
            rp = keep.representative_point()
            seed = (rp.x, rp.y)
        face = _flood(keep, seed, sh)
        if face is not None:
            flood_iou = round(_iou(face, keep), 3)
    out["after_cover"] = round(after, 3)
    if flood_iou is not None:
        out["flood_iou"] = flood_iou
    unsure = []
    if ring["unanchored"]:
        unsure.append(f"{ring['unanchored']} edge{'s are' if ring['unanchored'] != 1 else ' is'} on no linework")
    if after < AFTER_MIN_COVER and not pieces:
        unsure.append("the re-fitted edges do not all lie on the new walls")
    if flood_iou is not None and flood_iou < FLOOD_IOU:
        unsure.append(f"the room the new walls enclose differs ({round(flood_iou * 100)}% the same)")
    if split_note:
        unsure.append(split_note)
    if unsure:
        out.update(state="uncertain", why="; ".join(unsure))
    else:
        out.update(state="refit", why=("a new wall splits it" if pieces else "re-fitted to the new walls"))
    return out


def refit_run(shape: dict, sh: Sheets, w: float, h: float) -> dict:
    pts = _px(shape.get("verts_norm") or [], w, h)
    closed = bool(shape.get("closed"))
    ring = _shift_ring(pts, closed, sh)
    if not ring["anchored"]:
        return {"state": "moved", "why": "drawn on no linework: kept as drawn (check it by eye)", "anchored": 0}
    if not (ring["moved"] or ring["lost"]):
        return {"state": "moved", "anchored": ring["anchored"], "why": "its lines are where they were"}
    if True:
        T, cov, fresh = _translation(pts, closed, ring["info"], sh)
        if T is not None and fresh >= 0.5:
            return {"state": "uncertain" if ring["unanchored"] else "refit", "after_cover": round(cov, 3),
                    "verts": _norm([(p[0] + T[0], p[1] + T[1]) for p in pts], w, h), "anchored": ring["anchored"],
                    "why": "moved with its line"}
    out = {"verts": _norm(ring["pts"], w, h), "anchored": ring["anchored"], "edges_moved": ring["moved"]}
    if ring["lost"]:
        out.update(state="lost", why="a leg lost its line and no new line is close: redraw it (the original keeps counting)")
        return out
    after = _after_cover(ring["pts"], closed, ring["info"], sh)
    out["after_cover"] = round(after, 3)
    if ring["unanchored"] or after < AFTER_MIN_COVER:
        out.update(state="uncertain", why="part of the run is on no linework; check it")
    else:
        out.update(state="refit", why="snapped to the new lines")
    return out


# ── counts ────────────────────────────────────────────────────────────────────

def _symbol(sh_base: LineSet, x: float, y: float, r: float) -> list[tuple]:
    """The base lines within r of (x, y), clipped: the count's symbol as (th, length, mid-x, mid-y)."""
    out = []
    for ln in sh_base.lines:
        a, b = ln.coords()
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        if math.hypot(mx - x, my - y) <= r and ln.length <= 2.2 * r:
            out.append((ln.th, ln.length, mx - x, my - y))
    return out


def _match_at(sym: list, lines: LineSet, x: float, y: float, tol: float, only_fresh: bool = False) -> float:
    """Share (by length) of the symbol found in ``lines`` around (x, y)."""
    if not sym:
        return 0.0
    tot = sum(s[1] for s in sym)
    got = 0.0
    for th, L, dx, dy in sym:
        mx, my = x + dx, y + dy
        for ln in lines.parallel(th):
            if only_fresh and not ln.fresh:
                continue
            if abs(ln.length - L) > max(tol, 0.08 * L):
                continue
            a, b = ln.coords()
            if math.hypot((a[0] + b[0]) / 2 - mx, (a[1] + b[1]) / 2 - my) <= tol:
                got += L
                break
    return got / tot if tot else 0.0


def _find_symbol(sym: list, lines: LineSet, x: float, y: float, reach: float, tol: float, only_fresh: bool = False,
                 near=None) -> list[tuple[float, float, float]]:
    """Places the symbol appears in ``lines`` within reach of (x, y) (or anywhere when reach is None):
    [(x, y, match)], voted by its longest line."""
    if not sym:
        return []
    key = max(sym, key=lambda s: s[1])
    th, L, dx, dy = key
    seen = []
    for ln in lines.parallel(th):
        if only_fresh and not ln.fresh:
            continue
        if abs(ln.length - L) > max(tol, 0.08 * L):
            continue
        a, b = ln.coords()
        cx, cy = (a[0] + b[0]) / 2 - dx, (a[1] + b[1]) / 2 - dy
        if reach is not None and math.hypot(cx - x, cy - y) > reach:
            continue
        if near is not None and not near(cx, cy):
            continue
        if any(math.hypot(cx - s[0], cy - s[1]) <= 2 * tol for s in seen):
            continue
        m = _match_at(sym, lines, cx, cy, tol, only_fresh)
        if m >= COUNT_MATCH:
            seen.append((cx, cy, m))
    return seen


def _symbol_under_mark(sym: list, tol: float) -> list[tuple]:
    """The piece of ``sym`` that is the counted symbol itself: the lines joined end to end (a troffer's box and its
    diagonal) whose extent holds the mark, or the longest piece. A room tag, a dimension tick or a label drawn over
    the same spot is another piece; when it moves on the new sheet the symbol under the mark is still there."""
    if len(sym) < 2:
        return sym
    ends = []
    for th, L, dx, dy in sym:
        ux, uy = math.cos(th) * L / 2, math.sin(th) * L / 2
        ends.append(((dx - ux, dy - uy), (dx + ux, dy + uy)))
    parent = list(range(len(sym)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def touch(i, j):
        if any(math.hypot(p[0] - q[0], p[1] - q[1]) <= tol for p in ends[i] for q in ends[j]):
            return True
        # an end on the other line (a diagonal ending on a box edge, a T junction)
        for (a, b), (p, q) in ((ends[i], ends[j]), (ends[j], ends[i])):
            vx, vy = b[0] - a[0], b[1] - a[1]
            ll = vx * vx + vy * vy or 1e-9
            for e in (p, q):
                t = max(0.0, min(1.0, ((e[0] - a[0]) * vx + (e[1] - a[1]) * vy) / ll))
                if math.hypot(a[0] + t * vx - e[0], a[1] + t * vy - e[1]) <= tol:
                    return True
        return False
    for i in range(len(sym)):
        for j in range(i + 1, len(sym)):
            if touch(i, j):
                parent[root(i)] = root(j)
    parts: dict[int, list[int]] = {}
    for i in range(len(sym)):
        parts.setdefault(root(i), []).append(i)
    if len(parts) == 1:
        return sym

    def holds_mark(idx):
        xs = [c for i in idx for e in ends[i] for c in (e[0],)]
        ys = [c for i in idx for e in ends[i] for c in (e[1],)]
        return min(xs) - tol <= 0 <= max(xs) + tol and min(ys) - tol <= 0 <= max(ys) + tol
    length = lambda idx: sum(sym[i][1] for i in idx)     # noqa: E731
    holding = [idx for idx in parts.values() if holds_mark(idx)]
    best = max(holding or list(parts.values()), key=length)
    return [sym[i] for i in best]


def refit_count(shape: dict, sh: Sheets, w: float, h: float) -> dict:
    pts = _px(shape.get("verts_norm") or [], w, h)
    if not pts:
        return {"state": "uncertain", "why": "no mark"}
    x, y = pts[0]
    sym = _symbol(sh.base["face"], x, y, COUNT_RADIUS_FT * sh.ftpx)
    if not sym:
        return {"state": "moved", "why": "no symbol drawn under the mark: kept where it was"}
    tol = 0.15 * sh.ftpx + 1.0
    if _match_at(sym, sh.inc["face"], x, y, tol) >= COUNT_MATCH:
        return {"state": "moved", "why": "its symbol is where it was"}
    # something else drawn over the same spot (a room tag) moved or went: look for the symbol itself (H07 verify)
    own = _symbol_under_mark(sym, tol)
    if len(own) < len(sym):
        sym = own
        if _match_at(sym, sh.inc["face"], x, y, tol) >= COUNT_MATCH:
            return {"state": "moved", "why": "its symbol is where it was"}
    found = _find_symbol(sym, sh.inc["face"], x, y, COUNT_SEARCH_FT * sh.ftpx, tol)
    if not found:
        return {"state": "removed", "why": "its symbol is not on the new sheet: remove the count, or keep it if it was missed"}
    fx, fy, m = sorted(found, key=lambda f: math.hypot(f[0] - x, f[1] - y))[0]
    dx, dy = fx - x, fy - y
    return {"state": "refit", "verts": _norm([(p[0] + dx, p[1] + dy) for p in pts], w, h), "why": "its symbol moved",
            "match": round(m, 2)}


def possible_new(counts: list[dict], sh: Sheets, regions: list[dict], w: float, h: float, carried_points: list) -> list[dict]:
    """Symbol Sweep inside the changed regions: for each counted condition, its symbol found in the linework the new
    sheet ADDS with no count on it → [{region_id, condition_id, n, at: [[x, y] norm…]}]."""
    out = []
    tol = 0.15 * sh.ftpx + 1.0
    done = set()
    for s in counts:
        cid = s.get("condition_id")
        if cid in done:
            continue
        pts = _px(s.get("verts_norm") or [], w, h)
        if not pts:
            continue
        sym = _symbol(sh.base["face"], pts[0][0], pts[0][1], COUNT_RADIUS_FT * sh.ftpx)
        if len(sym) < 2:
            continue
        done.add(cid)
        pad = COUNT_RADIUS_FT * sh.ftpx

        def in_region(cx, cy):
            return any(r["bounds"][0] - pad <= cx <= r["bounds"][2] + pad and r["bounds"][1] - pad <= cy <= r["bounds"][3] + pad
                       for r in regions)
        found = _find_symbol(sym, sh.inc["face"], 0, 0, None, tol, only_fresh=True, near=in_region)
        mine = [p for p in carried_points if p[2] == cid]
        for fx, fy, _m in found:
            if any(math.hypot(fx - px, fy - py) <= 1.5 * pad for px, py, _ in mine):
                continue
            rid = next((r["id"] for r in regions if r["bounds"][0] - pad <= fx <= r["bounds"][2] + pad
                        and r["bounds"][1] - pad <= fy <= r["bounds"][3] + pad), None)
            if rid is None:
                continue
            row = next((o for o in out if o["region_id"] == rid and o["condition_id"] == cid), None)
            if row is None:
                row = {"region_id": rid, "condition_id": cid, "n": 0, "at": []}
                out.append(row)
            row["n"] += 1
            row["at"].append([round(fx / w, 6), round(fy / h, 6)])
    return out


# ── the sheet ─────────────────────────────────────────────────────────────────

def refit_sheet(shapes: list[dict], base_segs: list, inc_segs: list, base_px: tuple, upp: float | None,
                base_text: list | None = None, inc_text: list | None = None, regions: list | None = None,
                counts: list | None = None) -> dict:
    """Re-fit proposals for the takeoffs a compare found on changed ink → {"shapes": {shape_id: proposal},
    "possible_new": [...], "scale": "sheet"|"assumed"}. Proposal verts are base-sheet page fractions."""
    w, h = base_px
    ftpx = (1.0 / upp) if upp and upp > 0 else DEFAULT_PX_PER_FT
    shapes = [s for s in shapes if isinstance(s, dict) and s.get("verts_norm")][:MAX_SHAPES]
    out = {"shapes": {}, "possible_new": [], "scale": "sheet" if upp else "assumed"}
    if not shapes and not counts:
        return out
    pts = [p for s in (shapes + list(counts or [])) for p in _px(s.get("verts_norm") or [], w, h)]
    for r in regions or []:
        b = r.get("bounds")
        if b:
            pts += [(b[0], b[1]), (b[2], b[3])]
    box = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)) if pts else None
    sh = Sheets(base_segs, inc_segs, ftpx, box)
    for s in shapes:
        n = len(s.get("verts_norm") or [])
        k = _kind(s, n)
        try:
            if k == "area":
                got = refit_area(s, sh, w, h, base_text, inc_text)
            elif k == "linear":
                got = refit_run(s, sh, w, h)
            else:
                got = refit_count(s, sh, w, h)
        except Exception as e:   # noqa: BLE001 — a re-fit that fails leaves the takeoff for the estimator, never the carry
            got = {"state": "uncertain", "why": f"could not re-fit ({type(e).__name__})"}
        if not upp and got.get("state") == "refit":
            got.update(state="uncertain", why=got.get("why", "") + "; the sheet has no scale, so the tolerances were guessed")
        out["shapes"][s.get("id")] = got
    if counts and regions:
        carried = [(*(_px(c.get("verts_norm") or [], w, h) or [(0, 0)])[0], c.get("condition_id")) for c in counts]
        try:
            out["possible_new"] = possible_new(counts, sh, regions, w, h, carried)
        except Exception:   # noqa: BLE001
            out["possible_new"] = []
    return out
