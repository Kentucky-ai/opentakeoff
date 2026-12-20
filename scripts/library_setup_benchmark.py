"""Score the Library setup flow (drop -> trades -> tick assemblies -> AI build) against hand-built assemblies.

    OTP_BENCH_MODEL_URL=https://<openai-compatible>/v1 OTP_BENCH_MODEL=<model> \\
        python scripts/library_setup_benchmark.py <folders root>... [--json out.json] [--only name] [--setup-only]

Each company folder (folder/drop, folder/expected.json, as library_assembly_accuracy.py) is dropped and accepted; its
trades are picked (read from the answers' trades, as a company would in setup); each expected assembly is ticked as
the recipe whose plain name and measure fit it best (or named by the company when no recipe fits), and
library_setup.build builds them all, the model answering through the URL given (the benchmark's stand-in for Kentucky
AI; no key is read here: send one only through your own network proxy or OTP_BENCH_API_KEY). Scored like
library_assembly_accuracy.py: found (half the expected parts bound or suggested), parts bound, quantities within 15 %.
"""
from __future__ import annotations

import argparse
import re
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
sys.path.insert(0, str(ROOT / 'scripts'))


def remote_complete(system: str, user: str, *, max_tokens: int = 3000) -> str:
    import urllib.request
    body = json.dumps({'model': os.environ['OTP_BENCH_MODEL'], 'temperature': 0, 'max_tokens': max(max_tokens, 4000),
                       'chat_template_kwargs': {'enable_thinking': False},       # as the app asks (llm thinking_off)
                       'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]}).encode()
    import hashlib
    cache = Path(os.environ['OTP_BENCH_CACHE']) if os.environ.get('OTP_BENCH_CACHE') else None
    key = hashlib.sha256(body).hexdigest()
    if cache and (cache / key).exists():
        return (cache / key).read_text()
    headers = {'Content-Type': 'application/json'}
    if os.environ.get('OTP_BENCH_API_KEY'):
        headers['Authorization'] = 'Api-Key ' + os.environ['OTP_BENCH_API_KEY']
    last = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(os.environ['OTP_BENCH_MODEL_URL'].rstrip('/') + '/chat/completions', data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=240) as r:
                text = json.load(r)['choices'][0]['message'].get('content') or ''
            if cache:
                cache.mkdir(parents=True, exist_ok=True)
                (cache / key).write_text(text)
            return text
        except Exception as e:   # noqa: BLE001 - retried, then the assembly is reported as failed
            last = e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f'model call failed: {last}')


def pick_recipe(want: dict, trades: list[str]):
    """The recipe an estimator would tick for this assembly: same measure, best name fit (its trades first)."""
    import assembly_recipes as R
    import library_match as match
    import library_setup as setup
    measure = {'each': 'count'}.get(want.get('measure'), want.get('measure'))
    best = None
    for r in R.RECIPES:
        if r['measure'] != measure:
            continue
        s = max(match.score(want['name'], setup.label(r))[0], match.score(want['name'], r['name'])[0])
        s += 0.08 if r['trade'] in trades else 0
        if re.search(r['detect'], want['name'], re.I) or re.search(r['detect'], match.normalize(want['name']), re.I):
            s += 0.3                               # the recipe recognizes what the assembly is built around
        if best is None or s > best[0]:
            best = (s, r)
    return best[1] if best and best[0] >= 0.65 else None


GROUPS = ('01-02', '03-04', '05-06', '07', '08', '09', '10-14', '21-23', '26-28', '31-33')
TRADE_GROUP = {'demolition': '01-02', 'general conditions': '01-02', 'concrete': '03-04', 'masonry': '03-04',
               'structural steel': '05-06', 'misc metals': '05-06', 'carpentry': '05-06', 'casework': '05-06',
               'wood base': '05-06', 'roofing': '07', 'waterproofing': '07', 'insulation': '07', 'siding': '07',
               'doors': '08', 'windows': '08', 'glazing': '08', 'drywall': '09', 'paint': '09', 'flooring': '09',
               'tile': '09', 'acoustical ceiling': '09', 'wall covering': '09', 'specialties': '10-14',
               'equipment': '10-14', 'furnishings': '10-14', 'special construction': '10-14', 'conveying': '10-14',
               'fire sprinkler': '21-23', 'plumbing': '21-23', 'mechanical': '21-23', 'electrical': '26-28',
               'low voltage': '26-28', 'fire alarm': '26-28', 'sitework': '31-33', 'landscaping': '31-33'}


def division_group(expected: dict, trades: list[str]) -> str:
    """The CSI division group of a company folder: its answer key's division_group, else its division, else its trades."""
    if expected.get('division_group') in GROUPS:
        return expected['division_group']
    m = re.match(r'\s*(\d\d)', str(expected.get('division') or ''))
    if m and '/' not in str(expected.get('division')) and 'multi' not in str(expected.get('division')):
        n = int(m.group(1))
        return next((g for g in GROUPS if int(g[:2]) <= n <= int(g[-2:])), 'multi')
    groups = [TRADE_GROUP.get(t) for t in trades if TRADE_GROUP.get(t)]
    return groups[0] if len(set(groups)) == 1 else 'multi'


def _qty_of(c: dict, b: dict) -> float:
    per = c.get('qty_per') or 0
    if c.get('basis') == 'wall_sf' and b.get('measure') == 'linear':
        per *= float(((b.get('params') or {}).get('height') or {}).get('value') or 10)
    if c.get('basis') == 'perimeter_lf' and b.get('measure') == 'area':
        per *= 0.2
    return per


def _target(wc: dict, want: dict, c: dict):
    """The hand-built quantity in the unit the Library keeps the item in (a carton of 36 SF kept per SF, a 1000 ft box
    kept per box): through what one unit of each holds, else the scorer's own conversion."""
    import library_qty as Q
    from library_assembly_accuracy import want_in_item_units
    key_unit = str(wc.get('unit') or '')
    got_unit = str(c.get('unit') or '')
    base = want_in_item_units(wc, want, got_unit)
    if key_unit.lower() == got_unit.lower() or not got_unit:
        return base
    q = float(wc.get('quantity_per_unit') or 0)
    if str(want.get('per') or '').upper() == 'SY':
        q /= 9.0
    name = f"{wc['item']} {c.get('item') or ''}"
    for kind in ('sf', 'lf', 'gal', 'lb', 'cy', 'bf', 'ea'):
        a, b2 = Q.item_units(1.0, kind, key_unit, name), Q.item_units(1.0, kind, got_unit, name)
        if a and b2:
            return q * b2 / a
    return base


PACKS = (10, 12, 20, 25, 32, 40, 48, 50, 100, 250, 500, 1000, 2000, 9, 27, 3, 4, 8)


def score_assembly(want: dict, b: dict, by_id: dict, every: dict) -> dict:
    """One expected assembly against what setup.build gave: found, parts bound, quantities, wrong parts, and for every
    miss its cause (the error breakdown)."""
    import library_match as match
    from library_assembly_accuracy import want_in_item_units
    bound = [c for c in b.get('components') or [] if c.get('bound')]
    sugg = list(b.get('suggestions') or [])
    wcs = want.get('components') or []
    n = len(wcs)
    # each expected part to the bound part that is the same item (one bound part serves one expected part)
    pairs, used = [], set()
    for wc in wcs:
        best = max(((match.score(wc['item'], c.get('item') or '')[0], k) for k, c in enumerate(bound) if k not in used),
                   default=(0, None))
        if best[0] >= 0.6:
            used.add(best[1])
            pairs.append((wc, bound[best[1]]))
        else:
            pairs.append((wc, None))
    hits = [(wc, c) for wc, c in pairs if c]
    hit_sugg = sum(1 for wc, c in pairs if not c and any(match.score(wc['item'], s.get('item') or '')[0] >= 0.6 for s in sugg))
    found = (len(hits) + hit_sugg) * 2 >= max(1, n)
    wrong = [c for k, c in enumerate(bound) if k not in used]
    missed_names = [wc['item'] for wc, c in pairs if c is None]
    for c in wrong:
        # a substitution: the company's assembly has this part, with another item (8" spiral for 10"); else an extra part
        c['_sub'] = max((match.score(m, c.get('item') or '')[0] for m in missed_names), default=0) >= 0.35
    misses, qty5, qty15, qty_detail = [], 0, 0, []
    for wc, c in pairs:
        if c is not None:
            got, target = _qty_of(c, b), _target(wc, want, c)
            if not target or not got:
                cause = 'unit conversion'
            else:
                r = got / target
                ok5, ok15 = abs(r - 1) <= 0.05, abs(r - 1) <= 0.15
                qty5 += ok5; qty15 += ok15
                if ok15:
                    cause = '' if ok5 else 'quantity 5-15 %'
                elif any(abs(r * p - 1) <= 0.15 or abs(r / p - 1) <= 0.15 for p in PACKS):
                    cause = 'unit conversion'
                else:
                    cause = 'quantity rate'
            qty_detail.append({'want': f"{wc['item']} {wc.get('quantity_per_unit')} {wc.get('unit')}",
                               'got': f"{c.get('item')} {round(got, 5)} {c.get('unit')}", 'cause': cause,
                               'ratio': round(got / target, 3) if target and got else None, 'stage': c.get('stage') or c.get('source'),
                               'qty_source': c.get('qty_source'), 'confidence': c.get('confidence'), 'reason': c.get('check_reason'), 'rule': c.get('rule')})
            continue
        on_list = max(((match.score(wc['item'], i.get('name') or '')[0], i) for i in by_id.values()), key=lambda t: t[0], default=(0, None))
        if on_list[0] < 0.6:
            anywhere = max((match.score(wc['item'], i.get('name') or '')[0] for i in (every or {}).values()), default=0)
            cause = ('item kept out (labor, sub or no price)' if anywhere >= 0.6 else
                     'item on list under another name' if on_list[0] >= 0.45 else 'item not on list')
        elif any(match.score(wc['item'], s.get('item') or '')[0] >= 0.6 for s in sugg):
            cause = 'suggested, not bound'
        elif wrong:
            cause = 'wrong item picked'
        else:
            cause = 'left out'
        misses.append({'want': wc['item'], 'cause': cause, 'best_on_list': (on_list[1] or {}).get('name'),
                       'score': round(on_list[0], 2)})
    # money: the hand-built assembly's cost per unit (its quantities at the company's own prices) against the built one
    truth_cost = 0.0
    for wc in wcs:
        it = max(((match.score(wc['item'], i.get('name') or '')[0], i) for i in by_id.values()), key=lambda t: t[0], default=(0, None))
        if it[0] >= 0.6 and it[1].get('unit_cost') is not None:
            q = _target(wc, want, {'unit': it[1].get('unit'), 'item': it[1].get('name')})
            truth_cost += (q or 0) * float(it[1]['unit_cost'])
    built_cost = sum(_qty_of(c, b) * float(c.get('unit_cost') or 0) for c in bound)
    # what we price on our own (parts that passed every check) and what the person finishes
    included = [c for c in bound if c.get('included')]
    hit_ids = {id(c) for _, c in hits}
    auto_right = sum(1 for wc, c in pairs if c is not None and c.get('included')
                     and (lambda t, g: bool(t and g and abs(g / t - 1) <= 0.05))(_target(wc, want, c), _qty_of(c, b)))
    auto_wrong_item = sum(1 for c in included if id(c) not in hit_ids)
    to_confirm = sum(1 for c in bound if not c.get('included'))
    to_add = sum(1 for wc, c in pairs if c is None)
    return {'truth_cost': round(truth_cost, 4), 'built_cost': round(built_cost, 4), 'included': len(included),
            'auto_right': auto_right, 'auto_wrong_item': auto_wrong_item, 'to_confirm': to_confirm, 'to_add': to_add,
            'name': want['name'], 'recipe': b.get('recipe'), 'found': found, 'components': n,
            'matched': len(hits) if found else 0, 'qty_ok': qty15 if found else 0, 'qty5': qty5 if found else 0,
            'bound': len(bound), 'wrong': [{'item': c.get('item'), 'stage': c.get('stage') or c.get('source'),
                                            'confidence': c.get('confidence'), 'reason': c.get('check_reason'),
                                            'substituted': c['_sub']} for c in wrong],
            'right_conf': [c.get('confidence') for _, c in hits], 'misses': misses, 'qty': qty_detail,
            'history': bool(want.get('history_file')), 'error': b.get('error')}


PLAIN = {'C': (100, None), 'M': (1000, None), 'MSF': (1000, 'SF'), 'CWT': (100, 'lb'), 'MBF': (1000, 'board feet'),
         'SQ': (100, 'SF'), 'CLF': (100, 'LF'), 'MLF': (1000, 'LF')}


def _said(wc: dict) -> str:
    """How a person says a hand-built quantity: "22 SF of GWB 5/8 TYPE X 4X12", "4.4 of DW SCR 1-1/4"."""
    q, unit = float(wc.get('quantity_per_unit') or 0), str(wc.get('unit') or '').upper()
    if unit in PLAIN:
        f, word = PLAIN[unit]
        q, unit = q * f, word or ''
    return f"{q:.4g} {unit.lower() + ' of ' if unit and unit not in ('EA',) else ''}{wc['item']}"


def chatted(wants_list: list[dict], built: list[dict]) -> list[dict]:
    """A person finishing each assembly in one chat message, in their own words, from their hand-built assembly: the
    quantities they use, the parts to add, the parts they don't use. Measures how well the chat carries it out."""
    import library_match as match
    import library_setup as setup
    out = []
    for want, b in zip(wants_list, built):
        if not b or b.get('error') or b.get('from_history') or b.get('remembered'):
            out.append(b)
            continue
        per = {'area': 'SF', 'linear': 'LF', 'count': 'each', 'volume': 'CY'}.get(b.get('measure'), 'unit')
        bound = [c for c in b.get('components') or [] if c.get('bound')]
        lines, used = [], set()
        for wc in want.get('components') or []:
            best = max(((match.score(wc['item'], c.get('item') or '')[0], k) for k, c in enumerate(bound) if k not in used), default=(0, None))
            if best[0] >= 0.6:
                used.add(best[1])
                if not bound[best[1]].get('included'):
                    lines.append(f"{_said(wc)}: {_said(wc).split(' ')[0]} per {per}" if False else f"we use {_said(wc)} per {per}")
            else:
                lines.append(f"add {_said(wc)} per {per}")
        for k, c in enumerate(bound):
            if k not in used:
                lines.append(f"we don't use {c.get('item')}")
        if not lines:
            out.append(b)
            continue
        try:
            got = setup.chat(b, '; '.join(lines))
            out.append({**got['assembly'], 'params': b.get('params')})
        except Exception:   # noqa: BLE001
            out.append(b)
    return out


GRID = (0.25, 0.33, 0.5, 0.6, 0.67, 0.75, 0.8, 0.9, 1.0, 1.1, 1.2, 1.25, 1.33, 1.5, 1.75, 2.0, 2.5, 3.0, 4.0)


def answered_from_truth(wants_list: list[dict], specs: list[dict], built: list[dict]) -> list[dict]:
    """The ceiling of asking: the setup questions answered as each company would (its hand-built truth). Item
    questions take the option that is the company's own item; rate questions take the value that best reproduces the
    company's quantities (searched per assembly over a grid around the default, with the items the build chose)."""
    import assembly_recipes as R
    import library_assemblies as A
    import library_match as match
    import library_setup as setup
    items = setup._items()
    by_id = {i['id']: i for i in items}
    truth_names = [wc['item'] for w in wants_list for wc in w.get('components') or []]
    choices = []
    for q in setup.questions(specs)['questions']:
        if q['kind'] != 'item':
            continue
        best = max(((max((match.score(t, o['name'] or '')[0] for t in truth_names), default=0), o) for o in q['options']),
                   key=lambda t: t[0], default=(0, None))
        if best[0] >= 0.6:
            choices.append({'wants': q['wants'], 'item_id': best[1]['item_id']})
    if choices:
        setup.answer(None, choices)
        built = setup.build(specs)['assemblies']
    out = []
    for want, b, spec in zip(wants_list, built, specs):
        recipe = setup._spec_recipe(spec)
        if recipe is None or not b or not recipe['params'] or b.get('remembered') or b.get('from_history'):
            out.append(b)
            continue
        chosen = {}
        for c in b.get('components') or []:
            if c.get('bound') and c.get('key') in {x['key'] for x in recipe['components']} and c.get('item_id') in by_id:
                pick = {'item': by_id[c['item_id']], 'source': c.get('source') or 'ai'}
                if str(c.get('qty_source') or '').startswith('ai'):
                    pick.update(qty=(c.get('qty_per') or 0) * (c.get('per_measure') or 1.0), qty_source=c['qty_source'])
                chosen[c['key']] = pick
        extras = [c for c in b.get('components') or [] if c.get('role') == 'extra']
        base = {k: (v.get('value') if isinstance(v, dict) else v) for k, v in (b.get('params') or {}).items()}
        base = {k: base.get(k, recipe['params'][k]['default']) for k in recipe['params']}
        pool = A._pool(recipe, items)

        def make(pv):
            merged = {k: {**R.read_params(recipe, [''])[k], 'value': pv[k], 'read': True} for k in recipe['params']}
            prop = A._proposal(recipe, chosen.get(recipe['primary'], {}).get('item'), pool, items, [], chosen=chosen, params=merged)
            if prop is None:
                return None
            return {**b, 'params': prop['params'], 'components': prop['components'] + extras}

        def value(asm):
            r = score_assembly(want, asm, by_id, {}) if asm else None
            return (r['qty5'], r['qty_ok']) if r else (-1, -1)
        best_pv, best_v = dict(base), value(make(base))
        for _ in range(2):
            for k in recipe['params']:
                if not isinstance(base[k], (int, float)) or not base[k]:
                    continue
                for f in GRID:
                    trial = dict(best_pv, **{k: round(base[k] * f, 4)})
                    v = value(make(trial))
                    if v > best_v:
                        best_pv, best_v = trial, v
        out.append(make(best_pv) or b)
    return out


def run_folder(folder: Path, setup_only: bool = False) -> dict:
    """One company folder, scored; a folder that fails is reported as failed (the run goes on)."""
    try:
        return _run_folder(folder, setup_only)
    except Exception as exc:   # noqa: BLE001 - one broken folder never hangs the pool
        expected = json.loads((folder / 'expected.json').read_text())
        return {'folder': folder.name, 'group': division_group(expected, []), 'seconds_read': 0, 'seconds_build': 0,
                'results': [{'name': w['name'], 'found': False, 'components': len(w.get('components') or []), 'matched': 0,
                             'qty_ok': 0, 'qty5': 0, 'bound': 0, 'wrong': [], 'misses': [], 'qty': [],
                             'error': f'{type(exc).__name__}: {exc}'[:200]} for w in expected.get('assemblies') or []]}


def _run_folder(folder: Path, setup_only: bool = False) -> dict:
    work = tempfile.mkdtemp(prefix='otp-setup-')
    os.environ['SPLINE_WORKSPACE'] = work
    import config
    config.WORKSPACE_DIR = Path(work)
    import costbook
    import library_build_ai as ai
    import library_drop as d
    import library_match as match
    import library_setup as setup
    import settings
    from library_assembly_accuracy import declared_trades, want_in_item_units
    ai.COMPLETE = remote_complete
    expected = json.loads((folder / 'expected.json').read_text())
    t0 = time.monotonic()
    trades = declared_trades(expected)
    settings.update_settings(trades_in_scope=trades)
    files = []
    for i, p in enumerate(sorted(q for q in (folder / 'drop').rglob('*') if q.is_file())):
        try:
            files.append({'index': i, 'name': p.name, '_read': d.read_file(p.read_bytes(), p.name)})
        except Exception:   # noqa: BLE001
            continue
    drop = {'id': '0' * 32, 'files': files, 'rows': [], 'status': 'ready'}
    d.finish(drop)
    t_read = time.monotonic() - t0
    items = [d._item_row(r) for r in drop['rows'] if r.get('state') != 'skip' and r.get('name')]
    if items:
        staged = costbook.stage_rows('items', items, filename='bench', by='bench')
        costbook.commit(staged['preview_id'], by='bench')
    specs = []
    for want in expected.get('assemblies') or []:
        r = pick_recipe(want, trades)
        if r:
            # the settings an estimator types on the checklist ("10 FT", "ONE SIDE", "16 OC"), read from its name
            import assembly_recipes as R
            read = {k: v['value'] for k, v in R.read_params(r, [want['name']]).items() if v.get('read')}
            specs.append({'recipe': r['id'], 'name': want['name'], **({'params': read} if read else {})})
        else:
            specs.append({'name': want['name'], 'measure': {'each': 'count'}.get(want['measure'], want['measure'])})
    if setup_only:
        return {'folder': folder.name, 'specs': specs}
    t1 = time.monotonic()
    built = setup.build(specs)['assemblies']
    t_build = time.monotonic() - t1
    wants_list = expected.get('assemblies') or []
    if os.environ.get('BENCH_ANSWERS') == 'truth':
        built = answered_from_truth(wants_list, specs, built)
    if os.environ.get('BENCH_CHAT'):
        built = chatted(wants_list, built)
    if os.environ.get('BENCH_REMEMBER_HALF'):
        # the person checks the first half of the assemblies (their own truth) and saves them; the other half is then
        # built again and scored alone: what confirming once gives the rest of the setup
        half = len(wants_list) // 2
        all_items = setup._items()
        checked = list(zip(wants_list, built, specs))[:half] if os.environ['BENCH_REMEMBER_HALF'] != 'baseline' else []
        for want, b, spec in checked:
            comps = []
            bound = [c for c in (b or {}).get('components') or [] if c.get('bound')]
            for wc in want.get('components') or []:
                it = max(((match.score(wc['item'], i.get('name') or '')[0], i) for i in all_items), key=lambda t: t[0], default=(0, None))
                if it[0] < 0.6:
                    continue
                twin = max(((match.score(wc['item'], c.get('item') or '')[0], c) for c in bound), key=lambda t: t[0], default=(0, None))
                twin = twin[1] if twin[0] >= 0.45 else {}
                q = _target(wc, want, {'unit': it[1].get('unit'), 'item': it[1].get('name')})
                if q:
                    comps.append({'key': twin.get('key') or '', 'wants': twin.get('wants') or '', 'item_id': it[1]['id'], 'qty_per': q})
            if comps:
                setup.save_assemblies([{**{k: v for k, v in spec.items() if k in ('recipe', 'params', 'name', 'measure')}, 'components': comps}])
        rest = list(range(half, len(wants_list)))
        again = setup.build([specs[i] for i in rest])['assemblies'] if rest else []
        wants_list = [wants_list[i] for i in rest]
        built = again
    by_id = {i['id']: i for i in setup._items()}
    every = costbook.load()['items']
    out = []
    for want, b in zip(wants_list, built):
        out.append(score_assembly(want, b or {}, by_id, every))
    return {'folder': folder.name, 'group': division_group(expected, trades), 'results': out,
            'seconds_read': round(t_read, 1), 'seconds_build': round(t_build, 1)}


def summarize(reports: list[dict]) -> dict:
    """Totals overall and per division group: found, parts bound (recall), wrong parts (of bound), quantities within 5 and
    15 %, the miss causes, wrong parts by stage, and how the checker graded right and wrong parts."""
    from collections import Counter
    def blank():
        return {'n': 0, 'found': 0, 'comps': 0, 'hit': 0, 'bound': 0, 'wrong': 0, 'q5': 0, 'q15': 0, 'errors': 0,
                'causes': Counter(), 'wrong_by_stage': Counter(), 'subs': 0, 'subs_high': 0, 'extra_high': 0, 'wrong_high': 0, 'wrong_check': 0, 'right_check': 0,
                'right_high': 0}
    groups = {'ALL': blank()}
    for rep in reports:
        for key in ('ALL', rep.get('group') or 'multi'):
            t = groups.setdefault(key, blank())
            for r in rep['results']:
                t['n'] += 1; t['found'] += r['found']; t['comps'] += r['components']; t['hit'] += r['matched']
                t['bound'] += r.get('bound', 0); t['wrong'] += len(r.get('wrong') or []); t['q5'] += r.get('qty5', 0)
                t['q15'] += r['qty_ok']; t['errors'] += bool(r.get('error'))
                for m in r.get('misses') or []:
                    t['causes'][m['cause']] += 1
                for q in r.get('qty') or []:
                    if q['cause']:
                        t['causes'][q['cause']] += 1
                for w in r.get('wrong') or []:
                    t['wrong_by_stage'][w.get('stage') or '?'] += 1
                    t['wrong_high' if w.get('confidence') == 'high' else 'wrong_check'] += 1
                    t['subs'] += bool(w.get('substituted'))
                    t['subs_high'] += bool(w.get('substituted')) and w.get('confidence') == 'high'
                    t['extra_high'] += (not w.get('substituted')) and w.get('confidence') == 'high'
                for k in ('included', 'auto_right', 'auto_wrong_item', 'to_confirm', 'to_add'):
                    t[k] = t.get(k, 0) + r.get(k, 0)
                if r.get('truth_cost'):
                    t['cost_n'] = t.get('cost_n', 0) + 1
                    err = abs(r.get('built_cost', 0) - r['truth_cost']) / r['truth_cost']
                    t['cost5'] = t.get('cost5', 0) + (err <= 0.05)
                    t['cost10'] = t.get('cost10', 0) + (err <= 0.10)
                    t['cost20'] = t.get('cost20', 0) + (err <= 0.20)
                for c in r.get('right_conf') or []:
                    t['right_high' if c == 'high' else 'right_check'] += 1
    return groups


def line(key: str, t: dict) -> str:
    pct = lambda a, b: f"{100 * a / max(1, b):.0f}%"
    return (f"{key:<6} found {t['found']}/{t['n']} ({pct(t['found'], t['n'])})  bound {t['hit']}/{t['comps']} "
            f"({pct(t['hit'], t['comps'])})  substituted {t['subs']}/{t['bound']} ({100 * t['subs'] / max(1, t['bound']):.1f}%, high {t['subs_high']})  "
            f"extras {t['wrong'] - t['subs']} (high {t['extra_high']})  "
            f"qty5 {t['q5']}/{t['hit']} ({pct(t['q5'], t['hit'])})  qty15 {pct(t['q15'], t['hit'])}  "
            f"right high {t['right_high']} / check {t['right_check']}  errors {t['errors']}  "
            f"cost/unit within 5% {pct(t.get('cost5', 0), t.get('cost_n', 0))} 10% {pct(t.get('cost10', 0), t.get('cost_n', 0))} "
            f"20% {pct(t.get('cost20', 0), t.get('cost_n', 0))}\n       WE PRICE {t.get('included', 0)} parts: right item and qty within 5% "
            f"{pct(t.get('auto_right', 0), t.get('included', 0))}, wrong or extra item {pct(t.get('auto_wrong_item', 0), t.get('included', 0))}; "
            f"THEY FINISH per assembly: confirm {t.get('to_confirm', 0) / max(1, t['n']):.1f}, add {t.get('to_add', 0) / max(1, t['n']):.1f} "
            f"(of {t['comps'] / max(1, t['n']):.1f} parts)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('roots', nargs='+')
    ap.add_argument('--json')
    ap.add_argument('--only', default='')
    ap.add_argument('--setup-only', action='store_true')
    args = ap.parse_args()
    import multiprocessing as mp
    folders = [p for root in args.roots for p in sorted(Path(root).iterdir())
               if (p / 'expected.json').exists() and args.only in p.name]
    with mp.get_context('spawn').Pool(min(6, len(folders) or 1)) as pool:
        reports = pool.starmap(run_folder, [(f, args.setup_only) for f in folders])
    if args.setup_only:
        print(json.dumps(reports, indent=1)[:4000])
        return
    for rep in reports:
        res = rep['results']
        print(f"{rep['folder']:<28} {rep.get('group', ''):<6} found {sum(r['found'] for r in res)}/{len(res)}  "
              f"parts {sum(r['matched'] for r in res)}/{sum(r['components'] for r in res)}  "
              f"wrong {sum(len(r.get('wrong') or []) for r in res)}  build {rep['seconds_build']}s")
    groups = summarize(reports)
    print()
    for key in ['ALL'] + [g for g in GROUPS + ('multi',) if g in groups]:
        print(line(key, groups[key]))
    t = groups['ALL']
    print('\nmiss causes:', ', '.join(f'{k} {v}' for k, v in t['causes'].most_common()))
    print('wrong parts by stage:', dict(t['wrong_by_stage']))
    if args.json:
        Path(args.json).write_text(json.dumps({'groups': {k: {**v, 'causes': dict(v['causes']),
                                                             'wrong_by_stage': dict(v['wrong_by_stage'])}
                                                         for k, v in groups.items()}, 'folders': reports}, indent=1))


if __name__ == '__main__':
    main()
