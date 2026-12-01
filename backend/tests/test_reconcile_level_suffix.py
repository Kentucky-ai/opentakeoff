"""A floor-split condition lands on the scheduled row it was split from.

"LVP-02 — 2nd Floor" is LVP-02 drawn on the second floor. Send to Scope used to
treat it as an unknown finish and stop to ask, every time, for every floor. The
level suffix is stripped for MATCHING only; the condition keeps the tag it was typed with.
No Claude, no network.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.extract_merge import level_base_tag
from modules.estimator_guide.model import (
    FlooringType, Measure, ScopeItem, ScopeStatus, WorksheetModel,
)


@pytest.mark.parametrize("tag,base", [
    ("LVP-02 — 2nd Floor", "LVP-02"),
    ("LVP-02 – 3rd floor", "LVP-02"),
    ("CPT-04 - 1st Floor", "CPT-04"),
    ("CT-02 — Ground", "CT-02"),
    ("CPT-1 - Level 3", "CPT-1"),
    ("LVT-1 — L2", "LVT-1"),
    ("RUB-01 — Second Floor", "RUB-01"),
])
def test_level_suffix_is_stripped(tag, base):
    assert level_base_tag(tag) == base


@pytest.mark.parametrize("tag", [
    "LVP-02", "LVT 2", "CPT-2ND", "TR-CPT-CT", "LIB-FP-TBD — RFI", "WT-1 - matte", "", None,
    "CT-01 —",            # a dangling separator is not a level
])
def test_tags_without_a_level_suffix_are_left_alone(tag):
    assert level_base_tag(tag) == ""


def _model() -> WorksheetModel:
    m = WorksheetModel(project_id="p1", project_name="Allen")
    m.scope_items = [
        ScopeItem(id="SI-lvp2", finish_tag="LVP-02", flooring_type=FlooringType.lvt,
                  status=ScopeStatus.present, measure=Measure(area_sf=0)),
        ScopeItem(id="SI-lvp1", finish_tag="LVP-01", flooring_type=FlooringType.lvt,
                  status=ScopeStatus.present, measure=Measure(area_sf=0)),
    ]
    takeoff_engine.run_takeoff(m)
    return m


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Allen"}))
    (tmp_path / "p1" / "model.json").write_text(json.dumps(_model().model_dump(by_alias=True)))
    return TestClient(main.app)


_ANN = {
    "conditions": [
        {"id": "c2", "finish_tag": "LVP-02 — 2nd Floor", "flooring_type": "lvt"},
        {"id": "c3", "finish_tag": "LVP-02 — 3rd Floor", "flooring_type": "lvt"},
        {"id": "cx", "finish_tag": "LIB-FP-TBD — 3rd Floor", "flooring_type": "lvt"},
    ],
    "shapes": [
        {"id": "s1", "condition_id": "c2", "measure_role": "floor_area", "computed": {"area_sf": 866, "perimeter_lf": 400}},
        {"id": "s2", "condition_id": "c3", "measure_role": "floor_area", "computed": {"area_sf": 373, "perimeter_lf": 200}},
        {"id": "s3", "condition_id": "cx", "measure_role": "floor_area", "computed": {"area_sf": 10, "perimeter_lf": 12}},
    ],
}


def test_reconcile_preview_does_not_ask_about_a_floor_split(client):
    assert client.put("/api/projects/p1/canvas/annotations", json=_ANN).status_code == 200
    res = client.get("/api/projects/p1/canvas/reconcile").json()
    by = {r["condition_id"]: r for r in res["resolutions"]}
    for cid in ("c2", "c3"):
        assert by[cid]["status"] == "tag" and by[cid]["via"] == "level"
        assert by[cid]["scope_item"]["id"] == "SI-lvp2"
        assert by[cid]["candidates"] == []
    # a suffixed tag whose base is NOT in the scope is still a real question
    assert by["cx"]["status"] == "new"
    assert res["needs_review"] == 1


def test_commit_sums_both_floors_onto_the_scheduled_row(client):
    assert client.put("/api/projects/p1/canvas/annotations", json=_ANN).status_code == 200
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
    m = pipeline.load_model("p1")
    by_tag = {s.finish_tag: s for s in m.scope_items}
    assert by_tag["LVP-02"].measure.area_sf == pytest.approx(866 + 373)
    assert "LVP-02 — 2nd Floor" not in by_tag and "LVP-02 — 3rd Floor" not in by_tag
    assert by_tag["LVP-01"].measure.area_sf == 0      # the neighbour it used to offer is untouched
