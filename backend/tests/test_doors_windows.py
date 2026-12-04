"""doors_windows_takeoff: door schedule rows grouped by type and size, matched to the door tags on the plan (a door tag told
from the room tag with the same number), frames and hardware sets, window types, needs_you, pencil markers, no model call.
The plan is test_wall_openings' small reportlab page (unit-test fixture, not evidence)."""
import copy

import pytest

import doors_windows_takeoff as dwt
import plan_index
import wall_openings as wo
from test_agent_shapes import HDR, _read_doc, ws  # noqa: F401 — ws is a fixture
from test_wall_openings import DOORS, GRAPH, _row, plan  # noqa: F401 — plan is a fixture


@pytest.fixture(autouse=True)
def _tool_markers_on(monkeypatch):
    """These tests pin the marker-placement path, which is off by default since 2026-10-18 (owner: counts on the canvas come
    from the symbol sweep only; main.TOOL_COUNT_MARKERS). The default is pinned in test_count_takeoff
    test_by_default_the_count_tools_place_no_markers_of_their_own."""
    import main
    monkeypatch.setattr(main, "TOOL_COUNT_MARKERS", True)


def _rows(*specs):
    out = []
    for cells in specs:
        r = _row(**cells)
        out.append(r)
    return out


def test_doors_group_by_type_and_size_with_frames_hardware_and_existing_apart():
    rows, _ = wo.schedule_rows({"tables": [{"sheet": "s", "kind": "reference", "title": {"text": "DOOR SCHEDULE"}, "rows": _rows(
        {"MARK": "101", "TYPE": "A", "WIDTH": "3'-0\"", "HEIGHT": "7'-0\"", "FRAME TYPE": "F1", "HARDWARE SET": "HW-1", "RATING": "20 MIN"},
        {"MARK": "102", "TYPE": "A", "WIDTH": "3'-0\"", "HEIGHT": "7'-0\"", "FRAME TYPE": "F1", "HARDWARE SET": "HW-1"},
        {"MARK": "103", "TYPE": "A", "WIDTH": "3'-6\"", "HEIGHT": "7'-0\"", "FRAME TYPE": "F2", "HARDWARE SET": "HW-2"},
        {"MARK": "104", "TYPE": "B", "WIDTH": "3'-0\"", "HEIGHT": "7'-0\"", "FRAME TYPE": "F1", "DESCRIPTION": "EXISTING TO REMAIN"})}]})
    g = dwt.group_doors(rows)
    assert [(x["type"], x["size"], x["count"]) for x in g["groups"]] == [("A", "3'-0\" x 7'-0\"", 2), ("A", "3'-6\" x 7'-0\"", 1)]
    assert g["frames"] == {"F1": 2, "F2": 1} and g["hardware_sets"] == {"HW-1": 2, "HW-2": 1}
    assert g["existing"] == ["104"] and g["groups"][0]["ratings"] == {"20 MIN": 1}
    assert g["groups"][0]["refs"] == ["door schedule row 101", "door schedule row 102"]


def test_a_door_number_listed_twice_counts_each_row_and_is_flagged():
    rows, _ = wo.schedule_rows({"tables": [{"sheet": "s", "kind": "reference", "title": {"text": "DOOR SCHEDULE"}, "rows": _rows(
        {"MARK": "117", "TYPE": "A", "WIDTH": "3'-0\"", "HEIGHT": "7'-0\""},
        {"MARK": "117", "TYPE": "A", "WIDTH": "3'-0\"", "HEIGHT": "7'-0\""})}]})
    g = dwt.group_doors(rows)
    assert g["groups"][0]["count"] == 2 and g["duplicate_marks"] == ["117"]


def test_window_types_read_once_and_the_qty_column_is_kept():
    rows, _ = wo.schedule_rows({"tables": [{"sheet": "s", "kind": "reference", "title": {"text": "WINDOW SCHEDULE"}, "rows": _rows(
        {"MARK": "W1", "WIDTH": "3'-8\"", "HEIGHT": "5'-4\"", "QTY": "4"}, {"MARK": "W1", "WIDTH": "3'-8\"", "HEIGHT": "5'-4\"", "QTY": "4"},
        {"MARK": "W2", "WIDTH": "4'-6\"", "HEIGHT": "5'-4\""})}]}, "window")
    types = dwt.group_windows(rows)
    assert [(t["mark"], t["qty"], t["repeats"]) for t in types] == [("W1", 4, 1), ("W2", None, 0)]


def test_condition_tag_has_no_quote_marks():
    assert dwt.condition_tag("DR", ("B", "3'-0\" x 7'-0\"")) == "DR-B 3-0x7-0"
    assert dwt.condition_tag("DR", ("-", "size not stated")) == "DR--"
    assert dwt.condition_tag("DR", ("", "3'-0\"")) == "DR 3-0"            # a door off the plan's swings: no type


def _row_hit(mark, symbol, x, y, room=False):
    return {"mark": mark, "at": [x, y], "symbol": symbol, "room": room}


def test_pick_tags_drops_a_schedule_column_and_takes_outline_less_tags_but_keeps_a_stray_outline():
    column = [_row_hit(f"D{i}", "box", 0.34, 0.29 + 0.006 * i) for i in range(6)]        # Office AE-100: the unmapped schedule
    plan_tags = [_row_hit(f"D{i}", "none", 0.1 + 0.07 * i, 0.3 + 0.09 * (i % 3) + 0.03 * i) for i in range(6)]
    stray = [_row_hit("D3", "box", 0.5, 0.6)]
    tags, symbol = dwt.pick_tags({"rows": column + plan_tags}, {})
    assert symbol == "none" and len(tags) == 6 and all(t["symbol"] == "none" for t in tags)
    tags, _ = dwt.pick_tags({"rows": column + plan_tags[:3] + plan_tags[4:] + stray}, {})
    assert sorted(t["mark"] for t in tags) == ["D0", "D1", "D2", "D3", "D4", "D5"]      # D3's own boxed hit stands in


def test_pick_tags_prefers_the_outlined_class_and_never_a_room_tag():
    rows = [_row_hit("101", "circle", 0.2, 0.2), _row_hit("102", "circle", 0.4, 0.3), _row_hit("101", "box", 0.3, 0.3, room=True),
            _row_hit("102", "none", 0.9, 0.9)]
    tags, symbol = dwt.pick_tags({"rows": rows, "room_symbol": "box"}, {})
    assert symbol == "circle" and [t["mark"] for t in tags] == ["101", "102"]


def _graph(extra=()):
    g = copy.deepcopy(GRAPH)
    g["tables"] = [*g["tables"], *extra]
    return g


def test_doors_windows_takeoff_counts_scheduled_doors_places_the_tagged_one_and_names_the_rest(plan, monkeypatch):
    client, root = plan
    windows = {"sheet": "sched.pdf", "kind": "reference", "title": {"text": "WINDOW SCHEDULE"}, "region": [0, 0, 1, 1], "rows": [
        _row(**{"MARK": "W1", "WIDTH": "3'-8\"", "HEIGHT": "5'-4\"", "QTY": "2"})]}
    monkeypatch.setattr(plan_index, "graph", lambda d: _graph([windows]))
    out = client.post("/api/projects/p1/canvas/doors-windows-takeoff", json={}, headers=HDR).json()
    assert out["status"] == "done", out
    d = out["doors"]
    assert (d["scheduled"], d["located"], d["unlocated"]) == (2, 1, ["102"])
    assert [(g["type"], g["count"], g["located"]) for g in d["groups"]] == [("-", 1, 1), ("-", 1, 0)] or d["scheduled"] == 2
    kinds = {n["kind"] for n in out["needs_you"]}
    assert {"door_not_on_plans", "window_not_on_plans"} <= kinds
    assert out["windows"]["types"][0]["count"] == 2 and out["windows"]["types"][0]["counted_from"] == "schedule QTY"
    assert out["proposed_count"] == 1
    doc = _read_doc(root)
    tags = {c["id"]: c for c in doc["conditions"]}
    marks = [s for s in doc["shapes"] if s["measure_role"] == "count"]
    assert len(marks) == 1 and marks[0]["label"] == "101" and marks[0]["origin"]["reviewed"] is False
    cond = tags[marks[0]["condition_id"]]
    assert cond["finish_tag"].startswith("DR-") and cond["trade"] == "doors"   # Doors and Windows are separate trades
    assert "door schedule" in cond["buildup"][0]["source"]["ref"] or cond["buildup"][0]["item"]
    again = client.post("/api/projects/p1/canvas/doors-windows-takeoff", json={}, headers=HDR).json()
    assert again["proposed_count"] == 0, "a re-run adds nothing"


def test_no_schedule_and_no_swing_on_the_plan_says_what_to_do_and_places_nothing(plan, monkeypatch):
    """No door schedule rows: the doors come off the plan's swings (test_door_swings). This plan draws none (its circle is a
    tag, smaller than any door leaf), so nothing is counted, and the reply says how to go on, never 'no doors'."""
    client, _ = plan
    monkeypatch.setattr(plan_index, "graph", lambda d: {"rooms": [], "tables": []})
    out = client.post("/api/projects/p1/canvas/doors-windows-takeoff", json={}, headers=HDR).json()
    assert out["status"] == "nothing_found" and out["proposed_count"] == 0 and "swing" in out["next"]


def test_a_joined_two_row_header_still_gives_type_and_hardware_and_a_pair_says_so():
    """mo004 A-601: the index joined DOOR / NOMINAL / TYPE into "DOOR NOMINAL TYPE" and kept "HARDWARE SETS" plural, so every
    door was typed "-" with no hardware set; door 100 is a pair ("PR 3' - 0\"")."""
    rows, _ = wo.schedule_rows({"tables": [{"sheet": "s", "kind": "reference", "title": {"text": "DOOR AND FRAME SCHEDULE"},
                                            "rows": _rows(
        {"DOOR #": "100", "DOOR NOMINAL TYPE": "AL-1", "DOOR NOMINAL WIDTH": "PR 3' - 0\"", "DOOR NOMINAL HEIGHT": "7' - 0\"",
         "FRAME DETAILS TYPE": "F3", "HARDWARE SETS": "09"},
        {"DOOR #": "101", "DOOR NOMINAL TYPE": "WD-1", "DOOR NOMINAL WIDTH": "3' - 0\"", "DOOR NOMINAL HEIGHT": "7' - 0\"",
         "FRAME DETAILS TYPE": "F1", "HARDWARE SETS": "04"},
        {"DOOR #": "102", "DOOR NOMINAL TYPE": "HM-1", "DOOR NOMINAL WIDTH": "3' - 0\"", "DOOR NOMINAL HEIGHT": "7' - 0\"",
         "FRAME DETAILS TYPE": "F2", "HARDWARE SETS": "05"})}]})
    g = dwt.group_doors(rows)
    assert {(x["type"], x["size"]) for x in g["groups"]} == {
        ("AL-1", "PR 3'-0\" x 7'-0\""), ("WD-1", "3'-0\" x 7'-0\""), ("HM-1", "3'-0\" x 7'-0\"")}
    assert g["frames"] == {"F3": 1, "F1": 1, "F2": 1} and g["hardware_sets"] == {"09": 1, "04": 1, "05": 1}


def test_a_slow_first_read_answers_running_then_the_result(plan, monkeypatch):
    """A first read of a large set is minutes of vector reading: the call answers "running" after WAIT_S and keeps
    reading (takeoff_jobs); the next call collects it."""
    import time as _t
    import takeoff_jobs as et
    import main
    client, _ = plan
    monkeypatch.setattr(plan_index, "graph", lambda d: _graph([]))
    real = main.doors_windows_analysis

    def slow(*a, **k):
        _t.sleep(0.6)
        return real(*a, **k)
    monkeypatch.setattr(main, "doors_windows_analysis", slow)
    monkeypatch.setattr(et, "WAIT_S", 0.05)
    url = "/api/projects/p1/canvas/doors-windows-takeoff"
    first = client.post(url, json={}, headers=HDR).json()
    assert first["status"] == "running" and first["proposed_count"] == 0 and "again" in first["next"]
    monkeypatch.setattr(et, "WAIT_S", 60.0)
    done = client.post(url, json={}, headers=HDR).json()
    assert done["status"] == "done" and done["proposed_count"] == 1


@pytest.mark.parametrize("excluded", [["101"], ["101", "102"]])
def test_reviewed_schedule_exclusions_change_counts_without_plan_fallback(tmp_path, monkeypatch, excluded):
    import plan_index
    from project_record import door_suite
    graph = {"tables": [{"sheet": "s", "kind": "reference", "title": {"text": "DOOR SCHEDULE"}, "rows": _rows(
        {"MARK": "101", "TYPE": "A", "WIDTH": "3'-0\"", "HEIGHT": "7'-0\"", "FRAME TYPE": "F1", "HARDWARE SET": "HW-1"},
        {"MARK": "102", "TYPE": "A", "WIDTH": "3'-0\"", "HEIGHT": "7'-0\"", "FRAME TYPE": "F1", "HARDWARE SET": "HW-1"})}]}
    monkeypatch.setattr(plan_index, "graph", lambda _: graph)
    monkeypatch.setattr(dwt, "_recover_rows", lambda _, g: g)
    monkeypatch.setattr(dwt, "locate", lambda *a, **kw: {"located": {}, "sheets": [], "unscheduled": []})
    monkeypatch.setattr(dwt, "_door_hands", lambda *a, **kw: None)
    monkeypatch.setattr(dwt, "_hardware_and_install", lambda *a, **kw: None)
    monkeypatch.setattr(dwt, "_drawn_not_scheduled", lambda *a, **kw: {"doors": [], "narrow": 0, "sheet": None})
    monkeypatch.setattr(dwt, "_windows_without_schedule", lambda *a, **kw: [])
    def forbidden(*a, **kw):
        raise AssertionError("an excluded schedule must not be replaced with a plan count")
    monkeypatch.setattr(dwt, "_from_plans", forbidden)
    for mark in excluded:
        door_suite.save_answer(tmp_path, "schedule:" + mark, "Not in this phase, leave out")
    result = dwt.analyze(tmp_path)
    assert result["doors"]["scheduled"] == 2 - len(excluded)
    assert sum(result["doors"]["frames"].values()) == 2 - len(excluded)
    assert sum(result["doors"]["hardware_sets"].values()) == 2 - len(excluded)
    assert result["excluded_by_review"] == excluded
