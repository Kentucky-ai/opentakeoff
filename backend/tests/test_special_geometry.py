"""Existing curve/stair engines are checked without inventing source quantities."""
import copy
import main
from test_quantity_evidence import project,files,check


def linear(project):
    pid,ann=project
    ann['conditions'][0].update(trade='paint',measure_kind='linear',params={},multiplier=1)
    ann['shapes'][0].update(measure_role='linear',curved=True,verts_norm=[[.1,.1],[.3,.4],[.5,.1]])
    ann['shapes'][0].pop('computed')
    main._write_annotations(pid,ann,server_state=True)
    return pid,ann


def test_saved_curve_uses_existing_canvas_spline_not_control_polygon(project):
    pid,ann=linear(project)
    result=check(pid)
    row=result['shape_checks'][0]
    assert result['status']=='passed'
    assert 72.12 < row['quantities']['perimeter_lf'] < 80
    assert row['measurement_method']['id']=='canvas.catmull_rom_linear'
    assert not result['completion_allowed']
    ann['shapes'][0]['computed']=row['quantities']
    main._write_annotations(pid,ann,server_state=True)
    assert check(pid)['status']=='passed'
    ann['shapes'][0]['computed']['perimeter_lf']+=1
    main._write_annotations(pid,ann,server_state=True)
    assert check(pid)['status']=='failed'


def stair(project):
    pid,ann=project
    ann['conditions'][0].update(trade='flooring',measure_kind='area',params={},multiplier=1)
    ann['shapes'][0].update(verts_norm=[[.1,.1],[.15,.1],[.15,.2],[.1,.2]],
        stair={'kind':'flight','treads':10,'risers':11,'tread_in':12,'riser_in':6,'top_nosing':True})
    ann['shapes'][0].pop('computed')
    main._write_annotations(pid,ann,server_state=True)
    return pid,ann


def test_complete_stair_inputs_and_nested_saved_quantities_are_checked(project):
    pid,ann=stair(project)
    result=check(pid);row=result['shape_checks'][0]
    assert result['status']=='passed'
    assert row['quantities']['stair']['stair_sf']==77.5
    assert row['quantities']['stair']['nosing_lf']==55
    ann['shapes'][0]['computed']=copy.deepcopy(row['quantities'])
    ann['shapes'][0]['computed']['stair']['nosing_lf']=99
    main._write_annotations(pid,ann,server_state=True)
    result=check(pid)
    assert result['status']=='failed'
    assert 'stair.nosing_lf' in result['shape_checks'][0]['stored_quantities_compared']


def test_missing_stair_inputs_or_mismatched_run_cannot_pass(project):
    pid,ann=stair(project)
    ann['shapes'][0]['stair'].pop('riser_in')
    main._write_annotations(pid,ann,server_state=True)
    assert check(pid)['status']=='failed'
    ann['shapes'][0]['stair'].update(riser_in=6,tread_in=6,run_axis="long")
    main._write_annotations(pid,ann,server_state=True)
    result=check(pid)
    assert result['status']=='failed' and 'run_mismatch' in result['shape_checks'][0]['measurement_warnings']
