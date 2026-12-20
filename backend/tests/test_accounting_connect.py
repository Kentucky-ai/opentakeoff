"""The QuickBooks / Microsoft 365 connectors with the Node sidecar replaced by scripted answers."""
import base64
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import accounting_connect as ac


def _items(rows):
    return {"QueryResponse": {"Item": rows}}


ITEMS = [
    {"Name": "Stud 2x4x8", "Sku": "ST248", "Type": "Inventory", "PurchaseCost": 3.1, "UnitPrice": 5.0,
     "PurchaseDesc": "Stud, kiln dried", "MetaData": {"LastUpdatedTime": "2026-03-04T10:00:00-05:00"}},
    {"Name": "Hang labor", "Type": "Service", "UnitPrice": 42, "MetaData": {"LastUpdatedTime": "2026-01-02T08:00:00Z"}},
    {"Name": "Lumber", "Type": "Category"},
]
BILLS = [{"Id": "9", "DocNumber": "INV-77", "TxnDate": "2026-05-02", "VendorRef": {"name": "Fictional Supply"}, "Line": [
    {"Amount": 62.0, "DetailType": "ItemBasedExpenseLineDetail",
     "ItemBasedExpenseLineDetail": {"ItemRef": {"name": "Stud 2x4x8"}, "Qty": 20, "UnitPrice": 3.1}},
    {"Amount": 100.0, "ItemBasedExpenseLineDetail": {"ItemRef": {"name": "Screws"}, "Qty": 4}},
    {"Amount": 50.0, "DetailType": "AccountBasedExpenseLineDetail", "AccountBasedExpenseLineDetail": {}}]}]


@pytest.fixture
def calls(monkeypatch):
    seen = []

    def fake(payload):
        seen.append(payload)
        if payload["action"] == "qb_query":
            return _items(ITEMS) if " Item " in payload["query"] else {"QueryResponse": {"Bill": BILLS}}
        if payload["action"] == "excel_list_workbooks":
            return [{"id": "01A", "name": "Prices.xlsx", "webUrl": "https://x.example"}]
        return {"size": 3, "data_b64": base64.b64encode(b"xls").decode()}
    monkeypatch.setattr(ac, "run_piece", fake)
    return seen


def test_items_map_cost_then_price(calls):
    rows = ac.qb_items("T", "123456")
    assert [r["name"] for r in rows] == ["Stud 2x4x8", "Hang labor"]
    assert rows[0] == {"name": "Stud 2x4x8", "code": "ST248", "unit_cost": 3.1, "type": "Inventory",
                       "description": "Stud, kiln dried", "as_of": "2026-03-04"}
    assert rows[1]["unit_cost"] == 42.0 and rows[1]["as_of"] == "2026-01-02"
    assert "where Active = true" in calls[0]["query"] and calls[0]["realm_id"] == "123456"


def test_bills_keep_only_item_lines(calls):
    paid = ac.qb_bills("T", "123456", "2026-01-01")
    assert paid == [{"name": "Stud 2x4x8", "vendor": "Fictional Supply", "date": "2026-05-02", "qty": 20.0,
                     "unit_price": 3.1, "ref": "INV-77"}, {"name": "Screws", "vendor": "Fictional Supply",
                     "date": "2026-05-02", "qty": 4.0, "unit_price": 25.0, "ref": "INV-77"}]
    assert "TxnDate >= '2026-01-01'" in calls[0]["query"]
    with pytest.raises(ac.ConnectError):
        ac.qb_bills("T", "123456", "2026-01-01' or 1=1")


def test_excel_calls(calls):
    assert ac.excel_workbooks("T")[0]["id"] == "01A"
    assert ac.excel_download("T", "01A") == b"xls"


def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("OTP_CONNECT_PIECES", raising=False)
    assert ac.enabled() is False
    app = FastAPI()
    app.include_router(ac.router)
    import deps
    app.dependency_overrides[deps.require_auth] = lambda: None
    c = TestClient(app)
    assert c.get("/api/library/connect").json() == {"enabled": False, "quickbooks": {"connected": False},
                                                    "microsoft": {"connected": False}}
    assert c.get("/api/library/connect/microsoft/workbooks").status_code == 404
    assert c.post("/api/library/connect/quickbooks/import", json={}).status_code == 404


def test_enabled_not_connected_and_connected(monkeypatch, tmp_path, calls):
    monkeypatch.setenv("OTP_CONNECT_PIECES", "1")
    monkeypatch.setenv("OTP_SECRET_KEY", "test-secret")
    monkeypatch.setattr(ac.config, "WORKSPACE_DIR", tmp_path)
    import library_api
    monkeypatch.setattr(library_api, "_admin", lambda request: {})
    import deps
    app = FastAPI()
    app.include_router(ac.router)
    app.dependency_overrides[deps.require_auth] = lambda: None
    c = TestClient(app)
    assert c.get("/api/library/connect").json()["quickbooks"] == {"connected": False}
    r = c.get("/api/library/connect/microsoft/workbooks")
    assert r.status_code == 409 and "not connected" in r.json()["detail"]
    ac.save_connection("quickbooks", {"access_token": "T", "realm_id": "123456", "expires_at": time.time() + 600})
    ac.save_connection("microsoft", {"access_token": "M", "expires_at": time.time() + 600})
    assert c.get("/api/library/connect").json()["microsoft"] == {"connected": True}
    assert b"\"T\"" not in (tmp_path / "secrets" / "connect" / "quickbooks.enc").read_bytes()
    out = c.post("/api/library/connect/quickbooks/import", json={"since": "2026-01-01"}).json()
    assert len(out["rows"]) == 2 and len(out["paid"]) == 2
    assert c.get("/api/library/connect/microsoft/workbooks").json()["workbooks"][0]["name"] == "Prices.xlsx"
    d = c.post("/api/library/connect/microsoft/download", json={"id": "01A", "name": "Prices"}).json()
    assert d["filename"] == "Prices.xlsx" and base64.b64decode(d["data_b64"]) == b"xls"
    ac.save_connection("microsoft", {"access_token": "M", "expires_at": time.time() - 5})
    assert c.get("/api/library/connect/microsoft/workbooks").status_code == 409


def test_authorize_url_stub(monkeypatch):
    monkeypatch.delenv("OTP_CONNECT_BROKER", raising=False)
    with pytest.raises(ac.ConnectError, match="The owner has not registered the QuickBooks app yet"):
        ac.authorize_url("quickbooks")
    monkeypatch.setenv("OTP_CONNECT_BROKER", "https://broker.example/")
    assert ac.authorize_url("quickbooks") == "https://broker.example/connect/quickbooks/start"
