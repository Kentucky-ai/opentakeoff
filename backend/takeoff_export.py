"""Committed takeoff files; the saved bid supplies both quantities and dollars."""
from __future__ import annotations

from trade_labels import display_name
import io

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

import csv_export
import export_units
import proposal_export
import schedule_counts

MEASURES = ("area_sf", "perimeter_lf", "wall_sf", "count", "joint_lf", "seam_lf", "steps", "volume_cy")
LINE_FIELDS = ("id", "scope_item_ref", "finish_tag", "trade", "item", "role", "cost_category",
               "cost_code", "cost_item_ref", "productivity_ref", "unit", "basis", "base_qty", "qty", "waste_pct",
               "coverage", "qty_note", "needs_qty", "by_owner", "hours",
               "work_package_id", "scope_ownership", "cost_policy", "by_others", "responsibility_pending")
PRICE_FIELDS = ("currency", "unit_price", "extended", "price_tbd", "matched_by")


def _package_trade(record, package_id) -> str:
    for package in (record or {}).get("work_packages") or []:
        if isinstance(package, dict) and package_id and package.get("id") == package_id:
            return str(package.get("trade") or package.get("label") or "")
    return ""


WEIGHT_FIELDS = ("weight_lb_per_ft", "each_lb", "total_lb", "total_tons")


def _weights(measure) -> dict:
    """Steel by weight: the run's lb/ft (or a count's lb each) beside its total pounds and tons, so the takeoff data shows
    LF, lb/ft, lb and tons. Blank, never zero, for a scope with no weight stated."""
    params = getattr(measure, "params", None) or {}
    per_ft, each = params.get("weight_lb_per_ft"), params.get("each_lb")
    lf, count = getattr(measure, "perimeter_lf", None), getattr(measure, "count", None)
    total = None
    if per_ft and lf:
        total = float(per_ft) * float(lf)
    elif each and count:
        total = float(each) * float(count)
    return {"weight_lb_per_ft": per_ft, "each_lb": each,
            "total_lb": None if total is None else round(total, 2), "total_tons": None if total is None else round(total / 2000.0, 4)}


def build(model, priced, record=None, settings=None, *, prices="none", units=None, internal=False):
    """``internal``: the Internal draft of a bid file — each line also carries its direct cost (``cost_unit_price``,
    ``cost_extended``) beside the sell the client copy prints, so the two files differ in what they are for (live test
    2026-12-14: the internal-draft CSV was the client CSV under another name)."""
    if prices not in ("none", "cost", "bid"):
        raise ValueError("prices must be none, cost or bid")
    units = units or export_units.system(model, settings=settings)
    scopes = {s.id: s for s in model.scope_items}
    estimates = {line.id: line for line in model.estimate_lines}
    sell = {}
    if prices == "bid":
        ctx = proposal_export.build_context(model, record, settings, priced)
        sell = {line["id"]: line for line in ctx["labor_lines"] + ctx["material_lines"]}
    lines = []
    for source in priced["lines"]:
        scope = scopes.get(source.get("scope_item_ref"))
        estimate = estimates.get(source.get("id"))
        line = {field: source.get(field) for field in LINE_FIELDS}
        # a hand-added line (no scope item) is its work package's trade (drywall trade check 2026-11-21: exported blank)
        # a flooring condition saves its trade blank (blank is flooring: scope_adapter, the bid sheet): the Trade column
        # was empty on every row of a flooring job (W11 exports)
        line["trade"] = (getattr(scope, "trade", "") or _package_trade(record, source.get("work_package_id"))
                         or _package_trade(record, getattr(scope, "work_package_id", "")) or ("flooring" if scope else ""))
        for field in ("basis", "base_qty", "waste_pct", "coverage", "qty_note", "cost_item_ref", "productivity_ref"):
            line[field] = getattr(estimate, field, source.get(field))
        # a schedule condition's count until it is counted on the plans says so (pricing qty_from)
        if said := schedule_counts.QTY_FROM_NOTE.get(source.get("qty_from") or ""):
            line["qty_note"] = f"{line['qty_note']}; {said}" if line.get("qty_note") else said
        line.update({field: getattr(getattr(scope, "measure", None), field, None) for field in MEASURES})
        line.update(_weights(getattr(scope, "measure", None)))
        if source.get("description"):
            line["description"] = source["description"]   # its Description on the proposal names it (line_name)
        if source.get("qty_typed"):
            line["qty_typed"] = True   # typed in the Estimate: printed with its typed decimals (shown_qty)
        if prices != "none":
            money_line = sell.get(source["id"], {}) if prices == "bid" else source
            line.update({field: money_line.get(field) for field in PRICE_FIELDS})
            line["currency"] = priced.get("currency") or "USD"
            if internal and prices == "bid":
                line["cost_unit_price"], line["cost_extended"] = source.get("unit_price"), source.get("extended")
        lines.append(line)
    measures = [{"scope_item_ref": s.id, "finish_tag": s.finish_tag, "trade": getattr(s, "trade", ""),
                 **{field: getattr(s.measure, field, None) for field in MEASURES},
                 "params": getattr(s.measure, "params", {})} for s in model.scope_items if not s.excluded]
    freeze = priced.get("freeze") or {}
    result = {"project_id": model.project_id, "prices": prices, "internal": bool(internal and prices == "bid"),
              "currency": priced.get("currency") or "USD",
              "freeze": {k: freeze[k] for k in ("number", "seal", "verified", "model_sha256") if k in freeze},
              "lines": lines, "measures": measures}
    purchases = [{"line_id": line.id, "finish_tag": line.finish_tag, "product": line.item,
                  "order_qty": line.qty, **line.purchase_calculation.model_dump(exclude_none=True)}
                 for line in model.estimate_lines if line.purchase_calculation]
    if purchases:
        result["purchase_inputs"] = purchases
    if prices != "none":
        result["totals"] = priced["totals"]
        result["note"] = ("Bid component prices follow the proposal; shared travel, tax and markups are in totals. "
                          "Owner-furnished and quantity-less lines have no bid price." if prices == "bid" else
                          "Unit prices and extensions are direct costs; bid totals include markups.")
        result["placeholder_lines"] = priced.get("stub_lines", 0)
    if priced.get("alternates"):
        result["alternates"] = priced["alternates"]
    result["units"] = units
    return _metric(result) if units == "metric" else result


_LINE_QTY = ("base_qty", "qty")


def _metric(data):
    """The same takeoff in m, m² and m³ (a metric project): each line's quantity and unit, its unit price the other
    way (so the extension is the same dollars), the measure columns renamed and converted (area_sf → area_m2)."""
    U = export_units

    def line(src):
        out = dict(src)
        unit = src.get("unit")
        for f in _LINE_QTY:
            out[f] = U.qty(src.get(f), unit, "metric", 4)[0]
        out["unit"] = U.unit_label(unit, "metric")
        if U.factor(unit):
            out.pop("qty_typed", None)   # a converted quantity prints as every converted one does, to the hundredth
        for f in ("unit_price", "cost_unit_price"):
            if f in src:
                out[f] = U.price(src.get(f), unit, "metric", 4)
        bf = U.basis_factor(src.get("basis"), "metric")
        if bf and isinstance(src.get("coverage"), (int, float)):
            out["coverage"] = round(src["coverage"] * bf, 4)
        for f in MEASURES:
            if f in out:
                name, value = U.measure(f, out.pop(f), "metric")
                out[name] = value
        return out

    def measure(m):
        out = {}
        for k, v in m.items():
            name, value = U.measure(k, v, "metric")
            out[name] = value
        return out

    data = {**data, "lines": [line(x) for x in data["lines"]], "measures": [measure(m) for m in data["measures"]]}
    if data.get("purchase_inputs"):
        data["purchase_inputs"] = [{**p, **dict(zip(("order_qty", "unit"), U.qty(p.get("order_qty"), p.get("unit"), "metric", 4)))}
                                   for p in data["purchase_inputs"]]
    if data.get("alternates"):
        alts = []
        for alt in data["alternates"]:
            lines = []
            for x in alt.get("lines") or []:
                unit = x.get("unit")
                y = {**x, "delta_qty": U.qty(x.get("delta_qty"), unit, "metric", 4)[0], "unit": U.unit_label(unit, "metric")}
                if U.factor(unit):
                    y.pop("qty_typed", None)   # a converted quantity prints to the hundredth
                if "unit_price" in x:
                    y["unit_price"] = U.price(x.get("unit_price"), unit, "metric", 4)
                lines.append(y)
            alts.append({**alt, "lines": lines})
        data["alternates"] = alts
    return data


def empty_reason(data) -> str:
    """Why this export has nothing in it yet ("" when it has): an agent must not call an empty file ready (QA: an empty
    estimate was announced "ready" to the estimator). ASCII only: it rides in a response header."""
    lines = data.get("lines") or []
    if not lines:
        return "the estimate has no lines yet: send the takeoff to the estimate first"
    if data.get("prices") != "none" and not any(isinstance(x.get("extended"), (int, float)) and x["extended"] for x in lines):
        return "no estimate line has a price yet: the totals are $0"
    return ""


def _measure_fields(data):
    return tuple(export_units.measure(f, None, data.get("units") or "imperial")[0] for f in MEASURES)


def rows(data):
    # weight columns only when some line states a weight: every other takeoff data file keeps its columns
    weighed = WEIGHT_FIELDS if any(line.get("weight_lb_per_ft") or line.get("each_lb") for line in data["lines"]) else ()
    fields = (*LINE_FIELDS, *_measure_fields(data), *weighed, *(PRICE_FIELDS if data["prices"] != "none" else ()))
    return [list(fields), *[[line.get(field) for field in fields] for line in data["lines"]]]


def csv(data):
    return csv_export.write(rows(data))


def sheet(workbook, title, values):
    """All customer strings are literal cells, including formula-shaped labels."""
    ws = workbook.create_sheet(title)
    widths: list[int] = []
    xml_safe = csv_export.xml_safe
    cell_fn = ws.cell
    for r, row in enumerate(values, 1):
        # ws.max_row is O(cells) in openpyxl, so reading it per row made a 9,000-line takeoff take 80 s.
        for c, value in enumerate(row, 1):
            if isinstance(value, str):
                safe = xml_safe(value)
                cell = cell_fn(row=r, column=c, value=safe)
                cell.data_type = "s"
                n = len(safe)
            else:
                cell_fn(row=r, column=c, value=value)
                n = 0 if value is None or value == "" else len(str(value))
            if c > len(widths):
                widths.append(n)
            elif n > widths[c - 1]:
                widths[c - 1] = n
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    bold = Font(bold=True)
    for cell in ws[1]:
        cell.font = bold
    for c, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(c)].width = min(48, max(12, w + 2))
    return ws


def xlsx(data):
    import json
    book = Workbook()
    book.remove(book.active)
    sheet(book, "Takeoff", rows(data))
    keys = ("scope_item_ref", "finish_tag", "trade", *_measure_fields(data), "params")
    sheet(book, "Measures", [keys, *[[json.dumps(m[k]) if k == "params" else m[k] for k in keys] for m in data["measures"]]])
    summary = [["Field", "Value"], ["Project", data["project_id"]], ["Prices", data["prices"]],
               ["Currency", data["currency"]], ["Units", data.get("units") or "imperial"], *[["Freeze " + k, v] for k, v in data["freeze"].items()]]
    if "totals" in data:
        summary.extend([[k, v] for k, v in data["totals"].items() if isinstance(v, (int, float))])
        summary.extend([["Note", data["note"]], ["Placeholder lines", data["placeholder_lines"]]])
    sheet(book, "Summary", summary)
    purchase_sheet(book, data)
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()


# ── the estimate as an estimator reads it (audit #72) ─────────────────────────
# The data export above carries every internal field (scope_item_ref, cost_policy, responsibility_pending...) for
# integrations. "Estimate spreadsheet" is the one a person opens: named columns, a plain status per line, and the
# bid's totals.
_KIND_NAMES = {"labor": "Labor", "material": "Material", "finish": "Material", "adhesive": "Material",
               "equipment": "Equipment", "subcontract": "Subcontract", "travel": "Travel", "other": "Other"}


def line_status(line: dict) -> str:
    """One plain word for where a line stands — the Estimate tab's own vocabulary."""
    if line.get("responsibility_pending"):
        return "Who furnishes it is unresolved"
    if line.get("by_others"):
        return "By others"
    if line.get("price_tbd"):
        return "Selection pending"
    if line.get("needs_qty"):
        return "Needs a quantity"
    if line.get("by_owner"):
        return "Owner furnished"
    if line.get("matched_by") == "stub":
        return "Placeholder price"
    if "extended" not in line:
        return ""
    return "Needs a price" if line.get("extended") is None else "Priced"


def _with_weight_note(line) -> str:
    """A ton / lb line says where its weight came from: "484.43 LF × 30 lb/ft = 14,533 lb"."""
    note = line.get("qty_note") or ""
    if str(line.get("unit") or "").lower() not in ("ton", "tons", "lb", "lbs"):
        return note
    per_ft, each, total = line.get("weight_lb_per_ft"), line.get("each_lb"), line.get("total_lb")
    if per_ft and line.get("perimeter_m") and total:
        said = f"{line['perimeter_m']:,.2f} m × {float(per_ft) / export_units.M_PER_FT:,.2f} lb/m = {total:,.0f} lb"
    elif per_ft and line.get("perimeter_lf") and total:
        said = f"{line['perimeter_lf']:,.2f} LF × {per_ft:g} lb/ft = {total:,.0f} lb"
    elif each and line.get("count") and total:
        said = f"{line['count']:,.0f} EA × {each:g} lb = {total:,.0f} lb"
    else:
        return note
    return f"{note}; {said}" if note else said


def shown_qty(value, places=2):
    """A quantity as the Estimate grid prints it: two decimals, half up (frontend lib/estimateGrid.js shownQty). The
    spreadsheet carried the raw figure (1234.5678912) beside the grid's 1,234.57 (live test 2026-12-14). A quantity typed
    in the Estimate passes its own `places` (markup.qty_places, owner E2: 558.354 stays 558.354, as it is priced)."""
    return proposal_export._half_up(value, places) if isinstance(value, (int, float)) and not isinstance(value, bool) else value


def _delta_qty(line):
    """An alternate line's change in quantity, as its lines print theirs (a typed one with its typed decimals)."""
    from markup import typed_places
    delta = line.get("delta_qty")
    return shown_qty(delta, typed_places(delta) if line.get("qty_typed") else 2)


def _line_qty(line):
    from markup import qty_places
    return shown_qty(line.get("qty"), qty_places(line))


def price_heads(data) -> list[str]:
    """The price columns, named for what they hold: the client copy's sell (with markups, as the proposal prints it),
    a cost file's direct cost, and on the Internal draft both — the cost first. "Unit price" alone read as the price the
    estimator typed ($4.50) while it printed the sell ($6.5571)."""
    cur = data.get("currency") or "USD"
    if data["prices"] == "cost":
        return [f"Unit cost ({cur})", f"Cost extended ({cur})"]
    sell = [f"Sell unit price ({cur})", f"Sell extended ({cur})"]
    return ([f"Unit cost ({cur})", f"Cost extended ({cur})", "Labor hours"] + sell) if data.get("internal") else sell


def _unit_from(unit, qty, ext):
    if isinstance(unit, (int, float)) and isinstance(qty, (int, float)) and isinstance(ext, (int, float)):
        # owner decision (2026-11-21): unit prices to 4 decimals, money to the cent; of the quantity as printed. A price
        # that already gives the extension on the printed quantity prints as it is: a typed 1.35 on 9.97 SF ($13.46)
        # printed 1.3501, extended / quantity (W11 exports)
        own = proposal_export._half_up(unit, 4)
        if not qty or proposal_export._half_up(own * qty, 2) == proposal_export._half_up(ext, 2):
            return own
        return proposal_export._half_up(ext / qty, 4)
    return round(unit, 4) if isinstance(unit, float) else unit


def estimate_rows(data):
    priced = data["prices"] != "none"
    cur = data.get("currency") or "USD"
    head = ["Condition", "Trade", "Item", "Type", "Quantity", "Unit", "Waste %"]
    if priced:
        head += price_heads(data)
    head += ["Status", "Notes"]
    out = [head]
    for line in data["lines"]:
        kind = (_KIND_NAMES.get(str(line.get("cost_category") or "").lower())
                or ("Labor" if line.get("role") == "labor" else "Material"))
        # the trade's words, as the proposal prints it ("doors_windows" read as an id in the Trade column; doors)
        row = [line.get("finish_tag") or "", display_name(line.get("trade")) if line.get("trade") else "",
               proposal_export._client_item(proposal_export.line_name(line)),
               # "Waste %" is a percent, as the condition report prints it (5, not 0.05: concrete trade check 2026-11-21)
               kind, _line_qty(line), line.get("unit") or "",
               round(float(line["waste_pct"]) * 100, 2) if isinstance(line.get("waste_pct"), (int, float)) else line.get("waste_pct")]
        if priced:
            qty = _line_qty(line)
            money = lambda v: round(v, 2) if isinstance(v, float) else v  # noqa: E731
            if data.get("internal"):
                hours = line.get("hours")
                row += [_unit_from(line.get("cost_unit_price"), qty, line.get("cost_extended")), money(line.get("cost_extended")),
                        round(hours, 2) if isinstance(hours, float) else hours]
            ext = line.get("extended")
            row += [_unit_from(line.get("unit_price"), qty, ext), money(ext)]
        row += [line_status(line), _with_weight_note(line)]
        out.append(row)
    totals = data.get("totals") or {}
    printed = proposal_export.printed_breakdown(totals, cur) if data["prices"] == "bid" and totals else []
    if printed:
        # the breakdown the proposal prints (labor, materials, tax, overhead, profit, ...): the rows add up to the bid
        # the sections, a Subtotal of them, then tax and each markup: every summary row adds up to the bid
        out.append([""] * len(head))
        pad = [""] * (len(head) - 4)
        sections = [r for r in printed if r.get("section")]
        for r in sections:
            out.append([r["label"]] + pad + [r["amount"], "", ""])
        if sections:
            out.append(["Subtotal"] + pad + [round(sum(r["amount"] for r in sections), 2), "", ""])
        for r in printed:
            if not r.get("section"):
                out.append([r["label"]] + pad + [r["amount"], "", ""])
        out.append(["Bid total"] + [""] * (len(head) - 4) + [totals.get("bid_total"), "", ""])
    elif priced and totals:
        out.append([""] * len(head))
        # a bid's rows as the client document prints them, tax and markups included, so they add up to the bid total
        # (Labor + Materials alone left $6,228.77 of tax, overhead and profit unaccounted — drywall trade check 2026-11-21)
        printed = proposal_export.printed_breakdown(totals, cur) if data["prices"] == "bid" else []
        for row in printed:
            out.append([row["label"]] + [""] * (len(head) - 4) + [row["amount"], "", ""])
        for label, key in (() if printed else (("Labor", "labor_bid" if data["prices"] == "bid" else "labor_cost"),
                           ("Materials", "hard_material_bid" if data["prices"] == "bid" else "material_cost"),
                           ("Bid total" if data["prices"] == "bid" else "Direct cost total",
                            "bid_total" if data["prices"] == "bid" else None))):
            value = totals.get(key) if key else (totals.get("labor_cost") or 0) + (totals.get("material_cost") or 0)
            if isinstance(value, (int, float)):
                out.append([label] + [""] * (len(head) - 4) + [value, "", ""])
    out += _alternate_rows(data, head, priced)
    return out


def _alternate_rows(data, head, priced):
    """Each bid alternate after the base bid (plumbing trade check 2026-11-21: the estimate files carried the base bid
    only): a heading, its lines (the quantity it adds or takes out; in a cost file their direct cost), and its ADD /
    DEDUCT total (the bid sell in a bid file, the direct cost in a cost file). Never part of the base total above."""
    rows = []
    for alt in data.get("alternates") or []:
        sign = "DEDUCT" if str(alt.get("sign") or alt.get("kind") or "").lower() == "deduct" else "ADD"
        label = str(alt.get("label") or alt.get("id") or "Alternate")
        title = f"{label}: {alt['description']}" if alt.get("description") else label
        rows.append([""] * len(head))
        rows.append([title] + [""] * (len(head) - 3) + ["Alternate, not in the bid total", ""])
        for line in alt.get("lines") or []:
            kind = (_KIND_NAMES.get(str(line.get("section") or line.get("cost_category") or "").lower())
                    or ("Labor" if line.get("role") == "labor" else "Material"))
            row = [line.get("finish_tag") or "", display_name(line.get("trade")) if line.get("trade") else "",
                   proposal_export._client_item(proposal_export.line_name(line)), kind, _delta_qty(line), line.get("unit") or "", ""]
            if priced:
                cost = data["prices"] == "cost"
                if data.get("internal"):   # the Internal draft's cost columns: the alternate's direct cost
                    row += [line.get("unit_price"), line.get("delta_cost"), ""]
                row += [line.get("unit_price") if cost else "", line.get("delta_cost") if cost else ""]
            row += ["Needs a price" if line.get("unpriced") else ("Needs a quantity" if line.get("needs_qty") else label), ""]
            rows.append(row)
        if priced:
            value = alt.get("total") if data["prices"] == "bid" else (alt.get("delta") or {}).get("cost")
            if isinstance(value, (int, float)):
                rows.append([f"{label} {sign} total"] + [""] * (len(head) - 4) + [value, "", ""])
    return rows


def estimate_csv(data):
    return csv_export.write(estimate_rows(data))


def _line_kind(line) -> str:
    return (_KIND_NAMES.get(str(line.get("cost_category") or "").lower())
            or ("Labor" if line.get("role") == "labor" else "Material"))


def materials_rows(data):
    """The Materials tab: each supply line the estimate buys (labor left out), its order quantity and, when priced, its
    price and cost. An unentered price is an empty cell, never 0."""
    priced = data["prices"] != "none"
    cur = data.get("currency") or "USD"
    head = ["Item", "Condition", "Order quantity", "Unit"] + (price_heads(data) if priced else [])
    out = [head]
    for line in data["lines"]:
        if _line_kind(line) == "Labor":
            continue
        qty = _line_qty(line)
        row = [proposal_export._client_item(proposal_export.line_name(line)), line.get("finish_tag") or "", qty, line.get("unit") or ""]
        if priced:
            if data.get("internal"):
                row += [_unit_from(line.get("cost_unit_price"), qty, line.get("cost_extended")), line.get("cost_extended"), line.get("hours")]
            row += [_unit_from(line.get("unit_price"), qty, line.get("extended")), line.get("extended")]
        out.append(row)
    return out


def unpriced_rows(data):
    """The Unpriced tab: every line that has no price yet (nothing when the file carries no prices or all are priced)."""
    if data["prices"] == "none":
        return []
    holes = [line for line in data["lines"] if line_status(line) in ("Needs a price", "Placeholder price", "Selection pending")]
    if not holes:
        return []
    return [["Condition", "Item", "Type", "Quantity", "Unit", "Status"],
            *[[line.get("finish_tag") or "", proposal_export._client_item(proposal_export.line_name(line)), _line_kind(line),
               _line_qty(line), line.get("unit") or "", line_status(line)] for line in holes]]


def estimate_xlsx(data):
    book = Workbook()
    book.remove(book.active)
    sheet(book, "Estimate", estimate_rows(data))
    # the Estimate panel's other tabs (Michael 2026-12-03: export_estimate described Estimate / Materials / Unpriced)
    sheet(book, "Materials", materials_rows(data))
    holes = unpriced_rows(data)
    if holes:
        sheet(book, "Unpriced", holes)
    basis = {"none": "Quantities only", "cost": "Direct costs", "bid": "Bid prices (sell)"}[data["prices"]]
    if data.get("internal"):
        basis = "Internal draft: direct costs and bid prices (sell) — not for the client"
    about = [["About this file", ""], ["Prices", basis], ["Currency", data["currency"]],
             ["Units", "Metric (m, m², m³)" if data.get("units") == "metric" else "Imperial (LF, SF, CY)"]]
    if data.get("note"):
        about.append(["Note", data["note"]])
    if data.get("placeholder_lines"):
        about.append(["Placeholder-priced lines", data["placeholder_lines"]])
    if (data.get("freeze") or {}).get("number"):
        about.append(["Submitted bid", f"#{data['freeze']['number']}"])
    sheet(book, "About", about)
    purchase_sheet(book, data)
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()


def purchase_sheet(book, data):
    inputs = data.get("purchase_inputs")
    if not inputs:
        return
    fields = ("line_id", "finish_tag", "product", "order_qty", "unit", "mode", "basis", "manual_measure_unit",
              "coverage_per_unit", "coats", "depth_in", "yield_cf", "units_per_batch", "height_in", "source_ref", "tile_sku_id", "terrazzo_part", "area_fraction")
    labels = ("Estimate line", "Finish tag", "Product / SKU", "Order quantity", "Purchase unit", "Calculation", "Measured basis", "Manual SF/LF",
              "Coverage per unit", "Coats", "Thickness (in)", "Batch yield (CF)", "Units per batch", "Cove height (in)", "Supplier / source reference", "Tile layout SKU", "Terrazzo material scope", "Treated area fraction")
    sheet(book, "Purchase inputs", [labels, *[[row.get(k) for k in fields] for row in inputs]])
