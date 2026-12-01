"""Curated independent checks. No golden fixture or production rounding changes."""
from decimal import Decimal, Inexact, localcontext
import logging

import pytest

import dimension_shadow as shadow
import formulas


@pytest.mark.parametrize("value,unit,dimension,expected", [
    (1, "m", "length", Decimal(1) / Decimal("0.3048")),
    (12, "in", "length", Decimal(1)),
    (9, "SF", "area", Decimal(9)),
    (1, "SY", "area", Decimal(9)),
    (27, "ft3", "volume", Decimal(1)),
    (1, "m3", "volume", Decimal(1) / Decimal("0.764554857984")),
    (0, "EA", "count", Decimal(0)),
    (-3, "ft", "length", Decimal(-3)),
    ("0.000001", "1", "scalar", Decimal("0.000001")),
])
def test_curated_valid(value, unit, dimension, expected):
    result = shadow.validate_quantity(value, unit, dimension)
    assert result.valid and result.canonical_value == expected
    assert result.policy_version == shadow.POLICY_VERSION


@pytest.mark.parametrize("value,unit,dimension,code", [
    (1, "ft", "area", "dimension_mismatch"),
    (1, "ft2", "volume", "dimension_mismatch"),
    (1, "each", "scalar", "dimension_mismatch"),
    (1, "1", "count", "dimension_mismatch"),
    (1, "hr", "time", "unsupported_dimension"),
    (1, "bag", "count", "unsupported_unit"),
    (1, "pail", "volume", "unsupported_unit"),
    (1, "USD", "scalar", "unsupported_unit"),
    (1, "ft / hr", "length", "unsupported_unit"),
    (1, "ft ** 2", "area", "unsupported_unit"),
    (1, "__import__('os')", "area", "unsupported_unit"),
    (1, None, "length", "unsupported_unit"),
    (True, "ft", "length", "invalid_magnitude"),
    (None, "ft", "length", "invalid_magnitude"),
    ("NaN", "ft", "length", "invalid_magnitude"),
    ("Infinity", "ft", "length", "invalid_magnitude"),
    ("1e999999", "ft", "length", "invalid_magnitude"),
    ("1e-999999", "ft", "length", "invalid_magnitude"),
    ("9" * 81, "ft", "length", "invalid_magnitude"),
])
def test_curated_invalid(value, unit, dimension, code):
    result = shadow.validate_quantity(value, unit, dimension)
    assert not result.valid and result.error_code == code
    assert result.canonical_value is None  # missing/invalid never becomes zero


def test_precision_is_independent_of_callers_decimal_context():
    shadow._registry.cache_clear()
    with localcontext() as context:
        context.prec = 5
        context.rounding = "ROUND_DOWN"
        context.traps[Inexact] = True
        context.Emax = 1
        result = shadow.validate_quantity(1, "m", "length")
        assert context.prec == 5 and context.rounding == "ROUND_DOWN"
    assert result.canonical_value == Decimal("3.280839895013123359580052493")


def test_every_existing_metadata_unit_is_supported_without_widening_the_schema():
    from measurement_metadata import UNITS
    for unit, dimension in UNITS.items():
        assert shadow.validate_quantity(1, unit, dimension).valid
    assert "bag" not in UNITS and "lf" not in UNITS


@pytest.mark.parametrize("expression,names,expected,outcome", [
    ("run * height", {"run": "length", "height": "length"}, "area", "match"),
    ("run + area", {"run": "length", "area": "area"}, None, "mismatch"),
    ("count + 1", {"count": "count"}, None, "mismatch"),
    ("area / count", {"area": "area", "count": "count"}, "area", "mismatch"),
    ("max(a, b)", {"a": "area", "b": "length"}, None, "mismatch"),
    ("round(a, b)", {"a": "area", "b": "length"}, None, "mismatch"),
    ("run ** 3", {"run": "length"}, "volume", "match"),
    ("ceil(a / 9)", {"a": "area"}, "area", "match"),
    ("height", {}, "length", "unsupported"),
    ("x.y", {}, None, "unsupported"),
    ("__import__('os')", {}, None, "unsupported"),
    ("a ** b", {"a": "length", "b": "scalar"}, None, "unsupported"),
])
def test_curated_formulas(expression, names, expected, outcome):
    assert shadow.formula_check(expression, names, expected) == outcome


def test_off_never_calls_candidate(monkeypatch):
    monkeypatch.setenv("OTP_PREMIUM_DIMENSION_SHADOW", "0")
    monkeypatch.setattr(shadow, "observe_formula", lambda *a, **kw: pytest.fail("shadow called while off"))
    assert formulas.eval_formula("area / 9", {"area": 90}, dimensions={"area": "area"}) == 10


def test_shadow_preserves_legacy_acceptance_and_refusal_and_redacts(caplog, monkeypatch):
    monkeypatch.setenv("OTP_PREMIUM_DIMENSION_SHADOW", "1")
    caplog.set_level(logging.INFO, logger="dimension_shadow")
    # Legacy unknown names default to scalar. The independent check won't guess.
    assert formulas.eval_formula("private_name + 1", {"private_name": 51}, dimensions={}) == 52
    with pytest.raises(formulas.FormulaError):
        formulas.eval_formula("private_name + area", {"private_name": 51, "area": 12},
                              dimensions={"private_name": "length", "area": "area"})
    assert "unsupported_input" in caplog.text and "agreement" in caplog.text
    assert "private_name" not in caplog.text and "51" not in caplog.text


def test_candidate_and_logger_failures_cannot_change_a_bid(monkeypatch):
    monkeypatch.setenv("OTP_PREMIUM_DIMENSION_SHADOW", "1")
    def fail(*args, **kwargs):
        raise RuntimeError("private content must not be logged")
    monkeypatch.setattr(shadow, "formula_check", fail)
    assert formulas.eval_formula("5/3", {}) == 1.6667
    monkeypatch.setattr(shadow.LOGGER, "info", fail)
    assert formulas.eval_formula("5/3", {}) == 1.6667


def test_no_enforcement_flag_can_activate_an_unreviewed_boundary(monkeypatch):
    monkeypatch.setenv("OTP_PREMIUM_DIMENSION_GUARD_V1", "1")
    monkeypatch.setenv("OTP_PREMIUM_DIMENSION_SHADOW", "1")
    assert formulas.eval_formula("untyped + 1", {"untyped": 2}) == 3


def test_measure_shadow_leaves_unresolved_and_noncanonical_inputs_unavailable(monkeypatch):
    from measurement_metadata import ParameterMetadata
    from modules.estimator_guide.model import Measure
    value = Measure(area_sf=90, params={"height_ft": 8}, parameter_metadata={
        "height_ft": ParameterMetadata(dimension="length", unit="m", origin="user")})
    before = value.model_dump_json()
    monkeypatch.setenv("OTP_PREMIUM_DIMENSION_SHADOW", "0")
    baseline = formulas.measure_env(value)
    monkeypatch.setenv("OTP_PREMIUM_DIMENSION_SHADOW", "1")
    assert formulas.measure_env(value) == baseline
    assert "height_ft" not in baseline and value.model_dump_json() == before


def test_measure_shadow_has_only_numeric_counts_not_input_content(caplog):
    caplog.set_level(logging.INFO, logger="dimension_shadow")
    values = {"private_height": 8, "no_metadata": 42, "bad": 3}
    specs = {"private_height": ("length", "ft"), "bad": ("area", "ft")}
    assert shadow.observe_measure(values, specs) == dict(valid=1, mismatch=1, unsupported=1, engine_error=0)
    assert values == {"private_height": 8, "no_metadata": 42, "bad": 3}
    assert "private_height" not in caplog.text and "42" not in caplog.text
