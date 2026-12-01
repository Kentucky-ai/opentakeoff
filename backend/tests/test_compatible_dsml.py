"""Kentucky AI's client (the app's every AI call) reads DeepSeek's own tool-call markup as tool calls, as the OpenRouter
adapter does. Platform verification 2026-11-30: on DeepSeek V4.1 Flash Fast through Kentucky AI, 4 answers in 63 were
the raw markup (`<｜DSML｜ calls>` ...) shown to the person, and no tool ran."""
import json

import httpx
from openai import OpenAI

from agent_runtime.openai_compatible_provider import OpenAICompatibleClient
from tests.test_openrouter_provider import LIVE_DSML, chunk, encoded

MODEL = "deepseek-v4-1-flash-1017-fast"


def stream_of(parts, finish="stop"):
    def respond(request):
        body = encoded([chunk(MODEL, {"content": p}) for p in parts] + [chunk(MODEL, finish=finish)])
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
    c = OpenAICompatibleClient(base_url="https://fixture.kentucky.invalid/api/ka/v1", model=MODEL, key="fixture",
                               service="Kentucky AI", provider="kentucky")
    c.sdk = OpenAI(api_key="fixture", base_url="https://fixture.kentucky.invalid/api/ka/v1", max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(respond)))
    with c.messages.stream(model=MODEL, max_tokens=64, system="s", messages=[{"role": "user", "content": "Rows?"}]) as st:
        shown = "".join(st.text_stream)
        return shown, st.get_final_message()


def test_markup_runs_as_tool_calls_and_never_reaches_the_screen():
    shown, reply = stream_of(["Reading the schedule.\n"] + LIVE_DSML)
    assert "DSML" not in shown and shown == "Reading the schedule.\n"
    assert reply.stop_reason == "tool_use"
    calls = [b for b in reply.content if b.type == "tool_use"]
    assert [(x.name, x.input) for x in calls] == [("query_table", {"row_key": "", "sheet": "county-eoc-bidset.pdf#26"})]


def test_markup_alone_with_no_prose():
    shown, reply = stream_of(LIVE_DSML)
    assert shown == "" and reply.stop_reason == "tool_use"


def test_plain_text_is_unchanged():
    shown, reply = stream_of(["Eleven ", "fixtures."])
    assert shown == "Eleven fixtures." and reply.content[0].text == "Eleven fixtures."


def test_a_rate_limited_call_waits_and_asks_again(monkeypatch):
    import time
    from agent_runtime import openai_compatible_provider as P
    monkeypatch.setattr(P.CompatibleStream, "RETRY_WAITS", (0.0, 0.0))
    monkeypatch.setattr(time, "sleep", lambda s: None)
    calls = []

    def respond(request):
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, json={"error": {"message": "limit 60/min", "type": "rate_limit_error"}})
        body = encoded([chunk(MODEL, {"content": "OK"}), chunk(MODEL, finish="stop")])
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
    c = OpenAICompatibleClient(base_url="https://fixture.kentucky.invalid/api/ka/v1", model=MODEL, key="fixture",
                               service="Kentucky AI", provider="kentucky")
    c.sdk = OpenAI(api_key="fixture", base_url="https://fixture.kentucky.invalid/api/ka/v1", max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(respond)))
    with c.messages.stream(model=MODEL, max_tokens=64, system="s", messages=[{"role": "user", "content": "x"}]) as st:
        assert "".join(st.text_stream) == "OK"
    assert len(calls) == 3


def test_a_spending_limit_refusal_keeps_the_platforms_words():
    import chat_runtime
    msg = ("This would go over your monthly limit of $10.00: $9.99 is already used or set aside this month, and this "
           "needs up to $0.05. Raise the limit on the Billing page to go ahead.")

    def respond(request):
        return httpx.Response(402, json={"error": {"message": msg, "type": "payment_required", "code": "spend_limit"}})
    c = OpenAICompatibleClient(base_url="https://fixture.kentucky.invalid/api/ka/v1", model=MODEL, key="fixture",
                               service="Kentucky AI", provider="kentucky")
    c.sdk = OpenAI(api_key="fixture", base_url="https://fixture.kentucky.invalid/api/ka/v1", max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(respond)))
    try:
        with c.messages.stream(model=MODEL, max_tokens=64, system="s", messages=[{"role": "user", "content": "x"}]):
            pass
    except Exception as e:  # noqa: BLE001
        code, said = chat_runtime.classify_error(e)
    assert code == "plan_limit" and "monthly limit of $10.00" in said and "trial" not in said
