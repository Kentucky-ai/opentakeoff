"""Explicit upload through durable indexing, recovery and source replacement."""
from pdf_fixtures import real_pdf
import hashlib
import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
import background_jobs,config,jobs,main,store
from specifications import intake,service,storage
from specifications.contracts import Generation
from specifications.structure import build
from test_specification_structure import source
from conftest import TEST_ROSTER


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setenv('OTP_COLLAB_STORE','files');monkeypatch.setenv('OTP_MULTI_REPLICA','0')
    monkeypatch.setattr(config,'WORKSPACE_DIR',tmp_path)
    monkeypatch.setattr(store,'PROJECTS_DIR',tmp_path/'projects')
    monkeypatch.setattr(background_jobs,'wake_worker',lambda:None)
    monkeypatch.setattr('otp_users.roster',lambda:dict(TEST_ROSTER))
    monkeypatch.setattr(main.plan_index,'schedule',lambda *a:None)
    directory=store.PROJECTS_DIR/'fictional';directory.mkdir(parents=True)
    (directory/'project.json').write_text(json.dumps({'id':'fictional','name':'Fictional','source_files':[]}))
    def parse(path,*a,**k):
        g=build(source(['SECTION 26 05 19 - CONDUCTORS','A. Provide copper conductors.']))
        data=g.model_dump();sha=hashlib.sha256(path.read_bytes()).hexdigest()
        data.update(source_sha256=sha,source_bytes=path.stat().st_size)
        for b in data['blocks']:
            for c in b['citations']:c['source_sha256']=sha
        return Generation.model_validate(data),{}
    # the Plan Indexer (kind=specs) reads the book; here a fixture reader stands in for the service
    monkeypatch.setattr(service,'parse',parse,raising=False)
    import plan_indexer_client
    def index_specs(project_id,project_dir,rows):
        published=[]
        for row in rows:
            _,path=storage.source(project_id,row['sha256'])
            try:generation,_=service.parse(path)
            except Exception as error:return {'state':'error','published':published,'message':str(error)}
            storage.publish(project_id,generation);published.append(row['sha256'])
        return {'state':'ready','published':published,'message':''}
    monkeypatch.setattr(plan_indexer_client,'index_specs',index_specs)
    return TestClient(main.app)


def upload(client,name,body=real_pdf('fictional first'),kind='specification'):
    response=client.post('/api/projects/fictional/upload',data={'document_type':kind},files={'files':(name,body,'application/pdf')})
    assert response.status_code==200,response.text
    return response.json()


def run_next():
    job=background_jobs.claim('fixture','spec');assert job
    background_jobs.execute(job)
    return job


def test_explicit_misnamed_spec_upload_indexes_and_serves_cited_source(client):
    result=upload(client,'A101.pdf');row=result['source_files'][0];sha=row['sha256']
    assert row['document_role']=='specification' and row['document_role_origin']=='upload'
    assert intake.state('fictional',sha)['state']=='queued'
    assert not (store.PROJECTS_DIR/'fictional'/'model.json').exists()
    run_next()
    assert intake.state('fictional',sha)['state']=='ready'
    answer=client.get('/api/projects/fictional/specifications/search',params={'source_sha256':sha,'q':'copper'})
    assert answer.status_code==200 and 'copper conductors' in answer.text
    clause=answer.json()['evidence'][0]
    assert answer.json()['source_sha256']==sha and clause['citations'][0]['page_ordinal']==1
    assert client.get('/api/projects/fictional/specifications/source',params={'source_sha256':sha}).content==real_pdf('fictional first')


def test_multiple_books_wait_durably_and_drain_in_order(client):
    first=upload(client,'first.pdf')['source_files'][0]['sha256']
    second=upload(client,'second.pdf',real_pdf('second'))['source_files'][1]['sha256']
    assert intake.state('fictional',second)['state']=='waiting'
    run_next()
    assert intake.state('fictional',first)['state']=='ready'
    assert intake.state('fictional',second)['state']=='queued'
    run_next();assert intake.state('fictional',second)['state']=='ready'


def test_new_book_does_not_invalidate_unrelated_source_claim(client):
    first=upload(client,'first.pdf')['source_files'][0]['sha256']
    job=background_jobs.claim('fixture','spec');token=background_jobs.CURRENT.set(job)
    try:
        upload(client,'second.pdf',real_pdf('second'))
        background_jobs.validate_sources('fictional')
    finally:background_jobs.CURRENT.reset(token);job['lock'].close()
    assert first


def test_replacement_invalidates_old_citations_and_indexes_new_bytes(client):
    old=upload(client,'A101.pdf')['source_files'][0]['sha256'];run_next()
    replacement=upload(client,'A101.pdf',real_pdf('new edition'))['source_files'][-1]
    assert replacement['revises']=='A101.pdf' and replacement['document_role']=='specification'
    assert client.get('/api/projects/fictional/specifications/search',params={'source_sha256':old,'q':'copper'}).status_code==404
    run_next();assert intake.state('fictional',replacement['sha256'])['state']=='ready'
    assert len(storage.source_entries('fictional'))==1


def test_addendum_keeps_both_sources_and_only_queues_new_book(client):
    old=upload(client,'manual.pdf')['source_files'][0]['sha256'];run_next()
    new=upload(client,'addendum-1.pdf',real_pdf('addendum'))['source_files'][-1]
    assert not new.get('revises') and len(storage.source_entries('fictional'))==2
    assert intake.state('fictional',old)['state']=='ready'
    run_next();assert intake.state('fictional',new['sha256'])['state']=='ready'


def test_worker_failure_is_visible_and_retry_reuses_uploaded_bytes(client,monkeypatch):
    sha=upload(client,'manual.pdf')['source_files'][0]['sha256'];real=service.parse
    def fail(*a,**k):raise RuntimeError('Fixture reader unavailable')
    monkeypatch.setattr(service,'parse',fail);run_next()
    assert intake.state('fictional',sha)['state']=='error'
    assert 'Fixture reader unavailable' in intake.state('fictional',sha)['message']
    monkeypatch.setattr(service,'parse',real)
    response=client.post('/api/projects/fictional/specifications/index',json={'source_sha256':sha})
    assert response.status_code==200
    run_next();assert intake.state('fictional',sha)['state']=='ready'


def test_chunk_type_is_bound_to_retry_identity(client):
    payload={'upload_id':'typed','name':'A101.pdf','index':'0','total':'1','document_type':'specification'}
    r=client.post('/api/projects/fictional/upload-chunk',data=payload,files={'chunk':('chunk',real_pdf('chunk'))})
    assert r.status_code==200 and r.json()['source_files'][0]['document_role']=='specification'
    changed=client.post('/api/projects/fictional/upload-chunk',data={**payload,'document_type':'drawing'},files={'chunk':('chunk',real_pdf('chunk'))})
    assert changed.status_code==409
    assert client.post('/api/projects/fictional/upload-chunk',data=payload,files={'chunk':('chunk',real_pdf('chunk'))}).json()==r.json()


@pytest.mark.parametrize('chunked', [False, True])
def test_explicit_duplicate_upload_reclassifies_upload_hint_and_indexes_once(client, chunked):
    body = real_pdf('fictional duplicate')
    prior = upload(client, 'A101.pdf', body, kind='drawing')['source_files'][0]
    if chunked:
        response = client.post('/api/projects/fictional/upload-chunk',
            data={'upload_id': 'reclassify', 'name': 'A101.pdf', 'index': '0',
                  'total': '1', 'document_type': 'specification'},
            files={'chunk': ('chunk', body)})
        assert response.status_code == 200, response.text
    else:
        upload(client, 'A101.pdf', body, kind='specification')
    rows = store.get_project('fictional')['source_files']
    assert len(rows) == 1 and rows[0]['sha256'] == prior['sha256']
    assert rows[0]['document_role'] == 'specification'
    assert rows[0]['document_role_origin'] == 'upload'
    assert intake.state('fictional', prior['sha256'])['state'] == 'queued'
    run_next()
    assert intake.state('fictional', prior['sha256'])['state'] == 'ready'


@pytest.mark.parametrize('chunked', [False, True])
def test_duplicate_upload_type_cannot_override_human_source_classification(client, chunked):
    body = real_pdf('fictional classified duplicate')
    prior = upload(client, 'A101.pdf', body, kind='drawing')['source_files'][0]
    response = client.post('/api/projects/fictional/specifications/source-role',
        json={'source_sha256': prior['sha256'], 'name': prior['name'], 'role': 'reference',
              'base_version': 0, 'operation_id': 'human-source-review'})
    assert response.status_code == 200, response.text
    if chunked:
        response = client.post('/api/projects/fictional/upload-chunk',
            data={'upload_id': 'preserve-review', 'name': 'A101.pdf', 'index': '0',
                  'total': '1', 'document_type': 'specification'},
            files={'chunk': ('chunk', body)})
        assert response.status_code == 200, response.text
    else:
        upload(client, 'A101.pdf', body, kind='specification')
    rows = store.get_project('fictional')['source_files']
    assert len(rows) == 1 and rows[0]['sha256'] == prior['sha256']
    assert rows[0]['document_role'] == 'reference'
    assert rows[0]['document_role_origin'] == 'human'
    assert rows[0]['document_role_version'] == 1
    assert len(rows[0]['document_role_history']) == 1
    assert intake.state('fictional', prior['sha256']) == {}


def test_resume_pending_recovers_request_before_enqueue(client,monkeypatch):
    from fastapi import HTTPException
    original=jobs._launch
    monkeypatch.setattr(jobs,'_launch',lambda *a:(_ for _ in ()).throw(HTTPException(409,'Busy')))
    sha=upload(client,'manual.pdf')['source_files'][0]['sha256']
    assert intake.state('fictional',sha)['state']=='waiting'
    monkeypatch.setattr(jobs,'_launch',original);monkeypatch.setattr(intake,'_last_resume',0.)
    intake.resume_pending();run_next()
    assert intake.state('fictional',sha)['state']=='ready'


def test_replaced_queued_source_is_fenced_and_next_source_still_runs(client):
    old=upload(client,'manual.pdf')['source_files'][0]['sha256']
    new=upload(client,'manual.pdf',real_pdf('new'))['source_files'][-1]['sha256']
    run_next()
    assert intake.state('fictional',old)['state']=='error'
    run_next();assert intake.state('fictional',new)['state']=='ready'


def test_revoked_requester_cannot_index_source(client,monkeypatch):
    sha=upload(client,'manual.pdf')['source_files'][0]['sha256']
    monkeypatch.setattr('otp_users.roster',lambda:{})
    run_next()
    assert intake.state('fictional',sha)['state']=='error'
    assert storage.active('fictional')=={}


def test_crash_after_queue_commit_recovers_waiting_request(client,monkeypatch):
    from collab import workspace
    original=workspace.write_json
    def interrupted(path,value,*args,**kwargs):
        if isinstance(value,dict) and value.get('state')=='queued':raise OSError('Fixture interruption after enqueue')
        return original(path,value,*args,**kwargs)
    monkeypatch.setattr(workspace,'write_json',interrupted)
    with pytest.raises(OSError,match='after enqueue'):upload(client,'manual.pdf')
    sha=store.get_project('fictional')['source_files'][0]['sha256']
    assert intake.state('fictional',sha)['state']=='waiting'
    monkeypatch.setattr(workspace,'write_json',original)
    run_next();assert intake.state('fictional',sha)['state']=='ready'


def test_non_pdf_specification_has_clear_upload_error(client):
    response=client.post('/api/projects/fictional/upload',data={'document_type':'specification'},files={'files':('spec.docx',b'word file')})
    assert response.status_code==422 and 'PDF' in response.text


def test_inventory_keeps_status_but_does_not_repeat_whole_book_progress_pages(client,monkeypatch):
    upload(client,'manual.pdf')
    original=intake.state
    def large(pid,sha):return {**original(pid,sha),'pages':list(range(1,827)),
        'coverage':{'pages':list(range(1,827))},'actor':{'private':'not inventory'}}
    monkeypatch.setattr(intake,'state',large)
    result=service.inventory('fictional')['sources'][0]['intake']
    assert result['state']=='queued' and result['pages_in_stage']==826
    assert 'pages' not in result and 'coverage' not in result and 'actor' not in result
    assert 'request_id' in result


def test_a_book_over_the_monthly_spending_limit_says_so_whole_and_can_be_retried(client,monkeypatch):
    """App + local platform e2e 2026-11-25: a 155-page book over the company's $10 limit read "Needs the Plan Indexer"
    (the company had it), then "Indexing stopped · RuntimeError: This would go over ..." cut mid-sentence."""
    import plan_indexer_client
    said=('This would go over your monthly limit of $10.00: $7.10 is already used or set aside this month, and this needs up to '
          '$4.65. Raise the limit on the Billing page to go ahead. (A Plan Indexer job is checked for its largest possible cost: '
          'every page at the drawing price.)')
    real=plan_indexer_client.index_specs
    monkeypatch.setattr(plan_indexer_client,'index_specs',lambda *a:{'state':'error','published':[],'code':'spend_limit','message':said})
    sha=upload(client,'manual.pdf')['source_files'][0]['sha256'];run_next()
    row=intake.state('fictional',sha)
    assert row['state']=='error' and row['message']==said and 'RuntimeError' not in row['message']
    monkeypatch.setattr(plan_indexer_client,'index_specs',real)    # the limit raised: Retry indexing reads it
    assert client.post('/api/projects/fictional/specifications/index',json={'source_sha256':sha}).status_code==200
    run_next();assert intake.state('fictional',sha)['state']=='ready'
