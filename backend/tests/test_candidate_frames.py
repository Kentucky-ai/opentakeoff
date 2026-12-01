"""Candidate geometry uses confirmed frames, never a misleading global fallback."""
import copy
import pytest
import main
from agent_runtime import candidates
from agent_runtime.contracts import validate_domain
from test_agent_candidates import environment,detect
from test_agent_shapes import ws,HDR
from test_geometry_diagnostics import _cands,rect
from test_linear_diagnostics import lines

ROOT='/api/projects/p1/canvas/agent-candidates'


def regions(environment):
    ann=main._read_annotations('p1')
    ann['sheets'][0].update(units_per_px=999,calibration_regions=[
        {'schema_version':'opentakeoff.calibration_region.v1','id':name,'bounds_norm':bounds,'units_per_px':upp,'confirmed':True}
        for name,bounds,upp in [('left',[0,0,.5,1],.1),('right',[.5,0,1,1],.2)]])
    main._write_annotations('p1',ann,server_state=True)


def test_region_candidate_preview_diagnostics_and_repair_share_exact_frame(environment):
    client,_=environment;regions(environment)
    a,b=_cands((*environment,{}),rect(.1,.1,.3,.3),rect(.2,.1,.4,.3))
    result=client.get(ROOT+'/'+a,headers=HDR,params={'diagnostics':True,'compare_candidate_ids':b})
    result.raise_for_status();validate_domain('get_candidate',result.json())
    assert result.json()['candidate']['measurement_frame']['region_id']=='left'
    assert result.json()['candidate']['preview']['area_sf']==96
    response=client.post(ROOT+'/combine',headers=HDR,json={'op':'union','candidate_ids':[a,b]})
    response.raise_for_status()
    assert response.json()['repair']['after_area_sf']==144
    run=lines(environment,[[.1,.2],[.4,.2]])[0]
    response=client.post(ROOT+'/combine',headers=HDR,json={'op':'intersection','candidate_ids':[run,a]})
    response.raise_for_status()
    assert response.json()['linear_repair']['after_length_ft']==8


def test_cross_region_repair_is_refused_even_when_both_records_are_current(environment):
    client,_=environment;regions(environment)
    a,b=_cands((*environment,{}),rect(.1,.1,.3,.3),rect(.6,.1,.8,.3))
    before=copy.deepcopy(main._read_annotations('p1'))
    assert client.post(ROOT+'/combine',headers=HDR,json={'op':'union','candidate_ids':[a,b]}).status_code==422
    assert main._read_annotations('p1')==before


def test_axis_frame_has_correct_area_diagonal_length_and_cutout(environment):
    client,_=environment
    ann=main._read_annotations('p1')
    ann['sheets'][0].update(units_per_px=999,calibration_axes={'schema_version':'opentakeoff.calibration_axes.v1','units_per_px_x':.1,'units_per_px_y':.2,'confirmed':True})
    main._write_annotations('p1',ann,server_state=True)
    outer,hole=_cands((*environment,{}),rect(.1,.1,.4,.3),rect(.2,.15,.3,.25))
    response=client.post(ROOT+'/combine',headers=HDR,json={'op':'difference','candidate_ids':[outer,hole]})
    response.raise_for_status()
    assert response.json()['repair']['after_area_sf']==240
    run=lines(environment,[[.1,.1],[.4,.3]])[0]
    response=client.get(ROOT+'/'+run,headers=HDR,params={'diagnostics':True})
    response.raise_for_status()
    assert response.json()['linear_diagnostics']['selected_length_ft']==pytest.approx(26.832816,abs=1e-6)


def test_seed_region_cannot_silently_change_to_another_valid_region(environment,monkeypatch):
    client,_=environment;regions(environment)
    async def other_region(*args,**kwargs):
        return {'sheet':'plan.pdf#16','status':'ok','verts_norm':rect(.6,.1,.8,.3)}
    monkeypatch.setattr(main,'agent_trace_room',other_region)
    response=client.post(ROOT+'/analyze/trace_room',headers=HDR,
        json={'sheet_id':'plan.pdf#16','seed_norm':[.2,.2]})
    response.raise_for_status();out=response.json()
    assert out['candidate_count']==0 and out['partial']
    assert 'selected calibration region' in out['withheld_reason']


def test_uncalibrated_uniform_candidate_remains_inspectable_without_physical_preview(environment):
    client,_=environment
    ann=main._read_annotations('p1');ann['sheets'][0]['units_per_px']=0
    main._write_annotations('p1',ann,server_state=True)
    out=detect(client);cid=out['rooms'][0]['candidate_id']
    public=client.get(ROOT+'/'+cid,headers=HDR).json()['candidate']
    assert public['warnings'] and 'area_sf' not in public['preview']
    assert 'measurement_frame' not in public
    assert client.post(ROOT+'/propose',headers=HDR,json={'candidate_ids':[cid],'condition_id':'c1'}).status_code==422
