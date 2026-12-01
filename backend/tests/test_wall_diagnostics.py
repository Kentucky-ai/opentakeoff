"""Parallel runs are advisory source review targets, never automatic deductions."""
import copy
import pytest
import main
from agent_runtime.contracts import validate_domain
from test_agent_candidates import environment
from test_agent_shapes import ws,HDR
from test_linear_diagnostics import lines

ROOT='/api/projects/p1/canvas/agent-candidates'


def test_parallel_offset_faces_have_length_separation_and_unverified_basis(environment):
    client,_=environment
    a,b=lines(environment,[[.1,.1],[.5,.1]],[[.2,.12],[.6,.12]])
    before=copy.deepcopy(main._read_annotations('p1'))
    r=client.get(ROOT+'/'+a,headers=HDR,params={'diagnostics':True,'compare_candidate_ids':b,
        'parallel_distance_ft':1,'measurement_basis':'wall_face'})
    r.raise_for_status();validate_domain('get_candidate',r.json())
    d=r.json()['linear_diagnostics']
    hit=next(f for f in d['findings'] if f['kind']=='parallel_faces')
    assert hit['length_ft']==6 and hit['distance_ft']==.6
    assert hit['gap_min_ft']==hit['gap_max_ft']==.6
    assert not hit['deduction_authorized']
    assert d['measurement_basis']=='wall_face' and not d['basis_verified']
    assert d['finding_counts']['shared_length']==0
    assert main._read_annotations('p1')==before


def test_crossing_paths_are_not_opposite_wall_faces(environment):
    client,_=environment
    a,b=lines(environment,[[.1,.1],[.5,.1]],[[.3,0],[.3,.3]])
    r=client.get(ROOT+'/'+a,headers=HDR,params={'diagnostics':True,'compare_candidate_ids':b,'parallel_distance_ft':1})
    r.raise_for_status()
    assert r.json()['linear_diagnostics']['finding_counts']['parallel_faces']==0
    assert r.json()['linear_diagnostics']['finding_counts']['crossing']==1


def test_wall_features_require_smaller_selection(environment):
    client,_=environment
    ids=lines(environment,*[[[.1,.1],[.5,.1]] for _ in range(17)])
    assert client.get(ROOT+'/'+ids[0],headers=HDR,params={'compare_candidate_ids':','.join(ids[1:]),'opening_evidence':True}).status_code==422


def test_nearby_source_opening_reports_actual_distance_without_deducting(environment,monkeypatch):
    from shapely.geometry import GeometryCollection
    client,_=environment
    run=lines(environment,[[.1,.1],[.5,.1]])[0]
    monkeypatch.setattr('agent_runtime.wall_diagnostics.source_context',lambda *args:(GeometryCollection(),
        [{'width_ft':3,'axis_ft':[[8,5],[11,5]]}],{'opening_proximity_ft':5,'opening_check':{'status':'checked'}}))
    r=client.get(ROOT+'/'+run,headers=HDR,params={'diagnostics':True,'opening_evidence':True})
    r.raise_for_status();validate_domain('get_candidate',r.json())
    d=r.json()['linear_diagnostics'];hit=next(f for f in d['findings'] if f['kind']=='opening_candidate')
    assert hit['distance_ft']==2 and hit['length_ft']==3
    assert not hit['crosses_run'] and not hit['deduction_authorized']
    assert d['selected_length_ft']==8
