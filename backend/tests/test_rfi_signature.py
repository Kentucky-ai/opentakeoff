"""An RFI email is signed by a person, or by nobody — never by the agent.

An RFI drafted through the MCP agent surface once rendered a GC-addressed email
signed "agent:mcp" above the company name, one click from going to the GC. `estimator` came straight off current_user, whose name for
the MCP principal is that literal string.
"""
import re
import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    return TestClient(main.app)


def _agent():
    """The MCP agent: token header and no human session (a cookie would win)."""
    c = TestClient(main.app)
    c.cookies.clear()
    c.headers.update({"x-spline-agent-token": "tok-agent"})
    return c


def _mk(client, name="Sample Office RFI sig"):
    pid = client.post("/api/projects", json={"name": name}).json()["id"]
    pipeline.save_model(pid, WorksheetModel(project_id=pid, project_name=name))
    client.post(f"/api/projects/{pid}/gc-contact",
                json={"gc_email": "gc@example.com", "gc": "Northside Builders"})
    rfi = client.post(f"/api/projects/{pid}/rfi",
                      json={"title": "Wall tile extent", "rationale": "no elevation issued"})
    assert rfi.status_code == 200
    body = rfi.json()
    rows = body if isinstance(body, list) else body.get("rfis", [])
    return pid, rows[-1]["id"]


def test_the_agent_principal_never_signs_an_rfi_email(client, monkeypatch):
    monkeypatch.setattr(config, "AGENT_TOKEN", "tok-agent", raising=False)
    pid, rid = _mk(client)
    body = _agent().get(f"/api/projects/{pid}/rfi/{rid}/email").json()["body"]
    assert "agent:mcp" not in body
    # the RFI template may set the sign-off apart with a blank line; the signer is what counts
    assert re.search(r"Thank you,\n+Estimating\n", body), body[-200:]
    # a person who opens the same draft signs it with their own name
    body = client.get(f"/api/projects/{pid}/rfi/{rid}/email").json()["body"]
    assert re.search(r"Thank you,\n+Pat Manager\n", body), body[-200:]


def test_the_agent_principal_never_signs_an_rfi_package_either(client, monkeypatch):
    monkeypatch.setattr(config, "AGENT_TOKEN", "tok-agent", raising=False)
    pid, _ = _mk(client, "Sample Office RFI pkg sig")
    body = _agent().get(f"/api/projects/{pid}/rfi-package").json()["body"]
    assert "agent:mcp" not in body
    assert re.search(r"Thank you,\n+Estimating\n", body), body[-200:]
