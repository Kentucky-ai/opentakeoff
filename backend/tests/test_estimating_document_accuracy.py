"""Independent checks across the bid, its scenarios and exported documents."""
import openpyxl
import pytest

import accounting_export
import bidsheet_export
import html

import bid_summary
import pricing
import proposal_export
import settings
import takeoff_export
from modules.estimator_guide.engines.takeoff import run_takeoff
from modules.estimator_guide.model import (
    BidAlternate, BuildupComponent, EstimateAddon, EstimateLine, Measure, ScopeItem, Travel, WorksheetModel,
)


def model(**fields):
    return WorksheetModel(**{'project_id': 'fictional-documents', 'labor_margin_pct': 0,
                             'material_margin_pct': 0, 'tax_rate_pct': 0, 'freight_rate_pct': 0, **fields})


def category_bid():
    m = model(equipment_margin_pct=50, estimate_lines=[
        EstimateLine(id='mat', item='Fictional material', role='finish', unit='ea', qty=100, cost_code='M'),
        EstimateLine(id='equip', item='Fictional equipment', role='equipment', cost_category='equipment', unit='day', qty=100, cost_code='E'),
    ])
    return m, pricing.price_model(m, pricing.STUB)


def test_category_margins_reach_every_bid_export_without_spreading_to_other_categories():
    m, priced = category_bid()
    ctx = proposal_export.build_context(m, {}, {}, priced)
    assert {line['id']: line['extended'] for line in ctx['material_lines']} == {'mat': 100, 'equip': 200}
    rows = bidsheet_export.build_rows(m, priced, None, prices='sell')
    assert {row['description']: row['total'] for row in rows if not row.get('section_header')} == {
        'Fictional material': 100, 'Fictional equipment': 200}
    data = takeoff_export.build(m, priced, {}, {}, prices='bid')
    assert {line['id']: line['extended'] for line in data['lines']} == {'mat': 100, 'equip': 200}
    budget = accounting_export.build(m, priced, {}, {}, [])
    assert {row['cost_code']: row['base_bid'] for row in budget['rows']} == {'M': '100.00', 'E': '200.00'}


def test_proposal_final_breakdown_does_not_double_nonmaterial_categories():
    m, priced = category_bid()
    ctx = proposal_export.build_context(m, {}, {}, priced)
    text = proposal_export.template_fields(ctx)['proposal_total'].text
    assert 'Materials: $100.00' in text and 'Equipment: $200.00' in text
    assert 'Materials bid: $300.00' not in text


def test_explicit_other_section_contains_each_cost_once():
    m, priced = category_bid()
    rows = bidsheet_export.build_rows(m, priced, {'sections': [{'name': 'Other', 'roles': ['finish', 'equipment']}]})
    assert len([row for row in rows if row.get('section_header')]) == 1
    assert sum(row.get('total') or 0 for row in rows) == 200


def test_duplicate_section_labels_merge_without_duplicating_costs():
    m, priced = category_bid()
    rows = bidsheet_export.build_rows(m, priced, {'sections': [
        {'name': 'Scope', 'roles': ['finish']}, {'name': 'Scope', 'roles': ['equipment']}]})
    assert len([row for row in rows if row.get('section_header')]) == 1
    assert sum(row.get('total') or 0 for row in rows) == 200


def test_legacy_bid_summary_counts_generated_travel_once(monkeypatch):
    monkeypatch.setattr(settings, 'get_settings', lambda: {'mileage_rate': 1, 'lodging_threshold_mi': 120})
    m = model(travel=Travel(one_way_miles=5, deployments=1), estimate_lines=[
        EstimateLine(id='l', item='Fictional labor', role='labor', unit='sf', qty=100)])
    priced = pricing.price_model(m, pricing.STUB)
    assert priced['totals']['bid_total'] == 110
    summary = bid_summary.build(m, priced, {}, {})
    assert summary['steps'][-1]['total'] == 110


def test_unpriced_addon_is_explicit_in_proposal_and_draft_banner():
    m = model(scope_items=[ScopeItem(id='s', finish_tag='X', measure=Measure(area_sf=10))],
              addons=[EstimateAddon(id='a', name='Fictional mobilization', qty=2)])
    priced = pricing.price_model(m, {'source': 'fictional', 'items': {}})
    ctx = proposal_export.build_context(m, {}, {}, priced)
    assert any('Fictional mobilization' in warning and 'NO PRICE' in warning for warning in ctx['warnings'])
    assert 'DRAFT' in proposal_export.template_fields(ctx)['draft_banner'].text


def test_one_unpriced_item_reads_in_the_singular():
    """Tester: "1 item has NO PRICE on file and are not in the total"."""
    m = model(scope_items=[ScopeItem(id='s', finish_tag='X', measure=Measure(area_sf=10))],
              addons=[EstimateAddon(id='a', name='Fictional mobilization', qty=2)])
    priced = pricing.price_model(m, {'source': 'fictional', 'items': {}})
    ctx = proposal_export.build_context(m, {}, {}, priced)
    said = [w for w in ctx['warnings'] if 'NO PRICE' in w]
    assert said and all(w.startswith('1 item has NO PRICE on file and is not in the total') for w in said), said
    m.addons.append(EstimateAddon(id='b', name='Fictional cleanup', qty=1))
    priced = pricing.price_model(m, {'source': 'fictional', 'items': {}})
    said = [w for w in proposal_export.build_context(m, {}, {}, priced)['warnings'] if 'NO PRICE' in w]
    assert said and all(w.startswith('2 items have NO PRICE on file and are not in the total') for w in said), said


def test_missing_quantity_is_explicit_in_workbook_warnings(tmp_path):
    m = model(scope_items=[ScopeItem(id='s', finish_tag='X', measure=Measure(), buildup=[
        BuildupComponent(item='Fictional labor', role='labor', unit='sf')])])
    run_takeoff(m)
    path = tmp_path / 'bid.xlsx'
    bidsheet_export.export(m, str(path), pricing={'source': 'fictional', 'items': {'fictional labor': 2}})
    book = openpyxl.load_workbook(path)
    assert 'Warnings' in book.sheetnames
    assert any('QUANTITY' in str(row[0].value) for row in book['Warnings'])


def test_missing_alternate_quantity_is_not_an_empty_zero_dollar_alternate():
    m = model(scope_items=[ScopeItem(id='s', finish_tag='X', measure=Measure(), buildup=[
        BuildupComponent(item='Fictional alternative labor', role='labor', unit='sf', alternate='altx')])],
        alternates=[BidAlternate(id='altx', label='ALT X')])
    result = pricing.price_model(m, {'source': 'fictional', 'items': {'fictional alternative labor': 2}})['alternates'][0]
    assert result['unpriced'] == 1 and result['lines'][0]['needs_qty']
    assert result['lines'][0]['base_qty'] == 0
    assert result['lines'][0]['alt_qty'] is None and result['lines'][0]['delta_qty'] is None
    assert not any('nothing is assigned' in note for note in result['notes'])


def test_unpriced_deduct_is_an_unknown_credit_not_a_free_deduct():
    m = model(scope_items=[ScopeItem(id='s', finish_tag='X', measure=Measure(area_sf=10), buildup=[
        BuildupComponent(item='Fictional material', role='finish', unit='sf', deduct_alternates=['altx'])])],
        alternates=[BidAlternate(id='altx', label='ALT X', kind='deduct')])
    result = pricing.price_model(m, {'source': 'fictional', 'items': {}})['alternates'][0]
    assert result['unpriced'] == 1
    assert result['lines'][0]['unpriced']


def test_material_allowance_keeps_its_own_category_margin():
    m, _ = category_bid()
    m.scope_items = [ScopeItem(id='s', finish_tag='X', measure=Measure(area_sf=100))]
    m.estimate_lines[0].scope_item_ref = 's'
    m.estimate_lines[0].unit = 'unit'
    m.finish_price_overrides = {'fictional material': 1}
    ctx = proposal_export.build_context(m, {}, {}, pricing.price_model(m, pricing.STUB))
    # a typed price prints as a price at its own category's margin (material, not the equipment margin), never as an
    # "Allowance" note beside the product (owner 2026-10-20)
    by_id = {line['id']: line for line in ctx['material_lines']}
    assert by_id['mat']['unit_price'] == 1 and by_id['mat']['extended'] == 100
    assert ctx['conditions'][0]['allowance'] is None


@pytest.mark.parametrize('margin', [0, 20, 50])
def test_generated_travel_does_not_inflate_explicit_travel_lines(monkeypatch, margin):
    monkeypatch.setattr(settings, 'get_settings', lambda: {'mileage_rate': 1, 'lodging_threshold_mi': 120})
    m = model(travel=Travel(one_way_miles=5, deployments=1), estimate_lines=[
        EstimateLine(id='travel', item='Fictional delivery', role='travel', cost_category='travel', qty=10, unit='ea')],
        markup_stack=[{'kind': 'margin', 'categories': ['travel'], 'rate_pct': margin}])
    priced = pricing.price_model(m, pricing.STUB)
    ctx = proposal_export.build_context(m, {}, {}, priced)
    expected = round(10 / (1 - margin / 100), 2)
    assert ctx['material_lines'][0]['extended'] == expected
    assert priced['totals']['travel_cost'] == 2 * expected
    budget = accounting_export.build(m, priced, {}, {}, [])
    assert sum(float(row['base_bid']) for row in budget['rows']) == priced['totals']['bid_total']


def test_offsetting_charges_and_credits_retain_their_category_margin():
    m = model(equipment_margin_pct=50, addons=[
        EstimateAddon(id='add', name='Fictional charge', section='equipment', qty=1, unit_cost=100),
        EstimateAddon(id='credit', name='Fictional credit', section='equipment', qty=1, unit_cost=-100, credit=True)])
    priced = pricing.price_model(m, {'source': 'fictional', 'items': {}})
    assert priced['totals']['bid_total'] == 0
    ctx = proposal_export.build_context(m, {}, {}, priced)
    assert [line['extended'] for line in ctx['material_lines']] == [200, -200]


def test_travel_credit_cancelling_generated_travel_retains_its_sell_value(monkeypatch):
    monkeypatch.setattr(settings, 'get_settings', lambda: {'mileage_rate': 1, 'lodging_threshold_mi': 120})
    m = model(travel=Travel(one_way_miles=5, deployments=1), addons=[
        EstimateAddon(id='credit', name='Fictional travel credit', section='travel', qty=1, unit_cost=-10, credit=True)],
        markup_stack=[{'kind': 'margin', 'categories': ['travel'], 'rate_pct': 50}])
    priced = pricing.price_model(m, {'source': 'fictional', 'items': {}})
    assert priced['totals']['bid_total'] == 0
    ctx = proposal_export.build_context(m, {}, {}, priced)
    assert ctx['material_lines'][0]['extended'] == -20


@pytest.mark.parametrize('issue', ['missing_cost_reference', 'tbd', 'formula'])
def test_incomplete_bid_cannot_lose_its_proposal_warning(issue):
    m = model(scope_items=[ScopeItem(id='s', finish_tag='X', measure=Measure(area_sf=10))])
    if issue == 'formula':
        m.addons = [EstimateAddon(id='a', name='Fictional formula', qty=2, unit_cost=3, qty_formula='1 / 0')]
    else:
        m.estimate_lines = [EstimateLine(id='m', item='Fictional material', role='finish', unit='sf', qty=10,
                                        scope_item_ref='s', cost_item_ref='missing' if issue == 'missing_cost_reference' else '',
                                        price_tbd=issue == 'tbd')]
    priced = pricing.price_model(m, {'source': 'fictional', 'items': {}})
    ctx = proposal_export.build_context(m, {}, {}, priced)
    assert ctx['warnings'] and ctx['incomplete']
    # The warning moved off the client document into the readiness panel (audit #6): it is an open item there, and
    # the Internal draft an estimator exports anyway carries it in its banner and notes.
    assert ctx['issues']
    assert 'INTERNAL DRAFT' in proposal_export.template_fields(proposal_export.as_internal(ctx))['draft_banner'].text
    assert ctx['warnings'][0] in proposal_export.render_html(proposal_export.as_internal(ctx))


def test_tbd_alternate_requires_a_price_even_when_quantity_is_known():
    m = model(scope_items=[ScopeItem(id='s', finish_tag='X', measure=Measure(area_sf=10), buildup=[
        BuildupComponent(item='Fictional selection', role='finish', unit='sf', alternate='altx', price_tbd=True)])],
        alternates=[BidAlternate(id='altx', label='ALT X')])
    result = pricing.price_model(m, {'source': 'fictional', 'items': {}})['alternates'][0]
    assert result['unpriced'] == 1


def test_takeoff_export_retains_responsibility_without_leaking_money():
    m, priced = category_bid()
    priced['lines'][0].update(work_package_id='p', scope_ownership='by_others',
                              cost_policy='opentakeoff.package_cost_policy.v1', by_others=True,
                              responsibility_pending=False, unit_price=None, extended=None)
    line = takeoff_export.build(m, priced, prices='none')['lines'][0]
    assert line['work_package_id'] == 'p' and line['by_others']
    assert 'unit_price' not in line and 'extended' not in line


def test_workbook_direct_cost_does_not_subtract_travel_margin(tmp_path):
    m = model(estimate_lines=[
        EstimateLine(id='mat', item='Fictional material', role='finish', unit='ea', qty=100),
        EstimateLine(id='travel', item='Fictional delivery', role='travel', cost_category='travel', qty=10, unit='ea')],
        markup_stack=[{'kind': 'margin', 'categories': ['travel'], 'rate_pct': 50}])
    path = tmp_path / 'travel.xlsx'
    bidsheet_export.export(m, str(path), pricing=pricing.STUB)
    ws = openpyxl.load_workbook(path).worksheets[0]
    rows = {row[4].value: row[7].value for row in ws if len(row) >= 8 and row[4].value}
    assert rows['Direct cost'] == 100
    assert rows['Travel'] == 20


def test_all_category_prices_reconcile_with_fees_and_final_rounding():
    from decimal import Decimal
    categories = ['labor', 'material', 'equipment', 'subcontract', 'other', 'travel']
    # Each category has $10 direct cost, 25% cost load and 50% margin:
    # $25 sell each. A 10% fee adds $15; rounding $165 up to $100 adds $35.
    m = model(estimate_lines=[EstimateLine(id=category, item=f'Fictional {category}',
        role='labor' if category == 'labor' else 'finish', cost_category=category, unit='ea', qty=10)
        for category in categories], markup_stack=[
            {'kind': 'cost', 'categories': categories, 'rate_pct': 25},
            {'kind': 'margin', 'categories': categories, 'rate_pct': 50},
            {'kind': 'sell', 'categories': categories, 'basis': 'sell', 'rate_pct': 10},
            {'kind': 'round', 'round_to': 100}])
    priced = pricing.price_model(m, pricing.STUB)
    assert priced['totals']['cost'] == 75 and priced['totals']['bid_total'] == 200
    assert all(row['extended'] == 25 for row in proposal_export.component_sell_lines(priced))
    assert sum(value for _, value in proposal_export._breakdown_rows(priced['totals'])) == 200
    budget = accounting_export.build(m, priced, {}, {}, [])
    assert sum(Decimal(row['base_cost']) for row in budget['rows']) == 75
    assert sum(Decimal(row['base_bid']) for row in budget['rows']) == 200


@pytest.mark.parametrize('from_canvas', [False, True])
def test_alternate_only_conditions_are_not_promised_in_base_proposal(from_canvas):
    m = model(scope_items=[ScopeItem(id='s', finish_tag='ALT-ONLY', measure=Measure(area_sf=10),
        alternate_only=from_canvas, buildup=[BuildupComponent(item='Fictional selection',
            role='finish', unit='sf', alternate='altx')])],
        alternates=[BidAlternate(id='altx', label='ALT X')])
    run_takeoff(m)
    ctx = proposal_export.build_context(m, {}, {}, pricing.price_model(m, pricing.STUB))
    assert not ctx['conditions'] and not ctx['inclusions']


def test_per_line_bid_summary_prints_the_margin_as_figured_line_by_line_not_base_times_rate():
    # drywall trade test (coordinator decision 1): under per-line rounding the margin is the sum of each line's margin,
    # so "base x 25%" printed beside it does not reproduce the amount; the step says it was figured line by line
    m = model(labor_margin_pct=25, estimate_lines=[
        EstimateLine(id=f'l{i}', item=f'Fictional labor {i}', role='labor', unit='sf', qty=q)
        for i, q in enumerate((3.33, 7.77, 1.11))])
    priced = pricing.price_model(m, pricing.STUB)
    assert proposal_export.per_line(priced['totals'])
    data = bid_summary.build(m, priced, {}, {})
    margins = [s for s in data['steps'] if s['kind'] == 'margin' and s['amount']]
    assert margins
    html_doc = bid_summary.render_html(data)
    row = next(r for r in html_doc.split('<tr>') if html.escape(margins[0]['name']) in r)
    assert 'figured line by line' in row
    assert f"{margins[0]['base']:,.2f}" not in row, "no base to multiply by the rate"
    assert f"{margins[0]['amount']:,.2f}" in row, "the amount is the sum of the line margins"
