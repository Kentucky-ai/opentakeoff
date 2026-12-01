"""The plan-index summary names what each table schedules. The Plan Indexer files a door schedule as kind "reference" with
schedule_type "door" (other_family "DOOR"); the summary counted tables by kind only, so a set with a door schedule read
{"reference": 10, "room-finish": 1, "finish": 1} and the schedule looked missing (doors trade check 2026-11-21, SET04).
Fictional tables."""
import plan_index


def test_the_summary_counts_tables_by_what_they_schedule():
    g = {"available": True, "tables": [
        {"kind": "reference", "schedule_type": "door", "other_family": "DOOR", "title": {"text": "DOOR AND FRAME SCHEDULE"}},
        {"kind": "reference", "schedule_type": "keynotes", "title": {"text": "KEYED NOTES"}},
        {"kind": "reference", "schedule_type": "keynotes", "title": {"text": "PLAN KEYED NOTES"}},
        {"kind": "room-finish", "schedule_type": "room-finish", "title": {"text": "FINISH SCHEDULE"}},
        {"kind": "finish", "title": {"text": "FINISH LEGEND"}}]}
    out = plan_index._graph_summary(g)
    assert out["tables_by_kind"] == {"reference": 3, "room-finish": 1, "finish": 1}       # unchanged
    assert out["schedules_by_type"] == {"door": 1, "keynotes": 2, "room-finish": 1, "finish": 1}


def test_the_door_reader_takes_the_indexers_door_schedule_whatever_its_title():
    import wall_openings
    row = lambda mark: {"cells": {"MARK": {"text": mark}, "WIDTH": {"text": "3'-0\""}, "HEIGHT": {"text": "7'-0\""}}}   # noqa: E731
    indexed = {"tables": [
        {"kind": "reference", "schedule_type": "door", "other_family": "DOOR", "sheet": "set.pdf#10",
         "title": {"text": "OPENINGS"}, "rows": [row("101"), row("102")]},                  # a title no rule knew
        {"kind": "reference", "schedule_type": "keynotes", "sheet": "set.pdf#5", "title": {"text": "KEYED NOTES"},
         "rows": [row("1")]},
        {"kind": "reference", "schedule_type": "door", "sheet": "set.pdf#11", "title": {"text": "DOOR TYPES"},
         "rows": [row("A")]}]}                                                                # elevations, still not doors
    rows, schedules = wall_openings.schedule_rows(indexed, "door")
    assert [s["title"] for s in schedules] == ["OPENINGS"] and [r["mark"] for r in rows] == ["101", "102"]
