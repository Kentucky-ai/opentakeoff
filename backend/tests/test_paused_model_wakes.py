"""A hosted model paused or stopped after a card is added and a stack chosen: the app wakes it itself and waits, instead of
failing every Assistant turn until the person opens the platform's Playground (field report 2026-12-05)."""
from types import SimpleNamespace

import pytest

from agent_runtime import cerebras_provider, openai_compatible_provider as ocp
from agent_runtime.cerebras_provider import ProviderFailure


def _paused(msg="This model's server is paused or stopped.", status=402):
    f = ProviderFailure("Kentucky AI request failed", status)
    f.detail = {"code": "", "message": msg}
    return f


def test_asleep_words_are_read_and_limits_are_not():
    assert ocp.model_asleep(_paused())
    assert ocp.model_asleep(_paused("Model is starting up", 503))
    assert not ocp.model_asleep(_paused("You reached your monthly spending limit."))
    assert not ocp.model_asleep(_paused("Add a card first."))
    assert not ocp.model_asleep(ProviderFailure("boom", 400))


def test_stream_wakes_the_model_and_retries(monkeypatch):
    import kentucky_ai
    woke, tries = [], []
    monkeypatch.setattr(kentucky_ai, "warm_model", lambda slug: woke.append(slug) or True)
    monkeypatch.setattr(ocp.CompatibleStream, "COLD_WAITS", (0.0, 0.0, 0.0))

    def enter(self):
        tries.append(1)
        if len(tries) < 3:
            raise _paused()
        return self
    monkeypatch.setattr(cerebras_provider.CerebrasStream, "__enter__", enter)
    client = SimpleNamespace(provider="kentucky", model="nemotron-3-5-super-vl")
    stream = ocp.CompatibleStream(client, {"model": "nemotron-3-5-super-vl"})
    assert stream.__enter__() is stream
    assert len(tries) == 3 and woke and set(woke) == {"nemotron-3-5-super-vl"}


def test_still_asleep_after_waiting_says_so(monkeypatch):
    import kentucky_ai
    monkeypatch.setattr(kentucky_ai, "warm_model", lambda slug: True)
    monkeypatch.setattr(ocp.CompatibleStream, "COLD_WAITS", (0.0,))
    monkeypatch.setattr(cerebras_provider.CerebrasStream, "__enter__", lambda self: (_ for _ in ()).throw(_paused()))
    stream = ocp.CompatibleStream(SimpleNamespace(provider="kentucky", model="m"), {"model": "m"})
    with pytest.raises(ProviderFailure) as got:
        stream.__enter__()
    import chat_runtime
    code, message = chat_runtime.classify_error(got.value)
    assert code == "model_starting" and message.startswith("Starting your model, about a minute")
    assert "paused" not in message and "stopped" not in message and "Playground" not in message


def test_platform_402_paused_is_not_relayed_raw():
    """The words the person saw ("Kentucky AI did not run this: ... paused or stopped") came from relaying the platform's
    402 message as is; a paused/stopped model now reads as starting."""
    import chat_runtime
    code, message = chat_runtime.classify_error(_paused("The model's server was paused or stopped."))
    assert code == "model_starting" and "did not run this" not in message
    code, message = chat_runtime.classify_error(_paused("You reached your monthly spending limit."))
    assert code == "plan_limit" and "did not run this" in message
