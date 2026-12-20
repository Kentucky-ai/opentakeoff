"""More assemblies across divisions 03-33, as US estimators build them, in a compact form.

Each part says how much of what an assembly takes per unit of its measure, in the estimator's own words ("1.1 SF of
shingles per SF of roof", "3 bags of concrete per post"): `need(amount, kind)` turns that into how much of the
item as it is sold (a 33 SF bundle, a 21 ft length, a 5 gal pail, a ton of stone) one unit of measure takes. Amounts
include the usual waste, as the rule beside each says. The parameters an estimator changes most are recipe
parameters and show in the builder.
"""
from __future__ import annotations

import re

from library_units import read_unit, sheet_sf

GRANULAR = re.compile(r'stone|gravel|sand|fill|borrow|base\b|aggregate|riprap|topsoil|bedding', re.I)
_LEN = re.compile(r"(\d+(?:\.\d+)?)\s*(?:'|ft\b|foot|feet|lf\b)", re.I)
_SF = re.compile(r'(\d+(?:\.\d+)?)\s*(sf|sq\.? ?ft|sq\b|square)', re.I)
_GAL = re.compile(r'(\d+(?:\.\d+)?)\s*(?:gal|gallon)', re.I)
_LB = re.compile(r'(\d+(?:\.\d+)?)\s*(?:lb|#)\b', re.I)
_DIMS_LEN = re.compile(r'\b\d{1,2}x\d{1,2}x(\d{1,2})\b', re.I)                      # 2x12x16 lumber: 16 ft
_ROLL_AREA = re.compile(r"(\d+(?:\.\d+)?)\s*(?:'|ft)?\s*[x×]\s*(\d+(?:\.\d+)?)\s*(?:'|ft)", re.I)   # 10'x100' roll
_BAR = re.compile(r'#\s?(\d{1,2})\b')
BAR_LB_FT = {3: 0.376, 4: 0.668, 5: 1.043, 6: 1.502, 7: 2.044, 8: 2.670, 9: 3.400, 10: 4.303, 11: 5.313}
_PACK_COUNT = re.compile(r'\b(?:ctn|carton|box|bx|case|cs|pk|pack)\s*(?:of\s*)?(\d{1,3})\b|\b(\d{1,3})\s*(?:/|per\s+)(?:ctn|carton|box|case)\b|'
                         r'\b(\d{1,3})\s*(?:pcs?|pieces|tiles)\s*(?:/|per)\s*(?:ctn|carton|box|case)\b', re.I)
_TILE_SIZE = re.compile(r'\b(\d{1,2})\s*[x×]\s*(\d{1,2})(?![\d/])(?!\s*[x×]\s*\d{1,2}(?![\d/]))', re.I)   # 2x2x5/8 tile, not 2x12x16
PACKS = ('ea', 'stick', 'length', 'piece', 'coil', 'roll', 'bundle', 'bdl', 'box', 'bx', 'pail', 'bag', 'carton', 'case',
         'kit', 'tube', 'sheet', 'pallet', 'drum', 'bucket', '')


def _u(unit):
    return read_unit(unit or '', supplier=False)[0]


def units_needed(amount, kind, unit, name):
    """Guarded: a size of 0 in a name ("0'x0' roll") gives None, never an error."""
    try:
        got = _units_needed(amount, kind, unit, name)
    except (ZeroDivisionError, ValueError, OverflowError):
        return None
    return got if got and got > 0 else None


def _units_needed(amount, kind, unit, name):
    """How many of the item, as sold in `unit` and named `name`, make `amount` of `kind` (ea, lf, sf, sy, cy, ton, lb,
    gal), or None when the item's unit cannot give that."""
    u, n = _u(unit), str(name or '')
    if amount is None or amount <= 0:
        return None
    if kind == 'ea':
        # a bag or pail that says how many it holds ("RJ45 plug, bag of 50") holds pieces; otherwise a bag, pail or tube
        # is counted one by one ("one bag per 40 SF"); a box or carton holds many, so it is not one
        if u in ('bag', 'pail', 'bucket', 'box', 'carton', 'case', 'pack'):
            import library_qty
            count = library_qty.pack_count(n)
            if count:
                return amount / count
        return amount if u in ('ea', 'set', 'pair', '', 'kit', 'each', 'unit', 'bag', 'pail', 'bucket', 'tube', 'cartridge',
                               'drum', 'sack', 'jug', 'can', 'ls', 'lot', 'job') else None
    if kind == 'lf':
        if u in ('lf', 'ft'):
            return amount
        if u in PACKS:
            m = _LEN.search(n) or _DIMS_LEN.search(n)
            if m and float(m.group(1)) > 0:
                return amount / float(m.group(1))
            m = re.search(r'(\d{2,4})\s*(?:lf|ft|\')\s*(?:coil|roll|reel|box)', n, re.I)
            if not m and u in ('roll', 'coil', 'reel', ''):
                # "PAPER TAPE 2-1/16 X 500 RL": a roll's length written without feet
                m = re.search(r'x\s*(\d{2,4})\s*(?:rl|roll|coil|reel)?\s*$|(\d{2,4})\s*(?:rl|roll|coil|reel)\b', n, re.I)
                if m:
                    return amount / float(m.group(1) or m.group(2))
            return amount / float(m.group(1)) if m else None
        return None
    if kind == 'sy':
        return units_needed(amount * 9.0, 'sf', unit, name)
    if kind == 'sf':
        base = {'sf': 1.0, 'sy': 9.0, 'sq': 100.0, 'msf': 1000.0, 'm2': 10.7639}.get(u)
        if base:
            return amount / base
        if u in PACKS:
            m = _SF.search(n)
            if m:
                word = re.sub(r'[\s.]', '', m.group(2).lower())
                size = float(m.group(1)) * (100.0 if word in ('sq', 'square') else 1.0)     # "2 SQ roll" is 200 SF
                return amount / size if size else None
            sf = sheet_sf(n)
            if sf and u in ('sheet', 'ea', '', 'piece'):
                return amount / sf
            m = _ROLL_AREA.search(n)
            if m and u in ('roll', 'ea', '', 'bundle', 'carton'):
                return amount / (float(m.group(1)) * float(m.group(2)))
            # tiles by the carton: "2X2 ... CTN 16", "12x24 porcelain, box of 8"
            count = _PACK_COUNT.search(n)
            tile = _TILE_SIZE.search(n)
            if count and tile and u in ('carton', 'box', 'case', 'ea', '', 'pack', 'bundle'):
                a_, b_ = float(tile.group(1)), float(tile.group(2))
                each = a_ * b_ if max(a_, b_) <= 4 else a_ * b_ / 144.0          # 2x2 ft panels, 12x24 in tiles
                pieces = float(next(g for g in count.groups() if g))
                return amount / (each * pieces) if each and pieces else None
            # a roll by width x length with no marks: "TPO 60 mil, 10 x 100"
            m = re.search(r'\b(\d{1,2}(?:\.\d+)?)\s*[x×]\s*(\d{2,4})\b(?!\s*(?:in|")\b)', n, re.I)
            if m and u in ('roll', 'ea', '') and float(m.group(2)) >= 25 and (u == 'roll' or re.search(
                    r'roll|\brl\b|membrane|wrap|fabric|felt|sheet|poly|vapor|underlayment|geo|tpo|epdm|pvc|mod|barrier|shield', n, re.I)):
                return amount / (float(m.group(1)) * float(m.group(2)))
            # one piece by inches: a batt "15 in x 93 in" sold each
            m = re.search(r'(\d{1,3}(?:\.\d+)?)\s*(?:in|")\s*[x×]\s*(\d{1,3}(?:\.\d+)?)\s*(?:in|")', n, re.I)
            if m and u in ('ea', 'piece', 'pc', ''):
                return amount / (float(m.group(1)) * float(m.group(2)) / 144.0)
            if sf:
                return amount / sf
        return None
    if kind == 'cy':
        if u == 'cy':
            return amount
        if u == 'cf':
            return amount * 27.0
        if u == 'ton' and GRANULAR.search(n):
            return amount * 1.4
        return None
    if kind == 'ton':
        if u == 'ton':
            return amount
        if u == 'cy' and GRANULAR.search(n):
            return amount / 1.4
        if u == 'lb':
            return amount * 2000.0
        return None
    if kind == 'lb':
        got = {'lb': amount, 'ton': amount / 2000.0, 'cwt': amount / 100.0}.get(u)
        if got is not None:
            return got
        bar, length = _BAR.search(n), _LEN.search(n)
        if u in ('ea', 'stick', 'length', 'piece', '') and bar and length and int(bar.group(1)) in BAR_LB_FT:
            return amount / (BAR_LB_FT[int(bar.group(1))] * float(length.group(1)))      # #4 rebar 20' stick: 13.4 lb
        if u == 'lf' and bar and int(bar.group(1)) in BAR_LB_FT:
            return amount / BAR_LB_FT[int(bar.group(1))]
        return None
    if kind in ('day', 'hr', 'week'):
        hours = {'hr': 1.0, 'day': 8.0, 'week': 40.0, 'month': 160.0}
        if u in hours:
            return amount * hours[kind] / hours[u]           # a rental priced by the day, week or month
        return None
    if kind == 'gal':
        if u == 'gal':
            return amount
        if u in PACKS:
            m = _GAL.search(n)
            return amount / float(m.group(1)) if m else None
        return None
    return None


def need(amount, kind):
    """A part's cover: measure units one item unit serves, from `amount` of `kind` per unit of measure."""
    def cover(p, unit, name):
        a = amount(p) if callable(amount) else amount
        n = units_needed(a, kind, unit, name)
        return 1.0 / n if n else None
    return cover


def P(default, label, unit='', read=()):
    return {'default': default, 'label': label, 'unit': unit, 'read': read}


BASIS = {'count': 'count', 'area': 'area_sf', 'linear': 'perimeter_lf', 'volume': 'volume_cy'}


def recipe(rid, name, trade, measure, detect, parts, params=None):
    """parts: (key, find phrases, amount, kind, rule[, options]); the first part is the one the assembly is built
    around. Options: optional (default True after the first), avoid (regex), prefer (regex)."""
    comps = []
    for i, part in enumerate(parts):
        key, find, amount, kind, rule = part[:5]
        opt = part[5] if len(part) > 5 else {}
        comp = {'key': key, 'role': opt.get('role', key), 'find': find, 'basis': BASIS[measure], 'waste': 0.0,
                'cover': need(amount, kind), 'rule': rule, 'waste_in_rule': True}
        if i > 0 and opt.get('optional', True):
            comp['optional'] = True
        for k in ('avoid', 'prefer', 'like_primary', 'match_size'):
            if k in opt:
                comp[k] = opt[k]
        comps.append(comp)
    return {'id': rid, 'name': name, 'trade': trade, 'measure': measure, 'primary': parts[0][0], 'detect': detect,
            'params': params or {}, 'components': comps}


RECIPES = [
    # ── 03 concrete ──────────────────────────────────────────────────────────────────────────────────────────────
    recipe('cip_wall', 'Concrete wall {thick}": {concrete}', 'concrete', 'area', r'ready[- ]?mix|concrete \d{4}|\d{4} ?psi', [
        ('concrete', ['ready-mix concrete', 'concrete'], lambda p: p['thick'] / 12.0 / 27.0 * 1.05, 'cy', '{thick}" thick / 27 + 5%',
         {'avoid': r'block|cmu|mix 80|bag|pump|form|sealer|cure'}),
        ('rebar', ['rebar #4', 'rebar'], 2.8, 'lb', '#4 at 12" each way, two mats, with laps: 2.8 lb per SF', {'prefer': r'#4'}),
        ('form', ['plyform', 'form panel', 'plywood form'], 2.0 / 4.0, 'sf', 'both faces = 2 SF of form, 4 uses: 0.5 SF',
         {'avoid': r'tube|footing'}),
        ('tie', ['snap tie', 'form tie'], 0.25, 'ea', 'ties at 2 ft x 2 ft: 1 per 4 SF'),
    ], {'thick': P(12, 'Wall thickness', 'in', (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:thick\s*)?(?:cip\s*)?wall',))}),
    recipe('grade_beam', 'Grade beam {width}x{depth}: {concrete}', 'concrete', 'linear', r'ready[- ]?mix|concrete \d{4}|\d{4} ?psi', [
        ('concrete', ['ready-mix concrete', 'concrete'], lambda p: p['width'] * p['depth'] / 144.0 / 27.0 * 1.05, 'cy',
         'width x depth / 27 + 5%', {'avoid': r'block|cmu|mix 80|bag|pump|form|sealer|cure'}),
        ('bars', ['rebar #8', 'rebar #6', 'rebar #5'], lambda p: p['bars'] * 2.67 * 1.1, 'lb', '{bars} continuous #8 + 10% laps',
         {'prefer': r'#8'}),
        ('stirrups', ['rebar #4'], lambda p: ((p['width'] - 4) + (p['depth'] - 4)) * 2 / 12.0 * 0.668, 'lb',
         '#4 stirrups at 12" around the beam', {'prefer': r'#4', 'avoid': r'#[5-9]'}),
        ('form', ['plyform', 'form panel', 'plywood form'], lambda p: 2 * p['depth'] / 12.0 / 4.0, 'sf', 'two sides, 4 uses',
         {'avoid': r'tube'}),
    ], {'width': P(24, 'Beam width', 'in', (r'(\d{2})\s*x\s*\d{2}',)), 'depth': P(36, 'Beam depth', 'in', (r'\d{2}\s*x\s*(\d{2})',)),
        'bars': P(4, 'Continuous bars', 'bars')}),
    recipe('pier', 'Pier {dia}" x {deep} ft: {tube}', 'concrete', 'count', r'sonotube|fiber tube|tube form|pier', [
        ('tube', ['fiber tube form', 'sonotube', 'tube form'], lambda p: p['deep'], 'lf', 'tube length = pier depth'),
        ('concrete', ['ready-mix concrete', 'concrete'], lambda p: 3.1416 * (p['dia'] / 24.0) ** 2 * p['deep'] / 27.0 * 1.10, 'cy',
         'area x depth / 27 + 10%', {'avoid': r'block|cmu|mix 80|bag|pump|form'}),
        ('vert', ['rebar #8', 'rebar #6'], lambda p: p['verts'] * p['deep'] * 2.67, 'lb', '{verts} vertical #8 full depth', {'prefer': r'#8'}),
        ('ties', ['rebar #4'], lambda p: p['deep'] * (3.1416 * (p['dia'] - 6) / 12.0 + 0.8) * 0.668, 'lb', '#4 ties at 12"',
         {'prefer': r'#4', 'avoid': r'#[5-9]'}),
        ('bolt', ['anchor bolt'], 4, 'ea', 'four anchor bolts per column base', {'avoid': r'pemb'}),
    ], {'dia': P(24, 'Pier diameter', 'in', (r'(\d{2})\s*(?:"|in(?:ch)?)',)), 'deep': P(8, 'Pier depth', 'ft', (r'x\s*(\d{1,2})\s*(?:ft|\')',)),
        'verts': P(8, 'Vertical bars', 'bars')}),
    recipe('curb_gutter', 'Curb and gutter: {concrete}', 'sitework', 'linear', r'ready[- ]?mix|concrete \d{4}|\d{4} ?psi', [
        ('concrete', ['ready-mix concrete 3500', 'ready-mix concrete', 'concrete'], lambda p: p['section'] / 27.0 * 1.05, 'cy',
         '{section} SF section / 27 + 5%', {'avoid': r'block|cmu|mix 80|bag|pump|form'}),
        ('base', ['crushed stone base', 'aggregate base', 'crushed stone'], lambda p: 0.5 * 2.5 / 27.0 * 1.4 * 1.05, 'ton',
         '6" x 30" base, 1.4 ton/CY'),
        ('rebar', ['rebar #4', 'rebar'], 1.4, 'lb', 'two continuous #4 + 5%', {'prefer': r'#4'}),
    ], {'section': P(2.0, 'Curb and gutter section', 'SF')}),
    # ── 04 masonry ───────────────────────────────────────────────────────────────────────────────────────────────
    recipe('brick_veneer', 'Brick veneer: {brick}', 'masonry', 'area', r'face brick|modular brick|brick', [
        ('brick', ['face brick', 'modular brick', 'brick'], lambda p: p['per_sf'] * 1.05, 'ea', '{per_sf} brick per SF + 5%',
         {'avoid': r'tie|mortar|vent|weep|flashing'}),
        ('mortar', ['masonry mortar', 'mortar type n', 'mortar'], lambda p: p['per_sf'] / 125.0, 'ea', 'one 80 lb bag per 125 brick',
         {'avoid': r'net|grout'}),
        ('tie', ['veneer tie', 'brick tie', 'wall tie'], 1 / 2.67, 'ea', 'one tie per 2.67 SF (16" x 24")'),
    ], {'per_sf': P(6.75, 'Modular brick', 'per SF')}),
    # ── 05 metals ────────────────────────────────────────────────────────────────────────────────────────────────
    recipe('pan_stair', 'Pan stair per riser: {pan}', 'structural steel', 'count', r'stair tread|pan stair|stair pan', [
        ('pan', ['steel pan stair tread', 'stair pan', 'pan tread'], 1, 'ea', 'one pan per riser'),
        ('stringer', ['stair stringer', 'channel c12'], 2.2, 'lf', 'two stringers, 13" of slope per riser'),
        ('fill', ['ready-mix concrete 3000', 'ready-mix concrete'], 0.016, 'cy', 'pan fill 1-3/4" + 10%', {'avoid': r'bag|mix 80'}),
        ('rail', ['pipe handrail', 'handrail'], 2.2, 'lf', 'rail on both sides, 1.1 LF of slope per riser'),
    ]),
    recipe('guardrail', 'Pipe guardrail: {rail}', 'structural steel', 'linear', r'handrail|guardrail|pipe rail', [
        ('rail', ['pipe handrail', 'pipe rail', 'handrail'], 2.1, 'lf', 'top and mid rail + 5%', {'avoid': r'post|flange|bracket'}),
        ('post', ['rail post', 'pipe rail post', 'post'], 0.2, 'ea', 'posts at 5 ft', {'avoid': r'cap|line post|fence'}),
        ('flange', ['base flange', 'rail base flange', 'flange'], 0.2, 'ea', 'one flange per post'),
    ]),
    recipe('embed', 'Embed plate: {plate}', 'structural steel', 'count', r'embed|steel plate|bearing plate', [
        ('plate', ['steel plate', 'embed plate'], lambda p: p['w'] * p['h'] * p['t'] * 0.2836, 'lb', 'w x h x t x 0.2836 lb/cu in'),
        ('stud', ['headed anchor stud', 'headed stud', 'anchor stud'], 4, 'ea', 'one stud at each corner'),
    ], {'w': P(8, 'Plate width', 'in', (r'(\d{1,2})\s*x\s*\d{1,2}\s*x',)), 'h': P(8, 'Plate height', 'in', (r'\d{1,2}\s*x\s*(\d{1,2})\s*x',)),
        't': P(0.5, 'Plate thickness', 'in')}),
    # ── 06 wood and casework ─────────────────────────────────────────────────────────────────────────────────────
    recipe('base_cab', 'Base cabinets: {cab}', 'casework', 'linear', r'base cabinet', [
        ('cab', ['base cabinet'], 1.0, 'lf', 'one LF of cabinet per LF of run'),
        ('pull', ['cabinet pull', 'pull', 'knob'], 0.67, 'ea', 'one door or drawer front per 18"'),
        ('hinge', ['concealed hinge', 'cabinet hinge', 'hinge'], 0.67, 'ea', 'doors on half the run, 2 hinges each',
         {'avoid': r'door hinge|butt|4\.5'}),
        ('slide', ['drawer slide'], 0.33, 'ea', 'one pair per 36" of drawers'),
    ]),
    recipe('wall_cab', 'Wall cabinets: {cab}', 'casework', 'linear', r'wall cabinet|upper cabinet', [
        ('cab', ['wall cabinet', 'upper cabinet'], 1.0, 'lf', 'one LF of cabinet per LF of run'),
        ('pull', ['cabinet pull', 'pull', 'knob'], 0.67, 'ea', 'one door per 18"'),
        ('hinge', ['concealed hinge', 'cabinet hinge', 'hinge'], 1.33, 'ea', '0.67 doors x 2 hinges', {'avoid': r'door hinge|butt|4\.5'}),
    ]),
    recipe('countertop', 'Countertop: {top}', 'casework', 'linear', r'countertop|counter top', [
        ('top', ['laminate countertop', 'countertop', 'solid surface'], 1.05, 'lf', '+5% for cutouts and end cuts',
         {'avoid': r'adhesive|sealant|bracket'}),
        ('seal', ['silicone sealant', 'sealant'], 0.1, 'ea', 'one tube per 10 LF', {'avoid': r'firestop|butyl'}),
        ('glue', ['construction adhesive'], 0.05, 'ea', 'one tube per 20 LF'),
    ]),
    recipe('truss', 'Roof truss: {truss}', 'carpentry', 'count', r'\btruss', [
        ('truss', ['roof truss', 'truss'], 1, 'ea', 'one truss', {'avoid': r'tie|clip|hanger'}),
        ('tie', ['hurricane tie', 'h2.5', 'rafter tie'], 2, 'ea', 'one tie at each bearing'),
        ('brace', ['lateral bracing', '2x4x16', '2x4'], lambda p: p['rows'] * p['oc'], 'lf', '{rows} rows of bracing x {oc} ft spacing',
         {'prefer': r'2x4'}),
    ], {'rows': P(3, 'Rows of lateral bracing', 'rows'), 'oc': P(2, 'Truss spacing', 'ft')}),
    recipe('roof_sheathing', 'Roof sheathing: {panel}', 'carpentry', 'area', r'\bosb\b|plywood|sheathing', [
        ('panel', ['roof sheathing', 'osb', 'plywood sheathing'], 1.05, 'sf', 'roof area + 5%', {'avoid': r'clip|wall|subfloor'}),
        ('clip', ['h-clip', 'panel clip', 'h clip'], 4 / 32.0, 'ea', '4 clips per sheet'),
        ('nail', ['ring shank nail', '8d nail', 'nail'], 70 / 32.0 * 1.05, 'ea', '70 nails per sheet + 5%', {'avoid': r'roofing|coil'}),
    ]),
    recipe('blocking', 'Blocking: {block}', 'carpentry', 'linear', r'blocking|2x6|2x8|2x10', [
        ('block', ['blocking', '2x6', '2x8'], 1.05, 'lf', '+5% cuts', {'avoid': r'screw|nail'}),
        ('screw', ['construction screw', 'wood screw'], 1.5, 'ea', 'two screws at each stud at 16"'),
    ]),
    # ── 07 roofing, insulation, firestopping, EIFS ───────────────────────────────────────────────────────────────
    recipe('shingle_roof', 'Shingle roof: {shingle}', 'roofing', 'area', r'shingle', [
        ('shingle', ['architectural shingle', 'shingle'], 1.10, 'sf', '3 bundles per square + 10% waste',
         {'avoid': r'starter|ridge|hip|nail|underlayment'}),
        ('underlay', ['synthetic underlayment', 'roofing underlayment', 'underlayment'], 1.10, 'sf', 'roof area + 10% laps',
         {'avoid': r'ice|water shield|high temp'}),
        ('nail', ['roofing nail', 'coil nail'], 3.4, 'ea', '4 nails per shingle, about 80 per square + 5%'),
    ]),
    recipe('eave', 'Eave edge: {drip}', 'roofing', 'linear', r'drip edge|eave', [
        ('drip', ['drip edge'], 1.05, 'lf', '+5% laps'),
        ('ice', ['ice and water shield', 'ice & water'], 3.0 * 1.10, 'sf', '3 ft wide at the eave + 10%'),
        ('starter', ['starter strip', 'starter shingle'], 1.05, 'lf', '+5%'),
    ]),
    recipe('ridge', 'Hip and ridge: {cap}', 'roofing', 'linear', r'ridge|hip', [
        ('cap', ['hip and ridge cap', 'ridge cap shingle', 'ridge cap'], 1.0, 'lf', 'one bundle covers its stated LF',
         {'avoid': r'vent|metal|24 ga|26 ga'}),
        ('vent', ['ridge vent'], 1.0, 'lf', 'continuous ridge vent'),
    ]),
    recipe('standing_seam', 'Standing seam roof: {panel}', 'roofing', 'area', r'standing seam|metal roof panel', [
        ('panel', ['standing seam panel', 'standing seam', 'metal roof panel'], 1.08, 'sf', '+8% laps, trim cuts and waste',
         {'avoid': r'clip|ridge|trim'}),
        ('underlay', ['high temp underlayment', 'roof underlayment', 'underlayment'], 1.05, 'sf', '+5% laps', {'prefer': r'high temp'}),
        ('clip', ['standing seam clip', 'panel clip'], 1 / 2.67, 'ea', 'clips at 24" on 16" panels', {'avoid': r'h-clip'}),
        ('screw', ['pancake head screw', 'clip screw'], 0.75, 'ea', 'two screws per clip'),
    ]),
    recipe('metal_ridge', 'Metal ridge: {cap}', 'roofing', 'linear', r'ridge cap', [
        ('cap', ['ridge cap 24 ga', 'metal ridge cap', 'ridge cap'], 1.05, 'lf', '+5% end laps', {'avoid': r'shingle|bundle|hip'}),
        ('tape', ['butyl tape', 'butyl sealant tape'], 2.0, 'lf', 'a line each side of the ridge'),
        ('rivet', ['pop rivet', 'rivet'], 1.0, 'ea', 'rivets at 12"'),
    ]),
    recipe('firestop_pen', 'Firestop penetration: {sealant}', 'waterproofing', 'count', r'firestop', [
        ('sealant', ['firestop sealant', 'firestop caulk'], 1, 'ea', 'one tube packs both faces'),
        ('collar', ['firestop collar'], 1, 'ea', 'one collar per plastic pipe'),
        ('safing', ['mineral wool safing', 'mineral wool', 'safing'], 1.0, 'sf', '1 SF of packing'),
    ]),
    recipe('eifs', 'EIFS: {board}', 'siding', 'area', r'\beps\b|eifs|insulation board', [
        ('board', ['eps insulation board', 'eps board', 'eps'], 1.05, 'sf', '+5% cut waste'),
        ('base', ['eifs base coat', 'base coat adhesive', 'base coat'], 1 / 60.0 + 1 / 90.0, 'ea', 'adhesive 1 bag per 60 SF + base 1 per 90 SF'),
        ('mesh', ['fiberglass mesh', 'eifs mesh', 'reinforcing mesh'], 1.10, 'sf', '+10% laps'),
        ('finish', ['eifs finish', 'sand finish', 'finish coat'], 1 / 90.0, 'ea', 'one pail per 90 SF'),
    ]),
    # ── 08 openings ──────────────────────────────────────────────────────────────────────────────────────────────
    recipe('coil_door', 'Overhead coil door: {door}', 'doors', 'count', r'coil door|rolling door|overhead door', [
        ('door', ['overhead coil door', 'coiling door', 'rolling door'], 1, 'ea', 'one door', {'avoid': r'motor|operator|photo|button|eye'}),
        ('motor', ['motor operator', 'door operator', 'operator'], 1, 'ea', 'one operator'),
        ('eye', ['photo eye', 'safety kit', 'safety edge'], 1, 'ea', 'one safety kit'),
        ('button', ['push button station', 'push button', 'control station'], 1, 'ea', 'one station'),
    ]),
    # ── 09 finishes ──────────────────────────────────────────────────────────────────────────────────────────────
    recipe('gyp_ceiling', 'Gypsum board ceiling: {board}', 'drywall', 'area', r'gyp|gypsum|drywall', [
        ('board', ['gypsum board', 'drywall', 'gyp board'], 1.05, 'sf', 'ceiling area + 5%', {'avoid': r'screw|tape|compound|track|stud'}),
        ('furring', ['hat furring channel', 'furring channel', 'hat channel'], 0.525, 'lf', 'channels at 24" = 0.5 LF/SF + 5%'),
        ('screw', ['drywall screw', 'screw type s'], 40 / 32.0 * 1.04, 'ea', 'about 40 screws per 32 SF sheet'),
        ('mud', ['joint compound'], 1 / 500.0, 'ea', 'one box per 500 SF'),
        ('tape', ['paper joint tape', 'joint tape', 'paper tape'], 0.4, 'lf', '0.37 LF per SF + waste'),
    ]),
    recipe('epoxy_floor', 'Epoxy floor: {body}', 'flooring', 'area', r'epoxy', [
        ('body', ['epoxy body coat', 'epoxy floor coating', 'epoxy'], 1 / 100.0, 'gal', '100 SF per gallon at 16 mils',
         {'avoid': r'primer|cove|mortar|grout'}),
        ('primer', ['epoxy primer', 'epoxy floor primer'], 1 / 200.0, 'gal', '200 SF per gallon'),
        ('top', ['polyaspartic topcoat', 'urethane topcoat', 'topcoat'], 1 / 170.0, 'gal', 'about 170 SF per gallon'),
        ('quartz', ['quartz broadcast', 'broadcast aggregate', 'quartz'], 0.5, 'lb', 'broadcast to rejection: 0.5 lb/SF'),
    ]),
    recipe('resin_cove', 'Resinous cove base: {mortar}', 'flooring', 'linear', r'cove', [
        ('mortar', ['epoxy cove base mortar', 'cove mortar', 'cove base'], 0.2, 'gal', '4" radius cove: 0.18 gal per LF + 10%',
         {'avoid': r'strip|vinyl|rubber'}),
        ('top', ['polyaspartic topcoat', 'topcoat'], 0.6 / 170.0, 'gal', '0.6 SF of face per LF'),
        ('strip', ['cove termination strip', 'termination strip', 'cove strip'], 1.05, 'lf', '+5% laps'),
    ]),
    # ── 10 specialties, 11 equipment, 12 furnishings ─────────────────────────────────────────────────────────────
    recipe('locker', 'Locker: {locker}', 'specialties', 'count', r'locker', [
        ('locker', ['metal locker', 'locker'], 1, 'ea', 'one locker', {'avoid': r'plate|top|base|bench'}),
        ('plate', ['number plate', 'locker number'], 1, 'ea', 'one plate per locker'),
        ('top', ['sloped top', 'locker top'], 1, 'ea', 'one top per locker'),
    ]),
    recipe('hood', 'Kitchen hood: {hood}', 'specialties', 'linear', r'exhaust hood|kitchen hood|type i hood', [
        ('hood', ['exhaust hood', 'type i hood', 'kitchen hood'], 1.0, 'lf', 'per LF of hood', {'avoid': r'filter|nozzle|fan'}),
        ('nozzle', ['fire suppression nozzle', 'suppression nozzle', 'nozzle'], 1 / 3.0, 'ea', 'one nozzle per 3 LF'),
        ('filter', ['baffle filter', 'hood filter'], 0.6, 'ea', '20" filters: 0.6 per LF'),
        ('fan', ['upblast exhaust fan', 'upblast fan'], 0.1, 'ea', 'one fan per 10 LF'),
    ]),
    recipe('three_comp', 'Three compartment sink: {sink}', 'plumbing', 'count', r'three compartment|3 compartment', [
        ('sink', ['three compartment sink', '3 compartment sink'], 1, 'ea', 'one sink'),
        ('faucet', ['pre-rinse faucet', 'pre-rinse'], 1, 'ea', 'one pre-rinse'),
        ('trap', ['grease interceptor', 'grease trap'], 1, 'ea', 'one interceptor per sink line'),
    ]),
    recipe('walk_in', 'Walk-in cooler {w}x{l}: {panel}', 'mechanical', 'count', r'walk-in|walk in', [
        ('panel', ['walk-in cooler panel', 'cooler panel', 'insulated panel'], lambda p: 2 * (p['w'] + p['l']) * p['h'] + p['w'] * p['l'], 'sf',
         'walls 2 x (w + l) x height + ceiling', {'avoid': r'door|coil|condensing'}),
        ('door', ['walk-in cooler door', 'cooler door'], 1, 'ea', 'one door'),
        ('cond', ['walk-in condensing unit', 'condensing unit'], 1, 'ea', 'one unit', {'avoid': r'split'}),
        ('coil', ['walk-in evaporator', 'evaporator coil'], 1, 'ea', 'one coil'),
    ], {'w': P(8, 'Box width', 'ft', (r'(\d{1,2})\s*x\s*\d{1,2}',)), 'l': P(10, 'Box length', 'ft', (r'\d{1,2}\s*x\s*(\d{1,2})',)),
        'h': P(7.5, 'Box height', 'ft')}),
    recipe('mini_blind', 'Mini blinds: {blind}', 'specialties', 'area', r'mini blind|horizontal blind', [
        ('blind', ['mini blind', 'horizontal blind'], 1.0, 'sf', 'priced per SF of window', {'avoid': r'bracket|valance'}),
        ('bracket', ['mini blind bracket', 'mounting bracket', 'bracket'], 2 / 15.0, 'ea', 'two brackets per 15 SF window'),
        ('valance', ['valance'], 3 / 15.0, 'lf', '3 ft valance per 15 SF window'),
    ]),
    recipe('roller_shade', 'Roller shade {w}x{h}: {fabric}', 'specialties', 'count', r'roller shade|shade fabric', [
        ('fabric', ['roller shade fabric', 'roller shade', 'shade fabric'], lambda p: p['w'] * p['h'], 'sf', 'width x height',
         {'avoid': r'bracket|fascia|clutch'}),
        ('bracket', ['clutch bracket', 'shade bracket', 'bracket set'], 1, 'ea', 'one bracket set'),
        ('fascia', ['fascia'], lambda p: p['w'], 'lf', 'equals shade width'),
    ], {'w': P(3, 'Shade width', 'ft', (r'(\d)x\d',)), 'h': P(5, 'Shade height', 'ft', (r'\dx(\d)',))}),
    recipe('drapery_track', 'Drapery track: {track}', 'specialties', 'linear', r'drapery track|curtain track', [
        ('track', ['drapery track', 'curtain track'], 1.0, 'lf', 'per LF of track', {'avoid': r'glide|carrier|bracket'}),
        ('glide', ['glide carrier', 'drapery glide', 'carrier'], 3.0, 'ea', 'one carrier per 4"'),
        ('bracket', ['ceiling bracket', 'track bracket'], 0.5, 'ea', 'brackets at 24"'),
    ]),
    # ── 13 special construction, 14 conveying ────────────────────────────────────────────────────────────────────
    recipe('pemb_frame', 'Pre-engineered frame: {frame}', 'structural steel', 'area', r'pre-engineered|pemb|metal building', [
        ('frame', ['pre-engineered frame', 'frame and secondary', 'metal building package'], lambda p: p['psf'], 'lb',
         'about {psf} lb of steel per SF of floor', {'avoid': r'panel|insulation|screw|bolt'}),
        ('bolt', ['anchor bolt'], lambda p: 4.0 / p['bay_sf'], 'ea', 'four bolts per column, one column per {bay_sf} SF'),
    ], {'psf': P(4.2, 'Steel weight', 'lb per SF'), 'bay_sf': P(400, 'Floor area per column', 'SF')}),
    recipe('pemb_roof', 'Metal building roof: {panel}', 'roofing', 'area', r'pemb roof|roof panel', [
        ('panel', ['pemb roof panel', 'roof panel', 'r-panel'], 1.05, 'sf', '+5% slope, laps and overhang', {'avoid': r'wall|insulation'}),
        ('insul', ['blanket insulation 6', 'faced blanket insulation', 'blanket insulation'], 1.05, 'sf', '+5% laps', {'prefer': r'6'}),
        ('screw', ['self-drilling panel screw', 'panel screw', 'self-drilling screw'], 1.1, 'ea', 'at each purlin and side lap'),
    ]),
    recipe('pemb_wall', 'Metal building wall: {panel}', 'siding', 'area', r'wall panel', [
        ('panel', ['pemb wall panel', 'wall panel'], 1.05, 'sf', '+5% laps and cuts', {'avoid': r'roof|insulation'}),
        ('insul', ['blanket insulation 4', 'faced blanket insulation', 'blanket insulation'], 1.05, 'sf', '+5% laps', {'prefer': r'4'}),
        ('screw', ['self-drilling panel screw', 'panel screw', 'self-drilling screw'], 1.0, 'ea', 'at each girt and side lap'),
    ]),
    recipe('elevator_stop', 'Elevator per stop: {package}', 'specialties', 'count', r'elevator', [
        ('package', ['hydraulic elevator package', 'elevator package', 'hydraulic elevator'], lambda p: 1.0 / p['stops'], 'ea',
         'one package shared by {stops} stops', {'avoid': r'pit|ladder|sump|interlock'}),
        ('entrance', ['hoistway entrance', 'elevator entrance'], 1, 'ea', 'one entrance per stop'),
        ('hall', ['hall push button', 'hall station', 'hall fixture'], 1, 'ea', 'one hall station per stop'),
        ('cop', ['car operating panel'], lambda p: 1.0 / p['stops'], 'ea', 'one panel per car'),
        ('cab', ['elevator cab interior', 'cab interior'], lambda p: 1.0 / p['stops'], 'ea', 'one cab per car'),
    ], {'stops': P(2, 'Stops', 'stops', (r'(\d)\s*stop',))}),
    recipe('elevator_extra_stop', 'Additional elevator stop: {entrance}', 'specialties', 'count', r'hoistway entrance', [
        ('entrance', ['hoistway entrance', 'elevator entrance'], 1, 'ea', 'one entrance'),
        ('hall', ['hall push button', 'hall station', 'hall fixture'], 1, 'ea', 'one hall station'),
        ('interlock', ['door interlock', 'interlock'], 1, 'ea', 'one interlock per landing door'),
    ]),
    recipe('elevator_pit', 'Elevator pit: {ladder}', 'specialties', 'count', r'pit ladder|elevator sump', [
        ('ladder', ['pit ladder'], 1, 'ea', 'one ladder per pit'),
        ('pump', ['elevator sump pump', 'sump pump'], 1, 'ea', 'one pump per pit'),
    ]),
    # ── 21 fire suppression ──────────────────────────────────────────────────────────────────────────────────────
    recipe('sprinkler_branch', 'Sprinkler branch line: {pipe}', 'fire sprinkler', 'linear', r'schedule 10|sch\.? ?10|black pipe|sprinkler pipe', [
        ('pipe', ['schedule 10 black pipe 1 inch', 'black pipe 1', 'sprinkler pipe'], 1.0, 'lf', 'run length', {'prefer': r'\b1 ?(?:"|in)'}),
        ('hanger', ['hanger ring 1', 'hanger ring', 'pipe hanger'], 0.1, 'ea', 'hangers at 10 ft', {'prefer': r'\b1 ?(?:"|in)'}),
        ('head', ['pendent sprinkler head', 'sprinkler head'], lambda p: 1.0 / p['head_ft'], 'ea', 'heads at about {head_ft} ft',
         {'prefer': r'pendent'}),
        ('tee', ['threaded tee', 'tee 1'], lambda p: 1.0 / p['head_ft'], 'ea', 'one tee per head', {'prefer': r'\b1 ?(?:"|in)'}),
        ('esc', ['escutcheon'], lambda p: 1.0 / p['head_ft'], 'ea', 'one per head'),
    ], {'head_ft': P(12.5, 'Head spacing along the line', 'ft')}),
    recipe('fdc', 'Fire department connection: {fdc}', 'fire sprinkler', 'count', r'fire department connection|\bfdc\b', [
        ('fdc', ['fire department connection', 'fdc'], 1, 'ea', 'one FDC'),
        ('check', ['check valve 4', 'check valve'], 1, 'ea', 'one check valve', {'prefer': r'\b4'}),
        ('drip', ['ball drip'], 1, 'ea', 'one ball drip'),
    ]),
    # ── 22 plumbing ──────────────────────────────────────────────────────────────────────────────────────────────
    recipe('wall_wc', 'Wall hung water closet: {bowl}', 'plumbing', 'count', r'water closet|toilet', [
        ('bowl', ['wall hung water closet', 'water closet'], 1, 'ea', 'one bowl', {'avoid': r'carrier|seat|valve|supply'}),
        ('carrier', ['water closet carrier', 'carrier'], 1, 'ea', 'one carrier'),
        ('valve', ['flush valve', 'flushometer'], 1, 'ea', 'one flushometer'),
        ('seat', ['open-front seat', 'toilet seat', 'seat'], 1, 'ea', 'one seat'),
        ('stop', ['supply stop', 'angle stop'], 1, 'ea', 'one stop'),
    ]),
    recipe('water_heater', 'Water heater: {heater}', 'plumbing', 'count', r'water heater', [
        ('heater', ['electric water heater', 'water heater'], 1, 'ea', 'one heater'),
        ('tank', ['expansion tank'], 1, 'ea', 'one tank'),
        ('relief', ['t&p relief valve', 'relief valve'], 1, 'ea', 'one valve'),
        ('union', ['dielectric union'], 2, 'ea', 'one on hot, one on cold'),
    ]),
    # ── 23 HVAC ──────────────────────────────────────────────────────────────────────────────────────────────────
    recipe('split_system', 'Split system: {cu}', 'mechanical', 'count', r'condensing unit|split system', [
        ('cu', ['split system condensing unit', 'condensing unit'], 1, 'ea', 'one condensing unit', {'avoid': r'walk-in|pad'}),
        ('ahu', ['fan coil air handler', 'air handler', 'fan coil'], 1, 'ea', 'one air handler'),
        ('lineset', ['refrigerant line set', 'line set'], lambda p: p['run'], 'lf', '{run} ft average run'),
        ('pump', ['condensate pump'], 1, 'ea', 'one pump'),
        ('pad', ['condenser pad', 'equipment pad'], 1, 'ea', 'one pad'),
    ], {'run': P(30, 'Line set run', 'ft')}),
    recipe('exhaust_fan', 'Exhaust fan: {fan}', 'mechanical', 'count', r'exhaust fan|inline fan', [
        ('fan', ['inline exhaust fan', 'exhaust fan'], 1, 'ea', 'one fan', {'avoid': r'upblast|hood'}),
        ('damper', ['backdraft damper'], 1, 'ea', 'one damper'),
        ('duct', ['galvanized round duct', 'round duct', 'spiral duct'], lambda p: p['run'], 'lf', '{run} ft average duct run'),
        ('cap', ['exhaust wall cap', 'wall cap', 'roof cap'], 1, 'ea', 'one cap'),
    ], {'run': P(20, 'Duct run', 'ft')}),
    # ── 26 electrical ────────────────────────────────────────────────────────────────────────────────────────────
    recipe('panelboard', 'Panelboard: {panel}', 'electrical', 'count', r'panelboard', [
        ('panel', ['panelboard'], 1, 'ea', 'one panelboard', {'avoid': r'breaker'}),
        ('main', ['main breaker'], 1, 'ea', 'one main breaker'),
        ('branch', ['branch breaker', '20a 1 pole', 'breaker 20a'], lambda p: p['branches'], 'ea', '{branches} branch breakers'),
    ], {'branches': P(24, 'Branch breakers', 'EA')}),
    recipe('troffer', 'Light fixture with whip: {fixture}', 'electrical', 'count', r'troffer|light fixture|luminaire|\bled\b', [
        ('fixture', ['led troffer', 'troffer', 'light fixture'], 1, 'ea', 'one fixture', {'avoid': r'whip|cable|connector'}),
        ('mc', ['mc cable 12/2', 'mc cable'], lambda p: p['whip'], 'lf', '{whip} ft whip'),
        ('conn', ['mc cable connector', 'mc connector'], 2, 'ea', 'one at each end of the whip'),
    ], {'whip': P(6, 'Whip length', 'ft')}),
    # ── 31-33 site ───────────────────────────────────────────────────────────────────────────────────────────────
    recipe('select_fill', 'Select fill over fabric: {fill}', 'sitework', 'volume', r'select fill|borrow|structural fill', [
        ('fill', ['select fill', 'gravel borrow', 'structural fill'], 1.5, 'ton', '1.4 ton per loose CY + compaction', {'avoid': r'topsoil'}),
        ('fabric', ['geotextile separator', 'geotextile', 'separator fabric'], lambda p: 27.0 / p['depth'] / 9.0 * 1.1, 'sy',
         '{depth} ft deep: fabric per CY + 10% laps', {'avoid': r'silt'}),
    ], {'depth': P(3, 'Fill depth', 'ft')}),
    recipe('trench_bed', 'Pipe trench bedding: {sand}', 'sitework', 'linear', r'sand bedding|bedding|warning tape|tracer', [
        ('sand', ['sand bedding', 'bedding sand', 'bedding'], lambda p: p['bed_cf'] / 27.0 * 1.4 * 1.05, 'ton', '{bed_cf} CF per LF, 1.4 ton/CY'),
        ('tape', ['warning tape', 'utility warning tape'], 1.0, 'lf', 'one line above the pipe'),
        ('tracer', ['tracer wire'], 1.0, 'lf', 'one wire along the pipe'),
    ], {'bed_cf': P(5.2, 'Bedding', 'CF per LF')}),
    recipe('silt_fence', 'Silt fence: {fence}', 'sitework', 'linear', r'silt fence', [
        ('fence', ['silt fence'], 1.05, 'lf', '+5% laps'),
        ('stake', ['wood stake', 'stake'], 1 / 6.0, 'ea', 'stakes at 6 ft'),
    ]),
    recipe('topsoil_blanket', 'Topsoil with erosion blanket: {soil}', 'landscaping', 'area', r'topsoil', [
        ('soil', ['topsoil'], lambda p: p['inches'] / 12.0 / 27.0 * 1.10, 'cy', '{inches}" deep + 10% settlement'),
        ('blanket', ['erosion control blanket', 'erosion blanket', 'straw blanket'], 1.05, 'sf', '+5% laps'),
    ], {'inches': P(6, 'Topsoil depth', 'in', (r'(\d)\s*(?:"|in(?:ch)?)\s*topsoil',))}),
    recipe('chain_link', 'Chain link fence: {fabric}', 'sitework', 'linear', r'chain link', [
        ('fabric', ['chain link fabric'], 1.0, 'lf', 'per LF of fence'),
        ('post', ['line post'], lambda p: 1.0 / p['post_ft'], 'ea', 'line posts at {post_ft} ft', {'avoid': r'cap'}),
        ('rail', ['top rail'], 1.0, 'lf', 'per LF of fence'),
        ('concrete', ['concrete mix 80 lb', 'concrete mix', 'post mix'], lambda p: 3.0 / p['post_ft'], 'ea', '3 bags per post hole'),
        ('tie', ['fabric tie', 'tie wire'], 1.5, 'ea', 'ties at 24" on posts and 12" on rail'),
        ('cap', ['post cap'], lambda p: 1.0 / p['post_ft'], 'ea', 'one cap per line post'),
    ], {'post_ft': P(10, 'Post spacing', 'ft')}),
    recipe('water_main', 'Water main: {pipe}', 'sitework', 'linear', r'c900|c-900|water main|ductile iron pipe', [
        ('pipe', ['pvc c900', 'c900', 'ductile iron pipe'], 1.0, 'lf', 'run length', {'avoid': r'bend|tee|valve'}),
        ('sand', ['sand bedding', 'bedding sand', 'bedding'], 0.28, 'ton', '6" below and 12" above the pipe, 3 ft trench'),
        ('tracer', ['tracer wire'], 1.0, 'lf', 'one wire along the main'),
    ]),
    recipe('hydrant', 'Fire hydrant assembly: {hydrant}', 'sitework', 'count', r'fire hydrant|hydrant', [
        ('hydrant', ['fire hydrant'], 1, 'ea', 'one hydrant', {'avoid': r'tee|valve'}),
        ('tee', ['hydrant tee', 'mj tee'], 1, 'ea', 'one tee'),
        ('valve', ['gate valve 6', 'gate valve'], 1, 'ea', 'one isolation valve', {'prefer': r'\b6'}),
        ('lead', ['pvc c900 6', 'c900 6'], lambda p: p['lead'], 'lf', '{lead} ft lead', {'prefer': r'\b6'}),
        ('box', ['valve box'], 1, 'ea', 'one valve box'),
    ], {'lead': P(10, 'Hydrant lead', 'ft')}),
    recipe('thrust_bend', 'Bend with thrust block: {bend}', 'sitework', 'count', r'\bbend\b|elbow', [
        ('bend', ['ductile iron mj bend', 'mj bend', 'bend'], 1, 'ea', 'one bend', {'avoid': r'kit|gland'}),
        ('kit', ['mj accessory kit', 'accessory kit', 'gland kit'], 1, 'ea', 'one kit per joint'),
        ('concrete', ['ready-mix concrete 3000', 'ready-mix concrete'], lambda p: p['block_cy'], 'cy', 'thrust block {block_cy} CY',
         {'avoid': r'bag|mix 80'}),
        ('poly', ['polyethylene sheeting', 'poly sheeting'], 20, 'sf', 'wrap the fitting before pouring'),
    ], {'block_cy': P(0.8, 'Thrust block', 'CY')}),
    recipe('valve_box', 'Gate valve with box: {valve}', 'sitework', 'count', r'gate valve', [
        ('valve', ['gate valve 8', 'gate valve'], 1, 'ea', 'one valve', {'avoid': r'box|kit'}),
        ('box', ['valve box'], 1, 'ea', 'one box'),
        ('kit', ['mj accessory kit', 'accessory kit'], 2, 'ea', 'one kit at each end'),
    ]),

    recipe('blown_insulation', 'Blown attic insulation: {fill}', 'insulation', 'area',
           r'blown|loose[- ]?fill|blowing wool|cellulose', [
        ('fill', ['blown fiberglass', 'loose fill', 'blowing wool', 'blown cellulose', 'cellulose insulation', 'loose fill insulation'],
         lambda p: 1.0 / p['bag_sf'] * 1.05, 'ea', 'one bag per {bag_sf} SF at the R-value + 5% (bag charts vary by brand and R-value)',
         {'avoid': r'machine|rental|baffle|vent|ruler|marker|hose'}),
        ('baffle', ['rafter vent', 'vent baffle', 'attic baffle', 'insulation baffle'], lambda p: p['eave_lf'] / 2.0, 'ea',
         'one baffle per rafter bay at the eaves: {eave_lf} LF of eave per SF / 2 ft bays', {'avoid': r'ridge|soffit vent'}),
        ('ruler', ['attic ruler', 'insulation depth marker', 'depth ruler'], lambda p: 1.0 / 300.0, 'ea', 'one depth marker per 300 SF'),
        ('card', ['attic card', 'insulation certificate'], lambda p: 1.0 / 2000.0, 'ea', 'one attic card per attic (about 2,000 SF)'),
        ('machine', ['blowing machine', 'insulation blowing machine', 'insulation blower'], lambda p: 1.0 / p['sf_day'], 'day',
         'blowing machine rental: one day per {sf_day} SF', {'avoid': r'bag|baffle'}),
    ], {'bag_sf': P(40, 'Coverage', 'SF per bag'), 'eave_lf': P(0.04, 'Eave', 'LF of eave per SF of attic'),
        'sf_day': P(2500, 'Machine output', 'SF per day')}),
]
