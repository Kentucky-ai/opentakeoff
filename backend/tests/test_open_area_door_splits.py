"""Open areas split at every drawn door when the Plan Indexer placed no door leaves (open_area._free_door_jambs).

Live 2026-12-04 (multifamily unit plan, no Indexer wall/door read): with no leaves no door was closed, so one trace took
in the whole unit (bath, MECH, closets, the PATIO and the storage room off it) as a single ring of slits around the wall
bands. The rules pinned here (synthetic plan at 1/4" = 1'-0", 18 pt per foot):
- the open-source door reader's jamb line closes the door, moved from the face it is drawn on to the wall centreline,
  so the two rooms meet in the doorway;
- threshold lines across a door gap do not turn it into a window (solid wall);
- a sidelight beside the door is run straight past, so the room cannot leak through it;
- a skewed jamb line is squared to the wall; short cut corners between square sides are squared back;
- an area that IS a patio / balcony is never proposed.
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
PART = (300.0, 307.5)                  # the partition between the two rooms: faces y 300 / 307.5, centreline 303.75
DOOR = (380.0, 434.0)                  # 3 ft door opening in it
SIDELIGHT = (434.0, 470.0)             # 2 ft fixed glass beside the door


@pytest.fixture(autouse=True)
def no_indexer_read(monkeypatch):
    """The live case: no placed walls or doors for the page; its words from the page's own text layer."""
    monkeypatch.setattr(served_reading, "placed", lambda *a, **k: None)
    monkeypatch.setattr(served_reading, "native_words", free_reading.native_words)
    open_area._sheet.cache_clear()
    yield
    open_area._sheet.cache_clear()


def _wall(p, rect):
    p.draw_rect(rect, width=WALL, color=(0, 0, 0), fill=(1, 1, 1))


def _plan(path, sidelight=False, thresholds=True):
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    _wall(p, (100, 100, 700, 112))
    _wall(p, (100, 488, 700, 500))
    _wall(p, (100, 112, 112, 488))
    _wall(p, (688, 112, 700, 488))
    right = SIDELIGHT[1] if sidelight else DOOR[1]
    _wall(p, (112, PART[0], DOOR[0], PART[1]))
    _wall(p, (right, PART[0], 688, PART[1]))
    if thresholds:                     # a threshold / door frame drawn across the gap
        for y in (301.5, 306.0):
            p.draw_line((DOOR[0], y), (DOOR[1], y), width=THIN)
    if sidelight:                      # glass and frame lines along the sidelight
        for y in (302.0, 303.75, 305.5):
            p.draw_line((SIDELIGHT[0], y), (SIDELIGHT[1], y), width=THIN)
    p.insert_text((250, 200), "BATHRM", fontsize=8)
    p.insert_text((250, 400), "LIVING", fontsize=8)
    doc.save(path)


@pytest.fixture
def jamb_on_face(monkeypatch):
    """The free door reader's line for the door, drawn on the partition's upper face (as the reader draws it)."""
    monkeypatch.setattr(open_area, "_free_door_jambs", lambda path, page_no, W, H, fpp: [((DOOR[0], PART[0]), (DOOR[1], PART[0]))])
    open_area._sheet.cache_clear()
    yield
    open_area._sheet.cache_clear()


def _poly(r):
    return Polygon([(x * W, y * H) for x, y in r["verts_norm"]])


def test_rooms_split_at_a_door_on_the_wall_centreline_without_indexer_leaves(tmp_path, jamb_on_face):
    path = tmp_path / SHEET
    _plan(path)
    mid = sum(PART) / 2
    living = open_area.trace(path, SHEET, FPP, seed_norm=[250 / W, 400 / H])
    bath = open_area.trace(path, SHEET, FPP, seed_norm=[250 / W, 200 / H])
    assert living["status"] == bath["status"] == "ok", (living, bath)
    assert "BATHRM" not in living["labels_inside"] and "LIVING" not in bath["labels_inside"]
    assert any(o["kind"] == "door" for o in living["openings_crossed"])
    want_living = box(112, PART[1], 688, 488).union(box(DOOR[0], mid, DOOR[1], PART[1]))
    want_bath = box(112, 112, 688, PART[0]).union(box(DOOR[0], PART[0], DOOR[1], mid))
    for got, want in ((_poly(living), want_living), (_poly(bath), want_bath)):
        assert got.symmetric_difference(want).area * FPP * FPP < 0.5, got.symmetric_difference(want).area * FPP * FPP
    # the two rooms meet in the doorway: nothing of the opening is left to neither room
    gap = box(DOOR[0] + 2, PART[0], DOOR[1] - 2, PART[1]).difference(_poly(living)).difference(_poly(bath))
    assert gap.area * FPP * FPP < 0.1


def test_without_the_door_read_the_two_rooms_run_together(tmp_path, monkeypatch):
    monkeypatch.setattr(open_area, "_free_door_jambs", lambda *a, **k: [])
    open_area._sheet.cache_clear()
    path = tmp_path / SHEET
    _plan(path, thresholds=False)
    r = open_area.trace(path, SHEET, FPP, seed_norm=[250 / W, 400 / H])
    open_area._sheet.cache_clear()
    assert r["status"] == "ok" and {"BATHRM", "LIVING"} <= set(r["labels_inside"])


def test_a_sidelight_beside_the_door_is_run_past_not_leaked_through(tmp_path, jamb_on_face):
    path = tmp_path / SHEET
    _plan(path, sidelight=True)
    r = open_area.trace(path, SHEET, FPP, seed_norm=[250 / W, 400 / H])
    assert r["status"] == "ok" and "BATHRM" not in r["labels_inside"], r.get("labels_inside")


@pytest.mark.parametrize("words", [["PATIO"], ["TYP", "PATIO"], ["BALCONY"]])
def test_an_area_that_is_a_patio_or_balcony_is_never_proposed(tmp_path, monkeypatch, words):
    monkeypatch.setattr(open_area, "_free_door_jambs", lambda *a, **k: [])
    open_area._sheet.cache_clear()
    doc = fitz.Document()
    p = doc.new_page(width=W, height=H)
    for r in ((100, 100, 700, 112), (100, 488, 700, 500), (100, 112, 112, 488), (688, 112, 700, 488)):
        _wall(p, r)
    for i, w in enumerate(words):
        p.insert_text((380, 300 + 12 * i), w, fontsize=10)
    path = tmp_path / SHEET
    doc.save(path)
    r = open_area.trace(path, SHEET, FPP, seed_norm=[0.3, 0.3])
    open_area._sheet.cache_clear()
    assert r["status"] == "ok" and "not floor" in r["check"] and words[-1] in r["check"], r.get("check")


def test_a_skewed_jamb_line_is_squared_to_the_wall_and_an_angled_door_is_left():
    walls = box(0, 0, 10, 100)
    a, b = open_area._square_jamb((10, 10), (10 + 40 * math.tan(math.radians(14)), 50), walls)
    assert a[0] == b[0] == 10                                  # 14 deg off: squared, through the end on the wall
    a2, b2 = (10, 10), (50, 50)
    assert open_area._square_jamb(a2, b2, walls) == (a2, b2)   # 45 deg: a door in an angled wall stays as read


def test_a_short_cut_corner_between_square_sides_is_squared_back():
    fpp = FPP
    cut = Polygon([(0, 0), (200, 0), (200, 96), (196, 100), (0, 100)])        # a 4 pt (5 in) chamfer at one corner
    sq = open_area.square_chamfers(cut, Polygon(), fpp)
    assert sq.equals(box(0, 0, 200, 100)), list(sq.exterior.coords)
    # the square corner would run into a wall there: the corner is cut the other way, still square
    wall = box(198, 98, 260, 160)
    sq2 = open_area.square_chamfers(cut, wall, fpp)
    edges = list(zip(sq2.exterior.coords[:-1], sq2.exterior.coords[1:]))
    assert all(abs(p[0] - q[0]) < 1e-6 or abs(p[1] - q[1]) < 1e-6 for p, q in edges), edges
    # a long slanted wall is a real wall: left alone
    slant = Polygon([(0, 0), (200, 0), (200, 40), (140, 100), (0, 100)])
    assert open_area.square_chamfers(slant, Polygon(), fpp).equals(slant)
