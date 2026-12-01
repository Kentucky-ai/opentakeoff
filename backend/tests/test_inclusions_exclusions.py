"""Inclusions/exclusions — edit targets and guide rendering — and the retired scratchpad:
old projects that carry it still load and replay. No Claude, no network."""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.export_html import render_guide_html
from modules.estimator_guide.model import (
    FlooringType, Measure, ScopeItem, ScopeStatus, WorksheetModel,
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    return TestClient(main.app), tmp_path


def test_inclusions_exclusions_edit_targets(client):
    c, tmp = client
    r = c.post("/api/projects/p1/edit", json={"target": "exclusions", "fields": {
        "exclusions": ["asbestos/hazmat abatement — by others"]}})
    assert r.status_code == 200
    r = c.post("/api/projects/p1/edit", json={"target": "inclusion_add", "fields": {
        "text": "CT-2 — porcelain tile per finish schedule"}})
    assert r.status_code == 200
    saved = json.loads((tmp / "p1" / "model.json").read_text())
    assert saved["exclusions"] == ["asbestos/hazmat abatement — by others"]
    assert saved["inclusions"] == ["CT-2 — porcelain tile per finish schedule"]


def test_guide_renders_inclusions_and_stated_exclusions():
    m = WorksheetModel(project_id="p1", project_name="Maple")
    m.scope_items = [
        ScopeItem(id="SI-1", finish_tag="CT-2", flooring_type=FlooringType.porcelain,
                  status=ScopeStatus.present, measure=Measure(area_sf=100)),
        ScopeItem(id="SI-2", finish_tag="WP-1", flooring_type=FlooringType.other,
                  status=ScopeStatus.present, excluded=True,
                  exclude_reason="wall cladding — not Division 9, by others"),
    ]
    m.exclusions = ["asbestos/hazmat abatement — by others"]
    for mode in ("full", "gc_digest"):
        html = render_guide_html(m, {}, mode=mode)
        # inclusions fall back to live scope; excluded scope is a STATED exclusion line
        assert "CT-2" in html
        assert "wall cladding — not Division 9, by others" in html
        assert "asbestos/hazmat abatement — by others" in html
    full = render_guide_html(m, {}, mode="full")
    assert "Inclusions" in full
    # curated list wins over the scope fallback
    m.inclusions = ["Div-9 flooring per finish schedule: CT-2 only"]
    assert "CT-2 only" in render_guide_html(m, {}, mode="full")


def test_retired_scratchpad_old_projects_still_load_and_replay(client):
    c, tmp = client
    # a model.json and decision log written while the scratchpad existed
    pipeline.save_model("p1", WorksheetModel(project_id="p1"))
    raw = json.loads((tmp / "p1" / "model.json").read_text())
    raw["scratch"] = [{"id": "scr-1", "kind": "note", "text": "old pad entry", "attachments": []}]
    (tmp / "p1" / "model.json").write_text(json.dumps(raw))
    assert pipeline.load_model("p1") is not None
    fresh = WorksheetModel(project_id="p1")
    pipeline._apply_decisions(fresh, [{"target": "scratch_add", "id": "scr-1", "fields": {"text": "old"}},
                                      {"target": "scratch_delete", "id": "scr-1", "fields": {}}])
    assert "scratch" not in fresh.model_dump()
    # new scratchpad writes are refused
    r = c.post("/api/projects/p1/edit", json={"target": "scratch_add", "id": "scr-2", "fields": {"text": "x"}})
    assert r.status_code == 400
