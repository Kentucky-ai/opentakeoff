"""Assembly recipes for divisions 04 masonry, 07 thermal and moisture protection, 08 openings, 09 finishes, the gaps in
21-23 (sprinkler heads on hard drops and sidewall heads, diffusers on hard duct), 27-28 (fire alarm devices in
conduit, ceiling speakers, data outlets with a conduit stub) and 31-33 (bulk excavation, structural backfill, asphalt
overlay, storm pipe in trench, wheel stops, temporary fence), as estimators in those trades build them every week.

Same compact form as `assembly_recipes_divs`: each part is (key, find phrases, amount, kind, rule[, options]) where
`amount` is how much of `kind` one unit of the assembly's measure takes, usual waste included, and the rule says how
the figure was reached. On top of the kinds `units_needed` reads, parts here also use:

    cuin       sealant by volume (cubic inches): tubes (10.1 oz unless the name says), sausages (20 oz), pails and
               gallons, cases with their count in the name
    sf@<key>   an insulation sold by the SF or by the board foot (SF x the recipe's thickness parameter <key>), or a
               set or drum with its board-foot yield in the name
    month      a rental by the month (converted to the item's day, week or hour like the other periods)

and a few units the divisions module does not count as pieces: a pair (two hinges), C and M (per hundred, thousand),
a lump sum (LS, lot, job), a load, haul or test, wall covering rolls by "54 in x 30 yd", shingle bundles (3 to a
square), lengths on a reel or spool, CLF and MLF, a bagged grout or mix by its pound weight, and bulk soil by the ton.

A recipe id that already exists is written here again in a fuller version with the same measure and parameter
meanings and replaces the older one: brick_veneer, firestop_pen and head_drop. Every other id starts with rh_.
"""
from __future__ import annotations

import math
import re

from assembly_recipes_divs import _GAL, _LB, _LEN, P, _u, units_needed
from assembly_recipes_divs import recipe as _recipe

# ── what parts must never take ───────────────────────────────────────────────────────────────────────────────────────
RENT = r'rental|\brent(?:ed)?\b|per day|/ ?day\b|\bdaily\b|\bweekly\b|\bmonthly\b|per week|per month'
SEAL_AVOID = (r'firestop|fire ?stop|intumescent|backer|primer|remover|roof|driveway|asphalt|crack|acoustic|gun\b|'
              r'applicator|tool|tape|' + RENT)
REBAR_AVOID = r'chair|\bcap\b|coupler|spacer|mesh|wire\b|adhesive|grout|bender|cutter|positioner|stirrup|dowel bar|tie\b'
STONE_AVOID = r'topsoil|\bbags?\b|bagged|pavers?|block|wall|pipe|inlet|fence|blade|cutter|dust|landscape edging'
SPR_PIPE_AVOID = (r'(?<!c)pvc|copper|pex|dwv|abs\b|cast iron|no[- ]?hub|conduit|\bemt\b|\bgas\b|ductile|irrigation|drain|sewer|'
                  + RENT)
PIPE_OTHER = r'\bpvc\b|cpvc|copper|pex|dwv|abs\b|cast iron|no[- ]?hub|conduit|\bemt\b|\bgas\b|ductile|irrigation|drain|sewer'
GWB_AVOID = (r'screw|\bmud\b|compound|tape|bead|anchor|lift|saw|knife|tool|ceiling tile|shaft ?liner|cement board|'
             r'backer|exterior sheathing|sheathing|patch|repair|corner|trim|stud|track|primer|texture|' + RENT)
TAPE_AVOID = (r'masking|painter|duct tape|flashing|foil|seam tape|double|electrical|thread|measur|tape gun|carpet|'
              r'butyl|glazing|sill seal|caution|warning|tape measure|ptfe')
MUD_AVOID = r'tape|knife|\bpan\b|mixer|sander|primer|paint|tool|texture|hopper|sprayer|' + RENT
FRAMING_SCREW = ['framing screw', 'pan head framing screw', 'wafer head screw', 'pancake head screw', 'self drilling screw',
                 'tek screw']
BOARD_SCREW = ['drywall screw', 'gwb screw', 'type s screw', 'fine thread screw', 'bugle head screw']
DOOR_PART_AVOID = (r'frame|closer|\bstops?\b|hinge|holder|kick|hardware|viewer|louver|sweep|threshold|silencer|lock|'
                   r'handle|garage|overhead|roll|sectional|access panel|astragal|bottom|gasket|seal|pull|push|knob|'
                   r'exit|panic|cylinder|paint|primer')

# ── how names state the parameters ───────────────────────────────────────────────────────────────────────────────────
SPACING_READ = (r'@\s*(\d{1,2})\s*(?:"|in)?\s*o\.?\s*c', r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*o\.?\s*c\.?', r'(\d{1,2})\s*oc\b')
HEIGHT_READ = (r"(\d{1,2}(?:\.\d)?)\s*(?:'|ft\b|foot|feet)\s*(?:high|tall|ht|walls?|ceiling|clg)",
               r"(?:height|ht\.?|high)\s*(?:of\s*)?(\d{1,2})\s*(?:'|ft)", r"to\s*(\d{1,2})\s*(?:'|ft\b)")
STUD_HEIGHT_READ = HEIGHT_READ + (r"(\d{1,2})\s*(?:'|ft\b|foot|feet)(?!\s*[x×])",)
THICK_READ = (r'(\d{1,2}(?:\.\d+)?)\s*(?:"|in(?:ch)?)\s*(?:thick|thk|of\b|closed|open|spray|spf|ccsf|insul|poly|iso|xps|eps)',
              r'(?:thick|thk|thickness)\s*(\d{1,2}(?:\.\d+)?)')
FRACTION_THICK = ((r'\b1/8\s*(?:"|in)', 0.125), (r'\b1/4\s*(?:"|in)', 0.25), (r'\b3/8\s*(?:"|in)', 0.375),
                  (r'\b1/2\s*(?:"|in)', 0.5), (r'\b3/4\s*(?:"|in)', 0.75))
DEPTH_READ = (r"(\d{1,2}(?:\.\d)?)\s*(?:'|ft\b|foot|feet)\s*(?:deep|depth|dp|bury|cover)", r"(?:depth|deep)\s*(\d{1,2}(?:\.\d)?)\s*(?:'|ft)?")
WIDTH_FT_READ = (r"(\d{1,2}(?:\.\d)?)\s*(?:'|ft\b|foot|feet)\s*(?:wide|width|w\b)", r"(?:width|wide)\s*(\d{1,2}(?:\.\d)?)\s*(?:'|ft)")
OPENING_W_READ = (r'\b([2-9])0[6-9]0\b', r"\b([2-9])'?\s*-?\s*0\"?\s*[x×]\s*[6-9]'") + WIDTH_FT_READ
OPENING_H_READ = (r'\b[2-9]0([6-9])0\b', r"[x×]\s*([6-9])'\s*-?\s*0")
SIDES_READ = ((r'\bone side\b|\b1 side\b|single side|\b1s\b', 1), (r'both sides|\b2 sides\b|two sides|\b2s\b', 2))
LAYERS_READ = (r'(\d)\s*(?:layers?|lyrs?|ply|plies)\b', (r'double layer|two layers', 2), (r'single layer|one layer', 1))
COATS_READ = (r'(\d)\s*(?:coats?|cts?)\b', (r'two coats|two coat', 2), (r'one coat|single coat', 1), (r'three coats', 3))
WASTE_READ = (r'(\d{1,2})\s*%\s*waste', r'waste\s*(\d{1,2})\s*%')
MONTHS_READ = (r'(\d{1,2})\s*(?:months?|mos?\.?)\b',)
SIZE_READ = (r'(\d{1,2}(?:\.\d+)?)\s*(?:"|in(?:ch)?)\s*(?:pipe|dia|diameter|conduit|pen|penetration|round|hdpe|rcp|storm|duct)',
             r'(?:dia|diameter)\s*(\d{1,2}(?:\.\d+)?)')
CMU_WIDTH_READ = (r'\b(\d{1,2})\s*(?:"|in)?\s*[x×]\s*8\s*(?:"|in)?\s*[x×]\s*16\b',
                  r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:normal weight |lightweight |split face |ground face )?(?:cmu|block|concrete block|masonry unit)')


# ── units this module counts beyond units_needed ─────────────────────────────────────────────────────────────────────
_OZ = re.compile(r'(\d+(?:\.\d+)?)\s*(?:fl\.? ?)?oz\b', re.I)
_BF = re.compile(r'(\d[\d,]*(?:\.\d+)?)\s*(?:bf|bd\.? ?ft|board ?f(?:ee|oo)?t|fbm)\b', re.I)
_YD_ROLL = re.compile(r'(\d+(?:\.\d+)?)\s*(?:"|in(?:ch)?)\s*[x×]\s*(\d+(?:\.\d+)?)\s*(?:yd|yds|yards?|lin\.? ?yd)', re.I)
_REEL = re.compile(r'(\d[\d,]{1,5})\s*(?:\'|ft\b|feet|lf\b)', re.I)
SOIL = re.compile(r'soil|dirt|spoil|disposal|dump|tipping|excavat|clay|muck|debris|unsuitable', re.I)
COUNTED = ('ls', 'lot', 'job', 'load', 'haul', 'pull', 'test', 'head', 'drop', 'opening', 'fixture', 'device', 'point',
           'location', 'port', 'outlet', 'door', 'window', 'station', 'penetration', 'trip', 'mob')
HOURS = {'hr': 1.0, 'day': 8.0, 'week': 40.0, 'month': 160.0}


def _tube_cuin(name):
    """Usable volume of one tube of sealant: the ounces in its name, a 20 oz sausage, else a 10.1 oz cartridge."""
    m = _OZ.search(name)
    if m and float(m.group(1)) > 0:
        return float(m.group(1)) * 1.805
    return (20.0 if re.search(r'sausage', name, re.I) else 10.1) * 1.805


def _cuin(amount, unit, name):
    u = _u(unit)
    if u == 'gal':
        return amount / 231.0
    g = _GAL.search(name)
    if u in ('pail', 'bucket', 'drum', 'can', 'ea', '', 'kit') and g and float(g.group(1)) > 0:
        return amount / (float(g.group(1)) * 231.0)
    if u in ('tube', 'cartridge', 'sausage', 'ea', 'each', '', 'pc'):
        return amount / _tube_cuin(name)
    if u in ('box', 'bx', 'case', 'carton', 'pack', 'cs'):
        import library_qty
        count = library_qty.pack_count(name)
        return amount / (count * _tube_cuin(name)) if count else None
    return None


def _board_feet(amount_sf, thick, unit, name):
    """SF of insulation at `thick` inches: by the SF, by the board foot, or by a set with its board-foot yield."""
    got = units_needed(amount_sf, 'sf', unit, name)
    if got:
        return got
    u, bf = _u(unit), amount_sf * thick
    if u in ('bf', 'fbm'):
        return bf
    if u in ('mbf',):
        return bf / 1000.0
    m = _BF.search(name)
    if m and u in ('set', 'kit', 'ea', '', 'drum', 'pallet', 'box'):
        size = float(m.group(1).replace(',', ''))
        return bf / size if size else None
    return None


def _units(amount, kind, unit, name, p):
    """How many of the item a part takes: units_needed, then the units and kinds this module adds."""
    if amount is None or amount <= 0:
        return None
    name, u = str(name or ''), _u(unit)
    if kind == 'cuin':
        return _cuin(amount, unit, name)
    if kind.startswith('sf@'):
        return _board_feet(amount, float(p[kind[3:]]), unit, name)
    if kind == 'month':
        return _units(amount * 160.0, 'hr', unit, name, p)
    if kind == 'ea':
        if u == 'pair':
            return amount / 2.0
        if u == 'c':
            return amount / 100.0
        if u == 'm':
            return amount / 1000.0
        got = units_needed(amount, kind, unit, name)
        if got:
            return got
        return amount if u in COUNTED else None
    got = units_needed(amount, kind, unit, name)
    if got:
        return got
    if kind == 'lf':
        if u == 'clf':
            return amount / 100.0
        if u == 'mlf':
            return amount / 1000.0
        if u in ('reel', 'spool', 'coil', 'box', 'carton'):
            m = _REEL.search(name)
            size = float(m.group(1).replace(',', '')) if m else 0.0
            return amount / size if size else None
        return None
    if kind == 'sf':
        m = _YD_ROLL.search(name)
        if m and u in ('roll', 'ea', '', 'bolt'):
            size = float(m.group(1)) / 12.0 * float(m.group(2)) * 3.0
            return amount / size if size else None
        if u in ('roll', 'bolt') and re.search(r'double roll', name, re.I):
            return amount / 56.0
        if u in ('roll', 'bolt') and re.search(r'single roll|wall ?cover|wall ?paper', name, re.I):
            return amount / 28.0
        if u == 'bundle' and re.search(r'shingle', name, re.I):
            return amount / 33.3
        return None
    if kind == 'cy':
        if u in ('loose cy', 'lyd', 'ly', 'bcy', 'ccy'):
            return amount
        if u == 'ton' and SOIL.search(name):
            return amount * 1.4
        m = _LB.search(name)
        if m and u in ('bag', 'ea', '', 'sack', 'pail') and re.search(r'grout|mortar|concrete|mix|cement|fill|mud|leveler|underlayment', name, re.I):
            cf = float(m.group(1)) / 133.0                                   # an 80 lb bag of mix yields about 0.6 CF
            return amount * 27.0 / cf if cf else None
        return None
    if kind == 'lb':
        m = _LB.search(name)
        if m and u in ('box', 'bag', 'pail', 'carton', 'case', 'ea', '', 'block', 'bucket') and float(m.group(1)) > 0:
            return amount / float(m.group(1))
        return None
    if kind == 'gal':
        if u in ('qt', 'quart'):
            return amount * 4.0
        return None
    return None


def _need(amount, kind):
    def cover(p, unit, name):
        try:
            a = amount(p) if callable(amount) else amount
            n = _units(a, kind, unit, name, p)
        except (ZeroDivisionError, ValueError, TypeError, KeyError, OverflowError):
            return None
        return 1.0 / n if n and n > 0 else None
    return cover


def recipe(rid, name, trade, measure, detect, parts, params=None):
    """`assembly_recipes_divs.recipe` with this module's kinds and units."""
    out = _recipe(rid, name, trade, measure, detect, parts, params)
    for comp, part in zip(out['components'], parts):
        comp['cover'] = _need(part[2], part[3])
    return out


def W(p):
    """1 + the waste percentage."""
    return 1.0 + p['waste'] / 100.0


def bead(width, depth):
    """Cubic inches of sealant per LF of a joint `width` x `depth` inches."""
    return width * depth * 12.0


SQRT = math.sqrt

# ── shared parts ─────────────────────────────────────────────────────────────────────────────────────────────────────
SEALANT_FIND = ['polyurethane sealant', 'urethane sealant', 'silicone sealant', 'hybrid sealant', 'elastomeric sealant',
                'joint sealant', 'sealant', 'caulk']
MIXER = ('mixer', ['mortar mixer rental', 'mortar mixer', 'mixer rental'], lambda p: 1.0 / p['sf_day'], 'day',
         'mortar mixer rental: one day per {sf_day} SF the crew lays', {'avoid': r'paddle|drill|tile|thinset'})
SCAFFOLD = ('scaffold', ['frame scaffold rental', 'scaffold rental', 'mason scaffold', 'scaffolding'],
            lambda p: 1.0 / (p['sf_day'] * 5.0), 'week', 'frame scaffold set rented while the wall goes up: one week per {sf_day} SF x 5 days',
            {'avoid': r'plank only|caster only|guard ?rail only'})
LIFT_DAY = lambda key: ('lift', ['scissor lift rental', 'boom lift rental', 'lift rental', 'scissor lift', 'aerial lift'],  # noqa: E731
                        lambda p: 1.0 / p[key], 'day', 'lift rental: one day per {%s} of work' % key,
                        {'avoid': r'forklift|lift station|lift gate|wheelchair|platform lift|elevator|drywall lift|panel lift'})


def stud_wall(rid, sides):
    return recipe(rid, '{stud} @ {spacing}" o.c., {layers} layer {board} {sides_word}', 'drywall', 'area',
                  r'\b\d{3}s\d{3}|(?:steel|metal|mtl|stl|cfs|\d{2}\s*ga|\d{2}\s*mil|\d-\d/\d).*\bstuds?\b|\bstuds?\b.*(?:\d{2}\s*ga\b|\d{2}\s*mil\b|steel|metal|mtl)', [
        ('stud', ['metal stud', 'steel stud', 'drywall stud', 'stud 20 ga', 'stud 25 ga', 'cfs stud', 'stud'],
         lambda p: 12.0 / p['spacing'] * 1.1, 'lf',
         'studs at {spacing}" o.c. plus 10% at openings, corners and ends: 12 / {spacing} x 1.1 LF of stud per SF of wall',
         {'avoid': r'track|runner|wood|\bspf\b|\b2x\d|finder|anchor|clip|shear|weld|deflection|header|jamb|bridging|furring|'
                   r'\bhat\b|resilient|gun|driver|punch|sensor|\bch\b|c-h|shaft|wall ?stud ?sensor'}),
        ('track', ['metal track', 'steel track', 'stud track', 'track', 'runner', 'deep leg track'], lambda p: 2.0 / p['height'] * 1.05,
         'lf', 'top and bottom track: 2 LF per LF of wall / {height} ft wall height + 5% laps',
         {'avoid': r'\bstuds?\b(?!\s*track)|wood|ceiling grid|curtain|drapery|sliding|door|shower|pocket|light|led|j-?track|'
                   r'j-?trim|slotted|deflection|shaft|cross tee|main tee'}),
        ('board', ['gypsum board', 'gyp board', 'drywall', 'gwb', 'wallboard', 'type x gypsum', 'gypsum wallboard'],
         lambda p: p['sides'] * p['layers'] * W(p), 'sf', '{sides} side(s) x {layers} layer(s) + {waste}% waste',
         {'avoid': GWB_AVOID}),
        ('bscrew', BOARD_SCREW, lambda p: p['sides'] * p['layers'] * 1.0, 'ea',
         'board screws at 12" o.c. in the field, 8" at edges: about 1 per SF per layer per side',
         {'avoid': r'framing|pan head|wafer|tek|hex|wood|deck|lath|concrete|roofing'}),
        ('fscrew', FRAMING_SCREW, lambda p: 12.0 / p['spacing'] * 4.0 / p['height'] * 1.1, 'ea',
         '4 framing screws per stud (2 at each track) / {height} ft + 10%', {'avoid': r'drywall|bugle|deck|wood|lath|roofing|concrete'}),
        ('anchor', ['powder actuated fastener', 'powder actuated pin', 'paf pin', 'drive pin', 'concrete pin', 'track fastener'],
         lambda p: 1.0 / p['height'] * 1.05, 'ea', 'track fastened at 24" o.c. top and bottom: 1 per LF of wall / {height} ft',
         {'avoid': r'tool|gun|holster|load\b|loads\b'}),
        ('load', ['powder load', 'powder actuated load', 'power load'], lambda p: 1.0 / p['height'] * 1.05, 'ea',
         'one load per pin', {'avoid': r'tool|gun|charger|battery'}),
        ('mud', ['joint compound', 'all purpose joint compound', 'all purpose compound', 'lightweight joint compound',
                 'topping compound', 'drywall mud', 'setting compound'], lambda p: p['sides'] * 4.5 / p['mud_sf'], 'gal',
         'level 4 finish: one 4.5 gal box per {mud_sf} SF of face board, {sides} side(s)', {'avoid': MUD_AVOID}),
        ('tape', ['paper joint tape', 'joint tape', 'drywall tape', 'paper tape', 'mesh tape'], lambda p: p['sides'] * 0.38, 'lf',
         '370 LF of tape per 1,000 SF of face board, {sides} side(s)', {'avoid': TAPE_AVOID}),
        ('bead', ['corner bead', 'metal corner bead', 'paper faced corner bead', 'l-bead', 'j-bead'], 0.03, 'lf',
         'corner and end bead: about 3 LF per 100 SF of wall', {'avoid': r'tool|crimper|tile|stucco'}),
    ], {'spacing': P(16, 'Stud spacing', 'in o.c.', SPACING_READ), 'height': P(10, 'Wall height', 'ft', STUD_HEIGHT_READ),
        'sides': P(sides, 'Sides boarded', 'sides', SIDES_READ), 'layers': P(1, 'Layers per side', 'layers', LAYERS_READ),
        'waste': P(10, 'Board waste', '%', WASTE_READ), 'mud_sf': P(500, 'Joint compound', 'SF of board per 4.5 gal')})


def spray_foam(rid, label, detect, find, avoid, thick):
    return recipe(rid, label + ' {thickness}": {foam}', 'insulation', 'area', detect, [
        ('foam', find, lambda p: W(p), 'sf@thickness',
         '{thickness}" thick: SF x {thickness} board feet + {waste}% overspray and trim', {'avoid': avoid}),
        ('barrier', ['thermal barrier coating', 'ignition barrier coating', 'intumescent coating', 'fire barrier coating'],
         lambda p: 1.0 / p['coat_sf'], 'gal', 'thermal or ignition barrier where the foam stays exposed: 1 gal per {coat_sf} SF',
         {'avoid': r'firestop|sealant|steel|' + RENT}),
        ('masking', ['masking film', 'plastic sheeting', 'poly sheeting', 'masking paper'], 0.15, 'sf',
         'masking of windows, floors and framing: 0.15 SF per SF sprayed', {'avoid': r'vapor|underslab|10 mil|15 mil|tape'}),
        ('tape', ['masking tape', 'painters tape'], 0.2, 'lf', 'tape for masking: 0.2 LF per SF', {'avoid': r'duct|electrical|foil'}),
        ('ppe', ['disposable coverall', 'spray suit', 'respirator cartridge'], lambda p: 1.0 / p['sf_day'], 'ea',
         'one suit and set of cartridges per sprayer per day ({sf_day} SF)'),
        LIFT_DAY('sf_day'),
    ], {'thickness': P(thick, 'Foam thickness', 'in', THICK_READ), 'waste': P(10, 'Overspray and trim', '%', WASTE_READ),
        'coat_sf': P(75, 'Barrier coating coverage', 'SF per gal'), 'sf_day': P(2000, 'Sprayer output', 'SF per day')})


def adhered_roof(rid, label, detect, membrane_find, membrane_avoid, seam_parts):
    return recipe(rid, label + ': {membrane}', 'roofing', 'area', detect, [
        ('membrane', membrane_find, lambda p: W(p), 'sf', 'field sheet + laps and flashing turn-ups: + {waste}%',
         {'avoid': membrane_avoid}),
        ('adhesive', ['bonding adhesive', 'membrane bonding adhesive', 'membrane adhesive', 'contact adhesive'],
         lambda p: 1.0 / p['adh_sf'], 'gal', 'bonding adhesive on both surfaces: 1 gal per {adh_sf} SF of finished membrane',
         {'avoid': r'insulation adhesive|foam adhesive|low rise|tile|carpet|vinyl|wood|cove base|panel adhesive|' + RENT}),
        ('insul', ['polyiso roof insulation', 'polyiso insulation', 'polyiso', 'iso board', 'polyisocyanurate', 'roof insulation'],
         lambda p: p['layers'] * 1.05, 'sf', '{layers} layer(s) of flat board, staggered joints + 5%',
         {'avoid': r'tapered|cricket|cover ?board|fastener|plate|adhesive|wall|nail ?base|hd\b|high density'}),
        ('cover', ['cover board', 'gypsum cover board', 'hd polyiso cover board', 'high density cover board', 'recovery board'],
         1.05, 'sf', 'cover board over the insulation + 5%', {'avoid': r'fastener|plate|adhesive'}),
        ('screw', ['insulation fastener', 'roofing insulation screw', 'roof insulation fastener', '#14 roofing fastener',
                   'heavy duty roofing fastener'], lambda p: p['fpb'] / 32.0 * 1.05, 'ea',
         '{fpb} fasteners per 4x8 board through all layers (field rate) + 5%',
         {'avoid': r'plate|deck screw|drywall|wood|siding|concrete|metal roof|' + RENT}),
        ('plate', ['insulation plate', '3 in insulation plate', 'stress plate', 'insulation washer'],
         lambda p: p['fpb'] / 32.0 * 1.05, 'ea', 'one plate per fastener', {'avoid': r'seam plate|barbed|clevis|wall plate|cover plate|switch'}),
    ] + seam_parts + [
        ('bar', ['termination bar', 'term bar'], lambda p: p['flash_lf'] * 1.05, 'lf',
         'termination bar at walls and curbs: {flash_lf} LF per SF of roof + 5%', {'avoid': r'sealant|screw only'}),
        ('boot', ['pipe boot', 'pipe flashing', 'penetration boot', 'pipe seal'], 1.0 / 500.0, 'ea',
         'one prefabricated pipe boot per 500 SF of roof', {'avoid': r'lead|shingle|neoprene collar|vent cap'}),
        ('walk', ['walkway pad', 'walk pad', 'roof walkway'], 0.02, 'sf', 'walkway pads to equipment: 2% of the roof',
         {'avoid': r'adhesive|tape'}),
        ('cleaner', ['membrane cleaner', 'weathered membrane cleaner', 'seam cleaner'], 1.0 / 2000.0, 'gal',
         'membrane cleaner at seams and flashings: 1 gal per 2,000 SF'),
    ], {'layers': P(2, 'Insulation layers', 'layers', LAYERS_READ), 'fpb': P(8, 'Insulation fasteners', 'per 4x8 board'),
        'flash_lf': P(0.06, 'Walls, curbs and edges', 'LF per SF of roof'), 'adh_sf': P(60, 'Bonding adhesive', 'SF per gal'),
        'waste': P(10, 'Membrane laps and waste', '%', WASTE_READ)})


def door_hardware():
    return [
        ('hinge', ['ball bearing butt hinge', 'butt hinge', 'full mortise hinge', '4-1/2 x 4-1/2 hinge', 'hinge'],
         lambda p: p['hinges'], 'ea', '{hinges} hinges per leaf (4 over 7 ft 6 in tall)',
         {'avoid': r'continuous|cabinet|gate|piano|pin\b|strap|t-hinge|drywall|access panel|spring hinge'}),
        ('lock', ['cylindrical lockset', 'mortise lockset', 'lever lockset', 'storeroom lock', 'classroom lock', 'office lockset',
                  'passage set', 'privacy set', 'lockset'], 1, 'ea', 'one lockset or latchset per leaf',
         {'avoid': r'cylinder only|core only|key blank|exit|panic|deadbolt only|padlock|cabinet|mailbox|electric strike|'
                   r'strike plate|\brim\b|cam lock|lock box|lockbox'}),
        ('closer', ['door closer', 'surface closer', 'heavy duty closer', 'closer'], 1, 'ea', 'one surface closer per leaf',
         {'avoid': r'hold ?open only|arm only|bracket|drop plate|cover|spring hinge|screen door|storm door|gate'}),
        ('stop', ['wall stop', 'floor stop', 'door stop', 'overhead stop'], 1, 'ea', 'one stop per leaf',
         {'avoid': r'stopper|frame|casing|molding|stop bead|water ?stop|\bcap\b|glazing'}),
        ('silencer', ['door silencer', 'frame silencer', 'silencer', 'door mute'], 3, 'ea', '3 silencers in a single frame'),
        ('anchor', ['frame anchor', 'jamb anchor', 'stud anchor', 'masonry anchor', 'wall anchor'], 6, 'ea',
         '3 anchors per jamb', {'avoid': r'veneer|wedge|concrete anchor|sleeve anchor|drop[- ]in|chemical|epoxy|toggle|base anchor|plastic'}),
        ('base', ['base anchor', 'floor anchor', 'sill anchor', 'frame base clip'], 2, 'ea', 'one base anchor per jamb',
         {'avoid': r'post base|column'}),
        ('kick', ['kick plate', 'kickplate'], 1, 'ea', 'one kick plate on the push side', {'avoid': r'screw'}),
    ]


RECIPES = [
    # ── 04 masonry ───────────────────────────────────────────────────────────────────────────────────────────────────
    recipe('rh_cmu_wall', 'CMU wall {width}" with grout @ {spacing}" and joint reinforcing: {block}', 'masonry', 'area',
           r'\bcmu\b|concrete block|masonry unit|\bblock\b.*\d{1,2}\s*[x×]\s*8\s*[x×]\s*16|\d{1,2}\s*[x×]\s*8\s*[x×]\s*16', [
        ('block', ['concrete masonry unit', 'cmu block', 'cmu', 'concrete block', 'standard block'], lambda p: 1.125 * W(p), 'ea',
         '8x16 face: 1.125 blocks per SF + {waste}% breakage and cuts',
         {'avoid': r'mortar|grout|lintel|bond ?beam|\bcap\b|paver|retaining|glass block|adhesive|saw|blade|anchor|\btie\b|'
                   r'reinforc|sealer|cleaner|filler|splitter|cart|insert|ladder|truss|control joint'}),
        ('mortar', ['masonry cement', 'type s mortar', 'type n mortar', 'masonry mortar', 'mortar mix', 'mortar'],
         lambda p: 1.125 * W(p) / 30.0, 'ea', 'one bag of masonry cement per 30 blocks laid',
         {'avoid': r'grout|tile|thin ?set|repair|patch|concrete mix|color|pigment|mixer|stucco|refractory|net\b|board'}),
        ('sand', ['masonry sand', 'mortar sand', 'washed sand'], lambda p: 1.125 * W(p) / 30.0 * 0.15, 'ton',
         '3 CF of sand to a bag of cement: 0.15 ton per bag', {'avoid': r'play|blast|polymeric|bag|tube|paper|sanding|sander'}),
        ('grout', ['masonry grout', 'core fill grout', 'coarse grout', 'fine grout', 'grout ready mix', 'grout'],
         lambda p: 0.0325 * p['width'] * min(1.0, 8.0 / p['spacing']) / 27.0 * 1.1, 'cy',
         'grouted cells at {spacing}" o.c. in a {width}" wall: 0.0325 x {width} CF per SF fully grouted x 8 / {spacing} / 27 + 10%',
         {'avoid': r'tile|sanded|unsanded|epoxy grout|non[- ]?shrink|precision|caulk|sealer|anchor|float|haze|colorant|pump|bag holder|' + RENT}),
        ('rebar', ['rebar #5', '#5 rebar', 'reinforcing bar #5', 'rebar'], lambda p: 12.0 / p['spacing'] * 1.043 * 1.15, 'lb',
         'one #5 vertical at {spacing}" o.c.: 12 / {spacing} LF per SF x 1.043 lb/ft + 15% laps', {'prefer': r'#\s?5', 'avoid': REBAR_AVOID}),
        ('joint', ['ladder joint reinforcing', 'truss joint reinforcing', 'joint reinforcing', 'joint reinforcement', 'ladder wire',
                   'truss wire', 'horizontal joint reinforcing'], lambda p: 12.0 / p['joint_oc'] * 1.1, 'lf',
         'every other course ({joint_oc}" o.c.): 12 / {joint_oc} LF per SF + 10% laps',
         {'avoid': r'corner|\btee\b|\btie\b|anchor|veneer|rebar|prefab'}),
        ('cj', ['cmu control joint', 'rubber control joint', 'masonry control joint', 'control joint'], 0.04, 'lf',
         'control joints at 25 ft o.c.: 1 LF of joint per 25 SF of wall',
         {'avoid': r'sealant|caulk|backer|saw|blade|filler|concrete|slab|stucco|drywall|plaster|tool'}),
        ('sealant', SEALANT_FIND, 0.08 * bead(0.5, 0.375) * 1.1, 'cuin', 'both faces of each control joint, 1/2 x 3/8 bead + 10%',
         {'avoid': SEAL_AVOID}),
        ('cleaner', ['masonry cleaner', 'block cleaner', 'new masonry detergent'], 2.0 / 500.0, 'gal',
         'both faces washed down: 1 gal of cleaner concentrate per 500 SF of face', {'avoid': r'paver|sealer|brick paver'}),
        MIXER, SCAFFOLD,
    ], {'width': P(8, 'Block width', 'in', CMU_WIDTH_READ), 'spacing': P(32, 'Grouted cell and bar spacing', 'in o.c.', SPACING_READ),
        'joint_oc': P(16, 'Joint reinforcing spacing', 'in o.c.', (r'(?:joint reinf\w*|ladder|truss)[^@]{0,30}@\s*(\d{1,2})',)),
        'waste': P(5, 'Block breakage and cuts', '%', WASTE_READ), 'sf_day': P(300, 'Crew output', 'SF of wall per day')}),

    recipe('brick_veneer', 'Brick veneer: {brick}', 'masonry', 'area', r'face brick|modular brick|brick', [
        ('brick', ['face brick', 'modular brick', 'utility brick', 'brick'], lambda p: p['per_sf'] * 1.05, 'ea',
         '{per_sf} brick per SF + 5% breakage (sold by the thousand: M)',
         {'avoid': r'paver|fire ?brick|refractory|thin brick|\btie\b|anchor|mortar|cleaner|sealer|set\b|chisel|tong|jointer|'
                   r'hammer|vent|weep|ledge|mold|stamp'}),
        ('mortar', ['masonry cement', 'type n mortar', 'type s mortar', 'mortar mix', 'mortar'], lambda p: p['per_sf'] * 1.05 / 130.0, 'ea',
         'one bag of masonry cement per 130 modular brick', {'avoid': r'grout|tile|thin ?set|repair|patch|concrete mix|pigment|mixer|stucco|refractory|net\b'}),
        ('sand', ['masonry sand', 'mortar sand', 'washed sand'], lambda p: p['per_sf'] * 1.05 / 130.0 * 0.15, 'ton',
         '3 CF of sand to a bag: 0.15 ton per bag', {'avoid': r'play|blast|polymeric|bag|paper|sanding|sander'}),
        ('tie', ['adjustable veneer anchor', 'veneer tie', 'brick tie', 'corrugated tie', 'masonry tie', 'wall tie'],
         lambda p: 144.0 / (p['spacing'] * 24.0) * 1.05, 'ea',
         'ties at {spacing}" vertically x 24" horizontally: 144 / ({spacing} x 24) per SF + 5%',
         {'avoid': r'form|snap|rebar|wire tie|zip|cable|screw only'}),
        ('screw', ['veneer anchor screw', 'tie screw', 'hex washer head screw', 'self drilling screw'],
         lambda p: 144.0 / (p['spacing'] * 24.0) * 1.05, 'ea', 'one screw per tie', {'avoid': r'drywall|wood|deck|roofing|concrete'}),
        ('flash', ['through wall flashing', 'thru wall flashing', 'masonry flashing', 'flexible flashing'], lambda p: p['flash_lf'] * 1.1,
         'lf', 'through-wall flashing at the base and heads: {flash_lf} LF per SF + 10% laps and end dams',
         {'avoid': r'tape|primer|mastic|drip|roof|step|counter'}),
        ('bar', ['termination bar', 'term bar'], lambda p: p['flash_lf'], 'lf', 'termination bar along the flashing'),
        ('drip', ['stainless drip edge', 'masonry drip edge', 'drip edge'], lambda p: p['flash_lf'] * 1.05, 'lf',
         'drip edge under the flashing', {'avoid': r'roof|shingle|vinyl|aluminum gutter'}),
        ('weep', ['weep vent', 'cell vent', 'weep hole', 'weep'], lambda p: p['flash_lf'] / 2.0 * 1.05, 'ea',
         'weeps at 24" o.c. along the flashing'),
        ('net', ['mortar net', 'mortar dropping collector', 'cavity drainage mat', 'drainage mesh'], lambda p: p['flash_lf'], 'lf',
         'mortar collection mat along the flashing'),
        ('cleaner', ['masonry cleaner', 'brick cleaner', 'new masonry detergent'], 1.0 / 400.0, 'gal',
         'one gal of cleaner concentrate per 400 SF of face'),
        ('sealant', SEALANT_FIND, 0.1 * bead(0.5, 0.375) * 1.1, 'cuin',
         'sealant at openings and control joints: 0.1 LF per SF, 1/2 x 3/8 bead', {'avoid': SEAL_AVOID}),
        MIXER, SCAFFOLD,
    ], {'per_sf': P(6.75, 'Modular brick', 'per SF'), 'spacing': P(16, 'Tie spacing (vertical)', 'in o.c.', SPACING_READ),
        'flash_lf': P(0.1, 'Flashing at base and heads', 'LF per SF of wall'), 'sf_day': P(200, 'Crew output', 'SF of wall per day')}),

    recipe('rh_cmu_grout_cell', 'Grouted CMU cell {width}" with #5 bar: {grout}', 'masonry', 'linear',
           r'masonry grout|core fill|coarse grout|fine grout|grout', [
        ('grout', ['masonry grout', 'core fill grout', 'coarse grout', 'fine grout', 'grout ready mix', 'grout'],
         lambda p: 0.0325 * p['width'] * 8.0 / 12.0 / 27.0 * 1.15, 'cy',
         'one cell of a {width}" block: 0.0325 x {width} x 8/12 CF per LF of height / 27 + 15% into webs',
         {'avoid': r'tile|sanded|unsanded|epoxy grout|non[- ]?shrink|precision|caulk|sealer|anchor|float|haze|colorant|pump|bag holder|' + RENT}),
        ('rebar', ['rebar #5', '#5 rebar', 'reinforcing bar #5', 'rebar'], 1.043 * 1.15, 'lb',
         'one #5 bar per cell: 1.043 lb/ft + 15% laps', {'prefer': r'#\s?5', 'avoid': REBAR_AVOID}),
        ('positioner', ['rebar positioner', 'bar positioner', 'rebar centering clip', 'masonry bar positioner'], 1.0 / 8.0, 'ea',
         'bar positioners every 8 ft of height'),
        ('pump', ['grout pump rental', 'grout pump'], lambda p: 1.0 / p['lf_day'], 'day',
         'grout pump: one day per {lf_day} LF of cell'),
    ], {'width': P(8, 'Block width', 'in', CMU_WIDTH_READ), 'lf_day': P(400, 'Cells grouted', 'LF per day')}),

    recipe('rh_masonry_lintel', 'Masonry lintel {width} ft opening: {lintel}', 'masonry', 'count',
           r'lintel|loose angle|steel angle', [
        ('lintel', ['steel angle lintel', 'loose lintel', 'precast lintel', 'lintel', 'steel angle', 'galvanized angle'],
         lambda p: p['width'] + 2.0 * p['bearing'] / 12.0, 'lf', 'opening {width} ft + {bearing}" bearing each end',
         {'avoid': r'clip|bracket|aluminum|drywall|corner bead|ceiling|wall angle|shelf|block|flashing|wood|header hanger'}),
        ('flash', ['through wall flashing', 'thru wall flashing', 'masonry flashing', 'flexible flashing'], lambda p: p['width'] + 2.0,
         'lf', 'head flashing 12" past each end', {'avoid': r'tape|primer|mastic|drip|roof|step|counter'}),
        ('dam', ['end dam', 'flashing end dam', 'preformed end dam'], 2, 'ea', 'an end dam at each end'),
        ('weep', ['weep vent', 'cell vent', 'weep hole', 'weep'], lambda p: math.ceil(p['width'] / 2.0) + 1, 'ea', 'weeps at 24" o.c.'),
        ('drip', ['stainless drip edge', 'masonry drip edge', 'drip edge'], lambda p: p['width'] + 2.0, 'lf', 'drip edge under the flashing',
         {'avoid': r'roof|shingle|vinyl'}),
        ('primer', ['cold galvanizing compound', 'galvanizing spray', 'zinc rich primer', 'rust inhibitive primer'], 0.25, 'ea',
         'touch-up of cut ends and welds: a quarter can per lintel', {'avoid': r'gal\b|gallon|pail'}),
    ], {'width': P(4, 'Opening width', 'ft', OPENING_W_READ + (r"(\d{1,2})\s*(?:'|ft)\s*(?:opening|span)",)),
        'bearing': P(8, 'Bearing each end', 'in')}),

    recipe('rh_masonry_cj', 'Masonry control joint: {joint}', 'masonry', 'linear', r'control joint|expansion joint', [
        ('joint', ['rubber control joint', 'cmu control joint', 'masonry control joint', 'pvc control joint', 'control joint'],
         1.05, 'lf', 'one LF per LF of joint + 5% laps',
         {'avoid': r'sealant|caulk|backer|saw|blade|filler board|concrete|slab|stucco|drywall|plaster|tool|cover'}),
        ('rod', ['backer rod', 'closed cell backer rod', 'foam backer rod'], 2.1, 'lf', 'both faces of the joint + 5%'),
        ('sealant', SEALANT_FIND, 2.0 * bead(0.5, 0.375) * 1.1, 'cuin', 'both faces, 1/2 x 3/8 bead + 10%', {'avoid': SEAL_AVOID}),
        ('primer', ['sealant primer', 'joint primer', 'masonry primer'], 2.0 / 400.0, 'gal', 'primer at both faces: 1 gal per 400 LF',
         {'avoid': r'paint|drywall|pva|block filler|roof'}),
        ('sash', ['sash block', 'control joint block', 'half block'], 0.75 * 2.0 / 2.0, 'ea',
         'sash or half blocks each side of the joint: 0.75 per LF each side, half the courses', {'avoid': r'mortar|grout'}),
    ]),

    recipe('rh_cast_stone_sill', 'Cast stone sill: {sill}', 'masonry', 'linear', r'cast stone|precast sill|stone sill|limestone sill', [
        ('sill', ['cast stone sill', 'precast sill', 'limestone sill', 'stone sill', 'cast stone'], 1.03, 'lf', 'sill length + 3%',
         {'avoid': r'anchor|dowel|sealant|mortar|flashing|cleaner'}),
        ('mortar', ['type n mortar', 'type s mortar', 'masonry cement', 'mortar mix'], 0.1, 'ea', 'bedding mortar: a bag per 10 LF',
         {'avoid': r'grout|tile|thin ?set|repair|stucco'}),
        ('dowel', ['stainless dowel', 'stainless steel pin', 'stone anchor', 'dowel pin'], 0.5, 'ea', 'stainless dowels at each joint, 2 per 4 ft piece'),
        ('flash', ['through wall flashing', 'thru wall flashing', 'masonry flashing'], 1.1, 'lf', 'flashing under the sill + end dams',
         {'avoid': r'tape|primer|mastic|roof|step|counter'}),
        ('sealant', SEALANT_FIND, (0.25 + 2.0) * bead(0.375, 0.25) * 1.1, 'cuin',
         'head joints every 4 ft and both ends at the jambs', {'avoid': SEAL_AVOID}),
    ]),

    # ── 07 insulation and barriers ───────────────────────────────────────────────────────────────────────────────────
    recipe('rh_sound_batt', 'Sound batts in partition: {batt}', 'insulation', 'area',
           r'sound (?:attenuation|batt)|acoustic(?:al)? batt|safb|mineral wool batt|fiberglass batt|\bbatt', [
        ('batt', ['sound attenuation batt', 'acoustical batt', 'mineral wool batt', 'fiberglass batt', 'unfaced batt', 'batt insulation'],
         1.03, 'sf', 'friction fit between studs, cut around boxes: 3% waste',
         {'avoid': r'board|rigid|pipe|duct|wrap|ceiling tile|panel|sealant|attic|blown|loose|hanger|support|stapler'}),
        ('sealant', ['acoustical sealant', 'acoustic sealant', 'acoustic caulk', 'sound sealant'], lambda p: 4.0 / p['height'] * bead(0.25, 0.25) * 1.1,
         'cuin', 'a 1/4" bead at top and bottom track, both sides: 4 LF per LF of wall / {height} ft', {'avoid': r'gun|tool'}),
        ('pad', ['putty pad', 'acoustical putty pad', 'firestop putty pad', 'box pad'], 1.0 / 60.0, 'ea',
         'putty pads on outlet boxes: about one per 60 SF of wall'),
    ], {'height': P(10, 'Wall height', 'ft', HEIGHT_READ)}),

    recipe('rh_rigid_foundation', 'Foundation insulation {thickness}": {board}', 'insulation', 'area',
           r'\bxps\b|extruded polystyrene|\beps\b|expanded polystyrene|rigid insulation|foam board|foundation insulation|polyiso', [
        ('board', ['xps rigid insulation', 'extruded polystyrene', 'rigid foam board', 'rigid insulation', 'foam board', 'eps board'],
         1.05, 'sf', 'board + 5% cuts', {'avoid': r'adhesive|tape|fastener|plate|pipe|sealant|spray|can\b|roof|tapered|cover board'}),
        ('adhesive', ['foam board adhesive', 'foamboard adhesive', 'insulation adhesive', 'construction adhesive'], 1.0 / 48.0, 'ea',
         'one 28 oz tube per 1.5 boards (48 SF)', {'avoid': r'tile|vinyl|carpet|wood flooring|roof|' + RENT}),
        ('fastener', ['cap fastener', 'insulation fastener', 'plastic cap nail', 'insulation anchor', 'insulation washer'],
         5.0 / 32.0 * 1.05, 'ea', '5 per 4x8 board where the wall is above grade', {'avoid': r'roof|plate 3|stress plate'}),
        ('tape', ['seam tape', 'foam board tape', 'sheathing tape'], 0.375 * 1.05, 'lf', '4x8 joints: 12 LF per 32 SF board'),
        ('protect', ['insulation protection board', 'protection board', 'foundation coating'], 0.15, 'sf',
         'protection of the exposed strip above grade: 15% of the area'),
    ], {'thickness': P(2, 'Board thickness', 'in', THICK_READ)}),

    spray_foam('rh_spray_foam_closed', 'Closed cell spray foam', r'closed[- ]?cell|\bccsf\b|spray foam|spray polyurethane|\bspf\b',
               ['closed cell spray foam', 'closed cell foam', 'ccsf', 'spray polyurethane foam closed cell', 'spray foam insulation'],
               r'\bcans?\b|gun|cleaner|open[- ]?cell|sealant|window|door|gap|\d+\s*oz|nozzle|' + RENT, 2),
    spray_foam('rh_spray_foam_open', 'Open cell spray foam', r'open[- ]?cell|spray foam|spray polyurethane|\bspf\b',
               ['open cell spray foam', 'open cell foam', 'spray polyurethane foam open cell', 'spray foam insulation'],
               r'\bcans?\b|gun|cleaner|closed[- ]?cell|ccsf|sealant|window|door|gap|\d+\s*oz|nozzle|' + RENT, 5.5),

    recipe('rh_vapor_retarder_slab', 'Under-slab vapor retarder: {membrane}', 'waterproofing', 'area',
           r'vapor (?:retarder|barrier)|under[- ]?slab|\b1[05] mil\b|poly sheeting|visqueen', [
        ('membrane', ['15 mil vapor retarder', 'underslab vapor barrier', 'vapor retarder', 'vapor barrier', '10 mil poly', 'poly sheeting'],
         1.10, 'sf', '6" laps, turn-ups at walls and footings: + 10%', {'avoid': r'tape|mastic|boot|primer|wall|paint|coating|spray'}),
        ('tape', ['vapor barrier seam tape', 'seam tape', 'vapor retarder tape', 'poly tape'], lambda p: 1.0 / p['width'] * 1.1, 'lf',
         'one seam per {width} ft roll width + 10% end laps', {'avoid': r'drywall|masking|duct|electrical|joint tape'}),
        ('boot', ['pipe boot', 'penetration boot', 'vapor barrier boot'], 1.0 / 250.0, 'ea', 'one pipe boot per 250 SF of slab',
         {'avoid': r'roof|shingle|lead'}),
        ('mastic', ['vapor barrier mastic', 'termination mastic', 'butyl tape', 'double sided tape'], 0.1, 'lf',
         'sealed to the walls and footings at the perimeter: 0.1 LF per SF'),
    ], {'width': P(12, 'Roll width', 'ft', WIDTH_FT_READ)}),

    recipe('rh_weather_barrier', 'Weather barrier: {wrap}', 'waterproofing', 'area',
           r'house ?wrap|building wrap|weather barrier|weather[- ]resistive|\bwrb\b|building paper', [
        ('wrap', ['building wrap', 'house wrap', 'weather resistive barrier', 'weather barrier', 'building paper'], 1.12, 'sf',
         '6" horizontal and 12" vertical laps + waste at openings: + 12%', {'avoid': r'tape|cap|staple|flashing|primer|fluid|spray'}),
        ('cap', ['cap nail', 'plastic cap nail', 'cap staple', 'button cap fastener'], 0.75, 'ea',
         'cap fasteners 12 to 18" o.c. on the studs: about 0.75 per SF', {'avoid': r'roof|insulation plate'}),
        ('tape', ['house wrap tape', 'building wrap tape', 'seam tape', 'sheathing tape'], 0.15, 'lf', 'seams taped: 0.15 LF per SF',
         {'avoid': r'drywall|masking|duct|electrical|joint tape|flashing'}),
        ('flash', ['flashing tape', 'window flashing tape', 'self adhered flashing', 'butyl flashing tape'], 0.05, 'lf',
         'openings and penetrations lapped in: 0.05 LF per SF', {'avoid': r'roof|metal|drip|coil'}),
    ]),

    recipe('rh_dampproofing', 'Foundation dampproofing {coats} coat: {coating}', 'waterproofing', 'area',
           r'dampproof|damp proof|asphalt emulsion|foundation coating|bituminous coating', [
        ('coating', ['asphalt emulsion dampproofing', 'dampproofing', 'foundation coating', 'asphalt emulsion', 'bituminous coating'],
         lambda p: p['coats'] / p['gal_sf'] * 1.05, 'gal', '{coats} coat(s) at {gal_sf} SF per gal + 5%',
         {'avoid': r'tack|roof|driveway|sealer|primer|' + RENT}),
        ('board', ['drainage board', 'drainage composite', 'dimple board', 'drainage mat'], 1.05, 'sf', 'drainage board over the coating + 5%',
         {'avoid': r'pin|termination|tape'}),
        ('pin', ['drainage board fastener', 'cap nail', 'insulation fastener', 'concrete nail'], 1.0 / 8.0, 'ea',
         'board pinned at the top: one per 8 SF', {'avoid': r'roof|siding'}),
        ('bar', ['termination bar', 'term bar', 'drainage board termination'], lambda p: 1.0 / p['height'], 'lf',
         'termination along the top edge: 1 LF per {height} ft of wall height'),
    ], {'coats': P(1, 'Coats', 'coats', COATS_READ), 'gal_sf': P(40, 'Coverage per coat', 'SF per gal'),
        'height': P(8, 'Wall height below grade', 'ft', HEIGHT_READ)}),

    recipe('rh_joint_sealant', 'Joint sealant {width}" x {depth}" with backer rod: {sealant}', 'waterproofing', 'linear',
           r'sealant|caulk', [
        ('sealant', SEALANT_FIND, lambda p: bead(p['width'], p['depth']) * W(p), 'cuin',
         '{width}" x {depth}" bead: width x depth x 12 cubic inches per LF + {waste}% (a 10.1 oz tube holds 18.2 cu in)',
         {'avoid': SEAL_AVOID}),
        ('rod', ['closed cell backer rod', 'backer rod', 'open cell backer rod', 'foam backer rod'], 1.05, 'lf', 'one LF per LF of joint + 5%'),
        ('primer', ['sealant primer', 'joint primer', 'caulk primer'], lambda p: p['width'] / 0.5 / 400.0, 'gal',
         'primer on both joint faces: 1 gal per 400 LF of 1/2" joint', {'avoid': r'paint|drywall|pva|block filler|roof'}),
        ('tape', ['masking tape', 'painters tape'], 2.1, 'lf', 'both edges masked + 5%', {'avoid': r'duct|electrical|foil'}),
        ('solvent', ['joint cleaning solvent', 'xylene', 'mineral spirits', 'sealant cleaner'], 1.0 / 1000.0, 'gal',
         'joint faces wiped: 1 gal per 1,000 LF'),
        LIFT_DAY('lf_day'),
    ], {'width': P(0.5, 'Joint width', 'in', ((r'\b1/4\s*(?:"|in)?\s*(?:x|wide|joint)', 0.25), (r'\b3/8\s*(?:"|in)?\s*(?:x|wide|joint)', 0.375),
                                              (r'\b1/2\s*(?:"|in)?\s*(?:x|wide|joint)', 0.5), (r'\b3/4\s*(?:"|in)?\s*(?:x|wide|joint)', 0.75),
                                              (r'\b1\s*(?:"|in)\s*(?:x|wide|joint)', 1.0))),
        'depth': P(0.25, 'Sealant depth', 'in'), 'waste': P(10, 'Waste', '%', WASTE_READ),
        'lf_day': P(300, 'Caulker output', 'LF per day')}),

    recipe('firestop_pen', 'Firestop penetration: {sealant}', 'waterproofing', 'count', r'firestop|fire ?stop', [
        ('sealant', ['firestop sealant', 'intumescent firestop sealant', 'intumescent sealant', 'firestop caulk', 'fire caulk', 'firestop'],
         lambda p: math.pi * (p['size'] + 0.5) * 0.5 * 0.625 * p['sides'] * 1.25, 'cuin',
         '1/2" annular gap around a {size}" penetration, 5/8" deep, {sides} side(s) + 25%',
         {'avoid': r'collar|wrap|putty pad|pillow|block|mortar|sleeve|label|spray|device|plug|board|safing|mineral wool|gun|tool'}),
        ('packing', ['mineral wool packing', 'mineral wool safing', 'safing insulation', 'mineral wool'],
         lambda p: math.pi * (p['size'] + 0.5) / 12.0 * p['sides'] * 1.1, 'lf',
         'mineral wool packed into the annular space behind the sealant, {sides} side(s)', {'avoid': r'pipe insulation|board|batt'}),
        ('collar', ['firestop collar', 'intumescent collar', 'intumescent wrap strip', 'wrap strip'], 1, 'ea',
         'collar or wrap strip on plastic pipe (bind only where the system calls for it)'),
        ('sleeve', ['firestop sleeve', 'pipe sleeve', 'penetration sleeve', 'sleeve'], 1, 'ea', 'a sleeve through the rated wall',
         {'avoid': r'cable|wire|shrink|bearing|anchor|shirt|heat'}),
        ('label', ['firestop label', 'penetration label', 'firestop identification label'], 1, 'ea', 'one label per penetration'),
    ], {'size': P(2, 'Penetration size', 'in', SIZE_READ), 'sides': P(2, 'Sides sealed', 'sides', SIDES_READ)}),

    recipe('rh_firestop_box', 'Firestopped outlet box: {pad}', 'waterproofing', 'count', r'putty pad|box pad|firestop putty', [
        ('pad', ['firestop putty pad', 'putty pad', 'intumescent putty pad', 'box pad'], 1, 'ea', 'one pad wrapped on each box in a rated wall'),
        ('sealant', ['firestop sealant', 'intumescent sealant', 'fire caulk'], 4.0 * bead(0.25, 0.25), 'cuin',
         'the cut in the board around the box: 4 LF of 1/4" bead', {'avoid': r'collar|wrap|pillow|sleeve|label|spray'}),
        ('label', ['firestop label', 'penetration label'], 0.1, 'ea', 'labeled per system at about one in ten'),
    ]),

    # ── 07 roofing ───────────────────────────────────────────────────────────────────────────────────────────────────
    adhered_roof('rh_tpo_adhered', 'Fully adhered TPO roof', r'\btpo\b|thermoplastic',
                 ['tpo membrane', 'tpo roofing membrane', '60 mil tpo', 'tpo'],
                 r'flashing|cover strip|tape|primer|adhesive|cleaner|walk|boot|corner|curb|t-joint|coated metal|termination|'
                 r'bonding|seam|probe|pipe seal|sealant|plate|fastener', [
        ('flash', ['tpo flashing', 'unsupported tpo flashing', 'reinforced tpo flashing', 'flashing membrane'],
         lambda p: p['flash_lf'] * 1.1, 'lf', 'base flashing at walls and curbs: {flash_lf} LF per SF of roof + 10%',
         {'avoid': r'metal|coping|drip|counter|cleaner|tape'}),
        ('tjoint', ['t-joint cover', 't joint patch', 'tpo t-joint'], 1.0 / 200.0, 'ea', 'T-joint covers where seams cross: one per 200 SF'),
        ('seal', ['cut edge sealant', 'lap sealant', 'edge sealant', 'water block'], 0.1 / 250.0, 'ea',
         'cut edges at 10 ft sheets (0.1 LF of seam per SF): one tube per 250 LF', {'avoid': r'gun|tool'}),
    ]),
    adhered_roof('rh_epdm_adhered', 'Fully adhered EPDM roof', r'\bepdm\b|rubber roof',
                 ['epdm membrane', 'epdm roofing membrane', '60 mil epdm', 'epdm', 'rubber roofing'],
                 r'flashing|cover strip|tape|primer|adhesive|cleaner|walk|boot|corner|curb|termination|bonding|seam|pipe seal|'
                 r'sealant|plate|fastener|uncured|gasket|pond liner', [
        ('seamtape', ['epdm seam tape', 'seam tape', 'splice tape'], 0.1 * 1.05, 'lf', '10 ft sheets: 0.1 LF of seam per SF + 5%',
         {'avoid': r'drywall|masking|duct|electrical|vapor'}),
        ('primer', ['seam primer', 'epdm primer', 'splice primer'], 0.1 / 250.0, 'gal', 'seam primer: 1 gal per 250 LF of 3" seam',
         {'avoid': r'paint|drywall|metal|asphalt'}),
        ('flash', ['uncured epdm flashing', 'epdm flashing', 'cured flashing', 'flashing membrane'], lambda p: p['flash_lf'] * 1.1, 'lf',
         'base flashing at walls and curbs: {flash_lf} LF per SF + 10%', {'avoid': r'metal|coping|drip|counter|cleaner'}),
        ('seal', ['lap sealant', 'epdm lap sealant', 'edge sealant'], 0.1 / 250.0, 'ea', 'lap sealant at tape ends and edges: one tube per 250 LF of seam',
         {'avoid': r'gun|tool'}),
    ]),

    recipe('rh_shingle_reroof', 'Tear-off and reroof, laminated shingles: {shingle}', 'roofing', 'area',
           r'shingle|architectural|laminated|dimensional', [
        ('shingle', ['laminated shingle', 'architectural shingle', 'dimensional shingle', 'asphalt shingle', 'shingle'], lambda p: W(p),
         'sf', '3 bundles per square (100 SF) + {waste}% starter cuts, hips and valleys',
         {'avoid': r'hip|ridge|starter|nail|underlayment|felt|vent|boot|cement|remover|siding|cedar shake|'
                   r'cap\b|ice|tear|dumpster'}),
        ('dumpster', ['roll off dumpster', 'dumpster', 'roll-off container', '30 yard dumpster', 'debris box'],
         lambda p: p['layers'] / 2500.0, 'ea', 'one 30 yd haul per 2,500 SF of tear-off per layer ({layers} layer(s))'),
        ('underlay', ['synthetic underlayment', 'roofing underlayment', 'roof underlayment', '#30 felt', 'roofing felt'], 1.10, 'sf',
         'synthetic underlayment, 4" laps: + 10%', {'avoid': r'ice|self[- ]adher|tile|floor|carpet|vinyl|laminate'}),
        ('ice', ['ice and water shield', 'ice and water barrier', 'self adhering underlayment', 'ice barrier'], lambda p: p['ice'] * 1.1,
         'sf', 'eaves, valleys and penetrations: {ice} SF per SF of roof + 10%'),
        ('drip', ['drip edge', 'aluminum drip edge', 'roof edge'], lambda p: p['edge_lf'] * 1.05, 'lf',
         'eaves and rakes: {edge_lf} LF per SF of roof + 5% laps', {'avoid': r'stainless masonry|brick'}),
        ('starter', ['starter strip shingle', 'starter shingle', 'starter strip'], lambda p: p['edge_lf'] * 1.05, 'lf',
         'starter at eaves and rakes'),
        ('cap', ['hip and ridge cap shingle', 'hip and ridge', 'ridge cap shingle', 'ridge cap'], lambda p: p['ridge_lf'] * 1.05, 'lf',
         'hips and ridges: {ridge_lf} LF per SF + 5%', {'avoid': r'vent|metal'}),
        ('vent', ['ridge vent', 'shingle over ridge vent', 'roll ridge vent'], lambda p: p['ridge_lf'] * 0.8, 'lf',
         'ridge vent along 80% of the ridges', {'avoid': r'soffit|box vent'}),
        ('nail', ['coil roofing nail', 'roofing nail', 'roofing coil nail'], 3.5, 'ea',
         '4 to 6 nails per shingle: 320 per square + 10%', {'avoid': r'cap nail|plastic cap|siding|framing|finish|brad'}),
        ('sheathing', ['osb roof sheathing', 'roof sheathing', 'plywood', 'osb'], lambda p: p['sheathing_pct'] / 100.0, 'sf',
         'rotten deck replaced: {sheathing_pct}% allowance', {'avoid': r'clip|h-clip|underlayment|subfloor|zip tape|radiant'}),
        ('boot', ['pipe boot', 'pipe flashing', 'plumbing vent boot'], 1.0 / 400.0, 'ea', 'one pipe boot per 400 SF'),
        ('cement', ['roofing cement', 'plastic roof cement', 'roof sealant'], 1.0 / 500.0, 'ea', 'one tube per 500 SF',
         {'avoid': r'gal\b|pail'}),
    ], {'layers': P(1, 'Layers torn off', 'layers', LAYERS_READ), 'waste': P(10, 'Shingle waste', '%', WASTE_READ),
        'ice': P(0.08, 'Self-adhering membrane per SF of roof', 'SF'), 'edge_lf': P(0.08, 'Eave and rake edge per SF of roof', 'LF'),
        'ridge_lf': P(0.05, 'Hip and ridge per SF of roof', 'LF'), 'sheathing_pct': P(5, 'Sheathing replaced', '%')}),

    recipe('rh_tapered_insulation', 'Tapered roof insulation, {thickness}" average: {taper}', 'roofing', 'area',
           r'tapered|cricket|taper\b', [
        ('taper', ['tapered polyiso', 'tapered insulation', 'tapered roof insulation', 'tapered iso'], 1.05, 'sf@thickness',
         'tapered panels at {thickness}" average thickness (SF x {thickness} board feet) + 5%',
         {'avoid': r'fastener|plate|adhesive|edge strip|layout|drawing'}),
        ('cricket', ['cricket', 'saddle', 'tapered cricket'], 0.03, 'sf@thickness', 'crickets behind curbs and between drains: 3% of the roof',
         {'avoid': r'fastener|plate|adhesive|chimney cap'}),
        ('cover', ['cover board', 'gypsum cover board', 'hd polyiso cover board', 'high density cover board'], 1.05, 'sf',
         'cover board over the taper + 5%', {'avoid': r'fastener|plate|adhesive'}),
        ('screw', ['insulation fastener', 'roofing insulation screw', 'roof insulation fastener', '#14 roofing fastener'],
         lambda p: p['fpb'] / 32.0 * 1.05, 'ea', '{fpb} fasteners per 4x8 board, length by the panel thickness',
         {'avoid': r'plate|deck screw|drywall|wood|siding|concrete|metal roof'}),
        ('plate', ['insulation plate', '3 in insulation plate', 'stress plate'], lambda p: p['fpb'] / 32.0 * 1.05, 'ea', 'one plate per fastener',
         {'avoid': r'seam plate|barbed|clevis|wall plate|cover plate'}),
        ('adhesive', ['low rise foam adhesive', 'insulation adhesive', 'foam adhesive'], 1.0 / 300.0, 'ea',
         'beads at 12" o.c. where the cover board is adhered: one unit per 300 SF', {'avoid': r'bonding|carpet|tile|vinyl'}),
        ('layout', ['tapered layout', 'tapered insulation layout', 'tapered shop drawing'], lambda p: 1.0 / p['roof_sf'], 'ea',
         'one tapered layout per roof of {roof_sf} SF'),
    ], {'thickness': P(2.5, 'Average tapered thickness', 'in', THICK_READ), 'fpb': P(8, 'Fasteners', 'per 4x8 board'),
        'roof_sf': P(10000, 'Roof area', 'SF')}),

    # ── 08 openings ──────────────────────────────────────────────────────────────────────────────────────────────────
    recipe('rh_hm_opening', 'Hollow metal opening {width}0{height}0: {door} in {frame}', 'doors', 'count',
           r'hollow metal door|\bhm door|steel door|flush steel|\bhmd\b|insulated steel door', [
        ('door', ['hollow metal door', 'hm door', 'steel door', 'flush steel door', 'insulated steel door'], 1, 'ea', 'one leaf',
         {'avoid': DOOR_PART_AVOID + r'|wood|aluminum|storefront|glass door|bifold|shower|cabinet'}),
        ('frame', ['hollow metal frame', 'hm frame', 'knock down frame', 'welded frame', 'steel door frame'], 1, 'ea', 'one single frame',
         {'avoid': r'anchor|silencer|grout|closer|stop|wood|aluminum|storefront|window|relite|borrowed|sidelite|pair|\b[5-8]0[6-9]0\b',
          'like_primary': True}),
    ] + door_hardware(), {'hinges': P(3, 'Hinges per leaf', 'ea', ((r'\b4 hinges|\b2 pair', 4), (r'\b3 hinges|1-1/2 pair|1\.5 pair', 3))),
                          'width': P(3, 'Door width', 'ft', OPENING_W_READ), 'height': P(7, 'Door height', 'ft', OPENING_H_READ)}),

    recipe('rh_wood_door_opening', 'Wood door in hollow metal frame {width}0{height}0: {door}', 'doors', 'count',
           r'solid core|\bscwd\b|\bsc wood|wood door|flush wood|birch door|oak door|maple door|veneer door', [
        ('door', ['solid core wood door', 'scwd', 'flush wood door', 'wood door', 'birch door', 'oak door', 'veneer door'], 1, 'ea', 'one leaf',
         {'avoid': DOOR_PART_AVOID + r'|hollow metal|\bhm\b|steel|prehung|bifold|bypass|closet|cabinet|screen|storm|barn'}),
        ('frame', ['hollow metal frame', 'hm frame', 'knock down frame', 'welded frame', 'steel door frame'], 1, 'ea', 'one single frame',
         {'avoid': r'anchor|silencer|grout|closer|stop|aluminum|storefront|window|relite|borrowed|sidelite|pair|\b[5-8]0[6-9]0\b'}),
    ] + door_hardware(), {'hinges': P(3, 'Hinges per leaf', 'ea', ((r'\b4 hinges|\b2 pair', 4), (r'\b3 hinges|1-1/2 pair|1\.5 pair', 3))),
                          'width': P(3, 'Door width', 'ft', OPENING_W_READ), 'height': P(7, 'Door height', 'ft', OPENING_H_READ)}),

    recipe('rh_storefront_entrance', 'Aluminum entrance door with hardware: {door}', 'glazing', 'count',
           r'entrance door|storefront door|(?:narrow|medium|wide) stile|aluminum door', [
        ('door', ['aluminum entrance door', 'storefront door', 'medium stile door', 'narrow stile door', 'wide stile door', 'aluminum door'],
         1, 'ea', 'one glazed leaf', {'avoid': DOOR_PART_AVOID + r'|storm|screen|patio|sliding|shower|garage'}),
        ('hinge', ['continuous hinge', 'continuous gear hinge', 'offset pivot set', 'pivot set'], 1, 'ea', 'one continuous hinge or pivot set',
         {'avoid': r'butt|cabinet|piano'}),
        ('exit', ['rim exit device', 'exit device', 'panic device', 'panic bar', 'concealed vertical rod exit'], 1, 'ea', 'one exit device',
         {'avoid': r'trim only|dogging|cylinder|alarm|sign|light'}),
        ('closer', ['door closer', 'surface closer', 'overhead concealed closer', 'heavy duty closer'], 1, 'ea', 'one closer',
         {'avoid': r'hold ?open only|arm only|bracket|drop plate|screen door|storm door|gate'}),
        ('pull', ['offset door pull', 'door pull', 'pull handle', 'push pull set', 'ladder pull'], 1, 'ea', 'one pull on the pull side',
         {'avoid': r'cabinet|drawer|station|fire alarm'}),
        ('cylinder', ['mortise cylinder', 'rim cylinder', 'key cylinder'], 1, 'ea', 'one cylinder at the exit device',
         {'avoid': r'hydraulic|propane|gas|oxygen|lockset'}),
        ('threshold', ['saddle threshold', 'aluminum threshold', 'ada threshold', 'threshold'], 1, 'ea', 'one threshold',
         {'avoid': r'marble|tile|transition|carpet|wood'}),
        ('sweep', ['door sweep', 'door bottom', 'weatherstrip', 'brush sweep'], 1, 'ea', 'one sweep and weatherstrip set'),
    ]),

    recipe('rh_storefront_lf', 'Storefront {height} ft high, mullions @ {width} ft: {frame}', 'glazing', 'linear',
           r'storefront|curtain ?wall|thermally broken|aluminum framing|glazing system', [
        ('frame', ['storefront framing', 'storefront frame', 'aluminum storefront', 'thermally broken storefront', 'storefront mullion',
                   'storefront system'], lambda p: (2.0 + p['height'] / p['width']) * 1.05, 'lf',
         'head and sill (2 LF) + a mullion every {width} ft ({height} / {width} LF) per LF of run + 5%',
         {'avoid': r'door|glass|gasket|sealant|anchor|block|flashing|sill pan|hardware|closer|entrance'}),
        ('glass', ['insulated glass unit', 'igu', 'insulating glass', 'low-e insulated glass', 'tempered insulated glass'],
         lambda p: p['height'] * 1.03, 'sf', '{height} SF of glass per LF of run + 3% for breakage',
         {'avoid': r'block|mirror|door|fiberglass|cleaner|tape|safety glasses|film|shelf|tabletop'}),
        ('gasket', ['glazing gasket', 'glazing wedge', 'glazing spline', 'wedge gasket'],
         lambda p: 2.0 * (p['width'] + p['height']) / p['width'] * 2.0 * 1.05, 'lf', 'around each lite, inside and outside + 5%'),
        ('block', ['setting block', 'glazing setting block', 'side block'], lambda p: 2.0 / p['width'], 'ea', 'two setting blocks per lite'),
        ('sill', ['storefront sill flashing', 'sill flashing', 'sill pan', 'subsill'], 1.05, 'lf', 'sill flashing or subsill along the run + 5%',
         {'avoid': r'tape|window'}),
        ('sealant', SEALANT_FIND, 4.0 * bead(0.5, 0.375) * 1.1, 'cuin', 'perimeter at head and sill, inside and outside: 4 LF per LF of run',
         {'avoid': SEAL_AVOID}),
        ('rod', ['backer rod', 'closed cell backer rod'], 4.2, 'lf', 'behind the perimeter sealant'),
        ('anchor', ['concrete anchor screw', 'masonry screw', 'frame anchor screw', 'concrete screw'], 1.1, 'ea',
         'head and sill anchored at 24" o.c.: 1 per LF + 10%', {'avoid': r'drywall|veneer|wall anchor|plastic'}),
        ('shim', ['horseshoe shim', 'plastic shim', 'shim'], 1.1, 'ea', 'one shim at each anchor', {'avoid': r'wood flooring|door'}),
    ], {'height': P(10, 'Storefront height', 'ft', HEIGHT_READ), 'width': P(5, 'Mullion spacing', 'ft', WIDTH_FT_READ)}),

    recipe('rh_window_sf', 'Window by the SF ({width} x {height} ft units): {window}', 'windows', 'area', r'window', [
        ('window', ['aluminum window', 'vinyl window', 'fiberglass window', 'fixed window', 'window unit', 'window'], 1.0, 'sf',
         'window area as measured',
         {'avoid': r'film|blind|shade|screen only|sill|stool|tape|flashing|well|cleaner|glazing|treatment|\bac\b|air conditioner|'
                   r'cover|lock|crank|operator|balance|cleaning|wash'}),
        ('tape', ['window flashing tape', 'flashing tape', 'self adhered flashing', 'butyl flashing tape'],
         lambda p: 2.0 * (p['width'] + p['height']) / (p['width'] * p['height']) * 1.1, 'lf',
         'perimeter of a {width} x {height} ft unit per SF of window + 10% laps', {'avoid': r'roof|metal|drip|coil'}),
        ('pan', ['sill pan', 'window sill pan', 'sill flashing'], lambda p: 1.0 / p['height'] * 1.1, 'lf', 'sill pan across the width',
         {'avoid': r'tape|storefront'}),
        ('sealant', SEALANT_FIND, lambda p: 2.0 * (p['width'] + p['height']) / (p['width'] * p['height']) * 2.0 * bead(0.5, 0.375) * 1.1,
         'cuin', 'perimeter inside and outside, 1/2 x 3/8 bead + 10%', {'avoid': SEAL_AVOID}),
        ('rod', ['backer rod', 'closed cell backer rod'], lambda p: 2.0 * (p['width'] + p['height']) / (p['width'] * p['height']) * 2.0 * 1.05,
         'lf', 'behind the perimeter sealant, inside and outside'),
        ('foam', ['window and door foam', 'low expansion foam', 'minimal expanding foam'], lambda p: 2.0 * (p['width'] + p['height']) / (p['width'] * p['height']) / 60.0,
         'ea', 'one can per 60 LF of perimeter', {'avoid': r'gun cleaner|spray foam insulation|closed cell|open cell'}),
        ('shim', ['plastic shim', 'composite shim', 'horseshoe shim', 'shim'], lambda p: 2.0 * (p['width'] + p['height']) / (p['width'] * p['height']) / 1.5,
         'ea', 'shims every 18" around the frame'),
        ('screw', ['window installation screw', 'frame screw', 'concrete anchor screw', 'pan head screw'],
         lambda p: 2.0 * (p['width'] + p['height']) / (p['width'] * p['height']) / 1.33, 'ea', 'install screws at 16" o.c. around the frame',
         {'avoid': r'drywall|deck|roofing|wood screw'}),
    ], {'width': P(3, 'Unit width', 'ft', WIDTH_FT_READ), 'height': P(4, 'Unit height', 'ft', HEIGHT_READ)}),

    recipe('rh_interior_glazing', 'Interior glazing {lite_sf} SF lites: {glass}', 'glazing', 'area',
           r'tempered glass|laminated glass|safety glass|fire[- ]rated glass|wired glass|ceramic glass|\bglass\b', [
        ('glass', ['clear tempered glass', 'tempered glass', 'laminated glass', 'safety glass', 'fire rated glass', 'glass'], 1.05, 'sf',
         'glass + 5% for breakage',
         {'avoid': r'block|mirror|door|fiberglass|cleaner|insulated|igu|safety glasses|film|shelf|tabletop|frosting|board|wool'}),
        ('block', ['setting block', 'glazing setting block'], lambda p: 2.0 / p['lite_sf'], 'ea', 'two setting blocks per {lite_sf} SF lite'),
        ('tape', ['glazing tape', 'glazing gasket', 'vinyl glazing bead', 'wedge gasket'], lambda p: 2.0 * 4.0 * SQRT(p['lite_sf']) / p['lite_sf'] * 1.1,
         'lf', 'both faces around each lite (about 4 x the square root of {lite_sf} LF) + 10%', {'avoid': r'masking|duct|electrical'}),
        ('sealant', ['glazing silicone', 'silicone sealant', 'glazing sealant'], lambda p: 4.0 * SQRT(p['lite_sf']) / p['lite_sf'] * bead(0.25, 0.25) * 1.1,
         'cuin', 'a cap bead on one face around each lite', {'avoid': SEAL_AVOID}),
        ('stop', ['glazing stop', 'glazing bead', 'snap-in glazing stop'], lambda p: 4.0 * SQRT(p['lite_sf']) / p['lite_sf'] * 1.05, 'lf',
         'loose stops on one face around each lite', {'avoid': r'door stop|wall stop|floor stop'}),
    ], {'lite_sf': P(20, 'Lite size', 'SF')}),

    # ── 09 finishes ──────────────────────────────────────────────────────────────────────────────────────────────────
    stud_wall('rh_stud_wall_both', 2),
    stud_wall('rh_stud_wall_one', 1),

    recipe('rh_furring_wall', 'Furred wall, {furring} @ {spacing}" o.c., {layers} layer {board}', 'drywall', 'area',
           r'furring|hat channel|hat track|z[- ]?furring|z[- ]?channel', [
        ('furring', ['hat channel', 'furring channel', '7/8 furring channel', 'drywall furring channel', 'z furring', 'hat track'],
         lambda p: 12.0 / p['spacing'] * 1.05, 'lf', 'channels at {spacing}" o.c.: 12 / {spacing} LF per SF + 5% laps',
         {'avoid': r'resilient|rc-1|carrying|cold rolled|clip|wood|1x\d'}),
        ('fastener', ['concrete screw', 'masonry screw', 'powder actuated fastener', 'drive pin', 'hammer drive anchor'],
         lambda p: 12.0 / p['spacing'] / 2.0 * 1.05, 'ea', 'one fastener every 24" along each channel', {'avoid': r'tool|gun|drywall|wood'}),
        ('board', ['gypsum board', 'gyp board', 'drywall', 'gwb', 'moisture resistant gypsum', 'type x gypsum'], lambda p: p['layers'] * W(p), 'sf',
         '{layers} layer(s), one side + {waste}% waste', {'avoid': GWB_AVOID}),
        ('bscrew', BOARD_SCREW, lambda p: p['layers'] * 1.0, 'ea', 'about 1 board screw per SF per layer',
         {'avoid': r'framing|pan head|wafer|tek|hex|wood|deck|lath|concrete|roofing'}),
        ('mud', ['joint compound', 'all purpose joint compound', 'lightweight joint compound', 'topping compound', 'drywall mud'],
         lambda p: 4.5 / p['mud_sf'], 'gal', 'one 4.5 gal box per {mud_sf} SF of face board', {'avoid': MUD_AVOID}),
        ('tape', ['paper joint tape', 'joint tape', 'drywall tape', 'paper tape'], 0.38, 'lf', '370 LF per 1,000 SF of face board',
         {'avoid': TAPE_AVOID}),
        ('bead', ['j-bead', 'l-bead', 'corner bead', 'j trim'], 0.04, 'lf', 'J or L bead at ends and at the ceiling: 4 LF per 100 SF',
         {'avoid': r'tool|crimper|tile|stucco'}),
    ], {'spacing': P(16, 'Furring spacing', 'in o.c.', SPACING_READ), 'layers': P(1, 'Layers', 'layers', LAYERS_READ),
        'waste': P(10, 'Board waste', '%', WASTE_READ), 'mud_sf': P(500, 'Joint compound', 'SF of board per 4.5 gal')}),

    recipe('rh_shaft_wall_sf', 'Shaft wall by the SF, CH studs @ {spacing}", {layers} layers: {liner}', 'drywall', 'area',
           r'shaft ?liner|shaft ?wall|coreboard|liner panel|\bc-?h stud', [
        ('liner', ['shaft liner panel', 'shaftliner', 'shaft liner', '1 in liner panel', 'coreboard'], 1.10, 'sf', 'one layer of 1" liner + 10%',
         {'avoid': r'screw|track|stud|tape|mud'}),
        ('stud', ['ch stud', 'c-h stud', 'cht stud', 'shaft wall stud', 'i stud'], lambda p: 12.0 / p['spacing'] * 1.1, 'lf',
         'CH studs at {spacing}" o.c. + 10%', {'avoid': r'track|j-?track|e-?stud'}),
        ('track', ['j track', 'j-track', 'jamb track', 'shaft wall track', 'j runner'], lambda p: 2.0 / p['height'] * 1.05, 'lf',
         'J track top and bottom: 2 / {height} LF per SF + 5%', {'avoid': r'j trim|j-bead|j bead|ceiling|curtain'}),
        ('estud', ['e stud', 'e-stud', 'shaft wall end stud'], lambda p: 0.2 / p['height'], 'lf', 'E studs at ends and openings: 0.2 LF per SF / {height}'),
        ('board', ['type x gypsum', 'gypsum board', 'drywall', 'gwb', 'gyp board'], lambda p: p['layers'] * W(p), 'sf',
         '{layers} face layer(s), corridor side + {waste}%', {'avoid': GWB_AVOID}),
        ('bscrew', BOARD_SCREW, lambda p: p['layers'] * 1.2, 'ea', 'about 1.2 screws per SF per layer (longer for the second)',
         {'avoid': r'framing|pan head|wafer|tek|hex|wood|deck|lath|concrete|roofing'}),
        ('anchor', ['powder actuated fastener', 'drive pin', 'concrete pin', 'concrete screw'], lambda p: 1.0 / p['height'] * 1.05, 'ea',
         'J track fastened at 24" o.c. top and bottom', {'avoid': r'tool|gun|load'}),
        ('fire', ['firestop sealant', 'fire rated sealant', 'intumescent sealant', 'acoustical sealant'],
         lambda p: 2.0 / p['height'] * bead(0.5, 0.5) * 1.1, 'cuin', 'perimeter joints top and bottom, 1/2 x 1/2',
         {'avoid': r'collar|wrap|pillow|sleeve|label|spray|putty'}),
        ('mud', ['joint compound', 'all purpose joint compound', 'lightweight joint compound', 'drywall mud'], lambda p: 4.5 / p['mud_sf'], 'gal',
         'face side finished: one 4.5 gal box per {mud_sf} SF', {'avoid': MUD_AVOID}),
        ('tape', ['paper joint tape', 'joint tape', 'drywall tape'], 0.38, 'lf', '370 LF per 1,000 SF', {'avoid': TAPE_AVOID}),
    ], {'spacing': P(24, 'CH stud spacing', 'in o.c.', SPACING_READ), 'layers': P(2, 'Face layers', 'layers', LAYERS_READ),
        'height': P(12, 'Wall height', 'ft', HEIGHT_READ), 'waste': P(10, 'Board waste', '%', WASTE_READ),
        'mud_sf': P(500, 'Joint compound', 'SF of board per 4.5 gal')}),

    recipe('rh_gyp_ceiling_grid', 'Drywall ceiling on suspension grid: {board}', 'drywall', 'area',
           r'drywall (?:grid|suspension|main|ceiling)|\bdw (?:grid|main)|drywall furring system|gypsum ceiling', [
        ('board', ['ceiling board', 'sag resistant gypsum', 'gypsum board', 'drywall', 'gwb', 'type x gypsum'], lambda p: W(p), 'sf',
         'one layer + {waste}% waste', {'avoid': GWB_AVOID}),
        ('main', ['drywall grid main tee', 'drywall main tee', 'drywall suspension main', 'drywall main beam'], 0.25 * 1.05, 'lf',
         'mains at 4 ft o.c.: 0.25 LF per SF + 5%', {'prefer': r'drywall', 'avoid': r'cross|wall angle|15/16|9/16'}),
        ('cross', ['drywall cross tee', 'drywall grid cross tee', 'drywall cross'], 0.75 * 1.05, 'lf',
         '4 ft cross tees at 16" o.c.: 0.75 LF per SF + 5%', {'prefer': r'drywall', 'avoid': r'main|wall angle|15/16|9/16'}),
        ('angle', ['drywall wall angle', 'drywall grid track', 'wall angle', 'perimeter channel'], lambda p: p['perim'] * 1.05, 'lf',
         'perimeter: {perim} LF per SF + 5%', {'avoid': r'stud|main|cross|hanger'}),
        ('wire', ['12 ga hanger wire', 'hanger wire', 'ceiling wire'], lambda p: (p['drop'] + 1.0) / 16.0 * 1.05, 'lf',
         'hangers at 4 x 4 ft: ({drop} ft drop + 1 ft of ties) / 16 SF', {'avoid': r'rebar|electrical|thhn|baling|tie wire'}),
        ('anchor', ['ceiling anchor', 'wire anchor', 'eye pin', 'ceiling clip', 'powder actuated ceiling clip'], 1.0 / 16.0 * 1.05, 'ea',
         'one anchor per hanger'),
        ('bscrew', BOARD_SCREW, 1.2, 'ea', 'screws at 12" o.c. on ceilings: 1.2 per SF',
         {'avoid': r'framing|pan head|wafer|tek|hex|wood|deck|lath|concrete|roofing'}),
        ('mud', ['joint compound', 'all purpose joint compound', 'lightweight joint compound', 'drywall mud'], lambda p: 4.5 / p['mud_sf'], 'gal',
         'one 4.5 gal box per {mud_sf} SF of ceiling', {'avoid': MUD_AVOID}),
        ('tape', ['paper joint tape', 'joint tape', 'drywall tape'], 0.38, 'lf', '370 LF per 1,000 SF', {'avoid': TAPE_AVOID}),
        ('trim', ['l-bead', 'l bead', 'j-bead', 'reveal trim', 'corner bead'], lambda p: p['perim'] * 1.05, 'lf', 'L bead at the walls',
         {'avoid': r'tool|tile|stucco'}),
        LIFT_DAY('sf_day'),
    ], {'drop': P(2, 'Hanger drop', 'ft'), 'perim': P(0.15, 'Wall perimeter per SF of ceiling', 'LF'),
        'waste': P(10, 'Board waste', '%', WASTE_READ), 'mud_sf': P(400, 'Joint compound', 'SF of ceiling per 4.5 gal'),
        'sf_day': P(800, 'Crew output', 'SF of ceiling per day')}),

    recipe('rh_act_seismic', 'Acoustical ceiling, seismic: {tile}', 'acoustical ceiling', 'area',
           r'acoustical|ceiling (?:tile|panel)|\bact\b|lay[- ]?in|mineral fiber', [
        ('tile', ['acoustical ceiling tile', 'ceiling tile', 'act', 'lay-in tile', 'mineral fiber tile', 'acoustical panel'], 1.05, 'sf',
         'tile + 5% cuts at the border',
         {'avoid': r'grid|tee|angle|wire|clip|adhesive|cleaner|vinyl|carpet|porcelain|ceramic|floor|wall tile|backer|lvt|vct'}),
        ('main', ['main tee', 'main runner', 'main beam', '12 ft main'], 0.25 * 1.05, 'lf', 'mains at 4 ft o.c.: 0.25 LF per SF + 5%',
         {'avoid': r'drywall|cross'}),
        ('cross4', ["4' cross tee", '4 ft cross tee', 'cross tee 48'], 0.5 * 1.05, 'lf', '4 ft cross tees at 2 ft o.c.: 0.5 LF per SF + 5%',
         {'prefer': r"4'|48|4 ft", 'avoid': r"drywall|main|\b2'|24\"|2 ft"}),
        ('cross2', ["2' cross tee", '2 ft cross tee', 'cross tee 24'], lambda p: (0.25 if p['tile_sf'] <= 4 else 0.0) * 1.05, 'lf',
         '2 ft cross tees for 2x2 tile ({tile_sf} SF tiles): 0.25 LF per SF + 5%', {'prefer': r"2'|24|2 ft", 'avoid': r"drywall|main|\b4'|48\"|4 ft"}),
        ('angle', ['seismic wall molding', '2 in wall angle', 'wall angle', 'wall molding'], lambda p: p['perim'] * 1.05, 'lf',
         'wide seismic molding at the perimeter: {perim} LF per SF + 5%', {'prefer': r'2"|2 in|seismic', 'avoid': r'drywall'}),
        ('wire', ['12 ga hanger wire', 'hanger wire', 'ceiling wire'],
         lambda p: ((p['drop'] + 1.0) / 16.0 + 4.0 / 144.0 * (p['drop'] * 1.41 + 1.0)) * 1.05, 'lf',
         'hangers at 4 x 4 ft ({drop} ft drop + 1 ft) and 4 splay wires per 144 SF', {'avoid': r'rebar|electrical|thhn|baling|tie wire'}),
        ('anchor', ['ceiling anchor', 'wire anchor', 'eye pin', 'ceiling clip'], (1.0 / 16.0 + 4.0 / 144.0) * 1.05, 'ea',
         'one anchor per hanger and splay wire'),
        ('post', ['compression post', 'compression strut', 'seismic strut'], 1.0 / 144.0, 'ea', 'a compression post per 144 SF'),
        ('clip', ['seismic perimeter clip', 'beam end clip', 'perimeter clip', 'seismic clip'], lambda p: p['perim'] / 2.0, 'ea',
         'perimeter clips at the end of each tee (every 2 ft)'),
        ('bar', ['stabilizer bar', 'spacer bar'], lambda p: p['perim'] / 2.0, 'ea', 'stabilizer bars at the free ends'),
        LIFT_DAY('sf_day'),
    ], {'tile_sf': P(4, 'Tile size', 'SF per tile', ((r'\b2\s*[x×]\s*4\b|24\s*[x×]\s*48', 8), (r'\b2\s*[x×]\s*2\b|24\s*[x×]\s*24', 4))),
        'drop': P(2, 'Hanger drop', 'ft'), 'perim': P(0.2, 'Perimeter per SF of ceiling', 'LF'),
        'sf_day': P(1500, 'Crew output', 'SF of ceiling per day')}),

    recipe('rh_tile_floor_large', 'Large format tile floor: {tile}', 'flooring', 'area', r'porcelain|ceramic|quarry|floor tile|large format', [
        ('tile', ['porcelain floor tile', 'porcelain tile', 'large format tile', 'ceramic floor tile', 'floor tile', 'ceramic tile'],
         lambda p: W(p), 'sf', 'tile + {waste}% cuts and attic stock',
         {'avoid': r'grout|thin ?set|mortar|backer|board|trim|bullnose|cove|\bbase\b|wall tile|mosaic|ceiling|acoustical|vinyl|lvt|'
                   r'vct|carpet|rubber|spacer|clip|cutter|saw|edge|membrane|sealer|cleaner|stair|nosing|sink|countertop'}),
        ('thinset', ['large format tile mortar', 'medium bed mortar', 'modified thinset', 'thinset mortar', 'thin-set mortar', 'thinset'],
         lambda p: 1.0 / p['thinset_sf'] * 1.05, 'ea', 'one 50 lb bag per {thinset_sf} SF with back-buttering + 5%',
         {'avoid': r'trowel|mixer|grout|primer'}),
        ('grout', ['sanded grout', 'unsanded grout', 'tile grout', 'cementitious grout', 'epoxy grout', 'grout'],
         lambda p: 1.0 / p['grout_sf'], 'ea', 'one bag per {grout_sf} SF at 1/8" joints',
         {'avoid': r'masonry|core fill|non[- ]?shrink|ready ?mix|sealer|float|sponge|haze|caulk|colorant|bag holder|cy\b'}),
        ('membrane', ['crack isolation membrane', 'uncoupling membrane', 'anti-fracture membrane', 'crack isolation'], 1.05, 'sf',
         'crack isolation over the slab + 5%'),
        ('primer', ['tile primer', 'membrane primer', 'floor primer'], 1.0 / 300.0, 'gal', 'primer under the membrane: 1 gal per 300 SF',
         {'avoid': r'paint|drywall|metal'}),
        ('clip', ['tile leveling clip', 'leveling clip', 'leveling system clip'], 2.0, 'ea', 'leveling clips: about 2 per SF of large format'),
        ('joint', ['silicone sealant', 'tile sealant', 'urethane sealant', 'sanded caulk', 'tile caulk'], 0.1 * bead(0.25, 0.375) * 1.1, 'cuin',
         'movement joints at the perimeter and every 20 to 25 ft: 0.1 LF per SF', {'avoid': SEAL_AVOID}),
        ('edge', ['tile edge trim', 'tile transition strip', 'metal edge profile', 'reducer strip'], 0.02, 'lf',
         'edges and transitions: 2 LF per 100 SF', {'avoid': r'stair|carpet|wall'}),
        ('sealer', ['grout sealer', 'tile sealer', 'penetrating sealer'], 1.0 / 250.0, 'gal', 'grout sealed: 1 gal per 250 SF',
         {'avoid': r'concrete|asphalt|deck|masonry'}),
    ], {'waste': P(10, 'Tile waste', '%', WASTE_READ), 'thinset_sf': P(40, 'Thinset', 'SF per 50 lb bag'),
        'grout_sf': P(150, 'Grout', 'SF per bag')}),

    recipe('rh_tile_shower_floor', 'Tile shower floor on mortar bed: {tile}', 'flooring', 'area', r'mosaic|porcelain|ceramic|shower', [
        ('tile', ['mosaic tile', 'porcelain mosaic', 'ceramic mosaic', 'shower floor tile', '2x2 mosaic'], lambda p: W(p), 'sf',
         'mosaic sheets + {waste}% cuts around the drain and slope', {'avoid': r'grout|thin ?set|mortar|backer|trim|wall|base|pan|drain'}),
        ('mud', ['deck mud', 'floor mud', 'sand mix', 'mortar bed mix'], 1.25 / 12.0 / 27.0 * 1.1, 'cy',
         'mortar bed 1-1/4" average with the slope: CF / 27 + 10%', {'avoid': r'thin ?set|grout|stucco'}),
        ('liner', ['shower pan liner', 'shower membrane', 'waterproofing membrane', 'pvc shower liner'], 1.3, 'sf',
         'liner up the walls and over the curb: 1.3 SF per SF of floor', {'avoid': r'tape|primer'}),
        ('drain', ['shower drain', 'clamping ring drain', 'linear drain'], lambda p: 1.0 / p['shower_sf'], 'ea', 'one drain per {shower_sf} SF shower',
         {'avoid': r'floor drain|trench|grate only'}),
        ('curb', ['shower curb', 'preformed curb', 'curb form'], lambda p: 1.0 / p['shower_sf'], 'ea', 'one curb per shower'),
        ('thinset', ['modified thinset', 'thinset mortar', 'thin-set mortar', 'thinset'], 1.0 / 50.0, 'ea', 'one 50 lb bag per 50 SF of mosaic',
         {'avoid': r'trowel|mixer|grout|large format'}),
        ('grout', ['epoxy grout', 'urethane grout', 'sanded grout', 'tile grout'], 1.0 / 40.0, 'ea', 'narrow mosaic joints: a unit per 40 SF',
         {'avoid': r'masonry|core fill|non[- ]?shrink|sealer|float|sponge|haze|caulk'}),
        ('sealant', ['silicone sealant', 'tile sealant', 'tile caulk'], lambda p: 4.0 * SQRT(p['shower_sf']) / p['shower_sf'] * bead(0.25, 0.25) * 1.1,
         'cuin', 'the floor-to-wall joint around the shower', {'avoid': SEAL_AVOID}),
    ], {'waste': P(15, 'Tile waste', '%', WASTE_READ), 'shower_sf': P(15, 'Shower floor', 'SF per shower')}),

    recipe('rh_stair_rubber', 'Rubber stair tread and riser {width} ft: {tread}', 'flooring', 'count', r'stair tread|rubber tread|tread|riser', [
        ('tread', ['rubber stair tread', 'stair tread with nosing', 'vinyl stair tread', 'stair tread', 'tread'], 1, 'ea',
         'one tread per step (cut to the {width} ft width)', {'avoid': r'riser|adhesive|nosing only|caulk|stringer|concrete|steel|wood|pan'}),
        ('riser', ['rubber riser', 'stair riser', 'vinyl riser', 'riser'], 1, 'ea', 'one riser per step', {'avoid': r'tread|pipe|adhesive|sprinkler'}),
        ('adhesive', ['tread adhesive', 'contact adhesive', 'rubber flooring adhesive', 'stair adhesive'], lambda p: p['width'] / 50.0, 'gal',
         'tread and riser adhesive: 1 gal per 50 LF of step', {'avoid': r'roof|bonding|tile|wood'}),
        ('caulk', ['nosing filler', 'tread epoxy caulk', 'nose caulk', 'epoxy caulk'], lambda p: p['width'] / 12.0, 'ea',
         'nose filler under the nosing: a tube per 12 LF of step'),
        ('skirt', ['stair stringer', 'stair skirt', 'rubber base'], 2.0 * 1.4, 'lf', 'skirt along both stringers, 1.4 LF per step each side',
         {'avoid': r'adhesive|corner'}),
    ], {'width': P(4, 'Stair width', 'ft', WIDTH_FT_READ)}),

    recipe('rh_floor_leveler', 'Self-leveling underlayment {thickness}": {slu}', 'flooring', 'area',
           r'self[- ]?level|leveler|underlayment|floor patch|\bslu\b', [
        ('slu', ['self leveling underlayment', 'self-leveling underlayment', 'floor leveler', 'self leveler', 'leveling compound'],
         lambda p: p['thickness'] / 12.0 / 0.5 * 1.05, 'ea', '50 lb bags yield 0.5 CF: {thickness}" / 12 / 0.5 bags per SF + 5%',
         {'avoid': r'primer|roof|shingle|carpet pad|synthetic|felt|cushion|foam|laminate'}),
        ('primer', ['underlayment primer', 'self leveler primer', 'acrylic primer', 'floor primer'], 1.0 / 300.0, 'gal',
         'one coat of primer: 1 gal per 300 SF', {'avoid': r'paint|drywall|metal'}),
        ('foam', ['perimeter foam strip', 'edge strip', 'foam strip', 'sill seal'], 0.15, 'lf', 'isolation strip at walls: 0.15 LF per SF'),
        ('grinder', ['floor grinder rental', 'concrete grinder rental', 'floor grinder', 'shot blaster'], lambda p: 1.0 / p['sf_day'], 'day',
         'surface prep: one day per {sf_day} SF', {'avoid': r'disc|wheel|pad|cup'}),
        ('mixer', ['mixing drill rental', 'mixer rental', 'mixing paddle'], lambda p: 1.0 / p['sf_day'], 'day', 'mixing rig: one day per {sf_day} SF'),
    ], {'thickness': P(0.25, 'Thickness', 'in', FRACTION_THICK + THICK_READ), 'sf_day': P(2000, 'Crew output', 'SF per day')}),

    recipe('rh_paint_epoxy_wall', 'High performance epoxy wall coating, {coats} coats: {paint}', 'paint', 'area',
           r'epoxy|high performance|polyamide|pre[- ]?catalyzed|waterborne epoxy', [
        ('paint', ['epoxy wall coating', 'waterborne epoxy', 'polyamide epoxy', 'pre-catalyzed epoxy', 'epoxy coating', 'epoxy paint'],
         lambda p: p['coats'] / p['gal_sf'] * 1.1, 'gal', '{coats} coats at {gal_sf} SF per gal + 10% loss',
         {'avoid': r'floor|grout|adhesive|anchor|injection|primer|filler|concrete repair|tile|' + RENT}),
        ('filler', ['block filler', 'masonry filler', 'epoxy primer', 'primer'], lambda p: 1.0 / p['filler_sf'] * 1.05, 'gal',
         'block filler on CMU or primer on board: 1 gal per {filler_sf} SF', {'avoid': r'floor|metal|rust|roof|sealant|tile'}),
        ('caulk', ['paintable caulk', 'acrylic caulk', 'painters caulk'], 1.0 / 200.0, 'ea', 'one tube per 200 SF'),
        ('cover', ['roller cover', '3/8 nap roller cover', 'roller sleeve'], 1.0 / 400.0, 'ea', 'one roller cover per 400 SF'),
        ('mask', ['masking paper', 'masking tape', 'plastic sheeting'], 0.1, 'sf', 'masking: 0.1 SF per SF',
         {'avoid': r'vapor|underslab'}),
    ], {'coats': P(2, 'Coats', 'coats', COATS_READ), 'gal_sf': P(250, 'Coverage per coat', 'SF per gal'),
        'filler_sf': P(100, 'Filler or primer coverage', 'SF per gal')}),

    recipe('rh_paint_dryfall', 'Dryfall on exposed structure: {paint}', 'paint', 'area', r'dry ?fall|dry ?fog|waterborne dryfall', [
        ('paint', ['dryfall', 'dry fall', 'dry fog', 'waterborne dryfall'], lambda p: p['factor'] * p['coats'] / p['gal_sf'] * 1.15, 'gal',
         '{factor} SF of surface (deck flutes, joists) per SF of floor x {coats} coat(s) / {gal_sf} SF per gal + 15% overspray'),
        ('primer', ['rust inhibitive primer', 'metal primer', 'galvanized primer'], lambda p: 0.1 * p['factor'] / 300.0, 'gal',
         'spot prime 10% of the steel at 300 SF per gal', {'avoid': r'drywall|pva|block'}),
        ('masking', ['masking film', 'plastic sheeting', 'poly sheeting'], 0.3, 'sf', 'walls and floor masked: 0.3 SF per SF',
         {'avoid': r'vapor|underslab|15 mil'}),
        ('tip', ['airless spray tip', 'spray tip'], 1.0 / 5000.0, 'ea', 'one tip per 5,000 SF'),
        LIFT_DAY('sf_day'),
    ], {'factor': P(1.5, 'Surface per SF of floor', 'SF'), 'coats': P(1, 'Coats', 'coats', COATS_READ),
        'gal_sf': P(250, 'Coverage per coat', 'SF per gal'), 'sf_day': P(3000, 'Crew output', 'SF of floor per day')}),

    recipe('rh_wallcovering_roll', 'Vinyl wall covering by the roll: {wc}', 'wall covering', 'area',
           r'wall ?cover|vinyl wall|wall ?paper|type (?:ii|2) vinyl', [
        ('wc', ['type ii vinyl wallcovering', 'vinyl wall covering', 'vinyl wallcovering', 'wall covering', 'wallcovering', 'wallpaper'],
         lambda p: W(p), 'sf', '54" x 30 yd rolls (135 SF): wall SF + {waste}% for pattern match and trimming',
         {'avoid': r'adhesive|paste|primer|remover|liner|tool|smoother|frp'}),
        ('adhesive', ['wallcovering adhesive', 'heavy duty wallcovering adhesive', 'clay adhesive', 'clear adhesive'],
         lambda p: 1.0 / p['adh_sf'], 'gal', 'one gal per {adh_sf} SF', {'avoid': r'tile|vinyl floor|carpet|roof|frp'}),
        ('primer', ['wallcovering primer', 'pigmented acrylic primer', 'primer sealer'], 1.0 / 300.0, 'gal', 'one coat of primer: 1 gal per 300 SF',
         {'avoid': r'metal|block|floor'}),
        ('liner', ['wall liner', 'lining paper', 'liner paper'], 1.05, 'sf', 'liner over damaged or block walls (bind only when specified)'),
    ], {'waste': P(15, 'Pattern match and waste', '%', WASTE_READ), 'adh_sf': P(125, 'Adhesive', 'SF per gal')}),

    # ── 21-23 gaps ───────────────────────────────────────────────────────────────────────────────────────────────────
    recipe('head_drop', 'Sprinkler head with drop: {head}', 'fire sprinkler', 'count',
           r'sprinkler head|pendent|upright|sidewall|concealed (?:pendent|head)|quick response', [
        ('head', ['pendent sprinkler head', 'concealed pendent sprinkler', 'upright sprinkler head', 'sprinkler head', 'quick response head'],
         1, 'ea', 'one head', {'avoid': r'guard|cabinet|wrench|escutcheon|cover plate|spare|shower|irrigation|lawn|rotor|spray head|nozzle'}),
        ('esc', ['recessed escutcheon', 'sprinkler escutcheon', 'escutcheon', 'cover plate'], 1, 'ea', 'one escutcheon or cover plate',
         {'avoid': r'plumbing|faucet|valve|pipe escutcheon'}),
        ('pipe', ['1 in sprinkler pipe', 'sprinkler pipe 1 in', 'sch 40 black steel pipe 1 in', 'sch 10 sprinkler pipe', 'cpvc sprinkler pipe',
                  'black steel pipe'], lambda p: p['drop_lf'] * 1.05, 'lf', '{drop_lf} LF of 1" drop and arm-over per head + 5%',
         {'prefer': r'\b1"|\b1 in|\b1\s*inch', 'avoid': SPR_PIPE_AVOID}),
        ('tee', ['reducing tee', 'mechanical tee', 'outlet tee', 'branch outlet', 'threaded tee'], 1, 'ea', 'one outlet off the branch line',
         {'avoid': PIPE_OTHER + r'|t-?bar|cross tee|main tee|ceiling'}),
        ('elbow', ['90 elbow', 'threaded elbow', '90 ell', 'elbow'], 2, 'ea', 'two elbows on the arm-over',
         {'avoid': PIPE_OTHER + r'|duct|street|vent'}),
        ('reducer', ['reducing coupling', 'hex bushing', 'reducer', 'nipple'], 1, 'ea', 'reducer to the 1/2" head outlet',
         {'avoid': PIPE_OTHER + r'|duct'}),
        ('hanger', ['adjustable ring hanger', 'ring hanger', 'sprinkler hanger', 'clevis hanger', 'band hanger'], 1, 'ea', 'a hanger on the arm-over',
         {'avoid': r'joist hanger|wire|duct|strap|beam clamp'}),
        ('rod', ['all thread rod', 'threaded rod', '3/8 all thread'], 2, 'lf', '2 LF of rod per hanger', {'avoid': r'rebar|curtain|closet|anchor'}),
        ('clamp', ['beam clamp', 'c-clamp', 'concrete insert', 'deck insert', 'ceiling flange'], 1, 'ea', 'one attachment to structure',
         {'avoid': r'ground|pipe clamp|hose'}),
        ('dope', ['pipe thread sealant', 'pipe dope', 'ptfe tape', 'thread sealant'], 1.0 / 100.0, 'ea', 'one can or roll per 100 heads'),
    ], {'drop_lf': P(6, 'Pipe per head (drop and arm-over)', 'LF')}),

    recipe('rh_sidewall_head', 'Sidewall sprinkler head: {head}', 'fire sprinkler', 'count', r'sidewall|horizontal sidewall|\bhsw\b', [
        ('head', ['horizontal sidewall sprinkler', 'sidewall sprinkler head', 'extended coverage sidewall', 'sidewall head'], 1, 'ea', 'one head',
         {'avoid': r'guard|cabinet|wrench|escutcheon|spare|irrigation'}),
        ('esc', ['sidewall escutcheon', 'recessed escutcheon', 'escutcheon'], 1, 'ea', 'one escutcheon', {'avoid': r'plumbing|faucet|valve'}),
        ('pipe', ['1 in sprinkler pipe', 'sch 40 black steel pipe 1 in', 'sch 10 sprinkler pipe', 'cpvc sprinkler pipe', 'black steel pipe'],
         lambda p: p['drop_lf'] * 1.05, 'lf', '{drop_lf} LF of 1" sprig or nipple through the wall per head + 5%',
         {'prefer': r'\b1"|\b1 in', 'avoid': SPR_PIPE_AVOID}),
        ('tee', ['reducing tee', 'mechanical tee', 'outlet tee', 'threaded tee'], 1, 'ea', 'one outlet off the wall-run branch',
         {'avoid': PIPE_OTHER + r'|t-?bar|cross tee|main tee'}),
        ('elbow', ['90 elbow', 'threaded elbow', '90 ell'], 1, 'ea', 'one elbow turning into the wall', {'avoid': PIPE_OTHER + r'|duct'}),
        ('hanger', ['adjustable ring hanger', 'ring hanger', 'sprinkler hanger', 'clevis hanger'], 0.5, 'ea', 'a hanger every other head on the wall run',
         {'avoid': r'joist hanger|wire|duct|strap'}),
        ('rod', ['all thread rod', 'threaded rod'], 1.0, 'lf', '2 LF of rod per hanger', {'avoid': r'rebar|curtain|closet'}),
        ('dope', ['pipe thread sealant', 'pipe dope', 'ptfe tape'], 1.0 / 100.0, 'ea', 'one can or roll per 100 heads'),
    ], {'drop_lf': P(2, 'Pipe per head', 'LF')}),

    recipe('rh_diffuser_hard', 'Diffuser on hard duct {size}" round: {device}', 'mechanical', 'count',
           r'diffuser|louvered face|square cone|perforated face|plaque', [
        ('device', ['ceiling diffuser', 'square plaque diffuser', 'louvered face diffuser', 'perforated diffuser', 'supply diffuser'], 1, 'ea',
         'one diffuser', {'avoid': r'return|exhaust|grille|register|damper only|flex|boot only|linear slot'}),
        ('spin', ['spin in fitting with damper', 'spin-in collar', 'takeoff with damper', 'spin in fitting'], 1, 'ea',
         'a spin-in with damper at the main', {'avoid': r'flex|clamp'}),
        ('duct', ['round duct', 'snap lock pipe', 'spiral duct', 'round galvanized duct'], lambda p: p['duct_lf'] * 1.05, 'lf',
         '{duct_lf} LF of {size}" round runout + 5%', {'avoid': r'flex|insulated flex|elbow|tee|coupling|reducer|conduit|plastic|pvc'}),
        ('elbow', ['adjustable elbow', 'round elbow', '90 adjustable elbow'], 1, 'ea', 'one adjustable elbow down to the neck',
         {'avoid': r'pipe|pvc|copper|conduit|emt|sprinkler'}),
        ('wrap', ['duct wrap', 'fiberglass duct wrap', 'duct insulation wrap'], lambda p: math.pi * p['size'] / 12.0 * p['duct_lf'] * 1.2, 'sf',
         'wrap on the runout: pi x {size}/12 x {duct_lf} + 20% laps', {'avoid': r'tape|liner|board'}),
        ('tape', ['foil tape', 'ul 181 foil tape', 'duct tape foil'], lambda p: p['duct_lf'] * 0.6, 'lf', 'seams and joints of the wrap'),
        ('mastic', ['duct mastic', 'duct sealant'], lambda p: p['duct_lf'] / 400.0, 'gal', 'joints sealed: 1 gal per 400 LF of small duct'),
        ('strap', ['hanger strap', 'duct strap', 'perforated strap', 'galvanized strap'], lambda p: p['duct_lf'] / 5.0 * 3.0, 'lf',
         'a 3 ft strap hanger every 5 ft', {'avoid': r'plumbing pipe|ground|tie down'}),
    ], {'size': P(8, 'Runout size', 'in', SIZE_READ), 'duct_lf': P(6, 'Runout length', 'LF')}),

    # ── 27-28 ────────────────────────────────────────────────────────────────────────────────────────────────────────
    recipe('rh_fa_device_emt', 'Fire alarm device in EMT: {device}', 'fire alarm', 'count',
           r'smoke detector|heat detector|horn|strobe|pull station|speaker strobe|duct detector|fire alarm', [
        ('device', ['smoke detector', 'heat detector', 'horn strobe', 'speaker strobe', 'strobe', 'manual pull station'], 1, 'ea', 'one device',
         {'avoid': r'base|back ?box|guard|tester|cover|sign|battery|panel|module|test magnet|cable|wire'}),
        ('base', ['detector base', 'sounder base', 'standard base', 'mounting base'], 1, 'ea', 'one base or mounting plate',
         {'avoid': r'post|column|anchor'}),
        ('box', ['4 in square box', '4 square box', 'deep square box', 'back box'], 1, 'ea', 'one 4" square back box',
         {'avoid': r'cover|ring|mud|weather|floor|pull box|plastic|switch'}),
        ('ring', ['mud ring', 'plaster ring', 'device ring', 'extension ring'], 1, 'ea', 'one ring'),
        ('emt', ['3/4 emt conduit', 'emt conduit', 'emt'], lambda p: p['run'] * 1.05, 'lf', '{run} LF of 3/4" EMT per device + 5%',
         {'avoid': r'connector|coupling|strap|bender|fitting|elbow|bushing|1-1/4|1-1/2|\b2"'}),
        ('coupling', ['emt set screw coupling', 'emt compression coupling', 'emt coupling'], lambda p: p['run'] / 10.0, 'ea',
         'a coupling every 10 ft stick'),
        ('connector', ['emt set screw connector', 'emt compression connector', 'emt connector'], 2, 'ea', 'a connector at each end'),
        ('strap', ['one hole strap', 'emt strap', 'conduit strap', 'conduit hanger'], lambda p: p['run'] / 8.0, 'ea', 'supports every 8 ft'),
        ('cable', ['fplr cable', 'fire alarm cable', 'fplp cable', '18/2 fire alarm cable', '14/2 fplr'], lambda p: p['run'] * 1.15, 'lf',
         '{run} LF + 15% for makeup and drops', {'avoid': r'thhn|romex|data|cat ?\d|coax|speaker'}),
        ('label', ['device label', 'fire alarm label', 'address label'], 1, 'ea', 'one address label'),
    ], {'run': P(60, 'Conduit and cable per device', 'ft')}),

    recipe('rh_ceiling_speaker', 'Ceiling speaker on 70V: {speaker}', 'low voltage', 'count', r'speaker', [
        ('speaker', ['ceiling speaker', 'in-ceiling speaker', '8 in ceiling speaker', 'paging speaker', 'speaker'], 1, 'ea', 'one speaker',
         {'avoid': r'strobe|horn|fire alarm|cable|wire|back ?can|enclosure|bracket|bridge|transformer|amplifier|stand|mount'}),
        ('can', ['speaker back can', 'speaker enclosure', 'back box', 'back can'], 1, 'ea', 'one back can'),
        ('bridge', ['tile bridge', 'ceiling support rail', 'speaker support bridge', 'tile support'], 1, 'ea', 'one tile bridge in a lay-in ceiling'),
        ('xfmr', ['70v transformer', 'line transformer', 'speaker transformer'], 1, 'ea', 'one tap transformer (where not built in)'),
        ('cable', ['speaker cable 16/2', 'speaker cable 18/2', 'plenum speaker cable', 'speaker wire'], lambda p: p['run'] * 1.1, 'lf',
         '{run} LF + 10% daisy-chained', {'avoid': r'cat ?\d|coax|thhn|fire alarm'}),
        ('hook', ['j-hook', 'j hook', 'cable hook', 'cable support'], lambda p: p['run'] / 5.0, 'ea', 'a J-hook every 5 ft',
         {'avoid': r'coat|hat|wall'}),
        ('label', ['cable label', 'wire marker', 'label'], 2, 'ea', 'labels at both ends'),
    ], {'run': P(50, 'Cable per speaker', 'ft')}),

    recipe('rh_data_outlet_stub', 'Data outlet with conduit stub, {ports} port: {cable}', 'low voltage', 'count',
           r'cat\s?6a?|cat\s?5e|data cable|keystone|rj45|data jack', [
        ('cable', ['cat6 plenum cable', 'cat6 cable', 'cat6a cable', 'cat 6 plenum', 'cat5e cable', 'data cable'],
         lambda p: p['run'] * p['ports'] * 1.1, 'lf', '{ports} cable(s) x {run} LF + 10% slack and service loops',
         {'avoid': r'patch|jack|connector|plug|tester|tool|crimp|panel|coupler|boot|plate'}),
        ('jack', ['cat6 jack', 'keystone jack', 'rj45 jack', 'data jack', 'modular jack'], lambda p: p['ports'], 'ea', 'one jack per port',
         {'avoid': r'plug|panel|cord|tool|wall plate'}),
        ('plate', ['faceplate', 'wall plate', 'data plate', '2 port faceplate'], 1, 'ea', 'one plate', {'avoid': r'switch|receptacle|blank|blank plate|duplex'}),
        ('box', ['4 in square box', 'deep square box', '4 square box', 'outlet box'], 1, 'ea', 'one box', {'avoid': r'cover|ring|floor|weather|pull box'}),
        ('ring', ['mud ring', 'plaster ring', 'single gang ring', 'device ring', 'low voltage ring'], 1, 'ea', 'one ring'),
        ('emt', ['3/4 emt conduit', '1 in emt conduit', 'emt conduit', 'emt'], lambda p: p['stub'] * 1.05, 'lf',
         '{stub} LF stub to above the ceiling', {'avoid': r'connector|coupling|strap|bender|fitting|elbow|bushing'}),
        ('connector', ['emt set screw connector', 'emt connector'], 1, 'ea', 'one connector at the box'),
        ('bushing', ['plastic bushing', 'insulating bushing', 'conduit bushing'], 1, 'ea', 'a bushing at the open end'),
        ('string', ['pull string', 'pull line', 'mule tape'], lambda p: p['stub'], 'lf', 'pull string in the stub'),
        ('patch', ['patch panel port', 'patch panel'], lambda p: p['ports'] / 24.0, 'ea', 'a 24-port panel per 24 ports',
         {'avoid': r'cord|blank'}),
        ('label', ['cable label', 'faceplate label', 'label'], lambda p: p['ports'] * 2.0, 'ea', 'labels at both ends of each cable'),
    ], {'ports': P(2, 'Ports per outlet', 'ports', (r'(\d)\s*(?:port|jack|cable|drop)s?\b',)), 'run': P(120, 'Average cable run', 'LF per cable'),
        'stub': P(10, 'Conduit stub', 'LF')}),

    # ── 31-33 sitework ───────────────────────────────────────────────────────────────────────────────────────────────
    recipe('rh_excavation_bulk', 'Bulk excavation and haul-off: {excavator}', 'sitework', 'volume',
           r'excavator|track ?hoe|trackhoe|excavation', [
        ('excavator', ['excavator rental', 'excavator', 'track hoe', 'trackhoe', 'hydraulic excavator'], lambda p: 1.0 / p['cy_hr'], 'hr',
         'excavator loading trucks: {cy_hr} bank CY per hour', {'avoid': r'bucket only|thumb|attachment|mini|operator only'}),
        ('truck', ['tandem dump truck', 'dump truck', 'haul truck', 'tri-axle dump', 'end dump'],
         lambda p: (1.0 + p['swell'] / 100.0) / p['load_cy'] * p['trip_hr'], 'hr',
         '{swell}% swell, {load_cy} CY loads, {trip_hr} hr round trip per load', {'avoid': r'water truck|rental of bed'}),
        ('disposal', ['spoil disposal', 'dump fee', 'tipping fee', 'disposal fee', 'soil disposal'], lambda p: 1.0 + p['swell'] / 100.0, 'cy',
         'loose CY taken to the dump: bank CY x (1 + {swell}%)', {'avoid': r'dumpster|roofing|debris box|concrete'}),
        ('dozer', ['dozer', 'bulldozer', 'crawler dozer'], lambda p: 1.0 / (p['cy_hr'] * 2.0), 'hr', 'dozer pushing to the excavator: half the hours'),
        ('mob', ['equipment mobilization', 'mobilization', 'lowboy', 'float charge'], lambda p: 1.0 / p['job_cy'], 'ea',
         'mobilize and demobilize once per {job_cy} CY job'),
        ('stake', ['survey staking', 'construction staking', 'grade staking'], lambda p: 1.0 / p['job_cy'], 'ea', 'staking once per job'),
    ], {'swell': P(25, 'Swell', '%'), 'load_cy': P(12, 'Truck load', 'CY'), 'trip_hr': P(1.0, 'Round trip', 'hr'),
        'cy_hr': P(80, 'Excavator output', 'bank CY per hour'), 'job_cy': P(2000, 'Job size', 'CY')}),

    recipe('rh_backfill_structural', 'Structural fill in {lift}" lifts, compacted: {fill}', 'sitework', 'volume',
           r'structural fill|select fill|granular fill|crushed stone|borrow|backfill|\bdga\b|aggregate base|#57|57 stone', [
        ('fill', ['structural fill', 'select fill', 'granular fill', 'crushed stone', 'dense graded aggregate', 'borrow', 'aggregate base'],
         lambda p: 1.0 + p['shrink'] / 100.0, 'cy', 'CY in place x (1 + {shrink}% compaction): loose CY or x 1.4 tons',
         {'avoid': r'flowable|concrete|\bbags?\b|topsoil|mulch|pipe|fabric|riprap|sand bag|' + RENT}),
        ('truck', ['tandem dump truck', 'dump truck', 'haul truck', 'tri-axle dump'], lambda p: (1.0 + p['shrink'] / 100.0) / 12.0 * p['trip_hr'], 'hr',
         'delivered in 12 CY loads: {trip_hr} hr per load', {'avoid': r'water truck'}),
        ('loader', ['skid steer', 'compact track loader', 'wheel loader', 'loader'], 1.0 / 40.0, 'hr', 'spreading at 40 CY per hour',
         {'avoid': r'attachment|bucket only|trailer'}),
        ('compactor', ['vibratory roller rental', 'plate compactor rental', 'rammer rental', 'vibratory roller', 'plate compactor', 'jumping jack'],
         lambda p: 1.0 / p['cy_day'], 'day', 'compaction in {lift}" lifts: one day per {cy_day} CY'),
        ('water', ['water truck', 'water truck rental'], 1.0 / 100.0, 'hr', 'moisture conditioning: an hour per 100 CY'),
        ('test', ['density test', 'compaction test', 'nuclear density test', 'field density test'], lambda p: 1.0 / p['test_cy'], 'ea',
         'one density test per lift area, about one per {test_cy} CY'),
    ], {'shrink': P(20, 'Compaction', '%'), 'lift': P(8, 'Lift thickness', 'in', (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*lifts?',)),
        'trip_hr': P(1.0, 'Round trip', 'hr'), 'cy_day': P(250, 'Compaction output', 'CY per day'), 'test_cy': P(100, 'Testing', 'CY per test')}),

    recipe('rh_asphalt_overlay', 'Mill and overlay {thickness}" asphalt: {hma}', 'sitework', 'area', r'asphalt|\bhma\b|hot mix|bituminous', [
        ('hma', ['hot mix asphalt', 'hma surface course', 'asphalt surface course', 'bituminous surface', 'asphalt'],
         lambda p: p['thickness'] * 110.0 / 9.0 / 2000.0 * W(p), 'ton', '{thickness}" x 110 lb per SY-inch / 9 / 2000 tons per SF + {waste}%',
         {'avoid': r'emulsion|tack|sealer|seal ?coat|crack|patch|cold|primer|shingle|roof|felt|paper|coating|cut ?back|\brap\b|milling|'
                   r'base course|binder course|paving fabric|curb|' + RENT}),
        ('mill', ['cold milling', 'asphalt milling', 'mill asphalt', 'pavement milling'], 1.0, 'sf', 'milled area = overlay area',
         {'avoid': r'machine rental|teeth|bit'}),
        ('tack', ['tack coat', 'ss-1h', 'css-1h', 'asphalt emulsion tack'], 0.05 / 9.0, 'gal', '0.05 gal per SY of milled surface',
         {'avoid': r'roof|dampproof|sealer'}),
        ('sweeper', ['street sweeper', 'power broom', 'sweeper'], lambda p: 1.0 / p['sf_hr'], 'hr', 'sweeping before tack: one hour per {sf_hr} SF'),
        ('crack', ['hot pour crack sealant', 'crack sealant', 'crack filler'], 0.05 * 0.1, 'lb', 'cracks sealed first: 0.05 LF per SF at 0.1 lb per LF'),
        ('stripe', ['pavement marking paint', 'traffic paint', '4 in pavement marking', 'thermoplastic marking'], 0.05, 'lf',
         'restriping after the overlay: 0.05 LF of 4" line per SF', {'avoid': r'removal|tape|stencil'}),
        ('ring', ['manhole adjusting ring', 'riser ring', 'valve box riser', 'adjusting ring'], 1.0 / 5000.0, 'ea',
         'structures raised to the new grade: one per 5,000 SF'),
    ], {'thickness': P(1.5, 'Overlay thickness', 'in', THICK_READ + (r'(\d(?:\.\d+)?)\s*(?:"|in(?:ch)?)\s*(?:asphalt|hma|overlay|surface)',)),
        'waste': P(5, 'Waste', '%', WASTE_READ), 'sf_hr': P(5000, 'Sweeper output', 'SF per hour')}),

    recipe('rh_storm_hdpe', 'Storm pipe {size}" HDPE in trench {depth} ft deep: {pipe}', 'sitework', 'linear',
           r'\bhdpe\b|dual wall|corrugated polyethylene|smooth interior|\bcpp\b|storm pipe', [
        ('pipe', ['dual wall hdpe pipe', 'hdpe storm pipe', 'corrugated hdpe pipe', 'smooth interior corrugated pipe', 'hdpe pipe', 'storm pipe'],
         1.02, 'lf', 'pipe length + 2% (20 ft lengths)',
         {'avoid': r'perforated|underdrain|sock|coupler|fitting|\btee\b|elbow|wye|end section|\bcap\b|adapter|drain tile|pvc|ductile|rcp|'
                   r'water|gas|conduit|sdr'}),
        ('coupler', ['hdpe coupler', 'split coupler', 'pipe gasket', 'coupling band'], 1.0 / 20.0, 'ea', 'one gasket or coupler per 20 ft joint',
         {'avoid': r'conduit|emt|pvc|copper'}),
        ('stone', ['#57 stone', 'pipe bedding stone', 'bedding stone', 'crushed stone', 'gravel'],
         lambda p: (p['width'] * (0.5 + p['size'] / 24.0) - math.pi * (p['size'] / 24.0) ** 2 / 2.0) / 27.0 * 1.4 * 1.05, 'ton',
         '6" under the pipe and haunched to the springline across a {width} ft trench, less half the pipe: CY x 1.4 tons + 5%',
         {'avoid': STONE_AVOID}),
        ('backfill', ['select backfill', 'select fill', 'structural fill', 'backfill'],
         lambda p: max(0.0, p['width'] * p['depth'] - p['width'] * (0.5 + p['size'] / 24.0)) / 27.0 * 1.15, 'cy',
         'the rest of the {width} x {depth} ft trench + 15% compaction (bind only when spoil is not reused)',
         {'avoid': r'flowable|concrete|topsoil|bag'}),
        ('excavator', ['excavator rental', 'excavator', 'track hoe', 'trackhoe'], lambda p: 1.0 / p['lf_day'], 'day',
         'excavator: one day per {lf_day} LF laid', {'avoid': r'bucket only|thumb|attachment'}),
        ('box', ['trench box rental', 'trench shield', 'trench box'], lambda p: 1.0 / p['lf_day'] if p['depth'] >= 5 else 0.0, 'day',
         'trench box where the trench is 5 ft or deeper: one day per {lf_day} LF'),
        ('compactor', ['rammer rental', 'jumping jack', 'trench roller', 'plate compactor rental'], lambda p: 1.0 / p['lf_day'], 'day',
         'compaction of backfill: one day per {lf_day} LF'),
        ('fabric', ['filter fabric', 'nonwoven geotextile', 'geotextile fabric'], lambda p: (p['width'] + 1.0) * 1.1, 'sf',
         'fabric over the stone where specified: ({width} + 1) SF per LF + 10% laps', {'avoid': r'silt fence|woven|staple'}),
    ], {'size': P(15, 'Pipe size', 'in', SIZE_READ + (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:dual wall|corrugated|hdpe)',)),
        'depth': P(5, 'Trench depth', 'ft', DEPTH_READ), 'width': P(3, 'Trench width', 'ft', WIDTH_FT_READ),
        'lf_day': P(150, 'Pipe crew output', 'LF per day')}),

    recipe('rh_storm_rcp', 'Storm pipe {size}" RCP in trench {depth} ft deep: {pipe}', 'sitework', 'linear',
           r'\brcp\b|reinforced concrete pipe|concrete pipe|class (?:iii|iv|v) pipe', [
        ('pipe', ['reinforced concrete pipe', 'rcp class iii', 'rcp', 'concrete pipe'], 1.0, 'lf', 'pipe length (8 ft joints)',
         {'avoid': r'end section|flared|manhole|tee|elbow|gasket|wrap|lift|plug|collar|box culvert'}),
        ('gasket', ['rcp gasket', 'o-ring gasket', 'profile gasket', 'pipe gasket'], 1.0 / 8.0, 'ea', 'one gasket per 8 ft joint',
         {'avoid': r'pvc|hdpe|ductile|flange'}),
        ('wrap', ['external joint wrap', 'joint wrap', 'rcp joint wrap'], lambda p: (math.pi * (p['size'] + 2.0 * p['size'] / 12.0 + 2.0) / 12.0 + 1.0) / 8.0,
         'lf', 'a joint wrap around the outside of each 8 ft joint (pipe OD x pi + 1 ft lap)'),
        ('stone', ['#57 stone', 'pipe bedding stone', 'bedding stone', 'crushed stone'],
         lambda p: (p['width'] * (0.5 + p['size'] / 24.0) - math.pi * (p['size'] / 24.0) ** 2 / 2.0) / 27.0 * 1.4 * 1.05, 'ton',
         '6" under and haunched to the springline in a {width} ft trench: CY x 1.4 tons + 5%', {'avoid': STONE_AVOID}),
        ('lift', ['pipe lifting clamp rental', 'pipe sling', 'pipe lift'], lambda p: 1.0 / p['lf_day'], 'day', 'lifting gear: one day per {lf_day} LF'),
        ('excavator', ['excavator rental', 'excavator', 'track hoe', 'trackhoe'], lambda p: 1.0 / p['lf_day'], 'day',
         'excavator: one day per {lf_day} LF', {'avoid': r'bucket only|thumb|attachment'}),
        ('box', ['trench box rental', 'trench shield', 'trench box'], lambda p: 1.0 / p['lf_day'] if p['depth'] >= 5 else 0.0, 'day',
         'trench box at 5 ft or deeper: one day per {lf_day} LF'),
        ('compactor', ['rammer rental', 'jumping jack', 'trench roller', 'plate compactor rental'], lambda p: 1.0 / p['lf_day'], 'day',
         'compaction of backfill: one day per {lf_day} LF'),
    ], {'size': P(18, 'Pipe size', 'in', SIZE_READ + (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:rcp|concrete pipe|class)',)),
        'depth': P(6, 'Trench depth', 'ft', DEPTH_READ), 'width': P(4, 'Trench width', 'ft', WIDTH_FT_READ),
        'lf_day': P(120, 'Pipe crew output', 'LF per day')}),

    recipe('rh_wheel_stop', 'Wheel stop: {stop}', 'sitework', 'count', r'wheel ?stop|parking (?:block|bumper|stop)|car stop', [
        ('stop', ['precast wheel stop', 'concrete wheel stop', 'rubber wheel stop', 'wheel stop', 'parking block'], 1, 'ea', 'one 6 ft stop',
         {'avoid': r'pin|spike|anchor|paint'}),
        ('pin', ['wheel stop pin', 'rebar pin', 'wheel stop spike', 'rebar #5'], 2, 'ea', 'two pins per stop', {'avoid': r'chair|tie|lb\b'}),
        ('adhesive', ['anchoring epoxy', 'epoxy adhesive', 'anchoring adhesive'], 0.1, 'ea', 'pins epoxied on concrete: a cartridge per 10 stops'),
        ('paint', ['traffic paint', 'pavement marking paint', 'yellow traffic paint'], 1.0 / 20.0, 'gal', 'stop painted: 1 gal per 20 stops',
         {'avoid': r'thermoplastic|tape|removal'}),
    ]),

    recipe('rh_temp_fence', 'Temporary fence {months} months: {panel}', 'general conditions', 'linear',
           r'temp(?:orary)? fence|fence panel|construction fence|panel fence', [
        ('panel', ['temporary fence panel rental', 'temporary fence rental', 'temp fence panel', 'construction fence rental', 'fence panel rental'],
         lambda p: p['months'], 'month', 'panels rented by the LF for {months} months'),
        ('stand', ['fence stand', 'fence base', 'panel stand'], 1.0 / 12.0 * 1.05, 'ea', 'one stand per 12 ft panel + 5%',
         {'avoid': r'rental|music|sign'}),
        ('sandbag', ['sandbag', 'sand bag'], 2.0 / 12.0, 'ea', 'two sandbags on each stand'),
        ('clamp', ['fence clamp', 'panel clamp', 'coupler clamp'], 1.0 / 12.0, 'ea', 'one clamp at each panel joint'),
        ('screen', ['privacy screen', 'windscreen', 'fence screen'], 1.05, 'lf', 'privacy screen along the run where required + 5%'),
        ('gate', ['temporary fence gate rental', 'temp fence gate', 'fence gate rental'], lambda p: p['months'] / p['gate_lf'], 'month',
         'one gate per {gate_lf} LF of fence for {months} months'),
        ('setup', ['fence installation', 'fence delivery and setup', 'delivery and pickup'], lambda p: 1.0 / p['job_lf'], 'ea',
         'delivery, setup and removal once per {job_lf} LF job'),
    ], {'months': P(6, 'Rental duration', 'months', MONTHS_READ), 'gate_lf': P(300, 'Gate spacing', 'LF of fence per gate'),
        'job_lf': P(400, 'Fence run', 'LF per job')}),
]
