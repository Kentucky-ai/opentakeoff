"""A labor-only bid never charges owner-supplied lines, whatever their cost category (review finding on #42).

Every figure and name here is fictitious. Each test failed before its fix.
"""
import pytest

import costbook
import pricing
from modules.estimator_guide.model import EstimateLine, WorksheetModel


def model(**kw):
    kw.setdefault("project_id", "p")
    return WorksheetModel(labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0, **kw)


# ── 2. a labor-only bid never charges owner-supplied sundries ─────────────────────────

@pytest.mark.parametrize("category", ["other", "equipment", "material"])
def test_labor_only_sundry_is_owner_supplied_whatever_its_cost_category(category):
    costbook.put("items", "tape", {"name": "Fictional seam tape", "category": category, "unit": "ea", "unit_cost": 5})
    m = model(labor_only=True, estimate_lines=[
        EstimateLine(id="L", item="Fictional install", role="labor", unit="ea", qty=10),
        EstimateLine(id="S", item="Fictional seam tape", role="sundry", unit="ea", qty=10)])
    out = pricing.price_model(m, pricing.STUB)
    sundry = next(l for l in out["lines"] if l["id"] == "S")
    assert sundry["by_owner"] is True and sundry["extended"] is None
    assert out["totals"]["bid_total"] == 10           # labor only: 10 × the $1 stub


