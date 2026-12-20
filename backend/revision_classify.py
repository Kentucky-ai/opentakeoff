"""Revision compare, part two: what the ink IS before it is matched, and what changed, in words (revisions 2.1 / 2.2).

docs/research/REVISIONS_ADDENDA_RESEARCH.md §4.2 and §6 (items 2.1, 2.2). Pure geometry and text, like
revision_compare.py: no FastAPI, no file IO, no model call, nothing paid. Every coordinate is a CANVAS PIXEL of a sheet
(2 px per PDF point); the caller moves the incoming sheet into the base frame where it says so.

What this module knows how to find:

* revision clouds: one PDF path (or a chain of arc paths) of short arcs joined at regular cusps into a closed loop.
  They are annotation, not drawing: never counted as added or removed lines, reported as ``hints`` (a polygon with its
  delta label) and used to say whether a change is inside a cloud or outside every cloud;
* delta tags: a small closed triangle with a 1-2 character label inside (the revision number). The label is the
  cloud's ``rev``, never a text change;
* the title block band: the strip the sheet's title-block divider cuts off at the right (or bottom) edge. Its ink and
  text are "sheet issue info" (dates, the revision table, the issue), diffed apart from the drawing;
* schedules: text laid out in rows and columns keyed by their first cell (a room number, a door mark), diffed row by
  row so one inserted row does not shift every row below it;
* moved objects: removed and added linework that one translation lays on each other ("wall moved 6'-0" east");
* dimensions: feet-inch strings retyped on the same dimension line ("20'-0" -> 26'-0"").
"""
from __future__ import annotations

import math
import re
from collections import defaultdict

SEG_CURVE = 1

# clouds
CLOUD_MIN_CHORDS = 20         # a cloud is at least a handful of scallops, each flattened to several chords
CLOUD_MIN_CUSPS = 6
CLOUD_CUSP_DEG = 60.0         # the turn at a scallop junction; a flattened arc turns far less per chord
CLOUD_CUSP_CV = 0.6           # scallop spacing is regular (CAD REVCLOUD arc length)
CLOUD_MAX_CHORD_PX = 60.0
CLOUD_JOIN_PX = 1.0           # arc paths of one cloud meet end to end within this
# delta tags
DELTA_MAX_SIDE_PX = 100.0     # a delta is a small triangle (about 1/4 in to 1/2 in on paper)
DELTA_MIN_SIDE_PX = 8.0
DELTA_SIDE_RATIO = 1.6        # longest side / shortest side
DELTA_NEAR_CLOUD_PX = 160.0   # a delta labels the cloud it sits beside
# title block
TB_MIN_SPAN = 0.6             # the divider runs most of the frame's height (or width)
TB_MAX_STRIP = 0.3            # and cuts off at most this share of the page
TB_WORDS = re.compile(r"\b(SHEET|DATE|REV|REVISION|REVISIONS|DRAWN|CHECKED|PROJECT|SCALE|ISSUE|ISSUED|TITLE|NO\.?|"
                      r"JOB|CLIENT|OWNER|ARCHITECT|ENGINEER|SEAL|STAMP|DESCRIPTION)\b", re.I)
# moves
MOVE_TOL_PX = 1.5
MOVE_MIN_SHARE = 0.6          # a region is "moved" when one translation lays this share of its removed linework on added
SMALL_REGION_PX = 90.0        # a moved tag box this small travels with the change next to it
TAG_JOIN_PX = 320.0
# text
DIM_RE = re.compile(r"^\d+'\s*-?\s*\d+(\s+\d+/\d+)?\s*\"?$|^\d+'$|^\d+(\s+\d+/\d+)?\"$|^\d+'-\d+\s*\d*/?\d*\"$")
MINOR_MAX_CHARS = 2
REFLOW_MIN_LINES = 3


# ── small geometry helpers ───────────────────────────────────────────────────

def seg_len(s) -> float:
    return math.hypot(s[2] - s[0], s[3] - s[1])


def total_len(segs) -> float:
    return sum(seg_len(s) for s in segs)


def _bbox(points) -> list:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return [min(xs), min(ys), max(xs), max(ys)]


def _segs_bbox(segs) -> list:
    return _bbox([(s[0], s[1]) for s in segs] + [(s[2], s[3]) for s in segs])


def _inside(b, x, y, pad=0.0) -> bool:
    return b[0] - pad <= x <= b[2] + pad and b[1] - pad <= y <= b[3] + pad


def _centre(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def _box_gap(a, b) -> float:
    gx = max(0.0, a[0] - b[2], b[0] - a[2])
    gy = max(0.0, a[1] - b[3], b[1] - a[3])
    return math.hypot(gx, gy)


def transform_segs(segs, al, apply_fn) -> list:
    out = []
    for s in segs:
        x0, y0 = apply_fn(al, s[0], s[1])
        x1, y1 = apply_fn(al, s[2], s[3])
        out.append((x0, y0, x1, y1))
    return out


def transform_poly(points, al, apply_fn) -> list:
    return [list(apply_fn(al, p[0], p[1])) for p in points]


# ── revision clouds ──────────────────────────────────────────────────────────

def _polylines(idx: list, segs: list) -> list[list[int]]:
    """A path's chords (in emission order) cut into runs of chords that meet end to start."""
    out, cur = [], []
    for i in idx:
        if cur:
            p = segs[cur[-1]]
            s = segs[i]
            if abs(p[2] - s[0]) <= 0.75 and abs(p[3] - s[1]) <= 0.75:
                cur.append(i)
                continue
            out.append(cur)
        cur = [i]
    if cur:
        out.append(cur)
    return out


def _turn(a, b) -> float:
    """Degrees between the directions of two chords (0 = straight on)."""
    ax, ay = a[2] - a[0], a[3] - a[1]
    bx, by = b[2] - b[0], b[3] - b[1]
    la, lb = math.hypot(ax, ay), math.hypot(bx, by)
    if la < 1e-9 or lb < 1e-9:
        return 0.0
    c = max(-1.0, min(1.0, (ax * bx + ay * by) / (la * lb)))
    return math.degrees(math.acos(c))


def _ring_points(chain: list, segs: list) -> list:
    pts = [(segs[chain[0]][0], segs[chain[0]][1])]
    for i in chain:
        pts.append((segs[i][2], segs[i][3]))
    return pts


def find_clouds(segs: list, flags: list | None, drawing: list | None) -> list[dict]:
    """Revision clouds on one sheet → [{chords: [seg index], polygon: [[x, y]], bbox, cusps}].

    A cloud is a closed (or nearly closed) loop of short arcs joined at sharp cusps spaced regularly: CAD's REVCLOUD
    (arcs of near-equal chord length), a PDF writer's Bezier scallops, or the same flattened to short lines. A circle
    (grid bubble, drawing title) has no cusp; a door swing is open; a hatch is not a loop. The cloud's paths may be one
    path or one per arc: arc paths that meet end to end are chained first."""
    n = len(segs)
    if n == 0:
        return []
    flags = flags if flags is not None and len(flags) == n else [0] * n
    drawing = drawing if drawing is not None and len(drawing) == n else list(range(n))
    by_path: dict = defaultdict(list)
    for i, k in enumerate(drawing):
        by_path[k].append(i)
    # candidate polylines: runs of short chords, mostly curves or long enough to be a flattened cloud
    pls = []
    tails: dict = {}          # polyline → straight chords a PDF engine closed an arc path with (never stroked)
    for k, idx in by_path.items():
        for pl in _polylines(idx, segs):
            # an open arc path read back closed: the engine adds the chord from its end to its start. Strip it so the
            # arcs chain (it is annotation too: it belongs to the cloud's path)
            extra = []
            while len(pl) > 3 and not flags[pl[-1]] & SEG_CURVE and sum(1 for i in pl[:-1] if flags[i] & SEG_CURVE) >= len(pl) - 1:
                extra.append(pl.pop())
            while len(pl) > 3 and not flags[pl[0]] & SEG_CURVE and sum(1 for i in pl[1:] if flags[i] & SEG_CURVE) >= len(pl) - 1:
                extra.append(pl.pop(0))
            if len(pl) < 3:
                continue
            ls = [seg_len(segs[i]) for i in pl]
            if max(ls) > CLOUD_MAX_CHORD_PX:
                continue
            curved = sum(1 for i in pl if flags[i] & SEG_CURVE)
            if curved < 0.5 * len(pl) and len(pl) < 12:
                continue
            if extra:
                tails[len(pls)] = extra
            pls.append(pl)
    if not pls:
        return []
    # chain polylines that meet end to end (one arc per PDF path)
    ends: dict = defaultdict(list)
    key = lambda x, y: (round(x / CLOUD_JOIN_PX), round(y / CLOUD_JOIN_PX))
    for j, pl in enumerate(pls):
        a, b = segs[pl[0]], segs[pl[-1]]
        for e, (x, y) in ((0, (a[0], a[1])), (1, (b[2], b[3]))):
            ends[key(x, y)].append((j, e))
    parent = list(range(len(pls)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    links: dict = defaultdict(list)       # (polyline, end) -> [(other polyline, other end)]
    for cell, lst in ends.items():
        near = list(lst)
        cx, cy = cell
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if dx or dy:
                    near += ends.get((cx + dx, cy + dy), [])
        for j, e in lst:
            for j2, e2 in near:
                if j2 != j:
                    links[(j, e)].append((j2, e2))
                    ra, rb = find(j), find(j2)
                    if ra != rb:
                        parent[rb] = ra
    groups: dict = defaultdict(list)
    for j in range(len(pls)):
        groups[find(j)].append(j)
    clouds = []
    for members in groups.values():
        if sum(len(pls[j]) for j in members) < CLOUD_MIN_CHORDS:
            continue
        # walk the chain in order: start at an open end if there is one
        start = next((j for j in members if not links.get((j, 0)) or not links.get((j, 1))), members[0])
        seen, order = set(), []
        j, rev = start, bool(links.get((start, 0))) and not links.get((start, 1))
        while j is not None and j not in seen:
            seen.add(j)
            pl = pls[j]
            order.append((pl, rev))
            exit_end = 0 if rev else 1
            nxt = None
            for j2, e2 in links.get((j, exit_end), []):
                if j2 not in seen:
                    nxt, rev = j2, e2 == 1
                    break
            j = nxt
        if len(seen) != len(members):
            continue                      # a branching chain is linework, not a cloud
        chords = []
        for pl, r in order:
            seq = [(segs[i][2], segs[i][3], segs[i][0], segs[i][1]) for i in reversed(pl)] if r else [segs[i] for i in pl]
            chords.append(seq)
        flat = [c for seq in chords for c in seq]
        idx_all = [i for pl, _ in order for i in pl] + [i for j in members for i in tails.get(j, [])]
        pts = [(flat[0][0], flat[0][1])] + [(c[2], c[3]) for c in flat]
        bb = _bbox(pts)
        w, h = bb[2] - bb[0], bb[3] - bb[1]
        if w < 20 or h < 20:
            continue
        perim = sum(seg_len(c) for c in flat)
        gap = math.hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1])
        if gap > max(8.0, 0.08 * (w + h)):
            continue                      # an open run (a door swing, a wavy break line)
        if perim < 1.6 * (w + h):        # a loop goes all the way round its box
            continue
        cusp_at = []
        for a in range(1, len(flat)):
            if _turn(flat[a - 1], flat[a]) >= CLOUD_CUSP_DEG:
                cusp_at.append(a)
        if gap <= 1.0 and len(flat) > 2 and _turn(flat[-1], flat[0]) >= CLOUD_CUSP_DEG:
            cusp_at.append(0)
        if len(cusp_at) < CLOUD_MIN_CUSPS:
            continue
        # regular scallops: arc length between successive cusps
        cum = [0.0]
        for c in flat:
            cum.append(cum[-1] + seg_len(c))
        cs = sorted(cusp_at)
        spans = [cum[b] - cum[a] for a, b in zip(cs, cs[1:])]
        if len(spans) >= 3:
            m = sum(spans) / len(spans)
            sd = math.sqrt(sum((v - m) ** 2 for v in spans) / len(spans))
            if m <= 0 or sd / m > CLOUD_CUSP_CV:
                continue
        polygon = [[flat[a][0], flat[a][1]] for a in cs]
        if len(polygon) < 3:
            continue
        clouds.append({"chords": idx_all, "polygon": polygon, "bbox": bb, "cusps": len(cs), "perimeter": perim})
    return clouds


# ── delta tags ───────────────────────────────────────────────────────────────

def find_triangles(segs: list, flags: list | None, candidates: list | None = None) -> list[dict]:
    """Small closed triangles drawn as three straight chords → [{chords, bbox, centre, points}]."""
    n = len(segs)
    flags = flags if flags is not None and len(flags) == n else [0] * n
    idx = candidates if candidates is not None else range(n)
    short = [i for i in idx if not flags[i] & SEG_CURVE and DELTA_MIN_SIDE_PX * 0.6 <= seg_len(segs[i]) <= DELTA_MAX_SIDE_PX]
    if not short:
        return []
    node: dict = {}
    key = lambda x, y: (round(x * 2), round(y * 2))      # half-pixel nodes

    def nid(x, y):
        k = key(x, y)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                got = node.get((k[0] + dx, k[1] + dy))
                if got is not None:
                    return got
        node[k] = len(node)
        return node[k]
    edges = []
    for i in short:
        s = segs[i]
        a, b = nid(s[0], s[1]), nid(s[2], s[3])
        if a != b:
            edges.append((i, a, b))
    adj: dict = defaultdict(list)
    for e, (i, a, b) in enumerate(edges):
        adj[a].append(e)
        adj[b].append(e)
    seen = set()
    out = []
    for e0 in range(len(edges)):
        if e0 in seen:
            continue
        comp, stack, nodes = [], [e0], set()
        while stack:
            e = stack.pop()
            if e in seen:
                continue
            seen.add(e)
            comp.append(e)
            _, a, b = edges[e]
            nodes |= {a, b}
            if len(comp) > 6:
                continue
            for v in (a, b):
                stack.extend(adj[v])
        # a duplicated closing chord (p1 p2 p3 p1 drawn twice) is folded: unique node pairs
        pairs = {tuple(sorted((edges[e][1], edges[e][2]))) for e in comp}
        if len(nodes) != 3 or len(pairs) != 3:
            continue
        if any(len([p for p in pairs if v in p]) != 2 for v in nodes):
            continue
        chords = [edges[e][0] for e in comp]
        pts = []
        for i in chords:
            s = segs[i]
            pts += [(s[0], s[1]), (s[2], s[3])]
        uniq = []
        for p in pts:
            if not any(abs(p[0] - q[0]) < 1 and abs(p[1] - q[1]) < 1 for q in uniq):
                uniq.append(p)
        if len(uniq) != 3:
            continue
        sides = [math.dist(uniq[0], uniq[1]), math.dist(uniq[1], uniq[2]), math.dist(uniq[2], uniq[0])]
        if min(sides) < DELTA_MIN_SIDE_PX or max(sides) > DELTA_MAX_SIDE_PX or max(sides) / min(sides) > DELTA_SIDE_RATIO:
            continue
        area = abs((uniq[1][0] - uniq[0][0]) * (uniq[2][1] - uniq[0][1]) - (uniq[2][0] - uniq[0][0]) * (uniq[1][1] - uniq[0][1])) / 2
        if area < 0.25 * max(sides) ** 2 * 0.433:
            continue                      # flat: not a tag
        bb = _bbox(uniq)
        out.append({"chords": chords, "bbox": bb, "centre": ((uniq[0][0] + uniq[1][0] + uniq[2][0]) / 3,
                                                             (uniq[0][1] + uniq[1][1] + uniq[2][1]) / 3),
                    "points": [list(p) for p in uniq]})
    return out


def find_deltas(segs: list, flags: list | None, lines: list[dict] | None, clouds: list[dict]) -> list[dict]:
    """Delta tags: a small triangle with a short label inside, or (a sheet without a text layer) a bare triangle beside
    a cloud. → [{chords, bbox, centre, label, line}] (``line`` the label's text line, so the text diff skips it)."""
    tris = find_triangles(segs, flags)
    out = []
    for t in tris:
        bb = t["bbox"]
        label, line = None, None
        for ln in lines or []:
            tx = ln["text"].strip()
            if len(tx) > 3 or not re.fullmatch(r"[0-9A-Za-z]{1,2}\.?", tx):
                continue
            cx, cy = (ln["x0"] + ln["x1"]) / 2, (ln["y0"] + ln["y1"]) / 2
            if _inside(bb, cx, cy, 2.0):
                label, line = tx.rstrip("."), ln
                break
        if label is None:
            if lines:
                continue                  # a text layer and no label: a triangle of the drawing (a section head, an arrow)
            if not any(_box_gap(bb, c["bbox"]) <= DELTA_NEAR_CLOUD_PX for c in clouds):
                continue
        out.append({**t, "label": label, "line": line})
    return out


def attach_deltas(clouds: list[dict], deltas: list[dict]) -> None:
    """Each cloud takes the label of the nearest delta beside it (``rev``)."""
    for c in clouds:
        best = None
        for d in deltas:
            g = _box_gap(c["bbox"], d["bbox"])
            if g <= DELTA_NEAR_CLOUD_PX and (best is None or g < best[0]):
                best = (g, d)
        c["rev"] = best[1]["label"] if best else None
        if best:
            best[1]["cloud"] = True


# ── title block ──────────────────────────────────────────────────────────────

def title_block_band(segs: list, lines: list[dict] | None, w: float, h: float) -> list | None:
    """The title-block strip of a sheet → [x0, y0, x1, y1] (canvas px) or None. It is cut off by a long divider line
    near the right edge (or the bottom edge) that runs most of the frame; a sheet with a text layer must also print
    title-block words (SHEET, DATE, REV, ...) inside the strip."""
    if not segs:
        return None
    vert, horiz = [], []
    for s in segs:
        dx, dy = abs(s[2] - s[0]), abs(s[3] - s[1])
        if dx < 1.0 and dy >= TB_MIN_SPAN * h:
            vert.append(((s[0] + s[2]) / 2, min(s[1], s[3]), max(s[1], s[3])))
        elif dy < 1.0 and dx >= TB_MIN_SPAN * w:
            horiz.append(((s[1] + s[3]) / 2, min(s[0], s[2]), max(s[0], s[2])))
    cands = []
    if vert:
        right = max(v[0] for v in vert)                          # the frame's right edge
        top = min(v[1] for v in vert)
        bottom = max(v[2] for v in vert)
        for x, y0, y1 in vert:
            if right - x > 20 and right - x <= TB_MAX_STRIP * w and x >= (1 - TB_MAX_STRIP - 0.05) * w:
                cands.append(([x, top, right, bottom], right - x))
    if horiz:
        bottom = max(v[0] for v in horiz)
        left = min(v[1] for v in horiz)
        rightx = max(v[2] for v in horiz)
        for y, x0, x1 in horiz:
            if bottom - y > 20 and bottom - y <= TB_MAX_STRIP * 0.75 * h and y >= (1 - TB_MAX_STRIP) * h:
                cands.append(([left, y, rightx, bottom], bottom - y))
    if not cands:
        return None
    cands.sort(key=lambda c: -c[1])                             # the widest strip a divider cuts off
    for band, _ in cands:
        if not lines:
            return band
        words = sum(1 for ln in lines if _inside(band, (ln["x0"] + ln["x1"]) / 2, (ln["y0"] + ln["y1"]) / 2)
                    and TB_WORDS.search(ln["text"]))
        narrow = (band[2] - band[0]) <= 0.15 * w or (band[3] - band[1]) <= 0.15 * h
        if words >= 2 or (words >= 1 and narrow):
            return band
    return None


def in_band(band, s, pad: float = -1.0) -> bool:
    """A segment wholly inside the band (strictly, so the divider and the frame lines stay drawing)."""
    if band is None:
        return False
    return _inside(band, s[0], s[1], pad) and _inside(band, s[2], s[3], pad)


def line_in(band, ln) -> bool:
    return band is not None and _inside(band, (ln["x0"] + ln["x1"]) / 2, (ln["y0"] + ln["y1"]) / 2)


# ── alignment evidence ───────────────────────────────────────────────────────

def anchor_lines(segs: list, w: float, h: float) -> list:
    """Long horizontal and vertical lines: the frame, the title-block divider, grid lines (anchors of the alignment)."""
    lim = 0.25 * min(w, h)
    out = []
    for s in segs:
        dx, dy = abs(s[2] - s[0]), abs(s[3] - s[1])
        if (dy < 1.0 and dx >= lim) or (dx < 1.0 and dy >= lim):
            out.append(s)
    return out


def anchor_residual(base_anchors: list, inc_anchors_in_base: list, reach: float = 40.0) -> tuple[float | None, int]:
    """Median distance from each base anchor's endpoints to the nearest incoming anchor endpoint (base frame) and how
    many endpoints found one within ``reach``. (None, 0) with too few anchors to say."""
    if len(base_anchors) < 2 or len(inc_anchors_in_base) < 2:
        return None, 0
    pts = [(s[0], s[1]) for s in inc_anchors_in_base] + [(s[2], s[3]) for s in inc_anchors_in_base]
    cell = reach
    grid: dict = defaultdict(list)
    for p in pts:
        grid[(int(p[0] // cell), int(p[1] // cell))].append(p)
    ds = []
    for s in base_anchors:
        for x, y in ((s[0], s[1]), (s[2], s[3])):
            best = None
            cx, cy = int(x // cell), int(y // cell)
            for gx in (cx - 1, cx, cx + 1):
                for gy in (cy - 1, cy, cy + 1):
                    for p in grid.get((gx, gy), ()):
                        d = math.hypot(p[0] - x, p[1] - y)
                        if d <= reach and (best is None or d < best):
                            best = d
            if best is not None:
                ds.append(best)
    if len(ds) < 3:
        return None, len(ds)
    ds.sort()
    return ds[len(ds) // 2], len(ds)


def alignment_quality(*, base_len: float, inc_len: float, matched_len: float, residual: float | None,
                      anchors: int, refine_ratio: float | None, user_aligned: bool, refined: bool) -> dict:
    """The alignment's confidence from measurements, not a constant per method (D09 §3.6): the share of linework
    length that coincides (matched length fraction, MLF), the anchor residual, and the refinement's own match ratio.
    ``warning``: "misaligned" only when little coincides AND the anchors disagree (or there are none); "redrawn" when
    little coincides but the anchors agree (a re-issued plan with a new layout: a result, not an alignment fault)."""
    denom = max(1.0, min(base_len, inc_len))
    mlf = max(0.0, min(1.0, matched_len / denom))
    m_term = min(1.0, mlf / 0.8)
    a_term = None
    if residual is not None:
        a_term = 1.0 if residual <= 1.0 else max(0.0, 1.0 - (residual - 1.0) / 5.0)
    conf = max(m_term, a_term or 0.0)
    if refine_ratio is not None:
        conf = max(conf, min(1.0, refine_ratio / 0.8) * 0.9)
    conf = round(0.05 + 0.93 * conf, 2)
    warning = None
    if mlf < 0.4:
        anchors_agree = residual is not None and residual <= 3.0
        if user_aligned and refined and mlf >= 0.25:
            warning = "redrawn"
        elif anchors_agree:
            warning = "redrawn"
        elif base_len > 0 and inc_len > 0:
            warning = "misaligned"
    return {"matched_length_fraction": round(mlf, 3), "anchor_residual_px": None if residual is None else round(residual, 2),
            "anchors": anchors, "refine_match_ratio": None if refine_ratio is None else round(refine_ratio, 3),
            "confidence": conf, "warning": warning}


# ── moved objects ────────────────────────────────────────────────────────────

def _angle(s) -> float:
    a = math.degrees(math.atan2(s[3] - s[1], s[2] - s[0])) % 180.0
    return a


def _mid(s):
    return ((s[0] + s[2]) / 2, (s[1] + s[3]) / 2)


def merge_collinear(segs: list, tol: float = 1.0) -> tuple[list, list]:
    """Segments that continue each other on one line (a wall run a CAD re-export split in two) joined into one line.
    → (joined segments, for each the original segments it is made of)."""
    if len(segs) < 2 or len(segs) > 3000:
        return list(segs), [[s] for s in segs]
    groups: dict = defaultdict(list)
    for s in segs:
        a = round(_angle(s)) % 180
        # the line's offset from the origin along its normal, so collinear pieces share a key
        L = seg_len(s) or 1.0
        nx, ny = -(s[3] - s[1]) / L, (s[2] - s[0]) / L
        if nx < 0 or (abs(nx) < 1e-9 and ny < 0):
            nx, ny = -nx, -ny
        groups[(a, round((s[0] * nx + s[1] * ny) / 2.0))].append(s)
    out, parts = [], []
    for (a, _), g in groups.items():
        if len(g) == 1:
            out.append(g[0])
            parts.append([g[0]])
            continue
        ux, uy = math.cos(math.radians(a)), math.sin(math.radians(a))
        spans = sorted(((min(s[0] * ux + s[1] * uy, s[2] * ux + s[3] * uy), max(s[0] * ux + s[1] * uy, s[2] * ux + s[3] * uy), s) for s in g),
                       key=lambda t: t[0])
        cur = [spans[0]]
        for sp in spans[1:]:
            if sp[0] <= cur[-1][1] + tol:
                cur.append(sp)
                continue
            out.append(_join(cur))
            parts.append([c[2] for c in cur])
            cur = [sp]
        out.append(_join(cur))
        parts.append([c[2] for c in cur])
    return out, parts


def _join(spans):
    if len(spans) == 1:
        return spans[0][2]
    pts = [(s[2][0], s[2][1]) for s in spans] + [(s[2][2], s[2][3]) for s in spans]
    a = spans[0][2]
    ux, uy = a[2] - a[0], a[3] - a[1]
    L = math.hypot(ux, uy) or 1.0
    ux, uy = ux / L, uy / L
    lo = min(pts, key=lambda p: p[0] * ux + p[1] * uy)
    hi = max(pts, key=lambda p: p[0] * ux + p[1] * uy)
    return (lo[0], lo[1], hi[0], hi[1])


def detect_moves(removed: list, added: list, tol: float = MOVE_TOL_PX, max_modes: int = 3,
                 max_shift: float | None = None) -> list[dict]:
    """detect_moves on lines joined where a re-export split them; the result names the original segments."""
    rj, rparts = merge_collinear(removed)
    aj, aparts = merge_collinear(added)
    if len(rj) == len(removed) and len(aj) == len(added):
        return _detect_moves(removed, added, tol, max_modes, max_shift)
    rmap = {id(s): p for s, p in zip(rj, rparts)}
    amap = {id(s): p for s, p in zip(aj, aparts)}
    out = _detect_moves(rj, aj, tol, max_modes, max_shift)
    for m in out:
        m["removed"] = [o for s in m["removed"] for o in rmap.get(id(s), [s])]
        m["added"] = [o for s in m["added"] for o in amap.get(id(s), [s])]
        m["pairs"] = [(ro, ao) for r, a in m["pairs"] for ro in rmap.get(id(r), [r]) for ao in amap.get(id(a), [a])[:1]] + \
                     [(rmap.get(id(r), [r])[0], ao) for r, a in m["pairs"] for ao in amap.get(id(a), [a])[1:]]
    return out


def _detect_moves(removed: list, added: list, tol: float = MOVE_TOL_PX, max_modes: int = 3,
                  max_shift: float | None = None) -> list[dict]:
    """Translations that lay removed linework on added linework: [{dx, dy, removed: [segs], added: [segs], share}],
    the biggest (by length) first. Votes come from pairs of equal length and direction; a mode is kept when it carries
    at least two segments and MOVE_MIN_SHARE of the linework still unexplained on the removed side, or most of a
    small removed set."""
    if not removed or not added:
        return []
    rem, add = list(removed), list(added)
    out = []
    for _ in range(max_modes):
        if not rem or not add:
            break
        by_key: dict = defaultdict(list)
        for j, a in enumerate(add):
            by_key[(round(seg_len(a) / 2.0), round(_angle(a)) % 180)].append(j)
        votes: dict = defaultdict(float)
        for r in rem:
            L = seg_len(r)
            if L < 2.0:
                continue
            kl, ka = round(L / 2.0), round(_angle(r)) % 180
            mr = _mid(r)
            for dl in (-1, 0, 1):
                for da in (-1, 0, 1):
                    for j in by_key.get((kl + dl, (ka + da) % 180), ()):
                        a = add[j]
                        if abs(seg_len(a) - L) > max(1.0, 0.01 * L):
                            continue
                        ma = _mid(a)
                        t = (ma[0] - mr[0], ma[1] - mr[1])
                        if abs(t[0]) < tol and abs(t[1]) < tol:
                            continue
                        if max_shift is not None and math.hypot(*t) > max_shift:
                            continue
                        votes[(round(t[0] / 2.0), round(t[1] / 2.0))] += L
        if not votes:
            break
        # the densest 3x3 bin neighbourhood
        best, bk = 0.0, None
        for k in votes:
            s = sum(votes.get((k[0] + i, k[1] + j), 0.0) for i in (-1, 0, 1) for j in (-1, 0, 1))
            if s > best:
                best, bk = s, k
        # refine the translation: length-weighted mean of the pair offsets in that neighbourhood
        cx, cy = bk[0] * 2.0, bk[1] * 2.0
        # match one to one under (cx, cy)
        grid: dict = defaultdict(list)
        for j, a in enumerate(add):
            grid[(round(a[0] / 4), round(a[1] / 4))].append(j)
        used = set()
        mr_list, ma_list, offs = [], [], []
        for i, r in enumerate(rem):
            p0 = (r[0] + cx, r[1] + cy)
            p1 = (r[2] + cx, r[3] + cy)
            hit = None
            for p, q in ((p0, p1), (p1, p0)):
                k = (round(p[0] / 4), round(p[1] / 4))
                for gx in (k[0] - 1, k[0], k[0] + 1):
                    for gy in (k[1] - 1, k[1], k[1] + 1):
                        for j in grid.get((gx, gy), ()):
                            if j in used:
                                continue
                            a = add[j]
                            if (abs(a[0] - p[0]) <= tol + 2 and abs(a[1] - p[1]) <= tol + 2
                                    and abs(a[2] - q[0]) <= tol + 2 and abs(a[3] - q[1]) <= tol + 2):
                                hit = j
                                break
                        if hit is not None:
                            break
                    if hit is not None:
                        break
                if hit is not None:
                    break
            if hit is not None:
                used.add(hit)
                mr_list.append(i)
                ma_list.append(hit)
                m1, m2 = _mid(r), _mid(add[hit])
                offs.append((m2[0] - m1[0], m2[1] - m1[1], seg_len(r)))
        # one line moved on its own (a wall drawn as a single line) is a move when it is all that was removed here
        if len(mr_list) < 2 and not (len(mr_list) == 1 and len(removed) <= 2 and seg_len(rem[mr_list[0]]) >= 40.0):
            break
        rl = sum(seg_len(rem[i]) for i in mr_list)
        rem_total = total_len(rem)
        share = rl / max(1e-9, rem_total)
        if share < MOVE_MIN_SHARE and rl < 0.3 * rem_total and out:
            break
        if share < 0.3 and not out:
            break
        wsum = sum(o[2] for o in offs) or 1.0
        dx = sum(o[0] * o[2] for o in offs) / wsum
        dy = sum(o[1] * o[2] for o in offs) / wsum
        mv_r = [rem[i] for i in mr_list]
        mv_a = [add[j] for j in ma_list]
        out.append({"dx": dx, "dy": dy, "removed": mv_r, "added": mv_a, "share": share, "length": rl,
                    "pairs": list(zip(mv_r, mv_a))})
        ri, ai = set(mr_list), set(ma_list)
        rem = [s for i, s in enumerate(rem) if i not in ri]
        add = [s for j, s in enumerate(add) if j not in ai]
    return out


def connected_groups(segs: list, gap: float = 2.0) -> list[list]:
    """Segments that touch (boxes within ``gap``) grouped into objects."""
    n = len(segs)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    boxes = [(min(s[0], s[2]), min(s[1], s[3]), max(s[0], s[2]), max(s[1], s[3])) for s in segs]
    for i in range(n):
        for j in range(i + 1, n):
            if _box_gap(boxes[i], boxes[j]) <= gap:
                ra, rb = find(i), find(j)
                if ra != rb:
                    parent[rb] = ra
    out: dict = defaultdict(list)
    for i in range(n):
        out[find(i)].append(segs[i])
    return list(out.values())


def looks_like_wall(segs: list, upp: float | None) -> bool:
    """Two long parallel lines a wall's thickness apart (2 in to 16 in at the sheet's scale; 2-24 px without one)."""
    if len(segs) < 2:
        return False
    long_ = sorted(segs, key=lambda s: -seg_len(s))[:6]
    for i in range(len(long_)):
        for j in range(i + 1, len(long_)):
            a, b = long_[i], long_[j]
            if abs(_angle(a) - _angle(b)) > 1.0 and abs(abs(_angle(a) - _angle(b)) - 180) > 1.0:
                continue
            L = min(seg_len(a), seg_len(b))
            # perpendicular distance from b's midpoint to a's line
            ax, ay = a[2] - a[0], a[3] - a[1]
            la = math.hypot(ax, ay) or 1.0
            mx, my = _mid(b)
            d = abs((mx - a[0]) * ay - (my - a[1]) * ax) / la
            if upp:
                if 2 / 12 <= d * upp <= 16 / 12 and L * upp >= 4.0:
                    return True
            elif 2 <= d <= 24 and L >= 8 * d:
                return True
    return False


# ── words: lengths, distances, directions ────────────────────────────────────

M_PER_FT = 0.3048


def fmt_length(px: float, upp: float | None, units: str = "imperial") -> str:
    """A length on the sheet in words: feet-inches at the sheet's scale, metres in a metric project, else paper inches."""
    if upp:
        v = px * upp
        if units == "metric":
            return f"{v * M_PER_FT:.2f} m"     # units_per_px is feet in every project
        inches = round(v * 12)
        ft, inch = divmod(inches, 12)
        return f"{ft}'-{inch}\""
    return f"{px / 2 / 72:.2f} in on the sheet"


def direction(dx: float, dy: float) -> str:
    """Compass words with north up the sheet (y grows south)."""
    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        return ""
    ang = math.degrees(math.atan2(-dy, dx)) % 360
    names = ["east", "northeast", "north", "northwest", "west", "southwest", "south", "southeast"]
    return names[int(((ang + 22.5) % 360) // 45)]


# ── text: zones, tables, pairing ─────────────────────────────────────────────

def _row_groups(lines: list[dict]) -> list[list[dict]]:
    """Horizontal text lines grouped into rows by their centre height."""
    hz = sorted([ln for ln in lines if not ln.get("rot")], key=lambda l: (l["y0"] + l["y1"]) / 2)
    rows: list[list[dict]] = []
    for ln in hz:
        cy = (ln["y0"] + ln["y1"]) / 2
        hh = max(1.0, ln["y1"] - ln["y0"])
        if rows:
            r = rows[-1]
            rcy = sum((l["y0"] + l["y1"]) / 2 for l in r) / len(r)
            if abs(cy - rcy) <= 0.45 * hh:
                r.append(ln)
                continue
        rows.append([ln])
    for r in rows:
        r.sort(key=lambda l: l["x0"])
    return rows


def find_tables(lines: list[dict], min_rows: int = 3, min_cols: int = 3) -> list[dict]:
    """Schedules: runs of text rows that share a column layout (cells starting at the same x). → [{bbox, columns:
    [x0], header: {col: name}, rows: [{key, cells: {col: text}, bbox, lines}]}]. The key is the first column's cell
    (a room number, a door mark); a table whose keys repeat is not keyed and is left to the plain text diff."""
    all_rows = _row_groups(lines)
    rows = [r for r in all_rows if len(r) >= min_cols]
    tables = []
    i = 0
    tol = 10.0
    while i < len(rows):
        group = [rows[i]]
        cols = [c["x0"] for c in rows[i]]
        hh = max(1.0, sum(c["y1"] - c["y0"] for c in rows[i]) / len(rows[i]))
        j = i + 1
        while j < len(rows):
            r = rows[j]
            prev = group[-1]
            pcy = sum((l["y0"] + l["y1"]) / 2 for l in prev) / len(prev)
            cy = sum((l["y0"] + l["y1"]) / 2 for l in r) / len(r)
            if cy - pcy > 4.5 * hh:
                break
            shared = sum(1 for c in r if any(abs(c["x0"] - x) <= tol for x in cols))
            if shared < min(min_cols, len(r)) or shared < 0.6 * len(r):
                break
            for c in r:
                if not any(abs(c["x0"] - x) <= tol for x in cols):
                    cols.append(c["x0"])
            group.append(r)
            j += 1
        if len(group) >= min_rows:
            cols.sort()
            # merge column anchors closer than tol
            merged = []
            for x in cols:
                if merged and x - merged[-1] <= tol:
                    continue
                merged.append(x)

            def col_of(c):
                return min(range(len(merged)), key=lambda k: abs(merged[k] - c["x0"]))
            header = None
            first = group[0]
            keyed = sum(1 for r in group[1:] if re.search(r"\d", r[0]["text"])) >= 0.6 * max(1, len(group) - 1)
            if not re.search(r"\d", first[0]["text"]) and (keyed or sum(1 for c in first if re.search(r"\d", c["text"])) <= 1):
                header = {col_of(c): c["text"] for c in first}
                data = group[1:]
            else:
                data = group
            if header is None:
                header = _header_above(all_rows, group[0], merged, col_of, hh, group)
            out_rows = []
            for r in data:
                cells: dict = {}
                for c in r:
                    k = col_of(c)
                    cells[k] = (cells[k] + " " + c["text"]) if k in cells else c["text"]
                key = cells.get(0)
                out_rows.append({"key": key, "cells": cells, "bbox": _bbox([(c["x0"], c["y0"]) for c in r] + [(c["x1"], c["y1"]) for c in r]),
                                 "lines": r})
            keys = [r["key"] for r in out_rows if r["key"]]
            all_lines = [c for r in group for c in r]
            bb = _bbox([(c["x0"], c["y0"]) for c in all_lines] + [(c["x1"], c["y1"]) for c in all_lines])
            if keys and len(set(keys)) == len(keys) and len(keys) >= min_rows - 1:
                tables.append({"bbox": bb, "columns": merged, "header": header or {}, "rows": out_rows,
                               "lines": all_lines})
            i = j
        else:
            i += 1
    return tables


def _header_above(all_rows, first, cols, col_of, hh, group) -> dict | None:
    """Column names from the row printed just above a table's first row, matched to the columns by overlap (header
    captions rarely start where the cells do)."""
    fy = min(c["y0"] for c in first)
    above = [r for r in all_rows if r is not first and max(c["y1"] for c in r) <= fy + 1 and fy - max(c["y1"] for c in r) <= 3 * hh]
    if not above:
        return None
    hdr = max(above, key=lambda r: max(c["y1"] for c in r))
    if any(re.search(r"\d", c["text"]) for c in hdr[:1]):
        return None
    spans: dict = {}
    for r in group:
        for c in r:
            k = col_of(c)
            lo, hi = spans.get(k, (c["x0"], c["x1"]))
            spans[k] = (min(lo, c["x0"]), max(hi, c["x1"]))
    out = {}
    for c in hdr:
        cx0, cx1 = c["x0"], c["x1"]
        best = None
        for k, (lo, hi) in spans.items():
            ov = min(cx1, hi) - max(cx0, lo)
            mid = (lo + hi) / 2
            score = ov if ov > 0 else -min(abs(mid - cx0), abs(mid - cx1))
            if best is None or score > best[0]:
                best = (score, k)
        if best and best[0] > -40 and best[1] not in out:
            out[best[1]] = c["text"]
    return out or None


def _overlap(a, b) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / max(1e-9, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))


def diff_tables(base_tables: list[dict], inc_tables: list[dict]) -> tuple[list[dict], list, list]:
    """Row-aware schedule diff: tables paired by overlap, rows by key, cells by column (named by the header).
    → (changes, base tables used, incoming tables used). A change: {type: "cell"|"row_added"|"row_removed", key,
    column, before, after, bounds, table}."""
    changes, used_b, used_i = [], [], []
    for bt in base_tables:
        best = None
        for it in inc_tables:
            if it in used_i:
                continue
            ov = _overlap(bt["bbox"], it["bbox"])
            keys_b = {r["key"] for r in bt["rows"]}
            keys_i = {r["key"] for r in it["rows"]}
            share = len(keys_b & keys_i) / max(1, min(len(keys_b), len(keys_i)))
            if ov >= 0.3 and share >= 0.5 and (best is None or share + ov > best[0]):
                best = (share + ov, it)
        if not best:
            continue
        it = best[1]
        used_b.append(bt)
        used_i.append(it)
        name = lambda t, k: (t["header"].get(k) or f"column {k + 1}")
        # columns paired by header name when both have one, else by position
        imap = {}
        for k in range(len(it["columns"])):
            nm = it["header"].get(k)
            if nm is not None:
                kb = next((kb for kb, v in bt["header"].items() if v == nm), None)
                if kb is not None:
                    imap[k] = kb
                    continue
            kb = min(range(len(bt["columns"])), key=lambda q: abs(bt["columns"][q] - it["columns"][k]))
            if abs(bt["columns"][kb] - it["columns"][k]) <= 12:
                imap[k] = kb
        brow = {r["key"]: r for r in bt["rows"]}
        irow = {r["key"]: r for r in it["rows"]}
        # a whole column added (or dropped) is one change, not a cell per row
        for k in range(1, len(it["columns"])):
            if k not in imap:
                ys = [r["bbox"] for r in it["rows"] if k in r["cells"]]
                if ys:
                    changes.append({"type": "column_added", "key": None, "column": name(it, k), "before": None, "after": None,
                                    "bounds": [it["columns"][k], it["bbox"][1], it["columns"][k] + 40, it["bbox"][3]], "table": name(it, 0)})
        for kb in range(1, len(bt["columns"])):
            if kb not in imap.values():
                changes.append({"type": "column_removed", "key": None, "column": name(bt, kb), "before": None, "after": None,
                                "bounds": [bt["columns"][kb], bt["bbox"][1], bt["columns"][kb] + 40, bt["bbox"][3]], "table": name(bt, 0)})
        for key, ir in irow.items():
            br = brow.get(key)
            if br is None:
                changes.append({"type": "row_added", "key": key, "column": None, "before": None,
                                "after": " ".join(ir["cells"][k] for k in sorted(ir["cells"]) if k != 0),
                                "bounds": ir["bbox"], "table": name(it, 0)})
                continue
            seen_b = set()
            for k, v in ir["cells"].items():
                if k == 0 or k not in imap:
                    continue
                kb = imap.get(k)
                bv = br["cells"].get(kb) if kb is not None else None
                if kb is not None:
                    seen_b.add(kb)
                if "".join((bv or "").split()) != "".join(v.split()):
                    changes.append({"type": "cell", "key": key, "column": name(it, k), "before": bv, "after": v,
                                    "bounds": _union(ir["bbox"], br["bbox"]), "table": name(it, 0)})
            for kb, bv in br["cells"].items():
                if kb != 0 and kb not in seen_b and kb in imap.values():
                    changes.append({"type": "cell", "key": key, "column": name(bt, kb), "before": bv, "after": None,
                                    "bounds": _union(ir["bbox"], br["bbox"]), "table": name(it, 0)})
        for key, br in brow.items():
            if key not in irow:
                changes.append({"type": "row_removed", "key": key, "column": None,
                                "before": " ".join(br["cells"][k] for k in sorted(br["cells"]) if k != 0), "after": None,
                                "bounds": br["bbox"], "table": name(bt, 0)})
    return changes, used_b, used_i


def _union(a, b):
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


def is_dimension(t: str | None) -> bool:
    return bool(t) and bool(DIM_RE.match(t.strip()))


def pair_text_items(items: list[dict], tol_same_line: float = 0.8) -> list[dict]:
    """The plain text diff's removed + added items read as people read them: the same string a little way off is
    "moved" (a room tag re-centred), a dimension string retyped on the same dimension line is a dimension change
    (before → after). Returns new items; untouched ones pass through."""
    rem = [it for it in items if it["type"] == "removed"]
    add = [it for it in items if it["type"] == "added"]
    keep = [it for it in items if it["type"] not in ("removed", "added")]
    used_r, used_a = set(), set()
    key = lambda t: "".join((t or "").split())
    # moved: same text
    pairs = []
    for i, r in enumerate(rem):
        for j, a in enumerate(add):
            if key(r.get("before")) and key(r.get("before")) == key(a.get("after")):
                d = math.dist(_centre(r["bounds"]), _centre(a["bounds"]))
                if d <= 700:
                    pairs.append((d, i, j))
    for d, i, j in sorted(pairs):
        if i in used_r or j in used_a:
            continue
        used_r.add(i)
        used_a.add(j)
        r, a = rem[i], add[j]
        (rx, ry), (ax, ay) = _centre(r["bounds"]), _centre(a["bounds"])
        keep.append({"type": "moved", "before": r["before"], "after": a["after"], "dx": ax - rx, "dy": ay - ry,
                     "bounds": _union(r["bounds"], a["bounds"]), "from_bounds": r["bounds"], "to_bounds": a["bounds"]})
    # dimensions: retyped on the same dimension line
    pairs = []
    for i, r in enumerate(rem):
        if i in used_r or not is_dimension(r.get("before")):
            continue
        rb = r["bounds"]
        hh = max(1.0, rb[3] - rb[1])
        for j, a in enumerate(add):
            if j in used_a or not is_dimension(a.get("after")):
                continue
            ab = a["bounds"]
            (rx, ry), (ax, ay) = _centre(rb), _centre(ab)
            horizontal = (rb[2] - rb[0]) >= (rb[3] - rb[1])
            along, across = (abs(ax - rx), abs(ay - ry)) if horizontal else (abs(ay - ry), abs(ax - rx))
            if across <= tol_same_line * hh and along <= 400:
                pairs.append((along, i, j))
    for d, i, j in sorted(pairs):
        if i in used_r or j in used_a:
            continue
        used_r.add(i)
        used_a.add(j)
        r, a = rem[i], add[j]
        keep.append({"type": "modified", "before": r["before"], "after": a["after"], "dimension": True,
                     "bounds": _union(r["bounds"], a["bounds"])})
    keep += [it for i, it in enumerate(rem) if i not in used_r]
    keep += [it for j, it in enumerate(add) if j not in used_a]
    for it in keep:
        if it["type"] == "modified" and is_dimension(it.get("before")) and is_dimension(it.get("after")):
            it["dimension"] = True
        elif it["type"] in ("added", "removed") and is_dimension(it.get("before") or it.get("after")):
            it["dimension"] = True
    return keep


def is_minor(it: dict) -> bool:
    """One or two characters added or removed on their own: a fixture type letter, a stray number. Listed quietly,
    never the label of a region. A retyped tag (modified) is not minor: "F2" -> "F3" is a change."""
    if it["type"] not in ("added", "removed"):
        return False
    t = ((it.get("after") if it["type"] == "added" else it.get("before")) or "").strip()
    if len(t) <= 1:
        return True
    # two letters are a word ("IT", "UP"); two characters with a digit or a mark on their own are a stray tag fragment
    return len(t) <= MINOR_MAX_CHARS and not t.isalpha()


def reflow_groups(moved: list[dict], tol: float = 3.0) -> tuple[list, list]:
    """Moved text that travels together (a legend pushed down by a longer schedule) is a re-flow, not an edit.
    → (reflowed, the rest)."""
    groups: list[list] = []
    for it in moved:
        for g in groups:
            if abs(g[0]["dx"] - it["dx"]) <= tol and abs(g[0]["dy"] - it["dy"]) <= tol:
                g.append(it)
                break
        else:
            groups.append([it])
    flow, rest = [], []
    for g in groups:
        (flow if len(g) >= REFLOW_MIN_LINES else rest).extend(g)
    return flow, rest


def label_above(lines: list[dict], b, reach: float = 60.0) -> str | None:
    """The short caption printed just above (or left of) a title-block value: DATE, ISSUE, SCALE, SHEET NUMBER."""
    best = None
    cx = (b[0] + b[2]) / 2
    for ln in lines:
        t = ln["text"].strip()
        if not t or len(t) > 24 or not TB_WORDS.search(t) or t.upper() != t:
            continue
        if ln["y1"] <= b[1] + 2 and b[1] - ln["y1"] <= reach and ln["x0"] - 40 <= cx and abs(ln["x0"] - b[0]) <= 60:
            d = b[1] - ln["y1"]
            if best is None or d < best[0]:
                best = (d, t)
    return best[1] if best else None


# ── flips, doors, objects ────────────────────────────────────────────────────

def _seg_key(s, q: float = 1.5):
    a, b = (s[0], s[1]), (s[2], s[3])
    if (a[0], a[1]) > (b[0], b[1]):
        a, b = b, a
    return (round(a[0] / q), round(a[1] / q), round(b[0] / q), round(b[1] / q))


def match_share(src: list, dst: list, q: float = 1.5) -> float:
    """Share of ``src`` length whose segments land on a ``dst`` segment (endpoints within about ``q`` px)."""
    if not src or not dst:
        return 0.0
    keys: dict = defaultdict(int)
    for s in dst:
        k = _seg_key(s, q)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for ex in (-1, 0, 1):
                    for ey in (-1, 0, 1):
                        keys[(k[0] + dx, k[1] + dy, k[2] + ex, k[3] + ey)] += 1
    hit = sum(seg_len(s) for s in src if keys.get(_seg_key(s, q)))
    return hit / max(1e-9, total_len(src))


def detect_flip(removed: list, added: list) -> str | None:
    """Removed linework mirrored about its own box lands on the added linework: a door's swing reversed, a detail drawn
    the other hand. → "left-right" / "up-down" / None."""
    if len(removed) < 2 or len(added) < 2 or len(removed) > 400:
        return None
    rb, ab = _segs_bbox(removed), _segs_bbox(added)
    if abs(total_len(removed) - total_len(added)) > 0.05 * total_len(removed):
        return None
    for axis in ("left-right", "up-down"):
        if axis == "left-right":
            c = (min(rb[0], ab[0]) + max(rb[2], ab[2])) / 2
            m = [(2 * c - s[0], s[1], 2 * c - s[2], s[3]) for s in removed]
        else:
            c = (min(rb[1], ab[1]) + max(rb[3], ab[3])) / 2
            m = [(s[0], 2 * c - s[1], s[2], 2 * c - s[3]) for s in removed]
        if match_share(m, added) >= 0.8:
            return axis
    return None


TOUCH_MAX = 400     # all-pairs passes (door arcs, edges touching a moved object) skip a region larger than this, as detect_flip does


def find_doors(segs: list, curve_keys: set, boxes: list | None = None) -> int:
    """Door swings in a set of segments: a quarter arc (curve chords) with a straight leaf as long as its radius from
    one of its ends. ``boxes`` (a list) receives each door's box."""
    if not curve_keys:
        return 0
    arcs = [s for s in segs if _seg_key(s, 1.0) in curve_keys]
    if len(arcs) < 3 or len(arcs) > TOUCH_MAX:      # the arc grouping is all-pairs: a huge region is not read for doors
        return 0
    straight = [s for s in segs if _seg_key(s, 1.0) not in curve_keys]
    n = 0
    for g in connected_groups(arcs, gap=1.0):
        pts = [(s[0], s[1]) for s in g] + [(s[2], s[3]) for s in g]
        # the arc's two free ends: points seen once
        cnt: dict = defaultdict(int)
        for p in pts:
            cnt[(round(p[0]), round(p[1]))] += 1
        ends = [p for p, c in cnt.items() if c == 1]
        if len(ends) != 2:
            continue
        chord = math.dist(ends[0], ends[1])
        arc = total_len(g)
        if chord < 6 or not 1.03 <= arc / chord <= 1.25:
            continue
        r = chord / math.sqrt(2)
        for leaf in straight:
            L = seg_len(leaf)
            if abs(L - r) > 0.15 * r:       # a chord of the swing may lie on unchanged ink (it is then not in the set)
                continue
            le = [(leaf[0], leaf[1]), (leaf[2], leaf[3])]
            if any(math.dist(e, q) <= 2.0 for e in ends for q in le):
                n += 1
                if boxes is not None:
                    boxes.append(_segs_bbox(g + [leaf]))
                break
    return n


def objects_of(segs: list, upp: float | None) -> list[tuple]:
    """Connected objects of a set of segments → [(w, h, bbox)] of the closed-ish ones (boxes: a light fixture, a
    footing, a wall's outline)."""
    if not segs or len(segs) > 400:
        return []
    out = []
    for g in connected_groups(segs, gap=1.0):
        if len(g) < 3:
            continue
        bb = _segs_bbox(g)
        w, h = bb[2] - bb[0], bb[3] - bb[1]
        if w > 6 and h > 6 and total_len(g) >= 1.5 * (w + h):
            out.append((w, h, bb))
    return out
