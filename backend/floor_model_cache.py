"""Persistent, explicitly requested external floor inference. Never accepts quantities.

Submission is at-most-once: an uncertain POST is held for reconciliation, never
silently repeated. SQLite serializes reservations across workers sharing a workspace.
Configured sheet allowances are admission limits, not measured vendor charges.
"""
from contextlib import contextmanager
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import time
from urllib.parse import urlparse

import httpx
from fastapi import HTTPException
import config
import store
from canvas_export import _parse_key
from agent_runtime.candidates import snapshot

ACTIVE = {'submitting', 'queued', 'running', 'submission_unknown'}


def settings():
    """The floor model on Kentucky AI's hosted models (or direct dev Modal override via OTP_FLOOR_MODEL_URL)."""
    direct_url = os.getenv("OTP_FLOOR_MODEL_URL", "").strip().rstrip("/")
    if direct_url:
        if urlparse(direct_url).scheme != 'https' or not urlparse(direct_url).hostname or urlparse(direct_url).username:
            raise HTTPException(503, 'Floor service requires an HTTPS endpoint')
        return direct_url, os.getenv("OTP_FLOOR_MODEL_API_KEY", "").strip(), True
    import claude
    import kentucky_ai
    import floor_model as hosted
    enabled = kentucky_ai.has('hosted_models') and not hosted.not_on_account()   # 404 on its route: not on this account
    base = f'{claude.hosted_url()}/{claude.model_slug("floor", "floor-rooms")}' if enabled else ''
    token = claude.hosted_token() if enabled else ''
    if enabled and (urlparse(base).scheme != 'https' or not urlparse(base).hostname or urlparse(base).username):
        raise HTTPException(503, 'Floor service requires an HTTPS endpoint')
    return base, token, enabled


@contextmanager
def database():
    path = Path(config.WORKSPACE_DIR) / '.floor_model.sqlite3'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    path.chmod(0o600)
    import sqlite_guard
    sqlite_guard.ensure_sound(path, what="The floor model cache", consequence=(
        "Floor model results are worked out again when asked for."))
    db = sqlite3.connect(path, timeout=30, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA busy_timeout=30000')
        db.execute('''CREATE TABLE IF NOT EXISTS floor_jobs (
          cache_key TEXT PRIMARY KEY, project_id TEXT NOT NULL, sheet_id TEXT NOT NULL,
          source_hash TEXT NOT NULL, ppf REAL NOT NULL, endpoint_hash TEXT NOT NULL,
          state TEXT NOT NULL, created REAL NOT NULL, allowance REAL NOT NULL,
          remote_id TEXT, upload_hash TEXT, result TEXT, message TEXT NOT NULL DEFAULT '')''')
        yield db
    finally:
        db.close()


def source_context(pid, sheet, annotations):
    dep = snapshot(pid, sheet, annotations)
    if not dep['upp'] or not math.isfinite(dep['upp']) or dep['upp'] <= 0:
        raise HTTPException(422, 'Confirm the source sheet scale before floor processing')
    if dep.get('calibration',{}).get('confirmation') != 'confirmed':
        raise HTTPException(422, 'Explicitly confirm this source sheet scale before external floor processing')
    if dep.get('calibration',{}).get('support') != 'uniform_sheet':
        raise HTTPException(422, 'External floor processing requires one uniform sheet scale; split mixed-scale regions first')
    from agent_runtime.calibration import require_supported
    require_supported(dep, 'floor_area')
    if dep['rotation']:
        raise HTTPException(422, 'Rotated source pages require review before external floor processing')
    return dep, 1 / (2 * dep['upp'])


def identity(pid, sheet, ann):
    base, _token, enabled = settings()
    if not enabled:
        raise HTTPException(503, 'Floor model is not configured')
    dep, ppf = source_context(pid, sheet, ann)
    revision = os.getenv("OTP_FLOOR_MODEL_CACHE_REVISION", "")
    # the endpoint, not the credential: the account's access token rotates every 15 minutes, and with it in the key a
    # processed sheet looked new after each rotation (its job and rooms lost, the sheet offered for processing again)
    endpoint = hashlib.sha256((base+("\0"+revision if revision else "")).encode()).hexdigest()
    name, page = _parse_key(sheet)
    key = hashlib.sha256(json.dumps([pid, f'{name}#{page+1}', dep['source_hash'], ppf, endpoint]).encode()).hexdigest()
    return key, dep, ppf, endpoint


def public(row):
    out = {k: row[k] for k in ('sheet_id', 'state', 'created', 'allowance', 'message')}
    if row['state'] in ACTIVE:
        out['elapsed_seconds'] = max(0, int(time.time()-row['created']))
    out['cache_key'] = row['cache_key']
    out['remote_id'] = row['remote_id']
    if row['state'] == 'done':
        data = json.loads(row['result'])
        out['room_count'] = len(data.get('rooms', {}).get('features', []))
    out['allowance_is_vendor_charge'] = False
    return out


def _authed(method, url, **kw):
    """One request with the account token (or direct x-api-key when OTP_FLOOR_MODEL_URL is set)."""
    send = httpx.post if method == 'POST' else httpx.get
    if os.getenv("OTP_FLOOR_MODEL_URL", "").strip():
        key = os.getenv("OTP_FLOOR_MODEL_API_KEY", "").strip()
        hdrs = {'x-api-key': key} if key else {}
        return send(url, headers=hdrs, **kw)
    import claude
    import ka_account
    r = send(url, headers={'Authorization': 'Bearer ' + claude.hosted_token()}, **kw)
    status = getattr(r, 'status_code', None)
    if status in (401, 403) and ka_account.expired_token(status, r) and ka_account.refreshed_token():
        for part in (kw.get('files') or {}).values():
            if hasattr(part[1], 'seek'):
                part[1].seek(0)          # the upload is read again from its start
        r = send(url, headers={'Authorization': 'Bearer ' + claude.hosted_token()}, **kw)
    return r


def submit(pid, sheet, ann):
    key, dep, ppf, endpoint = identity(pid, sheet, ann)
    base, token, _ = settings()
    # Explicit operator settings are required; an unpriced service cannot spend
    # just because a credential was installed.
    try:
        allowance = float(os.getenv('OTP_FLOOR_MODEL_SHEET_ALLOWANCE_USD', '0'))
        budget = float(os.getenv('OTP_FLOOR_MODEL_BUDGET_USD', '0'))
        hourly = int(os.getenv('OTP_FLOOR_MODEL_HOURLY_SHEETS', '2'))
        daily = int(os.getenv('OTP_FLOOR_MODEL_DAILY_SHEETS', '5'))
    except ValueError:
        raise HTTPException(503, 'Invalid floor service limits')
    if not all(math.isfinite(v) and v > 0 for v in (allowance, budget)) or hourly < 1 or daily < 1:
        raise HTTPException(503, 'Configure floor sheet allowance and cumulative budget before submission')
    now = time.time()
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        old = db.execute('SELECT * FROM floor_jobs WHERE cache_key=?', (key,)).fetchone()
        if old:
            db.commit()
            return public(old)
        used = db.execute('SELECT COALESCE(SUM(allowance),0) FROM floor_jobs').fetchone()[0]
        counts = [db.execute('SELECT COUNT(*) FROM floor_jobs WHERE created>?', (now-age,)).fetchone()[0] for age in (3600,86400)]
        if used + allowance > budget + 1e-9:
            raise HTTPException(429, 'Floor model cumulative allowance exhausted; no submission ran')
        if counts[0] >= hourly or counts[1] >= daily:
            raise HTTPException(429, 'Floor model sheet limit reached; cached results remain available')
        db.execute('INSERT INTO floor_jobs(cache_key,project_id,sheet_id,source_hash,ppf,endpoint_hash,state,created,allowance) VALUES(?,?,?,?,?,?,?,?,?)',
                   (key,pid,sheet,dep['source_hash'],ppf,endpoint,'submitting',now,allowance))
        db.commit()
    # PDF extraction precedes external transmission; never send the full plan set.
    try:
        from floor_model import page_pdf
        name, page = _parse_key(sheet)
        path = store.PROJECTS_DIR / pid / 'source' / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != dep['source_hash']:
            raise ValueError('source changed')
        pdf = page_pdf(path, page)
        upload_hash = hashlib.sha256(pdf).hexdigest()
    except Exception:
        update(key, state='failed', message='Source extraction failed; no external submission ran')
        raise HTTPException(422, 'Cannot extract current floor source sheet')
    update(key, upload_hash=upload_hash)
    try:
        response = _authed('POST', base+'/jobs',
             files={'file':('sheet.pdf',io.BytesIO(pdf),'application/pdf')}, data={'page':'0','ppf':str(ppf)},
             timeout=httpx.Timeout(60,connect=10), follow_redirects=False)
        if response.status_code == 404:
            # the floor model is not on this account: nothing ran, nothing was charged; the reservation goes, so the
            # sheet runs once the model is added from the Marketplace
            import floor_model as hosted
            hosted.note_absent(404)
            with database() as db:
                db.execute('DELETE FROM floor_jobs WHERE cache_key=?', (key,))
            return {'sheet_id': sheet, 'state': 'disabled', 'message': hosted.NOT_ON_ACCOUNT}
        if response.status_code != 202:
            # Conservatively retain reservation even for provider rejection.
            update(key, state='failed', message=f'Floor service rejected submission (HTTP {response.status_code}); reservation retained')
        else:
            payload = response.json()
            remote = payload.get('id','')
            if not re.fullmatch(r'sh_[A-Za-z0-9_-]{1,100}', remote):
                raise ValueError('invalid receipt')
            update(key, state='queued', remote_id=remote, message='Sheet submitted; refresh status')
    except (httpx.HTTPError, ValueError):
        update(key, state='submission_unknown', message='Submission receipt uncertain; reconcile with operator. Do not resubmit this sheet.')
    return get(pid, sheet, ann, refresh=False)


def update(key, *, expected_states=None, **values):
    assert values and set(values) <= {'state','remote_id','upload_hash','result','message'}
    with database() as db:
        suffix = ' AND state IN ('+','.join('?' for _ in expected_states)+')' if expected_states else ''
        db.execute('UPDATE floor_jobs SET '+','.join(k+'=?' for k in values)+' WHERE cache_key=?'+suffix, (*values.values(),key,*(expected_states or [])))


def get(pid, sheet, ann, refresh=True):
    key, dep, ppf, _ = identity(pid, sheet, ann)
    with database() as db:
        row = db.execute('SELECT * FROM floor_jobs WHERE cache_key=? AND project_id=?',(key,pid)).fetchone()
    if not row:
        return {'sheet_id':sheet,'state':'not_started','message':'Process this sheet once to enable model room takeoffs'}
    if row['state'] == 'submitting' and time.time()-row['created'] > 120:
        update(key,state='submission_unknown',message='Worker stopped before a durable receipt. Operator reconciliation required; reservation retained.')
        return get(pid,sheet,ann,refresh=False)
    if row['state'] in {'queued','running'} and refresh:
        base, token, _ = settings()
        try:
            response = _authed('GET', base+'/jobs/'+row['remote_id'], params={'frame':'visual_norm'},
                      timeout=httpx.Timeout(30,connect=10), follow_redirects=False)
            response.raise_for_status()
            data = response.json()
            state = data.get('status')
            if state not in {'queued','running','done','failed'}:raise ValueError('invalid state')
            if state == 'done':
                if data.get('id') != row['remote_id'] or data.get('sheet',{}).get('sha256') != row['upload_hash'] or abs(float(data['sheet']['ppf'])-ppf)>1e-6:
                    raise ValueError('source mismatch')
                if data.get('sheet',{}).get('rotation',0) != 0 or data.get('sheet',{}).get('page') != 0:
                    raise ValueError('unsupported result frame')
                if not isinstance(data.get('rooms',{}).get('features'),list):raise ValueError('invalid geometry envelope')
                update(key,expected_states=['queued','running'],state=state,result=json.dumps(data),message='Rooms ready for source review; none accepted')
            else:
                update(key,expected_states=['queued','running'],state=state,message='Floor model processing' if state!='failed' else 'Floor model failed; no quantities accepted. Reservation retained.')
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            # Preserve durable remote receipt; next GET may recover without paid POST.
            return {**public(row),'message':'Status unavailable or source/result mismatch; no quantities accepted. Refresh to retry status only.'}
        return get(pid,sheet,ann,refresh=False)
    return public(row)


def room(pid, sheet, seed, ann):
    key, _, _, _ = identity(pid,sheet,ann)
    status = get(pid,sheet,ann)
    if status['state'] != 'done':
        raise HTTPException(409, 'Floor model sheet is '+status['state']+'; process/refresh sheet status first. No fallback ran.')
    with database() as db:
        row = db.execute('SELECT * FROM floor_jobs WHERE cache_key=? AND project_id=?',(key,pid)).fetchone()
    from shapely.geometry import shape, Point, Polygon
    matches=[]
    for feature in json.loads(row['result'])['rooms']['features']:
        try:
            geom=shape(feature['geometry'])
            if isinstance(geom,Polygon) and geom.is_valid and not geom.is_empty and all(math.isfinite(x) and math.isfinite(y) and 0<=x<=1 and 0<=y<=1 for x,y in geom.exterior.coords) and geom.covers(Point(*seed)):
                matches.append((geom.area, str(feature.get('id','unknown')), geom))
        except (ValueError,KeyError,TypeError):continue
    if not matches:
        return {'status':'no_room','sheet':sheet,'seed_norm':seed,'engine':'it33b','note':'No model room at this point. Exterior face fallback is disabled; review or measure manually.'}
    _, feature_id, geom=min(matches,key=lambda row:row[0])
    out={'status':'ok','sheet':sheet,'seed_norm':seed,'engine':'it33b','verts_norm':[list(p)for p in list(geom.exterior.coords)[:-1]],
         'vertex_count':len(geom.exterior.coords)-1,'note':f"IT33B cached job {row['remote_id']}, room {feature_id}; source-matched model geometry. Check room separation, wall faces and doorways before acceptance.",
         'coverage':{'analyzed_fraction':1,'scope':'room under selected point in processed sheet'}}
    if geom.interiors:out['holes_norm']=[[list(p)for p in ring.coords]for ring in geom.interiors]
    return out
