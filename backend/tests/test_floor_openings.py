"""floor_openings: the floor runs straight across door and window openings (live 2026-10-19 Bank A-121)."""
from shapely.geometry import Polygon

import floor_openings as fo


def _lines(*segs):
    return fo.Lines([list(s) for s in segs])


# a 20 x 10 ft room; its south face at y = 10, an 8 ft opening from x = 6 to 14, jambs drawn either side
JAMBS = [(0, 10, 6, 10), (6, 10, 6, 11), (14, 10, 14, 11), (14, 10, 20, 10)]


def test_bevel_at_an_opening_runs_straight_on_the_face():
    beveled = Polygon([(0, 0), (0, 10), (6, 10), (7, 9.2), (13, 9.2), (14, 10), (20, 10), (20, 0)])
    out, done = fo.fill_polygon(beveled, _lines(*JAMBS))
    assert len(done) == 1
    assert abs(out.area - 200.0) < 0.01
    assert out.bounds == (0.0, 0.0, 20.0, 10.0)


def test_a_drawn_angled_wall_stays():
    beveled = Polygon([(0, 0), (0, 10), (6, 10), (7, 9.2), (13, 9.2), (14, 10), (20, 10), (20, 0)])
    out, done = fo.fill_polygon(beveled, _lines(*JAMBS, (6, 10, 7, 9.2), (13, 9.2, 14, 10)))
    assert done == [] and out.equals(beveled)


def test_a_square_pilaster_stays():
    pilaster = Polygon([(0, 0), (0, 10), (8, 10), (8, 9), (10, 9), (10, 10), (20, 10), (20, 0)])
    out, done = fo.fill_polygon(pilaster, _lines(*JAMBS))
    assert done == [] and out.equals(pilaster)


def test_a_door_seal_bump_out_of_the_room_is_kept():
    seal = Polygon([(0, 0), (0, 10), (6, 10), (6, 10.3), (9, 10.3), (9, 10), (20, 10), (20, 0)])
    out, done = fo.fill_polygon(seal, _lines(*JAMBS))
    assert done == [] and out.equals(seal)


def test_two_faces_the_outer_runs_to_the_column_then_steps():
    # the storefront's inside line at y = 10 on the left; a column's face 0.3 ft further in from x = 12.6 (Chase PCS 7)
    ring = Polygon([(0, 0), (0, 10), (5, 10), (6, 9.2), (12, 9.2), (13.5, 9.7), (20, 9.7), (20, 0)])
    column_face = (12.6, 9.7, 12.6, 10.0)
    out, done = fo.fill_polygon(ring, _lines((0, 10, 5, 10), (13.5, 9.7, 20, 9.7), column_face))
    assert len(done) == 1
    assert out.covers(Polygon([(5, 9.9), (12.5, 9.9), (12.5, 10.0), (5, 10.0)]))      # on along the storefront line
    assert not out.intersects(Polygon([(12.7, 9.75), (13.4, 9.75), (13.4, 10.0), (12.7, 10.0)]))   # not into the column


def test_no_fill_into_a_neighbour():
    beveled = Polygon([(0, 0), (0, 10), (6, 10), (7, 9.2), (13, 9.2), (14, 10), (20, 10), (20, 0)])
    neighbour = Polygon([(8, 9.5), (12, 9.5), (12, 12), (8, 12)])
    out, done = fo.fill_polygon(beveled, _lines(*JAMBS), neighbour)
    assert done == [] and out.equals(beveled)


def test_fill_rows_updates_the_row_and_its_note():
    fx = fy = 100.0
    ring = [(0, 0), (0, 10), (6, 10), (7, 9.2), (13, 9.2), (14, 10), (20, 10), (20, 0)]
    rows = [{"index": 3, "verts_norm": [[x / fx, y / fy] for x, y in ring], "area_sf_model": 194.4}]
    rep = fo.fill_rows(rows, _lines(*JAMBS), fx, fy)
    assert rep and rep[0]["index"] == 3 and abs(rep[0]["sf"] - 5.6) < 0.05
    assert "opening" in rows[0]["note"]
    assert abs(rows[0]["area_sf_model"] - 200.0) < 0.2
