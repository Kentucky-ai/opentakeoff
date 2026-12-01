"""Labor reconciliation + bid math.

Guards three fixes driven by reconciling against a contractor's own bid sheet:
  1. every flooring assembly emits a `role: labor` line that prices off the sheet
     (was: only tile/wall-tile/vct);
  2. carpet labor priced per SY off an SF measure (the 9× overcharge trap);
  3. the bid uses GROSS margin (cost / (1-m)) split labor/material, with tax on the
     marked-up material and freight as a pre-margin pass-through.
"""
import pytest

import pricing as pricing_mod
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import (
    EstimateLine, FlooringType, Measure, ScopeItem, ScopeStatus, Travel, WorksheetModel,
)

# Labor item label each assembly emits → a sheet rate (native unit). Fictional rates.
_LABOR = {
    FlooringType.lvt: ("Luxury Vinyl Tile Labor", 1.10),
    FlooringType.carpet_tile: ("Carpet Tile Labor", 3.60),
    FlooringType.rubber: ("Rubber Tile Labor", 2.20),
    FlooringType.sheet_vinyl: ("Sheet Vinyl Labor", 1.40),
    FlooringType.base: ("Vinyl Base Labor", 0.90),
    FlooringType.hardwood: ("glue down wood labor", 2.25),
    FlooringType.vct: ("VCT Labor", 1.05),
    FlooringType.porcelain: ("Tile Labor", 4.50),
}
# hardwood's second labor op (site-finished sand & finish) has its own sheet
# label; it used to ride the `by_role` fallback, which #296 removed on purpose —
# an unmatched line stays UNPRICED now, so every op a test expects priced must
# be keyed here explicitly. (`by_role` stays to prove it is ignored.)
_EXTRA_LABOR = {"Sand & finish labor (site-finished)": 1.75}
# items are keyed by the NORMALIZED label (production normalizes at load; we do it here too)
_PRICING = {"source": "test", "stub": False,
            "items": {pricing_mod._norm(lbl): rt
                      for lbl, rt in [*_LABOR.values(), *_EXTRA_LABOR.items()]},
            "by_role": {"labor": 1.0}}


def _model(ft, **measure):
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="X-1", flooring_type=ft,
                               status=ScopeStatus.present, measure=Measure(**measure))]
    takeoff_engine.run_takeoff(m)
    return m


@pytest.mark.parametrize("ft", list(_LABOR))
def test_every_assembly_emits_sheet_priced_labor(ft):
    measure = {"perimeter_lf": 500.0} if ft == FlooringType.base else {"area_sf": 900.0}
    m = _model(ft, **measure)
    labor = [ln for ln in m.estimate_lines if ln.role == "labor"]
    lbl = _LABOR[ft][0]
    assert any(ln.item == lbl for ln in labor), f"{ft} should emit its sheet-rated labor line"
    # hardwood carries a second labor op — sand & finish for site-finished solid
    # (the WD-1 assembly; deleted in the build-up for prefinished). Every other
    # assembly stays exactly one labor line — this count is the guard against
    # accidental labor-line growth.
    expected = 2 if ft == FlooringType.hardwood else 1
    assert len(labor) == expected, f"{ft} should emit exactly {expected} labor line(s)"
    priced = pricing_mod.price_model(m, _PRICING)
    for pl in (p for p in priced["lines"] if p["role"] == "labor"):
        assert pl["unit_price"] and pl["extended"] and pl["extended"] > 0
    assert priced["totals"]["labor_cost"] > 0


def test_carpet_labor_converts_sf_to_sy_no_9x_overcharge():
    m = _model(FlooringType.carpet_tile, area_sf=900.0)
    lab = next(ln for ln in m.estimate_lines if ln.role == "labor")
    assert lab.unit == "sy" and lab.qty == 100.0 and lab.waste_pct == 0.0   # 900 SF / 9
    priced = pricing_mod.price_model(m, _PRICING)
    pl = next(p for p in priced["lines"] if p["role"] == "labor")
    assert pl["extended"] == 360.0          # 100 SY × 3.60 — NOT 900 × 3.60 = 3,240


def test_stairs_labor_per_step():
    m = _model(FlooringType.stairs, steps=12.0)
    labor = [ln for ln in m.estimate_lines if ln.role == "labor"]
    assert labor and all(ln.unit == "step" and ln.qty == 12.0 for ln in labor)


def test_excluded_scope_emits_nothing():
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="WOOD-BASE", flooring_type=FlooringType.base,
                               status=ScopeStatus.present, excluded=True,
                               measure=Measure(perimeter_lf=200.0))]
    takeoff_engine.run_takeoff(m)
    assert m.estimate_lines == []


# ── bid math ─────────────────────────────────────────────────────────────────

def _priced(labor_cost, material_cost):
    """A model whose stub-priced lines total the given labor/material costs."""
    m = WorksheetModel(project_id="p")
    m.estimate_lines = [
        EstimateLine(id="L", scope_item_ref="s", finish_tag="X", flooring_type="lvt",
                     item="Labor", role="labor", unit="sf", qty=labor_cost),
        EstimateLine(id="M", scope_item_ref="s", finish_tag="X", flooring_type="lvt",
                     item="Mat", role="finish", unit="sf", qty=material_cost),
    ]
    return m


def test_gross_margin_split_and_tax_freight():
    m = _priced(1000.0, 1000.0)
    m.labor_margin_pct, m.material_margin_pct = 30.0, 33.0
    m.tax_rate_pct, m.freight_rate_pct = 6.0, 2.0
    t = pricing_mod.price_model(m, dict(pricing_mod.STUB))["totals"]
    assert t["labor_bid"] == 1428.57                         # 1000 / 0.70
    assert t["freight"] == 20.0                              # 2% of material COST …
    assert t["hard_material_cost"] == 1020.0                 # … which rides INSIDE hard material cost (the sheet)
    assert t["hard_material_bid"] == round(1020 / 0.67, 2)   # 1522.39
    assert t["tax"] == round(0.06 * t["hard_material_bid"], 2)
    assert t["bid_total"] == round(t["labor_bid"] + t["hard_material_bid"] + t["tax"], 2)
    # the estimator's overall margin: labor+material work only — tax/freight are
    # pass-throughs and must not inflate it (blended_margin_pct is the one that
    # includes them; the two answers are different questions)
    lm_bid = t["labor_bid"] + t["hard_material_bid"]
    assert t["lm_margin_pct"] == round((lm_bid - 2020.0) / lm_bid * 100.0, 1)   # cost side carries the freighted material


def test_reproduces_a_hand_figured_sheet():
    m = _priced(2000.0, 1200.0)
    m.labor_margin_pct, m.material_margin_pct = 36.0, 33.333
    m.tax_rate_pct, m.freight_rate_pct = 6.0, 0.0
    t = pricing_mod.price_model(m, dict(pricing_mod.STUB))["totals"]
    assert t["hard_material_bid"] == pytest.approx(1800.0, abs=0.05)    # sheet Hard Material Bid: 1200 / 0.66667
    assert t["labor_bid"] == pytest.approx(3125.0, abs=0.05)            # 2000 / 0.64
    assert t["tax"] == pytest.approx(108.0, abs=0.05)                   # 6% × material bid


def test_travel_carried_at_cost():
    # Wave-4 travel engine: company-settings rates × per-job inputs.
    #   mileage = one_way × 2 × deployments × $/mi
    #   lodging = ceil(crew / guys_per_room) × days × room_rate × (1 + tax), only past the threshold
    import settings as settings_mod
    settings_mod.update_settings(mileage_rate=2.0, lodging_threshold_mi=100.0,
                                 room_rate=120.0, room_tax_pct=10.0, guys_per_room=2)
    m = _priced(0.0, 0.0)
    m.travel = Travel(one_way_miles=150.0, deployments=2, crew=3, days=4.0)
    t = pricing_mod.price_model(m, dict(pricing_mod.STUB))["totals"]
    assert t["travel_mileage_cost"] == pytest.approx(1200.0)     # 150 × 2 × 2 × $2/mi
    assert t["travel_lodging_cost"] == pytest.approx(1056.0)     # ceil(3/2)=2 rooms × 4 nights × $132
    assert t["travel_cost"] == pytest.approx(2256.0)
    assert t["bid_total"] == t["travel_cost"]                    # at cost, no margin/tax


def test_travel_under_threshold_no_lodging():
    import settings as settings_mod
    settings_mod.update_settings(mileage_rate=2.0, lodging_threshold_mi=100.0,
                                 room_rate=120.0, room_tax_pct=10.0, guys_per_room=2)
    m = _priced(0.0, 0.0)
    m.travel = Travel(one_way_miles=60.0, deployments=1, crew=3, days=4.0)
    t = pricing_mod.price_model(m, dict(pricing_mod.STUB))["totals"]
    assert t["travel_lodging_cost"] == 0.0                       # 60 < 100 mi threshold
    assert t["travel_cost"] == pytest.approx(240.0)              # 60 × 2 × 1 × $2/mi


def test_travel_legacy_miles_fallback():
    # Old saved models carry round-trip `miles` only — still priced, at the settings rate.
    import settings as settings_mod
    settings_mod.update_settings(mileage_rate=2.0)
    m = _priced(0.0, 0.0)
    m.travel = Travel(miles=101.0)
    t = pricing_mod.price_model(m, dict(pricing_mod.STUB))["totals"]
    assert t["travel_cost"] == pytest.approx(202.0)              # 101 rt-miles × $2/mi
    assert t["bid_total"] == t["travel_cost"]
