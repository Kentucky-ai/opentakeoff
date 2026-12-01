"""Durable file-workspace PDF jobs; Postgres modes use collab.team.job_queue.

A process lock lives from claim through completion. A replacement process can
recover a killed worker immediately, but never steals work from a live owner.
Only module-level, enumerated handlers are runnable. No credentials are stored.
"""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
from contextlib import contextmanager
import copy
from platform_compat import fcntl
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import time
import uuid

from fastapi import HTTPException

import config
import store

CURRENT: ContextVar[dict | None] = ContextVar('local_background_job', default=None)
KINDS = {'_run', '_run_ingest', '_run_reassess', '_run_index', '_run_spec_index'}
MAX_ATTEMPTS = 3


class ClaimLost(RuntimeError):
    """A deleted or replaced job cannot publish any more state."""


def current():
    local = CURRENT.get()
    if local is not None:
        return local
    from collab.config import enabled
    if not enabled():
        return None
    from collab.team_gate import team
    CURRENT_JOB = team("job_queue").CURRENT_JOB
    return CURRENT_JOB.get()


def local_enabled():
    from collab.config import enabled
    return not enabled()


_INIT_LOCK = threading.Lock()


@contextmanager
def connection():
    root = Path(config.WORKSPACE_DIR)
    root.mkdir(parents=True, exist_ok=True)
    path = root / '.background_jobs.sqlite3'
    import sqlite_guard
    sqlite_guard.ensure_sound(path, what="The background job list", consequence=(
        "Reads of your plans that were queued or running start again by themselves; finished reads are not affected."))
    path.touch(mode=0o600, exist_ok=True)
    path.chmod(0o600)
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        with _INIT_LOCK:
            conn.execute('PRAGMA busy_timeout=30000')
            if conn.execute('PRAGMA journal_mode').fetchone()[0].lower() != 'wal':
                conn.execute('PRAGMA journal_mode=WAL')
            names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','index')")}
            if not {'pdf_jobs', 'pdf_job_checkpoints', 'pdf_job_active'} <= names:
                conn.executescript('''
      CREATE TABLE IF NOT EXISTS pdf_jobs (
        id TEXT PRIMARY KEY, project_id TEXT NOT NULL, kind TEXT NOT NULL,
        args TEXT NOT NULL, actor TEXT, base_rev INTEGER NOT NULL, source_stamp TEXT NOT NULL,
        state TEXT NOT NULL, message TEXT NOT NULL, started REAL NOT NULL, finished REAL,
        owner TEXT, attempt INTEGER NOT NULL DEFAULT 0);
      CREATE UNIQUE INDEX IF NOT EXISTS pdf_job_active ON pdf_jobs(project_id,kind)
        WHERE state IN ('queued','running');
      CREATE TABLE IF NOT EXISTS pdf_job_checkpoints (
        job_id TEXT NOT NULL, key TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(job_id,key));
                ''')
        yield conn
    finally:
        conn.close()


def source_stamp(pid,kind=None,source_sha256=None):
    from collab.config import mode
    if mode() == 'postgres':
        from collab.projection import project_record
        record = project_record(pid)
    else:
        record = store.get_project(pid)
    if record is None:
        raise RuntimeError('The project no longer exists')
    sources = [{k: row.get(k) for k in ('name', 'sha256', 'bytes', 'kind', 'superseded_by')}
               for row in record.get('source_files', []) if isinstance(row, dict) and row.get('kind') != 'attachment']
    if kind=='_run_spec_index':
        if source_sha256:sources=[s for s in sources if s['sha256']==source_sha256 and not s.get('superseded_by')]
        # Physical evidence is reusable across trade/work-package selections.
        return hashlib.sha256(json.dumps({'sources':sources},sort_keys=True).encode()).hexdigest()
    # A classification correction affects subsequent semantic consumers, but
    # does not change physical PDF evidence or invalidate raw reader caches.
    for entry, row in zip(sources, (r for r in record.get('source_files', [])
                                   if isinstance(r, dict) and r.get('kind') != 'attachment')):
        for key in ('document_role','document_role_version'):
            if key in row:entry[key]=row[key]
    from project_scope import projection
    from suites.registry import DEFINITIONS
    context = projection(record)
    return hashlib.sha256(json.dumps({"sources": sources, "packages": context,
        "adapters": {key: (value.version, value.extraction_adapter) for key, value in DEFINITIONS.items()}}, sort_keys=True).encode()).hexdigest()


def validate_sources(pid):
    job = current()
    if job and job['project_id'] == pid and job.get('source_stamp') != source_stamp(pid,job.get('kind'),job['args'][0] if job.get('kind')=='_run_spec_index' else None):
        raise RuntimeError('The source documents changed. Start a new document read for the current plans.')


@contextmanager
def publication_guard(pid):
    """Fence artifact publication against job purge, replacement and expired claims.

    Call under the project lock, after requester/source validation. File mode
    keeps the queue transaction open while publishing; SQL mode uses the shared
    transaction and the same claim fence as existing workspace writes.
    """
    job=current()
    if not job or job['project_id']!=pid:
        yield
        return
    if CURRENT.get():
        with connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row=conn.execute("SELECT 1 FROM pdf_jobs WHERE id=? AND project_id=? AND owner=? AND attempt=? AND state='running'",
                (job['id'],pid,job['owner'],job['attempt'])).fetchone()
            if not row:raise ClaimLost('The background job no longer owns artifact publication')
            yield
            conn.commit()
    else:
        import db
        from collab.team_gate import team
        check = team("job_queue").check
        with db.transaction() as conn:
            check(conn,pid)
            yield


def requesting_actor():
    from collab.context import ACTOR
    import metering
    actor = copy.deepcopy(ACTOR.get())
    user = copy.deepcopy(metering.CALLER.get())
    if not actor and user:
        from deps import actor_fields
        actor = {**actor_fields(user), 'user': user}
    if actor and actor.get('actor_kind') == 'agent':
        actor['proposal_ids'] = []
        actor['pencil_state'] = {'estimate_write': False}
    return actor


def validate_requester(job):
    actor = job.get('actor') or {}
    user = actor.get('user')
    if not user and actor.get('actor_kind') in ('user', 'agent'):
        from collab import identity
        person = identity.by_id(actor.get('on_behalf_of_id') or actor.get('actor_id', ''))
        if not person:
            person = identity.by_name(actor.get('on_behalf_of') or actor.get('by', ''))
        if person:
            user = dict(person)
            if actor.get('actor_kind') == 'agent':
                user.update(role='agent', person_role=person['role'], on_behalf_of=person['name'],
                            on_behalf_of_id=person['user_id'], name=actor['by'])
    if not user:
        if actor.get('actor_kind') in (None, 'system'):
            return  # internal indexing jobs have no human requester
        raise RuntimeError('The document read has no renewable requester')
    from collab import workspace
    if workspace.enabled():
        from collab.team_gate import team
        current_user_for = team("leases").current_user_for
        user = current_user_for({'user': user})
    else:
        from deps import _reload_roster
        _reload_roster()
        name = user.get('on_behalf_of') if user.get('role') == 'agent' else user.get('name')
        role = config.ROSTER.get(name)
        if not role:
            raise RuntimeError('The requester no longer has access')
        user = {**user, 'person_role' if user.get('role') == 'agent' else 'role': role}
    from project_access import can_access
    if not user or not can_access(job['project_id'], user, 'edit'):
        raise RuntimeError('The requester no longer has project access')


def enqueue(target, pid, args=(), initial=None, *, actor=None, base_rev=0, wake=False):
    if target.__name__ not in KINDS:
        raise ValueError('Unsupported durable PDF job kind')
    identifier = str(uuid.uuid4())
    stamp = source_stamp(pid,target.__name__,args[0] if target.__name__=='_run_spec_index' else None)
    actor = actor if actor is not None else requesting_actor()
    with connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        # Indexing is free and independent. Other document jobs serialize per project.
        family = (target.__name__,) if target.__name__ in ('_run_index','_run_spec_index') else ('_run', '_run_ingest', '_run_reassess')
        placeholders = ','.join('?' for _ in family)
        active = conn.execute(f"SELECT id FROM pdf_jobs WHERE project_id=? AND kind IN ({placeholders}) AND state IN ('queued','running')", (pid, *family)).fetchone()
        if active:
            if target.__name__=='_run_spec_index':
                existing=conn.execute('SELECT args FROM pdf_jobs WHERE id=?',(active['id'],)).fetchone()
                if json.loads(existing['args'])!=list(args):
                    raise HTTPException(409,detail='Another specification source is being indexed for this project.')
            conn.commit()
            if wake:
                wake_worker()
            return active['id']
        conn.execute("INSERT INTO pdf_jobs VALUES (?,?,?,?,?,?,?,'queued',?,?,NULL,NULL,0)",
                     (identifier, pid, target.__name__, json.dumps(args), json.dumps(actor), base_rev,
                      stamp, (initial or {}).get('message', 'Queued'), time.time()))
        conn.commit()
    if wake:
        wake_worker()
    return identifier


def prioritize(pid, kind='_run_index'):
    """Move this project's queued job to the front of its lane. Only the order changes: a running job is never
    interrupted and nothing new is queued. A reader change re-reads every project after a deploy, one at a time
    (open-model eval 2026-10-21: Chase waited behind five other projects and its floor takeoff answered
    index_reading for the whole turn), so the project someone is working in goes next."""
    if kind not in ('_run_index', '_run_spec_index'):
        raise ValueError('Only index jobs are reordered')
    with connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        head = conn.execute("SELECT MIN(started) FROM pdf_jobs WHERE state IN ('queued','running') AND kind=?",
                            (kind,)).fetchone()[0]
        moved = head is not None and conn.execute(
            "UPDATE pdf_jobs SET started=? WHERE project_id=? AND kind=? AND state='queued' AND started>?",
            (head - 0.001, pid, kind, head)).rowcount > 0
        conn.commit()
    return moved


# A project manual reads on its own lane (owner 2026-10-23: a 1,600-page spec book waited behind the drawing
# set's index, and the drawings behind the spec book), so the plans and the specs index at the same time.
LANES = ('parse', 'index', 'spec')
_LANE_KINDS = {'index': ('_run_index',), 'spec': ('_run_spec_index',)}
DEMO_PROJECT_ID = 'demo-tour'   # main.reset_demo's fixed sample project


def wake_worker():
    """Start work promptly even when called outside the ASGI lifespan. Each lane drains on
    its own thread, so a long document read never holds back another project's indexing."""
    root = Path(config.WORKSPACE_DIR)
    import shutdown

    def drain(lane):
        while Path(config.WORKSPACE_DIR) == root and not shutdown.stopping():
            try:
                job = claim(uuid.uuid4().hex, lane)
                if not job:
                    return
                execute(job)
            except Exception:
                import logging
                logging.getLogger(__name__).exception('Durable PDF worker stopped before publishing a result')
                return
    for lane in LANES:
        threading.Thread(target=drain, args=(lane,), daemon=True, name=f'durable-pdf-{lane}').start()


def purge(pid):
    with connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('DELETE FROM pdf_job_checkpoints WHERE job_id IN (SELECT id FROM pdf_jobs WHERE project_id=?)', (pid,))
        conn.execute('DELETE FROM pdf_jobs WHERE project_id=?', (pid,))
        conn.commit()


def status(pid, *, index=False, kind=None):
    with connection() as conn:
        if kind is not None:
            row=conn.execute("SELECT * FROM pdf_jobs WHERE project_id=? AND kind=? ORDER BY started DESC LIMIT 1",(pid,kind)).fetchone()
        else:
            row = conn.execute("SELECT * FROM pdf_jobs WHERE project_id=? AND (kind='_run_index')=? AND kind!='_run_spec_index' ORDER BY started DESC LIMIT 1", (pid, int(index))).fetchone()
    if not row:
        return None
    from datetime import datetime, timezone
    def iso(value):
        return datetime.fromtimestamp(value, timezone.utc).isoformat() if value else None
    return {'state': 'running' if row['state'] == 'queued' else row['state'], 'message': row['message'],
            'started': iso(row['started']), 'finished': iso(row['finished']), 'job_id': row['id'], 'attempt': row['attempt']}


def claim(owner, lane=None):
    """Claim the oldest unfinished job of one lane. 'parse' runs the paid document reads one at a
    time (the file lock is held for the whole job); 'index' is the free native index pass, with a
    lock of its own so an upload's indexing never queues behind a document read. lane=None keeps
    the single-queue behaviour (parse lock, every kind)."""
    root = Path(config.WORKSPACE_DIR)
    root.mkdir(parents=True, exist_ok=True)
    lock = (root / {'index': '.background_index.lock', 'spec': '.background_spec.lock'}.get(lane, '.background_worker.lock')).open('a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        return None
    try:
        with connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            kinds = _LANE_KINDS.get(lane)
            lane_filter = ('' if lane is None else f" AND kind='{kinds[0]}'" if kinds
                           else " AND kind NOT IN ('_run_index','_run_spec_index')")
            # The guided tour's sample project goes last: its reset at onboarding must never hold a new
            # company's first upload at "0 of N pages read" (live 2026-10-19: ~3 minutes behind demo-tour).
            row = conn.execute(f"SELECT * FROM pdf_jobs WHERE state IN ('queued','running'){lane_filter} "
                               f"ORDER BY (project_id = '{DEMO_PROJECT_ID}'), started LIMIT 1").fetchone()
            if not row:
                lock.close()
                return None
            if row['attempt'] >= MAX_ATTEMPTS:
                conn.execute("UPDATE pdf_jobs SET state='error',finished=?,message='Document read interrupted repeatedly. Review it before retrying.' WHERE id=?", (time.time(), row['id']))
                conn.execute('DELETE FROM pdf_job_checkpoints WHERE job_id=?', (row['id'],))
                conn.commit()
                lock.close()
                return None
            conn.execute("UPDATE pdf_jobs SET state='running',owner=?,attempt=attempt+1 WHERE id=?", (owner, row['id']))
            conn.commit()
            job = dict(row)
            job.update(owner=owner, attempt=row['attempt'] + 1, state='running', lock=lock,
                       args=json.loads(row['args']), actor=json.loads(row['actor']))
            return job
    except BaseException:
        lock.close()
        raise


def update(pid, fields):
    job = CURRENT.get()
    if not job or job['project_id'] != pid:
        return
    state = fields.get('state', 'running')
    with connection() as conn:
        changed = conn.execute("UPDATE pdf_jobs SET state=?,message=?,finished=? WHERE id=? AND owner=? AND attempt=? AND state='running'",
            (state, fields.get('message', ''), time.time() if state in ('done', 'error') else None,
             job['id'], job['owner'], job['attempt'])).rowcount
        if changed and state in ('done', 'error'):
            # Checkpoints exist only to resume this job; a finished job never reads them again.
            conn.execute('DELETE FROM pdf_job_checkpoints WHERE job_id=?', (job['id'],))
    if not changed:
        raise ClaimLost('The background job no longer owns this work')


def checkpoint(key, produce):
    """Retain complete extraction results, never prompts or credentials."""
    job = current()
    if not job:
        return produce()
    validate_sources(job['project_id'])
    validate_requester(job)
    if CURRENT.get():
        with connection() as conn:
            row = conn.execute('SELECT result FROM pdf_job_checkpoints WHERE job_id=? AND key=?', (job['id'], key)).fetchone()
        if row:
            return json.loads(row['result'])
    else:
        import db
        from collab.team_gate import team
        check = team("job_queue").check
        with db.transaction() as conn:
            check(conn, job['project_id'])
            row = conn.execute('SELECT result FROM job_checkpoints WHERE job_id=%s AND key=%s', (job['id'], key)).fetchone()
        if row:
            return row['result']
    result = produce()
    validate_sources(job['project_id'])
    if CURRENT.get():
        with connection() as conn:
            conn.execute('INSERT OR IGNORE INTO pdf_job_checkpoints VALUES (?,?,?)', (job['id'], key, json.dumps(result)))
    else:
        import db
        from psycopg.types.json import Jsonb
        from collab.team_gate import team
        check = team("job_queue").check
        with db.transaction() as conn:
            check(conn, job['project_id'])
            conn.execute('INSERT INTO job_checkpoints VALUES (%s,%s,%s) ON CONFLICT DO NOTHING', (job['id'], key, Jsonb(result)))
    return result


def shutdown_mod():
    import shutdown
    return shutdown


def requeue(job) -> None:
    """A job abandoned at a safe point because the process is ending goes back to the queue as it was claimed: the next
    start picks it up again, and the attempt it was on is not counted against it (MAX_ATTEMPTS)."""
    try:
        with connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            conn.execute("UPDATE pdf_jobs SET state='queued',owner=NULL,attempt=MAX(attempt-1,0),message='Resumes on the next start' "
                         "WHERE id=? AND owner=? AND attempt=? AND state='running'", (job['id'], job['owner'], job['attempt']))
            conn.execute('COMMIT')
    except Exception:   # noqa: BLE001 - left running, it is still claimed again on the next start (one attempt spent)
        import logging
        logging.getLogger(__name__).warning('could not requeue job %s at shutdown', job.get('id'), exc_info=True)


def execute(job):
    import jobs
    from collab.context import ACTOR, BASE_REV
    import ai_context
    token = CURRENT.set(job)
    actor_token = ACTOR.set(job['actor'])
    rev_token = BASE_REV.set((job['project_id'], job['base_rev']))
    try:
        saved = status(job['project_id'], kind=job['kind'])
        if not saved or saved['job_id'] != job['id']:
            return  # project/job was deleted or replaced before dispatch
        if job['kind'] != '_run_index':
            validate_sources(job['project_id'])
            validate_requester(job)
        if job['kind'] in ('_run', '_run_ingest'):
            # The running claim is already durable. Only the worker publishes
            # generating, so a fast completion cannot race a late enqueue write.
            store.update_project(job['project_id'], status='generating')
        with ai_context.acting(user=(job.get('actor') or {}).get('by', 'system')):
            getattr(jobs, job['kind'])(job['project_id'], *job['args'])
        saved = status(job['project_id'], kind=job['kind'])
        if saved and saved['job_id'] == job['id'] and saved['state'] == 'running':
            update(job['project_id'], job.get('terminal_result', {'state': 'done', 'message': 'Completed'}))
    except ClaimLost:
        pass
    except shutdown_mod().ShuttingDown:
        requeue(job)   # the process is ending: the job resumes on the next start, its attempt not spent
    except Exception as error:
        try:
            update(job['project_id'], {'state': 'error', 'message': f'{type(error).__name__}: {str(error)[:240]}'})
        except ClaimLost:
            pass  # purged jobs must not be recreated just to report an error
    finally:
        BASE_REV.reset(rev_token)
        ACTOR.reset(actor_token)
        CURRENT.reset(token)
        job['lock'].close()
        from specifications.intake import completed
        completed(job)


async def scheduler(stop):
    from starlette.concurrency import run_in_threadpool
    owner = uuid.uuid4().hex

    async def lane_loop(lane):
        failures, last = 0, None
        while not stop.is_set():
            wait = 1
            try:
                if lane=='spec':
                    from specifications.intake import resume_pending
                    await run_in_threadpool(resume_pending)
                job = await run_in_threadpool(claim, owner, lane)
                failures, last = 0, None
                if job:
                    await run_in_threadpool(execute, job)
                    continue
            except Exception as error:
                import logging
                import sqlite_guard
                sqlite_guard.handle(error)   # a database damaged while running is set aside; the next poll opens a fresh one
                failures += 1
                # A workspace that cannot be written (full disk, read-only folder) fails every poll: the same
                # traceback once a second per lane filled the log, and the disk with it. Say it once in full, then
                # one line every so often, and ask less often (1 s, doubling to a minute) until it works again.
                same = last == (type(error).__name__, str(error))
                last = (type(error).__name__, str(error))
                if not same:
                    logging.getLogger(__name__).exception('Durable PDF job polling failed')
                elif failures in (2, 10) or failures % 60 == 0:
                    logging.getLogger(__name__).error('Durable PDF job polling is still failing (%d in a row): %s', failures, error)
                wait = min(60, 2 ** min(failures, 6))
            try:
                await asyncio.wait_for(stop.wait(), wait)
            except asyncio.TimeoutError:
                pass
    await asyncio.gather(*(lane_loop(lane) for lane in LANES))
