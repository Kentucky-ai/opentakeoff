"""floor_transitions: a room's floor stops at the transition line its tag points at (live 2026-10-19 Bank A-121 109)."""
from shapely.geometry import Polygon

import floor_transitions as ft

# Manual Transactions 109 in miniature: a carpet room 0..10 x 0..12 whose outline ran up to y = 0 through its open side;
# the FTS-3 line is drawn across the opening at y = 4, its tag above it at y = 2.3..2.9 with an arrow down to the line.
TAG = ("FTS-3", (4.4, 2.3, 5.6, 2.9))
ARROW = (5.0, 3.1, 5.0, 3.95)
LINE = (0.0, 4.0, 10.0, 4.0)
ROOM = Polygon([(0, 0), (10, 0), (10, 12), (0, 12)])
OPEN_AREA = Polygon([(-20, -10), (20, -10), (20, 0), (-20, 0)])


def test_the_arrow_finds_its_line():
    assert ft.transition_lines([TAG], [ARROW, LINE]) == [("FTS-3", (0.0, 4.0, 10.0, 4.0))]


def test_the_line_is_read_whole_from_its_pieces():
    got = ft.transition_lines([TAG], [ARROW, (0.0, 4.0, 6.0, 4.0), (6.0, 4.0, 10.0, 4.0)])
    assert got == [("FTS-3", (0.0, 4.0, 10.0, 4.0))]


def test_a_floor_pattern_line_is_no_transition():
    pattern = [(0.0, 4.0 + d, 10.0, 4.0 + d) for d in (-2.0, 2.0)]
    assert ft.transition_lines([TAG], [ARROW, LINE] + pattern) == []


def test_a_dashed_line_is_no_transition():
    dashes = [(x, 4.0, x + 0.4, 4.0) for x in range(0, 10)]
    assert ft.transition_lines([TAG], [ARROW] + dashes) == []


def test_the_part_past_the_line_goes_to_the_neighbour():
    polys = {0: ROOM, 1: OPEN_AREA}
    moved = ft.cut_polygons(polys, [("FTS-3", LINE)], numbers=[(5.0, 8.0)])
    assert moved == [{"from": 0, "to": 1, "sf": 40.0, "tag": "FTS-3"}]
    assert abs(polys[0].area - 80.0) < 0.1 and polys[0].bounds[1] >= 3.99
    assert abs(polys[1].area - (400.0 + 40.0)) < 0.5


def test_the_room_keeps_the_part_with_its_number_even_when_smaller():
    polys = {0: ROOM, 1: Polygon([(-20, 12), (20, 12), (20, 20), (-20, 20)])}
    moved = ft.cut_polygons(polys, [("FTS-3", LINE)], numbers=[(5.0, 2.0)])
    assert moved and moved[0]["sf"] == 80.0 and moved[0]["to"] == 1
    assert abs(polys[0].area - 40.0) < 0.1


def test_no_neighbour_no_cut():
    polys = {0: ROOM}
    assert ft.cut_polygons(polys, [("FTS-3", LINE)], numbers=[(5.0, 8.0)]) == []
    assert polys[0].equals(ROOM)


def test_cut_rows_updates_both_rows():
    fx = fy = 100.0
    norm = lambda p: [[x / fx, y / fy] for x, y in list(p.exterior.coords)[:-1]]
    rows = [{"index": 7, "verts_norm": norm(ROOM)}, {"index": 8, "verts_norm": norm(OPEN_AREA.buffer(0))}]
    rows[1]["verts_norm"] = [[x / fx + 0.3, y / fy + 0.1] for x, y in [(-20, -10), (20, -10), (20, 0), (-20, 0)]]
    rows[0]["verts_norm"] = [[x / fx + 0.3, y / fy + 0.1] for x, y in [(0, 0), (10, 0), (10, 12), (0, 12)]]
    line = (30.0, 14.0, 40.0, 14.0)
    rep = ft.cut_rows(rows, [("FTS-3", line)], [(35.0, 18.0)], fx, fy)
    assert rep == [{"index": 7, "to": 8, "sf": 40.0, "tag": "FTS-3"}]
    assert "FTS-3 transition line (-40.0 SF)" in rows[0]["note"]
    assert "FTS-3 transition line (+40.0 SF)" in rows[1]["note"]
