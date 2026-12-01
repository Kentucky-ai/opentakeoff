"""Shared safe formulas and quantity failures, using fictional measurements."""
import math

import pytest
from pydantic import ValidationError

import company_library
import formulas
import pricing
from modules.estimator_guide.engines import takeoff
from modules.estimator_guide.model import BuildupComponent, Measure, ScopeItem, WorksheetModel


@pytest.mark.parametrize('expr', ["__import__('os')", "area_sf.__class__", "open('x')", "[1,2]", "lambda: 1", "9**99",
                                  "sum([1,2])", "2**(2**4)", "max(x=2)", "1e309", "ceil(1e309)", "(-1)**0.5"])
def test_evaluator_refuses_non_arithmetic_and_non_finite_results(expr):
    with pytest.raises(formulas.FormulaError):
        formulas.eval_formula(expr, {'area_sf': 10}, strict=True)
    with pytest.raises(company_library.LibraryError):
        company_library.eval_formula(expr, {'area_sf': 10})


def test_shared_evaluator_preserves_legacy_zero_denominator_and_rounding():
    assert company_library.eval_formula('area_sf / count', {'area_sf': 10, 'count': 0}) == 0
    assert company_library.eval_formula('1/3', {}) == 0.3333
    for expr in ['area_sf / count', 'area_sf // count', 'area_sf % count']:
        with pytest.raises(formulas.FormulaError, match='division by zero'):
            formulas.eval_formula(expr, {'area_sf': 10, 'count': 0}, strict=True)


def test_condition_formula_applies_waste_and_coverage_in_the_existing_engine():
    model = WorksheetModel(project_id='fictional-formula', scope_items=[ScopeItem(id='s', finish_tag='P-1',
        measure=Measure(perimeter_lf=20, params={'height_ft': 8, 'coats': 2}),
        buildup=[BuildupComponent(item='Fictional coating', role='finish', unit='gal', basis='formula',
                                  qty_formula='perimeter_lf * height_ft * coats', coverage=100, waste_pct=0.1)])])
    takeoff.run_takeoff(model)
    line = model.estimate_lines[0]
    assert line.base_qty == 320 and line.qty == 4 and not line.needs_qty
    assert 'perimeter_lf * height_ft * coats' in ' '.join(line.notes)
    assert pricing.price_model(model, {'items': {'fictional coating': 5}, 'source': 'fictional'})['lines'][0]['extended'] == 20


@pytest.mark.parametrize('expr,params', [('perimeter_lf * height_ft', {}), ('perimeter_lf / spacing', {'spacing': 0}),
                                       ('no_such_measure', {}), ('', {}), ('-5', {}), ('1e309', {})])
def test_formula_errors_need_quantity_and_never_price_as_zero(expr, params):
    model = WorksheetModel(project_id='fictional-missing', scope_items=[ScopeItem(id='s', finish_tag='X',
        measure=Measure(perimeter_lf=20, params=params),
        buildup=[BuildupComponent(item='Fictional quantity', role='labor', unit='sf', basis='formula', qty_formula=expr,
                                  basis_qty=999)])])
    takeoff.run_takeoff(model)
    line = model.estimate_lines[0]
    assert line.needs_qty and line.qty is None and line.base_qty is None
    assert 'quantity formula needs review' in ' '.join(line.notes)
    assert pricing.price_model(model, pricing.STUB)['lines'][0]['extended'] is None


def test_volume_and_parameters_default_and_survive_serialization():
    old = Measure(area_sf=10)
    assert old.volume_cy is None and old.params == {}
    value = Measure(volume_cy=2, params={'height_ft': 8, 'depth_ft': 0.5, 'spacing_in': 16})
    assert Measure.model_validate(value.model_dump()) == value
    assert formulas.eval_formula('volume_cy * 27', formulas.measure_env(value), strict=True) == 54
    model = WorksheetModel(project_id='fictional-volume', scope_items=[ScopeItem(id='s', measure=value)])
    assert company_library.takeoff_measures(model)['volume_cy'] == 2


@pytest.mark.parametrize('fields', [{'volume_cy': -1}, {'volume_cy': math.inf}, {'params': {'height': math.nan}},
                                   {'params': {'height': -1}}, {'params': {'height.__class__': 2}},
                                   {'params': {'area_sf': 5}}, {'params': {'rooms': 3}},
                                   {'params': {f'p{i}': 1 for i in range(33)}}])
def test_new_measure_inputs_require_finite_non_negative_values(fields):
    with pytest.raises(ValidationError):
        Measure(**fields)


def test_generic_trade_has_no_flooring_recipe_fallback():
    model = WorksheetModel(project_id='fictional-trade', scope_items=[ScopeItem(id='s', trade='paint', finish_tag='P-1',
        flooring_type='porcelain', measure=Measure(area_sf=100, volume_cy=2))])
    takeoff.run_takeoff(model)
    assert len(model.estimate_lines) == 1
    line = model.estimate_lines[0]
    assert line.recipe == '_needs_takeoff' and line.needs_qty and line.qty is None
    assert 'Apply an assembly' in line.rationale


def test_generic_trade_keeps_typed_labels_units_and_quantities_without_flooring_plans():
    from modules.estimator_guide.model import AtticStockReq
    model = WorksheetModel(project_id='fictional-trade', attic_stock=[AtticStockReq(pct=10, roles=['finish'])],
        scope_items=[ScopeItem(id='s', trade='paint', finish_tag='P-1', flooring_type='porcelain', surface='wall',
        labor_class='tile_field_cut', measure=Measure(area_sf=100, tile_plan='figured', tile_order_sf=999),
        buildup=[BuildupComponent(item='Fictional paint', role='finish', unit='sf'),
                 BuildupComponent(item='Fictional painting labor', role='labor', unit='sf', surface_labor='tile'),
                 BuildupComponent(item='Fictional area coat', role='base', unit='sf')])])
    takeoff.run_takeoff(model)
    assert [line.item for line in model.estimate_lines] == ['Fictional paint', 'Fictional painting labor', 'Fictional area coat']
    assert all(line.qty == 100 and line.unit == 'sf' and not line.attic_stock for line in model.estimate_lines)


def test_roofing_squares_convert_from_the_measured_area():
    # trade check 2026-10-30: a 2,000 SF roof priced per SQ ordered 2,240 SQ of shingles (100x)
    roof = Measure(area_sf=2000.0, wall_sf=500.0)
    assert takeoff._component_qty_need({'basis': 'area_sf', 'unit': 'SQ', 'waste': 0.12}, roof, 0, generic=True) == (20.0, 22.4, None)
    assert takeoff._component_qty_need({'basis': 'wall_sf', 'unit': 'sq'}, roof, 0, generic=True)[:2] == (5.0, 5.0)
    import price_sources
    assert price_sources._unit_factor('sq', 'sf') == pytest.approx(0.01) and price_sources._unit_factor('sf', 'sq') == 100


def test_formula_multiplier_overflow_needs_quantity():
    component = {'basis': 'formula', 'qty_formula': '1e308',
                 'formula_inputs': [{'measure': {}, 'multiplier': 2}]}
    assert takeoff._component_qty_need(component, Measure(), 0) == (None, None, None)


def test_generic_count_does_not_fall_back_to_rooms_when_shapes_are_gone():
    model = WorksheetModel(project_id="fictional", scope_items=[ScopeItem(id="s", trade="devices", room_ids=["r"],
        measure=Measure(source="canvas"), buildup=[BuildupComponent(item="Fictional device", role="finish", unit="ea", basis="count")])])
    takeoff.run_takeoff(model)
    assert model.estimate_lines[0].needs_qty and model.estimate_lines[0].qty is None


def test_generic_overdeducted_area_needs_quantity_instead_of_an_implicit_credit():
    model = WorksheetModel(project_id="fictional", scope_items=[ScopeItem(id="s", trade="paint", measure=Measure(area_sf=-10),
        buildup=[BuildupComponent(item="Fictional coating", role="finish", unit="sf")])])
    takeoff.run_takeoff(model)
    assert model.estimate_lines[0].needs_qty and model.estimate_lines[0].qty is None
