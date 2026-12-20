"""Deterministic joins to customer costs. No fuzzy rates or role-rate guesses."""
from __future__ import annotations

import math

import costbook
from modules.estimator_guide.engines.takeoff import _AREA_UNIT_TO_SF, norm_unit
from pricing import _norm, _price_label, _price_line


def _item(line, book, *, ref=False):
    if ref:
        return book['items'].get(getattr(line, 'cost_item_ref', ''))
    label = _norm(_price_label(line))
    category = 'labor' if line.role == 'labor' else None
    matches = [item for item in book['items'].values()
               if label in {_norm(item['name']), _norm(item.get('code', '')), *(_norm(a) for a in item.get('aliases', []))}
               and (item['category'] == category if category else item['category'] != 'labor')
               and _pack_factor(item['unit'], line) is not None]
    return matches[0] if len(matches) == 1 else None


def _metadata(line, item=None):
    return {'cost_category': getattr(line, 'cost_category', '') or (item or {}).get('category') or
            ('labor' if line.role == 'labor' else 'material'),
            'cost_code': getattr(line, 'cost_code', '') or (item or {}).get('cost_code', ''),
            'cost_item_ref': (item or {}).get('id', getattr(line, 'cost_item_ref', '')),
            'vendor': (item or {}).get('vendor', ''), 'taxable': (item or {}).get('taxable', True),
            'hours': getattr(line, 'hours', None), 'crew_id': '', 'crew_days': 0.0,
            # a setup starter-kit price (costbook "sample"): the line says so and readiness holds client documents
            **({'sample_price': True} if (item or {}).get('sample') else {})}


def _unit_factor(price_unit, line_unit):
    """Multiplier that turns a price per `price_unit` into a price per `line_unit`, or
    None when the two are not the same measure. A blank unit matches only a blank unit:
    a Materials row with no unit must never price a per-SF line at its per-SY number.
    SF and SY convert through the takeoff's own area table (1 SY = 9 SF); a roofing square is 100 SF."""
    a, b = norm_unit(price_unit), norm_unit(line_unit)
    if a == b:
        return 1.0
    # Exact physical conversions only. Purchase packs, coverage, crew-day and
    # billing-day conversions need an explicitly stated customer assumption.
    groups = ({'sf': 1.0, **_AREA_UNIT_TO_SF, 'sq': 100.0, 'm2': 10.763910416709722},
              {'lf': 1.0, 'm': 3.280839895013123},
              {'cy': 1.0, 'cf': 1 / 27, 'm3': 1.3079506193143922})
    for units in groups:
        if a in units and b in units:
            return units[b] / units[a]
    return None


def _pack_factor(price_unit, line):
    """A price per measured unit (SF / LF) carried per quoted pack on a line bought in packs: x the pack size the
    supplier or the person stated (the line's purchase calculation, e.g. 17.6 SF per carton). None without one: a pack
    is never converted on a guessed size."""
    direct = _unit_factor(price_unit, line.unit)
    if direct is not None:
        return direct
    size = getattr(line, 'purchase_pack_coverage', None)
    calc = getattr(line, 'purchase_calculation', None)
    if not size or calc is None:
        return None
    basis = getattr(calc, 'basis', None) if not isinstance(calc, dict) else calc.get('basis')
    manual = getattr(calc, 'manual_measure_unit', None) if not isinstance(calc, dict) else calc.get('manual_measure_unit')
    measured = {'area_sf': 'sf', 'wall_sf': 'sf', 'perimeter_lf': 'lf', 'seam_lf': 'lf'}.get(basis) or manual
    factor = _unit_factor(price_unit, measured) if measured else None
    return factor * float(size) if factor is not None else None


_TAG_INDEX: dict = {}


def _tag_index(model):
    """identity.index_by_tag for this model, built once per pricing pass (the last model seen is kept)."""
    from modules.estimator_guide import identity
    fs, prods = getattr(model, 'finish_schedule', []) or [], getattr(model, 'products', []) or []
    key = (id(model), id(fs), len(fs), id(prods), len(prods))
    if _TAG_INDEX.get('key') != key:
        _TAG_INDEX.clear()
        _TAG_INDEX.update(key=key, value=identity.index_by_tag(fs, prods))
    return _TAG_INDEX['value']


def kind_mismatch(line, item, scope_by_id, model):
    """A company cost item made for another material than the line's (a vinyl base labor item on a tile base line, a
    porcelain tile item on a quarry floor): the kind each one's own words name, when both name one and they differ.
    -> (line kind, item kind) or None. A generic item (no kind in its words) is not refused."""
    from modules.estimator_guide.engines.takeoff import material_kind
    from modules.estimator_guide import identity
    if not item:
        return None
    item_kind = material_kind(item.get('name', ''), item.get('code', ''), *(item.get('aliases') or []))
    if not item_kind:
        return None
    scope = scope_by_id.get(getattr(line, 'scope_item_ref', ''))
    texts = []
    if scope is not None:
        fs_by_tag, prod_by_tag = _tag_index(model)
        fs = fs_by_tag.get(identity.ntag(scope.finish_tag))
        if fs is not None:
            texts += [fs.type, fs.description, fs.manufacturer, fs.product]
        prod = prod_by_tag.get(identity.ntag(scope.finish_tag))
        if prod is not None:
            texts += [getattr(prod, 'manufacturer', ''), getattr(prod, 'name', '')]
    # the documents' own words for the finish first; the line's label only when they name no material
    line_kind = material_kind(*texts) or material_kind(getattr(line, 'item', ''))
    if not line_kind or line_kind == item_kind:
        return None
    if {line_kind, item_kind} == {'tile', 'stone'} and line.role != 'labor':
        return None
    return line_kind, item_kind


def _material_price(line, materials):
    label = _norm(_price_label(line))
    prices = set()
    for row in materials:
        if _norm(row.get('name', '')) != label:
            continue
        if row.get('condition_tag') and _norm(row['condition_tag']) != _norm(line.finish_tag):
            continue
        factor = _pack_factor(row.get('unit'), line)
        if factor is None:
            continue
        try:
            value = float(row.get('price'))
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(value) and value >= 0:
            prices.add(round(value * factor, 6))
    return prices.pop() if len(prices) == 1 else None


def _referenced_price(line, item, info, matched):
    if item.get('sample'):
        # A starter-kit sample is a stand-in, never a price: the line stays unpriced and says why (no placeholder
        # pricing in an estimate; live 2026-11-05 the total "ran on sample rates for some lines").
        return None, 'sample_unpriced', {**info, 'sample_price': True, 'rate_issue': (
            f"Only a sample rate exists for {item.get('name') or 'this item'}; sample rates never price an estimate. "
            "Enter your company's rate or a project price.")}
    factor = _pack_factor(item.get('unit'), line)
    if factor is None:
        return None, 'costbook_unit_mismatch', {**info, 'rate_issue': (
            f"Company cost is per {item.get('unit') or 'unstated unit'}; this order is in {line.unit or 'unstated units'}. "
            "Choose a matching company cost item or state the purchase conversion in the assembly.")}
    # Carry only the effective library price's dates, never the vendor document.
    source = item.get('source') if isinstance(item.get('source'), dict) else {}
    as_of = source.get('as_of') or item.get('price_updated_at')
    if as_of:
        info['price_as_of'] = str(as_of)[:10]
    if source.get('valid_until'):
        info['price_valid_until'] = str(source['valid_until'])[:10]
    return item['unit_cost'] * factor, matched, info


def _with_item_hours(line, item, info):
    """A labor cost item that states its install hours per unit (a price list's Labor Hours column) gives the line its
    hours: quantity in the item's unit × hours per unit. Without them the line keeps no hours (never a guess)."""
    per = item.get('hours_per_unit')
    factor = _unit_factor(item.get('unit'), line.unit)
    if per in (None, '') or factor is None or line.qty is None or getattr(line, 'needs_qty', False):
        return info
    hours = float(line.qty) * float(factor) * float(per)
    return {**info, 'hours': hours, 'crew_hours': hours, 'worker_hours': hours, 'crew_days': hours / 8, 'hours_per_unit': float(per)}


def _equipment_rate(line, book, *, explicit=False):
    row = book['equipment'].get(getattr(line, 'cost_item_ref', '')) if explicit else None
    if row is None and not explicit and (line.role == 'equipment' or getattr(line, 'cost_category', '') == 'equipment'):
        rows = [r for r in book['equipment'].values() if _norm(r['name']) == _norm(line.item)]
        row = rows[0] if len(rows) == 1 else None
    if row is None:
        return None
    unit = {'hr': 'hour', 'wk': 'week', 'mo': 'month'}.get(line.unit, line.unit)
    if unit not in ('hour', 'day', 'week', 'month'):
        return None
    info = {'cost_category': 'equipment', 'cost_code': row.get('cost_code', ''),
            'cost_item_ref': row['id'], 'vendor': row.get('vendor', ''), 'taxable': True,
            'hours': None, 'crew_id': '', 'crew_days': 0}
    if unit == row['period']:
        return row['rate'], info
    if unit == 'hour':
        # The row's own stated hours per billing period (the crew-rate basis too).
        return row['rate'] / row['hours_per_period'], info
    # No implied billing-day conversion between periods (an 8-hour day, 40-hour
    # week or 160-hour month is a customer assumption): leave it unpriced and ask.
    return None, {**info, 'rate_issue': (
        f"{row['name']} is rated per {row['period']}; this line is in {unit}s. "
        f"Enter the quantity in {row['period']}s or add a {unit} rate for this equipment.")}


# A price the person stated for a CONDITION (its finish tag) before the estimate had lines: "FT-1 $2.20/SF", "floor tile
# labor $5/SF" typed while every shape was still pencil (live 2026-11-06). There is no line label to key it by yet, so
# it is keyed by the finish tag and the line's place in the condition: its material (the scope's first finish row) and
# its install labor (the scope's first labor row, the one the engine names after the install). Stored in the same
# project override maps (agent_runtime/estimate_changes.py) with the unit the person said; any line built later from
# that condition prices from it.
CONDITION_MATERIAL = "(condition material)"
CONDITION_LABOR = "(condition labor)"
_CONDITION_LINES: dict = {}


def condition_slot(line, model) -> str:
    """CONDITION_MATERIAL / CONDITION_LABOR when the line is its scope's material / install labor line, else ""."""
    lines = getattr(model, 'estimate_lines', None) or []
    key = (id(model), id(lines), len(lines))
    if _CONDITION_LINES.get('key') != key:
        from modules.estimator_guide.engines.takeoff import is_material_row
        first: dict = {}
        for ln in lines:
            if getattr(ln, 'alternate', '') or not getattr(ln, 'scope_item_ref', ''):
                continue
            if is_material_row(ln.role or '', getattr(ln, 'flooring_type', '')):   # a base's "base" row is its material
                first.setdefault((ln.scope_item_ref, 'm'), ln.id)
            elif ln.role == 'labor':
                first.setdefault((ln.scope_item_ref, 'l'), ln.id)
        _CONDITION_LINES.clear()
        _CONDITION_LINES.update(key=key, value={v: (CONDITION_MATERIAL if k[1] == 'm' else CONDITION_LABOR)
                                                for k, v in first.items()})
    return _CONDITION_LINES['value'].get(getattr(line, 'id', None), '')


def condition_override(line, model):
    """(override key, value) of a condition-level stated price for this line, or (None, None)."""
    tag = getattr(line, 'finish_tag', '')
    slot = condition_slot(line, model) if tag else ''
    if not slot:
        return None, None
    from pricing import scoped_price_key
    key = scoped_price_key(tag, slot)
    overrides = model.labor_rate_overrides if slot == CONDITION_LABOR else model.finish_price_overrides
    value = (overrides or {}).get(key)
    return (key, value) if value is not None else (None, None)


def resolve(line, model, feed, book, materials, scope_by_id, products_by_id):
    scope = scope_by_id.get(line.scope_item_ref)
    if scope is not None and scope.trade:
        # The historical Flooring demo stub is not a company rate for a new trade.
        # Explicit feeds, company items, overrides and productivity still resolve.
        feed = {**feed, "flat": None}
    label = _norm(_price_label(line))
    item = _item(line, book, ref=True)
    info = _metadata(line, item or _item(line, book))
    overrides = model.labor_rate_overrides if line.role == 'labor' else model.finish_price_overrides
    # a finish-scoped override ("cpt-420 :: install labor") wins over the label's project-wide one
    from pricing import scoped_price_key
    override_key = scoped_price_key(line.finish_tag, label) if getattr(line, "finish_tag", "") else None
    override = overrides.get(override_key) if override_key else None
    if override is None:
        # the price the person stated for this condition before its lines existed (condition_override above)
        cond_key, cond_value = condition_override(line, model)
        if cond_value is not None:
            override_key, override = cond_key, cond_value
    # A production rate chosen for THIS line (the estimate grid's "Choose labor item", audit #32) is more specific than
    # a label-wide typed rate, which other lines share; a finish-scoped typed rate still wins.
    own = model.labor_bindings.get(line.id) if line.role == 'labor' else None
    line_choice = bool(own and not own.get('company_default') and own.get('productivity_id'))
    if override is None and not line_choice:
        override_key = label
        override = overrides.get(label)
    if override is not None:
        stored_unit = model.price_override_units.get(("labor:" if line.role == 'labor' else "material:") + override_key)
        previous = getattr(line, 'purchase_original_unit', '')
        if not stored_unit and previous and norm_unit(previous) != norm_unit(line.unit):
            return None, 'override_unit_mismatch', {**info, 'rate_issue': 'The purchase unit changed. Re-enter the project price in the new unit.'}
        if stored_unit:
            factor = _pack_factor(stored_unit, line)
            if factor is None:
                return None, 'override_unit_mismatch', {**info, 'rate_issue': f'Your price is per {stored_unit}; this order is in {line.unit}. Enter a price for the new purchase unit.'}
            override = float(override) * factor
        # A typed labor rate replaces the item's PRICE, never its install hours (e2e round 2: pricing R-130's labor
        # directly dropped the library's 1.5 h/ea): a labor cost item that states hours per unit keeps them.
        hit = (item or _item(line, book)) if line.role == 'labor' else None
        return float(override), 'override', _with_item_hours(line, hit, info) if hit else info

    def refused(candidate):
        # the person's own project price above always wins; a company item for another material never prices the line
        mismatch = kind_mismatch(line, candidate, scope_by_id, model)
        if not mismatch:
            return None
        return None, 'kind_mismatch', {**info, 'rate_issue': (
            f"The company item {candidate.get('name') or candidate.get('labor_label') or ''!r} is for {mismatch[1]}; this line is "
            f"{mismatch[0]}. No fitting {mismatch[0]} item, so it is left unpriced: enter its rate.")}
    if item is not None and (hit := refused(item)):
        return hit
    equipment = _equipment_rate(line, book, explicit=True)
    if equipment:
        return equipment[0], 'equipment_ref' if equipment[0] is not None else 'equipment_period_mismatch', equipment[1]
    if line.cost_item_ref in book['equipment']:
        return None, 'equipment_unit_mismatch', {**info, 'rate_issue': 'The selected equipment rate needs an hour, day, week or month quantity. State the billing unit.'}
    if line.cost_item_ref and item is None:
        return None, 'costbook_ref_missing', {**info, 'rate_issue': 'The selected company cost no longer exists. Choose a current cost item or enter a project rate.'}
    if item is not None and item.get('unit_cost') is None:
        # a labor item that states its install hours keeps them while it waits for a rate (a price book's labor twin):
        # the line reads "1.5 h/EA" and the company's setup rate can be offered for it (readiness.labor_offer)
        hours = _with_item_hours(line, item, info) if line.role == 'labor' else info
        return None, 'costbook_ref_unpriced', {**hours, 'rate_issue': 'The selected company cost has no unit cost. Enter its cost or a project rate.'}
    if line.role == 'labor':
        binding = model.labor_bindings.get(line.id) or model.labor_bindings.get(label)
        if binding and binding.get('company_default'):
            binding = None
        if not binding and line.productivity_ref:
            binding = {'productivity_id': line.productivity_ref}
        if not binding:
            hits = [row for row in book['productivity'].values() if _norm(row['labor_label']) == label]
            if len(hits) == 1 and (hit := refused({'name': hits[0].get('name') or hits[0]['labor_label'],
                                                   'aliases': [hits[0]['labor_label']]})):
                return hit
            binding = {'productivity_id': hits[0]['id']} if len(hits) == 1 else None
        if binding:
            productivity = book['productivity'].get(binding.get('productivity_id'), {})
            crew_id = binding.get('crew_id') or productivity.get('crew_id')
            crew = book['crews'].get(crew_id)
            units = binding.get('units_per_hour') or productivity.get('units_per_hour')
            if crew and units and float(units) > 0:
                hourly = costbook.crew_rate(crew, book)
                # Older customer rates without a stated unit retain their saved
                # line-unit meaning. New rates can state SF/SY, LF/m, CY/CF/m3.
                production_unit = binding.get('unit') or productivity.get('unit')
                factor = _unit_factor(production_unit, line.unit) if production_unit else 1.0
                if factor is None:
                    return None, 'productivity_unit_mismatch', {**info, 'rate_issue': (
                        f'Productivity is in {production_unit} per crew-hour; this line is in {line.unit}. Choose a compatible production unit.')}
                hours = float(line.qty) * factor / float(units) if line.qty is not None and not line.needs_qty else None
                worker_count = sum(member['count'] for member in crew['members'])
                return hourly * factor / float(units), 'productivity', {**info, 'hours': hours,
                        'crew_id': crew_id, 'crew_days': hours / 8 if hours is not None else 0,
                        'crew_rate': hourly, 'units_per_hour': float(units),
                        'production_unit': production_unit or line.unit, 'crew_hours': hours,
                        'worker_hours': hours * worker_count if hours is not None else None}
            # A chosen crew/rate that has disappeared is an explicit unresolved cost.
            return None, 'binding_missing', info
        chosen = item is not None   # the build-up's own cost item, not one found by name
        item = item or _item(line, book)
        if item is not None and (hit := refused(item)):
            return hit
        if item and item.get('unit_cost') is not None:
            price, matched, meta = _referenced_price(line, item, _metadata(line, item), 'costbook_ref' if chosen else 'costbook')
            return price, matched, _with_item_hours(line, item, meta) if price is not None else meta
        price, matched = _price_line(line, feed, scope_by_id, products_by_id)
        return price, matched, info
    if item and item.get('unit_cost') is not None:
        return _referenced_price(line, item, info, 'costbook_ref')
    # The legacy flat stub is the LAST rung; it cannot conceal a customer price.
    keyed = {**feed, 'flat': None} if feed.get('flat') is not None else feed
    price, matched = _price_line(line, keyed, scope_by_id, products_by_id)
    if price is not None:
        return price, matched, info
    item = _item(line, book)
    if item and (hit := refused(item)):
        return hit
    if item and item.get('unit_cost') is not None:
        return _referenced_price(line, item, _metadata(line, item), 'costbook')
    equipment = _equipment_rate(line, book)
    if equipment:
        return equipment[0], 'equipment_rate' if equipment[0] is not None else 'equipment_period_mismatch', equipment[1]
    price = _material_price(line, materials)
    if price is not None:
        return price, 'project_material', info
    if matched == 'feed_unit_mismatch':
        return None, matched, {**info, 'rate_issue': (
            f"The price list rates this item per {(feed.get('units') or {}).get(_norm(_price_label(line))) or 'another unit'}; "
            f"this line is in {line.unit or 'unstated units'}. Enter a project rate or a matching company cost.")}
    return feed.get('flat'), 'stub' if feed.get('flat') is not None else 'unmatched', info
