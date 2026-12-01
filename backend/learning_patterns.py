"""Bounded deterministic discovery of private, non-executable action patterns.

Only native condition sequences with an unambiguous shared target qualify. No
inference, external calls, financial data, room names or arbitrary text enter here.
"""
from collections import defaultdict
from datetime import timedelta
import hashlib
import json
import uuid

from fastapi import HTTPException
from optional_deps import Jsonb  # psycopg's, imported on first use

import db
import learning_events as learning

MAX_SCAN = 1000
MAX_USERS = 5
MAX_PATTERNS = 20
MAX_FAILURES = 5
WEEK = timedelta(days=7)
DAY = timedelta(days=1)
ACTIONS = {
    'condition.created': 'Create a condition',
    'condition.finish_changed': 'Choose its finish',
    'condition.waste_changed': 'Set its waste percentage',
    'condition.assembly_changed': 'Choose its assembly',
}


def clear(conn, org, uid=None):
    scope = 'org_id=%s' + (' AND user_id=%s' if uid is not None else '')
    args = (org, uid) if uid is not None else (org,)
    conn.execute('DELETE FROM learning_patterns WHERE '+scope, args)
    conn.execute('DELETE FROM learning_pattern_dismissals WHERE '+scope, args)


def prune(conn, org, stamp, uid=None):
    scope = 'org_id=%s' + (' AND user_id=%s' if uid is not None else '')
    args = (org, uid) if uid is not None else (org,)
    # A missing/expired source invalidates the entire explanation, even before a
    # sweep physically deletes that source (e.g. project removal/shorter retention).
    conn.execute('''DELETE FROM learning_patterns p WHERE '''+scope+''' AND
        (expires_at<=%s OR source_count<>(SELECT count(*) FROM learning_pattern_evidence e
          JOIN learning_events v ON v.id=e.event_id WHERE e.pattern_id=p.id AND v.retention_until>%s
          AND EXISTS (SELECT 1 FROM entities c WHERE c.project_id=v.project_id
            AND c.kind='condition' AND c.id=v.entity_id AND NOT c.deleted)))''',
        args+(stamp, stamp))
    conn.execute('DELETE FROM learning_pattern_dismissals WHERE '+scope+' AND expires_at<=%s', args+(stamp,))


def _step(event):
    action, params = event['event_type'], event['parameters']
    if not event.get('capture_scope') or not event.get('live_target', True) or event['action_version'] != 1 or action not in ACTIONS or params.get('trade') not in learning.TRADES:
        return None
    result = {'action': action, 'version': 1, 'target': 'selected_condition', 'trade': params['trade']}
    # Validate again at the derivation boundary; never copy arbitrary JSON.
    if action == 'condition.waste_changed':
        value = params.get('waste_percent')
        if type(value) not in (int, float) or not 0 <= value <= 100:
            return None
        result['waste_percent'] = value
    return result


def discover(events):
    """Each independently bounded work window contributes at most one occurrence.

    Input is ordered by time/project/native sequence. Unknown actions, multiple
    actions from one commit, changed target/trade/consent and project switches
    break a sequence. Gaps >=10 minutes or windows >=45 minutes also break it.
    """
    windows, window = [], []
    for event in events:
        step = _step(event)
        previous = window[-1][0] if window else None
        boundary = previous and (any(event[k] != previous[k] for k in
            ('project_id', 'capture_scope', 'teaching_session_id')) or
            event['occurred_at']-previous['occurred_at'] >= timedelta(seconds=learning.IDLE_SECONDS) or
            event['occurred_at']-window[0][0]['occurred_at'] >= timedelta(seconds=learning.SESSION_SECONDS) or
            len(window) >= learning.MAX_SESSION_EVENTS)
        if boundary:
            windows.append(window); window = []
        # Even nonqualifying records delimit context; no skipping unknown edits.
        window.append((event, step))
    if window:
        windows.append(window)
    found = defaultdict(list)
    for window in windows:
        seen = set()
        for start in range(len(window)):
            for size in range(2, 5):
                block = window[start:start+size]
                if len(block) != size or any(step is None for _, step in block):
                    continue
                rows, steps = zip(*block)
                if len({r['entity_id'] for r in rows}) != 1 or len({s['trade'] for s in steps}) != 1:
                    continue
                if len({r['project_seq'] for r in rows}) != size or len({s['action'] for s in steps}) != size:
                    continue
                # Reject ambiguous ordering if a commit emitted additional facts.
                if any(sum(r['project_seq'] == e['project_seq'] for e, _ in window) != 1 for r in rows):
                    continue
                if steps[-1]['action'] not in ('condition.waste_changed', 'condition.assembly_changed'):
                    continue
                signature = hashlib.sha256(json.dumps(steps, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
                if signature not in seen:
                    found[signature].append({'steps': list(steps), 'events': list(rows)})
                    seen.add(signature)
    return {sig: occurrences for sig, occurrences in found.items()
            if len(occurrences) >= 3 and len({o['events'][0]['project_id'] for o in occurrences}) >= 2}


def _analyze(conn, policy, saved, stamp):
    org, uid = policy['org_id'], saved['user_id']
    if saved['suggestion_after'] and saved['suggestion_after'] > stamp:
        return
    if conn.execute('SELECT count(*) AS n FROM learning_patterns WHERE org_id=%s AND user_id=%s', (org, uid)).fetchone()['n'] >= MAX_PATTERNS:
        return
    # Current explicit project membership is required for background discovery.
    rows = conn.execute('''SELECT e.*,EXISTS (SELECT 1 FROM entities c WHERE c.project_id=e.project_id
        AND c.kind='condition' AND c.id=e.entity_id AND NOT c.deleted) AS live_target
        FROM learning_events e JOIN project_members m
        ON m.project_id=e.project_id AND m.user_id=e.user_id
        WHERE e.org_id=%s AND e.user_id=%s AND e.retention_until>%s AND e.capture_scope IS NOT NULL
        AND e.consent_version=%s AND m.role IN ('lead','estimator')
        AND e.occurred_at>COALESCE(%s::timestamptz,'-infinity')
        ORDER BY e.occurred_at DESC,e.project_id DESC,e.project_seq DESC,e.event_type DESC,e.id DESC LIMIT %s''',
        (org, uid, stamp, learning.CONSENT_VERSION, saved['suggestion_source_after'], MAX_SCAN+1)).fetchall()
    # Skip a potentially partial earliest window at the scan boundary.
    if len(rows) > MAX_SCAN:
        cutoff = rows[MAX_SCAN]['occurred_at'] + timedelta(seconds=learning.SESSION_SECONDS)
        rows = [r for r in rows[:MAX_SCAN] if r['occurred_at'] > cutoff]
    candidates = discover(list(reversed(rows)))
    blocked = {r['signature'] for r in conn.execute('''SELECT signature FROM learning_patterns WHERE org_id=%s AND user_id=%s
        UNION SELECT signature FROM learning_pattern_dismissals WHERE org_id=%s AND user_id=%s''', (org, uid, org, uid)).fetchall()}
    for signature, occurrences in sorted(candidates.items(), key=lambda item: (-len(item[1][0]['steps']), item[0])):
        if signature in blocked:
            continue
        # Three disjoint windows, including two different projects, suffice. This
        # bounds evidence size and avoids retaining every matching action.
        first = occurrences[0]
        different = next(o for o in occurrences[1:] if o['events'][0]['project_id'] != first['events'][0]['project_id'])
        third = next(o for o in occurrences[1:] if o is not different)
        chosen = [first, different, third]
        events = [e for o in chosen for e in o['events']]
        identifier = uuid.uuid4()
        conn.execute('''INSERT INTO learning_patterns(id,org_id,user_id,signature,steps,occurrence_count,
            project_count,source_count,created_at,expires_at) VALUES (%s,%s,%s,%s,%s,3,%s,%s,%s,%s)''',
            (identifier, org, uid, signature, Jsonb(first['steps']), len({e['project_id'] for e in events}), len(events),
             stamp, min(stamp+WEEK, *(e['retention_until'] for e in events))))
        for index, occurrence in enumerate(chosen):
            for event in occurrence['events']:
                conn.execute('''INSERT INTO learning_pattern_evidence(pattern_id,event_id,org_id,user_id,occurrence)
                    VALUES (%s,%s,%s,%s,%s)''', (identifier, event['id'], org, uid, index))
        conn.execute('UPDATE learning_settings SET suggestion_after=%s,suggestion_source_after=%s WHERE org_id=%s AND user_id=%s',
                     (stamp+WEEK, max(r['occurred_at'] for r in rows), org, uid))
        learning._metric('pattern_suggested')
        return  # At most one newly surfaced candidate per user per week.


def maintenance():
    if not learning.storage_ready():
        return
    with db.transaction() as conn:
        conn.execute("SET LOCAL statement_timeout = '5s'")
        if not conn.execute("SELECT pg_try_advisory_xact_lock(hashtextextended('learning-pattern-analysis',0)) AS acquired").fetchone()['acquired']:
            return
        policy = learning._policy(conn)
        if not policy:
            return
        stamp, org = learning.now(), policy['org_id']
        prune(conn, org, stamp)
        if not learning.available() or not policy['enabled']:
            return
        owners = conn.execute('''SELECT * FROM learning_settings WHERE org_id=%s AND state='ENABLED'
            AND consent_version=%s AND suggestions_enabled AND analysis_failures<%s
            AND (analysis_after IS NULL OR analysis_after<=%s)
            ORDER BY analysis_after NULLS FIRST,user_id LIMIT %s FOR UPDATE SKIP LOCKED''',
            (org, learning.CONSENT_VERSION, MAX_FAILURES, stamp, MAX_USERS)).fetchall()
        for saved in owners:
            try:
                with db.transaction():  # Also roll back any pending analytics callbacks.
                    _analyze(conn, policy, saved, stamp)
                    conn.execute('''UPDATE learning_settings SET analysis_after=%s,analysis_failures=0,analysis_error=NULL
                        WHERE org_id=%s AND user_id=%s''', (stamp+DAY, org, saved['user_id']))
            except Exception:
                failures = saved['analysis_failures']+1
                conn.execute('''UPDATE learning_settings SET analysis_after=%s,analysis_failures=%s,analysis_error='analysis_failed'
                    WHERE org_id=%s AND user_id=%s''', (stamp+timedelta(hours=2**failures), failures, org, saved['user_id']))


def set_enabled(user, enabled, revision):
    uid = learning._person(user)
    learning._require_available(allow_disabled=not enabled)
    with db.transaction() as conn:
        policy = learning._policy(conn)
        saved = learning._setting(conn, policy, uid, lock=True)
        if not saved or saved['revision'] != revision:
            raise HTTPException(409, 'Learning settings changed; reload before saving')
        if enabled and (user.get('role') == 'owner' or not policy['enabled'] or saved['state'] != 'ENABLED'):
            raise HTTPException(409, 'Enable private learning before requesting suggestions')
        conn.execute('''UPDATE learning_settings SET suggestions_enabled=%s,revision=revision+1,
            analysis_after=%s,analysis_failures=0,analysis_error=NULL WHERE org_id=%s AND user_id=%s''',
            (enabled, learning.now(), policy['org_id'], uid))
    return learning.settings(user)


def listing(user, *, include_dismissed=False):
    uid = learning._person(user)
    learning._require_available(allow_disabled=True)
    from project_access import can_access
    with db.transaction() as conn:
        policy = learning._policy(conn)
        if not policy:
            return []
        org = policy['org_id']
        learning._setting(conn, policy, uid, lock=True)
        prune(conn, org, learning.now(), uid)
        rows = conn.execute('SELECT * FROM learning_patterns WHERE org_id=%s AND user_id=%s ORDER BY created_at DESC LIMIT %s',
                            (org, uid, MAX_PATTERNS)).fetchall()
        result, access = [], {}
        for row in rows:
            if row['state'] == 'DISMISSED' and not include_dismissed:
                continue
            evidence = conn.execute('''SELECT e.occurrence,v.id AS event_id,v.project_id,v.project_seq,v.occurred_at
                FROM learning_pattern_evidence e JOIN learning_events v ON v.id=e.event_id
                WHERE e.pattern_id=%s AND e.org_id=%s AND e.user_id=%s ORDER BY e.occurrence,v.project_seq''',
                (row['id'], org, uid)).fetchall()
            for e in evidence:
                if e['project_id'] not in access:
                    access[e['project_id']] = can_access(e['project_id'], user, 'read')
            if not evidence or not all(access[e['project_id']] for e in evidence):
                continue
            result.append({**{k: str(row[k]) if k == 'id' else row[k] for k in
                ('id','state','revision','steps','occurrence_count','project_count','created_at','expires_at')},
                'evidence': evidence, 'executable': False,
                'explanation': 'The same condition edits occurred in three separate work windows across at least two projects.',
                'limitations': 'Draft only. Choose new project inputs and confirm finish, assembly and waste before future use. Regional rules are not inferred.'})
        return result


def decide(user, identifier, decision, revision):
    uid = learning._person(user)
    learning._require_available(allow_disabled=decision == 'dismiss')
    with db.transaction() as conn:
        policy = learning._policy(conn)
        saved = learning._setting(conn, policy, uid, lock=True)
        rows = listing(user, include_dismissed=True)
        row = next((r for r in rows if r['id'] == str(identifier)), None)
        if not row:
            raise HTTPException(404, 'Pattern is unavailable')
        target = {'save': 'SAVED_DRAFT', 'dismiss': 'DISMISSED'}[decision]
        if row['state'] == target:
            return row  # Safe retry after a lost response.
        if row['revision'] != revision or row['state'] != 'SUGGESTED':
            raise HTTPException(409, 'Pattern changed; reload before deciding')
        if decision == 'save' and (not policy['enabled'] or saved['state'] != 'ENABLED' or user.get('role') == 'owner'):
            raise HTTPException(409, 'Private learning must be enabled to save a pattern')
        conn.execute('UPDATE learning_patterns SET state=%s,revision=revision+1 WHERE id=%s AND org_id=%s AND user_id=%s',
                     (target, identifier, policy['org_id'], uid))
        if decision == 'dismiss':
            conn.execute('''INSERT INTO learning_pattern_dismissals(org_id,user_id,signature,created_at,expires_at)
                SELECT org_id,user_id,signature,%s,%s FROM learning_patterns WHERE id=%s
                ON CONFLICT(org_id,user_id,signature) DO UPDATE SET created_at=excluded.created_at,expires_at=excluded.expires_at''',
                (learning.now(), learning.now()+timedelta(days=min(30, policy['retention_days'])), identifier))
        learning._metric('pattern_saved_draft' if decision == 'save' else 'pattern_dismissed')
        row.update(state=target, revision=revision+1)
        return row
