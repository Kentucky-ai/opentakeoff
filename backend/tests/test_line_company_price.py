"""Estimate: a door line priced with "Use a company price" (tester 2026-12-15, fictional). The pick was stored as a bare
price for this bid (finish_price_overrides): the line read "this bid only" and the Library item's labor twin, with its
install hours, never came with it. The pick now binds the line to that Library item (line_override cost_item): the line
is priced from it and its labor twin is the line's labor, waiting for a rate (offered, never applied by itself)."""
import costbook
import estimating_edits
import pricing
from modules.estimator_guide.engines import takeoff
from modules.estimator_guide.model import BuildupComponent, Measure, ScopeItem, WorksheetModel
from test_library_drop import client  # noqa: F401  (fixture)


def _items(client):
    for item_id, body in (('wddoor00001', {'name': 'Fictional wood door 3068', 'code': 'DR-WD-3068', 'unit': 'ea', 'unit_cost': 310}),
                          ('wddoorlab01', {'name': 'Fictional wood door 3068', 'code': 'DR-WD-3068', 'unit': 'ea', 'category': 'labor',
                                           'hours_per_unit': 1.5}),
                          ('duct8000001', {'name': 'Fictional round spiral duct 8in', 'unit': 'ea', 'unit_cost': 6.4})):
        r = client.put(f'/api/library/costbook/items/{item_id}', json=body)
        assert r.status_code == 200, r.text


def _model():
    # a door condition from a schedule: its line is the schedule's words, nothing in the Library by that name
    m = WorksheetModel(project_id='company-price-p1', scope_items=[ScopeItem(
        id='d1', trade='doors', finish_tag='D-2', measure=Measure(count=6), buildup=[
            BuildupComponent(item='Door type D-2 wood 3-0x6-8', role='finish', unit='ea', basis='count')])])
    takeoff.run_takeoff(m)
    return m


def test_a_company_price_binds_the_line_to_the_library_item_and_its_labor(client):
    _items(client)
    m = _model()
    out = pricing.price_model(m, {'source': 'fictional', 'items': {}})
    door = next(ln for ln in out['lines'] if ln['role'] == 'finish')
    assert door['unit_price'] is None
    # "Use a company price" → the wood door item
    estimating_edits.validate('line_override', door['line_key'], {'cost_item': 'wddoor00001'}, m)
    estimating_edits.apply(m, 'line_override', door['line_key'], {'cost_item': 'wddoor00001'})
    out = pricing.price_model(m, {'source': 'fictional', 'items': {}})
    door = next(ln for ln in out['lines'] if ln['role'] == 'finish')
    assert door['unit_price'] == 310.0 and door['cost_item_ref'] == 'wddoor00001'
    assert door['matched_by'] != 'override', 'the Library\'s price, not a price for this bid only'
    labor = [ln for ln in out['lines'] if ln['role'] == 'labor']
    assert len(labor) == 1 and labor[0]['cost_item_ref'] == 'wddoorlab01' and labor[0]['labor_twin_of'] == door['line_key']
    assert labor[0]['hours_per_unit'] == 1.5 and labor[0]['unit_price'] is None, 'its labor waits for a rate, never $0'
    assert not costbook.load()['items']['wddoorlab01'].get('labor_class_id'), 'offered, never applied by itself'
    # cleared: the line is as it was
    estimating_edits.apply(m, 'line_override', door['line_key'], {'cost_item': ''})
    out = pricing.price_model(m, {'source': 'fictional', 'items': {}})
    assert next(ln for ln in out['lines'] if ln['role'] == 'finish')['unit_price'] is None


def test_only_a_material_item_of_the_library_binds(client):
    import company_library as lib
    import pytest
    _items(client)
    m = _model()
    for bad in ('wddoorlab01', 'no-such-item'):
        with pytest.raises(lib.LibraryError):
            estimating_edits.validate('line_override', 'k', {'cost_item': bad}, m)
