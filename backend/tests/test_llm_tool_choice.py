"""Fable-5 forced-tool-choice downgrade: the API 400s on tool_choice type
"tool"/"any" for claude-fable-5, so llm.complete must translate to auto + an
appended steering turn — without touching other models' requests."""
import llm
import claude


class _FakeMessages:
    def __init__(self, captured):
        self._captured = captured

    def create(self, **kwargs):
        self._captured.update(kwargs)

        class _Resp:
            content = []
            usage = None
        return _Resp()


class _FakeClient:
    def __init__(self, captured):
        self.messages = _FakeMessages(captured)


def _run(monkeypatch, model, tool_choice):
    captured = {}
    monkeypatch.setattr(claude, "get_client", lambda: _FakeClient(captured))
    monkeypatch.setattr(claude, "MODEL_REASON", model)
    monkeypatch.setattr(llm, "_ROUTES", {llm.Task.REASON: ("anthropic", model)})
    llm.complete(llm.Task.REASON, system="s",
                 messages=[{"role": "user", "content": "q"}],
                 tools=[{"name": "submit"}], tool_choice=tool_choice)
    return captured


def test_fable5_forced_tool_downgrades_to_auto(monkeypatch):
    captured = _run(monkeypatch, "claude-fable-5", {"type": "tool", "name": "submit"})
    assert captured["tool_choice"] == {"type": "auto"}
    assert captured["messages"][-1]["role"] == "user"
    assert "submit tool" in captured["messages"][-1]["content"]


def test_fable5_any_downgrades_to_auto(monkeypatch):
    captured = _run(monkeypatch, "claude-fable-5", {"type": "any"})
    assert captured["tool_choice"] == {"type": "auto"}
    assert "calling one of the provided tools" in captured["messages"][-1]["content"]


def test_other_models_keep_forced_tool_choice(monkeypatch):
    captured = _run(monkeypatch, "claude-sonnet-4-6", {"type": "tool", "name": "submit"})
    assert captured["tool_choice"] == {"type": "tool", "name": "submit"}
    assert len(captured["messages"]) == 1


def test_fable5_auto_passes_through_unchanged(monkeypatch):
    captured = _run(monkeypatch, "claude-fable-5", {"type": "auto"})
    assert captured["tool_choice"] == {"type": "auto"}
    assert len(captured["messages"]) == 1


def test_run_risk_routes_through_llm_seam(monkeypatch):
    """risk.py used to call the Anthropic client directly with MODEL_REASON +
    forced tool_choice, bypassing the Fable-5 downgrade — the recurring
    "Generation failed ... not compatible with this model" in production.
    Pin it to llm.complete so the seam's guard always applies."""
    from modules.estimator_guide.engines import risk
    from modules.estimator_guide.model import WorksheetModel

    captured = {}
    monkeypatch.setattr(claude, "get_client", lambda: _FakeClient(captured))
    monkeypatch.setattr(llm, "_ROUTES", {llm.Task.REASON: ("anthropic", "claude-fable-5")})

    model = WorksheetModel(project_id="p1", project_name="T")
    risk.run_risk(model)

    # the call went through llm.complete with the seam's downgrade applied
    assert captured["model"] == "claude-fable-5"
    assert captured["tool_choice"] == {"type": "auto"}
    assert "submit_risk_assessment tool" in captured["messages"][-1]["content"]


def test_current_opus_and_sonnet_downgrade_forced_tool(monkeypatch):
    """Opus 5.5 and Sonnet 5.5 400 on a forced tool_choice too (the models the app runs on)."""
    for model in ("claude-opus-5-5", "claude-sonnet-5-5"):
        captured = _run(monkeypatch, model, {"type": "tool", "name": "submit"})
        assert captured["tool_choice"] == {"type": "auto"}, model
        assert "submit tool" in captured["messages"][-1]["content"]


def test_extraction_call_never_forces_or_disables_thinking_on_sonnet_5_5(monkeypatch):
    """The parse's Claude leg: forced tool_choice and thinking:disabled are both 400s on
    claude-sonnet-5-5, so it steers instead and turns thinking off with between_tools."""
    from modules.estimator_guide import pipeline

    captured = {}

    class _Msgs:
        def create(self, **kw):
            captured.update(kw)

            class _B:
                type = "tool_use"
                name = "submit_extraction"
                input = {"finish_schedule": []}

            class _R:
                content = [_B()]
                usage = None
            return _R()

        def stream(self, **kw):  # the 64k extraction streams (SDK refuses non-streaming that long)
            from contextlib import nullcontext
            from types import SimpleNamespace
            msg = self.create(**{k: v for k, v in kw.items() if k != "stream"})
            return nullcontext(SimpleNamespace(get_final_message=lambda: msg))

    class _C:
        messages = _Msgs()

    monkeypatch.setattr(claude, "get_client", lambda: _C())
    out = pipeline._call_extraction_claude([], "read it", model="claude-sonnet-5-5")
    assert out == {"finish_schedule": []}
    assert captured["tool_choice"] == {"type": "auto"}
    assert captured["extra_body"] == {"thinking": {"type": "between_tools"}}
    assert "submit_extraction tool" in captured["messages"][-1]["content"]


def test_a_read_never_runs_or_shows_the_moisture_risk_step():
    # owner 2026-10-27: "drop this completely ... we never do this" (QA: the read sat on "Analyzing substrate & moisture
    # risk..." for 100 s on a 4-page set)
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "jobs.py").read_text()
    assert "Analyzing substrate" not in src and "run_risk(" not in src and "risks ·" not in src


def test_a_gateway_busy_refusal_waits_and_tries_again(monkeypatch):
    # QA 2026-10-27, BRI 24-page read: "RateLimitError 429 too_many_requests" ended the whole read, twice
    import time
    from types import SimpleNamespace
    import claude
    monkeypatch.setattr(time, "sleep", lambda s: None)

    class Busy(Exception):
        status_code = 429
        body = {"type": "error", "error": {"type": "too_many_requests", "message": "Too many AI requests are running."}}
        response = SimpleNamespace(headers={"retry-after": "5"})

    class OutOfCredits(Busy):
        body = {"type": "error", "error": {"type": "ai_credits_exhausted"}}

    calls = []
    def create(**kw):
        calls.append(kw)
        if len(calls) < 3:
            raise Busy()
        return "ok"
    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    assert claude.create_message(client, max_tokens=100) == "ok" and len(calls) == 3
    def broke(**kw):
        raise OutOfCredits()
    import pytest
    with pytest.raises(OutOfCredits):
        claude.create_message(SimpleNamespace(messages=SimpleNamespace(create=broke)), max_tokens=100)
