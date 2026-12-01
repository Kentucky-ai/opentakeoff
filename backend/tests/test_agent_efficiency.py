"""The assistant answers ordinary questions in one step (owner 2026-10-25: "whats the area of these floors should call the
floor model in one step, not do 30 fucking things").

Pins the routing that sends common asks to their one-call server tools before the first model round, the context that
answers without a tool call, and the doctrine that no longer tells the model to verify, re-read and keep working.
"""
import pytest

import agent_tools
from agent_runtime import suite_scope


@pytest.fixture
def floor_ready(monkeypatch):
    monkeypatch.setattr(agent_tools, "_service_ready", lambda spec: True)


def test_every_suite_profile_has_a_bounded_list_with_its_one_call_tool():
    one_call = {"flooring": "floor_takeoff", "electrical": "symbol_sweep", "plumbing": "trade_takeoff",
                "mechanical": "trade_takeoff", "doors_windows": "doors_windows_takeoff", "drywall": "framing_takeoff",
                "wall_finishes": "wall_finish_takeoff", "ceilings": "ceiling_takeoff"}
    for profile, tool in one_call.items():
        names = suite_scope.tool_names(profile, "")
        assert tool in names and len(names) <= 60, profile
    assert set(one_call.values()) <= suite_scope.tool_names("general", "")


def test_a_found_row_says_its_own_sheet_was_read_completely():
    import main
    failed = [{"sheet": "set.pdf#9", "reason": "unread_grid_region"}] * 3
    hit = {"coverage": {"complete": False, "failed": list(failed), "not_searched": []},
           "matches": [{"sheet": "set.pdf#27", "row": {"key": "105"}}]}
    cov = main._matched_sheets_coverage(hit)["coverage"]
    assert cov["complete"] is False and cov["matched_sheets_complete"] is True and cov["unresolved_elsewhere"] == 3
    here = {"coverage": {"complete": False, "failed": [{"sheet": "set.pdf#27", "reason": "unread_grid_region"}],
                         "not_searched": []}, "matches": [{"sheet": "set.pdf#27"}]}
    assert "matched_sheets_complete" not in main._matched_sheets_coverage(here)["coverage"]
    assert "matched_sheets_complete" not in main._matched_sheets_coverage(
        {"coverage": {"complete": False, "failed": failed, "not_searched": []}, "matches": []})["coverage"]
    summary = agent_tools.summarize("query_table", {}, {"json": hit})
    assert "their sheets read completely" in summary


def test_one_quote_call_verifies_a_whole_answers_quotations(monkeypatch):
    import agent_tools
    sha, gen = "a" * 64, "generation-" + "b" * 64
    cid = lambda n: "clause-" + str(n) * 64
    seen = []

    def run(project_id, name, args, base_url, token, attachments=None, revisions=None):
        seen.append(args)
        assert "more" not in args and "budget" not in args
        if args["clause_id"] == cid(3):
            return {"is_error": True, "json": {"detail": {"code": "spec_quote_mismatch"}}}
        return {"is_error": False, "json": {"source_sha256": sha, "generation_id": gen, "source_coverage": {"pages": 40},
                                        "verified_quote": {"clause_id": args["clause_id"], "quote": args["quote"]},
                                        "context_clauses": [{"clause_id": cid(9), "text": "PART 2 PRODUCTS"}]}}
    monkeypatch.setattr(agent_tools, "_run_tool", run)
    res = agent_tools.run_tool("p", "quote_spec_clause", {
        "source_sha256": sha, "generation_id": gen, "clause_id": cid(1), "quote": "A. one", "budget": 2000,
        "more": [{"clause_id": cid(2), "quote": "B. two"}, {"clause_id": cid(3), "quote": "C. wrong"}]}, "http://x")
    more = res["json"]["more_quotes"]
    assert [a["clause_id"] for a in seen] == [cid(1), cid(2), cid(3)]
    assert more[0]["verified_quote"]["quote"] == "B. two" and "source_coverage" not in more[0]
    assert "context_clauses" not in more[0]          # the governing clause was shown with the first quote
    assert more[1]["error"] and more[1]["clause_id"] == cid(3)


def test_a_schedule_room_number_that_differs_from_the_plans_is_flagged():
    """Held-out sets 22-24: M6.01 put JANITOR at 103 and the call center at 109; the plans number them 102 and 111."""
    import room_numbers
    by_name = {"JANITOR": "102", "IDF": "109", "CENTER": "111", "HALLWAY": "101"}
    by_number = {"102": "JANITOR", "109": "IDF", "111": "CENTER", "101": "HALLWAY", "103": ""}
    text = '{"rows": [["FCU-1", "CALL CENTER 109"], ["WH-1", "JANITOR 103"], ["X", "HALLWAY 101"], ["P", "PER IBC SECTION 903"]]}'
    out = room_numbers.mismatches(text, by_name, by_number)
    assert out == ["CALL CENTER 109: the floor plans number this room 111 (109 there is IDF). Name the room by the plans.",
                   "JANITOR 103: the floor plans number this room 102. Name the room by the plans."]


def test_a_two_sided_panel_row_names_both_circuits():
    """Held-out set 24: Panel C row "5" holds ERV-01 (circuit 5) and the lighting inverter (circuit 6); the chat said 5."""
    cells = {"COL1": {"text": "5"}, "COL2": {"text": "ERV-01"}, "COL4": {"text": "20 A"}, "COL7": {"text": "360 VA"},
             "COL18": {"text": "20 A"}, "COL20": {"text": "LTG INV UTILITIES 110"}, "COL22": {"text": "6"}}
    payload = {"matches": [{"headers": ["COL1", "COL2", "COL4", "COL7", "COL18", "COL20", "COL22"],
                            "title": {"text": "NEW PANEL C SCHEDULE"},
                            "row": {"key": "5", "cells": cells}},
                           {"headers": ["MARK", "TYPE", "SIZE", "CFM", "NOTE", "QTY"],
                            "row": {"key": "1", "cells": {"MARK": {"text": "1"}, "TYPE": {"text": "A"}, "SIZE": {"text": "6"},
                                                          "QTY": {"text": "2"}}}}]}
    agent_tools._two_sided_rows(payload)
    assert payload["matches"][0]["row"]["circuits"] == (
        "two circuits on this row. Left side, circuit 5: 5 | ERV-01 | 20 A. Right side, circuit 6: 360 VA | 20 A | "
        "LTG INV UTILITIES 110 | 6. The row key is the left circuit only; each value belongs to its own side")
    assert "circuits" not in payload["matches"][1]["row"]


def test_the_room_number_note_survives_the_table_projection():
    """Held-out set 25: the note was added to the query_table result, then dropped by the cited-table projection."""
    from agent_runtime import result_projection
    payload = {"matches": [{"headers": ["EQUIP", "LOCATION"], "sheet": "s#1", "row": {"key": "WH-1", "cells": {
        "EQUIP": {"text": "WH-1"}, "LOCATION": {"text": "JANITOR 107"}}}}],
        "room_numbers_differ": ["JANITOR 107: the floor plans number this room 102. Name the room by the plans."]}
    assert "the floor plans number this room 102" in result_projection.cited_table_json(payload, 24000)


def test_a_fixture_tagged_only_on_the_enlarged_plan_is_added(monkeypatch):
    """Held-out set 27: three HB-1 on P1.01 were counted; the fourth is tagged only on the enlarged plan P4.01."""
    import main
    monkeypatch.setattr(main.plan_index, "graph", lambda d: {})
    monkeypatch.setattr(main, "_sheet_map", lambda pid, src, dst, graph: (lambda p: (p[0] / 2, p[1] / 2)))
    sheets = [{"sheet_id": "p101", "at": {"HB-1": [(0.1, 0.1), (0.3, 0.3), (0.5, 0.2)]}},
              {"sheet_id": "p401", "at": {"HB-1": [(0.2, 0.2), (0.9, 0.9)], "FD-1": [(0.4, 0.4)]}}]
    out = main._other_sheet_extras("p1", sheets, {"HB-1": ["p101"], "FD-1": ["p401"]})
    assert out == {"HB-1": [("p401", 1)]}      # (0.2,0.2) maps onto (0.1,0.1): the same one; (0.9,0.9) -> (0.45,0.45) is not


def test_a_two_sided_row_gives_each_side_its_own_load():
    """Held-out set 34: "what's circuit C-11 feeding" read circuit 12's 1800 VA for circuit 11's 611 VA."""
    def cell(text, x):
        return {"text": text, "bbox": [x, 0.5, x + 0.01, 0.51]}
    cells = {"COL1": cell("11", 0.106), "COL2": cell("INTERIOR LIGHTING", 0.114), "COL4": cell("20 A", 0.202),
             "COL6": cell("1", 0.214), "L": cell("611 VA", 0.256), "R": cell("1800 VA", 0.272), "COL16": cell("1", 0.323),
             "COL18": cell("20 A", 0.331), "COL20": cell("RECEPTACLE - CONFERENCE ROOM", 0.353), "COL22": cell("12", 0.431)}
    payload = {"matches": [{"headers": list(cells), "title": {"text": "NEW PANEL C SCHEDULE"}, "row": {"key": "11", "cells": cells}}]}
    agent_tools._two_sided_rows(payload)
    note = payload["matches"][0]["row"]["circuits"]
    assert "Left side, circuit 11: 11 | INTERIOR LIGHTING | 20 A | 1 | 611 VA." in note
    assert "Right side, circuit 12: 1800 VA | 1 | 20 A | RECEPTACLE - CONFERENCE ROOM | 12." in note


def test_a_schedule_room_number_is_marked_in_place():
    """Held-out set 35: the ERV "in Call Center 109" though the result also said the plans number it 111."""
    import room_numbers
    by_name, by_number = {"CENTER": "111", "IDF": "109"}, {"111": "CENTER", "109": "IDF"}
    out = room_numbers.annotate({"rows": [{"LOCATION": "CALL CENTER 109"}, {"LOCATION": "IDF 109"}]}, by_name, by_number)
    assert out == {"rows": [{"LOCATION": "CALL CENTER 109 [plans: room 111]"}, {"LOCATION": "IDF 109"}]}
    assert room_numbers.annotate(out, by_name, by_number) == out          # marked once




def test_a_tool_gated_by_name_says_which_service_is_missing(monkeypatch):
    """get_estimate_proposals is gated on collaboration storage by name (no "service" key on its spec): the refusal
    used to be an internal KeyError: 'service'. It names the missing service instead (MCP sweep-15)."""
    import pytest
    from collab import config as collab_config
    monkeypatch.setattr(collab_config, "enabled", lambda: False)
    with pytest.raises(agent_tools.ToolError, match="collaboration storage service is not set up"):
        agent_tools.run_tool("p1", "get_estimate_proposals", {}, "http://x", "t")
