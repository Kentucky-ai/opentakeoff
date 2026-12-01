"""P1-T3: decisions have trusted attribution, including machine principals."""
import ast
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import config
import deps
import main
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import Measure, RFI, ScopeItem, WorksheetModel


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", "synthetic-agent")
    monkeypatch.setattr(config, "AUTH_TOKEN", "synthetic-service")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    pipeline.save_model("p1", WorksheetModel(project_id="p1", scope_items=[
        ScopeItem(id="si-1", finish_tag="LVT-1", flooring_type="lvt", measure=Measure(area_sf=20)),
        ScopeItem(id="si-2", finish_tag="LVT-2", flooring_type="lvt", measure=Measure(perimeter_lf=10)),
    ], rfis=[RFI(id="rfi-1", title="Confirm floor finish")]))
    return TestClient(main.app)


WRITES = [
    ("POST", "edit", {"target": "addon_add", "id": "ad-1", "fields": {"name": "Site allowance", "by": "Spoofed"}}, True),
    ("POST", "rfi", {"title": "Confirm plan dimension"}, True),
    ("PATCH", "rfi/rfi-1", {"resolution_note": "Confirmed", "status": "resolved"}, True),
    ("DELETE", "rfi/rfi-1", None, True),
    ("POST", "general", {"moisture_testing_specified": True}, True),
    ("POST", "alternates", {"label": "Alternate 1"}, True),
    ("POST", "scope/merge", {"keep_id": "si-1", "drop_ids": ["si-2"]}, True),
    ("POST", "questions", {"title": "Confirm adhesive", "citations": [{"ref": "A100 finish note"}],
                            "options": [{"label": "Option one"}, {"label": "Option two"}]}, True),
    ("POST", "conditions/doc-buildup", {"tag": "LVT-1", "flooring_type": "lvt"}, True),
    ("POST", "scope-measure", {"scope_item_id": "si-1", "area_sf": 35}, False),
    # a real switch: a new project already rounds job-wide, so "job" would change nothing
    ("POST", "container-rounding", {"mode": "per_line"}, False),
    ("POST", "estimating-rules", {"rule": "pattern_waste", "mode": "off"}, False),
    ("POST", "attic-stock", {"requirements": []}, False),
    ("POST", "rfq", {}, False),
    ("PATCH", "rfq", {"subject_overrides": {"synthetic": "Confirm material scope"}}, False),
    ("POST", "site-walk", {}, False),
    ("POST", "canvas/commit", {}, False),
]


AGENT_NOT_GIVEN = {"general", "conditions/doc-buildup", "site-walk"}


@pytest.mark.parametrize("principal", ["user", "agent"])
@pytest.mark.parametrize("method,path,body,decision", WRITES)
def test_estimate_writes_record_the_trusted_actor(ws, monkeypatch, principal, method, path, body, decision):
    if principal == "agent":
        ws.cookies.clear()
        ws.headers["x-spline-agent-token"] = "synthetic-agent"
        if path in AGENT_NOT_GIVEN:
            # no tool names these routes, so the agent allow-list (agent_runtime/agent_routes.py) refuses the agent at the door
            refused = ws.request(method, f"/api/projects/p1/{path}", json=body)
            assert refused.status_code == 403 and "not given" in refused.text, refused.text
            return
        if path == "scope/merge" or (method == "DELETE" and path.startswith("rfi/")):
            import agent_tokens
            import otp_users
            from conftest import TEST_ROSTER
            monkeypatch.setattr(otp_users, "roster", lambda: dict(TEST_ROSTER))
            ws.headers["x-spline-agent-token"] = agent_tokens.mint_turn("Pat Manager")
            pending = ws.request(method, f"/api/projects/p1/{path}", json=body)
            assert pending.status_code == 409, pending.text
            identity = pending.json()["detail"]["approval"]["approval_id"]
            TestClient(main.app).post(f"/api/projects/p1/agent-approvals/{identity}/decision", json={"approve": True}).raise_for_status()
            if body is not None:
                body = {**body, "approval_id": identity}
            else:
                ws.headers["X-Agent-Approval-ID"] = identity
    response = ws.request(method, f"/api/projects/p1/{path}", json=body)
    assert response.status_code == 200, response.text
    import local_proposals
    hit = local_proposals.route_of(f"/api/projects/p1/{path}")
    if principal == "agent" and method == "POST" and hit and local_proposals.held(hit[1], body):
        # files mode: an agent's estimate write is held as pencil (local_proposals.py); the person who keeps it makes it,
        # so the decision log names them, never the agent
        assert response.json()["proposal_saved"] is True
        person = TestClient(main.app)
        rows = person.get("/api/projects/p1/estimate-proposals").json()["proposals"]
        assert rows and all(r["by"] == "agent:mcp" for r in rows)
        kept = person.post(f"/api/projects/p1/estimate-proposals/{rows[0]['id']}/review", json={"accept": True, "proposal_ids": [r["id"] for r in rows]})
        assert kept.status_code == 200, kept.text
        principal = "user"
    expected = "agent:mcp" if principal == "agent" else "Pat Manager"
    model = pipeline.load_model("p1")
    protected = path == "scope/merge" or (method == "DELETE" and path.startswith("rfi/"))
    assert model.updated_by == ("Pat Manager" if principal == "agent" and protected else expected)
    if decision:
        records = pipeline.load_decisions("p1")
        assert records
        for record in records:
            assert record["by"] == expected and record["actor_kind"] == principal
            assert record["on_behalf_of"] == ("Pat Manager" if principal == "agent" and protected else "")
            assert record["rev"] == model.rev


def test_service_and_delegated_agent_are_distinct(ws, monkeypatch):
    ws.cookies.clear()
    ws.headers["Authorization"] = "Bearer synthetic-service"
    r = ws.post("/api/projects/p1/edit", json={"target": "notes", "fields": {"notes": "Service note"}})
    assert r.status_code == 200
    assert pipeline.load_decisions("p1")[-1]["actor_kind"] == "service"
    ws.headers.pop("Authorization")
    ws.headers["x-spline-agent-token"] = "personal-synthetic"
    monkeypatch.setattr(deps.agent_tokens, "lookup", lambda token: "Pat Manager")
    monkeypatch.setattr(deps, "_reload_roster", lambda **kwargs: None)
    r = ws.post("/api/projects/p1/edit", json={"target": "notes", "fields": {"notes": "Agent note"}})
    assert r.status_code == 200
    record = pipeline.load_decisions("p1")[-1]
    assert {key: record[key] for key in ("by", "actor_kind", "on_behalf_of")} == {
        "by": "agent:mcp", "actor_kind": "agent", "on_behalf_of": "Pat Manager",
    }
    assert pipeline.load_model("p1").updated_by == "Pat Manager"


def test_scope_merge_is_durable_and_replayable(ws):
    original = pipeline.load_model("p1")
    r = ws.post("/api/projects/p1/scope/merge", json={"keep_id": "si-1", "drop_ids": ["si-2"]})
    assert r.status_code == 200
    records = pipeline.load_decisions("p1")
    assert records[-1]["target"] == "scope_merge"
    replayed = pipeline._apply_decisions(original, records)
    assert [s.id for s in replayed.scope_items] == ["si-1"]
    assert replayed.scope_items[0].measure.area_sf == 20
    assert replayed.scope_items[0].measure.perimeter_lf == 10
    # A later edit reprojects the log; it must preserve the merge's audit entry.
    ws.post("/api/projects/p1/edit", json={"target": "notes", "fields": {"notes": "After merge"}}).raise_for_status()
    assert pipeline.load_model("p1").audit.decisions[0]["target"] == "scope_merge"


def test_every_production_decision_call_requires_an_actor():
    root = Path(__file__).resolve().parents[1]
    checked = set()
    for path in root.rglob("*.py"):
        if "tests" in path.parts or ".venv" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Call):
                continue
            name = ast.unparse(node.func).split(".")[-1]
            if name in ("append_decision", "record_and_project"):
                checked.add(path.name)
                assert any(kw.arg == "actor" for kw in node.keywords), f"{path}:{node.lineno}"
    assert {"main.py", "jobs.py", "questions_api.py", "doc_conditions_api.py", "library_api.py"} <= checked


def test_csv_import_records_the_authenticated_editor(ws):
    data = ("Item Name,Takeoff Name,Plan Name,Takeoff Quantity,Purchase Unit,Measured Quantity,Takeoff Unit\n"
            "LVT,LVT-1,Plan A,20,SF,20,SF\n")
    r = ws.post("/api/projects/p1/takeoff-csv", files={"file": ("synthetic.csv", data, "text/csv")})
    assert r.status_code == 200, r.text
    assert pipeline.load_model("p1").updated_by == "Pat Manager"
