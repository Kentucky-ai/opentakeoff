"""The fake Kentucky AI platform's scripted model (fake_ka_platform.tools_then_answer), used by the integration journey's
signed-in part: it calls the one app tool the question asks for, then answers with what that tool returned, so the
Assistant's answer in the browser comes from the app's own data. Fictional throughout."""
import json
import urllib.request

import fake_ka_platform as fake

OFFERED = [{"type": "function", "function": {"name": n, "parameters": {"type": "object"}}}
           for n in ("find_tools", "estimate_summary")] + [
    {"type": "function", "function": {"name": n, "parameters": {"type": "object", "required": ["query"]}}}
    for n in ("sheet_facts", "schedule_facts")] + [
    {"type": "function", "function": {"name": "read_room_finish_schedule",      # needs an argument: never called bare
                                      "parameters": {"type": "object", "required": ["sheet_id"]}}}]


def test_it_calls_the_tool_the_question_names_then_reports_its_result():
    first = fake.tools_then_answer({"messages": [{"role": "user", "content": "What does the finish schedule say?"}], "tools": OFFERED})
    [call] = first["tool_calls"]
    assert call["function"]["name"] == "schedule_facts"
    assert json.loads(call["function"]["arguments"]) == {"query": "What does the finish schedule say?"}   # the person's words
    second = fake.tools_then_answer({"messages": [{"role": "user", "content": "What does the finish schedule say?"},
                                                  {"role": "assistant", "content": None, "tool_calls": [call]},
                                                  {"role": "tool", "tool_call_id": call["id"], "content": '{"rows": ["101 OFFICE"]}'}],
                                     "tools": OFFERED})
    assert second == {"content": 'From schedule_facts: {"rows": ["101 OFFICE"]}'}
    assert fake.tools_then_answer({"messages": [{"role": "user", "content": "the estimate total?"}], "tools": OFFERED}
                                  )["tool_calls"][0]["function"]["name"] == "estimate_summary"
    named = fake.tools_then_answer({"messages": [{"role": "user", "content": "the finish schedule on A101.pdf?"}], "tools": OFFERED})
    assert named["tool_calls"][0]["function"]["name"] == "read_room_finish_schedule"   # a sheet named: its sheet_id
    assert json.loads(named["tool_calls"][0]["function"]["arguments"]) == {"sheet_id": "A101.pdf"}
    second_turn = fake.tools_then_answer({"messages": [{"role": "user", "content": "[earlier: the finish schedule was read]"},
                                                       {"role": "user", "content": "And the estimate total?"}], "tools": OFFERED})
    assert second_turn["tool_calls"][0]["function"]["name"] == "estimate_summary"   # the latest question, not the note
    priced = fake.tools_then_answer({"messages": [{"role": "user", "content": "the estimate total?"},
                                                  {"role": "tool", "tool_call_id": "c", "content": json.dumps(
                                                      {"lines": [{"x": "y" * 2000}], "totals": {"bid_total": 8107.48}})}],
                                     "tools": OFFERED})["content"]
    assert priced.startswith("From the tool: Totals: bid_total 8107.48. ")   # the totals survive the clip
    assert "Offered: find_tools" in fake.tools_then_answer({"messages": [{"role": "user", "content": "hello"}], "tools": OFFERED})["content"]


def test_the_platform_streams_a_scripted_tool_call():
    platform, server = fake.serve(0)
    try:
        platform.chat_script = fake.tools_then_answer
        token = platform._issue("pat", "f1")["access_token"]
        body = json.dumps({"model": "claude-sonnet-5-5", "stream": True, "tools": OFFERED,
                           "messages": [{"role": "user", "content": "sheet index please"}]}).encode()
        req = urllib.request.Request(platform.base + "/api/ka/v1/chat/completions", data=body, method="POST",
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10) as r:
            chunks = [json.loads(line[6:]) for line in r.read().decode().splitlines() if line.startswith("data: {")]
        delta = chunks[0]["choices"][0]["delta"]
        assert delta["tool_calls"][0]["function"]["name"] == "sheet_facts" and delta["tool_calls"][0]["index"] == 0
        assert chunks[1]["choices"][0]["finish_reason"] == "tool_calls"
    finally:
        server.shutdown()
