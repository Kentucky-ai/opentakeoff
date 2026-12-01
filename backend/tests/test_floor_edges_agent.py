"""floor_edges on an AGENT's own rings (main._straighten_agent_floors, agent=True).

Bench 2026-11-20 (evals/mcp-workflow-bench): every agent ring went through the floor-model cleanup, which put a
single-line 3 pt wall's ring on the stroke centreline (+1.67%) and straightened door-jamb notches the estimator drew
(Porterville PANTRY 4.50 -> 4.15 SF, CL. 12.90 -> 12.44 SF). Pinned here, from the estimator references:

1. a ring whose every edge already sits on the linework is left exactly as drawn;
2. when cleanup does run, an edge locked onto a stroke sits on its room-side FACE, never its centreline;
3. corners on drawn lines (jamb notches, real offsets) survive simplification; only off-line wobble goes;
4. hatch teeth are still removed, and every change is still reported.
"""
from conftest import private_fixture
import json
from pathlib import Path

import pytest

import floor_edges as fe

ROOT = Path(__file__).resolve().parents[2]
SETS = ROOT / "evals" / "mcp-workflow-bench" / "plan-set"


def _shoelace(pts):
    return abs(sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))) / 2


def _sheet(set_name, sheet_id):
    private_fixture(SETS / set_name / "reference.json")     # the bench's real plan sheets: private repository only
    ref = json.loads((SETS / set_name / "reference.json").read_text())
    W = ref["source"]["pdf_points"]["width"] * 2
    H = ref["source"]["pdf_points"]["height"] * 2
    f = ref["scale"]["feet_per_image_px"]
    fx, fy = W * f, H * f
    strokes = fe.sheet_strokes(SETS / set_name, sheet_id, fx, fy)
    if strokes is None:
        pytest.skip("the PDF reader is not available here")
    return ref, W, H, f, fx, fy, strokes


@pytest.mark.parametrize("set_name,sheet_id,labels", [
    ("porterville", "porterville-adu-a1-101.pdf#1", ["PANTRY", "CL."]),
    ("control", "sample-plan.pdf#1", ["OFFICE 101", "BREAK 103"]),
])
def test_an_agent_ring_on_the_linework_is_left_exactly_as_drawn(set_name, sheet_id, labels):
    ref, W, H, f, fx, fy, strokes = _sheet(set_name, sheet_id)
    rooms = [r for r in ref["rooms"] if r["label"] in labels]
    assert len(rooms) == len(labels)
    rows = [{"index": i, "verts_norm": [[x / W, y / H] for x, y in r["verts_px"]]} for i, r in enumerate(rooms)]
    before = json.loads(json.dumps(rows))
    assert fe.straighten_rows(rows, strokes, fx, fy, agent=True) == []
    assert rows == before
    for r in rooms:
        assert fe.on_linework([(x * f, y * f) for x, y in r["verts_px"]], strokes), r["label"]


def test_every_bench_reference_ring_is_on_the_linework():
    for set_name, sheet_id in (("control", "sample-plan.pdf#1"), ("stcloud", "sample-finish-plan.pdf#1"),
                               ("roseburg", "va-roseburg-a03a.pdf#1"), ("porterville", "porterville-adu-a1-101.pdf#1")):
        ref, W, H, f, fx, fy, strokes = _sheet(set_name, sheet_id)
        for r in ref["rooms"]:
            assert fe.on_linework([(x * f, y * f) for x, y in r["verts_px"]], strokes), (set_name, r["label"])


def test_the_floor_model_path_is_unchanged_by_the_agent_rule():
    # the same PANTRY ring through the model-room cleanup (agent=False) is still straightened as before
    ref, W, H, f, fx, fy, strokes = _sheet("porterville", "porterville-adu-a1-101.pdf#1")
    room = next(r for r in ref["rooms"] if r["label"] == "PANTRY")
    rows = [{"index": 0, "verts_norm": [[x / W, y / H] for x, y in room["verts_px"]]}]
    assert fe.straighten_rows(rows, strokes, fx, fy) != []


# ── synthetic: a 3 pt single-line wall (0.1 ft per pt → 0.3 ft wide) around a 10 x 8 ft room ──────────────────────
W_FT = 0.3


def _single_line_walls():
    h = [(2.0, 1.0, 13.0), (10.0, 1.0, 13.0)]
    v = [(2.0, 1.0, 11.0), (12.0, 1.0, 11.0)]
    widths = {("H", 2.0): W_FT, ("H", 10.0): W_FT, ("V", 2.0): W_FT, ("V", 12.0): W_FT}
    return fe.Strokes(h, v, widths)


def test_cleanup_puts_an_edge_on_the_room_side_face_not_the_centreline():
    strokes = _single_line_walls()
    # drawn 0.3 ft inside the walls' centrelines: off the lines (more than ON_FT), so the cleanup runs
    ring = [(2.3, 2.3), (11.7, 2.3), (11.7, 9.7), (2.3, 9.7)]
    assert not fe.on_linework(ring, strokes)
    new = fe.straighten_ring(ring, strokes, agent=True)
    xs = sorted({round(x, 6) for x, _ in new})
    ys = sorted({round(y, 6) for _, y in new})
    assert xs == [2.15, 11.85] and ys == [2.15, 9.85]          # the faces, half of 0.3 ft in from each centreline
    # the model path keeps the centreline (its outlines and published candidates are pinned to it)
    model = fe.straighten_ring(ring, strokes)
    assert sorted({round(x, 6) for x, _ in model}) == [2.0, 12.0]


def test_a_ring_on_a_single_line_wall_face_counts_as_on_the_line():
    strokes = _single_line_walls()
    ring = [(2.15, 2.15), (11.85, 2.15), (11.85, 9.85), (2.15, 9.85)]   # on the room-side faces
    assert fe.on_linework(ring, strokes)


def test_cleanup_keeps_a_jamb_notch_and_drops_only_off_line_wobble():
    # a wall at x=12 with a door between y=4 and y=7; the jambs are drawn short lines across the wall (x 12..12.4)
    h = [(2.0, 1.0, 13.0), (10.0, 1.0, 13.0), (4.0, 12.0, 12.4), (7.0, 12.0, 12.4)]
    v = [(2.0, 1.0, 11.0), (12.0, 1.0, 4.0), (12.0, 7.0, 11.0)]
    strokes = fe.Strokes(h, v)
    ring = [(2.0, 2.0), (12.0, 2.0), (12.0, 4.0), (12.2, 4.0), (12.2, 7.0), (12.0, 7.0), (12.0, 10.0),
            (7.0, 10.0), (6.0, 9.92), (2.0, 10.0)]                  # (6, 9.92) is a wobble on no line
    new = fe.straighten_ring(ring, strokes, agent=True)
    assert new is not None
    pts = {(round(x, 3), round(y, 3)) for x, y in new}
    assert {(12.0, 4.0), (12.2, 4.0), (12.2, 7.0), (12.0, 7.0)} <= pts       # the notch survives
    assert (6.0, 9.92) not in pts                                           # the wobble does not
    assert abs(_shoelace(new) - (10 * 8 + 0.2 * 3)) < 1e-6


def test_hatch_teeth_are_not_on_the_line():
    strokes = fe.Strokes([(2.0, 2, 14), (12.0, 2, 14)], [(2.0, 2, 12), (14.0, 2, 12)])
    ring = [(2, 2), (14, 2), (14, 12), (13.7, 12), (13.5, 11.65), (13.3, 12), (2, 12)]
    assert not fe.on_linework(ring, strokes)


# ── rings an agent traced off the wall lines are flagged for review, with about how far off they are ──────────────────
def _double_walls():
    # a 10 x 8 ft room inside double-line walls 0.5 ft thick: room faces at x=2, 12 / y=2, 10; far faces 0.5 ft out
    h = [(2.0, 1.5, 12.5), (1.5, 1.0, 13.0), (10.0, 1.5, 12.5), (10.5, 1.0, 13.0)]
    v = [(2.0, 1.5, 10.5), (1.5, 1.0, 11.0), (12.0, 1.5, 10.5), (12.5, 1.0, 11.0)]
    return fe.Strokes(h, v)


def _rows(ring, fx=20.0, fy=15.0):
    return [{"index": 0, "verts_norm": [[x / fx, y / fy] for x, y in ring]}], fx, fy


def test_a_ring_on_the_room_faces_is_not_flagged():
    rows, fx, fy = _rows([(2, 2), (12, 2), (12, 10), (2, 10)])
    assert fe.straighten_rows(rows, _double_walls(), fx, fy, agent=True) == []


def test_a_ring_traced_inside_the_room_is_flagged_with_how_far_off():
    rows, fx, fy = _rows([(2.25, 2.25), (11.75, 2.25), (11.75, 9.75), (2.25, 9.75)])     # 3 in short of every face
    report = fe.straighten_rows(rows, _double_walls(), fx, fy, agent=True)
    flag = next(r for r in report if "review" in r)
    assert flag["index"] == 0 and flag["off_in"] == 3.0
    assert "traced off the wall line by about 3 in" in flag["review"] and "check it" in flag["review"]


def test_an_edge_on_a_walls_far_face_is_not_on_the_line_for_an_agent():
    walls = _double_walls()
    room = (7.0, 6.0)
    assert fe._edge_covered(walls, (2, 1.5), (12, 1.5))                                 # the model-room reading
    assert not fe._edge_covered(walls, (2, 1.5), (12, 1.5), fe.AGENT_ON_FT, room)        # far face: no
    assert fe._edge_covered(walls, (2, 2), (12, 2), fe.AGENT_ON_FT, room)                # room face: yes
    # Known limit: a whole ring on the far faces still has its corners ON lines, which on_linework accepts for a square
    # edge (door seals need that rule). None of the 100 proxy rings hit it (agent_snap_proxy.py: 100/100 flagged).


def test_a_ring_past_a_thick_single_lines_centre_is_flagged():
    strokes = _single_line_walls()                                                     # 0.3 ft wide, centres at 2 / 12
    outside = [(1.9, 1.9), (12.1, 1.9), (12.1, 10.1), (1.9, 10.1)]                      # 0.1 ft past each centre
    assert not fe.on_linework(outside, strokes, fe.AGENT_ON_FT, True)
    assert fe.on_linework([(2.15, 2.15), (11.85, 2.15), (11.85, 9.85), (2.15, 9.85)], strokes, fe.AGENT_ON_FT, True)


def test_off_line_in_estimates_the_offset():
    assert fe.off_line_in([(2.25, 2.25), (11.75, 2.25), (11.75, 9.75), (2.25, 9.75)], _double_walls()) == 3.0
    assert fe.off_line_in([(30, 30), (31, 30), (31, 31), (30, 31)], _double_walls()) is None
