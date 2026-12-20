"""Assembly recipes for divisions 13 special construction (pre-engineered metal buildings, insulated metal panel walls,
cold storage rooms), 31 earthwork (building pads, structural fill, erosion blankets, underdrains, rock and trench
excavation), 05 miscellaneous metals (pipe and wall rails, ladders, lintels, embeds, bollards, pan stairs, canopies) and
21 fire suppression (heads on arm-overs and flex drops, branch lines, mains, risers, FDC, standpipes, dry systems,
hangers and seismic bracing), as an estimator in each trade builds them.

Same compact form as `assembly_recipes_divs` and `assembly_recipes_b`: each part says how much of what one unit of the
assembly takes, with the usual waste already in the amount, and the rule beside it says how that figure was reached.
Parameters an estimator changes (spacing, depth, span, panel width, tons per CY) are recipe parameters, read from item
and bid names where a name carries them.

Rentals ("per day", "rental") are only ever the rental allowance parts that ask for them, never a permanent part, and a
rental part only takes an item rented by the day, week or month (or named "per day").

A recipe id that already exists in an older module is written here again in a fuller version with the same measure and
the same parameter meanings, and replaces it: ra_building_pad, select_fill, guardrail, rail, ra_roof_ladder,
ra_masonry_lintel, embed, ra_bollard, pan_stair, rc_walk_in_cooler_panels, sprinkler_branch, rc_sprinkler_main,
rc_sprinkler_riser, fdc, rc_dry_pipe_system, rc_sprinkler_head_drop. The other ids start with rf_.
"""
from __future__ import annotations

import math
import re

from assembly_recipes_b import _CT, C, R, each, fast
from assembly_recipes_divs import _LB, _LEN, P, _u, need, units_needed

# ── what parts must never take ───────────────────────────────────────────────────────────────────────────────────────
RENT = r'rental|\brent(?:ed)?\b|per day|/ ?day\b|\bdaily\b|\bweekly\b|\bmonthly\b|per week|per month'
ELEC = (r'\bemt\b|conduit|\bthhn\b|\bthwn\b|romex|\bnm-?b\b|\bmc cable|receptacle|breaker|j[- ]?box|junction box|wire nut|'
        r'electrical|\bawg\b|liquid ?tight|\bfmc\b|cable tray|luminaire|light fixture|lighting|data cable|cat ?6')
CONC_AVOID = (r'block|cmu|mix 80|\bbags?\b|pump|\bform|sealer|cur(?:e|ing)\b|grout|admix|precast|pipe|\bsaw|mortar|post mix|'
              r'sack|fiber mesh|patch|repair|bonding')
SCREW_AVOID = r'drywall|wood|deck screw|tapcon|concrete screw|\blag\b|stud|trim head|cabinet|machine screw|sheet ?rock|' + RENT
SEAL_AVOID = r'firestop|fire stop|backer|primer|remover|roof coating|driveway|asphalt|' + RENT
PUMP_AVOID = (r'sump|fire pump|jockey|elevator|sewage|ejector|grinder|well pump|circulat|booster|condensate|heat pump|pool|'
              r'fountain|concrete pump|pump truck|boom')
SPR_FIT_AVOID = r'pvc|cpvc|copper|pex|dwv|abs\b|cast iron|no[- ]?hub|galvanized|\bgas\b|ductile|irrigation|' + ELEC
STEEL_FIT_AVOID = r'sprinkler|grooved|threaded|pvc|copper|dwv|conduit|\bemt\b|cross tee|main tee|t-?bar|chain link|' + RENT
NO_LADDER_BUMPER = r'dock|bumper|pit ladder'
BIG_PIPE = r'\b(?:2-1/2|[3-9]|1[0-2])\s*(?:"|in\b|inch)'          # a main, not a branch line or arm-over

_WXL = re.compile(r"(\d+(?:\.\d+)?)(?![\d.])\s*(?:'|ft|feet)?\s*[x×]\s*(\d+(?:\.\d+)?)(?![\d.])\s*(?:'|ft\b|feet|lf\b)?"
                  r"(?!\s*(?:\"|in\b|inch|mil\b|ga\b))", re.I)
_SYD = re.compile(r'(\d[\d,]*(?:\.\d+)?)\s*(?:sy|sq\.? ?yds?|square yards?)\b', re.I)
DAYS = {'day': 1.0, 'week': 5.0, 'month': 22.0}


# ── how parts are bought ─────────────────────────────────────────────────────────────────────────────────────────────
def _v(x, p):
    return x(p) if callable(x) else x


def pcs(count, per_k=None):
    """Fasteners and small parts, `count` pieces per unit of measure: each, per C (100), per M (1000), a box with its
    count in the name, or by the pound (`per_k` lb per 1000)."""
    base = fast(count, per_k)

    def cover(p, unit, name):
        c, u = _v(count, p), _u(unit)
        if not c:
            return None
        if u == 'c':
            return 100.0 / c
        if u in ('m', 'mpcs'):
            return 1000.0 / c
        return base(p, unit, name)
    return cover


def tube(count):
    """Sealant by the tube, cartridge or sausage (`count` per unit of measure), or a case with its count in the name."""
    def cover(p, unit, name):
        c, u = _v(count, p), _u(unit)
        if not c:
            return None
        if u in ('ea', 'tube', 'cartridge', 'sausage', 'each', ''):
            return 1.0 / c
        if u in ('box', 'bx', 'case', 'carton'):
            m = _CT.search(str(name or ''))
            if m:
                return float((m.group(1) or m.group(2) or m.group(3)).replace(',', '')) / c
        return None
    return cover


def lin(lf, joint=None, plf=None):
    """A linear product: per LF / CLF, a stick or piece whose length is in its name, a stick of `joint` ft (a parameter
    name or a number) when the name gives none, a roll or coil with its LF in the name, or by weight at `plf` lb per ft."""
    def cover(p, unit, name):
        a, u, n = _v(lf, p), _u(unit), str(name or '')
        if not a:
            return None
        if u in ('lf', 'ft'):
            return 1.0 / a
        if u == 'clf':
            return 100.0 / a
        if u in ('stick', 'length', 'piece', 'ea', '', 'roll', 'coil', 'box'):
            m = _LEN.search(n)
            if m and float(m.group(1)) >= 2:
                return float(m.group(1)) / a
            got = units_needed(a, 'lf', unit, name)
            if got:
                return 1.0 / got
            j = p.get(joint) if isinstance(joint, str) else joint
            if j and u in ('stick', 'length', 'piece', 'ea', ''):
                return j / a
        if plf and u in ('lb', 'ton', 'cwt'):
            w = _v(plf, p)
            return {'lb': 1.0, 'ton': 2000.0, 'cwt': 100.0}[u] / (a * w) if w else None
        return None
    return cover


def area(sf):
    """An area product: per SF / SY / SQ / MSF, a sheet, or a roll sized W x L in its name ("12.5x360", "8' x 112.5'",
    "500 SY roll")."""
    def cover(p, unit, name):
        a = _v(sf, p)
        if not a:
            return None
        got = units_needed(a, 'sf', unit, name)
        if got:
            return 1.0 / got
        u, s = _u(unit), str(name or '')
        if u not in ('roll', 'ea', '', 'bundle', 'carton', 'sheet', 'piece', 'box'):
            return None
        m = _SYD.search(s)
        if m:
            return float(m.group(1).replace(',', '')) * 9.0 / a
        for m in _WXL.finditer(s):
            w, length = float(m.group(1)), float(m.group(2))
            if 2 <= w <= 30 and length >= 20:
                return w * length / a
        return None
    return cover


def weight(lb):
    """Steel bought by weight: `lb` per unit of measure, per lb, cwt or ton."""
    def cover(p, unit, name):
        w, u = _v(lb, p), _u(unit)
        if not w:
            return None
        return {'lb': 1.0, 'cwt': 100.0, 'ton': 2000.0}.get(u, 0) / w or None
    return cover


def by_lb(lb):
    """A product bought by weight: `lb` per unit of measure, per lb, cwt or ton, or a bag or pail with its weight in
    the name ("50 lb bag")."""
    def cover(p, unit, name):
        a, u = _v(lb, p), _u(unit)
        if not a:
            return None
        if u in ('lb', 'cwt', 'ton'):
            return {'lb': 1.0, 'cwt': 100.0, 'ton': 2000.0}[u] / a
        m = _LB.search(str(name or ''))
        if m and u in ('bag', 'pail', 'bucket', 'box', 'ea', '', 'sack', 'drum'):
            return float(m.group(1)) / a
        return None
    return cover


def tons(cy, tpc):
    """Stone or fill: `cy` CY per unit of measure, bought by the ton at `tpc` tons per CY (a parameter name) or by the CY."""
    def cover(p, unit, name):
        c, u = _v(cy, p), _u(unit)
        if not c:
            return None
        if u == 'ton':
            return 1.0 / (c * p[tpc])
        if u in ('cy', 'lcy'):
            return 1.0 / c
        if u == 'cf':
            return 1.0 / (c * 27.0)
        return None
    return cover


def rental(days):
    """A rental allowance: `days` of rental per unit of measure, rented by the day, week (5 days), month (22 days) or
    hour (8 per day), or an item named per day / per week / per month."""
    def cover(p, unit, name):
        d, u, n = _v(days, p), _u(unit), str(name or '')
        if not d:
            return None
        if u in DAYS:
            return DAYS[u] / d
        if u == 'hr':
            return 1.0 / (8.0 * d)
        if u in ('ea', ''):
            if re.search(r'per day|/ ?day\b|\bdaily\b', n, re.I):
                return 1.0 / d
            if re.search(r'per week|\bweekly\b', n, re.I):
                return 5.0 / d
            if re.search(r'per month|\bmonthly\b', n, re.I):
                return 22.0 / d
        return None
    return cover


def first(*fns):
    def cover(p, unit, name):
        for fn in fns:
            got = fn(p, unit, name)
            if got:
                return got
        return None
    return cover


def closure(lf_amount):
    """Foam closures: per LF, or each piece covering one panel width ({cw}" of panel)."""
    def piece(p, unit, name):
        if _u(unit) not in ('ea', '', 'piece'):
            return None
        a = _v(lf_amount, p)
        return (p['cw'] / 12.0) / a if a else None
    return first(lin(lf_amount), piece)


# ── shared parameter readers ─────────────────────────────────────────────────────────────────────────────────────────
HEIGHT_READ = (r"(\d{1,2}(?:\.\d)?)\s*(?:'|ft\b|foot|feet)\s*(?:high|tall|ht|wall|ladder)", r"(?:height|ht)\s*(?:of\s*)?(\d{1,2})\s*(?:'|ft)")
DEPTH_READ = (r"(\d{1,2}(?:\.\d)?)\s*(?:'|ft\b|foot|feet)\s*(?:deep|depth)",)
STONE_READ = (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:of\s*)?(?:crushed\s*)?(?:stone|gravel|aggregate|base|dga|#57)',)
EAVE_READ = (r"(\d{1,2})\s*(?:'|ft)\s*eave", r"eave\s*(?:height\s*)?(?:of\s*)?(\d{1,2})")
CW_READ = (r'(\d{2})\s*(?:"|in(?:ch)?)\s*(?:cover|coverage|wide|panel|net)',)
SIZE_READ = r'(\d(?:-1/2)?)\s*(?:"|in(?:ch)?)\s*'


def _frame_lines(p):
    return p['length'] / p['bay'] + 1.0


def _floor(p):
    return p['length'] * p['span']


RECIPES = [
    # ══ 13 special construction: pre-engineered metal buildings ══════════════════════════════════════════════════════
    R('rf_pemb_frame_roof', 'Metal building frames and roof per SF of floor: {frame}', 'special construction', 'area',
      r'primary frame|rigid frame|clear ?span frame|pre[- ]?engineered (?:metal )?building|\bpemb\b|metal building (?:package|frame|system)',
      [
          ('frame', ['pemb primary frame', 'primary rigid frame', 'rigid frame', 'clear span frame', 'primary frame',
                     'metal building frame', 'metal building package', 'pre-engineered building package'], None, 'ea',
           'interior rigid frames: {length} / {bay} - 1 frame lines on a {span} x {length} ft floor; by weight about {psf} lb '
           'per SF of floor; a package priced per SF covers 1 SF',
           C(first(need(lambda p: (p['length'] / p['bay'] - 1.0) / _floor(p), 'ea'), weight(lambda p: p['psf']),
                   need(1.0, 'sf')),
             avoid=r'panel|insulation|screw|bolt|anchor|trim|gutter|purlin|girt|endwall|end wall|door|window|' + RENT)),
          ('endwall', ['endwall frame', 'end wall frame', 'bearing frame', 'endwall column'], None, 'ea',
           'two endwall frames per building ({span} x {length} ft)',
           C(need(lambda p: 2.0 / _floor(p), 'ea'), avoid=r'trim|panel|girt|' + RENT)),
          ('purlin', ['z purlin', 'purlin', 'c purlin', 'roof purlin'], None, 'lf',
           'purlin lines at {purlin_ft} ft across the {span} ft roof ({rf} x slope) + one, the length of the building, '
           '+5% laps; or by weight at {plf} lb per ft',
           C(lin(lambda p: (p['span'] * p['rf'] / p['purlin_ft'] + 1.0) / p['span'] * 1.05, plf=lambda p: p['plf']),
             avoid=r'clip|brace|bolt|screw|' + RENT)),
          ('brace', ['flange brace', 'purlin flange brace'], None, 'ea',
           'a flange brace pair at every other purlin on each interior frame',
           C(need(lambda p: (p['span'] * p['rf'] / p['purlin_ft']) * (p['length'] / p['bay'] - 1.0) / _floor(p), 'ea'))),
          ('xbrace', ['cable bracing', 'rod bracing', 'brace rod', 'x-bracing', 'wind bracing'], None, 'ea',
           'two braced bays, X rods in four panels across the span: 16 rods per building',
           C(first(need(lambda p: 16.0 / _floor(p), 'ea'),
                   lin(lambda p: 16.0 * math.hypot(p['bay'], p['span'] / 4.0) / _floor(p))),
             avoid=r'sway|sprinkler|seismic|pipe|flange|' + RENT)),
          ('panel', ['pemb roof panel', 'metal roof panel', 'r-panel roof', 'pbr panel', 'roof panel', 'standing seam roof panel'], None, 'lf',
           'roof area = floor x {rf}; panel LF = roof SF x 12 / {cw}" cover + 3% end laps; per SF + 5%',
           C(first(lin(lambda p: p['rf'] * 12.0 / p['cw'] * 1.03), need(lambda p: p['rf'] * 1.05, 'sf')),
             avoid=r'wall|liner|insulat|trim|ridge|closure|screw|clip|skylight|' + RENT)),
          ('ridge', ['ridge cap', 'metal ridge cap', 'ridge flashing'], None, 'lf', 'one ridge the length of the building + 5% laps',
           C(lin(lambda p: 1.05 / p['span']), avoid=r'shingle|vent|bundle|hip and ridge|closure|' + RENT)),
          ('eave', ['eave trim', 'eave flashing', 'eave drip'], None, 'lf', 'both eaves + 5% laps',
           C(lin(lambda p: 2.0 * 1.05 / p['span']), avoid=r'strut|' + RENT)),
          ('rake', ['rake trim', 'gable trim', 'rake flashing'], None, 'lf', 'four rake runs ({span} ft x {rf} each pair) + 5%',
           C(lin(lambda p: 2.0 * p['rf'] / p['length'] * 1.05))),
          ('gutter', ['eave gutter', 'box gutter', 'pemb gutter', 'gutter'], None, 'lf', 'gutter along both eaves + 5%',
           C(lin(lambda p: 2.0 * 1.05 / p['span']), avoid=r'hanger|strap|downspout|guard|end cap|elbow|screen|' + RENT)),
          ('downspout', ['downspout', 'rain leader'], None, 'lf', 'one {eave} ft downspout per {ds_ft} ft of gutter + 5%',
           C(lin(lambda p: 2.0 / (p['ds_ft'] * p['span']) * p['eave'] * 1.05), avoid=r'strap|elbow|bracket|outlet|' + RENT)),
          ('strap', ['gutter strap', 'gutter bracket', 'gutter hanger'], None, 'ea', 'gutter straps at 36"',
           C(pcs(lambda p: 2.0 / p['span'] / 3.0))),
          ('closure', ['inside closure', 'outside closure', 'foam closure', 'closure strip'], None, 'lf',
           'inside closures at both eaves, outside closures both sides of the ridge + 5%',
           C(closure(lambda p: 4.0 * 1.05 / p['span']))),
          ('screw', ['roof panel screw', 'self-drilling roofing screw', 'panel screw', 'self-drilling screw with washer', 'tek screw'], None, 'ea',
           'four screws per {cw}" panel at each purlin ({purlin_ft} ft) + 10%; sold each, per C or by the box',
           C(pcs(lambda p: p['rf'] * (4.0 * 12.0 / p['cw']) / p['purlin_ft'] * 1.10), avoid=SCREW_AVOID + r'|lap|stitch')),
          ('stitch', ['stitch screw', 'lap screw', 'lap tek', 'trim screw'], None, 'ea',
           'side-lap stitch screws at 20" and trim screws 2 per ft of ridge, eave, rake and gutter + 10%',
           C(pcs(lambda p: ((12.0 / p['cw']) * 0.6 * p['rf'] + 2.0 * (5.0 / p['span'] + 2.0 * p['rf'] / p['length'])) * 1.10),
             avoid=SCREW_AVOID)),
          ('tape', ['tape mastic', 'butyl tape', 'butyl sealant tape', 'tape sealant'], None, 'lf',
           'mastic at both eaves and both sides of the ridge, and at side laps when {side} = 1, + 5%',
           C(lin(lambda p: (4.0 / p['span'] + p['side'] * p['rf'] * 12.0 / p['cw']) * 1.05), avoid=r'duct|electrical|' + RENT)),
          ('seal', ['urethane sealant', 'polyurethane sealant', 'roofing sealant', 'trim sealant'], None, 'ea',
           'a tube per 25 LF of ridge, eave, rake and gutter laps',
           C(tube(lambda p: (5.0 / p['span'] + 2.0 * p['rf'] / p['length']) / 25.0), avoid=SEAL_AVOID)),
          ('insul', ['vapor faced insulation', 'metal building insulation', 'faced blanket insulation', 'laminated blanket insulation',
                     'blanket insulation'], None, 'sf', 'roof area ({rf} x floor) + 5% for tabs and laps',
           C(area(lambda p: p['rf'] * 1.05), prefer=r'\b6\b|r-?19|r-?25',
             avoid=r'pipe|duct|board|rigid|spray|tape|pin|wall|batt|blown|' + RENT)),
          ('insul_tape', ['insulation tape', 'facing tape', 'insulation patch tape', 'double sided tape'], None, 'lf',
           'facing seams every 6 ft + 5%', C(lin(lambda p: p['rf'] / 6.0 * 1.05), avoid=r'duct tape|electrical|butyl|mastic')),
          ('rod', ['anchor rod', 'anchor bolt', 'f1554 anchor rod', 'column anchor bolt'], None, 'ea',
           '{rods} rods at each of 2 columns per frame line, plus endwall posts at {ew_col} ft',
           C(pcs(lambda p: (_frame_lines(p) * 2.0 * p['rods'] + 2.0 * max(p['span'] / p['ew_col'] - 1.0, 0.0) * 2.0) / _floor(p)),
             avoid=r'wedge|sleeve|epoxy|screw|sill|adhesive|strap|j-?bolt 1/2|' + RENT)),
      ], {'span': P(60, 'Building width (frame span)', 'ft', (r"(\d{2,3})\s*(?:'|ft)\s*(?:clear\s*)?span", r"(\d{2,3})\s*(?:'|ft)?\s*x\s*\d{2,3}\s*(?:'|ft)")),
          'length': P(150, 'Building length', 'ft', (r"\d{2,3}\s*(?:'|ft)?\s*x\s*(\d{2,3})\s*(?:'|ft)",)),
          'bay': P(25, 'Bay spacing', 'ft', (r"(\d{2})\s*(?:'|ft)\s*bays?", r"bays?\s*(?:@|at)\s*(\d{2})")),
          'eave': P(18, 'Eave height', 'ft', EAVE_READ),
          'purlin_ft': P(5, 'Purlin spacing', 'ft', (r"purlins?\s*(?:@|at)\s*(\d(?:\.\d)?)\s*(?:'|ft)",)),
          'cw': P(36, 'Roof panel cover width', 'in', CW_READ),
          'rf': P(1.03, 'Roof area per SF of floor (slope and overhang)', 'SF'),
          'psf': P(2.5, 'Primary frame steel', 'lb per SF'), 'plf': P(3.4, 'Purlin weight', 'lb per ft'),
          'rods': P(4, 'Anchor rods per column', 'EA'), 'ew_col': P(20, 'Endwall column spacing', 'ft'),
          'ds_ft': P(40, 'Gutter per downspout', 'ft'), 'side': P(1, 'Mastic at side laps (1 yes, 0 no)', '')}),

    R('rf_pemb_wall', 'Metal building wall {eave} ft eave: {panel}', 'special construction', 'linear',
      r'pemb wall|metal building wall|wall panel|\bpbr\b|r-panel wall|wall girt|\bgirt\b', [
          ('panel', ['pemb wall panel', 'metal wall panel', 'r-panel wall', 'pbr wall panel', 'wall panel'], None, 'lf',
           'panel LF = {eave} ft eave x 12 / {cw}" cover + 3%; per SF: eave x 1.05',
           C(first(lin(lambda p: p['eave'] * 12.0 / p['cw'] * 1.03), need(lambda p: p['eave'] * 1.05, 'sf')),
             avoid=r'roof|insulat|trim|closure|screw|liner|clean ?room|cooler|freezer|cold storage|foam|\bimp\b|\bfrp\b|acoustic|wainscot|' + RENT)),
          ('girt', ['z girt', 'c girt', 'wall girt', 'girt'], None, 'lf',
           'girt rows at about {girt_ft} ft up a {eave} ft wall + 5% laps; or by weight at {plf} lb per ft',
           C(lin(lambda p: max(1.0, round((p['eave'] - 1.0) / p['girt_ft'])) * 1.05, plf=lambda p: p['plf']),
             avoid=r'clip|screw|' + RENT)),
          ('strut', ['eave strut'], None, 'lf', 'eave strut on the sidewalls: about half the perimeter + 3%',
           C(lin(0.5 * 1.03), avoid=RENT)),
          ('base', ['base angle', 'base channel', 'base member'], None, 'lf', 'base angle along the wall + 5%',
           C(lin(1.05), avoid=r'trim|flashing|' + RENT)),
          ('base_trim', ['base trim', 'base flashing', 'base drip'], None, 'lf', 'base trim along the wall + 5%', C(lin(1.05))),
          ('corner', ['outside corner trim', 'corner trim', 'corner flashing'], None, 'lf',
           'four {eave} ft corners in a {perim} ft perimeter + 5%', C(lin(lambda p: 4.0 * p['eave'] / p['perim'] * 1.05))),
          ('clip', ['girt clip', 'girt connection clip'], None, 'ea', 'one clip at each column ({bay} ft bays) per girt row',
           C(pcs(lambda p: max(1.0, round((p['eave'] - 1.0) / p['girt_ft'])) / p['bay']))),
          ('screw', ['wall panel screw', 'self-drilling screw with washer', 'panel screw', 'tek screw'], None, 'ea',
           'four screws per {cw}" panel at each girt row, the base and the eave + 10%; each, per C or by the box',
           C(pcs(lambda p: (max(1.0, round((p['eave'] - 1.0) / p['girt_ft'])) + 2.0) * 4.0 * 12.0 / p['cw'] * 1.10),
             avoid=SCREW_AVOID + r'|lap|stitch')),
          ('stitch', ['stitch screw', 'lap screw', 'lap tek', 'trim screw'], None, 'ea',
           'side-lap stitch screws at 20" up each lap, trim screws 2 per ft + 10%',
           C(pcs(lambda p: ((12.0 / p['cw']) * p['eave'] * 0.6 + 2.0 * (2.0 + 4.0 * p['eave'] / p['perim'])) * 1.10), avoid=SCREW_AVOID)),
          ('insul', ['vapor faced insulation', 'metal building insulation', 'faced blanket insulation', 'blanket insulation'], None, 'sf',
           'wall area ({eave} ft x 1 LF) + 5% for tabs and laps',
           C(area(lambda p: p['eave'] * 1.05), prefer=r'\b4\b|r-?13|wall',
             avoid=r'pipe|duct|board|rigid|spray|tape|pin|roof|batt|blown|' + RENT)),
          ('closure', ['inside closure', 'foam closure', 'closure strip'], None, 'lf', 'closures at the base and the eave + 5%',
           C(closure(2.0 * 1.05))),
          ('tape', ['tape mastic', 'butyl tape', 'tape sealant'], None, 'lf', 'mastic at the base and the eave + 5%',
           C(lin(2.0 * 1.05), avoid=r'duct|electrical|' + RENT)),
          ('seal', ['urethane sealant', 'polyurethane sealant', 'trim sealant'], None, 'ea', 'a tube per 25 LF of base and corner trim',
           C(tube(lambda p: (2.0 + 4.0 * p['eave'] / p['perim']) / 25.0), avoid=SEAL_AVOID)),
          ('pin', ['powder actuated pin', 'concrete screw anchor', 'wedge anchor', 'expansion anchor'], None, 'ea',
           'base angle fastened to the slab at 24"', C(pcs(0.5), avoid=r'pemb|anchor rod|' + RENT)),
      ], {'eave': P(18, 'Eave height', 'ft', EAVE_READ + HEIGHT_READ), 'cw': P(36, 'Wall panel cover width', 'in', CW_READ),
          'girt_ft': P(7, 'Girt spacing', 'ft', (r"girts?\s*(?:@|at)\s*(\d(?:\.\d)?)\s*(?:'|ft)",)),
          'bay': P(25, 'Bay spacing', 'ft', (r"(\d{2})\s*(?:'|ft)\s*bays?",)), 'perim': P(420, 'Building perimeter', 'ft'),
          'plf': P(3.0, 'Girt weight', 'lb per ft')}),

    R('rf_imp_wall', 'Insulated metal panel wall: {panel}', 'special construction', 'area',
      r'insulated metal (?:wall )?panel|\bimp\b|foam[- ]core (?:wall )?panel|insulated wall panel|insulated panel wall', [
          ('panel', ['insulated metal wall panel', 'insulated metal panel', 'insulated wall panel', 'foam core wall panel'], None, 'sf',
           'wall area + 5% for cuts at openings and ends; by the LF of {pw}" panel: 12 / {pw} LF per SF + 5%',
           C(first(need(1.05, 'sf'), lin(lambda p: 12.0 / p['pw'] * 1.05)),
             avoid=r'roof|cooler|freezer|ceiling|floor|trim|clip|screw|sealant|' + RENT)),
          ('girt', ['z girt', 'c girt', 'wall girt', 'girt', 'sub girt', 'hat channel'], None, 'lf',
           'girts at {girt_ft} ft + 5% laps; or by weight at {plf} lb per ft',
           C(lin(lambda p: 1.0 / p['girt_ft'] * 1.05, plf=lambda p: p['plf']), avoid=r'clip|screw|' + RENT)),
          ('clip', ['imp clip', 'panel clip', 'concealed clip'], None, 'ea', 'one concealed clip at every girt on every {pw}" joint + 5%',
           C(pcs(lambda p: 12.0 / p['pw'] / p['girt_ft'] * 1.05), avoid=r'h-?clip|plywood|standing seam|girt clip')),
          ('screw', ['panel fastener', 'self-drilling screw', 'panel screw', 'tek screw'], None, 'ea',
           'two fasteners per clip plus base and head fasteners at 12" + 10%',
           C(pcs(lambda p: (2.0 * 12.0 / p['pw'] / p['girt_ft'] + 2.0 * 12.0 / p['pw'] / p['height']) * 1.10), avoid=SCREW_AVOID)),
          ('seal', ['panel joint sealant', 'butyl sealant', 'urethane sealant', 'silicone sealant'], None, 'ea',
           'a field bead in every vertical joint and at the trims: a tube per 25 LF + 10%',
           C(tube(lambda p: (12.0 / p['pw'] + 2.0 / p['height']) / 25.0 * 1.10), avoid=SEAL_AVOID)),
          ('tape', ['butyl tape', 'tape mastic', 'tape sealant'], None, 'lf', 'tape under the base and head trims + 5%',
           C(lin(lambda p: 2.0 / p['height'] * 1.05), avoid=r'duct|electrical|' + RENT)),
          ('base', ['base trim', 'sill trim', 'base flashing', 'base angle'], None, 'lf', 'base trim along a {height} ft wall + 5%',
           C(lin(lambda p: 1.0 / p['height'] * 1.05))),
          ('head', ['head trim', 'eave trim', 'parapet cap', 'top trim'], None, 'lf', 'head or parapet trim along the top + 5%',
           C(lin(lambda p: 1.0 / p['height'] * 1.05), avoid=r'door|window|' + RENT)),
          ('corner', ['outside corner trim', 'corner trim', 'corner flashing'], None, 'lf', 'four corners in a {perim} ft perimeter + 5%',
           C(lin(lambda p: 4.0 / p['perim'] * 1.05))),
          ('stitch', ['stitch screw', 'trim screw', 'lap tek'], None, 'ea', 'trim screws 2 per ft of base, head and corner trim + 10%',
           C(pcs(lambda p: 2.0 * (2.0 / p['height'] + 4.0 / p['perim']) * 1.10), avoid=SCREW_AVOID)),
          ('foam', ['spray foam sealant', 'canned foam', 'foam sealant', 'gap filler foam'], None, 'ea',
           'foam behind trims at the perimeter: a can per 50 LF',
           C(tube(lambda p: (2.0 / p['height'] + 4.0 / p['perim']) / 50.0), avoid=r'board|closure|' + RENT)),
      ], {'height': P(24, 'Wall height', 'ft', HEIGHT_READ), 'pw': P(42, 'Panel width', 'in', CW_READ),
          'girt_ft': P(6, 'Girt spacing', 'ft', (r"girts?\s*(?:@|at)\s*(\d(?:\.\d)?)\s*(?:'|ft)",)),
          'perim': P(400, 'Building perimeter', 'ft'), 'plf': P(3.0, 'Girt weight', 'lb per ft')}),

    # ── cold storage rooms ───────────────────────────────────────────────────────────────────────────────────────────
    R('rc_walk_in_cooler_panels', 'Cold storage panel wall: {panel}', 'special construction', 'area',
      r'(?:cooler|freezer|cold storage|walk-?in (?:cooler|freezer))\s+(?:wall\s+)?panel|cam[- ]?lock panel|insulated cooler wall', [
          ('panel', ['cold storage wall panel', 'insulated cooler panel', 'freezer panel', 'cooler panel', 'cam-lock panel'], None, 'sf',
           'wall area + 3% (panels are made to size)',
           C(need(1.03, 'sf'), avoid=r'door|floor|ceiling|trim|heater|curtain|screw|sealant|plug|cove|' + RENT)),
          ('cove', ['sanitary cove trim', 'cove trim', 'cove base trim', 'floor cove'], None, 'lf', 'sanitary cove at the floor + 5%',
           C(lin(lambda p: 1.0 / p['height'] * 1.05), avoid=r'rubber|vinyl|epoxy|resin|mortar')),
          ('channel', ['floor channel', 'floor u-channel', 'u channel', 'floor screed'], None, 'lf', 'U-channel the panels stand in + 5%',
           C(lin(lambda p: 1.0 / p['height'] * 1.05), avoid=r'strut|unistrut|' + RENT)),
          ('ceiling_trim', ['wall to ceiling trim', 'ceiling angle trim', 'ceiling trim', 'angle trim'], None, 'lf',
           'trim at the wall-ceiling joint + 5%', C(lin(lambda p: 1.0 / p['height'] * 1.05), avoid=r'acoustical|wall angle 12|grid')),
          ('corner', ['inside corner trim', 'outside corner trim', 'corner trim'], None, 'lf',
           'four {height} ft corners per {perim} ft box perimeter + 5%', C(lin(lambda p: 4.0 / p['perim'] * 1.05))),
          ('plug', ['cam lock hole plug', 'cam lock cap', 'hole plug', 'cam plug'], None, 'ea',
           'one plug per cam-lock: locks at {lock_in}" up each {pw}" joint + 5%',
           C(pcs(lambda p: 12.0 / p['pw'] * 12.0 / p['lock_in'] * 1.05))),
          ('seal', ['cam-lock sealant', 'cooler sealant', 'nsf silicone sealant', 'silicone sealant', 'butyl sealant'], None, 'ea',
           'a bead each face of every vertical joint and at the trims: a tube per 25 LF + 10%',
           C(tube(lambda p: (2.0 * 12.0 / p['pw'] + 3.0 / p['height']) / 25.0 * 1.10), avoid=SEAL_AVOID)),
          ('screw', ['stitch screw', 'trim screw', 'stainless trim screw', 'pop rivet'], None, 'ea',
           'trim fastened 2 per ft along cove, channel, ceiling and corner trims + 10%',
           C(pcs(lambda p: 2.0 * (3.0 / p['height'] + 4.0 / p['perim']) * 1.10), avoid=SCREW_AVOID)),
      ], {'height': P(12, 'Wall height', 'ft', HEIGHT_READ), 'pw': P(46, 'Panel width', 'in', CW_READ),
          'perim': P(160, 'Box perimeter', 'ft'), 'lock_in': P(24, 'Cam-lock spacing', 'in')}),

    R('rf_cold_storage_ceiling', 'Cold storage ceiling panels: {panel}', 'special construction', 'area',
      r'cooler ceiling|freezer ceiling|cold storage ceiling|insulated ceiling panel', [
          ('panel', ['cold storage ceiling panel', 'insulated ceiling panel', 'cooler ceiling panel', 'freezer ceiling panel'], None, 'sf',
           'ceiling area + 3%', C(need(1.03, 'sf'), avoid=r'wall|floor|door|trim|hanger|' + RENT)),
          ('hanger', ['ceiling panel hanger', 'mushroom hanger', 'panel hanger', 'ceiling hanger'], None, 'ea',
           'a hanger every {hang_ft} ft along each {pw}" panel', C(pcs(lambda p: 1.0 / (p['pw'] / 12.0 * p['hang_ft']))),
           ),
          ('rod', ['all thread rod 1/2', 'threaded rod 1/2', 'all thread rod', 'threaded rod'], None, 'lf',
           '{rod} ft of rod per hanger; 10 ft sticks', C(lin(lambda p: p['rod'] / (p['pw'] / 12.0 * p['hang_ft']), joint=10.0),
                                                           prefer=r'1/2', avoid=r'anchor|coupling|nut|' + RENT)),
          ('clamp', ['beam clamp', 'concrete insert', 'rod attachment'], None, 'ea', 'one structure attachment per hanger',
           C(pcs(lambda p: 1.0 / (p['pw'] / 12.0 * p['hang_ft'])), avoid=ELEC)),
          ('spline', ['ceiling spline', 'ceiling t-bar support', 'support channel'], None, 'lf',
           'a support spline at each {pw}" joint where the panels are spline-hung + 5%',
           C(lin(lambda p: 12.0 / p['pw'] * 1.05), avoid=r'acoustical|cross tee|main tee|grid|strut|' + RENT)),
          ('plug', ['cam lock hole plug', 'cam lock cap', 'hole plug', 'cam plug'], None, 'ea',
           'one plug per cam-lock at {lock_in}" + 5%', C(pcs(lambda p: 12.0 / p['pw'] * 12.0 / p['lock_in'] * 1.05))),
          ('seal', ['cam-lock sealant', 'cooler sealant', 'nsf silicone sealant', 'silicone sealant'], None, 'ea',
           'a bead in every joint: a tube per 25 LF + 10%', C(tube(lambda p: 12.0 / p['pw'] / 25.0 * 1.10), avoid=SEAL_AVOID)),
      ], {'pw': P(46, 'Panel width', 'in', CW_READ), 'hang_ft': P(8, 'Hanger spacing along a panel', 'ft'),
          'rod': P(4, 'Rod per hanger', 'ft'), 'lock_in': P(24, 'Cam-lock spacing', 'in')}),

    R('rf_cold_storage_door', 'Cold storage door {w}x{h}: {door}', 'special construction', 'count',
      r'cooler door|freezer door|cold storage door|insulated (?:swing|sliding|hinged) door', [
          ('door', ['cold storage door', 'freezer door', 'cooler door', 'insulated swing door', 'insulated sliding door'], 1, 'ea', 'one door',
           {'avoid': r'curtain|heater\b|heat (?:tape|cable|trace)|closer|gasket|hinge|handle|kick|threshold|strip|guard|light|switch|port|vent|panel|' + RENT}),
          ('heat', ['heated threshold', 'threshold heater', 'door frame heater', 'heater wire kit', 'door heater cable'], None, 'ea',
           'one heated threshold and frame heater kit (freezers), or by the foot around the frame (2 x {h} + {w} ft) + 5%',
           C(first(each(1), lin(lambda p: (2.0 * p['h'] + p['w']) * 1.05)), avoid=r'roof|gutter|pipe|' + ELEC)),
          ('curtain', ['strip curtain', 'strip door', 'pvc strip curtain'], None, 'ea', 'one strip curtain, or {w} x {h} ft + 10% by the SF',
           C(first(each(1), need(lambda p: p['w'] * p['h'] * 1.10, 'sf')))),
          ('closer', ['cooler door closer', 'spring hinge', 'door closer'], 1, 'ea', 'one closer or spring hinge set',
           {'avoid': ELEC}),
          ('kick', ['stainless kick plate', 'kick plate'], 1, 'ea', 'one kick plate'),
          ('bumper', ['door bumper', 'impact bumper', 'door guard'], 2, 'ea', 'impact guards each side of the opening',
           {'avoid': NO_LADDER_BUMPER}),
          ('relief', ['pressure relief port', 'pressure relief vent', 'freezer relief vent'], 1, 'ea', 'one heated relief port per freezer box',
           {'avoid': r'valve|sprinkler|water heater|t&p|' + ELEC}),
          ('seal', ['cooler sealant', 'nsf silicone sealant', 'silicone sealant'], None, 'ea', 'two tubes around the frame',
           C(tube(2), avoid=SEAL_AVOID)),
          ('bolt', ['through bolt', 'panel screw', 'stitch screw'], None, 'ea', 'twelve fasteners through the frame into the panel',
           C(pcs(12), avoid=SCREW_AVOID)),
      ], {'w': P(4, 'Door width', 'ft', (r"\b(\d{1,2})\s*(?:'|ft)\s*x",)), 'h': P(7, 'Door height', 'ft', (r"x\s*(\d{1,2})\s*(?:'|ft)",))}),

    R('rf_cold_storage_floor', 'Insulated cold storage floor: {board}', 'special construction', 'area',
      r'freezer floor|cooler floor|cold storage floor|under[- ]?slab insul|below[- ]slab insul|high[- ]density (?:xps|polystyrene|foam)|'
      r'(?:40|60|100) psi (?:xps|foam|board|insulation)', [
          ('board', ['high density xps', 'xps insulation board', 'extruded polystyrene board', 'underslab insulation', 'rigid insulation board'], None, 'sf',
           '{layers} staggered layers + 5% cuts', C(need(lambda p: p['layers'] * 1.05, 'sf'),
                                                     avoid=r'tape|adhesive|wall panel|roof|pipe|fastener|' + RENT)),
          ('vapor', ['vapor barrier 15 mil', 'vapor retarder', 'vapor barrier', 'poly sheeting 10 mil'], None, 'sf',
           'one vapor barrier under the boards + 15% laps and turn-ups', C(area(1.15), avoid=r'tape|boot|mastic|' + RENT)),
          ('slip', ['slip sheet', 'poly sheeting 6 mil', 'polyethylene sheeting 6 mil'], None, 'sf', 'slip sheet over the boards + 10%',
           C(area(1.10), avoid=r'tape|' + RENT)),
          ('tape', ['vapor barrier tape', 'seam tape', 'sheathing tape'], None, 'lf', 'seams of the vapor barrier and top layer: 0.4 LF per SF',
           C(lin(0.4 * 1.05), avoid=r'drywall|joint tape|paper|duct|butyl|electrical')),
          ('heat', ['underfloor heating cable', 'heating cable', 'glycol heating tubing', 'floor heat tubing'], None, 'lf',
           'freezer underfloor heat at {heat_oc}" on center + 5%', C(lin(lambda p: 12.0 / p['heat_oc'] * 1.05),
                                                                    avoid=r'roof|gutter|pipe trace|snow|' + ELEC)),
          ('concrete', ['ready-mix concrete 4000', 'ready-mix concrete', 'ready mix concrete', 'concrete 4000 psi'], None, 'cy',
           '{slab_in}" wear slab / 12 / 27 + 5%', C(need(lambda p: p['slab_in'] / 12.0 / 27.0 * 1.05, 'cy'), avoid=CONC_AVOID)),
          ('mesh', ['welded wire mesh', 'welded wire fabric', 'wwm', 'rebar #4'], None, 'sf',
           'mesh in the wear slab + 10% laps; or #4 at 12" each way: 1.47 lb per SF',
           C(first(need(1.10, 'sf'), need(1.47, 'lb')), avoid=r'chair|tie wire|silt|fence|backing|' + RENT)),
          ('chair', ['rebar chair', 'wire chair', 'slab bolster'], None, 'ea', 'one chair per 4 SF', C(pcs(0.25))),
      ], {'layers': P(2, 'Insulation layers', 'layers', (r'(\d)\s*layers?',)),
          'slab_in': P(5, 'Wear slab', 'in', (r'(\d)\s*(?:"|in(?:ch)?)\s*(?:wear\s*)?slab',)),
          'heat_oc': P(18, 'Heat cable or tube spacing', 'in')}),

    # ══ 31 earthwork ════════════════════════════════════════════════════════════════════════════════════════════════
    R('ra_building_pad', 'Building pad: {fill} under {stone_in}" {stone}', 'sitework', 'area',
      r'structural fill|select fill|engineered fill|building pad|borrow|import fill|pad stone', [
          ('fill', ['structural fill', 'select fill', 'engineered fill', 'gravel borrow', 'borrow', 'import fill'], None, 'ton',
           '{fill_in}" of fill below the stone, x {fill_factor} loose to compacted, at {fill_tpc} ton per CY',
           C(tons(lambda p: p['fill_in'] / 12.0 / 27.0 * p['fill_factor'], 'fill_tpc'), avoid=r'topsoil|pipe|bag|' + RENT)),
          ('stone', ['crushed stone', '#57 stone', 'aggregate base', 'dense graded aggregate', 'dga', 'crusher run'], None, 'ton',
           '{stone_in}" stone x {compact} compaction at {tpc} ton per CY',
           C(tons(lambda p: p['stone_in'] / 12.0 / 27.0 * p['compact'], 'tpc'),
             avoid=r'topsoil|sand\b|riprap|rip rap|bag|paver|block|wall|pipe|inlet|fence|' + RENT)),
          ('fabric', ['woven geotextile', 'geotextile separator', 'separation fabric', 'geotextile fabric'], None, 'sf',
           'woven geotextile under the stone + 10% laps (rolls by W x L)', C(area(1.10), avoid=r'silt|drain|sock|non-?woven|' + RENT)),
          ('grid', ['biaxial geogrid', 'geogrid', 'triaxial geogrid'], None, 'sf', '{grid} layer(s) where the geotech report calls for it, + 10% laps',
           C(area(lambda p: p['grid'] * 1.10), avoid=RENT)),
          ('lime', ['hydrated lime', 'quicklime', 'soil stabilization lime', 'lime kiln dust'], None, 'ton',
           '4% of a 12" subgrade at 110 lb per CF when stabilization is specified',
           C(need(0.04 * 110.0 / 2000.0, 'ton'), avoid=r'agricultural|pelletized|' + RENT)),
          ('roller', ['vibratory roller rental', 'smooth drum roller rental', 'roller rental', 'compactor rental'], None, 'day',
           'roller rental allowance: one day per {sf_day} SF of each {lift_in}" lift',
           C(rental(lambda p: ((p['fill_in'] + p['stone_in']) / p['lift_in']) / p['sf_day']), avoid=r'trench|plate|jumping|paint')),
      ], {'fill_in': P(12, 'Structural fill depth', 'in'), 'stone_in': P(6, 'Stone cap depth', 'in', STONE_READ),
          'tpc': P(1.45, 'Stone', 'ton per CY'), 'compact': P(1.15, 'Stone compaction factor', ''),
          'fill_tpc': P(1.4, 'Fill', 'ton per CY'), 'fill_factor': P(1.25, 'Fill loose to compacted', ''),
          'grid': P(1, 'Geogrid layers', 'layers'), 'lift_in': P(8, 'Lift thickness', 'in'),
          'sf_day': P(15000, 'Rolled per day per lift', 'SF')}),

    R('select_fill', 'Structural fill placed and compacted: {fill}', 'sitework', 'volume',
      r'select fill|borrow|structural fill|engineered fill|import fill|common fill', [
          ('fill', ['structural fill', 'select fill', 'engineered fill', 'gravel borrow', 'borrow', 'import fill'], None, 'ton',
           'each CY in place takes {factor} CY loose at {tpc} ton per CY',
           C(tons(lambda p: p['factor'], 'tpc'), avoid=r'topsoil|pipe|bag|' + RENT)),
          ('fabric', ['geotextile separator', 'woven geotextile', 'geotextile', 'separator fabric'], None, 'sf',
           'one layer at the subgrade of a {depth} ft fill: 27 / {depth} SF per CY + 10% laps',
           C(area(lambda p: 27.0 / p['depth'] * 1.10), avoid=r'silt|sock|' + RENT)),
          ('grid', ['biaxial geogrid', 'geogrid', 'triaxial geogrid'], None, 'sf',
           'geogrid allowance: {grid_layers} layer(s) through the fill where specified, + 10% laps',
           C(area(lambda p: 27.0 / p['depth'] * p['grid_layers'] * 1.10), avoid=RENT)),
          ('roller', ['vibratory roller rental', 'smooth drum roller rental', 'roller rental', 'compactor rental'], None, 'day',
           'roller rental allowance: one day per {cy_day} CY placed', C(rental(lambda p: 1.0 / p['cy_day']), avoid=r'trench|plate|jumping')),
          ('pump', ['dewatering pump rental', 'trash pump rental', 'submersible pump rental', 'pump rental'], None, 'day',
           'dewatering allowance: {pump_days} pump-days per 1,000 CY', C(rental(lambda p: p['pump_days'] / 1000.0), avoid=PUMP_AVOID)),
          ('hose', ['discharge hose', 'lay flat hose', 'suction hose'], None, 'lf', 'discharge hose allowance: 100 ft per 1,000 CY',
           C(lin(0.1), avoid=r'fire hose|garden|hose valve|hose bibb|' + RENT)),
          ('silt', ['silt fence', 'sediment control fence'], None, 'lf',
           'silt fence around a {fill_area} SF fill area, {depth} ft deep, + 5%',
           C(lin(lambda p: 4.0 * math.sqrt(p['fill_area']) * 1.05 / (p['fill_area'] * p['depth'] / 27.0)), avoid=r'stake|post|' + RENT)),
          ('test', ['compaction test', 'density test', 'nuclear density test'], None, 'ea',
           'one density test per 2,500 SF of each {lift_in}" lift', C(each(lambda p: 27.0 / (2500.0 * p['lift_in'] / 12.0)))),
      ], {'depth': P(3, 'Fill depth', 'ft', DEPTH_READ), 'tpc': P(1.4, 'Fill', 'ton per CY'),
          'factor': P(1.25, 'Loose CY per compacted CY', ''), 'grid_layers': P(1, 'Geogrid layers', 'layers'),
          'lift_in': P(8, 'Lift thickness', 'in'), 'cy_day': P(500, 'Placed per roller day', 'CY'),
          'pump_days': P(3, 'Dewatering pump', 'days per 1,000 CY'), 'fill_area': P(20000, 'Fill area', 'SF')}),

    R('rf_erosion_blanket', 'Erosion control blanket: {blanket}', 'sitework', 'area',
      r'erosion control blanket|erosion blanket|straw blanket|excelsior blanket|coconut blanket|coir blanket|\becb\b|turf reinforcement mat|\btrm\b', [
          ('blanket', ['erosion control blanket', 'erosion blanket', 'straw blanket', 'excelsior blanket', 'coconut blanket',
                       'turf reinforcement mat'], None, 'sf', 'slope area + 10% for 4" laps and the anchor trench (rolls by W x L)',
           C(area(1.10), avoid=r'staple|pin|seed|fertilizer|silt|' + RENT)),
          ('staple', ['erosion blanket staple', 'blanket staple', 'sod staple', 'u-pin', 'landscape staple'], None, 'ea',
           '{staple_sy} staples per SY + 5%: each, per C, per M or by the box', C(pcs(lambda p: p['staple_sy'] / 9.0 * 1.05))),
          ('seed', ['erosion control seed', 'grass seed', 'seed mix', 'permanent seed'], None, 'lb', '{seed_lb} lb per 1,000 SF + 10%',
           C(by_lb(lambda p: p['seed_lb'] / 1000.0 * 1.10),
             avoid=r'hydro|mulch|' + RENT)),
          ('fert', ['starter fertilizer', 'fertilizer', '10-10-10'], None, 'lb', '{fert_lb} lb per 1,000 SF',
           C(by_lb(lambda p: p['fert_lb'] / 1000.0), avoid=r'tablet|tree|' + RENT)),
          ('lime', ['agricultural lime', 'pelletized lime', 'ag lime'], None, 'lb', '50 lb per 1,000 SF where the soil test calls for it',
           C(by_lb(0.05), avoid=r'hydrated|quick|' + RENT)),
      ], {'staple_sy': P(2, 'Staples', 'per SY'), 'seed_lb': P(5, 'Seed rate', 'lb per 1,000 SF'),
          'fert_lb': P(10, 'Fertilizer rate', 'lb per 1,000 SF')}),

    R('rf_underdrain', 'Underdrain trench {dia}" pipe: {pipe}', 'sitework', 'linear',
      r'perforated (?:pipe|drain|corrugated|pvc|hdpe)|perf pipe|underdrain|drain tile|french drain', [
          ('pipe', ['perforated drain pipe', 'perforated corrugated pipe', 'perforated pipe', 'perf pipe', 'underdrain pipe', 'drain tile'], None, 'lf',
           'run + 2% for cuts and fittings; 20 ft lengths or coils with their LF in the name',
           C(lin(1.02, joint=20.0), prefer=r'\b4\b', avoid=r'coupling|tee|wye|cap|elbow|adapter|grate|sock$|' + RENT)),
          ('sock', ['filter sock', 'pipe sock', 'drain sock'], None, 'lf', 'sock over the pipe when it is not bought socked + 2%',
           C(lin(1.02))),
          ('stone', ['#57 stone', 'drainage stone', 'clean stone', 'washed stone', 'crushed stone'], None, 'ton',
           '{width}" x {depth}" stone section less the pipe, at {tpc} ton per CY + 5%',
           C(tons(lambda p: (p['width'] * p['depth'] / 144.0 - math.pi * (p['dia'] / 24.0) ** 2) / 27.0 * 1.05, 'tpc'),
             avoid=r'topsoil|sand\b|riprap|bag|paver|block|wall|' + RENT)),
          ('fabric', ['non-woven geotextile', 'filter fabric', 'drainage fabric', 'geotextile'], None, 'sf',
           'wrap the stone: 2 x ({width}" + {depth}") + 12" overlap, + 10%',
           C(area(lambda p: (2.0 * (p['width'] + p['depth']) + 12.0) / 12.0 * 1.10), avoid=r'silt|woven geotextile$|' + RENT)),
          ('coupling', ['corrugated coupling', 'drain pipe coupling', 'split coupling', 'snap coupling'], None, 'ea',
           'one coupling per {joint_ft} ft', C(pcs(lambda p: 1.0 / p['joint_ft']), avoid=r'grooved|sprinkler|copper|pvc dwv|conduit|' + RENT)),
          ('cleanout', ['cleanout riser', 'cleanout', 'drain cleanout'], None, 'ea', 'a cleanout every {co_ft} ft',
           C(each(lambda p: 1.0 / p['co_ft']), avoid=r'plug|cover|' + RENT)),
          ('tee', ['corrugated tee', 'drain pipe tee', 'corrugated wye', 'snap tee'], None, 'ea', 'one tee or wye per {run_ft} ft run',
           C(each(lambda p: 1.0 / p['run_ft']))),
          ('cap', ['corrugated end cap', 'drain pipe end cap', 'end plug'], None, 'ea', 'one end cap per {run_ft} ft run',
           C(each(lambda p: 1.0 / p['run_ft']))),
          ('outlet', ['rodent guard', 'outlet protector', 'drain outlet'], None, 'ea', 'one outlet guard per {run_ft} ft run',
           C(each(lambda p: 1.0 / p['run_ft']))),
      ], {'dia': P(4, 'Pipe diameter', 'in', (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:perf|perforated|underdrain|corrugated|drain)',)),
          'width': P(18, 'Trench width', 'in'), 'depth': P(24, 'Stone depth', 'in'), 'tpc': P(1.45, 'Stone', 'ton per CY'),
          'joint_ft': P(20, 'Pipe length per joint', 'ft'), 'co_ft': P(100, 'Cleanout spacing', 'ft'), 'run_ft': P(200, 'Average run', 'ft')}),

    R('rf_rock_excavation', 'Rock excavation: {rock}', 'sitework', 'volume',
      r'rock excavation|rock removal|ledge removal|excavate rock|rock excavating', [
          ('rock', ['rock excavation', 'rock removal', 'ledge removal', 'rock excavating'], None, 'cy',
           'per bank CY; by the ton at {bank_tpc} ton per bank CY',
           C(first(need(1.0, 'cy'), lambda p, u, n: 1.0 / p['bank_tpc'] if _u(u) == 'ton' else None),
             avoid=r'haul|disposal|dump|blast mat|backfill|' + RENT)),
          ('hammer', ['hydraulic hammer rental', 'hoe ram rental', 'breaker rental', 'hammer rental'], None, 'day',
           'hammer rental allowance: one day per {cy_day} bank CY', C(rental(lambda p: 1.0 / p['cy_day']), avoid=r'jack ?hammer|chipping')),
          ('blast', ['drilling and blasting', 'drill and blast', 'blasting'], None, 'cy', 'drill and shoot where hammering will not do: per bank CY',
           C(need(1.0, 'cy'), avoid=r'mat|sand ?blast|abrasive|media|' + RENT)),
          ('haul', ['rock haul', 'haul off', 'trucking', 'haul'], None, 'cy',
           'haul {swell} loose CY per bank CY (swell); by the ton at {bank_tpc}; by the {truck_cy} CY load',
           C(lambda p, u, n: {'cy': 1.0 / p['swell'], 'lcy': 1.0 / p['swell'], 'ton': 1.0 / p['bank_tpc'],
                              'load': p['truck_cy'] / p['swell'], 'ld': p['truck_cy'] / p['swell'],
                              'truck': p['truck_cy'] / p['swell']}.get(_u(u)),
             avoid=r'rental|per day|hourly|per hour|topsoil|stone|fill')),
          ('dump', ['rock disposal', 'dump fee', 'tipping fee', 'disposal fee'], None, 'ton', 'disposal at {bank_tpc} ton per bank CY',
           C(lambda p, u, n: {'ton': 1.0 / p['bank_tpc'], 'cy': 1.0 / p['swell'], 'lcy': 1.0 / p['swell']}.get(_u(u)),
             avoid=r'dumpster|toilet|trash|debris box|' + RENT)),
          ('stone', ['crushed stone', '#57 stone', 'select fill', 'structural fill'], None, 'ton',
           'replace {overbreak} CY of overbreak per bank CY with stone at {tpc} ton per CY',
           C(tons(lambda p: p['overbreak'], 'tpc'), avoid=r'topsoil|sand\b|riprap|bag|paver|' + RENT)),
          ('seismo', ['seismograph rental', 'vibration monitoring', 'seismograph'], None, 'day',
           'vibration monitoring allowance: one day per {cy_day} CY when blasting', C(rental(lambda p: 1.0 / p['cy_day']))),
      ], {'bank_tpc': P(2.2, 'Rock', 'ton per bank CY'), 'swell': P(1.6, 'Swell', 'loose CY per bank CY'),
          'cy_day': P(40, 'Hammered per day', 'bank CY'), 'truck_cy': P(12, 'Truck load', 'loose CY'),
          'overbreak': P(0.1, 'Overbreak replaced with stone', 'CY per CY'), 'tpc': P(1.45, 'Stone', 'ton per CY')}),

    R('rf_trench', 'Trench excavation and backfill {depth} ft deep: {exc}', 'sitework', 'linear',
      r'trench excavation|trenching|excavate trench|trench(?:ing)? (?:and|&) backfill|trench backfill', [
          ('exc', ['trench excavation', 'trenching', 'excavate trench', 'trench and backfill'], None, 'cy',
           '{depth} ft deep x {width} ft wide / 27 per LF; or priced per LF of trench',
           C(first(need(lambda p: p['depth'] * p['width'] / 27.0, 'cy'), lin(1.0)), avoid=r'rock|haul|bedding|box|shield|' + RENT)),
          ('bedding', ['bedding stone', '#57 stone', 'pipe bedding', 'crushed stone', 'sand bedding'], None, 'ton',
          'bedding zone {bed_in}" below to 12" over a {pipe_in}" pipe, less the pipe, at {tpc} ton per CY + 5%',
           C(tons(lambda p: (p['width'] * (p['bed_in'] + p['pipe_in'] + 12.0) / 12.0 - math.pi * (p['pipe_in'] / 24.0) ** 2) / 27.0 * 1.05, 'tpc'),
             avoid=r'topsoil|riprap|bag|paver|block|wall|' + RENT)),
          ('backfill', ['trench backfill', 'backfill', 'select backfill', 'common fill'], None, 'cy',
           'the rest of the trench, compacted in lifts, x {fill_factor} (1 for the native spoil)',
           C(tons(lambda p: (p['depth'] * p['width'] - p['width'] * (p['bed_in'] + p['pipe_in'] + 12.0) / 12.0) / 27.0 * p['fill_factor'], 'fill_tpc'),
             avoid=r'topsoil|flowable|' + RENT)),
          ('haul', ['haul off', 'spoil haul', 'trucking', 'haul'], None, 'cy',
           'haul the spoil the bedding and pipe displace, x {swell} swell',
           C(lambda p, u, n: (1.0 / ((p['width'] * (p['bed_in'] + p['pipe_in'] + 12.0) / 12.0) / 27.0 * p['swell'])
                              if _u(u) in ('cy', 'lcy') else None), avoid=r'rental|per day|hourly|topsoil|stone|fill')),
          ('compactor', ['plate compactor rental', 'jumping jack rental', 'rammer rental', 'trench roller rental', 'compactor rental'], None, 'day',
           'compactor rental allowance: one day per {lf_day} LF', C(rental(lambda p: 1.0 / p['lf_day']), avoid=r'vibratory roller|smooth drum')),
          ('box', ['trench box rental', 'trench shield rental', 'shoring rental'], None, 'day',
           'trench box rental allowance at {depth} ft (5 ft and deeper): one day per {lf_day} LF',
           C(rental(lambda p: 1.0 / p['lf_day'] if p['depth'] >= 5 else 0.0))),
          ('excavator', ['excavator rental', 'backhoe rental', 'mini excavator rental'], None, 'day',
           'excavator rental allowance: one day per {lf_day} LF', C(rental(lambda p: 1.0 / p['lf_day']), avoid=r'hammer|bucket only')),
          ('tape', ['warning tape', 'utility warning tape', 'detectable warning tape'], None, 'lf', 'one line over the pipe + 5%',
           C(lin(1.05), avoid=r'paver|truncated|dome|' + RENT)),
      ], {'depth': P(5, 'Trench depth', 'ft', DEPTH_READ), 'width': P(3, 'Trench width', 'ft'),
          'pipe_in': P(8, 'Pipe diameter', 'in'), 'bed_in': P(6, 'Bedding below the pipe', 'in'), 'tpc': P(1.45, 'Bedding', 'ton per CY'),
          'fill_factor': P(1.0, 'Backfill factor', ''), 'fill_tpc': P(1.4, 'Backfill', 'ton per CY'), 'swell': P(1.25, 'Swell', ''),
          'lf_day': P(150, 'Trench per day', 'LF')}),

    # ══ 05 miscellaneous metals ══════════════════════════════════════════════════════════════════════════════════════
    R('guardrail', 'Pipe guardrail: {rail}', 'structural steel', 'linear', r'pipe (?:hand|guard)?rail|handrail|guardrail', [
        ('rail', ['pipe guardrail', 'pipe handrail', 'pipe rail', 'guardrail pipe', 'handrail pipe'], None, 'lf',
         '{rails} rails (top and mid) + 5% cuts and bends; 21 ft sticks',
         C(lin(lambda p: p['rails'] * 1.05, joint=21.0),
           avoid=r'post|flange|bracket|fitting|cap|tee|elbow|w-?beam|thrie|highway|cable rail|vinyl|chain|fence|' + RENT)),
        ('post', ['guardrail post', 'pipe rail post', 'handrail post', 'rail post'], None, 'ea',
         'posts at {post_ft} ft; or by the foot, {post_h} ft per post',
         C(first(each(lambda p: 1.0 / p['post_ft']), lin(lambda p: p['post_h'] / p['post_ft'])),
           avoid=r'cap|line post|fence|chain|sign|w-?beam|wood|mailbox|bollard|' + RENT)),
        ('fitting', ['slip-on tee', 'slip-on elbow', 'rail fitting', 'pipe rail tee', 'handrail fitting', 'structural pipe fitting'], None, 'ea',
         'two tees or elbows per post, plus ends and corners', C(pcs(lambda p: 2.0 / p['post_ft'] + 0.05), avoid=STEEL_FIT_AVOID)),
        ('cap', ['rail end cap', 'handrail end cap', 'pipe rail cap', 'handrail return'], None, 'ea', 'two ends per 20 ft run',
         C(pcs(0.1), avoid=STEEL_FIT_AVOID + r'|post cap')),
        ('flange', ['rail base flange', 'base flange', 'floor flange', 'post base plate'], None, 'ea', 'one flange per post',
         C(pcs(lambda p: 1.0 / p['post_ft']), avoid=r'toilet|closet|pvc|dwv|copper|ductile|grooved|' + RENT)),
        ('anchor', ['wedge anchor', 'expansion anchor', 'concrete anchor', 'epoxy anchor'], None, 'ea', 'four anchors per flange',
         C(pcs(lambda p: 4.0 / p['post_ft']), avoid=r'pemb|anchor rod|' + RENT)),
        ('toe', ['toe plate', 'toe board', 'kick plate'], None, 'lf', 'toe plate where required + 5%', C(lin(1.05), avoid=r'door|stainless kick|' + RENT)),
        ('weld', ['welding rod', 'welding wire', 'electrode'], None, 'lb', 'welds at the posts and splices: 0.05 lb per LF',
         C(need(0.05, 'lb'), avoid=r'ground|' + RENT)),
        ('paint', ['cold galvanizing compound', 'galvanizing paint', 'rust inhibitive primer', 'enamel'], None, 'gal',
         'touch-up, 6 SF of pipe per LF at 400 SF per gallon', C(need(0.015, 'gal'), avoid=r'traffic|' + RENT)),
    ], {'post_ft': P(5, 'Post spacing', 'ft', (r"posts?\s*(?:@|at)\s*(\d(?:\.\d)?)\s*(?:'|ft)",)), 'rails': P(2, 'Rails', 'rails'),
        'post_h': P(3.5, 'Post length', 'ft')}),

    R('rail', 'Wall handrail: {rail}', 'structural steel', 'linear', r'handrail|guardrail|railing', [
        ('rail', ['wall handrail', 'handrail', 'stair handrail', 'pipe handrail', 'railing'], None, 'lf',
         'run + 5% for returns and cuts; 21 ft sticks', C(lin(1.05, joint=21.0),
                                                           avoid=r'bracket|post|fitting|cap|return|w-?beam|highway|' + RENT)),
        ('bracket', ['handrail bracket', 'wall bracket', 'rail bracket'], None, 'ea', 'brackets at {bracket_ft} ft plus one near each end',
         C(pcs(lambda p: 1.0 / p['bracket_ft'] + 1.0 / p['run_ft']), avoid=r'shelf|gutter|ladder|' + RENT)),
        ('return', ['handrail wall return', 'rail return', 'wall return', 'handrail return'], None, 'ea', 'a return at each end of a {run_ft} ft run',
         C(pcs(lambda p: 2.0 / p['run_ft']))),
        ('screw', ['toggle bolt', 'concrete screw', 'lag screw', 'sleeve anchor'], None, 'ea', 'three fasteners per bracket',
         C(pcs(lambda p: 3.0 * (1.0 / p['bracket_ft'] + 1.0 / p['run_ft'])), avoid=RENT)),
        ('splice', ['handrail splice', 'rail splice', 'splice connector'], None, 'ea', 'a splice every 20 ft', C(pcs(0.05))),
        ('paint', ['rust inhibitive primer', 'enamel', 'galvanizing paint'], None, 'gal', 'field coat: 0.01 gal per LF',
         C(need(0.01, 'gal'), avoid=r'traffic|' + RENT)),
    ], {'bracket_ft': P(4, 'Bracket spacing', 'ft'), 'run_ft': P(12, 'Average run', 'ft')}),

    R('ra_roof_ladder', 'Fixed ladder {height} ft: {ladder}', 'structural steel', 'linear',
      r'(?:fixed|roof|steel|aluminum|galvanized|access|ship.?s|caged?|wall|vertical)\s+ladder|ladder\s+(?:with|w/)\s+cage', [
          ('ladder', ['fixed ladder', 'roof access ladder', 'steel ladder', 'roof ladder'], None, 'lf',
           'ladder length; one ladder of {height} ft when sold each',
           C(first(lin(1.0), each(lambda p: 1.0 / p['height'])),
             avoid=r'cage|bracket|extension|step ?ladder|wire|joint reinf|truss|fiberglass|safety (?:post|rail|sleeve)|bumper|dock|pit|elevator|' + RENT)),
          ('cage', ['ladder safety cage', 'ladder cage', 'safety cage'], None, 'lf', 'cage from 7 ft up the {height} ft ladder where still specified',
           C(lin(lambda p: max(p['height'] - 7.0, 0.0) / p['height']), avoid=NO_LADDER_BUMPER)),
          ('safety', ['ladder safety system', 'ladder safety rail', 'fall arrest rail'], None, 'lf',
           'a ladder safety system the full height on ladders over 24 ft', C(lin(lambda p: 1.0 if p['height'] > 24 else 0.0))),
          ('ext', ['walk-through extension', 'ladder extension', 'ladder safety post'], None, 'ea', 'one walk-through extension at the top',
           C(each(lambda p: 1.0 / p['height']), avoid=NO_LADDER_BUMPER)),
          ('bracket', ['ladder bracket', 'ladder standoff', 'ladder wall bracket'], None, 'ea', 'a pair of brackets every {bracket_ft} ft',
           C(pcs(lambda p: 2.0 / p['bracket_ft']), avoid=NO_LADDER_BUMPER)),
          ('anchor', ['wedge anchor', 'expansion anchor', 'concrete anchor', 'through bolt'], None, 'ea', 'two anchors per bracket',
           C(pcs(lambda p: 4.0 / p['bracket_ft']), avoid=r'pemb|anchor rod|' + RENT)),
          ('paint', ['cold galvanizing compound', 'galvanizing paint', 'enamel', 'primer'], None, 'gal', 'field touch-up: 0.01 gal per LF',
           C(need(0.01, 'gal'), avoid=r'traffic|drywall|' + RENT)),
      ], {'height': P(15, 'Ladder height', 'ft', HEIGHT_READ), 'bracket_ft': P(5, 'Bracket spacing', 'ft')}),

    R('ra_masonry_lintel', 'Lintel over opening {span} ft: {angle}', 'structural steel', 'count', r'lintel|loose angle|steel angle', [
        ('angle', ['steel lintel angle', 'lintel angle', 'loose lintel', 'steel angle', 'angle lintel'], None, 'lf',
         'opening + 8" bearing each end, {legs} angle(s); by weight at {plf} lb per ft',
         C(lin(lambda p: (p['span'] + 1.33) * p['legs'], plf=lambda p: p['plf']), avoid=r'bolt|clip|anchor|stud|block|' + RENT)),
        ('galv', ['hot dip galvanizing', 'galvanizing'], None, 'lb', 'galvanize the angle by weight where specified',
         C(need(lambda p: (p['span'] + 1.33) * p['legs'] * p['plf'], 'lb'), avoid=r'paint|compound|spray|' + RENT)),
        ('flash', ['through-wall flashing', 'masonry flashing', 'flashing'], None, 'lf', 'across the opening + 8" each end and end dams',
         C(lin(lambda p: p['span'] + 1.33 + 0.5), avoid=r'roof|valley|' + RENT)),
        ('weep', ['weep vent', 'weep hole', 'weep'], None, 'ea', 'weeps at 24" over the lintel',
         C(pcs(lambda p: max(2.0, math.ceil((p['span'] + 1.33) / 2.0))))),
        ('bolt', ['machine bolt', 'hex bolt', 'lintel bolt'], None, 'ea', 'back-to-back angles bolted at 24" with spacers when {legs} = 2',
         C(pcs(lambda p: (p['legs'] - 1.0) * max(2.0, math.ceil((p['span'] + 1.33) / 2.0))), avoid=r'anchor|' + RENT)),
        ('paint', ['rust inhibitive primer', 'cold galvanizing compound', 'zinc rich primer'], None, 'gal', 'touch-up at the cuts and welds',
         C(need(0.02, 'gal'), avoid=RENT)),
        ('sealant', ['masonry sealant', 'polyurethane sealant'], None, 'ea', 'sealant joint under the lintel', C(tube(0.5), avoid=SEAL_AVOID)),
        ('rod', ['backer rod'], None, 'lf', 'joint backer under the lintel', C(lin(lambda p: p['span'] + 1.33))),
        ('shim', ['steel shim', 'bearing shim', 'shim'], None, 'ea', 'bearing shims', C(pcs(4), avoid=r'wood|cedar|door|' + RENT)),
    ], {'span': P(3, 'Opening width', 'ft', (r"(\d{1,2})\s*(?:'|ft)\s*(?:opening|wide|lintel)",)),
        'legs': P(1, 'Angles per lintel', 'angles', ((r'\bdouble angle|2\s*angles?|\(2\)', 2),)),
        'plf': P(7.7, 'Angle weight (L4x3-1/2x5/16)', 'lb per ft')}),

    R('embed', 'Embed plate {w}x{h}: {plate}', 'structural steel', 'count', r'embed|steel plate|bearing plate', [
        ('plate', ['embed plate', 'steel embed', 'steel plate', 'bearing plate'], None, 'lb',
         '{w} x {h} x {t} in x 0.2836 lb per cu in + 5% cuts; one fabricated embed when sold each',
         C(first(need(lambda p: p['w'] * p['h'] * p['t'] * 0.2836 * 1.05, 'lb'), each(1),
                 need(lambda p: p['w'] * p['h'] / 144.0 * 1.05, 'sf')), avoid=r'stud|anchor|bolt|base flange|' + RENT)),
        ('stud', ['headed anchor stud', 'headed stud', 'nelson stud', 'anchor stud'], None, 'ea', '{studs} studs per plate',
         C(pcs(lambda p: p['studs']), avoid=r'wood|metal stud|drywall|' + RENT)),
        ('ferrule', ['ceramic ferrule', 'stud ferrule'], None, 'ea', 'one ferrule per welded stud', C(pcs(lambda p: p['studs']))),
        ('galv', ['hot dip galvanizing', 'galvanizing'], None, 'lb', 'galvanize the plate by weight where specified',
         C(need(lambda p: p['w'] * p['h'] * p['t'] * 0.2836, 'lb'), avoid=r'paint|compound|spray|' + RENT)),
    ], {'w': P(8, 'Plate width', 'in', (r'(\d{1,2})\s*x\s*\d{1,2}\s*x',)), 'h': P(8, 'Plate height', 'in', (r'\d{1,2}\s*x\s*(\d{1,2})\s*x',)),
        't': P(0.5, 'Plate thickness', 'in'), 'studs': P(4, 'Studs per plate', 'EA', (r'(\d)\s*(?:headed\s*)?studs?',))}),

    R('ra_bollard', 'Pipe bollard: {bollard}', 'sitework', 'count', r'bollard', [
        ('bollard', ['steel pipe bollard', 'pipe bollard', 'bollard'], None, 'ea',
         'one bollard; by the foot: {above} ft above grade + {deep} ft embedded less 6"',
         C(first(each(1), lin(lambda p: p['above'] + p['deep'] - 0.5)),
           avoid=r'cover|sleeve|light|cap|base plate|removable|receiver|dock|bumper|ladder|' + RENT)),
        ('concrete', ['ready mix concrete', 'ready-mix concrete', 'concrete'], None, 'cy',
         '{dia}" hole x {deep} ft + 10%, plus the fill in a {pipe_d}" pipe {above} ft above grade',
         C(need(lambda p: (math.pi * (p['dia'] / 24.0) ** 2 * p['deep'] + math.pi * (p['pipe_d'] / 24.0) ** 2 * p['above']) / 27.0 * 1.10, 'cy'),
           avoid=CONC_AVOID)),
        ('cover', ['bollard cover', 'bollard sleeve', 'bollard cover sleeve'], None, 'ea', 'plastic cover sleeve in safety yellow',
         C(each(1), avoid=r'light|' + RENT)),
        ('cap', ['bollard cap', 'dome cap'], None, 'ea', 'dome cap', C(each(1))),
        ('rebar', ['rebar #4', 'rebar #5'], None, 'lb', 'four #4 bars x 30" in the footing',
         C(need(4 * 2.5 * 0.668, 'lb'), avoid=r'chair|cap|coupler|' + RENT)),
        ('paint', ['safety yellow paint', 'enamel paint', 'safety yellow enamel'], None, 'gal', 'field coat when no sleeve is used',
         C(need(0.03, 'gal'), avoid=RENT)),
        ('tape', ['reflective tape', 'bollard reflective tape'], None, 'ea', 'one reflective band', C(each(1))),
    ], {'dia': P(18, 'Footing diameter', 'in', (r'(\d{2})\s*(?:"|in)\s*(?:dia|footing|hole)',)), 'deep': P(3, 'Footing depth', 'ft', DEPTH_READ),
        'above': P(4, 'Height above grade', 'ft'), 'pipe_d': P(6, 'Pipe size', 'in', (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:pipe\s*)?bollard',))}),

    R('pan_stair', 'Pan stair per riser: {pan}', 'structural steel', 'count', r'stair tread|pan stair|stair pan|pan tread', [
        ('pan', ['steel pan stair tread', 'pan stair tread', 'stair pan', 'pan tread'], None, 'ea', 'one pan per riser',
         C(each(1), avoid=r'nosing|rubber|vinyl|carpet|stringer|rail|wood|' + RENT)),
        ('stringer', ['stair stringer', 'channel stringer', 'mc12', 'c12 channel'], None, 'lf',
         'two stringers, 13" of slope per riser + 5%; by weight at {str_plf} lb per ft',
         C(lin(2.0 * 1.09 * 1.05, plf=lambda p: p['str_plf']), avoid=r'wood|2x12|' + RENT)),
        ('fill', ['ready-mix concrete 3000', 'ready-mix concrete', 'ready mix concrete'], None, 'cy',
         '1-3/4" fill in an 11" x {width} ft pan + 10%', C(need(lambda p: p['width'] * 11.0 / 12.0 * 1.75 / 12.0 / 27.0 * 1.10, 'cy'),
                                                          avoid=CONC_AVOID)),
        ('mesh', ['welded wire mesh', 'wwm', 'welded wire fabric'], None, 'sf', 'mesh in each pan + 10%',
         C(need(lambda p: p['width'] * 11.0 / 12.0 * 1.10, 'sf'), avoid=r'silt|fence|backing|' + RENT)),
        ('landing', ['landing pan', 'steel landing', 'stair landing'], None, 'ea',
         'one {width} x {width} ft landing per {risers} risers', C(first(each(lambda p: 1.0 / p['risers']),
                                                                         need(lambda p: p['width'] ** 2 / p['risers'], 'sf')))),
        ('rail', ['pipe handrail', 'stair handrail', 'handrail'], None, 'lf', '{rails} handrail(s) along 13" of slope per riser + 5%',
         C(lin(lambda p: p['rails'] * 1.09 * 1.05), avoid=r'bracket|post|fitting|cap|return|' + RENT)),
        ('guard', ['pipe guardrail', 'stair guardrail', 'guardrail'], None, 'lf', 'a guard at {guard} open side(s) + 5%',
         C(lin(lambda p: p['guard'] * 1.09 * 1.05), avoid=r'w-?beam|highway|post|' + RENT)),
        ('bracket', ['handrail bracket', 'wall bracket', 'rail bracket'], None, 'ea', 'wall rail brackets at 4 ft of slope',
         C(pcs(1.09 / 4.0), avoid=r'shelf|gutter|ladder|' + RENT)),
        ('anchor', ['wedge anchor', 'expansion anchor', 'concrete anchor'], None, 'ea', 'four anchors at the top and bottom of each flight',
         C(pcs(lambda p: 4.0 / p['risers']), avoid=r'pemb|anchor rod|' + RENT)),
        ('paint', ['rust inhibitive primer', 'shop primer', 'enamel'], None, 'gal', 'about 10 SF of steel per riser at 350 SF per gallon',
         C(need(0.03, 'gal'), avoid=r'traffic|' + RENT)),
    ], {'width': P(4, 'Stair width', 'ft', (r"(\d)\s*(?:'|ft)\s*(?:wide|stair)",)), 'risers': P(10, 'Risers per flight', 'EA'),
        'rails': P(2, 'Handrails', 'sides'), 'guard': P(1, 'Open sides with guard', 'sides'), 'str_plf': P(10.6, 'Stringer weight', 'lb per ft')}),

    R('rf_canopy', 'Steel canopy {depth} ft deep: {frame}', 'structural steel', 'area',
      r'steel canopy|metal canopy|canopy fram|hanger rod canopy|entrance canopy|canopy', [
          ('frame', ['steel canopy', 'metal canopy', 'canopy framing', 'canopy frame', 'entrance canopy'], None, 'sf',
           'canopy area; by weight at {psf} lb per SF; by the LF of a {depth} ft deep canopy',
           C(first(need(1.0, 'sf'), weight(lambda p: p['psf']), lin(lambda p: 1.0 / p['depth'])),
             avoid=r'hood|tent|pop-?up|fabric|kitchen|range|exhaust|light|fixture|soffit|panel|rod|' + RENT)),
          ('tube', ['tube steel', 'hss', 'steel tube'], None, 'lf', 'front beam and wall ledger plus outriggers at {joist_ft} ft + 5%',
           C(lin(lambda p: (2.0 / p['depth'] + 1.0 / p['joist_ft']) * 1.05), avoid=r'column|sprinkler|conduit|' + RENT)),
          ('deck', ['canopy roof deck', 'metal roof deck', 'roof deck', 'metal roof panel'], None, 'sf', 'roof area + 5%',
           C(need(1.05, 'sf'), avoid=r'screw|clip|insulation|' + RENT)),
          ('soffit', ['metal soffit panel', 'soffit panel', 'flush soffit'], None, 'sf', 'soffit area + 5%',
           C(need(1.05, 'sf'), avoid=r'vinyl|vent|' + RENT)),
          ('rod', ['canopy tie rod', 'tie rod', 'hanger rod'], None, 'ea',
           'a tie rod every {rod_ft} ft along the front; by the foot: the diagonal to a {rise} ft rise + 5%',
           C(first(each(lambda p: 1.0 / (p['rod_ft'] * p['depth'])),
                   lin(lambda p: math.hypot(p['depth'], p['rise']) * 1.05 / (p['rod_ft'] * p['depth']))),
             avoid=r'sprinkler|3/8|all thread|' + RENT)),
          ('clevis', ['rod clevis', 'clevis', 'turnbuckle'], None, 'ea', 'a clevis at each end of each rod',
           C(pcs(lambda p: 2.0 / (p['rod_ft'] * p['depth'])), avoid=r'hanger|' + RENT)),
          ('anchor', ['through bolt', 'wedge anchor', 'epoxy anchor', 'expansion anchor'], None, 'ea',
           'ledger anchors at 24" and four at each rod wall plate',
           C(pcs(lambda p: (0.5 + 4.0 / p['rod_ft']) / p['depth']), avoid=r'pemb|anchor rod|' + RENT)),
          ('flash', ['counterflashing', 'wall flashing', 'canopy flashing'], None, 'lf', 'flashing at the wall + 5%',
           C(lin(lambda p: 1.05 / p['depth']), avoid=r'through-?wall|roof drain|pipe|' + RENT)),
          ('gutter', ['canopy gutter', 'fascia gutter', 'gutter'], None, 'lf', 'gutter or fascia along the front + 5%',
           C(lin(lambda p: 1.05 / p['depth']), avoid=r'hanger|strap|downspout|guard|' + RENT)),
          ('seal', ['polyurethane sealant', 'urethane sealant'], None, 'ea', 'a tube per 25 LF of wall joint',
           C(tube(lambda p: 1.0 / p['depth'] / 25.0), avoid=SEAL_AVOID)),
          ('paint', ['rust inhibitive primer', 'enamel', 'cold galvanizing compound'], None, 'gal', 'touch-up: 0.004 gal per SF',
           C(need(0.004, 'gal'), avoid=r'traffic|' + RENT)),
      ], {'depth': P(6, 'Canopy projection', 'ft', (r"(\d{1,2})\s*(?:'|ft)\s*(?:deep|projection)",)), 'rod_ft': P(8, 'Tie rod spacing', 'ft'),
          'rise': P(4, 'Tie rod rise at the wall', 'ft'), 'psf': P(8, 'Framing steel', 'lb per SF'), 'joist_ft': P(4, 'Outrigger spacing', 'ft')}),

    # ══ 21 fire suppression ══════════════════════════════════════════════════════════════════════════════════════════
    R('rf_head_armover', 'Sprinkler head on arm-over: {head}', 'fire sprinkler', 'count',
      r'sprinkler head|pendent|pendant sprinkler|upright sprinkler|sidewall sprinkler|concealed sprinkler', [
          ('head', ['pendent sprinkler head', 'upright sprinkler head', 'sidewall sprinkler head', 'concealed sprinkler head', 'sprinkler head'], None, 'ea',
           'one head', C(each(1), avoid=r'escutcheon|\bguard\b|wrench|cabinet|flex|drop|irrigation|lawn|rotor|pop-?up|nozzle|' + RENT)),
          ('pipe', ['schedule 40 black pipe 1', 'sch 40 black pipe 1', 'black steel pipe 1', 'sprinkler pipe 1', 'sch 40 black pipe',
                     'schedule 40 black pipe'], None, 'lf',
           '{arm} ft arm plus a {sprig} ft drop + 10% for cuts and threads; 21 ft joints',
           C(lin(lambda p: (p['arm'] + p['sprig']) * 1.10, joint=21.0), prefer=r'sch(?:edule|\.)? ?40',
             avoid=SPR_FIT_AVOID + r'|nipple|hanger|tee|elbow|coupling|' + BIG_PIPE)),
          ('tee', ['threaded tee', 'sprinkler tee', 'reducing tee', 'tee 1'], None, 'ea', 'one outlet on the branch line',
           C(pcs(1), avoid=SPR_FIT_AVOID + r'|grooved|cross tee|main tee')),
          ('elbow', ['threaded elbow 1', '90 elbow 1', 'threaded 90', 'elbow'], None, 'ea', 'one 90 to turn the arm',
           C(pcs(1), avoid=SPR_FIT_AVOID + r'|grooved|reducing|downspout')),
          ('redell', ['reducing elbow', 'reducing 90', '1 x 1/2 elbow'], None, 'ea', 'one reducing 90 down to the 1/2" head',
           C(pcs(1), avoid=SPR_FIT_AVOID + r'|grooved')),
          ('hanger', ['armover hanger', 'sprinkler hanger', 'hanger ring 1', 'swivel ring hanger'], None, 'ea', '{hangers} hanger(s) or restraint at the arm',
           C(pcs(lambda p: p['hangers']), avoid=ELEC + r'|duct|joist hanger|' + RENT)),
          ('rod', ['all thread rod 3/8', 'threaded rod 3/8', 'all thread rod', 'threaded rod'], None, 'lf', '{rod} ft of rod per hanger; 10 ft sticks',
           C(lin(lambda p: p['rod'] * p['hangers'], joint=10.0), prefer=r'3/8', avoid=r'anchor|coupling|nut|' + RENT)),
          ('clamp', ['beam clamp', 'top beam clamp', 'concrete insert'], None, 'ea', 'one structure attachment per hanger',
           C(pcs(lambda p: p['hangers']), avoid=ELEC + r'|strut|' + RENT)),
          ('esc', ['sprinkler escutcheon', 'recessed escutcheon', 'escutcheon'], None, 'ea', 'one escutcheon at a finished ceiling',
           C(pcs(1), avoid=r'shower|tub|faucet|' + RENT)),
          ('dope', ['pipe thread sealant', 'thread sealant', 'pipe dope', 'ptfe tape'], None, 'ea',
           'four threaded joints; one can or tube per 100 joints', C(tube(0.04), avoid=RENT)),
          ('spare', ['spare head cabinet', 'spare sprinkler cabinet', 'sprinkler wrench'], None, 'ea', 'one spare head cabinet per 100 heads',
           C(pcs(0.01))),
      ], {'arm': P(2, 'Arm-over length', 'ft'), 'sprig': P(1.5, 'Drop to the head', 'ft'), 'hangers': P(1, 'Hangers per arm-over', 'EA'),
          'rod': P(2, 'Rod per hanger', 'ft')}),

    R('rc_sprinkler_head_drop', 'Sprinkler head on flex drop: {head}', 'fire sprinkler', 'count',
      r'sprinkler head|pendent|pendant sprinkler|sidewall sprinkler|concealed sprinkler|flex(?:ible)? (?:sprinkler )?drop', [
          ('head', ['pendent sprinkler head', 'concealed sprinkler head', 'sidewall sprinkler head', 'upright sprinkler head', 'sprinkler head'], None, 'ea',
           'one head', C(each(1), avoid=r'escutcheon|\bguard\b|wrench|cabinet|flex|drop|irrigation|lawn|rotor|pop-?up|nozzle|' + RENT)),
          ('flex', ['flexible sprinkler drop', 'sprinkler flex drop', 'flex drop', 'braided sprinkler hose'], None, 'ea',
           '{drop_ft} flexible drop(s) per head', C(pcs(lambda p: p['drop_ft']), avoid=r'conduit|duct|gas|water heater|faucet|' + ELEC)),
          ('bracket', ['flex drop bracket', 'sprinkler ceiling bracket', 'ceiling bracket', 'sprinkler bracket'], None, 'ea', 'one bracket to the ceiling grid',
           C(pcs(lambda p: p['drop_ft']), avoid=ELEC + r'|shelf|handrail|gutter')),
          ('outlet', ['thread-o-let', 'threadolet', 'weld outlet', 'mechanical tee', 'snap-let', 'branch outlet'], None, 'ea',
           'one outlet on the branch line', C(pcs(1), avoid=SPR_FIT_AVOID)),
          ('pipe', ['schedule 10 black pipe 1', 'sch 10 black pipe 1', 'schedule 40 black pipe 1', 'black steel pipe 1', 'sprinkler pipe 1'], None, 'lf',
           'branch pipe allowance: {branch_ft} ft per head when branch lines are not measured, + 5%; 21 ft joints',
           C(lin(lambda p: p['branch_ft'] * 1.05, joint=21.0), prefer=r'\b1 ?(?:"|in)', avoid=SPR_FIT_AVOID + r'|nipple|hanger|tee|elbow|coupling|' + BIG_PIPE)),
          ('hanger', ['sprinkler hanger', 'hanger ring 1', 'swivel ring hanger', 'clevis hanger 1'], None, 'ea',
           'branch hangers at {hanger_ft} ft over the allowance', C(pcs(lambda p: p['branch_ft'] / p['hanger_ft']), avoid=ELEC + r'|duct|joist|' + RENT)),
          ('rod', ['all thread rod 3/8', 'threaded rod 3/8', 'all thread rod', 'threaded rod'], None, 'lf', '{rod} ft of rod per hanger; 10 ft sticks',
           C(lin(lambda p: p['rod'] * p['branch_ft'] / p['hanger_ft'], joint=10.0), prefer=r'3/8', avoid=r'anchor|coupling|nut|' + RENT)),
          ('clamp', ['beam clamp', 'top beam clamp', 'concrete insert'], None, 'ea', 'one structure attachment per hanger',
           C(pcs(lambda p: p['branch_ft'] / p['hanger_ft']), avoid=ELEC + r'|strut|' + RENT)),
          ('esc', ['sprinkler escutcheon', 'recessed escutcheon', 'escutcheon', 'cover plate'], None, 'ea', 'one escutcheon or cover plate',
           C(pcs(1), avoid=r'shower|tub|faucet|switch|receptacle|blank|' + RENT)),
          ('dope', ['pipe thread sealant', 'thread sealant', 'pipe dope', 'ptfe tape'], None, 'ea', 'two threaded joints; one tube per 100 joints',
           C(tube(0.02), avoid=RENT)),
          ('spare', ['spare head cabinet', 'spare sprinkler cabinet', 'sprinkler wrench'], None, 'ea', 'one spare head cabinet per 100 heads',
           C(pcs(0.01))),
      ], {'drop_ft': P(1, 'Flex drops per head', 'ea'), 'branch_ft': P(12, 'Branch pipe per head', 'ft'),
          'hanger_ft': P(12, 'Hanger spacing', 'ft'), 'rod': P(2, 'Rod per hanger', 'ft')}),

    R('sprinkler_branch', 'Sprinkler branch line: {pipe}', 'fire sprinkler', 'linear',
      r'schedule 10|sch\.? ?10|sch\.? ?40 black|black pipe|sprinkler pipe|blk stl|branch line', [
          ('pipe', ['schedule 10 black pipe 1', 'sch 10 black pipe 1', 'schedule 40 black pipe 1', 'black steel pipe 1', 'sprinkler pipe'], None, 'lf',
           'run length + 5% cutting; 21 ft joints', C(lin(1.05, joint=21.0), prefer=r'\b1 ?(?:"|in)',
                                                     avoid=SPR_FIT_AVOID + r'|nipple|hanger|tee|elbow|coupling|cap\b|' + BIG_PIPE)),
          ('outlet', ['threaded tee', 'thread-o-let', 'mechanical tee', 'sprinkler tee', 'weld outlet'], None, 'ea',
           'one outlet per head at about {head_ft} ft', C(pcs(lambda p: 1.0 / p['head_ft']), avoid=SPR_FIT_AVOID + r'|cross tee|main tee|' + BIG_PIPE)),
          ('coupling', ['threaded coupling', 'grooved coupling', 'pipe coupling'], None, 'ea', 'one coupling per 21 ft joint',
           C(pcs(1.0 / 21.0), avoid=SPR_FIT_AVOID + r'|corrugated|drain pipe|split|' + BIG_PIPE)),
          ('hanger', ['sprinkler hanger', 'hanger ring 1', 'swivel ring hanger', 'clevis hanger'], None, 'ea',
           'hangers at {hanger_ft} ft plus one at each end of a {run_ft} ft line', C(pcs(lambda p: 1.0 / p['hanger_ft'] + 1.0 / p['run_ft']),
                                                                                    avoid=ELEC + r'|duct|joist|' + RENT)),
          ('rod', ['all thread rod 3/8', 'threaded rod 3/8', 'all thread rod', 'threaded rod'], None, 'lf', 'one {drop} ft rod per hanger; 10 ft sticks',
           C(lin(lambda p: p['drop'] * (1.0 / p['hanger_ft'] + 1.0 / p['run_ft']), joint=10.0), prefer=r'3/8', avoid=r'anchor|coupling|nut|' + RENT)),
          ('clamp', ['beam clamp', 'top beam clamp', 'concrete insert'], None, 'ea', 'one structure attachment per hanger',
           C(pcs(lambda p: 1.0 / p['hanger_ft'] + 1.0 / p['run_ft']), avoid=ELEC + r'|strut|' + RENT)),
          ('restraint', ['surge restraint', 'lateral restraint', 'restraint strap', 'wrap around restraint'], None, 'ea',
           'an end-of-line lateral restraint per {run_ft} ft line', C(pcs(lambda p: 1.0 / p['run_ft']), avoid=ELEC)),
          ('cap', ['threaded cap', 'pipe cap 1', 'black cap'], None, 'ea', 'one cap at the end of each line',
           C(pcs(lambda p: 1.0 / p['run_ft']), avoid=SPR_FIT_AVOID + r'|end cap|bollard|post')),
          ('dope', ['pipe thread sealant', 'thread sealant', 'pipe dope', 'ptfe tape'], None, 'ea', 'one tube per 150 ft of threaded line',
           C(tube(1.0 / 150.0), avoid=RENT)),
      ], {'head_ft': P(12.5, 'Head spacing along the line', 'ft', (r'(\d{1,2}(?:\.\d)?)\s*(?:ft|\')\s*(?:head|spacing|o\.?c)',)),
          'hanger_ft': P(12, 'Hanger spacing', 'ft', (r'hanger[s]?\s*(?:@|at)\s*(\d{1,2})\s*(?:ft|\')',)), 'drop': P(2, 'Rod drop', 'ft'),
          'run_ft': P(60, 'Average branch line', 'ft')}),

    R('rc_sprinkler_main', 'Sprinkler cross main {size}": {pipe}', 'fire sprinkler', 'linear',
      r'sprinkler main|cross main|feed main|grooved pipe|sch(?:edule|\.)? ?10\b.*' + BIG_PIPE + r'|black steel pipe (?:2-1/2|[3-8])', [
          ('pipe', ['schedule 10 black pipe 4', 'schedule 10 black pipe 3', 'schedule 10 black pipe 2-1/2', 'grooved black steel pipe',
                    'sch 10 grooved pipe'], None, 'lf', 'run + 5%; 21 ft joints',
           C(lin(1.05, joint=21.0), avoid=SPR_FIT_AVOID + r'|hanger|tee|coupling|elbow|valve|nipple|\b(?:1|1-1/4|1-1/2|2)\s*(?:"|in\b)(?![-/\d])')),
          ('coupling', ['grooved coupling', 'rigid grooved coupling', 'flexible grooved coupling'], None, 'ea',
           'one per 21 ft joint, plus two at each grooved tee', C(pcs(lambda p: 1.0 / 21.0 + 2.0 / p['branch_ft'] * p['grooved_tee'])),
           ),
          ('tee', ['mechanical tee', 'grooved tee', 'outlet tee'], None, 'ea', 'a branch outlet every {branch_ft} ft',
           C(pcs(lambda p: 1.0 / p['branch_ft']), avoid=SPR_FIT_AVOID + r'|cross tee|main tee')),
          ('elbow', ['grooved elbow', 'grooved 90'], None, 'ea', 'two elbows per {run_ft} ft of main', C(pcs(lambda p: 2.0 / p['run_ft']))),
          ('cap', ['grooved cap', 'grooved end cap'], None, 'ea', 'a cap at the end of each main', C(pcs(lambda p: 1.0 / p['run_ft']))),
          ('hanger', ['clevis hanger', 'band hanger', 'adjustable band hanger'], None, 'ea', 'hangers at {hanger_ft} ft',
           C(pcs(lambda p: 1.0 / p['hanger_ft']), avoid=ELEC + r'|duct|joist|' + RENT)),
          ('rod', ['all thread rod 1/2', 'threaded rod 1/2', 'all thread rod', 'threaded rod'], None, 'lf', '{drop} ft rod per hanger; 10 ft sticks',
           C(lin(lambda p: p['drop'] / p['hanger_ft'], joint=10.0), prefer=r'1/2', avoid=r'anchor|coupling|nut|' + RENT)),
          ('anchor', ['beam clamp', 'concrete insert', 'wedge anchor'], None, 'ea', 'one structure attachment per hanger',
           C(pcs(lambda p: 1.0 / p['hanger_ft']), avoid=ELEC + r'|strut|pemb|' + RENT)),
          ('brace', ['sway brace attachment', 'seismic brace', 'sway brace'], None, 'ea',
           'lateral braces at 40 ft and longitudinal at 80 ft: two fittings each',
           C(pcs(2.0 * (1.0 / 40.0 + 1.0 / 80.0)), avoid=ELEC)),
          ('brace_pipe', ['schedule 40 black pipe 1', 'sch 40 black pipe 1', 'brace pipe', 'sch 40 black pipe', 'schedule 40 black pipe'], None, 'lf',
           'a {brace_len} ft brace member per brace + 5%; 21 ft joints',
           C(lin(lambda p: (1.0 / 40.0 + 1.0 / 80.0) * p['brace_len'] * 1.05, joint=21.0), prefer=r'sch(?:edule|\.)? ?40',
             avoid=SPR_FIT_AVOID + r'|nipple|tee|elbow|' + BIG_PIPE)),
          ('paint', ['pipe paint red', 'red enamel', 'fire red enamel'], None, 'gal', 'red paint at exposed mains: 0.002 gal per LF',
           C(need(0.002, 'gal'), avoid=RENT)),
      ], {'size': P(3, 'Main size', 'in', (SIZE_READ + r'(?:main|pipe)',)),
          'hanger_ft': P(12, 'Hanger spacing', 'ft', (r'hanger[s]?\s*(?:@|at)\s*(\d{1,2})\s*(?:ft|\')',)), 'drop': P(3, 'Rod drop', 'ft'),
          'branch_ft': P(10, 'Branch line spacing', 'ft'), 'grooved_tee': P(0, 'Grooved tees (1) or mechanical tees (0)', ''),
          'run_ft': P(100, 'Main length', 'ft'), 'brace_len': P(6, 'Brace length', 'ft')}),

    R('rc_sprinkler_riser', 'Sprinkler riser {size}": {riser}', 'fire sprinkler', 'count',
      r'sprinkler riser|riser assembly|riser manifold|alarm (?:check )?valve|riser check|wet pipe riser', [
          ('riser', ['alarm check valve', 'riser check valve', 'wet alarm valve', 'riser manifold', 'riser assembly', 'sprinkler riser'], None, 'ea',
           'one riser valve set', C(each(1), avoid=r'pipe|fitting|sign|gauge|switch|clamp|' + RENT)),
          ('gate', ['os&y gate valve', 'osy gate valve', 'grooved butterfly valve', 'butterfly valve with tamper'], None, 'ea', 'one control valve',
           C(each(1), prefer=r'os&y|osy', avoid=r'ball|globe|check|' + ELEC)),
          ('flow', ['waterflow switch', 'water flow switch', 'vane flow switch', 'flow switch'], None, 'ea', 'one waterflow switch',
           C(each(1), avoid=ELEC)),
          ('tamper', ['tamper switch', 'supervisory switch', 'valve tamper switch'], None, 'ea', 'one tamper switch on the control valve',
           C(each(1), avoid=ELEC)),
          ('gauge', ['sprinkler pressure gauge', 'water pressure gauge', 'pressure gauge'], None, 'ea', 'gauges above and below the check',
           C(each(2), avoid=r'air|tire|' + RENT)),
          ('gauge_valve', ['gauge valve', '3-way gauge valve', 'gauge cock'], None, 'ea', 'one valve under each gauge', C(each(2))),
          ('test', ['test and drain valve', 'test & drain', 'inspector test valve', 'inspectors test and drain'], None, 'ea',
           'one combination test and drain', C(each(1), avoid=r'backflow|' + RENT)),
          ('drain', ['schedule 40 black pipe 2', 'black steel pipe 2', 'galvanized pipe 2', 'drain pipe 2'], None, 'lf',
           '{drain_ft} ft of drain line to daylight + 5%; 21 ft joints', C(lin(lambda p: p['drain_ft'] * 1.05, joint=21.0),
                                                                           avoid=r'pvc|perforated|corrugated|copper|' + ELEC)),
          ('pipe', ['schedule 10 black pipe 4', 'grooved pipe 4', 'schedule 40 black pipe 4', 'black steel pipe 4'], None, 'lf',
           'riser height {height} ft + 4 ft of trim; 21 ft joints', C(lin(lambda p: p['height'] + 4.0, joint=21.0), prefer=r'\b4',
                                                                     avoid=SPR_FIT_AVOID + r'|nipple|tee|elbow')),
          ('coupling', ['grooved coupling', 'rigid grooved coupling'], None, 'ea', 'six grooved couplings at the valves and fittings',
           C(pcs(6))),
          ('elbow', ['grooved elbow', 'grooved 90'], None, 'ea', 'two grooved elbows', C(pcs(2))),
          ('tee', ['grooved tee'], None, 'ea', 'one grooved tee for the FDC or drain', C(pcs(1))),
          ('spool', ['flanged spool', 'flange spigot', 'riser flange adapter', 'flange adapter'], None, 'ea', 'one transition from the underground',
           C(each(1), avoid=r'pvc|dwv|copper|toilet|closet|' + RENT)),
          ('clamp', ['riser clamp', 'pipe riser clamp'], None, 'ea', 'riser clamps: one per {floor_ft} ft of riser, at least one',
           C(pcs(lambda p: max(1.0, math.ceil(p['height'] / p['floor_ft']))), avoid=ELEC)),
          ('relief', ['sprinkler pressure relief valve', 'pressure relief valve 1/2', 'relief valve'], None, 'ea', 'one relief valve on gridded systems',
           C(each(1), avoid=r't&p|water heater|gas|' + RENT)),
          ('gong', ['water motor gong', 'water motor alarm'], None, 'ea', 'one water motor gong where a local mechanical alarm is required',
           C(each(1), avoid=ELEC)),
          ('sign', ['control valve sign', 'hydraulic nameplate', 'sprinkler riser sign', 'sprinkler sign'], None, 'ea',
           'control valve sign and hydraulic nameplate', C(each(2))),
      ], {'size': P(4, 'Riser size', 'in', (SIZE_READ + r'(?:riser|alarm|check|os&y)',)), 'height': P(12, 'Riser height', 'ft'),
          'drain_ft': P(10, 'Drain line', 'ft'), 'floor_ft': P(12, 'Floor-to-floor height', 'ft')}),

    R('rf_floor_control', 'Floor control valve assembly: {valve}', 'fire sprinkler', 'count',
      r'floor control|zone control valve|sectional control valve', [
          ('valve', ['floor control valve assembly', 'floor control assembly', 'zone control valve', 'grooved butterfly valve'], None, 'ea',
           'one control valve with tamper', C(each(1), avoid=r'switch|gauge|sign|' + ELEC)),
          ('flow', ['waterflow switch', 'water flow switch', 'flow switch'], None, 'ea', 'one waterflow switch', C(each(1), avoid=ELEC)),
          ('tamper', ['tamper switch', 'supervisory switch'], None, 'ea', 'one tamper switch when the valve has none', C(each(1), avoid=ELEC)),
          ('test', ['test and drain valve', 'test & drain', 'inspector test valve'], None, 'ea', 'one test and drain', C(each(1))),
          ('gauge', ['sprinkler pressure gauge', 'pressure gauge'], None, 'ea', 'one gauge', C(each(1), avoid=r'air|tire')),
          ('coupling', ['grooved coupling', 'rigid grooved coupling'], None, 'ea', 'four grooved couplings', C(pcs(4))),
          ('drain', ['schedule 40 black pipe 1-1/4', 'black steel pipe 1-1/4', 'schedule 40 black pipe 2'], None, 'lf',
           '{drain_ft} ft of drain to the standpipe drain riser + 5%', C(lin(lambda p: p['drain_ft'] * 1.05, joint=21.0),
                                                                         avoid=r'pvc|perforated|copper|' + ELEC)),
          ('sign', ['control valve sign', 'sprinkler sign'], None, 'ea', 'one valve sign', C(each(1))),
      ], {'drain_ft': P(6, 'Drain line', 'ft')}),

    R('fdc', 'Fire department connection: {fdc}', 'fire sprinkler', 'count', r'fire department connection|\bfdc\b|siamese', [
        ('fdc', ['fire department connection', 'fdc', 'siamese connection'], None, 'ea', 'one FDC',
         C(each(1), avoid=r'check|drip|valve|plug|sign|' + RENT)),
        ('check', ['check valve 4', 'grooved check valve', 'fdc check valve', 'check valve'], None, 'ea', 'one check valve',
         C(each(1), prefer=r'\b4', avoid=r'backflow|dcda|alarm|' + RENT)),
        ('drip', ['ball drip', 'automatic ball drip', 'auto drip'], None, 'ea', 'one ball drip', C(each(1))),
        ('pipe', ['schedule 10 black pipe 4', 'black steel pipe 4', 'ductile iron pipe 4', 'grooved pipe 4'], None, 'lf',
         '{run} ft of pipe from FDC to riser + 5%; 21 ft joints', C(lin(lambda p: p['run'] * 1.05, joint=21.0), prefer=r'\b4',
                                                                   avoid=SPR_FIT_AVOID.replace('ductile|', '') + r'|nipple|tee|elbow')),
        ('elbow', ['grooved elbow 4', 'grooved elbow', 'grooved 90'], None, 'ea', 'three fittings on the lead', C(pcs(3))),
        ('coupling', ['grooved coupling', 'rigid grooved coupling'], None, 'ea', 'one per joint and two at each fitting and valve',
         C(pcs(lambda p: p['run'] / 21.0 + 8.0))),
        ('hanger', ['clevis hanger', 'band hanger'], None, 'ea', 'hangers at {hanger_ft} ft along the lead',
         C(pcs(lambda p: max(1.0, math.ceil(p['run'] / p['hanger_ft']))), avoid=ELEC + r'|duct|joist|' + RENT)),
        ('rod', ['all thread rod 1/2', 'threaded rod 1/2', 'all thread rod', 'threaded rod'], None, 'lf', '{drop} ft of rod per hanger',
         C(lin(lambda p: p['drop'] * max(1.0, math.ceil(p['run'] / p['hanger_ft'])), joint=10.0), avoid=r'anchor|coupling|nut|' + RENT)),
        ('sleeve', ['pipe sleeve', 'wall sleeve'], None, 'ea', 'one sleeve through the wall', C(each(1), avoid=r'bollard|' + ELEC)),
        ('link', ['link seal', 'modular seal', 'sleeve seal'], None, 'ea', 'one seal in the sleeve', C(each(1))),
        ('plug', ['fdc plug and chain', 'cap and chain', 'fdc plug'], None, 'ea', 'two plugs or caps with chains', C(each(2))),
        ('sign', ['fdc sign', 'auto sprinkler sign'], None, 'ea', 'one sign', C(each(1))),
    ], {'run': P(25, 'Lead from FDC to riser', 'ft'), 'hanger_ft': P(12, 'Hanger spacing', 'ft'), 'drop': P(2, 'Rod per hanger', 'ft')}),

    R('rf_standpipe_floor', 'Standpipe hose valve per floor {size}": {valve}', 'fire sprinkler', 'count',
      r'hose valve|fire hose valve|landing valve|standpipe', [
          ('valve', ['fire hose valve 2-1/2', 'hose valve 2-1/2', 'angle hose valve', 'landing valve', 'fire hose valve'], None, 'ea',
           'one 2-1/2" hose valve per floor', C(each(1), avoid=r'cabinet|cap|reducer|rack|garden|washing|bibb|' + RENT)),
          ('pipe', ['schedule 10 black pipe 6', 'schedule 10 black pipe 4', 'schedule 40 black pipe 6', 'standpipe pipe', 'grooved pipe 6'], None, 'lf',
           'one {floor_ft} ft floor of riser + 5%; 21 ft joints', C(lin(lambda p: p['floor_ft'] * 1.05, joint=21.0), prefer=r'\b[46]\b',
                                                                   avoid=SPR_FIT_AVOID + r'|nipple|tee|elbow|valve')),
          ('tee', ['grooved reducing tee', 'grooved tee', 'mechanical tee'], None, 'ea', 'one tee for the hose outlet', C(pcs(1))),
          ('coupling', ['grooved coupling', 'rigid grooved coupling'], None, 'ea', 'a coupling per joint plus two at the tee',
           C(pcs(lambda p: p['floor_ft'] / 21.0 + 2.0))),
          ('nipple', ['grooved nipple 2-1/2', 'black nipple 2-1/2', 'nipple 2-1/2'], None, 'ea', 'one nipple to the valve', C(pcs(1))),
          ('cap', ['hose valve cap and chain', 'cap and chain', 'hose cap'], None, 'ea', 'one cap and chain', C(pcs(1))),
          ('clamp', ['riser clamp', 'pipe riser clamp'], None, 'ea', 'one riser clamp per floor', C(pcs(1), avoid=ELEC)),
          ('cabinet', ['hose valve cabinet', 'fire hose cabinet', 'valve cabinet'], None, 'ea', 'one cabinet where valves are recessed',
           C(each(1), avoid=r'extinguisher|' + RENT)),
          ('sign', ['standpipe sign', 'fire hose valve sign'], None, 'ea', 'one sign at the landing', C(each(1))),
      ], {'floor_ft': P(12, 'Floor-to-floor height', 'ft'), 'size': P(6, 'Standpipe size', 'in', (SIZE_READ + r'(?:standpipe|riser)',))}),

    R('rc_dry_pipe_system', 'Dry pipe valve and accessories: {valve}', 'fire sprinkler', 'count', r'dry pipe|dry valve|preaction|deluge', [
        ('valve', ['dry pipe valve', 'dry valve', 'preaction valve', 'deluge valve'], None, 'ea', 'one valve',
         C(each(1), avoid=r'compressor|gauge|trim|switch|' + RENT)),
        ('trim', ['dry valve trim', 'valve trim kit', 'preaction trim'], None, 'ea', 'one trim package', C(each(1))),
        ('accel', ['accelerator', 'quick opening device'], None, 'ea', 'one accelerator on systems over 500 gallons', C(each(1))),
        ('comp', ['riser mounted air compressor', 'sprinkler air compressor', 'air compressor', 'nitrogen generator'], None, 'ea', 'one air supply',
         C(each(1), avoid=RENT)),
        ('amd', ['air maintenance device'], None, 'ea', 'one air maintenance device', C(each(1))),
        ('gate', ['os&y gate valve', 'osy gate valve', 'grooved butterfly valve'], None, 'ea', 'one control valve', C(each(1), avoid=ELEC)),
        ('tamper', ['tamper switch', 'supervisory switch'], None, 'ea', 'one tamper switch', C(each(1), avoid=ELEC)),
        ('alarm', ['alarm pressure switch', 'pressure switch'], None, 'ea', 'one alarm pressure switch', C(each(1), avoid=ELEC)),
        ('low_air', ['low air pressure switch', 'low air switch'], None, 'ea', 'one low air supervisory switch', C(each(1), avoid=ELEC)),
        ('gauge', ['sprinkler pressure gauge', 'air pressure gauge', 'pressure gauge'], None, 'ea', 'water and air gauges', C(each(2), avoid=r'tire')),
        ('drip', ['auxiliary drain', 'drum drip', 'condensate drain'], None, 'ea', '{aux} low-point drains', C(pcs(lambda p: p['aux']))),
        ('test', ['test and drain valve', 'test & drain', 'inspector test valve'], None, 'ea', 'one test and drain', C(each(1))),
        ('tubing', ['copper tube 1/2', 'air line', 'copper tubing 1/2'], None, 'lf', '{air_ft} ft of air line', C(lin(lambda p: p['air_ft']))),
        ('coupling', ['grooved coupling', 'rigid grooved coupling'], None, 'ea', 'six grooved couplings', C(pcs(6))),
        ('sign', ['control valve sign', 'dry system sign', 'sprinkler sign'], None, 'ea', 'one sign', C(each(1))),
    ], {'aux': P(2, 'Auxiliary drains', 'EA'), 'air_ft': P(20, 'Air line', 'ft')}),

    R('rf_sprinkler_hanger', 'Sprinkler hanger with rod: {hanger}', 'fire sprinkler', 'count',
      r'clevis hanger|band hanger|ring hanger|sprinkler hanger|swivel ring', [
          ('hanger', ['sprinkler hanger', 'adjustable band hanger', 'swivel ring hanger', 'clevis hanger', 'band hanger'], None, 'ea', 'one hanger',
           C(each(1), avoid=ELEC + r'|duct|joist|wire|' + RENT)),
          ('rod', ['all thread rod 3/8', 'threaded rod 3/8', 'all thread rod', 'threaded rod'], None, 'lf', '{rod} ft of rod; 10 ft sticks',
           C(lin(lambda p: p['rod'], joint=10.0), avoid=r'anchor|coupling|nut|' + RENT)),
          ('clamp', ['beam clamp', 'top beam clamp', 'concrete insert', 'ceiling flange'], None, 'ea', 'one structure attachment',
           C(pcs(1), avoid=ELEC + r'|strut|' + RENT)),
          ('strap', ['retaining strap', 'beam clamp retaining strap'], None, 'ea', 'a retaining strap on C-type clamps', C(pcs(1))),
          ('nut', ['hex nut 3/8', 'rod nut', 'hex nut'], None, 'ea', 'two nuts', C(pcs(2), avoid=r'wire nut|' + ELEC)),
          ('washer', ['flat washer 3/8', 'flat washer'], None, 'ea', 'two washers', C(pcs(2))),
      ], {'rod': P(2, 'Rod per hanger', 'ft')}),

    R('rf_seismic_brace', 'Seismic sway brace: {attach}', 'fire sprinkler', 'count',
      r'sway brace|seismic brace|brace attachment|fast clamp', [
          ('attach', ['sway brace pipe attachment', 'sway brace attachment', 'seismic brace pipe clamp', 'sway brace'], None, 'ea',
           'one fitting at the pipe', C(each(1), avoid=ELEC + r'|duct|' + RENT)),
          ('struct', ['sway brace structure attachment', 'structural attachment', 'swivel brace attachment', 'brace end fitting'], None, 'ea',
           'one fitting at the structure', C(each(1), avoid=ELEC)),
          ('pipe', ['schedule 40 black pipe 1', 'sch 40 black pipe 1', 'black steel pipe 1', 'brace pipe', 'sch 40 black pipe',
                     'schedule 40 black pipe'], None, 'lf',
           '{brace_len} ft brace member + 5%; 21 ft joints', C(lin(lambda p: p['brace_len'] * 1.05, joint=21.0), prefer=r'sch(?:edule|\.)? ?40',
                                                            avoid=SPR_FIT_AVOID + r'|nipple|tee|elbow|' + BIG_PIPE)),
          ('anchor', ['wedge anchor', 'concrete anchor', 'expansion anchor'], None, 'ea', 'one listed anchor into concrete',
           C(pcs(1), avoid=r'pemb|anchor rod|' + RENT)),
      ], {'brace_len': P(6, 'Brace length', 'ft')}),
]

# Parts that must be the primary's own pipe size when both names state one (a 4" riser takes 4" couplings, never 1").
SAME_SIZE = {
    'sprinkler_branch': ('outlet', 'coupling', 'hanger', 'cap'),
    'rc_sprinkler_main': ('coupling', 'tee', 'elbow', 'cap', 'hanger'),
    'rc_sprinkler_riser': ('gate', 'flow', 'pipe', 'coupling', 'elbow', 'tee', 'spool'),
    'rc_dry_pipe_system': ('gate', 'coupling', 'trim'),
    'fdc': ('check', 'pipe', 'elbow', 'coupling', 'hanger'),
    'rf_floor_control': ('flow', 'coupling'),
}
for _r in RECIPES:
    for _c in _r['components']:
        if _c['key'] in SAME_SIZE.get(_r['id'], ()):
            _c['match_size'] = True
