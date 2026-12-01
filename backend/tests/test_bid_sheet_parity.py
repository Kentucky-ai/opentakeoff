"""Bid-sheet (Spline) parity: the estimate math a contractor's own bid sheet uses, on fictional amounts only.

The private parity harness (scripts/parity/spline_pricing_parity.py) runs sent bids through the same engine; these
pin each behavior it needed with made-up numbers:
  * a container-priced material (roll / bag / pail / carton) is never priced at the measured SF as that many packs;
  * a sales tax taken of cost and carried inside the marked-up price (cost x (1 + tax) / (1 - margin));
  * the bid sheet's rounding: unrounded through the total ("sheet") or printed rows adding to the bid ("sheet_rows");
  * the margin reported without sales tax;
  * the company waste % on a tile layout that cuts less, and on a measured material minted under another trade;
  * a price list headed Item / Type imports without a hand mapping.
"""
import json
import os
from decimal import Decimal

import pytest

import company_library
import costbook
import markup
import pricing
import proposal_export
from modules.estimator_guide.engines import takeoff
from modules.estimator_guide.model import BuildupComponent, EstimateLine, Measure, ScopeItem, WorksheetModel

FEED = {"source": "fictional", "stub": False, "currency": "USD", "flat": None, "items": {}, "by_role": {}, "note": ""}


def model(**kw):
    base = dict(project_id="fictional", labor_margin_pct=0, material_margin_pct=0, freight_rate_pct=0, tax_rate_pct=0,
                round_to=0)
    return WorksheetModel(**{**base, **kw})


def item(item_id, name, unit, cost, category="material", taxable=True):
    costbook.put("items", item_id, {"name": name, "unit": unit, "unit_cost": cost, "category": category, "taxable": taxable})


def line(line_id, ref, qty, unit, role="sundry"):
    return EstimateLine(id=line_id, item=ref, role=role, unit=unit, qty=qty, base_qty=qty, cost_item_ref=ref)


# ── container units ───────────────────────────────────────────────────────────────────────────────────────────────

def membrane_scope(**row):
    return ScopeItem(id="s", finish_tag="T-1", measure=Measure(area_sf=1450),
                     buildup=[BuildupComponent(item="Fictional membrane roll", role="sundry", basis="area_sf", **row)])


def test_a_roll_priced_material_on_an_area_is_not_ordered_as_square_feet_of_rolls():
    m = model(scope_items=[membrane_scope(unit="roll")])
    takeoff.run_takeoff(m)
    ln = m.estimate_lines[0]
    assert ln.needs_qty and ln.qty is None and ln.unit == "roll"
    assert any("state how many SF one roll covers" in n for n in ln.notes)
    out = pricing.price_model(m, {**FEED, "items": {"fictional membrane roll": 400.0}})
    assert out["lines"][0]["extended"] is None and out["totals"]["bid_total"] == 0


def test_a_stated_coverage_orders_whole_rolls():
    m = model(scope_items=[membrane_scope(unit="roll", coverage=300)])
    takeoff.run_takeoff(m)
    assert m.estimate_lines[0].qty == 5 and not m.estimate_lines[0].needs_qty   # 1,450 / 300 = 4.83 -> 5


@pytest.mark.parametrize("unit,qty", [("sf", 1450), ("sy", 161.11)])
def test_exact_area_units_are_not_gaps(unit, qty):
    m = model(scope_items=[membrane_scope(unit=unit)])
    takeoff.run_takeoff(m)
    assert m.estimate_lines[0].qty == qty and not m.estimate_lines[0].needs_qty


# ── tax carried in the marked-up price ────────────────────────────────────────────────────────────────────────────

IN_COST_STACK = [
    {"id": "freight", "kind": "cost", "name": "Handling", "categories": ["material"], "rate_pct": 2},
    {"id": "tax", "kind": "tax", "name": "Sales tax", "categories": ["material"], "basis": "cost_marked_up", "rate_pct": 7},
    {"id": "labor_margin", "kind": "margin", "name": "Labor", "categories": ["labor"], "rate_pct": 100 / 3},
    {"id": "material_margin", "kind": "margin", "name": "Material", "categories": ["material"], "rate_pct": 100 / 3},
]


def test_tax_on_cost_is_marked_up_with_the_material_and_never_printed_twice():
    item("mat1", "Fictional tile", "sf", 1.0)
    item("lab1", "Fictional install", "sf", 2.0, category="labor")
    m = model(markup_stack=IN_COST_STACK,
              estimate_lines=[line("m", "mat1", 1000, "sf"), line("l", "lab1", 100, "sf", role="labor")])
    t = pricing.price_model(m, FEED)["totals"]
    # 1,000 x 1.02 x 1.07 x 1.5 = 1,637.10 ; labor 200 x 1.5 = 300
    assert t["category_bids"]["material"] == 1637.10 and t["labor_bid"] == 300
    assert t["tax_in_cost"] == 71.40 and t["tax"] == 0 and t["bid_total"] == 1937.10
    rows = proposal_export.breakdown(t)
    assert not any("tax" in r["label"].lower() for r in rows)
    assert round(sum(r["amount"] for r in rows), 2) == t["bid_total"]


def test_an_untaxed_line_carries_no_tax_in_its_price():
    item("mat1", "Fictional tile", "sf", 1.0)
    item("mat2", "Fictional exempt freight", "lot", 100.0, taxable=False)
    m = model(markup_stack=IN_COST_STACK, estimate_lines=[line("a", "mat1", 100, "sf"), line("b", "mat2", 1, "lot")])
    out = pricing.price_model(m, FEED)
    sells = {ln["id"]: ln["sell"] for ln in out["lines"]}
    assert sells == {"a": 163.71, "b": 153.0}       # 100 x 1.02 x 1.07 x 1.5 ; 100 x 1.02 x 1.5


def test_a_tax_carried_in_the_price_must_precede_the_margins():
    with pytest.raises(company_library.LibraryError):
        markup.normalize_stack([IN_COST_STACK[2], IN_COST_STACK[1]])
    with pytest.raises(company_library.LibraryError):
        markup.normalize_stack([{"id": "x", "kind": "sell", "categories": ["material"], "basis": "cost_marked_up", "rate_pct": 1}])


def test_a_jurisdiction_taxing_cost_in_the_price_runs_before_the_margins():
    m = model(labor_margin_pct=25, material_margin_pct=25, tax_jurisdiction="fic")
    stack = markup.default_stack(m, {"taxes": {"fic": {"id": "fic", "name": "Fictional tax", "rate_pct": 5,
                                                        "categories": ["material"], "basis": "cost_marked_up"}}})
    kinds = [(s["id"], s["kind"]) for s in markup.normalize_stack(stack)]
    assert kinds.index(("tax", "tax")) < kinds.index(("labor_margin", "margin"))


# ── rounding ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_sheet_rounding_carries_unrounded_quantities_to_the_total():
    item("mat1", "Fictional sealer", "sf", 1.0)
    common = dict(material_margin_pct=100 / 3, tax_rate_pct=6, estimate_lines=[line("m", "mat1", 10.004, "sf")])
    per_line = pricing.price_model(model(**common), FEED)["totals"]
    sheet = pricing.price_model(model(rounding_method="sheet", **common), FEED)["totals"]
    # per line: 10.00 SF x 1 x 1.5 = 15.00 + 6% = 0.90 -> 15.90 ; sheet: 10.004 x 1.5 = 15.006, x 1.06 = 15.906 -> 15.91
    assert per_line["bid_total"] == 15.90
    assert sheet["bid_total"] == 15.91 and sheet["hard_material_bid"] == 15.01 and sheet["tax"] == 0.90
    rows = proposal_export.breakdown(sheet)
    assert round(sum(r["amount"] for r in rows), 2) == 15.91      # the printed rows are reconciled to the bid


def test_sheet_rows_prices_cent_lines_and_adds_the_printed_rows():
    item("mat1", "Fictional grout", "sf", 1.0)
    item("lab1", "Fictional labor", "sf", 1.0, category="labor")
    lines = [line("m", "mat1", 1.004, "sf"), line("l", "lab1", 1.004, "sf", role="labor")]
    assert pricing.price_model(model(rounding_method="sheet", estimate_lines=lines), FEED)["totals"]["bid_total"] == 2.01
    assert pricing.price_model(model(rounding_method="sheet_rows", estimate_lines=lines), FEED)["totals"]["bid_total"] == 2.00


def test_sheet_rounding_matches_a_goal_seeked_margin_with_pass_through_and_split_tax():
    """A bid sheet that solves one markup factor for an overall margin, passes allowance and travel at cost and
    taxes material and allowance on separate lines."""
    item("lab1", "Fictional labor", "sf", 1.0, category="labor")
    item("mat1", "Fictional plank", "lot", 1000.0)
    item("alw1", "Fictional allowance", "sf", 5.0, category="other")
    item("trv1", "Fictional travel", "lot", 500.0, category="travel", taxable=False)
    k = Decimal("1.4")
    margin = float((1 - 1 / k) * 100)
    stack = [{"id": "freight", "kind": "cost", "categories": ["material"], "rate_pct": 5},
             {"id": "lm", "kind": "margin", "categories": ["labor"], "rate_pct": margin},
             {"id": "mm", "kind": "margin", "categories": ["material"], "rate_pct": margin},
             {"id": "tax", "kind": "tax", "categories": ["material"], "basis": "sell", "rate_pct": 7},
             {"id": "tax_allow", "kind": "tax", "categories": ["other"], "basis": "sell", "rate_pct": 7}]
    m = model(rounding_method="sheet_rows", markup_stack=stack,
              estimate_lines=[line("l", "lab1", 333, "sf", role="labor"), line("m", "mat1", 1, "lot"),
                              line("a", "alw1", 100.5, "sf"), line("t", "trv1", 1, "lot")])
    t = pricing.price_model(m, FEED)["totals"]
    assert t["labor_bid"] == 466.20 and t["category_bids"]["material"] == 1470.00
    assert t["category_bids"]["other"] == 502.50 and t["category_bids"]["travel"] == 500.00
    assert t["tax"] == 138.07          # 102.90 + 35.175 -> 35.17 (round(float, 2), as the bid sheet)
    assert t["bid_total"] == round(466.20 + 1470.00 + 502.50 + 500.00 + 102.90 + 35.17, 2)


def test_rounding_method_follows_the_company_unless_the_project_sets_one(monkeypatch):
    import settings
    monkeypatch.setattr(settings, "get_settings", lambda: {"rounding_method": "sheet"})
    assert pricing.rounding_method(model()) == "sheet"
    assert pricing.rounding_method(model(rounding_method="per_line")) == "per_line"
    monkeypatch.setattr(settings, "get_settings", lambda: {})
    assert pricing.rounding_method(model()) == "per_line"


# ── margin without sales tax ──────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("rounding", ["per_line", "sheet"])
def test_margin_excluding_tax_is_the_margin_that_was_set(rounding):
    item("mat1", "Fictional tile", "sf", 1.0)
    m = model(material_margin_pct=100 / 3, tax_rate_pct=7, rounding_method=rounding,
              estimate_lines=[line("m", "mat1", 1000, "sf")])
    t = pricing.price_model(m, FEED)["totals"]
    assert t["margin_excl_tax_pct"] == 33.3 and t["blended_margin_pct"] > 33.3


# ── waste ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def tile_scope(waste):
    return ScopeItem(id="s", finish_tag="T-1", flooring_type="porcelain",
                     measure=Measure(area_sf=1000, tile_plan="figured", tile_net_sf=1000, tile_order_sf=1015,
                                     tile_order_pieces=254, tile_piece_sf=4.0, tile_pieces={"full": 200, "cut": 54, "corner": 0}),
                     buildup=[BuildupComponent(item="Fictional porcelain", role="finish", unit="sf", basis="area_sf",
                                               waste_pct=waste)])


def test_company_waste_above_the_layouts_cut_waste_is_ordered():
    m = model(scope_items=[tile_scope(0.10)])
    takeoff.run_takeoff(m)
    fin = next(ln for ln in m.estimate_lines if ln.role == "finish")
    assert fin.qty == 1100 and fin.waste_pct == 0.10
    assert any("more than the tile layout's 1.5% cut waste" in n for n in fin.notes)


def test_a_layout_cutting_more_than_the_waste_keeps_the_layout():
    m = model(scope_items=[tile_scope(0.01)])
    takeoff.run_takeoff(m)
    fin = next(ln for ln in m.estimate_lines if ln.role == "finish")
    assert fin.qty == 1015 and fin.waste_pct == 0


def test_a_measured_material_minted_under_another_trade_takes_the_company_waste(tmp_path, monkeypatch):
    import config
    import main
    import store
    import waste_rules
    from fastapi.testclient import TestClient
    from modules.estimator_guide import pipeline
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    (tmp_path / "projects/p1").mkdir(parents=True)
    (tmp_path / "projects/p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional", "status": "in_review"}))
    pipeline.save_model("p1", WorksheetModel(project_id="p1"))
    monkeypatch.setattr(waste_rules, "company_default_pct", lambda: 10.0)
    client = TestClient(main.app)
    area = client.post("/api/projects/p1/canvas/add-condition",
                       json={"tag": "T-9", "trade": "general", "measure_kind": "area", "product": "Fictional tile"})
    count = client.post("/api/projects/p1/canvas/add-condition",
                        json={"tag": "D-9", "trade": "general", "measure_kind": "count", "product": "Fictional door"})
    assert area.status_code == 200 and count.status_code == 200, area.text + count.text
    conds = {c["finish_tag"]: c for c in client.get("/api/projects/p1/canvas/annotations").json()["conditions"]}
    assert conds["T-9"]["buildup"][0]["waste_pct"] == 0.1 and conds["T-9"]["buildup"][0]["waste_src"] == "company"
    assert conds["D-9"]["buildup"][0]["waste_pct"] == 0


# ── import ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_price_list_headed_item_and_type_maps_itself():
    data = b"Item,Type,Unit,Unit Cost\nFictional membrane roll,Material,ROLL,100\nFictional install,Labor,SF,2\nFictional allowance,Other,LOT,50\n"
    first = costbook.preview("items", data, "fictional.csv")
    # the import screen pre-selects the suggested mapping; confirming it imports
    assert first["suggested_mapping"]["name"] == "Item" and first["suggested_mapping"]["category"] == "Type"
    preview = costbook.preview("items", data, "fictional.csv", mapping=first["suggested_mapping"])
    assert not preview["needs_mapping"]
    assert [(c["after"]["category"], c["after"]["taxable"]) for c in preview["diff"]] == \
        [("material", True), ("labor", True), ("other", True)]


# ── company settings: every company chooses; defaults are the common way ───────────────────────────────────────────

def test_the_company_tax_basis_and_rounding_are_settings_with_common_defaults():
    import settings
    s = settings.get_settings()
    assert s["tax_basis"] == "sell" and s["rounding_method"] == "per_line" and s["tile_waste_rule"] == "larger"
    settings.update_settings(tax_basis="cost_marked_up", rounding_method="sheet", tile_waste_rule="layout")
    s = settings.get_settings()
    assert (s["tax_basis"], s["rounding_method"], s["tile_waste_rule"]) == ("cost_marked_up", "sheet", "layout")
    settings.update_settings(tax_basis="guess", rounding_method="nearest")      # unknown choices are not saved
    assert settings.get_settings()["tax_basis"] == "cost_marked_up"


@pytest.mark.parametrize("basis,material,tax,total", [
    ("sell", 1530.00, 107.10, 1937.10),             # 1,000 x 1.02 x 1.5 = 1,530 ; 7% of it ; + labor 300
    ("cost_marked_up", 1637.10, 0, 1937.10),        # the same total, the tax inside the material price
    ("cost", 1530.00, 71.40, 1901.40),              # 7% of the 1,020 cost, not marked up
])
def test_the_company_tax_basis_prices_a_new_estimate(basis, material, tax, total):
    import settings
    settings.update_settings(default_labor_margin_pct=100 / 3, default_material_margin_pct=100 / 3,
                             default_freight_rate_pct=2, default_tax_rate_pct=7, default_round_to=0, tax_basis=basis)
    item("mat1", "Fictional tile", "sf", 1.0)
    item("lab1", "Fictional install", "sf", 2.0, category="labor")
    m = WorksheetModel(project_id="fictional",
                       estimate_lines=[line("m", "mat1", 1000, "sf"), line("l", "lab1", 100, "sf", role="labor")])
    t = pricing.price_model(m, FEED)["totals"]
    assert (t["hard_material_bid"], t["tax"], t["bid_total"]) == (material, tax, total)
    assert t["labor_bid"] == 300
    labels = [r["label"] for r in proposal_export.breakdown(t)]
    assert any(label.startswith("Sales tax") for label in labels) == (basis != "cost_marked_up")


def test_a_project_tax_basis_overrides_the_company():
    import settings
    settings.update_settings(tax_basis="cost")
    assert pricing.tax_basis(model()) == "cost" and pricing.tax_basis(model(tax_basis="sell")) == "sell"


def test_the_layout_only_rule_keeps_the_layout():
    import settings
    settings.update_settings(tile_waste_rule="layout")
    m = model(scope_items=[tile_scope(0.10)])
    takeoff.run_takeoff(m)
    assert next(ln for ln in m.estimate_lines if ln.role == "finish").qty == 1015


def test_the_setup_example_follows_the_chosen_tax_basis():
    import company_setup
    base = {"default_material_margin_pct": 100 / 3, "default_labor_margin_pct": 100 / 3, "default_tax_rate_pct": 6,
            "default_freight_rate_pct": 0, "default_round_to": 0}
    sell = company_setup.markup_example({"values": {**base, "tax_basis": "sell"}})
    cost = company_setup.markup_example({"values": {**base, "tax_basis": "cost"}})
    # 6,000 material + 4,000 labor at x1.5 = 15,000 ; tax 6% of the 9,000 material sell, or of the 6,000 cost
    assert sell["bid_total"] == 15540.00 and cost["bid_total"] == 15360.00
