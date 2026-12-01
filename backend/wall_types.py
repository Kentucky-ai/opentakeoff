"""Framing takeoff from a sheet's WALL TYPES legend: each new wall type's runs, LF, studs, track and board.

owner 2026-10-19 ("can we do a framing takeoff now", Multi-Trade A1.0): the assistant answered from dimension strings in
chat and drew nothing. A plan that types its walls by hatch (a WALL TYPES / PARTITION TYPES legend of swatches) states
the answer in its vectors, so this reads it deterministically, with no model call:

1. LEGEND. The legend title, then each description (text lines stacked under one left edge) and the swatch drawn to its
   left: its hatch family (45 and/or 135 degree strokes), stroke width and colour. The description gives the stud size,
   spacing ("@ 16\" O.C."), board sides (EA. SIDE / FINISH SIDE ONLY) and whether the wall is NEW and ours (EXISTING,
   DEMISED, "BY C/F MFG" / BY OTHERS are reported, never framed).
2. PLAN. Every hatch stroke of a legend's width and colour outside the legend. In a straight wall a hatch stroke spans
   face to face, so its midpoint lies on the wall centreline: midpoints sharing a y (or x) and spaced like hatch are
   one horizontal (or vertical) run; the strokes' extent is the wall thickness.
3. TYPE. A run's hatch angles pick the legend family (single vs cross hatch); where two legend types share a family
   (Multi-Trade: 3-5/8" and 6" studs are both a thin 45 degree hatch) the measured thickness picks the type whose stud +
   board build-up it matches. The legend is N.T.S., so its swatch thickness is never used.

Limits, said in every result: straight horizontal/vertical runs only (an angled wall is not read), a run's ends are
estimated to half a wall thickness, and the wall height is the person's (or the documents') to give: without it,
board and stud length are not computed.
"""
from __future__ import annotations

import collections
import math
import re
import statistics

TITLE = re.compile(r"^\s*(NEW\s+)?(WALL|PARTITION)\s+(TYPES?|LEGEND)(\s+LEGEND)?\s*$", re.I)
CHAIN_GAP_PT = 12.0          # hatch strokes further apart along a wall than this start a new run
ROW_TOL_PT = 1.5             # midpoints within this of one line are one run
MIN_STROKES = 3
MIN_RUN_FT = 0.5             # shorter chains are hatched symbols or junction scraps, not walls
SHORT_RUN_FT = 2.0           # a run shorter than this needs SHORT_MIN_STROKES strokes (a 10" return has 5; a symbol 3)
SHORT_MIN_STROKES = 4
MERGE_GAP_THICK = 1.5        # collinear runs of one type closer than this many wall thicknesses are one wall
SWATCH_REACH_PT = 290.0      # how far left of its description a swatch may sit
BOARD_IN = 0.625
SWATCH_MIN_STROKES = 4
THICK_LO, THICK_HI = 0.6, 1.6   # drawn wall thickness within this of the stated build-up (hatch stops short of faces)
LOW_CONFIDENCE_SHARE = 0.5      # more of a type's hatch runs than this misfit the build-up: not a plan of these walls
# a legend row describes a wall; room names, door schedules and section notes near a "WALL TYPES" title do not
WALLISH = re.compile(r"\b(STUDS?|GYP\w*|GWB|GYPSUM|PARTITION|C\.?M\.?U|MASONRY|FURR\w*|DEMISED|SHAFT ?WALL|"
                     r"(METAL|MTL|WOOD|WD)\.?\s+(STUD|FRAM)\w*|WALLS?\b(?!\s+(BASE|FINISH|COVERING|PROTECTION)))", re.I)
# a legend row reads like a type definition; callouts and notes near the title ("BATTS ...", "SEE PLANS FOR WALL TYPE",
# "CONTINUOUS THRU-WALL FLASHING") do not (live 2026-10-19: Office / Office / Mixed-Use partition-type detail sheets)
ROW_START = re.compile(r"^\s*(NEW|EXIST\w*|\(E\)|\(N\)|TYPE\b|[A-Z]{1,2}\d{0,2}\s*[-:=]\s|\d+(?:[- ]\d+/\d+)?\s*\"|"
                       r"STUDS?\b|MTL|METAL\s+STUD|WOOD\s+STUD|WD\.?\s+STUD|GYP|GWB|C\.?M\.?U|FURR|SHAFT|DEMISED|"
                       r"PARTITION\s+TYPE|\d+\s*-?\s*HOUR|\d+\s*HR)", re.I)
NOT_OURS = re.compile(r"\b(EXIST\w*|DEMISED|TO REMAIN|REMAIN|N\.?I\.?C\.?|NOT IN CONTRACT|BY\s+(?:[A-Z/.]+\s+){0,2}"
                      r"(MFG|MANUFACTURER|OTHERS|OWNER|VENDOR|TENANT|LANDLORD))\b", re.I)
FRAMED = re.compile(r"\b(STUDS?|LUMBER|FURR\w*|FRAMING|C\.?M\.?U|MASONRY|SHAFT ?WALL)\b", re.I)


def is_existing(text: str) -> bool:
    """The assembly itself is existing or someone else's, so it is never framed: its build-up OPENS on an existing /
    by-others / to-remain word (Yorktown A-1: "EXISTING CMU WALL W/ EXISTING FURRING"), or names no framing at all and
    says so anywhere. A new wall whose build-up lists the existing wall it stands against (New Vista A-101 type 1: "2X4
    DIMENSIONAL LUMBER ... EXISTING WALL CONSTRUCTION ... GYPSUM WALL BOARD") is ours."""
    t = " ".join(str(text or "").upper().split())
    if not t:
        return False
    head = re.split(r"[.;:]|\bW/\b|\bWITH\b|\bOVER\b|\bON\b", t, maxsplit=1)[0]
    return bool(NOT_OURS.search(head)) or (bool(NOT_OURS.search(t)) and not FRAMED.search(t))


def _rect(r):
    import pdfdoc
    return pdfdoc.Rect(min(r.x0, r.x1), min(r.y0, r.y1), max(r.x0, r.x1), max(r.y0, r.y1))


def _inside(r, x: float, y: float) -> bool:
    """A point in a rect, half-open on the far edges (MuPDF's fz_is_point_inside_rect, which the legend reads used)."""
    return r.x0 <= x < r.x1 and r.y0 <= y < r.y1


def _family(s) -> int | None:
    a = math.degrees(math.atan2(s[3] - s[1], s[2] - s[0])) % 180
    return 45 if 30 < a < 60 else 135 if 120 < a < 150 else None


def _inches(text: str) -> float | None:
    m = re.match(r"(\d+)(?:[- ](\d+)/(\d+))?", text.strip())
    if not m:
        return None
    return float(m.group(1)) + (float(m.group(2)) / float(m.group(3)) if m.group(2) else 0.0)


def describe(text: str) -> dict:
    """Facts a wall-type description states."""
    t = " ".join(text.upper().split())
    t = re.sub(r"(?<!\d)(\d)\s*-\s*(\d+/\d+)", r"\1-\2", t)       # "3 - 1/2\"" (a size the reader split into three lines) -> "3-1/2\""
    # a size is a whole number or a mixed number before an inch mark, never the "8" of "5/8\" GYPSUM" (Everett A-0.0: 5/8" board
    # over 2x4 studs read as 8" studs); "3-5/8 MTL. STUDS" (Little Caesars G-101) drops the inch mark; "6\" STUDS @ 24\" O.C."
    # (Horizon A100) names no material
    SIZE = r'(?<![\d/])(\d+(?:[- ]\d+/\d+)?)\s*(?:"|INCH\b)'       # 3 5/8" or "3 5/8 INCH" (Publix A2.1)
    stud = re.search(SIZE + r'\s*(?:OR\s+\d+(?:[- ]\d+/\d+)?"\s*)?(?:[\w.-]+\s+){0,4}?(?:(?:METAL|MTL|WOOD|WD)\.?\s*)?STUDS?\b', t) \
        or re.search(SIZE + r'\s*(?:METAL|MTL|WOOD|WD)', t) \
        or re.search(r'(?<![\d/])(\d+-\d+/\d+)\s*(?:METAL|MTL|WOOD|WD)\.?\s*STUDS?', t) \
        or re.search(r'(?:METAL|MTL|WOOD|WD)\.?\s*STUDS?\s+' + SIZE, t)                 # "METAL STUD 3 5/8 INCH"
    spacing = re.search(r'(?:@|AT)?\s*(?<![\d/\'-])(\d+(?:\.\d+)?)\s*(?:"|INCH\b)\s*(?:O\.?\s*C|CENTERS)', t)   # never the 4 of "1'-4\" O.C."
    sides = 2 if re.search(r"EA\.?\s*SIDE|EACH SIDE|BOTH SIDES", t) else 1 if re.search(r"ONE SIDE|FINISH SIDE|SINGLE SIDE", t) else 0
    ours = bool(WALLISH.search(t)) and bool(re.search(r"STUDS?|C\.?M\.?U|FURR|FRAM|SHAFT ?WALL", t)) and not NOT_OURS.search(t)
    sizes = [v for v in (_inches(x) for x in re.findall(r'(?<![\d/])(\d+(?:[- ]\d+/\d+)?)"\s*(?:OR\b|METAL|MTL|WOOD|WD|STUD)', t)) if v and 1.5 <= v <= 12]
    stud_in = _inches(stud.group(1)) if stud else None
    if stud_in is None:
        # nominal lumber (New Vista A-101 keynote 061000.C06: "2X4 DIMENSIONAL LUMBER. STUDS TO BE SPACED AT 1'-4\" O.C.")
        lumber = re.search(r"\b2\s*X\s*(4|6|8)\b(?=.*\b(?:LUMBER|STUDS?|WOOD)\b)", t)
        if lumber:
            stud_in = {"4": 3.5, "6": 5.5, "8": 7.25}[lumber.group(1)]
            sizes = sizes or [stud_in]
    spacing_in = float(spacing.group(1)) if spacing else None
    if spacing_in is None:
        feet = re.search(r"SPACED\s+AT\s+(\d)'-(\d{1,2})\"", t)         # "SPACED AT 1'-4\" O.C." = 16" o.c.
        if feet:
            spacing_in = float(feet.group(1)) * 12 + float(feet.group(2))
    return {"stud_in": stud_in, "stud_sizes": sizes, "spacing_in": spacing_in,
            "board_sides": sides, "new": bool(re.match(r"NEW\b", t)), "ours": ours,
            "rated": bool(re.search(r"\b\d-?\s*HOUR|\bHR\b.*RATED|FIRE RATED", t)), "metal": bool(re.search(r"METAL|MTL", t))}


def page_segments(page) -> list[tuple]:
    """Every straight stroke of the page in the VISUAL frame: (x0, y0, x1, y1, width, colour)."""
    m = page.rotation_matrix
    out = []
    import pdfdoc
    for dr in pdfdoc.shared_drawings(page):
        col = tuple(round(c, 2) for c in (dr.get("color") or (0, 0, 0)))
        w = round(dr.get("width") or 0, 2)
        for it in dr["items"]:
            if it[0] == "l":
                a, b = it[1] * m, it[2] * m
                out.append((a.x, a.y, b.x, b.y, w, col))
    return out


def legend(page, segs) -> dict | None:
    """{title, box, types: [...]} or None when the sheet has no wall-type legend of hatch swatches."""
    import pdfdoc
    m = page.rotation_matrix
    lines = []
    for ln, t in pdfdoc.line_texts(page):
        t = t.strip()
        if t:
            lines.append((_rect(pdfdoc.Rect(ln["bbox"]) * m), t))
    titles = [r for r, t in lines if TITLE.match(t)]
    for title in titles:
        cand = sorted([(r, t) for r, t in lines if title.y0 - 220 < r.y0 < title.y1 + 220 and r is not title
                       and title.x0 - 1000 < r.x0 < title.x1 + 600 and not TITLE.match(t)], key=lambda x: (round(x[0].x0 / 8), x[0].y0))
        descs: list = []
        for r, t in cand:
            if descs and abs(descs[-1][0].x0 - r.x0) < 4 and -1 <= r.y0 - descs[-1][0].y1 < 8:
                descs[-1] = (descs[-1][0] | r, descs[-1][1] + " " + t)
            else:
                descs.append((pdfdoc.Rect(r), t))
        types = []
        for r, t in descs:
            band = pdfdoc.Rect(r.x0 - SWATCH_REACH_PT, r.y0 - 4, r.x0 - 6, r.y1 + 4)
            sw = [s for s in segs if _inside(band, s[0], s[1]) and _inside(band, s[2], s[3])]
            diag = [s for s in sw if _family(s)]
            if not WALLISH.search(t) or not ROW_START.match(t) or (diag and len(diag) < SWATCH_MIN_STROKES) or not sw:
                continue
            hatch = collections.Counter((s[4], s[5]) for s in diag).most_common(1)
            types.append({"label": t.strip(), **describe(t), "hatch": hatch[0][0] if hatch else None,
                          "angles": sorted({_family(s) for s in diag}), "swatch": [round(v, 1) for v in band]})
        if any(ty["hatch"] for ty in types):
            descs = [(r, t) for r, t in descs if any(ty["label"] == t.strip() for ty in types)]
            box = pdfdoc.Rect(min(r.x0 for r, _ in descs) - SWATCH_REACH_PT - 10, min(r.y0 for r, _ in descs) - 10,
                              max(title.x1, max(r.x1 for r, _ in descs)) + 10, title.y1 + 5)
            return {"title": [round(v, 1) for v in title], "box": box, "types": types}
    return None


def _runs(strokes) -> list[tuple[str, list[dict]]]:
    pts = [{"x": (s[0] + s[2]) / 2, "y": (s[1] + s[3]) / 2, "e": max(abs(s[2] - s[0]), abs(s[3] - s[1])), "f": _family(s)}
           for s in strokes]
    out = []
    for axis, key, along in (("h", "y", "x"), ("v", "x", "y")):
        rows = collections.defaultdict(list)
        for q in pts:
            rows[round(q[key] / ROW_TOL_PT)].append(q)
        for row in rows.values():
            row.sort(key=lambda q: q[along])
            chain = [row[0]]
            for q in row[1:]:
                if q[along] - chain[-1][along] <= CHAIN_GAP_PT:
                    chain.append(q)
                    continue
                if len(chain) >= MIN_STROKES:
                    out.append((axis, chain))
                chain = [q]
            if len(chain) >= MIN_STROKES:
                out.append((axis, chain))
    return out


def expected_pt(ty: dict, ft_per_pt: float) -> float | None:
    if not ty.get("stud_in"):
        return None
    return (ty["stud_in"] + BOARD_IN * (ty.get("board_sides") or 0)) / 12.0 / ft_per_pt


def plausible(ty: dict | None, thick_pt: float, ft_per_pt: float) -> bool:
    """A run is a wall of this type when its drawn thickness fits a build-up the description states, at the sheet's
    scale (live 2026-10-19: on partition-type DETAIL sheets the batt and flashing hatch near a "WALL TYPES" title read
    as walls). A type that states no stud size is not checked."""
    if not ty or not ty.get("stud_sizes"):
        return True
    board = BOARD_IN * (ty.get("board_sides") or 2)
    lo = (min(ty["stud_sizes"]) / 12.0) / ft_per_pt * THICK_LO
    hi = ((max(ty["stud_sizes"]) + board + 1.0) / 12.0) / ft_per_pt * THICK_HI
    return lo <= thick_pt <= hi


OPENING_MIN_FT, OPENING_MAX_FT = 1.5, 14.0   # a gap of this width between two runs of one wall on one line is an opening
DOOR_REACH_FT = 6.0                         # a door tag within this of an opening's centre names it
DOOR_DEFAULT_H_FT = 7.0                     # a door opening with no scheduled height (board deduction only)
JAMB_STUDS = 4                              # two each side of an opening
JUNCTION_STUDS = 2                          # a corner (3-stud corner: 2 extra) and a tee (2 backers on the through wall)


def framing_model(runs: list[dict], ft_per_pt: float, W: float, H: float, doors: list[dict] | None = None,
                  every_run: list[dict] | None = None) -> dict:
    """Openings and junctions of the wall runs (each run carries its visual-page geometry under "_pt"): {openings,
    junctions, doors_off_walls}. An opening is a gap between two runs of one wall type on one line; the nearest door tag
    names it and the door schedule sizes it. A run end on another run's end is a corner, on its side a tee."""
    tol_line = ROW_TOL_PT * 2
    openings = []
    lines = collections.defaultdict(list)
    for i, r in enumerate(runs):
        axis, c, a0, a1, t = r["_pt"]
        key = (r["type"], axis, round(c / tol_line))
        lines[key].append(i)
    for key, idx in lines.items():
        idx.sort(key=lambda i: runs[i]["_pt"][2])
        for i, j in zip(idx, idx[1:]):
            axis, c, _, end, t = runs[i]["_pt"]
            start = runs[j]["_pt"][2]
            gap_ft = (start - end) * ft_per_pt
            # a gap another wall type fills is a change of type on the same line (Multi-Trade A1.0: the 1-hour stretch behind
            # the S.S. panels inside the 3-5/8" kitchen wall), not an opening
            filled = any(q["_pt"][0] == axis and abs(q["_pt"][1] - c) <= tol_line and q["_pt"][2] < start - 1 and q["_pt"][3] > end + 1
                         and q["type"] != runs[i]["type"] for q in (every_run or runs))
            if OPENING_MIN_FT <= gap_ft <= OPENING_MAX_FT and not filled:
                mid = (end + start) / 2
                at = (mid, c) if axis == "h" else (c, mid)
                openings.append({"type": runs[i]["type"], "width_ft": round(gap_ft, 2), "_at": at,
                                 "at_norm": [round(at[0] / W, 6), round(at[1] / H, 6)], "source": "gap in the wall's hatch"})
    used, off = set(), []
    for d in doors or []:
        dx, dy = d["at"][0] * W, d["at"][1] * H
        best = min(((math.hypot(o["_at"][0] - dx, o["_at"][1] - dy) * ft_per_pt, k) for k, o in enumerate(openings)), default=None)
        if best and best[0] <= DOOR_REACH_FT and best[1] not in used:
            o = openings[best[1]]
            used.add(best[1])
            o.update(mark=d.get("mark"), ref=d.get("ref"), source="gap in the wall's hatch + door tag")
            if d.get("w_ft"):
                o["width_ft"] = round(float(d["w_ft"]), 2)
            if d.get("h_ft"):
                o["height_ft"] = round(float(d["h_ft"]), 2)
            continue
        near = min((_dist_to_run((dx, dy), r["_pt"]) * ft_per_pt for r in runs), default=None)
        if near is not None and near <= 3.0:
            off.append({"mark": d.get("mark"), "at_norm": [round(d["at"][0], 6), round(d["at"][1], 6)],
                        "why": "a door tag beside a framed wall with no opening drawn in its hatch: check the door's wall"})
    junctions = []
    for i, r in enumerate(runs):
        axis, c, a0, a1, t = r["_pt"]
        for end in ((a0, c), (a1, c)) if axis == "h" else ((c, a0), (c, a1)):
            for j, q in enumerate(runs):
                if j == i or q["_pt"][0] == axis:
                    continue
                tol = max(t, q["_pt"][4]) * 1.5 + 2
                d = _dist_to_run(end, q["_pt"])
                if d > tol:
                    continue
                qa, qc, q0, q1, _ = q["_pt"]
                ends = ((q0, qc), (q1, qc)) if qa == "h" else ((qc, q0), (qc, q1))
                corner = min(math.hypot(end[0] - e[0], end[1] - e[1]) for e in ends) <= tol
                kind = "corner" if corner else "tee"
                if kind == "corner" and i > j:
                    continue            # one corner per pair
                junctions.append({"kind": kind, "type": r["type"] if kind == "corner" else q["type"],
                                  "at_norm": [round(end[0] / W, 6), round(end[1] / H, 6)]})
    for o in openings:
        o.pop("_at", None)
    return {"openings": openings, "junctions": junctions, "doors_off_walls": off}


def _dist_to_run(p, geo) -> float:
    axis, c, a0, a1, _ = geo
    along, across = (p[0], p[1]) if axis == "h" else (p[1], p[0])
    da = max(a0 - along, 0, along - a1)
    return math.hypot(da, across - c)


def takeoff(page, ft_per_pt: float, height_ft: float | None = None, doors: list[dict] | None = None,
            segs: list | None = None, exclude_norm: list | None = None) -> dict:
    """The sheet's wall-type runs and quantities. Coordinates are the visual page in points; *_norm is 0..1. ``doors``:
    the sheet's door tags [{mark, at (page fractions), w_ft, h_ft, ref}] from the door schedule (wall_openings).
    ``segs``: page_segments(page) when the caller already has them."""
    segs = page_segments(page) if segs is None else segs
    leg = legend(page, segs)
    if not leg:
        return {"ok": False, "why": "no WALL TYPES / PARTITION TYPES legend with hatch swatches on this sheet"}
    W, H = page.rect.width, page.rect.height
    box = leg["box"]
    hatched = [t for t in leg["types"] if t["hatch"]]
    runs, raw, misfit, withheld = [], [], {}, []
    for hatch in {t["hatch"] for t in hatched}:
        strokes = [s for s in segs if (s[4], s[5]) == hatch and _family(s)
                   and not _inside(box, (s[0] + s[2]) / 2, (s[1] + s[3]) / 2)]
        for axis, chain in _runs(strokes):
            thick = statistics.median(q["e"] for q in chain)
            fams = sorted({q["f"] for q in chain})
            key, along = ("y", "x") if axis == "h" else ("x", "y")
            c = statistics.median(q[key] for q in chain)
            a0, a1 = chain[0][along] - thick / 2, chain[-1][along] + thick / 2
            options = [t for t in hatched if t["hatch"] == hatch and t["angles"] == fams] or \
                      [t for t in hatched if t["hatch"] == hatch and len(t["angles"]) == len(fams)]
            if len(options) > 1:
                options.sort(key=lambda t: abs((expected_pt(t, ft_per_pt) or 1e9) - thick))
            ty = options[0] if options else None
            raw.append({"type": ty["label"] if ty else None, "axis": axis, "c": c, "a0": a0, "a1": a1, "t": thick, "n": len(chain)})
    # one wall drawn as several hatch chains (a crossing line, a tag through the hatch) is one run; scraps are dropped
    raw.sort(key=lambda r: (str(r["type"]), r["axis"], round(r["c"]), r["a0"]))
    merged: list = []
    for r in raw:
        last = merged[-1] if merged else None
        if (last and last["type"] == r["type"] and last["axis"] == r["axis"] and abs(last["c"] - r["c"]) <= ROW_TOL_PT * 2
                and r["a0"] - last["a1"] <= MERGE_GAP_THICK * max(last["t"], r["t"])):
            last["a1"] = max(last["a1"], r["a1"])
            last["n"] += r["n"]
            continue
        merged.append(dict(r))
    for r in merged:
        length = (r["a1"] - r["a0"]) * ft_per_pt
        if length < MIN_RUN_FT or (length < SHORT_RUN_FT and r["n"] < SHORT_MIN_STROKES):
            continue
        ty = next((t for t in hatched if t["label"] == r["type"]), None)
        p0, p1 = ((r["a0"], r["c"]), (r["a1"], r["c"])) if r["axis"] == "h" else ((r["c"], r["a0"]), (r["c"], r["a1"]))
        if not plausible(ty, r["t"], ft_per_pt):
            misfit[r["type"]] = misfit.get(r["type"], 0) + 1
            if ty and ty["ours"]:
                withheld.append({"type": r["type"], "length_ft": round(length, 2),
                                 "drawn_thickness_in": round(r["t"] * ft_per_pt * 12, 1),
                                 "build_up_in": round(min(ty["stud_sizes"]) + BOARD_IN * (ty["board_sides"] or 0), 2),
                                 "line_norm": [[round(p0[0] / W, 6), round(p0[1] / H, 6)], [round(p1[0] / W, 6), round(p1[1] / H, 6)]],
                                 "why": "drawn with this type's hatch but thinner/thicker than its stated build-up: look at it "
                                        "and measure it under this type if it is one"})
            continue
        runs.append({"type": r["type"], "axis": r["axis"], "thickness_pt": round(r["t"], 2), "length_ft": round(length, 2),
                     "_pt": (r["axis"], r["c"], r["a0"], r["a1"], r["t"]),
                     "line_norm": [[round(p0[0] / W, 6), round(p0[1] / H, 6)], [round(p1[0] / W, 6), round(p1[1] / H, 6)]]})
    skipped = 0
    if exclude_norm:                        # the sheet's viewport scales: measured separately at their own scale
        import viewports
        kept = [r for r in runs if not viewports.line_inside(exclude_norm, r["line_norm"])]
        skipped, runs = len(runs) - len(kept), kept
    ours_labels = {t["label"] for t in leg["types"] if t["ours"]}
    model = framing_model([r for r in runs if r["type"] in ours_labels], ft_per_pt, W, H, doors, every_run=runs)
    for r in runs:
        r.pop("_pt", None)
    types = []
    for t in leg["types"]:
        mine = [r for r in runs if r["type"] == t["label"]]
        lf = round(sum(r["length_ft"] for r in mine), 1)
        row = {k: t[k] for k in ("label", "stud_in", "spacing_in", "board_sides", "new", "ours", "rated", "hatch", "angles")}
        row.update(runs=len(mine), lf=lf, misfit_runs=misfit.get(t["label"], 0))
        if t["ours"] and lf:
            spacing = t["spacing_in"] or 16.0
            ops = [o for o in model["openings"] if o["type"] == t["label"]]
            corners = sum(1 for j in model["junctions"] if j["type"] == t["label"] and j["kind"] == "corner")
            tees = sum(1 for j in model["junctions"] if j["type"] == t["label"] and j["kind"] == "tee")
            field = sum(math.ceil(r["length_ft"] * 12 / spacing) + 1 for r in mine) - sum(int(o["width_ft"] * 12 // spacing) for o in ops)
            breakdown = {"field": max(0, field), "jamb": JAMB_STUDS * len(ops),
                         "cripple": sum(int(o["width_ft"] * 12 // spacing) + 1 for o in ops),
                         "corner": JUNCTION_STUDS * corners, "tee_backer": JUNCTION_STUDS * tees}
            row["studs"] = sum(breakdown.values())
            row["stud_breakdown"] = breakdown
            row.update(openings=len(ops), headers=len(ops), header_lf=round(sum(o["width_ft"] + 1.0 for o in ops), 1),
                       corners=corners, tees=tees)
            row["track_lf"] = round(2 * lf, 1)
            if height_ft:
                cut = sum(o["width_ft"] * min(o.get("height_ft") or DOOR_DEFAULT_H_FT, height_ft) for o in ops)
                row["board_sf"] = round(max(0.0, lf * height_ft - cut) * (t["board_sides"] or 0), 1)
                row["stud_length_ft"] = height_ft
        types.append(row)
    untyped = round(sum(r["length_ft"] for r in runs if r["type"] is None), 1)
    ours = [t for t in types if t["ours"] and (t["runs"] or t["misfit_runs"])]
    bad = sum(t["misfit_runs"] for t in ours)
    total = bad + sum(t["runs"] for t in ours)
    short = [r for r in runs if r["length_ft"] < 2.0]
    lengths = sorted(r["length_ft"] for r in runs if any(r["type"] == t["label"] for t in ours))
    low = bool(total) and (bad / total > LOW_CONFIDENCE_SHARE or len(short) > 0.6 * max(1, len(runs))
                           or (lengths and lengths[len(lengths) // 2] < 2.0))
    return {**({"viewport_runs_skipped": skipped} if skipped else {}), "ok": True, "legend_title": leg["title"], "types": types, "runs": runs, "height_ft": height_ft,
            "openings": model["openings"], "junctions": model["junctions"], "doors_off_walls": model["doors_off_walls"],
            "confidence": "low" if low else "ok", "withheld": withheld,
            "untyped_lf": untyped,
            "assumptions": ["straight horizontal/vertical runs only; an angled wall is not read",
                            "each run's ends are estimated to half a wall thickness",
                            "studs at the legend's spacing (16\" o.c. where it states none), one extra per run, none inside an "
                            "opening; + 4 jamb studs and cripples above each opening; + 2 at each corner and each tee",
                            "an opening = a 1.5-14 ft gap in one wall's hatch; a door tag within 6 ft names it and the door "
                            "schedule sizes it; one header per opening, opening width + 1 ft",
                            "track = top + bottom = 2 x LF",
                            "board = LF x wall height x the sides the legend states" if height_ft else
                            "no wall height given: board SF and stud length are not computed"]}


def takeoff_sheet(source_dir, sheet_id: str, ft_per_pt: float, height_ft: float | None = None, doors: list | None = None,
                  exclude_norm: list | None = None) -> dict:
    """takeoff() of one sheet key ("file.pdf#page")."""
    import pdfdoc
    from pathlib import Path
    name, _, page = sheet_id.rpartition("#") if "#" in sheet_id and sheet_id.rsplit("#", 1)[1].isdigit() else (sheet_id, "", "1")
    path = Path(source_dir) / name
    if not path.is_file():
        raise FileNotFoundError(name)
    with pdfdoc.open_pdf(path) as doc:
        index = int(page) - 1
        if not 0 <= index < doc.page_count:
            raise IndexError(sheet_id)
        return takeoff(doc[index], ft_per_pt, height_ft, doors, segs=_sheet_segments(path, index, doc[index]), exclude_norm=exclude_norm)


# A sheet's strokes, kept per file version: framing_takeoff reads the same sheet again for the wall height, the linework
# fallback and every later ask (live 2026-10-29, Set E demo: 2.2 s of PDF parsing per call, the model's answer ~1 s)
_SEGS: dict = {}
_SEGS_LOCK = __import__("threading").Lock()
SEGS_KEPT = 6


def _sheet_segments(path, index: int, page) -> list:
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size, index)
    with _SEGS_LOCK:
        hit = _SEGS.get(key)
    if hit is not None:
        return hit
    segs = page_segments(page)
    with _SEGS_LOCK:
        _SEGS[key] = segs
        while len(_SEGS) > SEGS_KEPT:
            _SEGS.pop(next(iter(_SEGS)))
    return segs
