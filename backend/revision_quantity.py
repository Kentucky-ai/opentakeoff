"""One quantity for a takeoff across a revision (plan 2.5, research §4.8): what one shape adds to its condition IN THE
CONDITION'S PRICED UNIT — the unit the estimate buys it in (takeoff.emit_measured, main's canvas measure sums):

* a count: EA (its count × the condition's ×N);
* a volume condition (measure_kind "volume" with a depth): CY = area × depth / 27;
* a wall surface (Surface runs): its wall SF × the condition's ``sides``;
* a trade run with a wall height: wall SF = length × height × sides;
* a run: LF; an area: SF (a deduct negative).

Unrounded; (None, "") when nothing is measured (no confirmed scale). The ledger (revision_compare.build_ledger), the
carry's "before" and the compare's hits all read this one function, so a quantity never reads three ways (D11).
"""
from __future__ import annotations

import math
from condition_height import condition_height_ft

UNITS = ("SF", "LF", "EA", "CY")


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _param(cond: dict, key: str):
    v = cond.get(key)
    if v is None:
        v = (cond.get("params") or {}).get(key)
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v > 0 else None


def _sides(cond: dict) -> float:
    v = _param(cond, "sides")
    return v if v is not None and float(v).is_integer() and 1 <= v <= 10 else 1.0


def priced_quantity(shape: dict, cond: dict | None = None) -> tuple:
    c = shape.get("computed") or {}
    cond = cond if isinstance(cond, dict) else {}
    role = shape.get("measure_role") or "floor_area"
    mult = _param(cond, "multiplier") or 1.0
    if role == "count":
        n = c.get("count")
        return (float(n) if _num(n) and n > 0 else 1.0) * mult, "EA"
    if role in ("surface_area", "surface_deduct"):
        for k in ("wall_sf_net", "wall_sf", "area_sf"):
            if _num(c.get(k)) and c[k] > 0:
                sign = -1 if role == "surface_deduct" else 1
                return sign * float(c[k]) * _sides(cond) * mult, "SF"
        return None, ""
    if role == "linear":
        ln = next((float(c[k]) for k in ("length_lf", "perimeter_lf") if _num(c.get(k)) and c[k] > 0), None)
        if ln is None:
            return None, ""
        height = condition_height_ft(cond) if cond.get("trade") else None
        height = height if height and height > 0 else None
        if height:
            return ln * height * _sides(cond) * mult, "SF"
        return ln * mult, "LF"
    if _num(c.get("area_sf")) and c["area_sf"] > 0:
        area = float(c["area_sf"]) * (-1 if role == "deduct" else 1) * mult
        depth = _param(cond, "depth_ft")
        if cond.get("measure_kind") == "volume" and depth:
            return area * depth / 27.0, "CY"
        return area, "SF"
    for k in ("length_lf", "perimeter_lf"):
        if _num(c.get(k)) and c[k] > 0:
            return float(c[k]) * mult, "LF"
    return None, ""


def qty_row(shape: dict, cond: dict | None = None) -> dict:
    """{qty, unit} rounded to the hundredth for a response row."""
    q, u = priced_quantity(shape, cond)
    return {"qty": None if q is None else round(q, 2), "unit": u}
