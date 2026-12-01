"""Record continuation must recover omitted facts without mixing revisions."""
import copy
from types import SimpleNamespace
import pytest
import agent_tools
from agent_runtime.project_records import page


class Model:
    rev = 7
    def __init__(self, rows): self.rows = rows
    def model_dump(self, **kwargs): return {'estimate_lines': self.rows}


def test_all_estimate_records_recovered_without_slicing_a_record():
    rows = [{'id':str(i), 'qty':i, 'unit':'LF', 'assembly':{'materials':[{'item':'fictional','coverage':2}]}} for i in range(37)]
    model=Model(rows); original=copy.deepcopy(rows); seen=[]; offset=0
    while True:
        reply=page(model,'p1','estimate_lines',offset=offset,limit=7,expected_rev=7 if offset else None)
        seen.extend(reply['records'])
        if not reply['has_more']: break
        offset=reply['next_offset']
    assert seen==original and rows==original
    assert reply['coverage']['complete'] is False  # final page is not the entire section
    with pytest.raises(RuntimeError,match='revision changed'):
        page(model,'p1','estimate_lines',offset=7,expected_rev=6)
    with pytest.raises(ValueError,match='expected_rev'):
        page(model,'p1','estimate_lines',offset=7)


def test_oversize_record_is_explicitly_blocked_never_skipped():
    reply=page(Model([{'id':'large','detail':'z'*10000},{'id':'next'}]),'p1','estimate_lines')
    assert reply['records']==[] and reply['blocked_record_offset']==0
    assert reply['has_more'] is True and reply['next_offset']==0
    assert 'No record was skipped' in reply['reason']


def test_large_record_round_trip_keeps_unicode_nulls_units_and_trailing_requirements():
    import hashlib
    import json
    rows = [{'id': 'large', 'detail': '🌧 é "Quoted"\\line\n' * 650 + 'END: contractor review required.',
             'qty': None, 'unit': 'LF', 'nested': {'empty': [], 'literal': False}}, {'id': 'next', 'qty': 0}, {'id': 'last'}]
    original = copy.deepcopy(rows)
    model = Model(rows)
    first = page(model, 'p1', 'estimate_lines', limit=1)
    args = first['next_tool']['arguments']; parts = []; sha = None; end = 0
    while 'record_text_offset' in args:
        result = page(model, 'p1', **args)
        fragment = result['record_text']
        assert fragment['offset'] == end and fragment['end_offset'] > end
        assert fragment['offset_unit'] == 'unicode_code_points' and not result['coverage']['complete']
        assert len(json.dumps(result)) <= 8000
        parts.append(fragment['text']); end = fragment['end_offset']; sha = fragment['sha256']
        args = result['next_tool']['arguments']
    raw = ''.join(parts)
    assert json.loads(raw) == rows[0] and hashlib.sha256(raw.encode()).hexdigest() == sha
    assert end == len(raw) and args['offset'] == 1 and args['limit'] == 1
    assert page(model, 'p1', **args)['records'] == [rows[1]]
    assert rows == original


def test_fragment_refuses_changed_contents_even_with_unchanged_project_revision():
    model = Model([{'id': 'large', 'detail': 'x' * 10000}])
    args = page(model, 'p1', 'estimate_lines')['next_tool']['arguments']
    fragment = page(model, 'p1', **args)
    continuation = fragment['next_tool']['arguments']
    model.rows[0]['detail'] += 'changed'
    with pytest.raises(RuntimeError, match='record changed'):
        page(model, 'p1', **continuation)
    model.rev = 8
    with pytest.raises(RuntimeError, match='revision changed'):
        page(model, 'p1', **continuation)


def test_middle_oversized_record_cannot_skip_the_following_record():
    import json
    rows = [{'id': 'first'}, {'id': 'middle', 'detail': 'x' * 10000}, {'id': 'last'}]
    model = Model(rows)
    first = page(model, 'p1', 'estimate_lines')
    assert first['records'] == rows[:1] and first['next_offset'] == 1
    blocked = page(model, 'p1', 'estimate_lines', offset=1, expected_rev=7)
    args = blocked['next_tool']['arguments']; parts = []
    while 'record_text_offset' in args:
        result = page(model, 'p1', **args)
        parts.append(result['record_text']['text'])
        args = result['next_tool']['arguments']
    assert json.loads(''.join(parts)) == rows[1]
    final = page(model, 'p1', **args)
    assert final['records'] == rows[2:] and not final['has_more']


@pytest.mark.parametrize('kwargs', [
    {'record_text_offset': 0},
    {'record_text_offset': 1, 'expected_rev': 7},
    {'record_text_offset': -1, 'expected_rev': 7},
    {'record_text_offset': 0, 'expected_rev': 7, 'record_text_chars': 2001},
    {'expected_rev': 7, 'expected_record_sha256': 'a' * 64},
    {'record_text_offset': 0, 'expected_rev': 7, 'expected_record_sha256': 'invalid'},
    {'record_text_offset': 99999, 'expected_rev': 7, 'expected_record_sha256': 'a' * 64},
])
def test_invalid_fragment_requests_fail_closed(kwargs):
    with pytest.raises((ValueError, RuntimeError)):
        page(Model([{'id': 'one'}]), 'p1', 'estimate_lines', **kwargs)


def test_estimate_summary_discloses_missing_tail_and_preserves_hold_counts():
    lines=[{'id':str(i),'finish_tag':'A','scope_item_ref':'scope-a','qty':i,'needs_qty':i==26} for i in range(27)]
    reply=agent_tools._view_estimate_lines({'estimate_lines':lines,'rev':7},{})
    assert len(reply['by_finish']['A'])==25 and reply['by_finish_counts']=={'A':27}
    assert reply['by_scope_counts']=={'scope-a':27} and reply['line_lists_truncated'] is True
    assert reply['needs_qty']==1 and reply['rev']==7
    assert reply['next_tool']['arguments']['section']=='estimate_lines'


@pytest.mark.parametrize('section', ['__dict__','settings','unknown'])
def test_unknown_record_lists_fail_closed(section):
    with pytest.raises(ValueError):page(Model([]),'p1',section)


def test_record_route_preserves_saved_values_and_refuses_mixed_revision(monkeypatch):
    import main
    from fastapi.testclient import TestClient
    from modules.estimator_guide import pipeline
    monkeypatch.setattr(pipeline,'load_model',lambda pid:Model([{'id':str(i),'qty':i}for i in range(8)]))
    main.app.dependency_overrides[main.require_auth]=lambda:None
    try:
        client=TestClient(main.app)
        reply=client.get('/api/projects/p1/model-records',params={'section':'estimate_lines','limit':3})
        assert reply.status_code==200 and reply.json()['next_offset']==3
        reply=client.get('/api/projects/p1/model-records',params={'section':'estimate_lines','offset':3,'expected_rev':7})
        assert reply.status_code==200 and reply.json()['records'][0]=={'id':'3','qty':3}
        reply=client.get('/api/projects/p1/model-records',params={'section':'estimate_lines','offset':3,'expected_rev':6})
        assert reply.status_code==409
    finally:
        main.app.dependency_overrides.pop(main.require_auth,None)


