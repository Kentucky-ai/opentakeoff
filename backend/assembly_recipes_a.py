"""Assembly recipes for divisions 03 concrete, 04 masonry, 05 metals, 31 earthwork, 32 exterior improvements and
33 utilities (water, sewer, storm), as a site, concrete, masonry and steel estimator builds them.

Same compact form as `assembly_recipes_divs`: each part says how much of what one unit of the assembly takes, with the
usual waste included, and the rule beside it says how that figure was reached. Ids that start with `ra_` are new; a few
ids of the older modules are written again here in a fuller version (same measure, same meaning of the parameters) and
replace them: slab, footing, cip_wall, grade_beam, pier, curb_gutter, cmu, brick_veneer, steel_beam, deck, guardrail,
rail, silt_fence, topsoil_blanket, trench_bed, sod, chain_link, water_main, hydrant, storm_trench.
"""
from __future__ import annotations

import math

from assembly_recipes_divs import BAR_LB_FT, P, recipe

CONC = r'ready[- ]?mix|concrete \d{4}|\d{4} ?psi'
CONC_AVOID = (r'block|cmu|mix 80|\bbags?\b|pump|\bform|sealer|cur(?:e|ing)\b|grout|admix|precast|pipe|\bsaw|mortar|post mix|'
              r'sack|fiber mesh|patch|repair|bonding')
REBAR_AVOID = r'chair|\bcap\b|coupler|spacer|mesh|wire\b|adhesive|grout|bender|stirrup form'
STONE_AVOID = r'topsoil|sand\b|riprap|rip rap|bag\b|bagged|pavers?|block|wall|pipe|inlet|fence'
SEALANT_AVOID = r'firestop|butyl|roof|window|backer|primer|remover'
HEIGHT_READ = (r"(\d{1,2}(?:\.\d)?)\s*(?:'|ft\b|foot|feet)\s*(?:high|tall|ht|wall|deep|depth)", r"(?:height|ht)\s*(?:of\s*)?(\d{1,2})\s*(?:'|ft)")
DEPTH_READ = (r"(\d{1,2}(?:\.\d)?)\s*(?:'|ft\b|foot|feet)\s*(?:deep|depth|mh|manhole|invert)",)
STONE_READ = (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:of\s*)?(?:crushed\s*)?(?:stone|gravel|aggregate|base|dga)',)
SPACING_READ = (r"@\s*(\d{1,2})\s*(?:\"|in)?\s*o\.?c", r'(\d{1,2})\s*(?:"|in)\s*o\.?c\.?')


def lbft(bar):
    """Pounds per foot of a bar of number `bar` (#4 = 0.668)."""
    return BAR_LB_FT.get(int(round(bar)), 0.668)


def cy_of(inches, factor=1.05):
    """CY of a 1 SF area `inches` deep, with `factor` for waste."""
    return inches / 12.0 / 27.0 * factor


def stone_ton(inches, factor=1.05):
    """Tons of crushed stone for 1 SF of area `inches` deep at 1.4 ton per loose CY."""
    return inches / 12.0 / 27.0 * 1.4 * factor


RECIPES = [
    # ── 03 concrete ──────────────────────────────────────────────────────────────────────────────────────────────
    recipe('slab', 'Slab on grade: {depth}" {concrete}', 'concrete', 'area', r'concrete|ready ?mix|slab|sog|\d{4} ?psi', [
        ('concrete', ['ready mix concrete', 'concrete', 'psi'], lambda p: cy_of(p['depth']), 'cy',
         'area x {depth}" / 12 / 27 CY, +5% for overbreak and spillage', {'avoid': CONC_AVOID}),
        ('mesh', ['welded wire reinforcement', 'welded wire fabric', 'welded wire mesh', 'wwf', 'wire mesh'], 1.10, 'sf',
         'slab area + 10% for 6" end and side laps', {'avoid': r'fence|chain|hardware cloth|stucco|lath'}),
        ('vapor', ['vapor retarder', 'vapor barrier', 'polyethylene sheeting', 'poly sheeting 10 mil'], 1.10, 'sf',
         'slab area + 10% laps and turn-ups', {'avoid': r'tape|seal|roofing'}),
        ('base', ['crushed stone base', 'aggregate base', 'crushed stone', 'gravel base', 'dga'],
         lambda p: stone_ton(p['base']), 'ton', '{base}" of stone at 1.4 ton per CY, +5%', {'avoid': STONE_AVOID}),
        ('chair', ['wire bar chair', 'mesh chair', 'slab bolster', 'rebar chair'], 0.25, 'ea', 'mesh chairs at 1 per 4 SF'),
        ('form', ['edge form', 'slab form', 'form lumber', '2x form'], 0.05, 'lf', 'slab edge forms: 1 LF per 20 SF of slab'),
        ('joint', ['isolation joint', 'expansion joint filler', 'joint filler', 'expansion joint'], 0.03, 'lf',
         'isolation joint at walls and columns: 1 LF per 33 SF'),
        ('sealant', ['joint sealant', 'polyurethane sealant', 'concrete sealant', 'semi-rigid joint filler'], 0.0053, 'ea',
         'control joints at 15 ft each way = 0.13 LF per SF, one tube covers 25 LF', {'avoid': SEALANT_AVOID}),
        ('cure', ['curing compound', 'cure and seal', 'curing and sealing compound'], lambda p: 1.0 / p['cure_sf'], 'gal',
         '{cure_sf} SF per gallon of curing compound'),
    ], {'depth': P(4, 'Slab depth', 'in', (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:thick\s*)?(?:slab|sog|concrete)', r'(?:slab|sog)\s*(\d{1,2})\s*(?:"|in)')),
        'cure_sf': P(200, 'Curing compound coverage', 'SF per gallon'),
        'base': P(4, 'Stone base depth', 'in', STONE_READ)}),

    recipe('ra_rebar_mat', 'Reinforcing mat #{bar} @ {oc}" o.c. each way: {rebar}', 'concrete', 'area',
           r'rebar|reinforcing (?:bar|steel)|\bgr(?:ade)? ?60', [
        ('rebar', ['rebar #4', 'rebar #5', 'rebar', 'reinforcing bar', 'reinforcing steel', 'deformed bar'],
         lambda p: p['layers'] * 2 * 12.0 / p['oc'] * lbft(p['bar']) * 1.12, 'lb',
         '{layers} mat(s), bars both ways at {oc}" o.c., +12% for laps and hooks', {'avoid': REBAR_AVOID, 'prefer': r'#4'}),
        ('chair', ['rebar chair', 'bar chair', 'bar support', 'bolster', 'wire chair'], lambda p: p['layers'] * 0.25, 'ea',
         'one support per 4 SF of each mat'),
        ('tie', ['tie wire', 'rebar tie wire', 'annealed tie wire'], lambda p: p['layers'] * 2 * 12.0 / p['oc'] * lbft(p['bar']) * 0.004,
         'lb', 'tie wire at 0.4% of the steel weight'),
        ('spacer', ['rebar spacer', 'wheel spacer', 'bar spacer'], lambda p: p['layers'] * 0.1, 'ea', 'edge spacers at 1 per 10 SF'),
    ], {'bar': P(4, 'Bar number', '#', (r'#\s?(\d{1,2})\s*@',)), 'oc': P(12, 'Bar spacing each way', 'in o.c.', (r'@\s*(\d{1,2})\s*(?:"|in)?\s*(?:o\.?c|e\.?w)',)),
        'layers': P(1, 'Mats', 'mats', ((r'\b2\s*(?:mats?|layers?)|two mats|top and bottom|double mat', 2),))}),

    recipe('footing', 'Continuous footing {width}" x {fdepth}": {concrete}', 'concrete', 'linear', r'footing|ftg|grade beam|ready[- ]?mix|\d{4} ?psi', [
        ('concrete', ['ready mix concrete', 'concrete', 'psi'], lambda p: p['width'] * p['fdepth'] / 144.0 / 27.0 * 1.05, 'cy',
         'length x {width}" x {fdepth}" / 27, +5%', {'avoid': CONC_AVOID}),
        ('rebar', ['rebar #4', 'rebar #5', 'rebar', 'reinforcing bar'], lambda p: p['bars'] * 1.10 * 0.668, 'lb',
         '{bars} continuous #4 bars + 10% laps', {'avoid': REBAR_AVOID, 'prefer': r'#4'}),
        ('dowel', ['rebar dowel', 'rebar #4', 'dowel bar'], lambda p: 0.5 * 2.5 * 0.668, 'lb',
         '#4 x 30" dowels at 24" o.c. into the wall above', {'avoid': REBAR_AVOID, 'prefer': r'#4'}),
        ('form', ['footing form', 'form lumber', '2x form', 'edge form'], 2.2, 'lf', 'two sides + 10%, as board footage', {'avoid': r'tube|stake'}),
        ('stake', ['form stake', 'wood stake', 'steel stake'], 1.0, 'ea', 'stakes at 2 ft each side, reused'),
        ('key', ['keyway', 'key form', 'footing key'], 1.05, 'lf', 'wall key, 2x4 or formed keyway + 5%'),
        ('chair', ['rebar chair', 'bar support', 'bolster'], 0.5, 'ea', 'supports at 2 ft'),
        ('cure', ['curing compound', 'cure and seal'], 0.01, 'gal', 'top and sides, 200 SF per gallon'),
    ], {'width': P(24, 'Footing width', 'in', (r'(\d{2})\s*(?:"|in)?\s*x\s*\d{1,2}\s*(?:"|in)?\s*(?:footing|ftg)',)),
        'fdepth': P(12, 'Footing depth', 'in', (r'\d{2}\s*(?:"|in)?\s*x\s*(\d{1,2})\s*(?:"|in)?\s*(?:footing|ftg)',)),
        'bars': P(2, 'Continuous bars', 'bars', (r'\((\d)\)\s*#\d',))}),

    recipe('ra_spread_footing', 'Spread footing {ftg_l} x {ftg_w} ft x {ftg_d}": {concrete}', 'concrete', 'count', r'spread footing|pad footing|column footing|pile cap|' + CONC, [
        ('concrete', ['ready mix concrete', 'concrete', 'psi'], lambda p: p['ftg_l'] * p['ftg_w'] * p['ftg_d'] / 12.0 / 27.0 * 1.05, 'cy',
         'L x W x {ftg_d}" / 27, +5%', {'avoid': CONC_AVOID}),
        ('rebar', ['rebar #5', 'rebar #6', 'rebar #4', 'rebar', 'reinforcing bar'],
         lambda p: ((p['ftg_w'] * 12.0 / p['oc'] + 1) * (p['ftg_l'] - 0.5) + (p['ftg_l'] * 12.0 / p['oc'] + 1) * (p['ftg_w'] - 0.5)) * 1.043 * 1.05,
         'lb', 'bottom mat, #5 each way at {oc}" o.c., 3" cover each end, +5%', {'avoid': REBAR_AVOID, 'prefer': r'#5'}),
        ('dowel', ['rebar dowel', 'rebar #8', 'rebar #7', 'rebar #6'], 4 * 4.0 * 2.67, 'lb', 'four #8 dowels x 4 ft up into the pier or column',
         {'avoid': REBAR_AVOID, 'prefer': r'#8'}),
        ('form', ['footing form', 'form lumber', '2x form', 'plyform'], lambda p: 2 * (p['ftg_l'] + p['ftg_w']) * 1.1, 'lf',
         'perimeter + 10%, as lumber', {'avoid': r'tube'}),
        ('chair', ['rebar chair', 'bar support', 'bolster', 'dobie block'], lambda p: p['ftg_l'] * p['ftg_w'] / 4.0, 'ea', 'supports at 1 per 4 SF'),
        ('bolt', ['anchor bolt', 'anchor rod', 'j-bolt'], 4, 'ea', 'four anchor bolts when the column sits directly on the footing',
         {'avoid': r'pemb'}),
    ], {'ftg_l': P(4, 'Footing length', 'ft', (r'(\d{1,2})\s*(?:\'|ft)?\s*x\s*\d{1,2}\s*(?:\'|ft)?\s*x\s*\d{1,2}\s*(?:"|in)',)),
        'ftg_w': P(4, 'Footing width', 'ft', (r'\d{1,2}\s*(?:\'|ft)?\s*x\s*(\d{1,2})\s*(?:\'|ft)?\s*x\s*\d{1,2}\s*(?:"|in)',)),
        'ftg_d': P(18, 'Footing depth', 'in', (r'\d{1,2}\s*(?:\'|ft)?\s*x\s*\d{1,2}\s*(?:\'|ft)?\s*x\s*(\d{1,2})\s*(?:"|in)',)),
        'oc': P(12, 'Bar spacing', 'in o.c.', SPACING_READ)}),

    recipe('cip_wall', 'Concrete wall {thick}": {concrete}', 'concrete', 'area', CONC, [
        ('concrete', ['ready-mix concrete', 'concrete', 'psi'], lambda p: p['thick'] / 12.0 / 27.0 * 1.05, 'cy',
         '{thick}" thick / 12 / 27, +5%', {'avoid': CONC_AVOID}),
        ('rebar', ['rebar #4', 'rebar #5', 'rebar'], lambda p: 2 * 12.0 / 12.0 * 0.668 * 1.12 * (2 if p['thick'] >= 10 else 1), 'lb',
         '#4 at 12" each way, one mat under 10" thick and two mats from 10", +12% laps', {'prefer': r'#4', 'avoid': REBAR_AVOID}),
        ('form', ['plyform', 'form panel', 'plywood form', 'wall form'], 2.0 / 4.0, 'sf', 'both faces = 2 SF of form, 4 uses', {'avoid': r'tube|footing'}),
        ('tie', ['snap tie', 'form tie', 'she-bolt', 'taper tie'], 0.25, 'ea', 'ties at 2 ft x 2 ft: 1 per 4 SF'),
        ('lumber', ['form lumber', '2x4', 'wale', 'strongback'], 0.35, 'lf', 'walers and strongbacks, 4 uses'),
        ('brace', ['wall brace', 'form brace', 'pipe brace'], 0.015, 'ea', 'one brace per 8 ft of wall at 8 ft high'),
        ('oil', ['form release', 'form oil', 'release agent'], 0.005, 'gal', '2 SF of form per SF at 400 SF per gallon'),
        ('chamfer', ['chamfer strip', 'chamfer'], 0.03, 'lf', 'top edge and corners'),
        ('cure', ['curing compound', 'cure and seal'], 0.005, 'gal', 'top and exposed faces at 200 SF per gallon'),
    ], {'thick': P(12, 'Wall thickness', 'in', (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:thick\s*)?(?:cip\s*)?wall',))}),

    recipe('ra_foundation_wall', 'Foundation wall {thick}" x {height} ft: {concrete}', 'concrete', 'linear', r'foundation wall|stem wall|' + CONC, [
        ('concrete', ['ready mix concrete', 'concrete', 'psi'], lambda p: p['thick'] / 12.0 * p['height'] / 27.0 * 1.05, 'cy',
         '{thick}" x {height} ft x length / 27, +5%', {'avoid': CONC_AVOID}),
        ('rebar', ['rebar #4', 'rebar #5', 'rebar'], lambda p: (0.75 * (p['height'] + 1.5) + max(2.0, p['height'] / 1.5) * 1.1) * 0.668, 'lb',
         '#4 vertical at 16" with 18" laps, horizontal every 18" (two minimum)', {'avoid': REBAR_AVOID, 'prefer': r'#4'}),
        ('form', ['plyform', 'wall form', 'form panel', 'plywood form'], lambda p: 2 * p['height'] / 4.0, 'sf', 'both faces, 4 uses', {'avoid': r'tube|footing'}),
        ('tie', ['snap tie', 'form tie', 'taper tie'], lambda p: p['height'] / 4.0, 'ea', 'ties at 2 ft x 2 ft'),
        ('bolt', ['anchor bolt', 'sill bolt', 'j-bolt'], lambda p: 1.0 / p['bolt_oc'], 'ea', 'anchor bolts at {bolt_oc} ft o.c.', {'avoid': r'pemb'}),
        ('seal', ['sill seal', 'sill sealer', 'foam sill'], 1.05, 'lf', 'sill seal under the plate + 5%'),
        ('damp', ['dampproofing', 'foundation coating', 'asphalt emulsion', 'damp proofing'], lambda p: p['height'] / 60.0 * 1.1, 'gal',
         'two coats at about 60 SF per gallon over the wall height, +10%'),
        ('drain', ['foundation drain', 'perforated pipe', 'drain tile', 'perforated drain'], 1.05, 'lf', 'footing drain along the wall + 5%'),
        ('stone', ['drainage stone', 'crushed stone', '#57 stone'], 0.085, 'ton', '1 ft x 1.5 ft of stone around the drain, 1.4 ton per CY', {'avoid': STONE_AVOID}),
    ], {'thick': P(8, 'Wall thickness', 'in', (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:thick\s*)?(?:foundation|stem)',)),
        'height': P(4, 'Wall height', 'ft', HEIGHT_READ), 'bolt_oc': P(6, 'Anchor bolt spacing', 'ft')}),

    recipe('grade_beam', 'Grade beam {width}x{depth}: {concrete}', 'concrete', 'linear', CONC, [
        ('concrete', ['ready-mix concrete', 'concrete', 'psi'], lambda p: p['width'] * p['depth'] / 144.0 / 27.0 * 1.05, 'cy',
         'width x depth / 27 + 5%', {'avoid': CONC_AVOID}),
        ('bars', ['rebar #8', 'rebar #6', 'rebar #5'], lambda p: p['bars'] * 2.67 * 1.1, 'lb', '{bars} continuous #8 + 10% laps',
         {'prefer': r'#8', 'avoid': REBAR_AVOID}),
        ('stirrups', ['rebar #4', 'rebar #3'], lambda p: ((p['width'] - 4) + (p['depth'] - 4)) * 2 / 12.0 * 0.668 + 0.8 * 0.668, 'lb',
         '#4 closed stirrups at 12" o.c.', {'prefer': r'#4', 'avoid': REBAR_AVOID + r'|#[5-9]'}),
        ('form', ['plyform', 'form panel', 'plywood form'], lambda p: 2 * p['depth'] / 12.0 / 4.0, 'sf', 'two sides, 4 uses', {'avoid': r'tube'}),
        ('void', ['void form', 'carton form', 'cardboard void'], lambda p: p['width'] / 12.0 * 1.05, 'sf', 'carton void under the beam, +5%'),
        ('chair', ['rebar chair', 'bar support', 'bolster'], 0.5, 'ea', 'supports at 2 ft'),
        ('stake', ['form stake', 'wood stake'], 1.0, 'ea', 'stakes at 2 ft each side, reused'),
    ], {'width': P(24, 'Beam width', 'in', (r'(\d{2})\s*x\s*\d{2}',)), 'depth': P(36, 'Beam depth', 'in', (r'\d{2}\s*x\s*(\d{2})',)),
        'bars': P(4, 'Continuous bars', 'bars')}),

    recipe('pier', 'Pier {dia}" x {deep} ft: {tube}', 'concrete', 'count', r'sonotube|fiber tube|tube form|pier', [
        ('tube', ['fiber tube form', 'sonotube', 'tube form', 'concrete form tube'], lambda p: p['deep'], 'lf', 'tube length = pier depth'),
        ('concrete', ['ready-mix concrete', 'concrete', 'psi'], lambda p: 3.1416 * (p['dia'] / 24.0) ** 2 * p['deep'] / 27.0 * 1.10, 'cy',
         'area x depth / 27 + 10%', {'avoid': CONC_AVOID}),
        ('vert', ['rebar #8', 'rebar #6', 'rebar #5'], lambda p: p['verts'] * p['deep'] * 2.67, 'lb', '{verts} vertical #8 full depth', {'prefer': r'#8', 'avoid': REBAR_AVOID}),
        ('ties', ['rebar #4', 'rebar #3'], lambda p: p['deep'] * (3.1416 * (p['dia'] - 6) / 12.0 + 0.8) * 0.668, 'lb', '#4 ties at 12"',
         {'prefer': r'#4', 'avoid': REBAR_AVOID + r'|#[5-9]'}),
        ('bolt', ['anchor bolt', 'anchor rod', 'j-bolt'], 4, 'ea', 'four anchor bolts per column base', {'avoid': r'pemb'}),
        ('spacer', ['rebar spacer', 'cage spacer', 'bar centralizer'], 4, 'ea', 'cage spacers at 4 points'),
    ], {'dia': P(24, 'Pier diameter', 'in', (r'(\d{2})\s*(?:"|in(?:ch)?)',)), 'deep': P(8, 'Pier depth', 'ft', (r'x\s*(\d{1,2})\s*(?:ft|\')',)),
        'verts': P(8, 'Vertical bars', 'bars')}),

    recipe('ra_concrete_column', 'Concrete column {size}" sq x {height} ft: {concrete}', 'concrete', 'count', r'concrete column|' + CONC, [
        ('concrete', ['ready mix concrete', 'concrete', 'psi'], lambda p: p['size'] * p['size'] / 144.0 * p['height'] / 27.0 * 1.05, 'cy',
         '{size}" x {size}" x {height} ft / 27, +5%', {'avoid': CONC_AVOID}),
        ('verts', ['rebar #8', 'rebar #9', 'rebar #7', 'rebar #6'], lambda p: p['verts'] * (p['height'] + 3.0) * 2.67, 'lb',
         '{verts} #8 bars, height + 3 ft lap', {'prefer': r'#8', 'avoid': REBAR_AVOID}),
        ('ties', ['rebar #3', 'rebar #4'], lambda p: p['height'] * (4 * (p['size'] - 4) / 12.0 + 0.8) * 0.376, 'lb',
         '#3 ties at 12" o.c. around the cage', {'prefer': r'#3', 'avoid': REBAR_AVOID}),
        ('form', ['plyform', 'column form', 'form panel', 'plywood form'], lambda p: 4 * p['size'] / 12.0 * p['height'] / 3.0, 'sf',
         'four faces, 3 uses', {'avoid': r'footing'}),
        ('clamp', ['column clamp', 'column form clamp', 'yoke'], lambda p: p['height'] / 2.0 / 3.0, 'ea', 'clamps at 24", 3 uses'),
        ('chamfer', ['chamfer strip', 'chamfer'], lambda p: 4 * p['height'], 'lf', 'four corners'),
        ('oil', ['form release', 'form oil', 'release agent'], 0.01, 'gal', 'per column'),
        ('cure', ['curing compound'], 0.02, 'gal', 'per column face area'),
    ], {'size': P(18, 'Column size', 'in', (r'(\d{2})\s*(?:"|in)?\s*(?:sq|x\s*\d{2})',)), 'height': P(12, 'Column height', 'ft', HEIGHT_READ),
        'verts': P(8, 'Vertical bars', 'bars', (r'\((\d{1,2})\)\s*#\d',))}),

    recipe('ra_equipment_pad', 'Equipment pad {pad_l} x {pad_w} ft x {pad_t}": {concrete}', 'concrete', 'count', r'equipment pad|housekeeping pad|' + CONC, [
        ('concrete', ['ready mix concrete', 'concrete', 'psi'], lambda p: p['pad_l'] * p['pad_w'] * p['pad_t'] / 12.0 / 27.0 * 1.08, 'cy',
         'L x W x {pad_t}" / 27, +8% for a small pour', {'avoid': CONC_AVOID}),
        ('rebar', ['rebar #4', 'rebar #3', 'rebar'], lambda p: 2 * p['pad_l'] * p['pad_w'] * 0.668 * 1.1, 'lb',
         '#4 at 12" each way, +10%', {'prefer': r'#4', 'avoid': REBAR_AVOID}),
        ('form', ['form lumber', 'plyform', 'edge form', '2x form'], lambda p: 2 * (p['pad_l'] + p['pad_w']) * 1.1, 'lf', 'perimeter + 10%'),
        ('anchor', ['wedge anchor', 'anchor bolt', 'epoxy anchor', 'expansion anchor', 'anchor rod'], 4, 'ea', 'four equipment anchors',
         {'avoid': r'pemb|adhesive only'}),
        ('dowel', ['rebar dowel', 'dowel bar', 'rebar #4'], 6 * 0.668, 'lb', 'six #4 x 12" epoxy dowels into the slab', {'avoid': REBAR_AVOID}),
        ('chamfer', ['chamfer strip', 'chamfer'], lambda p: 2 * (p['pad_l'] + p['pad_w']), 'lf', 'top edge'),
        ('grout', ['nonshrink grout', 'non-shrink grout', 'machinery grout', 'grout'], 1, 'ea', 'one bag of grout under the baseplate',
         {'avoid': r'tile|masonry|cmu'}),
        ('cure', ['curing compound'], 0.03, 'gal', 'per pad'),
    ], {'pad_l': P(4, 'Pad length', 'ft', (r'(\d{1,2})\s*(?:\'|ft)?\s*x\s*\d{1,2}\s*(?:\'|ft)?\s*(?:pad|x)',)),
        'pad_w': P(4, 'Pad width', 'ft', (r'\d{1,2}\s*(?:\'|ft)?\s*x\s*(\d{1,2})\s*(?:\'|ft)?\s*(?:pad|x)',)),
        'pad_t': P(6, 'Pad thickness', 'in', (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:thick\s*)?(?:housekeeping|equipment|pad)',))}),

    recipe('ra_bollard', 'Pipe bollard: {bollard}', 'sitework', 'count', r'bollard', [
        ('bollard', ['steel pipe bollard', 'pipe bollard', 'bollard'], 1, 'ea', 'one bollard', {'avoid': r'cover|sleeve|light|cap|base plate'}),
        ('concrete', ['ready mix concrete', 'concrete', 'psi'], lambda p: 3.1416 * (p['dia'] / 24.0) ** 2 * p['deep'] / 27.0 * 1.10 + 0.054, 'cy',
         '{dia}" hole x {deep} ft deep + 10%, plus the fill in a 6" pipe, 4 ft above grade', {'avoid': CONC_AVOID}),
        ('cover', ['bollard cover', 'bollard sleeve', 'bollard cover sleeve'], 1, 'ea', 'plastic cover sleeve in safety yellow'),
        ('cap', ['bollard cap', 'dome cap', 'pipe cap'], 1, 'ea', 'dome cap'),
        ('rebar', ['rebar #4', 'rebar #5'], 4 * 2.5 * 0.668, 'lb', 'four #4 bars x 30" in the footing', {'avoid': REBAR_AVOID}),
        ('paint', ['safety yellow paint', 'traffic paint', 'enamel paint'], 0.03, 'gal', 'field coat when no sleeve is used'),
        ('tape', ['reflective tape', 'bollard reflective'], 1, 'ea', 'one reflective band'),
    ], {'dia': P(18, 'Footing diameter', 'in', (r'(\d{2})\s*(?:"|in)\s*(?:dia|footing|hole)',)), 'deep': P(3, 'Footing depth', 'ft', DEPTH_READ)}),

    recipe('ra_sidewalk_cip', 'Concrete walk {thick}": {concrete}', 'concrete', 'area', r'sidewalk|walk|' + CONC, [
        ('concrete', ['ready mix concrete', 'concrete', 'psi'], lambda p: cy_of(p['thick'], 1.06), 'cy',
         '{thick}" / 12 / 27, +6% for subgrade variation', {'avoid': CONC_AVOID}),
        ('base', ['crushed stone base', 'aggregate base', 'crushed stone', 'gravel base'], lambda p: stone_ton(p['base']), 'ton',
         '{base}" of stone at 1.4 ton per CY, +5%', {'avoid': STONE_AVOID}),
        ('mesh', ['welded wire reinforcement', 'welded wire fabric', 'wwf', 'wire mesh'], 1.10, 'sf', 'walk area + 10% laps', {'avoid': r'fence|chain|stucco|lath'}),
        ('form', ['edge form', 'form lumber', '2x form', 'sidewalk form'], lambda p: 2.2 / p['width'], 'lf',
         'two edges of a {width} ft walk + 10%', {'avoid': r'stake'}),
        ('stake', ['form stake', 'wood stake'], lambda p: 2.0 / p['width'] / 3.0, 'ea', 'stakes at 3 ft each side'),
        ('joint', ['expansion joint filler', 'isolation joint', 'joint filler', 'expansion joint'], 0.04, 'lf', 'one 1/2" joint across at about 25 ft'),
        ('sealant', ['joint sealant', 'polyurethane sealant', 'concrete sealant'], 0.004, 'ea', 'joints at 25 ft and at the abutments, one tube per 25 LF',
         {'avoid': SEALANT_AVOID}),
        ('cure', ['curing compound', 'cure and seal'], 0.005, 'gal', '200 SF per gallon'),
        ('dowel', ['rebar dowel', 'smooth dowel', 'dowel bar'], 0.04 * 4 * 0.668 / 4, 'lb', '#4 dowels at the expansion joints', {'avoid': REBAR_AVOID}),
    ], {'thick': P(4, 'Walk thickness', 'in', (r'(\d)\s*(?:"|in(?:ch)?)\s*(?:thick\s*)?(?:sidewalk|walk)',)),
        'base': P(4, 'Stone base depth', 'in', STONE_READ),
        'width': P(5, 'Walk width', 'ft', (r"(\d{1,2})\s*(?:'|ft)\s*(?:wide|sidewalk|walk)",))}),

    recipe('ra_concrete_pavement', 'Concrete pavement {thick}": {concrete}', 'concrete', 'area', r'paving|pavement|' + CONC, [
        ('concrete', ['ready mix concrete', 'concrete', 'psi'], lambda p: cy_of(p['thick'], 1.05), 'cy', '{thick}" / 12 / 27, +5%', {'avoid': CONC_AVOID}),
        ('rebar', ['rebar #4', 'rebar #5', 'rebar'], lambda p: 2 * 12.0 / 18.0 * 0.668 * 1.12, 'lb', '#4 at 18" each way, +12% laps',
         {'prefer': r'#4', 'avoid': REBAR_AVOID}),
        ('base', ['crushed stone base', 'aggregate base', 'crushed stone', 'dga'], lambda p: stone_ton(p['base']), 'ton',
         '{base}" of stone at 1.4 ton per CY, +5%', {'avoid': STONE_AVOID}),
        ('basket', ['dowel basket', 'dowel bar basket', 'load transfer basket'], lambda p: 1.0 / p['joint_ft'], 'lf',
         'one basket across a 12 ft lane at each transverse joint every {joint_ft} ft', {'avoid': r'tie'}),
        ('tie', ['tie bar', 'rebar tie bar', 'rebar #4'], lambda p: (30.0 / 12.0 / 2.5) / 12.0 * 0.668 * 12.0 / 12.0, 'lb',
         '#4 tie bars x 30" at 30" o.c. on longitudinal joints', {'avoid': REBAR_AVOID}),
        ('form', ['edge form', 'steel form', 'form lumber', '2x form'], 2.2 / 12.0, 'lf', 'two lane edges per 12 ft lane + 10%'),
        ('rod', ['backer rod', 'joint backer'], lambda p: 1.0 / p['joint_ft'] + 1.0 / 12.0, 'lf', 'transverse joints every {joint_ft} ft + longitudinal joint per 12 ft lane'),
        ('seal', ['joint sealant', 'hot pour sealant', 'silicone sealant', 'pavement joint sealant'], lambda p: (1.0 / p['joint_ft'] + 1.0 / 12.0) / 100.0, 'gal',
         '3/8" x 1/2" joint, about 100 LF per gallon', {'avoid': SEALANT_AVOID}),
        ('cure', ['curing compound', 'membrane curing compound'], 0.005, 'gal', '200 SF per gallon'),
    ], {'thick': P(8, 'Pavement thickness', 'in', (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:thick\s*)?(?:concrete\s*)?(?:paving|pavement)',)),
        'base': P(6, 'Stone base depth', 'in', STONE_READ), 'joint_ft': P(15, 'Joint spacing', 'ft')}),

    recipe('curb_gutter', 'Curb and gutter: {concrete}', 'sitework', 'linear', CONC, [
        ('concrete', ['ready-mix concrete 3500', 'ready-mix concrete', 'concrete'], lambda p: p['section'] / 27.0 * 1.05, 'cy',
         '{section} SF section / 27 + 5%', {'avoid': CONC_AVOID}),
        ('base', ['crushed stone base', 'aggregate base', 'crushed stone'], lambda p: 0.5 * 2.5 / 27.0 * 1.4 * 1.05, 'ton',
         '6" x 30" base, 1.4 ton/CY', {'avoid': STONE_AVOID}),
        ('rebar', ['rebar #4', 'rebar'], 1.4, 'lb', 'two continuous #4 + 5%', {'prefer': r'#4', 'avoid': REBAR_AVOID}),
        ('form', ['curb form', 'form lumber', '2x form', 'flexible form'], 2.2, 'lf', 'front and back forms + 10% when not extruded'),
        ('joint', ['expansion joint filler', 'joint filler', 'isolation joint'], 0.1, 'lf', 'one 1/2" joint per 20 ft, 2 ft tall'),
        ('dowel', ['smooth dowel', 'dowel bar', 'rebar dowel'], 0.1 * 0.668 * 1.5, 'lb', 'two 18" dowels at each joint', {'avoid': REBAR_AVOID}),
        ('cure', ['curing compound', 'cure and seal'], 0.02, 'gal', '4 SF of surface per LF at 200 SF per gallon'),
        ('seal', ['joint sealant', 'polyurethane sealant'], 0.004, 'ea', 'joints at the gutter pan', {'avoid': SEALANT_AVOID}),
    ], {'section': P(2.0, 'Curb and gutter section', 'SF')}),

    recipe('ra_curb_ramp', 'ADA curb ramp: {dw}', 'concrete', 'count', r'detectable warning|truncated dome|curb ramp|ada ramp', [
        ('dw', ['detectable warning', 'truncated dome panel', 'detectable warning tile', 'tactile warning'], lambda p: p['dw_sf'], 'sf',
         '{dw_sf} SF of warning surface per ramp + cuts', {'avoid': r'adhesive|fastener'}),
        ('concrete', ['ready mix concrete', 'concrete', 'psi'], lambda p: p['ramp_sf'] * p['thick'] / 12.0 / 27.0 * 1.08, 'cy',
         '{ramp_sf} SF ramp x {thick}" / 27, +8%', {'avoid': CONC_AVOID}),
        ('base', ['crushed stone base', 'aggregate base', 'crushed stone'], lambda p: p['ramp_sf'] * stone_ton(4), 'ton', '4" stone under the ramp', {'avoid': STONE_AVOID}),
        ('rebar', ['rebar #4', 'rebar'], lambda p: p['ramp_sf'] * 0.6, 'lb', '#4 at 18" each way = 0.6 lb per SF', {'avoid': REBAR_AVOID, 'prefer': r'#4'}),
        ('form', ['edge form', 'form lumber', '2x form'], lambda p: 4.4 * math.sqrt(p['ramp_sf']), 'lf', 'perimeter + 10%'),
        ('joint', ['expansion joint filler', 'joint filler', 'isolation joint'], 12, 'lf', 'against the curb, walk and gutter'),
        ('sealant', ['joint sealant', 'polyurethane sealant'], 0.5, 'ea', 'joints at the curb and walk', {'avoid': SEALANT_AVOID}),
        ('cure', ['curing compound'], lambda p: p['ramp_sf'] / 200.0, 'gal', '200 SF per gallon'),
        ('fastener', ['dome panel anchor', 'concrete anchor', 'panel fastener'], 12, 'ea', 'anchors for cast-in-place warning panels',
         {'avoid': r'pemb'}),
    ], {'ramp_sf': P(60, 'Ramp and landing area', 'SF'), 'thick': P(6, 'Ramp thickness', 'in'), 'dw_sf': P(10, 'Detectable warning area', 'SF')}),

    # ── 04 masonry ───────────────────────────────────────────────────────────────────────────────────────────────
    recipe('cmu', 'CMU wall: {block}', 'masonry', 'area', r'cmu|concrete block|masonry unit|\bblock\b', [
        ('block', ['concrete masonry unit', 'cmu', 'concrete block'], 1.125 * 1.05, 'ea',
         '1.125 blocks per SF + 5% breakage', {'avoid': r'bond beam|lintel|cap|cinder|retaining|pavers?|control'}),
        ('mortar', ['masonry mortar', 'mortar type s', 'mortar type n', 'mortar mix', 'masonry cement'], lambda p: 1.125 / p['mortar_blocks'], 'ea',
         '1 bag (80 lb) per {mortar_blocks} blocks', {'avoid': r'net|grout|thinset|tile'}),
        ('rebar', ['rebar #5', 'rebar #4', 'rebar #6', 'rebar'], lambda p: 12.0 / p['rebar_oc'] * 1.043 * 1.15, 'lb',
         'one bar every {rebar_oc}" of wall, floor to top, +15% laps and dowels', {'avoid': REBAR_AVOID, 'prefer': r'#5'}),
        ('joint', ['joint reinforcement', 'ladder reinforcement', 'truss reinforcement', 'ladur', 'truss wire', 'ladder wire'],
         lambda p: 12.0 / p['joint_oc'] * 1.05, 'lf', 'one line every {joint_oc}" of height + 5% laps', {'avoid': r'brick|veneer'}),
        ('grout', ['masonry grout', 'coarse grout', 'core fill', 'grout'], lambda p: p['grout_cf'] / 27.0 * 1.10, 'cy',
         '{grout_cf} CF per SF of wall (grouted cells) + 10%', {'avoid': r'tile|epoxy|non-?shrink|sanded|unsanded'}),
        ('bondbeam', ['bond beam block', 'u-block', 'bond beam'], lambda p: 1.125 * (2.0 / 3.0) / p['height'], 'ea',
         'one bond beam course (8") per {height} ft of wall height, in place of plain block'),
        ('cj', ['control joint', 'rubber control joint', 'cmu control joint'], 0.04, 'lf', 'control joints at 25 ft: 1 LF per 25 SF'),
        ('sealant', ['masonry sealant', 'polyurethane sealant', 'joint sealant'], 0.002, 'ea', 'control joint sealant, one tube per 25 LF', {'avoid': SEALANT_AVOID}),
        ('anchor', ['wall anchor', 'masonry anchor', 'dovetail anchor', 'tie'], 0.03, 'ea', 'anchors to the structure at 32" vertical, 4 ft horizontal'),
        ('water', ['masonry water repellent', 'water repellent', 'block sealer', 'masonry sealer'], 0.0033, 'gal', 'one coat at 300 SF per gallon',
         {'avoid': r'concrete floor'}),
    ], {'mortar_blocks': P(30, 'Blocks per bag of mortar', 'blocks'), 'joint_oc': P(16, 'Joint reinforcement spacing', 'in'),
        'grout_cf': P(0.1, 'Grout', 'CF per SF of wall'), 'rebar_oc': P(32, 'Vertical bar spacing', 'in o.c.', (r'#\d\s*@\s*(\d{2})',)),
        'height': P(10, 'Wall height', 'ft', HEIGHT_READ)}),

    recipe('ra_bond_beam', 'Bond beam: {block}', 'masonry', 'linear', r'bond beam|u-block|lintel block', [
        ('block', ['bond beam block', 'u-block', 'bond beam', 'lintel block'], 1.5 * 1.05, 'ea', '1.5 blocks per LF (16" long) + 5%'),
        ('rebar', ['rebar #5', 'rebar #4', 'rebar #6', 'rebar'], lambda p: p['bars'] * 1.10 * 1.043, 'lb', '{bars} continuous bars + 10% laps',
         {'avoid': REBAR_AVOID, 'prefer': r'#5'}),
        ('grout', ['masonry grout', 'coarse grout', 'core fill'], lambda p: 0.30 / 27.0 * 1.10, 'cy',
         '8" x 8" course filled solid: 0.3 CF per LF + 10%', {'avoid': r'tile|epoxy|non-?shrink'}),
        ('mortar', ['masonry mortar', 'mortar type s', 'mortar mix'], 1.5 / 30.0, 'ea', '1 bag per 30 blocks', {'avoid': r'net|grout|thinset|tile'}),
        ('screen', ['cell screen', 'cell cap', 'cleanout screen', 'metal lath'], 1.0, 'lf', 'screen under the bond beam to hold the grout'),
        ('anchor', ['wall anchor', 'anchor bolt', 'j-bolt'], 0.25, 'ea', 'roof or floor anchors at 4 ft', {'avoid': r'pemb'}),
    ], {'bars': P(2, 'Continuous bars', 'bars', (r'\((\d)\)\s*#\d',))}),

    recipe('brick_veneer', 'Brick veneer: {brick}', 'masonry', 'area', r'face brick|modular brick|brick', [
        ('brick', ['face brick', 'modular brick', 'brick'], lambda p: p['per_sf'] * 1.05, 'ea', '{per_sf} brick per SF + 5%',
         {'avoid': r'tie|mortar|vent|weep|flashing|paver|firebrick|cleaner|sealer'}),
        ('mortar', ['masonry mortar', 'mortar type n', 'mortar type s', 'mortar'], lambda p: p['per_sf'] / 125.0, 'ea',
         'one 80 lb bag per 125 brick', {'avoid': r'net|grout|thinset|tile'}),
        ('sand', ['mason sand', 'masonry sand', 'mortar sand'], lambda p: p['per_sf'] / 1000.0 * 0.45, 'ton',
         'about 0.45 ton of sand per 1,000 brick when mortar is mixed on site', {'avoid': r'bedding|play|paver'}),
        ('tie', ['veneer tie', 'brick tie', 'wall tie', 'adjustable anchor', 'cavity wall tie'], 1 / 2.67, 'ea',
         'one tie per 2.67 SF (16" x 24")'),
        ('joint', ['joint reinforcement', 'ladder reinforcement', 'ladur'], 0.55, 'lf', 'one line every 3 courses (24") + laps'),
        ('flash', ['through-wall flashing', 'masonry flashing', 'flashing membrane', 'flashing'], 0.06, 'lf',
         'base and lintel flashing: 1 LF per 17 SF of wall + laps', {'avoid': r'roof|valley'}),
        ('weep', ['weep vent', 'weep hole', 'weep', 'cotton rope weep'], 0.03, 'ea', 'weeps at 24" above flashing, 1 per 33 SF of wall'),
        ('cavity', ['mortar net', 'cavity drainage mat', 'cavity mat', 'mortar deflector'], 0.06, 'lf', 'drainage mat at the base and lintels'),
        ('cleaner', ['brick cleaner', 'masonry cleaner', 'cleaning solution'], 0.01, 'gal', 'one cleaning at 100 SF per gallon diluted'),
        ('sealant', ['masonry sealant', 'polyurethane sealant', 'joint sealant'], 0.003, 'ea', 'expansion and control joints at 20 ft', {'avoid': SEALANT_AVOID}),
    ], {'per_sf': P(6.75, 'Modular brick', 'per SF')}),

    recipe('ra_masonry_lintel', 'Lintel over opening {span} ft: {angle}', 'structural steel', 'count', r'lintel|loose angle|steel angle', [
        ('angle', ['steel lintel angle', 'lintel angle', 'loose lintel', 'steel angle', 'angle lintel'], lambda p: (p['span'] + 1.33) * p['legs'], 'lf',
         'opening + 8" bearing each end, {legs} angle(s) for the wall thickness', {'avoid': r'bolt|clip|anchor|stud'}),
        ('flash', ['through-wall flashing', 'masonry flashing', 'flashing'], lambda p: p['span'] + 1.33 + 0.5, 'lf', 'across the opening + 8" each end and end dams',
         {'avoid': r'roof|valley'}),
        ('weep', ['weep vent', 'weep hole', 'weep'], lambda p: max(2.0, math.ceil((p['span'] + 1.33) / 2.0)), 'ea', 'weeps at 24" over the lintel'),
        ('paint', ['rust inhibitive primer', 'galvanizing paint', 'cold galvanizing', 'zinc rich primer'], 0.02, 'gal', 'field touch-up at the cuts and welds'),
        ('sealant', ['masonry sealant', 'polyurethane sealant'], 0.5, 'ea', 'sealant joint under the lintel', {'avoid': SEALANT_AVOID}),
        ('rod', ['backer rod'], lambda p: p['span'] + 1.33, 'lf', 'joint backer under the lintel'),
        ('shim', ['steel shim', 'shim'], 4, 'ea', 'bearing shims'),
    ], {'span': P(3, 'Opening width', 'ft', (r"(\d{1,2})\s*(?:'|ft)\s*(?:opening|wide|lintel)",)), 'legs': P(1, 'Angles per lintel', 'angles', ((r'\bdouble angle|2\s*angles?|\(2\)', 2),))}),

    recipe('ra_masonry_flashing', 'Masonry flashing and weeps: {flash}', 'masonry', 'linear', r'through[- ]wall flashing|masonry flashing|flashing membrane', [
        ('flash', ['through-wall flashing', 'masonry flashing', 'flashing membrane', 'flashing'], 1.12, 'lf', 'run + 6" laps and end dams, +12%',
         {'avoid': r'roof|valley|window'}),
        ('weep', ['weep vent', 'weep hole', 'weep', 'cotton rope weep'], 0.5, 'ea', 'weeps at 24" o.c.'),
        ('bar', ['termination bar', 'counterflashing termination bar'], 1.0, 'lf', 'where the flashing ends on the backup'),
        ('sealant', ['masonry sealant', 'polyurethane sealant', 'flashing sealant', 'lap sealant'], 0.04, 'ea', 'laps and terminations at 25 LF per tube', {'avoid': SEALANT_AVOID}),
        ('mat', ['mortar net', 'cavity drainage mat', 'cavity mat'], 1.0, 'lf', 'drainage mat above the flashing'),
        ('adhesive', ['flashing adhesive', 'flashing mastic', 'mastic'], 0.005, 'gal', 'primer or mastic at the backup'),
    ]),

    recipe('ra_stone_veneer', 'Adhered stone veneer: {stone}', 'masonry', 'area', r'stone veneer|manufactured stone|cultured stone|ledgestone|adhered stone', [
        ('stone', ['stone veneer', 'manufactured stone', 'adhered stone', 'ledgestone'], 1.10, 'sf', 'wall area + 10% for cuts and corners',
         {'avoid': r'corner|mortar|lath|flashing'}),
        ('mortar', ['stone veneer mortar', 'type s mortar', 'veneer mortar', 'masonry mortar'], 0.025, 'ea', 'scratch coat 1/2" and buttering, one 80 lb bag per 40 SF',
         {'avoid': r'net|thinset'}),
        ('lath', ['galvanized metal lath', 'metal lath', 'self-furred lath', 'expanded lath'], 1.10, 'sf', 'wall area + 10% laps'),
        ('wrb', ['water resistive barrier', 'building paper', 'grade d paper', 'house wrap'], 2 * 1.10, 'sf', 'two layers over the sheathing + 10% laps'),
        ('screw', ['lath fastener', 'galvanized screw', 'self-drilling screw'], 0.7, 'ea', 'lath fasteners at 6" on studs, 1 per 1.4 SF'),
        ('flash', ['weep screed', 'flashing', 'casing bead'], 0.06, 'lf', 'weep screed at the base and flashing at the heads'),
        ('grout', ['stone veneer grout', 'masonry grout', 'veneer grout'], 0.01, 'ea', 'grout bag per 100 SF for raked joints'),
        ('seal', ['stone sealer', 'masonry sealer', 'water repellent'], 0.0033, 'gal', 'one coat at 300 SF per gallon'),
    ]),

    # ── 05 metals ────────────────────────────────────────────────────────────────────────────────────────────────
    recipe('steel_beam', 'Steel beam: {beam}', 'structural steel', 'linear', r'\bw\d{1,2}x\d{2,3}\b|wide flange|hss|beam', [
        ('beam', ['wide flange beam', 'wide flange', 'beam', 'hss', 'steel beam'], 1.02, 'lf', 'beam length + 2% for cuts and camber',
         {'avoid': r'bolt|plate|angle|stud|anchor|clip|primer'}),
        ('bolt', ['a325 bolt', 'high strength bolt', 'structural bolt', 'bolt'], lambda p: p['bolts_lf'], 'ea', '{bolts_lf} bolts per LF',
         {'avoid': r'anchor|j-bolt|carriage|machine|lag'}),
        ('tab', ['shear tab', 'shear plate', 'single plate connection', 'clip angle', 'connection angle'], 0.1, 'ea', 'two end connections on a 20 ft beam'),
        ('stud', ['shear stud', 'headed stud', 'welded stud'], 1.0, 'ea', 'composite studs at 12" o.c. when the beam is composite'),
        ('weld', ['welding rod', 'welding electrode', 'weld wire', 'e70'], 0.1, 'lb', 'field welds at 0.1 lb per LF'),
        ('primer', ['shop primer', 'primer', 'zinc primer', 'touch up primer'], lambda p: p['primer_gal'], 'gal', '{primer_gal} gal per LF for touch-up',
         {'avoid': r'wall|drywall|latex'}),
        ('shim', ['steel shim', 'shim pack', 'shim'], 0.1, 'ea', 'bearing and erection shims'),
    ], {'bolts_lf': P(0.35, 'Bolts', 'per LF'), 'primer_gal': P(0.002, 'Touch-up primer', 'gal per LF')}),

    recipe('ra_steel_column', 'Steel column {height} ft: {column}', 'structural steel', 'count', r'steel column|column|hss|\bw\d{1,2}x\d{2,3}\b', [
        ('column', ['steel column', 'hss column', 'wide flange column', 'pipe column', 'hss'], lambda p: p['height'] * 1.02, 'lf', 'story height + 2% cuts',
         {'avoid': r'base plate|cap plate|cover|form|concrete|bolt|anchor'}),
        ('base', ['base plate', 'column base plate'], 1, 'ea', 'one base plate'),
        ('cap', ['cap plate', 'column cap plate', 'splice plate'], 1, 'ea', 'one cap or splice plate'),
        ('rod', ['anchor rod', 'anchor bolt', 'f1554 anchor'], 4, 'ea', 'four anchor rods per base', {'avoid': r'pemb'}),
        ('nut', ['heavy hex nut', 'anchor nut', 'hex nut', 'plate washer'], 12, 'ea', 'two nuts and a washer per rod'),
        ('grout', ['nonshrink grout', 'non-shrink grout', 'base plate grout', 'grout'], 1, 'ea', 'one bag under the base plate', {'avoid': r'tile|masonry|cmu'}),
        ('bolt', ['a325 bolt', 'high strength bolt', 'structural bolt'], 8, 'ea', 'beam connections, 8 per column', {'avoid': r'anchor|j-bolt'}),
        ('weld', ['welding rod', 'welding electrode', 'weld wire'], lambda p: p['height'] * 0.2, 'lb', 'plate welds and field welds'),
        ('primer', ['shop primer', 'primer', 'zinc primer'], 0.05, 'gal', 'touch-up per column', {'avoid': r'wall|drywall|latex'}),
    ], {'height': P(12, 'Column height', 'ft', HEIGHT_READ)}),

    recipe('deck', 'Metal deck: {deck}', 'structural steel', 'area', r'\bdeck\b', [
        ('deck', ['steel deck', 'metal deck', 'composite deck', 'roof deck', 'deck'], 1.08, 'sf', 'deck area + 8% for laps and cuts',
         {'avoid': r'screw|closure|stud|pour stop|plank|wood|composite decking|trex|dock'}),
        ('stud', ['shear stud', 'headed stud', 'welded stud'], lambda p: 1.0 / p['stud_sf'], 'ea', 'one per {stud_sf} SF'),
        ('screw', ['deck screw', 'self drilling screw', 'metal deck screw', 'tek screw', 'puddle weld washer'], 0.75, 'ea',
         'support fasteners at 12" on 5 ft joist spacing plus sidelaps at 18"'),
        ('closure', ['cell closure', 'end closure', 'closure strip', 'deck closure'], 0.05, 'lf', 'ends and column cutouts'),
        ('pour', ['pour stop', 'edge form', 'slab edge'], 0.04, 'lf', 'perimeter pour stop angle'),
        ('mesh', ['welded wire reinforcement', 'welded wire fabric', 'wwf'], 1.10, 'sf', 'composite slab mesh + 10% laps', {'avoid': r'fence|chain'}),
        ('concrete', ['ready mix concrete', 'concrete', 'psi'], lambda p: p['conc_in'] / 12.0 / 27.0 * 1.05, 'cy',
         '{conc_in}" average thickness including the flutes, +5%', {'avoid': CONC_AVOID}),
        ('chair', ['wire bar chair', 'mesh chair', 'slab bolster'], 0.25, 'ea', 'mesh supports at 1 per 4 SF'),
        ('paint', ['galvanizing paint', 'cold galvanizing', 'touch up paint'], 0.0005, 'gal', 'touch-up at welds'),
    ], {'stud_sf': P(1.1, 'Floor area per shear stud', 'SF'), 'conc_in': P(4.5, 'Average slab thickness over the deck', 'in')}),

    recipe('ra_steel_joist', 'Steel joist {span} ft @ {oc} ft: {joist}', 'structural steel', 'linear', r'bar joist|open web|k-series|lh-series|joist\b|\bk\d{1,2}\b', [
        ('joist', ['steel joist', 'open web steel joist', 'bar joist', 'k-series joist', 'joist'], 1.0, 'lf', 'joist length',
         {'avoid': r'hanger|wood|lvl|i-joist|bridging|bearing|seat'}),
        ('bridging', ['joist bridging', 'horizontal bridging', 'bridging angle', 'x bridging', 'bridging'], lambda p: p['oc'] / 10.0 * 1.05, 'lf',
         'one row of bridging every 10 ft along the joist, {oc} ft across + 5%', {'avoid': r'wood|solid blocking|hanger'}),
        ('plate', ['bearing plate', 'joist bearing plate', 'seat plate'], lambda p: 2.0 / p['span'], 'ea', 'one plate at each end'),
        ('weld', ['welding rod', 'welding electrode', 'weld wire'], lambda p: 0.5 / p['span'] * 4, 'lb', 'seat welds'),
        ('anchor', ['masonry anchor', 'joist anchor', 'wall anchor', 'anchor bolt'], lambda p: 2.0 / p['span'], 'ea', 'anchors at bearing on masonry'),
        ('primer', ['shop primer', 'zinc primer', 'touch up primer'], 0.002, 'gal', 'touch-up at welds and bridging', {'avoid': r'wall|drywall|latex'}),
        ('bolt', ['a307 bolt', 'bridging bolt', 'machine bolt'], lambda p: 2.0 * p['oc'] / 10.0 / p['oc'] * 2, 'ea', 'bridging connections'),
    ], {'span': P(30, 'Joist span', 'ft', (r"(\d{2})\s*(?:'|ft)\s*(?:span|joist|k-?series)",)), 'oc': P(5, 'Joist spacing', 'ft', (r"@\s*(\d(?:\.\d)?)\s*(?:'|ft)\s*o\.?c",))}),

    recipe('ra_cfs_wall', 'Structural stud wall {height} ft @ {oc}" o.c.: {stud}', 'structural steel', 'linear', r'structural stud|axial stud|load-?bearing stud|\b(?:12|14|16|18)\s?ga|\b\d{3}s\d{3}-\d{2}', [
        ('stud', ['structural stud', 'steel stud', 'cold formed stud', 'axial stud', 'stud'], lambda p: p['height'] * (12.0 / p['oc'] + 1.0) * 1.05, 'lf',
         '{height} ft studs at {oc}" plus the end stud, +5%', {'avoid': r'track|runner|clip|screw|drywall|furring|wood|plate|anchor|bolt|hat'}),
        ('track', ['structural track', 'steel track', 'stud track', 'track', 'runner'], 2.1, 'lf', 'top and bottom track + 5%',
         {'avoid': r'drywall|lighting|curtain|door|ceiling|ladder|cable|slide|drawer|crane|deflection'}),
        ('bridging', ['bridging channel', 'cold rolled channel', 'cold formed bridging', 'bridging'], lambda p: max(1.0, math.ceil(p['height'] / 4.0) - 1) * 1.05, 'lf',
         'one row of bridging every 4 ft of height'),
        ('clip', ['bridging clip', 'clip angle', 'stud clip'], lambda p: 12.0 / p['oc'] * max(1.0, math.ceil(p['height'] / 4.0) - 1), 'ea', 'one clip at each stud per row'),
        ('screw', ['self drilling screw', 'framing screw', 'tek screw', 'metal framing screw'], lambda p: (12.0 / p['oc'] + 1.0) * 8, 'ea',
         'four screws at each end of every stud'),
        ('anchor', ['concrete anchor', 'powder actuated fastener', 'wedge anchor', 'track anchor'], 0.5, 'ea', 'track anchors at 24" o.c.', {'avoid': r'pemb'}),
        ('strap', ['flat strap', 'steel strap', 'strap bracing'], lambda p: 2.0 * p['height'] / 12.0, 'lf', 'strap bracing in the shear bays'),
        ('deflect', ['deflection track', 'slotted track'], 1.0, 'lf', 'deflection track under the structure when the stud is non-bearing at the top'),
    ], {'height': P(10, 'Wall height', 'ft', HEIGHT_READ), 'oc': P(16, 'Stud spacing', 'in o.c.', SPACING_READ)}),

    recipe('guardrail', 'Pipe guardrail: {rail}', 'structural steel', 'linear', r'handrail|guardrail|pipe rail', [
        ('rail', ['pipe handrail', 'pipe rail', 'handrail'], lambda p: p['rails'] * 1.05, 'lf', '{rails} rails (top and mid) + 5%', {'avoid': r'post|flange|bracket|fitting|cap'}),
        ('post', ['rail post', 'pipe rail post', 'post'], lambda p: 1.0 / p['post_ft'], 'ea', 'posts at {post_ft} ft', {'avoid': r'cap|line post|fence'}),
        ('flange', ['base flange', 'rail base flange', 'flange', 'floor flange'], lambda p: 1.0 / p['post_ft'], 'ea', 'one flange per post'),
        ('anchor', ['wedge anchor', 'expansion anchor', 'concrete anchor', 'epoxy anchor'], lambda p: 4.0 / p['post_ft'], 'ea', 'four anchors per flange',
         {'avoid': r'pemb'}),
        ('fitting', ['rail fitting', 'pipe rail tee', 'pipe rail elbow', 'handrail fitting', 'slip-on tee'], lambda p: 2.0 / p['post_ft'] + 0.05, 'ea',
         'two tees or elbows per post, ends and corners'),
        ('toe', ['toe plate', 'toe board', 'kick plate'], 1.05, 'lf', 'toe plate where required + 5%'),
        ('paint', ['galvanizing paint', 'cold galvanizing', 'rust inhibitive primer', 'enamel'], 0.015, 'gal', 'touch-up, 6 SF of pipe per LF at 400 SF per gallon'),
    ], {'post_ft': P(5, 'Post spacing', 'ft', (r"posts?\s*(?:@|at)\s*(\d(?:\.\d)?)\s*(?:'|ft)",)), 'rails': P(2, 'Rails', 'rails')}),

    recipe('rail', 'Railing: {rail}', 'structural steel', 'linear', r'handrail|guardrail|railing', [
        ('rail', ['handrail', 'guardrail', 'railing', 'wall handrail'], 1.05, 'lf', 'run length + 5% for returns and cuts', {'avoid': r'bracket|post|fitting|cap'}),
        ('bracket', ['handrail bracket', 'wall bracket', 'rail bracket'], lambda p: 1.0 / p['bracket_ft'], 'ea', 'brackets at {bracket_ft} ft'),
        ('return', ['rail return', 'wall return', 'end cap', 'handrail return'], 0.2, 'ea', 'returns at each end of a 10 ft run'),
        ('screw', ['lag screw', 'wood screw', 'toggle bolt', 'concrete screw'], lambda p: 3.0 / p['bracket_ft'], 'ea', 'three fasteners per bracket'),
        ('splice', ['rail splice', 'handrail splice', 'coupling', 'connector'], 0.1, 'ea', 'a joint every 10 ft'),
    ], {'bracket_ft': P(4, 'Bracket spacing', 'ft')}),

    recipe('ra_roof_ladder', 'Fixed ladder {height} ft: {ladder}', 'structural steel', 'linear', r'fixed ladder|roof ladder|steel ladder|ship ladder|ladder', [
        ('ladder', ['fixed ladder', 'roof ladder', 'steel ladder', 'ladder'], 1.0, 'lf', 'ladder length', {'avoid': r'cage|bracket|extension|step'}),
        ('cage', ['ladder safety cage', 'safety cage', 'ladder cage'], lambda p: max(p['height'] - 7.0, 0.0) / p['height'], 'lf',
         'cage from 7 ft up to the top of a {height} ft ladder'),
        ('bracket', ['ladder bracket', 'wall bracket', 'ladder standoff'], 0.25, 'ea', 'brackets at 4 ft'),
        ('anchor', ['wedge anchor', 'expansion anchor', 'concrete anchor', 'lag screw'], 1.0, 'ea', 'four anchors per bracket'),
        ('ext', ['ladder extension', 'safety post', 'ladder safety rail'], 0.1, 'ea', 'one extension at the top'),
        ('paint', ['galvanizing paint', 'cold galvanizing', 'enamel', 'primer'], 0.01, 'gal', 'field coat'),
    ], {'height': P(15, 'Ladder height', 'ft', HEIGHT_READ)}),

    # ── 31 earthwork ─────────────────────────────────────────────────────────────────────────────────────────────
    recipe('ra_building_pad', 'Building pad: {fill} over {stone}', 'sitework', 'area', r'structural fill|select fill|engineered fill|building pad|borrow', [
        ('fill', ['structural fill', 'select fill', 'engineered fill', 'gravel borrow', 'borrow'], lambda p: p['fill_in'] / 12.0 / 27.0 * 1.4 * 1.2, 'ton',
         '{fill_in}" of fill, 1.4 ton per loose CY, +20% for compaction', {'avoid': r'topsoil|pipe'}),
        ('stone', ['crushed stone', 'drainage stone', '#57 stone', 'aggregate base', 'dga'], lambda p: stone_ton(p['stone_in']), 'ton',
         '{stone_in}" stone cap, +5%', {'avoid': STONE_AVOID}),
        ('fabric', ['geotextile separator', 'geotextile', 'separation fabric', 'woven geotextile'], 1.12, 'sf', 'pad area + 12% laps', {'avoid': r'silt|drain'}),
        ('grid', ['geogrid', 'biaxial geogrid', 'tensar'], 1.10, 'sf', 'pad area + 10% laps when the geotech report calls for it'),
        ('lime', ['hydrated lime', 'quicklime', 'soil stabilization lime'], lambda p: 0.04 * (p['fill_in'] / 12.0) / 2000.0 * 120.0 / 1.0, 'ton',
         '4% of soil weight at 120 lb per CF when lime stabilization is specified'),
    ], {'fill_in': P(12, 'Structural fill depth', 'in'), 'stone_in': P(6, 'Stone cap depth', 'in', STONE_READ)}),

    recipe('trench_bed', 'Pipe trench bedding: {sand}', 'sitework', 'linear', r'sand bedding|bedding|warning tape|tracer', [
        ('sand', ['sand bedding', 'bedding sand', 'bedding', 'pipe bedding'], lambda p: p['bed_cf'] / 27.0 * 1.4 * 1.05, 'ton', '{bed_cf} CF per LF, 1.4 ton/CY, +5%',
         {'avoid': r'topsoil|mason|play'}),
        ('tape', ['warning tape', 'utility warning tape', 'detectable tape', 'buried tape'], 1.05, 'lf', 'one line above the pipe + 5%'),
        ('tracer', ['tracer wire', 'locating wire', 'tracer'], 1.05, 'lf', 'one wire along the pipe, +5% at risers and splices'),
        ('fabric', ['geotextile', 'filter fabric', 'trench fabric'], 0.2, 'sy', 'wrap in poor soils: 1.8 SF per LF'),
        ('conn', ['wire connector', 'tracer wire splice', 'wire nut'], 0.01, 'ea', 'splices every 100 ft'),
    ], {'bed_cf': P(5.2, 'Bedding', 'CF per LF')}),

    recipe('silt_fence', 'Silt fence: {fence}', 'sitework', 'linear', r'silt fence|sediment fence', [
        ('fence', ['silt fence', 'sediment control fence', 'silt fence fabric'], 1.05, 'lf', 'run + 5% laps and ends', {'avoid': r'stake|post|wire|ties'}),
        ('stake', ['wood stake', 'silt fence stake', 'steel post', 'stake'], lambda p: 1.0 / p['post_ft'], 'ea', 'stakes at {post_ft} ft', {'avoid': r'form'}),
        ('wire', ['welded wire fabric', 'wire backing', 'woven wire'], 1.0, 'lf', 'backing for super silt fence', {'avoid': r'chain'}),
        ('ties', ['zip tie', 'cable tie', 'tie wire', 'fabric ties'], lambda p: 4.0 / p['post_ft'], 'ea', 'four ties per post'),
    ], {'post_ft': P(6, 'Stake spacing', 'ft')}),

    recipe('ra_inlet_protection', 'Inlet protection: {sack}', 'sitework', 'count', r'inlet protection|silt sack|inlet filter|drain guard|inlet sediment', [
        ('sack', ['inlet protection', 'silt sack', 'inlet filter', 'storm drain inlet protection'], 1, 'ea', 'one per inlet'),
        ('stake', ['wood stake', 'steel post', 'stake'], 4, 'ea', 'four stakes for the surrounding fence'),
        ('fence', ['silt fence', 'sediment control fence'], 14, 'lf', '4 ft square around the inlet + laps', {'avoid': r'stake|post'}),
        ('stone', ['crushed stone', '#57 stone', 'rock'], 0.25, 'ton', 'ring of stone at the base'),
        ('bag', ['gravel bag', 'sand bag', 'rock bag'], 6, 'ea', 'bags to hold the sack at the curb'),
    ]),

    recipe('ra_construction_entrance', 'Construction entrance {ent_len} x {ent_wid} ft: {stone}', 'sitework', 'count',
           r'construction entrance|rock entrance|tracking pad|stabilized entrance|\b#?(?:1|2|3)\s*stone|\b[2-4]\s*(?:"|in)\s*(?:clean\s*)?stone|r-?4', [
        ('stone', ['construction entrance stone', 'crushed stone', '#2 stone', 'r-4 stone', 'aggregate', 'riprap'],
         lambda p: p['ent_len'] * p['ent_wid'] * p['ent_depth'] / 12.0 / 27.0 * 1.4 * 1.05, 'ton', 'L x W x {ent_depth}" at 1.4 ton per CY, +5%',
         {'avoid': r'topsoil|sand\b|bag\b|pipe|fence|inlet'}),
        ('fabric', ['geotextile separator', 'geotextile', 'woven geotextile', 'filter fabric'], lambda p: p['ent_len'] * p['ent_wid'] * 1.15, 'sf', 'footprint + 15% laps and edges',
         {'avoid': r'silt'}),
        ('sign', ['construction entrance sign', 'project entrance sign', 'truck entrance sign'], 1, 'ea', 'one warning sign at the entrance'),
        ('pipe', ['culvert pipe', 'hdpe pipe', 'corrugated pipe'], 20, 'lf', 'a 20 ft pipe under the pad when a ditch crosses it', {'avoid': r'fitting|band'}),
        ('stake', ['wood stake', 'steel stake', 'stake'], 8, 'ea', 'stakes to hold the fabric edges'),
    ], {'ent_len': P(50, 'Entrance length', 'ft'), 'ent_wid': P(20, 'Entrance width', 'ft'), 'ent_depth': P(8, 'Stone depth', 'in', STONE_READ)}),

    recipe('topsoil_blanket', 'Topsoil with erosion blanket: {soil}', 'landscaping', 'area', r'topsoil', [
        ('soil', ['topsoil', 'screened topsoil', 'loam'], lambda p: p['inches'] / 12.0 / 27.0 * 1.10, 'cy', '{inches}" deep + 10% settlement', {'avoid': r'bag'}),
        ('blanket', ['erosion control blanket', 'erosion blanket', 'straw blanket', 'coconut blanket'], 1.05, 'sf', 'area + 5% laps and anchor trenches'),
        ('seed', ['grass seed', 'lawn seed', 'erosion control seed', 'seed mix'], 0.0055, 'lb', '5 lb per 1,000 SF + 10%'),
        ('fert', ['starter fertilizer', 'fertilizer', '10-10-10'], 0.0125, 'lb', '12.5 lb per 1,000 SF'),
        ('staple', ['erosion blanket staple', 'staple', 'sod staple', 'u-pin'], 0.2, 'ea', 'staples at about 1 per 5 SF'),
        ('lime', ['agricultural lime', 'pelletized lime', 'lime'], 0.05, 'lb', '50 lb per 1,000 SF', {'avoid': r'hydrated|quick'}),
    ], {'inches': P(6, 'Topsoil depth', 'in', (r'(\d)\s*(?:"|in(?:ch)?)\s*topsoil',))}),

    recipe('ra_riprap', 'Riprap {depth}" deep: {stone}', 'sitework', 'area', r'riprap|rip rap|rock slope|rock protection|r-?\d{1,2}\b', [
        ('stone', ['riprap', 'rip rap', 'rock riprap', 'erosion control stone', 'class 1 riprap'], lambda p: p['depth'] / 12.0 / 27.0 * 1.4 * 1.10, 'ton',
         '{depth}" at 1.4 ton per CY, +10%', {'avoid': r'geotextile|fabric|pipe|bag'}),
        ('fabric', ['geotextile', 'riprap fabric', 'woven geotextile', 'filter fabric', 'non-woven geotextile'], 1.15, 'sf', 'area + 15% laps and key trench', {'avoid': r'silt'}),
        ('bedding', ['bedding stone', 'filter stone', 'crushed stone', '#57 stone'], lambda p: stone_ton(6), 'ton', '6" bedding layer when specified', {'avoid': STONE_AVOID}),
        ('pin', ['fabric pin', 'sod staple', 'staple', 'u-pin'], 0.1, 'ea', 'pins at 3 ft'),
    ], {'depth': P(18, 'Riprap depth', 'in', (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:deep\s*)?(?:riprap|rip rap)',))}),

    recipe('ra_retaining_wall', 'Segmental retaining wall {height} ft: {block}', 'sitework', 'area', r'retaining wall|segmental|\bsrw\b|wall block|keystone|allan block', [
        ('block', ['segmental retaining wall block', 'retaining wall block', 'wall block', 'srw block', 'retaining block'], 1.05, 'sf', 'face area + 5% breakage',
         {'avoid': r'cap|adhesive|geogrid|pin|drain|pipe'}),
        ('cap', ['wall cap', 'retaining wall cap', 'cap block', 'coping'], lambda p: 1.05 / p['height'], 'lf', 'one run of caps per {height} ft of face + 5%'),
        ('adhesive', ['block adhesive', 'wall cap adhesive', 'construction adhesive'], lambda p: 1.0 / p['height'] / 20.0, 'ea', 'one tube per 20 LF of cap'),
        ('stone', ['drainage stone', 'crushed stone', '#57 stone', 'clear stone', 'wall drainage aggregate'], lambda p: 1.0 / 27.0 * 1.4 * 1.10, 'ton',
         '12" of clear stone behind the face: 1 CF per SF + 10%', {'avoid': STONE_AVOID}),
        ('base', ['base stone', 'leveling pad stone', 'crushed stone', 'dga'], lambda p: 1.0 / p['height'] / 27.0 * 1.4 * 1.05, 'ton',
         '6" x 24" leveling pad per LF, spread over {height} ft of face', {'avoid': STONE_AVOID}),
        ('grid', ['geogrid', 'biaxial geogrid', 'uniaxial geogrid', 'soil reinforcement grid'], lambda p: p['grid'] * 1.10, 'sf',
         '{grid} SF of geogrid per SF of face + 10% laps'),
        ('fabric', ['geotextile', 'filter fabric', 'drainage fabric', 'non-woven geotextile'], 1.15, 'sf', 'wrap the drainage stone, +15%', {'avoid': r'silt'}),
        ('pipe', ['perforated drain pipe', 'perforated pipe', 'drain tile', '4 perforated pipe'], lambda p: 1.05 / p['height'], 'lf', '4" perforated pipe behind the base per LF of wall'),
        ('pin', ['retaining wall pin', 'srw pin', 'fiberglass pin', 'wall pin'], 1.0 / 1.5, 'ea', 'one pin per 1.5 SF of face when the block uses pins'),
    ], {'height': P(4, 'Wall height', 'ft', HEIGHT_READ), 'grid': P(0.7, 'Geogrid', 'SF per SF of face')}),

    # ── 32 exterior improvements ─────────────────────────────────────────────────────────────────────────────────
    recipe('ra_asphalt_paving', 'Asphalt pavement {thick}" on {base_depth}" stone: {asphalt}', 'sitework', 'area', r'asphalt|hma|hot mix|bituminous|surface course|binder course', [
        ('asphalt', ['hot mix asphalt', 'asphalt surface course', 'hma', 'asphalt paving', 'bituminous concrete', 'asphalt'], lambda p: p['thick'] * 110.0 / 9.0 / 2000.0 * 1.03, 'ton',
         '{thick}" at 110 lb per SY-inch, +3%', {'avoid': r'patch|cold|crack|seal ?coat|emulsion|tack|prime|sealer|binder oil|cutting|saw'}),
        ('base', ['aggregate base', 'crushed stone base', 'crushed stone', 'dga', 'base course', 'stone base'], lambda p: p['base_depth'] / 12.0 * 140.0 / 2000.0 * 1.05, 'ton',
         '{base_depth}" at 140 lb per CF compacted, +5%', {'avoid': STONE_AVOID}),
        ('tack', ['tack coat', 'asphalt emulsion', 'ss-1h', 'rs-1', 'cs-1'], 0.01, 'gal', '0.09 gal per SY between lifts'),
        ('prime', ['prime coat', 'mc-30', 'cutback asphalt', 'liquid asphalt'], 0.03, 'gal', '0.25 gal per SY on the stone base when specified'),
        ('fabric', ['paving fabric', 'geotextile', 'subgrade fabric', 'woven geotextile'], 1.10, 'sf', 'area + 10% laps when specified', {'avoid': r'silt'}),
        ('seal', ['crack sealant', 'pavement sealant', 'joint sealer'], 0.001, 'gal', 'joint and edge sealing at curbs and structures', {'avoid': SEALANT_AVOID}),
        ('stripe', ['traffic paint', 'pavement marking paint', 'parking lot paint'], 0.001, 'gal', 'allowance for striping at 1 gal per 1,000 SF'),
    ], {'thick': P(3, 'Asphalt thickness', 'in', (r'(\d(?:\.\d)?)\s*(?:"|in)\s*(?:asphalt|hma|surface|paving)',)),
        'base_depth': P(6, 'Aggregate base depth', 'in', (r'(\d{1,2})\s*(?:"|in)\s*(?:aggregate|base|stone|dga)',))}),

    recipe('ra_parking_stall', 'Parking stall: {stop}', 'sitework', 'count', r'wheel stop|parking bumper|car stop|parking block', [
        ('stop', ['concrete wheel stop', 'wheel stop', 'parking bumper', 'car stop', 'parking block'], 1, 'ea', 'one wheel stop per stall', {'avoid': r'pin|spike|adhesive'}),
        ('pin', ['wheel stop pin', 'rebar pin', 'parking block spike', 'wheel stop spike', 'rebar #5'], 2, 'ea', 'two pins per stop', {'avoid': r'mesh|chair'}),
        ('paint', ['traffic paint', 'pavement marking paint', 'parking lot paint', 'striping paint'], lambda p: p['paint_lf'] / 300.0, 'gal',
         '{paint_lf} LF of 4" stall lines at 300 LF per gallon'),
        ('beads', ['glass beads', 'reflective beads', 'drop-on beads'], lambda p: p['paint_lf'] / 300.0 * 6.0, 'lb', '6 lb of beads per gallon of paint'),
        ('sign', ['parking sign', 'reserved parking sign', 'accessible parking sign', 'ada parking sign'], 0.1, 'ea', 'a sign for 1 stall in 10'),
        ('post', ['sign post', 'u-channel post', 'square tube post', 'galvanized post'], 0.1, 'ea', 'one post per sign'),
        ('adhesive', ['construction adhesive', 'bumper adhesive'], 0.5, 'ea', 'for stops set on asphalt'),
    ], {'paint_lf': P(36, 'Stall line length', 'LF')}),

    recipe('ra_pavement_marking', 'Pavement striping: {paint}', 'sitework', 'linear', r'traffic paint|line stripe|striping|pavement marking|parking lot paint|line paint', [
        ('paint', ['traffic paint', 'pavement marking paint', 'parking lot paint', 'striping paint', 'line paint', 'zone marking paint'], lambda p: 1.0 / p['lf_gal'], 'gal',
         '4" line at {lf_gal} LF per gallon', {'avoid': r'wall|interior|primer|masonry|floor'}),
        ('beads', ['glass beads', 'reflective beads', 'drop-on beads', 'traffic beads'], lambda p: 6.0 / p['lf_gal'], 'lb', '6 lb of beads per gallon'),
        ('tape', ['masking tape', 'layout tape', 'traffic tape'], 0.01, 'ea', 'a roll per 100 LF of layout'),
        ('thinner', ['paint thinner', 'mineral spirits', 'traffic paint thinner'], lambda p: 0.05 / p['lf_gal'], 'gal', 'cleaning and thinning'),
        ('chalk', ['chalk line', 'layout paint', 'marking paint'], 0.001, 'gal', 'layout marking'),
    ], {'lf_gal': P(300, 'Line coverage', 'LF per gallon (4 in line, 15 mil)')}),

    recipe('ra_unit_pavers', 'Unit pavers: {pavers}', 'sitework', 'area', r'paver|brick paver|concrete paver|interlocking|flagstone', [
        ('pavers', ['concrete pavers', 'brick pavers', 'interlocking pavers', 'pavers', 'paving stone', 'flagstone'], 1.07, 'sf', 'area + 7% cuts and breakage',
         {'avoid': r'edge|sand|base|sealer|adhesive|cap|stair'}),
        ('bedding', ['bedding sand', 'concrete sand', 'paver bedding sand', 'screeding sand'], lambda p: 1.0 / 12.0 / 27.0 * 1.4 * 1.10, 'ton',
         '1" screeded bedding, 1.4 ton per CY, +10%', {'avoid': r'play|mason|topsoil'}),
        ('base', ['crushed stone base', 'aggregate base', 'crushed stone', 'dga', 'base course'], lambda p: stone_ton(p['base']), 'ton',
         '{base}" compacted base, +5%', {'avoid': STONE_AVOID}),
        ('fabric', ['geotextile', 'separation fabric', 'non-woven geotextile'], 1.12, 'sf', 'area + 12% laps', {'avoid': r'silt'}),
        ('edge', ['paver edge restraint', 'edge restraint', 'plastic edging', 'aluminum edging', 'concrete edge restraint'], 0.12, 'lf', 'perimeter of a typical patio or walk'),
        ('spike', ['edge restraint spike', 'edging spike', '10 inch spike', 'landscape spike'], 0.12, 'ea', 'spikes at 12"'),
        ('jointsand', ['polymeric sand', 'joint sand', 'paver sand', 'jointing sand'], 0.6, 'lb', '0.6 lb per SF for 1/8" joints'),
        ('seal', ['paver sealer', 'paver sealant', 'masonry sealer'], 0.0033, 'gal', 'one coat at 300 SF per gallon when specified'),
    ], {'base': P(6, 'Base depth', 'in', STONE_READ)}),

    recipe('chain_link', 'Chain link fence: {fabric}', 'sitework', 'linear', r'chain link|chainlink', [
        ('fabric', ['chain link fabric', 'chain link fence fabric', 'chainlink fabric', 'chain link mesh'], 1.03, 'lf', 'run + 3% for laps and gate openings', {'avoid': r'post|rail|tie|gate|slat'}),
        ('post', ['line post', 'chain link line post', 'fence line post'], lambda p: 1.0 / p['post_ft'], 'ea', 'line posts at {post_ft} ft', {'avoid': r'cap|terminal|end|corner'}),
        ('terminal', ['terminal post', 'end post', 'corner post', 'gate post', 'pull post'], lambda p: 1.0 / p['term_ft'], 'ea',
         'one end, corner or pull post per {term_ft} ft of fence'),
        ('rail', ['top rail', 'chain link top rail', 'fence top rail'], 1.05, 'lf', 'per LF of fence + 5% sleeves'),
        ('concrete', ['concrete mix 80 lb', 'concrete mix', 'post mix', 'ready mix concrete'], lambda p: 3.0 / p['post_ft'] + 6.0 / p['term_ft'], 'ea',
         '3 bags per line post, 6 per terminal post'),
        ('tie', ['fabric tie', 'tie wire', 'aluminum tie', 'fence tie'], 1.5, 'ea', 'ties at 24" on posts and 12" on rail'),
        ('cap', ['post cap', 'line post cap', 'fence post cap'], lambda p: 1.0 / p['post_ft'], 'ea', 'one cap per line post', {'avoid': r'terminal|loop'}),
        ('tcap', ['terminal post cap', 'loop cap', 'dome cap', 'end post cap'], lambda p: 1.0 / p['term_ft'], 'ea', 'one cap per terminal post'),
        ('band', ['tension band', 'brace band', 'fence band', 'rail end band'], lambda p: 6.0 / p['term_ft'], 'ea', 'five tension bands and one brace band per terminal'),
        ('bar', ['tension bar', 'fabric tension bar', 'stretcher bar'], lambda p: 1.5 / p['term_ft'], 'ea', 'about 1.5 tension bars per terminal'),
        ('brace', ['brace rail', 'truss rod', 'fence brace'], lambda p: 1.0 / p['term_ft'], 'ea', 'one brace and truss rod set per terminal'),
        ('wire', ['tension wire', 'bottom tension wire', 'coil wire'], 1.05, 'lf', 'bottom tension wire + 5%'),
    ], {'post_ft': P(10, 'Post spacing', 'ft', (r"posts?\s*(?:@|at)\s*(\d{1,2})\s*(?:'|ft)",)), 'term_ft': P(100, 'Terminal post spacing', 'ft')}),

    recipe('ra_fence_gate', 'Gate: {gate}', 'sitework', 'count', r'(?:chain link|fence|swing|walk|drive|cantilever|slide|ornamental) gate|gate frame|gate leaf', [
        ('gate', ['chain link gate', 'swing gate', 'walk gate', 'drive gate', 'fence gate', 'gate frame'], 1, 'ea', 'one gate leaf', {'avoid': r'post|hinge|latch|valve|operator|opener|cap'}),
        ('post', ['gate post', 'terminal post', 'fence gate post'], 2, 'ea', 'two gate posts per leaf'),
        ('hinge', ['gate hinge', 'fence gate hinge', 'bolt-on hinge', 'hinge'], 2, 'ea', 'two hinges per leaf', {'avoid': r'door|butt'}),
        ('latch', ['gate latch', 'fork latch', 'gate lock', 'gate hardware'], 1, 'ea', 'one latch', {'avoid': r'door|panic|mortise'}),
        ('concrete', ['concrete mix 80 lb', 'concrete mix', 'post mix', 'ready mix concrete'], 12, 'ea', '6 bags in each gate post hole'),
        ('cap', ['post cap', 'loop cap', 'dome cap'], 2, 'ea', 'caps on both posts'),
        ('rod', ['drop rod', 'cane bolt', 'drop bolt', 'gate stop'], 0.5, 'ea', 'drop rod and stop on double gates'),
    ]),

    recipe('ra_wood_fence', 'Wood privacy fence {fence_h} ft: {picket}', 'carpentry', 'linear', r'picket|privacy fence|wood fence|fence board|dog ear', [
        ('picket', ['fence picket', 'dog ear picket', 'cedar picket', 'wood fence board', '1x6 picket', 'fence board'], lambda p: 12.0 / 5.5 * 1.05, 'ea',
         '12" / 5.5" board face = 2.2 pickets per LF + 5%', {'avoid': r'post|rail|screw|nail|gate'}),
        ('rail', ['fence rail', '2x4 rail', '2x4x8', '2x4'], lambda p: (3.0 if p['fence_h'] >= 6 else 2.0) * 1.05, 'lf',
         'three rails over 5 ft high, two below, +5%', {'prefer': r'2x4'}),
        ('post', ['fence post', '4x4 post', '4x4x8', '4x4 pt', 'wood post'], lambda p: 1.0 / p['post_ft'], 'ea', 'posts at {post_ft} ft', {'avoid': r'cap|metal|steel|bracket'}),
        ('concrete', ['concrete mix 80 lb', 'concrete mix', 'post mix', 'fast setting concrete'], lambda p: 2.0 / p['post_ft'], 'ea', 'two 80 lb bags per post'),
        ('nail', ['galvanized nail', 'fence nail', 'ring shank nail', '8d nail', 'exterior screw', 'deck screw'], lambda p: 0.06 * (p['fence_h'] / 6.0), 'lb',
         'about 8 fasteners per board face'),
        ('cap', ['fence cap rail', 'top cap', '2x6 cap', 'cap rail'], 1.05, 'lf', 'cap board along the top + 5%', {'avoid': r'post cap'}),
        ('pcap', ['post cap', '4x4 post cap'], lambda p: 1.0 / p['post_ft'], 'ea', 'one cap per post'),
        ('stain', ['fence stain', 'wood stain', 'semi-transparent stain', 'sealer'], lambda p: 2.0 * p['fence_h'] / 250.0, 'gal', 'two sides at 250 SF per gallon'),
    ], {'fence_h': P(6, 'Fence height', 'ft', (r"(\d)\s*(?:'|ft)\s*(?:high|tall|privacy|fence)",)), 'post_ft': P(8, 'Post spacing', 'ft')}),

    recipe('ra_ornamental_fence', 'Ornamental fence: {panel}', 'sitework', 'linear', r'ornamental fence|aluminum fence|steel fence panel|iron fence|fence panel|picket fence panel', [
        ('panel', ['ornamental fence panel', 'aluminum fence panel', 'steel fence panel', 'iron fence panel', 'fence panel'], lambda p: 1.0 / p['panel_ft'], 'ea',
         'one {panel_ft} ft panel per bay', {'avoid': r'post|bracket|cap|gate|wood|vinyl'}),
        ('post', ['ornamental fence post', 'aluminum fence post', 'steel fence post', 'fence post'], lambda p: 1.0 / p['panel_ft'], 'ea', 'one post per panel bay',
         {'avoid': r'cap|wood|bracket'}),
        ('cap', ['post cap', 'ornamental post cap'], lambda p: 1.0 / p['panel_ft'], 'ea', 'cap on each post'),
        ('bracket', ['panel bracket', 'picket bracket', 'fence bracket', 'rail bracket'], lambda p: 4.0 / p['panel_ft'], 'ea', 'four brackets per panel'),
        ('screw', ['self tapping screw', 'fence screw', 'stainless screw'], lambda p: 8.0 / p['panel_ft'], 'ea', 'two screws per bracket'),
        ('concrete', ['concrete mix 80 lb', 'concrete mix', 'post mix'], lambda p: 3.0 / p['panel_ft'], 'ea', '3 bags per post hole'),
        ('paint', ['touch up paint', 'fence touch-up paint', 'enamel'], 0.005, 'gal', 'touch-up'),
    ], {'panel_ft': P(6, 'Panel width', 'ft', (r"(\d{1,2})\s*(?:'|ft)\s*(?:wide|panel|section)",))}),

    recipe('ra_w_beam_guardrail', 'W-beam guardrail: {rail}', 'sitework', 'linear', r'w-?beam|guardrail|guard rail|highway rail', [
        ('rail', ['w-beam guardrail', 'w beam rail', 'guardrail section', 'highway guardrail', 'guardrail'], 1.04, 'lf', 'run + 4% for lap length', {'avoid': r'post|block|terminal|bolt|reflector|cable'}),
        ('post', ['guardrail post', 'w-beam post', 'steel post', 'wood guardrail post', 'line post'], lambda p: 1.0 / p['post_ft'], 'ea', 'posts at {post_ft} ft',
         {'avoid': r'fence|sign|cap'}),
        ('block', ['guardrail block', 'block out', 'offset block', 'blockout'], lambda p: 1.0 / p['post_ft'], 'ea', 'one block-out per post'),
        ('bolt', ['guardrail bolt', 'splice bolt', 'post bolt', 'button head bolt'], lambda p: 8.0 / 12.5 + 1.0 / p['post_ft'], 'ea',
         '8 splice bolts per 12.5 ft section plus one post bolt'),
        ('terminal', ['guardrail end terminal', 'end terminal', 'end treatment', 'crash cushion'], lambda p: 2.0 / p['run_ft'], 'ea', 'two terminals per {run_ft} ft run'),
        ('reflector', ['delineator', 'guardrail reflector', 'reflector'], 1.0 / 25.0, 'ea', 'one at 25 ft'),
        ('washer', ['guardrail washer', 'plate washer', 'hex nut'], lambda p: 9.0 / 12.5 * 2, 'ea', 'nuts and washers with the bolts'),
    ], {'post_ft': P(6.25, 'Post spacing', 'ft'), 'run_ft': P(200, 'Typical run between terminals', 'ft')}),

    recipe('ra_trench_drain', 'Trench drain: {channel}', 'sitework', 'linear', r'trench drain|channel drain|slot drain|area drain channel', [
        ('channel', ['trench drain channel', 'channel drain', 'trench drain', 'trench drain section'], 1.02, 'lf', 'run + 2%', {'avoid': r'grate|cap|outlet|frame'}),
        ('grate', ['trench drain grate', 'channel grate', 'ada grate', 'grate'], 1.0, 'lf', 'grate over the full run', {'avoid': r'inlet|catch'}),
        ('concrete', ['ready mix concrete', 'concrete', 'psi'], lambda p: p['cy_lf'] * 1.05, 'cy', '{cy_lf} CY of encasement per LF + 5%', {'avoid': CONC_AVOID}),
        ('rebar', ['rebar #4', 'rebar #3', 'rebar'], 1.5, 'lb', 'two #4 bars along the encasement', {'avoid': REBAR_AVOID}),
        ('cap', ['end cap', 'trench drain end cap', 'channel end cap'], lambda p: 2.0 / p['run_ft'], 'ea', 'two end caps per {run_ft} ft run'),
        ('outlet', ['trench drain outlet', 'bottom outlet', 'end outlet', 'outlet adapter'], lambda p: 1.0 / p['run_ft'], 'ea', 'one outlet per run'),
        ('sealant', ['polyurethane sealant', 'joint sealant', 'drain sealant'], 0.02, 'ea', 'sealant at the channel joints and slab edge', {'avoid': SEALANT_AVOID}),
    ], {'cy_lf': P(0.03, 'Encasement', 'CY per LF'), 'run_ft': P(20, 'Run length', 'ft')}),

    recipe('sod', 'Lawn: {sod}', 'landscaping', 'area', r'\bsod\b|hydroseed|turf', [
        ('sod', ['sod', 'bermuda sod', 'fescue sod', 'turf sod', 'zoysia sod', 'hydroseed'], 1.05, 'sf', 'lawn area + 5% cuts', {'avoid': r'staple|pin|fertilizer'}),
        ('topsoil', ['topsoil', 'screened topsoil', 'loam'], lambda p: p['topsoil'] / 12.0 / 27.0 * 1.10, 'cy', '{topsoil}" deep + 10% settlement', {'avoid': r'bag'}),
        ('fert', ['starter fertilizer', 'fertilizer', '10-10-10'], 0.0125, 'lb', '12.5 lb per 1,000 SF'),
        ('lime', ['agricultural lime', 'pelletized lime', 'lime'], 0.05, 'lb', '50 lb per 1,000 SF', {'avoid': r'hydrated|quick'}),
        ('staple', ['sod staple', 'sod pin', 'u-pin', 'staple'], 0.02, 'ea', 'staples on slopes, 1 per 50 SF average'),
    ], {'topsoil': P(4, 'Topsoil depth', 'in', (r'(\d)\s*(?:"|in)\s*topsoil',))}),

    recipe('ra_seeded_lawn', 'Seeded lawn: {seed}', 'landscaping', 'area', r'grass seed|lawn seed|turf seed|fescue|bluegrass|rye ?grass|seed mix|bermuda seed', [
        ('seed', ['grass seed', 'lawn seed', 'turf seed', 'fescue seed', 'seed mix', 'bluegrass seed'], lambda p: p['seed_lb'] / 1000.0 * 1.05, 'lb',
         '{seed_lb} lb per 1,000 SF + 5%'),
        ('topsoil', ['topsoil', 'screened topsoil', 'loam'], lambda p: p['topsoil'] / 12.0 / 27.0 * 1.10, 'cy', '{topsoil}" deep + 10% settlement', {'avoid': r'bag'}),
        ('fert', ['starter fertilizer', 'fertilizer', '10-10-10'], 0.0125, 'lb', '12.5 lb per 1,000 SF'),
        ('lime', ['agricultural lime', 'pelletized lime', 'lime'], 0.05, 'lb', '50 lb per 1,000 SF', {'avoid': r'hydrated|quick'}),
        ('straw', ['straw mulch', 'straw bale', 'mulch hay', 'wheat straw'], 0.002, 'ea', 'one bale per 500 SF'),
        ('tack', ['mulch tackifier', 'tackifier', 'hydromulch'], 0.0003, 'gal', 'tackifier on slopes'),
    ], {'seed_lb': P(8, 'Seed rate', 'lb per 1,000 SF'), 'topsoil': P(4, 'Topsoil depth', 'in', (r'(\d)\s*(?:"|in)\s*topsoil',))}),

    recipe('ra_shrub_bed', 'Planting bed: {plant} @ {spacing} ft', 'landscaping', 'area', r'shrub|boxwood|juniper|hosta|perennial|groundcover|ground cover|ornamental grass|azalea|hydrangea|holly', [
        ('plant', ['shrub', 'boxwood', 'juniper', 'perennial', 'groundcover', 'ornamental grass', 'azalea', 'hydrangea', 'holly'], lambda p: 1.0 / (p['spacing'] ** 2), 'ea',
         'one plant per {spacing} ft x {spacing} ft', {'avoid': r'tree|mulch|soil|edging|fabric|fertilizer'}),
        ('mulch', ['shredded hardwood mulch', 'hardwood mulch', 'bark mulch', 'mulch', 'pine bark'], lambda p: p['mulch_in'] / 12.0 / 27.0 * 1.10, 'cy', '{mulch_in}" mulch + 10%',
         {'avoid': r'straw|erosion|hydro'}),
        ('soil', ['planting soil', 'bed mix', 'topsoil', 'amended soil'], lambda p: p['amend'] / 12.0 / 27.0 * 1.10, 'cy', '{amend}" of amended soil over the bed + 10%', {'avoid': r'bag'}),
        ('fabric', ['weed barrier', 'landscape fabric', 'weed control fabric'], 1.05, 'sf', 'bed area + 5%', {'avoid': r'silt|geotextile'}),
        ('edge', ['landscape edging', 'steel edging', 'plastic edging', 'edging'], 0.12, 'lf', 'perimeter of a typical bed'),
        ('fert', ['slow release fertilizer', 'plant fertilizer', 'fertilizer'], 0.004, 'lb', 'at planting, 4 lb per 1,000 SF'),
    ], {'spacing': P(3, 'Plant spacing', 'ft', (r"(\d(?:\.\d)?)\s*(?:'|ft)\s*o\.?c",)), 'mulch_in': P(3, 'Mulch depth', 'in'), 'amend': P(4, 'Soil amendment depth', 'in')}),

    recipe('ra_tree_planting', 'Tree planting: {tree}', 'landscaping', 'count', r'\btree\b|\boak\b|\bmaple\b|caliper|\bb&b\b|redbud|crape|dogwood', [
        ('tree', ['tree', 'shade tree', 'ornamental tree', 'oak', 'maple', 'caliper tree', 'b&b tree'], 1, 'ea', 'one tree', {'avoid': r'stake|mulch|soil|guard|wrap|bag|grate|fertilizer|tie|door|frame|veneer|plywood|flooring|trim|casing|stair|panel|cabinet|\d{4}\b'}),
        ('stake', ['tree stake', 'wood stake', 'tree staking kit'], 3, 'ea', 'three stakes per tree'),
        ('tie', ['tree tie', 'tree strap', 'rubber tree tie', 'tree guy wire'], 3, 'ea', 'one strap per stake'),
        ('mulch', ['shredded hardwood mulch', 'hardwood mulch', 'bark mulch', 'mulch'], lambda p: 3.1416 * (p['ring_ft'] / 2.0) ** 2 * 0.25 / 27.0 * 1.10, 'cy',
         '{ring_ft} ft ring, 3" deep + 10%', {'avoid': r'straw|erosion|hydro'}),
        ('soil', ['planting soil', 'topsoil', 'tree planting mix', 'amended soil'], lambda p: p['pit_cy'] * 1.10, 'cy', '{pit_cy} CY of backfill mix per pit + 10%', {'avoid': r'bag'}),
        ('fert', ['tree fertilizer tablet', 'fertilizer tablet', 'slow release fertilizer'], 3, 'ea', 'three tablets at planting'),
        ('bag', ['tree watering bag', 'watering bag', 'gator bag'], 1, 'ea', 'one watering bag per tree'),
        ('wrap', ['tree wrap', 'trunk wrap', 'crepe paper wrap'], 6, 'sf', 'wrap the trunk for the first winter'),
        ('guard', ['tree guard', 'trunk protector', 'tree trunk guard'], 1, 'ea', 'one guard when specified'),
    ], {'ring_ft': P(5, 'Mulch ring diameter', 'ft'), 'pit_cy': P(0.35, 'Backfill per pit', 'CY')}),

    recipe('ra_irrigation', 'Lawn irrigation: {head}', 'landscaping', 'area', r'spray head|rotor|irrigation head|pop-?up|sprinkler head|rotary nozzle', [
        ('head', ['spray head', 'pop-up spray head', 'rotor head', 'irrigation head', 'sprinkler head', 'rotary nozzle'], lambda p: 1.0 / p['head_sf'], 'ea',
         'one head per {head_sf} SF of lawn', {'avoid': r'fire|sprinkler pipe|ceiling|pendent|upright'}),
        ('pipe', ['irrigation pipe', 'pvc pipe', 'poly pipe', 'lateral pipe', 'pe pipe', 'pvc 1'], lambda p: 20.0 / p['head_sf'] * 1.05, 'lf', '20 ft of lateral per head + 5%',
         {'avoid': r'dwv|sewer|drain'}),
        ('riser', ['swing joint', 'flex riser', 'funny pipe', 'swing pipe'], lambda p: 1.0 / p['head_sf'], 'ea', 'one swing joint per head'),
        ('fitting', ['pvc tee', 'pvc elbow', 'poly insert tee', 'irrigation fitting', 'slip tee', 'compression tee'], lambda p: 3.0 / p['head_sf'], 'ea', 'tees and elbows, 3 per head'),
        ('valve', ['irrigation valve', 'zone valve', 'solenoid valve', 'rain bird valve'], lambda p: 1.0 / p['zone_sf'], 'ea', 'one valve per {zone_sf} SF zone', {'avoid': r'gate|ball|check'}),
        ('box', ['valve box', 'irrigation valve box', 'vb'], lambda p: 1.0 / p['zone_sf'], 'ea', 'one box per valve'),
        ('wire', ['irrigation wire', 'valve wire', 'low voltage wire', 'direct burial wire'], 0.04, 'lf', 'control wire, 1 LF per 25 SF'),
        ('cement', ['pvc cement', 'pvc primer', 'solvent cement'], 0.0005, 'gal', 'cement and primer for the joints'),
        ('controller', ['irrigation controller', 'sprinkler timer'], lambda p: 1.0 / 20000.0, 'ea', 'one controller per site of about 20,000 SF'),
    ], {'head_sf': P(600, 'Lawn per head', 'SF'), 'zone_sf': P(5000, 'Lawn per zone valve', 'SF')}),

    # ── 33 utilities ─────────────────────────────────────────────────────────────────────────────────────────────
    recipe('water_main', 'Water main: {pipe}', 'sitework', 'linear', r'c900|c-900|dr ?18|dr ?14|water main|ductile iron pipe|\bdip\b', [
        ('pipe', ['pvc c900', 'c900', 'ductile iron pipe', 'water main pipe', 'dr18 pvc'], 1.02, 'lf', 'run length + 2% for cuts', {'avoid': r'bend|tee|valve|hydrant|fitting|coupling|adapter|sleeve|repair|gasket'}),
        ('sand', ['sand bedding', 'bedding sand', 'bedding', 'pipe bedding'], lambda p: p['bed_ton'], 'ton', '6" below and 12" above the pipe in a 3 ft trench', {'avoid': r'topsoil|mason'}),
        ('tracer', ['tracer wire', 'locating wire', 'tracer'], 1.05, 'lf', 'one wire along the main + 5%'),
        ('tape', ['warning tape', 'utility warning tape', 'detectable tape', 'blue warning tape'], 1.05, 'lf', 'one line above the pipe'),
        ('restraint', ['joint restraint', 'mj retainer gland', 'restrained joint', 'pipe restraint', 'retainer gland'], lambda p: 1.0 / p['pipe_ft'], 'ea',
         'restraints at fittings and thrust points, about 1 per {pipe_ft} ft'),
        ('poly', ['polyethylene encasement', 'poly wrap', 'ductile iron encasement', 'v-bio'], lambda p: 3.1416 * (p['dia'] + 6.0) / 12.0 * 1.10, 'sf',
         'ductile iron only: pipe circumference + 6" overlap + 10%'),
        ('gasket', ['pipe gasket', 'rubber gasket', 'joint gasket', 'push-on gasket'], lambda p: 1.0 / p['pipe_ft'], 'ea', 'one per joint'),
        ('lube', ['pipe lubricant', 'gasket lubricant', 'joint lubricant'], 0.0005, 'gal', 'lubricant at each push-on joint'),
    ], {'bed_ton': P(0.28, 'Bedding', 'tons per LF'), 'pipe_ft': P(20, 'Pipe length', 'ft'), 'dia': P(8, 'Pipe diameter', 'in', (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:c900|dip|ductile|pvc|water)',))}),

    recipe('ra_water_service', 'Water service {len} ft: {tube}', 'plumbing', 'count', r'water service|service tubing|polyethylene service|pe service|\bcts\b|type k copper|corporation stop|curb stop', [
        ('tube', ['water service tubing', 'copper service tube', 'polyethylene service tube', 'type k copper', 'pe service line', 'cts tubing'], lambda p: p['len'] * 1.05, 'lf', '{len} ft of service + 5%',
         {'avoid': r'stop|valve|box|saddle|fitting|coupling'}),
        ('corp', ['corporation stop', 'corp stop', 'service corp'], 1, 'ea', 'one tap at the main'),
        ('saddle', ['service saddle', 'tapping saddle', 'tap saddle'], 1, 'ea', 'one saddle on PVC or ductile mains'),
        ('curb', ['curb stop', 'curb valve', 'service stop'], 1, 'ea', 'one curb stop at the property line', {'avoid': r'box|sleeve'}),
        ('box', ['curb box', 'meter box', 'meter pit', 'valve box'], 1, 'ea', 'one box at the stop or meter'),
        ('coupling', ['compression coupling', 'service coupling', 'brass coupling'], 2, 'ea', 'two couplings at the stops'),
        ('meter', ['water meter', 'domestic water meter', 'meter'], 1, 'ea', 'one meter when the utility sells it'),
        ('tracer', ['tracer wire', 'locating wire'], lambda p: p['len'], 'lf', 'one wire along the service'),
        ('sand', ['sand bedding', 'bedding sand', 'bedding'], lambda p: p['len'] * 0.06, 'ton', '0.06 ton of sand per LF of narrow trench', {'avoid': r'topsoil|mason'}),
        ('tape', ['warning tape', 'utility warning tape'], lambda p: p['len'], 'lf', 'tape above the service'),
    ], {'len': P(40, 'Service length', 'ft', (r"(\d{2,3})\s*(?:'|ft)\s*(?:service|tap|water)",))}),

    recipe('hydrant', 'Fire hydrant assembly: {hydrant}', 'sitework', 'count', r'fire hydrant|hydrant', [
        ('hydrant', ['fire hydrant', 'hydrant'], 1, 'ea', 'one hydrant', {'avoid': r'tee|valve|marker|wrench|meter|extension|restraint'}),
        ('tee', ['hydrant tee', 'mj tee', 'tapping tee', 'tee'], 1, 'ea', 'one tee', {'avoid': r'pvc dwv|drain'}),
        ('valve', ['gate valve 6', 'gate valve', 'resilient wedge gate valve'], 1, 'ea', 'one isolation valve', {'prefer': r'\b6'}),
        ('lead', ['pvc c900 6', 'c900 6', 'ductile iron pipe 6', 'hydrant lead pipe'], lambda p: p['lead'], 'lf', '{lead} ft lead', {'prefer': r'\b6'}),
        ('box', ['valve box', 'gate valve box'], 1, 'ea', 'one valve box'),
        ('gland', ['mj retainer gland', 'retainer gland', 'joint restraint', 'restraint kit', 'mj accessory kit'], 4, 'ea', 'restrained joints at the tee, valve and hydrant shoe'),
        ('stone', ['drainage stone', 'crushed stone', '#57 stone', 'pea gravel'], 1.5, 'ton', '1 CY of stone around the drain port and weep holes, 1.4 ton per CY', {'avoid': STONE_AVOID}),
        ('block', ['ready mix concrete', 'concrete'], 0.4, 'cy', 'thrust block behind the shoe', {'avoid': CONC_AVOID}),
        ('poly', ['polyethylene sheeting', 'poly sheeting'], 20, 'sf', 'wrap the shoe and drain stone'),
        ('marker', ['hydrant marker', 'blue reflector', 'hydrant flag'], 1, 'ea', 'one marker'),
    ], {'lead': P(10, 'Hydrant lead', 'ft')}),

    recipe('ra_sewer_main', 'Sewer main: {pipe}', 'sitework', 'linear', r'sdr ?35|sdr ?26|sanitary sewer|sewer pipe|pvc sewer|gravity sewer|c900 sewer|ductile iron sewer', [
        ('pipe', ['sdr 35 pvc', 'sdr 26 pvc', 'sewer pipe', 'pvc sewer pipe', 'sanitary sewer pipe', 'gravity sewer pipe'], 1.02, 'lf', 'run + 2% for cuts',
         {'avoid': r'wye|tee|bend|cleanout|coupling|adapter|riser|fitting|gasket|manhole'}),
        ('bed', ['crushed stone', '#57 stone', 'bedding stone', 'pipe bedding', 'bedding'], lambda p: p['bed_ton'], 'ton', '6" below and 12" over the pipe in a 3 ft trench, 1.4 ton per CY',
         {'avoid': r'topsoil|sand\b|riprap'}),
        ('fabric', ['geotextile', 'filter fabric', 'trench fabric'], lambda p: p['fabric_sy'], 'sy', 'wrap the stone in poor soils'),
        ('tape', ['warning tape', 'utility warning tape', 'green warning tape', 'buried tape'], 1.05, 'lf', 'one line above the pipe'),
        ('tracer', ['tracer wire', 'locating wire'], 1.05, 'lf', 'one wire along the pipe'),
        ('gasket', ['pipe gasket', 'rubber gasket', 'joint gasket'], lambda p: 1.0 / p['pipe_ft'], 'ea', 'one per joint'),
        ('lube', ['pipe lubricant', 'gasket lubricant', 'joint lubricant'], 0.0005, 'gal', 'lubricant at each joint'),
        ('coupling', ['repair coupling', 'fernco coupling', 'flexible coupling'], 0.005, 'ea', 'one coupling per 200 ft for repairs and tie-ins'),
    ], {'bed_ton': P(0.4, 'Bedding stone', 'tons per LF'), 'fabric_sy': P(0.4, 'Fabric', 'SY per LF'), 'pipe_ft': P(14, 'Pipe length', 'ft')}),

    recipe('ra_manhole', 'Manhole {depth} ft: {base}', 'sitework', 'count', r'manhole|\bmh\b|manhole base|manhole section', [
        ('base', ['precast manhole base', 'manhole base', 'mh base', 'base section', 'manhole bottom'], 1, 'ea', 'one base section',
         {'avoid': r'frame|cover|ring|cone|boot|step|riser|section.*riser'}),
        ('riser', ['manhole riser', 'manhole section', 'precast riser', 'riser section', 'barrel section'], lambda p: max(p['depth'] - 4.0, 0.0), 'lf',
         'rim minus 4 ft of base and cone height, rounded up to the section lengths available', {'avoid': r'base|cone|frame|ring'}),
        ('cone', ['manhole cone', 'eccentric cone', 'cone section', 'flat top'], 1, 'ea', 'one eccentric cone or flat top'),
        ('frame', ['manhole frame and cover', 'manhole frame', 'frame and cover', 'manhole cover', 'casting'], 1, 'ea', 'one frame and cover', {'avoid': r'inlet|catch|grate'}),
        ('ring', ['adjusting ring', 'grade ring', 'riser ring', 'concrete adjusting ring'], 2, 'ea', 'two rings to bring the frame to grade'),
        ('boot', ['manhole boot', 'pipe boot', 'flexible manhole connector', 'pipe to manhole connector', 'kor-n-seal'], 2, 'ea', 'two pipe connections'),
        ('seal', ['butyl rope sealant', 'butyl sealant', 'manhole joint sealant', 'mastic rope', 'o-ring gasket'], lambda p: 14.0 * (max(p['depth'] - 4.0, 0.0) / 4.0 + 2.0), 'lf',
         'one ring of 14 LF per joint'),
        ('step', ['manhole step', 'manhole rung', 'step'], lambda p: max(p['depth'] - 3.0, 0.0) / 1.33, 'ea', 'steps at 16" below the cone', {'avoid': r'stair|tread'}),
        ('stone', ['crushed stone', '#57 stone', 'base stone'], 0.7, 'ton', '8" stone under a 6 ft square pad', {'avoid': STONE_AVOID}),
        ('grout', ['non-shrink grout', 'nonshrink grout', 'manhole grout', 'hydraulic cement'], 1, 'ea', 'grout the pipe connections and invert'),
        ('mortar', ['manhole mortar', 'masonry mortar', 'mortar'], 0.5, 'ea', 'bed the rings and the invert channel', {'avoid': r'net|thinset|tile'}),
    ], {'depth': P(8, 'Manhole depth (rim to invert)', 'ft', DEPTH_READ)}),

    recipe('ra_catch_basin', 'Catch basin {depth} ft: {inlet}', 'sitework', 'count', r'catch basin|storm inlet|drop inlet|curb inlet|area drain|yard inlet|field inlet', [
        ('inlet', ['precast catch basin', 'catch basin', 'storm inlet', 'drop inlet', 'curb inlet', 'yard inlet', 'area drain', 'inlet structure'], 1, 'ea', 'one structure',
         {'avoid': r'frame|grate|ring|boot|protection|filter|sack'}),
        ('riser', ['catch basin riser', 'inlet riser', 'precast riser', 'riser section'], lambda p: max(p['depth'] - 4.0, 0.0), 'lf', 'depth beyond the 4 ft box', {'avoid': r'base|frame|ring'}),
        ('frame', ['inlet frame and grate', 'frame and grate', 'catch basin grate', 'inlet grate', 'storm grate', 'casting'], 1, 'ea', 'one frame and grate', {'avoid': r'manhole|trench'}),
        ('ring', ['adjusting ring', 'grade ring', 'brick adjusting', 'riser ring'], 1, 'ea', 'one ring to set the frame at grade'),
        ('boot', ['pipe boot', 'flexible connector', 'pipe to manhole connector'], 2, 'ea', 'two pipe connections'),
        ('stone', ['crushed stone', '#57 stone', 'base stone'], 0.45, 'ton', '6" stone under a 5 ft square pad', {'avoid': STONE_AVOID}),
        ('grout', ['non-shrink grout', 'nonshrink grout', 'hydraulic cement', 'grout'], 1, 'ea', 'grout the pipe connections', {'avoid': r'tile|masonry|cmu'}),
        ('seal', ['butyl rope sealant', 'butyl sealant', 'mastic rope'], 8, 'lf', 'seal at the box and the ring'),
    ], {'depth': P(6, 'Structure depth', 'ft', DEPTH_READ)}),

    recipe('storm_trench', 'Pipe in trench: {pipe}', 'sitework', 'linear', r'hdpe|rcp|storm pipe|sewer pipe|sdr|c900|ductile|culvert pipe|corrugated', [
        ('pipe', ['storm pipe', 'hdpe', 'rcp', 'reinforced concrete pipe', 'corrugated pipe', 'culvert pipe', 'pipe'], 1.02, 'lf', 'trench length + 2% for cuts',
         {'avoid': r'bend|tee|coupling|band|gasket|end section|inlet|manhole|cleanout|fitting|adapter'}),
        ('stone', ['crushed stone', '#57 stone', 'bedding stone', 'pipe bedding', 'bedding'], lambda p: p['stone_ton'] * 1.05, 'ton', '{stone_ton} tons per LF + 5%', {'avoid': r'topsoil|riprap'}),
        ('fabric', ['geotextile', 'filter fabric', 'fabric', 'trench fabric'], lambda p: p['fabric_sy'], 'sy', '{fabric_sy} SY per LF', {'avoid': r'silt'}),
        ('coupler', ['pipe coupler', 'hdpe coupler', 'coupling band', 'pipe band', 'split coupler', 'rcp joint wrap'], lambda p: 1.0 / p['pipe_ft'], 'ea', 'a coupler at each {pipe_ft} ft joint',
         {'avoid': r'repair'}),
        ('gasket', ['rubber gasket', 'o-ring gasket', 'pipe gasket', 'joint gasket'], lambda p: 1.0 / p['pipe_ft'], 'ea', 'one gasket per joint'),
        ('wrap', ['joint wrap', 'external joint wrap', 'mastic wrap', 'joint fabric'], lambda p: 1.0 / p['pipe_ft'], 'ea', 'a wrap at each joint for soil tightness'),
        ('tape', ['warning tape', 'utility warning tape'], 1.05, 'lf', 'tape over the pipe where specified'),
        ('grout', ['non-shrink grout', 'hydraulic cement', 'grout'], 0.005, 'ea', 'pointing at the structures', {'avoid': r'tile|masonry|cmu'}),
    ], {'stone_ton': P(0.35, 'Bedding stone', 'tons per LF'), 'fabric_sy': P(0.4, 'Fabric', 'SY per LF'), 'pipe_ft': P(20, 'Pipe length', 'ft')}),

    recipe('ra_culvert_end', 'Culvert end treatment: {end}', 'sitework', 'count', r'flared end|end section|headwall|\bfes\b|wingwall|culvert end', [
        ('end', ['flared end section', 'end section', 'precast headwall', 'headwall', 'culvert end section', 'fes'], 1, 'ea', 'one end section', {'avoid': r'band|riprap|fabric'}),
        ('band', ['coupling band', 'pipe band', 'end section band', 'connecting band'], 1, 'ea', 'one band to the pipe'),
        ('riprap', ['riprap', 'rip rap', 'erosion control stone', 'class 1 riprap'], lambda p: p['rip_ton'], 'ton', '{rip_ton} tons of apron stone', {'avoid': r'geotextile|fabric'}),
        ('fabric', ['geotextile', 'riprap fabric', 'filter fabric'], lambda p: p['rip_ton'] * 12.0, 'sf', 'under the apron, about 12 SF per ton of stone', {'avoid': r'silt'}),
        ('concrete', ['ready mix concrete', 'concrete', 'psi'], lambda p: p['head_cy'], 'cy', '{head_cy} CY for a cast-in-place headwall or collar', {'avoid': CONC_AVOID}),
        ('rebar', ['rebar #4', 'rebar #5', 'rebar'], lambda p: p['head_cy'] * 100.0, 'lb', 'reinforcing at 100 lb per CY', {'avoid': REBAR_AVOID}),
        ('pin', ['anchor pin', 'rebar pin', 'toe anchor'], 2, 'ea', 'two toe anchors for the flared end'),
        ('seal', ['butyl sealant', 'joint sealant'], 0.5, 'ea', 'seal the band joint', {'avoid': r'firestop|roof'}),
    ], {'rip_ton': P(2.5, 'Riprap apron', 'tons'), 'head_cy': P(0.5, 'Cast-in-place headwall or collar concrete', 'CY')}),

    recipe('ra_sewer_lateral', 'Sewer lateral {len} ft: {pipe}', 'plumbing', 'count', r'sewer lateral|sewer service|sdr ?35 4|4"? ?pvc sewer|service wye|building sewer', [
        ('pipe', ['sewer lateral pipe', 'sdr 35 pvc', 'pvc sewer pipe', 'sewer service pipe', '4 pvc sewer'], lambda p: p['len'] * 1.05, 'lf', '{len} ft of lateral + 5%',
         {'avoid': r'wye|tee|bend|cleanout|coupling|adapter|riser|fitting|cap|plug'}),
        ('wye', ['sewer wye', 'wye', 'sewer tap', 'tap saddle', 'sewer saddle'], 1, 'ea', 'one wye or tap at the main', {'avoid': r'dwv|vent'}),
        ('bend', ['1/8 bend', '45 bend', 'sewer bend', 'sewer elbow', 'pvc elbow'], 2, 'ea', 'two bends in the lateral', {'avoid': r'wye|dwv'}),
        ('cleanout', ['sewer cleanout', 'cleanout', 'clean out', 'cleanout riser'], 1, 'ea', 'one cleanout at the property line', {'avoid': r'plug only'}),
        ('box', ['cleanout box', 'cleanout cover', 'valve box', 'traffic box'], 1, 'ea', 'one box over the cleanout'),
        ('coupling', ['repair coupling', 'fernco coupling', 'flexible coupling', 'sewer coupling'], 2, 'ea', 'couplings at the main tap and building connection'),
        ('stone', ['crushed stone', 'bedding stone', 'pipe bedding', 'pea gravel'], lambda p: p['len'] * 0.15, 'ton', '0.15 ton per LF in a narrow trench', {'avoid': r'topsoil|riprap'}),
        ('tape', ['warning tape', 'utility warning tape'], lambda p: p['len'], 'lf', 'tape above the lateral'),
        ('tracer', ['tracer wire', 'locating wire'], lambda p: p['len'], 'lf', 'one wire along the lateral'),
        ('cement', ['pvc cement', 'pvc primer', 'solvent cement'], 0.02, 'gal', 'primer and cement for the joints'),
    ], {'len': P(30, 'Lateral length', 'ft', (r"(\d{2,3})\s*(?:'|ft)\s*(?:lateral|service|sewer)",))}),
]
