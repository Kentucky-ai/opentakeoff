"""OpenRouter adapter (the DeepSeek assistant client) over the real OpenAI SDK stream; no paid calls."""
import json

import httpx
import pytest
from openai import OpenAI

from agent_runtime.openrouter_provider import MODELS, OpenRouterClient

DEEPSEEK = "deepseek/deepseek-v4.1-flash"


def encoded(chunks):
    return ("".join("data: " + json.dumps(chunk) + "\n\n" for chunk in chunks) + "data: [DONE]\n\n").encode()


def chunk(model, delta=None, finish=None, usage=None):
    return {"id": "fixture", "object": "chat.completion.chunk", "created": 1, "model": model, "provider": "Baseten",
            "choices": [] if usage else [{"index": 0, "delta": delta or {}, "finish_reason": finish}], "usage": usage}


def client(respond):
    sdk = OpenAI(api_key="fixture", base_url="https://fixture.openrouter.invalid/api/v1", max_retries=0,
                 http_client=httpx.Client(transport=httpx.MockTransport(respond)))
    return OpenRouterClient(model=DEEPSEEK, sdk=sdk)


def test_pins_its_hosts_and_splits_cached_tokens_out_of_usage():
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        usage = {"prompt_tokens": 1200, "completion_tokens": 40, "prompt_tokens_details": {"cached_tokens": 200}}
        body = encoded([chunk(DEEPSEEK, {"content": "Two diffusers."}), chunk(DEEPSEEK, finish="stop"), chunk(DEEPSEEK, usage=usage)])
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
    with client(respond).messages.stream(model=DEEPSEEK, max_tokens=64, system="s", messages=[{"role": "user", "content": "Count"}]) as st:
        list(st.text_stream)
        reply = st.get_final_message()
    hosts = MODELS[DEEPSEEK]["upstream"]
    assert sent[0]["provider"]["order"] == hosts and sent[0]["provider"]["only"] == hosts
    assert reply.content[0].text == "Two diffusers."
    assert (reply.usage.input_tokens, reply.usage.cache_read_input_tokens) == (1000, 200)


def test_tool_images_follow_their_tool_messages():
    from agent_runtime.openrouter_provider import messages
    image = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "QUJD" * 50}}
    history = [{"role": "user", "content": "Read the schedule"},
               {"role": "assistant", "content": [{"type": "tool_use", "id": "c1", "name": "get_sheet_image", "input": {"sheet_id": "a.pdf#2"}},
                                                 {"type": "tool_use", "id": "c2", "name": "read_sheet_text", "input": {"sheet_id": "a.pdf#2"}}]},
               {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": [image, {"type": "text", "text": "rendered"}]},
                                            {"type": "tool_result", "tool_use_id": "c2", "content": "29 hits"}]}]
    sent = messages("system", history)
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "tool", "tool", "user"]
    assert sent[3]["tool_call_id"] == "c1" and "1 image(s)" in sent[3]["content"] and sent[4]["content"] == "29 hits"
    assert sent[5]["content"][1] == {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "QUJD" * 50}}


def test_an_output_limit_stop_is_max_tokens_and_runs_no_cut_off_call():
    """Live 2026-10-20, Office AE-100: a reply that filled its output ended the turn as a protocol error. It is answered as
    max_tokens (the assistant's smaller-step retry) and a tool call streamed before the cut never runs."""
    def respond(request):
        call = {"tool_calls": [{"index": 0, "id": "c1", "type": "function", "function": {"name": "trace_room", "arguments": '{"sheet_id": "a'}}]}
        body = encoded([chunk(DEEPSEEK, {"content": "Partial"}), chunk(DEEPSEEK, call), chunk(DEEPSEEK, finish="length")])
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
    with client(respond).messages.stream(model=DEEPSEEK, max_tokens=64, system="fixture",
                                         messages=[{"role": "user", "content": "Count"}]) as stream:
        list(stream.text_stream)
        reply = stream.get_final_message()
    assert reply.stop_reason == "max_tokens"
    assert [b.type for b in reply.content] == ["text"] and reply.content[0].text == "Partial"


LIVE_DSML = ["<｜DSML｜ calls>\n<｜DSML｜ invoke name=\"", "query_table\">\n<｜DSML｜ parameter", " name=\"row",
             "_key\" string=\"false", "\">\"\"", "</｜DSML｜ parameter>\n<｜DSML｜", " parameter name=\"sheet\" string",
             "=\"true\">county-e", "oc-bidset", ".pdf#26</｜DSML｜ parameter", ">\n</｜DSML｜ invoke>\n",
             "</｜DSML｜ calls>"]


def stream_of(parts, finish="stop"):
    def respond(request):
        body = encoded([chunk(DEEPSEEK, {"content": p}) for p in parts] + [chunk(DEEPSEEK, finish=finish)])
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
    with client(respond).messages.stream(model=DEEPSEEK, max_tokens=64, system="s",
                                         messages=[{"role": "user", "content": "Door schedule?"}]) as st:
        shown = "".join(st.text_stream)
        return shown, st.get_final_message()


def test_tool_calls_written_as_deepseek_markup_run_as_tool_calls():
    """Live 2026-10-20 on the public demo: the upstream returned DeepSeek's own tool-call markup as text, the visitor saw
    `<｜DSML｜ invoke name="query_table">` and no tool ran. The markup becomes the tool call and never reaches the screen."""
    shown, reply = stream_of(["Reading the door schedule.\n"] + LIVE_DSML)
    assert "DSML" not in shown and shown == "Reading the door schedule.\n"
    assert reply.stop_reason == "tool_use"
    calls = [b for b in reply.content if b.type == "tool_use"]
    assert [(c.name, c.input) for c in calls] == [("query_table", {"row_key": "", "sheet": "county-eoc-bidset.pdf#26"})]
    assert calls[0].id and [b.text for b in reply.content if b.type == "text"] == ["Reading the door schedule.\n"]


def test_several_markup_calls_and_typed_values():
    parts = ["<｜DSML｜ calls>\n<｜DSML｜ invoke name=\"find_text\">\n",
             "<｜DSML｜ parameter name=\"query\" string=\"true\">CPT-1</｜DSML｜ parameter>\n",
             "<｜DSML｜ parameter name=\"limit\" string=\"false\">5</｜DSML｜ parameter>\n</｜DSML｜ invoke>\n",
             "<｜DSML｜ invoke name=\"list_sheets\">\n</｜DSML｜ invoke>\n</｜DSML｜ calls>"]
    shown, reply = stream_of(parts)
    calls = [b for b in reply.content if b.type == "tool_use"]
    assert [(c.name, c.input) for c in calls] == [("find_text", {"query": "CPT-1", "limit": 5}), ("list_sheets", {})]
    assert len({c.id for c in calls}) == 2 and shown == ""


def test_plain_answers_and_a_lone_angle_bracket_are_untouched():
    shown, reply = stream_of(["Doors 101 ", "< 102 are hollow metal."])
    assert shown == "Doors 101 < 102 are hollow metal." and reply.stop_reason == "end_turn"


@pytest.mark.parametrize('finish', ['stop', 'tool_calls'])
def test_double_bar_markup_from_workspace_is_parsed_across_every_split(finish):
    # Real workspace trial 2026-10-25: these doubled delimiters leaked into
    # the answer and no tool ran. Replay every boundary, including inside DSML.
    markup = ('<｜｜DSML｜｜ calls>\n<｜｜DSML｜｜ invoke name="trade_takeoff">\n'
              '<｜｜DSML｜｜ parameter name="trade" string="true">plumbing</｜｜DSML｜｜ parameter>\n'
              '</｜｜DSML｜｜ invoke>\n</｜｜DSML｜｜ calls>')
    for split in range(1, len(markup)):
        shown, reply = stream_of(['Reading.\n', markup[:split], markup[split:]], finish=finish)
        assert shown == 'Reading.\n', split
        assert reply.stop_reason == 'tool_use'
        assert [(b.name, b.input) for b in reply.content if b.type == 'tool_use'] == [
            ('trade_takeoff', {'trade': 'plumbing'})]


def test_truncated_double_bar_markup_cannot_run_or_leak_as_an_answer():
    shown, reply = stream_of(['Checking.\n<｜｜DSML｜｜ invoke name="add_condition">'], finish='length')
    assert shown == 'Checking.\n' and reply.stop_reason == 'max_tokens'
    assert all(b.type != 'tool_use' for b in reply.content)
    assert [b.text for b in reply.content if b.type == 'text'] == ['Checking.\n']


def test_markup_under_a_tool_calls_finish_still_runs():
    """Live 2026-10-20: turns that said "I'll pull the room finish schedule" then ended with no tool run: the upstream
    marked the reply tool_calls but sent the calls as markup, and the client refused a tool_calls finish without calls."""
    shown, reply = stream_of(["I'll pull the room finish schedule straight from the sheet.\n"] + LIVE_DSML, finish="tool_calls")
    assert reply.stop_reason == "tool_use" and "DSML" not in shown
    assert [b.name for b in reply.content if b.type == "tool_use"] == ["query_table"]


def test_markup_variants_are_read():
    parts = ["<｜DSML｜function_calls>\n<｜DSML｜invoke name='list_sheets'>\n",
             "<｜DSML｜parameter name=kind string=true>floor</｜DSML｜parameter>\n",
             "</｜DSML｜invoke>\n<｜DSML｜invoke name=\"find_text\">\n",
             "<｜DSML｜parameter name=\"query\">CPTT-1</｜DSML｜parameter>\n</｜DSML｜function_calls>"]
    _, reply = stream_of(parts)
    assert [(b.name, b.input) for b in reply.content if b.type == "tool_use"] == [("list_sheets", {"kind": "floor"}),
                                                                                   ("find_text", {"query": "CPTT-1"})]


@pytest.mark.parametrize('delimiter', ['｜DSML｜', '｜｜DSML｜｜'])
def test_markup_in_the_reasoning_with_an_empty_reply_runs(delimiter):
    def respond(request):
        reasoning = [{"reasoning": "Need the schedule.\n" + "".join(LIVE_DSML).replace('｜DSML｜', delimiter)}]
        body = encoded([chunk(DEEPSEEK, r) for r in reasoning] + [chunk(DEEPSEEK, finish="stop")])
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
    with client(respond).messages.stream(model=DEEPSEEK, max_tokens=64, system="s",
                                         messages=[{"role": "user", "content": "Finishes?"}]) as st:
        list(st.text_stream)
        reply = st.get_final_message()
    assert [b.name for b in reply.content if b.type == "tool_use"] == ["query_table"]


def test_markup_no_rule_reads_is_logged_and_kept_off_the_screen(caplog):
    shown, reply = stream_of(["Checking.\n", "<｜DSML｜ something new>{}</｜DSML｜ something new>"])
    assert shown == "Checking.\n" and reply.stop_reason == "end_turn"
    assert [b.text for b in reply.content if b.type == "text"] == ["Checking.\n"]
    assert "DeepSeek tool markup not read" in caplog.text


def test_a_busy_upstream_is_asked_again_before_the_turn_fails(monkeypatch):
    """Live 2026-10-21 on the public demo: one 503 from OpenRouter on the 7th call of "Find the rooms" ended the turn
    with "Couldn't reach the AI service" after the rooms were already found. Nothing had come back, so it asks again."""
    import pytest
    from agent_runtime import openrouter_provider
    from agent_runtime.cerebras_provider import ProviderFailure
    monkeypatch.setattr(openrouter_provider.time, "sleep", lambda s: None)
    calls = []

    def flaky(request):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(503, json={"error": {"message": "upstream unavailable"}})
        body = encoded([chunk(DEEPSEEK, {"content": "Fourteen rooms."}), chunk(DEEPSEEK, finish="stop")])
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
    with client(flaky).messages.stream(model=DEEPSEEK, max_tokens=64, system="s", messages=[{"role": "user", "content": "Rooms"}]) as st:
        list(st.text_stream)
        assert st.get_final_message().content[0].text == "Fourteen rooms."
    assert len(calls) == 2

    calls.clear()
    with pytest.raises(ProviderFailure) as down:
        with client(lambda r: (calls.append(1), httpx.Response(503, json={"error": {"message": "down"}}))[1]).messages.stream(
                model=DEEPSEEK, max_tokens=64, system="s", messages=[{"role": "user", "content": "Rooms"}]):
            pass
    assert len(calls) == 1 + len(openrouter_provider.RETRY_WAITS) and down.value.status_code == 503

    calls.clear()
    with pytest.raises(ProviderFailure):
        with client(lambda r: (calls.append(1), httpx.Response(401, json={"error": {"message": "bad key"}}))[1]).messages.stream(
                model=DEEPSEEK, max_tokens=64, system="s", messages=[{"role": "user", "content": "Rooms"}]):
            pass
    assert len(calls) == 1


def test_deepseek_thinks_except_on_the_round_that_reads_a_fresh_image():
    """Sierra A8.1 2026-10-22: effort and a thinking cap were ignored once an image was in the request (8-16k thinking
    tokens a round), so the round reading a tool's image runs unthinking. Audit 2026-10-22: with every tool round
    unthinking, the answer written from the tool results contradicted its own cited cells in 7 of 8 runs, so the other
    rounds think, sent without their earlier images."""
    from agent_runtime.openrouter_provider import IMAGE_DROPPED
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        body = encoded([chunk(DEEPSEEK, {"content": "ok"}), chunk(DEEPSEEK, finish="stop")])
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    def run(history):
        with client(respond).messages.stream(model=DEEPSEEK, max_tokens=64, system="s", messages=history) as st:
            list(st.text_stream)
        return sent[-1]
    image = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "QUJD" * 50}}
    look = [{"role": "user", "content": "Go"},
            {"role": "assistant", "content": [{"type": "reasoning", "text": "fixture reasoning\n"}, {"type": "tool_use", "id": "c1", "name": "get_sheet_image", "input": {}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": [image, {"type": "text", "text": "A101"}]}]}]
    assert run(look[:1])["reasoning"] == {"effort": "medium"}            # the round that reads the request plans
    looked = run(look)
    assert looked["reasoning"] == {"effort": "none"}                     # reading a fresh image: unthinking
    assert any(p.get("type") == "image_url" for m in looked["messages"] if isinstance(m.get("content"), list) for p in m["content"])
    answer = run(look + [{"role": "assistant", "content": [{"type": "tool_use", "id": "c2", "name": "query_table", "input": {}}]},
                         {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c2", "content": "100 FLOOR RF-1"}]}])
    # the answer from tool results thinks (never "none": 7 of 8 audit answers contradicted their cells unthinking), at
    # DeepSeek's low level (held-out sets 34-35: 22/23 correct at low vs 21/23 at medium, shorter tails)...
    assert answer["reasoning"] == {"effort": "low"} and answer["reasoning"]["effort"] != "none"
    assistants = [m for m in answer["messages"] if m["role"] == "assistant"]
    assert [m["reasoning"] for m in assistants] == ["fixture reasoning\n", ""]
    assert [m["tool_calls"][0]["id"] for m in assistants] == ["c1", "c2"]
    assert "reasoning" not in look[1]  # projection must not mutate stored history
    parts = [p for m in answer["messages"] if isinstance(m.get("content"), list) for p in m["content"]]
    assert not any(p.get("type") == "image_url" for p in parts)          # ...without the earlier image
    assert {"type": "text", "text": IMAGE_DROPPED} in parts
    assert look[2]["content"][0]["content"][0] is image                  # the conversation itself is unchanged
    attached = run([{"role": "user", "content": [image, {"type": "text", "text": "What is this?"}]}])
    assert attached["reasoning"] == {"effort": "medium"}                 # the person's own picture is read with thought


def test_only_the_newest_image_and_recent_results_are_sent_whole():
    from agent_runtime.openrouter_provider import IMAGE_DROPPED, lean, messages
    image = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "QUJD" * 50}}
    from agent_runtime.openrouter_provider import CUT_STEP

    def rounds(n):
        history = [{"role": "user", "content": "Take off the floors"}]
        for k in range(n):
            history += [{"role": "assistant", "content": [{"type": "tool_use", "id": f"c{k}", "name": "get_sheet_image", "input": {}}]},
                        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"c{k}", "content": [image, {"type": "text", "text": "x" * 4000}]}]}]
        return history
    history = rounds(CUT_STEP + 2)
    sent = lean(messages("system", history), keep_images=1, old_result_chars=1500)
    pictures = [m for m in sent if m["role"] == "user" and isinstance(m["content"], list)
                and any(p.get("type") == "image_url" for p in m["content"])]
    assert len(pictures) == 1 and pictures[0] is sent[-1]                       # the newest one only
    assert sum(1 for m in sent if isinstance(m["content"], list) and {"type": "text", "text": IMAGE_DROPPED} in m["content"]) == CUT_STEP + 1
    tools = [m for m in sent if m["role"] == "tool"]
    assert all(len(m["content"]) < 1600 for m in tools[:CUT_STEP]) and all(len(m["content"]) > 4000 for m in tools[CUT_STEP:])
    assert len(history[2]["content"][0]["content"][1]["text"]) == 4000
    # the cut line moves in steps of CUT_STEP rounds: the rounds in between send the same tool results (cached prefix),
    # and the newest two rounds are never cut
    for n in range(2, 3 * CUT_STEP):
        now = [m for m in lean(messages("system", rounds(n)), old_result_chars=1500) if m["role"] == "tool"]
        after = [m for m in lean(messages("system", rounds(n + 1)), old_result_chars=1500) if m["role"] == "tool"]
        assert all(len(m["content"]) > 4000 for m in now[-2:])
        moved = [a["content"] != b["content"] for a, b in zip(now, after)]
        assert not any(moved) or (n - 1) % CUT_STEP == 0, (n, moved)


