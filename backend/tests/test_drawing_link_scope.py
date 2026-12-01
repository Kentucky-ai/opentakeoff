"""Positive and negative relationship controls; these are records, not real PDFs."""
from drawing_read_context import lettered_table_footers
from reading import source_links as L
from test_drawing_source_links import table,page


def test_note_in_pressure_header_links_its_own_note_not_the_numeric_pressure():
    column='GENERATOR SIDE DATA (NOTE 3) STEAM PRESSURE (PSIG)'
    own=table('p.pdf','STEAM GENERATOR',[('SG-1',{column:'80'})],
        [('3','3. PROVIDE STEAM TRAPS WITH SYSTEM.',[.1,.46,.8,.48])])
    own['header_cells']={column:{'text':'GENERATOR SIDE DATA (NOTE 3)','bbox':[.1,.1,.8,.15]}}
    other=table('p.pdf','TRAP SCHEDULE',[],[('80','80. OTHER DEFINITION.',[.6,.6,.9,.62])])
    index=L.build({'tables':[own,other]},[page('p.pdf')]);nodes={n['id']:n for n in index['nodes']}
    cell=next(n for n in nodes.values() if n['kind']=='cell')
    edges=[e for e in index['links'] if e['source']==cell['id'] and e['kind']=='note_reference']
    assert [e['label']for e in edges]==['3']
    assert edges[0]['status']=='resolved' and edges[0]['reference_location']=='column_header'
    assert edges[0]['reference_bbox']==[.1,.1,.8,.15]
    assert nodes[edges[0]['targets'][0]]['text']=='3. PROVIDE STEAM TRAPS WITH SYSTEM.'
    row=next(n for n in nodes.values() if n['kind']=='row')
    assert any(e['source']==row['id'] and e.get('reference_location')=='column_header' and e.get('label')=='3' for e in index['links'])


def test_other_table_only_note_is_a_candidate_not_a_resolved_dependency():
    source=table('p.pdf','FAN SCHEDULE',[('F-1',{'REMARKS':'SEE NOTE 3'})])
    other=table('p.pdf','CHILLER SCHEDULE',[],[('3','3. CHILLER ONLY REQUIREMENT.',[.6,.6,.9,.62])])
    index=L.build({'tables':[source,other]},[page('p.pdf')]);nodes={n['id']:n for n in index['nodes']}
    for kind in ('cell','row'):
        root=next(n for n in nodes.values() if n['kind']==kind)
        e=next(e for e in index['links']if e['source']==root['id'] and e['kind']=='note_reference')
        assert e['status']=='unresolved' and e['targets']==[]
        assert e['unresolved_reason']=='notes_owned_by_other_tables'
        assert nodes[e['candidate_ids'][0]]['heading']=='CHILLER SCHEDULE'


def test_an_owned_note_refers_to_its_own_table_even_when_another_table_reuses_number():
    source=table('p.pdf','FAN SCHEDULE',[],[('1','1. SEE NOTE 2.',[.1,.46,.4,.48]),('2','2. FAN ONLY.',[.1,.49,.4,.51])])
    other=table('p.pdf','CHILLER SCHEDULE',[],[('2','2. CHILLER ONLY.',[.6,.6,.9,.62])])
    index=L.build({'tables':[source,other]},[page('p.pdf')]);nodes={n['id']:n for n in index['nodes']}
    first=next(n for n in nodes.values() if n['kind']=='note' and n.get('note_key')=='1')
    e=next(e for e in index['links'] if e['source']==first['id'] and e['kind']=='note_reference')
    assert e['status']=='resolved' and e['applicability']=='unverified'
    assert [nodes[t]['text'] for t in e['targets']]==['2. FAN ONLY.']


def test_data_row_is_not_a_note_definition_and_cannot_reappear_as_an_unboxed_fallback():
    text='80 ARMSTRONG FT-4000 NOTES 4, 5'
    source=table('p.pdf','TRAP SCHEDULE',[('TR-1',{'PRESSURE':'80','MANUFACTURER':'ARMSTRONG'})],
        [('80',text,[.1,.2,.29,.22])])
    source['notes']=[text]
    index=L.build({'tables':[source]},[page('p.pdf')])
    assert not any(n['kind']=='note' and n.get('note_key')=='80' for n in index['nodes'])
    assert any(n['kind']=='cell' and n['text']=='80' for n in index['nodes'])


def test_another_pages_data_geometry_does_not_suppress_a_valid_source_note():
    source=table('p.pdf','CONTINUED SCHEDULE',[('X',{'MARK':'X'})],[('1','1. SOURCE PAGE NOTE.',[.1,.2,.19,.22])])
    source['rows'][0]['sheet']='p.pdf#2'
    index=L.build({'tables':[source]},[page('p.pdf'),page('p.pdf#2')])
    assert any(n['kind']=='note' and n['text']=='1. SOURCE PAGE NOTE.' for n in index['nodes'])


def test_sheet_paragraph_reader_cannot_reintroduce_a_note_from_inside_a_data_row():
    source=table('p.pdf','TRAP SCHEDULE',[('TR-1',{'PRESSURE':'80','MANUFACTURER':'ARMSTRONG'})])
    p=page('p.pdf',[('NOTES',[.1,.16,.2,.18]),('80 ARMSTRONG FT-4000 NOTES 4, 5',[.1,.2,.29,.22])])
    index=L.build({'tables':[source]},[p])
    assert not any(n['kind']=='note' and n.get('note_key')=='80' for n in index['nodes'])
    assert any(n['kind']=='cell' and n['text']=='80' for n in index['nodes'])


def test_unheaded_letter_list_stays_inside_its_table_and_resolves_its_own_marker():
    own=table('p.pdf','LOAD SCHEDULE',[('AHU-1',{'NOTES':'B'})]);own['region']=[.05,.05,.5,.45]
    own['notes']=['A. LOAD SUMMARY. B. BOILER STAGING. EXCEPT EXISTING WORK.']
    other=table('p.pdf','POINTS LIST',[],[('B','B. POINT ADJUSTABLE.',[.6,.46,.9,.48])]);other['region']=[.55,.05,.95,.5]
    p=page('p.pdf',[('A. LOAD SUMMARY.',[.1,.25,.4,.26]),('B. BOILER STAGING.',[.1,.28,.4,.29]),('EXCEPT EXISTING WORK.',[.12,.30,.45,.31])])
    index=L.build({'tables':[own,other]},[p]);nodes={n['id']:n for n in index['nodes']}
    cell=next(n for n in nodes.values() if n['kind']=='cell')
    e=next(e for e in index['links']if e['source']==cell['id'] and e['kind']=='note_reference')
    assert e['status']=='resolved'
    assert [nodes[t]['text']for t in e['targets']]==['B. BOILER STAGING.\nEXCEPT EXISTING WORK.']
    assert nodes[e['targets'][0]]['heading']=='LOAD SCHEDULE'
    assert len([n for n in nodes.values() if n['kind']=='note' and n.get('heading')=='LOAD SCHEDULE'])==2


def test_unheaded_footer_requires_consecutive_letters_below_final_data():
    def line(text,y,x=.1):return {'text':text,'bbox':[x,y,x+.2,y+.01]}
    region=[.05,.05,.8,.5]
    assert lettered_table_footers({'lines':[line('A. ONE.',.23)]},region,.2)==[]
    assert lettered_table_footers({'lines':[line('A. ONE.',.23),line('C. THREE.',.26)]},region,.2)==[]
    assert lettered_table_footers({'lines':[line('A. ONE.',.23),line('B. TWO.',.26)]},region,.3)==[]
    assert lettered_table_footers({'lines':[line('A. ONE.',.23),line('B. TWO.',.26,.5)]},region,.2)==[]
