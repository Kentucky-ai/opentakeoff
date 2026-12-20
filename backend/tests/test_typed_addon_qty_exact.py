"""An add-on's typed quantity follows E2 too (owner, after f322f16ae): priced on the figure typed, half up to 4 decimals,
and printed with its typed decimals in the Estimate, the proposal, the bid sheet and the Estimate CSV/XLSX.

558.354 SF typed on an added material line at $2.37 was priced on 558.35 ($1,323.29) and printed 558.35 everywhere but its
own cell. It is $1,323.30 now, beside 558.354. A quantity the add-on follows from the takeoff or a formula computes is
not typed and keeps its 2 decimals; a library line's waste-bought quantity is computed too (its labor sub-line is on
the typed net). The Condition Report leaves add-ons out, as before. Fictional data only."""
import csv
import io

import openpyxl
import pytest

import bidsheet_export
import markup
import pricing
import proposal_export as px
import settings
import takeoff_export
from modules.estimator_guide.model import EstimateAddon
from test_typed_qty_exact import FEED, _itemized_row, _model, _sheet_row


@pytest.fixture(autouse=True)
def _plain_company(monkeypatch):
    monkeypatch.setattr(settings, "get_settings", lambda: {})


def _with_addons(*addons, **rates):
    m = _model(typed=None, **rates)
    m.addons = list(addons)
    return m


def _addon(qty=558.354, **kw):
    return EstimateAddon(**{"id": "a1", "name": "Fictional walk-off mat", "qty": qty, "unit": "sf", "unit_cost": 2.37,
                            "section": "material", **kw})


def _part(priced, line_id):
    return next(ln for ln in priced["lines"] if ln["id"] == line_id)


def test_a_typed_addon_quantity_is_priced_as_typed():
    priced = pricing.price_model(_with_addons(_addon()), FEED)
    line = _part(priced, "ADD-a1")
    assert line["qty"] == 558.354 and line["qty_typed"] and line["extended"] == 1323.30
    assert priced["totals"]["bid_total"] == round(1323.30 + 500 * 2.37 + 150.58, 2)


def test_more_than_four_decimals_round_to_four():
    line = _part(pricing.price_model(_with_addons(_addon(qty=558.35449)), FEED), "ADD-a1")
    assert line["qty"] == 558.3545 and line["extended"] == markup.line_amount(558.3545, 2.37, 4)


def test_a_library_lines_waste_quantity_is_computed_and_its_labor_is_on_the_typed_net():
    a = _addon(qty=100.125, waste_pct=0.1, with_labor=True, labor_unit_cost=1.15)
    priced = pricing.price_model(_with_addons(a), FEED)
    item, labor = _part(priced, "ADD-a1"), _part(priced, "ADD-a1-labor")
    assert item["qty"] == 110.14 and not item.get("qty_typed") and item["base_qty"] == 100.125
    assert labor["qty"] == 100.125 and labor["qty_typed"] and labor["extended"] == 115.14   # 100.125 x 1.15 = 115.14375


def test_a_followed_or_formula_quantity_is_not_typed():
    m = _with_addons(_addon(qty=None, qty_from="cpt:area_sf"), _addon(qty=None, id="a2", qty_formula="2 * 0.4567"))
    priced = pricing.price_model(m, FEED)
    assert not _part(priced, "ADD-a1").get("qty_typed") and not _part(priced, "ADD-a2").get("qty_typed")


def test_the_proposal_prints_the_typed_addon_quantity():
    m = _with_addons(_addon())
    ctx = px.build_context(m, {"name": "Fictional clinic"}, {}, pricing.price_model(m, FEED))
    html = px.render_html({**ctx, "mode": "client"})
    assert _itemized_row(html, "Fictional walk-off mat")[1:] == ["558.354", "sf", "$1,323.30"]
    units = px.render_html({**ctx, "mode": "client", "record_layout": {"detail": "itemized_units"}})
    assert _itemized_row(units, "Fictional walk-off mat")[1:] == ["558.354", "sf", "$2.37", "$1,323.30"]
    schedule = html.split("blk-materials_table")[1].split("</table>")[0]
    assert "558.354 SF" in schedule, schedule


def test_the_proposal_prints_a_library_lines_typed_net_beside_its_waste():
    m = _with_addons(_addon(qty=100.125, waste_pct=0.1))
    ctx = px.build_context(m, {"name": "Fictional clinic"}, {}, pricing.price_model(m, FEED))
    html = px.render_html({**ctx, "mode": "client"})
    assert "100.125 sf measured + 10% waste" in html
    assert "100.125 SF" in html.split("blk-materials_table")[1].split("</table>")[0]


@pytest.mark.parametrize("rates", [{}, {"material_margin_pct": 30, "freight_rate_pct": 2, "tax_rate_pct": 8.25}])
def test_the_bid_sheet_prints_and_extends_the_typed_addon_quantity(tmp_path, rates):
    m = _with_addons(_addon(), **rates)
    priced = pricing.price_model(m, FEED)
    out = tmp_path / "bid.xlsx"
    bidsheet_export.export(m, str(out), pricing=FEED, units="imperial")
    ws = openpyxl.load_workbook(out)[bidsheet_export.SHEET]
    values = openpyxl.load_workbook(out, data_only=True)[bidsheet_export.SHEET]
    r = _sheet_row(ws, "Fictional walk-off mat")
    assert values.cell(r, 3).value == 558.354 and ws.cell(r, 3).number_format == "#,##0.000"
    assert "ROUND(C%d,4)" % r in ws.cell(r, 8).value and values.cell(r, 8).value == 1323.30
    computed = bidsheet_export.formula_values(ws)
    assert values["H6"].value == priced["totals"]["bid_total"] == round(computed["H6"], 2)


def test_the_estimate_csv_and_xlsx_print_the_typed_addon_quantity():
    m = _with_addons(_addon())
    priced = pricing.price_model(m, FEED)
    data = takeoff_export.build(m, priced, {}, {}, prices="cost", units="imperial")
    text = takeoff_export.estimate_csv(data)
    rows = list(csv.reader(io.StringIO(text.decode("utf-8-sig") if isinstance(text, bytes) else text)))
    line = dict(zip(rows[0], next(r for r in rows if "Fictional walk-off mat" in r)))
    assert float(line["Quantity"]) == 558.354 and float(line["Cost extended (USD)"]) == 1323.30
    assert round(558.354 * float(line["Unit cost (USD)"]), 2) == 1323.30
    total = next(r for r in rows if r and r[0] == "Direct cost total")
    assert round(float(next(c for c in total[1:] if c)), 2) == round(priced["totals"]["labor_cost"] + priced["totals"]["material_cost"], 2)
    book = openpyxl.load_workbook(io.BytesIO(takeoff_export.estimate_xlsx(data)))
    sheet = list(book["Estimate"].iter_rows(values_only=True))
    assert dict(zip(sheet[0], next(r for r in sheet if "Fictional walk-off mat" in r)))["Quantity"] == 558.354


def test_the_saved_addon_quantity_is_kept_to_four_decimals():
    from modules.estimator_guide import pipeline
    m = _with_addons()
    assert pipeline._dispatch_decision(m, {"target": "addon_add", "id": "a9", "fields": {
        "name": "Fictional mat", "qty": 12.345678, "unit": "sf", "unit_cost": 1, "section": "material"}})
    assert next(a for a in m.addons if a.id == "a9").qty == 12.3457


def test_an_alternates_typed_addon_prints_its_typed_change():
    m = _with_addons(_addon(alternate="ALT-1"))
    priced = pricing.price_model(m, FEED)
    alt = next(a for a in priced["alternates"] if a.get("lines"))
    line = next(ln for ln in alt["lines"] if ln["item"] == "Fictional walk-off mat")
    assert line["delta_qty"] == 558.354 and line["qty_typed"] and line["delta_cost"] == 1323.30
    rows = takeoff_export.estimate_rows(takeoff_export.build(m, priced, {}, {}, prices="cost", units="imperial"))
    assert next(r for r in rows if "Fictional walk-off mat" in r)[4] == 558.354
