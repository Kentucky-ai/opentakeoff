"""The tenant's editable cost library. Customer costs live only in the workspace.

Imports are previewed against a revision, validated together, and committed
atomically. The original file and preview remain as the import audit record.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import shutil
import uuid
from datetime import date
from pathlib import Path

import company_library as lib
from modules.estimator_guide.model import COST_CATEGORIES, normalize_cost_category
from pricing import _to_price

KINDS = ('items', 'labor_classes', 'crews', 'equipment', 'productivity', 'cost_codes', 'taxes')
CATEGORIES = COST_CATEGORIES
MAX_ROWS = 20_000
MAX_BYTES = 10 * 1024 * 1024
from costbook_lock import CostbookLock
_LOCK = CostbookLock(lambda: _recover_pending_commit())
log = logging.getLogger(__name__)
FIELDS = {
    'items': ('name', 'aliases', 'code', 'category', 'unit', 'unit_cost', 'cost_code', 'vendor', 'taxable', 'suggested_waste', 'coverage',
              'hours_per_unit'),
    'labor_classes': ('name', 'base_wage', 'burden_pct', 'fringe', 'overtime_multiplier'),
    'crews': ('name', 'members', 'equipment'),
    'equipment': ('name', 'rate', 'period', 'hours_per_period', 'vendor', 'cost_code'),
    'productivity': ('name', 'labor_label', 'crew_id', 'units_per_hour', 'unit'),
    'cost_codes': ('name', 'code', 'parent_id', 'trade'),
    'taxes': ('name', 'rate_pct', 'categories', 'basis'),
}
IMPORT_FIELDS = {kind: tuple(fields) for kind, fields in FIELDS.items()}
IMPORT_FIELDS['crews'] += ('labor_class_id', 'count', 'equipment_id', 'equipment_count')
# A trade price list keeps material and labor on one row ("Code, Description, Unit, Material, Labor, Waste %"). Mapped,
# each row imports as two cost items of the same name, code and unit: the material item and the labor item, so the
# estimate's material and labor lines each find theirs (price_sources matches labor lines to labor items only).
SPLIT_COSTS = {'material_cost': 'material', 'labor_cost': 'labor'}
IMPORT_FIELDS['items'] += tuple(SPLIT_COSTS)
# Labor from hours (trade checks 2026-11-21, concrete and doors): a price list that states install hours per unit and the
# labor class (or crew) that installs, but no labor price, gives each row a labor item priced hours x that class's loaded
# rate. The rate is derived when pricing reads the library (with_hour_rates), so a wage change reaches every such item.
HOUR_RATE_REFS = ('labor_class_id', 'crew_id')
IMPORT_FIELDS['items'] += HOUR_RATE_REFS
# Labor sent as a crew-day rate ("Tile crew, $1,480 / day, 8 h"): staged as an hourly crew rate once the person confirms
# the conversion (costbook_review 'day_rate'); the import-only fields never reach the library row.
DAY_RATE = ('day_rate', 'hours_per_day')
IMPORT_FIELDS['labor_classes'] += DAY_RATE
NUMBERS = {'unit_cost', 'suggested_waste', 'coverage', 'hours_per_unit', 'base_wage', 'burden_pct', 'fringe',
           'overtime_multiplier', 'rate', 'hours_per_period', 'units_per_hour', 'rate_pct', *SPLIT_COSTS, *DAY_RATE}
ALIASES = {
    'unit_cost': ('price', 'unit price', 'cost', 'unit cost',
                  # Spanish, French, Portuguese (matched without accents: "Precio unitario", "Prix unitaire", "Preço")
                  'precio', 'precio unitario', 'costo', 'costo unitario', 'coste', 'valor unitario', 'importe unitario',
                  'prix', 'prix unitaire', 'cout', 'cout unitaire', 'preco', 'preco unitario', 'custo', 'custo unitario'),
    'base_wage': ('wage', 'base wage', 'hourly wage', 'base rate', 'hourly rate', 'rate per hour', 'rate / hr', 'rate/hr',
                  'rate hr', 'wage rate', 'pay rate', 'rate per hr', 'base wage $/hr', 'base wage ($/hr)', 'journeyman rate',
                  'journeyman wage', 'journeyman', 'hourly', 'hourly pay', 'hr rate', 'hourly cost', 'wage/hr', 'wage per hour',
                  'wage ($/hr)', 'rate ($/hr)', 'rate $/hr', '$/hr', '$ / hr', 'base pay', 'pay',
                  'salario', 'salario base', 'sueldo', 'salario por hora', 'tarifa por hora', 'salaire', 'salaire de base',
                  'taux horaire', 'salario hora', 'valor hora'),
    'burden_pct': ('burden', 'burden %', 'burden percent', 'labor burden', 'burden pct', 'carga social', 'cargas sociales',
                   'carga social %', 'charges sociales', 'charges sociales %', 'encargos', 'encargos sociais', 'encargos %'),
    'day_rate': ('day rate', 'crew day', 'crew day rate', 'crew-day rate', 'daily rate', 'rate per day', 'per day',
                 'crew day $'),
    'hours_per_day': ('hours per day', 'hours / day', 'hours/day', 'hrs/day', 'hrs per day', 'day hours',
                      'hours in day'), 'rate_pct': ('tax rate', 'tax %', 'rate %'),
    'fringe': ('fringe', 'fringe per hour', 'fringe / hr', 'fringe/hr', 'fringe ($/hr)', 'fringe $/hr', 'fringes',
               'prestaciones', 'beneficios', 'avantages sociaux', 'beneficios por hora'),
    'labor_label': ('labor label', 'labor'),
    'crew_id': ('crew', 'crew id'), 'units_per_hour': ('productivity', 'units per hour', 'units per crew hour'),
    'parent_id': ('parent', 'parent id', 'parent code'), 'cost_code': ('cost code',),
    'labor_class_id': ('labor class', 'class', 'worker class', 'member', 'crew member', 'labor classification',
                       'role', 'position', 'worker', 'labor category', 'oficio', 'puesto', 'categoria laboral', 'metier',
                       'funcao'),
    'count': ('count', 'headcount', 'members count', 'cantidad', 'quantite', 'quantidade', 'numero'),
    'equipment_id': ('equipment', 'equipment name'), 'equipment_count': ('equipment count',),
    'period': ('period', 'billing period', 'unit', 'billing unit'),
    'name': ('item name', 'labor class name', 'equipment name'),
    'unit': ('uom', 'unit of measure', 'purchase unit', 'production unit', 'unidad', 'unidad de medida', 'unite',
             'unite de mesure', 'unidade', 'unidade de medida', 'um', 'u/m'),
    'hours_per_period': ('hours per billing period',),
    'code': ('item code', 'item no', 'item number', 'sku', 'part number', 'product code', 'codigo', 'clave',
             'codigo de producto', 'referencia', 'reference', 'ref', 'code article', 'codigo do produto'),
    'suggested_waste': ('waste', 'waste %', 'waste pct', 'waste percent'),
    'material_cost': ('material', 'material cost', 'material price', 'material unit cost', 'mat cost', 'costo material',
                      'costo de material', 'precio material', 'cout materiel', 'custo material'),
    'labor_cost': ('labor', 'labor cost', 'labor price', 'labor unit cost', 'install cost', 'installation cost',
                   'mano de obra', 'costo mano de obra', 'main d oeuvre', 'main doeuvre', 'mao de obra'),
    # a trade price list's install hours per unit (trade check 2026-10-30: "Labor Hours" was dropped, so every estimate
    # read "Hours not set"); they belong to the row's labor item and give the estimate its labor hours
    'hours_per_unit': ('labor hours', 'labor hrs', 'labor hours per unit', 'hours per unit', 'hrs per unit', 'hrs/unit',
                       'man hours', 'manhours', 'man-hours', 'mh', 'mh/unit', 'install hours', 'labor units'),
}


_MEASURE_HEADERS = {'subject', 'pagelabel', 'layer', 'measurement', 'length', 'area', 'perimeter', 'wallarea', 'volume',
                    'count', 'quantity', 'qty', 'space', 'checkmark', 'author'}


def measurement_export_message(headers, detected):
    """A file whose columns are measured quantities (a Bluebeam Revu Markups List, a PlanSwift or On-Screen Takeoff
    quantity export) is not a price list: say so, rather than "Map a Name column". Empty when the headers do not read
    that way, or when a price column is present (a priced item list is a price list)."""
    if any(f in detected for f in ('unit_cost', *SPLIT_COSTS)):
        return ''
    norm = {re.sub(r'[^a-z0-9]', '', str(h).lower()) for h in headers}
    hits = norm & _MEASURE_HEADERS
    if len(hits) >= 3 and ({'subject', 'pagelabel', 'measurement'} & hits or {'quantity', 'qty'} & hits):
        return ('This file lists measured quantities (for example a Bluebeam Markups List or a takeoff export from '
                'another product), not prices. OpenTakeoff does not import another product\'s measurements: measure '
                'on the sheet, or upload your price list (Item, Unit, Price) here.')
    return ''


def _kind(kind):
    if kind not in KINDS:
        raise lib.LibraryError(404, 'unknown costbook kind')
    return kind


def _path():
    return lib.root() / 'costbook.json'


# ── the standard cost codes of the company's own trades ─────────────────────────────
# A new library holds the CSI codes of the trades the company picked (trade_catalog.COST_CODES) plus General's, and
# nothing of a trade it did not pick (e2e 2026-10-31: every company was seeded with Flooring, Painting, Carpentry,
# Concrete, Electrical, Plumbing and General conditions, and a roofing company had no Roofing code). When the trades
# change, sync_trade_cost_codes adds the new trades' codes and removes a standard code nobody touched or uses.
_LEGACY_SEED = ('Flooring', 'Painting', 'Carpentry', 'Concrete', 'Electrical', 'Plumbing', 'General conditions')
_CODE_FIELDS = ('id', 'name', 'code', 'parent_id', 'trade')
_MARKER = 'costbook_trade_codes.json'


def _legacy_seed_rows():
    """The codes every library used to be seeded with, exactly as they were written (to recognize an untouched one)."""
    rows = {}
    for trade in _LEGACY_SEED:
        key = hashlib.sha256(trade.encode()).hexdigest()[:12]
        rows[key] = {'id': key, 'name': trade, 'code': trade.lower().replace(' ', '-'), 'parent_id': '', 'trade': trade}
    return rows


def _seed_rows(trade_ids):
    """{id: cost code row} of the standard codes of General and these catalog trades, in that order."""
    import trade_catalog
    rows = {}
    for trade_id in ['general', *[t for t in trade_ids if t != 'general']]:
        for code, name in trade_catalog.COST_CODES.get(trade_id, ()):
            key = hashlib.sha256(f'cost-code:{trade_id}:{code}'.encode()).hexdigest()[:12]
            rows[key] = {'id': key, 'name': name, 'code': code, 'parent_id': '', 'trade': trade_catalog.label_for(trade_id)}
    return rows


def _every_seed_row():
    import trade_catalog
    return {**_legacy_seed_rows(), **_seed_rows(list(trade_catalog.COST_CODES))}


def company_trade_ids():
    """The catalog trades the company picked (company setup / Settings), [] when none."""
    import settings
    import trade_catalog
    saved = settings.saved_value('trades_in_scope')
    return trade_catalog.company_trade_ids(saved if isinstance(saved, list) else [])


def _empty():
    result = {kind: {} for kind in KINDS}
    try:
        trades = company_trade_ids()
    except Exception:  # noqa: BLE001 - an unreadable settings file seeds General's codes only
        trades = []
    result['cost_codes'] = _seed_rows(trades)
    return result


def load():
    if not _path().exists():
        return _empty()
    try:
        data = json.loads(_path().read_text())
        if not isinstance(data, dict) or any(not isinstance(data.get(k), dict) for k in KINDS):
            raise ValueError
        return data
    except (OSError, ValueError):
        raise lib.LibraryError(503, 'costbook could not be read; restore it before making changes')


# ── a submitted bid keeps the library it was priced with ────────────────────────────
# The library is company-wide and read live, so an admin's rate edit reprices every open
# project — intended while a bid is being built. A SUBMITTED bid (pipeline.bid_is_locked)
# went out at a stated total and must not move: its library is copied beside the project
# when it is submitted (or, for a bid locked before this existed, the first time it is
# priced) and that copy prices it from then on. Resubmitting refreshes the copy.
_FROZEN_NAME = 'costbook.frozen.json'


def _frozen_path(project_id):
    import store
    if not store.is_safe_id(project_id):
        return None
    folder = store.PROJECTS_DIR / project_id
    return folder / _FROZEN_NAME if folder.is_dir() else None


def _valid_book(data):
    return isinstance(data, dict) and all(isinstance(data.get(k), dict) for k in KINDS)


def freeze_for_project(project_id, *, refresh=False):
    """Copy the current library beside a submitted project. Keeps an existing copy unless
    `refresh` (a new submission). Never freezes an unreadable library."""
    path = _frozen_path(project_id)
    if path is None or (path.exists() and not refresh):
        return
    try:
        book = load()
    except lib.LibraryError:
        return
    lib._write_json(path, book)


def _has_ledger_freeze(project_id):
    import store
    if not store.is_safe_id(project_id):
        return False
    folder = store.PROJECTS_DIR / project_id / 'bids'
    return folder.is_dir() and any(p.stem.isdigit() for p in folder.glob('*.json'))


def for_project(project_id, record):
    """The library `project_id` prices with: the live one, or its frozen copy once locked."""
    from modules.estimator_guide.pipeline import bid_is_locked
    if not bid_is_locked(record) or _has_ledger_freeze(project_id):
        # With a saved bid (bid_freeze.py) the ledger owns the submitted dollars: live pricing,
        # `?live=1` and Reprice read the CURRENT library, so there is one freeze, not two.
        return load_for_pricing()
    path = _frozen_path(project_id)
    if path is not None and path.exists():
        try:
            data = json.loads(path.read_text())
            if _valid_book(data):
                return with_hour_rates(data)   # the frozen library's own wages price its hour-rated items
        except (OSError, ValueError):
            pass
        log.warning('frozen costbook for project %s is unreadable; pricing it with the live library', project_id)
        # Not the library the bid was submitted with: price for viewing, but say so
        # and refuse to freeze or reprice from it (bid_freeze.write).
        return {**load_for_pricing(), 'library_unavailable': 'frozen_copy_unreadable'}
    freeze_for_project(project_id)
    return load_for_pricing()


def load_for_pricing():
    """The library for READING prices. An unreadable costbook.json must not take every
    project's estimate down with a 503: it is logged and priced as an empty library (lines
    fall through to the feed / Materials / unpriced). Writes keep using load(), which
    refuses to build on a corrupt file."""
    try:
        return without_unconfirmed_zero(with_hour_rates(load()))
    except lib.LibraryError:
        log.error('costbook.json could not be read; pricing with an empty cost library until it is restored')
        # Flagged so the estimate says it is incomplete and no bid is frozen from it.
        return {**_empty(), 'library_unavailable': 'unreadable'}


def revision(book=None):
    return hashlib.sha256(json.dumps(book if book is not None else load(), sort_keys=True).encode()).hexdigest()


def _supersede_grid_source(record):
    if record.get('grid_source_root'):
        source_id = lib.check_id(record['grid_source_root'], allow_builtin=False)
        source_path = lib.root() / 'costbook_imports' / source_id / 'preview.json'
        source = json.loads(source_path.read_text())
        source['superseded_by'] = record['preview_id']
        lib._write_json(source_path, source)


def _recover_pending_commit():
    """Reconcile a killed writer before another writer advances the library.

    A single pointer avoids scanning retained imports. Runs under the cross-process
    lock. It never re-applies rows; unknown/corrupt state requires explicit review.
    """
    marker = lib.root() / '.costbook.pending.json'
    if not marker.exists():
        return
    try:
        pending = json.loads(marker.read_text())
        preview_id = lib.check_id(pending['preview_id'], allow_builtin=False)
        path = lib.root() / 'costbook_imports' / preview_id / 'preview.json'
        record = json.loads(path.read_text())
        if any(record.get(key) != pending[key] for key in ('preview_id', 'revision', 'candidate_revision')):
            raise ValueError('inconsistent pending import')
        if any(not isinstance(pending[key], str) or not re.fullmatch('[0-9a-f]{64}', pending[key]) for key in ('revision', 'candidate_revision')):
            raise ValueError('invalid pending revision')
        current = revision()
        if current == pending['candidate_revision']:
            if not record.get('commit_started_at') and not record.get('committed_at') and current != pending['revision']:
                raise ValueError('data changed before the prepared record was written')
            if not record.get('committed_at'):
                record.update(committed_at=lib._now(), recovered_commit=True)
                lib._write_json(path, record)
            _supersede_grid_source(record)
        elif current == pending['revision']:
            if record.get('committed_at'):
                raise ValueError('receipt exists without its committed data')
            # The worker died before replacing the book. Do not let a later
            # coincidentally identical write be mistaken for this operation.
            record.pop('commit_started_at', None)
            record.setdefault('aborted_before_write_at', lib._now())
            lib._write_json(path, record)
        else:
            raise ValueError('unexpected library revision')
        marker.unlink()
    except (OSError, ValueError, KeyError, TypeError, lib.LibraryError) as exc:
        raise lib.LibraryError(409, 'costbook recovery needs review before another write; the pending import was not replayed') from exc


def _text(value):
    # a line break inside a cell ("45° elbow\nnote: sold by the box") is a space, not nothing
    text = re.sub(r'[\t\r\n]+', ' ', str('' if value is None else value))
    return re.sub(r'[\x00-\x1f\x7f]', '', text).strip()[:200]


def _blank_cell(value):
    return value is None or (isinstance(value, str) and not value.strip())


# A field's name in the person's words: a refusal reads "Unit cost is too large", never "unit_cost must be a finite
# non-negative number" (live test 81: a huge Library price showed the raw server text).
_FIELD_WORDS = {'unit_cost': 'Unit cost', 'hours_per_unit': 'Labor hours per unit', 'suggested_waste': 'Waste',
                'burden_pct': 'Burden', 'rate_pct': 'Rate', 'units_per_hour': 'Units per hour',
                'hours_per_period': 'Hours per period', 'overtime_multiplier': 'Overtime multiplier'}
_MAX_NUMBER = 1e12


def _field_words(field: str) -> str:
    words = _FIELD_WORDS.get(field) or str(field).replace('_', ' ')
    return words[:1].upper() + words[1:]


def _number(value, field, default=0.0, positive=False):
    label = _field_words(field)
    if value in (None, ''):
        value = default
    # Validate notation before the legacy money parser can strip letters.
    if isinstance(value, bool):
        raise lib.LibraryError(422, f'{label} must be a number, not true or false')
    raw = str(value).strip()
    # Grouped thousands and decimal points are explicit. A decimal comma must
    # never become a value 100 times larger through punctuation stripping.
    if re.match(r'\$?\s*[-\u2212(]', raw):
        # a negative ("-2", "($2.00)") is refused for what it is, not as a punctuation problem
        raise lib.LibraryError(422, f'{label} must be 0 or more (got {raw})')
    # US dollars may be written "$4.25", "USD 4.25", "US$4.25" or "4.25 USD"; any other currency is refused by name
    # (the library is in dollars and never converts) rather than as a punctuation problem.
    raw = re.sub(r'^(?:usd|us\$)\s*(?=[\d.$])|(?<=\d)\s*usd$', '', raw, flags=re.I).strip()
    other = re.search(r'[\u20ac\u00a3\u00a5\u20b9]|\b(?:eur|gbp|cad|aud|mxn|jpy|chf)\b', raw, re.I)
    if other:
        raise lib.LibraryError(422, f'{label} is in {other.group(0).upper()}, not US dollars (got {raw}); convert it first')
    if not re.fullmatch(r'\$?\s*(?:\d{1,3}(?:,\d{3})+|\d+|\d*\.\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?\s*%?', raw):
        raise lib.LibraryError(422, f'{label} must use a decimal point and optional comma-separated thousands (got {raw})')
    if '%' in raw and field not in ('burden_pct', 'suggested_waste', 'rate_pct'):
        raise lib.LibraryError(422, f'{label} is a rate or a value, not a percentage')
    raw = raw.replace(',', '').replace('$', '').replace('%', '').strip()
    try:
        finite = float(raw)
        parsed = _to_price(raw)
    except (ValueError, TypeError, OverflowError):
        parsed = None
        finite = math.nan
    if not math.isfinite(finite) and not (finite > 0):
        raise lib.LibraryError(422, f'{label} must be a number (got {raw})')
    if finite > _MAX_NUMBER or not math.isfinite(finite):
        raise lib.LibraryError(422, f'{label} is too large (got {raw}): the most it can be is {_MAX_NUMBER:,.0f}')
    if finite < 0:
        raise lib.LibraryError(422, f'{label} must be 0 or more (got {raw})')
    if positive and finite <= 0:
        raise lib.LibraryError(422, f'{label} must be more than 0 (got {raw})')
    # _to_price handles currency punctuation, but must not change exponent values.
    return parsed if parsed is not None and parsed == finite else finite


def _list(value, field):
    if isinstance(value, str):
        if value.strip().startswith('['):
            try:
                value = json.loads(value)
            except ValueError:
                raise lib.LibraryError(422, f'{field} must be a list')
        else:
            value = [x.strip() for x in value.split(',') if x.strip()]
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 1000:
        raise lib.LibraryError(422, f'{field} must be a list of at most 1000 entries')
    return value


def normalize(kind, item_id, raw):
    _kind(kind)
    lib.check_id(item_id, allow_builtin=False)
    if not isinstance(raw, dict) or not _text(raw.get('name')):
        raise lib.LibraryError(422, 'a name is required')
    if kind == 'equipment':
        period = str(raw.get('period') or 'hour').strip().lower()
        period = {'hr': 'hour', 'hourly': 'hour', 'daily': 'day', 'wk': 'week', 'weekly': 'week', 'mo': 'month', 'monthly': 'month'}.get(period, period)
        raw = {**raw, 'period': period}
    row = {'id': item_id, 'name': _text(raw['name'])}
    for field in FIELDS[kind]:
        if field == 'name':
            continue
        if field in NUMBERS:
            if kind == 'items' and field in ('unit_cost', 'coverage', 'hours_per_unit') and raw.get(field) in (None, ''):
                row[field] = None
                continue
            default = 1 if field == 'overtime_multiplier' else 0
            if field == 'hours_per_period':
                default = {'hour': 1, 'day': 8, 'week': 40, 'month': 160}.get(raw.get('period', 'hour'), 1)
            row[field] = _number(raw.get(field), field, default,
                                 positive=field in ('units_per_hour', 'overtime_multiplier', 'hours_per_period'))
        elif field in ('members', 'equipment'):
            components = _list(raw.get(field), field)
            ref = 'labor_class_id' if field == 'members' else 'equipment_id'
            row[field] = []
            for component in components:
                if not isinstance(component, dict) or not component.get(ref):
                    raise lib.LibraryError(422, f'{field} entries need {ref} and count')
                row[field].append({ref: str(component[ref]), 'count': _number(component.get('count'), 'count', 1, positive=True)})
        elif field in ('aliases', 'categories'):
            row[field] = [_text(x) for x in _list(raw.get(field), field)]
        elif field == 'taxable':
            value = raw.get(field, True)
            if isinstance(value, str):
                value = value.strip().lower()
                if value.lower() not in ('true', 'false', 'yes', 'no', '1', '0', ''):
                    raise lib.LibraryError(422, 'taxable must be yes or no')
                value = value.lower() in ('true', 'yes', '1', '')
            if value not in (True, False, 0, 1):
                raise lib.LibraryError(422, 'taxable must be yes or no')
            row[field] = bool(value)
        else:
            row[field] = _text(raw.get(field))
    if kind == 'items':
        typed = row['category']
        row['category'] = normalize_cost_category(typed) or ('' if typed else 'material')
        row['unit'] = row['unit'].lower() or 'ea'
        if row['category'] not in CATEGORIES:
            raise lib.LibraryError(422, 'unknown cost category')
        if row['suggested_waste'] > 100:
            raise lib.LibraryError(422, 'suggested waste must be between 0 and 100 percent')
        if row.get('hours_per_unit') is not None and row['hours_per_unit'] < 0:
            raise lib.LibraryError(422, 'labor hours per unit cannot be negative')
        # A sample price from a setup starter kit (company_setup.py): labeled "sample" wherever it shows, and a
        # client document is blocked while an estimate still uses one (readiness.py "sample_prices"). Never imported
        # from a file (not an import field); only written here when stated, so no other row changes shape.
        if raw.get('sample') is True:
            row['sample'] = True
        for ref in HOUR_RATE_REFS:
            if _text(raw.get(ref)):
                row[ref] = _text(raw.get(ref))
        # Where a coverage came from (an approved manufacturer lookup: coverage_lookup / protected_actions): the URL, the
        # exact quote and the date. Kept only while it describes the coverage the row carries, so a coverage typed
        # over it never keeps a source it did not come from. Not an import column.
        source = coverage_source(raw.get('coverage_source'), row.get('coverage'))
        if source:
            row['coverage_source'] = source
        # The item's trade (trade_catalog id) and where its price came from (library_drop: the quote, invoice, old bid
        # or estimate, with the document's own date). Only written when stated, so no other row changes shape; a source
        # never outlives the price it describes (put / preview replace it when the number moves).
        trade = trade_id(raw.get('trade'))
        if trade:
            row['trade'] = trade
        # the item's own note from its price file ("Special order"): only written when stated (retest 7)
        note = _text(raw.get('notes'))[:300]
        if note:
            row['notes'] = note
        price_from = price_source(raw.get('source'))
        if price_from and row.get('unit_cost') is not None:
            row['source'] = price_from
    if kind == 'equipment':
        row['period'] = row['period'] or 'hour'
        if row['period'] not in ('hour', 'day', 'week', 'month'):
            raise lib.LibraryError(422, 'equipment period must be hour, day, week or month')
    if kind == 'productivity':
        from modules.estimator_guide.engines.takeoff import norm_unit
        row['unit'] = norm_unit(row['unit'])
    if kind == 'taxes':
        row['categories'] = [normalize_cost_category(c) or c for c in row['categories']] or ['material']
        row['basis'] = row['basis'] or 'sell'
        if row['basis'] not in ('cost', 'sell', 'cost_marked_up') or any(c not in CATEGORIES for c in row['categories']) or row['rate_pct'] > 100:
            raise lib.LibraryError(422, 'invalid tax basis, categories or rate')
    return row


def trade_id(value) -> str:
    """An item's trade as it is stored: the trade catalog's id for a trade it knows ("Doors", "doors" -> "doors"), else
    the typed words (at most 40 characters). The Library drop saves catalog ids; a typed or imported label is the same
    trade, so it is stored the same way and every reader finds it."""
    import trade_catalog
    text = _text(value)[:40]
    known = trade_catalog.find(text) if text else None
    return known.id if known is not None else text


def item_trade(item, book) -> str:
    """The trade an item belongs to, as one answer: its cost code's trade when that code names one (the Library's
    "Cost code and trade"), else the trade stored on the item (a Library drop sorts each row into a trade, with or
    without a cost code). A catalog id where the trade is a catalog trade, else the words; '' when neither says."""
    ref = (item or {}).get('cost_code')
    if ref:
        codes = (book or {}).get('cost_codes') or {}
        code = codes.get(ref) or next((c for c in codes.values() if ref and _text(c.get('code')).lower() == _text(ref).lower()), None)
        if code and _text(code.get('trade')):
            return trade_id(code['trade'])
    return trade_id((item or {}).get('trade'))


def resolve_references(book):
    indexes = {}
    for kind, rows in book.items():
        index = {}
        for row in rows.values():
            for value in (row['id'], row.get('code'), row['name']):
                if not value:
                    continue
                key = str(value).strip().lower()
                index[key] = row['id'] if key not in index or index[key] == row['id'] else None
        indexes[kind] = index
    def resolve(kind, value):
        if value in book[kind]:
            return value
        return indexes[kind].get(str(value).strip().lower()) or value
    for row in book['cost_codes'].values():
        if row.get('parent_id'):
            row['parent_id'] = resolve('cost_codes', row['parent_id'])
    for row in book['crews'].values():
        for field, kind, ref in (('members', 'labor_classes', 'labor_class_id'), ('equipment', 'equipment', 'equipment_id')):
            for component in row[field]:
                component[ref] = resolve(kind, component[ref])
    for row in book['productivity'].values():
        row['crew_id'] = resolve('crews', row['crew_id'])
    for kind in ('items', 'equipment'):
        for row in book[kind].values():
            if row.get('cost_code'):
                row['cost_code'] = resolve('cost_codes', row['cost_code'])


def validate_references(book):
    for row in book['cost_codes'].values():
        seen = {row['id']}
        parent = row.get('parent_id')
        while parent:
            if parent in seen or parent not in book['cost_codes']:
                raise lib.LibraryError(422, 'cost code parents must exist and form a tree')
            seen.add(parent)
            parent = book['cost_codes'][parent].get('parent_id')
    for row in book['crews'].values():
        if not row['members']:
            raise lib.LibraryError(422, 'a crew needs at least one labor member')
        for field, target, ref in (('members', 'labor_classes', 'labor_class_id'), ('equipment', 'equipment', 'equipment_id')):
            if any(c[ref] not in book[target] for c in row[field]):
                raise lib.LibraryError(422, f'crew {field} reference an unknown rate')
    for row in book['productivity'].values():
        if not row['labor_label'] or row['crew_id'] not in book['crews']:
            raise lib.LibraryError(422, 'productivity needs a labor label and an existing crew')
    for kind in ('items', 'equipment'):
        for row in book[kind].values():
            if row.get('cost_code') and row['cost_code'] not in book['cost_codes'] and not any(c['code'] == row['cost_code'] for c in book['cost_codes'].values()):
                raise lib.LibraryError(422, 'cost code does not exist')


PRICE_FIELDS = {'items': 'unit_cost', 'labor_classes': 'base_wage', 'equipment': 'rate'}


def stamp_price(kind, row, previous):
    """When this row's price last changed (audit #69: the costbook says how old a price is). A new row, or one whose
    price moved, is stamped now; otherwise it keeps the stamp it had. Rows without a price field are unchanged."""
    field = PRICE_FIELDS.get(kind)
    if not field:
        return row
    if previous is None or previous.get(field) != row.get(field):
        row['price_updated_at'] = lib._now()
    elif previous.get('price_updated_at'):
        row['price_updated_at'] = previous['price_updated_at']
    return row


BULK_KINDS = {'items': 'unit_cost', 'labor_classes': 'base_wage', 'equipment': 'rate'}


def bulk_adjust(kind, pct, *, category='', ids=None, apply=False, by='', all_rows=False):
    """Raise or lower the prices of one kind (one cost category, the listed rows, or every row) by a percentage —
    escalation in one step instead of a row-by-row edit (audit #69). Returns the preview (each row's price before
    and after, rounded to the cent); with apply=True it writes them and stamps their dates. Unpriced rows are left
    alone. A rate change reprices open estimates the next time they price; a submitted bid keeps its frozen copy.

    The scope is always stated (QA 2026-11-30: a selection whose scope matched nothing sent ``ids: []`` and repriced the
    whole library): a list of ``ids`` means exactly those rows, so an empty list changes nothing; ``category`` alone
    means that category; the whole library needs ``all_rows=True``. No scope at all is refused."""
    field = BULK_KINDS.get(kind)
    if not field:
        raise lib.LibraryError(400, 'bulk updates cover cost items, labor classes and equipment')
    try:
        pct = float(pct)
    except (TypeError, ValueError):
        raise lib.LibraryError(400, 'the change must be a percentage')
    if not math.isfinite(pct) or pct <= -100 or pct > 1000:
        raise lib.LibraryError(400, 'the change must be between -99.99% and 1000%')
    if ids is not None and not isinstance(ids, (list, tuple, set)):
        raise lib.LibraryError(400, 'ids must be a list of row ids')
    if ids is None and not category and not all_rows:
        raise lib.LibraryError(400, 'say which prices to change: the rows (ids), a category, or all: true for every row')
    wanted = None if ids is None else {str(i) for i in ids}
    with _LOCK:
        book = load()
        rows = []
        for row in book[kind].values():
            if row.get(field) in (None, ''):
                continue
            if category and kind == 'items' and row.get('category') != category:
                continue
            if wanted is not None and row['id'] not in wanted:
                continue   # an empty list matches nothing: never "every row"
            after = round(float(row[field]) * (1 + pct / 100), 2)
            rows.append({'id': row['id'], 'name': row['name'], 'category': row.get('category', ''),
                         'unit': row.get('unit') or row.get('period') or '', 'before': row[field], 'after': after})
        if apply and rows:
            for change in rows:
                previous = book[kind][change['id']]
                book[kind][change['id']] = stamp_price(kind, {**previous, field: change['after']}, previous)
            resolve_references(book)
            validate_references(book)
            lib._write_json(_path(), book)
            import costbook_review as review_mod
            for change in rows:
                review_mod.record(kind, {'id': change['id'], 'name': change['name'], field: change['before']},
                                  {'id': change['id'], 'name': change['name'], field: change['after']},
                                  source=f'bulk {pct:+g}%', by=by)
            review_mod.clear_sample([c['id'] for c in rows])
            if kind == 'items':
                review_mod.price_changed([c['id'] for c in rows])
    return {'kind': kind, 'field': field, 'pct': pct, 'category': category, 'rows': rows, 'applied': bool(apply and rows)}


_SOURCE_TEXT = {'source_url': 500, 'quote': 1000, 'retrieved_at': 40, 'manufacturer': 80, 'product': 160, 'per_unit': 20,
                'per': 60, 'title': 300, 'measure': 4}


def coverage_source(raw, coverage):
    """A price-list item's coverage source, or None: an https URL and a quote, for exactly the coverage it carries."""
    if not isinstance(raw, dict) or coverage in (None, '') or not isinstance(raw.get('coverage'), (int, float)):
        return None
    try:
        if abs(float(raw['coverage']) - float(coverage)) > 1e-9:
            return None
    except (TypeError, ValueError):
        return None
    url = str(raw.get('source_url') or '')
    if not url.startswith('https://') or not str(raw.get('quote') or '').strip():
        return None
    out = {k: ' '.join(str(raw[k]).split())[:n] for k, n in _SOURCE_TEXT.items() if raw.get(k) not in (None, '')}
    out['coverage'] = float(raw['coverage'])
    if isinstance(raw.get('conditions'), dict):
        out['conditions'] = {str(k)[:40]: str(v)[:120] for k, v in list(raw['conditions'].items())[:8]}
    rng = raw.get('range')
    if isinstance(rng, list) and len(rng) == 2 and all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in rng):
        out['range'] = [float(v) for v in rng]
    return out


SOURCE_KINDS = ('list', 'quote', 'invoice', 'bid', 'accounting', 'catalog', 'estimate', 'crew', 'pack', 'manual')
_ISO_DAY = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def price_source(raw):
    """Where a price came from, or None: {kind, label, vendor, ref, as_of, valid_until, doc}. `as_of` is the date on the
    document (a quote's date, an invoice's date), not the day it was imported; `valid_until` a quote's expiry."""
    if not isinstance(raw, dict) or raw.get('kind') not in SOURCE_KINDS:
        return None
    out = {'kind': raw['kind']}
    for key, limit in (('label', 160), ('vendor', 120), ('ref', 60), ('doc', 200)):
        text = ' '.join(str(raw.get(key) or '').split())[:limit]
        text = re.sub(r'[\x00-\x1f\x7f]', '', text)
        if text:
            out[key] = text
    for key in ('as_of', 'valid_until'):
        day = str(raw.get(key) or '')[:10]
        if _ISO_DAY.match(day):
            try:
                date.fromisoformat(day)
                out[key] = day
            except ValueError:
                pass
    return out


def typed_source(label='Typed in the Library'):
    return {'kind': 'manual', 'label': label, 'as_of': date.today().isoformat()}


def put(kind, item_id, raw, *, by=''):
    import costbook_review as review_mod
    row = normalize(kind, item_id, raw)
    with _LOCK:
        book = load()
        previous = book[kind].get(item_id)
        if kind == 'items' and previous is not None and previous.get('sample'):
            # An editor that does not know the flag keeps it while the sample price stands; a new price typed over it
            # (or sample: false) makes it the company's own.
            if 'sample' not in raw:
                row['sample'] = True
            if previous.get('unit_cost') != row.get('unit_cost') or raw.get('sample') is False:
                row.pop('sample', None)
        if kind == 'items' and previous is not None and previous.get('unit_cost') != row.get('unit_cost') \
                and row.get('unit_cost') is not None and row.get('source') == previous.get('source'):
            row['source'] = typed_source()   # a price typed over a quote's is no longer the quote's
        book[kind][item_id] = row = stamp_price(kind, row, previous)
        if len(book[kind]) > MAX_ROWS:
            raise lib.LibraryError(422, 'costbook kinds are limited to 20000 rows')
        resolve_references(book)
        if kind == 'items' and row.get('cost_code'):
            # a cost code that names a trade is the item's trade: the stored trade agrees with it, so a cost code picked
            # in the inspector never leaves the drop's old trade behind
            trade = item_trade(row, book)
            if trade and trade != row.get('trade'):
                row['trade'] = trade
        validate_references(book)
        lib._write_json(_path(), book)
        review_mod.record(kind, previous, row, source='edit', by=by)
        if previous is not None and PRICE_FIELDS.get(kind) and previous.get(PRICE_FIELDS[kind]) != row.get(PRICE_FIELDS[kind]):
            review_mod.clear_sample([item_id])
            if kind == 'items':
                review_mod.price_changed([item_id])
    return row


def set_sample_flag(ids, on):
    """The one sample mark: a cost item's own `sample` flag (company_setup starter kits, readiness, price lines).
    The Library's "sample" tag (costbook_review.set_tags) writes through here, so both always agree."""
    ids = [i for i in (ids or []) if isinstance(i, str)]
    if not ids:
        return 0
    changed = 0
    with _LOCK:
        book = load()
        for item_id in ids:
            row = book['items'].get(item_id)
            if row is None or bool(row.get('sample')) == bool(on):
                continue
            if on:
                row['sample'] = True
            else:
                row.pop('sample', None)
            changed += 1
        if changed:
            lib._write_json(_path(), book)
    return changed


def delete(kind, item_id, *, by=''):
    import costbook_review as review_mod
    _kind(kind)
    lib.check_id(item_id, allow_builtin=False)
    with _LOCK:
        book = load()
        if item_id not in book[kind]:
            raise lib.LibraryError(404, 'costbook item not found')
        previous = book[kind].pop(item_id)
        resolve_references(book)
        validate_references(book)
        lib._write_json(_path(), book)
        review_mod.record(kind, previous, None, source='edit', by=by)


def _digits(code):
    return re.sub(r'\D+', '', str(code or ''))


_COST_CODE_VALUE = re.compile(r'"cost_code"\s*:\s*"((?:[^"\\]|\\.)*)"')
_OVERRIDES = re.compile(r'"cost_code_overrides"\s*:\s*')


def _codes_in_use(book):
    """Every cost code value something refers to: the library's items, equipment and code parents, and every project's
    estimate (its line overrides, subcontract quotes, build-up rows, saved decisions). Read from the project files and,
    on a shared workspace, from each project's model."""
    used = set()
    for kind in ('items', 'equipment'):
        used.update(str(r.get('cost_code')) for r in book[kind].values() if r.get('cost_code'))
    used.update(str(r.get('parent_id')) for r in book['cost_codes'].values() if r.get('parent_id'))

    def scan(text):
        used.update(m.group(1) for m in _COST_CODE_VALUE.finditer(text))
        for m in _OVERRIDES.finditer(text):
            try:
                overrides, _ = json.JSONDecoder().raw_decode(text, m.end())
            except ValueError:
                continue
            if isinstance(overrides, dict):
                used.update(str(v) for v in overrides.values() if v)

    import store
    root = store.PROJECTS_DIR
    if root.is_dir():
        for folder in root.iterdir():
            if not folder.is_dir():
                continue
            for path in [*folder.glob('*.json'), *folder.glob('*.jsonl'), *(folder / 'takeoff_canvas').glob('*.json')]:
                try:
                    scan(path.read_text(errors='ignore'))
                except OSError:
                    continue
    from collab.config import enabled
    if enabled():
        from modules.estimator_guide.pipeline import load_model
        for project in store.list_projects():
            pid = project.get('id') or project.get('project_id')
            try:
                model = load_model(pid) if pid else None
            except Exception as exc:  # noqa: BLE001 - an unreadable project: remove nothing
                raise lib.LibraryError(409, 'a project could not be read; cost codes were left as they are') from exc
            if model is not None:
                scan(model.model_dump_json())
            scan(json.dumps(project, default=str))
    return used


def _write_marker(trades):
    try:
        lib._write_json(lib.root() / _MARKER, {'trades': list(trades)})
    except OSError:
        log.warning('cost code seed marker not written', exc_info=True)


def _marker_trades():
    try:
        data = json.loads((lib.root() / _MARKER).read_text())
    except (OSError, ValueError):
        return None
    return data.get('trades') if isinstance(data, dict) else None


def sync_trade_cost_codes():
    """Make the library's standard cost codes follow the company's trades. Adds the standard codes of a picked trade
    the library does not have (matched by code number, so a code the company keyed in itself is not doubled), and
    removes a standard code of a trade it no longer picks (and each code of the old fixed seed) only while it is
    exactly as seeded and nothing uses it: a code the company created or edited, or one an item, a project line or
    another code refers to, stays. Returns {'added': [codes], 'removed': [codes]}."""
    trades = company_trade_ids()
    added, removed = [], []
    with _LOCK:
        if not _path().exists():
            _write_marker(trades)   # nothing written yet: load() seeds the current trades' codes itself
            return {'added': added, 'removed': removed}
        book = load()
        wanted = _seed_rows(trades)
        seeds = _every_seed_row()
        stale = [cid for cid, row in book['cost_codes'].items()
                 if cid not in wanted and cid in seeds and {f: row.get(f, '') for f in _CODE_FIELDS} == seeds[cid]]
        if stale:
            used = {v.strip().lower() for v in _codes_in_use(book)}
            for cid in stale:
                row = book['cost_codes'][cid]
                if any(v and str(v).strip().lower() in used for v in (cid, row.get('code'), row.get('name'))):
                    continue
                removed.append(row.get('code') or row.get('name'))
                del book['cost_codes'][cid]
        have = {_digits(row.get('code')) for row in book['cost_codes'].values()} - {''}
        for cid, row in wanted.items():
            if cid in book['cost_codes'] or _digits(row['code']) in have:
                continue
            book['cost_codes'][cid] = dict(row)
            added.append(row['code'])
        if added or removed:
            resolve_references(book)
            validate_references(book)
            lib._write_json(_path(), book)
        _write_marker(trades)
    if added or removed:
        log.info('cost codes follow the company trades %s: added %s, removed %s', trades, added, removed)
    return {'added': added, 'removed': removed}


def ensure_trade_cost_codes():
    """sync_trade_cost_codes once per change of the company's trades (a library written before codes followed the
    trades, or trades saved by a path that did not sync). One small file read when nothing changed; never fails a read."""
    try:
        if _path().exists() and _marker_trades() != company_trade_ids():
            sync_trade_cost_codes()
    except Exception:  # noqa: BLE001 - the library still reads; the codes follow on the next read
        log.warning('cost codes could not follow the company trades', exc_info=True)


def loaded_rate(labor_class):
    return labor_class['base_wage'] * (1 + labor_class['burden_pct'] / 100) * labor_class['overtime_multiplier'] + labor_class['fringe']


def round_cents_js(value) -> float:
    """Dollars to the cent exactly as the page rounds them (``Math.round(v * 100) / 100``: half up on the float the page
    holds), so a rate the server offers reads as Settings › Company › Labor rates shows it ($66.625 is $66.63 there, and
    Python's round() gave $66.62)."""
    v = float(value) * 100
    r = math.floor(v)
    return (r + 1 if v - r >= 0.5 else r) / 100


def shown_loaded_rate(labor_class) -> float:
    """The loaded hourly rate as Settings › Company › Labor rates shows it (frontend lib/setupModel.js loadedRate, the
    same arithmetic in the same order, then round_cents_js): wage x (1 + burden) x overtime + fringe, a missing, negative or
    unreadable part as 0 and an overtime of 0 or less as 1. backend/tests/test_worker_rate_rounding.py holds the two equal."""
    def num(v):
        try:
            n = float(v)
        except (TypeError, ValueError):
            return 0.0
        return n if math.isfinite(n) and n > 0 else 0.0
    c = labor_class or {}
    try:
        ot = float(c.get('overtime_multiplier'))
    except (TypeError, ValueError):
        ot = 0.0
    ot = ot if math.isfinite(ot) and ot > 0 else 1.0
    return round_cents_js(num(c.get('base_wage')) * (1 + num(c.get('burden_pct')) / 100) * ot + num(c.get('fringe')))


def crew_rate(crew, book):
    return sum(loaded_rate(book['labor_classes'][c['labor_class_id']]) * c['count'] for c in crew['members']) + sum(
        book['equipment'][c['equipment_id']]['rate'] / book['equipment'][c['equipment_id']]['hours_per_period'] * c['count'] for c in crew['equipment'])


def summary():
    ensure_trade_cost_codes()
    book = load()
    result = {kind: list(rows.values()) for kind, rows in book.items()}
    result['labor_classes'] = [{**r, 'loaded_rate': loaded_rate(r)} for r in result['labor_classes']]
    result['crews'] = [{**r, 'hourly_rate': crew_rate(r, book)} for r in result['crews']]
    # a labor item priced from hours shows its derived rate beside the stored row (the row itself stays unpriced)
    result['items'] = [{**r, 'hour_rate': rate} if (rate := hour_rate(r, book)) is not None else r for r in result['items']]
    # the item's trade as the Library shows it (its cost code's trade, else the trade stored on it): one answer for the
    # inspector's "Cost code and trade", the Trade column and its facet (a dropped door read "None" with trade "doors")
    import trade_catalog
    result['items'] = [{**r, 'trade_label': trade_catalog.label_for(t)} if (t := item_trade(r, book)) else r for r in result['items']]
    import legacy_spreadsheets
    import costbook_imports
    formats = ['.csv', '.tsv', '.txt', '.json', '.xlsx', '.pdf', *costbook_imports.IMAGE_SUFFIXES]
    if legacy_spreadsheets.enabled():
        formats.extend(legacy_spreadsheets.FORMATS)
    import costbook_grid
    import costbook_review
    marks = costbook_review.tags()
    # tags ride beside the rows ("sample" marks a starter price): the stored rows stay exactly as saved
    item_tags = {i: list(t) for i, t in marks.items() if i in book['items']}
    for i, row in book['items'].items():   # a starter-kit sample (row flag) shows as the Library's "sample" tag
        if row.get('sample') and 'sample' not in item_tags.get(i, []):
            item_tags[i] = [*item_tags.get(i, []), 'sample']
    rev = revision(book)
    # the company's setup labor rate ({id, name, rate} or None): offered on a labor twin that waits for a rate, never
    # applied by itself (founder rule 2026-11-30, readiness.setup_labor_rate)
    import readiness
    # several worker rates and no blended one: their average and each rate, to choose from (readiness.worker_labor_rates)
    return {**result, 'setup_labor_rate': readiness.setup_labor_rate(book), 'labor_rate_choices': readiness.worker_labor_rates(book), 'item_tags': item_tags, 'item_trades': item_trades(book, rev), 'revision': rev, 'fields': FIELDS,
            'import_fields': IMPORT_FIELDS,
            'import_formats': formats, 'grid_enabled': costbook_grid.enabled()}


_ITEM_TRADES: dict = {}


def item_trades(book, rev=None) -> dict:
    """{item id: trade} for every item whose trade is known: its own (the Library drop's), else its cost code's, else its
    name's words (library_sort.trade_for: "LVT" is flooring, "Galvanized ductwork" mechanical). Rides beside the rows like
    item_tags, so a condition's price picker offers its own trade's items (HVAC live test 2026-12-14: a duct condition
    offered LVT and FL-1). Read once per library revision: the words take ~0.1 ms an item."""
    rev = rev or revision(book)
    if _ITEM_TRADES.get('rev') != rev:
        import condition_library
        import library_sort
        out = {}
        for i, row in (book.get('items') or {}).items():
            trade = condition_library._item_trade(row, book) or library_sort.trade_for(row.get('name'), row.get('unit') or '')
            if trade:
                out[i] = condition_library.package_trade(trade)
        _ITEM_TRADES.clear()
        _ITEM_TRADES.update(rev=rev, trades=out)
    return dict(_ITEM_TRADES['trades'])


def _preview_rate(kind, row, book):
    """Derived rates in the review come from the same math that prices the bid."""
    if row is None:
        return None
    try:
        if kind == 'labor_classes':
            return {'value': loaded_rate(row), 'label': 'Loaded / hour'}
        if kind == 'crews':
            return {'value': crew_rate(row, book), 'label': 'Loaded / crew-hour'}
    except (KeyError, ZeroDivisionError):
        return None  # Invalid references already block commit in the row errors.
    return None



def _name_index(book, kind):
    """{lowercased name: [entries]} so a 5,000-row import looks each name up once instead of scanning the library."""
    index = {}
    for row in book[kind].values():
        index.setdefault(_text(row.get('name')).lower(), []).append(row)
    return index


def _id_for_name(book, kind, name, category=None, index=None, code=None):
    """An import row with no id column re-uses the id of the one existing entry of that
    name (typed in the UI or imported earlier). Minting a twin would make the name
    ambiguous and silently drop the price from every bid that matched it.

    A split material / labor row (SPLIT_COSTS) names its category: the material and the
    labor item share a name, so each re-uses the entry of that name AND category, and a
    new one never takes the id of another entry.

    A row with a code (`code`: the file maps a Code column and this row fills it) is matched
    by code before name: an entry of the same name that carries a DIFFERENT code is another
    product (another supplier's "Carpet tile 24x24"), so the row never takes it over and
    overwrites its code and price; it comes in as its own item (a code already in the library
    under another name is asked about in the review: library_duplicate). An entry of that
    name with no code, or the same code, is still this row's."""
    key = _text(name).lower()
    rows = index.get(key, ()) if index is not None else [r for r in book[kind].values() if _text(r.get('name')).lower() == key]
    code = _text(code).lower()
    if code:
        rows = [r for r in rows if _text(r.get('code')).lower() in ('', code)]
    same = [row['id'] for row in rows if category is None or row.get('category') == category]
    if len(same) == 1:
        return same[0]
    if len(same) > 1:
        raise lib.LibraryError(422, 'name matches multiple library entries; map an explicit ID')
    if category is None and not code:
        return hashlib.sha256((kind + ':' + key).encode()).hexdigest()[:12]
    seed = kind + ':' + key + ('' if category in (None, 'material') else ':' + category)
    minted = hashlib.sha256(seed.encode()).hexdigest()[:12]
    while minted in book[kind]:
        minted = hashlib.sha256((seed := seed + '+').encode()).hexdigest()[:12]
    return minted


def _hour_rated(raw):
    return not _blank_cell(raw.get('hours_per_unit')) and any(not _blank_cell(raw.get(ref)) for ref in HOUR_RATE_REFS)


def _resolve_rate_refs(n, raw, errors, book):
    """A price list names the labor class or crew ("Laborer"): that entry's id, or a row error when the library has
    none of that name (import the labor rates first). Never a guessed class."""
    for ref, kind, words in (('labor_class_id', 'labor_classes', 'labor class'), ('crew_id', 'crews', 'crew')):
        value = _text(raw.get(ref))
        if not value:
            continue
        if value in book[kind]:
            continue
        hits = [row['id'] for row in book[kind].values() if _text(row.get('name')).lower() == value.lower()]
        if len(hits) == 1:
            raw[ref] = hits[0]
        else:
            errors.append({'row': n, 'message': f"{words} {value!r} is {'ambiguous' if hits else 'not in your labor rates'}"
                                                f"{'' if hits else ' (import or add it first)'}"})
            raw[ref] = ''


def hour_rate(item, book):
    """The unit cost of a labor item priced from hours: hours per unit x the loaded rate per hour of its labor class
    (or crew). None when the item states its own price, or its class / crew is missing."""
    per = item.get('hours_per_unit')
    if item.get('unit_cost') is not None or per in (None, '') or item.get('category') != 'labor':
        return None
    try:
        cls = book['labor_classes'].get(item.get('labor_class_id') or '')
        crew = book['crews'].get(item.get('crew_id') or '')
        rate = loaded_rate(cls) if cls else crew_rate(crew, book) if crew else None
    except (KeyError, TypeError):
        return None
    return None if rate is None else round(float(per) * rate, 6)


def with_hour_rates(book):
    """The library as pricing reads it: every labor item priced from hours carries its derived unit cost."""
    items = None
    for key, row in (book.get('items') or {}).items():
        rate = hour_rate(row, book)
        if rate is not None:
            items = items if items is not None else dict(book['items'])
            items[key] = {**row, 'unit_cost': rate, 'rate_from_hours': True}
    return book if items is None else {**book, 'items': items}


def without_unconfirmed_zero(book):
    """The live library as pricing reads it: a $0 price nobody said is free is no price (coordinator check of e2c471656:
    a $0 Library item read "Priced" on the bid sheet and the estimate CSV). It prices a line as a blank price does
    (costbook_ref_unpriced: the line needs a price). An item marked "price confirmed" (an import's explicit 0, the
    Library's "It really is free": costbook_review.CONFIRMED_TAG) keeps its real $0.00. A submitted bid's frozen copy
    is not read through this: it keeps the numbers it was sent with."""
    import costbook_review
    marks = costbook_review.tags()
    items = None
    for key, row in (book.get('items') or {}).items():
        cost = row.get('unit_cost')
        if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost == 0 \
                and costbook_review.CONFIRMED_TAG not in marks.get(key, []):
            items = items if items is not None else dict(book['items'])
            items[key] = {**row, 'unit_cost': None}
    return book if items is None else {**book, 'items': items}


def _nonzero(value) -> bool:
    """A stated number that is not zero (0 install hours is no labor: concrete trade check, ready-mix at 0 h/cy)."""
    try:
        return float(value) != 0
    except (TypeError, ValueError):
        return True     # not a number: normalize reports it on the row


def _split_costs(n, raw, detected, errors, book):
    """One price-list row with Material / Labor cost columns -> its material and labor items ([(raw, category)]).
    A blank or 0 cell means none of it (a labor-only removal, a material-only haul): it adds no new item, and it still
    reaches an item of that name and category already in the library (blank: unpriced, 0: free), so a price the list
    no longer states never survives the import."""
    _resolve_rate_refs(n, raw, errors, book)
    if not any(field in detected for field in SPLIT_COSTS):
        return [(raw, None)]
    if 'unit_cost' in detected or 'category' in detected:
        errors.append({'row': n, 'message': 'map either Material / Labor cost columns or a Unit cost (and Category) '
                                            'column, not both'})
        return []
    parts = []
    for field, category in SPLIT_COSTS.items():
        value = raw.get(field)
        part = {k: v for k, v in raw.items() if k not in SPLIT_COSTS}
        part.update(category=category, unit_cost=None if _blank_cell(value) else value)
        if category == 'labor':
            part.pop('suggested_waste', None)   # waste orders material; labor installs the net quantity
            if _blank_cell(value) and _hour_rated(part):
                parts.append((part, category))   # no labor price: hours x the class's loaded rate prices it
                continue
        else:
            part.pop('hours_per_unit', None)    # install hours are the labor item's, never the material's
            for ref in HOUR_RATE_REFS:
                part.pop(ref, None)
            if part.get('id') not in (None, ''):
                part['id'] = hashlib.sha256(f"items:{part['id']}:labor".encode()).hexdigest()[:12]
        try:
            none = _blank_cell(value) or float(value) == 0
        except (TypeError, ValueError):
            none = False   # not a number: normalize reports it on this row
        # stated install hours are the labor item's even with no labor price (it stays unpriced, never dropped)
        hours = category == 'labor' and not _blank_cell(part.get('hours_per_unit')) and _nonzero(part.get('hours_per_unit'))
        if none and not hours and not (part['id'] in book['items'] if part.get('id') not in (None, '') else any(
                _text(row.get('name')).lower() == _text(part.get('name')).lower() and row.get('category') == category
                for row in book['items'].values())):
            continue
        parts.append((part, category))
    if not parts:
        errors.append({'row': n, 'message': 'the row has neither a material nor a labor cost'})
    return parts


# ── what a price list holds besides its rows ──────────────────────────────────────────────────────────────────────
_TOTAL_LINE = re.compile(r'^\s*(sub[\s-]*totals?|grand\s+totals?|totals?|sum)\b|\b(sub[\s-]*total|grand\s+total|'
                         r'quote\s+total|order\s+total|total\s+(material|labor|price|cost|amount|due))\b', re.I)
_PRICE_FIELDS = ('unit_cost', 'material_cost', 'labor_cost', 'base_wage', 'day_rate', 'rate', 'rate_pct', 'units_per_hour')
_PRICED_TEXT = re.compile(r'^\s*\$?\s*((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)\s*(?:usd)?\s*'
                          r'(?:(?:/|per|an?|each|ea\.?)\s*)*([a-z][a-z0-9. ]{0,11}?)?\s*\.?\s*$', re.I)


_EXPONENT = re.compile(r'^\s*\$?\s*(?:\d+(?:\.\d*)?|\.\d+)e[+-]?\d+\s*$', re.I)
_COMMA_DECIMAL = re.compile(r'^\s*\$?\s*(?:\d{1,3}(?:\.\d{3})+|\d+),\d{1,2}\s*(?:%|[a-z/ ]{0,12})?\s*$', re.I)
_THOUSANDS_COMMA = re.compile(r'\d,\d{3}(?!\d)')


def decimal_comma_columns(rows, headers, detected):
    """Columns of a number field written with decimal commas ("12,5", "1.234,50"), read as decimal points only when
    the whole column is written that way: every non-blank text value is d,dd or d.ddd,dd and none has a thousands comma
    ("12,500" could be either and is never guessed). A mixed column keeps the usual check, which asks."""
    import costbook_imports as imports
    out = set()
    for field, column in detected.items():
        if field not in NUMBERS or column not in headers:
            continue
        index = headers.index(column)
        values = [cells[index] for _, cells in rows if index < len(cells) and isinstance(cells[index], str)
                  and cells[index] is not imports.MISSING and cells[index].strip()]
        if values and all(_COMMA_DECIMAL.match(v) and not _THOUSANDS_COMMA.search(v) for v in values):
            out.add(index)
    return out


def _comma_to_point(value):
    """"1.234,50" → "1234.50", "$12,5 /SF" → "$12.5 /SF" (the unit stays for the price-with-unit reading)."""
    m = re.match(r'^(\s*\$?\s*)((?:\d{1,3}(?:\.\d{3})+|\d+),\d{1,2})(.*)$', value)
    if not m:
        return value
    return m.group(1) + m.group(2).replace('.', '').replace(',', '.') + m.group(3)


def _row_role(cells, headers, detected, document=False):
    """Why a row of a price list is not a cost entry (None when it is one): a subtotal or total line, or a section
    heading / note (one cell of text in a table of three or more columns, with no price and no code). The review
    lists every such row; the person can still import it."""
    import costbook_imports as imports
    def cell(field):
        if field not in detected:
            return None
        value = cells[headers.index(detected[field])]
        return None if value is imports.MISSING or _blank_cell(value) else value
    filled = [v for v in cells if v is not imports.MISSING and not _blank_cell(v)]
    if not filled:
        return None
    texts = [str(v).strip() for v in filled if isinstance(v, str) and _as_number(v) is None]
    if cell('code') is None and cell('unit') is None and any(_TOTAL_LINE.match(t) for t in texts):
        return 'a subtotal or total line'
    priced = any(cell(f) is not None for f in _PRICE_FIELDS)
    if len(headers) >= 3 and len(filled) == 1 and not priced:
        return 'a section heading or note'
    # a printed or pasted page: a line with no price, unit or code is the quote's own text (terms, a greeting)
    code = cell('code')
    if document and not priced and cell('unit') is None and (code is None or ' ' in str(code).strip()):
        return 'a line of text with no price'
    return None


def _price_with_unit(value):
    """(number text, unit) of a price cell that carries its unit ("$6.10 per SF", "1,480.00/day", "$4.85 /sf"), or
    (None, '') for a plain number or anything else (normalize reports a value that is no number)."""
    if not isinstance(value, str) or not value.strip():
        return None, ''
    from modules.estimator_guide.engines.takeoff import norm_unit
    if _EXPONENT.match(value):
        return None, ''   # "1e9" is a number written in powers of ten, never "$1 per E9" (W13)
    m = _PRICED_TEXT.match(value.strip())
    if not m:
        return None, ''
    number, unit = m.group(1), (m.group(2) or '').strip(' .').lower()
    if not unit and re.search(r'\b(ea|each)\b\.?\s*$', value, re.I):
        unit = 'ea'
    if not unit and not re.search(r'[$a-z]', value, re.I):
        return None, ''   # a plain "12.50" or "1,234.50": the ordinary parser keeps it
    if unit in ('hr', 'hrs', 'hour', 'hours', 'h'):
        unit = 'hr'
    elif unit in ('day', 'days', 'dy', 'crew day', 'crew-day'):
        unit = 'day'
    elif unit:
        unit = norm_unit(unit)
    return number, unit


def _header_unit(detected):
    """The unit a price column names in its header when the sheet has no unit column ("Net Price ($/SF)", "Labor $ per
    LF"). A header that says only "$/Unit" names none."""
    from costbook_imports import UNIT_WORDS
    from modules.estimator_guide.engines.takeoff import norm_unit
    for field in ('unit_cost', 'material_cost', 'labor_cost'):
        header = detected.get(field)
        m = re.search(r'(?:/|\bper\s+)\s*([a-z]{1,6})\b', str(header or ''), re.I)
        if m and m.group(1).lower() in UNIT_WORDS and m.group(1).lower() not in ('hr', 'hour', 'day'):
            return norm_unit(m.group(1))
    return ''


def _review_reader(review, n, category, raw, item_id, flags, price_unit, kind):
    """The review groups that come from reading the file itself, for any kind: a line with two prices, a scan read
    uncertainly, a price written with another unit, a crew-day rate. Applies the person's choice to raw in place;
    'skip' leaves the source row out, 'pending' stages nothing for it yet (its group waits for a choice)."""
    from modules.estimator_guide.engines.takeoff import norm_unit
    name, code = _text(raw.get('name')), _text(raw.get('code'))
    price_field = 'base_wage' if kind == 'labor_classes' else 'rate' if kind == 'equipment' else 'unit_cost'
    for flag in ('ambiguous_price', 'uncertain'):
        if not flags.get(flag):
            continue
        choice = review.add(flag, n, category, name=name or flags.get('text', ''), code=code, item_id=item_id,
                            value=_as_number(raw.get(price_field, raw.get('day_rate'))), note=flags[flag]) or {}
        if choice.get('action') == 'skip':
            return 'skip'
        if choice.get('action') == 'unpriced' and kind == 'items':
            raw['unit_cost'] = None
    if kind == 'items' and price_unit and not _blank_cell(raw.get('unit')) and norm_unit(str(raw['unit'])) != price_unit:
        choice = review.add('unit_conflict', n, category, name=name, code=code, item_id=item_id, value=str(raw['unit']),
                            suggestion=price_unit, note=f'the price says per {price_unit.upper()}') or {}
        if choice.get('action') == 'skip':
            return 'skip'
        if choice.get('action') == 'price_unit':
            raw['unit'] = price_unit
    if kind == 'labor_classes' and not _blank_cell(raw.get('day_rate')):
        if not _blank_cell(raw.get('base_wage')):
            raise LibraryError_(f'row {n}: map either a crew-day rate or an hourly wage, not both')
        day = _number(raw['day_rate'], 'day rate')
        hours = None if _blank_cell(raw.get('hours_per_day')) else _number(raw['hours_per_day'], 'hours per day', positive=True)
        choice = review.add('day_rate', n, None, name=name, item_id=item_id, value=day,
                            suggestion=round(day / hours, 2) if hours else None,
                            note=(f'{day:,.2f} a day ÷ {hours:g} h = {day / hours:,.2f} an hour' if hours
                                  else 'the file states no hours per day')) or {}
        action = choice.get('action')
        if action == 'skip':
            return 'skip'
        if action == 'set':
            hours = _number(choice.get('value'), 'hours per day', positive=True)
        if action in ('hourly', 'set') and not hours:
            raise LibraryError_('the file states no hours per day for this crew; choose "Set the hours per day"')
        if not hours:
            return 'pending'
        raw['base_wage'] = round(day / hours, 4)
        raw.setdefault('burden_pct', 0)
        raw.setdefault('fringe', 0)
    return None


def LibraryError_(message):
    return lib.LibraryError(422, message)


# ── the import review (costbook_review): what is flagged before a price list can commit ──────────────────────────────
def _as_number(value):
    if value is None or isinstance(value, bool) or (isinstance(value, str) and not value.strip()):
        return None
    try:
        number = float(str(value).replace('$', '').replace(',', '').strip())
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _entry_category(raw, category):
    return category or normalize_cost_category(raw.get('category')) or 'material'


def _review_context(entries, detected, from_percent, notes):
    """What the per-row checks compare against: the file's own prices (for totals), which columns are mapped, the
    unit spellings normalized (SF / sq ft / ft²) and the unmapped text of each row (notes such as "per SF labor")."""
    from modules.estimator_guide.engines.takeoff import norm_unit
    import costbook_review as review_mod
    prices, renamed = {}, {}
    for n, (raw, category) in entries:
        if not _blank_cell(raw.get('unit')) and isinstance(raw.get('unit'), str):
            spelled = raw['unit'].strip()
            unit = norm_unit(spelled.replace('²', '2').replace('³', '3'))
            if unit and unit != spelled.lower():
                renamed.setdefault((spelled, unit), []).append(n)
            raw['unit'] = unit or spelled
        value = _as_number(raw.get('unit_cost'))
        if value is not None:
            prices[(n, category or '')] = value
    by_category = {}
    for key, value in prices.items():
        by_category.setdefault(key[1], {})[key] = value
    outliers = set().union(*(review_mod.outliers(group) for group in by_category.values())) if by_category else set()
    # a $1 among labor prices of 0.85, 0.95 and 1.05 is a real price, not a stand-in: three or more other prices in the
    # same column within half to double of it
    in_line = set()
    for group in by_category.values():
        for key, value in group.items():
            if value in review_mod.PLACEHOLDER_NUMBERS:
                near = sum(1 for k, v in group.items() if k != key and v not in review_mod.PLACEHOLDER_NUMBERS
                           and value / 2 <= v <= value * 2)
                if near >= 3:
                    in_line.add(key)
    return {'detected': detected, 'from_percent': from_percent, 'notes': notes, 'outliers': outliers, 'in_line': in_line,
            'unit_mapped': 'unit' in detected, 'code_mapped': 'code' in detected,
            'any_code': any(not _blank_cell(raw.get('code')) for _, (raw, _) in entries),
            'units_normalized': [{'from': a, 'to': b, 'rows': rows[:50], 'count': len(rows)} for (a, b), rows in renamed.items()]}


def _review_duplicates(review, entries):
    """Rows of one file that share a code (and cost type): flagged as one group; skip keeps the first, update the last."""
    groups = {}
    for n, (raw, category) in entries:
        code = _text(raw.get('code')).lower()
        if code:
            groups.setdefault((code, _entry_category(raw, category)), []).append((n, raw, category))
    skip = set()
    for (code, _), rows in groups.items():
        if len(rows) < 2:
            continue
        for index, (n, raw, category) in enumerate(rows):
            choice = review.add('duplicate_code', n, category, name=_text(raw.get('name')), code=_text(raw.get('code')),
                                value=_as_number(raw.get('unit_cost')), note=f'{len(rows)} rows use {_text(raw.get("code"))}')
            action = (choice or {}).get('action')
            if (action == 'skip' and index > 0) or (action == 'update' and index < len(rows) - 1):
                skip.add((n, category or ''))
    return skip


_MATCH_WORDS = re.compile(r"[a-z0-9]+(?:[x/.][a-z0-9]+)*")
_MATCH_STOP = {'the', 'a', 'an', 'and', 'of', 'for', 'with', 'per', 'in', 'to'}


def _match_tokens(text):
    return {t for t in _MATCH_WORDS.findall(_text(text).lower()) if t not in _MATCH_STOP}


def match_candidates(book, raw, category, *, exclude='', limit=5, threshold=0.5):
    """The library items a staged row may be when no item has its exact name: same cost category, a compatible unit
    (the same, or one side blank), and a name or alias that matches the row's code, an alias exactly, or shares at least
    half its words. [{id, name, code, unit, unit_cost, vendor, score, why}], best first. Nothing is chosen here: the
    import review (item_match) asks the person, and an exact alias match counts as their earlier answer."""
    from modules.estimator_guide.engines.takeoff import norm_unit
    name, code = _text(raw.get('name')), _text(raw.get('code')).lower()
    unit = norm_unit(str(raw.get('unit') or ''))
    words = _match_tokens(name)
    out = []
    for row in book['items'].values():
        if row['id'] == exclude or row.get('category') != category:
            continue
        theirs = norm_unit(str(row.get('unit') or ''))
        if unit and theirs and unit != theirs:
            continue
        aliases = [_text(a) for a in (row.get('aliases') or [])]
        if name and name.lower() in (a.lower() for a in aliases):
            score, why = 1.0, 'alias'
        elif code and code == _text(row.get('code')).lower():
            score, why = 0.95, 'code'
        else:
            best = 0.0
            for other in [row.get('name')] + aliases:
                theirs_words = _match_tokens(other)
                if words and theirs_words:
                    shared = len(words & theirs_words)
                    best = max(best, shared / len(words | theirs_words), 0.9 * shared / min(len(words), len(theirs_words))
                               if shared >= 2 else 0.0)
            score, why = round(best, 3), 'name'
        if score >= threshold:
            out.append({'id': row['id'], 'name': row.get('name'), 'code': row.get('code', ''), 'unit': row.get('unit', ''),
                        'unit_cost': row.get('unit_cost'), 'vendor': row.get('vendor', ''), 'score': score, 'why': why})
    out.sort(key=lambda c: (-c['score'], c['name'] or ''))
    return out[:limit]


def _review_row(review, n, category, raw, old, item_id, book, ctx):
    """Flag one staged row and apply the estimator's choice in place (raw is this row's own copy). Returns 'skip', an
    existing item's id to update instead (a library duplicate they chose to update), or None."""
    import costbook_review as review_mod
    from modules.estimator_guide.engines.takeoff import norm_unit
    name, code = _text(raw.get('name')), _text(raw.get('code'))
    cat = _entry_category(raw, category)
    state = {'skip': False}

    def flag(kind, **extra):
        choice = review.add(kind, n, category, name=name, code=code, item_id=item_id, **extra)
        if choice and choice['action'] == 'skip':
            state['skip'] = True
        return choice or {}

    target = None
    twin = None
    if old is None and code:
        twin = next((r for r in book['items'].values() if _text(r.get('code')).lower() == code.lower()
                     and r.get('category') == cat and r['id'] != item_id), None)
        if twin and name and name.lower() in (str(a).lower() for a in _list(twin.get('aliases'), 'aliases')):
            # the person already said this wording is that item ("Use the library item" saved it as an alias and put
            # the file's code on it): the same item, no second question
            target, old = twin['id'], twin
            raw['name'] = twin['name']
        elif twin:
            if flag('library_duplicate', value=twin.get('name'), note=f'In your library as “{twin.get("name")}”').get('action') == 'update':
                target, old = twin['id'], twin
    if old is None and twin is None:
        # no item of this exact name: the library items it may be (alias, name, unit), for the person to pick
        candidates = match_candidates(book, raw, cat, exclude=item_id)
        confident = [c for c in candidates if c['why'] == 'alias']
        if len(confident) == 1:
            # the person named it so before ("Use this item" adds the file's name as an alias): no second question
            target, old = confident[0]['id'], book['items'][confident[0]['id']]
            raw['name'] = old['name']
        elif candidates:
            choice = review.add('item_match', n, category, name=name, code=code, item_id=item_id,
                                value=_text(raw.get('unit')) or None, note=f'{len(candidates)} possible match'
                                + ('es' if len(candidates) > 1 else ''), candidates=candidates) or {}
            if choice.get('action') == 'skip':
                state['skip'] = True
            elif choice.get('action') == 'use':
                chosen = book['items'].get(str(choice.get('value') or ''))
                if chosen is None or chosen.get('category') != cat:
                    raise lib.LibraryError(422, f'row {n}: choose one of the library items offered for “{name}”')
                target, old = chosen['id'], chosen
                aliases = [a for a in _list(chosen.get('aliases'), 'aliases')]
                if name and name.lower() != _text(chosen.get('name')).lower() and name.lower() not in (a.lower() for a in aliases):
                    raw['aliases'] = aliases + [name]   # the next import of this name is a confident match
                raw['name'] = chosen['name']
    if 'unit_cost' in raw:
        price = raw.get('unit_cost')
        if review_mod.is_placeholder_text(price):
            flag('placeholder', value=str(price).strip())
            raw['unit_cost'] = None          # a TBD is never a number: it comes in as needs price (or is skipped)
        elif _blank_cell(price):
            if old is not None and old.get('unit_cost') is not None:
                if flag('blank_price', value=old['unit_cost']).get('action') == 'keep':
                    raw.pop('unit_cost')
        else:
            value = _as_number(price)
            if value is not None:
                saved = _as_number((old or {}).get('unit_cost'))
                if value in review_mod.PLACEHOLDER_NUMBERS and (n, category or '') not in ctx.get('in_line', ()):
                    # a 0 is a real price (owner-furnished, no charge), never a stand-in
                    if flag('placeholder', value=value).get('action') == 'unpriced':
                        raw['unit_cost'] = None
                elif (n, category or '') in ctx['outliers'] or (saved and saved > 0 and value >= 10 * saved and value >= 100):
                    note = f'saved price {saved:g}' if saved and value >= 10 * saved else 'far above the rest of the list'
                    if flag('total_like', value=value, note=note).get('action') == 'unpriced':
                        raw['unit_cost'] = None
    waste = _as_number(raw.get('suggested_waste'))
    if waste is not None and 0 < waste < 1 and (n, 'suggested_waste') not in ctx['from_percent'] and cat != 'labor':
        if flag('waste_fraction', value=waste, suggestion=round(waste * 100, 4)).get('action') == 'percent':
            raw['suggested_waste'] = round(waste * 100, 6)
    if ctx['unit_mapped'] and old is None and _blank_cell(raw.get('unit')):
        choice = flag('missing_unit')
        if choice.get('action') == 'set':
            raw['unit'] = choice['value']
        elif choice.get('action') == 'ea':
            raw['unit'] = 'ea'
    if ctx['code_mapped'] and ctx['any_code'] and old is None and not code:
        flag('missing_code')
    # a row this file adds, or one whose Coverage column it maps blank (a routine price update is not flagged)
    if cat == 'material' and _blank_cell(raw.get('coverage')) and (old is None or 'coverage' in ctx['detected']):
        import coverage_lookup
        unit = str(raw.get('unit') or (old or {}).get('unit') or '')
        if coverage_lookup.is_container(unit) and (old or {}).get('coverage') in (None, '') and _blank_cell(raw.get('coverage')):
            flag('container_coverage', value=unit, note=_text(raw.get('vendor'))[:80])
    if cat == 'labor':
        unit = norm_unit(str(raw.get('unit') or (old or {}).get('unit') or ''))
        hint = review_mod.note_unit(ctx['notes'].get(n, ''))
        if unit in review_mod.CONTAINER_UNITS or (hint and unit and review_mod.unit_family(unit)
                                                  and review_mod.unit_family(hint) != review_mod.unit_family(unit)):
            choice = flag('unit_mismatch', value=unit, suggestion=hint or 'sf', note=ctx['notes'].get(n, '')[:120])
            if choice.get('action') == 'set':
                raw['unit'] = choice['value']
    if state['skip']:
        return 'skip'
    return target


def preview(kind, data, filename, mapping=None, by='', *, sheet=None, header_row=1, resolutions=None, checks=True):
    """Stage an import. `resolutions` are the estimator's choices for the flagged row groups (costbook_review); with
    `checks` (every file import; the reviewed grid stages typed cells and skips them) a flagged group with no choice
    blocks the commit, so nothing suspect lands silently."""
    _kind(kind)
    import costbook_imports as imports
    import costbook_review as review_mod
    resolutions = review_mod.parse_resolutions(resolutions)
    checks_on = bool(checks) and kind == 'items'
    review = review_mod.Review(resolutions)
    table = imports.read(data, filename, kind=kind, max_bytes=MAX_BYTES, max_rows=MAX_ROWS,
                         sheet=sheet, header_row=header_row)
    headers, rows = table.headers, table.rows
    normalized = lambda s: re.sub(r'[^a-z0-9]', '', imports.fold(s))   # "Código" reads as "codigo"
    detected, ambiguous = {}, []
    for field in ('id',) + IMPORT_FIELDS[kind]:
        names = {normalized(field), *(normalized(a) for a in ALIASES.get(field, ())) }
        if kind == 'crews' and field == 'name':
            names.update(('crew', 'crewname', 'cuadrilla', 'equipo', 'equipe'))
        if kind == 'labor_classes' and field == 'name':
            # a sub's or union's rate sheet names its rows by craft or crew
            names.update(('craft', 'classification', 'trade', 'position', 'crew', 'crewname', 'worker', 'laborclass',
                          'class', 'role', 'laborcategory', 'laborclassification', 'workerclass',
                          'oficio', 'puesto', 'categoria', 'clase', 'metier', 'qualification', 'funcao', 'cargo'))
        found = [h for h in headers if normalized(h) in names]
        if len(found) == 1:
            detected[field] = found[0]
        elif len(found) > 1:
            ambiguous.append(field)
    # A bare "Material" or "Labor" column is a cost only beside the other one; alone it may be a name or a note.
    # A "$" in the header ("Labor $", "Labor ($)") says it is a price (trade check 2026-11-21: a painter's "Labor $" sheet
    # arrived with no price mapped).
    bare = [field for field in SPLIT_COSTS if field in detected and normalized(detected[field]) in ('material', 'labor')
            and '$' not in str(detected[field])]
    if len(bare) == 1 and sum(field in detected for field in SPLIT_COSTS) == 1:
        detected.pop(bare[0])
    # beside split costs a "Category" column is the list's own grouping (Fixtures, Domestic water...), never the cost
    # type: each split row already names it, and the import refuses both together (_split_costs)
    if any(field in detected for field in SPLIT_COSTS):
        detected.pop('category', None)
    if kind == 'crews' and detected.get('equipment_id') == detected.get('equipment') and detected.get('equipment'):
        column = headers.index(detected['equipment'])
        values = [cells[column] for _, cells in rows if column < len(cells) and cells[column] not in (None, '', imports.MISSING)]
        if values and all(str(value).strip().startswith('[') for value in values):
            detected.pop('equipment_id', None)
    profile = review_mod.profile_for(kind, headers)
    suggested = review_mod.suggest_mapping(kind, headers, detected, profile, ambiguous)
    # A supplier's "Category" / "Type" column usually holds product groups ("CARPET", "TILE"), not cost types: matched
    # as Cost type, every row was refused "unknown cost category" (flooring trade check 2026-11-21). Matched only when
    # its values are cost types; otherwise left unmapped (the person can still choose it).
    if kind == 'items':
        for found in (detected, suggested):
            column = found.get('category')
            if column in headers and not profile:
                i = headers.index(column)
                values = [str(cells[i]).strip() for _, cells in rows
                          if i < len(cells) and cells[i] not in (None, '', imports.MISSING) and str(cells[i]).strip()]
                if values and not all(normalize_cost_category(v) for v in values):
                    found.pop('category')
    if mapping is not None:
        if not isinstance(mapping, dict) or any(k not in ('id',) + IMPORT_FIELDS[kind] or v not in headers for k, v in mapping.items()):
            raise lib.LibraryError(422, 'mapping must name supported fields and detected columns')
        detected = dict(mapping)
        ambiguous = []
    needs_mapping = 'name' not in detected or bool(ambiguous)
    with _LOCK:
        book = load()
        base_revision = revision(book)
        errors = []
        if 'name' not in detected:
            errors.append({'row': None, 'message': measurement_export_message(headers, detected)
                           or 'Map a Name column, then refresh the preview.'})
        if ambiguous:
            errors.append({'row': None, 'message': 'Multiple columns match ' + ', '.join(ambiguous) + '; choose the intended columns and refresh the preview.'})
        warnings = list(table.warnings)
        unmapped = [h for h in headers if h not in detected.values()]
        if unmapped:
            warnings.append('Columns not imported: ' + ', '.join(unmapped))
        if kind == 'items' and 'hours_per_unit' in detected and 'material_cost' in detected and 'labor_cost' not in detected \
                and not any(ref in detected for ref in HOUR_RATE_REFS):
            # install hours go on a row's labor item (_split_costs); with no Labor price column that item has no price
            # (plumbing trade check: the hours are kept, never dropped). Said, so nobody bids those rows with $0 labor
            # (concrete and roofing trade checks: the hours vanished without a word)
            warnings.append(f"{detected['hours_per_unit']} has no labor price beside it: the hours are kept on unpriced "
                            'labor items. Price them in Library, or map a labor price column, or a Labor class or Crew '
                            'column (hours x its loaded rate) to price them now.')
        if kind == 'items' and 'hours_per_unit' in detected and 'unit_cost' in detected and 'category' not in detected \
                and 'material_cost' not in detected and 'labor_cost' not in detected:
            # a plain Unit cost prices ONE item, and with no Category column it is a material item: the hours (and the class)
            # stay on it and make no labor (Pass 2 steel check: a fabricator's "Unit Cost, Labor Hours, Labor Class" list
            # bid with $0 labor and no word why). Said, with the two ways that do price it.
            warnings.append(f"{detected['hours_per_unit']} sits beside a Unit cost with no Category column, so every row is a "
                            'material item and its hours make no labor. Map Material cost (with the Labor class or Crew '
                            'column: hours x its loaded rate), or add a Category column marking the labor rows.')
        changes, proposed, seen = [], [], set()
        counts = {'added': 0, 'changed': 0, 'unchanged': 0}
        entries = []
        percent_fields = {'burden_pct', 'suggested_waste', 'rate_pct'}
        from_percent, notes = set(), {}
        unmapped_columns = [i for i, h in enumerate(headers) if h not in detected.values()]
        file_checks = bool(checks)
        document = table.source_format in ('pdf', 'image', 'text')
        header_unit = _header_unit(detected) if kind == 'items' and 'unit' not in detected else ''
        price_units, header_unit_rows, name_unit_rows = {}, [], []
        comma_columns = decimal_comma_columns(rows, headers, detected) if not needs_mapping else set()
        if comma_columns:
            warnings.append('Decimal commas read as decimal points (every value in the column is written that way): '
                            + ', '.join(sorted(headers[i] for i in comma_columns)) + '.')
        for n, cells in rows if not needs_mapping else []:
            if len(cells) != len(headers):
                # a CSV writer leaves off a short row's trailing empty cells, and a spreadsheet returns blank cells past
                # the last named column: both are blanks, not a broken row. A value outside the columns is.
                extra = cells[len(headers):]
                padded = list(cells[:len(headers)]) + [None] * (len(headers) - len(cells))
                outside = any(v is not imports.MISSING and not _blank_cell(v) for v in extra)
                # a short line that is only a note or heading ("All prices FOB warehouse.") is listed as left out; a
                # short or long DATA row still blocks the import (its values may sit under the wrong columns)
                if outside or len(cells) < len(headers) and not (file_checks and _row_role(padded, headers, detected, document)):
                    errors.append({'row': n, 'message': 'row must contain exactly one value per header; no extra or missing columns'})
                    continue
                cells = padded
            flags = table.row_flags.get(n) or {}
            role = flags.get('left_out') or (_row_role(cells, headers, detected, document) if file_checks else None)
            if role and file_checks:
                text = flags.get('text') or imports._row_text(cells)
                choice = review.add('left_out', n, None, name=text, note=role)
                if (choice or {}).get('action') != 'import':
                    continue
            raw = {}
            for field, column in detected.items():
                index = headers.index(column)
                value = cells[index]
                if value is imports.MISSING:
                    continue
                if index in comma_columns and isinstance(value, str) and value.strip():
                    value = _comma_to_point(value)
                if field not in NUMBERS and field not in ('taxable', 'members', 'equipment', 'aliases', 'categories'):
                    if table.reader and field not in ('count', 'equipment_count') and isinstance(value, (int, float)) and (n, index) not in table.text_cells:
                        errors.append({'row': n, 'message': f'{field} is a numeric identifier with uncertain display formatting; store it as text or use explicit zero-padding before importing'})
                    value = table.text_cells.get((n, index), value)
                    if value is not None and len(str(value).strip()) > 200:
                        errors.append({'row': n, 'message': f'{field} exceeds 200 characters; shorten it explicitly before importing'})
                if (n, index) in table.percent_cells:
                    if field in percent_fields:
                        # the percent the cell shows, exactly: 0.28 × 100 is 28.000000000000004 in binary floating
                        # point, and a burden of 28.000000000000004 % then prints and prices off by a hair
                        from decimal import Decimal
                        value = float(Decimal(repr(value)) * 100)
                        from_percent.add((n, field))
                    else:
                        errors.append({'row': n, 'message': f'{field} is mapped to an Excel percentage; choose a column with explicit rates/values'})
                raw[field] = value
            for field in ('unit_cost', *SPLIT_COSTS, 'base_wage', 'day_rate'):
                # "$6.10 per SF", "$1,480.00/day", "4.85/sf": the number is the price; the unit written with it is kept
                number, unit = _price_with_unit(raw.get(field))
                if number is None:
                    continue
                raw[field] = number
                if field in ('base_wage', 'day_rate'):
                    if field == 'base_wage' and unit in ('day', 'dy') and _blank_cell(raw.get('day_rate')):
                        raw['day_rate'] = raw.pop('base_wage')
                    continue
                if unit and kind == 'items':
                    price_units[n] = unit
                    if _blank_cell(raw.get('unit')):
                        raw['unit'] = unit
            if header_unit and kind == 'items' and _blank_cell(raw.get('unit')):
                raw['unit'] = header_unit
                header_unit_rows.append(n)
            if kind == 'items' and 'unit' not in detected and _blank_cell(raw.get('unit')):
                # no Unit column: a unit the description ends with ("Carpet tile 24x24 (SF)", "Broadloom, per SY")
                written = imports.unit_in_text(raw.get('name'))
                if written:
                    raw['unit'] = written
                    name_unit_rows.append(n)
            if checks_on:
                notes[n] = ' '.join(str(cells[i]) for i in unmapped_columns if i < len(cells) and cells[i] not in (None, '', imports.MISSING))
            entries.append((n, raw))
        if file_checks and not needs_mapping:
            # rows the reader itself left out (a formula with no saved value): listed with the rest
            staged_rows = {n for n, _ in rows}
            for n, flags in sorted(table.row_flags.items()):
                if flags.get('left_out') and n not in staged_rows:
                    why = flags['left_out']
                    if _TOTAL_LINE.search(flags.get('text', '')):
                        why = 'a subtotal or total line (' + why.split(' (')[0] + ')'
                    review.add('left_out', n, None, name=flags.get('text', ''), note=why)
        flat_crews = kind == 'crews' and any(raw.get('labor_class_id') or raw.get('equipment_id') for _, raw in entries)
        grouped_source_rows = {}
        if flat_crews:
            grouped = {}
            for n, raw in entries:
                key = str(raw['id'] if raw.get('id') not in (None, '') else _text(raw.get('name')).lower())
                if key not in grouped:
                    grouped[key] = (n, {'id': raw.get('id'), 'name': raw.get('name'),
                        **({'members': []} if 'labor_class_id' in detected else {}),
                        **({'equipment': []} if 'equipment_id' in detected else {})})
                crew = grouped[key][1]
                grouped_source_rows.setdefault(grouped[key][0], []).append(n)
                if raw.get('members') or (raw.get('equipment') and detected.get('equipment') != detected.get('equipment_id')):
                    errors.append({'row': n, 'message': 'do not mix member/equipment lists with flat crew reference columns in one import'})
                if _text(crew['name']).lower() != _text(raw.get('name')).lower():
                    errors.append({'row': n, 'message': 'one crew ID cannot have different names'})
                if raw.get('labor_class_id'):
                    crew['members'].append({'labor_class_id': raw['labor_class_id'], 'count': raw.get('count') if raw.get('count') not in (None, '') else 1})
                if raw.get('equipment_id'):
                    crew['equipment'].append({'equipment_id': raw['equipment_id'], 'count': raw.get('equipment_count') if raw.get('equipment_count') not in (None, '') else 1})
            entries = list(grouped.values())
        if kind == 'items':
            split = []
            for n, raw in entries:
                parts = _split_costs(n, raw, detected, errors, book)
                split += [(n, part) for part in parts]
            entries = split
        else:
            entries = [(n, (raw, None)) for n, raw in entries]
        ctx = _review_context(entries, detected, from_percent, notes) if checks_on else None
        skip_rows = _review_duplicates(review, entries) if checks_on else set()
        kept_blank_rows, skipped_rows = [], set()
        name_index = _name_index(book, kind)
        for n, (raw, category) in entries:
            try:
                if (n, category or '') in skip_rows:
                    continue
                raw = dict(raw)
                item_id = str(raw['id'] if raw.get('id') not in (None, '') else _id_for_name(
                    book, kind, raw.get('name'), category, name_index,
                    code=raw.get('code') if 'code' in detected else None)).strip()
                old = book[kind].get(item_id)
                if file_checks:
                    outcome = _review_reader(review, n, category, raw, item_id, table.row_flags.get(n) or {},
                                             price_units.get(n), kind)
                    if outcome == 'skip':
                        skipped_rows.add(n)
                        continue
                    if outcome == 'pending':
                        continue
                if kind == 'labor_classes':
                    for field in DAY_RATE:
                        raw.pop(field, None)
                if checks_on:
                    outcome = _review_row(review, n, category, raw, old, item_id, book, ctx)
                    if outcome == 'skip':
                        skipped_rows.add(n)   # skip means the source row: its material and labor parts both stay out
                        continue
                    if outcome:
                        item_id, old = outcome, book[kind].get(outcome)
                # An unmapped field is a patch omission, not permission to erase a
                # wage, burden, taxability, unit or crew the customer already saved.
                # A blank (or merged-away) cell is the same omission for an existing
                # entry: it would otherwise reset a wage, rate, unit or flag to its
                # default. Only an item's price/coverage keep their established
                # explicit-blank meaning (unpriced, never a default number).
                patch = raw
                if old is not None:
                    patch = {k: v for k, v in raw.items()
                             if not _blank_cell(v) or (kind == 'items' and k in ('unit_cost', 'coverage'))}
                    if len(patch) != len(raw):
                        kept_blank_rows.append(n)
                merged = {**(old or {}), **patch}
                if old is None:
                    required = {'labor_classes': ('base_wage',), 'equipment': ('rate',),
                                'taxes': ('rate_pct',)}.get(kind, ())
                    for field in required:
                        if merged.get(field) in (None, ''):
                            raise lib.LibraryError(422, f'new entries need an explicit {field}; enter 0 only if intentionally free')
                row = normalize(kind, item_id, merged)
                if item_id in seen:
                    raise lib.LibraryError(422, 'duplicate item in this import')
                seen.add(item_id)
                old = book[kind].get(item_id)
                if old is not None and 'price_updated_at' in old and old.get(PRICE_FIELDS.get(kind)) == row.get(PRICE_FIELDS.get(kind)):
                    row['price_updated_at'] = old['price_updated_at']   # same price: it keeps its date (audit #69)
                state = 'added' if old is None else 'unchanged' if old == row else 'changed'
                if PRICE_FIELDS.get(kind) and state != 'unchanged' and (old is None or old.get(PRICE_FIELDS[kind]) != row.get(PRICE_FIELDS[kind])):
                    row['price_updated_at'] = lib._now()   # stamped in the preview, so a replayed commit writes the same row
                    if kind == 'items' and 'source' not in patch:
                        # the new price is this file's: its source is the file, dated the day it was read
                        row.pop('source', None)
                        if row.get('unit_cost') is not None:
                            row['source'] = {'kind': 'list', 'label': Path(str(filename or 'Price list')).stem[:160] or 'Price list',
                                             'as_of': date.today().isoformat()}
                counts[state] += 1
                change = {'row': n, 'state': state, 'before': old, 'after': row}
                if table.reader:
                    def source_cells(source_row):
                        return {field: {'sheet': table.sheet, 'row': source_row,
                            'column': headers.index(column) + 1,
                            **table.cell_metadata.get((source_row, headers.index(column)), {
                                'raw_type': 'empty', 'number_format': None, 'formatted_text': None,
                                'formula_present': False, 'cached_formula_value': False})}
                            for field, column in detected.items()}
                    change['source_cells'] = source_cells(n)
                    if n in grouped_source_rows:
                        change['source_row_groups'] = [{'row': r, 'cells': source_cells(r)} for r in grouped_source_rows[n]]
                changes.append(change)
                proposed.append(row)
            except lib.LibraryError as exc:
                errors.append({'row': n, 'message': exc.message})
        if skipped_rows:
            dropped = {c['after']['id'] for c in changes if c['row'] in skipped_rows}
            changes = [c for c in changes if c['row'] not in skipped_rows]
            proposed = [r for r in proposed if r['id'] not in dropped]
            errors = [e for e in errors if e.get('row') not in skipped_rows]
        if name_unit_rows:
            shown = ', '.join(str(r) for r in name_unit_rows[:10]) + ('…' if len(name_unit_rows) > 10 else '')
            warnings.append(f'No Unit column: the unit was read from the description (rows {shown}). Check it before '
                            'pricing quantities from this list.')
        unit_less = sorted({c['row'] for c in changes if kind == 'items' and not _text((c['before'] or {}).get('unit'))
                            and c['row'] not in name_unit_rows and c['row'] not in price_units})
        if kind == 'items' and not needs_mapping and 'unit' not in detected and not header_unit and rows and unit_less \
                and any(f in detected for f in ('unit_cost', *SPLIT_COSTS)):
            # a price list with no Unit column priced every row "each" without a word (imports lane, 2026-11-21): a
            # quantity measured in SF would then be priced per piece
            shown = ', '.join(str(r) for r in unit_less[:10]) + ('…' if len(unit_less) > 10 else '')
            warnings.append(f'No Unit column is mapped: rows with no unit written in the price or the description are '
                            f'saved as "ea" (each) (rows {shown}). Map the unit column, or set the units in Library, before '
                            'pricing quantities from this list.')
        if header_unit_rows:
            shown = ', '.join(str(r) for r in header_unit_rows[:10]) + ('…' if len(header_unit_rows) > 10 else '')
            warnings.append(f'Unit {header_unit.upper()} comes from the price column\'s header '
                            f'(“{detected.get("unit_cost") or detected.get("material_cost") or detected.get("labor_cost")}”), '
                            f'rows {shown}.')
        if kept_blank_rows:
            shown = ', '.join(str(r) for r in kept_blank_rows[:10]) + ('…' if len(kept_blank_rows) > 10 else '')
            warnings.append(f'Blank or merged cells kept the saved values of existing entries (rows {shown}). '
                            'Clear a saved value in the Library instead.')
        candidate = json.loads(json.dumps(book))
        candidate[kind].update({row['id']: row for row in proposed})
        try:
            resolve_references(candidate)
            # The diff and persisted preview must show exactly the references the
            # commit will use, including a parent imported in the same file.
            for row in proposed:
                row.update(candidate[kind][row['id']])
                if kind == 'crews':
                    for field, ref in (('members', 'labor_class_id'), ('equipment', 'equipment_id')):
                        references = [part[ref] for part in row[field]]
                        if len(references) != len(set(references)):
                            raise lib.LibraryError(422, f"crew {row['name']} repeats a {field} rate; consolidate its count before importing")
            if kind == 'crews':
                # a crew whose member is no labor rate in the library: named with its row and what to do, not the
                # whole file refused as "crew members reference an unknown rate"
                for change in changes:
                    crew = change['after']
                    for field, target, ref, what in (('members', 'labor_classes', 'labor_class_id', 'labor rates'),
                                                     ('equipment', 'equipment', 'equipment_id', 'equipment rates')):
                        unknown = [c[ref] for c in crew.get(field) or [] if c[ref] not in candidate[target]]
                        if unknown:
                            errors.append({'row': change['row'], 'message':
                                f"crew {crew['name']}: {', '.join(unknown[:3])} {'is' if len(unknown) == 1 else 'are'} "
                                f"not in your library's {what}. Import the {what} first, then this file."})
            if not any(e.get('row') is not None and 'not in your library' in e['message'] for e in errors):
                validate_references(candidate)
            if len(candidate[kind]) > MAX_ROWS:
                noun = {'items': 'items', 'labor_classes': 'labor rates', 'crews': 'crews'}.get(kind, 'rows')
                have = len(book[kind])
                raise lib.LibraryError(422, f'Your library would go over {MAX_ROWS:,} {noun} (you have {have:,}, this '
                                            f'file adds {len(candidate[kind]) - have:,}). Import part of the file, or '
                                            f'remove {noun} you no longer use first.')
        except lib.LibraryError as exc:
            errors.append({'row': None, 'message': exc.message})
        counts = {'added': 0, 'changed': 0, 'unchanged': 0}
        for change in changes:
            change['state'] = 'added' if change['before'] is None else 'unchanged' if change['before'] == change['after'] else 'changed'
            change['before_rate'] = _preview_rate(kind, change['before'], book)
            change['after_rate'] = _preview_rate(kind, change['after'], candidate)
            counts[change['state']] += 1
        issues = review.result()
        preview_id = uuid.uuid4().hex
        folder = lib.root() / 'costbook_imports' / preview_id
        folder.mkdir(parents=True)
        (folder / 'source').write_bytes(data)
        record = {'preview_id': preview_id, 'kind': kind, 'filename': lib.sanitize_filename(filename),
                  'sha256': hashlib.sha256(data).hexdigest(), 'revision': base_revision,
                  'candidate_revision': revision(candidate),
                  'mapping': detected, 'headers': headers, 'needs_mapping': needs_mapping,
                  'sheets': table.sheets, 'sheet': table.sheet, 'header_row': table.header_row,
                  'warnings': warnings, **counts, 'row_errors': errors,
                  'diff': changes, 'rows': proposed, 'by': by, 'created_at': lib._now(),
                  'suggested_mapping': suggested, 'mapping_profile': (profile or {}).get('name', ''),
                  'samples': review_mod.samples(headers, rows), 'issues': issues,
                  'conflict': review_mod.conflict_rows(issues), 'resolutions': resolutions,
                  'units_normalized': (ctx or {}).get('units_normalized', [])}
        if table.reader:
            record['reader'] = table.reader
        lib._write_json(folder / 'preview.json', record)
    return {k: v for k, v in record.items() if k != 'rows'}


def commit(preview_id, *, name='', remember_mapping='', by=''):
    """Commit one staged import as a named batch (costbook_review.batches / rollback). A flagged row group without a
    choice refuses: nothing suspect lands unseen."""
    import costbook_review as review_mod
    lib.check_id(preview_id, allow_builtin=False)
    folder = lib.root() / 'costbook_imports' / preview_id
    with _LOCK:
        try:
            record = json.loads((folder / 'preview.json').read_text())
        except (OSError, ValueError):
            raise lib.LibraryError(404, 'import preview not found')
        if record['row_errors']:
            raise lib.LibraryError(422, 'fix import row errors before committing')
        open_issues = review_mod.unresolved(record.get('issues'))
        if open_issues and not record.get('committed_at'):
            raise lib.LibraryError(422, 'choose a fix for every flagged group before committing ('
                                        + ', '.join(g['title'].lower() for g in open_issues) + ')')
        if record.get('superseded_by'):
            raise lib.LibraryError(409, 'this preview was corrected; review and commit the latest preview')
        book = load()
        if record.get('committed_at'):
            return {'preview_id': preview_id, 'revision': revision(book), 'applied': False}
        if record.get('journal_version') == 1 and record.get('commit_started_at'):
            raise lib.LibraryError(409, 'costbook recovery journal is missing; review the pending import before retrying')
        if record.get('commit_started_at') and revision(book) == record.get('candidate_revision'):
            # The book was atomically written but the audit completion/response
            # failed. Reconcile this exact attempted import without reapplying it.
            record['committed_at'] = lib._now()
            record['recovered_commit'] = True
            lib._write_json(folder / 'preview.json', record)
            return {'preview_id': preview_id, 'revision': revision(book), 'applied': False}
        if revision(book) != record['revision']:
            raise lib.LibraryError(409, 'costbook changed; preview the import again')
        if record.get('grid_origin'):
            import costbook_grid
            costbook_grid.require_enabled()
        if record.get('reader', {}).get('name') == 'python-calamine':
            import legacy_spreadsheets
            if not legacy_spreadsheets.enabled():
                raise lib.LibraryError(409, 'Legacy imports were disabled; no new import was applied. Use values-only XLSX or CSV.')
        before_rows = {row['id']: book[record['kind']].get(row['id']) for row in record['rows']}
        book[record['kind']].update({row['id']: row for row in record['rows']})
        resolve_references(book)
        validate_references(book)
        record['batch_name'] = re.sub(r'[\x00-\x1f\x7f]', '', str(name or '')).strip()[:120] or record.get('batch_name') or (
            'Reviewed table edits' if record.get('grid_origin') else record.get('filename', 'Import'))
        record['candidate_revision'] = revision(book)
        record['commit_started_at'] = lib._now()
        record['journal_version'] = 1
        marker = lib.root() / '.costbook.pending.json'
        lib._write_json(marker, {key: record[key] for key in ('preview_id', 'revision', 'candidate_revision')})
        lib._write_json(folder / 'preview.json', record)
        lib._write_json(_path(), book)
        record['committed_at'] = lib._now()
        lib._write_json(folder / 'preview.json', record)
        _supersede_grid_source(record)
        marker.unlink()
        kind = record['kind']
        price_field = PRICE_FIELDS.get(kind)
        for row in record['rows']:
            old = before_rows.get(row['id'])
            if old != row:
                review_mod.record(kind, old, row, source='grid' if record.get('grid_origin') else 'import',
                                  by=by or record.get('by', ''), batch=preview_id, batch_name=record['batch_name'])
        if price_field:
            moved = [r['id'] for r in record['rows'] if (before_rows.get(r['id']) or {}).get(price_field) != r.get(price_field)]
            review_mod.clear_sample(moved)
            if kind == 'items':
                # an import's explicit 0 is "intentionally free" (the drop asked "It really is free"): marked confirmed
                review_mod.price_changed(moved, confirmed={r['id'] for r in record['rows'] if r.get(price_field) == 0}
                                         if not record.get('grid_origin') else ())
        if remember_mapping and record.get('mapping'):
            try:
                profile = review_mod.save_profile(kind, remember_mapping, record.get('headers') or [], record['mapping'], by=by)
                record['mapping_profile'] = profile['name']
                lib._write_json(folder / 'preview.json', record)
            except lib.LibraryError:
                pass   # the import landed; a mapping that cannot be saved is not a reason to report failure
        return {'preview_id': preview_id, 'revision': revision(book), 'applied': True, 'batch_name': record['batch_name'],
                **{k: record[k] for k in ('added', 'changed', 'unchanged')}}


def correct_preview(preview_id, item_id, fields, *, by=''):
    """Create a new reviewed draft; never edit live rates or the original upload.

    Superseding the old token prevents another tab from committing a preview
    whose corrections that tab has never seen. Each correction retains lineage.
    """
    return correct_preview_rows(preview_id, [{'id': item_id, 'fields': fields}], by=by)


def correct_preview_rows(preview_id, changes, *, by='', grid=False):
    """Validate a complete correction batch before publishing one replacement token."""
    lib.check_id(preview_id, allow_builtin=False)
    if not isinstance(changes, list) or not 1 <= len(changes) <= 500:
        raise lib.LibraryError(422, 'a correction needs 1 to 500 changed rows')
    with _LOCK:
        folder = lib.root() / 'costbook_imports' / preview_id
        try:
            record = json.loads((folder / 'preview.json').read_text())
        except (OSError, ValueError):
            raise lib.LibraryError(404, 'import preview not found')
        if record.get('committed_at') or record.get('superseded_by'):
            raise lib.LibraryError(409, 'this preview is committed or replaced; preview the source again')
        kind = record['kind']
        book = load()
        if revision(book) != record['revision']:
            raise lib.LibraryError(409, 'costbook changed; preview the import again')
        rows = json.loads(json.dumps(record['rows']))
        corrections, seen = [], set()
        for change in changes:
            item_id, fields = change.get('id'), change.get('fields')
            lib.check_id(item_id, allow_builtin=False)
            if item_id in seen:
                raise lib.LibraryError(422, 'each row may appear only once in a correction')
            seen.add(item_id)
            if not isinstance(fields, dict) or not fields or any(
                    field not in FIELDS[kind] and not (kind == 'items' and field == 'coverage_source') for field in fields):
                raise lib.LibraryError(422, 'corrections must contain supported library fields')
            row = next((row for row in rows if row['id'] == item_id), None)
            if row is None:
                raise lib.LibraryError(404, 'import row not found; fix malformed rows in the source file')
            before_correction = dict(row)
            row.update(normalize(kind, item_id, {**row, **fields}))
            corrections.append({'item_id': item_id, 'before': before_correction, 'after': dict(row), 'by': by, 'at': lib._now()})
        candidate = json.loads(json.dumps(book))
        candidate[kind].update({row['id']: row for row in rows})
        resolve_references(candidate)
        validate_references(candidate)
        if len(candidate[kind]) > MAX_ROWS:
            raise lib.LibraryError(422, 'costbook kinds are limited to 20000 rows')
        if kind == 'crews':
            for crew in rows:
                for field, ref in (('members', 'labor_class_id'), ('equipment', 'equipment_id')):
                    refs = [part[ref] for part in crew[field]]
                    if len(refs) != len(set(refs)):
                        raise lib.LibraryError(422, 'consolidate duplicate crew rates before importing')
        next_id = uuid.uuid4().hex
        corrected = {**record, 'preview_id': next_id, 'parent_preview_id': preview_id, 'rows': rows,
                     'candidate_revision': revision(candidate),
                     'created_at': lib._now(), 'by': by,
                     'corrections': [*(record.get('corrections') or []), *corrections]}
        if grid:
            corrected['grid_origin'] = 'costbook-grid-v1'
            corrected['grid_changes'] = changes
            corrected['changed_cells'] = sum(len(change['fields']) for change in changes)
            corrected['grid_source_root'] = record.get('grid_source_root') or preview_id
        # Source/parse errors persist. A corrected reference-validation error is
        # rechecked above; a malformed source row must still be repaired in-file.
        corrected['row_errors'] = [error for error in record['row_errors'] if error['row'] is not None]
        fixed = {change['id'] for change in changes}
        import costbook_review as review_mod
        issues = json.loads(json.dumps(record.get('issues') or []))
        for group in issues:
            for issue_row in group['rows']:
                if issue_row.get('id') in fixed and not issue_row.get('action'):
                    issue_row['action'] = 'fixed'
            group['resolved'] = all(r['action'] for r in group['rows'])
        corrected['issues'] = issues
        corrected['conflict'] = review_mod.conflict_rows(issues)
        corrected['diff'] = []
        counts = {'added': 0, 'changed': 0, 'unchanged': 0}
        source_rows = {change['after']['id']: change['row'] for change in record['diff']}
        source_cells = {change['after']['id']: change.get('source_cells') for change in record['diff']}
        source_groups = {change['after']['id']: change.get('source_row_groups') for change in record['diff']}
        for after in rows:
            before = book[kind].get(after['id'])
            state = 'added' if before is None else 'unchanged' if before == after else 'changed'
            counts[state] += 1
            corrected['diff'].append({'row': source_rows[after['id']], 'state': state, 'before': before, 'after': after,
                'before_rate': _preview_rate(kind, before, book), 'after_rate': _preview_rate(kind, after, candidate)})
            if source_cells.get(after['id']):
                corrected['diff'][-1]['source_cells'] = source_cells[after['id']]
            if source_groups.get(after['id']):
                corrected['diff'][-1]['source_row_groups'] = source_groups[after['id']]
        corrected.update(counts)
        target = lib.root() / 'costbook_imports' / next_id
        target.mkdir()
        try:
            os.link(folder / 'source', target / 'source')
        except OSError:
            shutil.copyfile(folder / 'source', target / 'source')
        lib._write_json(target / 'preview.json', corrected)
        # Grid review forks are drafts. Cancelling can return to the unchanged
        # original preview; commit validates and supersedes that root atomically.
        if not grid:
            record['superseded_by'] = next_id
            lib._write_json(folder / 'preview.json', record)
        return {key: value for key, value in corrected.items() if key != 'rows'}


def stage_rows(kind, rows, *, filename, by='', batch_name=''):
    """Stage rows another reader already understood (library_drop: a whole drop of files, reviewed on one page) as one
    committable import record, so `commit`, history, the batch list and roll back treat it like any other import.

    Each row is {**fields, 'id'?: existing entry to update}. A row without an id re-uses the entry of its name (and
    category and code), as a file import does; fields it does not state keep the entry's saved values."""
    _kind(kind)
    if not isinstance(rows, list) or not rows or len(rows) > MAX_ROWS:
        raise lib.LibraryError(422, f'stage between 1 and {MAX_ROWS} rows')
    preview_id = uuid.uuid4().hex
    with _LOCK:
        book = load()
        base_revision = revision(book)
        index = _name_index(book, kind)
        diff, proposed, errors, seen = [], [], [], set()
        counts = {'added': 0, 'changed': 0, 'unchanged': 0}
        for n, raw in enumerate(rows, 1):
            try:
                raw = dict(raw)
                item_id = _text(raw.pop('id', '')) or _id_for_name(book, kind, raw.get('name'), raw.get('category') if kind == 'items' else None,
                                                                index, raw.get('code') if kind == 'items' else None)
                if item_id in seen:
                    continue   # the drop already merged twins; a repeat is the same entry
                seen.add(item_id)
                old = book[kind].get(item_id)
                merged = {**(old or {}), **{k: v for k, v in raw.items() if v is not None or k == 'unit_cost'}}
                if kind == 'items' and old is not None and 'unit_cost' not in raw:
                    merged['unit_cost'] = old.get('unit_cost')
                row = normalize(kind, item_id, merged)
                row = stamp_price(kind, row, old)
                if old is not None and old.get('sample') and kind == 'items' and old.get('unit_cost') == row.get('unit_cost'):
                    row['sample'] = True
                state = 'added' if old is None else 'unchanged' if old == row else 'changed'
                counts[state] += 1
                diff.append({'row': n, 'state': state, 'before': old, 'after': row})
                proposed.append(row)
            except lib.LibraryError as exc:
                errors.append({'row': n, 'message': exc.message})
        if errors:
            raise lib.LibraryError(422, 'row ' + str(errors[0]['row']) + ': ' + errors[0]['message'])
        candidate = {**book, kind: {**book[kind], **{r['id']: r for r in proposed}}}
        resolve_references(candidate)
        validate_references(candidate)
        # a row is compared with its entry once its references are resolved: a file's "08 11 13" is the cost code's id
        # by now, so the same file dropped again reads unchanged, not "updated" (retest 9)
        counts = {'added': 0, 'changed': 0, 'unchanged': 0}
        for d in diff:
            d['state'] = 'added' if d['before'] is None else 'unchanged' if d['before'] == d['after'] else 'changed'
            counts[d['state']] += 1
        record = {'preview_id': preview_id, 'kind': kind, 'filename': str(filename)[:200], 'sha256': '', 'revision': base_revision,
                  'candidate_revision': revision(candidate), 'mapping': {}, 'headers': [], 'needs_mapping': False,
                  'sheets': [], 'sheet': None, 'header_row': 1, 'warnings': [], **counts, 'row_errors': [], 'diff': diff,
                  'rows': proposed, 'by': by, 'created_at': lib._now(), 'suggested_mapping': {}, 'issues': [],
                  'resolutions': {}, 'batch_name': str(batch_name or filename)[:120], 'staged_by': 'library_drop'}
        folder = lib.root() / 'costbook_imports' / preview_id
        folder.mkdir(parents=True, exist_ok=True)
        lib._write_json(folder / 'preview.json', record)
    return {k: record[k] for k in ('preview_id', 'kind', 'added', 'changed', 'unchanged', 'revision')}
