import copy
from condition_defaults import stamp,reconcile


def test_trade_change_removes_untouched_defaults_and_preserves_edited_and_new_lines():
    condition={'id':'c','trade':'flooring','buildup':[
        {'key':'default','item':'Fictional finish','src':'document','unit':'sf','basis':'area_sf'},
        {'key':'edited','item':'Fictional labor','src':'labor','unit':'sf','basis':'area_sf'}]}
    stamp(condition);before={'conditions':[copy.deepcopy(condition)]}
    condition['trade']='roofing'
    condition['buildup'][1].update(src='edited',unit='lf',basis='perimeter_lf')
    condition['buildup'].append({'key':'new','item':'Fictional gutter labor','unit':'lf','basis':'perimeter_lf'})
    reconcile(before,{'conditions':[condition]})
    assert [r['key'] for r in condition['buildup']]==['edited','new']
    assert condition['buildup_review']['retained_keys']==['edited']


def test_legacy_untouched_defaults_clear_but_personal_or_uncertain_lines_need_review():
    rows=[{'key':'old','src':'labor','unit':'sf','basis':'area_sf'},
          {'key':'personal','src':'manual','unit':'lf','basis':'perimeter_lf'},
          {'key':'uncertain','unit':'sf','basis':'area_sf'}]
    before={'conditions':[{'id':'c','buildup':copy.deepcopy(rows)}]}
    after={'conditions':[{'id':'c','trade':'plumbing','buildup':rows}]}
    reconcile(before,after)
    condition=after['conditions'][0]
    assert [r['key'] for r in condition['buildup']]==['personal','uncertain']
    assert condition['buildup_review']['previous_trade']=='flooring'


from test_add_remove_condition import client


def test_saved_trade_change_clears_generated_floor_lines_and_keeps_custom_work(client):
    c,_=client
    response=c.post('/api/projects/p1/canvas/add-condition',json={'tag':'Fictional floor','flooring_type':'lvt'})
    assert response.status_code==200,response.text
    url='/api/projects/p1/canvas/annotations'
    document=c.get(url).json();condition=document['conditions'][0]
    assert condition['buildup'] and all('default_binding' in r for r in condition['buildup'])
    condition['buildup'].append({'key':'manual','item':'Fictional custom allowance','src':'manual','basis':'manual','unit':'ls'})
    document['base_rev']=document['rev'];assert c.put(url,json=document).status_code==200
    document=c.get(url).json();document['base_rev']=document['rev']
    document['conditions'][0].update(trade='roofing',measure_kind='linear')
    assert c.put(url,json=document).status_code==200
    saved=c.get(url).json()['conditions'][0]
    assert [r['key'] for r in saved['buildup']]==['manual']
    assert saved['buildup_review']['retained_keys']==['manual']
