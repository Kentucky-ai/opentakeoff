"""Backbone 4 (grids): the column grid lines of a plan sheet, read from flattened vector PDFs (no CAD layers).

A column grid is a labelled bubble (a circle, 8-60 pt across, holding one short label: A, 12, A.5, E10) with a line leaving it
straight along the sheet's axes. The line is often dash-dot, and often drawn only as a stub past the bubble. Door tags,
keynotes and room tags are bubbles too; a grid is told from them by structure: its line leaves the bubble along an axis, and
grid bubbles stand in rows (three or more at one height for vertical grids, or one position for horizontal ones), or its
line runs a long way across the sheet.

Measured against key A (CAD grid layers, eval/indexers/grids). Backbone plan: tester 2026-11-04 (backbones_lambda_plan.md, sec. 5)."""
from __future__ import annotations

import math
import os
import re

READER_VERSION = 4                     # v4: label-less grids on, filtered by the step-B vote (UNL_VOTE); polyline bubbles still off
LABEL = re.compile(r'^(?:[A-Z]{1,2}(?:\.\d{1,2})?|\d{1,3}(?:\.\d{1,2})?|[A-Z]{1,2}\d{1,3}(?:\.\d)?|\d{1,3}[A-Z])$')
BUBBLE_MIN, BUBBLE_MAX = 8.0, 60.0     # bubble diameter (pt)
ROUND = (0.75, 1.33)                   # bubble width / height
RUN_LATERAL = 0.2                      # a run's pieces lie within this many diameters of the bubble's centre line
RUN_START = 1.0                        # its first piece starts within this many diameters of the bubble's edge
RUN_GAP = 0.03                         # dashes join across gaps up to this share of the sheet's long side
RUN_MIN = 0.5                          # it is drawn for at least this many diameters
ROW_MIN = 3                            # bubbles in a row (vertical grids: one height; horizontal: one x) confirm each other
ROW_TOL = 0.35                         # ...within this many diameters
LONG_RUN = 0.25                        # or the run is this long a share of the sheet: confirmed alone
POLY_ROUND = 0.2                       # a polyline bubble's corners lie within this share of its mean radius
CONFIDENT = 0.75                       # outputs at or above this are confident; below are questions
UNLABELLED = os.getenv("OTP_GRIDS_UNLABELLED", "1") == "1"                     # grids from label-less bubbles on sheets with no readable grid label. OFF: on the 23
                                       # hand-labelled sheets (11-06) it adds recall .311->.399 but drops precision .816->.623 unfiltered;
                                       # with the step-B vote below (fit on CAD-mine train, 11-06) val recall .438->.552, precision .791->.808
# step B vote for label-less grids: keep one when 3 of 4 hold (eval/indexers/grids/uf_fit.py; train CV precision .888)
UNL_VOTE = {"drawn": 0.3,      # run drawn >= this share of the sheet's long side
            "cross": 2,        # crosses >= this many other-axis grids (grids form a lattice)
            "outside": 0.0,    # bubble at or past the edge of the sheet's ink core (5-95% of segment midpoints), in diameters
            "rad_cv": 0.1}     # bubble diameters in its row agree (spread <= this)
POLYLINE_BUBBLES = os.getenv("OTP_GRIDS_POLYLINE", "0") == "1"               # bubbles drawn as straight-segment outlines (circles, hexagons). OFF: recall .311->.451,
                                       # precision .816->.647; as a question tier both give 293 questions at 41% (> the 5% rate)
LABEL_REACH = 0.6                      # a label belongs to the nearest bubble whose centre is within this many diameters
DEDUPE = 3.0                           # one label on one axis within this many points is one grid
TITLE_REACH = 8.0                      # a view title's bubble: words of its title sit along the line within this many diameters
TITLE_LATERAL = 1.0                    # ...and this many diameters to its side
TITLE_WORDS = 2                        # this many real words (3+ letters) along it make it a title bar, not a grid line


def _round_polygon(items, r) -> bool:
    """A closed outline of >= 6 straight segments whose corners all sit about one radius from its centre: a circle drawn as a
    polyline (a multifamily plan (1-I113), project-oak A-614: no curve items at all) or a hexagon bubble (two hotel plans (A2.06))."""
    pts = [it[1] for it in items if it[0] == "l"] + [items[-1][2]] if items and items[-1][0] == "l" else [it[1] for it in items if it[0] == "l"]
    if len(pts) < 6:
        return False
    cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
    ds = [math.hypot(p.x - cx, p.y - cy) for p in pts]
    m = sum(ds) / len(ds)
    return m > 0 and max(abs(d - m) for d in ds) <= POLY_ROUND * m and math.hypot(pts[0].x - pts[-1].x, pts[0].y - pts[-1].y) <= 0.15 * (r.width + r.height)


POLY = set()          # (x, y, d) of bubbles drawn as polylines on the current page (question tier)


def _bubbles(drawings) -> list[tuple]:
    out = []
    POLY.clear()
    for d in drawings:
        items = d.get("items") or []
        r = d.get("rect")
        if r is None or not items:
            continue
        curved = any(it[0] == "c" for it in items)
        if not curved and not (POLYLINE_BUBBLES and all(it[0] == "l" for it in items) and _round_polygon(items, r)):
            continue
        w, h = r.width, r.height
        if BUBBLE_MIN <= w <= BUBBLE_MAX and BUBBLE_MIN <= h <= BUBBLE_MAX and ROUND[0] <= w / max(h, 1e-6) <= ROUND[1]:
            b = ((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2, (w + h) / 2)
            out.append(b)
            if not curved:
                POLY.add(b)
    return out


def _segments(drawings) -> list[tuple]:
    segs = []
    for d in drawings:
        if d.get("color") is None and d.get("fill") is not None:
            continue                                # filled shapes are not grid lines
        for it in d.get("items") or []:
            if it[0] == "l":
                segs.append((it[1].x, it[1].y, it[2].x, it[2].y))
    return segs


def _run(segs, bx, by, bd, ax, gap):
    """The run of axis-parallel segments leaving the bubble along ``ax``: (pos, near end, far end, length drawn, pieces) or None."""
    parts = []
    for x1, y1, x2, y2 in segs:
        dx, dy = x2 - x1, y2 - y1
        ln = math.hypot(dx, dy)
        if ln < 1:
            continue
        if ax == "v" and abs(dx) <= ln * 0.0175 and abs((x1 + x2) / 2 - bx) <= RUN_LATERAL * bd:
            parts.append(((x1 + x2) / 2, min(y1, y2), max(y1, y2)))
        elif ax == "h" and abs(dy) <= ln * 0.0175 and abs((y1 + y2) / 2 - by) <= RUN_LATERAL * bd:
            parts.append(((y1 + y2) / 2, min(x1, x2), max(x1, x2)))
    if not parts:
        return None
    c = by if ax == "v" else bx
    best = None
    for sign in (1, -1):
        side = [p for p in parts if (p[2] > c if sign > 0 else p[1] < c)]
        side.sort(key=lambda p: p[1] if sign > 0 else -p[2])
        edge = c + sign * bd / 2
        cur, drawn, pos, n = None, 0.0, [], 0
        for q, lo, hi in side:
            near, far = (lo, hi) if sign > 0 else (hi, lo)
            if cur is None:
                if abs(near - edge) > RUN_START * bd:
                    break
                cur = far
            elif (near - cur) * sign <= gap:
                if (far - cur) * sign > 0:
                    cur = far
            else:
                break
            drawn += hi - lo
            pos.append(q)
            n += 1
        if cur is not None and drawn >= RUN_MIN * bd and (best is None or drawn > best[3]):
            best = (sum(pos) / len(pos), edge, cur, drawn, n)
    return best


def _divided(segs, b, ax) -> bool:
    """A line across the bubble through its centre, square to its run: a detail / section callout's divided circle (number over
    sheet, "1B / A8.01", San Lorenzo A3.01), not a grid bubble. A grid's own line or a dash along it can cross its bubble."""
    bx, by, bd = b
    for x1, y1, x2, y2 in segs:
        ln = math.hypot(x2 - x1, y2 - y1)
        if ln < 0.7 * bd or ln > 1.3 * bd:
            continue
        if (abs(y2 - y1) > 0.05 * ln) if ax == "v" else (abs(x2 - x1) > 0.05 * ln):
            continue                                # not square to the run
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        if math.hypot(mx - bx, my - by) <= 0.15 * bd:
            return True
    return False


def _through_bubbles(bubbles, b, ax, r) -> bool:
    """The run passes through other grid bubbles' centres: the line joining a stack of grid bubbles at the plan's edge, not this
    bubble's grid line (e_usrcdc A-sheets: horizontal grids 1-28 whose bubbles stand in one column on a vertical line). Only
    labelled bubbles count: a grid line crosses tag circles ("FT-1") inside the plan (Anchorage FS5 M300 grid 3)."""
    bx, by, bd = b
    pos, lo, hi = r[0], min(r[1], r[2]), max(r[1], r[2])
    for ox, oy, od in bubbles:
        if (ox, oy) == (bx, by):
            continue
        across, along = (ox, oy) if ax == "v" else (oy, ox)
        if abs(across - pos) <= 0.25 * od and lo < along < hi:
            return True
    return False


def _title_bar(words, b, ax, r) -> bool:
    """Words of a view title sit along the line next to the bubble (Anchorage FS5 M300 "1 HEATING PLAN", FS41 M204)."""
    bx, by, bd = b
    pos, edge, far = r[0], r[1], r[2]
    lo, hi = sorted((edge, edge + (TITLE_REACH * bd if far >= edge else -TITLE_REACH * bd)))
    n = 0
    for w in words:
        t = str(w[4])
        if sum(ch.isalpha() for ch in t) < 3:
            continue
        cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
        along, across = (cy, cx) if ax == "v" else (cx, cy)
        if lo <= along <= hi and abs(across - pos) <= TITLE_LATERAL * bd:
            n += 1
    return n >= TITLE_WORDS


def read_grids(page, *, keep_bubbles: bool = False) -> list[dict]:
    """[{label, axis ('v' a vertical line, 'h' horizontal), pos (pt across the axis), ext (near, far) along it, drawn, confidence}]
    in the page's unrotated frame (the frame of its drawings). ``keep_bubbles``: each grid also carries "bubbles", the
    (x, y, diameter) of every bubble drawn for it (a grid ballooned at both ends has two)."""
    import pdfdoc
    drawings = pdfdoc.shared_drawings(page)
    bubbles = _bubbles(drawings)
    if not bubbles:
        return []
    words = page.get_text("words")
    W, H = page.rect.width, page.rect.height
    L = max(W, H)
    segs = _segments(drawings)                      # (also used by the divided-bubble test)
    labelled = set()                                # bubbles holding a grid-shaped label: only those join a stack
    for w in words:
        if LABEL.match(str(w[4]).strip().upper()):
            cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
            labelled.update(b for b in bubbles if math.hypot(b[0] - cx, b[1] - cy) <= LABEL_REACH * b[2])
    cands = []
    for w in words:
        t = str(w[4]).strip().upper()
        if not LABEL.match(t) or re.match(r"^0\d", t):
            continue                                # zero-padded "02", "08": keynote tags, never grid labels (San Lorenzo A6.01)
        cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
        inside = [b for b in bubbles if math.hypot(b[0] - cx, b[1] - cy) <= LABEL_REACH * b[2]]   # a label set just off
        # its bubble's centre still belongs to it (5066021 A-103)
        if not inside:
            continue
        b = min(inside, key=lambda b: math.hypot(b[0] - cx, b[1] - cy))
        if min(w[2] - w[0], w[3] - w[1]) < 0.2 * b[2]:
            continue                                # a tiny note beside the bubble, not its label
        runs = [(ax, _run(segs, b[0], b[1], b[2], ax, RUN_GAP * L)) for ax in ("v", "h")]
        runs = [(ax, r) for ax, r in runs if r and not _through_bubbles(labelled, b, ax, r)]
        if not runs:
            continue
        ax, r = max(runs, key=lambda x: x[1][3])
        if _divided(segs, b, ax):
            continue                                # a callout's divided circle ("1B / A8.01"), not a grid bubble
        if _title_bar(words, b, ax, r):
            continue                                # a view title's drawing id with its title bar ("1  HEATING PLAN")
        cands.append({"label": t, "axis": ax, "pos": r[0], "ext": (min(r[1], r[2]), max(r[1], r[2])), "drawn": r[3],
                      "pieces": r[4], "bubble": b})
    # bubbles with no readable label (lettering drawn as outlines: Hyatt Etown A1.01 has no text layer at all): the same run,
    # stack, divided and title-bar tests; kept only in a row of >= ROW_MIN such bubbles or on a long run; label None
    used = {c["bubble"] for c in cands}
    for b in (bubbles if not cands and UNLABELLED else []):        # only on a sheet with no readable grid label at all; where labels read,
                                                    # an unlabelled circle in a row is a tag or symbol, not a grid (Anchorage FS3)
        if b in used:
            continue
        runs = [(ax, _run(segs, b[0], b[1], b[2], ax, RUN_GAP * L)) for ax in ("v", "h")]
        runs = [(ax, r) for ax, r in runs if r and not _through_bubbles(set(bubbles), b, ax, r)]
        if not runs:
            continue
        ax, r = max(runs, key=lambda x: x[1][3])
        if _divided(segs, b, ax) or _title_bar(words, b, ax, r):
            continue
        cands.append({"label": None, "axis": ax, "pos": r[0], "ext": (min(r[1], r[2]), max(r[1], r[2])), "drawn": r[3],
                      "pieces": r[4], "bubble": b})
    out = []
    for c in cands:
        bx, by, bd = c["bubble"]
        row = [o for o in cands if o["axis"] == c["axis"] and
               (abs(o["bubble"][1] - by) if c["axis"] == "v" else abs(o["bubble"][0] - bx)) <= ROW_TOL * bd]
        long_run = c["drawn"] >= LONG_RUN * L
        support = len({o["label"] for o in row if o["label"]}) + sum(1 for o in row if not o["label"])
        if support < ROW_MIN and not long_run:
            continue
        # confidence tiers (a tester's calibration rule: confident outputs must meet the gate, the rest are questions):
        # curve bubble + label 0.75-0.9; polyline / hexagon bubble 0.6; no readable label 0.5 (hand-labelled check 11-06:
        # these two add recall at lower precision)
        if not c["label"]:
            conf = 0.5
        elif c["bubble"] in POLY:
            conf = 0.6
        else:
            conf = 0.9 if long_run and len(row) >= ROW_MIN else 0.75
        dup = next((o for o in out if (o["label"] == c["label"] or not c["label"] or not o["label"]) and o["axis"] == c["axis"]
                    and abs(o["pos"] - c["pos"]) <= DEDUPE), None)
        if dup:
            dup["_bubbles"].append(c["bubble"])
            if not dup["label"] and c["label"]:
                dup.update(label=c["label"], confidence=conf)
            if c["drawn"] > dup["drawn"]:
                dup.update(pos=round(c["pos"], 2), ext=(round(c["ext"][0], 1), round(c["ext"][1], 1)), drawn=round(c["drawn"], 1),
                           _b=c["bubble"], _row=row, _ext=c["ext"], _pos=c["pos"], _drawn=c["drawn"])
            continue
        out.append({"label": c["label"], "axis": c["axis"], "pos": round(c["pos"], 2),
                    "ext": (round(c["ext"][0], 1), round(c["ext"][1], 1)), "drawn": round(c["drawn"], 1), "confidence": conf,
                    "_b": c["bubble"], "_row": row, "_ext": c["ext"], "_pos": c["pos"], "_drawn": c["drawn"],
                    "_bubbles": [c["bubble"]]})
    if out and all(g["label"] is None for g in out):
        out = _vote(out, segs, L)
    for g in out:
        for k in ("_b", "_row", "_ext", "_pos", "_drawn"):
            g.pop(k, None)
        bubbles = g.pop("_bubbles", [])
        if keep_bubbles:
            g["bubbles"] = [tuple(round(v, 2) for v in b) for b in bubbles]
    return sorted(out, key=lambda g: (g["axis"], g["pos"]))


def _vote(out, segs, L):
    """step B: label-less grids kept when 3 of the 4 UNL_VOTE signals hold (features as in eval/indexers/grids/unl_feats.py)"""
    if not segs:
        return []
    mx = sorted((s[0] + s[2]) / 2 for s in segs)
    my = sorted((s[1] + s[3]) / 2 for s in segs)
    q = lambda xs, p: xs[min(len(xs) - 1, int(p * len(xs)))]
    core = {"v": (q(my, .05), q(my, .95)), "h": (q(mx, .05), q(mx, .95))}
    keep = []
    for g in out:
        bx, by, bd = g["_b"]
        along = by if g["axis"] == "v" else bx
        lo, hi = core[g["axis"]]
        outside = max(lo - along, along - hi) / bd
        ds = [o["bubble"][2] for o in g["_row"]]
        m = sum(ds) / len(ds)
        rad_cv = (sum((d - m) ** 2 for d in ds) / len(ds)) ** 0.5 / m if len(ds) > 1 and m > 0 else 0.0
        cross = sum(1 for o in out if o["axis"] != g["axis"] and g["_ext"][0] - 2 <= o["_pos"] <= g["_ext"][1] + 2
                    and o["_ext"][0] - 2 <= g["_pos"] <= o["_ext"][1] + 2)
        drawn = g["_drawn"] / L
        votes = (drawn >= UNL_VOTE["drawn"]) + (cross >= UNL_VOTE["cross"]) + (outside >= UNL_VOTE["outside"]) + (rad_cv <= UNL_VOTE["rad_cv"])
        if votes >= 3:
            keep.append(g)
    return keep
