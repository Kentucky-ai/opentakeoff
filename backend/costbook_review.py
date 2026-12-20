"""What an estimator reviews before a price list lands in the cost library, and what they can undo after.

The import (costbook.preview → commit) already stages, diffs and commits atomically. This module adds the parts the
redesigned Library's import wizard and items grid need (docs/ui-rewrite/redesign-v2.md §3, audit S1 "the importer fails
on ordinary vendor headers and then accepts suspect rows"):

- suggested column mappings for ordinary vendor headers ("Product Description", "Item #", "Labor/Unit", "Supplier"),
  with sample values, and saved mappings per supplier;
- grouped row issues that never commit silently: duplicate codes, rows with no unit or code, a waste of 0.1 that meant
  10 %, prices that look like totals, $0 / $1 / TBD placeholders, labor priced per GAL (a unit / price-unit mismatch),
  a blank price that would clear a saved one. Each group takes an explicit choice (fix, skip, keep) before Commit;
- every commit is a named batch that can be rolled back while nothing has changed it since;
- a price history / activity log per entry, tags (a "sample" tag marks starter prices), and where an item is used
  (company assemblies, company conditions, open project estimates).

Nothing here invents a price: a fix only skips a row, keeps it as stated, marks it unpriced, rescales a waste the
estimator confirmed, or sets the unit they chose.
"""
from __future__ import annotations

import json
import re
import statistics

import company_library as lib
from costbook_imports import fold

# ── column suggestions ──────────────────────────────────────────────────────────────────────────────────────────────
# Beyond costbook.ALIASES (which auto-map), the headers vendors print. These are SUGGESTIONS: the wizard pre-selects
# them beside sample values and the estimator confirms the mapping; the name column always stays their choice.
_norm = lambda s: re.sub(r'[^a-z0-9]', '', fold(s))   # noqa: E731  (accents folded: "Descripción")
SUGGEST = {
    'name': ('description', 'productdescription', 'itemdescription', 'product', 'productname', 'desc', 'materialdescription',
             'partdescription', 'itemdesc', 'name', 'descr', 'scopedescription', 'descriptionofwork', 'workdescription',
             # a bid-sheet price list heads its names "Item" (after any "Item #" code column is taken) (2026-11-05)
             'item',
             # an installer's labor unit-price sheet names its rows by task
             'task', 'taskdescription', 'scope', 'workitem', 'activity',
             # Spanish, French and Portuguese price lists
             'descripcion', 'nombre', 'producto', 'articulo', 'concepto', 'designation', 'libelle', 'produit', 'article',
             'descricao', 'produto', 'nome', 'artigo'),
    # ... and its cost categories "Type" (Material / Labor / Other)
    'category': ('type', 'costtype', 'costcategory', 'category'),
    'code': ('itemno', 'itemnumber', 'partno', 'partnumber', 'catalogno', 'catalognumber', 'catno', 'productno', 'sku',
             'vendorsku', 'supplierpart', 'mfrpart', 'stockno', 'itemcode', 'code', 'codigo', 'clave', 'referencia',
             'reference', 'ref'),
    'vendor': ('supplier', 'suppliername', 'vendor', 'vendorname', 'distributor', 'proveedor', 'fournisseur', 'fornecedor'),
    'labor_cost': ('laborunit', 'laborperunit', 'laborunitprice', 'labor', 'laborrate', 'installunit', 'laborcost',
                   'laborprice'),
    'material_cost': ('materialunit', 'matunit', 'materialperunit', 'materialunitprice', 'materialcost', 'matcost',
                      'material', 'matl', 'matlcost'),
    # a supplier's net beside its list ("List Price | Contract Price", "List | Mult | Net"): the net is what is paid
    'unit_cost': ('unitprice', 'priceeach', 'costeach', 'netprice', 'priceunit', 'unitcost', 'contractprice', 'yourprice',
                  'yourcost', 'net', 'netcost', 'neteach', 'unitrate', 'contractorprice', 'dealerprice', 'customerprice',
                  'price', 'cost', 'each', 'rate'),
    'unit': ('uom', 'um', 'units', 'purchaseuom', 'unitofmeasure', 'unit', 'per', 'priceper', 'unitper', 'selluom',
             'sellunit', 'priceuom', 'pricingunit', 'orderuom'),
    'suggested_waste': ('waste', 'wastefactor', 'wastepct', 'wastepercent'),
    'cost_code': ('costcode', 'csi', 'csicode', 'phasecode', 'costcodeno'),
    'hours_per_unit': ('laborhours', 'laborhrs', 'hoursperunit', 'hrsunit', 'mhunit', 'manhours',
                       # "Labor Hrs/Unit", "Labor Hours per Unit" (roofing trade check 2026-11-21: dropped, so no hours)
                       'laborhrsunit', 'laborhoursunit', 'laborhrsperunit', 'laborhoursperunit'),
    'aliases': ('aliases', 'alsoknownas', 'aka'),
}
# a supplier's own number for a product: the code only when the file has no item code of the company's own
SUPPLIER_CODES = {'sku', 'skuno', 'sku#', 'vendorsku', 'suppliersku', 'partno', 'partnumber', 'partnum', 'part', 'mfrpart',
                  'mfrpartno', 'manufacturerpart', 'supplierpart', 'vendorpart', 'catalogno', 'catalognumber', 'catno', 'modelno',
                  'model'}
_CODE_HEADER = re.compile(r'^\s*(item|part|product|catalog|cat|stock|model)\s*(#|no\.?|num(ber)?)\s*$', re.I)


def suggest_mapping(kind, headers, detected, profile=None, ambiguous=()):
    """The mapping the wizard pre-selects: a saved supplier mapping when one matches these headers, else what auto-
    detection found plus the ordinary vendor headers above (each header used once; split material / labor columns win
    over a single price column, which the import would refuse beside them). A field detection found ambiguous (two
    columns both name it, e.g. "Price" and "Cost") is never pre-selected: the person chooses which column it is."""
    if profile:
        return {k: v for k, v in profile['mapping'].items() if v in headers}
    ambiguous = set(ambiguous or ())
    if kind != 'items':
        return {k: v for k, v in detected.items() if k not in ambiguous}
    out = {k: v for k, v in detected.items() if k not in ambiguous}
    used = set(out.values())
    for header in headers:
        if 'code' not in out and header not in used and _CODE_HEADER.match(header):
            out['code'] = header
            used.add(header)
    for field, names in SUGGEST.items():
        if field in out or field in ambiguous:
            continue
        for name in names:
            hit = [h for h in headers if h not in used and _norm(h) == name]
            if len(hit) == 1:
                out[field] = hit[0]
                used.add(hit[0])
                break
    # "Item | Description | Unit | Price": with the names under Description, the Item column holds the codes. It is the
    # company's own item code, so it is the code beside a supplier's SKU or part number too (tester 2026-12-16: "Item,
    # Description, ..., SKU" saved SK1 as the code and lost EX-1)
    if 'name' in out and ('code' not in out or _norm(out['code']) in SUPPLIER_CODES):
        item = [h for h in headers if h not in used and _norm(h) in ('item', 'items', 'itemid')]
        if len(item) == 1:
            out['code'] = item[0]
            used.add(item[0])
    if ('material_cost' in out or 'labor_cost' in out) and 'unit_cost' in out and 'unit_cost' not in detected:
        price = out.pop('unit_cost')
        # "Net Price ($)" beside "Labor ($)": the price column is the row's material price, the labor column its labor.
        # Dropping it (the import refuses a price beside split costs) left every row a labor item priced at the labor
        # rate and no material at all (casework check 2026-11-21).
        if 'labor_cost' in out and 'material_cost' not in out:
            out['material_cost'] = price
    if ('material_cost' in out or 'labor_cost' in out) and 'category' not in detected:
        out.pop('category', None)   # a grouping column beside split costs, which the import would refuse beside them
    # a lone bare "Material" / "Labor" column is not a cost (the same rule costbook.preview applies)
    split = [f for f in ('material_cost', 'labor_cost') if f in out]
    if len(split) == 1 and _norm(out[split[0]]) in ('material', 'labor') and split[0] not in detected:
        out.pop(split[0])
    return out


def samples(headers, rows, limit=3):
    """A few display values per column for the mapping step."""
    out = {h: [] for h in headers}
    for _, cells in rows[:200]:
        for i, h in enumerate(headers):
            if i < len(cells) and len(out[h]) < limit:
                v = cells[i]
                if v is None or v == '' or not isinstance(v, (str, int, float)):
                    continue
                out[h].append(str(v)[:40])
        if all(len(v) >= limit for v in out.values()):
            break
    return out


# ── mapping profiles per supplier ───────────────────────────────────────────────────────────────────────────────────
def _profiles_path():
    return lib.root() / 'costbook_mappings.json'


def _signature(headers):
    return '|'.join(sorted(h.strip().casefold() for h in headers))


def profiles():
    try:
        data = json.loads(_profiles_path().read_text())
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def profile_for(kind, headers):
    sig = _signature(headers)
    return next((p for p in profiles() if p.get('kind') == kind and p.get('signature') == sig), None)


def save_profile(kind, name, headers, mapping, *, by=''):
    name = re.sub(r'[\x00-\x1f\x7f]', '', str(name or '')).strip()[:80]
    if not name:
        raise lib.LibraryError(422, 'name the supplier this mapping is for')
    if not isinstance(mapping, dict) or not mapping or any(v not in headers for v in mapping.values()):
        raise lib.LibraryError(422, 'a saved mapping must name columns of this file')
    rows = [p for p in profiles() if not (p.get('kind') == kind and (p.get('signature') == _signature(headers)
                                                                     or p.get('name', '').casefold() == name.casefold()))]
    entry = {'id': lib._new_id(), 'kind': kind, 'name': name,
             'signature': _signature(headers), 'headers': list(headers), 'mapping': dict(mapping), 'by': by,
             'updated_at': lib._now()}
    rows.insert(0, entry)
    lib._write_json(_profiles_path(), rows[:200])
    return entry


def delete_profile(profile_id):
    rows = profiles()
    keep = [p for p in rows if p.get('id') != profile_id]
    if len(keep) == len(rows):
        raise lib.LibraryError(404, 'saved mapping not found')
    lib._write_json(_profiles_path(), keep)


# ── row issues ──────────────────────────────────────────────────────────────────────────────────────────────────────
PLACEHOLDER_TEXT = re.compile(r'^\s*(tbd|tba|n/?a|na|call|call for price|quote|see quote|\?+|-+|x+|pending|price tbd)\s*$', re.I)
PLACEHOLDER_NUMBERS = {1.0, 0.01, 999.0, 9999.0, 99999.0, 999999.0}
CONTAINER_UNITS = {'gal', 'qt', 'pail', 'bucket', 'box', 'bx', 'case', 'cs', 'roll', 'rl', 'bag', 'tube', 'carton',
                   'ctn', 'can', 'kit', 'pallet', 'drum', 'pkg', 'package', 'cartridge'}
_UNIT_FAMILY = {'sf': 'area', 'sy': 'area', 'sq': 'area', 'm2': 'area', 'lf': 'linear', 'm': 'linear', 'ea': 'count',
                'cy': 'volume', 'cf': 'volume', 'm3': 'volume'}
_NOTE_UNIT = re.compile(r'(?:per|/)\s*(sf|sq\.?\s*ft|lf|lin\.?\s*ft|sy|ea|each)\b|\b(sf|lf|sy)\s+labor\b', re.I)

ISSUE_TYPES = {
    'duplicate_code': {
        'title': 'Same code on more than one row',
        'detail': 'Estimates find prices by name and code, so two rows with one code compete for the same lines.',
        'actions': [('skip', 'Keep the first row only'), ('update', 'Keep the last row only'), ('create', 'Keep every row as its own item')]},
    'library_duplicate': {
        'title': 'Code already in your library under another name',
        'detail': 'The file names this code differently from the item you already have.',
        'actions': [('update', 'Update the existing item'), ('create', 'Add as a new item'), ('skip', 'Skip these rows')]},
    'item_match': {
        'title': 'Rows that may already be in your library',
        'detail': 'No item has this exact name, but these library items are close (same cost type and unit, a shared '
                  'code, alias or most of the name). Pick the item a row is, or add it as a new item.',
        'actions': [('use', 'Use the library item'), ('create', 'Add as new items'), ('skip', 'Skip these rows')]},
    'missing_unit': {
        'title': 'Rows with no unit',
        'detail': 'Without a unit the item would come in as EA and price the wrong quantity.',
        'actions': [('set', 'Set the unit'), ('ea', 'They really are EA'), ('skip', 'Skip these rows')]},
    'missing_code': {
        'title': 'Rows with no code',
        'detail': 'The rest of the list has codes; these rows can only be matched by name.',
        'actions': [('keep', 'Import them without a code'), ('skip', 'Skip these rows')]},
    'waste_fraction': {
        'title': 'Waste written as a fraction',
        'detail': 'Waste is a percentage here. 0.1 reads as one tenth of a percent.',
        'actions': [('percent', 'Use them as percentages (0.1 → 10 %)'), ('keep', 'Keep them as stated')]},
    'total_like': {
        'title': 'Prices that look like totals',
        'detail': 'These are far above the rest of the list (or the saved price) — a line total in the unit-price column?',
        'actions': [('unpriced', 'Import them as needs price'), ('keep', 'They are unit prices'), ('skip', 'Skip these rows')]},
    'placeholder': {
        'title': 'Placeholder prices',
        'detail': '$1, 999 or TBD is usually a stand-in, not a price. A placeholder never prices a bid unseen. A $0.00 is a real price (no charge).',
        'actions': [('unpriced', 'Import them as needs price'), ('keep', 'They are real prices'), ('skip', 'Skip these rows')]},
    'unit_mismatch': {
        'title': 'Labor priced per container unit',
        'detail': 'Labor is installed per measured unit (SF, LF, EA). Labor per GAL or BOX usually means the price unit and '
                  'the purchase unit got mixed up.',
        'actions': [('set', 'Set the labor unit'), ('keep', 'Keep the unit as stated'), ('skip', 'Skip these rows')]},
    'container_coverage': {
        'title': 'Sold per container with no coverage',
        'detail': 'A bag, pail, kit, roll, box or carton price orders measured SF or LF only through its coverage (how much '
                  'one covers). Without one, estimate lines using these items wait for a quantity. Look up the '
                  'manufacturer\'s published coverage on a row, or import them without one.',
        'actions': [('keep', 'Import without coverage'), ('skip', 'Skip these rows')],
        'default': 'keep'},
    'left_out': {
        'title': 'Rows left out',
        'detail': 'Subtotal and total lines, section headings, notes, and rows the file holds no value for are not cost '
                  'entries. They stay out of the library unless you bring them in.',
        'actions': [('skip', 'Leave them out'), ('import', 'Import them anyway')],
        'default': 'skip'},
    'ambiguous_price': {
        'title': 'More than one price on a line',
        'detail': 'The line states two amounts (a correction, a list and a net price, a price and a total). The last '
                  'one is shown; confirm it, or bring the row in to price it yourself.',
        'actions': [('keep', 'Use the price shown'), ('unpriced', 'Import as needs price'), ('skip', 'Skip these rows')]},
    'uncertain': {
        'title': 'Read uncertainly from a scan or photo',
        'detail': 'Text recognition was not sure of some characters on these rows. Compare them with the original.',
        'actions': [('keep', 'They match the original'), ('unpriced', 'Import as needs price'), ('skip', 'Skip these rows')]},
    'unit_conflict': {
        'title': 'Price written with a different unit',
        'detail': 'The price cell names a unit ("$6.10 per SF") that differs from the Unit column.',
        'actions': [('price_unit', 'Use the unit written with the price'), ('keep', 'Use the Unit column'),
                    ('skip', 'Skip these rows')]},
    'day_rate': {
        'title': 'Crew-day rates',
        'detail': 'Labor is priced per hour. A crew-day rate becomes an hourly crew rate: the day rate divided by the '
                  'hours in the day. The rate is all-in (no burden or fringe is added on top).',
        'actions': [('hourly', 'Convert: day rate ÷ hours per day'), ('set', 'Set the hours per day'),
                    ('skip', 'Skip these rows')]},
    'blank_price': {
        'title': 'Blank prices for items you have priced',
        'detail': 'A blank cell can mean "no change" or "this price no longer applies".',
        'actions': [('keep', 'Keep the saved price (no change)'), ('clear', 'Clear it (needs price)')],
        'default': 'clear'},
}
# the order the wizard lists them in: what changes money first
ORDER = ['ambiguous_price', 'uncertain', 'day_rate', 'placeholder', 'total_like', 'unit_conflict', 'unit_mismatch',
         'waste_fraction', 'duplicate_code', 'library_duplicate', 'item_match', 'missing_unit', 'missing_code', 'blank_price',
         'container_coverage', 'left_out']


def parse_resolutions(raw):
    """{type: {action, value?}} and row overrides {"type:row[:category]": {...}} from the wizard."""
    if raw in (None, ''):
        return {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raise lib.LibraryError(422, 'resolutions must be a JSON object')
    if not isinstance(raw, dict) or len(raw) > 2000:
        raise lib.LibraryError(422, 'resolutions must be an object of issue choices')
    out = {}
    for key, value in raw.items():
        kind = str(key).split(':')[0]
        if kind not in ISSUE_TYPES:
            raise lib.LibraryError(422, f'unknown issue type {kind}')
        if isinstance(value, str):
            value = {'action': value}
        if not isinstance(value, dict) or value.get('action') not in {a for a, _ in ISSUE_TYPES[kind]['actions']}:
            raise lib.LibraryError(422, f'choose one of the offered fixes for {kind}')
        limit = 64 if kind == 'item_match' else 20   # an item id, not a unit
        out[str(key)] = {'action': value['action'], **({'value': str(value['value'])[:limit]} if value.get('value') not in (None, '') else {})}
    for key, value in out.items():
        if value['action'] == 'use' and not value.get('value'):
            raise lib.LibraryError(422, 'choose which library item the row is')
        if value['action'] == 'set' and not value.get('value'):
            raise lib.LibraryError(422, 'enter the hours per day' if key.startswith('day_rate') else 'choose the unit to set')
    return out


class Review:
    """Collects the grouped issues of one preview and answers which fix applies to a row."""

    def __init__(self, resolutions):
        self.resolutions = resolutions or {}
        self.groups = {}

    def choice(self, kind, row, category):
        r = self.resolutions
        return (r.get(f'{kind}:{row}:{category or ""}') or r.get(f'{kind}:{row}') or r.get(kind)
                or ({'action': ISSUE_TYPES[kind]['default'], 'auto': True} if ISSUE_TYPES[kind].get('default') else None))

    def add(self, kind, row, category, *, name='', code='', value=None, suggestion=None, item_id='', note='', candidates=None):
        group = self.groups.setdefault(kind, {'type': kind, **{k: v for k, v in ISSUE_TYPES[kind].items() if k != 'actions'},
                                              'actions': [{'id': a, 'label': l} for a, l in ISSUE_TYPES[kind]['actions']],
                                              'rows': []})
        chosen = self.choice(kind, row, category)
        group['rows'].append({'row': row, 'category': category or '', 'name': name, 'code': code, 'value': value,
                              'suggestion': suggestion, 'id': item_id, 'note': note,
                              **({'candidates': candidates} if candidates is not None else {}),
                              'action': chosen['action'] if chosen else None,
                              **({'value_set': chosen['value']} if chosen and chosen.get('value') else {})})
        return chosen

    def result(self):
        out = []
        for kind in ORDER:
            group = self.groups.get(kind)
            if not group:
                continue
            group['rows'].sort(key=lambda r: (r['row'] if isinstance(r['row'], int) else 0, r['category']))
            group['resolution'] = (self.resolutions.get(kind) or {}).get('action') or ISSUE_TYPES[kind].get('default')
            group['resolved'] = all(r['action'] for r in group['rows'])
            group['count'] = len(group['rows'])
            out.append(group)
        return out


def unresolved(issues):
    return [g for g in issues or [] if not g.get('resolved')]


def conflict_rows(issues):
    return len({(r['row'], r['category']) for g in unresolved(issues) for r in g['rows'] if not r['action']})


def is_placeholder_text(value):
    return isinstance(value, str) and bool(PLACEHOLDER_TEXT.match(value))


def note_unit(text):
    m = _NOTE_UNIT.search(text or '')
    if not m:
        return ''
    word = (m.group(1) or m.group(2) or '').lower().replace(' ', '').replace('.', '')
    return {'sqft': 'sf', 'linft': 'lf', 'each': 'ea'}.get(word, word)


def unit_family(unit):
    return _UNIT_FAMILY.get(str(unit or '').lower())


def outliers(prices, factor=25.0, floor=500.0):
    """Row keys whose price is far above the median of the rest of the file (≥ 4 priced rows)."""
    values = [v for v in prices.values() if v and v > 0]
    if len(values) < 4:
        return set()
    median = statistics.median(values)
    return {k for k, v in prices.items() if v and v >= floor and median > 0 and v >= factor * median}


# ── tags (sample marks) ─────────────────────────────────────────────────────────────────────────────────────────────
def _tags_path():
    return lib.root() / 'costbook_tags.json'


def tags():
    try:
        data = json.loads(_tags_path().read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _clean_tag(tag):
    return re.sub(r'[\x00-\x1f\x7f,]', '', str(tag or '')).strip().lower()[:40]


def set_tags(ids, add=(), remove=()):
    """Add / remove tags on cost items (a bulk action). "sample" marks starter prices that are not the company's."""
    add = [t for t in (_clean_tag(x) for x in (add or [])) if t]
    remove = {t for t in (_clean_tag(x) for x in (remove or [])) if t}
    if not isinstance(ids, list) or not ids or len(ids) > 20000:
        raise lib.LibraryError(422, 'choose the items to tag')
    data = tags()
    for item_id in ids:
        lib.check_id(str(item_id), allow_builtin=False)
        current = [t for t in data.get(item_id, []) if t not in remove]
        for t in add:
            if t not in current:
                current.append(t)
        if current:
            data[item_id] = current[:20]
        else:
            data.pop(item_id, None)
    lib._write_json(_tags_path(), data)
    import costbook   # "sample" is the item's own flag too (readiness and price lines read it)
    if 'sample' in add:
        costbook.set_sample_flag(list(ids), True)
    if 'sample' in remove:
        costbook.set_sample_flag(list(ids), False)
    return {i: data.get(i, []) for i in ids}


# A price under one cent ($0.00) is a price only when someone said so (W9): an import's explicit 0 is "intentionally free"
# (the drop asks "It really is free"; a costbook import's 0 states it), and the Library's own "It really is free" / "The
# price is right" says it of a $0 or sub-cent price typed there. The answer is this tag on the item
# (frontend lib/libraryItems.js CONFIRMED_TAG); a price that changes afterwards loses it.
CONFIRMED_TAG = 'price confirmed'


def price_changed(ids, confirmed=()):
    """Items whose price just changed: the "price confirmed" mark goes, except on `confirmed` (an import's explicit 0)."""
    ids, confirmed = list(ids or []), set(confirmed or ())
    data = tags()
    changed = False
    for i in ids:
        have = data.get(i, [])
        want = [t for t in have if t != CONFIRMED_TAG] + ([CONFIRMED_TAG] if i in confirmed else [])
        if want != have:
            changed = True
            if want:
                data[i] = want[:20]
            else:
                data.pop(i, None)
    if changed:
        lib._write_json(_tags_path(), data)


def clear_sample(ids):
    """A price the company states replaces the starter price: its "sample" mark goes."""
    import costbook
    costbook.set_sample_flag(list(ids), False)
    data = tags()
    hit = [i for i in ids if 'sample' in data.get(i, [])]
    if hit:
        for i in hit:
            data[i] = [t for t in data[i] if t != 'sample']
            if not data[i]:
                data.pop(i)
        lib._write_json(_tags_path(), data)


# ── history / activity ──────────────────────────────────────────────────────────────────────────────────────────────
TRACKED = ('name', 'code', 'category', 'unit', 'unit_cost', 'vendor', 'suggested_waste', 'coverage', 'hours_per_unit',
           'cost_code', 'base_wage', 'burden_pct', 'fringe', 'rate', 'period', 'units_per_hour', 'rate_pct', 'labor_label',
           'crew_id', 'taxable')


def _history_path():
    return lib.root() / 'costbook_history.jsonl'


def record(kind, before, after, *, source, by='', batch='', batch_name=''):
    """Append what changed on one entry. Never raises: a full disk must not undo a saved price."""
    entry_id = (after or before or {}).get('id')
    if not entry_id:
        return
    changes = {}
    for field in TRACKED:
        a, b = (before or {}).get(field), (after or {}).get(field)
        if a != b and not (before is None and b in (None, '', [], False, 0) and field not in ('unit_cost', 'name')):
            changes[field] = [a, b]
    if not changes and before is not None and after is not None:
        return
    line = {'at': lib._now(), 'kind': kind, 'id': entry_id, 'name': (after or before).get('name', ''),
            'action': 'added' if before is None else 'deleted' if after is None else 'changed',
            'changes': changes, 'source': source, 'by': by, **({'batch': batch} if batch else {}),
            **({'batch_name': batch_name} if batch_name else {})}
    try:
        with open(_history_path(), 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(line, ensure_ascii=False) + '\n')
    except OSError:
        pass


def history(kind, entry_id, limit=200):
    out = []
    try:
        with open(_history_path(), encoding='utf-8') as fh:
            for raw in fh:
                try:
                    line = json.loads(raw)
                except ValueError:
                    continue
                if line.get('kind') == kind and line.get('id') == entry_id:
                    out.append(line)
    except OSError:
        pass
    return list(reversed(out))[:limit]


# ── import batches and roll-back ────────────────────────────────────────────────────────────────────────────────────
def _records():
    folder = lib.root() / 'costbook_imports'
    if not folder.exists():
        return []
    out = []
    for path in folder.glob('*/preview.json'):
        try:
            out.append(json.loads(path.read_text()))
        except (OSError, ValueError):
            continue
    return out


def batches(limit=100):
    """Committed imports and reviewed edits, newest first, with what a roll-back would do."""
    rows = []
    for rec in _records():
        if not rec.get('committed_at'):
            continue
        rows.append({'id': rec['preview_id'], 'name': rec.get('batch_name') or ('Reviewed table edits' if rec.get('grid_origin') else rec.get('filename', 'Import')),
                     'filename': rec.get('filename', ''), 'kind': rec.get('kind'), 'by': rec.get('by', ''),
                     'committed_at': rec['committed_at'], 'added': rec.get('added', 0), 'changed': rec.get('changed', 0),
                     'unchanged': rec.get('unchanged', 0), 'grid': bool(rec.get('grid_origin')),
                     'mapping_profile': rec.get('mapping_profile', ''),
                     'rolled_back_at': rec.get('rolled_back_at'), 'rolled_back_by': rec.get('rolled_back_by', ''),
                     'issues_fixed': sum(g.get('count', 0) for g in rec.get('issues') or [])})
    rows.sort(key=lambda r: r['committed_at'], reverse=True)
    return rows[:limit]


def rollback(preview_id, *, by=''):
    """Undo one committed batch: entries it added are removed and entries it changed get their earlier values back —
    only while nothing has changed them since (a later edit is never overwritten)."""
    import costbook
    lib.check_id(preview_id, allow_builtin=False)
    folder = lib.root() / 'costbook_imports' / preview_id
    with costbook._LOCK:
        try:
            rec = json.loads((folder / 'preview.json').read_text())
        except (OSError, ValueError):
            raise lib.LibraryError(404, 'import batch not found')
        if not rec.get('committed_at'):
            raise lib.LibraryError(409, 'this import was never committed')
        if rec.get('rolled_back_at'):
            raise lib.LibraryError(409, 'this import was already rolled back')
        kind = rec['kind']
        book = costbook.load()
        changed_since = []
        plan = []
        for change in rec.get('diff', []):
            if change['state'] == 'unchanged':
                continue
            after = change['after']
            now = book[kind].get(after['id'])
            if now != after:
                changed_since.append(after.get('name') or after['id'])
                continue
            plan.append(change)
        if changed_since:
            shown = ', '.join(changed_since[:5]) + ('…' if len(changed_since) > 5 else '')
            raise lib.LibraryError(409, f'{len(changed_since)} entr{"y was" if len(changed_since) == 1 else "ies were"} changed '
                                        f'after this import ({shown}); roll back would overwrite that work. Edit them by hand instead.')
        for change in plan:
            if change['before'] is None:
                book[kind].pop(change['after']['id'], None)
            else:
                book[kind][change['after']['id']] = change['before']
        try:
            costbook.resolve_references(book)
            costbook.validate_references(book)
        except lib.LibraryError as exc:
            raise lib.LibraryError(409, f'roll back would break a reference ({exc.message}); remove what uses these entries first')
        lib._write_json(costbook._path(), book)
        rec['rolled_back_at'] = lib._now()
        rec['rolled_back_by'] = by
        lib._write_json(folder / 'preview.json', rec)
        for change in plan:
            record(kind, change['after'], change['before'], source='rollback', by=by, batch=preview_id,
                   batch_name=rec.get('batch_name', ''))
    return {'id': preview_id, 'restored': sum(1 for c in plan if c['before'] is not None),
            'removed': sum(1 for c in plan if c['before'] is None), 'revision': costbook.revision(book)}


# ── where an item is used ───────────────────────────────────────────────────────────────────────────────────────────
def usage():
    """{items: {id: {assemblies: [...], conditions: [...], projects: [...]}}} — company assemblies whose components link
    the item, company conditions priced from it, and open (not yet submitted) projects whose estimate lines are priced
    from it (linked, or matched by its name)."""
    import costbook
    book = costbook.load()
    items = book['items']
    out = {item_id: {'assemblies': [], 'conditions': [], 'projects': []} for item_id in items}
    by_name = {}
    for item in items.values():
        for name in [item.get('name'), *(item.get('aliases') or [])]:
            key = str(name or '').strip().lower()
            if key:
                by_name.setdefault(key, set()).add(item['id'])
    for template in lib.list_templates('assembly'):
        if template.get('builtin'):
            continue
        for component in template.get('components', []):
            ref = component.get('cost_item_ref')
            if ref in out and not any(a['id'] == template['id'] for a in out[ref]['assemblies']):
                out[ref]['assemblies'].append({'id': template['id'], 'name': template.get('name', '')})
    try:
        import condition_library
        for entry in condition_library.list_entries():
            pricing = entry.get('pricing') or {}
            refs = {pricing.get('item_id'), pricing.get('labor_item_id')} | {r.get('cost_item_ref') for r in pricing.get('rows') or []}
            for ref in refs:
                if ref in out:
                    out[ref]['conditions'].append({'id': entry['id'], 'tag': entry.get('tag', ''), 'trade': entry.get('trade', '')})
    except Exception:  # noqa: BLE001 - the condition library is optional to this read
        pass
    try:
        import store
        from modules.estimator_guide.pipeline import bid_is_locked
        for project in store.list_projects():
            pid = project.get('id') or project.get('project_id')
            # sandbox copies of a demo project are not the company's open estimates
            if not pid or bid_is_locked(project) or str(pid).startswith('sandbox-') or project.get('sandbox'):
                continue
            path = store._project_file(pid).parent / 'model.json'
            try:
                model = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            hits = {}
            for line in model.get('estimate_lines') or []:
                ref = line.get('cost_item_ref')
                ids = {ref} if ref in out else by_name.get(str(line.get('item') or '').strip().lower(), set())
                for item_id in ids:
                    hits[item_id] = hits.get(item_id, 0) + 1
            for item_id, lines in hits.items():
                out[item_id]['projects'].append({'id': pid, 'name': project.get('name') or pid, 'lines': lines})
    except Exception:  # noqa: BLE001
        pass
    return {'items': out}
