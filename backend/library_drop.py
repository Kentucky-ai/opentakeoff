"""The Library's one drop box: every file with the company's own prices in it, sorted, read and reviewed on one page,
then written as one batch (docs/library-import/design.md).

    POST /api/library/drop                 {intake_ids}  files already sent through the company-file upload
    GET  /api/library/drop/{id}            the drop: files, rows, what old bids taught, paid prices, totals
    POST /api/library/drop/{id}/rows       the person's fixes for rows ("same item", "add as new", a price, skip)
    POST /api/library/drop/{id}/learned    which learned values become company defaults
    POST /api/library/drop/{id}/read-with-ai   the leftovers a model may read (sign-in, capped per company per day)
    POST /api/library/drop/{id}/accept     one batch: items, labor, defaults, paid prices
    POST /api/library/drop/{id}/undo       roll the batch back
    POST /api/library/drop/{id}/cancel     Cancel on the review (nothing was saved; the review does not come back)
    GET  /api/library/drops                recent drops (?open=1: the caller's review still open, for a reload)
    GET  /api/library/price-pack           everything priced, as a file a colleague drops in (.otprices)
    POST /api/library/labor-sentence       "3 guys hang 1,200 SF a day at $85 an hour" -> $1.70 per SF, with the math
    POST /api/library/remember-price       a price typed on an estimate, saved to the Library with its source
    GET  /api/library/similar              close Library items for a name, the price converted to the asked unit

Reading is rules only (library_sort, library_docs, the existing costbook readers and staging). A model is used only on
request, only for files the rules could not read, and only on the text the rules left (library_ai below). Importing is
free; it changes the company Library, so it needs a company admin, as every Library write does.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import logging
import re
import shutil
import threading
import time
import uuid
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

import company_library as lib
import costbook
import library_docs as docs
import library_match as match
import library_sort as sort
import library_units as units
from deps import current_user, require_auth
from library_api import _admin

log = logging.getLogger('spline.library_drop')
router = APIRouter(dependencies=[Depends(require_auth)])

MAX_FILES = 60
MAX_ROWS = 20_000
MAX_SHEETS = 40
MAX_UNPACKED = 40 * 1024 * 1024   # what a workbook may expand to before it is read
SHEET_BUDGET_S = 30.0       # a workbook's sheets are read for at most this long; the rest are named in a note
PACK_FORMAT = 'opentakeoff.price-pack.v1'
SPREADSHEETS = ('.xlsx', '.xlsm', '.xls', '.xlsb', '.ods', '.csv', '.tsv')
DOCUMENTS = ('.pdf', '.png', '.jpg', '.jpeg', '.webp', '.tif', '.tiff', '.bmp', '.gif', '.heic', '.heif')
BULK_UNITS = {'msf', 'mbf', 'ton', 'sq', 'cy', 'ls'}
_ID = re.compile(r'^[a-f0-9]{32}$')
_LOCK = threading.RLock()
_THREADS: dict[str, threading.Thread] = {}


# ── storage ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _folder(drop_id: str) -> Path:
    if not _ID.fullmatch(str(drop_id or '')):
        raise HTTPException(404, 'Drop not found')
    return lib.root() / 'drops' / drop_id


def load(drop_id: str) -> dict:
    data = lib._read_json(_folder(drop_id) / 'drop.json', {})
    if not data:
        raise HTTPException(404, 'Drop not found')
    return data


def save(drop: dict) -> None:
    lib._write_json(_folder(drop['id']) / 'drop.json', drop)


def _person(user: dict) -> str:
    from estimating_workspace import person
    return person(user)


# ── one file ──────────────────────────────────────────────────────────────────────────────────────────────────────
GENERIC_SHEET = re.compile(r'^(sheet\s*\d*|page\s*\d*|text.*|price ?list|prices?|pricing|data|export|report|table\s*\d*|'
                           r'tab\s*\d*|items?)$', re.I)


def human_name(filename) -> str:
    """"drywall_framing_prices.xlsx" -> "Drywall framing prices"; a name already written for people stays as it is."""
    stem = Path(str(filename)).stem.strip()
    if '_' in stem or (stem.islower() and '-' in stem):
        stem = re.sub(r'[_-]+', ' ', stem).strip()
        stem = stem[:1].upper() + stem[1:]
    return stem[:80] or 'Price list'


def _source_for(kind, head, filename, sheet=''):
    """The `source` an item read from this file carries: the document's own date, else today."""
    stem = human_name(filename)
    vendor = (head or {}).get('vendor') or ''
    ref = (head or {}).get('ref') or ''
    day = (head or {}).get('date') or docs.today()
    label = {
        'quote': f'{vendor or stem} quote{" " + ref if ref else ""}',
        'invoice': f'{vendor or stem} invoice{" " + ref if ref else ""}',
        'bid': f'Old bid {vendor + " " if vendor else ""}{ref or stem}'.strip(),
        'bid_tab': f'Bid tab {ref or stem}, low bid',
        'accounting': 'QuickBooks',
        'catalog': stem,
        'pack': 'Price pack',
    }.get(kind, stem + (f', {sheet}' if sheet and not GENERIC_SHEET.match(sheet) and sheet.lower() not in stem.lower() else ''))
    src = {'kind': {'prices': 'list', 'qb_items': 'accounting', 'qb_purchases': 'accounting', 'bid_tab': 'bid'}.get(kind, kind),
           'label': label.strip(), 'as_of': day, 'doc': filename[:200], 'dated': bool((head or {}).get('date'))}
    if src['kind'] not in costbook.SOURCE_KINDS:
        src['kind'] = 'list'
    if vendor and kind in ('quote', 'invoice'):
        src['vendor'] = vendor
    if ref:
        src['ref'] = ref
    if (head or {}).get('valid_until') and kind == 'quote':
        src['valid_until'] = head['valid_until']
    return src


def _sheets(data: bytes, filename: str):
    """(sheet name, header row, headers, rows, title text above the header, flags) for each sheet of a workbook."""
    import costbook_imports as ci
    first = ci.options(data, filename, max_bytes=costbook.MAX_BYTES)
    names = first.get('sheets') or ['']
    out = []
    if len(names) > MAX_SHEETS:
        out.append(('', 0, [], [], '', {'skipped': len(names) - MAX_SHEETS}))
        names = names[:MAX_SHEETS]
    started = time.monotonic()
    for i, name in enumerate(names):
        if time.monotonic() - started > SHEET_BUDGET_S:
            out.append(('', 0, [], [], '', {'skipped': len(names) - i, 'slow': True}))
            break
        try:
            opts = ci.options(data, filename, max_bytes=costbook.MAX_BYTES, sheet=name) if name else first
            header_row = opts.get('header_row') or 1
            table = ci.read(data, filename, kind='items', max_bytes=costbook.MAX_BYTES, max_rows=MAX_ROWS,
                            sheet=name or None, header_row=header_row)
            title = ''
            if header_row > 1:
                try:
                    top = ci.read(data, filename, kind='items', max_bytes=costbook.MAX_BYTES, max_rows=header_row,
                                  sheet=name or None, header_row=1)
                    title = ' '.join(str(h) for h in top.headers if h and not str(h).startswith('Column ')) + ' ' + ' '.join(
                        str(c) for _, cells in top.rows[:header_row] for c in cells if c not in (None, '', ci.MISSING))
                except lib.LibraryError:
                    pass
            if not title.strip():
                title = _top_text(data, filename, name, header_row)
            flags = dict(table.row_flags or {})
            flags['_percent'] = set(table.percent_cells or ())
            out.append((name, header_row, table.headers, table.rows, title, flags))
        except lib.LibraryError as exc:
            plain = _formula_sheet(data, filename, name) if 'formula' in exc.message else None
            out.append(plain if plain else (name, 0, [], [], '', {'error': exc.message}))
    return out


def _top_text(data: bytes, filename: str, sheet: str, header_row: int) -> str:
    """The words above a sheet's header row ("Price list dated 01/01/2020", "Effective 3/1/2026")."""
    suffix = Path(filename).suffix.lower()
    try:
        if suffix in ('.csv', '.tsv', '.txt'):
            text = data[:20000].decode('utf-8-sig', 'replace')
            return ' '.join(text.splitlines()[:max(0, header_row - 1)])[:600]
        if suffix in ('.xlsx', '.xlsm'):
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
            try:
                ws = wb[sheet] if sheet else wb.worksheets[0]
                out = []
                for i, row in enumerate(ws.iter_rows(values_only=True)):
                    if i >= max(0, header_row - 1) or i > 30:
                        break
                    out += [str(c) for c in row if c not in (None, '')]
                return ' '.join(out)[:600]
            finally:
                wb.close()
    except Exception:   # noqa: BLE001 - a title is a courtesy
        return ''
    return ''


def _size_cols(headers, name_col, unit_col, price_cols):
    """Columns that tell one product from another of the same name (Size, Length, Gauge, Type, Color)."""
    return [i for i, h in enumerate(headers) if re.fullmatch(r'\s*(size|dia\.?|diameter|length|gauge|ga\.?|thickness|width|color|'
                                                             r'finish|type)\s*', str(h or ''), re.I)
            and i not in (name_col, unit_col) and i not in (price_cols or [])]


def _hcol(headers, *patterns):
    low = [str(h or '').strip().lower() for h in headers]
    for rx in patterns:
        for i, h in enumerate(low):
            if re.fullmatch(rx, h):
                return i
    return None


def _cell_num(cells, i):
    if i is None or i >= len(cells) or cells[i] in (None, ''):
        return None
    v = cells[i]
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    return docs.money(str(v))


def _sheet_math(r: dict, cells, headers, price_cols) -> dict:
    """A sheet's own arithmetic against the price read: a "Per" column (C, M), and Qty x Price = Ext. Extended dollars in
    the price column are divided by the quantity; a price per hundred is divided; anything that does not add up waits."""
    looks = list(r.get('look_types') or [])
    per_col = _hcol(headers, r'per', r'price per', r'per unit')
    price_col = price_cols[0] if price_cols else None
    raw = _cell_num(cells, price_col)
    if per_col is not None and raw is not None and r.get('unit_cost') is not None and abs(r['unit_cost'] - raw) < 1e-9:
        per_word = str(cells[per_col] if per_col < len(cells) else '' or '').strip()
        base, divisor = units.read_unit(per_word)
        if divisor > 1:
            per, unit, note = units.per_one(raw, per_word, r.get('name'))
            r['unit_cost'], r['note'] = round(per, 6), note
            if unit and (not r.get('unit') or r['unit'] in ('ea', '') or units.read_unit(r['unit'])[1] > 1):
                r['unit'] = unit
            elif r.get('unit') in ('ft', 'lf'):
                r['unit'] = 'lf'
    qty = _cell_num(cells, _hcol(headers, r'qty\.?', r'quantity', r'qty ordered', r'qty shipped', r'shipped'))
    ext_col = _hcol(headers, r'ext\.?', r'extended', r'ext\.? price', r'ext\.? amount', r'amount', r'line total', r'total', r'total \$',
                    r'total price', r'extension')
    ext = _cell_num(cells, ext_col) if ext_col != price_col else None
    uc = r.get('unit_cost')
    close = lambda a, b: abs(a - b) <= max(0.02, 0.005 * abs(b))
    if qty and qty > 0 and ext and uc is not None:
        if close(qty * uc, ext):
            r['math'] = 'ok'
        elif raw is not None and any(close(qty * raw / d, ext) for d in (100, 1000)):
            d = next(d for d in (100, 1000) if close(qty * raw / d, ext))
            per, unit, note = units.per_one(raw, 'C' if d == 100 else 'M', r.get('name'))
            r['unit_cost'], r['note'], r['math'] = round(per, 6), f'Quantity x price matches the line total only per {"hundred" if d == 100 else "thousand"}', 'ok'
            if unit and r.get('unit') in ('', 'ea', 'c', 'm'):
                r['unit'] = unit
        elif raw is not None and close(raw, ext) and abs(qty - 1) > 1e-9:
            r['unit_cost'], r['math'] = round(ext / qty, 6), 'ok'
            r['note'] = f'The price column holds the line total ({units.money(ext)} for {qty:g}); read as {units.money(ext / qty)} each'
        elif raw is not None and close(qty * raw, ext):
            r['unit_cost'], r['math'] = raw, 'ok'      # the price was right as written; a unit read divided it
        else:
            r['math'] = 'mismatch'
            looks.append('math')
    elif qty and qty > 1 and uc is not None and price_col is not None and re.search(r'total|amount|ext', str(headers[price_col] or ''), re.I):
        # only a "Total" column with a quantity: line total or unit price? asked, never guessed
        r['price_text'] = f'{units.money(uc)} (total) or {units.money(uc / qty)} each'
        r['qty'] = qty
        looks.append('total_or_unit')
    if uc is not None and abs(uc) < 1e-9:
        looks.append('zero_price')
    r['look_types'] = list(dict.fromkeys(looks))
    return r


def _formula_sheet(data: bytes, filename: str, sheet: str):
    """A sheet whose every row has a formula with no saved value (a "Total" column never recalculated) still has its
    typed columns: read the values that are there; the formula cells read as empty."""
    if Path(filename).suffix.lower() not in ('.xlsx', '.xlsm'):
        return None
    try:
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        ws = wb[sheet] if sheet else wb.worksheets[0]
        grid = [list(r) for _, r in zip(range(MAX_ROWS + 50), ws.iter_rows(values_only=True))]
        wb.close()
    except Exception:   # noqa: BLE001 - the plain refusal stands
        return None
    header_at = next((i for i, r in enumerate(grid[:30]) if sum(1 for c in r if isinstance(c, str) and c.strip()) >= 3), None)
    if header_at is None:
        return None
    headers = [str(c).strip() if c is not None else f'Column {j + 1}' for j, c in enumerate(grid[header_at])]
    rows = [(header_at + 2 + k, list(r)) for k, r in enumerate(grid[header_at + 1:]) if any(c not in (None, '') for c in r)]
    title = ' '.join(str(c) for r in grid[:header_at] for c in r if c not in (None, ''))
    return (sheet, header_at + 1, headers, rows, title, {'_percent': set(), 'formula_only': True}) if rows else None


_AUTO = {'placeholder': 'unpriced', 'total_like': 'keep', 'ambiguous_price': 'keep', 'uncertain': 'keep',
         'unit_conflict': 'price_unit', 'unit_mismatch': 'keep', 'waste_fraction': 'percent', 'duplicate_code': 'create',
         'library_duplicate': 'create', 'item_match': 'create', 'missing_unit': 'ea', 'missing_code': 'keep',
         'blank_price': 'keep', 'container_coverage': 'keep', 'left_out': 'skip', 'day_rate': 'hourly'}
_LOOK = {'placeholder': ('No real price', '"$1", "TBD" or "call" is not a price: it comes in without one.'),
         'total_like': ('Maybe a line total', 'Far above the rest of the list: a line total in the price column?'),
         'ambiguous_price': ('Two prices on one line', 'The line has more than one amount; the last one is used.'),
         'uncertain': ('Read from a scan', 'Text recognition was not sure of some characters. Check the numbers.'),
         'unit_mismatch': ('Labor per container', 'Labor priced per GAL or BOX usually means the units got mixed up.'),
         'missing_unit': ('No unit', 'No unit was written, so each (EA) is used. Is it sold each?'),
         'day_rate': ('Crew-day rate', 'A day rate became an hourly rate (day rate / hours in the day).'),
         'ai_read': ('Read by AI', 'A model read this line. Check it against the file.'),
         'unbalanced': ('Far below the other bids', 'The low bidder priced this line far under the other bidders (an '
                        'unbalanced bid). Use it only if it is what the work costs you.'),
         'odd_price': ('Price written unusually', 'The price cell says something other than a plain amount (a dash, a "k", a '
                       'range, a comma for a decimal point, words). Check the number before it is used.'),
         'no_price_text': ('No usable price', 'The price cell says something that is not a price ("incl.", "N/C", an error, '
                           'or a formula with no saved value). It comes in as needs a price unless you leave it out.'),
         'two_lists': ('Two lists side by side', 'The page holds two price lists next to each other, so a price may belong to '
                       'the item beside it. Compare it with the page.'),
         'percent': ('A percent, not a price', 'The price column holds a percent here (a discount or markup?), not an amount.'),
         'hidden': ('Hidden in the workbook', 'This row is hidden in the file: often a discontinued item. Bring it in only if it is current.'),
         'stale': ('Formula not recalculated', 'The workbook saved a result its own formula does not give: it was changed by '
                   'another program and never recalculated. Open it in Excel, save it, and drop it again, or check this price.'),
         'scan': ('Read from a scan', 'This came from a scan or photo and no printed total confirms it. Compare it with the page.'),
         'math': ('Price and total disagree', 'Quantity x unit price is not the line total printed beside it. Check the price.'),
         'total_or_unit': ('Total or unit price?', 'The only price column is headed Total and the row has a quantity: is the '
                           'number the line total or the price of one? It is read as the price of one.'),
         'list_price': ('List price', 'A manufacturer\'s list price, before the discount (multiplier) you get. Keep it, or '
                        'change the price to what you pay.'),
         'odd_unit': ('Unit written unusually', 'The unit is not one the Library knows (like "1000ft box"). Check the price is '
                      'for one of that unit, or change the unit.'),
         'lump_sum': ('Lump sum, alternate or allowance', 'Priced for one job, not for a unit of work. Bring it in only if '
                      'you reuse it as it is.'),
         'zero_price': ('Price is zero', 'A $0.00 price: free, or a blank someone filled with 0? Check it.'),
         'unit_change': ('Unit changed', 'Your Library prices this item in another unit. Change it only if the item is now '
                         'sold in the unit this file gives.'),
         'tax_included': ('Price includes tax', 'The file says this price includes sales tax. Your Library usually keeps '
                          'prices before tax; edit the price or keep it as stated.'),
         'out_of_line': ('Far from its neighbors', 'Priced far from the items like it in the same file. A typo, or a total '
                         'in the price column? Check it.'),
         'implausible_price': ('Price looks wrong', 'This price cannot be right for one unit. Check it.'),
         'far_from_other_files': ('Far from your other prices', 'Your other files price this item very differently. A line '
                                  'total read as the price, or a different pack size? Check it before it is used.'),
         'per_hundred': ('Per hundred or each?', 'The unit says per hundred (C), per thousand (M) or per hundredweight, but the '
                         'price looks like the price of one.'),
         'several_prices': ('Priced more than once', 'The file prices this item more than once (several contracts or '
                            'sections of the bid): the first price is used. Check which one fits your work.'),
         'duplicate_code': ('Same code as another row', 'Another row of this file has the same item code under another '
                            'name. Estimates find prices by code, so two items with one code compete for the same lines. '
                            'Keep it only if it really is a different item.'),
         'bidder': ('Lowest bidder assumed', 'This bid tab lists several bidders and prints no total. The prices of the '
                    'bidder whose lines add up lowest are used. Is that the one you want?')}


def _stage_sheet(kind, data, filename, sheet, header_row, mapping=None):
    """Read one sheet through the costbook's own staging reader (every protection it has) and hand back its rows and
    the rows it flagged. The staging record is removed: nothing is committed here."""
    first = costbook.preview(kind, data, filename, sheet=sheet or None, header_row=header_row)
    try:
        use = dict(mapping or first['suggested_mapping'])
        if kind == 'items':
            use = _better_mapping(use, first.get('headers') or [])
        if 'name' not in use:
            shutil.rmtree(lib.root() / 'costbook_imports' / first['preview_id'], ignore_errors=True)
            return None
        res = {k: {'action': a} for k, a in _AUTO.items()}
        p = costbook.preview(kind, data, filename, mapping=use, sheet=sheet or None, header_row=header_row,
                             resolutions=json.dumps(res))
        record = json.loads((lib.root() / 'costbook_imports' / p['preview_id'] / 'preview.json').read_text())
    finally:
        pass
    looks = {}
    stated = {}
    left_out = 0
    for group in record.get('issues') or []:
        if group['type'] == 'left_out':
            left_out += group.get('count') or 0
        if group['type'] not in _LOOK:
            continue
        for r in group.get('rows') or []:
            # keyed by the row AND its category: one sheet row read as a material and a labor price is two items, and
            # a $1 labor flag is not the material's
            looks.setdefault((r.get('row'), r.get('category') or ''), []).append(group['type'])
            if group['type'] == 'placeholder' and isinstance(r.get('value'), (int, float)) and not isinstance(r.get('value'), bool):
                # the amount the file wrote ($1.00): set aside, so "The price is right" can bring it back
                stated[(r.get('row'), r.get('category') or '')] = float(r['value'])
    for pid in {first['preview_id'], p['preview_id']}:
        shutil.rmtree(lib.root() / 'costbook_imports' / pid, ignore_errors=True)
    rows = []
    for change in record.get('diff') or []:
        a = change['after']
        rows.append({'row': change['row'], 'id': a['id'] if change.get('before') else '', **{
            k: a.get(k) for k in ('name', 'unit', 'unit_cost', 'category', 'code', 'cost_code', 'vendor', 'suggested_waste',
                                  'hours_per_unit', 'base_wage', 'burden_pct', 'fringe', 'coverage', 'taxable')
            if a.get(k) not in (None, '') or k == 'unit_cost'},
            'look_types': looks.get((change['row'], a.get('category') or ''), []) + looks.get((change['row'], ''), []),
            **({'file_price': p} if (p := stated.get((change['row'], a.get('category') or ''), stated.get((change['row'], ''))))
               is not None else {})})
    return {'rows': rows, 'left_out': left_out, 'mapping': record.get('mapping') or {}, 'errors': record.get('row_errors') or []}


COST_FIRST = ('unit cost', 'cost each', 'cost ea', 'cost ea.', 'net cost', 'cost', 'our cost', 'your cost', 'your price',
              'net each', 'contractor price', 'contractor cost', 'dealer price', 'dealer cost', 'customer price',
              'your net', 'special price', 'job price', 'net price', 'net',
              'unit price', 'price', 'price each', 'price ea', 'each', '$', 'unit $', '$/unit', 'rate')
SELL_WORDS = ('price', 'sell', 'sales', 'list')
UNIT_FIRST = ('uom', 'u/m', 'um', 'unit', 'units', 'unit of measure', 'per', 'measure', 'sell uom', 'sell unit',
              'selling unit', 'price uom', 'pricing unit', 'price unit', 'order uom', 'purchase uom', 'pkg', 'pack')


def _better_mapping(use: dict, headers: list) -> dict:
    """The staging reader's suggested columns, with the choices a price sheet from another product needs: a cost column
    before a sell price ("Cost Each" over "Price Each", "Unit Cost" over "Unit Price"), a bare "$" or "Per" column."""
    low = {str(h).strip().lower(): h for h in headers if h not in (None, '')}
    taken = set(use.values())
    if not any(k in use for k in ('material_cost', 'labor_cost')):
        current = str(use.get('unit_cost') or '').strip().lower()
        for want in COST_FIRST:
            h = low.get(want)
            if h is None or h in taken and h != use.get('unit_cost'):
                continue
            if not current or (any(w in current for w in SELL_WORDS) and 'cost' in want and h != use.get('unit_cost')):
                use['unit_cost'] = h
            break
    if 'unit' not in use:
        for want in UNIT_FIRST:
            h = low.get(want)
            if h is not None and h not in taken:
                use['unit'] = h
                break
    return use


def _per_one_row(r: dict) -> dict:
    """A per-hundred or per-thousand price unit ("C", "M", "CLF") divided out; "per SF" read as SF."""
    unit_text = str(r.get('unit') or '')
    unit, divisor = units.read_unit(unit_text)
    if unit_text and r.get('unit_cost') is not None and divisor > 1:
        per, unit, note = units.per_one(r['unit_cost'], unit_text, r.get('name'))
        r.update(unit_cost=round(per, 6), unit=unit, note=note)
    elif unit_text:
        r['unit'] = units.read_unit(unit_text, supplier=False)[0] or r['unit']
    return r


_PLAIN_MONEY = re.compile(r'^\s*\$?\s*(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*$')
_UNIT_PRICE = re.compile(r'^\s*\$?\s*(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*(?:/|per\s+|\s)\s*([a-z.²]{1,8})\s*$', re.I)


def odd_price(cell, unit='') -> bool:
    """A price cell written in a way that can be misread: "18.40-", "0.3k", "$186-188", "168,00", "28.75 dollars",
    "$1/day" when the row is not priced per day. A number, a plain amount, or an amount with the row's own unit is not."""
    if cell is None or isinstance(cell, (int, float)):
        return False
    text = str(cell).strip()
    if not text or text.upper() in ('TBD', 'N/A', 'NA', 'CALL', '-', '—') or _PLAIN_MONEY.match(text):
        return False
    m = _UNIT_PRICE.match(text)
    if m:
        written, _ = units.read_unit(m.group(1), supplier=False)
        mine, _ = units.read_unit(unit or '', supplier=False)
        return bool(mine) and written != mine
    return bool(re.search(r'\d', text))


def _qb_items(headers, rows):
    low = [str(h or '').strip().lower() for h in headers]
    def col(*names):
        for n in names:
            if n in low:
                return low.index(n)
        return None
    c_name, c_sku, c_type = col('product/service name', 'product/service', 'item name', 'name', 'item'), col('sku'), col('type', 'item type')
    c_sale, c_cost = col('sales price / rate', 'sales price/rate', 'sales price', 'price', 'rate'), col('purchase cost', 'cost')
    c_pdesc, c_sdesc = col('purchase description'), col('sales description', 'description')
    c_um = col('u/m', 'um', 'uom', 'unit', 'unit of measure')
    out = []
    for n, cells in rows:
        get = lambda i: str(cells[i]).strip() if i is not None and i < len(cells) and cells[i] not in (None,) else ''
        full = get(c_name)
        if not full or full.lower().startswith('total'):
            continue
        typ = get(c_type).lower()
        if typ in ('category', 'bundle', 'group'):
            continue
        cost, sale = docs.money(get(c_cost)), docs.money(get(c_sale))
        price = cost if cost not in (None, 0) else sale
        parent, _, leaf = full.rpartition(':')
        name = leaf.strip() or full
        code = get(c_sku)
        described = get(c_sdesc) or get(c_pdesc)
        if described and re.fullmatch(r'[A-Z]{0,4}[-_]?\d[\w./-]{2,}', name, re.I) and not re.search(r'\s', name):
            code, name = code or name, described     # Desktop's Item List: the item is a code, the description is the name
        labor = bool(re.search(r'\blabor\b|\binstall', full, re.I)) or (typ == 'service' and re.search(r'labor|crew|hour', full, re.I))
        # QuickBooks has no unit field; many companies end the description with it ("... 10ft (C)", "(EA)", "(MSF)")
        unit, note = '', ''
        desc = get(c_pdesc) or get(c_sdesc)
        m = re.search(r'\(\s*([A-Za-z]{1,5})\.?\s*\)\s*$', desc) or re.search(r'\b(?:per|/)\s*([A-Za-z]{1,5})\.?\s*$', desc)
        if m and units.known_unit(m.group(1)) and price is not None:
            per, unit, note = units.per_one(price, m.group(1), name)
            price = round(per, 6)
        elif get(c_um) and units.known_unit(get(c_um)) and price is not None:
            per, unit, note = units.per_one(price, get(c_um), name)      # Desktop's U/M column (CY, C, EA)
            price = round(per, 6)
        elif not unit:
            # "Pipe lubricant gallon", "Grout sealer quart": a name that ends with the measure it is sold by
            w = re.search(r'(?<![\d.\s])\s+(gallon|quart|pint)s?\s*$', name, re.I)
            if w and not re.search(r'\d\s*(?:gal|qt|pt|gallon|quart|pint)', name, re.I):
                unit = {'gallon': 'gal', 'quart': 'qt', 'pint': 'pt'}[w.group(1).lower()]
        out.append({'row': n, 'name': name, 'code': code, 'unit': unit or '', 'unit_cost': price, 'price_note': note,
                    'category': 'labor' if labor else ('equipment' if re.search(r'equipment|rental|lift', full, re.I) else 'material'),
                    'section': parent, 'note': 'purchase cost' if cost not in (None, 0) else ('sales price (no purchase cost)' if sale is not None else ''),
                    'description': get(c_pdesc) or get(c_sdesc)})
    return out


def _read_iif(data: bytes, filename: str, result: dict) -> dict:
    """A QuickBooks Desktop export (.iif): tab-separated, a "!INVITEM" header row, then INVITEM rows with NAME (the item
    number), DESC / PURCHASEDESC, PRICE (sales) and COST (purchase)."""
    text = data.decode('utf-8', 'replace') if not data.startswith(b'\xff\xfe') else data.decode('utf-16', 'replace')
    header = None
    src = _source_for('qb_items', {}, filename)
    src['label'] = 'QuickBooks Desktop items'
    for n, line in enumerate(text.splitlines(), 1):
        cells = line.split('\t')
        if cells and cells[0].strip().upper() == '!INVITEM':
            header = [c.strip().upper() for c in cells]
            continue
        if header is None or not cells or cells[0].strip().upper() != 'INVITEM':
            continue
        get = lambda k: cells[header.index(k)].strip() if k in header and header.index(k) < len(cells) else ''
        typ = get('INVITEMTYPE').upper()
        if typ in ('GROUP', 'DISC', 'PMT', 'SUBT', 'TAX', 'COMPTAX'):
            continue
        pdesc = get('PURCHASEDESC')
        name = re.sub(r'\s+(?:per|/)\s*[A-Za-z]{1,5}\.?\s*$', '', get('DESC') or pdesc).strip() or get('NAME').split(':')[-1]
        cost, sale = docs.money(get('COST')), docs.money(get('PRICE'))
        price = cost if cost not in (None, 0) else sale
        if not name or price is None:
            continue
        unit, looks = '', []
        m = re.search(r'\b(?:per|/)\s*([A-Za-z]{1,5})\.?\s*$', pdesc or get('DESC'))
        if m and units.known_unit(m.group(1)):
            base, divisor = units.read_unit(m.group(1))
            unit = base
            if divisor > 1:
                looks.append('per_hundred')     # "2.85 per C": a price per hundred, or a price for one labeled C?
                unit = m.group(1).lower()
        labor = typ == 'SERV' and re.search(r'labor|install|crew|hour', name, re.I)
        result['rows'].append({'row': n, 'name': name, 'code': get('NAME'), 'unit': unit, 'unit_cost': price,
                               'category': 'labor' if labor else 'material', 'sheet': '', 'source': src, 'look_types': looks,
                               'note': 'purchase cost' if cost not in (None, 0) else 'sales price (no purchase cost)'})
    result['kind'] = 'qb_items' if result['rows'] else 'unknown'
    result['because'] = ['QuickBooks Desktop item list'] if result['rows'] else []
    return result


COST_DB = {'material': ('mat cost', 'material cost', 'material', 'mat', 'mat $', 'material $'),
           'hours': ('lab hrs', 'labor hours', 'labor hrs', 'man hours', 'man-hours', 'manhours', 'mh', 'mhrs', 'hrs/unit',
                     'labor hrs/unit', 'hours', 'hrs', 'labor hours/unit', 'man-hours/unit', 'mh/unit'),
           'rate': ('lab rate', 'labor rate', 'wage', 'rate/hr', 'hourly rate', 'labor rate/hr', '$/hr', 'rate'),
           'labor': ('labor cost', 'labor', 'lab cost', 'labor $'),
           'equipment': ('equip', 'equipment', 'equip cost', 'equipment cost'),
           'sub': ('sub', 'subcontract', 'sub cost', 'subcontractor')}


def _cost_db(headers, rows):
    """A cost database or an old estimate priced in parts (Material | Lab Hrs | Lab Rate | Equip | Sub, or Material |
    Labor $ | Total), or a man-hour table (Unit | Man-Hours | Labor Rate): one Library item per part, so material and
    labor stay apart as the estimate keeps them. With a quantity column, the parts are checked against the line's total:
    extended dollars are divided by the quantity; parts that do not add up wait for a look."""
    low = [str(h or '').strip().lower() for h in headers]
    col = {k: next((low.index(n) for n in names if n in low), None) for k, names in COST_DB.items()}
    cols = docs.table_columns(headers)
    if cols['name'] is not None and cols['name'] in [c for c in col.values() if c is not None]:
        cols['name'] = next((i for i, h in enumerate(low) if h in ('item', 'description', 'item description', 'name')
                             and i not in col.values()), None)
    hours_rate = col['hours'] is not None and col['rate'] is not None
    parts = [k for k in ('material', 'labor', 'equipment', 'sub') if col[k] is not None] + (['hours'] if hours_rate else [])
    if cols['name'] is None or cols['unit'] is None:
        return None
    if not ((len(parts) >= 2 and (col['material'] is not None or col['sub'] is not None)) or (hours_rate and col['material'] is None)):
        return None
    qty_col = cols['qty']
    total_col = next((low.index(n) for n in ('total', 'total $', 'total cost', 'line total', 'extended', 'ext', 'amount') if n in low), None)
    out = []
    for n, cells in rows:
        get = lambda i: cells[i] if i is not None and i < len(cells) else None
        name = str(get(cols['name']) or '').strip()
        unit_text = str(get(cols['unit']) or '').strip()
        if not name or not unit_text or docs._NOT_ITEM.match(name) or re.search(r'\d\s*%', name) or not re.search(r'[A-Za-z]{2}', name):
            continue
        num = lambda k: _cell_num(cells, col[k]) if col[k] is not None else None
        code = str(get(cols['code']) or '').strip() if cols.get('code') is not None else ''
        labor = num('labor')
        hours, rate = num('hours'), num('rate')
        note = ''
        if labor is None and hours and rate:
            labor, note = round(hours * rate, 6), f'{hours:g} hr per unit at {units.money(rate)}/hr'
        values = {'material': num('material'), 'labor': labor, 'equipment': num('equipment'), 'subcontract': num('sub')}
        qty = _cell_num(cells, qty_col)
        total = _cell_num(cells, total_col)
        divisor, looks, why = 1.0, [], ''
        parts_sum = sum(v for v in values.values() if v)
        if qty and qty > 0 and parts_sum:
            close = lambda a, b: abs(a - b) <= max(0.05, 0.005 * abs(b))
            if total is not None and close(parts_sum, total) and abs(qty - 1) > 1e-9:
                divisor, why = qty, f'extended dollars for {qty:g} {unit_text}, divided by the quantity'
            elif total is not None and close(qty * parts_sum, total):
                pass                                   # parts are per unit and the total checks
            elif total is None and abs(qty - 1) > 1e-9:
                looks.append('total_or_unit')          # a quantity and parts but no total: per unit or extended?
            elif total is not None:
                looks.append('math')
        for cat, value in values.items():
            if not value or value <= 0:
                continue
            per, unit, unote = units.per_one(value / divisor, unit_text, name)
            row = {'row': n, 'name': name, 'code': code, 'unit': unit, 'unit_cost': round(per, 6), 'category': cat,
                   'note': (why + '; ' if why else '') + (note if cat == 'labor' else unote),
                   'hours_per_unit': (hours / divisor if hours else None) if cat == 'labor' else None, 'look_types': list(looks)}
            if 'total_or_unit' in looks:
                row['qty'] = qty
                row['price_text'] = f'{units.money(value)} each or {units.money(value / qty)} each if it is the line total'
            if divisor > 1 or 'math' not in looks:
                row['math'] = 'ok' if divisor > 1 or total is not None else ''
            out.append(row)
    return out


def _sage_estimate(headers, rows):
    """A Sage Estimating item export (Description | Unit | MatlUnit | MatlCostRate | LbrConv | LbrUnit | LbrBaseCostRate |
    LbrBurdenCostRate | EqpCostRate | SubCostRate): the material price per its unit, labor as hours x rate per unit."""
    low = [str(h or '').strip().lower() for h in headers]
    if 'matlcostrate' not in low or 'description' not in low:
        return None
    ix = {h: i for i, h in enumerate(low)}
    out, seen = [], set()
    for n, cells in rows:
        get = lambda k: cells[ix[k]] if k in ix and ix[k] < len(cells) else None
        num = lambda k: _cell_num(cells, ix.get(k))
        name = str(get('description') or '').strip()
        if not name or not re.search(r'[A-Za-z]', name):
            continue
        unit = str(get('unit') or get('units') or '').strip()
        code = str(get('costcode') or '').strip()
        mat, mat_unit = num('matlcostrate'), str(get('matlunit') or get('matlunits') or unit).strip()
        if mat and mat > 0:
            per, u, note = units.per_one(mat, mat_unit, name)
            key = ('m', match.normalize(name), u, round(per, 6))
            if key not in seen:
                seen.add(key)
                out.append({'row': n, 'name': name, 'code': code, 'unit': u, 'unit_cost': round(per, 6), 'category': 'material',
                            'note': note, 'section': str(get('costcodedescription') or '')})
        # labor: Sage's LbrConv is hours per unit in some exports and units per hour in others; a guess would be a wrong
        # labor price, so Sage labor stays out (the material, equipment and sub prices are unambiguous)
        for cat, rk, uk in (('equipment', 'eqpbasecostrate', 'eqpunit'), ('subcontract', 'subcostrate', 'subunit')):
            v = num(rk)
            if v and v > 0:
                per, u, note = units.per_one(v, str(get(uk) or get(uk + 's') or unit), name)
                key = (cat[0], match.normalize(name), u, round(per, 6))
                if key not in seen:
                    seen.add(key)
                    out.append({'row': n, 'name': name, 'code': code, 'unit': u, 'unit_cost': round(per, 6), 'category': cat, 'note': note})
    return out


def _generic(headers, rows):
    """A priced table the staging reader could not map (a Bluebeam Markups List with a price column, a PlanSwift report):
    the first text column that names things, and its unit and price."""
    cols = docs.table_columns(headers)
    if cols['name'] is None:
        low = [str(h or '').lower() for h in headers]
        for key in ('subject', 'label', 'item name', 'name', 'item', 'description', 'product'):
            if key in low:
                cols['name'] = low.index(key)
                break
    if cols['price'] is None:
        low = [str(h or '').lower() for h in headers]
        for key in ('cost each', 'unit cost', 'unit price', 'price each', 'price', 'cost'):
            if key in low:
                cols['price'] = low.index(key)
                break
    if cols['price'] is None and cols['amount'] is not None:
        cols['price'] = cols['amount']          # only a "Total" column: _sheet_math asks whether it is the line total
    if cols['name'] is None or cols['price'] is None:
        return []
    if cols['unit'] is None:
        low = [str(h or '').lower() for h in headers]
        if 'measurement' in low:
            m_col = low.index('measurement')
            rows = [(n, list(cells) + [_measure_unit(cells[m_col] if m_col < len(cells) else '')]) for n, cells in rows]
            headers = list(headers) + ['Unit']
            cols['unit'] = len(headers) - 1
    named = [h if i not in (cols['name'], cols['price'], cols['unit']) else
             {cols['name']: 'Description', cols['price']: 'Unit price', cols['unit']: 'Unit'}[i] for i, h in enumerate(headers)]
    named = [('_' + str(h)) if i not in (cols['name'], cols['price'], cols['unit']) else h for i, h in enumerate(named)]
    found = docs.table_items(named, rows)
    seen, out = set(), []
    for r in found:
        key = (match.normalize(r['name']), r['unit'], r['unit_cost'])
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def _measure_unit(text) -> str:
    """A Bluebeam measurement's unit: "256.70 ft" -> LF, "3,705.0 sf" -> SF, "12" (a count) -> EA."""
    m = re.search(r'[\d.,]+\s*([a-z\'²"]+)', str(text or '').lower())
    word = m.group(1) if m else ''
    return {'ft': 'lf', "'": 'lf', 'ft²': 'sf', 'sf': 'sf', 'sq ft': 'sf', 'ft2': 'sf', 'yd': 'lf', 'cy': 'cy', 'sy': 'sy',
            'in': 'lf', 'ea': 'ea'}.get(word, 'ea' if re.fullmatch(r'\s*[\d.,]+\s*', str(text or '')) else '')


DAMAGED = {
    '.docx': 'This Word file is damaged or is not really a Word file. Open it in Word, save it again as .docx, and drop it again.',
    '.pdf': 'This PDF is damaged, empty or locked with a password. Open it, save or print it to a new PDF, and drop it again.',
    '.xlsx': 'This workbook is damaged, locked with a password, or not really an Excel file. Open it in Excel, save it '
             'again as .xlsx (no password), and drop it again.',
    '.csv': 'This file could not be read as a table. Open it in Excel and save it as CSV (UTF-8) or .xlsx.',
}


def read_file(data: bytes, filename: str) -> dict:
    """Everything one file holds: {kind, because, rows, labor, learned, paid, notes, counts, head, text}. A file that
    cannot be read raises lib.LibraryError with a plain message; no reader failure escapes as anything else."""
    suffix = Path(filename).suffix.lower()
    if not data:
        raise lib.LibraryError(422, 'This file is empty.')
    reader_on = os.environ.get('OTP_DOC_READER', '1') != '0'
    started, reader_text = None, None
    if reader_on:
        import library_docparse
        started = library_docparse.start(data, filename)     # every PDF, picture and Word file: Kentucky AI reads it
        if started is not None and library_docparse.is_scan(data, filename):
            try:                                             # a scan: one reading, the hosted one (the computer's OCR
                reader_text = started.result().get('text') or None   # only when it cannot answer)
            except Exception:   # noqa: BLE001 - the computer reads it instead; improve() says why
                reader_text = None
    try:
        out = _read_file(data, filename, reader_text)
    except lib.LibraryError:
        raise
    except Exception:   # noqa: BLE001 - a damaged file is reported in words, never as a crash
        log.info('drop could not read %s', filename, exc_info=True)
        key = {'.xls': '.xlsx', '.xlsm': '.xlsx', '.xlsb': '.xlsx', '.ods': '.xlsx', '.tsv': '.csv', '.txt': '.csv'}.get(suffix, suffix)
        raise lib.LibraryError(422, DAMAGED.get(key, 'This file could not be read. Open it, save it again, and drop it again.'))
    if reader_on:
        before = len(out['rows'])
        computer = list(out['rows'])
        library_docparse.improve(data, filename, out, started)   # a hard document: Kentucky AI's reader, when it answers
        library_docparse.improve_sheet(data, filename, out)      # a workbook: its rows, read by the same reader
        if out['rows'] != computer:
            carry_fields(out['rows'], computer)                  # the hosted reader's lines keep what the computer read
        if out.get('reader_text'):
            # the reader keeps a table's rows together where a PDF's text layer puts each cell on a line of its own:
            # an old estimate's assemblies are read from its rows
            _history(out, data, filename, out.pop('reader_text'))
        if len(out['rows']) != before:
            _labor_rows(out['rows'])
        out.setdefault('counts', {}).update(items=len(out['rows']), labor=len(out.get('labor') or []))   # what the file gave
    keep_file_columns(out, data, filename)
    return out


# ── a price book's own columns, kept on every row however the row was read ─────────────────────────────────────────────
# The hosted reader answers a line's name, unit and price only. A price book's other columns (install hours) are the
# file's, so they are read from the file itself and kept on the row, whichever reader found it (2026-12-14: a CSV's
# "Labor hrs" column came in as "hours not set" on every item; its part numbers, cost codes, trades and suppliers as
# empty).
CARRY = ('hours_per_unit', 'code', 'cost_code', 'trade', 'vendor', 'notes', 'valid_until', 'sku')
# 'sku': a supplier's number beside the company's Item code. The Library has no field for it (_item_row never writes
# it); the review matches by it, so an item an older import saved under its SKU is still found (tester 2026-12-16)
_HEAD_NORM = lambda s: re.sub(r'[^a-z0-9]', '', __import__('costbook_imports').fold(s))   # noqa: E731
FILE_COLUMNS = {
    'hours_per_unit': ('laborhours', 'laborhrs', 'laborhoursperunit', 'hoursperunit', 'hrsperunit', 'hrsunit', 'mh',
                       'mhunit', 'mhea', 'manhours', 'manhrs', 'install hours', 'installhours', 'laborunits', 'laborhrsunit',
                       'laborhoursunit', 'laborhrsperunit', 'laborhrsea', 'laborhoursea', 'hrsea', 'hours', 'hrs'),
    'code': ('code', 'itemcode', 'itemno', 'itemnumber', 'item#', 'partno', 'partnumber', 'part#', 'partnum', 'sku',
             'vendorsku', 'catalogno', 'catalognumber', 'catno', 'catalog#', 'productcode', 'productno', 'stockno',
             'mfrpart', 'supplierpart', 'modelno', 'model#'),
    'cost_code': ('costcode', 'costcodeno', 'csi', 'csicode', 'phasecode', 'costcode#'),
    'trade': ('trade', 'tradename', 'division', 'csidivision', 'div', 'discipline'),
    'vendor': ('supplier', 'suppliername', 'vendor', 'vendorname', 'distributor', 'manufacturer', 'mfr'),
    # a row's own note ("Special order") and its price's last day ("Valid through 2027-03-31"): kept on the item (retest 7)
    'notes': ('notes', 'note', 'remarks', 'remark', 'comments', 'comment', 'memo'),
    'valid_until': ('validthrough', 'validuntil', 'validto', 'pricevalidthrough', 'pricevaliduntil', 'pricegoodthrough',
                    'goodthrough', 'priceexpires', 'expires', 'expiration', 'expirationdate', 'expiry', 'expirydate'),
}
# a sheet's title line naming the last day its prices hold ("Prices valid through 2027-03-31", "Pricing good until 3/31/27")
_VALID_THROUGH = re.compile(r'(?:valid|good)\s+(?:through|thru|until|till|to)|expires?(?:\s+on)?|expiration(?:\s+date)?', re.I)


def valid_through(text) -> str:
    """The ISO day a price sheet's title or a cell says its prices hold until, else ''."""
    t = str(text or '')
    m = _VALID_THROUGH.search(t)
    return docs.parse_date(t[m.end():m.end() + 40]) if m else ''
_NAME_HEADERS = ('description', 'itemdescription', 'productdescription', 'materialdescription', 'partdescription', 'desc',
                 'descr', 'itemname', 'productname', 'name', 'product', 'item', 'task', 'scope', 'workitem')


def _hours(cell):
    m = re.match(r'^\s*(\d+(?:\.\d+)?|\.\d+)\s*(?:h|hr|hrs|hours?|mh)?\s*$', str(cell or ''), re.I)
    return float(m.group(1)) if m else None


def _file_columns(headers) -> dict:
    """{field: column index} for the name and the columns in FILE_COLUMNS, each header used once."""
    norm = [_HEAD_NORM(str(h).replace('#', ' no')) if h not in (None, '') else '' for h in headers]
    cols, used = {}, set()
    for field, names in FILE_COLUMNS.items():
        wanted = {_HEAD_NORM(n.replace('#', ' no')) for n in names}
        hit = [i for i, h in enumerate(norm) if h and h in wanted and i not in used]
        if hit:
            cols[field] = hit[0]
            used.add(hit[0])
    for name in _NAME_HEADERS:
        hit = [i for i, h in enumerate(norm) if h == name and i not in used]
        if hit:
            cols['name'] = hit[0]
            break
    # "Item | Description | Unit | Price": with the names under Description, the Item column holds the part numbers. It
    # is the company's own item code, so it is the code beside a supplier's SKU too; the SKU is kept apart (tester
    # 2026-12-16: "Item, Description, ..., SKU" lost EX-1 to SK1)
    import costbook_review
    if cols.get('name') is not None and norm[cols['name']] != 'item' and \
            ('code' not in cols or norm[cols['code']] in costbook_review.SUPPLIER_CODES):
        hit = [i for i, h in enumerate(norm) if h in ('item', 'itemid') and i not in used and i != cols['name']]
        if hit:
            if 'code' in cols:
                cols['sku'] = cols['code']
            cols['code'] = hit[0]
    return cols


def file_table(data: bytes, filename: str) -> dict:
    """A spreadsheet's rows by name: {normalized name: {field: value}} for the FILE_COLUMNS the file has, and the
    headers they were read from ({'_headers': {field: header}}). Empty for anything else, or a sheet without them."""
    import library_docparse
    if Path(filename).suffix.lower() not in library_docparse.SHEET_SUFFIXES:
        return {}
    try:
        sheets = library_docparse.sheets_of(data, filename)
    except Exception:   # noqa: BLE001 - the file's columns are a bonus; the rows stand as read
        return {}
    table, heads, clash = {}, {}, set()
    for sheet in sheets:
        lines = [line.split(' | ') for line in sheet['rows']]
        start = next((n for n, cells in enumerate(lines[:25]) if 'name' in (c := _file_columns(cells)) and len(c) > 1), None)
        if start is None:
            continue
        cols = _file_columns(lines[start])
        until = next((d for d in (valid_through(' '.join(cells)) for cells in lines[:start]) if d), '')
        if until:
            heads.setdefault('_valid_until', until)          # the sheet's own "valid through" line: every row's
        for field, i in cols.items():
            heads.setdefault(field, str(lines[start][i]).strip())
        for cells in lines[start + 1:]:
            get = lambda i: cells[i].strip() if i < len(cells) else ''   # noqa: E731
            name = get(cols['name'])
            if not name:
                continue
            fields = {}
            for field, i in cols.items():
                value = get(i)
                if field == 'name' or not value:
                    continue
                if field == 'hours_per_unit':
                    value = _hours(value)
                elif field == 'valid_until':
                    value = docs.parse_date(value) or None
                elif field == 'notes':
                    value = ' '.join(value.split())[:200]
                elif field == 'trade':
                    value = sort.trade_from_label(value) or None      # "HVAC" -> mechanical; a word naming no trade, none
                else:
                    value = value[:80]
                if value is not None:
                    fields[field] = value
            keys = {match.normalize(name)}
            if fields.get('code'):
                keys.add(match.normalize(f'{fields["code"]} {name}'))   # a reader that kept the code in the name
            # the name as the computer's read gives it, with the Size / Color column after it ("Tile adhesive White")
            more = [get(i) for i in _size_cols(lines[start], cols['name'], None, None) if i not in cols.values()]
            more = [v for v in more if v and v.lower() not in name.lower() and len(v) <= 20 and not re.fullmatch(r'per\s+\w+', v, re.I)]
            if more:
                keys.add(match.normalize(' '.join([name] + more)))
            for key in keys:
                if key in table and table[key] != fields:
                    clash.add(key)                # one name with two different rows: neither is guessed
                table[key] = fields
    for key in clash:
        table.pop(key, None)
    if table:
        table['_headers'] = heads
    return table


def _row_keys(r: dict) -> list[str]:
    name, code = str(r.get('name') or ''), str(r.get('code') or '').strip()
    keys = [match.normalize(name)]
    if code:
        keys += [match.normalize(f'{code} {name}')]
        if name.lower().startswith(code.lower()):
            keys += [match.normalize(name[len(code):])]
    return [k for k in keys if k]


def carry_fields(rows: list[dict], sources, fields=CARRY) -> int:
    """Fill each row's missing `fields` from the source row of the same name (a list of rows, or file_table()'s
    index): the same cost category's row first (a split price book's labor row holds the hours, its material row none).
    A row's own value is never replaced. Returns how many rows took something."""
    index, clash = {}, set()
    if isinstance(sources, dict):
        index = {(k, ''): v for k, v in sources.items() if not k.startswith('_')}
    else:
        for s in sources or []:
            got = {f: s[f] for f in fields if s.get(f) not in (None, '')}
            for k in _row_keys(s):
                for at in ((k, s.get('category') or ''), (k, '')):
                    if at in index and index[at] != got:
                        clash.add(at)
                    index[at] = got
        for at in clash:
            index.pop(at, None)
    n = 0
    for r in rows:
        keys = _row_keys(r)
        src = next((index[(k, c)] for c in (r.get('category') or '', '') for k in keys if (k, c) in index), None)
        if not src:
            continue
        took = False
        for f in fields:
            if r.get(f) in (None, '') and src.get(f) not in (None, ''):
                r[f] = src[f]
                took = True
        n += took
    return n


def keep_file_columns(out: dict, data: bytes, filename: str) -> None:
    """A spreadsheet's own columns on every row read from it, and a note naming them so the review says they were kept."""
    table = file_table(data, filename)
    if not table:
        return
    # a split row's hours are its labor item's: the material item beside it takes the file's other columns only
    with_labor = {match.normalize(r.get('name')) for r in out.get('rows') or [] if r.get('category') == 'labor'}
    rows = out.get('rows') or []
    for r in rows:
        if r.get('read_by') == 'document_reader':
            # the file's own code column is exact; the hosted reader may have read the SKU beside it as the code
            src = next((table[k] for k in _row_keys(r) if k in table and not k.startswith('_')), None)
            if src and src.get('code'):
                r['code'] = src['code']
    until = (table.get('_headers') or {}).get('_valid_until')
    if until:
        for r in rows:
            r.setdefault('valid_until', until)
    carry_fields([r for r in rows if r.get('category') == 'labor' or match.normalize(r.get('name')) not in with_labor], table)
    carry_fields([r for r in rows if r.get('category') != 'labor' and match.normalize(r.get('name')) in with_labor], table,
                 fields=tuple(f for f in CARRY if f != 'hours_per_unit'))
    heads = table.get('_headers') or {}
    timed = sum(1 for r in out.get('rows') or [] if r.get('hours_per_unit') not in (None, ''))
    if timed and heads.get('hours_per_unit'):
        out.setdefault('notes', []).append(f'{heads["hours_per_unit"]}: labor hours kept on {timed} '
                                           f'item{"s" if timed != 1 else ""}.')


_LABOR_ROLE = re.compile(r'\blabou?r(?:er)?\b|journeym[ae]n|apprentice|foreman|forem[ae]n|helper|technician|mechanic\b|'
                         r'electrician|plumber|pipefitter|fitter\b|carpenter|finisher|framer|hanger\b|taper|installer|painter|'
                         r'ironworker|rodbuster|mason\b|tender\b|superintendent|supervisor|operator\b|crew\b|setter|glazier|'
                         r'roofer|sheet ?metal worker|welder|tile ?setter|layer\b|estimator|project manager', re.I)
_EQUIPMENT = re.compile(r'rental|excavator|loader|dozer|backhoe|skid|lift\b|crane|truck|compactor|roller\b|generator|'
                        r'w/ ?op(?:r|erator)|with operator|equipment', re.I)


_GOODS = re.compile(r'\b(?:screws?|anchors?|bolts?|nails?|box of|bx\b|kit\b|brackets?|sealant|tape|clips?|fasteners?|'
                    r'adhesive|caulk|pail|bag\b|roll\b|sheet\b)', re.I)


def _labor_rows(rows: list[dict]) -> None:
    """A rate per hour for a trade role ("Journeyman electrician labor, HR, 88.53") is labor, wherever it was read; an
    hourly machine with its operator is equipment."""
    for r in rows:
        unit = units.read_unit(r.get('unit') or '', supplier=False)[0]
        if r.get('category') == 'labor' and _GOODS.search(str(r.get('name') or '')) \
                and unit in ('', 'box', 'bag', 'pail', 'roll', 'carton', 'case', 'pack'):
            r['category'] = 'material'           # "Install screw 10 x 3, box of 100" is a screw, not labor
            continue
        if unit not in ('hr', 'hour', 'day', 'week') or r.get('category') == 'labor':
            continue
        name = str(r.get('name') or '')
        if _EQUIPMENT.search(name):
            r['category'] = 'equipment'
        elif _LABOR_ROLE.search(name) and unit == 'hr':
            r['category'] = 'labor'


_NUMBER = re.compile(r'(?<![\w.])\$?\s*(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\w])')


def _line_totals(rows: list[dict], text: str) -> None:
    """A line's total read as its unit price ("10 DUCT TAPE ... RL 6.77 67.70" read as 67.70 a roll): when the
    printed line holds a quantity and a price whose product is the figure taken, the price is the unit price."""
    if not text:
        return
    lines = [ln for ln in text.splitlines() if re.search(r'\d', ln)]
    low = [ln.lower() for ln in lines]
    for r in rows:
        uc, name = r.get('unit_cost'), str(r.get('name') or '').strip()
        if not isinstance(uc, (int, float)) or uc <= 0 or len(name) < 4:
            continue
        k = next((n for n, ln in enumerate(low) if name.lower() in ln), None)
        if k is not None:
            at = low[k].index(name.lower())
            rest = lines[k][:at] + ' ' * len(name) + lines[k][at + len(name):]   # numbers outside the item's own name
        else:
            # a scan spells the line a little differently: the line holding nearly all of the name's words
            words = re.findall(r'[a-z0-9]+', name.lower())
            if len(words) < 2:
                continue
            got = max(((sum(1 for w in words if re.search(r'(?<![a-z0-9])' + re.escape(w) + r'(?![a-z0-9])', ln)) / len(words), n)
                       for n, ln in enumerate(low)), default=(0, None))
            if got[0] < 0.8:
                continue
            k = got[1]
            rest = lines[k]
            for w in re.findall(r'\d+(?:\.\d+)?', name):          # the name's own numbers are not prices
                rest = re.sub(r'(?<![\d.])' + re.escape(w) + r'(?![\d.])', ' ', rest, count=1)
        nums = []
        for m in _NUMBER.finditer(rest):
            try:
                nums.append(float(m.group(1).replace(',', '')))
            except ValueError:
                continue
        if uc not in nums:
            continue
        best = None
        t = len(nums) - 1 - nums[::-1].index(uc)
        # only when the figure taken is the line's last number (the extension column) and a whole quantity times the
        # number before it makes it: "list x multiplier = net" is a discount, not a quantity
        ok = lambda q, price: q > 1 and q == int(q) and price < uc and abs(q * price - uc) <= max(0.011, 0.002 * uc)
        if t >= 1 and t == len(nums) - 1:
            # the unit price stands just before the total (on a scan a column rule "|" can read as a 1 between them)
            for at in ([t - 1, t - 2] if nums[t - 1] == 1 and t >= 2 else [t - 1]):
                price = nums[at]
                qty = next((q for q in nums[:at] if ok(q, price)), None)
                if qty is not None:
                    best = (qty, price)
                    break
        if best:
            r['unit_cost'] = best[1]
            r['qty'] = r.get('qty') or best[0]
            r['amount'] = uc
            r['math'] = 'ok'


_QTY_FIRST = re.compile(r'^\s*(?P<qty>\d[\d,]*(?:\.\d+)?)\s*[|!]?\s*(?:[A-Za-z1]\s+)?(?P<unit>[A-Za-z]{1,5})\.?\s*[|!]?\s+'
                        r'(?P<name>.*?[A-Za-z].*?)\s+(?:[|!T]\s+)?\$?(?P<price>\d[\d,]*\.\d{2,4})\s+(?:[|!1]\s+)?\$?(?P<total>\d[\d,]*\.\d{2})\s*$')


def _qty_first_lines(out: dict) -> None:
    """Invoice lines written quantity first ("30 | BAG | Sanded grout 25 lb bag 22.74 682.20", common on scans): when the
    quantity times the price is the line total, the line is an item at that price. Lines the table reader read with the
    quantity in the name, or with the total as the price, are put right; lines it left out are added."""
    text = out.get('text') or ''
    if not text or not out['rows']:
        return
    template = {k: v for k, v in out['rows'][0].items() if k in ('source', 'vendor', 'sheet', 'category')}
    found = []
    for ln in text.splitlines():
        m = _QTY_FIRST.match(ln)
        if not m or not units.known_unit(m.group('unit')):
            continue
        try:
            q, price, total = (float(m.group(k).replace(',', '')) for k in ('qty', 'price', 'total'))
        except ValueError:
            continue
        if q <= 0 or abs(q * price - total) > max(0.011, 0.002 * total):
            continue
        name = re.sub(r'\s*[|!]\s*', ' ', m.group('name')).strip(' |!')
        found.append({'name': name, 'unit': units.read_unit(m.group('unit'), supplier=False)[0] or m.group('unit').lower(),
                      'unit_cost': price, 'qty': q, 'amount': total})
    if len(found) < 2:
        return
    def bare(name):
        # the table reader's name with the quantity and unit it swallowed ("30 BAG | Unsanded grout 25 lb")
        t = re.sub(r'^\s*\d[\d,.]*\s*[|!]?\s*(?:[A-Za-z1]\s+)?[A-Za-z]{1,5}\.?\s*[|!]?\s+', '', str(name or ''))
        return re.sub(r'[\s|!]+', ' ', t).strip().lower()
    taken = set()
    for f in found:
        low = re.sub(r'\s+', ' ', f['name']).strip().lower()
        hit = None
        for n, r in enumerate(out['rows']):
            b = bare(r.get('name'))
            if n not in taken and b and (b == low or low.startswith(b) and len(b) >= 0.6 * len(low)):
                hit = n
                break
        if hit is not None:
            taken.add(hit)
            out['rows'][hit].update(name=f['name'], unit=f['unit'], unit_cost=f['unit_cost'], qty=f['qty'], amount=f['amount'], math='ok')
            continue
        hit = None
        if True:
            out['rows'].append({**template, 'row': len(out['rows']) + 1, 'name': f['name'], 'code': '', 'unit': f['unit'],
                                'unit_cost': f['unit_cost'], 'qty': f['qty'], 'amount': f['amount'], 'price_text': str(f['unit_cost']),
                                'unit_text': f['unit'], 'note': '', 'uncertain': False, 'look_types': [], 'math': 'ok',
                                'category': template.get('category') or 'material'})


_HEADER_WORDS = re.compile(r'^\s*(?:description|descr\.?|item|items|item description|material|product|name|qty|unit|price|'
                           r'amount|total|code|sku)\s*$', re.I)


def scan_name(name: str) -> str:
    """An item name as a scan reads it, put right: the row number and catalog number in front ("4 SC-72945 PUMP
    TRUCK"), column rules and stray marks ("| ... | 30 I"), O read as zero inside words ("F00TING", "TP0"), 1 read as l
    inside sizes ("2xl0")."""
    t = str(name or '')
    t = re.sub(r'^\s*(?:[|!]\s*)?(?:\d{1,3}\s+)?(?:[|!1Il]\s+)?(?:[A-Z]{1,3}\s+)?(?:[|!]\s*)?(?:[A-Z]{2,3}-\d{4,6}\s+)?(?:(?:IS|I|IE|P|\d{1,2})\s+(?:[|!]\s*)?)?', '', t) \
        if re.match(r'^\s*(?:[|!]\s*)?(?:\d{1,3}\s+)?(?:[|!1Il]\s+)?(?:[A-Z]{1,3}\s+)?(?:[|!]\s*)?[A-Z]{2,3}-\d{4,6}\s', t) else \
        re.sub(r'^\s*(?:[|!]\s*)?(?:\d{1,3}\s+(?=[A-Za-z]))?(?:(?:IS|IE|I|l)\s+(?=[A-Za-z]))?(?:[|!]\s*)?', '', t)
    for _ in range(2):        # "... BX 1000 1 10": a scan's quantity and a column rule after the name
        t = re.sub(r'(?:\s*[|!]\s*\d{0,4})?(?:\s+\d{1,3})?(?:\s+(?:I|IE|1E|i|l|@))?\s*$', '', t)
    t = re.sub(r'\s+@\s*$', '', t)
    t = re.sub(r'(?<=\d[xX])l(?=\d)|(?<=\d)l(?=\d)|(?<=[xX])l(?=\d|O\b)', '1', t)        # "2xl0", "3xl2"
    t = re.sub(r'(?<=[xX]1)O\b', '0', t)
    t = re.sub(r'(?<=[A-Za-z])0(?=[A-Za-z0])|(?<=[A-Za-z]{2})0\b|\b0(?=[A-Za-z]{2})', 'O', t)
    t = re.sub(r'(?<=[A-Za-z])0(?=[A-Za-z])', 'O', t)
    t = re.sub(r'\s*[|!]\s*', ' ', t)
    return re.sub(r'\s+', ' ', t).strip(' -|')


_TOKEN = re.compile(r'\$?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?:\s*/\s*([A-Za-z]{1,4}))?')


def _math_line(ln: str) -> dict | None:
    """One printed line whose last number is a quantity times a unit price ("TPO BONDING ADHESIVE 5 GAL PL 3 PL 1 254.14
    1 762.42"), in any layout: {name, unit, unit_cost, qty, amount}, or None."""
    toks = []
    for m in _TOKEN.finditer(ln):
        a, b = m.start(), m.end()
        if a > 0 and (ln[a - 1].isalnum() or ln[a - 1] in '.-/#') and not ln[a - 1] == '$':
            continue                                      # inside a word or size ("4X8", "#14", "3/4")
        if b < len(ln) and (ln[b].isalpha() and not m.group(2)) and not re.match(r'[A-Za-z]{1,4}\b', ln[b:]):
            continue
        try:
            toks.append((float(m.group(1).replace(',', '')), a, b, m.group(2) or ''))
        except ValueError:
            continue
    if len(toks) < 3 or not re.search(r'\.\d{2}\s*$', ln.strip()):
        return None
    total = toks[-1][0]
    for j in range(len(toks) - 2, max(0, len(toks) - 5), -1):     # the price is one of the last few numbers
        price = toks[j][0]
        if price in (0, 1) or price >= total:
            continue
        for i in range(j - 1, -1, -1):
            q = toks[i][0]
            if q > 0 and abs(q * price - total) <= max(0.011, 0.002 * total) and q != total:
                name = ln[:toks[i][1]]
                after = ln[toks[i][2]:toks[j][1]]
                um = re.search(r'[A-Za-z]{1,5}', after)
                unit = toks[j][3] or (um.group(0) if um else '')
                unit = re.sub(r'^[iIl|]', '', unit) if len(unit) > 2 and not units.known_unit(unit) else unit
                if not units.known_unit(unit):
                    unit = ''
                name = re.sub(r'^\s*\d{5,}\s*[|!]?\s*', '', name)
                name = scan_name(name)
                if not re.search(r'[A-Za-z]{3}', name) or _NOT_LINE.search(name):
                    return None
                return {'name': name, 'unit': units.read_unit(unit, supplier=False)[0] if unit else '', 'unit_cost': price,
                        'qty': q, 'amount': total}
    return None


_NOT_LINE = re.compile(r'\b(?:sub\s*total|total|tax|freight|delivery|shipping|balance|amount due|discount|deposit|invoice|'
                       r'page|terms)\b', re.I)


def _math_lines(out: dict) -> None:
    """Lines the table reader missed or read wrong, put right from their own arithmetic (scans above all)."""
    text = out.get('text') or ''
    if not text:
        return
    found = [x for x in (_math_line(ln) for ln in text.splitlines()) if x]
    if len(found) < 3:
        return
    template = {k: v for k, v in (out['rows'][0] if out['rows'] else {}).items() if k in ('source', 'vendor', 'sheet', 'category')}
    for f in found:
        fn = match.Name(f['name'])
        best = max(((match.score(fn, match.Name(r.get('name')))[0], r) for r in out['rows']), key=lambda t: t[0], default=(0, None))
        if best[0] >= 0.85:
            r = best[1]
            try:
                took_total = abs(float(r.get('unit_cost')) - f['amount']) <= 0.011
            except (TypeError, ValueError):
                took_total = r.get('unit_cost') is None
            if took_total:
                # the reader took the line's total (or nothing) for the price; a per-C or per-M price it already
                # turned into a price of one is left as it is
                r.update(unit_cost=f['unit_cost'], qty=f['qty'], amount=f['amount'], math='ok')
                if f['unit']:
                    r['unit'] = f['unit']
            continue
        if not out['rows'] and not template:
            template = {'category': 'material'}
        out['rows'].append({**template, 'row': len(out['rows']) + 1, 'name': f['name'], 'code': '', 'unit': f['unit'] or 'ea',
                            'unit_cost': f['unit_cost'], 'qty': f['qty'], 'amount': f['amount'], 'price_text': str(f['unit_cost']),
                            'unit_text': f['unit'], 'note': '', 'uncertain': False, 'look_types': [], 'math': 'ok',
                            'category': template.get('category') or 'material'})


_EST_LINE = re.compile(r'^\s*(?P<qty>-?\d[\d,]*(?:\.\d+)?)\s+(?P<name>.*?[A-Za-z].*?)\s+\$\s?(?P<price>\d[\d,]*\.\d{2,4})\s+'
                       r'(?P<unit>[ECMecm]|EA|ea|Ea|LF|lf|FT|ft|PR|pr)\b\s+\$?\s?(?P<ext>-?\d[\d,]*\.\d{2})\b')
_RATE_ROW = re.compile(r'^\s*(?P<role>[A-Za-z][A-Za-z .,/&()\'-]{1,40}?)\s+(?P<hours>\d+(?:\.\d+)?)\s+\$\s?(?P<rate>\d{2,3}\.\d{2})\s+'
                       r'\$\s?(?P<cost>\d[\d,]*\.\d{2})\b')


def _estimate_sheets(out: dict, filename: str) -> None:
    """An estimating program's material list ("30.00  3/4" EMT Conduit  $116.09 C  $34.83 ...": quantity, item, price per
    each / hundred / thousand, extension) and its labor table ("Journeyman ST  10  $ 85.75  $857.50": role, hours, rate,
    cost), each line confirmed by its own arithmetic. Common in change orders and bid backup."""
    text = out.get('text') or ''
    if not text:
        return
    div = {'e': 1.0, 'c': 100.0, 'm': 1000.0}
    found, rates = [], []
    for ln in text.splitlines():
        m = _EST_LINE.match(ln)
        if m:
            try:
                q, price, ext = (float(m.group(k).replace(',', '')) for k in ('qty', 'price', 'ext'))
            except ValueError:
                q = None
            u = m.group('unit').lower()
            if q is not None and price > 0 and abs(q * price / div.get(u, 1.0) - ext) <= max(0.02, 0.003 * abs(ext)):
                unit = {'e': 'ea', 'c': 'C', 'm': 'M'}.get(u, u)
                found.append({'name': re.sub(r'\s+', ' ', m.group('name')).strip(' -|'), 'unit': unit, 'price': price, 'qty': q})
                continue
        m = _RATE_ROW.match(ln)
        if m and not re.search(r'total|subtotal|material|tax|mark-?up|bond|equipment|sub ?contract', m.group('role'), re.I):
            try:
                h, rate, cost = float(m.group('hours')), float(m.group('rate')), float(m.group('cost').replace(',', ''))
            except ValueError:
                continue
            if abs(h * rate - cost) <= 0.02:
                rates.append({'name': m.group('role').strip(), 'rate': rate, 'evidence': ln.strip()[:200]})
    if len(found) >= 2:
        src = _source_for('bid', out.get('head') or {}, filename)
        have = {match.normalize(r.get('name')) for r in out['rows']}
        for f in found:
            if match.normalize(f['name']) in have:
                continue
            row = {'row': len(out['rows']) + 1, 'name': f['name'], 'code': '', 'unit': f['unit'], 'unit_cost': f['price'],
                   'qty': f['qty'], 'amount': None, 'price_text': f"{f['price']}/{f['unit']}", 'unit_text': f['unit'], 'note': '',
                   'uncertain': False, 'look_types': [], 'math': 'ok', 'category': 'material', 'sheet': '', 'source': src}
            if f['unit'] in ('C', 'M'):
                # the Library keeps a price per one: per hundred and per thousand are divided out, as price lists are
                one, d, _ = units.per_one(f['price'], f['unit'], f['name'])
                if one is not None:
                    row.update(unit_cost=round(one, 6), unit=d or 'ea')
            out['rows'].append(row)
    if len(rates) >= 2:
        seen = {str(x.get('name') or '').lower() for x in out.get('labor') or []}
        for r in rates:
            if r['name'].lower() not in seen:
                seen.add(r['name'].lower())
                out.setdefault('labor', []).append({'name': r['name'], 'base_wage': r['rate'], 'burden_pct': 0, 'fringe': 0,
                                                    'evidence': r['evidence'], 'loaded': True})


def _read_file(data: bytes, filename: str, reader_text: str | None = None) -> dict:
    out = _read_any(data, filename, reader_text)
    _estimate_sheets(out, filename)
    if any('scanned pages' in n for n in out.get('notes') or []):
        for r in out['rows']:
            r['name'] = scan_name(r.get('name')) or r.get('name')
    out['rows'] = [r for r in out['rows'] if not _HEADER_WORDS.match(str(r.get('name') or ''))]
    for r in out['rows']:
        nm = re.sub(r'\s+@\s*$', '', str(r.get('name') or ''))           # "STUD 12FT @ 6.07": the @ is not the name's
        nm = re.sub(r'(?<=\d[xX])l(?=\d)', '1', nm)                       # "2xl0": a size, 1 read as l
        lead = re.match(r'^(?:[A-Z]\s+)?([A-Za-z]{1,4})\.?\s+(?=[A-Za-z0-9#])', nm)
        if lead and units.known_unit(lead.group(1)) and lead.group(1).isupper() and len(nm) > len(lead.group(0)) + 3 \
                and units.read_unit(lead.group(1), supplier=False)[0] in (units.read_unit(r.get('unit') or '', supplier=False)[0], ''):
            nm = nm[lead.end():]                          # "BAG Modified thinset white 50 lb": the unit column ran in
        r['name'] = nm
    _qty_first_lines(out)
    _line_totals(out['rows'], out.get('text') or '')
    if out.get('kind') not in ('accounting', 'pack') and (any('scanned pages' in n for n in out.get('notes') or [])
                                                         or re.search(r'invoice|packing|delivery ticket', out.get('text', '')[:300], re.I)):
        _math_lines(out)
    for r in out['rows']:
        # a scan's column rule read into the unit ("| EA" as "IEA", "lpl"): the unit without it
        u = str(r.get('unit') or '')
        if len(u) >= 2 and u[0] in 'il|1' and not units.known_unit(u) and units.known_unit(u[1:]):
            r['unit'] = units.read_unit(u[1:], supplier=False)[0] or u[1:]
    _labor_rows(out['rows'])
    # a price below zero is a credit or a misread, never an item's cost: one such line never stops the whole file
    out['rows'] = [r for r in out['rows'] if not (isinstance(r.get('unit_cost'), (int, float)) and r['unit_cost'] < 0)]
    _history(out, data, filename, out.get('text') or '')
    if not out['rows'] and not out['labor'] and not out['notes'] and not (out.get('learned') or {}).get('markups'):
        out['notes'].append('No prices were found in this file.' if out.get('text', '').strip() or out.get('sheets')
                            else 'No text or prices were found in this file (blank pages, or a picture with no printing).')
    return out


def _history(out: dict, data: bytes, filename: str, text: str) -> None:
    """An old estimate's assemblies (library_history), and its parts' lines kept out of the new prices."""
    try:
        import library_history
        got = library_history.lines(data, filename, text)
        if sum(1 for x in got if not x.get('break')) < sum(1 for x in out.get('history') or [] if not x.get('break')):
            return                                 # an earlier read of the same file found more
        out['history'] = got
        under = library_history.component_names(out['history']) | library_history.heading_names(out['history'])
        if under:
            # the lines under an assembly in an old estimate are that assembly's parts (read as the company's own
            # assembly), not new price items: an old bid's short names and job prices would only duplicate the list
            kept = [r for r in out['rows'] if library_history.norm_line(r.get('name')) not in under]
            if len(kept) < len(out['rows']):
                out.setdefault('notes', []).append(f'{len(out["rows"]) - len(kept)} lines are parts of assemblies in this '
                                                   'estimate; they are kept as your assemblies, not as new prices.')
            out['rows'] = kept
    except Exception:   # noqa: BLE001 - an estimate's assemblies are a bonus; the file reads as usual without them
        log.info('no history from %s', filename, exc_info=True)
        out.setdefault('history', [])


def _read_any(data: bytes, filename: str, reader_text: str | None = None) -> dict:
    import costbook_imports as ci
    suffix = Path(filename).suffix.lower()
    result = {'kind': 'unknown', 'because': [], 'rows': [], 'labor': [], 'learned': {}, 'paid': [], 'notes': [],
              'counts': {}, 'head': {}, 'text': '', 'sheets': []}
    if suffix in ('.otprices', '.json') and data[:2000].find(PACK_FORMAT.encode()) >= 0:
        return _read_pack(data, filename, result)
    if suffix in SPREADSHEETS:
        if suffix in ('.xlsx', '.xlsm', '.ods') and data[:2] == b'PK':
            import zipfile
            try:
                unpacked = sum(i.file_size for i in zipfile.ZipFile(io.BytesIO(data)).infolist())
            except zipfile.BadZipFile:
                unpacked = 0
            if unpacked > MAX_UNPACKED:
                raise lib.LibraryError(413, f'This workbook unpacks to {unpacked // (1024 * 1024)} MB, more than can be read '
                                            'safely. Delete empty rows, columns and sheets (or save just the price sheet) '
                                            'and drop it again.')
        return _read_workbook(data, filename, result)
    if suffix in ('.docx',):
        lines = docs.docx_lines(data)
        tables = docs.docx_table(data)
        return _read_document(lines, tables, filename, result, flags={})
    if suffix in DOCUMENTS and reader_text is not None:
        # a scan or a picture Kentucky AI's document reader already read: its text, not a second reading of the pages
        lines = [{'text': t.strip(), 'page': None, 'uncertain': False} for t in reader_text.splitlines() if t.strip()]
        result['ocr'] = True
        return _read_document(lines, [], filename, result, flags={})
    if suffix in DOCUMENTS:
        read = ci.document_read(data, suffix)
        lines = docs.read_lines(read)
        tables = []
        flags = {}
        try:
            for sheet in ci.document_sheets(read) or []:
                name = sheet[0]
                t = ci.read(data, filename, kind='items', max_bytes=costbook.MAX_BYTES, max_rows=MAX_ROWS, sheet=name)
                tables.append((t.headers, t.rows))
                flags.update(t.row_flags or {})
        except lib.LibraryError:
            pass
        if read.get('offline'):
            result['notes'].append('Read on this computer (scanned pages).')
        result['ocr'] = bool(read.get('ocr_pages') or read.get('needs_ocr') or read.get('offline')
                             or read.get('reader') == 'kentucky_ai' or suffix != '.pdf')
        return _read_document(lines, tables, filename, result, flags=flags)
    if suffix == '.iif':
        return _read_iif(data, filename, result)
    if suffix == '.txt':
        text = data.decode('utf-8', 'replace')
        return _read_document([{'text': t} for t in text.splitlines()], [], filename, result, flags={})
    if suffix == '.doc':
        result['notes'].append('Old Word (.doc) files cannot be read. Save it as .docx or PDF and drop it again.')
        return result
    result['notes'].append('This kind of file has no prices the app can read.')
    return result


def _read_pack(data, filename, result):
    try:
        pack = json.loads(data.decode('utf-8'))
    except ValueError:
        result['notes'].append('This price pack is damaged.')
        return result
    result.update(kind='pack', because=[pack.get('company') or 'a colleague'])
    for n, item in enumerate(pack.get('items') or [], 1):
        if isinstance(item, dict) and item.get('name'):
            result['rows'].append({'row': n, **{k: item.get(k) for k in ('name', 'unit', 'unit_cost', 'category', 'code',
                                                                          'vendor', 'trade', 'suggested_waste', 'hours_per_unit',
                                                                          'coverage', 'aliases')}, 'source': item.get('source')})
    for n, row in enumerate(pack.get('labor_classes') or [], 1):
        if isinstance(row, dict) and row.get('name'):
            result['labor'].append({k: row.get(k) for k in ('name', 'base_wage', 'burden_pct', 'fringe')})
    learned = pack.get('learned') or {}
    if isinstance(learned, dict):
        result['learned'] = {k: learned.get(k) for k in ('markups', 'inclusions', 'exclusions', 'terms', 'outline') if learned.get(k)}
    result['counts'] = {'items': len(result['rows']), 'labor': len(result['labor'])}
    return result


PLAIN_SHEET_ERROR = ('Each sheet should have one row of column names (Item, Unit, Price) above its prices. Open it, '
                     'put the prices on a plain sheet, and drop it again.')


_UNIT_PRICE_HEAD = re.compile(r'^\s*(?:unit\s*(?:price|bid|cost)|price\s*(?:each|per\s*unit)|bid\s*unit\s*price)\s*(?:\(\d+\))?\s*$', re.I)
_TOTAL_HEAD = re.compile(r'^\s*(?:total|extended|ext\.?|amount|total\s*(?:price|bid|cost|amount)|bid\s*amount)\s*(?:\(\d+\))?\s*$', re.I)


def _sheet_bid_tab(headers, rows, title=''):
    """A bid tab kept as a spreadsheet: one Unit Price (and Total) column per bidder. The low bidder is the one the
    tab's own TOTAL row puts lowest; without that row it is our sum over the lines, and every line asks (never the first
    bidder's column taken silently). None when the sheet is not laid out that way."""
    heads = [str(h or '') for h in headers]
    price_cols = [i for i, h in enumerate(heads) if _UNIT_PRICE_HEAD.match(h)]
    if len(price_cols) < 2:
        return None
    total_cols = [i for i, h in enumerate(heads) if _TOTAL_HEAD.match(h)]
    pick = lambda *pats: next((i for p in pats for i, h in enumerate(heads) if re.fullmatch(p, h.strip(), re.I)), None)
    c_name = pick(r'description', r'item description', r'description of (?:work|item)', r'bid item', r'pay item', r'work item',
                  r'item', r'name')
    c_unit = pick(r'unit', r'units', r'uom', r'u/?m', r'unit of measure')
    c_qty = pick(r'(?:approx\.?\s*|est\.?\s*|estimated\s*)?qty\.?', r'(?:approx\.?\s*|estimated\s*)?quantity', r'quantities')
    if c_name is None or c_unit is None:
        return None
    lines, printed = [], None
    for n, cells in rows:
        get = lambda i: cells[i] if i is not None and i < len(cells) else None
        name = str(get(c_name) or '').strip()
        if not name:
            continue
        nums = [docs.money(str(get(i))) if get(i) not in (None, '') else None for i in price_cols]
        if re.match(r'^\s*(?:grand\s+)?total', name, re.I) or not str(get(c_unit) or '').strip():
            if re.match(r'^\s*(?:grand\s+)?total', name, re.I) and total_cols:
                t = [docs.money(str(get(i))) if get(i) not in (None, '') else None for i in total_cols]
                if len(t) == len(price_cols) and all(v is not None for v in t):
                    printed = t
            continue
        unit_text = str(get(c_unit) or '').strip()
        unit, divisor = units.read_unit(unit_text)
        if not unit or unit in ('ls', 'lump sum') or re.search(r'lump', unit_text, re.I):
            continue
        qty = docs.money(str(get(c_qty))) if c_qty is not None and get(c_qty) not in (None, '') else None
        lines.append((n, name, unit, unit_text, qty, nums))
    if len(lines) < 3:
        return None
    width = len(price_cols)
    full = [l for l in lines if l[4] and all(v is not None for v in l[5])]
    if printed:
        low, unsure = min(range(width), key=lambda j: printed[j]), False
    elif full:
        sums = [sum(l[4] * l[5][j] for l in full) for j in range(width)]
        low, unsure = min(range(width), key=lambda j: sums[j]), True
    else:
        low, unsure = 0, True
    if re.search(r'engineer|estimate', str(title or ''), re.I):
        unsure = True                                      # an engineer's estimate column may sit among the bidders
    out = []
    for n, name, unit, unit_text, qty, nums in lines:
        price = nums[low]
        if price is None or price < 0:
            continue
        others = sorted(v for j, v in enumerate(nums) if v is not None and j != low)
        median = others[len(others) // 2] if others else None
        looks = (['bidder'] if unsure else []) + (['unbalanced'] if median and len(others) >= 2 and price < 0.25 * median else [])
        if divisor > 1:
            price = price / divisor
        out.append({'row': n, 'name': name[:200], 'code': '', 'unit': unit, 'unit_cost': round(price, 6), 'qty': qty,
                    'price_text': str(nums[low]), 'unit_text': unit_text, 'note': f'low bidder of {width}',
                    'look_types': looks, 'bidders': width, 'others_median': median})
    return out


def _read_workbook(data, filename, result):
    import costbook_imports as ci
    kinds = Counter()
    for sheet, header_row, headers, rows, title, flags in _sheets(data, filename):
        if isinstance(flags, dict) and flags.get('skipped'):
            result['notes'].append(f'{flags["skipped"]} sheet{"s were" if flags["skipped"] != 1 else " was"} not read '
                                   f'(the workbook has too many to read at once). Split it and drop the rest separately.')
            continue
        if isinstance(flags, dict) and flags.get('error'):
            result.setdefault('_sheet_errors', []).append(f'{sheet or "The sheet"}: {flags["error"]}')
            continue
        kind, because = sort.sort_table(headers, sheet=sheet, filename=filename, title=title)
        if kind == 'unknown' and _generic(headers, rows):
            kind = 'prices'      # a quote laid out Qty | Unit | Total: read as prices, each row asked whether it is a total
        tab = _sheet_bid_tab(headers, rows, title)
        if tab is not None:
            src = _source_for('bid_tab', {'date': _title_date(title, sheet)} if _title_date(title, sheet) else {}, filename, sheet)
            for r in tab:
                result['rows'].append({**r, 'sheet': sheet, 'source': src, 'category': 'subcontract'})
            result['sheets'].append({'name': sheet, 'kind': 'bid_tab', 'header_row': header_row})
            kinds['bid_tab'] += 1
            continue
        parts = _sage_estimate(headers, rows) or (_cost_db(headers, rows) if kind in ('prices', 'catalog', 'unknown', 'bid') else None)
        if parts:
            kind, because = 'catalog' if kind != 'bid' else 'bid', ['material and labor priced apart']
            src = _source_for('catalog' if kind == 'catalog' else 'bid', {'date': _title_date(title, sheet)} if _title_date(title, sheet) else {}, filename, sheet)
            for r in parts:
                result['rows'].append({**r, 'sheet': sheet, 'source': src, 'look_types': r.get('look_types') or []})
            if kind == 'bid':
                text_rows = [' '.join(str(c) for c in cells if c not in (None, '')) for _, cells in rows]
                marks = docs.markups(text_rows)
                if marks:
                    result.setdefault('learned', {}).setdefault('markups', []).extend(marks)
            result['sheets'].append({'name': sheet, 'kind': kind, 'header_row': header_row})
            kinds[kind] += 1
            continue
        result['sheets'].append({'name': sheet, 'kind': kind, 'header_row': header_row})
        src_kind = kind
        if kind == 'qb_items':
            found = _qb_items(headers, rows)
            src = _source_for('qb_items', {}, filename)
            src['label'] = 'QuickBooks item list'
            for r in found:
                result['rows'].append({**r, 'sheet': sheet, 'source': src})
            if found:
                result['notes'].append('QuickBooks items have no unit: they come in as EA. Change any sold per SF or LF.')
        elif kind == 'qb_purchases':
            for p in docs.qb_purchases(headers, rows):
                if p['credit']:
                    continue
                src = {'kind': 'accounting', 'label': f'Paid {p["vendor"]}{" " + p["ref"] if p["ref"] else ""}'.strip(),
                       'vendor': p['vendor'], 'ref': p['ref'], 'as_of': p['date'] or docs.today(), 'doc': filename}
                result['paid'].append({**p, 'file': filename})
                result['rows'].append({'row': p['row'], 'name': p['name'], 'code': p.get('code', ''), 'unit': '', 'unit_cost': p['unit_price'],
                                       'category': 'material', 'vendor': p['vendor'], 'sheet': sheet, 'source': src,
                                       'paid': True, 'description': p['memo']})
        elif kind == 'takeoff':
            result['notes'].append('Measured quantities from another product, no prices: import it into a project '
                                   '(Takeoff > Import quantities) instead.')
        elif kind == 'labor':
            staged = None
            try:
                staged = _stage_sheet('labor_classes', data, filename, sheet, header_row)
            except lib.LibraryError as exc:
                result['notes'].append(f'{sheet or "Labor"}: {exc.message}')
            for r in (staged or {}).get('rows') or []:
                entry = {k: r.get(k) for k in ('name', 'base_wage', 'burden_pct', 'fringe') if r.get(k) is not None}
                b = entry.get('burden_pct')
                if isinstance(b, (int, float)) and 0 < b < 1 and (r.get('base_wage') or 0) > 5:
                    entry['burden_pct'] = round(b * 100, 4)   # "0.38" in a burden column is 38 %, not 0.38 %
                    entry['note'] = f'Burden written {b:g}, read as {b * 100:g}%'
                elif isinstance(b, (int, float)) and 1 <= b < 2 and (r.get('base_wage') or 0) > 5:
                    entry['burden_pct'] = round((b - 1) * 100, 4)   # "1.35" is a multiplier: 35 % burden
                    entry['note'] = f'Burden written {b:g} (a multiplier), read as {(b - 1) * 100:g}%'
                result['labor'].append(entry)
        elif kind in ('prices', 'catalog'):
            read_before = len(result['rows'])
            effective = _title_date(title, sheet)
            src = _source_for('catalog' if kind == 'catalog' else 'prices', {'date': effective} if effective else {}, filename, sheet)
            staged = None
            try:
                staged = _stage_sheet('items', data, filename, sheet, header_row)
            except lib.LibraryError as exc:
                log.info('staging %s/%s: %s', filename, sheet, exc.message)
            found = (staged or {}).get('rows') or []
            if not found or not any(r.get('unit_cost') is not None for r in found):
                found = [{**r, 'look_types': ['uncertain'] if r.get('uncertain') else []} for r in _generic(headers, rows)]
            sections = _section_rows(headers, rows)
            mapping = (staged or {}).get('mapping') or {}
            price_cols = [headers.index(mapping[f]) for f in ('unit_cost', 'material_cost', 'labor_cost') if mapping.get(f) in headers]
            unit_col = headers.index(mapping['unit']) if mapping.get('unit') in headers else None
            raw_by_row = {n: cells for n, cells in rows}
            percent = (flags or {}).get('_percent') or set()
            checks = xlsx_checks(data, sheet) if Path(filename).suffix.lower() in ('.xlsx', '.xlsm') else {}
            has_qty = any(re.fullmatch(r'\s*(qty|quantity|qty\.|takeoff quantity|measured quantity|count)\s*', str(h or ''), re.I)
                          for h in headers)
            name_col = headers.index(mapping['name']) if mapping.get('name') in headers else None
            seen_prices: dict[str, list] = {}
            if name_col is not None and price_cols:
                # the same name priced twice in one sheet (3.85 and 38.50): staging keeps one, so ask which
                for _, cells in rows:
                    nm = cells[name_col] if name_col < len(cells) else None
                    pr = docs.money(cells[price_cols[0]]) if price_cols[0] < len(cells) and cells[price_cols[0]] not in (None, ci.MISSING) else None
                    un = cells[unit_col] if unit_col is not None and unit_col < len(cells) else ''
                    if nm and pr:
                        sz = ' '.join(str(cells[i]) for i in _size_cols(headers, name_col, unit_col, price_cols) if i < len(cells) and cells[i] is not None)
                        seen_prices.setdefault(match.normalize(str(nm)) + '|' + str(un or '').strip().lower() + '|' + sz, []).append(pr)
            size_cols = _size_cols(headers, name_col, unit_col, price_cols)
            if size_cols and name_col is not None:
                names_seen = Counter(match.normalize(str(c[name_col])) for _, c in rows if name_col < len(c) and c[name_col])
                if any(v > 1 for v in names_seen.values()) and len(found) < sum(names_seen.values()):
                    # staging keeps one row per name; the Size column makes them different items
                    generic = _generic(headers, rows)
                    if len(generic) > len(found):
                        found = [{**g, 'look_types': ['uncertain'] if g.get('uncertain') else []} for g in generic]
            for r in found:
                r['sheet_has_qty'] = has_qty
                cells0 = raw_by_row.get(r.get('row')) or []
                un0 = cells0[unit_col] if unit_col is not None and unit_col < len(cells0) else ''
                sz0 = ' '.join(str(cells0[i]) for i in _size_cols(headers, name_col, unit_col, price_cols) if i < len(cells0) and cells0[i] is not None)
                prices = seen_prices.get(match.normalize(str(r.get('name') or '')) + '|' + str(un0 or '').strip().lower() + '|' + sz0) or []
                if len(prices) > 1 and max(prices) > 1.5 * min(prices):
                    r['several'] = prices
                    r['look_types'] = list(r.get('look_types') or []) + ['several_prices']
                    r['price_text'] = ', '.join(units.money(x) for x in prices[:6])
                cells = raw_by_row.get(r.get('row')) or []
                written_unit = str(cells[unit_col]) if unit_col is not None and unit_col < len(cells) and cells[unit_col] not in (None, ci.MISSING) else ''
                looks = list(r.get('look_types') or [])
                odd = next((str(cells[c]) for c in price_cols if c < len(cells) and odd_price(cells[c], written_unit)), '')
                if odd:
                    looks.append('odd_price')
                    r['price_text'] = odd
                if any((r.get('row'), c) in percent for c in price_cols):
                    looks.append('percent')
                if unit_col is None and kind != 'catalog' and r.get('unit_cost') is not None:
                    looks.append('missing_unit')
                if r.get('row') in (checks.get('hidden_rows') or ()):
                    looks.append('hidden')
                stale = next((checks['stale'][(r.get('row'), c + 1)] for c in price_cols if (r.get('row'), c + 1) in (checks.get('stale') or {})), None)
                if stale:
                    looks.append('stale')
                    r['note'] = f'Excel saved {stale[0]:g}; the formula in the cell computes {stale[1]:g}'
                r = dict(r, look_types=list(dict.fromkeys(looks)))
                r = _per_one_row(dict(r))
                if not r.get('category'):
                    r['category'] = 'material'
                for extra_col in size_cols:
                    v = str(cells[extra_col] if extra_col < len(cells) and cells[extra_col] is not None else '').strip()
                    if v and v.lower() not in str(r.get('name') or '').lower() and len(v) <= 20 and not re.fullmatch(r'per\s+\w+', v, re.I):
                        r['name'] = f'{r["name"]} {v}'      # "Type L Copper Pipe" + Size 3/4" + Length 20 ft: one item per size
                nm = str(r.get('name') or '')
                if re.search(r'\b(?:sub\s*-?\s*total|grand\s+total|total)\b', nm, re.I) and not re.search(r'[a-z]{3,}.*\b(?:station|system)\b', nm, re.I):
                    continue      # "Division 03 Subtotal": a sum, not an item
                mk = re.match(r'^\s*(overhead(?:\s*(?:&|and)\s*profit)?|o\s*&\s*p|profit|fee|bond|insurance|contingency|sales\s+tax|tax)\b', nm, re.I)
                row_text = ' '.join(str(c) for c in (raw_by_row.get(r.get('row')) or []) if c not in (None, ''))
                if mk and ((r.get('unit_cost') is not None and 0 < r['unit_cost'] <= 1) or re.search(r'\d\s*%', row_text)):
                    pct = (r.get('unit_cost') or 0) * 100 if (r.get('unit_cost') or 0) <= 1 else r['unit_cost']
                    pm = re.search(r'(\d+(?:\.\d+)?)\s*%', row_text)
                    pct = float(pm.group(1)) if pm else pct
                    key = {'o & p': 'overhead_profit', 'o&p': 'overhead_profit', 'fee': 'profit', 'sales tax': 'tax'}.get(
                        re.sub(r'\s+', ' ', mk.group(1).lower()), re.sub(r'\s*(?:&|and)\s*', '_', mk.group(1).lower()).replace(' ', '_'))
                    key = {'overhead_profit': 'overhead_profit'}.get(key, key)
                    if 0 < pct <= 50:
                        result.setdefault('learned', {}).setdefault('markups', []).append(
                            {'key': key, 'label': mk.group(1).strip().title(), 'value': round(pct, 4), 'evidence': row_text[:200], 'basis': ''})
                    continue      # "Overhead 0.08" is the bid's markup, not a Library item
                if str(r.get('unit') or '').lower() in ('ls', 'lot', 'job', 'lump sum') or re.search(r'\b(?:alternate|alt\.?\s*#?\d|allowance|general conditions)\b', nm, re.I):
                    r['look_types'] = list(r.get('look_types') or []) + ['lump_sum']
                r = _sheet_math(r, cells, headers, price_cols or [c for c in (docs.table_columns(headers)['price'],
                                                                            docs.table_columns(headers)['amount']) if c is not None][:1])
                result['rows'].append({**r, 'sheet': sheet, 'section': sections.get(r.get('row'), ''), 'source': src})
            # rows the staging reader left out because their price says something else ("incl.", "N/C", "#REF!", a formula
            # Excel never calculated): shown as needing a look with no price, never dropped unseen
            name_col = headers.index(mapping['name']) if mapping.get('name') in headers else None
            taken = {r.get('row') for r in found}
            for n, cells in rows:
                if n in taken or name_col is None or name_col >= len(cells):
                    continue
                name = str(cells[name_col] or '').strip()
                said = next((str(cells[c]).strip() for c in price_cols if c < len(cells) and cells[c] not in (None, '', ci.MISSING)
                             and str(cells[c]).strip()), '')
                left = (flags or {}).get(n) or {}
                if not name or not re.search(r'[A-Za-z]{3}', name) or re.match(r'^\s*(sub)?total|^\s*grand total', name, re.I):
                    continue
                if not said and 'formula' not in str(left.get('left_out', '')):
                    continue
                if said and _PLAIN_MONEY.match(said):
                    continue
                result['rows'].append({'row': n, 'name': name[:200], 'unit': units.read_unit(str(cells[unit_col]) if unit_col is not None
                                       and unit_col < len(cells) and cells[unit_col] not in (None, ci.MISSING) else '', supplier=False)[0],
                                       'unit_cost': None, 'category': 'material', 'sheet': sheet, 'source': src,
                                       'price_text': said or 'a formula with no saved value', 'look_types': ['no_price_text']})
            result['counts']['left_out'] = result['counts'].get('left_out', 0) + ((staged or {}).get('left_out') or 0)
            # a priced sheet nothing was read from, or priced rows with no name: said, never skipped unseen (W13: a
            # second sheet headed SKU | Cost came in as nothing and the review never mentioned it)
            where = f'Sheet "{sheet}"' if sheet else 'This sheet'
            if len(result['rows']) == read_before and rows:
                cols = ', '.join(str(h) for h in headers if h not in (None, '') and not str(h).startswith('Column '))[:120]
                result['notes'].append(f'{where}: {len(rows)} row{"s were" if len(rows) != 1 else " was"} not read: no column '
                                       f'names the items{f" (its columns: {cols})" if cols else ""}. Add a Description '
                                       'column and drop it again.')
            elif name_col is not None and price_cols:
                nameless = sum(1 for n, cells in rows if n not in taken
                               and (name_col >= len(cells) or cells[name_col] in (None, '', ci.MISSING) or not str(cells[name_col]).strip())
                               and any(c < len(cells) and isinstance(docs.money(cells[c]), (int, float)) and docs.money(cells[c])
                                       for c in price_cols))
                if nameless:
                    result['notes'].append(f'{where}: {nameless} priced row{"s have" if nameless != 1 else " has"} no '
                                           'description and {} not read. Add a name to {} and drop the file again.'.format(
                                               'were' if nameless != 1 else 'was', 'them' if nameless != 1 else 'it'))
        else:
            if rows:
                result['notes'].append(f'{sheet or "This sheet"}: no prices found.')
            continue
        kinds[src_kind] += 1
    if not kinds and any('limited to' in e for e in result.get('_sheet_errors') or []):
        result['notes'].append(f'A sheet has more than {MAX_ROWS:,} rows, more than one drop reads. Split it into smaller sheets '
                               '(or save only the price columns) and drop them again.')
    elif not kinds and result.get('_sheet_errors'):
        result['notes'].append('No price table was found. ' + PLAIN_SHEET_ERROR)
    result.pop('_sheet_errors', None)
    if kinds:
        result['kind'] = kinds.most_common(1)[0][0]
        result['because'] = [k for k in (result['sheets'] and [s['kind'] for s in result['sheets']])][:1]
    result['counts'].update(items=len(result['rows']), labor=len(result['labor']), paid=len(result['paid']))
    return result


def _title_date(title: str, sheet: str = '') -> str:
    """The date a price sheet says it is good from ("Price list effective 3/1/2026", "Prices as of Jan 5, 2026",
    "Quote date: 2/3/2025"), else a year in the sheet's name ("2024", "Old 2019") as that year's first day."""
    m = re.search(r'(?:effective|as of|dated?|date\s*:|updated|revised|quote date|issued|prices? (?:good|valid) (?:from|starting))'
                  r'\s*:?\s*(.{6,24})', title or '', re.I)
    found = docs.parse_date(m.group(1)) if m else ''
    if not found and title:
        found = docs.parse_date(title)
    if not found:
        y = re.search(r'(?<!\d)(19[89]\d|20[0-4]\d)(?!\d)', sheet or '') or re.search(r'\bq[1-4]\s*(20[0-4]\d)\b', title or '', re.I)
        if y:
            found = f'{y.group(1)}-01-01'
    return found if found and found <= docs.today() else ''      # "valid through" a later day is not when it was priced


_CELL = re.compile(r'\$?([A-Z]{1,3})\$?(\d{1,7})')


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def xlsx_checks(data: bytes, sheet: str) -> dict:
    """What a values-only read of an .xlsx cannot see: rows the workbook hides, and formulas whose saved result is not
    what they compute (a workbook edited by another program and never recalculated). Simple arithmetic formulas over
    cells of the same sheet are recomputed; anything else is left as Excel saved it."""
    import openpyxl
    out = {'hidden_rows': set(), 'stale': {}, 'hidden_cols': set()}
    try:
        wb_f = openpyxl.load_workbook(io.BytesIO(data), read_only=False, data_only=False, keep_links=False)
        wb_v = openpyxl.load_workbook(io.BytesIO(data), read_only=False, data_only=True, keep_links=False)
    except Exception:   # noqa: BLE001 - the checks are extra care, never a reason to refuse
        return out
    try:
        name = sheet if sheet in wb_f.sheetnames else wb_f.sheetnames[0]
        wf, wv = wb_f[name], wb_v[name]
        out['hidden_rows'] = {r for r, dim in wf.row_dimensions.items() if dim.hidden}
        out['hidden_cols'] = {_col_index(c) for c, dim in wf.column_dimensions.items() if dim.hidden}
        checked = 0
        for row in wf.iter_rows(max_row=min(wf.max_row or 0, 20000)):
            for cell in row:
                if not (isinstance(cell.value, str) and cell.value.startswith('=')) or checked > 5000:
                    continue
                checked += 1
                expr = cell.value[1:].upper()
                if not re.fullmatch(r'[A-Z0-9$.+\-*/() ]+', expr):
                    continue
                def ref(m):
                    v = wv.cell(row=int(m.group(2)), column=_col_index(m.group(1))).value
                    return repr(float(v)) if isinstance(v, (int, float)) else 'None'
                code = _CELL.sub(ref, expr)
                if 'None' in code or not re.fullmatch(r'[0-9.+\-*/() e]+', code):
                    continue
                try:
                    computed = eval(compile(code, '<cell>', 'eval'), {'__builtins__': {}}, {})   # digits and operators only
                except Exception:   # noqa: BLE001
                    continue
                saved = wv.cell(row=cell.row, column=cell.column).value
                if isinstance(saved, (int, float)) and isinstance(computed, (int, float)) and \
                        abs(saved - computed) > max(0.01, 0.005 * abs(computed)):
                    out['stale'][(cell.row, cell.column)] = (saved, round(computed, 4))
    finally:
        wb_f.close()
        wb_v.close()
    return out


def _section_rows(headers, rows):
    """The section heading above each row ("METAL FRAMING", "GYPSUM BOARD"): a row with one text cell and no price."""
    out, current = {}, ''
    for n, cells in rows:
        filled = [str(c).strip() for c in cells if c not in (None, '') and str(c).strip() and not str(c).startswith('<')]
        if len(filled) == 1 and not re.search(r'\d', filled[0]) and len(filled[0]) <= 60:
            current = filled[0]
            continue
        out[n] = current
    return out


def _read_document(lines, tables, filename, result, *, flags):
    texts = [l['text'] if isinstance(l, dict) else str(l) for l in lines]
    whole = '\n'.join(texts)
    # "Installed unit prices, including material and labor": every line of this quote is a sub's installed price
    installed_doc = bool(re.search(r'install(?:ed)? (?:unit )?pric|includ\w* (?:all )?material,? (?:and|&) labor|'
                                   r'material (?:and|&) labor includ|furnish(?:ed)? and install(?:ed)? (?:unit )?pric',
                                   whole[:4000], re.I))
    result['text'] = whole[:20000]
    kind, because = sort.sort_document(whole, filename)
    head = docs.header(texts)
    result.update(kind=kind, because=because, head=head)
    rows, seen = [], set()
    lump = 0
    tab_rows = docs.bid_tab_items(lines) if kind != 'bid_tab' else None
    structural = bool(tab_rows) and len(tab_rows) >= 5 and sum(1 for r in tab_rows if r['bidders'] >= 2) >= 0.6 * len(tab_rows) \
        and sum(1 for r in tab_rows if r['math'] == 'ok') >= 0.5 * len(tab_rows)    # several bidders' prices, proven by extensions
    if (kind != 'bid' and docs.is_bid_tab(whole)) or docs.is_bid_tab(whole, strong=True) or structural:
        kind = 'bid_tab'
        result.update(kind=kind, because=['bid tabulation'])
        first = {}
        for r in docs.bid_tab_items(lines):
            key = match.normalize(r['name']) + '|' + r['unit']
            if key in first:
                # several contracts or sections in one file price the same item differently: which one is asked
                kept = first[key]
                if abs((kept.get('unit_cost') or 0) - (r.get('unit_cost') or 0)) > 0.005:
                    kept.setdefault('several', [kept['unit_cost']]).append(r['unit_cost'])
                continue
            first[key] = r
            seen.add(key)
            rows.append(r)
        tables = [] if rows else tables
    for headers, trows in tables:
        for r in docs.table_items(headers, trows, flags=flags):
            if not r['unit'] or r['unit'] in ('ls',):
                lump += 1
                continue
            key = match.normalize(r['name'])
            if key in seen:
                continue
            seen.add(key)
            rows.append(r)
    split = docs.parts_lines(lines) if kind != 'bid_tab' else []
    if len(split) >= 3 and len({match.normalize(x['name']) for x in split}) > len(rows) // 2:
        names = {match.normalize(x['name']) for x in split}

        def _same_line(r):
            # the same estimate line read whole by another reader ("017413200052 Cleaning up ..., per | day | 52,497.50",
            # its extended total taken as a price): the line read in parts wins
            k = match.normalize(re.sub(r'^\s*\d{6,}\s+', '', str(r.get('name') or '')))
            return k in names or len(k) > 12 and any(n.startswith(k) or k.startswith(n) for n in names if len(n) > 12)
        rows = [r for r in rows if not _same_line(r)]
        rows.extend(split)
        seen.update(match.normalize(x['name']) for x in split)
    disc = docs.discount_items(lines) if kind != 'bid_tab' else []
    if len(disc) >= 3 and len(disc) > len(rows):
        rows = [r for r in rows if match.normalize(r['name']) not in {match.normalize(x['name']) for x in disc}]
        for r in disc:
            key = match.normalize(r['name'])
            if key not in seen:
                seen.add(key)
                rows.append(r)
    book = docs.price_book_items(lines) if kind != 'bid_tab' and len(disc) < 3 else []
    proven = docs.math_lines(lines) if kind != 'bid_tab' and len(disc) < 3 else []
    have = {match.normalize(r['name']) for r in rows}
    if proven and len(proven) >= max(1, len(rows) // 2):
        for r in proven:
            key = match.normalize(r['name'])
            if key in have or any(key in h or h in key for h in have if len(h) > 5):
                continue
            have.add(key)
            seen.add(key)
            rows.append(r)
    if len(book) >= 3 and len(book) > len(rows):
        if True:
            for r in book:
                key = match.normalize(r['name'])
                if key in seen:
                    continue
                seen.add(key)
                rows.append(r)
            list_book = re.search(r'\blist\s+price', whole[:20000], re.I)
            for r in rows:
                if r.get('list_price') and list_book:
                    r['look_list'] = True
    for r in docs.prose_items(lines):
        key = match.normalize(r['name'])
        key = re.sub(r'^(?:ea|ft|lf|sf|pc|pcs)\s+', '', key)
        if key in seen or any(key in s or s in key for s in seen if len(s) > 5):
            continue
        seen.add(key)
        rows.append(r)
    rows = [r for r in rows if str(r.get('unit') or '').lower() not in ('page', 'pages', 'pg')]   # "PRICE LIST - page 2"
    if kind == 'unknown' and rows:
        kind = 'prices'
        result['kind'] = 'prices'
    src = _source_for(kind if kind in ('quote', 'invoice', 'bid', 'bid_tab') else 'prices', head, filename)
    sell = False
    if kind == 'bid':
        marks = docs.markups(lines)
        learned = docs.sections(lines)
        rates = docs.labor_rates(lines)
        for headers, trows in tables:
            for r in docs.table_labor_rates(headers, trows):
                if r['name'].lower() not in {x['name'].lower() for x in rates}:
                    rates.append(r)
        tax_in = bool(re.search(r'(?:prices?|above|quote|proposal|all)\s+(?:\w+\s+){0,3}includes?\s+(?:all\s+)?(?:applicable\s+)?(?:sales\s+)?tax', whole, re.I))
        result['tax_in'] = tax_in
        # markups and tax a quote says are inside its prices are the sender's, not this company's defaults
        own = [m for m in marks if not m.get('included') and not (m['key'] == 'tax' and tax_in)]
        learned.update(markups=own, labor_rates=rates, valid_days=head.get('valid_days'))
        result['learned'] = learned
        sell = bool(re.search(r'(?:overhead|profit|markup|o\s*&\s*p)(?:[^.\n]|\.\d){0,80}\b(?:included|includes|carried in|built in)|'
                              r'\b(?:includes?|included)\b[^.]{0,40}(?:overhead|profit|markup)', whole, re.I))
        pct = sum(m['value'] for m in marks if m['key'] in ('overhead', 'profit', 'overhead_profit'))
        result['sell_pct'] = pct if sell and pct else 0
    for r in rows:
        r['name'] = re.sub(r'\s*[|¦]+\s*$', '', str(r.get('name') or '')).strip()     # a table rule read as a bar
        # "ORD | SHP | DESCR": the ordered and shipped counts read in front of the name ("40 40 SA AIR BARRIER ...")
        lead = re.match(r'^(\d{1,4})\s+(\d{1,4})\s+(?=[A-Za-z#])', r['name'])
        if lead and len(r['name']) - lead.end() >= 6:
            r['name'] = r['name'][lead.end():]
        if result.get('ocr'):
            # a scanned line's quantity columns read into its name ("45 SF box 4 1", "30 oz cartridge 6")
            trimmed = re.sub(r'(?:\s+\d{1,3}){1,3}\s*$', '', r['name'])
            if trimmed != r['name'] and re.search(r'[a-z)]$', trimmed, re.I) and len(trimmed) >= 8:
                r['name'] = trimmed
            # "/C" or "/M" read as "IC", "I M": a price per hundred or thousand written after the name
            per = re.search(r'\s+[Il1|/]\s?([CM])\s*$', r['name']) or (
                re.search(r'\s+([CM])\s*$', r['name']) if units.LINEAR_GOODS.search(r['name']) and (r.get('unit_cost') or 0) > 10 else None)
            if per and r.get('unit_cost') is not None and str(r.get('unit') or '').lower() in ('', 'ea', 'lf', 'ft'):
                r['name'] = r['name'][:per.start()].strip()
                each, unit, note = units.per_one(r['unit_cost'], per.group(1), r['name'])
                r.update(unit_cost=round(each, 6), unit=unit, note=note)
        r.update(sheet='', source=src, look_types=['uncertain'] if r.get('uncertain') and r.get('math') != 'ok' else [])
        if r.get('math') == 'mismatch':
            r['look_types'].append('math')
        elif result.get('ocr') and r.get('math') != 'ok' and 'uncertain' not in r['look_types']:
            r['look_types'].append('scan')     # OCR with no printed total to confirm it: the person compares
        if r.get('unbalanced'):
            r['look_types'].append('unbalanced')
        if r.get('two_lists') and r.get('math') != 'ok':
            r['look_types'].append('two_lists')
        if r.get('bidder_unsure'):
            r['look_types'].append('bidder')
        line = texts[r['row'] - 1] if isinstance(r.get('row'), int) and 0 < r['row'] <= len(texts) else ''
        if result.get('tax_in') or re.search(r'\binclud\w*\s+(?:sales\s+)?tax|tax\s+included', line, re.I):
            r['look_types'].append('tax_included')
        if r.get('no_unit_written') and units.needs_unit(r.get('name')):
            r['look_types'].append('missing_unit')
        if r.get('look_list'):
            r['look_types'].append('list_price')
        if r.get('several'):
            r['look_types'].append('several_prices')
            r['price_text'] = ', '.join(units.money(p) for p in r['several'][:6])
        if kind == 'bid_tab':
            r['category'] = 'subcontract'
            continue
        stated = r.get('category') if r.get('category') in ('labor', 'material', 'equipment', 'subcontract') else None
        r['category'] = 'labor' if re.match(r'^(install|labor|hang|tape|paint|set|lay)\b', r['name'], re.I) and kind == 'bid' else 'material'
        if kind == 'bid':
            # an old bid's lines are what was bid: installed scope is a sub's or the company's price for the work; a
            # product line (a size, a pack, no install words) is a material price
            installed = re.search(r'\b(?:install(?:ed|ation)?|furnish|complete|f\s*&\s*i|labor|by sub|per (?:sf|lf|sy) of)\b|'
                                  r'\b(?:wall|ceiling|floor|roof) (?:system|assembly)\b', r['name'], re.I)
            product = re.search(r'\d+(?:-\d+/\d+|/\d+)?\s*(?:"|in\b|ga\b|mm\b)|\b\d+\s*(?:\'|ft)\b|\b(?:coil|roll|box|bag|pail|stick|sheet|bundle|carton|kit)\b',
                                r['name'], re.I)
            r['category'] = 'labor' if r['category'] == 'labor' else ('material' if product and not installed else 'subcontract')
        if kind == 'quote' and r['category'] == 'material' and (installed_doc or re.search(
                r'\binstall(?:ed|ation)?\b|\bf\s*&\s*i\b|furnish(?:ed)? and install', r['name'], re.I)):
            r['category'] = 'subcontract'     # a sub's quote of installed unit prices: material and labor in one price
        if stated:
            r['category'] = stated            # the line priced its labor, material and equipment apart
        if kind == 'bid':
            if result.get('sell_pct'):
                r['look_types'].append('sell_price')
        if head.get('vendor') and kind in ('quote', 'invoice'):
            r['vendor'] = head['vendor']
        if kind == 'invoice':
            result['paid'].append({'name': r['name'], 'vendor': head.get('vendor', ''), 'date': head.get('date', ''),
                                   'ref': head.get('ref', ''), 'qty': r.get('qty'), 'unit': r['unit'],
                                   'unit_price': r['unit_cost'], 'amount': r.get('amount'), 'file': filename})
            r['paid'] = True
    result['rows'] = rows
    for headers, trows in tables:
        pass
    if kind == 'bid':
        for line in result['learned'].get('labor_rates') or []:
            result['labor'].append({'name': line['name'], 'base_wage': line['rate'], 'burden_pct': 0, 'fringe': 0,
                                    'evidence': line.get('evidence', ''), 'loaded': True})
    result['counts'] = {'items': len(rows), 'labor': len(result['labor']), 'paid': len(result['paid']), 'lump_sums': lump}
    if lump:
        result['notes'].append(f'{lump} lump sum{"s" if lump != 1 else ""} left out: they price this job, not a unit of work.')
    return result


# ── the whole drop ────────────────────────────────────────────────────────────────────────────────────────────────
def _age_rank(row):
    """Which of two prices for one item is newer: a date printed on the document beats the day an undated file was read."""
    src = row.get('source') or {}
    return (bool(src.get('dated', src.get('kind') in ('quote', 'invoice', 'accounting', 'bid'))), src.get('as_of', ''))


SKU_LEAD = re.compile(r'^([A-Z]{1,5}-\d{3,}[A-Z0-9-]*|[A-Z]{1,5}(?:-[A-Z]{1,5})+-\d{2,}[A-Z0-9-]*|\d{6,}|'
                      r'[A-Z]{2,4}\d{4,}[A-Z0-9-]*)\s+(?=[A-Za-z0-9#"(])')
# "PD-4 Floor prep compound": a short part number, split off only when the file prints its lines that way (two or more),
# and never a size or a rating ("CAT-6 cable", "RTU-1 rooftop unit", "R-13 batt" has one letter and is not matched)
SHORT_SKU = re.compile(r'^([A-Z]{2,4}-\d{1,2}[A-Z]?)\s+(?=[A-Z][a-z])')
NOT_SKU = {'CAT', 'MC', 'AC', 'NM', 'UF', 'SO', 'EMT', 'PVC', 'ABS', 'SCH', 'PEX', 'SDR', 'MDF', 'OSB', 'LVL', 'PSL', 'CMU',
           'RTU', 'AHU', 'VAV', 'EF', 'FCU', 'UH', 'CUH', 'UL', 'IBC', 'NO', 'GA', 'AWG', 'TYPE', 'HP', 'KW', 'LED', 'CL'}
CHARGE = re.compile(r'^(?:fuel\s+)?surcharge|^(?:fuel|energy|environmental|small order|minimum order|hazmat|cutting|'
                    r'restocking|pallet|core|crate|cut|delivery|freight|shipping|handling|service|credit card|late)\s*'
                    r'(?:&\s*handling\s*)?(?:charge|fee|deposit|surcharge)s?\b|^(?:freight|shipping|delivery|handling|shipping\s*'
                    r'(?:&|and)\s*handling|freight\s+out|freight\s+in|s\s*&\s*h|restocking|core deposit|pallet deposit)\s*$', re.I)
SUM_LINE = re.compile(r'^\s*(?:sub\s*-?\s*total|grand\s+total|total\s+(?:due|amount|bid|price|material)|amount\s+due|'
                      r'balance\s+due|invoice\s+total)\b|\bsubtotal\b.*\d', re.I)


def _stated_div(row) -> int:
    """100 or 1000 when the row's price was printed per hundred or per thousand ("42.66 C", "/M"), else 1."""
    for text in (row.get('unit_text'), str(row.get('price_text') or '').split()[-1:] and str(row.get('price_text')).split()[-1]):
        t = re.sub(r'^[/\s]+', '', str(text or '')).strip().upper()
        if t in ('C', 'CWT', 'PER C', 'HUNDRED'):
            return 100
        if t in ('M', 'MLF', 'MSF', 'MBF', 'PER M', 'THOUSAND'):
            return 1000
    return 1


def _units_from_twins(rows) -> None:
    """A line with no unit (QuickBooks keeps none) takes the unit another file wrote for the same product at a close
    price ("Rebar #4 stock lengths" with no unit at $0.87 and "... lb $0.88" on a quote). With no such twin, a product
    that is never sold each (ready-mix, rebar, pipe, paint) is asked about instead of coming in as EA."""
    with_unit = [r for r in rows if str(r.get('unit') or '').strip() and r.get('unit_cost') is not None]
    by_norm: dict[str, list] = {}
    for r in with_unit:
        by_norm.setdefault(match.normalize(r.get('name')), []).append(r)
    for r in rows:
        if str(r.get('unit') or '').strip() or r.get('unit_cost') is None or r.get('category') == 'labor':
            continue
        price = float(r['unit_cost'])
        close = lambda o: o.get('file') != r.get('file') and _cat_group(o) == _cat_group(r) and o.get('unit_cost') and \
            0.6 <= price / float(o['unit_cost']) <= 1.67
        twins = [o for o in by_norm.get(match.normalize(r.get('name')), []) if close(o)]
        if not twins:
            nm = match.Name(r.get('name'))
            twins = [o for o in with_unit if close(o) and match.score(nm, o.get('_nm') or o.setdefault('_nm', match.Name(o.get('name'))))[0] >= 0.95]
        per = []
        if not twins:
            # the twin printed its price per hundred or per thousand (an invoice's "HANGER WIRE 42.66 C"): a unitless
            # $45.15 for the same product is per hundred too, never $45.15 each
            per = [(o, div) for o in by_norm.get(match.normalize(r.get('name')), [])
                   for div in [_stated_div(o)] if div > 1 and o.get('file') != r.get('file') and _cat_group(o) == _cat_group(r)
                   and 0.6 <= price / (float(o['unit_cost']) * div) <= 1.67]
        found_units = {str(o['unit']).strip().lower() for o in twins}
        if per and len({d for _, d in per}) == 1:
            o, div = per[0]
            r['unit'], r['unit_cost'] = o['unit'], round(price / div, 6)
            r['unit_from'] = (o.get('source') or {}).get('label') or str(o.get('file'))
            r['note'] = (str(r.get('note') or '') + f" ${price:,.2f} per {'hundred' if div == 100 else 'thousand'}, as "
                         f"{r['unit_from']} prices it").strip()
        elif len(found_units) == 1:
            r['unit'] = twins[0]['unit']
            r['unit_from'] = (twins[0].get('source') or {}).get('label') or str(twins[0].get('file'))
        elif (units.needs_unit(r.get('name')) or (r.get('source') or {}).get('kind') == 'accounting' and (
                units.LINEAR_GOODS.search(str(r.get('name') or '')) or units.BULK_GOODS.search(str(r.get('name') or ''))) and
              not units.COUNTED_GOODS.search(str(r.get('name') or ''))) and 'missing_unit' not in (r.get('look_types') or []):
            # accounting keeps no unit: conduit, wire, pipe or rebar bought at $285 may be per hundred feet
            r['look_types'] = list(r.get('look_types') or []) + ['missing_unit']
    for r in with_unit:
        r.pop('_nm', None)


PIPING_TRADES = ('fire sprinkler', 'plumbing', 'mechanical')
_PIPING_PART = re.compile(r'\b(?:pipe|sch(?:edule)?\s?\d0|blk|black steel|tee|elbow|ell|90|45|coupling|union|nipple|reducer|'
                          r'valve|hanger|clevis|beam clamp|atr|all ?thread|threaded rod|rod coupling|escutcheon|gauge|strap|'
                          r'riser clamp|seismic brace|sway brace|cap|plug|bushing|flange|thread sealant|pipe dope|teflon tape|ptfe tape)\b', re.I)


def _declared_trades() -> list[str]:
    """The trades the company picked in its setup (Settings: trades in scope); [] when it picked none."""
    try:
        return [t for t in costbook.company_trade_ids() if t]
    except Exception:   # noqa: BLE001 - no setup: the files decide
        return []


def _sort_into_declared(rows, declared):
    """Rows sorted within the trades the company said it works in. A one-trade company's lines are its trade unless a
    line plainly names another (a sprinkler fitter's beam clamps and threaded rod are sprinkler parts); a several-trade
    company's line takes the declared trade its words point to, its own trade when that is one of them, and otherwise
    is left to the person (never pushed into a trade it does not name)."""
    plain = 6          # "sprinkler", "panelboard", "water closet": words only one trade uses
    # a file most of whose lines say another trade is that trade's price list (an electrician's drywall supplier
    # sheet: "20ga MTL STUD" is drywall framing, not electrical, even below the plain-word bar)
    # ... and so is a file none of whose lines names a picked trade at all (an old interiors bid in an electrician's
    # drop: "Tape & finish Level 4" is drywall)
    per_file, names_declared = {}, set()
    for r in rows:
        sc = sort.trade_scores(r.get('name'), r.get('unit') or '')
        if any(t in sc for t in declared):
            names_declared.add(r.get('file'))
        if sc:
            top = max(sc.values())
            leaders = [t for t, v in sc.items() if v == top]
            if len(leaders) == 1 and top >= 3:
                per_file.setdefault(r.get('file'), Counter())[leaders[0]] += 1
    file_trade = {}
    for f, c in per_file.items():
        lead, n = c.most_common(1)[0]
        if lead not in declared and ((n >= 5 and n >= 0.6 * sum(c.values())) or (f not in names_declared and n >= 2)):
            file_trade[f] = lead
    for r in rows:
        sc = sort.trade_scores(r.get('name'), r.get('unit') or '')
        top = max(sc.values()) if sc else 0
        leader = max(sc, key=sc.get) if sc else ''
        if r.get('file') in file_trade and r.get('trade'):
            continue                                 # another trade's file: each line keeps the trade its words gave it
        opening = sort.opening_of(r.get('name'))
        if opening and opening == leader and sum(1 for v in sc.values() if v == top) == 1:
            r['trade'] = opening                     # a window or a door is that, never the company's HVAC (retest 11)
            continue
        if len(declared) == 1:
            if not sc or leader in declared or top < plain or sum(1 for v in sc.values() if v == top) > 1:
                r['trade'] = declared[0]
            else:
                r['trade'] = leader
            continue
        mine = [t for t in declared if t in sc]
        if mine:
            r['trade'] = max(mine, key=lambda t: sc[t])
        elif r.get('trade') not in declared and top < plain:
            r['trade'] = r.get('trade') or ''


def _company_trades(rows):
    """The trades a company's files show it works in lend their name to the rows whose own words are weak or split
    ("4" grooved coupling" is electrical or fire sprinkler; "1" SCH 40 BLK STL 21'" says neither): a fire sprinkler
    company's beam clamps and threaded rod are fire sprinkler parts. Rows with a clear trade of their own keep it."""
    open_rows = [r for r in rows if r.pop('_own_trade', None) is not None]
    declared = _declared_trades()
    if declared:
        _sort_into_declared(open_rows, declared)
        return
    strong = Counter()
    for r in rows:
        sc = sort.trade_scores(r.get('name'), r.get('unit') or '')
        if sc:
            top = max(sc.values())
            leaders = [t for t, v in sc.items() if v == top]
            if len(leaders) == 1 and top >= 3:
                strong[leaders[0]] += 1
    total = sum(strong.values())
    if not total:
        return
    company = [t for t, n in strong.items() if n >= 3 and n >= 0.15 * total]
    if not company:
        return
    # one trade most of whose lines say so ("PORC 12X24 MATTE GREY" at a tile company): a line with no trade words
    # of its own is that trade's
    lead = max(strong, key=strong.get)
    only = lead if strong[lead] >= 0.6 * total and strong[lead] >= 5 else ''
    for r in open_rows:
        sc = sort.trade_scores(r.get('name'), r.get('unit') or '')
        top = max(sc.values()) if sc else 0
        piping = [t for t in company if t in PIPING_TRADES]
        if top >= 5 and sum(1 for v in sc.values() if v == top) == 1:
            leader = max(sc, key=sc.get)
            if leader in PIPING_TRADES and leader not in company and piping and _PIPING_PART.search(str(r.get('name') or '')):
                r['trade'] = max(piping, key=lambda t: strong[t])   # a sprinkler fitter's clevis hanger
            continue                                     # its own words settle it
        mine = [t for t in company if t in sc]
        if mine:
            r['trade'] = max(mine, key=lambda t: (sc[t], strong[t]))
            continue
        if piping and _PIPING_PART.search(str(r.get('name') or '')) and not sc:   # a joist hanger stays carpentry
            r['trade'] = max(piping, key=lambda t: strong[t])
        elif not sc and only and not r.get('trade'):
            r['trade'] = only


SYSTEM_WORDS = re.compile(r'partition|\b(?:wall|ceiling|floor|roof|door)\s+type\b|\btype\s+[a-z0-9]{1,3}\b|slab on grade|\bsog\b|'
                          r'footing|\bsystem\b|\bassembl|install|complete|furnish|\bf\s*&\s*i\b|\bwith\b|\bover\b|\bincl', re.I)


def _merged_category(a, b) -> str:
    """One item read from two files, one calling it a sub's installed price and one a material price. An old bid line
    whose price is close to what a supplier charges for the same product (within a third) is that product's price, so
    it stays material and an assembly can use it; a bid price well above the supplier's is installed work."""
    cats = {a.get('category'), b.get('category')}
    if 'subcontract' not in cats:
        return a.get('category') or b.get('category') or 'material'
    if cats != {'subcontract', 'material'}:
        return 'subcontract'
    sub, mat = (a, b) if a.get('category') == 'subcontract' else (b, a)
    if SYSTEM_WORDS.search(str(sub.get('name') or '')):
        return 'subcontract'                             # "Partition Type A", "Slab on grade 4 inch": installed work
    try:
        ratio = float(sub.get('unit_cost')) / float(mat.get('unit_cost'))
    except (TypeError, ValueError, ZeroDivisionError):
        return 'subcontract'
    return 'material' if 1 / 1.35 <= ratio <= 1.35 else 'subcontract'


_UNIT_WORD = re.compile(r'\b(pail|pl|roll|rl|bag|bg|box|bx|carton|ctn|case|cs|bundle|bdl|tube|spool|reel|coil|pair|pr|sheet|sht|'
                        r'kit|set|gal(?:lon)?|drum|jug|can)\.?\s*$', re.I)


def _unit_in_name(name) -> str:
    """The unit a name ends with ("THHN CU 12 STR 500FT RL", "LVT adhesive 4 gal pail"), or ''."""
    m = _UNIT_WORD.search(str(name or ''))
    return units.read_unit(m.group(1), supplier=False)[0] if m else ''


def _unit_of_twin(r: dict) -> str:
    return next((d.get('unit') for d in r.get('dupes') or [] if d.get('unit')), '')


def _cut_short(a: dict, b: dict) -> bool:
    """One file's name is the other's cut short ("TYVEK SUIT W/" and "TYVEK SUIT W/ HOOD CS 25", a narrow column or a
    scan), at a price within a third: the same item."""
    x, y = (match.normalize(a.get('name')), match.normalize(b.get('name')))
    short, long_ = (x, y) if len(x) <= len(y) else (y, x)
    if len(short.split()) < 2 or len(short) < 0.45 * len(long_) or not long_.startswith(short):
        return False
    try:
        ratio = float(a.get('unit_cost')) / float(b.get('unit_cost'))
    except (TypeError, ValueError, ZeroDivisionError):
        return False
    return 1 / 1.35 <= ratio <= 1.35


def _cat_group(row) -> str:
    """A sub's price and a material line of the same name and unit are one product (an estimate line "Partition Type A
    $/LF" and the drywall sub's quote for it); labor and equipment stay apart."""
    cat = str(row.get('category') or 'material')
    return 'material' if cat in ('material', 'subcontract') else cat


def _key(row) -> str:
    return match.normalize(row.get('name')) + '|' + str(row.get('unit') or '') + '|' + _cat_group(row)


FIX_LABELS = {
    'placeholder': {'keep': 'Add without a price', 'price': 'The price is right', 'skip': 'Leave it out'},
    'duplicate_code': {'keep': 'Keep it as its own item', 'skip': 'Leave it out'},
    'no_price': {'keep': 'Add without a price', 'skip': 'Leave it out'},
    'total_like': {'keep': 'It is a unit price', 'skip': 'Leave it out'},
    'ambiguous_price': {'keep': 'Use the price shown', 'skip': 'Leave it out'},
    'uncertain': {'keep': 'It matches the file', 'skip': 'Leave it out'},
    'ai_read': {'keep': 'It matches the file', 'skip': 'Leave it out'},
    'math': {'keep': 'The price is right', 'skip': 'Leave it out'},
    'scan': {'keep': 'They match the page', 'skip': 'Leave it out'},
    'percent': {'keep': 'It is a price', 'skip': 'Leave it out'},
    'two_lists': {'keep': 'It matches the page', 'skip': 'Leave it out'},
    'no_price_text': {'keep': 'Add without a price', 'skip': 'Leave it out'},
    'hidden': {'keep': 'Bring it in', 'skip': 'Leave it out'},
    'stale': {'keep': 'The saved price is right', 'skip': 'Leave it out'},
    'odd_price': {'keep': 'The number is right', 'skip': 'Leave it out'},
    'unbalanced': {'keep': 'Use it anyway', 'skip': 'Leave it out'},
    'unit_mismatch': {'keep': 'Keep the unit', 'skip': 'Leave it out'},
    'missing_unit': {'keep': 'Yes, each', 'skip': 'Leave it out'},
    'day_rate': {'keep': 'Use the hourly rate', 'skip': 'Leave it out'},
    'match': {'use': 'Same item', 'new': 'Add as new'},
    'sell_price': {'cost': 'Take out the markup', 'keep': 'Keep as stated'},
    'per_hundred': {'divide': 'Price is per hundred', 'keep': 'Price is each', 'skip': 'Leave it out'},
    'bidder': {'keep': 'Use this price', 'skip': 'Leave it out'},
    'out_of_line': {'keep': 'The price is right', 'skip': 'Leave it out'},
    'far_from_other_files': {'keep': 'The price is right', 'skip': 'Leave it out'},
    'implausible_price': {'keep': 'The price is right', 'skip': 'Leave it out'},
    'tax_included': {'keep': 'Keep as stated', 'skip': 'Leave it out'},
    'total_or_unit': {'keep': 'It is the price of one', 'divide_qty': 'It is the line total', 'skip': 'Leave it out'},
    'zero_price': {'keep': 'It really is free', 'skip': 'Leave it out'},
    'lump_sum': {'keep': 'Bring it in', 'skip': 'Leave it out'},
    'odd_unit': {'keep': 'Keep the unit', 'skip': 'Leave it out'},
    'unit_change': {'keep': 'Change the unit', 'skip': 'Leave it out'},
    'list_price': {'keep': 'Keep the list price', 'skip': 'Leave it out'},
    'several_prices': {'keep': 'Use the first price', 'skip': 'Leave it out'},
}


def _fixes(kind, actions):
    labels = FIX_LABELS.get(kind, {})
    return [{'action': a, 'label': labels.get(a) or {'keep': 'Keep it', 'skip': 'Leave it out', 'use': 'Same item',
                                                      'new': 'Add as new'}.get(a, a)} for a in actions]


def _look(kind, row, **extra):
    why, text = _LOOK.get(kind, ('', ''))
    if 'fixes' in extra:
        extra['fixes'] = _fixes(kind, extra['fixes'])
    out = {'why': kind, 'title': why, 'text': text, **extra}
    if kind == 'several_prices' and row.get('price_text'):
        out['text'] = (f'The file prices this item more than once ({row["price_text"]}). The first price is used. '
                       'Check which one fits your work.')
    if kind == 'sell_price':
        out.update(title='Price includes markup', text=f'This bid says its prices carry {extra.get("pct", 0):g}% overhead '
                   f'and profit. Your Library keeps cost, so it is taken out unless you keep it as stated.')
    return out


def _saved_as(row: dict, items) -> dict | None:
    """The Library item Accept saves this row onto when the review names none (costbook.stage_rows re-uses the entry of
    the row's name, cost type and code, as a file import does), or None."""
    name = str(row.get('name') or '').strip().lower()
    cat = row.get('category') or 'material'
    codes = {str(c).strip().lower() for c in (row.get('code'), row.get('sku')) if str(c or '').strip()}
    same = [i for i in items if str(i.get('name') or '').strip().lower() == name and (i.get('category') or 'material') == cat
            and (not codes or str(i.get('code') or '').strip().lower() in codes | {''})]
    return same[0] if len(same) == 1 else None


def _unit_changed(saved_unit, row: dict) -> bool:
    """The row prices the item in a unit its saved price cannot be converted to (LB and SF)."""
    was = units.read_unit(str(saved_unit or ''), supplier=False)[0]
    now = units.read_unit(str(row.get('unit') or ''), supplier=False)[0]
    return bool(was and now and was != now and units.factor(was, now, row.get('name')) is None)


def finish(drop: dict) -> dict:
    """Trades, matches against the Library, duplicates across files, the review flags and the totals."""
    import costbook_review
    book = costbook.load()
    library = [dict(r, _name=match.Name(r.get('name'))) for r in book['items'].values()]
    by_id = {r['id']: r for r in book['items'].values()}
    confirmed_tags = costbook_review.tags()
    rows = []
    for f in drop['files']:
        read = f.pop('_read', None)
        if read is None:
            continue
        if read.get('history'):
            import library_history
            library_history.save_doc(f.get('name') or '', read.pop('history'))
        read.pop('history', None)
        own = [sort.trade_for(r.get('name'), r.get('unit') or '', section=r.get('section') or '', sheet=r.get('sheet') or '')
               for r in read['rows']]
        counted = Counter(t for t in own if t)
        main = counted.most_common(1)
        # a row with no trade words takes the file's trade only when the file is one trade's (a mixed bid summary's
        # "Gypsum 1/2 4x8" after a run of concrete lines is not concrete)
        top2 = counted.most_common(2)
        clear_lead = len(top2) > 1 and top2[0][1] >= 0.5 * sum(counted.values()) and top2[0][1] >= 2 * top2[1][1] and top2[0][1] >= 6
        if main and (main[0][1] >= 0.7 * max(1, sum(counted.values())) or clear_lead):
            main = main[0][0]
        else:
            main = sort.trade_from_label(f['name']) if not main else ''
        for n, r in enumerate(read['rows']):
            r = dict(r)
            r['file'] = f['index']
            r['_own_trade'] = None if r.get('trade') else own[n]     # a trade the file states is kept
            r['trade'] = r.get('trade') or own[n] or sort.trade_for(r.get('name'), r.get('unit') or '', section=r.get('section') or '',
                                                                   sheet=r.get('sheet') or '', fallback=main)
            if read.get('sell_pct') and 'sell_price' in (r.get('look_types') or []):
                r['sell_pct'] = read['sell_pct']
            rows.append(r)
        f['learned'] = read.get('learned') or {}
        f['labor'] = read.get('labor') or []
        f['paid'] = read.get('paid') or []
    _company_trades(rows)
    for r in rows:
        lead = re.match(r'^(\d{1,4})\s+(\d{1,4})\s+(?=\S)', str(r.get('name') or ''))
        if lead and lead.group(1) == lead.group(2) and len(r['name']) - lead.end() >= 6:
            r['name'] = r['name'][lead.end():]          # "40 40 362S125-33 STUD": ordered and shipped counts in front
    short = Counter(r['file'] for r in rows if not r.get('code') and (m := SHORT_SKU.match(str(r.get('name') or '')))
                    and m.group(1).split('-')[0] not in NOT_SKU)
    for r in rows:
        name, code = str(r.get('name') or ''), str(r.get('code') or '').strip()
        if code and name[:len(code) + 1].lower() == code.lower() + ' ' and len(name) - len(code) > 3:
            r['name'] = name[len(code):].strip()           # a reader that kept the part number in the name as well
            continue
        m = SKU_LEAD.match(name)
        if not m and short[r['file']] >= 2:
            m = SHORT_SKU.match(name)
            m = None if m and m.group(1).split('-')[0] in NOT_SKU else m
        if m and not code:
            r['code'], r['name'] = m.group(1), name[m.end():].strip()      # "MP-36441 PEX-A 1/2 coil"
    charges = [r for r in rows if CHARGE.match(str(r.get('name') or '').strip()) or SUM_LINE.search(str(r.get('name') or ''))]
    if charges:
        drop.setdefault('notes', []).append(f'{len(charges)} charge or total line{"s" if len(charges) != 1 else ""} left out '
                                            '(freight, surcharges, fees, subtotals): they are not items.')
        rows = [r for r in rows if r not in charges]
    _units_from_twins(rows)
    # duplicates across and within files: the newest-dated price stays
    merged: dict[str, dict] = {}
    for r in rows:
        key = _key(r)
        r['key'] = hashlib.sha1((key + '|' + str(r['file']) + '|' + str(r.get('sheet')) + '|' + str(r.get('row'))).encode()).hexdigest()[:12]
        old = merged.get(key)
        if old is None:
            merged[key] = r
            r['dupes'] = []
            continue
        newer = _age_rank(r) > _age_rank(old)
        keep, other = (r, old) if newer else (old, r)
        keep['category'] = _merged_category(r, old)
        keep['dupes'] = old.get('dupes', []) + [{'file': other['file'], 'unit_cost': other.get('unit_cost'), 'unit': other.get('unit'),
                                                 'name': other.get('name'),
                                                 'label': (other.get('source') or {}).get('label', ''),
                                                 'as_of': (other.get('source') or {}).get('as_of', '')}]
        if other['file'] == keep['file'] and other.get('unit_cost') == keep.get('unit_cost'):
            keep['dupes'] = keep['dupes'][:-1]    # the same line repeated in one file (a Markups List per page)
        elif other['file'] == keep['file'] and other.get('unit_cost') and keep.get('unit_cost'):
            ratio = float(keep['unit_cost']) / float(other['unit_cost'])
            if ratio > 1.5 or ratio < 1 / 1.5:
                # one file prices the same item two ways (3.85 and 38.50): which is meant is asked, never guessed
                keep.setdefault('several', [keep['unit_cost']]).append(other['unit_cost'])
                keep['look_types'] = list(keep.get('look_types') or []) + (['several_prices'] if 'several_prices' not in (keep.get('look_types') or []) else [])
                keep['price_text'] = ', '.join(units.money(p) for p in keep['several'][:6])
        merged[key] = keep
    # the same product written two ways in two files ("1/2" EMT conduit 10' stick" on an invoice, "EMT CONDUIT 1/2" 10'
    # STICKS" on a price sheet): one item, the newest-dated price, the other kept as history
    kept = sorted(merged.values(), key=_age_rank, reverse=True)
    names = {}
    final = {}
    for r in kept:
        nm = match.Name(r.get('name'))
        twin = None
        for k, other in final.items():
            if other['file'] == r['file'] or _cat_group(other) != _cat_group(r):
                continue
            same_unit = other.get('unit') == r.get('unit')
            if same_unit and match.score(nm, names[k])[0] >= 0.95 or \
                    (same_unit or not other.get('unit') or not r.get('unit') or 'ea' in (other.get('unit'), r.get('unit'))) and _cut_short(r, other):
                twin = k
                break
        if twin is None:
            final[_key(r) + '|' + str(r['file'])] = r
            names[_key(r) + '|' + str(r['file'])] = nm
        else:
            keep = final[twin]
            keep['category'] = _merged_category(keep, r)
            keep['dupes'] = keep.get('dupes', []) + [{'file': r['file'], 'unit_cost': r.get('unit_cost'), 'name': r.get('name'), 'unit': r.get('unit'),
                                                       'label': (r.get('source') or {}).get('label', ''),
                                                       'as_of': (r.get('source') or {}).get('as_of', '')}]
    merged = final
    medians = _medians(merged.values())
    off_line = _out_of_line(list(merged.values()))
    import price_sanity
    peers = {}
    for r in merged.values():
        if isinstance(r.get('unit_cost'), (int, float)) and r['unit_cost'] > 0:
            peers.setdefault((r['file'], price_sanity.unit_key(r.get('unit'))), []).append(r)
    out = []
    for r in merged.values():
        looks = []
        if r['key'] in off_line:
            looks.append(_look('out_of_line', r, fixes=['keep', 'skip']))
        others = [float(x['unit_cost']) for x in r.get('dupes') or [] if x.get('unit_cost') and x.get('file') != r['file']]
        if others and r.get('unit_cost'):
            # the newest price is far from what the company's other files say for the same item: held, never filed
            mid = sorted(others)[len(others) // 2]
            ratio = float(r['unit_cost']) / mid if mid else 1
            if ratio > 2.5 or ratio < 0.4:
                looks.append(_look('far_from_other_files', r, fixes=['keep', 'skip']))
        if r.get('unit') and not units.known_unit(r['unit']) and r.get('unit_cost') is not None:
            looks.append(_look('odd_unit', r, fixes=['keep', 'skip']))
        if r.get('file_price') is not None and r.get('unit_cost') is None and 'placeholder' in (r.get('look_types') or []):
            saved = by_id.get(r.get('id') or '') or _saved_as(r, book['items'].values())
            if saved and saved.get('unit_cost') == r['file_price'] and \
                    costbook_review.CONFIRMED_TAG in confirmed_tags.get(saved['id'], []):
                # the person already said this $1.00 is right: the same price again is not asked a second time
                r['unit_cost'] = r['file_price']
                r['look_types'] = [t for t in r['look_types'] if t != 'placeholder']
        for t in r.pop('look_types', []) or []:
            if t == 'total_like' and (str(r.get('unit') or '') in BULK_UNITS or not r.get('sheet_has_qty')
                                      or not _outlier(r, medians)):
                continue    # an expensive item in a list with no quantities is just expensive
            if t == 'sell_price':
                pct = r.get('sell_pct') or 0
                looks.append(_look('sell_price', r, pct=pct, fixes=['cost', 'keep']))
                continue
            if t == 'per_hundred':
                looks.append(_look('per_hundred', r, fixes=['divide', 'keep', 'skip']))
                continue
            if t == 'total_or_unit':
                looks.append(_look('total_or_unit', r, fixes=['keep', 'divide_qty', 'skip']))
                continue
            if t == 'scan' and (r.get('math') == 'ok' or any(o and abs(float(r.get('unit_cost') or 0) - o) <= 0.05 * o
                                                             for o in others)):
                continue    # a scanned line whose own arithmetic checks out, or that another file confirms: settled
            if t == 'missing_unit':
                found = _unit_in_name(r.get('name')) or _unit_of_twin(r)
                if found:
                    r['unit'] = found
                    continue    # the unit is written in the name ("500FT RL", "4 gal pail") or another file gives it
            src = r.get('source') or {}
            if t == 'lump_sum' and (src.get('kind') in ('bid', 'proposal') or re.search(
                    r'\bbid\b|recap|proposal|estimate|takeoff|budget|\bsov\b|schedule of values', f"{src.get('doc') or ''} {src.get('label') or ''}", re.I)):
                r['auto_skip'] = 'A lump sum from an old bid prices that job, not a unit of work.'
                continue
            if t == 'placeholder' and r.get('file_price') is not None and r.get('unit_cost') is None:
                # "$1.00" may be a stand-in or a real price: the person can say which (W13), as "It really is free" does
                looks.append(_look(t, r, fixes=['keep', 'price', 'skip'], text=(
                    f'The file says {units.money(r["file_price"])}, a number often written for "no price yet". It comes '
                    'in without a price unless you say the price is right.')))
                continue
            if t in _LOOK and not any(l['why'] == t for l in looks):
                looks.append(_look(t, r, fixes=['keep', 'skip']))
        if r.get('unit_cost') is None:
            looks.append({'why': 'no_price', 'title': 'Needs a price', 'text': 'The file has no usable price for this row '
                          '(blank, TBD or "call"). It comes in as needs a price.', 'fixes': _fixes('no_price', ['keep', 'skip'])})
        # the Library: an exact id from the staging reader, else the closest item of the same cost type and unit
        existing = by_id.get(r.get('id') or '')
        r['match'] = None
        same = _saved_as(r, book['items'].values()) if existing is None else None
        if same is not None and _unit_changed(same.get('unit'), r):
            # the item Accept saves this row onto, in a unit this row's price cannot be converted to: a change the person
            # sees and says yes to, never "New" and then written over the saved unit (2026-12-16: grout per LB became
            # 1.10 per SF unseen)
            existing = same
            r['match'] = {'item_id': same['id'], 'name': same['name'], 'score': 1.0, 'how': 'same name, another unit'}
            was, now = str(same.get('unit') or '').upper(), str(r.get('unit') or '').upper()
            looks.append(_look('unit_change', r, fixes=['keep', 'skip'], text=(
                f'Your Library prices this item per {was} ({units.money(same.get("unit_cost")) if same.get("unit_cost") is not None else "no price"}); '
                f'this file prices it per {now}. A price per {now} is not a price per {was}: change the unit only if the item '
                f'is now sold per {now}.')))
        elif existing is None:
            candidates = [c for c in library if (c.get('category') or 'material') == (r.get('category') or 'material')]
            target = match.Name(r.get('name'))
            for s, why, cand in match.best(target, candidates, limit=3, floor=0.72):
                f_unit = units.factor(cand.get('unit'), r.get('unit'), cand.get('name')) if r.get('unit') else 1.0
                if f_unit is None:
                    continue
                if s >= 0.93 and f_unit == 1.0:
                    existing = cand
                    r['match'] = {'item_id': cand['id'], 'name': cand['name'], 'score': s, 'how': why}
                    break
                looks.append({'why': 'match', 'title': 'Already in your Library?', 'text': f'Close to "{cand["name"]}" '
                              f'({why}). Same item, or a new one?', 'item_id': cand['id'], 'item_name': cand['name'],
                              'score': s, 'fixes': _fixes('match', ['use', 'new'])})
                r['match'] = {'item_id': cand['id'], 'name': cand['name'], 'score': s, 'how': why, 'pending': True}
                break
        else:
            r['match'] = {'item_id': existing['id'], 'name': existing['name'], 'score': 1.0, 'how': 'same name'}
        if existing is not None:
            existing = {k: v for k, v in existing.items() if k != '_name'}
            r['before'] = {'unit_cost': existing.get('unit_cost'), 'unit': existing.get('unit'), 'source': existing.get('source'),
                           'price_updated_at': existing.get('price_updated_at')}
            r['state'] = 'same' if existing.get('unit_cost') == r.get('unit_cost') and not _unit_changed(existing.get('unit'), r) \
                else 'update'
            if r['state'] == 'update' and (existing.get('source') or {}).get('as_of', '') > (r.get('source') or {}).get('as_of', ''):
                r['state'] = 'same'
                r['older'] = True     # the Library's price is newer than this file's: it stays
        else:
            r['before'] = None
            r['state'] = 'new'
        odd = _implausible(r, existing, peers, looks)
        if odd:
            looks.append(odd)
        r['look'] = looks
        if r.get('auto_skip') and not looks:
            r['state'] = 'skip'          # settled without asking; shown with its reason, and can be brought in
        r.pop('id', None)
        out.append(r)
    trade_rank = Counter(r['trade'] or '' for r in out)
    out.sort(key=lambda r: (-trade_rank[r['trade'] or ''], r['trade'] or 'zz', r['file'], r.get('sheet') or '', r.get('row') or 0))
    drop['rows'] = out
    drop['labor'] = _merge_labor(drop)
    drop['learned'] = _merge_learned(drop)
    drop['paid'] = [p for f in drop['files'] for p in f.get('paid', [])]
    drop['totals'] = totals(drop)
    return drop


def _own_company(names: list[str], company: str) -> str:
    """Which of a bid tabulation's companies is this one (by the name in Settings), or ''."""
    words = lambda t: set(re.findall(r'[a-z]{3,}', str(t or '').lower())) - {'inc', 'llc', 'corp', 'corporation', 'company',
                                                                         'the', 'and', 'ltd', 'group'}
    own = words(company)
    best = max(((len(own & words(n)) / max(1, len(words(n))), n) for n in names), default=(0, ''))
    return best[1] if own and best[0] >= 0.5 else ''


def rate_companies(drop) -> list[dict]:
    """Files that list several companies' hourly rates side by side (a bid tabulation): one question each, "Which
    column is your company?", answered by the company name in Settings when it is one of them."""
    import settings as _settings
    company = (_settings.get_settings() or {}).get('company_name') or ''
    out = []
    for f in drop['files']:
        names = list(dict.fromkeys(r['company'] for r in f.get('labor') or [] if r.get('company')))
        if len(names) < 2:
            continue
        answered = drop.get('rate_company') or {}
        chosen = answered[str(f['index'])] if str(f['index']) in answered else _own_company(names, company)
        out.append({'file': f['index'], 'file_name': f.get('name') or '', 'companies': names, 'chosen': chosen,
                    'answered': str(f['index']) in answered or bool(chosen),       # "none of these" is an answer too
                    'question': f"{f.get('name') or 'This file'} lists hourly rates for {len(names)} companies. "
                                'Which one is yours?'})
    return out


def _merge_labor(drop):
    seen, out = {}, []
    asked = {q['file']: q for q in rate_companies(drop)}
    drop['rate_questions'] = [q for q in asked.values() if not q['answered']]
    for f in drop['files']:
        q = asked.get(f['index'])
        for row in f.get('labor') or []:
            name = str(row.get('name') or '').strip()
            if not name or row.get('base_wage') in (None, ''):
                continue
            if q and row.get('company') and row['company'] != q['chosen']:
                continue                       # another company's rate (or not answered yet): not this company's labor
            key = name.lower()
            entry = {'key': hashlib.sha1(key.encode()).hexdigest()[:12], 'name': name, 'base_wage': row.get('base_wage'),
                     'burden_pct': row.get('burden_pct') or 0, 'fringe': row.get('fringe') or 0, 'file': f['index'],
                     'evidence': row.get('evidence', ''), 'loaded': bool(row.get('loaded')), 'state': 'new'}
            seen[key] = entry
    book = costbook.load()
    names = {str(r.get('name') or '').lower(): r for r in book['labor_classes'].values()}
    for entry in seen.values():
        old = names.get(entry['name'].lower())
        if old:
            entry['state'] = 'same' if old.get('base_wage') == entry['base_wage'] else 'update'
            entry['before'] = {'base_wage': old.get('base_wage')}
        out.append(entry)
    return out


MARKUP_SETTINGS = {'overhead': 'default_overhead_pct', 'profit': 'default_profit_pct', 'bond': 'default_bond_pct',
                   'contingency': 'default_contingency_pct', 'tax': 'default_tax_rate_pct', 'overhead_profit': 'default_overhead_pct'}


def _merge_learned(drop):
    import settings
    marks, words = {}, {'inclusions': [], 'exclusions': [], 'qualifications': [], 'terms': []}
    outline, valid_days, sources = [], None, []
    for f in sorted(drop['files'], key=lambda f: f.get('doc_date') or '', reverse=True):
        learned = f.get('learned') or {}
        if not learned:
            continue
        sources.append(f['index'])
        for m in learned.get('markups') or []:
            if m['key'] not in marks and m['key'] in MARKUP_SETTINGS:
                marks[m['key']] = {**m, 'file': f['index']}
        for key in words:
            for text in learned.get(key) or []:
                if text.lower() not in {w['text'].lower() for w in words[key]}:
                    words[key].append({'text': text, 'file': f['index']})
        if not outline and learned.get('outline'):
            outline = [{'text': t, 'file': f['index']} for t in learned['outline']]
        valid_days = valid_days or learned.get('valid_days')
    if 'overhead_profit' in marks and ('overhead' in marks or 'profit' in marks):
        marks.pop('overhead_profit')
    current = {key: settings.saved_value(MARKUP_SETTINGS[key]) for key in marks}
    unset = all(v in (None, 0, 0.0) for v in current.values())
    have_words = bool(settings.saved_value('standard_exclusions') or settings.saved_value('standard_inclusions'))
    previous_use = (drop.get('learned') or {}).get('use')
    return {'markups': [{**m, 'current': current.get(k), 'setting': MARKUP_SETTINGS[k]} for k, m in marks.items()],
            **words, 'outline': outline, 'valid_days': valid_days, 'files': sources,
            'use': previous_use or {'markups': bool(marks) and unset, 'labor': True, 'wording': not have_words,
                                    'outline': bool(outline)}}


def _medians(rows) -> dict:
    by = {}
    for r in rows:
        if r.get('unit_cost'):
            by.setdefault((r['file'], r.get('unit') or ''), []).append(r['unit_cost'])
    return {k: sorted(v)[len(v) // 2] for k, v in by.items() if len(v) >= 4}


def _family(name) -> str:
    return ' '.join(w for w in re.sub(r'[\d/.,"\'#-]+', ' ', match.normalize(name)).split() if len(w) > 1)


def _out_of_line(rows) -> set:
    """Keys of rows priced far off their siblings in the same file and unit ("Concrete 5000 psi" at $1,800 next to
    3000 psi at $150 and 4000 psi at $165), when the siblings agree among themselves."""
    fams = {}
    for r in rows:
        if r.get('unit_cost'):
            # material and labor prices of one family are not siblings (L5 finish labor at 1.35 is not off its 0.21 material)
            fams.setdefault((r['file'], r.get('unit') or '', r.get('category') or '', _family(r.get('name'))), []).append(r)
    out = set()
    for (_, _, _, fam), group in fams.items():
        if not fam or len(group) < 3:
            continue
        for r in group:
            others = [o['unit_cost'] for o in group if o is not r]
            lo, hi = min(others), max(others)
            if hi <= 1.5 * lo and (r['unit_cost'] > 4 * hi or r['unit_cost'] < lo / 4):
                out.add(r['key'])
    return out


PRICE_LOOKS = ('out_of_line', 'far_from_other_files', 'total_like', 'per_hundred', 'several_prices', 'math', 'zero_price')


def _implausible(r, existing, peers, looks, *, library_only=False) -> dict | None:
    """The estimate's question about a price that cannot be right (price_sanity), as a look: more than 10x (or under a
    tenth of) the Library's price for the same item, more per unit than anything bought by that unit costs, a price per
    sf, lf or cf no one bids, or far above the file's other prices in the same unit.

    Each is asked on its own. A row matched to a Library item ("Same", or an update) still has its price weighed against
    the bounds: an item that went in at $1,234.50/LF once is not right because the Library now holds it (QA re-check
    2026-12-15: a re-drop showed the trim and the treads as "Same" without a word). The file-only comparisons are not
    asked twice when another look already asks about the price within the file; the Library's price is its own
    reference and always asks."""
    import costbook_review
    import price_sanity
    if not isinstance(r.get('unit_cost'), (int, float)) or any(l.get('why') == 'implausible_price' for l in looks):
        return None
    lib_price = None
    if existing is not None and units.factor(existing.get('unit'), r.get('unit'), r.get('name')) == 1.0 \
            and existing.get('unit_cost') not in costbook_review.PLACEHOLDER_NUMBERS:
        lib_price = existing.get('unit_cost')
    q = price_sanity.check(r['unit_cost'], r.get('unit') or '', library=lib_price) if lib_price else None
    if not q and not library_only and not any(l.get('why') in PRICE_LOOKS for l in looks):
        same = [o['unit_cost'] for o in peers.get((r['file'], price_sanity.unit_key(r.get('unit'))), []) if o is not r]
        q = price_sanity.check(r['unit_cost'], r.get('unit') or '', peers=same)
    if not q:
        # what no file or Library price makes right: keys typed in a row, one of a common item past what it ever costs
        # (live test 2026-12-15: $1,234.50 an each and a $4,850 lockset went in without a word)
        q = price_sanity.check_alone(r['unit_cost'], r.get('unit') or '', r.get('name') or '')
    if not q:
        return None
    unit = str(r.get('unit') or 'ea').upper()
    per = f'{units.money(r["unit_cost"])}/{unit}'
    if q['kind'] == 'keyed':
        text = f'{per} reads like keys typed in a row, not a price. Check this price.'
    elif q['kind'] == 'item':
        text = (f'{per} is more than {q["what"]} costs (about {units.money(q["limit"])} at most): an extra zero, a set, or '
                'a total? Check this price.')
    elif q['kind'] == 'ratio':
        times = f'{q["ratio"]:,.0f} times' if q['ratio'] >= 1 else f'1/{1 / q["ratio"]:,.0f} of'
        text = (f'{per} is {times} the {units.money(q["ref"])}/{unit} your Library has for it. A slip of the keyboard, '
                'or a different pack size? Check this price.')
    elif q['kind'] in ('rate', 'ceiling'):
        text = (f'{per} is more than {units.money(q["limit"])} per {unit}, more than anything bought by the {unit} costs. '
                'A slip of the keyboard, or a total in the price column? Check this price.')
    else:
        text = (f'{per} is {q["ratio"]:,.0f} times the other {unit} prices in this file (about '
                f'{units.money(q["median"])}). A slip of the keyboard, or a total in the price column? Check this price.')
    return {**_look('implausible_price', r, fixes=['keep', 'skip']), 'text': text}


def _outlier(r, medians) -> bool:
    """A price far above the rest of its file in the same unit (25x the median): a line total in a price column. A
    rooftop unit among fittings is a real price, so the bar is high; the document's own math check catches the rest."""
    median = medians.get((r['file'], r.get('unit') or ''))
    return bool(median and r.get('unit_cost') and r['unit_cost'] > 25 * median)


def totals(drop: dict) -> dict:
    rows = [r for r in drop.get('rows') or [] if r.get('state') != 'skip']
    by_trade = Counter(r.get('trade') or '' for r in rows)
    need = [r for r in rows if r.get('look') and not r.get('looked')]
    return {'items': len(rows), 'trades': len([t for t in by_trade if t]),
            'by_trade': [{'trade': t, 'label': sort.trade_label(t), 'items': n} for t, n in by_trade.most_common()],
            'need_look': len(need), 'new': sum(r['state'] == 'new' for r in rows), 'update': sum(r['state'] == 'update' for r in rows),
            'same': sum(r['state'] == 'same' for r in rows), 'labor': len(drop.get('labor') or []),
            'paid': len(drop.get('paid') or []), 'files': len(drop.get('files') or []),
            'priced': sum(r.get('unit_cost') is not None for r in rows),
            'skipped': sum(r.get('state') == 'skip' for r in drop.get('rows') or [])}


def _read_job(drop_id: str) -> None:
    started_all = time.monotonic()
    try:
        drop = load(drop_id)
        import library_intake
        for f in drop['files']:
            if f.get('kind') == 'duplicate':
                continue
            f['status'] = 'reading'
            with _LOCK:
                save({**drop, 'files': [{k: v for k, v in x.items() if k != '_read'} for x in drop['files']]})
            started = time.monotonic()
            try:
                folder = library_intake._folder(f['intake_id'])
                data = (folder / 'source').read_bytes()
                read = read_file(data, f['name'])
                f.update(kind=read['kind'], kind_label=sort.KIND_LABELS.get(read['kind'], ''), because=read['because'][:6],
                         note=' '.join(read['notes'])[:600], counts=read['counts'], status='read',
                         vendor=read['head'].get('vendor', ''), doc_date=read['head'].get('date', ''),
                         ref=read['head'].get('ref', ''), sheets=read.get('sheets') or [])
                f['ai'] = {'needed': bool(read['text'].strip()) and not read['rows'] and read['kind'] not in ('takeoff',),
                           'done': False}
                if f['ai']['needed']:
                    (_folder(drop_id) / f'text-{f["index"]}.txt').write_text(read['text'][:20000])
                f['_read'] = read
            except lib.LibraryError as exc:
                f.update(status='failed', error=exc.message)
            except Exception:   # noqa: BLE001 - one broken file never stops the others
                log.warning('drop read failed for %s', f.get('name'), exc_info=True)
                f.update(status='failed', error='This file could not be read. Open it, save it again, and drop it again.')
            f['seconds'] = round(time.monotonic() - started, 2)
        finish(drop)
        drop['status'] = 'ready'
        drop['seconds'] = round(time.monotonic() - started_all, 2)
    except Exception:   # noqa: BLE001
        log.warning('drop %s failed', drop_id, exc_info=True)
        drop = load(drop_id)
        drop.update(status='failed', error='Reading these files stopped. Drop them again.')
    with _LOCK:
        save(drop)
    _THREADS.pop(drop_id, None)


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    try:
        with open(path, 'rb') as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b''):
                h.update(chunk)
    except OSError:
        return ''
    return h.hexdigest()


def start(intake_ids: list[str], user: dict) -> dict:
    import library_intake
    if not intake_ids or len(intake_ids) > MAX_FILES:
        raise HTTPException(422, f'Drop between 1 and {MAX_FILES} files at a time')
    who = _person(user)
    files, seen = [], {}
    for n, intake_id in enumerate(dict.fromkeys(intake_ids)):
        meta = library_intake._meta(intake_id)
        if not meta or meta.get('owner') != who:
            raise HTTPException(404, 'File not found')
        if meta.get('status') == 'uploading':
            raise HTTPException(409, f'{meta.get("filename")} is still uploading')
        name = meta.get('sent_as') or meta.get('filename') or 'file'
        digest = meta.get('sha256') or _sha(library_intake._folder(intake_id) / 'source')
        entry = {'index': n, 'intake_id': intake_id, 'name': name, 'size': meta.get('size') or 0, 'kind': '',
                 'kind_label': '', 'status': 'waiting', 'note': '', 'counts': {}, 'because': [], 'sha256': digest}
        if digest in seen:
            entry.update(status='read', kind='duplicate', kind_label='Same file again',
                         note=f'The same file as {seen[digest]}: read once.')
        else:
            seen[digest] = name
        files.append(entry)
    drop = {'id': uuid.uuid4().hex, 'status': 'reading', 'created_at': lib._now(), 'by': who, 'files': files, 'rows': [],
            'labor': [], 'learned': {}, 'paid': [], 'totals': {}, 'ai': {'calls': 0, 'usd': 0.0}}
    _folder(drop['id']).mkdir(parents=True, exist_ok=True)
    # the reader is registered before the drop is saved as "reading", so a drop that reads "reading" with no reader is
    # one whose reader is gone (stranded), never one about to start
    thread = threading.Thread(target=_read_job, args=(drop['id'],), daemon=True, name=f'drop-{drop["id"][:8]}')
    _THREADS[drop['id']] = thread
    save(drop)
    thread.start()
    return drop


STRANDED = 'Reading these files stopped before it finished (the app was closed or restarted). Drop them again.'


def _unstrand(drop: dict) -> dict:
    """A drop saved as "reading" whose reader is no longer running (the app was closed or restarted mid-read) is
    stranded: it would read "Reading your files…" for ever. It is stopped, saying so, so it can be dropped again or
    cancelled and never holds the Library (tester 2026-12-15). Under the lock; saves when it changes the drop."""
    if drop.get('status') == 'reading' and drop.get('id') not in _THREADS:
        drop.update(status='failed', error=STRANDED, failed_at=lib._now())
        save(drop)
    return drop


def public(drop: dict) -> dict:
    out = {k: v for k, v in drop.items() if not k.startswith('_')}
    out['files'] = [{k: v for k, v in f.items() if k not in ('_read', 'learned', 'labor', 'paid', 'intake_id')} for f in drop['files']]
    import library_ai
    out['ai'] = {**drop.get('ai', {}), **library_ai.status(drop)}
    return out


# ── fixes ─────────────────────────────────────────────────────────────────────────────────────────────────────────
class Change(BaseModel):
    model_config = ConfigDict(extra='forbid')
    key: str = Field(max_length=40)
    action: str = Field(default='', max_length=12)
    item_id: str = Field(default='', max_length=64)
    unit_cost: float | None = None
    unit: str = Field(default='', max_length=12)
    name: str = Field(default='', max_length=200)
    trade: str = Field(default='', max_length=40)
    clear_price: bool = False


class Changes(BaseModel):
    model_config = ConfigDict(extra='forbid')
    changes: list[Change] = Field(max_length=2000)


def apply_changes(drop: dict, changes: list[Change]) -> dict:
    rows = {r['key']: r for r in drop['rows']}
    labor = {r['key']: r for r in drop.get('labor') or []}
    for ch in changes:
        if ch.key in labor:
            entry = labor[ch.key]
            if ch.action == 'skip':
                entry['state'] = 'skip'
            elif ch.action == 'keep':
                entry['state'] = 'new' if not entry.get('before') else 'update'
            if ch.unit_cost is not None and ch.unit_cost >= 0:
                entry['base_wage'] = round(ch.unit_cost, 4)
            continue
        r = rows.get(ch.key)
        if r is None:
            raise HTTPException(404, 'That row is not in this drop')
        if ch.action == 'skip':
            r['state'] = 'skip'
        elif ch.action == 'divide_qty':
            if r.get('unit_cost') is not None and r.get('qty') and not r.get('divided'):
                r['unit_cost'] = round(r['unit_cost'] / float(r['qty']), 6)
                r['divided'] = True
            if r['state'] == 'skip':
                r['state'] = 'new' if not r.get('before') else 'update'
            r['looked'] = True
        elif ch.action == 'divide':
            # "2.85 per C" really is per hundred: the price for one, in the unit of one
            base, divisor = units.read_unit(r.get('unit') or '')
            if divisor > 1 and r.get('unit_cost') is not None and not r.get('divided'):
                r['unit_cost'] = round(r['unit_cost'] / divisor, 6)
                r['unit'] = base if base not in ('', 'ea') or not units.LINEAR_GOODS.search(r.get('name') or '') else 'lf'
                r['divided'] = True
            if r['state'] == 'skip':
                r['state'] = 'new' if not r.get('before') else 'update'
            r['looked'] = True
        elif ch.action == 'price':
            # "The price is right": the amount the file wrote ($1.00), marked confirmed when it is saved
            if r.get('file_price') is None:
                raise HTTPException(422, 'This row has no price from the file to keep')
            r['unit_cost'] = r['file_price']
            r['price_confirmed'] = True
            if r.get('before') is not None:
                r['state'] = 'same' if r['before'].get('unit_cost') == r['unit_cost'] else 'update'
            elif r['state'] == 'skip':
                r['state'] = 'new'
            r['looked'] = True
        elif ch.action in ('keep', 'cost', 'use', 'new'):
            asks = False
            if r['state'] == 'skip':
                r['state'] = 'new' if not r.get('before') else 'update'
            if ch.action == 'cost' and r.get('sell_pct') and r.get('unit_cost') is not None and not r.get('cost_taken'):
                r['stated_cost'] = r['unit_cost']
                r['unit_cost'] = round(r['unit_cost'] / (1 + r['sell_pct'] / 100), 4)
                r['cost_taken'] = True
            if ch.action == 'keep' and r.get('cost_taken'):
                r['unit_cost'] = r.pop('stated_cost', r['unit_cost'])
                r['cost_taken'] = False
            if ch.action == 'use':
                book = costbook.load()
                item = book['items'].get(ch.item_id or (r.get('match') or {}).get('item_id', ''))
                if item is None:
                    raise HTTPException(404, 'That Library item is gone')
                r['match'] = {'item_id': item['id'], 'name': item['name'], 'score': (r.get('match') or {}).get('score', 1),
                              'how': 'you chose it'}
                r['before'] = {'unit_cost': item.get('unit_cost'), 'unit': item.get('unit'), 'source': item.get('source')}
                r['state'] = 'same' if item.get('unit_cost') == r.get('unit_cost') else 'update'
                # the chosen item's price is a reference the drop did not have: 10x off it asks, as a match found by
                # name does (the "Same item" answer settles the match, not the price)
                rest = [l for l in r.get('look') or [] if l.get('why') != 'match']
                odd = _implausible(r, item, {}, rest, library_only=True)
                # ... and a price question already open stays open: the answer was about the match
                asks = bool(odd) or any(l.get('why') == 'implausible_price' for l in rest)
                if asks:
                    r['look'] = rest + ([odd] if odd else [])
            if ch.action == 'new':
                r['match'] = None
                r['before'] = None
                r['state'] = 'new'
            r['looked'] = not asks
        if ch.unit_cost is not None:
            if ch.unit_cost < 0:
                raise HTTPException(422, 'A price cannot be negative')
            r['unit_cost'] = round(ch.unit_cost, 6)
            r['looked'] = True
            if r.get('before') is not None:
                r['state'] = 'same' if r['before'].get('unit_cost') == r['unit_cost'] else 'update'
        if ch.clear_price:
            r['unit_cost'] = None
        if ch.unit:
            u, _ = units.read_unit(ch.unit, supplier=False)
            r['unit'] = u or r.get('unit')
            r['looked'] = True
        if ch.name.strip():
            r['name'] = ' '.join(ch.name.split())
        if ch.trade:
            r['trade'], r['trade_by'] = ch.trade, 'person'      # the person's trade is never sorted again
    drop['totals'] = totals(drop)
    return drop


# ── accept, undo ──────────────────────────────────────────────────────────────────────────────────────────────────
def _item_row(r: dict) -> dict:
    row = {'name': r['name'], 'unit': r.get('unit') or 'ea', 'unit_cost': r.get('unit_cost'),
           'category': r.get('category') or 'material', 'trade': r.get('trade') or '', 'source': r.get('source')}
    for k in ('code', 'cost_code', 'vendor', 'suggested_waste', 'hours_per_unit', 'coverage', 'notes'):
        if r.get(k) not in (None, ''):
            row[k] = r[k]
    if r.get('valid_until') and isinstance(row.get('source'), dict):
        row['source'] = {**row['source'], 'valid_until': r['valid_until']}     # this row's own last day (retest 7)
    # the names other files gave the same item ("... CTN 16"): kept as aliases, so a pack size one of them states is known
    others = [d.get('name') for d in r.get('dupes') or [] if isinstance(d, dict) and d.get('name')]
    if others:
        row['aliases'] = [n for n in dict.fromkeys(others) if n.lower() != r['name'].lower()][:20]
    if r.get('match') and not r['match'].get('pending'):
        row['id'] = r['match']['item_id']
        book = costbook.load()
        item = book['items'].get(row['id']) or {}
        row['name'] = item.get('name') or row['name']            # the Library keeps its own name
        aliases = list(item.get('aliases') or [])
        for n in [r['name']] + list(row.get('aliases') or []):
            if n != row['name'] and n.lower() not in {a.lower() for a in aliases} and len(aliases) < 20:
                aliases.append(n)                                # so the next file matches exactly
        row['aliases'] = aliases
        if _unit_changed(item.get('unit'), row):
            pass                                                 # a unit change the person said yes to: the file's unit
        elif item.get('unit') and units.read_unit(item['unit'], supplier=False)[0] != units.read_unit(row['unit'], supplier=False)[0]:
            converted = units.convert_price(row['unit_cost'], row['unit'], item['unit'], item.get('name')) if row['unit_cost'] is not None else None
            if converted is not None:
                row['unit_cost'] = round(converted, 6)
            row['unit'] = item['unit']
    if r.get('older'):
        row.pop('unit_cost', None)
        row.pop('source', None)
    return row


def _row_counts(preview_id: str, staged: list[dict], rows: list[dict], same=frozenset()) -> tuple[int, int]:
    """(added, updated) as the review's rows count them: the labor twin with_labor_twins adds beside a material row is
    that row's labor, not another row (tester 2026-12-15: Accept read "Added 52 new items" for 26 rows, each row's
    material and its install-hours labor counted apart). A row the review showed as Same (`same`: its items' ids) is
    not an update, though the item now names this file as where its price was last seen (tester 2026-12-16: "updated 3
    items" when one item changed)."""
    own = {id(r) for r in rows}
    twins = {n for n, item in enumerate(staged, 1) if id(item) not in own or id(item) in same}
    record = lib._read_json(lib.root() / 'costbook_imports' / preview_id / 'preview.json', {})
    states = [d.get('state') for d in record.get('diff') or [] if d.get('row') not in twins]
    return states.count('added'), states.count('changed')


def _mark_confirmed(preview_id: str, staged: list[dict], confirmed: set) -> None:
    """The items whose price the person said is right in the review ("The price is right" on a $1.00): they carry the
    Library's "price confirmed" mark (costbook_review.CONFIRMED_TAG), so the next drop of the same price does not ask
    again. `confirmed`: the ids of those staged rows."""
    import costbook_review
    rows = {n for n, item in enumerate(staged, 1) if id(item) in confirmed}
    if not rows:
        return
    record = lib._read_json(lib.root() / 'costbook_imports' / preview_id / 'preview.json', {})
    ids = [d['after']['id'] for d in record.get('diff') or [] if d.get('row') in rows and (d.get('after') or {}).get('id')]
    if ids:
        costbook_review.set_tags(ids, add=[costbook_review.CONFIRMED_TAG])


def with_labor_twins(items: list[dict]) -> list[dict]:
    """A price book's install hours on a material row become that material's labor item, as the Library models labor
    (costbook._split_costs: "install hours are the labor item's, never the material's"): the labor twin of the same
    name, code and unit, cost type labor, carrying the hours (2026-12-14, bug 38: a drop stored 1.5 h on DR-HM-3070's
    material item, so the inspector read "Labor hours / EA: not set", the Labor column "No labor" and the estimate line
    "Add labor"). The twin is priced the way every hour-rated labor item is, hours x its labor class's loaded rate
    (costbook.hour_rate), once a labor class or rate is chosen for it: until then it stays unpriced and says so, and the
    company's setup rate is offered (never applied by itself). A twin already in the Library keeps its own price and labor class.
    The file's own labor rows (a split price book) already carry their hours and are left as they are."""
    import readiness
    book = costbook.load()
    key = lambda i: (str(i.get('name') or '').strip().lower(), str(i.get('code') or '').strip().lower())   # noqa: E731
    own = {key(i) for i in items if i.get('category') == 'labor'}
    out = []
    for item in items:
        out.append(item)
        hours = item.get('hours_per_unit')
        if (item.get('category') or 'material') == 'labor' or hours in (None, ''):
            continue
        item['hours_per_unit'] = ''          # '' clears hours an earlier import left on the material item
        if key(item) in own:
            continue
        twin = {'name': item['name'], 'unit': item.get('unit') or 'ea', 'category': 'labor', 'hours_per_unit': hours}
        for k in ('code', 'cost_code', 'trade'):
            if item.get(k) not in (None, ''):
                twin[k] = item[k]
        name, code = key(item)
        saved = [x for x in book['items'].values() if x.get('category') == 'labor'
                 and str(x.get('name') or '').strip().lower() == name and str(x.get('code') or '').strip().lower() in ('', code)]
        # the setup labor rate is offered, never applied by itself (founder rule 2026-11-30, readiness.setup_labor_rate):
        # the twin waits for a rate, and the estimate's "Labor not priced" chip offers the company's setup rate in one click
        out.append(twin)
    return out


def batch_name(drop: dict) -> str:
    """The batch's name in Library → Imports: the file it came from ("Library drop: door_price_book.csv"), else the
    first file and how many more, never only a count (every drop read "Library drop: 1 file")."""
    files = [f for f in drop.get('files') or [] if f.get('kind') != 'duplicate'] or list(drop.get('files') or [])
    names = [Path(str(f.get('name') or '')).name for f in files if f.get('name')]
    if not names:
        return 'Library drop'
    if len(names) == 1:
        return f'Library drop: {names[0]}'[:120]
    more = f' + {len(names) - 1} more file{"s" if len(names) > 2 else ""}'
    return f'Library drop: {names[0][:120 - len(more) - 14]}{more}'


def _new_cost_codes(items: list[dict], name: str, who: str) -> list[str]:
    """The cost codes a price book's rows name that the Library does not have yet, added as one batch before the items
    (an item may only name a cost code the Library has). Returns the batch ids (none when every code is known)."""
    book = costbook.load()
    known = {str(v).strip().lower() for c in book['cost_codes'].values() for v in (c.get('id'), c.get('code'), c.get('name')) if v}
    new = {}
    for i in items:
        code = str(i.get('cost_code') or '').strip()
        if code and code.lower() not in known and code.lower() not in new:
            new[code.lower()] = {'name': code, 'code': code, 'trade': sort.trade_label(i['trade']) if i.get('trade') else ''}
    if not new:
        return []
    label = name + ' (cost codes)'
    staged = costbook.stage_rows('cost_codes', list(new.values()), filename=label, by=who, batch_name=label)
    costbook.commit(staged['preview_id'], name=label, by=who)
    return [staged['preview_id']]


def accept(drop: dict, user: dict) -> dict:
    import settings
    if drop['status'] == 'accepted':
        return accept_more(drop, user)
    if drop['status'] != 'ready':
        raise HTTPException(409, {'reading': 'This drop is not ready to accept', 'cancelled': 'This drop was cancelled'}.get(
            drop['status'], 'This drop was undone'))
    who = _person(user)
    name = batch_name(drop)
    batches = []
    # A row that needs a look and has not had one is held, never imported unseen: a wrong price is worse than a missing
    # one. It stays in the drop for later.
    held = [r for r in drop['rows'] if r.get('look') and not r.get('looked') and r.get('state') != 'skip']
    held_keys = {r['key'] for r in held}
    rows = [r for r in drop['rows'] if r['key'] not in held_keys and (r.get('state') in ('new', 'update')
            or (r.get('state') == 'same' and r.get('match')))]
    out = {'batches': [], 'added': 0, 'updated': 0, 'labor': 0, 'settings': [], 'paid': 0, 'held': len(held)}
    labor = [l for l in drop.get('labor') or [] if l.get('state') != 'skip']
    use = (drop.get('learned') or {}).get('use') or {}
    if labor and use.get('labor', True):
        rows_l = [{'name': l['name'], 'base_wage': l['base_wage'], 'burden_pct': l.get('burden_pct') or 0,
                   'fringe': l.get('fringe') or 0} for l in labor]
        staged = costbook.stage_rows('labor_classes', rows_l, filename=name + ' (labor)', by=who, batch_name=name + ' (labor)')
        costbook.commit(staged['preview_id'], name=name + ' (labor)', by=who)
        batches.append(staged['preview_id'])
        out['labor'] = len(rows_l)
    pairs = [(_item_row(r), r) for r in rows if r.get('state') != 'same' or not r.get('older')]
    rowed = [i for i, _ in pairs if i.get('name')]
    same = {id(i) for i, r in pairs if r.get('state') == 'same'}
    items = with_labor_twins(rowed)
    batches += _new_cost_codes(items, name, who)
    if items:
        staged = costbook.stage_rows('items', items, filename=name, by=who, batch_name=name)
        costbook.commit(staged['preview_id'], name=name, by=who)
        batches.append(staged['preview_id'])
        out['added'], out['updated'] = _row_counts(staged['preview_id'], items, rowed, same)
        _mark_confirmed(staged['preview_id'], items, {id(i) for i, r in pairs if r.get('price_confirmed')})
    # rows the Library already held at the same price: said as such, never "Added 0 new items" (retest 9)
    out['unchanged'] = sum(1 for r in rows if r.get('state') == 'same')
    learned = drop.get('learned') or {}
    before = {}
    updates = {}
    if use.get('markups'):
        for m in learned.get('markups') or []:
            updates[m['setting']] = m['value']
    if use.get('wording'):
        for key, setting in (('inclusions', 'standard_inclusions'), ('exclusions', 'standard_exclusions')):
            mine = list(settings.saved_value(setting) or [])
            add = [w['text'] for w in learned.get(key) or [] if not w.get('off') and w['text'].lower() not in {x.lower() for x in mine}]
            if add:
                updates[setting] = mine + add
        if learned.get('terms') and not settings.saved_value('terms_text'):
            updates['terms_text'] = ' '.join(w['text'] for w in learned['terms'] if not w.get('off'))[:4000]
        if learned.get('valid_days') and settings.saved_value('proposal_valid_days') is None:
            updates['proposal_valid_days'] = float(learned['valid_days'])
    if updates:
        before = {k: settings.saved_value(k) for k in updates}
        settings.update_settings(**updates)
        out['settings'] = sorted(updates)
    if use.get('outline') and learned.get('outline'):
        lib._write_json(lib.root() / 'learned.json', {**lib._read_json(lib.root() / 'learned.json', {}),
                                                      'outline': [w['text'] for w in learned['outline']],
                                                      'outline_from': drop['id'], 'at': lib._now()})
    if drop.get('paid'):
        path = lib.root() / 'price_paid.jsonl'
        with open(path, 'a', encoding='utf-8') as fh:
            for p in drop['paid']:
                fh.write(json.dumps({**{k: p.get(k) for k in ('name', 'vendor', 'date', 'ref', 'qty', 'unit', 'unit_price', 'amount', 'file')},
                                     'drop': drop['id']}) + '\n')
        out['paid'] = len(drop['paid'])
    out['batches'] = batches
    drop['imported_keys'] = [r['key'] for r in rows]
    drop.update(status='accepted', accepted_at=lib._now(), accepted_by=who, result=out, settings_before=before)
    out['superseded'] = supersede_same_files(drop, who)
    return out


def supersede_same_files(drop: dict, who: str) -> list[str]:
    """The person's other reviews of these very files end with this Accept (tester 2026-12-15: "waiting for your review"
    came back after Resume and Accept). A review that seemed lost on a reload was dropped again, so two drops of one file
    were open; Accept settled one and the next load brought the other back as the notice, asking for the same prices a
    second time. An open review (read, not accepted) whose every file is one of this drop's (by content) is cancelled:
    nothing of it was ever saved. A drop with any other file stays open."""
    mine = {f.get('sha256') for f in drop.get('files') or [] if f.get('sha256')}
    root = lib.root() / 'drops'
    if not mine or not root.exists():
        return []
    gone = []
    for folder in root.iterdir():
        if folder.name == drop['id']:
            continue
        other = lib._read_json(folder / 'drop.json', {})
        if not other or other.get('by') != who or other.get('status') != 'ready':
            continue
        theirs = {f.get('sha256') for f in other.get('files') or []}
        if theirs and '' not in theirs and None not in theirs and theirs <= mine:
            other.update(status='cancelled', cancelled_at=lib._now(), superseded_by=drop['id'])
            save(other)
            gone.append(other['id'])
    return sorted(gone)


def accept_more(drop: dict, user: dict) -> dict:
    """A second Accept on a drop: the rows held for a look that the person has since decided come in as one more batch
    (undo rolls back every batch of the drop)."""
    who = _person(user)
    done = set(drop.get('imported_keys') or [])
    rows = [r for r in drop['rows'] if r['key'] not in done and r.get('looked') and r.get('state') in ('new', 'update')]
    held = [r for r in drop['rows'] if r.get('look') and not r.get('looked') and r.get('state') != 'skip']
    out = {'batches': [], 'added': 0, 'updated': 0, 'labor': 0, 'settings': [], 'paid': 0, 'held': len(held)}
    items = [i for i in (_item_row(r) for r in rows) if i.get('name')]
    if items:
        name = f'{batch_name(drop)}, {len(items)} reviewed row{"s" if len(items) != 1 else ""}'
        rowed = items
        items = with_labor_twins(rowed)
        codes = _new_cost_codes(items, name, who)
        staged = costbook.stage_rows('items', items, filename=name, by=who, batch_name=name)
        costbook.commit(staged['preview_id'], name=name, by=who)
        added, updated = _row_counts(staged['preview_id'], items, rowed)
        out.update(batches=codes + [staged['preview_id']], added=added, updated=updated)
        drop['imported_keys'] = list(done | {r['key'] for r in rows})
        drop.setdefault('result', {}).setdefault('batches', []).extend(codes + [staged['preview_id']])
    return out


def undo(drop: dict, user: dict) -> dict:
    import costbook_review
    import settings
    if drop['status'] != 'accepted':
        raise HTTPException(409, 'Only an accepted drop can be undone')
    who = _person(user)
    for batch in reversed((drop.get('result') or {}).get('batches') or []):
        try:
            costbook_review.rollback(batch, by=who)
        except lib.LibraryError as exc:
            if 'already rolled back' not in exc.message:
                raise HTTPException(exc.status, exc.message)
    before = drop.get('settings_before') or {}
    if before:
        settings.update_settings(**{k: (v if v is not None else settings.DEFAULTS.get(k)) for k, v in before.items()})
    path = lib.root() / 'price_paid.jsonl'
    if path.exists():
        kept = [line for line in path.read_text().splitlines() if f'"drop": "{drop["id"]}"' not in line]
        path.write_text('\n'.join(kept) + ('\n' if kept else ''))
    drop.update(status='undone', undone_at=lib._now(), undone_by=who)
    return {'undone': True}


# ── price pack (company sharing) ──────────────────────────────────────────────────────────────────────────────────
def price_pack(company: str = '') -> dict:
    import settings
    book = costbook.load()
    items = [{k: r.get(k) for k in ('name', 'unit', 'unit_cost', 'category', 'code', 'vendor', 'trade', 'suggested_waste',
                                    'hours_per_unit', 'coverage', 'aliases', 'source') if r.get(k) not in (None, '', [])}
             for r in book['items'].values() if not r.get('sample')]
    for item in items:
        item.setdefault('source', {'kind': 'pack', 'label': 'Price pack', 'as_of': date.today().isoformat()})
    labor = [{k: r.get(k) for k in ('name', 'base_wage', 'burden_pct', 'fringe')} for r in book['labor_classes'].values()]
    s = settings.get_settings()
    learned = {'markups': [{'key': k, 'label': k.replace('_', ' ').title(), 'value': s.get(v)} for k, v in MARKUP_SETTINGS.items()
                           if k != 'overhead_profit' and s.get(v)],
               'inclusions': s.get('standard_inclusions') or [], 'exclusions': s.get('standard_exclusions') or []}
    return {'format': PACK_FORMAT, 'company': company or s.get('company_name') or '', 'made_at': lib._now(),
            'items': items, 'labor_classes': labor, 'learned': learned}


# ── estimate helpers ──────────────────────────────────────────────────────────────────────────────────────────────
def similar(name: str, unit: str = '', category: str = '', limit: int = 3) -> list[dict]:
    book = costbook.load()
    cands = [r for r in book['items'].values() if r.get('unit_cost') is not None and not r.get('sample')
             and (not category or (r.get('category') or 'material') == category)]
    out = []
    for s, why, item in match.best(name, cands, limit=12, floor=0.55):
        converted = item['unit_cost']
        if unit:
            converted = units.convert_price(item['unit_cost'], item.get('unit'), unit, item.get('name'))
            if converted is None:
                continue
        age = price_age(item)
        out.append({'id': item['id'], 'name': item['name'], 'unit': item.get('unit'), 'unit_cost': item['unit_cost'],
                    'converted_cost': round(converted, 4), 'converted_unit': unit or item.get('unit'), 'score': s, 'why': why,
                    'source': item.get('source'), 'as_of': age['as_of'], 'old': age['old'], 'label': age['label']})
        if len(out) >= limit:
            break
    return out


def price_age(item: dict, today: date | None = None) -> dict:
    """{as_of, label, old}: where a price came from and whether it is past the company's limit or a quote's expiry."""
    import settings
    today = today or date.today()
    src = item.get('source') or {}
    as_of = src.get('as_of') or str(item.get('price_updated_at') or '')[:10]
    try:
        days = float(settings.get_settings().get('price_stale_days') or 180)
    except (TypeError, ValueError):
        days = 180.0
    old = False
    try:
        old = bool(as_of) and (today - date.fromisoformat(as_of)).days > days
    except ValueError:
        pass
    if src.get('valid_until'):
        try:
            old = old or date.fromisoformat(src['valid_until']) < today
        except ValueError:
            pass
    label = src.get('label') or ('Set' if as_of else '')
    short = docs.short_date(as_of) if as_of else ''
    return {'as_of': as_of, 'old': old, 'label': (label + (', ' + short if short else '')).strip(', ')}


# The auto-takeoff names a part the plans do not name 'Adhesive — not named in reviewed condition evidence'
# (estimator_guide.doc_conditions). A price typed on that line prices the part, so the Library keeps the part's name.
_UNNAMED_PART = re.compile(r'\s+— not named in reviewed condition evidence$')


def remember(body: dict, user: dict) -> dict:
    name = _UNNAMED_PART.sub('', ' '.join(str(body.get('name') or '').split()))[:200]
    if not name:
        raise HTTPException(422, 'A name is needed')
    try:
        price = float(body.get('unit_cost'))
    except (TypeError, ValueError):
        raise HTTPException(422, 'A price is needed')
    if price < 0:
        raise HTTPException(422, 'A price cannot be negative')
    category = str(body.get('category') or 'material')
    unit = units.read_unit(body.get('unit') or 'ea', supplier=False)[0] or 'ea'
    label = str(body.get('label') or '').strip()[:160]
    if not label:
        project = ''
        if body.get('project_id'):
            try:
                import projects as projects_mod
                project = (projects_mod.get_project(str(body['project_id'])) or {}).get('name', '')
            except Exception:   # noqa: BLE001 - the label is a courtesy
                project = ''
        label = f'Typed on {project}' if project else 'Typed on an estimate'
    source = {'kind': 'crew' if body.get('crew') else 'estimate', 'label': label, 'as_of': date.today().isoformat()}
    book = costbook.load()
    item_id = str(body.get('item_id') or '')
    existing = book['items'].get(item_id) if item_id else None
    if existing is None:
        for r in book['items'].values():
            if match.normalize(r.get('name')) == match.normalize(name) and (r.get('category') or 'material') == category:
                existing = r
                break
    raw = dict(existing or {})
    if existing is not None and existing.get('unit') and units.read_unit(existing['unit'], supplier=False)[0] != unit:
        converted = units.convert_price(price, unit, existing['unit'], existing.get('name'))
        if converted is None:
            raise HTTPException(409, f'Your Library prices "{existing["name"]}" per {existing["unit"].upper()}; '
                                     f'a price per {unit.upper()} does not convert to that')
        price, unit = round(converted, 6), existing['unit']
    raw.update(name=(existing or {}).get('name') or name, unit=unit, unit_cost=price, category=category, source=source)
    if body.get('trade'):
        raw['trade'] = str(body['trade'])[:40]
    if body.get('hours_per_unit') not in (None, ''):
        raw['hours_per_unit'] = float(body['hours_per_unit'])
    item_id = (existing or {}).get('id') or costbook._id_for_name(book, 'items', raw['name'], category)
    raw.pop('id', None)
    raw.pop('price_updated_at', None)
    try:
        row = costbook.put('items', item_id, raw, by=_person(user))
    except lib.LibraryError as exc:
        raise HTTPException(exc.status, exc.message)
    return {'item': row, 'created': existing is None}


# ── routes ────────────────────────────────────────────────────────────────────────────────────────────────────────
class StartBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    intake_ids: list[str] = Field(min_length=1, max_length=MAX_FILES)


@router.post('/api/library/drop')
def drop_start(body: StartBody, request: Request) -> dict:
    user = _admin(request)
    return public(start(body.intake_ids, user))


@router.get('/api/library/drop/{drop_id}')
def drop_get(drop_id: str, request: Request) -> dict:
    _admin(request)
    with _LOCK:
        return public(_unstrand(load(drop_id)))


@router.post('/api/library/drop/{drop_id}/rows')
def drop_rows(drop_id: str, body: Changes, request: Request) -> dict:
    _admin(request)
    with _LOCK:
        drop = load(drop_id)
        if drop['status'] not in ('ready', 'accepted'):
            raise HTTPException(409, 'This drop can no longer be changed')
        apply_changes(drop, body.changes)
        save(drop)
    return public(drop)


AI_TRADES_FILE = 'ai_trades.json'
MAX_AI_TRADES = 20_000


def _ai_key(name, declared) -> str:
    return ' '.join(str(name or '').lower().split()) + '|' + ','.join(sorted(declared))


def _ai_answers() -> dict:
    data = lib._read_json(lib.root() / AI_TRADES_FILE, {}) if (lib.root() / AI_TRADES_FILE).exists() else {}
    return data if isinstance(data, dict) else {}


def _keep_ai_answers(answers: dict) -> None:
    if len(answers) > MAX_AI_TRADES:
        answers = dict(list(answers.items())[-MAX_AI_TRADES:])
    lib.root().mkdir(parents=True, exist_ok=True)
    lib._write_json(lib.root() / AI_TRADES_FILE, answers)


def _ai_choice(answer, scores) -> str:
    """The model's trade where the rules leave it open: any trade for a line with no trade words; one of the trades its
    words point to when they split (a lay-in tile is a ceiling or a floor, never a door)."""
    return answer if answer and (not scores or answer in scores) else ''


def ai_sort(drop: dict) -> dict:
    """The trade of the lines the rules leave open (no trade words, or words that point to several trades without a
    clear lead), asked of the company's Kentucky AI model among the company's trades. Free to the person (the company's
    model, a few cents a library); without a Kentucky AI sign-in the rules' sorting stands and nothing is asked. Lines
    the person changed by hand are kept.

    The same file always sorts the same way (QA re-check 2026-12-15: identical drops put "Stair tread rubber" under
    Mechanical / HVAC once and Other the next, and a thermostat under Doors). A line one trade's words name is the rules'
    and is never asked; a model's answer outside the trades a line's words name is not taken; and each answer is kept
    (by name, per the company's trades), so a line asked once reads the same answer in every later drop, signed in or not,
    without asking again."""
    import concurrent.futures
    import library_build_ai as ai
    import trade_catalog
    open_rows = []
    for r in drop['rows']:
        if r.get('state') == 'skip' or not r.get('name') or r.get('trade_by') in ('person', 'ai'):
            continue
        sc = sort.trade_scores(r.get('name'), r.get('unit') or '')
        top = max(sc.values()) if sc else 0
        if not r.get('trade') or (len(sc) > 1 and (top < 5 or sum(1 for v in sc.values() if v == top) > 1)):
            open_rows.append(r)
    if not open_rows:
        return {'asked': 0, 'changed': 0}
    choices = [t.id for t in trade_catalog.TRADES if not t.legacy]
    declared = _declared_trades()
    answers = _ai_answers()
    changed = 0

    def take(r, t):
        nonlocal changed
        t = _ai_choice(t, sort.trade_scores(r.get('name'), r.get('unit') or ''))
        if t and t != r.get('trade'):
            r['trade'], r['trade_by'] = t, 'ai'
            changed += 1
        elif t:
            r['trade_by'] = 'ai'
    ask = []
    for r in open_rows:
        key = _ai_key(r['name'], declared)
        if key in answers:
            take(r, answers[key] if answers[key] in choices else '')
        else:
            ask.append(r)
    if not ask:
        return {'asked': 0, 'changed': changed, 'kept': len(open_rows)}
    names = sorted({str(r['name']) for r in ask})          # one question per name, in a fixed order
    batches = [names[i:i + 120] for i in range(0, len(names), 120)]

    def one(batch):
        return batch, ai.sort_trades(batch, choices, declared)
    got_all = {}
    try:
        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            for batch, got in pool.map(one, batches):
                got_all.update(zip(batch, got))
                if any(got):              # an answer that placed nothing (unreadable) is asked again next time
                    answers.update({_ai_key(n, declared): t or '' for n, t in zip(batch, got)})
    except Exception as exc:   # noqa: BLE001 - signed out or the model unreachable: the rules' sorting stands
        return {'asked': 0, 'changed': changed, 'skipped': 'Sign in to Kentucky AI for AI sorting.'
                if 'sign' in str(exc).lower() or type(exc).__name__ == 'PaidFeatureLocked' else 'AI sorting is unavailable right now.'}
    try:
        _keep_ai_answers(answers)
    except OSError:
        log.warning('the AI trade answers could not be kept', exc_info=True)
    for r in ask:
        take(r, got_all.get(str(r['name']), ''))
    return {'asked': len(names), 'changed': changed}


class RateCompanyBody(BaseModel):
    file: int
    company: str = Field('', max_length=80)


@router.post('/api/library/drop/{drop_id}/rate-company')
def drop_rate_company(drop_id: str, body: RateCompanyBody, request: Request) -> dict:
    """The answer to "Which column is your company?" for a bid tabulation: that company's hourly rates are the labor."""
    _admin(request)
    with _LOCK:
        drop = load(drop_id)
        if drop['status'] != 'ready':
            raise HTTPException(409, 'This drop can no longer be changed')
        q = next((x for x in rate_companies(drop) if x['file'] == body.file), None)
        if not q or (body.company and body.company not in q['companies']):
            raise HTTPException(422, 'That file does not list rates for that company')
        drop.setdefault('rate_company', {})[str(body.file)] = body.company
        drop['labor'] = _merge_labor(drop)
        save(drop)
    return public(drop)


@router.post('/api/library/drop/{drop_id}/sort')
def drop_sort(drop_id: str, request: Request) -> dict:
    """Free AI sorting of the lines the rules leave open (see ai_sort); answers the drop as /rows does, plus ai_sort."""
    _admin(request)
    with _LOCK:
        drop = load(drop_id)
        if drop['status'] not in ('ready', 'accepted'):
            raise HTTPException(409, 'This drop can no longer be changed')
    result = ai_sort(drop)              # the model is asked outside the lock; the rows are written back under it
    with _LOCK:
        fresh = load(drop_id)
        by_key = {r.get('key'): r for r in drop['rows']}
        for r in fresh['rows']:
            got = by_key.get(r.get('key'))
            if got and got.get('trade_by') == 'ai' and r.get('trade_by') != 'person':
                r['trade'], r['trade_by'] = got['trade'], 'ai'
        fresh['ai_sort'] = result
        fresh['totals'] = totals(fresh)          # the trade counts follow the sorted rows
        save(fresh)
    return {**public(fresh), 'ai_sort': result}


class LearnedBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    use: dict[str, bool] = Field(default_factory=dict)
    drop_wording: list[str] = Field(default_factory=list, max_length=500)


@router.post('/api/library/drop/{drop_id}/learned')
def drop_learned(drop_id: str, body: LearnedBody, request: Request) -> dict:
    _admin(request)
    with _LOCK:
        drop = load(drop_id)
        if drop['status'] != 'ready':
            raise HTTPException(409, 'This drop can no longer be changed')
        use = dict((drop.get('learned') or {}).get('use') or {})
        use.update({k: bool(v) for k, v in body.use.items() if k in ('markups', 'labor', 'wording', 'outline')})
        drop.setdefault('learned', {})['use'] = use
        unchecked = {str(t).strip().lower() for t in body.drop_wording}
        for key in ('inclusions', 'exclusions', 'qualifications', 'terms'):
            for w in drop['learned'].get(key) or []:
                w['off'] = w['text'].strip().lower() in unchecked
        save(drop)
    return public(drop)


class AiBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    files: list[int] = Field(default_factory=list, max_length=MAX_FILES)


@router.post('/api/library/drop/{drop_id}/read-with-ai')
def drop_ai(drop_id: str, body: AiBody, request: Request) -> dict:
    user = _admin(request)
    import library_ai
    with _LOCK:
        drop = load(drop_id)
        if drop['status'] != 'ready':
            raise HTTPException(409, 'This drop can no longer be changed')
    drop = library_ai.read(drop, body.files, user=_person(user))
    with _LOCK:
        save(drop)
    return public(drop)


@router.post('/api/library/drop/{drop_id}/accept')
def drop_accept(drop_id: str, request: Request) -> dict:
    user = _admin(request)
    with _LOCK:
        drop = load(drop_id)
        try:
            result = accept(drop, user)
        except lib.LibraryError as exc:
            raise HTTPException(exc.status, exc.message)
        save(drop)
    return {**result, 'drop': public(drop)}


@router.post('/api/library/drop/{drop_id}/undo')
def drop_undo(drop_id: str, request: Request) -> dict:
    user = _admin(request)
    with _LOCK:
        drop = load(drop_id)
        result = undo(drop, user)
        save(drop)
    return {**result, 'drop': public(drop)}


def held_count(drop: dict) -> int:
    """Rows still waiting for a look (held by Accept, never imported unseen)."""
    return sum(1 for r in drop.get('rows') or [] if r.get('look') and not r.get('looked') and r.get('state') != 'skip')


OPEN_DAYS = 14   # a review left open longer than this is not brought back on its own (it stays in Recent drops)


def is_open(drop: dict) -> bool:
    """A drop someone is still working on: being read (by a reader still running), read and waiting for Accept, or
    accepted with rows held."""
    status = drop.get('status')
    if status == 'reading':
        return drop.get('id') in _THREADS
    if status == 'ready':
        return str(drop.get('created_at') or '') >= (date.today() - timedelta(days=OPEN_DAYS)).isoformat()
    return status == 'accepted' and held_count(drop) > 0


@router.get('/api/library/drops')
def drops_list(request: Request, open: bool = False) -> dict:
    """Recent drops. `open=1`: only the caller's own drops still being worked on, newest first, so a review left open
    comes back after a reload or in another browser (the drop is stored on the server from the moment it is made)."""
    user = _admin(request)
    who = _person(user) if open else None
    root = lib.root() / 'drops'
    out = []
    if root.exists():
        for folder in root.iterdir():
            d = lib._read_json(folder / 'drop.json', {})
            if d and (who is None or (d.get('by') == who and is_open(d))):
                out.append({k: d.get(k) for k in ('id', 'status', 'created_at', 'by', 'totals', 'accepted_at')} |
                           {'files': [f.get('name') for f in d.get('files') or []], 'held': held_count(d)})
    out.sort(key=lambda d: d.get('created_at') or '', reverse=True)
    return {'drops': out[:30]}


@router.post('/api/library/drop/{drop_id}/cancel')
def drop_cancel(drop_id: str, request: Request) -> dict:
    """Cancel on the review, or on a drop whose read stopped: nothing was saved, and the drop no longer comes back as an
    open review."""
    _admin(request)
    with _LOCK:
        drop = _unstrand(load(drop_id))
        if drop['status'] in ('ready', 'failed'):
            drop.update(status='cancelled', cancelled_at=lib._now())
            save(drop)
    return public(drop)


@router.get('/api/library/price-pack')
def drop_pack(request: Request):
    current_user(request)
    pack = price_pack()
    name = re.sub(r'[^A-Za-z0-9]+', '-', pack.get('company') or 'company').strip('-') or 'company'
    return Response(json.dumps(pack, indent=1), media_type='application/json',
                    headers={'Content-Disposition': f'attachment; filename="{name}-prices.otprices"'})


class SentenceBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str = Field(max_length=500)


@router.post('/api/library/labor-sentence')
def drop_labor_sentence(body: SentenceBody) -> dict:
    import labor_sentence
    return labor_sentence.read(body.text)


class RememberBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(max_length=200)
    unit: str = Field(default='ea', max_length=16)
    unit_cost: float
    category: str = Field(default='material', max_length=20)
    trade: str = Field(default='', max_length=40)
    project_id: str = Field(default='', max_length=80)
    item_id: str = Field(default='', max_length=64)
    label: str = Field(default='', max_length=160)
    hours_per_unit: float | None = None
    crew: bool = False


@router.post('/api/library/remember-price')
def drop_remember(body: RememberBody, request: Request) -> dict:
    user = _admin(request)
    return remember(body.model_dump(), user)


@router.get('/api/library/similar')
def drop_similar(name: str, unit: str = '', category: str = '', limit: int = 3) -> dict:
    return {'items': similar(name[:200], unit[:16], category[:20], max(1, min(int(limit), 8)))}
