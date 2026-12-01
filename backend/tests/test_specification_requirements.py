"""Proposals preserve exact sources; only a human can review their interpretation."""
from concurrent.futures import ThreadPoolExecutor
import json

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

import agent_tokens, main, project_scope, store, users
from specifications import requirements, storage
from specifications.contracts import Generation, digest
from test_specification_api import project

USER={'name':'Pat Manager','role':'precon_manager'}


def proposal(sha,g,**changes):
    package=project_scope.active_package(store.get_project('fictional'))
    return {**dict(work_package_id=package['id'],work_package_stamp=digest(package),
        interpretation='Provide copper conductors except where aluminum is explicitly scheduled.',category='material',
        operation_id='proposal-one',spans=[dict(source_sha256=sha,generation_id=g.id,clause_id=c.id,
            start_offset=0,end_offset=len(c.text_raw),quote=c.text_raw) for c in g.clauses]),**changes}


def accept(**changes):
    return {**dict(decision='accepted',base_revision=1,checked_original=True,
        note='Checked the original and retained the scheduled exception.',operation_id='review-one'),**changes}


def test_proposal_human_review_and_bounded_legacy_handoff_do_not_write_estimate(project):
    folder,sha,g=project;client=TestClient(main.app);url='/api/projects/fictional/specifications/requirements'
    before=(folder/'project.json').read_bytes();body=proposal(sha,g)
    response=client.post(url,json=body);response.raise_for_status();row=response.json()
    assert row['state']=='proposed' and not row['can_use'] and row['source_context_complete']
    assert client.post(url,json=body).json()==row
    assert client.post(url+'/legacy-input',json={'requirement_ids':[row['id']]}).status_code==409
    response=client.post(url+'/'+row['id']+'/review',json=accept());response.raise_for_status();reviewed=response.json()
    assert reviewed['can_use'] and reviewed['state']=='accepted' and reviewed['review']['actor']['by']=='Pat Manager'
    handoff=client.post(url+'/legacy-input',json={'requirement_ids':[row['id']]}).json()
    assert handoff['spec_lines'][0]['text']==body['interpretation'] and handoff['bindings'][0]['requirement_id']==row['id']
    assert handoff['bindings'][0]['spans'][2]['quote']==g.clauses[2].text_raw
    assert not handoff['contains_pdf'] and not handoff['estimate_scope_accepted'] and not handoff['scope_complete']
    assert len(json.dumps(handoff).encode())<24000
    assert requirements.validate_legacy_input('fictional',handoff)==handoff
    forged={**handoff,'spec_lines':[{**handoff['spec_lines'][0],'text':'Forged interpretation'}]}
    with pytest.raises(HTTPException):requirements.validate_legacy_input('fictional',forged)
    from modules.estimator_guide.pipeline import assemble
    model=assemble({'spec_lines':handoff['spec_lines']},'fictional','Fictional',[])
    assert model.spec_lines[0].source_path=='manual.pdf'
    assert model.spec_lines[0].text==body['interpretation'] and model.spec_lines[0].confidence=='low'
    assert (folder/'project.json').read_bytes()==before and not list(folder.rglob('model.json'))
    context=client.get(url+'/'+row['id']+'/context').json()
    assert context['source_text_omitted'] and 'spans' not in context and len(context['source_refs'])==3


def test_real_agent_token_can_propose_but_cannot_accept(project,monkeypatch):
    from conftest import TEST_ROSTER
    monkeypatch.setattr('otp_users.roster',lambda:dict(TEST_ROSTER))
    _,sha,g=project;token=agent_tokens.mint_turn('Pat Manager');client=TestClient(main.app);client.cookies.clear()
    headers={'X-Spline-Agent-Token':token};url='/api/projects/fictional/specifications/requirements'
    response=client.post(url,json=proposal(sha,g),headers=headers);response.raise_for_status()
    assert response.json()['actor']['actor_kind']=='agent'
    assert client.post(url+'/'+response.json()['id']+'/review',json=accept(),headers=headers).status_code==403


def test_unsupported_interpretation_remains_a_proposal_even_with_valid_citations(project):
    _,sha,g=project
    row=requirements.propose('fictional',requirements.ProposeRequest(**proposal(sha,g,interpretation='All conductors must be gold.')),USER)
    assert not row['interpretation_verified'] and not row['can_use'] and row['state']=='proposed'


def test_fabricated_source_cannot_create_proposal(project):
    _,sha,g=project;body=proposal(sha,g);body['spans'][1].update(quote='Use gold.',end_offset=9)
    with pytest.raises(HTTPException):requirements.propose('fictional',requirements.ProposeRequest(**body),USER)
    assert requirements.inventory('fictional')['total']==0


def test_duplicate_source_spans_are_a_controlled_refusal(project):
    _,sha,g=project;body=proposal(sha,g);body['spans'].append(body['spans'][0])
    response=TestClient(main.app).post('/api/projects/fictional/specifications/requirements',json=body)
    assert response.status_code==422


def test_old_accept_retry_cannot_reactivate_a_rejected_requirement(project):
    _,sha,g=project;row=requirements.propose('fictional',requirements.ProposeRequest(**proposal(sha,g)),USER)
    review=requirements.ReviewRequest(**accept());requirements.review('fictional',row['id'],review,USER)
    handoff=requirements.legacy_input('fictional',[row['id']])
    requirements.review('fictional',row['id'],requirements.ReviewRequest(**accept(decision='rejected',base_revision=2,operation_id='withdraw')),USER)
    assert requirements.review('fictional',row['id'],review,USER)['state']=='rejected'
    with pytest.raises(HTTPException):requirements.validate_legacy_input('fictional',handoff)


def test_missing_qualifier_is_visible_and_blocks_legacy_handoff_after_human_review(project):
    _,sha,g=project;body=proposal(sha,g);body['spans']=body['spans'][1:2]
    row=requirements.propose('fictional',requirements.ProposeRequest(**body),USER)
    assert not row['source_context_complete'] and row['warnings']
    reviewed=requirements.review('fictional',row['id'],requirements.ReviewRequest(**accept()),USER)
    assert reviewed['state']=='accepted' and not reviewed['can_use']
    with pytest.raises(HTTPException):requirements.legacy_input('fictional',[row['id']])


@pytest.mark.parametrize('change',['source','generation','package','removed'])
def test_source_or_scope_change_invalidates_accepted_requirement(project,change):
    folder,sha,g=project;row=requirements.propose('fictional',requirements.ProposeRequest(**proposal(sha,g)),USER)
    requirements.review('fictional',row['id'],requirements.ReviewRequest(**accept()),USER)
    if change=='source':(folder/'source'/'manual.pdf').write_bytes(b'%PDF-changed')
    elif change=='generation':storage.publish('fictional',g.model_copy(update={'id':'generation-'+digest('new')}))
    elif change=='removed':store.update_project('fictional',source_files=[])
    else:
        context=project_scope.projection(store.get_project('fictional'));context['work_packages'][0]['exclusion']=['Temporary work']
        store.update_project('fictional',**context)
    current=requirements.detail('fictional',row['id'])
    assert current['state']=='needs_review' and not current['can_use'] and current['spans']==[]
    with pytest.raises(HTTPException):requirements.legacy_input('fictional',[row['id']])
    # Stale records may still be explicitly rejected to withdraw earlier approval.
    assert requirements.review('fictional',row['id'],requirements.ReviewRequest(**accept(decision='rejected',base_revision=2,operation_id='withdraw')),USER)['recorded_state']=='rejected'


def test_conflicting_reviews_idempotency_and_concurrent_proposals(project):
    _,sha,g=project;body=requirements.ProposeRequest(**proposal(sha,g))
    with ThreadPoolExecutor(max_workers=2) as pool:rows=list(pool.map(lambda _:requirements.propose('fictional',body,USER),range(2)))
    assert rows[0]==rows[1] and requirements.inventory('fictional')['total']==1
    identifier=rows[0]['id'];review=requirements.ReviewRequest(**accept())
    first=requirements.review('fictional',identifier,review,USER)
    assert requirements.review('fictional',identifier,review,USER)==first
    for updates in ({'note':'Changed input'}, {'operation_id':'other','decision':'rejected'}):
        with pytest.raises(HTTPException):requirements.review('fictional',identifier,requirements.ReviewRequest(**accept(**updates)),USER)
    with pytest.raises(HTTPException):requirements.propose('fictional',body.model_copy(update={'interpretation':'Different claim'}),USER)


def test_readonly_and_foreign_project_access_are_enforced(project):
    _,sha,g=project;client=TestClient(main.app);url='/api/projects/fictional/specifications/requirements'
    client.cookies.set('spline_session',users.make_token('Olive Owner'))
    assert client.get(url).status_code==200
    assert client.post(url,json=proposal(sha,g)).status_code==403
    client.cookies.set('spline_session',users.make_token('Sam Estimator'))
    assert client.get(url).status_code==403
    assert client.post(url,json=proposal(sha,g)).status_code==403


@pytest.mark.parametrize('body',[accept(checked_original=False),accept(note=' '),accept(base_revision=True)])
def test_acceptance_requires_original_check_reason_and_strict_revision(project,body):
    _,sha,g=project;row=requirements.propose('fictional',requirements.ProposeRequest(**proposal(sha,g)),USER)
    response=TestClient(main.app).post('/api/projects/fictional/specifications/requirements/'+row['id']+'/review',json=body)
    assert response.status_code==422


def test_corrupt_history_is_never_reset(project):
    _,sha,g=project;row=requirements.propose('fictional',requirements.ProposeRequest(**proposal(sha,g)),USER)
    path=requirements.path('fictional',row['id']);wrapper=json.loads(path.read_text())
    wrapper['record']['state']='accepted';wrapper['sha256']=digest(wrapper['record']);path.write_text(json.dumps(wrapper))
    with pytest.raises(HTTPException) as error:requirements.detail('fictional',row['id'])
    assert error.value.status_code==409


def test_reviewed_spec_handoff_retains_table_cells_headers_and_blank_cells(project, monkeypatch):
    from specifications import extraction
    from specifications.contracts import TableCell
    _, sha, original = project
    data = original.model_dump()
    data['blocks'][1]['table_cells'] = [
        TableCell(row=0, column=0, text_raw='CONDUCTOR', column_header=True).model_dump(),
        TableCell(row=0, column=1, text_raw='EXCEPTION', column_header=True).model_dump(),
        TableCell(row=1, column=0, text_raw='Copper').model_dump(),
        TableCell(row=1, column=1, text_raw='').model_dump(),
        TableCell(row=2, column=0, text_raw='Aluminum').model_dump(),
        TableCell(row=2, column=1, text_raw='Only where scheduled').model_dump(),
    ]
    generation = Generation.model_validate(data)
    load = storage.load
    monkeypatch.setattr(storage, 'load', lambda pid, source_sha: generation if source_sha == sha else load(pid, source_sha))
    row = requirements.propose('fictional', requirements.ProposeRequest(**proposal(sha, generation)), USER)
    requirements.review('fictional', row['id'], requirements.ReviewRequest(**accept()), USER)
    with extraction.bound('fictional', extraction.capture('fictional')):
        context = extraction.model_context('fictional')
    binding = context['reviewed_requirements']['bindings'][0]
    tables = binding['source_tables']
    assert len(tables) == 1
    assert tables[0]['source_sha256'] == sha and tables[0]['generation_id'] == generation.id
    cells = tables[0]['cells']
    assert [(c['row'], c['column'], c['text_raw']) for c in cells] == [
        (0, 0, 'CONDUCTOR'), (0, 1, 'EXCEPTION'), (1, 0, 'Copper'), (1, 1, ''),
        (2, 0, 'Aluminum'), (2, 1, 'Only where scheduled')]
    assert cells[0]['column_header'] and not context['scope_complete']
