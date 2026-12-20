"""Read what a company's own documents say, by rules (library_drop): supplier quotes, invoices, old bids and proposals,
and QuickBooks reports.

The words and their places come from the readers the import already has: a PDF's text layer, the free hosted reader or
on-device OCR for a scan (costbook_imports.document_read), python-docx for Word. This module only interprets them:

    header(lines)            vendor, document number, date, "valid through"
    table_items(table)       priced lines of a ruled or printed table: name, code, unit, unit price, quantity, amount
    prose_items(lines)       prices written as sentences ("Additional VAV box: $1,850.00 EA")
    labor_rates(lines)       "Carpenter $68.50/hr", "Pipefitter $96.00/hr"
    markups(lines)           overhead, profit, bond, tax, contingency, and "15% overhead and profit"
    sections(lines)          inclusions, exclusions, qualifications, terms, the proposal's outline, days valid
    qb_purchases(rows)       a QuickBooks purchases report: vendor groups and lines into paid prices

Nothing here calls a model, writes a file or knows about the Library.
"""
from __future__ import annotations

import io
import re
from collections import Counter
from datetime import date, datetime, timedelta

import library_units as units

MONEY = re.compile(r'(?<![\w.,])\(?-?\$?\s*-?((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,4})?)\)?(?![\d,])')
_MONTHS = {m: i for i, m in enumerate(['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'], 1)}


# ── text ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def docx_lines(data: bytes) -> list[str]:
    """A Word document's paragraphs and table rows (cells joined with " | "), in document order."""
    import docx
    document = docx.Document(io.BytesIO(data))
    body = document.element.body
    out = []
    for child in body.iterchildren():
        tag = child.tag.rsplit('}', 1)[-1]
        if tag == 'p':
            text = ''.join(t.text or '' for t in child.iter() if t.tag.endswith('}t'))
            if text.strip():
                out.append(' '.join(text.split()))
        elif tag == 'tbl':
            for tr in child.iter():
                if not tr.tag.endswith('}tr'):
                    continue
                cells = []
                for tc in tr:
                    if tc.tag.endswith('}tc'):
                        cells.append(' '.join(''.join(t.text or '' for t in tc.iter() if t.tag.endswith('}t')).split()))
                if any(cells):
                    out.append(' | '.join(cells))
    return out


def docx_table(data: bytes):
    """The Word document's tables as one costbook_imports.Table per table: (headers, rows)."""
    import docx
    document = docx.Document(io.BytesIO(data))
    tables = []
    for table in document.tables:
        raw = [[c.text for c in row.cells] for row in table.rows]
        # a cell merged down over k rows comes back in each of them with all k lines: give each row its own line
        for col in range(max((len(r) for r in raw), default=0)):
            i = 0
            while i < len(raw):
                text = raw[i][col] if col < len(raw[i]) else ''
                j = i
                while j + 1 < len(raw) and col < len(raw[j + 1]) and raw[j + 1][col] == text and text:
                    j += 1
                parts = [p.strip() for p in str(text).split('\n') if p.strip()]
                if j > i and len(parts) == j - i + 1:
                    for k in range(i, j + 1):
                        raw[k][col] = parts[k - i]
                i = j + 1
        grid = [[' '.join(c.split()) for c in row] for row in raw]
        grid = [r for r in grid if any(r)]
        if len(grid) >= 2:
            tables.append((grid[0], [(n, r) for n, r in enumerate(grid[1:], 2)]))
    return tables


def read_lines(read: dict) -> list[dict]:
    """costbook_imports.document_read's lines as [{text, page, uncertain}]."""
    out = []
    for line in read.get('lines') or []:
        words = line.get('words') or []
        text = ' '.join(str(w.get('text') or '') for w in words).strip()
        if text:
            out.append({'text': text, 'page': line.get('page'), 'uncertain': any((w.get('conf') or 1) < 0.80 for w in words)})
    return out


# ── numbers, dates ───────────────────────────────────────────────────────────────────────────────────────────────
def money(text):
    """The amount in a cell ("$1,234.50", "1,234.50", "(12.00)", "142.00/C") or None."""
    t = str(text or '').strip()
    if not t or not re.search(r'\d', t):
        return None
    eu = re.fullmatch(r'\$?\s*(\d{1,3}(?:\.\d{3})+),(\d{2})', t)
    if eu:
        return float(eu.group(1).replace('.', '') + '.' + eu.group(2))     # "1.234,56": a European amount
    if re.fullmatch(r'\$?\s*\d{1,3}(?:\.\d{3}){2,}', t):
        return None                                                     # "1.234.567": dots as thousands, unclear
    # "1 480.00" and "$ 12.50" close up; "EA 1,480.00" keeps its space so the unit never eats a digit
    m = MONEY.search(re.sub(r'(?<=[\d$,(-])\s+(?=[\d,.$])', '', t) if len(t) < 20 else t)
    if not m:
        return None
    try:
        value = float(m.group(1).replace(',', ''))
    except ValueError:
        return None
    if '(' in t[:m.start() + 2] and ')' in t[m.end() - 1:] or re.search(r'-\s*\$?\s*\d', t[:m.end()]):
        value = -value
    return value


def parse_date(text) -> str:
    """ISO date from "11/09/2026", "2026-11-09", "Nov 9, 2026", "December 3, 2026", "9 Nov 2026"; "" when none."""
    t = str(text or '')
    # a scan reads 1 as l or I and 0 as O inside a date ("08/1l/2026"): put the digits back, in date-shaped runs only
    t = re.sub(r'[\dlIO|]{1,2}[/.-][\dlIO|]{1,2}[/.-][\dlIO|]{2,4}',
               lambda m: m.group(0).replace('l', '1').replace('I', '1').replace('|', '1').replace('O', '0'), t)
    m = re.search(r'\b(20\d{2})-(\d{1,2})-(\d{1,2})\b', t)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = re.search(r'\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})\b', t)
        if m:
            mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            y += 2000 if y < 100 else 0
        else:
            m = re.search(r'\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d{2})\b', t)
            if m and m.group(1)[:3].lower() in _MONTHS:
                mo, d, y = _MONTHS[m.group(1)[:3].lower()], int(m.group(2)), int(m.group(3))
            else:
                m = re.search(r'\b(\d{1,2})\s+([A-Za-z]{3,9})\.?,?\s+(20\d{2})\b', t)
                if not (m and m.group(2)[:3].lower() in _MONTHS):
                    return ''
                d, mo, y = int(m.group(1)), _MONTHS[m.group(2)[:3].lower()], int(m.group(3))
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return ''


# ── header block ─────────────────────────────────────────────────────────────────────────────────────────────────
_DOC_WORDS = re.compile(r'^\W*(invoice|quote|quotation|proposal|bid proposal|estimate|purchase order|statement|price list|'
                        r'price quote|sales quote|credit memo|bid)\W*$', re.I)
_ADDRESS = re.compile(r'\d{3}[-.)]\s*\d{4}|@|www\.|\.com\b|\b(?:suite|ste|street|st\.|road|rd\.|ave|avenue|pike|lane|ln\.|drive|'
                      r'dr\.|blvd|hwy|po box|row)\b|^\d+\s+\w+', re.I)
_REF = re.compile(r'\b(invoice|quote|quotation|estimate|proposal|order|bid)\s*(?:#|no\.?|number|num)\s*:?\s*([A-Z0-9][A-Z0-9\-/]{2,30})', re.I)


_VALID = re.compile(r'\b(?:valid|good|prices? good|pricing valid|quote valid)\s*(?:through|thru|until|til|to)\b\s*:?|'
                    r'\bexpir(?:es|ation(?: date)?)\b\s*:?|\boffer good until\b\s*:?', re.I)
_DATE_LABEL = re.compile(r'\b(?:quote|invoice|proposal|bid|order|document|issue|estimate)?\s*date\b(?!\s*(?:due|shipped))\s*:?', re.I)


def header(lines: list[str]) -> dict:
    """Vendor (the letterhead), document number, document date, "valid through" date, and days valid."""
    top = [str(x).strip() for x in lines[:40] if str(x).strip()]
    out = {'vendor': '', 'ref': '', 'date': '', 'valid_until': '', 'valid_days': None}
    for line in top[:6]:
        if _DOC_WORDS.match(line) or _ADDRESS.search(line) or re.search(r'\b(date|to|re|attn|project)\s*:', line, re.I):
            continue
        if re.search(r'[A-Za-z]{3}', line) and len(line) <= 80:
            out['vendor'] = re.sub(r'\s*\((?:fictional)\)\s*', '', line).strip(' -|')
            break
    for line in top:
        m = _REF.search(line)
        if m and not out['ref']:
            out['ref'] = m.group(2).strip('-/')
        m = _VALID.search(line)
        if m and not out['valid_until']:
            out['valid_until'] = parse_date(line[m.end():m.end() + 40])
        m = _DATE_LABEL.search(line)
        if m and not out['date']:
            out['date'] = parse_date(line[m.end():m.end() + 40])
    if not out['date']:
        for line in top:
            if 'due' in line.lower() or 'valid' in line.lower():
                continue
            found = parse_date(line)
            if found:
                out['date'] = found
                break
    whole = ' '.join(str(x) for x in lines)
    m = re.search(r'\bvalid for (\d{1,3}) (?:calendar )?days\b|\b(\d{1,3})[- ]day(?:s)? (?:validity|acceptance)|\bgood for (\d{1,3}) days', whole, re.I)
    if m:
        out['valid_days'] = int(next(g for g in m.groups() if g))
        if not out['valid_until'] and out['date']:
            out['valid_until'] = (date.fromisoformat(out['date']) + timedelta(days=out['valid_days'])).isoformat()
    return out


# ── tables ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _col(headers, *patterns, avoid=()):
    for pattern in patterns:
        for i, h in enumerate(headers):
            t = re.sub(r'\s+', ' ', str(h or '').lower()).strip()
            if re.fullmatch(pattern, t) and not any(re.search(a, t) for a in avoid):
                return i
    return None


def table_columns(headers) -> dict:
    """Which column is what in a quote, invoice or bid schedule."""
    return {
        'name': _col(headers, r'description', r'desc\.?', r'item description', r'product(?:/service)?', r'scope', r'work item',
                     r'item', r'name', r'product description', r'material', r'scope item', r'scope of work',
                     r'work description', r'description of work', r'(?:pay |bid )?item description', r'bid item', r'line item',
                     r'descr\.?', r'scope ?/ ?description', r'description ?/ ?scope', r'desc\.? ?/ ?size'),
        'code': _col(headers, r'item ?#', r'item no\.?', r'item number', r'sku', r'part ?#', r'part no\.?', r'cat\.? ?no\.?',
                     r'catalog ?#', r'catalog no\.?', r'catalog number', r'product code', r'code'),
        'unit': _col(headers, r'uom', r'u/?m', r'um', r'unit', r'units', r'unit of measure', r'per', r'sell uom', r'sell unit',
                     r'price uom', r'pricing unit'),
        'price': _col(headers, r'unit price', r'unit cost', r'price', r'net price', r'price each', r'cost each', r'rate',
                      r'(?:unit\s+|net\s+)?(?:price|cost)\s*(?:/|per)\s*(?:c|m|cwt|100|1000|mft|cft)\.?',
                      r'each', r'unit \$', r'\$/unit', r'net', r'sell', r'your price', r'your cost', r'net each',
                      r'installed (?:unit )?price', r'unit rate', r'contractor price', r'dealer price', r'contract price',
                      r'net \$', r'\$ net', r'net each', r'price \$', r'\$ price', r'rate \$'),
        'qty': _col(headers, r'qty\.?', r'quantity', r'qty ordered', r'qty shipped', r'shipped', r'ordered', r'shp\.?', r'ord\.?'),
        'amount': _col(headers, r'ext\.?', r'extended', r'ext\.? price', r'amount', r'total', r'line total', r'ext amount'),
        'size': _col(headers, r'size', r'dim\.?', r'dimensions?', r'length', r'gauge', r'color', r'finish'),
    }


_NOT_ITEM = re.compile(r'^\s*(sub\s*-?total|total|grand total|sales tax|tax|freight|delivery|shipping|discount|prompt[- ]pay|'
                       r'deposit|balance|amount due|quote total|bid total|page \d|net \d+|fuel surcharge|handling)\b', re.I)


def _number(text):
    t = str(text or '').replace(',', '').strip()
    m = re.fullmatch(r'-?\d+(?:\.\d+)?', t)
    return float(t) if m else None


def table_items(headers, rows, *, flags=None) -> list[dict]:
    """Priced lines of a document table: [{row, name, code, unit, unit_cost, qty, amount, price_text, unit_text, note,
    uncertain}]. Per-hundred and per-thousand units (written in the Unit column or with the price: "142.00/C",
    "41.50 per M") are divided out to a price per one."""
    cols = table_columns(headers)
    # "Price/C", "Cost per M": every price in the column is per hundred or per thousand
    head_per = ''
    if cols['price'] is not None:
        hm = re.search(r'(?:/|per)\s*(c|m|cwt|100|1000)\.?\s*$', str(headers[cols['price']] or ''), re.I)
        head_per = {'100': 'C', '1000': 'M'}.get(hm.group(1), hm.group(1).upper()) if hm else ''
    if cols['name'] is None or cols['price'] is None:
        if cols['name'] is not None and cols['amount'] is not None:
            cols['price'] = cols['amount']       # a bid schedule priced only by line: lump sums
            cols['amount'] = None
        else:
            return []
    out = []
    flags = flags or {}
    # two lists side by side ("Description | Unit | Price | Description | Unit (2) | Price"): which price belongs to which
    # name cannot be told for certain, so every row is flagged
    base = [re.sub(r'\s*\(\d+\)$', '', str(h or '')).strip().lower() for h in headers]
    side_by_side = any(base.count(k) > 1 for k in ('unit', 'uom', 'price', 'unit price', 'description', 'qty', 'item')) or \
        any(re.search(r'\(\d+\)$', str(h or '')) and re.search(r'unit|price|desc', str(h or ''), re.I) for h in headers)
    for n, cells in rows:
        cell = lambda key: (str(cells[cols[key]]).strip() if cols[key] is not None and cols[key] < len(cells)
                            and cells[cols[key]] not in (None,) else '')
        name = re.sub(r'^(?:ea|each|ft|lf|sf|pc|pcs)\.?\s+(?=[A-Za-z0-9#"])', '', cell('name'), flags=re.I) \
            if re.match(r'^(?:ea|each|ft|lf|sf|pc|pcs)\.?\s+[A-Za-z0-9#"]', cell('name') or '', re.I) else cell('name')
        lead_unit = re.match(r'^(ea|each|ft|lf|sf|pc|pcs)\.?\s+', cell('name') or '', re.I)
        if cols.get('size') is not None and cols['size'] != cols['name'] and cell('size') and cell('size').lower() not in name.lower():
            name = f"{name} {cell('size')}".strip()     # "Vinyl Single Hung Window | 3040": the size is part of the item
        if re.search(r'\bpage\s*$', name, re.I) and re.match(r'^\s*\d+(\s*of\s*\d+)?\s*$', cell('price')):
            continue    # a repeated page header ("PRICE LIST - page 2")
        if not name or _NOT_ITEM.match(name) or not re.search(r'[A-Za-z]{2}', name) or re.search(r'\d\s*%', name):
            continue    # a markup line ("Overhead 10%") is not an item
        if re.search(r'/\s*h(?:ou)?r\b', cell('price'), re.I):
            continue    # "$68.50/hr": an hourly rate (labor_rates)
        price_text = cell('price')
        price = money(price_text)
        if price is None or price < 0:
            continue    # a credit, or a size in brackets that slid into the price column ("(87.5 SF bag)"): not a price
        unit_text = cell('unit') or (lead_unit.group(1) if lead_unit and not head_per else '')
        if head_per and units.read_unit(unit_text)[1] == 1:
            # the column says per hundred: a unit written as FT or EA is the unit of one; the price is per C of it
            unit_text = head_per
        if not unit_text:
            # a right-aligned unit that slid into the price column ("SHT 14.85", "14.85 SHT")
            m = re.match(r'^\s*([A-Za-z][A-Za-z.]{0,5})\s+\$?\s*[\d(]', price_text) or \
                re.search(r'[\d)]\s+([A-Za-z][A-Za-z.]{0,5})\s*$', price_text)
            if m and units.known_unit(m.group(1)):
                unit_text = m.group(1)
        m = re.search(r'(?:/|\bper\s+)\s*([A-Za-z]{1,4})\s*$', price_text)
        if m:
            unit_text = m.group(1) if not unit_text or units.read_unit(m.group(1))[1] > 1 else unit_text
        per, unit, note = units.per_one(price, unit_text, name)
        qty = _number(cell('qty'))
        amount = money(cell('amount')) if cols['amount'] is not None else None
        item = {'row': n, 'name': name, 'code': cell('code'), 'unit': unit or '', 'unit_cost': round(per, 6),
                'qty': qty, 'amount': amount, 'price_text': price_text, 'unit_text': unit_text, 'note': note,
                'uncertain': bool((flags.get(n) or {}).get('uncertain'))}
        check_math(item, price)
        if side_by_side:
            item['two_lists'] = True
        out.append(item)
    return out


def _close(a, b) -> bool:
    return abs(a - b) <= max(0.02, 0.005 * abs(b))


def check_math(item: dict, price: float) -> dict:
    """Quantity x unit price against the line's own total: the strongest check a document gives. Sets item['math'] to
    'ok' (they agree), 'fixed' (they agree once the price is read per hundred or per thousand, or not divided after
    all), or 'mismatch' (they disagree: the row needs a look). Nothing is set when the line has no quantity or total."""
    qty, amount = item.get('qty'), item.get('amount')
    if not qty or amount in (None, 0) or price in (None, 0):
        return item
    per = item['unit_cost']
    if _close(qty * per, amount):
        item['math'] = 'ok'
        return item
    for divisor, words in ((100, 'per hundred'), (1000, 'per thousand')):
        if _close(qty * price / divisor, amount):
            if abs(per - price / divisor) > 1e-9:
                item['unit_cost'] = round(price / divisor, 6)
                if item['unit'] in ('', 'ea') and units.LINEAR_GOODS.search(item['name']) and not units.COUNTED_GOODS.search(item['name']):
                    item['unit'] = 'lf'
                item['note'] = f'Quantity x price matches the line total only {words}: read as {units.money(item["unit_cost"])} each'
            item['math'] = 'fixed' if abs(per - price / divisor) > 1e-9 else 'ok'
            return item
    written_divisor = units.read_unit(item.get('unit_text') or '')[1]
    if written_divisor > 1 and _close(qty * price, amount) and _close(per * written_divisor, price):
        # "12 C at 285.00/C = 3,420.00": the quantity is counted in hundreds, so the price per one stays divided
        item['math'] = 'ok'
        item['note'] = (item.get('note') or '') + ' (quantity counted per ' + ('hundred' if written_divisor == 100 else 'thousand') + ')'
        return item
    if abs(per - price) > 1e-9 and _close(qty * price, amount):
        item['unit_cost'] = round(price, 6)
        item['note'] = 'Quantity x price matches the line total as written, so the price is per one'
        item['math'] = 'fixed'
        return item
    item['math'] = 'mismatch'
    return item


# ── prose ────────────────────────────────────────────────────────────────────────────────────────────────────────
_PROSE = re.compile(r'^\s*(?:[-•*·\d.)]+\s*)?(?P<name>[A-Za-z][^:$]{2,90}?)\s*[:\-–]\s*\$\s*(?P<price>\d[\d,]*(?:\.\d{1,4})?)\s*'
                    r'(?:/|per\s+|\s)?\s*(?P<unit>[A-Za-z]{1,6}\.?)?\s*$', re.I)
_LINE_PRICE = re.compile(r'^\s*(?:\d{1,3}[.)]?\s+)?(?P<name>[A-Za-z][^$]{3,90}?)\s+(?P<qty>\d[\d,]*(?:\.\d+)?)\s+(?P<unit>[A-Za-z]{1,5})\.?\s+'
                         r'\$?\s*(?P<price>\d[\d,]*\.\d{2})(?:\s+\$?\s*(?P<amount>\d[\d,]*\.\d{2}))?\s*$')


_AT_PRICE = re.compile(r'^\s*(?:[-•*·]\s*)?(?P<name>[A-Za-z][^$@]{2,90}?)[,:]?\s+(?P<qty>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>[A-Za-z]{1,5})\.?,?\s*'
                       r'(?:@|at|,)\s*\$\s*(?P<price>\d[\d,]*(?:\.\d{1,4})?)\s*(?:/\s*|per\s+)?(?P<unit2>[A-Za-z]{1,5}\b)?\.?\s*'
                       r'(?:each)?\s*(?:=\s*\$\s*(?P<amount>\d[\d,]*(?:\.\d{2})?))?\s*$', re.I)


_BOOK_HEAD = re.compile(r'\b(?:list\s+price|net\s+price|price\s+each|unit\s+price|price)\b', re.I)
_SIZE_TOKEN = re.compile(r'^\d+(?:[-\s]?\d+/\d+|/\d+|\.\d+)?(?:"|”|in\.?|mm)$|^\d+/\d+(?:"|”)$', re.I)


def price_book_items(lines) -> list[dict]:
    """A manufacturer's or distributor's price book: under a header naming a price column ("MODEL  ORDERING CODE  SIZE
    QTY PER CARTON  WEIGHT  LIST PRICE (EACH)"), each line is a model, codes, a size and numbers, ending in the price.
    The name is the model and its size; the unit is the header's "(EACH)" or each."""
    out, header_unit, under = [], 'ea', 0
    for n, raw in enumerate(lines, 1):
        text = str(raw.get('text') if isinstance(raw, dict) else raw).strip()
        words = text.split()
        if _BOOK_HEAD.search(text) and len(re.findall(r'\d[\d,]*\.\d{2}', text)) == 0 and len(words) >= 3:
            under = 60                                   # a header: the next lines are priced rows
            hu = re.search(r'\((each|ea|per\s+\w+|ft|lf|c|m)\)', text, re.I)
            header_unit = (hu.group(1) if hu else header_unit) or 'ea'
            continue
        if not under:
            continue
        under -= 1
        m = re.search(r'\$?\s?(\d{1,3}(?:,\d{3})*\.\d{2})\s*$', text)
        if not m:
            continue
        under = 60
        head = text[:m.start()].split()
        if len(head) < 2:
            continue
        # tokens after the model: codes (5+ digits), dashes, a size, small counts and weights
        name_tokens, size, i = [], '', 0
        while i < len(head) and not re.fullmatch(r'\d{5,}|[–—-]', head[i]) and not _SIZE_TOKEN.match(head[i]):
            name_tokens.append(head[i])
            i += 1
        codes = [t for t in head[i:] if re.fullmatch(r'\d{5,}', t)]
        sizes = [t for t in head[i:] if _SIZE_TOKEN.match(t)]
        if sizes:
            size = sizes[0]
        name = ' '.join(name_tokens).strip(' -–')
        if not re.search(r'[A-Za-z]{2}', name) or len(name) > 120 or not (codes or sizes):
            continue
        name = (name + ' ' + size).strip() if size and size not in name else name
        per, unit, note = units.per_one(float(m.group(1).replace(',', '')), header_unit, name)
        out.append({'row': n, 'name': name, 'code': codes[0] if codes else '', 'unit': unit or 'ea', 'unit_cost': round(per, 6),
                    'qty': None, 'amount': None, 'price_text': m.group(1), 'unit_text': header_unit, 'note': note,
                    'list_price': True, 'uncertain': bool(isinstance(raw, dict) and raw.get('uncertain'))})
    return out


_DISC = re.compile(r'\$\s?(\d[\d,]*\.\d{2})\s+(\d{1,2}(?:\.\d{1,2})?)\s?%\s+\$\s?(\d[\d,]*\.\d{2})')


def discount_items(lines) -> list[dict]:
    """Contract price sheets that print list, discount and net on each line ("... SY $25.48 34.34% $16.73"): the net
    price, proven by list x (1 - discount) = net."""
    out = []
    for n, raw in enumerate(lines, 1):
        text = str(raw.get('text') if isinstance(raw, dict) else raw).strip()
        m = _DISC.search(text)
        if not m:
            continue
        lst, pct, net = float(m.group(1).replace(',', '')), float(m.group(2)), float(m.group(3).replace(',', ''))
        if not lst or abs(lst * (1 - pct / 100) - net) > max(0.02, 0.006 * net):
            continue
        after, before = text[m.end():].split(), text[:m.start()].split()
        # the unit is printed right after the net price or right before the list price ("CF" earlier is a backing code)
        unit_text = next((t for t in after[:1] if t.lower().rstrip('.') in TAB_UNITS), '') or \
            (before[-1] if before and before[-1].lower().rstrip('.') in TAB_UNITS else '')
        words = before[:-1] if unit_text and before and before[-1] == unit_text else before
        code = words[0] if words and re.search(r'\d', words[0]) and len(words[0]) <= 12 else ''
        name = ' '.join(words[1:] if code else words).strip()
        if not re.search(r'[A-Za-z]{3}', name):
            continue
        per, unit, note = units.per_one(net, unit_text or 'ea', name)
        out.append({'row': n, 'name': name, 'code': code, 'unit': unit or 'ea', 'unit_cost': round(per, 6), 'qty': None,
                    'amount': None, 'price_text': m.group(3), 'unit_text': unit_text, 'math': 'ok',
                    'note': f'net of {pct:g}% off list {money_text(lst)}', 'uncertain': bool(isinstance(raw, dict) and raw.get('uncertain'))})
    return out


_NUMTOK = re.compile(r'^\(?-?\$?-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\)?$')


def math_lines(lines) -> list[dict]:
    """Unruled quote and invoice lines whose own arithmetic proves the price: "<description> [unit] <qty> <price>
    <total>" or "<description> <price> <qty> <total>", qty x price = total."""
    out = []
    for n, raw in enumerate(lines, 1):
        text = re.sub(r'\$\s+(?=\d)', '$', str(raw.get('text') if isinstance(raw, dict) else raw).strip())
        toks = text.split()
        tail = []
        while toks and _NUMTOK.match(toks[-1]) and len(tail) < 4:
            tail.insert(0, toks.pop())
        if len(tail) < 3 or not toks:
            continue
        vals = [_tab_number(t) for t in tail[-3:]]
        if any(v is None for v in vals):
            continue
        a, b, total = vals
        dollars = [t.startswith('$') or t.startswith('($') for t in tail[-3:]]
        if abs(a * b - total) > max(0.02, 0.005 * abs(total)) or not total:
            continue
        # which one is the price: the one written with $ or with cents; the other is the quantity
        if dollars[0] and not dollars[1]:
            price, qty = a, b
        elif dollars[1] and not dollars[0]:
            price, qty = b, a
        elif '.' in tail[-2] and '.' not in tail[-3]:
            price, qty = b, a
        elif '.' in tail[-3] and '.' not in tail[-2]:
            price, qty = a, b
        else:
            price, qty = b, a
        unit_text = ''
        if toks and (toks[-1].lower().rstrip('.') in TAB_UNITS):
            unit_text = toks.pop()
        code = ''
        if len(toks) > 2 and re.fullmatch(r'[A-Z0-9][A-Z0-9./-]{2,}', toks[0]) and re.search(r'\d', toks[0]):
            code = toks.pop(0)
        name = ' '.join(toks).strip(' -–:')
        if not re.search(r'[A-Za-z]{3}', name) or len(name) > 160 or re.match(r'^(?:sub\s*-?total|total|tax|balance|invoice)', name, re.I):
            continue
        per, unit, note = units.per_one(price, unit_text or 'ea', name)
        if unit in ('ls',):
            continue
        out.append({'row': n, 'name': name, 'code': code, 'unit': unit or 'ea', 'unit_cost': round(per, 6), 'qty': qty,
                    'amount': total, 'price_text': str(price), 'unit_text': unit_text, 'math': 'ok', 'note': note,
                    'no_unit_written': not unit_text, 'uncertain': bool(isinstance(raw, dict) and raw.get('uncertain'))})
    return out


def parts_lines(lines) -> list[dict]:
    """Estimate lines priced in parts after a header naming them ("Quantity  Unit  Labor  Material  Equipment  Extended"):
    "<code> <description> <qty> <unit> $L $M $E $ext", proven by qty x (L + M + E) = ext. One item per part."""
    order, out = None, []
    for n, raw in enumerate(lines, 1):
        text = re.sub(r'\$\s+(?=\d)', '$', str(raw.get('text') if isinstance(raw, dict) else raw).strip())
        low = text.lower()
        if re.search(r'\blabor\b', low) and re.search(r'\bmaterials?\b', low) and not re.search(r'\d[\d,]*\.\d{2}', low):
            found = sorted((low.find(w), k) for w, k in (('labor', 'labor'), ('material', 'material'), ('equipment', 'equipment'),
                                                         ('equip', 'equipment'), ('subcontract', 'subcontract')) if low.find(w) >= 0)
            seen_k = []
            for _, k in found:
                if k not in seen_k:
                    seen_k.append(k)
            order = seen_k
            continue
        if not order:
            continue
        toks = text.split()
        tail = []
        while toks and _NUMTOK.match(toks[-1]) and len(tail) < len(order) + 1:
            tail.insert(0, toks.pop())
        if len(tail) != len(order) + 1 or len(toks) < 3:
            continue
        unit_text = toks.pop()
        qty = _tab_number(toks.pop()) if toks and _NUMTOK.match(toks[-1]) else None
        vals = [_tab_number(t) for t in tail]
        if qty is None or not qty or any(v is None for v in vals):
            continue
        parts, ext = vals[:-1], vals[-1]
        if abs(qty * sum(parts) - ext) > max(0.05, 0.005 * abs(ext)):
            continue
        code = toks.pop(0) if toks and re.fullmatch(r'[\dA-Z][\dA-Z.\-]{3,}', toks[0]) and re.search(r'\d', toks[0]) else ''
        name = ' '.join(toks).strip(' -,')
        if not re.search(r'[A-Za-z]{3}', name):
            continue
        priced = [(k, v) for k, v in zip(order, parts) if v]
        if not priced and ext:
            priced = [('subcontract', ext / qty)]
        for cat, v in priced:
            per, unit, note = units.per_one(v, unit_text, name)
            out.append({'row': n, 'name': name, 'code': code, 'unit': unit or unit_text.lower(), 'unit_cost': round(per, 6),
                        'qty': qty, 'amount': None, 'price_text': str(v), 'unit_text': unit_text, 'math': 'ok', 'note': note,
                        'category': cat, 'uncertain': bool(isinstance(raw, dict) and raw.get('uncertain'))})
    return out


def money_text(v):
    return f'${v:,.2f}'


def prose_items(lines) -> list[dict]:
    """Unit prices written as sentences or as unruled lines:
    "Additional VAV box (single duct, DDC): $1,850.00 EA", "Install LVT 20mil plank 3,200 SF $6.35"."""
    out = []
    for n, raw in enumerate(lines, 1):
        text = str(raw.get('text') if isinstance(raw, dict) else raw)
        if re.search(r'\b(add|deduct)\b\s*\$', text, re.I) or re.search(r'/\s*h(?:ou)?r\b', text, re.I):
            continue    # alternates are job money; hourly rates are labor (labor_rates)
        at = _AT_PRICE.match(text)
        if at:
            name = at.group('name').strip(' ,:-–')
            name = re.sub(r'^(?:furnish and install|f\s*&\s*i|supply and install)\s+', '', name, flags=re.I)
            name = name[0].upper() + name[1:] if name else name
            unit_text = (at.group('unit2') or at.group('unit') or '').strip('.')
            price = float(at.group('price').replace(',', ''))
            qty = float(at.group('qty').replace(',', ''))
            per, unit, note = units.per_one(price, unit_text, name)
            if unit and unit != 'ls' and re.search(r'[A-Za-z]{3}', name):
                item = {'row': n, 'name': name, 'code': '', 'unit': unit, 'unit_cost': round(per, 6), 'qty': qty,
                        'amount': float(at.group('amount').replace(',', '')) if at.group('amount') else None,
                        'price_text': at.group('price'), 'unit_text': unit_text, 'note': note,
                        'uncertain': bool(isinstance(raw, dict) and raw.get('uncertain'))}
                if item['amount']:
                    check_math(item, price)
                out.append(item)
            continue
        m = _PROSE.match(text)
        qty = None
        if m:
            unit_text = (m.group('unit') or '').strip('.')
            if unit_text.lower() in ('ls', 'lump', 'lot') or not unit_text:
                continue
        else:
            m = _LINE_PRICE.match(text)
            if not m:
                continue
            unit_text = m.group('unit')
            qty = float(m.group('qty').replace(',', ''))
        name = re.sub(r'^(?:additional|add\'?l|each additional)\s+', '', m.group('name').strip(' -–:'), flags=re.I)
        name = re.sub(r'^(?:ea|each|ft|lf|sf|pc|pcs)\.?\s+(?=[A-Za-z0-9#"])', '', name, flags=re.I)
        name = re.sub(r'^(?:unit\s+)?price\s+(?:per\s+\w+\s+)?for\s+', '', name, flags=re.I)
        name = name[0].upper() + name[1:] if name else name
        price = float(m.group('price').replace(',', ''))
        per, unit, note = units.per_one(price, unit_text, name)
        if not unit or unit in ('ls',):
            continue
        out.append({'row': n, 'name': name, 'code': '', 'unit': unit, 'unit_cost': round(per, 6), 'qty': qty,
                    'amount': None, 'price_text': m.group('price'), 'unit_text': unit_text, 'note': note,
                    'uncertain': bool(isinstance(raw, dict) and raw.get('uncertain'))})
    return out


_RATE = re.compile(r'(?P<name>[A-Za-z][A-Za-z .&/\'-]{2,40}?)\s*(?:[:\-–]|at|@)?\s*\$\s*(?P<rate>\d{2,3}(?:\.\d{1,2})?)\s*'
                   r'(?:/|per\s+|an?\s+)\s*(?:hr|hour|mh|man[- ]hour)\b', re.I)


# a rate table line with no dollar sign: "Roofer labor HR 87.89", "Finisher labor  HR  52.50", "Welder (OT) hour 96.57"
_RATE_LINE = re.compile(r'^\s*(?P<name>[A-Za-z][A-Za-z .&/()\'-]{2,40}?)\s+(?:labou?r\s+)?(?:hr|hrs|hour|per hour|/hr|mh)\.?\s+'
                        r'\$?\s*(?P<rate>\d{2,3}(?:\.\d{1,2})?)\s*$', re.I)


def labor_rates(lines) -> list[dict]:
    """Hourly rates a bid states for time and material or change orders."""
    out, seen = [], set()
    for raw in lines:
        text = str(raw.get('text') if isinstance(raw, dict) else raw)
        m = _RATE_LINE.match(text)
        if m and not re.search(r'rental|pump|truck|excavator|loader|crane|lift|machine|equipment', m.group('name'), re.I):
            name = re.sub(r'\s+labou?r$', '', m.group('name').strip(' -–:;,'), flags=re.I)
            if name.lower() not in seen and len(name) >= 3:
                seen.add(name.lower())
                out.append({'name': name[0].upper() + name[1:], 'rate': float(m.group('rate')), 'evidence': text.strip()[:200]})
                continue
        for m in _RATE.finditer(text):
            name = re.sub(r'^(?:time and material rates|t\s*&\s*m rates|rates|labor rates?)\s*:?\s*', '', m.group('name').strip(' -–:;,'), flags=re.I)
            name = re.sub(r'^(and|;|,)\s+', '', name).strip()
            if not name or name.lower() in seen or len(name) < 3:
                continue
            seen.add(name.lower())
            out.append({'name': name[0].upper() + name[1:], 'rate': float(m.group('rate')), 'evidence': text.strip()[:200]})
    return out


def table_labor_rates(headers, rows) -> list[dict]:
    """A printed rate table inside a bid ("Classification | Rate" with "$68.50/hr" cells)."""
    out = []
    for _, cells in rows:
        texts = [str(c or '').strip() for c in cells]
        rate_cells = [t for t in texts if re.search(r'\$?\s*\d{2,3}(?:\.\d{1,2})?\s*/\s*(?:hr|hour)\b', t, re.I)]
        if len(rate_cells) != 1:
            continue
        names = [t for t in texts if t and t not in rate_cells and re.search(r'[A-Za-z]{3}', t) and not re.search(r'\d', t)]
        if names:
            out.append({'name': names[0], 'rate': money(rate_cells[0]), 'evidence': ' '.join(t for t in texts if t)[:200]})
    return out


# ── markups ──────────────────────────────────────────────────────────────────────────────────────────────────────
MARKUP_KEYS = (
    ('overhead_profit', 'Overhead and profit', r'(?:overhead\s*(?:and|&)\s*profit|o\s*&\s*p|oh\s*&\s*p|ohp)'),
    ('overhead', 'Overhead', r'(?:overhead|o/?h\b|ovhd|g&a|general and admin)'),
    ('profit', 'Profit', r'(?:profit|prof\b|fee\b|margin)'),
    ('bond', 'Bond', r'(?:bond|p&p bond|performance bond)'),
    ('contingency', 'Contingency', r'(?:contingency)'),
    ('tax', 'Sales tax', r'(?:sales tax|tax)'),
    ('insurance', 'Insurance', r'(?:insurance|liability ins)'),
)
_PCT = r'(\d{1,2}(?:\.\d{1,2})?)\s*%'


def markups(lines) -> list[dict]:
    """[{key, label, value, evidence, basis}] for overhead, profit, bond, contingency, tax and insurance, read from
    "Overhead 10%", "Profit .... 8%", "15% overhead and profit", "Sales tax 7% on material". "not included" is skipped."""
    found = {}
    for raw in lines:
        text = str(raw.get('text') if isinstance(raw, dict) else raw)
        low = text.lower()
        if re.search(r'not\s+incl|n\.?\s*i\.?\s*c\b|excluded|by others|no\s*\.?\s*n?cluded', low):
            continue
        for key, label, rx in MARKUP_KEYS:
            if key in found:
                continue
            m = re.search(rx + r'[^%\n]{0,40}?' + _PCT, low) or re.search(_PCT + r'\s*(?:for\s+)?' + rx, low)
            if not m:
                continue
            if key == 'overhead' and re.search(MARKUP_KEYS[0][2], low):
                continue
            if key == 'profit' and re.search(MARKUP_KEYS[0][2], low):
                continue
            if key == 'tax' and re.search(r'\b(?:included|includes)\b', low) and not re.search(_PCT, low):
                continue
            value = float(m.group(1))
            if not 0 < value <= 50:
                continue
            basis = 'material' if key == 'tax' and 'material' in low else ''
            found[key] = {'key': key, 'label': label, 'value': value, 'evidence': text.strip()[:200], 'basis': basis,
                          'included': bool(re.search(r'\binclud(?:ed|es)?\b|\bbuilt in\b|\bcarried in\b', low))}
    return list(found.values())


# ── sections ─────────────────────────────────────────────────────────────────────────────────────────────────────
HEADINGS = {
    'inclusions': r'inclusions?|included|our price includes|scope includes|we include',
    'exclusions': r'exclusions?|excluded|not included|our price excludes|we exclude|clarifications and exclusions',
    'qualifications': r'qualifications?|clarifications?|assumptions?|notes?|conditions',
    'terms': r'terms(?: and conditions)?|payment terms|terms & conditions|warranty',
}
OUTLINE_WORDS = r'introduction|scope(?: of work)?|base bid|bid summary|summary|pricing|price|unit prices?|unit price schedule|' \
                r'labor rates?.*|alternates?|inclusions?|exclusions?|qualifications?|clarifications?|terms(?: and conditions)?|' \
                r'acceptance|schedule|markups|warranty|signature|project|allowances?'


def _heading(text: str) -> str:
    t = re.sub(r'^[\s\d.)]+', '', text.strip().lower()).strip(' :.-–')
    for key, rx in HEADINGS.items():
        if re.fullmatch(rx, t):
            return key
    return ''


def sections(lines) -> dict:
    """Inclusions, exclusions, qualifications and terms as lists of plain sentences, the proposal's section order
    (outline) and days valid. A bullet or numbered line under a heading is one entry; a line that names this job's
    prices, quantities, plan sheets or dates stays out (it is not company wording)."""
    out = {'inclusions': [], 'exclusions': [], 'qualifications': [], 'terms': [], 'outline': []}
    current = ''
    for raw in lines:
        text = str(raw.get('text') if isinstance(raw, dict) else raw).strip()
        if not text:
            continue
        inline = re.match(r'^\s*(exclusions?|excludes|not included|inclusions?|includes|qualifications?|clarifications?|terms?(?: and conditions)?)'
                          r'\s*:\s*(.{4,})$', text, re.I)
        if inline:
            word = inline.group(1).lower()
            key = ('exclusions' if word.startswith(('excl', 'not')) else 'inclusions' if word.startswith('incl') else
                   'terms' if word.startswith('term') else 'qualifications')
            body = inline.group(2).strip()
            parts = [body] if key == 'terms' else [p.strip(' .') for p in re.split(r'[;,]\s*(?![^()]*\))', body) if p.strip(' .')]
            for part in parts:
                if len(part) >= 3 and part not in out[key] and not re.search(r'\$\s*\d', part):
                    out[key].append(part[0].upper() + part[1:])
            current = key
            continue
        key = _heading(text)
        bare = re.sub(r'^[\s\d.)]+', '', text).strip(' :.-–')
        if len(bare) <= 40 and re.fullmatch(OUTLINE_WORDS, bare.lower()) and bare not in out['outline']:
            out['outline'].append(bare[0].upper() + bare[1:].lower() if bare.isupper() else bare)
        if key:
            current = key
            continue
        if re.fullmatch(OUTLINE_WORDS, bare.lower()) or re.match(r'^page \d', bare.lower()):
            current = ''
            continue
        if not current:
            continue
        if re.search(r'accepted by|signature|sincerely|respectfully', text, re.I):
            current = ''
            continue
        entry = re.sub(r'^\s*(?:[-•*·▪●]|\d{1,2}[.)])\s*', '', text).strip()
        if len(entry) < 4:
            continue
        if current != 'terms' and re.search(r'\$\s*\d|\b\d{1,3}(?:,\d{3})+\b|\bsheet\s+[a-z]-?\d|\b[a-z]-\d{3}\b|addend', entry, re.I):
            continue
        if current == 'terms':
            for sentence in re.split(r'(?<=\.)\s+', entry):
                if sentence.strip():
                    out['terms'].append(sentence.strip())
        else:
            out[current].append(entry.rstrip(';'))
    return out


# ── QuickBooks purchases report ──────────────────────────────────────────────────────────────────────────────────
def qb_purchases(headers, rows) -> list[dict]:
    """"Purchases by Vendor Detail": a vendor's name on its own row, then its lines (Date, Transaction Type, Num,
    Product/Service, Memo/Description, Qty, Rate, Amount), then "Total for <vendor>"."""
    low = [str(h or '').strip().lower() for h in headers]
    def find(*names):
        for name in names:
            if name in low:
                return low.index(name)
        return None
    c = {'date': find('date', 'transaction date'), 'type': find('transaction type', 'type'), 'num': find('num', 'no.', 'ref no.'),
         'item': find('product/service', 'product/service full name', 'item', 'product'),
         'memo': find('memo/description', 'memo', 'description'), 'qty': find('qty', 'quantity'),
         'rate': find('rate', 'cost', 'unit price', 'sales price'), 'amount': find('amount'), 'vendor': find('vendor', 'name', 'supplier')}
    out, vendor = [], ''
    for n, cells in rows:
        texts = [str(x if x is not None else '').strip() for x in cells]
        filled = [t for t in texts if t]
        if not filled:
            continue
        if len(filled) == 1 and not re.match(r'^total', filled[0], re.I) and not money(filled[0]):
            vendor = filled[0]
            continue
        if re.match(r'^total', filled[0], re.I):
            continue
        get = lambda k: texts[c[k]] if c[k] is not None and c[k] < len(texts) else ''
        item = get('item') or get('memo')
        rate = money(get('rate'))
        if not item or rate is None:
            continue
        qty = _number(get('qty'))
        name = item.split(':')[-1].strip() if ':' in item else item
        memo = get('memo')
        code = ''
        if memo and re.fullmatch(r'[A-Z0-9][A-Z0-9._/-]{1,24}', name) and re.search(r'\d', name) and re.search(r'[A-Za-z]{3}', memo):
            code, name = name, memo      # "EMT-075" is the SKU; the memo names the product
        out.append({'row': n, 'name': name, 'code': code, 'memo': memo, 'vendor': get('vendor') or vendor,
                    'date': parse_date(get('date')) or (get('date') if re.match(r'\d{4}-\d{2}-\d{2}', get('date')) else ''),
                    'ref': get('num'), 'type': get('type'), 'qty': qty, 'unit_price': rate, 'amount': money(get('amount')),
                    'credit': (qty is not None and qty < 0) or 'credit' in get('type').lower()})
    return out


def today() -> str:
    return date.today().isoformat()


def short_date(iso: str) -> str:
    """"Nov 9" (this year) or "Nov 9, 2025"."""
    try:
        d = datetime.strptime(iso[:10], '%Y-%m-%d').date()
    except (ValueError, TypeError):
        return ''
    text = d.strftime('%b ') + str(d.day)
    return text if d.year == date.today().year else f'{text}, {d.year}'


# ── bid tabulations ──────────────────────────────────────────────────────────────────────────────────────────────
BID_TAB_WORDS = re.compile(r'bid\s*tab|tabulation|abstract of (?:bids|proposals)|bid results|unit bid|bid comparison|'
                           r'low bidder|apparent low|bidder\s*[1-9#]|engineer\'?s?\s+estimate|as[- ]read|bid opening|'
                           r'average unit price|weighted average|item price history', re.I)
TAB_UNITS = {'ls', 'lump', 'lsum', 'ea', 'each', 'ea.', 'sy', 'sqyd', 'sq yd', 's.y.', 'sf', 'sqft', 's.f.', 'lf', 'lnft', 'l.f.',
             'ft', 'cy', 'cuyd', 'c.y.', 'cf', 'ton', 'tons', 'tn', 'lb', 'lbs', 'gal', 'mgal', 'acre', 'ac', 'hr', 'hour',
             'day', 'mo', 'mile', 'mi', 'sta', 'station', 'fa', 'unit', 'units', 'm', 'm2', 'm3', 'kg', 'l', 'ea-dy', 'sq',
             'cwt', 'mbf', 'msf', 'pair', 'set', 'job', 'lot', 'week', 'wk', 'month', 'yd', 'sqm', 'lm', 'tm', 'cm', 'each.',
             'ln ft', 'lin ft', 'gross', 'dollar', 'dol', 'cs', 'tonne'}
_NUM_TOKEN = re.compile(r'^\(?-?\$?-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\)?$')


def _tab_number(token):
    t = token.strip()
    if not _NUM_TOKEN.match(t):
        return None
    neg = t.startswith('(') or t.startswith('-') or t.startswith('$-')
    try:
        value = float(re.sub(r'[^\d.]', '', t))
    except ValueError:
        return None
    return -value if neg else value


def is_bid_tab(text: str, *, strong: bool = False) -> bool:
    """A tabulation of several bidders' prices. `strong`: said in so many words near the top (a contractor's own
    proposal can mention "unit bid" or an engineer's estimate, a tabulation names itself)."""
    if strong:
        return bool(re.search(r'bid\s*tab|tabulation|abstract of (?:bids|proposals)|bid comparison|bid results|'
                              r'comparison of bids|summary of bids|a\s?verage\s*unit\s*(?:bid\s*)?prices?|unit bid prices', text[:3000], re.I))
    return len(BID_TAB_WORDS.findall(text[:8000])) >= 2 or bool(re.search(r'bid\s*tab|tabulation of bids|abstract of bids', text[:3000], re.I))


_TAB_UNIT_WORDS = [
    (r'cu(?:bic)?\.?\s*y(?:ar)?ds?\.?|cu\.?\s*yd\.?', 'CY'), (r'sq(?:uare)?\.?\s*y(?:ar)?ds?\.?|sq\.?\s*yd\.?', 'SY'),
    (r'sq(?:uare)?\.?\s*f(?:oo|ee)?t\.?|sq\.?\s*ft\.?', 'SF'), (r'(?:lineal|linear|lin\.?)\s*f(?:oo|ee)?t\.?|ln\.?\s*ft\.?', 'LF'),
    (r'vert(?:ical)?\.?\s*f(?:oo|ee)?t\.?', 'VF'), (r'cu(?:bic)?\.?\s*f(?:oo|ee)?t\.?', 'CF'), (r'lump\s*sum', 'LS'),
    (r'per\s+hour|hours?', 'HR'), (r'gallons?', 'GAL'), (r'acres?', 'ACRE'), (r'pounds?', 'LB'), (r'square\s*meters?', 'M2'),
]
_TAB_UNIT_RE = [(re.compile(r'(?<![A-Za-z])(?:' + rx + r')(?![A-Za-z])', re.I), tok) for rx, tok in _TAB_UNIT_WORDS]


def match_key(name: str) -> str:
    """A pay item's name for joining blocks of bidders; spaces are dropped because letter-spaced PDF text splits
    words differently on each page ("Rem oving Concrete", "W ater Line, Com plete")."""
    return re.sub(r'[^a-z0-9]+', '', str(name or '').lower())


def _tab_line(text: str) -> str:
    """One bid-tab line with its two-word units closed up ("Cu. Yard" -> CY) and "$ 1,200.00" -> "$1,200.00"."""
    t = re.sub(r'\$\s+(?=\d)', '$', text)
    # money split by letter spacing in the PDF: "$3,750.0 0", "$31 ,500.00", "$17, 600.00", "$25,00 0.00", "L S"
    t = re.sub(r'(\$[\d,]*\.\d)\s(\d)(?!\d)', r'\1\2', t)
    t = re.sub(r'(\$\d[\d,]*)\s+,(?=\d)', r'\1,', t)
    t = re.sub(r'(\$\d[\d,]*,)\s+(?=\d)', r'\1', t)
    t = re.sub(r'(\$\d{1,3}(?:,\d{3})*,)(\d{1,2})\s(\d{1,2})(\.\d{2})',
               lambda m: m.group(1) + m.group(2) + m.group(3) + m.group(4) if len(m.group(2) + m.group(3)) == 3 else m.group(0), t)
    t = re.sub(r'\bL\s(S|F)\b', r'L\1', t)
    t = re.sub(r'(\$[\d,]+\.)\s(\d{2})\b', r'\1\2', t)
    for rx, tok in _TAB_UNIT_RE:
        t = rx.sub(tok, t)
    return t


def _walk_prices(qty, numbers):
    """Unit prices proven by their extensions: "price, qty x price" for each bidder, with anything between (a
    "+/- estimate" column) passed over. None unless the proven prices account for nearly every number."""
    if not qty or len(numbers) < 2 or any(x is None for x in numbers):
        return None
    prices, used, i = [], 0, 0
    while i < len(numbers) - 1:
        if numbers[i] >= 0 and _close(qty * numbers[i], numbers[i + 1]) and (qty != 1 or numbers[i] == numbers[i + 1]):
            prices.append(numbers[i])
            used += 2
            i += 2
        else:
            i += 1
    skipped = len(numbers) - used
    if not prices or skipped > max(1, len(prices)):   # one +/- column per bidder at most
        return None
    return prices


def _printed_totals(texts, width, estimate_first):
    """Each bidder's total from the tab's last "TOTAL" / "Total Bid" / "Grand Total" line, when it lists one per bidder."""
    if width < 2:
        return None
    found = []
    for t in texts:
        if not re.match(r'^\s*(?:grand\s+)?total(?:\s+(?:base\s+)?bid(?:\s+amount)?)?\b(?!\s*for)', t, re.I):
            continue
        amounts = [_tab_number(x.replace(' ', '')) for x in re.findall(r'\(?-?\$?\s?[\d,]+\.\d{2}\)?', t)]
        amounts = [a for a in amounts if a is not None and a > 0]
        if estimate_first and len(amounts) in (width + 1, width + 2):
            amounts = amounts[1:]
        if len(amounts) == width + 1 and re.search(r'\ba\s?verage\b', ' '.join(texts[:60]), re.I):
            amounts = amounts[:-1]                       # an "Average" column after the bidders
        if len(amounts) == width:
            found.append(amounts)
    # a tab with alternates prints a TOTAL for the base bid and one per alternate: the base bid (or grand total) is
    # the largest; an alternate's total would name the wrong low bidder
    return max(found, key=max) if found else None


def bid_tab_items(lines) -> list[dict]:
    """Pay items of a bid tabulation, at the apparent low bidder's unit price.

    A line reads "<item no> <description> <quantity> <unit> <numbers...>" (or the unit before the quantity). The numbers
    are either one unit price per bidder, or unit price and amount pairs per bidder; pairs are recognized by quantity x
    price = amount, which also proves the price. An engineer's estimate printed before the bidders is skipped. The
    bidder is the one whose lines add up to the lowest total; when the bidders' columns cannot be lined up, the first
    bidder's price is used and the row is asked about. Lump sums stay out (they price the job, not a unit)."""
    texts = [str(l.get('text') if isinstance(l, dict) else l) for l in lines]
    header = ' '.join(t.lower() for t in texts if re.search(r'unit (?:price|cost)|bidder|eng\w*|amount|estimate|\best\.', t, re.I)
                      and len(re.findall(r'\d[\d,]*\.\d{2}', t)) < 3)[:6000]
    # "Engineer's Estimate", also when a two-line heading splits it ("BID Engineer's" over "SCHEDULE: Estimate")
    est_at = re.search(r"eng\w*'?s?\.?\s*(?:estimate|est|opinion)\b|\best\.?\s+(?:unit|cost|price)\b|"
                       r"\bengineer(?:'s|s'?)(?=\W).{0,200}?\b(?:estimate|opinion of (?:probable )?cost)\b", header)
    bidder_at = re.search(r'bidder\s*#?\s*1\b|\b1\.\s+[a-z]|low bidder|apparent low', header)
    estimate_first = bool(est_at) and (bidder_at is None or est_at.start() < bidder_at.start())
    found, by_key, block, last_code = [], {}, 0, None
    # a price history ("average unit price", "# of bids  average  high bid  low bid"), not one letting's bidders
    top = ' '.join(texts[:40])
    averages = bool(re.search(r'(?<!of )a\s?verage\s*unit\s*(?:bid\s*)?prices?\b(?!\s*(?:is|was|of))|unit bid prices|'
                              r'a\s?verage\b.{0,80}high\s*bid.{0,40}low\s*bid', top, re.I))
    for n, raw in enumerate(lines, 1):
        text = _tab_line(str(raw.get('text') if isinstance(raw, dict) else raw).strip())
        if re.search(r'\b(?:pay item|item no|item #|item\s+description)\b', text, re.I) and re.search(r'unit|desc', text, re.I):
            pass
        if re.match(r'^\s*\d\.\s+[A-Z]', text) and not re.search(r'\d[\d,]*\.\d{2}\s*$', text):
            block += 1      # "4. J A MCDONALD INC. 5. S. D. IRELAND BROTHERS": the next block of bidders starts
        tokens = text.split()
        if len(tokens) < 4:
            continue
        unit_at = None
        for i in range(len(tokens) - 1, 0, -1):
            if tokens[i].lower().rstrip('.') in TAB_UNITS or tokens[i].lower() in TAB_UNITS or tokens[i] in ('VF',):
                if all(_tab_number(t) is not None for t in tokens[i + 1:]) and len(tokens[i + 1:]) >= 1:
                    unit_at = i
                    break
        if unit_at is None:
            # "<item> <qty> <unit> <description> <prices...>" (the unit before the description)
            if len(tokens) < 6 or _tab_number(tokens[1]) is None or not (
                    tokens[2].lower().rstrip('.') in TAB_UNITS or tokens[2].lower() in TAB_UNITS):
                continue
            tail = len(tokens)
            while tail > 3 and _tab_number(tokens[tail - 1]) is not None:
                tail -= 1
            if tail == len(tokens) or tail <= 3:
                continue
            tokens = [tokens[0]] + tokens[3:tail] + [tokens[1], tokens[2]] + tokens[tail:]
            unit_at = tail - 1
        numbers = [_tab_number(t) for t in tokens[unit_at + 1:]]
        qty = _tab_number(tokens[unit_at - 1])
        head = tokens[:unit_at - 1] if qty is not None else tokens[:unit_at]
        if qty is None:
            if len(numbers) >= 2:
                qty, numbers = numbers[0], numbers[1:]     # "<desc> <unit> <qty> <prices>"
            else:
                continue
        if not head:
            continue
        code = head[0] if re.fullmatch(r'[\dA-Z][\dA-Za-z.\-()]{0,16}', head[0]) and re.search(r'\d', head[0]) else ''
        rest = head[1:] if code else head
        if code and re.fullmatch(r'\d{1,3}[a-z]?', code) and rest and re.fullmatch(r'\d{4,8}[A-Z]?', rest[0]):
            code, rest = rest[0], rest[1:]       # "7a 170000 TREE REMOVAL": the line number, then the item code
        name = ' '.join(rest).strip(' -')
        if not re.search(r'[A-Za-z]{3}', name):
            continue
        unit_text = tokens[unit_at]
        unit, _ = units.read_unit(unit_text, supplier=False)
        unit = {'sqyd': 'sy', 'lnft': 'lf', 'cuyd': 'cy', 'each.': 'ea', 'lsum': 'ls', 'lump': 'ls', 'tons': 'ton', 'tn': 'ton',
                'ac': 'acre', 'sqft': 'sf', 'vf': 'lf'}.get(unit, unit)
        if not numbers or not qty:
            continue
        lump = unit in ('ls', 'lot', 'job')       # out of the Library, but in each bidder's total
        walked = _walk_prices(qty, numbers)
        pairs = walked is not None
        prices = walked if pairs else numbers
        if averages:
            # "<qty> <# bids> $avg $high $low" or "<qty> $avg $total": the first dollar amount is the average
            dollars = [_tab_number(t) for t in tokens[unit_at + 1:] if t.startswith('$') or t.startswith('($')]
            if walked:
                prices = walked[:1]
            elif dollars:
                prices = dollars[:1]
            else:
                continue
        if estimate_first and len(prices) >= 2:
            prices = prices[1:]
        key = (code or match_key(name), unit, qty)
        again = by_key.get(key)
        if again is not None and (again['block'] != block or code and again['raw'] != raw):
            # the same pay item in the next block of bidders (a page break is not always a new block)
            again['prices'] = again['prices'] + prices
            again['block'] = block
            continue
        entry = {'n': n, 'raw': raw, 'name': name, 'code': code, 'unit': unit, 'unit_text': unit_text, 'qty': qty,
                 'prices': prices, 'pairs': pairs, 'block': block, 'lump': lump}
        by_key[key] = entry
        found.append(entry)
    # the apparent low bidder: the column whose lines add up to the least, over the lines that list every bidder
    counts = Counter(len(f['prices']) for f in found)
    width = counts.most_common(1)[0][0] if counts else 0
    full = [f for f in found if len(f['prices']) == width]
    low, unsure = 0, False
    head_text = ' '.join(texts[:200])
    several = re.search(r'\b(?:two|three|four|five|six|seven|eight|nine|ten|[2-9]|1\d)\s*(?:\(\s*\d+\s*\))?\s*(?:bids|proposals)\s+were\s+'
                        r'received|number of bidders:?\s*(?:[2-9]|1\d)|no\.? of bidders:?\s*(?:[2-9]|1\d)|bidder\s*#?\s*2\b', head_text, re.I)
    if width < 2 and several and not averages:
        unsure = True     # several bidders, but we read one price per line: their columns did not line up
    printed = _printed_totals(texts, width, estimate_first)
    if printed:
        low = min(range(width), key=lambda j: printed[j])       # the tab's own TOTAL line
    elif width >= 2 and len(full) >= 2:
        totals = [sum(f['qty'] * (f['prices'][j] or 0) for f in full) for j in range(width)]
        low = min(range(width), key=lambda j: totals[j])
        # without the tab's own TOTAL row the low bidder is our sum over the lines we could read: one question decides it
        unsure = True
    out = []
    for f in found:
        if f['lump']:
            continue
        prices, raw = f['prices'], f['raw']
        if averages:
            out.append({'row': f['n'], 'name': f['name'][:200], 'code': f['code'], 'unit': f['unit'], 'unit_cost': round(prices[0], 6),
                        'qty': f['qty'], 'amount': None, 'price_text': str(prices[0]), 'unit_text': f['unit_text'],
                        'note': 'average of the bids received', 'bidders': 1, 'math': 'ok' if f['pairs'] else '',
                        'bidder_unsure': False, 'unbalanced': False, 'others_median': None,
                        'uncertain': bool(isinstance(raw, dict) and raw.get('uncertain'))})
            continue
        lined_up = len(prices) == width
        price = prices[low] if lined_up else prices[0]
        if price is None or price < 0:
            continue
        others = sorted(p for j, p in enumerate(prices) if p is not None and j != (low if lined_up else 0))
        median = others[len(others) // 2] if others else None
        out.append({'row': f['n'], 'name': f['name'][:200], 'code': f['code'], 'unit': f['unit'], 'unit_cost': round(price, 6),
                    'qty': f['qty'], 'amount': round(f['qty'] * price, 2) if f['pairs'] else None, 'price_text': str(price),
                    'unit_text': f['unit_text'], 'note': '', 'bidders': len(prices), 'math': 'ok' if f['pairs'] else '',
                    'bidder_unsure': (len(prices) > 1 and (not lined_up or width < 2)) or unsure,
                    'unbalanced': bool(median and len(others) >= 2 and price < 0.25 * median), 'others_median': median,
                    'uncertain': bool(isinstance(raw, dict) and raw.get('uncertain'))})
    return out
