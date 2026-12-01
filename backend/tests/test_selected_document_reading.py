"""Page authority, billing and general reader integration use real multi-page PDFs."""
import base64
import hashlib
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import claude
import document_reading as reading
import general_reader
import jobs
import main
import metering
import pdfdoc
import store
import suites
from modules.estimator_guide import pipeline
from test_agent_runs import files


@pytest.fixture
def project(files, monkeypatch):
    suites.set_enabled(set())
    pid = store.create_project('Fictional selected reading')['id']
    path = store.PROJECTS_DIR / pid / 'source' / 'plans.pdf'
    with pdfdoc.open() as pdf:
        for i in range(51):
            pdf.new_page().insert_text((30, 40), f'PAGE {i+1} ELECTRICAL SCHEDULE')
        pdf.save(path)
    store.update_project(pid, source_files=[{'name': 'plans.pdf', 'kind': 'plan',
        'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'bytes': path.stat().st_size}],
        work_packages=[{'id': 'electric', 'label': 'Electrical', 'trade': 'electrical', 'suite_id': None}],
        active_work_package_id='electric', ai_settings={'parser': True})
    monkeypatch.setattr(claude, 'is_configured', lambda: True)
    metering.reset_cache()
    return pid


def test_only_picked_pages_from_51_page_set_reach_provider_and_meter(project, monkeypatch, tmp_path):
    import ai_log
    monkeypatch.setattr(ai_log, 'LOG_PATH', tmp_path / 'calls.jsonl')
    charged, sent = [], []
    monkeypatch.setattr(claude, 'get_client', lambda: object())
    def create(client, **kwargs):
        docs = [b for m in kwargs['messages'] if isinstance(m['content'], list) for b in m['content'] if b['type'] == 'document']
        requested = []
        for block in docs:
            with pdfdoc.open(stream=base64.b64decode(block['source']['data'])) as pdf:
                texts = [page.get_text() for page in pdf]
                sent.extend(texts)
                requested.extend(f'plans.pdf#{int(text.split()[1])}' for text in texts)
        assert len(requested) == 1, 'General facts are read one source page per model call'
        rows = [{'sheet_id': s, 'schedules': [], 'quantities': [], 'notes': [{'text': 'Check schedule'}], 'scope': []}
                for s in requested]
        return SimpleNamespace(content=[SimpleNamespace(type='tool_use', name=general_reader.TOOL['name'], input={'sheets': rows})], usage={'input_tokens': 3000, 'output_tokens': 100}, model=claude.extract_model())
    monkeypatch.setattr(claude, 'create_message', create)
    monkeypatch.setattr(jobs, '_check_cost_caps', lambda pid: None)
    monkeypatch.setattr(jobs, '_launch', lambda target, pid, *args: target(pid, *args))
    picked = ['plans.pdf#51', 'plans.pdf#2', 'plans.pdf#8']
    response = TestClient(main.app).post(f'/api/projects/{project}/parse', json={'sheets': picked})
    assert response.status_code == 200, response.text
    assert jobs.status(project)['state'] == 'done', jobs.status(project)
    assert '3/3 selected pages' in jobs.status(project)['message']
    assert 'All facts await human review' in jobs.status(project)['message']
    assert len(sent) == 3 and [int(text.split()[1]) for text in sent] == [2, 8, 51]
    assert charged == [], 'selected pages must not create a second sheet charge'
    assert len(pipeline.load_model(project).document_reading) == 3
    reading.charge(project, reading.capture(project, picked))
    assert not charged, 'the gateway meters every paid read; page selection does not charge'
    assert len((tmp_path / 'calls.jsonl').read_text().splitlines()) == 3


def test_empty_unknown_out_of_range_and_traversal_are_refused(project, monkeypatch):
    monkeypatch.setattr(jobs, 'start_parse', lambda *a, **k: pytest.fail('invalid read launched'))
    c = TestClient(main.app)
    for keys in [[], ['plans.pdf#52'], ['plans.pdf#0'], ['../plans.pdf'], ['missing.pdf'], ['bad\x00.pdf'], ['plans.pdf']*201]:
        r = c.post(f'/api/projects/{project}/parse', json={'sheets': keys})
        assert r.status_code == 422, r.text
    assert c.post(f'/api/projects/{project}/parse').json()['detail'] == 'Pick the pages to read'


def test_estimate_and_approval_fingerprint_bind_exact_page_identity(project, monkeypatch):
    import parse_admission
    monkeypatch.setattr(claude, 'hosted_enabled', lambda: False)
    monkeypatch.setattr(pipeline, '_extract_union_enabled', lambda: True)
    assert pipeline.estimate_parse(project, sheets=['plans.pdf#2'])['legs'] == ['sonnet']
    monkeypatch.setattr(claude, 'hosted_enabled', lambda: True)
    first = pipeline.estimate_parse(project, sheets=['plans.pdf#2', 'plans.pdf#8'])
    second = pipeline.estimate_parse(project, sheets=['plans.pdf#2', 'plans.pdf#9'])
    assert first['pages'] == 2 and first['legs'] == ['haiku']
    assert first['est_cost_usd'] == round(2 * pipeline.USD_PER_PAGE * reading.GATEWAY_EXTRACT_COST_VS_SONNET, 4)
    assert parse_admission._fingerprint(project, 'parse', '', first) != parse_admission._fingerprint(project, 'parse', '', second)
    from agent_runtime.protected_actions import inputs
    assert inputs('start_parse', {'sheets': ['plans.pdf#2', 'plans.pdf#1']})['sheets'] == ['plans.pdf', 'plans.pdf#2']


def test_source_or_package_change_invalidates_captured_job(project):
    bound = reading.capture(project, ['plans.pdf#2'])
    store.update_project(project, work_package_version=1)
    with pytest.raises(HTTPException, match='work package changed'):
        reading.validate(project, bound)


def test_four_page_batches_are_bounded_and_preserve_page_maps(project):
    bound = reading.capture(project, [f'plans.pdf#{i}' for i in range(1, 13)])
    with reading.bound(project, bound):
        source = pipeline._source_pdfs(project)
        batches = pipeline._batch_pdfs(pipeline._expand_oversized(source))
        assert len(batches) == 3
        keys = [k for batch in batches for p in batch for k in p['selected_sheets']]
        assert keys == bound['sheets']
        for batch in batches:
            assert sum(p['pages'] for p in batch) <= 4
            assert reading.prompt_tokens(pipeline._doc_blocks(batch), '', general_reader.SYSTEM, [general_reader.TOOL]) < 85000


def test_any_project_can_open_suite_without_company_enable_or_changing_trade(project):
    c = TestClient(main.app)
    assert not suites.is_available('flooring', project)
    import agent_tools
    assert 'derive_base' not in {t['name'] for t in agent_tools.schemas(project_id=project)}
    r = c.put(f'/api/projects/{project}/suites/flooring', json={'open': True})
    assert r.status_code == 200, r.text
    assert suites.is_available('flooring', project)
    assert not suites.is_on('flooring')
    assert 'derive_base' in {t['name'] for t in agent_tools.schemas(project_id=project)}
    assert reading.profile(project) == 'general'
    assert c.put(f'/api/projects/{project}/suites/flooring', json={'open': False}).status_code == 200
    assert not suites.is_available('flooring', project)


def test_general_reader_rejects_unselected_citation(project, monkeypatch):
    monkeypatch.setattr(claude, 'get_client', lambda: object())
    monkeypatch.setattr(claude, 'create_message', lambda *a, **k: SimpleNamespace(content=[SimpleNamespace(
        type='tool_use', name=general_reader.TOOL['name'], input={'sheets': [{'sheet_id': 'plans.pdf#50'}]})]))
    with reading.bound(project, reading.capture(project, ['plans.pdf#2'])):
        with pytest.raises(HTTPException, match='invalid page citation'):
            general_reader.read_batch(project, pipeline._source_pdfs(project))


def test_flooring_selected_read_never_triages_or_omits_pages(project, monkeypatch):
    from reading import model_inputs
    suites.set_enabled({'flooring'})
    store.update_project(project, work_packages=[{'id': 'floor', 'label': 'Flooring', 'trade': 'flooring', 'suite_id': 'flooring'}], active_work_package_id='floor')
    monkeypatch.setattr(pipeline, '_triage', lambda *a, **k: pytest.fail('trade filter changed selected pages'))
    calls = []
    def native_inputs(sources, pid, *, facts_only=False):
        assert facts_only and pid == project
        with pdfdoc.open(stream=base64.b64decode(sources[0]['b64'])) as pdf:
            assert len(pdf) == 51, 'verify the original source before subsetting'
        calls.append(sources[0]['selected_sheets'])
        return [{**sources[0], 'deterministic_facts': [
            {'type': 'tag', 'value': 'ELECTRICAL SOURCE CELL', 'sheet': 'plans.pdf#8'}]}], {'status': 'prepared'}
    monkeypatch.setattr(model_inputs, 'prepare_model_inputs', native_inputs)
    sent = []
    monkeypatch.setattr(pipeline, '_extract_once', lambda docs, *a, **k: sent.extend(docs) or {})
    bound = reading.capture(project, ['plans.pdf#2', 'plans.pdf#8', 'plans.pdf#51'])
    with reading.bound(project, bound):
        pipeline._extract_raw(pipeline._source_pdfs(project), project, False)
    docs = [block for block in sent if block['type'] == 'document']
    total = 0
    for doc in docs:
        with pdfdoc.open(stream=base64.b64decode(doc['source']['data'])) as pdf:
            total += len(pdf)
    assert total == 3
    assert calls == [bound['sheets']]
    assert sum('ELECTRICAL SOURCE CELL' in block.get('text', '') for block in sent) == 1


def test_dense_batches_split_before_model_and_oversized_page_fails_closed(project, monkeypatch):
    from modules.estimator_guide import pdf_ops
    original = pdf_ops.run_op
    estimates = [30000, 30000, 30000]
    def run(op, payload, **kwargs):
        return {'page_tokens': estimates} if op == 'token_estimates' else original(op, payload, **kwargs)
    bound = reading.capture(project, ['plans.pdf#2', 'plans.pdf#8', 'plans.pdf#51'])
    with reading.bound(project, bound):
        source = pipeline._source_pdfs(project)[0]
        monkeypatch.setattr(pdf_ops, 'run_op', run)
        batches = pipeline._batch_pdfs(pipeline._expand_oversized([source]))
        assert len(batches) == 3
        assert all(sum(p['page_token_estimate'] for p in batch) + reading.PROMPT_TOKEN_ALLOWANCE <= 85000 for batch in batches)
        estimates[:] = [85001, 10, 10]
        with pytest.raises(HTTPException, match='token budget'):
            pipeline._expand_oversized([source])


def test_suggestions_ignore_books_and_do_not_require_unrelated_graph(project, monkeypatch):
    import plan_index
    record = store.get_project(project)
    store.update_project(project, source_files=record['source_files'] + [
        {'name': 'manual.pdf', 'kind': 'spec', 'document_role': 'specification', 'sha256': 'book'}])
    monkeypatch.setattr(plan_index, 'plan_files', lambda *a: [{'name':'plans.pdf','sha256':'plan'}, {'name':'manual.pdf','sha256':'book'}])
    def pages(root, sha):
        assert sha != 'book', 'Specification book should use its own index'
        return [{'page':2,'sheet_no':'E-101','items':[['ELECTRICAL SCHEDULE',0,0,1,1]]}]
    monkeypatch.setattr(plan_index, 'pages_for', pages)
    out = reading.suggestions(project, 'electrical')
    assert out['readable_files'] == ['plans.pdf']
    assert out['sheets'] == ['plans.pdf#2'] and out['status'] == 'ready'


def test_unsupported_flooring_package_policy_falls_back_to_general(project):
    suites.set_enabled({'flooring'})
    store.update_project(project, work_packages=[{'id':'floor', 'label':'Flooring removal', 'trade':'flooring',
        'suite_id':'flooring', 'phase':'demolition'}], active_work_package_id='floor')
    assert reading.capture(project, ['plans.pdf#2'])['profile'] == 'general'


def test_legacy_queued_job_cannot_read_unselected_pages(project, monkeypatch):
    import background_jobs
    monkeypatch.setattr(background_jobs, 'current', lambda: {'legacy': True})
    monkeypatch.setattr(pipeline, 'run_extraction', lambda *a, **k: pytest.fail('unselected pages reached reader'))
    jobs._run(project, False)
    assert jobs.status(project)['state'] == 'error'
    assert 'predates page selection' in jobs.status(project)['message']


def test_project_can_close_a_default_active_suite(project):
    suites.set_enabled({'flooring'})
    store.update_project(project, work_packages=[{'id': 'floor', 'label': 'Flooring',
        'trade': 'flooring', 'suite_id': 'flooring'}], active_work_package_id='floor')
    assert suites.is_available('flooring', project)
    client = TestClient(main.app)
    response = client.put(f'/api/projects/{project}/suites/flooring', json={'open': False})
    assert response.status_code == 200, response.text
    assert not suites.is_available('flooring', project)
    assert reading.profile(project) == 'general'
    assert client.put(f'/api/projects/{project}/suites/flooring', json={'open': True}).status_code == 200
    assert suites.is_available('flooring', project)


def test_explicit_suggestion_scope_overrides_flooring_defaults(project, monkeypatch):
    import plan_index
    suites.set_enabled({'flooring'})
    store.update_project(project, work_packages=[{'id': 'floor', 'label': 'Flooring',
        'trade': 'flooring', 'suite_id': 'flooring'}], active_work_package_id='floor')
    monkeypatch.setattr(plan_index, 'plan_files', lambda *a: [{'name': 'plans.pdf', 'sha256': 'plan'}])
    monkeypatch.setattr(plan_index, 'pages_for', lambda *a: [
        {'page': 2, 'items': [['FLOOR FINISH', 0, 0, 1, 1]]},
        {'page': 8, 'items': [['ELECTRICAL PLAN', 0, 0, 1, 1]]}])
    assert reading.suggestions(project)['sheets'] == ['plans.pdf#2']
    assert reading.suggestions(project, 'electrical')['sheets'] == ['plans.pdf#8']


def test_scope_suggestions_use_discipline_prefixes_without_matching_body_words(project, monkeypatch):
    import plan_index
    monkeypatch.setattr(plan_index, 'plan_files', lambda *a: [{'name':'plans.pdf','sha256':'plan'}])
    monkeypatch.setattr(plan_index, 'pages_for', lambda *a: [
        {'page': 2, 'sheet_no': 'E-101', 'title': 'Level one', 'items': []},
        {'page': 8, 'sheet_no': 'S101', 'title': 'Level one', 'items': []}])
    assert reading.suggestions(project, 'electrical')['sheets'] == ['plans.pdf#2']
    assert reading.suggestions(project, 'structural')['sheets'] == ['plans.pdf#8']


def test_finishing_review_does_not_silently_run_the_general_profile(project, monkeypatch):
    store.update_project(project, opened_suites=['flooring'])
    monkeypatch.setattr(jobs, 'start_parse', lambda *a, **k: pytest.fail('wrong profile launched'))
    response = TestClient(main.app).post(f'/api/projects/{project}/final-parse', json={'sheets':['plans.pdf#2']})
    assert response.status_code == 409
    assert 'Flooring installation work package' in response.json()['detail']


def test_cited_facts_round_trip_through_collaboration_projection():
    from collab import projection
    _READONLY_MODEL_FIELDS = pytest.importorskip("collab.team.store")._READONLY_MODEL_FIELDS
    from modules.estimator_guide.model import WorksheetModel
    value = WorksheetModel(project_id='fictional', document_reading=[{
        'sheet_id':'plans.pdf#2', 'source_sha256':'a' * 64, 'source_page':2,
        'status':'read', 'notes':[{'text':'Explicit source note'}], 'reviewed':False}]).model_dump(mode='json')
    encoded = projection.encode('model', value)
    rows = [{'kind':kind, 'id':key, **row, 'deleted':False} for (kind,key),row in encoded.items()]
    assert projection.decode_document(rows, 'model') == value
    assert 'document_reading' in _READONLY_MODEL_FIELDS


@pytest.mark.parametrize('repair_succeeds', [True, False])
def test_general_reader_repairs_missing_required_array_once_without_publishing_partial_facts(project, monkeypatch, repair_succeeds):
    from agent_runtime.validation import ContractViolation
    monkeypatch.setattr(claude, 'get_client', lambda: object())
    calls = []
    def create(client, **kwargs):
        calls.append(kwargs)
        row = {'sheet_id': 'plans.pdf#2', 'schedules': [], 'notes': [{'text': 'Source note'}], 'scope': []}
        if len(calls) == 1:
            row['notes'][0]['text_detail'] = 'Unrecognized field must be repaired, not silently dropped'
        if repair_succeeds and len(calls) == 2:
            row['quantities'] = []
        return SimpleNamespace(content=[SimpleNamespace(type='tool_use', name=general_reader.TOOL['name'],
            input={'sheets': [row]})], usage={})
    monkeypatch.setattr(claude, 'create_message', create)
    before = pipeline.load_model(project)
    with reading.bound(project, reading.capture(project, ['plans.pdf#2'])):
        if repair_succeeds:
            facts = general_reader.read_batch(project, pipeline._source_pdfs(project))
            assert len(facts) == 1 and facts[0]['quantities'] == [] and facts[0]['reviewed'] is False
            assert facts[0]['notes'] == [{'text': 'Source note'}]
        else:
            # the batch's pages come back visibly unread, never empty facts, and the read goes on (QA 2026-10-27, Coffee Shop)
            facts = general_reader.read_batch(project, pipeline._source_pdfs(project))
            assert [f['status'] for f in facts] == ['not_returned'] and 'quantities' not in facts[0]
    assert len(calls) == 2
    assert 'quantities' in calls[1]['messages'][-1]['content'][0]['text']
    assert 'text_detail' in calls[1]['messages'][-1]['content'][0]['text']
    fact_schema = calls[0]['tools'][0]['input_schema']['properties']['sheets']['items']['properties']['notes']['items']
    assert fact_schema['additionalProperties'] is False
    after = pipeline.load_model(project)
    assert after == before, 'batch validation never publishes a partial model'


@pytest.mark.parametrize('malformed', [None, {'sheets': {}}, {'other': []}])
def test_general_reader_can_repair_missing_structured_page_list_once(project, monkeypatch, malformed):
    monkeypatch.setattr(claude, 'get_client', lambda: object())
    calls = []
    def create(client, **kwargs):
        calls.append(kwargs)
        raw = malformed if len(calls) == 1 else {'sheets': [{'sheet_id': 'plans.pdf#2',
            'schedules': [], 'quantities': [], 'notes': [], 'scope': []}]}
        blocks = [] if raw is None else [SimpleNamespace(type='tool_use', name=general_reader.TOOL['name'], input=raw)]
        return SimpleNamespace(content=blocks, usage={})
    monkeypatch.setattr(claude, 'create_message', create)
    with reading.bound(project, reading.capture(project, ['plans.pdf#2'])):
        result = general_reader.read_batch(project, pipeline._source_pdfs(project))
    assert len(calls) == 2 and len(result) == 1 and result[0]['source_page'] == 2
    assert result[0]['reviewed'] is False and pipeline.load_model(project) is None


def test_general_read_keeps_specification_review_partial_in_model_and_ui_metadata(project, monkeypatch):
    from specifications import extraction, storage
    from specifications.contracts import Generation
    from specifications.structure import build
    from test_specification_structure import source
    root = store.PROJECTS_DIR / project
    data = b'%PDF-fictional indexed specification fixture'
    sha = hashlib.sha256(data).hexdigest()
    (root / 'source' / 'manual.pdf').write_bytes(data)
    generation = build(source(['SECTION 26 05 19 - CONDUCTORS', 'A. Provide copper conductors.']))
    payload = generation.model_dump()
    payload.update(source_sha256=sha, source_bytes=len(data))
    for block in payload['blocks']:
        for citation in block['citations']:
            citation['source_sha256'] = sha
    record = store.get_project(project)
    store.update_project(project, source_files=record['source_files'] + [
        {'name': 'manual.pdf', 'kind': 'spec', 'document_role': 'specification', 'sha256': sha, 'bytes': len(data)}])
    storage.publish(project, Generation.model_validate(payload))
    def draft(pid, batch):
        return [{'sheet_id': 'plans.pdf#2', 'status': 'read', 'reviewed': False,
                 'schedules': [], 'notes': [], 'quantities': [], 'scope': []}]
    monkeypatch.setattr(general_reader, 'read_batch', draft)
    with reading.bound(project, reading.capture(project, ['plans.pdf#2'])), extraction.bound(project, extraction.capture(project)):
        model = general_reader.run(project)
    assert any(flag.id == 'specification-partial-review' for flag in model.flags)
    summary = store.get_project(project)['specification_reading']
    assert summary['sources'] == 1 and summary['requirements'] == 0 and not summary['scope_complete']
    assert model.scope_items == [] and model.document_reading[0]['reviewed'] is False


def test_suggestion_cap_discloses_the_unselected_tail(project, monkeypatch):
    import plan_index
    monkeypatch.setattr(reading,'MAX_PAGES',2)
    monkeypatch.setattr(plan_index,'plan_files',lambda *a:[{'name':'plans.pdf','sha256':'plan'}])
    monkeypatch.setattr(plan_index,'pages_for',lambda *a:[
        {'page':n,'sheet_no':f'E-{n}','items':[]}for n in range(1,5)])
    out=reading.suggestions(project,'electrical')
    assert len(out['sheets'])==2 and out['suggested_sheets_total']==4
    assert out['suggested_sheets_omitted']==2 and out['coverage']['complete'] is False
    assert out['coverage']['absence_claimed'] is False


def test_token_estimate_survives_a_page_past_pypdfs_token_limit(monkeypatch):
    # A dense CAD sheet makes pypdf raise LimitReachedError; that page's estimate comes from PDFium
    # instead of failing the whole read (live 2026-10-23: a fire station drawing set).
    import io
    import pypdf
    from pypdf.errors import LimitReachedError
    from modules.estimator_guide import pdf_ops
    writer = pypdf.PdfWriter()
    for _ in range(2):
        writer.add_blank_page(612, 792)
    buf = io.BytesIO()
    writer.write(buf)
    calls = []
    real = pypdf.PageObject.extract_text

    def dense_first(page, *a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise LimitReachedError("Reached maximum number of tokens per stream.")
        return real(page, *a, **k)
    monkeypatch.setattr(pypdf.PageObject, "extract_text", dense_first)
    out = pdf_ops.op_token_estimates({"b64": base64.b64encode(buf.getvalue()).decode()})
    assert out == {"page_tokens": [8192 + 512, 8192 + 512]}


def test_general_reader_takes_a_page_list_sent_as_a_json_string(project, monkeypatch):
    # QA 2026-10-27, Coffee Shop: "ContractViolation: arguments.sheets: must have type array" ended a six-page read
    monkeypatch.setattr(claude, 'get_client', lambda: object())
    calls = []
    def create(client, **kwargs):
        calls.append(kwargs)
        row = {'sheet_id': 'plans.pdf#2', 'schedules': [], 'quantities': [], 'notes': [{'text': 'Source note'}], 'scope': []}
        return SimpleNamespace(content=[SimpleNamespace(type='tool_use', name=general_reader.TOOL['name'],
            input={'sheets': json.dumps([row])})], usage={})
    monkeypatch.setattr(claude, 'create_message', create)
    with reading.bound(project, reading.capture(project, ['plans.pdf#2'])):
        facts = general_reader.read_batch(project, pipeline._source_pdfs(project))
    assert len(calls) == 1 and facts[0]['status'] == 'read' and facts[0]['notes'] == [{'text': 'Source note'}]
