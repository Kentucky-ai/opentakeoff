"""Estimates built from fictional lines whose every figure was worked out by hand, to the cent (sweep 09).

Nothing here reads the engine's own arithmetic to decide what is right: each expected number is written out in the
comment above it. Every rate, quantity and name is fictional.
"""
import pytest

import costbook
import pricing
import settings
from modules.estimator_guide.model import BidAlternate, EstimateAddon, EstimateLine, WorksheetModel

FEED = {"source": "fictional feed", "stub": False, "currency": "USD"}


def feed(**items):
    return {**FEED, "items": {k.replace("_", " "): v for k, v in items.items()}}


@pytest.fixture(autouse=True)
def _plain_company(monkeypatch):
    monkeypatch.setattr(settings, "get_settings", lambda: {"mileage_rate": 1.25, "lodging_threshold_mi": 120, "guys_per_room": 2,
                                                           "room_rate": 80, "room_tax_pct": 7})


def line(i, item, role, unit, qty, **kw):
    return EstimateLine(id=i, scope_item_ref="s", finish_tag="X", item=item, role=role, unit=unit, qty=qty, **kw)


def model(**kw):
    kw.setdefault("scope_items", [{"id": "s", "finish_tag": "X"}])
    return WorksheetModel(project_id="sweep09", **kw)


def totals(m, prices, **kw):
    return pricing.price_model(m, prices, **kw)["totals"]


# ── 1. the plain legacy stack: line by line, then the sums ────────────────────────────────────────────────────────────
def test_estimate_1_carpet_tile_legacy_stack():
    # finish 1000 sf x 3.50 = 3500.00 · adhesive 5 gal x 22.40 = 112.00 · labor 1000 sf x 1.10 = 1100.00
    # freight 2% of material 3612.00 = 72.24
    # sells: 3500 x 1.02 / .7 = 5100.00 · 112 x 1.02 / .7 = 163.20 (hard material bid 5263.20) · labor 1100 / .7 = 1571.43
    # tax 6% of 5263.20 = 315.792 -> 315.79 · bid 1571.43 + 5263.20 + 315.79 = 7150.42
    # the 6% is this estimate's own rate: a new estimate starts at 0% until the company types one (sweep-01)
    m = model(tax_rate_pct=6, estimate_lines=[line("M", "Carpet tile", "finish", "sf", 1000), line("A", "Adhesive", "adhesive", "gal", 5),
                                              line("L", "Carpet labor", "labor", "sf", 1000)])
    out = pricing.price_model(m, feed(carpet_tile=3.5, adhesive=22.4, carpet_labor=1.1))
    assert [l["extended"] for l in out["lines"]] == [3500.0, 112.0, 1100.0]
    assert [l["sell"] for l in out["lines"]] == [5100.0, 163.2, 1571.43]
    t = out["totals"]
    assert (t["freight"], t["hard_material_bid"], t["labor_bid"], t["tax"], t["cost"], t["bid_total"]) == \
           (72.24, 5263.2, 1571.43, 315.79, 4784.24, 7150.42)


# ── 2. overhead, contingency, bond and round-up ───────────────────────────────────────────────────────────────────────
def test_estimate_2_markups_then_round_up():
    # VCT 800 sf x 4.25 = 3400.00 · base 120 lf x 1.85 = 222.00 · labor 800 x 1.60 = 1280.00 · base labor 120 x .90 = 108.00
    # material sells at 20% margin: 4250.00 + 277.50 = 4527.50 · labor at 25%: 1706.67 + 144.00 = 1850.67
    # tax 7% of 4527.50 = 316.925 -> 316.93 · overhead 5% of cost 5010.00 = 250.50 · contingency 3% = 150.30
    # bond 1.5% of everything before it (1850.67 + 4527.50 + 316.93 + 250.50 + 150.30 = 7095.90) = 106.4385 -> 106.44
    # 7202.34 rounded up to the next 100 = 7300.00 (adjustment 97.66)
    m = model(labor_margin_pct=25, material_margin_pct=20, tax_rate_pct=7, freight_rate_pct=0, overhead_pct=5,
              contingency_pct=3, bond_pct=1.5, round_to=100,
              estimate_lines=[line("M", "VCT tile", "finish", "sf", 800), line("B", "Rubber base", "base", "lf", 120),
                              line("L", "VCT labor", "labor", "sf", 800), line("LB", "Base labor", "labor", "lf", 120)])
    t = totals(m, feed(vct_tile=4.25, rubber_base=1.85, vct_labor=1.6, base_labor=0.9))
    assert (t["labor_bid"], t["hard_material_bid"], t["tax"], t["overhead"], t["contingency"], t["bond"]) == \
           (1850.67, 4527.5, 316.93, 250.5, 150.3, 106.44)
    assert (t["rounding_adj"], t["cost"], t["bid_total"]) == (97.66, 5010.0, 7300.0)


# ── 3. equipment, subcontract, escalation, profit — the advanced stack ──────────────────────────────────────────────
def test_estimate_3_equipment_subcontract_escalation_profit():
    # finish 500 x 6.00 = 3000.00 · labor 500 x 2.20 = 1100.00 · lift 3 days x 185.50 = 556.50 · demo sub 2400.00
    # freight 2% of 3000 = 60.00 -> material 3060.00 · escalation 3% of (1100 + 3060 + 556.50 + 2400 = 7116.50) = 213.495 -> 213.50,
    # shared by cost: labor 33.00, material 91.80, equipment 16.70, subcontract 72.00
    # costs: 1133.00 / 3151.80 / 573.20 / 2472.00 = 7330.00
    # sells: labor /.7 = 1618.57 · material /.7 = 4502.57 · equipment /.85 = 674.35 · subcontract /.9 = 2746.67
    # tax 6.5% of 4502.57 = 292.67 · profit 8% of (9542.16 + 292.67 = 9834.83) = 786.79 · bid 10621.62
    m = model(labor_margin_pct=30, material_margin_pct=30, tax_rate_pct=6.5, freight_rate_pct=2, equipment_margin_pct=15,
              subcontract_margin_pct=10, profit_pct=8, escalation_pct=3,
              estimate_lines=[line("M", "Floor mat", "finish", "sf", 500), line("L", "Mat labor", "labor", "sf", 500)],
              addons=[EstimateAddon(id="lift", name="Scissor lift", qty=3, unit="day", unit_cost=185.5, section="equipment")],
              subcontract_quotes=[{"id": "q1", "package": "Demo", "selected": True, "amount": 2400, "vendor": "Acme"}])
    t = totals(m, feed(floor_mat=6.0, mat_labor=2.2))
    assert t["category_costs"]["labor"] == 1133.0 and t["category_costs"]["material"] == 3151.8
    assert t["category_costs"]["equipment"] == 573.2 and t["category_costs"]["subcontract"] == 2472.0
    assert (t["escalation"], t["tax"], t["profit"], t["cost"], t["bid_total"]) == (213.5, 292.67, 786.79, 7330.0, 10621.62)


# ── 4. sales tax: material only, a tax-exempt material, and tax carried in the marked-up price ────────────────────
def _taxed(basis):
    costbook.put("items", "tile", {"name": "Taxable tile", "unit": "sf", "unit_cost": 10.0, "taxable": True})
    costbook.put("items", "pad", {"name": "Exempt pad", "unit": "sf", "unit_cost": 4.0, "taxable": False})
    m = model(labor_margin_pct=25, material_margin_pct=20, tax_rate_pct=8, freight_rate_pct=0, tax_basis=basis,
              estimate_lines=[line("T", "Taxable tile", "finish", "sf", 300), line("P", "Exempt pad", "adhesive", "sf", 300),
                              line("L", "Tile setting labor", "labor", "sf", 300)])
    return totals(m, feed(tile_setting_labor=2.0))


def test_estimate_4_tax_on_the_marked_up_price_skips_the_exempt_line():
    # tile 3000.00 -> sells 3750.00 · exempt pad 1200.00 -> 1500.00 · labor 600.00 -> 800.00 (never taxed)
    # tax 8% of the taxable sell 3750.00 = 300.00 · bid 800 + 5250 + 300 = 6350.00
    t = _taxed("sell")
    assert (t["hard_material_bid"], t["labor_bid"], t["tax"], t["bid_total"]) == (5250.0, 800.0, 300.0, 6350.0)


def test_estimate_4_tax_on_cost():
    # 8% of the taxable COST 3000.00 = 240.00 · bid 800 + 5250 + 240 = 6290.00
    t = _taxed("cost")
    assert (t["tax"], t["bid_total"]) == (240.0, 6290.0)


def test_estimate_4_tax_carried_in_the_price():
    # tile (3000 + 8% x 3000 = 3240.00) / .8 = 4050.00 · pad 1200 / .8 = 1500.00 · material 5550.00 · labor 800.00
    # the 240.00 of tax is inside the price (never a row of its own): bid 6350.00
    t = _taxed("cost_marked_up")
    assert (t["tax"], t["tax_in_cost"], t["hard_material_bid"], t["bid_total"]) == (0.0, 240.0, 5550.0, 6350.0)


# ── 5. allowance, credit, alternates ───────────────────────────────────────────────────────────────────────────────
def _alt_model(**kw):
    return model(labor_margin_pct=30, material_margin_pct=30, tax_rate_pct=0, freight_rate_pct=0,
                 estimate_lines=[line("M", "Plank", "finish", "sf", 600), line("L", "Plank labor", "labor", "sf", 600)],
                 alternates=[BidAlternate(id="alt1", label="ALT 1"), BidAlternate(id="alt2", label="ALT 2")], **kw)


def test_estimate_5_allowance_credit_and_alternates():
    # plank 600 x 5.00 = 3000.00 -> 4285.71 · allowance 1250.00 -> 1785.71 · credit -400.00 -> -571.43 (-571.4286)
    # material 5499.99 (a sum of lines, as printed) · labor 900.00 -> 1285.71 · bid 6785.70
    # ALT 1 adds sealer 800.00 -> 1142.86 · ALT 2 deducts the allowance -> -1785.71
    m = _alt_model(addons=[
        EstimateAddon(id="allow", name="Allowance: moisture mitigation", qty=1, unit_cost=1250, section="material",
                      deduct_alternates=["alt2"]),
        EstimateAddon(id="cred", name="Credit: owner-supplied base", qty=1, unit_cost=-400, section="material", credit=True),
        EstimateAddon(id="seal", name="Sealer", qty=1, unit_cost=800, section="material", alternate="alt1")])
    out = pricing.price_model(m, feed(plank=5.0, plank_labor=1.5))
    t = out["totals"]
    assert (t["hard_material_bid"], t["labor_bid"], t["bid_total"]) == (5499.99, 1285.71, 6785.7)
    deltas = {a["id"]: a for a in out["alternates"]}
    assert deltas["alt1"]["total"] == 1142.86 and deltas["alt2"]["total"] == -1785.71


# ── 6. rounding methods ──────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("method,bid", [("per_line", 85.72), ("sheet", 85.71), ("sheet_rows", 85.71)])
def test_estimate_6_rounding_method(method, bid):
    # three materials costing 10.00 / 20.00 / 30.00 at a 30% margin: 14.285714 + 28.571429 + 42.857143
    # per line each is rounded (14.29 + 28.57 + 42.86 = 85.72); the sheet adds them first (85.714286 -> 85.71)
    m = model(labor_margin_pct=30, material_margin_pct=30, tax_rate_pct=0, freight_rate_pct=0, rounding_method=method,
              estimate_lines=[line("A", "Part a", "finish", "ea", 1), line("B", "Part b", "finish", "ea", 1), line("C", "Part c", "finish", "ea", 1)])
    assert totals(m, feed(part_a=10, part_b=20, part_c=30))["bid_total"] == bid


# ── 7. waste on a typed line, a typed quantity, a typed price in another unit ─────────────────────────────────────────
def test_estimate_7_waste_and_labor_on_the_net_quantity():
    # 45 sf at 10% waste buys 49.50 sf x 2.10 = 103.95 · its labor is on the 45 net sf: 45 x 1.25 = 56.25
    m = model(labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0,
              addons=[EstimateAddon(id="w", name="Underlayment", qty=45, unit="sf", unit_cost=2.1, section="material",
                                    waste_pct=0.1, with_labor=True, labor_unit_cost=1.25)])
    out = pricing.price_model(m, pricing.STUB)
    ext = {l["id"]: l["extended"] for l in out["lines"]}
    assert ext == {"ADD-w": 103.95, "ADD-w-labor": 56.25}
    assert out["totals"]["bid_total"] == 160.2


def test_estimate_7_typed_quantity_and_price_in_square_yards():
    # a carpet line is bought by the square yard; the rep quoted $0.45 per SF: 0.45 x 9 = $4.05 per SY
    # 120 sy x 4.05 = 486.00 · typing 133.3 sy over the takeoff's 120 prices 133.3 x 4.05 = 539.865 -> 539.87
    ln = line("M", "Broadloom", "finish", "sy", 120)
    m = model(labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0, estimate_lines=[ln],
              finish_price_overrides={"broadloom": 4.05})
    assert totals(m, pricing.STUB)["bid_total"] == 486.0
    m.line_overrides = {pricing.line_key(ln): {"qty": 133.3}}
    out = pricing.price_model(m, pricing.STUB)
    assert out["totals"]["bid_total"] == 539.87
    assert out["lines"][0]["takeoff_qty"] == 120 and out["lines"][0]["qty_override"] is True
    assert pricing.convert_rate(0.45, "sf", "sy") == pytest.approx(4.05)
    assert pricing.convert_rate(4.05, "sy", "sf") == pytest.approx(0.45)
    assert pricing.convert_rate(2.0, "lf", "ea") is None


# ── 8. a company's own markup stack: a fee on one category only ──────────────────────────────────────────────────────
def test_estimate_8_custom_markup_stack():
    # material 400 sf x 5.00 = 2000.00 · labor 400 sf x 1.75 = 700.00
    # freight 2% of 2000 = 40.00 -> material cost 2040.00 -> at a 25% margin 2720.00 · labor 700 / .65 = 1076.92
    # small-tools fee 1.5% of the LABOR COST 700.00 = 10.50 · tax 6% of the material sell 2720.00 = 163.20
    # bond 1% of everything before it (2720.00 + 1076.92 + 10.50 + 163.20 = 3970.62) = 39.7062 -> 39.71 · bid 4010.33
    stack = [{"id": "freight", "kind": "cost", "name": "Handling", "categories": ["material"], "rate_pct": 2},
             {"id": "lm", "kind": "margin", "name": "Labor margin", "categories": ["labor"], "rate_pct": 35},
             {"id": "mm", "kind": "margin", "name": "Material margin", "categories": ["material"], "rate_pct": 25},
             {"id": "tools", "kind": "sell", "name": "Small tools", "categories": ["labor"], "basis": "cost", "rate_pct": 1.5},
             {"id": "tax", "kind": "tax", "name": "Sales tax", "categories": ["material"], "basis": "sell", "rate_pct": 6},
             {"id": "bond", "kind": "sell", "name": "Bond", "categories": ["labor", "material", "equipment", "subcontract", "other", "travel"],
              "basis": "total", "rate_pct": 1}]
    m = model(markup_stack=stack, estimate_lines=[line("M", "Panel", "finish", "sf", 400), line("L", "Panel labor", "labor", "sf", 400)])
    t = totals(m, feed(panel=5.0, panel_labor=1.75))
    steps = {s["id"]: s["amount"] for s in t["markup_steps"]}
    assert steps == {"freight": 40.0, "lm": 376.92, "mm": 680.0, "tools": 10.5, "tax": 163.2, "bond": 39.71}
    assert (t["category_bids"]["material"], t["category_bids"]["labor"], t["cost"], t["bid_total"]) == (2720.0, 1076.92, 2740.0, 4010.33)


# ── 9. the installed method: one price covers the scope, its supporting rows add nothing (no double count) ─────────────────
@pytest.mark.parametrize("margin,tax,bid_cents", [(0, 0, 650000), (0, 8.25, 703625), (20, 8.25, 879531)])
def test_estimate_9_installed_price_counts_the_scope_once(monkeypatch, margin, tax, bid_cents):
    # 1,000 sf installed at 6.50 = 6500.00; its adhesive and labor rows are included in it and price 0.00
    # margin 20%: 6500.00 / .8 = 8125.00 · tax 8.25% of 8125.00 = 670.3125 -> 670.31 · bid 8795.31
    # margin 0: tax 8.25% of 6500.00 = 536.25 -> bid 7036.25
    monkeypatch.setattr(settings, "get_settings", lambda: {"mileage_rate": 1.25, "lodging_threshold_mi": 120, "guys_per_room": 2,
                                                           "room_rate": 80, "room_tax_pct": 7, "installed_margin_pct": margin,
                                                           "installed_tax_pct": tax})
    m = model(pricing_method="installed", installed_prices={"carpet tile": 6.5}, labor_margin_pct=30, material_margin_pct=30,
              tax_rate_pct=6, freight_rate_pct=2,
              estimate_lines=[line("M", "Carpet tile", "finish", "sf", 1000), line("A", "Adhesive", "adhesive", "gal", 4),
                              line("L", "Carpet labor", "labor", "sf", 1000)])
    out = pricing.price_model(m, feed(carpet_tile=3.5, adhesive=22.4, carpet_labor=1.1))
    assert [l["extended"] for l in out["lines"]] == [6500.0, 0.0, 0.0]
    assert round(out["totals"]["bid_total"] * 100) == bid_cents
    assert out["totals"]["cost"] == 6500.0


# ── 10. a typed quantity that a pack change would orphan says so on the row ───────────────────────────────────────────
def test_estimate_10_typed_quantity_orphaned_by_a_purchase_change_is_flagged():
    from suites.flooring.purchase import PurchaseCalculation
    ln = line("M", "Broadloom", "finish", "sy", 120)
    m = model(labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0, estimate_lines=[ln],
              finish_price_overrides={"broadloom": 4.0})
    m.line_overrides = {pricing.line_key(ln): {"qty": 133.3}}
    first = pricing.price_model(m, pricing.STUB)["lines"][0]
    assert first["qty"] == 133.3 and "qty_issue" not in first            # 133.3 x 4.00 = 533.20 counts
    # Purchase setup: now bought in 20 SF packs; the row's key changes, the typed figure no longer applies
    packed = ln.model_copy(update={"purchase_calculation": PurchaseCalculation(mode="coverage", basis="area_sf", unit="ctn", source_ref="fictional quote",
                                                                                 coverage_per_unit=20, coats=1)})
    m.estimate_lines = [packed]
    after = pricing.price_model(m, pricing.STUB)["lines"][0]
    assert "You typed a quantity of 133.3" in after["qty_issue"] and not after.get("qty_override")


# ── 11. exact to the cent: a line is its quantity × the rate at full precision, rounded once ─────────────────────────────
def test_estimate_11_crew_labor_is_hours_times_the_crew_rate():
    # installer $28.00 x 1.32 burden + $3.50 fringe = $40.46 an hour; a crew of 2 = $80.92 an hour; 55 sf an hour
    # 1,250 sf = 22.7272... hours x $80.92 = 1,839.0909 -> $1,839.09 (it read $1,839.13 off the rate rounded to 1.4713)
    costbook.put("labor_classes", "lab", {"name": "Installer", "base_wage": 28, "burden_pct": 32, "fringe": 3.5})
    costbook.put("crews", "crew", {"name": "Two installers", "members": [{"labor_class_id": "lab", "count": 2}]})
    costbook.put("productivity", "prod", {"name": "Tile install", "labor_label": "Tile labor", "crew_id": "crew", "units_per_hour": 55})
    m = model(labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0,
              estimate_lines=[line("L", "Tile labor", "labor", "sf", 1250)])
    out = pricing.price_model(m, pricing.STUB)
    assert out["lines"][0]["extended"] == 1839.09 and out["totals"]["bid_total"] == 1839.09
    assert out["lines"][0]["hours"] * out["lines"][0]["crew_rate"] == pytest.approx(1839.0909, abs=1e-4)


def test_estimate_11_a_price_typed_per_sy_keeps_every_decimal_over_the_square_feet():
    # $2.10 per SY on 10,000 sf: 10,000 x 2.10 / 9 = $2,333.33 (it read $2,333.00 off the rate stored as $0.2333)
    from modules.estimator_guide import pipeline
    ln = line("M", "Broadloom", "finish", "sf", 10000)
    m = model(labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0, estimate_lines=[ln])
    items = pipeline.price_override_items(m, {"label": "broadloom", "price": 2.1, "unit": "sy"}, "price", labor=False)
    m.finish_price_overrides = dict(items)
    assert totals(m, pricing.STUB)["bid_total"] == 2333.33


@pytest.mark.parametrize("qty,rate,cents", [(1250, 80.92 / 55, 183909), (50000, 66.67 / 800, 416688), (900, 400 / 900, 40000), (701.34, 1.25, 87668)])
def test_estimate_11_line_amount_rounds_once(qty, rate, cents):
    from markup import line_amount
    assert round(line_amount(qty, rate) * 100) == cents


def test_estimate_11_the_bid_sheet_extended_column_rounds_each_line_once(tmp_path):
    import bidsheet_export
    import openpyxl
    m = model(estimate_lines=[line("M", "Plank", "finish", "sf", 10000)], finish_price_overrides={"plank": 0.2333333333})
    out = tmp_path / "bid.xlsx"
    bidsheet_export.export(m, str(out), pricing=pricing.STUB)
    ws = openpyxl.load_workbook(out)["Bid Sheet"]
    formulas = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("=IF(AND(ISNUMBER(C")]
    assert formulas and all("ROUND(ROUND(C" in f and f.endswith(',2),"")') for f in formulas)
    assert pricing.price_model(m, pricing.STUB)["lines"][0]["extended"] == 2333.33          # 10,000 x 0.2333333333


# ── 12. a change order prices as the bid does; a sealed one keeps the rule it was sealed with ─────────────────────────
def test_estimate_12_change_order_equals_the_bid_and_a_sealed_one_keeps_its_cents():
    import change_orders
    from markup import LEGACY_STACK
    m = model(labor_margin_pct=30, material_margin_pct=30, tax_rate_pct=0, freight_rate_pct=0,
              estimate_lines=[line("A", "Part a", "finish", "ea", 1), line("B", "Part b", "finish", "ea", 1), line("C", "Part c", "finish", "ea", 1)])
    bid = totals(m, feed(part_a=10, part_b=20, part_c=30))["bid_total"]
    assert bid == 85.72                                   # 14.29 + 28.57 + 42.86, each line rounded once
    co_lines = [{"id": f"l{i}", "description": f"part {i}", "unit": "ea", "category": "material", "qty": "1", "unit_cost": f"{c}.00",
                 "extended": f"{c}.00", "taxable": True, "cost_code": ""} for i, c in enumerate((10, 20, 30))]
    steps = [s for s in LEGACY_STACK(m) if s["kind"] != "round"]
    new = change_orders.calculate(co_lines, steps, "per_line")
    assert new["total"] == "85.72" and new["cost"] == "60.00"
    assert [x["amount"] for x in new["steps"] if x["id"] == "material_margin"] == ["25.72"]
    assert change_orders.calculate(co_lines, steps)["total"] == "85.71"          # sealed: never re-priced
    assert change_orders.calculate(co_lines, steps, None)["total"] == "85.71"


# ── 13. every printed line is checkable by hand: printed qty x printed rate, rounded half up, is the printed amount ────
def _hand_set():
    ln = [line("M", "Carpet tile", "finish", "sf", 1000), line("A", "Adhesive", "adhesive", "gal", 5),
          line("L", "Carpet labor", "labor", "sf", 1000), line("B", "Rubber base", "base", "lf", 120)]
    return model(estimate_lines=ln), feed(carpet_tile=3.5, adhesive=22.4, carpet_labor=1.1, rubber_base=1.85)


def test_estimate_13_printed_qty_times_printed_rate_is_the_printed_amount_in_every_output(tmp_path):
    from decimal import ROUND_HALF_UP, Decimal
    import bidsheet_export
    import openpyxl
    import proposal_export
    m, prices = _hand_set()
    priced = pricing.price_model(m, prices)

    def by_hand(qty, rate):
        return (Decimal(repr(float(qty))).quantize(Decimal("0.01"), ROUND_HALF_UP) * Decimal(repr(float(rate)))).quantize(Decimal("0.01"), ROUND_HALF_UP)
    # the engine (and the grid, which computes the same amount: scripts/test_estimate_grid.mjs)
    for l in priced["lines"]:
        assert by_hand(l["qty"], l["unit_price"]) == Decimal(repr(l["extended"])), l["item"]
    # the xlsx bid sheet: its own formula, evaluated, on each line
    out = tmp_path / "bid.xlsx"
    bidsheet_export.export(m, str(out), pricing=prices)
    ws = openpyxl.load_workbook(out)["Bid Sheet"]
    sheet = {ws[f"A{r}"].value: (ws[f"C{r}"].value, ws[f"G{r}"].value) for r in range(1, ws.max_row + 1) if isinstance(ws[f"H{r}"].value, str) and ws[f"C{r}"].value is not None}
    for l in priced["lines"]:
        qty, rate = sheet[l["item"]]
        assert by_hand(qty, rate) == Decimal(repr(l["extended"])), l["item"]
    # the proposal's unit-price itemization: printed qty x printed unit price, with the cents it cannot show as its own row
    ctx = proposal_export.build_context(m, {}, {}, priced)
    shown = 0
    for section in proposal_export.itemized_sections(ctx, unit_prices=True):
        rows, rounding = proposal_export._section_lines(section["lines"], section["delta"], unit_prices=True)
        for row in rows:
            if row["amount"] is not None and row["unit_price"] is not None:
                shown += 1
                assert by_hand(row["qty"], row["unit_price"]) == Decimal(repr(round(row["amount"], 2))), row["item"]
        # what the cents-only unit prices cannot carry is one visible row, so the section still equals the estimate
        assert abs(rounding) <= 0.05          # four decimals leave at most a few cents, in the section's one row
    assert shown == 4
