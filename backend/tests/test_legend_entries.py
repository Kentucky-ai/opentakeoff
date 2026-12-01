import copy
import json
import pytest
from reading.legend_entries import legend_entries


def line(text,x,y,width=.15):
    return {'text':text,'bbox':[x,y,x+width,y+.006]}


def source():
    return {'sheet':'fictional.pdf#2','lines':[
        line('WB-1',.1,.1,.02),line('WALL BASE',.125,.1),
        line('MANUFACTURER: BASE MAKER',.125,.11),
        line('STYLE: VINYL',.125,.12),line('COLOR:',.125,.13),
        line('ACT-1',.1,.2,.02),line('MANUFACTURER: CEILING MAKER',.125,.21),
        line('STYLE: CEILING STYLE',.125,.22),
        line('RF-1',.4,.1,.02),line('MANUFACTURER: FLOOR MAKER',.425,.11),
        line('SKU: FLOOR SKU',.425,.12)],'truncated':False}


def test_adjacent_columns_and_next_product_never_become_base_fields():
    r=source();original=copy.deepcopy(r);out=legend_entries(r,'WB-1')
    assert out['status']=='found'
    texts=[l['text']for l in out['entries'][0]['lines']]
    assert 'STYLE: VINYL' in texts and 'COLOR:' in texts
    assert not any('CEILING' in s or 'FLOOR' in s for s in texts)
    assert r==original


def test_last_product_stops_at_large_gap_and_retains_own_fields():
    r=source();r['lines'].append(line('UNRELATED NOTE',.125,.8))
    out=legend_entries(r,'ACT-1')
    assert out['status']=='found'
    assert 'UNRELATED' not in json.dumps(out)


@pytest.mark.parametrize('incomplete',[{'truncated':True},{'coverage':{'complete':False}}])
def test_truncated_source_is_not_a_definition_or_absence_claim(incomplete):
    r=source();r.update(incomplete)
    out=legend_entries(r,'WB-1')
    assert out['status']=='incomplete_source' and not out['entries'] and not out['absence_claimed']


def test_multiple_source_definitions_remain_ambiguous():
    r=source();r['lines'] += [line('WB-1',.7,.1,.02),line('MANUFACTURER: OTHER',.725,.11),line('STYLE: OTHER',.725,.12)]
    out=legend_entries(r,'WB-1')
    assert out['status']=='ambiguous' and len(out['entries'])==2


def test_schedule_code_occurrences_without_fields_are_not_definitions():
    r={'lines':[line('WB-1',.5,.5)],'truncated':False}
    assert legend_entries(r,'WB-1')['status']=='not_located'


def test_model_projection_retains_entry_and_source_limits():
    import agent_tools
    r=source();r.update(legend_lookup=legend_entries(r,'WB-1'),partial=True,has_more=True,next_offset=12,
        coverage={'complete':False},reading_source='native',words=[{'text':'duplicate'*10000}])
    out=json.loads(agent_tools.result_text(r,4000))
    assert out['legend_lookup']==r['legend_lookup']
    assert out['partial'] and out['has_more'] and out['next_offset']==12
    assert out['reading_source']=='native'


def test_exact_code_route_reads_original_entry_even_when_index_pending(tmp_path,monkeypatch):
    import main,store
    from reading import tools
    monkeypatch.setattr(store,'PROJECTS_DIR',tmp_path)
    project=store.create_project('Handoff fixture','','','')
    monkeypatch.setattr(main,'_reading_context',lambda pid:{})
    monkeypatch.setattr(main,'_with_indexed_code_rows',lambda pid,result,*a,**k:result)
    calls=[]
    def read(context,sheet,**kwargs):
        calls.append(kwargs['q'])
        result=source()
        if kwargs['q']:
            result['lines']=[r for r in result['lines']if kwargs['q'] in r['text']]
        return result
    monkeypatch.setattr(tools,'indexed_sheet_text',read)
    result=main.canvas_sheet_lines(project['id'],'fictional.pdf#2',q='WB-1',max_lines=100,ocr='auto',_=None)
    assert calls==['WB-1','']
    assert result['legend_lookup']['status']=='found'
    assert 'CEILING STYLE' not in json.dumps(result['legend_lookup'])
    assert 'FLOOR SKU' not in json.dumps(result['legend_lookup'])


@pytest.mark.parametrize('rotation',[0,90,180,270])
def test_native_text_formatter_does_not_join_distant_products(rotation):
    import subprocess,shutil,pathlib
    if not shutil.which('node'):pytest.skip('Node unavailable')
    def word(text,box):
        x0,y0,x1,y1=box
        if rotation==90:box=[1-y1,x0,1-y0,x1]
        elif rotation==180:box=[1-x1,1-y1,1-x0,1-y0]
        elif rotation==270:box=[y0,1-x1,y1,1-x0]
        return {'text':text,'bbox':box,'source':'text','rot':rotation,'confidence':1}
    native={'page_pt':[500,1000]if rotation in [90,270]else[1000,500],
            'words':[word('WB-1',[.1,.2,.13,.22]),word('WALL BASE',[.135,.2,.2,.22]),
                     word('SKU:',[.5,.2,.53,.22]),word('FLOOR-ONLY',[.535,.2,.61,.22])]}
    source=pathlib.Path(__file__).resolve().parents[2]/'frontend/src/lib/reading/textLines.mjs'   # public-build: optional
    if not source.is_file():
        pytest.skip("the native text formatter is the Plan Indexer's (private)")
    module=source.as_uri()
    script=f"import {{formatSheetWords}} from '{module}';let input='';for await(const c of process.stdin)input+=c;process.stdout.write(JSON.stringify(formatSheetWords(JSON.parse(input),{{sheet:'fixture.pdf'}})));"
    run=subprocess.run(['node','--input-type=module','-e',script],input=json.dumps(native),capture_output=True,text=True,check=True)
    result=json.loads(run.stdout)
    assert [x['text']for x in result['lines']]==['WB-1 WALL BASE','SKU: FLOOR-ONLY']
    assert result['coverage']['complete']


def test_unfinished_index_exposes_available_original_without_claiming_index_coverage(tmp_path,monkeypatch):
    import plan_index,store
    monkeypatch.setattr(store,'PROJECTS_DIR',tmp_path)
    monkeypatch.setattr(store,'get_project',lambda pid:{})
    folder=tmp_path/'fixture'/'source';folder.mkdir(parents=True);(folder/'plans.pdf').write_bytes(b'fixture')
    monkeypatch.setattr(plan_index,'plan_files',lambda *a:[{'name':'plans.pdf','sha256':'sourcehash'}])
    monkeypatch.setattr(plan_index,'state',lambda *a:{'files':{'sourcehash':{'pages':12,'pages_read':3}}})
    monkeypatch.setattr(plan_index,'pages_for',lambda *a:None)
    monkeypatch.setattr(plan_index,'file_error',lambda *a:'')
    monkeypatch.setattr(plan_index,'available',lambda:True)
    monkeypatch.setattr(plan_index,'running',lambda *a:True)
    monkeypatch.setattr(plan_index,'graph',lambda *a:None)
    r=plan_index.summary('fixture')
    assert r['state']=='indexing' and r['pages_indexed']==0
    assert r['source_read_recovery']['files']==[{'name':'plans.pdf','pages_known':12,'original_available':True}]
    assert r['source_read_recovery']['index_completion_required'] is False
    (folder/'plans.pdf').unlink()
    assert plan_index.summary('fixture')['source_read_recovery']['files'][0]['original_available'] is False


def test_long_manufacturer_ending_just_inside_next_column_is_not_dropped():
    r=source()
    for item in r['lines']:
        if item['text']=='MANUFACTURER: CEILING MAKER':item['bbox'][2]=.399
    entry=legend_entries(r,'ACT-1')
    assert entry['status']=='found'
    assert 'MANUFACTURER: CEILING MAKER'in [x['text']for x in entry['entries'][0]['lines']]
    assert 'FLOOR SKU' not in json.dumps(entry)
