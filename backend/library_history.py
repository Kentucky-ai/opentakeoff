"""The company's own assemblies, read from its old estimates: a line with a quantity of what was built ("Partition
type A ... 1,240 LF") and under it the items that went into it, each with its job quantity ("3-5/8 stud 10 ft ...
1,066 EA"). Each item's quantity divided by the assembly's is the company's own quantity per unit, the best answer
there is (better than any recipe or model), so the setup build takes it as it is.

Reading keeps every quantity line of a file in order ("lines"); which lines are assemblies is decided when the
company's items are known (``assemblies``): a heading is a line that is not one of the company's items, in a unit an
assembly is measured in, followed by two or more lines that are. No model is called.

Stored in library/history.json: {"docs": [{"file", "at", "lines": [{"name", "qty", "unit", "indent"}]}]}.
"""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path

import company_library as lib
import library_match as match
import library_qty as Q
import library_units as units

MEASURE_UNITS = {'lf': 'linear', 'sf': 'area', 'sy': 'area', 'sq': 'area', 'ea': 'count', 'each': 'count', 'cy': 'volume',
                 'opening': 'count', 'openings': 'count', 'opng': 'count', 'fixture': 'count', 'device': 'count',
                 'point': 'count', 'drop': 'count', 'head': 'count', 'stall': 'count', 'set': 'count', 'vlf': 'linear'}
_NUM = r'\(?\$?\s*-?\d[\d,]*(?:\.\d+)?\)?'
_LINE = re.compile(r'^(?P<lead>\s*)(?P<name>.*?[A-Za-z].*?)[\s.:\-–—(]+(?P<qty>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>[A-Za-z][A-Za-z./]{0,8})\)?'
                   r'(?P<rest>(?:\s*[@x]?\s*' + _NUM + r'(?:\s*/\s*[A-Za-z]{1,4})?)*)\s*$')
_SKIP = re.compile(r'\b(sub)?total\b|\bmarkup\b|\boverhead\b|\bprofit\b|\bbond\b|\btax\b|\bcontingenc|\bgrand\b', re.I)
MAX_LINES = 3000


def _path():
    return lib.root() / 'history.json'


def load() -> dict:
    data = lib._read_json(_path(), {}) if _path().exists() else {}
    data = data if isinstance(data, dict) else {}
    data.setdefault('docs', [])
    return data


def save_doc(filename: str, lines: list[dict]) -> None:
    """Keep one file's quantity lines (a file dropped again replaces its earlier copy)."""
    if not lines:
        return
    data = load()
    data['docs'] = [d for d in data['docs'] if d.get('file') != filename][-199:]
    data['docs'].append({'file': filename, 'at': lib._now(), 'lines': lines[:MAX_LINES]})
    lib.root().mkdir(parents=True, exist_ok=True)
    lib._write_json(_path(), data)


# ── reading a file's quantity lines ───────────────────────────────────────────────────────────────────────────────
def _unit(word: str) -> str:
    w = str(word or '').strip().lower().rstrip('.')
    if w in MEASURE_UNITS:
        return 'each' if w == 'each' else w
    if units.known_unit(w):
        return units.read_unit(w, supplier=False)[0] or w
    return ''


def parse_line(text: str) -> dict | None:
    """{name, qty, unit, indent} of one line "Partition type A  1,240 LF  $48.10  $59,644", or None."""
    t = str(text or '').replace('\t', '    ').rstrip()
    if not t.strip() or _SKIP.search(t):
        return None
    m = _LINE.match(t)
    if not m:
        return None
    unit = _unit(m.group('unit'))
    if not unit:
        return None
    try:
        qty = float(m.group('qty').replace(',', ''))
    except ValueError:
        return None
    name = re.sub(r'[\s.:\-–—(]+$', '', m.group('name')).strip(' |')
    code = ''
    c = re.match(r'^((?:\d{1,3}|[A-Z]\d{0,2})(?:[.\-](?:\d{1,3}|[A-Z]))*)\s+(?=\S)', name)
    if c and ('.' in c.group(1) or not re.match(r'^\d+(?:[.\-]\d+)*\s*(?:in|ft|"|\'|ga|psi|mil|x\b|#)', name[c.end():], re.I)) \
            and re.search(r'[A-Za-z]', name[c.end():]) \
            and ('.' in c.group(1) or len(c.group(1)) == 2):
        code, name = c.group(1), name[c.end():]                  # "01.3 Chairs 2-1/4": a line code, kept apart
    if qty <= 0 or len(name) < 3:
        return None
    price = None
    nums = re.findall(r'\d[\d,]*(?:\.\d+)?', m.group('rest') or '')
    if nums:
        try:
            price = float(nums[0].replace(',', ''))
        except ValueError:
            price = None
    return {'name': name[:160], 'qty': qty, 'unit': unit, 'indent': len(m.group('lead')), 'code': code, 'price': price}


def _cells_to_text(cells: list) -> str:
    out, lead = [], 0
    for n, c in enumerate(cells):
        s = '' if c is None else str(c).strip()
        if not s and not out:
            lead += 4                                   # an empty first column is an indent (an item under a heading)
            continue
        if s:
            out.append(s)
    return ' ' * lead + '    '.join(out)


def _sheet_rows(data: bytes, filename: str) -> list[list]:
    suffix = Path(filename).suffix.lower()
    if suffix in ('.csv', '.tsv', '.txt'):
        text = data.decode('utf-8-sig', errors='replace')
        return list(csv.reader(io.StringIO(text), delimiter='\t' if suffix == '.tsv' else ','))[:MAX_LINES]
    if suffix in ('.xlsx', '.xlsm'):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        rows = []
        for ws in wb.worksheets:
            for r in ws.iter_rows(values_only=True):
                cells = list(r)
                # a quantity cell and its unit cell side by side read as "1240 LF"
                rows.append([(f'{v:g}' if isinstance(v, float) else v) for v in cells])
                if len(rows) >= MAX_LINES:
                    return rows
        return rows
    return []


def lines(data: bytes, filename: str, text: str = '') -> list[dict]:
    """The quantity lines of a file, in order: from its text (PDF, Word, scans read) or its sheet rows."""
    raw = []
    try:
        rows = _sheet_rows(data, filename)
    except Exception:   # noqa: BLE001 - a sheet this cannot open has no history; the file is read as usual elsewhere
        rows = []
    for r in rows:
        raw.append(_cells_to_text(r))
    if not raw and text:
        raw = text.splitlines()[:MAX_LINES]
    if not is_estimate(filename, raw):
        return []
    out = []
    for t in raw:
        got = parse_line(t)
        if got:
            out.append(got)
        elif t.strip():
            out.append({'break': True})               # a heading-less text line ends a group of items
    # keep a file only when it has several quantity lines (an estimate, not a price list with one quantity)
    out = _trim_breaks(out)
    return out if sum(1 for x in out if not x.get('break')) >= 3 else []


_ESTIMATE = re.compile(r'\bestimate|\btake.?off|\bdetail|\brecap\b|\bbudget\b|\bbid\b|\bproposal\b|\bcost (?:breakdown|summary)|'
                       r'\bassembl|\bquantity survey|\bbreakdown\b', re.I)
_NOT_ESTIMATE = re.compile(r'\binvoice\b|\bquot(?:e|ation)\b|\bprice ?(?:list|book|sheet)\b|\bpricebook\b|\bpurchase order\b|'
                           r'\bp\.?o\.? ?#|\bpacking (?:slip|list)\b|\bstatement\b|\bitem list\b|\bremit\b|\bbill to\b|\bship to\b|'
                           r'\bsold to\b', re.I)


def is_estimate(filename: str, raw: list[str]) -> bool:
    """An old estimate or bid breakdown (not an invoice, quote or price list): said in its name or first lines."""
    head = filename + '\n' + '\n'.join(raw[:40])
    return bool(_ESTIMATE.search(head)) and not _NOT_ESTIMATE.search(head)


def _trim_breaks(seq: list[dict]) -> list[dict]:
    out = []
    for x in seq:
        if x.get('break') and (not out or out[-1].get('break')):
            continue
        out.append(x)
    return out


def norm_line(name) -> str:
    t = re.sub(r'^\s*(?:\d{1,3}|[A-Z]\d{0,2})(?:[.\-](?:\d{1,3}|[A-Z]))+\s+', '', str(name or ''))
    return re.sub(r'\s+', ' ', t).strip().lower()


def heading_names(seq: list[dict]) -> set:
    """Names of the assembly headings ("01 Partition type A ... 1,240 LF" followed by "01.1 ..."): the assembly, not a price."""
    out = set()
    for n, ln in enumerate(seq or []):
        code = str(ln.get('code') or '')
        nxt = seq[n + 1] if n + 1 < len(seq) else {}
        if code and '.' not in code and str(nxt.get('code') or '').startswith(code + '.'):
            out.add(norm_line(ln['name']))
    return out


def component_names(seq: list[dict]) -> set:
    """Names of the lines that sit under an assembly heading (coded "01.3", or indented under one)."""
    out, head_indent, in_group = set(), None, False
    for ln in seq or []:
        if ln.get('break'):
            in_group = False
            continue
        code = str(ln.get('code') or '')
        if code and '.' in code:
            out.add(norm_line(ln['name']))
        elif code:
            in_group, head_indent = True, ln.get('indent', 0)
        elif in_group and ln.get('indent', 0) > (head_indent or 0):
            out.add(norm_line(ln['name']))
    return out


# ── the company's assemblies in those lines ───────────────────────────────────────────────────────────────────────
_LABOR = re.compile(r'^\s*labou?r\b|\blabor\s*[-–:]|\b(?:journeyman|foreman|apprentice|helper|crew)\b', re.I)


_KIND_WORDS = {'connector', 'coupling', 'strap', 'elbow', 'tee', 'fitting', 'adapter', 'bushing', 'nipple', 'union', 'cap', 'plug',
               'reducer', 'hanger', 'clamp', 'bracket', 'anchor', 'screw', 'nail', 'clip', 'box', 'ring', 'plate', 'cover',
               'sealant', 'primer', 'adhesive', 'tape', 'valve', 'gasket', 'flange', 'sleeve', 'escutcheon', 'trim', 'kit'}
_DOC_NAMES: dict = {}


_STOP = {'the', 'and', 'with', 'per', 'for', 'each', 'ea', 'box', 'bx', 'pail', 'pails', 'roll', 'rl', 'bag', 'bg', 'ctn', 'ctns',
         'carton', 'cartons', 'case', 'pc', 'pcs', 'lf', 'sf', 'msf', 'gal', 'lb', 'ft'}


def _tokens(name) -> set:
    t = match.normalize(re.sub(r"(\d)\s*(?:'|ft\b)", r'\1ft', str(name or '')))
    return {w for w in t.split() if w not in _STOP and (len(w) >= 3 or re.search(r'\d', w))}


def _from_doc(item: dict, doc: str) -> bool:
    """An item made from one of this estimate's own lines (its name is the line's short name)."""
    return bool(doc) and str(item.get('name') or '').strip().lower() in _DOC_NAMES.get(doc, set())


def _item_for(line, items: list[dict], used=(), doc: str = ''):
    """The company's item an estimate line is (names in estimates are short: "3/4 EMT (C)", "20A dup rcpt"): the name
    match, helped by the line's own unit price against the item's price in the same unit (a 3/4 EMT at $64/C is the
    EMT, not the connector at $54/C)."""
    name = line['name'] if isinstance(line, dict) else str(line)
    if _LABOR.search(name):
        return None
    best = None
    for it in items:
        if it['id'] in used:
            continue
        s = match.score(name, it['_name'])[0]
        mine = _tokens(name)
        if mine:
            s = max(s, 0.6 * len(mine & _tokens(it.get('name'))) / len(mine))   # "Premix pails" ~ "JT CMPD PREMIX 4.5 GAL PL"
        if s < 0.3:
            continue
        if isinstance(line, dict) and line.get('price') and it.get('unit_cost'):
            per = Q.convert(1.0, line.get('unit') or '', it.get('unit') or '', it.get('name'))   # item units in one line unit
            got = line['price'] / per if per else None
            if got:
                r = got / float(it['unit_cost'])
                s += 0.3 if 0.75 <= r <= 1.33 else 0.15 if 0.6 <= r <= 1.66 else 0.0
        extra = _KIND_WORDS & set(it['_name'].norm.split()) - set(match.normalize(name).split())
        if extra:
            s -= 0.2           # "3/4 EMT" is the conduit, not the EMT connector: a kind of part the line does not say
        if _from_doc(it, doc):
            s -= 0.35          # the estimate's own short line, imported as an item: the company's real item comes first
        if best is None or s > best[0]:
            best = (s, it)
    if best and best[0] < 0.62 and doc:
        # nothing else answers it: the line's own item (the estimate is where the company priced it)
        own = next((it for it in items if it['id'] not in used and _from_doc(it, doc)
                    and match.score(name, it['_name'])[0] >= 0.95), None)
        return own
    return best[1] if best and best[0] >= 0.62 else None


def assemblies(items: list[dict], data: dict | None = None) -> list[dict]:
    """[{name, measure, unit, qty, file, parts: [{item, qty_per, unit, line}]}] from every stored estimate."""
    data = data or load()
    out = []
    for doc in data.get('docs') or []:
        seq = doc.get('lines') or []
        _DOC_NAMES[doc.get('file') or ''] = {str(x.get('name') or '').strip().lower() for x in seq if not x.get('break')}
        k = 0
        while k < len(seq):
            head = seq[k]
            coded_head = bool(head.get('code')) and '.' not in head['code'] and k + 1 < len(seq) \
                and str(seq[k + 1].get('code') or '').startswith(head['code'] + '.')
            if head.get('break') or head.get('unit') not in MEASURE_UNITS or (head.get('code') and '.' in head['code']) \
                    or (not coded_head and _item_for(head, items, doc=doc.get('file') or '') is not None):
                k += 1
                continue
            parts, j, used = [], k + 1, set()
            prefix = head.get('code') or ''
            while j < len(seq):
                ln = seq[j]
                if ln.get('break'):
                    break
                if prefix and not ln.get('code'):
                    break                                       # an uncoded line after a coded group ends it
                if prefix and ln.get('code'):
                    # coded lines ("01" then "01.1", "01.2"): the code says what belongs
                    if not ln['code'].startswith(prefix + '.') and not ln['code'].startswith(prefix + '-'):
                        break
                    it = _item_for(ln, items, used, doc.get('file') or '')
                    if it is not None:
                        used.add(it['id'])
                        parts.append({'item': it, 'qty': ln['qty'], 'unit': ln['unit'], 'line': ln['name']})
                    j += 1
                    continue
                if ln.get('unit') in MEASURE_UNITS and ln.get('indent', 0) <= head.get('indent', 0) and parts \
                        and _item_for(ln, items, doc=doc.get('file') or '') is None:
                    break                                       # the next assembly's heading
                it = _item_for(ln, items, used, doc.get('file') or '')
                if it is None:
                    if parts and ln.get('indent', 0) <= head.get('indent', 0):
                        break
                    j += 1
                    continue
                used.add(it['id'])
                parts.append({'item': it, 'qty': ln['qty'], 'unit': ln['unit'], 'line': ln['name']})
                j += 1
            if len(parts) >= 2:
                measure = MEASURE_UNITS[head['unit']]
                per = head['qty'] * (9.0 if head['unit'] == 'sy' else 100.0 if head['unit'] == 'sq' else 1.0)
                comps = []
                for p in parts:
                    q = p['qty'] / per
                    iu = units.read_unit(p['item'].get('unit') or '', supplier=False)[0]
                    pu = p['unit']
                    if pu and iu and pu != iu:
                        got = Q.convert(q, pu, iu, p['item'].get('name'))
                        q = got if got else q
                    comps.append({'item': p['item'], 'qty_per': q, 'unit': p['item'].get('unit'), 'line': p['line']})
                out.append({'name': head['name'], 'measure': measure, 'unit': head['unit'], 'qty': head['qty'],
                            'file': doc.get('file'), 'parts': comps})
                k = j
            else:
                k += 1
    return out


def best_for(spec_name: str, recipe: dict | None, measure: str, found: list[dict], taken=()) -> dict | None:
    """The company's own assembly that answers a ticked one: same measure, and its name (or, for a recipe, the item it
    is built around) says it is the same thing."""
    best = None
    for n, h in enumerate(found):
        if h['measure'] != measure or n in taken:
            continue
        s = match.score(spec_name, h['name'])[0] if spec_name else 0
        if recipe is not None:
            names = ' '.join(p['item'].get('name') or '' for p in h['parts'])
            if re.search(recipe['detect'], names, re.I) or re.search(recipe['detect'], h['name'], re.I):
                s = max(s, 0.55) + 0.2
        if s >= 0.55 and (best is None or s > best[0]):
            best = (s, n, h)
    return best
