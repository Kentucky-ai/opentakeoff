import copy
from conftest import hosted_models_on
import hashlib
import json
import os
from pathlib import Path

import pdfdoc
import pytest
from fastapi.testclient import TestClient

import main
import store
from test_agent_runs import files


@pytest.fixture
def project(files, monkeypatch):
    # no background index during the turn: whether the Plan Indexer's record had landed by then decided whether the
    # turn looked the question up in the record first (an extra action), so the checks below depended on timing
    import plan_index
    monkeypatch.setattr(plan_index, "schedule", lambda *a, **k: None)
    pid = store.create_project("Fictional quantity check")["id"]
    path = store.PROJECTS_DIR / pid / "source" / "plan.pdf"
    with pdfdoc.open() as pdf:
        pdf.new_page(width=100, height=100)
        pdf.save(path)
    source_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    store.update_project(pid, source_files=[{"name": "plan.pdf", "sha256": source_hash}])
    ann = {"schema": 1, "project_id": pid, "sheets": [{"sheet_id": "plan.pdf", "units_per_px": .5}],
        "conditions": [{"id": "c", "trade": "concrete", "measure_kind": "volume", "params": {"depth_ft": 1}, "multiplier": 2, "buildup": []}],
        "shapes": [{"id": "s", "sheet_id": "plan.pdf", "condition_id": "c", "measure_role": "floor_area",
            "verts_norm": [[0, 0], [.3, 0], [.3, .4], [0, .4]], "computed": {"area_sf": 1200, "perimeter_lf": 140},
            "origin": {"reviewed": False, "source_hash": source_hash}}]}
    main._write_annotations(pid, ann, server_state=True)
    return pid, ann


def check(pid, **params):
    response = TestClient(main.app).get(f"/api/projects/{pid}/canvas/quantity-check", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_current_ruler_matches_saved_geometry_and_does_not_mark_pending_work_complete(project):
    pid, ann = project
    before = copy.deepcopy(main._read_annotations(pid))
    result = check(pid)
    assert result["status"] == "passed" and result["pending_review"]
    assert result["shape_checks"][0]["quantities"] == {"area_sf": 1200, "perimeter_lf": 140}
    assert result["shape_checks"][0]["source_binding"] == "current"
    assert result["shape_checks"][0]["saved_review"]["reviewed"] is False
    assert result["condition_totals"][0]["area_sf"] == 2400
    assert result["condition_totals"][0]["volume_cy"] == 2400 / 27
    assert result["completion_allowed"] is False and result["workflow_verification"] == "not_graded"
    assert main._read_annotations(pid) == before


def test_verifier_reports_saved_review_and_authored_inputs_without_semantic_approval(project):
    pid, ann = project
    ann["shapes"][0]["origin"].update(reviewed=True, accepted_ts="2026-10-15T12:00:00Z", actor="agent", user="Fixture Proposer")
    main._write_annotations(pid, ann, server_state=True)
    before = copy.deepcopy(main._read_annotations(pid))
    result = check(pid)
    row = result["shape_checks"][0]
    assert row["saved_review"] == {"reviewed": True, "accepted_ts": "2026-10-15T12:00:00Z",
        "proposer": {"actor": "agent", "user": "Fixture Proposer", "tool": None}}
    assert row["saved_condition_parameters"]["values"] == {"depth_ft": 1}
    assert row["semantic_verification"] == "not_graded" and result["completion_allowed"] is False
    assert main._read_annotations(pid) == before


@pytest.mark.parametrize("fault", ("stored_quantity", "calibration", "source_hash", "depth", "geometry"))
def test_known_quantity_failures_cannot_produce_a_passed_check(project, fault):
    pid, ann = project
    if fault == "stored_quantity": ann["shapes"][0]["computed"]["area_sf"] = 99
    if fault == "calibration": ann["sheets"][0]["units_per_px"] = 0
    if fault == "source_hash": ann["shapes"][0]["origin"]["source_hash"] = "0" * 64
    if fault == "depth": ann["conditions"][0]["params"] = {}
    if fault == "geometry": ann["shapes"][0]["verts_norm"] = [[0,0],[1,1],[0,1],[1,0]]
    main._write_annotations(pid, ann, server_state=True)
    before = copy.deepcopy(main._read_annotations(pid))
    result = check(pid)
    assert result["status"] == "failed" and result["completion_allowed"] is False
    assert result["shape_checks"][0]["reason"]
    assert result["condition_totals"] == []
    assert main._read_annotations(pid) == before


def test_unrecorded_quantities_are_recomputed_without_claiming_a_saved_value_match(project):
    pid, ann = project
    ann["shapes"][0].pop("computed")
    main._write_annotations(pid, ann, server_state=True)
    result = check(pid)
    row = result["shape_checks"][0]
    assert result["status"] == "passed" and row["quantities"]["area_sf"] == 1200
    assert row["stored_quantities_match"] is None and row["stored_quantities_compared"] == []


def test_paged_scope_cannot_be_reported_as_complete_and_ids_are_exact(project):
    pid, ann = project
    second = copy.deepcopy(ann["shapes"][0]); second["id"] = "s2"
    ann["shapes"].append(second)
    main._write_annotations(pid, ann, server_state=True)
    page = check(pid, limit=1)
    assert page["status"] == "partial" and page["coverage"]["has_more"] and page["coverage"]["total"] == 2
    selected = check(pid, shape_ids="s2")
    assert selected["coverage"]["scope"] == "selected_saved_shapes" and selected["coverage"]["checked"] == 1
    client = TestClient(main.app)
    assert client.get(f"/api/projects/{pid}/canvas/quantity-check?shape_ids=missing").status_code == 404
    assert client.get(f"/api/projects/{pid}/canvas/quantity-check?shape_ids=s,s").status_code == 422
    assert client.get(f"/api/projects/{pid}/canvas/quantity-check?limit=201").status_code == 422


def test_straight_cutout_checks_net_area_perimeter_volume_without_mutation(project):
    pid, ann = project
    ann['shapes'][0]['verts_norm_holes'] = [[[.05,.05],[.15,.05],[.15,.15],[.05,.15]]]
    ann['shapes'][0]['computed'] = {'area_sf': 1100, 'perimeter_lf': 180}
    main._write_annotations(pid, ann, server_state=True)
    before = copy.deepcopy(main._read_annotations(pid))
    result = check(pid)
    assert result['status'] == 'passed'
    assert result['shape_checks'][0]['quantities'] == {'area_sf': 1100, 'perimeter_lf': 180}
    assert result['condition_totals'][0]['area_sf'] == 2200
    assert result['condition_totals'][0]['volume_cy'] == 2200 / 27
    assert result['workflow_verification'] == 'not_graded' and not result['completion_allowed']
    assert main._read_annotations(pid) == before


@pytest.mark.parametrize('holes', [
    [[[.25,.30],[.4,.30],[.4,.5],[.25,.5]]],
    [[[.05,.05],[.15,.05],[.15,.15],[.05,.15]], [[.1,.1],[.2,.1],[.2,.2],[.1,.2]]],
    [[[.05,.05],[.15,.15],[.05,.15],[.15,.05]]],
    'not-rings',
])
def test_invalid_cutouts_cannot_pass_or_mutate_saved_work(project, holes):
    pid, ann = project
    ann['shapes'][0]['verts_norm_holes'] = holes
    main._write_annotations(pid, ann, server_state=True)
    before = copy.deepcopy(main._read_annotations(pid))
    result = check(pid)
    assert result['status'] == 'failed' and result['condition_totals'] == []
    assert not result['completion_allowed']
    assert main._read_annotations(pid) == before
