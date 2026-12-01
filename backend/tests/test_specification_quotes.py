"""Exact text provenance, Unicode offsets, current revisions and original PDF access."""
import json

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import main, store, users
from specifications import quotes, storage
from specifications.contracts import Generation, digest
from specifications.structure import build
from test_specification_structure import source
from test_specification_api import project


def test_exact_quote_identifies_original_page_and_extracted_clause_lines(project):
    _, sha, g = project; client = TestClient(main.app); text = g.clauses[1].text_raw
    reply = client.get('/api/projects/fictional/specifications/quote', params={
        'source_sha256': sha, 'generation_id': g.id, 'clause_id': g.clauses[1].id, 'quote': text})
    reply.raise_for_status(); data = reply.json(); cite = data['verified_quote']
    assert cite['quote'] == text and cite['start_offset'] == 0 and cite['end_offset'] == len(text)
    assert cite['citations'][0]['source_sha256'] == sha and cite['citations'][0]['page_ordinal'] == 1
    assert cite['line_number_basis'] == 'extracted_clause_text' and not cite['printed_pdf_lines_known']
    assert cite['highlight_precision'] == 'source_block' and not cite['source_image_verified']
    assert data['required_context_omitted'] and not data['interpretation_complete']
    assert len(reply.content) <= 12000
    pdf = client.get(cite['source_url']); pdf.raise_for_status()
    assert pdf.content == (store.PROJECTS_DIR/'fictional'/'source'/'manual.pdf').read_bytes()
    assert pdf.headers['cache-control'] == 'private, no-store'


@pytest.mark.parametrize('text', ['A. Provide aluminum conductors.', 'Provide Copper conductors.', 'Provide copper conductor'])
def test_changed_word_case_or_number_is_not_a_verified_quote(project, text):
    _, sha, g = project
    response = TestClient(main.app).get('/api/projects/fictional/specifications/quote', params={
        'source_sha256': sha, 'generation_id': g.id, 'clause_id': g.clauses[1].id, 'quote': text})
    assert response.status_code == 422


def test_budget_failure_supports_exact_retry_without_discarding_provenance(project):
    _, sha, g = project
    args = ('fictional', sha, g.id, g.clauses[1].id, g.clauses[1].text_raw)
    complete = quotes.read(*args)
    with pytest.raises(HTTPException) as error:
        quotes.read(*args, budget=1024)
    detail = error.value.detail
    assert error.value.status_code == 422
    assert detail['code'] == 'spec_quote_budget_exceeded'
    assert detail['retryable_with_larger_budget']
    assert 1024 < detail['required_budget'] <= detail['maximum_budget'] == 12000
    retried = quotes.read(*args, budget=detail['required_budget'])
    assert retried['verified_quote'] == complete['verified_quote']
    assert retried['source_coverage'] == complete['source_coverage']
    assert retried['context_clause_ids'] == complete['context_clause_ids']


def test_unicode_offsets_and_newlines_are_exact_and_ambiguous_quotes_need_a_locator():
    g = build(source(['SECTION 26 05 19 - CONDUCTORS', 'A. Café 😀\nDo not exceed 0.5 mm.\nDo not exceed 0.5 mm.']))
    clause = g.clauses[-1]; text = 'Do not exceed 0.5 mm.'
    with pytest.raises(HTTPException) as error: quotes.verify(g, clause.id, text)
    assert error.value.status_code == 422
    start = clause.text_raw.index(text)
    cite = quotes.verify(g, clause.id, text, start_offset=start)
    assert cite['start_offset'] == 10 and cite['extracted_clause_line_start'] == 2
    assert cite['extracted_clause_line_end'] == 2 and not cite['full_clause_quoted']
    with pytest.raises(HTTPException): quotes.verify(g, clause.id, text, start_offset=start+1)


def test_removed_or_reindexed_source_cannot_verify_a_stale_quote(project):
    folder, sha, g = project; client = TestClient(main.app)
    params = {'source_sha256': sha, 'generation_id': g.id, 'clause_id': g.clauses[1].id, 'quote': g.clauses[1].text_raw}
    data = g.model_dump(); data['id'] = 'generation-'+digest('reindexed')
    storage.publish('fictional', Generation.model_validate(data))
    assert client.get('/api/projects/fictional/specifications/quote', params=params).status_code == 409
    record = json.loads((folder/'project.json').read_text()); record['source_files'] = []
    (folder/'project.json').write_text(json.dumps(record))
    assert client.get('/api/projects/fictional/specifications/quote', params=params).status_code == 404
    assert client.get('/api/projects/fictional/specifications/source', params={'source_sha256': sha}).status_code == 404


def test_unrelated_actor_cannot_verify_quotes_or_open_original_source(project):
    _, sha, g = project; client = TestClient(main.app)
    client.cookies.set('spline_session', users.make_token('Sam Estimator'))
    assert client.get('/api/projects/fictional/specifications/quote', params={
        'source_sha256': sha, 'generation_id': g.id, 'clause_id': g.clauses[1].id, 'quote': g.clauses[1].text_raw}).status_code == 403
    assert client.get('/api/projects/fictional/specifications/source', params={'source_sha256': sha}).status_code == 403


def test_negation_decimal_unit_and_qualifier_changes_fail_exact_verification():
    g = build(source(['SECTION 03 30 00 - CONCRETE', 'A. Do not exceed 0.5 mm, except at expansion joints.']))
    clause = g.clauses[-1]
    for invented in ['A. Do exceed 0.5 mm, except at expansion joints.',
                     'A. Do not exceed 5 mm, except at expansion joints.',
                     'A. Do not exceed 0.5 m, except at expansion joints.',
                     'A. Do not exceed 0.5 mm at expansion joints.']:
        with pytest.raises(HTTPException): quotes.verify(g, clause.id, invented)
    assert quotes.verify(g, clause.id, clause.text_raw)['full_clause_quoted']


def test_the_agent_tool_never_fails_a_quote_on_a_budget_it_picked(monkeypatch):
    import agent_tools
    sent = {}
    def loopback(name, method, path, base_url, token, *, params=None, **kw):
        sent.update(params or {})
        raise agent_tools.ToolError("stop: the request is what is under test")
    monkeypatch.setattr(agent_tools, "_loopback", loopback)
    with pytest.raises(agent_tools.ToolError):
        agent_tools.run_tool("fictional", "quote_spec_clause", {"source_sha256": "a" * 64,
                             "generation_id": "generation-" + "b" * 64, "clause_id": "clause-" + "c" * 64,
                             "quote": "Provide copper.", "budget": 1024}, "http://x.invalid", "t")
    assert sent.get("quote") == "Provide copper." and "budget" not in sent


def test_a_quote_carries_its_governing_context_clauses_when_they_fit(project):
    _, sha, g = project
    data = quotes.read('fictional', sha, g.id, g.clauses[1].id, g.clauses[1].text_raw)
    assert data['required_context_omitted']                     # the quote alone still leaves context out
    shown = {c['clause_id']: c['text'] for c in data.get('context_clauses') or []}
    assert shown and set(shown) <= set(data['context_clause_ids'])
    assert all(shown[i] == next(c.text_raw for c in g.clauses if c.id == i) for i in shown)   # verbatim
