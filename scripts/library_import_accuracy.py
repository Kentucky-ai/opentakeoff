"""Score the Library drop's reading against labeled documents.

    python scripts/library_import_accuracy.py                       # the repo's fictional fixtures
    python scripts/library_import_accuracy.py --corpus /path/corpus  # a corpus laid out per its CONTRACT.md
    options: --json out.json  --only <substring>  --timeout 180  --workers 4

Each file is read in its own child process with a time limit, exactly as the drop reads it (library_drop.read_file then
finish), so a crash or a hang is caught and counted, never hidden.

What is measured (a wrong price is worse than a missing one):
    silent wrong   an item imported WITHOUT a "needs a look" flag whose unit or price disagrees with the truth
    precision      right / (right + silent wrong), over items that would import without a look
    recall         items right and imported without a look / priced items in the truth
    caught         items the drop flagged for a look (right or wrong): they are held until the person decides
    extra          rows that are not in a complete truth file and would import without a look (counted as silent wrong)
    refusals       files the truth says must be refused cleanly: refused with a plain message, no crash
Lump sums are not library prices: a truth LS line is expected to stay out.
Results are broken down by source slice, document type, format and trade.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import re
import sys
import tempfile
import time
import traceback
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
FIXTURES = ROOT / 'backend' / 'tests' / 'fixtures' / 'library_import'
CSI = {'01': 'general', '03': 'concrete', '04': 'masonry', '05': 'structural steel', '06': 'carpentry', '07': 'roofing',
       '08': 'doors', '09': 'drywall', '10': 'specialties', '21': 'fire sprinkler', '22': 'plumbing', '23': 'mechanical',
       '26': 'electrical', '27': 'low voltage', '28': 'fire alarm', '31': 'sitework', '32': 'sitework', '33': 'sitework'}
TRADE_OK = {'drywall': {'drywall', 'acoustical ceiling', 'insulation', 'paint', 'flooring', 'wall covering'},
            'doors': {'doors', 'windows', 'glazing', 'low voltage'}, 'carpentry': {'carpentry', 'casework', 'wood base'},
            'roofing': {'roofing', 'insulation', 'waterproofing', 'siding'}, 'sitework': {'sitework', 'landscaping', 'concrete'},
            'general': {'general', ''}, 'specialties': {'specialties', 'conveying', 'equipment', 'furnishings'}}
KIND_OK = {'price_sheet': {'prices', 'catalog'}, 'bid_tab': {'bid_tab'}, 'bid': {'bid'}, 'quote': {'quote'},
           'invoice': {'invoice'}, 'qb_items': {'qb_items'}, 'qb_purchases': {'qb_purchases'},
           'takeoff_export': {'takeoff', 'prices'}, 'cost_catalog': {'catalog', 'prices'}, 'labor_rates': {'labor'}}


def _child(path: str, name: str, work: str, out):
    try:
        os.environ['SPLINE_WORKSPACE'] = work
        import config
        config.WORKSPACE_DIR = Path(work)
        import library_drop as drop_mod
        started = time.monotonic()
        data = Path(path).read_bytes()
        read = drop_mod.read_file(data, name)
        drop = {'id': '0' * 32, 'files': [{'index': 0, 'name': name, '_read': read,
                                           'doc_date': (read.get('head') or {}).get('date', '')}], 'rows': [], 'status': 'ready'}
        drop_mod.finish(drop)
        rows = [{k: r.get(k) for k in ('name', 'unit', 'unit_cost', 'trade', 'category', 'code', 'description', 'state')}
                | {'flagged': bool(r.get('look')), 'looks': [l.get('why') for l in r.get('look') or []]} for r in drop['rows']]
        out.put({'ok': True, 'kind': read['kind'], 'rows': rows, 'notes': read.get('notes') or [],
                 'learned': drop.get('learned') or {}, 'labor': drop.get('labor') or [], 'seconds': time.monotonic() - started})
    except Exception as exc:   # noqa: BLE001 - a plain refusal is fine; anything else is a crash to fix
        import company_library as lib
        refused = isinstance(exc, lib.LibraryError)
        out.put({'ok': False, 'refused': refused, 'error': (getattr(exc, 'message', '') or str(exc))[:300],
                 'trace': '' if refused else traceback.format_exc()[-1500:]})


class Worker:
    """One persistent child process that reads files one at a time (imports once), killed and replaced when a file runs
    past its time limit, so a hang is caught and counted without paying the start-up for every file."""

    def __init__(self):
        self.ctx = mp.get_context('spawn')
        self._start()

    def _start(self):
        self.work = tempfile.mkdtemp(prefix='otp-acc-')
        self.inbox, self.outbox = self.ctx.Queue(), self.ctx.Queue()
        self.proc = self.ctx.Process(target=_serve, args=(self.work, self.inbox, self.outbox), daemon=True)
        self.proc.start()

    def run(self, path: Path, timeout: float) -> dict:
        started = time.monotonic()
        self.inbox.put((str(path), path.name))
        try:
            res = self.outbox.get(timeout=timeout)
        except Exception:   # noqa: BLE001 - no answer in time: a hang, or the child died
            alive = self.proc.is_alive()
            self.proc.kill()
            self.proc.join()
            self._start()
            return {'ok': False, 'hang': alive, 'crash': not alive, 'seconds': timeout,
                    'error': f'no answer in {timeout:.0f} s' if alive else 'the reader process died'}
        res.setdefault('seconds', time.monotonic() - started)
        return res

    def close(self):
        self.proc.kill()


def _serve(work, inbox, outbox):
    while True:
        path, name = inbox.get()
        _child(path, name, work, outbox)


def norm_trade(t):
    t = str(t or '')
    return CSI.get(t, t)


def unit_of(text):
    import library_docs as docs
    import library_units as units
    text = docs._tab_line(str(text or '')).strip()          # "Cu. Yard" -> CY, "Linear Foot" -> LF
    text = {'CUYD': 'CY', 'SQYD': 'SY', 'LNFT': 'LF', 'LBS': 'LB', 'TONS': 'TON', 'MO': 'MONTH', 'EACH': 'EA', 'SQFT': 'SF',
            'VF': 'LF'}.get(text.upper().rstrip('.'), text)
    u, d = units.read_unit(text or '')
    if d == 1:
        u, _ = units.read_unit(text or '', supplier=False)
    return {'each': 'ea'}.get(u, u)



_DIVISORS = {'C': 100, 'CLF': 100, 'CSF': 100, 'M': 1000, 'MLF': 1000, 'MSF': 1000, 'MBF': 1000, 'CWT': 100}


def units_divisor(t):
    """100 or 1000 when the truth price is per C or per M (a hundred or a thousand of something), else 1."""
    return _DIVISORS.get(str(t.get('unit') or '').strip().upper().rstrip('.').replace(' ', ''), 1)


def units_divided(t):
    return units_divisor(t) > 1

def score(truth: dict, res: dict) -> dict:
    import library_match as match
    rows = res.get('rows') or []
    want, seen_truth = [], set()
    for t in truth.get('items') or []:
        same = (match.normalize(str(t.get('name'))), str(t.get('unit') or '').upper(), t.get('unit_cost'), t.get('category'))
        if same in seen_truth:
            continue          # the file lists the same item at the same price twice (two cost codes): one Library item
        seen_truth.add(same)
        if t.get('unit_cost') is None and str(t.get('unit') or '').strip().upper() in ('LS', 'L.S.', 'LUMP SUM'):
            continue
        want.append(t)
    used, out = set(), defaultdict(int)
    problems = []
    for t in want:
        lump = str(t.get('unit') or '').strip().upper().rstrip('.') in ('LS', 'L.S', 'LUMP SUM', 'LOT')
        t_name = re.sub(r'\s-\s*labor$', '', str(t['name']).rsplit(':', 1)[-1], flags=re.I)
        t_labor = bool(re.search(r'\s-\s*labor$', str(t['name']), re.I))
        best = None
        for i, r in enumerate(rows):
            if i in used or (t_labor and r.get('category') != 'labor'):
                continue
            s = max(match.score(t_name, r['name'] or '')[0], match.score(t_name, r.get('description') or '')[0])
            if t.get('code') and r.get('code') and str(t['code']).strip().lower() == str(r['code']).strip().lower():
                s = max(s, 0.95)
            if t.get('category') in ('material', 'labor', 'equipment', 'subcontract') and r.get('category') == t.get('category'):
                s += 0.01            # the same name as material and as labor: pair like with like
            if s >= 0.8 and (best is None or s > best[0]):
                best = (s, i, r)
        if lump:
            if best is not None and not best[2]['flagged']:
                out['lump_imported'] += 1
            if best is not None:
                used.add(best[1])
            continue
        if best is None:
            out['missed'] += 1
            problems.append({'truth': t['name'], 'got': None})
            continue
        used.add(best[1])
        r = best[2]
        # an estimate priced in parts (Material | Labor, or Mat | Lab Hrs x Rate | Equip | Sub) comes in as one Library
        # item per part; the truth's total is their sum
        if t.get('unit_cost') is not None and any(k in t for k in ('material', 'labor', 'labor_hours', 'equipment', 'sub')):
            twins = [(i, x) for i, x in enumerate(rows) if i not in used and match.normalize(x['name']) == match.normalize(r['name'])
                     and x.get('category') != r.get('category') and x.get('unit_cost') is not None]
            total = (r.get('unit_cost') or 0) + sum(x['unit_cost'] for _, x in twins)
            if twins and abs(total - t['unit_cost']) <= max(0.011, 0.01 * abs(t['unit_cost'])):
                used.update(i for i, _ in twins)
                r = {**r, 'unit_cost': total, 'flagged': r['flagged'] or any(x['flagged'] for _, x in twins)}
        tu, ru = unit_of(t.get('unit')), unit_of(r.get('unit'))
        unit_ok = not t.get('unit') or tu == ru or (tu == 'ea' and not ru) or (units_divided(t) and ru in (tu, 'ea', 'lf', 'lb', 'sf'))
        if t.get('unit_cost') is None:
            price_ok = r.get('unit_cost') is None
        else:
            close = lambda a, b: abs(a - b) <= max(0.011, 0.01 * abs(b))
            divisor = units_divisor(t)
            price_ok = r.get('unit_cost') is not None and (close(r['unit_cost'], t['unit_cost']) or (
                divisor > 1 and close(r['unit_cost'], t['unit_cost'] / divisor)) or (
                divisor > 1 and ru == tu and close(r['unit_cost'], t['unit_cost'] * divisor)))   # $615 per MSF kept per MSF   # "$925 per M" and "$0.925 each" are one price
        ok = unit_ok and price_ok
        trade_ok = (r.get('trade') or '') in TRADE_OK.get(norm_trade(t.get('trade')), {norm_trade(t.get('trade'))})
        out['trade_right'] += trade_ok
        out['trade_scored'] += 1
        if r['flagged']:
            out['caught_right' if ok else 'caught_wrong'] += 1
        else:
            out['right' if ok else 'silent_wrong'] += 1
        if not ok:
            problems.append({'truth': f"{t['name']} | {t.get('unit')} | {t.get('unit_cost')}",
                             'got': f"{r['name']} | {r.get('unit')} | {r.get('unit_cost')}", 'flagged': r['flagged']})
    out['truth'] = len([t for t in want if str(t.get('unit') or '').strip().upper().rstrip('.') not in ('LS', 'L.S', 'LUMP SUM', 'LOT')])
    if truth.get('complete'):
        extra = [r for i, r in enumerate(rows) if i not in used and not r['flagged']]
        out['extra'] = len(extra)
        for r in extra[:10]:
            problems.append({'truth': None, 'got': f"{r['name']} | {r.get('unit')} | {r.get('unit_cost')}", 'extra': True})
    return dict(out), problems


def find_cases(corpus: Path, only: str):
    cases = []
    if corpus == FIXTURES:
        for truth in sorted(corpus.glob('*.truth.json')):
            f = corpus / truth.name[:-len('.truth.json')]
            cases.append(('fixtures', f, truth, {}))
    else:
        for slice_dir in sorted(p for p in corpus.iterdir() if p.is_dir()):
            meta = {}
            man = slice_dir / 'manifest.jsonl'
            if man.exists():
                for line in man.read_text(errors='replace').splitlines():
                    try:
                        m = json.loads(line)
                        meta[Path(m['file']).name] = m
                    except (ValueError, KeyError):
                        continue
            for truth in sorted(slice_dir.rglob('*.truth.json')):
                name = truth.name[:-len('.truth.json')]
                candidates = [p for p in (slice_dir / 'files' / name, truth.parent / name, truth.parent.parent / 'files' / name,
                                          truth.parent.parent / name) if p.exists()]
                if not candidates:
                    hits = list(slice_dir.rglob(name))
                    candidates = [h for h in hits if not h.name.endswith('.truth.json')]
                if candidates:
                    cases.append((slice_dir.name, candidates[0], truth, meta.get(name, {})))
    if only:
        cases = [c for c in cases if only in str(c[1])]
    return cases


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--corpus', default=str(FIXTURES))
    ap.add_argument('--json')
    ap.add_argument('--only', default='')
    ap.add_argument('--timeout', type=float, default=180)
    ap.add_argument('--workers', type=int, default=max(1, min(6, (os.cpu_count() or 2) - 1)))
    ap.add_argument('--sample', type=int, default=0, help='at most this many files per slice (a fixed random sample)')
    ap.add_argument('--slices', default='', help='comma-separated slice names to run')
    args = ap.parse_args()
    corpus = Path(args.corpus)
    cases = find_cases(corpus, args.only)
    if args.slices:
        keep = set(args.slices.split(','))
        cases = [c for c in cases if c[0] in keep]
    if args.sample:
        import random
        by = {}
        for c in cases:
            by.setdefault(c[0], []).append(c)
        cases = [c for group in by.values() for c in (random.Random(7).sample(group, args.sample) if len(group) > args.sample else group)]
    from concurrent.futures import ThreadPoolExecutor
    results = []

    def one(case):
        slice_name, path, truth_path, meta = case
        truth = json.loads(truth_path.read_text())
        if truth.get('bidder_unverified'):
            slice_name = 'label-unverified'    # the label's bidder column could not be checked: kept out of the headline
        res = run_one(path, args.timeout)
        entry = {'slice': slice_name, 'file': str(path.relative_to(corpus)) if corpus in path.parents else path.name,
                 'doc_type': truth.get('doc_type') or truth.get('kind') or meta.get('doc_type', ''),
                 'format': meta.get('format') or path.suffix.lower().lstrip('.'),
                 'trades': sorted({norm_trade(i.get('trade')) for i in truth.get('items') or []} - {''}),
                 'expect': truth.get('expect') or 'items', 'seconds': round(res.get('seconds', 0), 2),
                 'kind': res.get('kind', ''), 'ok': res.get('ok', False), 'error': res.get('error', ''),
                 'hang': res.get('hang', False), 'crash': bool(res.get('trace')) or res.get('crash', False),
                 'refused': res.get('refused', False), 'trace': res.get('trace', '')}
        if res.get('ok'):
            counts, problems = score(truth, res)
            entry.update(counts=counts, problems=problems[:30])
            must = truth.get('must_flag') or []
            if must:
                flagged = {r['name'] for r in res['rows'] if r['flagged']}
                import library_match as match
                entry['must_flag_missed'] = [m for m in must if not any(match.score(m, f)[0] >= 0.8 for f in flagged)]
            entry['sorted_right'] = res['kind'] in KIND_OK.get(entry['doc_type'], {entry['doc_type']})
            entry['learned'] = {'markups': {m['key']: m['value'] for m in res['learned'].get('markups') or []},
                                'exclusions': len(res['learned'].get('exclusions') or []), 'labor': len(res.get('labor') or [])}
            entry['truth_learned'] = {'markups': {k: v for k, v in (truth.get('markups') or {}).items() if v is not None},
                                      'exclusions': len(truth.get('exclusions') or []), 'labor': len(truth.get('labor_rates') or [])}
        else:
            entry['counts'] = {'truth': len(truth.get('items') or [])} if entry['expect'] == 'items' else {}
        return entry

    started = time.monotonic()
    from concurrent.futures import as_completed
    import queue as queue_mod
    workers = queue_mod.Queue()
    for _ in range(args.workers):
        workers.put(Worker())
    global run_one

    def run_one(path, timeout):
        w = workers.get()
        try:
            return w.run(path, timeout)
        finally:
            workers.put(w)
    with ThreadPoolExecutor(args.workers) as pool:
        for future in as_completed([pool.submit(one, c) for c in cases]):
            entry = future.result()
            results.append(entry)
            c = entry.get('counts') or {}
            flag = 'HANG' if entry['hang'] else 'CRASH' if entry['crash'] else 'refused' if entry['refused'] else ''
            print(f"{entry['file'][:60]:<60} {entry['kind'] or '-':<12} right {c.get('right', 0):>4}/{c.get('truth', 0):<4} "
                  f"silent-wrong {c.get('silent_wrong', 0) + c.get('extra', 0):>3} caught {c.get('caught_right', 0) + c.get('caught_wrong', 0):>3} "
                  f"missed {c.get('missed', 0):>3} {entry['seconds']:>6}s {flag}", flush=True)
    summary = summarize(results)
    summary['wall_seconds'] = round(time.monotonic() - started, 1)
    print_summary(summary)
    if args.json:
        Path(args.json).write_text(json.dumps({'summary': summary, 'files': results}, indent=1))


def _add(acc, entry):
    c = entry.get('counts') or {}
    for k in ('truth', 'right', 'silent_wrong', 'extra', 'caught_right', 'caught_wrong', 'missed', 'trade_right',
              'trade_scored', 'lump_imported'):
        acc[k] += c.get(k, 0)
    acc['files'] += 1
    acc['seconds'] += entry['seconds']
    acc['crash'] += entry['crash']
    acc['hang'] += entry['hang']
    acc['refused'] += entry['refused'] and entry['expect'] == 'items'
    acc['sorted_right'] += bool(entry.get('sorted_right'))
    return acc


def _rates(acc):
    wrong = acc['silent_wrong'] + acc['extra']
    acc['precision'] = round(100 * acc['right'] / max(1, acc['right'] + wrong), 2)
    acc['recall'] = round(100 * acc['right'] / max(1, acc['truth']), 2)
    acc['recall_with_look'] = round(100 * (acc['right'] + acc['caught_right']) / max(1, acc['truth']), 2)
    acc['trade_accuracy'] = round(100 * acc['trade_right'] / max(1, acc['trade_scored']), 2)
    return acc


def summarize(results):
    def new():
        return defaultdict(float)
    total, by = new(), {'slice': defaultdict(new), 'doc_type': defaultdict(new), 'format': defaultdict(new),
                        'trade': defaultdict(new)}
    refusals = {'expected': 0, 'clean': 0}
    for e in results:
        if e['expect'] == 'refuse_cleanly':
            refusals['expected'] += 1
            refusals['clean'] += (not e['crash'] and not e['hang'] and (e['refused'] or (e['ok'] and not (e.get('counts') or {}).get('right'))))
        if e['slice'] != 'label-unverified':
            _add(total, e)
        for key in ('slice', 'doc_type', 'format'):
            _add(by[key][e[key] or '?'], e)
        for t in e['trades'] or ['?']:
            _add(by['trade'][t], e)
    out = {'total': _rates(dict(total)), 'refusals': refusals}
    for key, groups in by.items():
        out['by_' + key] = {k: _rates(dict(v)) for k, v in sorted(groups.items())}
    out['crashes'] = [e['file'] + ': ' + e['error'] for e in results if e['crash']]
    out['hangs'] = [e['file'] for e in results if e['hang']]
    return out


def print_summary(s):
    t = s['total']
    print(f"\nFILES {int(t['files'])}  sorted right {int(t['sorted_right'])}  crashes {int(t['crash'])}  hangs {int(t['hang'])}  "
          f"unexpected refusals {int(t['refused'])}")
    print(f"ITEMS truth {int(t['truth'])}  right {int(t['right'])}  SILENT WRONG {int(t['silent_wrong'] + t['extra'])}  "
          f"caught for a look {int(t['caught_right'] + t['caught_wrong'])}  missed {int(t['missed'])}")
    print(f"PRECISION {t['precision']} %   RECALL {t['recall']} %   recall incl. looked-at {t['recall_with_look']} %   "
          f"trades {t['trade_accuracy']} %   {t['seconds']:.0f} s total; model calls 0")
    print(f"refusals expected {s['refusals']['expected']}, clean {s['refusals']['clean']}")
    for key in ('by_slice', 'by_doc_type', 'by_format', 'by_trade'):
        print(f'\n{key[3:]}:')
        for k, v in s[key].items():
            print(f"  {k:<22} files {int(v['files']):>4}  precision {v['precision']:>6}  recall {v['recall']:>6}  "
                  f"silent-wrong {int(v['silent_wrong'] + v['extra']):>4}  crash {int(v['crash'])}  hang {int(v['hang'])}")
    for c in s['crashes'][:20]:
        print('CRASH', c)
    for h in s['hangs'][:20]:
        print('HANG', h)


if __name__ == '__main__':
    main()
