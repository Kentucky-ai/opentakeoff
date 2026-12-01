"""Low-severity v2 pricing hardening: corrupt library, attic-stock cost codes, proposal rounding (review finding on #42).

Every figure and name here is fictitious. Each test failed before its fix.
"""
import pytest

import company_library
import costbook
import estimating_edits
import pricing
import proposal_export
from modules.estimator_guide.model import EstimateLine, WorksheetModel


def model(**kw):
    kw.setdefault("project_id", "p")
    return WorksheetModel(labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0, **kw)


def _corrupt_costbook():
    costbook._path().parent.mkdir(parents=True, exist_ok=True)
    costbook._path().write_text("{not json")


def test_corrupt_costbook_falls_back_to_an_empty_library_for_pricing(caplog):
    _corrupt_costbook()
    m = model(estimate_lines=[EstimateLine(id="M", item="Fictional glue", role="adhesive", unit="gal", qty=10)])
    out = pricing.price_model(m, pricing.STUB)
    assert out["totals"]["material_cost"] == 10
    assert any("costbook" in r.getMessage().lower() for r in caplog.records)
    with pytest.raises(company_library.LibraryError):
        costbook.load()           # writes still refuse to build on a corrupt file


def test_corrupt_costbook_does_not_break_replaying_a_tax_jurisdiction_edit():
    _corrupt_costbook()
    m = model()
    estimating_edits.apply(m, "markup", None, {"tax_jurisdiction": "gone"})
    assert m.tax_jurisdiction == "gone"


def test_cost_code_override_on_an_attic_stock_row_applies_to_that_row():
    parent = EstimateLine(id="A", item="Fictional tile", role="finish", unit="sf", qty=100)
    attic = EstimateLine(id="B", item="Fictional tile — attic stock (3%)", role="finish", unit="sf", qty=3,
                         parent_item="Fictional tile")
    m = model(estimate_lines=[parent, attic])
    # The Estimate tab keys the override by the row label the estimator clicked.
    estimating_edits.apply(m, "cost_code_override", None, {"label": attic.item, "cost_code": "maint"})
    estimating_edits.apply(m, "cost_code_override", None, {"label": parent.item, "cost_code": "floor"})
    lines = {line["id"]: line for line in pricing.price_model(m, pricing.STUB)["lines"]}
    assert lines["A"]["cost_code"] == "floor" and lines["B"]["cost_code"] == "maint"
    m.cost_code_overrides.pop("fictional tile — attic stock (3%)")
    lines = {line["id"]: line for line in pricing.price_model(m, pricing.STUB)["lines"]}
    assert lines["B"]["cost_code"] == "floor"         # still inherits its parent's code


def _stack_totals(category_bids, steps, bid_total, rounding_adj=0):
    return {"pricing_engine": "stack", "category_bids": category_bids, "markup_steps": steps,
            "bid_total": bid_total, "rounding_adj": rounding_adj}


def test_breakdown_spreads_cent_drift_one_cent_per_row():
    t = _stack_totals({"labor": 100.0, "material": 50.0, "other": 25.0}, [], 175.03)
    rows = proposal_export._breakdown_rows(t)
    assert round(sum(v for _, v in rows), 2) == 175.03
    assert dict(rows) == {"Labor": 100.01, "Materials": 50.01, "Other": 25.01}


def test_breakdown_never_hides_a_large_gap_inside_a_row():
    t = _stack_totals({"labor": 100.0, "material": 50.0}, [], 200.0)
    rows = dict(proposal_export._breakdown_rows(t))
    assert rows["Labor"] == 100.0 and rows["Materials"] == 50.0
    assert round(sum(rows.values()), 2) == 200.0
