"""The Estimate spreadsheet's client copy and Internal draft (live test 2026-12-14 #36): the internal-draft CSV was the
client CSV under another name; the unit price column printed the sell ($6.5571 / sf) where the estimator typed $4.50,
unlabelled; and the quantity was the raw figure, not the grid's two decimals. Fictional data."""
import csv
import io

import pricing as pricing_mod
import takeoff_export
from modules.estimator_guide.model import EstimateLine, FlooringType, Measure, ScopeItem, WorksheetModel

PRICING = {"source": "test-feed", "stub": False, "currency": "USD", "flat": None, "items": {}, "by_role": {}, "note": ""}
RAW_QTY = 123.456789


def _model():
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="FL-1", flooring_type=FlooringType.sheet_vinyl, measure=Measure(area_sf=RAW_QTY))]
    m.estimate_lines = [EstimateLine(id="EL1", item="FL-1 Field Material", role="finish", unit="sq ft", qty=RAW_QTY,
                                     finish_tag="FL-1", scope_item_ref="s1")]
    m.finish_price_overrides = {"fl-1 field material": 4.5}      # the price the estimator typed
    m.material_margin_pct, m.overhead_pct, m.profit_pct = 20.0, 10.0, 8.0
    return m


def _rows(internal):
    m = _model()
    data = takeoff_export.build(m, pricing_mod.price_model(m, PRICING), {}, {}, prices="bid", internal=internal)
    return takeoff_export.estimate_rows(data), takeoff_export.estimate_csv(data)


def test_client_copy_labels_the_sell_and_prints_the_grid_quantity():
    rows, text = _rows(False)
    head = rows[0]
    assert "Sell unit price (USD)" in head and "Sell extended (USD)" in head
    assert "Unit cost (USD)" not in head and "Unit price (USD)" not in head, "the client copy carries the sell only"
    line = rows[1]
    assert line[head.index("Quantity")] == 123.46, "two decimals, as the grid prints it"
    sell = line[head.index("Sell unit price (USD)")]
    assert sell > 4.5, "the sell includes the markups"
    assert sell == round(line[head.index("Sell extended (USD)")] / 123.46, 4), "unit × printed quantity reads as the extension"
    assert "123.456789" not in text


def test_internal_draft_carries_the_typed_cost_beside_the_sell():
    rows, text = _rows(True)
    client_rows, client_text = _rows(False)
    assert text != client_text, "the Internal draft is not the client file renamed"
    head = rows[0]
    for col in ("Unit cost (USD)", "Cost extended (USD)", "Labor hours", "Sell unit price (USD)", "Sell extended (USD)"):
        assert col in head, col
    assert head.index("Unit cost (USD)") < head.index("Sell unit price (USD)")
    line = rows[1]
    assert line[head.index("Unit cost (USD)")] == 4.5, "the price the estimator typed"
    assert line[head.index("Cost extended (USD)")] == round(4.5 * 123.46, 2), "the typed price on the quantity as printed"
    assert line[head.index("Sell extended (USD)")] == client_rows[1][client_rows[0].index("Sell extended (USD)")], "the same sell as the client copy"
    # the summary rows still land in the (sell) extended column and add up to the bid
    ext = head.index("Sell extended (USD)")
    assert rows[-1][0] == "Bid total" and isinstance(rows[-1][ext], float)
    assert next(csv.reader(io.StringIO(text.decode() if isinstance(text, bytes) else text)))[:5][0].lstrip("﻿") == "Condition"


def test_a_cost_file_names_its_columns_cost():
    m = _model()
    data = takeoff_export.build(m, pricing_mod.price_model(m, PRICING), {}, {}, prices="cost")
    head = takeoff_export.estimate_rows(data)[0]
    assert "Unit cost (USD)" in head and "Cost extended (USD)" in head and not any(h.startswith("Sell") for h in head)
    assert data["internal"] is False


def test_the_internal_flag_reaches_the_download(monkeypatch):
    import estimating_exports_api as api
    seen = {}
    real = takeoff_export.build
    monkeypatch.setattr(api, "_context", lambda pid: (_model(), pricing_mod.price_model(_model(), PRICING), {"name": "Fictional"}, {}))
    monkeypatch.setattr(takeoff_export, "build", lambda *a, **k: seen.update(k) or real(*a, **k))
    import export_units
    monkeypatch.setattr(export_units, "project_system", lambda *a, **k: "imperial")
    out = api.export_takeoff.__wrapped__("p", "csv", prices="bid", view="estimate", internal=True, _=None) \
        if hasattr(api.export_takeoff, "__wrapped__") else api.export_takeoff("p", "csv", prices="bid", view="estimate", internal=True, _=None)
    assert seen["internal"] is True
    assert b"Unit cost (USD)" in out.body


def test_a_typed_unit_price_exports_as_typed():
    """W11 exports: a unit cost typed as 1.35 exported as 1.3501 — the column printed extended / printed quantity
    (13.46 / 9.97 = 1.35005). A price that reproduces the extension on the printed quantity prints as it is; the line
    amount stays priced on the printed quantity."""
    for internal in (False, True):
        data = {"prices": "bid" if internal else "cost", "internal": internal, "currency": "USD",
                "lines": [{"finish_tag": "CPT-1", "item": "Fictional carpet", "qty": 9.97, "unit": "sf",
                           "unit_price": 1.35, "extended": 13.46, "cost_unit_price": 1.35, "cost_extended": 13.46},
                          {"finish_tag": "CPT-2", "item": "Fictional pad", "qty": 1.35, "unit": "sf",
                           "unit_price": 1.35, "extended": 1.82, "cost_unit_price": 1.35, "cost_extended": 1.82}]}
        rows = takeoff_export.estimate_rows(data)
        head = rows[0]
        unit = head.index("Unit cost (USD)")
        assert [r[unit] for r in rows[1:3]] == [1.35, 1.35], internal
        assert "1.3501" not in takeoff_export.estimate_csv(data) and "1.3481" not in takeoff_export.estimate_csv(data)
        amount = head.index("Cost extended (USD)")
        assert [r[amount] for r in rows[1:3]] == [13.46, 1.82]
