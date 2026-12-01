"""Independent supplier arithmetic, layout purchasing, and price-unit safety."""
import json
import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient
import main, store, pricing
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import BuildupComponent, ScopeItem, Measure, WorksheetModel, EstimateLine
from modules.estimator_guide.engines.takeoff import run_takeoff
from suites.flooring.purchase import PurchaseCalculation


def profile(mode='coverage', **kw):
    return PurchaseCalculation(mode=mode, basis=kw.pop('basis', 'area_sf'), unit=kw.pop('unit', 'carton'),
                               source_ref='Fictional supplier-input control', **kw)


def scope(ft, calc, area=1000, **measure):
    row = BuildupComponent(key='material', item='Fictional material', role='finish',
                          unit=calc.unit, basis=calc.basis, coverage=calc.coverage(), purchase_calculation=calc)
    return ScopeItem(id='si', finish_tag='FIN-1', flooring_type=ft,
        measure=Measure(area_sf=area, **measure), buildup=[row,
            BuildupComponent(key='labor', item='Installation labor', role='labor', unit='sf', basis='area_sf')])


def lines(si):
    m = run_takeoff(WorksheetModel(project_id='p', scope_items=[si]))
    return m, {l.role: l for l in m.estimate_lines}


def test_flooring_cartons_and_two_coat_adhesive_follow_new_measurements():
    calc = profile(coverage_per_unit=24, coats=1)
    si = scope('lvt', calc, area=1000)
    _, ls = lines(si)
    assert ls['finish'].qty == 42 and ls['labor'].qty == 1000
    si.measure.area_sf = 1200
    assert lines(si)[1]['finish'].qty == 50
    adhesive = profile(unit='gal', coverage_per_unit=300, coats=2)
    si.buildup[0] = BuildupComponent(item='Two-coat adhesive', role='adhesive', unit='gal', basis='area_sf',
        coverage=adhesive.coverage(), purchase_calculation=adhesive)
    assert lines(si)[1]['adhesive'].qty == 8  # 1200 SF × 2 coats / 300 SF/GAL


def test_terrazzo_kit_and_loose_component_yield_no_density_assumption():
    calc = profile('yield', unit='kit', depth_in=.375, yield_cf=.5, units_per_batch=1)
    assert calc.coverage() == 16
    si = scope('terrazzo', calc, area=629.29)
    _, ls = lines(si)
    assert ls['finish'].item == 'Fictional material'
    assert ls['finish'].qty == 40  # 629.29 × .375/12 / .5 = 39.330625 kits
    assert ls['labor'].qty == 629.29
    component = profile('yield', unit='lb', depth_in=.375, yield_cf=.5, units_per_batch=25)
    assert component.coverage() == .64
    assert lines(scope('terrazzo', component, area=629.29))[1]['finish'].qty == 984
    cement = profile('yield', unit='bag', depth_in=.5, yield_cf=.75, units_per_batch=1)
    assert lines(scope('terrazzo', cement, area=1050))[1]['finish'].qty == 59


def test_cove_uses_explicit_cove_run_and_height():
    calc = profile('cove', basis='perimeter_lf', unit='gal', height_in=6, coverage_per_unit=150, coats=2)
    row = BuildupComponent(item='Cove sealer', role='primer', basis='perimeter_lf', unit='gal',
                          coverage=calc.coverage(), purchase_calculation=calc)
    si = ScopeItem(id='base', finish_tag='TZB-1', flooring_type='base', measure=Measure(perimeter_lf=300), buildup=[row])
    assert lines(si)[1]['primer'].qty == 2  # 300 LF × .5 ft × 2 coats /150 SF per GAL
    with pytest.raises(ValidationError):
        profile('cove', unit='gal', height_in=6, coverage_per_unit=150, coats=2)


def test_tile_quote_prices_layout_cartons_without_double_waste():
    calc = profile(coverage_per_unit=15.5, coats=1)
    si = scope('porcelain', calc, area=602.5, tile_plan='figured', tile_order_sf=700,
               tile_net_sf=602.5, tile_order_pieces=350)
    si.buildup[0].waste_pct = .08
    _, ls = lines(si)
    assert (ls['finish'].qty, ls['finish'].unit, ls['finish'].waste_pct) == (46, 'carton', 0)
    assert ls['labor'].qty == 602.5
    assert 'quoted pack' in ls['finish'].qty_note
    assert any('Source: Fictional supplier-input' in n for n in ls['finish'].notes)
    # Existing unverified coverage keeps the established SF fallback until a quote is entered.
    si.buildup[0].purchase_calculation = None
    assert (lines(si)[1]['finish'].qty, lines(si)[1]['finish'].unit) == (700, 'sf')


def test_quoted_layout_packs_pool_by_product_but_not_different_pack_sizes():
    calc = profile(coverage_per_unit=100, coats=1)
    a = scope('porcelain', calc, area=100, tile_plan='figured', tile_order_sf=120, tile_net_sf=100, tile_order_pieces=60)
    b = a.model_copy(deep=True); b.id='b'; b.finish_tag='FIN-2'
    m = run_takeoff(WorksheetModel(project_id='p', scope_items=[a,b], container_rounding_mode='job'))
    assert sum(l.qty for l in m.estimate_lines if l.role == 'finish') == 3
    other = profile(coverage_per_unit=80, coats=1)
    b.buildup[0].purchase_calculation=other; b.buildup[0].coverage=80
    m = run_takeoff(WorksheetModel(project_id='p', scope_items=[a,b], container_rounding_mode='job'))
    assert sum(l.qty for l in m.estimate_lines if l.role == 'finish') == 4


def test_carpet_cut_plan_keeps_sy_and_support_materials_on_net():
    calc = profile('measure', unit='sy')
    si = scope('carpet', calc, area=1600, roll_plan='figured', roll_order_lf=160, roll_order_sf=1920, roll_net_sf=1600)
    _, ls = lines(si)
    assert ls['finish'].qty == 213.33  # 1920 SF /9, no extra whole-yard rounding
    assert ls['labor'].qty == 1600
    si.measure.roll_plan = 'stale'
    assert lines(si)[1]['finish'].needs_qty and lines(si)[1]['finish'].qty is None


@pytest.mark.parametrize('override', [{'coverage': 15}, {'unit':'bag'}, {'basis':'wall_sf'}])
def test_supplier_record_cannot_silently_drift_from_row(override):
    calc = profile(coverage_per_unit=24, coats=1)
    fields = dict(item='Material', unit='carton', basis='area_sf', coverage=24, purchase_calculation=calc)
    fields.update(override)
    with pytest.raises(ValidationError): BuildupComponent(**fields)


def test_boolean_and_missing_supplier_inputs_are_not_numbers():
    with pytest.raises(ValidationError): profile('yield', depth_in=True, yield_cf=.5, units_per_batch=1)
    with pytest.raises(ValidationError): profile(coverage_per_unit=24)
    with pytest.raises(ValidationError): profile(coverage_per_unit=24, coats=0)


def test_http_price_unit_binding_survives_unit_change_and_requires_new_quote(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'PROJECTS_DIR', tmp_path)
    root = tmp_path/'p'; root.mkdir()
    (root/'project.json').write_text(json.dumps({'id':'p','name':'Fictional purchase unit control'}))
    m = run_takeoff(WorksheetModel(project_id='p', scope_items=[ScopeItem(id='si', trade='general', finish_tag='FIN-1', measure=Measure(area_sf=100), buildup=[BuildupComponent(key='material',item='Material',role='finish',unit='sf',basis='area_sf')])]))
    pipeline.save_model('p',m)
    client = TestClient(main.app)
    response = client.post('/api/projects/p/edit', json={'target':'finish_price','fields':{'label':'Material','price':4,'unit':'sf'}})
    assert response.status_code == 200, response.text
    m = pipeline.load_model('p')
    assert m.price_override_units['material:material'] == 'sf'
    m.estimate_lines[0].unit='carton';m.estimate_lines[0].qty=5
    out=pricing.price_model(m,pricing.STUB)
    assert out['lines'][0]['unit_price'] is None and out['lines'][0]['matched_by']=='override_unit_mismatch'
    # SF and SY are compatible: the quoted unit is converted, never relabeled.
    m.estimate_lines[0].unit='sy'
    assert pricing.price_model(m,pricing.STUB)['lines'][0]['unit_price']==36
    response = client.post('/api/projects/p/edit', json={'target':'installed_price','fields':{'label':'Material','price':90,'unit':'sy'}})
    assert response.status_code == 200, response.text
    m = pipeline.load_model('p'); m.pricing_method='installed'
    assert m.price_override_units['installed:material'] == 'sy'
    assert pricing.price_model(m,pricing.STUB)['lines'][0]['unit_price'] == 10


def test_manual_cove_and_measured_allowance_keep_explicit_units():
    calc = profile('cove', basis='manual', manual_measure_unit='lf', unit='gal', height_in=6, coverage_per_unit=150, coats=2)
    row = BuildupComponent(item='Cove sealer', role='primer', basis='manual', basis_qty=300,
        unit='gal', coverage=calc.coverage(), purchase_calculation=calc)
    si = ScopeItem(id='base', finish_tag='TZB-1', flooring_type='base', buildup=[row])
    assert lines(si)[1]['primer'].qty == 2
    with pytest.raises(ValidationError):
        profile('cove', basis='manual', manual_measure_unit='sf', unit='gal', height_in=6, coverage_per_unit=150, coats=2)
    calc = profile('measure', basis='manual', manual_measure_unit='sf', unit='sy')
    si.buildup[0] = BuildupComponent(item='Allowance', role='finish', basis='manual', basis_qty=900, unit='sy', purchase_calculation=calc)
    assert lines(si)[1]['finish'].qty == 100


def test_installed_quote_cannot_relabel_sf_cost_as_carton_cost():
    m, ls = lines(scope('lvt', profile(coverage_per_unit=24, coats=1), area=1000))
    m.pricing_method='installed'; m.installed_prices={'fictional material': 10}
    m.price_override_units={'installed:fictional material':'sf'}
    out = pricing.price_model(m, pricing.STUB)
    finish = next(l for l in out['lines'] if l['role']=='finish')
    assert finish['unit_price'] is None
    assert 'new unit' in finish['rate_issue']
    m.price_override_units['installed:fictional material']='carton'
    assert next(l for l in pricing.price_model(m, pricing.STUB)['lines'] if l['role']=='finish')['unit_price'] == 10


def test_new_optional_purchase_fields_preserve_legacy_serialization():
    assert 'purchase_calculation' not in BuildupComponent(item='Legacy').model_dump()
    assert 'purchase_original_unit' not in EstimateLine(id='x').model_dump()
    assert 'price_override_units' not in WorksheetModel(project_id='p').model_dump()


def test_selected_purchase_product_survives_document_finish_identity():
    from modules.estimator_guide.model import FinishScheduleRow
    from canvas_fingerprint import condition_fingerprint
    import library
    calc = profile(coverage_per_unit=24, coats=1)
    si = scope('lvt', calc)
    m = run_takeoff(WorksheetModel(project_id='p', scope_items=[si],
        finish_schedule=[FinishScheduleRow(id='fs', tag='FIN-1', product='Document product')]))
    finish = next(l for l in m.estimate_lines if l.role == 'finish')
    assert finish.item == 'Fictional material'
    assert any('document finish identity:' in n and 'Document product' in n for n in finish.notes)
    data = si.buildup[0].model_dump(mode='json')
    assert library._play_buildup([data])[0]['purchase_calculation'] == data['purchase_calculation']
    cond = {'id': 'c', 'buildup': [data]}
    before = condition_fingerprint(cond, [])
    data['purchase_calculation']['source_ref'] = 'Updated quotation'
    assert condition_fingerprint(cond, []) != before


def test_purchase_inputs_survive_internal_json_and_estimate_workbook():
    import io
    from openpyxl import load_workbook
    import takeoff_export
    m, _ = lines(scope('terrazzo', profile('yield', unit='kit', depth_in=.375, yield_cf=.5, units_per_batch=1), area=629.29))
    data = takeoff_export.build(m, pricing.price_model(m, pricing.STUB), prices='cost')
    purchase = data['purchase_inputs'][0]
    assert (purchase['order_qty'], purchase['depth_in'], purchase['yield_cf'], purchase['units_per_batch']) == (40,.375,.5,1)
    assert purchase['source_ref'] == 'Fictional supplier-input control'
    book = load_workbook(io.BytesIO(takeoff_export.estimate_xlsx(data)))
    assert 'Purchase inputs' in book.sheetnames
    assert book['Purchase inputs'].cell(2,4).value == 40
    assert book['Purchase inputs'].cell(2,15).value == 'Fictional supplier-input control'
