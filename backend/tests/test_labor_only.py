"""Labor-only (OFCI material) bids — ONE flag gates pricing and RFQs.

The owner furnishes all material on an install-only bid: material cost leaves the
bid roll-up (labor still prices off the install quantities), and rfq.build_rfq sends
no material quote requests. Prices
in this file are FICTITIOUS placeholders (house rule: no real dollar figures in
any tracked file).
"""
import pricing as pricing_mod
from modules.estimator_guide.engines import rfq
from modules.estimator_guide.model import EstimateLine, ProductRef, WorksheetModel


def _model():
    m = WorksheetModel(project_id="p")
    m.estimate_lines = [
        EstimateLine(id="L", scope_item_ref="s", finish_tag="X", flooring_type="lvt",
                     item="Labor", role="labor", unit="sf", qty=100.0),
        EstimateLine(id="M", scope_item_ref="s", finish_tag="X", flooring_type="lvt",
                     item="Mat", role="finish", unit="sf", qty=100.0),
    ]
    return m


def test_labor_only_excludes_material_but_keeps_labor():
    m = _model()
    m.labor_only = True
    out = pricing_mod.price_model(m, dict(pricing_mod.STUB))
    t = out["totals"]
    assert t["labor_only"] is True
    assert t["labor_cost"] == 100.0 and t["material_cost"] == 0.0
    mat = next(l for l in out["lines"] if l["id"] == "M")
    assert mat["by_owner"] is True and mat["matched_by"] == "by_owner"
    assert mat["unit_price"] is None and mat["extended"] is None
    assert mat["qty"] == 100.0                    # install qty still carried — it drives labor
    lab = next(l for l in out["lines"] if l["id"] == "L")
    assert lab["by_owner"] is False and lab["extended"] == 100.0   # labor always counts


def test_owner_furnished_line_excluded_even_when_priced():
    # The standing OFCI gap: once finish prices load, an owner-furnished line must
    # STILL not price into the bid.
    m = _model()
    m.estimate_lines[1].owner_furnished = True    # OFCI finish on a normal (not labor-only) bid
    out = pricing_mod.price_model(m, dict(pricing_mod.STUB))
    mat = next(l for l in out["lines"] if l["id"] == "M")
    assert mat["by_owner"] is True and mat["extended"] is None
    assert out["totals"]["material_cost"] == 0.0
    assert out["totals"]["labor_only"] is False


def test_labor_only_skips_rfq_material_quotes():
    # Same flag read as pricing: no material quote requests go out.
    m = _model()
    m.products = [
        ProductRef(id="1", role="finish", finish_tag="X", name="LVT", manufacturer="Mohawk"),
        ProductRef(id="2", role="adhesive", name="Mapei thinset", manufacturer="Mapei"),
    ]
    m.labor_only = True
    rfq.build_rfq(m)
    assert m.vendor_rfq.enabled is True
    assert m.vendor_rfq.drafts == [] and m.vendor_rfq.line_items == []
    # ...and flipping the flag off restores the normal routed RFQ
    m.labor_only = False
    rfq.build_rfq(m)
    assert m.vendor_rfq.drafts and m.vendor_rfq.line_items
