"""Score the assemblies the Library builds from a company's own files against what an estimator expects.

    python scripts/library_assembly_accuracy.py <folders root> [--json out.json] [--only name]

Each persona folder holds the files an estimator would drop (folder/drop or the folder itself) and expected.json with
"assemblies": [{name, trade, measure, per, components: [{item, quantity_per_unit, unit}]}]. The folder is dropped and
accepted as is (every row kept), then library_assemblies.propose runs. For each expected assembly the best proposal of
the same measure is found; scored:
    found        a proposal of the same measure shares at least half the expected components
    components   expected components bound to an item whose name matches (score >= 0.6)
    quantity     of those, quantity per unit of measure within 15 % (per the expected unit of measure)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))


PERIMETER_PER_SF = 0.2   # about a 20 x 20 ft room: 80 LF of edge per 400 SF


def per_measure(comp, prop):
    """The component's quantity per unit of the assembly's measure (per LF of wall, per SF, per EA)."""
    factor = 1.0
    if prop['measure'] == 'area' and comp['basis'] == 'perimeter_lf':
        factor = PERIMETER_PER_SF                        # edge parts are priced on the room perimeter
    if prop['measure'] == 'linear' and comp['basis'] == 'wall_sf':
        factor = float(prop['params'].get('height', {}).get('value') or 0) or 1.0
    return comp['qty_per'] * factor


def want_in_item_units(wc, want, got_unit=''):
    """The expected quantity in the item's own unit, per SF / LF / EA of the assembly (our measures)."""
    q = float(wc.get('quantity_per_unit') or 0)
    if str(want.get('per') or '').upper() == 'SY':
        q /= 9.0                                         # we measure areas in SF
    unit, item_unit = str(wc.get('unit') or '').upper(), str(wc.get('item_unit') or wc.get('unit') or '').upper()
    import library_units as lu
    base, divisor = lu.read_unit(unit)
    got = str(got_unit or '').lower()
    if divisor > 1 and (not got or base == got or unit in ('C', 'M') and got in ('lf', 'ft', 'sf')):
        q *= divisor                                     # per C, M, CWT, MSF: the Library keeps the price per one
    if unit == 'LF' and item_unit in ('EA', 'PC', 'STICK'):
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:ft|')", wc['item'], re.I)
        if m:
            q /= float(m.group(1))                       # 2 LF of 10 ft track = 0.2 EA
    return q


# the free-text trades of the hand-built answers, as the catalog trades a company would pick in its setup
TRADE_WORDS = {'painting': 'paint', 'hollow metal': 'doors', 'structured cabling': 'low voltage', 'elevators': 'conveying',
               'site utilities': 'sitework', 'fencing': 'sitework', 'storefront': 'glazing', 'tile': 'flooring',
               'hvac sheet metal': 'mechanical', 'rough carpentry': 'carpentry', 'foodservice equipment': 'equipment',
               'gypsum board': 'drywall', 'wood doors': 'doors', 'sanitary sewer': 'sitework', 'hvac': 'mechanical',
               'cast-in-place concrete': 'concrete', 'toilet partitions': 'specialties', 'carpet': 'flooring',
               'ductwork': 'mechanical', 'toilet accessories': 'specialties', 'finish carpentry': 'carpentry',
               'water distribution': 'sitework', 'access control': 'low voltage', 'resilient flooring': 'flooring',
               'acoustical ceilings': 'acoustical ceiling', 'wood framing': 'carpentry', 'low slope roofing': 'roofing',
               'lighting': 'electrical', 'dry sprinkler': 'fire sprinkler', 'site concrete': 'concrete',
               'misc metals': 'structural steel', 'residential appliances': 'equipment', 'sheet metal': 'roofing',
               'pre-engineered metal buildings': 'special construction', 'concrete masonry': 'masonry',
               'ceramic tile': 'flooring', 'interior glazing': 'glazing', 'curtain wall': 'glazing', 'security': 'low voltage',
               'entrances': 'glazing', 'plumbing fixtures': 'plumbing', 'railings and stairs': 'structural steel',
               'steep roofing': 'roofing', 'earthwork': 'sitework', 'asphalt paving': 'sitework', 'window treatments': 'furnishings',
               'steel deck': 'structural steel', 'steep slope roofing': 'roofing', 'footings': 'concrete',
               'cooking equipment': 'equipment', 'lockers': 'specialties', 'lifts and dumbwaiters': 'conveying',
               'joint sealants': 'waterproofing', 'interior painting': 'paint', 'branch power': 'electrical',
               'fire protection specialties': 'specialties', 'cold storage': 'special construction',
               'loading dock equipment': 'equipment', 'foundation walls': 'concrete'}


def declared_trades(expected):
    """The trades a company would pick in its setup, read from its answer key's assemblies."""
    import library_sort as sort
    import trade_catalog
    ids = {t.id for t in trade_catalog.TRADES if not t.legacy}
    out = []
    for a in expected.get('assemblies') or []:
        t = str(a.get('trade') or '').strip().lower()
        t = t if t in ids else TRADE_WORDS.get(t) or sort.trade_from_label(t)
        if t in ids and t not in out:
            out.append(t)
    return out


def run_folder(folder: Path):
    work = tempfile.mkdtemp(prefix='otp-asm-')
    os.environ['SPLINE_WORKSPACE'] = work
    import config
    config.WORKSPACE_DIR = Path(work)
    import costbook
    import library_assemblies as A
    import library_drop as d
    import library_match as match
    expected = json.loads((folder / 'expected.json').read_text())
    if os.environ.get('ASM_DECLARED'):
        import settings
        settings.update_settings(trades_in_scope=declared_trades(expected))   # the company filled in its setup
    src = folder / 'drop' if (folder / 'drop').is_dir() else folder
    files = []
    for i, p in enumerate(sorted(q for q in src.rglob('*') if q.is_file() and not q.name.endswith(('.json', '.jsonl', '.md')))):
        try:
            files.append({'index': i, 'name': p.name, '_read': d.read_file(p.read_bytes(), p.name)})
        except Exception:   # noqa: BLE001 - a refused file is fine here
            continue
    drop = {'id': '0' * 32, 'files': files, 'rows': [], 'status': 'ready'}
    d.finish(drop)
    items = [d._item_row(r) for r in drop['rows'] if r.get('state') != 'skip' and r.get('name')]
    if items:
        staged = costbook.stage_rows('items', items, filename='bench', by='bench')
        costbook.commit(staged['preview_id'], by='bench')
    props = A.propose(rows=drop['rows'])['assemblies']
    out = []
    for want in expected.get('assemblies') or []:
        best = None
        for prop in props:
            if prop['measure'] != {'each': 'count'}.get(want.get('measure'), want.get('measure')):
                continue
            bound = [c for c in prop['components'] if c.get('bound')]
            hits = []
            for wc in want.get('components') or []:
                cand = max(((match.score(wc['item'], c['item'] or '')[0], c) for c in bound), key=lambda t: t[0], default=(0, None))
                if cand[0] >= 0.6:
                    hits.append((wc, cand[1], cand[0]))
            name_score = match.score(want['name'], prop['name'])[0]
            key = (len(hits), round(sum(h[2] for h in hits), 3), name_score)
            if best is None or key > best[0]:
                best = (key, prop, hits)
        n = len(want.get('components') or [])
        if best is None or best[0][0] * 2 < max(1, n):
            out.append({'name': want['name'], 'found': False, 'components': n, 'matched': 0, 'qty_ok': 0})
            continue
        _, prop, hits = best
        qty_ok = 0
        detail = []
        for wc, c, _ in hits:
            got = per_measure(c, prop)
            target = want_in_item_units(wc, want, c.get('unit'))
            ok = abs(got - target) <= 0.15 * abs(target) if target else False
            qty_ok += ok
            detail.append({'want': f"{wc['item']} {wc.get('quantity_per_unit')} {wc.get('unit')}",
                           'got': f"{c['item']} {round(got, 4)} {c.get('unit')}", 'ok': ok,
                           'ratio': round(got / target, 3) if target else None, 'rule': c.get('rule', '')})
        out.append({'name': want['name'], 'found': True, 'proposal': prop['name'], 'components': n, 'matched': len(hits),
                    'qty_ok': qty_ok, 'detail': detail})
    return {'folder': folder.name, 'expected': len(expected.get('assemblies') or []), 'proposals': len(props), 'results': out}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('root')
    ap.add_argument('--json')
    ap.add_argument('--only', default='')
    ap.add_argument('--declared', action='store_true', help='each company has picked its trades in setup')
    args = ap.parse_args()
    if args.declared:
        os.environ['ASM_DECLARED'] = '1'
    import multiprocessing as mp
    folders = [p for p in sorted(Path(args.root).iterdir()) if (p / 'expected.json').exists() and args.only in p.name]
    ctx = mp.get_context('spawn')
    with ctx.Pool(min(4, len(folders) or 1)) as pool:
        reports = pool.map(run_folder, folders)
    totals = {'expected': 0, 'found': 0, 'components': 0, 'matched': 0, 'qty_ok': 0}
    for rep in reports:
        f = sum(r['found'] for r in rep['results'])
        c = sum(r['components'] for r in rep['results'])
        m = sum(r['matched'] for r in rep['results'])
        q = sum(r['qty_ok'] for r in rep['results'])
        totals['expected'] += rep['expected']
        totals['found'] += f
        totals['components'] += c
        totals['matched'] += m
        totals['qty_ok'] += q
        print(f"{rep['folder']:<24} assemblies found {f}/{rep['expected']}  components {m}/{c}  quantities right {q}/{m}  "
              f"(proposals {rep['proposals']})")
    t = totals
    print(f"\nTOTAL assemblies found {t['found']}/{t['expected']} ({100 * t['found'] / max(1, t['expected']):.0f} %), "
          f"components bound {t['matched']}/{t['components']} ({100 * t['matched'] / max(1, t['components']):.0f} %), "
          f"quantities within 15 % {t['qty_ok']}/{t['matched']} ({100 * t['qty_ok'] / max(1, t['matched']):.0f} %)")
    if args.json:
        Path(args.json).write_text(json.dumps({'totals': totals, 'folders': reports}, indent=1))


if __name__ == '__main__':
    main()
