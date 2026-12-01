"""Candidate-ID clipping preserves independently known path quantities and order."""
import copy
import json

import pytest

import main
from agent_runtime import candidates
from agent_runtime.contracts import validate_domain
from agent_runtime.validation import ContractViolation
from test_agent_candidates import environment
from test_agent_shapes import HDR, ws
from test_geometry_diagnostics import _cands, rect
from test_linear_diagnostics import lines

ROOT = '/api/projects/p1/canvas/agent-candidates'


def test_repair_result_requires_a_measured_receipt():
    with pytest.raises(ContractViolation, match='exactly one'):
        validate_domain('combine_candidates', {'candidate_count':0})


def repair(client, ids, op='intersection', **kwargs):
    response = client.post(ROOT+'/combine',headers=HDR,json={'candidate_ids':ids,'op':op,**kwargs})
    response.raise_for_status()
    validate_domain('combine_candidates',response.json())
    return response.json()


def geometries(result):
    ann = main._read_annotations('p1')
    return [ann[candidates.KEY][cid]['geometry'] for cid in result['linear_repair']['result_candidate_ids']]


def test_clip_and_exclude_keep_order_and_explicit_path_scope(environment):
    client,_ = environment
    run = lines(environment, [[.8,.2],[.1,.2]])[0]
    area,scope = _cands((*environment,{}),rect(.3,.1,.6,.3),rect(.2,.1,.7,.3))
    before = copy.deepcopy(main._read_annotations('p1'))
    result = repair(client,[run,area],scope_candidate_id=scope)
    receipt = result['linear_repair']
    assert receipt['before_length_ft'] == 14 and receipt['after_length_ft'] == 6
    assert receipt['removed_length_ft'] == 8 and receipt['delta_length_ft'] == -8
    assert receipt['scope_after']['within_scope_length_ft'] == 6
    assert receipt['scope_after']['outside_scope_length_ft'] == 0
    assert receipt['removed']['segment_count'] == 2
    assert geometries(result) == [[[.6,.2],[.3,.2]]]
    for cid in receipt['result_candidate_ids']:
        response = client.get(ROOT+'/'+cid,headers=HDR)
        response.raise_for_status(); validate_domain('get_candidate',response.json())
        assert response.json()['candidate']['linear_repair'] == receipt
    page = client.get('/api/projects/p1/canvas/agent-candidate-analyses/'+result['analysis_id'],headers=HDR)
    page.raise_for_status(); validate_domain('list_candidates',page.json())
    excluded = repair(client,[run,area],op='difference')
    assert geometries(excluded) == [[[.8,.2],[.6,.2]],[[.3,.2],[.1,.2]]]
    assert excluded['linear_repair']['after_length_ft'] == 8
    after = main._read_annotations('p1')
    assert after['shapes'] == before['shapes'] == []
    assert after[candidates.KEY][run] == before[candidates.KEY][run]
    assert 'points_norm' not in json.dumps(result) and 'geometry' not in json.dumps(receipt)


def test_retracing_and_bends_survive_and_scope_uses_path_length(environment):
    client,_ = environment
    run = lines(environment, [[.1,.2],[.5,.2],[.2,.2]])[0]
    area,scope = _cands((*environment,{}),rect(.2,.1,.4,.3),rect(.1,.1,.6,.3))
    result = repair(client,[run,area],scope_candidate_id=scope)
    assert geometries(result) == [[[.2,.2],[.4,.2]],[[.4,.2],[.2,.2]]]
    assert result['linear_repair']['before_length_ft'] == 14
    assert result['linear_repair']['after_length_ft'] == 8
    assert result['linear_repair']['removed_length_ft'] == 6
    assert result['linear_repair']['scope_after']['within_scope_length_ft'] == 8
    # A retained turn, including backtracking, remains one path with its bend.
    all_area = _cands((*environment,{}),rect(.05,.05,.6,.4))[0]
    result = repair(client,[run,all_area],scope_candidate_id=scope)
    assert geometries(result) == [[[.1,.2],[.5,.2],[.2,.2]]]
    assert result['linear_repair']['after_length_ft'] == 14
    assert result['linear_repair']['scope_after']['within_scope_length_ft'] == 14
    assert result['linear_repair']['removed'] is None


def test_holes_boundaries_contacts_and_short_positive_runs(environment):
    client,_ = environment
    outer,hole = _cands((*environment,{}),rect(.1,.1,.6,.4),rect(.3,.15,.4,.3))
    area = client.post(ROOT+'/combine',headers=HDR,json={'op':'difference','candidate_ids':[outer,hole]}).json()['repair']['result_candidate_ids'][0]
    cross,boundary,touch,tiny = lines(environment, [[.05,.2],[.65,.2]],[[.1,.1],[.6,.1]],[[.05,.05],[.1,.1]],[[.59999,.2],[.65,.2]])
    result = repair(client,[cross,area])
    assert result['linear_repair']['after_length_ft'] == 8
    assert len(geometries(result)) == 2
    assert repair(client,[boundary,area])['linear_repair']['after_length_ft'] == 10
    assert repair(client,[boundary,area],op='difference')['candidate_count'] == 0
    assert repair(client,[touch,area])['candidate_count'] == 0
    result = repair(client,[tiny,area])
    assert result['candidate_count'] == 1
    assert result['linear_repair']['after_length_ft'] == .0002
    assert geometries(result)[0][0] == [.59999,.2]


def test_intersection_is_common_area_and_difference_uses_union(environment):
    client,_ = environment
    run = lines(environment, [[0,.2],[1,.2]])[0]
    a,b = _cands((*environment,{}),rect(.1,.1,.5,.3),rect(.4,.1,.9,.3))
    assert repair(client,[run,a,b])['linear_repair']['after_length_ft'] == 2
    assert repair(client,[run,a,b],op='difference')['linear_repair']['after_length_ft'] == 4


@pytest.mark.parametrize('fault',['union','second_line','gap','scope_is_line','scope_in_ids','calibration','owner','vertices','metrics','source_race','capacity'])
def test_refusals_are_atomic(environment,monkeypatch,fault):
    client,_ = environment
    run,other = lines(environment, [[.1,.2],[.9,.2]],[[.2,.2],[.5,.2]])
    area,scope = _cands((*environment,{}),rect(.2,.1,.6,.3),rect(.1,.1,.8,.3))
    body = {'op':'intersection','candidate_ids':[run,area]}
    if fault == 'union': body['op']='union'
    if fault == 'second_line': body['candidate_ids'][1]=other
    if fault == 'gap': body['gap_ft']=.1
    if fault == 'scope_is_line': body['scope_candidate_id']=other
    if fault == 'scope_in_ids': body['scope_candidate_id']=area
    if fault == 'owner': monkeypatch.setattr(main,'_require_agent',lambda req:{'name':'agent:foreign','role':'agent','on_behalf_of':'Other'})
    if fault in ('vertices','calibration'):
        ann=main._read_annotations('p1')
        if fault == 'vertices': ann[candidates.KEY][run]['geometry']=[[.1+i*.0001,.2] for i in range(1001)]
        else: ann['sheets'][0]['units_per_px'] *= 2
        main._write_annotations('p1',ann,server_state=True)
    if fault == 'metrics': monkeypatch.setattr(main,'_candidate_metrics',lambda *args:[])
    if fault == 'capacity': monkeypatch.setattr(candidates,'MAX_CANDIDATES',len(main._read_annotations('p1')[candidates.KEY]))
    if fault == 'source_race':
        original=candidates.snapshot
        calls=[]
        def changed(*args):
            calls.append(1)
            result=original(*args)
            # First fetch, bound line, area; then registration is already stale.
            if len(calls)>3: result['source_hash']='changed'
            return result
        monkeypatch.setattr(candidates,'snapshot',changed)
    before=copy.deepcopy(main._read_annotations('p1'))
    assert client.post(ROOT+'/combine',headers=HDR,json=body).status_code in (404,409,422,503)
    assert main._read_annotations('p1') == before


def test_maximum_fragment_response_remains_actionable_and_next_piece_refuses(environment):
    from agent_tools import result_text
    client,_ = environment
    run = lines(environment, [[0,.2],[1,.2]])[0]
    exclusions = _cands((*environment,{}),*[rect(.01+i*.02,.1,.015+i*.02,.3) for i in range(49)])
    result = repair(client,[run,*exclusions],op='difference')
    assert result['candidate_count'] == 50
    projected=json.loads(result_text(result,20000))
    assert projected['linear_repair']['result_candidate_ids'] == result['linear_repair']['result_candidate_ids']
    assert projected['linear_repair']['removed']['omitted_segment_count'] == 46
    assert result['linear_repair']['after_length_ft'] == 15.1
    # Fifty holes in ONE area split this source into 51 runs. Refuse all of it.
    area = _cands((*environment,{}),rect(0,.05,1,.4))[0]
    ann=main._read_annotations('p1')
    ann[candidates.KEY][area]['holes']=[rect(.005+i*.02,.1,.01+i*.02,.3)[:-1] for i in range(50)]
    main._write_annotations('p1',ann,server_state=True)
    before=copy.deepcopy(main._read_annotations('p1'))
    response=client.post(ROOT+'/combine',headers=HDR,json={'op':'intersection','candidate_ids':[run,area]})
    assert response.status_code == 422 and '50 runs' in response.text
    assert main._read_annotations('p1') == before


def test_split_bent_run_preserves_length_direction_and_backtracking(environment):
    client,_=environment
    run=lines(environment,[[.1,.1],[.2,.1],[.4,.1],[.4,.3],[.4,.1]])[0]
    response=client.post(ROOT+'/combine',headers=HDR,json={'op':'split','candidate_ids':[run]})
    response.raise_for_status();validate_domain('combine_candidates',response.json())
    result=response.json()
    assert geometries(result)==[[[.1,.1],[.4,.1]],[[.4,.1],[.4,.3]],[[.4,.3],[.4,.1]]]
    assert result['linear_repair']['before_length_ft']==18
    assert result['linear_repair']['after_length_ft']==18
    assert result['linear_repair']['removed_length_ft']==0
    assert main._read_annotations('p1')['shapes']==[]
