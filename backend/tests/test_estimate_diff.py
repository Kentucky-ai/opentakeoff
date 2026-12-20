import json

import pytest
from fastapi.testclient import TestClient

import estimate_diff
import main
import pricing
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine, Measure, ScopeItem, WorksheetModel


def model(qty=10, lid="EL-0001"):
    return WorksheetModel(project_id="p1", labor_margin_pct=0, material_margin_pct=0,
                          tax_rate_pct=0, freight_rate_pct=0,
                          scope_items=[ScopeItem(id="s", finish_tag="X", measure=Measure(area_sf=qty))],
                          estimate_lines=[EstimateLine(id=lid, scope_item_ref="s", finish_tag="X", item="Fictional coating",
                                                       role="finish", unit="sf", qty=qty)])


def test_diff_matches_semantics_when_sequential_ids_move():
    before, after = model(), model(12, "EL-0002")
    a = pricing.price_model(before, {"source": "old", "items": {"fictional coating": 2}})
    b = pricing.price_model(after, {"source": "new", "items": {"fictional coating": 5}})
    result = estimate_diff.compare(before, after, a, b)
    assert result["bid_total_delta"] == 40
    assert result["measures"] == [{"scope_item_id": "s", "finish_tag": "X", "measure": "area_sf", "before": 10, "after": 12, "delta": 2}]
    assert len(result["lines"]) == 1
    line = result["lines"][0]
    assert line["qty_delta"] == 2 and line["frozen_unit_price"] == 2 and line["after_unit_price"] == 5
    assert line["new_item"] is False


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    import settings
    settings.update_settings(stub_mode="flat")   # priced at the $1.00 placeholder the company chose
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional", "status": "in_review"}))
    pipeline.save_model("p1", model())
    return TestClient(main.app)


def test_diff_bid_to_live_keeps_frozen_prices(client):
    assert client.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    pipeline.save_model("p1", model(12, "EL-0002"))
    result = client.get("/api/projects/p1/estimate-diff?from=bid:1&to=live").json()
    assert result["bid_total_before"] == 10 and result["bid_total_after"] == 12
    assert result["lines"][0]["frozen_unit_price"] == 1
    assert client.get("/api/projects/p1/estimate-diff?from=../../bad").status_code == 400
    assert client.get("/api/projects/p1/estimate-diff?from=bid:99").status_code == 404


def test_snapshot_diff_uses_saved_prices(client, monkeypatch):
    import bid_freeze
    snapshot = main._snapshot_before_estimate_save(
        "p1", "Before addendum", auto="before_addendum_estimate", model_bytes=pipeline.model_path("p1").read_bytes(),
        priced_snapshot=bid_freeze.priced_for("p1", live=True))
    pipeline.save_model("p1", model(15))
    monkeypatch.setattr(pricing, "load_pricing", lambda: {"source": "later", "items": {"fictional coating": 2}})
    result = client.get(f"/api/projects/p1/estimate-diff?from={snapshot['id']}").json()
    assert result["bid_total_before"] == 10 and result["bid_total_after"] == 30


def test_new_and_removed_and_missing_quantity():
    before, after = model(), model()
    after.estimate_lines = [EstimateLine(id="new", item="New item", role="finish", unit="ea", qty=None, needs_qty=True)]
    result = estimate_diff.compare(before, after, pricing.price_model(before, pricing.STUB), pricing.price_model(after, pricing.STUB))
    removed = next(r for r in result["lines"] if r["item"] == "Fictional coating")
    added = next(r for r in result["lines"] if r["item"] == "New item")
    assert removed["qty_delta"] == -10 and removed["frozen_unit_price"] == 1
    assert added["qty_delta"] is None and added["new_item"] and added["frozen_unit_price"] is None
