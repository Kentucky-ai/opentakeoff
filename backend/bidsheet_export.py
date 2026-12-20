"""Fill the company's bid sheet from a project's estimate.

Every company's bid sheet is laid out differently, so the export does not assume a
layout: it reads a MAPPING (company_library.py) that says which worksheet to fill,
which cells take the header fields (company, project, client, bid date, estimator),
where the line-item table starts and which column takes each value (description,
qty, unit, material / labor / unit price, total), and whether the sheet's own formulas
compute the totals or the export should write them.

The fill is conservative on purpose — it is the company's workbook, not ours:
  * a copy of their file is filled; formatting, other tabs and formulas stay;
  * a mapped cell that already holds a FORMULA is never overwritten (their sheet
    computes it), and the report counts how many were kept;
  * values left in the line table from whatever job the template was copied from are
    cleared first (formulas in that table stay), so a past job never rides into a bid;
  * lines that do not fit the mapped table go to an "Overflow lines" tab, reported —
    rows are never inserted, because inserting rows shifts every formula below.

Until a company uploads its own sheet, the built-in standard sheet (generated here
with openpyxl, neutral layout, live formulas) is used through the same mapping path.

Dollars are joined at runtime by ``pricing.price_model`` — the same single source the
Estimate tab and the proposal read — so the three agree.
"""
from __future__ import annotations
from trade_labels import display_name

import io
import re
from datetime import date
from pathlib import Path

import openpyxl
from openpyxl.cell.cell import MergedCell
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.utils.cell import coordinate_from_string

import export_units
import schedule_counts
from markup import TYPED_QTY_PLACES, typed_places
from modules.estimator_guide.model import WorksheetModel
from modules.estimator_guide.engines import takeoff

SHEET = "Bid Sheet"              # the built-in sheet's worksheet name
OVERFLOW_SHEET = "Overflow lines"
ALT_SHEET = "Alternates"
LABOR_ROLES = {"labor"}

# ── the built-in standard sheet ───────────────────────────────────────────────
# Header cells, the line table (row 14 down) and a totals block whose formulas mirror
# pricing.price_model: SUMIF by Kind for labor and material cost, handling on material,
# gross margin on each line, summed per section (as the app prices it), tax on the material bid, overhead and
# contingency on direct cost, bond on everything before it, then round-up.
_B_HEADER = {"company_name": "A1", "company_address": "A2", "company_phone": "A3",
             "company_email": "A4", "project_name": "B6", "project_address": "B7",
             "client_name": "B8", "bid_date": "B9", "bid_due_date": "B10", "estimator": "B11"}
_B_START = 14
_B_COLS = {"description": "A", "tag": "B", "qty": "C", "unit": "D", "material": "E",
           "labor": "F", "unit_price": "G", "total": "H", "kind": "I", "note": "J"}

def builtin_mapping(n_rows: int = 12) -> dict:
    return {"sheet": SHEET, "header": dict(_B_HEADER),
            "lines": {"start_row": _B_START, "end_row": _B_START + max(1, n_rows) - 1,
                      "columns": dict(_B_COLS), "section_rows": True, "prices": "cost"},
            "totals": {"mode": "formulas", "cells": {}}}


def builtin_workbook(n_rows: int = 12, rates: dict | None = None, currency="USD", *, metric: bool = False,
                     qty_places: list | None = None):
    """The built-in bid sheet with an empty line table of ``n_rows`` rows. ``rates`` are
    the model's percentages (margins, tax, handling, overhead, contingency, bond, round_to)
    written as the sheet's inputs, so its formulas land on the priced total. ``qty_places``: per table row, the
    decimals of a quantity typed in the Estimate (build_rows ``qty_places``; None for every other row)."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    rates = rates or {}
    # The engine rounds each figure to the cent (rounding "per_line", "sheet_rows"); only the company's unrounded
    # "sheet" method carries full precision to the total. The sheet rounds where the engine does, so its BID TOTAL
    # is the proposal's (a 100.5 sf x $3.15 line is $316.58, not $316.575, and the two totals once differed by 2 cents).
    _round = str(rates.get("rounding") or "per_line") != "sheet"

    def R(expr):
        return f"ROUND({expr},2)" if _round else expr
    n_rows = max(1, int(n_rows))
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = SHEET
    ink, muted = "0D1526", "5C6B82"
    head_fill = PatternFill("solid", fgColor="EEF2F8")
    thin = Side(style="thin", color="D8E0EC")
    from display_format import excel_money
    money = excel_money(currency)
    pct = "0.0%"
    for col, w in zip("ABCDEFGHIJK", (46, 11, 11, 8, 14, 14, 14, 16, 10, 36, 14)):
        ws.column_dimensions[col].width = w
    ws["A1"].font = Font(bold=True, size=16, color=ink)
    for ref in ("A2", "A3", "A4"):
        ws[ref].font = Font(size=10, color=muted)
    ws["G1"] = "BID SHEET"
    ws["G1"].font = Font(bold=True, size=13, color=ink)
    labels = ("Project", "Project address", "Client / GC", "Bid date", "Bid due", "Estimator")
    for i, label in enumerate(labels):
        r = 6 + i
        ws.cell(row=r, column=1, value=label).font = Font(bold=True, size=9, color=muted)
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=5)
        ws.cell(row=r, column=2).font = Font(size=11, color=ink)
    hdr = ("Description", "Tag", "Qty", "Unit", "Material $/unit", "Labor $/unit", "Unit price", "Extended", "Kind", "Notes")
    # a sheet rounded where the engine rounds also prints each line's bid: the app marks up every line and rounds it
    # once (markup.line_sell_ops), and a section's bid is the sum of its lines. One division of the section's cost by
    # (1 - margin) put a 2% handling / 30% margin bid a cent off the app, the Estimate CSV and the Proposal (retest 2026-12)
    if _round:
        hdr += ("Line bid",)
    for c, label in enumerate(hdr, start=1):
        cell = ws.cell(row=_B_START - 1, column=c, value=label)
        cell.font = Font(bold=True, size=9, color=ink)
        cell.fill = head_fill
        cell.border = Border(bottom=Side(style="medium", color=ink))
        if c >= 3:
            cell.alignment = Alignment(horizontal="right" if c not in (4, 9, 10) else "left")
    end = _B_START + n_rows - 1
    t = end + 2       # the totals block: handling rate G{t+2}, labor margin G{t+4}, material margin G{t+5}

    def marked_up(x, g):
        """x ÷ (1 - margin g), as markup.with_margin: a margin whose markup is a round factor (33.33% → x 1.5)
        multiplies by it."""
        f = f"1/(1-{g})"
        return f"IF(ABS({f}-ROUND({f},2))<0.00001,{x}*ROUND({f},2),{x}/(1-{g}))"
    hand, lm, mm = f"G{t + 2}", f"G{t + 4}", f"G{t + 5}"
    for r in range(_B_START, end + 1):
        # a line's cost as the app figures it (markup.line_amount): the quantity to 2 decimals x the unit price as it is, rounded
        # ONCE to the cent, so the column adds up to the engine's cents (a bare C*G summed fractions of a cent). The company's
        # unrounded "sheet" method carries the bare product.
        # A metric sheet's quantity is the engine's 2-decimal imperial quantity converted (build_rows), so C*G is that
        # product already: rounding C again would move the cents.
        # A quantity typed in the Estimate is priced as typed, to 4 decimals (markup.typed_qty, owner E2), and prints with
        # the decimals typed, so the printed quantity × the unit price is the line's amount.
        typed = qty_places[r - _B_START] if qty_places and r - _B_START < len(qty_places) else None
        places = TYPED_QTY_PLACES if typed is not None else 2
        ext = R(f"ROUND(C{r},{places})*G{r}") if (_round and not metric) else R(f"C{r}*G{r}") if _round else f"C{r}*G{r}"
        ws.cell(row=r, column=8, value=f'=IF(AND(ISNUMBER(C{r}),ISNUMBER(G{r})),{ext},"")')
        if _round:
            # labor: its cost marked up; material: its cost with the handling, marked up; rounded once to the cent
            labor = f"IF({lm}<1,ROUND({marked_up(f'H{r}', lm)},2),0)"
            material = f"IF({mm}<1,ROUND({marked_up(f'H{r}*(1+{hand})', mm)},2),0)"
            ws.cell(row=r, column=11, value=f'=IF(ISNUMBER(H{r}),IF(I{r}="Labor",{labor},{material}),"")')
        for c in range(1, 12 if _round else 11):
            ws.cell(row=r, column=c).border = Border(bottom=thin)
        for c in (5, 6, 7, 8, 11):
            ws.cell(row=r, column=c).number_format = money
        # a typed quantity with the decimals typed (558.354, 13); every other one, and a metric conversion, to 2
        places_shown = typed if typed is not None else 2   # build_rows gives a metric conversion 2
        ws.cell(row=r, column=3).number_format = "#,##0" + ("." + "0" * places_shown if places_shown else "")
    rng = f"I{_B_START}:I{end}", f"H{_B_START}:H{end}"

    def pct_of(key):
        return float(rates.get(key) or 0.0) / 100.0

    if _round:
        # a section's bid is the sum of its lines' bids (no margin: its cost, with the handling rounded once)
        labor_bid = f'=IF(G{t + 4}<1,IF(G{t + 4}>0,SUMIF({rng[0]},"Labor",K{_B_START}:K{end}),H{t}),0)'
        material_bid = (f'=IF(G{t + 5}<1,IF(G{t + 5}>0,SUMIF({rng[0]},"Material",K{_B_START}:K{end}),'
                        f'H{t + 1}+H{t + 2}),0)')
    else:
        labor_bid = f"=IF(G{t + 4}<1,H{t}/(1-G{t + 4}),0)"
        material_bid = f"=IF(G{t + 5}<1,(H{t + 1}+H{t + 2})/(1-G{t + 5}),0)"
    rows = [
        # (label, rate value or None, amount formula, bold)
        ("Labor cost", None, f'=SUMIF({rng[0]},"Labor",{rng[1]})', False),                         # t
        ("Material cost", None, f'=SUMIF({rng[0]},"Material",{rng[1]})', False),                   # t+1
        ("Materials handling", pct_of("freight_rate_pct"), f"={R(f'H{t + 1}*G{t + 2}')}", False),          # t+2
        ("Direct cost", None, f"=H{t}+H{t + 1}+H{t + 2}", True),                                   # t+3
        ("Labor bid (margin)", pct_of("labor_margin_pct"), labor_bid, False),                     # t+4
        ("Material bid (margin)", pct_of("material_margin_pct"), material_bid, False),            # t+5
        ("Travel", None, float(rates.get("travel_cost") or 0.0), False),                           # t+6
        ("Sales tax (on materials)", pct_of("tax_rate_pct"), f"={R(f'H{t + 5}*G{t + 7}')}", False),        # t+7
        ("Overhead (on direct cost)", pct_of("overhead_pct"), f"={R(f'H{t + 3}*G{t + 8}')}", False),       # t+8
        ("Contingency (on direct cost)", pct_of("contingency_pct"), f"={R(f'H{t + 3}*G{t + 9}')}", False), # t+9
    ]
    # profit on the running total (markup.default_stack), printed when the bid has one: without it a bid with profit
    # printed rows that did not add up to its Subtotal (concrete trade check 2026-11-21: $1,429.59 folded in unseen)
    p = 1 if pct_of("profit_pct") else 0
    if p:
        rows.append(("Profit", pct_of("profit_pct"), f"={R(f'SUM(H{t + 4}:H{t + 9})*G{t + 10}')}", False))   # t+10
    rows += [
        ("Bond", pct_of("bond_pct"), f"={R(f'SUM(H{t + 4}:H{t + 9 + p})*G{t + 10 + p}')}", False),         # t+10(+p)
        ("Subtotal", None, f"=SUM(H{t + 4}:H{t + 10 + p})", True),                                 # t+11(+p)
        ("Round up to", float(rates.get("round_to") or 0.0), None, False),                         # t+12(+p)
        ("BID TOTAL", None, f"=IF(G{t + 12 + p}>0,CEILING(H{t + 11 + p},G{t + 12 + p}),H{t + 11 + p})", True),
    ]
    for i, (label, rate, amount, bold) in enumerate(rows):
        r = t + i
        lc = ws.cell(row=r, column=5, value=label)
        lc.font = Font(bold=bold, size=10, color=ink if bold else muted)
        if rate is not None:
            rc = ws.cell(row=r, column=7, value=rate)
            rc.number_format = '"$"#,##0' if label == "Round up to" else pct
            rc.fill = PatternFill("solid", fgColor="FFF8E1")
        if amount is not None:
            ac = ws.cell(row=r, column=8, value=amount)
            ac.number_format = money
            ac.font = Font(bold=bold, size=11 if label == "BID TOTAL" else 10, color=ink)
    grand = t + len(rows) - 1
    for c in range(5, 9):
        ws.cell(row=grand, column=c).border = Border(top=Side(style="medium", color=ink))
    ws["G6"] = "Bid total"
    ws["G6"].font = Font(bold=True, size=9, color=muted)
    ws["H6"] = f"=H{grand}"
    ws["H6"].number_format = money
    ws["H6"].font = Font(bold=True, size=14, color=ink)
    ws.freeze_panes = f"A{_B_START}"
    ws.sheet_view.showGridLines = False
    ws.cell(row=grand + 2, column=1,
            value="Yellow cells are inputs. Extended, totals and the bid total are formulas — edit a rate and the sheet recalculates.").font = Font(italic=True, size=8, color=muted)
    _print_setup(ws, title_rows=f"{_B_START - 1}:{_B_START - 1}", area=f"A1:{'K' if _round else 'J'}{grand + 2}")
    # the totals block starts on a page of its own when the table runs long, so "BID TOTAL" is never split from the
    # rows that add up to it; the title and the Bid total box (G6:H6) sit on page 1 together
    if n_rows > 24:
        from openpyxl.worksheet.pagebreak import Break
        ws.row_breaks.append(Break(id=t - 2))
    return wb


def _print_setup(ws, *, title_rows: str | None = None, area: str | None = None, landscape: bool = True) -> None:
    """One page wide, as many tall as it takes (the built-in sheet printed across 7 A4 pages: its ten columns split
    over pages), landscape, the column headings repeated on every page."""
    ws.page_setup.orientation = "landscape" if landscape else "portrait"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.page_margins.top = ws.page_margins.bottom = 0.5
    if title_rows:
        ws.print_title_rows = title_rows
    if area:
        ws.print_area = area


def builtin_workbook_bytes(n_rows: int = 12) -> bytes:
    buf = io.BytesIO()
    builtin_workbook(n_rows).save(buf)
    return buf.getvalue()


# ── safe cell writes ──────────────────────────────────────────────────────────

def _xml_clean(value):
    """Drop characters an .xlsx cannot hold (a bell, NUL or form feed left by PDF text
    extraction) from every string in a nested dict/list. openpyxl raises the moment such a
    string is assigned to a cell, which made the whole bid sheet a 500."""
    import csv_export
    if isinstance(value, str):
        return csv_export.xml_safe(value)
    if isinstance(value, dict):
        return {k: _xml_clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_xml_clean(v) for v in value]
    return value


def _has_illegal(value) -> bool:
    import csv_export
    if isinstance(value, str):
        return bool(csv_export.XML_ILLEGAL.search(value))
    if isinstance(value, dict):
        return any(_has_illegal(k) or _has_illegal(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_illegal(v) for v in value)
    return False


def _xml_clean_inputs(model, priced, record, settings):
    """The bid sheet's text inputs with illegal XML characters dropped. Untouched (the same
    objects) when nothing needs cleaning, so a normal bid sheet is built exactly as before."""
    dumped = model.model_dump(mode="python", by_alias=True)
    if not any(_has_illegal(v) for v in (dumped, priced, record, settings)):
        return model, priced, record, settings
    clean = type(model).model_validate(_xml_clean(dumped))
    return clean, _xml_clean(priced), _xml_clean(record), _xml_clean(settings)


def _is_formula(v) -> bool:
    return isinstance(v, str) and v.startswith("=")


def _anchor(ws, ref: str):
    """The cell a write to ``ref`` should land in — the top-left of a merged range when
    ``ref`` sits inside one (a merged header cell is written where Excel shows it)."""
    cell = ws[ref]
    if isinstance(cell, MergedCell):
        for rng in ws.merged_cells.ranges:
            if ref in rng:
                return ws.cell(row=rng.min_row, column=rng.min_col)
    return cell


def _put(cell, value) -> bool:
    """Write ``value`` unless the cell holds a formula. A text value is ALWAYS stored as
    text: a project or line name that starts with "=" must never become a formula in
    the company's workbook. Returns False when a formula was kept."""
    if _is_formula(cell.value):
        return False
    cell.value = value
    if isinstance(value, str) and cell.data_type == "f":
        cell.data_type = "s"
    return True


# ── lines + grouping ──────────────────────────────────────────────────────────

def _lines(model: WorksheetModel):
    """Estimate lines from a fresh takeoff run — used by the per-floor breakdown."""
    done = takeoff.run_takeoff(model)
    return list(getattr(done, "estimate_lines", None) or [])


def _scaled(lines: list[dict], cost_total: float, bid_total: float) -> list[dict]:
    import proposal_export
    return proposal_export._scaled(lines, cost_total, bid_total)


def build_rows(model: WorksheetModel, priced: dict, template: dict | None, prices: str = "cost",
               units: str = "imperial", packages: list | None = None) -> list[dict]:
    """The line table, grouped by the estimate template's sections.

    A section claims lines by ROLE (finish, base, labor, …; "addon" = the typed add-ons).
    An add-on created from a template default line goes to that line's section. Lines no
    section claims land in "Other" at the foot, so nothing is silently dropped. With
    ``prices="sell"`` unit prices and totals are scaled to sell exactly as the proposal
    prints them; the default is cost, which is what an internal bid sheet carries.

    An add-on filed under a trade's work package (``packages``: the project's) prints in a section of that trade, by the
    trade the Estimate CSV's Trade column names (takeoff_export._package_trade): "Base" and "Hardware set" added under
    Flooring printed under "General conditions" while the CSV said Flooring (coordinator check 2026-12-16). Only the
    project's own costs (no work package, or General) are the add-on section's."""
    import company_library
    template = template or company_library.builtin_template("estimate")
    sections = [s for s in (template.get("sections") or []) if s.get("name")] or \
        [dict(s) for s in company_library.DEFAULT_SECTIONS]
    item_section = {it["name"].strip().lower(): it.get("section") for it in (template.get("items") or [])}
    names = list(dict.fromkeys(s["name"] for s in sections))
    lines = list(priced.get("lines") or [])
    if template.get('id') == company_library.BUILTIN and any(
            line.get('trade') not in (None, '', 'flooring') for line in lines):
        sections = [{**section, 'name': company_library.NEUTRAL_SECTION_NAMES.get(section['name'], section['name'])}
                    for section in sections]
        names = list(dict.fromkeys(section['name'] for section in sections))
    if prices == "sell":
        t = priced["totals"]
        import proposal_export
        if t.get('pricing_engine') == 'stack' or proposal_export.per_line(t):
            from proposal_export import component_sell_lines
            scaled = {line['id']: line for line in component_sell_lines(priced)}
        else:
            lab = [l for l in lines if l.get("role") in LABOR_ROLES]
            mat = [l for l in lines if l.get("role") not in LABOR_ROLES]
            scaled = {l["id"]: l for l in _scaled(lab, t["labor_cost"], t["labor_bid"])
                      + _scaled(mat, t["material_cost"], t["hard_material_bid"])}
        lines = [scaled.get(l["id"], l) for l in lines]
    groups: dict[str, list] = {n: [] for n in names}
    groups.setdefault("Other", [])
    from takeoff_export import _package_trade
    record = {"work_packages": list(packages or [])}
    trade_sections: list[str] = []      # add-on sections of a trade, printed just before the add-on section
    for ln in lines:
        role = "addon" if ln.get("addon") else (ln.get("role") or "")
        target = None
        if ln.get("addon"):
            want = item_section.get((ln.get("item") or "").strip().lower())
            if want in groups:
                target = want
            trade = _package_trade(record, ln.get("work_package_id"))
            if trade and not ln.get("trade"):
                ln = {**ln, "trade": trade}
            if target is None and trade and trade.strip().lower() != "general":
                target = display_name(trade)
                if target not in groups:
                    groups[target] = []
                    trade_sections.append(target)
        if target is None:
            target = next((s["name"] for s in sections if role in (s.get("roles") or [])), "Other")
        groups[target].append(ln)
    addon_at = next((i for i, n in enumerate(names) if any("addon" in (s.get("roles") or []) for s in sections if s["name"] == n)), len(names))
    order = names[:addon_at] + trade_sections + names[addon_at:]
    rows = []
    for name in order + ([] if "Other" in names else ["Other"]):
        if not groups[name]:
            continue
        rows.append({"section_header": True, "description": name, "section": name})
        for ln in groups[name]:
            price = ln.get("unit_price")
            # the line's Description on the proposal first, as the proposal and the estimate name it (one name per line)
            item = _line_name(ln).strip()
            if ln.get("needs_qty"):
                item += "  [needs qty]"
            elif ln.get("responsibility_pending"):
                item += "  [resolve responsibility]"
            elif ln.get("by_others"):
                item += "  [by others]"
            elif ln.get("by_owner"):
                item += "  [by owner]"
            elif price is None and (ln.get("qty") or 0) > 0:
                item += "  [set price]"
            labor = (ln.get("role") or "") in LABOR_ROLES
            unit = ln.get("unit") or ""
            qty = None if ln.get("needs_qty") else ln.get("qty")
            f = export_units.factor(unit) if units == "metric" else None
            typed = bool(ln.get("qty_typed")) and isinstance(qty, (int, float))
            if f:
                # a metric project's line in m² / m / m³: the quantity the engine extended (to 2 decimals; a typed one to
                # 4) times the factor, the unit price the other way, so the line's extension is the same cents
                # (builtin_workbook)
                qty = round(float(qty), TYPED_QTY_PLACES if typed else 2) * f if isinstance(qty, (int, float)) else qty
                price = price / f if isinstance(price, (int, float)) else price
                unit = export_units.unit_label(unit, "metric")
            rows.append({
                "description": item, "tag": ln.get("finish_tag") or "", "section": name,
                "scope_item_ref": ln.get("scope_item_ref"), "trade": ln.get("trade", ""),
                "work_package_id": ln.get("work_package_id", ""),
                "kind": "Labor" if labor else "Material",
                "qty": qty,
                # a quantity typed in the Estimate: its decimals as typed (markup.typed_places), for builtin_workbook
                **({"qty_places": typed_places(qty) if not f else 2} if typed else {}),
                "unit": unit,
                "material": None if labor else price, "labor": price if labor else None,
                "unit_price": price, "total": ln.get("extended"),
                "note": "; ".join(x for x in ((ln.get("note") or "").strip(), schedule_counts.QTY_FROM_NOTE.get(ln.get("qty_from") or "", "")) if x) or None,
            })
    return rows


# ── the fill ──────────────────────────────────────────────────────────────────

_TOTAL_LABEL = re.compile(r"^\s*(sub\s*-?\s*total|total|grand total|bid total|sales tax|tax|markup|overhead|profit|bond|contingency)\b", re.I)


def _line_area_end(ws, mapping: dict, need: int) -> int:
    """The last row of the line table. An explicit end row wins (the editor pre-fills
    one); otherwise the table runs down to the row before the sheet's totals block —
    the first row whose mapped cells hold a range formula (=SUM(H12:H40)) or whose
    description reads like a totals label. A per-line formula (=C12*G12) is not a stop."""
    lines = mapping["lines"]
    start = int(lines["start_row"])
    if lines.get("end_row"):
        return int(lines["end_row"])
    cols = [column_index_from_string(c) for c in lines["columns"].values()]
    desc = column_index_from_string(lines["columns"]["description"])
    for r in range(start, max(ws.max_row, start) + 1):
        if any(_is_formula(ws.cell(row=r, column=c).value) and ":" in ws.cell(row=r, column=c).value for c in cols):
            return r - 1
        v = ws.cell(row=r, column=desc).value
        if isinstance(v, str) and _TOTAL_LABEL.match(v):
            return r - 1
    return max(ws.max_row, start + need - 1)


def fill_workbook(wb, mapping: dict, rows: list[dict], header: dict, totals: dict) -> dict:
    """Write ``header`` / ``rows`` / ``totals`` into ``wb`` per ``mapping``. Pure openpyxl;
    the caller loads and saves. Returns what happened."""
    from openpyxl.styles import Font
    ws = wb[mapping["sheet"]]
    kept = 0
    written_header = []
    for field, ref in (mapping.get("header") or {}).items():
        if field in header:
            if _put(_anchor(ws, ref), header[field]):
                written_header.append(field)
            else:
                kept += 1
    lines = mapping["lines"]
    start = int(lines["start_row"])
    cols = {k: column_index_from_string(v) for k, v in lines["columns"].items()}
    end = _line_area_end(ws, mapping, len(rows))
    # clear a previous job's VALUES from the table — formulas (per-line extensions) stay
    for r in range(start, end + 1):
        for c in cols.values():
            cell = ws.cell(row=r, column=c)
            if not isinstance(cell, MergedCell) and not _is_formula(cell.value) and cell.value is not None:
                cell.value = None
    if not lines.get("section_rows"):
        rows = [r for r in rows if not r.get("section_header")]
    capacity = end - start + 1
    fits, overflow = rows[:capacity], rows[capacity:]
    for i, row in enumerate(fits):
        r = start + i
        if row.get("section_header"):
            cell = ws.cell(row=r, column=cols["description"])
            if not isinstance(cell, MergedCell) and _put(cell, row["description"]):
                f = cell.font
                cell.font = Font(name=f.name, size=f.size, bold=True, color=f.color)
            continue
        for key, c in cols.items():
            if key not in row or row[key] is None:
                continue
            cell = ws.cell(row=r, column=c)
            if isinstance(cell, MergedCell):
                continue
            if not _put(cell, row[key]):
                kept += 1
    if overflow:
        ov = wb[OVERFLOW_SHEET] if OVERFLOW_SHEET in wb.sheetnames else wb.create_sheet(OVERFLOW_SHEET)
        ov.append([f"{len(overflow)} line(s) did not fit the mapped table on '{mapping['sheet']}' "
                   f"(rows {start}–{end}). Add rows to the template or extend the mapping."])
        ov.append(["Section", "Description", "Tag", "Qty", "Unit", "Unit price", "Total"])
        for row in overflow:
            vals = [row.get("section"), row.get("description"), row.get("tag"), row.get("qty"),
                    row.get("unit"), row.get("unit_price"), row.get("total")]
            ov.append([None] * len(vals))
            for c, v in enumerate(vals, start=1):
                _put(ov.cell(row=ov.max_row, column=c), v)
    written_totals = []
    t = mapping.get("totals") or {}
    if t.get("mode") == "cells":
        for field, ref in (t.get("cells") or {}).items():
            if field in totals:
                if _put(_anchor(ws, ref), totals[field]):
                    written_totals.append(field)
                else:
                    kept += 1
    return {"sheet": mapping["sheet"], "line_rows": [start, end], "lines_written": len(fits),
            "overflow": len(overflow), "kept_formulas": kept, "header": written_header,
            "totals": written_totals}


def _header_values(model: WorksheetModel, record: dict, settings: dict) -> dict:
    import tenant_text as _tt
    pm = getattr(model, "project_meta", None)
    return {
        "company_name": (settings.get("company_name") or "").strip() or _tt.COMPANY,
        "company_address": (settings.get("company_address") or "").strip(),
        "company_phone": (settings.get("company_phone") or "").strip(),
        "company_email": (settings.get("company_email") or "").strip(),
        "project_name": record.get("project_name") or record.get("name") or getattr(model, "project_name", "") or model.project_id,
        "project_address": (record.get("address") or "").strip(),
        "client_name": (record.get("gc") or "").strip(),
        "client_contact": (record.get("gc_attn") or "").strip(),
        "architect": (record.get("architect") or (getattr(pm, "architect", "") if pm else "") or "").strip(),
        "bid_date": date.today().isoformat(),
        "bid_due_date": (record.get("bid_due_date") or "").strip(),
        "estimator": (record.get("estimator") or "").strip() or (settings.get("company_contact") or "").strip(),
        "plan_date": (record.get("plan_date") or (getattr(pm, "plan_date", "") if pm else "") or "").strip(),
    }


def _line_name(line) -> str:
    import proposal_export
    return proposal_export.line_name(line)


def _totals_values(t: dict) -> dict:
    return {"labor_cost": t["labor_cost"], "material_cost": t["material_cost"],
            "direct_cost": round(t["labor_cost"] + t.get("hard_material_cost", t["material_cost"]), 2),
            "labor_bid": t["labor_bid"], "material_bid": t["hard_material_bid"],
            "travel": t.get("travel_cost", 0.0), "tax": t["tax"], "overhead": t.get("overhead", 0.0),
            "contingency": t.get("contingency", 0.0), "profit": t.get("profit", 0.0), "bond": t.get("bond", 0.0),
            "bid_total": t["bid_total"]}


def export(model: WorksheetModel, out_path: str, record: dict | None = None, *,
           bidsheet_id: str | None = None, estimate_template: dict | None = None,
           settings: dict | None = None, pricing: dict | None = None, units: str | None = None) -> dict:
    """Write the project's bid sheet to ``out_path`` from the chosen library bid sheet
    (None = the library default). Returns a summary of what was written. ``units``: "metric" writes quantities in
    m, m² and m³ (default: the project's, export_units.project_system)."""
    import company_library
    import bid_freeze
    from openpyxl.styles import Font
    record = record or {}
    model, priced, saved_settings = bid_freeze.context_for(model.project_id, model=model, pricing=pricing)
    if settings is None or priced.get("freeze"):
        settings = saved_settings
    model, priced, record, settings = _xml_clean_inputs(model, priced, record, settings)
    sheet_id = bidsheet_id or company_library.default_id("bidsheet")
    meta = company_library.get_bidsheet(sheet_id)
    feed = pricing
    mapping = company_library.get_mapping(sheet_id)
    units = units or export_units.project_system(model.project_id, model, settings)
    # the project's work packages: an add-on prints under its trade, as the Estimate CSV names it (build_rows)
    packages = record.get("work_packages")
    if packages is None:
        import store
        packages = (store.get_project(model.project_id) or {}).get("work_packages") or []
    rows = build_rows(model, priced, estimate_template, (mapping or {}).get("lines", {}).get("prices", "cost"), units,
                      packages=packages)
    if sheet_id == company_library.BUILTIN:
        t = priced["totals"]
        rates = {k: float(getattr(model, k, 0.0) or 0.0) for k in
                 ("labor_margin_pct", "material_margin_pct", "tax_rate_pct", "freight_rate_pct",
                  "overhead_pct", "contingency_pct", "profit_pct", "bond_pct", "round_to")}
        rates["travel_cost"] = t.get("travel_cost", 0.0)
        rates["rounding"] = t.get("rounding") or "per_line"
        wb = builtin_workbook(len(rows) or 1, rates, priced.get("currency") or "USD", metric=units == "metric",
                              qty_places=[r.get("qty_places") for r in rows])
        mapping = builtin_mapping(len(rows) or 1)
    else:
        if not company_library.mapping_ready(mapping):
            raise company_library.LibraryError(409, f"the bid sheet '{meta['name']}' isn't mapped yet — map it in the Library")
        wb = openpyxl.load_workbook(company_library.bidsheet_path(sheet_id), data_only=False,
                                    keep_vba=False, keep_links=False)
    theirs = set(wb.sheetnames)
    report = fill_workbook(wb, mapping, rows, _header_values(model, record, settings),
                           _totals_values(priced["totals"]))
    if priced["totals"].get("pricing_engine") == "stack":
        _write_stack_totals(wb, mapping, priced["totals"], builtin=sheet_id == company_library.BUILTIN)
    # An explicit project currency relabels monetary cells, including an uploaded
    # template's dollar formats. Numeric values, formulas and quoted units stay intact.
    if model.currency or (priced.get("currency") or "USD") != "USD":
        from display_format import excel_money
        for sheet in wb:
            for row in sheet:
                for cell in row:
                    if any(symbol in cell.number_format for symbol in ("$", "€", "£", "¥")):
                        cell.number_format = excel_money(priced.get("currency") or "USD")
    breakdown = _write_breakdown(wb, model, units)
    alternates = _write_alternates(wb, model, feed, priced=priced)
    missing = [line for line in priced["lines"] if line.get("extended") is None
               and not line.get("by_owner") and not line.get("by_others") and not line.get("needs_qty")]
    quantities = [line for line in priced["lines"] if line.get("needs_qty")
                  and not line.get("by_owner") and not line.get("by_others")
                  # Placeholder rows already have a warning here and a quantity
                  # flag in the line table; retain the established warning row.
                  and line.get("matched_by") != "stub"]
    placeholders = [line for line in priced["lines"] if line.get("matched_by") == "stub"]
    formula_issues = [line for line in priced["lines"] if line.get("formula_issue")]
    if placeholders or missing or quantities or formula_issues:
        target = (mapping or {}).get("sheet")
        main_sheet = wb[target] if target in wb.sheetnames else wb.worksheets[0]
        # Append outside the company's mapped cells: preserve formulas/layout.
        banner = main_sheet.cell(main_sheet.max_row + 2, 1,
                                 "PLACEHOLDER PRICES — verify before bidding" if placeholders
                                 else "INCOMPLETE ESTIMATE — review warnings before bidding")
        banner.font = Font(bold=True, color="9C0006")
        main_sheet.oddHeader.center.text = "PLACEHOLDER PRICES" if placeholders else "INCOMPLETE ESTIMATE"
        main_sheet.oddHeader.center.font = "Arial,Bold"
        if sheet_id == company_library.BUILTIN:
            main_sheet["G2"] = banner.value
            main_sheet["G2"].font = Font(bold=True, size=9, color="9C0006")
        warnings = wb.create_sheet(_safe_title(wb, "Warnings"))
        warnings.append(["Warning", "Item", "Condition", "Unit"])
        for label, affected in (("PLACEHOLDER PRICE", placeholders), ("UNPRICED", missing),
                                ("MISSING QUANTITY", quantities), ("FORMULA FALLBACK", formula_issues)):
            for line in affected:
                warnings.append([label, _line_name(line), line.get("finish_tag", ""), line.get("unit", "")])
        # Strings beginning with '=' must remain text in every Excel cell.
        for row in warnings:
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
        warnings.column_dimensions["A"].width = 24
        warnings.column_dimensions["B"].width = 60
    for sheet in wb.worksheets:
        if sheet.title not in theirs:        # the tabs this export added print one page wide too
            _print_setup(sheet, title_rows=None)
    import watermark
    watermark.stamp_xlsx(wb)       # stamped here: a reload after the cached values are written would drop them
    wb.calculation.fullCalcOnLoad = True
    cached = formula_values(wb[mapping["sheet"]]) if sheet_id == company_library.BUILTIN else {}
    wb.save(out_path)
    if cached:
        inject_cached_values(out_path, mapping["sheet"], cached)
    lines = [r for r in rows if not r.get("section_header")]
    empty = ("the estimate has no lines yet: send the takeoff to the estimate first" if not lines else
             "no line has a price yet: the bid total is $0" if not priced["totals"].get("bid_total") else "")
    return {"out": out_path, "bidsheet": {"id": meta["id"], "name": meta["name"]}, **report, "empty": empty,
            "sections": [r["description"] for r in rows if r.get("section_header")],
            "unpriced": len(missing),
            "needs_qty": sum(1 for r in lines if r["description"].endswith("[needs qty]")),
            "bid_total": priced["totals"]["bid_total"], "stub": bool(priced.get("stub_lines", priced.get("stub"))),
            "breakdown": breakdown, "alternates": alternates}


# ── the breakdown tabs (by floor, by room) ────────────────────────────────────
# Raw QUANTITIES only. Containers (pails, bags, rolls) round up per run, so a per-floor
# round does not sum to the job's: 21 + 20 + 11 gal is 6+5+3 = 14 pails by floor but 13
# for the job. Both are true; printing both as money would be two answers to one
# question, so rounding and dollars stay on the priced sheet.

def floor_slice(measure, buckets) -> None:
    """Replace a scope item's measure with one floor's slice of it (its buckets), in place. The Condition Report's By
    floor tab re-runs the engine on the same slice. A trade area's LF that is only its outline stays only its outline on
    the floor: the whole job's outline beside one floor's perimeter read as measured two ways, and a measured condition
    with no build-up printed a blank-unit "needs takeoff" row per floor beside its measured line (G-1, live check
    2026-12). A volume is sliced too, as the canvas buckets it, rather than the whole job's on every floor."""
    whole, outline = measure.perimeter_lf or 0, measure.outline_lf or 0
    measure.area_sf = round(sum(b.area_sf or 0.0 for b in buckets), 2)
    measure.perimeter_lf = round(sum(b.perimeter_lf or 0.0 for b in buckets), 2) or None
    measure.wall_sf = round(sum(b.wall_sf or 0.0 for b in buckets), 2) or None
    measure.count = round(sum(b.count or 0.0 for b in buckets), 2) or None
    measure.volume_cy = round(sum(b.volume_cy or 0.0 for b in buckets), 2) or None
    measure.outline_lf = measure.perimeter_lf if outline > 0 and abs(whole - outline) < 1e-6 else None


def _floor_lines(model: WorksheetModel, floor: str):
    """Estimate lines for ONE floor: every scope item's measure replaced by that floor's
    slice, then the engine re-run — seam factor, perimeter and coverage minimums are not
    linear in area, so prorating a whole-job line would invent quantities."""
    m = model.model_copy(deep=True)
    keep = []
    for si in m.scope_items:
        buckets = [b for b in (si.measure_by or []) if b.floor == floor]
        if not buckets:
            continue
        floor_slice(si.measure, buckets)
        keep.append(si)
    m.scope_items = keep
    return _lines(m) if keep else []


def floors_of(model: WorksheetModel) -> list[str]:
    """Every floor the takeoff was traced on, in reading order with Unassigned last."""
    seen = {b.floor for si in model.scope_items for b in (si.measure_by or []) if b.floor}
    named = sorted(x for x in seen if x != "Unassigned")
    return named + (["Unassigned"] if "Unassigned" in seen else [])


def by_floor_rows(model: WorksheetModel, units: str = "imperial") -> tuple[list[str], list[list]]:
    """(floors, rows): one row per line item, one column per floor, then `Floors ∑` and
    `Job` — the whole-job run, the number the priced sheet carries."""
    floors = floors_of(model)
    if not floors:
        return [], []
    from condition_report import _typed_qty
    agg: dict[tuple[str, str], dict] = {}

    def book(ln, where):
        # a quantity typed over the line in the Estimate (line_overrides) is the whole job's, as on the Condition Report's
        # By floor (b4950f57e): its floors stay blank and the Job is the typed figure, never the measure beside it
        # (live check on 87dbe7050: P-1 typed as 164.04 read 148.17 here)
        typed = _typed_qty(model, ln)
        if where is not None and typed is not None:
            return
        qty = typed if typed is not None else (None if ln.needs_qty else ln.qty)
        if qty is None:
            return
        name = getattr(ln, "parent_item", "") or ln.item
        cell = agg.setdefault((name, str(ln.unit or "")), {"qty": {}, "job": None, "typed": False})
        if where is None:
            # a typed Job keeps its typed decimals (owner E2, markup.typed_qty)
            cell["job"] = round((cell["job"] or 0.0) + float(qty), TYPED_QTY_PLACES if typed is not None else 2)
            cell["typed"] = cell["typed"] or typed is not None
        else:
            cell["qty"][where] = round(cell["qty"].get(where, 0.0) + float(qty), 2)

    for floor in floors:
        for ln in _floor_lines(model, floor):
            book(ln, floor)
    for ln in _lines(model.model_copy(deep=True)):
        book(ln, None)
    rows = []
    for (name, unit), cell in sorted(agg.items(), key=lambda kv: kv[0][0].lower()):
        qtys = [cell["qty"].get(f) for f in floors]
        job = cell["job"]
        if units == "metric" and export_units.factor(unit):
            conv = lambda v, u=unit: export_units.qty(v, u, "metric", 2)[0]
            qtys, job, unit = [conv(q) for q in qtys], conv(job), export_units.unit_label(unit, "metric")
        floors_sum = None if cell["typed"] and all(q is None for q in qtys) else round(sum(q for q in qtys if q is not None), 2)
        rows.append([name, unit, *qtys, floors_sum, job])
    return floors, rows


def by_room_rows(model: WorksheetModel, units: str = "imperial") -> list[list]:
    """The traced quantity per (floor, room, scope item) — measured numbers, not exploded
    materials: "how much of this finish is in 204 Break". Area is the floor area: a bucket's
    area_sf also carries the wall surface traced there (main's commit books a surface run into
    both area_sf and wall_sf), which is the Wall column's, never the Area column's too."""
    a, l = (export_units.M2_PER_SF, export_units.M_PER_FT) if units == "metric" else (1.0, 1.0)
    out = []
    detailed = any(si.trade or si.work_package_id for si in model.scope_items)
    for floor in floors_of(model):
        rows = []
        for si in model.scope_items:
            for b in (si.measure_by or []):
                if b.floor != floor:
                    continue
                floor_sf = max(0.0, float(b.area_sf or 0.0) - float(b.wall_sf or 0.0))
                rows.append([floor, b.room or "Unassigned", si.finish_tag,
                             round(floor_sf * a, 2), "m²" if units == "metric" else "sq ft",
                             round((b.perimeter_lf or 0.0) * l, 2) or None,
                             round((b.wall_sf or 0.0) * a, 2) or None,
                             (b.count or None)] + ([display_name(si.trade or "flooring"), si.work_package_id, si.id] if detailed else []))
        rows.sort(key=lambda r: (r[1] == "Unassigned", str(r[1]).lower(), str(r[2]).lower()))
        out.extend(rows)
    return out


def _safe_title(wb, name: str) -> str:
    title, i = name, 2
    while title in wb.sheetnames:
        title = f"{name} ({i})"
        i += 1
    return title


def _write_breakdown(wb, model: WorksheetModel, units: str = "imperial") -> dict:
    floors, rows = by_floor_rows(model, units)
    if not floors:
        return {"floors": [], "by_floor_rows": 0, "by_room_rows": 0}
    f = wb.create_sheet(_safe_title(wb, "By Floor"))
    f.append(["Line item", "Unit", *floors, "Floors ∑", "Job"])
    f.append(["'Job' is the whole-job quantity. A container line rounds up per floor, so "
              "'Floors ∑' can run above 'Job' — buy the Job number."])
    for r in rows:
        f.append([None] * len(r))
        for c, v in enumerate(r, start=1):
            _put(f.cell(row=f.max_row, column=c), v)
    f.column_dimensions["A"].width = 38
    rooms = by_room_rows(model, units)
    r_ws = wb.create_sheet(_safe_title(wb, "By Room"))
    m = units == "metric"
    r_ws.append(["Floor", "Room", "Condition", "Area (m²)" if m else "Area (sq ft)", "Unit", "Linear (m)" if m else "Linear (lf)",
                 "Wall (m²)" if m else "Wall (sq ft)", "Count"] + (["Trade", "Work package", "Scope reference"] if any(si.trade or si.work_package_id for si in model.scope_items) else []))
    for r in rooms:
        r_ws.append([None] * len(r))
        for c, v in enumerate(r, start=1):
            _put(r_ws.cell(row=r_ws.max_row, column=c), v)
    r_ws.column_dimensions["B"].width = 24
    r_ws.column_dimensions["C"].width = 26
    return {"floors": floors, "by_floor_rows": len(rows), "by_room_rows": len(rooms)}


# ── the Alternates tab ────────────────────────────────────────────────────────
# A GC bid alternate is priced SEPARATELY and never books into the base bid: its amount
# is the bid with it accepted minus the base, figured by the same ruler the proposal
# prints (alternates.price_alternates). No alternates → no tab.

def _write_alternates(wb, model: WorksheetModel, feed: dict | None = None, *, priced: dict | None = None) -> list[dict]:
    from modules.estimator_guide.alternates import has_alternates, price_alternates
    from openpyxl.styles import Alignment, Font, PatternFill
    if not has_alternates(model):
        return []
    import bid_freeze
    result = priced or bid_freeze.priced_for(model.project_id, model=model, pricing=feed)
    priced = result.get("alternates") or []
    if not priced:
        return []
    # bid_total already includes the round-up; the label below states the pre-rounding base.
    base_total = round(result["totals"]["bid_total"] - (result["totals"].get("rounding_adj") or 0), 2)
    a = wb.create_sheet(_safe_title(wb, ALT_SHEET))
    bold = Font(bold=True)
    head_fill = PatternFill("solid", fgColor="EEF2F8")
    from display_format import excel_money, money as money_text
    money = excel_money(result.get("currency") or "USD")
    a.append(["Bid alternates — priced separately. NOT included in the base bid total."])
    a["A1"].font = Font(bold=True, size=12)
    a.append([f"Each alternate = the bid with it accepted minus the base bid, at the same margins, "
              f"tax and markups. Base bid before rounding: {money_text(base_total, result.get('currency') or 'USD')}."])
    if result.get("stub_lines", result.get("stub")):
        a.append(["PLACEHOLDER pricing ($1.00 per unit) — these are NOT real alternate prices."])
    a.append([])
    a.append(["Alternate", "Description", "Add / Deduct", "Amount (sell)"])
    for c in a[a.max_row]:
        c.font, c.fill = bold, head_fill

    def _amount(alt):   # every line still unrated → no amount yet, never a $0 the GC could hold us to
        if alt["unpriced"] and not alt["total"]:
            return "[needs quantity]" if any(line.get("needs_qty") for line in alt["lines"]) else "[set rates]"
        return alt["total"]
    wrap = Alignment(wrap_text=True, vertical="top")

    def _row(vals):
        a.append([None] * len(vals))
        r = a.max_row
        for c, v in enumerate(vals, start=1):
            _put(a.cell(row=r, column=c), v)
        return r
    for alt in priced:
        r = _row([alt["label"], alt["description"], alt["sign"].upper(), _amount(alt)])
        a.cell(row=r, column=4).number_format = money
        a.cell(row=r, column=2).alignment = wrap
    for alt in priced:
        a.append([])
        r = _row([alt["label"], alt["description"], alt["sign"].upper(), _amount(alt)])
        for c in a[r]:
            c.font, c.fill = bold, head_fill
        a.cell(row=r, column=2).alignment = wrap
        a.cell(row=r, column=4).number_format = money
        a.append(["Section", "Condition", "Item", "Unit", "Base qty", "With alternate", "Δ Qty",
                  "Unit cost", "Δ Cost"])
        for c in a[a.max_row]:
            c.font = bold
        for ln in alt["lines"]:
            flag = "  [needs quantity]" if ln.get("needs_qty") else "  [set rate]" if ln["unpriced"] else ""
            r = _row([ln["section"].title(), ln["finish_tag"], ln["item"] + flag,
                      ln["unit"], ln["base_qty"], ln["alt_qty"], None if ln.get("needs_qty") else ln["delta_qty"],
                      ln["unit_price"], None if ln["unpriced"] else ln["delta_cost"]])
            a.cell(row=r, column=8).number_format = money
            a.cell(row=r, column=9).number_format = money
        d = alt["delta"]
        for label, key in (("Labor Δ cost", "labor_cost"), ("Material Δ cost (incl. handling)", "hard_material_cost"),
                           ("Labor Δ bid", "labor_bid"), ("Material Δ bid", "hard_material_bid"),
                           ("Sales tax Δ", "tax"), (f"{alt['label']} total (sell)", "bid_total")):
            r = _row(["", "", label, "", "", "", "", "", d[key]])
            a.cell(row=r, column=9).number_format = money
            if key == "bid_total":
                a.cell(row=r, column=3).font = bold
                a.cell(row=r, column=9).font = bold
        for note in alt["notes"]:
            _row(["", "", f"NOTE: {note}"])
    for col, w in (("A", 16), ("B", 52), ("C", 44), ("D", 16), ("E", 12), ("F", 14), ("G", 12), ("H", 12), ("I", 14)):
        a.column_dimensions[col].width = w
    return [{"id": x["id"], "label": x["label"], "total": x["total"], "lines": len(x["lines"])} for x in priced]


def _write_stack_totals(wb, mapping, totals, *, builtin):
    """A v2 export is a priced snapshot: old two-category formulas cannot reprice it."""
    import company_library
    sheet = wb[mapping["sheet"]]
    values = {**_totals_values(totals), "freight": totals["freight"],
              "direct_cost": round(totals["cost"] - totals["category_costs"]["travel"], 2)}
    if builtin:
        labels = {"Labor cost": "labor_cost", "Material cost": "material_cost", "Materials handling": "freight",
                  "Direct cost": "direct_cost", "Labor bid (margin)": "labor_bid", "Material bid (margin)": "material_bid",
                  "Travel": "travel", "Sales tax (on materials)": "tax", "Overhead (on direct cost)": "overhead",
                  "Contingency (on direct cost)": "contingency", "Profit": "profit", "Bond": "bond", "BID TOTAL": "bid_total"}
        for row in sheet:
            label = row[4].value if len(row) > 4 else None
            if label in labels:
                sheet.cell(row[0].row, 8, values[labels[label]])
            elif label == "Subtotal":
                sheet.cell(row[0].row, 8, totals["bid_total"] - totals.get("rounding_adj", 0))
        sheet["H6"] = totals["bid_total"]
        sheet.cell(sheet.max_row, 1, "Totals are a priced snapshot. See Pricing calculation for the complete markup order.")
    else:
        refs = mapping.get("totals", {}).get("cells", {})
        if not refs.get("bid_total"):
            raise company_library.LibraryError(409, "map a Bid total cell before exporting advanced markups")
        # Only explicitly mapped totals are replaced, never customer line formulas.
        for field, ref in refs.items():
            if field in values:
                sheet[ref] = values[field]
    detail = wb.create_sheet(_safe_title(wb, "Pricing calculation"))
    detail.append(["Step", "Basis", "Rate %", "Amount", "Running total"])
    for step in totals["markup_steps"]:
        detail.append([step["name"], step["base"], step.get("rate_pct"), step["amount"], step["total"]])
    detail.append(["BID TOTAL", None, None, None, totals["bid_total"]])
    detail.append(["Labor hours", totals.get("labor_hours", 0)])
    detail.append(["Crew days", totals.get("crew_days", 0)])
    for category, amount in totals.get("by_category", {}).items():
        detail.append([f"Direct cost: {category}", amount])
    for code, amount in totals.get("by_cost_code", {}).items():
        detail.append([f"Cost code: {code}", amount])
    for row in detail:
        for cell in row:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    detail.column_dimensions["A"].width = 45


# ── cached values for the built-in sheet's formulas ───────────────────────────
# openpyxl writes a formula with no cached result, so a viewer that does not recalculate (a mail preview, Quick Look,
# a phone) showed the built-in sheet's Extended column, totals and Bid total blank. Its formulas are a small fixed set
# (IF / AND / ISNUMBER / ROUND / SUM / SUMIF / CEILING and arithmetic), evaluated here the way Excel does and written
# into the file as each formula's cached value; Excel still recalculates on open (fullCalcOnLoad).

_REF = re.compile(r"\$?([A-Z]{1,3})\$?(\d+)")
_RANGE = re.compile(r"\$?([A-Z]{1,3})\$?(\d+):\$?([A-Z]{1,3})\$?(\d+)")
_FUNCS = ("IF", "AND", "ISNUMBER", "ROUND", "SUMIF", "SUM", "CEILING", "ABS")


class _Blank(float):
    """An empty cell: 0 in arithmetic, not a number to ISNUMBER, as in Excel."""


_BLANK = _Blank(0.0)


def _xl_round(x, n):
    from decimal import Decimal, ROUND_HALF_UP
    # Excel and LibreOffice round the value as it displays, to 15 significant digits: 48.3 x 0.75 is
    # 36.224999999999994 in binary and ROUND(...,2) is 36.23 there, as markup.line_amount figures it
    return float(Decimal(f"{float(x):.15g}").quantize(Decimal(1).scaleb(-int(n)), rounding=ROUND_HALF_UP))


def _num_of(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def formula_values(ws) -> dict:
    """{cell ref: value} for every formula on ``ws`` this evaluator can read; a formula it cannot is left out."""
    import math
    formulas = {c.coordinate: c.value[1:] for row in ws.iter_rows() for c in row
                if isinstance(c.value, str) and c.value.startswith("=") and c.data_type == "f"}
    memo: dict[str, object] = {}

    def val(ref):
        if ref in memo:
            return memo[ref]
        if ref in formulas:
            memo[ref] = _BLANK        # a cycle reads as blank
            try:
                memo[ref] = ev(formulas[ref])
            except Exception:
                memo.pop(ref, None)
                raise
            return memo[ref]
        v = ws[ref].value
        return _BLANK if v is None else v

    def rng(a, b):
        c1, r1 = coordinate_from_string(a)
        c2, r2 = coordinate_from_string(b)
        i1, i2 = column_index_from_string(c1), column_index_from_string(c2)
        return [val(f"{get_column_letter(c)}{r}") for r in range(r1, r2 + 1) for c in range(i1, i2 + 1)]

    env = {
        "IF": lambda c, a, b="": a() if c else b(),
        "AND": lambda *xs: all(xs),
        "ISNUMBER": lambda x: type(x) in (int, float),
        "ROUND": lambda x, n: _xl_round(_num_of(x), n),
        "SUM": lambda *xs: sum(_num_of(v) for x in xs for v in (x if isinstance(x, list) else [x])),
        "SUMIF": lambda crit, want, vals: sum(_num_of(v) for c, v in zip(crit, vals) if c == want),
        "ABS": lambda x: abs(_num_of(x)),
        "CEILING": lambda x, sig: math.ceil(_num_of(x) / sig - 1e-12) * sig if sig else 0.0,
        "_v": val,
        "_r": rng,
    }

    def ev(expr):
        if any(ch in expr for ch in ("!", "'", "&", "[")) or any(f not in _FUNCS for f in re.findall(r"([A-Z][A-Z0-9.]*)\(", expr)):
            raise ValueError("unsupported formula")
        py = _RANGE.sub(lambda m: f'_r("{m[1]}{m[2]}","{m[3]}{m[4]}")', expr)
        py = re.sub(r'(?<![A-Za-z_"])\$?([A-Z]{1,3})\$?(\d+)(?![\w"(])', lambda m: f'_v("{m[1]}{m[2]}")', py)
        py = py.replace("<>", "!=")
        py = re.sub(r"(?<![<>!=])=(?!=)", "==", py)
        # IF's branches are lazy (H/(1-G) with G = 1 must not be evaluated)
        py = _lazy_if(py)
        return eval(py, {"__builtins__": {}, **env})  # noqa: S307 - our own fixed formula set, no names but env's

    out = {}
    for ref in formulas:
        try:
            v = val(ref)
        except Exception:  # noqa: BLE001 - a formula this evaluator cannot read keeps no cached value
            memo.pop(ref, None)
            continue
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, float)):
            out[ref] = round(float(v), 10)
        elif isinstance(v, str):
            out[ref] = v
    return out


def _lazy_if(py: str) -> str:
    """IF(c, a, b) → IF(c, lambda: a, lambda: b), argument by argument (nested parentheses and strings respected)."""
    out, i = [], 0
    while True:
        j = py.find("IF(", i)
        while j > 0 and (py[j - 1].isalnum() or py[j - 1] == "_"):
            j = py.find("IF(", j + 1)
        if j < 0:
            out.append(py[i:])
            return "".join(out)
        out.append(py[i:j + 3])
        k, depth, args, start, quote = j + 3, 1, [], j + 3, False
        while k < len(py) and depth:
            ch = py[k]
            if ch == '"':
                quote = not quote
            elif not quote and ch == "(":
                depth += 1
            elif not quote and ch == ")":
                depth -= 1
                if not depth:
                    args.append(py[start:k])
            elif not quote and ch == "," and depth == 1:
                args.append(py[start:k])
                start = k + 1
            k += 1
        args = [_lazy_if(a) for a in args]
        out.append(",".join([args[0]] + [f"lambda: ({a})" for a in args[1:]]) + ")")
        i = k


def inject_cached_values(path, sheet_name: str, values: dict) -> int:
    """Write ``values`` as the cached results of those formula cells of ``sheet_name`` in the saved workbook at
    ``path``. Returns how many were written."""
    import zipfile
    from xml.sax.saxutils import escape
    if not values:
        return 0
    src = Path(path).read_bytes()
    zin = zipfile.ZipFile(io.BytesIO(src))
    book = zin.read("xl/workbook.xml").decode("utf-8")
    rels = zin.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    m = re.search(r'<sheet\b[^>]*\bname="' + re.escape(escape(sheet_name, {'"': "&quot;"})) + r'"[^>]*\br:id="([^"]+)"', book)
    if not m:
        return 0
    t = re.search(r'<Relationship\b[^>]*\bId="' + re.escape(m[1]) + r'"[^>]*\bTarget="([^"]+)"', rels) or \
        re.search(r'<Relationship\b[^>]*\bTarget="([^"]+)"[^>]*\bId="' + re.escape(m[1]) + r'"', rels)
    if not t:
        return 0
    target = t[1].lstrip("/")
    name = target if target.startswith("xl/") else "xl/" + target
    xml = zin.read(name).decode("utf-8")
    count = 0

    def put(cm):
        nonlocal count
        ref, attrs, formula = cm[1], cm[2], cm[3]
        if ref not in values:
            return cm[0]
        v = values[ref]
        attrs = re.sub(r'\s+t="[^"]*"', "", attrs)
        count += 1
        if isinstance(v, str):
            return f'<c r="{ref}"{attrs} t="str">{formula}<v>{escape(v)}</v></c>'
        text = repr(float(v))
        text = text[:-2] if text.endswith(".0") else text
        return f'<c r="{ref}"{attrs}>{formula}<v>{text}</v></c>'

    xml = re.sub(r'<c r="([A-Z]+\d+)"([^>]*)>(<f>.*?</f>)(?:<v\s*/>|<v>[^<]*</v>)?</c>', put, xml)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, xml.encode("utf-8") if item.filename == name else zin.read(item.filename))
    Path(path).write_bytes(buf.getvalue())
    return count
