"""send_takeoff_to_estimate: the canvas's Send to estimate from the chat.

owner 2026-10-22: eval on a seeded Chase copy with every shape accepted; build_estimate came back with 0 lines because
nothing had been sent, and the chat had no tool to send it. The tool is the same route the canvas uses
(POST /canvas/commit), called with the chat's agent token.
"""
import json

import agent_tools
from modules.estimator_guide import pipeline
from test_agent_shapes import HDR, ws  # noqa: F401 — ws is a fixture

_BUILDUP = [{"key": "f", "item": "CPT-01 broadloom", "role": "finish", "unit": "sf"},
            {"key": "l", "item": "Carpet labor", "role": "labor", "unit": "sf"}]


def _seed(tmp):
    doc_path = tmp / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(doc_path.read_text())
    doc["conditions"][0]["buildup"] = _BUILDUP
    doc["shapes"] = [
        {"id": "kept", "sheet_id": "plan.pdf#16", "condition_id": "c1", "measure_role": "floor_area",
         "computed": {"area_sf": 100.0}, "origin": {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": True}},
        {"id": "pending", "sheet_id": "plan.pdf#16", "condition_id": "c1", "measure_role": "floor_area",
         "computed": {"area_sf": 50.0}, "origin": {"method": "mcp_agent_v1", "actor": "agent:mcp", "reviewed": False}},
    ]
    doc_path.write_text(json.dumps(doc))


def test_the_tool_is_the_canvas_send_route():
    tool = agent_tools.BY_NAME["send_takeoff_to_estimate"]
    assert tool["method"] == "POST" and tool["path"] == "/api/projects/{project_id}/canvas/commit"
    assert set(tool["body"]) == {"dry_run", "locked_ok"} and tool["kind"] == "write"
    assert "send_takeoff_to_estimate" in agent_tools.BY_NAME["build_estimate"]["description"]


def test_the_chat_sends_the_accepted_takeoff_and_a_dry_run_writes_nothing(ws):  # noqa: F811
    client, tmp = ws
    _seed(tmp)
    dry = client.post("/api/projects/p1/canvas/commit", json={"dry_run": True}, headers=HDR)
    assert dry.status_code == 200, dry.text
    assert pipeline.load_model("p1") is None or not pipeline.load_model("p1").scope_items
    sent = client.post("/api/projects/p1/canvas/commit", json={}, headers=HDR)
    assert sent.status_code == 200, sent.text
    items = {s.finish_tag: s for s in pipeline.load_model("p1").scope_items}
    assert items["CPT-01"].measure.area_sf == 100.0          # the accepted room only; the pending proposal is not sent


def test_the_estimate_says_when_the_accepted_takeoff_moved_since_it_was_sent(ws):  # noqa: F811
    """a tester's sandbox 2026-10-22: a re-tag accepted on the canvas left its area on the old line and the chat answered
    from that estimate. The dry run answers whether a send would move the estimate."""
    client, tmp = ws
    _seed(tmp)
    client.post("/api/projects/p1/canvas/commit", json={}, headers=HDR).raise_for_status()
    now = client.post("/api/projects/p1/canvas/commit", json={"dry_run": True}, headers=HDR).json()["change"]
    assert now["moved"] is False                               # just sent: current
    doc_path = tmp / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(doc_path.read_text())
    doc["shapes"][1]["origin"]["reviewed"] = True              # the person accepts the second room
    doc_path.write_text(json.dumps(doc))
    later = client.post("/api/projects/p1/canvas/commit", json={"dry_run": True}, headers=HDR).json()["change"]
    assert later["moved"] is True
    assert pipeline.load_model("p1").scope_items[0].measure.area_sf == 100.0     # the dry run wrote nothing


def test_estimate_summary_carries_the_unsent_takeoff_and_the_next_call(monkeypatch):
    import httpx
    from test_agent_model_revision import _mock
    moved = {"value": True}

    def handle(request):
        if request.url.path.endswith("/canvas/commit"):
            assert json.loads(request.content) == {"dry_run": True}
            return httpx.Response(200, json={"dry_run": True, "change": {
                "moved": moved["value"], "bid_total_before": 1000.0, "bid_total_after": 1150.0,
                "finishes": [{"finish": "CPT-01", "before": 500.0, "after": 650.0}]}})
        return httpx.Response(200, json={"totals": {"bid_total": 1000.0}, "lines": []})

    _mock(monkeypatch, handle)
    out = agent_tools.run_tool("p1", "estimate_summary", {}, "http://local", token="t")["json"]
    unsent = out["takeoff_not_sent"]
    assert unsent["bid_total_now"] == 1000.0 and unsent["bid_total_after_send"] == 1150.0
    assert "send_takeoff_to_estimate" in unsent["next"]
    moved["value"] = False
    assert "takeoff_not_sent" not in agent_tools.run_tool("p1", "estimate_summary", {}, "http://local", token="t")["json"]
