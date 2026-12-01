import json

import pytest
from fastapi import HTTPException

import background_jobs as queue,jobs,store


@pytest.fixture
def project(tmp_path,monkeypatch):
    monkeypatch.setenv('OTP_COLLAB_STORE','files');monkeypatch.setenv('OTP_MULTI_REPLICA','0')
    monkeypatch.setattr(store,'PROJECTS_DIR',tmp_path/'projects')
    monkeypatch.setattr(queue,'wake_worker',lambda:None)
    directory=store.PROJECTS_DIR/'example';directory.mkdir(parents=True)
    (directory/'project.json').write_text(json.dumps({'id':'example','name':'Fictional','source_files':[]}))


def test_specification_jobs_use_their_own_lane_without_paid_status_interference(project):
    identifier=queue.enqueue(jobs._run_spec_index,'example',('a'*64,))
    assert queue.claim('paid','parse') is None
    assert queue.claim('plans','index') is None
    job=queue.claim('spec','spec')
    try:
        assert job['id']==identifier and job['kind']=='_run_spec_index'
        assert queue.status('example') is None
        assert queue.status('example',kind='_run_spec_index')['job_id']==identifier
    finally:job['lock'].close()


def test_another_source_is_not_silently_deduplicated_as_the_first_job(project):
    first=queue.enqueue(jobs._run_spec_index,'example',('a'*64,))
    assert queue.enqueue(jobs._run_spec_index,'example',('a'*64,))==first
    with pytest.raises(HTTPException) as exc:
        queue.enqueue(jobs._run_spec_index,'example',('b'*64,))
    assert exc.value.status_code==409


def test_purged_worker_cannot_publish_artifacts_or_recreate_queue_state(project,tmp_path):
    queue.enqueue(jobs._run_spec_index,'example',('a'*64,))
    job=queue.claim('original','spec');token=queue.CURRENT.set(job)
    try:
        queue.purge('example')
        with pytest.raises(queue.ClaimLost):
            with queue.publication_guard('example'):(tmp_path/'forbidden-artifact').write_text('stale')
        assert not (tmp_path/'forbidden-artifact').exists()
        assert queue.status('example',kind='_run_spec_index') is None
    finally:queue.CURRENT.reset(token);job['lock'].close()


def test_physical_index_stamp_does_not_depend_on_trade_interpretation(project,monkeypatch):
    first=queue.source_stamp('example','_run_spec_index')
    monkeypatch.setattr('project_scope.projection',lambda record:{'different':'trade choice'})
    assert queue.source_stamp('example','_run_spec_index')==first


def test_index_queue_conflict_does_not_change_project_or_paid_parse_status(project,monkeypatch):
    queue.enqueue(jobs._run_spec_index,'example',('a'*64,))
    jobs.JOBS['example']={'state':'done','message':'Existing paid read'}
    try:
        with pytest.raises(HTTPException):jobs._launch(jobs._run_spec_index,'example','b'*64)
        assert jobs.JOBS['example']['message']=='Existing paid read'
        assert store.get_project('example').get('status')!='error'
    finally:jobs.JOBS.pop('example',None)


def test_drawing_index_and_spec_reading_run_at_the_same_time(project):
    # Owner 2026-10-23: a project manual and a drawing set must not wait on each other.
    spec=queue.enqueue(jobs._run_spec_index,'example',('a'*64,))
    plans=queue.enqueue(jobs._run_index,'example')
    spec_job=queue.claim('spec','spec')
    try:
        plan_job=queue.claim('plans','index')
        try:
            assert (spec_job['id'],plan_job['id'])==(spec,plans)
        finally:plan_job['lock'].close()
    finally:spec_job['lock'].close()
