"""Human document classification; independent of physical parsing and scope acceptance."""
from __future__ import annotations

from datetime import datetime, timezone
from copy import deepcopy
from typing import Literal

from fastapi import HTTPException
from pydantic import Field, StrictInt, ValidationError

import store
from deps import actor_fields, is_read_only
from project_access import can_access
from project_lock import project_write_lock

from . import storage
from .contracts import Contract, digest

Role = Literal['unknown', 'drawing', 'specification', 'mixed', 'reference']
ROLES = ('unknown', 'drawing', 'specification', 'mixed', 'reference')
ROLE_FIELDS = ('document_role', 'document_role_origin', 'document_role_version', 'document_role_history')


def preserve_upload_classifications(current, incoming, *, classifications=None):
    """Merge an upload snapshot under the project lock without losing newer decisions.

    Uploads read their manifest before awaiting bytes. Their eventual write must
    retain classification edits made in that interval, including on a revision's
    predecessor. This changes only classification fields, not upload lineage.
    """
    classifications = classifications or set()
    by_identity = {(row.get('name'), row.get('sha256')): row for row in current if isinstance(row, dict)}
    rows = deepcopy(incoming)
    for row in rows:
        identity = (row.get('name'), row.get('sha256'))
        prior = by_identity.get(identity)
        # A deliberate upload type can replace an earlier upload hint. A human
        # library decision made before or during the upload still takes priority.
        if (prior is not None and identity in classifications
                and prior.get('document_role_origin') != 'human'):
            continue
        if prior is not None:
            for field in ROLE_FIELDS:
                if field in prior:row[field] = deepcopy(prior[field])
    by_name = {row.get('name'): row for row in rows}
    for row in rows:
        if (row.get('name'), row.get('sha256')) in by_identity:continue
        predecessor = by_name.get(row.get('revises'), {})
        if predecessor.get('document_role') in ROLES and row.get('document_role_origin')!='upload':
            row.update(document_role=predecessor['document_role'], document_role_origin='revision')
    return rows


def describe(row):
    explicit = row.get('document_role') in ROLES
    return {'role': row['document_role'] if explicit else ('specification' if row.get('kind') == 'spec' else 'unknown'),
            'role_origin': row.get('document_role_origin', 'declared') if explicit else 'filename_hint',
            'role_version': row.get('document_role_version', 0)}


class RoleRequest(Contract):
    source_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    name: str = Field(min_length=1, max_length=255)
    role: Role
    base_version: StrictInt = Field(ge=0)
    operation_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')
    note: str = Field(default='', max_length=500)


class RoleResponse(Contract):
    source_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    name: str
    role: Role
    role_origin: Literal['human'] = 'human'
    role_version: StrictInt = Field(ge=1)


class RoleOperation(Contract):
    version: StrictInt = Field(ge=1)
    role: Role
    previous_role: Role
    note: str = Field(max_length=500)
    actor: dict
    at: str
    receipt_key: str = Field(pattern=r'^[a-f0-9]{64}$')
    request_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    response: RoleResponse


def update(project_id, body, user):
    if user.get('role') not in ('estimator', 'lead', 'precon_manager'):
        raise HTTPException(403, 'A human project editor must classify source documents')
    with project_write_lock(project_id):
        if is_read_only(user) or not can_access(project_id, user, 'edit'):
            raise HTTPException(403, 'Project editing permission required')
        # Classification always addresses an exact, still-current original.
        row, _ = storage.source(project_id, body.source_sha256, name=body.name)
        record = store.get_project(project_id)
        history = row.get('document_role_history', [])
        version = row.get('document_role_version', 0)
        try:
            if not isinstance(history, list):raise ValueError('invalid history')
            history = [RoleOperation.model_validate(op).model_dump(mode='json') for op in history]
        except (ValidationError, TypeError, ValueError):
            raise HTTPException(409, 'Document classification history is invalid; restore it before editing') from None
        if (not isinstance(history, list) or type(version) is not int or version < 0
                or len(history) != version
                or any(not isinstance(op, dict) or op.get('version') != i + 1 for i, op in enumerate(history))
                or len({op['receipt_key'] for op in history}) != len(history)
                or any(op['response'] != {'source_sha256': body.source_sha256, 'name': body.name,
                       'role': op['role'], 'role_origin': 'human', 'role_version': op['version']} for op in history)
                or (history and history[-1].get('role') != row.get('document_role'))):
            raise HTTPException(409, 'Document classification history is invalid; restore it before editing')
        actor = actor_fields(user)
        key = digest({'actor': actor, 'operation_id': body.operation_id})
        fingerprint = digest(body.model_dump(mode='json'))
        previous = next((op for op in history if op.get('receipt_key') == key), None)
        if previous:
            if previous.get('request_digest') != fingerprint:
                raise HTTPException(409, 'Classification operation identity was reused with different input')
            return previous['response']
        if body.base_version != version:
            raise HTTPException(409, {'code': 'source_role_conflict', 'version': version,
                                      'message': 'Document classification changed; reload before saving'})
        if len(history) >= 200:
            raise HTTPException(409, 'Document classification history limit reached')
        response = {'source_sha256': body.source_sha256, 'name': body.name,
                    'role': body.role, 'role_origin': 'human', 'role_version': version + 1}
        operation = {'version': version + 1, 'role': body.role, 'previous_role': describe(row)['role'],
                     'note': body.note, 'actor': actor, 'at': datetime.now(timezone.utc).isoformat(),
                     'receipt_key': key, 'request_digest': fingerprint, 'response': response}
        # Source metadata, attribution and retry receipt commit in one project write.
        for target in record['source_files']:
            if target.get('name') == body.name and target.get('sha256') == body.source_sha256:
                target.update(document_role=body.role, document_role_origin='human',
                              document_role_version=version + 1, document_role_history=[*history, operation])
        store.update_project(project_id, source_files=record['source_files'])
        return response
