"""Score the drop box on REAL public documents, file by file, against answers written by hand (truth.json beside each
folder's drop/; the documents and answers live outside the repository and are never committed).

    python scripts/library_real_benchmark.py <root with company folders> [--json out.json] [--reader reader.py]

--reader names a Python file whose extract(data, filename) answers for the hosted document reader (a recorded answer,
or the platform's reader run locally); without it the hard documents are read on this computer only.

For every labeled file: each labeled priced line read right (name found, price within 1 %), read with another price,
or missed; rows read that are none of the labeled lines (junk); labor rates and markups the file states. Files labeled
"junk" should give no rows.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))


def score_file(path: Path, truth: dict) -> dict:
    import library_drop as d
    import library_match as match
    import time
    t0 = time.monotonic()
    try:
        read = d.read_file(path.read_bytes(), path.name)
    except Exception as exc:   # noqa: BLE001
        return {'path': truth['path'], 'error': f'{type(exc).__name__}: {exc}'[:160], 'labeled': len(truth.get('items') or [])}
    rows = [r for r in read['rows'] if r.get('name')]
    # scored: lines printed with a unit price, except whole-job totals (a base bid, a subtotal, a contract sum: not
    # library prices)
    labeled = [it for it in truth.get('items') or [] if it.get('unit_cost') is not None and not _TOTALS.search(it['name'])]
    lump = lambda it: _re.sub(r'[^a-z]', '', str(it.get('unit') or '').lower()) in ('ls', 'lumpsum', 'lot', 'job', '')
    split = {'unit_labeled': sum(1 for it in labeled if not lump(it)), 'unit_right': 0, 'unit_wrong': 0}
    right = wrong = missed = 0
    used, misses = set(), []
    for it in labeled:
        want0 = float(it.get('unit_cost') or 0)
        fits = lambda r: r.get('unit_cost') is not None and want0 and (abs(float(r['unit_cost']) - want0) <= 0.01 * abs(want0)
                                                                        or _per_hundred(it, r, want0, float(r['unit_cost'])))
        best = max(((match.score(it['name'], r['name'])[0], fits(r), k) for k, r in enumerate(rows) if k not in used),
                   key=lambda t: (round(t[0], 1), t[1]), default=(0, False, None))     # two lines of one name: the one at this price
        best = (best[0], best[2])
        if best[0] < 0.55 and _labor_line(it, read, want0):
            right += 1                     # an hourly labor line, read as a labor rate at its price
            continue
        if best[0] < 0.55:
            missed += 1
            misses.append({'item': it['name'], 'why': 'not read'})
            continue
        used.add(best[1])
        r = rows[best[1]]
        want, got = float(it.get('unit_cost') or 0), r.get('unit_cost')
        ok = got is not None and want and (abs(float(got) - want) <= 0.01 * want or _per_hundred(it, r, want, float(got)))
        twin = next((k for k, o in enumerate(rows) if k not in used and o['name'] == r['name'] and o.get('row') == r.get('row')
                     and {o.get('category'), r.get('category')} == {'material', 'labor'}), None)
        if not ok and twin is not None and got is not None and abs(float(got) + float(rows[twin]['unit_cost']) - want) <= 0.01 * want:
            ok = True                      # read as the price book keeps it: a material item and a labor item adding to it
            used.add(twin)
        if ok:
            right += 1
            split['unit_right'] += not lump(it)
        else:
            wrong += 1
            split['unit_wrong'] += not lump(it)
            misses.append({'item': it['name'], 'why': 'price', 'want': f"{want} /{it.get('unit')}",
                           'got': f"{got} /{r.get('unit')}", 'read_as': r['name']})
    junk = [r['name'] for k, r in enumerate(rows) if k not in used]
    # labor rates and markups the file states
    lab_truth = truth.get('labor_rates') or []
    lab_read = list(read.get('labor') or []) + list((read.get('learned') or {}).get('labor_rates') or [])
    lab_read += [r for r in rows if (r.get('category') == 'labor')]
    lab_ok = 0
    for lr in lab_truth:
        for x in lab_read:
            name = x.get('name') or x.get('role') or ''
            rate = x.get('rate') or x.get('base_wage') or x.get('unit_cost')
            if match.score(lr['role'], name)[0] >= 0.5 and rate and abs(float(rate) - float(lr['rate'])) <= 0.01 * float(lr['rate']):
                lab_ok += 1
                break
    mk_truth = {k: v for k, v in (truth.get('markups') or {}).items() if k.endswith('_pct') and v}
    marks = {m['key']: m['value'] for m in (read.get('learned') or {}).get('markups') or []}
    keys = {'overhead_pct': 'overhead', 'profit_pct': 'profit', 'bond_pct': 'bond'}
    mk_ok = sum(1 for k, v in mk_truth.items() if keys.get(k) and abs(float(marks.get(keys[k]) or -1) - float(v)) < 0.01)
    return {**split, 'path': truth['path'], 'seconds': round(time.monotonic() - t0, 2), 'kind': truth.get('kind'), 'readable': truth.get('readable'), 'labeled': len(labeled),
            'right': right, 'wrong': wrong, 'missed': missed, 'junk': len(junk), 'junk_names': junk[:10],
            'labor': len(lab_truth), 'labor_ok': lab_ok, 'markups': len(mk_truth), 'markups_ok': mk_ok, 'misses': misses[:30]}


import re as _re
_TOTALS = _re.compile(r'\b(base bid|sub-?total|total\b|bid price|contract sum|lump-?sum base)', _re.I)
_LABORISH = _re.compile(r'labou?r|helper|foreman|journeym|apprentice|supervis|technician|operator|installer|mechanic|hours?\b|\bhr\b', _re.I)


def _labor_line(it, read, want) -> bool:
    import library_match as match
    if not (_LABORISH.search(it['name']) or _re.match(r'(?i)^(hours?|hrs?|hr)$', str(it.get('unit') or ''))):
        return False
    rates = list(read.get('labor') or []) + [r for r in read.get('rows') or [] if r.get('category') == 'labor']
    return any(match.score(it['name'], x.get('name') or '')[0] >= 0.5 and abs(float(x.get('base_wage') or x.get('unit_cost') or 0) - want) <= 0.01 * want
               for x in rates)


def _per_hundred(it, r, want, got) -> bool:
    """A per-C or per-M price the reader turned into a price of one (14.85 /C read as 0.1485 /ea) is the same price."""
    import library_units as units
    _, div = units.read_unit(str(it.get('unit') or ''))
    return div > 1 and abs(got * div - want) <= 0.01 * want


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('root')
    ap.add_argument('--json')
    ap.add_argument('--reader')
    args = ap.parse_args()
    if args.reader:
        import importlib.util
        import library_docparse
        spec = importlib.util.spec_from_file_location('bench_reader', args.reader)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        library_docparse.EXTRACT = mod.extract
        if hasattr(mod, 'sheets_extract'):
            library_docparse.SHEETS_EXTRACT = mod.sheets_extract
    reports = []
    for folder in sorted(p for p in Path(args.root).iterdir() if (p / 'truth.json').exists()):
        truth = json.loads((folder / 'truth.json').read_text())
        if args.reader and hasattr(mod, 'folder'):
            mod.folder(folder, truth)              # the company's own name, as the app sends it
        files = []
        for f in truth.get('files') or []:
            path = folder / 'drop' / f['path']
            if path.exists():
                files.append(score_file(path, f))
        reports.append({'folder': folder.name, 'files': files})
        t = {k: sum(x.get(k, 0) for x in files) for k in ('labeled', 'right', 'wrong', 'missed', 'junk', 'labor', 'labor_ok',
                                                          'markups', 'markups_ok')}
        print(f"{folder.name:<34} files {len(files)}  lines right {t['right']}/{t['labeled']}  wrong price {t['wrong']}  "
              f"missed {t['missed']}  junk {t['junk']}  labor {t['labor_ok']}/{t['labor']}  markups {t['markups_ok']}/{t['markups']}")
        for x in files:
            if x.get('error'):
                print(f"   ERROR {x['path']}: {x['error']}")
    allf = [x for r in reports for x in r['files']]
    T = {k: sum(x.get(k, 0) for x in allf) for k in ('labeled', 'right', 'wrong', 'missed', 'junk', 'labor', 'labor_ok',
                                                     'markups', 'markups_ok')}
    U = {k: sum(x.get(k, 0) for x in allf) for k in ('unit_labeled', 'unit_right', 'unit_wrong')}
    pct = lambda a, b: f"{100 * a / max(1, b):.0f}%"
    print(f"\nTOTAL {len(allf)} files: priced lines read right {T['right']}/{T['labeled']} ({pct(T['right'], T['labeled'])}), "
          f"wrong price {T['wrong']}, missed {T['missed']}, junk rows {T['junk']}; labor rates {T['labor_ok']}/{T['labor']}; "
          f"markups {T['markups_ok']}/{T['markups']}")
    print(f"UNIT PRICES (a real unit, not a lump sum) right {U['unit_right']}/{U['unit_labeled']} ({pct(U['unit_right'], U['unit_labeled'])}), "
          f"wrong {U['unit_wrong']}; LUMP SUMS right {T['right'] - U['unit_right']}/{T['labeled'] - U['unit_labeled']}")
    by_kind = {}
    for x in allf:
        k = f"{x.get('kind')}/{x.get('readable')}"
        b = by_kind.setdefault(k, [0, 0])
        b[0] += x.get('right', 0)
        b[1] += x.get('labeled', 0)
    print('by kind: ' + ', '.join(f"{k} {v[0]}/{v[1]}" for k, v in sorted(by_kind.items())))
    if args.json:
        Path(args.json).write_text(json.dumps(reports, indent=1))


if __name__ == '__main__':
    main()
