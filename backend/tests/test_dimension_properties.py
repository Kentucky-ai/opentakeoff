"""Bounded generated checks of production engines, independent physical oracles.

Run with OTP_PROPERTY_PROFILE=extended for 1000 examples; default PR profile 100.
Deterministic per-test generation, no example DB, print shrunk reproduction blobs.
No new GitHub workflow or nightly job is enabled by this test module.
"""
from decimal import Decimal
import json
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from hypothesis import assume, given, settings, strategies as st, HealthCheck, example
import pytest

import costbook
import config
import company_library
import dimension_shadow as shadow
import formulas
import markup
import pricing
from detect_cells import _poly_area_norm
from modules.estimator_guide.engines import takeoff
from modules.estimator_guide.model import BuildupComponent, Measure, ScopeItem, WorksheetModel

PROFILE = os.environ.get("OTP_PROPERTY_PROFILE", "pr")
if PROFILE not in ("pr", "extended"):
    raise ValueError("OTP_PROPERTY_PROFILE must be pr or extended")
property_test = settings(max_examples=1000 if PROFILE == "extended" else 100,
    derandomize=True, database=None, deadline=None, print_blob=True,
    suppress_health_check=[HealthCheck.function_scoped_fixture])

# Exact international-foot relation. This oracle does not import Pint or its registry.
FACTORS = {
    "ft": ("length", Decimal(1)), "in": ("length", Decimal(1) / 12),
    "m": ("length", Decimal(1) / Decimal(".3048")),
    "ft2": ("area", Decimal(1)), "yd2": ("area", Decimal(9)),
    "m2": ("area", Decimal(1) / Decimal(".09290304")),
    "yd3": ("volume", Decimal(1)), "ft3": ("volume", Decimal(1) / 27),
    "m3": ("volume", Decimal(1) / Decimal(".764554857984")),
    "each": ("count", Decimal(1)), "1": ("scalar", Decimal(1)),
}


@property_test
@given(st.decimals(min_value="-100000000", max_value="100000000", places=6,
                   allow_nan=False, allow_infinity=False), st.sampled_from(list(FACTORS)))
def test_physical_conversion_and_inverse(value, unit):
    dimension, factor = FACTORS[unit]
    result = shadow.validate_quantity(value, unit, dimension)
    assert result.valid
    tolerance = max(Decimal("1e-24"), abs(value) * Decimal("1e-25"))
    assert abs(result.canonical_value / factor - value) <= tolerance
    assert abs(result.canonical_value - value * factor) <= tolerance * max(1, factor)


@property_test
@given(st.integers(1, 100000), st.integers(1, 100000), st.integers(1, 1000))
def test_length_area_volume_formulas_agree_with_independent_dimensions(run, height, depth):
    names = {"run": "length", "height": "length", "depth": "length"}
    env = dict(run=run, height=height, depth=depth)
    for expr, dimension, expected in [("run * height", "area", run * height),
                                     ("run * height * depth", "volume", run * height * depth)]:
        assert shadow.formula_check(expr, names, dimension) == "match"
        assert formulas.eval_formula(expr, env, dimensions=names, expected_dimension=dimension) == expected


@property_test
@given(st.sampled_from([("length", "area"), ("area", "volume"), ("scalar", "count")]), st.integers(1, 10000))
def test_incompatible_additions_refuse_in_both_engines(pair, value):
    names = dict(a=pair[0], b=pair[1])
    assert shadow.formula_check("a + b", names) == "mismatch"
    with pytest.raises(formulas.FormulaError):
        formulas.eval_formula("a + b", dict(a=value, b=value), dimensions=names)


@property_test
@given(st.floats(.01, 10, allow_nan=False), st.floats(.01, 10, allow_nan=False),
       st.floats(-10, 10, allow_nan=False), st.floats(-10, 10, allow_nan=False), st.integers(1, 10))
def test_planar_rectangle_translation_quarter_rotation_and_scale(width, height, x, y, scale):
    ring = [(0, 0), (width, 0), (width, height), (0, height)]
    moved = [(x - b * scale, y + a * scale) for a, b in ring]
    assert _poly_area_norm(moved) == pytest.approx(width * height * scale**2, rel=1e-10, abs=1e-10)
    assert _poly_area_norm(list(reversed(ring))) == pytest.approx(width * height)


@property_test
@given(st.integers(1, 100000), st.integers(0, 100), st.integers(1, 1000))
def test_waste_only_changes_purchase_need_and_does_not_mutate_measure(area, waste_pct, coverage):
    measure = Measure(area_sf=area)
    before = measure.model_dump()
    base, order, need = takeoff._component_qty_need(
        dict(basis="area_sf", unit="bag", waste=waste_pct / 100, coverage=coverage), measure, 0, generic=True)
    assert base == area and measure.model_dump() == before
    exact = Decimal(area) * (1 + Decimal(waste_pct) / 100) / coverage
    assert need == pytest.approx(float(exact), rel=1e-14)
    assert order == math.ceil(exact)


@property_test
@given(st.integers(1, 10000), st.integers(1, 50))
def test_formula_carrier_multiplier_applies_once_after_serialization(area, multiplier):
    comp = dict(basis="formula", unit="sf", qty_formula="area_sf", formula_dimension="area",
                formula_inputs=[dict(measure=Measure(area_sf=area).model_dump(mode="json"), multiplier=multiplier)])
    original = dict(comp)
    measure = Measure(area_sf=1)
    first = takeoff._component_qty_need(comp, measure, 0, generic=True)
    second = takeoff._component_qty_need(comp, Measure.model_validate_json(measure.model_dump_json()), 0, generic=True)
    assert first == second == (area * multiplier, area * multiplier, None)
    assert comp == original


@property_test
@given(st.integers(1, 10000), st.integers(1, 8), st.integers(1, 100))
def test_explicit_crew_size_separates_crew_and_worker_hours(area, people, production):
    costbook.put("labor_classes", "lab", dict(name="Fictional installer", base_wage=20))
    costbook.put("crews", "crew", dict(name="Fictional crew", members=[dict(labor_class_id="lab", count=people)]))
    costbook.put("productivity", "prod", dict(name="Fictional production", labor_label="Fictional labor",
        crew_id="crew", units_per_hour=production, unit="sf"))
    from modules.estimator_guide.model import EstimateLine
    model = WorksheetModel(project_id="fictional", labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0,
        freight_rate_pct=0, estimate_lines=[EstimateLine(id="line", item="Fictional labor", role="labor", unit="sf", qty=area)])
    row = pricing.price_model(model, pricing.STUB)["lines"][0]
    assert row["crew_hours"] == pytest.approx(area / production, abs=.01)
    assert row["worker_hours"] == pytest.approx(area / production * people, abs=.01)


@property_test
@given(st.integers(1, 100000), st.integers(1, 20000))
def test_shadow_preserves_complete_serialized_takeoff_and_price(area, cents):
    model = WorksheetModel(project_id="fictional", labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0,
        freight_rate_pct=0, scope_items=[ScopeItem(id="s", trade="paint", measure=Measure(area_sf=area),
            buildup=[BuildupComponent(item="Fictional coating", role="finish", unit="sf", basis="formula",
                formula_dimension="area", qty_formula="area_sf")])])
    source = model.model_dump_json()
    old = os.environ.get("OTP_PREMIUM_DIMENSION_SHADOW")
    try:
        outputs = []
        for enabled in ("0", "1"):
            os.environ["OTP_PREMIUM_DIMENSION_SHADOW"] = enabled
            copy = WorksheetModel.model_validate_json(source)
            takeoff.run_takeoff(copy)
            outputs.append((copy.model_dump_json(), pricing.price_model(copy,
                {"source": "fictional", "items": {"fictional coating": cents / 100}})))
        assert outputs[0] == outputs[1]
        assert model.model_dump_json() == source
    finally:
        if old is None:
            os.environ.pop("OTP_PREMIUM_DIMENSION_SHADOW", None)
        else:
            os.environ["OTP_PREMIUM_DIMENSION_SHADOW"] = old


@property_test
@given(st.integers(1, 100000), st.integers(0, 20))
def test_exempt_offset_does_not_erase_taxable_charge(charge, tax):
    model = WorksheetModel(project_id="fictional")
    result = markup.rollup(model, {"material": 0}, {"travel_cost": 0}, [
        dict(id="tax", name="Tax", kind="tax", categories=["material"], basis="cost", rate_pct=tax)],
        taxable={"material": charge})
    assert result["tax"] == round(charge * tax / 100, 2)


@property_test
@given(st.integers(1, 1000000), st.integers(1, 1000000))
@example(cents=2, other_cents=1)  # Minimal replay from initial test-oracle correction (1¢ is now a flagged placeholder).
def test_import_retry_stale_revision_and_tenant_separation(cents, other_cents):
    # $0.01 / $1 / 999… are placeholder prices the import review flags for a choice before commit (costbook_review,
    # redesign v2 §3.3); this property is about retries and tenants, so it imports a real price.
    import costbook_review
    assume(cents / 100 not in costbook_review.PLACEHOLDER_NUMBERS)
    # Each generated transaction gets its own filesystem; no fixture state leaks
    # between Hypothesis examples or across two simulated tenant workspaces.
    with TemporaryDirectory(prefix="physical-property-") as directory:
        root = Path(directory)
        with patch.object(config, "WORKSPACE_DIR", root / "a"):
            payload = json.dumps([dict(name="Fictional item", unit="sf", unit_cost=cents / 100)]).encode()
            preview = costbook.preview("items", payload, "fictional.json")
            assert not preview["row_errors"]
            receipt = costbook.commit(preview["preview_id"])
            revision = costbook.revision()
            retry = costbook.commit(preview["preview_id"])
            assert receipt["applied"] is True and retry["applied"] is False
            assert retry["preview_id"] == receipt["preview_id"]
            assert costbook.revision() == revision
            item_id = next(iter(costbook.load()["items"]))
            pending = costbook.preview("items", payload, "fictional.json")
            costbook.put("items", item_id, dict(name="Fictional item", unit="sf", unit_cost=(cents + 1) / 100))
            with pytest.raises(company_library.LibraryError) as error:
                costbook.commit(pending["preview_id"])
            assert error.value.status == 409
        with patch.object(config, "WORKSPACE_DIR", root / "b"):
            assert costbook.load()["items"] == {}
            costbook.put("items", item_id, dict(name="Fictional item", unit="sf", unit_cost=other_cents / 100))
        with patch.object(config, "WORKSPACE_DIR", root / "a"):
            assert costbook.load()["items"][item_id]["unit_cost"] == (cents + 1) / 100
