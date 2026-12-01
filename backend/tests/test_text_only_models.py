"""A text-only Kentucky AI model is never sent a drawing image, and a refused request is not called unreachable.

Full stack 2026-11-21 (local Kentucky AI platform, DeepSeek): the Assistant called get_candidates_image while tracing a
corridor run; the image went to DeepSeek (capabilities.vision false in /v1/models), the platform answered 400, and the
panel said "Couldn't reach the AI service". The platform had been reached; it refused what it cannot read."""
import base64

import pytest

import chat_runtime
from agent_runtime.cerebras_provider import ProviderFailure, UnsupportedCapability
from agent_runtime.openai_compatible_provider import OpenAICompatibleClient

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 32).decode()
HISTORY = [
    {"role": "user", "content": "trace the corridor main"},
    {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "get_candidates_image", "input": {}}]},
    {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": [
        {"type": "text", "text": "the candidates"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG}}]}]},
]


def _client(vision):
    return OpenAICompatibleClient(base_url="https://ka.example.test/api/ka/v1", model="deepseek-chat", sdk=object(),
                                  service="Kentucky AI", provider="kentucky", supports_images=True, honor_model=True,
                                  models_source=lambda: {"deepseek-chat", "vision-model"}, vision_source=lambda: vision)


def _payload(client, model="deepseek-chat"):
    return client.messages.payload({"model": model, "system": "s", "messages": HISTORY, "tools": [],
                                    "max_tokens": 100})


def test_a_model_the_platform_lists_as_text_only_is_not_sent_the_image():
    with pytest.raises(UnsupportedCapability) as e:
        _payload(_client({"deepseek-chat": False, "vision-model": True}))
    assert "deepseek-chat reads text only" in str(e.value) and "no model request was sent" in str(e.value)


def test_a_vision_model_and_a_model_the_platform_says_nothing_about_still_get_it():
    for vision, model in (({"deepseek-chat": False, "vision-model": True}, "vision-model"), ({}, "deepseek-chat")):
        body = _payload(_client(vision), model)
        assert body["model"] == model
        assert any(isinstance(m.get("content"), list) and any(p.get("type") == "image_url" for p in m["content"])
                   for m in body["messages"])


def test_the_platforms_capabilities_are_read_from_its_model_rows(monkeypatch):
    import kentucky_link
    import llm
    monkeypatch.setattr(kentucky_link, "rows", lambda: [
        {"id": "deepseek-chat", "kind": "llm", "capabilities": {"vision": False}},
        {"id": "sonnet", "kind": "llm", "capabilities": {"vision": True}},
        {"id": "plain", "kind": "llm"},
        {"id": "plan_indexer", "kind": "extension", "capabilities": {"vision": True}}])
    assert llm._kentucky_vision() == {"deepseek-chat": False, "sonnet": True}


# the canonical naming (flooring 675579b2): a refusal is code "error" with "Kentucky AI refused this model request"
@pytest.mark.parametrize("status, code", [(400, "error"), (413, "error"), (409, "error"), (None, "provider_unreachable"),
                                          (429, "rate_limited"), (401, "signed_out"), (403, "key_rejected")])
def test_a_refused_request_is_not_called_unreachable(status, code):
    got, message = chat_runtime.classify_error(ProviderFailure("Kentucky AI request failed", status))
    assert got == code
    if code == "error":
        assert "refused this model request" in message and "reach" not in message
