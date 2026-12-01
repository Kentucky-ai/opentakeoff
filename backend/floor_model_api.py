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
    if st.get('status')=='done':out['rooms_found']=len(((st.get('rooms') or {}).get('features')) or [])
    if st.get('status')=='failed':out['error']=st.get('error')
    return out
