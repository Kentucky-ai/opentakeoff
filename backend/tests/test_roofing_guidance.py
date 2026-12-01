"""Routing regressions, not evidence of a successful live model roof estimate."""
import pytest

import agent_tools
from agent_runtime import suite_scope


def test_roof_package_offers_tracing_and_assembly_tools_without_room_detectors():
    profile = suite_scope.profile_for_package({"trade": "roofing", "suite_id": None})
    assert profile == "roofing"
    names = suite_scope.tool_names(profile, "go ahead")
    assert {"get_sheet_vectors", "propose_floor_from_walls", "trace_line", "propose_condition_edit",
            "read_costbook_records", "read_spec_section"} <= names
    assert not names & {"floor_takeoff", "floor_model_start", "trace_room", "detect_rooms"}
    assert len(names) <= 60


def test_trace_tool_is_available_and_explains_plan_area():
    schema = next(s for s in agent_tools.schemas(project_open=True) if s["name"] == "propose_floor_from_walls")
    assert "PLAN SF" in schema["description"]
    assert "walls and room enclosure are NOT required" in schema["description"]
