import csv
import io
import json

import openpyxl
import pytest
from fastapi.testclient import TestClient

import main
import po
import pricing
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine, VendorRFQ, VendorLineItem, WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    import settings
    settings.update_settings(stub_mode="flat")   # priced at the $1.00 placeholder the company chose
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "status": "in_review"}))
    model = WorksheetModel(project_id="p1", estimate_lines=[
        EstimateLine(id="M", item="Widget", role="finish", unit="ea", qty=10),
        EstimateLine(id="L", item="Labor", role="labor", unit="hr", qty=10),
        EstimateLine(id="O", item="Owner", role="finish", unit="ea", qty=10, owner_furnished=True),
        EstimateLine(id="U", item="Unassigned", role="adhesive", unit="gal", qty=3)])
    model.vendor_rfq = VendorRFQ(line_items=[VendorLineItem(key="stable", material="Widget", role="finish", unit="ea", vendor_key="old")],
                                assignments={"stable": "picked"},
                                drafts=[{"vendor_key": "old", "vendor_name": "Fictional old"}, {"vendor_key": "picked", "vendor_name": "Fictional RFQ vendor"}])
    pipeline.save_model("p1", model)
    return TestClient(main.app)


def test_vendor_priority_no_labor_no_owner_and_decimal(client):
    model = pipeline.load_model("p1")
    priced = pricing.price_model(model, pricing.STUB)
    priced["lines"][0]["vendor"] = "Fictional costbook vendor"
    data = po.build_pos("p1", model=model, priced=priced)
    assert [o["vendor"] for o in data["orders"]] == ["Fictional RFQ vendor", "Unassigned"]
    assert [l["item"] for o in data["orders"] for l in o["lines"]] == ["Widget", "Unassigned"]
    assert data["orders"][0]["total"] == "10.00"
    model.vendor_rfq.line_items = []
    assert po.build_pos("p1", model=model, priced=priced)["orders"][0]["vendor"] == "Fictional costbook vendor"


def test_files_frozen_and_removed_routes_stay_gone(client, monkeypatch):
    assert client.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    monkeypatch.setattr(pricing, "load_pricing", lambda: {"source": "new", "items": {"widget": 99}})
    csv_response = client.get("/api/projects/p1/exports/po.csv")
    assert csv_response.status_code == 200
    rows = list(csv.reader(io.StringIO(csv_response.text)))
    assert rows[1][7:9] == ["1.0", "10.00"]
    xlsx_response = client.get("/api/projects/p1/exports/po.xlsx")
    workbook = openpyxl.load_workbook(io.BytesIO(xlsx_response.content))
    assert workbook.sheetnames == ["Fictional RFQ vendor", "Unassigned"]
    assert workbook.worksheets[0]["I2"].value == 10
    # owner 2026-10-21: purchase orders are records again (purchase_orders.py), but only from an awarded bid and only
    # drafted: a submitted, not-won project refuses and nothing is created; sending stays a person's separate click.
    refused = client.post("/api/projects/p1/purchase-orders", json={})
    assert refused.status_code == 409 and "won" in refused.json()["detail"]
    assert client.get("/api/projects/p1/purchase-orders").json()["orders"] == []
    assert client.post("/api/purchase-order", json={}).status_code == 404


def test_formula_safe_and_sheet_titles_and_missing_cost(client):
    model = pipeline.load_model("p1")
    priced = pricing.price_model(model, pricing.STUB)
    priced["lines"][0].update(item=" =HYPERLINK(\"bad\")", vendor="=Vendor/?[x]", unit_price=None, extended=None)
    model.vendor_rfq.line_items = []
    data = po.build_pos("p1", model=model, priced=priced)
    order = next(o for o in data["orders"] if o["vendor"].startswith("="))
    assert order["total"] is None and "UNPRICED" in order["lines"][0]["warning"]
    rows = list(csv.reader(io.StringIO(po.csv(data))))
    assert rows[1][0].startswith("'=") and rows[1][1].startswith("' ")
    book = openpyxl.load_workbook(io.BytesIO(po.xlsx(data)))
    assert all(c.data_type != "f" for sheet in book for row in sheet for c in row)
    assert "/" not in book.sheetnames[0]


def test_csv_numbers_can_be_negative_but_text_cannot_execute():
    import csv_export
    from money import decimal
    data = list(csv.reader(io.StringIO(csv_export.write([["-vendor", "@text", "\t=value", decimal("-2.10")]]))))[0]
    assert data == ["'-vendor", "'@text", "'\t=value", "-2.10"]


def test_exact_condition_vendor_wins_and_conflicts_require_review(client):
    model = pipeline.load_model("p1")
    model.estimate_lines[0].finish_tag = "X"
    model.vendor_rfq.line_items.append(VendorLineItem(key="exact", material="Widget", role="finish",
                                                    unit="ea", finish_tag="X", vendor_key="exact"))
    model.vendor_rfq.drafts.append({"vendor_key": "exact", "vendor_name": "Exact vendor"})
    priced = pricing.price_model(model, pricing.STUB)
    priced["lines"][0]["vendor"] = "Costbook vendor"
    data = po.build_pos("p1", model=model, priced=priced)
    assert data["orders"][0]["vendor"] == "Exact vendor"
    model.vendor_rfq.line_items.append(VendorLineItem(key="conflict", material="Widget", role="finish",
                                                    unit="ea", finish_tag="X", vendor_key="old"))
    data = po.build_pos("p1", model=model, priced=priced)
    assert data["orders"][0]["vendor"] == "Unassigned"
    assert "CONFLICTING RFQ VENDORS" in data["orders"][0]["lines"][0]["warning"]


def test_po_credits_are_cent_rounded_numeric_extensions(client):
    model = pipeline.load_model("p1")
    priced = pricing.price_model(model, pricing.STUB)
    priced["lines"][0].update(qty=-3, unit_price=2.345)
    data = po.build_pos("p1", model=model, priced=priced)
    assert data["orders"][0]["total"] == "-7.04"
    row = list(csv.reader(io.StringIO(po.csv(data))))[1]
    assert row[5] == "-3" and row[8] == "-7.04"
    book = openpyxl.load_workbook(io.BytesIO(po.xlsx(data)))
    assert book.worksheets[0]["I2"].value == -7.04
