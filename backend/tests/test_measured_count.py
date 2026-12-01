"""Measured object counts must survive takeoff and whole-package conversions."""
import pytest

from modules.estimator_guide.engines.takeoff import _component_qty
from modules.estimator_guide.model import Measure


@pytest.mark.parametrize("room_count", [0, 3])
def test_measured_count_wins_over_rooms(room_count):
    assert _component_qty({"basis": "count", "unit": "ea"},
                          Measure(count=12), room_count) == (12.0, 12.0)


@pytest.mark.parametrize("count", [0, -2])
def test_explicit_nonpositive_count_does_not_fall_back_to_rooms(count):
    assert _component_qty({"basis": "count", "unit": "ea"},
                          Measure(count=count), 3) == (None, None)


def test_unmeasured_count_preserves_legacy_room_recipe():
    assert _component_qty({"basis": "count", "unit": "ea"},
                          Measure(), 3) == (3.0, 3.0)


def test_carrier_count_takes_precedence_and_converts_to_length():
    assert _component_qty({"basis": "count", "unit": "lf", "basis_qty": 6,
                           "coverage": 0.125}, Measure(count=12), 3) == (6.0, 48.0)


def test_count_package_rounding_and_waste():
    assert _component_qty({"basis": "count", "unit": "box", "coverage": 5,
                           "waste": 0.1}, Measure(count=12), 0) == (12.0, 3.0)
