"""Independent dimensions, unresolved inputs and additive persistence contracts."""
import copy

import pytest
from pydantic import ValidationError

import formulas
from measurement_metadata import MethodRef, ParameterMetadata, QuantityMetadata
from modules.estimator_guide import scope_adapter
from modules.estimator_guide.engines import takeoff
from modules.estimator_guide.model import BuildupComponent, Measure, ScopeItem, WorksheetModel


def height(**changes):
    return ParameterMetadata(dimension="length", unit="ft", origin="user", **changes)


def model(metadata=None, formula="perimeter_lf * height_ft", dimension="area"):
    return WorksheetModel(project_id="fictional-typed-inputs", scope_items=[ScopeItem(id="wall", trade="paint",
        work_package_id="walls", phase="installation", method=MethodRef(id="manual.wall_area", version="1"),
        measure=Measure(perimeter_lf=20, params={"height_ft": 8}, parameter_metadata=metadata or {}),
        buildup=[BuildupComponent(item="Fictional coating", role="finish", unit="gal", basis="formula",
            qty_formula=formula, formula_dimension=dimension, coverage=100, waste_pct=.1)])])


def test_typed_height_uses_existing_arithmetic_coverage_and_waste_once():
    value = model({"height_ft": height()})
    line = takeoff.run_takeoff(value).estimate_lines[0]
    assert line.base_qty == 160 and line.qty == 2 and not line.needs_qty


def test_uncovered_purchase_unit_cannot_turn_an_area_formula_into_length():
    value = model({"height_ft": height()}, dimension=None)
    component = value.scope_items[0].buildup[0]
    component.unit = 'lf'
    component.coverage = None
    line = takeoff.run_takeoff(value).estimate_lines[0]
    assert line.needs_qty and line.qty is None


@pytest.mark.parametrize("formula", ["perimeter_lf + height_ft * height_ft", "max(perimeter_lf, height_ft * height_ft)",
                                     "round(perimeter_lf, height_ft)"])
def test_incompatible_dimensions_cannot_create_a_quantity(formula):
    value = model({"height_ft": height()}, formula=formula)
    line = takeoff.run_takeoff(value).estimate_lines[0]
    assert line.needs_qty and line.qty is None and line.base_qty is None


@pytest.mark.parametrize("state", ["candidate", "unresolved", "invalid", "stale"])
def test_unresolved_input_blocks_only_formulas_that_depend_on_it(state):
    measure = model({"height_ft": height(state=state)}).scope_items[0].measure
    env = formulas.measure_env(measure)
    assert formulas.eval_formula("perimeter_lf", env, strict=True) == 20
    with pytest.raises(formulas.FormulaError):
        formulas.eval_formula("perimeter_lf * height_ft", env, strict=True)


def test_inferred_and_unconverted_metric_parameter_do_not_masquerade_as_feet():
    for metadata in [ParameterMetadata(dimension="length", unit="ft", origin="inferred"),
                     ParameterMetadata(dimension="length", unit="m", origin="user")]:
        line = takeoff.run_takeoff(model({"height_ft": metadata})).estimate_lines[0]
        assert line.needs_qty and line.qty is None


def test_zero_and_missing_quantity_metadata_remain_distinct_and_do_not_grade_scope():
    value = model()
    value.scope_items[0].measure.count = 0
    value.scope_items[0].measure.quantity_metadata = {"count": QuantityMetadata(dimension="count", unit="each",
        state="saved", recorded_value=0, method=MethodRef(id="manual.count", version="1"))}
    view = scope_adapter.project_view(value.project_id, value, {"source_files": []})
    scope = view.scopes[0]
    count = next(q for q in scope.measurements if q.field == "count")
    assert count.value == 0 and count.usable and count.verification == "not_graded"
    assert scope.work_package_id == "walls" and scope.work_phase == "installation"
    value.scope_items[0].measure.count = None
    assert "count" in scope_adapter.project_view(value.project_id, value, {}).scopes[0].missing_measurements
    assert scope_adapter.project_view(value.project_id, value, {}).scopes[0].quantity_metadata["count"]["recorded_value"] == 0


def test_changed_numeric_value_or_source_revision_stales_quantity_lineage():
    value = model()
    scope = value.scope_items[0]
    scope.measure.quantity_metadata = {"perimeter_lf": QuantityMetadata(dimension="length", unit="ft", state="saved",
        recorded_value=20, method=MethodRef(id="manual.line", version="1"),
        source_refs=[{"file": "owned.pdf", "sha256": "a" * 64}])}
    view = scope_adapter.project_view(value.project_id, value, {"source_files": [{"name": "owned.pdf", "sha256": "b" * 64}]})
    quantity = next(q for q in view.scopes[0].measurements if q.field == "perimeter_lf")
    assert quantity.state == "stale" and not quantity.usable and quantity.value == 20
    scope.measure.perimeter_lf = 30
    line = takeoff.run_takeoff(value).estimate_lines[0]
    assert line.needs_qty and line.qty is None


def test_same_numeric_input_keeps_distinct_method_lineage_and_read_only_projection():
    first = model({"height_ft": height(method=MethodRef(id="stated.height", version="1"))})
    second = model({"height_ft": height(method=MethodRef(id="stated.height", version="2"))})
    assert first.scope_items[0].measure.params == second.scope_items[0].measure.params
    assert first.scope_items[0].measure.model_dump() != second.scope_items[0].measure.model_dump()
    before = copy.deepcopy(first.model_dump())
    scope_adapter.project_view(first.project_id, first, {})
    assert first.model_dump() == before
    assert WorksheetModel.model_validate_json(first.model_dump_json()).model_dump() == before


@pytest.mark.parametrize("fields", [dict(dimension="length", unit="each", origin="user"),
                                  dict(dimension="area", unit="ft", origin="user"),
                                  dict(dimension="length", unit="ft", origin="unresolved")])
def test_invalid_parameter_metadata_is_refused(fields):
    with pytest.raises(ValidationError):
        ParameterMetadata(**fields)


def test_metadata_cannot_claim_a_non_numeric_measure_or_invalid_saved_value():
    with pytest.raises(ValidationError):
        Measure(quantity_metadata={"source": {"dimension": "count", "unit": "each", "state": "saved", "recorded_value": 1}})
    with pytest.raises(ValidationError):
        QuantityMetadata(dimension="length", unit="ft", state="saved")


from test_db import database
from test_project_access import team


def test_typed_metadata_survives_postgres_model_persistence(team):
    import db
    from modules.estimator_guide import pipeline
    pid, _ = team
    value = model({'height_ft': height(method=MethodRef(id='stated.height', version='2'))})
    value.project_id = pid
    import store
    store.update_project(pid, work_packages=[{"id": "walls", "label": "Paint walls", "trade": "paint"}],
        active_work_package_id="walls", work_package_version=1)
    pipeline.save_model(pid, value)
    db.close()
    restored = pipeline.load_model(pid)
    assert restored.scope_items[0].phase == 'installation'
    assert restored.scope_items[0].work_package_id == 'walls'
    assert restored.scope_items[0].method.id == 'manual.wall_area'
    parameter = restored.scope_items[0].measure.parameter_metadata['height_ft']
    assert parameter.unit == 'ft' and parameter.method.version == '2'
    assert restored.scope_items[0].measure.params['height_ft'] == 8


def test_area_unit_alias_cannot_bypass_a_stale_measured_basis():
    value = model(formula="area_sy", dimension="area")
    measure = value.scope_items[0].measure
    measure.area_sf = 90
    measure.quantity_metadata["area_sf"] = QuantityMetadata(dimension="area", unit="ft2", state="stale", recorded_value=90)
    assert "area_sf" not in formulas.measure_env(measure)
    assert "area_sy" not in formulas.measure_env(measure)
    assert takeoff.run_takeoff(value).estimate_lines[0].needs_qty


@pytest.mark.parametrize("unit,expected", [("sy", 160 / 9), ("m2", 160 / 10.763910416709722)])
def test_typed_formula_converts_canonical_output_to_purchase_units_once(unit, expected):
    value = model({"height_ft": height()})
    row = value.scope_items[0].buildup[0]
    row.unit, row.coverage, row.waste_pct = unit, None, 0
    row.formula_unit = "ft2"
    line = takeoff.run_takeoff(value).estimate_lines[0]
    assert line.qty == pytest.approx(round(expected, 2)) and not line.needs_qty


def test_explicit_yard_formula_output_does_not_double_convert():
    value = model({"height_ft": height()}, formula="area_sy")
    value.scope_items[0].measure.area_sf = 90
    row = value.scope_items[0].buildup[0]
    row.unit, row.coverage, row.waste_pct, row.formula_unit = "sy", None, 0, "yd2"
    assert takeoff.run_takeoff(value).estimate_lines[0].qty == 10
    row.formula_unit = None
    assert takeoff.run_takeoff(value).estimate_lines[0].needs_qty


def test_explicit_area_dimension_cannot_convert_to_length_without_coverage():
    value = model({"height_ft": height()})
    row = value.scope_items[0].buildup[0]
    row.unit, row.coverage = "lf", None
    assert takeoff.run_takeoff(value).estimate_lines[0].needs_qty


def test_boolean_cannot_be_saved_as_a_numeric_quantity():
    with pytest.raises(ValidationError):
        QuantityMetadata(dimension="count", unit="each", state="saved", recorded_value=True)


def test_unconverted_fallback_height_cannot_become_surface_feet_but_saved_drawn_feet_survive():
    from measurement_metadata import require_surface_parameter
    from fastapi import HTTPException
    condition = {"height_ft": 8, "parameter_metadata": {"height_ft": {"dimension": "length", "unit": "m", "origin": "user"}}}
    with pytest.raises(HTTPException):
        require_surface_parameter({}, condition)
    require_surface_parameter({"height_ft": 8}, condition)
    with pytest.raises(HTTPException):
        require_surface_parameter({"height_ft": 8}, condition, new_proposal=True)
