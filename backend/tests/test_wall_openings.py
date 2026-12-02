"""wall_openings: door/window openings off the wall runs, and the painter's door leaves, frames and trim.

The plan fixture is a small reportlab page (two rooms sharing a wall, a room tag in a box in each, one door tag in a
circle that carries the SAME number as the room it serves: the Office Bank / Set G trap)."""
import io
import math

import numpy as np
import pytest

import plan_index
import wall_openings as wo
from test_agent_shapes import HDR, _read_doc, ws  # noqa: F401 — ws is a fixture

PAGE = (1224, 792)
FT_PER_PT = 0.1


def _row(**cells):
    return {"key": cells.get("MARK") or cells.get("NO.") or cells.get("DOOR NO.") or cells.get("ROOM NUMBER") or "",
            "cells": {k: {"text": v} for k, v in cells.items()}}


DOORS = {"sheet": "sched.pdf", "kind": "reference", "title": {"text": "DOOR SCHEDULE"}, "region": [0, 0, 1, 1], "rows": [
    _row(**{"NO.": "101", "DOOR SIZE W": "3' - 0\"", "DOOR SIZE H": "7' - 0\"", "DOOR MAT.": "H.M.",
            "DOOR FINISH": "SHOP PRIMED FIELD PAINTED", "FRAME MAT.": "H.M", "FRAME FINISH": "PRIMED AND PAINTED"}),
    _row(**{"NO.": "102", "DOOR SIZE W": "3' - 6\"", "DOOR SIZE H": "7' - 0\"", "DOOR MAT.": "ALUM.",
            "DOOR FINISH": "PRE-FIN. ANODIZED", "FRAME MAT.": "ALUM", "FRAME FINISH": "ANODIZED"})]}


# ── schedules ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_door_schedule_by_title_and_untitled_by_columns_with_sizes():
    # Set R: no title, indexed as room-finish, one SIZE cell "3'-0\" x 7'-0\" x 1-3/4\""
    untitled = {"sheet": "a.pdf#8", "kind": "room-finish", "title": None, "rows": [
        _row(**{"DOOR NO.": "1", "DOOR SIZE": "EXISTING", "BUTTS 4 EXISTING TO REMAIN": "X"}),
        _row(**{"DOOR NO.": "2", "DOOR SIZE": "3'-0\" x 7'-0\" x 1-3/4\"", "MAT'L DOOR": "WD.", "MAT'L FRAME": "H.M.",
                "WALL": "X"})]}
    rooms = {"sheet": "a.pdf#9", "kind": "room-finish", "title": {"text": "ROOM FINISH SCHEDULE"},
             "rows": [_row(**{"NO.": "101", "WALLS": "P-01"})]}
    rows, schedules = wo.schedule_rows({"tables": [DOORS, untitled, rooms]})
    assert [s["title"] for s in schedules] == ["DOOR SCHEDULE", "untitled door schedule"]
    by = {r["mark"]: r for r in rows}
    assert (by["101"]["w_ft"], by["101"]["h_ft"]) == (3.0, 7.0) and by["102"]["w_ft"] == 3.5
    assert (by["2"]["w_ft"], by["2"]["h_ft"]) == (3.0, 7.0) and by["1"]["existing"] and by["1"]["w_ft"] is None
    assert by["101"]["ref"] == "door schedule row 101"


def test_feet_reads_fractions_and_inches():
    assert wo.feet("3' - 1 1/8\"") == pytest.approx(3.094, abs=1e-3)
    assert wo.feet("6' - 10 3/4\"") == pytest.approx(6.896, abs=1e-3)
    assert wo.feet("36\"") == 3.0 and wo.feet("-") is None


def test_duplicate_marks_are_flagged():
    t = {"sheet": "s", "title": {"text": "DOOR & FRAME SCHEDULE"}, "rows": [
        _row(MARK="117", LOCATION="FUNCTIONAL TRAINING", WIDTH="4' - 0\"", HEIGHT="7' - 0\""),
        _row(MARK="117", LOCATION="UTILITY", WIDTH="3' - 0\"", HEIGHT="7' - 0\"")]}
    rows, _ = wo.schedule_rows({"tables": [t]})
    assert all(r.get("duplicate_mark") for r in rows) and rows[1]["ref"] == "door schedule row 117 (UTILITY)"


# ── painter items ────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("cells, leaf, frame", [
    ({"DOOR FINISH": "PAINTED", "FRAME FINISH": "P-2"}, True, True),
    ({"DOOR FINISH": "STAINED & VARNISHED", "FRAME FINISH": "PRIMED AND PAINTED"}, False, True),
    ({"DOOR FINISH": "PLASTIC LAMINATE", "FRAME FINISH": "FACTORY FINISH"}, False, False),
    ({"DOOR FINISH": "PRE-FIN. ANODIZED", "FRAME FINISH": "ANODIZED"}, False, False),
    # no finish column: hollow metal is field painted, aluminium/glass is not, solid-core wood is not stated
    ({"DOOR MATERIAL": "HM", "DOOR JAMB MATERIAL": "HM"}, True, True),
    ({"DOOR MATERIAL": "ALUM. / GLASS", "DOOR JAMB MATERIAL": "-"}, False, None),
    ({"DOOR MATERIAL": "SC", "DOOR JAMB MATERIAL": "-"}, None, None),
])
def test_painted_or_not_from_the_schedule_row(cells, leaf, frame):
    p = wo.painter_items({"cells": cells, "existing": False})
    assert (p["leaf"], p["frame"]) == (leaf, frame), p


def test_existing_doors_are_not_painted():
    p = wo.painter_items({"cells": {"MAT'L DOOR": "WD.", "MAT'L FRAME": "H.M."}, "existing": True})
    assert p["leaf"] is False and p["frame"] is False and "existing" in p["leaf_why"]


def test_painter_trim_quantities_cite_rows_and_carry_the_allowance():
    rows, _ = wo.schedule_rows({"tables": [DOORS]})
    rows.append({"mark": "103", "w_ft": None, "h_ft": None, "size_text": "", "existing": False, "ref": "door schedule row 103",
                 "cells": {"DOOR FINISH": "PAINT", "FRAME FINISH": "PAINT", "CASING": "WD CASING P-1"}})
    t = wo.painter_trim(rows)
    assert t["door_leaves"]["ea"] == 2 and t["door_leaves"]["sf"] == 2 * 3 * 7 * 2      # both faces, 103 at 3'x7'
    assert t["frames"]["ea"] == 2 and t["frames"]["lf"] == 17 * 2                       # 2 x 7 + 3 each
    assert t["casing"]["lf"] == 34.0 and t["casing"]["items"][0]["source"]["ref"] == "door schedule row 103"
    assert t["door_leaves"]["items"][0]["source"] == {"kind": "schedule", "ref": "door schedule row 101", "sheet": "sched.pdf"}
    assert "allowance" in t["frames"]["items"][1] and "allowance" not in t["frames"]["items"][0]


def test_window_trim_where_called_out():
    t = {"sheet": "w", "title": {"text": "WINDOW SCHEDULE"}, "rows": [
        _row(MARK="A", WIDTH="4' - 0\"", HEIGHT="5' - 0\"", **{"INTERIOR TRIM": "WD CASING, STOOL & APRON"}),
        _row(MARK="B", WIDTH="4' - 0\"", HEIGHT="5' - 0\"")]}
    rows, _ = wo.schedule_rows({"tables": [t]}, "window")
    trim = wo.painter_trim([], rows)
    assert [i["mark"] for i in trim["window_trim"]["items"]] == ["A"] and trim["window_trim"]["lf"] == 18 + 4 + 4


# ── tag symbols ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _poly(pts):
    return [[*pts[i], *pts[(i + 1) % len(pts)]] for i in range(len(pts))]


def _ellipse(cx, cy, a, b, n=36):
    return _poly([(cx + a * math.cos(2 * math.pi * k / n), cy + b * math.sin(2 * math.pi * k / n)) for k in range(n)])


TEXT = (95, 96, 105, 104)       # a 10 x 8 pt word centred on (100, 100)


@pytest.mark.parametrize("segs, want", [
    (_ellipse(100, 100, 12, 12), "round"),
    (_ellipse(100, 100, 20, 9), "round"),                       # Set G's door tags: wide ellipses as chords
    (_poly([(85, 92), (115, 92), (115, 108), (85, 108)]), "box"),
    (_poly([(100, 85), (115, 100), (100, 115), (85, 100)]), "diamond"),
    ([], "none"),
])
def test_tag_symbol(segs, want):
    # a wall line running under the tag's white mask is not its outline
    arr = np.array(segs + [[0, 100, 400, 100]], dtype=float)
    assert wo.tag_symbol(arr, TEXT)[0] == want


# ── placing a door between rooms ─────────────────────────────────────────────────────────────────────────────────────

def test_a_door_opens_both_rooms_its_wall_divides_and_an_exterior_door_one():
    from shapely.geometry import box
    rings = {"a": box(100, 100, 400, 400), "b": box(410, 100, 700, 400)}
    assert wo.rooms_at_door(rings, (385, 250), FT_PER_PT)[0] == ["a", "b"]
    assert wo.rooms_at_door(rings, (425, 250), FT_PER_PT)[0] == ["b", "a"]
    assert wo.rooms_at_door(rings, (250, 410), FT_PER_PT)[0] == ["a"]           # outside, by A's outer wall
    assert wo.rooms_at_door(rings, (250, 900), FT_PER_PT)[0] == []              # 50 ft away: nothing


def test_vote_offset_finds_the_shift_the_walls_agree_on():
    a = np.array([[100, 0, 300], [250, 0, 300], [400, 50, 200]], dtype=float)
    b = a + np.array([37.5, 0, 0])
    off, share = wo._vote_offset(a, b, 30.0, 0.0, 20.0)
    assert off == pytest.approx(37.5, abs=0.3) and share == 1.0


def test_run_quantities_stop_an_opening_at_the_ceiling():
    ops = [{"mark": "117", "w_ft": 3.0, "h_ft": 9.333, "sf": 28.0, "source": {"ref": "r"}}]
    q = wo.run_quantities(40.0, 8.0, ops)
    assert q["wall_sf"] == 320.0 and q["openings_sf"] == 24.0 and q["wall_sf_net"] == q["area_sf"] == 296.0


# ── end to end on a drawn plan ───────────────────────────────────────────────────────────────────────────────────────

def _plan_pdf() -> bytes:
    from reportlab.pdfgen import canvas
    W, H = PAGE
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=PAGE)
    y = lambda v: H - v  # noqa: E731 — the fixture is laid out top-down like the visual frame
    for x0, x1 in ((100, 400), (410, 700)):
        c.rect(x0, y(400), x1 - x0, 300)
    for tag, name, cx in (("101", "OFFICE", 250), ("102", "LOBBY", 555)):
        c.setFont("Helvetica", 10)
        c.drawCentredString(cx, y(250) - 3.5, tag)
        c.rect(cx - 15, y(250) - 8, 30, 16)
        c.drawCentredString(cx, y(232), name)
    c.circle(380, y(300), 12)                       # the door tag: 101 again, in a circle
    c.setFont("Helvetica", 10)
    c.drawCentredString(380, y(300) - 3.5, "101")
    c.showPage()
    c.save()
    return buf.getvalue()


def _norm_box(cx, cy, hw=12, hh=8):
    return [(cx - hw) / PAGE[0], (cy - hh) / PAGE[1], (cx + hw) / PAGE[0], (cy + hh) / PAGE[1]]


def _ring(x0, x1):
    return [[x0 / PAGE[0], 100 / PAGE[1]], [x1 / PAGE[0], 100 / PAGE[1]], [x1 / PAGE[0], 400 / PAGE[1]],
            [x0 / PAGE[0], 400 / PAGE[1]]]


GRAPH = {"rooms": [{"tag": "101", "name": "OFFICE", "sheet": "plan.pdf", "bbox": _norm_box(250, 250)},
                   {"tag": "102", "name": "LOBBY", "sheet": "plan.pdf", "bbox": _norm_box(555, 250)},
                   {"tag": "101", "name": "", "sheet": "plan.pdf", "bbox": _norm_box(380, 300)}],
         "tables": [DOORS, {"sheet": "sched.pdf", "kind": "room-finish", "title": {"text": "ROOM FINISH SCHEDULE"},
                            "rows": [_row(**{"ROOM NUMBER": "101", "WALLS": "GWB-01 / P-01", "CLG. HT. A.F.F.": "10' - 0\""}),
                                     _row(**{"ROOM NUMBER": "102", "WALLS": "P-01", "CLG. HT. A.F.F.": "10' - 0\""})]}]}


@pytest.fixture
def plan(ws, monkeypatch):  # noqa: F811
    import json
    client, root = ws
    (root / "p1" / "source").mkdir(exist_ok=True)
    (root / "p1" / "source" / "plan.pdf").write_bytes(_plan_pdf())
    monkeypatch.setattr(plan_index, "graph", lambda d: GRAPH)
    rooms = [{"id": "shp-a", "sheet_id": "plan.pdf", "condition_id": "c1", "measure_role": "floor_area", "label": "101",
              "verts_norm": _ring(100, 400), "computed": {"area_sf": 900.0, "perimeter_lf": 120.0}},
             {"id": "shp-b", "sheet_id": "plan.pdf", "condition_id": "c1", "measure_role": "floor_area", "label": "102",
              "verts_norm": _ring(410, 700), "computed": {"area_sf": 870.0, "perimeter_lf": 118.0}}]
    doc = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    doc["sheets"] = [{"sheet_id": "plan.pdf", "units_per_px": 0.05}]
    doc["shapes"] = rooms
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    return client, root


def test_the_door_tag_is_told_from_the_room_tag_with_the_same_number(plan):
    _, root = plan
    found = wo.door_tags(root / "p1" / "source", "plan.pdf", ["101", "102"], GRAPH)
    assert found["room_symbol"] == "box" and found["door_symbol"] == "circle"
    assert [t["mark"] for t in found["tags"]] == ["101"]
    assert found["tags"][0]["at"] == pytest.approx([380 / PAGE[0], 300 / PAGE[1]], abs=2e-3)


def _plan_pdf_two_door_styles() -> bytes:
    """_plan_pdf plus a second door, mark 102, tagged in a plain BOX (the room tags' own outline) with no room name above
    it: a drawn-in-a-box door tag sits beside the circles on set 006 A105 (C111, C112)."""
    from reportlab.pdfgen import canvas
    W, H = PAGE
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=PAGE)
    y = lambda v: H - v  # noqa: E731
    for x0, x1 in ((100, 400), (410, 700)):
        c.rect(x0, y(400), x1 - x0, 300)
    for tag, name, cx in (("101", "OFFICE", 250), ("102", "LOBBY", 555)):
        c.setFont("Helvetica", 10)
        c.drawCentredString(cx, y(250) - 3.5, tag)
        c.rect(cx - 15, y(250) - 8, 30, 16)
        c.drawCentredString(cx, y(232), name)
    c.circle(380, y(300), 12)
    c.setFont("Helvetica", 10)
    c.drawCentredString(380, y(300) - 3.5, "101")
    c.rect(430 - 15, y(330) - 8, 30, 16)            # door 102: a box, nothing stacked above it, not on a room tag
    c.drawCentredString(430, y(330) - 3.5, "102")
    c.showPage()
    c.save()
    return buf.getvalue()


def test_a_door_tag_drawn_in_the_room_tag_outline_is_still_the_doors_tag(plan):
    _, root = plan
    (root / "p1" / "source" / "plan.pdf").write_bytes(_plan_pdf_two_door_styles())
    found = wo.door_tags(root / "p1" / "source", "plan.pdf", ["101", "102"], GRAPH, {"101": 1, "102": 1})
    assert found["door_symbol"] == "circle"
    assert sorted(t["mark"] for t in found["tags"]) == ["101", "102"], found["tags"]
    got = {t["mark"]: t for t in found["tags"]}
    assert got["102"]["outline"] == "not the sheet's door class" and "outline" not in got["101"]
    # the NAMED room tag for 102 is never taken for its door
    assert got["102"]["at"] == pytest.approx([430 / PAGE[0], 330 / PAGE[1]], abs=2e-3)


def test_rows_of_another_areas_schedule_are_other_plans_not_missing_tags(plan):
    _, root = plan
    other = {"sheet": "sched.pdf", "kind": "reference", "title": {"text": "AREA B DOOR SCHEDULE"}, "region": [0, 0, 1, 1],
             "rows": [_row(**{"NO.": "201", "DOOR SIZE W": "3' - 0\"", "DOOR SIZE H": "7' - 0\""}),
                      _row(**{"NO.": "202", "DOOR SIZE W": "3' - 0\"", "DOOR SIZE H": "7' - 0\""})]}
    first = {**DOORS, "title": {"text": "AREA A DOOR SCHEDULE"}}
    graph = {**GRAPH, "tables": [first, other]}
    floors = [{"id": "shp-a", "label": "101", "verts_norm": _ring(100, 400), "computed": {"perimeter_lf": 120.0}},
              {"id": "shp-b", "label": "102", "verts_norm": _ring(410, 700), "computed": {"perimeter_lf": 118.0}}]
    out = wo.openings_for_sheet(root / "p1", "plan.pdf", floors, graph)
    st = out["stats"]["door"]
    assert st["schedule_rows"] == 4 and st["placed"] == 1 and st["other_plans"] == 2
    assert [u["mark"] for u in out["unplaced"]] == ["102"]                       # this plan's own unplaced row, not 201/202
    assert sorted(o["mark"] for o in out["other_plans"]) == ["201", "202"]
    assert all("AREA B DOOR SCHEDULE" in o["why"] for o in out["other_plans"])


def test_wall_finish_takeoff_deducts_the_door_from_both_rooms(plan):
    client, root = plan
    out = client.post("/api/projects/p1/canvas/wall-finish-takeoff", json={"sheet_id": "plan.pdf"}, headers=HDR).json()
    assert out["status"] == "done", out
    # 101: 120 LF x 10 ft x 2 codes; 102: 118 LF x 10 ft; door 101 (3' x 7') comes off every run of both rooms
    assert out["wall_sf_gross_by_finish"] == {"GWB-01": 1200.0, "P-01": 2380.0}
    assert out["wall_sf_by_finish"] == {"GWB-01": 1179.0, "P-01": 2338.0}
    assert out["openings"]["stats"]["door"]["placed"] == 1
    assert [u["mark"] for u in out["openings"]["unplaced_rows"]] == ["102"]
    runs = [s for s in _read_doc(root)["shapes"] if s["measure_role"] == "surface_area"]
    assert len(runs) == 3
    for r in runs:
        c = r["computed"]
        assert c["openings"][0]["mark"] == "101" and c["openings"][0]["source"]["ref"] == "door schedule row 101"
        assert c["wall_sf_net"] == c["area_sf"] == c["wall_sf"] - 21.0
        assert r["origin"]["derived"]["openings_sf"] == 21.0 and r["origin"]["reviewed"] is False


def test_painter_trim_takeoff_counts_painted_leaves_and_frames_at_the_door_tag(plan, monkeypatch):
    import main
    monkeypatch.setattr(main, "TOOL_COUNT_MARKERS", True)      # the marker path; off by default (2026-10-18)
    client, root = plan
    out = client.post("/api/projects/p1/canvas/painter-trim-takeoff", json={}, headers=HDR).json()
    assert out["status"] == "done" and out["sheet_id"] == "plan.pdf", out
    assert out["door_leaves"]["ea"] == 1 and out["door_leaves"]["sf"] == 42.0
    assert out["frames"]["ea"] == 1 and out["frames"]["lf"] == 17.0
    assert out["proposed_count"] == 2 and out["not_located"] == []
    doc = _read_doc(root)
    tags = {c["id"]: c["finish_tag"] for c in doc["conditions"]}
    marks = [s for s in doc["shapes"] if s["measure_role"] == "count"]
    assert sorted(tags[s["condition_id"]] for s in marks) == ["DOOR-PT", "FRAME-PT"]
    assert all(s["label"] == "101" and s["origin"]["reviewed"] is False for s in marks)
    again = client.post("/api/projects/p1/canvas/painter-trim-takeoff", json={}, headers=HDR).json()
    assert again["proposed_count"] == 0, "a re-run adds nothing"


def test_a_slow_painter_trim_read_answers_running_then_the_result(plan, monkeypatch):
    """Set E 2026-10-27: a cold door-tag read outlasted the call's 90 s; it runs as a job and answers "running"."""
    import time as _t
    import takeoff_jobs as et
    client, _ = plan
    real = wo.painter_takeoff

    def slow(*a, **k):
        _t.sleep(0.6)
        return real(*a, **k)
    monkeypatch.setattr(wo, "painter_takeoff", slow)
    monkeypatch.setattr(et, "WAIT_S", 0.05)
    url = "/api/projects/p1/canvas/painter-trim-takeoff"
    first = client.post(url, json={}, headers=HDR).json()
    assert first["status"] == "running" and first["proposed_count"] == 0 and "again" in first["next"]
    monkeypatch.setattr(et, "WAIT_S", 60.0)
    assert client.post(url, json={}, headers=HDR).json()["status"] == "done"


def _krow(**cells):
    """A row keyed by its door number as the index keys it (the header "IDENTIFICATION DOOR NO." is no mark head)."""
    return {**_row(**cells), "key": cells["IDENTIFICATION DOOR NO."]}


def test_joined_dimension_headers_give_the_door_size_not_the_frame():
    # Baker County EOC A611 (triage 2026-12-02): the index joins the two-row header into "DOOR DIMENSIONS W" / "... HT";
    # every door read "size not stated" and a 6'-0" pair shared a condition with the 3'-0" singles
    t = {"sheet": "a.pdf#26", "kind": "reference", "title": {"text": "DOOR SCHEDULE"}, "rows": [
        _krow(**{"IDENTIFICATION DOOR NO.": "100A", "FRAME DIMENSIONS W": "6'-4\"", "DOOR DIMENSIONS W": "6'-0\"",
                "DOOR DIMENSIONS HT": "7'-0\"", "DOOR IDENTITY TYPE": "FG 2", "GLASS TYPE": "GL-4"}),
        _krow(**{"IDENTIFICATION DOOR NO.": "101", "DOOR DIMENSIONS W": "3'-0\"", "DOOR DIMENSIONS HT": "7'-0\"",
                "DOOR IDENTITY TYPE": "FG, W5"}),
        _krow(**{"IDENTIFICATION DOOR NO.": "102", "DOOR DIMENSIONS W": "-", "DOOR DIMENSIONS HT": "",
                "DOOR IDENTITY TYPE": "F"})]}
    rows, _ = wo.schedule_rows({"tables": [t]})
    by = {r["mark"]: r for r in rows}
    assert (by["100A"]["w_ft"], by["100A"]["h_ft"]) == (6.0, 7.0) and by["100A"]["size_text"] == "6'-0\" x 7'-0\""
    assert (by["101"]["w_ft"], by["101"]["h_ft"]) == (3.0, 7.0)
    assert by["102"]["w_ft"] is None and by["102"]["h_ft"] is None      # a blank or dashed cell is no size, never a guess
    # a frame's or a rough opening's width alone is not the door's
    assert wo._size({"FRAME DIMENSIONS W": "3'-4\"", "ROUGH OPENING W": "3'-6\""})[0] is None


def test_joined_dimension_headers_group_doors_by_size():
    import doors_windows_takeoff as dwt
    t = {"sheet": "a.pdf#26", "kind": "reference", "title": {"text": "DOOR SCHEDULE"}, "rows": [
        _krow(**{"IDENTIFICATION DOOR NO.": "105", "DOOR DIMENSIONS W": "3'-0\"", "DOOR DIMENSIONS HT": "7'-0\"", "DOOR IDENTITY TYPE": "F"}),
        _krow(**{"IDENTIFICATION DOOR NO.": "106C", "DOOR DIMENSIONS W": "3'-6\"", "DOOR DIMENSIONS HT": "7'-0\"", "DOOR IDENTITY TYPE": "FG"})]}
    rows, _ = wo.schedule_rows({"tables": [t]})
    keys = sorted(dwt.door_group_key(r) for r in rows)
    assert keys == [("F", "3'-0\" x 7'-0\""), ("FG", "3'-6\" x 7'-0\"")]
    assert dwt.condition_tag("DR", keys[0]) == "DR-F 3-0x7-0"
