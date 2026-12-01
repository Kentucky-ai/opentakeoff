"""Exhaustive source review, independent of search ranking and estimate acceptance.

Unwritten clauses are unread. A ledger is owned by exact source/generation and
work-package content, so a changed parser or scope cannot inherit completion.
All mutations are human decisions with optimistic concurrency and retry receipts.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Literal

from fastapi import HTTPException
from pydantic import Field, StrictInt, ValidationError, model_validator

import project_scope
import store
from collab import workspace
from deps import actor_fields, is_read_only
from project_access import can_access
from project_lock import project_write_lock

from . import storage
from .contracts import Contract, digest

State = Literal['unread', 'read', 'reviewed', 'deferred', 'conflict']
Disposition = Literal['applicable', 'not_applicable', 'informational']
MISSING = object()


class ReviewUpdate(Contract):
    clause_id: str = Field(pattern=r'^clause-[a-f0-9]{64}$')
    state: State
    disposition: Disposition | None = None
    note: str = Field(default='', max_length=1000)

    @model_validator(mode='after')
    def decision(self):
        if self.state == 'reviewed' and self.disposition is None:
            raise ValueError('reviewed clauses require an explicit disposition')
        if self.state != 'reviewed' and self.disposition is not None:
            raise ValueError('only reviewed clauses have a disposition')
        if (self.state in ('deferred', 'conflict') or self.disposition == 'not_applicable') and not self.note.strip():
            raise ValueError('deferral, conflict and scope exclusion require a reason')
        return self


class ReviewRequest(Contract):
    source_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    generation_id: str = Field(pattern=r'^generation-[a-f0-9]{64}$')
    work_package_id: str = Field(pattern=r'^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$')
    work_package_stamp: str = Field(pattern=r'^[a-f0-9]{64}$')
    base_version: StrictInt = Field(ge=0)
    operation_id: str = Field(pattern=r'^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$')
    updates: tuple[ReviewUpdate, ...] = Field(min_length=1, max_length=40)

    @model_validator(mode='after')
    def unique(self):
        if len({u.clause_id for u in self.updates}) != len(self.updates):
            raise ValueError('a clause may be updated only once per operation')
        return self


class ReviewEntry(ReviewUpdate):
    actor: dict
    at: str


class ReviewOperation(Contract):
    receipt_key: str
    request_digest: str
    version: StrictInt = Field(ge=1)
    updates: tuple[ReviewEntry, ...]
    response: dict


class Ledger(Contract):
    schema_version: Literal['opentakeoff.spec_review.v1'] = 'opentakeoff.spec_review.v1'
    source_sha256: str
    generation_id: str
    work_package_id: str
    work_package_stamp: str
    version: StrictInt = Field(default=0, ge=0)
    entries: dict[str, ReviewEntry] = Field(default_factory=dict)
    operations: tuple[ReviewOperation, ...] = ()

    @model_validator(mode='after')
    def history(self):
        if [op.version for op in self.operations] != list(range(1, self.version + 1)):
            raise ValueError('review operation history must be contiguous')
        if len({op.receipt_key for op in self.operations}) != len(self.operations):
            raise ValueError('duplicate review receipt')
        reconstructed = {}
        for op in self.operations:
            for entry in op.updates:
                reconstructed[entry.clause_id] = entry
        if reconstructed != self.entries:
            raise ValueError('review entries do not match their history')
        return self


def context(project_id, sha, work_package_id):
    generation = storage.load(project_id, sha)
    if generation is None:
        raise HTTPException(409, 'Index the source before reviewing its clauses')
    scope = project_scope.projection(store.get_project(project_id))
    package = next((p for p in scope['work_packages'] if p['id'] == work_package_id), None)
    if package is None:
        raise HTTPException(404, 'current work package not found')
    stamp = digest(package)
    path = storage.root(project_id)/'reviews'/sha/generation.id/(stamp + '.json')
    return generation, package, stamp, path


def load(generation, package, stamp, path):
    wrapper = workspace.read_json(path, MISSING)
    if wrapper is MISSING:
        if not workspace.enabled() and path.exists():
            raise HTTPException(409, 'Specification review history is unreadable; restore it before editing')
        return Ledger(source_sha256=generation.source_sha256, generation_id=generation.id,
                      work_package_id=package['id'], work_package_stamp=stamp)
    try:
        if not isinstance(wrapper, dict) or digest(wrapper['ledger']) != wrapper['sha256']:
            raise ValueError('invalid review digest')
        ledger = Ledger.model_validate(wrapper['ledger'])
        if (ledger.source_sha256, ledger.generation_id, ledger.work_package_id, ledger.work_package_stamp) != (
                generation.source_sha256, generation.id, package['id'], stamp):
            raise ValueError('foreign review identity')
        clauses = {c.id for c in generation.clauses}
        if not set(ledger.entries) <= clauses:
            raise ValueError('review references foreign clauses')
        if any(u.clause_id not in clauses for op in ledger.operations for u in op.updates):
            raise ValueError('review history references foreign clauses')
        return ledger
    except (ValidationError, TypeError, ValueError, KeyError):
        raise HTTPException(409, 'Specification review history is corrupt; restore it before editing') from None


def summary(generation, ledger):
    counts = Counter(ledger.entries[c.id].state if c.id in ledger.entries else 'unread' for c in generation.clauses)
    covered_blocks = {b for c in generation.clauses for b in c.block_ids}
    unrepresented = sum(b.id not in covered_blocks for b in generation.blocks)
    source = generation.coverage_summary()
    reviewed = counts['reviewed'] == len(generation.clauses)
    return {'clauses_total': len(generation.clauses),
            'states': {state: counts[state] for state in ('unread', 'read', 'reviewed', 'deferred', 'conflict')},
            'unclassified_clauses_total': sum(c.section_id is None for c in generation.clauses),
            'blocks_without_clauses_total': unrepresented, 'source_coverage': source,
            'all_clauses_reviewed': reviewed,
            'review_complete': reviewed and not unrepresented and source['source_read_complete'],
            # Reviewing applicability neither interprets all requirements nor accepts an estimate.
            'interpretation_complete': False, 'estimate_scope_accepted': False, 'absence_claimed': False}


def inventory(project_id, sha, package_id, *, offset=0, limit=40, state=None):
    if offset < 0 or not 1 <= limit <= 80:
        raise HTTPException(422, 'invalid review inventory bounds')
    generation, package, stamp, path = context(project_id, sha, package_id)
    ledger = load(generation, package, stamp, path)
    blocks = {b.id: b for b in generation.blocks}
    clauses = [c for c in generation.clauses if state is None or (
        ledger.entries[c.id].state if c.id in ledger.entries else 'unread') == state]
    rows = []
    for clause in clauses[offset:offset+limit]:
        entry = ledger.entries.get(clause.id)
        rows.append({'clause_id': clause.id, 'section_id': clause.section_id,
                     'parent_clause_id': clause.parent_id,
                     'page_ordinals': sorted({cite.page_ordinal for b in clause.block_ids for cite in blocks[b].citations}),
                     'quality_flags': list(clause.quality_flags),
                     'review': entry.model_dump(mode='json') if entry else {'clause_id': clause.id, 'state': 'unread', 'disposition': None, 'note': ''}})
    return {'schema': 'opentakeoff.spec_review_inventory.v1', 'source_sha256': sha,
            'generation_id': generation.id, 'work_package_id': package_id,
            'work_package_stamp': stamp, 'version': ledger.version, 'summary': summary(generation, ledger),
            'clauses': rows, 'filtered_total': len(clauses), 'offset': offset,
            'next_offset': offset + len(rows) if offset + len(rows) < len(clauses) else None}


def update(project_id, body, user):
    # Review is a human acknowledgement, never an agent completion claim.
    if user.get('role') in ('agent', 'service', 'system'):
        raise HTTPException(403, 'Specification review requires a human reviewer')
    with project_write_lock(project_id):
        if is_read_only(user) or not can_access(project_id, user, 'edit'):
            raise HTTPException(403, 'Project editing permission required to review specifications')
        generation, package, stamp, path = context(project_id, body.source_sha256, body.work_package_id)
        if generation.id != body.generation_id or stamp != body.work_package_stamp:
            raise HTTPException(409, 'Source generation or work-package scope changed; reload the review')
        ledger = load(generation, package, stamp, path)
        actor = actor_fields(user)
        receipt_key = digest({'actor': actor, 'operation_id': body.operation_id})
        fingerprint = digest(body.model_dump(mode='json'))
        previous = next((op for op in ledger.operations if op.receipt_key == receipt_key), None)
        if previous:
            if previous.request_digest != fingerprint:
                raise HTTPException(409, 'Review operation identity was reused with different input')
            return previous.response
        if body.base_version != ledger.version:
            raise HTTPException(409, {'code': 'spec_review_conflict', 'version': ledger.version})
        if len(ledger.operations) >= 10000:
            raise HTTPException(409, 'Review history limit reached; preserve and archive it before further edits')
        clauses = {c.id for c in generation.clauses}
        if any(u.clause_id not in clauses for u in body.updates):
            raise HTTPException(404, 'Review references a clause outside this source generation')
        at = datetime.now(timezone.utc).isoformat()
        updates = tuple(ReviewEntry(**u.model_dump(), actor=actor, at=at) for u in body.updates)
        entries = {**ledger.entries, **{u.clause_id: u for u in updates}}
        # Compute a reply from the new state, then commit state/history/receipt in one artifact.
        provisional = ledger.model_copy(update={'entries': entries})
        response = {'version': ledger.version + 1, 'generation_id': generation.id,
                    'work_package_stamp': stamp, 'summary': summary(generation, provisional)}
        operation = ReviewOperation(receipt_key=receipt_key, request_digest=fingerprint,
                                    version=response['version'], updates=updates, response=response)
        saved = Ledger(**{**ledger.model_dump(), 'entries': entries, 'version': response['version'],
                          'operations': (*ledger.operations, operation)})
        payload = saved.model_dump(mode='json')
        workspace.write_json(path, {'sha256': digest(payload), 'ledger': payload})
        return response
