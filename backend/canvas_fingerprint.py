"""The canvas's "sent to the estimate" fingerprint, server-side: a port of frontend lib/dirty.js conditionFingerprint.

A condition reads "changed on the canvas, not in the estimate yet" until its `committed_fp` equals this fingerprint
(lib/dirty.js dirtyConditionIds). The canvas stamps it after a Send; a takeoff the SERVER builds and commits (the
sample project, modules/demo_tour.py) hands the same fingerprints to the commit, which stamps exactly the conditions it
committed — otherwise the sample opened with "6 conditions changed on the canvas" (e2e round 2, P0-1).

Same input → the same string as the JavaScript, character for character (tests/test_sample_project.py runs both).
"""
from __future__ import annotations

import json
import math

BU_FIELDS = ("key", "item", "role", "unit", "basis", "coverage", "seam_factor", "waste_pct", "product_key")
SHAPE_FIELDS = ("id", "measure_role", "height_ft", "cuts_shape_id")
COST_FIELDS = ("cost_category", "cost_code", "cost_item_ref", "productivity_ref", "qty_formula", "formula_dimension",
               "formula_unit", "hours")


def _js_number(v: float) -> str:
    """JavaScript's Number → String for the values a takeoff holds."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if not math.isfinite(v):
        return "NaN" if math.isnan(v) else ("Infinity" if v > 0 else "-Infinity")
    if v == int(v) and abs(v) < 1e21:
        return str(int(v))
    text = repr(v)
    if "e" in text:   # JavaScript writes 1e-7 / 1.5e+21 (no zero padding, an explicit + on large exponents)
        mantissa, exp = text.split("e")
        n = int(exp)
        if -7 < n < 21:
            from decimal import Decimal
            return format(Decimal(text), "f")
        return f"{mantissa}e{'+' if n > 0 else '-'}{abs(n)}"
    return text


def _js_str(v) -> str:
    """`${v}` for a scalar."""
    if v is None:
        return "null"
    if isinstance(v, (bool, int, float)):
        return _js_number(v)
    if isinstance(v, (list, tuple)):
        return ",".join("" if x is None else _js_str(x) for x in v)
    if isinstance(v, dict):
        return "[object Object]"
    return str(v)


def _or(v, fallback):
    """JavaScript `v ?? fallback`."""
    return fallback if v is None else v


def stable(v) -> str:
    if isinstance(v, dict) and v is not None:
        return "{" + ",".join(f"{k}:{stable(v[k])}" for k in sorted(v)) + "}"
    if isinstance(v, (list, tuple)):
        return "[" + ",".join(stable(x) for x in v) + "]"
    if v is None:
        return "null"
    if isinstance(v, (bool, int, float)):
        return _js_number(v)
    return json.dumps(v, ensure_ascii=False)


def _num(v) -> str:
    if v is None or v == "":
        return "~"
    return _js_number(math.floor(float(v) * 100 + 0.5) / 100)


def _alt_part(o) -> str:
    o = o or {}
    a = str(o.get("alternate") or "").strip()
    d = [x for x in o.get("deduct_alternates") or [] if x] if isinstance(o.get("deduct_alternates"), list) else []
    return f"alt=+{a}" if a else (f"alt=-{'+'.join(sorted(d))}" if d else "")


def _profile_part(b) -> str:
    p = (b or {}).get("roll_profile")
    pieces = [f"rp={stable(p)}"] if p and isinstance(p, dict) else []
    if (b or {}).get("purchase_calculation"):
        pieces.append(f"purchase={stable(b['purchase_calculation'])}")
    return ",".join(pieces)


def _cost_part(row) -> str:
    return ",".join(f"{f}={stable(row[f])}" for f in COST_FIELDS if row.get(f) is not None and row.get(f) != "")


def _reviewed(o) -> bool:
    return ((o or {}).get("origin") or {}).get("reviewed") is not False


def condition_fingerprint(cond: dict, shapes: list[dict]) -> str:
    if not cond:
        return ""
    mine = []
    for s in shapes or []:
        if s.get("condition_id") != cond.get("id") or not _reviewed(s):
            continue
        computed = s.get("computed") or {}
        parts = [f"{f}={_js_str(_or(s.get(f), '~'))}" for f in SHAPE_FIELDS]
        parts += [f"sheet={_js_str(_or(s.get('sheet_id'), '~'))}", f"a={_num(computed.get('area_sf'))}",
                  f"p={_num(computed.get('perimeter_lf'))}", f"c={_num(computed.get('count'))}"]
        if _alt_part(s):
            parts.append(_alt_part(s))
        if s.get("drywall_openings"):
            parts.append(f"drywall_openings={stable(s['drywall_openings'])}")
        mine.append(",".join(parts))
    rows = []
    for b in cond.get("buildup") or []:
        origin = b.get("origin") or {}
        if origin.get("reviewed") is False and origin.get("op") == "add":
            continue
        parts = [f"{f}={_js_str(_or(b.get(f), '~'))}" for f in BU_FIELDS]
        if _alt_part(b):
            parts.append(_alt_part(b))
        if _profile_part(b):
            parts.append(_profile_part(b))
        if (cond.get("trade") or cond.get("assembly_id") or b.get("basis") == "formula") and _cost_part(b):
            parts.append(_cost_part(b))
        rows.append(",".join(parts))
    out = [f"tag={_js_str(_or(cond.get('finish_tag'), ''))}", f"si={_js_str(_or(cond.get('scope_item_id'), ''))}",
           f"type={_js_str(_or(cond.get('flooring_type'), ''))}", f"mult={_num(_or(cond.get('multiplier'), 1))}",
           f"h={_num(cond.get('height_ft'))}", f"th={_num(cond.get('thickness_in'))}",
           f"lc={_js_str(_or(cond.get('labor_class'), ''))}"]
    if cond.get("trade"):
        out += [f"trade={cond['trade']}", f"kind={cond.get('measure_kind') or 'area'}"]
    if cond.get("work_package_id"):
        out.append(f"package={cond['work_package_id']}")
    if cond.get("params"):
        out.append(f"params={stable(cond['params'])}")
    if cond.get("parameter_metadata"):
        out.append(f"parameter_metadata={stable(cond['parameter_metadata'])}")
    if cond.get("drywall"):
        out.append(f"drywall={stable(cond['drywall'])}")
    if _alt_part(cond):
        out.append(_alt_part(cond))
    if cond.get("tile_setup") is not None:
        out.append(f"ts={stable(cond['tile_setup'])}")
    if cond.get("edge_role"):   # twin of lib/dirty.js: a roof edge role moves the edge in or out of the bid
        out.append(f"role={cond['edge_role']}{':mo' if cond.get('measure_only') else ''}")
    from suites import siding as _siding     # twin of lib/dirty.js: a siding feeder is out of the bid until a row prices it
    if _siding.is_feeder(cond) and not any(_siding.priced_row(r) for r in cond.get("buildup") or [] if isinstance(r, dict)):
        out.append("sdfeed")
    from suites import sitework as _sitework   # twin of lib/dirty.js: the Sitework card's EW-EG / EW-FG section lines, the same rule
    if _sitework.is_feeder(cond) and not any(_siding.priced_row(r) for r in cond.get("buildup") or [] if isinstance(r, dict)):
        out.append("swfeed")
    out += [f"S[{';'.join(sorted(mine))}]", f"B[{';'.join(sorted(rows))}]"]
    return "|".join(out)
