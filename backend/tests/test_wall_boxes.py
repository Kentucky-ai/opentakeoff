"""wall_boxes — the heavy-stroke room-box tier, with the punch list's 1a/1b
fixes pinned:

  1a. a freestanding heavy figure (service counter at wall weight) never
      supplies a box edge — its island network is demoted;
  1b. two rooms sharing a wall each box to THEIR OWN face, not the merged line.
"""
from conftest import private_fixture
import wall_boxes as W


def _payload(seg_list, widths, page_pt=(1000.0, 800.0), ft_per_pt=0.1):
    segs = []
    for (x0, y0, x1, y1) in seg_list:
        segs += [x0, y0, x1, y1]
    return {"segs": segs, "widths": widths, "flags": [0] * len(widths),
            "page_pt": list(page_pt), "ft_per_pt": ft_per_pt}


# page 1000x800 pt at 0.1 ft/pt → 100 ft x 80 ft; norm units: x*100 ft, y*80 ft
FX, FY = 100.0, 80.0


def _room_walls():
    """A 20x16-ft room: interior faces at x .2/.4, y .2/.4 — each wall drawn as
    TWO parallel heavy faces 0.4 ft apart, meeting at the corners."""
    t_x, t_y = 0.004, 0.005          # 0.4 ft wall thickness in norm units
    walls = []
    for x in (0.2, 0.2 - t_x, 0.4, 0.4 + t_x):
        walls.append((x, 0.2 - t_y, x, 0.4 + t_y))
    for y in (0.2, 0.2 - t_y, 0.4, 0.4 + t_y):
        walls.append((0.2 - t_x, y, 0.4 + t_x, y))
    return walls


def test_boxes_a_simple_room_to_its_interior_faces():
    walls = _room_walls()
    res = W.trace_box([_payload(walls, [1.0] * len(walls))], [0.3, 0.3])
    assert res["status"] == "ok"
    (l, t), (r, _), (_, b) = res["verts_norm"][0], res["verts_norm"][1], res["verts_norm"][2]
    assert abs(l - 0.2) < 1e-6 and abs(r - 0.4) < 1e-6
    assert abs(t - 0.2) < 1e-6 and abs(b - 0.4) < 1e-6
    assert res["box_ft"] == [20.0, 16.0]


def test_1a_freestanding_counter_is_demoted():
    """A U-shaped counter at wall weight inside the room must not clip the box
    (a live SALES room lost 200 SF to the counter's vertical leg)."""
    walls = _room_walls()
    counter = [(0.30, 0.25, 0.30, 0.35),      # vertical leg the seed would hit first
               (0.30, 0.25, 0.34, 0.25),
               (0.30, 0.35, 0.34, 0.35)]
    segs = walls + counter
    res = W.trace_box([_payload(segs, [1.0] * len(segs))], [0.25, 0.30])
    assert res["status"] == "ok"
    assert res["demoted"] == 3
    assert abs(res["verts_norm"][1][0] - 0.4) < 1e-6, \
        "the east edge is the far WALL, not the counter"


def test_1b_shared_wall_hands_each_side_its_face():
    """Two rooms flanking one wall: the merged detection line must not put both
    floors on the same coordinate (the kitchen hatched over the wall)."""
    t_x, t_y = 0.004, 0.005
    segs = []
    # outer envelope 0.1..0.7 x 0.2..0.4 (heavy, doubled faces omitted for brevity —
    # single faces still classify as heavy walls)
    segs += [(0.1, 0.2 - t_y, 0.7, 0.2 - t_y), (0.1, 0.2, 0.7, 0.2),
             (0.1, 0.4, 0.7, 0.4), (0.1, 0.4 + t_y, 0.7, 0.4 + t_y),
             (0.1 - t_x, 0.2 - t_y, 0.1 - t_x, 0.4 + t_y), (0.1, 0.2, 0.1, 0.4),
             (0.7, 0.2, 0.7, 0.4), (0.7 + t_x, 0.2 - t_y, 0.7 + t_x, 0.4 + t_y)]
    # the shared wall at x .4: west face .398, east face .402 — within merge tol
    segs += [(0.398, 0.2, 0.398, 0.4), (0.402, 0.2, 0.402, 0.4)]
    widths = [1.0] * len(segs)
    west = W.trace_box([_payload(segs, widths)], [0.25, 0.3])
    east = W.trace_box([_payload(segs, widths)], [0.55, 0.3])
    assert west["status"] == east["status"] == "ok"
    assert abs(west["verts_norm"][1][0] - 0.398) < 1e-6, "west room ends at the WEST face"
    assert abs(east["verts_norm"][0][0] - 0.402) < 1e-6, "east room starts at the EAST face"


def test_door_gap_is_bridged():
    walls = [w for w in _room_walls()]
    # split the north wall's inner face around a 3.5-ft door: remove and re-add in two runs
    walls.remove((0.2 - 0.004, 0.2, 0.4 + 0.004, 0.2))
    walls += [(0.2 - 0.004, 0.2, 0.28, 0.2), (0.315, 0.2, 0.4 + 0.004, 0.2)]
    res = W.trace_box([_payload(walls, [1.0] * len(walls))], [0.3, 0.3])
    assert res["status"] == "ok"
    assert abs(res["verts_norm"][0][1] - 0.2) < 1e-3, "the gapped wall still bounds the room"


def test_open_side_refuses():
    walls = [w for w in _room_walls() if abs(w[1] - w[3]) > 1e-9 or w[1] < 0.3]  # drop south wall
    res = W.trace_box([_payload(walls, [1.0] * len(walls))], [0.3, 0.3])
    assert res["status"] == "open"


def test_plank_hatch_is_ignored():
    """0.48-pt plank hatch (short thin lines, self-paired but crowded) supplies
    no faces; the heavy walls still box."""
    walls = _room_walls()
    hatch = []
    for i in range(30):
        y = 0.21 + i * 0.006
        hatch.append((0.21, y, 0.26, y))      # ~5 ft courses, thin
    segs = walls + hatch
    widths = [1.0] * len(walls) + [0.48] * len(hatch)
    res = W.trace_box([_payload(segs, widths)], [0.3, 0.3])
    assert res["status"] == "ok"
    assert abs(res["verts_norm"][0][1] - 0.2) < 1e-6, "hatch never becomes a wall"


def test_long_thin_envelope_survives_pairing():
    """The exterior envelope drawn THIN: two long parallel thin faces a
    wall-thickness apart are walls; an unpaired long thin leader is not."""
    fy_wall = [(0.5, 0.1, 0.5, 0.9), (0.504, 0.1, 0.504, 0.9)]   # 64 ft, paired
    leader = [(0.62, 0.1, 0.62, 0.9)]                            # no partner
    segs = fy_wall + leader
    V, H, Vt, Ht = W.classify(_payload(segs, [0.4] * 3)["segs"], [0.4] * 3, [0, 0, 0], FX, FY)
    kept = W.paired(Vt, FY, FX)
    cs = sorted(f.c for f in kept)
    assert cs == [0.5, 0.504]


def test_no_scale_refuses():
    res = W.trace_box([_payload(_room_walls(), [1.0] * 8, ft_per_pt=0.0)], [0.3, 0.3])
    assert res["status"] == "no_scale"


# ── ring_wall_runs: derive-base's wall-hugging ─────────────────────────────────


def _ml(c, lo, hi):
    return W.MergedLine(c, lo, hi, [W.Face(c, lo, hi)])


def test_ring_edge_along_a_wall_is_kept_and_one_across_a_passage_drops():
    # square room 0.2..0.4 (20x16 ft), walls on three sides; the EAST edge has
    # no wall — an open passage. FX/FY as in the fixtures above.
    ring = [[0.2, 0.2], [0.4, 0.2], [0.4, 0.4], [0.2, 0.4]]
    mv = [_ml(0.2, 0.15, 0.45)]                      # west wall only
    mh = [_ml(0.2, 0.15, 0.45), _ml(0.4, 0.15, 0.45)]  # north + south
    out = W.ring_wall_runs(ring, mv, mh, FX, FY)
    assert out is not None
    assert len(out["runs"]) == 1, "three consecutive backed edges chain into ONE run"
    assert round(out["skipped_lf"], 1) == 16.0, "the open-passage edge is dropped"
    assert round(out["kept_lf"], 1) == 20.0 + 16.0 + 20.0
    # the run walks south wall → west wall → north wall without a break
    assert out["runs"][0][0] == [0.4, 0.2] or len(out["runs"][0]) == 4


def test_a_wall_detected_in_pieces_still_backs_the_edge():
    # retest 2026-11-21: Bunk #1's corridor wall read as three pieces (45 %, 41 %, 14 % of the edge, a door between);
    # no single piece covered half, so the whole 23.5 LF edge lost its base. The pieces together back it.
    ring = [[0.2, 0.2], [0.4, 0.2], [0.4, 0.4], [0.2, 0.4]]
    mv = [_ml(0.2, 0.15, 0.45), _ml(0.4, 0.15, 0.45)]
    mh = [_ml(0.2, 0.15, 0.45), _ml(0.4, 0.2, 0.29), _ml(0.4, 0.30, 0.372), _ml(0.4, 0.372, 0.4)]   # south wall in pieces
    out = W.ring_wall_runs(ring, mv, mh, FX, FY)
    assert round(out["skipped_lf"], 1) == 0.0


def test_two_gaps_make_two_runs():
    ring = [[0.2, 0.2], [0.4, 0.2], [0.4, 0.4], [0.2, 0.4]]
    mv = [_ml(0.2, 0.15, 0.45), _ml(0.4, 0.15, 0.45)]   # west + east walls
    mh = []                                              # no north/south walls
    out = W.ring_wall_runs(ring, mv, mh, FX, FY)
    assert len(out["runs"]) == 2
    assert round(out["kept_lf"], 1) == 32.0 and round(out["skipped_lf"], 1) == 40.0


def test_diagonal_and_jog_edges_are_never_dropped():
    # a ring with a diagonal edge and a sub-foot jog: both assumed walls
    ring = [[0.2, 0.2], [0.4, 0.25], [0.4, 0.4], [0.398, 0.4], [0.2, 0.4]]
    out = W.ring_wall_runs(ring, [_ml(0.2, 0.1, 0.5)], [_ml(0.4, 0.1, 0.5)], FX, FY)
    assert out is not None
    assert out["skipped_lf"] < 21.0   # only the unbacked top edge drops


def test_no_backed_edge_reads_as_cannot_answer():
    ring = [[0.2, 0.2], [0.4, 0.2], [0.4, 0.4], [0.2, 0.4]]
    assert W.ring_wall_runs(ring, [], [], FX, FY) is None


def test_room_side_face_ignores_merged_centreline_and_unrelated_wall_piece():
    wall = W.MergedLine(.4, .2, .6, [W.Face(.398, .2, .6), W.Face(.4, .2, .6),
                                    W.Face(.402, .2, .6), W.Face(.397, .2, .25)])
    assert W._side_face(wall, .25, .3) == .398
    assert W._side_face(wall, .55, .3) == .402


def test_real_set04_classroom_123_uses_both_interior_partition_faces():
    from pathlib import Path
    import pytest
    import main
    import sheet_image
    source = Path(__file__).parent / 'fixtures' / 'campaign'
    sheet = 'set04-a102.pdf'
    private_fixture(source / sheet)
    width, height, _ = sheet_image.sheet_page_pt(source, sheet)
    ft_per_pt = 4 / 27  # source's published 3/32 inch = one foot
    result = main._wall_trace(source, sheet, [.610, .480], ft_per_pt,
                              [width * ft_per_pt, height * ft_per_pt], 'boxes')
    assert result['status'] == 'ok'
    left, top = result['verts_norm'][0]
    right, bottom = result['verts_norm'][2]
    # Independently read original grey partition edges, not a target area.
    assert left == pytest.approx(.56429350, abs=2e-6)
    assert right == pytest.approx(.64209176, abs=2e-6)
    assert top == pytest.approx(.41534180, abs=2e-6)
    assert bottom == pytest.approx(.50957109, abs=2e-6)
    assert top > .414038  # prior candidate was inside the north wall


def test_short_attached_unpaired_separator_offers_source_derived_retry_without_changing_ring():
    walls=_room_walls()+[(.25,.195,.25,.385)]
    result=W.trace_box([_payload(walls,[1.0]*len(walls))],[.3,.3])
    assert result['status']=='ok' and result['verts_norm'][0][0]==.25
    hints=result['boundary_retry_seeds']
    assert hints and hints[0]['side']=='left'
    seed=hints[0]['seed_norm']
    assert seed[0]==.3 and .385+W.ROW_TOL_FT/FY<seed[1]<.4
    retry=W.trace_box([_payload(walls,[1.0]*len(walls))],seed)
    assert retry['verts_norm']==[[.2,.2],[.4,.2],[.4,.4],[.2,.4]]
    assert retry['boundary_retry_seeds']==[]


def test_true_paired_partition_ending_in_opening_is_not_an_annotation_hint():
    walls=_room_walls()+[(.25,.195,.25,.385),(.246,.195,.246,.385)]
    result=W.trace_box([_payload(walls,[1.0]*len(walls))],[.3,.3])
    assert result['verts_norm'][0][0]==.25
    assert not result['boundary_retry_seeds']


def test_an_isolated_jog_between_two_openings_is_no_base_run():
    # live 2026-10-19, Office A801: a 0.4 ft jamb face left alone between two unbacked stretches became a 0.5 LF base
    # stub beside every door; the walls' own runs stay whole
    ring = [[0.2, 0.2], [0.3, 0.2], [0.3, 0.205], [0.4, 0.205], [0.4, 0.4], [0.2, 0.4]]
    out = W.ring_wall_runs(ring, [_ml(0.2, 0.15, 0.45), _ml(0.4, 0.15, 0.45)], [_ml(0.4, 0.15, 0.45)], FX, FY)
    assert len(out["runs"]) == 1 and len(out["runs"][0]) == 4          # east, north, west in one run; no stub
    assert round(out["kept_lf"], 1) == round(15.6 + 20.0 + 16.0, 1)
