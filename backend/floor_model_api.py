"""Project-authorized floor processing; starting a sheet is explicit paid work."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict
from deps import current_user, is_read_only
from project_access import can_access
import floor_model_cache as floor_model
import store

router=APIRouter(prefix='/api/projects/{project_id}/floor-model',tags=['floor-model'])


def authorized(project_id,user=Depends(current_user)):
    if not store.is_safe_id(project_id) or not can_access(project_id,user,'read'):raise HTTPException(403,'project access required')
    return user


def annotations(pid):
    from main import _read_annotations, _ANN_LOCK, project_write_lock
    with project_write_lock(pid), _ANN_LOCK:return _read_annotations(pid)


class SheetRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    sheet_id:str


def _hosted(project_id,sheet_id,owner=None):
    """A hosted workspace runs the floor model through the control-plane gateway (floor_model.py jobs), not this
    direct-key cache. Point at that job instead of answering 'not configured' while the model is in fact on.
    Job status is owner-scoped, so the caller's own latest job is named; a teammate's job is reported as such
    (its status call would 404 for this caller) rather than handed over as if it were theirs."""
    import floor_model as hosted
    if not hosted.configured():return None
    jobs=[(rec.get('created',0),jid,rec) for jid,rec in (annotations(project_id).get(hosted.JOBS_KEY) or {}).items() if rec.get('sheet_id')==sheet_id]
    mine=[j for j in jobs if owner is None or j[2].get('owner')==owner]
    if mine:
        _,jid,rec=max(mine,key=lambda j:j[0])
        done=' It already finished: the same candidate IDs come back.' if rec.get('published') else ''
        return {'state':'hosted_job','sheet_id':sheet_id,'job_id':jid,
                'message':f'This workspace runs the floor model through floor_model_start / floor_model_status. The latest job for this sheet is {jid}: call floor_model_status with job_id {jid} for its rooms (with their room check).{done}'}
    if jobs:
        return {'state':'other_owner_job','sheet_id':sheet_id,
                'message':'A teammate already ran the floor model on this sheet; its candidate IDs are theirs. Start your own with floor_model_start (a page already run returns at once).'}
    return {'state':'not_started','sheet_id':sheet_id,
            'message':'The floor model is on, but no job ran on this sheet yet: start it with floor_model_start.'}


def _owner(request,user):
    from agent_runtime import receipts
    if request is None:return None
    try:return receipts.owner(request,user)
    except Exception:return None  # noqa: BLE001 - no seat identity: fall back to the newest job


@router.get('')
def status(project_id:str,request:Request=None,sheet_id:str=Query(...),user=Depends(authorized)):
    if not floor_model.settings()[2]:
        return _hosted(project_id,sheet_id,_owner(request,user)) or {'state':'disabled','message':'Floor model is not configured'}
    try:
        return floor_model.get(project_id,sheet_id,annotations(project_id))
    except HTTPException as error:
        # One rule for a rotated page (open-model eval v4, Delta #5, /Rotate 270): this direct-key cache refuses it, but
        # the floor model job path (floor_takeoff / floor_model_start) reads it in the sheet's visual frame and its rooms
        # landed correctly. Point at that job instead of refusing what floor_takeoff already did.
        if error.status_code==422 and 'Rotated' in str(error.detail):
            hosted=_hosted(project_id,sheet_id,_owner(request,user))
            if hosted:return hosted
        raise


@router.post('')
def process(project_id:str,body:SheetRequest,request:Request=None,user=Depends(authorized)):
    if is_read_only(user) or not can_access(project_id,user,'edit'):
        raise HTTPException(403,'project editing permission required to process a sheet')
    if not floor_model.settings()[2]:
        hosted=_hosted(project_id,body.sheet_id,_owner(request,user))
        if hosted:return {**hosted,'message':hosted['message']+' (process_floor_sheet is the direct-key path; use floor_model_start here.)'}
    return floor_model.submit(project_id,body.sheet_id,annotations(project_id))


@router.get('/jobs/{job_id}')
def job_progress(project_id:str,job_id:str,user=Depends(authorized)):
    """Read-only progress of a hosted floor-model job the assistant started on this project, for the chat's progress
    card. Unlike the assistant's own status route it never publishes rooms or runs the fallback, so the panel can
    poll it. Only status, timing and a room count leave; geometry stays with the assistant's review flow."""
    import re,time
    import floor_model as hosted
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',job_id):raise HTTPException(404,'no such job')
    rec=(annotations(project_id).get(hosted.JOBS_KEY) or {}).get(job_id)
    if rec is None:raise HTTPException(404,'no floor-model job with that id on this project')
    if not hosted.configured():return {'job_id':job_id,'sheet_id':rec.get('sheet_id'),'status':'unavailable'}
    try:st=hosted.status(job_id)
    except hosted.FloorModelError as error:
        raise HTTPException(error.status if 400<=error.status<600 else 502,str(error)) from error
    started=float(st.get('created') or rec.get('created') or time.time())
    out={'job_id':job_id,'sheet_id':rec.get('sheet_id'),'status':st.get('status'),
         'queue_position':st.get('position'),'elapsed_s':max(0,int(time.time()-started))}
    for k in ('stage','stage_label','progress_pct'):
        if st.get(k) is not None:out[k]=st[k]
    if st.get('status')=='done':out['rooms_found']=len(((st.get('rooms') or {}).get('features')) or [])
    if st.get('status')=='failed':out['error']=st.get('error')
    return out


# ── CV-only Floor Model (Beta) — one click from the canvas, zero Assistant / zero LLM ──

def _cv_latest_job(project_id: str, sheet_id: str, owner=None):
    import floor_model as hosted
    jobs = [(rec.get('created', 0), jid, rec)
            for jid, rec in (annotations(project_id).get(hosted.JOBS_KEY) or {}).items()
            if rec.get('sheet_id') == sheet_id]
    mine = [j for j in jobs if owner is None or j[2].get('owner') == owner]
    pick = max(mine, key=lambda j: j[0]) if mine else (max(jobs, key=lambda j: j[0]) if jobs else None)
    return (pick[1], pick[2]) if pick else (None, None)


@router.get('/cv')
def cv_status(project_id: str, request: Request = None, sheet_id: str = Query(...), user=Depends(authorized)):
    """CV-only floor model status for a sheet (no Assistant, no Plan Indexer required)."""
    import time
    import floor_model as hosted
    if not hosted.configured():
        return {'state': 'disabled', 'sheet_id': sheet_id, 'beta': True,
                'message': 'Add the Floors & Rooms Model (Beta) in the Marketplace to run it on this sheet.'}
    jid, rec = _cv_latest_job(project_id, sheet_id, _owner(request, user))
    if not jid:
        return {'state': 'not_started', 'sheet_id': sheet_id, 'beta': True}
    try:
        st = hosted.status(jid)
    except hosted.FloorModelError as error:
        if getattr(error, 'status', 0) == 404:
            return {'state': 'not_started', 'sheet_id': sheet_id, 'beta': True}
        raise HTTPException(error.status if 400 <= error.status < 600 else 502, str(error)) from error
    raw_status = str(st.get('status') or 'running')
    state = 'done' if raw_status == 'done' else ('failed' if raw_status == 'failed' else 'running')
    started = float(st.get('created') or (rec or {}).get('created') or time.time())
    out = {
        'state': state,
        'job_id': jid,
        'sheet_id': sheet_id,
        'beta': True,
        'model': st.get('model') or '',
        'elapsed_seconds': max(0, int(time.time() - started)),
        'queue_position': st.get('position'),
    }
    for k in ('stage', 'stage_label', 'progress_pct'):
        if st.get(k) is not None:
            out[k] = st[k]
    if state == 'done':
        out['room_count'] = len(((st.get('rooms') or {}).get('features')) or [])
        out['progress_pct'] = 100
        out['stage_label'] = 'Complete'
    elif state == 'failed':
        out['message'] = str(st.get('error') or 'Floor model failed on this sheet')
    return out


@router.post('/cv/start')
async def cv_start(project_id: str, body: SheetRequest, request: Request, user=Depends(authorized)):
    """Start the CV-only Beta floor model directly on one sheet for a browser user (zero Assistant / zero LLM)."""
    from pathlib import Path
    from starlette.concurrency import run_in_threadpool
    import floor_model as hosted
    from agent_runtime import candidates, receipts
    from canvas_export import _parse_key
    from main import (_ANN_LOCK, _floor_job_watch, _read_annotations, _write_annotations,
                      ensure_verified_scale, project_write_lock)
    if is_read_only(user) or not can_access(project_id, user, 'edit'):
        raise HTTPException(403, 'project editing permission required to run the floor model')
    if not hosted.configured():
        return {'state': 'disabled', 'sheet_id': body.sheet_id, 'beta': True,
                'message': 'Add the Floors & Rooms Model (Beta) in the Marketplace to run it on this sheet.'}

    def _capture():
        with project_write_lock(project_id), _ANN_LOCK:
            return candidates.capture(project_id, _read_annotations(project_id), [body.sheet_id], limit=1)

    before = await run_in_threadpool(_capture)
    if before and not next(iter(before.values()))['upp'] and await run_in_threadpool(ensure_verified_scale, project_id, body.sheet_id):
        before = await run_in_threadpool(_capture)
    if not before:
        raise HTTPException(422, 'Open this source sheet on the canvas first.')
    dep = next(iter(before.values()))
    if not dep['upp']:
        raise HTTPException(422, 'Set the sheet scale first; the floor model measures in feet.')
    name, page = _parse_key(dep['sheet_id'])
    source = store.PROJECTS_DIR / project_id / 'source' / Path(name).name
    try:
        started = await run_in_threadpool(
            lambda: hosted.start(source, page, 1.0 / (2.0 * float(dep['upp'])), project_id=project_id)
        )
    except hosted.FloorModelError as error:
        raise HTTPException(error.status if 400 <= error.status < 600 else 502, str(error)) from error
    except (FileNotFoundError, IndexError) as error:
        raise HTTPException(404, 'Source sheet not found.') from error

    owner_id = _owner(request, user) or receipts.owner(request, user)

    def _remember():
        with project_write_lock(project_id), _ANN_LOCK:
            ann = _read_annotations(project_id)
            hosted.remember(ann, started['id'], dep['sheet_id'], owner_id, before)
            _write_annotations(project_id, ann, server_state=True)

    await run_in_threadpool(_remember)
    await run_in_threadpool(_floor_job_watch, project_id, started['id'], owner_id)
    st_raw = str(started.get('status') or 'running')
    return {
        'state': 'done' if st_raw == 'done' else 'running',
        'job_id': started['id'],
        'sheet_id': dep['sheet_id'],
        'beta': True,
        'stage': 'done' if st_raw == 'done' else 'warming',
        'stage_label': 'Complete' if st_raw == 'done' else 'Starting GPU worker',
        'progress_pct': 100 if st_raw == 'done' else 5,
        'elapsed_seconds': 0,
    }


@router.post('/cv/propose')
async def cv_propose(project_id: str, body: SheetRequest, request: Request, user=Depends(authorized)):
    """Propose all detected floor-model rooms onto the sheet as Suggested (pencil) shapes — zero Assistant / zero LLM."""
    from types import SimpleNamespace
    from starlette.datastructures import Headers
    import agent_tokens
    from deps import AGENT_TOKEN_HEADER
    from main import FloorTakeoffBody, _floor_takeoff_on
    if is_read_only(user) or not can_access(project_id, user, 'edit'):
        raise HTTPException(403, 'project editing permission required to propose rooms')
    import config as _cfg
    who = (user or {}).get('name') or ''
    uid = (user or {}).get('user_id') or None
    if not uid and who not in _cfg.ROSTER:
        who = next(iter(_cfg.ROSTER), 'Michael')
    tok = agent_tokens.mint_turn(who, sheets=[body.sheet_id], user_id=uid)
    hdrs = dict(request.headers)
    hdrs[AGENT_TOKEN_HEADER.lower()] = tok
    scoped_req = SimpleNamespace(
        headers=Headers(hdrs),
        state=getattr(request, 'state', SimpleNamespace()),
        cookies=getattr(request, 'cookies', {}),
        url=getattr(request, 'url', None),
        client=getattr(request, 'client', None),
    )
    try:
        res = await _floor_takeoff_on(project_id, FloorTakeoffBody(sheet_id=body.sheet_id, wait_s=30.0, skip_vision=True), scoped_req)
    finally:
        agent_tokens.revoke_turn(tok)
    proposed_count = int(res.get('proposed_count') or 0)
    already_list = res.get('already_on_canvas') or []
    already_count = len(already_list) if isinstance(already_list, (list, tuple, set)) else int(already_list or 0)
    status = str(res.get('status') or 'done')
    msg = str(res.get('message') or res.get('summary') or '').strip()
    if not msg:
        if proposed_count > 0:
            msg = f"Added {proposed_count} suggested room(s) to the sheet."
        elif already_count > 0:
            msg = f"All {already_count} detected room(s) are already on this sheet."
        elif status == 'running':
            msg = "Floor model is still finishing — rooms will populate automatically when ready."
        elif res.get('errors'):
            first = res['errors'][0]
            msg = str(first.get('why') or first.get('message') or first) if isinstance(first, dict) else str(first)
        elif res.get('refused'):
            first = res['refused'][0]
            msg = str(first.get('why') or first.get('message') or first) if isinstance(first, dict) else str(first)
        elif res.get('next'):
            msg = str(res['next']).split('. ')[0].strip()
    return {
        'ok': status not in ('failed', 'refused', 'needs_scale'),
        'status': status,
        'sheet_id': body.sheet_id,
        'proposed_count': proposed_count,
        'already_count': already_count,
        'model': res.get('model') or '',
        'message': msg,
    }
