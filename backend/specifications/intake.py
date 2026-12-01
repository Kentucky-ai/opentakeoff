"""Durable per-source requests on the existing serial indexing lane."""
from __future__ import annotations
import time,uuid
from fastapi import HTTPException
import background_jobs, store
from collab import workspace
from collab.context import ACTOR,REQUEST_OP
from project_lock import project_write_lock
from . import storage


def _path(pid,sha):return storage.root(pid)/'intake'/(sha+'.json')


def state(pid,sha):
    row=workspace.read_json(_path(pid,sha),{})
    if not isinstance(row,dict) or (row and (row.get('source_sha256')!=sha or row.get('state') not in ('waiting','queued','running','partial','ready','error','locked') or not isinstance(row.get('request_id'),str))):
        raise HTTPException(409,'Invalid specification intake record')
    return row


def request(pid,sha,*,retry=False):
    with project_write_lock(pid):
        storage.source(pid,sha)
        row=state(pid,sha)
        if row.get('state') in ('waiting','queued','running'):return row
        if not retry and (row or storage.active(pid).get(sha)):return row or {'state':'ready'}
        row={'source_sha256':sha,'state':'waiting','message':'Waiting for local indexing',
             'request_id':uuid.uuid4().hex,'requested_at':time.time(),'actor':background_jobs.requesting_actor()}
        workspace.write_json(_path(pid,sha),row)
    dispatch(pid)
    return state(pid,sha)


def dispatch(pid):
    """Queue one source. Other requests survive conflicts and process restarts."""
    import jobs
    with project_write_lock(pid):
        rows=[state(pid,r['sha256']) for r in storage.source_entries(pid)]
        if any(r.get('state') in ('queued','running') for r in rows):return
        waiting=sorted((r for r in rows if r.get('state')=='waiting'),key=lambda r:r['requested_at'])
        if not waiting:return
        row=waiting[0];sha=row['source_sha256'];token=ACTOR.set(row.get('actor'))
        request_token=REQUEST_OP.set({'id':row['request_id']})
        try:
            identifier=jobs._launch(jobs._run_spec_index,pid,sha,row['request_id'])
        except HTTPException as error:
            if error.status_code!=409:raise
            return
        except Exception:
            row.update(state='error',message='Could not queue local indexing. Retry indexing.')
        else:row.update(state='queued',job_id=identifier,message='Local indexing queued')
        finally:ACTOR.reset(token);REQUEST_OP.reset(request_token)
        workspace.write_json(_path(pid,sha),row)


def progress(pid,sha,**fields):
    with project_write_lock(pid):
        row=state(pid,sha)
        if not row:return
        job=background_jobs.current()
        if job and row.get('job_id')!=str(job['id']):
            if len(job.get('args',[]))<2 or row.get('request_id')!=job['args'][1]:return
            row['job_id']=str(job['id'])
        with background_jobs.publication_guard(pid):
            row.update(fields);workspace.write_json(_path(pid,sha),row)


def completed(job):
    """Record failures before handler entry too, then release the next request."""
    if job.get('kind')!='_run_spec_index':return
    pid=job['project_id'];sha=job['args'][0]
    try:
        with project_write_lock(pid):
            row=state(pid,sha)
            matches=row.get('job_id')==str(job['id']) or (len(job.get('args',[]))>1 and row.get('request_id')==job['args'][1])
            if matches and row.get('state') in ('waiting','queued','running'):
                from .service import status
                terminal=status(pid)
                if (terminal.get('state')!='error' or terminal.get('job_id')!=str(job['id'])
                        or terminal.get('attempt')!=job.get('attempt')):return
                row.update(state='error',message=terminal.get('message') or 'Indexing stopped. Retry indexing.')
                workspace.write_json(_path(pid,sha),row)
        dispatch(pid)
    except (HTTPException,FileNotFoundError):pass # deleted project/source cannot be resurrected


_last_resume=0.
def resume_pending():
    global _last_resume
    if time.monotonic()-_last_resume<20:return
    _last_resume=time.monotonic()
    for project in store.list_projects():
        pid=project['id']
        try:
            # Reconcile a worker exhausted before handler entry on a prior process.
            from .service import status
            terminal=status(pid)
            for source in storage.source_entries(pid):
                row=state(pid,source['sha256'])
                if row.get('state') in ('queued','running') and (terminal.get('state')=='idle' or
                        (row.get('job_id')==terminal.get('job_id') and terminal.get('state')=='error')):
                    progress(pid,source['sha256'],state='error',message=terminal.get('message','Indexing stopped'))
            dispatch(pid)
        except (HTTPException,FileNotFoundError):continue
