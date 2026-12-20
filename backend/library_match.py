"""Does "5/8 TYPE X GWB 4x12" mean "Gypsum board 5/8″ Type X"? Name matching for a company's own price items, with no
model and no dependencies.

1. normalize: lower case, accents folded, inch marks and fractions written one way (5/8", 5/8 in, .625 -> 5/8),
   abbreviations expanded to one word (GWB, gyp bd, drywall, sheetrock -> gypsum board; MTL -> metal; HM -> hollow metal).
2. attributes: the sizes and grades in a name (5/8, 3-5/8, 20 ga, 4x12, #4, 12 awg, R-19, type x) are read out. Two
   names whose attributes disagree are never the same item, however alike the words (5/8 board is not 1/2 board).
3. score: character trigrams (spelling and word-order tolerant) and shared words, 0..1.

Used by the drop (a file's rows against the Library), the estimate (close Library items for a line that needs a price)
and the conditions (which item prices which condition). Scores are explained in words for the person who reviews them.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

# variants -> one word (applied on word boundaries, longest first); brand names are recognized, never shown
ABBREVIATIONS = {
    'gypsum board': ('gwb', 'gyp bd', 'gyp board', 'gypsum wallboard', 'gypsum bd', 'drywall', 'dry wall', 'wallboard',
                     'sheetrock', 'plasterboard', 'gyp', 'gypsum'),
    'type x': ('typex', 'type-x', 'firecode', 'fire code'),
    'moisture resistant': ('mr', 'mold resistant', 'green board', 'greenboard'),
    'abuse resistant': ('impact resistant',),
    'cement board': ('cement bd', 'durock', 'hardiebacker', 'wonderboard', 'cbu'),
    'metal': ('mtl', 'metl', 'met'),
    'stud': ('studs', 'stud grade'),
    'track': ('trk', 'runner', 'tracks'),
    'acoustical ceiling tile': ('act', 'acoustical tile', 'acoustic tile', 'ceiling tile', 'acp', 'lay in tile',
                                'acoustical ceiling', 'acoustic ceiling'),
    'ceiling grid': ('t bar', 'tbar', 'suspension system', 'grid system', 'ceiling suspension'),
    'hollow metal door': ('hmd', 'hm door', 'hm dr', 'h m door'),
    'hollow metal frame': ('hmf', 'hm frame', 'hm frm', 'h m frame'),
    'solid core wood door': ('scwd', 'sc wood door', 'sc wd door', 'scw door'),
    'wood door': ('wd door', 'wd dr'),
    'hollow metal': ('hm', 'h m'),
    'solid core': ('sc', 's c'),
    'hollow core': ('hc',),
    'hardware': ('hdwr', 'hdw', 'hw'),
    'door': ('dr', 'drs', 'doors'),
    'frame': ('frm', 'frames'),
    'pressure treated': ('ptd lumber', 'p t', 'treated'),
    'plywood': ('ply', 'plywd', 'cdx'),
    'concrete masonry unit': ('cmu', 'c m u', 'conc block', 'concrete block', 'masonry block', 'cinder block'),
    'concrete': ('conc', 'cip', 'ready mix', 'readymix', 'rmx'),
    'slab on grade': ('sog', 's o g'),
    'rebar': ('reinf', 'reinforcing', 're bar', 'deformed bar', 'reinforcing bar'),
    'welded wire': ('wwf', 'wwm', 'welded wire fabric', 'welded wire mesh'),
    'emt conduit': ('emt', 'thinwall'),
    'rigid conduit': ('rmc', 'rgs', 'galv rigid'),
    'flexible conduit': ('fmc', 'greenfield', 'flex conduit'),
    'mc cable': ('metal clad', 'metal clad cable', 'mc cbl'),
    'nm cable': ('nm b', 'nmb', 'romex'),
    'building wire': ('thhn', 'thwn', 'thhn thwn', 'thwn 2', 'xhhw'),
    'junction box': ('j box', 'jbox', 'jct box'),
    'receptacle': ('recpt', 'recep', 'outlet', 'duplex'),
    'panelboard': ('pnl', 'pnlbd', 'pnl bd', 'elec panel', 'electrical panel', 'load center'),
    'transformer': ('xfmr', 'xformer'),
    'light fixture': ('fxt', 'fixt', 'luminaire', 'lighting fixture'),
    'troffer': ('lay in fixture',),
    'cast iron': ('ci', 'no hub', 'hubless'),
    'copper': ('cu',),
    'water heater': ('wh', 'dwh'),
    'water closet': ('toilet', 'commode'),
    'lavatory': ('lav', 'hand sink'),
    'floor drain': ('fd',),
    'cleanout': ('c o',),
    'rooftop unit': ('rtu', 'package unit', 'packaged unit'),
    'air handler': ('ahu', 'air handling unit'),
    'vav box': ('vav', 'variable air volume'),
    'fan coil': ('fcu',),
    'exhaust fan': ('ef',),
    'vinyl composition tile': ('vct',),
    'luxury vinyl tile': ('lvt', 'lvp', 'luxury vinyl', 'luxury vinyl plank'),
    'carpet tile': ('cpt tile', 'carpet tiles', 'modular carpet'),
    'carpet': ('cpt', 'broadloom'),
    'rubber base': ('vinyl base', 'cove base', 'wall base', 'rb'),
    'paint': ('ptg', 'painting'),
    'insulation': ('insul', 'batt', 'batts'),
    'sealant': ('caulk', 'caulking', 'slnt', 'slnt.', 'sealnt'),
    'toilet partition': ('toilet partitions', 'tp'),
    'fire extinguisher': ('fe', 'fire ext'),
    'labor': ('lbr', 'install', 'installation', 'installed'),
    'material': ('matl', "mat'l", 'mat', 'materials'),
    'corner bead': ('cornerbead', 'cb', 'corner bd'),
    'joint compound': ('mud', 'jc', 'all purpose compound', 'jt cmpd', 'jt compound', 'joint cmpd'),
    'tape and finish': ('tape finish', 'tape and float', 'tape float', 't f', 'taping and finishing', 'finish'),
    'level 4': ('l4', 'lvl 4', 'level iv'),
    'level 5': ('l5', 'lvl 5', 'level v'),
    'each side': ('e s', 'es', 'both sides', 'ea side'),
    'on center': ('o c', 'oc'),
    # shorthand on supplier and estimating lists (holdout trade files, 2026-12-10)
    'porcelain': ('porc', 'porcl'),
    'ceramic': ('cer', 'cerm'),
    'knock down frame': ('kd frame', 'kd frm', 'k d frame', 'knockdown frame'),
    'welded frame': ('wld frame', 'welded frm'),
    'rectangular': ('rect', 'rectang'),
    'grooved': ('grvd', 'grv', 'groove'),
    'galvanized': ('galv', 'glv'),
    'stainless steel': ('sst', 'stnls', 'stainless'),
    'black steel': ('blk stl', 'blk steel', 'black stl'),
    'steel': ('stl',),
    'aluminum': ('alum', 'alu'),
    'polyiso': ('polyisocyanurate', 'poly iso', 'iso board'),
    'large heavy tile': ('lht', 'lht mortar', 'large and heavy tile'),
    'waterproofing': ('wp membrane', 'waterproof membrane', 'wp memb', 'w p memb'),
    'crack isolation': ('crack iso', 'anti fracture', 'antifracture'),
    'fiberglass': ('fbrgls', 'fiber glass'),
    'wallcovering': ('wall covering', 'vwc', 'wallcvg', 'vinyl wallcovering'),
    'block filler': ('blk filler', 'block fill', 'blockfill'),
    'diffuser': ('diff', 'supply diffuser'),
    'temperature sensor': ('temp sensor', 'zone sensor', 'space sensor'),
    'thermostat': ('tstat', 't stat'),
    'sprinkler head': ('spr head', 'spkr head', 'sprinkler hd'),
    'schedule 10': ('sch 10', 'sch10'),
    'schedule 40': ('sch 40', 'sch40'),
    'pendent': ('pendant', 'pend', 'pndt', 'pdt'),
    'upright': ('upr',),
    'ductile iron': ('dip', 'di pipe', 'ductile'),
    'water main': ('wm',),
    'sanitary sewer': ('san sewer', 'ss sewer'),
    'dense graded aggregate': ('dga', 'dense grade'),
    'geotextile': ('geotex', 'filter fabric', 'stabilization fabric'),
    'exit device': ('panic device', 'panic bar', 'exit dev'),
    'closer': ('clsr', 'door closer'),
    'medium stile': ('med stile',),
    'mechanically attached': ('mech attached', 'mech fastened', 'mechanically fastened'),
    'fully adhered': ('adhered',),
    'connector': ('conn', 'connr', 'cnctr', 'cnn'),
    'coupling': ('cplg', 'cplg.', 'cpl', 'coupl', 'cpling'),
    'elbow': ('ell', 'elb', 'elbo'),
    'strap': ('strp',),
    'bushing': ('bush', 'bshg'),
    'reducer': ('reduc', 'rdcr'),
    'vapor retarder': ('vapor barrier', 'visqueen', 'poly vapor', '6 mil poly'),
    'screw': ('scr', 'scrw', 'screws'),
    'sprinkler': ('spkr', 'spklr', 'sprk', 'sprnk'),
    'malleable': ('mall', 'mal'),
    'reducing coupling': ('red cplg', 'red coupling', 'reducing cplg'),
    'hanger': ('hgr', 'hngr'),
    'threaded': ('thrd', 'thd', 'thr'),
    'adjustable': ('adj',),
    'chrome': ('chr', 'chrm'),
    'recessed': ('recess', 'rec'),
    'fine thread': ('fine thd', 'f thd', 'fn thd', 'fine threaded'),
    'coarse thread': ('coarse thd', 'crs thd', 'c thd'),
    'drywall screw': ('dw scr', 'dw screw', 'drywall scr'),
    'all purpose': ('all purp', 'ap', 'all purp.'),
    'mineral wool': ('mw', 'min wool', 'rockwool', 'rock wool'),
    'powder actuated': ('pda', 'p a', 'powder act', 'powder driven'),
    'pan head': ('pan hd', 'pan'),
    'fluid applied': ('fld appl', 'fld applied', 'fluid appl', 'liq applied', 'liquid applied'),
    'membrane': ('memb', 'mbr', 'membr'),
    'protection board': ('prot bd', 'protection bd', 'prot board'),
    'termination bar': ('term bar', 'termination bar alum'),
    'drainage composite': ('drainage comp', 'drain comp', 'drainage mat', 'drainage board'),
    'self adhered': ('sa', 's a', 'self adhesive', 'peel and stick'),
    'acoustical wall panel': ('acoustic panel', 'acoustical panel', 'fabric wrapped panel', 'wall panel acoustic'),
}
STOP = {'the', 'a', 'an', 'and', 'of', 'for', 'with', 'w', 'per', 'in', 'to', 'by', 'at', 'on', 'or', 'incl', 'including',
        'typ', 'std', 'standard', 'nom', 'approx', 'new', 'install', 'furnish', 'f', 'i'}
_FRACTIONS = {'.125': '1/8', '.25': '1/4', '.375': '3/8', '.5': '1/2', '.625': '5/8', '.75': '3/4', '.875': '7/8',
              '0.125': '1/8', '0.25': '1/4', '0.375': '3/8', '0.5': '1/2', '0.625': '5/8', '0.75': '3/4', '0.875': '7/8'}
_ALIAS = sorted({**{k: k for k in ABBREVIATIONS}, **{v: k for k, vs in ABBREVIATIONS.items() for v in vs}}.items(),
                key=lambda p: -len(p[0]))
_ALIAS_RE = re.compile(r'(?<![a-z0-9/])(' + '|'.join(re.escape(v) for v, _ in _ALIAS) + r')(?![a-z0-9/])')
_ALIAS_MAP = dict(_ALIAS)


def fold(text) -> str:
    text = unicodedata.normalize('NFKD', str(text or '').lower())
    return ''.join(c for c in text if not unicodedata.combining(c))


_SSMA_SIZE = {'162': '1-5/8', '250': '2-1/2', '350': '3-1/2', '362': '3-5/8', '400': '4', '550': '5-1/2', '600': '6',
              '800': '8', '1000': '10', '1200': '12'}
_SSMA_GA = {'18': '25', '19': '25', '27': '22', '30': '20', '33': '20', '43': '18', '54': '16', '68': '14', '97': '12'}
_SSMA = re.compile(r'\b(162|250|350|362|400|550|600|800|1000|1200)([st])(125|137|162|200|250|300)-(18|19|27|30|33|43|54|68|97)\b')


def _ssma(m) -> str:
    """The steel framing designation "362S125-33": a 3-5/8 stud, 1-1/4 flange, 33 mil (20 ga)."""
    kind = 'stud' if m.group(2) == 's' else 'track'
    return f'{_SSMA_SIZE[m.group(1)]} {kind} {m.group(4)} mil {_SSMA_GA[m.group(4)]}ga'


def normalize(text) -> str:
    """One spelling for a name: "5/8\" TYPE-X GWB 4'x12'" -> "5/8 type x gypsum board 4x12"."""
    t = fold(text)
    t = _SSMA.sub(_ssma, t)
    t = t.replace('″', '"').replace('”', '"').replace('“', '"').replace('’', "'").replace('×', 'x')
    t = re.sub(r'(\d)\s*(?:"|in\.?|inch(?:es)?)(?![a-z])', r'\1', t)          # 5/8" -> 5/8
    t = re.sub(r"(\d)\s*'\s*(?=[x\-\s]|$)", r'\1', t)                         # 4'x12' -> 4x12
    t = re.sub(r'(?<![\d.])(0?\.\d{2,3})(?!\d)', lambda m: _FRACTIONS.get(m.group(1), m.group(1)), t)
    t = re.sub(r'(\d+)\s+(\d/\d+)', r'\1-\2', t)                              # 3 5/8 -> 3-5/8
    t = re.sub(r'(\d)\s*x\s*(\d)', r'\1x\2', t)                               # 4 x 12 -> 4x12
    t = re.sub(r'(\d+)\s*(?:ga|gauge|gage|g)\b', r'\1ga', t)                  # 20 ga -> 20ga
    t = re.sub(r'\b(?:no\.?|number)\s*(\d)', r'#\1', t)                      # no. 4 -> #4
    t = re.sub(r"[^a-z0-9/#.\-x ]+", ' ', t)
    t = re.sub(r'(?<![\d])[.\-](?![\d])', ' ', t)
    t = re.sub(r'\s+', ' ', t).strip()
    t = _ALIAS_RE.sub(lambda m: _ALIAS_MAP[m.group(1)], t)
    words = []
    for w in t.split():
        if not words or w != words[-1]:
            words.append(w)
    return ' '.join(words)


_ATTRS = (
    ('size', re.compile(r'(?<![\d/#-])(\d{1,2}-\d{1,2}/\d{1,2}|\d{1,2}/\d{1,2})(?![\d/])')),
    ('gauge', re.compile(r'\b(\d{1,2})ga\b')),
    ('dims', re.compile(r'\b(\d{1,3}x\d{1,3}(?:x\d{1,3})?)\b')),
    ('bar', re.compile(r'#(\d{1,2})\b')),
    ('awg', re.compile(r'\b(\d{1,2})\s*awg\b|\b(\d{1,2})/(\d)\b(?=.*\b(?:cable|wire|mc|nm)\b)')),
    ('r', re.compile(r'\br-?(\d{1,2})\b')),
    ('type', re.compile(r'\btype ([a-z0-9])\b')),
    ('level', re.compile(r'\blevel (\d)\b')),
    ('inches', re.compile(r'(?<![\d/#.x-])(\d{1,2})(?= (?:stud|track|concrete masonry unit|block|pipe|conduit|emt|cmu|slab|wall))')),
    ('rating', re.compile(r'\b(\d{2,3}) ?min\b|\b(\d) ?hr\b')),
    ('psi', re.compile(r'\b(\d{4}) ?psi\b')),
)


def attributes(norm: str) -> dict:
    """{kind: set of values} read from a normalized name."""
    out = {}
    for kind, rx in _ATTRS:
        for m in rx.finditer(norm):
            value = next((g for g in m.groups() if g), None)
            if value:
                out.setdefault(kind, set()).add(value)
    # a 4x12 sheet size is a dimension, not a fraction; 3-5/8 contains 5/8 only as part of itself
    return out


_INCH = re.compile(r'(?<![\d/.\-x])(\d{1,2}(?:[- ]\d/\d{1,2})?|\d/\d{1,2})\s*(?:"|”|″|in\.?\b|inch(?:es)?\b)')


def conflict(a: dict, b: dict) -> str:
    """The attribute two names disagree on ("size 5/8 vs 1/2"), or "". Missing on one side is not a disagreement."""
    for kind in a.keys() & b.keys():
        if not (a[kind] & b[kind]):
            return f'{kind} {"/".join(sorted(a[kind]))} vs {"/".join(sorted(b[kind]))}'
    return ''


def _grams(norm: str) -> Counter:
    s = f'  {norm} '
    return Counter(s[i:i + 3] for i in range(len(s) - 2))


def _words(norm: str) -> set:
    return {w for w in norm.split() if w not in STOP and len(w) > 1}


class Name:
    __slots__ = ('raw', 'norm', 'attrs', 'grams', 'words', 'gnorm')

    def __init__(self, raw):
        self.raw = raw
        self.norm = normalize(raw)
        self.attrs = attributes(self.norm)
        for m in _INCH.finditer(fold(raw)):    # whole-inch sizes the normalizer drops the inch mark from (2" pipe, 4" base)
            size = m.group(1).replace(' ', '-')
            if '/' in size or re.fullmatch(r'\d{1,2}', size):
                self.attrs.setdefault('size', set()).add(size)
        self.grams = _grams(self.norm)
        self.gnorm = math.sqrt(sum(v * v for v in self.grams.values())) or 1.0
        self.words = _words(self.norm)


def score(a: Name | str, b: Name | str) -> tuple[float, str]:
    """0..1 and why. 1.0: the same name once normalized. 0: attributes conflict."""
    a = a if isinstance(a, Name) else Name(a)
    b = b if isinstance(b, Name) else Name(b)
    if not a.norm or not b.norm:
        return 0.0, ''
    if a.norm == b.norm:
        return 1.0, 'same name'
    clash = conflict(a.attrs, b.attrs)
    if clash:
        return 0.0, clash
    dot = sum(v * b.grams.get(k, 0) for k, v in a.grams.items())
    tri = dot / (a.gnorm * b.gnorm)
    shared = a.words & b.words
    union = a.words | b.words
    jac = len(shared) / len(union) if union else 0.0
    # every word of the shorter name inside the longer one ("gypsum board 5/8 type x" in a longer description)
    small, big = (a.words, b.words) if len(a.words) <= len(b.words) else (b.words, a.words)
    cover = len(small & big) / len(small) if small else 0.0
    value = 0.45 * tri + 0.25 * jac + 0.30 * cover
    same_attrs = sum(len(a.attrs[k] & b.attrs[k]) for k in a.attrs.keys() & b.attrs.keys())
    if same_attrs:
        value = min(1.0, value + 0.05 * same_attrs)
    why = 'same words' if cover == 1.0 and shared else ('shares ' + ', '.join(sorted(shared)[:4]) if shared else 'similar spelling')
    return round(value, 3), why


def best(name, candidates, *, key=lambda c: c.get('name'), limit=3, floor=0.55):
    """The closest candidates to `name`: [(score, why, candidate)], best first, at or above `floor`."""
    target = name if isinstance(name, Name) else Name(name)
    found = []
    for cand in candidates:
        cname = cand.get('_name') if isinstance(cand, dict) and isinstance(cand.get('_name'), Name) else Name(key(cand))
        s, why = score(target, cname)
        if s >= floor:
            found.append((s, why, cand))
    found.sort(key=lambda t: -t[0])
    return found[:limit]
