"""A quantity typed over an Estimate line is priced and printed as typed, to at most 4 decimals (owner decision E2).

558.354 SF typed at $2.37/SF was priced on 558.35 ($1,323.29) while the Estimate cell read 558.354, and the proposal, the
bid sheet, the Estimate CSV/XLSX and the Condition Report printed 558.35: nothing multiplied to the amount a reader could
check. The line now amounts to 558.354 x $2.37 = $1,323.30 and every printer shows 558.354, so the printed quantity x
the printed unit price is the printed amount. A measured quantity keeps its two decimals. Fictional data only."""
import csv
import io
import re

import openpyxl
import pytest
from docx import Document

import bidsheet_export
import condition_report
import markup
import pricing
import proposal_docx
import proposal_export as px
import settings
import takeoff_export
from modules.estimator_guide.engines.takeoff import run_takeoff
from modules.estimator_guide.model import BuildupComponent, Measure, ScopeItem, WorksheetModel

FEED = {"source": "fictional hand prices", "stub": False, "currency": "USD", "flat": None, "items": {}, "by_role": {},
        "note": ""}


@pytest.fixture(autouse=True)
def _plain_company(monkeypatch):
    monkeypatch.setattr(settings, "get_settings", lambda: {})


def _model(typed=558.354, measured_sf=500.0, **rates):
    """A carpet line measured at `measured_sf` with `typed` typed over it, and a measured base line beside it."""
    m = WorksheetModel(project_id="fictional-typed-exact", **{"labor_margin_pct": 0, "material_margin_pct": 0,
                                                              "tax_rate_pct": 0, "freight_rate_pct": 0, **rates})
    m.scope_items = [
        ScopeItem(id="cpt", finish_tag="CPT-1", flooring_type="carpet_tile", work_package_id="flooring",
                  measure=Measure(area_sf=measured_sf),
                  buildup=[BuildupComponent(item="Carpet tile", role="finish", unit="sf", basis="area_sf")]),
        ScopeItem(id="rb", finish_tag="RB-1", flooring_type="carpet_tile", work_package_id="flooring",
                  measure=Measure(area_sf=0, perimeter_lf=120.456),
                  buildup=[BuildupComponent(item="Rubber base", role="base", unit="lf", basis="perimeter_lf")]),
    ]
    run_takeoff(m)
    m.finish_price_overrides = {"carpet tile": 2.37, "rubber base": 1.25}
    if typed is not None:
        carpet = next(ln for ln in m.estimate_lines if ln.item == "Carpet tile")
        m.line_overrides[pricing.line_key(carpet)] = {"qty": typed}
    return m


def _line(priced, item):
    return next(ln for ln in priced["lines"] if ln["item"] == item)


# ── the one rule ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_typed_places_are_the_decimals_typed_up_to_four():
    assert [markup.typed_places(v) for v in (13, 13.0, 558.3, 558.35, 558.354, 558.3541, 558.35449, 558.35451)] == \
        [0, 0, 1, 2, 3, 4, 4, 4]
    assert markup.typed_qty(558.35449) == 558.3545 and markup.typed_qty(558.354449) == 558.3544
    assert markup.line_amount(558.354, 2.37) == 1323.29             # a measured quantity: on its 2 decimals
    assert markup.line_amount(558.354, 2.37, markup.TYPED_QTY_PLACES) == 1323.30


# ── pricing ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_typed_quantity_is_priced_as_typed():
    priced = pricing.price_model(_model(), FEED)
    carpet = _line(priced, "Carpet tile")
    assert carpet["qty"] == 558.354 and carpet["qty_typed"] and carpet["qty_override"]
    assert carpet["extended"] == 1323.30, "558.354 x 2.37 = 1,323.29898, not 558.35 x 2.37 = 1,323.29"
    base = _line(priced, "Rubber base")
    assert not base.get("qty_typed") and base["extended"] == markup.line_amount(120.456, 1.25) == 150.58   # 120.46 x 1.25, not 120.456 x 1.25 = 150.57
    assert priced["totals"]["bid_total"] == round(1323.30 + 150.58, 2)


def test_more_than_four_decimals_round_to_four_for_price_and_print():
    priced = pricing.price_model(_model(typed=558.35449), FEED)
    carpet = _line(priced, "Carpet tile")
    assert carpet["qty"] == 558.3545 and carpet["extended"] == markup.line_amount(558.3545, 2.37, 4) == 1323.30
    html = px.render_html({**px.build_context(_model(typed=558.35449), {}, {}, priced), "mode": "client"})
    assert _itemized_row(html, "Carpet tile")[1] == "558.3545"


def test_the_typed_edit_is_saved_to_the_four_decimals_it_is_priced_at(tmp_path, monkeypatch):
    import json

    import config
    import store
    from fastapi.testclient import TestClient

    import main
    from modules.estimator_guide import pipeline
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "projects/fictional-typed-exact").mkdir(parents=True)
    (tmp_path / "projects/fictional-typed-exact/project.json").write_text(
        json.dumps({"id": "fictional-typed-exact", "name": "Fictional Annex"}))
    pipeline.save_model("fictional-typed-exact", _model(typed=None))
    client = TestClient(main.app)
    line = next(ln for ln in client.get("/api/projects/fictional-typed-exact/priced-estimate").json()["lines"]
                if ln["item"] == "Carpet tile")
    for typed, kept in ((558.354, 558.354), (558.354449, 558.3544)):
        r = client.post("/api/projects/fictional-typed-exact/edit",
                        json={"target": "line_override", "id": line["line_key"], "fields": {"qty": typed}})
        assert r.status_code == 200, r.text
        assert pipeline.load_model("fictional-typed-exact").line_overrides[line["line_key"]]["qty"] == kept
    again = next(ln for ln in client.get("/api/projects/fictional-typed-exact/priced-estimate").json()["lines"]
                 if ln["item"] == "Carpet tile")
    assert again["qty"] == 558.3544 and again["qty_typed"]


def test_a_typed_line_without_an_assignment_stays_out_of_the_bid():
    m = _model()
    m.scope_items[0].finish_tag = "UNASSIGNED FLOOR"
    for ln in m.estimate_lines:
        if ln.scope_item_ref == "cpt":
            ln.finish_tag = "UNASSIGNED FLOOR"
    carpet = next(ln for ln in m.estimate_lines if ln.item == "Carpet tile")
    m.line_overrides = {pricing.line_key(carpet): {"qty": 558.354}}
    priced = pricing.price_model(m, FEED)
    assert _line(priced, "Carpet tile")["extended"] is None
    assert priced["totals"]["bid_total"] == 150.58


def test_markups_and_tax_run_on_the_typed_amount():
    m = _model(material_margin_pct=25, tax_rate_pct=8.25)
    priced = pricing.price_model(m, FEED)
    carpet = _line(priced, "Carpet tile")
    assert carpet["extended"] == 1323.30
    assert carpet["sell"] == markup.line_sell_ops(1323.30, 1323.30, (), (25,)) / 100


# ── the proposal (HTML, PDF, DOCX) ───────────────────────────────────────────────────────────────────────────────────

def _itemized_row(html, item):
    table = html.split("blk-itemized_table")[1].split("</table>")[0]
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table):
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row)]
        if cells and cells[0].startswith(item):
            return cells
    raise AssertionError(f"{item} not in {table}")


def test_the_proposal_prints_the_typed_quantity_beside_its_amount(tmp_path):
    m = _model()
    ctx = px.build_context(m, {"name": "Fictional clinic"}, {}, pricing.price_model(m, FEED))
    html = px.render_html({**ctx, "mode": "client"})
    assert _itemized_row(html, "Carpet tile")[1:] == ["558.354", "sf", "$1,323.30"]
    assert _itemized_row(html, "Rubber base")[1:] == ["120.46", "lf", "$150.58"], "a measured quantity: 2 decimals"
    units = px.render_html({**ctx, "mode": "client", "record_layout": {"detail": "itemized_units"}})
    row = _itemized_row(units, "Carpet tile")
    assert row[1:] == ["558.354", "sf", "$2.37", "$1,323.30"], row
    assert round(558.354 * 2.37, 2) == 1323.30
    doc = Document(io.BytesIO(proposal_docx.build({**ctx, "mode": "client"})))
    cells = [[c.text.strip() for c in r.cells] for t in doc.tables for r in t.rows]
    assert any(r[0].startswith("Carpet tile") and "558.354" in r and "$1,323.30" in r for r in cells), cells
    from pdf_render import html_to_pdf
    (tmp_path / "p.html").write_text(html)
    if html_to_pdf(tmp_path / "p.html", tmp_path / "p.pdf"):
        import pypdf
        text = "\n".join(page.extract_text() for page in pypdf.PdfReader(str(tmp_path / "p.pdf")).pages)
        assert "558.354" in text and "$1,323.30" in text


def test_a_metric_proposal_prints_the_converted_quantity_to_the_hundredth():
    m = _model()
    m.units_system = "metric"
    ctx = px.build_context(m, {"name": "Fictional clinic"}, {}, pricing.price_model(m, FEED))
    row = _itemized_row(px.render_html({**ctx, "mode": "client"}), "Carpet tile")
    assert row[1] == "51.87" and row[-1] == "$1,323.30", row      # 558.354 sf = 51.8726 m², a conversion


# ── the bid sheet ────────────────────────────────────────────────────────────────────────────────────────────────────

def _bid_sheet(m, tmp_path, units="imperial"):
    out = tmp_path / "bid.xlsx"
    bidsheet_export.export(m, str(out), pricing=FEED, units=units)
    return (openpyxl.load_workbook(out)[bidsheet_export.SHEET],
            openpyxl.load_workbook(out, data_only=True)[bidsheet_export.SHEET])


def _sheet_row(ws, item):
    return next(r for r in range(bidsheet_export._B_START, ws.max_row + 1) if str(ws.cell(r, 1).value or "").startswith(item))


@pytest.mark.parametrize("rates", [{}, {"material_margin_pct": 30, "freight_rate_pct": 2, "tax_rate_pct": 8.25}])
def test_the_bid_sheet_prints_and_extends_the_typed_quantity(tmp_path, rates):
    m = _model(**rates)
    priced = pricing.price_model(m, FEED)
    ws, values = _bid_sheet(m, tmp_path)
    r = _sheet_row(ws, "Carpet tile")
    assert values.cell(r, 3).value == 558.354 and ws.cell(r, 3).number_format == "#,##0.000"
    assert "ROUND(C%d,4)" % r in ws.cell(r, 8).value
    assert values.cell(r, 8).value == 1323.30
    base = _sheet_row(ws, "Rubber base")
    assert ws.cell(base, 3).number_format == "#,##0.00" and "ROUND(C%d,2)" % base in ws.cell(base, 8).value
    assert values.cell(base, 8).value == 150.58
    # the sheet's formulas, recomputed the way Excel does, land on the app's figures to the cent
    computed = bidsheet_export.formula_values(ws)
    assert round(computed[f"H{r}"], 2) == 1323.30
    assert values["H6"].value == priced["totals"]["bid_total"] == round(computed["H6"], 2)


def test_a_typed_whole_quantity_prints_whole_on_the_bid_sheet(tmp_path):
    ws, values = _bid_sheet(_model(typed=13), tmp_path)
    r = _sheet_row(ws, "Carpet tile")
    assert values.cell(r, 3).value == 13 and ws.cell(r, 3).number_format == "#,##0" and values.cell(r, 8).value == 30.81


def test_a_metric_bid_sheet_extends_the_typed_quantity_to_the_apps_cent(tmp_path):
    m = _model()
    priced = pricing.price_model(m, FEED)
    ws, values = _bid_sheet(m, tmp_path, units="metric")
    r = _sheet_row(ws, "Carpet tile")
    assert ws.cell(r, 3).number_format == "#,##0.00"
    assert values.cell(r, 8).value == 1323.30 and values["H6"].value == priced["totals"]["bid_total"]


# ── the Estimate CSV / XLSX ──────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("prices", ["cost", "bid"])
def test_the_estimate_csv_and_xlsx_print_the_typed_quantity(prices):
    m = _model(material_margin_pct=30)
    priced = pricing.price_model(m, FEED)
    data = takeoff_export.build(m, priced, {}, {}, prices=prices, units="imperial")
    text = takeoff_export.estimate_csv(data)
    rows = list(csv.reader(io.StringIO(text.decode("utf-8-sig") if isinstance(text, bytes) else text)))
    head = rows[0]
    carpet = dict(zip(head, next(r for r in rows if "Carpet tile" in r)))
    unit_col = next(h for h in head if h.startswith(("Unit cost", "Sell unit price")))
    ext_col = next(h for h in head if h.startswith(("Cost extended", "Sell extended")))
    assert float(carpet["Quantity"]) == 558.354
    if prices == "cost":
        # the printed quantity x the printed unit cost is the printed amount (a sell price at 4 decimals may not divide
        # evenly, typed or measured: the proposal's "Rounding of unit prices" row)
        assert round(float(carpet["Quantity"]) * float(carpet[unit_col]), 2) == float(carpet[ext_col]) == 1323.30
    base = dict(zip(head, next(r for r in rows if "Rubber base" in r)))
    assert float(base["Quantity"]) == 120.46
    book = openpyxl.load_workbook(io.BytesIO(takeoff_export.estimate_xlsx(data)))
    sheet = list(book["Estimate"].iter_rows(values_only=True))
    line = dict(zip(sheet[0], next(r for r in sheet if "Carpet tile" in r)))
    assert line["Quantity"] == 558.354
    material = list(book["Materials"].iter_rows(values_only=True))
    assert dict(zip(material[0], next(r for r in material if "Carpet tile" in r)))["Order quantity"] == 558.354
    # the bid's total ties to the app's to the cent
    total = next(r for r in rows if r and r[0] in ("Bid total", "Direct cost total"))
    want = priced["totals"]["bid_total"] if prices == "bid" else priced["totals"]["labor_cost"] + priced["totals"]["material_cost"]
    assert round(float(next(c for c in total[1:] if c not in ("", None))), 2) == round(want, 2)


def test_a_metric_estimate_file_prints_the_converted_quantity_to_the_hundredth():
    m = _model()
    data = takeoff_export.build(m, pricing.price_model(m, FEED), {}, {}, prices="cost", units="metric")
    rows = takeoff_export.estimate_rows(data)
    line = dict(zip(rows[0], next(r for r in rows if "Carpet tile" in r)))
    assert line["Quantity"] == 51.87


# ── the Condition Report ─────────────────────────────────────────────────────────────────────────────────────────────

def test_the_condition_report_prints_the_typed_quantity(tmp_path):
    m = _model()
    line = next(r for r in condition_report.rows(m) if r["item"] == "Carpet tile")
    assert (line["base_qty"], line["order_qty"]) == (558.354, 558.354)
    buy = next(r for r in condition_report.buy_list(m) if r["item"] == "Carpet tile")
    assert (buy["actual_qty"], buy["order_qty"]) == (558.354, 558.354)
    out = tmp_path / "report.xlsx"
    condition_report.export(m, str(out), units="imperial")
    rows = list(openpyxl.load_workbook(out)["Lines"].iter_rows(values_only=True))
    head = next(r for r in rows if r and "Item" in r)
    sheet = dict(zip(head, next(r for r in rows if r and "Carpet tile" in r)))
    assert (sheet["Base qty"], sheet["Order qty"]) == (558.354, 558.354)
    measured = dict(zip(head, next(r for r in rows if r and "Rubber base" in r)))
    assert measured["Order qty"] == 120.46


def test_the_metric_condition_report_keeps_its_converted_hundredths(tmp_path):
    out = tmp_path / "report.xlsx"
    condition_report.export(_model(), str(out), units="metric")
    rows = list(openpyxl.load_workbook(out)["Lines"].iter_rows(values_only=True))
    head = next(r for r in rows if r and "Item" in r)
    sheet = dict(zip(head, next(r for r in rows if r and "Carpet tile" in r)))
    assert sheet["Order qty"] == 51.87 and sheet["Unit"] == "m²"
