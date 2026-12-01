"""revision_compare.py — the behaviours OpenTakeoff's revision tests pin (line identity either direction, a moved wall
as one modified region, alignment, the raster fallback, frame alignment, one-to-one never-guess sheet pairing, shapes
crossing changed ink flagged and the rest carried intact), written for Premium's implementation; plus Premium's own:
the two-point similarity align, runs and counts flagged, the cluster at scale, merged raster regions."""
import math

import pytest

import revision_compare as rc


# ── line diff ─────────────────────────────────────────────────────

def test_canonical_preserves_order_or_swaps():
    assert rc.canonical(10, 20, 30, 40) == (10, 20, 30, 40)
    assert rc.canonical(30, 40, 10, 20) == (10, 20, 30, 40)
    assert rc.canonical(10, 50, 10, 20) == (10, 20, 10, 50)


def test_segments_match_within_tolerance_either_direction():
    s1 = (100, 100, 200, 100)
    assert rc.segments_match(s1, (100.4, 99.8, 200.2, 100.1), 0.5)
    assert rc.segments_match(s1, (200.2, 100.1, 100.4, 99.8), 0.5)
    assert not rc.segments_match(s1, (110, 100, 200, 100), 0.5)


SQUARE = [(0, 0, 100, 0), (100, 0, 100, 100), (100, 100, 0, 100), (0, 100, 0, 0)]


def test_identical_drawings_have_nothing_changed():
    d = rc.diff_vector(SQUARE, SQUARE)
    assert d["method"] == "vector"
    assert (d["stats"]["removed_count"], d["stats"]["added_count"], d["stats"]["unchanged_count"]) == (0, 0, 4)
    assert d["regions"] == []


def test_a_moved_wall_is_one_modified_region():
    incoming = [SQUARE[0], (120, 0, 120, 100), SQUARE[2], SQUARE[3]]
    d = rc.diff_vector(SQUARE, incoming)
    assert (d["stats"]["unchanged_count"], d["stats"]["removed_count"], d["stats"]["added_count"]) == (3, 1, 1)
    assert len(d["regions"]) == 1
    r = d["regions"][0]
    assert r["type"] == "modified"
    assert r["bounds"][0] <= 100 and r["bounds"][2] >= 120


def test_alignment_offset_applies_to_incoming():
    base, inc = [(10, 10, 50, 10)], [(15, 20, 55, 20)]
    d = rc.diff_vector(base, inc)
    assert (d["stats"]["unchanged_count"], d["stats"]["removed_count"], d["stats"]["added_count"]) == (0, 1, 1)
    d = rc.diff_vector(base, inc, {"dx": -5, "dy": -10})
    assert (d["stats"]["unchanged_count"], d["stats"]["removed_count"], d["stats"]["added_count"]) == (1, 0, 0)


def test_raster_detects_a_changed_pixel_cluster():
    w = h = 64
    base = bytearray([255] * (w * h))
    inc = bytearray(base)
    for x in range(10, 21):
        inc[10 * w + x] = 0
    d = rc.diff_raster(bytes(base), bytes(inc), w, h, dpi=150, threshold=30, min_blob=2)
    assert d["method"] == "raster" and d["dpi"] == 150
    assert d["stats"]["changed_pixels"] == 11
    assert d["regions"] and d["regions"][0]["bounds"][0] <= 10 and d["regions"][0]["bounds"][2] >= 20


# ── alignment ───────────────────────────────────────────────────────

def test_segments_extent():
    e = rc.segments_extent([(10, 20, 100, 20), (100, 20, 100, 200)])
    assert (e["minX"], e["minY"], e["maxX"], e["maxY"], e["width"], e["height"]) == (10, 20, 100, 200, 90, 180)


def test_prominent_lines_drop_short_and_diagonal():
    hz, vt = rc.prominent_orthogonal_lines([(0, 50, 300, 50), (50, 0, 50, 350), (0, 0, 50, 0), (0, 0, 300, 300)], 200)
    assert hz == [(0, 50, 300, 50)] and vt == [(50, 0, 50, 350)]


def test_auto_align_finds_a_shifted_frame():
    base = [(100, 100, 800, 100), (800, 100, 800, 600), (800, 600, 100, 600), (100, 600, 100, 100)]
    inc = [(a + 20, b + 15, c + 20, d + 15) for a, b, c, d in base]
    al = rc.auto_align(base, inc, 1000, 1000)
    assert al["confidence"] >= 0.8 and (al["dx"], al["dy"]) == (-20, -15)


def test_manual_one_point_is_an_exact_translation():
    al = rc.manual_one_point((150, 200), (162, 195))
    assert (al["dx"], al["dy"], al["method"], al["confidence"]) == (-12, 5, "manual", 1.0)


# ── pairing and carry ────────────────────────────────────────────────────────

def test_normalize_sheet_number():
    assert rc.normalize_sheet_number(" a101 ") == "A101"
    assert rc.normalize_sheet_number("A- 102") == "A102"     # Premium folds the dash too (sheet_index.norm_sheet_no)
    assert rc.normalize_sheet_number("A1.01") != rc.normalize_sheet_number("A101")
    assert rc.normalize_sheet_number(None) == ""


def test_match_is_one_to_one_and_never_guesses_unread_sheets():
    base = [{"key": "p1.pdf", "sheet_no": "A101"}, {"key": "p1.pdf#2", "sheet_no": "A102"},
            {"key": "p1.pdf#3", "sheet_no": "A103"}, {"key": "p1.pdf#4", "sheet_no": None}]
    inc = [{"key": "p2.pdf", "sheet_no": "A101"}, {"key": "p2.pdf#2", "sheet_no": "A102"},
           {"key": "p2.pdf#3", "sheet_no": "A104"}]
    r = rc.match_sheet_sets(base, inc)
    assert [m["sheet_no"] for m in r["matched"]] == ["A101", "A102"]
    assert {s["key"] for s in r["unmatched_base"]} == {"p1.pdf#3", "p1.pdf#4"}
    assert [s["sheet_no"] for s in r["unmatched_incoming"]] == ["A104"]


def test_duplicate_numbers_are_ambiguous_not_guessed():
    r = rc.match_sheet_sets([{"key": "p1.pdf", "sheet_no": "A101"}, {"key": "p1.pdf#2", "sheet_no": "A101"}],
                            [{"key": "p2.pdf", "sheet_no": "A101"}])
    assert r["matched"] == [] and r["ambiguous"][0]["sheet_no"] == "A101"


REGION = {"id": "crg-1", "type": "modified", "bounds": [250, 250, 350, 350],
          "hull": [[250, 250], [350, 250], [350, 350], [250, 350]], "segment_count": 5}


def _room(sid, x0, y0, x1, y1, **kw):
    return {"id": sid, "sheet_id": "base.pdf", "condition_id": "c1", "measure_role": "floor_area",
            "verts_norm": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], "origin": {"method": "manual", "reviewed": True}, **kw}


def test_carry_flags_shapes_crossing_changed_ink_and_keeps_the_rest():
    shapes = [_room("shp-room-1", .1, .1, .3, .3), _room("shp-room-2", .6, .6, .8, .8)]
    r = rc.carry_shapes(shapes, "base.pdf", "rev2.pdf", [REGION], rc.identity(), (1000, 1000), (1000, 1000))
    assert (len(r["carried"]), r["flagged"], r["clean"]) == (2, 1, 1)
    by = {it["shape"]["id"]: it for it in r["carried"]}
    assert by["shp-room-1"]["copy"]["sheet_id"] == "rev2.pdf"
    assert [h["id"] for h in by["shp-room-1"]["hits"]] == ["crg-1"]
    assert by["shp-room-2"]["hits"] == [] and by["shp-room-2"]["copy"]["verts_norm"] == shapes[1]["verts_norm"]
    assert shapes[0]["sheet_id"] == "base.pdf"     # the carry never edits the original


# ── Premium additions ────────────────────────────────────────────────────────

def test_runs_and_counts_crossing_a_change_are_flagged_too():
    run = {"id": "base-run", "sheet_id": "base.pdf", "measure_role": "linear", "verts_norm": [[.2, .3], [.4, .3]]}
    count = {"id": "outlet", "sheet_id": "base.pdf", "measure_role": "count", "verts_norm": [[.3, .3]]}
    far = {"id": "far", "sheet_id": "base.pdf", "measure_role": "count", "verts_norm": [[.9, .9]]}
    r = rc.carry_shapes([run, count, far], "base.pdf", "rev2.pdf", [REGION], rc.identity(), (1000, 1000), (1000, 1000))
    assert {it["shape"]["id"]: bool(it["hits"]) for it in r["carried"]} == {"base-run": True, "outlet": True, "far": False}


def test_a_room_enclosing_a_new_wall_is_flagged():
    big = _room("big", .1, .1, .9, .9)
    r = rc.carry_shapes([big], "base.pdf", "rev2.pdf", [REGION], rc.identity(), (1000, 1000), (1000, 1000))
    assert r["flagged"] == 1


def test_pending_suggestions_are_not_carried():
    s = _room("p", .1, .1, .3, .3)
    s["origin"]["reviewed"] = False
    r = rc.carry_shapes([s], "base.pdf", "rev2.pdf", [], rc.identity(), (1000, 1000), (1000, 1000))
    assert r["carried"] == [] and r["skipped"][0]["id"] == "p"


def test_two_point_align_recovers_scale_rotation_and_translation():
    truth = {"dx": 40.0, "dy": -25.0, "scale": 1.25, "rotation": 1.5}
    inc = [(100.0, 100.0), (900.0, 650.0)]
    base = [rc.apply(truth, *p) for p in inc]
    al = rc.manual_two_point(base, inc)
    for k in ("dx", "dy", "scale", "rotation"):
        assert al[k] == pytest.approx(truth[k], abs=1e-6)
    x, y = rc.invert(al, *rc.apply(al, 333.0, 444.0))
    assert (x, y) == pytest.approx((333.0, 444.0))
    with pytest.raises(ValueError):
        rc.manual_two_point([(1, 1), (1, 1)], [(2, 2), (3, 3)])


def test_carry_moves_vertices_through_the_alignment_into_the_new_page_frame():
    al = {"dx": -20.0, "dy": -10.0}            # incoming + (dx, dy) = base
    s = _room("r", .1, .1, .2, .2)
    r = rc.carry_shapes([s], "base.pdf", "rev2.pdf", [], al, (1000, 1000), (2000, 1000))
    v = r["carried"][0]["copy"]["verts_norm"][0]
    assert v == pytest.approx([(100 + 20) / 2000, (100 + 10) / 1000])


def test_cluster_stays_fast_and_groups_by_distance():
    far_groups = []
    for g in range(40):
        ox = g * 500
        far_groups += [((ox + i * 2.0, 0.0, ox + i * 2.0, 20.0), "added") for i in range(100)]
    regs = rc.cluster(far_groups)
    assert len(regs) == 40 and all(r["segment_count"] == 100 for r in regs)


def test_raster_merges_adjacent_bins_into_one_region():
    w = h = 128
    base = bytes([255] * (w * h))
    inc = bytearray(base)
    for x in range(10, 110):                     # a 100-px line crosses four 32-px bins
        inc[40 * w + x] = 0
    d = rc.diff_raster(base, bytes(inc), w, h, min_blob=2)
    assert len(d["regions"]) == 1 and d["regions"][0]["segment_count"] == 100


def test_alignment_must_be_finite_and_positive():
    with pytest.raises(ValueError):
        rc.normalize_alignment({"scale": 0})
    with pytest.raises(ValueError):
        rc.normalize_alignment({"dx": math.inf})


def test_a_wall_re_split_into_two_lines_is_not_a_change():
    base = [(0, 0, 200, 0)]
    inc = [(0, 0, 120, 0), (120, 0, 200, 0)]
    d = rc.diff_vector(base, inc)
    assert (d["stats"]["removed_count"], d["stats"]["added_count"]) == (0, 0) and d["regions"] == []
    raw = rc.diff_vector(base, inc, cover=False)            # endpoint identity alone calls it a change
    assert raw["stats"]["removed_count"] == 1 and raw["stats"]["added_count"] == 2


def test_an_outline_redrawn_half_a_point_over_is_not_a_change_but_a_moved_wall_still_is():
    base = [(0, 0, 100, 0), (100, 0, 100, 100)]
    inc = [(0, 1.0, 100, 1.0), (130, 0, 130, 100)]          # same line 1 px over; the wall moved 30 px
    d = rc.diff_vector(base, inc)
    assert d["stats"]["removed_count"] == 1 and d["stats"]["added_count"] == 1
    assert d["removed"][0][0] == 100 and d["added"][0][0] == 130


def test_refine_alignment_recovers_a_sub_pixel_offset():
    import random
    random.seed(4)
    base = [(x, y, x + random.choice((0, 40)), y + random.choice((0, 40))) for x in range(0, 2000, 37) for y in range(0, 1200, 41)]
    inc = [(a + 3.5, b - 1.5, c + 3.5, d - 1.5) for a, b, c, d in base]   # the truth: dx = -3.5, dy = +1.5
    al = rc.refine_alignment(base, inc, {"dx": -2.0, "dy": 0.0})         # a frame read 1.5 px off
    assert (al["dx"], al["dy"]) == pytest.approx((-3.5, 1.5)) and al["refined"] is True
    assert rc.refine_alignment(base, inc, {"dx": -3.5, "dy": 1.5})["refined"] is False


# ── partial cover: a line re-issued longer or shorter is a change only where it differs ─────────

def test_an_extended_wall_run_changes_only_its_extension():
    base = [(0, 0, 400, 0)]
    inc = [(0, 0, 600, 0)]                       # the same wall, drawn 200 px longer
    d = rc.diff_vector(base, inc)
    assert d["stats"]["removed_count"] == 0 and d["stats"]["added_count"] == 1
    assert [round(v) for v in d["added"][0]] == [400, 0, 600, 0]            # only the new stretch
    assert len(d["regions"]) == 1 and d["regions"][0]["bounds"] == [400.0, 0.0, 600.0, 0.0]
    # the part both issues draw is drawn as unchanged, so the overlay greys it
    assert any(round(s[0]) == 0 and round(s[2]) == 400 for s in d["unchanged"])


def test_a_shortened_wall_run_changes_only_what_was_removed():
    d = rc.diff_vector([(0, 0, 600, 0)], [(0, 0, 400, 0)])
    assert d["stats"]["added_count"] == 0 and d["stats"]["removed_count"] == 1
    assert [round(v) for v in d["removed"][0]] == [400, 0, 600, 0]


def test_a_gap_cut_in_the_middle_of_a_run_is_the_only_change():
    base = [(0, 0, 600, 0)]
    inc = [(0, 0, 250, 0), (350, 0, 600, 0)]     # a 100 px opening cut in the wall
    d = rc.diff_vector(base, inc)
    assert d["stats"]["added_count"] == 0 and d["stats"]["removed_count"] == 1
    assert [round(v) for v in d["removed"][0]] == [250, 0, 350, 0]


def test_a_run_re_cut_by_a_couple_of_pixels_is_not_a_change():
    d = rc.diff_vector([(0, 0, 400, 0)], [(0, 0, 402, 0)])                  # 2 px: under MIN_PIECE_PX
    assert d["regions"] == [] and d["stats"]["added_count"] == 0 and d["stats"]["removed_count"] == 0


def test_a_parallel_line_beside_the_old_one_is_still_a_change():
    d = rc.diff_vector([(0, 0, 400, 0)], [(0, 20, 400, 20)])                # moved 20 px: nothing collinear
    assert (d["stats"]["removed_count"], d["stats"]["added_count"]) == (1, 1)


def test_the_rooms_along_an_extended_run_are_clear_of_its_region():
    base = [(0, 0, 900, 0), (0, 300, 900, 300), (0, 0, 0, 300), (900, 0, 900, 300)]
    inc = [(0, 0, 1000, 0), (0, 300, 1000, 300), (0, 0, 0, 300), (1000, 0, 1000, 300)]   # east wall moved 100 px
    regions = rc.diff_vector(base, inc)["regions"]
    assert len(regions) == 1 and regions[0]["bounds"][0] >= 900.0
    room = {"id": "r", "measure_role": "floor_area",
            "verts_norm": [[0.02, 0.1], [0.3, 0.1], [0.3, 0.9], [0.02, 0.9]]}
    assert rc.regions_hit(room, regions, 1000.0, 300.0) == []


# ── raster: scans ──────────────────────────────────────────────────────────

def _page(w, h, lines, shift=(0, 0)):
    buf = bytearray([255] * (w * h))
    for (x0, y0, x1, y1) in lines:
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                xx, yy = x + shift[0], y + shift[1]
                if 0 <= xx < w and 0 <= yy < h:
                    buf[yy * w + xx] = 0
    return bytes(buf)


def test_estimate_shift_finds_a_re_scanned_offset():
    w, h = 400, 300
    lines = [(40, 40, 300, 41), (40, 40, 41, 200), (300, 40, 301, 200), (40, 200, 300, 201), (120, 90, 180, 91)]
    base = _page(w, h, lines)
    inc = _page(w, h, lines, shift=(-7, 5))     # the later scan sits 7 left, 5 down
    assert rc.estimate_shift(base, inc, w, h) == (7, -5)
    assert rc.estimate_shift(base, base, w, h) == (0, 0)


def test_a_shifted_scan_compares_clean_once_aligned_and_flags_only_the_real_change():
    w, h = 400, 300
    lines = [(40, 40, 300, 41), (40, 40, 41, 200), (300, 40, 301, 200), (40, 200, 300, 201)]
    base = _page(w, h, lines)
    inc = _page(w, h, lines + [(150, 100, 200, 101)], shift=(-7, 5))        # plus one new line
    sx, sy = rc.estimate_shift(base, inc, w, h)
    aligned = _page(w, h, lines + [(150, 100, 200, 101)], shift=(-7 + sx, 5 + sy))
    d = rc.diff_raster(base, aligned, w, h, min_blob=2)
    assert len(d["regions"]) == 1
    x0, y0, x1, y1 = d["regions"][0]["bounds"]
    assert x0 <= 150 and x1 >= 200 and y0 <= 100 <= y1
    # at zero offset the whole frame is "changed": that is what a scan pair looked like before the correlation
    raw = rc.diff_raster(base, inc, w, h, min_blob=2)
    assert raw["stats"]["changed_pixels"] > 5 * d["stats"]["changed_pixels"]


def test_raster_ignores_ink_nudged_by_one_pixel_but_not_a_new_line():
    w = h = 64
    base = _page(w, h, [(10, 20, 50, 21)])
    nudged = _page(w, h, [(10, 21, 50, 22)])                  # same line, one pixel lower (anti-aliasing / re-plot)
    assert rc.diff_raster(base, nudged, w, h, min_blob=1)["stats"]["changed_pixels"] == 0
    added = _page(w, h, [(10, 20, 50, 21), (10, 40, 50, 41)])
    assert rc.diff_raster(base, added, w, h, min_blob=1)["stats"]["changed_pixels"] > 0


# ── a hand-picked two-point alignment settles on the linework ───────────────────────────────────

def _plan_lines():
    import random
    rnd = random.Random(3)
    segs = [(200 + i * 120, 200, 200 + i * 120, 2600) for i in range(30)] + [(200, 200 + j * 130, 3700, 200 + j * 130) for j in range(20)]
    for _ in range(60):
        x, y = rnd.uniform(300, 3500), rnd.uniform(300, 2400)
        segs.append((x, y, x + rnd.uniform(20, 200), y + rnd.uniform(-100, 100)))
    return segs


@pytest.mark.parametrize("pick", [{"dx": 3.0, "dy": -2.5, "scale": 1.9963, "rotation": 0.09},
                                  {"dx": -4.0, "dy": 5.0, "scale": 2.004, "rotation": -0.12}])
def test_two_points_clicked_a_pixel_or_two_off_still_line_a_half_size_replot_up(pick):
    base = _plan_lines()
    inc = [tuple(v / 2 for v in s) for s in base]                           # the same sheet plotted at half size
    raw = rc.diff_vector(base, inc, {**pick, "method": "manual_two_point"})
    assert raw["stats"]["removed_count"] > 0.5 * len(base)                  # as picked: the whole sheet is "changed"
    al = rc.refine_similarity(base, inc, {**pick, "method": "manual_two_point"})
    assert al["refined"] is True and al["method"] == "manual_two_point"
    assert (al["scale"], al["rotation"]) == pytest.approx((2.0, 0.0), abs=0.001)
    assert al["dx"] == pytest.approx(0.0, abs=0.5) and al["dy"] == pytest.approx(0.0, abs=0.5)
    d = rc.diff_vector(base, inc, al)
    assert d["stats"]["removed_count"] == 0 and d["stats"]["added_count"] == 0 and d["regions"] == []


def test_refining_never_moves_a_good_alignment_or_chases_real_changes():
    base = _plan_lines()
    inc = [s for s in base]
    inc.remove(base[3])                                         # one line removed in the re-issue
    inc.append((1000.0, 1000.0, 1400.0, 1005.0))                # and one added
    good = rc.normalize_alignment({"method": "manual_two_point"})
    al = rc.refine_similarity(base, inc, good)
    assert al.get("refined") is not True or abs(al["scale"] - 1) < 1e-3 and abs(al["dx"]) < 0.5
    d = rc.diff_vector(base, inc, al)
    assert (d["stats"]["removed_count"], d["stats"]["added_count"]) == (1, 1)
