"""The hard documents of a drop, read by Kentucky AI's hosted document reader.

The drop box reads every file on this computer first, for free (library_drop). Most files read well that way: price
lists, spreadsheets, QuickBooks exports, invoices with a text layer (measured 86-91 % of prices exactly right on 46
fictional companies). Some read badly:
- scans;
- change orders and AIA forms;
- estimating-program printouts;
- multi-table bid packets.
On real public change orders the computer read 0-1 lines a folder, and a layout-aware reader read 30 of 35. Only those
files are sent here (``needs_reader``), so most pages never leave the computer.

``POST {platform}/api/ka/v1/documents/price-lines`` (multipart ``file``, form ``filename``, behind the Kentucky AI sign-in,
free for every account like the price-list reader, limited per company in pages a day) answers what the document prices:

    {"items": [{"name", "unit", "unit_price", "quantity"}], "labor_rates": [{"role", "rate"}],
     "percentages": [{"name", "percent"}], "pages": n}        (overhead, profit, bond and tax percentages)

A long document may answer 202 ``{id}`` and be polled at ``GET .../price-lines/{id}``. The platform chooses the reading
engine (a layout-aware document reader); no key or engine is in this app.

What comes back is only text read from the page. The app's own logic still decides what goes into the Library, as for
any file:
- per-C and per-M prices are divided out;
- the newest dated price wins;
- items are matched across files;
- labor and markups are filed;
- anything far from the company's other prices is held.

Signed out, offline, or over the day's limit: the file keeps the computer's read, and the drop says so in a note (never a
quietly smaller answer).
"""
from __future__ import annotations

import os
import re
import time

FEATURE = 'price_list_reader'          # free on the platform for every signed-in account (kentucky_ai.FREE_SERVICES)
PATH = '/v1/documents/price-lines'
TIMEOUT_S = float(os.environ.get('OTP_PRICE_LINES_TIMEOUT_S', '300'))
POLL_S = 2.0
_PASSTHROUGH = (400, 404, 408, 409, 413, 415, 422, 429)
_FORMS = re.compile(r'change order|\bG70[1-4]\b|\bG73[12]\b|proposal request|cost (?:breakdown|proposal)|\bCOR\b|'
                    r'request for change|material list|labor rate calculations|bid summary|schedule of values', re.I)
_MONEY_LINE = re.compile(r'\d[\d,]*\.\d{2}\b')


class Unreachable(RuntimeError):
    """The hosted reader did not answer: ``why`` is said beside the computer's read."""


def needs_reader(filename: str, read: dict) -> bool:
    """Every PDF, Word file and picture goes to the hosted reader (Azure's layout with our mapping reads them far better
    than the computer: 79 % of public documents' priced lines against 24 %). Spreadsheets, CSV, exports and price packs
    never do: the computer reads those exactly."""
    if os.path.splitext(filename)[1].lower() not in _DOCS:
        return False
    return read.get('kind') not in ('accounting', 'pack')


def company_name() -> str:
    """The company's own name (Settings, else the Kentucky AI account's): on a bid comparison, its column is its price."""
    try:
        import settings
        name = str((settings.get_settings() or {}).get('company_name') or '').strip()
        if name:
            return name[:120]
        import kentucky_ai
        return str(((kentucky_ai.me() or {}).get('account') or {}).get('company') or '').strip()[:120]
    except Exception:   # noqa: BLE001 - no name: the reader takes nothing from a comparison
        return ''


def hosted(data: bytes, filename: str) -> dict:
    """Kentucky AI's read of one document (see the module text). Raises Unreachable."""
    import kentucky_ai
    files = [('file', (os.path.basename(filename) or 'document', data, 'application/octet-stream'))]
    try:
        r = kentucky_ai.call(FEATURE, 'POST', PATH, files=files, data={'filename': os.path.basename(filename)[:200], 'company': company_name()},
                             gate=False, timeout=TIMEOUT_S, passthrough=_PASSTHROUGH)
        deadline = time.monotonic() + TIMEOUT_S
        while r.status_code == 202:
            job = str((r.json() or {}).get('id') or '')
            if not job or time.monotonic() > deadline:
                raise Unreachable("Kentucky AI's document reader did not finish in time")
            time.sleep(POLL_S)
            r = kentucky_ai.call(FEATURE, 'GET', f'{PATH}/{job}', gate=False, timeout=60, passthrough=_PASSTHROUGH)
    except kentucky_ai.PaidFeatureLocked as e:
        raise Unreachable('Sign in to Kentucky AI to read this document better' if not getattr(e, 'signed_in', True)
                          else str(e)) from None
    except kentucky_ai.PaidServiceError as e:
        raise Unreachable(str(e) or 'Kentucky AI could not be reached') from None
    if r.status_code == 429:
        raise Unreachable("This month's free document reading (200 pages) is used up; it resets on the 1st")
    if r.status_code != 200:
        raise Unreachable(f"Kentucky AI's document reader answered {r.status_code}")
    body = r.json() or {}
    return body if isinstance(body, dict) else {}


# tests and the benchmark put their own reader here (a recorded answer, or another endpoint)
EXTRACT = hosted

SHEET_SUFFIXES = ('.xlsx', '.xlsm', '.csv')
MAX_SHEETS, MAX_ROWS, MAX_CELLS = 40, 2000, 40


def _cell(v) -> str:
    if v is None:
        return ''
    if isinstance(v, float):
        return f'{v:.2f}' if abs(v - round(v, 2)) < 1e-9 else f'{v:.4f}'.rstrip('0').rstrip('.')
    return ' '.join(str(v).split())[:300]


def sheets_of(data: bytes, filename: str) -> list[dict]:
    """A workbook's sheets as rows of cells ([{title, rows: ["a | b | c"]}]), for the hosted reader. Formulas as their
    values. Raises ValueError when the file cannot be opened."""
    import io
    suffix = os.path.splitext(filename)[1].lower()
    if suffix == '.csv':
        import csv
        text = data.decode('utf-8-sig', 'replace')
        sheets = [(os.path.basename(filename), csv.reader(io.StringIO(text)))]
    else:
        import openpyxl
        try:
            book = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        except Exception as e:   # noqa: BLE001
            raise ValueError(str(e)) from None
        sheets = [(ws.title, ws.iter_rows(values_only=True)) for ws in book.worksheets[:MAX_SHEETS]]
    out = []
    for title, values in sheets:
        rows = []
        for r in values:
            cells = [_cell(v) for v in list(r)[:MAX_CELLS]]
            while cells and not cells[-1]:
                cells.pop()
            if any(cells):
                rows.append(' | '.join(cells))
            if len(rows) >= MAX_ROWS:
                break
        if rows:
            out.append({'title': str(title)[:80], 'rows': rows})
    return out


def hosted_sheets(sheets: list[dict], filename: str) -> dict:
    """Kentucky AI's read of a workbook's rows (no file leaves the computer, only the sheets' text). Raises Unreachable."""
    import kentucky_ai
    try:
        r = kentucky_ai.call(FEATURE, 'POST', PATH, json_body={'sheets': sheets, 'filename': os.path.basename(filename)[:200],
                                                              'company': company_name()},
                             gate=False, timeout=TIMEOUT_S, passthrough=_PASSTHROUGH)
    except kentucky_ai.PaidFeatureLocked as e:
        raise Unreachable(f'Sign in to Kentucky AI to read this {_what(filename)} better' if not getattr(e, 'signed_in', True)
                          else str(e)) from None
    except kentucky_ai.PaidServiceError as e:
        raise Unreachable(str(e) or 'Kentucky AI could not be reached') from None
    if r.status_code != 200:
        raise Unreachable(f"Kentucky AI's reader answered {r.status_code}")
    body = r.json() or {}
    return body if isinstance(body, dict) else {}


SHEETS_EXTRACT = hosted_sheets


_NONE_FOUND = ('No prices were found in this file.', 'No text or prices were found in this file')


def _found(read: dict, note: str) -> None:
    """The hosted reader's lines are the read: the computer's "no prices were found" note no longer says what was read
    (2026-12-15: "No prices were found in this file. 26 priced lines read ...")."""
    notes = read.setdefault('notes', [])
    if read.get('rows'):
        notes[:] = [n for n in notes if not str(n).startswith(_NONE_FOUND)]
    notes.append(note)


def _what(filename: str) -> str:
    """"workbook" for an Excel file, "file" for a CSV (one table, no sheets)."""
    return 'file' if os.path.splitext(filename)[1].lower() == '.csv' else 'workbook'


def improve_sheet(data: bytes, filename: str, read: dict) -> None:
    """A workbook (.xlsx, .csv): the computer's column rules miss most real ones (a cover tab first, headings on row 4,
    the price in column K), so the hosted reader reads its rows too, and its lines stand when it finds more. Accounting
    exports and price packs stay as the computer read them."""
    if os.path.splitext(filename)[1].lower() not in SHEET_SUFFIXES or read.get('kind') in ('accounting', 'pack'):
        return
    try:
        sheets = sheets_of(data, filename)
        answer = SHEETS_EXTRACT(sheets, filename) if sheets else {}
    except Unreachable as why:
        read.setdefault('notes', []).append(f'{why}: this {_what(filename)} was read on this computer only.')
        return
    except Exception:   # noqa: BLE001 - the computer's read always stands
        return
    from library_drop import _source_for
    source = next((r['source'] for r in read.get('rows') or [] if isinstance(r.get('source'), dict)), None) or \
        _source_for(read.get('kind') if read.get('kind') in ('quote', 'invoice', 'bid', 'bid_tab') else 'prices',
                    read.get('head') or {}, filename)     # a price book is labelled by its name, never "… quote" (retest 2)
    rows, labor, marks = rows_from(answer, source)
    rows = _once_each(rows)
    computer = read.get('rows') or []
    if len(rows) > len(computer):
        rows += _missed(computer, rows)
        read['rows'] = rows
        _found(read, f'{len(rows)} priced lines read by Kentucky AI from this {_what(filename)}.')
    have = {(str(x.get('name') or '').lower(), x.get('company')) for x in read.get('labor') or []}
    for lr in labor:
        if (lr['name'].lower(), lr.get('company')) not in have:
            read.setdefault('labor', []).append(lr)
def _once_each(rows: list[dict]) -> list[dict]:
    """The hosted reader reads a workbook page by page, and its pages overlap by a line: a line read twice (same name,
    code, unit, price and cost type) is one line (2026-12-16: a 500-row file came back as 504 lines)."""
    import library_match as match
    seen, out = set(), []
    for r in rows:
        key = (match.normalize(r.get('name')), str(r.get('code') or '').lower(), r.get('unit'), r.get('unit_cost'),
               r.get('category'))
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def _missed(computer: list[dict], hosted: list[dict]) -> list[dict]:
    """The computer's rows the hosted read has no line for, when both read the same table (most of the computer's rows
    are in the hosted read): a line missed at one of its page edges is kept as the computer read it, never lost unseen
    (2026-12-16: BG-359 of 500 vanished). When the two reads hardly agree, the computer misread the sheet and its rows
    are not brought back."""
    from library_drop import _row_keys
    have = {k for r in hosted for k in _row_keys(r)}
    missed = [r for r in computer if not any(k in have for k in _row_keys(r))]
    if not computer or len(missed) > 0.2 * len(computer):
        return []
    return [dict(r) for r in missed]


_NOT_ITEM = re.compile(r'^\s*(?:sub\s*-?total|total|grand total|sales tax|tax|freight|delivery|shipping|discount|deposit|'
                       r'balance|amount due|change order (?:amount|total)|contract sum|original contract|net change)\b', re.I)


def rows_from(answer: dict, source: dict) -> tuple[list[dict], list[dict], list[dict]]:
    """The answer as the drop's own rows, labor rates and markups (units and per-C/M prices as the app keeps them)."""
    import library_units as units
    rows, labor, marks = [], [], []
    for n, it in enumerate(answer.get('items') or []):
        if not isinstance(it, dict):
            continue
        name = re.sub(r'\s+', ' ', str(it.get('name') or '')).strip()
        try:
            price = float(it.get('unit_price'))
        except (TypeError, ValueError):
            continue
        if not name or len(name) < 3 or price <= 0 or _NOT_ITEM.match(name):
            continue
        unit_text = str(it.get('unit') or '').strip()
        try:   # an estimate printing material and labor per unit: the price book's material item and labor item
            parts = [(c, float(it[k])) for c, k in (('material', 'material_price'), ('labor', 'labor_price')) if k in it]
        except (TypeError, ValueError):
            parts = []
        parts = [(c, v) for c, v in parts if v > 0] if len(parts) == 2 else []
        # what the line also states, when the answer has it (its part number, supplier, cost code, install hours); the
        # file's own columns fill the rest (library_drop.keep_file_columns)
        stated = {k: re.sub(r'\s+', ' ', str(it.get(src) or '')).strip()[:80]
                  for k, src in (('code', 'code'), ('vendor', 'supplier'), ('cost_code', 'cost_code'))}
        stated['vendor'] = stated['vendor'] or re.sub(r'\s+', ' ', str(it.get('vendor') or '')).strip()[:80]
        try:
            hours = float(it.get('labor_hours') if it.get('labor_hours') not in (None, '') else it.get('hours_per_unit'))
        except (TypeError, ValueError):
            hours = None
        for category, part in parts or [('material', price)]:
            one, unit, note = units.per_one(part, unit_text or 'ea', name)
            if unit_text and not units.known_unit(unit_text):
                unit, one, note = unit_text.lower()[:12], part, ''
            extra = {k: v for k, v in stated.items() if v and k != 'code'}
            if hours is not None and hours >= 0 and (category == 'labor' or not parts):
                extra['hours_per_unit'] = hours
            rows.append({**extra, 'row': n + 1, 'name': name[:200], 'code': stated['code'], 'unit': unit or 'ea', 'unit_cost': round(one, 6),
                         'qty': it.get('quantity'), 'amount': None, 'price_text': f'{part} {unit_text}'.strip(),
                         'unit_text': unit_text, 'note': note, 'uncertain': False, 'look_types': [], 'category': category,
                         'sheet': '', 'source': dict(source), 'read_by': 'document_reader'})
    for lr in answer.get('labor_rates') or []:
        try:
            rate = float(lr.get('rate'))
        except (TypeError, ValueError, AttributeError):
            continue
        role = str(lr.get('role') or '').strip()
        if role and 10 <= rate <= 500:
            entry = {'name': role[:80], 'base_wage': rate, 'burden_pct': 0, 'fringe': 0,
                     'evidence': f'{role} {rate:g}/hr (read by Kentucky AI)', 'loaded': True}
            if lr.get('column') not in (None, ''):
                entry['company'] = str(lr['column'])[:80]      # a bid tabulation: whose rate this is
            labor.append(entry)
    keys = (('overhead', r'overhead|o\s*&\s*p|oh\b'), ('profit', r'profit|fee\b'), ('bond', r'bond'))
    for mk in (answer.get('percentages') or []) + (answer.get('markups') or []):
        try:
            pct = float(mk.get('percent'))
        except (TypeError, ValueError, AttributeError):
            continue
        name = str(mk.get('name') or '')
        key = next((k for k, rx in keys if re.search(rx, name, re.I)), '')
        if key and 0 < pct < 50:
            marks.append({'key': key, 'label': key.title(), 'value': pct, 'evidence': f'{name} {pct:g}% (read by Kentucky AI)',
                          'basis': ''})
    return rows, labor, marks


_IMAGES = ('.png', '.jpg', '.jpeg', '.tif', '.tiff', '.webp', '.bmp', '.gif', '.heic', '.heif')
_DOCS = ('.pdf', '.docx', '.doc') + _IMAGES
_POOL = None


def is_scan(data: bytes, filename: str) -> bool:
    """A picture, or a PDF without a text layer: read once, by the hosted reader, when it answers."""
    suffix = os.path.splitext(filename)[1].lower()
    if suffix in _IMAGES:
        return True
    if suffix != '.pdf':
        return False
    try:
        import pdfdoc
        with pdfdoc.open(stream=data) as doc:
            text = ''.join(doc[n].get_text() for n in range(min(3, doc.page_count)))
            pages = min(3, doc.page_count)
    except Exception:   # noqa: BLE001 - the computer's own read says what is wrong with the file
        return False
    return len(text.strip()) < 100 * max(1, pages)


def looks_hard(data: bytes, filename: str) -> bool:
    """A document the hosted reader reads: every PDF, picture and Word file (spreadsheets, CSV and exports stay on the
    computer, which reads them exactly). It starts when the file is dropped, alongside the computer's own read."""
    return os.path.splitext(filename)[1].lower() in _DOCS


def start(data: bytes, filename: str):
    """The hosted read of a hard-looking file, started now (a future), or None."""
    global _POOL
    if not looks_hard(data, filename):
        return None
    import concurrent.futures
    if _POOL is None:
        _POOL = concurrent.futures.ThreadPoolExecutor(4, thread_name_prefix='doc-reader')
    return _POOL.submit(EXTRACT, data, filename)


def improve(data: bytes, filename: str, read: dict, started=None) -> None:
    """When the computer read a hard document badly, the hosted reader's lines take its place (in `read`, in place);
    when the reader cannot be reached the computer's read stays and a note says why. `started` is the read begun by
    start() while the computer read the file."""
    if not needs_reader(filename, read):
        return
    try:
        answer = started.result() if started is not None else EXTRACT(data, filename)
    except Unreachable as why:
        read.setdefault('notes', []).append(f'{why}: this document was read on this computer only.')
        return
    except Exception:   # noqa: BLE001 - the computer's read always stands
        read.setdefault('notes', []).append("Kentucky AI's document reader failed: this document was read on this computer only.")
        return
    from library_drop import _source_for
    source = next((r['source'] for r in read.get('rows') or [] if isinstance(r.get('source'), dict)), None) or \
        _source_for(read.get('kind') if read.get('kind') in ('quote', 'invoice', 'bid') else
                    'prices' if read.get('kind') in ('prices', 'catalog') else 'bid', read.get('head') or {}, filename)
    rows, labor, marks = rows_from(answer, source)
    if answer.get('text'):
        read['reader_text'] = str(answer['text'])
    if rows or not read.get('rows'):
        read['rows'] = rows                    # the hosted read is the read; the computer's stands only when it has none
        _found(read, f'{len(rows)} priced lines read by Kentucky AI.')
    have = {(str(x.get('name') or '').lower(), x.get('company')) for x in read.get('labor') or []}
    for lr in labor:
        if (lr['name'].lower(), lr.get('company')) not in have:
            read.setdefault('labor', []).append(lr)
    learned = read.setdefault('learned', {})
    have_marks = {m.get('key') for m in learned.get('markups') or []}
    for m in marks:
        if m['key'] not in have_marks:
            learned.setdefault('markups', []).append(m)
            have_marks.add(m['key'])
