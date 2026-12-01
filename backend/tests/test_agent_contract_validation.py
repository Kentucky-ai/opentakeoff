"""Malformed model calls fail before both HTTP dispatch and composite effects."""
import copy
import math
from types import SimpleNamespace

import httpx
import pytest

import agent_tools
from agent_runtime.validation import ContractViolation, validate_arguments, validate_result


@pytest.mark.parametrize("name,args,part", [
    ("get_sheet_image", {"sheet": "plan.pdf"}, "sheet"),
    ("get_sheet_image", {}, "sheet_id"),
    ("get_annotations", {"project_id": "other-project"}, "project_id"),
    ("get_annotations", {"summary": "false"}, "summary"),
    ("create_project", {"name": "Sample", "unexpected": True}, "unexpected"),
    ("detect_rooms", {"sheet_id": "plan.pdf", "max_rooms": 26}, "max_rooms"),
    ("find_text", {"sheet_id": "plan.pdf", "q": ""}, "q"),
    ("get_sheet_image", {"sheet_id": "plan.pdf", "crop": {"x0": 0, "y0": 0, "x1": 1}}, "y1"),
    ("trace_line", {"sheet_id": "plan.pdf", "point": [2, 0]}, "point"),
    ("add_condition", {"tag": "P-1", "trade": "paint", "params": {"height_ft": -1}}, "height_ft"),
    ("get_annotations", [], "type"),
    ("get_annotations", "broken", "type"),
])
def test_invalid_calls_cannot_reach_dispatch(monkeypatch, name, args, part):
    monkeypatch.setattr(agent_tools, "_run_tool", lambda *a, **kw: pytest.fail("dispatched invalid call"))
    monkeypatch.setenv("OPENTAKEOFF_ONE_CLICK", "1")   # detect_rooms is gated off the agent surface; the lab switch validates its schema
    with pytest.raises(agent_tools.ToolError, match=part):
        agent_tools.run_tool("p1", name, args, "http://unused")


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_nonfinite_numbers_are_rejected_even_inside_open_maps(monkeypatch, value):
    monkeypatch.setattr(agent_tools, "_run_tool", lambda *a, **kw: pytest.fail("dispatched invalid call"))
    with pytest.raises(agent_tools.ToolError, match="finite JSON"):
        agent_tools.run_tool("p1", "raise_decision", {"title": "Sample", "options": [{"label": "A"}, {"label": "B"}],
                            "relates_to": {"nested": [value]}}, "http://unused")


def test_intentionally_open_parameter_maps_remain_supported():
    schema = agent_tools.BY_NAME["add_condition"]["input_schema"]
    args = {"tag": "P-1", "trade": "paint", "measure_kind": "linear", "params": {"height_ft": 8}}
    assert validate_arguments(schema, args) == args


def test_count_and_polygon_contracts_follow_actual_shape_semantics(monkeypatch):
    requests = []

    def loop(*args, **kwargs):
        requests.append(kwargs["body"])
        return httpx.Response(200, json={"proposed": 1})

    monkeypatch.setattr(agent_tools, "_loopback", loop)
    count = {"sheet_id": "plan.pdf", "condition_id": "c1", "measure_role": "count", "verts_norm": [[.1, .2]]}
    assert agent_tools.run_tool("p1", "propose_takeoff", {"shapes": [count]}, "http://unused")["json"]["proposed"] == 1
    assert requests == [{"shapes": [count]}]
    for invalid in ({**count, "measure_role": "floor_area"},
                    {**count, "verts_norm": [[.1, .2], [.3, .4]]},
                    {**count, "role": "count"}):
        with pytest.raises(agent_tools.ToolError):
            agent_tools.run_tool("p1", "propose_takeoff", {"shapes": [invalid]}, "http://unused")
    assert len(requests) == 1


def test_conditional_schemas_do_not_reject_valid_polygons():
    args = {"shapes": [{"sheet_id": "plan.pdf", "condition_id": "c1", "label": "Room 1",
                        "verts_norm": [[.1, .1], [.2, .1], [.2, .2]]}]}
    assert validate_arguments(agent_tools.BY_NAME["propose_takeoff"]["input_schema"], args) == args


def test_schema_projection_does_not_mutate_registry():
    before = copy.deepcopy(agent_tools.BY_NAME["add_condition"]["input_schema"])
    schema = next(s for s in agent_tools.schemas() if s["name"] == "add_condition")["input_schema"]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["params"]["additionalProperties"]["type"] == "number"
    assert agent_tools.BY_NAME["add_condition"]["input_schema"] == before


@pytest.mark.parametrize("result", [None, {}, {"json": {}, "image": {"data": "abc"}},
                                    {"json": {}, "project_id": ""}, {"json": {}, "is_error": "false"},
                                    {"json": {"quantity": math.nan}}])
def test_invalid_result_envelopes_are_not_reported_as_success(monkeypatch, result):
    monkeypatch.setattr(agent_tools, "_run_tool", lambda *a, **kw: result)
    with pytest.raises(agent_tools.ToolError, match="execution may have completed"):
        agent_tools.run_tool("p1", "get_annotations", {}, "http://unused")


def test_partial_conflicts_and_images_retain_structured_meaning():
    for result in ({"json": {"remaining": ["sheet-2"], "withheld": 1}},
                   {"json": {"status": 409, "detail": {"error": "stale_model_rev"}}, "is_error": True},
                   {"json": {"rendered": True}, "image": {"media_type": "image/png", "data": "abc"}}):
        validate_result(result)


def test_invalid_input_error_does_not_echo_private_values():
    with pytest.raises(ContractViolation) as caught:
        validate_arguments({"type": "object", "properties": {"flag": {"type": "boolean"}}},
                           {"flag": "private-value-do-not-echo"})
    assert "private-value-do-not-echo" not in str(caught.value)


GOOD_SHAPE = {"sheet_id": "plan.pdf", "condition_id": "c1", "verts_norm": [[.1, .1], [.4, .1], [.4, .3]]}


@pytest.mark.parametrize("name,args,part", [
    ("propose_takeoff", {"shapes": [{**GOOD_SHAPE, "measure_role": "surface_area", "height_ft": 0}]}, "height_ft"),
    ("propose_takeoff", {"shapes": [{**GOOD_SHAPE, "measure_role": "surface_area", "height_ft": -8}]}, "height_ft"),
    ("propose_takeoff", {"shapes": [GOOD_SHAPE] * 201}, "shapes"),
    ("propose_condition_edit", {"condition_id": "c1",
                                "add": [{"item": "Adhesive", "coverage": 0}]}, "coverage"),
    ("propose_condition_edit", {"condition_id": "c1",
                                "add": [{"item": "Adhesive", "coverage": -72}]}, "coverage"),
    ("propose_condition_edit", {"condition_id": "c1",
                                "add": [{"item": "Roll", "seam_factor": -1}]}, "seam_factor"),
])
def test_out_of_range_quantities_fail_before_dispatch(monkeypatch, name, args, part):
    """Dimensions the backend would store as-is (a zero wall height, a negative coverage) and a batch the
    route would refuse whole are stopped here, before any request."""
    monkeypatch.setattr(agent_tools, "_run_tool", lambda *a, **kw: pytest.fail("dispatched invalid call"))
    with pytest.raises(agent_tools.ToolError, match=part):
        agent_tools.run_tool("p1", name, args, "http://unused")


def test_a_full_legal_batch_and_a_positive_height_still_dispatch(monkeypatch):
    sent = []
    monkeypatch.setattr(agent_tools, "_run_tool", lambda *a, **kw: sent.append(a[2]) or {"json": {}})
    agent_tools.run_tool("p1", "propose_takeoff", {"shapes": [GOOD_SHAPE] * 200}, "http://unused")
    agent_tools.run_tool("p1", "propose_takeoff", {"shapes": [{**GOOD_SHAPE, "measure_role": "surface_area",
                                                              "height_ft": 9.5}]}, "http://unused")
    assert len(sent) == 2


def _wrong_values(prop):
    import math as _m
    kinds = {"string": [5, None, [], {}, True], "number": ["1", None, True, [], _m.nan, _m.inf],
             "integer": ["1", 1.5, None, True], "boolean": ["true", 1, None],
             "array": ["x", {}, None, 5], "object": ["x", [], None, 5]}
    out = list(kinds.get(prop.get("type"), []))
    if "enum" in prop:
        out.append("not-in-the-enum")
    return out


def test_every_tool_rejects_a_wrong_typed_or_unknown_argument_before_any_effect(monkeypatch):
    """Sweep the whole registry: for each tool, each declared property given a wrong-typed value, an unknown
    key, and a non-object call must be refused before a handler or loopback request runs."""
    import suites
    monkeypatch.setattr(suites, "is_on", lambda name: True)
    effects = []
    monkeypatch.setattr(agent_tools, "_loopback", lambda *a, **kw: effects.append(a[:3]) or pytest.fail("request sent"))
    for key in list(agent_tools._HANDLERS):
        monkeypatch.setitem(agent_tools._HANDLERS, key, lambda *a, **kw: pytest.fail("handler ran"))
    checked = 0
    for tool in agent_tools.TOOLS:
        schema = tool["input_schema"]
        required = {r: "x" for r in schema.get("required", [])}
        cases = [{**required, "zz_unknown": 1}, [1], "text", 7]
        for prop, spec in schema.get("properties", {}).items():
            cases += [{**required, prop: bad} for bad in _wrong_values(spec)]
        for args in cases:
            with pytest.raises(agent_tools.ToolError):
                agent_tools.run_tool("p1", tool["name"], copy.deepcopy(args), "http://unused", revisions={"p1": 1})
            checked += 1
    assert effects == [] and checked > 400
