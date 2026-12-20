"""A timed run of the Library setup through the app's own API, from an empty Library to saved assemblies.

    OTP_BENCH_MODEL_URL=https://<openai-compatible>/v1 OTP_BENCH_MODEL=<model> \\
        python scripts/library_setup_timed_run.py <company folder>

Steps (each timed): upload every file -> drop (read and sort) -> AI sort of the open lines -> accept -> pick trades and
tick the assemblies (from the folder's expected.json, as the person would) -> AI build -> confirm every part -> save.
The model answers through the URL given (the stand-in for Kentucky AI; no key is read here).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
sys.path.insert(0, str(ROOT / 'scripts'))
for k, v in {'OTP_SHUTDOWN_RUN_WAIT_S': '0', 'OTP_FLOOR_AUTO': '0', 'OTP_CHAT_WARM': '0', 'OTP_TAKEOFF_WARM': '0',
             'OTP_THUMB_PREWARM': '0', 'OTP_OS_READ_BACKGROUND': '0', 'OTP_SCALE_READ_BACKGROUND': '0'}.items():
    os.environ.setdefault(k, v)
work = tempfile.mkdtemp(prefix='otp-timed-')
os.environ['SPLINE_WORKSPACE'] = work


def main(folder=None, client=None):
    """`client`: a signed-in TestClient (the test suite's); without one, the app's own client (needs a sign-in)."""
    folder = Path(folder or sys.argv[1])
    if client is None:
        import config
        config.WORKSPACE_DIR = Path(work)
    from fastapi.testclient import TestClient
    import deps
    import library_build_ai as ai
    import main as app_main
    from library_assembly_accuracy import declared_trades
    from library_setup_benchmark import pick_recipe, remote_complete
    import assembly_recipes as R
    deps._reload_roster = lambda **kw: None
    ai.COMPLETE = remote_complete
    client = client or TestClient(app_main.app)
    expected = json.loads((folder / 'expected.json').read_text())
    steps = []
    t_all = time.monotonic()

    def step(name, t):
        steps.append((name, round(time.monotonic() - t, 1)))

    t = time.monotonic()
    ids = []
    for p in sorted(q for q in (folder / 'drop').rglob('*') if q.is_file()):
        data = p.read_bytes()
        uid = uuid.uuid4().hex
        client.post('/api/library/intake/chunks', data={'upload_id': uid, 'offset': '0', 'total': str(len(data)), 'filename': p.name},
                    files={'chunk': (p.name, data)})
        while client.get(f'/api/library/intake/{uid}').json()['status'] not in ('ready', 'failed'):
            time.sleep(0.05)
        ids.append(uid)
    step(f'upload {len(ids)} files', t)
    t = time.monotonic()
    trades = declared_trades(expected)
    client.put('/api/library/setup', json={'trades': trades})
    drop = client.post('/api/library/drop', json={'intake_ids': ids}).json()
    while drop['status'] == 'reading':
        time.sleep(0.2)
        drop = client.get(f"/api/library/drop/{drop['id']}").json()
    step(f"read and sort ({len(drop['rows'])} lines)", t)
    t = time.monotonic()
    sorted_ = client.post(f"/api/library/drop/{drop['id']}/sort").json()
    step(f"AI sort of open lines ({sorted_.get('ai_sort', {}).get('asked', 0)} asked)", t)
    t = time.monotonic()
    held = [r['key'] for r in sorted_['rows'] if r.get('look')]
    if held:
        client.post(f"/api/library/drop/{drop['id']}/rows", json={'changes': [{'key': k, 'action': 'keep'} for k in held]})
    acc = client.post(f"/api/library/drop/{drop['id']}/accept").json()
    step(f"accept ({acc.get('added', 0) + acc.get('updated', 0)} items, {len(held)} looked at)", t)
    t = time.monotonic()
    specs = []
    for want in expected['assemblies']:
        r = pick_recipe(want, trades)
        if r:
            read = {k: v['value'] for k, v in R.read_params(r, [want['name']]).items() if v.get('read')}
            specs.append({'recipe': r['id'], **({'params': read} if read else {})})
        else:
            specs.append({'name': want['name'], 'measure': {'each': 'count'}.get(want['measure'], want['measure'])})
    client.put('/api/library/setup', json={'assemblies': [s['recipe'] for s in specs if s.get('recipe')]})
    step(f'tick {len(specs)} assemblies', t)
    t = time.monotonic()
    built = client.post('/api/library/setup/build', json={'assemblies': specs}).json()
    step(f"AI build ({built.get('parts_to_check', 0)} parts to check)", t)
    t = time.monotonic()
    choices = [{'recipe': a['recipe'], 'part': c['key'], 'item_id': c['item_id']} for a in built['assemblies'] if a and a.get('recipe')
               for c in a.get('components') or [] if c.get('bound') and c.get('source') == 'ai' and not c['key'].startswith('extra')]
    conf = client.post('/api/library/setup/parts', json={'choices': choices}).json()
    saved = client.post('/api/library/setup/save', json={'assemblies': [
        {'recipe': a['recipe'], 'name': w['name'],
         'extras': [{'item_id': c['item_id'], 'qty_per': c['qty_per']} for c in a.get('components') or [] if c['key'].startswith('extra')]}
        for a, w in zip(built['assemblies'], expected['assemblies']) if a and a.get('recipe')] + [
        {'name': w['name'], 'measure': a['measure'], 'components': [{'item_id': c['item_id'], 'qty_per': c['qty_per']}
                                                                     for c in a.get('components') or [] if c.get('bound')]}
        for a, w in zip(built['assemblies'], expected['assemblies']) if a and not a.get('recipe') and a.get('components')]}).json()
    step(f"confirm {conf.get('changed', 0)} parts and save {len(saved.get('saved', []))} assemblies "
         f"({saved.get('conditions', {}).get('created', 0)} conditions)", t)
    total = round(time.monotonic() - t_all, 1)
    for name, secs in steps:
        print(f'{secs:7.1f} s  {name}')
    print(f'{total:7.1f} s  machine time, empty Library to saved assemblies')
    return steps, total


if __name__ == '__main__':
    main()
