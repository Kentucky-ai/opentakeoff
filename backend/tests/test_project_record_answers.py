"""The project record as the agent's single source (B1): composite answers with sources, not_in_record, conditions
built from record rows, the v2 router answering a mark question with no model call, correct_record as a review card,
the record summary in the project block, a smaller doctrine, every trade's schedule classification and unambiguous
finish-plan stacks. Fictional fixture (tests/test_project_record.py); no customer data."""
import json

import pytest
from fastapi.testclient import TestClient

from tests.test_project_record import project  # noqa: F401 - the fixture


def test_record_tools_lead_every_suite_and_the_lookup_primitives_say_fallback():
    import agent_tools
    from agent_runtime import suite_scope, tool_catalog
    names = [s["name"] for s in agent_tools.schemas(project_open=True)]
    assert names[:8] == ["lookup_mark", "room_facts", "door_facts", "project_status", "get_record", "search_record",
                         "project_review", "correct_record"]
    for profile in ("general", "flooring", "electrical", "doors_windows", "drywall"):
        assert suite_scope.RECORD <= suite_scope.tool_names(profile)
    assert tool_catalog.RECORD_TOOL_NAMES <= tool_catalog.BASE
    for name in ("query_table", "find_schedule", "read_drawing_links", "search_drawings", "read_sheet_text"):
        assert agent_tools.BY_NAME[name]["description"].startswith("FALLBACK"), name


def answers_status(pid, mark):
    from project_record import answers
    return answers.lookup_mark(pid, mark)["status"]


def test_every_trade_has_a_schedule_kind_and_code_family():
    from project_record import classify
    cases = [("FOOTING SCHEDULE", ["MARK", "SIZE", "REINFORCING"], ["F1", "F2"], "structural", "structural"),
             ("PLANT SCHEDULE", ["KEY", "BOTANICAL NAME", "COMMON NAME"], ["QV", "AR"], "landscape", "landscape"),
             ("CASEWORK SCHEDULE", ["MARK", "DESCRIPTION", "COUNTERTOP"], ["C1"], "casework", "casework"),
             ("STORM STRUCTURE AND PIPE SCHEDULE", ["STRUCTURE NO.", "RIM ELEV", "INVERT"], ["MH-1"], "site", "site"),
             ("SCHEDULE", ["STRUCTURE NO.", "RIM", "INVERT OUT"], ["CB-3"], "site", "site"),
             ("FIRE ALARM DEVICE SCHEDULE", ["TYPE", "CANDELA"], ["FA1"], "fire_alarm", "fire_alarm"),
             ("SPRINKLER HEAD SCHEDULE", ["TYPE", "K-FACTOR"], ["SP1"], "fire_sprinkler", "fire_sprinkler"),
             ("DUCTWORK SCHEDULE", ["MARK", "SIZE"], ["D1"], "air_distribution", "hvac_air"),
             ("TOILET PARTITION SCHEDULE", ["MARK", "TYPE"], ["TP-1"], "specialties", "specialties"),
             ("STEEL JOIST SCHEDULE", ["MARK", "DEPTH"], ["J1"], "steel", "steel"),
             ("SECURITY DEVICE SCHEDULE", ["TYPE", "DESCRIPTION"], ["CR1"], "low_voltage", "low_voltage"),
             ("PIPE SCHEDULE", ["SERVICE", "PIPE MATERIAL"], ["P1"], "plumbing_piping", "plumbing_piping")]
    for title, headers, keys, kind, family in cases:
        got = classify.classify_schedule(title, headers, keys)
        assert got == kind, (title, got)
        assert classify.family(keys[0], got, title) == family, title
        assert classify.DEFINES[got] == "code"
    assert classify.classify_schedule("MISC TABLE", ["A", "B"], ["X"]) == "reference_table"      # unknown, still linked
    # the graph's schedule_type answers where the title says nothing; a panel type always wins
    assert classify.classify_schedule("EQUIPMENT SCHEDULE", ["MARK", "CFM"], ["EF-1"], schedule_type="mechanical-equipment") == "mechanical_equipment"
    assert classify.classify_schedule("LIGHTING SCHEDULE", ["CKT"], ["1"], schedule_type="panel") == "panel"
    assert classify.legend_family("FIRE ALARM LEGEND") == "fire_alarm"
    assert classify.legend_family("PLANT LEGEND") == "landscape" and classify.legend_family("FLOOR FINISH LEGEND") == "floor"
    assert set(classify.KIND_FAMILY.values()) <= set(classify.FAMILIES)


