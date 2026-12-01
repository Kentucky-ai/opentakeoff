"""Larger finishing jobs: selected SKU orders, partial prep and explicit material systems."""
import copy
import json
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
import main, store, readiness
from conftest import put_ann
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import BuildupComponent, Measure, ScopeItem, WorksheetModel
from modules.estimator_guide.engines.takeoff import run_takeoff
from suites.flooring.purchase import PurchaseCalculation
from test_tile_plan import _doc as tile_doc
from test_roll_plan import _doc as roll_doc


def calc(**kw):
    return PurchaseCalculation(mode=kw.pop('mode','coverage'),basis=kw.pop('basis','area_sf'),unit=kw.pop('unit','bag'),source_ref='Fictional supplier control',**kw)

def component(profile, item='Control material', role='finish'):
    return BuildupComponent(key=item,item=item,role=role,unit=profile.unit,basis=profile.basis,coverage=profile.coverage(),purchase_calculation=profile)

def test_partial_prep_uses_measured_fraction_and_stated_average_depth():
    p=calc(mode='yield',depth_in=.25,yield_cf=.5,units_per_batch=1,area_fraction=.25)
    # 1200 SF * 25% * .25in /12 / .5CF = 12.5 -> 13 bags; no density/default depth.
    si=ScopeItem(id='p',finish_tag='LVT',flooring_type='lvt',measure=Measure(area_sf=1200),buildup=[component(p,role='self_leveler')])
    m=run_takeoff(WorksheetModel(project_id='p',scope_items=[si]))
    assert m.estimate_lines[0].qty==13
    assert any('25%' in n for n in m.estimate_lines[0].notes)
    si.measure.area_sf=1600
    assert run_takeoff(m).estimate_lines[0].qty==17
    p=calc(mode='measure',unit='sf',area_fraction=.25)
    si.buildup=[component(p,role='prep')]
    assert run_takeoff(m).estimate_lines[0].qty==400
    with pytest.raises(ValidationError):calc(basis='manual',manual_measure_unit='lf',coverage_per_unit=8,coats=1,area_fraction=.25)


def mixed_scope():
    orders=[{'sku_id':'field','name':'Field tile','order_sf':620,'pieces':310,'net_sf':600},
            {'sku_id':'accent','name':'Accent tile','order_sf':420,'pieces':420,'net_sf':400}]
    si=ScopeItem(id='s',finish_tag='CT',flooring_type='porcelain',measure=Measure(area_sf=1000,tile_plan='figured',tile_order_sf=620,tile_order_pieces=310,tile_net_sf=600,tile_sku_orders=orders),
        buildup=[component(calc(unit='carton',coverage_per_unit=20,coats=1,tile_sku_id='field'),'Field tile'),
                 component(calc(unit='pallet',coverage_per_unit=100,coats=1,tile_sku_id='accent'),'Accent tile')])
    return si


def test_each_tile_sku_has_its_own_pack_and_net_without_extra_waste():
    si=mixed_scope()
    si.buildup[0].waste_pct=.1
    m=run_takeoff(WorksheetModel(project_id='p',scope_items=[si]))
    assert [(l.qty,l.unit,l.base_qty) for l in m.estimate_lines]==[(31,'carton',600),(5,'pallet',400)]
    assert 'net 600 SF' in m.estimate_lines[0].qty_note
    assert 'net 400 SF' in m.estimate_lines[1].qty_note
    assert all(l.waste_pct==0 for l in m.estimate_lines)
    si.buildup[0].purchase_calculation.tile_sku_id='missing'
    m=run_takeoff(m)
    assert m.estimate_lines[0].needs_qty and m.estimate_lines[0].qty is None


def test_ambiguous_missing_and_duplicated_skus_cannot_look_complete():
    si=mixed_scope();si.buildup[0].purchase_calculation.tile_sku_id=''
    m=run_takeoff(WorksheetModel(project_id='p',scope_items=[si]))
    assert m.estimate_lines[0].qty is None
    check=next(c for c in readiness.compute(m)['checks'] if c['key'].startswith('tile_skus_'))
    assert check['status']=='block' and 'Field tile' in check['detail']
    si.buildup[0].purchase_calculation.tile_sku_id='field'
    si.buildup.append(copy.deepcopy(si.buildup[0]))
    assert any(c['status']=='block' and 'duplicate' in c['detail'] for c in readiness.compute(m)['checks'])


def test_terrazzo_complete_system_plus_loose_mix_is_visible_double_count():
    si=ScopeItem(id='tz',finish_tag='TZ',flooring_type='terrazzo',labor_class='epoxy',measure=Measure(area_sf=1000),buildup=[
        component(calc(mode='yield',unit='kit',depth_in=.375,yield_cf=.5,units_per_batch=1,terrazzo_part='complete_system'),'Complete kit'),
        component(calc(mode='yield',unit='lb',depth_in=.375,yield_cf=.5,units_per_batch=25,terrazzo_part='binder'),'Binder')])
    m=run_takeoff(WorksheetModel(project_id='p',scope_items=[si]))
    assert any(c['key']=='terrazzo_system_tz' and c['status']=='block' for c in readiness.compute(m)['checks'])
    si.buildup.pop(0)
    assert any(c['key']=='terrazzo_components_tz' and c['status']=='warn' for c in readiness.compute(m)['checks'])
    m.labor_only=True
    assert not any(c['key'].startswith('terrazzo_') for c in readiness.compute(m)['checks'])


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'PROJECTS_DIR',tmp_path)
    (tmp_path/'p1').mkdir();(tmp_path/'p1'/'project.json').write_text(json.dumps({'id':'p1','name':'Fictional larger finishing job'}))
    import pdfdoc
    source=tmp_path/'p1'/'source';source.mkdir()
    with pdfdoc.open() as pdf:
        for _ in range(4): pdf.new_page(width=300,height=300)
        pdf.save(source/'A.pdf')
    pipeline.save_model('p1',WorksheetModel(project_id='p1',scope_items=[ScopeItem(id='SI-cpt5',finish_tag='CPT-5',flooring_type='carpet')]))
    return TestClient(main.app)


def test_cut_that_exceeds_stock_never_prices_as_a_valid_plan(client):
    doc=copy.deepcopy(roll_doc());doc['roll_plans'][0]['oversize']=True
    assert put_ann(client,doc).status_code==200
    r=client.post('/api/projects/p1/canvas/commit');assert r.status_code==200,r.text
    m=client.get('/api/projects/p1/model').json()
    finish=next(l for l in m['estimate_lines'] if l['role']=='finish')
    assert finish['needs_qty'] and finish['qty'] is None
    assert any('stock roll' in n for n in finish['notes'])
    assert any(c['status']=='block' and c['key'].startswith('roll_stock_') for c in readiness.compute(pipeline.load_model('p1'))['checks'])


def test_malformed_roll_area_is_not_a_discounted_purchase(client):
    doc=copy.deepcopy(roll_doc());doc['roll_plans'][0]['order_sf']/=9
    assert put_ann(client,doc).status_code==200
    assert client.post('/api/projects/p1/canvas/commit').status_code==200
    m=client.get('/api/projects/p1/model').json()
    assert any('inconsistent' in s['measure']['roll_plan_note'] for s in m['scope_items'])


def test_tile_sku_payload_survives_commit(client):
    doc=copy.deepcopy(tile_doc());setup=doc['conditions'][0]['tile_setup'];sid=setup['skus'][0]['id']
    doc['tile_plans'][0]['sku_orders']=[{'sku_id':sid,'name':'Control tile','order_sf':700,'pieces':350,'net_sf':602.5}]
    assert put_ann(client,doc).status_code==200
    assert client.post('/api/projects/p1/canvas/commit').status_code==200
    m=client.get('/api/projects/p1/model').json()
    si=next(s for s in m['scope_items'] if s['finish_tag']=='WT-1')
    assert si['measure'].get('tile_sku_orders'), si['measure']
    assert si['measure']['tile_sku_orders'][0]['order_sf']==700
    doc['tile_plans'][0]['sku_orders']*=2
    assert put_ann(client,doc).status_code==200
    assert client.post('/api/projects/p1/canvas/commit').status_code==200
    assert next(s for s in client.get('/api/projects/p1/model').json()['scope_items'] if s['finish_tag']=='WT-1')['measure']['tile_plan']=='error'


def test_terrazzo_cove_is_not_resilient_base_or_heat_welded_labor():
    from modules.estimator_guide.doc_conditions import needs_for, family_of, decision_group
    assert needs_for('base','terrazzo_cove')==['sealer']
    assert family_of('base','terrazzo_cove')=='terrazzo'
    assert decision_group('base','terrazzo_cove','sealer')=='terrazzo'
    m=run_takeoff(WorksheetModel(project_id='p',scope_items=[ScopeItem(id='b',finish_tag='TZB',flooring_type='base',labor_class='terrazzo_cove',measure=Measure(perimeter_lf=100))]))
    labor=[l for l in m.estimate_lines if l.role=='labor']
    assert len(labor)==2 and all(l.qty==100 and l.unit=='lf' for l in labor)
    assert not any('Vinyl' in l.item or 'weld' in l.item for l in labor)


def test_partial_treatment_inputs_do_not_collapse_when_carriers_merge():
    a=component(calc(coverage_per_unit=100,coats=1,area_fraction=.25),'Shared treatment',role='prep').model_dump(mode='json')
    b=component(calc(coverage_per_unit=100,coats=1),'Shared treatment',role='prep').model_dump(mode='json')
    rows=main._merge_buildups([('a',[a]),('b',[b])],{'a':{'area_sf':1000},'b':{'area_sf':1000}},{'a':'A','b':'B'})
    assert len(rows)==2 and all(r['basis_qty']==1000 for r in rows)
    si=ScopeItem(id='s',finish_tag='P',flooring_type='lvt',measure=Measure(area_sf=2000),buildup=rows)
    assert [l.qty for l in run_takeoff(WorksheetModel(project_id='p',scope_items=[si])).estimate_lines]==[3,10]


def test_treatment_play_keeps_its_supplier_calculation_when_accepted_on_wall():
    from modules.estimator_guide.doc_conditions import _play_fields
    row=component(calc(coverage_per_unit=200,coats=2,area_fraction=.5),role='prep').model_dump(mode='json')
    patch=_play_fields(row,{'id':'play','name':'Control treatment','trigger':{'need':'prep'}},'wall_sf')
    assert patch['purchase_calculation']['source_ref']=='Fictional supplier control'
    assert patch['purchase_calculation']['basis']=='wall_sf'
    accepted=BuildupComponent(**patch)
    si=ScopeItem(id='s',finish_tag='W',flooring_type='porcelain',measure=Measure(wall_sf=1200),buildup=[accepted])
    assert run_takeoff(WorksheetModel(project_id='p',scope_items=[si])).estimate_lines[0].qty==6


def test_patterned_cut_off_its_column_cannot_be_a_valid_order(client):
    doc=copy.deepcopy(roll_doc());doc['roll_plans'][0]['off_column_lanes']=2
    assert put_ann(client,doc).status_code==200
    assert client.post('/api/projects/p1/canvas/commit').status_code==200
    m=pipeline.load_model('p1')
    assert next(l for l in m.estimate_lines if l.role=='finish').qty is None
    assert any(c['key'].startswith('roll_layout_') and c['status']=='block' for c in readiness.compute(m)['checks'])


def test_same_label_purchase_rows_have_independent_overrides_and_reviews():
    import pricing
    from estimating_edits import apply
    si=mixed_scope()
    for row in si.buildup:
        row.item='Shared tile label'
    m=run_takeoff(WorksheetModel(project_id='p',scope_items=[si]))
    keys=[pricing.line_key(l) for l in m.estimate_lines]
    assert len(set(keys))==2
    apply(m,'line_override',keys[0],{'qty':99,'description':'Field only'})
    priced=pricing.price_model(m,{'source':'fictional','items':{}})['lines']
    assert [l['qty'] for l in priced]==[99,5]
    assert 'description' not in priced[1]
    apply(m,'line_review',None,{'keys':{keys[0]:priced[0]['review_sig']},'by':'Test estimator','at':'test'})
    priced=pricing.price_model(m,{'source':'fictional','items':{}})['lines']
    assert priced[0]['review']['current'] and 'review' not in priced[1]
    si.measure.area_sf=1200
    si.buildup[0].purchase_calculation.source_ref='Updated citation only'
    run_takeoff(m)
    assert [pricing.line_key(l) for l in m.estimate_lines]==keys
    si.buildup[0].purchase_calculation.tile_sku_id='accent'
    run_takeoff(m)
    assert pricing.line_key(m.estimate_lines[0])!=keys[0]
    from modules.estimator_guide.model import EstimateLine
    assert pricing.line_key(EstimateLine(id='x',scope_item_ref='s',item='Legacy material',role='finish',unit='sf'))=='s::legacy material::finish'


@pytest.mark.parametrize('ownership,blocked',[('contractor',True),('owner_furnished',False),('by_others',False)])
def test_purchase_sku_checks_respect_declared_package_material_responsibility(ownership,blocked):
    si=mixed_scope();si.work_package_id='flooring';si.buildup.pop()
    model=run_takeoff(WorksheetModel(project_id='p',scope_items=[si]))
    project={'work_packages':[{'id':'flooring','label':'Flooring','trade':'flooring','suite_id':'flooring','scope_ownership':ownership}]}
    checks=readiness.compute(model,project)['checks']
    assert any(c['key'].startswith('tile_skus_') and c['status']=='block' for c in checks)==blocked
