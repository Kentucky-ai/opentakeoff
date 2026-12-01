"""Source-wide review cannot be inferred from a top-k search or an AI actor."""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import main, store, users
from specifications import review, storage
from specifications.contracts import Generation, digest
from test_specification_api import project


def request(sha, generation, inventory, updates, **overrides):
    return {'source_sha256': sha, 'generation_id': generation.id,
            'work_package_id': 'legacy-flooring', 'work_package_stamp': inventory['work_package_stamp'],
            'base_version': inventory['version'], 'operation_id': 'review-one',
            'updates': updates, **overrides}


def inventory(client, sha, **params):
    reply = client.get('/api/projects/fictional/specifications/review', params={
        'source_sha256': sha, 'work_package_id': 'legacy-flooring', **params})
    reply.raise_for_status()
    return reply.json()


def test_search_does_not_complete_review_and_inventory_paginates_every_clause(project):
    _, sha, g = project; client = TestClient(main.app)
    client.get('/api/projects/fictional/specifications/search', params={'source_sha256': sha, 'q': 'copper'}).raise_for_status()
    first = inventory(client, sha, limit=1)
    assert first['summary']['states']['unread'] == len(g.clauses)
    assert not first['summary']['review_complete'] and first['next_offset'] == 1
    rows = first['clauses'] + inventory(client, sha, offset=1)['clauses']
    assert [r['clause_id'] for r in rows] == [c.id for c in g.clauses]
    assert all(r['review']['state'] == 'unread' for r in rows)
    assert all(r['page_ordinals'] == [1] for r in rows)
    assert 'Provide copper' not in json.dumps(first)  # metadata inventory, original text through direct reads


def test_human_review_has_attribution_idempotent_receipts_and_no_estimate_acceptance(project):
    folder, sha, g = project; client = TestClient(main.app); before = (folder/'project.json').read_bytes()
    body = request(sha, g, inventory(client, sha), [
        {'clause_id': c.id, 'state': 'reviewed', 'disposition': 'informational'} for c in g.clauses])
    route = '/api/projects/fictional/specifications/review'
    first = client.post(route, json=body); first.raise_for_status()
    assert first.json()['summary']['all_clauses_reviewed']
    assert not first.json()['summary']['interpretation_complete']
    assert not first.json()['summary']['estimate_scope_accepted']
    assert client.post(route, json=body).json() == first.json()
    current = inventory(client, sha)
    assert current['version'] == 1
    assert all(r['review']['actor']['actor_kind'] == 'user' and r['review']['at'] for r in current['clauses'])
    assert (folder/'project.json').read_bytes() == before
    assert client.post(route, json={**body, 'updates': [{'clause_id': g.clauses[0].id, 'state': 'read'}]}).status_code == 409


def test_partial_failed_or_quality_gap_cannot_be_hidden_by_reviewing_all_clauses(project):
    _, sha, g = project; data = g.model_dump()
    data['pages'][0]['status'] = 'partial'; data['pages'][0]['quality_flags'] = ['visual_region_coverage_unverified']
    g = Generation.model_validate(data); storage.publish('fictional', g)
    client = TestClient(main.app)
    body = request(sha, g, inventory(client, sha), [
        {'clause_id': c.id, 'state': 'reviewed', 'disposition': 'applicable'} for c in g.clauses])
    reply = client.post('/api/projects/fictional/specifications/review', json=body); reply.raise_for_status()
    result = reply.json()['summary']
    assert result['all_clauses_reviewed'] and not result['review_complete']
    assert result['source_coverage']['unread_or_partial_pages_total'] == 1
    assert not result['absence_claimed']


def test_unclassified_source_is_reviewed_in_order_and_deferrals_remain_visible(project):
    _, sha, g = project; data = g.model_dump()
    data['clauses'][-1]['section_id'] = None; data['clauses'][-1]['parent_id'] = None
    g = Generation.model_validate(data); storage.publish('fictional', g)
    client = TestClient(main.app); initial = inventory(client, sha)
    assert initial['summary']['unclassified_clauses_total'] == 1
    body = request(sha, g, initial, [{'clause_id': g.clauses[-1].id, 'state': 'deferred', 'note': 'Need architect clarification'}])
    client.post('/api/projects/fictional/specifications/review', json=body).raise_for_status()
    filtered = inventory(client, sha, state='deferred')
    assert filtered['filtered_total'] == 1 and filtered['clauses'][0]['clause_id'] == g.clauses[-1].id
    assert filtered['summary']['states']['unread'] == len(g.clauses)-1
    assert not filtered['summary']['review_complete']


@pytest.mark.parametrize('update', [
    {'state': 'reviewed'}, {'state': 'deferred'}, {'state': 'conflict'},
    {'state': 'reviewed', 'disposition': 'not_applicable', 'note': ' '},
    {'state': 'read', 'disposition': 'applicable'},
])
def test_review_dispositions_and_unresolved_scope_require_explicit_decisions(project, update):
    _, sha, g = project; client = TestClient(main.app)
    body = request(sha, g, inventory(client, sha), [{'clause_id': g.clauses[0].id, **update}])
    assert client.post('/api/projects/fictional/specifications/review', json=body).status_code == 422


def test_changed_work_package_cannot_inherit_or_apply_old_review(project):
    folder, sha, g = project; client = TestClient(main.app); old = inventory(client, sha)
    body = request(sha, g, old, [{'clause_id': g.clauses[0].id, 'state': 'read'}])
    client.post('/api/projects/fictional/specifications/review', json=body).raise_for_status()
    record = json.loads((folder/'project.json').read_text())
    import project_scope
    record.update(project_scope.projection(record)); record['work_packages'][0]['exclusion'] = ['Temporary work']
    (folder/'project.json').write_text(json.dumps(record))
    current = inventory(client, sha)
    assert current['version'] == 0 and current['work_package_stamp'] != old['work_package_stamp']
    assert current['summary']['states']['unread'] == len(g.clauses)
    assert client.post('/api/projects/fictional/specifications/review', json=body).status_code == 409


def test_changed_generation_and_foreign_clause_are_refused(project):
    _, sha, g = project; client = TestClient(main.app); state = inventory(client, sha)
    body = request(sha, g, state, [{'clause_id': 'clause-'+'a'*64, 'state': 'read'}])
    assert client.post('/api/projects/fictional/specifications/review', json=body).status_code == 404
    body['updates'][0]['clause_id'] = g.clauses[0].id
    data = g.model_dump(); data['id'] = 'generation-'+digest('different-parser-output')
    storage.publish('fictional', Generation.model_validate(data))
    assert inventory(client, sha)['version'] == 0
    assert client.post('/api/projects/fictional/specifications/review', json=body).status_code == 409


def test_concurrent_review_writes_have_one_winner_and_no_lost_acknowledgement(project):
    _, sha, g = project; user = {'name': 'Pat Manager', 'role': 'manager'}
    initial = review.inventory('fictional', sha, 'legacy-flooring')
    def write(i):
        body = review.ReviewRequest(**request(sha, g, initial,
            [{'clause_id': g.clauses[i].id, 'state': 'read'}], operation_id=f'concurrent-{i}'))
        try: return review.update('fictional', body, user)['version']
        except HTTPException as error: return error.status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(write, [0, 1])) == [1, 409]
    result = review.inventory('fictional', sha, 'legacy-flooring')
    assert result['summary']['states']['read'] == 1


def test_corrupt_review_history_is_not_reset_to_unread_or_overwritten(project):
    _, sha, g = project; client = TestClient(main.app); state = inventory(client, sha)
    body = request(sha, g, state, [{'clause_id': g.clauses[0].id, 'state': 'read'}])
    client.post('/api/projects/fictional/specifications/review', json=body).raise_for_status()
    _, _, _, path = review.context('fictional', sha, 'legacy-flooring')
    payload = json.loads(path.read_text()); payload['ledger']['entries'] = {}
    payload['sha256'] = digest(payload['ledger']); path.write_text(json.dumps(payload))
    assert client.get('/api/projects/fictional/specifications/review', params={
        'source_sha256': sha, 'work_package_id': 'legacy-flooring'}).status_code == 409
    assert client.post('/api/projects/fictional/specifications/review', json=body).status_code == 409


@pytest.mark.parametrize('role', ['agent', 'service', 'system'])
def test_machine_actor_cannot_acknowledge_a_human_review(project, role):
    _, sha, g = project; initial = review.inventory('fictional', sha, 'legacy-flooring')
    body = review.ReviewRequest(**request(sha, g, initial, [{'clause_id': g.clauses[0].id, 'state': 'reviewed', 'disposition': 'applicable'}]))
    with pytest.raises(HTTPException) as error:
        review.update('fictional', body, {'name': 'Pat Manager', 'role': role})
    assert error.value.status_code == 403


def test_read_only_and_unrelated_users_cannot_modify_review(project):
    _, sha, g = project; client = TestClient(main.app); initial = inventory(client, sha)
    body = request(sha, g, initial, [{'clause_id': g.clauses[0].id, 'state': 'read'}])
    client.cookies.set('spline_session', users.make_token('Olive Owner'))
    assert inventory(client, sha)['version'] == 0
    assert client.post('/api/projects/fictional/specifications/review', json=body).status_code == 403
    client.cookies.set('spline_session', users.make_token('Sam Estimator'))
    assert client.post('/api/projects/fictional/specifications/review', json=body).status_code == 403


def test_removed_source_cannot_receive_review_against_retained_cache(project):
    folder, sha, g = project; client = TestClient(main.app); initial = inventory(client, sha)
    body = request(sha, g, initial, [{'clause_id': g.clauses[0].id, 'state': 'read'}])
    record = json.loads((folder/'project.json').read_text()); record['source_files'] = []
    (folder/'project.json').write_text(json.dumps(record))
    assert client.post('/api/projects/fictional/specifications/review', json=body).status_code == 404


@pytest.mark.parametrize('content', ['{broken-json', 'null', '["foreign-history"]'])
def test_unreadable_history_cannot_be_silently_recreated(project, content):
    _, sha, g = project; client = TestClient(main.app); initial = inventory(client, sha)
    body = request(sha, g, initial, [{'clause_id': g.clauses[0].id, 'state': 'read'}])
    client.post('/api/projects/fictional/specifications/review', json=body).raise_for_status()
    _, _, _, path = review.context('fictional', sha, 'legacy-flooring')
    path.write_text(content)
    reply = client.post('/api/projects/fictional/specifications/review', json=body)
    assert reply.status_code == 409 and path.read_text() == content
