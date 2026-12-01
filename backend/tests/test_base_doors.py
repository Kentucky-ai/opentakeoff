"""Base minus doors (coordinator decision 2026-11-21): a base run around a room loses its doors' widths, each cited;
a door is found placed in the room on the sheet, else by the schedule's room column, else placed at the same room on
another sheet; nothing is guessed; a run deducted by hand is kept."""
import base_doors
from project_record.schema import new_entity, new_link

FT = {"A.pdf#2": (100.0, 100.0)}          # 100 ft per page fraction both ways: 0.01 = 1 ft
BASE = {"id": "rb", "finish_tag": "RB1", "flooring_type": "base"}
CPT = {"id": "cp", "finish_tag": "CPT1", "flooring_type": "carpet_tile"}


def loop(sid="r1", x0=0.10, y0=0.10, x1=0.22, y1=0.20, sheet="A.pdf#2", **origin):
    pts = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]                     # 12 x 10 ft room: 44 LF
    return {"id": sid, "sheet_id": sheet, "condition_id": "rb", "measure_role": "linear", "verts_norm": pts,
            **({"origin": {"derived": origin}} if origin else {})}


def room(number="101", label="101 OFFICE", sheet="A.pdf#2", at=(0.15, 0.15)):
    return new_entity("room", number, label, sheet_ids=[sheet], facts={"number": number},
                      sources=[{"sheet_id": sheet, "bbox_norm": [at[0] - 0.005, at[1] - 0.003, at[0] + 0.005, at[1] + 0.003],
                                "via": "drawn_tag", "text": number}])


def door(key, sheet="A.pdf#2", mark="D101", span=((0.14, 0.20), (0.17, 0.20)), kind="single", width_in=36):
    return new_entity("door_placed", key, f"{mark} door", sheet_ids=[sheet],
                      facts={"sheet": sheet, "mark": mark, "kind": kind,
                             "header": {"span_norm": [list(span[0]), list(span[1])], "nominal_width_in": width_in}})


def rec(*ents, links=()):
    return {"entities": {e["id"]: e for e in ents}, "links": {lk["id"]: lk for lk in links}}


ROWS = [{"mark": "D101", "w_ft": 3.0, "cells": {"MARK": "D101", "WIDTH": "3'-0\""}, "ref": "door schedule row D101"},
        {"mark": "D102", "w_ft": 2.75, "cells": {"MARK": "D102", "PANEL WIDTH": "2'-9\"", "DESCRIPTION": "DOUBLE SWING DOOR"},
         "ref": "door schedule row D102"}]


def test_a_door_placed_in_the_room_comes_off_its_base_at_the_schedule_width():
    [r] = base_doors.deductions([loop()], [BASE], rec(room(), door("d1")), ROWS, FT)
    assert r["deducted"] and r["room"] == "101 OFFICE" and r["openings_lf"] == 3.0
    assert r["doors"] == [{"mark": "D101", "width_ft": 3.0, "source": "door schedule row D101", "how": "placed in the room"}]


def test_a_pair_deducts_its_frames_whole_opening():
    [r] = base_doors.deductions([loop()], [BASE], rec(room(), door("d2", mark="D102", kind="pair", width_in=66)), ROWS, FT)
    assert r["openings_lf"] == 5.5       # the drawn frame (66") over two 2'-9" panels


def test_the_schedules_room_column_when_no_door_is_placed_on_the_sheet():
    rows = ROWS + [{"mark": "D103", "w_ft": 3.5, "location": "101", "cells": {"MARK": "D103"}, "ref": "door schedule row D103 (101)"}]
    [r] = base_doors.deductions([loop()], [BASE], rec(room()), rows, FT)
    assert r["openings_lf"] == 3.5 and r["doors"][0]["how"] == "the schedule names the room"


def test_the_same_door_placed_at_the_same_room_on_another_sheet_by_room_number_never_by_position():
    other = door("d9", sheet="A.pdf#1", span=((0.80, 0.80), (0.83, 0.80)))     # elsewhere on its own sheet
    lk = new_link(other["id"], "room:101", "located_in", "room_region", 1.0)
    both = room()
    both["sources"].append({"sheet_id": "A.pdf#1", "bbox_norm": [0.805, 0.787, 0.815, 0.793], "via": "drawn_tag", "text": "101"})
    [r] = base_doors.deductions([loop()], [BASE], rec(both, other, links=[lk]), ROWS, FT)
    assert r["openings_lf"] == 3.0 and r["doors"][0]["how"].startswith("placed at 101 OFFICE on A.pdf#1")
    # the same door with no room link is not taken from its position on another sheet
    [r] = base_doors.deductions([loop()], [BASE], rec(room(), door("d9", sheet="A.pdf#1", span=((0.14, 0.20), (0.17, 0.20)))), ROWS, FT)
    assert not r["deducted"] and "not deducted" in r["note"]


def test_no_door_found_deducts_nothing_and_says_so_and_the_schedule_count_is_named():
    rows = [{"mark": "D104", "w_ft": None, "location": "101", "cells": {"MARK": "D104"}, "ref": "door schedule row D104"}]
    [r] = base_doors.deductions([loop()], [BASE], rec(room()), rows, FT)
    assert not r["deducted"] and r["openings_lf"] == 0 and "1 door in 101 OFFICE per the schedule is not placed on this sheet" in r["note"]
    [r] = base_doors.deductions([loop()], [BASE], rec(room()), [], FT)
    assert not r["deducted"] and "no door is placed in 101 OFFICE" in r["note"]


def test_open_runs_hand_runs_other_conditions_and_no_more_than_the_run():
    open_run = {**loop("r2"), "verts_norm": [[0.1, 0.1], [0.22, 0.1]]}
    hand = loop("r3", openings_by="hand", openings_lf=6)
    floor = {**loop("f1"), "condition_id": "cp", "measure_role": "floor_area"}
    res = {r["shape_id"]: r for r in base_doors.deductions([open_run, hand, floor], [BASE, CPT], rec(room(), door("d1")), ROWS, FT)}
    assert set(res) == {"r2", "r3"}
    assert "open run" in res["r2"]["note"] and not res["r2"]["deducted"]
    assert "by hand" in res["r3"]["note"] and not res["r3"]["deducted"]
    wide = [door(f"w{i}", mark="", span=((0.11 + i * 0.01, 0.20), (0.12 + i * 0.01, 0.20)), width_in=120) for i in range(6)]
    [r] = base_doors.deductions([loop()], [BASE], rec(room(), *wide), [], FT)
    assert r["openings_lf"] == 44.0 and "no more" in r["note"]


def test_the_route_reads_the_record_behind_the_plan_indexer(tmp_path, monkeypatch):
    import json

    from fastapi.testclient import TestClient

    import kentucky_ai
    import main
    import plan_reading
    import store
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    pid = store.create_project("Base doors", "", "", "")["id"]
    d = tmp_path / pid / "takeoff_canvas"
    d.mkdir(parents=True)
    (d / "annotations.json").write_text(json.dumps({"schema": "spline.takeoff_canvas.v1", "project_id": pid,
                                                     "conditions": [BASE], "shapes": [loop()], "sheets": []}))
    c = TestClient(main.app)
    monkeypatch.setattr(plan_reading, "allowed", lambda: False)
    r = c.post(f"/api/projects/{pid}/canvas/base-door-openings", json={})
    # no Plan Indexer: the door swings on the sheet answer instead, free (owner 2026-11-21), never a 402
    assert r.status_code == 200 and r.json()["source"].startswith("swings")
    monkeypatch.setattr(plan_reading, "allowed", lambda: True)
    r = c.post(f"/api/projects/{pid}/canvas/base-door-openings", json={"condition_id": "rb"})
    assert r.status_code == 200
    [res] = r.json()["results"]
    assert res["shape_id"] == "r1" and not res["deducted"] and res["note"] == "the sheet has no scale: not deducted"
