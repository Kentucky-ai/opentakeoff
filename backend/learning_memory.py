"""Typed private memory and deliberately shared, versioned company standards.

Memory recommends inputs; only the existing native approval path changes projects.
Publication requests are immutable snapshots, not access to a colleague's records.
"""
from datetime import timedelta
import os
import uuid

from fastapi import HTTPException
from optional_deps import Jsonb  # psycopg's, imported on first use

import db
import learning_events as learning
import learning_workflows as workflows
from agent_runtime.receipts import digest
from collab import context, identity
from learning_memory_types import Scope
from workflow_dsl import Definition

MAX_RECORDS = 20


def _standards_lock(conn, org, *, exclusive=False):
    # Protect an empty scope as well as an existing row: a new company default
    # cannot slip in between private-preference validation and native commit.
    function = 'pg_advisory_xact_lock' if exclusive else 'pg_advisory_xact_lock_shared'
    conn.execute('SELECT '+function+'(hashtextextended(%s,0))',('learning-standards:'+org,))


def available():
    return learning.available() and os.getenv('OTP_LEARNING_MEMORY_ENABLED') == '1'


def _owner(conn, user, *, active=False):
    if active:
        verified = context.ACTOR.get() or {}
        if verified.get('actor_kind') != 'user' or identity.user_id(verified.get('user') or {}) != learning._person(user):
            raise HTTPException(403, 'Memory changes require an authenticated personal seat')
        if not available():
            raise HTTPException(409, 'Learning memory is not enabled for this workspace')
    policy, uid = workflows._owner(conn,user,active=active)
    return policy, uid


def _manager(conn, user, *, active=True):
    if user.get('role') != 'precon_manager':
        raise HTTPException(403, 'Only a company administrator can publish or pin a standard')
    person = identity.by_id(identity.user_id(user))
    if person and person.get('role') != 'precon_manager' or not person:
        raise HTTPException(403, 'Current company administrator permission is required')
    return _owner(conn,user,active=active)


def clear(conn, org, uid=None):
    where = 'org_id=%s'+(' AND user_id=%s' if uid else '')
    args = (org,uid) if uid else (org,)
    conn.execute('DELETE FROM learning_preferences WHERE '+where,args)
    conn.execute('DELETE FROM learning_publication_requests WHERE '+where,args)
    if uid is None:
        conn.execute('DELETE FROM learning_company_standards WHERE org_id=%s',(org,))


def cancel_source(conn, org, uid, kind, identifier):
    conn.execute('''DELETE FROM learning_publication_requests WHERE org_id=%s AND user_id=%s
        AND source_kind=%s AND source_id=%s AND state='PENDING' ''',(org,uid,kind,identifier))


def prune(conn, org, stamp):
    for table in ('learning_preferences','learning_publication_requests','learning_company_standards'):
        conn.execute('DELETE FROM '+table+' WHERE org_id=%s AND expires_at<=%s',(org,stamp))


def _preference(conn, org, uid, identifier):
    row = conn.execute('''SELECT * FROM learning_preferences WHERE id=%s AND org_id=%s
        AND user_id=%s AND expires_at>%s''',(identifier,org,uid,learning.now())).fetchone()
    if not row: raise HTTPException(404,'Private preference not found')
    return row


def _public_preference(conn, row, *, history=False):
    result = {k:row[k] for k in ('trade','region','value','revision','source_kind','created_at','expires_at')}
    result.update(id=str(row['id']),key='waste_percent')
    if history:
        result['versions'] = conn.execute('''SELECT revision,value,source_kind,created_at FROM learning_preference_versions
            WHERE preference_id=%s ORDER BY revision''',(row['id'],)).fetchall()
    return result


def preferences(user, *, history=False):
    with db.transaction() as conn:
        policy, uid = _owner(conn,user)
        if not policy: return []
        rows = conn.execute('''SELECT * FROM learning_preferences WHERE org_id=%s AND user_id=%s AND expires_at>%s
            ORDER BY trade,region LIMIT %s FOR SHARE''',(policy['org_id'],uid,learning.now(),MAX_RECORDS)).fetchall()
        return [_public_preference(conn,row,history=history) for row in rows]


def _preference_version(conn, row):
    conn.execute('''INSERT INTO learning_preference_versions(preference_id,revision,value,source_kind,created_at)
        VALUES (%s,%s,%s,%s,%s)''',(row['id'],row['revision'],row['value'],row['source_kind'],learning.now()))


def create_preference(user, body):
    with db.transaction() as conn:
        policy, uid = _owner(conn,user,active=True)
        org, stamp = policy['org_id'], learning.now()
        request_hash = digest(body.model_dump(mode='json'))
        old = conn.execute('SELECT * FROM learning_preferences WHERE org_id=%s AND user_id=%s AND request_id=%s',
                           (org,uid,body.request_id)).fetchone()
        if old:
            if old['request_hash'] != request_hash or old['expires_at'] <= stamp:
                raise HTTPException(409,'Save request changed or expired')
            return _public_preference(conn,old)
        source = 'explicit'
        if body.pattern_id is not None:
            import learning_patterns
            patterns = learning_patterns.listing(user)
            candidate = next((p for p in patterns if p['id']==str(body.pattern_id)),None)
            if not candidate or candidate['revision'] != body.pattern_revision:
                raise HTTPException(409,'Pattern changed or is unavailable')
            waste = [s for s in candidate['steps'] if s['action']=='condition.waste_changed']
            if len(waste)!=1 or waste[0]['trade']!=body.trade or waste[0]['waste_percent']!=body.value:
                raise HTTPException(422,'Preference must match the reviewed repeated waste action')
            source = 'pattern'
        elif body.pattern_revision is not None:
            raise HTTPException(422,'A pattern revision requires its private pattern')
        if conn.execute('SELECT 1 FROM learning_preferences WHERE org_id=%s AND user_id=%s AND trade=%s AND region=%s',
                        (org,uid,body.trade,body.region)).fetchone():
            raise HTTPException(409,'A preference for this exact trade and region already exists; review and edit it')
        if conn.execute('SELECT count(*) AS n FROM learning_preferences WHERE org_id=%s AND user_id=%s',(org,uid)).fetchone()['n'] >= MAX_RECORDS:
            raise HTTPException(429,'Twenty private preferences are retained; delete one before saving another')
        row = conn.execute('''INSERT INTO learning_preferences(id,org_id,user_id,trade,region,value,source_kind,
            request_id,request_hash,created_at,expires_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *''',
            (uuid.uuid4(),org,uid,body.trade,body.region,body.value,source,body.request_id,request_hash,
             stamp,stamp+timedelta(days=policy['retention_days']))).fetchone()
        _preference_version(conn,row)
        return _public_preference(conn,row)


def edit_preference(user, identifier, body):
    with db.transaction() as conn:
        policy, uid = _owner(conn,user,active=True)
        row = _preference(conn,policy['org_id'],uid,identifier)
        if row['revision'] != body.revision:
            if row['revision']==body.revision+1 and row['value']==body.value:
                return _public_preference(conn,row)
            raise HTTPException(409,'Preference changed; reload before editing')
        if row['revision'] >= MAX_RECORDS: raise HTTPException(429,'Preference version limit reached')
        row = conn.execute('''UPDATE learning_preferences SET value=%s,revision=revision+1,source_kind='explicit'
            WHERE id=%s RETURNING *''',(body.value,identifier)).fetchone()
        _preference_version(conn,row)
        return _public_preference(conn,row)


def delete_preference(user, identifier, revision):
    with db.transaction() as conn:
        policy, uid = _owner(conn,user)
        if not policy: raise HTTPException(404,'Private preference not found')
        row = _preference(conn,policy['org_id'],uid,identifier)
        if row['revision'] != revision: raise HTTPException(409,'Preference changed; reload before deleting')
        conn.execute('DELETE FROM learning_preferences WHERE id=%s',(identifier,))
        cancel_source(conn,policy['org_id'],uid,'preference',identifier)
    return {'deleted':True}


def _request_public(row):
    return {**{k:row[k] for k in ('source_kind','source_revision','content','name','trade','region','revision','state','created_at','expires_at')},
            'id':str(row['id'])}


def submit(user, body):
    with db.transaction() as conn:
        policy, uid = _owner(conn,user,active=True)
        org, stamp = policy['org_id'], learning.now()
        request_hash = digest(body.model_dump(mode='json'))
        old = conn.execute('SELECT * FROM learning_publication_requests WHERE org_id=%s AND user_id=%s AND request_id=%s',
                           (org,uid,body.request_id)).fetchone()
        if old:
            if old['request_hash']!=request_hash or old['expires_at']<=stamp: raise HTTPException(409,'Publication request changed or expired')
            return _request_public(old)
        if body.source_kind=='preference':
            row = _preference(conn,org,uid,body.source_id)
            name, content = 'Waste allowance', {'value':row['value']}
            trade, region = row['trade'], row['region']
        else:
            row = workflows._find(conn,org,uid,body.source_id)
            if not row['enabled']: raise HTTPException(409,'Enable the workflow before proposing it')
            definition = Definition.model_validate(row['definition'])
            name, content = row['name'], {'definition':definition.model_dump(mode='json')}
            trade, region = definition.trade, definition.region
        if region=='unspecified':
            raise HTTPException(422,'Choose an explicit region on the workflow before proposing a company standard')
        Scope(trade=trade,region=region)  # no guessed or unspecified company scope
        if row['revision'] != body.source_revision: raise HTTPException(409,'Source changed; review it again')
        if conn.execute('SELECT count(*) AS n FROM learning_publication_requests WHERE org_id=%s AND user_id=%s',
                        (org,uid)).fetchone()['n'] >= MAX_RECORDS: raise HTTPException(429,'Publication request limit reached')
        saved = conn.execute('''INSERT INTO learning_publication_requests(id,org_id,user_id,source_kind,source_id,source_revision,
            content,name,trade,region,request_id,request_hash,created_at,expires_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *''',
            (uuid.uuid4(),org,uid,body.source_kind,body.source_id,body.source_revision,Jsonb(content),name,trade,region,
             body.request_id,request_hash,stamp,min(row['expires_at'],stamp+timedelta(days=7)))).fetchone()
        return _request_public(saved)


def requests(user, *, manager=False):
    with db.transaction() as conn:
        policy, uid = _manager(conn,user,active=False) if manager else _owner(conn,user)
        if not policy: return []
        rows = conn.execute('''SELECT * FROM learning_publication_requests WHERE org_id=%s AND expires_at>%s'''+
                            (" AND state='PENDING'" if manager else ' AND user_id=%s')+
                            ' ORDER BY created_at DESC LIMIT 100',
                            (policy['org_id'],learning.now())+(() if manager else (uid,))).fetchall()
        return [_request_public(row) | ({} if manager else {'source_id':str(row['source_id'])}) for row in rows]


def withdraw(user, identifier, revision):
    with db.transaction() as conn:
        policy, uid = _owner(conn,user)
        if not policy: raise HTTPException(404,'Publication request not found')
        row = conn.execute('SELECT * FROM learning_publication_requests WHERE id=%s AND org_id=%s AND user_id=%s FOR UPDATE',
                           (identifier,policy['org_id'],uid)).fetchone()
        if not row: raise HTTPException(404,'Publication request not found')
        if row['revision']!=revision or row['state']!='PENDING': raise HTTPException(409,'Request was already decided; a published copy belongs to the company')
        conn.execute('DELETE FROM learning_publication_requests WHERE id=%s',(identifier,))
    return {'deleted':True}


def _standard(conn, org, identifier, *, lock='SHARE'):
    row = conn.execute('SELECT * FROM learning_company_standards WHERE id=%s AND org_id=%s AND expires_at>%s FOR '+lock,
                       (identifier,org,learning.now())).fetchone()
    if not row: raise HTTPException(404,'Company standard not found')
    return row


def _standard_public(conn, row):
    versions = conn.execute('SELECT version,content,approved_by,approved_at FROM learning_standard_versions WHERE standard_id=%s ORDER BY version',
                            (row['id'],)).fetchall()
    content = next(v['content'] for v in versions if v['version']==row['current_version'])
    history = conn.execute('''SELECT revision,version,enabled,changed_by,changed_at FROM learning_standard_pins
        WHERE standard_id=%s ORDER BY revision DESC LIMIT 100''',(row['id'],)).fetchall()
    return {**{k:row[k] for k in ('kind','trade','region','name','revision','current_version','enabled','created_at','expires_at')},
            'id':str(row['id']),'content':content,'versions':versions,'history':history}


def _record_pin(conn, row, uid):
    conn.execute('''INSERT INTO learning_standard_pins(standard_id,revision,version,enabled,changed_by,changed_at)
        VALUES (%s,%s,%s,%s,%s,%s)''',
        (row['id'],row['revision'],row['current_version'],row['enabled'],uid,learning.now()))


def standards(user):
    with db.transaction() as conn:
        policy, _ = _owner(conn,user)
        if not policy: return []
        rows = conn.execute('SELECT * FROM learning_company_standards WHERE org_id=%s AND expires_at>%s ORDER BY name,id LIMIT 100 FOR SHARE',
                            (policy['org_id'],learning.now())).fetchall()
        return [_standard_public(conn,row) for row in rows]


def decide(user, identifier, body):
    with db.transaction() as conn:
        policy, uid = _manager(conn,user)
        org, stamp = policy['org_id'], learning.now()
        row = conn.execute('SELECT * FROM learning_publication_requests WHERE id=%s AND org_id=%s AND expires_at>%s FOR UPDATE',
                           (identifier,org,stamp)).fetchone()
        if not row: raise HTTPException(404,'Publication request not found')
        request_hash = digest(body.model_dump(mode='json'))
        if row['state'] != 'PENDING':
            if row['decision_request_id']==body.request_id and row['decision_hash']==request_hash: return row['result']
            raise HTTPException(409,'This request was already decided')
        if row['revision']!=body.revision: raise HTTPException(409,'Publication request changed')
        if body.decision=='reject':
            result = {'rejected':True}
        else:
            _standards_lock(conn,org,exclusive=True)
            if body.standard_id:
                standard = _standard(conn,org,body.standard_id,lock='UPDATE')
                if (standard['revision']!=body.standard_revision or
                    (standard['kind'],standard['trade'],standard['region'])!=(row['source_kind'],row['trade'],row['region'])):
                    raise HTTPException(409,'Target standard or scope changed; review the impact again')
                version = conn.execute('SELECT max(version) AS v FROM learning_standard_versions WHERE standard_id=%s',
                                       (standard['id'],)).fetchone()['v']+1
                if version>MAX_RECORDS: raise HTTPException(429,'Company standard version limit reached')
                standard = conn.execute('''UPDATE learning_company_standards SET name=%s,revision=revision+1,current_version=%s,enabled=true
                    WHERE id=%s RETURNING *''',(row['name'],version,standard['id'])).fetchone()
            else:
                if body.standard_revision is not None: raise HTTPException(422,'Choose a standard before specifying its revision')
                if row['source_kind']=='preference' and conn.execute('SELECT 1 FROM learning_company_standards WHERE org_id=%s AND kind=%s AND trade=%s AND region=%s',
                    (org,'preference',row['trade'],row['region'])).fetchone():
                    raise HTTPException(409,'A company preference exists for this scope; explicitly select it for replacement')
                if conn.execute('SELECT count(*) AS n FROM learning_company_standards WHERE org_id=%s',(org,)).fetchone()['n']>=100:
                    raise HTTPException(429,'Company standard limit reached')
                version = 1
                standard = conn.execute('''INSERT INTO learning_company_standards(id,org_id,kind,trade,region,name,created_at,expires_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *''',
                    (uuid.uuid4(),org,row['source_kind'],row['trade'],row['region'],row['name'],stamp,
                     stamp+timedelta(days=policy['retention_days']))).fetchone()
            conn.execute('''INSERT INTO learning_standard_versions(standard_id,version,content,approved_by,approved_at)
                VALUES (%s,%s,%s,%s,%s)''',(standard['id'],version,Jsonb(row['content']),uid,stamp))
            _record_pin(conn,standard,uid)
            result = {'standard_id':str(standard['id']),'revision':standard['revision'],'version':version,'approved':True}
        conn.execute('''UPDATE learning_publication_requests SET state=%s,revision=revision+1,decision_request_id=%s,
            decision_hash=%s,result=%s WHERE id=%s''',
            ('APPROVED' if body.decision=='approve' else 'REJECTED',body.request_id,request_hash,Jsonb(result),identifier))
        return result


def pin(user, identifier, body):
    with db.transaction() as conn:
        policy, uid = _manager(conn,user,active=body.enabled)
        if not policy: raise HTTPException(404,'Company standard not found')
        _standards_lock(conn,policy['org_id'],exclusive=True)
        row = _standard(conn,policy['org_id'],identifier,lock='UPDATE')
        if row['revision']!=body.revision:
            if row['revision']==body.revision+1 and row['current_version']==body.version and row['enabled']==body.enabled:
                return _standard_public(conn,row)
            raise HTTPException(409,'Company standard changed; reload before pinning')
        if not conn.execute('SELECT 1 FROM learning_standard_versions WHERE standard_id=%s AND version=%s',
                            (identifier,body.version)).fetchone(): raise HTTPException(404,'Published version not found')
        row = conn.execute('''UPDATE learning_company_standards SET current_version=%s,enabled=%s,revision=revision+1
            WHERE id=%s RETURNING *''',(body.version,body.enabled,identifier)).fetchone()
        _record_pin(conn,row,uid)
        return _standard_public(conn,row)


def resolve_locked(conn, policy, uid, scope):
    # Exact scope only. No fallbacks from another trade, region or inferred jurisdiction.
    _standards_lock(conn,policy['org_id'])
    company = conn.execute('''SELECT * FROM learning_company_standards WHERE org_id=%s AND kind='preference'
        AND trade=%s AND region=%s AND enabled AND expires_at>%s FOR SHARE''',
        (policy['org_id'],scope.trade,scope.region,learning.now())).fetchone()
    personal = conn.execute('''SELECT * FROM learning_preferences WHERE org_id=%s AND user_id=%s AND trade=%s
        AND region=%s AND expires_at>%s FOR SHARE''',(policy['org_id'],uid,scope.trade,scope.region,learning.now())).fetchone()
    if company:
        value = conn.execute('SELECT content FROM learning_standard_versions WHERE standard_id=%s AND version=%s',
                             (company['id'],company['current_version'])).fetchone()['content']['value']
        selected = {'value':value,'reference':{'kind':'company','id':str(company['id']),'revision':company['revision'],'version':company['current_version']}}
    elif personal:
        selected = {'value':personal['value'],'reference':{'kind':'personal','id':str(personal['id']),'revision':personal['revision'],'version':personal['revision']}}
    else: selected = None
    return {'selected':selected,'personal_value':personal['value'] if personal else None,
            'notice':'Project specifications and explicit project inputs come first. Company defaults take precedence over personal preferences. Existing conditions are never changed by memory.'}


def resolve(user, scope):
    with db.transaction() as conn:
        policy, uid = _owner(conn,user,active=True)
        return resolve_locked(conn,policy,uid,scope)


def validate_inputs(conn, user, definition, inputs):
    if inputs.memory_reference is None: return
    policy, uid = _owner(conn,user,active=True)
    resolved = resolve_locked(conn,policy,uid,Scope(trade=definition.trade,region=definition.region))['selected']
    if (not resolved or resolved['reference']!=inputs.memory_reference.model_dump(mode='json') or
            resolved['value']!=inputs.waste_percent):
        raise HTTPException(409,'Remembered allowance changed; review and select it again')


def validate_adoption(conn, policy, row):
    if not row.get('company_standard_id'): return
    if not available(): raise HTTPException(409,'Learning memory is not enabled for this workspace')
    _standards_lock(conn,policy['org_id'])
    standard = _standard(conn,policy['org_id'],row['company_standard_id'])
    if not standard['enabled'] or (standard['revision'],standard['current_version'])!=(row['company_revision'],row['company_version']):
        raise HTTPException(409,'Company workflow changed or was withdrawn; adopt its current version again')


def adopt(user, identifier, body):
    with db.transaction() as conn:
        policy, uid = _owner(conn,user,active=True)
        org, stamp = policy['org_id'], learning.now()
        request_hash = digest({'standard':str(identifier),**body.model_dump(mode='json')})
        old = conn.execute('SELECT * FROM learning_workflows WHERE org_id=%s AND user_id=%s AND request_id=%s',
                           (org,uid,body.request_id)).fetchone()
        if old:
            if old['request_hash']!=request_hash or old['expires_at']<=stamp: raise HTTPException(409,'Adoption request changed or expired')
            return workflows._public(old)
        _standards_lock(conn,org)
        standard = _standard(conn,org,identifier)
        if standard['kind']!='workflow' or not standard['enabled'] or standard['revision']!=body.revision:
            raise HTTPException(409,'Company workflow changed or is disabled')
        published = _standard_public(conn,standard)
        definition = Definition.model_validate(published['content']['definition']).model_dump(mode='json')
        if conn.execute('SELECT count(*) AS n FROM learning_workflows WHERE org_id=%s AND user_id=%s',(org,uid)).fetchone()['n']>=workflows.MAX_WORKFLOWS:
            raise HTTPException(429,'Private workflow limit reached')
        row = conn.execute('''INSERT INTO learning_workflows(id,org_id,user_id,request_id,request_hash,name,definition,
            source_kind,source_digest,created_at,expires_at,company_standard_id,company_revision,company_version)
            VALUES (%s,%s,%s,%s,%s,%s,%s,'company',%s,%s,%s,%s,%s,%s) RETURNING *''',
            (uuid.uuid4(),org,uid,body.request_id,request_hash,standard['name'],Jsonb(definition),digest(definition),stamp,
             min(standard['expires_at'],stamp+timedelta(days=policy['retention_days'])),identifier,standard['revision'],standard['current_version'])).fetchone()
        workflows._version(conn,row)
        return workflows._public(row)
