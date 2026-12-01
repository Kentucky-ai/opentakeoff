"""Company references cannot reinterpret the unit of a saved general quantity."""
import costbook
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import ScopeItem, Measure, EstimateLine
from test_assembly_library import client


def seed(unit="sheet", qty=20, trade="drywall"):
    costbook.put("items", "ownedcost", {"name": "Fictional company cost", "unit": unit, "unit_cost": 10})
    model = pipeline.load_model("p1")
    model.scope_items = [ScopeItem(id="owned-scope", finish_tag="A-1", trade=trade, measure=Measure(wall_sf=139))]
    model.estimate_lines = [EstimateLine(id="owned-line", scope_item_ref="owned-scope", finish_tag="A-1",
        item="Fictional company cost", role="finish", unit="sheet", qty=qty, cost_item_ref="ownedcost")]
    pipeline.save_model("p1", model)


def test_changed_company_unit_leaves_saved_sheet_order_unpriced_and_unchanged(client):
    seed()
    before = pipeline.model_bytes("p1")
    first = client.post("/api/projects/p1/priced-estimate").json()
    assert first["lines"][0]["qty"] == 20 and first["lines"][0]["extended"] == 200
    costbook.put("items", "ownedcost", {"name": "Fictional company cost", "unit": "sf", "unit_cost": 10})
    changed = client.post("/api/projects/p1/priced-estimate").json()
    assert changed["lines"][0]["qty"] == 20 and changed["lines"][0]["unit"] == "sheet"
    assert changed["lines"][0]["unit_price"] is None
    assert changed["lines"][0]["matched_by"] == "costbook_unit_mismatch"
    assert changed["totals"]["unpriced"] == 1
    assert pipeline.model_bytes("p1") == before


def test_explicit_general_reference_converts_area_price_once_without_rewriting_quantity(client):
    seed(unit="sy", qty=900, trade="paint")
    costbook.put("items", "ownedcost", {"name": "Fictional company cost", "unit": "sy", "unit_cost": 27})
    model = pipeline.load_model("p1")
    model.estimate_lines[0].unit = "sf"
    pipeline.save_model("p1", model)
    before = pipeline.model_bytes("p1")
    result = client.post("/api/projects/p1/priced-estimate").json()
    assert result["lines"][0]["qty"] == 900
    assert result["lines"][0]["unit_price"] == 3 and result["lines"][0]["extended"] == 2700
    assert pipeline.model_bytes("p1") == before


def test_manual_quantity_path_is_recorded_without_recomputing_saved_order(client):
    seed()
    model = pipeline.load_model("p1")
    line = model.estimate_lines[0]
    line.recipe = "_manual"
    line.basis = "formula"
    line.base_qty = 17.375
    line.waste_pct = .1
    line.coverage = 1
    line.rationale = "139 net SF × two sides × two layers / 32 SF per stated board; waste and purchase rounding yield 20 sheets."
    pipeline.save_model("p1", model)
    before = pipeline.model_bytes("p1")
    result = client.post("/api/projects/p1/priced-estimate").json()
    assert result["lines"][0]["quantity_path"] == {"basis": "formula", "net_basis": 17.375,
        "waste_pct": .1, "coverage": 1, "purchase_quantity": 20, "purchase_unit": "sheet", "rationale": line.rationale}
    assert pipeline.model_bytes("p1") == before


def test_cost_code_edit_by_line_identity_does_not_modify_same_item_in_another_trade(client):
    seed()
    costbook.put("cost_codes", "ownedcode", {"name": "Fictional wall code", "code": "walls"})
    model = pipeline.load_model("p1")
    model.scope_items.append(ScopeItem(id="other-scope", finish_tag="A-1", trade="paint"))
    from modules.estimator_guide.model import BuildupComponent
    from modules.estimator_guide.engines.takeoff import run_takeoff
    for scope, qty in zip(model.scope_items, [20, 30]):
        scope.buildup = [BuildupComponent(key=scope.id, item="Fictional company cost", role="finish",
            unit="sheet", basis="manual", manual_qty=qty, cost_item_ref="ownedcost")]
    run_takeoff(model)
    own_id = next(line.id for line in model.estimate_lines if line.scope_item_ref == "owned-scope")
    other_id = next(line.id for line in model.estimate_lines if line.scope_item_ref == "other-scope")
    pipeline.save_model("p1", model)
    response = client.post("/api/projects/p1/edit", json={"target": "cost_code_override", "id": own_id,
        "base_rev": pipeline.load_model("p1").rev, "fields": {"cost_code": "ownedcode"}})
    response.raise_for_status()
    rows = {row["id"]: row for row in client.post("/api/projects/p1/priced-estimate").json()["lines"]}
    assert rows[own_id]["cost_code"] == "ownedcode"
    assert rows[other_id]["cost_code"] == ""


def test_forms_priced_per_sfca_take_the_measured_square_feet(client):
    """Concrete trade check 2026-11-21: wall forms priced per SFCA (square feet of contact area, how every concrete
    price list sells forming) took 1,200 SF of wall and left the line with no quantity, waiting on a "coverage" that
    does not exist: SFCA is square feet. The line orders 1,200 SF + 5 % waste = 1,260 SFCA at $1.85."""
    from modules.estimator_guide.model import BuildupComponent
    from modules.estimator_guide.engines.takeoff import norm_unit, run_takeoff
    from price_sources import _unit_factor
    assert norm_unit("SFCA") == "sf" and norm_unit("S.F.C.A.") == "sf" and _unit_factor("sfca", "sf") == 1.0
    costbook.put("items", "forms", {"name": "Fictional wall forms", "unit": "sfca", "unit_cost": 1.85})
    model = pipeline.load_model("p1")
    model.scope_items = [ScopeItem(id="forms-scope", finish_tag="FM-1", trade="concrete", measure=Measure(area_sf=1200))]
    model.scope_items[0].buildup = [BuildupComponent(key="forms", item="Fictional wall forms", role="finish", unit="sfca",
        basis="area_sf", waste_pct=.05, cost_item_ref="forms", cost_category="material")]
    run_takeoff(model)
    pipeline.save_model("p1", model)
    line = client.post("/api/projects/p1/priced-estimate").json()["lines"][0]
    assert line["qty"] == 1260 and line["unit_price"] == 1.85 and line["extended"] == 2331.0
    assert not line.get("needs_qty") and not line.get("coverage_needed")



def test_each_priced_items_with_waste_are_ordered_whole(client):
    """Concrete trade check 2026-11-21: 32 anchor bolts + 5 % waste ordered 33.6 EA. Each-priced items are bought whole;
    no waste, or a measured unit (SF, CY), keeps its exact quantity."""
    from modules.estimator_guide.model import BuildupComponent
    from modules.estimator_guide.engines.takeoff import run_takeoff
    costbook.put("items", "bolt", {"name": "Fictional anchor bolt", "unit": "ea", "unit_cost": 3.40})
    model = pipeline.load_model("p1")
    model.scope_items = [ScopeItem(id="b", finish_tag="AB-1", trade="concrete", measure=Measure(count=32)),
                         ScopeItem(id="n", finish_tag="AB-2", trade="concrete", measure=Measure(count=32)),
                         ScopeItem(id="s", finish_tag="VB-1", trade="concrete", measure=Measure(area_sf=1834.315))]
    model.scope_items[0].buildup = [BuildupComponent(key="b", item="Fictional anchor bolt", role="finish", unit="ea", basis="count",
                                                     waste_pct=.05, cost_item_ref="bolt", cost_category="material")]
    model.scope_items[1].buildup = [BuildupComponent(key="n", item="Fictional anchor bolt", role="finish", unit="ea", basis="count",
                                                     waste_pct=0, cost_item_ref="bolt", cost_category="material")]
    model.scope_items[2].buildup = [BuildupComponent(key="s", item="Fictional vapor retarder", role="finish", unit="sf", basis="area_sf",
                                                     waste_pct=.05, cost_category="material")]
    run_takeoff(model)
    qty = {line.scope_item_ref: line.qty for line in model.estimate_lines}
    assert qty == {"b": 34.0, "n": 32.0, "s": 1926.03}
