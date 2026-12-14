"""Distinct generic cost and productivity rows keep their own frozen rates."""
import json

import pytest
from fastapi.testclient import TestClient

import change_orders
import costbook
import estimate_diff
import main
import pricing
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import takeoff
from modules.estimator_guide.model import BuildupComponent, EstimateLine, Measure, ScopeItem, WorksheetModel


def model(qty_a=1, qty_b=1, *, second=True):
    components = [BuildupComponent(item="Fictional component", role="finish", unit="gal", basis="manual",
                                  basis_qty=qty_a, cost_item_ref="a")]
    if second:
        components.append(BuildupComponent(item="Fictional component", role="finish", unit="gal", basis="manual",
                                          basis_qty=qty_b, cost_item_ref="b"))
    value = WorksheetModel(project_id="p1", labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0,
                           freight_rate_pct=0, scope_items=[ScopeItem(id="s", finish_tag="P-1", trade="paint",
                               measure=Measure(count=1, params={"height_ft": qty_a}), buildup=components)])
    return takeoff.run_takeoff(value)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional", "status": "in_review"}))
    costbook.put("items", "a", {"name": "Fictional A", "unit": "gal", "unit_cost": 5})
    costbook.put("items", "b", {"name": "Fictional B", "unit": "gal", "unit_cost": 10})
    return TestClient(main.app)


def freeze(client, value):
    pipeline.save_model("p1", value)
    response = client.post("/api/projects/p1/status", json={"status": "submitted"})
    assert response.status_code == 200, response.text
    store.update_project("p1", status="won", award={"total": 15})


def approve(client, value):
    for status in ("submitted", "approved"):
        response = client.post(f"/api/projects/p1/change-orders/{value['id']}/status", json={"status": status, "revision": value["revision"]})
        assert response.status_code == 200, response.text
        value = response.json()
    return value


def create(client):
    response = client.post("/api/projects/p1/change-orders", json={"from_takeoff": True})
    assert response.status_code == 200, response.text
    return response.json()


def nothing_left(client):
    """Everything is already approved: the takeoff change is refused and no empty draft is written (research plan 0.1,
    B58; these tests used to assert an empty order was created)."""
    before = len(client.get("/api/projects/p1/change-orders").json()["orders"])
    response = client.post("/api/projects/p1/change-orders", json={"from_takeoff": True})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "nothing_changed", response.text
    assert len(client.get("/api/projects/p1/change-orders").json()["orders"]) == before
    return True


def test_frozen_rates_and_approved_deltas_are_separate_for_identical_labels(client):
    freeze(client, model())
    pipeline.save_model("p1", model(2, 1))
    costbook.put("items", "a", {"name": "Fictional A", "unit": "gal", "unit_cost": 50})
    costbook.put("items", "b", {"name": "Fictional B", "unit": "gal", "unit_cost": 100})
    first = create(client)
    assert len(first["lines"]) == 1
    assert first["lines"][0]["qty"] == "1.0" and first["lines"][0]["unit_cost"] == "5.0"
    assert first["totals"]["total"] == "5.00"
    assert first["lines"][0]["origin"]["key"][6] == "a"
    approve(client, first)
    assert nothing_left(client)
    pipeline.save_model("p1", model(3, 3))
    second = create(client)
    assert {(line["origin"]["key"][6], line["qty"], line["unit_cost"]) for line in second["lines"]} == {("a", "1.0", "5.0"), ("b", "2.0", "10.0")}
    assert second["totals"]["total"] == "25.00"


def test_parameter_changes_are_visible_even_when_the_quote_quantity_is_unchanged(client):
    before, after = model(), model()
    after.scope_items[0].measure.params["height_ft"] = 10
    diff = estimate_diff.compare(before, after, pricing.price_model(before), pricing.price_model(after))
    assert diff["lines"] == []
    assert diff["measures"] == [{"scope_item_id": "s", "finish_tag": "P-1", "measure": "params.height_ft", "before": 1, "after": 10, "delta": 9}]


def test_productivity_references_are_distinct_but_flooring_identity_stays_legacy():
    value = WorksheetModel(project_id="p1", scope_items=[ScopeItem(id="s", trade="paint")], estimate_lines=[
        EstimateLine(id="a", scope_item_ref="s", item="Same labor", role="labor", unit="sf", qty=10, productivity_ref="coat"),
        EstimateLine(id="b", scope_item_ref="s", item="Same labor", role="labor", unit="sf", qty=20, productivity_ref="prime")])
    priced = {"lines": [{"id": "a", "scope_item_ref": "s", "item": "Same labor", "role": "labor", "unit": "sf", "qty": 10, "unit_price": 2, "extended": 20},
                        {"id": "b", "scope_item_ref": "s", "item": "Same labor", "role": "labor", "unit": "sf", "qty": 20, "unit_price": 3, "extended": 60}]}
    grouped = estimate_diff._group(priced, value)
    assert len(grouped) == 2 and {row["unit_price"] for row in grouped.values()} == {2, 3}
    value.scope_items[0].trade = ""
    legacy = estimate_diff._group(priced, value)
    assert list(legacy) == [("s", "Same labor", "labor", "sf", "")]


def test_unique_old_generic_origin_deducts_approved_quantity(client):
    freeze(client, model(second=False))
    pipeline.save_model("p1", model(2, second=False))
    first = create(client)
    path = change_orders._path("p1", first["id"])
    old = json.loads(path.read_text())
    old["lines"][0]["origin"]["key"] = old["lines"][0]["origin"]["key"][:5]
    path.write_text(json.dumps(old))
    approve(client, old)
    assert nothing_left(client)


def test_ambiguous_old_generic_origin_is_not_assigned_to_an_arbitrary_component(client):
    freeze(client, model())
    pipeline.save_model("p1", model(2, 1))
    first = create(client)
    path = change_orders._path("p1", first["id"])
    old = json.loads(path.read_text())
    old["lines"][0]["origin"]["key"] = old["lines"][0]["origin"]["key"][:5]
    path.write_text(json.dumps(old))
    approve(client, old)
    response = client.post("/api/projects/p1/change-orders", json={"from_takeoff": True})
    assert response.status_code == 409 and "ambiguous component" in response.text
