"""Actual OpenAI-compatible SDK stream plus guarded API effects; no paid calls."""
import copy
import json

import httpx
import pytest
from openai import OpenAI

from agent_runtime.cerebras_provider import CerebrasClient, ModelProtocolError, UnsupportedCapability, messages, tool_schema


def encoded(chunks):
    return ("".join("data: " + json.dumps(chunk) + "\n\n" for chunk in chunks) + "data: [DONE]\n\n").encode()


def event(delta=None, *, finish=None, usage=None):
    return {"id": "fixture", "object": "chat.completion.chunk", "created": 1, "model": "gpt-oss-120b",
            "choices": [{"index": 0, "delta": delta or {}, "finish_reason": finish}] if usage is None else [],
            "usage": usage}


def call(index, identity=None, name=None, arguments=None):
    return {"index": index, **({"id": identity, "type": "function"} if identity else {}),
            "function": {**({"name": name} if name else {}), **({"arguments": arguments} if arguments is not None else {})}}


class Wire:
    def __init__(self, *, finish="tool_calls", invalid=False):
        self.requests, self.ids = [], []
        self.finish, self.invalid = finish, invalid

    def respond(self, request):
        data = json.loads(request.content)
        self.requests.append(data)
        n = len(self.requests) - 1
        assert request.url.host == "fixture.cerebras.invalid"
        assert data["model"] == "gpt-oss-120b" and data["stream"] is True
        assert data["reasoning_format"] == "parsed" and data["max_completion_tokens"] == 6000
        if n == 0:
            chunks = [event({"reasoning": "fixture-only private reasoning"}),
                      event({"tool_calls": [call(0, "read", "get_", '{"summary":')]}),
                      event({"tool_calls": [call(1, "list", "list_candidates", '{"analysis_id":')]}),
                      event({"tool_calls": [call(0, name="annotations", arguments='true}')]}),
                      event({"tool_calls": [call(1, arguments='"analysis_fixture"}')]}), event(finish=self.finish)]
            if self.invalid:
                chunks = [event({"tool_calls": [call(0, "bad", "propose_candidates", '{"candidate_ids":')]}) , event(finish="tool_calls")]
        elif n == 1:
            assert data["messages"][-2]["role"] == "tool" and data["messages"][-2]["tool_call_id"] == "read"
            assert data["messages"][-1]["role"] == "tool" and data["messages"][-1]["tool_call_id"] == "list"
            self.ids = [c["candidate_id"] for c in json.loads(data["messages"][-1]["content"])["candidates"]]
            previous = next(m for m in reversed(data["messages"]) if m["role"] == "assistant")
            assert previous["reasoning"] == "fixture-only private reasoning"
            chunks = [event({"tool_calls": [call(0, "inspect", "get_candidate", json.dumps({"candidate_id": self.ids[0]}))]}), event(finish="tool_calls")]
        elif n == 2:
            chunks = [event({"tool_calls": [call(0, "propose", "propose_candidates", json.dumps({"candidate_ids": self.ids, "condition_id": "c1"}))]}), event(finish="tool_calls")]
        elif n == 3:
            assert json.loads(data["messages"][-1]["content"])["proposed"] == len(self.ids)
            chunks = [event({"tool_calls": [call(0, "verify", "get_annotations", '{"summary":true}')]}), event(finish="tool_calls")]
        else:
            chunks = [event({"content": "Proposed by reference; review the source drawing and Accept them on the canvas."}), event(finish="stop")]
        chunks.append(event(usage={"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}))
        return httpx.Response(200, content=encoded(chunks), headers={"content-type": "text/event-stream"})


def provider(wire):
    sdk = OpenAI(api_key="fictional-sdk-fixture", base_url="https://fixture.cerebras.invalid/v1", max_retries=0,
                 http_client=httpx.Client(transport=httpx.MockTransport(wire.respond)))
    client = CerebrasClient(sdk=sdk)
    client.scripted = True
    return client


def test_images_are_refused_before_the_provider_request_and_never_dropped():
    wire = Wire(); client = provider(wire)
    with pytest.raises(UnsupportedCapability, match="no evidence was dropped"):
        client.messages.stream(system="rules", messages=[{"role": "user", "content": [{"type": "image", "source": {"data": "fixture"}}]}])
    assert wire.requests == []
    client.close()


def test_schema_projection_keeps_server_contract_and_open_map_semantics():
    schema = {"type": "object", "properties": {"ids": {"type": "array", "minItems": 1, "maxItems": 20,
              "uniqueItems": True, "items": {"type": "string", "pattern": "^cand_", "maxLength": 80}}},
              "required": ["ids"], "additionalProperties": False}
    original = copy.deepcopy(schema)
    projected, strict = tool_schema(schema)
    assert strict is True and projected["required"] == ["ids"]
    assert projected["properties"]["ids"] == {"type": "array", "items": {"type": "string"}}
    assert schema == original, "provider decoding projection must not weaken server validators"
    schema["properties"]["params"] = {"type": "object", "additionalProperties": {"type": "number"}}
    projected, strict = tool_schema(schema)
    assert strict is False and projected == schema, "dynamic named parameters are not erased to obtain strict decoding"


def test_tool_error_roles_and_ids_remain_paired():
    from agent_runtime.cerebras_provider import Block
    wire = messages("rules", [{"role": "assistant", "content": [Block("tool_use", id="one", name="get_annotations", input={})]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "one", "is_error": True, "content": "request refused"}]}])
    assert wire[-2]["tool_calls"][0]["id"] == wire[-1]["tool_call_id"] == "one"
    assert wire[-1]["role"] == "tool" and json.loads(wire[-1]["content"])["status"] == "error"


def test_mixed_decoding_catalog_uses_uniform_mode_without_erasing_open_maps():
    client = provider(Wire())
    try:
        schemas = [{"name": "closed", "input_schema": {"type": "object", "properties": {}, "additionalProperties": False}},
                   {"name": "open", "input_schema": {"type": "object", "additionalProperties": {"type": "number"}}}]
        original = copy.deepcopy(schemas)
        payload = client.messages.payload({"messages": [], "tools": schemas})
        assert all(t["function"]["strict"] is False for t in payload["tools"])
        assert payload["tools"][1]["function"]["parameters"] == schemas[1]["input_schema"]
        assert schemas == original
        payload = client.messages.payload({"messages": [], "tools": schemas[:1]})
        assert payload["tools"][0]["function"]["strict"] is True
    finally:
        client.close()


def test_native_pdf_reply_bytes_are_not_confused_with_provider_context_tokens():
    client = provider(Wire())
    try:
        counted = client.messages.count_tokens(messages=[{"role": "user", "content": "drawing text " * 15000}])
        assert counted.input_tokens == 131072
        from agent_runtime.cerebras_provider import ProviderFailure
        with pytest.raises(ProviderFailure, match="serialization"):
            client.messages.count_tokens(messages=[{"role": "user", "content": "x" * 4_000_001}])
    finally:
        client.close()


def all_ui_tools():
    import agent_tools
    from unittest.mock import patch
    with patch.object(agent_tools.suites, "is_on", lambda _: True):
        return [t for t in agent_tools.schemas() if agent_tools.BY_NAME[t["name"]]["kind"] != "image"]


