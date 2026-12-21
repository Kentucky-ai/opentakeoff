# SPDX-License-Identifier: AGPL-3.0-only
# Copyright 2026 Kentucky AI and the OpenTakeoff contributors. Ported from Kentucky-ai/opentakeoff (7e3986b);
# see THIRD-PARTY-NOTICES.md.
"""Trade-suite quantity math: pure, no I/O, no project state. Ported from the open-source app (web/src/lib/suiteMath.ts).

Every function turns quantities the estimator (or the Assistant) already measured (plan areas, plan lengths, counts,
elevation rings) into the trade quantities that follow from them: sloped roof area and squares, true hip and rake
length, drip edge, starter, ridge cap, ice & water, lap-siding pieces, soffit area, glazing lites and mullion LF,
acoustical grid, wire footage, pipe hangers. Nothing here measures a drawing and nothing here invents an input: a value
the documents must supply (a roof pitch, a soffit depth, a hanger spacing) is a required argument, an allowance is
always reported as an allowance, and what was not figured is named in ``not_figured``.

The numbers are the open-source app's numbers for the same inputs (tests/test_trade_math.py checks the shared
known-answer fixture tests/fixtures/oss_trade_math_known_answers.json). Rounding is JavaScript's Math.round (half up,
toward +infinity), never Python's banker's rounding, so a 0.125 reads the same in both apps.

Units are feet, square feet and inches where named (_in). Points are (x, y) with y DOWN (image space), already in feet.
"""
from __future__ import annotations

import math
import re

Pt = tuple[float, float]


def _jround(n: float, scale: float) -> float:
    return math.floor(n * scale + 0.5) / scale


def r2(n: float) -> float:
    return _jround(n, 100)


def r3(n: float) -> float:
    return _jround(n, 1000)


def r4(n: float) -> float:
    return _jround(n, 10000)


def ceil(n: float) -> int:
    """Round up, forgiving float dust (150.0000000001 tiles is 150)."""
    return math.ceil(n - 1e-9)


def _num(n):
    """A float that is a whole number prints as the JS number would (12, not 12.0) in reports."""
    return int(n) if isinstance(n, float) and n.is_integer() else n


def polyline_length(pts) -> float:
    return sum(math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]) for i in range(1, len(pts)))


def _open_ring(pts) -> list:
    pts = [tuple(p) for p in pts]
    if len(pts) > 1:
        a, b = pts[0], pts[-1]
        if abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) < 1e-9:
            return pts[:-1]
    return pts


def ring_perimeter(pts) -> float:
    p = _open_ring(pts)
    return 0.0 if len(p) < 2 else polyline_length([*p, p[0]])


def ring_area_sf(pts) -> float:
    p = _open_ring(pts)
    a = 0.0
    for i in range(len(p)):
        (x1, y1), (x2, y2) = p[i], p[(i + 1) % len(p)]
        a += x1 * y2 - x2 * y1
    return abs(a) / 2


def bbox(pts) -> dict:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "w": x1 - x0, "h": y1 - y0}


# ── Roofing ────────────────────────────────────────────────────────────────

_PCT = re.compile(r"^(\d+(?:\.\d+)?)\s*(?:%|pct|percent)$")
_DEG = re.compile(r"^(\d+(?:\.\d+)?)\s*(?:°|deg(?:ree)?s?\.?)$")
_FRAC_RATIO = re.compile(r"^(\d+)\s*/\s*(\d+)\s*(?::|/|in)\s*(\d+(?:\.\d+)?)$")
_FRAC_PER_FT = re.compile(r"^(\d+)\s*/\s*(\d+)\s*(?:in(?:ch)?\s*)?(?:per|/)\s*(?:ft|foot|')$")
_NUM_PER_FT = re.compile(r"^(\d+(?:\.\d+)?)\s*(?:in(?:ch)?\s*)?(?:per|/)\s*(?:ft|foot|')$")
_RATIO = re.compile(r"^(\d+(?:\.\d+)?)\s*(?::|in)\s*(\d+(?:\.\d+)?)$")
_OVER_12 = re.compile(r"^(\d+(?:\.\d+)?)\s*/\s*12$")
_PLAIN = re.compile(r"^\d+(?:\.\d+)?$")


def parse_pitch(raw) -> float | None:
    """A roof pitch as rise per 12 of run. Reads 6, "6", "6/12", "6:12", "6 in 12", low-slope "1/4 per ft" /
    '1/4" per foot' (= 0.25/12), percent ("2%" = 0.24/12), degrees ("22.5 deg", "22.5°") and ratios ("1:48" = 0.25/12,
    "1/4:12"). None for anything it cannot read, never a guess ("flat", a bare "1/4")."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw) if math.isfinite(raw) and 0 <= raw <= 48 else None
    if not isinstance(raw, str):
        return None
    s = re.sub(r"[\"”″]", "", raw.strip().lower())
    if m := _PCT.match(s):
        return parse_pitch(r4(12 * (float(m[1]) / 100)))
    if m := _DEG.match(s):
        deg = float(m[1])
        if deg < 0 or deg >= 90:
            return None
        return parse_pitch(r3(12 * math.tan(deg * math.pi / 180)))
    if (m := _FRAC_RATIO.match(s)) and float(m[2]) > 0 and float(m[3]) > 0:
        return parse_pitch(r4(12 * ((float(m[1]) / float(m[2])) / float(m[3]))))
    if (m := _FRAC_PER_FT.match(s)) and float(m[2]) > 0:
        return parse_pitch(float(m[1]) / float(m[2]))     # inches of rise per foot = rise per 12
    if m := _NUM_PER_FT.match(s):
        return parse_pitch(float(m[1]))
    if (m := _RATIO.match(s)) and float(m[2]) > 0:
        return parse_pitch(r4(12 * (float(m[1]) / float(m[2]))))
    if m := _OVER_12.match(s):
        return parse_pitch(float(m[1]))
    if _PLAIN.match(s):
        return parse_pitch(float(s))
    return None


def slope_factor(rise_per_12: float) -> float:
    """Sloped length / plan length for a line running straight up the slope (rakes, and the roof area)."""
    return math.sqrt(1 + (rise_per_12 / 12) ** 2)


def hip_valley_factor(rise_per_12: float) -> float:
    """True / plan length of a hip or valley between two planes of the SAME pitch (45 degrees in plan)."""
    return math.sqrt(1 + (rise_per_12 / 12) ** 2 / 2)


EDGE_TYPES = ("eave", "rake", "ridge", "hip", "valley")


def roof_quantities(pitch: float, plan_sf: float, edges: dict, waste_pct: float | None = None,
                    ice_water: dict | None = None) -> dict:
    """Sloped SF, squares (with the waste allowance), true edge LF, drip edge (eaves + true rakes), starter (eaves),
    ridge cap (ridges + true hips), underlayment and ice & water bands. ``edges`` are PLAN lengths."""
    sf, hf = slope_factor(pitch), hip_valley_factor(pitch)
    e = {k: float(edges.get(k) or 0) for k in EDGE_TYPES}
    cut_up = e["hip"] + e["valley"] > 0
    waste = waste_pct if waste_pct is not None else (15 if cut_up else 10)
    sloped = plan_sf * sf
    true = {"eave": e["eave"], "rake": e["rake"] * sf, "ridge": e["ridge"], "hip": e["hip"] * hf, "valley": e["valley"] * hf}
    iw = ice_water or {}
    ice_eave = true["eave"] * iw["eave_ft"] if iw.get("eave_ft") else 0.0
    ice_valley = true["valley"] * iw["valley_ft"] if iw.get("valley_ft") else 0.0
    not_figured = []
    if not iw.get("eave_ft"):
        not_figured.append("ice & water at eaves (pass ice_water.eave_ft from the spec or code)")
    if not iw.get("valley_ft") and e["valley"] > 0:
        not_figured.append("ice & water in valleys (pass ice_water.valley_ft)")
    out = {
        "pitch": f"{_num(r2(pitch))}/12",
        "slope_factor": r4(sf),
        "hip_valley_factor": r4(hf),
        "plan_sf": r2(plan_sf),
        "sloped_sf": r2(sloped),
        "squares": r2(sloped / 100),
        "waste_pct": _num(float(waste)),
        "waste_source": ("suite allowance (" + ("hips or valleys present" if cut_up else "no hips or valleys")
                         + ") — override with your standard") if waste_pct is None else "stated",
        "squares_with_waste": r2((sloped * (1 + waste / 100)) / 100),
        "edges_plan_lf": {k: r2(e[k]) for k in EDGE_TYPES},
        "edges_true_lf": {k: r2(true[k]) for k in EDGE_TYPES},
        "drip_edge_lf": r2(true["eave"] + true["rake"]),
        "starter_lf": r2(true["eave"]),
        "ridge_cap_lf": r2(true["ridge"] + true["hip"]),
        "underlayment_sf": r2(sloped),
    }
    if ice_eave + ice_valley > 0:
        out["ice_water_sf"] = r2(ice_eave + ice_valley)
    out["not_figured"] = not_figured
    return out


# ── Siding ─────────────────────────────────────────────────────────────────

def _is_flat(a, b, tol: float) -> bool:
    return abs(a[1] - b[1]) <= tol * 0.25 or abs(a[1] - b[1]) <= 0.02 * abs(a[0] - b[0])


def bottom_edges(ring, tol_ft: float = 0.5) -> list:
    """The bottom edges of an elevation ring: horizontal edges lying on its lowest line (y is down)."""
    p = _open_ring(ring)
    if len(p) < 3:
        return []
    max_y = max(q[1] for q in p)
    out = []
    for i in range(len(p)):
        a, b = p[i], p[(i + 1) % len(p)]
        if _is_flat(a, b, tol_ft) and max_y - a[1] <= tol_ft and max_y - b[1] <= tol_ft:
            out.append((a, b))
    return out


def starter_runs(wall, doors, tol: float, other_walls=()) -> list:
    """Starter along a wall's bottom edges, with the doors that sit on that line cut out (no starter across a door). A
    bottom edge lying on another wall shape's edge on the same sheet gets no starter (a gable above a wall, a wall split
    at a floor line). Each run is a 2-point segment in the ring's own units; tol is in those units too."""
    cuts = []                                    # (xmin, xmax, y) of each cut
    for d in doors:
        for a, b in bottom_edges(d, tol):
            cuts.append((min(a[0], b[0]), max(a[0], b[0]), (a[1] + b[1]) / 2))
    for w in other_walls:
        p = _open_ring(w)
        if len(p) < 3:
            continue
        max_y = max(q[1] for q in p)
        for i in range(len(p)):
            a, b = p[i], p[(i + 1) % len(p)]
            flat = _is_flat(a, b, tol)
            is_bottom = flat and max_y - a[1] <= tol and max_y - b[1] <= tol
            if flat and not is_bottom and abs(a[0] - b[0]) > 1e-4:
                cuts.append((min(a[0], b[0]), max(a[0], b[0]), (a[1] + b[1]) / 2))
    out = []
    for a, b in bottom_edges(wall, tol):
        y = (a[1] + b[1]) / 2
        spans = [(min(a[0], b[0]), max(a[0], b[0]))]
        for c0, c1, cy in cuts:
            if abs(cy - y) > tol:
                continue
            nxt = []
            for s0, s1 in spans:
                if c1 <= s0 or c0 >= s1:
                    nxt.append((s0, s1))
                    continue
                if c0 > s0:
                    nxt.append((s0, c0))
                if c1 < s1:
                    nxt.append((c1, s1))
            spans = nxt

        def y_at(x, a=a, b=b):    # y along the edge: a slightly sloped bottom keeps its own line
            return a[1] if b[0] == a[0] else a[1] + ((x - a[0]) * (b[1] - a[1])) / (b[0] - a[0])
        for s0, s1 in spans:
            if s1 - s0 >= tol - 1e-6:
                out.append(((s0, y_at(s0)), (s1, y_at(s1))))
    return out


def _seg_len(seg) -> float:
    (a, b) = seg
    return math.hypot(b[0] - a[0], b[1] - a[1])


def opening_cuts(walls: list, openings: list) -> list:
    """SF each opening really takes out of the siding, in input order: only the part inside a wall of its own sheet, and
    never the part another opening already took (a transom drawn over its door, a shape traced twice). An opening on a
    brick or CMU field no sided wall covers cuts nothing. Walls sum as they do in gross (two walls drawn over each other
    count twice in both), so a window inside both takes out both."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    def poly(ring):
        p = _open_ring(ring)
        return Polygon(p).buffer(0) if len(p) >= 3 else Polygon()
    wall_polys = [(w.get("sheet"), poly(w["ring"])) for w in walls]
    taken: dict = {}
    out = []
    for o in openings:
        g = poly(o["ring"])
        sheet = o.get("sheet")
        rem = g.difference(taken[sheet]) if sheet in taken else g
        inside = sum(rem.intersection(wp).area for ws, wp in wall_polys if ws == sheet and not wp.is_empty)
        taken[sheet] = unary_union([taken[sheet], g]) if sheet in taken else g
        out.append(inside)
    return out


def siding_quantities(walls: list, openings: list, outside_corner_lf: float | None = None,
                      inside_corner_lf: float | None = None, waste_pct: float | None = None,
                      exposure_in: float | None = None, piece_length_ft: float | None = None) -> dict:
    """Net siding SF and squares from elevation rings. ``walls``: [{id, ring, sheet}]; ``openings``: [{id, ring,
    sides: 3 (a door: no trim across the bottom) | 4 (a window), sheet}]. Only openings on the same sheet cut a wall's
    starter. Lap pieces need both exposure_in and piece_length_ft."""
    wall_rows = []
    for w in walls:
        doors = [o["ring"] for o in openings if o.get("sides") == 3 and o.get("sheet") == w.get("sheet")]
        others = [o["ring"] for o in walls if o["id"] != w["id"] and o.get("sheet") == w.get("sheet")]
        starter = sum(_seg_len(s) for s in starter_runs(w["ring"], doors, 0.5, others))
        n = w.get("n") or 1                     # x N identical units (the condition's multiplier)
        wall_rows.append({"id": w["id"], "gross_sf": r2(ring_area_sf(w["ring"]) * n), "starter_lf": r2(starter * n)})
    open_rows = []
    for o, cut in zip(openings, opening_cuts(walls, openings)):
        bottom = sum(_seg_len(s) for s in bottom_edges(o["ring"])) if o.get("sides") == 3 else 0.0
        n = o.get("n") or 1
        cuts = cut > 1e-6 * max(1.0, ring_area_sf(o["ring"]))     # nothing inside a sided wall: no deduction, no trim
        open_rows.append({"id": o["id"], "sf": r2(cut * n), "sides": o.get("sides"),
                          "trim_lf": r2((ring_perimeter(o["ring"]) - bottom) * n) if cuts else 0.0})
    idle = [o["id"] for o, row in zip(openings, open_rows) if row["sf"] == 0 and ring_area_sf(o["ring"]) > 0]
    gross = sum(w["gross_sf"] for w in wall_rows)
    opened = sum(o["sf"] for o in open_rows)
    net = max(0.0, gross - opened)
    waste = waste_pct if waste_pct is not None else 10
    order = net * (1 + waste / 100)
    out = {
        "walls": wall_rows, "openings": open_rows,
        "gross_sf": r2(gross), "openings_sf": r2(opened), "net_sf": r2(net),
        "squares": r2(net / 100),
        "waste_pct": _num(float(waste)),
        "waste_source": "suite allowance — override with your standard" if waste_pct is None else "stated",
        "order_sf": r2(order), "order_squares": r2(order / 100),
        "starter_lf": r2(sum(w["starter_lf"] for w in wall_rows)),
        "opening_trim_lf": r2(sum(o["trim_lf"] for o in open_rows)),
        "outside_corner_lf": r2(outside_corner_lf or 0),
        "inside_corner_lf": r2(inside_corner_lf or 0),
    }
    if idle:
        out["idle_openings"] = idle      # cut nothing: outside every sided wall of their sheet, or inside another opening
    if exposure_in and exposure_in > 0 and piece_length_ft and piece_length_ft > 0:
        out["pieces"] = ceil(order / ((exposure_in / 12) * piece_length_ft))
        out["piece"] = f"{_num(float(exposure_in))}\" reveal × {_num(float(piece_length_ft))}' piece, waste included"
    return out


# ── Soffit & fascia ────────────────────────────────────────────────────────

def soffit_quantities(eave_lf: float, rake_plan_lf: float, overhang_in: float, rake_overhang_in: float | None = None,
                      pitch: float | None = None, outside_corners: int | None = None, waste_pct: float | None = None,
                      vent: dict | None = None) -> dict:
    """Soffit SF (eave LF x depth, rakes x their depth, a depth-square per outside corner), fascia LF (eaves + true
    rakes), wall receiver LF and, with ``vent`` {attic_sf, ratio: 150 | 300, intake_share, nfa_in2_per_lf}, the
    attic intake net free area and the vented soffit LF that supplies it."""
    d = overhang_in / 12
    rake_true = rake_plan_lf * slope_factor(pitch) if pitch is not None else rake_plan_lf
    eave_sf = eave_lf * d
    rake_sf = rake_true * (rake_overhang_in / 12) if rake_overhang_in else 0.0
    corner_sf = (outside_corners or 0) * d * d
    soffit = eave_sf + rake_sf + corner_sf
    waste = waste_pct if waste_pct is not None else 10
    vent_out = None
    if vent and (vent.get("attic_sf") or 0) > 0 and (vent.get("ratio") or 0) > 0:
        share = vent.get("intake_share") if vent.get("intake_share") is not None else 0.5
        total_in2 = (vent["attic_sf"] / vent["ratio"]) * 144
        vent_out = {"attic_sf": r2(vent["attic_sf"]), "ratio": f"1/{_num(float(vent['ratio']))}",
                    "required_nfa_in2": r2(total_in2), "intake_share": share, "intake_nfa_in2": r2(total_in2 * share)}
        if (vent.get("nfa_in2_per_lf") or 0) > 0:
            vent_out["vented_soffit_lf"] = r2((total_in2 * share) / vent["nfa_in2_per_lf"])
    not_figured = []
    if rake_plan_lf > 0 and not rake_overhang_in:
        not_figured.append("rake soffit (pass rake_overhang_in)")
    if rake_plan_lf > 0 and pitch is None:
        not_figured.append("true rake length (pass pitch; rake fascia below is plan length)")
    out = {
        "overhang_in": _num(float(overhang_in)),
        "eave_soffit_sf": r2(eave_sf), "rake_soffit_sf": r2(rake_sf), "corner_sf": r2(corner_sf),
        "soffit_sf": r2(soffit),
        "waste_pct": _num(float(waste)),
        "waste_source": "suite allowance — override with your standard" if waste_pct is None else "stated",
        "soffit_order_sf": r2(soffit * (1 + waste / 100)),
        "fascia_lf": r2(eave_lf + rake_true),
        "wall_receiver_lf": r2(eave_lf + (rake_true if rake_overhang_in else 0)),
    }
    if vent_out:
        out["vent"] = vent_out
    out["not_figured"] = not_figured
    return out


# ── Acoustical ceilings ────────────────────────────────────────────────────
# An exposed lay-in grid from the module on the reflected ceiling plan. Main runners run at the long side of a 2 x 4
# module, or at twice the side of a square one (4 ft for both 2 x 2 and 2 x 4; 1200 mm for 600 x 600 and 600 x 1200).
# Long cross tees span between mains at the short side; a square module adds a short cross tee at mid-bay between each
# pair of long ones. Per SF of ceiling, with S the main spacing and w the short side:
#   main runner LF = 1/S      long tees = 1/(S w)      short tees = 1/(S w)
# For 2 x 2 that is 0.25 + 0.5 + 0.25 = 1 LF of grid per SF, a line every 2 ft both ways. These are average-density
# counts: a layout with many short runs cut at the walls orders more mains than area / (S x piece length).

_MODULE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(\'|ft|feet|\"|″|in|inch|inches|mm)?\s*[x×]\s*(\d+(?:\.\d+)?)\s*(\'|ft|feet|\"|″|in|inch|inches|mm)?\s*$", re.I)
_MODULE_UNIT_FT = {"'": 1.0, "ft": 1.0, "feet": 1.0, '"': 1 / 12, "″": 1 / 12, "in": 1 / 12, "inch": 1 / 12, "inches": 1 / 12, "mm": 1 / 304.8}
_MODULE_SIDE_FT = (0.5, 10.0)        # a lay-in tile side is 1 to 5 ft; outside this the text is not a ceiling module


def parse_ceiling_module(text, metric: bool = False) -> dict | None:
    """A lay-in module as the plan prints it: "2x2", "2' x 4'", '24"x48"', "24in x 48in", "600x1200mm" (a unit on
    either side applies to both), or a bare "600x1200" with ``metric`` (mm). Sides in feet, short first. None when it
    cannot be read AND for a size no lay-in tile has (a bare "24x48" is 24 ft, not 24 inches: the person says which),
    never a guess."""
    m = _MODULE.match(str(text))
    if not m:
        return None
    u1, u2 = (m[2] or "").lower(), (m[4] or "").lower()
    if u1 and u2 and _MODULE_UNIT_FT[u1] != _MODULE_UNIT_FT[u2]:
        return None
    unit = u1 or u2
    to_ft = _MODULE_UNIT_FT[unit] if unit else (1 / 304.8 if metric else 1.0)
    a, b = float(m[1]) * to_ft, float(m[3]) * to_ft
    if not all(_MODULE_SIDE_FT[0] <= v <= _MODULE_SIDE_FT[1] for v in (a, b)):
        return None
    return {"w_ft": _num(min(a, b)), "l_ft": _num(max(a, b))}


def ceiling_quantities(area_sf: float, perimeter_lf: float, module_w_ft: float, module_l_ft: float,
                       hanger_spacing_ft: float | None = None, main_piece_ft: float | None = None,
                       waste_pct: float | None = None) -> dict:
    """Tiles, main runners, long and short cross tees, hanger wires and wall angle of a lay-in ceiling. Raises
    ValueError for a module that is neither square nor twice as long as wide."""
    w, l_ = module_w_ft, module_l_ft
    square = abs(l_ - w) <= w * 0.01
    if not square and abs(l_ - 2 * w) > w * 0.01:
        raise ValueError(f"a lay-in module is square or twice as long as wide; got {_num(r3(w))} × {_num(r3(l_))} ft")
    S = 2 * w if square else l_                        # main runner spacing
    area = max(0.0, area_sf)
    tile_sf = w * l_
    waste = waste_pct if waste_pct is not None else 10
    piece = main_piece_ft if main_piece_ft is not None else 12
    main_lf = area / S
    not_figured = []
    if not hanger_spacing_ft:
        not_figured.append("hanger wires (pass hanger_spacing_ft from the spec)")
    not_figured.append("border tiles: counted by area, but each cut border tile uses a whole tile")
    not_figured.append("perimeter hangers, and seismic splay wires and struts where the spec calls for them")
    out = {
        "tile_sf": r4(tile_sf),
        "main_spacing_ft": r4(S),
        "tiles": ceil(area / tile_sf),
        "waste_pct": _num(float(waste)),
        "waste_source": "suite allowance — override with your standard" if waste_pct is None else "stated",
        "tiles_order": ceil((area / tile_sf) * (1 + waste / 100)),
        "main_runner_lf": r2(main_lf),
        "main_runners": ceil(main_lf / piece),
        "main_piece_ft": _num(float(piece)),
        "main_piece_source": "suite allowance — override with the product's length" if main_piece_ft is None else "stated",
        "cross_tees_long": ceil(area / (S * w)),
        "cross_tee_long_ft": r4(S),
        "cross_tees_short": ceil(area / (S * w)) if square else 0,
        "cross_tee_short_ft": r4(w) if square else 0,
        "wall_angle_lf": r2(max(0.0, perimeter_lf)),
    }
    if hanger_spacing_ft:
        out["hangers"] = ceil(area / (S * hanger_spacing_ft))
        out["hanger_spacing_ft"] = _num(float(hanger_spacing_ft))
    out["not_figured"] = not_figured
    return out


# ── Glazing ────────────────────────────────────────────────────────────────

def glazing_opening(id: str, ring, bays: int, rows: int, sightline_in: float, sealant_sides: int) -> dict:
    """One storefront / curtain-wall frame: lites, daylight opening (DLO) of a lite, glass SF, mullion LF and perimeter
    sealant. ``mullions`` are the equal-spaced mullion lines in the ring's own units."""
    b = bbox(ring)
    area = ring_area_sf(ring)
    rect = b["w"] > 0 and b["h"] > 0 and abs(area - b["w"] * b["h"]) <= 0.02 * b["w"] * b["h"]
    f = sightline_in / 12
    lite_w = (b["w"] - (bays + 1) * f) / bays
    lite_h = (b["h"] - (rows + 1) * f) / rows
    lites = bays * rows
    ok = lite_w > 0 and lite_h > 0
    glass = lites * lite_w * lite_h if ok else 0.0
    perim = ring_perimeter(ring)
    mullions = []
    for i in range(1, bays):
        x = b["x0"] + (b["w"] * i) / bays
        mullions.append([[_num(x), _num(b["y0"])], [_num(x), _num(b["y1"])]])
    for j in range(1, rows):
        y = b["y0"] + (b["h"] * j) / rows
        mullions.append([[_num(b["x0"]), _num(y)], [_num(b["x1"]), _num(y)]])
    return {
        "id": id, "width_ft": r2(b["w"]), "height_ft": r2(b["h"]), "rectangular": rect,
        "frame_sf": r2(area), "lites": lites,
        "lite_dlo": f"{_num(r2(lite_w * 12))}\" × {_num(r2(lite_h * 12))}\"" if ok else "sightlines exceed the opening",
        "glass_sf": r2(glass),
        "vertical_mullion_lf": r2((bays - 1) * b["h"]), "horizontal_mullion_lf": r2((rows - 1) * b["w"]),
        "perimeter_lf": r2(perim), "sealant_lf": r2(perim * sealant_sides),
        "mullions": mullions,
    }


# ── Electrical ─────────────────────────────────────────────────────────────

def electrical_rollup(runs: list, devices: list, fixtures: list, coupling_every_ft: float, strap_every_ft: float) -> dict:
    """Wire LF per run (conduit LF x conductors x sets x (1 + slack)), couplings per conduit stick, straps per support
    spacing, a box and a plate per device, fixture whip LF."""
    run_rows = [{"tag": r["tag"], "conduit_lf": r2(r["conduit_lf"]), "conductors": r["conductors"], "sets": r["sets"],
                 "slack_pct": r["slack_pct"],
                 "wire_lf": r2(r["conduit_lf"] * r["conductors"] * r["sets"] * (1 + r["slack_pct"] / 100)),
                 "couplings": ceil(r["conduit_lf"] / coupling_every_ft),
                 "straps": ceil(r["conduit_lf"] / strap_every_ft)} for r in runs]
    dev_rows = [{"tag": d["tag"], "ea": d["ea"], "boxes": d["ea"], "plates": d["ea"]} for d in devices]
    fix_rows = [{"tag": x["tag"], "ea": x["ea"], "whip_ft": x["whip_ft"], "whip_lf": r2(x["ea"] * x["whip_ft"])}
                for x in fixtures]
    return {
        "runs": run_rows, "devices": dev_rows, "fixtures": fix_rows,
        "totals": {
            "conduit_lf": r2(sum(r["conduit_lf"] for r in run_rows)),
            "wire_lf": r2(sum(r["wire_lf"] for r in run_rows)),
            "couplings": sum(r["couplings"] for r in run_rows),
            "straps": sum(r["straps"] for r in run_rows),
            "boxes": sum(d["boxes"] for d in dev_rows),
            "whip_lf": r2(sum(x["whip_lf"] for x in fix_rows)),
        },
    }


# ── Plumbing ───────────────────────────────────────────────────────────────

def plumbing_rollup(pipes: list, fixtures: list) -> dict:
    """Pipe hangers, fittings allowance and insulation per run; fixtures checked against the schedule QTY. The plan count
    is carried when the plans tag the mark, the schedule QTY when they never do, and a difference is the estimator's to
    settle (needs_you), never averaged away."""
    not_figured = []
    pipe_rows = []
    for p in pipes:
        row = {"tag": p["tag"], "lf": r2(p["lf"])}
        if p.get("hanger_every_ft"):
            row["hangers"] = ceil(p["lf"] / p["hanger_every_ft"])
            row["hanger_every_ft"] = p["hanger_every_ft"]
        else:
            not_figured.append(f"{p['tag']}: hangers (pass hanger_every_ft from the spec)")
        if p.get("fittings_per_100_lf"):
            row["fittings_allowance"] = ceil((p["lf"] * p["fittings_per_100_lf"]) / 100)
            row["fittings_per_100_lf"] = p["fittings_per_100_lf"]
        if p.get("insulate"):
            row["insulation_lf"] = r2(p["lf"])
        pipe_rows.append(row)
    fix_rows = []
    for x in fixtures:
        q = x.get("schedule_qty")
        status = ("no_schedule_qty" if q is None else "match" if x["counted"] == q
                  else "not_tagged" if x["counted"] == 0 else "mismatch")
        row = {"tag": x["tag"], "counted": x["counted"]}
        if q is not None:
            row["schedule_qty"] = q
        row["status"] = status
        row["carried"] = q if status == "not_tagged" else x["counted"]
        fix_rows.append(row)
    needs = [(f"{x['tag']}: plans count {x['counted']}, schedule QTY {x['schedule_qty']} — carried the plan count; confirm"
              if x["status"] == "mismatch" else
              f"{x['tag']}: schedule QTY {x['schedule_qty']} but no tags counted on the plans — carried the schedule QTY; confirm")
             for x in fix_rows if x["status"] in ("mismatch", "not_tagged")]
    return {
        "pipes": pipe_rows, "fixtures": fix_rows, "needs_you": needs,
        "totals": {
            "pipe_lf": r2(sum(p["lf"] for p in pipe_rows)),
            "hangers": sum(p.get("hangers", 0) for p in pipe_rows),
            "fixtures": sum(x["carried"] for x in fix_rows),
        },
        "not_figured": not_figured,
    }


# ── Insulation ─────────────────────────────────────────────────────────────

INSULATION_KINDS = ("wall_batt", "roof_board", "spray_foam")


def insulation_quantities(kind: str, *, lf: float | None = None, height_ft: float | None = None, area_sf: float | None = None,
                          openings_sf: float = 0.0, pitch: float | None = None, thickness_in: float | None = None,
                          r_value: float | None = None, waste_pct: float | None = None) -> dict:
    """Net and order quantities for one insulation condition.

    wall_batt   lf x height_ft (a typed height or the wall type's), less openings_sf; stud-bay batts, SF.
    roof_board  plan area_sf x slope factor of ``pitch`` (rise per 12) when pitched, less plan openings_sf.
    spray_foam  area_sf x thickness_in: SF and board feet (1 BF = 1 SF at 1 in), less openings_sf.
    The R-value and thickness are the documents' and ride on the result; nothing is assumed. A missing input is named
    in ``needs`` and its quantity is 0: never a guessed height, pitch or thickness."""
    if kind not in INSULATION_KINDS:
        raise ValueError(f"kind must be one of {INSULATION_KINDS}")
    needs = []
    plan = 0.0
    gross = 0.0
    if kind == "wall_batt":
        if lf is None:
            needs.append("wall LF")
        if height_ft is None:
            needs.append("wall height (typed, or the wall type's)")
        if not needs:
            gross = lf * height_ft
        net = max(0.0, gross - openings_sf) if not needs else 0.0
    else:
        if area_sf is None:
            needs.append("area")
        if kind == "roof_board":
            if pitch is None and area_sf is not None:
                needs.append("pitch (rise per 12)")
        if kind == "spray_foam" and thickness_in is None:
            needs.append("thickness (in)")
        if not needs:
            plan = area_sf
            net_plan = max(0.0, plan - openings_sf)
            net = net_plan * (slope_factor(pitch) if kind == "roof_board" else 1.0)
            gross = plan * (slope_factor(pitch) if kind == "roof_board" else 1.0)
        else:
            net = 0.0
    waste = waste_pct if waste_pct is not None else 10
    out = {"kind": kind, "gross_sf": r2(gross), "openings_sf": r2(openings_sf), "net_sf": r2(net),
           "waste_pct": _num(float(waste)), "waste_source": "stated" if waste_pct is not None else "suite allowance, override with your standard",
           "order_sf": r2(net * (1 + waste / 100)),
           "thickness_in": thickness_in, "r_value": r_value, "needs": needs}
    if kind == "spray_foam" and thickness_in is not None:
        out["board_feet"] = r2(net * thickness_in)
        out["order_board_feet"] = r2(net * thickness_in * (1 + waste / 100))
    return out


# ── Framing (walls) ────────────────────────────────────────────────────────
# Twin of frontend/src/suites/trades/framingMath.js: same keys, same messages, same numbers
# (tests/test_framing_wall_math.py and scripts/test_framing_wall_math.mjs pin the same cases).

def _framing_missing(v) -> bool:
    return v is None


def _framing_number(name: str, v, *, positive: bool) -> float:
    if _framing_missing(v):
        raise ValueError(f"{name} is required")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"{name} must be a number")
    if positive and v <= 0:
        raise ValueError(f"{name} must be greater than 0")
    if not positive and v < 0:
        raise ValueError(f"{name} must be 0 or more")
    return float(v)


def _framing_count(name: str, v, *, minimum: int) -> int:
    if _framing_missing(v):
        raise ValueError(f"{name} is required")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or float(v) != int(v) or v < minimum:
        raise ValueError(f"{name} must be a whole number of at least {minimum}")
    return int(v)


def framing_wall_quantities(*, length_ft=None, height_ft=None, spacing_in=None, plates=None, corners=0,
                            studs_per_corner=None, openings=0, studs_per_opening=None, opening_area_sf=None,
                            sheathe_over_openings=False, sheet_width_ft=None, sheet_height_ft=None) -> dict:
    """Studs, plate LF and wall sheathing sheets for one wall run. Counts members; it does not size them.

    common studs   ceil(length_ft x 12 / spacing_in) + 1
    total studs    common + corners x studs_per_corner + openings x studs_per_opening (both stated, net per opening)
    plate LF       length_ft x plates
    sheathing      length_ft x height_ft, less opening_area_sf unless sheathe_over_openings; sheets = ceil(net / sheet SF)
    Every rule is an argument: a missing one raises ValueError naming it, never a default. No waste, cripples or headers:
    they are named in ``not_figured``."""
    length_ft = _framing_number("length_ft", length_ft, positive=True)
    height_ft = _framing_number("height_ft", height_ft, positive=True)
    spacing_in = _framing_number("spacing_in", spacing_in, positive=True)
    plates = _framing_count("plates", plates, minimum=1)
    corners = _framing_count("corners", corners, minimum=0)
    if corners > 0:
        studs_per_corner = _framing_count("studs_per_corner", studs_per_corner, minimum=0)
    elif not _framing_missing(studs_per_corner):
        studs_per_corner = _framing_count("studs_per_corner", studs_per_corner, minimum=0)
    openings = _framing_count("openings", openings, minimum=0)
    if openings > 0:
        studs_per_opening = _framing_count("studs_per_opening", studs_per_opening, minimum=0)
    elif not _framing_missing(studs_per_opening):
        studs_per_opening = _framing_count("studs_per_opening", studs_per_opening, minimum=0)
    sheathe_over = bool(sheathe_over_openings)
    if openings > 0 and not sheathe_over:
        opening_area_sf = _framing_number("opening_area_sf", opening_area_sf, positive=False)
    elif not _framing_missing(opening_area_sf):
        opening_area_sf = _framing_number("opening_area_sf", opening_area_sf, positive=False)
    sheet_width_ft = _framing_number("sheet_width_ft", sheet_width_ft, positive=True)
    sheet_height_ft = _framing_number("sheet_height_ft", sheet_height_ft, positive=True)

    common = ceil(length_ft * 12 / spacing_in) + 1
    corner_studs = corners * (studs_per_corner or 0)
    opening_studs = openings * (studs_per_opening or 0)
    gross = length_ft * height_ft
    deducted = 0.0 if sheathe_over or _framing_missing(opening_area_sf) else opening_area_sf
    net = max(0.0, gross - deducted)
    sheet_sf = sheet_width_ft * sheet_height_ft
    return {
        "length_ft": _num(length_ft), "height_ft": _num(height_ft), "spacing_in": _num(spacing_in),
        "studs": {
            "common": common,
            "corners": corners, "studs_per_corner": studs_per_corner, "corner_studs": corner_studs,
            "openings": openings, "studs_per_opening": studs_per_opening, "opening_studs": opening_studs,
            "total": common + corner_studs + opening_studs,
        },
        "plates": {"count": plates, "lf": _num(r2(length_ft * plates))},
        "sheathing": {
            "gross_sf": _num(r2(gross)),
            "opening_area_sf": None if _framing_missing(opening_area_sf) else _num(r2(opening_area_sf)),
            "net_sf": _num(r2(net)), "sheathe_over_openings": sheathe_over,
            "sheet_width_ft": _num(sheet_width_ft), "sheet_height_ft": _num(sheet_height_ft), "sheet_sf": _num(r2(sheet_sf)),
            "sheets": ceil(net / sheet_sf),
        },
        "not_figured": ["waste", "cripples", "headers", "buy list"],
    }
