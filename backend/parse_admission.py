"""Server-owned parse approval: a large plan set, or an agent asking to read one, needs a person's approval."""
from __future__ import annotations
import hashlib
import json
import sqlite3
import time
from pathlib import Path
from fastapi import HTTPException
import config
import store


def _connect():
    path = Path(config.WORKSPACE_DIR) / '.parse_admission.sqlite3'
    path.parent.mkdir(parents=True, exist_ok=True)
    import sqlite_guard
    sqlite_guard.ensure_sound(path, what="The plan-read approvals record", consequence=(
        "Approvals you gave for plan reads are asked for again."))
    conn = sqlite3.connect(path, timeout=10)
    conn.execute('CREATE TABLE IF NOT EXISTS trial_pages (period TEXT PRIMARY KEY, pages INTEGER NOT NULL)')
    conn.execute('CREATE TABLE IF NOT EXISTS approvals (fingerprint TEXT PRIMARY KEY, expires REAL NOT NULL, approved_by TEXT NOT NULL)')
    return conn


def estimate(project_id, sha='', sheets=None):
    from modules.estimator_guide import pipeline
    return pipeline.estimate_parse(project_id, only_sha=sha, sheets=sheets)


def _fingerprint(project_id, action, sha, est):
    record = store.get_project(project_id) or {}
    relevant = {k: est.get(k) for k in ('pages', 'files', 'legs', 'pages_known', 'sheets', 'profile')}
    from project_scope import projection
    from suites.registry import DEFINITIONS
    from specifications.extraction import capture
    specification_binding=capture(project_id)
    raw = json.dumps([project_id, action, sha, record.get('source_files', []), relevant, projection(record),
        {key: (value.version, value.extraction_adapter) for key, value in DEFINITIONS.items()},
        specification_binding], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def approve(project_id, action, sha, est, user):
    if user.get('role') in ('agent', 'service'):
        raise HTTPException(403, detail='A person must approve reading these documents.')
    with _connect() as conn:
        conn.execute('INSERT OR REPLACE INTO approvals VALUES (?,?,?)',
                     (_fingerprint(project_id, action, sha, est), time.time()+600, user.get('user_id') or user.get('name') or 'user'))
    conn.close()


def require_approval(project_id, action, sha, est, user, confirm=False):
    ai = user.get('role') in ('agent', 'service')
    needs = est.get('size_class') in ('large', 'very_large') or ai
    if not needs:
        return
    # An authenticated person's explicit confirmation is a server-owned decision.
    # The same flag in an agent/service request has no authority.
    if confirm and not ai:
        return
    fingerprint = _fingerprint(project_id, action, sha, est)
    conn = _connect()
    try:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT expires FROM approvals WHERE fingerprint=?', (fingerprint,)).fetchone()
        if row and row[0] > time.time():
            conn.execute('DELETE FROM approvals WHERE fingerprint=?', (fingerprint,))
            conn.commit()
            return
        conn.rollback()
    finally:
        conn.close()
    raise HTTPException(409, detail={'needs_confirm': True, 'estimate': est,
        'message': (f"This is a large plan set — {est.get('pages', 0)} pages across {est.get('files', 0)} files. "
                    "Ask a person to approve reading these documents before starting." if est.get('size_class') in ('large','very_large')
                    else "Ask a person to approve reading these documents before starting.") +
                    (" Specification sources use indexed reviewed excerpts; remaining requirements still need review." if est.get('specification_files') else ""),
        'approval_path': f'/api/projects/{project_id}/parse-approval'})


def reserve(project_id, sha='', sheets=None):
    """Document reads are not metered in this app: nothing to reserve."""
    return None
