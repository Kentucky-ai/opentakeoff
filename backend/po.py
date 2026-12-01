"""Vendor purchase-order files from the same frozen/live bid. No ordering API."""
from __future__ import annotations

import io
import re

import openpyxl

import bid_freeze
import csv_export
from money import ZERO, decimal, text
from modules.estimator_guide.engines.takeoff import norm_unit
from pricing import _norm, _price_label

HEADERS = ["Vendor", "Item", "Condition", "Category", "Cost code", "Qty", "Unit", "Unit cost", "Cost", "Warning"]


def _headers(data):
    result = list(HEADERS)
    result[7:9] = [f"Unit cost ({data['currency']})", f"Cost ({data['currency']})"]
    return result


def _vendor(line, raw, rfq):
    label = _norm(_price_label(raw)) if raw is not None else _norm(line["item"])
    rows = [row for row in rfq.line_items if row.role == line.get("role") and
            (not row.finish_tag or row.finish_tag == line.get("finish_tag")) and
            (not row.unit or norm_unit(row.unit) == norm_unit(line.get("unit", ""))) and
            label in {_norm(row.sku), _norm(row.material), _norm(f"{row.manufacturer} {row.material}")}]
    exact = [row for row in rows if row.finish_tag and row.finish_tag == line.get("finish_tag")]
    if exact:
        rows = exact
    vendors = set()
    drafts = {row.get("vendor_key"): row for row in rfq.drafts}
    for row in rows:
        key = rfq.assignments.get(row.key) or row.vendor_key
        if key == "__drop__":
            continue  # dropped from email, not from the estimator's buy quantities
        name = rfq.name_overrides.get(key) or drafts.get(key, {}).get("vendor_name")
        if name:
            vendors.add(name)
    # Conflicting RFQ matches cannot silently choose a supplier.
    if len(vendors) == 1:
        return vendors.pop(), ""
    if len(vendors) > 1:
        return "Unassigned", "CONFLICTING RFQ VENDORS"
    return line.get("vendor") or "Unassigned", ""


def build_pos(project_id, *, model=None, priced=None):
    if priced is None:
        model, priced, _settings = bid_freeze.context_for(project_id, model=model)
    else:
        model = bid_freeze.model_for(project_id, model=model)
    raw_by_id = {line.id: line for line in model.estimate_lines}
    groups = {}
    for line in priced["lines"]:
        raw = raw_by_id.get(line["id"])
        if line.get("role") == "labor" or line.get("cost_category") == "labor" or line.get("by_owner") or line.get("by_others") or line.get("responsibility_pending") or (raw is not None and raw.owner_furnished):
            continue
        # A subcontractor's lump-sum quote is a subcontract, not a vendor purchase.
        if line.get("role") == "subcontract" or line.get("cost_category") == "subcontract":
            continue
        vendor, vendor_warning = _vendor(line, raw, model.vendor_rfq)
        qty = None if line.get("qty") is None or line.get("needs_qty") else decimal(line["qty"])
        price = None if line.get("unit_price") is None else decimal(line["unit_price"])
        extended = None
        if qty is not None and price is not None:
            exact = qty * price
            # The estimate already rounded this line's cost; reuse its cent so the PO
            # and the estimate agree (float round vs Decimal HALF_UP can split a cent).
            saved = decimal(line["extended"], negative=True) if isinstance(line.get("extended"), (int, float)) else None
            extended = text(saved) if saved is not None and abs(saved - exact) < decimal("0.01") else text(exact)
        warnings = [vendor_warning] if vendor_warning else []
        if qty is None:
            warnings.append("NEEDS QUANTITY")
        if price is None:
            warnings.append("UNPRICED")
        if line.get("matched_by") == "stub":
            warnings.append("PLACEHOLDER PRICE")
        if priced.get("freeze") and not priced["freeze"].get("verified"):
            warnings.append("BID SEAL DOES NOT MATCH")
        groups.setdefault(vendor, []).append({"vendor": vendor, "item": line["item"], "finish_tag": line.get("finish_tag") or "",
                                             "category": line.get("cost_category") or "material", "cost_code": line.get("cost_code") or "",
                                             "qty": format(qty, "f") if qty is not None else None, "unit": line.get("unit") or "",
                                             "unit_cost": format(price, "f") if price is not None else None,
                                             "extended": extended, "warning": " · ".join(warnings)})
    orders = []
    for vendor, lines in sorted(groups.items()):
        total = sum((decimal(line["extended"]) for line in lines if line["extended"] is not None), ZERO)
        orders.append({"vendor": vendor, "lines": lines, "known_cost": text(total),
                       "total": text(total) if all(line["extended"] is not None for line in lines) else None})
    return {"orders": orders, "currency": priced.get("currency") or "USD", "freeze": priced.get("freeze"),
            "project_id": project_id}


def _rows(order):
    for line in order["lines"]:
        yield [line["vendor"], line["item"], line["finish_tag"], line["category"], line["cost_code"],
               decimal(line["qty"]) if line["qty"] is not None else None, line["unit"],
               decimal(line["unit_cost"]) if line["unit_cost"] is not None else None,
               decimal(line["extended"]) if line["extended"] is not None else None, line["warning"]]


def csv(data):
    return csv_export.write([_headers(data), *(row for order in data["orders"] for row in _rows(order))])


def xlsx(data):
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    for order in data["orders"]:
        title = re.sub(r"[\[\]:*?/\\]", "_", order["vendor"]).strip("' ")[:31] or "Vendor"
        base, counter = title, 1
        while title in workbook.sheetnames:
            counter += 1
            title = f"{base[:26]} {counter}"[:31]
        sheet = workbook.create_sheet(title)
        sheet.append(_headers(data))
        for row in _rows(order):
            sheet.append(row)
        sheet.append(["Total" if order["total"] is not None else "Known cost — incomplete order", None, None, None, None, None, None, None,
                      decimal(order["known_cost"])])
        for row in sheet:
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = f"A1:J{len(order['lines']) + 1}"
        for col in ("A", "B", "J"):
            sheet.column_dimensions[col].width = 40 if col != "J" else 55
        for row in sheet.iter_rows(min_row=2):
            for i in (7, 8):
                row[i].number_format = "#,##0.00;[Red]-#,##0.00"
    if not workbook.sheetnames:
        workbook.create_sheet("Purchase orders").append(["No non-labor purchase lines"])
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()
