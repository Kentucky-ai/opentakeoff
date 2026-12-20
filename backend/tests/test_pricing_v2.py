"""Independent hand-calculated v2 examples and legacy-stack parity."""
import json
from pathlib import Path

import pytest

import costbook
import pricing
import settings
from modules.estimator_guide.model import EstimateLine, WorksheetModel

FIXTURES = json.loads((Path(__file__).parent / "fixtures/pricing_golden.json").read_text())


@pytest.mark.parametrize("fixture", FIXTURES, ids=lambda row: row["name"])
def test_legacy_stack_parity(fixture, monkeypatch):
    monkeypatch.setattr(settings, "get_settings", lambda: dict(fixture["settings"]))
    model = WorksheetModel.model_validate(fixture["model"])
    out = pricing.price_model(model, fixture["pricing"], alternates=False)
    roles = out["totals"]["by_role"]
    grand = sum(roles.values())
    legacy = pricing._legacy_rollup(model, roles, grand)
    stack = pricing._stack_rollup(model, {"labor": roles.get("labor", 0), "material": grand - roles.get("labor", 0)}, pricing.LEGACY_STACK(model))
    for key, value in legacy.items():
        assert stack[key] == value, (key, stack[key], value)


def model(**kw):
    return WorksheetModel(project_id="p", labor_margin_pct=0, material_margin_pct=0,
                          tax_rate_pct=0, freight_rate_pct=0, **kw)


def test_costbook_precedence_and_aliases():
    costbook.put("items", "paint", {"name": "Paint", "aliases": ["Coating"], "code": "P", "unit": "gal", "unit_cost": 5})
    m = model(estimate_lines=[EstimateLine(id="1", item="Coating", role="finish", unit="gal", qty=10)])
    assert pricing.price_model(m, pricing.STUB)["totals"]["material_cost"] == 50
    assert pricing.price_model(m, {"source": "test", "items": {"coating": 7}})["totals"]["material_cost"] == 70
    m.estimate_lines[0].cost_item_ref = "paint"
    assert pricing.price_model(m, {"source": "test", "items": {"coating": 7}})["totals"]["material_cost"] == 50
    m.finish_price_overrides = {"coating": 9}
    assert pricing.price_model(m, pricing.STUB)["totals"]["material_cost"] == 90


def test_crew_productivity_hours_and_override():
    costbook.put("labor_classes", "lab", {"name": "Installer", "base_wage": 20, "burden_pct": 25, "fringe": 2})
    costbook.put("crews", "crew", {"name": "Two installers", "members": [{"labor_class_id": "lab", "count": 2}]})
    costbook.put("productivity", "prod", {"name": "Install", "labor_label": "Widget labor", "crew_id": "crew", "units_per_hour": 25})
    m = model(estimate_lines=[EstimateLine(id="1", item="Widget labor", role="labor", unit="sf", qty=100)])
    out = pricing.price_model(m, pricing.STUB)
    assert out["lines"][0]["hours"] == 4 and out["lines"][0]["crew_rate"] == 54
    assert out["totals"]["labor_cost"] == 216 and out["totals"]["crew_days"] == .5
    m.labor_rate_overrides = {"widget labor": 3}
    assert pricing.price_model(m, pricing.STUB)["totals"]["labor_cost"] == 300


def test_equipment_profit_escalation_and_tax_by_category():
    costbook.put("taxes", "sales", {"name": "Fictional tax", "rate_pct": 10, "basis": "cost", "categories": ["material"]})
    m = model(profit_pct=10, escalation_pct=10, equipment_margin_pct=20, tax_jurisdiction="sales", estimate_lines=[
        EstimateLine(id="L", item="Labor", role="labor", qty=100),
        EstimateLine(id="M", item="Material", role="finish", qty=100),
        EstimateLine(id="E", item="Equipment", role="equipment", cost_category="equipment", qty=100)])
    out = pricing.price_model(m, pricing.STUB)["totals"]
    # Costs 110 each; equipment sell 110/.8=137.50; material cost tax=11;
    # profit (110+110+137.50+11)*.1=36.85.
    assert out["cost"] == 330 and out["tax"] == 11 and out["profit"] == 36.85
    assert out["bid_total"] == 405.35
    assert out["by_category"]["equipment"] == 100


def test_non_taxable_item_and_selected_subcontract_quote():
    costbook.put("items", "mat", {"name": "Material", "unit_cost": 10, "unit": "ea", "taxable": False})
    m = model(estimate_lines=[EstimateLine(id="M", item="Material", role="finish", unit="ea", qty=10)], subcontract_quotes=[
        {"id": "q1", "package": "Package", "vendor": "Fictional A", "amount": 50, "selected": True},
        {"id": "q2", "package": "Package", "vendor": "Fictional B", "amount": 70, "selected": False}])
    m.tax_rate_pct = 10
    result = pricing.price_model(m, pricing.STUB)
    assert result["totals"]["tax"] == 0 and result["totals"]["bid_total"] == 150
    assert result["totals"]["by_category"]["subcontract"] == 50
    assert next(l for l in result["lines"] if l["role"] == "subcontract")["vendor"] == "Fictional A"


def test_project_material_prices_reach_the_bid(tmp_path, monkeypatch):
    import store
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "project.json").write_text(json.dumps({"id": "p", "materials": [{"name": "Glue", "unit": "gal", "price": 5}]}))
    m = model(estimate_lines=[EstimateLine(id="M", item="Glue", role="adhesive", unit="gal", qty=10)])
    result = pricing.price_model(m, pricing.STUB)
    assert result["totals"]["material_cost"] == 50 and result["lines"][0]["matched_by"] == "project_material"


def test_advanced_bidsheet_and_proposal_totals_match(tmp_path):
    import bidsheet_export
    import openpyxl
    import proposal_export
    m = model(profit_pct=10, estimate_lines=[EstimateLine(id="L", item="Labor", role="labor", qty=100)])
    priced = pricing.price_model(m, pricing.STUB)
    ctx = proposal_export.build_context(m, {}, {}, priced)
    assert ctx["totals"]["bid_total"] == 110
    assert sum(amount for _, amount in proposal_export._breakdown_rows(ctx["totals"])) == 110
    out = tmp_path / "bid.xlsx"
    bidsheet_export.export(m, str(out), pricing=pricing.STUB)
    workbook = openpyxl.load_workbook(out, data_only=True)
    assert workbook["Bid Sheet"]["H6"].value == 110
    assert workbook["Pricing calculation"].cell(len(priced["totals"]["markup_steps"]) + 2, 5).value == 110


def test_equipment_billing_rates_price_standalone_lines():
    costbook.put("equipment", "lift", {"name": "Fictional lift", "rate": 80, "period": "day"})
    m = model(equipment_margin_pct=20, estimate_lines=[EstimateLine(id="E", item="Fictional lift", role="equipment", unit="day", qty=2)])
    out = pricing.price_model(m, pricing.STUB)
    assert out["lines"][0]["matched_by"] == "equipment_rate"
    assert out["totals"]["by_category"]["equipment"] == 160
    assert out["totals"]["bid_total"] == 200
    m.estimate_lines[0].unit = "hr"
    m.estimate_lines[0].cost_item_ref = "lift"
    assert pricing.price_model(m, pricing.STUB)["lines"][0]["unit_price"] == 10


def test_profit_alternate_and_proposal_are_the_same_bid():
    from modules.estimator_guide.model import EstimateAddon, BidAlternate
    import proposal_export
    m = model(profit_pct=10, estimate_lines=[EstimateLine(id="L", item="Labor", role="labor", qty=100)],
              alternates=[BidAlternate(id="alt", label="ALT 1")],
              addons=[EstimateAddon(id="extra", name="Extra labor", qty=1, unit_cost=50, alternate="alt")])
    out = pricing.price_model(m, pricing.STUB)
    assert out["totals"]["bid_total"] == 110
    assert out["alternates"][0]["total"] == 55
    assert sum(amount for _, amount in proposal_export._breakdown_rows(out["totals"])) == 110


def test_unselected_subcontract_package_is_not_silently_omitted():
    import readiness
    from modules.estimator_guide.model import ScopeItem
    m = model(scope_items=[ScopeItem(id="s")], subcontract_quotes=[{"id": "q", "package": "Package", "vendor": "Fictional", "amount": 50, "selected": False}])
    out = pricing.price_model(m, pricing.STUB)
    assert out["totals"]["unpriced"] == 1
    assert out["lines"][0]["matched_by"] == "subcontract_unselected"
    assert any(c["key"] == "unpriced" and c["status"] == "block" for c in readiness.compute(m, pricing=out)["checks"])


def test_builtin_bidsheet_prints_profit_so_its_rows_add_up(tmp_path):
    """Concrete trade check 2026-11-21: the built-in bid sheet had no Profit row; on a bid with profit its Subtotal was
    the full bid while the rows above it (labor and material bids, tax, overhead) summed to the bid without profit."""
    import bidsheet_export
    import openpyxl
    m = model(profit_pct=10, estimate_lines=[EstimateLine(id="L", item="Labor", role="labor", qty=100)])
    out = tmp_path / "bid.xlsx"
    bidsheet_export.export(m, str(out), pricing=pricing.STUB)
    sheet = openpyxl.load_workbook(out, data_only=True)["Bid Sheet"]
    rows = {sheet.cell(r, 5).value: (sheet.cell(r, 7).value, sheet.cell(r, 8).value) for r in range(1, sheet.max_row + 1)}
    assert rows["Profit"] == (0.1, 10)
    added = sum(rows[k][1] or 0 for k in ("Labor bid (margin)", "Material bid (margin)", "Travel", "Sales tax (on materials)",
                                          "Overhead (on direct cost)", "Contingency (on direct cost)", "Profit", "Bond"))
    assert round(added, 2) == rows["Subtotal"][1] == rows["BID TOTAL"][1] == 110


def test_proposal_scope_names_each_condition_by_its_item_not_the_trade():
    """Concrete trade check 2026-11-21: with no finish schedule, every scope bullet of a concrete bid read
    "GRC-020 Concrete", "FORM-PIT Concrete" ... The condition's own item names the work."""
    import proposal_export
    from modules.estimator_guide.model import ScopeItem, Measure
    m = model(scope_items=[ScopeItem(id="v", finish_tag="GRC-020", trade="concrete", measure=Measure(area_sf=1834.3)),
                           ScopeItem(id="c", finish_tag="CT-1", trade="concrete", measure=Measure(area_sf=100))],
              estimate_lines=[EstimateLine(id="L1", scope_item_ref="v", finish_tag="GRC-020", item="Vapor retarder 10 mil",
                                           role="finish", unit="sf", qty=1926.03),
                              EstimateLine(id="L2", scope_item_ref="c", finish_tag="CT-1", item="CT-1", role="finish", unit="sf", qty=100)])
    priced = pricing.price_model(m, pricing.STUB)
    ctx = proposal_export.build_context(m, {}, {}, priced)
    scope = ctx["scope_by_tag"]
    assert scope[0].startswith("Vapor retarder 10 mil") and "Concrete" not in scope[0]
    # a line named only by its tag names nothing: the condition is left out, never printed as its trade's name
    # (tester 2026-12-15: "General", "Doors" as inclusions), and the pre-flight says why (R8: never the tag either)
    assert len(scope) == 1 and not any(x.startswith(("Concrete", "CT-1")) for x in scope)
    assert next(i for i in ctx["issues"] if i["key"] == "unnamed_scope")["items"] == ["CT-1"]
