"""Authenticated costbook reads; all writes and imports require the company admin."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile

import company_library as lib
import costbook
from deps import require_auth
from library_api import _admin, _can_edit

router = APIRouter()


@router.post('/api/library/costbook/grid/preview')
def preview_grid(body: dict, request: Request, _: None = Depends(require_auth)):
    user = _admin(request)
    import costbook_grid
    try:
        result = costbook_grid.stage(body, by=user.get('name', ''), authorize=lambda: _admin(request))
        return result
    except lib.LibraryError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@router.post('/api/library/costbook/grid/commit')
def commit_grid(body: dict, request: Request, _: None = Depends(require_auth)):
    _admin(request)
    import costbook_grid
    try:
        result = costbook_grid.commit(body.get('preview_id'), authorize=lambda: _admin(request))
        return result
    except lib.LibraryError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


def _row_bucket(count):
    return next((limit for limit in (0, 10, 100, 1000, 10000, 20000) if count <= limit), 20000)


@router.post('/api/library/costbook/import/options')
def import_options(request: Request, file: UploadFile = File(...), sheet: str | None = Form(None),
                   kind: str | None = Form(None), _: None = Depends(require_auth)):
    _admin(request)
    import costbook_imports
    try:
        return costbook_imports.options(file.file.read(costbook.MAX_BYTES + 1), file.filename or '',
                                       max_bytes=costbook.MAX_BYTES, sheet=sheet or None,
                                       kind=kind or 'items')
    except lib.LibraryError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@router.get('/api/library/costbook')
def read_costbook(request: Request, _: None = Depends(require_auth)):
    try:
        return {**costbook.summary(), 'can_edit': _can_edit(request)}
    except lib.LibraryError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@router.put('/api/library/costbook/{kind}/{item_id}')
def put_costbook(kind: str, item_id: str, body: dict, request: Request, _: None = Depends(require_auth)):
    user = _admin(request)
    try:
        return costbook.put(kind, item_id, body, by=user.get('name', ''))
    except lib.LibraryError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@router.post('/api/library/costbook/bulk-adjust')
def bulk_adjust_costbook(body: dict, request: Request, _: None = Depends(require_auth)):
    """Preview (apply: false) or apply a percentage change (audit #69) to the listed rows (``ids``; an empty list is no
    rows), a ``category``, or every row (``all: true``, never implied)."""
    user = _admin(request) if body.get('apply') else {}
    if 'ids' in body and body['ids'] is not None and not isinstance(body['ids'], list):
        raise HTTPException(status_code=400, detail='ids must be a list of row ids')
    try:
        return costbook.bulk_adjust(str(body.get('kind') or 'items'), body.get('pct'), category=str(body.get('category') or ''),
                                    ids=body.get('ids') if isinstance(body.get('ids'), list) else None,
                                    apply=body.get('apply') is True, by=user.get('name', ''), all_rows=body.get('all') is True)
    except lib.LibraryError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@router.delete('/api/library/costbook/{kind}/{item_id}')
def delete_costbook(kind: str, item_id: str, request: Request, _: None = Depends(require_auth)):
    user = _admin(request)
    try:
        costbook.delete(kind, item_id, by=user.get('name', ''))
        return {'deleted': item_id}
    except lib.LibraryError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@router.post('/api/library/costbook/import/preview')
def preview_import(request: Request, file: UploadFile = File(...), kind: str = Form(...),
                   mapping: str | None = Form(None), sheet: str | None = Form(None),
                   header_row: int = Form(1), resolutions: str | None = Form(None), _: None = Depends(require_auth)):
    user = _admin(request)
    try:
        columns = json.loads(mapping) if mapping else None
        result = costbook.preview(kind, file.file.read(costbook.MAX_BYTES + 1), file.filename or '',
                                  mapping=columns, by=user.get('name', ''), sheet=sheet, header_row=header_row,
                                  resolutions=resolutions)
        return result
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail='mapping must be a JSON object of fields and columns')
    except lib.LibraryError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@router.post('/api/library/costbook/import/commit')
def commit_import(body: dict, request: Request, _: None = Depends(require_auth)):
    user = _admin(request)
    try:
        result = costbook.commit(str(body.get('preview_id') or ''), name=str(body.get('name') or ''),
                                 remember_mapping=str(body.get('remember_mapping') or ''), by=user.get('name', ''))
        return result
    except lib.LibraryError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@router.post('/api/library/costbook/import/{preview_id}/rows/{item_id}')
def correct_import_row(preview_id: str, item_id: str, body: dict, request: Request,
                       _: None = Depends(require_auth)):
    user = _admin(request)
    try:
        return costbook.correct_preview(preview_id, item_id, body.get('fields'), by=user.get('name', ''))
    except lib.LibraryError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@router.get('/api/library/costbook/records')
def read_costbook_records(kind: str, offset: int = 0, limit: int = 5,
                          expected_revision: str | None = None, q: str = '', template_id: str = '',
                          record_text_offset: int | None = None, record_text_chars: int = 2000,
                          expected_record_sha256: str | None = None,
                          _: None = Depends(require_auth)):
    """Exact company-library pages; never the frozen rates of a submitted bid."""
    if kind not in (*costbook.KINDS, 'assembly_templates', 'assembly_components') or offset < 0 or not 1 <= limit <= 20 or len(q) > 200:
        raise HTTPException(422, 'Invalid costbook record page')
    if template_id and kind != 'assembly_components':
        raise HTTPException(422, 'template_id applies only to assembly_components')
    from agent_runtime import record_text
    try:
        record_text.validate(record_text_offset, record_text_chars, expected_record_sha256)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if record_text_offset is not None and expected_revision is None:
        raise HTTPException(422, 'Record text requires expected_revision from the record page')
    metadata = None
    try:
        if kind == 'assembly_templates':
            templates = lib.list_templates('assembly')
            data = {'revision':costbook.revision({'templates':templates}), kind:[
                {**{key:value for key,value in template.items() if key != 'components'},
                 'component_count':len(template.get('components', [])), 'components_omitted':True,
                 'next_tool':{'name':'read_costbook_records','arguments':{'kind':'assembly_components','template_id':template['id']}}}
                for template in templates]}
        elif kind == 'assembly_components':
            if not template_id:
                raise HTTPException(422, 'assembly_components requires template_id from list_library')
            template = lib.get_template('assembly', template_id)
            metadata = {key:value for key,value in template.items() if key != 'components'}
            data = {'revision':costbook.revision(template), kind:[
                {'component_index':index, 'component':component}
                for index,component in enumerate(template.get('components', []))]}
        else:
            data = costbook.summary()
    except lib.LibraryError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    revision = data['revision']
    if expected_revision is not None and expected_revision != revision:
        raise HTTPException(409, 'Company costbook changed; restart pagination at offset0')
    if offset and expected_revision is None:
        raise HTTPException(422, 'Continuation requires expected_revision from the first page')
    rows = list(data[kind]) if kind == 'assembly_components' else sorted(data[kind], key=lambda row: row['id'])
    total = len(rows)
    if q:
        needle = q.casefold()
        rows = [r for r in rows if any(needle in str((r.get('component', r)).get(key, '')).casefold()
                                      for key in ('id', 'name', 'item', 'code', 'aliases', 'labor_label'))]
    if offset > len(rows):
        raise HTTPException(422, 'Offset exceeds filtered costbook records')
    result = {'schema':'opentakeoff.costbook_records.v1', 'source':'current_company_library',
              'revision':revision, 'kind':kind, 'q':q, 'offset':offset, 'total':len(rows),
              'collection_total':total, 'records':[], 'has_more':False, 'next_offset':None,
              'note':'Current company records and engine-derived loaded rates, not vendor quotations or frozen bid rates. Crew/productivity references require reading their linked records. No library or project was changed.'}
    if metadata is not None:
        result['quantity_contract'] = {
            'expression_unit_field':'component.formula_unit',
            'purchase_unit_field':'component.unit',
            'quantities_evaluated':False,
            'coverage_order_rule':'round_up_to_whole_purchase_units_when_coverage_is_positive',
            'rounding_authority':'estimator_engine',
            'final_order_source':'project_estimate',
            'notice':'Formula dimension/unit describes the expression, not the purchase unit. A scalar expression can yield a count purchased in sheets or containers. Positive coverage invokes engine purchase rounding upward; project grouping determines the final order. Project evaluation applies conversion, waste and coverage; the expression result is not necessarily the final order quantity. No quantity or price is evaluated by this library read.'}
        result['template_metadata'] = metadata
        if len(json.dumps(result, ensure_ascii=False, separators=(',', ':'))) + 256 > 7000:
            raise HTTPException(413, 'Complete assembly metadata exceeds this response allowance; inspect it in the Library UI')
    arguments = {'kind': kind, 'offset': offset, 'limit': limit, 'expected_revision': revision, 'q': q}
    if template_id:
        arguments['template_id'] = template_id
    if record_text_offset is not None:
        if offset >= len(rows):
            raise HTTPException(422, 'Record offset is outside this collection')
        result['coverage'] = {'complete': False, 'scope': 'filtered_current_company_collection', 'absence_claimed': False}
        try:
            return record_text.page(rows[offset], result, 'read_costbook_records', arguments,
                offset=record_text_offset, max_chars=record_text_chars, expected_sha256=expected_record_sha256)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
    for row in rows[offset:offset+limit]:
        attempt = {**result, 'records':result['records']+[row]}
        if len(json.dumps(attempt, ensure_ascii=False, separators=(',', ':'))) + 256 > 7000:
            break
        result['records'].append(row)
    end = offset + len(result['records'])
    result.update(has_more=end < len(rows), next_offset=end if end < len(rows) else None,
                  coverage={'complete':offset == 0 and end == len(rows), 'scope':'filtered_current_company_collection',
                            'absence_claimed':False})
    if end == offset and offset < len(rows):
        result.update(blocked_record_offset=offset,
                      reason='One complete record exceeds the response allowance; follow next_tool for exact JSON fragments or inspect it in the Library UI. No record was skipped.',
                      next_tool=record_text.recovery('read_costbook_records', arguments, rows[offset]))
    return result


# ── the redesigned Library: batches, roll-back, history, usage, tags, saved mappings (costbook_review) ───────────────
@router.get('/api/library/costbook/imports')
def list_import_batches(_: None = Depends(require_auth)):
    import costbook_review
    return {'batches': costbook_review.batches(), 'mappings': costbook_review.profiles()}


@router.post('/api/library/costbook/imports/{preview_id}/rollback')
def rollback_import(preview_id: str, request: Request, _: None = Depends(require_auth)):
    user = _admin(request)
    import costbook_review
    try:
        return costbook_review.rollback(preview_id, by=user.get('name', ''))
    except lib.LibraryError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@router.delete('/api/library/costbook/mappings/{profile_id}')
def delete_mapping(profile_id: str, request: Request, _: None = Depends(require_auth)):
    _admin(request)
    import costbook_review
    try:
        costbook_review.delete_profile(profile_id)
        return {'deleted': profile_id}
    except lib.LibraryError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@router.get('/api/library/costbook/history/{kind}/{item_id}')
def entry_history(kind: str, item_id: str, _: None = Depends(require_auth)):
    import costbook_review
    if kind not in costbook.KINDS:
        raise HTTPException(status_code=404, detail='unknown costbook kind')
    return {'kind': kind, 'id': item_id, 'history': costbook_review.history(kind, item_id),
            'future_dated': False,
            'note': 'Prices take effect when saved; a dated future price is not stored yet.'}


@router.get('/api/library/costbook/usage')
def item_usage(_: None = Depends(require_auth)):
    import costbook_review
    try:
        return costbook_review.usage()
    except lib.LibraryError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@router.post('/api/library/costbook/tags')
def tag_items(body: dict, request: Request, _: None = Depends(require_auth)):
    _admin(request)
    import costbook_review
    try:
        book = costbook.load()
        ids = body.get('ids') if isinstance(body.get('ids'), list) else []
        if any(str(i) not in book['items'] for i in ids):
            raise lib.LibraryError(404, 'cost item not found')
        return {'tags': costbook_review.set_tags([str(i) for i in ids], body.get('add') or [], body.get('remove') or [])}
    except lib.LibraryError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)
