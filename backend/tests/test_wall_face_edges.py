"""Every side of a floor shape on a drawn wall face: wall_anchor.check_edges and floor_review's off_wall_faces flag.

The tracing method (wall faces, doors crossed on the wall line) is checked in code, not left to the prompt: a pending
floor shape whose side cuts across the room or runs inside a wall is flagged with its crop and, where a parallel face
lies close beside the side, the ring moved onto it (suggested_verts) for revise_proposal. Accepted shapes are the
estimator's and are never flagged; a plan placed as a picture has no lines to judge by.
"""
import pdf_fixtures as fitz
import pytest

import floor_review
import wall_anchor

W, H = 400, 300
SHEET = "plan.pdf"
UPP = 1 / 12          # ft per canvas px -> 1/6 ft per PDF point: 1 pt = 2 in
# a room with 6-in walls: inner faces (50,50)-(350,250), outer (47,47)-(353,253); a 36-in door at x 100..118 in the south wall
INNER = [(50, 50), (350, 50), (350, 250), (50, 250)]


def n(pts):
    return [[x / W, y / H] for x, y in pts]


def _make_pdf(path):
    doc = fitz.open()
    p = doc.new_page(width=W, height=H)
    line = lambda a, b: p.draw_line(fitz.Point(*a), fitz.Point(*b), width=0.96)  # noqa: E731
    line((47, 47), (353, 47)); line((50, 50), (350, 50))                          # north wall
    line((47, 47), (47, 253)); line((50, 50), (50, 250))                          # west
    line((353, 47), (353, 253)); line((350, 50), (350, 250))                      # east
    for y in (250, 253):                                                          # south, with the door gap
        line((47 if y == 253 else 50, y), (100, y)); line((118, y), (353 if y == 253 else 350, y))
    line((100, 250), (100, 253)); line((118, 250), (118, 253))                    # jambs
    for x in range(60, 350, 10):                                                  # plank hatch, hairline
        p.draw_line(fitz.Point(x, 50), fitz.Point(x, 250), width=0.24)
    doc.save(path)
    doc.close()


@pytest.fixture
def src(tmp_path):
    d = tmp_path / "source"
    d.mkdir()
    _make_pdf(d / SHEET)
    wall_anchor._strokes.cache_clear()
    return d


def test_a_ring_on_the_inner_faces_has_every_side_on_a_face(src):
    r = wall_anchor.check_edges(src, SHEET, n(INNER), UPP)
    assert r["raster"] is False and r["off_edges"] == [] and r["on_share"] >= 0.9
    assert "suggested_verts" not in r


def test_a_side_inside_the_room_is_off_and_offered_back_on_the_face(src):
    ring = n([(50, 56), (350, 56), (350, 250), (50, 250)])     # north side 12 in into the room, corners on the walls
    assert wall_anchor.check_ring(src, SHEET, ring, UPP)["ok"]  # the corner check alone passes it
    r = wall_anchor.check_edges(src, SHEET, ring, UPP)
    (off,) = r["off_edges"]
    assert off["index"] == 0 and off["length_ft"] == 50.0 and off["snap_in"] == 12.0
    fixed = r["suggested_verts"]
    assert fixed[0] == pytest.approx([50 / W, 50 / H], abs=1e-4) and fixed[1] == pytest.approx([350 / W, 50 / H], abs=1e-4)
    assert all(a == pytest.approx(b, abs=1e-5) for a, b in zip(fixed[2:], ring[2:]))
    assert wall_anchor.check_edges(src, SHEET, fixed, UPP)["off_edges"] == []


def test_a_door_crossed_on_the_wall_line_is_an_opening_not_an_off_side(src):
    ring = n([(50, 50), (350, 50), (350, 250), (118, 250), (118, 251.5), (100, 251.5), (100, 250), (50, 250)])
    r = wall_anchor.check_edges(src, SHEET, ring, UPP)
    assert r["off_edges"] == [] and 4 in r["openings"]


def test_a_side_on_the_wall_centerline_is_not_on_a_face(src):
    ring = n([(50, 48.5), (350, 48.5), (350, 250), (50, 250)])
    r = wall_anchor.check_edges(src, SHEET, ring, UPP)
    assert [e["index"] for e in r["off_edges"]] == [0]


def _shape(sid, pts, reviewed=False):
    return {"id": sid, "sheet_id": SHEET, "measure_role": "floor_area", "verts_norm": n(pts), "label": sid,
            "origin": {"reviewed": reviewed}}


def test_the_review_flags_pending_shapes_off_the_faces_with_their_fix(src):
    bad = [(50, 56), (350, 56), (350, 250), (50, 250)]
    shapes = [_shape("good", INNER), _shape("bad", bad), _shape("inked", bad, reviewed=True)]
    flag = floor_review.wall_face_flag(src, SHEET, shapes, UPP, 1.0)
    assert flag["kind"] == "off_wall_faces" and flag["shape_ids"] == ["bad"] and flag["kind"] in floor_review.ACTIONABLE
    (row,) = flag["shapes"]
    assert row["suggested_verts"][0] == pytest.approx([50 / W, 50 / H], abs=1e-4)
    x0, y0, x1, y1 = row["crop"]
    assert x0 < 50 / W and y1 > 250 / H and "revise_proposal" in flag["why"]
    assert floor_review.wall_face_flag(src, SHEET, [_shape("good", INNER)], UPP, 1.0) is None
    assert floor_review.wall_face_flag(src, SHEET, shapes, 0, 1.0) is None          # no scale: nothing to judge by
    assert floor_review.wall_face_flag(src, SHEET, shapes, UPP, 1.0, skip={"bad"}) is None


def test_the_flag_can_be_turned_off(src, monkeypatch):
    monkeypatch.setattr(floor_review, "WALL_FACE_REVIEW", False)
    assert floor_review.wall_face_flag(src, SHEET, [_shape("bad", [(50, 56), (350, 56), (350, 250), (50, 250)])],
                                       UPP, 1.0) is None


def test_the_floor_review_next_step_names_the_fix():
    import main
    assert "off_wall_faces" in main.REVIEW_NEXT and "suggested_verts" in main.REVIEW_NEXT
    assert "off_wall_faces" in main.floor_review_kinds()
