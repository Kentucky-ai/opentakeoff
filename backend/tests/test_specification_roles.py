"""Explicit source classification never silently narrows physical evidence."""
from pdf_fixtures import real_pdf
from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

import background_jobs, main, project_archive, store, users
from specifications import roles, storage
from test_specification_api import project


def request(sha, **changes):
    return dict(source_sha256=sha, name='manual.pdf', role='drawing', base_version=0,
                operation_id='classify-source', **changes)


def test_explicit_role_overrides_filename_hint_and_preserves_index(project):
    folder, sha, generation = project
    client = TestClient(main.app)
    initial = client.get('/api/projects/fictional/specifications').json()['sources'][0]
    assert initial['role'] == 'specification' and initial['role_origin'] == 'filename_hint'
    before = background_jobs.source_stamp('fictional')
    physical = background_jobs.source_stamp('fictional', '_run_spec_index')
    body = request(sha)
    response = client.post('/api/projects/fictional/specifications/source-role', json=body)
    assert response.status_code == 200 and response.json()['role_version'] == 1
    assert client.post('/api/projects/fictional/specifications/source-role', json=body).json() == response.json()
    assert not storage.source_entries('fictional', specifications_only=True)
    assert storage.load('fictional', sha) == generation
    assert background_jobs.source_stamp('fictional') != before
    assert background_jobs.source_stamp('fictional', '_run_spec_index') == physical
    record = store.get_project('fictional')['source_files'][0]
    assert record['kind'] == 'spec'  # The legacy extractor migration is explicit, not a hidden kind rewrite.
    assert record['document_role_history'][0]['actor']['by'] == 'Pat Manager'
    assert len(record['document_role_history']) == 1


def test_conflicting_edits_and_reused_operation_are_refused(project):
    _, sha, _ = project; client = TestClient(main.app); body = request(sha)
    assert client.post('/api/projects/fictional/specifications/source-role', json=body).status_code == 200
    for changes in ({'role':'mixed'}, {'operation_id':'different', 'role':'mixed'}):
        response = client.post('/api/projects/fictional/specifications/source-role', json={**body, **changes})
        assert response.status_code == 409
    corrected = {**body, 'operation_id':'next', 'base_version':1, 'role':'mixed'}
    assert client.post('/api/projects/fictional/specifications/source-role', json=corrected).status_code == 200
    assert storage.source_entries('fictional', specifications_only=True)[0]['document_role'] == 'mixed'


@pytest.mark.parametrize('name', ['Sam Estimator', 'Olive Owner'])
def test_unrelated_or_read_only_user_cannot_classify(project, name):
    _, sha, _ = project; client = TestClient(main.app)
    client.cookies.set('spline_session', users.make_token(name))
    assert client.post('/api/projects/fictional/specifications/source-role', json=request(sha)).status_code == 403


@pytest.mark.parametrize('role', ['agent', 'service', 'system'])
def test_agent_or_service_cannot_declare_human_classification(project, role):
    _, sha, _ = project
    with pytest.raises(HTTPException) as error:
        roles.update('fictional', roles.RoleRequest(**request(sha)), {'name':'Pat Manager','role':role})
    assert error.value.status_code == 403


@pytest.mark.parametrize('change', ['bytes', 'superseded', 'foreign_name'])
def test_only_current_verified_source_can_be_classified(project, change):
    folder, sha, _ = project; body = request(sha)
    if change == 'bytes': (folder/'source'/'manual.pdf').write_bytes(b'changed')
    elif change == 'superseded':
        record = store.get_project('fictional'); record['source_files'][0]['superseded_by'] = 'new.pdf'
        store.update_project('fictional', source_files=record['source_files'])
    else: body['name'] = 'another.pdf'
    response = TestClient(main.app).post('/api/projects/fictional/specifications/source-role', json=body)
    assert response.status_code in (404, 409)


def test_corrupt_history_is_not_overwritten(project):
    _, sha, _ = project; record = store.get_project('fictional')
    record['source_files'][0].update(document_role_version=3, document_role_history=[])
    store.update_project('fictional', source_files=record['source_files'])
    response = TestClient(main.app).post('/api/projects/fictional/specifications/source-role', json=request(sha))
    assert response.status_code == 409 and 'history' in response.text


def test_malformed_retry_receipt_returns_a_controlled_error(project):
    _, sha, _ = project; client = TestClient(main.app)
    assert client.post('/api/projects/fictional/specifications/source-role', json=request(sha)).status_code == 200
    record = store.get_project('fictional')
    del record['source_files'][0]['document_role_history'][0]['response']
    store.update_project('fictional', source_files=record['source_files'])
    response = client.post('/api/projects/fictional/specifications/source-role', json=request(sha))
    assert response.status_code == 409 and 'history' in response.text


def test_classification_checks_named_file_even_if_another_entry_has_same_hash(project):
    folder, sha, _ = project; record = store.get_project('fictional')
    record['source_files'].append({**record['source_files'][0], 'name':'copy.pdf'})
    (folder/'source'/'copy.pdf').write_bytes(b'corrupt copy')
    store.update_project('fictional', source_files=record['source_files'])
    response = TestClient(main.app).post('/api/projects/fictional/specifications/source-role',
        json={**request(sha),'name':'copy.pdf'})
    assert response.status_code == 409 and 'revision' in response.text


def test_role_is_inherited_by_new_revision_without_reusing_human_receipts(project):
    _, sha, _ = project; client = TestClient(main.app)
    assert client.post('/api/projects/fictional/specifications/source-role', json=request(sha)).status_code == 200
    old = store.get_project('fictional')['source_files'][0]
    new = {'name':'manual-2.pdf','kind':'spec'}
    main._link_revision([old], old['name'], new)
    assert new['document_role'] == 'drawing' and new['document_role_origin'] == 'revision'
    assert 'document_role_history' not in new


def test_upload_snapshot_preserves_classification_saved_while_awaiting_bytes(project,monkeypatch):
    _, sha, _ = project; client = TestClient(main.app)
    original = main._store_plan_file
    def interleave(*args, **kwargs):
        result = client.post('/api/projects/fictional/specifications/source-role', json=request(sha))
        assert result.status_code == 200
        return original(*args, **kwargs)
    monkeypatch.setattr(main, '_store_plan_file', interleave)
    monkeypatch.setattr(main.plan_index, 'schedule', lambda *a: None)
    response = client.post('/api/projects/fictional/upload', files=[('files', ('manual.pdf', real_pdf('fictional new revision'), 'application/pdf'))])
    assert response.status_code == 200
    old, new = response.json()['source_files']
    assert old['document_role'] == new['document_role'] == 'drawing'
    assert old['document_role_version'] == 1 and len(old['document_role_history']) == 1
    assert new['document_role_origin'] == 'revision' and 'document_role_history' not in new
    assert store.get_project('fictional')['source_files'] == [old, new]


def test_archive_import_preserves_classification_without_forging_actor_history():
    row = project_archive.plan_entry('spec.pdf', 8, 'a'*64,
        {'document_role':'reference','document_role_origin':'human','document_role_version':77,
         'document_role_history':[{'actor':{'by':'Someone else'}}]})
    assert row['document_role'] == 'reference' and row['document_role_origin'] == 'archive'
    assert 'document_role_history' not in row and 'document_role_version' not in row
    assert 'document_role' not in project_archive.plan_entry('spec.pdf', 8, 'a'*64, {'document_role':'invalid'})


@pytest.mark.parametrize('field,value', [('role','HVAC'), ('base_version',True), ('name',''), ('unexpected',True)])
def test_role_contract_is_strict(project, field, value):
    _, sha, _ = project
    response = TestClient(main.app).post('/api/projects/fictional/specifications/source-role', json={**request(sha),field:value})
    assert response.status_code == 422
