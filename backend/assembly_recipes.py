"""How a unit of work is built, for every trade: the recipes library_assemblies binds to a company's own prices.

A recipe is quantities only, never prices. Each component says which of the company's items it wants (search phrases),
what it is measured from (the condition's area, run length, wall area, count or volume), and how much of the item one
unit of that measure takes, as a rule written with stated parameters (stud spacing, sides, slab depth, coats). Every
parameter is shown to the estimator, marked "read from your file" when an item or bid name stated it (16" o.c., both
sides, 4" slab) and "assumed" otherwise, and can be changed before the assembly is saved. Nothing here is a production
rate or a price; labor comes from the company's own labor items (the labor twin of a material, or a labor item the
recipe names).

coverage(p, unit, name) -> basis units one item unit covers, or None when the item's unit cannot be used (then the
component waits for the person to choose an item). Example: studs at 16" o.c. on a wall run: one stud (EA) covers
16/12 = 1.333 LF of wall.
"""
from __future__ import annotations

import re

from library_units import read_unit, sheet_sf


def _u(unit):
    return read_unit(unit or '', supplier=False)[0]


def _needed(amount, kind, unit, name):
    import assembly_recipes_divs
    return assembly_recipes_divs.units_needed(amount, kind, unit, name)


def per_each(value):
    """A component counted per unit of measure: `value` measure units per item."""
    return lambda p, unit, name: value(p) if _u(unit) in ('ea', 'set', 'pair', '') else None


def area_item(per_sf=lambda p: 1.0, *, sheet=True, packs=()):
    """An area product bought per SF / SY / SQ / MSF / sheet: how much measured area one item unit covers.
    `per_sf(p)` is how many SF of product one SF of the measure takes (2 for two sides of a wall)."""
    def cover(p, unit, name):
        u = _u(unit)
        need = per_sf(p)
        if not need:
            return None
        base = {'sf': 1.0, 'sy': 9.0, 'sq': 100.0, 'msf': 1000.0, 'm2': 10.7639}.get(u)
        if base is None and u == 'sheet' and sheet:
            base = sheet_sf(name)
        if base is None and u in packs:
            m = re.search(r'(\d+(?:\.\d+)?)\s*(?:sf|sq\.? ?ft)', str(name or ''), re.I)
            base = float(m.group(1)) if m else None
        if base is None:
            got = _needed(need, 'sf', unit, name)        # a 10'x100' roll, a 33 SF bundle, a 2 SQ roll
            return 1.0 / got if got else None
        return base / need if base else None
    return cover


def linear_item(per_lf=lambda p: 1.0, piece_ft=None):
    """A linear product bought per LF, CLF/MLF (already per LF after import), or per piece of a length in its name
    ("10'" / "12 ft"): how much measured length one item unit covers."""
    def cover(p, unit, name):
        u = _u(unit)
        need = per_lf(p)
        if not need:
            return None
        if u in ('lf', 'ft'):
            return 1.0 / need
        if u in ('ea', 'stick', 'length', 'piece'):
            m = re.search(r"(\d{1,2})\s*(?:'|ft\b|foot|feet)", str(name or ''), re.I)
            length = float(m.group(1)) if m else piece_ft
            return length / need if length else None
        if u == 'roll':
            m = re.search(r"(\d{2,3})\s*(?:'|ft\b|lf)", str(name or ''), re.I)
            return float(m.group(1)) / need if m else None
        got = _needed(need, 'lf', unit, name)
        return 1.0 / got if got else None
    return cover


def volume_item(cf_per_sf):
    """Concrete, fill or grout by the CY (or CF) from an area: one CY covers 27 / (CF per SF of measure) SF."""
    def cover(p, unit, name):
        cf = cf_per_sf(p)
        if not cf:
            return None
        u = _u(unit)
        got = {'cy': 27.0 / cf, 'cf': 1.0 / cf}.get(u)
        if got is None:
            n = _needed(cf / 27.0, 'cy', unit, name)
            return 1.0 / n if n else None
        return got
    return cover


def weight_item(lb_per_sf):
    def cover(p, unit, name):
        lb = lb_per_sf(p)
        if not lb:
            return None
        u = _u(unit)
        got = {'ton': 2000.0 / lb, 'lb': 1.0 / lb}.get(u)
        if got is None:
            n = _needed(lb, 'lb', unit, name)        # rebar sold by the 20 ft stick
            return 1.0 / n if n else None
        return got
    return cover


def container(per_measure_key, unit_ok=('gal', 'pail', 'bag', 'box', 'carton', 'tube', 'roll', 'ea')):
    """A product bought by the container whose coverage is a stated parameter ("350 SF per gallon"): never assumed
    silently, it is a parameter the estimator sees."""
    def cover(p, unit, name):
        return p.get(per_measure_key) if _u(unit) in unit_ok else None
    return cover


def P(default, label, unit='', read=()):
    """A parameter: default value, label, unit word, and regexes that read it from an item or bid name."""
    return {'default': default, 'label': label, 'unit': unit, 'read': read}


SPACING = P(16, 'Stud spacing', 'in o.c.', (r'@\s*(\d{1,2})\s*(?:"|in)?\s*o\.?c', r'(\d{1,2})\s*(?:"|in)\s*o\.?c\.?', r'@\s*(\d{1,2})\b'))
SIDES = P(2, 'Board sides', 'sides', ((r'\bboth sides|\be\.?s\.?\b|x\s*2\b|2\s*sides|each side', 2), (r'\bone side|1\s*side|single side|x\s*1\b', 1)))
LAYERS = P(1, 'Board layers', 'layers', ((r'\b2\s*layers?|double layer|two layers', 2), (r'\b3\s*layers?', 3)))
HEIGHT = P(10, 'Wall height', 'ft', (r"(\d{1,2})\s*(?:'|ft)\s*(?:high|tall|walls?|ht)", r"to\s*(\d{1,2})\s*(?:'|ft)"))

RECIPES = [
    # ── 09 drywall and framing ────────────────────────────────────────────────────────────────────────────────────
    {'id': 'partition', 'name': 'Partition: {stud} @ {spacing}" o.c., {board} {sides_word}', 'trade': 'drywall',
     'measure': 'linear', 'primary': 'stud', 'detect': r'partition|wall type|stud|framing',
     'params': {'spacing': SPACING, 'sides': SIDES, 'layers': LAYERS, 'height': HEIGHT,
                'mud_sf': P(650, 'Joint compound', 'SF of board per pail')},
     'components': [
         {'key': 'stud', 'role': 'framing', 'find': ['metal stud', 'steel stud', 'stud'], 'avoid': r'track|runner', 'basis': 'perimeter_lf',
          'cover': lambda p, u, n: (p['spacing'] / 12.0) if _u(u) == 'ea' else ((p['spacing'] / 12.0) / p['height'] if _u(u) == 'lf' else None),
          'rule': 'one stud per {spacing}" of wall'},
         {'key': 'track', 'role': 'framing', 'find': ['steel track', 'metal track', 'track', 'runner'], 'basis': 'perimeter_lf', 'match_size': 'stud',
          'cover': linear_item(lambda p: 2.0, piece_ft=10), 'rule': 'top and bottom track: 2 LF per LF of wall'},
         {'key': 'board', 'role': 'finish', 'find': ['gypsum board', 'type x', 'drywall'], 'basis': 'wall_sf', 'waste': 0.10,
          'prefer': r'5/8.*type\s*x|type\s*x.*5/8|type\s*x',
          'cover': area_item(lambda p: p['sides'] * p['layers']), 'rule': 'wall area x {sides} sides x {layers} layer'},
         {'key': 'finish', 'role': 'finish', 'find': ['tape and finish', 'level 4', 'level 5', 'finish'], 'basis': 'wall_sf',
          'cover': area_item(lambda p: p['sides']), 'optional': True, 'rule': 'wall area x {sides} sides'},
         {'key': 'mud', 'role': 'finish', 'find': ['joint compound', 'all purpose compound', 'mud'], 'basis': 'wall_sf', 'optional': True,
          'cover': lambda p, u, n: p['mud_sf'] / p['sides'] if _u(u) in ('pail', 'box', 'ea', 'bag', 'carton') else None,
          'rule': 'one pail per {mud_sf} SF of board'},
         {'key': 'tape', 'role': 'finish', 'find': ['paper tape', 'joint tape', 'mesh tape'], 'basis': 'wall_sf', 'optional': True,
          'cover': lambda p, u, n: (_piece_ft(n) or 500) / (0.37 * p['sides']) if _u(u) in ('roll', 'ea') else None,
          'rule': 'about 0.37 LF of tape per SF of board'},
         {'key': 'insul', 'role': 'insulation', 'find': ['sound attenuation', 'batt', 'insulation'], 'basis': 'wall_sf',
          'cover': area_item(), 'optional': True, 'rule': 'wall area, once'},
     ]},
    {'id': 'act', 'name': 'Acoustical ceiling: {tile}', 'trade': 'acoustical ceiling', 'measure': 'area', 'primary': 'tile',
     'detect': r'acoustical|ceiling tile|\bact\b|lay[- ]in', 'params': {},
     'components': [
         {'key': 'tile', 'role': 'finish', 'find': ['acoustical ceiling tile', 'ceiling tile', 'act'], 'basis': 'area_sf', 'waste': 0.05,
          'cover': lambda p, u, n: (1.0 if _u(u) == 'sf' else (8.0 if re.search(r'2\s*x\s*4', str(n)) else 4.0) if _u(u) == 'ea' else
                                    area_item(packs=('carton', 'box'))(p, u, n)), 'rule': 'ceiling area'},
         {'key': 'main', 'role': 'grid', 'find': ['main tee', 'main runner'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: 4.0 if _u(u) == 'lf' else (48.0 if _u(u) == 'ea' else None), 'rule': 'mains 4 ft apart: 1 LF per 4 SF'},
         {'key': 'cross', 'role': 'grid', 'find': ['cross tee'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: 2.0 if _u(u) == 'lf' else (8.0 if _u(u) == 'ea' else None), 'rule': '2x4 grid: 1 LF per 2 SF'},
         {'key': 'angle', 'role': 'grid', 'find': ['wall angle', 'wall molding'], 'basis': 'perimeter_lf', 'optional': True,
          'cover': linear_item(piece_ft=12), 'rule': 'room perimeter'},
     ]},
    # ── 09 flooring, base, tile, paint, wallcovering ─────────────────────────────────────────────────────────────
    {'id': 'floor', 'name': 'Floor: {floor}', 'trade': 'flooring', 'measure': 'area', 'primary': 'floor',
     'detect': r'lvt|lvp|vct|carpet|sheet vinyl|rubber tile|luxury vinyl|vinyl composition|resilient', 'params': {
         'adhesive_sf': P(400, 'Adhesive coverage', 'SF per container (check the product data)'),
         'prep_sf': P(50, 'Underlayment coverage', 'SF per bag at 1/8 in')},
     'components': [
         {'key': 'floor', 'role': 'finish', 'find': ['luxury vinyl tile', 'vinyl composition tile', 'carpet tile', 'carpet', 'sheet vinyl'],
          'basis': 'area_sf', 'waste': 0.07, 'cover': area_item(packs=('carton', 'box', 'roll')), 'rule': 'floor area'},
         {'key': 'adhesive', 'role': 'adhesive', 'find': ['flooring adhesive', 'adhesive'], 'basis': 'area_sf', 'optional': True,
          'cover': container('adhesive_sf'), 'rule': 'floor area / {adhesive_sf} SF per container'},
         {'key': 'prep', 'role': 'prep', 'find': ['floor prep', 'patch', 'self leveling', 'self level', 'underlayment'], 'basis': 'area_sf',
          'optional': True, 'cover': lambda p, u, n: area_item()(p, u, n) or (p['prep_sf'] if _u(u) in ('bag', 'pail') else None),
          'rule': 'floor area'},
     ]},
    {'id': 'base', 'name': 'Wall base: {base}', 'trade': 'flooring', 'measure': 'linear', 'primary': 'base',
     'detect': r'rubber base|vinyl base|cove base|wall base', 'params': {},
     'components': [
         {'key': 'base', 'role': 'base', 'find': ['rubber base', 'vinyl base', 'cove base', 'wall base'], 'basis': 'perimeter_lf',
          'waste': 0.05, 'cover': linear_item(piece_ft=4), 'rule': 'run length'},
     ]},
    {'id': 'tile', 'name': 'Tile: {tile}', 'trade': 'flooring', 'measure': 'area', 'primary': 'tile',
     'detect': r'ceramic|porcelain|quarry tile|mosaic', 'params': {
         'thinset_sf': P(90, 'Thinset coverage', 'SF per bag (1/4 in notch; large tile about 50)',
                         ((r'\b(?:12|15|16|18|24|30|32|36|48)\s*x\s*(?:24|30|32|36|48|60)\b', 50),)),
         'grout_sf': P(150, 'Grout coverage', 'SF per bag')},
     'components': [
         {'key': 'tile', 'role': 'finish', 'find': ['porcelain tile', 'ceramic tile', 'quarry tile', 'tile'], 'basis': 'area_sf', 'waste': 0.10,
          'cover': area_item(packs=('carton', 'box')), 'rule': 'tiled area'},
         {'key': 'thinset', 'role': 'setting', 'find': ['thinset', 'mortar'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: p['thinset_sf'] if _u(u) == 'bag' or (_u(u) == 'ea' and re.search(r'\bbag\b', str(n), re.I)) else None,
          'rule': 'area / {thinset_sf} SF per bag'},
         {'key': 'grout', 'role': 'setting', 'find': ['grout'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: p['grout_sf'] if _u(u) in ('bag', 'box') or (_u(u) == 'ea' and re.search(r'\b(bag|box)\b', str(n), re.I)) else None,
          'rule': 'area / {grout_sf} SF per bag'},
     ]},
    {'id': 'paint', 'name': 'Paint: {paint}{coats_word}', 'trade': 'paint', 'measure': 'area', 'primary': 'paint',
     'detect': r'paint|latex|eggshell|semi[- ]gloss|primer|coating|stain', 'params': {
         'coats': P(2, 'Coats', 'coats', ((r'\b2\s*coats?|two coats', 2), (r'\b1\s*coat|one coat', 1), (r'\b3\s*coats?', 3))),
         'gal_sf': P(350, 'Coverage', 'SF per gallon per coat'), 'tape_sf': P(500, 'Masking tape', 'SF per roll')},
     'components': [
         {'key': 'paint', 'role': 'finish', 'find': ['paint', 'latex', 'eggshell', 'coating'], 'basis': 'area_sf',
          'cover': lambda p, u, n: (p['gal_sf'] / p['coats'] if _u(u) == 'gal' else (5 * p['gal_sf'] / p['coats'] if _u(u) == 'pail' else
                                    area_item()(p, u, n))), 'rule': 'area x {coats} coats / {gal_sf} SF per gallon (a price per SF already covers its coats)'},
         {'key': 'primer', 'role': 'primer', 'find': ['pva primer', 'primer'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: p['gal_sf'] if _u(u) == 'gal' else area_item()(p, u, n), 'rule': 'one coat'},
         {'key': 'tape', 'role': 'sundry', 'find': ['masking tape'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: p['tape_sf'] if _u(u) in ('roll', 'ea') else None, 'rule': 'one roll per {tape_sf} SF'},
     ]},
    {'id': 'wallcovering', 'name': 'Wallcovering: {wc}', 'trade': 'wall covering', 'measure': 'area', 'primary': 'wc',
     'detect': r'wall ?cover|vwc|wallpaper', 'params': {'wc_adh_sf': P(180, 'Adhesive coverage', 'SF per gallon'),
                                                       'wc_prim_sf': P(300, 'Primer coverage', 'SF per gallon')},
     'components': [
         {'key': 'wc', 'role': 'finish', 'find': ['vinyl wallcovering', 'wallcovering', 'wall covering'], 'avoid': r'install|labor|adhesive|primer', 'basis': 'area_sf', 'waste': 0.12,
          'cover': area_item(packs=('roll',)), 'rule': 'wall area'},
         {'key': 'adhesive', 'role': 'adhesive', 'find': ['wallcovering adhesive', 'adhesive'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: p['wc_adh_sf'] * (_gal(n) or 1) if _u(u) in ('gal', 'pail', 'ea') else None, 'rule': '{wc_adh_sf} SF per gallon'},
         {'key': 'primer', 'role': 'primer', 'find': ['wallcovering primer', 'primer'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: p['wc_prim_sf'] * (_gal(n) or 1) if _u(u) in ('gal', 'pail', 'ea') else None, 'rule': '{wc_prim_sf} SF per gallon'},
     ]},
    # ── 08 openings ───────────────────────────────────────────────────────────────────────────────────────────────
    {'id': 'door', 'name': 'Door opening: {door}, {frame}', 'trade': 'doors', 'measure': 'count', 'primary': 'door',
     'detect': r'door|frame|hinge|lockset', 'params': {'hinges': P(1.5, 'Hinges', 'pairs per leaf (3 hinges)')},
     'components': [
         {'key': 'door', 'role': 'door', 'find': ['wood door', 'hollow metal door', 'door'], 'avoid': r'frame|closer|stop|hardware|paint|seal|sweep|set\b', 'basis': 'count', 'cover': per_each(lambda p: 1.0), 'rule': '1 per opening'},
         {'key': 'frame', 'role': 'frame', 'find': ['hollow metal frame', 'hm frame', 'frame'], 'avoid': r'\bpair\b|\b(?:60|68|72)[67]0\b', 'basis': 'count',
          'cover': per_each(lambda p: 1.0), 'rule': '1 per opening'},
         {'key': 'hinge', 'role': 'hardware', 'find': ['hinge'], 'basis': 'count', 'optional': True,
          'cover': lambda p, u, n: (1.0 / p['hinges'] if _u(u) == 'pair' else (1.0 / (p['hinges'] * 2) if _u(u) == 'ea' else None)),
          'rule': '{hinges} pair per opening'},
         {'key': 'lock', 'role': 'hardware', 'find': ['lockset', 'lever', 'passage set', 'exit device', 'panic device', 'rim panic'], 'basis': 'count', 'optional': True,
          'cover': per_each(lambda p: 1.0), 'rule': '1 per opening'},
         {'key': 'closer', 'role': 'hardware', 'find': ['closer'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 per opening'},
         {'key': 'stop', 'role': 'hardware', 'find': ['wall stop', 'door stop', 'floor stop'], 'basis': 'count', 'optional': True,
          'cover': per_each(lambda p: 1.0), 'rule': '1 per opening'},
     ]},
    {'id': 'storefront', 'name': 'Storefront / glazing: {system}', 'trade': 'glazing', 'measure': 'area', 'primary': 'system',
     'detect': r'storefront|curtain ?wall|glazing|igu|glass', 'params': {},
     'components': [
         {'key': 'system', 'role': 'frame', 'find': ['storefront', 'curtain wall', 'framing system'], 'basis': 'area_sf', 'cover': area_item(), 'rule': 'opening area'},
         {'key': 'glass', 'role': 'glass', 'find': ['insulated glass', 'igu', 'glass'], 'basis': 'area_sf', 'optional': True, 'cover': area_item(), 'rule': 'opening area'},
     ]},
    # ── 03 concrete, 04 masonry ───────────────────────────────────────────────────────────────────────────────────
    {'id': 'slab', 'name': 'Slab on grade: {depth}" {concrete}', 'trade': 'concrete', 'measure': 'area', 'primary': 'concrete',
     'detect': r'concrete|ready ?mix|slab|sog|\d{4} ?psi', 'params': {
         'cure_sf': P(200, 'Curing compound coverage', 'SF per gallon'),
         'depth': P(4, 'Slab depth', 'in', (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:thick\s*)?(?:slab|sog|concrete)', r'(?:slab|sog)\s*(\d{1,2})\s*(?:"|in)'))},
     'components': [
         {'key': 'concrete', 'role': 'concrete', 'find': ['ready mix', 'concrete', 'psi'], 'basis': 'area_sf', 'waste': 0.05,
          'cover': volume_item(lambda p: p['depth'] / 12.0), 'rule': 'area x {depth}" / 27 CF per CY'},
         {'key': 'mesh', 'role': 'reinforcing', 'find': ['welded wire', 'wwf', 'wire mesh'], 'basis': 'area_sf', 'optional': True, 'waste': 0.10,
          'cover': area_item(packs=('roll', 'sheet')), 'rule': 'slab area'},
         {'key': 'vapor', 'role': 'vapor', 'find': ['vapor barrier', 'vapor retarder', 'poly'], 'basis': 'area_sf', 'optional': True, 'waste': 0.10,
          'cover': area_item(packs=('roll',)), 'rule': 'slab area'},
         {'key': 'finish', 'role': 'labor', 'find': ['slab finish', 'trowel finish', 'finish concrete', 'place and finish'], 'basis': 'area_sf',
          'optional': True, 'cover': area_item(), 'rule': 'slab area'},
         {'key': 'form', 'role': 'form', 'find': ['edge form', 'form'], 'basis': 'perimeter_lf', 'optional': True, 'cover': linear_item(), 'rule': 'slab edge'},
         {'key': 'cure', 'role': 'curing', 'find': ['curing compound', 'cure and seal'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: (p['cure_sf'] * (_gal(n) or 1)) if _u(u) in ('gal', 'pail', 'ea', 'drum') else None,
          'rule': '{cure_sf} SF per gallon'},
     ]},
    {'id': 'footing', 'name': 'Continuous footing {width}" x {fdepth}"', 'trade': 'concrete', 'measure': 'linear', 'primary': 'concrete',
     'detect': r'footing|ftg|grade beam', 'params': {
         'width': P(24, 'Footing width', 'in', (r'(\d{2})\s*(?:"|in)?\s*x\s*\d{1,2}\s*(?:"|in)?\s*(?:footing|ftg)',)),
         'fdepth': P(12, 'Footing depth', 'in', (r'\d{2}\s*(?:"|in)?\s*x\s*(\d{1,2})\s*(?:"|in)?\s*(?:footing|ftg)',)),
         'bars': P(2, 'Continuous bars', 'bars', (r'\((\d)\)\s*#\d',))},
     'components': [
         {'key': 'concrete', 'role': 'concrete', 'find': ['ready mix', 'concrete', 'psi'], 'basis': 'perimeter_lf', 'waste': 0.05,
          'cover': lambda p, u, n: {'cy': 27.0 / (p['width'] * p['fdepth'] / 144.0), 'cf': 1.0 / (p['width'] * p['fdepth'] / 144.0)}.get(_u(u)),
          'rule': 'length x {width}" x {fdepth}" / 27'},
         {'key': 'rebar', 'role': 'reinforcing', 'find': ['rebar', 'reinforcing'], 'basis': 'perimeter_lf', 'optional': True, 'waste': 0.10,
          'cover': lambda p, u, n: (1.0 / p['bars'] if _u(u) == 'lf' else (
              2000.0 / (p['bars'] * _bar_lb(n)) if _u(u) == 'ton' and _bar_lb(n) else (1.0 / (p['bars'] * _bar_lb(n)) if _u(u) == 'lb' and _bar_lb(n) else None))),
          'rule': '{bars} bars along the footing'},
         {'key': 'form', 'role': 'form', 'find': ['footing form', 'form'], 'basis': 'perimeter_lf', 'optional': True,
          'cover': linear_item(lambda p: 2.0), 'rule': 'two sides'},
     ]},
    {'id': 'cmu', 'name': 'CMU wall: {block}', 'trade': 'masonry', 'measure': 'area', 'primary': 'block',
     'detect': r'cmu|concrete block|masonry unit|\bblock\b', 'params': {
         'mortar_blocks': P(30, 'Blocks per bag of mortar', 'blocks'), 'joint_oc': P(16, 'Joint reinforcement spacing', 'in'),
         'grout_cf': P(0.1, 'Grout', 'CF per SF of wall'), 'rebar_oc': P(32, 'Vertical bar spacing', 'in o.c.', (r'#\d\s*@\s*(\d{2})',))},
     'components': [
         {'key': 'block', 'role': 'masonry', 'find': ['concrete masonry unit', 'cmu', 'block'], 'basis': 'area_sf', 'waste': 0.05,
          'cover': lambda p, u, n: (1 / 1.125 if _u(u) == 'ea' else area_item()(p, u, n)), 'rule': '1.125 blocks per SF of wall'},
         {'key': 'mortar', 'role': 'mortar', 'find': ['mortar', 'masonry cement'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: p['mortar_blocks'] / 1.125 if _u(u) == 'bag' else None, 'rule': '1 bag per {mortar_blocks} blocks'},
         {'key': 'rebar', 'role': 'reinforcing', 'find': ['rebar', 'reinforcing bar'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: p['rebar_oc'] / 12.0 if _u(u) == 'lf' else None, 'rule': 'one bar every {rebar_oc}"'},
         {'key': 'joint', 'role': 'reinforcing', 'find': ['joint reinforcement', 'ladder', 'truss wire'], 'basis': 'area_sf', 'optional': True,
          'cover': linear_item(lambda p: 12.0 / p['joint_oc'], piece_ft=10), 'rule': 'one line every {joint_oc}" of height'},
         {'key': 'grout', 'role': 'grout', 'find': ['masonry grout', 'grout', 'core fill'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: 27.0 / (p['grout_cf']) if _u(u) == 'cy' else None, 'rule': '{grout_cf} CF per SF of wall (grouted cells)'},
     ]},
    # ── 07 roofing, insulation, siding ────────────────────────────────────────────────────────────────────────────
    {'id': 'membrane_roof', 'name': 'Membrane roof: {membrane}', 'trade': 'roofing', 'measure': 'area', 'primary': 'membrane',
     'detect': r'tpo|epdm|membrane|modified bitumen|mod bit|pvc roof|built[- ]up', 'params': {},
     'components': [
         {'key': 'membrane', 'role': 'membrane', 'find': ['tpo', 'epdm', 'membrane', 'modified bitumen'], 'basis': 'area_sf', 'waste': 0.10,
          'cover': area_item(packs=('roll',)), 'rule': 'roof area'},
         {'key': 'insul', 'role': 'insulation', 'find': ['polyiso', 'roof insulation', 'iso board', 'insulation'], 'basis': 'area_sf', 'optional': True,
          'waste': 0.05, 'cover': area_item(), 'rule': 'roof area'},
         {'key': 'cover', 'role': 'cover board', 'find': ['cover board', 'densdeck', 'recovery board'], 'basis': 'area_sf', 'optional': True,
          'cover': area_item(), 'rule': 'roof area'},
     ]},
    {'id': 'shingle_roof', 'name': 'Shingle roof: {shingle}', 'trade': 'roofing', 'measure': 'area', 'primary': 'shingle',
     'detect': r'shingle', 'params': {},
     'components': [
         {'key': 'shingle', 'role': 'finish', 'find': ['shingle'], 'basis': 'area_sf', 'waste': 0.10,
          'cover': lambda p, u, n: 33.33 if _u(u) == 'bundle' else area_item()(p, u, n), 'rule': '3 bundles per square'},
         {'key': 'under', 'role': 'underlayment', 'find': ['synthetic underlayment', 'underlayment', 'felt'], 'basis': 'area_sf', 'optional': True,
          'cover': area_item(packs=('roll',)), 'rule': 'roof area'},
     ]},
    {'id': 'batt', 'name': 'Insulation: {batt}', 'trade': 'insulation', 'measure': 'area', 'primary': 'batt',
     'detect': r'batt|insulation|mineral wool', 'params': {},
     'components': [
         {'key': 'batt', 'role': 'insulation', 'find': ['batt', 'insulation', 'mineral wool'], 'basis': 'area_sf', 'waste': 0.05,
          'cover': area_item(packs=('bag', 'roll', 'bundle')), 'rule': 'insulated area'},
     ]},
    {'id': 'siding', 'name': 'Siding: {siding}', 'trade': 'siding', 'measure': 'area', 'primary': 'siding',
     'detect': r'siding|fiber cement|lap', 'params': {},
     'components': [
         {'key': 'siding', 'role': 'finish', 'find': ['lap siding', 'fiber cement', 'siding'], 'basis': 'area_sf', 'waste': 0.10,
          'cover': area_item(), 'rule': 'wall area'},
         {'key': 'wrap', 'role': 'barrier', 'find': ['housewrap', 'house wrap', 'weather barrier'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: area_item()(p, u, n) or (_roll_sf(n) if _u(u) == 'roll' else None), 'rule': 'wall area'},
     ]},
    # ── 26 electrical, 27/28 ─────────────────────────────────────────────────────────────────────────────────────
    {'id': 'device', 'name': 'Device: {device}', 'trade': 'electrical', 'measure': 'count', 'primary': 'device',
     'detect': r'receptacle|duplex|switch|gfci|outlet', 'params': {'run': P(25, 'Average home run per device', 'LF of wire')},
     'components': [
         {'key': 'device', 'role': 'device', 'find': ['receptacle', 'duplex', 'switch', 'gfci'], 'basis': 'count', 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
         {'key': 'box', 'role': 'box', 'find': ['device box', '4 sq box', 'box', '1900 box'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
         {'key': 'plate', 'role': 'plate', 'find': ['wall plate', 'cover plate', 'plate'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
         {'key': 'wire', 'role': 'wire', 'find': ['mc cable', 'nm cable', 'building wire', 'thhn'], 'basis': 'count', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['run'] if _u(u) == 'lf' else None, 'rule': '{run} LF per device'},
     ]},
    {'id': 'conduit', 'name': 'Conduit run: {conduit} with {wire}', 'trade': 'electrical', 'measure': 'linear', 'primary': 'conduit',
     'detect': r'emt|conduit|imc|rmc', 'params': {'wires': P(3, 'Conductors', 'wires', (r'(\d)\s*#\d',))},
     'components': [
         {'key': 'conduit', 'role': 'raceway', 'find': ['emt conduit', 'conduit'], 'basis': 'perimeter_lf', 'waste': 0.05,
          'cover': linear_item(piece_ft=10), 'rule': 'run length'},
         {'key': 'wire', 'role': 'wire', 'find': ['building wire', 'thhn'], 'basis': 'perimeter_lf', 'optional': True, 'waste': 0.10,
          'cover': linear_item(lambda p: p['wires']), 'rule': '{wires} wires'},
         {'key': 'conn', 'role': 'fitting', 'find': ['connector'], 'basis': 'perimeter_lf', 'optional': True, 'match_size': 'conduit',
          'cover': per_each(lambda p: 10.0), 'rule': 'one per 10 ft stick'},
         {'key': 'coupling', 'role': 'fitting', 'find': ['coupling'], 'basis': 'perimeter_lf', 'optional': True, 'match_size': 'conduit',
          'cover': per_each(lambda p: 10.0), 'rule': 'one per 10 ft stick'},
         {'key': 'strap', 'role': 'support', 'find': ['strap', 'one hole strap'], 'basis': 'perimeter_lf', 'optional': True, 'match_size': 'conduit',
          'cover': per_each(lambda p: 8.0), 'rule': 'one every 8 ft'},
     ]},
    {'id': 'fixture', 'name': 'Light fixture: {fixture}', 'trade': 'electrical', 'measure': 'count', 'primary': 'fixture',
     'detect': r'troffer|fixture|luminaire|downlight|high bay|wallpack|exit sign', 'params': {},
     'components': [
         {'key': 'fixture', 'role': 'fixture', 'find': ['troffer', 'light fixture', 'luminaire', 'downlight', 'high bay'], 'basis': 'count',
          'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
         {'key': 'whip', 'role': 'whip', 'find': ['fixture whip', 'whip'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
     ]},
    {'id': 'fa_device', 'name': 'Fire alarm device: {device}', 'trade': 'fire alarm', 'measure': 'count', 'primary': 'device',
     'detect': r'smoke detector|horn|strobe|pull station|heat detector', 'params': {},
     'components': [
         {'key': 'device', 'role': 'device', 'find': ['smoke detector', 'horn strobe', 'strobe', 'pull station', 'heat detector'],
          'basis': 'count', 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
         {'key': 'box', 'role': 'box', 'find': ['back box', 'box'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
     ]},
    # ── 21 / 22 / 23 ─────────────────────────────────────────────────────────────────────────────────────────────
    {'id': 'head', 'name': 'Sprinkler head: {head}', 'trade': 'fire sprinkler', 'measure': 'count', 'primary': 'head',
     'detect': r'sprinkler|pendent|upright|sidewall head', 'params': {'pipe_per_head': P(12, 'Branch pipe per head', 'LF')},
     'components': [
         {'key': 'head', 'role': 'head', 'find': ['sprinkler head', 'pendent', 'upright', 'sidewall'], 'basis': 'count', 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
         {'key': 'pipe', 'role': 'pipe', 'find': ['sprinkler pipe', 'black steel pipe', 'sch 10', 'sch 40', 'cpvc'], 'basis': 'count', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['pipe_per_head'] if _u(u) == 'lf' else None, 'rule': '{pipe_per_head} LF per head'},
         {'key': 'drop', 'role': 'fitting', 'find': ['flex drop', 'sprinkler drop', 'armover'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
     ]},
    {'id': 'plumb_fixture', 'name': 'Plumbing fixture: {fixture}', 'trade': 'plumbing', 'measure': 'count', 'primary': 'fixture',
     'detect': r'water closet|toilet|lavatory|\blav\b|sink|urinal|drinking fountain|mop', 'params': {},
     'components': [
         {'key': 'fixture', 'role': 'fixture', 'find': ['water closet', 'lavatory', 'sink', 'urinal', 'drinking fountain'], 'basis': 'count',
          'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
         {'key': 'carrier', 'role': 'carrier', 'find': ['carrier'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
         {'key': 'supply', 'role': 'trim', 'find': ['supply stop', 'supply', 'stop'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
         {'key': 'trap', 'role': 'trim', 'find': ['p trap', 'trap'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
         {'key': 'rough', 'role': 'labor', 'find': ['rough in', 'rough-in'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
     ]},
    {'id': 'pipe', 'name': 'Pipe run: {pipe}', 'trade': 'plumbing', 'measure': 'linear', 'primary': 'pipe',
     'detect': r'\bpex\b|copper|pvc|cast iron|dwv|cpvc|pipe', 'params': {'hanger_ft': P(8, 'Hanger spacing', 'ft')},
     'components': [
         {'key': 'pipe', 'role': 'pipe', 'find': ['pipe', 'tubing', 'pex', 'copper'], 'basis': 'perimeter_lf', 'waste': 0.05,
          'cover': linear_item(piece_ft=20), 'rule': 'run length'},
         {'key': 'hanger', 'role': 'support', 'find': ['hanger', 'clevis', 'strap'], 'basis': 'perimeter_lf', 'optional': True, 'match_size': 'pipe',
          'cover': lambda p, u, n: p['hanger_ft'] if _u(u) == 'ea' else None, 'rule': 'one every {hanger_ft} ft'},
         {'key': 'insul', 'role': 'insulation', 'find': ['pipe insulation'], 'basis': 'perimeter_lf', 'optional': True, 'match_size': 'pipe',
          'cover': linear_item(piece_ft=6), 'rule': 'run length'},
     ]},
    {'id': 'diffuser', 'name': 'Air device: {device}', 'trade': 'mechanical', 'measure': 'count', 'primary': 'device',
     'detect': r'diffuser|grille|register', 'params': {'flex_ft': P(8, 'Flex duct per device', 'LF')},
     'components': [
         {'key': 'device', 'role': 'device', 'find': ['supply diffuser', 'diffuser', 'return grille', 'grille', 'register'], 'basis': 'count',
          'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
         {'key': 'flex', 'role': 'duct', 'find': ['flex duct', 'flexible duct'], 'basis': 'count', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['flex_ft'] if _u(u) == 'lf' else (_piece_ft(n) / p['flex_ft'] if _u(u) in ('ea', 'box') and _piece_ft(n) else None),
          'rule': '{flex_ft} LF per device'},
     ]},
    {'id': 'duct', 'name': 'Duct run: {duct}', 'trade': 'mechanical', 'measure': 'linear', 'primary': 'duct',
     'detect': r'spiral|duct', 'params': {'dia': P(12, 'Duct size', 'in', (r'(\d{1,2})\s*(?:"|in(?:ch)?)\b',)),
                                         'seal_lf': P(100, 'Duct sealant', 'LF per gallon')},
     'components': [
         {'key': 'duct', 'role': 'duct', 'find': ['spiral duct', 'rectangular duct', 'duct'], 'avoid': r'seal|mastic|tape|hanger|strap|wrap|insulation\b(?! *duct)',
          'basis': 'perimeter_lf', 'waste': 0.05, 'cover': linear_item(piece_ft=10), 'rule': 'run length'},
         {'key': 'wrap', 'role': 'insulation', 'find': ['duct wrap', 'duct insulation', 'duct liner'], 'basis': 'perimeter_lf', 'optional': True,
          'cover': lambda p, u, n: 1.0 / (3.1416 * p['dia'] / 12.0) if _u(u) == 'sf' else linear_item()(p, u, n),
          'rule': 'duct surface: 3.14 x {dia}" / 12 SF per LF'},
         {'key': 'seal', 'role': 'sealant', 'find': ['duct sealant', 'duct mastic', 'mastic'], 'basis': 'perimeter_lf', 'optional': True,
          'cover': lambda p, u, n: p['seal_lf'] * (_gal(n) or 1) if _u(u) in ('gal', 'pail', 'ea') else None, 'rule': '{seal_lf} LF per gallon'},
     ]},
    # ── 31-33 site ───────────────────────────────────────────────────────────────────────────────────────────────
    {'id': 'paving', 'name': 'Asphalt paving: {thick}" on {base_depth}" base', 'trade': 'sitework', 'measure': 'area', 'primary': 'asphalt',
     'detect': r'asphalt|hma|bituminous|surface course|paving', 'params': {
         'thick': P(3, 'Asphalt thickness', 'in', (r'(\d(?:\.\d)?)\s*(?:"|in)\s*(?:asphalt|hma|surface|paving)',)),
         'base_depth': P(6, 'Aggregate base depth', 'in', (r'(\d{1,2})\s*(?:"|in)\s*(?:aggregate|base|stone|dga)',))},
     'components': [
         {'key': 'asphalt', 'role': 'paving', 'find': ['asphalt', 'surface course', 'hot mix', 'hma', 'bituminous'], 'basis': 'area_sf', 'waste': 0.03,
          'cover': lambda p, u, n: weight_item(lambda q: q['thick'] * 110.0 / 9.0)(p, u, n) or area_item()(p, u, n),
          'rule': '{thick}" at 110 lb per SY-inch'},
         {'key': 'base', 'role': 'base', 'find': ['aggregate base', 'crushed stone', 'dga', 'base course', 'stone base'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: weight_item(lambda q: q['base_depth'] / 12.0 * 140.0)(p, u, n) or volume_item(lambda q: q['base_depth'] / 12.0)(p, u, n),
          'rule': '{base_depth}" at 140 lb per CF'},
     ]},
    {'id': 'curb', 'name': 'Curb: {curb}', 'trade': 'sitework', 'measure': 'linear', 'primary': 'curb',
     'detect': r'curb', 'params': {},
     'components': [{'key': 'curb', 'role': 'curb', 'find': ['curb and gutter', 'curb'], 'basis': 'perimeter_lf', 'cover': linear_item(), 'rule': 'run length'}]},
    {'id': 'sidewalk', 'name': 'Sidewalk: {walk}', 'trade': 'sitework', 'measure': 'area', 'primary': 'walk',
     'detect': r'sidewalk|walk', 'params': {},
     'components': [{'key': 'walk', 'role': 'paving', 'find': ['concrete sidewalk', 'sidewalk'], 'basis': 'area_sf', 'cover': area_item(), 'rule': 'walk area'}]},
    # ── 10 specialties ───────────────────────────────────────────────────────────────────────────────────────────
    {'id': 'specialty', 'name': 'Specialty: {item}', 'trade': 'specialties', 'measure': 'count', 'primary': 'item',
     'detect': r'toilet partition|grab bar|dispenser|mirror|fire extinguisher|locker|signage|toilet accessor', 'params': {},
     'components': [{'key': 'item', 'role': 'specialty', 'find': ['toilet partition', 'grab bar', 'dispenser', 'mirror', 'fire extinguisher', 'locker'],
                     'basis': 'count', 'cover': per_each(lambda p: 1.0), 'rule': '1 each'}]},
]

# ── more recipes: every division as estimators build them ───────────────────────────────────────────────────────
def _gal(name):
    m = re.search(r'(\d+(?:\.\d+)?)\s*gal', str(name or ''), re.I)
    return float(m.group(1)) if m else None


def _lb(name):
    m = re.search(r'(\d+(?:\.\d+)?)\s*(?:lb|#)\b', str(name or ''), re.I)
    return float(m.group(1)) if m else None


def _oz(name):
    m = re.search(r'(\d+(?:\.\d+)?)\s*oz', str(name or ''), re.I)
    return float(m.group(1)) if m else None


def each_per(qty_key):
    """A part counted per unit of measure by a stated parameter (3 diffusers per VAV zone)."""
    return lambda p, u, n: 1.0 / p[qty_key] if _u(u) in ('ea', 'set', 'pair', '') and p[qty_key] else None


def lf_per(lf_key):
    return lambda p, u, n: 1.0 / p[lf_key] if _u(u) in ('lf', 'ft') and p[lf_key] else (
        (_piece_ft(n) / p[lf_key]) if _u(u) in ('ea', 'stick', 'length') and _piece_ft(n) and p[lf_key] else None)


RECIPES += [
    {'id': 'wood_wall', 'name': 'Wood stud wall: {stud} @ {spacing}" o.c., {height}\' high', 'trade': 'carpentry', 'measure': 'linear',
     'primary': 'stud', 'detect': r'\b2x[46]\b.*stud|stud.*\b2x[46]\b|wood stud|spf stud|exterior wall',
     'params': {'spacing': SPACING, 'height': P(9, 'Wall height', 'ft', HEIGHT['read']), 'plates': P(3, 'Plates (1 bottom, 2 top)', 'plates'),
                'nail_lf': P(5, 'Nails', 'LF of wall per lb')},
     'components': [
         {'key': 'stud', 'role': 'framing', 'find': ['spf stud', 'stud'], 'basis': 'perimeter_lf', 'waste': 0.10,
          'cover': lambda p, u, n: p['spacing'] / 12.0 if _u(u) == 'ea' else None, 'rule': 'one stud per {spacing}" of wall, plus waste for corners'},
         {'key': 'plate', 'role': 'framing', 'find': ['plate', 'spf #2', '2x4x16', '2x6x16'], 'basis': 'perimeter_lf', 'optional': True, 'waste': 0.05,
          'cover': lambda p, u, n: (_piece_ft(n) or _len_from_dims(n) or 16) / p['plates'] if _u(u) == 'ea' else (1.0 / p['plates'] if _u(u) == 'lf' else None),
          'rule': '{plates} plates along the wall'},
         {'key': 'sheathing', 'role': 'sheathing', 'find': ['osb', 'wall sheathing', 'plywood sheathing', 'sheathing'], 'basis': 'wall_sf', 'optional': True,
          'waste': 0.08, 'cover': area_item(), 'rule': 'wall area, one side'},
         {'key': 'insul', 'role': 'insulation', 'find': ['batt', 'insulation'], 'basis': 'wall_sf', 'optional': True, 'cover': area_item(), 'rule': 'wall area'},
         {'key': 'nails', 'role': 'fasteners', 'find': ['nails', 'sinker'], 'basis': 'perimeter_lf', 'optional': True,
          'cover': lambda p, u, n: p['nail_lf'] * (_lb(n) or 50) if _u(u) in ('box', 'carton', 'ea') else (p['nail_lf'] if _u(u) == 'lb' else None),
          'rule': '{nail_lf} LF of wall per lb of nails'},
     ]},
    {'id': 'floor_frame', 'name': 'Floor framing: {joist} @ {spacing}" o.c.', 'trade': 'carpentry', 'measure': 'area', 'primary': 'joist',
     'detect': r'joist|2x1[02]|tji|i-joist', 'params': {'spacing': SPACING, 'span': P(16, 'Joist length', 'ft', (r"x\s*(\d{2})\b",))},
     'components': [
         {'key': 'joist', 'role': 'framing', 'find': ['joist', '2x10', '2x12', 'tji'], 'basis': 'area_sf', 'waste': 0.05,
          'cover': lambda p, u, n: (p['spacing'] / 12.0) * (_len_from_dims(n) or p['span']) if _u(u) == 'ea' else None,
          'rule': 'one joist per {spacing}" of floor width'},
         {'key': 'subfloor', 'role': 'sheathing', 'find': ['subfloor', 't&g', 'osb', 'plywood'], 'basis': 'area_sf', 'optional': True, 'waste': 0.05,
          'cover': area_item(), 'rule': 'floor area'},
         {'key': 'hanger', 'role': 'hardware', 'find': ['joist hanger', 'hanger'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: (p['spacing'] / 12.0) * (_len_from_dims(n) or p['span']) / 2.0 if _u(u) == 'ea' else None,
          'rule': 'two hangers per joist'},
     ]},
    {'id': 'trim', 'name': 'Trim: {trim}', 'trade': 'wood base', 'measure': 'linear', 'primary': 'trim',
     'detect': r'\bbase\b|casing|crown|chair rail|trim', 'params': {},
     'components': [{'key': 'trim', 'role': 'trim', 'find': ['base', 'casing', 'crown', 'trim', 'molding'], 'basis': 'perimeter_lf', 'waste': 0.05,
                     'cover': linear_item(piece_ft=16), 'rule': 'run length'}]},
    {'id': 'data_drop', 'name': 'Data drop: {cable}', 'trade': 'low voltage', 'measure': 'count', 'primary': 'jack',
     'detect': r'cat\s?6|keystone|data jack|rj45', 'params': {'run': P(120, 'Average cable run', 'LF per drop')},
     'components': [
         {'key': 'jack', 'role': 'device', 'find': ['keystone jack', 'data jack', 'jack'], 'basis': 'count', 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
         {'key': 'cable', 'role': 'cable', 'find': ['cat6 cable', 'cat6 plenum', 'cable'], 'basis': 'count', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['run'] if _u(u) == 'lf' else ((_piece_ft(n) or 1000) / p['run'] if _u(u) == 'box' else None),
          'rule': '{run} LF per drop'},
         {'key': 'plate', 'role': 'plate', 'find': ['faceplate', 'face plate', 'wall plate'], 'basis': 'count', 'optional': True,
          'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
     ]},
    {'id': 'branch_line', 'name': 'Sprinkler branch line: {pipe}', 'trade': 'fire sprinkler', 'measure': 'linear', 'primary': 'pipe',
     'detect': r'black steel|sch\.?\s*(?:10|40)|sprinkler pipe|cpvc', 'params': {'head_ft': P(12, 'Head spacing along the line', 'ft'),
                                                                               'hanger_ft': P(10, 'Hanger spacing', 'ft')},
     'components': [
         {'key': 'pipe', 'role': 'pipe', 'find': ['black steel pipe', 'sprinkler pipe', 'pipe'], 'basis': 'perimeter_lf', 'prefer': r'\b1\s*(?:"|in)',
          'cover': linear_item(piece_ft=21), 'rule': 'run length'},
         {'key': 'head', 'role': 'head', 'find': ['pendent sprinkler head', 'sprinkler head', 'pendent', 'upright'], 'prefer': r'pendent', 'basis': 'perimeter_lf', 'optional': True,
          'cover': lambda p, u, n: p['head_ft'] if _u(u) == 'ea' else None, 'rule': 'one head every {head_ft} ft'},
         {'key': 'hanger', 'role': 'support', 'find': ['pipe hanger', 'hanger'], 'basis': 'perimeter_lf', 'optional': True, 'match_size': 'pipe',
          'cover': lambda p, u, n: p['hanger_ft'] if _u(u) == 'ea' else None, 'rule': 'one every {hanger_ft} ft'},
     ]},
    {'id': 'sprinkler_area', 'name': 'Sprinkler coverage: {head}, {head_sf} SF per head', 'trade': 'fire sprinkler', 'measure': 'area', 'primary': 'head',
     'detect': r'sprinkler head|pendent|upright', 'params': {'head_sf': P(130, 'Coverage per head (light hazard)', 'SF'),
                                                            'branch_sf': P(3.0, 'Floor area per LF of branch line', 'SF'),
                                                            'main_sf': P(12.5, 'Floor area per LF of main', 'SF')},
     'components': [
         {'key': 'head', 'role': 'head', 'find': ['pendent sprinkler head', 'sprinkler head', 'pendent', 'upright'], 'prefer': r'pendent', 'basis': 'area_sf', 'cover': lambda p, u, n: p['head_sf'] if _u(u) == 'ea' else None,
          'rule': 'one head per {head_sf} SF'},
         {'key': 'pipe', 'role': 'pipe', 'find': ['black steel pipe 1 inch', 'sprinkler pipe', 'pipe'], 'basis': 'area_sf', 'optional': True,
          'prefer': r'\b1\s*(?:"|in)', 'avoid': r'\b(?:2|2-1/2|3|4|6)\s*(?:"|in)',
          'cover': lambda p, u, n: p['branch_sf'] if _u(u) == 'lf' else ((_piece_ft(n) or 21) * p['branch_sf'] if _u(u) == 'ea' else None),
          'rule': '1 LF of branch line per {branch_sf} SF'},
         {'key': 'main', 'role': 'pipe', 'find': ['black steel pipe 2 inch', 'pipe 2 inch', 'main'], 'basis': 'area_sf', 'optional': True,
          'prefer': r'\b(?:2|2-1/2|3)\s*(?:"|in)', 'avoid': r'\b1\s*(?:"|in)',
          'cover': lambda p, u, n: p['main_sf'] if _u(u) == 'lf' else ((_piece_ft(n) or 21) * p['main_sf'] if _u(u) == 'ea' else None),
          'rule': '1 LF of main per {main_sf} SF'},
     ]},
    {'id': 'storefront_bay', 'name': 'Storefront: {frame} with {glass}', 'trade': 'glazing', 'measure': 'area', 'primary': 'frame',
     'detect': r'storefront|curtain ?wall', 'params': {'frame_sf': P(1.33, 'Opening area per LF of framing', 'SF'),
                                                      'sealant_lf': P(20, 'Sealant per cartridge', 'LF')},
     'components': [
         {'key': 'frame', 'role': 'frame', 'find': ['storefront framing', 'storefront', 'curtain wall'], 'basis': 'area_sf',
          'cover': lambda p, u, n: p['frame_sf'] if _u(u) == 'lf' else area_item()(p, u, n), 'rule': '1 LF of framing per {frame_sf} SF'},
         {'key': 'glass', 'role': 'glass', 'find': ['insulated glass', 'igu', 'glass'], 'basis': 'area_sf', 'optional': True, 'cover': area_item(), 'rule': 'opening area'},
         {'key': 'gasket', 'role': 'glazing', 'find': ['glazing gasket', 'gasket'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: p['frame_sf'] if _u(u) == 'lf' else None, 'rule': 'along the framing'},
         {'key': 'sealant', 'role': 'sealant', 'find': ['structural silicone', 'silicone', 'sealant'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: p['sealant_lf'] * p['frame_sf'] * ((_oz(n) or 10.1) / 10.1) if _u(u) in ('ea', 'tube', 'cartridge', 'sausage') else None,
          'rule': 'one 10 oz cartridge per {sealant_lf} LF of framing'},
     ]},
    {'id': 'opening_unit', 'name': 'Opening: {unit}', 'trade': 'glazing', 'measure': 'count', 'primary': 'unit',
     'detect': r'entrance door|aluminum door|aluminum window|fixed window|window \d', 'params': {'flash_lf': P(4, 'Sill flashing per window', 'LF')},
     'components': [
         {'key': 'unit', 'role': 'unit', 'find': ['entrance door', 'aluminum window', 'window'], 'basis': 'count', 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
         {'key': 'closer', 'role': 'hardware', 'find': ['door closer', 'closer'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 per door'},
         {'key': 'flash', 'role': 'flashing', 'find': ['sill flashing', 'flashing'], 'basis': 'count', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['flash_lf'] if _u(u) == 'lf' else None, 'rule': '{flash_lf} LF per window'},
     ]},
    {'id': 'vav_zone', 'name': 'VAV zone: {vav}, {diffusers} diffusers', 'trade': 'mechanical', 'measure': 'count', 'primary': 'vav',
     'detect': r'\bvav\b', 'params': {'diffusers': P(3, 'Diffusers per zone', 'EA'), 'flex_ft': P(10, 'Flex duct per diffuser', 'LF')},
     'components': [
         {'key': 'vav', 'role': 'terminal', 'find': ['vav box', 'vav'], 'basis': 'count', 'cover': per_each(lambda p: 1.0), 'rule': '1 per zone'},
         {'key': 'diffuser', 'role': 'device', 'find': ['supply diffuser', 'diffuser'], 'basis': 'count', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['diffusers'] if _u(u) == 'ea' else None, 'rule': '{diffusers} per zone'},
         {'key': 'flex', 'role': 'duct', 'find': ['flexible duct', 'flex duct'], 'basis': 'count', 'optional': True,
          'cover': lambda p, u, n: 1.0 / (p['diffusers'] * p['flex_ft']) if _u(u) == 'lf' else None, 'rule': '{flex_ft} LF per diffuser'},
         {'key': 'tstat', 'role': 'controls', 'find': ['thermostat', 'sensor'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 per zone'},
     ]},
    {'id': 'rtu', 'name': 'Rooftop unit: {unit}', 'trade': 'mechanical', 'measure': 'count', 'primary': 'unit',
     'detect': r'rooftop unit|\brtu\b|package unit', 'params': {},
     'components': [
         {'key': 'unit', 'role': 'equipment', 'find': ['rooftop unit', 'rtu'], 'basis': 'count', 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
         {'key': 'curb', 'role': 'curb', 'find': ['roof curb', 'curb'], 'basis': 'count', 'optional': True, 'match_size': 'unit', 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
     ]},
    {'id': 'rough_in', 'name': 'Plumbing rough-in per fixture', 'trade': 'plumbing', 'measure': 'count', 'primary': 'water',
     'detect': r'copper|pex|dwv', 'params': {'water_lf': P(12, 'Water pipe per fixture', 'LF'), 'waste_lf': P(8, 'Waste and vent pipe per fixture', 'LF'),
                                            'hangers': P(4, 'Hangers per fixture', 'EA')},
     'components': [
         {'key': 'water', 'role': 'pipe', 'find': ['copper tube type l 3/4', 'copper tube', 'pex'], 'basis': 'count',
          'cover': lambda p, u, n: 1.0 / p['water_lf'] if _u(u) == 'lf' else None, 'rule': '{water_lf} LF of water pipe'},
         {'key': 'waste', 'role': 'pipe', 'find': ['pvc dwv pipe 2', 'dwv pipe', 'cast iron'], 'basis': 'count', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['waste_lf'] if _u(u) == 'lf' else None, 'rule': '{waste_lf} LF of waste and vent'},
         {'key': 'hanger', 'role': 'support', 'find': ['pipe hanger', 'hanger'], 'basis': 'count', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['hangers'] if _u(u) == 'ea' else None, 'rule': '{hangers} hangers'},
     ]},
    {'id': 'floor_drain', 'name': 'Floor drain: {drain}', 'trade': 'plumbing', 'measure': 'count', 'primary': 'drain',
     'detect': r'floor drain|area drain|trench drain', 'params': {'pipe_lf': P(5, 'Drain line per drain', 'LF')},
     'components': [
         {'key': 'drain', 'role': 'fixture', 'find': ['floor drain', 'drain'], 'basis': 'count', 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
         {'key': 'pipe', 'role': 'pipe', 'find': ['pvc dwv pipe 4', 'dwv pipe', 'cast iron pipe'], 'basis': 'count', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['pipe_lf'] if _u(u) == 'lf' else None, 'rule': '{pipe_lf} LF per drain'},
         {'key': 'trap', 'role': 'trim', 'find': ['trap primer', 'p trap', 'trap'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
     ]},
    {'id': 'below_grade', 'name': 'Below-grade waterproofing: {membrane}', 'trade': 'waterproofing', 'measure': 'area', 'primary': 'membrane',
     'detect': r'waterproof|dampproof|bentonite|drainage board', 'params': {},
     'components': [
         {'key': 'membrane', 'role': 'membrane', 'find': ['sheet membrane', 'waterproofing', 'dampproofing'], 'basis': 'area_sf', 'waste': 0.10,
          'cover': area_item(packs=('roll',)), 'rule': 'wall area'},
         {'key': 'board', 'role': 'drainage', 'find': ['drainage board', 'dimple'], 'basis': 'area_sf', 'optional': True, 'waste': 0.05,
          'cover': area_item(packs=('roll',)), 'rule': 'wall area'},
     ]},
    {'id': 'sealant', 'name': 'Sealant joint: {sealant}', 'trade': 'waterproofing', 'measure': 'linear', 'primary': 'sealant',
     'detect': r'sealant|caulk', 'params': {'bead_lf': P(17, 'Joint per cartridge (1/2 x 1/2)', 'LF')},
     'components': [
         {'key': 'sealant', 'role': 'sealant', 'find': ['polyurethane sealant', 'sealant', 'caulk'], 'basis': 'perimeter_lf',
          'cover': lambda p, u, n: p['bead_lf'] * ((_oz(n) or 10.1) / 10.1) if _u(u) in ('ea', 'tube', 'cartridge') else linear_item()(p, u, n),
          'rule': 'one cartridge per {bead_lf} LF'},
         {'key': 'rod', 'role': 'backer', 'find': ['backer rod'], 'basis': 'perimeter_lf', 'optional': True, 'waste': 0.05, 'cover': linear_item(), 'rule': 'joint length'},
     ]},
    {'id': 'roof_system', 'name': 'Roof: {membrane} over {insul}', 'trade': 'roofing', 'measure': 'area', 'primary': 'membrane',
     'detect': r'tpo|epdm|pvc roof|membrane', 'params': {'plate_sf': P(1, 'Floor area per insulation fastener', 'SF')},
     'components': [
         {'key': 'membrane', 'role': 'membrane', 'find': ['tpo membrane', 'epdm', 'membrane'], 'basis': 'area_sf', 'waste': 0.10,
          'cover': area_item(packs=('roll',)), 'rule': 'roof area'},
         {'key': 'insul', 'role': 'insulation', 'find': ['polyiso', 'iso board', 'insulation'], 'basis': 'area_sf', 'optional': True, 'waste': 0.05,
          'cover': area_item(), 'rule': 'roof area'},
         {'key': 'plate', 'role': 'fastener', 'find': ['fastener plate', 'insulation plate', 'plate'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: p['plate_sf'] if _u(u) == 'ea' else None, 'rule': 'one per {plate_sf} SF'},
     ]},
    {'id': 'storm_trench', 'name': 'Pipe in trench: {pipe}', 'trade': 'sitework', 'measure': 'linear', 'primary': 'pipe',
     'detect': r'hdpe|rcp|storm pipe|sewer pipe|sdr|c900|ductile', 'params': {'stone_ton': P(0.35, 'Bedding stone', 'tons per LF'),
                                                                           'fabric_sy': P(0.4, 'Fabric', 'SY per LF')},
     'components': [
         {'key': 'pipe', 'role': 'pipe', 'find': ['storm pipe', 'hdpe', 'pipe'], 'basis': 'perimeter_lf', 'waste': 0.02, 'cover': linear_item(piece_ft=20), 'rule': 'trench length'},
         {'key': 'stone', 'role': 'bedding', 'find': ['crushed stone', '#57', 'bedding'], 'basis': 'perimeter_lf', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['stone_ton'] if _u(u) == 'ton' else None, 'rule': '{stone_ton} tons per LF'},
         {'key': 'fabric', 'role': 'fabric', 'find': ['geotextile', 'filter fabric', 'fabric'], 'basis': 'perimeter_lf', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['fabric_sy'] if _u(u) == 'sy' else (9.0 / p['fabric_sy'] if _u(u) == 'sf' else None), 'rule': '{fabric_sy} SY per LF'},
     ]},
    {'id': 'paving_sy', 'name': 'Asphalt paving (per SY): {asphalt}', 'trade': 'sitework', 'measure': 'area', 'primary': 'asphalt',
     'detect': r'asphalt|hma|hot mix|bituminous', 'params': {'thick': P(2, 'Asphalt thickness', 'in', (r'(\d(?:\.\d)?)\s*(?:"|in)\s*(?:asphalt|hma|over|surface)',))},
     'components': [
         {'key': 'asphalt', 'role': 'paving', 'find': ['hot mix asphalt', 'asphalt', 'hma'], 'basis': 'area_sf', 'waste': 0.0,
          'cover': lambda p, u, n: 2000.0 / (p['thick'] * 110.0 / 9.0) if _u(u) == 'ton' else area_item()(p, u, n),
          'rule': '{thick}" at 110 lb per SY-inch'},
         {'key': 'base', 'role': 'base', 'find': ['aggregate base', 'crushed stone base', 'base'], 'basis': 'area_sf', 'optional': True, 'cover': area_item(),
          'rule': 'paved area'},
     ]},
    {'id': 'sod', 'name': 'Lawn: {sod}', 'trade': 'landscaping', 'measure': 'area', 'primary': 'sod',
     'detect': r'\bsod\b|seed|hydroseed', 'params': {'topsoil': P(4, 'Topsoil depth', 'in', (r'(\d)\s*(?:"|in)\s*topsoil',))},
     'components': [
         {'key': 'sod', 'role': 'finish', 'find': ['sod', 'seed'], 'basis': 'area_sf', 'waste': 0.05, 'cover': area_item(packs=('pallet',)), 'rule': 'lawn area'},
         {'key': 'topsoil', 'role': 'soil', 'find': ['topsoil'], 'basis': 'area_sf', 'optional': True,
          'cover': volume_item(lambda p: p['topsoil'] / 12.0), 'rule': '{topsoil}" deep'},
     ]},
    {'id': 'restroom_set', 'name': 'Restroom accessory set', 'trade': 'specialties', 'measure': 'count', 'primary': 'grab',
     'detect': r'grab bar|dispenser|mirror', 'params': {},
     'components': [
         {'key': 'grab', 'role': 'accessory', 'find': ['grab bar 36', 'grab bar'], 'basis': 'count', 'cover': per_each(lambda p: 1.0), 'rule': '1 per room'},
         {'key': 'grab2', 'role': 'accessory', 'find': ['grab bar 42'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 per room'},
         {'key': 'towel', 'role': 'accessory', 'find': ['paper towel dispenser', 'towel dispenser'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 per room'},
         {'key': 'soap', 'role': 'accessory', 'find': ['soap dispenser'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 per room'},
         {'key': 'tissue', 'role': 'accessory', 'find': ['toilet tissue dispenser', 'tissue dispenser'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 per room'},
         {'key': 'mirror', 'role': 'accessory', 'find': ['mirror'], 'basis': 'count', 'optional': True, 'cover': per_each(lambda p: 1.0), 'rule': '1 per room'},
     ]},
    {'id': 'steel_beam', 'name': 'Steel beam: {beam}', 'trade': 'structural steel', 'measure': 'linear', 'primary': 'beam',
     'detect': r'\bw\d{1,2}x\d{2,3}\b|wide flange|hss', 'params': {'bolts_lf': P(0.35, 'Bolts', 'per LF'), 'primer_gal': P(0.002, 'Touch-up primer', 'gal per LF')},
     'components': [
         {'key': 'beam', 'role': 'steel', 'find': ['wide flange', 'beam', 'hss'], 'basis': 'perimeter_lf', 'cover': linear_item(), 'rule': 'beam length'},
         {'key': 'bolt', 'role': 'connection', 'find': ['a325 bolt', 'bolt'], 'basis': 'perimeter_lf', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['bolts_lf'] if _u(u) == 'ea' else None, 'rule': '{bolts_lf} bolts per LF'},
         {'key': 'primer', 'role': 'coating', 'find': ['shop primer', 'primer'], 'basis': 'perimeter_lf', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['primer_gal'] if _u(u) == 'gal' else None, 'rule': '{primer_gal} gal per LF'},
     ]},
    {'id': 'deck', 'name': 'Metal deck: {deck}', 'trade': 'structural steel', 'measure': 'area', 'primary': 'deck',
     'detect': r'\bdeck\b', 'params': {'stud_sf': P(1.1, 'Floor area per shear stud', 'SF')},
     'components': [
         {'key': 'deck', 'role': 'deck', 'find': ['steel deck', 'metal deck', 'deck'], 'basis': 'area_sf', 'waste': 0.08, 'cover': area_item(), 'rule': 'deck area'},
         {'key': 'stud', 'role': 'connection', 'find': ['shear stud'], 'basis': 'area_sf', 'optional': True,
          'cover': lambda p, u, n: p['stud_sf'] if _u(u) == 'ea' else None, 'rule': 'one per {stud_sf} SF'},
     ]},
    {'id': 'rail', 'name': 'Railing: {rail}', 'trade': 'structural steel', 'measure': 'linear', 'primary': 'rail',
     'detect': r'handrail|guardrail|railing', 'params': {},
     'components': [{'key': 'rail', 'role': 'rail', 'find': ['handrail', 'guardrail', 'railing'], 'basis': 'perimeter_lf', 'waste': 0.05, 'cover': linear_item(), 'rule': 'run length'}]},
    {'id': 'door_paint', 'name': 'Paint door and frame: {paint}', 'trade': 'paint', 'measure': 'count', 'primary': 'paint',
     'detect': r'semi[- ]?gloss|enamel|door', 'params': {'gal_per': P(0.2, 'Paint per door and frame', 'gal'), 'caulk_per': P(0.5, 'Caulk per frame', 'tubes')},
     'components': [
         {'key': 'paint', 'role': 'finish', 'find': ['semi gloss', 'enamel', 'paint'], 'basis': 'count',
          'cover': lambda p, u, n: 1.0 / p['gal_per'] if _u(u) == 'gal' else None, 'rule': '{gal_per} gal per opening'},
         {'key': 'caulk', 'role': 'sealant', 'find': ['paintable caulk', 'caulk'], 'basis': 'count', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['caulk_per'] if _u(u) in ('ea', 'tube') else None, 'rule': '{caulk_per} tube per frame'},
     ]},
    {'id': 'partition_stall', 'name': 'Toilet partition: {stall}', 'trade': 'specialties', 'measure': 'count', 'primary': 'stall',
     'detect': r'toilet partition|stall|urinal screen', 'params': {},
     'components': [{'key': 'stall', 'role': 'partition', 'find': ['toilet partition', 'stall', 'urinal screen'], 'basis': 'count', 'cover': per_each(lambda p: 1.0), 'rule': '1 each'}]},
]

RECIPES += [
    {'id': 'door_pair', 'name': 'Pair of doors: {door}, {frame}', 'trade': 'doors', 'measure': 'count', 'primary': 'frame',
     'detect': r'\bpair\b|\b(?:60|68|72)[67]0\b', 'params': {'leaves': P(2, 'Door leaves', 'leaves'), 'hinges': P(1.5, 'Hinges', 'pairs per leaf (3 hinges)')},
     'components': [
         {'key': 'frame', 'role': 'frame', 'find': ['hollow metal frame pair', 'frame pair', 'frame'], 'prefer': r'pair|\b(?:60|68|72)[67]0\b', 'basis': 'count',
          'cover': per_each(lambda p: 1.0), 'rule': '1 per opening'},
         {'key': 'door', 'role': 'door', 'find': ['hollow metal door', 'wood door', 'door'], 'avoid': r'frame|closer|stop|hardware|paint|seal|sweep|set\b', 'like_primary': True, 'basis': 'count',
          'cover': lambda p, u, n: 1.0 / p['leaves'] if _u(u) in ('ea', '') else None, 'rule': '{leaves} leaves per opening'},
         {'key': 'hinge', 'role': 'hardware', 'find': ['hinge'], 'basis': 'count', 'optional': True,
          'cover': lambda p, u, n: 1.0 / (p['hinges'] * p['leaves']) if _u(u) == 'pair' else (1.0 / (p['hinges'] * p['leaves'] * 2) if _u(u) == 'ea' else None),
          'rule': '{hinges} pair per leaf'},
         {'key': 'panic', 'role': 'hardware', 'find': ['rim panic device', 'panic device', 'exit device'], 'basis': 'count', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['leaves'] if _u(u) in ('ea', '') else None, 'rule': 'one per leaf'},
         {'key': 'closer', 'role': 'hardware', 'find': ['door closer', 'closer'], 'basis': 'count', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['leaves'] if _u(u) in ('ea', '') else None, 'rule': 'one per leaf'},
     ]},
]

RECIPES += [
    {'id': 'head_drop', 'name': 'Sprinkler head with drop: {head}', 'trade': 'fire sprinkler', 'measure': 'count', 'primary': 'head',
     'detect': r'sprinkler head|pendent|upright|sidewall', 'params': {'drop_lf': P(6, 'Pipe per head (drop and arm-over)', 'LF')},
     'components': [
         {'key': 'head', 'role': 'head', 'find': ['pendent sprinkler head', 'sprinkler head'], 'prefer': r'pendent', 'basis': 'count',
          'cover': per_each(lambda p: 1.0), 'rule': '1 each'},
         {'key': 'pipe', 'role': 'pipe', 'find': ['black steel pipe 1 inch', 'sprinkler pipe', 'pipe'], 'prefer': r'\b1\s*(?:"|in)',
          'avoid': r'\b(?:2|2-1/2|3|4|6)\s*(?:"|in)', 'basis': 'count', 'optional': True,
          'cover': lambda p, u, n: 1.0 / p['drop_lf'] if _u(u) == 'lf' else None, 'rule': '{drop_lf} LF per head'},
     ]},
]


def _len_from_dims(name):
    """The length of a lumber piece named by its dimensions ("2x10x16" -> 16)."""
    m = re.search(r'\b\d{1,2}x\d{1,2}x(\d{1,2})\b', str(name or ''), re.I)
    return float(m.group(1)) if m else None


BAR_LB = {'3': 0.376, '4': 0.668, '5': 1.043, '6': 1.502, '7': 2.044, '8': 2.670, '9': 3.400, '10': 4.303, '11': 5.313}


def _bar_lb(name):
    m = re.search(r'#\s*(\d{1,2})\b', str(name or ''))
    return BAR_LB.get(m.group(1)) if m else None


def _piece_ft(name):
    m = re.search(r"(\d{1,3})\s*(?:'|ft\b)", str(name or ''))
    return float(m.group(1)) if m else None


def _roll_sf(name):
    m = re.search(r"(\d{1,2})\s*'?\s*x\s*(\d{2,3})\s*'", str(name or ''))
    return float(m.group(1)) * float(m.group(2)) if m else None


def read_params(recipe, texts):
    """The recipe's parameters as stated in item or bid names (`texts`), else their defaults.
    Returns {key: {'value', 'label', 'unit', 'read': bool, 'from': text}}."""
    out = {}
    for key, spec in recipe['params'].items():
        value, source = spec['default'], ''
        for text in texts:
            t = str(text or '')
            for rx in spec['read']:
                if isinstance(rx, tuple):
                    pattern, fixed = rx
                    if re.search(pattern, t, re.I):
                        value, source = fixed, t
                        break
                else:
                    m = re.search(rx, t, re.I)
                    if m:
                        try:
                            value, source = float(m.group(1)), t
                        except (TypeError, ValueError):
                            continue
                        break
            if source:
                break
        out[key] = {'value': value, 'label': spec['label'], 'unit': spec['unit'], 'read': bool(source), 'from': source[:160]}
    return out


def _more():
    """The division modules' recipes; a later recipe with an id already used replaces the earlier one."""
    import importlib
    out = []
    for name in ('assembly_recipes_divs', 'assembly_recipes_a', 'assembly_recipes_b', 'assembly_recipes_c', 'assembly_recipes_d',
                 'assembly_recipes_e', 'assembly_recipes_f', 'assembly_recipes_g', 'assembly_recipes_h'):
        try:
            mod = importlib.import_module(name)
        except ModuleNotFoundError as exc:
            if exc.name == name:
                continue
            raise
        out += list(getattr(mod, 'RECIPES', []))
    return out


def _by_id(recipes):
    seen = {}
    for r in recipes:
        old = seen.get(r['id'])
        if old is not None:
            r = _keep_dropped_parts(old, r)
        seen[r['id']] = r
    return list(seen.values())


def _keep_dropped_parts(old, new):
    """A fuller recipe that replaces an older one keeps the older one's crew and sub parts (stud labor, board labor)
    it does not have itself, when they still run with the new recipe's settings: the company's own labor prices are
    part of what the assembly costs."""
    have = {c['key'] for c in new['components']}
    pv = {k: v['default'] for k, v in new['params'].items()}
    extra = []
    for c in old['components']:
        if c['key'] in have or c.get('role') not in ('labor', 'subcontract') and not c['key'].endswith('_labor'):
            continue
        try:
            for unit in ('hr', 'sf', 'lf', 'ea'):
                c['cover'](pv, unit, 'x')
        except Exception:   # noqa: BLE001 - it needs a setting the new recipe does not have
            continue
        extra.append(c)
    return dict(new, components=list(new['components']) + extra) if extra else new


RECIPES = _by_id(RECIPES + _more())
