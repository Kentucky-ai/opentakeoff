"""Systems tracer: a sheet's drawn runs as numbered NETWORKS of one pen.

Owner 2026-10-21 ("MEP and AEC linear takeoffs"): one-click tracing asked the model to put a seed point on
the right line and scored 18 of 77 real runs within tolerance. This module reads the runs the way an estimator
does: every stroke on the sheet is grouped by its pen (stroke width, colour, dash pattern, PDF layer), strokes
of one pen that touch are one network, and the gaps a plotter leaves in a run (flattened dashes, the break
where the linetype's own "CW" label is written, the break where one pipe crosses another) are bridged. The
model then names networks by number ("3 and 7 are domestic cold water", "every run in pen 4") and the server
measures them exactly: LF by system and size, fittings where the run branches or turns, and loose ends.

Frame: points in the VISUAL page (rotation applied, origin top-left, y down), the frame render_sheet_image
and extract_sheet_text use. Lengths leave as feet through ``ft_per_pt`` (= 2 x the sheet's units_per_px; the
canvas renders 2 px per PDF point, scale_labels.py).

The walk is cached per page (``read_page``); ``networks`` is a pure function of it, so a list call and the
measure call that follows it number the networks identically."""
from __future__ import annotations

import functools
import math
import re
from collections import defaultdict
from pathlib import Path

import pdfdoc

CURVE_STEPS = 4            # Bezier chords, as sheet_image
SNAP_PT = 0.6              # endpoints closer than this are one node
TEE_PT = 0.8               # an endpoint this close to another segment's body tees into it
CLOSE_PT = 2.5             # two loose ends this close are one line, whatever their direction
DASH_GAP_PT = 14.0         # a collinear gap this short is a dash or a crossing break
CHORD_MIN_PT = 0.05        # a piece this long whose ends snap together is a dash's closing chord, not a dot
LONG_DASH_GAP_PT = 24.0    # ...and up to this when both dashes are long (gap <= 0.6 x the shorter dash)
FAN_PT = 10.0              # strokes of a drawn arrowhead or filled end marker
TICK_PT = 9.0              # a stub this short (1/8" of paper) off a run is a tick mark, not pipe or wire
LABEL_GAP_PT = 72.0        # a collinear gap this long only when a word sits in it (the linetype label)
CORNER_PT = 8.0            # a dashed corner: both rays meet within this of their ends
ALIGN_SIN = math.sin(math.radians(6))
RANK = {"close": 0, "break": 1, "symbol": 1, "label": 2, "corner": 3}
SYMBOL_GAP_PT = 3 * 14.0   # a linetype's symbol between its dashes (a silt fence's ticks, a fence's x): a gap this long
SYMBOL_TICK_PT = 6.0       # ...crossed by short strokes of the run's own pen, no longer than this
GAP_STOP_PT = 10.0         # a bridged gap this long opens a place a run can stop (a crossing's break is shorter)
STOP_SNAP_PT = 8.0         # a point this close to an end, tee, turn or device means that stop
SNAP_SLACK_PT = 2.0        # edges this much farther from a named point than the nearest are still what it may mean
MIN_NETWORK_PT = 24.0      # shorter networks are letters, ticks and symbols, never runs
DASHED_MIN_PT = 12.0       # ...but a pen with a dash pattern draws linetypes, never letters: its runs from this long
CONNECTOR_PT = 12.0        # ... unless both ends of the short piece meet other runs of its pen this close
SYMBOL_PT = 20.0           # a closed outline no bigger than this is a device symbol on a run
MAX_SEGS = 400_000

# System abbreviations as plan legends write them. A word on or beside a network that matches is its system;
# anything not listed still counts when it sits IN the run's own gap (a linetype label names its system).
SYSTEMS = {
    # plumbing
    "CW", "DCW", "HW", "DHW", "HWR", "HWC", "HWS", "TW", "TWR", "SAN", "SS", "W", "V", "VTR", "ST", "SD", "RL",
    "IW", "AW", "PW", "RO", "DI", "NPW", "G", "NG", "GAS", "LPG", "MG", "CA", "A", "VAC", "MV", "O2", "N2",
    "FS", "FP", "SP", "STM", "STORM", "OD", "IWS", "GW", "FOS", "FOR",
    # hydronic / steam
    "CHWS", "CHWR", "CHS", "CHR", "CWS", "CWR", "CDS", "CDR", "HHWS", "HHWR", "HHW", "HWSR", "CHWSR",
    "GLS", "GLR", "GS", "GR", "HPS", "HPR", "MPS", "LPS", "HPC", "MPC", "LPC", "PC", "PD", "CD", "RS", "RD",
    "RFS", "RFL", "HGB", "SL", "LL", "HG", "DTW", "BFW", "FOV", "EXP",
    # air
    "SA", "RA", "EA", "OA", "TA", "FA", "MA", "GEX", "KEX", "DEX",
    # electrical / low voltage
    "E", "C", "P", "T", "TEL", "COMM", "FA", "CATV", "UE", "UT", "OHE", "UGE", "PRI", "SEC", "LV",
    # site
    "SW", "SSWR", "WL", "FM", "FH", "CO",
}
# system words that are also ordinary words or single letters: trusted only on the run itself or beside a size
AMBIGUOUS = {"A", "C", "E", "G", "P", "T", "V", "W", "FOR", "CO", "SP", "FA", "MA", "SL", "LL", "PC", "PD", "RS", "RD",
             "HG", "EXP", "OD", "CD", "SS", "ST", "SD", "RL", "LV", "SEC", "PRI", "FM", "WL", "SW", "FS"}
SIZE_PIPE = re.compile(r'^(\d+(?:[-\s]\d/\d)?|\d/\d)(?:"|”|″|IN)?(?:Ø|ø|DIA)?$', re.I)
SIZE_DUCT = re.compile(r'^(\d{1,3})"?\s*[xX×]\s*(\d{1,3})"?$')
SIZE_CONDUIT = re.compile(r'^(\d+(?:[-\s]\d/\d)?|\d/\d)"?\s*C$')
SIZE_ROUND = re.compile(r'^(\d{1,3})"?\s*(?:Ø|ø|DIA|RD)$', re.I)


def _norm_dash(d) -> str:
    """PyMuPDF writes '[ 3 2 ] 0'; the phase is where the pattern starts, not which pen it is."""
    if not d:
        return ""
    m = re.match(r"\[\s*([^\]]*)\]", str(d))
    nums = [round(float(x), 1) for x in (m.group(1).split() if m else [])]
    return " ".join(f"{x:g}" for x in nums)


def _colour(c) -> str:
    if not c:
        return "none"
    return "#" + "".join(f"{max(0, min(255, round(v * 255))):02x}" for v in c[:3])


def _white(c) -> bool:
    """a stroke drawn in white (or within a few steps of it) shows nothing on the sheet"""
    return bool(c) and len(c) >= 3 and min(c[:3]) >= 0.96


@functools.lru_cache(maxsize=4)
def _read_cached(path_str: str, page_no: int, mtime_ns: int) -> dict:
    doc = pdfdoc.open_pdf(path_str)
    try:
        page = doc[page_no]
        W, H = page.rect.width, page.rect.height
        rm = page.rotation_matrix if page.rotation else None

        def pt(p):
            q = pdfdoc.Point(p) * rm if rm else pdfdoc.Point(p)
            return (q.x, q.y)

        layers = None
        drawings = pdfdoc.shared_drawings(page, extended=True)
        try:
            import ocwalk
            layers = ocwalk.drawing_layers(Path(path_str), page_no, drawings)
        except Exception:
            layers = None
        pens: dict[tuple, int] = {}
        pen_list: list[dict] = []
        segs: list[tuple] = []          # (x0, y0, x1, y1, pen)
        symbol_segs: set[int] = set()
        seg_symbol: dict[int, int] = {}  # segment -> the drawing of the device outline it belongs to
        symbols: list[int] = []
        seen: set = set()
        dead: set[int] = set()          # outline strokes replaced by the one stroke they draw (a heavy dash)
        for k, d in enumerate(drawings):
            dtype = d.get("type", "")
            if dtype in ("clip", "group", "f") or "s" not in dtype:
                continue                 # fill-only paths are poché, never a run
            if _white(d.get("color")):
                continue                 # white ink is no ink: the mask behind a tag (Carver M1.01's '6x7' box)
            layer = ""
            if layers is not None and layers[k] and not str(layers[k]).startswith("\x00"):
                layer = str(layers[k])
            key = (round(float(d.get("width") or 0.0), 2), _colour(d.get("color")), _norm_dash(d.get("dashes")), layer)
            pen = pens.get(key)
            if pen is None:
                pen = pens[key] = len(pen_list)
                pen_list.append({"width_pt": key[0], "colour": key[1], "dash": key[2], "layer": key[3]})
            if "f" in dtype:
                strip = _strip_centreline(d.get("items", ()), pt)
                if strip is not None:
                    # a filled band drawn as a strip of triangles (Bryan C-3's fire-lane stripe round its curve):
                    # one stroke along its middle, never each triangle's outline
                    for a, b in zip(strip, strip[1:]):
                        segs.append((a[0], a[1], b[0], b[1], pen))
                    continue
            # subpaths: items continue one another until one starts somewhere else. A small CLOSED subpath (a
            # receptacle's circle, a valve's box, an arrowhead) is a device on a run, never its length.
            sub_segs: list[int] = []
            sub_start = sub_end = None
            sub_closed_kind = False
            filled = "f" in dtype               # a fill closes every subpath, not just the last
            d_first = len(segs)

            def close_sub():
                if not sub_segs:
                    return
                xs = [v for s in sub_segs for v in (segs[s][0], segs[s][2])]
                ys = [v for s in sub_segs for v in (segs[s][1], segs[s][3])]
                closed = sub_closed_kind or filled or (sub_start is not None and sub_end is not None and
                                             math.hypot(sub_start[0] - sub_end[0], sub_start[1] - sub_end[1]) <= SNAP_PT)
                lines = [segs[s][:4] for s in sub_segs]
                if closed and len(lines) == 2:
                    # a triangle of a filled strip (Bryan C-3's fire-lane stripe round its curve): its third side is
                    # the one it shares with the triangle before, already taken as a stroke, so only two are its own
                    ends = [(x, y) for x0, y0, x1, y1 in lines for x, y in ((x0, y0), (x1, y1))]
                    free = [q for q in ends if sum(math.dist(q, r) <= 0.05 for r in ends) == 1]
                    if len(free) == 2:
                        lines.append((free[0][0], free[0][1], free[1][0], free[1][1]))
                if closed and len(lines) >= 3:
                    axis = _fat_dash_axis(lines)
                    if axis is not None:
                        # a heavy dash drawn as a filled figure (Bryan SP25-027's storm drain: each dash two
                        # triangles) is one stroke along its long axis, never walked round its outline
                        dead.update(sub_segs)
                        dk = (pen,) + tuple(sorted(((round(axis[0]), round(axis[1])), (round(axis[2]), round(axis[3])))))
                        if dk not in seen:                 # a dash drawn as two halves is still one dash
                            seen.add(dk)
                            segs.append((*axis, pen))
                        return
                if closed and max(max(xs) - min(xs), max(ys) - min(ys)) <= SYMBOL_PT:
                    sid = len(symbols)
                    symbols.append(k)
                    for s in sub_segs:
                        symbol_segs.add(s)
                        seg_symbol[s] = sid

            for it in d.get("items", ()):
                op = it[0]
                if op == "l":
                    pts = [pt(it[1]), pt(it[2])]
                elif op == "c":
                    p0, p1, p2, p3 = (pt(q) for q in it[1:5])
                    pts = []
                    for s in range(CURVE_STEPS + 1):
                        t = s / CURVE_STEPS
                        a, b, c, e = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
                        pts.append((a * p0[0] + b * p1[0] + c * p2[0] + e * p3[0],
                                    a * p0[1] + b * p1[1] + c * p2[1] + e * p3[1]))
                elif op == "re":
                    r = it[1]
                    pts = [pt((r.x0, r.y0)), pt((r.x1, r.y0)), pt((r.x1, r.y1)), pt((r.x0, r.y1)), pt((r.x0, r.y0))]
                elif op == "qu":
                    q = it[1]
                    pts = [pt(q.ul), pt(q.ur), pt(q.lr), pt(q.ll), pt(q.ul)]
                else:
                    continue
                if op in ("re", "qu") or sub_end is None or math.hypot(pts[0][0] - sub_end[0], pts[0][1] - sub_end[1]) > 0.05:
                    close_sub()
                    sub_segs, sub_start, sub_closed_kind = [], pts[0], op in ("re", "qu")
                sub_end = pts[-1]
                for a, b in zip(pts, pts[1:]):
                    if a != b:
                        # a stroke drawn twice (CAD exports often do) is one stroke: its doubled ends would read as
                        # a joint and the dash after it would never be bridged
                        dk = (pen,) + tuple(sorted(((round(a[0], 1), round(a[1], 1)), (round(b[0], 1), round(b[1], 1)))))
                        if dk in seen:
                            continue
                        seen.add(dk)
                        sub_segs.append(len(segs))
                        segs.append((a[0], a[1], b[0], b[1], pen))
            if d.get("closePath") and sub_segs:
                sub_closed_kind = True
            close_sub()
            mine = [i for i in range(d_first, len(segs)) if i not in dead]
            if 3 <= len(mine) <= 8:
                # a figure drawn in loose strokes that go out and back (a heavy dash as two triangles' outlines):
                # one stroke along it when it is thin and dash-sized
                axis = _fat_dash_axis([segs[i][:4] for i in mine])
                ink = sum(math.hypot(segs[i][2] - segs[i][0], segs[i][3] - segs[i][1]) for i in mine)
                if axis is not None and (math.hypot(axis[2] - axis[0], axis[3] - axis[1]) > FAT_DASH_MAX_PT
                                         or ink < 1.8 * math.hypot(axis[2] - axis[0], axis[3] - axis[1])):
                    axis = None
                if axis is not None:
                    dead.update(mine)
                    for i in mine:                       # a dash-sized figure was taken for a device: it is not one
                        seg_symbol.pop(i, None)
                        symbol_segs.discard(i)
                    dk = (pen,) + tuple(sorted(((round(axis[0]), round(axis[1])), (round(axis[2]), round(axis[3])))))
                    if dk not in seen:
                        seen.add(dk)
                        segs.append((*axis, pen))
            if len(segs) > MAX_SEGS:
                break
        _loop_symbols(segs, seg_symbol, symbol_segs, symbols)
        segs, seg_symbol, symbol_segs = _drop_offset_copies(segs, seg_symbol, symbol_segs, dead)
        import shx_text
        words = []
        for wx0, wy0, wx1, wy1, word, *_ in shx_text.page_words(page):
            word = word.strip()
            if not word:
                continue
            r = pdfdoc.Rect(wx0, wy0, wx1, wy1)
            if rm:
                r = (r * rm).normalize()
            words.append((r.x0, r.y0, r.x1, r.y1, word))
        words = _stacked_fractions(page, rm, _dedupe_words(words))
        return {"W": W, "H": H, "pens": pen_list, "segs": segs, "words": words,
                "symbol_segs": symbol_segs, "seg_symbol": seg_symbol,
                "truncated": len(segs) > MAX_SEGS, "layers_trusted": layers is not None}
    finally:
        doc.close()


def _loop_symbols(segs, seg_symbol, symbol_segs, symbols) -> None:
    """A device outline exported as separate strokes (Set G's 10-chord circles, one line each) is still a
    device: a small CLOSED ring of one pen's strokes. Rings are found by polygonizing the short strokes, so a wire that
    ends on a ring's corner, or a slot line crossing it, does not hide the ring."""
    from shapely.geometry import LineString
    from shapely.ops import polygonize
    by_pen = defaultdict(list)
    for i, (x0, y0, x1, y1, pen) in enumerate(segs):
        if i not in seg_symbol and math.hypot(x1 - x0, y1 - y0) <= SYMBOL_PT:
            by_pen[pen].append(i)
    key = lambda x, y: (round(x / 0.05), round(y / 0.05))
    for pen, ids in by_pen.items():
        if len(ids) < 3:
            continue
        edge_of = {}
        lines = []
        for i in ids:
            x0, y0, x1, y1, _p = segs[i]
            edge_of[frozenset((key(x0, y0), key(x1, y1)))] = i
            lines.append(LineString([(x0, y0), (x1, y1)]))
        for poly in polygonize(lines):
            x0, y0, x1, y1 = poly.bounds
            if max(x1 - x0, y1 - y0) > SYMBOL_PT or poly.area <= 0:
                continue
            ring = list(poly.exterior.coords)
            members = [edge_of.get(frozenset((key(*a), key(*b)))) for a, b in zip(ring, ring[1:])]
            if not members or any(m is None for m in members):
                continue                           # a ring made of pieces of longer strokes is not an outline
            sid = len(symbols)
            symbols.append(-1)
            for m in members:
                seg_symbol[m] = sid
                symbol_segs.add(m)


COPY_OFFSET_PT = 1.2       # a stroke repeated this close beside itself, in its own pen, is one stroke drawn twice


FAT_DASH_PT = 6.0          # a closed figure no wider than this and 3x as long is one heavy stroke
FAT_DASH_MAX_PT = 60.0     # ...and, drawn as loose strokes, no longer than a dash


def _in_lines(tri, edges, nodes, inc_e) -> bool:
    """a small triangle two of whose sides carry straight on into longer lines (a hatch line meeting a stripe's edge
    near its corner) is where lines cross, never an arrowhead drawn on its own"""
    def unit(k, frm):
        a, b = edges[k][0], edges[k][1]
        to = b if a == frm else a
        dx, dy = nodes[to][0] - nodes[frm][0], nodes[to][1] - nodes[frm][1]
        L = math.hypot(dx, dy)
        return (dx / L, dy / L) if L else None
    carried = 0
    for k in tri:
        for end in edges[k][:2]:
            u = unit(k, end)
            if u is None:
                continue
            if any(j not in tri and (w := unit(j, end)) is not None and u[0] * w[0] + u[1] * w[1] < -0.99
                   for j in inc_e.get(end, ())):
                carried += 1
                break
    return carried >= 2


def _strip_centreline(items, pt):
    """the middle line of a band filled as a strip of triangles, each sharing a side with the next: through the
    midpoints of the shared sides, from the middle of one end's cap to the other's; a quad of two triangles (one
    step of a curved stripe, one heavy dash) is the line from cap to cap through its middle. None when the path is
    not such a strip, or is wider than a heavy stroke."""
    tris, cur = [], []
    for it in items:
        if it[0] != "l":
            return None
        a, b = pt(it[1]), pt(it[2])
        if cur and math.dist(a, cur[-1]) > 0.05:
            tris.append(cur)
            cur = []
        if not cur:
            cur = [a]
        cur.append(b)
    if cur:
        tris.append(cur)
    verts = []
    for t in tris:
        vs = []
        for q in t:
            if not any(math.dist(q, r) <= 0.05 for r in vs):
                vs.append(q)
        if len(vs) != 3:
            return None
        verts.append(vs)
    if len(verts) < 2:
        return None

    def shared(t0, t1):
        return [q for q in t0 if any(math.dist(q, r) <= 0.05 for r in t1)]
    rungs = []
    for t0, t1 in zip(verts, verts[1:]):
        sh = shared(t0, t1)
        if len(sh) != 2 or (len(verts) >= 4 and math.dist(*sh) > FAT_DASH_PT):
            return None                           # (a quad's two triangles share its diagonal, however long)
        rungs.append(sh)
    mids = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in rungs]

    def cap(t, rung):                             # the end's own short side: its free corner and the nearer rung end
        free = next(q for q in t if not any(math.dist(q, r) <= 0.05 for r in rung))
        near = min(rung, key=lambda r: math.dist(r, free))
        return ((free[0] + near[0]) / 2, (free[1] + near[1]) / 2)
    pts = [cap(verts[0], rungs[0])] + mids + [cap(verts[-1], rungs[-1])]
    length = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    width = max(math.dist(*_cap_side(verts[0], rungs[0])), math.dist(*_cap_side(verts[-1], rungs[-1])))
    if length < 3 * width or width > FAT_DASH_PT or length < 3.0:
        return None                               # a box, a fat symbol, or a speck: not a band
    return pts


def _cap_side(t, rung):
    free = next(q for q in t if not any(math.dist(q, r) <= 0.05 for r in rung))
    return free, min(rung, key=lambda r: math.dist(r, free))


def _fat_dash_axis(lines):
    """the long axis (x0, y0, x1, y1) of a closed figure drawn as a thick stroke, else None"""
    from shapely.geometry import MultiPoint
    pts = [(x, y) for x0, y0, x1, y1 in lines for x, y in ((x0, y0), (x1, y1))]
    try:
        rect = MultiPoint(pts).minimum_rotated_rectangle
    except Exception:
        return None
    if rect.geom_type != "Polygon":
        return None
    c = list(rect.exterior.coords)[:4]
    e0, e1 = math.dist(c[0], c[1]), math.dist(c[1], c[2])
    width, length = min(e0, e1), max(e0, e1)
    if not (0.3 <= width <= FAT_DASH_PT and length >= 3 * width and length >= 6.0):
        return None
    if e0 >= e1:                                  # long sides c0-c1 and c2-c3: the axis joins the short sides' middles
        a, b = ((c[1][0] + c[2][0]) / 2, (c[1][1] + c[2][1]) / 2), ((c[3][0] + c[0][0]) / 2, (c[3][1] + c[0][1]) / 2)
    else:
        a, b = ((c[0][0] + c[1][0]) / 2, (c[0][1] + c[1][1]) / 2), ((c[2][0] + c[3][0]) / 2, (c[2][1] + c[3][1]) / 2)
    return (a[0], a[1], b[0], b[1])


def _drop_offset_copies(segs, seg_symbol, symbol_segs, dead=frozenset()):
    """A line drawn twice a hair apart (Jeff City P111's CW: two strokes 1 pt apart, joined at the far end) is one line:
    measured between two points it would otherwise run out along one copy and back along the other. The shorter of
    two parallel same-pen strokes lying within COPY_OFFSET_PT of each other along 90% of its length is dropped."""
    cell = 8.0
    grid = defaultdict(list)
    info = []
    for i, (x0, y0, x1, y1, pen) in enumerate(segs):
        L = math.hypot(x1 - x0, y1 - y0)
        info.append(L)
        if i in seg_symbol or L < 3.0 or i in dead:
            continue
        grid[(int((x0 + x1) / 2 // cell), int((y0 + y1) / 2 // cell), pen)].append(i)
    drop = set(dead)
    for i, (x0, y0, x1, y1, pen) in enumerate(segs):
        L = info[i]
        if i in seg_symbol or L < 3.0 or i in drop:
            continue
        ux, uy = (x1 - x0) / L, (y1 - y0) / L
        cx, cy = int((x0 + x1) / 2 // cell), int((y0 + y1) / 2 // cell)
        reach = int(L / 2 // cell) + 1
        for gx in range(cx - reach, cx + reach + 1):
            for gy in range(cy - reach, cy + reach + 1):
                for j in grid.get((gx, gy, pen), ()):
                    if j == i or j in drop or info[j] > L or (info[j] == L and j < i):
                        continue
                    a0, b0, a1, b1, _p = segs[j]
                    vx, vy = (a1 - a0) / info[j], (b1 - b0) / info[j]
                    if abs(ux * vy - uy * vx) > 0.02:
                        continue
                    off0 = abs((a0 - x0) * uy - (b0 - y0) * ux)
                    off1 = abs((a1 - x0) * uy - (b1 - y0) * ux)
                    if off0 > COPY_OFFSET_PT or off1 > COPY_OFFSET_PT or max(off0, off1) < 0.05:
                        continue            # exact overlaps are the reader's own business (shared strokes, dashes)
                    t0 = (a0 - x0) * ux + (b0 - y0) * uy
                    t1 = (a1 - x0) * ux + (b1 - y0) * uy
                    lo, hi = max(0.0, min(t0, t1)), min(L, max(t0, t1))
                    if hi - lo >= 0.9 * info[j]:
                        drop.add(j)
    if not drop:
        return segs, seg_symbol, symbol_segs
    remap, out = {}, []
    for i, sg in enumerate(segs):
        if i not in drop:
            remap[i] = len(out)
            out.append(sg)
    return (out, {remap[k]: v for k, v in seg_symbol.items() if k in remap},
            type(symbol_segs)(remap[k] for k in symbol_segs if k in remap))


def _dedupe_words(words):
    """Text drawn twice on itself (a bold or shadowed label, a CAD export's doubled MTEXT: Set K M401's '1 1/2" G'
    read '1 1 1/2" 1/2" G') is one word: the same text within half its height of the same spot."""
    out, seen = [], {}
    for w in words:
        x0, y0, x1, y1, t = w
        h = max(y1 - y0, x1 - x0, 1.0) * 0.5
        dup = False
        for o in seen.get(t, ()):
            if abs(o[0] - x0) <= h and abs(o[1] - y0) <= h and abs(o[2] - x1) <= h and abs(o[3] - y1) <= h:
                dup = True
                break
        if not dup:
            seen.setdefault(t, []).append(w)
            out.append(w)
    return out


def read_page(pdf_path: Path, page_no: int) -> dict:
    """One walk per page (cached on mtime): every stroked segment with its pen, and the page's words."""
    pdf_path = Path(pdf_path)
    return _read_cached(str(pdf_path), page_no, pdf_path.stat().st_mtime_ns)


class _UF:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        p = self.p
        while p[a] != a:
            p[a] = p[p[a]]
            a = p[a]
        return a

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.p[b] = a


def _grid(points, cell):
    g = defaultdict(list)
    for i, (x, y) in enumerate(points):
        g[(int(x // cell), int(y // cell))].append(i)
    return g


def _near(g, cell, x, y, r):
    cx, cy, k = int(x // cell), int(y // cell), int(r // cell) + 1
    for i in range(cx - k, cx + k + 1):
        for j in range(cy - k, cy + k + 1):
            yield from g.get((i, j), ())


def _seg_grid(segs, idx, cell):
    g = defaultdict(list)
    for s in idx:
        x0, y0, x1, y1 = segs[s][:4]
        for i in range(int(min(x0, x1) // cell), int(max(x0, x1) // cell) + 1):
            for j in range(int(min(y0, y1) // cell), int(max(y0, y1) // cell) + 1):
                g[(i, j)].append(s)
    return g


def _dist_point_seg(px, py, x0, y0, x1, y1):
    dx, dy = x1 - x0, y1 - y0
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / L2))
    qx, qy = x0 + t * dx, y0 + t * dy
    return math.hypot(px - qx, py - qy), t


def _in_gap(words_grid, words, ax, ay, bx, by):
    """A word whose centre lies in the corridor between two loose ends: the linetype's own label."""
    mx, my, r = (ax + bx) / 2, (ay + by) / 2, math.hypot(bx - ax, by - ay) / 2 + 2
    for w in _near(words_grid, 24.0, mx, my, r):
        x0, y0, x1, y1, _ = words[w]
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        d, t = _dist_point_seg(cx, cy, ax, ay, bx, by)
        if 0.0 < t < 1.0 and d <= max(3.0, (y1 - y0) * 0.8, (x1 - x0) * 0.8):
            return w
    return None


def _signature(strokes, gaps):
    """A straight line's linetype from its printed dashes: 'solid', 'dash', 'dashdot', 'dashdot2' (two dots per
    period), with the long dash's length binned so a hidden line and a long-dash phantom stay apart. Lines too short
    to show a period are 'unknown' and agree with any linetype."""
    if not gaps:
        return "solid" if sum(strokes) >= 18.0 else "unknown"
    if len(strokes) < 3:
        return "unknown"
    dots = sum(1 for s in strokes if s <= 2.6)
    longs = [s for s in strokes if s > 2.6]
    if not longs:
        return "dot"
    longs.sort()
    med = longs[len(longs) // 2]
    ratio = dots / len(longs)
    kind = "dash" if ratio < 0.4 else ("dashdot" if ratio < 1.5 else "dashdot2")
    return f"{kind}:{round(math.log2(max(med, 1.0)) * 2) / 2:g}"


def _pattern(strokes):
    """A dashed line's period as counts per long dash: (short dashes, dots, the long dash's length bin), so a legend's
    one-period sample ('—— - ——' cold water, '—— - - ——' hot water) and the plan's long line drawn in it compare.
    The sample's long dashes are fence posts (one more than its periods): counts are per gap between long dashes.
    None for a line with fewer than two long dashes."""
    if len(strokes) < 3:
        return None
    srt = sorted(strokes)
    thr = 0.45 * srt[min(len(srt) - 1, int(len(srt) * 0.75))]
    longs = sorted(x for x in strokes if x >= thr)
    if len(longs) < 2:
        return None
    dots = sum(1 for x in strokes if x < thr and x <= 2.6)
    shorts = sum(1 for x in strokes if x < thr) - dots
    k = len(longs) - 1
    return (round(shorts / k), round(dots / k), round(math.log2(max(longs[len(longs) // 2], 1.0)) * 2) / 2)


def _agree(a, b):
    return a == b or a == "unknown" or b == "unknown"


def _ticked_gap(segs, sg, ax, ay, bx, by, own_a, own_b) -> bool:
    """a gap in a run crossed by two or more short strokes of the run's pen, each centred on its line: the linetype's
    own symbol (JB C-105's silt fence: long dashes with two ticks across each gap), never a crossing line (longer) or
    a stray mark beside a sewer (off the line)"""
    L = math.hypot(bx - ax, by - ay)
    if L <= 0:
        return False
    ux, uy = (bx - ax) / L, (by - ay) / L
    mx, my = (ax + bx) / 2, (ay + by) / 2
    ticks = []
    for s in _near(sg, 8.0, mx, my, L / 2):
        if s in (own_a, own_b):
            continue
        x0, y0, x1, y1 = segs[s][:4]
        ls = math.hypot(x1 - x0, y1 - y0)
        if ls == 0 or ls > SYMBOL_TICK_PT:
            continue
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        along = (cx - ax) * ux + (cy - ay) * uy
        if 0.15 * L <= along <= 0.85 * L and abs(-(cx - ax) * uy + (cy - ay) * ux) <= 1.0 and \
                abs((x1 - x0) * ux + (y1 - y0) * uy) / ls < 0.35:
            ticks.append((along, ls))              # centred on the line, square across it
    # the symbol repeats exactly: its ticks alike, set evenly about the gap's middle
    return len(ticks) >= 2 and max(t[1] for t in ticks) - min(t[1] for t in ticks) <= 0.5 and \
        abs(sum(t[0] for t in ticks) / len(ticks) - L / 2) <= 0.15 * L


def _pen_networks(segs, idx, words, words_grid, pipe_layer: bool = False):
    """Connected runs of ONE pen. Straight lines are rebuilt from their printed pieces first (collinear pieces that
    touch, and dashes across their gaps) and given a linetype; lines then join into a network at corners, tees,
    crossing and label breaks only when their linetypes agree, so a dash-dot CW main and the solid SAN line it
    passes are two networks even when one pen draws both."""
    ends = []                                     # 2 per segment
    for s in idx:
        x0, y0, x1, y1 = segs[s][:4]
        ends.append((x0, y0))
        ends.append((x1, y1))
    n = len(ends)

    def outward(e):
        s = idx[e // 2]
        x0, y0, x1, y1 = segs[s][:4]
        dx, dy = (x1 - x0, y1 - y0) if e % 2 == 1 else (x0 - x1, y0 - y1)
        L = math.hypot(dx, dy) or 1.0
        return dx / L, dy / L

    def piece(e):
        x0, y0, x1, y1 = segs[idx[e // 2]][:4]
        return math.hypot(x1 - x0, y1 - y0)

    def collinear_opposed(e, f):
        (ux, uy), (vx, vy) = outward(e), outward(f)
        return ux * vx + uy * vy < -math.cos(math.radians(6))

    # snap: one representative per SNAP_PT cell, each end joins the representatives of its own and neighbouring
    # cells (a point thousands of ends meet at costs one lookup each, not a pair each)
    node_of = _UF(n)
    rep = {}
    for e, (x, y) in enumerate(ends):
        cx, cy = int(math.floor(x / SNAP_PT)), int(math.floor(y / SNAP_PT))
        r = rep.get((cx, cy))
        if r is None:
            rep[(cx, cy)] = e
        else:
            node_of.union(r, e)
    for (cx, cy), r in rep.items():
        x, y = ends[r]
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                o = rep.get((cx + dx, cy + dy))
                if o is not None and o != r and abs(ends[o][0] - x) <= SNAP_PT and abs(ends[o][1] - y) <= SNAP_PT:
                    node_of.union(r, o)
    at_node = defaultdict(list)
    for e in range(n):
        at_node[node_of.find(e)].append(e)
    # a piece whose two ends snapped to one point (a dash's 0.13 pt closing chord, Fair-4H E-102's circuit arcs) is
    # no branch there: it leaves the dash's real end loose, so the dash gap after it is bridged
    # (a printed dot is no such piece: zero long, it stays a branch where it sits)
    chord = {e for e in range(n) if node_of.find(e) == node_of.find(e ^ 1) and piece(e) >= CHORD_MIN_PT}
    deg = {nd: sum(1 for e in es if e not in chord) for nd, es in at_node.items()}

    # 1. straight lines: pieces meeting end to end in a straight line, then dashes across short gaps
    line = _UF(n)
    for e in range(0, n, 2):
        line.union(e, e + 1)
    for nd, es in at_node.items():
        if len(es) <= 8:
            for i, e in enumerate(es):
                for f in es[i + 1:]:
                    if collinear_opposed(e, f):
                        line.union(e, f)
            continue
        # a node thousands of ends meet at (a hatch origin, a symbol's centre): pair by direction bucket, not by pair
        bins = defaultdict(list)
        for e in es:
            ux, uy = outward(e)
            bins[round(math.degrees(math.atan2(uy, ux)) / 4) % 90].append(e)
        for b, members in bins.items():
            for ob in ((b + 45) % 90, (b + 44) % 90, (b + 46) % 90):
                for f in bins.get(ob, ()):
                    if collinear_opposed(members[0], f):
                        for e in members:
                            if collinear_opposed(e, f):
                                line.union(e, f)
                        break
    loose = [e for e in range(n) if deg[node_of.find(e)] == 1 and e not in chord]
    lg = _grid([ends[e] for e in loose], 16.0)
    gaps = []                                     # (e, f, gap, kind)
    used = set()
    for e in loose:
        if e in used:
            continue
        ax, ay = ends[e]
        ux, uy = outward(e)
        best = None
        for jj in _near(lg, 16.0, ax, ay, LONG_DASH_GAP_PT):
            f = loose[jj]
            if f == e or f in used:
                continue
            bx, by = ends[f]
            gx, gy = bx - ax, by - ay
            gap = math.hypot(gx, gy)
            if gap > LONG_DASH_GAP_PT or gap == 0:
                continue
            along, perp = gx * ux + gy * uy, abs(gx * uy - gy * ux)
            if gap > DASH_GAP_PT and gap > min(LONG_DASH_GAP_PT, 0.6 * min(piece(e), piece(f))):
                continue
            if along > 0 and collinear_opposed(e, f) and perp <= max(0.8, gap * ALIGN_SIN):
                if best is None or gap < best[0]:
                    best = (gap, f)
        if best:
            used.update((e, best[1]))
            line.union(e, best[1])
            gaps.append((e, best[1], best[0], "dash"))
    # linetype per line: its strokes (touching pieces merged) and the gaps between them
    piece_len = defaultdict(list)
    line_gaps = defaultdict(list)
    for i, s in enumerate(idx):
        x0, y0, x1, y1 = segs[s][:4]
        piece_len[line.find(2 * i)].append((i, math.hypot(x1 - x0, y1 - y0)))
    for e, f, gap, _k in gaps:
        line_gaps[line.find(e)].append(gap)
    stroke = _UF(n)                               # pieces of one stroke touch end to end on one line
    for e in range(0, n, 2):
        stroke.union(e, e + 1)
    for nd, es in at_node.items():
        by_line = defaultdict(list)
        for e in es:
            by_line[line.find(e)].append(e)
        for es_l in by_line.values():
            for f in es_l[1:]:
                stroke.union(es_l[0], f)
    stroke_len = defaultdict(lambda: defaultdict(float))
    for root, pieces in piece_len.items():
        for i, L in pieces:
            stroke_len[root][stroke.find(2 * i)] += L
    sig = {root: _signature(list(stroke_len[root].values()), line_gaps.get(root, [])) for root in piece_len}
    pat = {root: _pattern(list(stroke_len[root].values())) for root in piece_len if line_gaps.get(root)}
    line_len = {root: sum(stroke_len[root].values()) for root in piece_len}

    def agree_across(e, f):
        """across a break or label gap a piece shorter than the other line's own dash shows no period yet: it agrees"""
        a, b = line.find(e), line.find(f)
        if _agree(sig[a], sig[b]):
            return True
        for short, other in ((a, b), (b, a)):
            if sig[short] == "solid" and ":" in sig[other]:
                dash = 2 ** float(sig[other].split(":")[1])
                if line_len[short] <= 1.5 * dash:
                    return True
        return False

    # 2. networks: lines joined at corners and tees (shared nodes), tees into a body, close ends, dashed
    #    corners and label breaks, when their linetypes agree
    uf = _UF(n)
    for e in range(n):
        uf.union(e, line.find(e))
    lsig = lambda e: sig[line.find(e)]
    for nd, es in at_node.items():
        for f in es[1:]:
            if _agree(lsig(es[0]), lsig(f)):
                uf.union(es[0], f)
    sg = _seg_grid(segs, idx, 8.0)
    pos = {s: i for i, s in enumerate(idx)}
    tees = []
    loose_now = [e for e in range(n) if deg[node_of.find(e)] == 1 and e not in used and e not in chord]
    for e in loose_now:
        x, y = ends[e]
        own = idx[e // 2]
        for s in _near(sg, 8.0, x, y, TEE_PT):
            if s == own:
                continue
            x0, y0, x1, y1 = segs[s][:4]
            d, t = _dist_point_seg(x, y, x0, y0, x1, y1)
            L = math.hypot(x1 - x0, y1 - y0)
            if d <= TEE_PT and L > 0 and TEE_PT < t * L < L - TEE_PT and _agree(lsig(e), lsig(2 * pos[s])):
                uf.union(e, 2 * pos[s])
                used.add(e)
                tees.append((e, pos[s], t))
                break
    loose_now = [e for e in loose_now if e not in used]
    lg = _grid([ends[e] for e in loose_now], 16.0)
    for e in loose_now:
        if e in used:
            continue
        ax, ay = ends[e]
        ux, uy = outward(e)
        best = None
        reach = max(DASH_GAP_PT, CORNER_PT * 1.5, SYMBOL_GAP_PT)
        if pipe_layer:
            reach = LABEL_GAP_PT
        for k in range(1, 5):                     # look far only when a word sits ahead of the run
            px, py = ax + ux * LABEL_GAP_PT * k / 4, ay + uy * LABEL_GAP_PT * k / 4
            if any(True for _w in _near(words_grid, 24.0, px, py, 12.0)):
                reach = LABEL_GAP_PT
                break
        for jj in _near(lg, 16.0, ax, ay, reach):
            f = loose_now[jj]
            if f == e or f in used or not (_agree(lsig(e), lsig(f)) or agree_across(e, f)):
                continue
            bx, by = ends[f]
            gx, gy = bx - ax, by - ay
            gap = math.hypot(gx, gy)
            if gap > LABEL_GAP_PT or gap == 0:
                continue
            vx, vy = outward(f)
            kind = None
            if not _agree(lsig(e), lsig(f)) and not (gx * ux + gy * uy > 0 and collinear_opposed(e, f)):
                continue                          # the short-piece allowance is for straight continuations only
            if gap <= CLOSE_PT:
                kind = "close"
            elif gx * ux + gy * uy > 0 and collinear_opposed(e, f) and abs(gx * uy - gy * ux) <= max(0.8, gap * ALIGN_SIN):
                if gap <= DASH_GAP_PT:
                    kind = "break"
                elif gap <= SYMBOL_GAP_PT and _ticked_gap(segs, sg, ax, ay, bx, by, idx[e // 2], idx[f // 2]):
                    kind = "symbol"
                elif pipe_layer or _in_gap(words_grid, words, ax, ay, bx, by) is not None:
                    kind = "label"
            elif gap <= CORNER_PT * 1.5 and abs(ux * vy - uy * vx) > 0.5:
                den = ux * vy - uy * vx
                s_ = (gx * vy - gy * vx) / den
                t_ = (gx * uy - gy * ux) / den
                if 0 <= s_ <= CORNER_PT and 0 <= t_ <= CORNER_PT:
                    kind = "corner"
            # a straight continuation beats a turn however close the turn is: a crossing line's end must not
            # steal the run at a break (live: Tinker S7's water line turned onto the gas main)
            if kind and (best is None or (RANK[kind], gap) < (RANK[best[2]], best[0])):
                best = (gap, f, kind)
        if best:
            gap, f, kind = best
            used.update((e, f))
            uf.union(e, f)
            gaps.append((e, f, gap, kind))
    return ends, uf, node_of, at_node, tees, gaps, used, sig, line, pat


_VULGAR = {"½": " 1/2", "¼": " 1/4", "¾": " 3/4", "⅛": " 1/8", "⅜": " 3/8", "⅝": " 5/8", "⅞": " 7/8"}


# a size set tight against its system ('3"LPS', '2 1/2"CHWS&R': CAD kerning drops the space): two words in one
GLUED = re.compile(r'^(.*[\d¼½¾⅛⅜⅝⅞]\s*(?:"|”|″|\'\')\s*[ØøΦ]?)([A-Za-z][A-Za-z/&\-]{0,9})$')


LEN_SIZE = re.compile(r"""^\d+(?:\.\d+)?\s*(?:'|’|LF)\s*[~±-]\s*(\d+(?:\s?\d/\d)?\s*(?:"|”|″|''))$""", re.I)


def _parse_size(word: str):
    word = word.replace("''", '"')               # a size's inch mark set as two single quotes (MSU lot 21's 12'')
    m = LEN_SIZE.match(word.strip())
    if m:
        word = m.group(1)                        # a reach's length and size ("21'~18\"" on Carver lot C401)
    m = GLUED.match(word.strip())
    if m and (_system_word(m.group(2)) or not NOT_RUN_SIZE.match(m.group(2))):
        word = m.group(1)                        # a size set tight against its system or material ('12"R', '8"PVC')
    for k, v in _VULGAR.items():                   # '1½"' -> '1 1/2"', '¾"' -> '3/4"'
        word = word.replace(k, v)
    word = word.strip()
    w = word.strip().rstrip(".,;:").upper().replace("Ø", "Ø")
    m = SIZE_DUCT.match(w)
    if m:
        return {"kind": "rect", "w_in": int(m.group(1)), "h_in": int(m.group(2))}
    m = SIZE_CONDUIT.match(w)
    if m:
        v = _inches(m.group(1))
        return {"kind": "conduit", "trade_in": v} if v else None
    m = SIZE_ROUND.match(w)
    if m and int(m.group(1)) > 4:                 # '2"ø' is a pipe; a round duct is bigger than 4"
        return {"kind": "round", "dia_in": int(m.group(1))}
    m = SIZE_PIPE.match(w)
    if m and ('"' in word or "”" in word or "″" in word or "Ø" in w or "ø" in word):
        v = _inches(m.group(1))
        lost = re.fullmatch(r"([1-9])(14|12|34)", m.group(1).strip())
        if lost and v and v > 72:
            # a mixed number whose fraction bar the text layer dropped: '212"GAS' is 2-1/2", '114"GAS' 1-1/4"
            # (a plumbing plan's gas mains, every one read as unsized or 2")
            v = int(lost.group(1)) + {"14": 0.25, "12": 0.5, "34": 0.75}[lost.group(2)]
        if v and 0 < v <= 72:
            return {"kind": "pipe", "nps_in": round(v, 3)}
    return None


_STACKED_WORD = re.compile(r"^(\d?)(\d)(\d{1,2})([\"\u201d\u2033].*)$")


def _stacked_points(page, rm) -> list:
    """centres of a diagonal fraction's numerator: a digit followed by a digit set off ACROSS the line by a third of its
    height or more as well as along it (the '1' raised, the '2' dropped: a 1/2 whose bar the text layer does not carry).
    Orientation-free: two digits of one number sit apart along the line only."""
    pts = []
    try:
        pdfdoc._reading(page)
        lines = page._characters
    except Exception:   # noqa: BLE001 - no character read, nothing stacked
        return pts
    for glyphs, _block, _line in lines:
        for (a, ba), (c, bc) in zip(glyphs, glyphs[1:]):
            if not (a.isdigit() and c.isdigit()):
                continue
            ax, ay = (ba[0] + ba[2]) / 2, (ba[1] + ba[3]) / 2
            cx, cy = (bc[0] + bc[2]) / 2, (bc[1] + bc[3]) / 2
            h = max(abs(ba[2] - ba[0]), abs(ba[3] - ba[1]))
            if h > 0 and min(abs(cx - ax), abs(cy - ay)) >= 0.33 * h:
                q = pdfdoc.Point(ax, ay)
                pts.append(q * rm if rm else q)
    return pts


def _stacked_fractions(page, rm, words: list) -> list:
    """'12"CW' -> '1/2"CW', '112"CW' -> '1 1/2"CW' where the glyphs show a diagonal fraction (field test 2026-12-04:
    1/2" water read as 12" on a plumbing plan; 34" for 3/4")"""
    if not any(_STACKED_WORD.match(w[4]) for w in words):
        return words
    pts = _stacked_points(page, rm)
    if not pts:
        return words
    out = []
    for w in words:
        m = _STACKED_WORD.match(w[4])
        if m and any(w[0] - 1 <= p.x <= w[2] + 1 and w[1] - 1 <= p.y <= w[3] + 1 for p in pts):
            whole, num, den, rest = m.groups()
            if int(num) < int(den):
                w = (*w[:4], (f"{whole} " if whole else "") + f"{num}/{den}{rest}")
        out.append(w)
    return out


LEADER_TO_PIPE_PT = 30.0   # a leader that lands on a drain or fixture symbol: the pipe end it serves is this near its tip


_DRAIN = {"W", "SAN", "SS", "S", "SW", "WASTE"}


def _same_system(a, b) -> bool:
    a, b = str(a or "").upper(), str(b or "").upper()
    return bool(a) and (a == b or (a in _DRAIN and b in _DRAIN))


FLAG_MAX_PT = 40.0     # a keyed-note flag (a triangle or box round its number) is no bigger than this


def _annotation_shapes(page, nets) -> None:
    """Drawing annotation, never a run (field test 2026-12-04, overall plan): an enlarged-plan boundary (its broken
    box, listed as an 'RA' run) and a keyed-note flag (a small closed triangle round its number, measured as cold water
    with the leader it hangs on)."""
    segs, words = page["segs"], page["words"]
    areas = enlarged_areas(page)
    for n_ in nets:
        if n_.get("not_trade"):
            continue
        ink = [(segs[i], math.hypot(segs[i][2] - segs[i][0], segs[i][3] - segs[i][1])) for i in n_["segs"]]
        total = sum(L for _s, L in ink) or 1.0
        for a in areas:
            x0, y0, x1, y1 = a["bbox"]

            def on_edge(s_):
                return all((abs(x - x0) <= 3 or abs(x - x1) <= 3) and y0 - 3 <= y <= y1 + 3 or
                           (abs(y - y0) <= 3 or abs(y - y1) <= 3) and x0 - 3 <= x <= x1 + 3
                           for x, y in ((s_[0], s_[1]), (s_[2], s_[3])))
            if sum(L for s_, L in ink if on_edge(s_)) >= 0.8 * total:
                n_["not_trade"] = "enlarged-plan boundary"
                n_["system"], n_["system_source"] = None, None
                break
    # a flag: a closed loop of 3 or 4 strokes round one short word; its strokes are detail, not pipe
    for n_ in nets:
        if n_.get("not_trade"):
            continue
        by_pt = defaultdict(list)
        for i in n_["segs"]:
            s_ = segs[i]
            for p in ((s_[0], s_[1]), (s_[2], s_[3])):
                by_pt[(round(p[0]), round(p[1]))].append(i)
        flag = set()
        for w in words:
            t = str(w[4]).strip()
            if not (1 <= len(t) <= 3 and t.isalnum()):
                continue
            cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
            near = [i for i in n_["segs"] if max(abs(segs[i][0] - cx), abs(segs[i][2] - cx)) <= FLAG_MAX_PT
                    and max(abs(segs[i][1] - cy), abs(segs[i][3] - cy)) <= FLAG_MAX_PT]
            xs = [v for i in near for v in (segs[i][0], segs[i][2])]
            ys = [v for i in near for v in (segs[i][1], segs[i][3])]
            if not (3 <= len(near) <= 4) or not xs or not (min(xs) < cx < max(xs) and min(ys) < cy < max(ys)):
                continue
            ends = defaultdict(int)
            for i in near:
                for p in ((segs[i][0], segs[i][1]), (segs[i][2], segs[i][3])):
                    ends[(round(p[0]), round(p[1]))] += 1
            if all(c >= 2 for c in ends.values()):             # closed round the word
                flag.update(near)
        if flag:
            n_["flag_segs"] = sorted(flag)
            if len(flag) == len(n_["segs"]):
                n_["not_trade"] = "keyed-note flag"
                n_["system"], n_["system_source"] = None, None


def _leader_like_pen(page, pen, runs) -> bool:
    pens = page.get("pens") or []
    w = pens[pen].get("width_pt", 0) if pen < len(pens) else 0
    widest = max((pens[r["pen"]].get("width_pt", 0) for r in runs if r["pen"] < len(pens)), default=0)
    return bool(w and widest and w <= widest / 2.5)


def _leaders_to_pipe_ends(page, nets) -> None:
    """A sized tag's drawn leader followed from its text to its arrow, and the tag put on the run of its own system
    whose ink is nearest that arrow ('3" W UP TO FD-1': the arrow on the grey drain box, the drop ending at it). Field
    test 2026-12-04: two such tags side by side were read onto the wrong drops and the drain drops took the main's 4"."""
    segs = page["segs"]
    pens = page.get("pens") or []
    runs = [n_ for n_ in nets if not n_.get("not_trade")]
    if not runs:
        return
    width = lambda pen: pens[pen].get("width_pt", 0) if pen < len(pens) else 0
    owner = {}
    for n_ in nets:
        for i in n_["segs"]:
            owner[i] = n_
    grid = _seg_grid(segs, list(range(len(segs))), 24.0)     # every stroke: a leader is often too short to be a network
    moved = set()
    for n_ in nets:
        keep = []
        for lb in n_.get("labels") or []:
            bx = lb.get("box")
            if not (lb.get("size") and lb.get("system") and bx) or lb.get("in_run"):
                keep.append(lb)
                continue
            cx, cy = (bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2
            reach = max(bx[2] - bx[0], bx[3] - bx[1]) / 2 + 6
            # the leader: a hairline starting at the text box's edge, walked to its far end
            start = None
            for i in _near(grid, 24.0, cx, cy, reach):
                s_ = segs[i]
                if width(s_[4]) > 1.0 or _grey_pen(page, s_[4]) or owner.get(i) is n_ and not n_.get("not_trade") \
                        and not _leader_like_pen(page, s_[4], runs):
                    continue                       # the grey plan or grid through the text is no leader
                for (x, y) in ((s_[0], s_[1]), (s_[2], s_[3])):
                    if bx[0] - 4 <= x <= bx[2] + 4 and bx[1] - 4 <= y <= bx[3] + 4 and start is None:
                        start = i
            if start is None:
                keep.append(lb)
                continue
            pen = segs[start][4]
            chain, todo, pts = {start}, [start], []
            while todo:
                k = todo.pop()
                s_ = segs[k]
                pts += [(s_[0], s_[1]), (s_[2], s_[3])]
                for e in ((s_[0], s_[1]), (s_[2], s_[3])):
                    for i in _near(grid, 24.0, e[0], e[1], 2.0):
                        if i not in chain and segs[i][4] == pen and len(chain) < 40 and min(
                                math.hypot(segs[i][0] - e[0], segs[i][1] - e[1]),
                                math.hypot(segs[i][2] - e[0], segs[i][3] - e[1])) <= 1.5:
                            chain.add(i)
                            todo.append(i)
            tip = max(pts, key=lambda p: math.hypot(p[0] - cx, p[1] - cy))
            best = None
            for i in _near(grid, 24.0, tip[0], tip[1], LEADER_TO_PIPE_PT):
                r = owner.get(i)
                if r is None or r.get("not_trade") or segs[i][4] == pen or width(segs[i][4]) < width(pen):
                    continue
                if not (_same_system(r.get("system"), lb["system"]) or (not r.get("system") and any(
                        _same_system(q.get("system"), lb["system"]) and q["pen"] == r["pen"] for q in runs))):
                    continue           # a run of another system, or an unnamed one in a pen no run of this system uses
                d, _t = _dist_point_seg(tip[0], tip[1], *segs[i][:4])
                if d <= LEADER_TO_PIPE_PT and (best is None or d < best[0]):
                    best = (d, r, i)
            orig = lb.get("seg")
            d_orig = _dist_point_seg(tip[0], tip[1], *segs[orig][:4])[0] if isinstance(orig, int) and \
                orig < len(segs) and not n_.get("not_trade") and width(n_["pen"]) >= width(pen) else math.inf
            if best is None or (best[1] is n_ and best[2] == orig) or best[0] >= d_orig - 2.0:
                keep.append(lb)          # already on the stroke its arrow reaches (a stub drawn in the leader's pen)
                continue
            best[1]["labels"].append({**lb, "seg": best[2], "leader": True, "d": round(best[0], 1)})
            moved.update((id(best[1]), id(n_)))
        n_["labels"] = keep
    for r in nets:
        if id(r) in moved and not r.get("not_trade"):
            _describe(page, r)


# the largest size a building's system plausibly runs in (in): a bigger read is a fraction whose bar was lost
SYSTEM_MAX_IN = {"CW": 6.0, "HW": 4.0, "HWR": 3.0, "HWC": 3.0, "TW": 4.0, "FW": 4.0, "GAS": 8.0, "G": 8.0, "CD": 4.0,
                 "VTR": 8.0}
_LOST_BAR = {12.0: 0.5, 14.0: 0.25, 34.0: 0.75, 38.0: 0.375, 18.0: 0.125}


def _sane_size(size, system):
    """'12"CW' with no glyph evidence left: 12" cold water is not a building's; read it as the 1/2" it was printed"""
    if not size or size.get("kind") != "pipe":
        return size
    cap = SYSTEM_MAX_IN.get(str(system or "").upper())
    v = size.get("nps_in")
    if cap and v and v > cap and v in _LOST_BAR:
        return {**size, "nps_in": _LOST_BAR[v]}
    return size


_WHOLE = re.compile(r"^\d{1,2}$")
_FRACTION = re.compile(r"^\d{1,2}/\d{1,2}[\"”″']")


def _join_fractions(toks: list) -> list:
    """'2' '1/2"ø' -> '2 1/2"ø': a mixed number set as two words is one size, never a 2" and a 1/2" pipe."""
    out = []
    for t in toks:
        lost = re.match(r'^(2|4|8|16)(["\u201d].*)$', t) if out and re.fullmatch(r"[1357]|1[135]", out[-1]) else None
        if lost and int(out[-1]) < int(lost.group(1)):
            # a stacked fraction whose bar is a drawn line: '3' over '4"CW' is 3/4"CW, never a 4" pipe (live
            # 2026-12-04, a plumbing plan: 245 LF of 3/4" cold water booked as 4")
            out[-1] = f"{out[-1]}/{lost.group(1)}{lost.group(2)}"
        elif out and _WHOLE.match(out[-1]) and _FRACTION.match(t):
            out[-1] = out[-1] + " " + t
        else:
            out.append(t)
    return out


def _inches(txt: str):
    """'1 1/2' / '1-1/2' / '3/4' / '2' -> inches"""
    try:
        return sum(float(p.split("/")[0]) / float(p.split("/")[1]) if "/" in p else float(p)
                   for p in txt.replace("-", " ").split())
    except (ValueError, ZeroDivisionError):
        return None


def size_key(size) -> str:
    if not size:
        return "unsized"
    if size["kind"] == "pipe":
        return f'pipe:{size["nps_in"]:g}'
    if size["kind"] == "rect":
        return f'rect:{size["w_in"]}x{size["h_in"]}'
    if size["kind"] == "conduit":
        return f'conduit:{size["trade_in"]:g}'
    return f'round:{size["dia_in"]}'


STATUS_MARK = re.compile(r"^\(\s*[ENRDX]\s*\)$", re.I)    # '(E)' existing, '(N)' new, '(R)' relocated: a status, no system


def _system_word(word: str) -> str | None:
    if STATUS_MARK.match(word.strip()):
        return None         # Potosi M105's '(E) 4" HWS': the (E) is existing, not electrical
    m = GLUED.match(word.strip())
    if m:
        word = m.group(2)
    w = re.sub(r"[^A-Z0-9/]", "", word.upper())
    if w in SYSTEMS:
        return w
    return None


def networks(page: dict, *, region=None, ft_per_pt: float | None = None, min_pt: float = MIN_NETWORK_PT,
             legend: list[dict] | None = None) -> dict:
    """Every network on the page (optionally only those touching ``region`` = [x0,y0,x1,y1] page fractions),
    numbered by descending length so the same sheet always numbers the same way. Each network carries its graph
    (``nodes`` / ``edges``) so a path between two points on it can be measured (``path``)."""
    segs, words, W, H = page["segs"], page["words"], page["W"], page["H"]
    by_pen = defaultdict(list)
    for s, seg in enumerate(segs):
        by_pen[seg[4]].append(s)
    words_grid = _grid([((w[0] + w[2]) / 2, (w[1] + w[3]) / 2) for w in words], 24.0)
    out = []
    for pen in sorted(by_pen):
        layer = (page["pens"][pen].get("layer") or "") if pen < len(page.get("pens") or []) else ""
        # a pen drawn with a dash pattern is a linetype, never a letter or a tick: its short straight runs are runs
        # (Elm Creek S11's NMC bored under the road, 32.5 ft = 23 pt at 1"=100', two dashed lines dropped as letters)
        dashed = pen < len(page.get("pens") or []) and bool((page["pens"][pen].get("dash") or "").strip())
        out.extend(_pen_graphs(segs, by_pen[pen], pen, words, words_grid, min(min_pt, DASHED_MIN_PT) if dashed else min_pt,
                               page.get("seg_symbol") or {}, layer))
    if region:
        rx0, ry0, rx1, ry1 = region[0] * W, region[1] * H, region[2] * W, region[3] * H
        out = [n_ for n_ in out if n_["bbox"][0] <= rx1 and n_["bbox"][2] >= rx0 and n_["bbox"][1] <= ry1 and n_["bbox"][3] >= ry0]
    out.sort(key=lambda n_: (-round(n_["length_pt"], 3), n_["pen"], n_["bbox"]))
    for i, n_ in enumerate(out, 1):
        n_["id"] = i
    _attach_labels(page, out)
    for n_ in out:
        _describe(page, n_)
        n_["ft_per_pt"] = ft_per_pt
        why = not_trade(n_, page) or (_tag_box(n_, words) or _symbol(n_) if underlay(page) else None)
        if why:
            # the plan under the trade, or the title block / border / schedules beside it: never a system's run
            n_["not_trade"] = why
            if n_.get("system") and n_.get("system_source") != "layer name":
                n_["system"], n_["system_source"] = None, None
    _annotation_shapes(page, out)
    _leaders_to_pipe_ends(page, out)
    _same_linetype(out)
    _air_from_devices(page, out)
    # the sheet's own legend, and any the caller read off the set's legend sheet
    _from_legend(out, list(legend or ()) + legend_entries(page, out))
    return {"networks": out, "pens": page["pens"], "W": W, "H": H}


# a legend's written name for a system, most specific first ('DOMESTIC HOT WATER RECIRC' before 'HOT WATER')
LEGEND_NAMES = [
    (r"CHILLED WATER SUPPLY", "CHWS"), (r"CHILLED WATER RETURN", "CHWR"),
    (r"CONDENSER WATER SUPPLY", "CWS"), (r"CONDENSER WATER RETURN", "CWR"),
    (r"(?:HEATING )?HOT WATER SUPPLY", "HWS"), (r"HOT WATER (?:RECIRC|RETURN|CIRC)", "HWR"),
    (r"TEMPER(?:ED|ATURE)? WATER", "TW"), (r"HOT WATER", "HW"), (r"COLD WATER", "CW"),
    (r"DEIONIZED", "DI"), (r"REVERSE OSMOSIS", "RO"), (r"SANITARY|SOIL|WASTE|SEWER", "SAN"), (r"\bVENT\b", "V"),
    (r"STORM|ROOF DRAIN|RAIN LEADER", "ST"), (r"NATURAL GAS|\bGAS\b", "G"), (r"COMPRESSED AIR", "CA"),
    (r"FIRE PROTECTION|SPRINKLER", "FP"), (r"CONDENSATE", "CD"), (r"REFRIGERANT SUCTION", "RS"),
    (r"REFRIGERANT LIQUID", "RL"), (r"\bWATER\b", "W"),
]
LEGEND_TEXT_PT = 40.0      # a legend's name starts within this right of its sample line
LEGEND_WORD_GAP_PT = 15.0  # ...and its words follow one another closer than this


_MARK_TAG = re.compile(r"[A-Z]{1,5}(?:\s+|-)\d{1,2}[A-Z]?")


def _mark_tag(text: str) -> bool:
    """'HWC 1', 'HWC-1', 'MV 1': a letter code and a bare number, a scheduled mark (fixture / equipment), not a system
    word. A size ('2" V') or a name ('HWR - HOT WATER RETURN') is not one."""
    return bool(_MARK_TAG.fullmatch(str(text or "").strip().upper()))


def _legend_name(text: str) -> str | None:
    t = text.upper()
    if _mark_tag(t):
        return None                        # a fixture mark beside a short line ('HWC 1'), not a legend entry
    head = re.split(r"[\s\-–—=:]+", t.strip())[0] if t.strip() else ""
    if head in SYSTEMS and head not in AMBIGUOUS:
        return head                        # 'HWR - HOT WATER RETURN'
    if re.search(r"\b(?:VALVE|SYMBOL|DIMENSION|PROPERTY|MATCH|GRID|ELECTRIC|EXISTING TO BE)\b", t):
        return None
    for pat, code in LEGEND_NAMES:
        if re.search(pat, t):
            return code
    return None


def legend_entries(page: dict, nets: list[dict]) -> list[dict]:
    """A legend's linetype samples: a short straight dashed line with a system's name written just right of it
    (Troope ME-100: '—— - ——  DOMESTIC COLD WATER'). Each: the sample's dash pattern (short dashes, dots per long
    dash), the system, its text, and whether a word is written inside the sample (a lettered linetype, 'SAN'
    '—DI—': the plan line carries its letters, so its pattern alone does not name it)."""
    words = page["words"]
    grid = _grid([((w[0] + w[2]) / 2, (w[1] + w[3]) / 2) for w in words], 24.0)
    out = []
    for n_ in nets:
        x0, y0, x1, y1 = n_["bbox"]
        pat = n_.get("pattern")
        if not pat or y1 - y0 > 3.0 or not 15.0 <= x1 - x0 <= 200.0:
            continue
        cy = (y0 + y1) / 2
        row = sorted((words[i] for i in _near(grid, 24.0, x1 + LEGEND_TEXT_PT / 2, cy, LEGEND_TEXT_PT / 2 + 300)
                      if abs((words[i][1] + words[i][3]) / 2 - cy) <= 4.0 and words[i][0] >= x1 - 1), key=lambda w: w[0])
        if not row or row[0][0] - x1 > LEGEND_TEXT_PT:
            continue
        phrase = [row[0]]
        for w in row[1:]:
            if w[0] - phrase[-1][2] > LEGEND_WORD_GAP_PT:
                break
            phrase.append(w)
        text = " ".join(w[4] for w in phrase)
        system = _legend_name(text)
        if not system:
            continue
        marked = any(x0 - 1 <= (w[0] + w[2]) / 2 <= x1 + 1 and abs((w[1] + w[3]) / 2 - cy) <= 4.0
                     for w in (words[i] for i in _near(grid, 24.0, (x0 + x1) / 2, cy, (x1 - x0) / 2 + 6)))
        out.append({"pattern": [pat[0], pat[1]], "system": system, "text": text, "marked": marked,
                    "bbox": [round(v, 1) for v in n_["bbox"]]})
    return out


def _from_legend(nets: list[dict], legend: list[dict]) -> None:
    """An unnamed dashed network whose dash pattern matches exactly one system among the legend's unlettered samples
    takes that system (the weakest source: only when no label, tag or layer names it)."""
    by_pat = defaultdict(set)
    for e in legend or ():
        if not e.get("marked"):
            by_pat[tuple(e["pattern"])].add(e["system"])
    if not by_pat:
        return
    own = {tuple(e["bbox"]) for e in legend if "bbox" in e}
    for n_ in nets:
        pat = n_.get("pattern")
        if n_.get("system") or not pat or n_["linetype"] in ("solid", "unknown") or n_.get("not_trade"):
            continue
        if tuple(round(v, 1) for v in n_["bbox"]) in own:
            continue                          # the legend's own sample, on the legend's own sheet
        names = by_pat.get((pat[0], pat[1]))
        if names and len(names) == 1:
            n_["system"], n_["system_source"] = next(iter(names)), "sheet legend"


LEGEND_PAGES_MAX = 3       # a set's legend sheets read for linetype samples: the few naming the most systems


def _indexed_texts(pdf_path) -> "list[tuple[int, str]] | None":
    """(page index, printed text) of every page of an indexed plan set, from the plan index; None when the set is not
    indexed (or is no project's source file)."""
    import plan_index
    import store
    path = Path(pdf_path)
    if path.parent.name != "source" or not store.is_safe_id(path.parent.parent.name):
        return None
    record = store.get_project(path.parent.parent.name)
    if record is None:
        return None
    sha = next((f.get("sha256") for f in plan_index.plan_files(path.parent.parent, record) if f["name"] == path.name), "")
    try:
        pages = plan_index.pages_for(path.parent.parent, sha)
    except Exception as e:   # noqa: BLE001 - no Plan Indexer: the caller reads the sheets' own text layer (free)
        if type(e).__name__ != "PaidFeatureLocked":
            raise
        return None
    if not pages:
        return None
    return [(int(p["page"]) - 1, " ".join(str(line[0]) for line in p.get("lines") or [])) for p in pages]


def legend_pages(pdf_path) -> list[int]:
    """The pages of a set that carry a linetype legend: 'LEGEND' written on them and the most system names. Read from
    the plan index's text: reading every page of the PDF held PDFium's process lock for a minute or more on a large
    set, and every drawing render in the workspace waited behind it (live 2026-10-29)."""
    texts = _indexed_texts(pdf_path)
    if texts is None:
        doc = pdfdoc.open_pdf(str(pdf_path))
        try:
            texts = [(i, doc[i].get_text()) for i in range(len(doc))]
        finally:
            doc.close()
    ranked = []
    for i, t in texts:
        t = t.upper()
        if "LEGEND" not in t:
            continue
        hits = sum(1 for pat, _c in LEGEND_NAMES if re.search(pat, t))
        if hits >= 3:
            ranked.append((-hits, i))
    return [i for _h, i in sorted(ranked)[:LEGEND_PAGES_MAX]]


@functools.lru_cache(maxsize=8)
def _set_legend_cached(path_str: str, mtime_ns: int) -> tuple:
    out = []
    for i in legend_pages(path_str):
        try:
            page = _read_cached(path_str, i, mtime_ns)
            out.extend(legend_entries(page, networks(page)["networks"]))
        except Exception:
            continue                       # a legend sheet that will not read names nothing
    return tuple(out)


LAYER_PIECE_PT = 8.0        # on a run's own CAD layer, a straight piece this long is a stretch of the run


def _pen_graphs(segs, idx, pen, words, words_grid, min_pt, seg_symbol=None, layer=""):
    seg_symbol = seg_symbol or {}
    # a pen on a CAD layer naming a pipe system (C-SSWR-PIPE, C-WATR-PIPE): its straight pieces are that pipe, broken
    # at crossings and labels, joined across a label's gap with or without the label
    pipe_layer = bool(layer_system(layer)) and bool(re.search(r"PIPE|PIPING|\bSAN|SSWR|WATR|STRM|GAS|AIR", layer.upper()))
    ends, uf, node_of, at_node, tees, gaps, used, sig, line, pat = _pen_networks(segs, idx, words, words_grid,
                                                                                   pipe_layer)
    comp = defaultdict(list)
    for i in range(len(idx)):
        comp[uf.find(2 * i)].append(i)
    tee_on = defaultdict(list)                    # body piece -> [(t, end)]
    for e, i, t in tees:
        tee_on[i].append((t, e))
    tee_ends = {e for e, _i, _t in tees}
    comp_gaps = defaultdict(list)
    for e, f, gap, kind in gaps:
        comp_gaps[uf.find(e)].append((e, f, gap, kind))
    def comp_length(root, local):
        L = sum(math.hypot(segs[idx[i]][2] - segs[idx[i]][0], segs[idx[i]][3] - segs[idx[i]][1])
                for i in local if idx[i] not in seg_symbol)
        return L + sum(g for _e, _f, g, _k in comp_gaps.get(root, []))

    def comp_ends(local):
        """a piece's loose ends: segment ends no other segment of it shares"""
        cnt = defaultdict(int)
        pts = {}
        for i in local:
            for k_, xy in ((2 * i, segs[idx[i]][:2]), (2 * i + 1, segs[idx[i]][2:4])):
                key = node_of.find(k_)
                cnt[key] += 1
                pts[key] = xy
        return [pts[k_] for k_, c in cnt.items() if c == 1]

    def big(root, local):
        L = comp_length(root, local)
        if L < min_pt:
            return False
        xs = [v for i in local for v in (segs[idx[i]][0], segs[idx[i]][2])]
        ys = [v for i in local for v in (segs[idx[i]][1], segs[idx[i]][3])]
        return max(max(xs) - min(xs), max(ys) - min(ys)) >= min_pt * 0.8

    kept = {root for root, local in comp.items() if big(root, local)}
    if layer and kept and sum(comp_length(r, comp[r]) for r in kept) >= 3 * min_pt:
        # a pen on a CAD layer that draws long runs elsewhere (a pipe layer): a short straight piece of it is a stretch
        # of a run split off at a crossing or a label (Bryan SP25-027's water service by the building, 20 pt)
        for root, local in comp.items():
            if root in kept or any(idx[i] in seg_symbol for i in local):
                continue
            L = comp_length(root, local)
            if L < LAYER_PIECE_PT:
                continue
            xs = [v for i in local for v in (segs[idx[i]][0], segs[idx[i]][2])]
            ys = [v for i in local for v in (segs[idx[i]][1], segs[idx[i]][3])]
            if math.hypot(max(xs) - min(xs), max(ys) - min(ys)) >= 0.9 * L:
                kept.add(root)
    # a short piece joining two runs of the same pen (a conductor's arc between two receptacles, drawn as its own
    # stroke ending on each device's outline) is part of the circuit, not a letter or a tick: kept when BOTH its
    # ends lie within CONNECTOR_PT of loose ends of kept pieces (USDA E101: L1HL-21's arc, two agent reports)
    kept_ends = [xy for root in kept for xy in comp_ends(comp[root])]
    ke_grid = _grid(kept_ends, 24.0) if kept_ends else None
    for root, local in comp.items():
        if root in kept or len(local) < 3 or ke_grid is None or comp_length(root, local) < 6.0:
            continue
        # the piece's two far ends (an arc of strokes shorter than the end-snap merges its own vertices)
        pts_ = [segs[idx[i]][:2] for i in local] + [segs[idx[i]][2:4] for i in local]
        # (the farthest pair lies on the points' hull: every pair of all points was O(n^2), 17 minutes on Newark's
        # fence sheet)
        hull = _hull(pts_)
        ends_ = max(((a, b) for a in hull for b in hull), key=lambda ab: math.hypot(ab[0][0] - ab[1][0],
                                                                                   ab[0][1] - ab[1][1]))
        if all(any(math.hypot(kept_ends[j][0] - x, kept_ends[j][1] - y) <= CONNECTOR_PT
                                       for j in _near(ke_grid, 24.0, x, y, CONNECTOR_PT)) for x, y in ends_):
            kept.add(root)
    nets = []
    for root, local in comp.items():
        if root not in kept:
            continue
        devices = {seg_symbol[idx[i]] for i in local if idx[i] in seg_symbol}
        length = comp_length(root, local)
        gl = comp_gaps.get(root, [])
        xs = [v for i in local for v in (segs[idx[i]][0], segs[idx[i]][2])]
        ys = [v for i in local for v in (segs[idx[i]][1], segs[idx[i]][3])]
        bbox = (min(xs), min(ys), max(xs), max(ys))
        # graph: nodes are snapped end clusters (and tee points split into a body), edges are pieces and gaps
        nodes, nid = [], {}

        def node(key, xy):
            if key not in nid:
                nid[key] = len(nodes)
                nodes.append(xy)
            return nid[key]

        edges = []
        for i in local:
            s = idx[i]
            x0, y0, x1, y1 = segs[s][:4]
            a = node(("n", node_of.find(2 * i)), (x0, y0))
            b = node(("n", node_of.find(2 * i + 1)), (x1, y1))
            cuts = sorted(tee_on.get(i, ()))
            prev, pt_prev = a, 0.0
            kind = "sym" if s in seg_symbol else "seg"
            L = math.hypot(x1 - x0, y1 - y0) if kind == "seg" else 0.0   # a device joins its runs, adds no length
            ref = (kind, seg_symbol[s]) if kind == "sym" else (kind, s)     # a device edge names its device
            for t, e in cuts:
                m = node(("n", node_of.find(e)), ends[e])
                edges.append((prev, m, (t - pt_prev) * L, ref))
                prev, pt_prev = m, t
            edges.append((prev, b, (1.0 - pt_prev) * L, ref))
        for e, f, gap, kind in gl:
            edges.append((node(("n", node_of.find(e)), ends[e]), node(("n", node_of.find(f)), ends[f]), gap, ("gap", kind)))
        # two ends a hair apart are one node: the hair is still run (a fence's line stopping at each post circle and
        # going on past it, 0.8 pt a post: Lambda C101 lost 2 ft in 108). A piece spans at least its nodes' distance.
        for k, (a, b, L, r) in enumerate(edges):
            if r[0] == "seg" and a != b:
                d = math.hypot(nodes[b][0] - nodes[a][0], nodes[b][1] - nodes[a][1])
                if d > L:
                    edges[k] = (a, b, d, r)
        dev_centre = set()
        degree = defaultdict(int)
        on_device = set()
        for a, b, _L, r in edges:
            if a != b:
                degree[a] += 1
                degree[b] += 1
            if r[0] == "sym":
                on_device.update((a, b))
        # a short stub hanging off a device (a receptacle's slot lines, a valve's handle) is the device's own detail:
        # not length, not a loose end
        inc_e = defaultdict(list)
        for k, (a, b, _L, _r) in enumerate(edges):
            if a != b:
                inc_e[a].append(k)
                inc_e[b].append(k)
        detail, marker, tick_nodes = set(), set(), set()
        heads = []                                 # each arrowhead's nodes: its tip is a stop (a home run's arrow)
        # a filled arrowhead or end marker drawn as a fan of short strokes meeting at one point (USDA E-101's
        # home-run arrows: ten 9 pt strokes) is a symbol at the run's end, not length
        for v in range(len(nodes)):
            short = [k for k in inc_e[v] if edges[k][3][0] == "seg" and edges[k][2] <= FAN_PT]
            if len(short) < 4:                     # a tee on a dashed run meets three dashes; a fan meets more
                continue
            linked = short + [k for k in inc_e[v] if edges[k][3][0] == "sym"]   # the head's own outline joins it too
            cl = {v} | {edges[k][0] if edges[k][1] == v else edges[k][1] for k in linked}
            xs, ys = [nodes[u][0] for u in cl], [nodes[u][1] for u in cl]
            if max(xs) - min(xs) > SYMBOL_PT / 1.5 or max(ys) - min(ys) > SYMBOL_PT / 1.5:
                continue
            inner = [k for k, (a, b, _L, r) in enumerate(edges) if a in cl and b in cl and r[0] == "seg"]
            if len(inner) >= 3:
                detail.update(inner)
                marker.update(cl)
                heads.append(cl)
        # the same stroke twice between the same two points (out and back, or two drawings of it) is one stroke
        seen_pair = {}
        for k, (a, b, L, r) in enumerate(edges):
            if r[0] != "seg" or a == b:
                continue
            key_ = (min(a, b), max(a, b))
            j = seen_pair.get(key_)
            if j is not None and abs(edges[j][2] - L) <= 0.05 * max(L, 1.0):
                detail.add(k)
            else:
                seen_pair[key_] = k
        # an open arrowhead drawn as a small triangle (USDA E-101's L1HL-27): three short strokes closing on
        # themselves are a marker, not length
        nbr = defaultdict(dict)
        for k, (a, b, L, r) in enumerate(edges):
            if r[0] == "seg" and L <= FAN_PT and a != b and k not in detail:
                nbr[a][b] = k
                nbr[b][a] = k
        for v in list(nbr):
            for a in list(nbr[v]):
                for b in list(nbr[v]):
                    if a < b and b in nbr[a]:
                        tri = {nbr[v][a], nbr[v][b], nbr[a][b]}
                        if not tri & detail and not _in_lines(tri, edges, nodes, inc_e):
                            detail.update(tri)
                            marker.update((v, a, b))
                            heads.append({v, a, b})
        for v in range(len(nodes)):
            if degree[v] != 1 or v in on_device:
                continue
            chain, cur, prev_k, run = [], v, None, 0.0
            bent, last_dir = False, None
            while True:
                ks = [k for k in inc_e[cur] if k != prev_k]
                if len(ks) != 1:
                    break
                k = ks[0]
                a, b = edges[k][0], edges[k][1]
                nxt = b if a == cur else a
                dx, dy = nodes[nxt][0] - nodes[cur][0], nodes[nxt][1] - nodes[cur][1]
                Lk = math.hypot(dx, dy)
                if Lk > 0:
                    d_ = (dx / Lk, dy / Lk)
                    if last_dir is not None and d_[0] * last_dir[0] + d_[1] * last_dir[1] < 0.87:
                        bent = True                # round a corner: a stripe's last leg, never a tick
                    last_dir = d_
                run += edges[k][2]
                chain.append(k)
                cur = nxt
                prev_k = k
                if run > SYMBOL_PT or cur in on_device or degree[cur] != 2:
                    break
            if run <= SYMBOL_PT and cur in on_device:
                detail.update(chain)
            elif run <= TICK_PT and degree[cur] >= 3 and not bent:
                detail.update(chain)               # a tick mark across the run (conductor count, a hanger, a break)
                tick_nodes.add(cur)                # still a place on the run: a measured run can stop there
        # a tag's leader drawn in the run's own pen (ITD P5's 1 1/4"ø leader, Sparty M400's X-SD tag): a stroke or two
        # from a tee on the run to a loose end at the tag's text is the tag's, never length, a tee or a loose end
        for v in range(len(nodes)):
            if degree[v] != 1 or v in on_device or v in marker:
                continue
            x, y = nodes[v]
            at_text = [w for w in (words[i] for i in _near(words_grid, 24.0, x, y, LEADER_TEXT_PT + 24.0))
                       if w[0] - LEADER_TEXT_PT <= x <= w[2] + LEADER_TEXT_PT and w[1] - LEADER_TEXT_PT <= y <= w[3] + LEADER_TEXT_PT]
            if not at_text or any(re.search(r"\b(UP|DN|DOWN|RISER|DROP|RISE)\b", w[4].upper()) for w in at_text):
                continue                           # a riser stub ends at its UP/DN tag: pipe, not a leader
            chain, cur, prev_k, run, turns_ = [], v, None, 0.0, 0
            last_dir = None
            while True:
                ks = [k for k in inc_e[cur] if k != prev_k and k not in detail]
                if len(ks) != 1:
                    break
                k = ks[0]
                a, b = edges[k][0], edges[k][1]
                nxt = b if a == cur else a
                dx, dy = nodes[nxt][0] - nodes[cur][0], nodes[nxt][1] - nodes[cur][1]
                Lk = math.hypot(dx, dy)
                if Lk > 0:
                    d_ = (dx / Lk, dy / Lk)
                    if last_dir is not None and d_[0] * last_dir[0] + d_[1] * last_dir[1] < 0.98:
                        turns_ += 1
                    last_dir = d_
                run += edges[k][2]
                chain.append(k)
                cur, prev_k = nxt, k
                if run > LEADER_MAX_PT or turns_ > 2 or degree[cur] != 2:
                    break
            if chain and run <= LEADER_MAX_PT and turns_ <= 2 and degree[cur] == 3 and cur not in on_device:
                # a branch off a run that carries straight on through the tee, met at an angle: a leader, never the
                # run's own end piece (ITD P5: the 1 1/4" branch's dead end lies beside its tag too)
                def away(k_, at):
                    u_, w_ = edges[k_][0], edges[k_][1]
                    o_ = w_ if u_ == at else u_
                    ddx, ddy = nodes[o_][0] - nodes[at][0], nodes[o_][1] - nodes[at][1]
                    n_ = math.hypot(ddx, ddy) or 1.0
                    return ddx / n_, ddy / n_
                rest = [k_ for k_ in inc_e[cur] if k_ != chain[-1] and k_ not in detail]
                if len(rest) == 2:
                    r1, r2, lead = away(rest[0], cur), away(rest[1], cur), away(chain[-1], cur)
                    through = r1[0] * r2[0] + r1[1] * r2[1] < -0.95
                    angled = all(abs(lead[0] * r[0] + lead[1] * r[1]) < 0.9 for r in (r1, r2))
                    if through and angled:
                        detail.update(chain)
        if detail:
            length -= sum(edges[k][2] for k in detail)
            for k in detail:
                for x in edges[k][:2]:
                    degree[x] -= 1
        loose = [nodes[v] for v in range(len(nodes)) if degree[v] == 1 and v not in on_device and v not in marker]
        tees_n = sum(1 for v in range(len(nodes)) if degree[v] >= 3 and v not in on_device)
        # elbows: degree-2 nodes where the run turns more than 30 degrees, arc chords merged within 6 pt
        inc = defaultdict(list)
        for a, b, _L, _r in edges:
            if a != b:
                inc[a].append(b)
                inc[b].append(a)
        turns, turn_nodes = [], set()
        for v, nb in inc.items():
            if len(nb) != 2 or v in on_device:
                continue
            (ax, ay), (bx, by), (cx, cy) = nodes[nb[0]], nodes[v], nodes[nb[1]]
            u = (ax - bx, ay - by)
            w = (cx - bx, cy - by)
            lu, lw = math.hypot(*u), math.hypot(*w)
            if lu == 0 or lw == 0:
                continue
            if (u[0] * w[0] + u[1] * w[1]) / (lu * lw) > -math.cos(math.radians(30)):
                turns.append(nodes[v])
                turn_nodes.add(v)
        sigs = defaultdict(float)
        for i in local:
            x0, y0, x1, y1 = segs[idx[i]][:4]
            sigs[sig[line.find(2 * i)]] += math.hypot(x1 - x0, y1 - y0)
        linetype = max((k for k in sigs if k != "unknown"), key=sigs.get, default="unknown")
        pats = defaultdict(float)
        for i in local:
            pt = pat.get(line.find(2 * i))
            if pt:
                x0, y0, x1, y1 = segs[idx[i]][:4]
                pats[pt] += math.hypot(x1 - x0, y1 - y0)
        pattern = max(pats, key=pats.get) if pats else None
        stops = sorted(v for v in range(len(nodes)) if v not in dev_centre
                       and (degree[v] != 2 or v in on_device or v in turn_nodes or v in tick_nodes))
        # where a bridged gap opens: a stripe's end at the hatched strip it is drawn across, a stall row's end at
        # the aisle - a run can stop there. A dashed line's own dash gaps are not places: only a gap in a solid
        # line, or one twice the line's usual gap, is.
        gap_k = [k for k, e_ in enumerate(edges) if e_[3][0] == "gap" and e_[3][1] not in ("close", "corner")
                 and e_[2] >= GAP_STOP_PT]
        gap_nodes = set()
        if gap_k:
            gl_sorted = sorted(edges[k][2] for k in gap_k)
            usual = gl_sorted[len(gl_sorted) // 2]
            dashed_ = linetype.startswith("dash")
            for k in gap_k:
                if linetype == "solid" or (not dashed_ and len(gap_k) <= 6) or (len(gap_k) >= 3 and edges[k][2] > 2 * usual):
                    gap_nodes.update(edges[k][:2])
            stops = sorted(set(stops) | {v for v in gap_nodes if v not in dev_centre})
        elbows = []
        for p in sorted(turns):
            if not any(math.hypot(p[0] - q[0], p[1] - q[1]) < 6.0 for q in elbows):
                elbows.append(p)
        # a riser or drop drawn as a circle on the run (OCHC M-102's CHWS/R drops, Expand Sterile's tee circle): the run
        # passes straight through it, never round its arc; a chord between the two tees the arc joins
        chords = []
        for u in range(len(nodes)):
            if len(inc_e[u]) < 3:
                continue
            for k0 in inc_e[u]:
                chain_len, cur, prev_k, steps_ = 0.0, u, None, 0
                k = k0
                while True:
                    a_, b_ = edges[k][0], edges[k][1]
                    nxt = b_ if a_ == cur else a_
                    if edges[k][3][0] != "seg" or edges[k][2] > 4.0:
                        nxt = None
                        break
                    chain_len += edges[k][2]
                    steps_ += 1
                    cur = nxt
                    if len(inc_e[cur]) != 2 or steps_ > 40:
                        break
                    k = inc_e[cur][0] if inc_e[cur][1] == k else inc_e[cur][1]
                if nxt is None or cur == u or len(inc_e[cur]) < 3 or steps_ < 4 or cur < u:
                    continue
                d = math.hypot(nodes[cur][0] - nodes[u][0], nodes[cur][1] - nodes[u][1])
                if 1.0 <= d <= SYMBOL_PT and 1.35 <= chain_len / d <= 1.8:
                    chords.append((u, cur))
        arrow_nodes, arrow_links = [], []
        for cl in heads:
            # the tip is the head's point farthest from where the line comes in (its base)
            base_ = [u for u in cl if any(k not in detail and edges[k][3][0] == "seg"
                                          and not (edges[k][0] in cl and edges[k][1] in cl) for k in inc_e[u])]
            if not base_:
                continue
            bx, by = nodes[base_[0]]
            tip = max(cl, key=lambda u: math.hypot(nodes[u][0] - bx, nodes[u][1] - by))
            if any(k not in detail and edges[k][3][0] == "seg" for k in inc_e[tip]):
                continue                           # a line runs on through it: a fitting's outline, not a head
            # an arrow points on along its shaft: a fitting's glyph at a pipe's turn (an elbow drawn as a small
            # triangle, Suwannee P1.0) has its far point off to the side
            ks = [k for k in inc_e[base_[0]] if k not in detail and edges[k][3][0] == "seg"
                  and not (edges[k][0] in cl and edges[k][1] in cl)]
            if ks:
                k = ks[0]
                o_ = edges[k][1] if edges[k][0] == base_[0] else edges[k][0]
                sx, sy = bx - nodes[o_][0], by - nodes[o_][1]
                tx_, ty_ = nodes[tip][0] - bx, nodes[tip][1] - by
                n1, n2 = math.hypot(sx, sy), math.hypot(tx_, ty_)
                if n1 and n2 and (sx * tx_ + sy * ty_) / (n1 * n2) < math.cos(math.radians(35)):
                    continue
            if math.hypot(nodes[tip][0] - bx, nodes[tip][1] - by) >= 2.0 and tip not in arrow_nodes:
                arrow_nodes.append(tip)
                # the shaft's last point: a walk to the tip runs straight on from it, never round the head's outline
                shaft = [u for u in base_ if u != tip]
                if shaft:
                    tx, ty = nodes[tip]
                    u = min(shaft, key=lambda u: math.hypot(nodes[u][0] - tx, nodes[u][1] - ty))
                    if math.hypot(nodes[u][0] - tx, nodes[u][1] - ty) <= SYMBOL_PT:
                        arrow_links.append((u, tip))
        nets.append({"pen": pen, "linetype": linetype, "pattern": pattern, "segs": [idx[i] for i in local if idx[i] not in seg_symbol],
                     "symbol_segs": [idx[i] for i in local if idx[i] in seg_symbol], "devices": len(devices),
                     "gaps": [(ends[e], ends[f], g, k) for e, f, g, k in gl], "length_pt": length, "bbox": bbox,
                     "nodes": nodes, "edges": edges, "stops": stops, "loose_ends": loose, "loose_count": len(loose),
                     "detail_edges": sorted(detail),
                     "tee_nodes": [v for v in range(len(nodes)) if degree[v] >= 3 and v not in on_device],
                     "turn_nodes": sorted(turn_nodes), "gap_nodes": sorted(gap_nodes), "arrow_nodes": arrow_nodes, "arrow_links": arrow_links, "chords": sorted(set(chords)), "loose_nodes": [v for v in range(len(nodes)) if degree[v] == 1 and v not in on_device and v not in marker],
                     "fittings": {"tees": tees_n, "elbows": len(elbows)}})
    return nets


BAND_CORNER_JOIN = True     # a band leg ending on the other leg's centreline joins it there
ON_INK_PT = 0.5             # a point this close to the network's ink was named on it (Berkeley P101's CW riser)
WIDE_SNAP_PT = 12.0         # no route from the nearest ink: any ink this near the point may be meant instead


def path(net: dict, a, b, slack: float = SNAP_SLACK_PT, exact=False) -> dict | None:
    """The shortest way along ``net`` between the network points nearest ``a`` and ``b`` (page points): what
    "network 3 from the riser to the water heater" measures. The two points only pick WHERE on the network; the
    length is the drawn run's, so a point a few points off still measures the same run. When the ink nearest a
    point is a detached piece (an arrowhead drawn apart from its line), the walk starts from the nearest ink that
    connects instead."""
    got = _path_once(net, a, b, slack, exact) or _path_once(net, a, b, slack, exact, wide=True)
    if got:
        # an end named at a line's free end reaches it - unless that walk is a detour, not the same run's ends
        near = _path_once(net, a, b, slack, exact, nearest_stop=True)
        if near and got["length_pt"] < near["length_pt"] <= got["length_pt"] + 2 * STOP_SNAP_PT:
            got = near
        # a point named on the line's ink means that point, never a turn or tee a few points beside it that the
        # shorter walk prefers (Berkeley P101's CW: 6.7 pt short at its riser) - unless that walk is a detour
        exact_ = _path_once(net, a, b, slack, exact, on_ink=True)
        if exact_ and got["length_pt"] < exact_["length_pt"] <= got["length_pt"] + 2 * STOP_SNAP_PT:
            # ...walked straight on to the point (its extra is the step from the old end to it), never round a
            # fitting's glyph onto the main beside it (Set E P1.00's 2" W: the tee completion carries that one)
            reach = sum(math.dist(e_, q_) for e_, q_ in ((got["steps"][0][1], a), (got["steps"][-1][2], b)))
            if exact_["length_pt"] - got["length_pt"] <= 1.15 * reach + 0.5:
                got = exact_
    nodes = net["nodes"]
    on = [min(((math.hypot(nodes[v][0] - q[0], nodes[v][1] - q[1]), v) for v in net.get("stops", ())),
              default=(math.inf, None)) for q in (a, b)]
    if got and any(d <= NAMED_AT_PT for d, _v in on):
        # a point named ON a stop (read off list_system_stops: its coordinates are rounded, a fraction of a point
        # off) is that stop, never one the walk finds a little shorter beside it (Set E P1.01's HB-1 bibb: its
        # device stop named, a turn 0.8 ft on taken). Only when the walk from it is no detour (Indian Trail: a
        # stop on a detached piece walked round the block)
        at = _path_once(net, a, b, slack, exact, named_at=tuple(v if d <= NAMED_AT_PT else None for d, v in on))
        if at and at["length_pt"] <= 1.2 * got["length_pt"] + 2.0:
            return at
    return got


NAMED_AT_PT = 0.2             # a point this close to a stop was read off it (4-decimal page fractions: <0.2 pt)


def _path_once(net: dict, a, b, slack: float, exact, wide: bool = False, named_at=(None, None),
               nearest_stop: bool = False, on_ink: bool = False) -> dict | None:
    import heapq
    nodes, edges = net["nodes"], net["edges"]
    if not nodes:
        return None
    as_real = {}                                 # a straight shaft-to-tip link -> one of the head's own strokes
    tips = set()
    if net.get("arrow_links"):
        edges = list(edges)
        for u, t in net["arrow_links"]:
            if min(math.hypot(nodes[t][0] - q[0], nodes[t][1] - q[1]) for q in (a, b)) > 1.0:
                continue                         # only a tip named as an end changes the walk
            real = [k for k, e in enumerate(net["edges"]) if t in e[:2] and e[3][0] == "seg"]
            if real:
                as_real[len(edges)] = real[0]
                tips.add(t)
                edges.append((u, t, math.hypot(nodes[t][0] - nodes[u][0], nodes[t][1] - nodes[u][1]), ("arrow",)))

    for u, v in net.get("chords", ()):
        real = next((k for k, e in enumerate(net["edges"]) if u in e[:2] and e[3][0] == "seg"), None)
        if real is not None:
            if not isinstance(edges, list) or edges is net["edges"]:
                edges = list(edges)
            as_real[len(edges)] = real
            edges.append((u, v, math.hypot(nodes[v][0] - nodes[u][0], nodes[v][1] - nodes[u][1]), ("chord",)))

    inc = defaultdict(list)
    for k, (u, v, _L, _r) in enumerate(edges):
        if (u in tips or v in tips) and _r[0] != "arrow":
            continue                             # the head's strokes never carry the walk to its tip
        inc[u].append((k, 0.0))
        inc[v].append((k, 1.0))

    ex_a, ex_b = exact if isinstance(exact, tuple) else (bool(exact), bool(exact))
    arrows = set(net.get("arrow_nodes", ()))

    def candidates(p, exact):
        """Where on the network ``p`` may mean: the stop within STOP_SNAP_PT ("from the tee", never a hair past it),
        and every edge within SNAP_SLACK_PT of the nearest one, so a line drawn twice a hair apart, the two faces of
        a rail or a symbol beside the run cannot send the walk out along one and back along the other: the walk
        takes whichever pair of candidates the drawn path joins shortest. -> [(d, edge, t)]"""
        near = []
        for k, (u, v, _L, _r) in enumerate(edges):
            d, t = _dist_point_seg(p[0], p[1], *nodes[u], *nodes[v])
            near.append((d, k, t))
        if not near:
            return []
        dmin = min(c[0] for c in near)
        out = [c for c in near if c[0] <= dmin + (max(slack, WIDE_SNAP_PT) if wide else slack)]
        stops = [] if exact else sorted(
            (math.hypot(nodes[v][0] - p[0], nodes[v][1] - p[1]), v) for v in net.get("stops", ())
            if inc[v] and math.hypot(nodes[v][0] - p[0], nodes[v][1] - p[1]) <= STOP_SNAP_PT)
        tip = min(((math.hypot(nodes[v][0] - p[0], nodes[v][1] - p[1]), v) for v in arrows if inc[v]), default=None)
        if tip and tip[0] <= 1.0:
            # an arrow's tip named (read off list_system_stops) is that tip, never the head's base the walk finds
            # shorter; a point merely near a head is not
            k, t = inc[tip[1]][0]
            return [(tip[0], k, t)]
        if stops and stops[0][0] <= dmin + slack:
            # the nearest stop stands for the ink around it ("from the tee", never a hair past it)
            out = [c for c in out if c[0] < stops[0][0] - slack]
        if nearest_stop and stops and len(inc[stops[0][1]]) == 1:
            # the nearest stop is the line's free end: that end, never a tee or turn just inside it that the shorter
            # walk prefers (Berkeley P101's CW at its end)
            k, t = inc[stops[0][1]][0]
            return [(stops[0][0], k, t)]
        for d, v in stops[:6]:
            if on_ink and dmin <= ON_INK_PT and d > dmin + slack:
                continue                         # a point named ON the line means that point, not a turn beside it
            k, t = inc[v][0]                     # every stop in reach: the end of a line past a symbol drawn on it
            out.append((d, k, t))
        out.sort()
        return out[:24 if wide else 12]

    ca, cb = candidates(a, ex_a), candidates(b, ex_b)
    # a point named at a riser circle's centre (list_system_stops offers it) is on the chord through it, however small
    # the circle: its two tees lie within a stop's reach and would otherwise win (OCHC M1.02's 2 1/2" CHWS/R)
    for k, (u, v, _L, r) in enumerate(edges):
        if r[0] != "chord":
            continue
        mx, my = (nodes[u][0] + nodes[v][0]) / 2, (nodes[u][1] + nodes[v][1]) / 2
        for which, q in enumerate((a, b)):
            if math.hypot(q[0] - mx, q[1] - my) <= 0.5:
                if which == 0:
                    ca = [(0.0, k, 0.5)]
                else:
                    cb = [(0.0, k, 0.5)]
    for which, v in enumerate(named_at):
        if v is not None and inc[v]:
            k, t = inc[v][0]
            d = math.hypot(nodes[v][0] - (a, b)[which][0], nodes[v][1] - (a, b)[which][1])
            if which == 0:
                ca = [(d, k, t)]
            else:
                cb = [(d, k, t)]
    if not ca or not cb:
        return None

    def at(k, t):
        u, v = edges[k][0], edges[k][1]
        return (nodes[u][0] + (nodes[v][0] - nodes[u][0]) * t, nodes[u][1] + (nodes[v][1] - nodes[u][1]) * t)

    best = None                                  # (length, kind, data)
    for da, ka, ta in ca:                         # both ends on one edge
        for db, kb, tb in cb:
            if ka == kb:
                L = abs(tb - ta) * edges[ka][2]
                if best is None or L < best[0]:
                    best = (L, "same", (da, ka, ta, db, kb, tb))
    adj = defaultdict(list)
    for k, (u, v, L, _r) in enumerate(edges):
        if (u in tips or v in tips) and _r[0] != "arrow":
            continue
        adj[u].append((v, L, k))
        adj[v].append((u, L, k))
    dist, prev, origin = {}, {}, {}
    heap = []
    for ci, (da, ka, ta) in enumerate(ca):
        u, v, La, _ = edges[ka]
        for n_, d in ((u, ta * La), (v, (1 - ta) * La)):
            if d < dist.get(n_, math.inf):
                dist[n_], origin[n_] = d, ci
                heap.append((d, n_))
    heapq.heapify(heap)
    goal = {}
    for cj, (db, kb, tb) in enumerate(cb):
        u, v, Lb, _ = edges[kb]
        for n_, d in ((u, tb * Lb), (v, (1 - tb) * Lb)):
            if d < goal.get(n_, (math.inf,))[0]:
                goal[n_] = (d, cj)
    reach = None
    while heap:
        d, n_ = heapq.heappop(heap)
        if d > dist.get(n_, math.inf):
            continue
        if n_ in goal and (reach is None or d + goal[n_][0] < reach[0]):
            reach = (d + goal[n_][0], n_)
        if reach is not None and d > reach[0]:
            break
        for m, L, k in adj[n_]:
            nd = d + L
            if nd < dist.get(m, math.inf):
                dist[m] = nd
                prev[m] = (n_, k)
                origin[m] = origin[n_]
                heapq.heappush(heap, (nd, m))
    if reach is not None and (best is None or reach[0] < best[0]):
        best = (reach[0], "walk", reach[1])
    if best is None:
        return None
    if best[1] == "same":
        da, ka, ta, db, kb, tb = best[2]
        A, B = at(ka, ta), at(kb, tb)
        # a chord or an arrow link both ends lie on is named as the real stroke it stands for, as a walk's steps are
        return {"length_pt": best[0], "snap_pt": [round(da, 2), round(db, 2)], "edges": [as_real.get(ka, ka)],
                "steps": [(as_real.get(ka, ka), A, B, best[0])]}
    last = best[2]
    da, ka, ta = ca[origin[last]]
    db, kb, tb = cb[goal[last][1]]
    A, B = at(ka, ta), at(kb, tb)
    # the walk in order: A -> first node, node -> node, last node -> B
    seq, n_ = [last], last
    hops = []
    while n_ in prev:
        n_, k = prev[n_]
        seq.append(n_)
        hops.append(k)
    seq.reverse()
    hops.reverse()
    u0, v0, La, _ = edges[ka]
    first = seq[0]
    steps = [(ka, A, nodes[first], ta * La if first == u0 else (1 - ta) * La)]
    for (u, w), k in zip(zip(seq, seq[1:]), hops):
        steps.append((k, nodes[u], nodes[w], edges[k][2]))
    steps.append((kb, nodes[seq[-1]], B, goal[last][0]))
    steps = [(as_real.get(k, k), A_, B_, L_) for k, A_, B_, L_ in steps]
    return {"length_pt": best[0], "snap_pt": [round(da, 2), round(db, 2)],
            "edges": [as_real.get(k, k) for k in [ka] + hops + [kb]], "steps": steps}


def _stop_kind(net: dict, p) -> str:
    """what a measured end landed on: the network's end, a tee, a turn, a device, else bare ink"""
    nodes = net["nodes"]
    for u, v in net.get("chords", ()):
        if math.hypot((nodes[u][0] + nodes[v][0]) / 2 - p[0], (nodes[u][1] + nodes[v][1]) / 2 - p[1]) <= 0.5:
            return "circle centre (riser, drop or tee)"
    for v in range(len(nodes)):
        if abs(nodes[v][0] - p[0]) <= 0.5 and abs(nodes[v][1] - p[1]) <= 0.5:
            if v in net.get("arrow_nodes", ()):
                return "arrow tip"
            if v in net.get("loose_nodes", ()):
                return "end"
            if v in net.get("tee_nodes", ()):
                return "tee"
            if v in net.get("turn_nodes", ()):
                return "turn"
            if v in net.get("gap_nodes", ()):
                return "gap end"
            if v in net.get("stops", ()):
                return "device or fitting"
            return "ink"
    return "ink"


EXACT_MAX_FT = 2.0          # an exact end farther than this from its point is on other ink: refused
OFF_NAMED_FT = 1.5          # an end that landed farther than this from the point named for it says so


def _off_named(sn: dict, p: dict, W, H, ft_per_pt) -> None:
    """how far each snapped end landed from the point the model named for it: a band that stops short at a branch,
    a click that snapped onto another stop, never silent"""
    if not ft_per_pt:
        return
    for side in ("from", "to"):
        q = p.get(side)
        if q is None or not isinstance(sn.get(side), dict):
            continue
        at = sn[side]["at_norm"]
        d = math.hypot((at[0] - q[0]) * W, (at[1] - q[1]) * H) * ft_per_pt
        if d > OFF_NAMED_FT:
            sn[side]["off_named_ft"] = round(d, 1)


NEAR_LINE_FT = 15.0         # ... or this close further along the same straight line
NEAR_STOP_FT = 3.0          # an end on bare ink this close to the network's own end, tee or turn may have meant it


def _snap_info(net: dict, p, W, H, ft_per_pt) -> dict:
    """a measured end as the model is shown it: where it landed, on what, and, when on bare ink, the nearest real
    stop it may have meant (a click a little short of the pipe's end measures short with no other sign)"""
    kind = _stop_kind(net, p)
    out = {"at_norm": [round(p[0] / W, 4), round(p[1] / H, 4)], "on": kind}
    if kind != "ink" or not ft_per_pt:
        return out
    nodes, best = net["nodes"], None
    # the line the end landed on: a stop further along it (the pipe's real end a few feet on) counts up to
    # NEAR_LINE_FT; one off to the side only within NEAR_STOP_FT
    u = None
    on = min(((_dist_point_seg(p[0], p[1], *nodes[a], *nodes[b])[0], a, b) for a, b, _L, r in net["edges"]
              if r[0] == "seg"), default=None)
    if on is not None:
        (ax, ay), (bx, by) = nodes[on[1]], nodes[on[2]]
        L = math.hypot(bx - ax, by - ay)
        u = ((bx - ax) / L, (by - ay) / L) if L else None
    for group, name in ((net.get("loose_nodes", ()), "end"), (net.get("tee_nodes", ()), "tee"),
                        (net.get("turn_nodes", ()), "turn"), (net.get("gap_nodes", ()), "gap end")):
        for v in group:
            dx, dy = nodes[v][0] - p[0], nodes[v][1] - p[1]
            d = math.hypot(dx, dy) * ft_per_pt
            in_line = u is not None and abs(-dx * u[1] + dy * u[0]) <= 2.0
            if 0.05 < d <= (NEAR_LINE_FT if in_line else NEAR_STOP_FT) and (best is None or d < best[0]):
                best = (d, name, nodes[v])
    if best:
        out["stop_near"] = {"on": best[1], "ft": round(best[0], 2),
                            "at_norm": [round(best[2][0] / W, 4), round(best[2][1] / H, 4)]}
    return out


JOIN_FT = 1.0              # another network's end this close to a line of this one lands on it: a riser on a main


def _hairline_beside(o: dict, net: dict, pens) -> bool:
    """a hairline grey or a thin construction line ending on a heavier run (a wall's hatch, a dimension, a grid
    stroke): no run lands there"""
    if not pens:
        return False
    wo, wn = pens[o["pen"]]["width_pt"], pens[net["pen"]]["width_pt"]
    return wo <= 0.35 and wn > 0 and wo < 0.6 * wn


def junctions(net: dict, nets: list[dict], ft_per_pt: float | None, pens=None) -> list:
    """where other networks' loose ends land on ``net``'s lines away from its own nodes: a riser drawn as its own
    network ending on the main, a branch stopped short at a drop circle. -> [(point on net, other network id)]
    With ``pens``, a hairline ending on a heavier run is no junction (Navfac MP101's grey line on the 2" CHWR,
    Federal M4.1's dashed hairline on the HHWS)"""
    reach = max(3.0, (JOIN_FT / ft_per_pt) if ft_per_pt else 3.0)
    x0, y0, x1, y1 = net["bbox"]
    ends = [(q, o["id"]) for o in nets if o is not net and not o.get("annotation") and not _hairline_beside(o, net, pens)
            and o["bbox"][0] <= x1 + reach and o["bbox"][2] >= x0 - reach
            and o["bbox"][1] <= y1 + reach and o["bbox"][3] >= y0 - reach for q in o.get("loose_ends", ())
            if x0 - reach <= q[0] <= x1 + reach and y0 - reach <= q[1] <= y1 + reach]
    if not ends:
        return []
    nodes, out = net["nodes"], []
    for q, oid in ends:
        best = None
        for a, b, _L, r in net["edges"]:
            if r[0] != "seg":
                continue
            d, t = _dist_point_seg(q[0], q[1], *nodes[a], *nodes[b])
            if d <= reach and (best is None or d < best[0]):
                (ax, ay), (bx, by) = nodes[a], nodes[b]
                best = (d, (ax + (bx - ax) * t, ay + (by - ay) * t))
        if best is None:
            continue
        pt = best[1]
        if any(math.hypot(nodes[v][0] - pt[0], nodes[v][1] - pt[1]) <= 2.0 for v in net.get("stops", ())):
            continue                               # already a tee, end or turn of this network
        if not any(math.hypot(pt[0] - o_[0][0], pt[1] - o_[0][1]) <= 2.0 for o_ in out):
            out.append((pt, oid))
    return out


def _junction_info(sn: dict, js: list, got: dict, W, H, ft_per_pt) -> None:
    """an end on a junction says which network lands there; an end on bare ink near one is told of it"""
    if not js or not ft_per_pt:
        return
    for side, pt in (("from", got["steps"][0][1]), ("to", got["steps"][-1][2])):
        info = sn.get(side)
        if not isinstance(info, dict):
            continue
        d, (jp, oid) = min(((math.hypot(j[0][0] - pt[0], j[0][1] - pt[1]), j) for j in js), key=lambda x: x[0])
        if d <= 0.5:
            info["on"] = f"junction: network {oid} lands here"
            info.pop("stop_near", None)
        elif info.get("on") == "ink" and d * ft_per_pt <= NEAR_STOP_FT * 2 and (
                "stop_near" not in info or d * ft_per_pt < info["stop_near"]["ft"]):
            info["stop_near"] = {"on": f"junction with network {oid}", "ft": round(d * ft_per_pt, 2),
                                 "at_norm": [round(jp[0] / W, 4), round(jp[1] / H, 4)]}


CHAIN_GAP_FT = 4.0         # pieces of one run in several networks: ends this close are joined
CHAIN_AHEAD_FT, CHAIN_AHEAD_DEG = 30.0, 12.0   # ends facing each other straight across a label break, this far


def chain_networks(parts: list[dict], ft_per_pt: float) -> dict:
    """Several networks as one walkable network: their graphs side by side, each loose end joined to the nearest
    loose end of ANOTHER of them within CHAIN_GAP_FT (a dashed line broken at its labels, a jog, a linetype
    change, a fitting drawn in another pen)."""
    nodes, edges, stops, loose = [], [], [], []
    arrows, links = [], []
    nb = {}
    for n_ in parts:
        base = len(nodes)
        nodes.extend(n_["nodes"])
        detail = set(n_.get("detail_edges", ()))
        deg = defaultdict(int)
        on_detail = set()
        for k, (u, v, L, r) in enumerate(n_["edges"]):
            # a symbol's or tick's strokes stay walkable (an end named on an arrowhead's tip, as on one network)
            # but never make a line's end for joining
            edges.append((u + base, v + base, L, r))
            if k in detail:
                on_detail.update((u, v))
            else:
                if r[0] == "seg" and u != v:
                    deg[u] += 1
                    deg[v] += 1
                    nb[u + base], nb[v + base] = v + base, u + base
        stops.extend(v + base for v in n_.get("stops", ()))
        arrows.extend(v + base for v in n_.get("arrow_nodes", ()))
        links.extend((u + base, t + base) for u, t in n_.get("arrow_links", ()))
        # a piece's ends: its loose ends, and the ends that stop on a symbol (a valve, a meter) one ink stroke in
        # (where an arrowhead or tick hangs on the line is not an end: USDA E101 joined the arrowhead's base)
        loose.extend((v + base, n_["id"]) for v in range(len(n_["nodes"])) if deg[v] == 1 and v not in on_detail)
    lim = CHAIN_GAP_FT / ft_per_pt if ft_per_pt else 30.0
    lim_ahead = CHAIN_AHEAD_FT / ft_per_pt if ft_per_pt else 180.0
    cos_ok = math.cos(math.radians(CHAIN_AHEAD_DEG))

    def out_dir(v):                              # the way the line was heading as it reached its end
        w = nb.get(v)
        if w is None:
            return None
        dx, dy = nodes[v][0] - nodes[w][0], nodes[v][1] - nodes[w][1]
        L = math.hypot(dx, dy)
        return (dx / L, dy / L) if L else None

    used = set()
    pairs = []
    nearest = None
    for i, (v, a) in enumerate(loose):
        for w, b in loose[i + 1:]:
            if a == b:
                continue
            g = math.hypot(nodes[v][0] - nodes[w][0], nodes[v][1] - nodes[w][1])
            if nearest is None or g < nearest[0]:
                nearest = (g, v, w)
            if g <= lim:
                pairs.append((g, v, w))
            elif g <= lim_ahead:
                # a label break: the two ends face each other straight across the gap (the line, interrupted)
                dv, dw = out_dir(v), out_dir(w)
                ux, uy = (nodes[w][0] - nodes[v][0]) / g, (nodes[w][1] - nodes[v][1]) / g
                if dv and dw and dv[0] * ux + dv[1] * uy >= cos_ok and -(dw[0] * ux + dw[1] * uy) >= cos_ok:
                    pairs.append((g, v, w))
    for g, v, w in sorted(pairs):
        if v in used or w in used:
            continue
        used.update((v, w))
        edges.append((v, w, g, ("gap", "chain")))
    # an end still loose, its line heading straight at another piece's line (the run continues as part of a bigger
    # network across a crossing): joined to the nearest node of that piece straight ahead (Tinker C-104 fire water)
    part_of = {}
    for (v, a) in loose:
        part_of[v] = a
    base_of, k = [], 0
    for n_ in parts:
        base_of.append((k, k + len(n_["nodes"]), n_["id"]))
        k += len(n_["nodes"])
    for v, a in loose:
        if v in used:
            continue
        # a piece's end within a few feet of another piece's line (not at its end: the line goes on there) joins
        # the nearest point of it, whatever the direction
        near = None
        for lo, hi, pid in base_of:
            if pid == a:
                continue
            for w in range(lo, hi):
                g = math.hypot(nodes[w][0] - nodes[v][0], nodes[w][1] - nodes[v][1])
                if 0 < g <= lim and (near is None or g < near[0]):
                    near = (g, w)
        if near:
            used.add(v)
            edges.append((v, near[1], near[0], ("gap", "chain")))
            continue
        d = out_dir(v)
        if d is None:
            continue
        best = None
        for lo, hi, pid in base_of:
            if pid == a:
                continue
            for w in range(lo, hi):
                dx, dy = nodes[w][0] - nodes[v][0], nodes[w][1] - nodes[v][1]
                ahead = dx * d[0] + dy * d[1]
                side = abs(-dx * d[1] + dy * d[0])
                if 0.5 < ahead <= lim_ahead and side <= max(3.0, ahead * 0.1) and (best is None or ahead < best[0]):
                    best = (ahead, w)
        if best:
            used.add(v)
            g = math.hypot(nodes[best[1]][0] - nodes[v][0], nodes[best[1]][1] - nodes[v][1])
            edges.append((v, best[1], g, ("gap", "chain")))
    out = {"nodes": nodes, "edges": edges, "stops": sorted(set(stops)), "arrow_nodes": arrows, "arrow_links": links}
    if nearest:
        out["nearest_gap"] = {"pt": nearest[0], "a": nodes[nearest[1]], "b": nodes[nearest[2]]}
    return out


def via_path(net: dict, points: list, slack: float = SNAP_SLACK_PT, exact=False) -> dict | None:
    """path() through each named point in turn: "from the tee via the riser to the heater", or both legs of a gore
    to its apex rather than across its base."""
    if len(points) == 2:
        return path(net, points[0], points[1], slack, exact)
    total, edges_, steps = 0.0, [], []
    legs = len(points) - 1
    for i, (a, b) in enumerate(zip(points, points[1:])):
        ex = exact if not isinstance(exact, tuple) else (exact[0] and i == 0, exact[1] and i == legs - 1)
        got = path(net, a, b, slack, ex)
        if not got:
            return None
        total += got["length_pt"]
        edges_ += got["edges"]
        steps += got["steps"]
    return {"length_pt": total, "snap_pt": [], "edges": edges_, "steps": steps}


def ring_path(net: dict, p, vias=(), slack: float = SNAP_SLACK_PT) -> dict | None:
    """The closed loop of ``net`` through the page point ``p``: an island's curb, a sawcut round a removal, a fence
    round a yard. With ``vias`` the loop goes p -> each via -> back to p; without, it is the shortest loop through
    the edge nearest p (that edge, and the shortest way back round from its far end to its near end)."""
    if vias:
        return via_path(net, [p, *vias, p], slack)
    import heapq
    nodes, edges = net["nodes"], net["edges"]
    if not edges:
        return None
    detail = set(net.get("detail_edges", ()))
    k0 = min((k for k in range(len(edges)) if k not in detail and edges[k][0] != edges[k][1]),
             key=lambda k: _dist_point_seg(p[0], p[1], *nodes[edges[k][0]], *nodes[edges[k][1]])[0], default=None)
    if k0 is None:
        return None
    u0, v0, L0, _r = edges[k0]
    adj = defaultdict(list)
    for k, (u, v, L, _r) in enumerate(edges):
        if k != k0 and k not in detail:
            adj[u].append((v, L, k))
            adj[v].append((u, L, k))
    dist, prev, heap = {v0: 0.0}, {}, [(0.0, v0)]
    while heap:
        d, n_ = heapq.heappop(heap)
        if n_ == u0:
            break
        if d > dist[n_]:
            continue
        for m, L, k in adj[n_]:
            if d + L < dist.get(m, math.inf):
                dist[m], prev[m] = d + L, (n_, k)
                heapq.heappush(heap, (d + L, m))
    if u0 not in dist:
        return None                              # that line is not part of a closed loop
    seq, hops, n_ = [u0], [], u0
    while n_ in prev:
        n_, k = prev[n_]
        seq.append(n_)
        hops.append(k)
    # u0 -> v0 along the named edge, then v0 back round to u0
    seq.reverse()
    hops.reverse()
    steps = [(k0, nodes[u0], nodes[v0], L0)]
    for (a, b), k in zip(zip(seq, seq[1:]), hops):
        steps.append((k, nodes[a], nodes[b], edges[k][2]))
    return {"length_pt": L0 + dist[u0], "snap_pt": [], "edges": [k0] + hops, "steps": steps}


def _merged_words(words):
    """'1' + '1/4"ø' on one baseline is the size 1 1/4": join a whole number to a fraction that follows it."""
    out, used = [], set()
    for i in range(len(words) - 1):
        a, b = words[i], words[i + 1]
        if i in used:
            continue
        stacked = re.match(r'^(2|4|8|16)(["\u201d].*)$', b[4]) if re.fullmatch(r"[1357]|1[135]", a[4]) else None
        if stacked and int(a[4]) < int(stacked.group(1)):
            # a stacked fraction the text layer split, numerator touching its denominator: '3' + '4"CW' is 3/4"CW,
            # in a pipe's label gap as much as in a tag beside it (a plumbing plan: the 3/4"CW main read as 4")
            gap = max(b[0] - a[2], a[0] - b[2], b[1] - a[3], a[1] - b[3], 0.0)
            if gap <= 0.3 * max(b[2] - b[0], b[3] - b[1], 1.0):
                out.append((min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]),
                            f"{a[4]}/{stacked.group(1)}{stacked.group(2)}"))
                used.update((i, i + 1))
                continue
        if re.fullmatch(r"\d+", a[4]) and re.match(r"\d/\d", b[4]):
            h = max(a[3] - a[1], 1.0)
            level = abs(a[1] - b[1]) < h * 0.5 and 0 <= b[0] - a[2] < h * 0.9
            # set along a diagonal or vertical run the pieces share no baseline: their boxes touch instead
            # (Suwannee P1.0-B: '2' and '1/2"ø' written up the 45-degree drain)
            gap = max(b[0] - a[2], a[0] - b[2], b[1] - a[3], a[1] - b[3], 0.0)
            touching = gap <= 0.3 * max(a[2] - a[0], a[3] - a[1], 1.0) and (b[0] + b[2]) > (a[0] + a[2])
            if level or touching:
                # the two pieces become the one size: kept beside it, a tag read '1 1 1/2" 1/2" G' (Set K M401)
                out.append((min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]), a[4] + " " + b[4]))
                used.update((i, i + 1))
    return out + [w for i, w in enumerate(words) if i not in used]


# only tags no other trade uses (SD is a smoke damper or storm drain, RD a roof drain)
AIR_TERMINAL = {"CD": "SA", "LD": "SA", "SG": "SA", "SR": "SA", "RG": "RA", "RR": "RA", "TG": "TA", "EG": "EA",
                "ER": "EA",
                # air valves and the fans a duct runs to (ITD M10's '(SAV-4)', NAVFAC MH121's 'EF-T1')
                "SAV": "SA", "RAV": "RA", "EAV": "EA", "EF": "EA", "SF": "SA", "RF": "RA"}
# a cleanout or drain on a run: sanitary (Troope P-001, Bldg 5406 P-102's 'FCO'; Bullhead P-101's 'SCO')
PIPE_DEVICE = {"FCO": "SAN", "WCO": "SAN", "GCO": "SAN", "SCO": "SAN", "CO": "SAN", "FD": "SAN", "FS": "SAN"}
PIPE_DEVICE_TAG = re.compile(r"^\(?(" + "|".join(sorted(PIPE_DEVICE, key=len, reverse=True)) + r")-?\d{0,3}[A-Z]?\)?$")
AIR_TAG = re.compile(r"^\(?(" + "|".join(sorted(AIR_TERMINAL, key=len, reverse=True)) + r")-?[A-Z]?\d{0,3}[A-Z]?\)?$")
NOTE_WORDS = re.compile(r"^(REFER|SEE|CONTINUATION|CONT|CONT'D|CONTINUED|FROM|THIS|SHEET|DETAIL|NOTE|NOTES|TYP|"
                        r"TYPICAL|PROVIDE|CONNECT|EXTEND|ROUTE|MATCH|LINE)\.?$", re.I)
GAP_STOP = {"NOT", "AND", "THE", "TO", "OF", "IN", "ON", "AT", "BY", "NEW", "EX", "EXIST", "EXISTING", "PR", "PROP", "ABOVE", "BELOW",
            "UP", "DN", "DOWN", "TYP", "NIC", "SEE", "REF", "NO", "OR", "WITH", "W/", "X"}
FAR_TAG_PT = 72.0          # a whole tag (size and system, '6" CHWS') reaches a run this far off: leader text


HEAVIER_OWNER = 3.0       # a line this many times heavier through a size word in a hairline's label gap owns it


def _attach_labels(page, nets, radius=30.0):
    """Each system or size word goes to the ONE network nearest it (within ``radius`` pt), so a tag between two
    parallel pipes is not counted for both. A word sitting in a network's own label gap belongs to it outright
    (``in_run``): that is the linetype naming its system."""
    segs = page["segs"]
    words = _merged_words(page["words"])
    owner_seg = {}
    for n_ in nets:
        for s in n_["segs"]:
            owner_seg[s] = n_
        n_["labels"] = []
    if not nets:
        return
    sg = _seg_grid(segs, list(owner_seg), 24.0)
    gap_list = [(n_, g) for n_ in nets for g in n_["gaps"] if g[3] == "label"]
    gap_grid = _grid([((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for _n, (a, b, _g, _k) in gap_list], 48.0)
    taken = set()
    # a word inside a sentence ('REFER TO MP111 FOR CONTINUATION') is never a system label, wherever it sits
    in_note = set()
    for phrase in _phrases(words):
        if len(phrase) >= 3 and any(NOTE_WORDS.match(w[4]) for w in phrase):
            in_note.update(id(w) for w in phrase)
        elif len(phrase) == 2 and _system_word(phrase[0][4]) and re.fullmatch(r"\d{1,2}[A-Z]?", phrase[1][4].strip()):
            # a scheduled mark whose hyphen the text layer split ('HWC 1' = water closet HWC-1, 'MV 1'): an equipment
            # tag, never a system's name (live 2026-12-04, a plumbing plan: 597 LF booked to fixture mark HWC-1)
            in_note.update(id(w) for w in phrase)
    for wi, (x0, y0, x1, y1, word) in enumerate(words):
        if id(words[wi]) in in_note:
            taken.add(wi)
            continue
        system = _system_word(word)
        size = _parse_size(word)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        in_gap = None
        for gi in _near(gap_grid, 48.0, cx, cy, LABEL_GAP_PT):
            n_, (a, b, _g, _k) = gap_list[gi]
            d, t = _dist_point_seg(cx, cy, a[0], a[1], b[0], b[1])
            # the word sits IN the gap: across the line by its own thickness, never by its length (a 3/4"CW written
            # in the cold water main reached the hot water main 12 pt under it, a plumbing plan)
            if 0 < t < 1 and d <= max(3.0, min(y1 - y0, x1 - x0) * 0.8):
                in_gap = n_
                break
        if in_gap is not None and size and page.get("pens"):
            # a size written where a hairline breaks for it while a pipe drawn far heavier runs straight through the
            # word is the pipe's (SAWS Oak Haven sheet 7: 'PR 8"SS' in the gap of a 0.12 pt road line, on the 2.16 pt
            # sewer main): the hairline only made room for the text
            gap_w = page["pens"][in_gap["pen"]]["width_pt"]
            th = min(x1 - x0, y1 - y0)
            for s in _near(sg, 24.0, cx, cy, max(1.5, th * 0.35) + 1):
                o = owner_seg[s]
                if o is in_gap or page["pens"][o["pen"]]["width_pt"] < max(HEAVIER_OWNER * gap_w, gap_w + 0.5):
                    continue
                xs0, ys0, xs1, ys1 = segs[s][:4]
                d, _t = _dist_point_seg(cx, cy, xs0, ys0, xs1, ys1)
                if d <= max(1.5, th * 0.35) and (abs(xs1 - xs0) >= abs(ys1 - ys0)) == (not _reads_vertical((x0, y0, x1, y1, word))):
                    in_gap = o
                    break
        if in_gap is not None:
            clean = re.sub(r"[^A-Z0-9/]", "", word.upper())
            # a radius or a length in the gap ("R3.0'", "18'") is a dimension, never the linetype's name
            loose = clean if (1 <= len(clean) <= 6 and not size and clean not in GAP_STOP and not clean.isdigit()
                              and not re.match(r"^R\d", clean) and "'" not in word and "’" not in word) else None
            in_gap["labels"].append({"word": word, "system": system or loose,
                                     "size": size, "at": (cx, cy), "in_run": True})
            if size and size["kind"] in ("rect", "round"):
                # a duct size in the gap of a line drawn down the duct's middle: the duct's faces are sized too
                bands = {k: g for k, g in _straddling((x0, y0, x1, y1), segs, sg, owner_seg).items() if k != id(in_gap)}
                if bands:
                    duct = next(n_ for n_ in nets if id(n_) == min(bands, key=bands.get))
                    duct["labels"].append({"word": word, "system": system, "size": size, "at": (cx, cy),
                                           "in_run": False, "d": 0.0, "far": False, "terminal": False, "note": False})
            taken.add(wi)
            continue
        if not system or system in AMBIGUOUS:
            # a site plan's letter written on its pipe ('S', '12"R', 'W'): the line's own name only when the line
            # runs through the word, never a word merely near a line
            m_ = GLUED.match(word.strip())
            letters = (m_.group(2) if m_ else word).strip().upper()
            if not re.fullmatch(r"[A-Z]{1,3}", letters) or letters in GAP_STOP:
                continue
            system = letters
        # a system word written ON the line (the run passes through it, reading along it) is the linetype's label
        th = min(x1 - x0, y1 - y0)
        for s in _near(sg, 24.0, cx, cy, max(1.5, th * 0.35) + 1):
            xs0, ys0, xs1, ys1 = segs[s][:4]
            d, _t = _dist_point_seg(cx, cy, xs0, ys0, xs1, ys1)
            along_x = abs(xs1 - xs0) >= abs(ys1 - ys0)
            if not_trade(owner_seg[s], page):
                continue                          # the grey plan's face under a pipe's tag is not the pipe
            if d <= max(1.5, th * 0.35) and along_x == (not _reads_vertical((x0, y0, x1, y1, word))):
                owner_seg[s]["labels"].append({"word": word, "system": system, "size": size, "at": (cx, cy),
                                               "in_run": True, "d": round(d, 1)})
                taken.add(wi)
                break
    # tags beside a run: words on one baseline read together ('6"' 'CHWS', '1 1/2"' 'G'); a tag goes to the ONE
    # network nearest it within ``radius``. An ambiguous system word (a single letter, 'FOR', 'CD') counts beside a
    # run only when the tag also gives a size.
    for phrase in _phrases([w for i, w in enumerate(words) if i not in taken]):
        toks = [w[4] for w in phrase]
        if BEARING.search(" ".join(toks)):
            continue                      # a property line's bearing: compass letters, not a system
        sizes = [] if _not_run_size(toks) else [s for s in (_parse_size(t) for t in _join_fractions(toks)) if s]
        systems = [s for s in (_system_word(t) for t in toks) if s]
        systems = [s for s in systems if sizes or s not in AMBIGUOUS]
        terminal = plumbing = None
        note = False
        if not (sizes or systems):
            # an air device's tag ('CD-8', 'RG-11') names the duct it hangs on: the weakest vote, used only when no
            # system is written along the duct (NAVFAC MH101, Reid Hall M21: ducts tagged by size alone)
            terminal = next((AIR_TERMINAL[m.group(1)] for m in (AIR_TAG.match(t) for t in toks) if m), None)
            plumbing = next((PIPE_DEVICE[m.group(1)] for m in (PIPE_DEVICE_TAG.match(t) for t in toks) if m), None)
            if terminal:
                systems = [terminal]
            elif plumbing:
                systems = [plumbing]
            elif ID_TAG.match(" ".join(toks)):
                note = True              # a keynote, circuit or equipment tag: shown beside the run, never a system
            else:
                continue
        box = (min(w[0] for w in phrase), min(w[1] for w in phrase), max(w[2] for w in phrase), max(w[3] for w in phrase))
        reach = FAR_TAG_PT if sizes and any(s_ not in AMBIGUOUS for s_ in systems) else radius
        cands = []
        for x0, y0, x1, y1, _w in phrase:
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            r = reach + max(x1 - x0, y1 - y0) / 2
            for s in _near(sg, 24.0, cx, cy, r):
                xs0, ys0, xs1, ys1 = segs[s][:4]
                d, _t = _dist_point_seg(cx, cy, xs0, ys0, xs1, ys1)
                if d <= r:
                    cands.append((d, s, (cx, cy)))
        best, passed = None, set()
        ranked = sorted(cands)
        if any(not _background(owner_seg[s_], page) for _d, s_, _a in ranked):
            # a network spread over the sheet (a background pen joined across it) takes a tag only when nothing
            # else is in reach: its nearest stroke is near every tag on the sheet
            ranked = [c for c in ranked if not _background(owner_seg[c[1]], page)]
        if sizes and any(not (_background(owner_seg[s_], page) and _grey(owner_seg[s_], page)) for _d, s_, _a in ranked):
            # ...nor the grey plan spread over the whole sheet (Set E P101: '3/4" CW' read onto the #ababab floor plan)
            ranked = [c for c in ranked if not (_background(owner_seg[c[1]], page) and _grey(owner_seg[c[1]], page))]
        if (sizes or systems) and any(not not_trade(owner_seg[s_], page) for _d, s_, _a in ranked):
            # a size or a system is the trade's run, never the grey plan under it nor a line off the plan, when a
            # run in the trade's own ink is in reach (a plumbing plan: '1"HW' read onto the walk-in cooler's grey
            # panels, '3/4"CW' onto the exterior wall)
            ranked = [c for c in ranked if not not_trade(owner_seg[c[1]], page)]
        if sizes and any(not _architecture(owner_seg[s_], page) for _d, s_, _a in ranked):
            # a size is a pipe's or a duct's, never the architecture's beside it, when a run on another layer is in
            # reach (Berkeley P-101: '2" SS' and '1/2" CW' read onto the I-WALL lines between tag and pipe). By layer,
            # not colour: a set may draw its ducts in light grey (Lambda M403)
            ranked = [c for c in ranked if not _architecture(owner_seg[c[1]], page)]
        if sizes and sizes[0]["kind"] in ("rect", "round"):
            # a duct's size is written between its two faces: the network whose faces straddle the tag is the duct,
            # never the grid or centre line drawn through it, nor a table outline beside it (Reid Hall M21, SET04 M104)
            bands = _straddling(box, segs, sg, owner_seg)
            if any(id(owner_seg[c[1]]) in bands for c in ranked):
                # the narrowest pair of faces round it first: the duct, not the room or table drawn round both
                ranked = sorted((c for c in ranked if id(owner_seg[c[1]]) in bands),
                                key=lambda c: (bands[id(owner_seg[c[1]])], c[0]))
        # a tag with a drawn leader belongs where the leader points, however near another run passes its text (NAVFAC
        # MP111: a 3/4" HHWS tag's arrow on the supply line, the tag read onto a pipe 1.8 pt under its text)
        # Of two leaders leaving its text, the one with an arrowhead at its far end (a curve from the next tag's text
        # can start there too)
        led = []
        for d, s, at in ranked:
            held = owner_seg[s]
            if id(held) in passed or _frames(held, box) or not _leads_from(held, segs, box):
                continue
            passed.add(id(held))
            far = _leader_target(held, segs, sg, owner_seg, box, page)
            if far is not None:
                led.append((not _arrowhead(page, held, segs, box), d, far, at, held))
        if not led:
            far = _bare_leader(page, segs, sg, owner_seg, box)
            if far is not None:
                led.append((False, 0.0, far, ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), None))
        if led:
            _no_head, d, far, at, held = min(led, key=lambda c: c[:2])
            best = (d, far, at)
        # a drawn leader is its own line: a pipe run that 'leads' from the tag onto the main it tees into is the
        # tagged pipe itself (a plumbing plan: the floor sink's 1-1/4" drop), never a leader to the main
        # ...and only an arrowed leader is sure enough to size the pipe it points at (a plumbing plan's untagged drops in a
        # thinner pen 'lead' from a size written beside them onto the main)
        by_leader = best is not None and not _no_head and owner_seg.get(best[1]) is not held
        for d, s, at in ([] if best else ranked):
            held = owner_seg[s]
            if id(held) in passed:
                continue
            if _frames(held, box):
                passed.add(id(held))             # the box drawn round the tag's own text
                continue
            if _leads_from(held, segs, box):
                passed.add(id(held))             # the tag's leader: the tag belongs where it points
                far = _leader_target(held, segs, sg, owner_seg, box, page)
                if far is not None:
                    best = (d, far, at)
                    by_leader = owner_seg.get(far) is not held and _arrowhead(page, held, segs, box)
                    break
                continue
            best = (d, s, at)
            break
        if best:
            if sizes and systems:
                sizes = [_sane_size(sizes[0], systems[0])] + sizes[1:]
            owner_seg[best[1]]["labels"].append({"word": " ".join(toks), "system": systems[0] if systems else None,
                                                 "size": sizes[0] if sizes else None, "at": best[2],
                                                 "in_run": False, "d": round(best[0], 1), "far": best[0] > radius + 6,
                                                 "terminal": bool(terminal), "note": note,
                                                 "device": bool(plumbing) and not terminal, "seg": best[1],
                                                 "leader": by_leader, "box": box})


# a size in a phrase with one of these is a post, a slope, a slab or a dimension: never the run's size
NOT_RUN_SIZE = re.compile(r"^(POSTS?|GATE|SLOPE|PITCH|PER|FT|THK|THICK|WIDE|DEEP|HIGH|HT|CLR|CLEAR|O\.?C\.?|ANCHORS?|"
                          r"BOLTS?|SLAB|CONC|CONCRETE|PAD|FOOTING|REVEAL|JOINT|GAP|MIN|MAX|EMBED|LAP|DIA\.?HOLE|"
                          r"OPENING|STUDS?|BOARD|GYP|PLY|PLYWOOD|BRICK|BLOCK|CMU|SPACING|SPACED|EXTENSIONS?|EXT|AFF|LONG|TALL|HIGH|OFFSET|"
                          # a stripe's width ('4" S.Y.L.', '24" YELLOW', '4" WHITE SKIP'): paint, never a pipe
                          r"S\.?Y\.?L\.?|S\.?W\.?L\.?|D\.?Y\.?L\.?|YELLOW|WHITE|SKIP|STRIPE|STRIPES|STRIPING|PAINTED|"
                          r"THERMO|THERMOPLASTIC|MARKING)\.?$", re.I)
# a survey bearing ('S 80°44'42" W', 'N89°12'E'): its letters are compass points, never a system
BEARING = re.compile(r"\b[NS]\s*\d{1,3}\s*°|\d+\s*°\s*\d+\s*'.*\b[EW]\b")


def _not_run_size(toks) -> bool:
    for t in toks:
        t = t.replace("''", '"')
        if LEN_SIZE.match(t):
            continue                             # a reach's length and its size, not a dimension
        if NOT_RUN_SIZE.match(t) or re.search(r"\d'", t) or t in ("/", ":"):
            return True                          # '4" GATE POST', '1/8" / 1'-0"' (a slope), "7'-9 3/4\"" (a dimension)
    return False


DUCT_TAG_REACH_PT = 40.0    # a duct's faces lie within this of the size written between them


def _straddling(box, segs, sg, owner_seg) -> dict:
    """{id: gap between the faces} of the networks with a stroke on BOTH sides of the tag's centre (above and below,
    or left and right), each running along the tag: the faces of the duct the size is written in. Measured from the
    centre, so a face crossing the tag's box (a vertical label in a narrow duct) still counts."""
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    sides = defaultdict(dict)                    # network -> side -> nearest face's distance
    for k in _near(sg, 24.0, cx, cy, DUCT_TAG_REACH_PT):
        if k not in owner_seg:
            continue
        x0, y0, x1, y1 = segs[k][:4]
        key = id(owner_seg[k])
        if abs(x1 - x0) >= abs(y1 - y0) and min(x0, x1) <= cx <= max(x0, x1):       # a horizontal face over cx
            off = (y0 + (y1 - y0) * ((cx - x0) / (x1 - x0)) if x1 != x0 else y0) - cy
            names = ("above", "below")
        elif abs(y1 - y0) > abs(x1 - x0) and min(y0, y1) <= cy <= max(y0, y1):     # a vertical face beside cy
            off = (x0 + (x1 - x0) * ((cy - y0) / (y1 - y0)) if y1 != y0 else x0) - cx
            names = ("left", "right")
        else:
            continue
        if 1.0 <= abs(off) <= DUCT_TAG_REACH_PT:     # a line through the tag itself (a centre line) is no face
            side = names[0] if off < 0 else names[1]
            sides[key][side] = min(sides[key].get(side, 1e9), abs(off))
    out = {}
    for k, v in sides.items():
        gaps = [v[a] + v[b] for a, b in (("above", "below"), ("left", "right")) if a in v and b in v]
        if gaps:
            out[k] = min(gaps)
    return out


ARCH_LAYER = re.compile(r"(?:^|[|\-_ ])(?:[AI]-?)?(?:WALL|DOOR|GLAZ|WINDOW|FURN|CASE|CLNG|CEIL|FLOR|GRID|COLS|STRS|STAIR|"
                        r"ROOF|EQPM|FIXT|PLMB-FIXT|ANNO|DIMS?|IDEN|SYMB|TTLB|SPCQ|AREA|ROOM)\b", re.I)


def _architecture(net, page) -> bool:
    """drawn on an architectural CAD layer ('Floor Plan|I-WALL', 'A-DOOR', 'A-GLAZ'): the plan a trade draws over"""
    layer = page["pens"][net["pen"]].get("layer") or ""
    return bool(layer) and bool(ARCH_LAYER.search(layer))


def _grey(net, page) -> bool:
    """drawn in a light grey (no colour, luminance 0.45 or more): the architectural background a trade draws over"""
    c = (page["pens"][net["pen"]].get("colour") or "").lstrip("#")
    if len(c) != 6:
        return False
    r, g, b = (int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return max(r, g, b) - min(r, g, b) < 0.08 and 0.2126 * r + 0.7152 * g + 0.0722 * b >= 0.45


UNDERLAY_SHARE = 0.5        # grey ink this share of the sheet's linework or more is the plan the trade is drawn over
UNDERLAY_PAD_PT = 108.0     # a trade's run may leave the plan this far (1.5 in of paper): a service to a meter, a main
                            # to the existing sewer; past it is the title block, a schedule, the keyed notes


def _grey_pen(page, pen) -> bool:
    return _grey({"pen": pen}, page)


def underlay(page) -> dict | None:
    """The architectural plan a trade sheet is drawn over, when the sheet draws it in grey and the trade in black
    (a plumbing plan: walls, the walk-in cooler, doors and casework in #808080, the piping in black): the grey pens,
    and the extent the plan covers (0.5-99.5 percentile of its ink, padded) outside which nothing is the trade's run.
    None when grey is not most of the sheet's ink (a set that draws its ducts in light grey, Lambda M403)."""
    got = page.get("_underlay", False)
    if got is not False:
        return got
    got = None
    pens = page.get("pens") or []
    if pens:
        total, grey_len, xs, ys = 0.0, 0.0, [], []
        greys = {i for i in range(len(pens)) if _grey_pen(page, i)}
        for sg in page["segs"]:
            L = math.hypot(sg[2] - sg[0], sg[3] - sg[1])
            total += L
            if sg[4] in greys:
                grey_len += L
                xs += (sg[0], sg[2])
                ys += (sg[1], sg[3])
        if greys and total and grey_len >= UNDERLAY_SHARE * total and len(greys) < len(pens):
            xs.sort()
            ys.sort()
            q = lambda a, f: a[int(f * (len(a) - 1))]
            got = {"pens": greys, "extent": (q(xs, 0.005) - UNDERLAY_PAD_PT, q(ys, 0.005) - UNDERLAY_PAD_PT,
                                             q(xs, 0.995) + UNDERLAY_PAD_PT, q(ys, 0.995) + UNDERLAY_PAD_PT)}
    page["_underlay"] = got
    return got


def not_trade(net, page) -> str | None:
    """Why a network is never a trade's run on a sheet drawn over a grey plan: it IS the plan (a wall, a door swing,
    the cooler's panels), or it lies off the plan (the title block, the border, a schedule, the keyed notes)."""
    u = underlay(page)
    if not u:
        return None
    if net["pen"] in u["pens"]:
        return "underlay"
    x0, y0, x1, y1 = net["bbox"]
    ex0, ey0, ex1, ey1 = u["extent"]
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if not (ex0 <= cx <= ex1 and ey0 <= cy <= ey1) or x1 - x0 > 1.5 * (ex1 - ex0) or y1 - y0 > 1.5 * (ey1 - ey0):
        return "off the plan"
    return None


TAG_BOX_MAX_PT = 48.0       # a closed outline no bigger than this round a word is the tag's box or bubble


def _tag_box(net, words) -> str | None:
    """the box or bubble drawn round a tag's text ('WCO 1', a keynote 'I'): a tag, never a run"""
    x0, y0, x1, y1 = net["bbox"]
    if max(x1 - x0, y1 - y0) > TAG_BOX_MAX_PT or min(x1 - x0, y1 - y0) < 3.0:
        return None
    for w in words:
        if x0 <= w[0] and w[2] <= x1 and y0 <= w[1] and w[3] <= y1:
            return "tag box"
    return None


def _symbol(net) -> str | None:
    """a small closed figure with no size written in it (a meter, a backflow preventer's box, a floor sink's box and
    cross): a device symbol the tags beside it name, never a run of pipe (a plumbing plan: the BFP box took '1"CW' beside it)"""
    x0, y0, x1, y1 = net["bbox"]
    if max(x1 - x0, y1 - y0) > TAG_BOX_MAX_PT or any(lb.get("size") and lb.get("in_run") for lb in net.get("labels", ())):
        return None
    real = [e for e in net["edges"] if e[3][0] != "gap"]
    used = {v for e in real for v in e[:2]}
    return "symbol" if real and len(real) >= len(used) else None


def _background(net, page) -> bool:
    x0, y0, x1, y1 = net["bbox"]
    return (x1 - x0) * (y1 - y0) > 0.25 * page["W"] * page["H"]


ID_TAG = re.compile(r"^(?:[A-Z]{1,4}\d?[A-Z]{0,3}-\d{1,3}[A-Z]?(?:,\d{1,3})*|\d{1,2}|[A-Z]{1,4}-?\d{1,3}[A-Z]?)$")
LEADER_TEXT_PT = 6.0          # a leader starts this close to its tag's text


def _frames(net, box) -> bool:
    """a closed outline drawn round a tag's text (a callout box, a keynote hexagon): never the run it names"""
    if net["loose_count"]:
        return False
    x0, y0, x1, y1 = net["bbox"]
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    h = max(box[3] - box[1], box[2] - box[0], 4.0)
    return x0 <= cx <= x1 and y0 <= cy <= y1 and (x1 - x0) <= 3 * h + (box[2] - box[0]) and (y1 - y0) <= 3 * h + (box[3] - box[1])


def _leads_from(net, segs, box) -> bool:
    """a short stroke or two whose end starts at the tag's text: the tag's leader"""
    if len(net["segs"]) > LEADER_MAX_SEGS or net["length_pt"] > LEADER_MAX_PT:
        return False
    for k in net["segs"]:
        for x, y in (segs[k][:2], segs[k][2:4]):
            dx = max(box[0] - x, 0.0, x - box[2])
            dy = max(box[1] - y, 0.0, y - box[3])
            if math.hypot(dx, dy) <= LEADER_TEXT_PT:
                return True
    return False


def _arrowhead(page, net, segs, box) -> bool:
    """two or more short strokes, not the leader's own, meeting at the leader's far end: its arrowhead"""
    import numpy as np
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    ends = [p for k in net["segs"] for p in (segs[k][:2], segs[k][2:4])]
    fx, fy = max(ends, key=lambda p: math.hypot(p[0] - cx, p[1] - cy))
    if "_segs_np" not in page:
        page["_segs_np"] = np.array([q[:4] for q in page["segs"]], dtype=float).reshape(-1, 4)
    a = page["_segs_np"]
    at = (np.hypot(a[:, 0] - fx, a[:, 1] - fy) <= 0.6) | (np.hypot(a[:, 2] - fx, a[:, 3] - fy) <= 0.6)
    short = np.hypot(a[:, 2] - a[:, 0], a[:, 3] - a[:, 1]) <= ARROWHEAD_PT
    own = set(net["segs"])
    return sum(1 for k in np.flatnonzero(at & short) if int(k) not in own) >= 2


def _bare_leader(page, segs, sg, owner_seg, box):
    """a leader drawn in a pen too slight to make a network (Office P-100's 1/2\" CW tag: one 22 pt stroke from the
    text up across the hot water line to the cold): a straight stroke starting at the tag's text, its far end on a
    run. -> that run's segment, else None"""
    import numpy as np
    if "_segs_np" not in page:
        page["_segs_np"] = np.array([q[:4] for q in page["segs"]], dtype=float).reshape(-1, 4)
    a = page["_segs_np"]
    pad = LEADER_TEXT_PT
    if "_ends_grid" not in page:
        # a leader starts within ``pad`` of the tag: only strokes with an end near the box are tested, never the whole
        # sheet per tag (one tag's scan of a dense E-sheet's 200k strokes, times its thousands of tags)
        ends = a.reshape(-1, 2)
        ok = np.isfinite(ends).all(axis=1)
        grid = defaultdict(list)
        for e in np.flatnonzero(ok).tolist():
            grid[(int(ends[e, 0] // _ENDS_CELL), int(ends[e, 1] // _ENDS_CELL))].append(e)
        page["_ends_grid"] = grid
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    reach = math.hypot(box[2] - box[0], box[3] - box[1]) / 2 + pad
    near = np.array(sorted({e // 2 for e in _near(page["_ends_grid"], _ENDS_CELL, cx, cy, reach)}), dtype=int)
    if not len(near):
        return None
    a = a[near]

    def off(x, y):
        return np.hypot(np.maximum(np.maximum(box[0] - x, 0), x - box[2]), np.maximum(np.maximum(box[1] - y, 0), y - box[3]))
    L = np.hypot(a[:, 2] - a[:, 0], a[:, 3] - a[:, 1])
    o0, o1 = off(a[:, 0], a[:, 1]), off(a[:, 2], a[:, 3])
    cand = np.flatnonzero((L >= BARE_LEADER_MIN_PT) & (L <= LEADER_MAX_PT) &
                          (((o0 > 0) & (o0 <= pad) & (o1 > BARE_LEADER_MIN_PT)) | ((o1 > 0) & (o1 <= pad) & (o0 > BARE_LEADER_MIN_PT))))
    hit = None
    for i in cand:
        i = int(i)
        k = int(near[i])
        if k in owner_seg:
            continue                              # a run's own stroke beside the tag, not a leader
        fx, fy = (a[i, 2], a[i, 3]) if o0[i] <= pad and o0[i] > 0 and o1[i] > pad else (a[i, 0], a[i, 1])
        for j in _near(sg, 24.0, fx, fy, LEADER_TOUCH_PT):
            dd, _t = _dist_point_seg(fx, fy, *segs[j][:4])
            if dd <= LEADER_TOUCH_PT and (hit is None or dd < hit[0]):
                hit = (dd, j)
    return hit[1] if hit else None


_ENDS_CELL = 24.0             # stroke-end grid for _bare_leader
BARE_LEADER_MIN_PT = 8.0      # a bare leader is at least this long (a shorter stroke at a tag is its underline or box)
ARROWHEAD_PT = 14.0           # an arrowhead's sides are no longer than this


def _leader_target(net, segs, sg, owner_seg, box, page=None):
    """the segment of another network that the leader's far end (away from the tag) touches, else None. With
    ``page``, a run beats the plan it is drawn over where the leader ends on both (Set E P101: '3/4" CW' led onto
    the pipe where it crosses the grey floor plan)"""
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    ends = [p for k in net["segs"] for p in (segs[k][:2], segs[k][2:4])]
    fx, fy = max(ends, key=lambda p: math.hypot(p[0] - cx, p[1] - cy))
    hits = []
    for k in _near(sg, 24.0, fx, fy, LEADER_TOUCH_PT):
        if owner_seg[k] is net or _frames(owner_seg[k], box):
            continue
        dd, _t = _dist_point_seg(fx, fy, *segs[k][:4])
        if dd <= LEADER_TOUCH_PT:
            hits.append((dd, k))
    if page is not None:
        runs = [h for h in hits if not _plan_drawn_over(owner_seg[h[1]], page)]
        hits = runs or hits
    return min(hits)[1] if hits else None


def _plan_drawn_over(net, page) -> bool:
    """the architecture a trade draws over: a line on an architectural layer, or the grey plan spread over the sheet"""
    return _architecture(net, page) or (_background(net, page) and _grey(net, page))


LEADER_MAX_SEGS = 4            # a leader: a stroke or two (and its arrowhead) from the tag to the run
LEADER_MAX_PT = 200.0
LEADER_TOUCH_PT = 4.0


def _reads_vertical(w) -> bool:
    """A rotated word's box is tall and narrow; a short horizontal one ('3"', 'V') can be taller than wide too."""
    wd, ht = w[2] - w[0], w[3] - w[1]
    return ht > wd * (2.2 if len(w[4]) <= 3 else 1.25)


def _phrases(words):
    """Words on one baseline, each starting within a text height of the last one's end: one tag. Baselines are
    clustered by centre (a merged '1 1/2"' sits a hair off its neighbours'), so a tag is not split by rounding."""
    out = []
    for along in (0, 1):
        ws = [w for w in words if (not _reads_vertical(w)) == (along == 0)]
        across = (lambda w: (w[1] + w[3]) / 2) if along == 0 else (lambda w: (w[0] + w[2]) / 2)
        start = (lambda w: w[0]) if along == 0 else (lambda w: w[1])
        end = (lambda w: w[2]) if along == 0 else (lambda w: w[3])
        height = (lambda w: (w[3] - w[1]) or 1.0) if along == 0 else (lambda w: (w[2] - w[0]) or 1.0)
        lines = []
        for w in sorted(ws, key=across):
            h = height(w)
            if lines and abs(across(w) - lines[-1][0]) < h * 0.5:
                lines[-1][1].append(w)
            else:
                lines.append([across(w), [w]])
        for _c, line in lines:
            cur = []
            for w in sorted(line, key=start):
                if cur:
                    p = cur[-1]
                    h = height(p)
                    # a second size after a gap starts the next tag ('3" W UP TO FD-1   3" W UP TO FD-1' side by side
                    # are two tags with two leaders, field test 2026-12-04)
                    again = start(w) - end(p) > h * 0.6 and _parse_size(w[4]) and any(_parse_size(q[4]) for q in cur)
                    if (-h * 0.2 <= start(w) - end(p) <= h * 1.2 or start(w) < end(p)) and not again:
                        cur.append(w)
                        continue
                    out.append(cur)
                cur = [w]
            if cur:
                out.append(cur)
    # short rotated words read as square boxes, each its own phrase ('8"' over 'G', T2523 M-210's gas tags): stacked
    # in one column at the same width (the rotated text's height), read bottom to top as one tag
    single = sorted((i for i, ph in enumerate(out) if len(ph) == 1 and len(str(ph[0][4])) <= 4),
                    key=lambda i: -out[i][0][3])
    joined = set()
    for i in single:
        if i in joined:
            continue
        a = out[i][0]
        for j in single:
            b = out[j][0]
            if j == i or j in joined or abs(a[0] - b[0]) > 0.6 or abs(a[2] - b[2]) > 0.6:
                continue
            if 0 <= a[1] - b[3] <= 0.5 * (a[2] - a[0]):      # b sits just above a
                out[i] = [a, b]
                joined.add(j)
                break
    return [ph for k, ph in enumerate(out) if k not in joined]


# a CAD layer's name for a system (AIA / NCS layer fields and plain words): the last word on a run no label names
LAYER_WORDS = [
    ({"SSWR", "SANR", "SANI", "SANITARY", "SEWR", "SEWER", "WAST", "WASTE", "SAN"}, "SAN"),
    ({"STRM", "STORM", "STMS", "STM"}, "STM"),
    ({"VENT", "VNT"}, "V"),
    ({"CWTR", "DCW"}, "CW"),
    ({"HWTR", "DHW"}, "HW"),
    ({"NGAS", "GAS", "NG"}, "G"),
    ({"FIRE", "SPRK", "SPRINKLER", "FP", "FPRT"}, "FP"),
    ({"EXHS", "EXHAUST", "EXH"}, "EA"),
    ({"RETN", "RTRN", "RETURN"}, "RA"),
    ({"SUPP", "SUPPLY"}, "SA"),
    ({"OUTA", "OUTSIDE"}, "OA"),
]


def _hull(pts) -> list:
    """the convex hull of page points (monotone chain), in order; every point when there are three or fewer"""
    p = sorted(set(map(tuple, pts)))
    if len(p) <= 3:
        return p

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, hi = [], []
    for q in p:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], q) <= 0:
            lo.pop()
        lo.append(q)
    for q in reversed(p):
        while len(hi) >= 2 and cross(hi[-2], hi[-1], q) <= 0:
            hi.pop()
        hi.append(q)
    return lo[:-1] + hi[:-1]


def layer_system(layer: str | None) -> str | None:
    """The system a CAD layer's name gives ('P-SSWR-PIPE-UGND-N' -> SAN, 'M-DUCT-RETURN' -> RA, 'compressed air' -> CA,
    'C-WATR-PIPE' -> W), else None. An xref prefix ('x12626824- MMOD|') is dropped; a field that is itself a system
    name (CWS, CHWS) counts as it stands; 'SUPPLY' / 'RETURN' name air only on a duct layer."""
    if not layer:
        return None
    name = str(layer).split("|")[-1].upper()
    if "COMPRESSED AIR" in name:
        return "CA"
    toks = [t for t in re.split(r"[^A-Z0-9]+", name) if t]
    duct = any(t in ("DUCT", "HVAC", "DUCTWORK") for t in toks)
    for t in toks:
        if t in SYSTEMS and t not in AMBIGUOUS and len(t) >= 2:
            return t
    if any(t in ("WATR", "WATER", "WTR") for t in toks) and not any(t in ("STRM", "STORM") for t in toks):
        return "W"
    for words, system in LAYER_WORDS:
        if system in ("SA", "RA", "OA") and not duct:
            continue
        if any(t in words for t in toks):
            return system
    return None


SHEET_AIR_MIN = 3            # ...and that from at least this many tagged devices
DEVICE_TOUCH_PT = 2.0        # an air device's symbol this close to a duct's ink is on it


def _air_from_devices(page, nets) -> None:
    """A duct no label names (sized '16"x16"', no system along it) takes the system of the air devices drawn on it:
    their tags ('(SAV-4)', 'CD-8') go to the device symbols, small networks of their own touching the duct's faces
    (ITD M10's supply air valves), never to the duct. Only a network carrying a duct size, and only a device network
    a fraction of its length, so a pipe or a wall never takes a diffuser's system."""
    segs = page["segs"]
    devices = [n_ for n_ in nets if n_.get("system_source") == "air device tags"]
    if not devices:
        return
    owner = {s: n_ for n_ in devices for s in n_["segs"]}
    grid = _seg_grid(segs, list(owner), 16.0)
    for n_ in nets:
        if n_.get("system") or not any(lb.get("size") and lb["size"]["kind"] in ("rect", "round") for lb in n_["labels"]):
            continue
        votes = defaultdict(float)
        for s in n_["segs"]:
            for q in (segs[s][:2], segs[s][2:4]):
                for k in _near(grid, 16.0, q[0], q[1], DEVICE_TOUCH_PT):
                    dev = owner[k]
                    if dev is n_ or dev["length_pt"] > 0.25 * n_["length_pt"]:
                        continue
                    if _dist_point_seg(q[0], q[1], *segs[k][:4])[0] <= DEVICE_TOUCH_PT:
                        votes[dev["system"]] += 1.0
        if votes:
            n_["system"], n_["system_source"] = max(votes, key=votes.get), "air devices on it"
    # a sheet whose air devices all name one system (ITD M10: every tag a supply air valve, on branches off the trunk)
    # has only that air system: a sized duct still unnamed is it
    sheet = {d["system"] for d in devices if d.get("system")}
    if len(sheet) == 1 and len(devices) >= SHEET_AIR_MIN:
        (only,) = sheet
        for n_ in nets:
            if not n_.get("system") and any(lb.get("size") and lb["size"]["kind"] in ("rect", "round") for lb in n_["labels"]):
                n_["system"], n_["system_source"] = only, "the sheet's only air system"


SAME_LINETYPE_SHARE = 4     # the labelled runs are at least a quarter of their pen + linetype's networks


def _same_linetype(nets) -> None:
    """A network with no label of its own takes the system every labelled network in its pen AND linetype names, when
    at least two do and none names another: on that sheet the linetype is the system."""
    by = defaultdict(list)
    for n_ in nets:
        by[(n_["pen"], n_["linetype"])].append(n_)
    for group in by.values():
        named = {n_["system"] for n_ in group if n_.get("system")}
        if len(named) != 1 or sum(1 for n_ in group if n_.get("system")) < 2 or next(iter(named)) not in SYSTEMS:
            continue
        if sum(1 for n_ in group if n_.get("system")) * SAME_LINETYPE_SHARE < len(group):
            # two tagged runs in the sheet's main pen are not that pen's system: the fixtures, walls and every other
            # run drawn in it would take it (live 2026-12-04, a plumbing plan: 2 '3/4"CW' tags named 24 networks CW)
            continue
        (system,) = named
        for n_ in group:
            if not n_.get("system") and not n_.get("not_trade"):
                n_["system"], n_["system_source"] = system, "same linetype as the labelled runs"


LINE_ACROSS_WEIGHT = 4.0   # a tag off a run's line counts this many times its distance along the line


def _line_distance(p, a, b) -> float:
    """How far a tag at ``p`` is from the run a-b, the way a drafter writes them: a tag in the line or on its
    extension (in its label gap, past its end) is near however far along; one beside a parallel line is not."""
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    if L == 0:
        return math.hypot(p[0] - a[0], p[1] - a[1]) * LINE_ACROSS_WEIGHT
    ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
    t = (p[0] - a[0]) * ux + (p[1] - a[1]) * uy
    across = abs(-(p[0] - a[0]) * uy + (p[1] - a[1]) * ux)
    along = max(0.0, -t, t - L)
    return math.hypot(along, across * LINE_ACROSS_WEIGHT)


TAG_IN_LINE_PT = 8.0       # a tag this close across a run's line (in its label gap, or written along it)...
FOLLOW_TEE_TURN_DEG = 30.0      # ...and at a tee or wye it does not turn off its pipe more than this until every straight run is sized
FOLLOW_TURN_PT_PER_DEG = 4.0   # a size followed along its pipe: cost of turning off it, per degree (90 deg = 360 pt)
TAG_PAST_END_PT = 30.0     # ...and within this far past the edge's end is that line's own tag


def _followed_tags(n_: dict, tags: list) -> dict:
    """edge -> the sized tag of the line it is on, followed through the network the way a drafter writes it: a size
    and system hold along the pipe from their tag until the next tag, through elbows and tees, never jumping to the
    parallel pipe beside it (a plumbing plan: the 1"CW main, the 1/2"HW loop and the 3/4"CW branch joined at a
    crossing). Seeds: edges with a tag in their own line; every other edge takes the nearest seed along the pipe."""
    import heapq
    nodes, edges = n_["nodes"], n_["edges"]
    seeds = {}
    # a tag whose leader (or nearest stroke) was resolved to a pipe segment seeds that segment's edges first: a drafter's
    # leader tag ('1 1/2" W' with its arrow on the branch) sits off the pipe, past TAG_IN_LINE_PT, and read by its text
    # position alone it seeded nothing, so the branch took the main's size (field test 2026-12-04: 1-1/2" waste booked 4")
    by_seg = defaultdict(list)
    for k, (_u, _v, _L, ref) in enumerate(edges):
        if ref and ref[0] == "seg":
            by_seg[ref[1]].append(k)
    for lb in tags:
        if not (lb.get("leader") and lb.get("system")):
            # a tag read by its text position alone is placed by the in-line rule below; so is a bare size ('3"' by a
            # floor drain on a plumbing plan), which is the fixture's connection more often than the pipe its arrow lands on
            continue
        for k in by_seg.get(lb.get("seg"), ()):
            seeds.setdefault(k, lb)
    for k, (u, v, _L, _ref) in enumerate(edges):
        if k in seeds:
            continue
        a, b = nodes[u], nodes[v]
        Lk = math.hypot(b[0] - a[0], b[1] - a[1])
        if Lk == 0:
            continue
        ux, uy = (b[0] - a[0]) / Lk, (b[1] - a[1]) / Lk
        best = None
        for lb in tags:
            p = lb["at"]
            t = (p[0] - a[0]) * ux + (p[1] - a[1]) * uy
            across = abs(-(p[0] - a[0]) * uy + (p[1] - a[1]) * ux)
            along = max(0.0, -t, t - Lk)
            if across <= TAG_IN_LINE_PT and along <= TAG_PAST_END_PT and (best is None or (across, along) < best[0]):
                best = ((across, along), lb)
        if best:
            seeds[k] = best[1]
    if not seeds:
        return {}
    at = defaultdict(list)
    for k, (u, v, _L, _ref) in enumerate(edges):
        at[u].append(k)
        at[v].append(k)
    dist = {k: 0.0 for k in seeds}
    got = dict(seeds)
    def _dir(k, w):
        u, v = edges[k][0], edges[k][1]
        o = v if u == w else u
        dx, dy = nodes[o][0] - nodes[w][0], nodes[o][1] - nodes[w][1]
        L = math.hypot(dx, dy)
        return (dx / L, dy / L) if L > 0 else None

    def _turn(k, k2, w):
        # degrees the pipe turns going from edge k onto edge k2 at node w (0 = straight on)
        a, b = _dir(k, w), _dir(k2, w)
        if a is None or b is None:
            return 0.0
        c = max(-1.0, min(1.0, a[0] * b[0] + a[1] * b[1]))
        return 180.0 - math.degrees(math.acos(c))

    def _flood(tee_turns: bool, held=frozenset()):
        heap = [(dist[k], k) for k in got]
        heapq.heapify(heap)
        while heap:
            d, k = heapq.heappop(heap)
            if d > dist.get(k, math.inf):
                continue
            for w in edges[k][:2]:
                tee = len(at[w]) >= 3
                for k2 in at[w]:
                    if k2 in seeds or k2 == k or k2 in held:
                        continue
                    turn = _turn(k, k2, w)
                    if tee and not tee_turns and turn > FOLLOW_TEE_TURN_DEG:
                        # first pass: a size never turns off its pipe at a tee or wye, so a branch's tag stays on the
                        # branch and never runs out along the main (field test 2026-12-04: a 3" branch tag took the 4"
                        # building drain; a plumbing plan: the floor sink's 1-1/4" took the 4" SS main)
                        continue
                    # a size follows its pipe straight on before it turns: each degree turned costs
                    nd = d + edges[k2][2] + FOLLOW_TURN_PT_PER_DEG * turn
                    if nd < dist.get(k2, math.inf):
                        dist[k2], got[k2] = nd, got[k]
                        heapq.heappush(heap, (nd, k2))

    _flood(False)
    # second pass: an untagged branch takes the size of the pipe it leaves (a drop to a fixture drawn with no tag)
    first = frozenset(got)
    _flood(True, held=first)
    n_["_inherited_edges"] = [k for k in got if k not in first]
    return got


def _describe(page, n_):
    """System and sizes along the run. The run's own linetype label decides the system outright; tags beside it
    (often leader text for a neighbouring pipe) only vote when the run carries no label of its own."""
    segs = page["segs"]
    own, near, far, term, dev = (defaultdict(float), defaultdict(float), defaultdict(float), defaultdict(float),
                                 defaultdict(float))
    for lb in n_["labels"]:
        if lb.get("system") and not lb.get("note"):
            (own if lb["in_run"] else term if lb.get("terminal") else dev if lb.get("device") else far if lb.get("far")
             else near)[lb["system"]] += 1.0
    if any(lb.get("size") and size_key(lb["size"]).startswith("pipe:") for lb in n_["labels"]):
        term = {}                               # a run sized as pipe is not the duct an air device hangs on
    # a cleanout or drain tag ('FCO', 'FD-1') beside an unnamed run names it last, and only a run sized as pipe
    piped = any(lb.get("size") and size_key(lb["size"]).startswith("pipe:") for lb in n_["labels"])
    votes = own or near or far or term or (dev if piped else {})
    n_["system"] = max(votes, key=votes.get) if votes else None
    n_["system_source"] = ("linetype label" if own else "nearby tag" if near else "leader tag" if far
                           else "air device tags" if term else "plumbing device tags" if votes else None)
    if not n_["system"] and page.get("pens"):
        # no label names it: the CAD layer may (Berkeley M101's 'M-HVAC-EXHS-DUCT-N', Bryan SP25's 'C-WATR-PIPE')
        by_layer = layer_system(page["pens"][n_["pen"]].get("layer"))
        if by_layer:
            n_["system"], n_["system_source"] = by_layer, "layer name"
    n_["system_votes"] = dict(votes)
    # a tag naming another system ('2" SAN DN' beside the CW main) never sizes this run
    # ...but a supply and its return joined into one network (Potosi M105's (E) HWS / HWR pairs, tied at each branch)
    # are each sized by their own tags: any system this network was voted at the same footing counts
    # ...and a network that joins two systems' pipes at a crossing (a plumbing plan: the 1"CW main and the 1/2"HW
    # loop, one pen) is sized by every system written on it with its size, each edge by the tag on its own line
    multi = {lb["system"] for lb in n_["labels"] if lb.get("size") and lb.get("system") and not lb.get("note")
             and (lb.get("in_run") or (lb.get("d") or 99) <= RUN_NAME_D_PT * 3)}
    multi = multi if len(multi) > 1 else set()
    sized = [lb for lb in n_["labels"] if lb.get("size") and (not lb.get("system") or not n_["system"]
                                                              or lb["system"] == n_["system"] or lb["system"] in votes
                                                              or lb["system"] in multi)]
    by_size = defaultdict(float)
    edge_size = []
    detail = set(n_.get("detail_edges", ()))
    # a size holds along its pipe until the next tag (followed through the network) wherever the network carries
    # more than one system or size; the nearest tag by straight distance otherwise
    own_line = _followed_tags(n_, sized) if multi or len({size_key(lb["size"]) for lb in sized}) > 1 else {}
    if multi:
        n_["edge_system"] = [lb["system"] if lb and lb.get("system") else None
                             for lb in (own_line.get(k) for k in range(len(n_["edges"])))]
    for k_e, (u, v, L, _ref) in enumerate(n_["edges"]):
        key = "unsized"
        if k_e in own_line:
            key = size_key(own_line[k_e]["size"])
        elif sized:
            (ax, ay), (bx, by) = n_["nodes"][u], n_["nodes"][v]
            mx, my = (ax + bx) / 2, (ay + by) / 2
            lb = min(sized, key=lambda q: math.hypot(q["at"][0] - mx, q["at"][1] - my))
            key = size_key(lb["size"])
        edge_size.append(key)
        if k_e not in detail and _ref[0] != "gap":
            by_size[key] += L                     # what length_pt counts: no arrowheads, ticks, device detail
    n_["edge_size"] = edge_size
    n_["by_size_pt"] = dict(by_size)
    # the stretches no tag reaches along the pipe (a drop to a fixture turned off a tagged main) carry the main's size:
    # say so, so the estimator sizes them (field test 2026-12-04: WC drops booked at the 4" main's size)
    inh = defaultdict(float)
    inherited = n_.pop("_inherited_edges", ())
    for k_e in inherited if own_line else ():
        u, v, L, ref = n_["edges"][k_e]
        if k_e not in detail and ref[0] != "gap":
            inh[edge_size[k_e]] += L
    n_["inherited_size_pt"] = dict(inh)


PALETTE = [(0.85, 0.1, 0.1), (0.0, 0.45, 0.85), (0.0, 0.6, 0.25), (0.8, 0.45, 0.0), (0.55, 0.15, 0.7),
           (0.0, 0.6, 0.65), (0.75, 0.1, 0.5), (0.45, 0.45, 0.0), (0.2, 0.2, 0.2), (1.0, 0.3, 0.6),
           (0.3, 0.75, 1.0), (0.6, 0.35, 0.1)]


def render(pdf_path: Path, page_no: int, page: dict, nets: list[dict], *, crop=None, px: int = 1600,
           numbered=None) -> bytes:
    """The sheet with each network burnt on in its own colour and its NUMBER at its longest segment — what the
    model reads to say "3 and 7 are cold water". ``numbered`` limits the labels (all of ``nets`` by default)."""
    doc = pdfdoc.open_pdf(str(pdf_path))
    try:
        pg = doc[page_no]
        W, H = pg.rect.width, pg.rect.height
        m = pg.derotation_matrix if pg.rotation else None
        x0, y0, x1, y1 = crop or (0, 0, 1, 1)
        clip = pdfdoc.Rect(x0 * W, y0 * H, x1 * W, y1 * H)
        span = max(clip.width, clip.height)
        width = max(0.9, span / 500)

        def P(x, y):
            p = pdfdoc.Point(x, y)
            return p * m if m else p

        segs = page["segs"]
        for k, n_ in enumerate(nets):
            col = PALETTE[k % len(PALETTE)]
            sh = pg.new_shape()
            for s in n_["segs"]:
                a, b = segs[s][:2], segs[s][2:4]
                sh.draw_line(P(*a), P(*b))
            sh.finish(color=col, width=width, stroke_opacity=0.85, closePath=False)
            sh.commit()
            if n_["gaps"]:
                # a bridged gap (a dash space, a label, a crossing) is not drawn ink: dotted and thin, so the picture
                # never shows a line where the sheet has none
                sh = pg.new_shape()
                for a, b, _g, _k in n_["gaps"]:
                    sh.draw_line(P(*a), P(*b))
                d = max(0.8, width)
                sh.finish(color=col, width=width * 0.5, stroke_opacity=0.7, closePath=False, dashes=f"[{d:g} {2 * d:g}] 0")
                sh.commit()
        placed: list = []
        # the places a measured end can land (every drawn network's ends, tees, turns): numbers keep off them
        hot = [n_["nodes"][v] for n_ in nets for v in n_.get("stops", ())
               if clip.x0 <= n_["nodes"][v][0] <= clip.x1 and clip.y0 <= n_["nodes"][v][1] <= clip.y1]
        for k, n_ in enumerate(nets):
            if numbered is not None and n_["id"] not in numbered:
                continue
            col = PALETTE[k % len(PALETTE)]
            size = max(6.0, span / 70)
            label = str(n_["id"])
            r = size * (0.45 + 0.3 * len(label))
            # the number on the network's longest strokes inside the picture, never on another's number: the
            # first spot along them, in order of length, clear of the numbers already placed
            inside = sorted((s for s in n_["segs"] if clip.x0 + r <= (segs[s][0] + segs[s][2]) / 2 <= clip.x1 - r
                             and clip.y0 + r <= (segs[s][1] + segs[s][3]) / 2 <= clip.y1 - r),
                            key=lambda s: -math.hypot(segs[s][2] - segs[s][0], segs[s][3] - segs[s][1]))
            if inside:
                # of the strokes nearly as long as the longest, the one nearest the middle of the picture first
                top = math.hypot(segs[inside[0]][2] - segs[inside[0]][0], segs[inside[0]][3] - segs[inside[0]][1])
                mid_x, mid_y = (clip.x0 + clip.x1) / 2, (clip.y0 + clip.y1) / 2
                long_ = [s for s in inside if math.hypot(segs[s][2] - segs[s][0], segs[s][3] - segs[s][1]) >= 0.7 * top]
                long_.sort(key=lambda s: math.hypot((segs[s][0] + segs[s][2]) / 2 - mid_x, (segs[s][1] + segs[s][3]) / 2 - mid_y))
                inside = long_ + [s for s in inside if s not in set(long_)]
            if not inside:
                continue
            # beside the line, never on it: a number drawn over an end, a tee or a fitting hides the very place the
            # model has to look at (agent evaluation 2026-10-22, three reports); a short tick ties it to its line
            spot = None
            for s_ in inside[:40]:
                ax_, ay_, bx_, by_ = segs[s_][:4]
                L_ = math.hypot(bx_ - ax_, by_ - ay_) or 1.0
                nx_, ny_ = -(by_ - ay_) / L_, (bx_ - ax_) / L_
                for f in (0.5, 0.3, 0.7):
                    qx, qy = ax_ + (bx_ - ax_) * f, ay_ + (by_ - ay_) * f
                    for sgn in (1, -1):
                        cx_, cy_ = qx + sgn * nx_ * 1.9 * r, qy + sgn * ny_ * 1.9 * r
                        if not (clip.x0 + r <= cx_ <= clip.x1 - r and clip.y0 + r <= cy_ <= clip.y1 - r):
                            continue
                        if any(math.hypot(cx_ - px_, cy_ - py_) <= 2.2 * max(r, pr) for px_, py_, pr in placed):
                            continue
                        if any(math.hypot(cx_ - sx, cy_ - sy) <= 1.4 * r for sx, sy in hot):
                            continue
                        spot, foot = (cx_, cy_), (qx, qy)
                        break
                    if spot:
                        break
                if spot:
                    break
            if spot is None:
                s_ = inside[0]
                spot = ((segs[s_][0] + segs[s_][2]) / 2, (segs[s_][1] + segs[s_][3]) / 2)
                foot = None
            cx, cy = spot
            placed.append((cx, cy, r))
            sh = pg.new_shape()
            if foot is not None:
                sh.draw_line(P(*foot), P(cx, cy))
                sh.finish(color=col, width=width, closePath=False)
                sh.commit()
                sh = pg.new_shape()
            sh.draw_circle(P(cx, cy), r)
            sh.finish(color=col, fill=(1, 1, 1), width=width)
            sh.commit()
            at = pdfdoc.Point(cx - size * 0.3 * len(label), cy + size * 0.35)
            pg.insert_text(at * m if m else at, label, fontsize=size, fontname="hebo", color=col, rotate=pg.rotation)
        zoom = px / max(span, 1.0)
        pix = pg.get_pixmap(matrix=pdfdoc.Matrix(zoom, zoom), clip=clip)
        return pix.tobytes("png")
    finally:
        doc.close()


@functools.lru_cache(maxsize=4)
def _sheet_cached(path_str: str, page_no: int, mtime_ns: int) -> dict:
    page = _read_cached(path_str, page_no, mtime_ns)
    return {"page": page, "networks": networks(page, legend=_set_legend_cached(path_str, mtime_ns))["networks"]}


def sheet_networks(pdf_path: Path, page_no: int, cache_dir: Path | None = None) -> dict:
    """The page and its numbered networks, cached on mtime: a list call, an image call and the measure call that
    follow one another number the networks identically and walk the sheet once. ``cache_dir``: kept on disk there
    too, so a full sheet read once (76 s for Hartford M101) is not read again after a restart."""
    pdf_path = Path(pdf_path)
    st = pdf_path.stat()
    if cache_dir is None:
        return _sheet_cached(str(pdf_path), page_no, st.st_mtime_ns)
    return _sheet_on_disk(str(pdf_path), page_no, st.st_mtime_ns, st.st_size, str(cache_dir))


# The network reading rules' version, set by hand: bump it when a change to how a sheet's networks are read (here,
# pdfdoc's extraction or shx_text) should read every cached sheet again. Not a hash of the source files: any edit to
# them (even a comment) threw away every systems sheet's walk on deploy (latency audit 2026-10-27).
RULES_VERSION = "2026-12-04-8"


def _code_version() -> str:
    """the reading rules' version (RULES_VERSION): a sheet cached under other rules is read again"""
    return RULES_VERSION


@functools.lru_cache(maxsize=4)
def _sheet_on_disk(path_str: str, page_no: int, mtime_ns: int, size: int, cache_dir: str) -> dict:
    import hashlib
    import os
    import pickle
    import tempfile
    key = hashlib.sha256(f"{Path(path_str).name}|{page_no}|{mtime_ns}|{size}|{_code_version()}".encode()).hexdigest()[:32]
    f = Path(cache_dir) / f"{key}.pickle"
    try:
        with open(f, "rb") as fh:
            return pickle.load(fh)
    except Exception:                              # missing, half-written or from another Python: read the sheet
        pass
    got = _sheet_cached(path_str, page_no, mtime_ns)
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=f.parent, suffix=".tmp")
        with os.fdopen(fd, "wb") as fh:
            pickle.dump(got, fh, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, f)
        for old in sorted(f.parent.glob("*.pickle"), key=lambda q: q.stat().st_mtime)[:-64]:
            old.unlink(missing_ok=True)            # the 64 latest sheets are kept
    except OSError:
        pass                                       # a read-only disk: the sheet is still answered
    return got


def _collinear(a, b, c, tol=0.15) -> bool:
    """b lies on the straight line a -> c (within tol pt) and between them"""
    d, t = _dist_point_seg(b[0], b[1], a[0], a[1], c[0], c[1])
    return d <= tol and 0.0 < t < 1.0


def runs(net: dict, edge_ids=None) -> list[dict]:
    """The chosen part of a network as straight-through RUNS: each run goes from one stop (an end, a tee, a size
    change) to the next, so a branched main becomes the main and each branch, every run one size. A device's own
    outline is crossed straight (box to box), never walked around."""
    nodes, sizes = list(net["nodes"]), list(net.get("edge_size") or ["unsized"] * len(net["edges"]))
    edges = list(net["edges"])
    systems = list(net.get("edge_system") or [None] * len(edges))
    keep = (set(range(len(edges))) if edge_ids is None else set(edge_ids)) - set(net.get("detail_edges", ()))
    # a device a run passes through is crossed straight between where the runs meet it (box to box); its outline is
    # never walked, and a device a run only ends at adds nothing
    by_dev = defaultdict(set)
    for k in keep:
        if edges[k][3][0] == "sym":
            by_dev[edges[k][3][1]].add(k)
    if by_dev:
        plain_at = defaultdict(int)
        for k in keep:
            if edges[k][3][0] != "sym":
                plain_at[edges[k][0]] += 1
                plain_at[edges[k][1]] += 1
        for dev, ks in by_dev.items():
            keep -= ks
            vs = {v for k in ks for v in edges[k][:2]}
            entries = sorted(v for v in vs if plain_at[v])
            size = next((sizes[k] for k in ks), "unsized")
            if len(entries) == 2:
                (ax, ay), (bx, by) = nodes[entries[0]], nodes[entries[1]]
                edges.append((entries[0], entries[1], math.hypot(bx - ax, by - ay), ("cross", dev)))
                sizes.append(size)
                systems.append(None)
                keep.add(len(edges) - 1)
            elif len(entries) > 2:
                cx = sum(nodes[v][0] for v in vs) / len(vs)
                cy = sum(nodes[v][1] for v in vs) / len(vs)
                nodes.append((cx, cy))
                c = len(nodes) - 1
                for v in entries:
                    edges.append((v, c, math.hypot(nodes[v][0] - cx, nodes[v][1] - cy), ("cross", dev)))
                    sizes.append(size)
                    systems.append(None)
                    keep.add(len(edges) - 1)
    adj = defaultdict(list)
    for k in keep:
        u, v, _L, _r = edges[k]
        if u != v:
            adj[u].append(k)
            adj[v].append(k)

    def other(k, v):
        u, w = edges[k][0], edges[k][1]
        return w if u == v else u

    def is_stop(v, k_in):
        if len(adj[v]) != 2:
            return True
        k_out = adj[v][0] if adj[v][1] == k_in else adj[v][1]
        return sizes[k_out] != sizes[k_in] or (systems[k_out] or systems[k_in]) and systems[k_out] != systems[k_in]

    seen = set()
    out = []

    def walk(v0, k0):
        pts, v, k, length = [nodes[v0]], v0, k0, 0.0
        size = sizes[k0]
        by_sys = defaultdict(float)
        while True:
            seen.add(k)
            if systems[k]:
                by_sys[systems[k]] += edges[k][2]
            w = other(k, v)
            nxt = None
            if not is_stop(w, k):
                nxt = adj[w][0] if adj[w][1] == k else adj[w][1]
            length += edges[k][2]
            if len(pts) >= 2 and _collinear(pts[-2], pts[-1], nodes[w]):
                pts[-1] = nodes[w]                # one straight stretch is one leg, however many dashes drew it
            else:
                pts.append(nodes[w])
            if nxt is None or nxt in seen:
                break
            v, k = w, nxt
        return {"points": pts, "length_pt": length, "size": size,
                **({"system": max(by_sys, key=by_sys.get)} if by_sys else {})}

    for v in list(adj):
        for k in adj[v]:
            if k not in seen and (len(adj[v]) != 2 or is_stop(v, k)):
                out.append(walk(v, k))
    for k in sorted(keep):                       # closed loops with no stop on them
        if k not in seen and edges[k][0] != edges[k][1]:
            out.append(walk(edges[k][0], k))
    return [r for r in out if r["length_pt"] > 0]


VERTICAL = re.compile(r"\b(UP|DN|DOWN|RISER|RISE|DROP|RISES|DROPS)\b", re.I)
HEIGHT = re.compile(r"(\d{1,3})\s*['’]\s*-?\s*(\d{1,2})?\s*(?:\"|”|″)?")
END_STOP_PT = 5.5          # ...and a loose end left a drafting gap this wide short of it still stops there (Bullhead
                           # P1.01's waste at its cleanout, Merriam P1.1's gas at its heater outlines: 3-5 pt short)
END_INK_PT = 3.0           # a loose end this close to other drawn ink stops ON something (a fixture, equipment)
VERTICAL_TAG_PT = 36.0     # an UP/DN tag this close to an end or tee marks a vertical there


def _page_index(page: dict) -> dict:
    """Spatial helpers over the whole page, built once: every segment, and every tag phrase."""
    idx = page.get("_index")
    if idx is None:
        segs = page["segs"]
        idx = page["_index"] = {"segs": _seg_grid(segs, range(len(segs)), 16.0),
                                "phrases": [p for p in _phrases(_merged_words(page["words"]))
                                            if VERTICAL.search(" ".join(w[4] for w in p))]}
    return idx


def _systems_of(token: str) -> list[str] | None:
    """'CW' -> [CW]; 'HW/CW' -> [HW, CW] (one tag naming two systems); 'CHWS/R' -> [CHWS] (supply and return
    named together reads as the first)"""
    one = _system_word(token)
    if one:
        return [one]
    parts = [p for p in re.sub(r"[^A-Z0-9/]", "", token.upper()).split("/") if p]
    named = [p for p in parts if p in SYSTEMS and p not in AMBIGUOUS]
    return named or None


def _height_ft(text: str):
    """'UP TO 10'-6"' -> 10.5; a bare size like 3/4" never reads as a height"""
    m = HEIGHT.search(text)
    if not m or "'" not in text and "’" not in text:
        return None
    return int(m.group(1)) + (int(m.group(2)) / 12.0 if m.group(2) else 0.0)


def ends_and_verticals(page: dict, net: dict, node_ids) -> dict:
    """For the stops of a picked run: each loose end is 'at_ink' (it stops on a fixture, equipment or a wall drawn
    in another pen), 'at_device' (on the run's own round symbol: a riser or turn-down circle), 'vertical' (an UP /
    DN / RISER tag beside it) or 'open' (nothing drawn there: a piece is
    probably missing); each tagged end or tee is a vertical with the tag's system, size and any height it states."""
    idx = _page_index(page)
    segs = page["segs"]
    own = set(net["segs"]) | set(net.get("symbol_segs", ()))
    loose = set(net.get("loose_nodes", ()))
    tees = set(net.get("tee_nodes", ()))
    rings = device_centres(net, page)
    ends, verticals = [], []
    for v in node_ids:
        if v not in loose and v not in tees:
            continue
        x, y = net["nodes"][v]
        tag = None
        for ph in idx["phrases"]:
            x0 = min(w[0] for w in ph)
            y0 = min(w[1] for w in ph)
            x1 = max(w[2] for w in ph)
            y1 = max(w[3] for w in ph)
            dx = max(x0 - x, 0.0, x - x1)
            dy = max(y0 - y, 0.0, y - y1)
            d = math.hypot(dx, dy)
            if d <= VERTICAL_TAG_PT and (tag is None or d < tag[0]):
                tag = (d, " ".join(w[4] for w in ph), (round((x0 + x1) / 2, 1), round((y0 + y1) / 2, 1)))
        if tag:
            text = tag[1]
            toks = text.split()
            size = next((s for s in (_parse_size(t) for t in _join_fractions(toks)) if s), None)
            systems = next((s for s in (_systems_of(t) for t in toks) if s), [None])
            direction = "down" if re.search(r"\b(DN|DOWN|DROPS?)\b", text, re.I) else "up"
            for system in systems:                 # '3/4" HW/CW UP' is a riser of each
                verticals.append({"node": v, "at": (x, y), "tag": text, "tag_at": tag[2], "tag_d": tag[0],
                                  "direction": direction, "system": system,
                                  "size": size_key(size) if size else None, "height_ft": _height_ft(text)})
        if v in loose:
            kind = "vertical" if tag else None
            if kind is None and any(math.hypot(cx - x, cy - y) <= r + END_INK_PT for cx, cy, r in rings):
                # the run's own round symbol at its end - a riser or turn-down circle, a fixture's connection (ULL
                # P-130's CW riser, Merriam P1.1's turn-down at IR-10): it ends there, nothing missing
                kind = "at_device"
            if kind is None:
                for s in _near(idx["segs"], 16.0, x, y, END_STOP_PT):
                    if s in own:
                        continue
                    d, _t = _dist_point_seg(x, y, *segs[s][:4])
                    if d <= END_STOP_PT:
                        kind = "at_ink"
                        break
            ends.append({"node": v, "at": (x, y), "kind": kind or "open"})
    # a tag set off the run with a leader to its drop (Mascotte P-401's '1'' DCW DOWN', 50-76 pt from any end or tee):
    # the vertical is where the leader lands on the run, at the nearest stop there
    used = {v_["tag_at"] for v_ in verticals}
    own_segs = [segs[k] for k in net["segs"]]
    for ph in idx["phrases"]:
        box = (min(w[0] for w in ph), min(w[1] for w in ph), max(w[2] for w in ph), max(w[3] for w in ph))
        at = (round((box[0] + box[2]) / 2, 1), round((box[1] + box[3]) / 2, 1))
        if at in used or not any(_dist_point_seg(at[0], at[1], *sg[:4])[0] <= LEADER_MAX_PT for sg in own_segs):
            continue
        tip = _leader_tip(page, box, own)
        if tip is None or not any(_dist_point_seg(tip[0], tip[1], *sg[:4])[0] <= LEADER_TOUCH_PT for sg in own_segs):
            continue
        near_v = min(range(len(net["nodes"])), key=lambda v: math.hypot(net["nodes"][v][0] - tip[0],
                                                                         net["nodes"][v][1] - tip[1]))
        node_at = net["nodes"][near_v]
        if math.hypot(node_at[0] - tip[0], node_at[1] - tip[1]) > LEADER_STOP_PT:
            near_v, node_at = None, tip
        text = " ".join(w[4] for w in ph)
        toks = text.split()
        size = next((s_ for s_ in (_parse_size(t) for t in _join_fractions(toks)) if s_), None)
        systems = next((s_ for s_ in (_systems_of(t) for t in toks) if s_), [None])
        direction = "down" if re.search(r"\b(DN|DOWN|DROPS?)\b", text, re.I) else "up"
        for system in systems:
            verticals.append({"node": near_v, "at": tuple(node_at), "tag": text, "tag_at": at, "tag_d": 0.0,
                              "direction": direction, "system": system, "size": size_key(size) if size else None,
                              "height_ft": _height_ft(text), "by_leader": True})
    return {"ends": ends, "verticals": verticals}


LEADER_STOP_PT = 12.0        # a leader's tip this close to a stop names that stop


def _leader_tip(page, box, own) -> tuple | None:
    """the far end of a leader leaving a tag's text: strokes of any pen but the run's own, the first with an end
    within LEADER_TEXT_PT of the text box, each next one starting where the last ended (Mascotte P-401's DOWN tags: a
    short tail off the text, then a slant to the arrowhead), the tip at least BARE_LEADER_MIN_PT from the text"""
    import numpy as np
    if "_segs_np" not in page:
        page["_segs_np"] = np.array([q[:4] for q in page["segs"]], dtype=float).reshape(-1, 4)
    a = page["_segs_np"]

    def off(x, y):
        return np.hypot(np.maximum(np.maximum(box[0] - x, 0), x - box[2]), np.maximum(np.maximum(box[1] - y, 0), y - box[3]))
    L = np.hypot(a[:, 2] - a[:, 0], a[:, 3] - a[:, 1])
    o0, o1 = off(a[:, 0], a[:, 1]), off(a[:, 2], a[:, 3])
    pad = LEADER_TEXT_PT
    cand = np.flatnonzero((L >= 2.0) & (L <= LEADER_MAX_PT) & (((o0 <= pad) & (o1 > o0 + 1.0)) | ((o1 <= pad) & (o0 > o1 + 1.0))))
    best = None
    for k in cand:
        k = int(k)
        if k in own:
            continue
        tip = (a[k, 2], a[k, 3]) if o0[k] < o1[k] else (a[k, 0], a[k, 1])
        seen = {k}
        for _ in range(LEADER_PIECES - 1):
            d0 = np.hypot(a[:, 0] - tip[0], a[:, 1] - tip[1])
            d1 = np.hypot(a[:, 2] - tip[0], a[:, 3] - tip[1])
            nxt = [int(j) for j in np.flatnonzero(((d0 <= 1.0) | (d1 <= 1.0)) & (L >= 2.0) & (L <= LEADER_MAX_PT))
                   if int(j) not in seen and int(j) not in own]
            if len(nxt) != 1:
                break                              # none, or a fork (an arrowhead's sides): the leader ends here
            j = nxt[0]
            seen.add(j)
            tip = (a[j, 2], a[j, 3]) if d0[j] <= 1.0 else (a[j, 0], a[j, 1])
        reach = float(off(np.array([tip[0]]), np.array([tip[1]]))[0])
        if reach >= BARE_LEADER_MIN_PT and (best is None or reach > best[0]):
            best = (reach, (float(tip[0]), float(tip[1])))
    return best[1] if best else None


LEADER_PIECES = 4            # a leader is a few strokes at most (a tail and a slant)


BAND_ELBOW_LEG_X = 6.0      # a leg round an elbow is this many duct widths long at most


def _between_faces(page, a, b, width: float) -> bool:
    """the straight a-b runs down a duct of about ``width``: at points along it, ink parallel to it lies on both sides
    at about half the width (the elbow's own faces, in any pen)"""
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    if L < 0.5:
        return True
    ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
    grid = page.get("_all_grid")
    if grid is None:
        grid = page["_all_grid"] = _seg_grid(page["segs"], range(len(page["segs"])), 16.0)
    half, ok, n = width / 2, 0, 0
    for f in (0.25, 0.5, 0.75):
        x, y = a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
        sides = set()
        for k in _near(grid, 16.0, x, y, half * 1.4 + 1):
            x0, y0, x1, y1 = page["segs"][k][:4]
            Ls = math.hypot(x1 - x0, y1 - y0)
            if Ls == 0 or abs(ux * (y1 - y0) - uy * (x1 - x0)) / Ls > BAND_PARALLEL:
                continue
            d, t = _dist_point_seg(x, y, x0, y0, x1, y1)
            if 0 <= t <= 1 and abs(d - half) <= max(1.0, 0.3 * half):
                sides.add(1 if (x0 - x) * -uy + (y0 - y) * ux > 0 else -1)
        n += 1
        ok += len(sides) == 2
    return ok >= 2


THROUGH_FITTING_FT = 3.0     # through_fitting: an end carried on this far, straight, across any pen's ink


def _inked(page: dict, a, b, reach: float = 1.5) -> bool:
    """every point of the straight a-b lies within ``reach`` of drawn ink in any pen (a fitting, a cleanout box or a
    tap drawn in its own pen or as a symbol the run's network does not hold)"""
    grid = page.get("_all_grid")
    if grid is None:
        grid = page["_all_grid"] = _seg_grid(page["segs"], range(len(page["segs"])), 16.0)
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    n = max(2, int(L / 1.5) + 1)
    for i in range(n + 1):
        x, y = a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n
        if not any(_dist_point_seg(x, y, *page["segs"][k][:4])[0] <= reach for k in _near(grid, 16.0, x, y, reach + 1)):
            return False
    return True


def _carry_through(page: dict, end, prev, q, ft_per_pt) -> bool:
    """an end carried on to the named point q: straight ahead of the run's last stretch prev->end, no farther than
    THROUGH_FITTING_FT, and inked all the way"""
    d = math.hypot(q[0] - end[0], q[1] - end[1])
    if d < 1.0 or not ft_per_pt or d * ft_per_pt > THROUGH_FITTING_FT:
        return False
    L = math.hypot(end[0] - prev[0], end[1] - prev[1])
    if L > 0 and ((end[0] - prev[0]) * (q[0] - end[0]) + (end[1] - prev[1]) * (q[1] - end[1])) / (L * d) < 0.9:
        return False
    return _inked(page, end, q)


TEE_GAP_PT = 12.0           # a branch's end this near the main it tees into (a wye glyph, a drafted break)
TEE_NAMED_PT = 2.5          # ...and named on that main's ink: carried on to the main's centreline


def _tee_onto_main(net: dict, page: dict, end, prev, q, ft_per_pt):
    """a branch whose walk stops short of the main it tees into (its line ends at a wye glyph, Set E P1.00's 2" W),
    named on the main: the point where the branch, carried straight on, meets the main's centreline. Only onto the
    network's own ink, at least 45 degrees across it, no farther than THROUGH_FITTING_FT and inked all the way.
    -> point or None"""
    if not ft_per_pt or math.hypot(q[0] - end[0], q[1] - end[1]) <= TEE_NAMED_PT:
        return None
    L = math.hypot(end[0] - prev[0], end[1] - prev[1])
    if L <= 0:
        return None
    nodes = net["nodes"]
    ux, uy = (end[0] - prev[0]) / L, (end[1] - prev[1]) / L
    best = None
    for u, v, _L, r in net["edges"]:
        if r[0] != "seg":
            continue
        (ax, ay), (bx, by) = nodes[u], nodes[v]
        if _dist_point_seg(q[0], q[1], ax, ay, bx, by)[0] > TEE_NAMED_PT:
            continue
        ex, ey = bx - ax, by - ay
        le = math.hypot(ex, ey)
        if le <= 0 or abs(ux * ex + uy * ey) / le > math.cos(math.radians(45)):
            continue                               # along the branch, not across it: no tee
        den = ux * ey - uy * ex
        ahead = ((ax - end[0]) * ey - (ay - end[1]) * ex) / den
        t = ((ax - end[0]) * uy - (ay - end[1]) * ux) / den
        if 0.5 < ahead <= TEE_GAP_PT and ahead * ft_per_pt <= THROUGH_FITTING_FT and -0.02 <= t <= 1.02 and \
                (best is None or ahead < best[0]):
            best = (ahead, (end[0] + ux * ahead, end[1] + uy * ahead))
    if best and _inked(page, end, best[1]):
        return best[1]
    return None


def device_centres(net: dict, page: dict) -> list[tuple]:
    """the centres of the round device symbols drawn on a network (a riser or pipe-up circle, a cleanout, a drop):
    [(x, y, r)]. A run "to the riser" ends at its centre, though its ink stops at the ring"""
    by = defaultdict(list)
    sym = page.get("seg_symbol") or {}
    for s_ in net.get("symbol_segs", ()):
        by[sym.get(s_)].append(page["segs"][s_][:4])
    out = []
    for sid, lines in by.items():
        if sid is None or len(lines) < 4:
            continue
        xs = [v for l in lines for v in (l[0], l[2])]
        ys = [v for l in lines for v in (l[1], l[3])]
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        if w < RING_MIN_PT or h < RING_MIN_PT or not 0.75 <= w / h <= 1.33:
            continue
        cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
        r = (w + h) / 4
        dev = [abs(math.hypot(x - cx, y - cy) - r) for l in lines for x, y in ((l[0], l[1]), (l[2], l[3]))]
        if max(dev) <= 0.25 * r + 0.3:              # its points all on one circle: round, not a box or a valve
            out.append((cx, cy, r))
    # a ring drawn as many tiny strokes, each its own symbol or a short piece of the run (IL SPS M2PB.2's "4\" LPC UP"
    # riser: 20 pieces of 0.5-3.5 pt, none a symbol of four): the short strokes chained end to end, tested round
    short = [page["segs"][s_][:4] for s_ in net.get("symbol_segs", ())]
    short += [page["segs"][e[3][1]][:4] for e in net["edges"] if e[3][0] == "seg" and e[2] <= RING_PIECE_PT]
    for c in _rings(short):
        if not any(math.hypot(c[0] - o[0], c[1] - o[1]) < c[2] for o in out):
            out.append(c)
    return out


def _rings(short: list) -> list[tuple]:
    """[(cx, cy, r)]: the round rings among short strokes, chained end to end and fitted"""
    out = []
    if len(short) < RING_MIN_PIECES:
        return out
    parent = list(range(len(short)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    ends = defaultdict(list)                # a ring's pieces share their ends exactly; a tick 0.5 pt off is not one
    for i, (x0, y0, x1, y1) in enumerate(short):
        for x, y in ((x0, y0), (x1, y1)):
            ends[(round(x / 0.1), round(y / 0.1))].append(i)
    for ids in ends.values():
        for j in ids:
            parent[root(j)] = root(ids[0])
    groups = defaultdict(list)
    for i in range(len(short)):
        groups[root(i)].append(short[i])
    for lines in groups.values():
        if len(lines) < RING_MIN_PIECES:
            continue
        xs = [v for l in lines for v in (l[0], l[2])]
        ys = [v for l in lines for v in (l[1], l[3])]
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        if w < RING_MIN_PT or h < RING_MIN_PT or not 0.75 <= w / h <= 1.33:
            continue
        pts = [(x, y) for l in lines for x, y in ((l[0], l[1]), (l[2], l[3]))]
        whole = len(pts)
        fit = _circle_fit(pts)
        for _ in range(2):                  # the run's stub at the ring's edge is no part of it: fit again without it
            if fit is None:
                break
            cx, cy, r = fit
            keep = [p_ for p_ in pts if abs(math.hypot(p_[0] - cx, p_[1] - cy) - r) <= 0.15 * r + 0.2]
            if len(keep) < whole * RING_KEEP:       # an elbow's outline (two arcs and a joint line) is no ring
                fit = None
                break
            pts, fit = keep, _circle_fit(keep)
        if fit is None or fit[2] < RING_MIN_PT / 2 or any(math.hypot(fit[0] - o[0], fit[1] - o[1]) < fit[2] for o in out):
            continue
        cx, cy, r = fit
        # round nearly all the way (open only where the pipe enters it: Jeffcity FP111's take-off, 93 degrees): its
        # points over three quarters of the way round, never one arc of a bend
        if len({int(math.degrees(math.atan2(y - cy, x - cx)) % 360 // 45) for x, y in pts}) >= 6:
            out.append((cx, cy, r))
    return out


def rings_at(page: dict, nets: list[dict], x: float, y: float, reach: float) -> list[tuple]:
    """device circles of any network within ``reach`` pt of (x, y): a take-off or cleanout circle drawn in another pen
    than the run that meets it (Jeffcity FP111's 4\" FP-W take-off, Bldg 5406 P-102's FS1)"""
    out = []
    for n_ in nets or ():
        b = n_.get("bbox")
        if b and not (b[0] - reach <= x <= b[2] + reach and b[1] - reach <= y <= b[3] + reach):
            continue
        out += [c for c in device_centres(n_, page) if math.hypot(c[0] - x, c[1] - y) <= reach + c[2]]
    # ...or in a pen too slight to make a network at all: the sheet's own short strokes round the point
    import numpy as np
    if "_segs_np" not in page:
        page["_segs_np"] = np.array([q[:4] for q in page["segs"]], dtype=float).reshape(-1, 4)
    a = page["_segs_np"]
    box = RING_SEARCH_PT + reach
    m = (np.abs(a[:, 0] - x) <= box) & (np.abs(a[:, 1] - y) <= box) & \
        (np.hypot(a[:, 2] - a[:, 0], a[:, 3] - a[:, 1]) <= RING_PIECE_PT)
    for c in _rings(a[m].tolist()):
        if math.hypot(c[0] - x, c[1] - y) <= reach + c[2] and not any(math.hypot(c[0] - o[0], c[1] - o[1]) < c[2] for o in out):
            out.append(c)
    return out


RING_SEARCH_PT = 12.0        # strokes this near a run's end are searched for the ring it meets


def _circle_fit(pts):
    """(cx, cy, r) through points by least squares (Kasa's algebraic fit), or None"""
    import numpy as np
    if len(pts) < 3:
        return None
    a = np.array(pts, dtype=float)
    A = np.c_[2 * a, np.ones(len(a))]
    try:
        (cx, cy, c), *_ = np.linalg.lstsq(A, (a ** 2).sum(1), rcond=None)
    except np.linalg.LinAlgError:
        return None
    r2 = c + cx * cx + cy * cy
    return (float(cx), float(cy), float(math.sqrt(r2))) if r2 > 0 else None


ELBOW_MERGE_PT = 6.0         # a bend's chord turns this close together are one elbow
RING_MIN_PT = 1.0            # a ring at least this across (Bldg 5406 P-102's floor sink: 1.4 pt at 1/16")
NAMED_CENTRE_PT = 0.6       # a named end this close to a ring's centre is named at that centre
RING_KEEP = 0.8              # a ring's fit keeps this share of its strokes' ends (VA Durham M401's elbow: under half)
RING_PIECE_PT = 4.0          # a run piece this short can be part of a ring drawn in pieces
RING_MIN_PIECES = 8          # ...and a ring has at least this many


RUN_END_TAG_PT = 30.0      # a tag in a run's own line this far past its end names it (its label gap)
RUN_NAME_MIN = 2           # ...and only a system tagged at least this often on the network
RUN_NAME_D_PT = 6.0        # a system tag this close to its network's ink names the stretch of ink it sits on


def run_system(net: dict, pts: list, systems=None, segs=None) -> str | None:
    """The system of one run of a network that carries several (Mascotte P401's double-line DCW, DHW and DHR all
    in one pen, one network): the tags sitting on this run's own ink, or whose leader lands on it (Potosi M105's
    '(E) 4" HWS' / '(E) 4" HWR' pair, each leader on its own pipe), by count. None when none does."""
    votes = defaultdict(float)
    pairs = list(zip(pts, pts[1:]))

    def on_run(x, y, tol):
        return any(_dist_point_seg(x, y, a[0], a[1], b[0], b[1])[0] <= tol for a, b in pairs)
    for lb in net.get("labels", ()):
        if not lb.get("system") or lb.get("note") or lb.get("far") or lb.get("terminal") or lb.get("device"):
            continue
        if systems is not None and lb["system"] not in systems:
            continue
        d = lb.get("d", 0.0) or 0.0
        x, y = lb["at"]
        # in the run's own line past its end: the label gap the run stops at (a plumbing plan's '1"CW', its main
        # broken for the text and read as two networks either side)
        in_line = bool(lb.get("size")) and pairs and any(_line_distance((x, y), a, b) <= RUN_END_TAG_PT
                                                         for a, b in (pairs[:1] + pairs[-1:]))
        if d > RUN_NAME_D_PT and not in_line:
            continue
        hit = on_run(x, y, d + 1.5) or in_line
        if not hit and segs is not None and lb.get("seg") is not None:
            x0, y0, x1, y1 = segs[lb["seg"]][:4]
            hit = sum(on_run(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, 1.0) for t in (0.1, 0.3, 0.5, 0.7, 0.9)) >= 2
        if hit:
            votes[lb["system"]] += 1.0 if lb.get("in_run") else 0.5
    return max(votes, key=votes.get) if votes else None


def _one_run_system(net: dict, pts: list, segs=None) -> str | None:
    """A run's system: its own tags when its network names more than one system, each at least twice (one stray
    tag is a crossing pipe's: Oakhaven S7's 'W' where the water main crosses the 8" sewer), else the network's."""
    count = defaultdict(int)
    sized = set()
    for lb in net.get("labels", ()):
        if lb.get("system") and not lb.get("note"):
            count[lb["system"]] += 1
            if lb.get("size"):
                sized.add(lb["system"])
    # ...or once with its size: a sized tag ('1"CW', '1/2"HWR') is never a crossing pipe's stray letter (
    # a plumbing plan: the 1"CW main joined to the 1/2"HW loop at a crossing, booked as hot water return)
    named = {k for k, v in count.items() if v >= RUN_NAME_MIN} | sized
    if len(named) > 1 and len(pts) >= 2:
        own = run_system(net, pts, named, segs)
        return own or net.get("system")
    return net.get("system")


def _path_runs(net: dict, got: dict) -> list[dict]:
    """A walked path as runs, one per size, its ends exactly where the named points snapped: a device the walk passes
    through is crossed straight (box to box), never walked round."""
    sizes = net.get("edge_size") or ["unsized"] * len(net["edges"])
    out, pts, length, size = [], None, 0.0, None
    dev_in = None
    for k, a, b, L in got["steps"]:
        kind = net["edges"][k][3][0]
        if kind == "sym":
            if dev_in is None:
                dev_in = a
            continue
        if dev_in is not None:                     # leaving a device: one straight hop across it
            hop = math.hypot(a[0] - dev_in[0], a[1] - dev_in[1])
            if pts is not None:
                length += hop
                pts.append(a)
            dev_in = None
        sz = sizes[k]
        if pts is None or sz != size:
            if pts is not None and length > 0:
                out.append({"points": pts, "length_pt": length, "size": size})
            pts, length, size = [a], 0.0, sz
        length += L
        if len(pts) >= 2 and _collinear(pts[-2], pts[-1], b):
            pts[-1] = b
        else:
            pts.append(b)
    # an end named at a round device's centre (a riser, a pipe-up): carried from where the run meets the ring
    if got.get("end_into") is not None and pts is not None:
        q = dev_in if dev_in is not None else pts[-1]
        c = got["end_into"]
        length += math.hypot(c[0] - q[0], c[1] - q[1])
        pts.append(c)
    if pts is not None and length > 0:
        out.append({"points": pts, "length_pt": length, "size": size})
    if got.get("start_from") is not None and out:
        c, q = got["start_from"], out[0]["points"][0]
        out[0]["points"].insert(0, c)
        out[0]["length_pt"] += math.hypot(c[0] - q[0], c[1] - q[1])
    return out


BAND_OVERLAP_ALIKE = 0.6   # lines overlapping a face at least this share of the best overlap are alike: nearest wins
BAND_RING_W = 0.7          # a pair this much narrower than the band...
BAND_RING_L = 1.5          # ...and no longer than this many widths is a joint's rings across it, not the band
BAND_MAX_PT = 72.0         # the faces of a double-line duct or a trench band lie at most this far apart
BAND_PARALLEL = 0.06       # sine of the angle between two faces still read as parallel


def face_widths(face: dict, other: dict | None = None, cap: int = 600):
    """How much of ``face`` runs beside a parallel piece of ``other`` (itself when None: a run drawn as both its faces
    in one network) and at what distance: (share of length paired, the typical width in pt or None). Pieces of the
    outline other than the faces (a unit's box, a cap) pair at other widths and do not move the typical one."""
    other = other or face
    pieces = [(face["nodes"][u], face["nodes"][v], L) for u, v, L, r in face["edges"] if r[0] == "seg" and L > 2.0]
    partners = [(other["nodes"][u], other["nodes"][v], L) for u, v, L, r in other["edges"] if r[0] == "seg" and L > 2.0]
    if not pieces or not partners:
        return 0.0, None
    pieces.sort(key=lambda q: -q[2])
    pieces, partners = pieces[:cap], sorted(partners, key=lambda q: -q[2])[:cap]
    total = sum(L for _a, _b, L in pieces)
    widths = []
    for a, b, L in pieces:
        ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        best = None
        for c, d, Lb in partners:
            vx, vy = (d[0] - c[0]) / Lb, (d[1] - c[1]) / Lb
            if abs(ux * vy - uy * vx) > BAND_PARALLEL:
                continue
            off = abs((c[0] - mx) * -uy + (c[1] - my) * ux)
            if not 1.5 <= off <= BAND_MAX_PT:
                continue
            t0 = (c[0] - a[0]) * ux + (c[1] - a[1]) * uy
            t1 = (d[0] - a[0]) * ux + (d[1] - a[1]) * uy
            if min(L, max(t0, t1)) - max(0.0, min(t0, t1)) < 0.5 * min(L, Lb):
                continue
            if best is None or off < best:
                best = off
        if best is not None:
            widths.append((best, L))
    if not widths:
        return 0.0, None
    # the typical width: the length-weighted mode, in half-point bins
    bins = defaultdict(float)
    for w, L in widths:
        bins[round(w * 2) / 2] += L
    mode = max(bins, key=bins.get)
    near = [(w, L) for w, L in widths if abs(w - mode) <= max(1.5, 0.15 * mode)]
    share = sum(L for _w, L in near) / total
    return share, (sum(w * L for w, L in near) / sum(L for _w, L in near)) if near else None


def _merge_collinear(pieces: list) -> list:
    """straight pieces meeting end to end in line, joined into one: [(a, b, L)]"""
    if len(pieces) < 2:
        return pieces
    key = lambda p: (round(p[0] * 2) / 2, round(p[1] * 2) / 2)
    at = defaultdict(list)
    for i, (a, b, _L) in enumerate(pieces):
        at[key(a)].append((i, 0))
        at[key(b)].append((i, 1))
    uf = _UF(len(pieces))

    def unit(i):
        a, b, _L = pieces[i]
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        return ((b[0] - a[0]) / d, (b[1] - a[1]) / d) if d > 0.3 else None
    for ends in at.values():
        for x in range(len(ends)):
            for y in range(x + 1, len(ends)):
                (i, _ei), (j, _ej) = ends[x], ends[y]
                ui, uj = unit(i), unit(j)
                # a piece with both ends on one node (a hair gap kept as length) has no direction: it is in line with
                # nothing, never the link that chains a face to the stub across it (Lambda M-405's 12" duct: its
                # bottom face joined a damper's tick through one and vanished)
                if ui is not None and uj is not None and abs(ui[0] * uj[1] - ui[1] * uj[0]) <= 0.01:
                    uf.union(i, j)
    groups = defaultdict(list)
    for i in range(len(pieces)):
        groups[uf.find(i)].append(i)
    out = []
    for idx in groups.values():
        if len(idx) == 1:
            out.append(pieces[idx[0]])
            continue
        ux, uy = next(u for u in map(unit, idx) if u is not None)
        pts = [p for i in idx for p in pieces[i][:2]]
        a = min(pts, key=lambda p: p[0] * ux + p[1] * uy)
        b = max(pts, key=lambda p: p[0] * ux + p[1] * uy)
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        if L > 0.3:
            out.append((a, b, L))
    return out


def _in_line(p, q) -> bool:
    """two pieces of one face, end to end along one line with no overlap (a face cut by a tap's opening): the other
    face's long partner pairs with one of them, and the second pairs with it too (VA ER MH102's 16" SA past its 8"
    tap: the face beyond the tap paired with nothing, and the band turned down into the tap)"""
    (a, b, L), (c, d, Lb) = p, q
    ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
    if abs(ux * (d[1] - c[1]) / Lb - uy * (d[0] - c[0]) / Lb) > BAND_PARALLEL:
        return False
    if max(abs((e[0] - a[0]) * -uy + (e[1] - a[1]) * ux) for e in (c, d)) > 0.6:
        return False
    t0, t1 = sorted(((c[0] - a[0]) * ux + (c[1] - a[1]) * uy, (d[0] - a[0]) * ux + (d[1] - a[1]) * uy))
    return t1 <= 0.5 or t0 >= L - 0.5


def _word_between(words, a, b, width) -> bool:
    """a word whose centre lies between a and b, within half a band's width of the line joining them"""
    for x0, y0, x1, y1, *_ in words:
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        d, t = _dist_point_seg(cx, cy, a[0], a[1], b[0], b[1])
        if 0.0 < t < 1.0 and d <= width / 2 + 1.0:
            return True
    return False


def band_centreline(face: dict, other: dict, region=None, words=None) -> dict | None:
    """The centreline of a band drawn as two faces, as a walkable network. Each piece of ``face`` pairs with the
    nearest parallel piece of ``other`` across the band when that piece's nearest is it in turn (so a unit's box or a
    tag line beside one face never stands in for the other), and the pair's centreline is the piece moved halfway
    across; the band may change width (a reducer). ``region`` (x0, y0, x1, y1 in points) keeps to the stretch named.
    A centreline that stops where a face opens (a branch, a collar) carries on in line across the opening.
    -> {nodes, edges, stops} for path(), or None when the two never run as one band."""
    one = face is other

    def inside(a, b):
        if region is None:
            return True
        x0, y0, x1, y1 = region
        return not (max(a[0], b[0]) < x0 or min(a[0], b[0]) > x1 or max(a[1], b[1]) < y0 or min(a[1], b[1]) > y1)

    pieces = [(face["nodes"][u], face["nodes"][v], L) for u, v, L, r in face["edges"]
              if r[0] == "seg" and L > 0.3 and inside(face["nodes"][u], face["nodes"][v])]
    partners = pieces if one else [(other["nodes"][u], other["nodes"][v], L) for u, v, L, r in other["edges"]
                                   if r[0] == "seg" and L > 0.3 and inside(other["nodes"][u], other["nodes"][v])]
    # a face cut at every tee where a hatch arrow, a fence's X, a tap or a tread line touches it is one straight
    # face again: the short pieces on the two faces never pair mutually, and the band broke at each (Tinker S7 trench,
    # H59 chiller-yard fence, Weld M1.0 riser)
    pieces = _merge_collinear(pieces)
    partners = pieces if one else _merge_collinear(partners)
    if not pieces or not partners or len(pieces) * len(partners) > 4_000_000:
        return None

    def nearest(a, b, L, pool, skip=None):
        ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        cands = []
        for j, (c, d, Lb) in enumerate(pool):
            if j == skip:
                continue
            vx, vy = (d[0] - c[0]) / Lb, (d[1] - c[1]) / Lb
            if abs(ux * vy - uy * vx) > BAND_PARALLEL:
                continue
            off = (c[0] - mx) * -uy + (c[1] - my) * ux
            far = (d[0] - mx) * -uy + (d[1] - my) * ux
            # (a long face merged with a short slanted stub at its end leans a little, and two faces drawn a hair off
            # parallel drift apart: up to a fortieth of the run's
            # length is still one band - Tallahassee C5.0 curb, 2.1 pt over 280 pt)
            if not 1.5 <= abs(off) <= BAND_MAX_PT or abs(off - far) > max(2.0, 0.025 * min(L, Lb)):
                continue
            t0 = (c[0] - a[0]) * ux + (c[1] - a[1]) * uy
            t1 = (d[0] - a[0]) * ux + (d[1] - a[1]) * uy
            ov = min(L, max(t0, t1)) - max(0.0, min(t0, t1))
            if ov < 0.3 * min(L, Lb):
                continue
            cands.append((j, off, Lb, ov))
        if not cands:
            return None
        # the other FACE runs alongside: of the parallel lines overlapping it well (a register or a tag line drawn
        # inside the band is short), the nearest - not a neighbouring pipe's face that overlaps longer because this
        # pipe's own far face is broken at its crossings (Iowa Judicial M201's 8" CWR beside the 10" CWS)
        top = max(c_[3] for c_ in cands)
        j, off, Lb, _ov = min((c_ for c_ in cands if c_[3] >= BAND_OVERLAP_ALIKE * top),
                              key=lambda c_: (abs(c_[1]), -c_[3]))
        return j, off, Lb

    back = {} if one else None
    done = set()
    mids = []
    src = set()                                    # the pieces a centreline piece was moved from
    # mutual pairs first; then a piece end to end with its partner's own partner (a face cut by a tap), unless that
    # partner already gave its whole length to the centreline (Bessemer M101's trunk: a second, overlapping piece
    # sent the walk back along it)
    for pairs_in_line in (False, True):
      for i, (a, b, L) in enumerate(pieces):
        got = nearest(a, b, L, partners, skip=i if one else None)
        if got is None:
            continue
        j, off, Lb = got
        c, d, _ = partners[j]
        if one:
            if j not in back:
                back[j] = nearest(c, d, Lb, pieces, skip=j)
            rev = back[j]
        else:
            rev = nearest(c, d, Lb, pieces)
        if rev is None:
            continue
        if not pairs_in_line:
            mutual = rev[0] == i
        else:
            mutual = rev[0] != i and _in_line(pieces[rev[0]], (a, b, L)) and not (one and j in src) \
                and i not in src
        if not mutual or (one and (min(i, j), max(i, j)) in done):
            continue                               # only mutual pairs, and each pair once
        if one:
            done.add((min(i, j), max(i, j)))
        src.add(i)
        sx, sy = -(b[1] - a[1]) / L * off / 2, (b[0] - a[0]) / L * off / 2
        A, B = (a[0] + sx, a[1] + sy), (b[0] + sx, b[1] + sy)
        Lm = L
        if max(L, Lb) <= 1.5 * abs(off):
            # an elbow's faces are concentric chords of one bend, short beside the band's width: the centre chord
            # runs between the midpoints of their ends, as long as their mean (the outer chord moved half a width
            # in is still the outer chord's length, and the walk drew it so: Ma-town H2.1's 24x10 elbows)
            if (b[0] - a[0]) * (d[0] - c[0]) + (b[1] - a[1]) * (d[1] - c[1]) < 0:
                c, d = d, c
            A, B = ((a[0] + c[0]) / 2, (a[1] + c[1]) / 2), ((b[0] + d[0]) / 2, (b[1] + d[1]) / 2)
            Lm = math.hypot(B[0] - A[0], B[1] - A[1]) or (L + Lb) / 2
        mids.append((A, B, Lm, abs(off)))
    if not mids:
        return None
    # the band's width by length (the faces), not by count: a joint's rings and a pump's outline are many short pairs
    by_w = sorted((w, L) for _A, _B, L, w in mids)
    half, acc, width = sum(L for _w, L in by_w) / 2, 0.0, by_w[-1][0]
    for w, L in by_w:
        acc += L
        if acc >= half:
            width = w
            break
    # a joint's or flange's two rings drawn across the run pair with each other, narrow and short: a stray centreline
    # across the band that leaves the legs' real ends loose at an elbow (Iowa Judicial M201's 6" CHS)
    mids = [(A, B, L) for A, B, L, w in mids if not (w < BAND_RING_W * width and L <= BAND_RING_L * width)]
    if not mids:
        return None
    # nodes: centreline ends within a third of the width are one
    tol = max(1.0, min(width / 4, 2.5))           # never more than a short chord of an elbow
    pts = [p for A, B, _L in mids for p in (A, B)]
    uf = _UF(len(pts))
    grid = _grid(pts, tol)
    for i, (x, y) in enumerate(pts):
        for j in _near(grid, tol, x, y, tol):
            if j > i and math.hypot(pts[j][0] - x, pts[j][1] - y) <= tol:
                uf.union(i, j)
    roots, node_of = {}, []
    for i in range(len(pts)):
        r = uf.find(i)
        if r not in roots:
            roots[r] = len(roots)
        node_of.append(roots[r])
    nodes = [None] * len(roots)
    for i, p in enumerate(pts):
        if nodes[node_of[i]] is None:
            nodes[node_of[i]] = p
    edges = []
    for m, (A, B, Lm) in enumerate(mids):
        u, v = node_of[2 * m], node_of[2 * m + 1]
        if u != v:
            edges.append((u, v, Lm, ("seg", m)))
    # openings: a dangling end carries on in line to the nearest end within 1.5 widths ahead
    degree = defaultdict(int)
    dirs = defaultdict(list)
    for u, v, _L, _r in edges:
        degree[u] += 1
        degree[v] += 1
        (ax, ay), (bx, by) = nodes[u], nodes[v]
        L = math.hypot(bx - ax, by - ay) or 1.0
        dirs[u].append(((ax - bx) / L, (ay - by) / L))
        dirs[v].append(((bx - ax) / L, (by - ay) / L))
    ends = [v for v in range(len(nodes)) if degree[v] == 1]
    used = set()
    # first in line across an opening (a branch, a collar, a reducer's flanges): up to three widths straight ahead;
    # then, for an end still loose, round a fitting the faces do not pair through (a boot, a tee's throat): one width
    for straight in (True, False):
        for v in ends:
            if v in used:
                continue
            (dx, dy), = dirs[v]
            best = None
            for w in ends:
                if w == v or w in used:
                    continue
                gx, gy = nodes[w][0] - nodes[v][0], nodes[w][1] - nodes[v][1]
                g = math.hypot(gx, gy)
                if g == 0:
                    continue
                if straight:
                    (ex, ey), = dirs[w]
                    inline = (gx * dx + gy * dy) / g > 0.95 and (-gx * ex - gy * ey) / g > 0.95
                    ok = inline and g <= 3 * width + 2
                    if inline and not ok and words and g <= LABEL_GAP_PT + width:
                        # the faces stop either side of the run's own tag written inside it (Iowa Judicial M201's
                        # '6" CHS (E)'): a word between the two ends, within the band
                        ok = _word_between(words, nodes[v], nodes[w], width)
                else:
                    ok = g <= width + 2
                if ok and (best is None or g < best[0]):
                    best = (g, w)
            if best:
                used.update((v, best[1]))
                edges.append((v, best[1], best[0], ("gap", "opening")))
    # a small side tap (a drop to a terminal unit on one face): the trunk's centreline turns down into the tap at the
    # opening and so never ends there; it carries straight across the opening to the trunk beyond, the way the duct
    # runs (VA ER MH102's 16" SA past its 8" tap: the band walked down the tap or stopped at it)
    corner = [v for v in range(len(nodes)) if degree[v] == 2 and
              dirs[v][0][0] * dirs[v][1][0] + dirs[v][0][1] * dirs[v][1][1] > -0.5]
    cand = set(corner) | {v for v in ends if v not in used}
    have = {(min(u, v), max(u, v)) for u, v, _L, _r in edges}
    for v in corner:
        for dx, dy in dirs[v]:
            ax_, ay_ = -dx, -dy                  # straight on from the trunk arriving along this edge
            best = None
            for w in cand:
                if w == v:
                    continue
                gx, gy = nodes[w][0] - nodes[v][0], nodes[w][1] - nodes[v][1]
                g = math.hypot(gx, gy)
                if g == 0 or g > 3 * width + 2 or (gx * ax_ + gy * ay_) / g <= 0.95:
                    continue
                if not any((ex * gx + ey * gy) / g > 0.95 for ex, ey in dirs[w]):
                    continue                     # the trunk beyond carries on the same way
                if best is None or g < best[0]:
                    best = (g, w)
            if best and (min(v, best[1]), max(v, best[1])) not in have:
                have.add((min(v, best[1]), max(v, best[1])))
                edges.append((v, best[1], best[0], ("gap", "opening")))
    # a corner (a rail turning into its return, a duct's elbow drawn square): one leg's centreline ends on the
    # other leg's centreline short of its end; the two join where they meet
    uf = _UF(len(nodes))
    for u, v, _L, _r in edges:
        uf.union(u, v)
    comp_len = defaultdict(float)
    for u, _v, L, _r in edges:
        comp_len[uf.find(u)] += L
    for v in ends:
        if v in used or not BAND_CORNER_JOIN or comp_len[uf.find(v)] < 3 * width + 6:
            continue                             # a rounded end's or a cap's scrap is no leg
        x, y = nodes[v]
        (dx, dy), = dirs[v]
        best = None
        for k, (a_, b_, L, r) in enumerate(edges):
            if r[0] == "gap" or uf.find(a_) == uf.find(v) or L <= 0:
                continue
            ex, ey = (nodes[b_][0] - nodes[a_][0]) / L, (nodes[b_][1] - nodes[a_][1]) / L
            if abs(dx * ex + dy * ey) > 0.5:
                continue                         # a corner turns: the legs meet at 60 degrees or more
            d, t = _dist_point_seg(x, y, *nodes[a_], *nodes[b_])
            if 0 < t < 1 and d <= width / 2 + 2 and (best is None or d < best[0]):
                best = (d, k, t)
        if best:
            d, k, t = best
            a_, b_, L, r = edges[k]
            foot = len(nodes)
            nodes.append((nodes[a_][0] + (nodes[b_][0] - nodes[a_][0]) * t,
                          nodes[a_][1] + (nodes[b_][1] - nodes[a_][1]) * t))
            edges[k] = (a_, foot, L * t, r)
            edges.append((foot, b_, L * (1 - t), r))
            edges.append((v, foot, d, ("gap", "opening")))
            uf = _UF(len(nodes))
            for u_, w_, _L, _r in edges:
                uf.union(u_, w_)
            used.add(v)
    # a band turning round a drawn arc (conduit or duct bent, its two faces concentric arcs the pairing does not hold
    # round: USDA T-101's 2" telecom conduit): two loose ends whose lines meet ahead of both, turning 45 degrees or
    # more, are joined by the arc between them
    deg_ = defaultdict(int)
    for u, v, _L, _r in edges:
        deg_[u] += 1
        deg_[v] += 1
    loose_ = [v for v in range(len(nodes)) if deg_[v] == 1 and len(dirs.get(v, ())) == 1]
    reach_ = 6 * width + 6
    done_ = set()
    for v in loose_:
        if v in done_:
            continue
        (dx, dy), = dirs[v]
        best = None
        for w in loose_:
            if w == v or w in done_:
                continue
            (ex, ey), = dirs[w]
            cross = dx * ey - dy * ex
            if abs(cross) < 0.7:                  # under 45 degrees: a straight gap, the passes above
                continue
            wx, wy = nodes[w][0] - nodes[v][0], nodes[w][1] - nodes[v][1]
            t = (wx * ey - wy * ex) / cross       # v + t*d = w + s*e
            s_ = (wx * dy - wy * dx) / cross
            if 0 < t <= reach_ and 0 < s_ <= reach_ and abs(t - s_) <= max(t, s_) * 0.5:
                turn = math.pi - math.acos(max(-1.0, min(1.0, dx * ex + dy * ey)))
                L = turn * (t + s_) / 2
                if best is None or L < best[0]:
                    best = (L, w)
        if best:
            done_.update((v, best[1]))
            edges.append((v, best[1], best[0], ("gap", "opening")))
    degree = defaultdict(int)
    for u, v, _L, _r in edges:
        degree[u] += 1
        degree[v] += 1
    stops = sorted(v for v in range(len(nodes)) if degree[v] != 2)
    return {"nodes": nodes, "edges": edges, "stops": stops, "width": width,
            "loose_nodes": [v for v in stops if degree[v] == 1], "tee_nodes": [v for v in stops if degree[v] >= 3]}


def _band_extent(centre: dict, W: float, H: float) -> list:
    """the band centreline's connected pieces, as [x0, y0, x1, y1] page fractions, longest first (where pairing held)"""
    uf = _UF(len(centre["nodes"]))
    for u, v, _L, _r in centre["edges"]:
        uf.union(u, v)
    comp = defaultdict(lambda: [math.inf, math.inf, -math.inf, -math.inf, 0.0])
    for u, v, L, _r in centre["edges"]:
        c = comp[uf.find(u)]
        for x, y in (centre["nodes"][u], centre["nodes"][v]):
            c[0], c[1], c[2], c[3] = min(c[0], x), min(c[1], y), max(c[2], x), max(c[3], y)
        c[4] += L
    return [[round(c[0] / W, 4), round(c[1] / H, 4), round(c[2] / W, 4), round(c[3] / H, 4)]
            for c in sorted(comp.values(), key=lambda c: -c[4])[:6]]


def _chain_stops(chain: dict) -> dict:
    """the chained pieces as a network _snap_info reads: its loose ends, tees and turns"""
    deg = defaultdict(int)
    for u, v, _L, r in chain["edges"]:
        if u != v:
            deg[u] += 1
            deg[v] += 1
    return {"nodes": chain["nodes"], "edges": chain["edges"],
            "loose_nodes": {v for v, d in deg.items() if d == 1}, "tee_nodes": {v for v, d in deg.items() if d >= 3},
            "turn_nodes": set(), "stops": chain.get("stops", ())}


def _onto_one_piece(centre: dict, pts: list):
    """the named points moved onto the connected piece of a band's centreline that lies nearest all of them (the
    sum of their distances to it), or None"""
    nodes, edges = centre["nodes"], centre["edges"]
    if not edges:
        return None
    uf = _UF(len(nodes))
    for u, v, _L, _r in edges:
        uf.union(u, v)
    best = None
    for root in {uf.find(u) for u, _v, _L, _r in edges}:
        mine = [(nodes[u], nodes[v]) for u, v, _L, _r in edges if uf.find(u) == root]
        moved, total, worst = [], 0.0, 0.0
        for q in pts:
            d, t, a, b = min((*_dist_point_seg(q[0], q[1], *a, *b), a, b) for a, b in mine)
            total += d
            worst = max(worst, d)
            moved.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
        if worst > 3 * centre["width"] + SNAP_SLACK_PT:
            continue                              # a named point off this piece altogether: not a rough click on it
        if len({(round(m[0], 1), round(m[1], 1)) for m in moved}) < 2:
            continue                              # every point on one spot of this piece: not the stretch named
        if best is None or total < best[0]:
            best = (total, moved)
    return best[1] if best else None


def _retraced(graph: dict, steps: list) -> float:
    """how much of a walk went over ink it had already walked (pt): a via mid-edge splits one edge in two legs,
    which is the line walked once, not twice"""
    spans = defaultdict(list)
    for k_, A_, B_, L_ in steps:
        if L_ <= 0 or not 0 <= k_ < len(graph["edges"]):
            continue
        u_, v_ = graph["edges"][k_][0], graph["edges"][k_][1]
        P, Q = graph["nodes"][u_], graph["nodes"][v_]
        dx, dy = Q[0] - P[0], Q[1] - P[1]
        dd = dx * dx + dy * dy
        if dd <= 0:
            continue
        ts = sorted(max(0.0, min(1.0, ((X[0] - P[0]) * dx + (X[1] - P[1]) * dy) / dd)) for X in (A_, B_))
        spans[k_].append((ts[0], ts[1], L_))
    twice = 0.0
    for k_, ss in spans.items():
        if len(ss) < 2:
            continue
        trod = sum(x[2] for x in ss)
        ss.sort()
        cover, cur = 0.0, None
        for t0, t1, _ in ss:
            if cur is None or t0 > cur[1]:
                cover += (cur[1] - cur[0]) if cur else 0.0
                cur = [t0, t1]
            else:
                cur[1] = max(cur[1], t1)
        cover += cur[1] - cur[0]
        twice += max(0.0, trod - cover * graph["edges"][k_][2])
    return twice


def _drop_twin_runs(rs: list) -> list:
    """a whole band's runs where two lie on one straight line over the same stretch are one run walked twice: a
    dashed pair's interleaved dashes pair into two chains along one centreline (Durham M401: 2.96 + 2.69 ft for one
    3 ft run). The shorter twin goes."""
    def line(r):
        a, b = r["points"][0], r["points"][-1]
        G = math.hypot(b[0] - a[0], b[1] - a[1])
        if G < 1.0 or r["length_pt"] > G * 1.05:
            return None                                  # not straight: never a twin
        ux, uy = (b[0] - a[0]) / G, (b[1] - a[1]) / G
        return a, b, ux, uy
    order = sorted(range(len(rs)), key=lambda i: -rs[i]["length_pt"])
    kept = []
    for i in order:
        li = line(rs[i])
        twin = False
        if li is not None:
            a, b, ux, uy = li
            for j in kept:
                lj = line(rs[j])
                if lj is None:
                    continue
                c, d, vx, vy = lj
                if abs(ux * vy - uy * vx) > 0.02 or abs((a[0] - c[0]) * -vy + (a[1] - c[1]) * vx) > 1.0:
                    continue
                t = sorted(((a[0] - c[0]) * vx + (a[1] - c[1]) * vy, (b[0] - c[0]) * vx + (b[1] - c[1]) * vy))
                span = (d[0] - c[0]) * vx + (d[1] - c[1]) * vy
                lo, hi = min(0.0, span), max(0.0, span)
                inside = max(0.0, min(t[1], hi) - max(t[0], lo))
                if inside >= 0.8 * (t[1] - t[0]):
                    twin = True
                    break
        if not twin:
            kept.append(i)
    return [rs[i] for i in sorted(kept)]


def _square_band_corners(rs: list, width: float) -> None:
    """At a square corner a band's centreline runs on to the outer corner and steps back onto the next leg (Indian
    Trail C4.0's curb: a point past each corner and back). A short step that turns back on the leg before it is cut:
    the two legs meet where their lines cross."""
    for r in rs:
        pts = r["points"]
        i = 1
        while i + 2 < len(pts):
            a, b, c, d = pts[i - 1], pts[i], pts[i + 1], pts[i + 2]
            u = (b[0] - a[0], b[1] - a[1])
            v = (c[0] - b[0], c[1] - b[1])
            w_ = (d[0] - c[0], d[1] - c[1])
            lu, lv, lw = math.hypot(*u), math.hypot(*v), math.hypot(*w_)
            den = u[0] * w_[1] - u[1] * w_[0]
            if lu and lv and lw and lv <= width and (u[0] * v[0] + u[1] * v[1]) < 0 and abs(den) > 1e-9:
                t = ((c[0] - a[0]) * w_[1] - (c[1] - a[1]) * w_[0]) / den
                x = (a[0] + u[0] * t, a[1] + u[1] * t)
                if math.dist(x, b) <= width and math.dist(x, c) <= width:
                    old = lu + lv + lw
                    pts[i:i + 2] = [x]
                    r["length_pt"] -= old - (math.dist(a, x) + math.dist(x, d))
                    continue
            i += 1


def _trim_band_hooks(rs: list, width: float) -> None:
    """a band walk's last leg that turns hard and is shorter than the band is wide is the centreline crossing the
    box of the valve or fitting it ends at, not run (h59 MP101: 0.8 ft up and down inside the valve box)"""
    def turn(a, b, c):
        u = (b[0] - a[0], b[1] - a[1])
        v = (c[0] - b[0], c[1] - b[1])
        lu, lv = math.hypot(*u), math.hypot(*v)
        if not lu or not lv:
            return 0.0
        return math.degrees(math.acos(max(-1.0, min(1.0, (u[0] * v[0] + u[1] * v[1]) / (lu * lv)))))
    for which in (0, -1):
        if not rs:
            return
        r = rs[which]
        for _ in range(2):
            pts = r["points"]
            if len(pts) < 3:
                break
            a, b, c = (pts[-3], pts[-2], pts[-1]) if which == -1 else (pts[2], pts[1], pts[0])
            leg = math.hypot(c[0] - b[0], c[1] - b[1])
            if leg >= 1.5 * width or turn(a, b, c) <= 60:
                break
            r["length_pt"] -= leg
            if which == -1:
                pts.pop()
            else:
                pts.pop(0)


def _band_snap(p, centre: dict, faces, W, H, ft_per_pt) -> dict:
    """a band pick's end as the model is shown it: on the centreline partway, or where the faces stop pairing; and
    the nearest tee, end or turn on either face (the fitting the run is bounded by), which the centreline never
    lands on itself"""
    deg = defaultdict(int)
    for u, v, _L, _r in centre["edges"]:
        deg[u] += 1
        deg[v] += 1
    on = "band centreline"
    for v, (x, y) in enumerate(centre["nodes"]):
        if abs(x - p[0]) <= 0.5 and abs(y - p[1]) <= 0.5:
            if deg[v] == 1:
                on = "band end (the faces stop pairing: a fitting, cap or crossing)"
            break
    else:
        on = "band end, carried into the fitting's ink"
    out = {"at_norm": [round(p[0] / W, 4), round(p[1] / H, 4)], "on": on}
    if not ft_per_pt:
        return out
    # only the fitting the band end itself stops at: within half a width and a foot of it, never a turn yards on
    reach = centre["width"] / 2 + 1.0 / ft_per_pt
    best = None
    for f in faces:
        for group, name in ((f.get("tee_nodes", ()), "tee"), (f.get("loose_nodes", ()), "end"),
                            (f.get("turn_nodes", ()), "turn")):
            for v in group:
                x, y = f["nodes"][v]
                d = math.hypot(x - p[0], y - p[1])
                # never the band's own cap corner, half a width to the side of its end
                if d <= reach and abs(d - centre["width"] / 2) > 0.3 / ft_per_pt and (best is None or d < best[0]):
                    best = (d, name, (x, y))
    if best:
        out["face_stop_near"] = {"on": best[1], "ft": round(best[0] * ft_per_pt, 2),
                                 "at_norm": [round(best[2][0] / W, 4), round(best[2][1] / H, 4)]}
    return out


JOIN_HOP_PT = 12.0          # legs of one walk ending and starting this close are one run


def _band_path_runs(got: dict) -> list[dict]:
    """a walk along a band's centreline as runs (a new run where the walk jumps)"""
    out, pts, length = [], None, 0.0
    for _k, a, b, L in got["steps"]:
        if L <= 0:
            continue
        hop = math.hypot(a[0] - pts[-1][0], a[1] - pts[-1][1]) if pts is not None else 0.0
        if hop > JOIN_HOP_PT:
            out.append({"points": pts, "length_pt": length, "size": "unsized"})
            pts, length = None, 0.0
        elif hop > 1.0:
            # one leg of a via walk ends where the via snapped for it, the next starts where it snapped for that
            # one, a few points along: the run carries on between them, never drops the step
            length += hop
            pts.append(a)
        if pts is None:
            pts = [a]
        length += L
        if len(pts) >= 2 and _collinear(pts[-2], pts[-1], b):
            pts[-1] = b
        else:
            pts.append(b)
    if pts is not None and length > 0:
        out.append({"points": pts, "length_pt": length, "size": "unsized"})
    return out


BAND_BESIDE_PT = 12.0      # a system written this close outside a band's face names it (a sewer's '82' 15" SD')


def _band_words(page: dict, pts: list, width: float):
    """The system and size written INSIDE a band along this stretch of its centreline (a duct's '24x10 SA', a
    trench's '8" SAN' between its lines): (system or None, size key or None), the most-written of each."""
    if len(pts) < 2 or width <= 0:
        return None, None
    grid = page.get("_word_grid")
    if grid is None:
        grid = page["_word_grid"] = _grid([((w[0] + w[2]) / 2, (w[1] + w[3]) / 2) for w in page["words"]], 24.0)
    words = page["words"]
    systems, sizes = defaultdict(int), defaultdict(int)
    seen = set()
    for a, b in zip(pts, pts[1:]):
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        if L <= 0:
            continue
        for wi in _near(grid, 24.0, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2, L / 2 + width):
            if wi in seen:
                continue
            x0, y0, x1, y1, text = words[wi][:5]
            d, t = _dist_point_seg((x0 + x1) / 2, (y0 + y1) / 2, a[0], a[1], b[0], b[1])
            if not (0.0 <= t <= 1.0 and d <= width / 2 + BAND_BESIDE_PT):
                continue
            seen.add(wi)
            inside = d <= width / 2
            m = GLUED.match(text.strip())
            for tok in ((m.group(1), m.group(2)) if m else (text,)):
                sw = _system_word(tok)
                if sw and (inside or sw not in AMBIGUOUS):
                    systems[sw] += 2 if inside else 1
                sz = _parse_size(tok) if inside else None
                if sz:
                    sizes[size_key(sz)] += 1
    return (max(systems, key=systems.get) if systems else None, max(sizes, key=sizes.get) if sizes else None)


# a profile's or plan's reach callout: '108.16 LF 24" RCP @ 0.60%', '145.76 LF OF 8" PVC'
REACH = re.compile(r"(\d+(?:\.\d+)?)\s*(?:LF|L\.F\.)\s*(?:OF\s*)?(\d+(?:\s\d/\d)?)\s*(?:\"|”|''|IN\b)", re.I)
REACH_TOL = 0.01           # a picked reach this close to a callout's LF (share)...
REACH_TOL_FT = 0.5         # ...or this many feet is that callout's reach


STATION = re.compile(r"\b\d{1,3}\+\d{2}(?:\.\d+)?\b")   # a plan-and-profile's stations (10+00): a site profile, not
                                                     # a mechanical sheet's 'low profile' unit
PROFILE_STATIONS = 5       # ...this many station marks on a sheet: a plan-and-profile worth reading by OCR
OCR_TILES = (3, 2)          # a profile page read in this many overlapping tiles (across, down)
OCR_OVERLAP = 0.08         # ...each reaching this share of the page past its neighbour, so no callout is cut


def _reach_matches(text: str) -> list:
    out = []
    for m in REACH.finditer(text):
        lf, size = float(m.group(1)), _inches(m.group(2))
        if size and 0 < size <= 120 and lf > 0:
            out.append((round(lf, 2), round(size, 3)))
    return out


def _ocr_page_text(path_str: str, page_no: int) -> str:
    """The words OCR reads on one page, tile by tile: profiles whose lettering is drawn as strokes, no text layer
    (Fairgrounds C-210's '145.76 LF OF 8\" PVC'). The Plan Indexer reads them (served_reading.ocr_page_text: the same
    tiles, render and engine the app ran)."""
    import served_reading
    return served_reading.ocr_page_text(Path(path_str), page_no)


_OCR_DONE: dict = {}


@functools.lru_cache(maxsize=8)
def _set_reaches_cached(path_str: str, mtime_ns: int, ocr: bool = False) -> tuple:
    got = _read_reaches(path_str, ocr)
    if ocr:
        _OCR_DONE[(path_str, mtime_ns)] = got
    return got


@functools.lru_cache(maxsize=4)
def _set_texts_cached(path_str: str, mtime_ns: int) -> tuple:
    """Every page's text layer, read once for the set's reaches, levels and ceiling notes (the PDF reading is the slow
    part: a 65-page set takes seconds)."""
    import served_reading         # the text layer of each page, from the Plan Indexer (get_text(): its page blocks)
    path = Path(path_str)
    return tuple(served_reading.plain_text(path, i) for i in range(served_reading.page_count(path)))


def _read_reaches(path_str: str, ocr: bool) -> tuple:
    out = []
    texts = _set_texts_cached(path_str, Path(path_str).stat().st_mtime_ns)
    for i, text in enumerate(texts):
        got = _reach_matches(text)
        if not got and ocr and len(STATION.findall(text)) >= PROFILE_STATIONS:
            got = _reach_matches(_ocr_page_text(path_str, i))      # a locked or failed read is said, never []
        out += got
    return tuple(sorted(set(out)))


_OCR_WARMING: set = set()
_OCR_LOCK = __import__("threading").Lock()


def set_reaches_now(pdf_path) -> list:
    """The set's reach callouts without waiting: the OCR'd ones once a background read of its plan-and-profile sheets
    has finished, the text layer's until then (the first measure on a set starts that read; a request never waits)."""
    pdf_path = Path(pdf_path)
    key = (str(pdf_path), pdf_path.stat().st_mtime_ns)
    with _OCR_LOCK:
        warming = key in _OCR_WARMING
    if not warming:
        with _OCR_LOCK:
            _OCR_WARMING.add(key)

        def warm():
            try:
                _set_reaches_cached(key[0], key[1], True)
            except Exception:
                pass
        __import__("threading").Thread(target=warm, name="reach-ocr", daemon=True).start()
    done = _OCR_DONE.get(key)
    return list(done) if done is not None else list(_set_reaches_cached(key[0], key[1], False))


# a building level's head as a section or elevation draws it ('SECOND FLOOR' over 110' - 0", 'LEVEL 2 ELEV = 112' - 1"',
# 'T.O. ROOF 23' - 4 1/2"'): its name, then its elevation on the same line or the next
LEVEL_NAME = re.compile(
    r"^\s*(?:(?P<ord>FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|1ST|2ND|3RD|4TH|5TH|6TH|GROUND|MAIN|UPPER|LOWER)\s+"
    r"(?:FLOOR|LEVEL|FLR)\.?|(?:LEVEL|LVL)\s*0?(?P<num>\d{1,2})|(?P<base>BASEMENT)(?:\s+(?:FLOOR|LEVEL))?|"
    r"(?P<roof>(?:T\.?\s*O\.?\s*)?ROOF(?:\s+(?:LEVEL|DECK|BEARING|FRAMING))?))\b(?P<rest>.*)$", re.I)
LEVEL_EL = re.compile(r"^\s*(?:\([A-Z ]+\)\s*)?(?:(?:EL|ELEV|ELEVATION)\.?\s*[:=]?\s*)?\(?\s*(?P<sign>[+-])?\s*"
                      r"(?:(?P<ft>\d{1,4})\s*['’]\s*-?\s*(?P<inch>\d{1,2})?(?:\s+(?P<n>\d)/(?P<d>\d{1,2}))?\s*(?:\"|”|″)?"
                      r"|(?P<zero>0)\s*(?:\"|”|″))\s*\)?\s*$", re.I)
ORDINAL = {"FIRST": 1, "1ST": 1, "GROUND": 1, "MAIN": 1, "SECOND": 2, "2ND": 2, "UPPER": 2, "THIRD": 3, "3RD": 3,
           "FOURTH": 4, "4TH": 4, "FIFTH": 5, "5TH": 5, "SIXTH": 6, "6TH": 6, "LOWER": 0}
LEVEL_FTF_MIN, LEVEL_FTF_MAX = 7.0, 30.0     # a floor-to-floor height outside this is no storey (a datum, a pit)


def _level_key(m) -> str | None:
    """'SECOND FLOOR' / '2ND FLR' / 'LEVEL 2' -> 'L2'; BASEMENT -> 'L0'; any roof head -> 'ROOF'"""
    if m.group("ord"):
        return f"L{ORDINAL[m.group('ord').upper()]}"
    if m.group("num"):
        return f"L{int(m.group('num'))}"
    if m.group("base"):
        return "L0"
    return "ROOF" if m.group("roof") else None


def _level_ft(m) -> float:
    if m.group("zero"):
        return 0.0
    v = int(m.group("ft")) + (int(m.group("inch") or 0) + (int(m.group("n")) / int(m.group("d")) if m.group("n") else 0)) / 12
    return -v if m.group("sign") == "-" else v


def levels_from_lines(lines) -> dict:
    """{level key: [elevation ft, ...]} from text lines: a level head with its elevation on the line or the next.
    A plan's title ('SECOND FLOOR PLAN', '1/8" = 1'-0"') is no head."""
    out = defaultdict(list)
    lines = [ln_.strip() for ln_ in lines]
    for i, line in enumerate(lines):
        m = LEVEL_NAME.match(line)
        if not m or re.search(r"\bPLAN\b|SCALE|=\s*1\s*['’]", line, re.I):
            continue
        key = _level_key(m)
        rest = m.group("rest").strip(" :=-")
        for cand in ([rest] if rest else []) + ([lines[i + 1]] if i + 1 < len(lines) and not rest else []):
            e = LEVEL_EL.match(cand)
            if e and key:
                out[key].append(_level_ft(e))
    return out


@functools.lru_cache(maxsize=32)
def _set_levels_cached(path_str: str, mtime_ns: int) -> tuple:
    votes = defaultdict(list)
    for text in _set_texts_cached(path_str, mtime_ns):
        for k, v in levels_from_lines(text.split("\n")).items():
            votes[k].extend(v)
    return tuple(sorted((k, tuple(v)) for k, v in votes.items()))


def set_levels(pdf_path) -> dict:
    """The building's levels as the set's sections and elevations head them: {"levels": [{"level", "elevation_ft"}]
    bottom up, "floor_to_floor_ft": the typical storey}. Each level takes the elevation most often drawn for it; one
    out of order with its neighbours (another datum) is dropped. Empty when the set heads no two levels."""
    pdf_path = Path(pdf_path)
    try:
        votes = dict(_set_levels_cached(str(pdf_path), pdf_path.stat().st_mtime_ns))
    except Exception:
        return {"levels": [], "floor_to_floor_ft": None}
    return levels_summary(votes)


def levels_summary(votes: dict) -> dict:
    from collections import Counter
    el = {k: Counter(round(x, 3) for x in v).most_common(1)[0][0] for k, v in votes.items() if v}
    floors = sorted((int(k[1:]), e) for k, e in el.items() if k.startswith("L"))
    kept = []
    for n, e in floors:                         # each floor above the one below it, by a storey's height at most x3
        if kept and not (LEVEL_FTF_MIN <= e - kept[-1][1] <= LEVEL_FTF_MAX * (n - kept[-1][0])):
            continue
        kept.append((n, e))
    out = [{"level": f"L{n}", "elevation_ft": round(e, 2)} for n, e in kept]
    if "ROOF" in el and kept and LEVEL_FTF_MIN <= el["ROOF"] - kept[-1][1] <= LEVEL_FTF_MAX:
        out.append({"level": "ROOF", "elevation_ft": round(el["ROOF"], 2)})
    steps = [(b["elevation_ft"] - a["elevation_ft"]) / (int(b["level"][1:]) - int(a["level"][1:]))
             for a, b in zip(out, out[1:]) if b["level"] != "ROOF"]
    if not steps and len(out) == 2 and out[1]["level"] == "ROOF":
        steps = [out[1]["elevation_ft"] - out[0]["elevation_ft"]]
    steps.sort()
    ftf = round(steps[len(steps) // 2], 2) if steps else None
    if len(out) < 2:
        return {"levels": [], "floor_to_floor_ft": None}
    return {"levels": out, "floor_to_floor_ft": ftf}


# a ceiling's height as a set notes it: 'CLG HT 9'-0"', 'CEILING @ 8'-6"', '9'-0" A.F.F. CLG'
CEILING_NOTE = re.compile(r"(?:CLG|CEILING|CEIL\.?)\s*(?:HT\.?|HEIGHT|HGT\.?)?\s*[:=@]?\s*(\d{1,2})\s*['’]\s*-?\s*(\d{1,2})?"
                          r"|(\d{1,2})\s*['’]\s*-?\s*(\d{1,2})?\s*\"?\s*(?:A\.?F\.?F\.?\s*)?(?:CLG|CEILING)\b", re.I)
CEILING_MIN_FT, CEILING_MAX_FT = 7.5, 20.0


@functools.lru_cache(maxsize=32)
def _set_ceiling_cached(path_str: str, mtime_ns: int):
    from collections import Counter
    seen = Counter()
    for text in _set_texts_cached(path_str, mtime_ns):
        for m in CEILING_NOTE.finditer(text):
            ft, inch = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
            v = round(int(ft) + int(inch or 0) / 12, 2)
            if CEILING_MIN_FT <= v <= CEILING_MAX_FT:
                seen[v] += 1
    top = seen.most_common(1)
    return top[0][0] if top and top[0][1] >= 2 else None


def set_ceiling(pdf_path) -> float | None:
    """The set's typical ceiling height, ft, when its notes or ceiling plans state one at least twice; else None"""
    pdf_path = Path(pdf_path)
    try:
        return _set_ceiling_cached(str(pdf_path), pdf_path.stat().st_mtime_ns)
    except Exception:
        return None


# where an UP / DN tag says the run goes: 'UP TO 2ND FLOOR', 'DN TO BASEMENT', 'THRU ROOF', 'DOWN FROM FLOOR ABOVE'
TAG_TARGET = re.compile(r"\b(?:TO|THRU|THROUGH|FROM)\s+(?:THE\s+)?(?P<name>(?:FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|1ST|2ND|"
                        r"3RD|4TH|5TH|6TH|GROUND|MAIN|UPPER|LOWER)\s+(?:FLOOR|LEVEL|FLR)|(?:LEVEL|LVL)\s*\d{1,2}|"
                        r"BASEMENT|ROOF|(?:FLOOR|LEVEL)\s+(?:ABOVE|BELOW))", re.I)


def vertical_from_levels(tag: str, direction: str, levels: dict, sheet_level: str | None):
    """The height an UP / DN tag naming a level spans, from the set's levels: to the named level from the sheet's own,
    or a storey for 'TO FLOOR ABOVE / BELOW' and a single-storey building's 'THRU ROOF'. None when the tag names no
    level or the levels cannot place both ends."""
    if not levels or not levels.get("levels"):
        return None
    m = TAG_TARGET.search(tag or "")
    if not m:
        return None
    name = m.group("name").upper()
    ftf = levels.get("floor_to_floor_ft")
    if re.search(r"ABOVE|BELOW", name):
        return ftf
    el = {lv["level"]: lv["elevation_ft"] for lv in levels["levels"]}
    if "ROOF" in name:
        target = "ROOF"
    elif "BASEMENT" in name:
        target = "L0"
    else:
        lm = LEVEL_NAME.match(name)
        target = _level_key(lm) if lm else None
    floors = [k for k in el if k != "ROOF"]
    here = sheet_level if sheet_level in el else (floors[0] if len(floors) == 1 else None)
    if target not in el or here is None or target == here:
        return None
    return round(abs(el[target] - el[here]), 2)


def sheet_level(page: dict) -> str | None:
    """The level a plan sheet draws, from its plan titles ('SECOND FLOOR PLAN', 'LEVEL 2 - FLOOR PLAN'): None when it
    names none, or more than one"""
    seen = set()
    for ph in _phrases(_merged_words(page["words"])):
        text = " ".join(w[4] for w in ph)
        if not re.search(r"\bPLAN\b", text, re.I):
            continue
        m = LEVEL_NAME.match(text)
        if m and not m.group("roof"):
            seen.add(_level_key(m))
    return seen.pop() if len(seen) == 1 else None


def _size_from_reaches(out_runs: list, by_size: dict, reaches) -> None:
    """A picked run measured with no size read beside it takes the size of the reach callout its length matches (a
    profile's '108.16 LF 24" RCP' for the plan's unsized storm reach, Georgetown S14), or two callouts of one size end
    to end (B1-B3: 47.46 + 56.02 LF of 15"), when only one size matches."""
    if not reaches:
        return
    by_pick = defaultdict(list)
    for r in out_runs:
        if r.get("pick") is not None and not r.get("bridge") and not r.get("structure"):
            by_pick[r["pick"]].append(r)
    sums = list(reaches)
    by_sz = defaultdict(list)
    for lf, sz in reaches:
        by_sz[sz].append(lf)
    for sz, lfs in by_sz.items():
        for i in range(len(lfs)):
            for j in range(i + 1, len(lfs)):
                sums.append((round(lfs[i] + lfs[j], 2), sz))
    for rs in by_pick.values():
        if any(r["size"] != "unsized" for r in rs):
            continue
        ft = sum(r["length_ft"] for r in rs)
        tol = max(REACH_TOL * ft, REACH_TOL_FT)
        sizes = {sz for lf, sz in sums if abs(lf - ft) <= tol}
        if len(sizes) != 1:
            continue
        key = f"pipe:{next(iter(sizes)):g}"
        for r in rs:
            by_size["unsized"] -= r["length_ft"]
            by_size[key] += r["length_ft"]
            r["size"], r["size_source"] = key, "reach callout"
        if abs(by_size["unsized"]) < 1e-6:
            del by_size["unsized"]


def measure(page: dict, nets: list[dict], picks: list[dict], ft_per_pt: float, vertical_ft: dict | None = None,
            named: dict | None = None, to_structure_centres: bool = False, bridge_gaps: bool = True,
            reaches=None, levels: dict | None = None, fixture_drop_ft: dict | None = None,
            ceiling_ft: float | None = None) -> dict:
    """What the model named, measured. ``picks``: {"id": n} for a whole network, {"id": n, "from": [x, y], "to":
    [x, y]} (page fractions, snapped onto the network's nearest stop or ink) for one run of it, or {"pen": p,
    "linetype": lt} for every network drawn in that pen and linetype. Returns runs (points in page fractions),
    LF by size, fittings, devices and loose ends."""
    W, H = page["W"], page["H"]
    by_id = {n_["id"]: n_ for n_ in nets}
    chosen: dict[int, set | None] = {}
    walked: dict[int, list] = {}
    refused = []
    band_picks = []
    chain_picks = []
    snapped = []
    detours = []
    whole_pick = {}
    for pi, p in enumerate(picks):
        if "pen" in p:
            ids = [n_["id"] for n_ in nets if n_["pen"] == p["pen"] and (not p.get("linetype") or n_["linetype"] == p["linetype"])]
            if not ids:
                refused.append({"pick": p, "reason": "no network in that pen"})
            for i in ids:
                chosen[i] = None
            continue
        if p.get("ids") and p.get("pair") is not None:
            # a band drawn as several networks is not chained on its centreline (yet): the ids walk would follow one
            # face's ink round the outline, silently (Weld M1.0's RA duct: 61.09 for 58.75)
            refused.append({"pick": p, "reason": "pair with ids is not measured: measure each stretch as its own band "
                            "pick ({id, pair, from, to}), naming the shared end exactly (exact) so they meet without "
                            "overlap, or chain one face with ids"})
            continue
        if p.get("ids"):
            parts = [by_id.get(i) for i in p["ids"]]
            if any(n_ is None for n_ in parts):
                refused.append({"pick": p, "reason": "no such network on this sheet"})
                continue
            if p.get("from") is None or p.get("to") is None:
                refused.append({"pick": p, "reason": "a run through several networks needs from and to: a closed run "
                                "drawn as several networks is a whole-network pick of one plus a from/to stretch of "
                                "the other, its joins walked"})
                continue
            chain = chain_networks(parts, ft_per_pt)
            got = via_path(chain, [(p["from"][0] * W, p["from"][1] * H)] + [(v[0] * W, v[1] * H) for v in
                                                                         p.get("via") or []]
                           + [(p["to"][0] * W, p["to"][1] * H)])
            if not got:
                why = {"pick": p, "reason": "no way through these networks between those points: pieces join only "
                       "where their ends are within a few feet, or face each other straight across a label break"}
                ng = chain.get("nearest_gap")
                if ng and ft_per_pt:
                    why["nearest_gap"] = {"ft": round(ng["pt"] * ft_per_pt, 1),
                                          "between_norm": [[round(ng["a"][0] / W, 4), round(ng["a"][1] / H, 4)],
                                                           [round(ng["b"][0] / W, 4), round(ng["b"][1] / H, 4)]]}
                refused.append(why)
                continue
            rs = _band_path_runs(got)
            if p.get("through_fitting") and rs:
                # on through a fitting none of the pieces hold (Bryan SP25's 2" water: its connection fitting to
                # the main's centreline is drawn on the fitting layer)
                for which, named_ in ((0, p["from"]), (-1, p["to"])):
                    r = rs[which]
                    if len(r["points"]) < 2:
                        continue
                    end_, prev_ = (r["points"][0], r["points"][1]) if which == 0 else (r["points"][-1], r["points"][-2])
                    q = (named_[0] * W, named_[1] * H)
                    if _carry_through(page, end_, prev_, q, ft_per_pt):
                        r["points"].insert(0, q) if which == 0 else r["points"].append(q)
                        r["length_pt"] += math.hypot(q[0] - end_[0], q[1] - end_[1])
            for r in rs:
                r["pick"] = pi
                r["size"] = "unsized"
            sizes = [lb for n_ in parts for lb in (n_.get("labels") or []) if lb.get("size")]
            if sizes:
                for r in rs:
                    r["size"] = size_key(sizes[0]["size"])
            chain_picks.append((parts, rs))
            a, b = got["steps"][0][1], got["steps"][-1][2]
            walked_net = _chain_stops(chain)
            sn = {"pick": pi, "networks": [n_["id"] for n_ in parts],
                  "from": _snap_info(walked_net, a, W, H, ft_per_pt), "to": _snap_info(walked_net, b, W, H, ft_per_pt)}
            _off_named(sn, p, W, H, ft_per_pt)
            joins = [round(L * ft_per_pt, 2) for k, _A, _B, L in got["steps"]
                     if k < len(chain["edges"]) and chain["edges"][k][3] == ("gap", "chain") and L > 0]
            if joins:
                sn["joined_ft"] = joins            # the gaps between the pieces, walked across and counted
            snapped.append(sn)
            continue
        net = by_id.get(p.get("id"))
        if net is None:
            refused.append({"pick": p, "reason": "no such network on this sheet"})
            continue
        if p.get("pair") is not None:
            other = by_id.get(p["pair"])
            if other is None:
                refused.append({"pick": p, "reason": "pair names no network on this sheet"})
                continue
            region = None
            if p.get("from") is not None and p.get("to") is not None:
                xs = [q[0] * W for q in [p["from"], p["to"], *(p.get("via") or [])]]
                ys = [q[1] * H for q in [p["from"], p["to"], *(p.get("via") or [])]]
                m = BAND_MAX_PT
                region = (min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m)
            centre = band_centreline(net, other, region, page["words"])
            if centre is None and other is not net:
                centre = band_centreline(other, net, region, page["words"])  # either face may be named first
            if centre is None:
                refused.append({"pick": p, "reason": "the two networks never run side by side as one band's faces"})
                continue
            if p.get("from") is not None and p.get("to") is not None:
                # a point named on either face means the centreline beside it: half a width away
                named_pts = ([(p["from"][0] * W, p["from"][1] * H)] + [(v[0] * W, v[1] * H) for v in p.get("via") or []]
                             + [(p["to"][0] * W, p["to"][1] * H)])
                got = via_path(centre, named_pts, slack=centre["width"] / 2 + SNAP_SLACK_PT, exact=bool(p.get("exact")))
                if not got:
                    # rough clicks beside the band snapped onto different pieces of its centreline: walk the one
                    # piece that passes nearest all the named points, each moved onto it
                    onto = _onto_one_piece(centre, named_pts)
                    if onto is not None:
                        got = via_path(centre, onto, slack=SNAP_SLACK_PT)
                if not got:
                    why = {"pick": p, "reason": "no way along the band's centreline between those points: the "
                           "faces stop pairing between them (a tee, a fitting, a face drawn in another "
                           "network), or the run leaves the area round the named points (it goes up and back, "
                           "round a building front): give a via at its far corner. Else measure the stretch "
                           "in pieces, or name the other face as pair",
                           "band_reaches_norm": _band_extent(centre, W, H)}
                    if region is not None:
                        # the whole band may join them the long way round (a U round an island): say how far, and
                        # the via that takes it, for the model to accept or not
                        whole = band_centreline(net, other, None, page["words"]) or (
                            band_centreline(other, net, None, page["words"]) if other is not net else None)
                        far = via_path(whole, named_pts, slack=whole["width"] / 2 + SNAP_SLACK_PT) if whole else None
                        if far and ft_per_pt:
                            pts_ = [a_ for _k, a_, _b, _L in far["steps"]] + [far["steps"][-1][2]]
                            tip = max(pts_, key=lambda q: min(_dist_point_seg(q[0], q[1], *u, *v)[0]
                                                              for u, v in zip(named_pts, named_pts[1:])))
                            why["whole_band_walk"] = {"ft": round(far["length_pt"] * ft_per_pt, 1),
                                                      "via_norm": [round(tip[0] / W, 4), round(tip[1] / H, 4)],
                                                      "note": "the band does join these points through ground "
                                                              "outside the box round them (round an island, along a "
                                                              "building front): if that is the run, measure again "
                                                              "with this via"}
                    refused.append(why)
                    continue
                rs = _band_path_runs(got)
                _trim_band_hooks(rs, centre["width"])
                _square_band_corners(rs, centre["width"])
                back = _retraced(centre, got["steps"])
                if ft_per_pt and back * ft_per_pt > 1.0:
                    detours.append({"pick": pi, "network": net["id"], "retraced_ft": round(back * ft_per_pt, 1),
                                    "walked_ft": round(got["length_pt"] * ft_per_pt, 1)})
                # the faces stop at a valve, a fitting or a cap the run continues into: carry the centreline on
                # to the named end when it lies straight ahead within a width and a half
                for which, named in ((0, p["from"]), (-1, p["to"])):
                    if not rs:
                        break
                    r = rs[0] if which == 0 else rs[-1]
                    end, prev = (r["points"][0], r["points"][1]) if which == 0 else (r["points"][-1], r["points"][-2])
                    q = (named[0] * W, named[1] * H)
                    L = math.hypot(end[0] - prev[0], end[1] - prev[1]) or 1.0
                    ux, uy = (end[0] - prev[0]) / L, (end[1] - prev[1]) / L
                    ahead = (q[0] - end[0]) * ux + (q[1] - end[1]) * uy
                    side = abs(-(q[0] - end[0]) * uy + (q[1] - end[1]) * ux)
                    tip = (end[0] + ux * ahead, end[1] + uy * ahead)
                    # only into drawn ink (the valve, cap or fitting the faces stop at), never past the run's end
                    own = [page["segs"][k] for k in set(net["segs"]) | set(other["segs"])]
                    reach = centre["width"] / 2 + 1.0

                    def on_own(x, y):
                        return any(_dist_point_seg(x, y, *sg[:4])[0] <= reach for sg in own)
                    inked = all(on_own(end[0] + ux * ahead * f, end[1] + uy * ahead * f) for f in (0.33, 0.66, 1.0))
                    far = 1.5 * centre["width"]
                    if p.get("through_fitting") and ft_per_pt and side <= centre["width"] / 2 + 1.0:
                        # on through a fitting this network does not hold, across any pen's ink
                        far = max(far, THROUGH_FITTING_FT / ft_per_pt)
                        inked = inked or (ahead <= far and _inked(page, end, tip, reach=centre["width"] / 2 + 1.0))
                    if not inked and ahead > 0.5 and side <= centre["width"] / 2 + 1.0 and ahead <= BAND_MAX_PT / 2:
                        # the branch ends on the face of a main it tees into (Hamtramck M4-01's 16x6 on the 52x10): a
                        # face line across the run at its end, the named end inside the main, at its centreline
                        def across(s_):
                            x0_, y0_, x1_, y1_ = page["segs"][s_][:4]
                            Ls = math.hypot(x1_ - x0_, y1_ - y0_)
                            return Ls > 0 and abs((x1_ - x0_) * ux + (y1_ - y0_) * uy) / Ls < 0.2 and \
                                _dist_point_seg(end[0], end[1], x0_, y0_, x1_, y1_)[0] <= 1.0
                        grid_all = page.get("_all_grid")
                        if grid_all is None:
                            grid_all = page["_all_grid"] = _seg_grid(page["segs"], range(len(page["segs"])), 16.0)
                        if any(across(s_) for s_ in _near(grid_all, 16.0, end[0], end[1], 2.0)
                               if s_ not in net["segs"] and s_ not in other["segs"]):
                            inked, far = True, BAND_MAX_PT / 2
                    if 0.5 < ahead <= far and side <= centre["width"] and inked:
                        if which == 0:
                            r["points"].insert(0, tip)
                        else:
                            r["points"].append(tip)
                        r["length_pt"] += ahead
                    elif side > centre["width"] and -centre["width"] <= ahead <= BAND_MAX_PT and \
                            side <= BAND_ELBOW_LEG_X * centre["width"]:
                        # the named end lies round a mitred elbow the faces stop pairing at (Weld M1.0's RA: a 2.3 ft
                        # leg from the riser box into the elbow): on to the corner, then turn to the end, each leg
                        # between faces of the duct's width
                        corner = (end[0] + ux * max(ahead, 0.0), end[1] + uy * max(ahead, 0.0))
                        if _between_faces(page, end, corner, centre["width"]) and \
                                _between_faces(page, corner, q, centre["width"]):
                            leg2 = math.hypot(q[0] - corner[0], q[1] - corner[1])
                            pts_ = [corner, q] if math.hypot(corner[0] - end[0], corner[1] - end[1]) > 0.5 else [q]
                            if which == 0:
                                r["points"][:0] = pts_[::-1]
                            else:
                                r["points"].extend(pts_)
                            r["length_pt"] += max(ahead, 0.0) + leg2
                named_span = math.hypot((p["to"][0] - p["from"][0]) * W, (p["to"][1] - p["from"][1]) * H)
                band_len = sum(r["length_pt"] for r in rs)
                if rs and ft_per_pt and named_span * ft_per_pt >= 1.0 and band_len < 0.3 * named_span:
                    # the ends snapped together (onto one fitting, across the band): a sliver is not the run
                    refused.append({"pick": p, "reason": f"the band's centreline between those points is only "
                                    f"{round(band_len * ft_per_pt, 2)} ft though they lie {round(named_span * ft_per_pt, 1)} ft "
                                    "apart: the faces do not pair along this stretch (a fitting outline at each end, a "
                                    "face in another network). Measure one face from/to instead",
                                    "band_reaches_norm": _band_extent(centre, W, H)})
                    continue
                if rs:
                    a, b = rs[0]["points"][0], rs[-1]["points"][-1]
                    sn = {"pick": pi, "network": net["id"], "band_with": other["id"],
                          "from": _band_snap(a, centre, (net, other), W, H, ft_per_pt),
                          "to": _band_snap(b, centre, (net, other), W, H, ft_per_pt)}
                    _off_named(sn, p, W, H, ft_per_pt)
                    snapped.append(sn)
                    if len(rs) > 1:
                        gaps_ = [[round(rs[k]["points"][-1][0] / W, 4), round(rs[k]["points"][-1][1] / H, 4)]
                                 for k in range(len(rs) - 1)]
                        refused.append({"pick": p, "reason": "the band's centreline breaks along this stretch (a face "
                                        "missing, a fitting the faces do not pair through); the pieces either side "
                                        "are measured, the break is not", "breaks_at_norm": gaps_})
            elif p.get("ring") is not None:
                # a closed run drawn as two lines (a pad's curb round its walk): once round the band's centreline
                got = ring_path(centre, (p["ring"][0] * W, p["ring"][1] * H),
                                [(v[0] * W, v[1] * H) for v in p.get("via") or []])
                if not got:
                    refused.append({"pick": p, "reason": "the band's centreline makes no closed loop through that "
                                    "point (the faces stop pairing somewhere round it): give via points round the "
                                    "loop, or ring each face and take the mean",
                                    "band_reaches_norm": _band_extent(centre, W, H)})
                    continue
                rs = _band_path_runs(got)
            else:
                rs = _drop_twin_runs(_band_path_runs({"steps": [(k, centre["nodes"][u], centre["nodes"][v], L)
                                                                for k, (u, v, L, _r) in enumerate(centre["edges"])]}))
            sizes = [lb for lb in (net.get("labels") or []) + (other.get("labels") or []) if lb.get("size")]
            for r in rs:
                # the size written beside this stretch, not the network's first (ITD P4: an 8" duct in a network
                # that also holds 12", 26" and 34" ducts came back 26")
                pts_ = r.get("points") or []
                if sizes and pts_:
                    near_ = min(sizes, key=lambda lb: min(_dist_point_seg(lb["at"][0], lb["at"][1], *a_, *b_)[0]
                                                         for a_, b_ in zip(pts_, pts_[1:] or pts_)))
                    r["size"] = size_key(near_["size"])
                else:
                    r["size"] = size_key(sizes[0]["size"]) if sizes else "unsized"
            for r in rs:
                inner_sys, inner_size = _band_words(page, r.get("points") or [], centre.get("width") or 0.0)
                if inner_sys:
                    r["system"] = inner_sys
                if inner_size and (r["size"] == "unsized" or not sizes):
                    r["size"] = inner_size
            if not rs:
                refused.append({"pick": p, "reason": "the two networks never run side by side as one band's faces"})
                continue
            band_picks.append((net, other, [{**r, "pick": pi} for r in rs]))
            continue
        ring = p.get("ring")
        if ring is None and p.get("from") is None and p.get("to") is None:
            chosen[net["id"]] = None
            whole_pick[net["id"]] = pi
            continue
        if ring is not None:
            got = ring_path(net, (ring[0] * W, ring[1] * H), [(v[0] * W, v[1] * H) for v in p.get("via") or []])
            if not got:
                refused.append({"pick": p, "reason": "no closed loop of this network passes that point: give via "
                                "points round the loop, or measure it as from/to pieces"})
                continue
        elif p.get("from") is None or p.get("to") is None:
            refused.append({"pick": p, "reason": "give both from and to, or neither for the whole network"})
            continue
        else:
            ex = p.get("exact")
            ex_from, ex_to = (ex in (True, "both", "from")), (ex in (True, "both", "to"))
            fa, tb = (p["from"][0] * W, p["from"][1] * H), (p["to"][0] * W, p["to"][1] * H)
            # an end named at a ring's centre (as stops offers it) lands on the run's ink at the ring, then is
            # carried to the centre: never on a turn or tee a pipe's length away (Set E P1.01's HB-1, 0.8 ft)
            # (a ring of the run's own ink is reached by the walk itself)
            others = [n_ for n_ in nets if n_ is not net]
            for k_, q_ in ((0, fa), (1, tb)):
                if not (ex_from, ex_to)[k_] and any(math.hypot(q_[0] - c[0], q_[1] - c[1]) <= NAMED_CENTRE_PT
                                                     for c in rings_at(page, others, q_[0], q_[1], 0.0)) and \
                        not any(math.hypot(q_[0] - c[0], q_[1] - c[1]) <= NAMED_CENTRE_PT for c in device_centres(net, page)):
                    ex_from, ex_to = (True, ex_to) if k_ == 0 else (ex_from, True)
            # where another network lands on this one (a riser on the main) is offered as stop_near, never
            # snapped to unasked: a leader or a crossing run's end beside a named end must not move it
            named_pts = [fa] + [(v[0] * W, v[1] * H) for v in p.get("via") or []] + [tb]
            got = via_path(net, named_pts, exact=(ex_from, ex_to))
            if p.get("walked") and len(named_pts) == 2:
                # a pick list_systems between walked from stops it already chose: measured as it was walked
                got = path(net, fa, tb) or got
            straight = sum(math.hypot(v[0] - u[0], v[1] - u[1]) for u, v in zip(named_pts, named_pts[1:]))
            if got and ft_per_pt and got["length_pt"] > GATE_DETOUR * straight:
                # the walk went the long way round: the run is drawn broken at a gate or an opening between the named
                # points (Jefferson Barracks C-104's chain link, open across its 20' double swing gate, walked 1421 ft
                # round the whole fence for 570): bridge the gap and walk again
                gated = _gate_bridged(net, named_pts, ft_per_pt)
                again = via_path(gated, named_pts, exact=(ex_from, ex_to)) if gated else None
                if again and again["length_pt"] < GATE_SHORTER * got["length_pt"]:
                    net = by_id[net["id"]] = gated
                    got = again
        if not got:
            refused.append({"pick": p, "reason": "no way along this network between those points"})
            continue
        if ring is None and got["length_pt"] <= 0.01 and math.hypot(
                (p["from"][0] - p["to"][0]) * W, (p["from"][1] - p["to"][1]) * H) > 1.0:
            refused.append({"pick": p, "reason": "both ends landed on one point of this network" + (
                ": the stretch between the points is not this network's ink (a symbol, another network): list a "
                "small region there with min_ft 0" if p.get("exact") else
                " (a fitting or device between points this close): for a stub this short give exact: true, which "
                "measures between the nearest ink to each point without snapping to stops")})
            continue
        if p.get("exact") and ft_per_pt and ring is None:
            ex = p.get("exact")
            far = max([math.hypot(got["steps"][0][1][0] - p["from"][0] * W, got["steps"][0][1][1] - p["from"][1] * H)]
                      * (ex in (True, "both", "from"))
                      + [math.hypot(got["steps"][-1][2][0] - p["to"][0] * W, got["steps"][-1][2][1] - p["to"][1] * H)]
                      * (ex in (True, "both", "to")), default=0.0)
            if far * ft_per_pt > EXACT_MAX_FT:
                refused.append({"pick": p, "reason": f"an exact end landed {round(far * ft_per_pt, 1)} ft from its "
                                "point: this network has no ink there (another network draws it, or a symbol)"})
                continue
        if chosen.get(net["id"], set()) is None:
            continue                               # the whole network is already chosen
        if ring is None and got["steps"] and not p.get("walked"):
            # an end named at a riser's or pipe-up's centre is carried there from the ring the walk stops on
            # (Set E P1.00's 2" W from the pipe-up, its 4" RL to the riser: 0.3-0.4 ft short at each ring)
            for key_, named_, at_ in (("start_from", p["from"], got["steps"][0][1]),
                                      ("end_into", p["to"], got["steps"][-1][2])):
                q = (named_[0] * W, named_[1] * H)
                for cx, cy, r in device_centres(net, page) + rings_at(page, nets, at_[0], at_[1], 1.5):
                    if math.hypot(q[0] - cx, q[1] - cy) <= max(0.5 * r, 1.5) and \
                            math.hypot(at_[0] - cx, at_[1] - cy) <= r + 1.5:
                        got[key_] = (cx, cy)
                        break
            if p.get("through_fitting"):
                # the run goes on through a fitting this network does not hold (Bryan SP25's water connection,
                # Jeffcity P101's cleanout to its break): carried to the named end across the drawn ink
                counted = [st for st in got["steps"] if st[3] > 0] or got["steps"]
                ends_ = (("start_from", p["from"], counted[0][1], counted[0][2]),
                         ("end_into", p["to"], counted[-1][2], counted[-1][1]))
                for key_, named_, end_, prev_ in ends_:
                    q = (named_[0] * W, named_[1] * H)
                    if got.get(key_) is None and _carry_through(page, end_, prev_, q, ft_per_pt):
                        got[key_] = q
            # a branch named on the main it tees into, its line stopping short at a glyph: on to the main's centreline
            counted = [st for st in got["steps"] if st[3] > 0] or got["steps"]
            for key_, named_, end_, prev_ in (("start_from", p["from"], counted[0][1], counted[0][2]),
                                              ("end_into", p["to"], counted[-1][2], counted[-1][1])):
                if got.get(key_) is None:
                    tee = _tee_onto_main(net, page, end_, prev_, (named_[0] * W, named_[1] * H), ft_per_pt)
                    if tee is not None:
                        got[key_] = tee
        got["pick"] = pi
        if got["steps"]:
            a, b = got["steps"][0][1], got["steps"][-1][2]
            straight = math.hypot(b[0] - a[0], b[1] - a[1])
            twice = _retraced(net, got["steps"])
            if twice * ft_per_pt > 1.0:
                detours.append({"pick": pi, "network": net["id"], "retraced_ft": round(twice * ft_per_pt, 1),
                                "walked_ft": round(got["length_pt"] * ft_per_pt, 1)})
            if ring is None and not p.get("via") and got["length_pt"] > 2.5 * straight + 20:
                detours.append({"pick": pi, "network": net["id"], "walked_ft": round(got["length_pt"] * ft_per_pt, 1),
                                "straight_ft": round(straight * ft_per_pt, 1)})
        walked.setdefault(net["id"], []).append(got)
        if got["steps"]:
            sn = {"pick": pi, "network": net["id"], "from": _snap_info(net, got["steps"][0][1], W, H, ft_per_pt),
                  "to": _snap_info(net, got["steps"][-1][2], W, H, ft_per_pt)}
            # a walk that ends across a fitting's glyph (its strokes count nothing) is counted only to where the
            # glyph starts: say so, never report the glyph's far side as the measured end (Suwannee P-1.0's CD)
            for side, key_ in (("from", "start_from"), ("to", "end_into")):
                if got.get(key_) is not None:
                    sn[side]["carried_to_centre_norm"] = [round(got[key_][0] / W, 4), round(got[key_][1] / H, 4)]
            counted = [st for st in got["steps"] if st[3] > 0]
            for side, pt, real in (("from", got["steps"][0][1], counted[0][1] if counted else None),
                                   ("to", got["steps"][-1][2], counted[-1][2] if counted else None)):
                if real is not None and math.hypot(real[0] - pt[0], real[1] - pt[1]) > 1.0 and \
                        "carried_to_centre_norm" not in sn[side]:
                    sn[side]["counted_to_norm"] = [round(real[0] / W, 4), round(real[1] / H, 4)]
                    sn[side]["note"] = "the length stops where the fitting's glyph starts; the glyph is not counted"
            if ring is not None:
                sn = {"pick": pi, "network": net["id"], "ring": True,      # a loop's start is anywhere on it
                      "from": {k_: v_ for k_, v_ in sn["from"].items() if k_ != "stop_near"},
                      "to": {k_: v_ for k_, v_ in sn["to"].items() if k_ != "stop_near"}}
            else:
                _junction_info(sn, junctions(net, nets, ft_per_pt, page.get("pens")), got, W, H, ft_per_pt)
                _off_named(sn, p, W, H, ft_per_pt)
            snapped.append(sn)
    out_runs, by_size, per_net = [], defaultdict(float), []
    tees = elbows = devices = 0
    loose, verticals = [], []
    vertical_ft = {str(k).upper(): v for k, v in (vertical_ft or {}).items()}
    here_level = sheet_level(page) if levels and levels.get("levels") else None
    named = named or {}
    for i in walked:
        if i not in chosen:
            chosen[i] = set()
    for i, edge_ids in chosen.items():
        net = by_id[i]
        if edge_ids is None:
            rs = runs(net)
        else:
            rs = [{**r, "pick": got["pick"]} for got in walked.get(i, []) for r in _path_runs(net, got)]
            edge_ids = {k for got in walked.get(i, []) for k in got["edges"]}
        used_nodes = set()
        for k in (range(len(net["edges"])) if edge_ids is None else edge_ids):
            used_nodes.update(net["edges"][k][:2])
        # a stretch's own two ends are where it was cut, never fittings ON it (from the tee, to the elbow)
        cut = set()
        if edge_ids is not None:
            for got in walked.get(i, []):
                if got["steps"]:
                    for q in (got["steps"][0][1], got["steps"][-1][2]):
                        cut.update(v for v in used_nodes
                                   if abs(net["nodes"][v][0] - q[0]) <= 0.5 and abs(net["nodes"][v][1] - q[1]) <= 0.5)
        t = sum(1 for v in net.get("tee_nodes", ()) if v in used_nodes and v not in cut)
        # one elbow per bend: a radius elbow is an arc of chords, a turn at each (Vermillion M310B's two elbows read
        # as four), so turns chained within ELBOW_MERGE_PT are one
        bends = [net["nodes"][v] for v in net.get("turn_nodes", ()) if v in used_nodes and v not in cut]
        e = 0
        left = list(bends)
        while left:
            e += 1
            group = [left.pop()]
            grew = True
            while grew:
                grew = False
                for q in list(left):
                    if any(math.hypot(q[0] - g[0], q[1] - g[1]) < ELBOW_MERGE_PT for g in group):
                        group.append(q)
                        left.remove(q)
                        grew = True
        ev = ends_and_verticals(page, net, used_nodes)
        ends = ev["ends"]
        tees += t
        elbows += e
        devices += net.get("devices", 0) if edge_ids is None else 0
        loose.extend((i, en) for en in ends)
        for vt in ev["verticals"]:
            vt_system = vt["system"] or (named.get(i) or {}).get("system") or net.get("system")
            h = vt["height_ft"]
            src_ = "tag" if h is not None else None
            if h is None and levels:
                # 'UP TO 2ND FLOOR', 'THRU ROOF': the storey it spans, from the set's own level heads
                h = vertical_from_levels(vt["tag"], vt["direction"], levels, here_level)
                src_ = "levels" if h is not None else None
            if h is None and vt_system and vertical_ft.get(vt_system.upper()) is not None:
                h, src_ = vertical_ft[vt_system.upper()], "given"
            elif h is None and vertical_ft.get("*") is not None:
                h, src_ = vertical_ft["*"], "given"
            verticals.append({"network": i, "at_norm": [round(vt["at"][0] / W, 4), round(vt["at"][1] / H, 4)],
                              "tag": vt["tag"], "direction": vt["direction"], "system": vt_system,
                              "size": vt["size"], "height_ft": h, "height_source": src_,
                              "_tag_at": vt["tag_at"], "_tag_d": vt["tag_d"]})
        lf = 0.0
        for r in rs:
            ft = r["length_pt"] * ft_per_pt
            lf += ft
            by_size[r["size"]] += ft
            out_runs.append({"network": i, "pick": r.get("pick", whole_pick.get(i)), "size": r["size"],
                             "length_ft": round(ft, 2),
                             "system": r.get("system") or _one_run_system(net, r["points"], page["segs"]),
                             "points_norm": [[round(x / W, 6), round(y / H, 6)] for x, y in r["points"]]})
        doubled = None
        if edge_ids is None:
            share, width = face_widths(net)
            if share >= 0.35 and width and width >= 2.0:
                doubled = round(share, 2)
        per_net.append({"network": i, "whole": edge_ids is None, "double_line": doubled, "length_ft": round(lf, 2), "runs": len(rs),
                        "tees": t, "elbows": e, "loose_ends": len(ends),
                        "open_ends": sum(1 for en in ends if en["kind"] == "open"), "system": net.get("system")})
    for parts, rs in chain_picks:                # one run drawn as several networks, walked end to end
        lf = 0.0
        for r in rs:
            ft = r["length_pt"] * ft_per_pt
            lf += ft
            by_size[r["size"]] += ft
            out_runs.append({"network": parts[0]["id"], "through": [n_["id"] for n_ in parts], "pick": r.get("pick"),
                             "size": r["size"], "length_ft": round(ft, 2),
                             "system": next((n_.get("system") for n_ in parts if n_.get("system")), None),
                             "points_norm": [[round(x / W, 6), round(y / H, 6)] for x, y in r["points"]]})
        per_net.append({"network": parts[0]["id"], "through": [n_["id"] for n_ in parts], "whole": False,
                        "length_ft": round(lf, 2), "runs": len(rs), "tees": 0, "elbows": 0, "loose_ends": 0,
                        "open_ends": 0, "system": next((n_.get("system") for n_ in parts if n_.get("system")), None)})
    for net, other, rs in band_picks:            # a double-line duct, a trench band: measured on its centreline
        lf = 0.0
        for r in rs:
            ft = r["length_pt"] * ft_per_pt
            lf += ft
            by_size[r["size"]] += ft
            out_runs.append({"network": net["id"], "pick": r.get("pick"), "band_with": other["id"], "size": r["size"],
                             "length_ft": round(ft, 2),
                             "system": r.get("system") or net.get("system") or other.get("system"),
                             "points_norm": [[round(x / W, 6), round(y / H, 6)] for x, y in r["points"]]})
        per_net.append({"network": net["id"], "band_with": other["id"], "whole": False, "length_ft": round(lf, 2),
                        "runs": len(rs), "tees": 0, "elbows": 0, "loose_ends": 0, "open_ends": 0,
                        "system": net.get("system") or other.get("system")})
    # bridge_gaps false: separate picks stay separate (a curb stopped for a crosswalk, a flush ramp)
    bridges = _bridges(out_runs, by_id, W, H, ft_per_pt, page, nets) if bridge_gaps else []
    for b in bridges:
        by_size[b["size"]] += b["length_ft"]
        out_runs.append(b)
    _size_from_reaches(out_runs, by_size, reaches)
    structures = _structure_ends(page, out_runs, by_id, ft_per_pt)
    if to_structure_centres:                    # reaches scheduled MH to MH; off by default (keys stop at the rim too)
        for b in structures:
            by_size[b["size"]] += b["length_ft"]
            out_runs.append(b)
    best_end = {}
    for k_, vt in enumerate(verticals):
        key_ = (vt.pop("_tag_at"), vt["system"])
        d_ = vt.pop("_tag_d")
        if key_ not in best_end or d_ < best_end[key_][0]:
            best_end[key_] = (d_, k_)
    verticals = [verticals[k_] for _d, k_ in sorted(best_end.values(), key=lambda dk: dk[1])]
    for r in out_runs:                           # a walk's legs meet at one point: shown once
        pts_ = r.get("points_norm") or []
        r["points_norm"] = [q for i_, q in enumerate(pts_) if i_ == 0 or q != pts_[i_ - 1]]
    return {"runs": out_runs, "networks": per_net, "refused": refused, "snapped": snapped, "detours": detours,
            "total_lf": round(sum(by_size.values()), 2), "lf_by_size": {k: round(v, 2) for k, v in sorted(by_size.items())},
            "fittings": {"tees": tees, "elbows": elbows}, "devices": devices,
            "bridges": [{"networks": b["bridges"], "length_ft": b["length_ft"], "points_norm": b["points_norm"]}
                        for b in bridges],
            "structure_ends": [{"network": b["network"], "length_ft": b["length_ft"], "points_norm": b["points_norm"],
                                "counted": to_structure_centres} for b in structures],
            "loose_ends": [{"network": i, "kind": en["kind"], "at_norm": [round(en["at"][0] / W, 4), round(en["at"][1] / H, 4)]}
                           for i, en in sorted(loose, key=lambda ie: ie[1]["kind"] != "open")[:40]],
            "loose_end_count": len(loose), "open_end_count": sum(1 for _i, en in loose if en["kind"] == "open"),
            "verticals": verticals[:60], "vertical_count": len(verticals),
            "vertical_lf_by_system": _vertical_totals(verticals),
            "verticals_without_height": sum(1 for vt in verticals if vt["height_ft"] is None),
            **_fixture_drops(loose, by_id, named, fixture_drop_ft, page, ceiling_ft, W, H)}


# a fixture's supply connection above its floor, ft (typical rough-in heights): with the ceiling height, the drop
# a water or gas line makes from the ceiling to it when no height is given
ROUGH_IN_FT = {"LAV": 1.75, "L": 1.75, "SK": 1.75, "S": 1.75, "WC": 0.67, "UR": 3.83, "MS": 3.0, "MB": 3.0,
               "EWC": 2.67, "DF": 2.67, "SH": 4.0, "HB": 2.0}
FIXTURE_TAG = re.compile(r"^\(?(" + "|".join(sorted(ROUGH_IN_FT, key=len, reverse=True)) + r")-?\d{0,3}[A-Z]?\)?$")
FIXTURE_TAG_PT = 48.0       # a fixture's tag this close to a run's end names the fixture it ends on
SUPPLY_SYSTEMS = {"CW", "HW", "HWR", "DCW", "DHW", "DHWR", "TW", "TMW", "W", "G", "NG"}


def _fixture_drops(loose, by_id: dict, named: dict, drop_ft: dict | None, page: dict | None = None,
                   ceiling_ft: float | None = None, W: float = 1.0, H: float = 1.0) -> dict:
    """The measured runs' ends on a fixture or equipment (loose ends 'at_ink' / 'at_device'), counted per system: each
    is a connection reached by a drop or a stub-up the plan does not draw (cold water down to a lavatory, a duct down
    to a diffuser). Given a drop height per system ('*' for all), each end adds it. Else, given the ceiling height, a
    water or gas end at a tagged fixture (L-1, WC-2, UR-1) adds an allowance: the ceiling less that fixture's typical
    rough-in (ROUGH_IN_FT), listed end by end."""
    count = defaultdict(int)
    ends = []
    for i, en in loose:
        if en["kind"] in ("at_ink", "at_device"):
            system = (named.get(i) or {}).get("system") or by_id[i].get("system") or "unnamed"
            count[system] += 1
            ends.append((system, en["at"]))
    drop_ft = {str(k).upper(): v for k, v in (drop_ft or {}).items()}
    lf, allowances = defaultdict(float), []
    for system, at in ends:
        h = drop_ft.get(system.upper(), drop_ft.get("*"))
        if h is not None:
            lf[system] += h
            continue
        if not ceiling_ft or page is None or system.upper() not in SUPPLY_SYSTEMS:
            continue
        tag = None
        for w in page["words"]:
            m = FIXTURE_TAG.match(str(w[4]).upper())
            if not m:
                continue
            d = math.hypot(max(w[0] - at[0], 0.0, at[0] - w[2]), max(w[1] - at[1], 0.0, at[1] - w[3]))
            if d <= FIXTURE_TAG_PT and (tag is None or d < tag[0]):
                tag = (d, str(w[4]), m.group(1))
        if tag is None:
            continue
        drop = round(max(0.0, ceiling_ft - ROUGH_IN_FT[tag[2]]), 2)
        lf[system] += drop
        allowances.append({"system": system, "fixture": tag[1], "at_norm": [round(at[0] / W, 4), round(at[1] / H, 4)],
                           "drop_ft": drop, "basis": f"allowance: ceiling {ceiling_ft} ft less a {tag[2]}'s typical "
                                                     f"rough-in {ROUGH_IN_FT[tag[2]]} ft"})
    return {"fixture_ends_by_system": dict(sorted(count.items())),
            "fixture_drop_lf_by_system": {k: round(v, 2) for k, v in sorted(lf.items())},
            "fixture_drop_allowances": allowances[:60]}


BRIDGE_FT = 8.0          # a manhole, inlet, box or device the run passes through, drawn in another pen
BRIDGE_PT = 72.0         # ...and this many points at most (a 7 ft break at 1/8": Carver E-102's conduit broken for its tag)
BRIDGE_TURN_DEG = 30.0   # the gap carries on the direction of the run ending at it
BRIDGE_RING_TURN_DEG = 60.0   # ...or turns up to this much leaving a cleanout's or a manhole's ring
BRIDGE_RING_PT = 3.0          # an end this close to a ring's circle is on it
BRIDGE_LONG_FT = 25.0     # a gap this long between two long reaches nearly in line...
BRIDGE_LONG_PT = 72.0     # ...and this many points at most
BRIDGE_LONG_COS = math.cos(math.radians(15))   # ...turning at most this much
BRIDGE_ANY_FT = 3.0      # a gap this short (a receptacle or j-box) bridges whatever way the runs leave it
GATE_FT = 25.0           # a run drawn open across a gate or an opening: its two loose ends face each other this far apart
GATE_NEAR_PT = 6.0       # ...each this close to the straight line between the named points
GATE_DETOUR = 1.5        # bridged only when the walk is this many times the named points' straight distance
GATE_SHORTER = 0.8       # ...and the bridged walk this much shorter


def _gate_bridged(net: dict, named: list, ft_per_pt: float) -> dict | None:
    """``net`` with a gap edge across each gate on the way between the named points: two of the network's nodes on the
    straight line between consecutive named points, the line's ink running away from the gap at each (a gate post or
    its swing may hang on the end, so not only loose ends), no ink of the network between them, GATE_FT apart at most.
    None when there is no such gate."""
    nodes, edges = net["nodes"], net["edges"]
    inc = defaultdict(list)
    for e in edges:
        inc[e[0]].append(e[1])
        inc[e[1]].append(e[0])
    lim = GATE_FT / ft_per_pt
    add = []
    for a, b in zip(named, named[1:]):
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        if L <= 0:
            continue
        dx, dy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        on = {v: (nodes[v][0] - a[0]) * dx + (nodes[v][1] - a[1]) * dy for v in inc
              if _dist_point_seg(nodes[v][0], nodes[v][1], *a, *b)[0] <= GATE_NEAR_PT}

        def leaves(v, sign):
            """the line's ink leaves v going ``sign`` along the named line (back toward a: -1)"""
            for o in inc[v]:
                ox, oy = nodes[o][0] - nodes[v][0], nodes[o][1] - nodes[v][1]
                lo = math.hypot(ox, oy)
                if lo > 0.5 and (ox * dx + oy * dy) / lo * sign > 0.9:
                    return True
            return False
        order = sorted(on, key=on.get)
        for u, v in zip(order, order[1:]):
            g = math.hypot(nodes[v][0] - nodes[u][0], nodes[v][1] - nodes[u][1])
            if 0.5 < g <= lim and v not in inc[u] and leaves(u, -1) and leaves(v, 1) \
                    and not leaves(u, 1) and not leaves(v, -1):
                add.append((u, v, g, ("gap", "gate")))
    if not add:
        return None
    out = dict(net, edges=list(edges) + add)
    if net.get("edge_size") is not None:
        out["edge_size"] = list(net["edge_size"]) + ["unsized"] * len(add)
    return out


def _bridges(out_runs, by_id, W, H, ft_per_pt, page=None, nets=None) -> list[dict]:
    """Two picked networks in one pen and linetype whose free ends face each other across a short gap are one run
    broken by a structure (a manhole between sewer reaches, a box on a conduit): the gap is measured as part of the run
    and listed, so the estimator sees every foot that was not drawn as ink."""
    ends = []                                   # (x, y, dx, dy, run index)
    count = defaultdict(int)
    for r in out_runs:
        for q in (r["points_norm"][0], r["points_norm"][-1]):
            count[(r["network"], round(q[0] * W, 1), round(q[1] * H, 1))] += 1
    for k, r in enumerate(out_runs):
        pts = [(x * W, y * H) for x, y in r["points_norm"]]
        if len(pts) < 2:
            continue
        for a, b in ((pts[0], pts[1]), (pts[-1], pts[-2])):
            if count[(r["network"], round(a[0], 1), round(a[1], 1))] > 1:
                continue                        # a stop shared with another run of the same network
            L = math.hypot(a[0] - b[0], a[1] - b[1]) or 1.0
            ends.append((a[0], a[1], (a[0] - b[0]) / L, (a[1] - b[1]) / L, k))
    # an end on a cleanout's or a manhole's ring: the pipe may leave the structure in another direction
    on_ring = set()
    if page is not None:
        for i_, (x, y, _dx, _dy, _k) in enumerate(ends):
            if any(math.hypot(x - cx, y - cy) <= r + BRIDGE_RING_PT for cx, cy, r in rings_at(page, nets or [], x, y, 6.0)):
                on_ring.add(i_)
    cos_turn = math.cos(math.radians(BRIDGE_RING_TURN_DEG))
    limit = min(BRIDGE_PT, BRIDGE_FT / ft_per_pt) if ft_per_pt else BRIDGE_PT
    cos_ok = math.cos(math.radians(BRIDGE_TURN_DEG))
    pairs = []
    for i in range(len(ends)):
        for j in range(i + 1, len(ends)):
            x0, y0, dx0, dy0, k0 = ends[i]
            x1, y1, dx1, dy1, k1 = ends[j]
            r0, r1 = out_runs[k0], out_runs[k1]
            if r0["network"] == r1["network"]:
                continue
            n0, n1 = by_id[r0["network"]], by_id[r1["network"]]
            if n0["pen"] != n1["pen"]:
                continue        # (the linetype may read apart: a dashed sewer's last reach drawn as one long dash,
                                # Lambda C101, Tinker S7 - both were named for the run)
            g = math.hypot(x1 - x0, y1 - y0)
            if g <= 0.5:
                continue
            if g > limit:
                # a longer gap between two long reaches nearly in line (Johns Creek's sewer, 21 ft between reaches
                # turning 7 degrees): bridged only when each reach is three times the gap
                ux_, uy_ = (x1 - x0) / g, (y1 - y0) / g
                if not (ft_per_pt and g * ft_per_pt <= BRIDGE_LONG_FT and g <= BRIDGE_LONG_PT
                        and min(_run_len(r0, W, H), _run_len(r1, W, H)) >= 3 * g
                        and ux_ * dx0 + uy_ * dy0 >= BRIDGE_LONG_COS and -(ux_ * dx1 + uy_ * dy1) >= BRIDGE_LONG_COS):
                    continue
            if _alongside(r0, r1, W, H, max(3 * g, 6.0)):
                continue                        # supply beside return: two runs, not one broken at a box
            ux, uy = (x1 - x0) / g, (y1 - y0) / g
            short = g * ft_per_pt <= BRIDGE_ANY_FT     # across a device box: arcs leave it at any angle
            c0 = cos_turn if i in on_ring else cos_ok
            c1 = cos_turn if j in on_ring else cos_ok
            if not short and (ux * dx0 + uy * dy0 < c0 or -(ux * dx1 + uy * dy1) < c1):
                continue
            pairs.append((g, i, j))
    used, out = set(), []
    for g, i, j in sorted(pairs):
        if i in used or j in used:
            continue
        used.update((i, j))
        (x0, y0, _a, _b, k0), (x1, y1, _c, _d, k1) = ends[i], ends[j]
        r0 = out_runs[k0]
        out.append({"network": r0["network"], "size": r0["size"], "length_ft": round(g * ft_per_pt, 2),
                    "system": r0.get("system"), "bridge": True, "bridges": [r0["network"], out_runs[k1]["network"]],
                    "points_norm": [[round(x0 / W, 6), round(y0 / H, 6)], [round(x1 / W, 6), round(y1 / H, 6)]]})
    return out


def _run_len(r, W, H) -> float:
    pts = [(x * W, y * H) for x, y in r["points_norm"]]
    return sum(math.dist(p, q) for p, q in zip(pts, pts[1:]))


def _alongside(r0, r1, W, H, tol) -> bool:
    """the shorter of two runs lies beside the other (within ``tol`` pt) along most of its length"""
    a = [(x * W, y * H) for x, y in r0["points_norm"]]
    b = [(x * W, y * H) for x, y in r1["points_norm"]]
    la = sum(math.dist(p, q) for p, q in zip(a, a[1:]))
    lb = sum(math.dist(p, q) for p, q in zip(b, b[1:]))
    if la > lb:
        a, b, la = b, a, lb
    if la < 1 or len(b) < 2:
        return False
    samples = []
    for p, q in zip(a, a[1:]):
        n = max(1, int(math.dist(p, q) / max(la / 20, 1.0)))
        samples += [(p[0] + (q[0] - p[0]) * t / n, p[1] + (q[1] - p[1]) * t / n) for t in range(n)]
    close = 0
    for x, y in samples:                       # beside it: the nearest point is along the other run, not its end
        d, t, k = min((*_dist_point_seg(x, y, p[0], p[1], q[0], q[1]), k) for k, (p, q) in enumerate(zip(b, b[1:])))
        at_end = (k == 0 and t <= 0.0) or (k == len(b) - 2 and t >= 1.0)
        if d <= tol and not at_end:
            close += 1
    return close >= 0.6 * len(samples)


STRUCT_MIN_FT, STRUCT_MAX_FT = 1.5, 8.0   # a manhole, inlet, cleanout or pull box the run ends on


def _free_ends(out_runs, W, H):
    """(point, direction out of the run, run index) for each run end no other picked run shares"""
    count = defaultdict(int)
    for r in out_runs:
        for q in (r["points_norm"][0], r["points_norm"][-1]):
            count[(round(q[0] * W, 1), round(q[1] * H, 1))] += 1
    out = []
    for k, r in enumerate(out_runs):
        pts = [(x * W, y * H) for x, y in r["points_norm"]]
        if len(pts) < 2:
            continue
        for a, b in ((pts[0], pts[1]), (pts[-1], pts[-2])):
            if count[(round(a[0], 1), round(a[1], 1))] > 1:
                continue
            L = math.hypot(a[0] - b[0], a[1] - b[1]) or 1.0
            out.append((a, ((a[0] - b[0]) / L, (a[1] - b[1]) / L), k))
    return out


STRUCT_NEAR_MAX = 600           # more short strokes than this round an end is detail (fixtures, text), never a lone structure


def _structure_ends(page, out_runs, by_id, ft_per_pt) -> list[dict]:
    """A run that stops at a structure's rim (a sewer at its manhole, a conduit at its pull box) is measured to the
    structure's centre, as reaches are scheduled MH to MH: the free end of a network's loose node touching a small
    closed outline drawn in another pen, its centre straight ahead."""
    from shapely.geometry import LineString, Point
    from shapely.ops import polygonize
    if not ft_per_pt:
        return []
    W, H = page["W"], page["H"]
    segs = page["segs"]
    grid = _page_index(page)["segs"]
    lo, hi = STRUCT_MIN_FT / ft_per_pt, STRUCT_MAX_FT / ft_per_pt
    out = []
    for (x, y), (dx, dy), k in _free_ends(out_runs, W, H):
        r = out_runs[k]
        if r.get("bridge") or r.get("structure"):
            continue
        net = by_id[r["network"]]
        if not any(math.hypot(net["nodes"][v][0] - x, net["nodes"][v][1] - y) <= 1.0 for v in net.get("loose_nodes", ())):
            continue
        own = set(net["segs"])
        # a structure's rim is drawn in strokes no longer than the structure: the walls and runs crossing a dense
        # floor plan never close one, and polygonizing them cost seconds per end (Berkeley P101: 4.9 s for a box pick)
        near = [i for i in dict.fromkeys(_near(grid, 16.0, x + dx * hi / 2, y + dy * hi / 2, hi)) if i not in own
                and math.hypot(segs[i][2] - segs[i][0], segs[i][3] - segs[i][1]) <= hi]
        if len(near) < 3 or len(near) > STRUCT_NEAR_MAX:
            continue
        best = None
        for poly in polygonize([LineString([segs[i][:2], segs[i][2:4]]) for i in near]):
            bx0, by0, bx1, by1 = poly.bounds
            dim = max(bx1 - bx0, by1 - by0)
            if not lo <= dim <= hi or poly.area < 0.5 * (min(bx1 - bx0, by1 - by0) ** 2):
                continue
            if poly.exterior.distance(Point(x, y)) > END_INK_PT and not poly.contains(Point(x, y)):
                continue
            c = poly.centroid
            ahead = (c.x - x) * dx + (c.y - y) * dy
            side = abs(-(c.x - x) * dy + (c.y - y) * dx)
            if ahead <= 0.5 or side > 0.35 * dim:
                continue
            if best is None or dim < best[0]:
                best = (dim, c.x, c.y, ahead)
        if best:
            _dim, cx, cy, _ah = best
            out.append({"network": r["network"], "size": r["size"], "system": r.get("system"), "structure": True,
                        "length_ft": round(math.hypot(cx - x, cy - y) * ft_per_pt, 2),
                        "points_norm": [[round(x / W, 6), round(y / H, 6)], [round(cx / W, 6), round(cy / H, 6)]]})
    return out


def _vertical_totals(verticals: list[dict]) -> dict:
    out = defaultdict(float)
    for vt in verticals:
        if vt["height_ft"] is not None:
            out[f'{vt["system"] or "unnamed"} {vt["size"] or "unsized"}'] += vt["height_ft"]
    return {k: round(v, 2) for k, v in sorted(out.items())}


# ── enlarged-plan areas: the part of an overall plan drawn again at a larger scale on its own sheet ─────────────────
# Field test 2026-12-04: the pipe inside an enlarged-plan boundary was taken off on the overall plan AND on the enlarged
# plan. The boundary is a broken-line box (dash or dash-dot, drawn as pieces or as a dashed pen) with a callout naming
# the enlarged sheet ('1' over 'P4.01') at or near it.
SHEET_REF = re.compile(r"^[A-Z]{1,2}-?\d{1,3}(?:\.\d{1,3})?[A-Z]?$")
ENLARGED_LINE_MIN_PT = 72.0     # a boundary side is at least an inch long
ENLARGED_PIECE_GAP_PT = 12.0    # a broken line's pieces are this close
ENLARGED_REF_REACH_PT = 72.0    # the callout sits at the box or this near it


def _broken_lines(page) -> list[tuple]:
    """axis-aligned lines drawn broken (pieces of one pen on one line, or a dashed pen): (axis, at, lo, hi, pieces)"""
    groups = defaultdict(list)
    pens = page.get("pens") or []
    for s in page["segs"]:
        x0, y0, x1, y1, pen = s[:5]
        dashed = pen < len(pens) and bool((pens[pen].get("dash") or "").strip())
        if abs(y0 - y1) < 0.3 and abs(x1 - x0) > 0.5:
            groups[("h", round(y0 * 2) / 2, pen)].append((min(x0, x1), max(x0, x1), dashed))
        elif abs(x0 - x1) < 0.3 and abs(y1 - y0) > 0.5:
            groups[("v", round(x0 * 2) / 2, pen)].append((min(y0, y1), max(y0, y1), dashed))
    out = []
    for (axis, at, _pen), parts in groups.items():
        parts.sort()
        run = [parts[0]]
        for p in parts[1:] + [None]:
            if p is not None and p[0] - run[-1][1] <= ENLARGED_PIECE_GAP_PT:
                run.append(p)
                continue
            lo, hi = run[0][0], max(q[1] for q in run)
            if hi - lo >= ENLARGED_LINE_MIN_PT and (len(run) >= 6 or any(q[2] for q in run)):
                out.append((axis, at, lo, hi, len(run)))
            run = [p] if p is not None else []
    return out


def enlarged_areas(page, own_ref: str = "", refs_ok=None) -> list[dict]:
    """[{bbox [x0,y0,x1,y1] pt, ref 'P4.01'}]: broken-line boxes on this sheet with a callout to another sheet.
    ``refs_ok``: when given, only sheet numbers it accepts (the set's enlarged plans) count as callouts."""
    lines = _broken_lines(page)
    hs = [l for l in lines if l[0] == "h"]
    vs = [l for l in lines if l[0] == "v"]
    tol = ENLARGED_PIECE_GAP_PT
    boxes = []
    for i, top in enumerate(hs):
        for bot in hs[i + 1:]:
            y0, y1 = sorted((top[1], bot[1]))
            if y1 - y0 < ENLARGED_LINE_MIN_PT or abs(top[2] - bot[2]) > tol or abs(top[3] - bot[3]) > tol:
                continue
            x0, x1 = min(top[2], bot[2]), max(top[3], bot[3])
            sides = [v for v in vs if (abs(v[1] - x0) <= tol or abs(v[1] - x1) <= tol)
                     and v[2] <= y0 + tol and v[3] >= y1 - tol]
            if any(abs(v[1] - x0) <= tol for v in sides) and any(abs(v[1] - x1) <= tol for v in sides):
                boxes.append((x0, y0, x1, y1))
    out = []
    for x0, y0, x1, y1 in sorted(set(boxes), key=lambda b: (b[2] - b[0]) * (b[3] - b[1])):
        r = ENLARGED_REF_REACH_PT
        for w in page["words"]:
            t = str(w[4]).strip().upper()
            if not SHEET_REF.match(t) or t == own_ref.upper() or (refs_ok is not None and t not in refs_ok):
                continue
            cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
            dx = max(x0 - cx, 0.0, cx - x1)
            dy = max(y0 - cy, 0.0, cy - y1)
            inside_far = x0 < cx < x1 and y0 < cy < y1 and min(cx - x0, x1 - cx, cy - y0, y1 - cy) > r
            if math.hypot(dx, dy) <= r and not inside_far:
                if not any(o["bbox"] == [x0, y0, x1, y1] for o in out):
                    out.append({"bbox": [x0, y0, x1, y1], "ref": t})
                break
    return out


def leave_enlarged(runs: list[dict], areas: list[dict], W: float, H: float, ft_per_pt: float) -> list[dict]:
    """Cut the part of each measured run inside an enlarged-plan area out of it (that pipe is taken off on the enlarged
    sheet). Changes ``runs`` in place; returns [{ref, size, length_ft}] of what was left to the enlarged sheets."""
    from shapely.geometry import LineString, box as sbox
    left = []
    if not areas:
        return left
    for r in list(runs):
        pts = [(x * W, y * H) for x, y in r.get("points_norm") or []]
        if len(pts) < 2:
            continue
        line = LineString(pts)
        if line.length <= 0:
            continue
        keep = line
        for a in areas:
            area = sbox(*a["bbox"])
            inside = keep.intersection(area).length
            if inside > 0:
                left.append({"ref": a["ref"], "size": r.get("size"), "system": r.get("system"),
                             "length_ft": round(inside * ft_per_pt, 2)})
                keep = keep.difference(area)
        if keep.length >= line.length - 1e-6:
            continue
        frac = keep.length / line.length
        r["length_ft"] = round(r["length_ft"] * frac, 2)
        r["on_enlarged_plan"] = sorted({a["ref"] for a in areas if line.intersects(sbox(*a["bbox"]))})
        parts = [g for g in getattr(keep, "geoms", [keep]) if g.length > 0]
        if not parts:
            runs.remove(r)
            continue
        longest = max(parts, key=lambda g: g.length)
        r["points_norm"] = [[round(x / W, 6), round(y / H, 6)] for x, y in longest.coords]
        for g in parts:
            if g is not longest:
                runs.append({**r, "length_ft": round(r["length_ft"] * g.length / keep.length, 2),
                             "points_norm": [[round(x / W, 6), round(y / H, 6)] for x, y in g.coords]})
        r["length_ft"] = round(r["length_ft"] * longest.length / keep.length, 2)
    return left


@functools.lru_cache(maxsize=8)
def _enlarged_sheets_cached(path_str: str, mtime_ns: int) -> frozenset:
    import pdfdoc
    out = set()
    with pdfdoc.open_pdf(Path(path_str)) as doc:
        for page in doc:
            words = pdfdoc.words(page)
            if not any("ENLARGED" in str(w[4]).upper() for w in words):
                continue
            refs = [w for w in words if SHEET_REF.match(str(w[4]).strip().upper())]
            if refs:
                big = max(refs, key=lambda w: w[3] - w[1])       # the title block's sheet number: its largest text
                out.add(str(big[4]).strip().upper())
    return frozenset(out)


def enlarged_sheets(pdf_paths) -> set:
    """sheet numbers of the set's enlarged plans (a page whose text says ENLARGED, numbered by its largest sheet ref)"""
    out = set()
    for p in pdf_paths:
        try:
            out |= _enlarged_sheets_cached(str(p), Path(p).stat().st_mtime_ns)
        except Exception:   # noqa: BLE001 - an unreadable file names no enlarged plan
            continue
    return out


@functools.lru_cache(maxsize=8)
def _isometric_sheets_cached(path_str: str, mtime_ns: int) -> tuple:
    import pdfdoc
    out = []
    with pdfdoc.open_pdf(Path(path_str)) as doc:
        for n, page in enumerate(doc, 1):
            words = pdfdoc.words(page)
            if not any("ISOMETRIC" in str(w[4]).upper() for w in words):
                continue
            refs = [w for w in words if SHEET_REF.match(str(w[4]).strip().upper())]
            big = max(refs, key=lambda w: w[3] - w[1]) if refs else None
            out.append((n, str(big[4]).strip().upper() if big else ""))
    return tuple(out)


def isometric_sheets(pdf_paths) -> list[dict]:
    """[{file, page, sheet}] of the set's pages that draw a piping isometric: the systems tracer does not read their
    pipe (field test 2026-12-04: say so in the result rather than leave the reader to assume it was counted)"""
    out = []
    for p in pdf_paths:
        try:
            for n, ref in _isometric_sheets_cached(str(p), Path(p).stat().st_mtime_ns):
                out.append({"file": Path(p).name, "page": n, "sheet": ref})
        except Exception:   # noqa: BLE001
            continue
    return out
