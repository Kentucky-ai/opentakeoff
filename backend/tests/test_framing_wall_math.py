"""Framing wall math (#613): studs, plate LF and sheathing sheets from stated rules, nothing assumed.

The JS twin (frontend/src/suites/trades/framingMath.js) is pinned to the same cases in scripts/test_framing_wall_math.mjs."""
import pytest

from suites import trade_math as tm

WALL = dict(length_ft=40, height_ft=8, spacing_in=16, plates=3, corners=0, openings=1, studs_per_opening=2,
            sheet_width_ft=4, sheet_height_ft=8)


def test_a_40_ft_wall_sheathed_over_its_opening_is_33_studs_120_lf_of_plate_and_10_sheets():
    assert tm.framing_wall_quantities(**WALL, sheathe_over_openings=True) == {
        "length_ft": 40, "height_ft": 8, "spacing_in": 16,
        "studs": {"common": 31, "corners": 0, "studs_per_corner": None, "corner_studs": 0,
                  "openings": 1, "studs_per_opening": 2, "opening_studs": 2, "total": 33},
        "plates": {"count": 3, "lf": 120},
        "sheathing": {"gross_sf": 320, "opening_area_sf": None, "net_sf": 320, "sheathe_over_openings": True,
                      "sheet_width_ft": 4, "sheet_height_ft": 8, "sheet_sf": 32, "sheets": 10},
        "not_figured": ["waste", "cripples", "headers", "buy list"],
    }


def test_b_the_same_wall_less_a_21_sf_rough_opening_is_still_10_sheets():
    q = tm.framing_wall_quantities(**WALL, opening_area_sf=21)
    assert q["studs"]["total"] == 33 and q["plates"]["lf"] == 120
    assert (q["sheathing"]["net_sf"], q["sheathing"]["sheets"]) == (299, 10)


def test_c_a_missing_spacing_refuses_and_names_it():
    with pytest.raises(ValueError, match=r"^spacing_in is required$"):
        tm.framing_wall_quantities(**{**WALL, "spacing_in": None}, sheathe_over_openings=True)


def test_d_two_openings_are_9_sheets_subtracted_and_10_sheathed_over():
    two = {**WALL, "openings": 2}
    cut = tm.framing_wall_quantities(**two, opening_area_sf=42)
    over = tm.framing_wall_quantities(**two, opening_area_sf=42, sheathe_over_openings=True)
    assert cut["studs"]["total"] == over["studs"]["total"] == 35
    assert (cut["sheathing"]["net_sf"], cut["sheathing"]["sheets"]) == (278, 9)
    assert (over["sheathing"]["net_sf"], over["sheathing"]["sheets"]) == (320, 10)


def test_e_openings_without_studs_per_opening_refuse_and_name_it():
    with pytest.raises(ValueError, match=r"^studs_per_opening is required$"):
        tm.framing_wall_quantities(**{**WALL, "studs_per_opening": None}, sheathe_over_openings=True)
