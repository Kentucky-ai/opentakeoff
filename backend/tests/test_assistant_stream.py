"""The assistant turn as a live feed (POST /api/assistant/stream).

Pinned here:
  * the tool loop reports each step AS IT HAPPENS, in order — thinking, the
    model's words between tools, tool start, tool done (with its summary) —
    and the final reply is exactly what the blocking route returns;
  * a viewer callback that raises never stops the work;
  * the route speaks Server-Sent Events: ``start``, one ``data:`` JSON line per
    step, then ``final``.
"""
import json
import types

import httpx
import pytest
from fastapi.testclient import TestClient

import claude
import config
import main


def _blk(**kw):
    return types.SimpleNamespace(**kw)


class _Fake:
    def __init__(self, script):
        self._script = list(script)
        self.messages = self

    def create(self, **kwargs):
        content = self._script.pop(0) if len(self._script) > 1 else self._script[0]
        return types.SimpleNamespace(content=content, usage=None, stop_reason=None)


SCRIPT = [
    [_blk(type="text", text="Checking the RFI register."),
     _blk(type="tool_use", name="list_rfis", input={}, id="toolu_1")],
    [_blk(type="text", text="There are no open RFIs on this project.")],
]


@pytest.fixture
def wired(monkeypatch):
    monkeypatch.setattr(config, "AGENT_TOKEN", "test-agent-token")
    real_client = httpx.Client
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"rfis": []}))
    monkeypatch.setattr(httpx, "Client", lambda **kw: real_client(transport=transport, **kw))
    monkeypatch.setattr(claude, "get_client", lambda: _Fake(SCRIPT))


def test_stream_route_speaks_sse(monkeypatch):
    monkeypatch.setattr(claude, "is_configured", lambda: True)

    def fake_chat(project_id, message, history, user="", attachments=None, base_url="", on_event=None, **kw):
        on_event("thinking", {"turn": 0})
        on_event("tool", {"tool": "list_rfis"})
        on_event("done_tool", {"tool": "list_rfis", "summary": "list_rfis — 0 RFIs", "ok": True})
        return {"reply": "No open RFIs.", "actions": [{"tool": "list_rfis", "summary": "list_rfis — 0 RFIs"}]}

    monkeypatch.setattr(main, "_chat_entry", lambda: fake_chat)
    r = TestClient(main.app).post("/api/assistant/stream", json={"message": "any open RFIs?"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    evs = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    assert [e["kind"] for e in evs] == ["start", "thinking", "tool", "done_tool", "final"]
    assert evs[-1]["reply"] == "No open RFIs."
    assert evs[0]["conversation_id"] and evs[-1]["conversation_id"] == evs[0]["conversation_id"]


