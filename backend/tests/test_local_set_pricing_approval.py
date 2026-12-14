"""set_pricing with the local agent token (Michael 2026-12-03): on a local install (OTP_LOCAL=1, one person on this
computer) the shared agent token may REQUEST a price change for that person. It answers awaiting approval and applies
nothing until the person approves on the card; every other protected action still needs a personal agent identity."""
import pytest
from fastapi.testclient import TestClient

import config
import main
from modules.estimator_guide import pipeline
from test_agent_approvals import env  # noqa: F401 - fixture

SHARED = "fictional-local-shared-agent-token"
PRICE = {"changes": [{"kind": "price", "target": "finish_price", "finish_tags": ["P-1"], "amount": 1.25, "unit": "sf"}],
         "source": "set_pricing P-1"}


@pytest.fixture
def local(env, monkeypatch):
    _, _, pid = env
    monkeypatch.setenv("OTP_LOCAL", "1")
    monkeypatch.delenv("OTP_LOCAL_TOKEN", raising=False)
    monkeypatch.setattr(config, "AGENT_TOKEN", SHARED)
    agent = TestClient(main.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    agent.cookies.clear()
    agent.headers["X-Spline-Agent-Token"] = SHARED
    person = TestClient(main.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50001))
    person.cookies.clear()      # the local seat: no sign-in on this computer
    return person, agent, pid


def _price_state(pid):
    return pipeline.load_model(pid).model_dump(mode="json")


def test_local_agent_token_set_pricing_waits_for_the_person_and_applies_only_after(local):
    person, agent, pid = local
    before = _price_state(pid)
    response = agent.post(f"/api/projects/{pid}/estimate-changes", json=PRICE)
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "approval_required" and detail["approval"]["state"] == "pending"
    approval_id = detail["approval"]["approval_id"]
    assert _price_state(pid) == before, "nothing applies before the person decides"
    # the agent cannot decide its own request, and re-sending without the decision applies nothing
    url = f"/api/projects/{pid}/agent-approvals/{approval_id}"
    assert agent.post(url + "/decision", json={"approve": True}).status_code == 403
    assert agent.post(f"/api/projects/{pid}/estimate-changes", json={**PRICE, "approval_id": approval_id}).status_code == 409
    assert _price_state(pid) == before
    assert agent.get(url).json()["state"] == "pending"
    person.post(url + "/decision", json={"approve": True}).raise_for_status()
    applied = agent.post(f"/api/projects/{pid}/estimate-changes", json={**PRICE, "approval_id": approval_id})
    assert applied.status_code == 200, applied.text
    assert _price_state(pid) != before
    assert person.get(url).json()["state"] == "committed"


def test_local_agent_token_still_needs_a_personal_identity_for_other_actions(local):
    _, agent, pid = local
    response = agent.post(f"/api/projects/{pid}/scope/merge", json={"keep_id": "keep", "drop_ids": ["drop"]})
    assert response.status_code == 403 and "personal agent identity" in response.text
    waste = {"changes": [{"kind": "waste", "finish_tags": ["P-1"], "waste_pct": 10}], "source": "waste"}
    response = agent.post(f"/api/projects/{pid}/estimate-changes", json=waste)
    assert response.status_code in (403, 422) and response.status_code != 409, response.text


def test_hosted_shared_token_set_pricing_is_still_refused(env, monkeypatch):
    _, _, pid = env
    monkeypatch.delenv("OTP_LOCAL", raising=False)
    monkeypatch.setattr(config, "AGENT_TOKEN", SHARED)
    agent = TestClient(main.app)
    agent.cookies.clear()
    agent.headers["X-Spline-Agent-Token"] = SHARED
    response = agent.post(f"/api/projects/{pid}/estimate-changes", json=PRICE)
    assert response.status_code == 403 and "personal agent identity" in response.text
