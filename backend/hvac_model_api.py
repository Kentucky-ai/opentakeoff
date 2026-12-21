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
import hvac_review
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


HELD = "held until this sheet's scale is confirmed"
_UNCONFIRMED = 'Physical calibration needs confirmation'


def _sheet_record(ann: dict, sheet_id: str) -> dict | None:
    from canvas_export import _parse_key
    return next((s for s in ann.get('sheets') or [] if isinstance(s, dict) and isinstance(s.get('sheet_id'), str)
                 and _parse_key(s['sheet_id']) == _parse_key(sheet_id)), None)


def _sheet_basis(sheet: dict | None) -> str:
    """The sheet's settings apart from who set or confirmed its scale (scale_origin): what a held run's scale confirmation
    may change without the model's answer going stale."""
    from agent_runtime.receipts import digest
    return digest({k: v for k, v in (sheet or {}).items() if k != 'scale_origin'})


def _held(project_id: str, rec: dict, ann: dict | None = None) -> dict:
    """The runs an earlier Add to sheet held back because the sheet's scale was not confirmed (final-walk QA, M-106: the
    counts landed, the 105 duct runs were held, and once the scale was confirmed nothing offered them again). Ready once
    the scale the run measured at is confirmed; a scale changed since needs the sheet run again."""
    held = rec.get('held') or {}
    n = int(held.get('count') or 0)
    if not n:
        return {'held_count': 0}
    from agent_runtime.calibration import context as calibration_context
    then = (rec.get('before') or {}).get(rec.get('sheet_id')) or next(iter((rec.get('before') or {}).values()), {})
    sheet = _sheet_record(ann if ann is not None else annotations(project_id), rec.get('sheet_id') or '') or {}
    confirmed = calibration_context(sheet).get('confirmation') == 'confirmed'
    same = bool(sheet.get('units_per_px')) and sheet.get('units_per_px') == then.get('upp')
    return {'held_count': n, 'held_pipe': bool(held.get('pipe')), 'held_ready': confirmed and same,
            'held_rerun': confirmed and not same}


def _confirmed_since(project_id: str, ann: dict, rec: dict) -> dict | None:
    """The run's dependency snapshot brought up to date when the only change since the run is its scale being confirmed
    (the same scale, source, page and sheet settings): what the model read is unchanged, so the runs it held for that
    confirmation can be added without a new paid run. None for any other change (propose refuses those as before)."""
    from agent_runtime import candidates
    before = rec.get('before') or {}
    try:
        now = candidates.snapshot(project_id, rec['sheet_id'], ann)
    except HTTPException:
        return None
    then = before.get(now['sheet_id'])
    if not then or then == now:
        return None
    changed = {k for k in set(then) | set(now) if k not in ('sheet_hash', 'calibration') and then.get(k) != now.get(k)}
    cal_then, cal_now = then.get('calibration') or {}, now.get('calibration') or {}
    if (changed or cal_then.get('confirmation') != 'unconfirmed' or cal_now.get('confirmation') != 'confirmed'
            or cal_then.get('support') != 'uniform_sheet' or cal_now.get('support') != 'uniform_sheet'):
        return None
    if rec.get('sheet_basis') and rec['sheet_basis'] != _sheet_basis(_sheet_record(ann, now['sheet_id'])):
        return None
    return {**before, now['sheet_id']: now}


CARD_KIND = {'grille': 'grilles', 'equipment': 'equipment', 'fitting': 'fittings', 'accessory': 'accessories'}


def kind_counts(rows) -> dict:
    """Rows by the card's words: runs (duct, flex and pipe), grilles, equipment, fittings and accessories, with the total.
    The card and the Add to sheet toast both count with this, so they say the same numbers (live test 2026-12-15: the card
    said the model's printed totals while the toast counted the shapes it placed)."""
    out = {'runs': 0, 'grilles': 0, 'equipment': 0, 'fittings': 0, 'accessories': 0}
    for r in rows:
        out[CARD_KIND.get(r.get('condition'), 'runs')] += 1
    out['total'] = sum(out.values())
    return out


def _charge(rec: dict) -> dict:
    """What the platform billed the job (charged_usd: 0 for a free sheet), for the card's cost line; {} when not known."""
    usd = (rec or {}).get('charged_usd')
    return {'charged_usd': float(usd)} if isinstance(usd, (int, float)) else {}


def _quantity_checks(result, built):
    """Price checks are independent from an object's confidence or review label."""
    checks = {}
    audit = result.get('audit') or {}
    if built is not None:
        checks['unsized_runs'] = sum(1 for r in built['runs']
                                     if r['condition'] in hosted.SIZED_KINDS and not r.get('size'))
        checks['skipped_items'] = sum(built['skipped'].values())
        for group, kinds, total in (
            ('duct', hosted.SIZED_KINDS - {'pipe'}, 'total_duct_lf'),
            ('pipe', {'pipe'}, 'total_pipe_lf'),
            ('flex', {'flex_duct'}, 'total_flex_lf'),
        ):
            relevant = [r for r in built['runs'] if r['condition'] in kinds]
            expected = audit.get(total)
            lengths = [hosted.sheet_lf(r) for r in relevant]
            if group == 'flex':
                bom = (audit.get('hvac_bom_totals') or {}).get('total_flex_duct_lf')
                if result.get('flex_paths_invalid'):
                    checks['flex_paths_invalid'] = True
                    for row in relevant:
                        row.setdefault('estimate_checks', []).append('invalid_curve')
                elif result.get('flex_paths'):
                    checks['flex_paths'] = result['flex_paths']
                if (isinstance(bom, (int, float)) and isinstance(expected, (int, float))
                        and abs(bom - expected) > max(0.1, 0.01 * expected)):
                    checks['flex_material_difference'] = {'bom': bom, 'model': expected}
                    for row in relevant:
                        row.setdefault('estimate_checks', []).append('flex_material')
            if not isinstance(expected, (int, float)) or any(n is None for n in lengths):
                continue
            measured = round(sum(lengths), 2)
            if abs(measured - expected) > max(0.1, 0.01 * expected):
                checks.setdefault('length_differences', {})[group] = {'model': expected, 'drawing': measured}
                for row in relevant:
                    row.setdefault('estimate_checks', []).append('length_mismatch')
        checks['estimate_check_count'] = sum(bool(r.get('estimate_checks')) for r in built['runs'])
    return checks


def _schedule_review(project_dir, rec, built):
    from agent_runtime import candidates
    sheet = rec['sheet_id']
    then = rec['before'].get(sheet) or {}
    try:
        now = candidates.snapshot(project_dir.name, sheet, annotations(project_dir.name))
        if any(now.get(k) != then.get(k) for k in ('source_hash', 'page', 'rotation', 'upp', 'manifest_hash')):
            return {'state': 'stale', 'issues': []}
        import hvac_cad
        review, record = hvac_review.index_review(built, project_dir, rec)
        if review["state"] != "indexer_required":
            hvac_cad.enrich(project_dir, sheet, then, built, review, record)
        return review
    except (HTTPException, KeyError, OSError, ValueError, TypeError, AttributeError):
        # An unavailable index must not prevent the independent model job from opening.
        return {'state': 'unavailable', 'issues': []}


def _review(project_dir, rec, result, built):
    review = _schedule_review(project_dir, rec, built) if rec and built is not None else None
    checks = _quantity_checks(result, built)
    if review is not None:
        checks['review_plan'] = hvac_review.review_areas(built, result.get('audit') or {}, checks, review)
        issues = review.pop('issues')
        checks['schedule_review'] = {**review, 'total': len(issues), 'issues': issues[:10]}
    return checks


def _summary(result: dict, project_dir=None, rec=None) -> dict:
    """What the panel shows for a finished sheet: counts by kind, the totals the model printed, and how many items want a look."""
    items = result.get('items') or []
    counts = {}
    for it in items:
        counts[it.get('label')] = counts.get(it.get('label'), 0) + 1
    audit = result.get('audit') or {}
    flex = audit.get('total_flex_lf')
    try:
        built = hosted.rows(result)
    except hosted.HvacModelError:
        built, to_add = None, None
    flex_rows = [r for r in built['runs'] if r['condition'] == 'flex_duct'] if built else []
    on_sheet = [hosted.sheet_lf(r) for r in flex_rows]
    if flex_rows and all(v is not None for v in on_sheet):
        # what the Flex duct condition carries: each flex run's shape, measured as the sheet measures it (retest 2026-12-16:
        # the card said "39 ft flex" from the model's printed total, the condition 33.69 LF)
        flex = round(sum(on_sheet), 2)
    elif flex is None:
        # an answer whose audit has no flex total: the flex runs' own lengths, so the card says how much of the estimate's
        # duct LF is flex (live test 2026-12-15: "416 ft" on the card, 450 LF on the estimate)
        runs = [float(it['length_ft']) for it in items if it.get('label') == 'flex_duct' and isinstance(it.get('length_ft'), (int, float))]
        flex = round(sum(runs), 1) if runs else None
    checks = _review(project_dir, rec, result, built)
    to_add = kind_counts(built['runs'] + built['markers']) if built else None
    object_count = len(items)
    duct_lf = audit.get('total_duct_lf')
    by_system = audit.get('duct_lf_by_sys') or {}
    if built and checks.get('schedule_review', {}).get('cad', {}).get('traced'):
        checks['raw_object_count'] = object_count
        object_count = to_add['total']
        counts = {}
        for row in built['runs'] + built['markers']:
            kind = row['condition']
            counts[kind] = counts.get(kind, 0) + 1
        rigid = [r for r in built['runs'] if r['condition'] in hosted.SIZED_KINDS - {'pipe'}]
        if all(hosted.sheet_lf(r) is not None for r in rigid):
            checks['raw_duct_lf'] = duct_lf
            duct_lf = round(sum(hosted.sheet_lf(r) for r in rigid), 2)
            by_system = {}
            for row in rigid:
                name = {'supply_duct': 'SA', 'return_duct': 'RA', 'outside_air_duct': 'OA', 'exhaust_duct': 'EA_KEX'}.get(row['condition'], 'OTHER')
                by_system[name] = by_system.get(name, 0) + hosted.sheet_lf(row)
            by_system = {k: round(v, 2) for k, v in by_system.items()}
    # the items to check, counted on the rows Add to sheet places, as its toast counts them (retest 2026-12-16: the card
    # said "15 to check", the toast "18": the model's own n_review leaves out the low-confidence and unsized ones)
    review = sum(1 for r in built['runs'] + built['markers'] if r.get('review')) if built else int(result.get('n_review') or sum(
        1 for it in items if (it.get('attrs') or {}).get('review')))
    return {**checks, **({'items_by_kind': to_add} if to_add else {}),'object_count': object_count, 'counts': counts, 'review_count': review,
            **({'model_version': result['model_version']} if result.get('model_version') else {}),
            'duct_lf': duct_lf, 'duct_lf_by_system': by_system,
            'flex_lf': flex, 'pipe_lf': audit.get('total_pipe_lf'),
            'grille_count': audit.get('n_grd'), 'equipment_count': audit.get('n_equip'),
            'fitting_count': audit.get('n_fit') if audit.get('n_fit') is not None else counts.get('fitting', 0),
            'accessory_count': audit.get('n_acc_riser') if audit.get('n_acc_riser') is not None else counts.get('accessory', 0)}


@router.get('/review')
def review_issues(project_id: str, request: Request, sheet_id: str = Query(...),
                  offset: int = Query(0, ge=0), limit: int = Query(10, ge=1, le=20),
                  user=Depends(authorized)):
    """Re-read saved evidence for the current person's job. No model call or project writes."""
    import plan_reading
    plan_reading.require()
    ann = annotations(project_id)
    owner = _owner(request, user)
    if not owner or not hosted.configured():
        raise HTTPException(403, 'HVAC results are unavailable.')
    if user.get('role') == 'agent':
        # A personal turn token can inspect jobs started on its own seat in the panel.
        # Shared tokens cannot borrow a person's result or submit new jobs.
        ann = {hosted.JOBS_KEY: {key: {**job, 'owner': job.get('review_owner') or job.get('owner')}
                                 for key, job in (ann.get(hosted.JOBS_KEY) or {}).items()}}
    jid, rec = hosted.latest(ann, sheet_id, owner)
    pdir = store.PROJECTS_DIR / project_id
    result = hosted.cached(pdir, jid) if jid else None
    if result is None:
        raise HTTPException(404, 'Open a finished HVAC result on this sheet first.')
    try:
        built = hosted.rows(result)
    except hosted.HvacModelError as error:
        raise HTTPException(error.status, str(error)) from error
    review = _schedule_review(pdir, rec, built)
    checks = _quantity_checks(result, built)
    plan = hvac_review.review_areas(built, result.get('audit') or {}, checks, review)
    issues = review.pop('issues')
    return {**review, **checks, 'review_plan': plan, 'sheet_id': sheet_id, 'job_id': jid, 'total': len(issues),
            'offset': offset, 'issues': issues[offset:offset + limit],
            'next_offset': offset + limit if offset + limit < len(issues) else None}


def _sheet_has_hvac_shapes(ann: dict, sheet_id: str) -> bool:
    """True when at least one HVAC model shape is still present on this sheet."""
    from canvas_export import _parse_key
    want = _parse_key(sheet_id or "")
    for s in ann.get("shapes") or []:
        if not isinstance(s, dict) or _parse_key(s.get("sheet_id") or "") != want:
            continue
        origin = s.get("origin") or {}
        if origin.get("hvac") or (origin.get("sweep") or {}).get("method") == "hvac_model":
            return True
    return False


def _clear_deleted_hvac_receipts(ann: dict, sheet_id: str) -> None:
    """When all HVAC shapes on a sheet were deleted, prune dead candop_ receipts whose shapes are gone so re-adding works."""
    from agent_runtime import receipts
    if _sheet_has_hvac_shapes(ann, sheet_id):
        return
    live_ids = {s.get("id") for s in ann.get("shapes") or [] if isinstance(s, dict)}
    store_r = ann.get(receipts.KEY)
    if isinstance(store_r, dict):
        for rk in list(store_r):
            rv = store_r.get(rk)
            if not isinstance(rv, dict):
                continue
            r_shapes = {sid for sid in ((rv.get("result") or {}).get("shape_ids") or []) if sid}
            if r_shapes and not (r_shapes & live_ids):
                store_r.pop(rk, None)


@router.get('')
def status(project_id: str, request: Request = None, sheet_id: str = Query(...), user=Depends(authorized)):
    """The HVAC model's state for a sheet: disabled | not_started | running | done | failed (+ progress, counts when done)."""
    import time
    if not hosted.configured():
        return {'state': 'disabled', 'sheet_id': sheet_id, 'beta': True, 'message': DISABLED}
    ann_now = annotations(project_id)
    jid, rec = hosted.latest(ann_now, sheet_id, _owner(request, user))
    if not jid:
        scale_set = _scale_set(project_id, sheet_id)
        return {'state': 'not_started', 'sheet_id': sheet_id, 'beta': True, 'scale_set': scale_set,
                'scale_offer': not scale_set and _scale_offered(project_id, sheet_id)}
    pdir = store.PROJECTS_DIR / project_id
    started = float((rec or {}).get('created') or time.time())
    got = hosted.cached(pdir, jid)
    if got is not None:
        sheet_ref = rec.get('sheet_id') or sheet_id
        return {'state': 'done', 'job_id': jid, 'sheet_id': sheet_id, 'beta': True, 'progress_pct': 100, 'stage_label': 'Complete',
                **_summary(got, pdir, rec), 'outputs': _outputs(project_id, sheet_ref),
                'added': bool(rec.get('added')) and _sheet_has_hvac_shapes(ann_now, sheet_ref),
                **_charge(rec), **_held(project_id, rec)}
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
        out.update(_summary(hosted.keep(pdir, jid, st), pdir, rec), progress_pct=100, stage_label='Complete', **_charge(
                       {'charged_usd': st['charged_usd']} if isinstance(st.get('charged_usd'), (int, float)) else rec or {}),
                   outputs=_outputs(project_id, rec.get('sheet_id') or sheet_id),
                   added=bool((rec or {}).get('added')) and _sheet_has_hvac_shapes(ann_now, (rec or {}).get('sheet_id') or sheet_id),
                   **_held(project_id, rec or {}))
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

    done = str(started.get('status') or 'running') == 'done'

    def _remember():
        with project_write_lock(project_id), _ANN_LOCK:
            ann = _read_annotations(project_id)
            hosted.remember(ann, started['id'], dep['sheet_id'], owner_id, before)
            if user.get('role') != 'agent' and (user.get('user_id') or user.get('name')):
                seat = {'on_behalf_of_id': user.get('user_id'), 'on_behalf_of': user.get('name')}
                ann[hosted.JOBS_KEY][started['id']]['review_owner'] = receipts.owner(request, seat)
            ann[hosted.JOBS_KEY][started['id']]['sheet_basis'] = _sheet_basis(_sheet_record(ann, dep['sheet_id']))
            if done and 'charged_usd' in started:
                # hosted.start logged this charge (or the sheet was a repeat, not charged): status polls never log it again
                ann[hosted.JOBS_KEY][started['id']]['charged_usd'] = float(started.get('charged_usd') or 0.0)
            _write_annotations(project_id, ann, server_state=True)
            return bool(ann[hosted.JOBS_KEY][started['id']].get('added')) and _sheet_has_hvac_shapes(ann, dep['sheet_id'])

    added = await run_in_threadpool(_remember)
    if done:
        # the platform waited the model out (or the sheet was run before): the answer is final now, so it carries the same
        # totals a status poll would (live 2026-12-14: the card read "0 ft of duct, 0 grilles, 0 equipment" until reopened,
        # this answer had no summary and a done card never polls)
        pdir = store.PROJECTS_DIR / project_id

        def _finished():
            got = hosted.cached(pdir, started['id'])
            if got is not None:
                return got
            st = started if isinstance(started.get('items'), list) else hosted.status(started['id'])
            return hosted.keep(pdir, started['id'], st) if str(st.get('status') or 'done') == 'done' else None

        try:
            got = await run_in_threadpool(_finished)
        except hosted.HvacModelError:
            got = None          # the next status poll reads it
        if got is not None:
            return {'state': 'done', 'job_id': started['id'], 'sheet_id': dep['sheet_id'], 'beta': True, 'stage_label': 'Complete',
                    'progress_pct': 100, 'elapsed_seconds': 0, **(await run_in_threadpool(_summary, got, pdir, {'before': before, 'sheet_id': dep['sheet_id']})), 'outputs': _outputs(project_id, dep['sheet_id']),
                    'added': added, 'reused': bool(started.get('deduplicated')), **_charge(started)}
    return {'state': 'running', 'job_id': started['id'], 'sheet_id': dep['sheet_id'], 'beta': True,
            'stage_label': 'Starting the model', 'progress_pct': 5, 'elapsed_seconds': 0}


def _origin_extra(row: dict) -> dict:
    keep = {k: row[k] for k in ('size', 'tag', 'cfm', 'length_model_ft', 'length_factor', 'sheet_metal_sf', 'outline_norm',
                                'schedule', 'legend', 'service', 'estimate_checks', 'cad') if k in row}
    return {'hvac': {'confidence': round(float(row.get('confidence') or 0), 3), 'review': bool(row.get('review')),
                     **({'review_note': row['review_note']} if row.get('review_note') else {}), **keep},
            # a fitting, grille, damper or unit is drawn as its box (the canvas's model-box count), not a pin on its centre
            **({'sweep': {'method': 'hvac_model', 'box_norm': row['box_norm']}} if row.get('box_norm') else {})}


@router.get('/artifact')
async def download_artifact(project_id: str, request: Request, sheet_id: str = Query(...),
                            kind: str = Query(..., pattern='^(pdf|csv)$'), user=Depends(authorized)):
    """The HVAC job's overlay PDF (overlay_by_size.pdf) or bid sheet CSV (bidsheet.csv): the model's own when the platform
    kept it, else made here from the job's kept answer (hvac_outputs), so a finished run always has both (live 2026-12-14:
    both buttons answered 404 "the PDF output is not available for this HVAC job")."""
    from starlette.concurrency import run_in_threadpool
    if not hosted.configured():
        raise HTTPException(404, DISABLED)
    ann = annotations(project_id)
    jid, rec = hosted.latest(ann, sheet_id, _owner(request, user))
    if not jid:
        raise HTTPException(404, 'Run the HVAC model on this sheet first.')
    note = _scale_note(ann, rec)
    if note:
        # final-walk QA (M-106): the model's own outputs print its lengths at the scale it was sent, with no word that nobody
        # confirmed it; the ones made here hold the lengths and say why
        body, media, fname = await run_in_threadpool(_local_artifact, project_id, jid, rec, kind, note)
        return Response(content=body, media_type=media, headers={'Content-Disposition': f'attachment; filename="{fname}"'})
    try:
        body, media, fname = await run_in_threadpool(lambda: hosted.artifact(jid, kind))
    except hosted.HvacModelError as error:
        if error.status != 404 and error.status < 500:
            raise HTTPException(error.status if 400 <= error.status < 600 else 502, str(error)) from error
        body, media, fname = await run_in_threadpool(_local_artifact, project_id, jid, rec, kind)
    return Response(content=body, media_type=media, headers={'Content-Disposition': f'attachment; filename="{fname}"'})


def _kept_result(project_id: str, jid: str) -> dict:
    """The finished job's kept answer (read from the service once when it is not kept yet)."""
    pdir = store.PROJECTS_DIR / project_id
    result = hosted.cached(pdir, jid)
    if result is not None:
        return result
    try:
        st = hosted.status(jid)
    except hosted.HvacModelError as error:
        raise HTTPException(error.status if 400 <= error.status < 600 else 502, str(error)) from error
    if st.get('status') != 'done':
        raise HTTPException(409, 'The HVAC model has not finished this sheet yet.')
    return hosted.keep(pdir, jid, st)


def _source_page(project_id: str, sheet_id: str):
    from pathlib import Path
    from canvas_export import _parse_key
    name, page = _parse_key(sheet_id)
    return store.PROJECTS_DIR / project_id / 'source' / Path(name).name, page


SCALE_UNCONFIRMED = "Scale unconfirmed: lengths held until this sheet's scale is confirmed"
SCALE_CHANGED = "Scale changed since this run: lengths held; run the sheet again"


def _scale_note(ann: dict, rec: dict | None) -> str:
    """Why the job's lengths are not to be printed as they are: the sheet's scale is not confirmed, or it is not the scale
    the run measured at any more. "" when the scale the run used is the sheet's, confirmed (or recorded before scales were)."""
    from agent_runtime.calibration import context as calibration_context
    rec = rec or {}
    sheet = _sheet_record(ann, rec.get('sheet_id') or '')
    if sheet is None:
        return ''
    then = (rec.get('before') or {}).get(rec.get('sheet_id')) or next(iter((rec.get('before') or {}).values()), {})
    if then.get('upp') and sheet.get('units_per_px') != then.get('upp'):
        return SCALE_CHANGED
    return SCALE_UNCONFIRMED if calibration_context(sheet).get('confirmation') == 'unconfirmed' else ''


def _local_artifact(project_id: str, jid: str, rec: dict | None, kind: str, scale_note: str = '') -> tuple[bytes, str, str]:
    import hvac_outputs
    result = _kept_result(project_id, jid)
    media, fname = hosted.ARTIFACT_MEDIA[kind]
    try:
        if kind == 'csv':
            return hvac_outputs.bid_csv(result, scale_note), media, fname
        source, page = _source_page(project_id, (rec or {}).get('sheet_id') or '')
        return hvac_outputs.overlay_pdf(result, source, page, scale_note), media, fname
    except hosted.HvacModelError as error:
        raise HTTPException(error.status, str(error)) from error
    except (FileNotFoundError, IndexError) as error:
        raise HTTPException(404, 'The source sheet for this HVAC run is not in the project any more.') from error


def _outputs(project_id: str, sheet_id: str) -> dict:
    """Which downloads a finished sheet offers: the CSV always, the overlay PDF while the sheet's source file is here."""
    try:
        source, _page = _source_page(project_id, sheet_id)
        pdf = source.is_file()
    except Exception:  # noqa: BLE001 - an unreadable sheet key offers no overlay
        pdf = False
    return {'csv': True, 'pdf': pdf}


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
    await run_in_threadpool(_review, pdir, rec, result, built)
    skipped = built['skipped']
    if not built['runs'] and not built['markers']:
        return {'ok': True, 'status': 'none_proposed', 'sheet_id': body.sheet_id, 'proposed_count': 0, 'review_count': 0, 'added': False,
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
                _clear_deleted_hvac_receipts(ann, rec['sheet_id'])
                if not _sheet_has_hvac_shapes(ann, rec['sheet_id']):
                    job_rec = (ann.get(hosted.JOBS_KEY) or {}).get(jid)
                    if isinstance(job_rec, dict):
                        job_rec.pop('added', None)
                before = rec['before']
                fresh = _confirmed_since(project_id, ann, rec)
                if fresh is not None:
                    before = fresh
                    job = (ann.get(hosted.JOBS_KEY) or {}).get(jid)
                    if job is not None:
                        job['before'] = fresh
                try:
                    compact = candidates.register(project_id, ann, output, 'hvac_model', owner, before, main._candidate_metrics)
                except HTTPException as error:
                    if error.status_code == 409:
                        raise HTTPException(409, 'The sheet changed (scale, source or sheet settings) after the HVAC model started; '
                                                 'run it again.') from error
                    raise
                main._write_annotations(project_id, ann, server_state=True)
            return compact

        compact = await run_in_threadpool(publish)
        placed = [r for r in (compact.get('runs') or []) + (compact.get('markers') or []) if r.get('candidate_id') and not r.get('withheld_reason')]
        landed: list = []
        withheld = [r for r in (compact.get('runs') or []) + (compact.get('markers') or []) if r.get('withheld_reason')]
        by_cond_key: dict = {}
        for r in placed:
            name = r.get('condition_name') or hosted.CONDITIONS[r['condition']][0]
            measure = r.get('measure_kind') or hosted.CONDITIONS[r['condition']][1]
            by_cond_key.setdefault((name, measure), []).append(r)
        not_added = dict(skipped)

        def note(why: str, n: int = 1) -> None:
            not_added[why] = not_added.get(why, 0) + n

        held = [r for r in withheld if str(r['withheld_reason']).startswith(_UNCONFIRMED)]
        held_ids = {id(r) for r in held}
        for r in withheld:
            note(HELD if id(r) in held_ids else _why(r['withheld_reason']))
        proposed, failed, review, by_condition = 0, [], 0, {}
        new_conditions: set = set()     # the conditions this add made (the toast says how many, not the canvas's arrival notice)
        for (name, measure), group in by_cond_key.items():
            try:
                made = await run_in_threadpool(main._add_condition_for, project_id,
                                               main.AddConditionBody(tag=name, trade='mechanical', measure_kind=measure), u)
            except HTTPException as error:
                failed.append({'condition': name, 'why': str(error.detail)[:160]})
                note(f'its condition {name} could not be made', len(group))
                continue
            cid = made['condition_id']
            if not made.get('already'):
                new_conditions.add(cid)
            cond_pkg = next((c.get('work_package_id') for c in annotations(project_id).get('conditions') or [] if c.get('id') == cid), None)
            n_ok = 0
            for at in range(0, len(group), main._MAX_AGENT_SHAPES):
                batch = group[at:at + main._MAX_AGENT_SHAPES]
                kept, refused = await _propose_batch(project_id, batch, cid, cond_pkg, scoped, u, owner)
                for why in refused.values():
                    note(why)
                n_ok += len(kept)
                landed += [r for r in batch if r['candidate_id'] in kept]
                review += sum(1 for r in batch if r['candidate_id'] in kept and r.get('review'))
            proposed += n_ok
            if n_ok:
                by_condition[name] = n_ok
    finally:
        agent_tokens.revoke_turn(tok)
    held_now = {'count': len(held), 'pipe': any(r.get('condition') == 'pipe' for r in held)}
    if new_conditions:
        await run_in_threadpool(_mark_card_made, project_id, new_conditions)
    if not failed:
        await run_in_threadpool(_mark_added, project_id, jid, held_now, {r['candidate_id'] for r in landed})
    parts = []
    if proposed:
        parts.append(f'Added {proposed} suggested items to the sheet.')
    if review:
        parts.append(f'{review} of them are marked "check".')
    not_added_count = sum(not_added.values())
    if not_added_count and (proposed or set(not_added) - {ALREADY}):
        parts.append(f'Not added: {not_added_count} ('
                     + '; '.join(f'{n} {why}' for why, n in sorted(not_added.items(), key=lambda kv: -kv[1])) + ').')
    return {'ok': proposed > 0 or not failed, 'status': 'done' if proposed else 'none_proposed', 'sheet_id': body.sheet_id,
            'proposed_count': proposed, 'review_count': review, 'by_condition': by_condition, 'by_kind': kind_counts(landed),
            'conditions_count': len(by_condition), 'new_conditions_count': len(new_conditions), 'not_added': not_added,
            'not_added_count': not_added_count,
            'withheld_count': len(withheld), 'held_count': len(held), 'failed': failed, 'added': not failed, 'message': ' '.join(parts) or 'Nothing new was added; these are already on the sheet.'}


def _mark_card_made(project_id: str, condition_ids) -> None:
    """The conditions this card's add made are the HVAC model's, not the Assistant's (the add runs under the person's agent
    token, which stamps created_via "assistant"): dismissing their suggestions never offers to remove "conditions the
    Assistant made" to someone who never used it (retest 2026-12-16)."""
    from main import _ANN_LOCK, _read_annotations, _write_annotations, project_write_lock
    want = set(condition_ids or ())
    with project_write_lock(project_id), _ANN_LOCK:
        ann = _read_annotations(project_id)
        hit = [c for c in ann.get('conditions') or [] if isinstance(c, dict) and c.get('id') in want and c.get('created_via') == 'assistant']
        for c in hit:
            c['created_via'] = 'hvac_model'
        if hit:
            _write_annotations(project_id, ann, server_state=True)


def _mark_added(project_id: str, jid: str, held: dict | None = None, expected=None) -> None:
    """This job's results are on the sheet: the card's Add to sheet reads "Added to sheet" from now on, also after reopening,
    except for the runs held back for the scale's confirmation (``held``), which the card offers once it is confirmed."""
    import time
    from main import _ANN_LOCK, _read_annotations, _write_annotations, project_write_lock
    with project_write_lock(project_id), _ANN_LOCK:
        ann = _read_annotations(project_id)
        rec = (ann.get(hosted.JOBS_KEY) or {}).get(jid)
        if expected:
            present = {(s.get('origin') or {}).get('candidate_id') for s in ann.get('shapes') or []}
            missing = expected - present
            if missing:
                raise HTTPException(409, f'{len(missing)} HVAC suggestions changed during placement. '
                                         'Check the sheet before adding again.')
        held = held if (held or {}).get('count') else None
        if rec is not None and (not rec.get('added') or rec.get('held') != held):
            rec['added'] = rec.get('added') or time.time()
            if held:
                rec['held'] = held
            else:
                rec.pop('held', None)
            _write_annotations(project_id, ann, server_state=True)


def _along_path(items: list, by_id: dict) -> list:
    """A run the model measured along a drawn curve (hvac_model.length_factor, a flex run): its proposed quantity is the
    traced line x that factor, the same figure lib/shapeMetrics.js gives it from origin.hvac.length_factor on every recompute."""
    for item in items:
        f = (by_id.get(item.get('candidate_id')) or {}).get('length_factor')
        q = item.get('computed') or {}
        if f and item['shape'].get('measure_role') == 'linear' and isinstance(q.get('perimeter_lf'), (int, float)):
            item['computed'] = {**q, 'perimeter_lf': round(q['perimeter_lf'] * float(f), 6), 'plan_lf': q['perimeter_lf'],
                                'length_factor': float(f)}
    return items


ALREADY = 'already on the sheet'


def _why(detail) -> str:
    """A refusal's detail as a short reason for the result's "Not added" line."""
    if isinstance(detail, dict):
        detail = detail.get('message') or ''
    text = ' '.join(str(detail or '').split())
    return (text[:117] + '…' if len(text) > 120 else text) or 'refused by the takeoff'


async def _propose_batch(project_id, batch, condition_id, package, request, u, owner) -> tuple[set, dict]:
    """One batch of candidate rows under one condition through the standard Suggested path; returns the candidate ids that
    landed and, for each one that did not, why (already on the sheet, or the refusal). Refused as a whole, it is tried one
    by one."""
    import main
    from agent_runtime import candidates, receipts

    async def one(rows):
        ids = sorted(r['candidate_id'] for r in rows)
        by_id = {r['candidate_id']: r for r in rows}
        payload = {'candidate_ids': ids, 'condition_id': condition_id}
        return await main._append_agent_shapes(
            project_id, [], request, u, operation_payload=payload, operation_id_override='candop_' + receipts.digest(payload)[:48],
            origin_extra=[_origin_extra(by_id[i]) for i in ids], distinct_analysis=True,
            prepare=lambda ann: _along_path(candidates.resolve(project_id, ann, ids, condition_id, owner, main._candidate_metrics,
                                                               suite_packages=frozenset({package} if package else ())), by_id))
    ids = {r['candidate_id'] for r in batch}
    try:
        kept = set((await one(batch)).get('candidate_ids') or [])
        return kept, {i: ALREADY for i in ids - kept}
    except HTTPException:
        pass
    kept, refused = set(), {}
    for r in batch:
        try:
            got = set((await one([r])).get('candidate_ids') or [])
        except HTTPException as error:
            refused[r['candidate_id']] = _why(error.detail)
            continue
        kept |= got
        if r['candidate_id'] not in got:
            refused[r['candidate_id']] = ALREADY
    return kept, refused
