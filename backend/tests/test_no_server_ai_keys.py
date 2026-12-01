"""No AI provider keys anywhere in the app (owner decision): every in-app model call runs on Kentucky AI hosted models
through the Kentucky AI account. A provider key in the environment (Anthropic, Gemini, OpenAI, Cerebras) is never read,
even when present; its NAME is reported so it can be removed."""
import importlib

import pytest

import config


KEYS = {"ANTHROPIC_API_KEY": "fake-operator-anthropic-0000", "GEMINI_API_KEY": "AIza-operator-0000",
        "GOOGLE_API_KEY": "AIza-operator-1111", "OPENAI_API_KEY": "fake-operator-openai-0000",
        "CEREBRAS_API_KEY": "fictional-cerebras-operator-key"}


@pytest.fixture
def server_keys(monkeypatch):
    for k, v in KEYS.items():
        monkeypatch.setenv(k, v)
    import gemini
    import gpt
    mods = [importlib.reload(m) for m in (config, gemini, gpt)]
    yield mods
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    for m in (config, gemini, gpt):
        importlib.reload(m)


def test_server_env_keys_are_never_read(server_keys):
    cfg, gemini, gpt = server_keys
    assert cfg.ANTHROPIC_API_KEY == ""
    assert gemini.GEMINI_API_KEY == "" and gemini.is_configured() is False and gemini.get_client() is None
    assert gpt.OPENAI_API_KEY == "" and gpt.is_configured() is False and gpt.get_client() is None


def test_present_names_are_reported_without_values(server_keys):
    cfg = server_keys[0]
    assert sorted(cfg.server_ai_keys_present()) == sorted(KEYS)


def test_claude_runs_only_on_kentucky_ai(server_keys, monkeypatch, tmp_path):
    import claude
    import sealed_store
    from agent_runtime import provider_settings
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setenv("OTP_SECRET_KEY", "test-secret")
    monkeypatch.setattr(provider_settings, "kentucky_credential", lambda: ("", ""))
    assert claude.is_configured() is False and claude.get_client() is None   # env provider keys ignored
    assert not hasattr(sealed_store, "set_key")      # the app stores no key of any kind
    monkeypatch.setattr(provider_settings, "kentucky_credential", lambda: ("fictional-account-token", "account"))
    assert claude.is_configured() is True


def test_the_ai_key_routes_are_gone():
    from fastapi.testclient import TestClient
    import main
    paths = {getattr(r, "path", "") for r in main.app.routes}
    assert not any(p.startswith("/api/settings/ai-key") for p in paths)
    client = TestClient(main.app)
    r = client.put("/api/settings/assistant-provider", json={"provider": "anthropic", "key": "fake-key-0000"})
    assert r.status_code in (403, 409)


def test_the_parse_runs_on_claude_alone(server_keys):
    from modules.estimator_guide import pipeline
    assert pipeline.parse_legs() == ["sonnet"]
