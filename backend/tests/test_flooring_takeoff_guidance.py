"""The floor-takeoff guidance rides the assistant's project context while the project enables a
Flooring package (active or not, 2026-10-18) and the suite is on — never for other trades."""
import store
import suites
from modules.estimator_guide import pipeline
from suites.flooring.takeoff_guidance import FLOOR_TAKEOFF_GUIDANCE

MARK = "# FLOOR TAKEOFF (Flooring package)"


def _package(pid, suite, trade):
    return {"work_packages": [{"id": pid, "label": trade.title(), "trade": trade, "suite_id": suite}],
            "active_work_package_id": pid}


def test_the_guidance_names_only_tools_the_chat_has():
    import agent_tools
    names = {t["name"] for t in agent_tools.TOOLS}
    for tool in ("propose_floor_from_walls", "get_sheet_vectors", "get_sheet_image", "query_table", "find_text",
                 "add_condition", "raise_decision", "derive_base", "derive_transitions", "detect_rooms", "trace_room"):
        assert tool in FLOOR_TAKEOFF_GUIDANCE and tool in names, tool


GENERAL_FLOORING_DRYWALL = {"work_packages": [
    {"id": "general", "label": "General takeoff", "trade": "general"},
    {"id": "flooring", "label": "Flooring", "trade": "flooring", "suite_id": "flooring"},
    {"id": "drywall", "label": "Drywall", "trade": "drywall", "suite_id": "drywall"}], "active_work_package_id": "general"}


