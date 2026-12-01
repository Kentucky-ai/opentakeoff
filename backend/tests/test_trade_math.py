# SPDX-License-Identifier: AGPL-3.0-only
# Copyright 2026 Kentucky AI and the OpenTakeoff contributors. Ported from Kentucky-ai/opentakeoff (7e3986b);
# see THIRD-PARTY-NOTICES.md.
"""Trade-suite math (suites/trade_math.py): the open-source unit tests ported (web/test/suiteMath.test.ts, every expected
number worked by hand there), and the known-answer replay: the open-source app's own outputs for the same inputs
(tests/fixtures/oss_trade_math_known_answers.json, scripts/oss_known_answers/generate_trade_math.mjs)."""
import json
import math
from pathlib import Path

import pytest

from suites import trade_math as m

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "oss_trade_math_known_answers.json").read_text())


def near(a, b, eps=0.01):
    assert abs(a - b) <= eps, f"{a} ≈ {b}"


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def same(got, want, path="$"):
    """The open-source JSON output equals ours: numbers within float dust, every key, nothing extra."""
    if isinstance(want, dict):
        assert isinstance(got, dict), f"{path}: {got!r} is not an object"
        assert set(got) == set(want), f"{path}: keys {sorted(set(got) ^ set(want))} differ"
        for k in want:
            same(got[k], want[k], f"{path}.{k}")
    elif isinstance(want, list):
        got = list(got)
        assert len(got) == len(want), f"{path}: {len(got)} items, open source has {len(want)}"
        for i, (g, w) in enumerate(zip(got, want)):
            same(g if not isinstance(g, tuple) else list(g), w, f"{path}[{i}]")
    elif isinstance(want, bool) or want is None or isinstance(want, str):
        assert got == want, f"{path}: {got!r} != open source {want!r}"
    else:
        assert not isinstance(got, bool) and abs(float(got) - float(want)) <= 1e-9 * max(1.0, abs(want)), \
            f"{path}: {got!r} != open source {want!r}"


# ── known answers: the same inputs give the open-source numbers ─────────────

@pytest.mark.parametrize("case", FIXTURE["cases"]["parsePitch"], ids=lambda c: repr(c["raw"]))
def test_known_answer_parse_pitch(case):
    same(m.parse_pitch(case["raw"]), case["out"])


@pytest.mark.parametrize("case", FIXTURE["cases"]["roofQuantities"])
def test_known_answer_roof(case):
    same(m.roof_quantities(**case["inp"]), case["out"])


@pytest.mark.parametrize("case", FIXTURE["cases"]["sidingQuantities"])
def test_known_answer_siding(case):
    same(m.siding_quantities(**case["inp"]), case["out"])


@pytest.mark.parametrize("case", FIXTURE["cases"]["soffitQuantities"])
def test_known_answer_soffit(case):
    same(m.soffit_quantities(**case["inp"]), case["out"])


@pytest.mark.parametrize("case", FIXTURE["cases"]["ceilingQuantities"])
def test_known_answer_ceiling(case):
    same(m.ceiling_quantities(**case["inp"]), case["out"])


@pytest.mark.parametrize("case", FIXTURE["cases"]["parseCeilingModule"], ids=lambda c: c["text"])
def test_known_answer_ceiling_module(case):
    same(m.parse_ceiling_module(case["text"], case["metric"]), case["out"])


@pytest.mark.parametrize("case", FIXTURE["cases"]["glazingOpening"])
def test_known_answer_glazing(case):
    same(m.glazing_opening(**case["inp"]), case["out"])


@pytest.mark.parametrize("case", FIXTURE["cases"]["electricalRollup"])
def test_known_answer_electrical(case):
    same(m.electrical_rollup(**case["inp"]), case["out"])


@pytest.mark.parametrize("case", FIXTURE["cases"]["plumbingRollup"])
def test_known_answer_plumbing(case):
    same(m.plumbing_rollup(**case["inp"]), case["out"])


def test_rounding_is_javascripts_half_up_not_bankers():
    assert m.r2(0.125) == 0.13 and m.r2(0.135) == 0.14 and m.r2(2.675 + 1e-12) == 2.68
    assert m.r2(-1.005) == math.floor(-100.5 + 0.5) / 100


# ── the open-source unit tests, ported ─────────────────────────────────────

def test_parse_pitch_reads_what_roof_plans_print_and_refuses_the_rest():
    assert m.parse_pitch("6/12") == 6
    assert m.parse_pitch("4:12") == 4
    assert m.parse_pitch("8 in 12") == 8
    assert m.parse_pitch("6in12") == 6
    assert m.parse_pitch("0.25in12") == 0.25
    assert m.parse_pitch(7) == 7
    assert m.parse_pitch("2") == 2
    assert m.parse_pitch(0) == 0 and m.parse_pitch("0") == 0
    assert m.parse_pitch("1/4 per ft") == 0.25
    assert m.parse_pitch('1/4" per foot') == 0.25
    assert m.parse_pitch("2%") == 0.24
    assert m.parse_pitch("22.5 deg") == 4.971
    assert m.parse_pitch("22.5°") == 4.971
    assert m.parse_pitch("1:48") == 0.25
    assert m.parse_pitch("1/4:12") == 0.25
    for bad in ("flat", "1/4", "steep", -2, 50, "90 deg", True, None, [6]):
        assert m.parse_pitch(bad) is None, bad


def test_slope_and_hip_factors():
    near(m.slope_factor(6), math.sqrt(1.25), 1e-9)
    near(m.hip_valley_factor(6), math.sqrt(1.125), 1e-9)
    near(m.slope_factor(0), 1, 1e-12)
    near(m.slope_factor(12), math.sqrt(2), 1e-9)


def test_roof_1000_sf_plan_at_6_12_with_hips_and_valleys():
    q = m.roof_quantities(6, 1000, {"eave": 100, "rake": 40, "ridge": 30, "hip": 20, "valley": 10}, ice_water={"eave_ft": 3})
    near(q["sloped_sf"], 1118.03)
    near(q["squares"], 11.18)
    assert q["waste_pct"] == 15 and "allowance" in q["waste_source"]
    near(q["squares_with_waste"], 12.86)
    near(q["edges_true_lf"]["rake"], 44.72)
    near(q["edges_true_lf"]["hip"], 21.21)
    near(q["edges_true_lf"]["valley"], 10.61)
    near(q["drip_edge_lf"], 144.72)
    near(q["starter_lf"], 100)
    near(q["ridge_cap_lf"], 51.21)
    near(q["ice_water_sf"], 300)
    assert any("valleys" in s for s in q["not_figured"])


def test_roof_gable_takes_10_percent_and_a_stated_waste_wins():
    edges = {"eave": 50, "rake": 20, "ridge": 25, "hip": 0, "valley": 0}
    assert m.roof_quantities(4, 500, edges)["waste_pct"] == 10
    q = m.roof_quantities(4, 500, edges, waste_pct=7)
    assert q["waste_pct"] == 7 and q["waste_source"] == "stated"


def test_bottom_edges_finds_the_lowest_horizontal_edge():
    gable = [(0, 18), (0, 10), (10, 0), (20, 10), (20, 18)]
    assert m.bottom_edges(gable) == [((20, 18), (0, 18))]


def test_starter_runs_cut_out_a_door_on_the_wall_bottom():
    runs = m.starter_runs(rect(0, 0, 30, 10), [rect(10, 3, 13, 10)], 0.5)
    assert sorted(abs(b[0] - a[0]) for a, b in runs) == [10, 17]


def test_starter_runs_skip_a_bottom_lying_on_another_wall():
    wall = rect(10, 0, 40, 10)
    gable = [(10, 0), (40, 0), (25, -7.5)]
    assert m.starter_runs(gable, [], 0.5, [wall]) == []
    runs = m.starter_runs(wall, [], 0.5, [gable])
    assert len(runs) == 1
    near(abs(runs[0][1][0] - runs[0][0][0]), 30)


def test_starter_runs_drop_stubs_shorter_than_tol_and_keep_longer_ones():
    wall = rect(10, 0, 40, 10)
    assert m.starter_runs([(9.7, 0.1), (40.4, -0.1), (25, -7.5)], [], 0.5, [wall]) == []
    stubs = m.starter_runs([(8, 0), (42, 0), (25, -7.5)], [], 0.5, [wall])
    assert len(stubs) == 2
    for a, b in stubs:
        near(abs(b[0] - a[0]), 2)


def test_siding_overlapping_walls_with_bottoms_on_one_line_do_not_cancel():
    q = m.siding_quantities([{"id": "w30", "ring": rect(0, 0, 30, 10), "sheet": "A"},
                             {"id": "w10", "ring": rect(10, 5, 20, 10), "sheet": "A"}], [])
    by = {w["id"]: w for w in q["walls"]}
    assert by["w30"]["starter_lf"] == 30 and by["w10"]["starter_lf"] == 10
    near(q["starter_lf"], 40)


def test_siding_gable_as_its_own_shape_or_one_polygon_gives_the_same_numbers():
    two = m.siding_quantities([{"id": "wall", "ring": rect(10, 10, 40, 20), "sheet": "A"},
                               {"id": "gable", "ring": [(10, 10), (40, 10), (25, 2.5)], "sheet": "A"}], [],
                              exposure_in=4, piece_length_ft=12)
    near(two["gross_sf"], 412.5)
    near(two["starter_lf"], 30)
    one = m.siding_quantities([{"id": "wpg", "ring": [(10, 20), (40, 20), (40, 10), (25, 2.5), (10, 10)], "sheet": "A"}], [],
                              exposure_in=4, piece_length_ft=12)
    near(one["gross_sf"], 412.5)
    near(one["starter_lf"], 30)
    assert one["pieces"] == two["pieces"]
    split = m.siding_quantities([{"id": "fl1", "ring": rect(0, 10, 30, 20), "sheet": "A"},
                                 {"id": "fl2", "ring": rect(0, 0, 30, 10), "sheet": "A"}], [])
    near(split["starter_lf"], 30)


def test_siding_one_wall_a_window_a_door():
    q = m.siding_quantities([{"id": "w", "ring": rect(0, 0, 30, 10), "sheet": "A"}],
                            [{"id": "win", "ring": rect(20, 3, 23, 7), "sides": 4, "sheet": "A"},
                             {"id": "door", "ring": rect(10, 3, 13, 10), "sides": 3, "sheet": "A"}],
                            outside_corner_lf=20, exposure_in=8, piece_length_ft=12)
    near(q["gross_sf"], 300)
    near(q["openings_sf"], 33)
    near(q["net_sf"], 267)
    near(q["opening_trim_lf"], 31)
    near(q["starter_lf"], 27)
    near(q["order_sf"], 293.7)
    assert q["pieces"] == 37
    near(q["outside_corner_lf"], 20)


def test_soffit_eave_and_rake_soffit_corners_fascia_intake_vent():
    q = m.soffit_quantities(100, 40, 12, rake_overhang_in=6, pitch=6, outside_corners=4,
                            vent={"attic_sf": 1500, "ratio": 150, "nfa_in2_per_lf": 9})
    near(q["eave_soffit_sf"], 100)
    near(q["rake_soffit_sf"], 22.36)
    near(q["corner_sf"], 4)
    near(q["soffit_sf"], 126.36)
    near(q["fascia_lf"], 144.72)
    near(q["vent"]["required_nfa_in2"], 1440)
    near(q["vent"]["intake_nfa_in2"], 720)
    near(q["vent"]["vented_soffit_lf"], 80)
    assert q["not_figured"] == []


def test_glazing_12_by_8_storefront_3_bays_2_rows_2_inch_sightlines():
    o = m.glazing_opening("f", rect(0, 0, 12, 8), 3, 2, 2, 2)
    assert o["rectangular"] is True and o["lites"] == 6
    near(o["glass_sf"], 85)
    near(o["vertical_mullion_lf"], 16)
    near(o["horizontal_mullion_lf"], 12)
    near(o["sealant_lf"], 80)
    assert len(o["mullions"]) == 3 and o["mullions"][0] == [[4, 0], [4, 8]]


def test_electrical_wire_couplings_straps_boxes_whips():
    q = m.electrical_rollup([{"tag": "E-BR", "conduit_lf": 100, "conductors": 3, "sets": 1, "slack_pct": 10}],
                            [{"tag": "E-DUP", "ea": 12}], [{"tag": "E-FIX-A", "ea": 8, "whip_ft": 6}], 10, 8)
    near(q["runs"][0]["wire_lf"], 330)
    assert q["runs"][0]["couplings"] == 10 and q["runs"][0]["straps"] == 13
    assert q["totals"]["boxes"] == 12
    near(q["totals"]["whip_lf"], 48)


def test_plumbing_schedule_check_carries_the_plan_count_and_names_every_difference():
    q = m.plumbing_rollup(
        [{"tag": "P-CW-3/4", "lf": 95, "hanger_every_ft": 8, "fittings_per_100_lf": 5, "insulate": True},
         {"tag": "P-SAN-4", "lf": 40}],
        [{"tag": "P-WC1", "counted": 4, "schedule_qty": 4}, {"tag": "P-LAV1", "counted": 3, "schedule_qty": 4},
         {"tag": "P-MOP", "counted": 0, "schedule_qty": 2}, {"tag": "P-DF", "counted": 1}])
    assert [(x["tag"], x["status"], x["carried"]) for x in q["fixtures"]] == [
        ("P-WC1", "match", 4), ("P-LAV1", "mismatch", 3), ("P-MOP", "not_tagged", 2), ("P-DF", "no_schedule_qty", 1)]
    assert len(q["needs_you"]) == 2 and q["totals"]["fixtures"] == 10
    assert q["pipes"][0]["hangers"] == 12 and q["pipes"][0]["fittings_allowance"] == 5
    near(q["pipes"][0]["insulation_lf"], 95)
    assert any(s.startswith("P-SAN-4") for s in q["not_figured"])


def test_ceiling_20_by_30_room_in_2_by_2_tile():
    q = m.ceiling_quantities(600, 100, 2, 2, hanger_spacing_ft=4)
    assert q["tiles"] == 150 and q["wall_angle_lf"] == 100
    near(q["main_spacing_ft"], 4)
    near(q["main_runner_lf"], 150)
    assert q["main_runners"] == 13 and q["cross_tees_long"] == 75 and q["cross_tees_short"] == 75
    near((q["main_runner_lf"] + q["cross_tees_long"] * q["cross_tee_long_ft"]
          + q["cross_tees_short"] * q["cross_tee_short_ft"]) / 600, 1)
    assert q["hangers"] == 38 and q["waste_pct"] == 10 and "allowance" in q["waste_source"]
    assert q["tiles_order"] == 165
    assert len(q["not_figured"]) == 2
    assert any(s.startswith("border tiles") for s in q["not_figured"])
    assert any("seismic" in s for s in q["not_figured"])


def test_ceiling_2_by_4_module_rounding_up_missing_hanger_spacing():
    q = m.ceiling_quantities(600, 100, 2, 4, waste_pct=5, main_piece_ft=10)
    assert q["tiles"] == 75 and q["main_runners"] == 15 and q["cross_tees_long"] == 75 and q["cross_tees_short"] == 0
    near(q["main_spacing_ft"], 4)
    assert q["tiles_order"] == 79 and q["waste_source"] == "stated" and "hangers" not in q
    assert any(s.startswith("hanger wires") for s in q["not_figured"])
    L = m.ceiling_quantities(500, 100, 2, 2)
    assert L["tiles"] == 125 and L["wall_angle_lf"] == 100
    assert m.ceiling_quantities(601, 0, 2, 2)["tiles"] == 151
    with pytest.raises(ValueError, match="square or twice as long"):
        m.ceiling_quantities(600, 100, 2, 3)


def test_parse_ceiling_module_asks_instead_of_reading_a_bare_24x48_as_feet_or_600x600_as_a_600_ft_tile():
    """A plan prints 24x48 (inches) and 600x600 (mm) as often as 2x4: a side no lay-in tile has is None (the person
    says the unit), a stated unit is honoured with or without the metric tick, and mixed units are not a module."""
    for bare in ("24x48", "24 x 24", "600x600", "600x1200"):
        assert m.parse_ceiling_module(bare) is None, bare
    assert m.parse_ceiling_module("2x2", True) is None                   # 2 mm tiles
    assert m.parse_ceiling_module("24x48in") == {"w_ft": 2, "l_ft": 4}
    assert m.parse_ceiling_module('24"x48"') == {"w_ft": 2, "l_ft": 4}
    assert m.parse_ceiling_module("24in x 48in") == {"w_ft": 2, "l_ft": 4}
    assert m.parse_ceiling_module("2ft x 4ft") == {"w_ft": 2, "l_ft": 4}
    sq = m.parse_ceiling_module("600x600mm")
    near(sq["w_ft"], 1.9685, 1e-4)
    assert m.parse_ceiling_module("600x600mm", False) == m.parse_ceiling_module("600x600", True)
    assert m.parse_ceiling_module("2ft x 600mm") is None


def test_parse_ceiling_module_reads_the_module_as_printed_and_metric_in_mm():
    assert m.parse_ceiling_module("2x2") == {"w_ft": 2, "l_ft": 2}
    assert m.parse_ceiling_module("2' x 4'") == {"w_ft": 2, "l_ft": 4}
    assert m.parse_ceiling_module("4×2") == {"w_ft": 2, "l_ft": 4}
    mm = m.parse_ceiling_module("600x1200", True)
    near(mm["w_ft"], 1.9685, 1e-4)
    near(mm["l_ft"], 3.937, 1e-3)
    assert m.parse_ceiling_module("two by two") is None
    sq = m.parse_ceiling_module("600x600", True)
    q = m.ceiling_quantities(600, 100, sq["w_ft"], sq["l_ft"])
    assert q["tiles"] == 155
    near(q["main_spacing_ft"] * 0.3048, 1.2, 1e-4)


def test_ring_helpers_ignore_a_repeated_closing_point():
    r = rect(0, 0, 4, 3)
    near(m.ring_area_sf([*r, r[0]]), 12, 1e-9)
    near(m.ring_perimeter([*r, r[0]]), 14, 1e-9)
