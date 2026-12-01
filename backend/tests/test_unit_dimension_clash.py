"""Pass 2 landscaping: the engine never carries SF as tons. A row priced in a volume or weight unit (ton, gal, lb) off an
area basis with no coverage flags with the "state how many SF one ton covers" note (purchase_unit_gap); the canvas's
preview twin (lib/totals.js buildupRowQty) read the SF as tons until this pass (scripts/test_unit_dimension_clash.mjs
fails without that fix). This pins the engine side so the two stay the same."""
import pytest

from modules.estimator_guide.engines import takeoff


@pytest.mark.parametrize("basis,unit", [("area_sf", "ton"), ("area_sf", "tons"), ("area_sf", "gal"), ("volume_cy", "ton")])
def test_a_weight_or_volume_unit_with_no_coverage_is_a_gap(basis, unit):
    gap = takeoff.purchase_unit_gap({}, basis, unit)
    assert gap and "state how many" in gap


def test_a_weight_unit_on_a_run_is_a_gap_that_asks_for_the_members_weight():
    # Pass 2 steel: a run priced by the lb is a weight (lb/ft x LF, lib/steelWeight.js), so the gap names the weight to give
    gap = takeoff.purchase_unit_gap({}, "perimeter_lf", "lb")
    assert gap and gap.startswith("Needs weight (lb/ft)")


def test_a_coverage_or_a_convertible_unit_is_no_gap():
    assert takeoff.purchase_unit_gap({"coverage": 72.7}, "area_sf", "ton") is None
    assert takeoff.purchase_unit_gap({}, "area_sf", "sy") is None
    assert takeoff.purchase_unit_gap({}, "volume_cy", "cy") is None
