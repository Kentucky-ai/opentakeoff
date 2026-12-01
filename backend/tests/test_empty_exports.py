"""An empty export is not a deliverable (QA: export_estimate said "Tell the estimator it is ready" for an estimate with
no lines, and the bid sheet answered ok at $0). The file still downloads for a person; the response says why it is
empty (X-OTP-Empty) and an agent's tool result says "nothing to export yet" instead of "ready". Fictional fixtures."""
import json

import pytest
from fastapi.testclient import TestClient

import agent_tools
import main
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine, Measure, ScopeItem, WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    for pid in ("empty", "full"):
        (tmp_path / pid).mkdir()
        (tmp_path / pid / "project.json").write_text(json.dumps({"id": pid, "name": f"Fictional {pid}", "status": "in_review"}))
    pipeline.save_model("empty", WorksheetModel(project_id="empty"))
    pipeline.save_model("full", WorksheetModel(
        project_id="full", scope_items=[ScopeItem(id="s", finish_tag="X", measure=Measure(area_sf=10))],
        estimate_lines=[EstimateLine(id="m", item="Fictional plank", role="finish", scope_item_ref="s", finish_tag="X", unit="sf", qty=10)],
        finish_price_overrides={"fictional plank": 2}))
    return TestClient(main.app)


@pytest.mark.parametrize("url", ["/api/projects/{p}/exports/takeoff.xlsx?prices=bid&view=estimate", "/api/projects/{p}/exports/takeoff.csv",
                                 "/api/projects/{p}/bidsheet", "/api/projects/{p}/condition-report"])
def test_an_empty_export_says_why_and_a_full_one_does_not(client, url):
    empty = client.get(url.format(p="empty"))
    assert empty.status_code == 200, empty.text
    assert "send the takeoff to the estimate" in empty.headers.get("x-otp-empty", "")
    full = client.get(url.format(p="full"))
    assert full.status_code == 200 and "x-otp-empty" not in full.headers


def test_an_agent_is_told_nothing_to_export_not_ready(client, monkeypatch):
    def loopback(name, method, path, base_url, token, **kw):
        return client.get(path, params=kw.get("params"))
    monkeypatch.setattr(agent_tools, "_loopback", loopback)
    out = agent_tools.run_tool("empty", "export_takeoff", {"format": "xlsx", "prices": "bid"}, "http://testserver", "t")["json"]
    assert out["ok"] is False and out["nothing_to_export"] is True
    assert "Nothing to export yet" in out["note"] and "ready" not in out["note"].replace("Do not tell the estimator a file is ready", "")
    out = agent_tools.run_tool("empty", "export_bidsheet", {}, "http://testserver", "t")["json"]
    assert out["nothing_to_export"] is True
    out = agent_tools.run_tool("full", "export_takeoff", {"format": "xlsx", "prices": "bid"}, "http://testserver", "t")["json"]
    assert out["ok"] is True and "ready" in out["note"] and "nothing_to_export" not in out
