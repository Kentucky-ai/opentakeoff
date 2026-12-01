"""Agents can inspect imported company costs without mutating the library."""
from fastapi.testclient import TestClient
import main
import costbook
import pytest


@pytest.fixture
def client(monkeypatch):
    revision=['original']
    rows=[{'id':str(i),'name':f'Fictional {i}','unit':'sf','unit_cost':1.25}for i in range(12)]
    monkeypatch.setattr(costbook,'summary',lambda:{'revision':revision[0],'items':rows,'crews':[]})
    return TestClient(main.app),rows,revision


def test_complete_company_records_are_paged_exactly_and_revision_bound(client):
    c,rows,rev=client; seen=[];offset=0
    while True:
        response=c.get('/api/library/costbook/records',params={'kind':'items','offset':offset,'limit':3,**({'expected_revision':'original'}if offset else {})})
        assert response.status_code==200,response.text
        data=response.json();seen.extend(data['records'])
        assert data['source']=='current_company_library' and data['coverage']['absence_claimed'] is False
        if not data['has_more']:break
        offset=data['next_offset']
    assert seen==sorted(rows,key=lambda r:r['id'])
    assert c.get('/api/library/costbook/records',params={'kind':'items','offset':3}).status_code==422
    rev[0]='changed'
    assert c.get('/api/library/costbook/records',params={'kind':'items','offset':3,'expected_revision':'original'}).status_code==409


def test_costbook_filter_retains_units_prices_and_total_scope(client):
    c,_,_=client
    d=c.get('/api/library/costbook/records',params={'kind':'items','q':'Fictional 11'}).json()
    assert d['total']==1 and d['collection_total']==12
    assert d['records'][0]['unit_cost']==1.25 and d['records'][0]['unit']=='sf'
    assert c.get('/api/library/costbook/records',params={'kind':'unknown'}).status_code==422


def test_large_company_record_can_be_recovered_without_changing_saved_values():
    import hashlib, json
    c = TestClient(main.app)
    item_id = 'fictionallargeitem'
    costbook.put('items', item_id, {
        'name': 'Unique oversized fixture', 'unit': 'sf', 'unit_cost': 1.25,
        'aliases': [f'Fictional long imported material alias {i}' for i in range(250)]})
    original = costbook._path().read_bytes()
    stored = costbook.load()['items'][item_id]
    params = {'kind': 'items', 'q': 'Unique oversized fixture'}
    first = c.get('/api/library/costbook/records', params=params).json()
    assert first['records'] == [] and first['blocked_record_offset'] == 0
    args = first['next_tool']['arguments']; parts = []; end = 0
    while True:
        response = c.get('/api/library/costbook/records', params=args)
        assert response.status_code == 200, response.text
        reply = response.json(); fragment = reply['record_text']
        assert fragment['offset'] == end and fragment['end_offset'] > end
        assert not reply['coverage']['complete'] and reply['coverage']['absence_claimed'] is False
        assert reply['source'] == 'current_company_library'
        parts.append(fragment['text']); end = fragment['end_offset']
        if not reply['has_more']:
            break
        args = reply['next_tool']['arguments']
    assert json.loads(''.join(parts)) == stored
    assert hashlib.sha256(''.join(parts).encode()).hexdigest() == fragment['sha256']
    assert costbook._path().read_bytes() == original
    # The very first suggested fragment is bound, so a real library edit
    # between discovery and recovery cannot mix versions.
    costbook.put('items', item_id, {**stored, 'aliases': [*stored['aliases'], 'changed']})
    assert c.get('/api/library/costbook/records', params=first['next_tool']['arguments']).status_code == 409


def test_assembly_components_keep_complete_formula_inputs_and_defaults(client,monkeypatch):
    import company_library
    template={'id':'fictional-assembly','name':'Fictional walls','trade':'paint',
              'params':{'coats':2},'parameter_definitions':{'coats':{'unit':'count'}},
              'components':[{'item':f'Fictional coat {i}','basis':'formula','qty_formula':'wall_sf * coats',
                             'coverage':100,'cost_item_ref':'fictional-paint'}for i in range(9)]}
    monkeypatch.setattr(company_library,'get_template',lambda kind,tid:template)
    c,_,_=client;offset=0;found=[];revision=None
    while True:
        d=c.get('/api/library/costbook/records',params={'kind':'assembly_components','template_id':template['id'],
              'limit':2,'offset':offset,**({'expected_revision':revision}if offset else {})}).json()
        assert d['template_metadata']['params']=={'coats':2}
        assert d['template_metadata']['parameter_definitions']==template['parameter_definitions']
        revision=d['revision'];found.extend(r['component']for r in d['records'])
        if not d['has_more']:break
        offset=d['next_offset']
    assert found==template['components']
    template['params']['coats']=3
    assert c.get('/api/library/costbook/records',params={'kind':'assembly_components','template_id':template['id'],
           'offset':2,'expected_revision':revision}).status_code==409
    assert c.get('/api/library/costbook/records',params={'kind':'assembly_components'}).status_code==422


def test_assembly_discovery_has_counts_and_exact_component_recovery_tool(client,monkeypatch):
    import company_library
    templates=[{'id':f'fictional-{i}','name':f'Assembly {i}','components':[{'item':'Fictional','basis':'area_sf'}]}for i in range(8)]
    monkeypatch.setattr(company_library,'list_templates',lambda kind:templates)
    c,_,_=client
    d=c.get('/api/library/costbook/records',params={'kind':'assembly_templates','limit':3}).json()
    assert d['total']==8 and d['next_offset']==3
    assert 'components' not in d['records'][0] and d['records'][0]['components_omitted']
    assert d['records'][0]['component_count']==1
    assert d['records'][0]['next_tool']['arguments']=={'kind':'assembly_components','template_id':'fictional-0'}
    assert c.get('/api/library/costbook/records',params={'kind':'assembly_templates','offset':3,'expected_revision':d['revision']}).status_code==200
    templates[0]['components'][0]['basis']='wall_sf'
    assert c.get('/api/library/costbook/records',params={'kind':'assembly_templates','offset':3,'expected_revision':d['revision']}).status_code==409


def test_large_assembly_metadata_is_refused_instead_of_silently_projected(client,monkeypatch):
    import company_library
    monkeypatch.setattr(company_library,'get_template',lambda *a:{'id':'fictional','params':{'detail':'x'*10000},'components':[]})
    c,_,_=client
    assert c.get('/api/library/costbook/records',params={'kind':'assembly_components','template_id':'fictional'}).status_code==413
    assert c.get('/api/library/costbook/records',params={'kind':'assembly_templates','template_id':'fictional'}).status_code==422


def test_library_discovery_directs_agent_to_exact_assembly_content(client,monkeypatch):
    import copy,agent_tools,company_library
    template={'id':'fixture-coating','name':'Generic coating kit','params':{'coats':3},
              'components':[{'item':'Fixture primer','basis':'wall_sf','coverage':200},
                            {'item':'Fixture topcoat','basis':'formula','qty_formula':'wall_sf * coats','coverage':150}]}
    data={'bidsheets':[],'templates':{'assembly':[None,template]},'defaults':{}}
    original=copy.deepcopy(data)
    discovery=agent_tools._view_library(data,{})
    item=discovery['templates']['assembly'][0]
    assert item['details_omitted'] and item['component_count']==2
    assert 'omitted' in discovery['note'] and 'name does not establish' in discovery['note']
    assert 'components' not in item and data==original
    monkeypatch.setattr(company_library,'get_template',lambda kind,tid:template if tid==template['id'] else None)
    response=client[0].get('/api/library/costbook/records',params=item['next_tool']['arguments'])
    assert response.status_code==200
    recovered=response.json()
    assert [r['component'] for r in recovered['records']]==template['components']
    assert recovered['template_metadata']['params']=={'coats':3}


def test_formula_expression_units_are_not_mislabeled_as_purchase_units(client,monkeypatch):
    import company_library
    component={'item':'Fixture board','unit':'sheet','basis':'formula','formula_unit':'1',
               'formula_dimension':'scalar','qty_formula':'wall_sf / (sheet_width_ft * sheet_length_ft)','coverage':1}
    monkeypatch.setattr(company_library,'get_template',lambda *a:{'id':'fixture-board','components':[component]})
    reply=client[0].get('/api/library/costbook/records',params={'kind':'assembly_components','template_id':'fixture-board'}).json()
    assert reply['records'][0]['component']==component
    assert reply['quantity_contract']['expression_unit_field']=='component.formula_unit'
    assert reply['quantity_contract']['purchase_unit_field']=='component.unit'
    assert reply['quantity_contract']['quantities_evaluated'] is False
    assert 'not necessarily the final order quantity' in reply['quantity_contract']['notice']


def test_advertised_coverage_rounding_matches_actual_quantity_engine(client,monkeypatch):
    import company_library
    from modules.estimator_guide.model import Measure
    from modules.estimator_guide.engines.takeoff import _component_qty_need
    component={'item':'Fixture board','unit':'sheet','basis':'manual','basis_qty':9.375,'coverage':1}
    monkeypatch.setattr(company_library,'get_template',lambda *a:{'id':'fixture-board','components':[component]})
    reply=client[0].get('/api/library/costbook/records',params={'kind':'assembly_components','template_id':'fixture-board'}).json()
    assert reply['quantity_contract']['coverage_order_rule']=='round_up_to_whole_purchase_units_when_coverage_is_positive'
    assert reply['quantity_contract']['rounding_authority']=='estimator_engine'
    _,order,need=_component_qty_need(component,Measure(),0,generic=True)
    assert need==9.375 and order==10
    assert reply['quantity_contract']['quantities_evaluated'] is False
