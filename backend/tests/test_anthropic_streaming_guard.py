"""The real anthropic SDK refuses a NON-streaming request whose expected duration exceeds
10 minutes ("Streaming is required ...") before any request is sent. The Division-9 extraction
call asks for max_tokens=64000, so on anthropic>=0.1xx every real parse failed. Earlier tests
mocked the client above that check. These use the REAL SDK client over an httpx MockTransport
(no network), so the SDK's own guard runs.
"""
import json

import httpx
import pytest

import ai_log
import claude
import config
import llm
from modules.estimator_guide import pipeline

USAGE = {"input_tokens": 11, "output_tokens": 7,
         "cache_creation_input_tokens": 5, "cache_read_input_tokens": 3}


def _message(content):
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": content, "stop_reason": "tool_use", "stop_sequence": None, "usage": USAGE}


TOOL_BLOCK = {"type": "tool_use", "id": "tu_1", "name": "submit_extraction", "input": {"rooms": [{"tag": "A"}]}}


def _sse(msg):
    def ev(name, data):
        return f"event: {name}\ndata: {json.dumps(data)}\n\n"
    start = dict(msg, content=[], stop_reason=None, usage=dict(USAGE, output_tokens=1))
    out = ev("message_start", {"type": "message_start", "message": start})
    for i, b in enumerate(msg["content"]):
        if b["type"] == "tool_use":
            out += ev("content_block_start", {"type": "content_block_start", "index": i,
                      "content_block": {"type": "tool_use", "id": b["id"], "name": b["name"], "input": {}}})
            out += ev("content_block_delta", {"type": "content_block_delta", "index": i,
                      "delta": {"type": "input_json_delta", "partial_json": json.dumps(b["input"])}})
        else:
            out += ev("content_block_start", {"type": "content_block_start", "index": i,
                      "content_block": {"type": "text", "text": ""}})
            out += ev("content_block_delta", {"type": "content_block_delta", "index": i,
                      "delta": {"type": "text_delta", "text": b["text"]}})
        out += ev("content_block_stop", {"type": "content_block_stop", "index": i})
    out += ev("message_delta", {"type": "message_delta", "delta": {"stop_reason": "tool_use", "stop_sequence": None},
                                "usage": {"output_tokens": USAGE["output_tokens"]}})
    out += ev("message_stop", {"type": "message_stop"})
    return out


def _real_client(seen, content, *, base_url=None, headers=None):
    from anthropic import Anthropic

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append((request, body))
        if body.get("stream"):
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  content=_sse(_message(content)).encode())
        return httpx.Response(200, json=_message(content))

    kw = {"base_url": base_url} if base_url else {}
    return Anthropic(api_key="k-test", max_retries=0, default_headers=headers or {},
                     http_client=httpx.Client(transport=httpx.MockTransport(handler)), **kw)


@pytest.fixture
def extraction(monkeypatch):
    seen = []
    client = _real_client(seen, [TOOL_BLOCK])
    monkeypatch.setattr(claude, "get_client", lambda: client)
    return seen


def test_extraction_64k_works_with_real_sdk_and_keeps_usage(extraction):
    out = pipeline._call_extraction_claude([], "read it", model="claude-opus-5-5", project_id="p1")
    assert out == {"rooms": [{"tag": "A"}]}
    (_, body), = extraction
    assert body["stream"] is True
    rec = ai_log.read_recent(1)[-1]
    assert rec["kind"] == "extract" and rec["model"] == "claude-opus-5-5"
    u = rec["usage"] if "usage" in rec else rec
    assert (u["input_tokens"], u["output_tokens"], u["cache_creation_input_tokens"],
            u["cache_read_input_tokens"]) == (11, 7, 5, 3)


def test_extraction_request_params_unchanged(extraction):
    pipeline._call_extraction_claude([{"type": "text", "text": "doc"}], "read it", model="claude-opus-5-5")
    (_, body), = extraction
    assert body["model"] == "claude-opus-5-5"
    assert body["max_tokens"] == pipeline._MAX_EXTRACT_TOKENS == 64000
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert [t["name"] for t in body["tools"]] == ["submit_extraction"]
    assert body["tool_choice"] == {"type": "auto"} and body["output_config"] == {"effort": "low"}
    assert body["messages"][0]["content"][-1] == {"type": "text", "text": "read it"}
    # Same fields as the non-streaming call; the only addition is the stream flag.
    assert set(body) == {"model", "max_tokens", "system", "tools", "tool_choice", "messages",
                         "output_config", "stream"}


def test_extraction_sonnet_thinking_param_survives_streaming(extraction):
    pipeline._call_extraction_claude([], "x", model="claude-sonnet-5-5")
    (_, body), = extraction
    assert body["thinking"] == {"type": "between_tools"}
    assert body["tool_choice"] == {"type": "auto"}


def test_gateway_base_url_and_headers_on_streamed_call(monkeypatch):
    seen = []
    client = _real_client(seen, [TOOL_BLOCK], base_url="http://control.test/anthropic",
                          headers={"Authorization": "Bearer tok", "X-OTP-Kind": "extract"})
    monkeypatch.setattr(claude, "get_client", lambda: client)
    assert pipeline._call_extraction_claude([], "x", model="claude-opus-5-5") == {"rooms": [{"tag": "A"}]}
    (req, body), = seen
    assert str(req.url) == "http://control.test/anthropic/v1/messages"
    assert req.headers["authorization"] == "Bearer tok" and req.headers["x-otp-kind"] == "extract"
    assert body["stream"] is True


def test_short_calls_stay_non_streaming(monkeypatch):
    seen = []
    client = _real_client(seen, [{"type": "text", "text": "hi"}])
    monkeypatch.setattr(claude, "get_client", lambda: client)
    resp = llm.complete(llm.Task.EXTRACT, system="s", messages=[{"role": "user", "content": "q"}], max_tokens=4096)
    assert resp.content[0].text == "hi"
    (_, body), = seen
    assert "stream" not in body and body["max_tokens"] == 4096


def test_llm_complete_long_call_streams(monkeypatch):
    seen = []
    client = _real_client(seen, [TOOL_BLOCK])
    monkeypatch.setattr(claude, "get_client", lambda: client)
    resp = llm.complete(llm.Task.EXTRACT, system="s", messages=[{"role": "user", "content": "q"}], max_tokens=64000)
    assert resp.content[0].input == {"rooms": [{"tag": "A"}]}
    assert seen[0][1]["stream"] is True


def test_sdk_guard_is_what_the_threshold_tracks():
    """If the SDK moves its limit, this fails and STREAM_ABOVE_MAX_TOKENS must follow."""
    from anthropic import Anthropic
    c = Anthropic(api_key="k")
    c._calculate_nonstreaming_timeout(claude.STREAM_ABOVE_MAX_TOKENS, None)  # must not raise
    with pytest.raises(ValueError, match="Streaming is required"):
        c._calculate_nonstreaming_timeout(claude.STREAM_ABOVE_MAX_TOKENS + 1500, None)
