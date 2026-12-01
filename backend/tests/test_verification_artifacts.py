"""Restart-safe evidence, source/calibration invalidation and honest paged grades."""
import copy
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

import db
import main
import store
from agent_runtime import verification_artifacts as artifacts
from agent_runtime.receipts import digest
from test_quantity_evidence import project, files, check
try:
    from test_replica_workspace import replicas  # noqa: F401
except ImportError:   # the open-source build has no Team code (its tests skip there)
    replicas = None
from test_project_access import team
from test_db import database


def test_actual_quantity_receipt_can_be_inspected_without_replaying_the_engine(project, monkeypatch):
    pid, _ = project
    before = copy.deepcopy(main._read_annotations(pid))
    result = check(pid)
    monkeypatch.setattr(main, "_node_bin", lambda: pytest.fail("inspection must not replay the ruler"))
    read = TestClient(main.app).get(f"/api/projects/{pid}/verification-artifacts/{result['artifact_id']}")
    assert read.status_code == 200, read.text
    receipt = read.json()
    assert receipt["freshness"] == "current" and receipt["result"] == result
    assert receipt["status"] == "passed" and not receipt["completion_allowed"]
    assert main._read_annotations(pid) == before
    assert TestClient(main.app).get(f"/api/projects/{pid}/verification-artifacts").json()["coverage"]["total"] == 1


@pytest.mark.parametrize("change", ["geometry", "height", "calibration", "method", "source_bytes"])
def test_changed_dependencies_stale_existing_receipts_without_overwriting_the_record(project, change):
    pid, ann = project
    result = check(pid)
    location = artifacts.path(pid, result["artifact_id"])
    before = location.read_bytes()
    if change == "geometry": ann["shapes"][0]["verts_norm"][1][0] = .4
    if change == "height": ann["conditions"][0]["params"]["depth_ft"] = 2
    if change == "calibration": ann["sheets"][0]["units_per_px"] = .7
    if change == "method": ann["conditions"][0]["parameter_metadata"] = {"depth_ft": {"dimension": "length", "unit": "ft", "origin": "user", "method": {"id": "stated.depth", "version": "2"}}}
    if change == "source_bytes":
        source = store.PROJECTS_DIR / pid / "source" / "plan.pdf"
        source.write_bytes(source.read_bytes() + b"\n% fictional addendum")
    main._write_annotations(pid, ann, server_state=True)
    receipt = artifacts.inspect(pid, result["artifact_id"])
    assert receipt["freshness"] == "stale" and receipt["status"] == "failed"
    assert receipt["recorded_status"] == "passed" and not receipt["completion_allowed"]
    assert location.read_bytes() == before


def test_one_page_cannot_grade_a_workflow_and_all_arithmetic_still_leaves_semantics_ungraded(project):
    pid, ann = project
    second = copy.deepcopy(ann["shapes"][0]);second["id"] = "second"
    ann["shapes"].append(second)
    main._write_annotations(pid, ann, server_state=True)
    first = check(pid, limit=1)
    workflow = artifacts.workflow(pid, "flooring_scope.v1", "legacy-flooring", [first["artifact_id"]])
    assert workflow["required_checks"]["arithmetic"]["state"] == "not_graded"
    assert workflow["coverage"]["missing_shape_ids"] == ["second"]
    last = check(pid, offset=1, limit=1)
    workflow = artifacts.workflow(pid, "flooring_scope.v1", "legacy-flooring", [first["artifact_id"], last["artifact_id"]])
    assert workflow["required_checks"]["arithmetic"]["state"] == "passed"
    assert workflow["required_checks"]["source_facts"]["state"] == "not_graded"
    assert workflow["required_checks"]["geometry_intent"]["state"] == "not_graded"
    assert workflow["status"] == "incomplete" and not workflow["completion_allowed"]
    assert artifacts.inspect(pid, workflow["artifact_id"])["freshness"] == "current"
    ann["conditions"][0]["params"]["depth_ft"] = 3
    main._write_annotations(pid, ann, server_state=True)
    assert artifacts.inspect(pid, workflow["artifact_id"])["freshness"] == "stale"
    stale = artifacts.workflow(pid, "flooring_scope.v1", "legacy-flooring", [first["artifact_id"], last["artifact_id"]])
    assert stale["status"] == "failed" and not stale["completion_allowed"]


def test_references_are_project_scoped_and_cannot_traverse_paths(project):
    pid, _ = project
    result = check(pid)
    other = store.create_project("Fictional other scope")['id']
    client = TestClient(main.app)
    assert client.get(f"/api/projects/{other}/verification-artifacts/{result['artifact_id']}").status_code == 404
    assert client.get(f"/api/projects/{pid}/verification-artifacts/invalid").status_code == 422
    assert client.post(f"/api/projects/{pid}/verification-workflows", json={"workflow_id": "flooring_scope.v1", "work_package_id": "foreign", "artifact_ids": []}).status_code == 422


@pytest.mark.skipif(not __import__("collab.team_gate", fromlist=["available"]).available(), reason="Team code (private build)")
def test_receipts_survive_new_postgres_connection_without_a_local_file(replicas, monkeypatch):
    from collab import workspace
    pid, _ = replicas
    import config
    monkeypatch.setattr(store, "PROJECTS_DIR", Path(config.WORKSPACE_DIR) / "projects")
    ann = main._read_annotations(pid)
    result = {"project_id": pid, "status": "empty", "shape_checks": [], "completion_allowed": False}
    dependencies = artifacts.context(pid, ann, [])
    result["artifact_id"] = "quantity_" + digest({"result": result, "dependencies": dependencies})
    artifacts.save(pid, result, dependencies)
    assert not artifacts.path(pid, result["artifact_id"]).exists()
    db.close()
    receipt = artifacts.inspect(pid, result["artifact_id"])
    assert receipt["result"] == result and receipt["freshness"] == "current"
    assert len(workspace.document_paths(store.PROJECTS_DIR / pid / "verification")) == 1


def test_modified_receipt_cannot_claim_the_original_verification_reference(project):
    import json
    from fastapi import HTTPException
    pid, _ = project
    result = check(pid)
    location = artifacts.path(pid, result["artifact_id"])
    record = json.loads(location.read_text())
    record["result"]["shape_checks"][0]["quantities"]["area_sf"] = 999
    location.write_text(json.dumps(record))
    with pytest.raises(HTTPException, match="immutable reference"):
        artifacts.inspect(pid, result["artifact_id"])
