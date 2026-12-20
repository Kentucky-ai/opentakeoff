"""Assemblies for division 01 general conditions and temporary works, division 02 demolition and abatement, division 05
miscellaneous metals and divisions 10-12 specialties, furnishings and food service equipment, as estimators in those
trades build them, in the compact form of assembly_recipes_divs.

Each part says how much of what one unit of the assembly takes, with the usual waste already in the amount, and the rule
beside it says how that figure was reached. Rentals and services priced by the hour, day, week or month are parts of
kind hr, day or week (a month is four billing weeks), so an item rented by any of those periods converts. A lump sum,
a pull, a haul or a load is counted like an each. A part may name `alt` amounts in other kinds ("per SF, or by the
hour"; "per pull, or per CY"), tried in order when the item's unit cannot give the first.

Parameters an estimator changes are recipe parameters with the keys other recipes use for the same meaning (months,
weeks, height, spacing, thick, depth, width, waste, coats, layers, box), read from item and bid names where a name
carries them ("6 months", "30 yd", "4\" slab", "@ 8' o.c.").

Ids start with rg_, except silt_fence, mini_blind, roller_shade, hood, restroom_set and partition_stall, which are
fuller versions of the older recipes of the same ids with the same measure and parameter meanings.
"""
from __future__ import annotations

from assembly_recipes_divs import P, _u, units_needed
from assembly_recipes_divs import recipe as _recipe

# ── how a part's amount turns into the item as sold ───────────────────────────────────────────────────────────────────
COUNTED = ('ls', 'lot', 'job', 'pull', 'haul', 'load', 'trip', 'service', 'visit', 'stall')


def _cover(amount, kind, alts=()):
    """Measure units one item unit serves, from `amount` of `kind` per unit of measure, else from the first `alts`
    (amount, kind) the item's unit can give. A lump sum, pull, haul or load counts as one each."""
    tries = ((amount, kind),) + tuple(alts or ())

    def cover(p, unit, name):
        for a_, k_ in tries:
            try:
                a = float(a_(p) if callable(a_) else a_)
            except (ZeroDivisionError, ValueError, TypeError, OverflowError, KeyError):
                continue
            if not a or a <= 0:
                continue
            n = units_needed(a, k_, unit, name)
            if not n and k_ == 'ea' and _u(unit) in COUNTED:
                n = a
            if n:
                return 1.0 / n
        return None
    return cover


def R(rid, name, trade, measure, detect, parts, params=None):
    rec = _recipe(rid, name, trade, measure, detect, parts, params)
    for comp, part in zip(rec['components'], parts):
        opt = part[5] if len(part) > 5 else {}
        comp['cover'] = _cover(part[2], part[3], opt.get('alt'))
    return rec


SUB = 'subcontract'          # a part a sub's installed price or the company's own labor price can answer

# ── parameters read from names ────────────────────────────────────────────────────────────────────────────────────────
MONTHS_READ = (r'(\d{1,2})\s*-?\s*(?:mo|mos|months?)\b',)
WEEKS_READ = (r'(\d{1,2})\s*-?\s*(?:wks?|weeks?)\b',)
HEIGHT_READ = (r"(\d{1,2}(?:\.\d)?)\s*(?:'|ft\b|foot|feet)\s*(?:high|tall|ht\b|h\b)", r"(?:height|ht)\s*(?:of\s*)?(\d{1,2}(?:\.\d)?)\s*(?:'|ft)")
SPACING_FT_READ = (r"(?:@|at)\s*(\d{1,2}(?:\.\d)?)\s*(?:'|ft)\s*(?:o\.?\s?c|on cent)",
                   r"(?:posts?|stakes?|anchors?|brackets?|poles?)\s*(?:@|at)\s*(\d{1,2}(?:\.\d)?)\s*(?:'|ft)")
SPACING_IN_READ = (r'@\s*(\d{1,2}(?:\.\d)?)\s*(?:"|in)\s*o\.?c', r'(\d{1,2}(?:\.\d)?)\s*(?:"|in)\s*o\.?c\.?')
THICK_READ = (r'(\d{1,2}(?:\.\d+)?)\s*(?:"|in\b|inch(?:es)?)\s*(?:thick|slab|concrete|conc\b|sog|cmu|block|wall)',
              r'(?:thick(?:ness)?)\s*(?:of\s*)?(\d{1,2}(?:\.\d+)?)\s*(?:"|in)')
DEPTH_IN_READ = (r'(\d{1,2}(?:\.\d+)?)\s*(?:"|in\b|inch(?:es)?)\s*(?:deep|depth|cut)', r'(?:depth|deep)\s*(?:of\s*)?(\d{1,2}(?:\.\d+)?)\s*(?:"|in)')
BOX_READ = (r'(\d{2})\s*-?\s*(?:yd|yard|cy|cu\.? ?yd)s?\b',)
PLF_READ = (r'(\d{1,3}(?:\.\d)?)\s*(?:plf|lb/ft|#/ft|lbs?/lf|lb per ft)',)

# ── what parts must never take ────────────────────────────────────────────────────────────────────────────────────────
RENT = r'rental|\brent(?:ed)?\b|per day|per week|per month|\bdaily\b|\bweekly\b|\bmonthly\b'
PRIMER_AVOID = r'wall|drywall|latex|pva|block|masonry|wood|stain'
ANCHOR_AVOID = r'pemb|veneer|brick|form|snap|tie wire|zip|cable|drywall anchor'

# shared part lists
HAUL = ['dumpster haul', 'roll off haul', 'dumpster pull', 'roll-off container', 'debris haul', 'haul off', '30 yd dumpster', 'dumpster']
HAUL_AVOID = RENT + r'|permit|disposal fee|tipping|landfill|\bpad\b|lock|tarp|asbestos|\bacm\b|chute|cart'
DISPOSAL = ['disposal fee', 'landfill fee', 'tipping fee', 'dump fee', 'landfill disposal']
DISPOSAL_AVOID = r'asbestos|\bacm\b|hazard|\bbags?\b|sanitary|napkin|grease'
POLY = ['6 mil poly', 'polyethylene sheeting', 'poly sheeting', 'fire retardant poly', 'plastic sheeting']
POLY_AVOID = r'\bbags?\b|glove|tape|tarp|vapor barrier|under ?slab'
RENT_OTHER = r'storage|spider|scaffold|lift|trailer|toilet|fence|office|barricade|generator|power'
ABATE_AVOID = r'disposal|\bbags?\b|glove|poly|hepa|monitor|test|survey|notification|cartridge|suit|coverall'


def haul(cy, rule):
    """Debris by the pull of a {box} CY container, or by the CY where the haul is priced so."""
    return ('haul', HAUL, lambda p: cy(p) / p['box'], 'ea', rule + ', one pull per {box} CY box',
            {'avoid': HAUL_AVOID, 'alt': [(cy, 'cy')]})


def disposal(lb, cy, rule):
    return ('disposal', DISPOSAL, lb, 'lb', rule, {'avoid': DISPOSAL_AVOID, 'alt': [(cy, 'cy')]})


def ppe(per_day_rule='{crew} workers'):
    """Respirator cartridges and disposable suits per unit of measure: a pair and two suits per worker per crew day."""
    return [
        ('cartridge', ['p100 cartridge', 'hepa cartridge', 'respirator cartridge', 'respirator filter'], lambda p: p['crew'] / p['per_day'], 'ea',
         'a pair of cartridges per worker per day, ' + per_day_rule + ' doing {per_day} units a day'),
        ('suit', ['disposable coverall', 'protective coverall', 'disposable suit', 'hooded coverall'], lambda p: 2.0 * p['crew'] / p['per_day'], 'ea',
         'two suits per worker per day'),
        ('glove', ['nitrile gloves', 'disposable gloves', 'nitrile glove'], lambda p: 2.0 * p['crew'] / p['per_day'], 'ea', 'two pairs per worker per day'),
    ]


RECIPES = [
    # ═══ 01 general conditions and temporary works ═══════════════════════════════════════════════════════════════════
    R('rg_temp_fence_rental', 'Temporary fence rental, {months} months: {fence}', 'general conditions', 'linear',
      r'temp(?:orary)?\.? (?:construction |site |jobsite |chain[- ]?link )?fenc|fence rental|construction fence|panel fence', [
          ('fence', ['temporary fence rental', 'temporary construction fence rental', 'construction fence rental', 'temp fence rental',
                     'temporary chain link fence', 'temporary fence'], lambda p: p['months'], 'lf',
           'rental per LF per month for {months} months (by the panel-month: one {spacing} ft panel per {spacing} LF)',
           {'avoid': r'gate|stand|base|clamp|screen|sign|sandbag|install|delivery|removal', 'prefer': r'rent',
            'alt': [(lambda p: p['months'] * 4.0 / p['spacing'], 'week')]}),
          ('stand', ['fence stand', 'panel stand', 'fence base', 'fence foot', 'temporary fence base'], lambda p: 1.0 / p['spacing'] * 1.05, 'ea',
           'one stand at each joint of {spacing} ft panels + 5% for ends', {'avoid': r'gate|sign'}),
          ('clamp', ['fence clamp', 'panel clamp', 'coupler clamp', 'fence coupler'], lambda p: 2.0 / p['spacing'], 'ea', 'two clamps at each panel joint'),
          ('sandbag', ['sandbag', 'sand bag', 'fence ballast', 'stand weight'], lambda p: 2.0 / p['spacing'], 'ea', 'two sandbags on each stand'),
          ('brace', ['fence brace', 'stay brace', 'panel brace'], lambda p: 0.25 / p['spacing'], 'ea', 'a wind brace on every 4th panel'),
          ('screen', ['windscreen', 'wind screen', 'privacy screen', 'fence screen', 'fence scrim', 'fence fabric'], 1.05, 'lf',
           'screen along the run + 5% laps', {'avoid': r'urinal|projection|insect|bird|silt|window'}),
          ('tie', ['zip tie', 'cable tie', 'nylon tie', 'screen tie'], 2.0, 'ea', 'screen ties at 12" top and bottom'),
          ('gate', ['temporary fence gate', 'fence gate', 'swing gate', 'rolling gate', 'vehicle gate'], lambda p: 1.0 / p['gate_lf'], 'ea',
           'one gate per {gate_lf} LF of fence', {'avoid': r'valve|hinge|latch|wood|ornamental'}),
          ('sign', ['no trespassing sign', 'construction site sign', 'hard hat area sign', 'fence sign'], 0.01, 'ea', 'a warning sign every 100 LF'),
          ('install', ['temporary fence installation', 'fence install and remove', 'fence delivery', 'fence setup'], 1.0, 'lf',
           'deliver, install and remove once', {'avoid': RENT, 'role': SUB, 'alt': [(0.02, 'hr')]}),
      ], {'months': P(6, 'Rental duration', 'months', MONTHS_READ),
          'spacing': P(12, 'Panel length', 'ft', (r"(\d{1,2})\s*(?:'|ft)\s*(?:long\s*)?panels?", r"\d\s*(?:'|ft)?\s*x\s*(\d{1,2})\s*(?:'|ft)?\s*(?:fence\s*)?panel")),
          'gate_lf': P(300, 'Fence per gate', 'LF')}),

    R('rg_temp_fence_panels', 'Temporary fence panels, owned: {panel}', 'general conditions', 'linear',
      r'fence panel|panel fence|temporary fence', [
          ('panel', ['temporary fence panel', 'chain link fence panel', 'construction fence panel', 'fence panel'], lambda p: 1.0 / p['spacing'] * 1.02, 'ea',
           'one {spacing} ft panel per {spacing} LF + 2% damaged', {'avoid': RENT + r'|stand|base|clamp|gate|screen|install'}),
          ('stand', ['fence stand', 'panel stand', 'fence base', 'fence foot'], lambda p: 1.0 / p['spacing'] * 1.05, 'ea', 'one stand at each panel joint + ends',
           {'avoid': r'gate|sign'}),
          ('clamp', ['fence clamp', 'panel clamp', 'coupler clamp'], lambda p: 2.0 / p['spacing'], 'ea', 'two clamps at each joint'),
          ('sandbag', ['sandbag', 'sand bag', 'stand weight'], lambda p: 2.0 / p['spacing'], 'ea', 'two sandbags on each stand'),
          ('screen', ['windscreen', 'wind screen', 'privacy screen', 'fence screen'], 1.05, 'lf', 'screen + 5% laps', {'avoid': r'urinal|projection|insect|bird|silt'}),
          ('tie', ['zip tie', 'cable tie', 'nylon tie'], 2.0, 'ea', 'screen ties at 12" top and bottom'),
          ('gate', ['temporary fence gate', 'fence gate', 'swing gate'], lambda p: 1.0 / p['gate_lf'], 'ea', 'one gate per {gate_lf} LF', {'avoid': r'valve|hinge|latch'}),
          ('install', ['temporary fence installation', 'fence install and remove', 'fence setup'], 1.0, 'lf', 'install and remove once',
           {'avoid': RENT, 'role': SUB, 'alt': [(0.02, 'hr')]}),
      ], {'spacing': P(12, 'Panel length', 'ft', (r"(\d{1,2})\s*(?:'|ft)\s*(?:long\s*)?panels?", r"\d\s*(?:'|ft)?\s*x\s*(\d{1,2})\s*(?:'|ft)?\s*(?:fence\s*)?panel")),
          'gate_lf': P(300, 'Fence per gate', 'LF')}),

    R('rg_portable_toilet', 'Portable toilet, {months} months: {toilet}', 'general conditions', 'count',
      r'portable toilet|porta[- ]?(?:john|potty)|chemical toilet|portable restroom|restroom trailer|toilet rental', [
          ('toilet', ['portable toilet rental', 'portable toilet', 'porta john', 'portable restroom', 'chemical toilet'], lambda p: p['months'] * 4.0, 'week',
           'one unit for {months} months (a month is 4 billing weeks); an item priced each is taken as per month',
           {'avoid': r'service|hand ?wash|sink|delivery|paper|sanitizer|tie', 'alt': [(lambda p: p['months'], 'ea')]}),
          ('service', ['portable toilet service', 'pump out service', 'toilet service', 'extra service'], lambda p: p['months'] * 4.33 * p['per_week'], 'ea',
           '{per_week} service(s) a week, 4.33 weeks a month'),
          ('handwash', ['hand wash station', 'handwash station', 'hand washing station', 'portable sink'], lambda p: p['months'] * 2.0, 'week',
           'one hand wash station per two toilets', {'alt': [(lambda p: p['months'] * 0.5, 'ea')]}),
          ('sanitizer', ['hand sanitizer refill', 'hand sanitizer', 'sanitizer refill'], lambda p: p['months'] * 4.33, 'ea', 'a refill each week'),
          ('paper', ['toilet paper', 'toilet tissue roll', 'jumbo roll tissue'], lambda p: p['months'] * 4.33 * 2.0, 'ea', 'two rolls a week',
           {'avoid': r'dispenser|holder'}),
          ('delivery', ['portable toilet delivery', 'delivery and pickup', 'toilet delivery', 'drop off and pickup'], 1, 'ea', 'one delivery and pickup per unit'),
          ('tiedown', ['toilet tie down', 'tie down kit', 'tie down strap'], 1, 'ea', 'one tie-down against wind'),
      ], {'months': P(12, 'Rental duration', 'months', MONTHS_READ),
          'per_week': P(1, 'Services per week', 'per week', (r'(\d)\s*x\s*(?:per\s*|a\s*)?(?:wk|week)',))}),

    R('rg_dumpster_pull', 'Dumpster pull, {box} yd: {haul}', 'general conditions', 'count',
      r'dumpster|roll[- ]?off|container haul|debris haul|\d{2}\s*-?\s*(?:yd|yard)\b', [
          ('haul', HAUL, 1, 'ea', 'one haul (pull, dump and return) per pull; priced per CY: {box} CY',
           {'avoid': HAUL_AVOID, 'alt': [(lambda p: p['box'], 'cy')]}),
          ('disposal', DISPOSAL + ['overweight fee', 'tonnage'], lambda p: p['tons'], 'ton', '{tons} tons in a {box} yd box of mixed debris',
           {'avoid': DISPOSAL_AVOID}),
          ('rent', ['dumpster rental', 'roll off rental', 'dumpster daily rent', 'container rental'], lambda p: p['days'], 'day', '{days} days on site between pulls',
           {'avoid': RENT_OTHER}),
          ('fuel', ['fuel surcharge', 'environmental fee', 'recovery fee'], 1, 'ea', 'one surcharge per haul'),
          ('permit', ['dumpster permit', 'street use permit', 'right of way permit', 'encroachment permit'], lambda p: 1.0 / p['per_permit'], 'ea',
           'one placement permit per {per_permit} pulls', {'avoid': r'building permit'}),
          ('pad', ['ground protection mat', 'dumpster pad', 'plywood 4x8', 'plywood'], lambda p: 64.0 / p['per_permit'], 'sf',
           'two 4x8 sheets under the rollers per placement', {'avoid': r'form|plyform|subfloor|sheathing|t&g'}),
      ], {'box': P(30, 'Container size', 'CY', BOX_READ), 'tons': P(4, 'Weight per pull', 'tons'),
          'days': P(7, 'Days between pulls', 'days'), 'per_permit': P(10, 'Pulls per placement', 'pulls')}),

    R('rg_dumpster_month', 'Dumpster service per month, {pulls} pulls: {haul}', 'general conditions', 'count',
      r'dumpster|roll[- ]?off|container haul|debris haul|\d{2}\s*-?\s*(?:yd|yard)\b', [
          ('haul', HAUL, lambda p: p['pulls'], 'ea', '{pulls} pulls a month; priced per CY: {box} CY a pull',
           {'avoid': HAUL_AVOID, 'alt': [(lambda p: p['pulls'] * p['box'], 'cy')]}),
          ('rent', ['dumpster rental', 'roll off rental', 'dumpster monthly rent', 'container rental'], 4.0, 'week', 'the box on site all month (4 billing weeks)',
           {'avoid': RENT_OTHER}),
          ('disposal', DISPOSAL + ['overweight fee', 'tonnage'], lambda p: p['pulls'] * p['tons'], 'ton', '{tons} tons a pull', {'avoid': DISPOSAL_AVOID}),
          ('fuel', ['fuel surcharge', 'environmental fee', 'recovery fee'], lambda p: p['pulls'], 'ea', 'one surcharge per haul'),
          ('permit', ['dumpster permit', 'street use permit', 'right of way permit'], 1, 'ea', 'right-of-way permit renewed monthly', {'avoid': r'building permit'}),
          ('tarp', ['container tarp', 'dumpster tarp', 'tarp'], 1 / 6.0, 'ea', 'a tarp replaced every 6 months'),
          ('lock', ['dumpster lock', 'container lock', 'padlock'], 1 / 12.0, 'ea', 'a lock a year'),
      ], {'pulls': P(4, 'Pulls per month', 'pulls', (r'(\d{1,2})\s*(?:pulls?|hauls?|swaps?)',)), 'box': P(30, 'Container size', 'CY', BOX_READ),
          'tons': P(4, 'Weight per pull', 'tons')}),

    R('rg_temp_power', 'Temporary power per month: {power}', 'general conditions', 'count',
      r'temp(?:orary)?\.? (?:power|electric)|temp(?:orary)? (?:service )?pole|power pole|spider box|construction power', [
          ('power', ['temporary power', 'temporary electric service', 'temp power', 'construction power', 'temporary power usage'], 4.0, 'week',
           'service and usage for one month (4 billing weeks); an item priced each is one month',
           {'avoid': r'pole|spider|box|cord|light|generator|install|hookup|connection|panel|cable', 'alt': [(1, 'ea')]}),
          ('pole', ['temporary power pole', 'temp power pole', 'meter pole', 'temporary service pole'], lambda p: 1.0 / p['months'], 'ea',
           'one service pole over {months} months'),
          ('hookup', ['temporary power hookup', 'utility connection fee', 'temp power install', 'service connection'], lambda p: 1.0 / p['months'], 'ea',
           'connect and remove once over {months} months', {'role': SUB}),
          ('spider', ['spider box', 'power distribution box', 'temporary distribution panel', 'portable power distribution'], lambda p: p['boxes'] * 4.0, 'week',
           '{boxes} distribution boxes rented all month; owned boxes spread over {months} months',
           {'alt': [(lambda p: p['boxes'] / p['months'], 'ea')]}),
          ('cord', ['extension cord', 'sow cord', '10/3 cord', '12/3 cord'], lambda p: p['boxes'] * 200.0 / p['months'], 'lf',
           'two 100 ft cords per box, replaced once over {months} months', {'avoid': r'reel|light|string|gfci'}),
          ('gfci', ['portable gfci', 'gfci cord', 'in-line gfci', 'gfci adapter'], lambda p: p['boxes'] * 2.0 / p['months'], 'ea',
           'two portable GFCIs per box over the job'),
          ('feeder', ['temporary feeder cable', 'so cable', 'cam lock cable', 'feeder cable'], lambda p: p['feeder'] / p['months'], 'lf',
           '{feeder} ft of feeder from the pole to the boxes, once over the job', {'avoid': r'\bcat|coax|thhn|data'}),
          ('generator', ['generator rental', 'towable generator', 'portable generator'], lambda p: p['gen_days'], 'day',
           '{gen_days} generator days a month for early work and outages'),
          ('fuel', ['diesel fuel', 'generator fuel', 'gasoline'], lambda p: p['gen_days'] * 8.0, 'gal', 'a gallon an hour, 8 hours a generator day'),
      ], {'months': P(12, 'Job duration', 'months', MONTHS_READ), 'boxes': P(2, 'Distribution boxes', 'ea'),
          'feeder': P(150, 'Feeder run', 'ft'), 'gen_days': P(2, 'Generator days', 'days a month')}),

    R('rg_temp_lighting', 'Temporary lighting: {string}', 'general conditions', 'area',
      r'light string|string light|temp(?:orary)? light|construction light', [
          ('string', ['temporary light string', 'string light', 'temp lighting string', 'light string', 'construction string light'],
           lambda p: 1.0 / p['spacing'] * 1.1, 'lf', 'strings {spacing} ft apart + 10% drops and turns', {'avoid': r'bulb|lamp|tower|guard'}),
          ('lamp', ['led lamp', 'led bulb', 'light bulb', 'lamp 100w'], lambda p: 1.0 / p['spacing'] / 10.0 * 1.1, 'ea',
           'a lamp every 10 ft of string + 10% replacements', {'avoid': r'fixture|string|tower|troffer'}),
          ('guard', ['lamp guard', 'bulb guard', 'cage guard'], lambda p: 1.0 / p['spacing'] / 10.0, 'ea', 'a guard on each lamp'),
          ('cord', ['extension cord', 'sow cord', '12/3 cord'], 0.025, 'lf', 'one 100 ft cord feeding each 4000 SF', {'avoid': r'reel|gfci|string'}),
          ('hanger', ['cable tie', 'zip tie', 's hook', 'tie wire'], lambda p: 1.0 / p['spacing'] / 8.0, 'ea', 'hang the string every 8 ft'),
      ], {'spacing': P(20, 'String spacing', 'ft', SPACING_FT_READ)}),

    R('rg_scaffold_bay', 'Frame scaffold per bay, {lifts} lifts, {weeks} weeks: {frame}', 'general conditions', 'count', r'scaffold', [
        ('frame', ['scaffold frame', 'frame scaffold', 'walk through frame', 'walkthrough frame', 'scaffolding frame', 'scaffold rental'],
         lambda p: p['lifts'] * p['weeks'], 'week', 'one 5 ft frame per lift per 7 ft bay in a run (end frame shared) for {weeks} weeks; owned: {lifts} frames',
         {'avoid': r'plank|brace|jack|pin|guard|toe|net|caster|sill|tie|erect|baker|rolling|inspection', 'alt': [(lambda p: p['lifts'], 'ea')]}),
        ('brace', ['cross brace', 'scaffold brace', 'cross bracing'], lambda p: 2.0 * p['lifts'] * p['weeks'], 'week', 'two cross braces per lift per bay',
         {'alt': [(lambda p: 2.0 * p['lifts'], 'ea')], 'avoid': r'bridging|stud|joist'}),
        ('plank', ['scaffold plank', 'aluminum plank', 'scaffold board', 'walk board'], lambda p: 3.0 * p['decks'] * p['weeks'], 'week',
         'three 7 ft planks across the frame on {decks} decked lifts', {'alt': [(lambda p: 3.0 * p['decks'], 'ea')], 'avoid': r'floor|vinyl|lvt|siding'}),
        ('jack', ['screw jack', 'scaffold base plate', 'leveling jack', 'base plate'], lambda p: 2.0 * p['weeks'], 'week', 'two jacks per bay (the end shared)',
         {'alt': [(2.0, 'ea')], 'avoid': r'column|anchor|post'}),
        ('pin', ['coupling pin', 'scaffold pin', 'toggle pin', 'gravity lock'], lambda p: 2.0 * p['lifts'] * p['weeks'], 'week', 'two pins per lift per bay',
         {'alt': [(lambda p: 2.0 * p['lifts'], 'ea')]}),
        ('guard', ['scaffold guardrail', 'scaffold guard rail', 'guardrail post', 'end guard'], lambda p: 2.0 * p['weeks'], 'week',
         'top and mid rail on the open face of the top deck', {'alt': [(2.0, 'ea')], 'avoid': r'pipe handrail|w-beam|highway|cable'}),
        ('toe', ['toe board', 'toeboard', 'toe board clamp'], lambda p: 1.0 * p['weeks'], 'week', 'a toe board on the working deck', {'alt': [(1.0, 'ea')]}),
        ('sill', ['mud sill', 'scaffold sill', 'sill plank', '2x10'], 3.0, 'lf', 'an 18" sill under each of two legs, reset once',
         {'avoid': r'stud|joist|plate|sill seal|sill gasket'}),
        ('tie', ['scaffold tie', 'tie-in anchor', 'scaffold wall tie', 'wall tie in'], lambda p: p['lifts'] / 3.0, 'ea',
         'a tie to the building every 3 lifts per bay', {'avoid': r'veneer|brick|masonry|form|snap|zip|cable'}),
        ('net', ['debris netting', 'scaffold netting', 'safety netting', 'scaffold sheeting'], lambda p: p['lifts'] * 6.5 * 7.0 * 1.1, 'sf',
         'netting over the face: 7 ft x 6.5 ft per lift + 10% laps', {'avoid': r'insect|bird|basketball|golf'}),
        ('erect', ['scaffold erect and dismantle', 'erect and dismantle', 'scaffold erection', 'scaffold labor'], lambda p: p['lifts'], 'ea',
         'erect and dismantle per lift per bay (1.5 crew-hours by the hour)', {'avoid': RENT, 'role': SUB, 'alt': [(lambda p: p['lifts'] * 1.5, 'hr')]}),
    ], {'lifts': P(3, 'Lifts', 'lifts', (r'(\d{1,2})\s*lifts?',)), 'weeks': P(8, 'Rental', 'weeks', WEEKS_READ),
        'decks': P(2, 'Decked lifts', 'lifts')}),

    R('rg_site_trailer', 'Field office per month: {trailer}', 'general conditions', 'count',
      r'office trailer|site trailer|field office|job ?site trailer|mobile office|construction trailer|job trailer', [
          ('trailer', ['field office trailer rental', 'office trailer rental', 'job site trailer', 'mobile office', 'construction trailer', 'field office'],
           4.0, 'week', 'one month (4 billing weeks); an item priced each is one month',
           {'avoid': r'delivery|setup|set up|steps|ramp|furniture|skirting|tie|storage|anchor|cleaning', 'alt': [(1, 'ea')]}),
          ('delivery', ['trailer delivery', 'office trailer delivery', 'delivery and return', 'trailer setup', 'set up and block'],
           lambda p: 2.0 / p['months'], 'ea', 'delivery and return spread over {months} months'),
          ('anchor', ['trailer tie down', 'tie down', 'trailer anchor', 'blocking and leveling'], lambda p: 1.0 / p['months'], 'ea', 'tie-downs once over the job'),
          ('steps', ['trailer steps', 'ada ramp', 'ramp rental', 'steps rental', 'stair unit'], 4.0, 'week', 'steps or ramp all month',
           {'avoid': r'tread|pan|stringer|nosing|handrail', 'alt': [(lambda p: 1.0 / p['months'], 'ea')]}),
          ('skirting', ['trailer skirting', 'skirting'], lambda p: 144.0 / p['months'], 'lf', 'skirt a 12 x 60 ft trailer once (144 LF)'),
          ('furniture', ['office furniture rental', 'furniture package', 'plan table', 'desk rental'], 4.0, 'week', 'one furniture package all month',
           {'alt': [(1, 'ea')]}),
          ('internet', ['internet service', 'phone and internet', 'wifi hotspot', 'cellular hotspot'], 4.0, 'week', 'one month of service',
           {'alt': [(1, 'ea')]}),
          ('supplies', ['office supplies', 'printer supplies', 'toner', 'copy paper'], 1, 'ea', 'a month of office supplies'),
          ('water', ['drinking water', 'bottled water', 'water delivery', 'water cooler rental'], 4, 'ea', 'four 5 gal jugs a month'),
          ('power', ['trailer power hookup', 'electrical hookup', 'power connection'], lambda p: 1.0 / p['months'], 'ea', 'connect power once', {'role': SUB}),
          ('extinguisher', ['fire extinguisher 10 lb', 'fire extinguisher abc', 'fire extinguisher'], lambda p: 2.0 / p['months'], 'ea',
           'two extinguishers over the job', {'avoid': r'cabinet|bracket|sign|inspection'}),
          ('firstaid', ['first aid kit', 'first aid station', 'eyewash station'], lambda p: 1.0 / p['months'], 'ea', 'one first aid station'),
          ('clean', ['trailer cleaning', 'office cleaning', 'janitorial service'], 4, 'ea', 'weekly cleaning; priced by the month: one month',
           {'role': SUB, 'alt': [(4.0, 'week')]}),
      ], {'months': P(12, 'Job duration', 'months', MONTHS_READ)}),

    R('rg_storage_container', 'Storage container per month: {container}', 'general conditions', 'count',
      r'storage container|shipping container|storage trailer|storage box', [
          ('container', ['storage container rental', 'storage container', 'shipping container', 'storage trailer'], 4.0, 'week',
           'one month (4 billing weeks); an item priced each is one month', {'avoid': r'delivery|lock|shelving|pad', 'alt': [(1, 'ea')]}),
          ('delivery', ['container delivery', 'delivery and pickup', 'delivery and return'], lambda p: 2.0 / p['months'], 'ea',
           'delivery and pickup over {months} months'),
          ('lock', ['container lock', 'shrouded padlock', 'lock box', 'padlock'], lambda p: 1.0 / p['months'], 'ea', 'one lock over the job'),
          ('shelving', ['steel shelving', 'storage rack', 'shelving unit'], lambda p: 2.0 / p['months'], 'ea', 'two shelving units over the job',
           {'avoid': r'wire shelf|closet'}),
          ('pad', ['#57 stone', 'crushed stone', 'gravel'], lambda p: 8.0 * 20.0 * 0.5 / 27.0 / p['months'], 'cy', '8 x 20 ft pad 6" deep, once over the job',
           {'avoid': r'pea|decorative|bag|riprap'}),
      ], {'months': P(12, 'Job duration', 'months', MONTHS_READ)}),

    R('rg_barricade', 'Barricades, {weeks} weeks: {barricade}', 'general conditions', 'linear',
      r'barricade|jersey barrier|water[- ]?filled barrier|pedestrian barrier|crowd control', [
          ('barricade', ['pedestrian barricade', 'barricade rental', 'water filled barrier', 'crowd control barricade', 'type iii barricade', 'barricade'],
           lambda p: p['weeks'] / p['spacing'], 'week', 'one {spacing} ft section per {spacing} LF for {weeks} weeks; owned: one section + 5%',
           {'avoid': r'light|tape|sign|sandbag|cone|battery|setup', 'alt': [(lambda p: 1.05 / p['spacing'], 'ea')]}),
          ('light', ['barricade light', 'warning light', 'flasher light', 'led barricade light'], lambda p: 0.5 / p['spacing'], 'ea', 'a light on every other section'),
          ('battery', ['6 volt battery', 'lantern battery', 'barricade battery'], lambda p: 0.5 / p['spacing'] * p['weeks'] / 4.0, 'ea',
           'a battery per light a month', {'avoid': r'drill|tool|charger'}),
          ('sandbag', ['sandbag', 'sand bag', 'barricade ballast'], lambda p: 2.0 / p['spacing'], 'ea', 'two per section'),
          ('sign', ['sidewalk closed sign', 'detour sign', 'warning sign', 'construction ahead sign'], 0.02, 'ea', 'a sign every 50 LF'),
          ('cone', ['traffic cone', 'traffic drum', 'channelizer', 'delineator'], 0.04, 'ea', 'a cone or drum every 25 LF'),
          ('tape', ['caution tape', 'barricade tape', 'danger tape'], 1.1, 'lf', 'tape along the run + 10% wraps'),
          ('setup', ['barricade setup', 'traffic control setup', 'barricade delivery'], lambda p: 1.0 / p['spacing'], 'ea', 'set, move and remove each section',
           {'role': SUB}),
      ], {'spacing': P(8, 'Section length', 'ft', (r"(\d{1,2})\s*(?:'|ft)\s*(?:long\s*)?(?:barricade|section|barrier)",)),
          'weeks': P(12, 'Duration', 'weeks', WEEKS_READ)}),

    R('rg_project_signs', 'Project sign and postings: {sign}', 'general conditions', 'count',
      r'project sign|job ?site sign|construction sign|site sign', [
          ('sign', ['project sign', 'job site sign', 'construction project sign', 'site sign 4x8'], 1, 'ea', 'one project sign',
           {'avoid': r'post|bolt|safety|stop|closed|detour|trespass|hard hat'}),
          ('post', ['4x4x10 post', 'treated 4x4', 'sign post', '4x4 post'], 2, 'ea', 'two posts', {'avoid': r'fence|rail|pipe|mailbox|cap'}),
          ('concrete', ['concrete mix 80 lb', 'post mix', 'fast setting concrete'], 4, 'ea', 'two bags per post'),
          ('bolt', ['carriage bolt', 'lag screw', 'hex bolt'], 6, 'ea', 'three bolts per post'),
          ('safety', ['safety sign', 'hard hat area sign', 'ppe required sign', 'no trespassing sign'], lambda p: p['signs'], 'ea',
           '{signs} safety signs on the fence and gates'),
          ('poster', ['osha poster', 'labor law poster', 'job site poster'], 1, 'ea', 'one set of required postings'),
          ('board', ['posting board', 'permit box', 'plan box'], 1, 'ea', 'one weatherproof board for permits and postings'),
          ('firstaid', ['first aid kit', 'first aid station'], 1, 'ea', 'one kit at the posting board'),
          ('wayfinding', ['site logistics sign', 'emergency contact sign', 'directional sign'], 2, 'ea', 'emergency contact and delivery signs'),
      ], {'signs': P(10, 'Safety signs', 'ea')}),

    R('rg_progress_clean', 'Progress cleaning, {weeks} weeks: {clean}', 'general conditions', 'area',
      r'construction clean|progress clean|rough clean|clean ?up labor|janitorial|periodic clean', [
          ('clean', ['progress cleaning', 'construction cleaning', 'rough clean', 'construction cleanup labor', 'cleanup labor'], 1.0, 'sf',
           'priced per SF of floor for the job; by the hour: {hrs_ksf} hr per 1000 SF a week for {weeks} weeks',
           {'avoid': r'final|window|carpet|duct|brick|masonry|cleaner\b|solution|chemical|rag|broom|trailer|office',
            'role': SUB, 'alt': [(lambda p: p['hrs_ksf'] / 1000.0 * p['weeks'], 'hr')]}),
          ('bag', ['contractor bag', 'contractor trash bag', 'debris bag', 'trash bag 42 gal'], 1 / 200.0, 'ea', 'a bag per 200 SF over the job',
           {'avoid': r'asbestos|disposal bag|sand'}),
          ('compound', ['sweeping compound', 'floor sweep', 'sweep compound'], 1 / 1000.0, 'ea', 'one 50 lb bag or box per 1000 SF over the job'),
          ('broom', ['push broom', 'broom', 'dust pan', 'shovel'], 1 / 2500.0, 'ea', 'a broom or shovel per 2500 SF'),
          ('vac', ['shop vac', 'wet dry vacuum'], 1 / 20000.0, 'ea', 'a shop vacuum per 20000 SF', {'avoid': RENT + r'|hepa'}),
          ('can', ['trash can 32 gal', 'rolling bin', 'trash cart', 'debris cart'], 1 / 5000.0, 'ea', 'a cart per 5000 SF'),
      ], {'weeks': P(26, 'Duration', 'weeks', WEEKS_READ), 'hrs_ksf': P(1.0, 'Cleaning labor', 'hr per 1000 SF a week')}),

    R('rg_final_clean', 'Final cleaning: {clean}', 'general conditions', 'area',
      r'final clean|post[- ]construction clean|turnover clean', [
          ('clean', ['final cleaning', 'final clean', 'post construction cleaning', 'final construction clean'], 1.0, 'sf',
           'priced per SF of floor; by the hour: {hrs_ksf} hr per 1000 SF', {'role': SUB, 'alt': [(lambda p: p['hrs_ksf'] / 1000.0, 'hr')]}),
          ('glass', ['window cleaning', 'glass cleaning', 'window washing'], lambda p: p['glass'], 'sf', 'both faces of {glass} SF of glass per SF of floor',
           {'role': SUB}),
          ('finish', ['floor finish', 'floor wax', 'floor polish'], lambda p: p['coats'] * p['resilient'] / 2000.0, 'gal',
           '{coats} coats at 2000 SF a gallon on the resilient share ({resilient})'),
          ('stripper', ['floor stripper', 'wax stripper', 'finish stripper'], lambda p: p['resilient'] / 1000.0, 'gal', 'strip once at 1000 SF a gallon'),
          ('cleaner', ['all purpose cleaner', 'neutral cleaner', 'glass cleaner', 'degreaser'], 1 / 2500.0, 'gal', 'a gallon of concentrate per 2500 SF'),
          ('rags', ['wiping rags', 'cleaning rags', 'shop rags', 'microfiber cloth'], 1 / 1000.0, 'ea', 'a bag or box of rags per 1000 SF'),
          ('blade', ['razor blade', 'scraper blade', 'razor scraper'], 1 / 1000.0, 'ea', 'a pack of blades per 1000 SF', {'avoid': r'floor scraper|saw'}),
          ('scrubber', ['floor scrubber rental', 'auto scrubber rental', 'floor machine rental', 'burnisher rental'], lambda p: p['resilient'] / 8000.0, 'day',
           'a machine day per 8000 SF of hard floor'),
          ('bag', ['contractor bag', 'trash bag', 'contractor trash bag'], 1 / 500.0, 'ea', 'a bag per 500 SF', {'avoid': r'asbestos|disposal bag|sand'}),
      ], {'hrs_ksf': P(8, 'Cleaning labor', 'hr per 1000 SF'), 'glass': P(0.15, 'Glass', 'SF per SF of floor'),
          'coats': P(2, 'Floor finish coats', 'coats', (r'(\d)\s*coats?',)), 'resilient': P(0.4, 'Resilient floor share', 'x')}),

    R('rg_mobilization', 'Mobilization, lump sum: {mob}', 'general conditions', 'count', r'mobiliz|\bmob\b|move[- ]in', [
        ('mob', ['mobilization', 'mobilize', 'mob and demob', 'move in'], 1, 'ea', 'one lump sum', {'role': SUB}),
        ('demob', ['demobilization', 'demobilize', 'move out'], 1, 'ea', 'one lump sum', {'role': SUB}),
        ('equip', ['equipment delivery', 'lowboy', 'equipment transport', 'delivery charge', 'freight'], lambda p: p['trips'], 'ea',
         '{trips} equipment moves in and out'),
        ('permit', ['building permit', 'permit fee', 'permits'], 1, 'ea', 'one permit allowance', {'avoid': r'dumpster|street|right of way'}),
        ('bond', ['performance bond', 'payment and performance bond', 'bond premium'], 1, 'ea', 'one bond premium'),
        ('insurance', ['builders risk insurance', 'builders risk', 'liability insurance'], 1, 'ea', 'one policy for the job'),
        ('layout', ['construction layout', 'construction staking', 'survey layout', 'surveying'], 1, 'ea', 'initial layout', {'role': SUB}),
        ('plan', ['site specific safety plan', 'safety plan', 'swppp', 'storm water plan'], 1, 'ea', 'plans submitted before start'),
    ], {'trips': P(2, 'Equipment moves', 'trips')}),

    R('silt_fence', 'Silt fence: {fence}', 'sitework', 'linear', r'silt fence|sediment fence', [
        ('fence', ['silt fence', 'sediment fence', 'geotextile silt fence'], 1.1, 'lf', 'run + 5% laps + 5% ends turned uphill',
         {'avoid': r'stake|staple|removal|maintenance|wire backing|install'}),
        ('stake', ['silt fence stake', 'hardwood stake', 'wood stake', 'stake'], lambda p: 1.0 / p['spacing'], 'ea', 'stakes at {spacing} ft',
         {'avoid': r'survey|lath|tent|landscape edging'}),
        ('backing', ['wire backing', 'woven wire', 'fence wire mesh', 'welded wire fence'], 1.05, 'lf', 'wire backing on reinforced runs + 5%'),
        ('staple', ['silt fence staple', 'fence staple', 'hog ring', 'zip tie'], lambda p: 3.0 / p['spacing'], 'ea', 'three fasteners per stake'),
        ('trench', ['trencher rental', 'slit trencher rental', 'trencher'], 1 / 1500.0, 'day', 'a trencher day per 1500 LF of 6" x 6" toe trench'),
        ('maintenance', ['silt fence maintenance', 'sediment removal', 'erosion control maintenance'], 1.0, 'lf', 'clean out once over the job', {'role': SUB}),
        ('removal', ['silt fence removal', 'remove silt fence', 'erosion control removal'], 1.0, 'lf', 'remove at final stabilization', {'role': SUB}),
    ], {'spacing': P(6, 'Stake spacing', 'ft', SPACING_FT_READ)}),

    R('rg_filter_sock', 'Filter sock {dia}": {sock}', 'general conditions', 'linear',
      r'filter sock|compost sock|silt sock|sediment log|wattle|fiber roll|erosion (?:control )?sock|sediment tube', [
          ('sock', ['compost filter sock', 'filter sock', 'silt sock', 'erosion control sock', 'sediment log', 'straw wattle', 'fiber roll'], 1.05, 'lf',
           'run + 5% overlaps at joints', {'avoid': r'stake|removal|maintenance'}),
          ('stake', ['hardwood stake', 'wood stake', 'stake'], lambda p: 1.0 / p['spacing'], 'ea', 'stakes at {spacing} ft', {'avoid': r'survey|lath|tent'}),
          ('maintenance', ['sediment removal', 'erosion control maintenance', 'sock maintenance'], 1.0, 'lf', 'clean out once', {'role': SUB}),
          ('removal', ['sock removal', 'erosion control removal', 'filter sock removal'], 1.0, 'lf', 'cut open and spread at final stabilization',
           {'role': SUB}),
      ], {'dia': P(12, 'Sock diameter', 'in', (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:compost |filter |silt )?(?:sock|log|wattle|roll|tube)',)),
          'spacing': P(10, 'Stake spacing', 'ft', SPACING_FT_READ)}),

    R('rg_dust_barrier', 'Dust barrier {height} ft: {poly}', 'general conditions', 'linear',
      r'dust barrier|dust partition|dust wall|containment wall|poly barrier|dust curtain', [
          ('poly', ['fire retardant poly', 'fr poly', 'polyethylene sheeting', '6 mil poly', 'poly sheeting', 'plastic sheeting'],
           lambda p: p['height'] * (1.0 + p['waste'] / 100.0), 'sf', '{height} ft high + {waste}% laps and turns', {'avoid': POLY_AVOID}),
          ('pole', ['dust barrier pole', 'spring loaded pole', 'barrier pole', 'telescoping pole'], lambda p: 1.0 / p['spacing'], 'ea', 'poles at {spacing} ft'),
          ('door', ['zipper door', 'zip door', 'adhesive zipper'], lambda p: 1.0 / p['door_lf'], 'ea', 'a zipper door per {door_lf} LF'),
          ('tape', ['poly tape', 'sheathing tape', 'duct tape', 'painters tape'], 2.4, 'lf', 'tape at floor and ceiling + laps'),
          ('mat', ['sticky mat', 'tacky mat', 'adhesive walk-off mat'], lambda p: 1.0 / p['door_lf'], 'ea', 'a sticky mat at each door'),
          ('scrubber', ['air scrubber rental', 'negative air machine rental', 'hepa air scrubber'], lambda p: p['weeks'] / p['scrub_lf'], 'week',
           'one air scrubber per {scrub_lf} LF of barrier for {weeks} weeks'),
      ], {'height': P(10, 'Barrier height', 'ft', HEIGHT_READ), 'spacing': P(5, 'Pole spacing', 'ft', SPACING_FT_READ),
          'waste': P(15, 'Laps and waste', '%'), 'door_lf': P(40, 'Barrier per door', 'LF'), 'weeks': P(8, 'Duration', 'weeks', WEEKS_READ),
          'scrub_lf': P(100, 'Barrier per air scrubber', 'LF')}),

    R('rg_floor_protection', 'Floor protection: {board}', 'general conditions', 'area',
      r'floor protection|protection board|hardboard|floor shield|surface protection', [
          ('board', ['floor protection board', 'floor protection', 'protection board', 'hardboard', 'temporary floor protection'], 1.1, 'sf',
           'floor area + 10% laps and cuts', {'avoid': r'tape|film|jamb|corner|siding|pegboard'}),
          ('tape', ['seam tape', 'floor protection tape', 'duct tape'], 0.45, 'lf', 'seams on 3 ft rolls and the perimeter'),
          ('film', ['carpet protection film', 'surface protection film', 'adhesive protection film'], lambda p: p['carpet'] * 1.1, 'sf',
           'film on the carpet share ({carpet}) + 10%'),
          ('jamb', ['door jamb protector', 'jamb protector', 'frame protector'], 1 / 200.0, 'ea', 'one opening protected per 200 SF'),
      ], {'carpet': P(0.3, 'Carpet share', 'x')}),

    R('rg_safety_rail', 'Perimeter cable guardrail: {cable}', 'general conditions', 'linear',
      r'wire rope|guardrail cable|safety cable|perimeter (?:guard|protection|cable)|fall protection rail|stanchion', [
          ('cable', ['wire rope', 'guardrail cable', 'safety cable', 'galvanized cable', 'steel cable'], 2.1, 'lf', 'top and mid cable + 5% for turns',
           {'avoid': r'clip|clamp|thimble|turnbuckle|tie|\bcat|coax|thhn|data|electrical|railing'}),
          ('post', ['stanchion', 'guardrail post', 'safety rail post', 'perimeter post'], lambda p: 1.0 / p['spacing'], 'ea', 'posts at {spacing} ft',
           {'avoid': r'scaffold|pipe rail|fence|sign|mailbox'}),
          ('anchor', ['wedge anchor', 'concrete anchor', 'powder actuated fastener', 'expansion anchor'], lambda p: 2.0 / p['spacing'], 'ea', 'two anchors per post',
           {'avoid': ANCHOR_AVOID}),
          ('clip', ['wire rope clip', 'cable clamp', 'cable clip'], lambda p: 12.0 / p['run'], 'ea', 'three clips at each end of both cables per {run} ft run'),
          ('thimble', ['wire rope thimble', 'thimble'], lambda p: 4.0 / p['run'], 'ea', 'a thimble at each cable end'),
          ('turnbuckle', ['turnbuckle'], lambda p: 2.0 / p['run'], 'ea', 'one per cable per run'),
          ('flag', ['safety flag', 'warning flag', 'flagging'], 1 / 6.0, 'ea', 'a flag every 6 ft on the top cable'),
          ('toe', ['toe board', 'toeboard', '2x4x16'], 1.05, 'lf', 'toe board where people work below + 5%', {'avoid': r'clamp|stud grade'}),
      ], {'spacing': P(8, 'Post spacing', 'ft', SPACING_FT_READ), 'run': P(100, 'Run between ends', 'ft')}),

    # ═══ 02 demolition and abatement ════════════════════════════════════════════════════════════════════════════════
    R('rg_demo_partition', 'Partition demolition: {demo}', 'demolition', 'area',
      r'selective (?:interior )?demo|interior demo|(?:partition|wall|stud|drywall|gyp\w*)\s+(?:demo|remov)|(?:demo\w*|remov\w*)\s+(?:of\s+)?(?:existing\s+)?(?:partition|wall|stud|drywall)', [
          ('demo', ['selective interior demolition', 'selective demolition', 'interior demolition', 'partition demolition', 'wall demolition', 'remove partition'],
           1.0, 'sf', 'priced per SF of wall (one face); by the hour: {hrs_sf} hr per SF',
           {'avoid': r'abat|asbestos|lead|concrete|slab|roof|ceiling|floor|carpet|tile|blade|haul|dumpster|masonry|cmu|door',
            'role': SUB, 'alt': [(lambda p: p['hrs_sf'], 'hr')]}),
          haul(lambda p: 1.0 / p['sf_cy'], '1 CY of loose debris per {sf_cy} SF of stud-and-board wall'),
          disposal(6.0, lambda p: 1.0 / p['sf_cy'], 'about 6 lb per SF: two layers of 5/8" board and the studs'),
          ('poly', POLY, 0.5, 'sf', 'floor protection and dust curtain, 0.5 SF per SF of wall', {'avoid': POLY_AVOID}),
          ('blade', ['reciprocating saw blade', 'demolition blade', 'recip blade', 'saw blade demo'], 1 / 150.0, 'ea', 'a blade per 150 SF',
           {'avoid': r'diamond|circular|concrete|wood cutting'}),
          ('bag', ['contractor bag', 'debris bag', 'contractor trash bag'], 1 / 40.0, 'ea', 'a bag per 40 SF of small debris', {'avoid': r'asbestos|sand'}),
          ('safe', ['make safe', 'electrical make safe', 'cap and make safe', 'disconnect and cap'], 1 / 300.0, 'ea',
           'make safe one circuit or device per 300 SF of wall', {'role': SUB}),
      ], {'hrs_sf': P(0.035, 'Demolition labor', 'hr per SF'), 'sf_cy': P(100, 'Wall per CY of debris', 'SF'), 'box': P(30, 'Container size', 'CY', BOX_READ)}),

    R('rg_demo_ceiling', 'Ceiling demolition: {demo}', 'demolition', 'area',
      r'ceiling\s+(?:demo|remov)|(?:demo\w*|remov\w*)\s+(?:of\s+)?(?:existing\s+)?(?:acoustical\s+|act\s+|suspended\s+|drywall\s+|gyp\w*\s+)?ceiling', [
          ('demo', ['ceiling demolition', 'ceiling removal', 'remove acoustical ceiling', 'act removal', 'remove ceiling'], 1.0, 'sf',
           'priced per SF of ceiling; by the hour: {hrs_sf} hr per SF', {'avoid': r'abat|asbestos|haul|dumpster|lift', 'role': SUB,
                                                                         'alt': [(lambda p: p['hrs_sf'], 'hr')]}),
          ('fixture', ['light fixture removal', 'remove light fixture', 'fixture removal'], 1 / 64.0, 'ea', 'a fixture per 64 SF (8 x 8 ft layout)',
           {'role': SUB, 'alt': [(0.5 / 64.0, 'hr')]}),
          haul(lambda p: 1.0 / p['sf_cy'], '1 CY of loose tile and grid per {sf_cy} SF'),
          disposal(1.5, lambda p: 1.0 / p['sf_cy'], 'about 1.5 lb per SF of tile and grid'),
          ('lift', ['scissor lift rental', 'lift rental', 'baker scaffold rental', 'rolling scaffold rental'], 1 / 1500.0, 'day', 'a lift day per 1500 SF'),
          ('poly', POLY, 1.0, 'sf', 'floor protection under the work', {'avoid': POLY_AVOID}),
          ('bag', ['contractor bag', 'debris bag', 'contractor trash bag'], 1 / 60.0, 'ea', 'a bag per 60 SF', {'avoid': r'asbestos|sand'}),
      ], {'hrs_sf': P(0.015, 'Demolition labor', 'hr per SF'), 'sf_cy': P(250, 'Ceiling per CY of debris', 'SF'), 'box': P(30, 'Container size', 'CY', BOX_READ)}),

    R('rg_demo_flooring', 'Flooring removal: {demo}', 'demolition', 'area',
      r'(?:floor\w*|carpet|vct|tile|vinyl|lvt|resilient)\s+(?:demo|remov)|(?:demo\w*|remov\w*)\s+(?:of\s+)?(?:existing\s+)?(?:floor|carpet|vct|tile|vinyl|lvt|resilient)', [
          ('demo', ['flooring removal', 'floor covering removal', 'carpet removal', 'vct removal', 'floor tile removal', 'remove flooring'], 1.0, 'sf',
           'priced per SF of floor; by the hour: {hrs_sf} hr per SF', {'avoid': r'asbestos|\bacm\b|abat|blade|scraper|haul|dumpster', 'role': SUB,
                                                                        'alt': [(lambda p: p['hrs_sf'], 'hr')]}),
          ('scraper', ['floor scraper rental', 'ride on scraper rental', 'walk behind scraper rental'], 1 / 2500.0, 'day', 'a scraper day per 2500 SF'),
          ('blade', ['floor scraper blade', 'scraper blade', 'razor blade'], 1 / 500.0, 'ea', 'a blade per 500 SF'),
          ('remover', ['adhesive remover', 'carpet adhesive remover', 'mastic remover'], 1 / 300.0, 'gal', 'adhesive residue at 300 SF a gallon'),
          ('grinder', ['floor grinder rental', 'concrete grinder rental'], 1 / 3000.0, 'day', 'grind high spots, a day per 3000 SF'),
          ('base', ['base removal', 'cove base removal', 'remove base'], lambda p: p['perim'], 'lf', 'base along {perim} LF of wall per SF of floor', {'role': SUB}),
          haul(lambda p: 1.0 / p['sf_cy'], '1 CY of loose flooring per {sf_cy} SF'),
          disposal(2.5, lambda p: 1.0 / p['sf_cy'], 'about 2.5 lb per SF of flooring and adhesive'),
          ('bag', ['contractor bag', 'debris bag', 'contractor trash bag'], 1 / 80.0, 'ea', 'a bag per 80 SF', {'avoid': r'asbestos|sand'}),
      ], {'hrs_sf': P(0.012, 'Removal labor', 'hr per SF'), 'perim': P(0.2, 'Perimeter per SF of room', 'LF'),
          'sf_cy': P(150, 'Floor per CY of debris', 'SF'), 'box': P(30, 'Container size', 'CY', BOX_READ)}),

    R('rg_demo_roofing', 'Roof tear-off, {layers} layer(s): {demo}', 'demolition', 'area',
      r'tear[- ]?off|roof\w*\s+(?:demo|remov)|(?:demo\w*|remov\w*)\s+(?:of\s+)?(?:existing\s+)?roof', [
          ('demo', ['roof tear off', 'tear-off', 'roof removal', 'remove roofing', 'roof demolition'], 1.0, 'sf',
           'priced per SF or square of roof for the first layer; by the hour: {hrs_sf} hr per SF per layer',
           {'avoid': r'additional|extra layer|haul|dumpster|tarp|chute', 'role': SUB, 'alt': [(lambda p: p['hrs_sf'] * p['layers'], 'hr')]}),
          ('extra', ['additional layer tear off', 'extra layer removal', 'additional layer'], lambda p: p['layers'] - 1, 'sf', 'each layer past the first',
           {'role': SUB}),
          haul(lambda p: p['layers'] / p['sf_cy'], '1 CY of loose roofing per {sf_cy} SF per layer, {layers} layer(s)'),
          disposal(lambda p: 3.0 * p['layers'], lambda p: p['layers'] / p['sf_cy'], 'about 300 lb per square per layer'),
          ('tarp', ['roof tarp', 'poly tarp', 'temporary dry-in', 'tarp'], 0.1, 'sf', 'dry-in tarps on 10% of the open roof', {'avoid': r'dumpster|container'}),
          ('chute', ['debris chute rental', 'trash chute rental', 'roofing chute'], 1 / 2000.0, 'day', 'a chute day per 2000 SF'),
          ('magnet', ['magnetic sweeper', 'nail magnet', 'magnet sweeper'], 1 / 20000.0, 'ea', 'a magnetic sweeper per 20000 SF'),
          ('ground', ['ground protection mat', 'plywood 4x8', 'plywood'], 0.02, 'sf', 'protect landscaping and walks at the chute',
           {'avoid': r'form|plyform|subfloor|t&g'}),
      ], {'layers': P(1, 'Layers', 'layers', (r'(\d)\s*(?:layers?|plies|ply)\b',)), 'hrs_sf': P(0.015, 'Tear-off labor', 'hr per SF per layer'),
          'sf_cy': P(60, 'Roof per CY of debris', 'SF'), 'box': P(30, 'Container size', 'CY', BOX_READ)}),

    R('rg_saw_cut', 'Saw cutting {depth}" deep: {saw}', 'demolition', 'linear', r'saw[- ]?cut|concrete sawing|flat saw|slab saw', [
        ('saw', ['saw cutting', 'saw cut', 'sawcut', 'concrete sawing', 'flat sawing'], 1.0, 'lf', 'priced per LF at {depth}"; by the hour: {lfin_hr} LF-inches an hour',
         {'avoid': r'blade|joint sealant|rental', 'role': SUB, 'alt': [(lambda p: p['depth'] / p['lfin_hr'], 'hr')]}),
        ('blade', ['diamond blade', 'diamond saw blade', 'concrete saw blade', '14 in diamond blade'], lambda p: p['depth'] / p['blade_life'], 'ea',
         'a blade per {blade_life} LF-inches of cut', {'avoid': r'reciprocating|recip|circular|wood|tile saw|metal cutting'}),
        ('saw_rent', ['walk behind saw rental', 'concrete saw rental', 'flat saw rental', 'cut-off saw rental'], lambda p: p['depth'] / p['lfin_hr'] / 8.0, 'day',
         'saw days at {lfin_hr} LF-inches an hour'),
        ('vac', ['slurry vacuum rental', 'wet vac rental', 'wet vacuum rental'], lambda p: p['depth'] / p['lfin_hr'] / 8.0, 'day', 'slurry pickup alongside the saw'),
        ('paint', ['marking paint', 'inverted marking paint', 'layout paint'], 1 / 300.0, 'ea', 'a can per 300 LF of layout'),
    ], {'depth': P(4, 'Cut depth', 'in', DEPTH_IN_READ + THICK_READ), 'lfin_hr': P(60, 'Cutting rate', 'LF-inches an hour'),
        'blade_life': P(2000, 'Blade life', 'LF-inches')}),

    R('rg_concrete_removal', 'Concrete removal {thick}" thick: {demo}', 'demolition', 'area',
      r'concrete\s+(?:demo|remov|break)|slab\s+(?:demo|remov)|(?:demo\w*|remov\w*|break\w*)\s+(?:of\s+|and\s+remov\w*\s+)?(?:existing\s+)?(?:concrete|slab|sidewalk)', [
          ('demo', ['concrete removal', 'slab removal', 'slab demolition', 'concrete demolition', 'break and remove concrete', 'remove concrete'], 1.0, 'sf',
           'priced per SF at {thick}"; by the CY or the hour', {'avoid': r'haul|disposal|recycl|saw|breaker|rental', 'role': SUB,
                                                                'alt': [(lambda p: p['thick'] / 12.0 / 27.0, 'cy'), (lambda p: p['thick'] * 0.008, 'hr')]}),
          ('breaker', ['jackhammer rental', 'breaker rental', 'demolition hammer rental', 'hydraulic breaker rental'], lambda p: p['thick'] / 4.0 / p['sf_day'], 'day',
           'breaker days at {sf_day} SF a day of 4" slab'),
          ('loader', ['skid steer rental', 'compact track loader rental', 'skid steer'], lambda p: 1.0 / p['sf_day'], 'day', 'a loader day per {sf_day} SF'),
          ('saw', ['saw cutting', 'saw cut', 'sawcut'], 0.2, 'lf', 'perimeter and panel cuts: 1 LF per 5 SF', {'avoid': r'blade|rental', 'role': SUB}),
          ('haul', ['concrete haul off', 'dump truck', 'trucking', 'haul off', 'dumpster haul'], lambda p: p['thick'] / 12.0 / 27.0 * p['swell'] / p['load'], 'ea',
           'a load per {load} CY of broken concrete at {swell} swell', {'avoid': HAUL_AVOID, 'alt': [(lambda p: p['thick'] / 12.0 / 27.0 * p['swell'], 'cy')]}),
          ('disposal', ['concrete recycling', 'concrete disposal', 'clean concrete dump fee'] + DISPOSAL, lambda p: p['thick'] / 12.0 * 150.0, 'lb',
           '150 lb per CF of concrete', {'avoid': DISPOSAL_AVOID, 'alt': [(lambda p: p['thick'] / 12.0 / 27.0, 'cy')]}),
          ('wheel', ['abrasive cut off wheel', 'cut-off wheel', 'cutoff wheel'], 1 / 200.0, 'ea', 'cut the reinforcing: a wheel per 200 SF'),
      ], {'thick': P(4, 'Slab thickness', 'in', THICK_READ), 'sf_day': P(400, 'Breaking rate', 'SF a day'),
          'swell': P(1.5, 'Swell factor', 'x'), 'load': P(10, 'Truck load', 'CY')}),

    R('rg_abate_floor_tile', 'ACM floor tile and mastic abatement: {bag}', 'demolition', 'area',
      r'asbestos|\bacm\b|abate|disposal bag|mastic remov', [
          ('bag', ['asbestos disposal bag', '6 mil disposal bag', 'labeled disposal bag', 'asbestos waste bag'], 2 / 40.0, 'ea',
           'tile and mastic from 40 SF per labeled 6 mil bag, double-bagged'),
          ('abate', ['asbestos floor tile removal', 'acm floor tile abatement', 'floor tile abatement', 'vat removal', 'asbestos floor tile and mastic'],
           1.0, 'sf', 'priced per SF of floor; by the hour: {hrs_sf} hr per SF', {'avoid': ABATE_AVOID + r'|pipe|tsi|ceiling|plaster', 'role': SUB,
                                                                                 'alt': [(lambda p: p['hrs_sf'], 'hr')]}),
          ('poly', POLY, lambda p: p['layers'] * p['poly_sf'], 'sf', '{layers} layer(s), {poly_sf} SF of critical barriers and wall poly per SF of floor',
           {'avoid': POLY_AVOID}),
          ('water', ['amended water', 'surfactant', 'wetting agent'], 1 / 400.0, 'gal', 'wet methods: a gallon of concentrate per 400 SF'),
          ('remover', ['mastic remover', 'low odor mastic remover', 'adhesive remover'], 1 / 150.0, 'gal', 'mastic at 150 SF a gallon'),
          ('hepa', ['hepa vacuum rental', 'hepa vacuum', 'hepa vac'], lambda p: 1.0 / p['per_day'], 'day', 'a HEPA vacuum each crew day of {per_day} SF'),
          ('negair', ['negative air machine', 'negative air unit', 'hepa air filtration', 'air scrubber rental'], lambda p: 1.0 / p['per_day'], 'day',
           'a negative air machine each crew day'),
      ] + ppe() + [
          ('tape', ['duct tape', 'poly tape'], 0.2, 'lf', 'seal poly seams and barriers'),
          ('monitor', ['asbestos air monitoring', 'air monitoring', 'air sampling', 'project monitoring', 'industrial hygienist'], lambda p: 1.0 / p['per_day'], 'day',
           'a technician each crew day', {'role': SUB, 'alt': [(lambda p: 8.0 / p['per_day'], 'hr'), (lambda p: 1.0 / p['per_day'], 'ea')]}),
          ('clearance', ['clearance air test', 'clearance sampling', 'final clearance', 'pcm clearance'], lambda p: 1.0 / p['area'], 'ea',
           'one clearance per {area} SF work area', {'role': SUB}),
          ('disposal', ['asbestos disposal', 'acm disposal', 'asbestos waste disposal', 'landfill asbestos'], 1 / 150.0, 'cy', 'a CY of bagged waste per 150 SF',
           {'role': SUB, 'alt': [(2.5, 'lb')]}),
          ('notice', ['asbestos notification', 'state notification fee', 'abatement permit'], lambda p: 1.0 / p['area'], 'ea', 'one notification per {area} SF project'),
      ], {'hrs_sf': P(0.05, 'Abatement labor', 'hr per SF'), 'layers': P(1, 'Poly layers', 'layers', (r'(\d)\s*(?:layers?|ply)\b',)),
          'poly_sf': P(0.6, 'Poly per SF of floor', 'SF'), 'per_day': P(600, 'Crew production', 'SF a day'), 'crew': P(4, 'Crew', 'workers'),
          'area': P(2000, 'Work area per clearance', 'SF')}),

    R('rg_abate_pipe', 'ACM pipe insulation abatement by glovebag: {glovebag}', 'demolition', 'linear',
      r'glove ?bag|pipe insulation abate|tsi (?:removal|abate)|asbestos pipe', [
          ('glovebag', ['glovebag', 'glove bag', 'glovebag 6 mil'], lambda p: 1.1 / p['bag_lf'], 'ea', 'a glovebag per {bag_lf} LF + 10% at fittings'),
          ('abate', ['pipe insulation abatement', 'asbestos pipe insulation removal', 'tsi removal', 'acm pipe insulation removal'], 1.0, 'lf',
           'priced per LF of pipe; by the hour: {hrs_lf} hr per LF', {'avoid': ABATE_AVOID, 'role': SUB, 'alt': [(lambda p: p['hrs_lf'], 'hr')]}),
          ('poly', POLY, 2.0, 'sf', 'a drop sheet under the pipe, 2 SF per LF', {'avoid': POLY_AVOID}),
          ('water', ['amended water', 'surfactant', 'wetting agent'], 1 / 100.0, 'gal', 'a gallon of concentrate per 100 LF'),
          ('encapsulant', ['lockdown encapsulant', 'bridging encapsulant', 'penetrating encapsulant', 'encapsulant'], 1 / 100.0, 'gal',
           'encapsulate the bare pipe and cut ends, 100 LF a gallon'),
          ('wrap', ['wettable cloth', 'lagging cloth', 'rewettable wrap'], 0.1, 'sf', 'seal the cut ends of insulation left in place'),
          ('smoke', ['smoke tube', 'smoke test tube'], lambda p: 1.0 / p['bag_lf'], 'ea', 'smoke-test each glovebag'),
          ('bag', ['asbestos disposal bag', '6 mil disposal bag', 'labeled disposal bag'], 0.1, 'ea', 'a labeled bag per 10 LF'),
          ('hepa', ['hepa vacuum rental', 'hepa vacuum', 'hepa vac'], lambda p: 1.0 / p['per_day'], 'day', 'a HEPA vacuum each crew day of {per_day} LF'),
      ] + ppe() + [
          ('monitor', ['asbestos air monitoring', 'air monitoring', 'air sampling', 'industrial hygienist'], lambda p: 1.0 / p['per_day'], 'day',
           'a technician each crew day', {'role': SUB, 'alt': [(lambda p: 8.0 / p['per_day'], 'hr')]}),
          ('disposal', ['asbestos disposal', 'acm disposal', 'asbestos waste disposal'], 1 / 50.0, 'cy', 'a CY of bagged waste per 50 LF',
           {'role': SUB, 'alt': [(2.0, 'lb')]}),
      ], {'hrs_lf': P(0.15, 'Abatement labor', 'hr per LF'), 'bag_lf': P(6, 'Pipe per glovebag', 'LF'),
          'per_day': P(150, 'Crew production', 'LF a day'), 'crew': P(2, 'Crew', 'workers')}),

    R('rg_abate_containment', 'ACM ceiling or plaster abatement in full containment: {negair}', 'demolition', 'area',
      r'negative air|decon(?:tamination)? unit|asbestos|\bacm\b|abate', [
          ('negair', ['negative air machine', 'negative air unit', 'hepa air filtration unit', 'neg air machine'], lambda p: p['machines'] / p['per_day'], 'day',
           '{machines} machines running each crew day of {per_day} SF (4 air changes an hour)', {'avoid': r'filter|prefilter|duct'}),
          ('abate', ['asbestos ceiling removal', 'acm ceiling abatement', 'asbestos plaster removal', 'sprayed acoustical ceiling removal',
                     'fireproofing abatement'], 1.0, 'sf', 'priced per SF; by the hour: {hrs_sf} hr per SF',
           {'avoid': ABATE_AVOID + r'|pipe|tsi|floor tile|vat', 'role': SUB, 'alt': [(lambda p: p['hrs_sf'], 'hr')]}),
          ('poly', POLY, lambda p: p['layers'] * p['poly_sf'], 'sf', '{layers} layers on floors and walls, {poly_sf} SF per SF of ceiling',
           {'avoid': POLY_AVOID}),
          ('decon', ['decontamination unit', 'decon unit', 'shower decon rental'], lambda p: 1.0 / p['per_day'], 'day', 'a three-stage decon each crew day'),
          ('filter', ['hepa filter', 'prefilter', 'negative air filter'], lambda p: p['machines'] * 3.0 / p['area'], 'ea',
           'prefilters and a HEPA change per machine per {area} SF'),
          ('adhesive', ['spray adhesive', 'poly adhesive'], 1 / 500.0, 'ea', 'a can per 500 SF of poly', {'avoid': r'carpet|flooring|construction adhesive'}),
          ('tape', ['duct tape', 'poly tape'], 0.5, 'lf', 'seal seams and critical barriers'),
          ('water', ['amended water', 'surfactant', 'wetting agent'], 1 / 200.0, 'gal', 'a gallon of concentrate per 200 SF'),
          ('encapsulant', ['lockdown encapsulant', 'encapsulant', 'bridging encapsulant'], 1 / 300.0, 'gal', 'lockdown on the cleaned substrate, 300 SF a gallon'),
          ('hepa', ['hepa vacuum rental', 'hepa vacuum', 'hepa vac'], lambda p: 1.0 / p['per_day'], 'day', 'a HEPA vacuum each crew day'),
          ('lift', ['baker scaffold rental', 'rolling scaffold rental', 'scissor lift rental'], lambda p: 1.0 / p['per_day'], 'day', 'a scaffold each crew day'),
          ('bag', ['asbestos disposal bag', '6 mil disposal bag', 'labeled disposal bag'], 1 / 20.0, 'ea', 'a labeled bag per 20 SF'),
      ] + ppe() + [
          ('monitor', ['asbestos air monitoring', 'air monitoring', 'air sampling', 'industrial hygienist'], lambda p: 1.0 / p['per_day'], 'day',
           'a technician each crew day', {'role': SUB, 'alt': [(lambda p: 8.0 / p['per_day'], 'hr')]}),
          ('clearance', ['clearance air test', 'clearance sampling', 'final clearance', 'tem clearance'], lambda p: 1.0 / p['area'], 'ea',
           'one clearance per {area} SF work area', {'role': SUB}),
          ('disposal', ['asbestos disposal', 'acm disposal', 'asbestos waste disposal'], 1 / 60.0, 'cy', 'a CY of bagged waste per 60 SF',
           {'role': SUB, 'alt': [(3.0, 'lb')]}),
      ], {'hrs_sf': P(0.08, 'Abatement labor', 'hr per SF'), 'layers': P(2, 'Poly layers', 'layers', (r'(\d)\s*(?:layers?|ply)\b',)),
          'poly_sf': P(2.0, 'Poly per SF of ceiling', 'SF'), 'per_day': P(400, 'Crew production', 'SF a day'), 'crew': P(5, 'Crew', 'workers'),
          'machines': P(2, 'Negative air machines', 'ea'), 'area': P(2000, 'Work area per clearance', 'SF')}),

    R('rg_demo_door', 'Remove door and frame: {demo}', 'demolition', 'count',
      r'(?:door|frame)\w*\s+(?:demo|remov)|(?:demo\w*|remov\w*)\s+(?:of\s+)?(?:existing\s+)?(?:door|hm frame|frame)', [
          ('demo', ['door and frame removal', 'remove door and frame', 'door removal', 'remove existing door', 'door demolition'], 1, 'ea',
           'one opening; by the hour: {hrs} hr', {'avoid': r'haul|dumpster|hardware salvage', 'role': SUB, 'alt': [(lambda p: p['hrs'], 'hr')]}),
          haul(lambda p: 0.25, '0.25 CY loose per door, frame and hardware'),
          disposal(150.0, lambda p: 0.25, 'about 150 lb: a hollow metal door, frame and hardware'),
          ('blade', ['metal cutting blade', 'reciprocating saw blade', 'demolition blade'], 0.25, 'ea', 'cut the frame anchors: a blade per 4 openings',
           {'avoid': r'diamond|circular|concrete'}),
          ('wheel', ['abrasive cut off wheel', 'cut-off wheel', 'cutoff wheel'], 0.5, 'ea', 'a wheel per two frames'),
          ('poly', POLY, 20.0, 'sf', 'protection at the opening', {'avoid': POLY_AVOID}),
      ], {'hrs': P(1.5, 'Removal labor', 'hr per opening'), 'box': P(30, 'Container size', 'CY', BOX_READ)}),

    R('rg_demo_masonry', 'Masonry wall demolition {thick}": {demo}', 'demolition', 'area',
      r'(?:masonry|cmu|block|brick)\s+(?:wall\s+)?(?:demo|remov)|(?:demo\w*|remov\w*)\s+(?:of\s+)?(?:existing\s+)?(?:masonry|cmu|block|brick)', [
          ('demo', ['masonry demolition', 'cmu wall demolition', 'block wall removal', 'brick removal', 'remove cmu wall'], 1.0, 'sf',
           'priced per SF of wall at {thick}"; by the hour', {'avoid': r'haul|dumpster|breaker|rental|veneer tie', 'role': SUB,
                                                             'alt': [(lambda p: p['thick'] * 0.012, 'hr')]}),
          ('breaker', ['demolition hammer rental', 'jackhammer rental', 'breaker rental', 'chipping hammer rental'], lambda p: p['thick'] / 8.0 / p['sf_day'], 'day',
           'hammer days at {sf_day} SF a day of 8" wall'),
          ('scaffold', ['baker scaffold rental', 'rolling scaffold rental', 'scaffold rental'], lambda p: 1.0 / p['sf_day'], 'day', 'a scaffold each work day'),
          ('shore', ['temporary shoring post', 'adjustable steel post', 'shoring post', 'shoring'], 0.01, 'ea', 'shore the structure above at openings: one per 100 SF'),
          ('saw', ['saw cutting', 'saw cut', 'sawcut'], 0.3, 'lf', 'clean cuts at the jambs and head of new openings', {'avoid': r'blade|rental', 'role': SUB}),
          haul(lambda p: p['thick'] / 12.0 / 27.0 * p['swell'], 'wall volume x {swell} swell'),
          disposal(lambda p: p['thick'] * 7.0, lambda p: p['thick'] / 12.0 / 27.0 * p['swell'], 'about 7 lb per SF per inch of hollow masonry'),
          ('poly', POLY, 1.0, 'sf', 'dust curtain and floor protection', {'avoid': POLY_AVOID}),
      ], {'thick': P(8, 'Wall thickness', 'in', THICK_READ), 'sf_day': P(200, 'Demolition rate', 'SF a day'),
          'swell': P(1.5, 'Swell factor', 'x'), 'box': P(30, 'Container size', 'CY', BOX_READ)}),

    R('rg_debris_haul', 'Debris haul-off per CY: {haul}', 'demolition', 'volume',
      r'haul[- ]?off|debris (?:haul|removal)|dumpster|roll[- ]?off', [
          ('haul', HAUL, lambda p: 1.0 / p['box'], 'ea', 'one pull per {box} CY of loose debris; priced per CY: 1 CY',
           {'avoid': HAUL_AVOID, 'alt': [(1.0, 'cy')]}),
          ('disposal', DISPOSAL, lambda p: p['tpcy'], 'ton', '{tpcy} tons per CY of mixed C&D debris', {'avoid': DISPOSAL_AVOID, 'alt': [(1.0, 'cy')]}),
          ('load', ['debris loading', 'loading labor', 'cleanup labor', 'demolition laborer'], lambda p: p['hrs_cy'], 'hr', '{hrs_cy} labor hours a CY to carry and load',
           {'role': 'labor'}),
          ('loader', ['skid steer rental', 'compact track loader rental', 'skid steer'], lambda p: 1.0 / p['cy_day'], 'day', 'a loader day per {cy_day} CY'),
          ('chute', ['debris chute rental', 'trash chute rental', 'debris chute'], lambda p: 1.0 / p['cy_day'], 'day', 'a chute day per {cy_day} CY from upper floors'),
          ('fuel', ['fuel surcharge', 'environmental fee', 'recovery fee'], lambda p: 1.0 / p['box'], 'ea', 'a surcharge per haul'),
      ], {'box': P(30, 'Container size', 'CY', BOX_READ), 'tpcy': P(0.25, 'Debris weight', 'tons per CY'),
          'hrs_cy': P(0.5, 'Loading labor', 'hr per CY'), 'cy_day': P(40, 'Loading rate', 'CY a day')}),

    # ═══ 05 miscellaneous metals ════════════════════════════════════════════════════════════════════════════════════
    R('rg_loose_lintel', 'Loose lintel per LF: {angle}', 'structural steel', 'linear', r'lintel|loose angle', [
        ('angle', ['loose lintel', 'steel lintel angle', 'lintel angle', 'steel angle lintel', 'angle lintel'], 1.05, 'lf',
         'lintel length + 5% cuts; by the pound at {plf} lb/ft', {'avoid': r'flash|weep|bolt|anchor|clip|primer|paint|galvaniz|precast|concrete|block',
                                                                   'alt': [(lambda p: p['plf'] * 1.05, 'lb')]}),
        ('galv', ['hot dip galvanizing', 'galvanizing', 'galvanize'], lambda p: p['plf'] * 1.05, 'lb', 'galvanized by the pound at {plf} lb/ft',
         {'avoid': r'paint|cold|primer|nail|screw|pipe|duct|sheet|wire|spray'}),
        ('primer', ['shop primer', 'rust inhibitive primer', 'red oxide primer', 'zinc rich primer'], 0.006, 'gal',
         'one shop coat: 1.5 SF of steel per LF at 250 SF a gallon', {'avoid': PRIMER_AVOID}),
        ('touch', ['cold galvanizing', 'galvanizing paint', 'zinc rich spray'], 0.002, 'gal', 'touch-up at cuts and welds'),
        ('shim', ['steel shim', 'bearing shim', 'shim plate'], 0.5, 'ea', 'two shims at each end of an 8 ft lintel'),
        ('bolt', ['machine bolt', 'a307 bolt', 'through bolt'], lambda p: (p['legs'] - 1) / 2.0, 'ea', 'back-to-back angles bolted at 24" when {legs} angles',
         {'avoid': r'anchor|a325|carriage|lag'}),
    ], {'plf': P(8.7, 'Angle weight', 'lb per ft', PLF_READ), 'legs': P(1, 'Angles side by side', 'angles', ((r'\bdouble angle|2\s*angles?|\(2\)', 2),))}),

    R('rg_picket_guardrail', 'Picket guardrail {height}": {rail}', 'structural steel', 'linear',
      r'picket (?:guard)?rail|picket railing|ornamental (?:guard)?rail|baluster rail|steel picket', [
          ('rail', ['steel picket guardrail', 'picket guardrail', 'picket railing', 'ornamental guardrail', 'steel guardrail'], 1.0, 'lf',
           'priced per LF of fabricated rail', {'avoid': r'post|bracket|flange|anchor|top rail|bottom rail|baluster only|picket only|w-beam|highway'}),
          ('top', ['top rail', 'cap rail', 'rail tube 1-1/2'], 1.05, 'lf', 'top rail + 5%', {'avoid': r'post|picket|track|ceiling|drapery|cabinet|headrail|chair|fence'}),
          ('bottom', ['bottom rail', 'bottom channel', 'flat bar 1/2 x 1-1/2'], 1.05, 'lf', 'bottom rail + 5%',
           {'avoid': r'post|picket|track|drapery|cabinet|headrail|fence'}),
          ('picket', ['steel picket', 'square bar 1/2', 'baluster', 'picket 1/2'], lambda p: 12.0 / p['gap'] * (p['height'] - 6.0) / 12.0 * 1.05, 'lf',
           'pickets at {gap}" o.c. (a 4" sphere cannot pass), {height}" high less 6" of rails, + 5%', {'avoid': r'fence|wood|vinyl|cedar'}),
          ('post', ['rail post', 'guardrail post', 'square tube post', 'steel post'], lambda p: 1.0 / p['spacing'], 'ea', 'posts at {spacing} ft',
           {'avoid': r'fence|cap|scaffold|sign|mailbox|stanchion|wood'}),
          ('plate', ['post base plate', 'rail base flange', 'base plate', 'mounting plate'], lambda p: 1.0 / p['spacing'], 'ea', 'one plate per post',
           {'avoid': r'column|scaffold'}),
          ('anchor', ['wedge anchor', 'expansion anchor', 'epoxy anchor', 'concrete anchor'], lambda p: 4.0 / p['spacing'], 'ea', 'four anchors per plate',
           {'avoid': ANCHOR_AVOID}),
          ('weld', ['welding rod', 'welding wire', 'e70 electrode', 'mig wire'], 0.5, 'lb', 'pickets and posts welded: about 0.5 lb a LF'),
          ('primer', ['shop primer', 'rust inhibitive primer', 'red oxide primer'], 0.02, 'gal', 'shop coat on about 5 SF of steel per LF at 250 SF a gallon',
           {'avoid': PRIMER_AVOID}),
          ('paint', ['industrial enamel', 'alkyd enamel', 'urethane enamel', 'enamel'], lambda p: p['coats'] * 0.02, 'gal', '{coats} finish coats',
           {'avoid': r'traffic|floor|wall|latex|appliance'}),
      ], {'height': P(42, 'Rail height', 'in', (r'(\d{2})\s*(?:"|in(?:ch)?)\s*(?:high|tall|h\b|guard)',)), 'gap': P(4.5, 'Picket spacing', 'in o.c.', SPACING_IN_READ),
          'spacing': P(5, 'Post spacing', 'ft', SPACING_FT_READ), 'coats': P(2, 'Finish coats', 'coats', (r'(\d)\s*coats?',))}),

    R('rg_steel_ton', 'Structural steel per ton: {steel}', 'structural steel', 'count',
      r'structural steel|steel erected|fabricated steel|steel framing|misc(?:ellaneous)?\.? (?:steel|metals?)|\bper ton\b', [
          ('steel', ['structural steel', 'fabricated structural steel', 'structural steel erected', 'steel framing', 'misc steel', 'miscellaneous metals'],
           lambda p: 2000.0 * (1.0 + p['waste'] / 100.0), 'lb', 'one ton by the ton, CWT or pound + {waste}% for mill lengths and drops',
           {'avoid': r'\bdeck|shear stud|joist|bolt|primer|anchor|grout|erection|crane|detail|galvaniz|stud|track|paint'}),
          ('bolt', ['a325 bolt', 'structural bolt', 'high strength bolt', 'tension control bolt', 'a490 bolt'], lambda p: p['bolts'], 'ea',
           '{bolts} high-strength bolt assemblies per ton', {'avoid': r'anchor|j-bolt|carriage|lag|machine|toggle'}),
          ('washer', ['hardened washer', 'f436 washer', 'direct tension indicator', 'dti washer'], lambda p: p['bolts'], 'ea', 'one washer or DTI per bolt'),
          ('primer', ['shop primer', 'structural steel primer', 'red oxide primer', 'gray metal primer'], lambda p: p['sf_ton'] / p['coverage'], 'gal',
           '{sf_ton} SF of surface per ton, one coat at {coverage} SF a gallon', {'avoid': PRIMER_AVOID}),
          ('touch', ['touch up primer', 'cold galvanizing', 'spray primer'], lambda p: p['sf_ton'] * 0.05 / p['coverage'], 'gal', 'field touch-up on 5% of the surface'),
          ('weld', ['welding rod', 'e70 electrode', 'welding wire', 'flux core wire'], lambda p: p['weld'], 'lb', '{weld} lb of field weld metal per ton'),
          ('shim', ['steel shim', 'shim pack', 'shim plate'], 2, 'ea', 'erection shims'),
          ('rod', ['anchor rod', 'anchor bolt', 'f1554 anchor rod'], lambda p: p['rods'], 'ea', '{rods} anchor rods per ton at column bases',
           {'avoid': r'wedge|sleeve|drop-in|epoxy|pemb'}),
          ('grout', ['non-shrink grout', 'nonshrink grout', 'base plate grout'], lambda p: p['rods'] / 4.0, 'ea', 'a 50 lb bag under each base plate (four rods)',
           {'avoid': r'tile|masonry|cmu|epoxy grout'}),
          ('crane', ['crane rental', 'hydraulic crane', 'mobile crane', 'crane with operator'], lambda p: p['crane_hr'], 'hr',
           '{crane_hr} crane hours a ton (8 to 10 picks an hour)'),
          ('detail', ['steel detailing', 'shop drawings', 'detailing'], 1.0, 'ton', 'detailing priced per ton', {'role': SUB}),
      ], {'waste': P(3, 'Mill and drop waste', '%'), 'bolts': P(20, 'Bolts', 'per ton'), 'sf_ton': P(250, 'Surface', 'SF per ton'),
          'coverage': P(300, 'Primer coverage', 'SF per gal'), 'weld': P(10, 'Field weld', 'lb per ton'), 'rods': P(1.5, 'Anchor rods', 'per ton'),
          'crane_hr': P(0.6, 'Crane', 'hr per ton')}),

    R('rg_ledger_angle', 'Shelf or ledger angle: {angle}', 'structural steel', 'linear', r'ledger angle|shelf angle|relieving angle|continuous angle|support angle', [
        ('angle', ['shelf angle', 'ledger angle', 'relieving angle', 'continuous angle', 'support angle'], 1.05, 'lf', 'run + 5% cuts; by the pound at {plf} lb/ft',
         {'avoid': r'bolt|anchor|clip|primer|paint|shim|galvaniz', 'alt': [(lambda p: p['plf'] * 1.05, 'lb')]}),
        ('anchor', ['wedge anchor', 'expansion anchor', 'epoxy anchor', 'concrete anchor', 'through bolt'], lambda p: 1.0 / p['spacing'], 'ea',
         'anchors at {spacing} ft', {'avoid': ANCHOR_AVOID}),
        ('washer', ['plate washer', 'slotted washer', 'square washer'], lambda p: 1.0 / p['spacing'], 'ea', 'a plate washer at each slotted hole'),
        ('shim', ['steel shim', 'shim plate', 'horseshoe shim'], lambda p: 1.0 / p['spacing'], 'ea', 'a shim stack at each anchor'),
        ('weld', ['welding rod', 'e70 electrode', 'welding wire'], 0.1, 'lb', 'splices and corner welds'),
        ('galv', ['hot dip galvanizing', 'galvanizing'], lambda p: p['plf'] * 1.05, 'lb', 'galvanized by the pound',
         {'avoid': r'paint|cold|primer|nail|screw|pipe|duct|sheet|wire|spray'}),
        ('touch', ['cold galvanizing', 'galvanizing paint', 'zinc rich spray'], 0.002, 'gal', 'touch-up at welds and cuts'),
    ], {'plf': P(9.8, 'Angle weight', 'lb per ft', PLF_READ), 'spacing': P(2, 'Anchor spacing', 'ft', SPACING_FT_READ)}),

    R('rg_jamb_frame', 'Door opening frame {width} x {height} ft: {channel}', 'structural steel', 'count',
      r'jamb (?:channel|angle|frame)|channel jamb|overhead door frame|door opening frame|opening frame', [
          ('channel', ['channel jamb', 'jamb channel', 'steel channel', 'c channel', 'channel c8'], lambda p: (2.0 * p['height'] + p['width']) * 1.05, 'lf',
           'two jambs and a head + 5%; by the pound at {plf} lb/ft', {'avoid': r'stud|track|furring|strut|drapery|bolt|anchor',
                                                                       'alt': [(lambda p: (2.0 * p['height'] + p['width']) * 1.05 * p['plf'], 'lb')]}),
          ('anchor', ['wedge anchor', 'expansion anchor', 'epoxy anchor', 'concrete anchor'], lambda p: (2.0 * p['height'] + p['width']) / 2.0, 'ea',
           'anchors at 24" o.c.', {'avoid': ANCHOR_AVOID}),
          ('shim', ['steel shim', 'shim plate'], 4, 'ea', 'shims at the base and head'),
          ('plate', ['base plate', 'bearing plate', 'steel plate'], 2, 'ea', 'a base plate under each jamb', {'avoid': r'embed|diamond|checker'}),
          ('weld', ['welding rod', 'e70 electrode', 'welding wire'], 1.0, 'lb', 'head-to-jamb welds and plates'),
          ('primer', ['shop primer', 'rust inhibitive primer', 'red oxide primer'], lambda p: (2.0 * p['height'] + p['width']) * 0.008, 'gal',
           'one coat on 2 SF of steel per LF at 250 SF a gallon', {'avoid': PRIMER_AVOID}),
      ], {'width': P(10, 'Opening width', 'ft', (r'(\d{1,2})\s*(?:\'|ft)?\s*[x×]\s*\d{1,2}\s*(?:\'|ft)?\s*(?:door|opening|od\b)',)),
          'height': P(10, 'Opening height', 'ft', (r'\d{1,2}\s*(?:\'|ft)?\s*[x×]\s*(\d{1,2})\s*(?:\'|ft)?\s*(?:door|opening|od\b)',)),
          'plf': P(11.5, 'Channel weight', 'lb per ft', PLF_READ)}),

    R('rg_roof_frame', 'Roof opening frame {width} x {length} ft: {angle}', 'structural steel', 'count',
      r'roof (?:opening )?frame|rtu frame|opening frame|roof opening|unit support frame', [
          ('angle', ['roof frame angle', 'angle frame', 'steel angle', 'angle l3x3', 'l4x4 angle'], lambda p: 2.0 * (p['width'] + p['length']) * 1.1, 'lf',
           'frame around the opening + 10% for laps onto the joists; by the pound at {plf} lb/ft',
           {'avoid': r'lintel|clip|bolt|anchor|shelf|ledger|bridging', 'alt': [(lambda p: 2.0 * (p['width'] + p['length']) * 1.1 * p['plf'], 'lb')]}),
          ('clip', ['clip angle', 'connection angle', 'shear tab'], 4, 'ea', 'a clip at each corner to the joists'),
          ('bolt', ['a325 bolt', 'structural bolt', 'machine bolt'], 8, 'ea', 'two bolts per clip', {'avoid': r'anchor|carriage|lag'}),
          ('screw', ['self drilling screw', 'tek screw', 'deck screw'], lambda p: 2.0 * (p['width'] + p['length']), 'ea', 'deck fastened to the frame at 12"',
           {'avoid': r'wood|drywall|trim'}),
          ('weld', ['welding rod', 'e70 electrode', 'welding wire'], 1.0, 'lb', 'frame and joist welds'),
          ('primer', ['shop primer', 'rust inhibitive primer', 'red oxide primer'], lambda p: 2.0 * (p['width'] + p['length']) * 0.004, 'gal',
           'one coat at 1 SF per LF', {'avoid': PRIMER_AVOID}),
      ], {'width': P(4, 'Opening width', 'ft'), 'length': P(6, 'Opening length', 'ft'), 'plf': P(4.9, 'Angle weight', 'lb per ft', PLF_READ)}),

    R('rg_grating', 'Bar grating: {grating}', 'structural steel', 'area', r'grating|bar grate|grate panel|catwalk', [
        ('grating', ['bar grating', 'steel grating', 'galvanized bar grating', 'welded bar grating', 'grating panel'], 1.08, 'sf',
         'area + 8% for cutouts; by the pound at {psf} lb per SF', {'avoid': r'clip|angle|band|trench|drain|inlet|frame|tread',
                                                                     'alt': [(lambda p: p['psf'] * 1.08, 'lb')]}),
        ('band', ['grating banding', 'band bar', 'banding'], lambda p: 2.0 / p['panel_w'] + 0.2, 'lf', 'banded edges of {panel_w} ft wide panels'),
        ('support', ['support angle', 'bearing angle', 'steel angle', 'angle l3x3'], lambda p: 2.0 / p['span'], 'lf',
         'bearing angles along both ends of a {span} ft span', {'avoid': r'clip|lintel|shelf'}),
        ('clip', ['grating clip', 'saddle clip', 'g clip', 'hold down clip'], lambda p: 4.0 / (p['panel_w'] * p['span']), 'ea', 'four clips per panel'),
        ('anchor', ['wedge anchor', 'expansion anchor', 'concrete anchor'], lambda p: 1.0 / p['span'], 'ea', 'angles anchored at 24"', {'avoid': ANCHOR_AVOID}),
        ('touch', ['cold galvanizing', 'galvanizing paint', 'zinc rich spray'], 0.003, 'gal', 'touch-up at field cuts'),
    ], {'psf': P(8, 'Grating weight', 'lb per SF', (r'(\d{1,2}(?:\.\d)?)\s*(?:psf|lb/sf|#/sf)',)), 'panel_w': P(3, 'Panel width', 'ft'),
        'span': P(4, 'Span', 'ft')}),

    R('rg_ships_ladder', 'Ship ladder {height} ft: {stringer}', 'structural steel', 'count',
      r"ship'?s? ladder|alternating tread|steep stair|ladder stair", [
          ('stringer', ['ship ladder stringer', 'channel stringer', 'stair stringer', 'steel channel', 'channel c8'], lambda p: 2.0 * p['height'] / 0.93 * 1.05, 'lf',
           'two stringers at 68 degrees ({height} ft / 0.93) + 5%', {'avoid': r'stud|track|furring|strut|drapery|pan'}),
          ('tread', ['grating stair tread', 'bar grating tread', 'checker plate tread', 'steel tread'], lambda p: p['height'] * 12.0 / 9.0, 'ea', 'a tread every 9" of rise',
           {'avoid': r'pan|rubber|vinyl|carpet|nosing|wood'}),
          ('rail', ['pipe handrail', 'handrail', 'pipe rail 1-1/2'], lambda p: 2.0 * p['height'] / 0.93 * 1.1, 'lf', 'rails both sides + 10% for returns',
           {'avoid': r'bracket|post|flange|fitting'}),
          ('clip', ['clip angle', 'tread clip', 'angle clip'], lambda p: p['height'] * 12.0 / 9.0 * 2.0, 'ea', 'a clip at each end of each tread'),
          ('bolt', ['a307 bolt', 'machine bolt', 'hex bolt'], lambda p: p['height'] * 12.0 / 9.0 * 4.0, 'ea', 'four bolts per tread',
           {'avoid': r'anchor|carriage|lag|a325'}),
          ('anchor', ['wedge anchor', 'expansion anchor', 'concrete anchor'], 8, 'ea', 'four anchors at the foot and four at the top', {'avoid': ANCHOR_AVOID}),
          ('primer', ['shop primer', 'rust inhibitive primer', 'red oxide primer'], lambda p: p['height'] * 0.03, 'gal', 'one coat', {'avoid': PRIMER_AVOID}),
          ('paint', ['industrial enamel', 'alkyd enamel', 'safety yellow paint'], lambda p: p['coats'] * p['height'] * 0.03, 'gal', '{coats} finish coats',
           {'avoid': r'traffic|floor|wall|latex'}),
      ], {'height': P(10, 'Rise', 'ft', HEIGHT_READ), 'coats': P(2, 'Finish coats', 'coats', (r'(\d)\s*coats?',))}),

    # ═══ 10 specialties ═════════════════════════════════════════════════════════════════════════════════════════════
    R('partition_stall', 'Toilet partition per stall: {stall}', 'specialties', 'count', r'toilet partition|toilet compartment|partition stall|restroom partition', [
        ('stall', ['toilet partition', 'toilet compartment', 'partition stall', 'phenolic toilet partition', 'hdpe toilet partition', 'powder coated toilet partition'],
         1, 'ea', 'one compartment (door, panel and pilaster)',
         {'avoid': r'hinge|latch|bracket|hook|shoe|headrail|screw|anchor|urinal|panel only|end panel|ceiling hung|ceiling-hung'}),
        ('panel', ['partition end panel', 'end panel', 'partition panel', 'side panel'], lambda p: 1.0 / p['stalls'], 'ea',
         'one more panel at the end of a run of {stalls}', {'avoid': r'door|pilaster|urinal|wall protection|operable'}),
        ('headrail', ['headrail', 'overhead brace', 'aluminum headrail'], lambda p: p['stall_w'] / 12.0 * 1.05, 'lf', 'across the {stall_w}" stall + 5%'),
        ('shoe', ['pilaster shoe', 'stainless pilaster shoe'], 1, 'ea', 'one shoe per pilaster'),
        ('floor_anchor', ['pilaster leveling bolt', 'floor anchor', 'sleeve anchor'], 2, 'ea', 'two floor anchors per pilaster'),
        ('bracket', ['continuous bracket', 'wall bracket', 'u-channel bracket', 'panel bracket'], 3, 'ea', 'panel-to-wall and panel-to-pilaster brackets'),
        ('hinge', ['partition hinge', 'toilet partition hinge', 'hinge set'], 1, 'ea', 'one hinge set per door', {'avoid': r'butt|door hinge 4|cabinet'}),
        ('latch', ['partition latch', 'slide latch', 'door latch with keeper'], 1, 'ea', 'one latch and keeper per door'),
        ('hook', ['coat hook with bumper', 'coat hook', 'door bumper'], 1, 'ea', 'one hook and bumper per door'),
        ('screw', ['tamper resistant screw', 'tamper screw', 'sex bolt', 'through bolt'], 16, 'ea', 'theft-proof fasteners at hardware and brackets'),
        ('toggle', ['toggle bolt', 'wall anchor', 'molly bolt'], 6, 'ea', 'two anchors per wall bracket', {'avoid': r'drywall screw|concrete'}),
        ('blocking', ['fire retardant blocking', 'wood blocking', '2x6 blocking', 'in-wall blocking'], 3.0, 'lf', 'blocking behind the brackets and headrail ends'),
    ], {'stall_w': P(36, 'Stall width', 'in', (r'(\d{2})\s*(?:"|in(?:ch)?)\s*(?:wide|stall)',)), 'stalls': P(3, 'Stalls in a run', 'stalls', (r'(\d{1,2})\s*stalls?',))}),

    R('rg_toilet_partition_ceiling', 'Ceiling-hung toilet partition: {stall}', 'specialties', 'count', r'ceiling[- ]hung|ceiling mounted partition', [
        ('stall', ['ceiling hung toilet partition', 'ceiling-hung partition', 'ceiling hung compartment', 'ceiling hung partition'], 1, 'ea',
         'one compartment hung from the structure', {'prefer': r'ceiling', 'avoid': r'hinge|latch|bracket|hook|rod|strut|screw|anchor|floor mounted|overhead braced'}),
        ('strut', ['strut channel', 'support channel', 'channel strut', 'steel angle'], lambda p: p['stall_w'] / 12.0 * 1.1, 'lf',
         'support channel above the ceiling across the {stall_w}" stall + 10%', {'avoid': r'lintel|shelf|ledger'}),
        ('rod', ['threaded rod', 'all thread rod', 'hanger rod'], lambda p: p['drop'] * 2.0, 'lf', 'two rods {drop} ft long per pilaster'),
        ('struct', ['beam clamp', 'drop-in anchor', 'concrete anchor'], 2, 'ea', 'two attachments to the structure', {'avoid': ANCHOR_AVOID}),
        ('hanger', ['pilaster hanger', 'ceiling hanger bracket', 'leveling bar'], 1, 'ea', 'one hanger per pilaster'),
        ('trim', ['pilaster trim', 'ceiling trim', 'pilaster cap'], 1, 'ea', 'trim at the ceiling'),
        ('bracket', ['continuous bracket', 'wall bracket', 'panel bracket'], 3, 'ea', 'wall and pilaster brackets'),
        ('hinge', ['partition hinge', 'toilet partition hinge', 'hinge set'], 1, 'ea', 'one hinge set per door', {'avoid': r'butt|cabinet'}),
        ('latch', ['partition latch', 'slide latch'], 1, 'ea', 'one latch and keeper'),
        ('hook', ['coat hook with bumper', 'coat hook'], 1, 'ea', 'one coat hook'),
        ('screw', ['tamper resistant screw', 'tamper screw', 'sex bolt'], 16, 'ea', 'theft-proof fasteners'),
        ('blocking', ['fire retardant blocking', 'wood blocking', '2x6 blocking'], 3.0, 'lf', 'blocking behind the brackets'),
    ], {'stall_w': P(36, 'Stall width', 'in', (r'(\d{2})\s*(?:"|in(?:ch)?)\s*(?:wide|stall)',)), 'drop': P(2, 'Rod drop', 'ft')}),

    R('restroom_set', 'Restroom accessory set: {grab}', 'specialties', 'count', r'grab bar|dispenser|mirror', [
        ('grab', ['grab bar 36', 'grab bar 36 inch', 'grab bar'], 1, 'ea', 'side wall 42" and rear 36" bars at the water closet: the 36"',
         {'prefer': r'36', 'avoid': r'flange|cover'}),
        ('grab2', ['grab bar 42', 'grab bar 42 inch'], 1, 'ea', 'the 42" side bar', {'prefer': r'42'}),
        ('grab3', ['grab bar 18', 'vertical grab bar'], 1, 'ea', 'an 18" vertical bar at the side wall', {'prefer': r'18|vertical'}),
        ('tissue', ['toilet tissue dispenser', 'toilet paper dispenser', 'tissue dispenser'], 1, 'ea', 'one per water closet'),
        ('towel', ['paper towel dispenser', 'towel dispenser', 'hand dryer'], 1, 'ea', 'one per room'),
        ('soap', ['soap dispenser'], 1, 'ea', 'one per lavatory'),
        ('mirror', ['framed mirror', 'mirror 18x36', 'mirror 24x36', 'mirror'], 1, 'ea', 'one per lavatory', {'avoid': r'tile|clip|mastic'}),
        ('hook', ['coat hook', 'robe hook'], 1, 'ea', 'one on the door'),
        ('napkin', ['sanitary napkin disposal', 'napkin disposal'], 1, 'ea', 'one at the water closet'),
        ('seat', ['seat cover dispenser', 'toilet seat cover dispenser'], 1, 'ea', 'one at the water closet'),
        ('pipe_cover', ['lavatory pipe cover', 'undersink pipe cover', 'lavatory insulation kit'], 1, 'ea', 'one set at the accessible lavatory'),
        ('sign', ['restroom sign', 'ada restroom sign', 'tactile restroom sign'], 1, 'ea', 'one sign at the door'),
        ('toggle', ['toggle bolt', 'wall anchor', 'molly bolt'], 18, 'ea', 'anchors at the bars and the heavy accessories', {'avoid': r'drywall screw|concrete'}),
        ('blocking', ['fire retardant blocking', 'wood blocking', '2x6 blocking', 'in-wall blocking'], 12.0, 'lf', 'blocking behind the grab bars and accessories'),
    ]),

    R('rg_res_bath_accessories', 'Residential bath accessories per bath: {bar}', 'specialties', 'count',
      r'towel bar|towel ring|robe hook|toilet paper holder|tissue holder|shower rod|medicine cabinet', [
          ('bar', ['towel bar 24', 'towel bar'], lambda p: p['bars'], 'ea', '{bars} towel bars', {'avoid': r'grab|ring|hook|warmer'}),
          ('ring', ['towel ring'], 1, 'ea', 'one at the vanity'),
          ('holder', ['toilet paper holder', 'tissue holder', 'paper holder'], 1, 'ea', 'one at the toilet', {'avoid': r'dispenser|towel'}),
          ('hook', ['robe hook', 'towel hook'], 1, 'ea', 'one on the door'),
          ('rod', ['curved shower rod', 'shower rod', 'shower curtain rod'], 1, 'ea', 'one at the tub or shower', {'avoid': r'closet|hanger|threaded'}),
          ('mirror', ['vanity mirror', 'frameless mirror', 'mirror 24x36'], 1, 'ea', 'one at the vanity (or the medicine cabinet)', {'avoid': r'stainless frame|tile'}),
          ('cabinet', ['recessed medicine cabinet', 'medicine cabinet'], 1, 'ea', 'one where specified'),
          ('anchor', ['drywall anchor', 'wall anchor', 'toggle bolt'], 12, 'ea', 'two anchors per accessory'),
          ('blocking', ['2x6 blocking', 'wood blocking', 'blocking'], 6.0, 'lf', 'blocking behind the bars and rod'),
      ], {'bars': P(2, 'Towel bars', 'ea')}),

    R('rg_baby_changing', 'Baby changing station: {station}', 'specialties', 'count', r'baby chang|diaper chang|changing station|changing table', [
        ('station', ['baby changing station', 'diaper changing station', 'changing station', 'changing table'], 1, 'ea', 'one station',
         {'avoid': r'liner|sign'}),
        ('liner', ['changing station liner', 'liner dispenser', 'sanitary liner'], 1, 'ea', 'one liner dispenser or starter pack'),
        ('toggle', ['toggle bolt', 'sleeve anchor', 'wall anchor'], 6, 'ea', 'six anchors (it carries 250 lb)', {'avoid': r'drywall screw'}),
        ('blocking', ['2x8 blocking', 'fire retardant blocking', 'wood blocking'], 4.0, 'lf', 'two rows of blocking behind the station'),
        ('sign', ['baby changing sign', 'changing station sign'], 1, 'ea', 'one sign at the door'),
    ]),

    R('rg_extinguisher_bracket', 'Fire extinguisher on bracket: {ext}', 'specialties', 'count', r'fire extinguisher|extinguisher', [
        ('ext', ['fire extinguisher abc 10 lb', 'fire extinguisher 10 lb', 'fire extinguisher abc', 'fire extinguisher'], 1, 'ea', 'one extinguisher',
         {'avoid': r'cabinet|bracket|sign|inspection|tag|cover'}),
        ('bracket', ['extinguisher bracket', 'extinguisher wall hook', 'wall bracket'], 1, 'ea', 'one bracket at 48" to the handle'),
        ('sign', ['fire extinguisher location sign', 'extinguisher sign', 'location sign'], 1, 'ea', 'one location sign above'),
        ('anchor', ['toggle bolt', 'wall anchor', 'screw anchor'], 2, 'ea', 'two anchors'),
        ('tag', ['extinguisher inspection', 'inspection tag', 'annual inspection'], 1, 'ea', 'tagged at turnover', {'role': SUB}),
    ]),

    R('rg_mailbox_recessed', 'Recessed horizontal mailbox unit, {doors} doors: {box}', 'specialties', 'count',
      r'horizontal mailbox|recessed mailbox|wall mailbox|4c mailbox|mail compartment|letter box', [
          ('box', ['horizontal mailbox', 'recessed mailbox', '4c mailbox', 'wall mount mailbox'], 1, 'ea', 'one unit of {doors} doors',
           {'avoid': r'pedestal|trim|lock|label|cluster|parcel'}),
          ('trim', ['mailbox trim kit', 'recess trim', 'surround trim'], 1, 'ea', 'one trim around the recess'),
          ('frame', ['3-5/8 stud', 'metal stud', '2x6x8'], 13.0, 'lf', 'rough opening framed: head, sill and jambs of a 2.5 x 4 ft opening',
           {'avoid': r'track|structural|shoe'}),
          ('screw', ['self drilling screw', 'wood screw', 'pan head screw'], 8, 'ea', 'eight fasteners to the framing', {'avoid': r'drywall|tamper'}),
          ('label', ['name label', 'mailbox label', 'number label'], lambda p: p['doors'], 'ea', 'one label per door'),
          ('lock', ['mailbox lock', 'tenant lock', 'cam lock'], lambda p: p['doors'] * 0.05, 'ea', 'spare locks for 5% of doors'),
      ], {'doors': P(12, 'Doors per unit', 'doors', (r'(\d{1,2})\s*(?:doors?|compartments?|tenant)',))}),

    R('rg_dimensional_letters', 'Building letters, {letters} per sign: {letter}', 'specialties', 'count',
      r'dimensional letter|cast letter|cut letter|channel letter|building letter|address number', [
          ('letter', ['dimensional letter', 'cast aluminum letter', 'cut metal letter', 'building letter', 'address number'], lambda p: p['letters'], 'ea',
           '{letters} letters', {'avoid': r'stud|template|spacer|adhesive'}),
          ('stud', ['letter mounting stud', 'threaded stud', 'mounting stud'], lambda p: p['letters'] * 3.0, 'ea', 'three studs per letter'),
          ('spacer', ['standoff spacer', 'letter spacer', 'spacer'], lambda p: p['letters'] * 3.0, 'ea', 'a spacer on each stud', {'avoid': r'rebar|tile|bar'}),
          ('adhesive', ['epoxy adhesive', 'silicone adhesive', 'construction adhesive'], lambda p: p['letters'] / 10.0, 'ea', 'a tube per 10 letters'),
          ('template', ['mounting template', 'installation template', 'paper pattern'], 1, 'ea', 'one pattern per sign'),
          ('lift', ['boom lift rental', 'scissor lift rental', 'lift rental'], 1, 'day', 'a lift day per sign'),
      ], {'letters': P(12, 'Letters', 'ea', (r'(\d{1,2})\s*letters?',))}),

    # ═══ 12 furnishings ═════════════════════════════════════════════════════════════════════════════════════════════
    R('mini_blind', 'Mini blinds: {blind}', 'furnishings', 'area', r'mini blind|horizontal blind', [
        ('blind', ['aluminum mini blind', 'mini blind', 'horizontal blind', '1 inch mini blind'], 1.0, 'sf',
         'priced per SF of window; by the blind: one per {win_w} x {win_h} ft window', {'avoid': r'bracket|valance|wand|hold down|cord',
                                                                                         'alt': [(lambda p: 1.0 / (p['win_w'] * p['win_h']), 'ea')]}),
        ('bracket', ['mini blind bracket', 'mini blind mounting bracket', 'blind bracket', 'mounting bracket'], lambda p: 2.5 / (p['win_w'] * p['win_h']), 'ea',
         'two end brackets and a center support on wide blinds'),
        ('valance', ['mini blind valance', 'blind valance', 'valance'], lambda p: 1.0 / p['win_h'], 'lf', 'valance across the window'),
        ('wand', ['tilt wand', 'control wand'], lambda p: 1.0 / (p['win_w'] * p['win_h']), 'ea', 'one wand per blind'),
        ('holddown', ['hold down bracket', 'bottom hold down'], lambda p: 2.0 / (p['win_w'] * p['win_h']), 'ea', 'two at door lites'),
        ('screw', ['mounting screw', 'pan head screw', 'drywall anchor'], lambda p: 6.0 / (p['win_w'] * p['win_h']), 'ea', 'two screws per bracket'),
    ], {'win_w': P(3, 'Window width', 'ft'), 'win_h': P(5, 'Window height', 'ft')}),

    R('roller_shade', 'Roller shade {w}x{h}: {fabric}', 'furnishings', 'count', r'roller shade|shade fabric', [
        ('fabric', ['roller shade fabric', 'roller shade', 'shade fabric', 'roller shade 3% openness fabric'], lambda p: p['w'] * p['h'] * 1.05, 'sf',
         'width x height + 5% hems', {'avoid': r'bracket|fascia|clutch|motor|chain|tube|hem bar|end cap'}),
        ('tube', ['roller tube', 'shade tube', 'aluminum roller tube'], lambda p: p['w'], 'lf', 'tube across the shade'),
        ('bracket', ['roller shade clutch bracket set', 'clutch bracket', 'shade bracket', 'bracket set'], 1, 'ea', 'one bracket set'),
        ('chain', ['bead chain', 'beaded chain', 'chain loop'], lambda p: 2.0 * p['h'], 'lf', 'a chain loop twice the drop'),
        ('tensioner', ['chain tensioner', 'cord tensioner', 'child safety device'], 1, 'ea', 'one tensioner (child safety)'),
        ('hembar', ['hem bar', 'hembar', 'bottom bar'], lambda p: p['w'], 'lf', 'bottom bar across the shade'),
        ('fascia', ['roller shade fascia', 'fascia'], lambda p: p['w'], 'lf', 'equals shade width', {'avoid': r'board|soffit|metal roof|gutter'}),
        ('cap', ['fascia end cap', 'end cap'], 2, 'ea', 'two end caps', {'avoid': r'pipe|guard|rail'}),
        ('screw', ['mounting screw', 'pan head screw', 'drywall anchor'], 4, 'ea', 'two screws per bracket'),
    ], {'w': P(3, 'Shade width', 'ft', (r'(\d)x\d',)), 'h': P(5, 'Shade height', 'ft', (r'\dx(\d)',))}),

    R('rg_motorized_shade', 'Motorized roller shade {w}x{h}: {motor}', 'furnishings', 'count', r'motoriz\w* shade|shade motor|tubular motor', [
        ('motor', ['motorized shade motor', 'shade motor', 'tubular motor', 'motorized roller shade'], 1, 'ea', 'one motor per shade',
         {'avoid': r'power supply|transformer|switch|keypad|cable|programming'}),
        ('fabric', ['roller shade fabric', 'shade fabric', 'roller shade'], lambda p: p['w'] * p['h'] * 1.05, 'sf', 'width x height + 5% hems',
         {'avoid': r'bracket|fascia|clutch|motor|chain|tube'}),
        ('tube', ['roller tube', 'shade tube'], lambda p: p['w'], 'lf', 'tube across the shade'),
        ('bracket', ['motor bracket', 'shade bracket', 'bracket set'], 1, 'ea', 'one bracket set', {'avoid': r'clutch'}),
        ('hembar', ['hem bar', 'hembar', 'bottom bar'], lambda p: p['w'], 'lf', 'bottom bar'),
        ('fascia', ['roller shade fascia', 'shade pocket', 'fascia'], lambda p: p['w'], 'lf', 'fascia or pocket across the shade',
         {'avoid': r'board|soffit|metal roof|gutter'}),
        ('power', ['shade power supply', 'power panel', 'transformer'], lambda p: 1.0 / p['per_supply'], 'ea', 'a power supply per {per_supply} motors'),
        ('switch', ['shade keypad', 'shade wall switch', 'shade control', 'remote control'], lambda p: 1.0 / p['per_switch'], 'ea', 'a control per {per_switch} shades'),
        ('cable', ['shade cable', 'low voltage cable', 'cable 18/4', 'control cable'], lambda p: p['run'], 'lf', '{run} ft of motor and control cable per shade',
         {'avoid': r'cat|coax|fiber'}),
        ('program', ['shade programming', 'programming', 'commissioning'], lambda p: 1.0 / p['per_supply'], 'ea', 'program and commission per supply group',
         {'role': SUB}),
    ], {'w': P(6, 'Shade width', 'ft', (r'(\d{1,2})\s*x\s*\d{1,2}',)), 'h': P(8, 'Shade height', 'ft', (r'\d{1,2}\s*x\s*(\d{1,2})',)),
        'per_supply': P(4, 'Motors per power supply', 'ea'), 'per_switch': P(2, 'Shades per control', 'ea'), 'run': P(40, 'Cable run', 'ft')}),

    R('rg_vertical_blind', 'Vertical blinds: {blind}', 'furnishings', 'area', r'vertical blind', [
        ('blind', ['vertical blind', 'pvc vertical blind', 'fabric vertical blind'], 1.0, 'sf', 'priced per SF; by the blind: one per {win_w} x {win_h} ft opening',
         {'avoid': r'headrail|bracket|valance|chain|wand', 'alt': [(lambda p: 1.0 / (p['win_w'] * p['win_h']), 'ea')]}),
        ('headrail', ['vertical blind headrail', 'vertical headrail'], lambda p: 1.0 / p['win_h'], 'lf', 'headrail across the opening'),
        ('bracket', ['vertical blind bracket', 'headrail bracket', 'mounting bracket'], lambda p: (p['win_w'] / 2.0 + 1.0) / (p['win_w'] * p['win_h']), 'ea',
         'brackets at 24" + one'),
        ('valance', ['vertical blind valance', 'valance'], lambda p: 1.0 / p['win_h'], 'lf', 'valance across the opening'),
        ('chain', ['bottom chain', 'vane chain', 'vertical blind chain'], lambda p: 1.0 / p['win_h'], 'lf', 'bottom chain across the vanes'),
        ('wand', ['control wand', 'tilt wand'], lambda p: 1.0 / (p['win_w'] * p['win_h']), 'ea', 'one wand per blind'),
        ('screw', ['mounting screw', 'pan head screw', 'drywall anchor'], lambda p: (p['win_w'] + 2.0) / (p['win_w'] * p['win_h']), 'ea', 'two screws per bracket'),
    ], {'win_w': P(6, 'Opening width', 'ft'), 'win_h': P(7, 'Opening height', 'ft')}),

    # ═══ 11 equipment ═══════════════════════════════════════════════════════════════════════════════════════════════
    R('hood', 'Kitchen exhaust hood: {hood}', 'equipment', 'linear', r'exhaust hood|kitchen hood|type i hood|canopy hood', [
        ('hood', ['type i exhaust hood', 'exhaust hood', 'kitchen hood', 'type i hood', 'canopy hood'], 1.0, 'lf', 'per LF of hood',
         {'avoid': r'filter|nozzle|fan|light|duct|suppression|curb|range hood'}),
        ('filter', ['hood baffle filter', 'baffle filter', 'hood filter', 'grease filter'], 0.6, 'ea', '20" filters: 0.6 per LF'),
        ('light', ['hood light', 'vapor proof light', 'hood light fixture'], 0.25, 'ea', 'a light every 4 ft'),
        ('system', ['hood fire suppression system', 'wet chemical fire suppression', 'kitchen fire suppression system'], lambda p: 1.0 / p['hood_lf'], 'ea',
         'one system per {hood_lf} ft hood'),
        ('nozzle', ['hood fire suppression nozzle', 'fire suppression nozzle', 'suppression nozzle'], lambda p: 0.5 + 2.0 / p['hood_lf'], 'ea',
         'appliance nozzles at 2 ft plus duct and plenum nozzles'),
        ('duct', ['grease duct', 'welded grease duct', '16 ga grease duct', 'black iron duct'], lambda p: p['duct_ft'] / p['hood_lf'], 'lf',
         '{duct_ft} ft of welded grease duct per hood', {'avoid': r'wrap|access|door'}),
        ('wrap', ['grease duct wrap', 'duct fire wrap', 'fire wrap'], lambda p: p['duct_ft'] * 5.3 * 2.0 * 1.1 / p['hood_lf'], 'sf',
         'two layers on a 16 x 16 duct (5.3 SF per ft) + 10% laps'),
        ('access', ['grease duct access door', 'duct access door', 'cleanout door'], lambda p: (p['duct_ft'] / 12.0 + 1.0) / p['hood_lf'], 'ea',
         'an access door every 12 ft and at the turn'),
        ('fan', ['upblast exhaust fan', 'upblast fan', 'exhaust fan'], lambda p: 1.0 / p['hood_lf'], 'ea', 'one fan per hood', {'avoid': r'inline|bath|ceiling|ceiling'}),
        ('curb', ['hinged fan curb', 'roof curb', 'fan curb'], lambda p: 1.0 / p['hood_lf'], 'ea', 'one curb under the fan'),
        ('rod', ['threaded rod', 'all thread rod', 'hanger rod'], 1.5, 'lf', 'hanger rods every 4 ft, two 3 ft rods'),
    ], {'hood_lf': P(10, 'Hood length', 'ft', (r"(\d{1,2})\s*(?:'|ft)\s*(?:long\s*)?(?:type i\s*)?(?:exhaust\s*)?hood",)),
        'duct_ft': P(20, 'Grease duct', 'ft')}),

    R('rg_fs_worktable', 'Stainless work table: {table}', 'equipment', 'count', r'work ?table|worktable|prep table|stainless table', [
        ('table', ['stainless steel work table', 'stainless work table', 'work table', 'prep table'], 1, 'ea', 'one table',
         {'avoid': r'shelf|caster|feet|leg|drawer|sink'}),
        ('undershelf', ['stainless undershelf', 'undershelf'], 1, 'ea', 'one undershelf'),
        ('overshelf', ['stainless wall shelf', 'wall shelf', 'overshelf', 'double overshelf'], 1, 'ea', 'one wall shelf over the table', {'avoid': r'wire|closet'}),
        ('feet', ['bullet feet', 'adjustable feet', 'flanged feet'], 4, 'ea', 'four feet'),
        ('drawer', ['table drawer', 'drawer assembly'], 1, 'ea', 'one drawer where specified'),
        ('anchor', ['toggle bolt', 'wall anchor', 'wedge anchor'], 4, 'ea', 'anchors for the wall shelf'),
        ('sealant', ['nsf silicone', 'food grade silicone', 'silicone sealant'], 0.5, 'ea', 'seal the backsplash to the wall'),
    ]),

    R('rg_fs_ice_machine', 'Ice machine with bin: {ice}', 'equipment', 'count', r'ice machine|ice maker', [
        ('ice', ['modular ice machine', 'ice machine', 'ice maker'], 1, 'ea', 'one ice machine head', {'avoid': r'bin|filter|scoop|leg'}),
        ('bin', ['ice storage bin', 'ice bin'], 1, 'ea', 'one bin'),
        ('legs', ['bin legs', 'adjustable legs', 'equipment stand'], 1, 'ea', 'one set of legs'),
        ('filter', ['ice machine water filter', 'water filter system', 'filter cartridge'], 1, 'ea', 'one filter assembly'),
        ('valve', ['ball valve 1/2', 'shutoff valve', 'ball valve'], 1, 'ea', 'a shutoff ahead of the filter', {'avoid': r'gas|pvc ball'}),
        ('backflow', ['dual check valve', 'backflow preventer', 'vacuum breaker'], 1, 'ea', 'backflow protection where required'),
        ('supply', ['copper tube 1/2', 'pex 1/2', 'water supply line', 'braided supply line'], lambda p: p['run'], 'lf', '{run} ft of water supply',
         {'avoid': r'fitting|elbow|tee|coupling|valve'}),
        ('drain', ['pvc pipe 3/4', 'pvc drain pipe', 'drain line', 'pvc pipe 1'], lambda p: p['drain'], 'lf', '{drain} ft of drain to the floor sink',
         {'avoid': r'fitting|elbow|tee|coupling|conduit'}),
        ('scoop', ['ice scoop', 'scoop holder'], 1, 'ea', 'one scoop and holder'),
    ], {'run': P(15, 'Water supply run', 'ft'), 'drain': P(10, 'Drain run', 'ft')}),

    R('rg_fs_hand_sink', 'Hand sink: {sink}', 'equipment', 'count', r'hand ?sink|hand wash sink', [
        ('sink', ['wall mount hand sink', 'stainless hand sink', 'hand sink'], 1, 'ea', 'one sink', {'avoid': r'faucet|dispenser|station|portable|rental'}),
        ('faucet', ['gooseneck faucet', 'hand sink faucet', 'wrist blade faucet', 'sensor faucet'], 1, 'ea', 'one faucet where not included'),
        ('trap', ['p-trap 1-1/2', 'p trap', 'trap'], 1, 'ea', 'one trap', {'avoid': r'grease|primer|mouse'}),
        ('stop', ['angle stop', 'supply stop'], 2, 'ea', 'hot and cold stops'),
        ('supply', ['braided supply line', 'supply tube'], 2, 'ea', 'hot and cold supplies'),
        ('tmv', ['thermostatic mixing valve', 'mixing valve'], 1, 'ea', 'tempered water at 100 F'),
        ('soap', ['soap dispenser'], 1, 'ea', 'one dispenser'),
        ('towel', ['paper towel dispenser', 'towel dispenser'], 1, 'ea', 'one dispenser'),
        ('splash', ['side splash', 'splash guard'], 2, 'ea', 'side splashes where next to prep'),
        ('anchor', ['toggle bolt', 'wall anchor', 'lag screw'], 4, 'ea', 'four anchors at the bracket'),
        ('blocking', ['2x8 blocking', 'wood blocking', 'fire retardant blocking'], 3.0, 'lf', 'blocking behind the bracket'),
    ]),

    R('rg_res_range_hood', 'Range with hood and duct: {range}', 'equipment', 'count', r'\brange\b|cooktop', [
        ('range', ['electric range 30', 'gas range 30', 'freestanding range', 'slide in range', 'range'], 1, 'ea', 'one range',
         {'avoid': r'hood|cord|anti-?tip|receptacle|connector|ridge|rangehood|rangeland|firing range|range of'}),
        ('hood', ['under cabinet range hood', 'range hood 30', 'range hood', 'microwave hood combination'], 1, 'ea', 'one hood or over-the-range microwave',
         {'avoid': r'duct|cap|exhaust hood|type i'}),
        ('duct', ['range hood duct', 'rectangular duct 3-1/4 x 10', 'round duct 7', 'rigid duct 6'], lambda p: p['run'], 'lf', '{run} ft of duct to the outside',
         {'avoid': r'flex|dryer|grease|tape|wrap'}),
        ('cap', ['range hood wall cap', 'roof cap', 'wall cap', 'exhaust cap'], 1, 'ea', 'one wall or roof cap'),
        ('tape', ['aluminum foil tape', 'foil tape'], 3.0, 'lf', 'seal the duct joints'),
        ('cord', ['4 wire range cord', 'range cord', '50 amp range cord'], 1, 'ea', 'one cord (electric)', {'avoid': r'extension|dryer'}),
        ('gas', ['appliance gas connector', 'gas connector', 'gas flex connector'], 1, 'ea', 'one connector (gas)'),
        ('valve', ['gas shutoff valve', 'gas ball valve'], 1, 'ea', 'one shutoff (gas)'),
        ('antitip', ['anti-tip bracket', 'anti tip bracket'], 1, 'ea', 'one anti-tip bracket'),
    ], {'run': P(10, 'Hood duct run', 'ft')}),
]
