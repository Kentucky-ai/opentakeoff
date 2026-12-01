"""The blocking assistant route names a model failure the way the panel's stream does (electrical trade check
2026-11-21, set 004 on the local stack): a tool's sheet image went to DeepSeek, the service refused it 400, and
POST /api/assistant/chat answered a bare HTTP 500 "internal error"."""
import pytest
from fastapi.testclient import TestClient

import llm
import main
from agent_runtime.cerebras_provider import ProviderFailure


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(llm, "assistant_configured", lambda: True)
    return TestClient(main.app, raise_server_exceptions=False)


@pytest.mark.parametrize("status,code,http", [(400, "error", 502), (429, "rate_limited", 429), (None, "provider_unreachable", 502)])
def test_a_model_failure_is_named_not_a_bare_500(client, monkeypatch, status, code, http):
    def chat(*_a, **_k):
        raise ProviderFailure("Kentucky AI request failed; no tool calls from this response ran", status)
    monkeypatch.setattr(main, "_chat_entry", lambda: chat)
    r = client.post("/api/assistant/chat", json={"message": "count the data outlets"})
    assert r.status_code == http, r.text
    detail = r.json()["detail"]
    assert detail["code"] == code and "internal error" not in detail["message"].lower() and len(detail["message"]) > 20


def test_a_bug_in_the_turn_is_still_a_500(client, monkeypatch):
    def chat(*_a, **_k):
        raise AttributeError("a real bug")
    monkeypatch.setattr(main, "_chat_entry", lambda: chat)
    assert client.post("/api/assistant/chat", json={"message": "hi"}).status_code == 500
