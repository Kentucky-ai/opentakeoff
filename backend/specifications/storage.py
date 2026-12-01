"""Canonical evidence through the tenant workspace boundary, not local replica truth."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel,ValidationError

import store
from collab import workspace
from project_lock import project_write_lock

from .contracts import Generation,digest

SHA=re.compile(r'^[a-f0-9]{64}$')
GENERATION=re.compile(r'^generation-[a-f0-9]{64}$')


def file_hash(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for data in iter(lambda:stream.read(1024*1024),b''):h.update(data)
    return h.hexdigest()


def root(project_id):
    if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
        raise HTTPException(404,'project not found')
    return store.PROJECTS_DIR/project_id/'specifications'


def source_entries(project_id,*,specifications_only=False):
    record=store.get_project(project_id)
    if record is None:raise HTTPException(404,'project not found')
    rows=[]
    for row in record.get('source_files',[]):
        if not isinstance(row,dict) or row.get('kind')=='attachment' or not str(row.get('name','')).lower().endswith('.pdf'):continue
        if not SHA.fullmatch(str(row.get('sha256',''))) or row.get('superseded_by'):continue
        if specifications_only:
            from .roles import describe
            if describe(row)['role'] not in ('specification','mixed'):continue
        rows.append(row)
    return rows


def source(project_id,sha,*,name=None):
    if not SHA.fullmatch(sha):raise HTTPException(422,'invalid source identity')
    row=next((r for r in source_entries(project_id) if r['sha256']==sha and (name is None or r['name']==name)),None)
    if row is None:raise HTTPException(404,'current source not found')
    name=row['name']
    if Path(name).name!=name:raise HTTPException(409,'invalid source path')
    directory=(store.PROJECTS_DIR/project_id/'source').resolve()
    path=directory/name
    # Symlink escapes cannot be granted access by a matching manifest entry.
    if path.resolve().parent!=directory:raise HTTPException(409,'invalid source path')
    try:
        path=workspace.materialize(path)
        actual=file_hash(path)
    except (OSError,RuntimeError):raise HTTPException(409,'source bytes are unavailable or failed integrity checks; restore the original or upload a new revision') from None
    if actual!=sha:raise HTTPException(409,'source bytes do not match their revision')
    return row,path


def active(project_id):
    pointers=workspace.read_json(root(project_id)/'active.json',{})
    if not isinstance(pointers,dict) or any(not isinstance(value,dict) for value in pointers.values()):
        raise HTTPException(409,'specification generation pointers are corrupt; rebuild the index')
    return pointers


def publish(project_id,generation):
    generation=Generation.model_validate(generation)
    import background_jobs
    with project_write_lock(project_id):
        background_jobs.validate_sources(project_id)
        if background_jobs.current():background_jobs.validate_requester(background_jobs.current())
        _,path=source(project_id,generation.source_sha256)
        if path.stat().st_size!=generation.source_bytes:raise HTTPException(409,'source size changed')
        location=root(project_id)/'generations'/generation.source_sha256/(generation.id+'.json')
        payload=generation.model_dump(mode='json')
        with background_jobs.publication_guard(project_id):
            workspace.write_json(location,{'sha256':digest(payload),'generation':payload})
            pointers=active(project_id)
            pointers[generation.source_sha256]={'generation_id':generation.id,'coverage':generation.coverage_summary()}
            workspace.write_json(root(project_id)/'active.json',pointers)
    try:
        # The project record's specification part (spec entities, specified_in links) rebuilds in the background.
        import project_record
        project_record.refresh(project_id,'specs')
    except Exception:   # noqa: BLE001 - a refresh never fails a publication
        pass


def load(project_id,sha):
    # Query eligibility follows the current source manifest, even if cached bytes remain.
    if not any(r['sha256']==sha for r in source_entries(project_id)):raise HTTPException(404,'current source not found')
    source(project_id,sha)
    pointer=active(project_id).get(sha)
    if not pointer:return None
    identifier=pointer.get('generation_id','')
    if not GENERATION.fullmatch(identifier):raise HTTPException(409,'invalid generation pointer')
    location=root(project_id)/'generations'/sha/(identifier+'.json')
    generation=_verified_local(location)
    if generation is None:
        wrapper=workspace.read_json(location)
        try:
            valid=isinstance(wrapper,dict) and isinstance(wrapper.get('generation'),dict) and digest(wrapper['generation'])==wrapper.get('sha256')
        except (TypeError,ValueError):valid=False
        if not valid:raise HTTPException(409,'specification evidence is corrupt; rebuild its index')
        try:generation=Generation.model_validate(wrapper['generation'])
        except ValidationError:raise HTTPException(409,'specification evidence has an invalid contract; rebuild its index') from None
        _remember_verified(location)
    if generation.id!=identifier or generation.source_sha256!=sha:raise HTTPException(409,'specification evidence identity mismatch')
    return generation


class _Wrapper(BaseModel):
    sha256:str
    generation:Generation


_VERIFIED={}


def _signature(location):
    stat=location.stat()
    return (stat.st_ino,stat.st_size,stat.st_mtime_ns)


def _verified_local(location):
    """A local generation file whose digest already verified, unchanged since (inode, size, mtime): parsed and validated
    in one pass, without hashing ~20 MB of JSON again (877-page book: 0.42 s instead of 1.0 s per tool call). The
    shared Postgres workspace keeps the full check on every read."""
    if workspace.enabled():return None
    try:
        if _VERIFIED.get(str(location))!=_signature(location):return None
        return _Wrapper.model_validate_json(location.read_bytes()).generation
    except (OSError,ValidationError):return None


def _remember_verified(location):
    if workspace.enabled():return
    try:_VERIFIED[str(location)]=_signature(location)
    except OSError:return
    while len(_VERIFIED)>256:_VERIFIED.pop(next(iter(_VERIFIED)))


def lexical_path(project_id,generation):
    # This SQLite file is only a rebuildable search accelerator on each replica.
    return root(project_id)/'search_cache'/(generation.id+'.sqlite')


def semantic_status(project_id,sha,generation_id,status):
    import background_jobs
    with project_write_lock(project_id):
        background_jobs.validate_sources(project_id)
        if background_jobs.current():background_jobs.validate_requester(background_jobs.current())
        pointers=active(project_id)
        if pointers.get(sha,{}).get('generation_id')!=generation_id:
            raise HTTPException(409,'source generation changed during semantic indexing')
        with background_jobs.publication_guard(project_id):
            pointers[sha]['semantic']=status
            workspace.write_json(root(project_id)/'active.json',pointers)
