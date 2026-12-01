"""Independent arithmetic examples. Existing legacy goldens remain immutable."""
import pytest

import costbook
import estimating_edits
import formulas
import markup
import price_sources
import pricing
import readiness
from modules.estimator_guide.engines import takeoff
from modules.estimator_guide.model import BuildupComponent, EstimateAddon, EstimateLine, Measure, ScopeItem, WorksheetModel


def model(**kwargs):
    return WorksheetModel(project_id='fictional', labor_margin_pct=0, material_margin_pct=0,
                          freight_rate_pct=0, tax_rate_pct=0, **kwargs)


@pytest.mark.parametrize('expr,result', [('round(12.345, 2)', 12.35), ('round(1234, -2)', 1200),
    ('round(12.5)', 12), ('round(1/3, 4)', .3333), ('round(area_sf / 9, 2)', 10.01)])
def test_quantity_round_supports_integer_precision(expr, result):
    assert formulas.eval_formula(expr, {'area_sf': 90.09}, strict=True) == result


@pytest.mark.parametrize('expr', ['round(5, 1.5)', 'round(5, 13)', 'round(5, 2, 1)', 'min(1)', 'max(1)'])
def test_invalid_function_precision_and_arity_are_explicit(expr):
    with pytest.raises(formulas.FormulaError):
        formulas.eval_formula(expr, {}, strict=True)


def test_round_formula_flows_through_takeoff_and_pricing():
    m = model(scope_items=[ScopeItem(id='s', trade='paint', measure=Measure(area_sf=100.555),
        buildup=[BuildupComponent(item='Fictional coating', role='labor', unit='sf', basis='formula',
                                 qty_formula='round(area_sf, 2)')])])
    takeoff.run_takeoff(m)
    out = pricing.price_model(m, {'source': 'fictional', 'items': {'fictional coating': 2}})
    assert out['lines'][0]['qty'] == 100.56 and out['lines'][0]['extended'] == 201.12


def test_addon_purchase_rounding_keeps_the_unrounded_unit_conversion():
    m = model(scope_items=[ScopeItem(id='s', measure=Measure(area_sf=9.01))],
              addons=[EstimateAddon(id='a', name='Fictional units', qty=1, unit_cost=5, qty_formula='ceil(area_sy)')])
    assert pricing.price_model(m, pricing.STUB)['lines'][0]['qty'] == 2


@pytest.mark.parametrize('formula', ['area_sf/count', 'unknown', '-1'])
def test_formula_failure_uses_saved_quantity_and_warns_in_readiness(formula):
    m = model(scope_items=[ScopeItem(id='s', measure=Measure(area_sf=100, count=0))],
        addons=[EstimateAddon(id='a', name='Fictional supervision', qty=3, unit_cost=5, qty_formula=formula)])
    before = m.model_dump()
    out = pricing.price_model(m, pricing.STUB)
    assert out['lines'][0]['extended'] == 15 and out['lines'][0]['formula_issue']
    assert any(c['key'] == 'quantity_formulas' and c['status'] == 'warn' for c in readiness.compute(m, pricing=out)['checks'])
    assert m.model_dump() == before


def crew():
    costbook.put('labor_classes', 'lab', {'name': 'Installer', 'base_wage': 20})
    costbook.put('crews', 'crew', {'name': 'Two installers', 'members': [{'labor_class_id': 'lab', 'count': 2}]})


def test_productivity_converts_square_yards_once_and_distinguishes_worker_hours():
    crew()
    costbook.put('productivity', 'prod', {'name': 'Install', 'labor_label': 'Fictional labor',
        'crew_id': 'crew', 'units_per_hour': 10, 'unit': 'SY'})
    m = model(estimate_lines=[EstimateLine(id='l', item='Fictional labor', role='labor', unit='sf', qty=900)])
    out = pricing.price_model(m, pricing.STUB)
    row = out['lines'][0]
    assert row['production_unit'] == 'sy' and row['hours'] == row['crew_hours'] == 10
    # $40 an SY converted once to $0.4444... an SF (not twice); the line is 900 SF × that rate at full precision, rounded
    # once: 10 hours × $40 = $400.00 exactly (it read $399.96 when the rate was rounded to the 4 places the grid prints)
    assert round(row['unit_price'], 4) == 0.4444
    assert row['worker_hours'] == 20 and row['extended'] == 400
    assert out['totals']['crew_hours'] == 10 and out['totals']['worker_hours'] == 20
    assert out['totals']['crew_days'] == 1.25
    assert m.estimate_lines[0].qty == 900


def test_productivity_unit_mismatch_remains_unpriced_despite_a_feed():
    crew()
    costbook.put('productivity', 'prod', {'name': 'Install', 'labor_label': 'Fictional labor',
        'crew_id': 'crew', 'units_per_hour': 10, 'unit': 'lf'})
    m = model(scope_items=[ScopeItem(id='s')], estimate_lines=[
        EstimateLine(id='l', item='Fictional labor', role='labor', unit='sf', qty=900)])
    out = pricing.price_model(m, pricing.STUB)
    assert out['lines'][0]['matched_by'] == 'productivity_unit_mismatch'
    assert out['totals']['unpriced'] == 1 and out['totals']['labor_cost'] == 0
    assert readiness.compute(m, pricing=out)['level'] == 'block'
    m.labor_rate_overrides = {'fictional labor': 2}
    assert pricing.price_model(m, pricing.STUB)['lines'][0]['extended'] == 1800


def test_line_productivity_binding_unit_replays_without_affecting_a_same_name_line():
    crew()
    m = model(estimate_lines=[EstimateLine(id=i, item='Fictional labor', role='labor', unit='sf', qty=900) for i in ('one', 'two')])
    fields = {'crew_id': 'crew', 'units_per_hour': 10, 'unit': 'sy'}
    estimating_edits.validate('labor_binding', 'one', fields, m)
    estimating_edits.apply(m, 'labor_binding', 'one', fields)
    out = pricing.price_model(m, pricing.STUB)
    assert out['lines'][0]['extended'] == 400 and out['lines'][1]['extended'] == 900   # 10 hours × $40, exactly
    assert m.labor_bindings == {'one': fields}


def test_clear_one_line_preserves_another_lines_legacy_label_binding():
    crew()
    m = model(estimate_lines=[EstimateLine(id=i, item='Fictional labor', role='labor', unit='sf', qty=100) for i in ('one', 'two')],
              labor_bindings={'fictional labor': {'crew_id': 'crew', 'units_per_hour': 10}})
    estimating_edits.apply(m, 'labor_binding', 'one', {'clear': True, 'label': 'Fictional labor'})
    out = pricing.price_model(m, pricing.STUB)
    assert out['lines'][0]['extended'] == 100 and out['lines'][1]['extended'] == 400
    estimating_edits.apply(m, 'labor_binding', 'one', {'crew_id': 'crew', 'units_per_hour': 20})
    assert pricing.price_model(m, pricing.STUB)['lines'][0]['extended'] == 200


def test_hourly_labor_is_worker_time_not_crew_time():
    m = model(estimate_lines=[EstimateLine(id='l', item='Fictional hourly labor', role='labor', unit='hr', qty=8)],
        addons=[EstimateAddon(id='a', name='Fictional supervision', unit='hr', qty=2, unit_cost=5)])
    out = pricing.price_model(m, pricing.STUB)
    assert out['totals']['crew_hours'] == 0 and out['totals']['worker_hours'] == 10


# The cost converts once; the line is its printed quantity (2 decimals) × its printed converted unit cost (2–4
# decimals), to the cent, as the grid prints it (e2e round 4). 1 m3 = 1.31 CY printed × $76.4555/CY = $100.16 — the
# quantity a contractor reads, not the $100.00 of an unprinted 1.30795 CY.
@pytest.mark.parametrize('price_unit,line_unit,qty,rate,expected', [
    ('sy', 'sf', 900, 27, 2700), ('m2', 'sf', 107.63910416709722, 10, 100),
    ('m', 'lf', 32.80839895013123, 10, 100), ('m3', 'cy', 1.3079506193143922, 100, 100.16),
    ('cy', 'cf', 27, 100, 100)])
def test_company_cost_physical_conversions_preserve_total(price_unit, line_unit, qty, rate, expected):
    costbook.put('items', 'item', {'name': 'Fictional material', 'unit': price_unit, 'unit_cost': rate})
    m = model(estimate_lines=[EstimateLine(id='l', item='Fictional material', role='finish', unit=line_unit, qty=qty)])
    out = pricing.price_model(m, {'source': 'fictional', 'items': {}})
    assert out['lines'][0]['extended'] == expected
    m.estimate_lines[0].cost_item_ref = 'item'
    assert pricing.price_model(m, pricing.STUB)['lines'][0]['extended'] == expected


@pytest.mark.parametrize('ref,raw,matched', [('deleted', None, 'costbook_ref_missing'),
    ('blank', {'name': 'Fictional', 'unit': 'sf'}, 'costbook_ref_unpriced'),
    ('wrong', {'name': 'Fictional', 'unit': 'sheet', 'unit_cost': 10}, 'costbook_unit_mismatch')])
def test_explicit_cost_reference_never_falls_through_to_a_placeholder(ref, raw, matched):
    if raw:
        costbook.put('items', ref, raw)
    m = model(estimate_lines=[EstimateLine(id='l', item='Fictional', role='finish', unit='sf', qty=100, cost_item_ref=ref)])
    out = pricing.price_model(m, pricing.STUB)
    assert out['lines'][0]['matched_by'] == matched and out['totals']['unpriced'] == 1
    assert out['lines'][0]['rate_issue']


def test_blank_unit_does_not_match_a_per_area_company_cost():
    costbook.put('items', 'item', {'name': 'Fictional material', 'unit': 'sf', 'unit_cost': 10})
    m = model(estimate_lines=[EstimateLine(id='l', item='Fictional material', role='finish', unit='', qty=10)])
    assert pricing.price_model(m, {'source': 'fictional', 'items': {}})['lines'][0]['extended'] is None


@pytest.mark.parametrize('basis', ['cost', 'sell'])
@pytest.mark.parametrize('credit', [-100, -99.99, -150])
def test_exempt_credit_cannot_erase_taxable_material(basis, credit):
    m = model()
    steps = [{'id': 'tax', 'kind': 'tax', 'categories': ['material'], 'rate_pct': 10, 'basis': basis}]
    result = markup.rollup(m, {'material': 100 + credit}, {'travel_cost': 0}, steps, taxable={'material': 100})
    assert result['tax'] == 10 and result['bid_total'] == round(100 + credit + 10, 2)


def test_taxable_credit_reduces_tax_while_exempt_credit_does_not():
    m = model()
    steps = [{'id': 'tax', 'kind': 'tax', 'categories': ['material'], 'rate_pct': 10, 'basis': 'sell'}]
    result = markup.rollup(m, {'material': 0}, {'travel_cost': 0}, steps, taxable={'material': 0})
    assert result['tax'] == 0


def test_taxable_dollars_follow_cost_escalation_margin_and_sell_fee_on_net_zero():
    # Taxable 100 and exempt -100; both get 10% cost escalation, 20% margin,
    # then 10% sell fee. Tax base is 100 × 1.1 / .8 × 1.1 = 151.25.
    steps = [
        {'id': 'escalation', 'kind': 'cost', 'categories': ['material'], 'rate_pct': 10},
        {'id': 'margin', 'kind': 'margin', 'categories': ['material'], 'rate_pct': 20},
        {'id': 'fee', 'kind': 'sell', 'categories': ['material'], 'rate_pct': 10, 'basis': 'sell'},
        {'id': 'tax', 'kind': 'tax', 'categories': ['material'], 'rate_pct': 10, 'basis': 'sell'},
    ]
    result = markup.rollup(model(), {'material': 0}, {'travel_cost': 0}, steps, taxable={'material': 100})
    assert result['tax'] == 15.13 and result['bid_total'] == 15.13


def test_by_others_unpriced_scope_does_not_block_readiness():
    m = model(scope_items=[ScopeItem(id='s')])
    result = readiness.compute(m, pricing={'stub_lines': 0, 'lines': [
        {'item': 'Fictional other contractor', 'extended': None, 'by_others': True}]})
    assert all(check['key'] != 'unpriced' for check in result['checks'])


def test_single_container_round_does_not_buy_a_third_pack_from_float_noise():
    # 100 × (1 + 10%) / 55 is exactly two packs. Binary floats make it
    # 2.0000000000000004; the purchase quantity must still be two.
    m = model(scope_items=[ScopeItem(id='s', trade='paint', measure=Measure(area_sf=100),
        buildup=[BuildupComponent(item='Fictional pack', role='finish', unit='bag', coverage=55, waste_pct=.1)])])
    takeoff.run_takeoff(m)
    assert m.estimate_lines[0].qty == 2


def test_job_wide_container_round_cannot_drop_real_fractional_demand():
    m = model(scope_items=[ScopeItem(id=str(i), trade='paint', measure=Measure(area_sf=500000.2),
        buildup=[BuildupComponent(item='Fictional pack', role='finish', unit='bag', coverage=1000000)]) for i in range(2)])
    takeoff.run_takeoff(m)
    assert sum(line.qty for line in m.estimate_lines) == 2


@pytest.mark.parametrize('need,result', [(1e-10, 1), (1.00000001, 2), (2.0000000000000004, 2), (0, 0)])
def test_purchase_ceiling_preserves_small_positive_demands(need, result):
    assert takeoff._purchase_ceil(need) == result
