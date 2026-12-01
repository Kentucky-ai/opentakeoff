"""Local drawing reads retain separately cited governing notes and related rows."""
from copy import deepcopy
import json

from drawing_read_context import note_context
from assistant_citations import source_link
from agent_runtime.result_projection import cited_lines_json,indexed_code_json


def line(text,y,x=.7):
    return {'text':text,'bbox':[x,y,x+.2,y+.01],'sources':['native_text']}


def source():
    return {'sheet':'drawings.pdf#9','coverage':{'complete':False,'failed':[{'reason':'unread_grid_region'}]},
            'lines':[line('GENERAL CONSTRUCTION NOTES:',.05),
                     line('1. ALL NEW CEILINGS AT 12 FEET 7 INCHES',.08),
                     line('UNLESS A DIFFERENT HEIGHT IS SHOWN.',.095),
                     line('2. REFER TO THE STRUCTURAL DRAWINGS.',.12),
                     line('CEILING LEGEND',.18),line('OTHER CONTENT',.21),
                     line('ROOM 213',.09,x=.1)]}


def test_source_notes_preserve_conditions_and_do_not_change_local_results():
    full=source();before=deepcopy(full);result=note_context(full)
    assert full==before
    assert len(result['notes'])==2 and result['notes_omitted']==0
    assert result['notes'][0]['text']=='1. ALL NEW CEILINGS AT 12 FEET 7 INCHES\nUNLESS A DIFFERENT HEIGHT IS SHOWN.'
    assert 'ROOM 213' not in str(result) and 'OTHER CONTENT' not in str(result)
    assert result['sheet_read_complete'] is False and result['absence_claimed'] is False
    assert result['source_coverage_complete'] is False and result['source_failed_regions']==1
    local={'sheet':full['sheet'],'q':'213','lines':[line('213',.4,x=.2)],'sheet_context':result}
    citations=source_link('read_sheet_text',{'sheet_id':full['sheet']},local,'fictional')['citations']
    assert any('UNLESS A DIFFERENT' in c['text'] and c['table_title']=='GENERAL CONSTRUCTION NOTES:' for c in citations)


def test_omitted_note_paragraphs_are_whole_and_recoverable():
    full=source();full['lines'][1]['text']='1. '+('SOURCE WORD '*100)
    result=note_context(full,budget=850)
    assert result['notes']==[] and result['notes_omitted']==result['notes_total']==2
    assert result['recovery_region'][1]<=.08 and result['recovery_region'][3]>=.13
    assert result['absence_claimed'] is False


def test_a_distant_plan_label_is_not_continuation_of_a_short_note():
    full={'sheet':'drawings.pdf#9','lines':[line('NOTE:',.05),line('SEE OTHER DISCIPLINES.',.08),line('PLAN LABEL',.7)]}
    result=note_context(full)
    assert len(result['notes'])==1 and result['notes'][0]['text']=='SEE OTHER DISCIPLINES.'


def test_invalid_boxes_and_sentence_ending_in_notes_are_not_headings():
    full={'sheet':'drawings.pdf#9','lines':[line('SEE GENERAL NOTES',.05),line('NOTES.',.07),
          {'text':'GENERAL NOTES:','bbox':[0,0,float('nan'),1]}]}
    assert note_context(full) is None


def test_model_projection_keeps_note_context_and_cross_sheet_source_identity():
    notes=note_context(source());payload={'sheet':'drawings.pdf#9','q':'213','lines':[line('213',.4,x=.2)],
        'coverage':{'complete':False},'sheet_context':notes}
    out=json.loads(cited_lines_json(payload,8000))
    assert out['sheet_context']==notes and out['lines'][0]['text']=='213'
    cells={'NUMBER':{'text':'213','bbox':[.1,.2,.2,.3]},'FLOOR':{'text':'F-4','bbox':[.2,.2,.3,.3]},
           'BASE':{'text':'','bbox':[.3,.2,.4,.3]}}
    payload.update(indexed_rows=[{'sheet':'drawings.pdf#18','kind':'room-finish','title':'FINISH SCHEDULE',
        'headers':list(cells),'region':[.1,.1,.6,.7],'row':{'key':'213','cells':cells}}],
        indexed_rows_total=1,indexed_rows_coverage={'complete':True},indexed_rows_scope='related_current_drawings',
        indexed_rows_requested_sheet='drawings.pdf#9')
    out=json.loads(indexed_code_json(payload,8000))
    assert out['sheet_context']==notes and out['indexed_rows_scope']=='related_current_drawings'
    table=out['source_definitions']['tables'][0]
    assert table['sheet']=='drawings.pdf#18' and table['rows'][0]['values']['BASE']==''


def test_local_room_read_recovers_schedule_on_another_current_drawing(monkeypatch,tmp_path):
    import main
    from reading import tools
    calls=[]
    import hashlib,pdf_fixtures as fitz
    monkeypatch.setattr(main.store,'PROJECTS_DIR',tmp_path)
    folder=tmp_path/'p'/'source';folder.mkdir(parents=True)
    original=folder/'drawings.pdf';doc=fitz.open()
    for _ in range(18):doc.new_page()
    doc.save(original);doc.close()
    record={'id':'p','source_files':[{'name':'drawings.pdf','sha256':hashlib.sha256(original.read_bytes()).hexdigest(),'pages':18}]}
    monkeypatch.setattr(main.store,'get_project',lambda _:record)
    monkeypatch.setattr(main.plan_index,'is_stale',lambda *a:False)
    monkeypatch.setattr(main,'_reading_context',lambda *a,**k:{'requested_sheet':k.get('sheet_id','')})
    monkeypatch.setattr(tools,'indexed_sheet_text',lambda *a,**k:source())
    def read(mode,context,options):
        calls.append(options)
        rows=[] if options['sheet_id'] else [{'sheet':'drawings.pdf#18','kind':'room-finish',
            'row':{'key':'213','cells':{'FLOOR':{'text':'F-4','bbox':[.1,.1,.2,.2]}}}}]
        return {'matches':rows,'count':len(rows),'coverage':{'complete':True}}
    monkeypatch.setattr(main,'_reading_operation',read)
    local={'sheet':'drawings.pdf#9','q':'213','hits':[{'text':'213','bbox':[.2,.3,.3,.4]}]}
    before=deepcopy(local);out=main._with_indexed_code_rows('p',local,'213','drawings.pdf#9')
    assert local==before and out['hits']==local['hits']
    assert [c['sheet_id'] for c in calls]==['drawings.pdf#9','']
    assert out['indexed_rows_scope']=='related_current_drawings'
    assert out['indexed_rows'][0]['sheet']=='drawings.pdf#18'
    assert out['sheet_context']['notes'][0]['text'].endswith('UNLESS A DIFFERENT HEIGHT IS SHOWN.')
    calls.clear()
    cropped=main._with_indexed_code_rows('p',local,'213','drawings.pdf#9',include_rows=False)
    assert not calls and 'indexed_rows' not in cropped and cropped['sheet_context']


def test_large_coverage_diagnostics_do_not_displace_source_values_or_notes():
    from agent_runtime.result_projection import source_coverage
    full=source();coverage={'complete':False,'absence_claimed':False,
        'searched':['drawings.pdf#'+str(i) for i in range(51)],
        'failed':[{'sheet':'drawings.pdf#'+str(i),'reason':'unread_grid_region','bbox':[.1,.2,.3,.4]} for i in range(138)],
        'not_searched':[]}
    before=deepcopy(coverage);brief=source_coverage(coverage)
    assert coverage==before and brief['complete'] is False and brief['absence_claimed'] is False
    assert brief['model_diagnostic_details']['failed']['total']==138
    assert brief['model_diagnostic_details']['failed']['reason_counts']=={'unread_grid_region':138}
    assert brief['model_diagnostic_details']['searched']['total']==51
    from indexed_code_lookup import attach_rows
    cells={'NUMBER':{'text':'213','bbox':[.1,.2,.2,.3]},'FLOOR':{'text':'F-4','bbox':[.2,.2,.3,.3]},
           'BASE':{'text':'','bbox':[.3,.2,.4,.3]}}
    payload=attach_rows({'sheet':full['sheet'],'q':'213','lines':[line('213',.4)],
        'coverage':coverage,'sheet_context':note_context(full)},'213',lambda _: {
            'coverage':coverage,'matches':[{'sheet':'drawings.pdf#18','kind':'room-finish','title':'FINISH SCHEDULE',
            'headers':list(cells),'row':{'key':'213','cells':cells}}],'count':1})
    out=json.loads(indexed_code_json(payload,12000))
    assert out['source_definitions']['tables'][0]['rows'][0]['values']['BASE']==''
    assert 'UNLESS A DIFFERENT HEIGHT IS SHOWN.' in out['sheet_context']['notes'][0]['text']
    assert out['coverage']['model_diagnostic_details']['failed']['total']==138
    coverage['failed'].append({'reason':'index_stale'})
    assert any(r['reason']=='index_stale' for r in source_coverage(coverage)['failed'])


def test_cited_rows_fit_beside_large_note_context_using_actual_envelope_size():
    cells={f'FIELD {i}':{'text':f'SOURCE VALUE {i}','bbox':[.1,.2,.2,.3]} for i in range(22)}
    payload={'sheet':'drawings.pdf#7','q':'UNIT-1','lines':[],
        'sheet_context':{'notes':[{'text':'SOURCE CONDITION '+('A'*5400)}]},
        'indexed_rows':[{'sheet':'drawings.pdf#7','kind':'equipment','headers':list(cells),
                         'row':{'key':'UNIT-1','cells':cells}}],
        'indexed_rows_coverage':{'complete':True},'indexed_rows_total':1}
    spacious=indexed_code_json(payload,12000)
    assert spacious is not None
    # This packet fits, even though a fixed 1600-character reserve would reject it.
    fitted=indexed_code_json(payload,len(spacious)+10)
    assert fitted is not None
    view=json.loads(fitted)
    assert view['sheet_context']==payload['sheet_context']
    assert view['source_definitions']['tables'][0]['rows'][0]['values']=={k:v['text']for k,v in cells.items()}


def test_centered_table_heading_keeps_both_source_note_columns_and_wrapped_exception():
    header={'text':'NOTES:','bbox':[.35,.2,.45,.21]}
    left={'text':'1. PROVIDE ITEM A.','bbox':[.1,.23,.3,.24]}
    continuation={'text':'EXCEPT WHERE MARKED.','bbox':[.11,.245,.3,.255]}
    right={'text':'2. PROVIDE ITEM B.','bbox':[.6,.23,.85,.24]}
    irrelevant={'text':'9. OTHER TABLE.','bbox':[.1,.75,.3,.76]}
    full={'sheet':'drawings.pdf#7','lines':[header,left,continuation,right,irrelevant]}
    region=[.05,.1,.9,.4]
    out=note_context(full,regions=[region],preferred_regions=[region])
    assert [n['text'] for n in out['notes']]==['1. PROVIDE ITEM A.\nEXCEPT WHERE MARKED.','2. PROVIDE ITEM B.']
    assert out['headings'][0]['source_table_region']==region
    assert out['headings'][0]['notes_omitted']==0


def test_native_line_joined_across_numbered_columns_keeps_each_note_with_its_own_box():
    words=[{'text':t,'bbox':[x,.23,x+.015,.24],'confidence':.95} for t,x in
           [('1.',.1),('ITEM',.13),('A.',.17),('2.',.6),('ITEM',.63),('B.',.67)]]
    full={'sheet':'drawings.pdf#7','lines':[{'text':'NOTES:','bbox':[.35,.2,.45,.21]},
        {'text':'1. ITEM A. 2. ITEM B.','bbox':[.1,.23,.685,.24],'words':words}]}
    out=note_context(full,regions=[[.05,.1,.9,.4]])
    assert [n['text'] for n in out['notes']]==['1. ITEM A.','2. ITEM B.']
    assert out['notes'][0]['bbox'][2]<out['notes'][1]['bbox'][0]
    assert all(n['confidence_min']==.95 for n in out['notes'])


def test_schedule_note_header_is_not_a_block_of_equipment_rows():
    raw={'sheet':'s.pdf','lines':[line('NOTES',.11,x=.7),line('RTU - 1 TRANE',.14,x=.1),
        line('1. PROVIDE CURB.',.32,x=.1),line('NOTES:',.30,x=.1)]}
    notes=note_context(raw,regions=[[.05,.10,.95,.4]],header_regions=[[.65,.10,.92,.13]],budget=10000)
    assert len(notes['notes'])==1 and notes['notes'][0]['text']=='1. PROVIDE CURB.'


def test_qualified_continued_headings_keep_their_own_columns():
    raw={'sheet':'a.pdf','lines':[line('GENERAL NOTES: ARCHITECTURAL',.1,x=.1),line('1. INSTALL BASE.',.13,x=.1),
        line('GENERAL NOTES - CONTINUED',.1,x=.6),line('19. FINISH ENTIRE WALL.',.13,x=.6)]}
    out=note_context(raw,budget=10000)
    assert [n['text'] for n in out['notes']]==['1. INSTALL BASE.','19. FINISH ENTIRE WALL.']


def test_notes_above_schedule_end_at_final_header_band():
    from drawing_read_context import note_context
    raw={'lines':[{'text':text,'bbox':box} for text,box in [
        ('LOUVER SCHEDULE',[.1,.1,.5,.12]),('NOTES:',[.1,.15,.2,.17]),
        ('1. SELECT COLOR.',[.1,.18,.5,.20]),('2. MATCH OPENING.',[.1,.21,.5,.23]),
        ('SYMBOL',[.1,.24,.2,.26]),('OAL-1 OUTSIDE AIR',[.1,.27,.5,.29])]]}
    view=note_context(raw,regions=[[.1,.1,.8,.4]],header_regions=[[.1,.24,.8,.26]],budget=50000)
    assert [n['text'] for n in view['notes']]==['1. SELECT COLOR.','2. MATCH OPENING.']


def test_drawing_index_descriptions_are_not_note_sections_and_later_notes_survive():
    def at(text,y,height=.01):
        return {'text':text,'bbox':[.1,y,.6,y+height],'sources':['ocr']}
    full={'sheet':'p.pdf','lines':[
        at('DRAWING INDEX',.05,.02),at('M0.01 Mechanical Legend and Notes',.08),
        at('M0.02 Energy Code Notes',.10),at('Electrical Legend and Notes',.12),
        at('Electrical Panel Schedules',.14),at('GENERAL NOTES',.20,.02),
        at('1. KEEP EXISTING FLOOR EXCEPT WHERE SHOWN.',.24),
        at('DESIGN CRITERIA',.28,.02),at('UNRELATED DESIGN DATA',.31)]}
    result=note_context(full,budget=10000)
    assert [h['text'] for h in result['headings']]==['GENERAL NOTES']
    assert [n['text'] for n in result['notes']]==['1. KEEP EXISTING FLOOR EXCEPT WHERE SHOWN.']
