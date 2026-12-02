"""The Sitework card (ported from open-source PR #671, "sitework/earthwork suite + section-view UI"): earthwork quantities
from what is already taken off and what the documents state.

earthwork_takeoff (trade_suites_api.py) has four modes:
- sections: average end area over cross-section stations, V = (A1 + A2) / 2 x L / 27 per pair of consecutive stations,
  with CUT and FILL kept apart (never netted into one figure). A station's end areas are typed (printed on the section
  sheet) or traced: an existing-ground line (EW-EG) and a proposed-grade line (EW-FG) labelled with the station, the
  area between them figured on the section's horizontal and vertical scales (vertical exaggeration). Swell % turns
  excess cut into loose CY hauled; shrink % turns compacted fill into the bank CY it takes.
- trench: a run x width x depth, bedding, the pipe's displacement, backfill and spoil.
- slab_paving: an area x thickness, SY, subbase CY (and tons from the aggregate's tons per CY), edge forms SFCA.
- footing: a run's excavation (width + working space each side x depth), concrete CY, forms both faces, backfill.

MIRRORS frontend/src/suites/trades/siteworkMath.js and tradeSuites.js siteworkRows: the canvas card writes the same rows
(suite "sitework", tool "earthwork_takeoff", the same row ids), so either one updates what the other wrote.
Nothing is figured from a missing or impossible input: it is named instead.
"""
from __future__ import annotations

import math
import re

from suites.trade_math import r2

CONDITION_DEFAULTS = {"trade": "sitework", "measure_kind": "volume", "unit": "cy"}
KINDS = ("sections", "trench", "slab_paving", "footing")
# the section lines the sections mode reads (measured only to feed the card: no bid line of their own)
EG_TAG, FG_TAG = "EW-EG", "EW-FG"
FEEDER_TAGS = frozenset((EG_TAG, FG_TAG))
DEFAULT_MAX_GAP_FT = 500.0

GUIDANCE = """\
# SITEWORK CARD (earthwork)

earthwork_takeoff {condition, mode} turns a sitework condition into earthwork quantities. mode sections: average end
area over cross-section stations ((A1 + A2) / 2 x L / 27), cut and fill kept separate (never netted): stations typed
from the section sheet's printed end areas ({station: "14+50", cut_sf, fill_sf, printed_cut_cy, printed_fill_cy}), or
traced as an EW-EG existing-ground line and an EW-FG proposed-grade line labelled with the station; the section sheet's
horizontal and vertical scales (h_scale / v_scale like 1"=10' and 1"=5', or the sheet's own) turn them into SF. swell_pct
makes the export loose CY; shrink_pct makes compacted fill bank CY. mode trench (a run: width_ft, depth_ft, bedding_in,
pipe_od_in), slab_paving (an area: thickness_in, base_thickness_in, tons_per_cy), footing (a run: width_ft, depth_ft,
working_space_ft, excavation_depth_ft). Missing inputs come back as needs_you; propose:true writes pending rows.
"""


def is_feeder(cond: dict) -> bool:
    """EW-EG / EW-FG: section lines measured only to feed the sections card (siding.is_feeder's rule)."""
    tag = " ".join(str(cond.get("finish_tag") or "").upper().split())
    trade = str(cond.get("trade") or "").strip().lower()
    return tag in FEEDER_TAGS and trade in ("", "general", "sitework", "earthwork", "site", "civil", "grading")


_STA = re.compile(r"^\s*(?:sta\.?\s*)?(\d+)\s*\+\s*(\d{1,2}(?:\.\d+)?)\s*$", re.I)
_NUM = re.compile(r"^\s*(?:sta\.?\s*)?(\d+(?:\.\d+)?)\s*$", re.I)


def parse_station(raw) -> float | None:
    """'14+50.00', '14+50', 'STA 0+00', '1450', 1450 -> feet along the alignment; anything else (and '14+150') None."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw) if math.isfinite(raw) and raw >= 0 else None
    if not isinstance(raw, str):
        return None
    m = _STA.match(raw)
    if m:
        rest = float(m.group(2))
        return int(m.group(1)) * 100 + rest if rest < 100 else None
    m = _NUM.match(raw)
    return float(m.group(1)) if m else None


def format_station(feet: float) -> str:
    if not math.isfinite(feet) or feet < 0:
        return "0+00.00"
    rounded = round(feet * 100) / 100
    sta = int(rounded // 100)
    return f"{sta}+{rounded - sta * 100:05.2f}"


_SCALE_NUM = r"(\d+(?:\.\d+)?(?:\s*-\s*\d+/\d+|\s*/\s*\d+)?)"
_SCALE_EQ = re.compile(r"^\s*" + _SCALE_NUM + r"\s*(?:\"|''|in(?:ch(?:es)?)?\.?)?\s*=\s*" + _SCALE_NUM
                       + r"\s*(?:'|ft\.?|feet|foot)?\s*(?:-\s*0\s*(?:\"|in\.?)?)?\s*$", re.I)
_SCALE_RATIO = re.compile(r"^\s*1\s*:\s*(\d+(?:\.\d+)?)\s*$")


def _num(text: str) -> float:
    t = text.replace(" ", "")
    if "-" in t:
        whole, frac = t.split("-", 1)
        a, b = frac.split("/")
        return float(whole) + float(a) / float(b)
    if "/" in t:
        a, b = t.split("/")
        return float(a) / float(b)
    return float(t)


def parse_scale_ft_per_in(text) -> float | None:
    """A printed scale as feet of drawing per paper inch: 1"=10' -> 10, 1/4" = 1'-0" -> 4, 1:120 -> 10; else None."""
    s = str(text if text is not None else "").strip()
    m = _SCALE_RATIO.match(s)
    if m:
        n = float(m.group(1))
        return n / 12 if n > 0 else None
    m = _SCALE_EQ.match(s)
    if not m:
        return None
    try:
        paper_in, real_ft = _num(m.group(1)), _num(m.group(2))
    except (ValueError, ZeroDivisionError):
        return None
    return real_ft / paper_in if paper_in > 0 and real_ft > 0 else None


def _sorted_line(points: list) -> list[tuple[float, float]] | str:
    pts = [(float(x), float(y)) for x, y in points]
    if len(pts) < 2:
        return "has fewer than two points"
    if pts[0][0] > pts[-1][0]:
        pts.reverse()
    tol = 1e-6 * max(1.0, abs(pts[-1][0] - pts[0][0]))
    if any(b[0] < a[0] - tol for a, b in zip(pts, pts[1:])):
        return "doubles back on itself (a ground line runs left to right across the section)"
    if pts[-1][0] - pts[0][0] <= tol:
        return "has no horizontal width"
    return pts


def _at(line: list[tuple[float, float]], x: float, side: str) -> float:
    """The line's elevation just right ('r') or just left ('l') of x: a vertical step takes the side the interval lies on."""
    for (x0, y0), (x1, y1) in zip(line, line[1:]):
        if x1 <= x0:
            continue
        if (side == "r" and x0 <= x < x1) or (side == "l" and x0 < x <= x1):
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return line[-1][1] if side == "l" else line[0][1]


def section_areas(existing: list, proposed: list) -> dict:
    """Cut and fill SF between an existing-ground line and a proposed-grade line, each [(x_ft, elevation_ft), ...] (y UP).
    Cut where existing lies above proposed, fill where below, figured exactly (a crossing splits the strip). Only where
    both lines are drawn: the width one line runs past the other is reported, never extrapolated."""
    eg, fg = _sorted_line(existing), _sorted_line(proposed)
    if isinstance(eg, str):
        return {"error": f"The existing-ground line {eg}."}
    if isinstance(fg, str):
        return {"error": f"The proposed-grade line {fg}."}
    lo, hi = max(eg[0][0], fg[0][0]), min(eg[-1][0], fg[-1][0])
    if hi <= lo:
        return {"error": "The existing-ground and proposed-grade lines do not overlap across the section."}
    xs = sorted({lo, hi, *(x for x, _ in eg + fg if lo < x < hi)})
    cut = fill = 0.0
    for a, b in zip(xs, xs[1:]):
        w = b - a
        if w <= 0:
            continue
        d0 = _at(eg, a, "r") - _at(fg, a, "r")
        d1 = _at(eg, b, "l") - _at(fg, b, "l")
        if d0 >= 0 and d1 >= 0:
            cut += (d0 + d1) / 2 * w
        elif d0 <= 0 and d1 <= 0:
            fill += -(d0 + d1) / 2 * w
        else:
            t = d0 / (d0 - d1)
            if d0 > 0:
                cut += d0 * t * w / 2
                fill += -d1 * (1 - t) * w / 2
            else:
                fill += -d0 * t * w / 2
                cut += d1 * (1 - t) * w / 2
    unpaired = (eg[-1][0] - eg[0][0]) + (fg[-1][0] - fg[0][0]) - 2 * (hi - lo)
    return {"cut_sf": r2(cut), "fill_sf": r2(fill), "width_ft": r2(hi - lo), "unpaired_ft": r2(max(0.0, unpaired))}


def average_end_area(stations: list[dict], max_gap_ft: float | None = None, swell_pct: float | None = None,
                     shrink_pct: float | None = None) -> dict:
    """PR #671 averageEndArea: per station pair (A1 + A2) / 2 x L / 27, cut and fill apart. A station that does not read,
    one given twice, or a negative area is an error (nothing figured); a gap longer than max_gap_ft is a skipped segment
    (two separate runs of sections), reported."""
    max_gap = DEFAULT_MAX_GAP_FT if max_gap_ft is None else float(max_gap_ft)
    errors, parsed = [], []
    for s in stations:
        ft = parse_station(s.get("station"))
        if ft is None:
            errors.append(f"Station {str(s.get('station') or '(blank)')!r} does not read as a station (14+50, 14+50.00 or 1450).")
            continue
        bad = [k for k in ("cut_sf", "fill_sf") if s.get(k) is not None and not (math.isfinite(float(s[k])) and float(s[k]) >= 0)]
        if bad:
            errors.append(f"Station {s['station']}: an end area must be 0 or more.")
            continue
        parsed.append({**s, "feet": ft})
    seen: dict[float, str] = {}
    for p in parsed:
        key = round(p["feet"], 2)
        if key in seen:
            errors.append(f"Station {format_station(p['feet'])} is given twice ({seen[key]} and {p['station']}).")
        seen[key] = str(p["station"])
    if errors:
        return {"errors": errors}
    parsed.sort(key=lambda p: p["feet"])
    label = lambda p: p["station"] if isinstance(p["station"], str) and "+" in p["station"] else format_station(p["feet"])  # noqa: E731
    segments, skipped, rows = [], [], []
    tot_cut = tot_fill = 0.0
    matching = printed_cut = printed_fill = 0
    for i, cur in enumerate(parsed):
        prev = parsed[i - 1] if i else None
        ac, af = float(cur.get("cut_sf") or 0), float(cur.get("fill_sf") or 0)
        vc = vf = 0.0
        length = cur["feet"] - prev["feet"] if prev else 0.0
        pc, pf = cur.get("printed_cut_cy"), cur.get("printed_fill_cy")
        if prev and length <= max_gap:
            vc = (float(prev.get("cut_sf") or 0) + ac) / 2 * length / 27
            vf = (float(prev.get("fill_sf") or 0) + af) / 2 * length / 27
            segments.append({"from_station": label(prev), "to_station": label(cur), "distance_ft": r2(length),
                             "cut_cy": r2(vc), "fill_cy": r2(vf)})
        elif prev:
            skipped.append({"from_station": label(prev), "to_station": label(cur), "distance_ft": r2(length),
                            "reason": f"gap {r2(length):g} ft is longer than {max_gap:g} ft between stations"})
        ok_c = pc is None or abs(_jround(vc) - float(pc)) <= 1
        ok_f = pf is None or abs(_jround(vf) - float(pf)) <= 1
        if ok_c and ok_f:
            matching += 1
        tot_cut += vc
        tot_fill += vf
        printed_cut += float(pc or 0)
        printed_fill += float(pf or 0)
        row = {"station": label(cur), "feet": cur["feet"], "cut_sf": ac, "fill_sf": af, "cut_cy": r2(vc), "fill_cy": r2(vf)}
        if cur.get("source"):
            row["source"] = cur["source"]
        if pc is not None or pf is not None:
            row.update(printed_cut_cy=pc, printed_fill_cy=pf, differs=not (ok_c and ok_f))
        rows.append(row)
    swell, shrink = max(0.0, float(swell_pct or 0)), max(0.0, float(shrink_pct or 0))
    fill_bank = tot_fill * (1 + shrink / 100)
    balance = tot_cut - fill_bank
    totals = {"cut_bcy": r2(tot_cut), "fill_ccy": r2(tot_fill), "swell_pct": swell, "shrink_pct": shrink,
              "fill_bank_bcy": r2(fill_bank), "balance_bcy": r2(balance),
              "export_bcy": r2(balance) if balance > 0 else 0, "import_bcy": r2(-balance) if balance < 0 else 0}
    totals["export_lcy"] = r2(totals["export_bcy"] * (1 + swell / 100))
    checks = {"total_stations": len(parsed), "matching_stations": matching}
    if printed_cut or printed_fill:
        checks.update(printed_cut_total_cy=r2(printed_cut), printed_fill_total_cy=r2(printed_fill))
    return {"stations": rows, "segments": segments, "skipped_segments": skipped, "totals": totals, "checks": checks}


def _jround(n: float) -> int:
    """JavaScript Math.round (halves up), so the station check matches the canvas card's."""
    return math.floor(n + 0.5)


def trench_quantities(length_lf: float, width_ft: float, depth_ft: float, bedding_in: float = 0, pipe_od_in: float = 0,
                      swell_pct: float = 0) -> dict:
    """PR #671 trenchQuantities; a pipe wider than the trench or bedding + pipe deeper than it is refused, not clamped."""
    if pipe_od_in / 12 > width_ft:
        return {"error": f'The pipe ({pipe_od_in:g}" OD) is wider than the trench ({width_ft:g} ft).'}
    if (bedding_in + pipe_od_in) / 12 > depth_ft:
        return {"error": f'Bedding ({bedding_in:g}") and pipe ({pipe_od_in:g}") are deeper than the trench ({depth_ft:g} ft).'}
    trench = length_lf * width_ft * depth_ft / 27
    bedding = length_lf * width_ft * (bedding_in / 12) / 27
    pipe = math.pi * (pipe_od_in / 24) ** 2 * length_lf / 27
    backfill = trench - bedding - pipe
    spoil = trench - backfill
    return {"length_lf": r2(length_lf), "trench_cy": r2(trench), "bedding_cy": r2(bedding), "pipe_displacement_cy": r2(pipe),
            "backfill_cy": r2(backfill), "spoil_bcy": r2(spoil), "swell_pct": swell_pct,
            "spoil_lcy": r2(spoil * (1 + swell_pct / 100))}


def slab_paving_quantities(area_sf: float, perimeter_lf: float, thickness_in: float | None = None,
                           base_thickness_in: float | None = None, tons_per_cy: float | None = None) -> dict:
    out = {"area_sf": r2(area_sf), "surface_sy": r2(area_sf / 9), "perimeter_lf": r2(perimeter_lf)}
    if thickness_in:
        out.update(paving_cy=r2(area_sf * thickness_in / 12 / 27), edge_forms_sfca=r2(perimeter_lf * thickness_in / 12))
    if base_thickness_in:
        base = area_sf * base_thickness_in / 12 / 27
        out["subbase_cy"] = r2(base)
        if tons_per_cy:
            out["subbase_tons"] = r2(base * tons_per_cy)
    return out


def footing_quantities(run_lf: float, width_ft: float, depth_ft: float, working_space_ft: float = 0,
                       excavation_depth_ft: float | None = None) -> dict:
    """A continuous footing's excavation (width + working space each side x excavation depth), concrete, forms (both faces,
    PR #671) and backfill (excavation less the footing)."""
    exc_d = depth_ft if excavation_depth_ft is None else excavation_depth_ft
    if exc_d < depth_ft:
        return {"error": f"The excavation ({exc_d:g} ft) is shallower than the footing ({depth_ft:g} ft)."}
    concrete = run_lf * width_ft * depth_ft / 27
    exc = run_lf * (width_ft + 2 * working_space_ft) * exc_d / 27
    return {"run_lf": r2(run_lf), "excavation_cy": r2(exc), "concrete_cy": r2(concrete),
            "forms_sfca": r2(2 * run_lf * depth_ft), "backfill_cy": r2(exc - concrete)}


def rows(kind: str, q: dict) -> list[dict]:
    """The rows earthwork_takeoff proposes (tradeSuites.js siteworkRows): the same row ids and items."""
    out = []
    if kind == "sections":
        t = q["totals"]
        out += [("cut", "Excavation (cut), bank CY", "material", "cy", t["cut_bcy"], "average end area over the stations, cut only"),
                ("fill", "Embankment (fill), compacted CY", "material", "cy", t["fill_ccy"], "average end area over the stations, fill only")]
        if t["export_bcy"] > 0:
            out.append(("export", "Export excess cut, loose CY" if t["swell_pct"] else "Export excess cut, bank CY", "material", "cy",
                        t["export_lcy"] if t["swell_pct"] else t["export_bcy"],
                        f"cut {t['cut_bcy']:g} BCY less fill {t['fill_bank_bcy']:g} BCY"
                        + (f" (fill × (1 + {t['shrink_pct']:g}% shrink))" if t["shrink_pct"] else "")
                        + (f", × (1 + {t['swell_pct']:g}% swell)" if t["swell_pct"] else "")))
        if t["import_bcy"] > 0:
            out.append(("import", "Import borrow, bank CY", "material", "cy", t["import_bcy"],
                        f"fill {t['fill_bank_bcy']:g} BCY" + (f" (fill × (1 + {t['shrink_pct']:g}% shrink))" if t["shrink_pct"] else "")
                        + f" less cut {t['cut_bcy']:g} BCY"))
    elif kind == "trench":
        out += [("trench", "Trench excavation", "material", "cy", q["trench_cy"], f"{q['length_lf']:g} LF × width × depth"),
                ("bedding", "Pipe bedding", "material", "cy", q["bedding_cy"], "trench width × bedding depth"),
                ("backfill", "Trench backfill", "material", "cy", q["backfill_cy"], "trench less bedding and the pipe"),
                ("spoil", "Excess spoil, loose CY" if q["swell_pct"] else "Excess spoil, bank CY", "material", "cy",
                 q["spoil_lcy"] if q["swell_pct"] else q["spoil_bcy"],
                 "bedding + pipe displacement" + (f" × (1 + {q['swell_pct']:g}% swell)" if q["swell_pct"] else ""))]
    elif kind == "slab_paving":
        out.append(("surface", "Paving surface", "material", "sy", q["surface_sy"], "area ÷ 9"))
        if q.get("paving_cy"):
            out += [("paving", "Paving / slab volume", "material", "cy", q["paving_cy"], "area × thickness"),
                    ("edge_forms", "Edge forms (SFCA)", "material", "sfca", q["edge_forms_sfca"], "the outline × thickness")]
        if q.get("subbase_cy"):
            out.append(("subbase", "Aggregate subbase", "material", "cy", q["subbase_cy"], "area × base thickness"))
        if q.get("subbase_tons"):
            out.append(("subbase_tons", "Aggregate subbase (tons)", "material", "ton", q["subbase_tons"], "subbase CY × tons per CY"))
    elif kind == "footing":
        out += [("excavation", "Footing excavation", "material", "cy", q["excavation_cy"], "run × (width + working space both sides) × depth"),
                ("concrete", "Footing concrete", "material", "cy", q["concrete_cy"], "run × width × depth"),
                ("forms", "Footing forms (SFCA)", "material", "sfca", q["forms_sfca"], "both faces of the run"),
                ("backfill", "Footing backfill", "material", "cy", q["backfill_cy"], "excavation less the footing")]
    return [dict(zip(("row", "item", "role", "unit", "qty", "how"), r)) for r in out if r[4] and r[4] > 0]
