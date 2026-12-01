"""Every task starts on Haiku 5.5; a tool-forced call Haiku cannot answer steps up to
Sonnet 5.5 once. Nothing else steps up, and Sonnet never retries itself."""
from types import SimpleNamespace

import claude
import llm


def _resp(tool=False, stop="end_turn"):
    content = [SimpleNamespace(type="tool_use", name="submit", input={"ok": 1})] if tool else []
    return SimpleNamespace(content=content, stop_reason=stop, usage=None)


def _client(answers, seen):
    def create(**kw):
        seen.append(kw["model"])
        return answers[kw["model"]]
    return SimpleNamespace(messages=SimpleNamespace(create=create))


def _complete(monkeypatch, answers, tool_choice={"type": "tool", "name": "submit"}):
    seen = []
    monkeypatch.setattr(claude, "get_client", lambda: _client(answers, seen))
    monkeypatch.setattr(claude, "hosted_enabled", lambda: False)
    monkeypatch.setattr(llm, "_ROUTES", {llm.Task.REASON: ("anthropic", claude.MODEL_LIGHT)})
    resp = llm.complete(llm.Task.REASON, system="s", messages=[{"role": "user", "content": "q"}],
                        tools=[{"name": "submit"}], tool_choice=tool_choice)
    return resp, seen


def test_defaults_start_on_haiku_and_step_up_to_sonnet():
    assert claude.MODEL_ASSISTANT == claude.MODEL_REASON == claude.MODEL_LIGHT == "claude-haiku-5-5"
    assert claude.step_up("claude-haiku-5-5") == "claude-sonnet-5-5"
    assert claude.step_up("claude-sonnet-5-5") is None


def test_haiku_answer_is_used_without_sonnet(monkeypatch):
    resp, seen = _complete(monkeypatch, {"claude-haiku-5-5": _resp(tool=True)})
    assert seen == ["claude-haiku-5-5"] and resp.content[0].input == {"ok": 1}


def test_no_tool_call_steps_up_once(monkeypatch):
    resp, seen = _complete(monkeypatch, {"claude-haiku-5-5": _resp(), "claude-sonnet-5-5": _resp(tool=True)})
    assert seen == ["claude-haiku-5-5", "claude-sonnet-5-5"] and resp.content


def test_cut_off_tool_call_steps_up(monkeypatch):
    _, seen = _complete(monkeypatch, {"claude-haiku-5-5": _resp(tool=True, stop="max_tokens"),
                                      "claude-sonnet-5-5": _resp(tool=True)})
    assert seen == ["claude-haiku-5-5", "claude-sonnet-5-5"]


def test_sonnet_failing_does_not_retry_again(monkeypatch):
    resp, seen = _complete(monkeypatch, {"claude-haiku-5-5": _resp(), "claude-sonnet-5-5": _resp()})
    assert seen == ["claude-haiku-5-5", "claude-sonnet-5-5"] and not resp.content


def test_free_text_calls_never_step_up(monkeypatch):
    _, seen = _complete(monkeypatch, {"claude-haiku-5-5": _resp()}, tool_choice=None)
    assert seen == ["claude-haiku-5-5"]


def test_document_read_batch_steps_up_when_haiku_returns_nothing(monkeypatch):
    from modules.estimator_guide import pipeline
    import document_reading
    from specifications import extraction
    seen = []
    answers = {"claude-haiku-5-5": _resp(),
               "claude-sonnet-5-5": SimpleNamespace(stop_reason="tool_use", usage=None, content=[
                   SimpleNamespace(type="tool_use", name="submit_extraction", input={"rooms": []})])}
    monkeypatch.setattr(claude, "get_client", lambda: _client(answers, seen))
    monkeypatch.setattr(extraction, "before_model_call", lambda pid: None)
    monkeypatch.setattr(document_reading, "check_prompt", lambda *a, **k: None)
    monkeypatch.setattr(claude, "create_message", lambda client, **kw: client.messages.create(**kw))
    out = pipeline._call_extraction_claude([], "read", model="claude-haiku-5-5")
    assert out == {"rooms": []} and seen == ["claude-haiku-5-5", "claude-sonnet-5-5"]
