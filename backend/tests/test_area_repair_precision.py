"""Precision edge cases are arithmetic checks; real PDF round-trip evidence is separate."""
import copy
import math

import pytest

import main
from agent_runtime import candidates
from agent_runtime.contracts import validate_domain
from test_agent_candidates import environment
from test_agent_shapes import HDR, ws
from test_geometry_diagnostics import _cands, rect

ROOT='/api/projects/p1/canvas/agent-candidates'


def test_valid_near_boundary_cutout_survives_without_rounding_into_outer_edge(environment):
    client,_=environment
    outer,hole=_cands((*environment,{}),rect(.1,.1,.9,.9),rect(.1000004,.3,.4,.5))
    response=client.post(ROOT+'/combine',headers=HDR,json={'op':'difference','candidate_ids':[outer,hole]})
    response.raise_for_status()
    validate_domain('combine_candidates',response.json())
    ann=main._read_annotations('p1')
    result=ann[candidates.KEY][response.json()['repair']['result_candidate_ids'][0]]
    assert len(result['holes']) == 1
    assert min(p[0] for p in result['holes'][0]) == pytest.approx(.1000004,abs=1e-15)
    assert response.json()['repair']['after_area_sf'] == 348.000048
    assert response.json()['repair']['dropped_sliver_area_sf'] == 0
    assert ann['shapes'] == []
    proposed=client.post(ROOT+'/propose',headers=HDR,json={
        'candidate_ids':[result['candidate_id']],'condition_id':'c1'})
    proposed.raise_for_status()
    checked=client.get('/api/projects/p1/canvas/quantity-check',headers=HDR)
    checked.raise_for_status()
    assert checked.json()['status'] == 'passed' and checked.json()['pending_review']
    assert checked.json()['shape_checks'][0]['quantities']['area_sf'] == pytest.approx(348, abs=1e-3)   # full precision (348.000048), not rounded to the hundredth


def test_oversized_piece_does_not_save_only_the_other_disconnected_result(environment):
    client,_=environment
    def circle(cx):
        return [[cx+.08*math.cos(i*2*math.pi/9000),.2+.08*math.sin(i*2*math.pi/9000)] for i in range(9000)]
    ids=_cands((*environment,{}),circle(.2),circle(.312),rect(.6,.6,.8,.8))
    before=copy.deepcopy(main._read_annotations('p1'))
    response=client.post(ROOT+'/combine',headers=HDR,json={'op':'union','candidate_ids':ids})
    assert response.status_code == 422, response.text[:500]
    assert main._read_annotations('p1') == before


@pytest.mark.parametrize('failure',['quantity_verification','source_change','geometry_engine'])
def test_area_repair_failures_leave_no_staged_artifacts(environment,monkeypatch,failure):
    from shapely.errors import GEOSException
    client,root=environment
    ids=_cands((*environment,{}),rect(.1,.1,.4,.3),rect(.3,.1,.5,.3))
    before=copy.deepcopy(main._read_annotations('p1'))
    if failure == 'quantity_verification':
        monkeypatch.setattr(main,'_candidate_metrics',lambda *args:[])
    elif failure == 'source_change':
        metrics=main._candidate_metrics
        def changed(*args):
            result=metrics(*args)
            source=root/'p1/source/plan.pdf'
            source.write_bytes(source.read_bytes()+b'\n% source changed during repair\n')
            return result
        monkeypatch.setattr(main,'_candidate_metrics',changed)
    else:
        def failed(*args,**kwargs):
            raise GEOSException('controlled topology failure')
        monkeypatch.setattr('shapely.ops.unary_union',failed)
    response=client.post(ROOT+'/combine',headers=HDR,json={'op':'union','candidate_ids':ids})
    assert response.status_code == {'quantity_verification':503,'source_change':409,'geometry_engine':422}[failure]
    assert main._read_annotations('p1') == before


@pytest.mark.parametrize('role',['floor_area','linear'])
def test_noop_repair_preserves_source_vertices_and_duplicate_protection(environment,role):
    from test_linear_diagnostics import lines
    client,_=environment
    if role == 'linear':
        original=lines(environment,[[.1000004,.2],[.5,.2]])[0]
        ann=main._read_annotations('p1')
        ann['conditions'].append({'id':'base-review','flooring_type':'base','finish_tag':'TEST-BASE'})
        main._write_annotations('p1',ann,server_state=True)
        condition='base-review'
    else:
        original=_cands((*environment,{}),rect(.1000004,.1,.4000004,.3))[0]
        condition='c1'
    boundary=_cands((*environment,{}),rect(.05,.05,.9,.9))[0]
    before=copy.deepcopy(main._read_annotations('p1')[candidates.KEY][original]['geometry'])
    response=client.post(ROOT+'/combine',headers=HDR,json={'op':'intersection','candidate_ids':[original,boundary]})
    response.raise_for_status()
    receipt=response.json()['linear_repair' if role == 'linear' else 'repair']
    result=receipt['result_candidate_ids'][0]
    stored=main._read_annotations('p1')[candidates.KEY][result]['geometry']
    assert set(map(tuple,stored)) == set(map(tuple,before))
    client.post(ROOT+'/propose',headers=HDR,json={'candidate_ids':[original],'condition_id':condition}).raise_for_status()
    duplicate=client.post(ROOT+'/propose',headers=HDR,json={'candidate_ids':[result],'condition_id':condition})
    if role == 'linear':
        # a run already on the sheet under the same condition is skipped as already_on_canvas (10731fa2f), not refused
        assert duplicate.status_code == 200 and duplicate.json()['proposed'] == 0 and duplicate.json()['already_on_canvas'] == 1
    else:
        assert duplicate.status_code == 409


def test_small_area_fragments_are_preserved_unless_explicitly_discarded(environment):
    client,_=environment
    small,large=_cands((*environment,{}),rect(.1,.1,.12,.12),rect(.5,.5,.7,.7))
    args={'op':'union','candidate_ids':[small,large]}
    kept=client.post(ROOT+'/combine',headers=HDR,json=args)
    kept.raise_for_status();validate_domain('combine_candidates',kept.json())
    assert kept.json()['candidate_count']==2
    assert kept.json()['repair']['after_area_sf']==24.24
    assert kept.json()['repair']['discarded'] is None
    dropped=client.post(ROOT+'/combine',headers=HDR,json={**args,'min_piece_area_sf':1})
    dropped.raise_for_status();validate_domain('combine_candidates',dropped.json())
    assert dropped.json()['candidate_count']==1
    assert dropped.json()['repair']['discarded']['area_sf']==.24
    assert dropped.json()['repair']['discarded']['regions'][0]['bbox_norm']==pytest.approx([.1,.1,.12,.12])


@pytest.mark.parametrize('threshold',[True,'1',-.1,1.1])
def test_discard_threshold_is_an_explicit_bounded_number(environment,threshold):
    client,_=environment
    ids=_cands((*environment,{}),rect(.1,.1,.12,.12),rect(.5,.5,.7,.7))
    before=copy.deepcopy(main._read_annotations('p1'))
    response=client.post(ROOT+'/combine',headers=HDR,
        json={'op':'union','candidate_ids':ids,'min_piece_area_sf':threshold})
    assert response.status_code==422 and main._read_annotations('p1')==before
