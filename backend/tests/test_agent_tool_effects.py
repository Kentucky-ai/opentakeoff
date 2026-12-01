"""Effect contracts distinguish reads, proposals and delegated accepted edits."""
import copy
import json

import pytest

import agent_tools
from agent_runtime.tool_effects import Authority, CONTRACTS, Effect, bind_contracts, effects_for


def test_all_registered_tools_have_explicit_complete_contracts():
    assert set(CONTRACTS) == set(agent_tools.BY_NAME)
    for spec in agent_tools.TOOLS:
        contract = CONTRACTS[spec["name"]]
        assert contract.effects and contract.authority and contract.prerequisites and contract.coverage
        json.dumps(contract.as_dict())
        assert spec["effects"] == contract.as_dict()
    json.dumps(agent_tools.TOOLS)


@pytest.mark.parametrize("name", ["detect_rooms", "trace_line", "derive_base", "derive_transitions"])
def test_analysis_does_not_inherit_the_legacy_pencil_label(name):
    assert effects_for(name).effects == {Effect.READ}
    assert not effects_for(name, {"propose": False}).changes_domain
    assert effects_for(name, {"propose": True}).effects == {Effect.READ, Effect.PROPOSE}
    assert effects_for(name, {"propose": True}).changes_domain
    assert "existing_condition" in effects_for(name, {"propose": True}).prerequisites


def test_paid_parse_preview_and_execution_are_distinct():
    assert not effects_for("start_parse").changes_domain
    started = effects_for("start_parse", {"confirmed": True})
    assert {Effect.PAID_WORK, Effect.MUTATE} <= started.effects
    assert "paid_work_authority" in started.prerequisites
    assert Effect.PAID_WORK not in effects_for("start_parse", {"large_set_ok": True}).effects


@pytest.mark.parametrize("value", [1, "true", "false", [], {}])
def test_non_boolean_flags_do_not_resolve_to_authorized_effects(value):
    assert not effects_for("start_parse", {"confirmed": value}).changes_domain
    assert not effects_for("detect_rooms", {"propose": value}).changes_domain


def test_accepted_corrections_are_delegated_mutations_not_pending_proposals():
    correction = effects_for("correct_accepted_shapes")
    assert correction.changes_domain
    assert correction.authority == Authority.MANAGER_DELEGATION
    assert Effect.CORRECT_ACCEPTED in correction.effects and Effect.PROPOSE not in correction.effects
    assert {"annotations_revision", "source_evidence", "protected_seals"} <= set(correction.prerequisites)
    assert agent_tools.BY_NAME["correct_accepted_shapes"]["kind"] == "write"


def test_target_changes_and_destructive_actions_are_not_plain_reads():
    assert effects_for("open_project").effects == {Effect.READ, Effect.CHANGE_TARGET}
    assert not effects_for("open_project").changes_domain
    for name in ("scope_merge", "delete_rfi"):
        assert Effect.DESTRUCTIVE in effects_for(name).effects
        assert effects_for(name).authority == Authority.EXPLICIT_ACTION


def test_decision_carry_is_distinct_from_geometry_proposal():
    assert {Effect.PROPOSE, Effect.MUTATE} <= effects_for("raise_decision").effects
    assert Effect.MUTATE not in effects_for("propose_takeoff").effects


def test_contract_binding_refuses_missing_and_stale_tools():
    with pytest.raises(ValueError, match="missing=.*new_tool"):
        bind_contracts(copy.deepcopy(agent_tools.TOOLS) + [{"name": "new_tool"}])
    with pytest.raises(ValueError, match="stale"):
        bind_contracts([])
    with pytest.raises(KeyError):
        effects_for("not_registered")


def test_resolving_arguments_does_not_mutate_the_shared_contract():
    before = CONTRACTS["start_parse"].as_dict()
    effects_for("start_parse", {"confirmed": True})
    assert CONTRACTS["start_parse"].as_dict() == before
    assert effects_for("start_parse").effects == {Effect.READ}


def test_model_schema_does_not_expose_trusted_metadata_as_arguments():
    for schema in agent_tools.schemas():
        assert set(schema) == {"name", "description", "input_schema"}
        assert "effects" not in schema["input_schema"].get("properties", {})


# POST routes that only compute and report (verified against each route handler); everything else that
# is not a GET must declare a domain change by default, or only through its own propose/confirmed flag.
READ_ONLY_POSTS = {"trace_room", "one_click",  # the open-source flood: a ring back, nothing written
                   "symbol_sweep", "reconcile_rooms", "read_room_finish_schedule",
                   "combine_candidates",  # stores candidate handles, never proposes or changes takeoff shapes
                   "estimate_summary", "preview_estimate_template", "detect_rooms", "trace_line",
                   "derive_base", "derive_transitions", "start_parse", "preview_takeoff_sheets",
                   "plan_finishes",  # reads the plan; apply:true moves pending proposals (conditional effect)
                   "trace_open_area",  # traces and splits from the wall lines; propose:true lands pencil (conditional)
                   "detect_pours",  # reads slab / footing / pad outlines from the vectors; propose:true lands pencil (conditional)
                   # the floor model: a remote analysis job + candidate IDs, no project change
                   "floor_model_start", "floor_model_click", "combine_candidates",
                   "measure_systems",  # the systems tracer: candidate IDs, nothing proposed
                   # Typed inputs in POST bodies; real native-state/preview-table
                   # assertions in test_learning_agent pin their zero-write behavior.
                   "get_workflow_memory", "review_saved_workflow"}


def test_declared_effects_agree_with_the_http_verb_each_tool_actually_sends():
    for spec in agent_tools.TOOLS:
        name, verb = spec["name"], spec["method"]
        contract = effects_for(name)
        if verb in ("PUT", "PATCH", "DELETE") or (verb == "POST" and name not in READ_ONLY_POSTS):
            assert contract.changes_domain or Effect.CHANGE_TARGET in contract.effects, (
                f"{name} sends {verb} but declares only {sorted(e.value for e in contract.effects)}")
        elif verb == "GET" and name not in {"open_project"}:
            assert not contract.changes_domain, f"{name} sends GET but declares a domain change"
    # the read-only POSTs gain a change only through their own flag, never by default
    for name in READ_ONLY_POSTS:
        assert not effects_for(name).changes_domain


@pytest.mark.parametrize("name,args", [
    ("apply_estimate_template", {"template_id": "t"}),
    ("apply_estimate_template", {"template_id": "t", "confirmed": "yes"}),
    ("apply_estimate_template", {"template_id": "t", "confirmed": False}),
])
def test_template_apply_is_not_sent_without_a_literal_confirmation(monkeypatch, name, args):
    sent = []
    monkeypatch.setattr(agent_tools, "_loopback", lambda *a, **kw: sent.append(a[:3]) or pytest.fail("sent"))
    with pytest.raises(agent_tools.ToolError):
        agent_tools.run_tool("p1", name, args, "http://unused", revisions={"p1": 1})
    assert sent == []


def test_paid_parse_sends_only_reads_until_confirmed(monkeypatch):
    import httpx
    sent = []

    def loop(name, method, path, *a, **kw):
        sent.append((method, path))
        return httpx.Response(200, json={"pages": 12, "estimate": "about $2"})

    monkeypatch.setattr(agent_tools, "_loopback", loop)
    for args in ({}, {"confirmed": "true"}, {"confirmed": 1}, {"enable_parser": True}, {"large_set_ok": True}):
        try:
            out = agent_tools.run_tool("p1", "start_parse", {**args, "sheets": ["a.pdf"]}, "http://unused")
        except agent_tools.ToolError:
            continue          # argument validation (AC03) may refuse a non-boolean flag outright
        assert out["json"]["started"] is False and out["json"]["needs_go"] is True
    assert sent and all(method == "GET" for method, _ in sent), sent
    sent.clear()
    out = agent_tools.run_tool("p1", "start_parse", {"confirmed": True, "sheets": ["a.pdf"]}, "http://unused")
    assert out["json"]["started"] is True
    assert ("POST", "/api/projects/p1/parse") in sent


def test_trial_sheet_preview_has_read_only_effects():
    assert effects_for("preview_takeoff_sheets").effects == {Effect.READ}
    assert not effects_for("preview_takeoff_sheets").changes_domain
