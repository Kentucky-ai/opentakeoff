"""Per-wall finish schedules (NORTH/EAST/SOUTH/WEST columns) reach the wall readers, not only the north wall."""


def _graph():
    cell = lambda text: {"text": text, "bbox": [0.1, 0.1, 0.2, 0.2]}
    return {"tables": [{"kind": "room-finish", "sheet": "fictional.pdf#1", "title": {"text": "FINISH SCHEDULE"},
                        "headers": ["NUMBER", "NAME", "FLOORING MATERIAL", "BASE", "NORTH", "EAST", "SOUTH", "WEST", "CEILING"],
                        "rows": [{"key": "201", "cells": {"NUMBER": cell("201"), "NAME": cell("OFFICE"),
                                  "FLOORING MATERIAL": cell("FL-1"), "BASE": cell("RB-1"), "NORTH": cell("P-1"),
                                  "EAST": cell("P-2"), "SOUTH": cell("P-1"), "WEST": cell("WC-1"), "CEILING": cell("AC-1")}},
                                 {"key": "202", "cells": {"NUMBER": cell("202"), "NAME": cell("STORAGE"),
                                  "NORTH": cell("P-1"), "EAST": cell("P-1"), "SOUTH": cell("P-1"), "WEST": cell("P-1")}}]}]}


def test_wall_finish_rows_keep_every_wall_code(monkeypatch):
    import main
    monkeypatch.setattr(main.plan_index, "graph", lambda project_dir: _graph())
    rows = main._room_wall_rows("fixture")
    assert rows["201"]["walls"] == ["P-1", "P-2", "WC-1"]          # each distinct code once, every wall kept
    assert rows["201"]["walls_text"] == "P-1 / P-2 / WC-1" and rows["202"]["walls"] == ["P-1"]


def test_takeoff_read_lists_per_wall_codes():
    import takeoff_read
    rows = takeoff_read.rows_by_room(_graph())
    assert rows["201"]["walls"] == "P-1 / P-2 / WC-1" and rows["201"]["base"] == "RB-1"


def test_a_single_wall_column_still_wins():
    import takeoff_read
    graph = _graph()
    graph["tables"][0]["rows"][0]["cells"]["WALL"] = {"text": "GWB-1", "bbox": [0.1, 0.1, 0.2, 0.2]}
    assert takeoff_read.rows_by_room(graph)["201"]["walls"] == "GWB-1"
