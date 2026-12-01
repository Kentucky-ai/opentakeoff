"""Bounded draft → reviewed import → existing atomic commit for costbook cells."""
import json
import math
import os
import re

import company_library as lib
import costbook
from costbook_lock import fcntl

MAX_CELLS = 500
READ_ONLY = {'members', 'equipment', 'categories', 'aliases'}


def enabled():
    return (os.environ.get('OTP_PREMIUM_COSTBOOK_GRID', '1') == '1'
            and os.environ.get('OTP_MULTI_REPLICA') != '1' and fcntl is not None)


def require_enabled():
    if not enabled():
        raise lib.LibraryError(404, 'reviewed costbook grid is not enabled')


def _record(preview_id):
    preview_id = lib.check_id(preview_id, allow_builtin=False)
    try:
        return json.loads((lib.root() / 'costbook_imports' / preview_id / 'preview.json').read_text())
    except (OSError, ValueError):
        raise lib.LibraryError(404, 'reviewed draft was not found')


def stage(body, *, by='', authorize=lambda: None):
    require_enabled()
    kind, changes = body.get('kind'), body.get('changes')
    costbook._kind(kind)
    revision = body.get('revision')
    if not isinstance(revision, str) or not re.fullmatch('[0-9a-f]{64}', revision):
        raise lib.LibraryError(422, 'a current costbook revision is required')
    if not isinstance(changes, list) or not 1 <= len(changes) <= MAX_CELLS:
        raise lib.LibraryError(422, 'review 1 to 500 changed cells at a time')
    cells = 0
    seen = set()
    for change in changes:
        if not isinstance(change, dict) or set(change) - {'id', 'fields', 'create'}:
            raise lib.LibraryError(422, 'each change needs an ID and supported fields')
        if not isinstance(change.get('id'), str):
            raise lib.LibraryError(422, 'a row ID must be text')
        lib.check_id(change['id'], allow_builtin=False)
        if change['id'] in seen:
            raise lib.LibraryError(422, 'each row may appear only once')
        seen.add(change['id'])
        fields = change.get('fields')
        if not isinstance(fields, dict) or not fields or set(fields) - (set(costbook.FIELDS[kind]) - READ_ONLY):
            raise lib.LibraryError(422, 'the grid can edit supported scalar fields only')
        if 'create' in change and type(change['create']) is not bool:
            raise lib.LibraryError(422, 'create must be explicit true or false')
        cells += len(fields)
        if cells > MAX_CELLS:
            raise lib.LibraryError(422, 'a reviewed edit is limited to 500 changed cells')
        if len(json.dumps(fields)) > 20000:
            raise lib.LibraryError(422, 'cell values are too large')
    with costbook._LOCK:
        authorize()  # Recheck the live role after waiting for another writer.
        require_enabled()
        if costbook.revision() != revision:
            raise lib.LibraryError(409, 'costbook changed; keep your draft and reload the current rows before reviewing again')
        source_id = body.get('source_preview_id')
        source = _record(source_id) if source_id else None
        if source and (source['kind'] != kind or source['revision'] != revision or source.get('superseded_by') or source.get('committed_at')):
            raise lib.LibraryError(409, 'the import preview changed; reopen the current preview')
        existing = {row['id']: row for row in source['rows']} if source else costbook.load()[kind]
        errors, records = [], []
        for change in changes:
            item_id, fields = change['id'], change['fields']
            old = existing.get(item_id)
            if source and change.get('create') or (old is None and not change.get('create')) or (old is not None and change.get('create')):
                raise lib.LibraryError(409, 'an edit must identify an existing row; add a new row explicitly')
            merged = {**(old or {}), **fields}
            for field, value in fields.items():
                if isinstance(value, float) and not math.isfinite(value):
                    errors.append({'id': item_id, 'field': field, 'message': 'enter a finite value'})
                    continue
                if isinstance(value, (dict, list)) or (value is not None and not isinstance(value, (str, int, float, bool))):
                    errors.append({'id': item_id, 'field': field, 'message': 'enter one scalar value'})
                    continue
                if isinstance(value, str) and len(value) > 200:
                    errors.append({'id': item_id, 'field': field, 'message': 'cell values are limited to 200 characters'})
                    continue
                try:
                    # Existing domain validation, with other entered fields, then
                    # individual fields to expose each bad cell without saving.
                    costbook.normalize(kind, item_id, {**(old or merged), field: value})
                except lib.LibraryError as error:
                    errors.append({'id': item_id, 'field': field, 'message': error.message})
            records.append({**merged, 'id': item_id})
        if errors:
            return {'valid': False, 'errors': errors, 'changed_cells': cells}
        if source:
            preview = costbook.correct_preview_rows(source_id, changes, by=by, grid=True)
        else:
            preview = costbook.preview(kind, json.dumps(records, allow_nan=False).encode(), 'Reviewed grid changes.json', by=by,
                                       checks=False)
            folder = lib.root() / 'costbook_imports' / preview['preview_id']
            record = _record(preview['preview_id'])
            record.update(grid_origin='costbook-grid-v1', grid_changes=changes, changed_cells=cells)
            lib._write_json(folder / 'preview.json', record)
            preview.update(grid_origin='costbook-grid-v1', changed_cells=cells)
        return {'valid': not preview['row_errors'], 'errors': [], 'preview': preview, 'changed_cells': cells}


def commit(preview_id, *, authorize=lambda: None):
    if not isinstance(preview_id, str):
        raise lib.LibraryError(422, 'a reviewed draft ID is required')
    with costbook._LOCK:
        authorize()
        record = _record(preview_id)
        if not record.get('grid_origin'):
            raise lib.LibraryError(404, 'reviewed grid draft was not found')
        root_id = record.get('grid_source_root')
        if root_id and not record.get('committed_at'):
            root = _record(root_id)
            if root.get('committed_at') or root.get('superseded_by'):
                raise lib.LibraryError(409, 'the source preview was changed; reopen the current import')
        outcome = costbook.commit(preview_id)  # Includes flag, revision and crash/retry recovery.
        record = _record(preview_id)
        return {'applied': outcome['applied'], 'changed_cells': record.get('changed_cells', 0),
                'receipt': {'id': preview_id, 'revision': record['candidate_revision'],
                            'added': record['added'], 'changed': record['changed'], 'committed_at': record['committed_at']},
                'book': costbook.summary()}
