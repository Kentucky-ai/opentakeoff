"""The Masonry suite's card (ported from OpenTakeoff #663, masonry_takeoff, by Asish Kumar): unit masonry from the net wall face.

masonry_card (trade_suites_api.py) reads a masonry wall condition's shapes: surface runs (a wall traced along its length
at its height) or faces traced on an elevation, the openings cut out of it (deduct shapes on the wall condition, the
openings an M-OPEN condition carries, and the door / window openings a run already carries), and the inputs the
documents state: the unit face, the mortar joint, the mortar rate, the joint reinforcement, vertical bar and grouted cell
spacings, the lintel bearing. It returns net wall SF, units per SF, the unit count before and with waste, mortar,
joint reinforcement, vertical bars and grout, lintel count and lengths, and the bond beam and control joint LF as traced.
propose:true writes them as pending build-up rows (Accept lands them in the estimate).
MIRRORS frontend/src/suites/trades/masonryMath.js and tradeSuites.js masonryRows: the canvas card writes the same rows
(suite "masonry", tool "masonry_card", the same row ids), so either one updates what the other wrote.

    units per SF = 144 / (face length in x face height in)      16 x 8 -> 1.125
    mortar CF    = units / 100 x the stated CF per 100 units
    joint reinforcement LF = run length x (ceil(height in / spacing) - 1): the bed joints strictly below the wall top
    vertical bar LF        = wall face SF / (spacing / 12)
    grout CF               = wall face SF x (12 / cell spacing) x cell area in2 / 144
Bars, reinforcement and grout follow the gross face (openings not deducted): average density, a layout orders more.
"""
from __future__ import annotations

import math
import re

from suites.trade_math import ceil, r2, r3, r4

CONDITION_DEFAULTS = {"trade": "masonry", "measure_kind": "area", "unit": "sf"}
WASTE_ALLOWANCE_PCT = 5.0
MM_PER_IN = 25.4
M_PER_FT = 0.3048
M2_PER_SF = M_PER_FT ** 2
M3_PER_CF = M_PER_FT ** 3
# the feeder tags (OpenTakeoff #663): openings, lintels, bond beams and control joints feed the wall condition's rows
FEEDER_PREFIXES = ("M-OPEN", "M-LINTEL", "M-BB", "M-CJ")

GUIDANCE = """\
# MASONRY CARD (Masonry package)

masonry_card {condition, unit} turns a masonry wall condition already drawn (surface runs at the wall height, or faces
traced on an elevation; openings as deducts on it or under M-OPEN) into net wall SF, units per SF, the unit count before
and with waste (5% suite allowance unless waste_pct), mortar (mortar_cf_per_100_units), joint reinforcement
(joint_reinf_spacing_in), vertical bars (vertical_bar_spacing_in), grout (grout_spacing_in + grout_cell_area_in2), lintel
lengths (lintel_bearing_in), and M-BB / M-CJ LF as traced. unit is the face as the plans print it ("16x8" nominal, joint
included; or the actual size with joint_in). Nothing is figured from a missing input: it comes back as needs_you.
"""

_NUM = r"(\d+(?:\.\d+)?(?:[\s-]+\d+/\d+)?|\d+/\d+)"
_UNIT_RE = re.compile(rf"^\s*{_NUM}\s*(\"|in|mm)?\s*[x×]\s*{_NUM}\s*(\"|in|mm)?\s*$", re.I)
_LEN_RE = re.compile(rf"^\s*{_NUM}\s*(\"|in|mm)?\s*$", re.I)


def _num(text: str) -> float:
    """12, 2.5, 2-2/3, 2 2/3, 3/8 -> a number."""
    t = text.strip()
    m = re.match(r"^(\d+(?:\.\d+)?)[\s-]+(\d+)/(\d+)$", t)
    if m:
        return float(m.group(1)) + float(m.group(2)) / float(m.group(3)) if float(m.group(3)) else math.nan
    m = re.match(r"^(\d+)/(\d+)$", t)
    if m:
        return float(m.group(1)) / float(m.group(2)) if float(m.group(2)) else math.nan
    return float(t)


def parse_unit(text, metric: bool = False) -> dict | None:
    """A unit's face as the plans print it: "16x8", '8" x 16"', "7-5/8 x 2-1/4 in", "400x200mm"; a bare "400x200" is mm on
    a metric project. Inches, length >= height. None when it cannot be read, a side is 0, or the two sides name
    different units (never a guess)."""
    m = _UNIT_RE.match(str(text if text is not None else ""))
    if not m:
        return None
    ua, ub = (m.group(2) or "").lower(), (m.group(4) or "").lower()
    named = {u for u in (ua, ub) if u}
    if len({"mm" if u == "mm" else "in" for u in named}) > 1:
        return None
    mm = "mm" in named or (not named and metric)
    a, b = _num(m.group(1)), _num(m.group(3))
    if mm:
        a, b = a / MM_PER_IN, b / MM_PER_IN
    if not (a > 0 and b > 0) or math.isnan(a) or math.isnan(b):
        return None
    return {"length_in": max(a, b), "height_in": min(a, b), "mm": mm}


def parse_joint(text, metric: bool = False) -> float | None:
    """A mortar joint: 3/8, 0.375, 3/8", 10mm (a bare number is mm on a metric project). Inches; None if unreadable."""
    if isinstance(text, (int, float)):
        v = float(text)
    else:
        m = _LEN_RE.match(str(text if text is not None else ""))
        if not m:
            return None
        v = _num(m.group(1))
        unit = (m.group(2) or "").lower()
        if unit == "mm" or (not unit and metric):
            v /= MM_PER_IN
    return v if v >= 0 and not math.isnan(v) else None


def joint_reinforcement_lines(height_ft: float, spacing_in: float) -> int:
    """A line in each bed joint at the spacing strictly below the wall top: 10 ft at 16 in -> 7, 8 ft at 16 in -> 5."""
    if not (height_ft > 0 and spacing_in > 0):
        return 0
    return max(0, ceil(height_ft * 12 / spacing_in) - 1)


def opening_width(ring, view_rotation_deg: float = 0) -> float:
    """An opening's width along the view's ground line (0 = an upright elevation, 90 = one drawn on its side)."""
    if not ring:
        return 0.0
    a = math.radians(view_rotation_deg)
    d = [x * math.cos(a) + y * math.sin(a) for x, y in ring]
    return max(d) - min(d)


def opening_reaches_wall_top(opening, faces, view_rotation_deg: float = 0, tol: float = 0.1):
    """True when the opening runs up to the top of the traced face it sits in (no masonry over it: no lintel), False when
    there is masonry above it, None when no face spans it (the lintel stays counted). Rings in feet, y down."""
    if not opening:
        return None
    a = math.radians(view_rotation_deg)
    gx, gy, ux, uy = math.cos(a), math.sin(a), math.sin(a), -math.cos(a)
    along = lambda p: p[0] * gx + p[1] * gy     # noqa: E731
    up = lambda p: p[0] * ux + p[1] * uy        # noqa: E731
    lo, hi = min(map(along, opening)), max(map(along, opening))
    c = (lo + hi) / 2
    top = -math.inf
    for f in faces or []:
        for i in range(len(f)):
            p, q = f[i], f[(i + 1) % len(f)]
            d1, d2 = along(p), along(q)
            if d1 == d2 or c < min(d1, d2) or c > max(d1, d2):
                continue
            top = max(top, up(p) + (up(q) - up(p)) * ((c - d1) / (d2 - d1)))
    if top == -math.inf:
        return None
    return max(map(up, opening)) >= top - tol


def quantities(q: dict) -> dict:
    """masonryMath.js masonryQuantities, the same numbers for the same inputs.
    q: gross_sf, openings_sf, unit_length_in, unit_height_in (the face, joint included), waste_pct (None = 5% allowance),
    mortar_cf_per_100_units, runs [{length_lf, height_ft}], joint_reinf_spacing_in, vertical_bar_spacing_in,
    grout_spacing_in + grout_cell_area_in2, opening_widths_ft, full_height_openings, lintel_bearing_in."""
    length, height = q["unit_length_in"], q["unit_height_in"]
    if not (length > 0 and height > 0):
        raise ValueError("the unit face must have a positive length and height")
    gross = max(0.0, float(q.get("gross_sf") or 0))
    openings = max(0.0, min(gross, float(q.get("openings_sf") or 0)))
    net = gross - openings
    per_sf = 144 / (length * height)
    stated = q.get("waste_pct")
    waste = WASTE_ALLOWANCE_PCT if stated is None else float(stated)
    runs = q.get("runs") or []
    not_figured: list[str] = []
    out = {"gross_sf": r2(gross), "openings_sf": r2(openings), "net_sf": r2(net), "unit_length_in": r3(length),
           "unit_height_in": r3(height), "units_per_sf": r4(per_sf), "unit_count": ceil(net * per_sf),
           "waste_pct": waste, "waste_source": "suite allowance (5%): override with your standard" if stated is None else "stated",
           "unit_count_order": ceil(net * per_sf * (1 + waste / 100))}
    if q.get("mortar_cf_per_100_units") is not None:
        out["mortar_cf"] = r2(out["unit_count"] / 100 * q["mortar_cf_per_100_units"])
        out["mortar_cf_per_100_units"] = q["mortar_cf_per_100_units"]
    else:
        not_figured.append("mortar (the mortar rate per 100 units, from the spec or the product data)")
    face_sf = sum(max(0.0, r["length_lf"]) * max(0.0, r["height_ft"]) for r in runs)
    if runs:
        out["wall_length_lf"] = r2(sum(max(0.0, r["length_lf"]) for r in runs))
    if (s := q.get("joint_reinf_spacing_in")) is not None:
        if not s > 0:
            raise ValueError("the joint reinforcement spacing must be positive")
        out["joint_reinforcement_lf"] = r2(sum(max(0.0, r["length_lf"]) * joint_reinforcement_lines(r["height_ft"], s) for r in runs))
        out["joint_reinforcement_spacing_in"] = s
    else:
        not_figured.append("joint reinforcement (its vertical spacing, from the structural notes)")
    if (s := q.get("vertical_bar_spacing_in")) is not None:
        if not s > 0:
            raise ValueError("the vertical bar spacing must be positive")
        out["vertical_bar_lf"] = r2(face_sf / (s / 12))
        out["vertical_bar_spacing_in"] = s
    else:
        not_figured.append("vertical bars (their spacing, from the structural notes)")
    gs, ga = q.get("grout_spacing_in"), q.get("grout_cell_area_in2")
    if gs is not None and ga is not None:
        if not (gs > 0 and ga > 0):
            raise ValueError("grout needs a positive cell spacing and cell area")
        out["grout_cf"] = r2(face_sf * (12 / gs) * ga / 144)
        out["grout_spacing_in"] = gs
    else:
        not_figured.append("grout (the grouted cell spacing and each cell's area, from the structural notes and the unit data)")
    widths = q.get("opening_widths_ft") or []
    full = int(q.get("full_height_openings") or 0)
    if widths or full:
        if q.get("lintel_bearing_in") is not None:
            bearing = q["lintel_bearing_in"] / 12
            lens = [r2(w + 2 * bearing) for w in widths]
            out["lintels"] = {"count": len(lens), "lengths_ft": lens, "total_lf": r2(sum(lens)), "bearing_in": q["lintel_bearing_in"]}
            if full:
                out["full_height_openings"] = {"count": full, "note": "full-height: no lintel"}
        else:
            not_figured.append("lintels (the bearing each side of an opening)")
    not_figured.append("cut units at corners, jambs and the top course; reinforcement and grout at jambs, corners and bond beams")
    out["not_figured"] = not_figured
    return out


def metric(q: dict) -> dict:
    """The same quantities in metric (m2, m3, m, mm) for a metric project's reply; the rows stay in the estimate's units."""
    out = {"net_m2": r2(q["net_sf"] * M2_PER_SF), "gross_m2": r2(q["gross_sf"] * M2_PER_SF),
           "openings_m2": r2(q["openings_sf"] * M2_PER_SF), "unit_length_mm": r2(q["unit_length_in"] * MM_PER_IN),
           "unit_height_mm": r2(q["unit_height_in"] * MM_PER_IN), "units_per_m2": r2(q["units_per_sf"] / M2_PER_SF)}
    for k, mk, f in (("mortar_cf", "mortar_m3", M3_PER_CF), ("grout_cf", "grout_m3", M3_PER_CF),
                     ("joint_reinforcement_lf", "joint_reinforcement_m", M_PER_FT), ("vertical_bar_lf", "vertical_bar_m", M_PER_FT),
                     ("wall_length_lf", "wall_length_m", M_PER_FT)):
        if q.get(k) is not None:
            out[mk] = r2(q[k] * f)
    if q.get("lintels"):
        out["lintel_lengths_m"] = [r2(x * M_PER_FT) for x in q["lintels"]["lengths_ft"]]
    return out


def rows(q: dict, unit_label: str = "") -> list[dict]:
    """The rows masonry_card proposes (tradeSuites.js masonryRows): the same row ids and items."""
    face = f" {unit_label}" if unit_label else ""
    out = [("units", f"Masonry units{face} (order count, waste included)", "finish", "ea", q["unit_count_order"],
            f"{q['net_sf']:g} SF net x {q['units_per_sf']:g} per SF = {q['unit_count']} units x (1 + {q['waste_pct']:g}% waste)")]
    if q.get("mortar_cf"):
        out.append(("mortar", "Mortar", "material", "cf", q["mortar_cf"], f"{q['unit_count']} units / 100 x {q['mortar_cf_per_100_units']:g} CF"))
    if q.get("joint_reinforcement_lf"):
        out.append(("joint_reinforcement", "Joint reinforcement", "material", "lf", q["joint_reinforcement_lf"],
                    f"every {q['joint_reinforcement_spacing_in']:g} in up the wall, below the top course"))
    if q.get("vertical_bar_lf"):
        out.append(("vertical_bars", "Vertical bars", "material", "lf", q["vertical_bar_lf"], f"{q['vertical_bar_spacing_in']:g} in on center, gross face"))
    if q.get("grout_cf"):
        out.append(("grout", "Grout", "material", "cf", q["grout_cf"], f"cells {q['grout_spacing_in']:g} in on center, gross face"))
    return [dict(zip(("row", "item", "role", "unit", "qty", "how"), r)) for r in out if r[4] and r[4] > 0]
