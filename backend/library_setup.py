"""Company setup for the Library, in a few minutes: the trades it works in, the assemblies it prices, how it estimates,
and the company's own item for each part of those assemblies (confirmed once, remembered).

    GET  /api/library/setup             what is picked, what can be picked (recipes of the picked trades), the defaults
    PUT  /api/library/setup             {trades?, assemblies?, custom?, defaults?}
    POST /api/library/setup/build       the picked assemblies built from the company's own items (AI picks the items,
                                        the recipe's rules give the quantities); free on the Kentucky AI account (sign-in only)
    POST /api/library/setup/parts       {choices: [{recipe, part, item_id|null}]}: confirmed (remembered) or forgotten
    POST /api/library/setup/save        {assemblies: [{recipe, params?, extras?}]}: saved as assemblies and conditions

The trades live in Settings (trades_in_scope, read by the drop box's sorting); everything else in library/setup.json.
Remembered parts are used by every later build (library_assemblies.propose), so later drops build themselves.
Plain importing and sorting never call a model; only /build does, one call per assembly, in parallel.
"""
from __future__ import annotations

import concurrent.futures
import os
import re
import time
from collections import Counter

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

import assembly_recipes as R
import company_library as lib
import costbook
import library_match as match
import library_sort as sort

router = APIRouter()
MAX_PARALLEL = 16
MAX_BUILD = 40           # assemblies in one build call


# ── storage ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _path():
    return lib.root() / 'setup.json'


def load() -> dict:
    data = lib._read_json(_path(), {}) if _path().exists() else {}
    data = data if isinstance(data, dict) else {}
    data.setdefault('assemblies', [])        # recipe ids the company prices
    data.setdefault('custom', [])            # [{id, name, measure}] assemblies named by the company (no recipe)
    data.setdefault('defaults', {})          # {param key: value}: how the company estimates (height, spacing, waste...)
    data.setdefault('parts', {})             # {"recipe|part": {item_id, name, at}}: the item confirmed for that part
    data.setdefault('prefer', {})            # {"what a part asks for": {item_id, name, at}}: the same choice in every assembly
    data.setdefault('confirmed', {})         # {assembly key: {name, measure, recipe, components}}: saved as checked
    return data


def save(data: dict) -> None:
    lib.root().mkdir(parents=True, exist_ok=True)
    lib._write_json(_path(), data)


def remembered(recipe_id: str) -> dict:
    """{part key: item id} the company confirmed for this recipe."""
    out = {}
    for key, v in (load().get('parts') or {}).items():
        rid, _, part = key.partition('|')
        if rid == recipe_id and isinstance(v, dict) and v.get('item_id'):
            out[part] = v['item_id']
    return out


def assembly_key(spec: dict) -> str:
    """One ticked assembly's memory key: its recipe and settings, or the name the company gave it."""
    if spec.get('recipe'):
        params = spec.get('params') or {}
        return spec['recipe'] + ('|' + ','.join(f'{k}={params[k]}' for k in sorted(params)) if params else '')
    return 'custom:' + re.sub(r'\s+', ' ', str(spec.get('name') or '').strip().lower())


def _prefer_key(wants: str) -> str:
    return match.normalize(wants or '').strip()


def preferred(wants_phrases: list[str], by_id: dict) -> dict | None:
    """The item the company confirmed for this kind of part in any assembly ("toggle bolt", not "tapcon")."""
    prefs = load().get('prefer') or {}
    for w in wants_phrases:
        got = prefs.get(_prefer_key(w))
        if got and got.get('item_id') in by_id:
            return by_id[got['item_id']]
    return None


def _from_confirmed(spec: dict, recipe, measure: str, saved: dict, by_id: dict) -> dict | None:
    """The assembly as the company saved it after checking it: its own items and quantities, every part high."""
    basis = {'area': 'area_sf', 'linear': 'perimeter_lf', 'count': 'count', 'volume': 'volume_cy'}[measure]
    comps = []
    for n, c in enumerate(saved.get('components') or []):
        it = by_id.get(c.get('item_id'))
        if it is None or not c.get('qty_per'):
            continue
        q = float(c['qty_per'])
        comps.append({'key': c.get('key') or f'c{n + 1}', 'wants': c.get('wants') or '', 'role': c.get('role') or 'part',
                      'item_id': it['id'], 'item': it.get('name'), 'unit': it.get('unit'), 'unit_cost': it.get('unit_cost'),
                      'qty_per': q, 'cost_per': round(q * (it.get('unit_cost') or 0), 4), 'rule': 'as you saved it',
                      'bound': True, 'source': 'remembered', 'stage': 'remembered', 'qty_source': 'remembered',
                      'basis': basis, 'waste': 0.0, 'per_measure': 1.0})
    if not comps:
        return None
    asm = {'spec': spec, 'recipe': recipe['id'] if recipe else None, 'name': saved.get('name') or '', 'measure': measure,
           'unit': {'area': 'sf', 'linear': 'lf', 'count': 'ea', 'volume': 'cy'}[measure], 'params': saved.get('params') or {},
           'components': comps, 'suggestions': [], 'missing': [], 'cost_per_unit': round(sum(c['cost_per'] for c in comps), 4),
           'remembered': True}
    return _graded(asm, by_id, {recipe['trade']} if recipe else set())


def remember_assembly(spec: dict, name: str, measure: str, components: list[dict], *, by: str = '') -> int:
    """Keep an assembly as the person saved it (items and quantities), and each part's item as the company's choice
    for that kind of part everywhere. Returns the parts remembered."""
    data = load()
    book = costbook.load()['items']
    keep = []
    for c in components or []:
        item = book.get(c.get('item_id'))
        try:
            q = float(c.get('qty_per'))
        except (TypeError, ValueError):
            q = 0
        if item is None or q <= 0:
            continue
        keep.append({'key': c.get('key') or '', 'wants': c.get('wants') or '', 'role': c.get('role') or 'part',
                     'item_id': item['id'], 'qty_per': q})
        if spec.get('recipe') and c.get('key') and not str(c['key']).startswith('extra'):
            data['parts'][f"{spec['recipe']}|{c['key']}"] = {'item_id': item['id'], 'name': item.get('name'), 'by': by, 'at': lib._now()}
        if c.get('wants'):
            data['prefer'][_prefer_key(c['wants'])] = {'item_id': item['id'], 'name': item.get('name'), 'by': by, 'at': lib._now()}
    if keep:
        data['confirmed'][assembly_key(spec)] = {'name': name, 'measure': measure, 'recipe': spec.get('recipe'),
                                                 'params': spec.get('params') or {}, 'components': keep, 'by': by, 'at': lib._now()}
    save(data)
    return len(keep)


# ── the checklist ─────────────────────────────────────────────────────────────────────────────────────────────────
def label(recipe: dict, defaults: dict | None = None) -> str:
    """A recipe's plain name for a checklist: "Partition", "Acoustical ceiling", "Metal stud @ 16" o.c., 1 layer gypsum
    board both sides". A number in the name is its setting (the company's own, else the recipe's default); a part in it
    is the part's plain name. Never a bare '@ " o.c.' where a value was left out."""
    name = str(recipe.get('name') or '')
    head = name.split(':', 1)[0] if ':' in name else name
    vals = {k: (defaults or {}).get(k, v.get('default')) for k, v in (recipe.get('params') or {}).items()}
    if vals.get('sides') is not None:
        vals.setdefault('sides_word', 'both sides' if float(vals['sides']) >= 2 else 'one side')
    parts = {c.get('key'): (c.get('find') or [''])[0] for c in recipe.get('components') or []}

    def fill(m):
        v = vals.get(m.group(1))
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return f'{v:g}'
        return str(v) if v not in (None, '') else parts.get(m.group(1), '')
    head = re.sub(r'\{(\w+)\}', fill, head)
    head = re.sub(r'(?<![\d\w])["\']|#(?!\d)|\s[@x](?=\s*(?:[,"\']|$))', '', head)   # a mark whose number is not there
    head = re.sub(r'\s+', ' ', re.sub(r'[,@]+\s*$', '', head)).strip(' ,:@')
    return (head[:1].upper() + head[1:]) if head else recipe['id']


def _params(recipe: dict, defaults: dict) -> list[dict]:
    out = []
    for k, v in (recipe.get('params') or {}).items():
        value = defaults.get(k, v.get('default'))
        out.append({'key': k, 'label': v.get('label') or k, 'unit': v.get('unit') or '', 'value': value,
                    'default': v.get('default')})
    return out


def checklist(trades: list[str], picked: list[str], defaults: dict) -> list[dict]:
    """The recipes of the picked trades (all trades when none is picked), the picked ones first."""
    want = set(trades)
    rows = []
    for r in R.RECIPES:
        if want and r['trade'] not in want:
            continue
        rows.append({'id': r['id'], 'name': label(r, defaults), 'trade': r['trade'], 'trade_label': sort.trade_label(r['trade']),
                     'measure': r['measure'], 'per': {'area': 'SF', 'linear': 'LF', 'count': 'EA', 'volume': 'CY'}[r['measure']],
                     'parts': [c['find'][0] for c in r['components']][:12], 'picked': r['id'] in picked,
                     'params': _params(r, defaults)})
    rows.sort(key=lambda x: (not x['picked'], x['trade'], x['name']))
    return rows


def _trades() -> list[str]:
    """The company's trades: the ones it picked, and the ones its own price book holds (a trade with at least 3 items
    and a tenth of the book), so a drywall company dropping its prices sees drywall's assemblies first, not every trade's,
    and one that picked Electrical and then dropped a drywall price list sees drywall's beside electrical's."""
    try:
        picked = list(costbook.company_trade_ids())
    except Exception:   # noqa: BLE001 - no setup yet
        picked = []
    return picked + [t for t in _book_trades() if t not in picked]


def _book_trades() -> list[str]:
    try:
        import trade_catalog
        items = _items()
        counts = Counter(i.get('_trade') for i in items if i.get('_trade'))
        out = []
        for name, n in counts.most_common():
            known = trade_catalog.find(name)
            if n >= 3 and n >= 0.1 * len(items) and known is not None and known.id != trade_catalog.GENERAL.id and known.id not in out:
                out.append(known.id)
        return out
    except Exception:   # noqa: BLE001 - an empty or unreadable book: no trades yet
        return []


def view() -> dict:
    import trade_catalog
    import kentucky_ai
    data = load()
    trades = _trades()
    try:
        signed_in = bool(kentucky_ai.signed_in_now())
    except Exception:   # noqa: BLE001
        signed_in = False
    return {'trades': trades,
            'trade_choices': [{'id': t.id, 'label': t.label} for t in trade_catalog.TRADES if not t.legacy],
            'assemblies': checklist(trades, data['assemblies'], data['defaults']),
            'picked': data['assemblies'], 'custom': data['custom'], 'defaults': data['defaults'],
            'from_estimates': _estimate_assemblies(),
            'remembered': len(data['parts']),
            'ai': {'signed_in': signed_in, 'feature': 'library_setup', 'free': True,
                   'note': 'Free on your Kentucky AI account: no card, nothing to switch on.'}}


def _estimate_assemblies() -> list[dict]:
    """The assemblies the company's own old estimates hold ([{name, measure, per, parts, file}]): offered first and
    ticked, since they are built from its own parts and quantities."""
    try:
        import library_history as H
        found = H.assemblies(_items())
    except Exception:   # noqa: BLE001 - no estimates yet
        return []
    per = {'area': 'SF', 'linear': 'LF', 'count': 'EA', 'volume': 'CY'}
    out, seen = [], set()
    for h in found:
        key = str(h.get('name') or '').strip().lower()
        if not key or key in seen or not h.get('parts'):
            continue
        seen.add(key)
        out.append({'name': str(h['name'])[:120], 'measure': h.get('measure') or 'count', 'per': per.get(h.get('measure'), 'EA'),
                    'parts': [str((pt.get('item') or {}).get('name') or '') for pt in h['parts']][:8], 'file': h.get('file') or ''})
    return out[:MAX_BUILD]


# ── building the picked assemblies ────────────────────────────────────────────────────────────────────────────────
def _items() -> list[dict]:
    import library_assemblies as A
    book = costbook.load()
    items = [dict(r, _name=match.Name(r.get('name'))) for r in book['items'].values() if not r.get('sample')]
    for it in items:
        it['_trade'] = A._trade_of(it, book)
    return [i for i in items if (i.get('category') or 'material') not in ('labor', 'subcontract') and i.get('unit_cost') is not None]


def _candidates(recipe: dict | None, name: str, items: list[dict]) -> list[dict]:
    """The company's items most likely to be parts of this assembly, at most MAX_ITEMS (the whole list when smaller)."""
    import library_build_ai as ai
    if len(items) <= ai.MAX_ITEMS:
        return items
    phrases = [f for c in (recipe or {}).get('components', []) for f in c['find'][:3]] + [name]

    def rank(it):
        best = max((match.score(p, it['_name'])[0] for p in phrases), default=0)
        return best + (0.2 if recipe and it.get('_trade') == recipe['trade'] else 0)
    return sorted(items, key=rank, reverse=True)[:ai.MAX_ITEMS]


def _shown(c: dict) -> dict:
    keys = ('key', 'wants', 'role', 'item_id', 'item', 'unit', 'unit_cost', 'qty_per', 'cost_per', 'rule', 'bound', 'source',
            'qty_source', 'basis', 'waste', 'stage', 'confidence', 'check_reason', 'expected', 'per_measure')
    return {k: c.get(k) for k in keys if k in c}


STAGE = {'history': 'history', 'remembered': 'remembered', 'rule_lock': 'rule', 'rules': 'rule', 'ai': 'ai'}
SHORTLIST = 6          # items offered for one open part
REVIEW = os.getenv('OTP_LIBRARY_REVIEW', '0') == '1'      # the second look, one more call per assembly: measured +1 % parts on 92 companies (2026-12-10), off
LIST_CAP = 160         # items on the list one build call sees


def _words_hit(phrase: str, item: dict, trade: str) -> bool:
    words = match.normalize(phrase).split()
    norm = set(item['_name'].norm.split())
    if not words or not all(w in norm for w in words):
        return False
    return len(words) > 1 or (item.get('_trade') or '') in ('', trade)


def rule_locks(recipe: dict, pool: list[dict], pv: dict, skip=(), used=()) -> tuple[dict, dict]:
    """Stage A: {part: item} for the parts exactly one of the company's items answers word for word, in a unit the
    part's rule converts, of the recipe's trade (or none), not on the part's avoid list; and {part: [items]} the
    shortlist of every other part (the word-for-word ties first, then the closest names), for the AI to choose from.
    A lock is never a guess: two that fit are a shortlist."""
    locks, short, taken = {}, {}, set(used)
    comps = sorted(recipe['components'], key=lambda c: c['key'] != recipe['primary'])
    for comp in comps:
        if comp['key'] in skip:
            continue
        exact = []
        for it in pool:
            if it['id'] in taken or it.get('category') in ('labor', 'subcontract'):
                continue
            if not any(_words_hit(ph, it, recipe['trade']) for ph in comp['find']):
                continue
            if comp.get('avoid') and (re.search(comp['avoid'], it.get('name') or '', re.I) or re.search(comp['avoid'], it['_name'].norm, re.I)):
                continue
            try:
                ok = comp['cover'](pv, it.get('unit'), it.get('name'))
            except Exception:   # noqa: BLE001 - a rule that cannot read this item: not a lock
                ok = None
            if ok:
                exact.append(it)
        if len(exact) == 1 and not comp.get('optional') and not comp.get('like_primary') and not comp.get('match_size'):
            locks[comp['key']] = exact[0]
            taken.add(exact[0]['id'])
            continue
        near = sorted(((max(match.score(ph, it['_name'])[0] for ph in comp['find'][:4]), it) for it in pool
                       if it['id'] not in taken and it not in exact), key=lambda t: -t[0])
        short[comp['key']] = exact + [it for sc, it in near[:SHORTLIST] if sc >= 0.45][:max(0, SHORTLIST - len(exact))]
    return locks, short


def _ai_list(recipe, name, items, short, pool, locked_ids):
    """The numbered list one build call sees: every shortlisted item, then the recipe's trade, then the closest names."""
    seen, out = set(locked_ids), []
    def add(it):
        if it['id'] not in seen and len(out) < LIST_CAP:
            seen.add(it['id'])
            out.append(it)
    for lst in short.values():
        for it in lst:
            add(it)
    for it in pool:
        add(it)
    for it in _candidates(recipe, name, items):
        add(it)
    return out


def _from_history(spec: dict, recipe: dict | None, name: str, measure: str, hist: dict, by_id: dict) -> dict:
    """Stage A, first: the company's own assembly from an old estimate, taken as it is (its items, its quantities)."""
    basis = {'area': 'area_sf', 'linear': 'perimeter_lf', 'count': 'count', 'volume': 'volume_cy'}[measure]
    comps = []
    for n, p in enumerate(hist['parts']):
        it = p['item']
        q = round(p['qty_per'], 6)
        comps.append({'key': f'h{n + 1}', 'wants': p['line'], 'role': 'part', 'item_id': it['id'], 'item': it.get('name'),
                      'unit': it.get('unit'), 'unit_cost': it.get('unit_cost'), 'qty_per': q,
                      'cost_per': round(q * (it.get('unit_cost') or 0), 4),
                      'rule': f"your estimate {hist['file']}: {p['line']} over {hist['qty']:g} {hist['unit'].upper()}",
                      'bound': True, 'source': 'history', 'stage': 'history', 'qty_source': 'history', 'basis': basis,
                      'waste': 0.0, 'per_measure': 1.0})
    asm = {'spec': spec, 'recipe': recipe['id'] if recipe else None, 'name': hist['name'] or name, 'measure': measure,
           'unit': {'area': 'sf', 'linear': 'lf', 'count': 'ea', 'volume': 'cy'}[measure], 'params': {}, 'components': comps,
           'suggestions': [], 'missing': [], 'cost_per_unit': round(sum(c['cost_per'] for c in comps), 4),
           'from_history': {'file': hist['file'], 'name': hist['name'], 'qty': hist['qty'], 'unit': hist['unit']}}
    return _graded(asm, by_id, {recipe['trade']} if recipe else set())


def build_one(spec: dict, items: list[dict], defaults: dict) -> dict:
    """One assembly, in three stages: A (no model) the company's remembered parts and the parts one item answers word
    for word are locked, with the recipe's rule quantities; B the AI chooses the open parts from short lists and adds
    the other parts a crew buys, saying amounts in plain terms that code turns into the item's unit; C (no model) the
    checker grades every part "high" or "check" with one plain reason."""
    import library_assemblies as A
    import library_build_ai as ai
    import library_checks as C
    recipe = next((r for r in R.RECIPES if r['id'] == spec.get('recipe')), None) if spec.get('recipe') else None
    name = spec.get('name') or (label(recipe) if recipe else '')
    measure = recipe['measure'] if recipe else spec.get('measure') or 'count'
    if recipe is None and not name:
        return {'spec': spec, 'error': 'Pick a recipe or name the assembly.'}
    by_id = {i['id']: i for i in items}
    saved = (load().get('confirmed') or {}).get(assembly_key(spec))
    if saved:
        got = _from_confirmed(spec, recipe, measure, saved, by_id)
        if got:
            return got
    if spec.get('_history'):
        return _from_history(spec, recipe, name, measure, spec['_history'], by_id)
    if recipe is None:
        return _build_custom(spec, name, measure, items, by_id)
    params = {k: (defaults.get(k) if k in defaults else v.get('default')) for k, v in recipe.get('params', {}).items()}
    params.update(spec.get('params') or {})
    notes = ', '.join(f'{(recipe["params"][k].get("label") or k)} {v:g} {recipe["params"][k].get("unit") or ""}'.strip()
                      for k, v in params.items() if k in recipe['params'] and isinstance(v, (int, float)))
    # Stage A: remembered, then word-for-word locks
    mem = {k: v for k, v in remembered(recipe['id']).items() if v in by_id}
    chosen = {k: {'item': by_id[v], 'source': 'remembered'} for k, v in mem.items()}
    for comp in recipe['components']:
        # the company's choice for this kind of part in another assembly ("toggle bolt", not "tapcon")
        if comp['key'] not in chosen:
            it = preferred(comp['find'][:1], by_id)
            if it is not None and it['id'] not in {c['item']['id'] for c in chosen.values()}:
                chosen[comp['key']] = {'item': it, 'source': 'remembered'}
    pool = A._pool(recipe, items)
    pv = {k: v.get('value') for k, v in R.read_params(recipe, ['']).items()}
    pv.update(params)
    locks, short = rule_locks(recipe, pool, pv, skip=set(chosen), used={c['item']['id'] for c in chosen.values()})
    for k, it in locks.items():
        chosen[k] = {'item': it, 'source': 'rule_lock'}
    # Stage B: the AI on the open parts, from short lists
    open_parts = [c for c in recipe['components'] if c['key'] not in chosen]
    listed = _ai_list(recipe, name, items, short, pool, {c['item']['id'] for c in chosen.values()})
    pos = {it['id']: n for n, it in enumerate(listed)}
    parts = [{'key': c['key'], 'wants': ', '.join(c['find'][:3]), 'rule': c.get('rule', ''),
              'candidates': [pos[it['id']] for it in short.get(c['key'], []) if it['id'] in pos]} for c in open_parts]
    locked_txt = [f"{k}: {v['item'].get('name')}" for k, v in chosen.items()]
    picked = ai.pick_parts(name, measure, parts, listed, notes, locked_txt)
    for k, v in picked['parts'].items():
        chosen.setdefault(k, {'item': v['item'], 'qty': v['qty'], 'qty_source': v['qty_source'], 'why': v['why'], 'source': 'ai'})
    primary = chosen.get(recipe['primary'], {}).get('item')
    texts = [f'{k} {v}' for k, v in (spec.get('params') or {}).items()]
    merged = None
    if params:
        merged = {k: {**R.read_params(recipe, [''])[k], 'value': params[k], 'read': k in (spec.get('params') or {}) or k in defaults}
                  for k in recipe['params']}
    prop = A._proposal(recipe, primary, pool, items, texts, chosen=chosen, params=merged)
    extras = [e for e in picked['extra'] if e['qty']]
    if prop is None:
        return {'spec': spec, 'recipe': recipe['id'], 'name': name, 'measure': measure, 'components': [],
                'suggestions': [_extra(e) for e in extras], 'missing': [c['find'][0] for c in recipe['components']],
                'cost_per_unit': None, 'needs_check': 0, 'checks_failed': 0}
    comps = [_shown(c) for c in prop['components']]
    bound_ids = {c.get('item_id') for c in comps}
    basis = {'area': 'area_sf', 'linear': 'perimeter_lf', 'count': 'count', 'volume': 'volume_cy'}[measure]
    for n, e in enumerate(x for x in extras if x['item']['id'] not in bound_ids):
        # another part the AI says a crew buys for this: in the assembly, checked below
        comps.append({**_extra(e), 'key': f'extra{n + 1}', 'wants': '', 'role': 'extra', 'bound': True, 'source': 'ai',
                      'basis': basis, 'waste': 0.0, 'per_measure': 1.0})
    finds = {c['key']: c['find'][:4] for c in recipe['components']}
    optional = {c['key'] for c in recipe['components'] if c.get('optional')}
    if REVIEW:
        # the second look: parts a crew buys that are still missing; AI parts that do not belong move to suggestions
        rev = ai.review_parts(name, measure, [c for c in comps if c.get('bound')], listed)
        drop = {k for k, why in rev['remove'].items()}
        keep = []
        for c in comps:
            if c.get('bound') and c.get('item_id') in drop and c.get('source') == 'ai':
                continue
            keep.append(c)
        comps = keep
        start = sum(1 for c in comps if str(c.get('key', '')).startswith('extra'))
        for n, e in enumerate(x for x in rev['add'] if x['qty']):
            comps.append({**_extra(e), 'key': f'extra{start + n + 1}', 'wants': '', 'role': 'extra', 'bound': True, 'source': 'ai',
                          'basis': basis, 'waste': 0.0, 'per_measure': 1.0})
    for c in comps:
        c['stage'] = STAGE.get(c.get('source') or '', 'ai') if c.get('bound') else None
        if c.get('key') in optional and c.get('bound') and c.get('stage') != 'remembered':
            c['optional'] = True
        if c.get('stage') == 'ai' and c.get('key') in finds:
            c['lexical'] = max(match.score(f, c.get('item') or '')[0] for f in finds[c['key']]) >= 0.45
    _history_rates(comps, spec.get('_rates') or {}, measure, name)
    asm = {'spec': spec, 'recipe': recipe['id'], 'name': prop['built_name'], 'measure': measure, 'unit': prop['unit'],
           'params': prop['params'], 'components': comps, 'suggestions': [], 'missing': prop['missing'],
           'cost_per_unit': round(sum(c.get('cost_per') or 0 for c in comps if c.get('bound')), 4)
           if prop['cost_per_unit'] is not None else None}
    asm = _graded(asm, by_id, {recipe['trade']})
    # the parts still to choose: the company's own items that could fill each, for the person to pick from
    wants = {c['find'][0]: c['key'] for c in recipe['components']}
    asm['missing_parts'] = [{'key': wants.get(m, ''), 'wants': m,
                             'options': [{'item_id': it['id'], 'name': it.get('name'), 'unit': it.get('unit'),
                                          'unit_cost': it.get('unit_cost')} for it in short.get(wants.get(m, ''), [])[:6]]}
                            for m in asm.get('missing') or []]
    for c in comps:
        c.pop('lexical', None)
        c.pop('optional', None)
    return asm


def _history_rates(comps: list[dict], rates: dict, measure: str, name: str) -> None:
    """The company's own rate for an item, from an old estimate's assembly of the same measure (the closest by name):
    it replaces the recipe rule's or the AI's quantity."""
    for c in comps:
        got = [r for r in rates.get(c.get('item_id')) or [] if r['measure'] == measure]
        if not c.get('bound') or not got or c.get('stage') in ('history', 'remembered'):
            continue
        best = max(got, key=lambda r: match.score(name, r['name'])[0])
        f = c.get('per_measure') or 1.0
        # the company's own figure beats a recipe's rule or the AI's estimate
        q = best['qty_per'] / f
        c.update(qty_per=round(q, 6), cost_per=round(q * (c.get('unit_cost') or 0), 4), qty_source='history_rate',
                 rule=f"your rate in {best['file']} ({best['name'][:60]})")


def _extra(e: dict) -> dict:
    it = e['item']
    return {'item_id': it['id'], 'item': it.get('name'), 'unit': it.get('unit'), 'unit_cost': it.get('unit_cost'),
            'qty_per': round(e['qty'], 6) if e.get('qty') else None,
            'cost_per': round((e.get('qty') or 0) * (it.get('unit_cost') or 0), 4), 'rule': e.get('why') or 'suggested: check it',
            'qty_source': e.get('qty_source') or 'ai_draft', 'why': e.get('why') or ''}


FAR_OFF = 4.0          # an AI quantity this many times outside the usual range is not priced (a suggestion instead)
# Sold by a package whose size its name does not give (a carton of ceiling tile, a box of clips): an AI amount of pieces
# or SF cannot be turned into packages, so it is never priced as if each package were one piece (0.26 tiles per SF
# charged as 0.26 cartons was $18.63/SF on a fictional drywall company's walk, 2026-12-11). The part asks instead.
PACKAGES = ('carton', 'ctn', 'box', 'bx', 'case', 'cs', 'bundle', 'bdl', 'pack', 'pk', 'pkg')


def _graded(asm: dict, by_id: dict, trades_ok: set) -> dict:
    """Stage C: the checker grades every part; the parts to look at are the ones it did not pass. An AI quantity far
    outside the usual range for its kind of part never reaches the price: the part becomes a suggestion to check."""
    import library_checks as C
    keep = []
    for c in asm['components']:
        if c.get('bound') and str(c.get('qty_source') or '').startswith('ai') and c.get('stage') == 'ai':
            item = by_id.get(c.get('item_id')) or {'name': c.get('item'), 'unit': c.get('unit')}
            exp = C.expected_range(item, asm.get('measure') or 'count')
            f = c.get('per_measure') or 1.0
            q = (c.get('qty_per') or 0) * f
            unchecked = False          # measured 2026-12-10: dropping every unchecked draft lost 30 right parts on holdout5, no cost gain
            unit = str(item.get('unit') or c.get('unit') or '').strip().lower().rstrip('.')
            if c.get('qty_source') == 'ai_draft' and unit in PACKAGES:
                asm.setdefault('suggestions', []).append({**{k: c.get(k) for k in ('item_id', 'item', 'unit', 'unit_cost', 'qty_per', 'rule')},
                                                          'why': f'sold by the {unit}: say how many are in one {unit}'})
                continue
            if unchecked or exp and exp.get('min') is not None and q and (q > FAR_OFF * exp['max'] or q < exp['min'] / FAR_OFF):
                asm.setdefault('suggestions', []).append({**{k: c.get(k) for k in ('item_id', 'item', 'unit', 'unit_cost', 'qty_per', 'rule')},
                                                          'why': 'its quantity could not be checked: set it' if unchecked
                                                          else 'quantity far outside the usual range: check it'})
                continue
        keep.append(c)
    asm['components'] = keep
    if 'cost_per_unit' in asm and asm['cost_per_unit'] is not None:
        asm['cost_per_unit'] = round(sum((c.get('cost_per') or 0) for c in keep if c.get('bound')), 4)
    C.check_assembly(asm, by_id, trades_ok=trades_ok)
    asm['needs_check'] = sum(1 for c in asm['components'] if c.get('bound') and c.get('confidence') == 'check')
    return asm


def _build_custom(spec: dict, name: str, measure: str, items: list[dict], by_id: dict) -> dict:
    """An assembly the company named itself (no recipe): the AI's parts from the closest items, amounts turned into the
    items' units by code, every part graded by the checker."""
    import library_build_ai as ai
    listed = _candidates(None, name, items)[:LIST_CAP]
    picked = ai.pick_parts(name, measure, [], listed)
    basis = {'area': 'area_sf', 'linear': 'perimeter_lf', 'count': 'count', 'volume': 'volume_cy'}[measure]
    comps = [{**_extra(e), 'key': f'part{i + 1}', 'role': 'part', 'bound': True, 'source': 'ai', 'stage': 'ai',
              'basis': basis, 'waste': 0.0, 'per_measure': 1.0} for i, e in enumerate(picked['extra'] + list(picked['parts'].values()))
             if e.get('qty')]
    _history_rates(comps, spec.get('_rates') or {}, measure, name)
    asm = {'spec': spec, 'recipe': None, 'name': name, 'measure': measure, 'components': comps, 'suggestions': [],
           'cost_per_unit': round(sum(c['cost_per'] for c in comps), 4), 'missing': []}
    trades = Counter(by_id[c['item_id']].get('_trade') or '' for c in comps if c['item_id'] in by_id)
    return _graded(asm, by_id, {t for t, _ in trades.most_common(2) if t})


def _match_history(specs: list[dict], items: list[dict]) -> list[dict]:
    """Each ticked assembly that the company's old estimates already hold gets that assembly (one estimate assembly
    answers one ticked assembly; the closest pairs first)."""
    import library_history as H
    found = H.assemblies(items)
    if not found:
        return specs
    rates = {}
    for h in found:
        for part in h['parts']:
            rates.setdefault(part['item']['id'], []).append({'qty_per': part['qty_per'], 'measure': h['measure'], 'name': h['name'],
                                                            'file': h['file']})
    pairs = []
    for n, s in enumerate(specs):
        recipe = next((r for r in R.RECIPES if r['id'] == s.get('recipe')), None) if s.get('recipe') else None
        measure = recipe['measure'] if recipe else s.get('measure') or 'count'
        name = s.get('name') or (label(recipe) if recipe else '')
        for k, h in enumerate(found):
            got = H.best_for(name, recipe, measure, [h])
            if got:
                pairs.append((got[0], n, k))
    out, used_s, used_h = [dict(s, _rates=rates) for s in specs], set(), set()
    for score, n, k in sorted(pairs, reverse=True):
        if n in used_s or k in used_h:
            continue
        used_s.add(n)
        used_h.add(k)
        out[n]['_history'] = found[k]
    return out


def build(specs: list[dict]) -> dict:
    """The assemblies built at once (MAX_PARALLEL calls in flight). Free; signed out: PaidFeatureLocked (signed_in False)."""
    import kentucky_ai
    import library_build_ai as ai
    if ai.COMPLETE is ai.complete:
        if not kentucky_ai.signed_in_now():  # free, but on the person's Kentucky AI account: sign in first, nothing half-built
            raise kentucky_ai.PaidFeatureLocked(ai.FEATURE, signed_in=False)
    started = time.monotonic()
    data = load()
    items = _items()
    if not items:
        raise HTTPException(409, 'Add your prices first: the assemblies are built from your own items.')
    out = [None] * len(specs)
    specs = _match_history(specs, items)
    with concurrent.futures.ThreadPoolExecutor(MAX_PARALLEL) as pool:
        futures = {pool.submit(build_one, s, items, data['defaults']): n for n, s in enumerate(specs)}
        for f in concurrent.futures.as_completed(futures):
            n = futures[f]
            try:
                out[n] = f.result()
            except kentucky_ai.PaidFeatureLocked:
                raise
            except Exception as exc:   # noqa: BLE001 - one assembly failing never takes the others with it
                out[n] = {'spec': specs[n], 'error': str(exc)[:200] or 'This one could not be built; try again.'}
    for a in out:
        if a and isinstance(a.get('spec'), dict):
            a['spec'] = {k: v for k, v in a['spec'].items() if not k.startswith('_')}
    return {'assemblies': out, 'seconds': round(time.monotonic() - started, 1),
            'parts_to_check': sum((a or {}).get('needs_check', 0) for a in out)}


# ── the questions that settle the most parts ──────────────────────────────────────────────────────────────────
MAX_QUESTIONS = 30


def _spec_recipe(spec: dict):
    return next((r for r in R.RECIPES if r['id'] == spec.get('recipe')), None) if spec.get('recipe') else None


def questions(specs: list[dict]) -> dict:
    """What to ask before building, instead of guessing (no model call): which of the company's items it uses where two
    or more fit a part word for word ("Which anchor do your crews use?"), and its rates (stud spacing, layers, coverage),
    each once for every ticked assembly that uses it, with how many parts the answer settles; the most first."""
    import library_assemblies as A
    data = load()
    items = _items()
    by_id = {i['id']: i for i in items}
    choices, rates = {}, {}
    settled = _match_history(specs, items)                       # what the company's old estimates already answer
    for spec, known in zip(specs, settled):
        recipe = _spec_recipe(spec)
        if recipe is None or known.get('_history') or (data.get('confirmed') or {}).get(assembly_key(spec)):
            continue                                             # its own assembly is known: nothing to ask
        pv = {k: v.get('value') for k, v in R.read_params(recipe, ['']).items()}
        pv.update({k: data['defaults'][k] for k in recipe['params'] if k in data['defaults']})
        pv.update(spec.get('params') or {})
        mem = {k for k, v in remembered(recipe['id']).items() if v in by_id}
        pool = A._pool(recipe, items)
        _, short = rule_locks(recipe, pool, pv, skip=mem)
        for comp in recipe['components']:
            if comp['key'] in mem or preferred(comp['find'][:1], by_id) is not None:
                continue
            exact = [it for it in short.get(comp['key'], []) if any(_words_hit(ph, it, recipe['trade']) for ph in comp['find'])]
            if len(exact) < 2:
                continue
            key = _prefer_key(comp['find'][0])
            q = choices.setdefault(key, {'kind': 'item', 'wants': comp['find'][0], 'options': {}, 'assemblies': [], 'parts': 0})
            for it in exact[:6]:
                q['options'][it['id']] = {'item_id': it['id'], 'name': it.get('name'), 'unit': it.get('unit'), 'unit_cost': it.get('unit_cost')}
            q['assemblies'].append(label(recipe))
            q['parts'] += 1
        for k, v in recipe['params'].items():
            if k in data['defaults'] or k in (spec.get('params') or {}):
                continue                                         # answered already (here, or read from its name)
            uses = sum(1 for c in recipe['components'] if '{' + k + '}' in str(c.get('rule') or ''))
            if not uses:
                continue                                         # changes no part's quantity
            q = rates.setdefault(k, {'kind': 'rate', 'key': k, 'label': v.get('label') or k, 'unit': v.get('unit') or '',
                                     'default': v.get('default'), 'value': v.get('default'), 'source': 'default',
                                     'assemblies': [], 'parts': 0})
            q['assemblies'].append(label(recipe))
            q['parts'] += uses
    out = [dict(q, options=list(q['options'].values()), question=f"Which {q['wants']} do your crews use?")
           for q in choices.values()]
    out += [dict(q, question=f"{q['label']}{' (' + q['unit'] + ')' if q['unit'] else ''}?") for q in rates.values()]
    for q in out:
        q['assemblies'] = list(dict.fromkeys(q['assemblies']))
    out.sort(key=lambda q: -q['parts'])
    return {'questions': out[:MAX_QUESTIONS], 'more': max(0, len(out) - MAX_QUESTIONS)}


def answer(params: dict | None, choices: list[dict] | None, *, by: str = '') -> dict:
    """Answers to the setup questions: rates become the company's defaults, item choices its choice for that kind
    of part in every assembly."""
    data = load()
    book = costbook.load()['items']
    for k, v in (params or {}).items():
        try:
            data['defaults'][str(k)[:40]] = float(v)
        except (TypeError, ValueError):
            continue
    n = 0
    for c in choices or []:
        item = book.get(c.get('item_id'))
        if item is not None and c.get('wants'):
            data['prefer'][_prefer_key(c['wants'])] = {'item_id': item['id'], 'name': item.get('name'), 'by': by, 'at': lib._now()}
            n += 1
    save(data)
    return {'defaults': data['defaults'], 'choices': n}


# ── finishing an assembly by chat ─────────────────────────────────────────────────────────────────────────────────
CHAT_LIST = 120


def chat(assembly: dict, message: str, history: list[dict] | None = None) -> dict:
    """The person finishes an assembly in their own words ("we use two layers", "add a coat hook", "1 tube per 12 ft",
    "take out the primer"): the AI turns that into edits on the company's own items, code does the unit arithmetic, and
    what the person said is theirs (priced, high). Returns {reply, assembly, changes}."""
    import kentucky_ai
    import library_build_ai as ai
    if ai.COMPLETE is ai.complete and not kentucky_ai.signed_in_now():
        raise kentucky_ai.PaidFeatureLocked(ai.FEATURE, signed_in=False)
    items = _items()
    by_id = {i['id']: i for i in items}
    asm = {k: v for k, v in (assembly or {}).items()}
    measure = asm.get('measure') if asm.get('measure') in ('area', 'linear', 'count', 'volume') else 'count'
    asm['measure'] = measure
    parts = [dict(c) for c in asm.get('components') or [] if c.get('bound')]
    name = str(asm.get('name') or '')
    have = {c.get('item_id') for c in parts}
    listed = [by_id[i] for i in have if i in by_id]
    for it in _candidates(None, f'{name} {message}', items):
        if it['id'] not in have and len(listed) < CHAT_LIST:
            listed.append(it)
    got = ai.chat_edits(name, measure, parts, listed, str(message or '')[:2000], history or [])
    basis = {'area': 'area_sf', 'linear': 'perimeter_lf', 'count': 'count', 'volume': 'volume_cy'}[measure]
    removed, done = set(), []
    for ch in got['changes']:
        if ch['action'] == 'remove':
            removed.add(ch['part'])
            done.append({'action': 'remove', 'item': parts[ch['part']].get('item')})
        elif ch['action'] == 'set':
            c = parts[ch['part']]
            q = ch['qty'] / (c.get('per_measure') or 1.0)
            c.update(qty_per=round(q, 6), cost_per=round(q * (c.get('unit_cost') or 0), 4), qty_source='person', source='person',
                     stage='person', rule='as you said')
            done.append({'action': 'set', 'item': c.get('item'), 'qty_per': c['qty_per'], 'unit': c.get('unit')})
        elif ch['action'] == 'keep':
            c = parts[ch['part']]
            c.update(qty_source='person', source='person', stage='person')       # "yes, we use that, as it is"
            done.append({'action': 'keep', 'item': c.get('item')})
        elif ch['action'] == 'swap':
            c, it = parts[ch['part']], ch['item']
            same_unit = str(it.get('unit') or '').lower() == str(c.get('unit') or '').lower()
            c.update(item_id=it['id'], item=it.get('name'), unit=it.get('unit'), unit_cost=it.get('unit_cost'), source='person',
                     stage='person', qty_source='person' if same_unit else 'ai_draft', rule='your item')
            c['cost_per'] = round((c.get('qty_per') or 0) * (it.get('unit_cost') or 0), 4)
            done.append({'action': 'swap', 'item': it.get('name')})
        elif ch['action'] == 'add' and any(c.get('item_id') == ch['item']['id'] for c in parts):
            c = next(c for c in parts if c.get('item_id') == ch['item']['id'])     # already in it: that part's quantity
            q = ch['qty'] / (c.get('per_measure') or 1.0)
            c.update(qty_per=round(q, 6), cost_per=round(q * (c.get('unit_cost') or 0), 4), qty_source='person', source='person',
                     stage='person', rule='as you said')
            done.append({'action': 'set', 'item': c.get('item'), 'qty_per': c['qty_per'], 'unit': c.get('unit')})
        elif ch['action'] == 'add' and _replaces(ch['item'], parts, removed, message) is not None:
            # "use 1/2 regular board": the assembly's one board is that one now, never a second board beside it
            n = _replaces(ch['item'], parts, removed, message)
            c, it = parts[n], ch['item']
            if c.get('item') and c['item'] in str(asm.get('name') or ''):
                asm['name'] = str(asm['name']).replace(c['item'], it.get('name') or '')    # "Gypsum soffit: <the new board>"
            q = ch['qty'] / (c.get('per_measure') or 1.0) if ch.get('qty') else c.get('qty_per') or 0
            c.update(item_id=it['id'], item=it.get('name'), unit=it.get('unit'), unit_cost=it.get('unit_cost'), qty_per=round(q, 6),
                     cost_per=round(q * (it.get('unit_cost') or 0), 4), source='person', stage='person', qty_source='person',
                     rule='as you said')
            done.append({'action': 'swap', 'item': it.get('name'), 'qty_per': c['qty_per'], 'unit': c.get('unit')})
        elif ch['action'] == 'add':
            it = ch['item']
            q = ch['qty']
            parts.append({'key': f'chat{len(parts) + 1}', 'wants': '', 'role': 'part', 'item_id': it['id'], 'item': it.get('name'),
                          'unit': it.get('unit'), 'unit_cost': it.get('unit_cost'), 'qty_per': round(q, 6),
                          'cost_per': round(q * (it.get('unit_cost') or 0), 4), 'rule': 'as you said', 'bound': True,
                          'source': 'person', 'stage': 'person', 'qty_source': 'person', 'basis': basis, 'waste': 0.0,
                          'per_measure': 1.0})
            done.append({'action': 'add', 'item': it.get('name'), 'qty_per': round(q, 6), 'unit': it.get('unit')})
    asm['components'] = [c for n, c in enumerate(parts) if n not in removed]
    trades = {by_id[c['item_id']].get('_trade') for c in asm['components'] if c.get('item_id') in by_id} - {None, ''}
    asm = _graded(asm, by_id, trades)
    return {'reply': got['reply'] or ('Done.' if done else 'I could not tell what to change: say which part and how much.'),
            'assembly': asm, 'changes': done}


_ONE_OF = {'board', 'surface', 'concrete', 'masonry unit', 'insulation', 'roll membrane'}   # an assembly has one of each
_ACCESSORY = (r'screw|nail|fastener|anchor|\btape\b|compound|\bmud\b|bead|\bstud|track|clip|wire|sealant|caulk|adhesive|'
              r'primer|corner|trim|channel|furring|angle|tee\b|grid')


def _replaces(item: dict, parts: list[dict], removed: set, message: str) -> int | None:
    """The part an added item takes the place of: the assembly's only part of the same kind, for kinds an assembly has one
    of (its board, its tile, its concrete), unless the person said it is a second one ("also", "another", "both")."""
    import library_checks as C
    kind = C.part_type(item.get('name'))
    if re.search(_ACCESSORY, str(item.get('name') or ''), re.I):
        return None                        # "DRYWALL SCREW" reads as drywall: a fastener never takes the board's place
    if kind not in _ONE_OF or re.search(r'\b(also|another|second|both|extra|plus|in addition|layers?)\b', str(message or ''), re.I):
        return None
    same = [n for n, c in enumerate(parts) if n not in removed and c.get('item_id') != item.get('id')
            and C.part_type(c.get('item')) == kind and not re.search(_ACCESSORY, str(c.get('item') or ''), re.I)]
    return same[0] if len(same) == 1 else None


# ── confirm and remember ──────────────────────────────────────────────────────────────────────────────────────────
def confirm(choices: list[dict], *, by: str = '') -> dict:
    data = load()
    book = costbook.load()['items']
    done = 0
    for c in choices:
        rid, part = str(c.get('recipe') or ''), str(c.get('part') or '')
        recipe = next((r for r in R.RECIPES if r['id'] == rid), None)
        if recipe is None or part not in {x['key'] for x in recipe['components']}:
            continue
        key = f'{rid}|{part}'
        if not c.get('item_id'):
            data['parts'].pop(key, None)
            done += 1
            continue
        item = book.get(c['item_id'])
        if item is None:
            continue
        data['parts'][key] = {'item_id': item['id'], 'name': item.get('name'), 'by': by, 'at': lib._now()}
        comp = next(x for x in recipe['components'] if x['key'] == part)
        data['prefer'][_prefer_key(comp['find'][0])] = {'item_id': item['id'], 'name': item.get('name'), 'by': by, 'at': lib._now()}
        done += 1
    save(data)
    return {'remembered': len(data['parts']), 'changed': done}


def save_assemblies(specs: list[dict], *, by: str = '') -> dict:
    """The picked assemblies, built with the company's remembered parts (and any extras it accepted), saved as
    assemblies with a condition each."""
    import condition_library
    import library_assemblies as A
    data = load()
    items = _items()
    by_id = {i['id']: i for i in items}
    saved, errors, ids = [], [], []
    for spec in specs:
        recipe = next((r for r in R.RECIPES if r['id'] == spec.get('recipe')), None)
        if spec.get('components') and (recipe is not None or spec.get('name')):
            # the parts the person checked, with their quantities (an assembly they named, or a ticked one): saved as
            # they are, and remembered, so the next build of it (and of any assembly with the same kind of part) is theirs
            measure = recipe['measure'] if recipe else (spec.get('measure') if spec.get('measure') in ('count', 'linear', 'area', 'volume') else 'count')
            spec = dict(spec, name=spec.get('name') or label(recipe))
            basis = {'area': 'area_sf', 'linear': 'perimeter_lf', 'count': 'count', 'volume': 'volume_cy'}[measure]
            comps = []
            for c in spec['components']:
                item = by_id.get(c.get('item_id'))
                try:
                    qty = float(c.get('qty_per'))
                except (TypeError, ValueError):
                    qty = 0
                if item is None or qty <= 0:
                    continue
                comps.append({'item': item.get('name'), 'unit': item.get('unit'), 'role': 'part', 'category': item.get('category') or 'material',
                              'basis': basis, 'coverage': round(1.0 / qty, 6), 'waste': 0.0, 'item_id': item['id'], 'bound': True})
            if not comps:
                errors.append({'name': spec['name'], 'message': 'None of these parts is in your Library'})
                continue
            trades = Counter(by_id[c['item_id']].get('_trade') or '' for c in comps)
            prop = {'name': str(spec['name'])[:120], 'trade': recipe['trade'] if recipe else trades.most_common(1)[0][0] or 'general',
                    'measure': measure, 'components': comps, 'params': {}}
            remember_assembly({k: v for k, v in spec.items() if k in ('recipe', 'params', 'name')}, prop['name'], measure,
                              spec['components'], by=by)
            try:
                existing = next((t for t in lib.list_templates('assembly') if not t.get('builtin')
                                 and str(t.get('name') or '').strip().lower() == prop['name'].strip().lower()), None)
                row = lib.save_template('assembly', A._template(prop, {}), item_id=existing['id'] if existing else None, by=by)
                ids.append(row['id'])
                saved.append({'id': row['id'], 'name': row.get('name'), 'recipe': recipe['id'] if recipe else None})
            except lib.LibraryError as exc:
                errors.append({'name': spec['name'], 'message': exc.message})
            continue
        if recipe is None:
            errors.append({'recipe': spec.get('recipe'), 'message': 'Unknown assembly'})
            continue
        mem = remembered(recipe['id'])
        chosen = {k: {'item': by_id[v], 'source': 'remembered'} for k, v in mem.items() if v in by_id}
        params = {k: (spec.get('params') or {}).get(k, data['defaults'].get(k, v.get('default'))) for k, v in recipe['params'].items()}
        merged = {k: {**R.read_params(recipe, [''])[k], 'value': params[k], 'read': True} for k in recipe['params']}
        prop = A._proposal_with(recipe, chosen.get(recipe['primary'], {}).get('item'), A._pool(recipe, items), items, merged) \
            if not chosen else None
        if chosen:
            prop = A._proposal(recipe, chosen.get(recipe['primary'], {}).get('item'), A._pool(recipe, items), items, [], chosen=chosen,
                               params=merged)
        if not prop:
            errors.append({'recipe': recipe['id'], 'message': 'None of your items fits this assembly yet'})
            continue
        for extra in spec.get('extras') or []:
            item = by_id.get(extra.get('item_id'))
            qty = extra.get('qty_per')
            if item is None or not qty:
                continue
            prop['components'].append({'key': f"extra_{item['id']}", 'role': 'extra', 'item_id': item['id'], 'item': item.get('name'),
                                       'unit': item.get('unit'), 'category': item.get('category') or 'material',
                                       'basis': prop['components'][0]['basis'] if prop['components'] else 'count',
                                       'coverage': round(1.0 / float(qty), 6), 'waste': 0.0, 'qty_per': float(qty),
                                       'unit_cost': item.get('unit_cost'), 'bound': True})
        if spec.get('name'):
            prop['name'] = str(spec['name'])[:120]
        try:
            existing = next((t for t in lib.list_templates('assembly') if not t.get('builtin')
                             and str(t.get('name') or '').strip().lower() == prop['name'].strip().lower()), None)
            row = lib.save_template('assembly', A._template(prop, prop['params']), item_id=existing['id'] if existing else None, by=by)
            ids.append(row['id'])
            saved.append({'id': row['id'], 'name': row.get('name'), 'recipe': recipe['id']})
        except lib.LibraryError as exc:
            errors.append({'recipe': recipe['id'], 'message': exc.message})
    conditions = condition_library.from_assemblies(ids, by=by) if ids else {}
    return {'saved': saved, 'errors': errors, 'conditions': {k: conditions.get(k, 0) for k in ('created', 'updated', 'unchanged')}}


# ── routes ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _admin(request: Request):
    import library_assemblies as A
    return A._admin(request)


def _who(user) -> str:
    try:
        from estimating_workspace import person
        return person(user)
    except Exception:   # noqa: BLE001
        return ''


class SetupBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    trades: list[str] | None = Field(default=None, max_length=40)
    assemblies: list[str] | None = Field(default=None, max_length=500)
    custom: list[dict] | None = Field(default=None, max_length=100)
    defaults: dict | None = None


@router.get('/api/library/setup')
def setup_get(request: Request) -> dict:
    _admin(request)
    return view()


@router.put('/api/library/setup')
def setup_put(body: SetupBody, request: Request) -> dict:
    _admin(request)
    import settings
    if body.trades is not None:
        settings.update_settings(trades_in_scope=[str(t) for t in body.trades])
    data = load()
    ids = {r['id'] for r in R.RECIPES}
    if body.assemblies is not None:
        data['assemblies'] = [a for a in dict.fromkeys(str(x) for x in body.assemblies) if a in ids]
    if body.custom is not None:
        data['custom'] = [{'id': str(c.get('id') or f'custom{n + 1}')[:40], 'name': str(c.get('name') or '')[:120],
                           'measure': c.get('measure') if c.get('measure') in ('count', 'linear', 'area', 'volume') else 'count'}
                          for n, c in enumerate(body.custom) if str(c.get('name') or '').strip()]
    if body.defaults is not None:
        clean = {}
        for k, v in body.defaults.items():
            try:
                clean[str(k)[:40]] = float(v)
            except (TypeError, ValueError):
                continue
        data['defaults'] = clean
    save(data)
    return view()


class BuildSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')
    recipe: str | None = None
    name: str | None = Field(default=None, max_length=120)
    measure: str | None = None
    params: dict | None = None


class BuildBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    assemblies: list[BuildSpec] | None = Field(default=None, max_length=MAX_BUILD)


@router.post('/api/library/setup/build')
def setup_build(body: BuildBody, request: Request) -> dict:
    _admin(request)
    if body.assemblies:
        specs = [s.model_dump(exclude_none=True) for s in body.assemblies]
    else:
        data = load()
        specs = [{'recipe': r} for r in data['assemblies']] + [{'name': c['name'], 'measure': c['measure']} for c in data['custom']]
    if not specs:
        raise HTTPException(400, 'Tick the assemblies you price first.')
    return build(specs[:MAX_BUILD])


@router.post('/api/library/setup/questions')
def setup_questions(body: BuildBody, request: Request) -> dict:
    _admin(request)
    if body.assemblies:
        specs = [s.model_dump(exclude_none=True) for s in body.assemblies]
    else:
        specs = [{'recipe': r} for r in load()['assemblies']]
    return questions(specs)


class AnswersBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    params: dict | None = None
    choices: list[dict] | None = Field(default=None, max_length=500)


@router.post('/api/library/setup/answers')
def setup_answers(body: AnswersBody, request: Request) -> dict:
    user = _admin(request)
    return answer(body.params, body.choices, by=_who(user))


class ChatBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    assembly: dict
    message: str = Field(max_length=2000)
    history: list[dict] | None = Field(default=None, max_length=20)


@router.post('/api/library/setup/chat')
def setup_chat(body: ChatBody, request: Request) -> dict:
    _admin(request)
    return chat(body.assembly, body.message, body.history)


class PartsBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    choices: list[dict] = Field(max_length=2000)


@router.post('/api/library/setup/parts')
def setup_parts(body: PartsBody, request: Request) -> dict:
    user = _admin(request)
    return confirm(body.choices, by=_who(user))


class SaveBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    assemblies: list[dict] = Field(max_length=200)


@router.post('/api/library/setup/save')
def setup_save(body: SaveBody, request: Request) -> dict:
    user = _admin(request)
    return save_assemblies(body.assemblies, by=_who(user))
