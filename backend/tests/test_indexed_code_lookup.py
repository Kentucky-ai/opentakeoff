"""Text-code lookups deliver exact row context without inferring source facts."""
from copy import deepcopy

import pytest
from indexed_code_lookup import attach_rows
from assistant_citations import source_link


def match(tag='EP-1', section='FLOORING', text=''):
    return {'sheet':'drawing.pdf#18','title':{'text':'FINISH LEGEND'},'headers':['MARK','SIZE'],
            'row':{'key':tag,'section':section,'cells':{'SIZE':{'text':text,'bbox':[.6,.7,.8,.8]}},
                   'all_cells':{'MARK':{'text':tag,'bbox':[.1,.7,.2,.8]},'SIZE':{'text':text,'bbox':[.6,.7,.8,.8]}}}}


def test_exact_code_search_keeps_text_hits_and_cited_blank_category_cells():
    original={'q':'EP-1','hits':[{'text':'EP-1','sheet_id':'drawing.pdf#18','bbox_norm':[.1,.7,.2,.8]}]}
    before=deepcopy(original);calls=[]
    def lookup(options):
        calls.append(options)
        return {'matches':[match(section='BASE',text='6"'),match()], 'count':2,'has_more':False,'coverage':{'complete':True}}
    result=attach_rows(original,'EP-1',lookup,sheet_id='drawing.pdf#18')
    assert original==before and result['hits']==original['hits']
    assert calls[0]['sheet_id']=='drawing.pdf#18' and calls[0]['row_key']=='EP-1'
    assert [row['row']['section'] for row in result['indexed_rows']]==['BASE','FLOORING']
    assert result['indexed_rows'][1]['row']['cells']['SIZE']['text']==''
    assert 'all_cells' not in result['indexed_rows'][1]['row']
    citations=source_link('search_drawings',{},result,'fictional')['citations']
    assert any(c['column']=='SIZE' and c['text']=='' and c['section']=='FLOORING' for c in citations)


@pytest.mark.parametrize('query',['Mold-resistant gypsum board','ASTM C1396','floor plan','EP-1 or VB-1'])
def test_narrative_searches_do_not_trigger_unrelated_row_queries(query):
    original={'q':query,'hits':[]}
    assert attach_rows(original,query,lambda *_:pytest.fail('unrelated row query')) is original


@pytest.mark.parametrize('tag',['AHU-1','P-1','B-1','PT-2','108'])
def test_lookup_is_trade_neutral_and_does_not_invent_absent_rows(tag):
    original={'q':tag,'hits':[]};seen=[]
    assert attach_rows(original,tag,lambda options:seen.append(options) or {'matches':[]}) is original
    assert seen[0]['row_key']==tag


def test_whole_row_budget_keeps_correct_continuation_and_original_text():
    row=match(text='X'*300)
    indexed={'matches':[row,row,row],'count':7,'has_more':True,'coverage':{'complete':False}}
    one=attach_rows({'hits':[]},'EP-1',lambda _:indexed,budget=1000)
    assert one['indexed_rows_has_more']
    assert 0<len(one['indexed_rows'])<3
    assert one['indexed_rows_next_offset']==len(one['indexed_rows'])
    assert one['indexed_rows_total']==7
    none=attach_rows({'hits':[]},'EP-1',lambda _:indexed,budget=1)
    assert none['indexed_rows']==[] and none['indexed_rows_next_offset']==0


def test_search_endpoints_share_exact_row_context_and_preserve_crops(project, monkeypatch):
    from fastapi.testclient import TestClient
    import main,plan_search,sheet_image
    from reading import tools
    monkeypatch.setattr(main.plan_index,'is_stale',lambda *a:False)
    monkeypatch.setattr(main,'_reading_context',lambda *a,**k:{})
    seen=[]
    # The mocked table still needs a current owned original for source binding.
    import store,hashlib,pdf_fixtures as fitz
    folder=store.PROJECTS_DIR/project/'source';folder.mkdir(exist_ok=True)
    originals=[]
    for name,pages in [('plans.pdf',2),('drawing.pdf',18)]:
        original=folder/name;doc=fitz.open()
        for _ in range(pages):doc.new_page()
        doc.save(original);doc.close()
        originals.append({'name':name,'sha256':hashlib.sha256(original.read_bytes()).hexdigest(),'pages':pages})
    record=store.get_project(project)
    store.update_project(project,source_files=[*[entry for entry in record.get('source_files') or [] if entry.get('name') not in {'plans.pdf','drawing.pdf'}],*originals])
    data=match();data['kind']='finish'
    assert main.QueryTableReply.model_validate(main._stamp_current_table_result(project,{'matches':[data],'coverage':{'complete':True}})).matches
    def query(mode, context, options):
        seen.append(options)
        return {'coverage':{'complete':True},'matches':[data],'count':1,'has_more':False}
    monkeypatch.setattr(main,'_reading_operation',query)
    monkeypatch.setattr(plan_search,'search_plan_set',lambda *a:{'q':'EP-1','hits':[]})
    monkeypatch.setattr(sheet_image,'search_sheet_text',lambda *a:{'q':'EP-1','hits':[]})
    monkeypatch.setattr(tools,'indexed_sheet_text',lambda *a,**k:{'sheet':'plans.pdf#2','lines':[]})
    client=TestClient(main.app)
    for route,params in [('/canvas/plan-search',{'q':'EP-1'}),('/canvas/sheet-text',{'sheet':'plans.pdf#2','q':'EP-1'}),
                         ('/canvas/sheet-lines',{'sheet':'plans.pdf#2','q':'EP-1'})]:
        response=client.get('/api/projects/'+project+route,params=params)
        assert response.status_code==200,response.text
        assert response.json()['indexed_rows'][0]['row']['cells']['SIZE']['text']==''
    assert [options['sheet_id'] for options in seen]==['','plans.pdf#2','plans.pdf#2']
    seen.clear()
    response=client.get('/api/projects/'+project+'/canvas/sheet-lines',params={'sheet':'plans.pdf#2','q':'EP-1','x0':.2,'y0':.2,'x1':.8,'y1':.8})
    assert response.status_code==200 and 'indexed_rows' not in response.json() and not seen
    monkeypatch.setattr(main.plan_index,'is_stale',lambda *a:True)
    assert 'indexed_rows' not in client.get('/api/projects/'+project+'/canvas/plan-search',params={'q':'EP-1'}).json()
    monkeypatch.setattr(main.plan_index,'is_stale',lambda *a:False)
    def unavailable(*args):
        raise RuntimeError('source lookup unavailable')
    monkeypatch.setattr(main,'_reading_operation',unavailable)
    response=client.get('/api/projects/'+project+'/canvas/plan-search',params={'q':'EP-1'})
    assert response.status_code==200 and response.json()['hits']==[]
    assert response.json()['related_source_context']['status']=='unavailable'
    assert response.json()['related_source_context']['absence_claimed'] is False
    from dataclasses import replace
    from reading import settings
    monkeypatch.setattr(settings,'SETTINGS',replace(settings.SETTINGS,modes={**settings.SETTINGS.modes,'vectorgrid':'off'}))
    monkeypatch.setattr(main,'_reading_operation',lambda *a:pytest.fail('disabled source reader called'))
    assert client.get('/api/projects/'+project+'/canvas/plan-search',params={'q':'EP-1'}).json()=={'q':'EP-1','hits':[]}


from test_selected_document_reading import project
from test_agent_runs import files
