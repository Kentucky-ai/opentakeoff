"""send_takeoff_to_estimate's scale gate (Michael 2026-12-03, bug 1): a dry run reports what a real send would refuse
instead of refusing; only the sheets carrying the shapes being sent need a confirmed scale; the message and the reply
say who may confirm and who did (a person, or the agent with set_scale confirm:true, recorded as the agent's)."""
from fastapi.testclient import TestClient

import main
from modules.estimator_guide import pipeline
from test_quantity_evidence import project, files  # noqa: F401 - fixtures


def _sent(ann, sheet_origin):
    ann["shapes"][0]["origin"]["reviewed"] = True
    ann["sheets"][0]["scale_origin"] = sheet_origin


def test_dry_run_reports_the_unconfirmed_scale_instead_of_refusing(project):
    pid, ann = project
    _sent(ann, {"actor": "agent", "via": "agent_mcp", "confirmed": False})
    main._write_annotations(pid, ann, server_state=True)
    before = pipeline.model_bytes(pid)
    client = TestClient(main.app)
    dry = client.post(f"/api/projects/{pid}/canvas/commit", json={"dry_run": True})
    assert dry.status_code == 200, dry.text
    body = dry.json()
    assert body["dry_run"] is True and body["would_refuse"]["sheets"] == ["plan.pdf"]
    assert "needs confirmation" in body["would_refuse"]["shapes"][0]["detail"]
    assert pipeline.model_bytes(pid) == before
    real = client.post(f"/api/projects/{pid}/canvas/commit")
    assert real.status_code == 422
    detail = real.json()["detail"]
    assert "human" not in detail and "set_scale confirm:true" in detail and "plan.pdf" in detail
    assert pipeline.model_bytes(pid) == before


def test_an_unconfirmed_sheet_with_only_pencil_shapes_does_not_hold_the_send(project):
    pid, ann = project
    _sent(ann, {"actor": "agent", "via": "mcp/agent", "confirmed": True, "confirmed_by": "agent"})
    ann["sheets"].append({"sheet_id": "other.pdf", "units_per_px": .5,
                          "scale_origin": {"actor": "agent", "via": "agent_mcp", "confirmed": False}})
    pencil = {**ann["shapes"][0], "id": "pencil", "sheet_id": "other.pdf",
              "origin": {**ann["shapes"][0]["origin"], "reviewed": False}}
    ann["shapes"].append(pencil)
    main._write_annotations(pid, ann, server_state=True)
    response = TestClient(main.app).post(f"/api/projects/{pid}/canvas/commit")
    assert response.status_code == 200, response.text
    assert response.json()["scale_confirmed_by"] == {"plan.pdf": "agent"}


def test_the_reply_says_a_person_confirmed(project):
    pid, ann = project
    _sent(ann, {"actor": "Fictional Estimator", "via": "chat", "confirmed": True})
    main._write_annotations(pid, ann, server_state=True)
    response = TestClient(main.app).post(f"/api/projects/{pid}/canvas/commit", json={"dry_run": True})
    assert response.status_code == 200, response.text
    assert response.json()["scale_confirmed_by"] == {"plan.pdf": "person"}
    assert "would_refuse" not in response.json()
