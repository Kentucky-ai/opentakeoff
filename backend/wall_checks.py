"""Walls takeoff: runs the wall model drew that are probably not walls the GC builds (owner 2026-12-04: "removing false
walls is huge" but "i dont want to miss walls" -- recall first).

Two independent signals must agree before a run is set aside, and a set-aside run is never deleted: it is drawn under
the unpriced condition "Check: probably not a wall" with its reason, one move away from being put back.

Signals, all read from the sheet's own vectors and text layer (no model call):
  A. walk-in box: the run sits on the box round a WALK-IN / COOLER / FREEZER room label (the nearest long line hit in
     each direction from the label is the box; its sides must be room-sized).
  B. construction, either
     B1 single line, no fill: no parallel second face a wall thickness away and no hatch / fill along the run, or
     B2 cooler legend pattern: the hatch along the run is the hatch the sheet's wall legend draws beside a row naming
        a COOLER / FREEZER / WALK-IN wall (same pen, same stroke angle and length): a panel wall by the cooler maker.
Guard: a run with two faces and fill / hatch along most of it is never set aside, unless that hatch IS the cooler
legend pattern (B2) -- the legend itself names it a cooler-maker wall (restaurant floor plan A1.0).
"""
from __future__ import annotations

import functools
import math
import re
from collections import defaultdict
from pathlib import Path

CHECK_TAG = "Check: probably not a wall"

WALKIN_WORD = re.compile(r"^(WALK-?IN|COOLER|FREEZER|COOLER/FREEZER)[/.,:]?$", re.I)
LEGEND_NAME = re.compile(r"COOLER|FREEZER|WALK-?IN", re.I)
STEP_FT = 0.5              # run sampled every half foot
BOX_MIN_FT, BOX_MAX_FT = 3.0, 40.0
BOX_EDGE_MIN_FT = 3.0      # a box side is a long line: never the tag box round the label, a hatch stroke or a door arc
BOX_MARGIN_IN = 24.0       # a run on the box's wall: within 2 ft outside the box found (its side may be a dimension line inside)
FACE_MAX_IN, FACE_MIN_IN = 16.0, 2.0
PARALLEL_DEG = 8.0
SHARE_INSIDE = 0.8         # most of the run on the box
SHARE_SINGLE_FACES = 0.3   # B1: fewer than this share of the run has two faces
SHARE_NO_FILL = 0.2        # B1: and fewer than this has hatch / fill
SHARE_GUARD = 0.5          # guard: two faces + fill along at least half the run
SHARE_LEGEND = 0.6         # B2: the cooler legend's hatch along most of the run


def _seg_dist(px, py, x0, y0, x1, y1):
    dx, dy = x1 - x0, y1 - y0
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / L2))
    return math.hypot(px - (x0 + t * dx), py - (y0 + t * dy))


def _angle(s):
    return math.degrees(math.atan2(s[3] - s[1], s[2] - s[0])) % 180.0


def _adiff(a, b):
    d = abs(a - b) % 180.0
    return min(d, 180.0 - d)


class _Grid:
    def __init__(self, segs, cell=24.0):
        self.cell, self.segs, self.g = cell, segs, defaultdict(list)
        for i, s in enumerate(segs):
            for gx in range(int(min(s[0], s[2]) // cell), int(max(s[0], s[2]) // cell) + 1):
                for gy in range(int(min(s[1], s[3]) // cell), int(max(s[1], s[3]) // cell) + 1):
                    self.g[(gx, gy)].append(i)

    def near(self, x, y, r):
        c = self.cell
        out = set()
        for gx in range(int((x - r) // c), int((x + r) // c) + 1):
            for gy in range(int((y - r) // c), int((y + r) // c) + 1):
                out.update(self.g.get((gx, gy), ()))
        return out


@functools.lru_cache(maxsize=4)
def _fills_cached(path_str: str, page_no: int, mtime_ns: int) -> list:
    """Bounding boxes of the page's filled (non-white) subpaths, in the displayed (rotated) frame: wall poche."""
    import pdfdoc
    doc = pdfdoc.open_pdf(path_str)
    try:
        page = doc[page_no]
        rm = page.rotation_matrix if page.rotation else None
        out = []
        for d in pdfdoc.shared_drawings(page, extended=True):
            if "f" not in (d.get("type") or ""):
                continue
            c = d.get("fill")
            if not c or (len(c) >= 3 and min(c[:3]) >= 0.96):
                continue
            pts = []
            for it in d.get("items", ()):
                if it[0] == "re":
                    r = it[1]
                    pts += [(r.x0, r.y0), (r.x1, r.y1)]
                elif it[0] == "qu":
                    q = it[1]
                    pts += [(q.ul.x, q.ul.y), (q.lr.x, q.lr.y), (q.ur.x, q.ur.y), (q.ll.x, q.ll.y)]
                else:
                    pts += [(p.x, p.y) for p in it[1:] if hasattr(p, "x")]
            if not pts:
                continue
            if rm:
                pts = [(q.x, q.y) for q in (pdfdoc.Point(p) * rm for p in pts)]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            out.append((min(xs), min(ys), max(xs), max(ys)))
        return out
    finally:
        try:
            doc.close()
        except Exception:  # noqa: BLE001
            pass


def _fills(pdf_path: Path, page_no: int) -> list:
    return _fills_cached(str(pdf_path), page_no, pdf_path.stat().st_mtime_ns)


def _lines(words):
    """Words grouped into text lines (same baseline, small gaps)."""
    ws = sorted(words, key=lambda w: (round((w[1] + w[3]) / 2), w[0]))
    lines = []
    for w in ws:
        cy, h = (w[1] + w[3]) / 2, max(1.0, w[3] - w[1])
        for ln in lines:
            last = ln[-1]
            if abs((last[1] + last[3]) / 2 - cy) <= 0.4 * h and 0 <= w[0] - last[2] <= 1.2 * h:
                ln.append(w)
                break
        else:
            lines.append([w])
    return lines


def room_labels(words) -> list[tuple]:
    """WALK-IN / COOLER / FREEZER room labels: a short line of their own, no digits (not a dimension like
    9'-0" FREEZER), no WALL / MFG (not a legend or key note)."""
    out = []
    for ln in _lines(words):
        txt = " ".join(w[4] for w in ln).upper()
        if any(w[3] - w[1] > w[2] - w[0] for w in ln):
            continue                          # turned text: a dimension string's note (16'-0" FREEZER), not a room name
        if len(ln) > 3 or re.search(r"\d|WALL|MFG|BY |PANEL|NOTE", txt):
            continue
        if any(WALKIN_WORD.match(w[4]) for w in ln) or re.search(r"WALK[- ]?IN", txt):
            x0, y0 = min(w[0] for w in ln), min(w[1] for w in ln)
            x1, y1 = max(w[2] for w in ln), max(w[3] for w in ln)
            out.append((x0, y0, x1, y1, txt))
    return out


def _box(lab, segs, grid, fpp):
    """The box round a label: the nearest long line crossed going left, right, up and down from it."""
    cx, cy = (lab[0] + lab[2]) / 2, (lab[1] + lab[3]) / 2
    long_pt = BOX_EDGE_MIN_FT / fpp
    reach = BOX_MAX_FT / fpp
    hits = {}
    for i in grid.near(cx, cy, reach):
        s = segs[i]
        if math.hypot(s[2] - s[0], s[3] - s[1]) < long_pt:
            continue
        x0, y0, x1, y1 = s[:4]
        if min(y0, y1) <= cy <= max(y0, y1) and abs(y1 - y0) > 1e-6 and _adiff(_angle(s), 90) <= PARALLEL_DEG:
            x = x0 + (cy - y0) * (x1 - x0) / (y1 - y0)
            if x < lab[0]:
                hits["l"] = max(hits.get("l", -1e9), x)
            elif x > lab[2]:
                hits["r"] = min(hits.get("r", 1e9), x)
        if min(x0, x1) <= cx <= max(x0, x1) and abs(x1 - x0) > 1e-6 and _adiff(_angle(s), 0) <= PARALLEL_DEG:
            y = y0 + (cx - x0) * (y1 - y0) / (x1 - x0)
            if y < lab[1]:
                hits["t"] = max(hits.get("t", -1e9), y)
            elif y > lab[3]:
                hits["b"] = min(hits.get("b", 1e9), y)
    if len(hits) < 4:
        return None
    w, h = (hits["r"] - hits["l"]) * fpp, (hits["b"] - hits["t"]) * fpp
    if not (BOX_MIN_FT <= w <= BOX_MAX_FT and BOX_MIN_FT <= h <= BOX_MAX_FT):
        return None
    return (hits["l"], hits["t"], hits["r"], hits["b"])


def legend_patterns(words, segs, grid) -> set:
    """The hatch strokes drawn as the sample beside a legend row naming a cooler / freezer / walk-in WALL:
    {(pen, angle bucket, length 0.5 pt)} seen at least 5 times in the sample."""
    sig = set()
    for ln in _lines(words):
        txt = " ".join(w[4] for w in ln).upper()
        if not (LEGEND_NAME.search(txt) and "WALL" in txt):
            continue
        x0, y0, y1 = min(w[0] for w in ln), min(w[1] for w in ln), max(w[3] for w in ln)
        cy, h = (y0 + y1) / 2, max(4.0, y1 - y0)
        count = defaultdict(int)
        for i in grid.near(x0 - 100, cy, 110):
            s = segs[i]
            if not (x0 - 220 <= min(s[0], s[2]) and max(s[0], s[2]) <= x0 - 2):
                continue
            if not (cy - 2 * h <= min(s[1], s[3]) and max(s[1], s[3]) <= cy + 2 * h):
                continue
            a = _angle(s)
            L = math.hypot(s[2] - s[0], s[3] - s[1])
            if _adiff(a, 0) <= 10 or L < 3.0:
                continue                      # the sample's face lines: any wall has them
            count[(s[4], round(a / 15) * 15 % 180, round(L * 2) / 2)] += 1
        sig |= {k for k, n in count.items() if n >= 5}
    return sig


def _samples(pts, step):
    out = []
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        L = math.hypot(x1 - x0, y1 - y0)
        if L <= 0:
            continue
        n = max(1, int(L // step))
        a = math.degrees(math.atan2(y1 - y0, x1 - x0)) % 180.0
        for k in range(n):
            t = (k + 0.5) / n
            out.append((x0 + t * (x1 - x0), y0 + t * (y1 - y0), a))
    return out


def _evidence(sx, sy, a, segs, grid, fills, fpp, half_pt, sig, pens=None):
    """At one sample: (two faces, hatch/fill, cooler legend hatch, heaviest face pen width (0 when none), the
    parallel lines' signed offsets across the run)."""
    face_max, face_min = FACE_MAX_IN / 12 / fpp, FACE_MIN_IN / 12 / fpp
    nx, ny = -math.sin(math.radians(a)), math.cos(math.radians(a))
    sides = {1: [], -1: []}
    hatch = legend = False
    offs, near_w = [], []
    for i in grid.near(sx, sy, face_max):
        s = segs[i]
        L = math.hypot(s[2] - s[0], s[3] - s[1])
        d = _seg_dist(sx, sy, *s[:4])
        if d > face_max:
            continue
        sa = _angle(s)
        if _adiff(sa, a) <= PARALLEL_DEG and L >= 0.75 / fpp:
            # a face: its offset from the sample, measured across the run
            mx, my = (s[0] + s[2]) / 2 - sx, (s[1] + s[3]) / 2 - sy
            off = mx * nx + my * ny
            # the face must run past the sample (its projection covers it)
            ux, uy = math.cos(math.radians(a)), math.sin(math.radians(a))
            p0 = (s[0] - sx) * ux + (s[1] - sy) * uy
            p1 = (s[2] - sx) * ux + (s[3] - sy) * uy
            tol = 0.25 / fpp
            if min(p0, p1) <= tol and max(p0, p1) >= -tol:
                sides[1 if off >= 0 else -1].append(abs(off))
                offs.append((off, L))
                w = float(pens[s[4]].get("width_pt") or 0) if pens and len(s) > 4 and s[4] < len(pens) else 0.0
                near_w.append((abs(off), 1 if off >= 0 else -1, w))
        elif d <= half_pt and L <= 2.0 / fpp:
            hatch = True
            if sig and (s[4], round(sa / 15) * 15 % 180, round(L * 2) / 2) in sig:
                legend = True
    two = any(face_min <= p + q <= face_max for p in sides[1] for q in sides[-1])
    if not two:
        # the run may sit on one face (a centreline drawn on a face line): two faces on one side
        for side in (1, -1):
            v = sorted(sides[side])
            if any(face_min <= v[j] - v[i] <= face_max for i in range(len(v)) for j in range(i + 1, len(v))):
                two = True
    fill = hatch or any(b[0] <= sx <= b[2] and b[1] <= sy <= b[3] and min(b[2] - b[0], b[3] - b[1]) * fpp <= 2.0
                        for b in fills)
    # the pen of the line nearest the run on each side (the run's own faces, never a heavier wall beyond them)
    face_w = max((min((v for v in near_w if v[1] == side), default=(0, 0, 0.0))[2] for side in (1, -1)), default=0.0)
    return two, fill, legend, face_w, offs


# ── counter / casework edge and grab bar / accessory (restaurant floor plan A1.0) ────────────────────────────────────

CASEWORK_WORD = re.compile(r"\b(COUNTERS?|CASEWORK|MILLWORK|CABINETS?|CAB\.?|SHELF|SHELVING|SHELVES|BENCH|VANITY|"
                           r"WORK\s?TOP|COUNTERTOP)\b", re.I)
RESTROOM_WORD = re.compile(r"\b(RESTROOMS?|TOILETS?|BATH(ROOM)?|WOMEN'?S?|MEN'?S?|UNISEX|LAVATORY|W\.?C\.?)\b", re.I)
CASEWORK_NEAR_FT = 10.0    # counter rule A: a casework word this close to the stretch
LIGHT_PEN = 0.6            # counter rule B: every line along the stretch under 0.6 x the sheet's wall pen
STRETCH_MIN_FT = 2.0       # a counter stretch shorter than this is never cut out of a run
SHARE_STRETCH_FILL = 0.4   # counter: a stretch with fill along this much is a wall (ticks / leaders crossing are less)
BRIDGE_SAMPLES = 3         # counter: up to 1 1/2 ft of other ink along a stretch is bridged
SHARE_WHOLE = 0.9          # a counter stretch covering this much of the run sets the whole run aside
GRAB_ON = False            # grab rule NOT shipped: lost 2 real key walls (3.6 LF) on the 55 verified key sheets 12-04
GRAB_MAX_FT = 4.0          # grab rule A: a run this short ...
GRAB_GAP_IN = (0.75, 2.5)  # grab rule B: a bar is two parallel lines this far apart ...
GRAB_OFF_IN = (1.0, 8.0)   # ... standing off the run this far, on one side
GRAB_BAR_MAX_FT = 4.0      # ... each line no longer than a grab bar (42" bar + returns)
SHARE_GRAB = 0.6           # ... along most of the run


def _wall_pen(segs, pens, grid, fpp) -> float:
    """The sheet's wall pen width: the pen of most length among long lines (3 ft+) with a parallel partner a wall
    thickness away. 0 when the sheet has none."""
    long_pt, fmin, fmax = 3.0 / fpp, FACE_MIN_IN / 12 / fpp, FACE_MAX_IN / 12 / fpp
    tot = defaultdict(float)
    for i, s in enumerate(segs):
        L = math.hypot(s[2] - s[0], s[3] - s[1])
        if L < long_pt or len(s) < 5 or s[4] >= len(pens):
            continue
        a, mx, my = _angle(s), (s[0] + s[2]) / 2, (s[1] + s[3]) / 2
        for j in grid.near(mx, my, fmax):
            if j == i:
                continue
            t = segs[j]
            if math.hypot(t[2] - t[0], t[3] - t[1]) < long_pt / 3 or _adiff(_angle(t), a) > 2:
                continue
            if fmin <= _seg_dist(mx, my, *t[:4]) <= fmax:
                tot[float(pens[s[4]].get("width_pt") or 0)] += L
                break
    return max(tot, key=tot.get) if tot else 0.0


def _labels(words, rx) -> list[tuple]:
    """Text lines carrying a word of rx (any orientation): (x0, y0, x1, y1, text)."""
    out = []
    for ln in _lines(words):
        txt = " ".join(w[4] for w in ln)
        if rx.search(txt):
            out.append((min(w[0] for w in ln), min(w[1] for w in ln), max(w[2] for w in ln), max(w[3] for w in ln),
                        txt.upper()))
    for w in words:                                      # turned words (8'-0" COUNTER up a dimension) one by one
        if w[3] - w[1] > w[2] - w[0] and rx.search(w[4]):
            out.append((w[0], w[1], w[2], w[3], w[4].upper()))
    return out


def _restroom_labels(words) -> list[tuple]:
    """Restroom room names: a short line of their own, no digits, not a note."""
    out = []
    for ln in _lines(words):
        txt = " ".join(w[4] for w in ln).upper()
        if len(ln) > 3 or re.search(r"\d|NOTE|ACCESSOR|FIXTURE|WALL|SEE ", txt) or not RESTROOM_WORD.search(txt):
            continue
        out.append((min(w[0] for w in ln), min(w[1] for w in ln), max(w[2] for w in ln), max(w[3] for w in ln), txt))
    return out


def _box_dist(x, y, b):
    return math.hypot(max(b[0] - x, 0, x - b[2]), max(b[1] - y, 0, y - b[3]))


def _stretches(flags, step_pt):
    """Runs of True samples, gaps of up to BRIDGE_SAMPLES bridged: [(first, last)] sample indices."""
    out, i, n = [], 0, len(flags)
    while i < n:
        if not flags[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and flags[j + 1]:
            j += 1
        if out and i - out[-1][1] - 1 <= BRIDGE_SAMPLES:
            out[-1] = (out[-1][0], j)         # a gap of a sample or three (a leader or dimension line on it) is bridged
        else:
            out.append((i, j))
        i = j + 1
    return out


def _cut(pts, t0, t1):
    """The polyline between arc lengths t0 and t1 (page points)."""
    out, acc = [], 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        L = math.hypot(x1 - x0, y1 - y0)
        if L <= 0:
            continue
        a, b = max(t0, acc), min(t1, acc + L)
        if a < b:
            p = [x0 + (a - acc) / L * (x1 - x0), y0 + (a - acc) / L * (y1 - y0)]
            q = [x0 + (b - acc) / L * (x1 - x0), y0 + (b - acc) / L * (y1 - y0)]
            if not out or math.dist(out[-1], p) > 1e-6:
                out.append(p)
            out.append(q)
        acc += L
    return out


def _arc_samples(pts, step):
    """_samples with each sample's arc length along the run."""
    out, acc = [], 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        L = math.hypot(x1 - x0, y1 - y0)
        if L <= 0:
            continue
        n = max(1, int(L // step))
        for k in range(n):
            out.append(acc + (k + 0.5) / n * L)
        acc += L
    return out, acc


def _grab_bar(offs, fpp) -> bool:
    """Two short parallel lines (a bar's length, not a wall's layer lines running on) 3/4"-2 1/2" apart, both on one
    side of the run, 1"-8" off it, no such pair mirrored on the other side: a grab bar's tube."""
    lo, hi = GRAB_GAP_IN[0] / 12 / fpp, GRAB_GAP_IN[1] / 12 / fpp
    olo, ohi = GRAB_OFF_IN[0] / 12 / fpp, GRAB_OFF_IN[1] / 12 / fpp

    bar_max = GRAB_BAR_MAX_FT / fpp

    def pairs(side, a, b, short=True):
        v = sorted(abs(o) for o, L in offs if o * side > 0 and (L <= bar_max or not short))
        return [(v[i], v[j]) for i in range(len(v)) for j in range(i + 1, len(v)) if lo <= v[j] - v[i] <= hi
                and a <= v[i] and v[j] <= b]
    for side in (1, -1):
        for p in pairs(side, olo, ohi):
            # one side only: the same pair mirrored on the other side is a wall's two faces drawn with their layers
            if not pairs(-side, p[0] - lo, p[1] + lo, short=False):
                return True
    return False


# ── fur-down / soffit (restaurant floor plan A1.0 keynote: "FRAMED FUR DOWN, FINISHES AT 6'-8" A.F.F.") ──────────────
# A run the documents tie to a FUR DOWN / SOFFIT / BULKHEAD note is overhead framing: booked under its own PRICED
# framing condition (LF), its bottom elevation read from the note when printed. Evidence only from the text layer: a
# keynote bubble whose leader lands on the run (the bubble's number is a keynote legend row naming a fur-down) or a
# short label of its own beside the run. Without it the run keeps its other checks.

FURDOWN_TAG = "Fur-down / soffit framing"
FURDOWN_WORD = re.compile(r"\bFUR(?:RED)?[\s-]*DOWNS?\b|\bFURDOWNS?\b|\bSOFFITS?\b|\bBULKHEADS?\b", re.I)
AFF_RE = re.compile(r"(\d{1,2})\s*'\s*-?\s*(\d{1,2})?(?:\s+\d/\d)?\s*\"?\s*(?:A[\s.,]*F[\s.,]*F|ABOVE\s+(?:THE\s+)?(?:FINISH(?:ED)?\s+)?FLOOR)", re.I)
KEYNUM_RE = re.compile(r"^\d{1,2}[A-Z]?\.?$")
FURDOWN_TIP_FT = 1.5       # a leader tip this close to the run ties the keynote to it
FURDOWN_LABEL_FT = 3.0     # a fur-down label of its own (a short line, not a notes paragraph) this close
LABEL_MAX_WORDS = 6
SHARE_FURDOWN_FACES = 0.5  # a whole run with two faces along this much is a wall, whatever note is beside it


def _aff(text: str) -> float | None:
    m = AFF_RE.search(text or "")
    return round(int(m.group(1)) + (int(m.group(2) or 0)) / 12.0, 4) if m else None


def furdown_legend(words) -> dict:
    """Keynote legend rows naming a fur-down / soffit / bulkhead: {number: (row text, bottom_ft | None)}. A row is a
    bare number word with text starting just right of it on its line; the row runs on over the lines below it up to the
    next number."""
    lines = []
    for ln in _lines(words):                               # a number joined onto its row's text starts a line of its own
        if len(ln) > 1 and KEYNUM_RE.match(ln[0][4].strip()):
            lines += [[ln[0]], ln[1:]]
        else:
            lines.append(ln)
    nums = [w for w in words if KEYNUM_RE.match(w[4].strip()) and w[2] - w[0] < 3 * (w[3] - w[1])]
    out = {}
    for n in nums:
        cy, h = (n[1] + n[3]) / 2, max(1.0, n[3] - n[1])
        row = [ln for ln in lines if abs((ln[0][1] + ln[0][3]) / 2 - cy) <= 0.5 * h and 0 < ln[0][0] - n[2] <= 4 * h
               and not KEYNUM_RE.match(ln[0][4].strip())]
        if not row:
            continue
        first = min(row, key=lambda ln: ln[0][0] - n[2])
        x0 = first[0][0]
        nxt = min((m[1] for m in nums if abs(m[0] - n[0]) <= h and m[1] > n[1] + 0.5 * h), default=n[1] + 6 * h)
        body = [first] + sorted((ln for ln in lines if abs(ln[0][0] - x0) <= h and n[3] < ln[0][1] < nxt
                                 and ln[0][1] - n[3] <= 4 * h), key=lambda ln: ln[0][1])
        text = " ".join(" ".join(w[4] for w in ln) for ln in body)
        if FURDOWN_WORD.search(" ".join(w[4] for w in first)) or FURDOWN_WORD.search(text[:120]):
            out.setdefault(n[4].strip().rstrip(".").upper(), (text.strip(), _aff(text), (n[0], n[1], n[2], n[3])))
    return out


def _ring_round(w, segs, grid) -> bool:
    """A bubble round the number word: short strokes (a flattened circle / ellipse / hexagon) on at least three sides of
    it, within a few text heights."""
    cx, cy, h = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2, max(1.0, w[3] - w[1])
    rx, ry = (w[2] - w[0]) / 2 + 2.5 * h, 1.6 * h
    sides = set()
    for i in grid.near(cx, cy, rx + h):
        s = segs[i]
        if math.hypot(s[2] - s[0], s[3] - s[1]) > 2.5 * h:
            continue
        for x, y in ((s[0], s[1]), (s[2], s[3])):
            dx, dy = x - cx, y - cy
            if abs(dx) <= rx and abs(dy) <= ry and (abs(dx) > (w[2] - w[0]) / 2 + 0.2 * h or abs(dy) > 0.45 * h):
                if abs(dx) > (w[2] - w[0]) / 2 + 0.5 * h:
                    sides.add("R" if dx > 0 else "L")
                elif abs(dy) > 0.45 * h:
                    sides.add("B" if dy > 0 else "T")
    return len(sides) >= 3


def _leader_tips(w, segs, grid) -> list[tuple]:
    """The far ends of the leaders leaving a keynote bubble (a line starting on the bubble, longer than the bubble),
    followed over joined strokes up to three hops."""
    cx, cy, h = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2, max(1.0, w[3] - w[1])
    rx, ry = (w[2] - w[0]) / 2 + 2.2 * h, 1.3 * h
    inside = lambda x, y: abs(x - cx) <= rx and abs(y - cy) <= ry   # noqa: E731
    tips = []
    for i in grid.near(cx, cy, rx + h):
        s = segs[i]
        a, b = (s[0], s[1]), (s[2], s[3])
        if inside(*a) == inside(*b) or math.dist(a, b) < 1.5 * h:
            continue
        cur, seen = (b if inside(*a) else a), {i}
        for _ in range(3):
            nxt = [j for j in grid.near(cur[0], cur[1], 1.0) if j not in seen
                   and min(math.dist(cur, segs[j][:2]), math.dist(cur, segs[j][2:4])) <= 0.75
                   and math.hypot(segs[j][2] - segs[j][0], segs[j][3] - segs[j][1]) >= 1.5 * h]
            if len(nxt) != 1:
                break
            t = segs[nxt[0]]
            seen.add(nxt[0])
            cur = (t[2], t[3]) if math.dist(cur, t[:2]) <= math.dist(cur, t[2:4]) else (t[0], t[1])
        tips.append(cur)
    return tips


def furdown_marks(words, segs, grid) -> list[dict]:
    """What ties a place on the sheet to a fur-down note: [{"kind": "keynote" | "label", "at": [(x, y)] (leader tips)
    or "box": label box, "text", "bottom_ft", "ref"}]."""
    marks = []
    legend = furdown_legend(words)
    for w in words:
        key = w[4].strip().rstrip(".").upper()
        if key not in legend or not KEYNUM_RE.match(w[4].strip()):
            continue
        text, bottom, lbox = legend[key]
        if (w[0], w[1], w[2], w[3]) == lbox or not _ring_round(w, segs, grid):
            continue
        tips = _leader_tips(w, segs, grid)
        if tips:
            marks.append({"kind": "keynote", "at": tips, "text": text, "bottom_ft": bottom, "ref": f"keynote {key}"})
    for ln in _lines(words):
        txt = " ".join(x[4] for x in ln)
        if len(ln) > LABEL_MAX_WORDS or not FURDOWN_WORD.search(txt):
            continue
        if any(KEYNUM_RE.match(x[4].strip()) for x in ln[:1]):
            continue
        box = (min(x[0] for x in ln), min(x[1] for x in ln), max(x[2] for x in ln), max(x[3] for x in ln))
        if any(box[1] - 2 <= m[2][1] <= box[3] + 2 for m in [v for v in legend.values()] if 0 < box[0] - m[2][2] <= 40):
            continue                                       # the legend's own row
        marks.append({"kind": "label", "box": box, "text": txt.strip(), "bottom_ft": _aff(txt), "ref": "label"})
    return marks


def furdown_for(pts, marks, fpp) -> dict | None:
    """The fur-down note tied to this run (page-point verts), or None: a leader tip within 1 1/2 ft of it, else a label
    within 3 ft. {"reason", "bottom_ft", "source"}."""
    if len(pts) < 2:
        return None
    segs = list(zip(pts, pts[1:]))
    dist = lambda x, y: min(_seg_dist(x, y, a[0], a[1], b[0], b[1]) for a, b in segs)   # noqa: E731
    for m in marks:
        if m["kind"] == "keynote":
            hit = any(dist(x, y) * fpp <= FURDOWN_TIP_FT for x, y in m["at"])
        else:
            b = m["box"]
            hit = min(_box_dist(x, y, b) for x, y, _ in _samples(pts, STEP_FT / fpp) or [(*pts[0], 0)]) * fpp <= FURDOWN_LABEL_FT
        if hit:
            note = m["text"][:90]
            bottom = m["bottom_ft"]
            return {"reason": f"{m['ref']}: {note}" + ("" if m["kind"] == "keynote" else " (label beside it)"),
                    "bottom_ft": bottom, "source": f"{m['ref']} \"{note}\"", "kind": m["kind"]}
    return None


def check_runs(pdf_path, page_no: int, fpp: float, runs: list[dict]) -> list[dict]:
    """runs: [{"verts": [[x, y] in page points, displayed frame], "thickness_in": float | None}]. Returns per run
    {"flag": bool, "reason": str, "rule": str, "signals": {...}, "pieces": [...]} -- flag True only when two independent
    signals of one rule agree:
      cooler   the walk-in box AND (single line no fill OR the legend's cooler hatch), guard: two faces + fill;
      counter  a casework word (COUNTER / CASEWORK / MILLWORK / CABINET / SHELF ...) within 10 ft AND no fill with every
               line nearest it (each side) in a pen lighter than the sheet's wall pen -- per stretch: a stretch of 2 ft+ inside a
               longer run comes back in "pieces" ({"verts", "reason", "rule"}) and the rest of the run stays;
      grab_bar a short run (under 4 ft) on a restroom box AND a grab bar's tube (two thin parallel lines standing off
               it on one side) along most of it."""
    import linear_networks
    pdf_path = Path(pdf_path)
    pg = linear_networks.read_page(pdf_path, page_no)
    segs, pens = pg["segs"], pg.get("pens") or []
    grid = _Grid(segs)
    labels = room_labels(pg["words"])
    boxes = [(lab, b) for lab in labels if (b := _box(lab, segs, grid, fpp))]
    case_labs = _labels(pg["words"], CASEWORK_WORD)
    rr_boxes = [(lab, b) for lab in _restroom_labels(pg["words"]) if (b := _box(lab, segs, grid, fpp))]
    marks = furdown_marks(pg["words"], segs, grid)
    out = []
    if not (boxes or case_labs or rr_boxes or marks):
        return [{"flag": False, "reason": "", "rule": "", "signals": {}, "pieces": []} for _ in runs]
    fills = _fills(pdf_path, page_no)
    sig = legend_patterns(pg["words"], segs, grid) if boxes else set()
    wall_w = _wall_pen(segs, pens, grid, fpp) if case_labs else 0.0
    margin = BOX_MARGIN_IN / 12 / fpp
    step = STEP_FT / fpp
    for r in runs:
        pts = r["verts"]
        sm = _samples(pts, step)
        res = {"flag": False, "reason": "", "rule": "", "signals": {}, "pieces": []}
        out.append(res)
        if not sm:
            continue
        half = max(4.0, float(r.get("thickness_in") or 6.0) / 2 + 3.0) / 12 / fpp
        ev = [_evidence(x, y, a, segs, grid, fills, fpp, half, sig, pens) for x, y, a in sm]
        two = sum(e[0] for e in ev) / len(ev)
        fill = sum(e[1] for e in ev) / len(ev)
        both = sum(e[0] and e[1] for e in ev) / len(ev)
        s = res["signals"]
        s.update({"two_faces": round(two, 2), "fill": round(fill, 2), "faces_and_fill": round(both, 2)})
        fd = furdown_for(pts, marks, fpp) if marks and two < SHARE_FURDOWN_FACES else None
        if fd and both < SHARE_GUARD:
            # a fur-down note on a run drawn as a single line (no wall's two faces along most of it): overhead framing,
            # its own condition (multifamily eval: "SOFFIT COFFER" labels beside real two-face unit walls)
            res.update(fur_down=fd)
            s["fur_down"] = fd["source"]
            continue
        # cooler / freezer
        if boxes:
            hit = [next((lab for lab, b in boxes if b[0] - margin <= x <= b[2] + margin and b[1] - margin <= y <= b[3] + margin),
                        None) for x, y, _ in sm]
            labs = [h for h in hit if h]
            best = (len(labs) / len(sm), max(labs, key=labs.count) if labs else boxes[0][0])
            leg = sum(e[2] for e in ev) / len(ev)
            s.update({"in_walkin_box": round(best[0], 2), "label": best[1][4], "cooler_legend_hatch": round(leg, 2)})
            a_sig = best[0] >= SHARE_INSIDE
            b1 = two < SHARE_SINGLE_FACES and fill < SHARE_NO_FILL
            b2 = bool(sig) and leg >= SHARE_LEGEND
            guard = both >= SHARE_GUARD and not b2
            if a_sig and (b1 or b2) and not guard:
                what = ("drawn in the legend's cooler / freezer wall hatch (by the cooler maker)" if b2
                        else "a single line with no wall fill")
                res.update(flag=True, rule="cooler",
                           reason=f"on the {best[1][4].title()} box, {what}: probably not a wall the GC builds")
                continue
        # grab bar / accessory: the whole (short) run
        L_pt = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
        if GRAB_ON and rr_boxes and L_pt * fpp < GRAB_MAX_FT:
            rr = next((lab for lab, b in rr_boxes
                       if all(b[0] - margin <= x <= b[2] + margin and b[1] - margin <= y <= b[3] + margin for x, y, _ in sm)), None)
            bar = sum(_grab_bar(e[4], fpp) for e in ev) / len(ev)
            s.update({"restroom": rr[4] if rr else "", "grab_bar": round(bar, 2)})
            if rr and bar >= SHARE_GRAB:
                res.update(flag=True, rule="grab_bar",
                           reason=f"a {L_pt * fpp:.1f} ft piece in the {rr[4].title()} along a grab bar / accessory "
                                  "(two thin parallel lines standing off the wall): probably not a wall")
                continue
        # counter / casework edge, stretch by stretch
        if case_labs and wall_w > 0:
            near = CASEWORK_NEAR_FT / fpp
            flags = []
            for (x, y, _), e in zip(sm, ev):
                lab = min(case_labs, key=lambda b: _box_dist(x, y, b))
                light = 0 < e[3] < LIGHT_PEN * wall_w
                flags.append(_box_dist(x, y, lab) <= near and light)
            s.update({"casework_light": round(sum(flags) / len(flags), 2), "wall_pen_pt": wall_w})
            arcs, total = _arc_samples(pts, step)
            if len(arcs) != len(flags):
                continue
            pieces = []
            for i, j in _stretches(flags, step):
                t0 = 0.0 if i == 0 else (arcs[i - 1] + arcs[i]) / 2
                t1 = total if j == len(arcs) - 1 else (arcs[j] + arcs[j + 1]) / 2
                if (t1 - t0) * fpp < STRETCH_MIN_FT or sum(ev[k][1] for k in range(i, j + 1)) / (j - i + 1) >= SHARE_STRETCH_FILL:
                    continue                          # short, or filled (a dimension tick or leader crossing is not)
                x, y, _ = sm[(i + j) // 2]
                lab = min(case_labs, key=lambda b: _box_dist(x, y, b))
                why = (f"beside casework ({lab[4][:30].strip()} {_box_dist(x, y, lab) * fpp:.0f} ft away), drawn in a lighter "
                       "pen than the sheet's walls with no fill: probably a counter / casework or overhead line, not a wall")
                cv = _cut(pts, t0, t1)
                pieces.append({"t": (t0, t1), "verts": cv, "reason": why, "rule": "counter",
                               **({"fur_down": f} if marks and (f := furdown_for(cv, marks, fpp)) else {})})
            if not pieces:
                continue
            if sum(p["t"][1] - p["t"][0] for p in pieces) >= SHARE_WHOLE * total:
                res.update(flag=True, rule="counter", reason=pieces[0]["reason"],
                           **({"fur_down": f} if marks and (f := furdown_for(pts, marks, fpp)) else {}))
            else:
                res["pieces"] = pieces
                res["total_pt"] = total
    return out


def _keep_pieces(pts, pieces, total):
    """The run between the set-aside pieces: [(t0, t1, verts)] of what stays."""
    out, t = [], 0.0
    for p in sorted(pieces, key=lambda p: p["t"]):
        if p["t"][0] - t > 1e-6:
            out.append((t, p["t"][0], _cut(pts, t, p["t"][0])))
        t = p["t"][1]
    if total - t > 1e-6:
        out.append((t, total, _cut(pts, t, total)))
    return out


def flag_items(project_id: str, items: list[dict]) -> int:
    """The walls takeoff's runs (page-fraction verts): each one two signals call not a GC wall gets it["not_a_wall"] =
    reason. Existing-to-remain runs are checked too (a false wall never hides under "Existing to remain"): one flagged
    loses "existing" and keeps "was_existing". A counter stretch inside a longer run is cut out of it: the run is
    split, the stretch appended as its own item (id "<id>:x<k>") set aside, the rest kept (ids "<id>:k<k>"), LF shared
    by drawn length. A run (or stretch) tied to a fur-down / soffit note is booked as one instead (it["fur_down"]).
    Returns how many items were set aside or booked as fur-downs. Never raises: a sheet that cannot be read flags nothing."""
    import logging

    import page_tools
    import plan_models
    import store
    pdir = store.PROJECTS_DIR / project_id
    try:
        reads = plan_models.cached(pdir, "walls") or {}
    except Exception:  # noqa: BLE001
        reads = {}
    n = 0
    for sheet in sorted({i["sheet_id"] for i in items}):
        mine = [i for i in items if i["sheet_id"] == sheet and len(i.get("verts") or []) >= 2 and not i.get("not_a_wall")]
        read = reads.get(sheet) or {}
        fpp = float(read.get("fpp") or 0)
        if not mine or fpp <= 0:
            continue
        try:
            import linear_networks
            file, page = page_tools.parse_key(sheet)
            path = pdir / "source" / Path(file).name
            pg = linear_networks.read_page(path, page - 1)
            W, H = pg["W"], pg["H"]
            res = check_runs(path, page - 1, fpp, [{"verts": [[x * W, y * H] for x, y in i["verts"]],
                                                    "thickness_in": (i.get("wall_band") or {}).get("thickness_in")}
                                                   for i in mine])
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).warning("wall_checks: %s unreadable", sheet, exc_info=True)
            continue
        for i, r in zip(mine, res):
            if r.get("fur_down"):
                _book_furdown(i, r["fur_down"])
                n += 1
            elif r["flag"]:
                i["not_a_wall"] = r["reason"]
                i["check_rule"] = r["rule"]
                if i.pop("existing", None):
                    i["was_existing"] = True
                n += 1
            elif r.get("pieces"):
                pts = [[x * W, y * H] for x, y in i["verts"]]
                total = r["total_pt"]
                lf = float((i.get("qty") or {}).get("lf") or 0)
                base = dict(i)
                keep = _keep_pieces(pts, r["pieces"], total)
                parts = [(k, False) for k in keep] + [((p["t"][0], p["t"][1], p["verts"]), p) for p in r["pieces"]]
                first = True
                for kk, ((t0, t1, verts), p) in enumerate(sorted(parts, key=lambda q: q[0][0])):
                    if len(verts) < 2:
                        continue
                    tgt = i if first else dict(base)
                    first = False
                    tgt.update({"id": f"{base['id']}:{'x' if p else 'k'}{kk}", "verts": [[x / W, y / H] for x, y in verts],
                                "qty": {**(base.get("qty") or {}), "lf": round(lf * (t1 - t0) / total, 2)},
                                "split_from": base["id"]})
                    if p and p.get("fur_down"):
                        _book_furdown(tgt, p["fur_down"])
                        n += 1
                    elif p:
                        tgt["not_a_wall"] = p["reason"]
                        tgt["check_rule"] = p["rule"]
                        if tgt.pop("existing", None):
                            tgt["was_existing"] = True
                        n += 1
                    if tgt is not i:
                        items.append(tgt)
    return n


def _book_furdown(item: dict, fd: dict) -> None:
    """The run is overhead framing the documents name a fur-down / soffit: booked under FURDOWN_TAG (priced, framing,
    LF), never the unpriced check condition; an existing flag goes (the note names new work)."""
    item["fur_down"] = dict(fd)
    item.pop("not_a_wall", None)
    item.pop("check_rule", None)
    if item.pop("existing", None):
        item["was_existing"] = True
    item["label"] = f"fur-down: {fd['reason']}"[:120]


# ── wall types from the legend's hatch (12-04) ─────────────────────────────────────────────────────────────────────────
# A WALL TYPES legend of hatch swatches with no tags (restaurant floor plan A1.0: 3-5/8" stud, 6" stud, 1-hour rated, cooler
# by the C/F maker) types a run by the hatch drawn in it: wall_types.takeoff reads every legend-hatch chain on the plan
# (stroke width, colour, angles; thickness picks between two types sharing a hatch). A model run lying along a chain gets
# that chain's type, stretch by stretch (the hood wall: 3-5/8" stud, a 1-hour rated stretch at the hood, 3-5/8" stud). Only
# the documents type a run: a run with no legend hatch along it stays a question.
TYPE_REACH_IN = 1.0        # a sample within half the chain's thickness + this of its centreline lies on it (3" typed A1.0's exterior walls by the stud liner drawn beside them)
TYPE_MIN_FT = 1.0          # a typed / untyped stretch shorter than this joins its longer neighbour (corners, hatch ends)


def short_type_label(text: str) -> str:
    """The condition name of a legend-only wall type: its build-up, as the project record names it (_swatch_types)."""
    return str(text or "").strip().upper()[:40].rstrip(" .,")


def _type_at(x, y, a, chains, reach_pt):
    best, bd = None, None
    for c in chains:
        axis, cc, a0, a1, t = c["_g"]
        if axis == "h":
            if min(a, 180 - a) > 10:
                continue
            perp, along = abs(y - cc), x
        else:
            if abs(a - 90) > 10:
                continue
            perp, along = abs(x - cc), y
        if perp <= t / 2 + reach_pt and a0 - reach_pt <= along <= a1 + reach_pt and (bd is None or perp < bd):
            best, bd = c, perp
    return best


def _type_stretches(pts, chains, fpp):
    """[(t0, t1, chain | None)] along the run (page points), short stretches joined to their longer neighbour."""
    step = STEP_FT / fpp
    sm = _samples(pts, step)
    arcs, total = _arc_samples(pts, step)
    if not sm or len(arcs) != len(sm):
        return [(0.0, total, None)]
    reach = TYPE_REACH_IN / 12 / fpp
    lab = [_type_at(x, y, a, chains, reach) for x, y, a in sm]
    st = []
    for k, c in enumerate(lab):
        key = c["type"] if c else None
        t0 = 0.0 if k == 0 else (arcs[k - 1] + arcs[k]) / 2
        t1 = total if k == len(arcs) - 1 else (arcs[k] + arcs[k + 1]) / 2
        if st and st[-1][2] == key:
            st[-1][1] = t1
        else:
            st.append([t0, t1, key, c])
    while len(st) > 1:
        k = min(range(len(st)), key=lambda i: st[i][1] - st[i][0])
        if (st[k][1] - st[k][0]) * fpp >= TYPE_MIN_FT:
            break
        nb = [i for i in (k - 1, k + 1) if 0 <= i < len(st)]
        j = max(nb, key=lambda i: st[i][1] - st[i][0])
        st[j][0], st[j][1] = min(st[j][0], st[k][0]), max(st[j][1], st[k][1])
        del st[k]
        m = []
        for s in st:
            if m and m[-1][2] == s[2]:
                m[-1][1] = s[1]
            else:
                m.append(s)
        st = m
    return [(s[0], s[1], s[3]) for s in st]


def legend_hatch_types(project_id: str, items: list[dict]) -> int:
    """The walls takeoff's runs (page-fraction verts) the sheet's WALL TYPES legend types by its hatch: it["legend_type"] =
    {label, text, ...} for the stretch's type when the legend calls it new work of ours (an existing or by-others type is
    left to the other checks). A run whose stretches carry different types is split ("<id>:t<k>"), LF shared by drawn
    length. Runs set aside, booked as fur-downs or existing are not typed. Returns how many runs (or stretches) were typed.
    Never raises."""
    import logging

    import page_tools
    import plan_models
    import store
    import wall_types
    pdir = store.PROJECTS_DIR / project_id
    try:
        reads = plan_models.cached(pdir, "walls") or {}
    except Exception:  # noqa: BLE001
        reads = {}
    n = 0
    for sheet in sorted({i["sheet_id"] for i in items}):
        mine = [i for i in items if i["sheet_id"] == sheet and len(i.get("verts") or []) >= 2
                and not (i.get("not_a_wall") or i.get("fur_down") or i.get("existing") or i.get("code"))]
        fpp = float((reads.get(sheet) or {}).get("fpp") or 0)
        if not mine or fpp <= 0:
            continue
        try:
            file, _page = page_tools.parse_key(sheet)
            res = wall_types.takeoff_sheet(pdir / "source", f"{Path(file).name}#{_page}", fpp)
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).warning("legend hatch types: %s unreadable", sheet, exc_info=True)
            continue
        if not res.get("ok") or not res.get("runs"):
            continue
        rows = {t["label"]: t for t in res.get("types") or []}
        import pdfdoc
        with pdfdoc.open_pdf(pdir / "source" / Path(file).name) as doc:
            W, H = doc[_page - 1].rect.width, doc[_page - 1].rect.height
        chains = []
        for r in res["runs"]:
            (x0, y0), (x1, y1) = [(p[0] * W, p[1] * H) for p in r["line_norm"]]
            c = (y0 + y1) / 2 if r["axis"] == "h" else (x0 + x1) / 2
            a0, a1 = sorted((x0, x1) if r["axis"] == "h" else (y0, y1))
            chains.append({**r, "_g": (r["axis"], c, a0, a1, float(r["thickness_pt"]))})
        for i in mine:
            pts = [[x * W, y * H] for x, y in i["verts"]]
            st = _type_stretches(pts, chains, fpp)
            if not any(c for _, _, c in st):
                continue
            total = st[-1][1] or 1.0
            lf = float((i.get("qty") or {}).get("lf") or 0)
            base = dict(i)
            for k, (t0, t1, c) in enumerate(st):
                tgt = i if k == 0 else dict(base)
                if len(st) > 1:
                    verts = _cut(pts, t0, t1)
                    if len(verts) < 2:
                        continue
                    tgt.update({"id": f"{base['id']}:t{k}", "verts": [[x / W, y / H] for x, y in verts],
                                "qty": {**(base.get("qty") or {}), "lf": round(lf * (t1 - t0) / total, 2)},
                                "split_from": base["id"]})
                ty = rows.get(c["type"]) if c else None
                if ty and ty.get("ours"):
                    label = short_type_label(ty["label"])
                    tgt["legend_type"] = {"label": label, "text": ty["label"], "sheet_id": sheet,
                                          "reason": f"drawn in the WALL TYPES legend's hatch for \"{ty['label']}\""}
                    tgt["label"] = f"{label} · legend hatch"
                    n += 1
                if tgt is not i:
                    items.append(tgt)
    return n


# ── stud liner tight against an exterior wall (restaurant kitchen exterior wall) ─────────────────────────────────────
# The model's wall band often takes an exterior wall and the stud liner framed tight against its inside face as one
# wall (A1.0: north wall + 3-5/8" liner, south wall + 6" liner). The PDF draws the liner's own face line inside / beside
# the band: two wall-pen lines a wall thickness apart (the exterior wall) and a third, a stud depth + board beyond one
# of them. Where that third line runs along the band for 2 ft+ the liner is booked as its own run.

LINER_ON = False           # NOT shipped until it passes the CLEAN-31 / 55-key-run gate (see wall_checks_liner eval)
LINER_GAP_IN = (2.5, 7.5)  # a liner: 2-1/2" / 3-5/8" / 6" stud + board, face line to face line
LINER_REACH_IN = 9.0       # face lines looked for this far beyond the band's half thickness
LINER_PEN = 0.9            # every line counted is in the sheet's wall pen (x this) or heavier
LINER_PARALLEL_DEG = 3.0
LINER_MERGE_IN = 0.75      # lines closer than this across the run are one face
LINER_MIN_FT = 6.0       # a 5 ft equipment block (A1.0 keynote 4 / 6 boxes on the west wall) is not a liner
LINER_LINE_MIN_FT = 1.0
WALL_GAP_IN = (3.0, 16.0)  # the wall the band found: two faces this far apart


def _face_offsets(x, y, ux, uy, segs, pens, grid, reach, min_w, fpp):
    """Signed offsets (across the run, page points) of the wall-pen lines parallel to it that run past (x, y)."""
    nx, ny = -uy, ux
    a = math.degrees(math.atan2(uy, ux)) % 180.0
    offs = []
    tol = 1.0 / 12 / fpp
    for i in grid.near(x, y, reach):
        s = segs[i]
        L = math.hypot(s[2] - s[0], s[3] - s[1])
        if L < LINER_LINE_MIN_FT / fpp or _adiff(_angle(s), a) > LINER_PARALLEL_DEG:
            continue
        if min_w > 0 and (len(s) < 5 or s[4] >= len(pens) or float(pens[s[4]].get("width_pt") or 0) < min_w):
            continue
        p0 = (s[0] - x) * ux + (s[1] - y) * uy
        p1 = (s[2] - x) * ux + (s[3] - y) * uy
        if min(p0, p1) > tol or max(p0, p1) < -tol:
            continue
        o = ((s[0] + s[2]) / 2 - x) * nx + ((s[1] + s[3]) / 2 - y) * ny
        if abs(o) <= reach:
            offs.append(o)
    offs.sort()
    merged, m = [], LINER_MERGE_IN / 12 / fpp
    for o in offs:
        if merged and o - merged[-1][-1] <= m:
            merged[-1].append(o)
        else:
            merged.append([o])
    return [sum(g) / len(g) for g in merged]


def _liner_at(offs, half_pt, fpp):
    """(liner centre offset, gap in) at one sample, or None: the wall pair the band sits on and a third face a liner's
    depth beyond one side of it (not both: a wall between two liners is not read)."""
    k = 12 * fpp
    wmin, wmax = WALL_GAP_IN[0] / k, WALL_GAP_IN[1] / k
    best = None
    for i in range(len(offs) - 1):
        a, b = offs[i], offs[i + 1]
        if not (wmin <= b - a <= wmax):
            continue
        d = 0.0 if a <= 0 <= b else min(abs(a), abs(b))
        if d <= half_pt and (best is None or d < best[0]):
            best = (d, i)
    if best is None:
        return None
    i = best[1]
    lo, hi = LINER_GAP_IN[0] / k, LINER_GAP_IN[1] / k
    hits = []
    if i >= 1 and lo <= offs[i] - offs[i - 1] <= hi:
        hits.append(((offs[i] + offs[i - 1]) / 2, (offs[i] - offs[i - 1]) * k))
    if i + 2 < len(offs) and lo <= offs[i + 2] - offs[i + 1] <= hi:
        hits.append(((offs[i + 1] + offs[i + 2]) / 2, (offs[i + 2] - offs[i + 1]) * k))
    return hits[0] if len(hits) == 1 else None


def liner_runs(pdf_path, page_no: int, fpp: float, runs: list[dict]) -> list[list[dict]]:
    """runs: [{"verts": [[x, y] page points, displayed frame], "thickness_in"}] (exterior runs). Per run the stud liner
    stretches drawn tight against it: [{"verts", "thickness_in" (face to face), "t": (t0, t1)}], each 2 ft+ along one
    straight leg of the run, offset onto the liner's own centreline."""
    import linear_networks
    pg = linear_networks.read_page(Path(pdf_path), page_no)
    segs, pens = pg["segs"], pg.get("pens") or []
    grid = _Grid(segs)
    wall_w = _wall_pen(segs, pens, grid, fpp)
    min_w = LINER_PEN * wall_w if wall_w > 0 else 0.0
    step = STEP_FT / fpp
    out = []
    for r in runs:
        pts = r["verts"]
        half = float(r.get("thickness_in") or 6.0) / 2 / 12 / fpp
        reach = half + LINER_REACH_IN / 12 / fpp
        pieces, acc = [], 0.0
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            L = math.hypot(x1 - x0, y1 - y0)
            if L < LINER_MIN_FT / fpp:
                acc += L
                continue
            ux, uy = (x1 - x0) / L, (y1 - y0) / L
            n = max(1, int(L // step))
            ts = [(j + 0.5) * L / n for j in range(n)]
            hit = [_liner_at(_face_offsets(x0 + t * ux, y0 + t * uy, ux, uy, segs, pens, grid, reach, min_w, fpp), half, fpp)
                   for t in ts]
            # one liner per stretch: same side, centre within 1" of the stretch's first sample
            flags = []
            for h in hit:
                flags.append(h is not None)
            for i, j in _stretches(flags, step):
                got = [h for h in hit[i:j + 1] if h]
                for sgn in (1, -1):
                    mine = sorted(h for h in got if (h[0] > 0) == (sgn > 0))
                    if len(mine) < max(2, 0.6 * (j - i + 1)):
                        continue
                    o, gap = mine[len(mine) // 2]
                    t0 = 0.0 if i == 0 else (ts[i - 1] + ts[i]) / 2
                    t1 = L if j == n - 1 else (ts[j] + ts[j + 1]) / 2
                    if (t1 - t0) * fpp < LINER_MIN_FT:
                        continue
                    nx, ny = -uy, ux
                    pieces.append({"verts": [[x0 + t0 * ux + o * nx, y0 + t0 * uy + o * ny],
                                             [x0 + t1 * ux + o * nx, y0 + t1 * uy + o * ny]],
                                   "thickness_in": round(gap, 1), "t": (acc + t0, acc + t1)})
            acc += L
        out.append(pieces)
    return out


def liner_items(project_id: str, items: list[dict]) -> int:
    """The walls takeoff's exterior runs (page-fraction verts) with a stud liner drawn tight against them: each liner
    stretch appended as its own run ("<id>:ln<k>", interior, LF its drawn length, it["liner_of"] = the wall's id) so the
    legend hatch typing and the takeoff book it as the liner it is. The exterior run keeps its LF. Returns how many
    liner runs were added. Never raises."""
    import logging

    import page_tools
    import plan_models
    import store
    pdir = store.PROJECTS_DIR / project_id
    try:
        reads = plan_models.cached(pdir, "walls") or {}
    except Exception:  # noqa: BLE001
        reads = {}
    n = 0
    for sheet in sorted({i["sheet_id"] for i in items}):
        mine = [i for i in items if i["sheet_id"] == sheet and len(i.get("verts") or []) >= 2
                and (i.get("model_kind") or "") == "exterior" and not (i.get("not_a_wall") or i.get("fur_down"))]
        fpp = float((reads.get(sheet) or {}).get("fpp") or 0)
        if not mine or fpp <= 0:
            continue
        try:
            import linear_networks
            file, page = page_tools.parse_key(sheet)
            path = pdir / "source" / Path(file).name
            pg = linear_networks.read_page(path, page - 1)
            W, H = pg["W"], pg["H"]
            res = liner_runs(path, page - 1, fpp, [{"verts": [[x * W, y * H] for x, y in i["verts"]],
                                                    "thickness_in": (i.get("wall_band") or {}).get("thickness_in")}
                                                   for i in mine])
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).warning("liner split: %s unreadable", sheet, exc_info=True)
            continue
        for i, pieces in zip(mine, res):
            for k, p in enumerate(pieces):
                lf = math.dist(*p["verts"]) * fpp
                it = {k_: v for k_, v in i.items() if k_ not in ("wall_band", "legend_type", "code")}
                it.update({"id": f"{i['id']}:ln{k}", "verts": [[x / W, y / H] for x, y in p["verts"]],
                           "qty": {"lf": round(lf, 2)}, "model_kind": "interior", "liner_of": i["id"],
                           "label": f"stud liner · drawn face line ({p['thickness_in']:.1f}\" face to face)",
                           "wall_band": {"kind": "interior", "thickness_in": p["thickness_in"]}})
                items.append(it)
                n += 1
    return n
