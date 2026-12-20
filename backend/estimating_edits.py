"""Validated, replayable estimating v2 edits shared by the API and projection."""
from __future__ import annotations

import math

import company_library as lib
import costbook
from markup import normalize_stack

RATES = ('profit_pct', 'escalation_pct', 'equipment_margin_pct', 'subcontract_margin_pct',
         'labor_margin_pct', 'material_margin_pct', 'tax_rate_pct', 'freight_rate_pct',
         'overhead_pct', 'contingency_pct', 'bond_pct', 'round_to')
TARGETS = {'markup', 'labor_binding', 'cost_code_override', 'sub_quote_add', 'sub_quote_update', 'sub_quote_delete', 'sub_quote_select',
           'line_override', 'line_review', 'coverage_override', 'lines_by_others'}


def _finite(value, name, *, positive=False, limit=1e12):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise lib.LibraryError(400, f'{name} must be a number')
    if not math.isfinite(number) or number < 0 or number > limit or positive and number == 0:
        raise lib.LibraryError(400, f'{name} is outside its allowed range')
    return number


def _code(code, book):
    if code and code not in book['cost_codes'] and not any(row['code'] == code for row in book['cost_codes'].values()):
        raise lib.LibraryError(400, 'choose an existing cost code')


def validate(target, did, fields, model):
    book = costbook.load()
    if target == 'markup':
        for field in RATES:
            if field in fields:
                _finite(fields[field], field, limit=1e6 if field == 'round_to' else 95 if 'margin' in field else 100)
        if 'markup_stack' in fields:
            normalize_stack(fields['markup_stack'])
        tax = fields.get('tax_jurisdiction')
        if tax and tax not in book['taxes']:
            raise lib.LibraryError(400, 'choose an existing tax jurisdiction')
        if 'currency' in fields:
            from display_format import currency_code
            try:
                currency_code(fields['currency'], blank=True)
            except ValueError as exc:
                raise lib.LibraryError(400, str(exc)) from exc
        if 'units_system' in fields and fields['units_system'] not in ('imperial', 'metric'):
            raise lib.LibraryError(400, 'units system must be imperial or metric')
    elif target == 'labor_binding':
        if not (did or fields.get('label')):
            raise lib.LibraryError(400, 'a labor label or line ID is required')
        for field, kind in (('crew_id', 'crews'), ('productivity_id', 'productivity')):
            if fields.get(field) and fields[field] not in book[kind]:
                raise lib.LibraryError(400, f'choose an existing {field}')
        if fields.get('units_per_hour') not in (None, ''):
            _finite(fields['units_per_hour'], 'units per crew-hour', positive=True)
        if 'unit' in fields and not isinstance(fields['unit'], str):
            raise lib.LibraryError(400, 'production unit must be text')
    elif target == 'cost_code_override':
        if not (did or fields.get('label')):
            raise lib.LibraryError(400, 'a line ID or label is required')
        _code(fields.get('cost_code'), book)
    elif target == 'line_override':
        if not did or len(str(did)) > 400:
            raise lib.LibraryError(400, 'a line key is required')
        if fields.get('qty') not in (None, ''):
            _finite(fields['qty'], 'quantity')
        if len(str(fields.get('description') or '')) > 300:
            raise lib.LibraryError(400, 'a description is limited to 300 characters')
        if fields.get('cost_item'):
            item = book['items'].get(str(fields['cost_item']))
            if not item or item.get('category') == 'labor':
                raise lib.LibraryError(400, 'choose a material item of your Library')
    elif target == 'lines_by_others':
        keys = fields.get('keys')
        if not isinstance(keys, dict) or not keys or len(keys) > 2000:
            raise lib.LibraryError(400, 'name the lines to leave out or put back')
        if any(not isinstance(k, str) or not k or len(k) > 400 or not isinstance(v, bool) for k, v in keys.items()):
            raise lib.LibraryError(400, 'each line needs its key and true (by others) or false (back in the bid)')
    elif target == 'line_review':
        keys = fields.get('keys')
        if not isinstance(keys, dict) or not keys or len(keys) > 5000:
            raise lib.LibraryError(400, 'name the lines to mark, each with what was reviewed')
        if any(not isinstance(k, str) or not k or len(k) > 400 or not isinstance(v, str) or len(v) > 1000 for k, v in keys.items()):
            raise lib.LibraryError(400, 'each reviewed line needs its key and what was reviewed')
    elif target == 'coverage_override':
        coverage_fields(did, fields)
    elif target.startswith('sub_quote'):
        if not did:
            raise lib.LibraryError(400, 'a quote ID is required')
        existing = next((q for q in model.subcontract_quotes if q['id'] == did), {})
        row = {**existing, **fields}
        if 'amount' in fields and fields['amount'] not in (None, ''):
            _finite(fields['amount'], 'quote amount')
        _code(row.get('cost_code'), book)
        if target == 'sub_quote_select' or row.get('selected'):
            if not row.get('package') or not row.get('vendor') or row.get('amount') in (None, ''):
                raise lib.LibraryError(400, 'a selected quote needs a package, vendor and amount')


COVERAGE_TEXT = {'source_url': 500, 'quote': 1000, 'retrieved_at': 40, 'manufacturer': 80, 'product': 160,
                 'per_unit': 20, 'per': 60, 'title': 300, 'by': 120, 'end': 4}


def coverage_fields(did, fields):
    """A project coverage for a container-priced material: its key, a positive coverage, and (when it came from a
    lookup) the source URL and exact quote. A blank coverage clears it."""
    import math as _m
    if not did or len(str(did)) > 400:
        raise lib.LibraryError(400, 'a coverage key is required')
    if fields.get('coverage') in (None, ''):
        return None
    value = _finite(fields['coverage'], 'coverage', positive=True, limit=1e7)
    if fields.get('measure', 'SF') not in ('SF', 'LF'):
        raise lib.LibraryError(400, 'coverage is measured in SF or LF')
    for key, limit in COVERAGE_TEXT.items():
        if len(str(fields.get(key) or '')) > limit:
            raise lib.LibraryError(400, f'{key} is limited to {limit} characters')
    url = str(fields.get('source_url') or '')
    if url and not url.startswith('https://'):
        raise lib.LibraryError(400, 'the source URL must be an https link')
    rng = fields.get('range')
    if rng is not None and (not isinstance(rng, list) or len(rng) != 2
                            or not all(isinstance(v, (int, float)) and _m.isfinite(v) and v > 0 for v in rng)):
        raise lib.LibraryError(400, 'range is [low, high]')
    return value


def apply(model, target, did, fields):
    if target == 'markup':
        for field in RATES:
            if field in fields:
                setattr(model, field, _finite(fields[field], field))
        if 'markup_stack' in fields:
            model.markup_stack = normalize_stack(fields['markup_stack'])
        for field in ('tax_jurisdiction', 'currency', 'units_system'):
            if field in fields:
                setattr(model, field, str(fields[field] or '').strip().upper() if field == 'currency' else str(fields[field] or ''))
        if "tax_jurisdiction" in fields:
            tax = costbook.load_for_pricing()["taxes"].get(model.tax_jurisdiction)   # replay never 503s
            for step in model.markup_stack:
                if step.get("id") == "tax":
                    step.update({"name": tax["name"] if tax else "Sales tax", "rate_pct": tax["rate_pct"] if tax else model.tax_rate_pct,
                                 "categories": tax["categories"] if tax else ["material"], "basis": tax["basis"] if tax else "sell"})
        # Rate dials continue to control standard steps after order is customized.
        ids = {'freight_rate_pct': 'freight', 'tax_rate_pct': 'tax', 'round_to': 'round'}
        for field in RATES:
            if field in fields:
                sid = ids.get(field, field.removesuffix('_pct'))
                for step in model.markup_stack:
                    if step.get('id') == sid:
                        step['round_to' if field == 'round_to' else 'rate_pct'] = float(fields[field])
    elif target in ('labor_binding', 'cost_code_override'):
        key = str(did or ' '.join(str(fields.get('label', '')).lower().split()))
        mapping = model.labor_bindings if target == 'labor_binding' else model.cost_code_overrides
        if fields.get('clear') or target == 'cost_code_override' and not fields.get('cost_code'):
            legacy_label = ' '.join(str(fields.get('label', '')).lower().split())
            if target == 'labor_binding' and did and legacy_label != key and legacy_label in mapping:
                # Clearing one line must not resurrect its historical label-wide
                # binding or delete that binding from another same-named trade.
                mapping[key] = {'company_default': True}
            else:
                mapping.pop(key, None)
        elif target == 'cost_code_override':
            mapping[key] = str(fields['cost_code'])
        else:
            binding = dict(mapping.get(key) or {})
            binding.pop('company_default', None)
            for field in ('crew_id', 'productivity_id', 'units_per_hour', 'unit'):
                if field in fields:
                    if fields[field] in (None, ''):
                        binding.pop(field, None)
                    else:
                        binding[field] = _finite(fields[field], field, positive=True) if field == 'units_per_hour' else str(fields[field])
            mapping[key] = binding
    elif target == 'line_override':
        # The estimate grid's own edits on one takeoff line (audit #34). A blank clears that part; the takeoff
        # quantity itself is never touched, so clearing the override returns the line to the measured value.
        row = dict(model.line_overrides.get(did) or {})
        if 'qty' in fields:
            if fields['qty'] in (None, ''):
                row.pop('qty', None)
            else:
                # kept as typed, to the four decimals it is priced and printed at (markup.typed_qty, owner E2)
                from markup import typed_qty
                row['qty'] = typed_qty(_finite(fields['qty'], 'quantity'))
        if 'description' in fields:
            text = ' '.join(str(fields['description'] or '').split())[:300]
            if text:
                row['description'] = text
            else:
                row.pop('description', None)
        if 'cost_item' in fields:
            # "Use a company price": the line is priced from that Library item (pricing.price_model binds it), so it
            # reads as the Library's price and the item's labor twin comes with it, never a bare price for this bid only
            if fields['cost_item']:
                row['cost_item'] = str(fields['cost_item'])
            else:
                row.pop('cost_item', None)
        if row:
            model.line_overrides[did] = row
        else:
            model.line_overrides.pop(did, None)
    elif target == 'lines_by_others':
        # Lines left out of the bid as work by others (the readiness gate's "Leave out N unpriced lines from the client
        # copy"; pricing then carries them as by_others, the proposal lists them under Exclusions). False puts a line
        # back: its price, or its "no price" block, returns as it was.
        for key, out in (fields.get('keys') or {}).items():
            row = dict(model.line_overrides.get(key) or {})
            if out:
                row['by_others'] = True
            else:
                row.pop('by_others', None)
            if row:
                model.line_overrides[key] = row
            else:
                model.line_overrides.pop(key, None)
    elif target == 'coverage_override':
        value = coverage_fields(did, fields)
        if value is None:
            model.coverage_overrides.pop(did, None)
        else:
            row = {k: ' '.join(str(fields[k]).split())[:COVERAGE_TEXT[k]] for k in COVERAGE_TEXT if fields.get(k)}
            row.update(coverage=value, measure=fields.get('measure', 'SF'))
            if isinstance(fields.get('conditions'), dict):
                row['conditions'] = {str(k)[:40]: str(v)[:120] for k, v in list(fields['conditions'].items())[:8]}
            if fields.get('range'):
                row['range'] = [float(v) for v in fields['range']]
            model.coverage_overrides[did] = row
    elif target == 'line_review':
        # Reviewed marks (audit #67): one call marks a line or a whole group. `keys` maps each line key to the
        # signature of the values the estimator looked at; reviewed=false clears the marks.
        # who and when ride in the recorded edit (stamped by the /edit route), so a replay reproduces them exactly
        by, at = str(fields.get('by') or '')[:120], str(fields.get('at') or '')[:40]
        for key, sig in fields['keys'].items():
            if fields.get('reviewed', True) is False:
                model.line_reviews.pop(key, None)
            else:
                model.line_reviews[key] = {'by': by, 'at': at, 'sig': sig}
    elif target.startswith('sub_quote'):
        row = next((q for q in model.subcontract_quotes if q['id'] == did), None)
        if target == 'sub_quote_delete':
            model.subcontract_quotes = [q for q in model.subcontract_quotes if q['id'] != did]
            return
        if row is None:
            if target != 'sub_quote_add':
                return
            row = {'id': did, 'package': '', 'vendor': '', 'amount': None, 'cost_code': '', 'selected': False, 'taxable': True}
            model.subcontract_quotes.append(row)
        for field in ('package', 'vendor', 'cost_code', 'addenda'):   # addenda: what the quote says it includes (3.6)
            if field in fields:
                row[field] = str(fields[field] or '').strip()[:200]
        if 'amount' in fields:
            row['amount'] = None if fields['amount'] in (None, '') else _finite(fields['amount'], 'quote amount')
        if 'taxable' in fields:
            row['taxable'] = fields['taxable'] is True
        if target == 'sub_quote_select' or 'selected' in fields:
            row['selected'] = True if target == 'sub_quote_select' else fields['selected'] is True
        if row['selected']:
            for other in model.subcontract_quotes:
                if other['id'] != did and other['package'] == row['package']:
                    other['selected'] = False
