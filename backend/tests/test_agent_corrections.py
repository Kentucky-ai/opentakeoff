"""Accepted-geometry edits by the agent: the manager off switch, concurrency and audit provenance."""
import copy
from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
import main
import takeoff_capture
import users
from test_agent_shapes import ws, HDR, VERTS, _seed_annotations, _read_doc

PATH = '/api/projects/p1/canvas/'
NEW = [[.1,.1],[.35,.1],[.35,.3],[.1,.3]]


def seed(tmp):
    shape = {'id':'s1','gid':'g1','sheet_id':'plan.pdf#16','condition_id':'c1',
             'measure_role':'floor_area','verts_norm':VERTS,'computed':{'area_sf':99},
             'origin':{'method':'mcp_agent_v1','actor':'agent:mcp','reviewed':True,
                       'accepted_ts':'2026-09-01T00:00:00Z','proposed_verts_norm':VERTS}}
    import pdf_fixtures as fitz
    source = tmp / "p1" / "source"
    source.mkdir(exist_ok=True)
    doc = fitz.open()
    for _ in range(16): doc.new_page(width=100, height=100)
    doc.save(source / "plan.pdf")
    _seed_annotations(tmp,[shape, {**copy.deepcopy(shape),'id':'s2','gid':'g2'}])
    return shape


def human(name='Pat Manager'):
    # The ws client is the agent (no session cookie); a person signs in separately.
    client=TestClient(main.app)
    client.cookies.set('spline_session',users.make_token(name))
    return client


def enable(client, monkeypatch):
    result=human().put(PATH+'agent-correction-permission',json={'enabled':True})
    assert result.status_code==200,result.text
    return result.json()


def correct(client, rev, changes=None):
    return client.post(PATH+'agent-shapes/correct',headers=HDR,json={
        'base_rev':rev,'reason':'Correct interior face','source':'A101/1',
        'changes':changes or [{'shape_id':'s1','verts_norm':NEW}]})


def _fix(doc, sid='s1'):
    """The pending fix the agent suggested for kept shape `sid` (audit #27: fixes never edit the kept shape)."""
    return next(s for s in doc['shapes'] if (s.get('origin') or {}).get('replaces_shape_id') == sid)


def test_stale_canvas_cannot_erase_a_suggested_fix(ws, monkeypatch):
    client, tmp = ws
    seed(tmp)
    grant = enable(client, monkeypatch)
    stale = copy.deepcopy(_read_doc(tmp))
    assert correct(client, grant['rev']).status_code == 200
    current = _read_doc(tmp)
    fix = _fix(current)
    # a tab that never saw the fix learns the revision and saves its own edit: the fix rides along, still pending
    stale['base_rev'] = current['rev']
    stale['shapes'][0]['label'] = 'unrelated local edit'
    response = client.put(PATH + 'annotations', headers=HDR, json=stale)
    assert response.status_code == 200, response.text
    saved = _read_doc(tmp)
    assert saved['shapes'][0]['verts_norm'] == VERTS               # the kept shape never moved
    assert saved['shapes'][0]['label'] == 'unrelated local edit'
    assert _fix(saved) == fix
    # dismissing it on the canvas (delete + rejection tombstone) removes it for good
    saved['base_rev'] = saved['rev']
    saved['shapes'] = [s for s in saved['shapes'] if s['id'] != fix['id']]
    saved['rejected_proposals'] = [{'shape_id': fix['id'], 'rejected_ts': 'now', 'reject_mode': 'deleted_before_accept'}]
    assert client.put(PATH + 'annotations', headers=HDR, json=saved).status_code == 200
    assert not any(s['id'] == fix['id'] for s in _read_doc(tmp)['shapes'])


def test_keeping_a_fix_replaces_the_kept_shape(ws, monkeypatch):
    client, tmp = ws
    seed(tmp)
    grant = enable(client, monkeypatch)
    assert correct(client, grant['rev']).status_code == 200
    doc = _read_doc(tmp)
    fix = _fix(doc)
    # the canvas's Keep: the fix becomes reviewed and the original leaves in the same save
    doc['base_rev'] = doc['rev']
    doc['shapes'] = [s for s in doc['shapes'] if s['id'] != 's1']
    next(s for s in doc['shapes'] if s['id'] == fix['id'])['origin']['reviewed'] = True
    assert client.put(PATH + 'annotations', headers=HDR, json=doc).status_code == 200
    after = _read_doc(tmp)
    assert [s['id'] for s in after['shapes']].count(fix['id']) == 1
    assert not any(s['id'] == 's1' for s in after['shapes'])
    assert next(s for s in after['shapes'] if s['id'] == fix['id'])['verts_norm'] == NEW


def test_permission_cannot_be_self_granted_or_anonymous(ws):
    client,tmp=ws; seed(tmp)
    # anonymous → 401; the agent itself, or a non-manager seat → 403
    assert client.put(PATH+'agent-correction-permission',json={'enabled':True}).status_code==401
    assert client.put(PATH+'agent-correction-permission',headers=HDR,json={'enabled':True}).status_code==403
    assert human('Sam Estimator').put(PATH+'agent-correction-permission',json={'enabled':False}).status_code==403
    # an autosave cannot write the setting either way (here: a forged off switch with a forged author)
    ann=_read_doc(tmp);ann.update(base_rev=0,agent_correction_permission={'enabled':False,'authorized_by':'forged'})
    assert client.put(PATH+'annotations',headers=HDR,json=ann).status_code==200
    assert 'agent_correction_permission' not in _read_doc(tmp)


def test_fixes_are_off_by_default_until_a_manager_turns_them_on(ws):
    # UI rewrite 2026-10-30 (audit #27): kept quantities change only with consent. Before, corrections were on by
    # default (owner 2026-10-19) and rewrote the kept geometry in place.
    client,tmp=ws;seed(tmp)
    state=human().get(PATH+'agent-correction-permission').json()
    assert state['enabled'] is False and state['default'] is True
    assert state['authorized_by']==main.CORRECTIONS_DEFAULT_BY
    refused=correct(client,_read_doc(tmp).get('rev') or 0)
    assert refused.status_code==403 and 'off on this project' in refused.text
    on=human().put(PATH+'agent-correction-permission',json={'enabled':True});assert on.status_code==200
    response=correct(client,on.json()['rev']);assert response.status_code==200,response.text
    assert response.json()['authorized_by']=='Pat Manager'
    off=human().put(PATH+'agent-correction-permission',json={'enabled':False});assert off.status_code==200
    assert human().get(PATH+'agent-correction-permission').json()['enabled'] is False
    assert correct(client,off.json()['rev'],[{'shape_id':'s2','verts_norm':NEW}]).status_code==403


def test_authorized_fix_is_a_suggestion_with_before_and_after(ws,monkeypatch):
    client,tmp=ws;original=seed(tmp);grant=enable(client,monkeypatch);before=_read_doc(tmp)
    response=correct(client,grant['rev']);assert response.status_code==200,response.text
    body=response.json()
    after=_read_doc(tmp)
    # the kept shapes are untouched — both of them
    assert after['shapes'][0]==before['shapes'][0]
    assert after['shapes'][1]==before['shapes'][1]
    fix=_fix(after)
    assert body['suggested']=={'s1':fix['id']} and body['pending_review'] is True
    assert fix['verts_norm']==NEW
    assert fix['computed']['area_sf']==pytest.approx(5)
    assert fix['computed']['perimeter_lf']==pytest.approx(9)
    o=fix['origin']
    assert o['reviewed'] is False and o['method']=='mcp_agent_v1' and o['actor']=='agent:mcp'
    assert o['replaces_shape_id']=='s1' and o['proposed_verts_norm']==NEW
    assert o['agent_correction']['before']=={'computed':original['computed'],'verts_norm':VERTS}
    assert o['agent_correction']['reason']=='Correct interior face'
    event=after['agent_correction_history'][-1]
    assert event['changes'][0]['before']==original
    assert event['changes'][0]['after']==fix
    assert event['permission']['authorized_by']=='Pat Manager'
    assert after['rev']==grant['rev']+1
    # one fix per kept shape at a time: the next one revises the waiting suggestion
    again=correct(client,after['rev'])
    assert again.status_code==409 and 'already has a suggested fix' in again.text


def test_stale_revision_and_expired_permission_refuse_without_writes(ws,monkeypatch):
    client,tmp=ws;seed(tmp);grant=enable(client,monkeypatch);before=_read_doc(tmp)
    assert correct(client,grant['rev']-1).status_code==409
    assert _read_doc(tmp)==before
    before['agent_correction_permission']['expires_ts']=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()
    main._write_annotations('p1',before)
    # an expired manager grant falls back to the project default, which is off
    expired=_read_doc(tmp)
    assert correct(client,expired['rev']).status_code==403
    assert _read_doc(tmp)==expired


@pytest.mark.parametrize('second',[{'shape_id':'ghost','verts_norm':NEW},
    {'shape_id':'s2','verts_norm':[[0,0],[2,0],[1,1]]},
    {'shape_id':'s2','verts_norm':[[.1,.1],[.4,.4],[.1,.4],[.4,.1]]},
    {'shape_id':'s1','verts_norm':NEW}])
def test_invalid_batch_is_atomic(ws,monkeypatch,second):
    client,tmp=ws;seed(tmp);grant=enable(client,monkeypatch);before=_read_doc(tmp)
    assert correct(client,grant['rev'],[{'shape_id':'s1','verts_norm':NEW},second]).status_code in (404,422)
    assert _read_doc(tmp)==before


def test_estimator_seal_and_pending_shape_refused(ws,monkeypatch):
    client,tmp=ws;seed(tmp);enable(client,monkeypatch);ann=_read_doc(tmp)
    ann['approvals']=[{'shape_id':'s1','actor':'estimator'}];main._write_annotations('p1',ann)
    assert correct(client,ann['rev']).status_code==409
    ann['approvals']=[];ann['shapes'][0]['origin']['reviewed']=False;main._write_annotations('p1',ann)
    assert correct(client,ann['rev']).status_code==409


def test_autosave_cannot_drop_audit_or_relabel_agent_as_human(ws,monkeypatch):
    client,tmp=ws;seed(tmp);grant=enable(client,monkeypatch);assert correct(client,grant['rev']).status_code==200
    before=_read_doc(tmp);body=copy.deepcopy(before);body['base_rev']=body['rev']
    for key in main._CORRECTION_SERVER_FIELDS:body.pop(key)
    fix=_fix(before)
    body['shapes']=[s for s in body['shapes'] if s['id']!=fix['id']]   # a save that never saw the fix
    assert human().put(PATH+'annotations',json=body).status_code==200
    after=_read_doc(tmp)
    for key in main._CORRECTION_SERVER_FIELDS:assert after[key]==before[key]
    assert _fix(after)==fix
    # The suggested geometry is not a human-reviewed training correction until someone keeps it.
    assert takeoff_capture._correction_rows('p1',after,{},'now')[0]==[]
    row=takeoff_capture._label_row('p1',fix,after['conditions'][0],{},'now')
    assert row['reviewed'] is False


def test_revocation_blocks_corrections(ws,monkeypatch):
    client,tmp=ws;seed(tmp);enable(client,monkeypatch)
    res=human().put(PATH+'agent-correction-permission',json={'enabled':False})
    assert res.status_code==200
    assert correct(client,res.json()['rev']).status_code==403


@pytest.mark.parametrize("scale", [None, 0, -1])
def test_missing_calibration_refuses_without_writes(ws, monkeypatch, scale):
    client, tmp = ws
    seed(tmp)
    enable(client, monkeypatch)
    ann = _read_doc(tmp)
    ann["sheets"][0]["units_per_px"] = scale
    main._write_annotations("p1", ann)
    before = _read_doc(tmp)
    assert correct(client, before["rev"]).status_code == 422
    assert _read_doc(tmp) == before


def test_malformed_json_is_validation_error(ws):
    client, tmp = ws
    seed(tmp)
    result = client.post(PATH + "agent-shapes/correct", headers=HDR, content="{")
    assert result.status_code == 422
