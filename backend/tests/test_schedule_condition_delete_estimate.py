"""Deleting a condition with no quantity takes its estimate lines out (tester 2026-12-15). CT made from a room finish
schedule (no trade, nothing measured) was deleted on the canvas and its "needs a quantity" lines stayed in the estimate,
where nothing could edit or delete them, and the client copy stayed blocked; deleting a measured GWB worked. An item with
no trade has the id the document parse gives its tag, so the commit kept it as if read off the documents. Undo brings the
lines back, and a leftover an earlier send kept in a saved project is named (priced estimate `canvas_orphans`) and goes
on the next send. Fictional project and names."""
import json

import pytest
from fastapi.testclient import TestClient

import main
import store
from conftest import put_ann
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import Measure, WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional clinic"}))
    pipeline.save_model("p1", WorksheetModel(project_id="p1", labor_margin_pct=0, material_margin_pct=0,
                                             tax_rate_pct=0, freight_rate_pct=0))
    return TestClient(main.app)


BU = [{"key": "b1", "item": "Fictional tile", "role": "finish", "unit": "sf", "waste_pct": 0},
      {"key": "b2", "item": "Fictional grout", "role": "sundry", "unit": "sf", "waste_pct": 0}]
CT = {"id": "c1", "finish_tag": "CT", "measure_kind": "area", "params": {}, "buildup": BU,
      "schedule_row": {"title": "ROOM FINISH SCHEDULE", "text": "Fictional ceramic tile"}}
DR = {"id": "c3", "finish_tag": "DR-B", "measure_kind": "count", "params": {}, "buildup": [],
      "schedule_row": {"title": "DOOR SCHEDULE", "marks": ["1", "2"], "qty": 2, "qty_from": "schedule"}}
GWB = {"id": "c2", "finish_tag": "GWB", "trade": "general", "measure_kind": "area", "params": {}, "buildup": []}
SHAPES = [{"id": "s1", "condition_id": "c2", "measure_role": "floor_area", "computed": {"area_sf": 400, "perimeter_lf": 80},
           "origin": {"reviewed": True}}]


def _send(client):
    r = client.post("/api/projects/p1/canvas/commit", json={"fingerprints": {}})
    assert r.status_code == 200, r.text
    return r.json()


def _tags(client):
    return sorted({ln["finish_tag"] for ln in client.post("/api/projects/p1/priced-estimate").json()["lines"]})


def test_deleting_a_schedule_condition_with_no_quantity_takes_its_lines_out(client):
    assert put_ann(client, {"conditions": [CT, DR, GWB], "shapes": SHAPES}).status_code == 200
    _send(client)
    assert _tags(client) == ["CT", "DR-B", "GWB"]
    before = client.get("/api/projects/p1/canvas/annotations").json()["conditions"]
    # the delete's send: CT (no quantity) and DR-B (the schedule's count) leave the estimate like GWB would
    assert put_ann(client, {"conditions": [GWB], "shapes": SHAPES}).status_code == 200
    _send(client)
    assert _tags(client) == ["GWB"]
    assert {si.finish_tag for si in pipeline.load_model("p1").scope_items} == {"GWB"}
    assert "canvas_orphans" not in client.post("/api/projects/p1/priced-estimate").json()
    # undo: the conditions come back and their resend puts the lines back
    assert put_ann(client, {"conditions": before, "shapes": SHAPES}).status_code == 200
    _send(client)
    assert _tags(client) == ["CT", "DR-B", "GWB"]


def test_a_leftover_from_an_earlier_delete_is_named_and_goes_on_the_next_send(client):
    assert put_ann(client, {"conditions": [CT, GWB], "shapes": SHAPES}).status_code == 200
    _send(client)
    # a saved project as an earlier delete left it: CT's item cleared (no measure) and kept, its lines still there
    model = pipeline.load_model("p1")
    ct = next(si for si in model.scope_items if si.finish_tag == "CT")
    ct.measure = Measure()
    pipeline.save_model("p1", model)
    assert put_ann(client, {"conditions": [GWB], "shapes": SHAPES}).status_code == 200
    priced = client.post("/api/projects/p1/priced-estimate").json()
    assert "CT" in {ln["finish_tag"] for ln in priced["lines"]}
    assert priced["canvas_orphans"] == [{"id": ct.id, "tag": "CT"}]
    _send(client)
    assert _tags(client) == ["GWB"]


def test_scope_read_off_the_documents_stays(client):
    """An item with no trade the canvas never measured (read off the documents) is not the canvas's to remove."""
    model = pipeline.load_model("p1")
    from modules.estimator_guide.model import ScopeItem
    model.scope_items.append(ScopeItem(id=main._canvas_scope_id("", "VCT-1"), finish_tag="VCT-1", measure=Measure()))
    pipeline.save_model("p1", model)
    assert put_ann(client, {"conditions": [GWB], "shapes": SHAPES}).status_code == 200
    assert "canvas_orphans" not in client.post("/api/projects/p1/priced-estimate").json()
    _send(client)
    assert "VCT-1" in {si.finish_tag for si in pipeline.load_model("p1").scope_items}


def test_the_delete_send_answers_the_lines_it_removed(client):
    """The canvas's delete receipt ("Deleted CT. Its 2 estimate lines were removed.") counts what the send answers."""
    assert put_ann(client, {"conditions": [CT, GWB], "shapes": SHAPES}).status_code == 200
    assert "removed_lines" not in _send(client)
    assert put_ann(client, {"conditions": [GWB], "shapes": SHAPES}).status_code == 200
    out = _send(client)
    assert [(r["finish_tag"], r["lines"]) for r in out["removed_lines"]] == [("CT", 2)]
    assert "removed_lines" not in _send(client)
