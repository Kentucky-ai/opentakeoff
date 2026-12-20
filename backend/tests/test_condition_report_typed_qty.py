"""The Condition Report carries the quantity the estimator typed over a takeoff line, as the Estimate does.

Retest 2026-12: an adhesive sold by the gallon on a 558.35 SF LVT condition, with no coverage yet, was typed as 13 gal in
the Estimate (line_overrides). The Estimate, Purchase orders and Takeoff data read 13 gal; the Condition Report's Lines
sheet printed the 558.35 SF measure beside "gal" with no order quantity, and its Buy list ordered 0 gal."""
import openpyxl
import pytest

import condition_report
import pricing
import settings
from modules.estimator_guide.engines.takeoff import run_takeoff
from modules.estimator_guide.model import BuildupComponent, Measure, ScopeItem, WorksheetModel

FEED = {"source": "fictional hand prices", "stub": False, "currency": "USD",
        "items": {"lvt plank": 3.1, "adhesive": 28.5, "lvt labor": 1.9}}


@pytest.fixture(autouse=True)
def _plain_company(monkeypatch):
    monkeypatch.setattr(settings, "get_settings", lambda: {})


def _model(coverage=None):
    m = WorksheetModel(project_id="fictional-typed-qty", scope_items=[ScopeItem(
        id="s1", finish_tag="LVT-1", measure=Measure(area_sf=558.35), buildup=[
            BuildupComponent(item="LVT plank", role="finish", unit="sf", basis="area_sf"),
            BuildupComponent(item="Adhesive", role="adhesive", unit="gal", basis="area_sf", coverage=coverage),
            BuildupComponent(item="LVT labor", role="labor", unit="sf", basis="area_sf")])])
    run_takeoff(m)
    adhesive = next(line for line in m.estimate_lines if line.item == "Adhesive")
    m.line_overrides[pricing.line_key(adhesive)] = {"qty": 13}      # typed in the Estimate grid
    return m


@pytest.mark.parametrize("coverage", [None, 150])
def test_condition_report_orders_the_typed_quantity(tmp_path, coverage):
    m = _model(coverage)
    estimate = next(line for line in pricing.price_model(m, FEED)["lines"] if line["item"] == "Adhesive")
    assert estimate["qty"] == 13
    line = next(r for r in condition_report.rows(m) if r["item"] == "Adhesive")
    assert (line["order_qty"], line["unit"]) == (13, "gal")
    buy = next(r for r in condition_report.buy_list(m) if r["item"] == "Adhesive")
    assert (buy["order_qty"], buy["unit"]) == (13, "gal")
    assert buy["waste_qty"] is not None and buy["waste_qty"] >= 0

    out = tmp_path / "report.xlsx"
    condition_report.export(m, str(out))
    book = openpyxl.load_workbook(out)

    def table(name):
        rows = list(book[name].iter_rows(values_only=True))
        head = next(i for i, r in enumerate(rows) if "Item" in r)
        return [dict(zip(rows[head], r)) for r in rows[head + 1:]]
    sheet_line = next(r for r in table("Lines") if r["Item"] == "Adhesive")
    assert (sheet_line["Order qty"], sheet_line["Unit"]) == (13, "gal")
    sheet_buy = next(r for r in table("Buy list") if r["Item"] == "Adhesive")
    assert (sheet_buy["Order qty"], sheet_buy["Unit"]) == (13, "gal")


def test_a_line_without_a_typed_quantity_keeps_the_takeoff_quantity():
    m = _model(150)
    m.line_overrides.clear()
    assert next(r for r in condition_report.rows(m) if r["item"] == "Adhesive")["order_qty"] == 4   # ceil(558.35 / 150)



def _floored(waste=0.0, typed=("Adhesive", "LVT plank")):
    from modules.estimator_guide.model import MeasureBucket
    m = WorksheetModel(project_id="fictional-typed-floors", scope_items=[ScopeItem(
        id="s1", finish_tag="LVT-1", measure=Measure(area_sf=8790.56),
        measure_by=[MeasureBucket(floor="Level 1", area_sf=5000.0), MeasureBucket(floor="Level 2", area_sf=3790.56)],
        buildup=[BuildupComponent(item="LVT plank", role="finish", unit="sf", basis="area_sf", waste_pct=waste),
                 BuildupComponent(item="Underlayment", role="membrane", unit="sf", basis="area_sf"),
                 BuildupComponent(item="Adhesive", role="adhesive", unit="gal", basis="area_sf", waste_pct=waste)])])
    run_takeoff(m)
    for line in m.estimate_lines:
        if line.item in typed:
            m.line_overrides[pricing.line_key(line)] = {"qty": 13}      # typed in the Estimate grid
    return m


@pytest.mark.parametrize("waste", [0.0, 0.1])
def test_a_typed_line_reads_on_one_basis_in_lines_and_by_floor(tmp_path, waste):
    """W11 Condition Report: a line typed as 13 over an 8,790.56 SF condition printed Base qty 8790.56 beside Order qty
    13 (Waste 0) on Lines, and 8790.56 on By floor beside a Job total of 13. A typed quantity is what is ordered, in its
    own unit: Base qty is that quantity, and the floors (a typed quantity is the whole job's) stay blank rather than
    carrying the takeoff's measure."""
    m = _floored(waste)
    for item, unit in (("Adhesive", "gal"), ("LVT plank", "sf")):
        line = next(r for r in condition_report.rows(m) if r["item"] == item)
        assert (line["base_qty"], line["order_qty"], line["unit"]) == (13, 13, unit), line
        assert line["waste_qty"] in (0, None) and line["coverage"] is None
    by_floor = condition_report._by_floor(m, condition_report._floors(m))
    for item in ("Adhesive", "LVT plank"):
        floor = next(r for r in by_floor if r["item"] == item)
        assert floor["job"] == 13
        assert all(v is None for v in floor["qty"].values()) and floor["floors_sum"] is None, floor
    under = next(r for r in by_floor if r["item"] == "Underlayment")
    assert under["qty"] == {"Level 1": 5000.0, "Level 2": 3790.56} and under["job"] == 8790.56, "an untyped line keeps its floors"

    out = tmp_path / "report.xlsx"
    condition_report.export(m, str(out))
    book = openpyxl.load_workbook(out)

    def row(sheet, item):
        rows = list(book[sheet].iter_rows(values_only=True))
        head = next(r for r in rows if r and "Item" in r)
        return dict(zip(head, next(r for r in rows if r and item in r)))
    assert (row("Lines", "LVT plank")["Base qty"], row("Lines", "LVT plank")["Order qty"]) == (13, 13)
    plank = row("By floor", "LVT plank")
    assert 8790.56 not in plank.values() and 5000 not in plank.values() and plank["Job"] == 13


def test_a_typed_line_converts_with_its_order_on_a_metric_report(tmp_path):
    m = _floored(typed=())
    flooring = next(line for line in m.estimate_lines if line.item == "LVT plank")
    m.line_overrides[pricing.line_key(flooring)] = {"qty": 100}       # typed 100 SF
    out = tmp_path / "report.xlsx"
    condition_report.export(m, str(out), units="metric")
    rows = list(openpyxl.load_workbook(out)["Lines"].iter_rows(values_only=True))
    head = next(r for r in rows if r and "Item" in r)
    sheet = dict(zip(head, next(r for r in rows if r and "LVT plank" in r)))
    assert sheet["Base qty"] == sheet["Order qty"] == 9.29 and sheet["Unit"] == "m²"
