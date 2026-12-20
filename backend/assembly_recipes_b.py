"""Assembly recipes for divisions 06-09 (wood and plastics, thermal and moisture, openings, finishes).

Each recipe is what a careful estimator prices per unit of its measure: the main item plus accessories, fasteners,
anchors, supports, sealants, trim and consumables. `amount` is the quantity of the part per ONE unit of the assembly,
waste included, and the `rule` beside it says the industry practice behind the number (spacing, coverage, waste).
Parameters an estimator changes (spacing, height, depth, coats, run length, counts per room) are recipe parameters read
from item and bid names where a name carries them.

A recipe id that already exists in assembly_recipes.py or assembly_recipes_divs.py replaces it (a fuller version with the
same measure and the same parameter meanings); the other ids start with rb_.
"""
from __future__ import annotations

import re

from assembly_recipes_divs import _GAL, _LB, P, _u, need
from assembly_recipes_divs import recipe as _recipe

# ── helpers ──────────────────────────────────────────────────────────────────────────────────────────────────────────
PK = {'ea', '', 'bag', 'pail', 'bucket', 'box', 'bx', 'carton', 'case', 'kit', 'tube', 'cartridge', 'sausage', 'can', 'qt',
      'package', 'pallet', 'drum', 'roll', 'bundle', 'set'}
_OZ = re.compile(r'(\d+(?:\.\d+)?)\s*(?:fl\.? ?)?oz\b', re.I)
_CT = re.compile(r'(\d[\d,]*)\s*(?:ct|count|pcs?|pk|pack|/\s*(?:box|bx|pail|carton|case|pk|bag))\b|box of (\d[\d,]*)|'
                 r'(\d[\d,]*)\s*per\s*(?:box|carton|case|pk|pack|bag)', re.I)
OC_READ = (r'@\s*(\d{1,2})\s*(?:"|in)?\s*o\.?c', r'(\d{1,2})\s*(?:"|in)\s*o\.?c\.?', r'@\s*(\d{1,2})\b')
HEIGHT_READ = (r"(\d{1,2})\s*(?:'|ft)\s*(?:high|tall|walls?|ht)", r"to\s*(\d{1,2})\s*(?:'|ft)")


def oc(default=16, label='Spacing'):
    return P(default, label, 'in o.c.', OC_READ)


def ht(default=9, label='Wall height'):
    return P(default, label, 'ft', HEIGHT_READ)


def _safe(fn):
    def cover(p, unit, name):
        try:
            got = fn(p, unit, name)
        except (ZeroDivisionError, ValueError, OverflowError, KeyError, TypeError):
            return None
        return got if got and got > 0 else None
    return cover


def first(*fns):
    """The first of several ways to buy a part that the item's unit allows."""
    def cover(p, unit, name):
        for fn in fns:
            got = fn(p, unit, name)
            if got:
                return got
        return None
    return cover


def pack(cov, base, kind):
    """A product bought by the container: `cov` is how much of the measure one container of `base` lb / gal / oz
    covers; a size in the item's name ("50 lb", "5 gal", "28 oz") scales it."""
    def cover(p, unit, name):
        c = cov(p) if callable(cov) else cov
        if not c:
            return None
        u, s = _u(unit), str(name or '')
        if kind == 'lb':
            if u == 'lb':
                return c / base
            m = _LB.search(s)
        elif kind == 'gal':
            if u == 'gal':
                return c / base
            m = _GAL.search(s)
            if not m and re.search(r'\bqt\b|quart', s, re.I) and u in PK:
                return c * 0.25 / base
        else:
            if u == 'oz':
                return c / base
            m = _OZ.search(s)
        if u not in PK:
            return None
        size = float(m.group(1)) if m else (5.0 if kind == 'gal' and u in ('pail', 'bucket') else base)
        return c * size / base if size > 0 else None
    return cover


def fast(count, per_k=None):
    """Fasteners: `count` pieces per unit of the assembly. Sold by the piece, by a box with a count in its name, or by the
    pound (`per_k` lb per 1000 pieces)."""
    def cover(p, unit, name):
        c = count(p) if callable(count) else count
        if not c:
            return None
        u, s = _u(unit), str(name or '')
        if u == 'lb':
            return (1000.0 / per_k) / c if per_k else None
        k = re.search(r'\b(\d{1,2})\s*m\s*(?:ctn|carton|box|bx|case|pk|pail)\b', s, re.I)      # "8M CTN": 8,000 pieces
        if k and u in PK:
            return float(k.group(1)) * 1000.0 / c
        b = re.search(r'\b(?:box|bx|ctn|carton|case|pail)\s*(?:of\s*)?(\d{2,5})\b', s, re.I)    # "BX 1000"
        if b and u in PK:
            return float(b.group(1)) / c
        m = _CT.search(s)
        if m:
            n = float((m.group(1) or m.group(2) or m.group(3)).replace(',', ''))
            return n / c if u in PK else None
        lb = _LB.search(s)
        if lb and per_k and u in PK:
            return float(lb.group(1)) * 1000.0 / per_k / c
        return 1.0 / c if u in ('ea', '') else None
    return cover


def hinge(pairs):
    """Hinges: `pairs` pairs per unit; sold by the pair or each."""
    def cover(p, unit, name):
        k = pairs(p) if callable(pairs) else pairs
        if not k:
            return None
        u = _u(unit)
        if u == 'pair' or (u in ('ea', '') and re.search(r'\bpair\b|\bpr\b|\bset\b', str(name or ''), re.I)):
            return 1.0 / k
        return 1.0 / (2 * k) if u in ('ea', '') else None
    return cover


def each(count):
    """Counted items (`count` per unit of measure), sold each, by the set or by the kit."""
    def cover(p, unit, name):
        c = count(p) if callable(count) else count
        return 1.0 / c if c and _u(unit) in ('ea', 'set', 'kit', '') else None
    return cover


def studs(count, ft):
    """Studs: sold each (count) or by the foot (count x length)."""
    return first(need(count, 'ea'), need(lambda p: count(p) * ft(p), 'lf'))


def plank(sf_per_foot_fn, waste):
    """A board or plank sold each, whose length is in its name: the measure area one piece covers."""
    def cover(p, unit, name):
        if _u(unit) not in ('ea', 'pc', 'piece', ''):
            return None
        m = re.search(r"(\d{1,2}(?:\.\d+)?)\s*(?:'|ft\b|foot|feet|lf\b)", str(name or ''), re.I)
        return (float(m.group(1)) * sf_per_foot_fn(p) / waste) if m else None
    return cover


def fixed(units, value):
    """A part sold by a unit whose size is the trade's standard (a bundle covers 33 SF), when the name does not say."""
    def cover(p, unit, name):
        v = value(p) if callable(value) else value
        return v if v and _u(unit) in units else None
    return cover


def sheet_ea(sf_fn, waste):
    """A product sold each whose coverage depends on its name ("2x2 tile = 4 SF", "2x4 = 8 SF")."""
    def cover(p, unit, name):
        return sf_fn(p, str(name or '')) / waste if _u(unit) in ('ea', '') else None
    return cover


def R(rid, name, trade, measure, detect, parts, params=None):
    """recipe() plus a `cover` option on a part (a function of (params, unit, name)); every cover is guarded."""
    rec = _recipe(rid, name, trade, measure, detect, parts, params)
    for comp, part in zip(rec['components'], parts):
        opt = part[5] if len(part) > 5 else {}
        comp['cover'] = _safe(opt.get('cover', comp['cover']))
    return rec


def C(fn, **opt):
    """Option dict for a part with its own cover."""
    return {'cover': fn, **opt}


def area_cover(p, unit, name):
    return need(1.0, 'sf')(p, unit, name)


def area_cover_w(p, unit, name):
    return need(1.0 + p['waste_pct'] / 100.0, 'sf')(p, unit, name)


def paint_cover(p, unit, name):
    """Paint by the gallon or pail (area x coats / coverage + 5%), or priced per SF applied (its coats are in the price)."""
    u = _u(unit)
    g = p['gal_sf'] / p['coats'] / 1.05
    if u == 'gal':
        return g
    if u == 'sf':
        return 1.0
    if u == 'sy':
        return 9.0
    m = _GAL.search(str(name or ''))
    if u in ('pail', 'bucket') or (m and u in PK):
        size = float(m.group(1)) if m else 5.0
        return g * size if size > 0 else None
    return None


NAIL_16D, NAIL_8D, NAIL_FIN, NAIL_ROOF, SCREW_DW, SCREW_DECK, SCREW_CBU, SCREW_SM = 16.0, 10.0, 4.0, 7.5, 4.3, 15.0, 6.0, 8.0
FRAME_AVOID = r'screw|nail|hanger|clip|strap|anchor|tie\b|connector|bolt'

RECIPES = [
    # ══ 06 wood and plastics ═══════════════════════════════════════════════════════════════════════════════════════════
    R('wood_wall', 'Wood stud wall: {stud} @ {spacing}" o.c., {height}\' high', 'carpentry', 'linear',
      r'\b2x[46]\b.*stud|stud.*\b2x[46]\b|wood stud|spf stud|exterior wall', [
          ('stud', ['wood stud', 'spf stud', 'stud', '2x4 stud', '2x6 stud'], None, 'ea',
           'one stud per {spacing}" + 5% waste, + 0.15 per LF for ends, corners and doubled jambs; or by the foot x {height} ft',
           C(studs(lambda p: 12.0 / p['spacing'] * 1.05 + 0.15, lambda p: p['height']), avoid=r'metal|steel|track|\bpt\b|treated')),
          ('plate', ['plate', 'spf #2', '2x4x16', '2x6x16'], lambda p: p['plates'] * 1.05, 'lf',
           '{plates} plates (1 bottom, 2 top) along the wall + 5%', {'avoid': FRAME_AVOID, 'prefer': r'plate'}),
          ('header', ['header', '2x10 header', '2x12 header', 'lvl header'], 0.4, 'lf',
           'headers over openings: about 0.4 LF of built-up 2x per LF of wall'),
          ('block', ['fire blocking', 'blocking', 'wood blocking'], lambda p: p['blocks'] * 1.05, 'lf',
           '{blocks} row of 2x blocking at mid-height + 5%', {'avoid': FRAME_AVOID}),
          ('sheathing', ['wall sheathing', 'osb', 'plywood sheathing', 'sheathing'], lambda p: p['height'] * 1.08, 'sf',
           'wall height x 1 LF, one side, + 8% for cuts and openings', {'avoid': r'roof|subfloor|floor|clip|screw|nail|tape|wrap'}),
          ('wrap', ['housewrap', 'house wrap', 'weather barrier'], lambda p: p['height'] * 1.12, 'sf',
           'wall area + 12% laps', {'avoid': r'tape|nail|cap|staple|fastener'}),
          ('insul', ['batt insulation', 'fiberglass batt', 'batt', 'insulation'], lambda p: p['height'] * 1.04, 'sf',
           'wall area + 4%', {'avoid': r'rigid|foam board|roof|polyiso|spray|blown'}),
          ('nails', ['framing nails', 'nails', '16d nails', 'sinker'], None, 'lb', 'one lb of nails per {nail_lf} LF of wall',
           C(pack(lambda p: p['nail_lf'], 1, 'lb'), avoid=r'roofing|finish|brad|drywall|coil')),
          ('strap', ['stud strap', 'hurricane tie', 'framing anchor'], 0.1, 'ea', 'one tie or strap per 10 LF at corners and headers'),
      ], {'spacing': oc(), 'height': ht(), 'plates': P(3, 'Plates (1 bottom, 2 top)', 'plates'),
          'nail_lf': P(5, 'Nails', 'LF of wall per lb'), 'blocks': P(1, 'Rows of blocking', 'rows')}),

    R('floor_frame', 'Floor framing: {joist} @ {spacing}" o.c.', 'carpentry', 'area', r'joist|2x1[02]|tji|i-joist', [
        ('joist', ['joist', '2x10', '2x12', 'tji', 'i-joist'], lambda p: 12.0 / p['spacing'] * 1.05, 'lf',
         'one joist per {spacing}" of floor width: 12 / spacing LF per SF + 5%', {'avoid': FRAME_AVOID + r'|rim|band|plywood|osb|bridging'}),
        ('rim', ['rim board', 'band joist', 'rim joist'], lambda p: 2.0 / p['span'] * 1.05, 'lf',
         'rim at both ends of a {span} ft span: 2 / span LF per SF + 5%'),
        ('bridge', ['bridging', 'solid blocking', 'cross bridging'], lambda p: 1.0 / p['span'] * 1.05, 'lf',
         'one row of blocking or bridging across the span, + 5%'),
        ('subfloor', ['subfloor', 't&g plywood', 'tongue and groove osb', 'osb', 'plywood'], 1.06, 'sf',
         'floor area + 6%', {'avoid': r'roof|wall|screw|nail|adhesive|glue|clip|hanger'}),
        ('hanger', ['joist hanger', 'hanger'], lambda p: 2.0 * 12.0 / (p['spacing'] * p['span']), 'ea',
         'two hangers per joist, one at each end', {'avoid': r'truss|post'}),
        ('glue', ['subfloor adhesive', 'construction adhesive', 'adhesive'], 1.0 / 60.0, 'ea', 'one 28 oz tube per 60 SF of floor'),
        ('screw', ['subfloor screw', 'wood screw', 'construction screw'], None, 'ea',
         'about 50 per 32 SF sheet at 6" edges and 12" field + 5%', C(fast(1.7, SCREW_DECK))),
        ('nail', ['ring shank nail', '8d nail', 'joist nail'], None, 'ea', 'six 16d nails at each joist end',
         C(fast(lambda p: 6.0 * 12.0 / (p['spacing'] * p['span']), NAIL_16D), avoid=r'roofing|coil|finish')),
    ], {'spacing': oc(), 'span': P(16, 'Joist length', 'ft', (r"x\s*(\d{2})\b",))}),

    R('rb_deck_wood', 'Wood deck: {board} on {joist} @ {oc}" o.c.', 'carpentry', 'area', r'deck(ing)?\b|5/4\s*x\s*6|\bpt\b.*deck', [
        ('board', ['deck board', 'pressure treated decking', 'decking', '5/4x6', 'cedar decking'], lambda p: 12.0 / (p['face'] + 0.125) * 1.10, 'lf',
         '12 / ({face}" face + 1/8" gap) LF per SF + 10% for ends and cuts', {'avoid': r'screw|nail|clip|stain|sealer|post|rail|joist'}),
        ('joist', ['pt joist', 'treated joist', 'joist', '2x8 pt', '2x10 pt'], lambda p: 12.0 / p['oc'] * 1.05, 'lf',
         'joists at {oc}" o.c.: 12 / spacing LF per SF + 5%', {'avoid': FRAME_AVOID + r'|deck board|decking'}),
        ('beam', ['pt beam', 'treated beam', 'beam 2x10', 'doubled joist'], lambda p: p['beam_lf'] * 1.05, 'lf',
         'doubled beam: {beam_lf} LF per SF + 5%', {'avoid': FRAME_AVOID}),
        ('ledger', ['ledger board', 'pt ledger', 'ledger'], lambda p: 1.05 / p['depth'], 'lf', 'one ledger the width of the deck: 1 / {depth} ft depth + 5%'),
        ('rim', ['rim joist', 'rim board', 'band board'], lambda p: 1.05 / p['depth'], 'lf', 'outer rim: 1 / {depth} ft depth + 5%'),
        ('post', ['pt post', '6x6 post', '4x4 post', 'treated post'], lambda p: 1.0 / p['post_sf'], 'ea', 'one post per {post_sf} SF of deck',
         {'avoid': r'cap|base|rail|fence'}),
        ('footing', ['concrete mix', 'fast setting concrete', 'footing concrete', 'concrete'], None, 'lb',
         'about 4.5 bags of 80 lb mix per footing, one footing per post',
         C(pack(lambda p: p['post_sf'] / 4.5, 80, 'lb'), avoid=r'ready|truck|block|form')),
        ('hanger', ['joist hanger', 'hanger'], lambda p: 2.0 * 12.0 / (p['oc'] * p['depth']), 'ea', 'two hangers per joist (ledger and rim)', {'avoid': r'truss'}),
        ('postbase', ['post base', 'post cap', 'beam connector'], lambda p: 2.0 / p['post_sf'], 'ea', 'a base and a cap per post'),
        ('screw', ['deck screw', 'exterior screw', 'composite screw'], None, 'ea',
         'two screws at every board-over-joist crossing + 5%',
         C(fast(lambda p: 2.0 * 12.0 / (p['face'] + 0.125) * 12.0 / p['oc'] * 1.05, SCREW_DECK))),
        ('flash', ['ledger flashing', 'flashing tape', 'z flashing', 'flashing'], lambda p: 1.1 / p['depth'], 'lf', 'flashing along the ledger + 10%'),
        ('lag', ['ledger bolt', 'lag screw', 'structural screw', 'through bolt'], lambda p: 1.5 / p['depth'], 'ea', 'one fastener per 8" of ledger'),
    ], {'oc': oc(), 'face': P(5.5, 'Deck board face width', 'in', ((r'\bx\s*4\b|\b2x4\b', 3.5), (r'x\s*8\b', 7.25), (r'x\s*6\b|\b2x6\b', 5.5))),
        'depth': P(12, 'Deck depth from the house', 'ft'), 'beam_lf': P(0.25, 'Beam length per SF', 'LF'), 'post_sf': P(48, 'Deck area per post', 'SF')}),

    R('rb_deck_composite', 'Composite deck: {board} on {joist} @ {oc}" o.c.', 'carpentry', 'area', r'composite deck|capped composite|\bpvc deck|decking', [
        ('board', ['composite decking', 'composite deck board', 'capped composite', 'pvc decking'], lambda p: 12.0 / (p['face'] + 0.2) * 1.08, 'lf',
         '12 / ({face}" face + 3/16" gap) LF per SF + 8% for ends, cuts and picture frame', {'avoid': r'clip|screw|fascia|rail|post|joist|tape'}),
        ('joist', ['pt joist', 'treated joist', 'joist', 'composite joist'], lambda p: 12.0 / p['oc'] * 1.05, 'lf',
         'joists at {oc}" o.c. (12" for diagonal or 16" max for composite): 12 / spacing LF per SF + 5%', {'avoid': FRAME_AVOID + r'|decking|deck board'}),
        ('beam', ['pt beam', 'treated beam', 'beam'], lambda p: p['beam_lf'] * 1.05, 'lf', 'doubled beam: {beam_lf} LF per SF + 5%', {'avoid': FRAME_AVOID}),
        ('ledger', ['ledger board', 'pt ledger', 'ledger'], lambda p: 1.05 / p['depth'], 'lf', 'ledger the width of the deck + 5%'),
        ('post', ['pt post', '6x6 post', 'treated post', 'post'], lambda p: 1.0 / p['post_sf'], 'ea', 'one post per {post_sf} SF', {'avoid': r'cap|base|rail|fence|sleeve'}),
        ('hanger', ['joist hanger', 'hanger'], lambda p: 2.0 * 12.0 / (p['oc'] * p['depth']), 'ea', 'two hangers per joist'),
        ('clip', ['hidden fastener', 'deck clip', 'hidden clip', 'grooved clip'], None, 'ea',
         'one clip per board-over-joist crossing + 5%, plus start and end clips',
         C(fast(lambda p: 12.0 / (p['face'] + 0.2) * 12.0 / p['oc'] * 1.05))),
        ('screw', ['clip screw', 'composite screw', 'deck screw'], None, 'ea', 'one screw per clip + 5%',
         C(fast(lambda p: 12.0 / (p['face'] + 0.2) * 12.0 / p['oc'] * 1.05, 14.0))),
        ('tape', ['joist tape', 'joist flashing tape', 'butyl tape'], lambda p: 12.0 / p['oc'] * 1.05, 'lf', 'tape on the top of every joist and beam'),
        ('fascia', ['composite fascia', 'fascia board', 'fascia'], lambda p: 1.1 / p['depth'] * 2.0, 'lf', 'fascia on the open edges: about 2 / {depth} ft depth + 10%'),
        ('flash', ['ledger flashing', 'flashing tape', 'z flashing', 'flashing'], lambda p: 1.1 / p['depth'], 'lf', 'ledger flashing + 10%'),
        ('lag', ['ledger bolt', 'lag screw', 'structural screw'], lambda p: 1.5 / p['depth'], 'ea', 'one fastener per 8" of ledger'),
    ], {'oc': oc(16), 'face': P(5.5, 'Board face width', 'in', ((r'\bx\s*4\b', 3.5), (r'x\s*8\b', 7.25), (r'x\s*6\b', 5.5))),
        'depth': P(12, 'Deck depth from the house', 'ft'), 'beam_lf': P(0.25, 'Beam length per SF', 'LF'), 'post_sf': P(48, 'Deck area per post', 'SF')}),

    R('rb_roof_rafter', 'Rafter roof framing: {rafter} @ {oc}" o.c.', 'carpentry', 'area', r'rafter|ceiling joist|2x[68]\b.*roof|roof framing', [
        ('rafter', ['rafter', '2x8 rafter', '2x10 rafter', '2x6 rafter'], lambda p: 12.0 / p['oc'] * 1.08, 'lf',
         'a rafter every {oc}" of roof width, measured along the slope + 8% for cuts and overhang', {'avoid': FRAME_AVOID + r'|joist|truss'}),
        ('ridge', ['ridge board', 'ridge beam', 'ridge'], lambda p: p['ridge_lf'] * 1.05, 'lf', 'ridge board or beam: {ridge_lf} LF per SF of roof + 5%',
         {'avoid': r'cap|vent|shingle|metal'}),
        ('joist', ['ceiling joist', 'attic joist', '2x6 joist'], lambda p: 12.0 / p['oc'] * 0.92, 'lf', 'ceiling joists at the same spacing, plan area is about 0.92 of the slope area',
         {'avoid': FRAME_AVOID + r'|rafter'}),
        ('collar', ['collar tie', 'rafter tie'], lambda p: 0.5 * 12.0 / (p['oc'] * p['run']) * 4.0, 'lf', 'a 4 ft collar tie on every other rafter'),
        ('tie', ['hurricane tie', 'rafter tie down', 'rafter hanger', 'framing anchor'], lambda p: 2.0 * 12.0 / (p['oc'] * p['run']), 'ea', 'one tie at each rafter bearing'),
        ('fascia', ['fascia board', 'fascia', '2x6 fascia'], lambda p: 1.05 / p['run'], 'lf', 'one eave per rafter run: 1 / {run} ft + 5%'),
        ('brace', ['roof brace', 'purlin brace', 'strut'], lambda p: 0.5 * 12.0 / (p['oc'] * p['run']) * 4.0, 'lf', 'braces under every other rafter, 4 ft each', {'avoid': FRAME_AVOID}),
        ('nail', ['framing nails', '16d nail', 'nails'], None, 'ea', 'six 16d nails per rafter end',
         C(fast(lambda p: 6.0 * 12.0 / (p['oc'] * p['run']), NAIL_16D), avoid=r'roofing|finish|brad|coil')),
    ], {'oc': oc(), 'run': P(14, 'Rafter length', 'ft'), 'ridge_lf': P(0.04, 'Ridge length per SF of roof', 'LF')}),

    R('roof_sheathing', 'Roof sheathing: {panel}', 'carpentry', 'area', r'\bosb\b|plywood|sheathing', [
        ('panel', ['roof sheathing', 'osb', 'plywood sheathing', 'zip sheathing'], 1.07, 'sf', 'roof area + 7% for hips, valleys, rake cuts',
         {'avoid': r'clip|wall|subfloor|nail|screw|tape|felt|underlay'}),
        ('clip', ['h-clip', 'panel clip', 'h clip', 'plywood clip'], lambda p: p['clips'] / 32.0 * 1.05, 'ea', '{clips} clips per 4x8 sheet (one between each pair of rafters) + 5%'),
        ('nail', ['ring shank nail', '8d nail', 'nail', 'sheathing screw'], None, 'ea', 'about 70 nails per 32 SF sheet (6" edge, 12" field) + 5%',
         C(fast(70 / 32.0 * 1.05, NAIL_8D), avoid=r'roofing|coil|finish')),
        ('tape', ['sheathing tape', 'seam tape'], 0.375 * 1.1, 'lf', 'sheet seams: about 0.375 LF per SF + 10%, only on taped systems'),
        ('felt', ['roof deck protection', 'synthetic underlayment', 'felt'], 1.10, 'sf', 'dry-in underlayment + 10% laps, where the sheathing is covered before roofing'),
    ], {'clips': P(3, 'Panel clips per sheet', 'clips')}),

    R('rb_wall_sheathing', 'Wall sheathing: {panel}', 'carpentry', 'area', r'wall sheathing|\bosb\b|plywood|sheathing|zip', [
        ('panel', ['wall sheathing', 'osb', 'plywood sheathing', 'sheathing'], 1.08, 'sf', 'wall area + 8% for openings and cuts', {'avoid': r'roof|subfloor|nail|screw|tape|wrap|clip'}),
        ('nail', ['ring shank nail', '8d nail', 'sheathing nail', 'nail'], None, 'ea', '6" edge and 12" field: about 70 per 32 SF sheet + 5%',
         C(fast(70 / 32.0 * 1.05, NAIL_8D), avoid=r'roofing|coil|finish')),
        ('tape', ['sheathing tape', 'seam tape', 'flashing tape'], 0.41, 'lf', 'seams: about 0.375 LF per SF + 10%'),
        ('wrap', ['housewrap', 'house wrap', 'weather barrier'], 1.12, 'sf', 'wall area + 12% laps', {'avoid': r'tape|nail|cap|staple'}),
        ('cap', ['cap nail', 'cap staple', 'housewrap fastener'], 0.12, 'ea', 'one cap fastener per 8 SF of wrap'),
        ('seal', ['sealant', 'caulk'], 0.1 / 25.0, 'ea', 'sealant at penetrations and rough openings: one tube per 250 SF'),
    ]),

    R('rb_subfloor', 'Subfloor: {panel}', 'carpentry', 'area', r'subfloor|t&g|tongue and groove|advantech|floor sheathing', [
        ('panel', ['subfloor', 't&g plywood', 'tongue and groove osb', 'floor sheathing', 'advantech'], 1.06, 'sf', 'floor area + 6%',
         {'avoid': r'roof|wall|screw|nail|adhesive|glue'}),
        ('glue', ['subfloor adhesive', 'construction adhesive', 'adhesive'], 1.0 / 60.0, 'ea', 'bead on every joist: one 28 oz tube per 60 SF'),
        ('screw', ['subfloor screw', 'wood screw', 'construction screw', 'ring shank nail'], None, 'ea', 'about 50 per 32 SF sheet + 5%',
         C(fast(1.7, SCREW_DECK))),
        ('shim', ['shim', 'wood shim', 'cedar shim'], 0.02, 'ea', 'levelling shims at low joists: about 1 per 50 SF'),
        ('sound', ['sound mat', 'acoustic underlayment', 'rubber underlayment'], 1.05, 'sf', 'acoustic mat under finish floors where specified, + 5%'),
    ]),

    R('rb_sill_plate', 'Sill plate: {sill}', 'carpentry', 'linear', r'sill plate|sill sealer|sill gasket|anchor bolt|\bpt\b.*2x[46]', [
        ('sill', ['pt sill plate', 'treated sill plate', 'sill plate', 'pressure treated 2x6'], 1.05, 'lf', 'wall length + 5% for laps and cuts', {'avoid': FRAME_AVOID + r'|post'}),
        ('seal', ['sill sealer', 'foam sill seal', 'sill gasket'], 1.05, 'lf', 'one strip under the sill + 5%'),
        ('bolt', ['anchor bolt', 'sill anchor', 'j bolt'], lambda p: 1.0 / p['bolt_ft'] + 0.05, 'ea', 'one bolt per {bolt_ft} ft, within 12" of each end', {'avoid': r'pemb|column|epoxy'}),
        ('washer', ['plate washer', 'square washer', 'washer'], lambda p: 1.0 / p['bolt_ft'] + 0.05, 'ea', 'one plate washer per bolt'),
        ('nut', ['hex nut', 'nut'], lambda p: 1.0 / p['bolt_ft'] + 0.05, 'ea', 'one nut per bolt', {'avoid': r'wing|lock'}),
        ('shield', ['termite shield', 'sill flashing', 'flashing'], 1.05, 'lf', 'where a termite shield or sill flashing is specified, + 5%'),
    ], {'bolt_ft': P(6, 'Anchor bolt spacing', 'ft', (r"(\d{1,2})\s*(?:'|ft)\s*o\.?c",))}),

    R('base_cab', 'Base cabinets: {cab}', 'casework', 'linear', r'base cabinet', [
        ('cab', ['base cabinet'], 1.0, 'lf', 'one LF of cabinet per LF of run', {'avoid': r'pull|hinge|slide|knob|top'}),
        ('pull', ['cabinet pull', 'cabinet handle', 'pull', 'knob'], lambda p: p['doors'] + p['drawers'], 'ea', 'one pull per door and drawer front'),
        ('hinge', ['concealed hinge', 'cabinet hinge', 'hinge'], lambda p: 2.0 * p['doors'], 'ea', 'two hinges per door', {'avoid': r'door hinge|butt|4\.5|continuous'}),
        ('slide', ['drawer slide', 'drawer glide'], lambda p: p['drawers'], 'ea', 'one pair of slides per drawer', {'avoid': r'pocket'}),
        ('toe', ['toe kick', 'toekick', 'base molding'], 1.05, 'lf', 'where the toe kick is site-built, + 5%'),
        ('filler', ['filler strip', 'cabinet filler', 'scribe molding'], 0.08, 'lf', 'fillers and scribe at walls and corners, about 8%'),
        ('end', ['finished end panel', 'end panel', 'cabinet end'], 0.07, 'ea', 'one exposed end per 15 LF of run'),
        ('screw', ['cabinet screw', 'mounting screw', 'cabinet assembly screw'], None, 'ea', 'two mounting screws per 2 ft of cabinet, plus joining screws', C(fast(2.0))),
        ('caulk', ['silicone sealant', 'sealant', 'caulk'], 0.025, 'ea', 'one tube per 40 LF at the wall and backsplash joint', {'avoid': r'firestop|butyl'}),
    ], {'doors': P(0.4, 'Doors per LF of cabinet', 'ea'), 'drawers': P(0.25, 'Drawers per LF of cabinet', 'ea')}),

    R('wall_cab', 'Wall cabinets: {cab}', 'casework', 'linear', r'wall cabinet|upper cabinet', [
        ('cab', ['wall cabinet', 'upper cabinet'], 1.0, 'lf', 'one LF of cabinet per LF of run', {'avoid': r'pull|hinge|knob'}),
        ('pull', ['cabinet pull', 'cabinet handle', 'pull', 'knob'], lambda p: p['doors'], 'ea', 'one pull per door'),
        ('hinge', ['concealed hinge', 'cabinet hinge', 'hinge'], lambda p: 2.0 * p['doors'], 'ea', 'two hinges per door', {'avoid': r'door hinge|butt|4\.5|continuous'}),
        ('shelf', ['shelf pin', 'adjustable shelf', 'shelf support'], lambda p: 4.0 * p['doors'], 'ea', 'four shelf pins per door bay'),
        ('filler', ['filler strip', 'cabinet filler', 'scribe molding'], 0.06, 'lf', 'fillers and scribe, about 6%'),
        ('crown', ['cabinet crown', 'crown molding', 'light rail'], 1.05, 'lf', 'where crown or light rail is shown, + 5%'),
        ('rail', ['mounting rail', 'hanging rail', 'cabinet rail'], 1.0, 'lf', 'hanging rail on the wall, where not screwed through the back'),
        ('screw', ['cabinet screw', 'mounting screw'], None, 'ea', 'two mounting screws per 2 ft plus joining screws', C(fast(2.0))),
    ], {'doors': P(0.67, 'Doors per LF of cabinet', 'ea')}),

    R('countertop', 'Countertop: {top}', 'casework', 'linear', r'countertop|counter top', [
        ('top', ['laminate countertop', 'countertop', 'solid surface', 'quartz countertop', 'butcher block'], None, 'lf',
         '{depth}" deep top + 5% for cutouts and end cuts; priced by the LF or by the SF',
         C(first(need(1.05, 'lf'), need(lambda p: p['depth'] / 12.0 * 1.05, 'sf')), avoid=r'adhesive|sealant|bracket|splash|seam|caulk')),
        ('splash', ['backsplash', 'back splash', 'splash'], 1.05, 'lf', '4" splash along the wall + 5%'),
        ('bracket', ['countertop support bracket', 'support bracket', 'granite bracket', 'countertop bracket'], 0.5, 'ea', 'one support every 24" at overhangs'),
        ('seam', ['seam kit', 'seam adhesive', 'seam setter'], 0.1, 'ea', 'one seam per 10 LF'),
        ('cap', ['end cap', 'end splash'], 0.1, 'ea', 'one pair of end caps per run of about 20 LF'),
        ('seal', ['silicone sealant', 'sealant', 'caulk'], 0.1, 'ea', 'one tube per 10 LF (wall joint, sink, splash)', {'avoid': r'firestop|butyl'}),
        ('glue', ['construction adhesive'], 0.05, 'ea', 'one tube per 20 LF'),
        ('screw', ['countertop screw', 'cabinet screw', 'wood screw'], None, 'ea', 'screws up through the cabinet rails: 3 per LF', C(fast(3.0))),
    ], {'depth': P(25, 'Top depth', 'in', (r'(\d{2})\s*(?:"|in)\s*(?:deep|d\b)',))}),

    R('trim', 'Trim: {trim}', 'wood base', 'linear', r'\bbase\b|casing|crown|chair rail|trim|molding', [
        ('trim', ['base', 'casing', 'crown', 'trim', 'molding', 'chair rail'], 1.07, 'lf', 'run length + 7% for scarf joints, miters and cuts',
         {'avoid': r'nail|caulk|filler|putty|paint|primer|screw|adhesive'}),
        ('nail', ['finish nail', 'brad nail', 'trim nail'], None, 'ea', 'two nails per 16" stud or 12" along the run: 1.5 per LF', C(fast(1.5 * 1.05, NAIL_FIN))),
        ('glue', ['construction adhesive', 'trim adhesive', 'panel adhesive'], 0.02, 'ea', 'one tube per 50 LF'),
        ('caulk', ['paintable caulk', 'acrylic caulk', 'caulk'], 0.025, 'ea', 'one tube per 40 LF at the wall edge', {'avoid': r'firestop|butyl|silicone'}),
        ('putty', ['wood filler', 'wood putty', 'spackle'], 0.005, 'ea', 'nail holes and joints: one tub per 200 LF'),
        ('primer', ['primer'], lambda p: p['face'] / 12.0 / 350.0 * 1.1, 'gal', 'one coat of primer on {face}" of face and edge at 350 SF per gal', {'avoid': r'pva|masonry|metal'}),
        ('paint', ['trim paint', 'semi gloss', 'enamel', 'paint'], lambda p: 2.0 * p['face'] / 12.0 / 350.0 * 1.1, 'gal', 'two coats on {face}" of face and edge at 350 SF per gal'),
    ], {'face': P(5, 'Face and edges', 'in', (r'(\d{1,2}(?:\.\d)?)\s*(?:"|in)\s*(?:base|casing|crown|trim)',))}),

    R('rb_wood_base', 'Wood base: {base} with shoe', 'wood base', 'linear', r'wood base|baseboard|base molding|\bbase\b.*(?:mdf|pine|poplar|oak)', [
        ('base', ['wood base', 'baseboard', 'base molding', 'mdf base', 'pine base'], 1.08, 'lf', 'perimeter + 8% for miters, scarfs and doors', {'avoid': r'nail|caulk|paint|rubber|vinyl|cove|shoe'}),
        ('shoe', ['base shoe', 'shoe molding', 'quarter round'], 1.08, 'lf', 'shoe along hard floors + 8%'),
        ('nail', ['finish nail', 'brad nail', 'trim nail'], None, 'ea', 'two nails per stud at 16" o.c. into the base: 2.7 per LF incl. shoe', C(fast(2.7, NAIL_FIN))),
        ('caulk', ['paintable caulk', 'acrylic caulk', 'caulk'], 0.025, 'ea', 'one tube per 40 LF at the wall edge', {'avoid': r'firestop|butyl|silicone'}),
        ('putty', ['wood filler', 'wood putty', 'spackle'], 0.005, 'ea', 'nail holes: one tub per 200 LF'),
        ('primer', ['primer'], 0.5 / 350.0 * 1.1, 'gal', 'prime coat, 0.5 SF of face and edges per LF, 350 SF per gal', {'avoid': r'pva|masonry|metal'}),
        ('paint', ['semi gloss', 'trim paint', 'enamel', 'paint'], 2.0 * 0.5 / 350.0 * 1.1, 'gal', 'two coats at 350 SF per gal'),
    ]),

    R('rb_door_casing', 'Door casing: {casing}', 'wood base', 'count', r'casing|door trim|door casing', [
        ('casing', ['door casing', 'casing', 'colonial casing'], lambda p: p['sides'] * (2 * p['hgt'] + p['wid'] + 0.5) * 1.10, 'lf',
         '{sides} sides x (2 legs of {hgt} ft + head of {wid} ft) + 10% for miters', {'avoid': r'nail|caulk|paint|jamb|stop'}),
        ('stop', ['door stop molding', 'stop molding', 'door stop'], lambda p: (2 * p['hgt'] + p['wid']) * 1.10, 'lf', 'jamb stop around the opening where the jamb is site-built'),
        ('jamb', ['jamb', 'door jamb', 'extension jamb'], lambda p: (2 * p['hgt'] + p['wid']) * 1.05, 'lf', 'site-built jamb where there is no frame, + 5%'),
        ('nail', ['finish nail', 'brad nail', 'trim nail'], None, 'ea', 'two nails per foot of casing', C(fast(lambda p: 2.0 * p['sides'] * (2 * p['hgt'] + p['wid']), NAIL_FIN))),
        ('caulk', ['paintable caulk', 'acrylic caulk', 'caulk'], lambda p: p['sides'] * (2 * p['hgt'] + p['wid']) / 40.0, 'ea', 'one tube per 40 LF of casing edge', {'avoid': r'firestop|butyl|silicone'}),
        ('putty', ['wood filler', 'wood putty', 'spackle'], 0.05, 'ea', 'one tub per 20 openings'),
        ('paint', ['semi gloss', 'trim paint', 'enamel'], lambda p: p['sides'] * 2.0 * (2 * p['hgt'] + p['wid']) * 0.4 / 350.0 * 1.1, 'gal',
         'two coats on 0.4 SF of casing face per LF at 350 SF per gal'),
    ], {'sides': P(2, 'Sides cased', 'sides', ((r'\bone side|1 side|single side', 1),)), 'hgt': P(7, 'Door height', 'ft'), 'wid': P(3, 'Door width', 'ft')}),

    R('rb_crown', 'Crown molding: {crown}', 'wood base', 'linear', r'crown|cove molding|\bcrown\b', [
        ('crown', ['crown molding', 'crown', 'cove molding'], 1.12, 'lf', 'run length + 12% for coped and mitered corners', {'avoid': r'nail|caulk|paint|adhesive|block'}),
        ('block', ['nailer', 'crown backing', 'backing', '2x2 nailer'], 1.0, 'lf', 'continuous nailer where the wall or ceiling has no framing to fasten to'),
        ('corner', ['corner block', 'crown corner'], 0.05, 'ea', 'where corner blocks are used: one per 20 LF'),
        ('nail', ['finish nail', 'brad nail', 'trim nail'], None, 'ea', 'two nails per 16", top and bottom: 3 per LF', C(fast(3.0, NAIL_FIN))),
        ('glue', ['construction adhesive', 'trim adhesive'], 0.02, 'ea', 'one tube per 50 LF'),
        ('caulk', ['paintable caulk', 'acrylic caulk', 'caulk'], 0.05, 'ea', 'both edges: one tube per 20 LF', {'avoid': r'firestop|butyl|silicone'}),
        ('paint', ['trim paint', 'semi gloss', 'enamel', 'paint'], 2.0 * 0.6 / 350.0 * 1.1, 'gal', 'two coats on 0.6 SF of profile per LF at 350 SF per gal'),
    ]),

    R('truss', 'Roof truss: {truss}', 'carpentry', 'count', r'\btruss', [
        ('truss', ['roof truss', 'truss'], 1, 'ea', 'one truss', {'avoid': r'tie|clip|hanger|brace'}),
        ('tie', ['hurricane tie', 'h2.5', 'rafter tie', 'truss clip'], 2, 'ea', 'one tie at each bearing'),
        ('brace', ['lateral bracing', 'truss bracing', '2x4x16', '2x4'], lambda p: p['rows'] * p['oc'] * 1.05, 'lf',
         '{rows} rows of continuous lateral bracing x {oc} ft spacing + 5%', {'prefer': r'2x4', 'avoid': FRAME_AVOID}),
        ('diag', ['diagonal brace', 'x brace', 'cross brace'], lambda p: p['oc'] * 1.4 * 2.0 / 3.0, 'lf', 'diagonal bracing at the ends and every third truss'),
        ('hanger', ['truss hanger', 'girder hanger', 'hanger'], 0.1, 'ea', 'one hanger for every ten trusses at girders and jacks'),
        ('nail', ['framing nails', '16d nail', 'nails'], None, 'ea', 'bracing nails: two per truss per row + 8 at bearings',
         C(fast(lambda p: 2.0 * p['rows'] + 8.0, NAIL_16D), avoid=r'roofing|finish|brad|coil')),
        ('plate', ['top plate', 'bearing plate', 'sill plate'], lambda p: p['oc'] * 1.05, 'lf', 'bearing plate under each truss'),
    ], {'rows': P(3, 'Rows of lateral bracing', 'rows'), 'oc': P(2, 'Truss spacing', 'ft', (r"(\d(?:\.\d)?)\s*(?:'|ft)\s*o\.?c",))}),

    R('rb_stair_wood', 'Wood stair per riser: {tread}', 'carpentry', 'count', r'stair tread|stair stringer|stringer|stair riser', [
        ('tread', ['stair tread', 'oak tread', 'pine tread', 'tread'], lambda p: p['width'] * 1.05, 'lf', 'tread width {width} ft + 5%, one tread per riser', {'avoid': r'rail|baluster|stringer'}),
        ('riser', ['stair riser', 'riser board', 'riser'], lambda p: p['width'] * 1.05, 'lf', 'riser board {width} ft wide + 5%'),
        ('stringer', ['stair stringer', 'stringer', '2x12 stringer'], 3.0 * 1.04 * 1.12, 'lf', 'three stringers x 1.04 ft of slope per riser + 12% for cuts', {'avoid': FRAME_AVOID}),
        ('rail', ['handrail', 'stair handrail', 'hand rail'], lambda p: p['rails'] * 1.04 * 1.10, 'lf', '{rails} rail(s) x 1.04 ft of slope per riser + 10%', {'avoid': r'bracket|post|baluster'}),
        ('baluster', ['baluster', 'spindle', 'stair baluster'], lambda p: p['rails'] * 1.04 * 2.7, 'ea', 'balusters at 4" clear (2.7 per ft of slope) per rail'),
        ('post', ['newel post', 'newel'], lambda p: p['rails'] * 0.1, 'ea', 'a newel at each end of a 10 riser run'),
        ('bracket', ['handrail bracket', 'rail bracket'], lambda p: p['rails'] * 0.3, 'ea', 'one bracket every 3 ft of rail'),
        ('screw', ['wood screw', 'construction screw', 'deck screw'], None, 'ea', 'six screws per tread and riser', C(fast(6.0, SCREW_DECK))),
        ('glue', ['construction adhesive'], 0.15, 'ea', 'one tube per 6 risers'),
    ], {'width': P(3, 'Stair width', 'ft'), 'rails': P(1, 'Handrails', 'rails', ((r'both sides|2 rails|two rails', 2),))}),

    R('rb_fence_wood', 'Wood fence: {picket}', 'sitework', 'linear', r'fence|picket|privacy', [
        ('picket', ['fence picket', 'dog ear picket', 'privacy picket', 'cedar picket', 'fence board'], lambda p: 12.0 / (p['pw'] + p['gap']) * 1.05, 'ea',
         'a picket every ({pw}" + {gap}") of fence + 5%', {'avoid': r'post|rail|gate|screw|nail'}),
        ('post', ['fence post', '4x4 post', '6x6 post', 'pt post'], lambda p: 1.0 / p['bay'] + 0.05, 'ea', 'posts every {bay} ft, plus corner and gate posts', {'avoid': r'cap|base|anchor|metal|steel'}),
        ('rail', ['fence rail', '2x4 rail', 'rail'], lambda p: p['rails'] * 1.05, 'lf', '{rails} horizontal rails + 5%', {'avoid': FRAME_AVOID + r'|post'}),
        ('concrete', ['concrete mix', 'fast setting concrete', 'post mix', 'concrete'], None, 'lb', 'two 80 lb bags per post set',
         C(pack(lambda p: p['bay'] / 2.0, 80, 'lb'), avoid=r'ready|truck|block|form')),
        ('cap', ['post cap', 'fence post cap'], lambda p: 1.0 / p['bay'], 'ea', 'one cap per post'),
        ('screw', ['deck screw', 'exterior screw', 'fence screw', 'nail'], None, 'ea', 'two fasteners per picket per rail',
         C(fast(lambda p: 2.0 * p['rails'] * 12.0 / (p['pw'] + p['gap']) * 1.05, SCREW_DECK))),
        ('gate', ['gate hardware', 'gate hinge', 'gate latch'], 0.02, 'ea', 'one gate set per 50 LF'),
        ('stain', ['fence stain', 'wood stain', 'sealer'], lambda p: 2.0 * p['fht'] / 250.0 * 1.1, 'gal', 'both faces of a {fht} ft fence at 250 SF per gal'),
    ], {'pw': P(5.5, 'Picket width', 'in'), 'gap': P(0.5, 'Picket gap', 'in'), 'bay': P(8, 'Post spacing', 'ft', (r"(\d{1,2})\s*(?:'|ft)\s*o\.?c",)),
        'rails': P(3, 'Horizontal rails', 'rails'), 'fht': P(6, 'Fence height', 'ft', (r"(\d{1,2})\s*(?:'|ft)\s*(?:high|tall|fence)",))}),

    R('rb_frp_wall', 'FRP wall panels: {panel}', 'wall covering', 'area', r'\bfrp\b|fiberglass reinforced|fiberglass panel', [
        ('panel', ['frp panel', 'fiberglass reinforced panel', 'frp'], 1.12, 'sf', 'wall area + 12% for 4x8 panels cut around openings', {'avoid': r'trim|molding|adhesive|rivet|sealant|divider'}),
        ('adhesive', ['frp adhesive', 'panel adhesive', 'adhesive'], None, 'gal', 'one gallon of adhesive per {adh_sf} SF', C(pack(lambda p: p['adh_sf'], 1, 'gal'))),
        ('trim', ['frp trim', 'frp molding', 'division bar', 'inside corner', 'frp divider'], lambda p: p['trim_lf'], 'lf', '{trim_lf} LF of dividers, corners and cap per SF'),
        ('rivet', ['frp rivet', 'pop rivet', 'rivet'], None, 'ea', 'rivets at 12" around the panel edges: about 0.35 per SF', C(fast(0.35))),
        ('seal', ['frp sealant', 'silicone sealant', 'sealant'], lambda p: p['trim_lf'] / 40.0, 'ea', 'one tube per 40 LF of joint'),
        ('roller', ['adhesive roller', 'roller'], 1.0 / 1000.0, 'ea', 'consumable'),
    ], {'adh_sf': P(50, 'FRP adhesive coverage', 'SF per gal'), 'trim_lf': P(0.3, 'Trim per SF', 'LF')}),

    # ══ 07 thermal and moisture ════════════════════════════════════════════════════════════════════════════════════════
    R('membrane_roof', 'Mechanically attached membrane roof: {membrane}', 'roofing', 'area', r'tpo|epdm|membrane|modified bitumen|mod bit|pvc roof|built[- ]up', [
        ('membrane', ['tpo membrane', 'pvc membrane', 'epdm membrane', 'single ply membrane', 'tpo', 'membrane'], 1.10, 'sf',
         'roof area + 10% for laps, seams and rolled-up edges', {'avoid': r'adhesive|fastener|plate|bar|sealant|primer|flashing|boot|walk'}),
        ('insul', ['polyiso', 'roof insulation', 'iso board', 'polyisocyanurate'], lambda p: p['layers'] * 1.05, 'sf',
         '{layers} layers of polyiso, roof area + 5% each', {'avoid': r'fastener|plate|adhesive|cover|screw|batt|tapered'}),
        ('cover', ['cover board', 'gypsum cover board', 'recovery board', 'densdeck'], 1.05, 'sf', 'roof area + 5%, where a cover board is specified'),
        ('screw', ['insulation fastener', 'roofing screw', 'deck screw', 'membrane fastener'], None, 'ea',
         'insulation fasteners one per {ifast_sf} SF per layer, plus the membrane fasteners at the seams (1 per 3 SF)',
         C(fast(lambda p: p['layers'] / p['ifast_sf'] + 0.33, 20.0))),
        ('plate', ['fastener plate', 'insulation plate', 'seam plate', 'stress plate'], None, 'ea', 'one plate for each fastener', C(fast(lambda p: p['layers'] / p['ifast_sf'] + 0.33))),
        ('bar', ['termination bar', 'term bar', 'batten bar'], lambda p: p['edge_lf'] * 1.05, 'lf', 'termination bar along walls and curbs: {edge_lf} LF per SF + 5%'),
        ('seal', ['lap sealant', 'water cutoff', 'sealant', 'pourable sealer'], lambda p: p['edge_lf'] / 25.0, 'ea', 'one tube per 25 LF of termination'),
        ('flash', ['pipe boot', 'pre-molded boot', 'flashing boot'], 0.001, 'ea', 'one pipe boot per 1,000 SF'),
        ('walk', ['walkway pad', 'roof walk pad', 'walkway'], 0.01, 'lf', 'a walk pad path to each unit: about 1 LF per 100 SF'),
    ], {'layers': P(2, 'Insulation layers', 'layers'), 'ifast_sf': P(2, 'Roof area per insulation fastener', 'SF'), 'edge_lf': P(0.06, 'Terminations per SF', 'LF')}),

    R('roof_system', 'Adhered membrane roof: {membrane} over {insul}', 'roofing', 'area', r'tpo|epdm|pvc roof|membrane', [
        ('membrane', ['tpo membrane', 'epdm', 'pvc membrane', 'membrane'], 1.10, 'sf', 'roof area + 10% for laps and cuts', {'avoid': r'adhesive|fastener|plate|bar|sealant|primer|flashing|boot'}),
        ('adhesive', ['bonding adhesive', 'membrane adhesive', 'water based bonding adhesive', 'adhesive'], None, 'gal',
         'bonding adhesive on deck and membrane: one gallon per {bond_sf} SF',
         C(pack(lambda p: p['bond_sf'], 1, 'gal'), avoid=r'flooring|tile|carpet|panel|construction')),
        ('insul', ['polyiso', 'iso board', 'roof insulation', 'insulation'], 1.05, 'sf', 'roof area + 5%', {'avoid': r'fastener|plate|adhesive|cover|screw|batt'}),
        ('cover', ['cover board', 'gypsum cover board', 'recovery board', 'densdeck'], 1.05, 'sf', 'roof area + 5% over the insulation'),
        ('plate', ['fastener plate', 'insulation plate', 'plate'], None, 'ea', 'one plate per {plate_sf} SF', C(fast(lambda p: 1.0 / p['plate_sf']))),
        ('screw', ['insulation fastener', 'roofing screw', 'deck screw'], None, 'ea', 'one fastener per plate', C(fast(lambda p: 1.0 / p['plate_sf'], 20.0))),
        ('primer', ['roof primer', 'substrate primer', 'primer'], None, 'gal', 'primer at the edge and flashing areas: one gallon per 400 SF of roof', C(pack(400, 1, 'gal'))),
        ('bar', ['termination bar', 'term bar'], 0.06 * 1.05, 'lf', 'terminations about 0.06 LF per SF + 5%'),
        ('seal', ['lap sealant', 'water cutoff', 'sealant'], 0.06 / 25.0, 'ea', 'one tube per 25 LF of termination'),
    ], {'plate_sf': P(2, 'Floor area per insulation fastener', 'SF'), 'bond_sf': P(60, 'Bonding adhesive coverage (both surfaces)', 'SF per gal')}),

    R('rb_modbit_roof', 'Two-ply modified bitumen roof: {cap}', 'roofing', 'area', r'mod(ified)? ?bit|cap sheet|base sheet|torch|smooth surface|granulated', [
        ('cap', ['mod bit cap sheet', 'modified bitumen cap sheet', 'granulated cap sheet', 'cap sheet'], 1.12, 'sf',
         'cap ply: roof area + 12% for 4" side and 6" end laps and waste', {'avoid': r'base|adhesive|primer|flashing'}),
        ('base', ['mod bit base sheet', 'base ply', 'base sheet', 'modified bitumen base'], 1.12, 'sf', 'base ply: roof area + 12% laps'),
        ('adhesive', ['cold applied adhesive', 'cold process adhesive', 'bitumen adhesive', 'roof adhesive'], 2.0 * 1.5 / 100.0, 'gal',
         'cold adhesive 1.5 gal per square per ply, two plies', {'avoid': r'flooring|tile|carpet'}),
        ('primer', ['asphalt primer', 'bitumen primer', 'roof primer'], 0.75 / 100.0, 'gal', 'primer at 0.75 gal per square'),
        ('insul', ['polyiso', 'roof insulation', 'iso board'], 1.05, 'sf', 'roof area + 5%', {'avoid': r'fastener|plate|adhesive|cover|screw'}),
        ('cover', ['cover board', 'gypsum cover board', 'recovery board'], 1.05, 'sf', 'roof area + 5%'),
        ('plate', ['fastener plate', 'insulation plate'], None, 'ea', 'one plate per 2 SF per insulation layer', C(fast(0.5))),
        ('screw', ['insulation fastener', 'roofing screw'], None, 'ea', 'one fastener per plate', C(fast(0.5, 20.0))),
        ('flash', ['flashing cement', 'roof cement', 'plastic cement', 'mastic'], 0.01, 'gal', 'cement at laps, flashing and penetrations: about 1 gal per 100 SF'),
        ('bar', ['termination bar', 'term bar'], 0.06 * 1.05, 'lf', 'terminations about 0.06 LF per SF + 5%'),
    ]),

    R('rb_epdm_ballasted', 'Ballasted EPDM roof: {membrane}', 'roofing', 'area', r'epdm|ballast|loose[- ]laid', [
        ('membrane', ['epdm membrane', 'epdm 60', 'epdm', 'rubber roof membrane'], 1.08, 'sf', 'roof area + 8%: large sheets, few seams', {'avoid': r'adhesive|tape|primer|flashing|boot|ballast'}),
        ('stone', ['ballast stone', 'river rock', 'washed stone', 'roof gravel', 'ballast'], lambda p: p['psf'] / 2000.0 * 1.05, 'ton',
         '{psf} lb per SF of 1-1/2" to 2-1/2" washed stone + 5%'),
        ('fabric', ['protection fabric', 'separation fabric', 'geotextile', 'fleece', 'slip sheet'], 1.10, 'sf', 'roof area + 10% laps under the ballast'),
        ('insul', ['polyiso', 'roof insulation', 'iso board', 'xps', 'insulation'], 1.05, 'sf', 'roof area + 5%, loose laid', {'avoid': r'fastener|plate|adhesive|screw|batt'}),
        ('tape', ['seam tape', 'splice tape', 'splice cover tape'], 0.07, 'lf', 'seams every 30 ft of sheet width + 5% at laps'),
        ('splice', ['splice adhesive', 'splice primer', 'seam primer'], 0.01, 'gal', 'splice primer or adhesive: about 1 gal per 100 SF'),
        ('bar', ['termination bar', 'term bar'], 0.06 * 1.05, 'lf', 'perimeter and penetrations: about 0.06 LF per SF + 5%'),
        ('seal', ['lap sealant', 'water cutoff', 'sealant'], 0.06 / 25.0, 'ea', 'one tube per 25 LF of termination'),
        ('paver', ['roof paver', 'ballast paver', 'paver'], 0.02, 'sf', 'pavers at walk and hatch areas, about 2% of the roof'),
    ], {'psf': P(12, 'Ballast weight', 'psf')}),

    R('rb_coping', 'Metal coping: {cope}', 'roofing', 'linear', r'coping|parapet cap', [
        ('cope', ['metal coping', 'aluminum coping', 'coping cap', 'coping', 'parapet cap'], 1.05, 'lf', 'run + 5% for laps and cuts', {'avoid': r'splice|cleat|clip|sealant|tape|nailer'}),
        ('splice', ['coping splice plate', 'splice plate', 'splice cover'], 0.1, 'ea', 'a splice plate every 10 ft'),
        ('cleat', ['coping cleat', 'continuous cleat', 'cleat', 'anchor bar'], 1.05, 'lf', 'continuous cleat on each face + 5%', {'avoid': r'nailer'}),
        ('nailer', ['wood nailer', 'pt nailer', 'treated blocking', 'blocking'], 1.05, 'lf', 'treated wood nailer on top of the wall + 5%', {'avoid': FRAME_AVOID}),
        ('under', ['self adhering underlayment', 'peel and stick underlayment', 'underlayment'], lambda p: (p['wall_w'] + 8.0) / 12.0 * 1.10, 'sf',
         'underlayment under the metal, {wall_w}" wall + 8" lap + 10%'),
        ('butyl', ['butyl tape', 'butyl sealant tape'], 0.2, 'lf', 'butyl at every splice and end: about 0.2 LF per LF'),
        ('screw', ['coping screw', 'stainless screw', 'sheet metal screw', 'self drilling screw'], None, 'ea', 'fasteners at 12" through the cleats and nailer', C(fast(2.0, 6.0))),
        ('seal', ['polyurethane sealant', 'sealant', 'caulk'], 0.04, 'ea', 'sealant at splices and ends: one tube per 25 LF', {'avoid': r'firestop'}),
    ], {'wall_w': P(8, 'Parapet width', 'in', (r'(\d{1,2})\s*(?:"|in)\s*(?:wide|parapet|coping)',))}),

    R('rb_parapet_flash', 'Parapet base flashing: {flash}', 'roofing', 'linear', r'base flashing|flashing membrane|parapet flashing|wall flashing', [
        ('flash', ['base flashing membrane', 'flashing membrane', 'membrane flashing', 'tpo flashing', 'base flashing'], lambda p: (p['hgt'] + 6.0) / 12.0 * 1.12, 'sf',
         '{hgt}" up the wall + 6" onto the roof, + 12% for laps and corners', {'avoid': r'adhesive|bar|sealant|primer|fastener'}),
        ('adhesive', ['bonding adhesive', 'flashing adhesive', 'contact adhesive'], None, 'gal', 'one gallon per {adh_sf} SF (both surfaces)',
         C(pack(lambda p: p['adh_sf'] / ((p['hgt'] + 6.0) / 12.0), 1, 'gal'), avoid=r'flooring|tile|carpet')),
        ('cant', ['cant strip', 'wood cant', 'fiber cant'], 1.05, 'lf', '4" cant at the wall base + 5%'),
        ('bar', ['termination bar', 'term bar'], 1.05, 'lf', 'bar along the top of the flashing + 5%'),
        ('screw', ['termination bar fastener', 'masonry anchor', 'concrete anchor', 'drive pin'], None, 'ea', 'fasteners at 8" through the bar', C(fast(1.5))),
        ('counter', ['counterflashing', 'counter flashing', 'reglet flashing'], 1.05, 'lf', 'metal counterflashing over the membrane + 5%'),
        ('seal', ['polyurethane sealant', 'lap sealant', 'sealant'], 0.04, 'ea', 'sealant at the bar and counterflashing: one tube per 25 LF', {'avoid': r'firestop'}),
        ('corner', ['inside corner', 'outside corner', 'pre-molded corner'], 0.06, 'ea', 'a pre-molded corner every 16 LF'),
    ], {'hgt': P(12, 'Flashing height up the wall', 'in', (r'(\d{1,2})\s*(?:"|in)\s*(?:flashing|high|up)',)), 'adh_sf': P(60, 'Adhesive coverage (both surfaces)', 'SF per gal')}),

    R('rb_roof_drain', 'Roof drain with leader: {drain}', 'roofing', 'count', r'roof drain|overflow drain|\brd\b', [
        ('drain', ['roof drain', 'overflow roof drain', 'main roof drain'], 1, 'ea', 'one drain body', {'avoid': r'dome|strainer|sump|pipe|coupling|hanger'}),
        ('dome', ['drain dome', 'strainer', 'drain strainer', 'cast iron dome'], 1, 'ea', 'one dome or strainer per drain'),
        ('sump', ['sump receiver', 'sump pan', 'drain sump'], 1, 'ea', 'where a sump pan is specified'),
        ('flash', ['lead flashing', 'drain flashing', 'drain membrane', 'flashing membrane'], 18.0, 'sf', 'a 4 ft x 4 ft flashing sheet around the drain + 10%'),
        ('pipe', ['cast iron pipe', 'cast iron soil pipe', 'pvc dwv pipe', 'dwv pipe', 'roof drain pipe'], lambda p: p['drop'] * 1.05, 'lf', '{drop} ft of leader + 5%', {'avoid': r'coupling|hanger|fitting|elbow'}),
        ('coupling', ['no-hub coupling', 'no hub coupling', 'pipe coupling', 'mechanical coupling'], lambda p: p['drop'] / 10.0 + 2.0, 'ea', 'a coupling every 10 ft plus two at the offset'),
        ('hanger', ['pipe hanger', 'clevis hanger', 'riser clamp', 'hanger'], lambda p: p['drop'] / 5.0 + 1.0, 'ea', 'one hanger per 5 ft of leader plus a riser clamp'),
        ('elbow', ['cast iron elbow', 'pvc elbow', 'dwv elbow', '45 elbow', 'elbow'], 2, 'ea', 'two bends at the offset'),
        ('seal', ['roof sealant', 'lap sealant', 'sealant'], 1, 'ea', 'one tube at the clamping ring'),
        ('insul', ['pipe insulation', 'drain insulation', 'condensate insulation'], lambda p: p['drop'] * 1.05, 'lf', 'insulate the leader against condensation + 5%'),
    ], {'drop': P(25, 'Leader length', 'ft', (r"(\d{1,2})\s*(?:'|ft)\s*(?:drop|leader)",))}),

    R('shingle_roof', 'Shingle roof: {shingle}', 'roofing', 'area', r'shingle', [
        ('shingle', ['architectural shingle', 'asphalt shingle', '3 tab shingle', 'shingle'], None, 'sf',
         'roof area + 10% waste (3 bundles per square, 33 SF per bundle)',
         C(first(need(1.10, 'sf'), fixed(('bundle',), 33.33 / 1.10)), avoid=r'starter|ridge|hip|cap\b|nail|underlayment|vent')),
        ('underlay', ['synthetic underlayment', 'roofing underlayment', 'underlayment', 'felt'], 1.10, 'sf', 'roof area + 10% laps', {'avoid': r'ice|water shield|high temp|self'}),
        ('ice', ['ice and water shield', 'ice & water', 'self adhering underlayment', 'peel and stick'], lambda p: p['ice'] * 1.10, 'sf',
         'eaves 3 ft up, valleys and penetrations: {ice} SF per SF of roof + 10%'),
        ('drip', ['drip edge', 'eave drip edge'], lambda p: p['edge_lf'] * 1.05, 'lf', 'eave and rake: {edge_lf} LF per SF + 5%'),
        ('starter', ['starter strip', 'starter shingle', 'shingle starter'], lambda p: p['edge_lf'] * 1.05, 'lf', 'starter along eaves and rakes + 5%'),
        ('cap', ['hip and ridge cap', 'ridge cap shingle', 'ridge cap', 'hip cap'], lambda p: p['ridge_lf'] * 1.05, 'lf', 'hips and ridges: {ridge_lf} LF per SF + 5%', {'avoid': r'vent|metal|24 ga|26 ga'}),
        ('vent', ['ridge vent', 'shingle over ridge vent'], lambda p: p['ridge_lf'] * 0.7, 'lf', 'ridge vent along about 70% of the ridge and hip length'),
        ('nail', ['roofing nail', 'coil nail', 'coil roofing nail'], None, 'ea', 'four nails per shingle, about 340 per square, + 5%',
         C(fast(3.4 * 1.05, NAIL_ROOF), avoid=r'framing|finish|duplex')),
        ('boot', ['pipe boot', 'pipe flashing', 'roof jack', 'plumbing vent flashing'], 0.002, 'ea', 'two pipe flashings per 1,000 SF'),
        ('cement', ['roof cement', 'plastic cement', 'roofing sealant'], 0.005, 'ea', 'one tube per 2 squares at laps, flashings and edges'),
        ('step', ['step flashing', 'roof flashing', 'valley flashing'], lambda p: p['wall_lf'], 'lf', 'step flashing and valley metal: {wall_lf} LF per SF'),
    ], {'ice': P(0.08, 'Self-adhering membrane per SF of roof', 'SF'), 'edge_lf': P(0.08, 'Eave and rake edge per SF of roof', 'LF'),
        'ridge_lf': P(0.05, 'Hip and ridge per SF of roof', 'LF'), 'wall_lf': P(0.02, 'Step flashing and valleys per SF of roof', 'LF')}),

    R('rb_tile_roof', 'Tile roof: {tile}', 'roofing', 'area', r'roof tile|clay tile|concrete tile|barrel tile|s-tile|flat tile', [
        ('tile', ['concrete roof tile', 'clay roof tile', 'roof tile', 'barrel tile', 'flat roof tile'], lambda p: p['per_sf'] * 1.05, 'ea', '{per_sf} tiles per SF (about 90 per square) + 5% breakage',
         {'avoid': r'ridge|hip|closure|batten|clip|screw|nail|foam|mortar'}),
        ('under', ['roof underlayment', 'self adhering underlayment', 'high temp underlayment', 'underlayment', 'felt'], 1.15, 'sf', 'two-ply or self-adhered underlayment, + 15% laps and valleys'),
        ('batten', ['roof batten', 'tile batten', 'counter batten', 'batten'], lambda p: 12.0 / p['expo'] * 1.05, 'lf', 'one batten per {expo}" of slope + 5%', {'avoid': FRAME_AVOID}),
        ('clip', ['tile clip', 'tile hook', 'wind clip'], None, 'ea', 'one clip per tile at eaves, rakes and in high wind: about 30% of tiles', C(fast(lambda p: p['per_sf'] * 0.3))),
        ('nail', ['roofing nail', 'tile nail', 'batten screw', 'screw'], None, 'ea', 'two fasteners per tile + 5%', C(fast(lambda p: p['per_sf'] * 2.1, NAIL_ROOF))),
        ('ridge', ['ridge tile', 'hip tile', 'ridge hip tile', 'tile ridge'], lambda p: p['ridge_lf'] / 1.4, 'ea', 'hips and ridges {ridge_lf} LF per SF, one 18" piece per 1.4 LF'),
        ('closure', ['eave closure', 'bird stop', 'tile closure', 'rake closure'], lambda p: p['edge_lf'] * 1.05, 'lf', 'closure at eaves and rakes + 5%'),
        ('valley', ['valley metal', 'w valley', 'valley flashing'], lambda p: p['valley_lf'] * 1.05, 'lf', '{valley_lf} LF of valley per SF + 5%'),
        ('foam', ['tile adhesive foam', 'roof tile adhesive', 'foam adhesive'], 1.0 / 400.0, 'ea', 'foam or mortar at ridges and rakes: one can per 400 SF'),
    ], {'per_sf': P(0.9, 'Tiles per SF', 'ea'), 'expo': P(13, 'Tile exposure', 'in'), 'ridge_lf': P(0.05, 'Hip and ridge per SF', 'LF'),
        'edge_lf': P(0.08, 'Eave and rake per SF', 'LF'), 'valley_lf': P(0.02, 'Valley per SF', 'LF')}),

    R('rb_metal_roof_exposed', 'Exposed fastener metal roof: {panel}', 'roofing', 'area', r'r-panel|corrugated|exposed fastener|ag panel|u-panel|metal roof panel', [
        ('panel', ['r-panel', 'corrugated metal panel', 'exposed fastener panel', 'metal roof panel', 'ag panel'], 1.10, 'sf', 'roof area + 10% for 1-1/2" laps, end laps and trim cuts',
         {'avoid': r'clip|ridge|trim|closure|screw|tape|sealant|standing'}),
        ('under', ['synthetic underlayment', 'high temp underlayment', 'roof underlayment', 'underlayment'], 1.10, 'sf', 'roof area + 10% laps'),
        ('screw', ['roofing screw', 'panel screw', 'metal roofing screw', 'screw with washer', 'self drilling screw'], None, 'ea', 'about 0.9 screws per SF + 5% (purlins 24" o.c., 4 per 3 ft panel width)',
         C(fast(0.9 * 1.05, 11.0))),
        ('closure', ['inside closure', 'outside closure', 'foam closure', 'closure strip'], lambda p: 2.0 * p['edge_lf'], 'lf', 'inside and outside closures at the eave and ridge'),
        ('tape', ['butyl tape', 'tape sealant', 'butyl sealant tape'], 0.36 * 1.05, 'lf', 'side laps one line per 3 ft panel width + 5%, plus end laps'),
        ('ridge', ['ridge cap', 'metal ridge cap', 'hip cap'], lambda p: p['ridge_lf'] * 1.05, 'lf', 'ridge and hips {ridge_lf} LF per SF + 5%'),
        ('drip', ['eave trim', 'drip edge', 'gable trim', 'rake trim'], lambda p: p['edge_lf'] * 1.05, 'lf', 'eave and rake trim {edge_lf} LF per SF + 5%'),
        ('seal', ['polyurethane sealant', 'roofing sealant', 'sealant'], lambda p: (p['edge_lf'] + p['ridge_lf']) / 25.0, 'ea', 'sealant at trim laps: one tube per 25 LF', {'avoid': r'firestop'}),
        ('boot', ['pipe boot', 'roof jack', 'epdm pipe flashing'], 0.002, 'ea', 'two penetrations per 1,000 SF'),
        ('rivet', ['pop rivet', 'rivet', 'trim screw'], None, 'ea', 'trim fasteners at 12" along edges, ridge and laps', C(fast(lambda p: 1.2 * (p['edge_lf'] + p['ridge_lf'])))),
    ], {'edge_lf': P(0.07, 'Eave and rake per SF', 'LF'), 'ridge_lf': P(0.04, 'Ridge and hip per SF', 'LF')}),

    R('standing_seam', 'Standing seam roof: {panel}', 'roofing', 'area', r'standing seam|metal roof panel|snap[- ]lock', [
        ('panel', ['standing seam panel', 'standing seam', 'metal roof panel', 'snap lock panel'], 1.08, 'sf', 'roof area + 8% for laps, trim cuts and waste',
         {'avoid': r'clip|ridge|trim|closure|screw|tape|sealant'}),
        ('underlay', ['high temp underlayment', 'roof underlayment', 'underlayment'], 1.10, 'sf', 'roof area + 10% laps', {'prefer': r'high temp'}),
        ('clip', ['standing seam clip', 'panel clip', 'roof clip'], lambda p: 144.0 / (p['pw'] * p['clip']) * 1.05, 'ea', 'a clip every {clip}" on {pw}" panels + 5%', {'avoid': r'h-clip|plywood'}),
        ('screw', ['pancake head screw', 'clip screw', 'panel screw'], None, 'ea', 'two screws per clip', C(fast(lambda p: 2.0 * 144.0 / (p['pw'] * p['clip']) * 1.05, 8.0))),
        ('closure', ['inside closure', 'outside closure', 'closure strip', 'ridge closure'], lambda p: 2.0 * p['edge_lf'], 'lf', 'closures at eave and ridge'),
        ('ridge', ['ridge cap', 'metal ridge cap', 'hip cap', 'ridge flashing'], lambda p: p['ridge_lf'] * 1.05, 'lf', 'ridge and hips {ridge_lf} LF per SF + 5%'),
        ('eave', ['eave trim', 'drip edge', 'gutter apron', 'eave flashing'], lambda p: p['edge_lf'] * 0.5, 'lf', 'eave trim along half the edge'),
        ('rake', ['rake trim', 'gable trim', 'rake flashing'], lambda p: p['edge_lf'] * 0.5, 'lf', 'rake trim along half the edge'),
        ('butyl', ['butyl tape', 'sealant tape', 'butyl sealant tape'], lambda p: (p['edge_lf'] + p['ridge_lf']) * 2.0, 'lf', 'tape at every trim lap and end'),
        ('seal', ['polyurethane sealant', 'roofing sealant', 'sealant'], lambda p: (p['edge_lf'] + p['ridge_lf']) / 25.0, 'ea', 'one tube per 25 LF of trim', {'avoid': r'firestop'}),
    ], {'pw': P(16, 'Panel coverage width', 'in', (r'(\d{2})\s*(?:"|in)\s*(?:panel|wide|coverage)',)), 'clip': P(24, 'Clip spacing', 'in'),
        'edge_lf': P(0.07, 'Eave and rake per SF', 'LF'), 'ridge_lf': P(0.04, 'Ridge and hip per SF', 'LF')}),

    R('rb_gutter', 'Gutter with downspouts: {gutter}', 'roofing', 'linear', r'gutter|downspout|rain leader', [
        ('gutter', ['seamless gutter', 'aluminum gutter', 'k style gutter', 'gutter'], 1.05, 'lf', 'eave run + 5% for miters and ends', {'avoid': r'hanger|downspout|cap|elbow|guard|strap|outlet'}),
        ('hanger', ['gutter hanger', 'hidden hanger', 'gutter spike', 'gutter bracket'], 0.55, 'ea', 'a hanger every 24" + ends'),
        ('cap', ['gutter end cap', 'end cap'], lambda p: 2.0 / p['run'], 'ea', 'an end cap at each end of a {run} ft run'),
        ('corner', ['gutter corner', 'inside corner', 'outside corner', 'gutter miter'], lambda p: 1.0 / p['run'], 'ea', 'about one mitered corner per run'),
        ('outlet', ['gutter outlet', 'downspout outlet', 'drop outlet'], lambda p: 1.0 / p['run'], 'ea', 'one outlet per run'),
        ('spout', ['downspout', 'rain leader', '2x3 downspout', '3x4 downspout'], lambda p: p['fall'] / p['run'] * 1.05, 'lf', '{fall} ft of downspout per {run} ft of gutter + 5%', {'avoid': r'strap|elbow|outlet'}),
        ('strap', ['downspout strap', 'downspout bracket', 'leader strap'], lambda p: p['fall'] / 5.0 / p['run'] + 0.1, 'ea', 'a strap every 5 ft of downspout'),
        ('elbow', ['downspout elbow', 'gutter elbow', 'a elbow', 'b elbow'], lambda p: 3.0 / p['run'], 'ea', 'three elbows per downspout'),
        ('splash', ['splash block', 'downspout extension', 'downspout adapter'], lambda p: 1.0 / p['run'], 'ea', 'one at each downspout'),
        ('seal', ['gutter sealant', 'sealant', 'caulk'], lambda p: 4.0 / p['run'], 'ea', 'sealant at every end, outlet and corner, 4 per run', {'avoid': r'firestop'}),
        ('guard', ['gutter guard', 'leaf guard', 'gutter screen'], 1.0, 'lf', 'where gutter guards are specified'),
    ], {'run': P(40, 'Average gutter run per downspout', 'ft'), 'fall': P(10, 'Downspout height', 'ft')}),

    R('rb_thru_wall_flashing', 'Through-wall flashing: {flash}', 'waterproofing', 'linear', r'through[- ]?wall flashing|masonry flashing|wall flashing|flashing membrane', [
        ('flash', ['through wall flashing', 'masonry flashing', 'copper fabric flashing', 'flashing membrane', 'flashing'], None, 'lf',
         '{wid}" wide, run + 10% for laps and returns; sold by the LF or by the SF',
         C(first(need(1.10, 'lf'), need(lambda p: p['wid'] / 12.0 * 1.10, 'sf')), avoid=r'drip|weep|sealant|bar|adhesive|termination')),
        ('drip', ['drip edge', 'flashing drip', 'metal drip'], 1.05, 'lf', 'stainless or galvanized drip edge at the outer face + 5%'),
        ('weep', ['weep vent', 'weep hole', 'weep tube', 'weep'], 0.5, 'ea', 'a weep every 24"', {'avoid': r'screed'}),
        ('dam', ['end dam', 'flashing end dam', 'pre-formed end dam'], 0.05, 'ea', 'an end dam at each end of a 20 ft run'),
        ('adhesive', ['flashing mastic', 'flashing adhesive', 'mastic', 'lap sealant'], 0.03, 'ea', 'mastic at laps and the back edge: one tube per 30 LF'),
        ('bar', ['termination bar', 'flashing bar', 'reglet'], 1.0, 'lf', 'where the flashing terminates in a reglet or against a bar'),
        ('mesh', ['mortar net', 'weep mesh', 'cavity drainage mesh', 'mortar deflection'], 1.0, 'lf', 'drainage mesh above the flashing where specified'),
        ('seal', ['polyurethane sealant', 'sealant'], 0.02, 'ea', 'sealant at the head and ends: one tube per 50 LF', {'avoid': r'firestop'}),
    ], {'wid': P(12, 'Flashing width', 'in', (r'(\d{1,2})\s*(?:"|in)\s*(?:wide|flashing)',))}),

    R('below_grade', 'Below-grade waterproofing: {membrane}', 'waterproofing', 'area', r'waterproof|dampproof|bentonite|drainage board|sheet membrane', [
        ('membrane', ['sheet membrane', 'self adhering waterproofing', 'waterproofing membrane', 'bentonite', 'waterproofing', 'dampproofing'], 1.10, 'sf',
         'wall area + 10% for 3" side and 6" end laps and corners', {'avoid': r'primer|mastic|board|drain|bar|sealant|protection'}),
        ('primer', ['membrane primer', 'waterproofing primer', 'asphalt primer', 'primer'], None, 'gal', 'primer on concrete and masonry: one gallon per {primer_sf} SF',
         C(pack(lambda p: p['primer_sf'], 1, 'gal'), avoid=r'paint|pva|metal')),
        ('mastic', ['detail mastic', 'membrane mastic', 'termination mastic', 'flashing mastic'], lambda p: 1.0 / p['wall_h'] / 25.0, 'ea', 'mastic at terminations and penetrations: one tube per 25 LF'),
        ('board', ['drainage board', 'dimple board', 'drainage mat', 'drainage composite'], 1.08, 'sf', 'wall area + 8% laps', {'avoid': r'fastener|adhesive'}),
        ('protect', ['protection board', 'protection course', 'fiberboard protection', 'asphalt protection board'], 1.05, 'sf', 'protection board where no drainage board, + 5%'),
        ('cove', ['cant strip', 'cove mastic', 'cove'], lambda p: 1.0 / p['wall_h'], 'lf', 'cant or cove at the footing, one per {wall_h} ft of wall height'),
        ('bar', ['termination bar', 'term bar'], lambda p: 1.05 / p['wall_h'], 'lf', 'bar along the top, one per {wall_h} ft of height + 5%'),
        ('fastener', ['termination bar fastener', 'masonry anchor', 'concrete anchor', 'drive pin'], None, 'ea', 'fasteners at 8" through the bar', C(fast(lambda p: 1.5 / p['wall_h']))),
        ('seal', ['polyurethane sealant', 'sealant', 'termination sealant'], lambda p: 1.0 / p['wall_h'] / 25.0, 'ea', 'sealant over the bar: one tube per 25 LF', {'avoid': r'firestop'}),
        ('fabric', ['filter fabric', 'geotextile', 'drainage fabric'], 1.10, 'sf', 'filter fabric over the drainage board where specified'),
    ], {'primer_sf': P(300, 'Primer coverage', 'SF per gal'), 'wall_h': ht(10, 'Wall height')}),

    R('rb_fluid_applied', 'Fluid-applied waterproofing: {fluid}', 'waterproofing', 'area', r'fluid applied|liquid applied|liquid membrane|hot applied|cold applied|urethane membrane|plaza', [
        ('fluid', ['fluid applied waterproofing', 'liquid applied membrane', 'liquid membrane', 'fluid applied membrane', 'urethane waterproofing'], lambda p: p['mil'] / 1604.0 * 1.12, 'gal',
         '{mil} mils wet = {mil}/1604 gal per SF + 12% for surface texture and waste', {'avoid': r'primer|fabric|board|bar|sealant|mat\b'}),
        ('primer', ['membrane primer', 'waterproofing primer', 'concrete primer', 'primer'], 1.0 / 250.0, 'gal', 'primer at 250 SF per gal', {'avoid': r'paint|pva|metal'}),
        ('fabric', ['reinforcing fabric', 'polyester fabric', 'reinforcement fabric', 'fabric'], 0.15, 'sf', 'reinforcing fabric at cracks, joints, corners and penetrations: about 15% of the area'),
        ('drain', ['drainage mat', 'drainage composite', 'drainage board', 'drain mat'], 1.08, 'sf', 'area + 8% laps'),
        ('protect', ['protection board', 'protection course', 'protection mat'], 1.05, 'sf', 'area + 5% under the topping or pavers'),
        ('bar', ['termination bar', 'term bar'], 0.05, 'lf', 'terminations about 0.05 LF per SF'),
        ('seal', ['polyurethane sealant', 'sealant', 'detail sealant'], 0.002, 'ea', 'sealant at terminations and joints: one tube per 500 SF', {'avoid': r'firestop'}),
        ('rod', ['backer rod'], 0.03, 'lf', 'joint backer rod'),
        ('sand', ['broadcast sand', 'aggregate', 'silica sand'], None, 'lb', 'broadcast on the wet coat at traffic surfaces: 0.5 lb per SF', C(pack(2.0, 1, 'lb'))),
    ], {'mil': P(60, 'Wet film thickness', 'mil', (r'(\d{2,3})\s*mils?',))}),

    R('rb_air_barrier_sheet', 'Sheet air and water barrier: {membrane}', 'waterproofing', 'area', r'air barrier|self adhered|peel and stick|vapor permeable|weather barrier membrane', [
        ('membrane', ['self adhered air barrier', 'air and water barrier membrane', 'air barrier membrane', 'peel and stick membrane', 'air barrier'], 1.12, 'sf',
         'wall area + 12% for 3" laps, corners and openings', {'avoid': r'primer|tape|sealant|mastic|strip|bar|fluid'}),
        ('primer', ['barrier primer', 'membrane primer', 'surface conditioner', 'primer'], None, 'gal', 'primer on masonry, concrete and gypsum sheathing: one gallon per {primer_sf} SF',
         C(pack(lambda p: p['primer_sf'], 1, 'gal'), avoid=r'paint|pva|metal')),
        ('strip', ['transition strip', 'flashing membrane', 'rough opening flashing', 'window flashing tape'], 0.08, 'sf', 'rough openings, penetrations and transitions: about 8% of the wall'),
        ('seal', ['transition sealant', 'sealant', 'termination sealant'], 0.15 / 25.0, 'ea', 'sealant at terminations and penetrations: 0.15 LF per SF, one tube per 25 LF', {'avoid': r'firestop'}),
        ('bar', ['termination bar', 'term bar'], 0.02, 'lf', 'termination bar at tops and bases: about 0.02 LF per SF'),
        ('mastic', ['barrier mastic', 'detail mastic', 'termination mastic'], 0.003, 'ea', 'mastic edge sealing: one tube per 300 SF'),
        ('fastener', ['termination bar fastener', 'masonry anchor', 'drive pin', 'barrier fastener'], None, 'ea', 'fasteners at 8" through the bar', C(fast(0.03))),
    ], {'primer_sf': P(250, 'Primer coverage', 'SF per gal')}),

    R('rb_air_barrier_fluid', 'Fluid-applied air barrier: {fluid}', 'waterproofing', 'area', r'fluid applied air|liquid air barrier|spray air barrier|air barrier coating', [
        ('fluid', ['fluid applied air barrier', 'liquid air barrier', 'air barrier coating', 'fluid applied membrane'], lambda p: p['mil'] / 1604.0 * 1.15, 'gal',
         '{mil} wet mils: {mil}/1604 gal per SF + 15% for roughness and waste', {'avoid': r'primer|mesh|tape|sealant|joint'}),
        ('mesh', ['joint reinforcing mesh', 'fiberglass mesh tape', 'reinforcing mesh', 'mesh tape'], 0.4, 'lf', 'sheathing joints: about 0.375 LF per SF + 8% (4x8 panels)'),
        ('strip', ['transition strip', 'flashing membrane', 'rough opening flashing', 'flashing tape'], 0.08, 'sf', 'transitions and rough openings: about 8% of the wall'),
        ('seal', ['joint sealant', 'transition sealant', 'sealant'], 0.15 / 25.0, 'ea', 'sealant at penetrations and terminations: one tube per 25 LF', {'avoid': r'firestop'}),
        ('rod', ['backer rod'], 0.05, 'lf', 'at wide joints and gaps'),
        ('primer', ['barrier primer', 'primer'], None, 'gal', 'primer on substrates that need it: one gallon per 400 SF', C(pack(400, 1, 'gal'), avoid=r'paint|pva|metal')),
    ], {'mil': P(40, 'Wet film thickness', 'mil', (r'(\d{2})\s*mils?',))}),

    R('sealant', 'Sealant joint: {sealant}', 'waterproofing', 'linear', r'sealant|caulk', [
        ('sealant', ['polyurethane sealant', 'silicone sealant', 'sealant', 'caulk'], None, 'lf', 'one 10.1 oz cartridge per {bead_lf} LF of joint (the joint section decides it) + 5% waste',
         C(pack(lambda p: p['bead_lf'] / 1.05, 10.1, 'oz'), avoid=r'firestop|backer|primer|tape')),
        ('rod', ['backer rod', 'closed cell backer rod', 'joint backer'], 1.05, 'lf', 'joint length + 5%'),
        ('primer', ['sealant primer', 'joint primer'], None, 'oz', 'primer on porous substrates: about 1 oz per 20 LF', C(pack(20, 1, 'oz'))),
        ('tape', ['masking tape', 'painters tape'], 2.1, 'lf', 'tape on both edges, + 5%'),
        ('bond', ['bond breaker tape', 'bond breaker'], 1.05, 'lf', 'where there is no room for a backer rod'),
        ('clean', ['joint cleaner', 'solvent', 'isopropyl alcohol'], None, 'oz', 'solvent wipe: about 1 oz per 20 LF', C(pack(20, 1, 'oz'), avoid=r'paint thinner')),
    ], {'bead_lf': P(11, 'Joint per 10 oz cartridge (3/8 x 3/8)', 'LF', ((r'1/2\s*(?:"|in)?\s*x\s*1/2', 6), (r'3/4\s*(?:"|in)?\s*x\s*1/2', 4), (r'1/4\s*(?:"|in)?\s*x\s*1/4', 24)))}),

    R('batt', 'Insulation: {batt}', 'insulation', 'area', r'batt|insulation|mineral wool', [
        ('batt', ['batt insulation', 'fiberglass batt', 'mineral wool batt', 'batt', 'insulation', 'mineral wool'], 1.05, 'sf', 'insulated area + 5% for cuts at framing',
         {'avoid': r'rigid|foam board|spray|blown|polyiso|tape|poly|staple|vapor|baffle'}),
        ('poly', ['vapor retarder', 'polyethylene film', 'poly sheeting', '6 mil poly', 'vapor barrier'], 1.12, 'sf', 'where a vapor retarder is specified, + 12% laps', {'avoid': r'tape'}),
        ('tape', ['vapor barrier tape', 'poly tape', 'acoustical sealant tape', 'sheathing tape', 'seam tape'], 0.12, 'lf', 'poly seams and edges: about 0.12 LF per SF'),
        ('seal', ['acoustical sealant', 'acoustic sealant', 'sealant'], 0.01, 'ea', 'acoustical sealant at the top and bottom of sound walls: one tube per 100 SF'),
        ('staple', ['insulation staple', 'staple', 'insulation support'], None, 'ea', 'staples or supports at flanges: about 0.5 per SF', C(fast(0.5, 1.0))),
        ('baffle', ['rafter baffle', 'ventilation baffle', 'attic baffle', 'baffle'], 0.03, 'ea', 'baffles at attic eaves: about 1 per 30 SF'),
    ]),

    R('rb_rigid_wall_insul', 'Continuous insulation: {board}', 'insulation', 'area', r'rigid insulation|polyiso|xps|eps|continuous insulation|foam board|mineral wool board', [
        ('board', ['rigid insulation', 'continuous insulation', 'polyiso board', 'xps board', 'foam board', 'mineral wool board'], 1.06, 'sf', 'wall area + 6% for cuts and openings',
         {'avoid': r'fastener|screw|tape|adhesive|batt|spray|washer|plate'}),
        ('fastener', ['insulation fastener', 'cladding screw', 'cap fastener', 'insulation screw', 'rigid insulation fastener'], None, 'ea', 'one fastener per 3.2 SF (10 per 4x8 sheet) + 3%', C(fast(0.31 * 1.03, 12.0))),
        ('plate', ['insulation washer', 'insulation plate', 'fastener plate'], None, 'ea', 'a plate for each fastener', C(fast(0.31 * 1.03))),
        ('tape', ['insulation tape', 'seam tape', 'sheathing tape', 'flashing tape'], 0.41, 'lf', 'board joints: about 0.375 LF per SF + 10%'),
        ('foam', ['spray foam sealant', 'foam sealant', 'gap filler foam', 'foam'], 0.004, 'ea', 'foam at gaps and penetrations: one can per 250 SF'),
        ('adhesive', ['board adhesive', 'insulation adhesive', 'construction adhesive'], 0.01, 'ea', 'dabs at the back where adhered'),
        ('girt', ['z girt', 'furring strip', 'cladding furring', 'hat channel'], lambda p: 12.0 / p['oc'] * 1.05, 'lf', 'cladding support through the foam: one line per {oc}" + 5%, where specified'),
    ], {'oc': oc(16, 'Cladding support spacing')}),

    R('siding', 'Siding: {siding}', 'siding', 'area', r'siding|fiber cement|lap', [
        ('siding', ['lap siding', 'fiber cement siding', 'fiber cement lap', 'cement board siding', 'siding'], None, 'sf', 'wall area + 12% for cuts, laps and openings; planks by exposure',
         C(first(need(1.12, 'sf'), plank(lambda p: p['expo'] / 12.0, 1.12)), avoid=r'trim|corner|nail|screw|wrap|flashing|paint|caulk|starter|vinyl')),
        ('wrap', ['housewrap', 'house wrap', 'weather barrier'], 1.12, 'sf', 'wall area + 12% laps', {'avoid': r'tape|nail|cap|staple'}),
        ('tape', ['seam tape', 'flashing tape', 'housewrap tape'], 0.1, 'lf', 'seams and openings'),
        ('nail', ['siding nail', 'siding screw', 'ring shank siding nail', 'nail'], None, 'ea', 'one nail per stud per course: 12 / exposure courses per ft x 12 / stud spacing x 1.1',
         C(fast(lambda p: 12.0 / p['expo'] * 12.0 / p['oc'] * 1.1, 14.0), avoid=r'roofing|finish|framing')),
        ('start', ['starter strip', 'siding starter', 'starter'], 0.07, 'lf', 'starter at the base of each wall: 1 LF per 14 SF of 9 ft wall'),
        ('trim', ['corner trim', 'fiber cement trim', 'window trim', 'trim board', 'trim'], lambda p: p['trim_lf'], 'lf', 'corners, windows, doors and bands: {trim_lf} LF per SF', {'avoid': r'screw|nail|paint'}),
        ('flash', ['z flashing', 'drip flashing', 'window head flashing', 'flashing'], 0.03, 'lf', 'head flashing at openings and bands'),
        ('caulk', ['exterior caulk', 'paintable sealant', 'sealant', 'caulk'], 0.01, 'ea', 'butt joints and trim: one tube per 100 SF', {'avoid': r'firestop|butyl'}),
        ('paint', ['exterior paint', 'acrylic paint', 'paint'], 2.0 / 350.0 * 1.1, 'gal', 'field coats on unfinished siding: two coats at 350 SF per gal'),
    ], {'expo': P(7, 'Siding exposure', 'in', (r'(\d(?:\.\d)?)\s*(?:"|in)\s*(?:exposure|reveal)',)), 'oc': oc(16, 'Stud spacing'), 'trim_lf': P(0.18, 'Trim per SF of wall', 'LF')}),

    R('rb_vinyl_siding', 'Vinyl siding: {siding}', 'siding', 'area', r'vinyl siding|\bd4\b|dutch lap|double 4|\bd5\b', [
        ('siding', ['vinyl siding', 'dutch lap siding', 'double 4 siding', 'siding'], 1.10, 'sf', 'wall area + 10% for cuts and gables; sold by the square or carton',
         {'avoid': r'trim|corner|channel|nail|starter|wrap|fiber|undersill|soffit|accessory'}),
        ('start', ['starter strip', 'vinyl starter', 'siding starter'], lambda p: p['start_lf'] * 1.05, 'lf', 'starter at the base: {start_lf} LF per SF + 5%'),
        ('jch', ['j channel', 'j-channel', 'vinyl j channel'], lambda p: p['jch_lf'] * 1.05, 'lf', 'windows, doors, gables and soffits: {jch_lf} LF per SF + 5%'),
        ('corner', ['outside corner post', 'vinyl corner post', 'inside corner post', 'corner post'], lambda p: p['corner_lf'] * 1.05, 'lf', 'corners: {corner_lf} LF per SF + 5%'),
        ('under', ['undersill trim', 'finish trim', 'utility trim'], lambda p: p['jch_lf'] * 0.25, 'lf', 'finish trim at the tops of walls and under windows'),
        ('wrap', ['housewrap', 'house wrap', 'foam underlayment', 'weather barrier'], 1.12, 'sf', 'wall area + 12% laps', {'avoid': r'tape|nail|cap'}),
        ('nail', ['siding nail', 'vinyl siding nail', 'roofing nail', 'nail'], None, 'ea', 'one nail every 16" per course: 12 / {expo}" courses x 0.75 + 10%',
         C(fast(lambda p: 12.0 / p['expo'] * 0.75 * 1.1, NAIL_ROOF), avoid=r'finish|framing')),
        ('flash', ['head flashing', 'z flashing', 'window flashing', 'flashing'], 0.03, 'lf', 'head flashing at openings'),
        ('caulk', ['exterior caulk', 'color matched caulk', 'sealant', 'caulk'], 0.01, 'ea', 'at trim and penetrations: one tube per 100 SF', {'avoid': r'firestop|butyl'}),
        ('block', ['mounting block', 'light block', 'vent block', 'siding block'], 0.002, 'ea', 'mounting blocks at lights, hose bibs and vents'),
    ], {'expo': P(4.5, 'Course exposure', 'in', (r'(\d(?:\.\d)?)\s*(?:"|in)\s*(?:exposure|reveal|course)',)), 'start_lf': P(0.07, 'Starter per SF', 'LF'),
        'jch_lf': P(0.18, 'J-channel per SF', 'LF'), 'corner_lf': P(0.05, 'Corner post per SF', 'LF')}),

    R('eifs', 'EIFS: {board}', 'siding', 'area', r'\beps\b|eifs|insulation board|exterior insulation finish', [
        ('board', ['eps insulation board', 'eps board', 'eifs insulation board', 'eps'], 1.05, 'sf', 'wall area + 5% cut waste', {'avoid': r'mesh|adhesive|base coat|finish|track|bead'}),
        ('adhesive', ['eifs adhesive', 'board adhesive', 'eifs adhesive mortar', 'adhesive'], None, 'lb', 'adhesive on the board: one 60 lb bag per {adh_sf} SF',
         C(pack(lambda p: p['adh_sf'], 60, 'lb'), avoid=r'flooring|tile|carpet|construction')),
        ('base', ['eifs base coat', 'base coat', 'reinforcing base coat'], None, 'lb', 'base coat in two passes: one 60 lb bag per {base_sf} SF', C(pack(lambda p: p['base_sf'], 60, 'lb'))),
        ('mesh', ['fiberglass mesh', 'eifs mesh', 'reinforcing mesh', 'mesh'], 1.10, 'sf', 'wall area + 10% laps, plus wrap at returns and corners', {'avoid': r'tape'}),
        ('finish', ['eifs finish', 'sand finish', 'finish coat', 'textured finish'], None, 'lb', 'finish coat: one 60 lb pail per {fin_sf} SF', C(pack(lambda p: p['fin_sf'], 60, 'lb'))),
        ('primer', ['eifs primer', 'finish primer', 'primer'], None, 'gal', 'primer under the finish: one gallon per 250 SF', C(pack(250, 1, 'gal'), avoid=r'pva|metal')),
        ('track', ['starter track', 'eifs track', 'base track', 'starter'], 0.05, 'lf', 'track at the base and terminations'),
        ('bead', ['corner bead', 'casing bead', 'eifs trim', 'drip bead'], 0.12, 'lf', 'corner and casing bead at openings: 0.12 LF per SF'),
        ('rod', ['backer rod'], 0.1, 'lf', 'joints at openings and control joints'),
        ('seal', ['eifs sealant', 'sealant', 'silicone sealant'], 0.1 / 25.0, 'ea', 'one tube per 250 SF of wall', {'avoid': r'firestop'}),
        ('fastener', ['eps fastener', 'insulation fastener', 'mechanical fastener'], None, 'ea', 'mechanical fasteners where the system is mechanically attached: 1 per 2 SF', C(fast(0.5))),
    ], {'adh_sf': P(100, 'Adhesive coverage', 'SF per 60 lb bag'), 'base_sf': P(90, 'Base coat coverage', 'SF per 60 lb bag'), 'fin_sf': P(80, 'Finish coverage', 'SF per 60 lb pail')}),

    R('rb_stucco', 'Three-coat stucco: {lath}', 'siding', 'area', r'stucco|metal lath|expanded lath|diamond mesh|weep screed|self[- ]furring', [
        ('lath', ['metal lath', 'expanded metal lath', 'self furring lath', 'diamond mesh lath', 'wire lath', 'lath'], 1.10, 'sf', 'wall area + 10% laps and cuts', {'avoid': r'screed|bead|nail|screw|staple'}),
        ('wrb', ['building paper', 'grade d paper', 'weather barrier', 'housewrap', 'asphalt felt'], lambda p: p['layers'] * 1.12, 'sf', '{layers} layers of paper behind the lath + 12% laps', {'avoid': r'tape|nail|cap'}),
        ('mix', ['stucco mix', 'scratch and brown coat', 'portland cement stucco', 'stucco base coat', 'plaster'], None, 'lb', 'scratch and brown coats, 7/8": one 80 lb bag per {bag_sf} SF',
         C(pack(lambda p: p['bag_sf'], 80, 'lb'), avoid=r'finish|color|acrylic')),
        ('finish', ['stucco finish', 'color coat', 'finish coat', 'acrylic finish'], None, 'lb', 'finish coat: one 80 lb bag per {fin_sf} SF', C(pack(lambda p: p['fin_sf'], 80, 'lb'))),
        ('screed', ['weep screed', 'foundation weep screed', 'casing bead', 'screed'], lambda p: 1.05 / p['wall_h'], 'lf', 'weep screed at the base: 1 / {wall_h} ft wall height + 5%'),
        ('bead', ['casing bead', 'corner bead', 'stucco trim', 'drip screed'], 0.08, 'lf', 'trim at openings, corners and tops: 0.08 LF per SF'),
        ('cj', ['control joint', 'expansion joint', 'zinc control joint'], 0.12 * 1.05, 'lf', 'a joint in every 144 SF panel: about 0.12 LF per SF + 5%'),
        ('fastener', ['lath nail', 'lath screw', 'furring nail', 'lath staple', 'roofing nail'], None, 'ea', 'one fastener per stud per 6" of height: 12 / 6 x 12 / 16 = 1.5 per SF + 5%', C(fast(1.5 * 1.05, NAIL_ROOF))),
        ('seal', ['stucco sealant', 'polyurethane sealant', 'sealant'], 0.1 / 25.0, 'ea', 'sealant at terminations and penetrations: one tube per 250 SF', {'avoid': r'firestop'}),
        ('flash', ['window head flashing', 'z flashing', 'flashing'], 0.03, 'lf', 'head flashing at openings'),
    ], {'layers': P(2, 'Layers of building paper', 'layers'), 'bag_sf': P(10, 'Scratch and brown coverage', 'SF per 80 lb bag'),
        'fin_sf': P(50, 'Finish coat coverage', 'SF per 80 lb bag'), 'wall_h': ht(10)}),

    R('rb_firestop_joint', 'Fire-rated joint system: {safing}', 'waterproofing', 'linear', r'safing|fire[- ]?rated joint|firestop|fire barrier|perimeter fire', [
        ('safing', ['mineral wool safing', 'safing insulation', 'mineral wool', 'safing'], lambda p: p['depth'] / 12.0 * 1.10, 'sf', 'packing {depth}" deep, compressed in the joint + 10%', {'avoid': r'sealant|clip|angle'}),
        ('seal', ['firestop sealant', 'fire barrier sealant', 'firestop spray', 'fire rated sealant'], None, 'gal', '{jw}" joint x 1/2" depth: {jw} x 6 / 231 gal per LF + 15%',
         C(first(need(lambda p: p['jw'] * 6.0 / 231.0 * 1.15, 'gal'), pack(lambda p: 20.0 / (p['jw'] * 6.0 / 1.8 * 1.15), 20, 'oz')))),
        ('clip', ['safing clip', 'impaling clip', 'z clip', 'mineral wool support'], 0.5, 'ea', 'a clip every 2 ft'),
        ('angle', ['support angle', 'safing angle', 'retaining angle'], 1.05, 'lf', 'continuous angle for curtain wall spandrel safing, + 5%'),
        ('tape', ['masking tape', 'painters tape'], 2.1, 'lf', 'tape both edges'),
        ('smoke', ['smoke seal', 'smoke sealant'], 1.0, 'lf', 'smoke seal where the joint is smoke-rated'),
    ], {'depth': P(4, 'Safing depth', 'in'), 'jw': P(2, 'Joint width', 'in', (r'(\d(?:\.\d)?)\s*(?:"|in)\s*(?:joint|gap|wide)',))}),


    # ══ 08 openings ════════════════════════════════════════════════════════════════════════════════════════════════════
    R('door', 'Door opening: {door}, {frame}', 'doors', 'count', r'door|frame|hinge|lockset', [
        ('door', ['hollow metal door', 'wood door', 'solid core wood door', 'scwd', 'hm door', 'door'], 1, 'ea', '1 per opening',
         {'avoid': r'^(?!.*\b(?:door|dr)\b).*\bframe|closer|stop\b|hardware|paint|seal|sweep|set\b|hinge|lock|kick|threshold|silencer|astragal|gasket|'
                    r'hoistway|elevator|dumbwaiter|lift gate|partition|stall|toilet compartment|cabinet|access door|access panel|'
                    r'cold storage|freezer|cooler|oven|dishwasher|refrigerator|overhead|coiling|garage|sectional|dock|pass door'}),
        ('frame', ['hollow metal frame', 'hm frame', 'steel frame', 'door frame', 'frame'], 1, 'ea', '1 per opening', {'avoid': r'\bpair\b|\b(?:60|68|72)[67]0\b|anchor|silencer|glazing'}),
        ('hinge', ['butt hinge', 'hinge', 'ball bearing hinge', 'full mortise hinge'], None, 'ea', '{hinges} pair per opening (3 hinges, 4 on doors over 7 ft)', C(hinge(lambda p: p['hinges']), avoid=r'continuous|piano|pivot')),
        ('lock', ['lockset', 'lever lockset', 'passage set', 'entry lockset', 'storeroom lock', 'exit device', 'panic device', 'rim panic'], 1, 'ea', '1 per opening', {'avoid': r'strike|cylinder|core'}),
        ('closer', ['door closer', 'closer', 'surface closer'], 1, 'ea', '1 per opening', {'avoid': r'bracket|plate|arm only'}),
        ('stop', ['wall stop', 'door stop', 'floor stop', 'overhead stop'], 1, 'ea', '1 per opening'),
        ('silencer', ['door silencer', 'rubber silencer', 'silencers'], None, 'ea', 'three silencers on the strike jamb', C(fast(3.0))),
        ('kick', ['kick plate', 'armor plate', 'mop plate'], 1, 'ea', 'one kick plate on the push side, where specified'),
        ('seal', ['door gasketing', 'smoke seal', 'perimeter seal', 'weatherstrip', 'gasketing'], lambda p: 2 * 7.0 + p['wid'], 'lf', 'head and two jambs: 2 x 7 ft + {wid} ft', {'avoid': r'sweep|threshold'}),
        ('sweep', ['door sweep', 'door bottom', 'automatic door bottom'], lambda p: p['wid'], 'lf', 'one sweep the width of the door'),
        ('thresh', ['threshold', 'door threshold', 'saddle'], lambda p: p['wid'], 'lf', 'one threshold the width of the opening'),
    ], {'hinges': P(1.5, 'Hinges', 'pairs per leaf (3 hinges)'), 'wid': P(3, 'Door width', 'ft', (r"(\d)\s*(?:'|ft)\s*(?:wide|door|x)",))}),

    R('door_pair', 'Pair of doors: {door}, {frame}', 'doors', 'count', r'\bpair\b|\b(?:60|68|72)[67]0\b|double door', [
        ('frame', ['hollow metal frame pair', 'frame pair', 'double door frame', 'frame'], 1, 'ea', '1 per opening', {'prefer': r'pair|\b(?:60|68|72)[67]0\b', 'avoid': r'anchor|silencer|mullion'}),
        ('door', ['hollow metal door', 'wood door', 'solid core wood door', 'hm door', 'door'], None, 'ea', '{leaves} leaves per opening',
         C(lambda p, u, n: 1.0 / p['leaves'] if _u(u) in ('ea', '') else None, avoid=r'frame|closer|stop|hardware|paint|seal|sweep|set\b|hinge|lock|astragal|bolt|kick', like_primary=True)),
        ('hinge', ['butt hinge', 'hinge', 'ball bearing hinge'], None, 'ea', '{hinges} pair per leaf', C(hinge(lambda p: p['hinges'] * p['leaves']), avoid=r'continuous|piano|pivot')),
        ('panic', ['rim panic device', 'panic device', 'exit device', 'vertical rod exit device'], None, 'ea', 'one exit device per leaf', C(each(lambda p: p['leaves']))),
        ('closer', ['door closer', 'closer', 'surface closer'], None, 'ea', 'one closer per leaf', C(each(lambda p: p['leaves'])), ),
        ('bolt', ['flush bolt', 'surface bolt', 'flush bolt set'], 2, 'ea', 'two flush bolts on the inactive leaf'),
        ('astragal', ['astragal', 'overlapping astragal', 'meeting stile seal'], 7.0, 'lf', 'one astragal the height of the doors'),
        ('coord', ['door coordinator', 'coordinator'], 1, 'ea', 'one coordinator where both leaves have closers'),
        ('stop', ['overhead stop', 'wall stop', 'floor stop', 'door stop'], None, 'ea', 'one stop per leaf', C(each(lambda p: p['leaves']))),
        ('seal', ['door gasketing', 'smoke seal', 'perimeter seal', 'weatherstrip', 'gasketing'], lambda p: 2 * 7.0 + 3.0 * p['leaves'], 'lf', 'head and two jambs: 2 x 7 ft + 3 ft per leaf'),
        ('sweep', ['door sweep', 'door bottom', 'automatic door bottom'], lambda p: 3.0 * p['leaves'], 'lf', 'a sweep on each leaf'),
        ('thresh', ['threshold', 'door threshold', 'saddle'], lambda p: 3.0 * p['leaves'], 'lf', 'one threshold across the pair'),
    ], {'leaves': P(2, 'Door leaves', 'leaves'), 'hinges': P(1.5, 'Hinges', 'pairs per leaf (3 hinges)')}),

    R('rb_prehung_door', 'Prehung interior door: {unit}', 'doors', 'count', r'prehung|pre-hung|interior door unit|door unit', [
        ('unit', ['prehung interior door', 'prehung door', 'pre-hung door', 'door unit', 'interior door unit'], 1, 'ea', 'one prehung unit with jamb and hinges', {'avoid': r'casing|lock|stop|exterior|steel'}),
        ('casing', ['door casing', 'casing', 'colonial casing'], lambda p: p['sides'] * (2 * 7.0 + 3.0) * 1.10, 'lf', '{sides} sides x (2 x 7 ft + 3 ft) + 10% for miters', {'avoid': r'nail|caulk|paint'}),
        ('lock', ['passage set', 'privacy set', 'lever set', 'interior lockset', 'lockset'], 1, 'ea', 'one latch or lockset', {'avoid': r'exit|deadbolt|storeroom|strike'}),
        ('stop', ['door stop', 'wall stop', 'baseboard stop', 'floor stop'], 1, 'ea', 'one stop per door'),
        ('shim', ['wood shim', 'shim', 'cedar shim'], None, 'ea', 'eight shims at hinges and strike', C(fast(8.0))),
        ('nail', ['finish nail', 'brad nail', 'trim nail'], None, 'ea', 'eight nails at the jamb plus two per foot of casing', C(fast(lambda p: 8.0 + 2.0 * p['sides'] * 17.0, NAIL_FIN))),
        ('caulk', ['paintable caulk', 'acrylic caulk', 'caulk'], lambda p: p['sides'] * 17.0 / 40.0, 'ea', 'one tube per 40 LF of casing', {'avoid': r'firestop|butyl|silicone'}),
        ('putty', ['wood filler', 'wood putty', 'spackle'], 0.05, 'ea', 'one tub per 20 doors'),
        ('primer', ['primer'], 0.12, 'gal', 'prime both faces and edges of the door: about 0.12 gal', {'avoid': r'pva|masonry|metal'}),
        ('paint', ['semi gloss', 'enamel', 'trim paint', 'door paint'], 0.2, 'gal', 'two coats on door, jamb and casing: about 0.2 gal'),
    ], {'sides': P(2, 'Sides cased', 'sides', ((r'\bone side|1 side|single side', 1),))}),

    R('rb_hm_frame', 'Hollow metal frame installed: {frame}', 'doors', 'count', r'hollow metal frame|\bhm frame\b|steel door frame|knock[- ]?down frame|welded frame', [
        ('frame', ['hollow metal frame', 'hm frame', 'steel door frame', 'knock down frame', 'welded frame', 'frame'], 1, 'ea', 'one frame', {'avoid': r'anchor|silencer|glazing|stop|spreader'}),
        ('anchor', ['wall anchor', 'masonry anchor', 'stud anchor', 'floor anchor', 'jamb anchor'], None, 'ea', 'three wall anchors per jamb + two floor anchors', C(fast(8.0))),
        ('spread', ['frame spreader', 'temporary spreader'], 1, 'ea', 'one spreader for shipping and setting, where not included'),
        ('silencer', ['door silencer', 'rubber silencer', 'silencers'], None, 'ea', 'three on the strike jamb', C(fast(3.0))),
        ('grout', ['grout', 'masonry grout', 'frame grout', 'mortar'], None, 'lb', 'grout in the jambs of a masonry wall: about 2 bags of 50 lb per frame', C(pack(lambda p: p['bags'] / 2.0, 50, 'lb'), avoid=r'tile|epoxy')),
        ('seal', ['smoke seal', 'door gasketing', 'gasketing', 'weatherstrip'], 17.0, 'lf', 'head and jambs: 17 ft'),
        ('caulk', ['silicone sealant', 'acoustical sealant', 'sealant', 'caulk'], 0.25, 'ea', 'perimeter bead at the wall, 4 frames per tube', {'avoid': r'firestop|butyl'}),
        ('wool', ['mineral wool', 'frame insulation', 'fire rated insulation'], 0.3, 'sf', 'fill behind rated frames in drywall: 0.3 SF'),
        ('prime', ['touch up primer', 'metal primer', 'primer'], 0.01, 'gal', 'touch up primer at welds and scratches', {'avoid': r'pva|masonry'}),
    ], {'bags': P(1, 'Bags of 50 lb grout per frame pair of jambs', 'bags')}),

    R('rb_hw_classroom', 'Hardware set, classroom function: {lock}', 'doors', 'count', r'classroom|storeroom lock|lever lockset|mortise lock|office lock|entry lock|lockset', [
        ('lock', ['classroom lockset', 'classroom lock', 'storeroom lockset', 'mortise lockset', 'lever lockset', 'lockset'], 1, 'ea', 'one lockset', {'avoid': r'strike|cylinder|core|exit|privacy|passage'}),
        ('hinge', ['butt hinge', 'hinge', 'ball bearing hinge', 'full mortise hinge'], None, 'ea', '{hinges} pair per leaf', C(hinge(lambda p: p['hinges']), avoid=r'continuous|piano|pivot')),
        ('closer', ['door closer', 'closer', 'surface closer'], 1, 'ea', 'one closer', {'avoid': r'bracket|plate'}),
        ('stop', ['wall stop', 'door stop', 'floor stop', 'overhead stop'], 1, 'ea', 'one stop'),
        ('core', ['interchangeable core', 'lock core', 'cylinder core', 'construction core'], 1, 'ea', 'one core'),
        ('silencer', ['door silencer', 'rubber silencer', 'silencers'], None, 'ea', 'three on the strike jamb', C(fast(3.0))),
        ('seal', ['door gasketing', 'smoke seal', 'perimeter seal', 'gasketing'], lambda p: 2 * 7.0 + p['wid'], 'lf', 'head and two jambs'),
        ('sweep', ['door sweep', 'door bottom'], lambda p: p['wid'], 'lf', 'one sweep'),
        ('thresh', ['threshold', 'door threshold', 'saddle'], lambda p: p['wid'], 'lf', 'one threshold'),
        ('kick', ['kick plate', 'armor plate'], 1, 'ea', 'one kick plate'),
        ('push', ['push plate', 'pull plate', 'door pull'], 1, 'ea', 'where a pull or push plate is scheduled'),
    ], {'hinges': P(1.5, 'Hinges', 'pairs per leaf (3 hinges)'), 'wid': P(3, 'Door width', 'ft')}),

    R('rb_hw_exit', 'Hardware set, exit door: {exit}', 'doors', 'count', r'exit device|panic device|rim panic|vertical rod|crash bar', [
        ('exit', ['exit device', 'panic device', 'rim exit device', 'rim panic', 'push bar exit device', 'crash bar'], 1, 'ea', 'one exit device', {'avoid': r'trim|strike|cylinder|mullion'}),
        ('trim', ['exit device trim', 'outside trim', 'lever trim', 'exit trim'], 1, 'ea', 'one outside trim'),
        ('hinge', ['butt hinge', 'hinge', 'ball bearing hinge', 'full mortise hinge'], None, 'ea', '{hinges} pair per leaf (heavy weight)', C(hinge(lambda p: p['hinges']), avoid=r'continuous|piano|pivot')),
        ('closer', ['door closer', 'closer', 'surface closer'], 1, 'ea', 'one closer', {'avoid': r'bracket|plate'}),
        ('stop', ['wall stop', 'door stop', 'floor stop', 'overhead stop'], 1, 'ea', 'one stop'),
        ('seal', ['door gasketing', 'smoke seal', 'perimeter seal', 'weatherstrip', 'gasketing'], lambda p: 2 * 7.0 + p['wid'], 'lf', 'head and two jambs'),
        ('sweep', ['door sweep', 'door bottom', 'automatic door bottom'], lambda p: p['wid'], 'lf', 'one sweep'),
        ('thresh', ['threshold', 'door threshold', 'saddle'], lambda p: p['wid'], 'lf', 'one threshold'),
        ('drip', ['drip cap', 'door drip', 'head drip'], lambda p: p['wid'] + 0.5, 'lf', 'drip cap over exterior doors'),
        ('silencer', ['door silencer', 'rubber silencer', 'silencers'], None, 'ea', 'three on the strike jamb', C(fast(3.0))),
        ('alarm', ['door alarm', 'exit alarm', 'door position switch'], 1, 'ea', 'where an alarmed exit is scheduled'),
    ], {'hinges': P(1.5, 'Hinges', 'pairs per leaf (3 hinges)'), 'wid': P(3, 'Door width', 'ft')}),

    R('rb_hw_toilet', 'Hardware set, toilet room door: {lock}', 'doors', 'count', r'privacy|toilet room|restroom|bathroom lock|occupancy', [
        ('lock', ['privacy lockset', 'privacy lock', 'bathroom lockset', 'occupancy indicator lock', 'toilet room latch', 'lockset'], 1, 'ea', 'one privacy lockset', {'avoid': r'strike|cylinder|core|exit|classroom|storeroom'}),
        ('hinge', ['butt hinge', 'hinge', 'ball bearing hinge'], None, 'ea', '{hinges} pair per leaf', C(hinge(lambda p: p['hinges']), avoid=r'continuous|piano|pivot')),
        ('closer', ['door closer', 'closer', 'surface closer'], 1, 'ea', 'one closer for accessible doors', {'avoid': r'bracket|plate'}),
        ('stop', ['wall stop', 'door stop', 'floor stop'], 1, 'ea', 'one stop'),
        ('hook', ['coat hook', 'robe hook', 'door hook'], 1, 'ea', 'one hook'),
        ('push', ['push plate', 'pull plate', 'door pull', 'pull handle'], 1, 'ea', 'pull on the push side where there is no lever'),
        ('kick', ['kick plate', 'armor plate'], 1, 'ea', 'one kick plate'),
        ('silencer', ['door silencer', 'rubber silencer', 'silencers'], None, 'ea', 'three on the strike jamb', C(fast(3.0))),
        ('seal', ['door gasketing', 'smoke seal', 'gasketing'], lambda p: 2 * 7.0 + p['wid'], 'lf', 'where rated or acoustic, head and two jambs'),
    ], {'hinges': P(1.5, 'Hinges', 'pairs per leaf (3 hinges)'), 'wid': P(3, 'Door width', 'ft')}),

    R('coil_door', 'Overhead coil door: {door}', 'doors', 'count', r'coil door|rolling door|overhead door|rolling steel|roll[- ]up door|counter shutter', [
        ('door', ['overhead coil door', 'coiling door', 'rolling door', 'rolling steel door', 'roll up door'], 1, 'ea', 'one door with curtain, guides and hood', {'avoid': r'motor|operator|photo|button|eye|seal|lock'}),
        ('motor', ['motor operator', 'door operator', 'operator', 'electric operator'], 1, 'ea', 'one operator'),
        ('eye', ['photo eye', 'safety kit', 'safety edge', 'bottom bar sensing edge'], 1, 'ea', 'one safety kit'),
        ('button', ['push button station', 'push button', 'control station', 'key switch'], 1, 'ea', 'one station'),
        ('hood', ['door hood', 'hood baffle', 'fascia hood', 'hood'], 1, 'ea', 'where the hood is not part of the door'),
        ('seal', ['jamb seal', 'head seal', 'weather seal', 'perimeter seal', 'door seal'], lambda p: 2.0 * p['hgt'] + p['wid'], 'lf', 'two jambs and head: 2 x {hgt} + {wid} ft'),
        ('lock', ['slide bolt', 'cylinder lock', 'door lock', 'lock'], 1, 'ea', 'one lock or slide bolt'),
        ('bracket', ['mounting bracket', 'wall angle', 'guide angle'], 2, 'ea', 'two bracket sets, where not part of the door'),
        ('power', ['disconnect', 'power connection', 'conduit and wire'], 1, 'ea', 'one power connection to the operator'),
    ], {'wid': P(10, 'Door width', 'ft', (r"(\d{1,2})\s*(?:'|ft)?\s*(?:wide\s*)?x\s*\d{1,2}\s*(?:'|ft)",)), 'hgt': P(10, 'Door height', 'ft', (r"\d{1,2}\s*(?:'|ft)?\s*x\s*(\d{1,2})\s*(?:'|ft)",))}),

    R('rb_sectional_door', 'Sectional overhead door: {door}', 'doors', 'count', r'sectional|overhead garage|garage door|dock door|\bohd\b', [
        ('door', ['sectional overhead door', 'sectional door', 'garage door', 'insulated sectional door', 'overhead door'], 1, 'ea', 'one door with track and springs', {'avoid': r'operator|opener|eye|button|seal|motor|weatherstrip'}),
        ('operator', ['door opener', 'door operator', 'garage door opener', 'operator'], 1, 'ea', 'one operator'),
        ('eye', ['photo eye', 'safety sensor', 'safety kit'], 1, 'ea', 'one safety sensor kit'),
        ('button', ['push button station', 'wall button', 'control station', 'push button'], 1, 'ea', 'one wall control'),
        ('seal', ['perimeter seal', 'jamb seal', 'weatherstripping', 'weather seal', 'door seal'], lambda p: 2.0 * p['hgt'] + p['wid'], 'lf', 'jambs and head: 2 x {hgt} + {wid} ft'),
        ('bottom', ['bottom seal', 'bottom astragal', 'bottom rubber'], lambda p: p['wid'], 'lf', 'bottom seal across the door'),
        ('jamb', ['wood jamb', 'jamb material', 'door jamb'], lambda p: 2.0 * p['hgt'] + p['wid'], 'lf', 'treated jamb where not steel framed'),
        ('lock', ['slide lock', 'door lock', 'lock'], 1, 'ea', 'one lock'),
        ('seal2', ['sealant', 'caulk'], 0.2, 'ea', 'perimeter sealant, one tube per 5 doors', {'avoid': r'firestop|butyl'}),
    ], {'wid': P(9, 'Door width', 'ft', (r"(\d{1,2})\s*(?:'|ft)?\s*(?:wide\s*)?x\s*\d{1,2}\s*(?:'|ft)",)), 'hgt': P(8, 'Door height', 'ft', (r"\d{1,2}\s*(?:'|ft)?\s*x\s*(\d{1,2})\s*(?:'|ft)",))}),

    R('rb_storefront_framing', 'Storefront framing and glass: {frame}', 'glazing', 'area', r'storefront|framing system|aluminum frame|mullion', [
        ('frame', ['storefront framing', 'storefront frame', 'aluminum storefront', 'storefront', 'mullion'], None, 'lf',
         'verticals every {bay_w} ft and {horiz} horizontals per {bay_h} ft bay, + 8%; priced by the LF, the SF or the bay',
         C(first(need(lambda p: (1.0 / p['bay_w'] + p['horiz'] / p['bay_h']) * 1.08, 'lf'), need(1.0, 'sf')), avoid=r'glass|glazing|gasket|sealant|anchor|block|door|flash')),
        ('glass', ['insulated glass', 'tempered glass', 'low-e glass', 'glass', 'igu'], 1.04, 'sf', 'opening area + 4% for cutting', {'avoid': r'door|gasket|sealant|frame|tape|block'}),
        ('gasket', ['glazing gasket', 'glazing vinyl', 'glazing tape', 'gasket'], lambda p: (2.0 / p['bay_w'] + 2.0 / p['bay_h']) * 1.05, 'lf', 'perimeter of every lite: 2/{bay_w} + 2/{bay_h} LF per SF + 5%'),
        ('block', ['setting block', 'glazing block', 'glazing setting block'], lambda p: 2.0 / (p['bay_w'] * p['bay_h']), 'ea', 'two setting blocks per lite'),
        ('anchor', ['frame anchor', 'wall anchor', 'perimeter anchor', 'clip'], None, 'ea', 'one anchor per 2 ft of perimeter', C(fast(lambda p: (1.0 / p['bay_w'] + 1.0 / p['bay_h']) * 1.0))),
        ('seal', ['structural silicone', 'silicone sealant', 'perimeter sealant', 'sealant'], lambda p: (2.0 / p['bay_w'] + 2.0 / p['bay_h']) / 25.0, 'ea', 'interior and exterior perimeter bead: one tube per 25 LF', {'avoid': r'firestop|butyl'}),
        ('rod', ['backer rod'], lambda p: (1.0 / p['bay_w'] + 1.0 / p['bay_h']) * 2.0, 'lf', 'perimeter backer rod at both faces'),
        ('flash', ['sill flashing', 'sill pan', 'flashing membrane', 'flashing'], lambda p: 1.1 / p['bay_h'], 'lf', 'sill flashing one line per bay height + 10%'),
        ('shim', ['shim', 'setting shim', 'plastic shim'], None, 'ea', 'shims at anchors', C(fast(lambda p: (1.0 / p['bay_w'] + 1.0 / p['bay_h'])))),
        ('screw', ['frame screw', 'self drilling screw', 'stainless screw'], None, 'ea', 'three screws per joint at 6 ft grid', C(fast(lambda p: 3.0 / (p['bay_w'] * p['bay_h']) * 4.0, 8.0))),
    ], {'bay_w': P(5, 'Bay width', 'ft', (r"(\d(?:\.\d)?)\s*(?:'|ft)\s*(?:bay|wide)",)), 'bay_h': P(8, 'Bay height', 'ft', (r"(\d{1,2})\s*(?:'|ft)\s*(?:high|tall)",)),
        'horiz': P(2, 'Horizontals per bay', 'ea')}),

    R('rb_curtainwall', 'Curtain wall: {mullion}', 'glazing', 'area', r'curtain ?wall|unitized|stick[- ]built|spandrel', [
        ('mullion', ['curtain wall framing', 'curtain wall mullion', 'curtain wall', 'stick curtain wall', 'unitized curtain wall', 'mullion'], None, 'lf',
         'verticals every {mod_w} ft and {horiz} horizontals per {mod_h} ft floor, + 8%; or by the SF',
         C(first(need(lambda p: (1.0 / p['mod_w'] + p['horiz'] / p['mod_h']) * 1.08, 'lf'), need(1.0, 'sf')), avoid=r'glass|glazing|gasket|sealant|anchor|block|spandrel|safing')),
        ('vision', ['vision glass', 'insulated glass', 'low-e glass', 'glass', 'igu'], lambda p: (1.0 - p['span']) * 1.04, 'sf', 'vision area (1 - {span} spandrel) + 4%', {'avoid': r'spandrel|opaque|gasket|sealant|frame|tape|block'}),
        ('span', ['spandrel glass', 'spandrel panel', 'insulated spandrel', 'shadow box'], lambda p: p['span'] * 1.04, 'sf', 'spandrel area {span} of the wall + 4%'),
        ('back', ['spandrel backup insulation', 'mineral wool insulation', 'backpan', 'insulation'], lambda p: p['span'] * 1.05, 'sf', 'insulation behind spandrel', {'avoid': r'batt|safing'}),
        ('gasket', ['glazing gasket', 'glazing vinyl', 'glazing tape', 'gasket'], lambda p: (2.0 / p['mod_w'] + 2.0 / p['mod_h']) * 1.05, 'lf', 'perimeter of every lite + 5%'),
        ('anchor', ['curtain wall anchor', 'slab anchor', 'embed anchor', 'anchor'], lambda p: 2.0 / (p['mod_w'] * p['mod_h']), 'ea', 'two anchors per mullion per floor'),
        ('block', ['setting block', 'glazing block'], lambda p: 2.0 / (p['mod_w'] * p['mod_h']), 'ea', 'two setting blocks per lite'),
        ('seal', ['structural silicone', 'silicone sealant', 'perimeter sealant', 'sealant'], lambda p: (2.0 / p['mod_w'] + 2.0 / p['mod_h']) / 25.0, 'ea', 'one tube per 25 LF of joint', {'avoid': r'firestop|butyl'}),
        ('safing', ['mineral wool safing', 'safing', 'perimeter fire barrier'], lambda p: 1.0 / p['mod_h'] * 0.33 * 1.1, 'sf', 'safing at each slab edge: 1 / floor height x 4" + 10%'),
        ('fire', ['firestop sealant', 'fire barrier sealant', 'firestop'], lambda p: 1.0 / p['mod_h'] / 25.0, 'ea', 'sealant on the safing: one tube per 25 LF'),
        ('flash', ['sill flashing', 'head flashing', 'flashing'], lambda p: 1.0 / p['mod_h'], 'lf', 'flashing at the sill and head of each floor'),
    ], {'mod_w': P(5, 'Module width', 'ft'), 'mod_h': P(13, 'Floor height', 'ft'), 'horiz': P(1.5, 'Horizontals per floor', 'ea'),
        'span': P(0.3, 'Spandrel share of the wall', 'ratio')}),

    R('rb_window_unit', 'Window with flashing and trim: {window}', 'windows', 'count', r'window|casement|double hung|slider|awning|fixed lite', [
        ('window', ['vinyl window', 'aluminum window', 'wood window', 'clad window', 'double hung window', 'casement window', 'window'], 1, 'ea', 'one window unit', {'avoid': r'screen|flashing|trim|sealant|sill|casing|film|blind|shade'}),
        ('tape', ['window flashing tape', 'flashing tape', 'self adhered flashing', 'peel and stick flashing'], lambda p: (2 * p['hgt'] + 2 * p['wid'] + p['wid']) * 1.10, 'lf', 'sill, jambs and head + sill return, + 10%'),
        ('head', ['head flashing', 'z flashing', 'drip cap', 'window flashing'], lambda p: (p['wid'] + 0.5) * 1.10, 'lf', 'metal head flashing + 10%'),
        ('pan', ['sill pan', 'sill flashing', 'pan flashing'], 1, 'ea', 'one sill pan per window'),
        ('seal', ['polyurethane sealant', 'silicone sealant', 'sealant', 'caulk'], lambda p: 2 * (2 * p['hgt'] + 2 * p['wid']) / 25.0, 'ea', 'interior and exterior perimeter bead, one tube per 25 LF', {'avoid': r'firestop|butyl'}),
        ('rod', ['backer rod'], lambda p: 2 * p['hgt'] + 2 * p['wid'], 'lf', 'perimeter backer rod'),
        ('foam', ['low expansion foam', 'window insulation foam', 'foam sealant', 'foam'], 0.3, 'ea', 'perimeter gap foam, one can per 3 windows'),
        ('shim', ['shim', 'wood shim', 'plastic shim'], None, 'ea', 'eight shims per window', C(fast(8.0))),
        ('screw', ['window screw', 'exterior screw', 'nail fin screw', 'roofing nail'], None, 'ea', 'fasteners at 12" around the nail fin or jamb', C(fast(lambda p: 2 * p['hgt'] + 2 * p['wid'], 6.0))),
        ('casing', ['window casing', 'casing', 'interior trim', 'trim'], lambda p: (2 * p['hgt'] + 2 * p['wid'] + 1.0) * 1.10, 'lf', 'four sides of interior casing + sill apron + 10%', {'avoid': r'nail|caulk|paint'}),
        ('stool', ['window stool', 'sill stool', 'window sill', 'stool'], lambda p: (p['wid'] + 0.5) * 1.05, 'lf', 'interior stool + 5%'),
        ('stop', ['window stop', 'stop molding', 'blind stop'], lambda p: (2 * p['hgt'] + p['wid']) * 1.05, 'lf', 'blind stop on three sides where site-built'),
    ], {'wid': P(3, 'Window width', 'ft', (r"(\d(?:\.\d)?)\s*(?:'|ft)\s*[x-]", r'\b([2-9])0[2-9]0\b')), 'hgt': P(4, 'Window height', 'ft', (r"[x-]\s*(\d(?:\.\d)?)\s*(?:'|ft)", r'\b[2-9]0([2-9])0\b'))}),

    # ══ 09 finishes ════════════════════════════════════════════════════════════════════════════════════════════════════
    R('partition', 'Partition: {stud} @ {spacing}" o.c., {board} {sides_word}', 'drywall', 'linear', r'partition|wall type|stud|framing', [
        ('stud', ['metal stud', 'steel stud', 'stud', 'drywall stud'], None, 'ea',
         'one stud per {spacing}" + 5% waste, + 0.15 per LF for ends, corners and doubled jambs; or by the foot x {height} ft',
         C(studs(lambda p: 12.0 / p['spacing'] * 1.05 + 0.15, lambda p: p['height']), avoid=r'track|runner|wood|\bpt\b|\bspf\b|\b2x\d|lumber|\bsyp\b|\bdf\b')),
        ('track', ['steel track', 'metal track', 'track', 'runner', 'floor and ceiling track'], 2.1, 'lf', 'top and bottom track: 2 LF per LF of wall + 5%', {'match_size': 'stud'}),
        ('board', ['gypsum board', 'type x', 'drywall', 'gwb', 'gyp board'], lambda p: p['sides'] * p['layers'] * p['height'] * 1.08, 'sf',
         'wall height x {sides} sides x {layers} layer(s) + 8% for cuts', {'prefer': r'5/8.*type\s*x|type\s*x.*5/8|type\s*x', 'avoid': r'screw|tape|compound|mud|bead|stud|track|channel|sealant|insul|ceiling'}),
        ('screw', ['drywall screw', 'screw type s', 'gypsum board screw', 'type s screw'], None, 'ea', 'about 1.2 screws per SF of board (12" field, 8" edges)',
         C(fast(lambda p: 1.2 * p['sides'] * p['layers'] * p['height'], SCREW_DW))),
        ('tape', ['paper tape', 'joint tape', 'mesh tape', 'drywall tape'], lambda p: 0.37 * p['sides'] * p['height'] * 1.05, 'lf', 'about 0.37 LF of tape per SF of finished face + 5%'),
        ('mud', ['joint compound', 'all purpose compound', 'mud', 'drywall mud'], None, 'ea', 'one pail per {mud_sf} SF of finished board',
         C(lambda p, u, n: p['mud_sf'] / (p['sides'] * p['height']) if _u(u) in ('pail', 'box', 'ea', 'bag', 'carton') else None)),
        ('bead', ['corner bead', 'paper faced bead', 'metal corner bead', 'j bead', 'l bead'], lambda p: p['corner'] * p['height'] * 1.05, 'lf', 'outside corners: {corner} per LF of wall x height + 5%'),
        ('insul', ['sound attenuation', 'sound attenuation batt', 'batt', 'insulation', 'mineral wool'], lambda p: p['height'] * 1.04, 'sf', 'cavity insulation, wall area + 4%', {'avoid': r'rigid|roof|spray|polyiso'}),
        ('caulk', ['acoustical sealant', 'acoustic sealant', 'sealant'], None, 'oz', 'acoustical bead at top and bottom track on each side, 25 LF per 10 oz tube',
         C(pack(lambda p: 25.0 / (2.0 * p['sides'] / 2.0), 10.1, 'oz'))),
        ('finish', ['tape and finish', 'level 4', 'level 5', 'finish'], lambda p: p['sides'] * p['height'], 'sf', 'finished face area: wall height x {sides} sides', {'avoid': r'screw|compound|mud'}),
    ], {'spacing': oc(), 'sides': P(2, 'Board sides', 'sides', ((r'\bboth sides|\be\.?s\.?\b|x\s*2\b|2\s*sides|each side', 2), (r'\bone side|1\s*side|single side|x\s*1\b', 1))),
        'layers': P(1, 'Board layers', 'layers', ((r'\b2\s*layers?|double layer|two layers', 2), (r'\b3\s*layers?', 3))), 'height': ht(10, 'Wall height'),
        'mud_sf': P(650, 'Joint compound', 'SF of board per pail'), 'corner': P(0.05, 'Outside corners', 'per LF of wall')}),

    R('rb_partition_rated', 'Rated partition: {stud}, {board}', 'drywall', 'linear', r'rated|hour|1 hr|2 hr|type x|fire[- ]?rated|ul\s?\w+', [
        ('stud', ['metal stud', 'steel stud', 'stud', '20 ga stud', '25 ga stud'], None, 'ea',
         'one stud per {spacing}" + 5% + 0.15 per LF for ends, corners and jambs; or by the foot',
         C(studs(lambda p: 12.0 / p['spacing'] * 1.05 + 0.15, lambda p: p['height']), avoid=r'track|runner|wood|\bpt\b|\bspf\b|\b2x\d|lumber|\bsyp\b|\bdf\b')),
        ('track', ['steel track', 'metal track', 'track', 'runner'], 1.05, 'lf', 'bottom track + 5%', {'match_size': 'stud'}),
        ('deflect', ['deflection track', 'slotted track', 'head of wall track', 'track'], 1.05, 'lf', 'slotted deflection track at the top + 5%', {'match_size': 'stud', 'prefer': r'deflection|slotted'}),
        ('board', ['type x gypsum board', 'type x', 'fire rated gypsum', 'gypsum board', 'drywall'], lambda p: p['sides'] * p['layers'] * p['height'] * 1.08, 'sf',
         'wall height x {sides} sides x {layers} layers of 5/8" Type X + 8%', {'prefer': r'type\s*x', 'avoid': r'screw|tape|compound|mud|bead|stud|track|channel|sealant|insul|ceiling'}),
        ('screw', ['drywall screw', 'type s screw', 'gypsum board screw'], None, 'ea', 'about 1.3 screws per SF of board over {layers} layers',
         C(fast(lambda p: 1.3 * p['sides'] * p['layers'] * p['height'], SCREW_DW))),
        ('tape', ['paper tape', 'joint tape', 'drywall tape'], lambda p: 0.37 * p['sides'] * p['layers'] * p['height'] * 1.05, 'lf', 'tape every layer of rated assemblies where the base layer is taped, + 5%'),
        ('mud', ['joint compound', 'all purpose compound', 'mud'], None, 'ea', 'one pail per {mud_sf} SF of board',
         C(lambda p, u, n: p['mud_sf'] / (p['sides'] * p['layers'] * p['height']) if _u(u) in ('pail', 'box', 'ea', 'bag', 'carton') else None)),
        ('insul', ['mineral wool', 'sound attenuation', 'safing', 'batt'], lambda p: p['height'] * 1.04, 'sf', 'cavity insulation where the listing requires it, + 4%', {'avoid': r'rigid|roof|spray'}),
        ('fire', ['firestop sealant', 'fire rated sealant', 'head of wall firestop', 'firestop'], None, 'oz', 'head-of-wall joint seal at the deflection track, 8 LF per 20 oz sausage',
         C(pack(lambda p: 8.0, 20, 'oz'), avoid=r'collar|wrap')),
        ('bead', ['corner bead', 'paper faced bead', 'metal corner bead'], lambda p: p['corner'] * p['height'] * 1.05, 'lf', 'outside corners'),
        ('caulk', ['acoustical sealant', 'acoustic sealant', 'sealant'], None, 'oz', 'bead under the bottom track, 25 LF per 10 oz tube', C(pack(25.0, 10.1, 'oz'))),
    ], {'spacing': oc(), 'sides': P(2, 'Board sides', 'sides', ((r'\bone side|1\s*side|single side', 1),)), 'layers': P(2, 'Board layers per side', 'layers', ((r'\b1\s*layers?|single layer', 1), (r'\b3\s*layers?', 3))),
        'height': ht(10, 'Wall height'), 'mud_sf': P(650, 'Joint compound', 'SF of board per pail'), 'corner': P(0.05, 'Outside corners', 'per LF of wall')}),

    R('rb_shaft_wall', 'Shaft wall: {liner}', 'drywall', 'linear', r'shaft ?wall|shaft ?liner|\bch stud|c-h stud|corridor', [
        ('liner', ['shaftliner', 'shaft liner', 'gypsum shaftliner', '1 inch liner panel', 'core board'], lambda p: p['height'] * 1.05, 'sf', 'wall height x 1 LF of 1" liner panel + 5%', {'avoid': r'screw|stud|track|tape'}),
        ('stud', ['c-h stud', 'ch stud', 'cem-stud', 'shaft wall stud', 'c h stud'], None, 'ea', 'CH studs at {oc}" + 5% + 0.1 per LF',
         C(studs(lambda p: 12.0 / p['oc'] * 1.05 + 0.1, lambda p: p['height']), avoid=r'track|runner|liner')),
        ('track', ['j runner', 'j-runner', 'shaft wall track', 'ch track', 'c-h track', 'track'], 2.1, 'lf', 'J-runner at floor and ceiling + 5%', {'prefer': r'j[- ]?runner|shaft'}),
        ('board', ['type x gypsum board', 'type x', 'gypsum board', 'drywall'], lambda p: p['layers'] * p['height'] * 1.08, 'sf', '{layers} layers of 5/8" Type X on the room side + 8%',
         {'prefer': r'type\s*x', 'avoid': r'screw|tape|compound|mud|bead|stud|track|channel|sealant|liner'}),
        ('screw', ['type s screw', 'drywall screw', 'type s-12 screw', 'screw'], None, 'ea', 'liner screws 12" o.c. at studs + 1.2 per SF of face board',
         C(fast(lambda p: 0.6 * p['height'] + 1.2 * p['layers'] * p['height'], SCREW_DW))),
        ('tape', ['paper tape', 'joint tape', 'drywall tape'], lambda p: 0.37 * p['height'] * 1.05, 'lf', 'tape on the room-side face + 5%'),
        ('mud', ['joint compound', 'all purpose compound', 'mud'], None, 'ea', 'one pail per {mud_sf} SF of finished face',
         C(lambda p, u, n: p['mud_sf'] / p['height'] if _u(u) in ('pail', 'box', 'ea', 'bag', 'carton') else None)),
        ('insul', ['mineral wool', 'sound attenuation', 'batt'], lambda p: p['height'] * 1.04, 'sf', 'cavity insulation where required, + 4%', {'avoid': r'rigid|roof|spray'}),
        ('fire', ['firestop sealant', 'fire rated sealant', 'firestop'], None, 'oz', 'head and base seal at the J-runner, 8 LF per 20 oz sausage', C(pack(4.0, 20, 'oz'))),
        ('bead', ['corner bead', 'paper faced bead', 'metal corner bead'], lambda p: 0.04 * p['height'], 'lf', 'outside corners at doors and returns'),
    ], {'oc': oc(24, 'CH stud spacing'), 'layers': P(2, 'Face layers', 'layers', ((r'\b1\s*layers?|single layer', 1),)), 'height': ht(12, 'Wall height'),
        'mud_sf': P(650, 'Joint compound', 'SF per pail')}),

    R('rb_gwb_furred', 'Furred gypsum wall: {board} on {furring}', 'drywall', 'area', r'furring|hat channel|z[- ]?furring|resilient channel|gwb over|furred', [
        ('board', ['gypsum board', 'type x', 'drywall', 'gwb'], lambda p: p['layers'] * 1.08, 'sf', '{layers} layer(s), wall area + 8%', {'avoid': r'screw|tape|compound|mud|bead|furring|channel|sealant|insul'}),
        ('furring', ['hat channel', 'z furring', 'furring channel', 'resilient channel', '7/8 furring'], lambda p: 12.0 / p['oc'] * 1.05, 'lf', 'one line per {oc}" + 5%'),
        ('anchor', ['concrete screw', 'masonry anchor', 'drive pin', 'powder pin', 'tapcon'], None, 'ea', 'one fastener every 24" along each furring line', C(fast(lambda p: 12.0 / p['oc'] * 0.5))),
        ('screw', ['drywall screw', 'type s screw', 'type s-12 screw'], None, 'ea', 'about 1.2 screws per SF of board', C(fast(lambda p: 1.2 * p['layers'], SCREW_DW))),
        ('insul', ['rigid insulation', 'batt insulation', 'mineral wool', 'insulation'], 1.05, 'sf', 'insulation in the furred space, + 5%'),
        ('tape', ['paper tape', 'joint tape', 'drywall tape'], 0.37 * 1.05, 'lf', '0.37 LF per SF of face + 5%'),
        ('mud', ['joint compound', 'all purpose compound', 'mud'], None, 'ea', 'one pail per {mud_sf} SF', C(lambda p, u, n: p['mud_sf'] if _u(u) in ('pail', 'box', 'ea', 'bag', 'carton') else None)),
        ('bead', ['corner bead', 'paper faced bead', 'j bead', 'l bead'], 0.04, 'lf', 'corners and returns: 0.04 LF per SF'),
        ('caulk', ['acoustical sealant', 'sealant'], None, 'oz', 'perimeter bead at floor and ceiling: 0.15 LF per SF, 25 LF per tube', C(pack(25.0 / 0.15, 10.1, 'oz'))),
    ], {'oc': oc(16, 'Furring spacing'), 'layers': P(1, 'Board layers', 'layers', ((r'\b2\s*layers?|double layer', 2),)), 'mud_sf': P(650, 'Joint compound', 'SF per pail')}),

    R('gyp_ceiling', 'Gypsum board ceiling: {board}', 'drywall', 'area', r'gyp|gypsum|drywall', [
        ('board', ['gypsum board', 'drywall', 'gyp board', 'ceiling board'], 1.06, 'sf', 'ceiling area + 6%', {'avoid': r'screw|tape|compound|mud|track|stud|channel|wire|bead|angle'}),
        ('furring', ['hat furring channel', 'furring channel', 'hat channel', '7/8 furring', 'resilient channel'], lambda p: 12.0 / p['oc'] * 1.05, 'lf', 'furring at {oc}" o.c. + 5%'),
        ('main', ['carrying channel', 'cold rolled channel', 'crc channel', '1-1/2 channel', 'main channel'], 0.25 * 1.05, 'lf', 'carrying channel at 4 ft o.c.: 0.25 LF per SF + 5%'),
        ('wire', ['hanger wire', '12 ga wire', 'tie wire', 'suspension wire'], lambda p: (p['drop'] + 1.0) / 16.0 * 1.05, 'lf', 'a hanger every 4 ft x 4 ft ({drop} ft drop + 1 ft wrap) + 5%'),
        ('anchor', ['ceiling anchor', 'screw eye', 'powder pin', 'drive pin', 'hanger anchor'], None, 'ea', 'one anchor per hanger: 1 per 16 SF + 5%', C(fast(1.05 / 16.0))),
        ('screw', ['drywall screw', 'screw type s', 'gypsum board screw'], None, 'ea', 'about 1.3 screws per SF (12" field, 7" edges)', C(fast(1.3, SCREW_DW))),
        ('tape', ['paper tape', 'joint tape', 'drywall tape'], 0.37 * 1.05, 'lf', '0.37 LF per SF + 5%'),
        ('mud', ['joint compound', 'all purpose compound', 'mud'], None, 'ea', 'one pail per {mud_sf} SF', C(lambda p, u, n: p['mud_sf'] if _u(u) in ('pail', 'box', 'ea', 'bag', 'carton') else None)),
        ('trim', ['l bead', 'l-bead', 'angle trim', 'ceiling angle', 'wall angle', 'casing bead'], lambda p: p['perim'] * 1.05, 'lf', 'perimeter trim: {perim} LF per SF + 5%'),
        ('cj', ['control joint', 'expansion joint', 'zinc control joint'], 0.02, 'lf', 'control joints every 30 ft each way: about 0.02 LF per SF'),
    ], {'oc': oc(16, 'Furring spacing'), 'drop': P(2, 'Hanger drop', 'ft'), 'perim': P(0.2, 'Perimeter per SF of ceiling', 'LF'), 'mud_sf': P(600, 'Joint compound', 'SF per pail')}),

    R('rb_gwb_soffit', 'Gypsum soffit: {board}', 'drywall', 'linear', r'soffit|bulkhead|drywall soffit|furr[- ]?down', [
        ('board', ['gypsum board', 'drywall', 'gwb'], lambda p: p['dev'] / 12.0 * 1.10, 'sf', 'developed width {dev}" x 1 LF + 10% for returns', {'avoid': r'screw|tape|compound|mud|stud|track|bead'}),
        ('stud', ['metal stud', 'steel stud', 'stud'], lambda p: 12.0 / p['oc'] * p['dev'] / 12.0 * 1.05, 'lf', 'cross studs at {oc}" x developed width + 5%', {'avoid': r'track|runner'}),
        ('track', ['steel track', 'metal track', 'track'], 2.1, 'lf', 'two lines of track + 5%', {'match_size': 'stud'}),
        ('hanger', ['hanger wire', '12 ga wire', 'suspension wire', 'strut'], lambda p: p['drop'] / 4.0 * 1.1, 'lf', 'hanger every 4 ft x {drop} ft drop + 10%'),
        ('screw', ['drywall screw', 'screw type s'], None, 'ea', 'about 1.3 screws per SF of board and 4 per stud', C(fast(lambda p: 1.3 * p['dev'] / 12.0 + 4.0 * 12.0 / p['oc'], SCREW_DW))),
        ('bead', ['corner bead', 'l bead', 'paper faced bead', 'metal corner bead'], 2.1, 'lf', 'two outside corners + 5%'),
        ('tape', ['paper tape', 'joint tape', 'drywall tape'], lambda p: 0.37 * p['dev'] / 12.0 * 1.05, 'lf', '0.37 LF per SF of face + 5%'),
        ('mud', ['joint compound', 'all purpose compound', 'mud'], None, 'ea', 'one pail per {mud_sf} SF', C(lambda p, u, n: p['mud_sf'] / (p['dev'] / 12.0) if _u(u) in ('pail', 'box', 'ea', 'bag', 'carton') else None)),
    ], {'dev': P(24, 'Developed width', 'in'), 'oc': oc(24, 'Cross stud spacing'), 'drop': P(2, 'Hanger drop', 'ft'), 'mud_sf': P(650, 'Joint compound', 'SF per pail')}),

    R('act', 'Acoustical ceiling: {tile}', 'acoustical ceiling', 'area', r'acoustical|ceiling tile|\bact\b|lay[- ]in|mineral fiber (?:tile|panel)|ceiling panel|fiberglass ceiling', [
        ('tile', ['acoustical ceiling tile', 'ceiling tile', 'act tile', 'lay in ceiling tile', 'act', 'mineral fiber tile', 'mineral fiber panel',
                  'ceiling panel'], None, 'sf', 'ceiling area + 5% for borders and cuts; each tile is {tile_sf} SF',
         C(first(need(1.05, 'sf'), sheet_ea(lambda p, n: 8.0 if re.search(r'2\s*[x\'-]\s*4|24\s*x\s*48', n) else (4.0 if re.search(r'2\s*x\s*2|24\s*x\s*24', n) else p['tile_sf']), 1.05)),
           avoid=r'tee|runner|angle|wire|clip|molding|grid')),
        ('main', ['main tee', 'main runner', 'main beam', '12 ft main'], 0.25 * 1.05, 'lf', 'mains at 4 ft o.c.: 0.25 LF per SF + 5%', {'avoid': r'cross'}),
        ('cross4', ['4 ft cross tee', 'cross tee 4', 'cross tee', 'xt 4'], lambda p: 0.5 * 1.05, 'lf', '4 ft crosses every 2 ft along the mains: 0.5 LF per SF + 5%', {'avoid': r"2'|2 ft|24\s*(?:in|\")", 'prefer': r"4'|4 ft|48"}),
        ('cross2', ['2 ft cross tee', 'cross tee 2', 'cross tee', 'xt 2'], lambda p: (0.25 if p['tile_sf'] < 6 else 0.0) * 1.05, 'lf', '2x2 grid only: 2 ft crosses, 0.25 LF per SF + 5%', {'avoid': r"4'|4 ft|48", 'prefer': r"2'|2 ft|24"}),
        ('angle', ['wall angle', 'wall molding', 'perimeter angle', 'angle molding'], lambda p: p['perim'] * 1.05, 'lf', 'room perimeter: {perim} LF per SF + 5%'),
        ('wire', ['hanger wire', '12 ga wire', 'suspension wire'], lambda p: (p['drop'] + 1.0) / 16.0 * 1.05, 'lf', 'hangers at 4 ft x 4 ft ({drop} ft drop + 1 ft wrap) + 5%'),
        ('anchor', ['ceiling anchor', 'screw eye', 'powder pin', 'drive pin', 'hanger anchor'], None, 'ea', 'one anchor per hanger: 1 per 16 SF + 5%', C(fast(1.05 / 16.0))),
        ('rivet', ['pop rivet', 'drywall screw', 'rivet', 'ceiling screw'], None, 'ea', 'angle fasteners at 24" o.c.', C(fast(lambda p: p['perim'] / 2.0))),
        ('clip', ['hold down clip', 'seismic clip', 'tile clip', 'hold-down clip'], None, 'ea', 'hold-down clips on every fifth tile where specified', C(fast(lambda p: 8.0 / p['tile_sf'] * 0.2))),
    ], {'tile_sf': P(4, 'Tile size', 'SF per tile', ((r'2\s*[x\'-]\s*4|24\s*x\s*48', 8),)), 'drop': P(2, 'Hanger drop', 'ft'), 'perim': P(0.2, 'Perimeter per SF of ceiling', 'LF')}),

    R('floor', 'Floor: {floor}', 'flooring', 'area', r'lvt|lvp|vct|carpet|sheet vinyl|rubber tile|luxury vinyl|vinyl composition|resilient', [
        ('floor', ['luxury vinyl tile', 'vinyl composition tile', 'carpet tile', 'carpet', 'sheet vinyl', 'rubber tile'], 1.07, 'sf', 'floor area + 7% for cuts and patterns',
         {'avoid': r'adhesive|primer|underlayment|patch|leveler|transition|reducer|trim|cove|base|wax|finish|sealer'}),
        ('adhesive', ['flooring adhesive', 'vct adhesive', 'carpet adhesive', 'adhesive'], None, 'gal', 'floor area / {adhesive_sf} SF per container',
         C(lambda p, u, n: p['adhesive_sf'] if _u(u) in ('gal', 'pail', 'box', 'bucket', 'can', 'ea') else None)),
        ('prep', ['floor prep', 'patch', 'self leveling', 'self level', 'underlayment', 'skim coat'], None, 'ea', 'floor area / {prep_sf} SF per bag',
         C(lambda p, u, n: area_cover(p, u, n) or (p['prep_sf'] if _u(u) in ('bag', 'pail') else None))),
        ('primer', ['floor primer', 'concrete primer', 'moisture primer', 'primer'], None, 'gal', 'primer on slab: one gallon per 300 SF', C(pack(300, 1, 'gal'), avoid=r'paint|pva')),
        ('trans', ['transition strip', 'reducer', 'threshold', 't molding', 'floor transition'], 0.012 * 1.05, 'lf', 'doorway transitions: about 0.012 LF per SF + 5%'),
    ], {'adhesive_sf': P(400, 'Adhesive coverage', 'SF per container (check the product data)'), 'prep_sf': P(50, 'Underlayment coverage', 'SF per bag at 1/8 in')}),

    R('rb_carpet_broadloom', 'Broadloom carpet with pad: {carpet}', 'flooring', 'area', r'broadloom|carpet|cushion|stretch[- ]in', [
        ('carpet', ['broadloom carpet', 'carpet', 'commercial carpet', 'nylon carpet'], 1.10, 'sf', 'floor area + 10% for 12 ft roll width, seams and pattern', {'avoid': r'pad|cushion|tile|tack|tape|adhesive|bar|base'}),
        ('pad', ['carpet pad', 'carpet cushion', 'rebond pad', 'cushion'], 1.07, 'sf', 'floor area + 7%'),
        ('tack', ['tack strip', 'tackless strip', 'carpet gripper'], lambda p: p['perim'] * 1.05, 'lf', 'room perimeter: {perim} LF per SF + 5%'),
        ('seam', ['seam tape', 'carpet seaming tape', 'hot melt tape'], 0.07, 'lf', 'seams: about 0.07 LF per SF (one per 12 ft width)'),
        ('adhesive', ['carpet adhesive', 'seam adhesive', 'adhesive'], None, 'gal', 'one gallon per {adh_sf} SF where glued down', C(pack(lambda p: p['adh_sf'], 1, 'gal'), avoid=r'wall|tile|base')),
        ('bar', ['carpet bar', 'transition bar', 'reducer bar', 'metal edge'], 0.012, 'lf', 'doorway bars: about 0.012 LF per SF'),
        ('staple', ['pad staple', 'staple', 'carpet tape'], None, 'ea', 'pad staples at 12": 1 per SF', C(fast(1.0, 1.0))),
        ('prep', ['floor patch', 'patch', 'skim coat', 'leveler'], None, 'lb', 'patching: 1 bag of 25 lb per 500 SF', C(pack(500, 25, 'lb'))),
    ], {'perim': P(0.2, 'Perimeter per SF of room', 'LF'), 'adh_sf': P(150, 'Adhesive coverage', 'SF per gal')}),

    R('rb_carpet_tile', 'Carpet tile: {tile}', 'flooring', 'area', r'carpet tile|modular carpet|\bcpt\b', [
        ('tile', ['carpet tile', 'modular carpet', 'carpet tiles'], 1.05, 'sf', 'floor area + 5% (8% for ashlar or monolithic layouts)', {'avoid': r'adhesive|tackifier|transition|prep'}),
        ('adhesive', ['carpet tile adhesive', 'tackifier', 'release adhesive', 'adhesive'], None, 'gal', 'one gallon per {adh_sf} SF', C(pack(lambda p: p['adh_sf'], 1, 'gal'), avoid=r'wall|vct|base')),
        ('prep', ['floor patch', 'patch', 'skim coat', 'leveler', 'self leveling'], None, 'lb', 'patching and leveling: one 25 lb bag per 250 SF', C(pack(250, 25, 'lb'))),
        ('trans', ['transition strip', 'reducer', 'carpet bar', 'threshold'], 0.012 * 1.05, 'lf', 'doorway transitions + 5%'),
        ('primer', ['floor primer', 'moisture primer', 'primer'], None, 'gal', 'one gallon per 300 SF where required', C(pack(300, 1, 'gal'), avoid=r'paint|pva')),
    ], {'adh_sf': P(350, 'Adhesive coverage', 'SF per gal')}),

    R('rb_vct', 'Vinyl composition tile: {tile}', 'flooring', 'area', r'\bvct\b|vinyl composition|composition tile', [
        ('tile', ['vinyl composition tile', 'vct', '12x12 vct'], 1.08, 'sf', 'floor area + 8% for cuts and borders', {'avoid': r'adhesive|finish|wax|sealer|stripper|primer|base|cove|reducer'}),
        ('adhesive', ['vct adhesive', 'tile adhesive', 'flooring adhesive', 'adhesive'], None, 'gal', 'one gallon per {adh_sf} SF', C(pack(lambda p: p['adh_sf'], 1, 'gal'), avoid=r'wall|base|carpet')),
        ('prep', ['floor patch', 'patch', 'skim coat', 'leveler', 'self leveling'], None, 'lb', 'patching and skim coat: one 25 lb bag per 250 SF', C(pack(250, 25, 'lb'))),
        ('sealer', ['floor sealer', 'vct sealer', 'sealer'], lambda p: 1.0 / p['coat_sf'], 'gal', 'one sealer coat at {coat_sf} SF per gal', {'avoid': r'concrete|grout|masonry'}),
        ('finish', ['floor finish', 'floor wax', 'vct finish', 'polish', 'finish'], lambda p: p['coats'] / p['coat_sf'], 'gal', '{coats} coats of floor finish at {coat_sf} SF per gal per coat', {'avoid': r'tape|sheetrock|drywall'}),
        ('trans', ['transition strip', 'reducer', 'threshold'], 0.012 * 1.05, 'lf', 'doorway reducers + 5%'),
    ], {'adh_sf': P(300, 'Adhesive coverage', 'SF per gal'), 'coats': P(3, 'Finish coats', 'coats'), 'coat_sf': P(1500, 'Finish coverage', 'SF per gal per coat')}),

    R('rb_lvt', 'Luxury vinyl plank or tile: {lvt}', 'flooring', 'area', r'\blvt\b|\blvp\b|luxury vinyl|vinyl plank|click vinyl|spc|wpc', [
        ('lvt', ['luxury vinyl plank', 'luxury vinyl tile', 'lvt', 'lvp', 'vinyl plank', 'spc flooring'], 1.08, 'sf', 'floor area + 8% for cuts and plank layout', {'avoid': r'adhesive|underlayment|transition|reducer|primer|base|patch'}),
        ('adhesive', ['lvt adhesive', 'flooring adhesive', 'pressure sensitive adhesive', 'adhesive'], None, 'gal', 'glue-down only: one gallon per {adh_sf} SF', C(pack(lambda p: p['adh_sf'], 1, 'gal'), avoid=r'wall|base|carpet')),
        ('under', ['floor underlayment', 'foam underlayment', 'vapor underlayment', 'underlayment'], 1.05, 'sf', 'click floors only: roll underlayment + 5%', {'avoid': r'roof|tile backer'}),
        ('prep', ['floor patch', 'patch', 'skim coat', 'leveler', 'self leveling'], None, 'lb', 'one 25 lb bag of patch or leveler per 250 SF', C(pack(250, 25, 'lb'))),
        ('trans', ['transition strip', 'reducer', 'threshold', 't molding', 'end cap'], 0.012 * 1.05, 'lf', 'doorway transitions + 5%'),
        ('primer', ['floor primer', 'moisture primer', 'primer'], None, 'gal', 'one gallon per 300 SF over concrete', C(pack(300, 1, 'gal'), avoid=r'paint|pva')),
    ], {'adh_sf': P(250, 'Adhesive coverage', 'SF per gal')}),

    R('rb_sheet_vinyl', 'Sheet vinyl: {sheet}', 'flooring', 'area', r'sheet vinyl|sheet goods|homogeneous vinyl|heat[- ]weld', [
        ('sheet', ['sheet vinyl', 'homogeneous sheet vinyl', 'resilient sheet', 'vinyl sheet flooring'], 1.12, 'sf', 'floor area + 12% for 6 ft or 12 ft roll width, seams and flash cove', {'avoid': r'adhesive|rod|cove|base|seam|primer|patch'}),
        ('adhesive', ['sheet vinyl adhesive', 'flooring adhesive', 'full spread adhesive', 'adhesive'], None, 'gal', 'full spread: one gallon per {adh_sf} SF', C(pack(lambda p: p['adh_sf'], 1, 'gal'), avoid=r'wall|base|carpet')),
        ('rod', ['weld rod', 'heat weld rod', 'welding cord', 'seam rod'], 0.09 * 1.05, 'lf', 'heat-welded seams: about 0.09 LF per SF + 5%'),
        ('prep', ['floor patch', 'patch', 'skim coat', 'leveler', 'self leveling', 'underlayment'], None, 'lb', 'one 25 lb bag per 200 SF', C(pack(200, 25, 'lb'))),
        ('cove', ['cove stick', 'cove strip', 'flash cove'], lambda p: p['cove'] * 1.05, 'lf', 'flash cove along {cove} LF per SF'),
        ('cap', ['cove cap', 'cap strip', 'top cap'], lambda p: p['cove'] * 1.05, 'lf', 'cap strip on the cove'),
        ('trans', ['transition strip', 'reducer', 'threshold'], 0.012 * 1.05, 'lf', 'doorway transitions + 5%'),
    ], {'adh_sf': P(175, 'Adhesive coverage', 'SF per gal'), 'cove': P(0.1, 'Flash cove per SF', 'LF')}),

    R('rb_hardwood', 'Hardwood floor: {board}', 'flooring', 'area', r'hardwood|solid wood floor|strip flooring|oak flooring|maple flooring|wood flooring', [
        ('board', ['hardwood flooring', 'oak flooring', 'maple flooring', 'strip flooring', 'solid wood flooring', 'wood flooring'], 1.10, 'sf', 'floor area + 10% for cull and cuts', {'avoid': r'underlayment|paper|nail|staple|finish|stain|sealer|transition|shoe|base'}),
        ('paper', ['rosin paper', 'builders paper', 'flooring underlayment', 'felt', 'underlayment'], 1.10, 'sf', 'floor area + 10% laps'),
        ('nail', ['flooring nail', 'flooring cleat', 'flooring staple', 'cleat'], None, 'ea', 'one fastener every 8" of each {face}" board: 12 / {face} x 1.5 per SF + 5%', C(fast(lambda p: 12.0 / p['face'] * 1.5 * 1.05, 9.0))),
        ('sealer', ['floor sealer', 'wood sealer', 'sanding sealer'], lambda p: 1.0 / 450.0, 'gal', 'one sealer coat at 450 SF per gal', {'avoid': r'concrete|grout|masonry'}),
        ('finish', ['polyurethane floor finish', 'floor finish', 'polyurethane', 'finish'], lambda p: p['coats'] / 500.0, 'gal', '{coats} coats of polyurethane at 500 SF per gal per coat', {'avoid': r'tape|sheetrock'}),
        ('stain', ['wood stain', 'floor stain', 'stain'], 1.0 / 400.0, 'gal', 'one coat of stain where specified'),
        ('shoe', ['base shoe', 'shoe molding', 'quarter round'], lambda p: p['perim'] * 1.08, 'lf', 'shoe around the room: {perim} LF per SF + 8%'),
        ('trans', ['transition strip', 'reducer', 'threshold', 't molding'], 0.012 * 1.05, 'lf', 'doorway transitions + 5%'),
        ('abrasive', ['sanding belt', 'sanding paper', 'sandpaper', 'abrasive'], 0.004, 'ea', 'sanding abrasives for site-finished floors'),
    ], {'face': P(2.25, 'Board face width', 'in', (r'(\d(?:\.\d+)?)\s*(?:"|in)?\s*(?:strip|plank|wide)',)), 'coats': P(3, 'Finish coats', 'coats'), 'perim': P(0.2, 'Perimeter per SF of room', 'LF')}),

    R('rb_laminate', 'Laminate floor: {plank}', 'flooring', 'area', r'laminate (floor|plank)|laminate flooring', [
        ('plank', ['laminate flooring', 'laminate plank', 'laminate floor'], 1.08, 'sf', 'floor area + 8%', {'avoid': r'underlayment|transition|shoe|glue|poly'}),
        ('under', ['laminate underlayment', 'foam underlayment', 'underlayment'], 1.05, 'sf', 'roll underlayment + 5%'),
        ('poly', ['vapor barrier', 'polyethylene film', '6 mil poly'], 1.10, 'sf', 'vapor retarder over concrete, + 10% laps'),
        ('trans', ['transition strip', 'reducer', 'threshold', 't molding'], 0.012 * 1.05, 'lf', 'doorway transitions + 5%'),
        ('shoe', ['quarter round', 'base shoe', 'shoe molding'], lambda p: p['perim'] * 1.08, 'lf', 'perimeter trim: {perim} LF per SF + 8%'),
        ('glue', ['laminate glue', 'tongue and groove glue'], 1.0 / 200.0, 'ea', 'one bottle per 200 SF'),
        ('tape', ['seam tape', 'underlayment tape'], 0.06, 'lf', 'underlayment seams'),
    ], {'perim': P(0.2, 'Perimeter per SF of room', 'LF')}),

    R('tile', 'Tile: {tile}', 'flooring', 'area', r'ceramic|porcelain|quarry tile|mosaic|marble|travertine|stone tile|slate tile|granite tile', [
        ('tile', ['porcelain tile', 'ceramic tile', 'quarry tile', 'floor tile', 'tile', 'porcelain', 'ceramic', 'marble', 'travertine',
                  'stone tile', 'mosaic'], 1.10, 'sf', 'tiled area + 10% for cuts (15% on diagonal or large format)', {'avoid': r'thinset|mortar|grout|backer|trim|schluter|sealer|caulk|membrane'}),
        ('thinset', ['thinset', 'thin set mortar', 'mortar', 'modified thinset'], None, 'ea', 'area / {thinset_sf} SF per bag',
         C(lambda p, u, n: p['thinset_sf'] if _u(u) == 'bag' or (_u(u) == 'ea' and re.search(r'\bbag\b', str(n), re.I)) else None, avoid=r'masonry mortar|type [nsm]')),
        ('grout', ['grout', 'sanded grout', 'unsanded grout'], None, 'ea', 'area / {grout_sf} SF per bag',
         C(lambda p, u, n: p['grout_sf'] if _u(u) in ('bag', 'box') or (_u(u) == 'ea' and re.search(r'\b(bag|box)\b', str(n), re.I)) else None, avoid=r'masonry|block|cmu|non shrink')),
        ('backer', ['cement board', 'tile backer board', 'backer board', 'cbu'], 1.08, 'sf', 'backer where over wood framing, + 8%', {'avoid': r'screw|tape'}),
        ('screw', ['backer board screw', 'cement board screw', 'cbu screw'], None, 'ea', 'screws at 8" o.c.: about 2.2 per SF', C(fast(2.2, SCREW_CBU))),
        ('tape', ['alkali resistant tape', 'cement board tape', 'mesh tape', 'backer tape'], 0.3, 'lf', 'backer joints: 0.27 LF per SF + 10%'),
        ('membrane', ['crack isolation membrane', 'uncoupling membrane', 'waterproofing membrane', 'membrane'], 1.10, 'sf', 'where crack isolation is specified, + 10%'),
        ('sealer', ['grout sealer', 'tile sealer', 'stone sealer'], None, 'gal', 'one gallon per 400 SF', C(pack(400, 1, 'gal'), avoid=r'concrete|deck')),
        ('caulk', ['silicone sealant', 'tile caulk', 'sealant', 'caulk'], None, 'oz', 'movement joints and perimeter: one 10 oz tube per 200 SF', C(pack(200, 10.1, 'oz'), avoid=r'firestop|butyl')),
        ('edge', ['tile edge trim', 'metal edge trim', 'schluter', 'transition profile'], lambda p: p['edge_lf'] * 1.05, 'lf', 'edge and transition profiles: {edge_lf} LF per SF + 5%'),
    ], {'thinset_sf': P(90, 'Thinset coverage', 'SF per bag (1/4 in notch; large tile about 50)',
                        ((r'\b(?:12|15|16|18|24|30|32|36|48)\s*x\s*(?:24|30|32|36|48|60)\b', 50),)),
        'grout_sf': P(150, 'Grout coverage', 'SF per bag'), 'edge_lf': P(0.03, 'Edge profiles per SF', 'LF')}),

    R('rb_tile_wall', 'Wall tile: {tile}', 'flooring', 'area', r'wall tile|subway tile|ceramic wall|porcelain wall|backsplash tile|shower tile|\b3x6\b|\b4x12\b', [
        ('tile', ['wall tile', 'subway tile', 'ceramic wall tile', 'porcelain wall tile', 'glass tile', 'ceramic wall', 'porcelain wall'], 1.10, 'sf', 'wall area + 10% for cuts', {'avoid': r'thinset|mortar|grout|backer|trim|bullnose|sealer|caulk|membrane'}),
        ('thinset', ['thinset', 'wall tile mortar', 'mastic', 'modified thinset'], None, 'ea', 'area / {thinset_sf} SF per bag',
         C(lambda p, u, n: p['thinset_sf'] if _u(u) == 'bag' or (_u(u) == 'ea' and re.search(r'\bbag\b', str(n), re.I)) else None, avoid=r'masonry mortar|type [nsm]')),
        ('grout', ['grout', 'sanded grout', 'unsanded grout', 'epoxy grout'], None, 'ea', 'area / {grout_sf} SF per bag',
         C(lambda p, u, n: p['grout_sf'] if _u(u) in ('bag', 'box') or (_u(u) == 'ea' and re.search(r'\b(bag|box)\b', str(n), re.I)) else None, avoid=r'masonry|block|cmu|non shrink')),
        ('backer', ['cement board', 'tile backer board', 'backer board', 'green board'], 1.08, 'sf', 'backer board + 8%', {'avoid': r'screw|tape'}),
        ('screw', ['backer board screw', 'cement board screw', 'cbu screw'], None, 'ea', 'screws at 8" o.c.: 2.2 per SF', C(fast(2.2, SCREW_CBU))),
        ('tape', ['alkali resistant tape', 'cement board tape', 'mesh tape'], 0.3, 'lf', 'backer joints'),
        ('wp', ['liquid waterproofing membrane', 'redgard', 'waterproofing membrane', 'waterproofing'], None, 'gal', 'wet areas: one gallon per {wp_sf} SF (two coats)', C(pack(lambda p: p['wp_sf'], 1, 'gal'), avoid=r'roof|deck')),
        ('trim', ['bullnose', 'tile trim', 'metal trim', 'edge trim', 'cove trim'], lambda p: p['trim_lf'], 'lf', 'bullnose and corner profiles: {trim_lf} LF per SF'),
        ('caulk', ['silicone sealant', 'tile caulk', 'sealant'], None, 'oz', 'inside corners and tub joints: 0.15 LF per SF, 25 LF per 10 oz tube', C(pack(25.0 / 0.15, 10.1, 'oz'), avoid=r'firestop|butyl')),
        ('sealer', ['grout sealer', 'tile sealer'], None, 'gal', 'one gallon per 400 SF', C(pack(400, 1, 'gal'), avoid=r'concrete|deck')),
        ('spacer', ['tile spacer', 'leveling clip', 'spacer'], None, 'ea', 'spacers at every tile corner: 1 per SF', C(fast(1.0))),
    ], {'thinset_sf': P(80, 'Thinset coverage', 'SF per bag'), 'grout_sf': P(200, 'Grout coverage', 'SF per bag'), 'wp_sf': P(55, 'Waterproofing coverage', 'SF per gal'),
        'trim_lf': P(0.12, 'Trim per SF', 'LF')}),

    R('base', 'Wall base: {base}', 'flooring', 'linear', r'rubber base|vinyl base|cove base|wall base|resilient base', [
        ('base', ['rubber base', 'vinyl base', 'cove base', 'wall base', 'resilient base'], 1.05, 'lf', 'run + 5% for end cuts and scraps', {'avoid': r'adhesive|corner|cap|stop|tile'}),
        ('adhesive', ['cove base adhesive', 'base adhesive', 'wall base adhesive', 'adhesive'], None, 'gal', 'one gallon per 200 LF of 4" base', C(pack(200, 1, 'gal'), avoid=r'floor|tile|carpet')),
        ('corner', ['base corner', 'outside corner', 'inside corner', 'preformed corner'], 0.05, 'ea', 'preformed corners: one per 20 LF'),
        ('stop', ['base end stop', 'end stop', 'end cap'], 0.025, 'ea', 'end stops at doors and openings'),
        ('caulk', ['paintable caulk', 'acrylic caulk', 'caulk'], None, 'oz', 'top-edge joint on rough walls: one 10 oz tube per 40 LF', C(pack(40, 10.1, 'oz'), avoid=r'firestop|butyl')),
    ]),

    R('rb_sealed_concrete', 'Sealed or polished concrete: {densifier}', 'flooring', 'area', r'densifier|concrete sealer|polished concrete|concrete stain|guard|curing and sealing', [
        ('densifier', ['concrete densifier', 'lithium densifier', 'floor densifier', 'densifier'], None, 'gal', 'one gallon per {dens_sf} SF', C(pack(lambda p: p['dens_sf'], 1, 'gal'))),
        ('sealer', ['concrete sealer', 'floor guard', 'polish guard', 'sealer', 'penetrating sealer'], None, 'gal', '{coats} coats at {seal_sf} SF per gal per coat', C(pack(lambda p: p['seal_sf'] / p['coats'], 1, 'gal'), avoid=r'grout|tile')),
        ('dye', ['concrete dye', 'concrete stain', 'acid stain', 'dye'], None, 'gal', 'where colored: one gallon per 300 SF', C(pack(300, 1, 'gal'))),
        ('joint', ['joint filler', 'epoxy joint filler', 'semi rigid joint filler', 'control joint filler'], None, 'oz', 'saw cuts: 0.04 LF per SF, 6 LF per 20 oz sausage', C(pack(6.0 / 0.04, 20, 'oz'))),
        ('pad', ['diamond pad', 'polishing pad', 'grinding disc', 'abrasive'], 0.002, 'ea', 'tooling consumables per SF'),
        ('cleaner', ['floor cleaner', 'neutralizer', 'concrete cleaner'], None, 'gal', 'prep cleaner: one gallon per 1,000 SF', C(pack(1000, 1, 'gal'))),
    ], {'dens_sf': P(250, 'Densifier coverage', 'SF per gal'), 'seal_sf': P(500, 'Sealer coverage, all coats', 'SF per gal'), 'coats': P(2, 'Sealer coats', 'coats')}),

    R('paint', 'Paint: {paint}{coats_word}', 'paint', 'area', r'paint|latex|eggshell|semi[- ]gloss|primer|coating|stain', [
        ('paint', ['paint', 'latex paint', 'eggshell', 'semi gloss', 'acrylic paint', 'coating'], None, 'gal', 'area x {coats} coats / {gal_sf} SF per gallon + 5% (a price per SF already covers its coats)',
         C(lambda p, u, n: paint_cover(p, u, n), avoid=r'primer|tape|caulk|roller|brush|tray|cloth|patch|spackle')),
        ('primer', ['pva primer', 'drywall primer', 'primer', 'wall primer'], None, 'gal', 'one primer coat at {gal_sf} SF per gallon',
         C(lambda p, u, n: pack(lambda q: q['gal_sf'] / 1.05, 1, 'gal')(p, u, n) or (1.0 if _u(u) in ('sf',) else None), avoid=r'metal|rust|masonry filler')),
        ('tape', ['masking tape', 'painters tape', 'blue tape'], None, 'ea', 'one roll per {tape_sf} SF', C(lambda p, u, n: p['tape_sf'] if _u(u) in ('roll', 'ea') else None)),
        ('caulk', ['paintable caulk', 'acrylic caulk', 'latex caulk'], None, 'oz', 'trim joints: 0.1 LF per SF, one 10 oz tube per 25 LF', C(pack(25.0 / 0.1, 10.1, 'oz'), avoid=r'firestop|butyl|silicone')),
        ('patch', ['spackle', 'patching compound', 'lightweight spackling'], None, 'gal', 'nail holes and dings: 1 gallon per 3,000 SF', C(pack(3000, 1, 'gal'))),
        ('roller', ['roller cover', 'paint roller', 'roller sleeve'], 1.0 / 2000.0, 'ea', 'one cover per 2,000 SF'),
    ], {'coats': P(2, 'Coats', 'coats', ((r'\b2\s*coats?|two coats', 2), (r'\b1\s*coat|one coat', 1), (r'\b3\s*coats?', 3))),
        'gal_sf': P(350, 'Coverage', 'SF per gallon per coat'), 'tape_sf': P(500, 'Masking tape', 'SF per roll')}),

    R('rb_paint_new_gwb', 'New drywall paint system: {paint}', 'paint', 'area', r'paint|latex|eggshell|primer|pva', [
        ('paint', ['interior latex paint', 'eggshell', 'flat latex', 'paint', 'latex'], lambda p: p['coats'] / p['gal_sf'] * 1.05, 'gal', '{coats} finish coats at {gal_sf} SF per gal + 5%', {'avoid': r'primer|tape|caulk|roller|tray|spackle|filler|liner|epoxy|dtm|enamel'}),
        ('primer', ['pva primer', 'drywall primer', 'wall primer', 'primer sealer', 'primer'], lambda p: 1.0 / p['prime_sf'] * 1.05, 'gal', 'one coat of PVA primer at {prime_sf} SF per gal + 5%', {'avoid': r'metal|rust|masonry'}),
        ('caulk', ['paintable caulk', 'acrylic caulk', 'latex caulk'], None, 'oz', 'trim and baseboard joints: 0.1 LF per SF', C(pack(25.0 / 0.1, 10.1, 'oz'), avoid=r'firestop|butyl|silicone')),
        ('patch', ['spackle', 'patching compound', 'lightweight spackling'], None, 'gal', 'one gallon per 3,000 SF', C(pack(3000, 1, 'gal'))),
        ('tape', ['masking tape', 'painters tape', 'blue tape'], None, 'ea', 'one roll per {tape_sf} SF', C(lambda p, u, n: p['tape_sf'] if _u(u) in ('roll', 'ea') else None)),
        ('cover', ['drop cloth', 'plastic sheeting', 'masking film', 'paper cover'], 1.0 / 400.0, 'ea', 'protection, one cloth per 400 SF'),
        ('roller', ['roller cover', 'paint roller', 'roller sleeve'], 1.0 / 2000.0, 'ea', 'one cover per 2,000 SF'),
        ('sand', ['sanding sponge', 'sandpaper', 'sanding screen'], 1.0 / 1500.0, 'ea', 'between coats, one pad per 1,500 SF'),
    ], {'coats': P(2, 'Finish coats', 'coats', ((r'\b3\s*coats?', 3), (r'\b1\s*coat|one coat', 1))), 'gal_sf': P(350, 'Finish coverage', 'SF per gal per coat'),
        'prime_sf': P(400, 'Primer coverage', 'SF per gal'), 'tape_sf': P(500, 'Masking tape', 'SF per roll')}),

    R('rb_paint_ceiling', 'Ceiling paint: {paint}', 'paint', 'area', r'ceiling paint|flat ceiling|ceiling white|paint', [
        ('paint', ['ceiling paint', 'flat ceiling paint', 'flat latex', 'flat paint', 'paint'], lambda p: p['coats'] / p['gal_sf'] * 1.05, 'gal', '{coats} coats of flat at {gal_sf} SF per gal + 5%', {'avoid': r'primer|tape|caulk|roller|spackle'}),
        ('primer', ['pva primer', 'drywall primer', 'ceiling primer', 'primer'], lambda p: 1.0 / 400.0 * 1.05, 'gal', 'primer one coat at 400 SF per gal', {'avoid': r'metal|rust|masonry'}),
        ('patch', ['spackle', 'patching compound', 'joint compound'], None, 'gal', 'one gallon per 2,500 SF', C(pack(2500, 1, 'gal'))),
        ('caulk', ['paintable caulk', 'acrylic caulk', 'latex caulk'], None, 'oz', 'wall-ceiling joint: 0.2 LF per SF', C(pack(25.0 / 0.2, 10.1, 'oz'), avoid=r'firestop|butyl|silicone')),
        ('cover', ['drop cloth', 'plastic sheeting', 'masking film'], 1.0 / 300.0, 'ea', 'floor protection, one per 300 SF'),
        ('roller', ['roller cover', 'paint roller', 'roller sleeve'], 1.0 / 1500.0, 'ea', 'one 3/4" nap cover per 1,500 SF'),
        ('pole', ['roller extension pole', 'extension pole'], 1.0 / 20000.0, 'ea', 'tool wear'),
    ], {'coats': P(2, 'Coats', 'coats', ((r'\b3\s*coats?', 3), (r'\b1\s*coat|one coat', 1))), 'gal_sf': P(400, 'Flat ceiling coverage', 'SF per gal per coat')}),

    R('rb_paint_cmu', 'Block paint system: {paint}', 'paint', 'area', r'block filler|cmu paint|masonry paint|epoxy paint|block paint', [
        ('paint', ['masonry paint', 'epoxy paint', 'semi gloss', 'latex paint', 'cmu paint', 'paint'], lambda p: p['coats'] / p['gal_sf'] * 1.05, 'gal', '{coats} finish coats at {gal_sf} SF per gal + 5%', {'avoid': r'filler|primer|tape|caulk|roller|spackle'}),
        ('filler', ['block filler', 'cmu block filler', 'masonry filler', 'latex block filler'], lambda p: 1.0 / p['fill_sf'] * 1.05, 'gal', 'one coat of block filler at {fill_sf} SF per gal + 5%'),
        ('primer', ['masonry primer', 'alkali resistant primer', 'primer'], None, 'gal', 'primer on new masonry where filler is not used: 1 gal per 300 SF', C(pack(300, 1, 'gal'), avoid=r'pva|metal|rust')),
        ('caulk', ['paintable caulk', 'acrylic caulk', 'latex caulk'], None, 'oz', 'control joints and trim: 0.1 LF per SF', C(pack(25.0 / 0.1, 10.1, 'oz'), avoid=r'firestop|butyl|silicone')),
        ('tape', ['masking tape', 'painters tape'], None, 'ea', 'one roll per 500 SF', C(fast(1.0 / 500.0))),
        ('roller', ['roller cover', 'masonry roller', 'paint roller', '1-1/4 nap roller'], 1.0 / 700.0, 'ea', 'heavy nap covers wear fast: one per 700 SF'),
        ('brush', ['masonry brush', 'block brush'], 1.0 / 2000.0, 'ea', 'one brush per 2,000 SF'),
    ], {'coats': P(2, 'Finish coats', 'coats', ((r'\b3\s*coats?', 3),)), 'gal_sf': P(300, 'Finish coverage on block', 'SF per gal per coat'), 'fill_sf': P(75, 'Block filler coverage', 'SF per gal')}),

    R('rb_paint_steel', 'Painted structural steel or hollow metal: {paint}', 'paint', 'area', r'rust inhibitive|metal primer|direct to metal|\bdtm\b|enamel|steel primer|alkyd', [
        ('paint', ['direct to metal enamel', 'alkyd enamel', 'metal enamel', 'industrial enamel', 'epoxy enamel', 'enamel'], lambda p: p['coats'] / p['gal_sf'] * 1.08, 'gal', '{coats} finish coats at {gal_sf} SF per gal + 8%', {'avoid': r'primer|tape|solvent|thinner|brush'}),
        ('primer', ['rust inhibitive primer', 'metal primer', 'zinc rich primer', 'steel primer', 'primer'], lambda p: 1.0 / p['gal_sf'] * 1.08, 'gal', 'one primer coat at {gal_sf} SF per gal + 8%', {'avoid': r'pva|drywall|masonry'}),
        ('solvent', ['mineral spirits', 'paint thinner', 'solvent', 'xylene'], lambda p: 0.004, 'gal', 'thinner and cleanup: about 1 gal per 250 SF of finish'),
        ('wire', ['wire brush', 'abrasive pad', 'sanding disc', 'abrasive'], 1.0 / 500.0, 'ea', 'surface prep consumables per 500 SF'),
        ('tape', ['masking tape', 'painters tape'], None, 'ea', 'one roll per 400 SF', C(fast(1.0 / 400.0))),
        ('cover', ['drop cloth', 'plastic sheeting', 'masking film'], 1.0 / 300.0, 'ea', 'protection per 300 SF'),
        ('brush', ['paint brush', 'brush', 'roller cover'], 1.0 / 1000.0, 'ea', 'brushes and covers per 1,000 SF'),
    ], {'coats': P(2, 'Finish coats', 'coats', ((r'\b1\s*coat|one coat', 1), (r'\b3\s*coats?', 3))), 'gal_sf': P(300, 'Coverage', 'SF per gal per coat')}),

    R('rb_paint_wood', 'Stained and varnished wood: {stain}', 'paint', 'area', r'wood stain|varnish|polyurethane|clear finish|stain', [
        ('stain', ['wood stain', 'penetrating stain', 'interior stain', 'stain'], lambda p: 1.0 / p['stain_sf'] * 1.08, 'gal', 'one coat of stain at {stain_sf} SF per gal + 8%', {'avoid': r'paint|primer|sealer|tape'}),
        ('sealer', ['sanding sealer', 'wood sealer', 'pre stain conditioner', 'sealer'], lambda p: 1.0 / 400.0 * 1.08, 'gal', 'one sealer coat at 400 SF per gal', {'avoid': r'concrete|grout|masonry'}),
        ('finish', ['polyurethane', 'varnish', 'clear finish', 'lacquer', 'clear coat'], lambda p: p['coats'] / p['fin_sf'] * 1.08, 'gal', '{coats} clear coats at {fin_sf} SF per gal + 8%', {'avoid': r'floor finish|concrete'}),
        ('sand', ['sandpaper', 'sanding sponge', 'sanding screen', 'abrasive'], 1.0 / 150.0, 'ea', 'sanding between coats: one sheet per 150 SF'),
        ('filler', ['wood filler', 'wood putty', 'stainable filler'], None, 'gal', 'nail holes and checks: 1 gal per 2,000 SF', C(pack(2000, 1, 'gal'))),
        ('rag', ['tack cloth', 'staining rags', 'rags', 'wiping cloth'], 1.0 / 100.0, 'ea', 'wipe-on and tack cloths per 100 SF'),
        ('brush', ['stain brush', 'foam brush', 'brush', 'applicator pad'], 1.0 / 500.0, 'ea', 'applicators per 500 SF'),
    ], {'coats': P(2, 'Clear coats', 'coats', ((r'\b3\s*coats?', 3),)), 'stain_sf': P(300, 'Stain coverage', 'SF per gal'), 'fin_sf': P(450, 'Clear finish coverage', 'SF per gal per coat')}),

    R('rb_paint_exterior', 'Exterior paint: {paint}', 'paint', 'area', r'exterior paint|exterior latex|exterior acrylic|masonry coating|exterior primer', [
        ('paint', ['exterior acrylic paint', 'exterior latex paint', 'exterior paint', 'satin exterior', 'paint'], lambda p: p['coats'] / p['gal_sf'] * 1.08, 'gal', '{coats} coats at {gal_sf} SF per gal + 8% for texture', {'avoid': r'primer|tape|caulk|roller|elastomeric'}),
        ('primer', ['exterior primer', 'bonding primer', 'masonry primer', 'primer'], lambda p: 1.0 / p['prime_sf'] * 1.08, 'gal', 'one primer coat at {prime_sf} SF per gal + 8%', {'avoid': r'pva|drywall|metal|rust'}),
        ('caulk', ['exterior caulk', 'paintable sealant', 'siliconized acrylic caulk', 'caulk'], None, 'oz', 'trim and joints: 0.12 LF per SF, one tube per 25 LF', C(pack(25.0 / 0.12, 10.1, 'oz'), avoid=r'firestop|butyl')),
        ('wash', ['pressure wash cleaner', 'mildew wash', 'deck cleaner', 'cleaner'], None, 'gal', 'surface cleaning: one gallon per 1,000 SF', C(pack(1000, 1, 'gal'))),
        ('tape', ['masking tape', 'exterior masking tape'], None, 'ea', 'one roll per 500 SF', C(fast(1.0 / 500.0))),
        ('cover', ['drop cloth', 'plastic sheeting', 'masking film'], 1.0 / 300.0, 'ea', 'ground and plant protection'),
        ('roller', ['roller cover', 'paint roller', 'brush'], 1.0 / 800.0, 'ea', 'rough surfaces wear covers: one per 800 SF'),
    ], {'coats': P(2, 'Coats', 'coats', ((r'\b3\s*coats?', 3), (r'\b1\s*coat|one coat', 1))), 'gal_sf': P(300, 'Coverage', 'SF per gal per coat'), 'prime_sf': P(300, 'Primer coverage', 'SF per gal')}),

    R('rb_paint_elastomeric', 'Elastomeric coating: {coating}', 'paint', 'area', r'elastomeric|masonry coating|stucco coating|high build', [
        ('coating', ['elastomeric coating', 'elastomeric paint', 'high build coating', 'masonry coating'], lambda p: p['coats'] / p['gal_sf'] * 1.10, 'gal', '{coats} coats at {gal_sf} SF per gal + 10% for stucco texture', {'avoid': r'primer|filler|caulk|patch'}),
        ('primer', ['elastomeric primer', 'masonry primer', 'bonding primer', 'primer'], lambda p: 1.0 / 250.0 * 1.10, 'gal', 'one primer coat at 250 SF per gal', {'avoid': r'pva|drywall'}),
        ('filler', ['masonry crack filler', 'elastomeric patch', 'crack filler', 'patching compound'], None, 'gal', 'cracks and holes: 1 gal per 1,000 SF', C(pack(1000, 1, 'gal'))),
        ('caulk', ['elastomeric sealant', 'exterior caulk', 'polyurethane sealant', 'caulk'], None, 'oz', 'joints and trim: 0.12 LF per SF, one tube per 25 LF', C(pack(25.0 / 0.12, 10.1, 'oz'), avoid=r'firestop|butyl')),
        ('wash', ['pressure wash cleaner', 'masonry cleaner', 'cleaner'], None, 'gal', 'surface cleaning: one gallon per 1,000 SF', C(pack(1000, 1, 'gal'))),
        ('tape', ['masking tape'], None, 'ea', 'one roll per 400 SF', C(fast(1.0 / 400.0))),
        ('roller', ['roller cover', '1-1/2 nap roller', 'paint roller'], 1.0 / 500.0, 'ea', 'heavy nap covers: one per 500 SF'),
    ], {'coats': P(2, 'Coats', 'coats', ((r'\b3\s*coats?', 3),)), 'gal_sf': P(110, 'Coverage', 'SF per gal per coat')}),

    R('door_paint', 'Paint door and frame: {paint}', 'paint', 'count', r'semi[- ]?gloss|enamel|door', [
        ('paint', ['semi gloss', 'enamel', 'door paint', 'paint'], lambda p: p['gal_per'], 'gal', '{gal_per} gal of finish per opening (two coats, door both faces and frame)', {'avoid': r'primer|caulk|tape|brush|roller'}),
        ('primer', ['metal primer', 'door primer', 'bonding primer', 'primer'], lambda p: p['gal_per'] * 0.5, 'gal', 'one primer coat: half the finish quantity', {'avoid': r'pva|masonry'}),
        ('caulk', ['paintable caulk', 'caulk'], lambda p: p['caulk_per'], 'ea', '{caulk_per} tube per frame', {'avoid': r'firestop|butyl|silicone'}),
        ('tape', ['masking tape', 'painters tape'], None, 'ea', 'hardware masking: one roll per 10 openings', C(fast(0.1))),
        ('putty', ['wood filler', 'spackle', 'patching compound'], 0.05, 'ea', 'one tub per 20 openings'),
        ('sand', ['sandpaper', 'sanding sponge', 'abrasive'], 0.5, 'ea', 'half a sheet per opening'),
        ('brush', ['sash brush', 'trim brush', 'mini roller cover', 'roller cover'], 0.05, 'ea', 'one applicator per 20 openings'),
    ], {'gal_per': P(0.2, 'Paint per door and frame', 'gal'), 'caulk_per': P(0.5, 'Caulk per frame', 'tubes')}),

    R('wallcovering', 'Wallcovering: {wc}', 'wall covering', 'area', r'wall ?cover|vwc|wallpaper|wall covering', [
        ('wc', ['vinyl wallcovering', 'wallcovering', 'wall covering', 'type ii wallcovering', 'wallpaper'], None, 'sf', 'wall area + {waste_pct}% for pattern repeat, trim and drops',
         C(first(lambda p, u, n: area_cover_w(p, u, n), fixed(('ly',), lambda p: p['width'] * 3.0 / 12.0 / (1 + p['waste_pct'] / 100.0))), avoid=r'install|labor|adhesive|primer|liner|seam|trim|border')),
        ('adhesive', ['wallcovering adhesive', 'clay adhesive', 'wallpaper paste', 'adhesive'], None, 'gal', 'one gallon per {wc_adh_sf} SF', C(pack(lambda p: p['wc_adh_sf'], 1, 'gal'), avoid=r'floor|tile|carpet|panel')),
        ('primer', ['wallcovering primer', 'wallpaper primer', 'sizing', 'primer'], None, 'gal', 'one gallon per {wc_prim_sf} SF', C(pack(lambda p: p['wc_prim_sf'], 1, 'gal'), avoid=r'pva drywall|metal|masonry')),
        ('liner', ['wall liner', 'lining paper', 'liner paper'], 1.05, 'sf', 'lining paper under heavy or rough walls, + 5%'),
        ('seam', ['seam sealer', 'seam adhesive', 'vinyl to vinyl adhesive'], 1.0 / 400.0, 'ea', 'seams and overlaps: one tube per 400 SF'),
        ('caulk', ['paintable caulk', 'acrylic caulk'], 0.003, 'ea', 'top and base joints, one tube per 300 SF', {'avoid': r'firestop|butyl|silicone'}),
        ('trim', ['wallcovering border', 'corner guard', 'wall trim'], 0.05, 'lf', 'borders and trim where specified'),
        ('blade', ['razor blade', 'utility blade', 'knife blade'], 1.0 / 400.0, 'ea', 'blades per 400 SF'),
    ], {'wc_adh_sf': P(180, 'Adhesive coverage', 'SF per gallon'), 'wc_prim_sf': P(300, 'Primer coverage', 'SF per gallon'),
        'waste_pct': P(15, 'Waste', '%', ((r'\bsolid|plain|textured\b', 10), (r'\bpattern|match|repeat\b', 20))), 'width': P(54, 'Roll width', 'in', (r'(\d{2})\s*(?:"|in)\s*(?:wide|wc)',))}),
]
