"""agent_core.guards: the wrong-sheet refusal for floor takeoffs, moved from the deleted agent_v2 (its tests moved with it).
Fictional sheets only."""
import pytest

from agent_core import guards as sheet_guard

ROWS = [{"sheet_id": "n.pdf#1", "sheet_no": "G000", "title": "COVER SHEET", "page": 1},
        {"sheet_id": "n.pdf#5", "sheet_no": "A101A", "title": "FLOOR PLAN", "page": 5},
        {"sheet_id": "n.pdf#10", "sheet_no": "A161A", "title": "FINISH SCHEDULE AND FINISH", "page": 10}]


@pytest.fixture
def index(monkeypatch):
    import plan_index
    state = {"rows": [dict(r) for r in ROWS], "views": {}}
    monkeypatch.setattr(plan_index, "summary", lambda pid, sheets=True: {"sheets": state["rows"]})
    monkeypatch.setattr(sheet_guard, "_view_titles", lambda pid: state["views"])
    monkeypatch.setattr(sheet_guard, "rooms_on", lambda pid: {})
    return state


def test_a_sheet_is_judged_a_floor_plan_by_the_rooms_on_it_when_its_title_is_cut_short(monkeypatch):
    import plan_index
    rows = [{"sheet_id": "n.pdf", "sheet_no": "G000A", "title": "COVER SHEET", "page": 1},
            {"sheet_id": "n.pdf#7", "sheet_no": "A041A", "title": "CEILING PLAN", "page": 7},
            {"sheet_id": "n.pdf#10", "sheet_no": "A161A", "title": "FINISH SCHEDULE AND FINISH", "page": 10},
            {"sheet_id": "b.pdf#27", "sheet_no": "A631", "title": "FINISH SCHEDULE", "page": 27}]
    monkeypatch.setattr(plan_index, "summary", lambda pid, sheets=True: {"sheets": rows})
    monkeypatch.setattr(sheet_guard, "_view_titles", lambda pid: {})
    monkeypatch.setattr(sheet_guard, "rooms_on", lambda pid: {})
    assert sheet_guard.floor_plan_for("p", "n.pdf")[0] == "n.pdf#10"            # a cut-short FINISH title, not the cover
    assert sheet_guard.wrong_floor_sheet("p", "floor_takeoff", {"sheet_id": "n.pdf#10"}) is None
    assert sheet_guard.wrong_floor_sheet("p", "floor_takeoff", {"sheet_id": "b.pdf#27"})       # a schedule, no plan
    assert sheet_guard.wrong_floor_sheet("p", "floor_takeoff", {"sheet_id": "n.pdf#7"})        # a ceiling plan
    assert sheet_guard.wrong_floor_sheet("p", "wall_finish_takeoff", {"sheet_id": "n.pdf#7"}) is None  # floors only
    monkeypatch.setattr(sheet_guard, "rooms_on", lambda pid: {"b.pdf#27": 3})
    assert sheet_guard.floor_plan_for("p", None)[0] == "b.pdf#27"                 # the rooms already there decide


def test_a_combined_floor_and_ceiling_plan_is_a_floor_plan():
    assert sheet_guard._is_floor_title("FLOOR & CEILING PLAN PLAN")             # College A-101
    assert not sheet_guard._clearly_not_floor("FLOOR & CEILING PLAN PLAN")
    assert sheet_guard._clearly_not_floor("REFLECTED CEILING PLAN")
    assert sheet_guard._clearly_not_floor("Framing Plan") and sheet_guard._clearly_not_floor("DEMOLITION CEILING PLAN")


def test_a_finish_plan_with_a_cut_title_is_picked_over_a_floor_plan(index):
    assert sheet_guard.floor_plan_for("p", None)[0] == "n.pdf#10"
    index["views"] = {"n.pdf#10": ["FINISH PLAN - LEVEL 1"], "n.pdf#5": ["FLOOR PLAN - LEVEL 1"]}
    assert sheet_guard.floor_plan_for("p", None)[0] == "n.pdf#10"
    index["views"] = {"n.pdf#10": ["ENLARGED TOILET PLAN"], "n.pdf#5": ["FLOOR PLAN - LEVEL 1"]}
    assert sheet_guard.floor_plan_for("p", None)[0] == "n.pdf#5"


def test_a_named_floor_or_finish_plan_is_honoured_and_a_redirect_gives_the_real_reason(index):
    assert sheet_guard.floor_plan_for("p", "n.pdf#10") == ("n.pdf#10", "")
    assert sheet_guard.floor_plan_for("p", "n.pdf#5") == ("n.pdf#5", "")
    plan, why = sheet_guard.floor_plan_for("p", "n.pdf#1")
    assert plan == "n.pdf#10"
    assert "G000 (COVER SHEET) is not titled as a floor or finish plan and has no floor shapes on the canvas" in why
    index["rows"].append({"sheet_id": "n.pdf#12", "sheet_no": "A631", "title": "FINISH SCHEDULE", "page": 12})
    assert sheet_guard.wrong_floor_sheet("p", "floor_takeoff", {"sheet_id": "n.pdf#12"})
    index["views"] = {"n.pdf#12": ["FLOOR FINISH PLAN"]}
    assert sheet_guard.wrong_floor_sheet("p", "floor_takeoff", {"sheet_id": "n.pdf#12"}) is None
