"""Real process death, atomic claims, source binding and extraction checkpoints."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

import background_jobs as queue
import config
import jobs
import store


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'WORKSPACE_DIR', tmp_path)
    monkeypatch.setattr(store, 'PROJECTS_DIR', tmp_path / 'projects')
    monkeypatch.setenv('OTP_COLLAB_STORE', 'files')
    monkeypatch.setenv('OTP_MULTI_REPLICA', '0')
    monkeypatch.setattr(queue, 'wake_worker', lambda: None)
    directory = store.PROJECTS_DIR / 'example'
    directory.mkdir(parents=True)
    (directory / 'project.json').write_text(json.dumps({'id': 'example', 'name': 'Example', 'source_files': []}))
    return directory


def subprocess_env(root):
    return {**os.environ, 'SPLINE_WORKSPACE': str(root), 'OTP_ENV': 'test', 'OTP_COLLAB_STORE': 'files', 'OTP_MULTI_REPLICA': '0'}


def test_duplicate_enqueue_and_live_owner_cannot_be_stolen(project):
    identifier = queue.enqueue(jobs._run, 'example', (False,))
    assert queue.enqueue(jobs._run, 'example', (False,)) == identifier
    claimed = queue.claim('original')
    try:
        result = subprocess.run([sys.executable, '-c',
            'import background_jobs as q; assert q.claim("competitor") is None'],
            cwd=Path(__file__).parents[1], env=subprocess_env(project.parent.parent), capture_output=True, timeout=20)
        assert result.returncode == 0, result.stderr.decode()
    finally:
        claimed['lock'].close()


def test_killed_worker_resumes_same_job_and_reuses_completed_extraction(project):
    identifier = queue.enqueue(jobs._run, 'example', (False,))
    script = '''
import json, os, signal
from pathlib import Path
import background_jobs as q, jobs, config
root=Path(config.WORKSPACE_DIR)
def produce():
    with (root/'provider-calls').open('a') as f: f.write('called\\n')
    return {'rooms':[{'id':'r1','area':42}]}
def handler(pid, crossref):
    value=q.checkpoint('synthetic-extraction',produce)
    if os.environ['CRASH']=='1': os.kill(os.getpid(),signal.SIGKILL)
    (root/'result.json').write_text(json.dumps(value))
jobs._run=handler
q.execute(q.claim('worker'))
'''
    env = subprocess_env(project.parent.parent)
    first = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).parents[1],
                           env={**env, 'CRASH': '1'}, capture_output=True, timeout=20)
    assert first.returncode == -9, first.stderr.decode()
    second = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).parents[1],
                            env={**env, 'CRASH': '0'}, capture_output=True, timeout=20)
    assert second.returncode == 0, second.stderr.decode()
    assert (project.parent.parent / 'provider-calls').read_text().splitlines() == ['called']
    assert json.loads((project.parent.parent / 'result.json').read_text()) == {'rooms': [{'id': 'r1', 'area': 42}]}
    state = queue.status('example')
    assert state['job_id'] == identifier and state['attempt'] == 2 and state['state'] == 'done'
    assert queue.claim('third') is None
    with queue.connection() as conn:   # a finished job's saved extraction results are removed
        assert conn.execute('select count(*) from pdf_job_checkpoints').fetchone()[0] == 0


def test_source_change_prevents_restart_from_dispatching(project, monkeypatch):
    queue.enqueue(jobs._run, 'example', (False,))
    row = json.loads((project / 'project.json').read_text())
    row['source_files'] = [{'name': 'new.pdf', 'sha256': 'new'}]
    (project / 'project.json').write_text(json.dumps(row))
    monkeypatch.setattr(jobs, '_run', lambda *args: pytest.fail('changed source dispatched'))
    queue.execute(queue.claim('replacement'))
    assert queue.status('example')['state'] == 'error'
    assert 'source documents changed' in queue.status('example')['message']


def test_retry_limit_is_durable(project):
    queue.enqueue(jobs._run, 'example', (False,))
    for attempt in range(1, 4):
        job = queue.claim('worker')
        assert job['attempt'] == attempt
        job['lock'].close()  # process death releases only ownership, not state
    assert queue.claim('last') is None
    assert queue.status('example')['state'] == 'error'


def test_failed_checkpoint_is_not_replayed_as_success(project):
    queue.enqueue(jobs._run, 'example', (False,))
    job = queue.claim('worker')
    token = queue.CURRENT.set(job)
    try:
        with pytest.raises(RuntimeError, match='provider failed'):
            queue.checkpoint('first', lambda: (_ for _ in ()).throw(RuntimeError('provider failed')))
        assert queue.checkpoint('first', lambda: {'ok': True}) == {'ok': True}
    finally:
        queue.CURRENT.reset(token)
        job['lock'].close()


def test_start_parse_persists_module_handler_instead_of_trial_ticket_closure(project, monkeypatch):
    monkeypatch.setattr(jobs, '_check_cost_caps', lambda pid: None)
    class Ticket:
        closed = False
        def close(self): self.closed = True
    ticket = Ticket()
    monkeypatch.setattr('parse_admission.reserve', lambda *args: ticket)
    jobs.JOBS.pop('example', None)
    result = jobs.start_parse('example', do_crossref=False)
    assert ticket.closed and result['state'] == 'running'
    job = queue.claim('restarted')
    assert job['kind'] == '_run' and job['args'] == [False, None, False]
    job['lock'].close()


def test_source_bytes_must_match_saved_hash_before_extraction(project):
    from modules.estimator_guide import pipeline
    row = json.loads((project / 'project.json').read_text())
    row['source_files'] = [{'name': 'plan.pdf', 'sha256': '0' * 64}]
    (project / 'project.json').write_text(json.dumps(row))
    (project / 'source').mkdir()
    (project / 'source' / 'plan.pdf').write_bytes(b'%PDF-1.4 changed')
    queue.enqueue(jobs._run, 'example', (False,))
    job = queue.claim('worker')
    token = queue.CURRENT.set(job)
    try:
        with pytest.raises(RuntimeError, match='verified'):
            pipeline._source_pdfs('example')
    finally:
        queue.CURRENT.reset(token)
        job['lock'].close()


def test_native_index_enqueue_survives_without_in_memory_running_set(project, monkeypatch):
    import plan_index
    monkeypatch.setattr(plan_index, 'available', lambda: True)
    monkeypatch.setattr(plan_index, 'is_stale', lambda *args: True)
    plan_index.recover_pending()
    assert plan_index.running('example')
    job = queue.claim('new-process')
    assert job['kind'] == '_run_index'
    job['lock'].close()


def test_project_delete_removes_saved_checkpoint_data(project):
    queue.enqueue(jobs._run, 'example', (False,))
    job = queue.claim('worker')
    token = queue.CURRENT.set(job)
    try:
        queue.checkpoint('raw', lambda: {'rooms': ['fictional']})
        assert store.delete_project('example')
        with queue.connection() as conn:
            assert conn.execute('SELECT COUNT(*) FROM pdf_job_checkpoints').fetchone()[0] == 0
            assert conn.execute('SELECT COUNT(*) FROM pdf_jobs').fetchone()[0] == 0
    finally:
        queue.CURRENT.reset(token)
        job['lock'].close()


def test_real_extraction_seam_reuses_result_after_reclaim(project, monkeypatch):
    from modules.estimator_guide import pipeline
    queue.enqueue(jobs._run, 'example', (False,))
    count = []
    monkeypatch.setattr(pipeline, '_extract_once_uncached', lambda *a, **k: count.append('provider') or {'rooms': [{'number': '101', 'name': 'Office'}]})
    first = queue.claim('first')
    token = queue.CURRENT.set(first)
    try:
        one = pipeline._extract_once([{'type': 'text', 'text': 'synthetic plan'}], 'read', project_id='example')
    finally:
        queue.CURRENT.reset(token)
        first['lock'].close()
    second = queue.claim('replacement')
    token = queue.CURRENT.set(second)
    try:
        two = pipeline._extract_once([{'type': 'text', 'text': 'synthetic plan'}], 'read', project_id='example')
    finally:
        queue.CURRENT.reset(token)
        second['lock'].close()
    assert one == two and len(two['rooms']) == 1 and count == ['provider']


def test_source_change_during_extraction_never_commits_checkpoint(project):
    queue.enqueue(jobs._run, 'example', (False,))
    job = queue.claim('worker')
    token = queue.CURRENT.set(job)
    def changed():
        record = json.loads((project / 'project.json').read_text())
        record['source_files'] = [{'name': 'changed.pdf'}]
        (project / 'project.json').write_text(json.dumps(record))
        return {'rooms': [{'number': '101'}]}
    try:
        with pytest.raises(RuntimeError, match='source documents changed'):
            queue.checkpoint('result', changed)
        with queue.connection() as conn:
            assert conn.execute('SELECT COUNT(*) FROM pdf_job_checkpoints').fetchone()[0] == 0
    finally:
        queue.CURRENT.reset(token)
        job['lock'].close()


def test_revoked_requester_cannot_start_the_next_extraction(project):
    import otp_users
    person = {'name': 'Pat Manager', 'email': 'pat@example.invalid', 'role': 'precon_manager'}
    otp_users.save([person])
    actor = {'actor_kind': 'user', 'by': person['name'], 'user': person}
    queue.enqueue(jobs._run, 'example', (False,), actor=actor)
    job = queue.claim('worker')
    token = queue.CURRENT.set(job)
    called = []
    try:
        assert queue.checkpoint('first', lambda: {'ok': True}) == {'ok': True}
        otp_users.save([{**person, 'disabled': True}])
        with pytest.raises(RuntimeError, match='requester no longer has access'):
            queue.checkpoint('next', lambda: called.append(True))
        assert called == []
    finally:
        queue.CURRENT.reset(token)
        job['lock'].close()


def test_newer_non_document_job_status_is_not_hidden_by_completed_pdf(project, monkeypatch):
    from datetime import datetime, timedelta, timezone
    queue.enqueue(jobs._run, 'example', (False,))
    job = queue.claim('worker')
    monkeypatch.setattr(jobs, '_run', lambda *args: None)
    queue.execute(job)
    assert jobs.status('example')['state'] == 'done'
    started = (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat()
    monkeypatch.setitem(jobs.JOBS, 'example', {'kind': 'transcribe', 'state': 'running', 'message': 'Transcribing', 'started': started, 'finished': None})
    assert jobs.status('example')['message'] == 'Transcribing'


def test_job_is_durable_before_generating_status_is_published(project, monkeypatch):
    def crash_before_status(*args, **kwargs):
        with queue.connection() as conn:
            row = conn.execute('SELECT state FROM pdf_jobs').fetchone()
            assert row and row['state'] == 'running'
        raise RuntimeError('interrupted before project status write')
    monkeypatch.setattr(store, 'update_project', crash_before_status)
    queue.enqueue(jobs._run, 'example', (False,))
    assert queue.status('example')['state'] == 'running'
    job = queue.claim('replacement')
    assert job is not None
    queue.execute(job)
    assert queue.status('example')['state'] == 'error'
    assert 'interrupted before project status' in queue.status('example')['message']


def test_file_storage_does_not_import_optional_postgres_worker(project):
    script = '''
import sys
# Bootstrap the existing app storage helpers first; this test scopes the lazy
# dependency to the new worker helper, not every historical app import.
import config, store
sys.modules['psycopg'] = None
sys.modules['psycopg_pool'] = None
import background_jobs
assert background_jobs.current() is None
assert background_jobs.checkpoint('ordinary-call', lambda: {'ok': True}) == {'ok': True}
assert 'collab.team.job_queue' not in sys.modules   # public-build: optional (absent there too)
'''
    result = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).parents[1],
                            env=subprocess_env(project.parent.parent), capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr.decode()


def test_later_in_memory_parse_attempt_cannot_hide_completed_durable_result(project, monkeypatch):
    from datetime import datetime, timedelta, timezone
    queue.enqueue(jobs._run, 'example', (False,))
    job = queue.claim('worker')
    monkeypatch.setattr(jobs, '_run', lambda *args: None)
    queue.execute(job)
    started = (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat()
    monkeypatch.setitem(jobs.JOBS, 'example', {'state': 'running', 'message': 'Reading', 'started': started, 'finished': None})
    assert jobs.status('example')['state'] == 'done'


def test_deleted_job_cannot_dispatch_or_publish_an_error(project, monkeypatch):
    queue.enqueue(jobs._run, 'example', (False,))
    job = queue.claim('worker')
    queue.purge('example')
    monkeypatch.setattr(jobs, '_run', lambda *args: pytest.fail('deleted job dispatched'))
    queue.execute(job)
    assert job['lock'].closed and queue.status('example') is None


def test_job_deleted_during_work_finishes_without_recreating_state(project, monkeypatch):
    queue.enqueue(jobs._run, 'example', (False,))
    job = queue.claim('worker')
    monkeypatch.setattr(jobs, '_run', lambda *args: queue.purge('example'))
    queue.execute(job)
    assert job['lock'].closed and queue.status('example') is None


def test_indexing_an_upload_never_waits_behind_a_running_document_read(project):
    """Regression: one queue served every kind, so while any paid document read ran (minutes),
    the free native index of every other project's upload sat queued behind it (main indexes
    immediately). Indexing has its own lane and lock; document reads still run one at a time."""
    other = store.PROJECTS_DIR / 'other'
    other.mkdir()
    (other / 'project.json').write_text(json.dumps({'id': 'other', 'name': 'Other', 'source_files': []}))
    queue.enqueue(jobs._run, 'example', (False,))
    read = queue.claim('reader', 'parse')
    assert read and read['kind'] == '_run'
    try:
        queue.enqueue(jobs._run_index, 'other')
        index = queue.claim('indexer', 'index')
        assert index and index['kind'] == '_run_index' and index['project_id'] == 'other'
        index['lock'].close()
        assert queue.claim('second-reader', 'parse') is None   # reads stay serialized
    finally:
        read['lock'].close()


def test_the_tour_sample_indexes_after_a_real_upload(project):
    demo = store.PROJECTS_DIR / queue.DEMO_PROJECT_ID
    demo.mkdir()
    (demo / 'project.json').write_text(json.dumps({'id': queue.DEMO_PROJECT_ID, 'name': 'Tour', 'source_files': []}))
    queue.enqueue(jobs._run_index, queue.DEMO_PROJECT_ID)      # onboarding resets the tour first
    queue.enqueue(jobs._run_index, 'example')                  # then the company's own plans arrive
    assert queue.claim('worker', 'index')['project_id'] == 'example'


def test_an_archived_project_is_never_indexed_ahead_of_live_uploads(project, monkeypatch):
    import plan_index
    record = json.loads((project / 'project.json').read_text())
    (project / 'project.json').write_text(json.dumps({**record, 'archived': True}))
    built = []
    monkeypatch.setattr(plan_index, 'build', lambda pid, *a: built.append(pid) or {'state': 'ready'})
    monkeypatch.setattr(plan_index, 'available', lambda: True)
    monkeypatch.setattr(plan_index, 'is_stale', lambda d, r: True)
    scheduled = []
    monkeypatch.setattr(plan_index, 'schedule', lambda pid: scheduled.append(pid) or True)
    plan_index.recover_pending()                 # a restart does not re-queue it
    jobs._run_index('example')                   # and a job queued before it was archived reads nothing
    assert scheduled == [] and built == []


def test_the_project_in_use_is_read_before_the_rest_of_a_boot_re_read(project, monkeypatch):
    """Open-model eval 2026-10-21: a reader change made every project stale; the boot re-read queued them all, and
    Chase waited behind five others while its floor takeoff answered index_reading for the whole turn. Opening a
    project, starting a turn in it, or a floor_takeoff refused for reading moves its pass to the front; nothing else."""
    import plan_index
    monkeypatch.setattr(plan_index, 'available', lambda: True)
    monkeypatch.setattr(plan_index, 'is_stale', lambda *args: True)
    for pid in ('first', 'second', 'third'):
        (store.PROJECTS_DIR / pid).mkdir()
        (store.PROJECTS_DIR / pid / 'project.json').write_text(json.dumps({'id': pid, 'name': pid, 'source_files': []}))
        plan_index.schedule(pid)
    assert jobs.hurry_index('third') is True
    assert jobs.hurry_index('third') is False          # already next: nothing to move
    assert jobs.hurry_index('../escape') is False
    job = queue.claim('worker')
    assert job['project_id'] == 'third'
    job['lock'].close()
    # a project with no queued pass is not queued by a mere open; a known-stale one is, and goes first
    assert jobs.hurry_index('example') is False and not plan_index.running('example')
    assert jobs.hurry_index('example', stale=True) is True and plan_index.running('example')
    with queue.connection() as conn:
        order = [r['project_id'] for r in conn.execute(
            "SELECT project_id FROM pdf_jobs WHERE state='queued' ORDER BY started")]
    assert order[0] == 'example' and order[1:] == ['first', 'second']


def test_a_reorder_never_fails_the_request(project, monkeypatch):
    def broken(*a, **kw):
        raise RuntimeError('database is locked')
    monkeypatch.setattr(queue, 'prioritize', broken)
    assert jobs.hurry_index('example', stale=True) is False


def test_an_index_job_killed_mid_pass_is_picked_up_again_and_finishes(project):
    """sweep-04, kill -9 mid-index: the row was left 'running' with a dead owner. The replacement process claims the
    same job (attempt 2) and finishes it; it is never left 'running' and never starts a second job."""
    identifier = queue.enqueue(jobs._run_index, 'example', initial={'message': 'Indexing documents'})
    script = '''
import os, signal
import background_jobs as q, jobs
def handler(pid):
    if os.environ['CRASH'] == '1': os.kill(os.getpid(), signal.SIGKILL)
jobs._run_index = handler
q.execute(q.claim('worker'))
'''
    env = subprocess_env(project.parent.parent)
    first = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).parents[1], env={**env, 'CRASH': '1'},
                           capture_output=True, timeout=20)
    assert first.returncode == -9, first.stderr.decode()
    assert queue.status('example', index=True)['state'] == 'running'          # what a crash leaves behind
    second = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).parents[1], env={**env, 'CRASH': '0'},
                            capture_output=True, timeout=20)
    assert second.returncode == 0, second.stderr.decode()
    state = queue.status('example', index=True)
    assert state['job_id'] == identifier and state['attempt'] == 2 and state['state'] == 'done'
    assert queue.claim('third') is None


def test_an_index_job_that_keeps_dying_ends_in_an_error_that_says_so(project):
    queue.enqueue(jobs._run_index, 'example')
    for _ in range(queue.MAX_ATTEMPTS):
        queue.claim('worker')['lock'].close()
    assert queue.claim('last') is None
    state = queue.status('example', index=True)
    assert state['state'] == 'error' and 'interrupted repeatedly' in state['message']
