"""Actual HTTP authorization, source revision and bounded evidence boundaries."""
import hashlib
import json

from fastapi.testclient import TestClient
import pytest

import main,store,users
from specifications import storage
from specifications.contracts import Generation
from specifications.structure import build
from test_specification_structure import source


@pytest.fixture
def project(tmp_path,monkeypatch):
    monkeypatch.setenv('OTP_COLLAB_STORE','files');monkeypatch.setenv('OTP_MULTI_REPLICA','0')
    monkeypatch.setattr(store,'PROJECTS_DIR',tmp_path/'projects')
    folder=store.PROJECTS_DIR/'fictional';(folder/'source').mkdir(parents=True)
    data=b'%PDF-fictional input for API ownership tests'
    sha=hashlib.sha256(data).hexdigest()
    (folder/'source'/'manual.pdf').write_bytes(data)
    record={'id':'fictional','name':'Fictional','owner':'Pat Manager',
        'source_files':[{'name':'manual.pdf','sha256':sha,'bytes':len(data),'kind':'spec'}]}
    (folder/'project.json').write_text(json.dumps(record))
    generation=build(source(['SECTION 26 05 19 - CONDUCTORS','A. Provide copper conductors.',
                              '1. Except where aluminum is explicitly scheduled.']))
    payload=generation.model_dump();payload['source_sha256']=sha;payload['source_bytes']=len(data)
    for block in payload['blocks']:
        for cite in block['citations']:cite['source_sha256']=sha
    generation=Generation.model_validate(payload)
    storage.publish('fictional',generation)
    return folder,sha,generation


def test_authenticated_index_and_cited_search_work_without_a_paid_estimate(project):
    folder,sha,generation=project;client=TestClient(main.app)
    response=client.get('/api/projects/fictional/specifications').json()
    assert response['sources'][0]['generation_id']==generation.id
    response=client.get('/api/projects/fictional/specifications/search',params={'source_sha256':sha,'q':'copper conductors'})
    assert response.status_code==200
    data=response.json();assert data['source_sha256']==sha
    assert any('aluminum' in x['text'] for x in data['evidence'])
    assert not data['coverage']['interpretation_complete']
    assert 'raw_output' not in response.text and '/workspace/' not in response.text


def test_section_filter_is_bounded_and_keeps_source_permission_checks(project):
    _,sha,_=project;client=TestClient(main.app)
    url='/api/projects/fictional/specifications/sections'
    found=client.get(url,params={'source_sha256':sha,'q':'260519'})
    assert found.status_code==200 and found.json()['total']==1
    assert found.json()['sections'][0]['number']=='26 05 19'
    assert client.get(url,params={'source_sha256':sha,'q':'roofing'}).json()['total']==0
    assert client.get(url,params={'source_sha256':sha,'q':'x'*201}).status_code==422
    client.cookies.set('spline_session',users.make_token('Sam Estimator'))
    assert client.get(url,params={'source_sha256':sha,'q':'260519'}).status_code==403


def test_search_section_scope_is_forwarded_and_version_bound(project):
    _,sha,g=project;client=TestClient(main.app)
    args={'source_sha256':sha,'q':'copper','section_id':g.sections[0].id}
    response=client.get('/api/projects/fictional/specifications/search',params=args)
    assert response.status_code==200,response.text
    assert response.json()['search_scope']['section_id']==g.sections[0].id
    assert response.json()['evidence']
    invalid=client.get('/api/projects/fictional/specifications/search',params={**args,'section_id':'section-'+'0'*64})
    assert invalid.status_code==422


def test_unrelated_estimator_cannot_read_source_index_or_search(project):
    _,sha,_=project;client=TestClient(main.app)
    client.cookies.set('spline_session',users.make_token('Sam Estimator'))
    assert client.get('/api/projects/fictional/specifications').status_code==403
    assert client.get('/api/projects/fictional/specifications/search',params={'source_sha256':sha,'q':'copper'}).status_code==403


def test_removed_manifest_source_is_not_served_from_retained_cache(project):
    folder,sha,_=project
    record=json.loads((folder/'project.json').read_text());record['source_files']=[]
    (folder/'project.json').write_text(json.dumps(record))
    response=TestClient(main.app).get('/api/projects/fictional/specifications/search',params={'source_sha256':sha,'q':'copper'})
    assert response.status_code==404


def test_changed_bytes_cannot_be_served_as_the_manifest_revision(project):
    folder,sha,_=project;(folder/'source'/'manual.pdf').write_bytes(b'%PDF-changed source')
    response=TestClient(main.app).get('/api/projects/fictional/specifications/search',params={'source_sha256':sha,'q':'copper'})
    assert response.status_code==409


def test_missing_original_is_explicitly_unavailable_even_when_index_exists(project):
    folder,sha,_=project;(folder/'source'/'manual.pdf').unlink()
    response=TestClient(main.app).get('/api/projects/fictional/specifications/search',params={'source_sha256':sha,'q':'copper'})
    assert response.status_code==409 and 'unavailable' in response.text


def test_generation_corruption_is_refused_not_read_as_a_valid_index(project):
    folder,sha,g=project
    path=folder/'specifications'/'generations'/sha/(g.id+'.json')
    payload=json.loads(path.read_text());payload['generation']['clauses'][0]['text_raw']='tampered'
    path.write_text(json.dumps(payload))
    response=TestClient(main.app).get('/api/projects/fictional/specifications/search',params={'source_sha256':sha,'q':'copper'})
    assert response.status_code==409


def test_a_generation_verified_once_is_checked_again_when_its_file_changes(project):
    folder,sha,g=project;client=TestClient(main.app)
    url='/api/projects/fictional/specifications/search'
    assert client.get(url,params={'source_sha256':sha,'q':'copper'}).status_code==200
    assert client.get(url,params={'source_sha256':sha,'q':'copper'}).status_code==200   # the verified fast read
    path=folder/'specifications'/'generations'/sha/(g.id+'.json')
    payload=json.loads(path.read_text());payload['generation']['clauses'][0]['text_raw']='tampered'
    path.write_text(json.dumps(payload))
    assert client.get(url,params={'source_sha256':sha,'q':'copper'}).status_code==409

@pytest.mark.parametrize('artifact',['pointer','generation'])
def test_invalid_artifact_container_is_a_controlled_rebuild_error(project,artifact):
    folder,sha,g=project
    path=(folder/'specifications'/'active.json' if artifact=='pointer' else
          folder/'specifications'/'generations'/sha/(g.id+'.json'))
    path.write_text('["invalid contract container"]')
    response=TestClient(main.app).get('/api/projects/fictional/specifications/search',params={'source_sha256':sha,'q':'copper'})
    assert response.status_code==409 and 'rebuild' in response.text


def test_materialized_original_integrity_failure_is_controlled(project,monkeypatch):
    _,sha,_=project
    def corrupt(path):raise RuntimeError('checksum failure')
    monkeypatch.setattr('collab.workspace.materialize',corrupt)
    response=TestClient(main.app).get('/api/projects/fictional/specifications/search',params={'source_sha256':sha,'q':'copper'})
    assert response.status_code==409 and 'integrity' in response.text


def test_local_indexing_queues_a_durable_handler_without_paid_parse_admission(project,monkeypatch):
    _,sha,_=project;calls=[]
    monkeypatch.setattr('jobs._launch',lambda target,pid,*args:calls.append((target.__name__,pid,args)))
    monkeypatch.setattr('parse_admission.reserve',lambda *a:pytest.fail('paid admission used for local indexing'))
    response=TestClient(main.app).post('/api/projects/fictional/specifications/index',json={'source_sha256':sha})
    assert response.status_code==200 and not response.json()['paid_model_work']
    from specifications import intake
    request_id=intake.state('fictional',sha)['request_id']
    assert calls==[('_run_spec_index','fictional',(sha,request_id))]


def test_read_only_owner_can_browse_but_cannot_start_worker(project,monkeypatch):
    _,sha,_=project;client=TestClient(main.app)
    client.cookies.set('spline_session',users.make_token('Olive Owner'))
    monkeypatch.setattr('jobs._launch',lambda *a:pytest.fail('read-only worker dispatch'))
    assert client.get('/api/projects/fictional/specifications').status_code==200
    assert client.post('/api/projects/fictional/specifications/index',json={'source_sha256':sha}).status_code==403


def test_direct_reads_are_cited_bounded_and_refuse_foreign_clause_identity(project):
    _,sha,generation=project;client=TestClient(main.app)
    params={'source_sha256':sha,'clause_id':generation.clauses[1].id}
    reply=client.get('/api/projects/fictional/specifications/clause',params=params)
    assert reply.status_code==200 and reply.json()['required_context_omitted']
    params['clause_id']='clause-'+'f'*64
    assert client.get('/api/projects/fictional/specifications/clause',params=params).status_code==404
    reply=client.get('/api/projects/fictional/specifications/section',params={
        'source_sha256':sha,'section_id':generation.sections[0].id,'limit':1})
    assert reply.status_code==200 and reply.json()['next_offset']==1
    client.cookies.set('spline_session',users.make_token('Sam Estimator'))
    assert client.get('/api/projects/fictional/specifications/section',params={
        'source_sha256':sha,'section_id':generation.sections[0].id}).status_code==403


@pytest.mark.anonymous
def test_anonymous_specification_operations_are_refused(project):
    _,sha,_=project;client=TestClient(main.app)
    for endpoint in ('','/sections','/coverage','/status','/search'):
        assert client.get('/api/projects/fictional/specifications'+endpoint,params={'source_sha256':sha,'q':'copper'}).status_code==401


def test_status_exposes_reader_route_counts_and_fallback_reasons(project):
    _,sha,_=project
    from specifications import intake
    from collab import workspace
    workspace.write_json(intake._path('fictional',sha),{
        'source_sha256':sha,'state':'running','request_id':'fictional-intake',
        'native_pages':16,'ocr_pages':1,'fallback_pages':1,
        'fallback_reasons':{'memory_limit':1},'route_counts':{'native':20,'ocr':1}})
    response=TestClient(main.app).get('/api/projects/fictional/specifications/status')
    assert response.status_code==200
    body=response.json()
    assert body['native_pages']==16 and body['ocr_pages']==1
    assert body['fallback_pages']==1 and body['fallback_reasons']=={'memory_limit':1}
    assert body['sources'][0]['route_counts']=={'native':20,'ocr':1}
    assert 'actor' not in body['sources'][0]


def test_direct_table_cell_continuation_uses_authenticated_source_and_distinct_offsets(project, monkeypatch):
    from specifications.contracts import TableCell
    folder, sha, generation = project
    data = generation.model_dump()
    data['blocks'][1]['table_cells'] = [
        TableCell(row=0, column=0, text_raw='MARK', column_header=True).model_dump(),
        TableCell(row=1, column=0, text_raw='AHU-1').model_dump(),
        TableCell(row=1, column=1, text_raw='480V / 3PH').model_dump(),
        TableCell(row=1, column=2, text_raw='').model_dump()]
    generation = Generation.model_validate(data)
    load = storage.load
    monkeypatch.setattr(storage, 'load', lambda pid, source_sha: generation if source_sha == sha else load(pid, source_sha))
    client = TestClient(main.app)
    params = {'source_sha256': sha, 'clause_id': generation.clauses[1].id, 'table_cell_offset': 0}
    response = client.get('/api/projects/fictional/specifications/clause', params=params)
    assert response.status_code == 200
    reply = response.json()
    assert reply['table_cell_read'] and reply['cells'][2]['text_raw'] == '480V / 3PH'
    assert reply['cells'][3]['text_raw'] == '' and not reply['interpretation_complete']
    assert client.get('/api/projects/fictional/specifications/clause', params={**params, 'offset': 1}).status_code == 422
    client.cookies.set('spline_session', users.make_token('Sam Estimator'))
    assert client.get('/api/projects/fictional/specifications/clause', params=params).status_code == 403
