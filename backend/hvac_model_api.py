"""Project routes for the HVAC model (Beta): one click from the canvas (Run models -> HVAC), no Assistant and no LLM.

Mirrors the floor model's CV-only routes (floor_model_api.py ``/cv``): ``start`` sends the one sheet (paid work, explicit), ``status`` is
polled, ``propose`` puts the finished answer on the sheet as Suggested shapes (origin.reviewed false: the estimator Keeps or Dismisses each)
under mechanical conditions made on the way: a linear condition per duct system (Supply, Return, Exhaust, Outside air), Flex duct and
Piping, and count conditions for grilles / registers / diffusers and for equipment. Anything the model is unsure of (its own review flag,
or a score under hvac_model.LOW_CONFIDENCE) lands the same way with "(check)" in its label and the reason in ``origin.hvac``.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict

import hvac_model as hosted
import store
from deps import current_user, is_read_only
from project_access import can_access

router = APIRouter(prefix='/api/projects/{project_id}/hvac-model', tags=['hvac-model'])

DISABLED = 'Add the HVAC model (Beta) in the Marketplace to run it on this sheet.'


def authorized(project_id, user=Depends(current_user)):
    if not store.is_safe_id(project_id) or not can_access(project_id, user, 'read'):
        raise HTTPException(403, 'project access required')
    return user


def annotations(pid):
    from main import _read_annotations, _ANN_LOCK, project_write_lock
    with project_write_lock(pid), _ANN_LOCK:
        return _read_annotations(pid)


def _owner(request, user):
    from agent_runtime import receipts
    if request is None:
        return None
    try:
        return receipts.owner(request, user)
    except Exception:  # noqa: BLE001 - no seat identity: fall back to the newest job
        return None


def _scale_set(project_id: str, sheet_id: str) -> bool:
    """Whether the sheet has a scale on the canvas: the model measures in feet, so the panel's Run waits for one (and offers
    "Set scale") instead of a run the start route refuses (analytics 2026-12: HVAC runs ended in 422 "Set the sheet scale first")."""
    try:
        import floor_auto
        return not floor_auto.scale_missing(project_id, sheet_id)
    except Exception:  # noqa: BLE001 - not known: the start route still checks
        return True


def _scale_offered(project_id: str, sheet_id: str) -> bool:
    """Whether the start route would set this unscaled sheet's scale itself (main.ensure_verified_scale): the Plan Indexer
    read a printed scale off it. A kept read only, never a vision call, so the panel's Run is offered instead of waiting
    for a scale the run sets on its own."""
    try:
        import scale_labels
        from main import _plan_scale_offer
        offer = _plan_scale_offer(project_id, sheet_id)
        if not offer:
            return False
        return bool(scale_labels.label_upp(offer.get('label') or '')) or bool(
            offer.get('measured_scale') and offer.get('verified') and offer.get('upp'))
    except Exception:  # noqa: BLE001 - not known: Run waits for a scale as before
        return False


class SheetRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    sheet_id: str


def _summary(result: dict) -> dict:
    """What the panel shows for a finished sheet: counts by kind, the totals the model printed, and how many items want a look."""
    items = result.get('items') or []
    counts = {}
    for it in items:
        counts[it.get('label')] = counts.get(it.get('label'), 0) + 1
    audit = result.get('audit') or {}
    return {'object_count': len(items), 'counts': counts, 'review_count': int(result.get('n_review') or sum(
                1 for it in items if (it.get('attrs') or {}).get('review'))),
            **({'model_version': result['model_version']} if result.get('model_version') else {}),
            'duct_lf': audit.get('total_duct_lf'), 'duct_lf_by_system': audit.get('duct_lf_by_sys') or {},
            'flex_lf': audit.get('total_flex_lf'), 'pipe_lf': audit.get('total_pipe_lf'),
            'grille_count': audit.get('n_grd'), 'equipment_count': audit.get('n_equip'),
            'fitting_count': audit.get('n_fit') if audit.get('n_fit') is not None else counts.get('fitting', 0),
            'accessory_count': audit.get('n_acc_riser') if audit.get('n_acc_riser') is not None else counts.get('accessory', 0)}


@router.get('')
def status(project_id: str, request: Request = None, sheet_id: str = Query(...), user=Depends(authorized)):
    """The HVAC model's state for a sheet: disabled | not_started | running | done | failed (+ progress, counts when done)."""
    import time
    if not hosted.configured():
        return {'state': 'disabled', 'sheet_id': sheet_id, 'beta': True, 'message': DISABLED}
    jid, rec = hosted.latest(annotations(project_id), sheet_id, _owner(request, user))
    if not jid:
        scale_set = _scale_set(project_id, sheet_id)
        return {'state': 'not_started', 'sheet_id': sheet_id, 'beta': True, 'scale_set': scale_set,
                'scale_offer': not scale_set and _scale_offered(project_id, sheet_id)}
    pdir = store.PROJECTS_DIR / project_id
    started = float((rec or {}).get('created') or time.time())
    got = hosted.cached(pdir, jid)
    if got is not None:
        return {'state': 'done', 'job_id': jid, 'sheet_id': sheet_id, 'beta': True, 'progress_pct': 100, 'stage_label': 'Complete',
                **_summary(got)}
    try:
        st = hosted.status(jid)
    except hosted.HvacModelError as error:
        if error.status == 404:
            scale_set = _scale_set(project_id, sheet_id)
            return {'state': 'not_started', 'sheet_id': sheet_id, 'beta': True, 'scale_set': scale_set,
                    'scale_offer': not scale_set and _scale_offered(project_id, sheet_id)}
        raise HTTPException(error.status if 400 <= error.status < 600 else 502, str(error)) from error
    raw = str(st.get('status') or 'running')
    out = {'state': 'done' if raw == 'done' else ('failed' if raw == 'failed' else 'running'), 'job_id': jid, 'sheet_id': sheet_id,
           'beta': True, 'elapsed_seconds': max(0, int(time.time() - started)), 'queue_position': st.get('position')}
    for k in ('stage', 'stage_label', 'progress_pct'):
        if st.get(k) is not None:
            out[k] = st[k]
    if out['state'] == 'done':
        from main import _ANN_LOCK, _read_annotations, _write_annotations, project_write_lock
        with project_write_lock(project_id), _ANN_LOCK:
            ann = _read_annotations(project_id)
            if hosted.charged(ann, jid, st, project_id):
                _write_annotations(project_id, ann, server_state=True)
        out.update(_summary(hosted.keep(pdir, jid, st)), progress_pct=100, stage_label='Complete')
    elif out['state'] == 'failed':
        out['message'] = str(st.get('error') or 'The HVAC model could not read this sheet')
    return out


@router.post('/start')
async def start(project_id: str, body: SheetRequest, request: Request, user=Depends(authorized)):
    """Send this one sheet to the HVAC model (a sheet already run comes back at once, and is not charged again)."""
    from pathlib import Path
    from starlette.concurrency import run_in_threadpool
    from agent_runtime import candidates, receipts
    from canvas_export import _parse_key
    from main import _ANN_LOCK, _read_annotations, _write_annotations, ensure_verified_scale, project_write_lock
    if is_read_only(user) or not can_access(project_id, user, 'edit'):
        raise HTTPException(403, 'project editing permission required to run the HVAC model')
    if not hosted.configured():
        return {'state': 'disabled', 'sheet_id': body.sheet_id, 'beta': True, 'message': DISABLED}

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
        raise HTTPException(422, 'Set the sheet scale first; the HVAC model measures in feet.')
    name, page = _parse_key(dep['sheet_id'])
    source = store.PROJECTS_DIR / project_id / 'source' / Path(name).name
    ft_per_in = 144.0 * float(dep['upp'])       # units_per_px is feet per pixel of the 2x canvas: 144 px per inch of the printed sheet
    try:
        started = await run_in_threadpool(lambda: hosted.start(source, page, ft_per_in, project_id=project_id))
    except hosted.HvacModelError as error:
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
    done = str(started.get('status') or 'running') == 'done'
    return {'state': 'done' if done else 'running', 'job_id': started['id'], 'sheet_id': dep['sheet_id'], 'beta': True,
            'stage_label': 'Complete' if done else 'Starting the model', 'progress_pct': 100 if done else 5, 'elapsed_seconds': 0}


def _origin_extra(row: dict) -> dict:
    keep = {k: row[k] for k in ('size', 'tag', 'cfm', 'length_model_ft', 'sheet_metal_sf') if k in row}
    return {'hvac': {'confidence': round(float(row.get('confidence') or 0), 3), 'review': bool(row.get('review')),
                     **({'review_note': row['review_note']} if row.get('review_note') else {}), **keep}}


@router.get('/artifact')
async def download_artifact(project_id: str, request: Request, sheet_id: str = Query(...),
                            kind: str = Query(..., pattern='^(pdf|csv)$'), user=Depends(authorized)):
    """Optional download of the HVAC job's vector overlay PDF (overlay_by_size.pdf) or bid sheet CSV (bidsheet.csv)."""
    from starlette.concurrency import run_in_threadpool
    if not hosted.configured():
        raise HTTPException(404, DISABLED)
    jid, _rec = hosted.latest(annotations(project_id), sheet_id, _owner(request, user))
    if not jid:
        raise HTTPException(404, 'Run the HVAC model on this sheet first.')
    try:
        body, media, fname = await run_in_threadpool(lambda: hosted.artifact(jid, kind))
    except hosted.HvacModelError as error:
        raise HTTPException(error.status if 400 <= error.status < 600 else 502, str(error)) from error
    return Response(content=body, media_type=media, headers={'Content-Disposition': f'attachment; filename="{fname}"'})


@router.post('/propose')
async def propose(project_id: str, body: SheetRequest, request: Request, user=Depends(authorized)):
    """Put the finished sheet's ducts, flex, piping, grilles and equipment on it as Suggested shapes under mechanical conditions."""
    from types import SimpleNamespace
    from starlette.concurrency import run_in_threadpool
    from starlette.datastructures import Headers
    import agent_tokens
    import config as _cfg
    from agent_runtime import candidates, receipts
    from deps import AGENT_TOKEN_HEADER
    import main
    if is_read_only(user) or not can_access(project_id, user, 'edit'):
        raise HTTPException(403, 'project editing permission required to add the HVAC model\'s results')
    if not hosted.configured():
        return {'ok': False, 'status': 'disabled', 'sheet_id': body.sheet_id, 'proposed_count': 0, 'message': DISABLED}
    pdir = store.PROJECTS_DIR / project_id
    jid, rec = hosted.latest(annotations(project_id), body.sheet_id, _owner(request, user))
    if not jid:
        raise HTTPException(422, 'Find ducts on this sheet first.')
    result = hosted.cached(pdir, jid)
    if result is None:
        try:
            st = await run_in_threadpool(hosted.status, jid)
        except hosted.HvacModelError as error:
            raise HTTPException(error.status if 400 <= error.status < 600 else 502, str(error)) from error
        if st.get('status') != 'done':
            raise HTTPException(409, 'The HVAC model has not finished this sheet yet.')
        result = hosted.keep(pdir, jid, st)
    try:
        built = hosted.rows(result)
    except hosted.HvacModelError as error:
        raise HTTPException(error.status, str(error)) from error
    skipped = built['skipped']
    if not built['runs'] and not built['markers']:
        return {'ok': True, 'status': 'none_proposed', 'sheet_id': body.sheet_id, 'proposed_count': 0, 'review_count': 0,
                'message': 'The HVAC model found no ductwork or equipment to add on this sheet.'}

    who = (user or {}).get('name') or ''
    uid = (user or {}).get('user_id') or None
    if not uid and who not in _cfg.ROSTER:
        who = next(iter(_cfg.ROSTER), 'Michael')
    tok = agent_tokens.mint_turn(who, sheets=[body.sheet_id], user_id=uid)
    hdrs = dict(request.headers)
    hdrs[AGENT_TOKEN_HEADER.lower()] = tok
    # the request the writes run as: the person's own agent token, and NO session cookie (current_user reads a cookie before the token,
    # so it would answer the person and the agent-only write seam would refuse them)
    scoped = SimpleNamespace(headers=Headers(hdrs), state=getattr(request, 'state', SimpleNamespace()), cookies={},
                             url=getattr(request, 'url', None), client=getattr(request, 'client', None))
    try:
        u = main._require_agent(scoped)
        owner = receipts.owner(scoped, u)
        output = {'sheet': rec['sheet_id'], 'engine': 'hvac', 'runs': built['runs'], 'markers': built['markers']}

        def publish():
            with main.project_write_lock(project_id), main._ANN_LOCK:
                ann = main._read_annotations(project_id)
                try:
                    compact = candidates.register(project_id, ann, output, 'hvac_model', owner, rec['before'], main._candidate_metrics)
                except HTTPException as error:
                    if error.status_code == 409:
                        raise HTTPException(409, 'The sheet changed (scale, source or sheet settings) after the HVAC model started; '
                                                 'run it again.') from error
                    raise
                main._write_annotations(project_id, ann, server_state=True)
            return compact

        compact = await run_in_threadpool(publish)
        placed = [r for r in (compact.get('runs') or []) + (compact.get('markers') or []) if r.get('candidate_id') and not r.get('withheld_reason')]
        withheld = [r for r in (compact.get('runs') or []) + (compact.get('markers') or []) if r.get('withheld_reason')]
        by_cond_key: dict = {}
        for r in placed:
            name = r.get('condition_name') or hosted.CONDITIONS[r['condition']][0]
            measure = r.get('measure_kind') or hosted.CONDITIONS[r['condition']][1]
            by_cond_key.setdefault((name, measure), []).append(r)
        proposed, failed, review, by_condition = 0, [], 0, {}
        for (name, measure), group in by_cond_key.items():
            try:
                made = await run_in_threadpool(main._add_condition_for, project_id,
                                               main.AddConditionBody(tag=name, trade='mechanical', measure_kind=measure), u)
            except HTTPException as error:
                failed.append({'condition': name, 'why': str(error.detail)[:160]})
                continue
            cid = made['condition_id']
            cond_pkg = next((c.get('work_package_id') for c in annotations(project_id).get('conditions') or [] if c.get('id') == cid), None)
            n_ok = 0
            for at in range(0, len(group), main._MAX_AGENT_SHAPES):
                batch = group[at:at + main._MAX_AGENT_SHAPES]
                kept = await _propose_batch(project_id, batch, cid, cond_pkg, scoped, u, owner)
                n_ok += len(kept)
                review += sum(1 for r in batch if r['candidate_id'] in kept and r.get('review'))
            proposed += n_ok
            if n_ok:
                by_condition[name] = n_ok
    finally:
        agent_tokens.revoke_turn(tok)
    parts = []
    if proposed:
        parts.append(f'Added {proposed} suggested items to the sheet.')
    if review:
        parts.append(f'{review} of them are marked "check".')
    if skipped:
        parts.append('Not added: ' + ', '.join(f'{n} {hosted.NOT_PLACED[k]}' for k, n in skipped.items()) + '.')
    return {'ok': proposed > 0 or not failed, 'status': 'done' if proposed else 'none_proposed', 'sheet_id': body.sheet_id,
            'proposed_count': proposed, 'review_count': review, 'by_condition': by_condition, 'not_added': skipped,
            'withheld_count': len(withheld), 'failed': failed, 'message': ' '.join(parts) or 'Nothing new was added; these are already on the sheet.'}


async def _propose_batch(project_id, batch, condition_id, package, request, u, owner) -> set:
    """One batch of candidate rows under one condition through the standard Suggested path; returns the candidate ids that landed. Refused as a whole, it is tried one by one."""
    import main
    from agent_runtime import candidates, receipts

    async def one(rows):
        ids = sorted(r['candidate_id'] for r in rows)
        by_id = {r['candidate_id']: r for r in rows}
        payload = {'candidate_ids': ids, 'condition_id': condition_id}
        return await main._append_agent_shapes(
            project_id, [], request, u, operation_payload=payload, operation_id_override='candop_' + receipts.digest(payload)[:48],
            origin_extra=[_origin_extra(by_id[i]) for i in ids],
            prepare=lambda ann: candidates.resolve(project_id, ann, ids, condition_id, owner, main._candidate_metrics,
                                                   suite_packages=frozenset({package} if package else ())))
    try:
        return set((await one(batch)).get('candidate_ids') or [])
    except HTTPException:
        pass
    kept = set()
    for r in batch:
        try:
            kept |= set((await one([r])).get('candidate_ids') or [])
        except HTTPException:
            continue
    return kept
