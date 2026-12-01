"""Scale gate — agent proposes, human confirms.

A sheet's scale is the one number that poisons every quantity downstream, so the
server records WHO set it: an agent-token write of a new/changed units_per_px is
stamped scale_origin.confirmed=false; a human's own write is confirmed by the act;
an agent PUT can never flip confirmed on an unchanged scale. Send-to-Scope still
commits (a flag, never a refusal) but names the sheets whose quantities rode an
unconfirmed scale.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from modules.estimator_guide.model import WorksheetModel

AGENT_TOKEN = "test-agent-token"
AGENT = {"x-spline-agent-token": AGENT_TOKEN}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", AGENT_TOKEN)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Gate"}))
    (tmp_path / "p1" / "model.json").write_text(
        json.dumps(WorksheetModel(project_id="p1").model_dump(by_alias=True)))
    return TestClient(main.app)


def _as_agent():
    """The MCP agent: token header and no human session (a cookie would win)."""
    c = TestClient(main.app)
    c.cookies.clear()
    c.headers.update(AGENT)
    return c


def _put(c, doc, agent=False):
    r = (_as_agent() if agent else c).put("/api/projects/p1/canvas/annotations", json=doc)
    assert r.status_code == 200, r.text
    return r.json()["rev"]


def _sheet(c, sid):
    got = c.get("/api/projects/p1/canvas/annotations").json()
    return next(s for s in got["sheets"] if s["sheet_id"] == sid)


def test_agent_scale_write_lands_unconfirmed(client):
    _put(client, {"sheets": [{"sheet_id": "plans.pdf#2", "units_per_px": 0.05}],
                  "conditions": [], "shapes": []}, agent=True)
    s = _sheet(client, "plans.pdf#2")
    assert s["scale_origin"]["confirmed"] is False
    assert s["scale_origin"]["actor"] == "agent:mcp"


def test_agent_cannot_launder_a_confirmed_flag(client):
    rev = _put(client, {"sheets": [{"sheet_id": "plans.pdf#2", "units_per_px": 0.05}],
                        "conditions": [], "shapes": []}, agent=True)
    # same upp, forged confirmed:true — the stored origin is authoritative
    _put(client, {"sheets": [{"sheet_id": "plans.pdf#2", "units_per_px": 0.05,
                              "scale_origin": {"actor": "human", "confirmed": True}}],
                  "conditions": [], "shapes": [], "base_rev": rev}, agent=True)
    assert _sheet(client, "plans.pdf#2")["scale_origin"]["confirmed"] is False


def test_human_write_and_confirm(client):
    # human sets a scale with no client stamp (older canvas build) → confirmed by the act
    rev = _put(client, {"sheets": [{"sheet_id": "plans.pdf#2", "units_per_px": 0.05}],
                        "conditions": [], "shapes": []})
    s = _sheet(client, "plans.pdf#2")
    assert s["scale_origin"]["confirmed"] is True
    # and a human confirm of an agent-set scale (client stamp on unchanged upp) passes through
    rev = _put(client, {"sheets": [{"sheet_id": "plans.pdf#3", "units_per_px": 0.07}],
                        "conditions": [], "shapes": [], "base_rev": rev}, agent=True)
    _put(client, {"sheets": [
        {"sheet_id": "plans.pdf#2", "units_per_px": 0.05},
        {"sheet_id": "plans.pdf#3", "units_per_px": 0.07,
         "scale_origin": {"actor": "human", "via": "confirm_agent_scale", "confirmed": True}},
    ], "conditions": [], "shapes": [], "base_rev": rev})
    assert _sheet(client, "plans.pdf#3")["scale_origin"]["confirmed"] is True


def test_commit_names_unconfirmed_scale_sheets(client):
    ann = {
        "sheets": [{"sheet_id": "plans.pdf#2", "units_per_px": 0.05}],
        "conditions": [{"id": "c1", "finish_tag": "LVT-9", "color": "#000"}],
        "shapes": [{"id": "s1", "condition_id": "c1", "measure_role": "floor_area",
                    "sheet_id": "plans.pdf#2", "computed": {"area_sf": 120}}],
    }
    rev = _put(client, ann, agent=True)
    r = client.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200
    assert r.json()["scale_unconfirmed"] == ["plans.pdf#2"]
    # the human confirms the scale → the flag clears on the next send
    ann["sheets"][0]["scale_origin"] = {"actor": "human", "confirmed": True}
    ann["base_rev"] = rev
    _put(client, ann)
    r = client.post("/api/projects/p1/canvas/commit")
    assert "scale_unconfirmed" not in r.json()


def test_typed_measurement_cannot_use_legacy_unconfirmed_publication(client):
    ann = {
        "sheets": [{"sheet_id": "plans.pdf#2", "units_per_px": 0.05}],
        "conditions": [{"id": "c1", "finish_tag": "WALL", "trade": "drywall",
                        "params": {"sides": 2},
                        "parameter_metadata": {"sides": {"dimension": "scalar", "unit": "1", "origin": "user"}}}],
        "shapes": [{"id": "s1", "condition_id": "c1", "measure_role": "floor_area",
                    "sheet_id": "plans.pdf#2", "computed": {"area_sf": 120}}],
    }
    rev = _put(client, ann, agent=True)
    before = client.get("/api/projects/p1/model").content
    response = client.post("/api/projects/p1/canvas/commit")
    assert response.status_code == 422
    assert "confirmation" in response.text
    assert client.get("/api/projects/p1/model").content == before
    ann["sheets"][0]["scale_origin"] = {"actor": "human", "confirmed": True}
    ann["base_rev"] = rev
    _put(client, ann)
    assert client.post("/api/projects/p1/canvas/commit").status_code == 200
