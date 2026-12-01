"""Floor-model room edges onto the drawn linework, straight (floor_edges.py).

Pinned here, each from a live sheet (2026-10-18):
- a slanted raster edge along a storefront face goes flat onto the face, and the wobble vertices go (Office AE-102);
- a corner the model cut along a hatch line is squared when both faces run to it, never at a real angled wall;
- an edge already on a drawn line stays on it, even beside a longer line (Set G Beauty 102: the far face);
- a straight edge inside a wall, between its two faces, is a seal and stays (Office Vestibule 109);
- a dashed line is never a face (Office Work Room 111);
- where the face has an opening, the edge keeps its own line across it and steps at the jambs;
- with no line under it, an edge a hair off axis is squared at its mean; a real slant is left;
- a room whose area would move too far, or that would grow into a neighbour, is left as drawn;
- the sheet path reads the PDF's own linework;
- teeth the model bit into a floor hatch along a wall go onto the face; a real step at a column stays square
  (Office Building A206 / A213, 2026-10-27).
"""
import json
from pathlib import Path

import pytest
from shapely.geometry import Polygon

import floor_edges as F

FIX = Path(__file__).resolve().parents[2] / "scripts" / "fixtures"


def S(h=(), v=()):
    return F.Strokes(list(h), list(v))


def _area(ring):
    return Polygon(ring).area


def test_slanted_edge_goes_flat_onto_the_storefront_face_and_the_wobble_goes():
    # room 0..20 x 0..10; the bottom face is drawn at y=10.0; the model's bottom edge slants 10.17 -> 10.0 and wobbles
    st = S(h=[(0.0, 0, 20), (10.0, 0, 20)], v=[(0.0, 0, 10), (20.0, 0, 10)])
    ring = [(0, 0), (20, 0), (20, 10.0)] + [(20 - k, 10.0 + 0.17 * k / 20 + (0.03 if k % 2 else 0)) for k in range(1, 20)] + [(0, 10.17)]
    out = F.straighten_ring(ring, st)
    assert sorted(out) == sorted([(0.0, 0.0), (20.0, 0.0), (20.0, 10.0), (0.0, 10.0)])


def test_a_corner_cut_along_hatch_is_squared_only_where_both_faces_run_to_it():
    st = S(h=[(0.0, 0, 10), (10.0, 0, 10)], v=[(0.0, 0, 10), (10.0, 0, 10)])
    chamfered = [(0, 0), (10, 0), (10, 8.5), (8.5, 10), (0, 10)]
    assert sorted(F.straighten_ring(chamfered, st)) == sorted([(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)])
    # a real angled wall: the straight faces stop where the angle starts, so the diagonal stays
    angled = S(h=[(0.0, 0, 10), (10.0, 0, 8.5)], v=[(0.0, 0, 10), (10.0, 0, 8.5)])
    out = F.straighten_ring(chamfered, angled)
    assert (10.0, 8.5) in out and (8.5, 10.0) in out


def test_an_edge_on_the_near_face_stays_beside_a_longer_far_face():
    # wall faces at x=0.0 (far, full length) and x=0.25 (near, room side, 70%); the edge runs on the near face
    st = S(h=[(0.0, 0, 10), (12.0, 0, 10)], v=[(0.0, 0, 12), (0.25, 3.6, 12), (10.0, 0, 12)])
    ring = [(0.26, 0), (10, 0), (10, 12), (0.26, 12)]
    assert all(x == pytest.approx(0.25) or x == pytest.approx(10.0) for x, _y in F.straighten_ring(ring, st))


def test_a_seal_inside_a_wall_stays_on_its_own_line():
    # the top wall's faces at y=-0.54 and y=0.0 run the full width (the face line is drawn across the door); the seal
    # runs mid-wall at y=-0.37
    st = S(h=[(-0.54, -1, 9), (0.0, -1, 9), (6.0, 0, 8)], v=[(0.0, -0.4, 6), (8.0, -0.4, 6)])
    ring = [(0, -0.37), (8, -0.37), (8, 6), (0, 6)]
    out = F.straighten_ring(ring, st)
    assert {round(y, 2) for _x, y in out} == {-0.37, 6.0}


def test_a_dashed_line_is_never_a_face():
    dashes = [(0.25, 1.5 * k, 1.5 * k + 1.0) for k in range(7)]        # 1 ft dashes, 0.5 ft gaps
    st = S(h=dashes + [(10.0, 0, 10)], v=[(0.0, 0, 10), (10.0, 0, 10)])
    ring = [(0, 0), (10, 0), (10, 10), (0, 10)]
    out = F.straighten_ring(ring, st)
    assert {round(y, 2) for _x, y in out} == {0.0, 10.0}


def test_across_an_opening_in_the_face_the_edge_keeps_its_line_and_steps_at_the_jambs():
    # bottom face y=10.0 drawn 0..3 and 6..12 (a 3 ft cased opening); the model's edge is 0.3 ft out, at y=10.3
    st = S(h=[(0.0, 0, 12), (10.0, 0, 3), (10.0, 6, 12)], v=[(0.0, 0, 10), (12.0, 0, 10)])
    ring = [(0, 0), (12, 0), (12, 10.3), (0, 10.3)]
    out = F.straighten_ring(ring, st)
    assert (3.0, 10.0) in [(round(x, 3), round(y, 3)) for x, y in out]
    assert any(abs(y - 10.3) < 1e-6 and 3 <= x <= 6 for x, y in out)       # across the opening: its own line
    assert _area(out) == pytest.approx(12 * 10 + 3 * 0.3, abs=1e-6)


def test_with_no_line_a_hair_off_axis_is_squared_and_a_real_slant_is_left():
    hair = [(0, 0), (10, 0.2), (10, 10), (0, 10)]                        # 1.1 degrees
    assert {round(y, 3) for _x, y in F.straighten_ring(hair, S()) if _x == 10 or _x == 0} >= {0.1}
    slant = [(0, 0), (10, 1.2), (10, 10), (0, 10)]                       # 6.8 degrees, no stroke
    out = F.straighten_ring(slant, S())
    assert (10, 1.2) in out and (0, 0) in out


def test_a_room_that_would_move_too_far_or_into_a_neighbour_stays():
    st = S(h=[(0.0, 0, 10), (10.0, 0, 10)], v=[(0.0, 0, 10), (10.0, 0, 10)])
    room = Polygon([(0, 0), (10, 0), (10, 9.65), (0, 9.65)])
    # its bottom snaps 0.35 ft out onto y=10: fine alone ...
    new, info = F.straighten_polygon(room, st, [])
    assert info is not None and new.area == pytest.approx(100)
    # ... but not where a neighbour already floors that strip
    neighbour = Polygon([(0, 9.7), (10, 9.7), (10, 20), (0, 20)])
    same, info = F.straighten_polygon(room, st, [neighbour])
    assert info is None and same.equals(room)


def test_rows_are_rewritten_in_place_with_a_note():
    st = S(h=[(0.0, 0, 20), (10.0, 0, 20)], v=[(0.0, 0, 10), (20.0, 0, 10)])
    fx, fy = 100.0, 50.0
    ring = [(0, 0), (20, 0), (20, 10.0), (10, 10.08), (0, 10.17)]
    rows = [{"index": 3, "verts_norm": [[x / fx, y / fy] for x, y in ring], "area_sf_model": 201.0}]
    rep = F.straighten_rows(rows, st, fx, fy)
    assert rep and rep[0]["index"] == 3 and rep[0]["vertices"] == [5, 4]
    assert sorted(tuple(v) for v in rows[0]["verts_norm"]) == sorted([(0.0, 0.0), (0.2, 0.0), (0.2, 0.2), (0.0, 0.2)])
    assert "drawn linework" in rows[0]["note"]


def test_the_sheet_path_reads_the_pdfs_own_linework(tmp_path):
    import shutil
    import sheet_image
    src = tmp_path / "source"
    src.mkdir()
    shutil.copyfile(FIX / "room-plan-set.pdf", src / "room-plan-set.pdf")
    meta = sheet_image.extract_sheet_vectors(src, "room-plan-set.pdf", crop=(0, 0, .001, .001))
    W, H = meta["page_pt"]
    st = F.sheet_strokes(src, "room-plan-set.pdf", W * 0.05, H * 0.05)
    assert st is not None and len(st.h) > 0 and len(st.v) > 0
    # a ring a hair off the longest horizontal / vertical strokes on the sheet lands on them
    c, a, b = max(st.h, key=lambda s: s[2] - s[1])
    x0, x1 = a + 0.5, min(b, a + 12) - 0.5
    ring = [(x0, c + 0.06), (x1, c + 0.02), (x1, c + 6), (x0, c + 6)]
    out = F.straighten_ring(ring, st)
    assert out is not None and all(abs(y - c) < 1e-6 for x, y in out if y < c + 1)
    assert F.straighten_sheet_rows(src, "room-plan-set.pdf", [], 0.05) == []


def test_a_room_already_straight_on_its_lines_is_left_alone_and_says_nothing():
    st = S(h=[(0.0, 0, 10), (10.0, 0, 10)], v=[(0.0, 0, 10), (10.0, 0, 10)])
    rows = [{"index": 0, "verts_norm": [[0, 0], [0.1, 0], [0.1, 0.1], [0, 0.1]]}]
    assert F.straighten_rows(rows, st, 100.0, 100.0) == [] and "note" not in rows[0]


def test_an_outline_hopping_between_two_close_lines_of_one_wall_becomes_one_face():
    """Office Conference 200.05 (live 2026-10-18, owner: 'it was getting caught on the herringbone hatching'): the left
    wall is drawn as two lines 0.2 ft apart and the outline hopped between them with short diagonal connectors, 33
    vertices on a six-sided room. A real 0.35 ft column wrap on the same wall stays."""
    st = S(h=[(0.0, 0, 10), (20.0, 0, 10)], v=[(0.0, 0, 20), (0.2, 0, 20), (10.0, 0, 20), (-0.35, 12, 13)])
    ring = [(0, 0), (10, 0), (10, 20), (0.2, 20), (0.2, 16)]
    ring += [(0.0, 15.6), (0.0, 13), (-0.35, 13), (-0.35, 12), (0.0, 12), (0.0, 9), (0.2, 8.6), (0.2, 5), (0.0, 4.6)]
    out = F.straighten_ring(ring, st)
    xs_left = sorted({round(x, 2) for x, y in out if x < 1})
    assert xs_left == [-0.35, 0.0]                 # one face (the longer line) plus the column wrap; no hops left
    assert len(out) == 8                            # rectangle + the column's four corners


def test_a_hole_the_straightened_outline_now_touches_is_folded_in_and_the_row_stays_valid():
    """Office Conference 200.05 (run 3, 2026-10-18): the room carried a column cut-out next to the wall; the outline snapped
    onto the wall face and the hole touched it, so the candidate contract withheld the whole 896 SF room ("candidate
    polygon with holes is not valid"). The stored row is now checked exactly as the contract checks it."""
    from agent_runtime import candidates
    st = S(h=[(1.0, 0, 10), (11.0, 0, 10)], v=[(0.0, 1, 11), (10.0, 1, 11)])
    fx = fy = 100.0
    ring = [(0, 0.7), (10, 0.7), (10, 11), (0, 11)]                     # 0.3 ft outside the top face y=1
    hole = [(4, 1.0), (5, 1.0), (5, 2), (4, 2)]                          # a column cut-out against that face
    rows = [{"index": 1, "verts_norm": [[x / fx, y / fy] for x, y in ring],
             "holes_norm": [[[x / fx, y / fy] for x, y in hole]]}]
    rep = F.straighten_rows(rows, st, fx, fy)
    r = rows[0]
    assert rep and r["verts_norm"] != [[x / fx, y / fy] for x, y in ring]
    candidates._holes(r["verts_norm"], r["holes_norm"]) if r.get("holes_norm") else None     # raises when invalid
    assert Polygon(r["verts_norm"], r.get("holes_norm") or []).is_valid


def _teeth(x0, x1, y_face, depth=0.35, pitch=1.0):
    """The bottom edge from x1 back to x0 biting `depth` into the room every `pitch` (the model on a hex hatch)."""
    pts, x = [], x1
    while x - pitch > x0:
        pts += [(x - 0.3, y_face), (x - 0.5, y_face - depth), (x - 0.7, y_face)]
        x -= pitch
    return pts


def test_teeth_bitten_into_a_floor_hatch_go_onto_the_wall_face():
    # Office Building A206 (2026-10-27): the CPT-2 hex hatch pulled the bottom edge 3-4" off the wall face every foot; each tooth
    # is a slanted edge, so nothing locked it and the room kept 41 vertices
    st = S(h=[(0.0, 0, 12), (10.0, 0, 12), (10.5, 0, 12)], v=[(0.0, 0, 10), (12.0, 0, 10)])
    ring = [(0, 0), (12, 0), (12, 10.0)] + _teeth(0, 12, 10.0) + [(0, 10.0)]
    out = F.straighten_ring(ring, st)
    assert sorted(out) == sorted([(0.0, 0.0), (12.0, 0.0), (12.0, 10.0), (0.0, 10.0)])


def test_a_step_at_a_column_stays_square_beside_the_teeth():
    # Office Building A213: the edge runs over a column base at y=9.46 to x=5, steps down to the face at y=10.0, then bites the
    # hatch to the corner; the step stays a square step, never a slant across the column
    st = S(h=[(0.0, 0, 12), (9.46, 4, 5), (10.0, 0, 12)], v=[(0.0, 0, 10), (12.0, 0, 10), (5.0, 9.46, 10.0)])
    ring = [(0, 0), (12, 0), (12, 10.0)] + _teeth(5, 12, 10.0) + [(5.26, 10.0), (5.0, 9.46), (0, 9.46)]
    out = F.straighten_ring(ring, st)
    assert (5.0, 9.46) in out and (5.0, 10.0) in out and (12.0, 10.0) in out
    assert all(abs(y - 10.0) < 1e-6 or y <= 9.46 + 1e-6 for x, y in out if x > 5.0)


def test_a_toothed_edge_with_no_face_drawn_beside_it_stays_as_drawn():
    st = S(h=[(0.0, 0, 12)], v=[(0.0, 0, 10), (12.0, 0, 10)])
    ring = [(0, 0), (12, 0), (12, 10.0)] + _teeth(0, 12, 10.0) + [(0, 10.0)]
    out = F.straighten_ring(ring, st)
    assert out is None or any(abs(y - 9.65) < 0.01 for x, y in out)


def test_a_straightening_that_adds_corners_is_refused():
    # validation 2026-11-01, Bank A-1.0: a 108-corner room came back with 1,448 corners snapped to hatch lines
    from shapely.geometry import Polygon
    import floor_edges as F
    poly = Polygon([(0, 0), (20, 0), (20, 10), (0, 10)])
    jagged = [(0, 0)] + [(x, 0.3 * (k % 2)) for k, x in enumerate(range(1, 20))] + [(20, 0), (20, 10), (0, 10)]   # 4 -> 23 corners
    orig = F.straighten_ring
    F.straighten_ring = lambda ring, strokes, *a: jagged
    try:
        out, info = F.straighten_polygon(poly, None, [])
    finally:
        F.straighten_ring = orig
    assert info is None and out.equals(poly)


def _bank_of_doors_room():
    """A 20 x 12 room whose right wall (x = 20) is a bank of three 2'6" closet doors; the model's ring follows the swings
    drawn as short straight pieces (a flattened PDF), biting 2.5 ft into the room, and never comes back to the wall between
    the doors. The wall face is drawn with gaps for the doors (1 ft of frame between them), the other three walls fully."""
    import math
    ring = [(0, 0), (20, 0), (20, 1)]
    for d in range(3):                              # three swings, hinge at y = 1 + 3.5d
        y0 = 1 + 3.5 * d
        for k in range(1, 6):
            t = math.pi / 2 * k / 6
            ring.append((20 - 2.5 * math.sin(t), y0 + 2.5 * (1 - math.cos(t))))     # ~0.65 ft chords
        ring.append((20 - 2.5, y0 + 2.5))
        ring.append((20 - 1.4, y0 + 3.0))           # the leaf's return toward the strike side
    ring += [(20, 12), (0, 12)]
    strokes = S(h=[(0.0, 0, 20), (12.0, 0, 20)],
                v=[(0.0, 0, 12), (20.0, 0, 1), (20.0, 3.5, 4.5), (20.0, 7, 8), (20.0, 10.5, 12)])
    return ring, strokes


def test_a_ring_riding_a_bank_of_door_swings_is_laid_on_the_wall_the_doors_hang_in():
    # live 2026-11-01, Office Building #10 (tester): the boardroom's edge followed five closet doors (224 corners, 55 SF short)
    from shapely.geometry import Polygon
    import floor_edges as F
    ring, st = _bank_of_doors_room()
    out, info = F.straighten_polygon(Polygon(ring), st, [])
    assert info is not None and info["vertices"][1] <= 6
    assert out.equals(Polygon([(0, 0), (20, 0), (20, 12), (0, 12)])) or abs(out.area - 240) < 2
    assert all(abs(x - 20) < 1e-6 for x, y in out.exterior.coords if x > 15)


def test_a_bank_of_swings_with_no_face_drawn_there_stays_as_the_model_drew_it():
    from shapely.geometry import Polygon
    import floor_edges as F
    ring, _ = _bank_of_doors_room()
    st = S(h=[(0.0, 0, 20), (12.0, 0, 20)], v=[(0.0, 0, 12)])      # nothing drawn at x = 20
    out, info = F.straighten_polygon(Polygon(ring), st, [])
    assert abs(out.area - Polygon(ring).area) < 1.0


def test_a_sliver_next_door_does_not_stop_a_room_from_straightening_and_is_dropped_when_covered():
    # live 2026-11-01, Office Building #10: a 224-corner boardroom came back with 66 corners and was refused for 0.8 SF of
    # overlap with a 65 SF hatch sliver; a 14 SF sliver sat wholly inside the swing zone it took back
    import floor_edges as F
    ring, st = _bank_of_doors_room()
    fx = fy = 100.0
    rows = [{"index": 0, "verts_norm": [[x / fx, y / fy] for x, y in ring]},
            {"index": 1, "verts_norm": [[18.4 / fx, 5.2 / fy], [19.6 / fx, 5.2 / fy], [19.6 / fx, 7.4 / fy], [18.4 / fx, 7.4 / fy]]}]
    rep = F.straighten_rows(rows, st, fx, fy)
    assert any(c.get("index") == 0 and c["vertices"][1] <= 6 for c in rep)
    assert [r["index"] for r in rows] == [0] and any(c.get("index") == 1 and c.get("dropped") == "covered" for c in rep)


def test_a_hole_ring_is_straightened_like_the_outline():
    # live 2026-11-01, Togal 236: a 12-corner room carried a 532-corner hole around a hatched area; the saw-tooth the
    # person saw WAS the hole, which the straightener never touched
    import math
    from shapely.geometry import Polygon
    import floor_edges as F
    st = S(h=[(0.0, 0, 30), (20.0, 0, 30), (8.0, 8, 16), (12.0, 8, 16)], v=[(0.0, 0, 20), (30.0, 0, 20), (8.0, 8, 12), (16.0, 8, 12)])
    ring = [(0, 0), (30, 0), (30, 20), (0, 20)]
    hole = []
    for k in range(40):                                  # a toothy ring around the 8..16 x 8..12 opening
        t = k / 40
        if t < .25: x, y = 8 + 8 * (t / .25), 8 + 0.3 * (k % 2)
        elif t < .5: x, y = 16 - 0.3 * (k % 2), 8 + 4 * ((t - .25) / .25)
        elif t < .75: x, y = 16 - 8 * ((t - .5) / .25), 12 - 0.3 * (k % 2)
        else: x, y = 8 + 0.3 * (k % 2), 12 - 4 * ((t - .75) / .25)
        hole.append((x, y))
    out, info = F.straighten_polygon(Polygon(ring, [hole]), st, [])
    assert info is not None and info.get("hole_vertices") and info["hole_vertices"][1] <= 20   # 40 teeth -> a ring on the lines
    assert len(out.interiors) == 1 and abs(Polygon(out.interiors[0]).area - 32) < 2.0
