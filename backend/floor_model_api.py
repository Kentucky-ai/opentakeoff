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
    mine = [j for j in jobs if owner is None or hosted.owns(j[2], owner)]
    pick = max(mine, key=lambda j: j[0]) if mine else (max(jobs, key=lambda j: j[0]) if jobs else None)
    return (pick[1], pick[2]) if pick else (None, None)


def _finished_at(st: dict, rec: dict | None) -> float | None:
    """When the job finished: the service's own clock (finished, or started/created plus its run seconds), else the time
    the app stored its rooms."""
    if st.get('finished'):
        return float(st['finished'])
    for base in ('started', 'created'):
        if st.get(base) and isinstance(st.get('seconds'), (int, float)):
            return float(st[base]) + float(st['seconds'])
    at = (rec or {}).get('finished_at')
    return float(at) if at else None


def _ring_box(geometry) -> list | None:
    """[x0, y0, x1, y1] of a GeoJSON polygon's outer ring (visual_norm frame), as the published rooms carry it."""
    import floor_model as hosted
    coords = (geometry or {}).get('coordinates') or []
    if (geometry or {}).get('type') == 'MultiPolygon':
        coords = [ring for poly in coords for ring in poly[:1]]
        pts = [p for ring in coords for p in ring]
    else:
        pts = coords[0] if coords else []
    return hosted.box(pts)


def _held_back(project_id: str, sheet_id: str, rooms: list) -> set:
    """The rooms the floor takeoff will not place (main.floor_rooms_held_back); set() on any failure."""
    try:
        import main
        return main.floor_rooms_held_back(project_id, sheet_id, rooms)
    except Exception:  # noqa: BLE001 - not known: every room counts
        return set()


def _room_names(project_id: str, sheet_id: str, rooms: list) -> dict:
    """{candidate_id: name} for the card's list: the name of the room's shape on the sheet when it landed ("103 BATH"),
    else its number with the name the sheet gives it (on the plan or its schedule row). Live run 2026-12-16 (A3-101): the
    list said "Unnamed room" for every room while the shapes were named. {} on any failure: the stored numbers stand."""
    import floor_model_check
    try:
        ann = annotations(project_id)
        landed = {(s.get('origin') or {}).get('candidate_id'): str(s.get('label') or '').strip()
                  for s in ann.get('shapes') or [] if isinstance(s, dict) and (s.get('origin') or {}).get('candidate_id')}
        pdir = store.PROJECTS_DIR / project_id
        tags, _tables, schedule = floor_model_check.sheet_index(pdir, sheet_id, floor_model_check.floor_graph(pdir)) or ([], [], {})
        out = {}
        for r in rooms:
            cid = r.get('candidate_id')
            if landed.get(cid):
                out[cid] = landed[cid]
            elif r.get('room'):
                own = [t for t in (r.get('check') or {}).get('tags') or [] if t.get('name')]
                out[cid] = floor_model_check.room_label(r['room'], own + tags, schedule)
        return out
    except Exception:  # noqa: BLE001 - the list keeps the stored numbers
        return {}


def _room_list(st: dict, rec: dict | None, project_id: str = '', sheet_id: str = '') -> tuple[list, float]:
    """A finished job's rooms for the card: [{name, sf, box}] and the total SF. The published rooms (checked, each named by
    its one room tag, SF measured at the sheet's scale) when the job is stored; else the model's own rooms and areas.
    ``box`` ([x0, y0, x1, y1], visual_norm) is where the room is: the card reads a plan drawn twice on one sheet from it."""
    published = [r for r in ((rec or {}).get('published') or {}).get('rooms') or [] if isinstance(r, dict)]
    if published:
        names = _room_names(project_id, sheet_id, published) if project_id else {}
        held = _held_back(project_id, sheet_id, published) if project_id else set()
        rows = [{'name': names.get(r.get('candidate_id')) or str(r.get('room') or r.get('service_label') or ''),
                 'sf': round(float(r.get('area_sf') or r.get('area_sf_model') or 0), 1), 'box': r.get('box'),
                 **({'copy_split': True} if r.get('copy_split') else {}),
                 **({'held': True} if r.get('candidate_id') in held else {})}
                for r in published]
    else:
        rows = [{'name': '', 'sf': round(float((f.get('properties') or {}).get('area_sf') or 0), 1),
                 'box': _ring_box(f.get('geometry'))}
                for f in ((st.get('rooms') or {}).get('features')) or []]
    rows.sort(key=lambda r: -r['sf'])
    return rows, round(sum(r['sf'] for r in rows), 1)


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
        if getattr(error, 'status', 0) in (404, 410):
            # the earlier job is gone (expired on the service, or a restart lost it): nothing to show, the sheet reads as not
            # run yet rather than the panel opening on "Could not check the sheet" (live test 2026-12-14)
            return {'state': 'not_started', 'sheet_id': sheet_id, 'beta': True}
        raise HTTPException(error.status if 400 <= error.status < 600 else 502, str(error)) from error
    raw_status = str(st.get('status') or 'running')
    state = 'done' if raw_status == 'done' else ('failed' if raw_status == 'failed' else 'running')
    started = float(st.get('created') or (rec or {}).get('created') or time.time())
    # a finished job's count stops at its finish (bug 2026-12-15: 839 s shown for a run that finished in about 7 min)
    ended = _finished_at(st, rec) if state in ('done', 'failed') else None
    out = {
        'state': state,
        'job_id': jid,
        'sheet_id': sheet_id,
        'beta': True,
        'model': st.get('model') or '',
        'elapsed_seconds': max(0, int((ended or time.time()) - started)),
        'queue_position': st.get('position'),
    }
    for k in ('stage', 'stage_label', 'progress_pct'):
        if st.get(k) is not None:
            out[k] = st[k]
    if state == 'done':
        # Hosted completion can precede the local tag, copy and exclusion checks.
        # Don't let the card stop polling with raw, unnamed polygons in that gap.
        if not (rec or {}).get('published'):
            from main import _FLOOR_REG_LOCK, _FLOOR_WATCHERS
            with _FLOOR_REG_LOCK:
                checking = (project_id, jid) in _FLOOR_WATCHERS
            if checking:
                return {**out, 'state': 'running', 'stage': 'checking', 'stage_label': 'Checking rooms',
                        'progress_pct': 99}
            # The watcher may have published between our initial read and the status call.
            rec = (annotations(project_id).get(hosted.JOBS_KEY) or {}).get(jid) or rec
        # Keep the raw API count for diagnostics. The card previews only eligible rooms.
        out['room_count'] = len(((st.get('rooms') or {}).get('features')) or [])
        out['rooms'], out['total_sf'] = _room_list(st, rec, project_id, sheet_id)
        out['progress_pct'] = 100
        out['stage_label'] = 'Complete'
        if _index_pending(project_id):
            out['index_pending'] = True            # the set's index is still finishing: the card waits, nothing is added
        copies = _copies_with_rooms(project_id, sheet_id, out['rooms'])
        if copies:
            out['copies'] = copies                 # the plan drawn twice, read from the sheet's room numbers: the card asks
        if rec and 'keep_box' in rec:
            out['keep_box'] = rec['keep_box']      # the copy of a plan drawn twice the person kept (None: both)
        if _adding_now(project_id, sheet_id, rec, request, user):
            out['adding'] = True                   # the card's add runs on the server: the card shows it under way
        added = int(((rec or {}).get('added_to_sheet') or {}).get('count') or 0)
        if added > 0:
            # this job's rooms were added: the card shows "N rooms on the sheet", no add again. N is what is still there:
            # rooms dismissed since are not counted (retest 2026-12-16: after "Dismiss all 17" the card still said "17 rooms
            # on the sheet" and offered no way to add them back); ``dismissed`` says how many went.
            live = min(added, _model_rooms_on_sheet(annotations(project_id), sheet_id))
            out['on_sheet'] = live
            if live < added:
                out['dismissed'] = added - live
        else:
            # before the add: what may count this floor twice, for the card to say and let the person choose (retest
            # 2026-12-16: the rooms were added on both the finish plan and the floor plan of one ADU, 1,418 SF for ~700)
            out.update(_already_taken_off(project_id, sheet_id))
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
    from main import (_ANN_LOCK, _floor_job_reused, _floor_job_watch, _read_annotations, _write_annotations,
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
    # the owner the card's add acts as (_card_owner): the rooms this run stores are the add's to place as they are
    owner_id = _card_owner(request, user, body.sheet_id) or _owner(request, user) or receipts.owner(request, user)
    # a sheet already run (or running) at this scale is that job again, never a second paid POST /jobs (bug 2026-12-15)
    started = await _floor_job_reused(project_id, before, owner_id)
    if started is None:
        try:
            started = await run_in_threadpool(
                lambda: hosted.start(source, page, 1.0 / (2.0 * float(dep['upp'])), project_id=project_id)
            )
        except hosted.FloorModelError as error:
            status = error.status if 400 <= error.status < 600 else 502
            detail = {'code': error.code, 'message': str(error)} if getattr(error, 'code', '') else str(error)
            raise HTTPException(status, detail) from error
        except (FileNotFoundError, IndexError) as error:
            raise HTTPException(404, 'Source sheet not found.') from error

        def _remember():
            with project_write_lock(project_id), _ANN_LOCK:
                ann = _read_annotations(project_id)
                hosted.remember(ann, started['id'], dep['sheet_id'], owner_id, before)
                _write_annotations(project_id, ann, server_state=True)

        await run_in_threadpool(_remember)
    await run_in_threadpool(_floor_job_watch, project_id, started['id'], owner_id)
    st_raw = str(started.get('status') or 'running')
    if st_raw == 'done':
        # a finished run (the sheet's run again, or one the service answered at once): the card shows it as its look
        # does, its rooms, copies and run time with it (round 4: the first run's card got no copies to ask about)
        return await run_in_threadpool(cv_status, project_id, request, dep['sheet_id'], user)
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


class ProposeRequest(SheetRequest):
    # the one copy of a plan drawn twice on the sheet to add (the card's choice): rooms whose centre lies outside it are not
    # added. [x0, y0, x1, y1] in the rooms' visual_norm frame; None adds every room.
    keep_box: list[float] | None = None
    # the person chose "Both copies" of a plan drawn twice; without it (and without keep_box) such a sheet is not added
    both_copies: bool = False


def _card_turn(request, user, sheet_id: str):
    """(token, request) for the card's work as the person's own agent turn: their turn token and NO session cookie
    (current_user reads a cookie before the token, so a signed-in person's press was answered as the person and the
    agent-only floor takeoff refused it: "agent token required"), as the HVAC card's propose does. The caller revokes the
    token."""
    from types import SimpleNamespace
    from starlette.datastructures import Headers
    import agent_tokens
    import config as _cfg
    from deps import AGENT_TOKEN_HEADER
    who = (user or {}).get('name') or ''
    uid = (user or {}).get('user_id') or None
    if not uid and who not in _cfg.ROSTER:
        who = next(iter(_cfg.ROSTER), 'Michael')
    tok = agent_tokens.mint_turn(who, sheets=[sheet_id], user_id=uid)
    hdrs = dict(getattr(request, 'headers', None) or {})
    hdrs[AGENT_TOKEN_HEADER.lower()] = tok
    scoped_req = SimpleNamespace(
        headers=Headers(hdrs),
        state=getattr(request, 'state', SimpleNamespace()),
        cookies={},
        url=getattr(request, 'url', None),
        client=getattr(request, 'client', None),
    )
    return tok, scoped_req


def _card_owner(request, user, sheet_id: str = '') -> str | None:
    """The owner the card's add acts as (its agent turn: the person's seat). The card's run is started under it too, so
    the rooms the run stores are the add's to place as stored. Live 2026-12-16 (ADU3): the run was stored under the
    browser session's owner and the add's turn could see none of its candidates, so every add published the whole job
    again (each outline cleanup pass over the sheet's linework, 25-40 s on a dense sheet, the room check, a new candidate
    set) before placing a room, inside the ~55 s between the model's finish and the rooms landing. None when it cannot be
    told."""
    import agent_tokens
    from agent_runtime import receipts
    from deps import current_user
    try:
        tok, scoped_req = _card_turn(request, user, sheet_id)
    except Exception:  # noqa: BLE001 - no seat to act as: the caller's own owner is used
        return None
    try:
        return receipts.owner(scoped_req, current_user(scoped_req))
    except Exception:  # noqa: BLE001 - as above
        return None
    finally:
        agent_tokens.revoke_turn(tok)


@router.post('/cv/propose')
async def cv_propose(project_id: str, body: ProposeRequest, request: Request, user=Depends(authorized)):
    """Propose all detected floor-model rooms onto the sheet as Suggested (pencil) shapes — zero Assistant / zero LLM.
    The add runs on the server on its own (_start_add): the browser closing does not stop it, and a press while one runs
    on the sheet joins it."""
    import asyncio
    from starlette.concurrency import run_in_threadpool
    if is_read_only(user) or not can_access(project_id, user, 'edit'):
        raise HTTPException(403, 'project editing permission required to propose rooms')
    if body.keep_box is not None and len(body.keep_box) != 4:
        raise HTTPException(422, 'keep_box is [x0, y0, x1, y1]')
    if _live_add(project_id, body.sheet_id) is None and await run_in_threadpool(_index_pending, project_id):
        # round 4 (live): run in the gap between "Done reading" and the index being ready, every page-text read was
        # refused and the card's add by itself put unnamed rooms on the sheet with no copy question
        return {'ok': False, 'status': 'index_pending', 'sheet_id': body.sheet_id, 'proposed_count': 0, 'already_count': 0,
                'model': '', 'message': 'The drawing index is still finishing: add the rooms when it is ready.'}
    if body.keep_box is None and not body.both_copies and _live_add(project_id, body.sheet_id) is None \
            and await run_in_threadpool(_job_copies, project_id, body.sheet_id):
        # a plan drawn twice and no copy chosen (the card's add by itself, live check 2026-12-16: both copies landed with
        # no question): nothing is added; the card asks which copy
        return {'ok': False, 'status': 'choose_copy', 'sheet_id': body.sheet_id, 'proposed_count': 0, 'already_count': 0,
                'model': '', 'message': 'This sheet shows the floor plan twice: choose the copy to add.'}
    fut = await run_in_threadpool(_start_add, project_id, body.sheet_id, body.keep_box, request, user, 0, body.both_copies)
    return await asyncio.shield(asyncio.wrap_future(fut))


# The card's adds under way in this process: (projects dir, project, sheet) -> a concurrent Future of the add's answer.
# The job record carries ADDING while one runs, so a look after the browser closed (or after a restart) knows of it.
_ADDS: dict = {}
_ADDS_LOCK = __import__('threading').Lock()
ADDING = 'adding'
ADD_RESUMES = 2          # an add the server lost is carried on this many times at most (it may be what stopped the app)


def _add_key(project_id: str, sheet_id: str) -> tuple:
    return (str(store.PROJECTS_DIR), project_id, sheet_id)


def _live_add(project_id: str, sheet_id: str):
    fut = _ADDS.get(_add_key(project_id, sheet_id))
    return fut if fut is not None and not fut.done() else None


def _start_add(project_id: str, sheet_id: str, keep_box, request, user, resumes: int = 0, both: bool = False):
    """The add under way on this sheet, or a new one started on its own thread: it does not depend on the browser's
    request, which may go (live 2026-12-16, ADU3: closing the browser while the card said "Adding rooms" lost the add, and
    reopening the card ran it again on its default copy, next to the first). The job record says an add is under way
    (ADDING, with the copy kept) until it ends. -> a concurrent Future of the add's answer."""
    import asyncio
    import threading
    import time
    from concurrent.futures import Future
    from main import _ANN_LOCK, _read_annotations, _write_annotations, project_write_lock
    key = _add_key(project_id, sheet_id)
    with _ADDS_LOCK:
        live = _live_add(project_id, sheet_id)
        if live is not None:
            return live                         # a second press (another tab, a reopened card) joins the add under way
        fut: Future = Future()
        _ADDS[key] = fut
    want = [float(v) for v in keep_box] if keep_box else None
    try:
        with project_write_lock(project_id), _ANN_LOCK:
            ann = _read_annotations(project_id)
            rec = _latest_rec(ann, sheet_id)
            if rec is not None:
                rec[ADDING] = {'keep_box': want, 'at': time.time(), **({'resumes': resumes} if resumes else {}),
                               **({'both': True} if both else {})}
                # the copy kept (None: both), stored with the job: the look gives it back and the card opens on it
                # (live 2026-12-16, ADU3: the choice lived only in the open page; after the browser closed the card
                # offered the other copy and the add pressed again put both copies on the sheet, 1,417 SF)
                if want is not None:
                    rec['keep_box'] = want     # a copy; "both" is never kept as the card's default (round 4, live: one
                                               # press of the pre-selected "Both copies" counted the floor twice)
                _write_annotations(project_id, ann, server_state=True)
    except Exception:
        with _ADDS_LOCK:
            _ADDS.pop(key, None)
        raise

    def run():
        fut.set_running_or_notify_cancel()
        out, failed = None, None
        try:
            out = asyncio.run(_card_add(project_id, sheet_id, keep_box, request, user, both))
        except BaseException as error:  # noqa: BLE001 - handed to whoever waits for the add
            failed = error
        # the record is cleared before anyone hears the add ended: a write after it would race the person's next one
        try:
            _clear_adding(project_id, sheet_id)
        except Exception:  # noqa: BLE001 - the look reads a stale ADDING as an add to carry on (bounded by ADD_RESUMES)
            pass
        with _ADDS_LOCK:
            if _ADDS.get(key) is fut:
                _ADDS.pop(key, None)
        if failed is not None:
            fut.set_exception(failed)
        else:
            fut.set_result(out)
    threading.Thread(target=run, name=f"floor-card-add-{sheet_id}", daemon=True).start()
    return fut


def _clear_adding(project_id: str, sheet_id: str) -> None:
    from main import _ANN_LOCK, _read_annotations, _write_annotations, project_write_lock
    with project_write_lock(project_id), _ANN_LOCK:
        ann = _read_annotations(project_id)
        rec = _latest_rec(ann, sheet_id)
        if rec is not None and rec.pop(ADDING, None) is not None:
            _write_annotations(project_id, ann, server_state=True)


async def _card_add(project_id: str, sheet_id: str, keep_box, request, user, both: bool = False) -> dict:
    """The card's add itself: the sheet's finished job proposed as pencil under the person's own agent turn."""
    import agent_tokens
    from starlette.concurrency import run_in_threadpool
    import main as _main
    tok, scoped_req = _card_turn(request, user, sheet_id)
    try:
        await run_in_threadpool(_reopen_dismissed, project_id, sheet_id)   # the person's press: dismissed rooms come back
        # the card shows none of the chat's extras: no coverage image is drawn for it
        res = await _main._floor_takeoff_on(project_id, _main.FloorTakeoffBody(
            sheet_id=sheet_id, wait_s=30.0, skip_vision=True, keep_box=keep_box, coverage_view=False,
            copy='both' if both and not keep_box else '',
            reads_budget_s=_main.FLOOR_CARD_READS_S), scoped_req)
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
        elif status == 'choose_copy':
            msg = 'This sheet shows the floor plan twice: choose the copy to add.'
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
    if res.get('conditions_created'):
        await run_in_threadpool(_mark_card_made, project_id, res.get('conditions_created'))
    if proposed_count + already_count > 0:
        await run_in_threadpool(_remember_added, project_id, res.get('job_id'), sheet_id, proposed_count + already_count)
    # the rooms of the copy taken that were not placed, and why (round 5, live: fewer rooms landed than offered)
    left_out = [{'room': str(n.get('room') or ''), 'sf': round(float(n.get('sf') or 0), 1), 'why': str(n.get('why') or '')}
                for n in res.get('needs_you') or [] if isinstance(n, dict) and n.get('candidate_id') and n.get('sf')]
    return {
        **({'left_out': left_out} if left_out else {}),
        'ok': status not in ('failed', 'refused', 'needs_scale', 'choose_copy'),
        'status': status,
        'sheet_id': sheet_id,
        'proposed_count': proposed_count,
        'already_count': already_count,
        'model': res.get('model') or '',
        'message': msg,
    }


def _adding_now(project_id: str, sheet_id: str, rec: dict | None, request, user) -> bool:
    """Whether an add is under way on this sheet's job, for the look. One the record names that no longer runs here (the
    app stopped mid-add) is carried on with the copy kept when this caller may edit, at most ADD_RESUMES times; never
    left for the card to run again from its default copy."""
    pending = (rec or {}).get(ADDING)
    if _live_add(project_id, sheet_id) is not None:
        return True
    if not isinstance(pending, dict):
        return False
    if _index_pending(project_id):
        return True                    # carried on once the index is ready
    resumes = int(pending.get('resumes') or 0)
    if resumes >= ADD_RESUMES or is_read_only(user) or not can_access(project_id, user, 'edit'):
        if resumes >= ADD_RESUMES:
            _clear_adding(project_id, sheet_id)
            return False
        return True
    try:
        _start_add(project_id, sheet_id, pending.get('keep_box'), request, user, resumes=resumes + 1,
                   both=bool(pending.get('both')))
    except Exception:  # noqa: BLE001 - not carried on: the card offers the add again
        return False
    return True


def _same_sheet(a, b) -> bool:
    from canvas_export import _parse_key
    return _parse_key(str(a or '')) == _parse_key(str(b or ''))


def _model_rooms_on_sheet(ann: dict, sheet_id: str) -> int:
    """The floor rooms a model put on this sheet that are still there (pending or kept): floor-area shapes made from a
    candidate (origin.candidate_id). A room the person dismissed is gone from the shapes."""
    return sum(1 for s in ann.get('shapes') or [] if isinstance(s, dict) and _same_sheet(s.get('sheet_id'), sheet_id)
               and (s.get('measure_role') or 'floor_area') == 'floor_area' and (s.get('origin') or {}).get('candidate_id'))


def _already_taken_off(project_id: str, sheet_id: str) -> dict:
    """{rooms_here: n} when this sheet already has floor-area shapes (drawn by hand or added before), and
    {rooms_elsewhere: [{sheet_id, label, count, sf}]} for each other sheet with floor rooms a model put there (``sf`` the
    total of that sheet's finished floor-model run, when there is one). The card compares them with this run (lib/
    floorResult.floorOverlap) and asks before adding. Reads the canvas and the jobs already kept; never raises."""
    import floor_model as hosted
    try:
        ann = annotations(project_id)
        here = sum(1 for s in ann.get('shapes') or [] if isinstance(s, dict) and _same_sheet(s.get('sheet_id'), sheet_id)
                   and (s.get('measure_role') or 'floor_area') == 'floor_area')
        others: dict = {}
        for s in ann.get('shapes') or []:
            if (isinstance(s, dict) and not _same_sheet(s.get('sheet_id'), sheet_id) and (s.get('origin') or {}).get('candidate_id')
                    and (s.get('measure_role') or 'floor_area') == 'floor_area'):
                others[s['sheet_id']] = others.get(s['sheet_id'], 0) + 1
        if not here and not others:
            return {}
        jobs = ann.get(hosted.JOBS_KEY) or {}
        labels = {}
        if others:
            try:
                import shape_review
                labels = shape_review.sheet_labels(project_id, ann)
            except Exception:  # noqa: BLE001 - the sheet's id names it
                labels = {}
        elsewhere = []
        for sid, n in sorted(others.items(), key=lambda kv: -kv[1]):
            runs = [r for r in jobs.values() if isinstance(r, dict) and _same_sheet(r.get('sheet_id'), sid) and (r.get('published') or {}).get('rooms')]
            latest = max(runs, key=lambda r: r.get('created', 0)) if runs else None
            sf = round(sum(float(x.get('area_sf') or x.get('area_sf_model') or 0) for x in latest['published']['rooms']), 1) if latest else None
            elsewhere.append({'sheet_id': sid, 'label': str(labels.get(sid) or sid), 'count': n, **({'sf': sf} if sf else {})})
        return {**({'rooms_here': here} if here else {}), **({'rooms_elsewhere': elsewhere[:5]} if elsewhere else {})}
    except Exception:  # noqa: BLE001 - not known: the card adds as before
        return {}


def _reopen_dismissed(project_id: str, sheet_id: str) -> int:
    """The person pressed Add rooms to sheet after rooms this sheet's model run had put there were taken off the canvas:
    those rooms' candidates are offered again (their submitted mark and the add's receipt are cleared), so the add places
    them anew instead of answering from the earlier add. Any room whose shape is gone: dismissed in the review (retest
    2026-12-16) or deleted with Delete, with or without its condition (live run 2026-12-16, A3-101: "candidate already
    submitted", 0 rooms placed, 8 refused). A room whose shape is still on the canvas stays submitted, never proposed
    twice. -> how many were reopened."""
    from agent_runtime import candidates, receipts
    from main import _ANN_LOCK, _read_annotations, _write_annotations, project_write_lock
    with project_write_lock(project_id), _ANN_LOCK:
        ann = _read_annotations(project_id)
        live = {s.get('id') for s in ann.get('shapes') or [] if isinstance(s, dict)}
        reopened = set()
        for cid, r in (ann.get(candidates.KEY) or {}).items():
            if (isinstance(r, dict) and r.get('submitted') and r.get('measure_role') == 'floor_area'
                    and r.get('shape_id') and r.get('shape_id') not in live and _same_sheet(r.get('sheet_id'), sheet_id)):
                r.update(submitted=False, shape_id=None, condition_id=None)
                reopened.add(cid)
        if not reopened:
            return 0
        book = ann.get(receipts.KEY) or {}
        for op_id in [k for k, v in book.items() if reopened & set(((v or {}).get('result') or {}).get('candidate_ids') or [])]:
            del book[op_id]
        _write_annotations(project_id, ann, server_state=True)
        return len(reopened)


def _mark_card_made(project_id: str, tags) -> None:
    """The conditions this card's add made are the floor model's, not the Assistant's: the add runs under the person's
    agent token, so they were stamped created_via "assistant", and dismissing their rooms offered "1 condition the
    Assistant made has no takeoff left" to someone who never used the Assistant (retest 2026-12-16)."""
    import floor_model_check
    from main import _ANN_LOCK, _read_annotations, _write_annotations, project_write_lock
    want = {floor_model_check._norm(t) for t in tags or [] if t}
    if not want:
        return
    with project_write_lock(project_id), _ANN_LOCK:
        ann = _read_annotations(project_id)
        hit = [c for c in ann.get('conditions') or [] if isinstance(c, dict) and c.get('created_via') == 'assistant'
               and floor_model_check._norm(c.get('finish_tag') or c.get('tag')) in want]
        for c in hit:
            c['created_via'] = 'floor_model'
        if hit:
            _write_annotations(project_id, ann, server_state=True)


def _index_pending(project_id: str) -> bool:
    """The Plan Indexer reads this project and the set's index is still being built: its pages are read ("Done
    reading") but no index of the set is ready, so every page-text query is refused (served_reading.NotIndexed). The
    ledger's own states: a set "pending" and none "ready". False when the free reader answers, or on any doubt."""
    try:
        import plan_indexer_client as pic
        import served_reading
        if served_reading.free_for(project_id=project_id):
            return False
        sets = [v for v in ((pic.ledger(store.PROJECTS_DIR / project_id) or {}).get('sets') or {}).values() if isinstance(v, dict)]
        return any(v.get('state') == 'pending' for v in sets) and not any(v.get('state') == 'ready' for v in sets)
    except Exception:  # noqa: BLE001 - not known: the add runs as before
        return False


def _sheet_copies(project_id: str, sheet_id: str) -> list:
    """The two copies' boxes of a plan drawn twice on this sheet (floor_model_check.plan_copies), [] when it shows one."""
    import floor_model_check
    try:
        pdir = store.PROJECTS_DIR / project_id
        return floor_model_check.plan_copies(pdir, sheet_id, floor_model_check.floor_graph(pdir))
    except Exception:  # noqa: BLE001 - not read: the card's own likeness check of the rooms still asks
        return []


def _copies_with_rooms(project_id: str, sheet_id: str, rooms: list) -> list:
    """[{box, count, sf}] per copy of a plan drawn twice with the finished job's rooms centred in each, only when the
    model traced both copies (floor_model_check.copies_worth_asking); [] otherwise."""
    import floor_model_check
    boxes = _sheet_copies(project_id, sheet_id)
    # what each copy holds is what its add places: pieces the takeoff holds back are not promised (round 5, live)
    out = floor_model_check.copies_worth_asking(boxes, rooms)
    if out:
        boxes = [c['box'] for c in out]
        try:
            pdir = store.PROJECTS_DIR / project_id
            counts = floor_model_check.copy_tag_counts(pdir, sheet_id, floor_model_check.floor_graph(pdir), boxes)
        except Exception:  # noqa: BLE001 - not known: the card opens on the copy with more rooms
            counts = []
        for c, n in zip(out, counts):
            c['tags'] = n          # the schedule's room numbers printed in this copy: the card opens on the finish plan's
        try:
            titled = floor_model_check.finish_plan_copies(store.PROJECTS_DIR / project_id / 'source', sheet_id, boxes)
        except Exception:  # noqa: BLE001 - no title read
            titled = []
        for c, t in zip(out, titled):
            c['finish_plan'] = bool(t)   # its printed title names a FINISH PLAN: the card opens on it first
    return out


def _job_copies(project_id: str, sheet_id: str) -> list:
    """The copies the card's look offers for this sheet's latest finished job (the add's guard asks the same question)."""
    try:
        rec = _latest_rec(annotations(project_id), sheet_id)
        rooms, _sf = _room_list({}, rec, project_id, sheet_id)
        return _copies_with_rooms(project_id, sheet_id, rooms) if rooms else []
    except Exception:  # noqa: BLE001 - not known: no question
        return []


def _latest_rec(ann: dict, sheet_id: str):
    """The newest job record on this sheet (what the card's look shows), or None."""
    import floor_model as hosted
    jobs = ann.get(hosted.JOBS_KEY) or {}
    latest = [(r.get('created', 0), j) for j, r in jobs.items() if isinstance(r, dict) and r.get('sheet_id') == sheet_id]
    return jobs[max(latest)[1]] if latest else None


def _remember_added(project_id: str, job_id, sheet_id: str, count: int) -> None:
    """The job whose rooms an add put on the sheet, and how many: the card's look (cv_status ``on_sheet``) shows
    "N rooms on the sheet" after a reload instead of adding them again (bug 2026-12-15: a reload re-POSTed the add and the
    card sat on "Adding rooms…" for 14-23 s)."""
    import time
    import floor_model as hosted
    from main import _ANN_LOCK, _read_annotations, _write_annotations, project_write_lock
    with project_write_lock(project_id), _ANN_LOCK:
        ann = _read_annotations(project_id)
        jobs = ann.get(hosted.JOBS_KEY) or {}
        rec = jobs.get(job_id) if job_id else None
        if rec is None:
            latest = [(r.get('created', 0), j) for j, r in jobs.items() if r.get('sheet_id') == sheet_id]
            rec = jobs[max(latest)[1]] if latest else None
        if rec is None or ((rec.get('added_to_sheet') or {}).get('count') == count and ADDING not in rec):
            return
        rec['added_to_sheet'] = {'count': int(count), 'at': time.time()}
        rec.pop(ADDING, None)          # the add has landed: one write says both
        _write_annotations(project_id, ann, server_state=True)
