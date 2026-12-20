"""The Condition Report — every condition's primary material, supporting materials and labor in one
Excel-ready workbook.

The gap this closes: the app already held all of it, and had nowhere to put it. The canvas
workbook is quantities-only (no labor — labor is an estimate line, not a build-up row), and the
bid sheet books quantities onto its fixed catalog rows, so neither one answers the question an
estimator actually asks the morning after a takeoff: *what does each condition need, line by
line, and what do I order.* Conditions and materials held together are only
useful if they report out to Excel.

So this is deliberately a REPORT, not a form: a flat table you can drop into Excel and pivot,
plus the three cuts that don't survive pivoting well.

  Lines       one row per (condition × line item) — the finish, every supporting material, and
              every labor line, with base qty → waste % → waste qty → coverage → order qty
              (actual vs waste, broken out per line). Sorted by condition, then finish first,
              then materials, then labor. This is the sheet.
  Conditions  one row per condition: the measured quantities, its waste, its line counts.
  Buy list    materials aggregated across conditions by item + unit — what goes on the order.
              Aggregated from BASE quantities and re-divided by coverage, never by summing
              per-condition container counts (5 conditions each rounding up a pail invents four
              pails that nobody needs).
  Labor       labor lines only, per condition — what gets priced against the rate sheet.
              A resolved labor line with an allowance/manual line
              with no entered quantity derives one from its condition's own measure and is
              marked Assumed — a number you can see and challenge beats a blank that slips
              through to the bid. Unresolved scope stays flagged without a borrowed quantity.
  By floor    per-floor columns, when the takeoff recorded where it was traced
              (`ScopeItem.measure_by`). Same caveat the bid sheet carries: containers round up
              per floor, so the floor columns can sum above the Job column.

DOLLAR-FREE by construction, like everything upstream of the bid sheet: identity, quantity
parameters and units, never a price. Pricing joins at the bid sheet / PO.
"""
from __future__ import annotations

import re
from typing import Any, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import export_units
from markup import TYPED_QTY_PLACES
from modules.estimator_guide.model import WorksheetModel
from modules.estimator_guide.engines import takeoff

# Roles that are labor rather than material, and the order roles read in on a sheet: the finish
# first (it is the condition), then what goes under it, then labor.
LABOR_ROLES = {"labor"}
_ROLE_ORDER = ("finish", "base", "transition", "trim", "prep", "self_leveler", "moisture_barrier",
               "membrane", "primer", "adhesive", "weld_rod", "sundry", "labor")


def _role_rank(role: str) -> tuple[int, str]:
    r = (role or "").strip().lower()
    return (_ROLE_ORDER.index(r) if r in _ROLE_ORDER else len(_ROLE_ORDER), r)


# [\s-]* — pail-native labels hyphenate the size ("4-gal pail")
_PACK_RE = re.compile(r"([\d.]+)[\s-]*(gal|gallon|qt|ea|each|box|bag|kit|roll)\b", re.I)


def _pack_size(package: str) -> Optional[float]:
    """Units per container from a Sourcebook package string ("4 gal pail" → 4.0).

    A product often lists BOTH sizes it ships in — "1 gal / 4 gal pail" — and the largest is the
    one a job buys: 25 gallons is 7 pails, not 25 jugs. Taking the first number reported 25
    containers, which is a number nobody can put on a PO. The pack string travels beside the
    count in the report so the reader can see which container was assumed.

    Only counts in the SAME dimension as the quantity are usable; a weight or a roll width
    ("25 lb bag", "30 SqY roll") is a different dimension and is left alone."""
    sizes = [float(m.group(1)) for m in _PACK_RE.finditer(str(package or ""))
             if _num(m.group(1)) is not None]
    sizes = [n for n in sizes if n > 0]
    return max(sizes) if sizes else None


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _packs() -> dict[str, str]:
    """product_key → package string, so a line spec'd from the Sourcebook can report containers."""
    try:
        from modules.estimator_guide import sourcebook
        return {p.get("key"): p.get("package") or "" for p in sourcebook.all_products() if p.get("key")}
    except Exception:  # noqa: BLE001 — a report must never fail because a vendor file moved
        return {}


def _typed_qty(model: WorksheetModel, ln) -> Optional[float]:
    """The quantity the estimator typed over this takeoff line in the Estimate (model.line_overrides, audit #34), None
    when the line keeps the takeoff's. The Estimate, Purchase orders and Takeoff data price and order at it (pricing
    .price_model); this report printed the takeoff's instead (retest 2026-12: an adhesive typed as 13 gal read 558.35 SF
    beside "gal" on Lines and 0 gal on the Buy list)."""
    import pricing
    from markup import typed_qty
    own = (getattr(model, "line_overrides", None) or {}).get(pricing.line_key(ln)) or {}
    return typed_qty(own["qty"]) if own.get("qty") is not None else None   # as typed, to 4 decimals, as it is priced


def _lines(model: WorksheetModel, *, typed: bool = True) -> list[Any]:
    """The takeoff's lines, each at the quantity the estimate carries: a typed quantity replaces the takeoff's, as in
    pricing. ``typed=False`` for a re-run on part of the job (one floor): a typed quantity is the whole job's."""
    done = takeoff.run_takeoff(model)
    lines = list(getattr(done, "estimate_lines", None) or [])
    if not typed:
        return lines
    out = []
    for ln in lines:
        qty = _typed_qty(model, ln)
        out.append(ln if qty is None else ln.model_copy(update={"qty": qty, "needs_qty": False}))
    return out


def _si_by_tag(model: WorksheetModel) -> dict[str, Any]:
    """Legacy tag fallback is usable only when it identifies one scope."""
    out: dict[str, Any] = {}
    ambiguous = set()
    for si in model.scope_items:
        if not si.finish_tag or si.finish_tag in ambiguous:
            continue
        if si.finish_tag in out:
            ambiguous.add(si.finish_tag)
            out.pop(si.finish_tag)
        else:
            out[si.finish_tag] = si
    return out


def _scope_for_line(ln, by_id, by_tag):
    reference = getattr(ln, "scope_item_ref", "") or ""
    if reference:
        scope = by_id.get(reference)
        return scope, "resolved" if scope is not None else "missing_reference"
    scope = by_tag.get(ln.finish_tag or "")
    return scope, "legacy_unique_tag" if scope is not None else "unresolved"


def _identity(scope, status="resolved"):
    return {"scope_item_ref": scope.id if scope else "",
            "trade": (scope.trade or "flooring") if scope else "",
            "work_package_id": getattr(scope, "work_package_id", "") if scope else "",
            "scope_identity": status}


def _labor_fallback_qty(unit: str, si) -> float:
    """A labor line NEVER reports blank. An allowance or manual labor
    line with no entered quantity derives one from the condition's own measure — sf = area,
    sy = area / 9, lf = perimeter, ls = 1, ea = count — and 0 when nothing was measured. The
    row keeps its Needs qty flag and is marked assumed, so the number is visible AND
    challengeable; it never silently becomes authoritative."""
    m = getattr(si, "measure", None) if si is not None else None
    u = (unit or "").strip().lower()
    if u in ("ls", "job", "allow", "allowance"):
        return 1.0
    if m is None:
        return 0.0
    if u == "sf":
        return float(m.area_sf or 0)
    if u == "sy":
        return float(m.area_sf or 0) / 9.0
    if u == "lf":
        return float(m.perimeter_lf or 0)
    if u == "ea":
        return float(m.count or 0) or 1.0
    return 0.0


def rows(model: WorksheetModel) -> list[dict]:
    """The flat Lines table, as dicts — the report's spine, and what the tests assert on."""
    packs = _packs()
    si_by_tag = _si_by_tag(model)
    si_by_id = {si.id: si for si in model.scope_items}
    out: list[dict] = []
    for ln in _lines(model):
        tag = ln.finish_tag or ""
        si, identity = _scope_for_line(ln, si_by_id, si_by_tag)
        pack = _pack_size(packs.get(ln.product_key or "", ""))
        qty = None if ln.needs_qty else ln.qty
        is_labor = (ln.role or "") in LABOR_ROLES
        base = ln.base_qty
        basis, waste_pct, coverage = ln.basis or "", ln.waste_pct or 0, ln.coverage
        assumed = False
        typed = _typed_qty(model, ln) is not None
        if typed:
            # a quantity typed in the Estimate is what is ordered, in its own unit (the Buy list's reading): it is the
            # base too, with no waste or coverage on top. Base qty printed the condition's 8,790.56 SF beside an order
            # of 13 gal with Waste 0 (W11 Condition Report)
            base, basis, waste_pct, coverage = qty, "", 0, None
        if is_labor and qty is None and si is not None:
            qty = _labor_fallback_qty(ln.unit or "", si)
            base = base if base is not None else qty
            assumed = True
        # actual vs waste, per line: waste qty is the waste share of the base (actual) quantity,
        # in basis units — order qty then applies coverage on top.
        # a typed quantity prints as typed, to 4 decimals (owner E2, markup.typed_qty); every other one to 2
        nd = TYPED_QTY_PLACES if typed else 2
        waste_qty = _r(float(base) * float(waste_pct), nd) if base is not None else None
        out.append({
            **_identity(si, identity),
            "scope_item_ref": si.id if si else (ln.scope_item_ref or ""),
            "condition": tag,
            "variant": _variant_of(tag),
            "flooring_type": _type_word(ln.flooring_type or (si.flooring_type.value if si else "")),
            "kind": "Labor" if is_labor else "Material",
            "role": ln.role or "",
            "item": ln.item or "",
            "base_qty": _r(base, nd),
            "basis": basis,
            "waste_pct": _r(waste_pct * 100, 2),
            "waste_qty": waste_qty,
            "coverage": _r(coverage),
            "typed": typed,
            "order_qty": _r(qty, nd),
            "unit": ln.unit or "",
            "containers": (_ceil_div(qty, pack) if (pack and qty is not None) else None),
            "pack": packs.get(ln.product_key or "", "") if pack else "",
            "needs_qty": bool(ln.needs_qty),
            "assumed": assumed,
            "owner_furnished": bool(getattr(ln, "owner_furnished", False)),
            "sundry": bool(getattr(ln, "sundry", False)),
            "product_key": ln.product_key or "",
            "recipe": ln.recipe or "",
            "_sort": _role_rank(ln.role or ""),
        })
    out.sort(key=lambda r: (r["condition"].lower(), r["_sort"], r["item"].lower()))
    for r in out:
        r.pop("_sort", None)
    return out


def _type_word(value) -> str:
    """The flooring type a condition names, blank when it names none: "unknown" and "other" are internal taxonomy and
    printed on every door, frame and glazing row of the report (doors trade check 2026-11-21)."""
    v = str(getattr(value, "value", value) or "")
    return "" if v in ("unknown", "other") else v


def _variant_of(tag: str) -> str:
    """The twin's variant label, read back off the tag ("SV-1 — 2nd Floor" → "2nd Floor"), so a
    family reads as a family in a pivot without the report needing the canvas conditions."""
    i = (tag or "").find(" — ")
    return tag[i + 3:].strip() if i != -1 else ""


def _r(v, nd: int = 2):
    try:
        return round(float(v), nd)
    except (TypeError, ValueError):
        return None


def _ceil_div(qty, pack) -> Optional[int]:
    try:
        import math
        return int(math.ceil(float(qty) / float(pack)))
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def buy_list(model: WorksheetModel) -> list[dict]:
    """Materials across every condition, aggregated by item + unit.

    Aggregated from BASE quantities and re-divided by coverage — never by summing per-condition
    container counts. Five conditions each rounding up their own pail invents four pails nobody
    needs, and that error compounds with every twin an estimator adds."""
    packs = _packs()
    agg: dict[tuple, dict] = {}
    by_id = {si.id: si for si in model.scope_items}
    by_tag = _si_by_tag(model)
    for ln in _lines(model):
        if (ln.role or "") in LABOR_ROLES:
            continue
        # Distinct catalog products and owner-furnished supply cannot share an order.
        # Legacy unnamed products retain the established label/unit aggregation.
        product = ("product", ln.product_key) if ln.product_key else ("label", (ln.item or "").strip().lower())
        key = (product, (ln.unit or "").strip().lower(), bool(ln.owner_furnished))
        a = agg.setdefault(key, {
            "item": ln.item or "", "unit": ln.unit or "", "coverage": ln.coverage, "basis": ln.basis or "",
            "product_key": ln.product_key or "", "eff_base": 0.0, "order_qty": 0.0,
            "actual": 0.0, "conditions": [], "scope_item_refs": [], "trades": [], "work_packages": [],
            "owner_furnished": bool(ln.owner_furnished), "needs_qty": False, "no_coverage": False, "typed": False,
        })
        scope, _ = _scope_for_line(ln, by_id, by_tag)
        for field, value in (("scope_item_refs", scope.id if scope else ln.scope_item_ref),
                             ("trades", (scope.trade or "flooring") if scope else ""),
                             ("work_packages", getattr(scope, "work_package_id", "") if scope else "")):
            if value and value not in a[field]:
                a[field].append(value)
        if ln.finish_tag and ln.finish_tag not in a["conditions"]:
            a["conditions"].append(ln.finish_tag)
        if ln.needs_qty or ln.qty is None:
            a["needs_qty"] = True
            continue
        if _typed_qty(model, ln) is not None:
            # a quantity typed in the Estimate is what is ordered, in the row's purchase unit: no coverage or waste
            # applied again, and no measured demand to set beside it
            a["order_qty"] += float(ln.qty)
            a["actual"] += float(ln.qty)
            a["typed"] = True
            continue
        # Each line converts to purchase units at ITS OWN coverage — the same product can be
        # trowelled differently under carpet tile than under LVT, so one blended rate would be
        # wrong. What must not happen is ROUNDING per line: the fractions are carried and the
        # ceiling is taken once, over the job.
        eff = float(ln.base_qty or 0) * (1 + float(ln.waste_pct or 0))
        if ln.coverage:
            a["eff_base"] += eff / float(ln.coverage)      # fractional containers, unrounded
            a["actual"] += float(ln.base_qty or 0) / float(ln.coverage)   # demand before waste
            a["coverage"] = a["coverage"] or ln.coverage   # reported for reference only
        else:
            a["no_coverage"] = True
            a["order_qty"] += float(ln.qty)                # already a measured quantity (SF/LF)
            a["actual"] += float(ln.base_qty or 0)         # demand before waste
    out = []
    for a in agg.values():
        import math
        qty = a["order_qty"]
        if a["eff_base"]:
            qty += math.ceil(a["eff_base"])
        pack = _pack_size(packs.get(a["product_key"], ""))
        nd = TYPED_QTY_PLACES if a["typed"] else 2   # a typed quantity in the sum keeps its typed decimals
        actual = _r(a["actual"], nd)
        out.append({
            "item": a["item"], "unit": a["unit"],
            "actual_qty": actual,
            "order_qty": _r(qty, nd),
            # order − actual = waste share PLUS the single container round-up; broken out so
            # the buy list reads actual vs waste without hiding what rounding added.
            "waste_qty": _r(qty - actual, nd) if (actual is not None and qty is not None) else None,
            "coverage": _r(a["coverage"]), "basis": a["basis"],
            "containers": _ceil_div(qty, pack) if pack else None,
            "pack": packs.get(a["product_key"], "") if pack else "",
            "conditions": ", ".join(a["conditions"]),
            "scope_item_refs": a["scope_item_refs"], "trades": a["trades"],
            "work_package_ids": a["work_packages"], "owner_furnished": a["owner_furnished"],
            "needs_qty": a["needs_qty"],
        })
    out.sort(key=lambda r: r["item"].lower())
    return out


def _steel_weights(m) -> dict:
    """Steel by weight, beside LF and count: lb/ft (or lb each), total pounds and tons. Blank when no weight is stated."""
    from takeoff_export import _weights
    w = _weights(m)
    return {"weight_lb_per_ft": w["weight_lb_per_ft"] or "", "each_lb": w["each_lb"] or "",
            "total_lb": "" if w["total_lb"] is None else _r(w["total_lb"]), "total_tons": "" if w["total_tons"] is None else _r(w["total_tons"], 3)}


def condition_rows(model: WorksheetModel) -> list[dict]:
    """One row per condition: what was measured, and how many lines came out of it."""
    by_id = {si.id: si for si in model.scope_items}
    by_tag = _si_by_tag(model)
    ln_by_scope: dict[str, list] = {}
    unresolved_tags: dict[str, int] = {}
    for ln in _lines(model):
        scope, _ = _scope_for_line(ln, by_id, by_tag)
        if scope is not None:
            ln_by_scope.setdefault(scope.id, []).append(ln)
        else:
            tag = ln.finish_tag or ""
            unresolved_tags[tag] = unresolved_tags.get(tag, 0) + 1
    out = []
    for si in model.scope_items:
        m = si.measure
        lines = ln_by_scope.get(si.id, [])
        mats = [l for l in lines if (l.role or "") not in LABOR_ROLES]
        lab = [l for l in lines if (l.role or "") in LABOR_ROLES]
        floors = sorted({b.floor for b in (si.measure_by or []) if b.floor})
        rooms = sorted({b.room for b in (si.measure_by or []) if b.room and b.room != "Unassigned"})
        out.append({
            **_identity(si),
            "unresolved_lines": unresolved_tags.get(si.finish_tag or "", 0),
            "condition": si.finish_tag or "",
            "variant": _variant_of(si.finish_tag or ""),
            "flooring_type": _type_word(si.flooring_type.value if si.flooring_type else ""),
            "labor_class": si.labor_class or "",
            "substrate": m.substrate or "",
            "status": si.status.value if si.status else "",
            "area_sf": _r(m.area_sf), "perimeter_lf": _r(m.perimeter_lf),
            "wall_sf": _r(m.wall_sf), "count": _r(m.count),
            **_steel_weights(m),
            "material_lines": len(mats), "labor_lines": len(lab),
            "floors": ", ".join(floors), "rooms": len(rooms),
            "excluded": bool(si.excluded),
            "source": m.source or "",
        })
    out.sort(key=lambda r: r["condition"].lower())
    return out


# ── workbook ─────────────────────────────────────────────────────────────────

_HEAD_FILL = PatternFill("solid", fgColor="1F2A44")
_HEAD_FONT = Font(color="FFFFFF", bold=True, size=10)
_NOTE_FONT = Font(italic=True, size=9, color="666666")


def _sheet(wb: Workbook, title: str, headers: list[str], note: str = "") -> Any:
    ws = wb.create_sheet(title)
    if note:
        ws.append([note])
        ws["A1"].font = _NOTE_FONT
    ws.append(headers)
    hrow = ws.max_row
    for c in range(1, len(headers) + 1):
        cell = ws.cell(row=hrow, column=c)
        cell.fill, cell.font = _HEAD_FILL, _HEAD_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.freeze_panes = f"A{hrow + 1}"
    # a filter over the header row is what makes this usable in Excel without any setup
    ws.auto_filter.ref = f"A{hrow}:{get_column_letter(len(headers))}{hrow}"
    return ws


def _widths(ws, widths: dict[str, int]) -> None:
    for col, w in widths.items():
        ws.column_dimensions[col].width = w


def _metric_rows(line_rows, conds, buys):
    """The report's rows in m, m² and m³ (a metric project). A line's base and waste quantities are in its basis units
    (area_sf → m², perimeter_lf → m) and its coverage is basis units per purchase unit (m² per gallon); its order
    quantity is in its own unit (sf → m², sy → m², lf → m; gal, ea, hr unchanged)."""
    U = export_units

    def per_basis(v, basis):
        f = U.basis_factor(basis, "metric")
        return _r(v * f) if (f and isinstance(v, (int, float))) else v

    lines = []
    for r in line_rows:
        q, unit = U.qty(r["order_qty"], r["unit"], "metric", 2)
        if r.get("typed"):   # a typed quantity's base is in its own unit, as its order is
            lines.append({**r, "base_qty": U.qty(r["base_qty"], r["unit"], "metric", 2)[0],
                          "waste_qty": U.qty(r["waste_qty"], r["unit"], "metric", 2)[0], "order_qty": q, "unit": unit})
            continue
        lines.append({**r, "base_qty": per_basis(r["base_qty"], r["basis"]), "waste_qty": per_basis(r["waste_qty"], r["basis"]),
                      "coverage": per_basis(r["coverage"], r["basis"]), "order_qty": q, "unit": unit,
                      "basis": U.measure(r["basis"], None, "metric")[0] if r["basis"] else ""})
    cs = [{**r, **{k: U.measure(k, r[k], "metric")[1] for k in ("area_sf", "perimeter_lf", "wall_sf")}} for r in conds]
    bs = []
    for r in buys:
        unit = r["unit"]
        bs.append({**r, **{k: U.qty(r[k], unit, "metric", 2)[0] for k in ("actual_qty", "order_qty", "waste_qty")},
                   "unit": U.unit_label(unit, "metric"), "coverage": per_basis(r["coverage"], r.get("basis"))})
    return lines, cs, bs


def export(model: WorksheetModel, out_path: str, record: dict | None = None, units: str | None = None) -> dict:
    """Write the Condition Report workbook. Returns a summary of what it holds. ``units``: "metric" writes every
    quantity in m, m² and m³ (default: the project's, export_units.system)."""
    record = record or {}
    units = units or export_units.system(model)
    metric = units == "metric"
    H = lambda text: export_units.header(text, units)
    line_rows = rows(model)
    conds = condition_rows(model)
    buys = buy_list(model)
    if metric:
        line_rows, conds, buys = _metric_rows(line_rows, conds, buys)
    detailed = any(si.trade or si.work_package_id for si in model.scope_items) or any(
        r["scope_identity"] in ("unresolved", "missing_reference") for r in line_rows)
    identity = lambda fields: fields if detailed else []

    wb = Workbook()
    wb.remove(wb.active)   # openpyxl seeds a blank "Sheet"

    name = record.get("project_name") or getattr(model, "project_name", "") or model.project_id
    # 1 — Lines: the sheet. Flat, filterable, pivot-ready.
    ws = _sheet(wb, "Lines", [
        "Condition", "Variant", "Type", "Kind", "Role", "Item", "Base qty", "Basis",
        "Waste %", "Waste qty", "Coverage", "Order qty", "Unit", "Containers", "Pack",
        "Needs qty", "OFCI", "Sundry", "Product key", "Recipe",
    ] + identity(["Trade", "Work package", "Scope reference", "Identity"]), note=f"{name} — every condition's primary material, supporting materials and labor. "
            f"Quantities only. Base qty is the actual measured demand; Waste qty is the waste "
            f"share of it (basis units); Order qty includes waste and coverage.")
    for r in line_rows:
        ws.append([r["condition"], r["variant"], r["flooring_type"], r["kind"], r["role"], r["item"],
                   r["base_qty"], r["basis"], r["waste_pct"], r["waste_qty"], r["coverage"],
                   r["order_qty"], r["unit"], r["containers"], r["pack"],
                   "yes" if r["needs_qty"] else "", "yes" if r["owner_furnished"] else "",
                   "yes" if r["sundry"] else "", r["product_key"], r["recipe"]] + identity([r["trade"], r["work_package_id"], r["scope_item_ref"], r["scope_identity"]]))
    _widths(ws, {"A": 24, "B": 13, "C": 14, "D": 9, "E": 15, "F": 38, "S": 22, "T": 16})

    # 2 — Conditions: the measured side, one row each.
    # the weight columns appear only when some condition states a weight, so every other workbook is unchanged
    weight_head = ["Weight lb/ft", "Each lb", "Total lb", "Total tons"] if any(r["weight_lb_per_ft"] or r["each_lb"] for r in conds) else []
    ws2 = _sheet(wb, "Conditions", [
        "Condition", "Variant", "Type", "Labor class", "Substrate", "Status",
        H("Area SF"), H("Perimeter LF"), H("Wall SF"), "Count", *weight_head, "Material lines", "Labor lines",
        "Floors", "Rooms", "Excluded", "Measure source",
    ] + identity(["Trade", "Work package", "Scope reference", "Unresolved lines"]), note="One row per condition — what was measured and how many lines it exploded into.")
    for r in conds:
        ws2.append([r["condition"], r["variant"], r["flooring_type"], r["labor_class"], r["substrate"],
                    r["status"], r["area_sf"], r["perimeter_lf"], r["wall_sf"], r["count"],
                    *([r["weight_lb_per_ft"], r["each_lb"], r["total_lb"], r["total_tons"]] if weight_head else []),
                    r["material_lines"], r["labor_lines"], r["floors"], r["rooms"],
                    "yes" if r["excluded"] else "", r["source"]] + identity([r["trade"], r["work_package_id"], r["scope_item_ref"], r["unresolved_lines"]]))
    _widths(ws2, {"A": 24, "B": 13, "C": 14, "D": 14, "E": 14, "M": 22})

    # 3 — Buy list: what goes on the order.
    ws3 = _sheet(wb, "Buy list", [
        "Item", "Actual qty", "Order qty", "Waste qty", "Unit", "Containers", "Pack",
        "Coverage", "Conditions", "Needs qty",
    ] + identity(["Trades", "Work packages", "Scope references", "By owner"]), note="Materials across every condition. Actual qty is demand before waste; Waste qty = "
            "Order − Actual (waste share plus the single container round-up). Aggregated from "
            "base quantities and divided by coverage ONCE — not by summing each condition's "
            "rounded-up containers.")
    for r in buys:
        ws3.append([r["item"], r["actual_qty"], r["order_qty"], r["waste_qty"], r["unit"],
                    r["containers"], r["pack"], r["coverage"], r["conditions"],
                    "yes" if r["needs_qty"] else ""] + identity([", ".join(r["trades"]), ", ".join(r["work_package_ids"]),
                    ", ".join(r["scope_item_refs"]), "yes" if r["owner_furnished"] else ""]))
    _widths(ws3, {"A": 40, "G": 16, "I": 34})

    # 4 — Labor: what gets priced.
    ws4 = _sheet(wb, "Labor", [
        "Condition", "Variant", "Type", "Labor line", "Qty", "Unit", "Base qty", "Waste %",
        "Waste qty", "Assumed",
    ] + identity(["Trade", "Work package", "Scope reference", "Identity"]), note="Labor only, per condition — the lines your rate sheet covers. Every labor line "
            "carries a number: an Assumed line derives it from the condition's measure "
            + ("(m² = area, m = perimeter, ls = 1) — challenge it, don't trust it." if metric else
               "(sf = area, sy = area/9, lf = perimeter, ls = 1) — challenge it, don't trust it."))
    lab = [r for r in line_rows if r["kind"] == "Labor"]
    for r in lab:
        ws4.append([r["condition"], r["variant"], r["flooring_type"], r["item"], r["order_qty"],
                    r["unit"], r["base_qty"], r["waste_pct"], r["waste_qty"],
                    "yes" if r["assumed"] else ""] + identity([r["trade"], r["work_package_id"],
                    r["scope_item_ref"], r["scope_identity"]]))
    _widths(ws4, {"A": 24, "B": 13, "C": 14, "D": 32})

    # 5 — By floor, only when the takeoff recorded where it was traced.
    floors = _floors(model)
    if floors:
        ws5 = _sheet(wb, "By floor", ["Condition", "Item", "Kind", "Unit"] + identity(["Trade", "Work package", "Scope reference", "Identity"]) + [*floors, "Floors ∑", "Job"],
                     note="Per-floor quantities. A container line rounds up on every floor, so "
                          "'Floors ∑' can run above 'Job' — 'Job' is the number to buy.")
        for r in _by_floor(model, floors):
            if metric:
                conv = lambda v, u=r["unit"]: export_units.qty(v, u, "metric", 2)[0]
                r = {**r, "unit": export_units.unit_label(r["unit"], "metric"), "qty": {k: conv(v) for k, v in r["qty"].items()},
                     "floors_sum": conv(r["floors_sum"]), "job": conv(r["job"])}
            ws5.append([r["condition"], r["item"], r["kind"], r["unit"]] + identity([r["trade"], r["work_package_id"], r["scope_item_ref"], r["scope_identity"]]) +
                       [*[r["qty"].get(f) for f in floors], r["floors_sum"], r["job"]])
        _widths(ws5, {"A": 24, "B": 38})

    wall_rows = [(scope, "", row) for scope in model.scope_items for row in scope.measure.wall_measurements]
    wall_rows += [(scope, alternate.alternate, row) for scope in model.scope_items for alternate in scope.alternate_measures for row in alternate.wall_measurements]
    if wall_rows:
        wall_sheet = _sheet(wb, "Wall measurements", ["Scope reference", "Trade", "Work package", "Alternate", "Shape", "Condition", "Wall type",
            *map(H, ["Gross SF", "Deducted SF", "Net SF", "Installed board SF", "Insulation SF", "Framing run LF"]), "Multiplier",
            "Sides", "Layers", H("Board width ft"), H("Board length ft"), "Waste %", "Fractional sheets before waste",
            "Source sheets", "Method", "Version", "Stated finish level", "Estimator requirement decision"],
            note="Authored wall arithmetic per run before the condition multiplier. Waste and product rounding apply once in the existing estimate. No stud/fastener counts or verified fire/acoustic requirements.")
        for scope, alternate, row in wall_rows:
            values = [scope.id, scope.trade, scope.work_package_id, alternate, row.shape_id, row.condition_id, row.inputs.wall_type,
                row.gross_sf, row.deduction_sf, row.net_sf, row.installed_board_sf, row.insulation_sf, row.framing_run_lf, row.multiplier,
                row.inputs.sides, row.inputs.layers, row.inputs.sheet_width_ft, row.inputs.sheet_length_ft, row.inputs.waste_pct * 100,
                row.fractional_sheets, ", ".join(ref.sheet_id for ref in row.source_refs), row.method.id, row.method.version,
                row.inputs.finish_level, row.inputs.requirements_note]
            if metric:
                a, m = export_units.M2_PER_SF, export_units.M_PER_FT
                for i, f in ((7, a), (8, a), (9, a), (10, a), (11, a), (12, m), (16, m), (17, m)):
                    if isinstance(values[i], (int, float)) and not isinstance(values[i], bool):
                        values[i] = _r(values[i] * f, 3)
            wall_sheet.append(["'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")) else value for value in values])
    # Every cell here is data (names, notes, items from a customer's plans): none is a formula. openpyxl turns a string that
    # starts with "=" into one, so a condition called =HYPERLINK(...) would run when the file is opened. Store it as text.
    for sheet in wb.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
    wb.save(out_path)
    return {"out": out_path, "lines": len(line_rows), "conditions": len(conds),
            "buy_list": len(buys), "labor_lines": len(lab), "floors": floors}


def _floors(model: WorksheetModel) -> list[str]:
    seen = {b.floor for si in model.scope_items for b in (si.measure_by or []) if b.floor}
    named = sorted(x for x in seen if x != "Unassigned")
    return named + (["Unassigned"] if "Unassigned" in seen else [])


def _by_floor(model: WorksheetModel, floors: list[str]) -> list[dict]:
    """One row per (condition × item) with a column per floor plus the whole-job number.

    Same seam the bid sheet's By Floor tab uses (`ScopeItem.measure_by`), and the same honest
    caveat: the engine is re-run per floor rather than prorated, because seam factor, perimeter
    and coverage minimums are not linear in area."""
    import bidsheet_export
    agg: dict[tuple, dict] = {}
    si_by_tag = _si_by_tag(model)
    si_by_id = {si.id: si for si in model.scope_items}

    def key(ln, scope):
        scope_key = scope.id if scope else ("unresolved", getattr(ln, "id", ""))
        return (scope_key, ln.finish_tag or "", ln.item or "", "Labor" if (ln.role or "") in LABOR_ROLES else "Material", ln.unit or "")

    def book(ln, where):
        scope, identity = _scope_for_line(ln, si_by_id, si_by_tag)
        k = key(ln, scope)
        a = agg.setdefault(k, {**_identity(scope, identity), "scope_item_ref": scope.id if scope else (ln.scope_item_ref or ""), "condition": k[1], "item": k[2], "kind": k[3], "unit": k[4],
                              "qty": {}, "job": None, "sort": _role_rank(ln.role or "")})
        if ln.needs_qty or ln.qty is None:
            # labor never reports blank: the Job column carries the same assumed number the
            # Lines/Labor sheets do (allowances aren't floor-attributed, so floors stay empty).
            if where is None and (ln.role or "") in LABOR_ROLES and scope is not None:
                a["job"] = _r((a["job"] or 0) + _labor_fallback_qty(ln.unit or "", scope))
            return
        if where is None:
            # a typed quantity's Job keeps its typed decimals (owner E2, markup.typed_qty)
            a["job"] = _r((a["job"] or 0) + float(ln.qty), TYPED_QTY_PLACES if _typed_qty(model, ln) is not None else 2)
        else:
            a["qty"][where] = _r(a["qty"].get(where, 0.0) + float(ln.qty))

    for floor in floors:
        m = model.model_copy(deep=True)
        keep = []
        for si in m.scope_items:
            bs = [b for b in (si.measure_by or []) if b.floor == floor]
            if not bs:
                continue
            bidsheet_export.floor_slice(si.measure, bs)
            keep.append(si)
        m.scope_items = keep
        if keep:
            for ln in _lines(m, typed=False):
                # a typed quantity is the whole job's: the floors carried the takeoff's measure (8,790.56 SF) beside
                # a Job of 13 (W11 Condition Report). Its floors stay blank, as an allowance's do; Job carries it.
                if _typed_qty(model, ln) is None:
                    book(ln, floor)
    typed_keys = set()
    for ln in _lines(model.model_copy(deep=True)):
        book(ln, None)
        if _typed_qty(model, ln) is not None:
            typed_keys.add(key(ln, _scope_for_line(ln, si_by_id, si_by_tag)[0]))
    out = []
    for k, r in agg.items():
        r["floors_sum"] = None if (k in typed_keys and not r["qty"]) else _r(sum(v for v in r["qty"].values() if v is not None))
        out.append(r)
    out.sort(key=lambda r: (r["condition"].lower(), r["sort"], r["item"].lower()))
    for r in out:
        r.pop("sort", None)
    return out
