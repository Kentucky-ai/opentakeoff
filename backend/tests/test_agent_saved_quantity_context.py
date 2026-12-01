"""Saved inputs and role counts survive the agent's compact context; no live model grading."""
import copy
from types import SimpleNamespace

import agent_tools
import main
from agent_runtime import turn_context


def fixture():
    height = main._framing_height_inputs({"height_ft": 10, "height_source": "Option A: provisional; verify deck height"},
                                        SimpleNamespace(sheet_id="set.pdf#1", height_ft=None))
    return {"sheets": [{"sheet_id": "set.pdf#1"}, {"sheet_id": "set.pdf#2"}],
            "conditions": [{"id": "wall", "trade": "framing", "measure_kind": "linear", **height},
                           {"id": "floor", "trade": "flooring", "measure_kind": "area"}],
            "shapes": [{"id": f"w{i}", "sheet_id": "set.pdf#1", "condition_id": "wall", "measure_role": "linear",
                        "origin": {"reviewed": False}} for i in range(9)] +
                      [{"id": f"f{i}", "sheet_id": "set.pdf#1", "condition_id": "floor", "measure_role": "floor_area",
                        "origin": {"reviewed": False}} for i in range(6)] +
                      [{"id": "other", "sheet_id": "set.pdf#2", "condition_id": "floor", "measure_role": "floor_area",
                        "origin": {"reviewed": True}}]}


def test_mixed_sheet_counts_do_not_become_fifteen_rooms_or_include_other_sheets():
    doc = fixture(); before = copy.deepcopy(doc)
    for args in ({"summary": True}, {"compact_shapes": True, "limit": 2}):
        view = agent_tools._view_annotations(doc, {**args, "sheet_id": "set.pdf#1"})
        assert view["shape_counts"]["total"] == 15
        assert view["shape_counts"]["by_role"] == {"linear": 9, "floor_area": 6}
        assert view["shape_counts"]["by_trade"] == {"framing": 9, "flooring": 6}
    assert doc == before
    wall = agent_tools._view_annotations(doc, {"summary": True, "condition": "wall"})
    assert wall["shape_counts"]["by_role"] == {"linear": 9}
    assert wall["conditions"][0]["params"]["height_ft"] == 10
    assert wall["conditions"][0]["parameter_metadata"]["height_ft"]["state"] == "candidate"


def test_height_basis_and_mixed_roles_reach_each_turn_without_rewriting_saved_state(monkeypatch):
    doc=fixture(); before=copy.deepcopy(doc)
    monkeypatch.setattr(main,"_read_annotations",lambda pid:doc)
    monkeypatch.setattr(turn_context,"_index_sheets",lambda pid:{})
    text=turn_context.takeoff_state("fixture")
    assert '"floor_area": 6, "linear": 9' in text
    assert "height_ft=10; input state=candidate" in text
    assert "Option A: provisional; verify deck height" in text
    assert "Cross-sheet scope is unverified" in text
    assert doc==before


def test_missing_height_is_not_invented_and_tool_input_is_not_human_verification():
    body=SimpleNamespace(sheet_id="set.pdf#1", height_ft=12)
    for h in (None,False,float("nan"),0,61):
        assert main._framing_height_inputs({"height_ft":h},body)=={}
    fields=main._framing_height_inputs({"height_ft":12},body)
    condition=main.AddConditionBody(tag="S1",trade="framing",measure_kind="linear",**fields)
    assert condition.params=={"height_ft":12}
    assert condition.parameter_metadata["height_ft"].origin=="inferred"
    assert condition.parameter_metadata["height_ft"].state=="candidate"
