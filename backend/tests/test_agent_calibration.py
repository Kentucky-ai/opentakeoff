import copy

import pytest
from fastapi import HTTPException

import main
from agent_runtime import calibration
from test_quantity_evidence import project, files, check
from test_agent_candidates import environment, ws, detect, propose, SHEET, _read_doc


@pytest.mark.parametrize("metadata", [
    {"scale_origin": {"actor": "agent", "confirmed": False}},
    {"scale_origin": {"confirmed": "true"}},
    {"scale_origin": "invalid"},
    {"calibration_regions": [{"id": "mixed-detail", "units_per_px": 1}]},
    {"calibration_axes": {"x_units_per_px": .5, "y_units_per_px": .7}},
])
def test_saved_precision_check_refuses_unconfirmed_or_unsupported_calibration_without_mutation(project, metadata):
    pid, ann = project
    ann["sheets"][0].update(metadata)
    main._write_annotations(pid, ann, server_state=True)
    before = copy.deepcopy(main._read_annotations(pid))
    result = check(pid)
    assert result["status"] == "failed" and result["condition_totals"] == []
    assert result["shape_checks"][0]["reason"]
    assert result["completion_allowed"] is False
    assert main._read_annotations(pid) == before


def test_count_does_not_infer_a_physical_calibration_requirement(project):
    pid, ann = project
    ann["sheets"][0].update(units_per_px=0, scale_origin={"confirmed": False}, calibration_regions=[{"id": "detail"}])
    ann["conditions"][0].update(measure_kind="count", trade="electrical", multiplier=1)
    ann["shapes"][0].update(measure_role="count", verts_norm=[[.2, .2]], computed={"count": 1})
    main._write_annotations(pid, ann, server_state=True)
    result = check(pid)
    assert result["status"] == "passed" and result["shape_checks"][0]["quantities"] == {"count": 1}
    assert result["shape_checks"][0]["calibration_binding"]["confirmation"] == "unconfirmed"
    assert result["completion_allowed"] is False


def test_human_confirmation_and_legacy_provenance_are_distinct(project):
    pid, ann = project
    assert check(pid)["shape_checks"][0]["calibration_binding"]["confirmation"] == "legacy_unrecorded"
    ann["sheets"][0]["scale_origin"] = {"actor": "human", "confirmed": True}
    main._write_annotations(pid, ann, server_state=True)
    result = check(pid)
    assert result["status"] == "passed"
    assert result["shape_checks"][0]["calibration_binding"]["confirmation"] == "confirmed"


@pytest.mark.parametrize("metadata", [{"scale_origin": {"confirmed": False}}, {"calibration_regions": [{"id": "detail"}]}])
def test_analysis_withholds_ids_instead_of_publishing_global_scale_precision(environment, metadata):
    client, root = environment
    ann = _read_doc(root)
    next(s for s in ann["sheets"] if s["sheet_id"] == SHEET).update(metadata)
    main._write_annotations("p1", ann, server_state=True)
    result = detect(client)
    assert result["rooms"][0]["withheld_reason"]
    assert not result["rooms"][0].get("candidate_id")
    assert _read_doc(root)["shapes"] == []


def test_candidate_from_before_confirmation_change_cannot_be_submitted(environment):
    client, root = environment
    candidate_id = detect(client)["rooms"][0]["candidate_id"]
    ann = _read_doc(root)
    next(s for s in ann["sheets"] if s["sheet_id"] == SHEET)["scale_origin"] = {"confirmed": False}
    main._write_annotations("p1", ann, server_state=True)
    assert propose(client, [candidate_id]).status_code == 409
    assert _read_doc(root)["shapes"] == []


def test_shared_candidate_ruler_cannot_bypass_the_calibration_policy():
    with pytest.raises(HTTPException) as error:
        main._candidate_metrics([{"shape": {"measure_role": "floor_area"}, "dependencies":
            {"calibration": calibration.context({"scale_origin": {"confirmed": False}})}}], {})
    assert error.value.status_code == 422


@pytest.mark.parametrize("metadata", [
    {"scale_origin": {"confirmed": False}},
    {"calibration_regions": [{"id": "detail", "units_per_px": .8}]},
    {"calibration_axes": {"x_units_per_px": .5, "y_units_per_px": .7}},
])
def test_canvas_commit_obeys_the_same_calibration_policy_before_scope_writes(project, metadata):
    from fastapi.testclient import TestClient
    from modules.estimator_guide import pipeline
    pid, ann = project
    ann["sheets"][0].update(metadata)
    # the gate asks of the shapes being sent (accepted ones): a pencil shape alone no longer holds the send
    ann["shapes"][0]["origin"]["reviewed"] = True
    main._write_annotations(pid, ann, server_state=True)
    before = pipeline.model_bytes(pid)
    response = TestClient(main.app).post(f"/api/projects/{pid}/canvas/commit")
    assert response.status_code == 422, response.text
    assert pipeline.model_bytes(pid) == before
    assert main._read_annotations(pid)["shapes"] == ann["shapes"]


def test_agent_autosave_cannot_erase_an_unsupported_physical_method():
    prior = {"sheets": [{"sheet_id": "owned.pdf", "units_per_px": .5,
        "calibration_regions": [{"id": "detail"}], "calibration_axes": {"x": .5, "y": .8}}]}
    body = {"sheets": [{"sheet_id": "owned.pdf", "units_per_px": .5}]}
    main._stamp_scale_origins(body, prior, {"role": "agent", "name": "Fictional agent"})
    assert body["sheets"][0]["calibration_regions"] == prior["sheets"][0]["calibration_regions"]
    assert body["sheets"][0]["calibration_axes"] == prior["sheets"][0]["calibration_axes"]
