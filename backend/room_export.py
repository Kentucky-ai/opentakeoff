"""The takeoff room by room: one row per shape on the canvas (sheet, condition, room, quantity), plus the totals per
condition and per sheet, as CSV or XLSX.

The condition-level takeoff export (takeoff_export.py) carries the estimate's lines; a contractor also wants the rooms
behind those totals (owner 2026-10-20: "make sure people can download thier estimates and proposals and takeoffs into
pdf, csv whatever format they would use"). Quantities are the canvas's own (``computed``); a shape the server revised
since the canvas last measured it is measured here from its vertices and the sheet's scale, the way the assistant's
canvas totals are. Dollar-free, like every quantity export upstream of the bid.
"""
from __future__ import annotations

import io
from agent_runtime.calibration import uniform_upp, uniform_upp_of, shape_upp
import math
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font

import csv_export
from run_openings import run_openings_lf

FIELDS = ("sheet", "sheet_id", "condition", "description", "room", "measure", "status", "area_sf", "perimeter_lf",
          "length_lf", "wall_sf", "count", "multiplier", "total", "unit", "shape_id")
UNIT = {"floor_area": "SF", "deduct": "SF", "surface_area": "SF", "linear": "LF", "count": "EA"}
# a metric project's export (OpenTakeoff #515: the per-shape export follows the project's units): m² and m, the
# canvas export's factors (canvas_export._M2_PER_SF, _M_PER_FT)
_M_PER_FT = 0.3048
_M2_PER_SF = _M_PER_FT ** 2
_METRIC_FIELD = {"area_sf": "area_m2", "perimeter_lf": "perimeter_m", "length_lf": "length_m", "wall_sf": "wall_m2"}
_METRIC_UNIT = {"SF": ("m²", _M2_PER_SF), "LF": ("m", _M_PER_FT)}


def _metric(data: dict) -> dict:
    """The same export in m² and m: each quantity column renamed and converted, each total in its row's unit."""
    def total(v, unit):
        u, f = _METRIC_UNIT.get(unit, (unit, 1.0))
        return (round(v * f, 2) if isinstance(v, (int, float)) else v), u
    rows = []
    for r in data["rows"]:
        out = {k: v for k, v in r.items() if k not in _METRIC_FIELD}
        for imp, met in _METRIC_FIELD.items():
            v = r.get(imp)
            out[met] = round(v * (_M2_PER_SF if imp.endswith("_sf") else _M_PER_FT), 2) if isinstance(v, (int, float)) else v
        out["total"], out["unit"] = total(r.get("total"), r.get("unit"))
        rows.append(out)
    def totals(xs):
        return [{**x, **dict(zip(("total", "unit"), total(x["total"], x["unit"])))} for x in xs]
    return {**data, "units": "metric", "rows": rows, "by_condition": totals(data["by_condition"]), "by_sheet": totals(data["by_sheet"])}


def _fields(data: dict) -> list:
    return [_METRIC_FIELD.get(f, f) for f in FIELDS] if data.get("units") == "metric" else list(FIELDS)


def _frame(source_dir: Path, sheet_id: str, upp: float, cache: dict) -> tuple[float, float]:
    """Feet across and down the sheet's page (verts_norm are fractions of the visual page; the canvas draws 2 px per
    PDF point, units_per_px is feet per canvas pixel)."""
    if sheet_id not in cache:
        import sheet_image
        try:
            w, h, _rot = sheet_image.sheet_page_pt(source_dir, sheet_id)
            cache[sheet_id] = (w * 2.0 * upp, h * 2.0 * upp) if upp else (0.0, 0.0)
        except (FileNotFoundError, IndexError, ValueError):
            cache[sheet_id] = (0.0, 0.0)
    return cache[sheet_id]


def _measured(shape: dict, fx: float, fy: float) -> dict:
    """{area_sf, perimeter_lf} from the shape's vertices when the canvas has not measured it."""
    pts = [p for p in shape.get("verts_norm") or [] if isinstance(p, (list, tuple)) and len(p) == 2]
    if not (fx and fy and len(pts) >= 2):
        return {}
    scaled = [(x * fx, y * fy) for x, y in pts]
    length = sum(math.dist(scaled[i - 1], scaled[i]) for i in range(1, len(scaled)))
    if (shape.get("measure_role") or "floor_area") == "linear" or len(pts) < 3:
        return {"perimeter_lf": round(length, 2)}
    from shapely.geometry import Polygon
    holes = [[(x * fx, y * fy) for x, y in ring] for ring in shape.get("verts_norm_holes") or [] if len(ring) >= 3]
    try:
        poly = Polygon(scaled, holes or None).buffer(0)
    except (TypeError, ValueError):
        return {}
    return {"area_sf": round(poly.area, 2), "perimeter_lf": round(poly.exterior.length if poly.geom_type == "Polygon"
                                                                   else poly.length, 2)}


def build(ann: dict, source_dir: Path, sheet_labels: dict | None = None, *, include: str = "accepted",
          units: str | None = None) -> dict:
    """{rows, by_condition, by_sheet, units}. include: "accepted" (what the estimate prices) or "all" (pencil too, with its
    status). Withdrawn and rejected shapes are never rows. units: "metric" or "imperial"; by default the project's
    (``ann["units"]``) — a metric project's export is in m² and m."""
    if include not in ("accepted", "all"):
        raise ValueError("include must be accepted or all")
    labels = sheet_labels or {}
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    upp = {s.get("sheet_id"): uniform_upp(s) for s in ann.get("sheets") or [] if isinstance(s, dict)}
    frames: dict = {}
    rows = []
    for s in ann.get("shapes") or []:
        origin = s.get("origin") or {}
        if origin.get("rejected"):
            continue
        pending = origin.get("reviewed") is False
        if pending and include == "accepted":
            continue
        role = s.get("measure_role") or "floor_area"
        cond = conds.get(s.get("condition_id")) or {}
        computed = dict(s.get("computed") or {})
        # the canvas's own measure is net: a run's computed.perimeter_lf already has its openings taken off (shapeMetrics)
        traced_here = not computed and role != "count"
        if traced_here:
            computed = _measured(s, *_frame(source_dir, s.get("sheet_id") or "", upp.get(s.get("sheet_id"), 0.0), frames))
        area = computed.get("area_sf")
        perim = computed.get("perimeter_lf")
        count = (computed.get("count") or 1) if role == "count" else None
        length = None
        if role == "linear":
            length = max(0.0, float(perim or 0) - (run_openings_lf(s) if traced_here else 0.0))
        wall = area if role == "surface_area" else None
        qty = {"floor_area": area, "deduct": -(area or 0) if not s.get("cuts_shape_id") else 0.0,
               "surface_area": area, "linear": length, "count": count}.get(role)
        mult = float(cond.get("multiplier") or 1)
        sid = s.get("sheet_id") or ""
        rows.append({
            "sheet": labels.get(sid) or sid, "sheet_id": sid,
            "condition": cond.get("finish_tag") or cond.get("tag") or "", "description": cond.get("name") or cond.get("description") or "",
            "room": str(s.get("label") or origin.get("room") or "").split(" — ")[0].strip(),
            "measure": role.replace("_", " "), "status": "pending" if pending else "accepted",
            "area_sf": round(area, 2) if isinstance(area, (int, float)) and role != "linear" else None,
            "perimeter_lf": round(perim, 2) if isinstance(perim, (int, float)) and role != "linear" else None,
            "length_lf": round(length, 2) if length is not None else None,
            "wall_sf": round(wall, 2) if isinstance(wall, (int, float)) else None,
            "count": count, "multiplier": mult,
            "total": round(qty * mult, 2) if isinstance(qty, (int, float)) else None,
            "unit": UNIT.get(role, ""), "shape_id": s.get("id") or "",
        })
    rows.sort(key=lambda r: (r["sheet"], r["condition"], r["room"]))
    by_condition: dict = {}
    by_sheet: dict = {}
    for r in rows:
        if r["total"] is None:
            continue
        k = (r["condition"], r["unit"])
        by_condition[k] = round(by_condition.get(k, 0.0) + r["total"], 2)
        k2 = (r["sheet"], r["condition"], r["unit"])
        by_sheet[k2] = round(by_sheet.get(k2, 0.0) + r["total"], 2)
    data = {"include": include, "units": "imperial", "rows": rows,
            "by_condition": [{"condition": c, "unit": u, "total": t} for (c, u), t in sorted(by_condition.items())],
            "by_sheet": [{"sheet": s, "condition": c, "unit": u, "total": t} for (s, c, u), t in sorted(by_sheet.items())]}
    metric = (units or ("metric" if ann.get("units") == "metric" else "imperial")) == "metric"
    return _metric(data) if metric else data


def csv(data: dict) -> str:
    fields = _fields(data)
    return csv_export.write([fields] + [[r.get(f) for f in fields] for r in data["rows"]])


def xlsx(data: dict) -> bytes:
    wb = Workbook()
    fields = _fields(data)
    tabs = (("Rooms", fields, [[r.get(f) for f in fields] for r in data["rows"]]),
            ("By condition", ["condition", "unit", "total"], [[r["condition"], r["unit"], r["total"]] for r in data["by_condition"]]),
            ("By sheet", ["sheet", "condition", "unit", "total"],
             [[r["sheet"], r["condition"], r["unit"], r["total"]] for r in data["by_sheet"]]))
    for i, (title, head, body) in enumerate(tabs):
        ws = wb.active if i == 0 else wb.create_sheet()
        ws.title = title
        ws.append(head)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in body:
            ws.append([csv_export.xml_safe(csv_export.cell(v)) for v in row])
        ws.freeze_panes = "A2"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
