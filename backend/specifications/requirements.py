"""Source-backed interpretation proposals, with separate human review.

Quote validation proves indexed wording only. An accepted interpretation does
not accept estimate scope or prove that all project requirements were found.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
import re

from fastapi import HTTPException
from pydantic import Field, StrictBool, StrictInt, model_validator

import project_scope, store
from collab import workspace
from deps import actor_fields, is_read_only
from project_access import can_access
from project_lock import project_write_lock

from . import evidence, instructions, quotes, storage
from .contracts import Contract, digest
from .reads import context_ids, serialized_size

ID = r'^spec-requirement-[a-f0-9]{64}$'
Category = Literal['material','execution','performance','testing','submittal','warranty','responsibility','scheduling','quality','other']
State = Literal['proposed','accepted','rejected','deferred']
MISSING = object()


class ProposeRequest(Contract):
    work_package_id: str = Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$')
    work_package_stamp: str = Field(pattern=r'^[a-f0-9]{64}$')
    interpretation: str = Field(min_length=1,max_length=1500)
    category: Category = 'other'
    spans: tuple[evidence.Span,...] = Field(min_length=1,max_length=12)
    operation_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')

    @model_validator(mode='after')
    def meaningful(self):
        if not self.interpretation.strip():raise ValueError('interpretation must not be blank')
        if sum(len(s.quote.encode()) for s in self.spans)>8000:raise ValueError('source excerpts exceed 8000 bytes')
        return self


class ReviewRequest(Contract):
    decision: Literal['accepted','rejected','deferred']
    base_revision: StrictInt = Field(ge=1)
    note: str = Field(min_length=1,max_length=1000)
    checked_original: StrictBool = False
    operation_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')

    @model_validator(mode='after')
    def acknowledge(self):
        if not self.note.strip():raise ValueError('record a review reason')
        if self.decision=='accepted' and self.checked_original is not True:
            raise ValueError('acceptance requires checking the original source')
        return self


class Decision(Contract):
    revision: StrictInt = Field(ge=2)
    request_digest: str
    receipt_key: str
    decision: Literal['accepted','rejected','deferred']
    note: str
    checked_original: StrictBool
    actor: dict
    at: str


class Requirement(Contract):
    schema_version: Literal['opentakeoff.spec_requirement.v1']='opentakeoff.spec_requirement.v1'
    id: str = Field(pattern=ID)
    project_id: str
    interpretation: str
    category: Category
    evidence: evidence.Packet
    source_context_complete: bool
    request_digest: str
    actor: dict
    created_at: str
    revision: StrictInt = 1
    state: State = 'proposed'
    decisions: tuple[Decision,...] = ()

    @model_validator(mode='after')
    def history(self):
        if [d.revision for d in self.decisions]!=list(range(2,self.revision+1)):
            raise ValueError('review history must be contiguous')
        if len({d.receipt_key for d in self.decisions})!=len(self.decisions):raise ValueError('duplicate review operation')
        if self.state!=(self.decisions[-1].decision if self.decisions else 'proposed'):raise ValueError('review state mismatch')
        if any(d.decision=='accepted' and not d.checked_original for d in self.decisions):raise ValueError('unchecked acceptance')
        if self.evidence.project_id!=self.project_id:raise ValueError('foreign evidence')
        return self


def now():return datetime.now(timezone.utc).isoformat()
def folder(project_id):return storage.root(project_id)/'requirements'


def path(project_id,identifier):
    if not re.fullmatch(ID,identifier):raise HTTPException(422,'Invalid requirement identity')
    return folder(project_id)/(identifier+'.json')


def load(project_id,identifier,*,missing_ok=False):
    location=path(project_id,identifier);wrapper=workspace.read_json(location,MISSING)
    if wrapper is MISSING and (workspace.enabled() or not location.exists()):
        if missing_ok:return None
        raise HTTPException(404,'Requirement proposal not found')
    try:
        if not isinstance(wrapper,dict) or digest(wrapper['record'])!=wrapper['sha256']:raise ValueError('checksum')
        row=Requirement.model_validate(wrapper['record'])
        if row.id!=identifier or row.project_id!=project_id:raise ValueError('foreign record')
        return row
    except (ValueError,TypeError,KeyError):raise HTTPException(409,'Requirement history is corrupt; restore it before editing') from None


def save(project_id,row):
    data=row.model_dump(mode='json');workspace.write_json(path(project_id,row.id),{'sha256':digest(data),'record':data})


def package_context(project_id):
    package=project_scope.active_package(store.get_project(project_id))
    if package is None:raise HTTPException(409,'Select a work package before proposing requirements')
    return package,digest(package)


def writable(project_id,user):
    if is_read_only(user) or not can_access(project_id,user,'edit'):raise HTTPException(403,'Project editing permission required')


def make_packet(project_id,package,spans):
    # This closure covers observed structural links, not every contractual
    # provision that an estimator might determine applies across the project.
    generations={};verified=[];warnings=set();ranges={}
    for span in spans:
        if span.source_sha256 not in generations:generations[span.source_sha256]=storage.load(project_id,span.source_sha256)
        generation=generations[span.source_sha256]
        if generation is None or generation.id!=span.generation_id:raise HTTPException(409,'Source generation changed; read the current evidence')
        proof=quotes.verify(generation,span.clause_id,span.quote,start_offset=span.start_offset)
        if proof['end_offset']!=span.end_offset:raise HTTPException(422,'Source span end does not match')
        verified.append(proof)
        ranges.setdefault((span.source_sha256,span.clause_id),[]).append((span.start_offset,span.end_offset))
    covered=set()
    for (sha,identifier),parts in ranges.items():
        end=0
        for start,stop in sorted(parts):
            if start>end:break
            end=max(end,stop)
        clause=next(c for c in generations[sha].clauses if c.id==identifier)
        if end==len(clause.text_raw):covered.add((sha,identifier))
    complete=True
    for proof in verified:
        sha=proof['source_sha256'];identifier=proof['clause_id'];generation=generations[sha]
        if (sha,identifier) not in covered:
            complete=False;warnings.add('A quoted clause is incomplete; read all of it before relying on the interpretation.')
        if any((sha,c) not in covered for c in context_ids(generation,identifier)):
            complete=False;warnings.add('Governing or related clauses are missing from this proposal.')
        clause=next(c for c in generation.clauses if c.id==identifier)
        missing_references=any(ref.kind!='section' or ref.status!='resolved_in_source' or not ref.target_section_ids
            or any((sha,c.id) not in covered for c in generation.clauses if c.section_id in ref.target_section_ids)
            for ref in clause.references)
        if missing_references:
            complete=False;warnings.add('Referenced sections or standards require separate review; reference completeness is not established.')
        if not generation.coverage()['source_read_complete'] or proof['quality_flags']:
            warnings.add('The source still has unread pages or quality flags; compare the original PDF.')
        if any(c['reading_origin'] in ('ocr','mixed','unknown') for c in proof['citations']):
            warnings.add('Some wording comes from OCR or an uncertain text layer; check the original page.')
        if any(b.table_cells for b in generation.blocks if b.id in clause.block_ids):
            warnings.add('Check table rows, columns and headers in the original source.')
    try:packet=evidence.Packet.model_validate(evidence.create(project_id,package,verified,warnings))
    except ValueError:raise HTTPException(422,'Requirement evidence contains duplicate or invalid source spans') from None
    return packet,complete


def view(project_id,row,*,include_evidence=False):
    current=True;spans=[];reason=None
    try:package,spans=instructions.validate_packet(project_id,row.evidence)
    except HTTPException as error:
        if error.status_code not in (404,409,422):raise
        current=False;reason='Source evidence or work-package scope changed'
    scope=project_scope.projection(store.get_project(project_id));active=scope['active_work_package_id']
    label=next((p['label'] for p in scope['work_packages'] if p['id']==row.evidence.work_package_id),row.evidence.work_package_id)
    result={'id':row.id,'interpretation':row.interpretation,'category':row.category,
        'state':row.state if current else 'needs_review','recorded_state':row.state,'revision':row.revision,
        'work_package_id':row.evidence.work_package_id,'work_package_label':label,'work_package_stamp':row.evidence.work_package_stamp,
        'created_at':row.created_at,'actor':row.actor,'reason':reason,'source_context_complete':row.source_context_complete,
        'can_use':current and row.state=='accepted' and active==row.evidence.work_package_id and row.source_context_complete,
        'warnings':list(row.evidence.warnings),'review':row.decisions[-1].model_dump(mode='json') if row.decisions else None,
        'interpretation_verified':False,'estimate_scope_accepted':False,'scope_complete':False,'execution_authority':'context_only'}
    if include_evidence:result['spans']=spans
    return result


def propose(project_id,body,user):
    with project_write_lock(project_id):
        writable(project_id,user)
        package,stamp=package_context(project_id)
        if body.work_package_id!=package['id'] or body.work_package_stamp!=stamp:
            raise HTTPException(409,'Work-package scope changed; reload before proposing a requirement')
        actor=actor_fields(user);identifier='spec-requirement-'+digest({'project_id':project_id,'actor':actor,'operation_id':body.operation_id})
        previous=load(project_id,identifier,missing_ok=True);fingerprint=digest(body.model_dump(mode='json'))
        if previous:
            if previous.request_digest!=fingerprint:raise HTTPException(409,'Requirement operation identity was reused with different input')
            return view(project_id,previous)
        packet,complete=make_packet(project_id,package,body.spans)
        row=Requirement(id=identifier,project_id=project_id,interpretation=body.interpretation,category=body.category,
            evidence=packet,source_context_complete=complete,request_digest=fingerprint,actor=actor,created_at=now())
        save(project_id,row)
        return view(project_id,row)


def review(project_id,identifier,body,user):
    with project_write_lock(project_id):
        instructions.human_editor(project_id,user)
        row=load(project_id,identifier)
        actor=actor_fields(user);key=digest({'actor':actor,'operation_id':body.operation_id});fingerprint=digest(body.model_dump(mode='json'))
        previous=next((d for d in row.decisions if d.receipt_key==key),None)
        if previous:
            if previous.request_digest!=fingerprint:raise HTTPException(409,'Review operation identity reused with different input')
            return view(project_id,row,include_evidence=True)
        if body.base_revision!=row.revision:raise HTTPException(409,'Requirement review changed; reload before deciding')
        if body.decision=='accepted':
            instructions.validate_packet(project_id,row.evidence)
            if project_scope.projection(store.get_project(project_id))['active_work_package_id']!=row.evidence.work_package_id:
                raise HTTPException(409,'Select this requirement work package before accepting it')
        if len(row.decisions)>=100:raise HTTPException(409,'Requirement review history limit reached')
        decision=Decision(revision=row.revision+1,request_digest=fingerprint,receipt_key=key,decision=body.decision,
            note=body.note,checked_original=body.checked_original,actor=actor,at=now())
        saved=Requirement.model_validate({**row.model_dump(),'revision':decision.revision,'state':body.decision,'decisions':(*row.decisions,decision)})
        save(project_id,saved)
        return view(project_id,saved,include_evidence=True)


def inventory(project_id,*,offset=0,limit=20,budget=8000):
    if offset<0 or not 1<=limit<=40 or not 1024<=budget<=12000:raise HTTPException(422,'Invalid requirement inventory bounds')
    package,stamp=package_context(project_id)
    root=folder(project_id);paths=sorted(workspace.document_paths(root) if workspace.enabled() else root.glob('spec-requirement-*.json'))
    result={'requirements':[],'total':len(paths),'offset':offset,'next_offset':None,'blocked_requirement_id':None,
        'omitted_due_to_budget':False,'work_package_id':package['id'],'work_package_stamp':stamp,'scope_complete':False}
    for p in paths[offset:offset+limit]:
        row=view(project_id,load(project_id,Path(p).stem))
        row={**{k:row[k] for k in ('id','category','state','recorded_state','revision','work_package_id','can_use','source_context_complete')},
             'summary':row['interpretation'][:120]+('…' if len(row['interpretation'])>120 else '')}
        attempt={**result,'requirements':result['requirements']+[row],'next_offset':offset+len(result['requirements'])+1,
            'blocked_requirement_id':row['id']}
        if serialized_size(attempt)>budget:result.update(blocked_requirement_id=row['id'],omitted_due_to_budget=True);break
        result['requirements'].append(row)
    count=offset+len(result['requirements'])
    if count<len(paths):result['next_offset']=count
    return result


def detail(project_id,identifier):
    result=view(project_id,load(project_id,identifier),include_evidence=True)
    if serialized_size(result)>24000:raise HTTPException(422,'Requirement evidence exceeds the review envelope')
    return result


def context(project_id,identifier):
    result=detail(project_id,identifier)
    result['source_refs']=[{k:s[k] for k in ('source_sha256','generation_id','clause_id','start_offset','end_offset')} for s in result.pop('spans')]
    result['source_text_omitted']=True
    if serialized_size(result)>12000:raise HTTPException(422,'Requirement references exceed the tool response envelope')
    return result


def legacy_input(project_id,identifiers):
    """Bounded compatibility handoff; no PDF, model call or estimate write.

    Consumers must recheck this immediately before use. The binding is evidence,
    not durable job/admission authority. The paid extractor cutover is separate.
    """
    with project_write_lock(project_id):
        return _legacy_input(project_id,identifiers)


def _legacy_input(project_id,identifiers):
    if not 1<=len(identifiers)<=12 or len(set(identifiers))!=len(identifiers):raise HTTPException(422,'Choose 1–12 distinct requirements')
    rows=[];bindings=[]
    for identifier in identifiers:
        row=load(project_id,identifier);current=view(project_id,row,include_evidence=True)
        if not current['can_use']:raise HTTPException(409,'Requirement is unaccepted, stale, out of scope or missing governing context')
        primary=current['spans'][0]
        generation=storage.load(project_id,primary['source_sha256'])
        if generation is None or generation.id!=primary['generation_id']:
            raise HTTPException(409,'Source generation changed while preparing requirement input')
        clause=next((c for c in generation.clauses if c.id==primary['clause_id']),None)
        if clause is None:raise HTTPException(409,'Source clause changed while preparing requirement input')
        section=next((s for s in generation.sections if s.id==clause.section_id),None)
        rows.append({'id':row.id,'section':section.number if section else '',
            'source_file':primary['source_name'],'page':primary['page_ordinals'][0],
            'requirement_type':row.category,'text':row.interpretation,'confidence':'low'})
        table_context = []
        seen_tables = set()
        from .reads import clause_item
        for span in current['spans']:
            span_generation = storage.load(project_id, span['source_sha256'])
            if span_generation is None or span_generation.id != span['generation_id']:
                raise HTTPException(409, 'Source generation changed while preparing table evidence')
            source_clause = next(c for c in span_generation.clauses if c.id == span['clause_id'])
            for table in clause_item(span_generation, source_clause).get('tables', []):
                identity = (span['source_sha256'], table['block_id'])
                if identity in seen_tables:
                    continue
                seen_tables.add(identity)
                table_context.append({'source_sha256': span['source_sha256'],
                    'generation_id': span['generation_id'], 'clause_id': span['clause_id'],
                    'source_name': span['source_name'], **table,
                    'notice': 'Complete source table cells are context for the cited quote; they are not additional accepted requirements.'})
        bindings.append({'requirement_id':row.id,'revision':row.revision,'evidence_id':row.evidence.id,
            'work_package_stamp':row.evidence.work_package_stamp,'row_ordinal':len(rows)-1,
            'legacy_location_basis':'first_selected_source_span','spans':current['spans'],'warnings':current['warnings'],
            **({'source_tables': table_context} if table_context else {})})
    result={'schema':'opentakeoff.spec_legacy_input.v1','adapter':'flooring.spec_lines.v1','spec_lines':rows,'bindings':bindings,
        'estimate_scope_accepted':False,'scope_complete':False,'interpretation_verified':False,'contains_pdf':False,'execution_authority':'context_only'}
    result['binding_id']='spec-input-'+digest(result)
    if serialized_size(result)>24000:raise HTTPException(422,'Selected requirements exceed the legacy input envelope')
    return result


def validate_legacy_input(project_id,packet):
    """Re-capture server truth before a consumer uses a retained handoff."""
    try:
        if not isinstance(packet,dict) or serialized_size(packet)>24000:raise ValueError('packet')
        identifiers=[entry['requirement_id'] for entry in packet['bindings']]
        current=legacy_input(project_id,identifiers)
        if digest(current)!=digest(packet):raise ValueError('changed')
        return current
    except (ValueError,TypeError,KeyError):
        raise HTTPException(409,'Requirement input changed; prepare a fresh handoff') from None
