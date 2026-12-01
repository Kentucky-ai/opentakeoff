"""Floor outside every building footprint is not floor (floor_footprint.py).

Pinned here, each from a live sheet:
- Sierra A8.1 (2026-10-20): the dumpster pad past the host building's north wall and the pieces in the bay the plan
  leaves open came back as floor; a room wholly outside every footprint is dropped before it is proposed;
- Hotel A1.5: two plans of one floor on one sheet are two footprints, both real; nothing in either goes;
- a sheet border with its title block is not a building;
- Ice Cream Shop A115 / Coffee Shop A-1.0: an exterior wall too light to close leaves the floor outside the walls found; the
  footprint is then not the building and nothing is flagged or dropped;
- a match line means a partial plan: nothing is judged.
"""
from shapely.geometry import LineString

import floor_footprint as F
import floor_review as R

FX, FY = 400.0, 300.0      # feet across the sheet


def ring(x0, y0, x1, y1, door=None):
    """The four wall lines of a rectangle (feet); door=(x_a, x_b) leaves that gap in the top wall."""
    top = [LineString([(x0, y0), (x1, y0)])] if door is None else [
        LineString([(x0, y0), (door[0], y0)]), LineString([(door[1], y0), (x1, y0)])]
    return top + [LineString([(x1, y0), (x1, y1)]), LineString([(x1, y1), (x0, y1)]), LineString([(x0, y1), (x0, y0)])]


def norm(x0, y0, x1, y1):
    return [[x0 / FX, y0 / FY], [x1 / FX, y0 / FY], [x1 / FX, y1 / FY], [x0 / FX, y1 / FY]]


def footprints(lines):
    return F.Footprints(F.keep(F.candidates(lines, FX, FY)), FX, FY, "test")


def test_a_room_in_the_yard_is_outside_and_one_in_the_building_is_not():
    fp = footprints(ring(100, 100, 200, 200) + ring(150, 60, 156, 66))     # the building, and a dumpster in the yard
    assert [round(p.area) for p in fp.polys] == [10000]                    # the dumpster encloses 36 SF: never a building
    assert fp.outside_norm(norm(110, 110, 190, 150)) == 0.0
    assert fp.outside_norm(norm(150, 60, 156, 66)) == 1.0
    assert abs(fp.outside_norm(norm(180, 150, 220, 170)) - 0.5) < 0.01     # half past the east wall


def test_two_plans_on_one_sheet_are_two_footprints():
    fp = footprints(ring(20, 50, 170, 250) + ring(220, 50, 370, 250))
    assert len(fp.polys) == 2
    assert fp.outside_norm(norm(30, 60, 160, 240)) == 0.0 and fp.outside_norm(norm(230, 60, 360, 240)) == 0.0


def test_the_sheet_border_and_title_block_are_not_a_building():
    border = ring(2, 2, 398, 298) + [LineString([(350, 2), (350, 298)])]     # frame + title block column
    fp = footprints(border + ring(100, 100, 200, 200))
    assert [round(p.area) for p in fp.polys] == [10000]


def _sheet(tmp_path, monkeypatch, lines):
    (tmp_path / "set.pdf").write_bytes(b"%PDF")
    monkeypatch.setattr(F, "_tier", lambda path, mtime, sheet, fpp, tier:
                        (FX, FY, F.candidates(lines, FX, FY) if tier == "wall_lines" else []))
    return tmp_path


def test_a_building_open_to_the_outside_is_not_a_footprint(tmp_path, monkeypatch):
    # the storefront (north wall) drawn too light to read: the walls found enclose only the restroom
    lines = ring(100, 100, 200, 200, door=(100, 200)) + ring(170, 170, 200, 200)
    src = _sheet(tmp_path, monkeypatch, lines)
    floors = [norm(100, 100, 170, 200), norm(170, 170, 200, 200)]
    assert F.sheet_footprints(src, "set.pdf#1", 0.15, floors, []) is None


def test_a_match_line_leaves_the_sheet_alone(tmp_path, monkeypatch):
    src = _sheet(tmp_path, monkeypatch, ring(100, 100, 200, 200))
    floors = [norm(110, 110, 190, 190), norm(150, 60, 156, 66)]
    assert F.sheet_footprints(src, "set.pdf#1", 0.15, floors, []) is not None
    words = [{"text": "MATCH"}, {"text": "LINE"}, {"text": "A2.1"}]
    assert F.sheet_footprints(src, "set.pdf#1", 0.15, floors, words) is None


def test_rows_wholly_outside_are_dropped_and_a_tagged_or_straddling_row_stays():
    fp = footprints(ring(100, 100, 200, 200))
    rows = [{"index": 0, "verts_norm": norm(110, 110, 190, 190)},
            {"index": 1, "verts_norm": norm(150, 60, 156, 66), "area_sf_model": 36.0},       # the dumpster pad
            {"index": 2, "verts_norm": norm(220, 120, 260, 160)},                             # a bay: its tag is inside
            {"index": 3, "verts_norm": norm(180, 150, 220, 170)}]                             # straddles the east wall
    tags = [{"tag": "115", "x": 240 / FX, "y": 140 / FY}]
    report = F.drop_rows(rows, fp, tags)
    assert [r["index"] for r in report] == [1] and report[0]["sf"] == 36.0 and "outside the building" in report[0]["why"]
    assert [r["index"] for r in rows] == [0, 2, 3]


def test_a_single_clicked_room_is_never_judged_alone(tmp_path):
    rows = [{"index": 0, "verts_norm": norm(150, 60, 156, 66)}]
    assert F.drop_sheet_rows(tmp_path, "set.pdf#1", rows, 0.15) == [] and len(rows) == 1


def test_the_review_flags_shapes_mostly_outside_the_building():
    fp = footprints(ring(100, 100, 200, 200))
    cond = [{"id": "c", "finish_tag": "CPT-1"}]
    shapes = [{"id": "in", "condition_id": "c", "verts_norm": norm(110, 110, 190, 190)},
              {"id": "bay", "condition_id": "c", "verts_norm": norm(200, 120, 260, 160)},
              {"id": "edge", "condition_id": "c", "verts_norm": norm(190, 150, 210, 170)}]  # half out: not mostly
    out = R.review(shapes, cond, [], {}, [], 1.0 / (FX * FY), "UNASSIGNED FLOOR", fp)
    [f] = [f for f in out["flags"] if f["kind"] == "outside_building"]
    assert f["shape_ids"] == ["bay"] and out["actionable"] == 1


def test_the_review_leaves_two_real_plans_alone():
    fp = footprints(ring(20, 50, 170, 250) + ring(220, 50, 370, 250))
    cond = [{"id": "c", "finish_tag": "CPT-1"}]
    shapes = [{"id": f"r{i}", "condition_id": "c", "verts_norm": norm(x, 60, x + 40, 240)}
              for i, x in enumerate((30, 80, 125, 230, 280, 325))]
    out = R.review(shapes, cond, [], {}, [], 1.0 / (FX * FY), "UNASSIGNED FLOOR", fp)
    assert not [f for f in out["flags"] if f["kind"] == "outside_building"]
