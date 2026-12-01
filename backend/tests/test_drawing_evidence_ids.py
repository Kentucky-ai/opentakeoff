import copy
import hashlib
import json
from dataclasses import replace
from pathlib import Path
import pytest
import pdf_fixtures as fitz
from fastapi.testclient import TestClient
import main,store,plan_index
from reading import settings


def write_pdf(path,style='VINYL'):
    doc=fitz.open();page=doc.new_page(width=1000,height=800)
    for x,y,text in [(100,100,'WB-1'),(130,100,'WALL BASE'),(130,115,'MANUFACTURER: BASE MAKER'),
                     (130,130,'STYLE: '+style),(130,145,'COLOR:'),(100,200,'ACT-1'),
                     (130,215,'MANUFACTURER: CEILING MAKER'),(130,230,'STYLE: CEILING ONLY')]:
        page.insert_text((x,y),text,fontsize=8)
    temp=path.with_suffix('.new.pdf');doc.save(temp);doc.close();temp.replace(path)


@pytest.fixture
def source(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'PROJECTS_DIR',tmp_path)
    p=store.create_project('Drawing evidence fixture','','','');folder=tmp_path/p['id']/'source';folder.mkdir(exist_ok=True)
    path=folder/'plans.pdf';write_pdf(path)
    store.update_project(p['id'],source_files=[{'name':'plans.pdf','sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'pages':1}])
    monkeypatch.setattr(settings,'SETTINGS',replace(settings.SETTINGS,modes={k:'off'for k in settings.SETTINGS.modes}))
    monkeypatch.setattr(main,'_with_indexed_code_rows',lambda pid,result,*a,**kw:result)
    return TestClient(main.app),p['id'],path


def test_ids_recover_literal_fields_and_refuse_replaced_source(source):
    c,pid,path=source;base=f'/api/projects/{pid}/canvas'
    read=c.get(base+'/sheet-lines',params={'sheet':'plans.pdf','q':'WB-1'});assert read.status_code==200,read.text
    data=read.json();identity=data['source_identity'];entry=data['legend_lookup']['entries'][0]
    assert identity['source_sha256']==hashlib.sha256(path.read_bytes()).hexdigest()
    assert entry['evidence_id'].startswith('entry_') and all(x['evidence_id'].startswith('line_')for x in entry['lines'])
    args={'sheet':'plans.pdf','q':'WB-1','source_sha256':identity['source_sha256'],'evidence_ids':[entry['evidence_id']]}
    checked=c.get(base+'/source-evidence',params=args);assert checked.status_code==200,checked.text
    assert checked.json()['records']==[entry] and 'CEILING ONLY'not in json.dumps(checked.json()['records'])
    write_pdf(path,'RUBBER')
    assert c.get(base+'/source-evidence',params=args).status_code==409
    fresh=c.get(base+'/sheet-lines',params={'sheet':'plans.pdf','q':'WB-1'}).json()
    assert fresh['source_identity']['source_sha256']!=identity['source_sha256']
    assert fresh['legend_lookup']['entries'][0]['evidence_id']!=entry['evidence_id']


def test_forged_ids_do_not_resolve_and_projection_keeps_source_binding(source):
    import agent_tools
    c,pid,path=source;base=f'/api/projects/{pid}/canvas'
    data=c.get(base+'/sheet-lines',params={'sheet':'plans.pdf','q':'WB-1'}).json()
    args={'sheet':'plans.pdf','q':'WB-1','source_sha256':data['source_identity']['source_sha256'],'evidence_ids':['line_'+'0'*64]}
    assert c.get(base+'/source-evidence',params=args).status_code==422
    data['words']=[{'text':'duplicate'*10000}]
    model=json.loads(agent_tools.result_text(data,6000))
    assert model['source_identity']==data['source_identity']
    assert model['legend_lookup']==data['legend_lookup']


def test_manifest_mismatch_cannot_attach_old_indexed_claims(source,monkeypatch):
    c,pid,path=source
    monkeypatch.setattr(plan_index,'plan_files',lambda *a:[{'name':'plans.pdf','sha256':'0'*64}])
    monkeypatch.setattr(main,'_with_indexed_code_rows',lambda *a,**kw:pytest.fail('stale indexed rows attached'))
    data=c.get(f'/api/projects/{pid}/canvas/sheet-lines',params={'sheet':'plans.pdf','q':'WB-1'}).json()
    assert data['index_source_mismatch'] and data['source_identity']['source_sha256']==hashlib.sha256(path.read_bytes()).hexdigest()
    assert 'STYLE: VINYL'in json.dumps(data['legend_lookup'])


def test_verifier_citations_keep_evidence_and_version_ids(source):
    from assistant_citations import source_link
    c,pid,path=source;base=f'/api/projects/{pid}/canvas'
    data=c.get(base+'/sheet-lines',params={'sheet':'plans.pdf','q':'WB-1'}).json()
    link=source_link('read_sheet_text',{'sheet_id':'plans.pdf'},data,pid)
    cited=[x for x in link['citations']if x.get('row_key')=='WB-1']
    assert cited and all(x['evidence_id']and x['source_sha256']==data['source_identity']['source_sha256']for x in cited)


def test_agent_id_array_remains_a_repeated_query_value():
    import agent_tools
    ids=['line_'+'a'*64,'entry_'+'b'*64]
    _,params,_=agent_tools._build(agent_tools.BY_NAME['verify_drawing_evidence'],'p1',
        {'sheet_id':'plans.pdf','source_sha256':'c'*64,'evidence_ids':ids})
    assert params['evidence_ids']==ids


def test_an_earlier_reads_ids_are_refused_never_fuzzy_matched(source,monkeypatch):
    """Observations are the Plan Indexer's reads only: an ID the current read does not hold is refused (422), never
    matched approximately by text or location and never re-read locally."""
    from reading.evidence import identity,stamp
    c,pid,path=source;base=f'/api/projects/{pid}/canvas'
    earlier={'sheet':'plans.pdf','lines':[{'text':'B-1','bbox':[.1,.1,.2,.2]}],'coverage':{'complete':True}}
    old=stamp(copy.deepcopy(earlier),identity(path.parent,'plans.pdf'))
    # the current read has slightly different boxes, so its IDs differ
    current=copy.deepcopy(earlier);current['lines'][0]['bbox']=[.1,.101,.2,.201]
    current=stamp(current,identity(path.parent,'plans.pdf'))
    monkeypatch.setattr(main,'canvas_sheet_lines',lambda *a,**k:current)
    args={'sheet':'plans.pdf','q':'B-1','source_sha256':old['source_identity']['source_sha256'],
          'evidence_ids':[old['lines'][0]['evidence_id']]}
    assert c.get(base+'/source-evidence',params=args).status_code==422
    ok=c.get(base+'/source-evidence',params={**args,'evidence_ids':[current['lines'][0]['evidence_id']]})
    assert ok.status_code==200 and ok.json()['records']==current['lines'] and not ok.json()['replayed_native_observations']
    assert c.get(base+'/source-evidence',params={**args,'evidence_ids':['line_'+'0'*64]}).status_code==422


def test_incomplete_legacy_schedule_uses_current_named_cells(monkeypatch):
    import agent_tools,httpx
    legacy={'tables':[{'rooms':[{'number':'100','walls':{'S':'STOREFRONT'}}]}],
            'warnings':['WALLS header group unread']}
    cell=lambda value:{'text':value,'sheet':'plans.pdf','bbox':[.1,.1,.2,.2]}
    match={'sheet':'plans.pdf','kind':'room-finish','title':{'text':'ROOM FINISH SCHEDULE'},
           'headers':['ROOM','BASE','SOUTH','WEST'],'row':{'key':'100','cells':{'BASE':cell('WB-1')},
           'all_cells':{'ROOM':cell('100'),'BASE':cell('WB-1'),'SOUTH':cell('STOREFRONT'),'WEST':cell('P-1')}}}
    def call(name,method,path,*args,**kwargs):
        data={'matches':[match],'count':1,'has_more':False,'coverage':{'complete':True}}if path.endswith('query-table')else legacy
        return httpx.Response(200,json=data,request=httpx.Request(method,'http://localhost'+path))
    monkeypatch.setattr(agent_tools,'_loopback',call)
    out=agent_tools.run_tool('p1','read_room_finish_schedule',{'sheet_id':'plans.pdf'},'http://localhost','test')['json']
    assert out['matches'][0]['row']['cells']['SOUTH']['text']=='STOREFRONT'
    assert out['matches'][0]['row']['cells']['WEST']['text']=='P-1'
    assert out['legacy_reader']['warnings']==legacy['warnings']


def test_image_metadata_warns_about_small_text_without_certifying_a_crop(source):
    import sheet_image
    _,_,path=source
    _,overview=sheet_image.render_sheet_image(path.parent,'plans.pdf',px=500)
    assert overview['text_legibility']['small_text_risk']
    _,crop=sheet_image.render_sheet_image(path.parent,'plans.pdf',crop=(.1,.1,.3,.3),px=1000)
    assert not crop['text_legibility']['small_text_risk']
    assert 'does not certify' in crop['text_legibility']['instruction']


def test_table_row_ids_bind_category_column_values_and_original_bytes(source):
    from table_evidence import stamp_tables
    import agent_tools
    _,_,path=source;sha=hashlib.sha256(path.read_bytes()).hexdigest()
    row=lambda section:{'sheet':'plans.pdf','kind':'finish','title':{'text':'FINISH LEGEND'},'headers':['SIZE'],
        'row':{'key':'EP-1','section':section,'cells':{'SIZE':{'text':'6"','bbox':[.1,.1,.2,.2]}}}}
    raw={'matches':[row('BASE'),row('FLOORING')],'coverage':{'complete':True}}
    before=copy.deepcopy(raw)
    result=stamp_tables(raw,path.parent,{'plans.pdf':sha})
    ids=[m['row']['evidence_id']for m in result['matches']]
    assert len(set(ids))==2 and raw==before
    result['noise']='x'*20000
    model=json.loads(agent_tools.result_text(result,5000))
    assert {t['source_identity']['source_sha256']for t in model['tables']}=={sha}
    assert {r['evidence_id']for t in model['tables']for r in t['rows']}==set(ids)
    write_pdf(path,'RUBBER')
    with pytest.raises(RuntimeError,match='no longer match the index'):
        stamp_tables(raw,path.parent,{'plans.pdf':sha})


def test_table_api_row_id_recheck_refuses_changed_record_and_missing_original(source,monkeypatch):
    c,pid,path=source
    raw={'matches':[{'sheet':'plans.pdf','kind':'finish','title':{'text':'FINISH LEGEND'},'headers':['SIZE'],
         'row':{'key':'EP-1','section':'BASE','cells':{'SIZE':{'text':'6"','bbox':[.1,.1,.2,.2]}}}}],
         'coverage':{'complete':True},'count':1,'has_more':False}
    monkeypatch.setattr(main,'_reading_context',lambda *a,**k:{})
    monkeypatch.setattr(main,'_reading_operation',lambda *a,**k:raw)
    url=f'/api/projects/{pid}/reading/query-table';args={'sheet_id':'plans.pdf','row_key':'EP-1','include_cells':'true'}
    first=c.get(url,params=args);assert first.status_code==200,first.text
    token=first.json()['matches'][0]['row']['evidence_id']
    rechecked=c.get(url,params={**args,'expected_row_evidence_id':token})
    assert rechecked.status_code==200
    assert rechecked.json()['verified_row_evidence_id']==token
    raw['matches'][0]['row']['cells']['SIZE']['text']='8"'
    assert c.get(url,params={**args,'expected_row_evidence_id':token}).status_code==409
    path.unlink()
    assert c.get(url,params=args).status_code==409


def test_citation_source_version_rejects_replaced_or_deleted_original(source):
    client,pid,path=source
    url=f'/api/projects/{pid}/canvas/source-version'
    args={'sheet':'plans.pdf#1','expected_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    assert client.get(url,params=args).json()['current'] is True
    write_pdf(path,'NEW PRODUCT')
    assert client.get(url,params=args).status_code==409
    path.unlink()
    assert client.get(url,params=args).status_code==404
    assert client.get(url,params={**args,'expected_sha256':'invalid'}).status_code==422
