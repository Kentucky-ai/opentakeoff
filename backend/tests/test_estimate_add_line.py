"""Estimate › Add line (fix round F1, 2026-10-31: "How can people even see an estimate or build one there?").

A line typed or picked from the cost library in the estimate grid is an EstimateAddon, now carrying the trade it was
added under, so it prices and groups with that trade; and an empty project (nothing measured yet) can start its
estimate by adding lines — the first one creates the estimate, as inclusions already did. The canvas chip asks
priced-estimate?optional=1 and gets an answer, not a 404, before anything is measured.
"""
import json

import pytest
from fastapi.testclient import TestClient

import main
import store
from modules.estimator_guide import pipeline


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional project", "status": "in_review",
        "work_packages": [{"id": "roofing", "label": "Roofing", "trade": "roofing"}]}))
    return TestClient(main.app)


def test_an_empty_project_answers_optional_reads_and_starts_its_estimate_with_a_typed_line(client):
    assert client.get("/api/projects/p1/priced-estimate").status_code == 404
    empty = client.get("/api/projects/p1/priced-estimate?optional=1")
    assert empty.status_code == 200 and empty.json()["no_estimate"] is True
    assert client.get("/api/projects/nope/priced-estimate?optional=1").status_code == 404
    r = client.post("/api/projects/p1/edit", json={"target": "addon_add", "id": "L1", "fields": {
        "name": "Fictional walk pads", "qty": 12, "unit": "ea", "unit_cost": 18.5, "section": "material", "work_package_id": "roofing"}})
    assert r.status_code == 200, r.text
    model = pipeline.load_model("p1")
    assert model.addons[0].work_package_id == "roofing"
    priced = client.get("/api/projects/p1/priced-estimate").json()
    line = next(l for l in priced["lines"] if l["id"] == "ADD-L1")
    assert line["work_package_id"] == "roofing" and line["extended"] == 222.0 and line["cost_category"] == "material"
    # an update keeps the trade; editing qty and cost from the grid reprices the line
    client.post("/api/projects/p1/edit", json={"target": "addon_update", "id": "L1", "fields": {"qty": 10}})
    priced = client.get("/api/projects/p1/priced-estimate").json()
    line = next(l for l in priced["lines"] if l["id"] == "ADD-L1")
    assert line["work_package_id"] == "roofing" and line["extended"] == 185.0


def test_a_project_line_without_a_trade_stays_a_project_cost(client):
    client.post("/api/projects/p1/edit", json={"target": "addon_add", "id": "L2", "fields": {"name": "Supervision", "qty": 2, "unit": "day", "unit_cost": 400, "section": "labor"}})
    line = next(l for l in client.get("/api/projects/p1/priced-estimate").json()["lines"] if l["id"] == "ADD-L2")
    assert "work_package_id" not in line or not line["work_package_id"]


# ── e2e round 2, P1-4: a library pick keeps its code, its waste and its labor ─────────────────────────────────────

def test_a_library_pick_keeps_its_code_waste_and_labor_as_a_sub_line(client):
    r = client.post("/api/projects/p1/edit", json={"target": "addon_add", "id": "L3", "fields": {
        "name": "Fictional drip edge", "qty": 100, "unit": "lf", "unit_cost": 1.2, "section": "material", "work_package_id": "roofing",
        "code": "R-110", "cost_item_ref": "item-m", "waste_pct": 0.05,
        "with_labor": True, "labor_unit_cost": 0.85, "labor_hours_per_unit": 0.02, "labor_cost_item_ref": "item-l"}})
    assert r.status_code == 200, r.text
    priced = client.get("/api/projects/p1/priced-estimate").json()
    mat = next(l for l in priced["lines"] if l["id"] == "ADD-L3")
    lab = next(l for l in priced["lines"] if l["id"] == "ADD-L3-labor")
    # the material is bought with the item's 5% waste: 100 lf net → 105 lf at $1.20
    assert (mat["qty"], mat["unit_price"], mat["extended"], mat["base_qty"], mat["waste_pct"]) == (105.0, 1.2, 126.0, 100.0, 0.05)
    assert mat["code"] == "R-110" and mat["cost_item_ref"] == "item-m" and mat["cost_category"] == "material"
    assert (mat["addon_id"], mat["addon_part"]) == ("L3", "item")
    # its labor rides along on the net quantity, with the item's install hours
    assert (lab["qty"], lab["unit_price"], lab["extended"], lab["hours"], lab["cost_category"], lab["role"]) == (100.0, 0.85, 85.0, 2.0, "labor", "labor")
    assert (lab["addon_id"], lab["addon_part"], lab["code"], lab["item"]) == ("L3", "labor", "R-110", "Fictional drip edge")
    assert priced["totals"]["by_category"]["material"] == 126.0 and priced["totals"]["by_category"]["labor"] == 85.0
    assert priced["totals"]["labor_hours"] == 2.0
    # the grid edits the item's one net quantity; the labor rate edits the sub-line
    client.post("/api/projects/p1/edit", json={"target": "addon_update", "id": "L3", "fields": {"qty": 40, "labor_unit_cost": 1}})
    by = {l["id"]: l for l in client.get("/api/projects/p1/priced-estimate").json()["lines"]}
    assert (by["ADD-L3"]["qty"], by["ADD-L3"]["extended"]) == (42.0, 50.4)
    assert (by["ADD-L3-labor"]["qty"], by["ADD-L3-labor"]["extended"], by["ADD-L3-labor"]["hours"]) == (40.0, 40.0, 0.8)
    # unpriced labor still shows, as a question, never a zero
    client.post("/api/projects/p1/edit", json={"target": "addon_update", "id": "L3", "fields": {"labor_unit_cost": None}})
    lab = next(l for l in client.get("/api/projects/p1/priced-estimate").json()["lines"] if l["id"] == "ADD-L3-labor")
    assert lab["extended"] is None and lab["matched_by"] == "addon_unpriced"


def test_material_only_and_labor_only_picks_and_typed_lines_price_as_before(client):
    client.post("/api/projects/p1/edit", json={"target": "addon_add", "id": "M", "fields": {
        "name": "Fictional drip edge", "qty": 10, "unit": "lf", "unit_cost": 1.2, "section": "material", "code": "R-110", "waste_pct": 0.05}})
    client.post("/api/projects/p1/edit", json={"target": "addon_add", "id": "W", "fields": {
        "name": "Fictional drip edge", "qty": 10, "unit": "lf", "unit_cost": 0.85, "section": "labor", "code": "R-110", "hours_per_unit": 0.02, "waste_pct": 0.05}})
    client.post("/api/projects/p1/edit", json={"target": "addon_add", "id": "T", "fields": {"name": "Fictional crane", "qty": 1, "unit": "ls", "unit_cost": 1850, "section": "equipment"}})
    by = {l["id"]: l for l in client.get("/api/projects/p1/priced-estimate").json()["lines"]}
    assert "ADD-M-labor" not in by and "ADD-W-labor" not in by
    assert (by["ADD-M"]["qty"], by["ADD-M"]["extended"]) == (10.5, 12.6)
    assert (by["ADD-W"]["qty"], by["ADD-W"]["extended"], by["ADD-W"]["hours"]) == (10.0, 8.5, 0.2), "labor is never bought with waste"
    typed = by["ADD-T"]
    assert (typed["qty"], typed["extended"]) == (1.0, 1850.0)
    assert not any(k in typed for k in ("code", "waste_pct", "base_qty", "cost_item_ref"))
    # a typed add-on saves exactly the fields it always did
    saved = pipeline.load_model("p1").addons[2].model_dump()
    assert not any(k in saved for k in ("code", "waste_pct", "with_labor", "labor_unit_cost", "hours_per_unit", "cost_item_ref"))


@pytest.mark.parametrize("bad", [{"waste_pct": -0.1}, {"labor_unit_cost": "abc"}, {"labor_hours_per_unit": -1}])
def test_library_pick_numbers_are_checked(client, bad):
    r = client.post("/api/projects/p1/edit", json={"target": "addon_add", "id": "B", "fields": {"name": "Fictional bad", "qty": 1, **bad}})
    assert r.status_code == 400, bad


def test_a_typed_labor_rate_keeps_the_library_items_install_hours():
    # e2e round 2: pricing R-130's labor directly dropped the library's 1.5 h/ea
    import costbook
    import pricing
    from modules.estimator_guide.model import EstimateLine, WorksheetModel
    costbook.put("items", "drainlabor", {"name": "Fictional roof drain", "category": "labor", "unit": "ea", "unit_cost": None, "hours_per_unit": 1.5})
    line = EstimateLine(id="L", item="Fictional roof drain", role="labor", unit="ea", qty=4, cost_item_ref="drainlabor")
    m = WorksheetModel(project_id="p", estimate_lines=[line], labor_rate_overrides={"fictional roof drain": 95.0})
    out = pricing.price_model(m, pricing.STUB)
    priced = out["lines"][0]
    assert priced["matched_by"] == "override" and priced["extended"] == 380.0
    assert priced["hours"] == 6.0 and out["totals"]["labor_hours"] == 6.0


# ── R10: a blank quantity is never 1, and a price on a line with no quantity is kept ─────────────────────────────────

def test_a_typed_line_with_no_quantity_needs_one_and_prices_nothing(client):
    """R10 (fictional): Add line with the quantity left blank saved 1 and priced the line. It stays blank: the saved add-on
    has no quantity, its line reads "needs a quantity" and adds nothing to the bid; a lump sum is still one."""
    r = client.post("/api/projects/p1/edit", json={"target": "addon_add", "id": "Q1", "fields": {
        "name": "Fictional curb adapters", "qty": None, "unit": "ea", "unit_cost": 25, "section": "material"}})
    assert r.status_code == 200, r.text
    saved = next(a for a in pipeline.load_model("p1").addons if a.id == "Q1")
    assert saved.qty is None and saved.unit_cost == 25
    priced = client.get("/api/projects/p1/priced-estimate").json()
    line = next(l for l in priced["lines"] if l["id"] == "ADD-Q1")
    assert line["qty"] is None and line["needs_qty"] is True and line["extended"] is None and line["unit_price"] == 25
    assert priced["totals"]["bid_total"] == 0
    # typing the quantity prices it
    client.post("/api/projects/p1/edit", json={"target": "addon_update", "id": "Q1", "fields": {"qty": 4}})
    line = next(l for l in client.get("/api/projects/p1/priced-estimate").json()["lines"] if l["id"] == "ADD-Q1")
    assert line["needs_qty"] is False and line["extended"] == 100.0
    # a lump sum with no quantity is one of it, as before
    client.post("/api/projects/p1/edit", json={"target": "addon_add", "id": "Q2", "fields": {
        "name": "Fictional mobilization", "unit": "ls", "unit_cost": 300, "section": "other"}})
    line = next(l for l in client.get("/api/projects/p1/priced-estimate").json()["lines"] if l["id"] == "ADD-Q2")
    assert line["needs_qty"] is False and line["extended"] == 300.0


def test_a_price_typed_on_a_takeoff_line_with_no_quantity_is_saved_and_survives_a_resend(tmp_path, monkeypatch):
    """R10 (fictional): a price typed on a takeoff line with no quantity (a primer row bought by hand, nothing measured
    for it; a line whose quantity is 0) is the person's price: it is in the saved model, prices the line after a reload
    and after the canvas sends again, and waits for the quantity."""
    from conftest import put_ann
    from modules.estimator_guide.model import WorksheetModel
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p2").mkdir()
    (tmp_path / "p2/project.json").write_text(json.dumps({"id": "p2", "name": "Fictional suite"}))
    pipeline.save_model("p2", WorksheetModel(project_id="p2"))
    c = TestClient(main.app)
    cond = {"id": "c1", "finish_tag": "P-1", "trade": "general", "measure_kind": "area", "params": {}, "color": "#336699",
            "buildup": [{"key": "b1", "item": "Fictional paint", "role": "finish", "unit": "sf", "waste_pct": 0},
                        {"key": "b2", "item": "Fictional primer", "role": "primer", "unit": "gal", "basis": "manual"}]}
    shapes = [{"id": "s1", "condition_id": "c1", "measure_role": "floor_area", "computed": {"area_sf": 400, "perimeter_lf": 80},
               "origin": {"reviewed": True}}]
    assert put_ann(c, {"conditions": [cond], "shapes": shapes}, project_id="p2").status_code == 200
    c.post("/api/projects/p2/canvas/commit", json={"fingerprints": {"c1": "fp1"}})
    primer = next(l for l in c.get("/api/projects/p2/priced-estimate").json()["lines"] if l["item"] == "Fictional primer")
    assert primer["qty"] is None and primer["needs_qty"]
    r = c.post("/api/projects/p2/edit", json={"target": "finish_price", "fields": {"label": "Fictional primer", "price": 31.5}})
    assert r.status_code == 200, r.text
    assert pipeline.load_model("p2").finish_price_overrides.get("fictional primer") == 31.5
    c.post("/api/projects/p2/canvas/commit", json={"fingerprints": {"c1": "fp2"}})     # the canvas sends again
    assert pipeline.load_model("p2").finish_price_overrides.get("fictional primer") == 31.5
    primer = next(l for l in c.get("/api/projects/p2/priced-estimate").json()["lines"] if l["item"] == "Fictional primer")
    assert primer["unit_price"] == 31.5 and primer["matched_by"] == "override" and primer["extended"] is None
    # a quantity typed over it (0, then 3) keeps the price
    key = primer["line_key"]
    c.post("/api/projects/p2/edit", json={"target": "line_override", "id": key, "fields": {"qty": 0}})
    primer = next(l for l in c.get("/api/projects/p2/priced-estimate").json()["lines"] if l["item"] == "Fictional primer")
    assert primer["unit_price"] == 31.5 and primer["qty"] == 0
    c.post("/api/projects/p2/edit", json={"target": "line_override", "id": key, "fields": {"qty": 3}})
    primer = next(l for l in c.get("/api/projects/p2/priced-estimate").json()["lines"] if l["item"] == "Fictional primer")
    assert primer["unit_price"] == 31.5 and primer["extended"] == 94.5
