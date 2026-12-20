"""The checker after an assembly is built (no model): every part either passes every check ("high", priced) or says,
in one plain line, what the person finishes ("check", shown prefilled and not priced until they confirm it). We price
only what we are measured to get right: the company's own estimates and saved assemblies, parts one of its items
answers word for word, and recipe parts with the recipe's quantities; AI-added parts and AI quantities wait for them.

Checks, in order (the first that fails is the reason shown):

- unit fit: the item's unit gives the amount the part needs (a box says how many it holds, a roll how long it is);
- quantity range: the amount per unit of the assembly is inside the range for that kind of part and measure, from one
  table shared by every division (``BANDS``: board per SF, studs per LF, CY of concrete per SF, gallons of paint per
  SF, wire per device ...), or the recipe's own figure when a recipe gives one, or the company's history;
- trade fit: the item is filed under the assembly's trade (or under none);
- duplicates: the same item twice in one assembly;
- price sanity: a price of 0, or more than 10x the median of the company's items in the same unit and trade;
- where it came from: parts the AI added on its own, and quantities no rule or table can confirm, are shown to check.

A new trade inherits every check: the table is keyed by the kind of part and the assembly's measure, not by trade.
"""
from __future__ import annotations

import re
import statistics

import library_qty as Q

# (kind of part, words in the item name, {measure: (plain kind, min, max)}): amounts per ONE unit of the assembly's
# measure (per SF of area, per LF of run, per each, per CY), waste included, wide enough for one or two layers, both
# sides or a tall wall, narrow enough to catch a box counted as a piece or a 100 ft roll counted as a foot.
BANDS = [
    ('board', r'gyp|gwb|drywall|sheetrock|cement board|backer ?board|densglas|sheathing|plywood|\bosb\b|cover ?board|polyiso|'
              r'\bxps\b|\beps\b|rigid insul|foam board|insulation board|fiberboard|hardboard|\bmdf\b|plyform|form panel',
     {'area': ('sf', 0.9, 4.6), 'linear': ('sf', 2.0, 90.0), 'count': ('sf', 1.0, 400.0)}),
    ('roll membrane', r'membrane|underlayment|\bfelt\b|house ?wrap|building wrap|vapor|air barrier|\bwrb\b|\btpo\b|\bepdm\b|\bpvc membrane|'
                      r'mod(?:ified)? ?bit|\bsbs\b|\bapp\b|base sheet|cap sheet|ply sheet|geotextile|filter fabric|landscape fabric|'
                      r'poly(?:ethylene)? sheet|visqueen|waterproofing sheet|drain(?:age)? (?:mat|board)|ice (?:and|&) water',
     {'area': ('sf', 0.9, 4.5), 'linear': ('sf', 0.2, 40.0), 'count': ('sf', 1.0, 300.0)}),
    ('surface', r'shingle|siding|lap siding|panel|tile|carpet|broadloom|\blvp\b|\blvt\b|\bvct\b|plank|sheet vinyl|laminate floor|'
                r'hardwood|ceiling tile|\bact\b|acoustical|pavers?|turf|sod\b|wallcovering|wall covering|veneer stone|stone veneer|'
                r'roof panel|metal panel|decking|deck board|composite deck',
     {'area': ('sf', 0.9, 1.6), 'linear': ('sf', 1.0, 40.0), 'count': ('sf', 1.0, 400.0)}),
    ('masonry unit', r'\bcmu\b|block|brick|\bunit\b.*masonry|glass block',
     {'area': ('ea', 0.9, 8.5), 'linear': ('ea', 1.0, 140.0), 'count': ('ea', 1.0, 600.0)}),
    ('framing member', r'\bstud\b|studs\b|\bjoist|rafter|\btruss|purlin|\bgirt\b|header|blocking|furring|hat channel|\bz ?furring|'
                       r'\d{3}s\d{3}|\b2x\d{1,2}\b|\b4x\d{1,2}\b|\b6x\d{1,2}\b|\blvl\b|glulam|\bpsl\b',
     {'area': ('lf', 0.15, 6.0), 'linear': ('lf', 1.5, 45.0), 'count': ('lf', 1.0, 400.0)}),
    ('track', r'\btrack\b|\btrk\b|runner|\bplate\b(?!.*(?:wall|face|cover|switch|blank|device|kick|push|base))|sill plate|'
              r'top plate|bottom plate|\d{3}t\d{3}|channel|angle|main tee|cross tee|wall molding|wall angle',
     {'area': ('lf', 0.05, 3.0), 'linear': ('lf', 0.9, 6.0), 'count': ('lf', 0.5, 60.0)}),
    ('fastener', r'screw|\bscr\b|nail|staple|\bpins?\b|fastener|\brivet|\btapcon|\bpda\b|powder|shot|\bbolts?\b|anchor|toggle|'
                 r'\btie wire\b|\bties?\b|plates? (?:and|&) screws|insulation plate|stress plate|\bclip|hanger wire|wire tie',
     {'area': ('ea', 0.01, 16.0), 'linear': ('ea', 0.1, 120.0), 'count': ('ea', 0.5, 300.0), 'volume': ('ea', 1.0, 400.0)}),
    ('joint compound', r'joint (?:compound|cmpd)|\bjt cmpd|\bmud\b|topping|all ?purp|setting compound|easy sand|spackle|patch',
     {'area': ('gal', 0.002, 0.06), 'linear': ('gal', 0.01, 1.2), 'count': ('gal', 0.02, 2.0)}),
    ('tape', r'\btape\b|mesh tape|joint tape|paper tape|seam tape|flashing tape|foil tape',
     {'area': ('lf', 0.05, 2.0), 'linear': ('lf', 0.5, 20.0), 'count': ('lf', 0.5, 60.0)}),
    ('coating', r'paint|primer|stain|sealer|coating|enamel|epoxy|urethane finish|varnish|dryfall|elastomeric|block fill|'
                r'curing compound|cure ?(?:and|&) ?seal|bond(?:ing)? agent|water ?repellent|dampproof|fluid.applied|'
                r'liquid membrane|roof coating|lacquer',
     {'area': ('gal', 0.001, 0.08), 'linear': ('gal', 0.0005, 0.5), 'count': ('gal', 0.01, 3.0)}),
    ('sealant', r'sealant|caulk|\bslnt\b|silicone|urethane|foam sealant|fire ?stop|firestop|backer rod|glazing tape|putty',
     {'area': ('gal', 0.00005, 0.05), 'linear': ('gal', 0.0005, 0.12), 'count': ('gal', 0.002, 1.0)}),
    ('adhesive', r'adhesive|glue|mastic|cement(?! board)(?!.*(?:portland|mix|bag))|bonding|thinset|thin.set|mortar.*tile|grout.*tile',
     {'area': ('gal', 0.0008, 0.06), 'linear': ('gal', 0.0005, 0.2), 'count': ('gal', 0.002, 1.0)}),
    ('concrete', r'ready[- ]?mix|concrete(?! (?:block|anchor|screw|saw|sealer|form|nail|paver))|\b\d{4} ?psi|flowable fill|lean mix|'
                 r'shotcrete|grout fill|cell grout|\bgrout\b(?!.*tile)|core fill',
     {'area': ('cy', 0.002, 0.15), 'linear': ('cy', 0.004, 1.6), 'count': ('cy', 0.01, 25.0), 'volume': ('cy', 0.95, 1.2)}),
    ('mortar', r'mortar|masonry cement|type [nsm] |portland',
     {'area': ('lb', 0.3, 20.0), 'linear': ('lb', 1.0, 200.0), 'count': ('lb', 1.0, 300.0)}),
    ('reinforcing', r'rebar|reinforc|\b#\s?[3-9]\b.*(?:bar|grade|gr)|\bbar\b.*#|deformed|dowel|\bwwf\b|\bwwm\b|wire mesh|welded wire|'
                    r'joint reinforc|ladder|truss.type|dur-?o-?wal',
     {'area': ('lb', 0.05, 12.0), 'linear': ('lb', 0.3, 80.0), 'count': ('lb', 0.5, 600.0), 'volume': ('lb', 30.0, 400.0)}),
    ('aggregate', r'gravel|stone|\bbase\b|aggregate|crusher|\bsand\b|fill\b|borrow|topsoil|soil|mulch|riprap|bedding|screenings|'
                  r'asphalt|\bhma\b|binder course|surface course|millings',
     {'area': ('cy', 0.002, 0.25), 'linear': ('cy', 0.01, 4.0), 'count': ('cy', 0.05, 40.0), 'volume': ('cy', 0.9, 1.6)}),
    ('lumber', r'\blumber\b|\bspf\b|\bdf\b|\bsyp\b|\bpt\b|pressure.treated|\bhem.fir|\bcedar\b|\bredwood\b',
     {'area': ('bf', 0.2, 8.0), 'linear': ('bf', 1.0, 60.0), 'count': ('bf', 1.0, 400.0)}),
    ('run', r'pipe|conduit|\bemt\b|\bimc\b|\brmc\b|tubing|\bpex\b|\bcpvc\b|duct(?!.*(?:tape|sealant|mastic|wrap))|flex|wire\b|\bcable|'
            r'thhn|thwn|xhhw|romex|\bnm-?b\b|\bmc\b|\bcat ?\d|coax|fiber|cord|gutter|downspout|rail|handrail|guardrail|fence fabric|'
            r'chain ?link|fabric.*fence|curb|trench drain|edging|weatherstrip',
     {'area': ('lf', 0.003, 3.0), 'linear': ('lf', 0.8, 6.0), 'count': ('lf', 0.5, 400.0), 'volume': ('lf', 0.5, 50.0)}),
    ('trim', r'\btrim\b|molding|moulding|casing|\bbase\b(?:board)?|crown|corner ?bead|\bbead\b|j-?channel|starter|flashing|coping|'
             r'drip edge|\bedge\b|ridge|hip|valley|reveal|cap\b|nosing|threshold|transition|reducer|stair nose|cove',
     {'area': ('lf', 0.005, 2.0), 'linear': ('lf', 0.8, 5.0), 'count': ('lf', 1.0, 120.0)}),
    ('fitting', r'fitting|elbow|\bell\b|\btee\b|coupling|\bcplg\b|connector|\bconn\b|adapter|union|reducer|cap\b|plug|nipple|'
                r'bushing|wye|sanitary tee|cleanout|strap|hanger|support|clamp|bracket|unistrut|strut|beam clamp|threaded rod|'
                r'\brod\b|draw band|sleeve|escutcheon|flange|gasket|valve(?! box)|stop\b',
     {'area': ('ea', 0.0005, 2.0), 'linear': ('ea', 0.02, 4.0), 'count': ('ea', 0.1, 40.0), 'volume': ('ea', 0.05, 20.0)}),
    ('device', r'\bbox\b|receptacle|switch|device|wallplate|wall plate|cover plate|mud ring|plaster ring|fixture|luminaire|troffer|'
               r'light|lamp|sensor|detector|horn|strobe|speaker|camera|reader|jack|outlet|faceplate|patch|head\b|sprinkler|diffuser|'
               r'grille|register|damper|thermostat|valve box|lavatory|water closet|toilet|urinal|sink|faucet|drain|carrier|'
               r'heater|fan|unit\b|door\b|frame|hinge|lockset|closer|exit device|stop\b|kick ?plate|silencer|hardware|accessor|'
               r'grab bar|dispenser|mirror|sign\b|partition|locker|bench|hook|shelf|cabinet|countertop|window|blind|shade|'
               r'bollard|post\b|manhole|catch basin|inlet|structure|hydrant|meter|tap\b|appliance|equipment',
     {'area': ('ea', 0.0002, 1.5), 'linear': ('ea', 0.002, 3.0), 'count': ('ea', 0.05, 12.0), 'volume': ('ea', 0.01, 10.0)}),
    ('insulation', r'insul|batt|blanket|fiberglass|mineral wool|rock ?wool|\bmw\b|cellulose|spray foam|blown',
     {'area': ('sf', 0.9, 2.3), 'linear': ('sf', 2.0, 40.0), 'count': ('sf', 1.0, 200.0)}),
    ('rental', r'rental|rent\b|scaffold|lift\b|boom|scissor|excavator|loader|dumpster|roll.?off|toilet rental|porta|fence rental|'
               r'temporary|temp\b|generator|crane',
     {}),
]
_BANDS = [(name, re.compile(rx, re.I), m) for name, rx, m in BANDS]


def part_type(name) -> str:
    """The kind of part an item name is ("board", "fastener", "coating" ...), '' when the table has none."""
    for kind, rx, _ in _BANDS:
        if rx.search(str(name or '')):
            return kind
    return ''


def band(name, measure) -> tuple[str, str, float, float] | None:
    """(part type, plain kind, min, max) of an item in an assembly of this measure, or None."""
    for kind, rx, m in _BANDS:
        if rx.search(str(name or '')):
            got = m.get(measure)
            return (kind, *got) if got else None
    return None


def per_plain(qty_per, kind, unit, name) -> float | None:
    """The plain amount (of `kind`) that `qty_per` of the item (in its own unit) gives: the inverse of item_units."""
    one = Q.item_units(1.0, kind, unit, name)
    return qty_per / one if one and qty_per else None


def expected_range(item: dict, measure: str, *, reference=None) -> dict | None:
    """{min, max, unit, plain}: the range of the item's quantity (in its own unit) per unit of the assembly; from a
    reference figure (the recipe's rule or the company's history, +/-15 %) when there is one, else the shared table."""
    if reference:
        return {'min': round(reference * 0.85, 6), 'max': round(reference * 1.15, 6), 'unit': item.get('unit') or 'ea',
                'from': 'reference'}
    b = band(item.get('name'), measure)
    if not b:
        return None
    ptype, kind, lo, hi = b
    one = Q.item_units(1.0, kind, item.get('unit'), item.get('name'))
    if not one:
        return {'min': None, 'max': None, 'unit': item.get('unit') or 'ea', 'from': ptype, 'plain': kind, 'no_unit': True}
    return {'min': round(lo * one, 8), 'max': round(hi * one, 8), 'unit': item.get('unit') or 'ea', 'from': ptype,
            'plain': kind, 'plain_min': lo, 'plain_max': hi}


def _fmt(v) -> str:
    if v is None:
        return '?'
    if v >= 100:
        return f'{v:,.0f}'
    if v >= 1:
        return f'{v:.3g}'
    return f'{v:.2g}'


MEASURE_WORD = {'area': 'SF', 'linear': 'LF', 'count': 'each', 'volume': 'CY'}


def check_assembly(asm: dict, items_by_id: dict, *, trades_ok=None) -> dict:
    """Grade each bound part of a built assembly in place: confidence "high" | "check", check_reason, expected; and the
    assembly's checks_failed. `trades_ok`: the trades whose items belong (the assembly's trade, its recipe's)."""
    measure = asm.get('measure') or 'count'
    per = MEASURE_WORD.get(measure, measure)
    seen = {}
    failed = 0
    medians = _medians(items_by_id)
    for c in asm.get('components') or []:
        if not c.get('bound'):
            continue
        item = items_by_id.get(c.get('item_id')) or {'name': c.get('item'), 'unit': c.get('unit'), 'unit_cost': c.get('unit_cost')}
        reason, exp = _first_failure(c, item, measure, per, seen, medians, trades_ok)
        c['confidence'] = 'check' if reason else 'high'
        c['check_reason'] = reason
        c['included'] = not reason        # priced only when every check passes; the rest waits for the person
        if exp and exp.get('min') is not None:
            c['expected'] = {'min': exp['min'], 'max': exp['max'], 'unit': exp['unit']}
        failed += bool(reason)
        seen.setdefault(c.get('item_id'), c.get('key'))
    asm['checks_failed'] = failed
    bound = [c for c in asm.get('components') or [] if c.get('bound')]
    asm['cost_per_unit'] = round(sum(c.get('cost_per') or 0 for c in bound if c.get('included')), 4) if bound else asm.get('cost_per_unit')
    asm['cost_if_confirmed'] = round(sum(c.get('cost_per') or 0 for c in bound), 4) if bound else asm.get('cost_per_unit')
    asm['to_finish'] = failed + len(asm.get('missing') or [])
    asm['status'] = 'ready' if not asm['to_finish'] else 'to_finish'
    return asm


def _first_failure(c, item, measure, per, seen, medians, trades_ok):
    stage, qsrc = c.get('stage') or c.get('source') or '', c.get('qty_source') or ''
    qty = c.get('qty_per') or 0
    unit = item.get('unit') or c.get('unit') or 'ea'
    # duplicates (wire split by color shares one part on purpose)
    if c.get('item_id') in seen and not str(c.get('key') or '').startswith(str(seen[c.get('item_id')]) + '_'):
        return 'This item is already in the assembly once.', None
    # price sanity
    price = item.get('unit_cost') if item.get('unit_cost') is not None else c.get('unit_cost')
    if price is not None and float(price) <= 0:
        return 'Its price is $0.', None
    med = medians.get((str(unit).lower(), part_type(item.get('name'))))
    if price is not None and med and float(price) > 10 * med:
        return f'Its price (${float(price):,.2f}/{unit}) is over 10x what your other items of this kind cost.', None
    # unit fit
    if qsrc == 'ai_draft':
        exp = expected_range(item, measure)
        what = f"{unit}" if unit else 'its unit'
        return (f"The item's unit ({what}) doesn't say how much it holds, so the quantity is the AI's estimate.", exp)
    # quantity range
    reference = c.get('reference_qty')
    f = c.get('per_measure', 1.0)
    exp = expected_range(item, measure, reference=reference) if qsrc not in ('rule', 'history', 'history_rate', 'remembered', 'remembered_qty', 'person') and f else None
    if exp and exp.get('min') is not None and f and f != 1.0:
        exp = {**exp, 'min': round(exp['min'] / f, 8), 'max': round(exp['max'] / f, 8)}     # per SF of wall, as qty_per is
    if exp and exp.get('min') is not None and qty and not (exp['min'] <= qty <= exp['max']):
        plain = exp.get('plain')
        got_plain = per_plain(qty * (f or 1.0), plain, unit, item.get('name')) if plain else None
        if plain and got_plain is not None:
            return (f"Expected about {_fmt(exp['plain_min'])}-{_fmt(exp['plain_max'])} {plain.upper()} per {per} for {exp['from']}; "
                    f"got {_fmt(got_plain)}.", exp)
        return f"Expected {_fmt(exp['min'])}-{_fmt(exp['max'])} {unit} per {per}; got {_fmt(qty)}.", exp
    # trade fit
    t = item.get('_trade') or ''
    if trades_ok and t and t not in trades_ok and (c.get('source') or stage) in ('ai', 'rules'):
        return f'It is filed under {t}, not this assembly\'s trade.', exp
    # where it came from
    if stage == 'ai' and c.get('role') == 'extra':
        return 'Added by the AI: not a usual part of this assembly. Keep it if your crews buy it.', exp
    if c.get('optional'):
        return 'Often part of this assembly, not always: keep it if your crews buy it.', exp
    if (c.get('source') or stage) == 'rules':
        return 'Matched by name only: check it is the right one.', exp
    if stage == 'ai' and c.get('lexical') is False:
        return f"It doesn't read like a {c.get('wants') or 'part of this kind'}.", exp
    if qsrc in ('ai_amount', 'ai_draft', 'history_rate'):
        # measured 2026-12-10: the AI's own quantities land within 5 % of the company's about a third of the time, so
        # they are a starting figure for the person, never a priced one
        return f"Set your quantity: ours ({_fmt(qty)} {unit} per {per}) is an estimate.", exp
    return '', exp


def _medians(items_by_id: dict) -> dict:
    groups = {}
    for it in items_by_id.values():
        if it.get('unit_cost') is None:
            continue
        try:
            groups.setdefault((str(it.get('unit') or 'ea').lower(), part_type(it.get('name'))), []).append(float(it['unit_cost']))
        except (TypeError, ValueError):
            continue
    return {k: statistics.median(v) for k, v in groups.items() if len(v) >= 5}
