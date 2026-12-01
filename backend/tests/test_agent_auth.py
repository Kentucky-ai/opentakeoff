"""Agent (MCP) auth path — X-Spline-Agent-Token → the ``agent:mcp`` principal.

The MCP stdio server authenticates with a dedicated shared secret
(SPLINE_AGENT_TOKEN), separate from the service Bearer token, so either
credential rotates alone and every capture/correction row an agent produces is
stamped truthfully. Contract pinned here (every client here starts signed out —
the agent calls carry no session cookie):

- unset SPLINE_AGENT_TOKEN = feature OFF: any request presenting the header is
  a hard 401 — presenting the header is explicit intent and must never silently
  fall through to another principal (not even a valid service Bearer token);
- wrong token → 401; right token → 200 with identity {agent:mcp, agent},
  where an anonymous caller gets 401;
- a correction POSTed with the agent token lands in corrections.jsonl with
  actor "agent:mcp";
- an mcp_agent_v1 proposal shape riding the annotations PUT banks an
  ai_proposal "shown" row (kind mcp_agent) with the agent actor.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store

pytestmark = pytest.mark.anonymous

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    """Isolated projects dir with one project on disk; agent feature ON."""
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    return TestClient(main.app), tmp_path


def test_header_present_feature_off_never_falls_through_to_the_service_token(ws, monkeypatch):
    client, _ = ws
    monkeypatch.setattr(config, "AGENT_TOKEN", "")   # feature off
    monkeypatch.setattr(config, "AUTH_TOKEN", "svc-secret")
    bearer = {"Authorization": "Bearer svc-secret"}
    # the service token alone is a valid principal…
    assert client.get("/api/projects", headers=bearer).status_code == 200
    # …but presenting the agent header must never fall through to it
    assert client.get("/api/projects", headers={**HDR, **bearer}).status_code == 401


def test_header_present_feature_off_is_401(ws, monkeypatch):
    client, _ = ws
    monkeypatch.setattr(config, "AGENT_TOKEN", "")
    assert client.get("/api/projects", headers=HDR).status_code == 401


def test_wrong_token_is_401(ws):
    client, _ = ws
    r = client.get("/api/projects", headers={"X-Spline-Agent-Token": "nope"})
    assert r.status_code == 401


def test_right_token_authenticates_as_agent_mcp(ws):
    client, _ = ws
    me = client.get("/api/me", headers=HDR)
    assert me.status_code == 200
    assert me.json() == {"name": "agent:mcp", "role": "agent"}
    # agent has manager-grade READ visibility (works across unowned projects)
    r = client.get("/api/projects", headers=HDR)
    assert r.status_code == 200
    assert [p["id"] for p in r.json()] == ["p1"]


def test_right_token_works_where_anonymous_is_refused(ws):
    client, _ = ws
    assert client.get("/api/projects").status_code == 401           # anon blocked
    assert client.get("/api/projects", headers=HDR).status_code == 200


def test_agent_never_reaches_real_manager_routes(ws):
    # /api/admin/keys requires is_real_manager (session or service Bearer) —
    # the agent token must not unlock secret fingerprints.
    client, _ = ws
    assert client.get("/api/admin/keys", headers=HDR).status_code == 403


def test_correction_post_stamps_agent_actor(ws):
    client, tmp = ws
    body = {"corrections": [{
        "field": "product", "tag": "LVT-1", "action": "corrected",
        "extracted_value": "Shaw 0145V", "corrected_value": "Shaw 5535V",
    }]}
    r = client.post("/api/projects/p1/corrections", json=body, headers=HDR)
    assert r.status_code == 200
    assert r.json()["logged"] == 1
    rows = [json.loads(l) for l in (tmp / "p1" / "corrections.jsonl").read_text().splitlines()]
    assert rows[0]["actor"] == "agent:mcp"
    assert rows[0]["field"] == "product"
    # and the read side serves it back to the same principal
    got = client.get("/api/projects/p1/corrections", headers=HDR)
    assert got.status_code == 200
    assert got.json()["corrections"][0]["actor"] == "agent:mcp"


def test_mcp_proposal_shape_banks_ai_proposal_row(ws):
    """A propose_takeoff shape (origin method mcp_agent_v1, reviewed False,
    proposed geometry frozen) riding the annotations PUT banks an ai_proposal
    'shown' row with kind mcp_agent and the agent actor."""
    client, tmp = ws
    verts = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3]]
    ann = {
        "sheets": [{"sheet_id": "A1", "units_per_px": 0.05}],
        "conditions": [{"id": "c1", "finish_tag": "LVT-1", "flooring_type": "lvt"}],
        "shapes": [{
            "id": "shp-mcp1", "gid": "g-mcp1", "sheet_id": "A1", "condition_id": "c1",
            "measure_role": "floor_area", "verts_norm": verts,
            "origin": {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": False,
                       "proposed_ts": "2026-07-20T00:00:00Z",
                       "proposed_verts_norm": verts, "proposed_condition_id": "c1"},
        }],
        "session": {"id": "ses_mcp_ab12", "started_ts": "2026-07-20T00:00:00.000Z",
                    "client": "opentakeoff-mcp-server/1"},
    }
    r = client.put("/api/projects/p1/canvas/annotations", json=ann, headers=HDR)
    assert r.status_code == 200
    rows = [json.loads(l) for l in (tmp / "p1" / "takeoff_labels.jsonl").read_text().splitlines()]
    props = [x for x in rows if x.get("row_type") == "ai_proposal"]
    assert len(props) == 1
    assert props[0]["kind"] == "mcp_agent"
    assert props[0]["lifecycle"] == "shown"
    assert props[0]["actor"] == "agent:mcp"
    assert props[0]["origin_method"] == "mcp_agent_v1"
    # the provisional label row is stamped with the agent actor too
    labels = [x for x in rows if x.get("row_type") != "ai_proposal"]
    assert labels and all(x["actor"] == "agent:mcp" for x in labels)
