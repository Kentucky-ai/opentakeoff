"""Reviewed assistance uses existing pricing/import validators and never accepts work for a person."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import company_library as lib
import config
import costbook
import estimating_workspace as ew
import main
import store
import users
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel, ScopeItem, Measure, EstimateLine


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'PROJECTS_DIR', tmp_path / 'projects')
    monkeypatch.setenv('SPLINE_PRICING_FILE', '/nonexistent')
    folder = store.PROJECTS_DIR / 'p1'
    folder.mkdir(parents=True)
    (folder / 'project.json').write_text(json.dumps({'id': 'p1', 'name': 'Fictional estimating review'}))
    model = WorksheetModel(project_id='p1', project_name='Fictional estimating review')
    model.scope_items = [ScopeItem(id='s1', finish_tag='P-1', trade='paint', measure=Measure(area_sf=100))]
    model.estimate_lines = [EstimateLine(id='el1', item='Fictional coating', role='finish', unit='sf', qty=100, scope_item_ref='s1')]
    model.exclusions = ['All surface preparation excluded']
    pipeline.save_model('p1', model)
    return TestClient(main.app)


def context(client):
    response = client.get('/api/projects/p1/estimate-review/context')
    assert response.status_code == 200, response.text
    return response.json()


def draft(client):
    return {'revision': context(client)['revision'], 'coverage': 'Checked the saved coating scope and proposal exclusion only; original drawings not checked.',
            'findings': [{'title': 'Preparation excluded', 'explanation': 'Verify the source requirements before excluding preparation.',
                          'recommendation': 'Review specifications and carry the agreed preparation scope.', 'severity': 'high',
                          'evidence': [{'kind': 'exclusion', 'id': '0', 'quote': 'All surface preparation excluded'}]}]}


def test_evidence_review_is_idempotent_and_does_not_change_accepted_values(client):
    before = pipeline.load_model('p1').model_dump(mode='json')
    payload = draft(client)
    response = client.post('/api/projects/p1/estimate-review/proposals', json=payload)
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved['accepted_values_changed'] is False
    evidence = saved['review']['findings'][0]['evidence'][0]
    assert evidence['record_sha256'] and '#bid' in evidence['href']
    assert pipeline.load_model('p1').model_dump(mode='json') == before
    assert client.post('/api/projects/p1/estimate-review/proposals', json=payload).json()['review']['id'] == saved['review']['id']
    assert len(ew.read_json(ew.review_path('p1'), [])) == 1


@pytest.mark.parametrize('kind,identifier,quote', [('exclusion','0','invented clause'), ('scope_item','missing','P-1'), ('exclusion','0','   '), ('bad','0','anything')])
def test_fabricated_empty_or_missing_evidence_refuses_the_entire_review(client, kind, identifier, quote):
    payload = draft(client)
    payload['findings'][0]['evidence'] = [{'kind': kind, 'id': identifier, 'quote': quote}]
    response = client.post('/api/projects/p1/estimate-review/proposals', json=payload)
    assert response.status_code == 422, response.text
    assert not ew.review_path('p1').exists()


def test_model_and_original_file_changes_make_reviews_stale(client):
    folder = store.PROJECTS_DIR / 'p1' / 'source'
    folder.mkdir()
    source = folder / 'unchanged-name.pdf'
    source.write_bytes(b'original fixture bytes')
    store.update_project('p1', source_files=[{'name': source.name, 'sha256': 'declared'}])
    payload = draft(client)
    saved = client.post('/api/projects/p1/estimate-review/proposals', json=payload).json()['review']
    source.write_bytes(b'replaced fixture bytes')
    assert client.post('/api/projects/p1/estimate-review/proposals', json=payload).status_code == 409
    workflow = client.get('/api/projects/p1/estimating-workflow').json()
    assert workflow['reviews'][0]['stale'] is True
    finding = saved['findings'][0]
    url = f"/api/projects/p1/estimate-review/{saved['id']}/findings/{finding['id']}"
    assert client.post(url, json={'version': 1, 'status': 'resolved', 'note': 'Checked'}).status_code == 409
    payload = draft(client)
    model = pipeline.load_model('p1'); model.exclusions = ['Changed exclusion']; pipeline.save_model('p1', model)
    assert client.post('/api/projects/p1/estimate-review/proposals', json=payload).status_code == 409


def test_human_review_notes_use_versions_and_never_clear_readiness(client):
    saved = client.post('/api/projects/p1/estimate-review/proposals', json=draft(client)).json()['review']
    finding = saved['findings'][0]
    before = context(client)['readiness']
    url = f"/api/projects/p1/estimate-review/{saved['id']}/findings/{finding['id']}"
    response = client.post(url, json={'version': 1, 'status': 'dismissed', 'note': 'Customer confirmed preparation by others.'})
    assert response.status_code == 200, response.text
    assert response.json()['version'] == 2 and response.json()['findings'][0]['status'] == 'dismissed'
    assert client.post(url, json={'version': 1, 'status': 'resolved', 'note': 'Stale editor'}).status_code == 409
    assert client.post(url, json={'version': 2, 'status': 'resolved', 'note': '   '}).status_code == 422
    assert context(client)['readiness'] == before


def test_confirmed_review_expires_on_estimate_change(client):
    body = {'revision': context(client)['revision'], 'checked_sources': True, 'note': 'Reviewed coating allowance; preparation carried as an explicit qualification.'}
    assert client.post('/api/projects/p1/estimate-review/confirm', json={**body, 'checked_sources': False}).status_code == 422
    assert client.post('/api/projects/p1/estimate-review/confirm', json=body).status_code == 200
    current = client.get('/api/projects/p1/estimating-workflow').json()
    assert current['review_confirmation'] and next(s for s in current['steps'] if s['id'] == 'review')['done']
    model = pipeline.load_model('p1'); model.overhead_pct = 5; pipeline.save_model('p1', model)
    assert client.get('/api/projects/p1/estimating-workflow').json()['review_confirmation'] is None
    assert client.post('/api/projects/p1/estimate-review/confirm', json=body).status_code == 409


def assistance(client, purpose='assembly', preview_id=None):
    body = {'request_id': 'a' * 32, 'purpose': purpose, 'instructions': 'Use my stated inputs; leave unknowns unresolved.'}
    if preview_id: body['preview_id'] = preview_id
    response = client.post('/api/library/assistance', json=body)
    assert response.status_code == 200, response.text
    return response.json()


def assembly():
    return {'name': 'Fictional coating assembly', 'trade': 'paint', 'measure_kind': 'area',
            'components': [{'item': 'Fictional coating', 'role': 'finish', 'unit': 'sf', 'basis': 'area_sf'}]}


def test_assembly_is_validated_but_only_created_by_explicit_human_apply(client):
    request = assistance(client)
    before = lib.list_templates('assembly')
    suggestion = {'assembly': assembly(), 'explanation': 'No prices bound; supply a real cost item before pricing.', 'questions': ['Which company coating cost should be used?']}
    response = client.post(f"/api/library/assistance/{request['id']}/suggestion", json=suggestion)
    assert response.status_code == 200, response.text
    assert lib.list_templates('assembly') == before
    body = {'assembly': response.json()['suggestion']['assembly']}
    url = f"/api/library/assistance/{request['id']}/apply"
    created = client.post(url, json=body)
    assert created.status_code == 200, created.text
    assert created.json()['id'] == request['id']
    assert client.post(url, json=body).json()['id'] == created.json()['id']
    assert len(lib.list_templates('assembly')) == len(before) + 1
    assert client.post(url, json={'assembly': {**body['assembly'], 'name': 'Changed after apply'}}).status_code == 409
    lib.delete_template('assembly', request['id'])
    assert client.post(url, json=body).status_code == 409


@pytest.mark.parametrize('component', [{'cost_item_ref': 'nonexistent'}, {'qty_formula': "__import__('os')", 'basis': 'formula'}, {'coverage': 0}])
def test_invalid_assembly_drafts_use_existing_validator(client, component):
    request = assistance(client)
    value = assembly(); value['components'][0].update(component)
    assert client.post(f"/api/library/assistance/{request['id']}/suggestion", json={'assembly': value, 'explanation': 'Invalid fixture'}).status_code == 422
    assert len(lib.list_templates('assembly')) == 1


def test_import_mapping_preserves_review_preview_and_commit_gate(client):
    preview = costbook.preview('items', b'Name,Unit,Price,Cost\nFictional coating,sf,2,20\n', 'fictional.csv', by='Pat Manager')
    request = assistance(client, 'import_mapping', preview['preview_id'])
    url = f"/api/library/assistance/{request['id']}/suggestion"
    assert client.post(url, json={'mapping': {'unit_cost': 'Invented'}, 'explanation': 'Bad mapping'}).status_code == 422
    response = client.post(url, json={'mapping': {'name': 'Name', 'unit': 'Unit', 'unit_cost': 'Price'}, 'explanation': 'Price is the requested source; Cost remains unimported.'})
    assert response.status_code == 200, response.text
    assert not costbook.load()['items']
    assert costbook.revision() == request['costbook_revision']
    costbook.put('items', 'other', {'name': 'Different item', 'unit_cost': 1})
    assert client.get(f"/api/library/assistance/{request['id']}").status_code == 409


def test_library_help_is_private_and_admin_only(client, monkeypatch):
    request = assistance(client)
    url = f"/api/library/assistance/{request['id']}"
    client.cookies.set('spline_session', users.make_token('Sam Estimator'))
    assert client.get(url).status_code == 403
    assert client.get('/api/library/assistance').status_code == 403
    assert client.post('/api/library/assistance', json={'request_id': 'b'*32, 'purpose': 'assembly', 'instructions': 'help'}).status_code == 403
    config.ROSTER['Other Admin'] = 'precon_manager'
    client.cookies.set('spline_session', users.make_token('Other Admin'))
    assert client.get(url).status_code == 404
    assert client.get('/api/library/assistance').json()['requests'] == []
    client.cookies.clear()
    assert client.get(url).status_code == 401


def test_owner_cannot_propose_or_confirm_reviews(client):
    payload = draft(client)
    client.cookies.set('spline_session', users.make_token('Olive Owner'))
    assert client.post('/api/projects/p1/estimate-review/proposals', json=payload).status_code == 403
    assert client.post('/api/projects/p1/estimate-review/confirm', json={'revision': payload['revision'], 'checked_sources': True, 'note': 'Review'}).status_code == 403


def test_mcp_and_chat_share_identical_request_contracts():
    from estimating_workspace_tools import TOOLS
    stored = json.loads((Path(__file__).parents[1] / 'agent_runtime/estimating_workspace_contracts.json').read_text())['tools']
    # JSON turns route/body tuples into lists; both runtimes must keep exact schemas.
    assert stored == json.loads(json.dumps([{k: v for k, v in t.items() if k != 'effects'} for t in TOOLS]))


# The model's choices are scripted; SDK streaming, turn tokens and HTTP routes are real.


def test_saved_drafts_can_resume_and_stale_requests_are_identified(client):
    row = assistance(client)
    listed = client.get('/api/library/assistance').json()['requests']
    assert len(listed) == 1 and listed[0]['id'] == row['id'] and listed[0]['state'] == 'waiting'
    costbook.put('items', 'changed', {'name': 'Changed rate', 'unit_cost': 1})
    assert client.get('/api/library/assistance').json()['requests'][0]['state'] == 'stale'
    assert client.get('/api/library/assistance?purpose=unknown').status_code == 422


def test_review_reads_actual_rendered_custom_terms_and_invalidates_on_template_edits(client):
    tpl = lib.save_template('proposal', {'name': 'Fictional custom proposal', 'body': '<p>All branch wiring is excluded.</p><p>{{exclusions}}</p>'})
    store.update_project('p1', library={'proposal': tpl['id']})
    ctx = context(client)
    assert ctx['counts']['proposal_sections'] > 0
    section = client.get('/api/projects/p1/estimate-review/evidence?kind=proposal_section&id=0').json()
    assert 'All branch wiring is excluded.' in section['record']['text']
    body = draft(client)
    body['findings'][0]['evidence'] = [{'kind': 'proposal_section', 'id': '0', 'quote': 'All branch wiring is excluded.'}]
    response = client.post('/api/projects/p1/estimate-review/proposals?for_agent=true', json=body)
    assert response.status_code == 200, response.text
    assert response.json()['review']['exact_evidence_validated'] is True
    saved = ew.read_json(ew.review_path('p1'), [])[-1]
    assert saved['findings'][0]['evidence'][0]['source_links'][0].endswith('/proposal?format=html')
    lib.save_template('proposal', {**tpl, 'body': '<p>Branch wiring is included.</p>'}, item_id=tpl['id'])
    assert context(client)['revision'] != ctx['revision']
    assert client.get('/api/projects/p1/estimating-workflow').json()['reviews'][0]['stale'] is True


def test_effective_review_records_have_lossless_index_recovery(client):
    response = client.get('/api/projects/p1/estimate-review/evidence?kind=scope_item&id=@index:0')
    assert response.status_code == 200, response.text
    assert response.json()['id'] == 's1' and response.json()['record']['finish_tag'] == 'P-1'
    assert context(client)['record_index']['scope_item'] == [{'id': 's1', 'index': 0}]
    assert client.get('/api/projects/p1/estimate-review/evidence?kind=scope_item&id=@index:3').status_code == 422


def test_private_agent_receipts_keep_large_drafts_out_of_the_context(client):
    row = assistance(client)
    template = assembly(); template['components'] *= 30
    response = client.post(f"/api/library/assistance/{row['id']}/suggestion?for_agent=true", json={'assembly': template, 'explanation': 'Large fixture draft remains reviewable in the editor.'})
    assert response.status_code == 200 and response.json()['draft_ready'] is True
    packet = client.get(f"/api/library/assistance/{row['id']}?for_agent=true").json()
    assert packet['suggestion_saved'] is True and 'suggestion' not in packet
    assert len(client.get(f"/api/library/assistance/{row['id']}").json()['suggestion']['assembly']['components']) == 30


def test_drawing_notes_are_verified_against_original_native_text(client):
    import pdf_fixtures as pdf
    source = store.PROJECTS_DIR / 'p1/source'; source.mkdir()
    doc = pdf.open(); page = doc.new_page(width=600, height=400)
    page.insert_text((40, 60), 'Provide two coats of coating.')
    doc.save(source / 'drawing.pdf'); doc.close()
    store.update_project('p1', source_files=[{'name': 'drawing.pdf', 'document_role': 'drawing'}])
    params = {'kind': 'drawing_text', 'id': 'drawing.pdf#1', 'quote': 'Provide two coats'}
    response = client.get('/api/projects/p1/estimate-review/evidence', params=params)
    assert response.status_code == 200, response.text
    assert response.json()['record']['lines'][0]['text'] == 'Provide two coats of coating.'
    payload = draft(client)
    payload['findings'][0]['evidence'] = [dict(params)]
    saved = client.post('/api/projects/p1/estimate-review/proposals', json=payload)
    assert saved.status_code == 200, saved.text
    assert '/canvas?sheet=' in saved.json()['review']['findings'][0]['evidence'][0]['href']
    store.update_project('p1', source_files=[{'name': 'drawing.pdf', 'document_role': 'specification'}])
    assert client.get('/api/projects/p1/estimate-review/evidence', params=params).status_code == 422
    store.update_project('p1', source_files=[{'name': 'drawing.pdf', 'document_role': 'drawing'}])
    params['quote'] = 'Provide twenty coats'
    assert client.get('/api/projects/p1/estimate-review/evidence', params=params).status_code == 422
    params['id'] = '../drawing.pdf#1'
    assert client.get('/api/projects/p1/estimate-review/evidence', params=params).status_code == 422


def test_spec_finding_cites_original_passage_not_unverified_interpretation(client, monkeypatch):
    from specifications import requirements
    monkeypatch.setattr(requirements, 'detail', lambda *args: {
        'state': 'proposed', 'source_context_complete': True,
        'interpretation': 'Invented five-coat requirement',
        'spans': [{'quote': 'Provide two coats of coating.', 'source_url': '/api/projects/p1/specifications/source?source_sha256=fixture#page=1'}]})
    body = draft(client)
    body['findings'][0]['evidence'] = [{'kind': 'spec_requirement', 'id': 'fixture', 'quote': 'Invented five-coat requirement'}]
    assert client.post('/api/projects/p1/estimate-review/proposals', json=body).status_code == 422
    body['findings'][0]['evidence'][0]['quote'] = 'Provide two coats'
    assert client.post('/api/projects/p1/estimate-review/proposals', json=body).status_code == 200


def test_the_takeoff_step_is_done_when_every_scope_item_is_measured(client):
    """Live 2026-10-20, Clinic: every floor accepted, yet the strip said "Takeoff - Next" because a supporting adhesive
    line had no quantity. That line is the estimate's to finish; pricing still waits for it."""
    model = pipeline.load_model('p1')
    model.estimate_lines.append(EstimateLine(id='el2', item='Adhesive', role='adhesive', unit='gal', qty=None,
                                             needs_qty=True, scope_item_ref='s1'))
    pipeline.save_model('p1', model)
    steps = {s['id']: s for s in client.get('/api/projects/p1/estimating-workflow').json()['steps']}
    assert steps['quantities']['done'] is True and steps['pricing']['done'] is False
    model.scope_items[0].measure = Measure()
    pipeline.save_model('p1', model)
    steps = {s['id']: s for s in client.get('/api/projects/p1/estimating-workflow').json()['steps']}
    assert steps['quantities']['done'] is False
