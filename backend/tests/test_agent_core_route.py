"""The app's chat routes run agent_core by default: same SSE feed and reply shape, tools through the one registry."""
import json
import types

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture
def core(monkeypatch):
    calls = []

    class Model:
        model = "m"

        def __init__(self):
            self.messages = self
            self.n = 0

        def create(self, **kw):
            self.n += 1
            calls.append(kw)
            if self.n == 1:
                return types.SimpleNamespace(content=[types.SimpleNamespace(type="tool_use", id="t1", name="list_rfis",
                                                                            input={})], usage=None)
            return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text="No open RFIs.")], usage=None)

    import llm
    monkeypatch.setattr(llm, "assistant_client", lambda: Model())
    monkeypatch.setattr(llm, "assistant_configured", lambda: True)
    from agent_core import catalogue
    monkeypatch.setattr(catalogue, "fetch", lambda force=False: ([], {}))
    import agent_tools
    ran = []
    monkeypatch.setattr(agent_tools, "run_tool", lambda pid, name, args, base, token="", attachments=None, **k:
                        ran.append(name) or {"json": {"rfis": []}})
    return calls, ran


def test_the_chat_entry_is_agent_core():
    from agent_core import loop
    assert main._chat_entry() is loop.chat


def test_stream_route_runs_agent_core(core, monkeypatch):
    calls, ran = core
    import store
    pid = store.create_project("Route Fixture")["id"]
    with TestClient(main.app) as c:
        r = c.post("/api/assistant/stream", json={"project_id": pid, "message": "any open RFIs?", "turn_id": "t-core-1"})
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    kinds = [e["kind"] for e in events]
    assert r.status_code == 200 and "tool" in kinds and "done_tool" in kinds
    final = next(e for e in events if e["kind"] == "final")
    assert final["reply"] == "No open RFIs." and ran == ["list_rfis"]
    assert any(t["name"] == "find_tools" for t in calls[0]["tools"])
