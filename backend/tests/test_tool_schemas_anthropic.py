"""Anthropic rejects the WHOLE request when any tool's input_schema has oneOf/anyOf/allOf at the
top level, so one such tool silently breaks every assistant turn. Guard every tool we send."""
import agent_tools


def test_no_tool_schema_has_a_top_level_combinator():
    for project_id in (None, "p"):
        bad = [t["name"] for t in agent_tools.schemas(project_open=True, project_id=project_id)
               if {"oneOf", "anyOf", "allOf"} & set(t.get("input_schema", {}))]
        assert not bad, f"top-level oneOf/anyOf/allOf in: {bad}"


def test_every_tool_schema_is_an_object():
    for t in agent_tools.schemas(project_open=True, project_id=None):
        assert t["input_schema"].get("type") == "object", t["name"]


def test_service_tools_offered_when_configured_have_no_top_level_combinator(monkeypatch):
    """A hosted workspace (floor model configured) sends floor_model_status in the first round; a top-level anyOf there
    returned 400 on every takeoff turn (live walkthrough 2026-10-17)."""
    import floor_model
    monkeypatch.setattr(floor_model, "configured", lambda: True)
    names = {t["name"] for t in agent_tools.schemas(project_open=True, project_id=None)}
    assert "floor_model_status" in names
    bad = [t["name"] for t in agent_tools.schemas(project_open=True, project_id=None)
           if {"oneOf", "anyOf", "allOf"} & set(t.get("input_schema", {}))]
    assert not bad, f"top-level oneOf/anyOf/allOf in: {bad}"


def test_floor_model_status_still_requires_job_or_sheet():
    import pytest
    spec = agent_tools.BY_NAME["floor_model_status"]
    with pytest.raises(agent_tools.ToolError, match="job_id is required"):
        agent_tools._build(spec, "p", {})
    with pytest.raises(agent_tools.ToolError, match="not both"):
        agent_tools._build(spec, "p", {"job_id": "j", "sheet_id": "a.pdf#1"})
    assert agent_tools._build(spec, "p", {"sheet_id": "a.pdf#1"})[1] == {"sheet_id": "a.pdf#1"}


def _untyped_arrays(node, path="", out=None):
    """Arrays the Anthropic API refuses (a tuple ``items`` list, ``additionalItems``, or items naming no type): one such
    tool is dropped by the client, as set_scale and measure_* were (review 2026-12-03)."""
    out = [] if out is None else out
    if isinstance(node, list):
        for i, v in enumerate(node):
            _untyped_arrays(v, f"{path}[{i}]", out)
    elif isinstance(node, dict):
        if node.get("type") == "array" or "items" in node:
            it = node.get("items")
            if not isinstance(it, dict) or not any(k in it for k in ("type", "anyOf", "oneOf", "$ref", "enum")):
                out.append(f"{path or '(root)'}.items")
        if "additionalItems" in node:
            out.append(f"{path}.additionalItems")
        for k, v in node.items():
            _untyped_arrays(v, f"{path}.{k}", out)
    return out


def test_every_array_in_every_tool_schema_names_its_item_type():
    for project_id in (None, "p"):
        bad = [f"{t['name']}{p}" for t in agent_tools.schemas(project_open=True, project_id=project_id)
               for p in _untyped_arrays(t.get("input_schema") or {})]
        assert not bad, f"arrays the Anthropic API refuses: {bad}"
