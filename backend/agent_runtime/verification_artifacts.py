"""Durable, project-owned verification receipts; inspection never reruns tools."""
import re
from datetime import datetime, timezone

from fastapi import HTTPException

import store
from collab import workspace
from agent_runtime.receipts import digest

ID = re.compile(r"^(?:quantity|workflow)_[a-f0-9]{64}$")
WORKFLOWS = {
    "assisted_drywall_wall_area.v1": ("source_facts", "geometry_intent", "arithmetic", "scope_reconciliation", "deliverable"),
    "flooring_scope.v1": ("source_facts", "geometry_intent", "arithmetic", "scope_reconciliation", "deliverable"),
}


def path(project_id, artifact_id):
    if not store.is_safe_id(project_id) or not ID.fullmatch(artifact_id):
        raise HTTPException(422, "Invalid verification reference")
    return store.PROJECTS_DIR / project_id / "verification" / (artifact_id + ".json")


def context(project_id, ann, shape_ids=None, *, include_model=False):
    from agent_runtime import candidates, quantity_evidence
    wanted = set(shape_ids) if shape_ids is not None else None
    shapes = [row for row in ann.get("shapes", []) if wanted is None or row.get("id") in wanted]
    sheets = {row.get("sheet_id") for row in shapes}
    conditions = {row.get("condition_id") for row in shapes}
    dependencies = {}
    for sheet in sorted(sheets, key=str):
        try:
            dependencies[sheet] = candidates.snapshot(project_id, sheet, ann)
        except HTTPException as error:
            dependencies[sheet] = {"unavailable": error.status_code}
    result = {"shapes": digest(shapes), "conditions": digest([row for row in ann.get("conditions", []) if row.get("id") in conditions]),
              "sources": dependencies, "algorithm": quantity_evidence.engine_version()}
    cited = {}
    for condition in ann.get("conditions", []):
        if condition.get("id") not in conditions or not condition.get("drywall"):
            continue
        from assisted_walls import input_citations
        try:
            references = input_citations(project_id, condition)
            if references:
                cited[condition["id"]] = references
        except HTTPException as error:
            cited[condition["id"]] = {"unavailable": error.status_code}
    if cited:
        result["requirements_sources"] = cited
    if include_model:
        from modules.estimator_guide import pipeline
        model = pipeline.load_model(project_id)
        result["model"] = digest(model.model_dump(mode="json", by_alias=True) if model else None)
        record = store.get_project(project_id) or {}
        result["project_scope"] = digest({key: record.get(key) for key in ("source_files", "work_packages", "active_work_package_id", "work_package_version")})
    return result


def save(project_id, result, dependencies, *, include_model=False):
    reference = result["artifact_id"]
    location = path(project_id, reference)
    record = {"schema": "opentakeoff.verification_artifact.v1", "project_id": project_id, "artifact_id": reference,
              "recorded_at": datetime.now(timezone.utc).isoformat(), "result": result,
              "dependencies": dependencies, "include_model": include_model}
    # Immutable content-derived references; repeated reads retain the first receipt.
    if workspace.read_json(location) is None:
        workspace.write_json(location, record)
    return reference


def inspect(project_id, artifact_id):
    location = path(project_id, artifact_id)
    record = workspace.read_json(location)
    if record is None or record.get("project_id") != project_id or record.get("artifact_id") != artifact_id:
        raise HTTPException(404, "Verification artifact not found in this project")
    import main
    result = record["result"]
    unsigned = {key: value for key, value in result.items() if key != "artifact_id"}
    expected = "quantity_" + digest({"result": unsigned, "dependencies": record["dependencies"]}) if artifact_id.startswith("quantity_") else "workflow_" + digest(unsigned)
    if expected != artifact_id:
        raise HTTPException(409, "Verification receipt content does not match its immutable reference")
    ids = [row["shape_id"] for row in result.get("shape_checks", [])] if artifact_id.startswith("quantity_") else result.get("shape_ids", [])
    current = context(project_id, main._read_annotations(project_id), ids, include_model=record.get("include_model", False))
    stale = current != record["dependencies"]
    return {**record, "freshness": "stale" if stale else "current", "recorded_status": result["status"],
            "status": "failed" if stale else result["status"], "completion_allowed": False,
            **({"reason": "Source, calibration, condition, geometry or method inputs changed after this receipt."} if stale else {})}


def listing(project_id, offset=0, limit=50):
    directory = store.PROJECTS_DIR / project_id / "verification"
    locations = workspace.document_paths(directory) if workspace.enabled() else list(directory.glob("*.json"))
    ids = sorted([location.stem for location in locations if ID.fullmatch(location.stem)])
    selected = ids[offset:offset + limit]
    return {"project_id": project_id, "artifacts": [{key: value[key] for key in
        ("artifact_id", "recorded_at", "status", "freshness", "completion_allowed")} for value in [inspect(project_id, reference) for reference in selected]],
        "coverage": {"total": len(ids), "offset": offset, "has_more": offset + len(selected) < len(ids)}, "completion_allowed": False}


def workflow(project_id, workflow_id, package_id, artifact_ids):
    """Known required checks stay ungraded until a supported verifier supplies them.

    Complete saved-shape arithmetic coverage is only one grade. An uploaded set,
    estimator acceptance or an arithmetic pass cannot certify source semantics.
    """
    required = WORKFLOWS.get(workflow_id)
    if required is None:
        raise HTTPException(422, "Unsupported verification workflow")
    import main
    from project_scope import projection
    record = store.get_project(project_id) or {}
    packages = projection(record)
    if package_id not in {row["id"] for row in packages["work_packages"]}:
        raise HTTPException(422, "Workflow package does not belong to this project")
    ann = main._read_annotations(project_id)
    legacy = packages["legacy_defaults"] and package_id == "legacy-flooring"
    conditions = {row["id"] for row in ann.get("conditions", []) if row.get("work_package_id") == package_id or legacy and not row.get("work_package_id")}
    shapes = [row for row in ann.get("shapes", []) if row.get("condition_id") in conditions]
    expected = {row["id"] for row in shapes}
    checked = set()
    bad = False
    for reference in artifact_ids:
        if not reference.startswith("quantity_"):
            raise HTTPException(422, "This workflow accepts quantity receipts only")
        artifact = inspect(project_id, reference)
        for row in artifact["result"].get("shape_checks", []):
            if row["shape_id"] in expected:
                checked.add(row["shape_id"])
                bad |= artifact["freshness"] != "current" or row["status"] != "passed"
    arithmetic = "failed" if bad else "passed" if expected and checked == expected else "not_graded"
    dependencies = context(project_id, ann, sorted(expected), include_model=True)
    checks = {key: {"state": arithmetic if key == "arithmetic" else "not_graded"} for key in required}
    result = {"project_id": project_id, "workflow_id": workflow_id, "work_package_id": package_id,
              "status": "failed" if bad else "incomplete", "required_checks": checks, "artifact_refs": artifact_ids,
              "shape_ids": sorted(expected), "coverage": {"expected_saved_shapes": len(expected), "checked_saved_shapes": len(checked),
              "missing_shape_ids": sorted(expected - checked), "source_scope_completeness": "not_graded"},
              "completion_allowed": False, "dependency_fingerprint": digest(dependencies)}
    result["artifact_id"] = "workflow_" + digest(result)
    save(project_id, result, dependencies, include_model=True)
    return result
