"""Quantities by code, for every division: how many of an item, as it is sold, make an amount of what an assembly takes.

An estimator says what one unit of an assembly takes in plain terms: 2.2 nails per SF, 28 LF of wire per device,
1 gallon of paint per 350 SF, 0.012 CY of concrete per SF at 4", 2.8 lb of rebar per SF. The item is sold in its own
unit: a box of 1000, a 500 ft spool, a 5 gal pail, a 4x8 sheet, a 10 ft stick, per C or M, per MSF, per CWT, per
MBF, per square, by the ton, by the week. ``item_units`` turns the plain amount into the item's unit; None when the
item's unit cannot give that amount (the caller then shows the quantity as one to check, never a guess).

The model (or a recipe rule, or the company's own history) says the plain amount; this file does the arithmetic.
"""
from __future__ import annotations

import re

from library_units import read_unit

# the plain kinds an amount can be in, and the words people use for them
KIND_WORDS = {
    'ea': ('ea', 'each', 'pc', 'pcs', 'piece', 'pieces', 'count', 'unit', 'units', 'no', 'nr', 'device', 'devices', 'fixture',
           'fixtures', 'opening', 'openings', 'head', 'heads', 'point', 'points', 'set', 'sets', 'pair', 'pairs', 'item',
           'items', 'nail', 'nails', 'screw', 'screws', 'fastener', 'fasteners', 'anchor', 'anchors', 'bolt', 'bolts', 'clip',
           'clips', 'tube', 'tubes', 'cartridge', 'cartridges', 'bag', 'bags', 'sheet', 'sheets', 'stick', 'sticks',
           'length', 'lengths', 'board', 'boards', 'block', 'blocks', 'brick', 'bricks', 'stud', 'studs'),
    'lf': ('lf', 'ft', 'feet', 'foot', 'linear ft', 'linear feet', 'lin ft', 'vlf', 'vft'),
    'sf': ('sf', 'sq ft', 'square feet', 'square foot', 'sqft', 'ft2'),
    'sy': ('sy', 'sq yd', 'square yard', 'square yards'),
    'sq': ('sq', 'square', 'squares', 'roofing square', 'roofing squares'),
    'cy': ('cy', 'cubic yard', 'cubic yards', 'cu yd', 'yd3'),
    'cf': ('cf', 'cu ft', 'cubic feet', 'cubic foot', 'ft3'),
    'gal': ('gal', 'gallon', 'gallons'),
    'qt': ('qt', 'quart', 'quarts'),
    'oz': ('oz', 'fl oz', 'ounce', 'ounces'),
    'lb': ('lb', 'lbs', 'pound', 'pounds', '#'),
    'ton': ('ton', 'tons', 'tn'),
    'bf': ('bf', 'board feet', 'board foot', 'fbm'),
    'hr': ('hr', 'hrs', 'hour', 'hours'),
    'day': ('day', 'days'),
    'week': ('week', 'weeks', 'wk', 'wks'),
    'month': ('month', 'months', 'mo', 'mos'),
    'ls': ('ls', 'lump sum', 'lot', 'job'),
}
_KIND = {w: k for k, words in KIND_WORDS.items() for w in words}


def kind_of(word) -> str:
    """The plain kind of a word the model or a sheet uses ("pieces" -> ea, "sq ft" -> sf); '' when unknown."""
    w = re.sub(r'\s+', ' ', str(word or '').strip().lower().rstrip('.'))
    return _KIND.get(w) or _KIND.get(w.rstrip('s')) or ''


# pieces in one pack: "BX 1000", "box of 100", "100/BX", "100 ct", "8M CTN", "bag of 25", "2000 per pail", "(50)"
_COUNT = [
    re.compile(r'\b(?:bx|box|ctn|carton|case|cs|pk|pack|pkg|bag|bg|pail|tub|jar|bucket|coil|strip)\s*(?:of\s*|/\s*)?(\d[\d,]*)\b(?![.\d])(?!\s*(?:ft|lf|\'|lb|oz|gal|in|"|sf|sq|mm|yd|cu|cf|pc))', re.I),
    re.compile(r'\b(\d[\d,]*)\s*(?:/|per\s+|pcs?\s*/\s*|pieces?\s*(?:/|per)\s*|ct\s*/\s*|count\s*/\s*)\s*(?:bx|box|ctn|carton|case|cs|pk|pack|pkg|bag|bg|pail|tub|jar|bucket)\b', re.I),
    re.compile(r'\b(\d[\d,]*)\s*(?:ct|count|pcs|pc|pieces|qty)\b(?!\s*/\s*(?:ft|lf))', re.I),
    re.compile(r'\b(\d{1,3})\s*m\s*(?:ctn|carton|box|bx|case|cs)\b', re.I),           # "8M CTN": eight thousand
]
_OZ = re.compile(r'(\d+(?:\.\d+)?)\s*(?:fl\.?\s*)?oz\b', re.I)
_QT = re.compile(r'(\d+(?:\.\d+)?)\s*(?:qt|quart)s?\b', re.I)
_GAL = re.compile(r'(\d+(?:\.\d+)?)\s*(?:gal|gallon)s?\b', re.I)
_LB = re.compile(r'(\d+(?:\.\d+)?)\s*(?:lb|lbs|#)(?:\b|(?=\s|$))', re.I)
_LUMBER = re.compile(r'\b(\d{1,2})\s*[x×]\s*(\d{1,2})\s*[x×-]\s*(\d{1,2})(?:\s*(?:\'|ft))?\b', re.I)     # 2x4x16, 2x10-12
_LUMBER_LEN = re.compile(r'\b(\d{1,2})\s*[x×]\s*(\d{1,2})\b.*?\b(\d{1,2})\s*(?:\'|ft|foot)', re.I)    # 2x4 SPF 16'
NOMINAL = {1: 0.75, 2: 1.5, 3: 2.5, 4: 3.5, 6: 5.5, 8: 7.25, 10: 9.25, 12: 11.25}


def pack_count(name) -> float | None:
    """Pieces in one pack named `name`, or None."""
    n = str(name or '')
    for k, rx in enumerate(_COUNT):
        m = rx.search(n)
        if m:
            v = float(m.group(1).replace(',', ''))
            if k == 3:
                v *= 1000.0
            if v >= 2:
                return v
    return None


def pack_gallons(name) -> float | None:
    n = str(name or '')
    m = _GAL.search(n)
    if m and float(m.group(1)) > 0:
        return float(m.group(1))
    m = _QT.search(n)
    if m and float(m.group(1)) > 0:
        return float(m.group(1)) / 4.0
    if re.search(r'\bqt\b|\bquart\b', n, re.I):
        return 0.25
    m = _OZ.search(n)
    if m and float(m.group(1)) > 0:
        return float(m.group(1)) / 128.0
    return None


def pack_pounds(name) -> float | None:
    m = _LB.search(str(name or ''))
    return float(m.group(1)) if m and float(m.group(1)) > 0 else None


def board_feet(name) -> float | None:
    """Board feet in one piece of lumber "2x4x16" / "2x10 12 ft" (nominal sizes, as lumber is sold)."""
    n = str(name or '')
    m = _LUMBER.search(n) or _LUMBER_LEN.search(n)
    if not m:
        return None
    t, w, length = (float(x) for x in m.groups())
    if not (t and w and 4 <= length <= 40):
        return None
    return t * w * length / 12.0


def item_units(amount, kind, unit, name, note='') -> float | None:
    """How many of the item (sold in `unit`, named `name`) make `amount` of `kind`; None when it cannot be worked out."""
    try:
        got = _item_units(float(amount), kind_of(kind) or str(kind or '').lower(), unit, f'{name or ""} {note or ""}'.strip())
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        return None
    return got if got and got > 0 else None


def _item_units(amount, kind, unit, name):
    from assembly_recipes_divs import units_needed
    if amount <= 0:
        return None
    u = read_unit(unit or '', supplier=False)[0]
    if kind in ('qt', 'oz'):
        return _item_units(amount / (4.0 if kind == 'qt' else 128.0), 'gal', unit, name)
    if kind == 'sq':
        return _item_units(amount * 100.0, 'sf', unit, name)
    if kind == 'cf' and u != 'cf':
        return _item_units(amount / 27.0, 'cy', unit, name)
    if kind == 'ls':
        return amount if u in ('ls', 'lot', 'job', 'ea', '') else None
    # thousands and hundreds: per C, per M, per MSF, per CWT, per MBF, per square
    hundreds = {'c': 100.0, 'm': 1000.0, 'cwt': 100.0, 'msf': 1000.0, 'mbf': 1000.0, 'sq': 100.0, 'mlf': 1000.0, 'clf': 100.0}
    if u in hundreds:
        base = {'c': ('ea', 'lf'), 'm': ('ea', 'lf'), 'cwt': ('lb',), 'msf': ('sf',), 'mbf': ('bf',), 'sq': ('sf',),
                'mlf': ('lf',), 'clf': ('lf',)}[u]
        if kind in base:
            return amount / hundreds[u]
        if kind == 'sy' and 'sf' in base:
            return amount * 9.0 / hundreds[u]
        if kind == 'ton' and u == 'cwt':
            return amount * 20.0
        if kind == 'lf' and u == 'mbf':
            bf = board_feet(name)
            return amount * bf / _length(name) / 1000.0 if bf and _length(name) else None
        return None
    if kind == 'bf':
        if u == 'bf':
            return amount
        bf = board_feet(name)
        return amount / bf if bf and u in ('ea', 'pc', 'piece', 'stick', 'length', '') else None
    if kind == 'ea':
        if u in ('box', 'carton', 'case', 'pack', 'bag', 'pail', 'bucket', 'jar', 'tub', 'coil', 'roll', 'bundle', 'strip'):
            count = pack_count(name)
            if count:
                return amount / count
            # a bag, pail or tube counted one by one ("one bag per post"); a box holds many, so it is not one
            return amount if u in ('bag', 'pail', 'bucket') else None
        got = units_needed(amount, 'ea', unit, name)
        if got:
            return got
        return amount if u in ('tube', 'cartridge', 'can', 'jug', 'drum', 'sack', 'opening', 'fixture', 'device', 'head',
                                'point', 'stall', 'station', 'stop', 'leaf', 'ls') else None
    if kind == 'gal':
        if u in ('qt', 'quart'):
            return amount * 4.0
        if u == 'oz':
            return amount * 128.0
        got = units_needed(amount, 'gal', unit, name)
        if got:
            return got
        if u in ('ea', 'tube', 'cartridge', 'can', 'pail', 'bucket', 'jug', 'drum', 'kit', 'box', 'carton', 'case', 'sausage', ''):
            gal = pack_gallons(name)
            if gal:
                count = pack_count(name) if u in ('box', 'carton', 'case') else None
                return amount / (gal * (count or 1))
        return None
    if kind == 'lb':
        got = units_needed(amount, 'lb', unit, name)
        if got:
            return got
        if u in ('bag', 'box', 'pail', 'bucket', 'ea', 'carton', 'case', 'drum', 'sack', 'keg', 'coil', 'roll', ''):
            lb = pack_pounds(name)
            if lb:
                return amount / lb
        return None
    if kind == 'ton':
        got = units_needed(amount, 'ton', unit, name)
        if got:
            return got
        return _item_units(amount * 2000.0, 'lb', unit, name) if u not in ('cy',) else None
    if kind == 'lf' and u in ('box', 'carton', 'case', 'pack', 'bundle'):
        count, length = pack_count(name), _length(name)
        if count and length:
            return amount / (count * length)
    if kind in ('lf', 'sf', 'sy', 'cy', 'hr', 'day', 'week', 'month'):
        got = units_needed(amount, kind, unit, name)
        if got:
            return got
        if kind == 'month' and u in ('week', 'day', 'hr'):
            return amount * {'week': 4.33, 'day': 30.0, 'hr': 160.0}[u]
        if kind in ('week', 'day', 'hr') and u == 'month':
            return amount / {'week': 4.33, 'day': 30.0, 'hr': 160.0}[kind]
        if kind == 'cy' and u in ('ton', 'tn'):
            return amount * 1.4 if re.search(r'stone|gravel|sand|fill|base|aggregate|riprap|soil|bedding|asphalt|hma', name, re.I) else None
        if kind == 'cy' and u in ('bag', 'ea'):
            m = re.search(r'(\d+(?:\.\d+)?)\s*(?:cu\.?\s*ft|cf)\b', name, re.I)
            if m:
                return amount * 27.0 / float(m.group(1))
            lb = pack_pounds(name)
            if lb and re.search(r'concrete|mortar|grout|mix|sand|cement', name, re.I):
                return amount * 27.0 / (lb / 133.0 if re.search(r'concrete|mix', name, re.I) else lb / 100.0)
        return None
    return None


def _length(name) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:'|ft\b|foot|feet|lf\b)", str(name or ''), re.I)
    if m:
        return float(m.group(1))
    m = _LUMBER.search(str(name or ''))
    return float(m.group(3)) if m else None


def convert(qty, from_unit, to_unit, name='') -> float | None:
    """`qty` of an item counted in `from_unit` as a count in `to_unit` (45 C of EMT = 4500 LF; 26 boxes of 1000
    screws = 26,000 EA), through what one of each holds; None when they do not convert."""
    try:
        q = float(qty)
    except (TypeError, ValueError):
        return None
    a_u, b_u = read_unit(from_unit or '', supplier=False)[0], read_unit(to_unit or '', supplier=False)[0]
    if a_u == b_u:
        return q
    for kind in ('sf', 'lf', 'gal', 'lb', 'cy', 'bf', 'ea'):
        a, b = item_units(1.0, kind, from_unit, name), item_units(1.0, kind, to_unit, name)
        if a and b:
            return q * b / a
    return None
