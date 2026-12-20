"""Assemblies and conditions made from the company's own prices, for every trade (design.md "Assemblies and conditions").

    propose(book, trades=None, rows=None)   what can be built from the Library's priced items: one proposal per recipe and
                                            per distinct primary item (each stud size, each door, each floor finish), and
                                            one per assembly-like line of an old bid ("Partition Type A ... $21.40/LF")
    build(picks, by)                        saves the chosen assemblies (company_library templates) and a condition for
                                            each (priced by the assembly), plus conditions for chosen single items

A proposal never prices what it could not bind: a component with no matching item is listed as "needs an item" and
adds nothing to the cost. Quantities come from assembly_recipes with every parameter shown (read from a name or
assumed). Labor rides with each material through its labor twin (the same name, cost type labor).
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

import assembly_recipes as R
import company_library as lib
import costbook
import library_match as match
import library_sort as sort
from deps import require_auth
from library_api import _admin

router = APIRouter(dependencies=[Depends(require_auth)])
FIND_FLOOR = 0.62
MAX_PER_RECIPE = 12


def _trade_of(item, book):
    import condition_library
    return item.get('trade') or condition_library._item_trade(item, book) or sort.trade_for(item.get('name'), item.get('unit') or '')


def _short(name):
    """An item's name without a leading catalog code ("AC-CB114 CORNERBEAD" -> "CORNERBEAD"); words like LVT stay."""
    return re.sub(r'\s+', ' ', re.sub(r'^(?=[A-Z0-9.\-]*\d)(?=[A-Z0-9.\-]*[A-Z])[A-Z0-9][A-Z0-9.\-]{3,}\s+(?=[A-Za-z])', '',
                                       str(name or ''))).strip()[:60]


def _best(phrases, items, recipe_comp, params_value, *, prefer_attrs=None, floor=FIND_FLOOR, used=(), like=None, trade=None):
    """The item that best answers one of the component's phrases and whose unit the rule can use."""
    found = None
    for item in items:
        if item.get('id') in used:
            continue
        name = item.get('_name') or match.Name(item.get('name'))
        s = 0.0
        for phrase in phrases:
            score, _ = match.score(phrase, name)
            words = match.normalize(phrase).split()
            if words and all(w in name.norm.split() for w in words):
                # one generic word ("cable", "copper", "strap") binds only an item of the assembly's own trade
                other_trade = trade and item.get('_trade') and item.get('_trade') != trade
                if len(words) > 1 or not other_trade:
                    score = max(score, 0.9 + 0.01 * min(len(words), 4))   # "pva primer" before plain "primer"
                else:
                    score = min(score, 0.7)
            s = max(s, score)
        if s < floor:
            continue
        if recipe_comp.get('avoid') and (re.search(recipe_comp['avoid'], item.get('name') or '', re.I)
                                         or re.search(recipe_comp['avoid'], name.norm, re.I)):
            continue                                     # a stud phrase never takes the track ("SS CONN" is a connector)
        if recipe_comp.get('role') not in ('labor', 'subcontract') and re.search(r'\bby sub\b|\bsub(?:contract)? complete\b|\binstalled by\b',
                                                                             item.get('name') or '', re.I):
            continue
        if item.get('category') in ('subcontract', 'labor') and recipe_comp.get('role') not in ('labor', 'subcontract'):
            continue                                     # a sub's installed price is not a part (it is its own assembly)
        cover = recipe_comp['cover'](params_value, item.get('unit'), item.get('name'))
        if not cover:
            continue
        if recipe_comp.get('prefer') and re.search(recipe_comp['prefer'], item.get('name') or '', re.I):
            s += 0.04
        if like:
            s += 0.02 * len(like & set(name.norm.split()))   # hollow metal doors in a hollow metal frame
        if prefer_attrs:
            shared = sum(len(prefer_attrs.get(k, set()) & v) for k, v in name.attrs.items())
            clash = match.conflict({k: v for k, v in prefer_attrs.items() if k in ('size',)}, {k: v for k, v in name.attrs.items() if k in ('size',)})
            if clash:
                continue
            s += 0.05 * shared
        rank = (s, item.get('unit_cost') is not None, -len(str(item.get('name'))))
        if found is None or rank > found[0]:
            found = (rank, item, cover)
    return (found[1], found[2]) if found else (None, None)


def _pool(recipe, items):
    """Items of the recipe's trade, items its detect names, and items any part asks for word for word."""
    phrases = [set(match.normalize(f).split()) for c in recipe['components'] for f in c['find'] if len(f) > 3]
    out = []
    for i in items:
        if i['_trade'] == recipe['trade'] or re.search(recipe['detect'], i.get('name') or '', re.I):
            out.append(i)
            continue
        words = set(i['_name'].norm.split())
        if any(p and p <= words for p in phrases):
            out.append(i)
    return out


def _labor_twin(item, items):
    import condition_library
    try:
        return condition_library.labor_twin(item, items)
    except Exception:   # noqa: BLE001 - a twin is a courtesy
        return None


_COLOR = re.compile(r'\b(?:black|blk|white|wht|green|grn|red|blue|blu|yellow|yel|orange|brown|gray|grey)\b', re.I)
_WIRE = re.compile(r'\bthhn|\bthwn|\bxhhw|building wire|\bawg\b|\bconductor', re.I)


def _color_siblings(item, pool, pv):
    """The same building wire in other colors on the company's list ("#12 THHN STR BLK", "... WHT", "... GRN")."""
    name = str(item.get('name') or '')
    if not _WIRE.search(name) or not _COLOR.search(name):
        return []
    base = _COLOR.sub(' ', name.lower())
    base = re.sub(r'\s+', ' ', base).strip()
    out, seen = [], {_COLOR.search(name).group(0).lower()[:2]}
    for other in pool:
        oname = str(other.get('name') or '')
        if other.get('id') == item.get('id') or other.get('unit') != item.get('unit') or not _COLOR.search(oname):
            continue
        if re.sub(r'\s+', ' ', _COLOR.sub(' ', oname.lower())).strip() != base:
            continue
        key = _COLOR.search(oname).group(0).lower()[:2]
        if key not in seen:
            seen.add(key)
            out.append(other)
    wires = int(pv.get('wires') or pv.get('conductors') or 3)
    return out[:max(0, wires - 1)]


def _proposal(recipe, primary, pool, all_items, texts, *, from_bid=None, chosen=None, params=None):
    """One recipe built from the company's items. `chosen` {part key: {'item', 'qty', 'source'}}: the item a person
    confirmed for that part ('remembered') or the AI picked ('ai'), used before the recipe's own phrase match; its
    quantity still comes from the recipe's rule, and the given quantity only where no rule converts the item's unit
    (shown as a draft)."""
    chosen = chosen or {}
    # `params`: settings already decided (the setup's defaults, the person's own); never by patching read_params, as
    # assemblies build in parallel threads
    params = params or R.read_params(recipe, [primary.get('name') if primary else ''] + list(texts))
    pv = {k: v['value'] for k, v in params.items()}
    attrs = (primary.get('_name') or match.Name(primary.get('name'))).attrs if primary else {}
    bid_attrs = {k: v for k, v in match.Name(from_bid.get('name')).attrs.items() if k == 'size'} if from_bid else None
    per_measure = {('linear', 'perimeter_lf'): 1.0, ('linear', 'wall_sf'): float(pv.get('height') or 0) or None,
                   ('area', 'area_sf'): 1.0, ('area', 'wall_sf'): 1.0, ('count', 'count'): 1.0, ('volume', 'volume_cy'): 1.0}
    comps, names, cost, missing, used = [], {}, 0.0, [], set()
    edge = []
    for comp in recipe['components']:
        pick = chosen.get(comp['key'])
        source, draft = 'rules', False
        if pick and pick.get('item') is not None:
            item = pick['item']
            cover = comp['cover'](pv, item.get('unit'), item.get('name'))
            source = pick.get('source') or 'ai'
            if not cover and pick.get('qty'):
                # no rule converts this unit: the AI's amount converted by code ('ai_amount'), else its own figure (a draft)
                f = per_measure.get((recipe['measure'], comp['basis'])) or 1.0
                cover, draft = f / float(pick['qty']), pick.get('qty_source') or 'ai_draft'
        elif primary is not None and comp['key'] == recipe['primary']:
            item, cover = primary, comp['cover'](pv, primary.get('unit'), primary.get('name'))
        else:
            want = bid_attrs if bid_attrs else (attrs if comp.get('match_size') else None)
            like = None
            if comp.get('like_primary') and primary is not None:
                like = set(match.normalize(primary.get('name')).split()) - {'pair', 'frame', 'door', 'each', 'set'}
                like = {w for w in like if w.isalpha() and len(w) > 2}
            item, cover = _best(comp['find'], pool, comp, pv, prefer_attrs=want, used=used, like=like, trade=recipe['trade'])
        if item is not None:
            used.add(item['id'])
        factor = per_measure.get((recipe['measure'], comp['basis']))
        rule = comp['rule'].format(**{k: (f'{v:g}' if isinstance(v, (int, float)) else v) for k, v in pv.items()})
        if item is None or not cover:
            if not comp.get('optional'):
                missing.append(comp['find'][0])
                comps.append({'key': comp['key'], 'role': comp['role'], 'wants': comp['find'][0], 'basis': comp['basis'],
                              'rule': rule, 'bound': False})
            continue
        names[comp['key']] = _short(item.get('name'))
        waste = comp.get('waste', 0.0)
        if item.get('suggested_waste') and not comp.get('waste_in_rule'):   # the rule's amount has its waste already
            waste = float(item['suggested_waste']) / 100.0
        per = (1.0 / cover) * (1 + waste)
        price = item.get('unit_cost')
        line_cost = per * price * factor if price is not None and factor else None
        cost += line_cost or 0.0
        if not factor:
            edge.append(item.get('name'))
        comps.append({'key': comp['key'], 'role': comp['role'], 'item_id': item['id'], 'item': item.get('name'), 'unit': item.get('unit'),
                      'category': item.get('category') or 'material', 'basis': comp['basis'], 'coverage': round(cover, 6),
                      'waste': round(waste, 4), 'qty_per': round(per, 6), 'unit_cost': price, 'cost_per': line_cost,
                      'rule': rule if not draft else (pick.get('why') or 'quantity suggested, not from a rule: check it'),
                      'bound': True, 'source': source, 'qty_source': draft or 'rule', 'wants': comp['find'][0],
                      'per_measure': factor})
        colors = _color_siblings(item, pool, pv)
        if colors:
            # building wire bought by color (black, white, green): the conductors split across the colors on the list
            share = 1.0 / (len(colors) + 1)
            comps[-1]['qty_per'] = round(per * share, 6)
            comps[-1]['rule'] = rule + f' (split over {len(colors) + 1} colors)'
            if line_cost is not None:
                cost -= line_cost * (1 - share)
                comps[-1]['cost_per'] = line_cost * share
            for sib in colors:
                used.add(sib['id'])
                s_cost = per * share * sib['unit_cost'] * factor if sib.get('unit_cost') is not None and factor else None
                cost += s_cost or 0.0
                comps.append({**comps[-1], 'key': comp['key'] + '_' + _COLOR.search(sib['name']).group(0).lower(), 'item_id': sib['id'],
                              'item': sib.get('name'), 'unit_cost': sib.get('unit_cost'), 'cost_per': s_cost})
        twin = _labor_twin(item, all_items) if (item.get('category') or 'material') != 'labor' else None
        if twin is not None:
            t_cover = comp['cover'](pv, twin.get('unit'), item.get('name'))
            if t_cover:
                t_per = 1.0 / t_cover
                t_cost = t_per * twin['unit_cost'] * factor if twin.get('unit_cost') is not None and factor else None
                cost += t_cost or 0.0
                comps.append({'key': comp['key'] + '_labor', 'role': 'labor', 'item_id': twin['id'], 'item': twin.get('name'),
                              'unit': twin.get('unit'), 'category': 'labor', 'basis': comp['basis'], 'coverage': round(t_cover, 6),
                              'waste': 0.0, 'qty_per': round(t_per, 6), 'unit_cost': twin.get('unit_cost'), 'cost_per': t_cost,
                              'rule': rule + ' (labor)', 'bound': True})
    if primary is None and not any(c['bound'] for c in comps):
        return None
    fill = {k: v for k, v in names.items()}
    fill.update({k: (f'{v:g}' if isinstance(v, (int, float)) else v) for k, v in pv.items()})
    fill['coats_word'] = '' if re.search(r'coat', str(names.get('paint', '')), re.I) else f", {pv.get('coats', 2):g} coats"
    fill['sides_word'] = 'both sides' if pv.get('sides') == 2 else ('one side' if pv.get('sides') == 1 else f'{pv.get("sides", "")} sides')
    name = recipe['name']
    for key in re.findall(r'\{(\w+)\}', name):
        name = name.replace('{' + key + '}', str(fill.get(key) or 'needs an item'))
    unit = {'area': 'sf', 'linear': 'lf', 'count': 'ea', 'volume': 'cy'}[recipe['measure']]
    pid = hashlib.sha1((recipe['id'] + '|' + '|'.join(c.get('item_id', '-') for c in comps) + '|' + str(sorted(pv.items()))
                        + '|' + str((from_bid or {}).get('name', ''))).encode()).hexdigest()[:12]
    out = {'id': pid, 'recipe': recipe['id'], 'name': (from_bid or {}).get('name') or name, 'built_name': name, 'trade': recipe['trade'],
           'measure': recipe['measure'], 'unit': unit, 'params': params, 'components': comps, 'missing': missing,
           'cost_per_unit': round(cost, 4) if all(c.get('unit_cost') is not None for c in comps if c.get('bound')) else None,
           'qty_note': 'Edge items (' + ', '.join(edge) + ') price on the condition\'s perimeter, not in this per-unit figure.' if edge else '',
           'complete': not missing, 'by_edge': edge, 'unpriced': [c['item'] for c in comps if c.get('bound') and c.get('unit_cost') is None]}
    if from_bid:
        stated = from_bid.get('unit_cost')
        out['from_bid'] = {'name': from_bid.get('name'), 'unit_cost': stated, 'unit': from_bid.get('unit'), 'label': from_bid.get('label', '')}
        if stated and cost:
            out['from_bid']['difference_pct'] = round(100 * (cost - stated) / stated, 1)
    return out


SUB_MEASURE = {'lf': 'linear', 'sf': 'area', 'sy': 'area', 'ea': 'count', 'cy': 'volume'}
SYSTEM_LINE = re.compile(r'\bover\b|\bwith\b|\bincl|\bsystem\b|\btype\b|\binstalled\b|complete', re.I)


def _sub_price_proposal(row, by_norm):
    """One-part assembly from a priced system line of a sub quote or an old bid, once it is a Library item."""
    name = str(row.get('name') or '')
    kind = (row.get('source') or {}).get('kind')
    unit = str(row.get('unit') or '').lower()
    if row.get('unit_cost') is None or unit not in SUB_MEASURE or row.get('state') == 'skip':
        return None
    if not (row.get('category') == 'subcontract' or kind == 'bid') or not (ASSEMBLY_LINE.search(name) or SYSTEM_LINE.search(name)):
        return None
    item = by_norm.get(match.normalize(name))
    if item is None or item.get('unit_cost') is None:
        return None
    measure = SUB_MEASURE[unit]
    per = 1.0 / 9.0 if unit == 'sy' else 1.0          # a price per SY on a takeoff measured in SF
    trade = item.get('trade') or sort.trade_for(name, unit)
    pid = hashlib.sha1(('sub|' + str(item['id'])).encode()).hexdigest()[:12]
    comp = {'key': 'system', 'role': 'subcontract', 'item_id': item['id'], 'item': item.get('name'), 'unit': item.get('unit'),
            'category': item.get('category') or 'subcontract', 'basis': {'linear': 'perimeter_lf', 'area': 'area_sf', 'count': 'count',
                                                                          'volume': 'volume_cy'}[measure],
            'coverage': round(1.0 / per, 6), 'waste': 0.0, 'qty_per': round(per, 6), 'unit_cost': item['unit_cost'],
            'cost_per': round(per * item['unit_cost'], 4), 'rule': 'the quoted unit price as it is', 'bound': True}
    label = (row.get('source') or {}).get('label', '')
    return {'id': pid, 'recipe': 'sub_price', 'name': name, 'built_name': name, 'trade': trade, 'measure': measure,
            'unit': 'sf' if unit == 'sy' else unit, 'params': {}, 'components': [comp], 'missing': [],
            'cost_per_unit': round(per * item['unit_cost'], 4), 'qty_note': '', 'complete': True, 'by_edge': [], 'unpriced': [],
            'from_bid': {'name': name, 'unit_cost': row.get('unit_cost'), 'unit': row.get('unit'), 'label': label}}


ASSEMBLY_LINE = re.compile(r'partition|\b(?:wall|ceiling|floor|roof|door)\s+type\b|\bassembl|slab on grade|\bsog\b|footing|'
                           r'rough[- ]?in|door opening|complete with|furnish and install|\bf\s*&\s*i\b', re.I)
PACK_WORDS = re.compile(r'\b(?:box|bx|carton|ctn|case|pail|bag|roll|pack|pk)\s+of\s+\d+|'
                        r'\d+(?:\.\d+)?\s*(?:sf|lf|sy|sq ?ft|ct|pc|pcs|ea|lb|gal|ft)\.?\s*(?:/\s*|per\s+)?(?:box|bx|carton|ctn|case)\b|'
                        r'\b(?:per|/)\s*(?:box|bx|carton|ctn|case)\b|\b(?:box|bx|carton|ctn|case)\s*(?:/|of)?\s*\d+(?:\.\d+)?\s*(?:sf|lf|sy|ct|pcs?)\b', re.I)
NOT_PRIMARY = re.compile(r'\b(pad|adhesive|primer|underlayment|connector|coupling|strap|hanger|fitting|elbow|tee|cap|bushing|'
                         r'locknut|sealer|grout|thinset|mortar|screw|nail|clip|anchor|plate|box|wire nut|tape|bead|whip|labor|'
                         r'liner|tray|roller|brush|sandpaper|sanding|drop cloth|masking|degreaser|cleaner|silicone|caulk|clamp|rod)\b', re.I)


def _remembered(recipe_id: str, items: list[dict]) -> dict:
    """The company's confirmed item for each part of this recipe (company setup), as `chosen` for _proposal."""
    try:
        import library_setup
        mem = library_setup.remembered(recipe_id)
    except Exception:   # noqa: BLE001 - no setup: the phrase match decides
        return {}
    by_id = {i['id']: i for i in items}
    return {k: {'item': by_id[v], 'source': 'remembered'} for k, v in mem.items() if v in by_id}


def propose(book: dict | None = None, *, trades=None, rows=None) -> dict:
    """{assemblies: [...], conditions: [...]} for the Library as it is (and assembly-like lines in `rows`)."""
    import condition_library
    book = book or costbook.load()
    items = [dict(r, _name=match.Name(r.get('name'))) for r in book['items'].values() if not r.get('sample')]
    for it in items:
        it['_trade'] = _trade_of(it, book)
    wanted = {t for t in (trades or []) if t}
    proposals, seen = [], set()
    for recipe in R.RECIPES:
        if wanted and recipe['trade'] not in wanted:
            continue
        pool = _pool(recipe, items)
        materials = [i for i in pool if (i.get('category') or 'material') not in ('labor', 'subcontract')]
        if not materials:
            continue
        prim_comp = next(c for c in recipe['components'] if c['key'] == recipe['primary'])
        primaries = []
        pv0 = {k: v['default'] for k, v in recipe['params'].items()}
        others = [c for c in recipe['components'] if c['key'] != recipe['primary']]
        for item in materials:
            nm = item.get('name') or ''
            blocked = NOT_PRIMARY.search(PACK_WORDS.sub(' ', nm))   # "box of 12", "45 SF box": how it is sold
            if blocked and re.search(r'\b' + re.escape(blocked.group(1).lower()) + r'\b', ' '.join(prim_comp['find']).lower()):
                blocked = None                      # a ridge cap recipe is built around a cap
            detected = re.search(recipe['detect'], nm, re.I) or re.search(recipe['detect'], item['_name'].norm, re.I)
            if not detected:
                # "4000 PSI READY MIX" for a slab: the item is what the recipe's main part asks for word for word (a
                # one-word phrase only within the recipe's own trade), though its name does not say slab
                words = set(item['_name'].norm.split())
                detected = any(len(ph) > 1 and set(ph) <= words for ph in (match.normalize(f).split() for f in prim_comp['find'])) \
                    or item.get('_trade') == recipe['trade'] and any(len(ph) == 1 and set(ph) <= words and len(ph[0]) > 3
                                                                    for ph in (match.normalize(f).split() for f in prim_comp['find']))
                if detected and prim_comp.get('avoid') and (re.search(prim_comp['avoid'], nm, re.I) or re.search(prim_comp['avoid'], item['_name'].norm, re.I)):
                    detected = False
            if not detected or blocked and not re.search(r'\b(box|plate)\b', ' '.join(prim_comp['find'])):
                continue
            own = max(match.score(f, item['_name'])[0] for f in prim_comp['find'])
            if any(match.score(f, item['_name'])[0] > own + 0.05 for c in others for f in c['find']):
                continue    # a fitting, a pad, an adhesive: a part of this assembly, not what it is built around
            item_, cover = _best(prim_comp['find'], [item], prim_comp, pv0)
            if item_ is not None:
                primaries.append(item)
        by_name = {}
        for item in primaries:
            by_name.setdefault(match.normalize(item.get('name')), item)
        mem = _remembered(recipe['id'], items)
        for item in list(by_name.values())[:MAX_PER_RECIPE]:
            prop = _proposal(recipe, item, pool, items, [], chosen={k: v for k, v in mem.items() if k != recipe['primary']})
            if prop and prop['id'] not in seen:
                seen.add(prop['id'])
                proposals.append(prop)
    # assembly-like priced lines of old bids and other products' exports
    for row in rows or []:
        name = str(row.get('name') or '')
        if not ASSEMBLY_LINE.search(name) or row.get('unit_cost') is None:
            continue
        trade = sort.trade_for(name, row.get('unit') or '')
        unit = str(row.get('unit') or '').lower()
        for recipe in R.RECIPES:
            if recipe['trade'] != trade or {'lf': 'linear', 'sf': 'area', 'ea': 'count', 'cy': 'volume'}.get(unit) != recipe['measure']:
                continue
            pool = _pool(recipe, items)
            prim_comp = next(c for c in recipe['components'] if c['key'] == recipe['primary'])
            pv0 = {k: v['value'] for k, v in R.read_params(recipe, [name]).items()}
            target = match.Name(name)
            primary, _ = _best(prim_comp['find'], [i for i in pool if not match.conflict(
                {k: v for k, v in target.attrs.items() if k in ('size', 'gauge')},
                {k: v for k, v in i['_name'].attrs.items() if k in ('size', 'gauge')})], prim_comp, pv0, prefer_attrs=target.attrs, floor=0.5)
            prop = _proposal(recipe, primary, pool, items, [name], from_bid={**row, 'label': (row.get('source') or {}).get('label', '')})
            if prop and prop['id'] not in seen:
                seen.add(prop['id'])
                proposals.append(prop)
            break
    # a sub's or an old bid's unit price for a whole system ("Partition Type A, $/LF") is an assembly of one part, so a
    # GC can put it on a takeoff as it is
    by_norm = {match.normalize(i.get('name')): i for i in items}
    for row in rows or []:
        prop = _sub_price_proposal(row, by_norm)
        if prop and prop['id'] not in seen:
            seen.add(prop['id'])
            proposals.append(prop)
    conditions = condition_library.suggest_from_items(book)
    trade_rank = Counter(p['trade'] for p in proposals)
    proposals.sort(key=lambda p: (-trade_rank[p['trade']], p['trade'], not p.get('from_bid'), not p['complete'], p['name']))
    return {'assemblies': proposals, 'conditions': conditions}


def _template(prop: dict, params: dict) -> dict:
    components = []
    for c in prop['components']:
        if not c.get('bound'):
            continue
        components.append({'item': c['item'][:200], 'unit': c['unit'] or 'ea', 'role': c['role'] if c['category'] != 'labor' else 'labor',
                           'basis': c['basis'], 'coverage': c['coverage'], 'waste_pct': c['waste'], 'cost_item_ref': c['item_id'],
                           'cost_category': c['category']})
    assumed = ', '.join(f"{v['label'].lower()} {v['value']:g} {v['unit']}".strip() for v in params.values() if not v.get('read'))
    description = 'Built from your prices.' + (f' Assumed: {assumed}.' if assumed else '')
    if len(description) > 200:
        description = description[:197].rsplit(' ', 1)[0] + '...'
    out = {'name': prop['name'][:120], 'trade': prop['trade'], 'measure_kind': prop['measure'], 'components': components,
           'description': description}
    if prop['measure'] == 'linear' and 'height' in params:
        out['params'] = {'height_ft': float(params['height']['value'])}
    return out


def build(picks: list[dict], *, by: str = '') -> dict:
    """Save the chosen proposals as assemblies (and a condition for each), and conditions for chosen single items."""
    import condition_library
    current = propose()
    by_id = {p['id']: p for p in current['assemblies']}
    saved, errors, assembly_ids = [], [], []
    for pick in picks:
        if pick.get('assembly_id'):
            prop = by_id.get(pick['assembly_id'])
            if prop is None:
                errors.append({'id': pick['assembly_id'], 'message': 'That proposal changed; look again'})
                continue
            params = prop['params']
            for key, value in (pick.get('params') or {}).items():
                if key in params:
                    try:
                        params[key] = {**params[key], 'value': float(value), 'read': True}
                    except (TypeError, ValueError):
                        pass
            recipe = next((r for r in R.RECIPES if r['id'] == prop['recipe']), None)   # none for a sub's unit price
            if pick.get('params') and recipe is not None:
                book = costbook.load()
                items = [dict(r, _name=match.Name(r.get('name'))) for r in book['items'].values()]
                for it in items:
                    it['_trade'] = _trade_of(it, book)
                primary = next((i for i in items if i['id'] == next((c.get('item_id') for c in prop['components']
                                                                     if c['key'] == recipe['primary']), None)), None)
                pool = _pool(recipe, items)
                rebuilt = _proposal(recipe, primary, pool, items, [f'{k} {v}' for k, v in pick['params'].items()])
                if rebuilt:
                    recipe_params = {k: {**rebuilt['params'][k], 'value': params[k]['value']} for k in rebuilt['params']}
                    prop = _proposal_with(recipe, primary, pool, items, recipe_params) or prop
            if pick.get('name'):
                prop = {**prop, 'name': str(pick['name'])[:120]}
            try:
                existing = next((t for t in lib.list_templates('assembly') if not t.get('builtin')
                                 and str(t.get('name') or '').strip().lower() == prop['name'].strip().lower()), None)
                row = lib.save_template('assembly', _template(prop, prop['params']), item_id=existing['id'] if existing else None, by=by)
                assembly_ids.append(row['id'])
                saved.append({'kind': 'assembly', 'id': row['id'], 'name': row.get('name')})
            except lib.LibraryError as exc:
                errors.append({'id': prop['id'], 'message': exc.message})
    conditions = {'created': 0, 'updated': 0, 'unchanged': 0}
    if assembly_ids:
        res = condition_library.from_assemblies(assembly_ids, by=by)
        for k in conditions:
            conditions[k] += res.get(k, 0)
    item_ids = [p['item_id'] for p in picks if p.get('item_id')]
    if item_ids:
        res = condition_library.from_items(costbook.load(), [{'item_id': i} for i in item_ids], by=by, source_ref='library_drop')
        for k in conditions:
            conditions[k] += res.get(k, 0)
        errors += res.get('errors') or []
    return {'saved': saved, 'conditions': conditions, 'errors': errors}


def _proposal_with(recipe, primary, pool, items, params):
    """A proposal rebuilt with parameters the person set."""
    return _proposal(recipe, primary, pool, items, [], params=params)


# ── routes ────────────────────────────────────────────────────────────────────────────────────────────────────────
@router.get('/api/library/build')
def build_proposals(request: Request, trades: str = '', drop_id: str = '') -> dict:
    _admin(request)
    rows = []
    if drop_id:
        import library_drop
        rows = [r for r in library_drop.load(drop_id).get('rows') or [] if r.get('state') != 'skip']
    out = propose(trades=[t.strip() for t in trades.split(',') if t.strip()], rows=rows)
    out['trades'] = [{'trade': t, 'label': sort.trade_label(t), 'assemblies': n}
                     for t, n in Counter(p['trade'] for p in out['assemblies']).most_common()]
    return out


class BuildBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    picks: list[dict] = Field(max_length=2000)


@router.post('/api/library/build')
def build_save(body: BuildBody, request: Request) -> dict:
    user = _admin(request)
    from estimating_workspace import person
    return build(body.picks, by=person(user))
