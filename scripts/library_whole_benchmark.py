"""Score the whole cost library a company's drop builds (no AI): item prices, labor rates and markups, against each
company folder's answer key (folder/drop, folder/expected.json with items, labor_rates, markups).

    python scripts/library_whole_benchmark.py <folders root>... [--json out.json]

Items: found (an item in the Library by name) and priced right (the answer's current price, in the Library's unit,
within 2 %), and how many rows the drop held for a person. Labor: each role's rate within 1 %. Markups: overhead,
profit and bond as the answer has them. Junk: Library items that are none of the answer's items, labor roles or
lump sums (what got in that should not have).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
sys.path.insert(0, str(ROOT / 'scripts'))


def run_folder(folder: Path) -> dict:
    try:
        return _run(folder)
    except Exception as exc:   # noqa: BLE001
        return {'folder': folder.name, 'error': f'{type(exc).__name__}: {exc}'[:200]}


def _run(folder: Path) -> dict:
    work = tempfile.mkdtemp(prefix='otp-whole-')
    os.environ['SPLINE_WORKSPACE'] = work
    import config
    config.WORKSPACE_DIR = Path(work)
    import costbook
    import library_drop as d
    import library_match as match
    import library_qty as Q
    from library_setup_benchmark import division_group
    exp = json.loads((folder / 'expected.json').read_text())
    files = []
    for i, p in enumerate(sorted(q for q in (folder / 'drop').rglob('*') if q.is_file())):
        try:
            files.append({'index': i, 'name': p.name, '_read': d.read_file(p.read_bytes(), p.name)})
        except Exception:   # noqa: BLE001
            continue
    labor_read = [x for f in files for x in (f['_read'].get('labor') or [])]
    marks = {}
    for f in files:
        for m in ((f['_read'].get('learned') or {}).get('markups') or []):
            marks.setdefault(m['key'], m['value'])
    drop = {'id': '0' * 32, 'files': files, 'rows': [], 'status': 'ready'}
    d.finish(drop)
    held = sum(1 for r in drop['rows'] if r.get('look') and r.get('state') != 'skip')
    rows = [d._item_row(r) for r in drop['rows'] if r.get('state') != 'skip' and r.get('name')]
    if rows:
        st = costbook.stage_rows('items', rows, filename='bench', by='bench')
        costbook.commit(st['preview_id'], by='bench')
    lib = [dict(r, _n=match.Name(r.get('name'))) for r in costbook.load()['items'].values() if not r.get('sample')]
    # items and prices
    found = priced = 0
    misses = []
    used = set()
    for it in exp.get('items') or []:
        best = max(((match.score(it['name'], r['_n'])[0], r) for r in lib), key=lambda t: t[0], default=(0, None))
        if best[0] < 0.6:
            misses.append({'item': it['name'], 'why': 'not in the Library'})
            continue
        found += 1
        r = best[1]
        used.add(r['id'])
        want = float(it.get('unit_cost') or 0)
        gots = []
        if r.get('unit_cost') is not None:
            name = f"{it['name']} {r.get('name')}"
            for kind in ('sf', 'lf', 'gal', 'lb', 'cy', 'bf', 'ea'):        # answer units in one Library unit, any way they convert
                a, b2 = Q.item_units(1.0, kind, r.get('unit') or '', name), Q.item_units(1.0, kind, it.get('unit') or '', name)
                if a and b2:
                    gots.append(float(r['unit_cost']) * a / b2)
            per = Q.convert(1.0, r.get('unit') or '', it.get('unit') or '', it['name'])
            if per:
                gots.append(float(r['unit_cost']) / per)
        got = min(gots, key=lambda g: abs(g - want)) if gots and want else None
        if want and got is not None and abs(got - want) <= 0.02 * want:
            priced += 1
        else:
            src = r.get('source') if isinstance(r.get('source'), dict) else {}
            misses.append({'item': it['name'], 'why': 'price', 'want': f"{want} /{it.get('unit')}",
                           'got': f"{r.get('unit_cost')} /{r.get('unit')}", 'lib_name': r.get('name'),
                           'from': src.get('doc') or src.get('label'), 'truth_file': it.get('winning_file'),
                           'ratio': round(got / want, 3) if got and want else None})
    # labor rates
    labor_ok = 0
    truth_labor = exp.get('labor_rates') or []
    for lr in truth_labor:
        cands = [x for x in labor_read] + [r for r in lib if (r.get('category') == 'labor')]
        best = max(((match.score(lr['role'], x.get('name') or x.get('role') or '')[0], x) for x in cands), key=lambda t: t[0], default=(0, None))
        rate = (best[1] or {}).get('rate') or (best[1] or {}).get('base_wage') or (best[1] or {}).get('unit_cost')
        if best[0] >= 0.5 and rate and abs(float(rate) - lr['rate']) <= 0.01 * lr['rate']:
            labor_ok += 1
        for r in lib:
            if match.score(lr['role'], r['_n'])[0] >= 0.5:
                used.add(r['id'])
    # markups
    tm = exp.get('markups') or {}
    keys = {'overhead_pct': 'overhead', 'profit_pct': 'profit', 'bond_pct': 'bond'}
    mk_total = sum(1 for k in keys if tm.get(k) not in (None, 0))
    mk_ok = sum(1 for k, key in keys.items() if tm.get(k) not in (None, 0) and abs(float(marks.get(key) or -1) - float(tm[k])) < 0.01)
    # junk: Library items that are none of the answer's items, labor roles or lump sums
    for ls in exp.get('lump_sum_lines_not_library') or []:
        for r in lib:
            if match.score(ls['name'], r['_n'])[0] >= 0.6:
                used.add(r['id'])
    junk = [r['name'] for r in lib if r['id'] not in used and (r.get('category') or 'material') != 'labor']
    return {'folder': folder.name, 'group': division_group(exp, []), 'items': len(exp.get('items') or []), 'found': found,
            'priced': priced, 'held': held, 'labor': len(truth_labor), 'labor_ok': labor_ok, 'markups': mk_total,
            'markups_ok': mk_ok, 'junk': len(junk), 'junk_names': junk[:15], 'misses': misses[:40]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('roots', nargs='+')
    ap.add_argument('--json')
    args = ap.parse_args()
    import multiprocessing as mp
    folders = [p for root in args.roots for p in sorted(Path(root).iterdir()) if (p / 'expected.json').exists()]
    with mp.get_context('spawn').Pool(min(6, len(folders) or 1)) as pool:
        reps = pool.map(run_folder, folders)
    t = {k: 0 for k in ('items', 'found', 'priced', 'held', 'labor', 'labor_ok', 'markups', 'markups_ok', 'junk')}
    for r in reps:
        if r.get('error'):
            print(f"{r['folder']:<28} ERROR {r['error']}")
            continue
        for k in t:
            t[k] += r[k]
        print(f"{r['folder']:<28} {r['group']:<6} items found {r['found']}/{r['items']} priced right {r['priced']}  held {r['held']}  "
              f"labor {r['labor_ok']}/{r['labor']}  markups {r['markups_ok']}/{r['markups']}  junk {r['junk']}")
    pct = lambda a, b: f"{100 * a / max(1, b):.0f}%"
    print(f"\nTOTAL items in Library {t['found']}/{t['items']} ({pct(t['found'], t['items'])}), priced right {t['priced']} "
          f"({pct(t['priced'], t['items'])}); rows held for a person {t['held']}; labor rates {t['labor_ok']}/{t['labor']} "
          f"({pct(t['labor_ok'], t['labor'])}); markups {t['markups_ok']}/{t['markups']} ({pct(t['markups_ok'], t['markups'])}); "
          f"junk items {t['junk']}")
    if args.json:
        Path(args.json).write_text(json.dumps({'totals': t, 'folders': reps}, indent=1))


if __name__ == '__main__':
    main()
