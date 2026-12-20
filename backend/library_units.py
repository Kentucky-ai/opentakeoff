"""Units for prices read from a company's own files (library_drop): what a supplier's unit means, and how one price unit
converts to another.

Supplier documents price by divisors: "C" is per hundred, "M" per thousand, "CWT" per hundred pounds, and "MBF" (or
"M" on lumber) per thousand board feet. A price "$42.00 /C" on wire is $0.42 per foot. Those are divided out here so the
Library keeps a price per one unit. On a supplier document "M" never means meter (that spelling is takeoff's,
engines.takeoff.norm_unit), so it is read before the general unit table.

Conversions are exact physical ones (SF, SY, SQ; LF; CY, CF) plus sheet goods to SF when the item names its sheet size
("5/8 Type X 4x12": 48 SF a sheet). Nothing is assumed (no day to hour, no box to SF without a stated coverage).
"""
from __future__ import annotations

import re

from modules.estimator_guide.engines.takeoff import norm_unit

# per-N price units: the unit the price is really per, and how many of them the price covers
DIVISORS = {
    'c': ('ea', 100), 'per c': ('ea', 100), '/c': ('ea', 100), 'per 100': ('ea', 100), 'cft': ('lf', 100),
    'clf': ('lf', 100), 'c lf': ('lf', 100), 'per 100 ft': ('lf', 100), 'per 100 lf': ('lf', 100), 'hlf': ('lf', 100),
    'm': ('ea', 1000), 'per m': ('ea', 1000), '/m': ('ea', 1000), 'per 1000': ('ea', 1000), 'mft': ('lf', 1000),
    'mlf': ('lf', 1000), 'm lf': ('lf', 1000), 'per 1000 ft': ('lf', 1000), 'per 1000 lf': ('lf', 1000),
    'per 1000 sf': ('sf', 1000), 'csf': ('sf', 100), 'cwt': ('lb', 100),
}
# supplier and estimator spellings the general table does not know
EXTRA = {
    'shts': 'sheet', 'sht': 'sheet', 'sh': 'sheet', 'bd': 'sheet', 'bds': 'sheet', 'board': 'sheet',
    'bx': 'box', 'bxs': 'box', 'ctn': 'carton', 'cs': 'case', 'case': 'case', 'rl': 'roll', 'rls': 'roll',
    'bdl': 'bundle', 'bndl': 'bundle', 'bundle': 'bundle', 'pkg': 'package', 'pk': 'package', 'pl': 'pail',
    'pr': 'pair', 'pair': 'pair', 'st': 'set', 'set': 'set', 'lot': 'ls', 'ls': 'ls', 'l s': 'ls', 'lump sum': 'ls',
    'lb': 'lb', 'lbs': 'lb', '#': 'lb', 'pound': 'lb', 'ton': 'ton', 'tn': 'ton', 'tons': 'ton',
    'hr': 'hr', 'hrs': 'hr', 'hour': 'hr', 'mh': 'hr', 'day': 'day', 'days': 'day', 'wk': 'week', 'mo': 'month',
    'bf': 'bf', 'bdft': 'bf', 'board foot': 'bf', 'board feet': 'bf', 'stick': 'ea', 'len': 'ea', 'length': 'ea',
    'ft²': 'sf', 'ft2': 'sf', 'sq.ft.': 'sf', 'sq.ft': 'sf', 'yd²': 'sy', 'yd2': 'sy', 'm²': 'm2', 'yd³': 'cy', 'ft³': 'cf',
    'msf': 'msf', 'mbf': 'mbf', 'm bf': 'mbf', 'm sf': 'msf', 'cuyd': 'cy', 'cu yd': 'cy', 'manhr': 'hr', 'manhrs': 'hr',
    'wall sf': 'sf', 'floor sf': 'sf', 'roof sf': 'sf', 'sq': 'sq', 'vlf': 'lf', 'vf': 'lf', 'vft': 'lf', 'vert ft': 'lf', 'vertical ft': 'lf', 'vertical foot': 'lf', 'vertical feet': 'lf', 'cu ft': 'cf', 'cuft': 'cf', 'cubic ft': 'cf', 'cubic feet': 'cf', 'cubic foot': 'cf', 'lnft.': 'lf',
    'each': 'ea', 'pcs': 'ea', 'pc': 'ea', 'ea.': 'ea', 'cyd': 'cy', 'yd': 'cy', 'yds': 'cy', 'sqft': 'sf',
    'gl': 'gal', 'gals': 'gal', 'tube': 'tube', 'tubes': 'tube', 'kit': 'kit', 'bag': 'bag', 'bg': 'bag', 'bags': 'bag',
    'opening': 'ea', 'opng': 'ea', 'leaf': 'ea', 'fixture': 'ea', 'device': 'ea', 'unit': 'ea', 'units': 'ea',
}
FAMILY = {'sf': 'area', 'sy': 'area', 'sq': 'area', 'm2': 'area', 'msf': 'area', 'lf': 'linear', 'm': 'linear',
          'cy': 'volume', 'cf': 'volume', 'm3': 'volume', 'ea': 'count', 'lb': 'weight', 'ton': 'weight', 'bf': 'board',
          'mbf': 'board',
          'hr': 'time', 'day': 'time'}
# exact factors to one base unit per family
TO_BASE = {'msf': 1000.0, 'mbf': 1000.0, 'sf': 1.0, 'sy': 9.0, 'sq': 100.0, 'm2': 10.7639, 'lf': 1.0, 'm': 3.28084, 'cy': 27.0, 'cf': 1.0,
           'm3': 35.3147, 'ea': 1.0, 'lb': 1.0, 'ton': 2000.0, 'bf': 1.0, 'hr': 1.0}
LINEAR_GOODS = re.compile(r'\b(cat\s?5e?|cat\s?6a?|coax|fiber optic|wire|cable|thhn|thwn|xhhw|romex|nm-?b|mc\b|ac\b|emt|imc|rmc|conduit|pvc|cpvc|pex|pipe|tubing|'
                          r'copper|flex|raceway|duct|channel|strut|unistrut|rod|track|stud|trim|molding|moulding|base|bead)', re.I)
COUNTED_GOODS = re.compile(r'\b(nuts?|connectors?|couplings?|boxes|box|straps?|staples?|clips?|anchors?|screws?|fittings?|elbows?|'
                            r'tees?|caps?|hangers?|plates?|lugs?|bushings?|locknuts?|devices?|'
                            r'conns?|cplgs?|cpls?|ells?|strps?|ftgs?|bshgs?|lknuts?|90|45)\b', re.I)   # supplier shorthand
# goods that are never sold "each" unless a package is named: with no unit written, the unit has to be asked
BULK_GOODS = re.compile(r'\b(concrete|ready[- ]?mix|grout|rebar|reinforcing|asphalt|hma|stone|gravel|aggregate|sand|topsoil|mulch|'
                        r'fill|backfill|bedding|riprap|rip ?rap|borrow|sod|seed|paint|primer|stain|sealer|coating|latex|enamel|epoxy|wall ?covering|carpet|membrane|'
                        r'insulation|batt|lumber|pipe|tube|tubing|conduit|wire|cable|duct|flashing|gutter|siding|sheathing|'
                        r'mesh|fabric|geotextile|underlayment|tile)\b', re.I)
PACKAGED = re.compile(r"\b(bags?|pails?|buckets?|box(?:es)?|cartons?|cases?|rolls?|sheets?|boards?|panels?|cartridges?|sticks?|"
                      r"lengths?|coils?|drums?|kits?|each|pallets?|bundles?)\b|\d+\s*(?:gal|lb|#|oz|ft|'|lf)\b|\b\d+\s*x\s*\d+\b", re.I)


KNOWN_WORDS = {'vft', 'vert ft', 'cu ft', 'cf', 'ea', 'each', 'pc', 'pcs', 'piece', 'sheet', 'sht', 'roll', 'rl', 'bag', 'bg', 'box', 'bx', 'pail', 'pl', 'gal',
               'qt', 'pt', 'oz', 'tube', 'tb', 'ctn', 'carton', 'cs', 'case', 'pr', 'pair', 'set', 'kit', 'lot', 'pkg', 'pk',
               'bdl', 'bundle', 'stick', 'coil', 'kft', 'stk', 'cl', 'len', 'length', 'cyl', 'drum', 'pallet', 'plt', 'bd', 'board', 'panel', 'yd', 'ft',
               'in', 'hour', 'week', 'wk', 'mo', 'month', 'job', 'ls', 'unit', 'load', 'trip', 'acre', 'ac', 'cwt', 'c', 'm', 'clf',
               'mlf', 'csf'}


def known_unit(text) -> bool:
    """A word that is a unit of sale ("SHT", "EA", "GAL", "C"), not any short word ("USD", "TBD", "Call")."""
    t = clean(text).rstrip('.')
    if not t:
        return False
    unit, _ = read_unit(t)
    return unit in FAMILY or t in KNOWN_WORDS or unit in KNOWN_WORDS or t in DIVISORS or t in EXTRA


def needs_unit(name) -> bool:
    """A product named with no unit that cannot safely be taken as each (ready-mix, rebar, pipe, paint by the gallon)."""
    text = str(name or '')
    return bool(BULK_GOODS.search(text)) and not PACKAGED.search(text) and not COUNTED_GOODS.search(text)


_SHEET_SIZE = re.compile(r"\b([2-5])\s*['’]?\s*[x×]\s*(6|8|9|10|12|14|16)\s*['’]?(?![\d/])", re.I)


def clean(text) -> str:
    return re.sub(r'[\s_]+', ' ', str(text or '').strip().lower()).strip(' .')


def read_unit(text, *, supplier=True):
    """A unit as written -> (unit per one, divisor). "C" -> ("ea", 100); "/MLF" -> ("lf", 1000); "SHT" -> ("sheet", 1);
    "SF" -> ("sf", 1). Empty text -> ("", 1). `supplier` reads M and C as per-thousand and per-hundred."""
    t = clean(text)
    if not t:
        return '', 1
    base = re.sub(r'^(per\s+|/\s*)', '', t).strip()
    base = re.sub(r'\s+(?:flr|floor|wall|roof|area|surface|of floor|contact)$', '', base)    # "CSF Flr", "SF Wall"
    t = re.sub(r'\s+(?:flr|floor|wall|roof|area|surface|of floor|contact)$', '', t)
    if re.fullmatch(r'(?:[a-z]\.\s?){2,}[a-z]?\.?', base):
        base = re.sub(r'[.\s]', '', base)           # "M.S.F.", "V.L.F.", "C.Y."
        t = base
    m = re.fullmatch(r'(\d{1,5})\s*(?:ft|lf|feet|foot|\')', base)
    if m and int(m.group(1)) > 1:
        return 'lf', int(m.group(1))            # "100FT", "10 FT": a price for that many feet
    if base in ('kft', 'k ft', 'mft', 'k lf', 'klf'):
        return 'lf', 1000
    if base in ('stk', 'stick', 'sticks', 'len', 'lgth', 'length', 'jt', 'joint'):
        return 'stick', 1
    if base in ('cl', 'coil', 'coils'):
        return 'coil', 1
    if supplier:
        for key in (t, t.replace(' ', ''), base, base.replace(' ', ''), 'per ' + base):
            if key in DIVISORS:
                return DIVISORS[key]
    undotted = re.sub(r'\.\s*', ' ', base).strip()          # "CU. YD.", "LIN. FT."
    for key in (base, base.replace(' ', ''), re.sub(r's$', '', base), undotted, undotted.replace(' ', '')):
        if key in EXTRA:
            return EXTRA[key], 1
    got = norm_unit(base)
    if got == base and undotted != base:
        alt = norm_unit(undotted)
        if alt != undotted or alt in KNOWN_WORDS:
            return alt, 1
    return got, 1


def sheet_sf(name) -> float | None:
    """The SF of one sheet named in an item ("5/8 Type X GWB 4x12" -> 48), or None."""
    m = _SHEET_SIZE.search(str(name or ''))
    if not m:
        return None
    return float(m.group(1)) * float(m.group(2))


def factor(from_unit, to_unit, name='') -> float | None:
    """How many `to_unit` one `from_unit` is (1 SY = 9 SF -> factor('sy','sf') = 9), or None when they do not convert
    exactly. Sheets convert to area through the sheet size in `name`."""
    a, _ = read_unit(from_unit, supplier=False)
    b, _ = read_unit(to_unit, supplier=False)
    if not a or not b:
        return None
    if a == b:
        return 1.0
    if a == 'sheet' and FAMILY.get(b) == 'area':
        sf = sheet_sf(name)
        return sf / TO_BASE[b] if sf else None
    if b == 'sheet' and FAMILY.get(a) == 'area':
        sf = sheet_sf(name)
        return TO_BASE[a] / sf if sf else None
    if FAMILY.get(a) and FAMILY.get(a) == FAMILY.get(b) and a in TO_BASE and b in TO_BASE:
        return TO_BASE[a] / TO_BASE[b]
    return None


def convert_price(price, from_unit, to_unit, name=''):
    """A price per `from_unit` as a price per `to_unit`, or None. $14.40 per SHT of a 4x12 sheet is $0.30 per SF."""
    f = factor(from_unit, to_unit, name)
    if f is None or price is None:
        return None
    return float(price) / f


def per_one(price, unit_text, name=''):
    """A supplier price and its written unit -> (price per one unit, unit, note). "$42.00", "C" -> (0.42, "ea",
    "$42.00 per 100 divided to $0.42 each"). Board feet stay board feet."""
    unit, divisor = read_unit(unit_text)
    if divisor > 1 and unit == 'ea' and LINEAR_GOODS.search(str(name or '')) and not COUNTED_GOODS.search(str(name or '')):
        unit = 'lf'   # wire, conduit and pipe are sold per hundred or thousand FEET
    if price is None:
        return None, unit, ''
    if divisor == 1:
        return float(price), unit, ''
    each = float(price) / divisor
    shown = {'ea': 'each', 'lf': 'per LF', 'sf': 'per SF', 'lb': 'per LB', 'bf': 'per board foot'}.get(unit, 'per ' + unit.upper())
    return each, unit, f'${float(price):,.2f} per {divisor:,} read as {money(each)} {shown}'


def money(value) -> str:
    """$0.42, $0.0425, $1,234.50: two decimals unless the price needs more."""
    text = f'{float(value):,.4f}'.rstrip('0')
    whole, _, frac = text.partition('.')
    return '$' + whole + '.' + frac.ljust(2, '0')
