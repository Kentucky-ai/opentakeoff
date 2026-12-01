"""P1-T4: stale financial changes are refused atomically; independent edits merge."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import main
import store
import users
from deps import actor_fields
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateAddon, Measure, ScopeItem, WorksheetModel


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({
        "id": "p1", "name": "Maple Clinic", "owner": "Sam Estimator",
    }))
    pipeline.save_model("p1", WorksheetModel(project_id="p1", addons=[
        EstimateAddon(id="ad-1", name="Site allowance", qty=1, unit_cost=5),
    ], scope_items=[ScopeItem(id="si-1", finish_tag="LVT-1", flooring_type="lvt", measure=Measure(area_sf=20))]))
    other = TestClient(main.app)
    other.cookies.set("spline_session", users.make_token("Sam Estimator"))
    return TestClient(main.app), other


def _edit(client, fields, base_rev=None, **extra):
    body = {"target": "addon_update", "id": "ad-1", "fields": fields, **extra}
    if base_rev is not None:
        body["base_rev"] = base_rev
    return client.post("/api/projects/p1/edit", json=body)


def _bytes():
    root = store.PROJECTS_DIR / "p1"
    return {name: (root / name).read_bytes() if (root / name).exists() else None
            for name in ("model.json", "decisions.json", "project.json")}


def test_same_financial_field_returns_both_values_and_writes_nothing(ws):
    me, other = ws
    _edit(other, {"qty": 2}, 1).raise_for_status()
    before = _bytes()
    response = _edit(me, {"qty": 3}, 1)
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["error"] == "field_conflict" and detail["base_rev"] == 1 and detail["current_rev"] == 2
    [conflict] = detail["conflicts"]
    assert conflict == {"target": "addon", "id": "ad-1", "field": "qty", "yours": 3, "theirs": 2,
                        "changed_by": "Sam Estimator", "changed_at": pipeline.load_decisions("p1")[-1]["ts"]}
    assert _bytes() == before


def test_different_fields_and_cosmetic_fields_apply_with_stale_revisions(ws):
    me, other = ws
    _edit(other, {"qty": 2, "name": "Updated allowance"}, 1).raise_for_status()
    response = _edit(me, {"unit_cost": 8, "name": "Final allowance"}, 1)
    assert response.status_code == 200
    addon = pipeline.load_model("p1").addons[0]
    assert (addon.qty, addon.unit_cost, addon.name) == (2, 8, "Final allowance")


def test_same_actor_and_equal_numeric_values_do_not_conflict(ws):
    me, other = ws
    _edit(me, {"qty": 2}, 1).raise_for_status()
    _edit(me, {"qty": 3}, 1).raise_for_status()
    _edit(other, {"qty": "3"}, 1).raise_for_status()
    assert pipeline.load_model("p1").addons[0].qty == 3


def test_latest_self_write_supersedes_an_older_other_actor_write(ws):
    me, other = ws
    _edit(other, {"qty": 2}, 1).raise_for_status()
    _edit(me, {"qty": 3}).raise_for_status()
    _edit(me, {"qty": 4}, 1).raise_for_status()
    assert pipeline.load_model("p1").addons[0].qty == 4


def test_no_base_revision_preserves_legacy_behavior(ws):
    me, other = ws
    _edit(other, {"qty": 2}).raise_for_status()
    _edit(me, {"qty": 3}).raise_for_status()
    assert pipeline.load_model("p1").addons[0].qty == 3


def test_if_match_and_body_precedence(ws):
    me, other = ws
    _edit(other, {"qty": 2}, 1).raise_for_status()
    body = {"target": "addon_update", "id": "ad-1", "fields": {"qty": 3}}
    assert me.post("/api/projects/p1/edit", json=body, headers={"If-Match": '"1"'}).status_code == 409
    response = me.post("/api/projects/p1/edit", json={**body, "base_rev": 2}, headers={"If-Match": '"1"'})
    assert response.status_code == 200
    assert me.post("/api/projects/p1/edit", json={**body, "base_rev": None}, headers={"If-Match": '"1"'}).status_code == 200
    assert me.post("/api/projects/p1/edit", json=body, headers={"If-Match": "invalid"}).status_code == 400


@pytest.mark.parametrize("bad", [-1, True, "1", 1.5])
def test_invalid_revisions_cannot_disable_checks(ws, bad):
    me, _ = ws
    before = _bytes()
    response = me.post("/api/projects/p1/edit", json={"target": "notes", "fields": {"notes": "changed"}, "base_rev": bad})
    assert response.status_code == 422
    assert _bytes() == before


def test_future_revision_is_rejected(ws):
    me, _ = ws
    before = _bytes()
    assert _edit(me, {"qty": 2}, 100).status_code == 409
    assert _bytes() == before


@pytest.mark.parametrize("method,path,body", [
    ("POST", "scope-measure", {"scope_item_id": "si-1", "area_sf": 40}),
    ("POST", "container-rounding", {"mode": "job"}),
    ("POST", "estimating-rules", {"rule": "pattern_waste", "mode": "decision"}),
    ("POST", "attic-stock", {"requirements": []}),
    ("POST", "rfq", {}), ("PATCH", "rfq", {"subject_overrides": {"synthetic": "Update"}}),
    ("POST", "site-walk", {}), ("POST", "canvas/commit", {}),
])
def test_whole_model_routes_refuse_stale_inputs_before_any_write(ws, method, path, body):
    me, other = ws
    _edit(other, {"qty": 2}, 1).raise_for_status()
    before = _bytes()
    response = me.request(method, f"/api/projects/p1/{path}", json={**body, "base_rev": 1})
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error"] == "stale_model_rev"
    assert _bytes() == before


def test_batch_conflict_cannot_partially_append_or_project(ws):
    me, other = ws
    _edit(other, {"qty": 2}, 1).raise_for_status()
    before = _bytes()
    actor = actor_fields({"name": "Pat Manager", "role": "precon_manager"})
    with pytest.raises(HTTPException) as failure:
        pipeline.record_and_project("p1", [
            {"target": "notes", "fields": {"notes": "Must not apply"}},
            {"target": "addon_update", "id": "ad-1", "fields": {"qty": 3}},
        ], actor=actor, base_rev=1)
    assert failure.value.status_code == 409 and _bytes() == before


def test_simultaneous_financial_edits_have_one_winner(ws):
    start = threading.Barrier(2)
    def write(client, qty):
        start.wait(timeout=5)
        return _edit(client, {"qty": qty}, 1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(write, ws[0], 2), pool.submit(write, ws[1], 3)]
        responses = [future.result(timeout=10) for future in futures]
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert len(pipeline.load_decisions("p1")) == 1
    winner = next(i for i, r in enumerate(responses) if r.status_code == 200)
    assert pipeline.load_model("p1").addons[0].qty == (2, 3)[winner]


def test_price_labels_and_legacy_margin_aliases_are_independent_when_appropriate(ws):
    me, other = ws
    other.post("/api/projects/p1/edit", json={"target": "finish_price", "fields": {"label": "Finish A", "price": 2}, "base_rev": 1}).raise_for_status()
    me.post("/api/projects/p1/edit", json={"target": "finish_price", "fields": {"label": "Finish B", "price": 3}, "base_rev": 1}).raise_for_status()
    r = me.post("/api/projects/p1/edit", json={"target": "finish_price", "fields": {"label": " finish  A ", "price": 4}, "base_rev": 1})
    assert r.status_code == 409
    other.post("/api/projects/p1/edit", json={"target": "margin", "fields": {"margin_pct": 10}}).raise_for_status()
    r = me.post("/api/projects/p1/edit", json={"target": "margin", "fields": {"material_margin_pct": 12}, "base_rev": 3})
    assert r.status_code == 409


def test_transport_metadata_is_not_a_decision_field(ws):
    me, _ = ws
    me.post("/api/projects/p1/general", json={"moisture_testing_specified": True, "base_rev": 1}).raise_for_status()
    assert "base_rev" not in pipeline.load_decisions("p1")[-1]["fields"]


def test_stale_csv_import_does_not_change_project_or_model(ws):
    me, other = ws
    _edit(other, {"qty": 2}, 1).raise_for_status()
    before = _bytes()
    data = "Item Name,Takeoff Name,Plan Name,Takeoff Quantity,Purchase Unit,Measured Quantity,Takeoff Unit\nLVT,LVT-1,Plan A,20,SF,20,SF\n"
    r = me.post("/api/projects/p1/takeoff-csv", files={"file": ("synthetic.csv", data, "text/csv")}, headers={"If-Match": '"1"'})
    assert r.status_code == 409 and _bytes() == before


def test_document_rebuild_cannot_write_annotations_before_a_revision_refusal(ws):
    me, other = ws
    me.put("/api/projects/p1/canvas/annotations", json={"conditions": [
        {"id": "c1", "finish_tag": "LVT-1", "flooring_type": "lvt", "buildup": []},
    ], "shapes": []}).raise_for_status()
    _edit(other, {"qty": 2}, 1).raise_for_status()
    before = _bytes()
    ann = main._ann_path("p1").read_bytes()
    response = me.post("/api/projects/p1/canvas/rebuild-from-documents", json={"condition_id": "c1", "base_rev": 1})
    assert response.status_code == 409
    assert _bytes() == before and main._ann_path("p1").read_bytes() == ann


def test_scope_measure_with_current_base_rev_applies_and_logs_no_base_rev(ws):
    """Merge regression: scope-measure records a decision (estimating-correctness path);
    the concurrency token must gate the write but never be stored as a measure field."""
    me, _ = ws
    rev = me.get("/api/projects/p1/model/rev").json()["rev"]
    r = me.post("/api/projects/p1/scope-measure", json={"scope_item_id": "si-1", "area_sf": 44, "base_rev": rev})
    assert r.status_code == 200, r.text
    last = pipeline.load_decisions("p1")[-1]
    assert last["fields"] == {"area_sf": 44.0} and last["by"]
    stale = me.post("/api/projects/p1/scope-measure", json={"scope_item_id": "si-1", "area_sf": 50, "base_rev": rev})
    assert stale.status_code == 409
