"""Owner-private, explicitly approved workflows over the native canvas transaction.

Lock order: project -> canvas lock -> policy SHARE -> owner UPDATE -> workflow SHARE -> preview
UPDATE. Consent/workflow deletion starts at policy/owner and never locks projects.
Native operations, grant consumption, and the retry receipt commit together.
"""
from contextlib import contextmanager
from datetime import timedelta
import os
import secrets
from types import SimpleNamespace
import uuid

from fastapi import HTTPException
from optional_deps import Jsonb  # psycopg's, imported on first use

import db
import learning_events as learning
import learning_workflows as workflows
from agent_runtime.receipts import digest
from collab import context, identity
from project_access import can_access
from project_lock import project_write_lock
from workflow_dsl import Inputs


def available():
    return learning.available() and os.getenv('OTP_LEARNING_EXECUTION_ENABLED') == '1'


def _human(user):
    uid = learning._person(user)
    verified = context.ACTOR.get() or {}
    if not available():
        raise HTTPException(409, 'Workflow execution is not enabled for this workspace')
    if (user.get('role') == 'owner' or verified.get('actor_kind') != 'user' or
            identity.user_id(verified.get('user') or {}) != uid):
        raise HTTPException(403, 'Workflow approval and execution require an authenticated editing seat')
    current = identity.by_id(uid)
    if not current or current and current['role'] == 'owner':
        raise HTTPException(403, 'Your editing seat is no longer active')
    return uid


def _access(pid, user):
    current = identity.by_id(identity.user_id(user))
    rank = {'owner':0, 'estimator':1, 'lead':2, 'precon_manager':3}
    if current and rank.get(current['role'],0) < rank.get(user['role'],0):
        user = {**user, 'role':current['role']}
    if not can_access(pid, user, 'edit'):
        raise HTTPException(403, 'Project edit permission required')
    from bid_freeze import guard_locked
    guard_locked(pid)  # This contract does not authorize submitted-bid overrides.


def _workflow(conn, policy, uid, identifier):
    row = conn.execute('''SELECT * FROM learning_workflows WHERE id=%s AND org_id=%s
        AND user_id=%s AND expires_at>%s FOR SHARE''',
        (identifier, policy['org_id'], uid, learning.now())).fetchone()
    if not row or not row['enabled']:
        raise HTTPException(409, 'Workflow changed or is unavailable; create a new preview')
    return row


def _binding(conn, policy, uid, row, body):
    setting = learning._setting(conn, policy, uid)
    targets = conn.execute('''SELECT id,version FROM entities WHERE project_id=%s
        AND kind='condition' AND NOT deleted AND id=ANY(%s) ORDER BY id''',
        (body.project_id, body.inputs.condition_ids)).fetchall()
    return {'policy_revision':policy['revision'], 'consent_revision':setting['revision'],
            'workflow_revision':row['revision'], 'workflow_digest':digest(row['definition']),
            'targets':targets}


def _approval_digest(preview, binding):
    return digest({'proposal_digest':preview['proposal_digest'], 'changes':preview['changes'], 'binding':binding})


def create(user, body):
    _human(user)
    with project_write_lock(body.project_id), db.transaction() as conn:
        policy, uid = workflows._owner(conn, user, active=True)
        _access(body.project_id, user)
        request_hash = digest(body.model_dump(mode='json'))
        old = conn.execute('''SELECT * FROM learning_workflow_previews
            WHERE org_id=%s AND user_id=%s AND request_id=%s''',
            (policy['org_id'], uid, body.request_id)).fetchone()
        if old:
            if old['request_hash'] != request_hash or old['expires_at'] <= learning.now():
                raise HTTPException(409, 'Preview request changed or expired; create a new preview')
            return old['preview']
        row = _workflow(conn, policy, uid, body.workflow_id)
        if row['revision'] != body.workflow_revision:
            raise HTTPException(409, 'Workflow changed; reload before previewing')
        preview, commands = workflows.build_preview(conn, user, row, body)
        if not commands:
            raise HTTPException(422, 'These inputs would not change any conditions')
        binding = _binding(conn, policy, uid, row, body)
        stamp = learning.now()
        expires = min(stamp + timedelta(minutes=15), row['expires_at'])
        identifier = uuid.uuid4()
        preview = {**preview, 'id':str(identifier), 'expires_at':expires.isoformat(),
                   'approval_digest':_approval_digest(preview, binding),
                   'notice':'Review every change, then approve this exact preview before applying.'}
        # JSON dates from the older preview API are normalized above. Do not retain
        # commands: they contain unchanged financial fields. Recompute them on apply.
        conn.execute('DELETE FROM learning_workflow_previews WHERE org_id=%s AND user_id=%s AND retain_until<=%s',
                     (policy['org_id'], uid, stamp))
        count = conn.execute('SELECT count(*) AS n FROM learning_workflow_previews WHERE org_id=%s AND user_id=%s',
                             (policy['org_id'], uid)).fetchone()['n']
        if count >= 1000:
            raise HTTPException(429, 'Workflow preview retention limit reached; delete unused workflow drafts')
        conn.execute('''INSERT INTO learning_workflow_previews
            (id,org_id,user_id,workflow_id,project_id,request_id,request_hash,inputs,preview,binding,created_at,expires_at,retain_until)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
            (identifier,policy['org_id'],uid,row['id'],body.project_id,body.request_id,request_hash,
             Jsonb(body.inputs.model_dump(mode='json')),Jsonb(preview),Jsonb(binding),stamp,expires,
             min(row['expires_at'],stamp+timedelta(days=policy['retention_days']))))
        return preview


@contextmanager
def _locked(user, identifier):
    import main
    uid = _human(user)
    # Only discover the owner's project here. No mutable decision is made until
    # it is read again under all locks and the pinned organization is verified.
    with db.read_connection() as conn:
        found = conn.execute('SELECT project_id FROM learning_workflow_previews WHERE id=%s AND user_id=%s',
                             (identifier,uid)).fetchone()
    if not found:
        raise HTTPException(404, 'Workflow preview not found')
    with project_write_lock(found['project_id']), main._ANN_LOCK, db.transaction() as conn:
        policy, uid = workflows._owner(conn, user, active=True)
        _access(found['project_id'], user)
        # The owner lock serializes this with workflow edits/deletion.
        found = conn.execute('SELECT workflow_id FROM learning_workflow_previews WHERE id=%s AND org_id=%s AND user_id=%s',
                             (identifier,policy['org_id'],uid)).fetchone()
        if not found:
            raise HTTPException(404, 'Workflow preview not found')
        workflow = _workflow(conn, policy, uid, found['workflow_id'])
        saved = conn.execute('SELECT * FROM learning_workflow_previews WHERE id=%s FOR UPDATE', (identifier,)).fetchone()
        yield conn, policy, uid, workflow, saved


def _validate(conn, policy, uid, user, workflow, saved, approval_digest):
    if saved['expires_at'] <= learning.now():
        raise HTTPException(409, 'Preview expired; create and review a new preview')
    body = SimpleNamespace(project_id=saved['project_id'],project_seq=saved['preview']['project_seq'],
                           inputs=Inputs.model_validate(saved['inputs']))
    preview, commands = workflows.build_preview(conn,user,workflow,body)
    binding = _binding(conn,policy,uid,workflow,body)
    if (binding != saved['binding'] or preview['proposal_digest'] != saved['preview']['proposal_digest'] or
            preview['changes'] != saved['preview']['changes'] or
            not secrets.compare_digest(_approval_digest(preview,binding),approval_digest) or
            approval_digest != saved['preview']['approval_digest']):
        raise HTTPException(409, 'Preview dependencies changed; create and review a new preview')
    return commands


def approve(user, identifier, body):
    with _locked(user,identifier) as (conn,policy,uid,workflow,saved):
        _validate(conn,policy,uid,user,workflow,saved,body.approval_digest)
        if saved['receipt']:
            raise HTTPException(409, 'This preview has already been applied')
        if saved['approval_request_id']:
            if saved['approval_request_id'] != body.request_id:
                raise HTTPException(409, 'This preview already has an approval; create a new preview')
            nonce = saved['nonce']
        else:
            nonce = secrets.token_urlsafe(32)
            conn.execute('''UPDATE learning_workflow_previews SET approval_request_id=%s,nonce=%s,approved_at=%s
                WHERE id=%s''', (body.request_id,nonce,learning.now(),identifier))
        return {'preview_id':str(identifier),'approval_digest':body.approval_digest,
                'nonce':nonce,'expires_at':saved['expires_at'],'approved':True}


def apply(user, identifier, body):
    with _locked(user,identifier) as (conn,policy,uid,workflow,saved):
        request_hash = digest(body.model_dump(mode='json'))
        if not saved['nonce'] or not secrets.compare_digest(saved['nonce'],body.nonce):
            raise HTTPException(409, 'An explicit approval for this preview is required')
        if saved['receipt']:
            if saved['apply_request_id'] == body.request_id and saved['apply_hash'] == request_hash:
                return saved['receipt']
            raise HTTPException(409, 'Approval already consumed by another request')
        commands = _validate(conn,policy,uid,user,workflow,saved,body.approval_digest)
        from collab.team_gate import team
        Batch = team("ops_api").Batch
        save = team("ops_api").save
        group = 'workflow:'+str(identifier)
        commands = [{**command,'group_id':group,'client_op_id':str(uuid.uuid5(identifier,str(i)))}
                    for i,command in enumerate(commands)]
        # Attribution remains the authenticated human; derived prevents teaching
        # the recorder its own replay. All native revision writes share this group.
        token = context.ACTOR.set({**context.actor(),'group_id':group,'derived':True})
        try:
            result = save(saved['project_id'],Batch(base_seq=saved['preview']['project_seq'],ops=commands),user)
        finally:
            context.ACTOR.reset(token)
        receipt = {'preview_id':str(identifier),'project_id':saved['project_id'],
                   'seq':result['seq'],'rev':result['rev'],'group_id':group,
                   'operation_count':len(commands),'applied':True}
        conn.execute('''UPDATE learning_workflow_previews SET apply_request_id=%s,apply_hash=%s,receipt=%s WHERE id=%s''',
                     (body.request_id,request_hash,Jsonb(receipt),identifier))
        return receipt


def export(conn, policy, uid, user):
    rows = conn.execute('''SELECT preview,approved_at,receipt FROM learning_workflow_previews
        WHERE org_id=%s AND user_id=%s AND retain_until>%s ORDER BY created_at LIMIT 1000''',
        (policy['org_id'],uid,learning.now())).fetchall()
    return [row for row in rows if can_access(row['preview']['project_id'],user,'read')]
