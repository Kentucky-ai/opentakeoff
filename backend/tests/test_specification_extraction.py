"""Real legacy pipeline boundaries with fictional sources and scripted providers."""
import base64
import hashlib

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

import background_jobs, jobs, main, store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel, ScopeItem, Measure
from specifications import extraction, requirements
from test_specification_api import project
from test_specification_requirements import proposal, accept, USER


@pytest.fixture
def ready(project,monkeypatch):
    folder,sha,g=project
    raw=b'%PDF-fictional drawing bytes';drawing_sha=hashlib.sha256(raw).hexdigest()
    (folder/'source'/'drawing.pdf').write_bytes(raw)
    record=store.get_project('fictional');record['source_files'].append({'name':'drawing.pdf','kind':'plan','sha256':drawing_sha,'bytes':len(raw)})
    store.update_project('fictional',source_files=record['source_files'],ai_settings={'parser':True})
    row=requirements.propose('fictional',requirements.ProposeRequest(**proposal(sha,g)),USER)
    requirements.review('fictional',row['id'],requirements.ReviewRequest(**accept()),USER)
    monkeypatch.setattr(background_jobs,'wake_worker',lambda:None)
    monkeypatch.setattr(jobs,'JOBS',{})
    return folder,sha,g,row,base64.b64encode(raw).decode()


def isolate_provider(monkeypatch,calls):
    def prepare(pdfs,pid):
        assert all(p['kind']=='plan' for p in pdfs)
        return pdfs,{}
    monkeypatch.setattr('reading.model_inputs.prepare_model_inputs',prepare)
    monkeypatch.setattr(pipeline,'_expand_oversized',lambda rows:rows)
    monkeypatch.setattr(pipeline,'_should_triage',lambda rows:False)
    def extract(blocks,instruction,**kwargs):
        calls.append(blocks)
        return {'scope_items':[],'spec_lines':[{'source_file':'manual.pdf','text':'A made-up book requirement.'}]}
    monkeypatch.setattr(pipeline,'_extract_once_uncached',extract)
    monkeypatch.setattr(pipeline,'_call_extraction',extract)


def test_full_parse_and_crossref_use_bounded_excerpts_not_book_pdf(ready,monkeypatch):
    folder,sha,g,row,drawing_b64=ready;calls=[];isolate_provider(monkeypatch,calls)
    manual=ScopeItem(id='measured',finish_tag='CUSTOM',measure=Measure(area_sf=31,source='manual'))
    reviewed=ScopeItem(id='reviewed-source',finish_tag='ACCEPTED',reviewed=True,measure=Measure(area_sf=18,source='extracted'))
    pipeline.save_model('fictional',WorksheetModel(project_id='fictional',scope_items=[manual,reviewed]))
    with extraction.bound('fictional',extraction.capture('fictional')):
        model=pipeline.run_extraction('fictional',do_crossref=True)
    assert len(calls)==2
    for blocks in calls:
        documents=[b for b in blocks if b['type']=='document']
        assert len(documents)==1 and documents[0]['source']['data']==drawing_b64
        text=''.join(b.get('text','') for b in blocks)
        assert 'aluminum is explicitly scheduled' in text and 'scope_complete' in text and sha in text
    assert all('made-up' not in r.text for r in model.spec_lines)
    assert any(r.id=='SL-'+row['id'] and r.source_path=='manual.pdf' for r in model.spec_lines)
    assert next(s for s in model.scope_items if s.id=='measured').measure.area_sf==31
    assert next(s for s in model.scope_items if s.id=='reviewed-source').measure.area_sf==18
    raw=pipeline.load_raw('fictional')
    assert raw['_specification_input']['requirements']['bindings'][0]['requirement_id']==row['id']
    assert store.get_project('fictional')['specification_reading']['scope_complete'] is False
    assert any(f.id=='specification-partial-review' for f in model.flags)


def test_book_only_ingest_uses_reviewed_rows_without_provider_and_retains_other_facts(ready,monkeypatch):
    _,sha,_,row,_=ready
    pipeline.save_raw('fictional',{'spec_lines':[{'source_file':'drawing.pdf','text':'Keep this drawing note.'}],
        'rooms':[{'name':'Existing room','number':'101'}]})
    monkeypatch.setattr(pipeline,'_extract_once',lambda *a,**k:pytest.fail('book sent to provider'))
    with extraction.bound('fictional',extraction.capture('fictional')):
        model=pipeline.ingest_document('fictional',sha)
    assert any(r.name=='Existing room' for r in model.rooms)
    assert {s.text for s in model.spec_lines}=={'Keep this drawing note.',proposal(sha,ready[2])['interpretation']}


def test_source_pdf_boundary_rejects_direct_book_attachment(ready):
    for kind in ('specification','mixed','reference'):
        with pytest.raises(HTTPException):pipeline._doc_blocks([{'name':'manual.pdf','document_role':kind,'kind':'plan','b64':'must-not-leave'}])
    assert 'b64' not in next(s for s in pipeline._source_pdfs('fictional') if s['kind']=='spec')


def test_unindexed_book_refused_before_paid_reservation(ready,monkeypatch):
    folder,_,_,_,_=ready;(folder/'specifications'/'active.json').write_text('{}')
    monkeypatch.setattr('parse_admission.reserve',lambda *a:pytest.fail('paid reservation before specification readiness'))
    monkeypatch.setattr(jobs,'_check_cost_caps',lambda *a:pytest.fail('paid path entered'))
    with pytest.raises(HTTPException,match='Index'):jobs.start_parse('fictional')


def test_reassess_preflight_failure_leaves_terminal_error(ready,monkeypatch):
    folder,_,_,_,_=ready;(folder/'specifications'/'active.json').write_text('{}')
    jobs._set_status('fictional',{'state':'running','started':'before'})
    monkeypatch.setattr(jobs,'_run_reassess_bound',lambda *a:pytest.fail('unindexed reassessment ran'))
    jobs._run_reassess('fictional')
    assert jobs.status('fictional')['state']=='error'
    assert jobs.status('fictional')['started']=='before'


def test_http_parse_refuses_unindexed_source_before_dispatch_or_approval(ready,monkeypatch):
    folder,_,_,_,_=ready;(folder/'specifications'/'active.json').write_text('{}')
    monkeypatch.setattr(main.claude,'is_configured',lambda:True)
    monkeypatch.setattr(main.suites,'require_available',lambda *a:None)
    monkeypatch.setattr('parse_admission.require_approval',lambda *a:pytest.fail('approval before spec readiness'))
    monkeypatch.setattr(jobs,'start_parse',lambda *a,**k:pytest.fail('dispatch before spec readiness'))
    monkeypatch.setattr(pipeline,'_pdf_page_count',lambda *a:1)
    response=TestClient(main.app).post('/api/projects/fictional/parse?mode=extract',json={'sheets':['drawing.pdf']})
    assert response.status_code==409 and 'Index' in response.text


def test_durable_job_retains_exact_review_and_refuses_later_revocation(ready,monkeypatch):
    _,_,_,row,_=ready
    monkeypatch.setattr(jobs,'_check_cost_caps',lambda *a:None)
    monkeypatch.setattr('parse_admission.reserve',lambda *a:None)
    binding=extraction.capture('fictional');jobs.start_parse('fictional',do_crossref=False)
    job=background_jobs.claim('restarted-worker')
    assert job['args'][-1]==binding
    requirements.review('fictional',row['id'],requirements.ReviewRequest(**accept(decision='rejected',base_revision=2,operation_id='revoke')),USER)
    monkeypatch.setattr(pipeline,'run_extraction',lambda *a,**k:pytest.fail('stale worker called provider'))
    try:background_jobs.execute(job)
    finally:job['lock'].close()
    assert background_jobs.status('fictional')['state']=='error'


def test_mid_read_review_change_cannot_publish_a_model(ready,monkeypatch):
    folder,_,_,row,_=ready;calls=[];isolate_provider(monkeypatch,calls)
    original=pipeline._extract_once_uncached
    def changed(*args,**kwargs):
        result=original(*args,**kwargs)
        requirements.review('fictional',row['id'],requirements.ReviewRequest(**accept(decision='rejected',base_revision=2,operation_id='revoke')),USER)
        return result
    monkeypatch.setattr(pipeline,'_extract_once_uncached',changed)
    with extraction.bound('fictional',extraction.capture('fictional')):
        with pytest.raises(HTTPException):pipeline.run_extraction('fictional',do_crossref=False)
    assert not (folder/'model.json').exists() and not (folder/'raw.json').exists()


def test_old_unbound_worker_never_falls_back_to_a_whole_book(ready,monkeypatch):
    monkeypatch.setattr(jobs,'_run_bound',lambda *a:pytest.fail('unbound worker ran'))
    jobs._run('fictional',False)
    assert jobs.status('fictional')['state']=='error'


def test_cost_counts_drawing_pages_and_context_not_all_book_pages(ready,monkeypatch):
    monkeypatch.setattr(pipeline,'_pdf_page_count',lambda path,sha:1000 if path.name=='manual.pdf' else 10)
    result=pipeline.estimate_parse('fictional')
    assert result['pages']==10 and result['files']==1 and result['specification_pages']==1000
    assert result['specification_context_allowance_usd']>0
    assert result['est_cost_usd']<pipeline.USD_PER_PAGE*1000*pipeline.parse_cost_multiple()


def test_partial_review_is_a_bid_readiness_warning_even_after_full_page_reads(ready):
    from readiness import compute
    result=compute(WorksheetModel(project_id='fictional'),store.get_project('fictional'))
    assert any(c['key']=='specification_review' and c['status']=='warn' for c in result['checks'])


def test_mixed_drawing_specification_role_refuses_instead_of_dropping_drawing_pages(ready):
    record=store.get_project('fictional');record['source_files'][0]['document_role']='mixed'
    store.update_project('fictional',source_files=record['source_files'])
    with pytest.raises(HTTPException,match='Split'):extraction.capture('fictional')


@pytest.mark.parametrize('legs',[2,3])
def test_all_union_legs_receive_only_drawings_and_share_review_binding(ready,monkeypatch,legs):
    _,sha,_,_,drawing_b64=ready;seen=[]
    monkeypatch.setattr('reading.model_inputs.prepare_model_inputs',lambda rows,pid:(rows,{}))
    monkeypatch.setattr(pipeline,'_expand_oversized',lambda rows:rows)
    monkeypatch.setattr(pipeline,'_should_triage',lambda rows:False)
    monkeypatch.setattr(pipeline,'_extract_union_enabled',lambda:True)
    monkeypatch.setattr(pipeline,'_extract_union3_enabled',lambda:legs==3)
    def provider(blocks,*a,**kwargs):
        assert extraction.CURRENT.get() is not None
        extraction.before_model_call('fictional')
        assert [b['source']['data'] for b in blocks if b['type']=='document']==[drawing_b64]
        assert sha in ''.join(b.get('text','') for b in blocks)
        seen.append(blocks)
        return {'finish_schedule':[],'scope_items':[],'spec_lines':[]}
    for name in ('_call_extraction_gemini','_call_extraction_claude','_call_extraction_openai'):
        monkeypatch.setattr(pipeline,name,provider)
    with extraction.bound('fictional',extraction.capture('fictional')):
        pipeline.run_extraction('fictional',do_crossref=False)
    assert len(seen)==legs


def test_risk_summary_keeps_long_qualifiers_and_discloses_partial_source(ready):
    import json
    from modules.estimator_guide.engines.risk import _model_summary
    from modules.estimator_guide.model import SpecLine
    text='Provide protection. '*20+'Except in occupied rooms.'
    model=WorksheetModel(project_id='fictional',spec_lines=[SpecLine(id='long',text=text),
        SpecLine(id='old-book-row',source_path='manual.pdf',text='Stale book interpretation.'),
        SpecLine(id='SL-spec-requirement-old',text='Revoked interpretation.')])
    data=json.loads(_model_summary(model))
    assert data['spec_lines'][0]['text']==text
    assert len(data['spec_lines'])==1 and data['spec_lines_omitted']==2
    assert not data['specification_context']['scope_complete'] and 'does not mean absent' in data['specification_notice']


def test_explicit_drawing_correction_is_honored_through_the_model_boundary(ready):
    record=store.get_project('fictional');record['source_files'][0]['document_role']='drawing'
    store.update_project('fictional',source_files=record['source_files'])
    assert extraction.capture('fictional') is None
    rows=pipeline._source_pdfs('fictional')
    assert all(row['kind']=='plan' for row in rows)
    assert len(pipeline._doc_blocks(rows))==2
