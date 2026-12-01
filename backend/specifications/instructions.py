"""Human project instructions linked to a server-owned, current citation packet.

This records user direction, not a contract interpretation or authority to skip
the existing domain approval gates. Sources and package scope are rechecked each
time an instruction is selected for an agent turn.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import quote as urlquote

from fastapi import HTTPException
from pydantic import Field, StrictInt

import store, project_scope
from collab import workspace
from deps import actor_fields, is_read_only
from project_access import can_access
from project_lock import project_write_lock

from . import storage, quotes
from .contracts import Contract, digest
from .evidence import Packet

ID_PATTERN=r'^spec-instruction-[a-f0-9]{64}$'
MISSING=object()


class ConfirmRequest(Contract):
    conversation_id: str = Field(pattern=r'^c_[a-f0-9]{16}$')
    turn_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,40}$')
    evidence_id: str = Field(pattern=r'^spec-evidence-[a-f0-9]{64}$')
    instruction: str = Field(min_length=1,max_length=2000)
    operation_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')


class RevokeRequest(Contract):
    base_revision: StrictInt = Field(ge=1)
    operation_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')


class Instruction(Contract):
    schema_version: Literal['opentakeoff.spec_instruction.v1']='opentakeoff.spec_instruction.v1'
    id: str = Field(pattern=ID_PATTERN)
    project_id: str
    conversation_id: str
    turn_id: str
    evidence: Packet
    instruction: str = Field(min_length=1,max_length=2000)
    created_at: str
    actor: dict
    request_hash: str
    receipt_key: str
    state: Literal['confirmed','revoked']='confirmed'
    revision: StrictInt=1
    revocation: dict|None=None


def now():return datetime.now(timezone.utc).isoformat()


def human_editor(project_id,user):
    if user.get('role') not in ('estimator','lead','precon_manager') or is_read_only(user) or not can_access(project_id,user,'edit'):
        raise HTTPException(403,'A human with project editing permission must confirm or revoke instructions')


def validate_packet(project_id,packet):
    packet=Packet.model_validate(packet)
    if packet.project_id!=project_id:raise HTTPException(409,'Evidence belongs to another project')
    scope=project_scope.projection(store.get_project(project_id))
    package=next((p for p in scope['work_packages'] if p['id']==packet.work_package_id),None)
    if package is None or digest(package)!=packet.work_package_stamp:
        raise HTTPException(409,'Work-package scope changed; review the specification evidence again')
    generations={};entries={r['sha256']:r for r in storage.source_entries(project_id)};verified=[]
    for span in packet.spans:
        if span.source_sha256 not in generations:
            generations[span.source_sha256]=storage.load(project_id,span.source_sha256)
        generation=generations[span.source_sha256]
        if generation is None or generation.id!=span.generation_id:
            raise HTTPException(409,'Specification generation changed; retrieve and confirm current evidence')
        proof=quotes.verify(generation,span.clause_id,span.quote,start_offset=span.start_offset)
        if proof['end_offset']!=span.end_offset:raise HTTPException(409,'Source span changed')
        pages=sorted({c['page_ordinal'] for c in proof['citations']})
        verified.append({**span.model_dump(mode='json'),'source_name':entries[span.source_sha256]['name'],
            'page_ordinals':pages,'source_url':f'/api/projects/{urlquote(project_id,safe="")}/specifications/source?source_sha256={span.source_sha256}#page={pages[0]}'})
    return package,verified


def preview(project_id,user,conversation_id,turn_id):
    import main
    conversation=main._assistant_find_history(project_id,user,conversation_id)
    turn=next((t for t in (conversation or {}).get('turns',[]) if t.get('id')==turn_id),None)
    if turn is None:raise HTTPException(404,'Your saved conversation turn was not found')
    if turn.get('error') or turn.get('stopped') or not turn.get('specification_evidence'):
        raise HTTPException(409,'This turn has no completed, checked specification evidence')
    try:packet=Packet.model_validate(turn['specification_evidence'])
    except ValueError:raise HTTPException(409,'Saved specification evidence is invalid') from None
    package,spans=validate_packet(project_id,packet)
    return {'evidence_id':packet.id,'project_id':project_id,'work_package_id':package['id'],
            'work_package_label':package['label'],'spans':spans,'warnings':list(packet.warnings),
            'execution_authority':'context_only','estimate_scope_accepted':False},packet


def folder(project_id):return storage.root(project_id)/'instructions'


def path(project_id,identifier):
    import re
    if not re.fullmatch(ID_PATTERN,identifier):raise HTTPException(422,'Invalid instruction identity')
    return folder(project_id)/(identifier+'.json')


def load(project_id,identifier,*,missing_ok=False):
    location=path(project_id,identifier)
    wrapper=workspace.read_json(location,MISSING)
    if wrapper is MISSING and (workspace.enabled() or not location.exists()):
        if missing_ok:return None
        raise HTTPException(404,'Project instruction not found')
    try:
        if not isinstance(wrapper,dict) or digest(wrapper['record'])!=wrapper['sha256']:raise ValueError('digest')
        record=Instruction.model_validate(wrapper['record'])
        if record.id!=identifier or record.project_id!=project_id or record.evidence.project_id!=project_id:
            raise ValueError('ownership')
        if (record.state=='confirmed' and (record.revision!=1 or record.revocation is not None)) or (
                record.state=='revoked' and (record.revision!=2 or not record.revocation)):
            raise ValueError('history')
        return record
    except (ValueError,TypeError,KeyError):raise HTTPException(409,'Project instruction history is corrupt; restore it before editing') from None


def save(project_id,record):
    payload=record.model_dump(mode='json')
    workspace.write_json(path(project_id,record.id),{'sha256':digest(payload),'record':payload})


def view(project_id,record,*,include_evidence=False):
    state=record.state;reason=None;spans=[]
    if state=='confirmed':
        try:_,spans=validate_packet(project_id,record.evidence)
        except HTTPException as error:
            if error.status_code not in (404,409,422):raise
            state='needs_review';reason='Source evidence or work-package scope is no longer current'
    result={'id':record.id,'instruction':record.instruction,'state':state,'revision':record.revision,
            'created_at':record.created_at,'actor':record.actor,'work_package_id':record.evidence.work_package_id,
            'evidence_id':record.evidence.id,'reason':reason,'warnings':list(record.evidence.warnings),
            'execution_authority':'context_only','estimate_scope_accepted':False}
    active=project_scope.projection(store.get_project(project_id))['active_work_package_id']
    result['can_use']=state=='confirmed' and active==record.evidence.work_package_id
    if include_evidence:result['spans']=spans  # stale/revoked instructions never serve old text as current evidence
    return result


def confirm(project_id,user,body):
    human_editor(project_id,user)
    if not body.instruction.strip():raise HTTPException(422,'Enter the instruction you want the agent to follow')
    with project_write_lock(project_id):
        human_editor(project_id,user)
        actor=actor_fields(user);receipt=digest({'actor':actor,'operation_id':body.operation_id})
        identifier='spec-instruction-'+digest({'project_id':project_id,'receipt':receipt})
        previous=load(project_id,identifier,missing_ok=True)
        request_hash=digest(body.model_dump(mode='json'))
        if previous:
            if previous.request_hash!=request_hash:raise HTTPException(409,'Instruction operation identity reused with different input')
            attach(project_id,user,previous)
            return view(project_id,previous,include_evidence=True)
        _,packet=preview(project_id,user,body.conversation_id,body.turn_id)
        if packet.id!=body.evidence_id:raise HTTPException(409,'The displayed evidence changed; reload its preview')
        paths=workspace.document_paths(folder(project_id)) if workspace.enabled() else list(folder(project_id).glob('spec-instruction-*.json'))
        if len(paths)>=10000:raise HTTPException(409,'Instruction history capacity reached; archive it before adding more')
        record=Instruction(id=identifier,project_id=project_id,conversation_id=body.conversation_id,
            turn_id=body.turn_id,evidence=packet,instruction=body.instruction,created_at=now(),actor=actor,
            request_hash=request_hash,receipt_key=receipt)
        save(project_id,record)
        attach(project_id,user,record)
        return view(project_id,record,include_evidence=True)


def attach(project_id,user,record):
    import main,assistant_history
    conversation=main._assistant_find_history(project_id,user,record.conversation_id)
    if conversation:
        assistant_history.attach_spec_instruction(project_id,conversation['user'],record.conversation_id,
            record.turn_id,record.evidence.id,record.id)


def revoke(project_id,identifier,user,body):
    human_editor(project_id,user)
    with project_write_lock(project_id):
        human_editor(project_id,user);record=load(project_id,identifier)
        fingerprint=digest({'actor':actor_fields(user),**body.model_dump(mode='json')})
        if record.revocation and record.revocation.get('request_hash')==fingerprint:
            return view(project_id,record)
        if record.state!='confirmed' or body.base_revision!=record.revision:
            raise HTTPException(409,'Instruction already changed; reload it before revoking')
        record=record.model_copy(update={'state':'revoked','revision':2,
            'revocation':{'actor':actor_fields(user),'at':now(),'request_hash':fingerprint}})
        save(project_id,record)
        return view(project_id,record)


def inventory(project_id,*,offset=0,limit=20,budget=8000):
    from .reads import serialized_size
    root=folder(project_id)
    paths=sorted(workspace.document_paths(root) if workspace.enabled() else root.glob('spec-instruction-*.json'))
    result={'instructions':[],'total':len(paths),'next_offset':None,'blocked_instruction_id':None,
            'omitted_due_to_budget':False,'execution_authority':'context_only'}
    for p in paths[offset:offset+limit]:
        row=view(project_id,load(project_id,Path(p).stem))
        row={k:row[k] for k in ('id','state','revision','created_at','work_package_id','evidence_id','can_use')}
        attempt={**result,'instructions':result['instructions']+[row],'next_offset':offset+len(result['instructions'])+1,
                 'blocked_instruction_id':row['id']}
        if serialized_size(attempt)>budget:
            result.update(omitted_due_to_budget=True,blocked_instruction_id=row['id']);break
        result['instructions'].append(row)
    processed=offset+len(result['instructions'])
    if processed<len(paths):result['next_offset']=processed
    return result


def read_context(project_id,identifier,user):
    """The model gets the full human direction and source anchors, without bulk quotes."""
    value=context(project_id,identifier,user)
    value['source_refs']=[{k:s[k] for k in ('source_sha256','generation_id','clause_id','start_offset','end_offset')} for s in value.pop('spans')]
    value['source_text_omitted']=True
    import json
    if len(json.dumps(value,ensure_ascii=False,separators=(',',':')).encode())>12000:
        raise HTTPException(422,'Instruction references exceed this response allowance; review a smaller instruction')
    return value


def context(project_id,identifier,user):
    if not user or not can_access(project_id,user,'read'):raise HTTPException(403,'Project access required')
    record=load(project_id,identifier);result=view(project_id,record,include_evidence=True)
    active=project_scope.projection(store.get_project(project_id))['active_work_package_id']
    if result['state']!='confirmed' or active!=result['work_package_id']:
        raise HTTPException(409,'Instruction is revoked, stale or belongs to a different active work package; review it before continuing')
    import json
    if len(json.dumps(result,ensure_ascii=False,separators=(',',':')).encode())>24000:
        raise HTTPException(409,'Confirmed source context exceeds this turn allowance; confirm a smaller set of passages')
    return result


def check_agent_context(project_id,identifier,token):
    from agent_runtime.tool_catalog import principal
    return context(project_id,identifier,principal(token))
