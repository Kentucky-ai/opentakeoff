"""The built-in bid sheet's margins are applied line by line, as the app prices them (markup.line_sell_ops).

Retest 2026-12: a fictional LVT / base / door bid with 2% handling and 30% margins printed a BID TOTAL a cent off the
app, the Estimate CSV and the Proposal PDF: the sheet divided each section's cost by (1 - margin) once, the app marks
up every line and rounds it once, and a section is the sum of its lines."""
import openpyxl
import pytest

import bidsheet_export
import pricing
import settings
from modules.estimator_guide.model import EstimateLine, WorksheetModel

FEED = {"source": "fictional hand prices", "stub": False, "currency": "USD",
        "items": {"lvt plank": 2.34, "lvt labor": 4.09, "rubber base": 0.75, "base labor": 2.38,
                  "door unit": 84.4, "door labor": 47.1}}


@pytest.fixture(autouse=True)
def _plain_company(monkeypatch):
    monkeypatch.setattr(settings, "get_settings", lambda: {"mileage_rate": 1.25})


def _line(i, item, role, unit, qty, tag):
    return EstimateLine(id=i, scope_item_ref="s" + tag, finish_tag=tag, item=item, role=role, unit=unit, qty=qty)


def _model(**rates):
    return WorksheetModel(
        project_id="fictional-line-margins", labor_margin_pct=30, material_margin_pct=30, freight_rate_pct=2, **rates,
        scope_items=[{"id": "sLVT-1", "finish_tag": "LVT-1"}, {"id": "sBASE-1", "finish_tag": "BASE-1"},
                     {"id": "sDR-1", "finish_tag": "DR-1"}],
        estimate_lines=[_line("a", "LVT plank", "finish", "sf", 558.35, "LVT-1"),
                        _line("b", "LVT labor", "labor", "sf", 558.35, "LVT-1"),
                        _line("c", "Rubber base", "base", "lf", 48.3, "BASE-1"),
                        _line("d", "Base labor", "labor", "lf", 48.3, "BASE-1"),
                        _line("e", "Door unit", "finish", "ea", 3, "DR-1"),
                        _line("f", "Door labor", "labor", "ea", 3, "DR-1")])


def _sheet(m, tmp_path):
    out = tmp_path / "bid.xlsx"
    bidsheet_export.export(m, str(out), pricing=FEED)
    ws = openpyxl.load_workbook(out, data_only=True)[bidsheet_export.SHEET]
    return ws, {ws.cell(r, 5).value: ws.cell(r, 8).value for r in range(1, ws.max_row + 1)
                if isinstance(ws.cell(r, 5).value, str)}


@pytest.mark.parametrize("rates", [{}, {"tax_rate_pct": 8.25, "overhead_pct": 5}])
def test_bid_sheet_totals_are_the_apps_to_the_cent(tmp_path, rates):
    m = _model(**rates)
    t = pricing.price_model(m, FEED)["totals"]
    ws, rows = _sheet(m, tmp_path)
    assert rows["Labor bid (margin)"] == t["labor_bid"]
    assert rows["Material bid (margin)"] == t["hard_material_bid"]
    assert rows["Sales tax (on materials)"] == t["tax"]
    assert rows["Overhead (on direct cost)"] == t["overhead"]
    assert rows["BID TOTAL"] == t["bid_total"] and ws["H6"].value == t["bid_total"]


def test_each_lines_bid_on_the_sheet_is_the_apps_line_sell(tmp_path):
    m = _model()
    priced = pricing.price_model(m, FEED)
    ws, _ = _sheet(m, tmp_path)
    col = next(c for c in range(1, ws.max_column + 1) if ws.cell(bidsheet_export._B_START - 1, c).value == "Line bid")
    sheet = {ws.cell(r, 1).value: ws.cell(r, col).value for r in range(bidsheet_export._B_START, ws.max_row + 1)
             if isinstance(ws.cell(r, col).value, (int, float))}
    assert sheet == {line["item"]: line["sell"] for line in priced["lines"]}
