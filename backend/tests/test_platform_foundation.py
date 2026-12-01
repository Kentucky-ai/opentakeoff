"""Integration invariants across the existing reader, agent and hosted stacks."""
import json

import pytest

import claude
import config
import llm


def test_every_ai_task_runs_on_kentucky_ai_and_a_leftover_choice_cannot_change_it(tmp_path, monkeypatch):
    from agent_runtime import provider_settings
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    (tmp_path / "assistant_provider.json").write_text(json.dumps({"provider": "cerebras"}))   # an older version's file
    monkeypatch.setattr(provider_settings, "kentucky_credential", lambda: ("fictional-account-token", "account"))
    assert llm.route(llm.Task.ASSISTANT)[0] == "kentucky"
    assert claude.account_choice() == "kentucky" and claude.is_configured() and llm.assistant_configured()
    assert provider_settings.clear_legacy_ai_keys() == ["provider_choice"]


def test_without_a_kentucky_ai_credential_there_is_no_in_app_ai(tmp_path, monkeypatch):
    """No own-key or local-model path: AI needs the Kentucky AI account or a Marketplace key."""
    from agent_runtime import provider_settings
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(provider_settings, "kentucky_credential", lambda: ("", ""))
    assert llm.assistant_client() is None and not llm.assistant_configured()
    assert claude.get_client() is None and not claude.is_configured()
    assert "MCP server" in claude.no_ai_message()
