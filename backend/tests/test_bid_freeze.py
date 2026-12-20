"""A submitted bid owns its dollars, quantities and markup settings."""
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

import openpyxl
import pytest
from fastapi.testclient import TestClient

import bid_freeze
import bidsheet_export
import main
import pricing
import proposal_export
import settings
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine, Measure, ScopeItem, WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    settings.update_settings(stub_mode="flat")   # these bids are priced at the $1.00 placeholder the company chose
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional project", "status": "in_review"}))
    model = WorksheetModel(project_id="p1", labor_margin_pct=0, material_margin_pct=0,
                           tax_rate_pct=0, freight_rate_pct=0,
                           scope_items=[ScopeItem(id="s", finish_tag="X", measure=Measure(area_sf=10))],
                           estimate_lines=[EstimateLine(id="m", item="Fictional material", role="finish",
                                                        scope_item_ref="s", finish_tag="X", unit="sf", qty=10)])
    pipeline.save_model("p1", model)
    return TestClient(main.app)


def submit(client):
    response = client.post("/api/projects/p1/status", json={"status": "submitted"})
    assert response.status_code == 200, response.text
    return client.post("/api/projects/p1/priced-estimate").json()


def test_submission_pins_feed_quantities_settings_and_exports(client, monkeypatch, tmp_path):
    original = pipeline.model_path("p1").read_bytes()
    frozen = submit(client)
    assert frozen["totals"]["bid_total"] == 10
    import agent_tools
    assert agent_tools._view_priced_summary(frozen, {})["freeze"] == frozen["freeze"]
    value = bid_freeze.latest("p1")
    assert value["verified"] and value["number"] == 1
    assert value["model_sha256"] == hashlib.sha256(original).hexdigest()
    assert main._estimate_snapshot_path("p1", value["estimate_snapshot_id"]).read_bytes() == original
    assert value["settings"] == settings.get_settings()
    path = tmp_path / "p1/bids/1.json"
    banked = path.read_bytes()
    model = pipeline.load_model("p1")
    model.estimate_lines[0].qty = 20
    pipeline.save_model("p1", model)
    monkeypatch.setattr(pricing, "load_pricing", lambda: {"source": "changed feed", "items": {"fictional material": 3}})
    assert client.post("/api/projects/p1/priced-estimate").json() == frozen
    live = client.get("/api/projects/p1/priced-estimate?live=1").json()
    assert live["totals"]["bid_total"] == 60 and live["freeze"]["delta"] == 50
    assert live["freeze"]["frozen_bid_total"] == 10
    context = proposal_export.build_context(model, store.get_project("p1"), {})
    assert context["totals"]["bid_total"] == 10
    out = tmp_path / "bid.xlsx"
    summary = bidsheet_export.export(model, str(out))
    assert summary["bid_total"] == 10
    book = openpyxl.load_workbook(out)
    assert any(c.value == 10 for sheet in book for row in sheet for c in row)
    assert client.get("/api/projects/p1/proposal?format=html").status_code == 200
    submit(client)
    client.post("/api/projects/p1/accept-bid", json={"award_total": 15})
    assert store.get_project("p1")["award"]["vs_bid"] == 5
    assert path.read_bytes() == banked
    assert len(list(path.parent.glob("*.json"))) == 1


def test_live_old_locked_project_without_freeze(client):
    store.update_project("p1", status="submitted")
    result = client.post("/api/projects/p1/priced-estimate").json()
    assert result["totals"]["bid_total"] == 10 and "freeze" not in result


def test_first_freeze_of_a_pre_ledger_submitted_bid_reports_no_delta(client):
    store.update_project("p1", status="submitted")
    response = client.post("/api/projects/p1/bid-freeze/reprice", json={"reason": "Freeze a bid submitted before the ledger"})
    assert response.status_code == 200, response.text
    assert response.json()["freeze"]["number"] == 1 and response.json()["delta"] == 0
    assert pipeline.load_decisions("p1")[-1]["fields"]["delta"] == 0


def test_reprice_number_reason_delta_and_immutable_history(client, tmp_path):
    submit(client)
    path = tmp_path / "p1/bids/1.json"
    first = path.read_bytes()
    model = pipeline.load_model("p1")
    model.finish_price_overrides = {"fictional material": 5}
    pipeline.save_model("p1", model)
    assert client.post("/api/projects/p1/bid-freeze/reprice", json={"reason": " "}).status_code == 400
    response = client.post("/api/projects/p1/bid-freeze/reprice", json={"reason": "Reviewed supplier revision"})
    assert response.status_code == 200, response.text
    assert response.json()["delta"] == 40 and response.json()["freeze"]["number"] == 2
    assert path.read_bytes() == first
    assert bid_freeze.latest("p1")["verified"]
    decision = pipeline.load_decisions("p1")[-1]
    assert decision["target"] == "bid_reprice" and decision["fields"]["reason"] == "Reviewed supplier revision"
    assert decision["by"] and decision["actor_kind"] == "user" and "rev" in decision   # P1-T3: attributed
    assert client.post("/api/projects/p1/priced-estimate").json()["totals"]["bid_total"] == 50


def test_reprice_retry_from_same_bid_does_not_publish_twice(client, tmp_path):
    submit(client)
    body = {"reason": "Reviewed retry", "expected_number": 1}
    response = client.post("/api/projects/p1/bid-freeze/reprice", json=body)
    assert response.status_code == 200, response.text
    receipt = response.json()
    assert receipt["freeze"]["number"] == 2
    # The caller may not have received that successful response.
    retry = client.post("/api/projects/p1/bid-freeze/reprice", json=body)
    assert retry.status_code == 409, retry.text
    assert retry.json()["detail"]["code"] == "bid_changed"
    assert len(list((tmp_path / "p1/bids").glob("*.json"))) == 2
    saved = client.get("/api/projects/p1/priced-estimate").json()
    assert saved["freeze"] == receipt["freeze"]
    assert saved["totals"] == receipt["priced"]["totals"]
    assert len([d for d in pipeline.load_decisions("p1") if d["target"] == "bid_reprice"]) == 1


def test_concurrent_reprices_from_same_bid_publish_once(client, tmp_path):
    submit(client)
    def attempt(_):
        return client.post("/api/projects/p1/bid-freeze/reprice",
                           json={"reason": "Concurrent reviewed change", "expected_number": 1}).status_code
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(attempt, range(2))) == [200, 409]
    assert len(list((tmp_path / "p1/bids").glob("*.json"))) == 2


@pytest.mark.parametrize("number", [True, "1", 0, -1, 1.5])
def test_reprice_rejects_invalid_expected_number(client, tmp_path, number):
    submit(client)
    response = client.post("/api/projects/p1/bid-freeze/reprice",
                           json={"reason": "Reviewed change", "expected_number": number})
    assert response.status_code == 400, response.text
    assert len(list((tmp_path / "p1/bids").glob("*.json"))) == 1


def test_tampered_seal_blocked_and_never_silently_repriced(client, tmp_path):
    submit(client)
    path = tmp_path / "p1/bids/1.json"
    value = json.loads(path.read_text())
    value["priced"]["totals"]["bid_total"] = 11
    path.write_text(json.dumps(value))
    result = client.post("/api/projects/p1/priced-estimate").json()
    assert result["freeze"]["verified"] is False
    checks = client.get("/api/projects/p1/readiness").json()["checks"]
    assert any(c["key"] == "bid_seal" and c["status"] == "block" for c in checks)
    assert client.post("/api/projects/p1/bid-freeze/reprice", json={"reason": "Fix"}).status_code == 409
    assert client.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 409
    assert client.post("/api/projects/p1/accept-bid", json={"award_total": 10}).status_code == 409


def test_failed_snapshot_does_not_submit_or_publish(client, monkeypatch, tmp_path):
    def fail(*args, **kwargs):
        raise OSError("fictitious disk failure")
    monkeypatch.setattr(main, "_snapshot_before_estimate_save", fail)
    with pytest.raises(OSError):
        client.post("/api/projects/p1/status", json={"status": "submitted"})
    assert store.get_project("p1")["status"] == "in_review"
    assert not list((tmp_path / "p1/bids").glob("*.json"))


def test_concurrent_submission_publishes_one_file(client, tmp_path):
    def write(_):
        return bid_freeze.write("p1", "First submission", snapshot_hook=main._snapshot_before_estimate_save)
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(write, range(4)))
    assert all(r["number"] == 1 for r in results)
    assert len(list((tmp_path / "p1/bids").glob("*.json"))) == 1


@pytest.mark.parametrize("target,fields", [
    ("margin", {"labor_margin_pct": 10}), ("markup", {"profit_pct": 10}), ("travel", {"crew": 2}),
    ("labor_only", {"labor_only": True}), ("finish_price", {"label": "Fictional material", "price": 5}),
    ("labor_override", {"label": "Labor", "rate": 5}), ("scope_item", {"excluded": True}),
    ("product", {"owner_furnished": True}), ("addon_add", {"label": "Typed", "qty": 1, "unit_cost": 5}),
])
def test_locked_edits_require_override(client, target, fields):
    submit(client)
    body = {"target": target, "id": "s", "fields": fields}
    assert client.post("/api/projects/p1/edit", json=body).status_code == 423
    assert client.post("/api/projects/p1/edit", json={**body, "locked_ok": True}).status_code == 200
    assert client.post("/api/projects/p1/priced-estimate").json()["totals"]["bid_total"] == 10


def test_locked_templates_container_and_materials(client):
    from company_library import BUILTIN
    submit(client)
    for url, body in [("estimate-template/apply", {"id": BUILTIN}),
                      ("container-rounding", {"mode": "job"}), ("materials", {"name": "Typed", "price": 3})]:
        assert client.post(f"/api/projects/p1/{url}", json=body).status_code == 423
        response = client.post(f"/api/projects/p1/{url}", json={**body, "locked_ok": True})
        assert response.status_code == 200, response.text
        if url == "materials":
            mid = response.json()["id"]
            assert client.patch(f"/api/projects/p1/materials/{mid}", json={"price": 4}).status_code == 423
            assert client.patch(f"/api/projects/p1/materials/{mid}", json={"price": 4, "locked_ok": True}).status_code == 200
            assert client.delete(f"/api/projects/p1/materials/{mid}").status_code == 423
            assert client.delete(f"/api/projects/p1/materials/{mid}?locked_ok=1").status_code == 200


def test_project_playbook_guard_and_direct_won_freeze(client, monkeypatch):
    import library
    monkeypatch.setattr(library, "get_template", lambda _: {"materials": [], "conditions": []})
    assert client.post("/api/projects/p1/status", json={"status": "won"}).status_code == 200
    assert bid_freeze.latest("p1")["verified"]
    assert client.post("/api/projects/p1/apply-template/fake", json={}).status_code == 423
    assert client.post("/api/projects/p1/apply-template/fake", json={"locked_ok": True}).status_code == 200


@pytest.mark.parametrize("path,body", [
    ("estimate", {}),
    ("estimating-rules", {"rule": "pattern_waste", "mode": "decision"}),
    ("attic-stock", {"requirements": []}),
    ("scope/merge", {"keep_id": "s", "drop_ids": ["twin"]}),
])
def test_locked_quantity_rewrites_require_confirmation(client, path, body):
    model = pipeline.load_model("p1")
    model.scope_items.append(ScopeItem(id="twin", finish_tag="X"))
    pipeline.save_model("p1", model)
    frozen = submit(client)
    before = pipeline.model_path("p1").read_bytes()
    decisions = pipeline.load_decisions("p1")
    assert client.post(f"/api/projects/p1/{path}", json=body).status_code == 423
    assert pipeline.model_path("p1").read_bytes() == before
    assert pipeline.load_decisions("p1") == decisions
    response = client.post(f"/api/projects/p1/{path}", json={**body, "locked_ok": True})
    assert response.status_code == 200, response.text
    assert client.post("/api/projects/p1/priced-estimate").json() == frozen


def test_rfi_quantity_reprojection_requires_confirmation(client):
    rfi = client.post("/api/projects/p1/rfi", json={"title": "Fictional scope clarification"}).json()["rfis"][0]
    frozen = submit(client)
    path = "/api/projects/p1/rfi/" + rfi["id"]
    before = pipeline.model_path("p1").read_bytes()
    assert client.patch(path, json={"status": "resolved"}).status_code == 423
    assert client.delete(path).status_code == 423
    assert pipeline.model_path("p1").read_bytes() == before
    assert client.patch(path, json={"status": "resolved", "locked_ok": True}).status_code == 200
    assert client.delete(path + "?locked_ok=1").status_code == 200
    assert client.post("/api/projects/p1/priced-estimate").json() == frozen


def test_readiness_uses_frozen_quantities_and_margins(client):
    model = pipeline.load_model("p1")
    model.estimate_lines[0].qty = None
    model.estimate_lines[0].needs_qty = True
    pipeline.save_model("p1", model)
    submit(client)
    model.estimate_lines[0].qty = 20
    model.estimate_lines[0].needs_qty = False
    model.labor_margin_pct = model.material_margin_pct = 20
    pipeline.save_model("p1", model)
    result = client.get("/api/projects/p1/readiness").json()
    assert result["summary"]["needs_qty"] == 1
    assert next(c for c in result["checks"] if c["key"] == "margin")["status"] == "warn"


def test_frozen_documents_do_not_load_a_live_price_feed(client, monkeypatch, tmp_path):
    submit(client)
    def fail():
        raise AssertionError("A saved bid export must not fetch a live price list")
    monkeypatch.setattr(pricing, "load_pricing", fail)
    model = pipeline.load_model("p1")
    assert proposal_export.build_context(model, {}, {})["totals"]["bid_total"] == 10
    assert bidsheet_export.export(model, str(tmp_path / "frozen.xlsx"))["bid_total"] == 10
    assert client.get("/api/projects/p1/exports/po.csv").status_code == 200


def test_export_context_stays_on_one_bid_during_reprice(client, monkeypatch):
    import threading
    submit(client)
    model = pipeline.load_model("p1")
    model.estimate_lines[0].qty = 20
    pipeline.save_model("p1", model)
    original = bid_freeze.model_for
    started = threading.Event()
    future = None
    with ThreadPoolExecutor(max_workers=1) as executor:
        def reprice():
            started.set()
            return bid_freeze.write("p1", "Fictional revision", force=True,
                                    snapshot_hook=main._snapshot_before_estimate_save)
        def interleaved(project_id, **kwargs):
            nonlocal future
            future = executor.submit(reprice)
            assert started.wait(2)
            assert not future.done()
            return original(project_id, **kwargs)
        monkeypatch.setattr(bid_freeze, "model_for", interleaved)
        saved_model, saved_price, _ = bid_freeze.context_for("p1")
        assert saved_model.estimate_lines[0].qty == saved_price["lines"][0]["qty"] == 10
        assert saved_price["freeze"]["number"] == 1
        assert future.result(timeout=5)["number"] == 2


def test_ledger_freeze_and_cost_library_copy_are_one_mechanism(client):
    """With a saved bid the ledger owns the dollars; live view and Reprice read the CURRENT
    cost library. A locked bid with no freeze (pre-ledger) still prices from the library copy."""
    import costbook
    costbook.put("items", "m", {"name": "Fictional material", "unit": "sf", "unit_cost": 1})
    frozen = submit(client)
    assert frozen["totals"]["bid_total"] == 10
    costbook.put("items", "m", {"name": "Fictional material", "unit": "sf", "unit_cost": 3})
    assert client.post("/api/projects/p1/priced-estimate").json()["totals"]["bid_total"] == 10
    live = client.get("/api/projects/p1/priced-estimate?live=1").json()
    assert live["totals"]["bid_total"] == 30 and live["freeze"]["delta"] == 20
    repriced = client.post("/api/projects/p1/bid-freeze/reprice", json={"reason": "Library update"}).json()
    assert repriced["freeze"]["number"] == 2 and repriced["delta"] == 20
    assert client.post("/api/projects/p1/priced-estimate").json()["totals"]["bid_total"] == 30


def test_pre_ledger_locked_bid_prices_from_its_library_copy_until_first_freeze(client):
    import costbook
    costbook.put("items", "m", {"name": "Fictional material", "unit": "sf", "unit_cost": 1})
    store.update_project("p1", status="submitted")
    assert client.post("/api/projects/p1/priced-estimate").json()["totals"]["bid_total"] == 10   # copies the library
    costbook.put("items", "m", {"name": "Fictional material", "unit": "sf", "unit_cost": 3})
    assert client.post("/api/projects/p1/priced-estimate").json()["totals"]["bid_total"] == 10
    first = client.post("/api/projects/p1/bid-freeze/reprice", json={"reason": "Freeze as submitted"}).json()
    assert first["priced"]["totals"]["bid_total"] == 10 and first["delta"] == 0


def test_a_result_goes_back_to_sent_without_a_second_freeze(client):
    # QA 2026-11-30: a won or lost result must be changeable back to sent somewhere real (the bid board's Undo and the
    # project's Track › "Back to sent"); the bid that went out keeps its one freeze and the result's record is kept aside
    submit(client)
    first = bid_freeze.latest("p1")["number"]
    lost = client.post("/api/projects/p1/status", json={"status": "lost", "reason": "Price, fictional"}).json()
    assert lost["status"] == "lost" and lost["bid_result"]["note"] == "Price, fictional"
    back = client.post("/api/projects/p1/status", json={"status": "submitted"})
    assert back.status_code == 200, back.text
    rec = back.json()
    assert rec["status"] == "submitted" and rec["bid_result"] is None
    assert rec["result_history"][-1]["from"] == "lost" and rec["result_history"][-1]["bid_result"]["note"] == "Price, fictional"
    assert bid_freeze.latest("p1")["number"] == first, "no second freeze"
    won = client.post("/api/projects/p1/accept-bid", json={"award_total": 12})
    assert won.status_code == 200, won.text
    assert store.get_project("p1")["award"]["total"] == 12
    back = client.post("/api/projects/p1/status", json={"status": "submitted"}).json()
    assert back["status"] == "submitted" and back["award"] is None and back["result_history"][-1]["award"]["total"] == 12
