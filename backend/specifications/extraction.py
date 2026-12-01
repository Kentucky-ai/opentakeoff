"""Specification boundary for legacy paid drawing extraction.

Books are indexed locally. Only current human-reviewed requirements and their
exact supporting excerpts enter a provider request. A partial selection never
establishes whole-specification scope or absence.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import copy
from pathlib import Path

from fastapi import HTTPException

import project_scope, store
from collab import workspace
from project_lock import project_write_lock
from . import requirements, roles, storage
from .contracts import digest
from .reads import serialized_size

CURRENT=ContextVar('specification_extraction_input',default=None)
BOUND=ContextVar('specification_extraction_bound',default=False)


def is_book(row):return roles.describe(row)['role']=='specification'


def is_drawing(row):
    return row.get('document_role')!='unknown' and roles.describe(row)['role'] not in ('specification','mixed','reference')


def source_rows(project_id):
    record=store.get_project(project_id) or {}
    return [r for r in record.get('source_files',[]) if isinstance(r,dict) and r.get('kind')!='attachment'
            and not r.get('superseded_by') and str(r.get('name','')).lower().endswith('.pdf')]


def capture(project_id):
    with project_write_lock(project_id):
        sources=source_rows(project_id)
        if any(r.get('document_role')=='unknown' for r in sources):
            raise HTTPException(409,'Classify unassigned documents as drawings, specifications or reference in the Specification library before paid extraction.')
        if any(roles.describe(r)['role']=='mixed' for r in sources):
            raise HTTPException(409,'A document is classified as drawings and specifications. Split those document roles before paid extraction; local specification indexing remains available.')
        books=[r for r in sources if is_book(r)]
        if not books:return None
        if len(books)>40:raise HTTPException(409,'Too many specification sources for one extraction; split the work into smaller projects.')
        package=project_scope.active_package(store.get_project(project_id))
        if package is None:raise HTTPException(409,'Select a work package before extracting specification requirements')
        indexed=[]
        for book in books:
            generation=storage.load(project_id,book.get('sha256',''))
            if generation is None:
                raise HTTPException(409,f"Index {book['name']} in the Specification library before starting paid extraction. Whole specification PDFs are not sent to AI.")
            indexed.append({'name':book['name'],'source_sha256':generation.source_sha256,'generation_id':generation.id,
                'coverage':generation.coverage_summary()})
        shas={s['source_sha256'] for s in indexed}
        root=requirements.folder(project_id)
        paths=sorted(workspace.document_paths(root) if workspace.enabled() else root.glob('spec-requirement-*.json'))
        selected=[];pending=0
        for path in paths:
            row=requirements.load(project_id,Path(path).stem)
            if row.evidence.work_package_id!=package['id'] or not any(s.source_sha256 in shas for s in row.evidence.spans):continue
            state=requirements.view(project_id,row)
            if state['can_use']:selected.append(row.id)
            elif row.state!='rejected':pending+=1
        if len(selected)>12:raise HTTPException(409,'More than 12 reviewed requirements apply. Use a narrower work package before extraction; requirements will not be silently truncated.')
        handoff=requirements.legacy_input(project_id,selected) if selected else None
        if not handoff and not any(is_drawing(row) for row in sources):
            raise HTTPException(409,'The specification is indexed but has no current reviewed requirements. Review cited requirement proposals before creating an estimate from it.')
        result={'schema':'opentakeoff.spec_extraction.v1','project_id':project_id,
            'work_package_id':package['id'],'work_package_stamp':digest(package),'sources':indexed,
            'requirements':handoff,'unready_requirements':pending,'scope_complete':False,'whole_specification_pdf_sent':False}
        result['id']='spec-extraction-'+digest(result)
        if serialized_size(result)>48000:raise HTTPException(409,'Specification input exceeds the extraction envelope; use a narrower work package')
        return result


def validate(project_id,binding=None):
    if binding is None:binding=CURRENT.get()
    if capture(project_id)!=binding:
        raise HTTPException(409,'Specification sources, review decisions or work-package scope changed. Start a new document read.')


def before_model_call(project_id):
    import background_jobs
    validate(project_id)
    job=background_jobs.current()
    if job:background_jobs.validate_requester(job)


@contextmanager
def bound(project_id,binding):
    token=CURRENT.set(binding);marked=BOUND.set(True)
    try:
        validate(project_id,binding)
        yield
    finally:
        BOUND.reset(marked);CURRENT.reset(token)


@contextmanager
def session(project_id):
    if BOUND.get():
        validate(project_id)
        yield
    else:
        with bound(project_id,capture(project_id)):yield


@contextmanager
def publication(project_id):
    """Recheck review/source state and durable job ownership under the project lock."""
    import background_jobs
    validate(project_id)
    job=background_jobs.current()
    if job:background_jobs.validate_requester(job)
    with background_jobs.publication_guard(project_id):yield


def model_context(project_id):
    validate(project_id)
    binding=CURRENT.get()
    if not binding:return None
    # The handoff is independently capped at 24 kB. Source inventory and raw
    # parser data remain out of the provider request.
    return {'specification_input_id':binding['id'],'scope_complete':False,
        'notice':'These are selected reviewed interpretations and exact excerpts only. Other requirements may exist. Do not infer absence or whole-specification completeness. Book spec_lines are added by the server; do not invent or duplicate them. Transcribe any additional spec_lines only from the supplied drawing PDFs.',
        'reviewed_requirements':binding['requirements']}


def summary(binding):
    if not binding:return None
    return {'mode':'indexed_excerpts','input_id':binding['id'],'sources':len(binding['sources']),
        'requirements':len((binding['requirements'] or {}).get('spec_lines',[])),
        'unready_requirements':binding['unready_requirements'],'scope_complete':False,
        'whole_specification_pdf_sent':False}


def attach(project_id,raw):
    """Replace prior book interpretations while retaining full raw provenance."""
    validate(project_id)
    raw=copy.deepcopy(raw);binding=CURRENT.get()
    old=raw.pop('_specification_input',None)
    names={r['name'] for r in (binding or {}).get('sources',[])} | {r['name'] for r in (old or {}).get('sources',[])}
    raw['spec_lines']=[r for r in raw.get('spec_lines',[]) if not r.get('_spec_requirement_id') and r.get('source_file') not in names]
    if binding:
        raw['_specification_input']=copy.deepcopy(binding)
        for row in (binding['requirements'] or {}).get('spec_lines',[]):
            raw['spec_lines'].append({**row,'_spec_requirement_id':row['id'],'_specification_input_id':binding['id']})
    return raw


def annotate_model(model):
    binding=CURRENT.get()
    if not binding:return
    from modules.estimator_guide.model import Flag
    note=f"Specification review is partial: {len(binding['sources'])} indexed source(s), {len((binding['requirements'] or {}).get('spec_lines',[]))} reviewed requirement(s). Input {binding['id']}."
    model.parse_meta.notes=[n for n in model.parse_meta.notes if not n.startswith('Specification review is partial:')]+[note]
    model.flags=[flag for flag in model.flags if flag.id!='specification-partial-review']
    model.flags.append(Flag(id='specification-partial-review',condition='Specification review remains partial',
        why_out_of_bounds='Only selected reviewed excerpts were supplied to AI. Review the full indexed specification before claiming complete scope or absence.',
        refs=[s['name'] for s in binding['sources']],status='needs_review'))


def preserve_reviewed_scope(project_id,model):
    if not CURRENT.get():return
    from modules.estimator_guide.pipeline import load_model
    previous=load_model(project_id)
    if previous is None:return
    by_id={row.id:row for row in model.scope_items}
    for row in previous.scope_items:
        if not row.reviewed:continue
        if row.id not in by_id:
            model.scope_items.append(row.model_copy(deep=True))
        else:
            by_id[row.id].measure=row.measure.model_copy(deep=True)
            by_id[row.id].buildup=copy.deepcopy(row.buildup)
            by_id[row.id].reviewed=True
