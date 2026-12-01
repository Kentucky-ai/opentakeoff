"""Bound bytes, scope isolation and real durable-queue replay; no model calls."""
import copy
import hashlib
import json

from fastapi import HTTPException
import pdfdoc
import pytest

import background_jobs
import config
import jobs
import project_scope
import store
import suite_extraction as adapter
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import Measure, ScopeItem, WorksheetModel
from test_project_access import team
from test_db import database

PACKAGES = [
    {"id": "floors", "label": "Flooring", "trade": "flooring", "suite_id": "flooring"},
    {"id": "walls", "label": "Drywall", "trade": "drywall", "suite_id": "drywall"},
    {"id": "second-floor", "label": "Flooring phase B", "trade": "flooring", "suite_id": "flooring"},
]


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setenv("OTP_COLLAB_STORE", "files")
    monkeypatch.setattr(background_jobs, "wake_worker", lambda: None)
    pid = store.create_project("Fictional shared-source package")['id']
    source = store.PROJECTS_DIR / pid / "source" / "owned.pdf"
    with pdfdoc.open() as pdf:
        pdf.new_page(width=100, height=100)
        pdf.save(source)
    store.update_project(pid, source_files=[{"name": source.name, "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}],
        work_packages=PACKAGES, active_work_package_id="floors", work_package_version=1)
    pipeline.save_model(pid, WorksheetModel(project_id=pid, scope_items=[
        ScopeItem(id="manual-wall", trade="drywall", work_package_id="walls", finish_tag="A-1", measure=Measure(wall_sf=160)),
    ]))
    return pid, source


def test_binding_retains_all_sources_and_refuses_replacement_bytes(project):
    pid, source = project
    binding = adapter.capture(pid)
    assert binding["adapter"] == "flooring.legacy.v1" and binding["package"]["id"] == "floors"
    assert binding["sources"] == [{"file": "owned.pdf", "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}]
    original = source.read_bytes()
    with adapter.bound(pid, binding):
        assert len(pipeline._source_pdfs(pid)) == 1
        source.write_bytes(original + b"\n% fictional replacement")
        with pytest.raises(HTTPException):
            pipeline._source_pdfs(pid)
    assert adapter.CURRENT.get() is None


@pytest.mark.parametrize("change", ["package", "version", "manifest"])
def test_changed_context_refuses_before_any_provider_or_scope_publication(project, monkeypatch, change):
    pid, _ = project
    binding = adapter.capture(pid)
    before = pipeline.model_bytes(pid)
    if change == "package": store.update_project(pid, active_work_package_id="walls")
    if change == "version": store.update_project(pid, work_package_version=2)
    if change == "manifest": store.update_project(pid, source_files=[])
    monkeypatch.setattr(pipeline, "run_extraction", lambda *args, **kwargs: pytest.fail("provider dispatch must be refused"))
    jobs._run(pid, False, {}, False, binding)
    assert jobs.status(pid)["state"] == "error"
    assert pipeline.model_bytes(pid) == before


def test_same_tag_scope_survives_both_parse_publications_and_idempotent_rerun(project):
    pid, _ = project
    binding = adapter.capture(pid)
    before = pipeline.load_model(pid).scope_items[0].model_dump()
    with adapter.bound(pid, binding):
        parsed = WorksheetModel(project_id=pid, scope_items=[ScopeItem(id="parsed-A1", finish_tag="A-1", measure=Measure(area_sf=200))])
        adapter.isolate_scope(pid, parsed)
        assert parsed.scope_items[0].model_dump() == before
        floor_id = parsed.scope_items[1].id
        assert parsed.scope_items[1].work_package_id == "floors" and parsed.scope_items[1].trade == ""
        pipeline.save_model(pid, parsed)
        # Simulate an old engine doing a tag join. Publication restores foreign geometry.
        parsed.scope_items[0].measure.wall_sf = 999
        adapter.preserve_other_packages(pid, parsed)
        assert parsed.scope_items[0].model_dump() == before
        rerun = WorksheetModel(project_id=pid, scope_items=[ScopeItem(id="parsed-A1", finish_tag="A-1", measure=Measure(area_sf=200))])
        adapter.isolate_scope(pid, rerun)
        assert [row.id for row in rerun.scope_items] == ["manual-wall", floor_id]
        pipeline.save_raw(pid, {"finish_schedule": [{"tag": "A-1"}]})
        assert pipeline.load_raw(pid)["finish_schedule"][0]["tag"] == "A-1"
    store.update_project(pid, active_work_package_id="second-floor", work_package_version=2)
    with adapter.bound(pid, adapter.capture(pid)):
        assert pipeline.load_raw(pid) is None  # No other package's raw facts are overwritten/adopted.
        parsed = WorksheetModel(project_id=pid, scope_items=[ScopeItem(id="parsed-A1", finish_tag="A-1")])
        adapter.isolate_scope(pid, parsed)
        assert len({row.id for row in parsed.scope_items}) == 3
        assert {row.work_package_id for row in parsed.scope_items} == {"walls", "floors", "second-floor"}


def test_unsupported_adapter_and_responsibility_policy_refuse(project):
    pid, _ = project
    store.update_project(pid, active_work_package_id="walls")
    with pytest.raises(HTTPException, match="released extraction adapter"):
        adapter.capture(pid)
    packages = copy.deepcopy(PACKAGES);packages[0]["scope_ownership"] = "by_others"
    store.update_project(pid, work_packages=packages, active_work_package_id="floors")
    with pytest.raises(HTTPException, match="responsibility"):
        adapter.capture(pid)


def test_durable_job_serializes_the_exact_binding_and_restart_rechecks_it(project, monkeypatch):
    pid, _ = project
    monkeypatch.setattr(jobs, "_check_cost_caps", lambda pid: None)
    monkeypatch.setattr("parse_admission.reserve", lambda *args: None)
    binding = adapter.capture(pid)
    jobs.start_parse(pid, do_crossref=False)
    job = background_jobs.claim("restarted-worker")
    try:
        assert job["args"][-1] == binding
        store.update_project(pid, active_work_package_id="walls", work_package_version=2)
        background_jobs.execute(job)
        assert background_jobs.status(pid)["state"] == "error"
    finally:
        if not job["lock"].closed: job["lock"].close()


def test_legacy_flooring_parse_preserves_existing_generic_manual_scope(project):
    pid, _ = project
    record = store.get_project(pid)
    for key in ("work_packages", "work_package_version", "active_work_package_id"): record.pop(key, None)
    (store.PROJECTS_DIR / pid / "project.json").write_text(json.dumps(record))
    before = pipeline.load_model(pid).scope_items[0]
    before.work_package_id = ""
    pipeline.save_model(pid, WorksheetModel(project_id=pid, scope_items=[before]))
    with adapter.bound(pid, None):
        parsed = WorksheetModel(project_id=pid, scope_items=[ScopeItem(id="legacy-floor", finish_tag="A-1")])
        adapter.isolate_scope(pid, parsed)
        assert parsed.scope_items[0].model_dump() == before.model_dump()
        assert parsed.scope_items[1].id == "legacy-floor"


def test_real_publication_refuses_context_changed_during_assembly(project, monkeypatch):
    pid, _ = project
    before = pipeline.model_bytes(pid)
    def changed(*args):
        store.update_project(pid, active_work_package_id="walls", work_package_version=2)
        return WorksheetModel(project_id=pid, scope_items=[ScopeItem(id="new-floor", finish_tag="A-1")])
    monkeypatch.setattr(pipeline, "assemble", changed)
    with adapter.bound(pid, adapter.capture(pid)):
        with pytest.raises(HTTPException):
            pipeline._assemble_and_save({}, pid, store.get_project(pid), [])
    assert pipeline.model_bytes(pid) == before
    assert not (store.PROJECTS_DIR / pid / "suite_scope/floors/raw.json").exists()


def test_package_scope_persists_in_real_postgres_without_moving_foreign_measure(team):
    pid, _ = team
    import db
    from measurement_metadata import MethodRef
    store.update_project(pid, work_packages=PACKAGES, active_work_package_id="floors", work_package_version=1)
    value = WorksheetModel(project_id=pid, scope_items=[
        ScopeItem(id="wall", trade="drywall", work_package_id="walls", measure=Measure(wall_sf=160)),
        ScopeItem(id="floor", trade="flooring", work_package_id="floors", method=MethodRef(id="flooring.extraction", version="1"), measure=Measure(area_sf=200)),
    ])
    pipeline.save_model(pid, value)
    db.close()
    restored = pipeline.load_model(pid)
    assert [(row.work_package_id, row.measure.wall_sf, row.measure.area_sf) for row in restored.scope_items] == [("walls", 160, None), ("floors", None, 200)]


def test_explicit_legacy_adoption_and_accepted_geometry_survive_reparse_with_stable_ids(project):
    pid, _ = project
    current = pipeline.load_model(pid)
    current.scope_items.append(ScopeItem(id="old-floor", finish_tag="A-1", measure=Measure(area_sf=200, source="takeoff")))
    pipeline.save_model(pid, current)
    with pytest.raises(HTTPException, match="explicit package adoption"):
        adapter.capture(pid)
    current.scope_items[-1].work_package_id = "floors"
    current.scope_items[-1].trade = "flooring"
    current.scope_items.append(ScopeItem(id="custom-floor", finish_tag="CUSTOM", trade="flooring", work_package_id="floors", measure=Measure(area_sf=50, source="takeoff")))
    pipeline.save_model(pid, current)
    with adapter.bound(pid, adapter.capture(pid)):
        parsed = WorksheetModel(project_id=pid, scope_items=[ScopeItem(id="new-content-id", finish_tag="A-1")])
        adapter.isolate_scope(pid, parsed)
        assert {row.id for row in parsed.scope_items} == {"manual-wall", "old-floor", "custom-floor"}
        assert next(row for row in parsed.scope_items if row.id == "old-floor").measure.area_sf == 200
        assert next(row for row in parsed.scope_items if row.id == "custom-floor").measure.area_sf == 50


def test_general_fact_fragment_cannot_bypass_a_missing_suite_adapter(project):
    pid, _ = project
    store.update_project(pid, active_work_package_id="walls")
    before = pipeline.model_bytes(pid)
    with pytest.raises(HTTPException, match="bound extraction adapter"):
        pipeline.ingest_fragment(pid, {"scope_items": [{"tag": "A-1"}]})
    assert pipeline.model_bytes(pid) == before


def test_scoped_legacy_flooring_keeps_the_real_recipe_quantities(project):
    from modules.estimator_guide.engines import takeoff
    from modules.estimator_guide.model import FlooringType, ScopeStatus
    from modules.estimator_guide import scope_adapter
    pid, _ = project
    original = pipeline.load_model(pid)
    floor = ScopeItem(id="accepted-lvt", finish_tag="LVT-1", work_package_id="floors",
        flooring_type=FlooringType.lvt, status=ScopeStatus.present,
        measure=Measure(area_sf=200, perimeter_lf=60, source="takeoff"))
    original.scope_items.append(floor)
    takeoff.run_takeoff(original)
    before = [(row.role, row.item, row.unit, row.qty, row.needs_qty) for row in original.estimate_lines if row.scope_item_ref == floor.id]
    assert before
    pipeline.save_model(pid, original)
    with adapter.bound(pid, adapter.capture(pid)):
        parsed = WorksheetModel(project_id=pid, scope_items=[ScopeItem(id="new-content", finish_tag="LVT-1",
            flooring_type=FlooringType.lvt, status=ScopeStatus.present)])
        adapter.isolate_scope(pid, parsed)
        pipeline.apply_estimating_rules(parsed)  # The real publication tail applies the same project modes.
        takeoff.run_takeoff(parsed)
        after = [(row.role, row.item, row.unit, row.qty, row.needs_qty) for row in parsed.estimate_lines if row.scope_item_ref == floor.id]
        assert after == before
        restored = next(row for row in parsed.scope_items if row.id == floor.id)
        assert restored.trade == "" and restored.work_package_id == "floors"
        view = scope_adapter.project_view(pid, parsed, store.get_project(pid))
        assert next(row for row in view.scopes if row.id == floor.id).trade == "flooring"


def test_unchanged_package_selection_preserves_inflight_source_binding(project):
    pid, _ = project
    before = background_jobs.source_stamp(pid)
    context = project_scope.projection(store.get_project(pid))
    body = project_scope.ProjectScope(work_packages=context['work_packages'],
                                     active_work_package_id=context['active_work_package_id'],
                                     base_version=context['version'])
    assert project_scope.update(pid, body) == context
    assert background_jobs.source_stamp(pid) == before
    assert adapter.capture(pid)['package_version'] == context['version']
    body.active_work_package_id = 'walls'
    changed = project_scope.update(pid, body)
    assert changed['version'] == context['version'] + 1
    assert background_jobs.source_stamp(pid) != before
