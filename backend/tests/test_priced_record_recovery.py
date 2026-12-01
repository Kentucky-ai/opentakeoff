"""Price evidence fragments preserve exact values, snapshot and reader scope."""
import hashlib
import json

import pytest
from fastapi.testclient import TestClient

import agent_tools
import main


def pricing():
    return {'stub':False, 'currency':'USD', 'rev':4,
        'lines':[{'id':'large', 'item':('Fictional "é\\" qualification. '*350)+'Final exclusion stays unpriced.',
                  'role':'labor', 'qty':None, 'unit':'lf', 'unit_price':128, 'extended':None,
                  'needs_qty':True, 'matched_by':'override'},
                 {'id':'next', 'item':'Another line', 'role':'labor', 'qty':2,
                  'unit':'lf','unit_price':3,'extended':6}],
        'totals':{'bid_total':6}}


def test_price_source_cards_never_invent_zero_unresolved_lines():
    page=agent_tools._view_priced_summary(pricing(),{'line_offset':0})
    card=agent_tools.summarize('estimate_summary',{}, {'json':page})
    assert 'need review' in card and '0 line(s) need attention' not in card
    part={**page,'lines':[],'record_text':{'text':'partial'}}
    card=agent_tools.summarize('estimate_summary',{}, {'json':part})
    assert 'partial priced-line details' in card and 'still need review' in card
    assert 'review status unavailable' in agent_tools.summarize('estimate_summary',{},
        {'json':{'totals':{'bid_total':6}}})


def test_priced_line_reconstructs_exactly_then_advances_with_same_scope(monkeypatch):
    raw=pricing(); before=json.dumps(raw,sort_keys=True)
    monkeypatch.setattr(main,'priced_estimate',lambda *a,**kw:raw)
    client=TestClient(main.app)
    args={'line_offset':0,'line_limit':2,'line_role':'labor','live':True}
    first=agent_tools._view_priced_summary(raw,args)
    blocked=json.loads(agent_tools.result_text(first,8000))
    assert blocked['blocked_line_id']=='large' and blocked['next_offset']==0
    fragments=[]
    for _ in range(20):
        args=blocked['next_tool']['arguments']
        assert args['live'] and args['line_role']=='labor' and args['line_limit']==2
        response=client.get('/api/projects/p1/priced-estimate/sources',params=args)
        assert response.status_code==200,response.text
        blocked=json.loads(agent_tools.result_text(response.json(),8000))
        assert blocked['lines']==[] and not blocked['coverage']['complete']
        part=blocked['record_text']; assert part['offset']==len(''.join(fragments))
        fragments.append(part['text'])
        if not part['has_more']:break
    else:pytest.fail('Fragment recovery never finished')
    text=''.join(fragments)
    assert json.loads(text)==first['lines'][0]
    assert hashlib.sha256(text.encode()).hexdigest()==part['sha256']
    next_args=blocked['next_tool']['arguments']
    assert next_args['line_offset']==1 and 'offset' not in next_args
    assert 'record_text_offset' not in next_args and 'expected_record_sha256' not in next_args
    last=client.get('/api/projects/p1/priced-estimate/sources',params=next_args).json()
    assert last['lines'][0]['id']=='next' and not last['has_more']
    assert json.dumps(raw,sort_keys=True)==before


def test_priced_line_continuation_rejects_changed_rates_and_record_hash(monkeypatch):
    raw=pricing(); monkeypatch.setattr(main,'priced_estimate',lambda *a,**kw:raw)
    client=TestClient(main.app); path='/api/projects/p1/priced-estimate/sources'
    first=agent_tools._view_priced_summary(raw,{'line_offset':0})
    args=json.loads(agent_tools.result_text(first,8000))['next_tool']['arguments']
    assert client.get(path,params={**args,'expected_record_sha256':'0'*64}).status_code==409
    assert client.get(path,params={k:v for k,v in args.items() if k!='expected_pricing_revision'}).status_code==422
    for extra in ({'record_text_offset':1,'expected_record_sha256':None},
                  {'record_text_chars':2001},{'record_text_offset':999999}):
        params={k:v for k,v in {**args,**extra}.items() if v is not None}
        assert client.get(path,params=params).status_code==422
    raw['lines'][1]['unit_price']=99
    assert client.get(path,params=args).status_code==409


@pytest.mark.parametrize('field,value', [('line_role','finish'),('line_finish_tag','changed'),
                                       ('live',True)])
def test_fragment_scope_changes_cannot_silently_reuse_snapshot(monkeypatch,field,value):
    raw=pricing()
    if field=='live':
        # The two views are intentionally different priced snapshots.
        saved={**raw,'freeze':{'number':1,'live':False}}
        live={**raw,'freeze':{'number':1,'live':True},'rev':5}
        monkeypatch.setattr(main,'priced_estimate',lambda *a,**kw:live if kw.get('live') else saved)
        raw=saved
    else:
        monkeypatch.setattr(main,'priced_estimate',lambda *a,**kw:raw)
    page=agent_tools._view_priced_summary(raw,{'line_offset':0})
    args=json.loads(agent_tools.result_text(page,8000))['next_tool']['arguments']
    assert args['live'] is False
    response=TestClient(main.app).get('/api/projects/p1/priced-estimate/sources',params={**args,field:value})
    assert response.status_code==409
