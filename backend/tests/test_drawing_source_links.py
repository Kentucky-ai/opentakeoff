"""Engine relationship contracts; generated records below are unit controls, not PDFs."""
from copy import deepcopy
import json

import pytest
from fastapi.testclient import TestClient

from reading import source_links as L

B = [.1, .2, .3, .22]
SHA = 'a' * 64


def table(sheet, title, rows, notes=()):
    return {'sheet':sheet, 'kind':'finish', 'title':{'text':title}, 'region':[.05,.05,.95,.45],
            'rows':[{'key':key,'sheet':sheet,'cells':{col:{'text':value,'bbox':[.1+i*.1,.2,.19+i*.1,.22]}
                     for i,(col,value) in enumerate(cells.items())}} for key,cells in rows],
            'source_notes':[{'id':key,'text_original':text,'bbox':bbox} for key,text,bbox in notes]}


def page(sheet, lines=(), sha=SHA):
    items = [[text,*box] for text,box in lines]
    return {'key':sheet,'source_sha256':sha,'page':{'page':1,'w':1000,'h':1000,'has_text':True,
        'items':items,'lines':[[text,[[i,0]],-1] for i,(text,_) in enumerate(lines)]}}


@pytest.fixture
def index():
    graph = {'sheets':[{'key':'finish.pdf','sheet_no':'A-601'},{'key':'plan.pdf','sheet_no':'A-101'}],
        'tables':[table('finish.pdf','FINISH SCHEDULE', [('CPT-1',{'MARK':'CPT-1','DESCRIPTION':'CARPET','NOTES':'1'})],
                        [('1','1. USE ADHESIVE EXCEPT AT EXISTING FINISH.',[.1,.46,.8,.48])]),
                  table('plan.pdf','ROOM FINISH SCHEDULE',[('101',{'ROOM':'101','FLOOR':'CPT-1','WALL':'P-2','QTY':'12'})])],
        'tags':[{'sheet':'plan.pdf','text':'101','bbox':[.5,.5,.52,.52]}]}
    return L.build(graph,[page('plan.pdf'),page('finish.pdf')])


def test_room_tag_all_columns_finish_row_and_full_notes_share_one_index(index):
    result=L.query(index,tag='101',kind='tag')
    assert len(result['entries'])==1
    relationships=result['entries'][0]['relationships']
    assert any(e.get('column')=='FLOOR' and e['status']=='resolved' for e in relationships)
    assert any(e.get('column')=='WALL' and e['status']=='unresolved' for e in relationships)
    targets=[t for e in relationships for t in e['targets']]
    note=next(n for n in targets if n['kind']=='note')
    assert note['text']=='1. USE ADHESIVE EXCEPT AT EXISTING FINISH.'
    assert note['source_sha256']==SHA and note['sheet']=='finish.pdf' and note['bbox']==[.1,.46,.8,.48]
    assert not any(e['kind']=='note_reference' and e.get('label')=='12' for e in relationships)
    assert result['interpretation_complete'] is False and result['coverage']['absence_claimed'] is False


def test_table_local_notes_and_duplicate_definitions_are_not_first_match_wins():
    graph={'tables':[table('s.pdf','FLOOR FINISH SCHEDULE',[('F-1',{'MARK':'F-1','NOTES':'1'})],
                          [('1','1. FLOOR ONLY.',[.1,.46,.8,.48])]),
                     table('s.pdf','WALL FINISH SCHEDULE',[('F-1',{'MARK':'F-1','NOTES':'1'})],
                          [('1','1. WALL ONLY.',[.1,.6,.8,.62])])],
           'tags':[{'sheet':'p.pdf','text':'F-1','bbox':B}]}
    index=L.build(graph,[page('s.pdf'),page('p.pdf')])
    root=L.query(index,tag='F-1',kind='tag')['entries'][0]
    definition=next(e for e in root['relationships'] if e['kind']=='tag_definition')
    assert definition['status']=='ambiguous' and len(definition['targets'])==2
    floor=L.query(index,tag='F-1',kind='cell',table_title='FLOOR')['entries']
    references=[e for n in floor for e in n['relationships'] if e['kind']=='note_reference' and e.get('column') is None]
    assert references and all([t['text'] for t in e['targets']]==['1. FLOOR ONLY.'] for e in references)


@pytest.mark.parametrize('text,column,expected',[
    ('SEE NOTES 01, 3-5',False,['1','3','4','5']),('2,4',True,['2','4']),('208',False,[]),
    ('1/2 INCH',False,[]),('NOTE A AND B',False,['A','B']),('CPT-1*',False,['*']),('TAG¹',False,['1']),
    ('NOTES SHALL BE FOLLOWED',False,[]),('120 VAC',True,[])])
def test_note_references_do_not_treat_every_number_as_a_note(text,column,expected):
    assert L.note_references(text,note_column=column)==expected


def test_bare_heading_literal_digitless_tag_and_full_qualifier():
    graph={'tables':[table('s.pdf','FINISH SCHEDULE',[('VCT',{'CODE':'VCT'})])]}
    lines=[('NOTES',[.1,.1,.2,.12]),('1. INSTALL VCT EXCEPT',[.1,.13,.4,.15]),
           ('AT EXISTING BASE.',[.1,.16,.4,.18]),('VCT',[.6,.6,.65,.62])]
    index=L.build(graph,[page('s.pdf',lines)])
    notes=L.query(index,kind='note')['entries']
    assert any(n['text']=='1. INSTALL VCT EXCEPT\nAT EXISTING BASE.' for n in notes)
    tags=L.query(index,tag='VCT',kind='tag')['entries']
    assert any(n['recognition']=='literal_schedule_key' and n['location']=='plan' for n in tags)


def test_identity_changes_with_source_bytes_and_ambiguous_notes_survive():
    graph={'tables':[table('s.pdf','FINISH SCHEDULE',[('A-1',{'NOTES':'1'})],
        [('1','1. ONE.',[.1,.46,.8,.48]),('1','1. TWO.',[.1,.6,.8,.62])])]}
    a=L.build(graph,[page('s.pdf')]); b=L.build(graph,[page('s.pdf',sha='b'*64)])
    assert {n['id'] for n in a['nodes']}.isdisjoint(n['id'] for n in b['nodes'])
    assert any(e['kind']=='note_reference' and e['status']=='ambiguous' and len(e['targets'])==2 for e in a['links'])
    assert len(L.query(a,kind='note')['entries'])==2


def test_root_and_relationship_pages_recover_every_record(index):
    roots=[]; offset=0
    while True:
        reply=L.query(index,limit=1,offset=offset,relationship_limit=1)
        roots.extend(reply['entries'])
        if not reply['has_more']:break
        offset=reply['next_offset']
    assert len({n['id'] for n in roots})==len(roots)
    root=next(n for n in roots if n['kind']=='tag')
    relationships=[];offset=0
    while True:
        entry=L.query(index,node_id=root['id'],limit=1,relationship_offset=offset,relationship_limit=1)['entries'][0]
        relationships.extend(entry['relationships'])
        if not entry['relationships_has_more']:break
        offset=entry['next_relationship_offset']
    assert len(relationships)==root['relationship_count']
    cell=next(n for n in index['nodes'] if n['kind']=='cell')
    assert L.query(index,node_id=cell['id'])['entries'][0]['id']==cell['id']


def test_existing_table_query_enrichment_and_citations(index):
    from assistant_citations import source_link
    from agent_tools import result_text
    original={'coverage':{'complete':True,'searched':['plan.pdf'],'not_searched':[],'failed':[]},'matches':[{'sheet':'plan.pdf','title':{'text':'ROOM FINISH SCHEDULE'},'region':[.05,.05,.95,.45],'headers':['FLOOR'],'row':{
        'key':'101','cells':{'FLOOR':{'text':'CPT-1','sheet':'plan.pdf','bbox':B}}}}]}
    result=L.attach_rows(original,index)
    assert 'source_links' not in original['matches'][0]['row']
    row=result['matches'][0]['row']
    assert row['source_links_status']=='available' and row['source_links_id']
    assert any(t['kind']=='note' for e in row['source_links'] for t in e['targets'])
    cites=source_link('query_table',{},result,'p1')['citations']
    assert any(c['sheet_id']=='finish.pdf' and c['source_sha256']==SHA and 'EXCEPT' in c['text'] for c in cites)
    short=json.loads(result_text(result,2500))
    assert short.get('model_view')=='cited_table_cells'
    assert short['tables'][0]['rows'][0]['values']['FLOOR']=='CPT-1'
    assert short['tables'][0]['rows'][0]['source_links_omitted']


def test_long_model_projection_keeps_literal_note_or_discloses_omission(index):
    from agent_tools import result_text
    payload=L.query(index,tag='101',kind='tag')
    projected=json.loads(result_text(payload,1800))
    assert projected['entries'][0]['id']==payload['entries'][0]['id']
    assert projected['entries'][0]['relationships_omitted']
    assert projected['entries'][0]['next_tool']['arguments']['relationship_limit']==1
    note=deepcopy(next(n for n in index['nodes'] if n['kind']=='note'))
    note['text']='EXCEPT WHERE '+('LONG QUALIFIER '*300)
    payload.update(entries=[note],offset=0,count=1,has_more=False)
    projected=json.loads(result_text(payload,1800))
    assert projected['entries'][0]['text_omitted'] and 'text' not in projected['entries'][0]
    assert isinstance(projected['entries'][0]['next_tool']['arguments']['crop'],dict)


def test_flooring_consumes_whole_indexed_note_and_source_hash(index,tmp_path,monkeypatch):
    import floor_auto,store,plan_index
    index=deepcopy(index)
    note=next(n for n in index['nodes'] if n['kind']=='note')
    note['text']='1. CARPET ADHESIVE '+('PREPARE SUBSTRATE. '*70)+'EXCEPT EXISTING FLOOR.'
    monkeypatch.setattr(store,'PROJECTS_DIR',tmp_path)
    monkeypatch.setattr(plan_index,'plan_files',lambda *a:[])
    monkeypatch.setattr(L,'_source_hash',lambda *a:SHA)
    notes=floor_auto._sheet_notes('p1',{'source_links':index,'tables':[]},['finish.pdf'])
    assert len(notes)==1 and notes[0]['text'].endswith('EXCEPT EXISTING FLOOR.')
    assert len(notes[0]['text'])>600 and notes[0]['source_note_id']==note['id'] and notes[0]['source_sha256']==SHA


def test_source_tool_api_contract_and_current_hash_filter(index,tmp_path,monkeypatch):
    import main,store,plan_index,sheet_index
    from reading.tools import project_context
    monkeypatch.setattr(store,'PROJECTS_DIR',tmp_path)
    monkeypatch.setattr(store,'get_project',lambda *_:{'id':'p1'})
    monkeypatch.setattr(plan_index,'plan_files',lambda *a:[{'name':'plan.pdf','sha256':SHA},{'name':'finish.pdf','sha256':'b'*64}])
    monkeypatch.setattr(plan_index,'pages_for',lambda *a:[page('x')['page']])
    monkeypatch.setattr(plan_index,'is_stale',lambda *a:False)
    monkeypatch.setattr(sheet_index,'cached_index',lambda *a:[])
    monkeypatch.setattr(plan_index,'graph',lambda *a:{'available':True,'source_links':index})
    ctx=project_context('p1')
    assert all(n['sheet']=='plan.pdf' for n in ctx['graph']['source_links']['nodes'])
    assert not any(t.startswith('finish') for t in ctx['graph']['source_links']['sources'])
    monkeypatch.setattr(main,'_reading_context',lambda *a,**k:ctx)
    monkeypatch.setattr(L,'_source_hash',lambda *a:SHA)
    c=TestClient(main.app)
    response=c.get('/api/projects/p1/reading/source-links',params={'tag':'101','kind':'tag','relationship_limit':1})
    assert response.status_code==200,response.text
    assert response.json()['entries'][0]['relationships_has_more']
    assert c.get('/api/projects/p1/reading/source-links?kind=unknown').status_code==422
    assert c.get('/api/projects/p1/reading/source-links?target_limit=0').status_code==422
    assert c.get('/api/projects/p1/reading/source-links?target_offset=-1').status_code==422
    c.cookies.clear()
    assert c.get('/api/projects/p1/reading/source-links').status_code==401


def test_keyed_note_marks_are_source_candidates_without_becoming_counts():
    lines=[('FLOOR KEYED NOTES',[.1,.1,.3,.12]),('05 INSTALL BASE.',[.1,.13,.4,.15]),
           ('05',[.6,.6,.62,.62])]
    index=L.build({},[page('p.pdf',lines)])
    tag=L.query(index,tag='05',kind='tag')['entries'][0]
    assert tag['recognition']=='literal_keynote_candidate' and tag['marker_geometry_verified'] is False
    assert tag['bbox']==[.6,.6,.62,.62]
    link=tag['relationships'][0]
    assert link['applicability']=='unverified' and link['targets'][0]['note_key']=='5'


def test_existing_legend_reader_definitions_are_linked_without_neighbor_borrowing():
    lines=[('RF-1 RESILIENT FLOORING',[.1,.1,.4,.11]),('MANUFACTURER: EXAMPLE',[.12,.115,.4,.125]),
        ('STYLE: ALPHA',[.12,.13,.4,.14]),('RF-2 RESILIENT FLOORING',[.1,.16,.4,.17]),
        ('MANUFACTURER: OTHER',[.12,.175,.4,.185]),('STYLE: BETA',[.12,.19,.4,.20])]
    graph={'tables':[table('s.pdf','ROOM FINISH SCHEDULE',[('101',{'FLOOR':'RF-1'})])]}
    index=L.build(graph,[page('s.pdf',lines)])
    result=L.query(index,tag='RF-1',kind='legend')['entries']
    assert len(result)==1 and 'ALPHA' in result[0]['text'] and 'BETA' not in result[0]['text']
    row=L.query(index,tag='101',kind='row')['entries'][0]
    assert any(t['kind']=='legend' and t.get('code')=='RF-1' for e in row['relationships'] for t in e['targets'])


def test_resolved_finish_note_drives_existing_pencil_recipe_with_whole_source(index,tmp_path,monkeypatch):
    import floor_auto,store,plan_index
    index=deepcopy(index)
    note=next(n for n in index['nodes'] if n['kind']=='note')
    note['text']='1. PROVIDE ADHESIVE. '+('PREPARE SUBSTRATE. '*30)+'EXCEPT AT EXISTING FLOOR.'
    note.update(text_sources=['ocr'],confidence_min=.72,recognition_status='ocr_unverified')
    monkeypatch.setattr(store,'PROJECTS_DIR',tmp_path)
    monkeypatch.setattr(plan_index,'plan_files',lambda *a:[])
    monkeypatch.setattr(L,'_source_hash',lambda *a:SHA)
    texts=floor_auto._sheet_notes('p1',{'source_links':index,'tables':[]},['finish.pdf'])
    assert texts[0]['referenced_tags']==['CPT-1'] and texts[0]['in_table']
    rows=floor_auto.plan_buildups(texts,[{'id':'c1','finish_tag':'CPT-1','flooring_type':'carpet'}],{})
    assert rows and rows[0]['source']['text']==note['text']
    assert rows[0]['source']['source_note_id']==note['id'] and rows[0]['source']['source_sha256']==SHA
    assert rows[0]['source']['text_sources']==['ocr'] and rows[0]['source']['confidence_min']==.72
    assert rows[0]['source']['recognition_status']=='ocr_unverified'
    assert floor_auto.plan_buildups(texts,[{'id':'c2','finish_tag':'CPT-2','flooring_type':'carpet'}],{})==[]


@pytest.mark.parametrize('text',['SEE NOTE 1 ON SHEET A-601','SEE SHEET A-601, NOTE 1'])
def test_explicit_cross_sheet_note_reference_cannot_take_local_note_one(text):
    graph={'sheets':[{'key':'a.pdf','sheet_no':'A-101'},{'key':'b.pdf','sheet_no':'A-601'}],
           'tables':[table('a.pdf','ROOM FINISH SCHEDULE',[('101',{'NOTES':text})],
                           [('1','1. LOCAL ONLY.',[.1,.46,.8,.48])]),
                     table('b.pdf','FINISH SCHEDULE',[],[('1','1. REMOTE NOTE.',[.1,.46,.8,.48])])]}
    index=L.build(graph,[page('a.pdf'),page('b.pdf')])
    ref=next(e for e in index['links'] if e['kind']=='note_reference' and e['basis']=='printed_sheet_qualified_marker')
    notes={n['id']:n for n in index['nodes']}
    assert [notes[t]['text'] for t in ref['targets']]==['1. REMOTE NOTE.']
    graph['sheets']=graph['sheets'][:1]
    missing=L.build(graph,[page('a.pdf'),page('b.pdf')])
    assert any(e['kind']=='note_reference' and e['basis']=='printed_sheet_qualified_marker' and e['status']=='unresolved' for e in missing['links'])


@pytest.mark.parametrize('limit',[256,500,1000,2000])
def test_drawing_link_model_projection_always_respects_the_allowance(index,limit):
    from agent_tools import result_text
    result=result_text(L.query(index),limit)
    assert len(result)<=limit
    projected=json.loads(result)
    assert projected.get('evidence_omitted') or projected.get('model_page_shortened')
    assert projected['coverage']['absence_claimed'] is False


def test_alphabetical_ranges_and_semicolon_lists_are_not_lost():
    assert L.note_references('SEE NOTES A-C')==['A','B','C']
    assert L.note_references('SEE NOTES 1; 3-5')==['1','3','4','5']


def test_compound_and_reference_schedule_keys_use_shared_engine_aliases():
    schedule=table('s.pdf','DOOR SCHEDULE',[('WC-1/WC-2',{'MARK':'WC-1/WC-2','NOTES':'1'})],
                   [('1','1. BOTH COMPONENTS.',[.1,.46,.8,.48])])
    schedule['kind']='reference';schedule['rows'][0]['source_keys']=['WC-1/WC-2','WC-1','WC-2']
    index=L.build({'tables':[schedule],'tags':[{'sheet':'p.pdf','text':'WC-2','bbox':B}]},[page('s.pdf'),page('p.pdf')])
    tag=L.query(index,tag='WC-2',kind='tag')['entries'][0]
    definition=next(e for e in tag['relationships'] if e['kind']=='tag_definition')
    assert definition['status']=='resolved' and definition['targets'][0]['row_key']=='WC-1/WC-2'
    assert L.query(index,tag='WC-2',kind='row')['entries'][0]['row_key']=='WC-1/WC-2'


def test_symbol_footnotes_remain_separate_cited_paragraphs():
    lines=[('NOTES',[.1,.1,.2,.12]),('* USE ADHESIVE.',[.1,.13,.4,.15]),
           ('** EXCEPT EXISTING BASE.',[.1,.16,.4,.18])]
    index=L.build({},[page('p.pdf',lines)])
    notes=L.query(index,kind='note')['entries']
    assert [(n['note_key'],n['text']) for n in notes]==[('*','* USE ADHESIVE.'),('**','** EXCEPT EXISTING BASE.')]


def test_linked_note_from_replaced_original_is_withheld_even_if_metadata_is_old(index,tmp_path):
    import hashlib
    for file in ['plan.pdf','finish.pdf']:
        (tmp_path/file).write_bytes(b'original')
    original_sha=hashlib.sha256(b'original').hexdigest()
    index=deepcopy(index)
    for n in index['nodes']:n['source_sha256']=original_sha
    before=L.query(index,tag='101',kind='tag')
    assert L.guard_sources(before,tmp_path)==before
    (tmp_path/'finish.pdf').write_bytes(b'replaced original bytes')
    guarded=L.guard_sources(before,tmp_path)
    assert guarded['linked_source_mismatch'] and guarded['coverage']['complete'] is False
    assert all(t['sheet']!='finish.pdf' for n in guarded['entries'] for e in n['relationships'] for t in e['targets'])
    assert any(e.get('targets_withheld') for n in guarded['entries'] for e in n['relationships'])
    note=L.query(index,kind='note')
    assert L.guard_sources(note,tmp_path)['entries']==[]
    assert 'entries' in before and before['entries'][0]['relationships']


def test_flooring_cannot_reuse_note_from_replaced_original(index,tmp_path,monkeypatch):
    import hashlib,floor_auto,store,plan_index
    monkeypatch.setattr(store,'PROJECTS_DIR',tmp_path)
    monkeypatch.setattr(plan_index,'plan_files',lambda *a:[])
    source=tmp_path/'p1/source';source.mkdir(parents=True)
    for name in ['plan.pdf','finish.pdf']:(source/name).write_bytes(b'original')
    index=deepcopy(index)
    for n in index['nodes']:n['source_sha256']=hashlib.sha256(b'original').hexdigest()
    for n in index['nodes']:
        if n['kind']=='note':n['text']='1. PROVIDE CARPET ADHESIVE.'
    graph={'source_links':index,'tables':[]}
    assert floor_auto._sheet_notes('p1',graph,['finish.pdf'])
    (source/'finish.pdf').write_bytes(b'changed original')
    assert floor_auto._sheet_notes('p1',graph,['finish.pdf'])==[]


def test_spaced_codes_use_only_known_definitions_and_preserve_literal_reference():
    schedule=table('s.pdf','EQUIPMENT SCHEDULE',[('HWRP-1',{'MARK':'HWRP - 1'}),('SP-1',{'MARK':'SP - 1'})])
    plan=table('p.pdf','CONNECTION SCHEDULE',[('101',{'DEVICE':'HWRP - 1','STANDBY':'SP - 1'})])
    index=L.build({'tables':[schedule,plan]},[page('s.pdf'),page('p.pdf')])
    root=L.query(index,tag='101',kind='row')['entries'][0]
    resolved=[e for e in root['relationships'] if e['kind']=='tag_reference' and e.get('source_cell')]
    assert any(e.get('label')=='HWRP - 1' and e['status']=='resolved' for e in resolved)
    assert any(e.get('label')=='SP - 1' and e['status']=='resolved' for e in resolved)


def test_note_dimensions_and_leading_bullets_are_not_citations():
    assert L.note_references("NOTE: 10' MAXIMUM SPACING.")==[]
    assert L.note_references('NOTE: 8\" MINIMUM.')==[]
    assert L.note_references('NOTE: 4.5 PSI.')==[]
    assert L.note_references('* OPERATING WEIGHT INCLUDES ALL ACCESSORIES.')==[]
    assert L.note_references('CRITERIA\n*CRITERIA AND STANDARDS LISTED')==[]
    assert L.note_references('CPT-1*')==['*']
    assert L.note_references('EFFECTIVE AREA (ft.²)')==[]
    assert L.note_references('VOLUME (m³/h)')==[]
    assert L.note_references('20% of total¹')==['1']
    assert L.note_references('25% of EV capable spaces¹')==['1']


def test_explicit_all_notes_is_a_scoped_set_not_competing_definitions():
    schedule=table('s.pdf','EQUIPMENT SCHEDULE',[('DOAS-1',{'NOTES':'ALL'})],
        [('1','1. PROVIDE SENSOR.',[.1,.46,.8,.48]),('2','2. PROVIDE CURB.',[.1,.50,.8,.52])])
    index=L.build({'tables':[schedule]},[page('s.pdf')])
    root=L.query(index,tag='DOAS-1',kind='row')['entries'][0]
    reference=next(e for e in root['relationships'] if e['kind']=='note_reference' and e.get('label')=='ALL')
    assert reference['status']=='resolved' and reference['target_semantics']=='all'
    assert reference['applicability']=='unverified'
    assert {t['note_key'] for t in reference['targets']}=={'1','2'}


def test_large_relationship_pages_every_complete_target_through_model_recovery():
    from agent_tools import result_text
    notes=[(str(i),f'{i}. '+('KEEP COMPLETE QUALIFIER. '*20)+'EXCEPT EXISTING FLOOR.',[.1,.46,.8,.48]) for i in range(1,74)]
    schedule=table('s.pdf','FINISH SCHEDULE',[('CPT-1',{'NOTES':'ALL'})],notes)
    index=L.build({'tables':[schedule]},[page('s.pdf')])
    root=L.query(index,kind='cell',tag='CPT-1')['entries'][0]
    initial=json.loads(result_text(L.query(index,node_id=root['id'],limit=1),3000))['entries'][0]
    args=initial['next_tool']['arguments']
    assert args['target_limit']==1 and args['relationship_limit']==1
    seen=[]
    while True:
        reply=L.query(index,**args)
        view=json.loads(result_text(reply,3000))['entries'][0]
        edge=view['relationships'][0]
        assert edge['target_count']==73 and edge['status']=='resolved'
        target=edge['targets'][0];seen.append(target['id'])
        assert len(seen)<=73
        assert target['text'].endswith('EXCEPT EXISTING FLOOR.')
        assert not target.get('text_omitted')
        if not edge['targets_has_more']:break
        args=edge['next_tool']['arguments']
    assert len(seen)==len(set(seen))==73


def test_oversized_single_target_recovers_its_own_source_without_repeating_parent():
    from agent_tools import result_text
    schedule=table('s.pdf','FINISH SCHEDULE',[('CPT-1',{'NOTES':'1'})],
        [('1','1. '+('RETAIN THIS QUALIFIER. '*2000),[.1,.46,.8,.48])])
    index=L.build({'tables':[schedule]},[page('s.pdf')])
    note=next(n for n in index['nodes'] if n['kind']=='note')
    note.update(text_sources=['ocr'],confidence_min=.72,recognition_status='ocr_unverified')
    root=L.query(index,kind='cell',tag='CPT-1')['entries'][0]
    reply=L.query(index,node_id=root['id'],limit=1,relationship_limit=1,target_limit=1)
    view=json.loads(result_text(reply,3000))['entries'][0]
    target=view['relationships'][0]['targets'][0]
    assert target['text_omitted'] and target['id']!=root['id']
    assert target['text_sources']==['ocr'] and target['confidence_min']==.72
    assert target['recognition_status']=='ocr_unverified'
    assert target['next_tool']['arguments']['node_id']==target['id']
    recovered=json.loads(result_text(L.query(index,**target['next_tool']['arguments']),3000))['entries'][0]
    assert recovered['text_omitted'] and recovered['next_tool']['name']=='read_sheet_text'
    assert recovered['next_tool']['arguments']['crop']==dict(zip(('x0','y0','x1','y1'),[.1,.46,.8,.48]))


def test_diagnostic_compaction_keeps_a_short_linked_note_that_now_fits(index):
    from agent_tools import result_text
    root=next(n for n in index['nodes'] if n['kind']=='cell' and n.get('column')=='NOTES')
    coverage={'complete':False,'failed':[{'sheet':f'p.pdf#{i}','reason':'unread_region','detail':'x'*200} for i in range(200)]}
    payload=L.query(index,node_id=root['id'],limit=1,relationship_limit=1,target_limit=1,coverage=coverage)
    assert len(json.dumps(payload,separators=(',',':')))>6000
    result=result_text(payload,6000);assert len(result)<=6000
    view=json.loads(result);target=view['entries'][0]['relationships'][0]['targets'][0]
    assert target['text']=='1. USE ADHESIVE EXCEPT AT EXISTING FINISH.'
    assert not target.get('text_omitted')
    assert view['coverage']['complete'] is False and view['coverage']['absence_claimed'] is False
    assert view['coverage']['model_diagnostic_details']['failed']['omitted']==198


def test_shared_footer_observation_keeps_printed_keyed_heading_and_callout_link():
    box=[.1,.49,.8,.51]
    schedule=table('p.pdf','MAIN LINE SIZING',[('G-1',{'MARK':'G-1'})],
        [('1','1. FOLLOW THE ROUTING EXCEPT EXISTING WORK.',box)])
    index=L.build({'tables':[schedule]},[page('p.pdf',[
        ('KEY NOTES',[.1,.46,.3,.48]),('1. FOLLOW THE ROUTING EXCEPT EXISTING WORK.',box),
        ('1',[.6,.7,.62,.72])])])
    notes=L.query(index,kind='note')['entries'];assert len(notes)==1
    assert notes[0]['source_headings']==[{'text':'KEY NOTES','bbox':[.1,.46,.3,.48]}]
    callout=next(n for n in L.query(index,kind='tag')['entries'] if n.get('recognition')=='literal_keynote_candidate')
    link=next(e for e in callout['relationships'] if e['kind']=='note_reference')
    assert link['targets'][0]['id']==notes[0]['id'] and link['applicability']=='unverified'


def test_ocr_note_keeps_recognition_uncertainty_through_dedup_and_projection():
    import agent_tools
    text='1. PREPARE SUBSTRATE EXCEPT WHERE EXISTING FLOOR REMAINS.'
    box=[.1,.5,.7,.52]
    p=page('finish.pdf',[('FINISH NOTES',[.1,.46,.4,.48]),(text,box)])
    p['page'].update(item_sources=['ocr','ocr'],item_confidences=[.98,.72])
    graph={'sheets':[{'key':'finish.pdf'}], 'tables':[
        table('finish.pdf','FINISH SCHEDULE',[],[('1',text,box)])]}
    index=L.build(graph,[p])
    notes=[n for n in index['nodes'] if n['kind']=='note']
    assert len(notes)==1
    note=notes[0]
    assert note['text_sources']==['ocr'] and note['confidence_min']==.72
    assert note['recognition_status']=='ocr_unverified'
    reply=L.query(index,node_id=note['id'],limit=1)
    projected=json.loads(agent_tools.result_text(reply,12000))['entries'][0]
    assert projected['text']==text and projected['text_sources']==['ocr']
    assert projected['recognition_status']=='ocr_unverified' and projected['confidence_min']==.72
    assert projected['source_sha256']==SHA and projected['bbox']==box


def test_flooring_fallback_keeps_ocr_sources_on_pending_support_rows(tmp_path,monkeypatch):
    import floor_auto,store,plan_index
    text='CPT-1 CARPET SHALL USE ADHESIVE EXCEPT AT EXISTING FLOOR.'
    raw=page('finish.pdf',[(text,[.1,.2,.8,.22])])['page']
    raw.update(item_sources=['ocr'],item_confidences=[.71])
    monkeypatch.setattr(store,'PROJECTS_DIR',tmp_path)
    monkeypatch.setattr(store,'get_project',lambda *_:{})
    monkeypatch.setattr(plan_index,'plan_files',lambda *_:[{'name':'finish.pdf','sha256':SHA}])
    monkeypatch.setattr(plan_index,'pages_for',lambda *_:[raw])
    texts=floor_auto._sheet_notes('p',{'tables':[]},['finish.pdf'])
    rows=floor_auto.plan_buildups(texts,[{'id':'c','finish_tag':'CPT-1','flooring_type':'carpet'}],{})
    assert len(rows)==1 and rows[0]['source']['text']==text
    assert rows[0]['source']['text_sources']==['ocr']
    assert rows[0]['source']['confidence_min']==.71
    assert rows[0]['source']['recognition_status']=='ocr_unverified'
    assert rows[0]['source']['source_sha256']==SHA


@pytest.mark.parametrize('number',['A1','A1.1','M0.01','A-1.1','A1.01.2'])
def test_short_and_decimal_drawing_numbers_resolve_qualified_notes_without_local_fallback(number):
    text=f'SEE NOTE 1 ON SHEET {number}'
    graph={'sheets':[{'key':'p.pdf','sheet_no':'A-101'},{'key':'p.pdf#2','sheet_no':number}],
        'tables':[table('p.pdf','FINISH SCHEDULE',[('CPT-1',{'NOTES':text})],
            [('1','1. LOCAL REQUIREMENT.',[.1,.46,.8,.48])]),
            table('p.pdf#2','FINISH DETAILS',[],[('1','1. REMOTE REQUIREMENT EXCEPT EXISTING FLOOR.',[.1,.46,.8,.48])])]}
    index=L.build(graph,[page('p.pdf'),page('p.pdf#2')])
    source=next(n for n in index['nodes'] if n['kind']=='cell')
    edges=[e for e in index['links'] if e['source']==source['id']]
    note=next(e for e in edges if e['kind']=='note_reference')
    assert note['basis']=='printed_sheet_qualified_marker' and note['status']=='resolved'
    nodes={n['id']:n for n in index['nodes']}
    assert nodes[note['targets'][0]]['sheet']=='p.pdf#2'
    drawing=next(e for e in edges if e['kind']=='sheet_reference')
    assert drawing['status']=='resolved' and nodes[drawing['targets'][0]]['sheet']=='p.pdf#2'
    missing=L.build({'sheets':graph['sheets'][:1],'tables':graph['tables'][:1]},[page('p.pdf')])
    remote=next(e for e in missing['links'] if e['source']==source['id'] and e['kind']=='note_reference')
    assert remote['status']=='unresolved' and remote['targets']==[]
