"""Labor per unit typed on a takeoff material line (live test 2026-12-14 #37): the line had no labor field, so a
condition priced from a material-only build-up could take no labor in the estimate. The labor is a labor rate scoped to
the condition and named for the material (labor_rate_overrides, the key the grid's labor cell writes); the estimate
carries it as a labor line beside the material. Fictional data."""
import pricing as pricing_mod
from modules.estimator_guide.model import EstimateLine, Measure, ScopeItem, WorksheetModel

PRICING = {"source": "test-feed", "stub": False, "currency": "USD", "flat": None, "items": {}, "by_role": {}, "note": ""}


def _model():
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="FL-1", measure=Measure(area_sf=200.0))]
    m.estimate_lines = [EstimateLine(id="EL1", item="Fictional sheet vinyl", role="finish", unit="sf", qty=200.0,
                                     finish_tag="FL-1", scope_item_ref="s1")]
    m.finish_price_overrides = {"fl-1 :: fictional sheet vinyl": 4.5}
    return m


def _labor(priced):
    return [l for l in priced["lines"] if l["role"] == "labor"]


def test_no_labor_rate_no_labor_line():
    priced = pricing_mod.price_model(_model(), PRICING)
    assert _labor(priced) == [] and priced["totals"]["labor_cost"] == 0


def test_a_labor_rate_on_the_material_line_prices_a_labor_line_beside_it():
    m = _model()
    m.labor_rate_overrides = {pricing_mod.scoped_price_key("FL-1", "Fictional sheet vinyl"): 1.25}
    priced = pricing_mod.price_model(m, PRICING)
    (labor,) = _labor(priced)
    assert labor["id"] == "EL1" + pricing_mod.LINE_LABOR_SUFFIX
    assert labor["item"] == "Fictional sheet vinyl" and labor["finish_tag"] == "FL-1" and labor["unit"] == "sf"
    assert labor["qty"] == 200.0 and labor["unit_price"] == 1.25 and labor["extended"] == 250.0
    assert labor["matched_by"] == "override" and labor["cost_category"] == "labor"
    material = next(l for l in priced["lines"] if l["id"] == "EL1")
    assert labor["labor_of"] == material["line_key"], "the grid writes this line's labor through its material line"
    assert labor["line_key"] != material["line_key"], "its own review mark"
    assert priced["totals"]["labor_cost"] == 250.0 and priced["totals"]["material_cost"] == 900.0


def test_the_labor_follows_a_quantity_typed_over_the_material():
    m = _model()
    m.labor_rate_overrides = {pricing_mod.scoped_price_key("FL-1", "Fictional sheet vinyl"): 2.0}
    m.line_overrides = {pricing_mod.line_key(m.estimate_lines[0]): {"qty": 150.0}}
    (labor,) = _labor(pricing_mod.price_model(m, PRICING))
    assert labor["qty"] == 150.0 and labor["extended"] == 300.0


def test_a_condition_with_its_own_labor_line_is_left_alone():
    m = _model()
    m.estimate_lines.append(EstimateLine(id="EL2", item="Fictional sheet vinyl", role="labor", unit="sf", qty=200.0,
                                         finish_tag="FL-1", scope_item_ref="s1"))
    m.labor_rate_overrides = {pricing_mod.scoped_price_key("FL-1", "Fictional sheet vinyl"): 1.0}
    labor = _labor(pricing_mod.price_model(m, PRICING))
    assert [l["id"] for l in labor] == ["EL2"], "its own labor line takes the rate; no second one"
    assert labor[0]["extended"] == 200.0
    # a labor line under another name ("Install labor") is the condition's labor too: no second labor line
    m.estimate_lines[1] = m.estimate_lines[1].model_copy(update={"item": "Fictional install labor"})
    assert [l["id"] for l in _labor(pricing_mod.price_model(m, PRICING))] == ["EL2"]


def test_another_conditions_rate_does_not_add_labor_here():
    m = _model()
    m.labor_rate_overrides = {pricing_mod.scoped_price_key("FL-2", "Fictional sheet vinyl"): 1.0, "fictional sheet vinyl": 3.0}
    assert _labor(pricing_mod.price_model(m, PRICING)) == [], "only a rate scoped to this condition and named for this material"


def test_the_grid_labor_cell_write_lands_on_the_key_the_pricer_reads():
    """The labor cell writes labor_override {label: the material's item, rate, finish_tags: [its tag]} (EstimateTab
    onRate); that is the scoped key line_labor_rows reads, and 0 clears it (the labor line goes)."""
    from modules.estimator_guide import pipeline
    m = _model()
    f = {"label": "Fictional sheet vinyl", "rate": 1.25, "finish_tags": ["FL-1"]}
    assert pipeline.price_override_items(m, f, "rate", labor=True) == [(pricing_mod.scoped_price_key("FL-1", "Fictional sheet vinyl"), 1.25)]
    pipeline._dispatch_decision(m, {"target": "labor_override", "fields": f})
    assert [l["extended"] for l in _labor(pricing_mod.price_model(m, PRICING))] == [250.0]
    pipeline._dispatch_decision(m, {"target": "labor_override", "fields": {**f, "rate": 0}})
    assert _labor(pricing_mod.price_model(m, PRICING)) == [], "cleared: the labor line goes"
