"""Source indexing remains available without paid keys or flooring derivation."""
import hashlib
from conftest import hosted_models_on
import json
import os
from pathlib import Path
import time

import pytest
from fastapi.testclient import TestClient
import pdfdoc

import agent_tools
import claude
import jobs
import main
import plan_index
import store
import suites
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import Measure, ScopeItem, WorksheetModel
from test_agent_runs import files


def source(pid):
    path = store.PROJECTS_DIR / pid / "source" / "plan.pdf"
    with pdfdoc.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 40), "E-101 ELECTRICAL PLAN")
        pdf.new_page()  # a scanned/blank page must remain disclosed
        pdf.save(path)
    store.update_project(pid, source_files=[{"name": "plan.pdf", "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "pages": 2}])


def finished(pid):
    deadline = time.monotonic() + 60
    while plan_index.running(pid) and time.monotonic() < deadline:
        time.sleep(.05)
    assert not plan_index.running(pid), "index did not finish within fixture deadline"
    return jobs.status(pid)


@pytest.fixture
def no_paid(monkeypatch):
    monkeypatch.setattr(claude, "is_configured", lambda: False)
    monkeypatch.setattr(jobs, "_check_cost_caps", lambda *a: pytest.fail("paid cap path reached by indexing"))
    monkeypatch.setattr(jobs, "_launch", lambda *a: pytest.fail("paid extraction job launched"))
    monkeypatch.setattr(pipeline, "run_extraction", lambda *a, **k: pytest.fail("trade extraction reached"))


@pytest.mark.parametrize("mode", ("index",))
def test_flooring_off_native_index_has_no_paid_work_and_preserves_model_and_annotations(files, no_paid, mode):
    suites.set_enabled(set())
    pid = store.create_project("Fictional core document check")["id"]
    source(pid)
    value = WorksheetModel(project_id=pid, scope_items=[ScopeItem(id="concrete", trade="concrete",
        measure=Measure(volume_cy=4.5), buildup=[])])
    pipeline.save_model(pid, value, "Pat Manager")
    before = pipeline.model_path(pid).read_bytes()
    ann = main._read_annotations(pid)
    response = TestClient(main.app).post(f"/api/projects/{pid}/parse", params={"mode": mode})
    assert response.status_code == 200 and response.json()["mode"] == "index"
    result = finished(pid)
    assert result["state"] == "done" and result["trade_model_generated"] is False
    assert result["coverage"]["pages_indexed"] == 2
    assert result["coverage"]["scanned_pages"] == ["plan.pdf#2"]
    assert result["native_text_complete"] is False
    assert pipeline.model_path(pid).read_bytes() == before and main._read_annotations(pid) == ann
    jobs.JOBS.pop(pid, None)  # native status survives lost process-local job memory
    assert TestClient(main.app).get(f"/api/projects/{pid}/parse-status").json()["mode"] == "index"


def test_explicit_extraction_still_requires_its_package_and_index_rejects_paid_grant(files, no_paid):
    suites.set_enabled(set())
    pid = store.create_project("Fictional protected read check")["id"]
    source(pid)
    client = TestClient(main.app)
    response = client.post(f"/api/projects/{pid}/parse?mode=extract")
    assert response.status_code == 422 and response.json()["detail"] == "Pick the pages to read"
    response = client.post(f"/api/projects/{pid}/parse?mode=index&approval_id=paid-reference")
    assert response.status_code == 422 and not plan_index.running(pid)
    assert client.post(f"/api/projects/{pid}/parse?mode=unknown").status_code == 422


def test_unsupported_source_types_do_not_claim_complete_native_coverage(files, no_paid, monkeypatch):
    pid = store.create_project("Fictional mixed source check")["id"]
    source(pid)
    record = store.get_project(pid)
    store.update_project(pid, source_files=record["source_files"] + [{"name": "scan.png"}])
    monkeypatch.setattr(plan_index, "summary", lambda *a, **k: {"state": "ready", "files": [{"indexed": True}], "scanned_pages": [], "pages_indexed": 2})
    result = jobs._index_status(pid)
    assert result["coverage"]["unsupported_sources"] == ["scan.png"] and not result["native_text_complete"]


def test_indexing_is_advertised_as_core_without_expanding_paid_authority(files):
    from agent_runtime.tool_effects import Effect, effects_for
    suites.set_enabled(set())
    assert "start_parse" in {s["name"] for s in agent_tools.schemas(project_open=True)}
    assert Effect.PAID_WORK not in effects_for("start_parse", {"mode": "index", "confirmed": True}).effects
    assert Effect.PAID_WORK in effects_for("start_parse", {"mode": "extract", "confirmed": True}).effects


