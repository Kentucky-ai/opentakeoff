"""A condition renamed on the canvas is called by its new name everywhere (tester 2026-12-15): UNASSIGNED FLOOR renamed to
CPT-2 kept its old name in the scope list, Fill from the scope, the open questions and the proposal, because the commit
found the scope item by the condition's link (scope_item_id) and kept the item's old tag: the rename carried to the item
(the panel's recorded edit) only for a condition with no link. Fictional project and names."""
import json

import pytest
from fastapi.testclient import TestClient

import main
import store
from conftest import put_ann
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional clinic"}))
    pipeline.save_model("p1", WorksheetModel(project_id="p1", labor_margin_pct=0, material_margin_pct=0,
                                             tax_rate_pct=0, freight_rate_pct=0))
    return TestClient(main.app)


def _shape(sid, cid, sf):
    return {"id": sid, "condition_id": cid, "measure_role": "floor_area", "computed": {"area_sf": sf, "perimeter_lf": 80},
            "origin": {"reviewed": True}}


def _rename(cond, tag, sid):
    """What the Conditions panel does: the tag changes and the edit is recorded on the condition (linked to its item)."""
    return {**cond, "finish_tag": tag, "scope_item_id": sid,
            "edits": [*(cond.get("edits") or []), {"field": "finish_tag", "from": cond["finish_tag"], "to": tag,
                                                   "ts": "2026-12-15T10:00:00Z"}]}


def _send(client):
    r = client.post("/api/projects/p1/canvas/commit", json={"fingerprints": {}})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("trade", ["", "flooring"])
def test_a_renamed_linked_condition_renames_its_scope_item_lines_and_questions(client, trade):
    cond = {"id": "c1", "finish_tag": "UNASSIGNED FLOOR", "trade": trade, "measure_kind": "area", "params": {}, "buildup": []}
    shapes = [_shape("s1", "c1", 400)]
    assert put_ann(client, {"conditions": [cond], "shapes": shapes}).status_code == 200
    sid = _send(client)["committed"][0]["scope_item_id"]
    # an open question naming the holding tag, as the floor model raises it
    q = {"title": "Floor finish for 104 (400 SF): not given on the plans",
         "context": "No room tag gives this area's floor finish; it is carried as UNASSIGNED FLOOR.",
         "options": [{"key": "A", "label": "UNASSIGNED FLOOR"}, {"key": "B", "label": "No floor work in our scope here"}]}
    from modules.estimator_guide import questions as Q
    rec = {"ts": "2026-12-15T00:00:00+00:00", "target": "question_raise", "id": "Q-floor-104", "fields": q}
    model = pipeline.load_model("p1")
    Q.apply(model, "question_raise", "Q-floor-104", q)
    pipeline.save_model("p1", model)
    pipeline.save_decisions("p1", pipeline.load_decisions("p1") + [rec])
    # renamed on the canvas, the link kept
    renamed = _rename(cond, "CPT-2", sid)
    assert put_ann(client, {"conditions": [renamed], "shapes": shapes}).status_code == 200
    out = _send(client)
    assert [row["finish_tag"] for row in out["committed"]] == ["CPT-2"]
    model = pipeline.load_model("p1")
    assert [(si.id, si.finish_tag) for si in model.scope_items] == [(sid, "CPT-2")]
    assert {ln.finish_tag for ln in model.estimate_lines} == {"CPT-2"}
    priced = client.post("/api/projects/p1/priced-estimate").json()
    assert {ln["finish_tag"] for ln in priced["lines"]} == {"CPT-2"}
    (question,) = model.questions
    assert "UNASSIGNED FLOOR" not in json.dumps(question.model_dump())
    assert question.options[0].label == "CPT-2" and "carried as CPT-2" in question.context
    # the words are in the decisions log: a replay (reparse) keeps them, and the item's new name
    replayed = pipeline.load_model("p1")
    replayed.questions = []
    for si in replayed.scope_items:
        si.finish_tag = "UNASSIGNED FLOOR"
    replayed = pipeline._apply_decisions(replayed, pipeline.load_decisions("p1"))
    assert replayed.questions[0].options[0].label == "CPT-2"
    assert [si.finish_tag for si in replayed.scope_items] == ["CPT-2"]


def test_a_second_condition_still_on_the_old_name_keeps_it(client):
    a = {"id": "c1", "finish_tag": "CPT-1", "trade": "flooring", "measure_kind": "area", "params": {}, "buildup": []}
    b = {**a, "id": "c2"}
    shapes = [_shape("s1", "c1", 100), _shape("s2", "c2", 200)]
    assert put_ann(client, {"conditions": [a, b], "shapes": shapes}).status_code == 200
    sid = _send(client)["committed"][0]["scope_item_id"]
    assert put_ann(client, {"conditions": [_rename(a, "CPT-9", sid), {**b, "scope_item_id": sid}],
                            "shapes": shapes}).status_code == 200
    _send(client)
    assert next(si for si in pipeline.load_model("p1").scope_items if si.id == sid).finish_tag == "CPT-1"


def test_a_new_condition_under_the_old_name_gets_its_own_item(client):
    cond = {"id": "c1", "finish_tag": "UNASSIGNED FLOOR", "trade": "flooring", "measure_kind": "area", "params": {}, "buildup": []}
    assert put_ann(client, {"conditions": [cond], "shapes": [_shape("s1", "c1", 400)]}).status_code == 200
    sid = _send(client)["committed"][0]["scope_item_id"]
    renamed = _rename(cond, "CPT-2", sid)
    again = {**cond, "id": "c2"}
    shapes = [_shape("s1", "c1", 400), _shape("s2", "c2", 50)]
    assert put_ann(client, {"conditions": [renamed], "shapes": shapes[:1]}).status_code == 200
    _send(client)
    assert put_ann(client, {"conditions": [renamed, again], "shapes": shapes}).status_code == 200
    _send(client)
    items = pipeline.load_model("p1").scope_items
    assert len({si.id for si in items}) == 2
    assert sorted((si.finish_tag, si.measure.area_sf) for si in items) == [("CPT-2", 400), ("UNASSIGNED FLOOR", 50)]


def test_a_link_to_an_item_named_otherwise_leaves_it_its_name(client):
    """No rename recorded: a condition linked onto an item the documents name keeps the item's name."""
    cond = {"id": "c1", "finish_tag": "CPT-1", "trade": "flooring", "measure_kind": "area", "params": {}, "buildup": []}
    assert put_ann(client, {"conditions": [cond], "shapes": [_shape("s1", "c1", 400)]}).status_code == 200
    sid = _send(client)["committed"][0]["scope_item_id"]
    assert put_ann(client, {"conditions": [{**cond, "finish_tag": "cpt one", "scope_item_id": sid}],
                            "shapes": [_shape("s1", "c1", 400)]}).status_code == 200
    _send(client)
    assert [si.finish_tag for si in pipeline.load_model("p1").scope_items] == ["CPT-1"]


def test_a_renamed_condition_s_row_named_by_its_old_tag_takes_the_new_name(client):
    """Retest 2026-12-16: UNASSIGNED FLOOR renamed to LVT-LIVING still read UNASSIGNED FLOOR as the estimate's material
    line, the Materials row, Fill from the scope and the proposal's scope bullet: the condition was born with a finish row
    called by its tag (doc_conditions: no schedule row names the finish), and the rename left that row its old name. A row
    named otherwise keeps its name."""
    row = lambda key, item, role: {"key": key, "item": item, "role": role, "unit": "sf", "basis": "area_sf",  # noqa: E731
                                   "waste_pct": 0.0, "spec": "", "src": "document", "needs_product": role == "finish"}
    cond = {"id": "c1", "finish_tag": "UNASSIGNED FLOOR", "flooring_type": "unknown", "measure_kind": "area", "params": {},
            "buildup": [row("b1", "UNASSIGNED FLOOR", "finish"), row("b2", "Floor prep", "prep")]}
    shapes = [_shape("s1", "c1", 294)]
    assert put_ann(client, {"conditions": [cond], "shapes": shapes}).status_code == 200
    sid = _send(client)["committed"][0]["scope_item_id"]
    assert put_ann(client, {"conditions": [_rename(cond, "LVT-LIVING", sid)], "shapes": shapes}).status_code == 200
    _send(client)
    model = pipeline.load_model("p1")
    (si,) = model.scope_items
    assert si.finish_tag == "LVT-LIVING"
    assert [b.item for b in si.buildup] == ["LVT-LIVING", "Floor prep"]
    assert "UNASSIGNED FLOOR" not in json.dumps([ln.model_dump() for ln in model.estimate_lines])
    priced = client.post("/api/projects/p1/priced-estimate").json()
    assert "UNASSIGNED FLOOR" not in json.dumps(priced["lines"])
    # the canvas's own copy is not rewritten by the send
    ann = client.get("/api/projects/p1/canvas/annotations").json()
    assert ann["conditions"][0]["buildup"][0]["item"] == "UNASSIGNED FLOOR"
