"""Fictitious ledger amounts, sealed submission, frozen rates and Decimal totals."""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import bid_freeze
import change_orders
import main
import pricing
import store
import users
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine, WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional project", "status": "in_review"}))
    model = WorksheetModel(project_id="p1", labor_margin_pct=0, material_margin_pct=20,
                           tax_rate_pct=10, freight_rate_pct=0, profit_pct=10,
                           finish_price_overrides={"widget": 2},
                           estimate_lines=[EstimateLine(id="EL-0001", scope_item_ref="s", item="Widget", role="finish", unit="ea", qty=10, cost_code="Generic")])
    pipeline.save_model("p1", model)
    c = TestClient(main.app)
    assert c.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    return c


def create(client, **body):
    response = client.post("/api/projects/p1/change-orders", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def transition(client, value, status, code=200):
    response = client.post(f"/api/projects/p1/change-orders/{value['id']}/status", json={"revision": value["revision"], "status": status})
    assert response.status_code == code, response.text
    return response.json()


def test_frozen_rate_and_markup_survive_live_changes_and_new_items(client):
    model = pipeline.load_model("p1")
    model.estimate_lines[0].qty = 15
    model.estimate_lines[0].id = "EL-0002"  # inserting a preceding engine line renumbers IDs
    model.estimate_lines.append(EstimateLine(id="new", item="New work", role="labor", unit="hr", qty=3))
    model.finish_price_overrides = {"widget": 99}
    model.profit_pct = 90
    pipeline.save_model("p1", model)
    co = create(client, from_takeoff=True)
    widget = next(line for line in co["lines"] if line["description"] == "Widget")
    new = next(line for line in co["lines"] if line["description"] == "New work")
    assert widget["qty"] == "5.0" and widget["unit_cost"] == "2.0" and widget["extended"] == "10.00"
    assert widget["category"] == "material" and widget["cost_code"] == "Generic"
    assert new["unit_cost"] is None and co["totals"]["unpriced"] == 1
    # 10/.8 = 12.50 + tax1.25 + profit1.375 = 15.125 → 15.13 HALF_UP
    assert co["totals"]["total"] == "15.13"
    transition(client, co, "submitted", 422)
    new["unit_cost"] = "7"
    response = client.patch(f"/api/projects/p1/change-orders/{co['id']}", json={"revision": co["revision"], "lines": co["lines"]})
    assert response.status_code == 200
    value = response.json()
    assert value["totals"]["total"] == "38.23"
    value["lines"][0]["unit_cost"] = "9"
    # identify the frozen line independently of ordering
    for line in value["lines"]:
        if line["description"] == "Widget":
            line["unit_cost"] = "9"
    assert client.patch(f"/api/projects/p1/change-orders/{co['id']}", json={"revision": value["revision"], "lines": value["lines"]}).status_code == 422


def test_numbering_status_seal_contract_and_document(client, tmp_path):
    assert client.post("/api/projects/p1/accept-bid", json={"award_total": 100}).status_code == 200
    co = create(client, title="<script>alert(1)</script>", lines=[{"description": "<img src=x>", "qty": 2, "unit_cost": 5, "category": "labor", "cost_code": "Labor"}])
    assert co["id"] == "CO-001" and co["totals"]["total"] == "11.00"
    assert create(client)["id"] == "CO-002"
    submitted = transition(client, co, "submitted")
    assert submitted["verified"] is True
    payload = submitted["submission"]
    assert client.patch("/api/projects/p1/change-orders/CO-001", json={"revision": submitted["revision"], "title": "Changed"}).status_code == 423
    approved = transition(client, submitted, "approved")
    assert approved["submission"] == payload and approved["verified"]
    result = client.get("/api/projects/p1/change-orders").json()
    assert result["contract"] == {"award_total": "100.00", "approved_change_orders": "11.00", "contract_total": "111.00", "approved_count": 1}
    html = client.get("/api/projects/p1/change-orders/CO-001/document?format=html").text
    assert "&lt;script&gt;" in html and "&lt;img src=x&gt;" in html and "<script>" not in html
    pdf = client.get("/api/projects/p1/change-orders/CO-001/document")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    transition(client, approved, "void", 409)  # correct approved orders by another signed change, not an edit
    path = tmp_path / "p1/change_orders/CO-001.json"
    saved = json.loads(path.read_text())
    saved["totals"]["total"] = "500.00"
    path.write_text(json.dumps(saved))
    assert client.get("/api/projects/p1/change-orders/CO-001").json()["verified"] is False
    assert client.get("/api/projects/p1/change-orders").status_code == 409


def test_rejected_void_and_missing_award_total(client):
    # a deductive-only order is credited at net cost: no profit taken off (A201 §7.3.8, the company default
    # "net_increase"; this used to read -11.00 with the 10% profit applied to the credit — pinned in
    # test_markup_on_credits_follows_the_company_setting)
    co = create(client, lines=[{"description": "Credit", "qty": -2, "unit_cost": 5, "category": "labor"}])
    assert co["totals"]["total"] == "-10.00" and co["credit_markup"] == "net_increase"
    submitted = transition(client, co, "submitted")
    transition(client, submitted, "approved", 409)
    rejected = transition(client, submitted, "rejected")
    transition(client, rejected, "approved", 409)
    voided = transition(client, create(client), "void")
    assert voided["status"] == "void"
    store.update_project("p1", status="won", award={"total": None})
    assert change_orders.contract_value("p1")["contract_total"] is None


def test_stale_edits_and_status_dont_write(client, tmp_path):
    co = create(client, lines=[{"description": "Typed", "qty": 1, "unit_cost": 1}])
    path = tmp_path / "p1/change_orders/CO-001.json"
    before = path.read_bytes()
    assert client.patch("/api/projects/p1/change-orders/CO-001", json={"revision": 0, "title": "Oops"}).status_code == 409
    assert client.post("/api/projects/p1/change-orders/CO-001/status", json={"revision": 0, "status": "submitted"}).status_code == 409
    assert path.read_bytes() == before


@pytest.mark.parametrize("fields", [{"qty": "NaN"}, {"qty": "Infinity"}, {"unit_cost": -1}, {"unit_cost": "1e13"}, {"taxable": "yes"}, {"category": "guess"}])
def test_invalid_line_inputs(client, fields):
    response = client.post("/api/projects/p1/change-orders", json={"lines": [{"description": "Invalid", "qty": 1, "unit_cost": 1, **fields}]})
    assert response.status_code == 422
    assert change_orders.list_orders("p1") == []


def test_submitted_tamper_and_idempotent_status(client, tmp_path):
    co = create(client, lines=[{"description": "Typed", "qty": 1, "unit_cost": 1}])
    submitted = transition(client, co, "submitted")
    assert transition(client, submitted, "submitted") == submitted
    path = tmp_path / "p1/change_orders/CO-001.json"
    value = json.loads(path.read_text())
    value["lines"][0]["unit_cost"] = "4"
    path.write_text(json.dumps(value))
    transition(client, submitted, "rejected", 409)


def test_owner_denied_and_anonymous_denied(client):
    client.cookies.set("spline_session", users.make_token("Olive Owner"))
    assert client.post("/api/projects/p1/change-orders", json={}).status_code == 403
    client.cookies.clear()
    assert client.get("/api/projects/p1/change-orders").status_code == 401


def test_concurrent_unique_numbers(client):
    with ThreadPoolExecutor(max_workers=4) as executor:
        values = list(executor.map(lambda _: change_orders.create("p1", {}), range(4)))
    assert sorted(v["id"] for v in values) == ["CO-001", "CO-002", "CO-003", "CO-004"]


def test_signed_original_credit_price_stays_frozen(client):
    from modules.estimator_guide.model import EstimateAddon
    model = pipeline.load_model("p1")
    model.addons = [EstimateAddon(id="credit", name="Original credit", section="material", unit="ea", qty=1, unit_cost=-5, credit=True)]
    pipeline.save_model("p1", model)
    assert client.post("/api/projects/p1/bid-freeze/reprice", json={"reason": "Fictional credit review"}).status_code == 200
    model.addons[0].qty = 2
    pipeline.save_model("p1", model)
    co = create(client, from_takeoff=True)
    line = next(l for l in co["lines"] if l["description"] == "Original credit")
    assert line["unit_cost"] == "-5.0" and line["qty"] == "1.0" and line["extended"] == "-5.00"


def test_next_takeoff_change_deducts_already_approved_quantities(client):
    client.post("/api/projects/p1/accept-bid", json={"award_total": 100})
    model = pipeline.load_model("p1")
    model.estimate_lines[0].qty = 15
    pipeline.save_model("p1", model)
    first = create(client, from_takeoff=True)
    first = transition(client, first, "submitted")
    transition(client, first, "approved")
    # nothing left to bill: refused, no empty draft written (B58; this used to create an empty order)
    nothing = client.post("/api/projects/p1/change-orders", json={"from_takeoff": True})
    assert nothing.status_code == 409 and "Nothing changed since bid #" in nothing.json()["detail"]["message"]
    assert len(change_orders.list_orders("p1")) == 1
    model.estimate_lines[0].qty = 17
    pipeline.save_model("p1", model)
    second = create(client, from_takeoff=True)
    assert second["lines"][0]["qty"] == "2.0" and second["totals"]["total"] == "6.05"
    assert second["lines"][0]["origin"]["approved_qty"] == "5.0"


def test_addendum_subset_still_uses_original_bid_price(client):
    model = pipeline.load_model("p1")
    model.estimate_lines[0].qty = 12
    model.finish_price_overrides = {"widget": 50}
    pipeline.save_model("p1", model)
    snap = main._snapshot_before_estimate_save("p1", "Before fictional addendum", auto="before_addendum_estimate",
                                               model_bytes=pipeline.model_path("p1").read_bytes(),
                                               priced_snapshot=bid_freeze.priced_for("p1", live=True))
    model.estimate_lines[0].qty = 15
    pipeline.save_model("p1", model)
    co = create(client, from_takeoff=True, **{"from": snap["id"]})
    assert co["lines"][0]["qty"] == "3.0" and co["lines"][0]["unit_cost"] == "2.0"
    assert co["totals"]["total"] == "9.08"


def test_document_cent_rounding_reconciles_to_ledger_total(client):
    # An order priced by the older aggregate rule (every one made before 2026-11-20, and any sealed one: never re-priced):
    # its ledger total carries a fraction the document prints to the cent, with a "Rounding to cents" row.
    co = create(client, lines=[{"description": "Fictitious small item", "qty": 1, "unit_cost": ".01"}])
    assert co["pricing_rule"] == "per_line" and co["totals"]["total"] == "0.01"      # new orders price as the bid does
    import change_orders
    stored = change_orders.read("p1", "CO-001")
    stored.pop("pricing_rule")
    stored["totals"] = change_orders.calculate(stored["lines"], stored["markup"])
    change_orders._write(change_orders._path("p1", "CO-001"), stored)
    assert change_orders.read("p1", "CO-001")["totals"]["total"] == "0.02"
    response = client.get("/api/projects/p1/change-orders/CO-001/document?format=html")
    # money prints as money on the document (B24; this used to read a bare "0.01")
    assert "<td>Rounding to cents</td><td class='num'>$0.01</td>" in response.text
