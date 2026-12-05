"""Floor traces on a unit plan with no Plan Indexer read, after the free door reader (2026-12-04 follow-up):
- a door swing the reader passed over is read from its drawn arc (drawn_swings / swing_jamb) and closes its door;
- a wall end drawn as a small closed box in the wall pen (a U jamb return, an L stub) is wall, not floor (jamb_boxes);
- two parallel wall bands stepped off each other's line are not joined by a slanted wedge (corner_joins);
- trace_rooms hands back the seed's room and each smaller room behind its closed doors, each its own outline.
Synthetic plan at 1/4" = 1'-0" (18 pt per foot), same frame as test_open_area_door_splits.
"""
import math

import pdf_fixtures as fitz
import pytest
from shapely.geometry import Polygon, box

import free_reading
import open_area
import served_reading

W, H = 800, 600
SHEET = "plan.pdf"
FPP = 1 / 18
WALL, THIN = 0.96, 0.36
PART = (300.0, 307.5)
DOOR = (380.0, 434.0)                  # 3 ft opening


@pytest.fixture(autouse=True)
def no_indexer_read(monkeypatch):
    monkeypatch.setattr(served_reading, "placed", lambda *a, **k: None)
    monkeypatch.setattr(served_reading, "native_words", free_reading.native_words)
    open_area._sheet.cache_clear()
    yield
    open_area._sheet.cache_clear()


def _wall(p, rect):
    p.draw_rect(rect, width=WALL, color=(0, 0, 0), fill=(1, 1, 1))


def _shell(p):
    for r in ((100, 100, 700, 112), (100, 488, 700, 500), (100, 112, 112, 488), (688, 112, 700, 488)):
        _wall(p, r)


def _swing(p, hinge, closed, opened, n=12):
    """A quarter-circle swing drawn as a polyline of n strokes, and the open leaf."""
    r = math.dist(hinge, closed)
    a0 = math.atan2(closed[1] - hinge[1], closed[0] - hinge[0])
    a1 = math.atan2(opened[1] - hinge[1], opened[0] - hinge[0])
    d = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
    pts = [(hinge[0] + r * math.cos(a0 + d * k / n), hinge[1] + r * math.sin(a0 + d * k / n)) for k in range(n + 1)]
    for q0, q1 in zip(pts, pts[1:]):
        p.draw_line(q0, q1, width=THIN)
    p.draw_line(hinge, opened, width=THIN)


def _plan(path, swing=True):
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    _shell(p)
    _wall(p, (112, PART[0], DOOR[0], PART[1]))
    _wall(p, (DOOR[1], PART[0], 688, PART[1]))
    if swing:                           # hinged at the right jamb, opening up into the upper room
        _swing(p, (DOOR[1], PART[0]), (DOOR[0], PART[0]), (DOOR[1], PART[0] - (DOOR[1] - DOOR[0])))
    p.insert_text((250, 200), "BATHRM", fontsize=8)
    p.insert_text((250, 400), "LIVING", fontsize=8)
    doc.save(path)


@pytest.fixture
def reader_read_other_doors(monkeypatch):
    """The free reader read this page (one door far away) but passed over the swing in the partition."""
    monkeypatch.setattr(open_area, "_free_door_jambs", lambda path, page_no, W, H, fpp: [((600.0, 480.0), (654.0, 480.0))])
    open_area._sheet.cache_clear()
    yield
    open_area._sheet.cache_clear()


def test_a_swing_the_reader_missed_is_read_from_its_arc_and_closes_the_door(tmp_path, reader_read_other_doors):
    path = tmp_path / SHEET
    _plan(path)
    sh = open_area._sheet(str(path), 0, path.stat().st_mtime_ns, FPP)
    assert len(sh["swings"]) == 1
    hinge = sh["swings"][0][0]
    assert math.dist(hinge, (DOOR[1], PART[0])) < 1.0
    walls_g, _ = open_area.walls(sh, FPP)
    h, closed = open_area.swing_jamb(sh["swings"][0], walls_g, FPP)
    assert math.dist(closed, (DOOR[0], PART[0])) < 1.0         # the closed leaf runs across the opening, not up the room
    living = open_area.trace(path, SHEET, FPP, seed_norm=[250 / W, 400 / H])
    assert living["status"] == "ok" and "BATHRM" not in living["labels_inside"], living.get("labels_inside")
    assert any(o["kind"] == "door" for o in living["openings_crossed"])


def test_a_swing_the_reader_already_has_is_not_read_twice(tmp_path, monkeypatch):
    monkeypatch.setattr(open_area, "_free_door_jambs", lambda *a, **k: [((DOOR[0], PART[0]), (DOOR[1], PART[0]))])
    open_area._sheet.cache_clear()
    path = tmp_path / SHEET
    _plan(path)
    sh = open_area._sheet(str(path), 0, path.stat().st_mtime_ns, FPP)
    assert sh["swings"] == []


def test_no_swing_read_on_a_page_the_reader_did_not_read(tmp_path, monkeypatch):
    monkeypatch.setattr(open_area, "_free_door_jambs", lambda *a, **k: [])
    open_area._sheet.cache_clear()
    path = tmp_path / SHEET
    _plan(path)
    sh = open_area._sheet(str(path), 0, path.stat().st_mtime_ns, FPP)
    assert sh["swings"] == []


def test_a_jamb_return_drawn_as_a_box_at_a_wall_end_is_wall(tmp_path, monkeypatch):
    monkeypatch.setattr(open_area, "_free_door_jambs", lambda *a, **k: [])
    open_area._sheet.cache_clear()
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    _shell(p)
    _wall(p, (112, PART[0], DOOR[0], PART[1]))
    # a U jamb return past the wall's end, open against it: 10 x 13.5 pt (7 x 9 in), in the wall pen
    for a, b in (((DOOR[0], 297.0), (390.0, 297.0)), ((390.0, 297.0), (390.0, 310.5)), ((390.0, 310.5), (DOOR[0], 310.5)),
                 ((DOOR[0], 297.0), (DOOR[0], PART[0])), ((DOOR[0], PART[1]), (DOOR[0], 310.5))):
        p.draw_line(a, b, width=WALL)
    path = tmp_path / SHEET
    doc.save(path)
    sh = open_area._sheet(str(path), 0, path.stat().st_mtime_ns, FPP)
    walls_g, _ = open_area.walls(sh, FPP)
    jamb = box(DOOR[0] + 1, 298.0, 389.0, 309.5)
    assert walls_g.intersection(jamb).area > 0.9 * jamb.area


def test_a_box_drawn_in_a_light_pen_against_a_wall_stays_floor():
    """Casework / a fixture against the wall (drawn in a lighter pen) is never made wall: floor runs under casework."""
    segs = []
    for a, b in (((100, 50), (110, 50)), ((110, 50), (110, 62)), ((110, 62), (100, 62))):
        segs.append((*a, *b))
    import numpy as np
    sh = {"segs": np.array(segs, dtype=float), "widths": np.array([THIN] * 3), "curve": np.zeros(3, bool),
          "fillonly": np.zeros(3, bool), "words": []}
    walls_g = box(80, 0, 100, 200)
    assert open_area.jamb_boxes(sh, FPP, [WALL], walls_g) == []
    sh["widths"] = np.array([WALL] * 3)
    got = open_area.jamb_boxes(sh, FPP, [WALL], walls_g)
    assert len(got) == 1 and got[0].symmetric_difference(box(100, 50, 110, 62)).area < 1.0


def test_parallel_bands_stepped_off_line_are_not_joined_by_a_wedge():
    fpp = FPP
    lower = ((0.0, 106.0), (100.0, 106.0), 6.0)          # a wall's band, centreline y 106
    upper = ((104.0, 96.0), (300.0, 96.0), 2.0)          # a furring band beside it, stepped 10 pt up, starting 4 pt on
    assert open_area.corner_joins([lower, upper], fpp) == []
    # two pieces of one wall on one line, a hair apart: still joined
    a = ((0.0, 100.0), (100.0, 100.0), 4.0)
    b = ((103.0, 100.0), (200.0, 100.0), 4.0)
    j = open_area.corner_joins([a, b], fpp)
    assert len(j) == 1 and j[0].bounds[0] <= 100.5 and j[0].bounds[2] >= 102.5


def test_trace_rooms_hands_back_each_room_behind_a_closed_door(tmp_path, reader_read_other_doors):
    path = tmp_path / SHEET
    _plan(path)
    # from the larger room (BATHRM side here, 188 pt deep against 180.5): the smaller room behind its door comes back too
    got = open_area.trace_rooms(path, SHEET, FPP, seed_norm=[250 / W, 200 / H])
    assert [r["status"] for r in got] == ["ok", "ok"]
    assert "BATHRM" in got[0]["labels_inside"] and "LIVING" in got[1]["labels_inside"]
    a, b = got[0]["_poly"], got[1]["_poly"]
    assert a.intersection(b).area * FPP * FPP < 0.1
    # from the smaller room: the larger one past its door is not taken (a unit's entry door opens on the corridor)
    got2 = open_area.trace_rooms(path, SHEET, FPP, seed_norm=[250 / W, 400 / H])
    assert len(got2) == 1 and "LIVING" in got2[0]["labels_inside"]


def test_trace_rooms_takes_no_room_through_a_frameless_opening(tmp_path, monkeypatch):
    monkeypatch.setattr(open_area, "_free_door_jambs", lambda *a, **k: [])
    open_area._sheet.cache_clear()
    path = tmp_path / SHEET
    _plan(path, swing=False)
    got = open_area.trace_rooms(path, SHEET, FPP, seed_norm=[250 / W, 200 / H])
    assert len(got) == 1 and {"BATHRM", "LIVING"} <= set(got[0]["labels_inside"])


def _unused():                                            # keep Polygon imported for readers extending these tests
    return Polygon()


def test_trace_rooms_reaches_the_storage_room_whose_door_opens_on_the_patio(tmp_path, monkeypatch):
    """A patio is never handed back (not floor), but the storage room off it is: the walk goes on through its doors."""
    VX = (500.0, 507.5)
    jambs = [((DOOR[0], sum(PART) / 2), (DOOR[1], sum(PART) / 2)), ((sum(VX) / 2, 380.0), (sum(VX) / 2, 434.0))]
    monkeypatch.setattr(open_area, "_free_door_jambs", lambda *a, **k: list(jambs))
    open_area._sheet.cache_clear()
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    _shell(p)
    _wall(p, (112, PART[0], DOOR[0], PART[1]))
    _wall(p, (DOOR[1], PART[0], 688, PART[1]))
    _wall(p, (VX[0], PART[1], VX[1], 380))
    _wall(p, (VX[0], 434, VX[1], 488))
    p.insert_text((250, 200), "LIVING", fontsize=8)
    p.insert_text((250, 420), "PATIO", fontsize=8)
    p.insert_text((580, 420), "STORAGE", fontsize=8)
    path = tmp_path / SHEET
    doc.save(path)
    got = open_area.trace_rooms(path, SHEET, FPP, seed_norm=[250 / W, 200 / H])
    names = [r["labels_inside"] for r in got]
    assert len(got) == 2, names
    assert "LIVING" in names[0] and "STORAGE" in names[1]
    assert not any("PATIO" in n for n in names)


def test_free_door_jambs_on_a_rotated_page_land_in_the_visual_frame(tmp_path, monkeypatch):
    """The free door reader reads the unrotated page; on a page rotated 90 the jamb is turned into the visual frame
    the walls are read in (before, a rotated page had no doors at all)."""
    import os_reading
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    p.draw_line((100, 100), (200, 100), width=WALL)
    p.set_rotation(90)
    path = tmp_path / "rot.pdf"
    doc.save(path)
    # an opening in the unrotated page from (300, 200) to (354, 200) points
    monkeypatch.setattr(os_reading, "doors", lambda *a, **k: {"doors": [
        {"jamb_line_norm": [[300 / W, 200 / H], [354 / W, 200 / H]], "confidence": 1.0}]})
    VW, VH = H, W                                       # the visual page of a 90-degree rotation
    got = open_area._free_door_jambs(path, 0, VW, VH, FPP)
    assert len(got) == 1
    import pdfdoc
    with pdfdoc.open_pdf(str(path)) as d:
        m = pdfdoc.rotation_matrix(d[0])
    for (x, y), q in zip(got[0], ((300, 200), (354, 200))):
        e = pdfdoc.Point(*q) * m
        assert abs(x - e.x) < 0.5 and abs(y - e.y) < 0.5
    assert abs(got[0][0][0] - got[0][1][0]) < 0.5        # a horizontal opening reads vertical once turned


def _lines_plan(path, draw):
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    draw(p)
    doc.save(path)
    return open_area._sheet(str(path), 0, path.stat().st_mtime_ns, FPP)


def test_wall_pen_is_the_pen_that_pairs_not_only_the_most_common_heavy_one(tmp_path, monkeypatch):
    """No runs read: walls drawn as paired 1.2 pt faces that are under a tenth of the sheet's lines, beside a lot of light
    linework, are still the wall pen (before: no pen, no walls, every seed came back on_wall or escaped)."""
    monkeypatch.setattr(open_area, "_free_door_jambs", lambda *a, **k: [])
    open_area._sheet.cache_clear()

    def draw(p):
        for y in range(20, 580, 6):                     # dense light linework: hatch, dimensions, text frames
            p.draw_line((20, y), (780, y), width=0.24)
        for y in (100, 250, 400):                       # three walls, each two faces 4 in apart
            p.draw_line((100, y + 1.5), (700, y + 1.5), width=1.2)
            p.draw_line((100, y + 7.5), (700, y + 7.5), width=1.2)
    sh = _lines_plan(tmp_path / SHEET, draw)
    assert open_area.wall_pens(sh, FPP) == [1.2]


def test_a_heavy_face_paired_with_a_lighter_inner_line_is_wall(tmp_path, monkeypatch):
    """An existing wall drawn as one heavy line and a lighter parallel line a wall's thickness off is a wall band."""
    monkeypatch.setattr(open_area, "_free_door_jambs", lambda *a, **k: [])
    open_area._sheet.cache_clear()

    def draw(p):
        _shell(p)                                       # the wall pen (0.96, paired faces)
        p.draw_line((150, 300), (650, 300), width=WALL)   # one heavy line...
        p.draw_line((150, 306), (650, 306), width=THIN)   # ...and its lighter inner face 4 in off
    sh = _lines_plan(tmp_path / SHEET, draw)
    walls_g, _ = open_area.walls(sh, FPP)
    band = box(200, 301, 600, 305)
    assert walls_g.intersection(band).area > 0.9 * band.area


def test_a_short_light_line_beside_a_wall_face_stays_floor(tmp_path, monkeypatch):
    """A lighter line only a jamb's or counter's length along a wall face is not paired into wall."""
    monkeypatch.setattr(open_area, "_free_door_jambs", lambda *a, **k: [])
    open_area._sheet.cache_clear()

    def draw(p):
        _shell(p)
        p.draw_line((300, 118), (360, 118), width=THIN)   # 3.3 ft line 6 pt off the top wall's inner face
    sh = _lines_plan(tmp_path / SHEET, draw)
    walls_g, _ = open_area.walls(sh, FPP)
    strip = box(305, 113, 355, 117)
    assert walls_g.intersection(strip).area < 0.1 * strip.area


def test_a_small_step_between_parallel_sides_is_squared_out():
    """A 1 in step between two parallel sides (a furring line, a trim offset at a door corner): the shorter side moves onto
    the longer one's line; every side stays square and the area moves by under a square foot."""
    j = 1.0 / 12 / FPP                                   # 1 in in points
    ring = Polygon([(0, 0), (200, 0), (200, 100), (60, 100), (60, 100 + j), (0, 100 + j)])
    got = open_area.square_jogs(ring, FPP)
    assert len(got.exterior.coords) - 1 == 4
    assert abs(got.area - ring.area) * FPP * FPP < 1.0
    xs = list(got.exterior.coords)
    for a, b in zip(xs, xs[1:]):
        assert abs(a[0] - b[0]) < 1e-6 or abs(a[1] - b[1]) < 1e-6


def test_a_real_notch_and_a_large_step_are_kept():
    """A notch deeper than 2 in (a column, a stub) and a step deeper than 2 in are drawn walls: never squared out."""
    j = 1.0 / 12 / FPP
    notch = Polygon([(0, 0), (90, 0), (90, 6 * j), (110, 6 * j), (110, 0), (200, 0), (200, 100), (0, 100)])
    assert len(open_area.square_jogs(notch, FPP).exterior.coords) == len(notch.exterior.coords)
    deep = Polygon([(0, 0), (200, 0), (200, 100), (60, 100), (60, 100 + 6 * j), (0, 100 + 6 * j)])
    assert len(open_area.square_jogs(deep, FPP).exterior.coords) == len(deep.exterior.coords)


def test_a_small_v_wedge_off_a_square_side_is_cut_off():
    """An 8 in wedge poking out of a square side at an exterior corner (two short slants): no diagonals, the side runs on."""
    i = 1.0 / 12 / FPP
    ring = Polygon([(0, 0), (200, 0), (200, 100), (110, 100), (104, 100 + 5 * i), (96, 100), (0, 100)])
    got = open_area.square_jogs(ring, FPP)
    assert len(got.exterior.coords) - 1 == 4
    xs = list(got.exterior.coords)
    for a, b in zip(xs, xs[1:]):
        assert abs(a[0] - b[0]) < 1e-6 or abs(a[1] - b[1]) < 1e-6


def test_an_exterior_wall_drawn_in_a_light_pen_with_window_units_closes_the_rooms(tmp_path, monkeypatch):
    """An exterior wall drawn only as light lines (its two faces broken into window units, mullion lines between) that
    partitions run into is wall: rooms close on its inner face and run straight past the windows."""
    monkeypatch.setattr(open_area, "_free_door_jambs", lambda *a, **k: [])
    open_area._sheet.cache_clear()

    def draw(p):
        for r in ((100, 100, 700, 112), (100, 112, 112, 488), (688, 112, 700, 488)):
            _wall(p, r)                                   # three walls in the wall pen
        for x0 in range(112, 688, 48):                    # bottom wall: window units, each its own pair of light faces
            p.draw_line((x0, 488), (x0 + 48, 488), width=0.24)
            p.draw_line((x0, 500), (x0 + 48, 500), width=0.24)
            p.draw_line((x0, 488), (x0, 500), width=0.24)  # mullion
        for x in (300, 500):                              # partitions running into it
            _wall(p, (x, 112, x + 7.5, 488))
    sh = _lines_plan(tmp_path / SHEET, draw)
    walls_g, _ = open_area.walls(sh, FPP)
    band = box(150, 490, 650, 498)
    assert walls_g.intersection(band).area > 0.9 * band.area


def test_an_open_door_leaf_drawn_as_a_slanted_box_stays_floor(tmp_path, monkeypatch):
    """A door leaf drawn open at 45 degrees as a slim box in the wall pen, tied to a wall at its hinge only, is not wall
    (before: it was cut out of the floor and left a diagonal notch in the ring)."""
    monkeypatch.setattr(open_area, "_free_door_jambs", lambda *a, **k: [])
    open_area._sheet.cache_clear()
    L = 3.0 / FPP / math.sqrt(2)                          # 3 ft leaf
    t = 5.0 / 12 / FPP / math.sqrt(2)                     # drawn 5 in thick (a leaf at 1/8" drawn with a swing gap)

    def draw(p):
        _shell(p)
        h = (300.0, 112.0)
        p.draw_line(h, (h[0] + L, h[1] + L), width=WALL)
        p.draw_line((h[0] - t, h[1] + t), (h[0] + L - t, h[1] + L + t), width=WALL)
    sh = _lines_plan(tmp_path / SHEET, draw)
    walls_g, _ = open_area.walls(sh, FPP)
    mid = box(300 + L / 2 - 2, 112 + L / 2 - 2, 300 + L / 2 + 2, 112 + L / 2 + 2)
    assert walls_g.intersection(mid).area < 0.2 * mid.area
