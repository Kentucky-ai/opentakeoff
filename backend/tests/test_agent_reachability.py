"""Agent audit 2026-10-19 (mo004, every tool through run_tool): what the agent is offered must work, and an empty
project must answer in words the agent can act on."""
import agent_tools


def test_estimate_proposals_are_offered_only_with_collaboration_storage(monkeypatch):
    from collab import config as collab_config
    monkeypatch.setattr(collab_config, "enabled", lambda: False)
    assert "get_estimate_proposals" not in {t["name"] for t in agent_tools.schemas(project_open=True)}
    monkeypatch.setattr(collab_config, "enabled", lambda: True)
    assert "get_estimate_proposals" in {t["name"] for t in agent_tools.schemas(project_open=True)}
