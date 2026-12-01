"""Private workflow drafts, version history, and read-only native previews."""
from datetime import timedelta
from copy import deepcopy
import uuid

from fastapi import HTTPException
from optional_deps import Jsonb  # psycopg's, imported on first use

import db
import learning_events as learning
from agent_runtime.receipts import digest
from workflow_dsl import Definition, Inputs, REGISTRY, compile_events, propose, source_action

MAX_WORKFLOWS = 20
MAX_VERSIONS = 20


def clear(conn, org, uid=None):
    conn.execute('DELETE FROM learning_workflows WHERE org_id=%s'+(' AND user_id=%s' if uid else ''),
                 (org, uid) if uid else (org,))


def prune(conn, org, stamp):
    conn.execute('DELETE FROM learning_workflows WHERE org_id=%s AND expires_at<=%s', (org, stamp))
    conn.execute('DELETE FROM learning_workflow_previews WHERE org_id=%s AND retain_until<=%s', (org, stamp))


def _owner(conn, user, *, active=False):
    uid = learning._person(user)
    learning._require_available(allow_disabled=not active)
    policy = learning._policy(conn)
    saved = learning._setting(conn, policy, uid, lock=True)
    if active and (not policy or not policy['enabled'] or not saved or saved['state'] != 'ENABLED' or
                   saved['consent_version'] != learning.CONSENT_VERSION or user.get('role') == 'owner'):
        raise HTTPException(409, 'Current company permission and personal learning consent are required')
    return policy, uid


def _public(row):
    from learning_execution import available
    return {**{k: row[k] for k in ('name','revision','enabled','definition','source_kind','source_digest','created_at','expires_at')},
            'id':str(row['id']), 'state':'DRAFT' if row['enabled'] else 'DISABLED', 'executable':False,
            'approval_available':available(),
            'company_standard': {'id':str(row['company_standard_id']),'revision':row['company_revision'],
                'version':row['company_version']} if row.get('company_standard_id') else None}


def _find(conn, org, uid, identifier):
    row = conn.execute('SELECT * FROM learning_workflows WHERE id=%s AND org_id=%s AND user_id=%s AND expires_at>%s',
                       (identifier, org, uid, learning.now())).fetchone()
    if not row:
        raise HTTPException(404, 'Workflow draft not found')
    return row


def listing(user, *, history=False):
    with db.transaction() as conn:
        policy, uid = _owner(conn, user)
        if not policy:
            return []
        prune(conn, policy['org_id'], learning.now())
        rows = conn.execute('SELECT * FROM learning_workflows WHERE org_id=%s AND user_id=%s ORDER BY created_at DESC LIMIT %s',
                            (policy['org_id'],uid,MAX_WORKFLOWS)).fetchall()
        result = []
        for row in rows:
            public = _public(row)
            if history:
                public['versions'] = conn.execute('''SELECT revision,name,enabled,definition,created_at FROM learning_workflow_versions
                    WHERE workflow_id=%s AND org_id=%s AND user_id=%s ORDER BY revision LIMIT %s''',
                    (row['id'],policy['org_id'],uid,MAX_VERSIONS)).fetchall()
            result.append(public)
        return result


def _source(conn, user, org, uid, kind, identifier):
    from project_access import can_access
    if kind == 'pattern':
        import learning_patterns
        accessible = learning_patterns.listing(user)
        if not any(p['id'] == str(identifier) and p['state'] == 'SAVED_DRAFT' for p in accessible):
            raise HTTPException(404, 'Save an accessible private pattern draft first')
        rows = conn.execute('''SELECT v.* FROM learning_pattern_evidence e JOIN learning_events v ON v.id=e.event_id
            WHERE e.pattern_id=%s AND e.org_id=%s AND e.user_id=%s AND e.occurrence=0
            ORDER BY v.project_seq,v.event_type LIMIT 101''', (identifier, org, uid)).fetchall()
    else:
        session = conn.execute('''SELECT * FROM teaching_sessions WHERE id=%s AND org_id=%s AND user_id=%s
            AND state='FINISHED_DRAFT' AND expires_at>%s''', (identifier,org,uid,learning.now())).fetchone()
        if not session or not can_access(session['project_id'], user, 'read'):
            raise HTTPException(404, 'Save an accessible demonstration draft first')
        rows = conn.execute('''SELECT * FROM learning_events WHERE teaching_session_id=%s AND org_id=%s AND user_id=%s
            ORDER BY project_seq,event_type LIMIT 101''', (identifier,org,uid)).fetchall()
        if len(rows) != session['action_count']:
            raise HTTPException(422, 'Some demonstration records have expired; record a new demonstration')
    if not rows or len(rows) > 100 or any(r['retention_until'] <= learning.now() or
        r['consent_version'] != learning.CONSENT_VERSION or not r['capture_scope'] for r in rows):
        raise HTTPException(422, 'This source is empty, expired or lacks current action detail')
    return rows


def sources(user):
    with db.transaction() as conn:
        policy, uid = _owner(conn, user, active=True)
        org = policy['org_id']
        import learning_patterns
        candidates = [('pattern',p['id']) for p in learning_patterns.listing(user) if p['state'] == 'SAVED_DRAFT']
        candidates += [('teach',r['id']) for r in conn.execute('''SELECT id FROM teaching_sessions
            WHERE org_id=%s AND user_id=%s AND state='FINISHED_DRAFT' AND expires_at>%s
            ORDER BY started_at DESC LIMIT 10''', (org,uid,learning.now())).fetchall()]
        result = []
        for kind, identifier in candidates:
            try:
                rows = _source(conn,user,org,uid,kind,identifier)
            except HTTPException as exc:
                if exc.status_code not in (404,422): raise
                continue
            result.append({'kind':kind, 'id':str(identifier), 'actions':[
                {'index':i, 'event_type':r['event_type'], 'action':source_action(r)[0], 'reason':source_action(r)[1]}
                for i,r in enumerate(rows)]})
        return result


def _compile(conn, user, policy, uid, body):
    rows = _source(conn,user,policy['org_id'],uid,body.source_kind,body.source_id)
    if body.start_index > body.end_index or body.end_index >= len(rows):
        raise HTTPException(422, 'Select a valid consecutive action range')
    selected = rows[body.start_index:body.end_index+1]
    if len({r['project_seq'] for r in selected}) != len(selected):
        raise HTTPException(422, 'Ambiguous multi-action commits cannot be compiled')
    definition, source_digest = compile_events(selected, body.region)
    return {'definition':definition.model_dump(mode='json'), 'source_digest':source_digest,
            'selected_count':len(selected), 'total_count':len(rows), 'executable':False,
            'required_inputs':sorted({p for s in definition.steps for p in REGISTRY[s.action]['inputs']}),
            'notice':'Choose conditions and confirm the inputs each time you use this workflow on a new project.'}


def compile_source(user, body):
    with db.transaction() as conn:
        policy, uid = _owner(conn,user,active=True)
        return _compile(conn,user,policy,uid,body)


def _version(conn, row):
    conn.execute('''INSERT INTO learning_workflow_versions(workflow_id,org_id,user_id,revision,name,enabled,definition,created_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)''',
        (row['id'],row['org_id'],row['user_id'],row['revision'],row['name'],row['enabled'],Jsonb(row['definition']),learning.now()))


def save(user, body):
    with db.transaction() as conn:
        policy, uid = _owner(conn,user,active=True)
        org, stamp = policy['org_id'], learning.now()
        request_hash = digest(body.model_dump(mode='json'))
        old = conn.execute('SELECT * FROM learning_workflows WHERE org_id=%s AND user_id=%s AND request_id=%s',
                           (org,uid,body.request_id)).fetchone()
        if old:
            if old['request_hash'] != request_hash or old['expires_at'] <= stamp:
                raise HTTPException(409, 'Save request changed or expired; start a new save')
            return _public(old)
        compiled = _compile(conn,user,policy,uid,body)
        if body.source_digest != compiled['source_digest']:
            raise HTTPException(409, 'Source changed; compile and review again')
        prune(conn,org,stamp)
        if conn.execute('SELECT count(*) AS n FROM learning_workflows WHERE org_id=%s AND user_id=%s',(org,uid)).fetchone()['n'] >= MAX_WORKFLOWS:
            raise HTTPException(429, 'Twenty workflow drafts are retained. Delete one before saving another.')
        row = conn.execute('''INSERT INTO learning_workflows(id,org_id,user_id,request_id,request_hash,name,definition,
            source_kind,source_digest,created_at,expires_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *''',
            (uuid.uuid4(),org,uid,body.request_id,request_hash,body.name,Jsonb(compiled['definition']),body.source_kind,
             body.source_digest,stamp,stamp+timedelta(days=policy['retention_days']))).fetchone()
        _version(conn,row)
        return _public(row)


def edit(user, identifier, body):
    with db.transaction() as conn:
        policy, uid = _owner(conn,user,active=True)
        row = _find(conn,policy['org_id'],uid,identifier)
        if row['revision'] != body.revision:
            raise HTTPException(409, 'Workflow draft changed; reload before editing')
        if row['revision'] >= MAX_VERSIONS:
            raise HTTPException(429, 'Workflow version limit reached; save a new draft')
        if row.get('company_standard_id') and row['definition'] != body.definition.model_dump(mode='json'):
            raise HTTPException(409, 'A company workflow keeps its published definition; adopt a new version instead')
        row = conn.execute('''UPDATE learning_workflows SET name=%s,enabled=%s,definition=%s,revision=revision+1
            WHERE id=%s RETURNING *''', (body.name,body.enabled,Jsonb(body.definition.model_dump(mode='json')),identifier)).fetchone()
        _version(conn,row)
        return _public(row)


def delete(user, identifier, revision):
    with db.transaction() as conn:
        policy, uid = _owner(conn,user)
        if not policy: raise HTTPException(404, 'Workflow draft not found')
        row = _find(conn,policy['org_id'],uid,identifier)
        if row['revision'] != revision: raise HTTPException(409, 'Workflow draft changed; reload before deleting')
        conn.execute('DELETE FROM learning_workflows WHERE id=%s AND org_id=%s AND user_id=%s',(identifier,policy['org_id'],uid))
        import learning_memory
        learning_memory.cancel_source(conn,policy['org_id'],uid,'workflow',identifier)
    return {'deleted':True}


def context(user, project_id):
    from project_lock import project_write_lock
    from project_access import can_access
    with project_write_lock(project_id), db.transaction() as conn:
        _owner(conn,user,active=True)
        if not can_access(project_id,user,'edit'):
            raise HTTPException(403, 'Project edit permission required')
        rows = conn.execute("SELECT data FROM entities WHERE project_id=%s AND kind='condition' AND NOT deleted ORDER BY id LIMIT 201", (project_id,)).fetchall()
        seq = conn.execute('SELECT seq FROM projects WHERE id=%s',(project_id,)).fetchone()['seq']
        return {'project_id':project_id, 'seq':seq, 'truncated':len(rows)>200, 'conditions':[
            {'id':r['data']['id'],'finish_tag':r['data'].get('finish_tag',''),'trade':r['data'].get('trade','unspecified'),
             'rows':[{'key':v.get('key'),'item':str(v.get('item') or 'Material row')[:120], 'waste_percent':(v.get('waste_pct') or 0)*100}
                     for v in (r['data'].get('buildup') or [])[:100]]} for r in rows[:200]]}


def preview(user, identifier, body):
    from project_lock import project_write_lock
    from project_access import can_access
    with project_write_lock(body.project_id), db.transaction() as conn:
        policy, uid = _owner(conn,user,active=True)
        if not can_access(body.project_id,user,'edit'):
            raise HTTPException(403, 'Project edit permission required')
        row = _find(conn,policy['org_id'],uid,identifier)
        if row['revision'] != body.workflow_revision or not row['enabled']:
            raise HTTPException(409, 'Workflow draft changed or is disabled; reload before previewing')
        seq = conn.execute('SELECT seq FROM projects WHERE id=%s',(body.project_id,)).fetchone()['seq']
        if seq != body.project_seq:
            raise HTTPException(409, 'Project changed; refresh its conditions and review the inputs again')
        result, _ = build_preview(conn, user, row, body)
        return result


def build_preview(conn, user, row, body):
    """Canonical native validation, shared by read-only preview and approved apply.

    Caller holds the project, policy and owner locks and checks the workflow.
    Commands stay internal; only their digest and non-financial diff are public.
    """
    from collab import projection
    import project_scope
    seq = conn.execute('SELECT seq FROM projects WHERE id=%s', (body.project_id,)).fetchone()['seq']
    if seq != body.project_seq:
        raise HTTPException(409, 'Project changed; refresh its conditions and review the inputs again')
    definition = Definition.model_validate(row['definition'])
    import learning_memory
    policy = learning._policy(conn)
    learning_memory.validate_adoption(conn,policy,row)
    learning_memory.validate_inputs(conn,user,definition,body.inputs)
    record = projection.project_record(body.project_id) or {}
    scope = project_scope.projection(record)
    conditions = [r['data'] for r in conn.execute("SELECT data FROM entities WHERE project_id=%s AND kind='condition' AND NOT deleted ORDER BY id LIMIT 2001",(body.project_id,)).fetchall()]
    if len(conditions) > 2000:
        raise HTTPException(422, 'This project exceeds the workflow preview condition limit')
    selected = [c for c in conditions if c['id'] in body.inputs.condition_ids]
    if not scope['legacy_defaults'] and any(c.get('work_package_id') != scope['active_work_package_id'] for c in selected):
        raise HTTPException(422, 'Choose conditions in the active work package')
    commands, changes = propose(definition,body.inputs,conditions,body.project_id,user)
    # Apply field assignments only to a local copy, then reuse the same pure
    # native document guards as ordinary /ops saves. Never call apply_ops.
    from collab.apply import _set
    from collab.team_gate import team
    validate_document = team("ops_api").validate_document
    prior = projection.annotations(body.project_id) or {}
    candidate = deepcopy(prior)
    by_id = {c['id']:c for c in candidate.get('conditions',[])}
    for command in commands:
        for field, value in command['fields'].items():
            _set(by_id[command['id']],field,value)
    validate_document(prior,candidate)
    snapshot = digest({'project_seq':seq,'project':record,'conditions':selected})
    result = {'workflow_id':str(row['id']),'workflow_revision':row['revision'],'project_id':body.project_id,
            'project_seq':seq,'snapshot_digest':snapshot,'proposal_digest':digest({'snapshot':snapshot,
                'workflow':row['definition'],'inputs':body.inputs.model_dump(mode='json'),'commands':commands}),
            'changes':changes,'operation_count':len(commands),'expires_at':learning.now()+timedelta(minutes=15),
            'executable':False,'notice':'Preview only. Your takeoff and estimate are unchanged.'}
    return result, commands
