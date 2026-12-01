"""Editable file mappings for cost-code budgets. No vendor API calls.

Amounts use Decimal only after leaving the unchanged pricing engine. Separate
shared-charge rows reconcile to the saved base bid plus approved change orders.
"""
from __future__ import annotations

import copy
import io
import json
import os
import tempfile
import threading

from fastapi import HTTPException
from openpyxl import Workbook

import change_orders
import company_library
import csv_export
import proposal_export
from money import ZERO, decimal, money, text
from takeoff_export import sheet

WARNING = "Verify against your import template."
VERIFIED_ON = "2026-10-12"
SOURCES = {
    "quickbooks": "https://quickbooks.intuit.com/learn-support/en-us/help-article/taxation/create-import-budgets-quickbooks-online/L7SvmSAsU_US_en_US",
    "sage": "https://www.intacct.com/ia/docs/en_US/help_action/More/Uploading_Data/GL/import-budgets.htm",
    "procore": "https://support.procore.com/products/online/user-guide/project-level/budget/tutorials/import-a-budget",
}
FIELDS = ("project_id", "cost_code", "category", "description", "currency", "base_cost", "approved_co_cost",
          "cost_budget", "base_bid", "approved_co_bid", "bid_budget", "labor_hours", "account", "cost_type")
_LOCK = threading.RLock()


def defaults(profile):
    if profile not in ("generic", "quickbooks", "sage", "procore"):
        raise HTTPException(400, "unknown accounting profile")
    def col(header, field=None, constant=None):
        return {"header": header, **({"field": field} if field else {"constant": constant})}
    columns = [col(field.replace("_", " ").title(), field) for field in FIELDS if field not in ("account", "cost_type")]
    note = "Cost-code budget with separate base and approved-change-order amounts; shared charges are separate rows."
    title = "Generic cost-code budget"
    if profile == "quickbooks":
        title = "QuickBooks Online budget"
        columns = [col("ACCOUNTS", "account"), col("JAN", "cost_budget"),
                   *[col(month, constant=0) for month in ("FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")], col("TOTAL", "cost_budget")]
        note = ("Use your downloaded QuickBooks Excel budget template and exact chart-of-accounts names. "
                "This starter places the cost budget in JAN; edit period headers and allocation to match your fiscal year. "
                "CSV is a staging file, not a native QuickBooks budget import. Starter month headers follow Intuit's Level 2 manual; current help requires the company's own template.")
    elif profile == "sage":
        title = "Sage Intacct budget"
        columns = [col("BUDGET_ID", constant=""), col("ACCT_NO", "account"), col("DEPT_ID", constant=""),
                   col("LOCATION_ID", constant=""), col("PROJECTID", "project_id"), col("Month ended Jan 2026", "cost_budget")]
        note = ("Sage Intacct GL budget CSV. Set an existing BUDGET_ID, map cost codes to existing GL accounts, "
                "and replace the reporting-period header with its exact Intacct name. This is not a Sage 100 Contractor budget_grid file.")
    elif profile == "procore":
        title = "Procore budget"
        columns = [col("Cost Code", "cost_code"), col("Cost Type", "cost_type"), col("Description", "description"),
                   col("Manual Calculation", constant=True), col("Unit Qty", constant=None),
                   col("Unit of Measure (UOM)", constant=None), col("Unit Cost", constant=None), col("Budget Amount", "cost_budget")]
        note = ("Map cost codes and cost types to your project's WBS. Copy these rows into Budget Line Items in the "
                "downloaded budget.xlsx; preserve its column layout and Importer Data Fields sheet. Procore's native budget "
                "import accepts XLSX, at most 500 rows. CSV and this workbook are staging files, not a replacement for that template.")
    return {"profile": profile, "title": title, "columns": columns, "account_map": {}, "cost_type_map": {},
            "warning": WARNING, "note": note, "source": SOURCES.get(profile), "verified_on": VERIFIED_ON}


def validate(profile, value):
    if not isinstance(value, dict):
        raise HTTPException(422, "preset must be an object")
    preset = defaults(profile)
    columns = value.get("columns", preset["columns"])
    if not isinstance(columns, list) or not 1 <= len(columns) <= 64:
        raise HTTPException(422, "preset requires 1–64 columns")
    clean, seen = [], set()
    for col in columns:
        if not isinstance(col, dict) or not isinstance(col.get("header"), str) or not col["header"].strip() or len(col["header"]) > 160:
            raise HTTPException(422, "each column needs a header of at most 160 characters")
        header = col["header"]
        if header in seen:
            raise HTTPException(422, "column headers must be unique")
        seen.add(header)
        if "field" in col:
            if col["field"] not in FIELDS:
                raise HTTPException(422, "unknown budget field")
            clean.append({"header": header, "field": col["field"]})
        else:
            constant = col.get("constant")
            if constant is not None and not isinstance(constant, (str, int, float, bool)):
                raise HTTPException(422, "constants must be scalar values")
            if isinstance(constant, str) and len(constant) > 500:
                raise HTTPException(422, "constant is too long")
            if isinstance(constant, (int, float)) and not isinstance(constant, bool):
                try:
                    decimal(constant)
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from exc
            clean.append({"header": header, "constant": constant})
    preset["columns"] = clean
    for field in ("account_map", "cost_type_map"):
        mapping = value.get(field, {})
        if not isinstance(mapping, dict) or len(mapping) > 20_000 or any(not isinstance(k, str) or not isinstance(v, str) or len(k) > 160 or len(v) > 160 for k, v in mapping.items()):
            raise HTTPException(422, "account and cost-type mappings must be bounded text dictionaries")
        preset[field] = dict(mapping)
    return preset


def get_preset(profile):
    default = defaults(profile)
    with _LOCK:
        path = company_library.root() / "accounting_presets.json"
        if not path.exists():
            return default
        return validate(profile, json.loads(path.read_text()).get(profile, default))


def save_preset(profile, value):
    preset = validate(profile, value)
    with _LOCK:
        path = company_library.root() / "accounting_presets.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        data = json.loads(path.read_text()) if path.exists() else {}
        data[profile] = preset
        fd, name = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(fd, "w") as out:
                json.dump(data, out, ensure_ascii=False, allow_nan=False, indent=2)
            os.replace(name, path)
        finally:
            if os.path.exists(name):
                os.unlink(name)
    return copy.deepcopy(preset)


def _build(model, priced, record, settings, orders):
    frozen = priced.get("freeze") or {}
    if frozen and not frozen.get("verified"):
        raise HTTPException(409, "Bid freeze seal does not match")
    approved = [order for order in orders if order["status"] == "approved"]
    # A repriced bid (#N+1) re-freezes the estimate, which already carries the
    # takeoff the earlier orders charged for. Like change_orders.create, only orders
    # written against the current freeze add to its budget; earlier ones are named.
    superseded = [co for co in approved if frozen.get("number") is not None and co.get("bid_number") != frozen["number"]]
    approved = [co for co in approved if co not in superseded]
    if any(co.get("verified") is not True for co in approved):
        raise HTTPException(409, "An approved change-order seal does not match")
    currency = priced.get("currency") or "USD"
    if any(co["currency"] != currency for co in approved):
        raise HTTPException(409, "Change-order currency differs from the saved bid")
    ctx = proposal_export.build_context(model, record, settings, priced)
    sells = {l["id"]: l for l in ctx["labor_lines"] + ctx["material_lines"]}
    if any(ctx.get("unitemized", {}).values()):
        # Untagged scope is priced but not itemized on the proposal; its sell still
        # belongs to its own cost code, not to the shared residual.
        if priced["totals"].get("pricing_engine") == "stack" or proposal_export.per_line(priced["totals"]):
            every = proposal_export.component_sell_lines(priced)
        else:
            lines = priced["lines"]
            every = (proposal_export._scaled([l for l in lines if l.get("role") == "labor"], priced["totals"]["labor_cost"], priced["totals"]["labor_bid"])
                     + proposal_export._scaled([l for l in lines if l.get("role") != "labor"], priced["totals"]["material_cost"], priced["totals"]["hard_material_bid"]))
        sells = {**{l["id"]: l for l in every}, **sells}
    buckets = {}
    def bucket(code, category, description=None):
        key = (code or "Unassigned", category or "other")
        if key not in buckets:
            buckets[key] = {"project_id": model.project_id, "cost_code": key[0], "category": key[1],
                            "description": description or key[1].title(), "currency": currency,
                            **dict.fromkeys(("base_cost", "approved_co_cost", "base_bid", "approved_co_bid", "labor_hours"), ZERO)}
        elif description and description not in buckets[key]["description"]:
            buckets[key]["description"] += " + " + description
        return buckets[key]
    for line in priced["lines"]:
        if line.get("by_owner"):
            continue
        row = bucket(line.get("cost_code"), line.get("cost_category") or ("labor" if line["role"] == "labor" else "material"))
        row["base_cost"] += decimal(line.get("extended") or 0)
        row["base_bid"] += decimal(sells.get(line["id"], {}).get("extended") or 0)
        row["labor_hours"] += decimal(line.get("hours") or 0)
    totals = priced["totals"]
    # Generated travel and shared markup/tax/rounding remain visible, never averaged into a unit rate.
    for field, target in (("base_cost", totals["cost"]), ("base_bid", totals["bid_total"])):
        residual = decimal(target) - sum((r[field] for r in buckets.values()), ZERO)
        if residual:
            bucket("Unassigned", "other", "Shared charges and rounding")[field] += residual
    for order in approved:
        direct = ZERO
        for line in order["lines"]:
            amount = decimal(line.get("extended") or 0)
            direct += amount
            row = bucket(line.get("cost_code"), line["category"])
            row["approved_co_cost"] += amount
            row["approved_co_bid"] += amount
        shared = bucket("Unassigned", "other", "Shared charges and rounding")
        shared["approved_co_cost"] += decimal(order["totals"].get("cost", direct)) - direct
        shared["approved_co_bid"] += decimal(order["totals"]["total"]) - direct
    rows = []
    for row in buckets.values():
        row["cost_budget"] = row["base_cost"] + row["approved_co_cost"]
        row["bid_budget"] = row["base_bid"] + row["approved_co_bid"]
        # hours to 4 places (the estimate's), never a float product's tail ("140.0789200000000023")
        row["labor_hours"] = round(row["labor_hours"], 4).normalize() if row["labor_hours"] else ZERO
        rows.append({k: text(v) if isinstance(v, type(ZERO)) and k != "labor_hours" else format(v, "f") if isinstance(v, type(ZERO)) else v for k, v in row.items()})
    return {"rows": rows, "currency": currency, "freeze": frozen,
            "base_bid": text(totals["bid_total"]), "approved_co_bid": text(sum((decimal(co["totals"]["total"]) for co in approved), ZERO)),
            "bid_budget": text(decimal(totals["bid_total"]) + sum((decimal(co["totals"]["total"]) for co in approved), ZERO)),
            "approved_orders": [co["id"] for co in approved],
            "superseded_orders": [co["id"] for co in superseded],
            "warnings": [WARNING, *([] if frozen else ["Live working estimate — no submitted freeze"]),
                         *(["Placeholder, unpriced or quantity-less amounts exist — verify costs before importing."] if priced.get("stub_lines") or totals.get("unpriced") or any(l.get("needs_qty") for l in priced["lines"]) else []),
                         *(["Quantity formulas use saved fallback values — review before importing."]
                           if any(l.get("formula_issue") for l in priced["lines"]) else []),
                         *([f"Approved change orders from an earlier bid are not added to bid #{frozen.get('number')}'s budget: "
                            + ", ".join(f"{co['id']} (bid #{co.get('bid_number')})" for co in superseded)
                            + " — the repriced bid already carries their takeoff. Confirm nothing is missing."]
                           if superseded else [])]}


def build(model, priced, record, settings, orders):
    try:
        return _build(model, priced, record, settings, orders)
    except (ValueError, ArithmeticError) as exc:
        raise HTTPException(422, f"Accounting amounts exceed the supported bounds: {exc}") from exc


def mapped_rows(data, preset):
    numeric = {"base_cost", "approved_co_cost", "cost_budget", "base_bid", "approved_co_bid", "bid_budget", "labor_hours"}
    values = []
    for source in data["rows"]:
        row = {**source, "account": preset["account_map"].get(source["cost_code"] + "|" + source["category"],
                  preset["account_map"].get(source["cost_code"], source["cost_code"])),
               "cost_type": preset["cost_type_map"].get(source["category"], source["category"])}
        values.append([decimal(row[col["field"]]) if col.get("field") in numeric else row.get(col["field"], "") if "field" in col else col.get("constant") for col in preset["columns"]])
    # Vendor imports require one row per account/dimension or code/type combination.
    if preset["profile"] != "generic":
        groups = {}
        indices = [i for i, col in enumerate(preset["columns"]) if col.get("field") in numeric]
        descriptions = [i for i, col in enumerate(preset["columns"]) if preset["profile"] == "procore" and col.get("field") == "description"]
        for row in values:
            key = tuple(None if i in indices or i in descriptions else v for i, v in enumerate(row))
            if key not in groups:
                groups[key] = list(row)
            else:
                for i in indices:
                    groups[key][i] += row[i]
                for i in descriptions:
                    if row[i] not in groups[key][i].split(" + "):
                        groups[key][i] += " + " + row[i]
        values = list(groups.values())
    return [[col["header"] for col in preset["columns"]], *values]


def csv(data, preset):
    return csv_export.write(mapped_rows(data, preset))


def xlsx(data, preset):
    book = Workbook()
    book.remove(book.active)
    sheet(book, "Budget Line Items" if preset["profile"] == "procore" else "Budget", mapped_rows(data, preset))
    notes = [["Field", "Value"], ["Profile", preset["title"]], ["Warning", WARNING], ["Instructions", preset["note"]],
             ["Vendor documentation", preset["source"]], ["Headers checked", preset["verified_on"]],
             ["Currency", data["currency"]], ["Base bid", data["base_bid"]], ["Approved COs", data["approved_co_bid"]], ["Bid budget", data["bid_budget"]],
             ["Approved orders", ", ".join(data["approved_orders"])], ["Bid seal", data["freeze"].get("seal")],
             *[["Warning", warning] for warning in data["warnings"]]]
    sheet(book, "Read me", notes)
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()
