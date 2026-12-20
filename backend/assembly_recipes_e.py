"""Assembly recipes for divisions 10 (specialties), 11 (equipment), 12 (furnishings) and 14 (conveying), with every part a
crew buys for the work, not only the headline item.

Each part says how much of what ONE unit of the assembly takes (one elevator, one toilet compartment, one SF of wall
protection, one LF of casework), waste included, and the rule beside it says the practice behind the number. The numbers an
estimator changes (stops, rise, floor-to-floor height, stalls per room, compartments in a row, window size) are recipe
parameters, read from item and bid names where a name carries them.

Parts never take a rental, a per-day or a monthly charge (a permanent part is bought once), and parts that share a word
with another trade keep apart: an elevator pit ladder and bumper kit is never a loading dock bumper, a hoistway or
dumbwaiter door is never a building door, a gravity hinge for a toilet partition is never a butt hinge.

A recipe id that already exists in assembly_recipes_c.py is replaced here by a fuller version with the same measure and
the same parameter meanings; the other ids start with re_.
"""
from __future__ import annotations

import math

from assembly_recipes_b import C, R as _R, each, fast, first, pack
from assembly_recipes_divs import P, _u, need

# ── shared words ───────────────────────────────────────────────────────────────────────────────────────────────────────
# a rented machine, a day rate or a monthly service is never a permanent part
RENT = r'rental|\brent(?:ed|s)?\b|per (?:day|week|wk|month|mo)\b|/\s*(?:day|wk|week|mo|month)\b|\bdaily\b|\bweekly\b|\bmonthly\b'
# building doors and their frames, which a hoistway, dumbwaiter or partition door never is
BLDG_DOOR = (r'hollow metal|\bhm\b|wood door|solid core|hollow core|storefront|overhead door|coiling|sectional|garage|'
             r'fire door|frame only|pre-?hung|interior door|exterior door|slab door|bi-?fold|patio|french door|flush door|'
             r'access door|access panel')
# what makes a part belong to an elevator, never to a dock, a partition or a building door
ELEV = r'elevator|hoistway|\bpit ladder|\bpit\b.*bumper|buffer|dumbwaiter|\bcab\b'
DOCK = r'dock|truck|trailer|loading'
ANCHOR_AVOID = r'anchor bolt.*(?:column|pemb)|chemical|epoxy|rebar|tie[- ]?down|helical|earth|ground anchor'
POWER_AVOID = r'connector|coupling|strap|fitting|elbow|body|bushing|locknut|hanger|clamp|box|cutter|bender|reamer'


def R(rid, name, trade, measure, detect, parts, params=None):
    """assembly_recipes_b.R, with the rental words added to every part's avoid."""
    rec = _R(rid, name, trade, measure, detect, parts, params)
    for comp in rec['components']:
        comp['avoid'] = f"(?:{comp['avoid']})|{RENT}" if comp.get('avoid') else RENT
    return rec


def tubes(count):
    """Sealant and adhesive: `count` tubes per unit, bought by the tube, the cartridge or each."""
    def cover(p, unit, name):
        c = count(p) if callable(count) else count
        return 1.0 / c if c and _u(unit) in ('ea', 'tube', 'cartridge', 'sausage', '') else None
    return cover


def bags(lb_per_unit):
    """Bagged concrete or grout: `lb_per_unit` pounds per unit, by the bag (its size in the name, else 80 lb) or the lb."""
    return pack(lambda p: 80.0 / (lb_per_unit(p) if callable(lb_per_unit) else lb_per_unit), 80, 'lb')


def lf_or_ea(feet, pieces):
    """A part sold by the foot or as a piece (a length in its name, else `pieces` per unit when sold each)."""
    return first(need(feet, 'lf'), need(pieces, 'ea'))


def sf_or_ea(sf, pieces):
    """A part sold by the SF (or a sheet size in its name), else `pieces` each per unit."""
    return first(need(sf, 'sf'), need(pieces, 'ea'))


def _hoist(p):
    """Hoistway height from pit floor to the underside of the overhead: rise + pit + overhead."""
    return p['rise_ft'] + p['pit_ft'] + p['overhead_ft']


def _brackets(p, lines):
    """Rail brackets: one per rail line at every {bracket_ft} of hoistway height, plus one at the top."""
    return lines * (math.ceil(_hoist(p) / p['bracket_ft']) + 1)


STOPS_READ = (r'(\d{1,2})\s*[- ]?stops?\b', r'(\d{1,2})\s*[- ]?(?:landings?|levels?)\b', r'\b(\d{1,2})\s*/\s*\d{1,2}\s*(?:stops?|openings?)')
RISE_READ = (r"(\d{1,3}(?:\.\d+)?)\s*(?:'|ft|feet)\s*(?:-\s*\d{1,2}\s*(?:\"|in)\s*)?(?:of\s*)?(?:rise|travel)",
             r"(?:rise|travel)\s*(?:of\s*|=\s*|:\s*)?(\d{1,3}(?:\.\d+)?)\s*(?:'|ft|feet)")


def stops(default):
    return P(default, 'Stops (landings served)', 'ea', STOPS_READ)


def rise(default):
    return P(default, 'Rise (travel, bottom to top landing)', 'ft', RISE_READ)


# ── parts the elevators share ──────────────────────────────────────────────────────────────────────────────────────────
def _elevator_common(entrance_avoid=''):
    """Cab, entrances, fixtures, pit and power parts every elevator has, whatever drives it."""
    return [
        ('controller', ['elevator controller', 'elevator control panel', 'microprocessor controller'], 1, 'ea',
         'one controller per car', {'avoid': r'irrigation|lighting|hvac|motor starter|temperature|pump controller|fire pump'}),
        ('cab', ['elevator cab', 'cab interior', 'cab finish package', 'elevator cab interior'], 1, 'ea',
         'one cab (shell, ceiling, wall panels, handrail, flooring allowance)', {'avoid': r'pad|blanket|protect|taxi'}),
        ('car_door', ['elevator car door', 'car door panel', 'car gate'], 1, 'ea', 'one car door (or pair of panels) per car',
         {'avoid': BLDG_DOOR + r'|carport|railcar|hoistway|dumbwaiter'}),
        ('operator', ['elevator door operator', 'car door operator', 'closed loop door operator'], 1, 'ea',
         'one door operator on the car', {'avoid': r'garage|overhead|swing|low[- ]energy|ada door|handicap|automatic door operator|sliding door operator|gate operator'}),
        ('entrance', ['hoistway entrance', 'elevator entrance', 'hoistway door', 'landing door', 'elevator hoistway door'], lambda p: p['stops'], 'ea',
         'one hoistway entrance (door panels, frame, header, sill, hanger and interlock) per stop',
         {'avoid': BLDG_DOOR + r'|dumbwaiter|platform lift|wheelchair' + entrance_avoid, 'prefer': r'elevator|hoistway'}),
        ('sill_angle', ['sill support angle', 'hoistway sill angle', 'entrance sill angle'], lambda p: p['stops'] * (p['door_w'] + 1.0), 'lf',
         'one sill support angle per stop, the opening width {door_w} ft + 1 ft'),
        ('toe_guard', ['toe guard', 'car toe guard'], 1, 'ea', 'one toe guard under the car sill'),
        ('hall_station', ['hall station', 'hall call station', 'hall push button', 'hall call button'], lambda p: p['stops'], 'ea',
         'one hall call station per stop (up/down at middle stops)', {'avoid': r'fire alarm|pull station|nurse|intercom|card reader'}),
        ('lantern', ['hall lantern', 'hall position indicator', 'hall lantern and position indicator'], lambda p: p['stops'], 'ea',
         'one hall lantern or position indicator per stop'),
        ('car_station', ['car operating panel', 'car station', 'car operating station'], 1, 'ea', 'one car operating panel (two on large cars)'),
        ('phone', ['elevator emergency phone', 'elevator phone', 'emergency telephone', 'emergency communication'], 1, 'ea',
         'one hands-free emergency phone in the car', {'avoid': r'blue light|parking|tower|area of refuge'}),
        ('fire_key', ['fire service key switch', 'firefighter key switch', 'fire service panel'], 1, 'ea',
         'one Phase I fire service key switch at the recall landing'),
        ('travel_cable', ['traveling cable', 'travel cable', 'elevator traveling cable'], lambda p: p['rise_ft'] + 25.0, 'lf',
         'one traveling cable: about the rise {rise_ft} ft + 25 ft for the loop and both terminations'),
        ('rail', ['elevator guide rail', 'car guide rail', 'guide rail', 't-rail'], lambda p: p['car_lines'] * _hoist(p) * 1.05, 'lf',
         '{car_lines} car rail lines the hoistway height (rise {rise_ft} + pit {pit_ft} + overhead {overhead_ft} ft) + 5%',
         {'avoid': r'guardrail|guard rail|handrail|dumbwaiter|counterweight|cwt|closet|drawer|curtain|shower|dock|wheel guide|platform lift'}),
        ('bracket', ['rail bracket', 'guide rail bracket', 'elevator rail bracket'], lambda p: _brackets(p, p['car_lines']), 'ea',
         'one bracket per rail line every {bracket_ft} ft of hoistway height, plus one at the top', {'avoid': r'handrail|shelf|wall bracket|grab'}),
        ('rail_clip', ['rail clip', 'guide rail clip', 'rail clamp'], lambda p: 2 * _brackets(p, p['car_lines']), 'ea', 'two rail clips at each bracket'),
        ('fishplate', ['fishplate', 'rail joint plate', 'rail splice plate'], lambda p: p['car_lines'] * math.ceil(_hoist(p) / 16.0), 'ea',
         'one fishplate at each 16 ft rail joint on each line'),
        ('pit_ladder', ['elevator pit ladder', 'pit ladder', 'pit ladder and bumper kit'], 1, 'ea', 'one pit ladder (pits over 3 ft deep)',
         {'avoid': r'roof|ship|extension|step ladder|fixed ladder(?!.*pit)|fiberglass ladder|dock'}),
        ('buffer', ['elevator buffer', 'spring buffer', 'oil buffer', 'pit buffer', 'elevator bumper', 'pit bumper'], lambda p: p['buffers'], 'ea',
         '{buffers} buffers in the pit (car, and counterweight where there is one)',
         {'avoid': DOCK + r'|floor buffer|buffing|polish|ladder|wall|door|parking|corner|stall'}),
        ('pit_light', ['pit light', 'elevator pit light', 'pit light with switch', 'hoistway light'], 1, 'ea', 'one pit light with its switch by the ladder'),
        ('gfci', ['gfci receptacle', 'gfci', 'ground fault receptacle'], 2, 'ea', 'one GFCI receptacle in the pit and one in the machine room or space',
         {'avoid': r'breaker|tester|cover only|plate'}),
        ('sump', ['elevator sump pump', 'oil-sensing sump pump', 'oil sensing sump pump', 'sump pump'], 1, 'ea',
         'one sump pump in the pit (oil-sensing where the pit drains to a sewer)', {'avoid': r'basin only|cover only|alarm only|sewage|ejector|pedestal|rental'}),
        ('sump_cover', ['sump grate', 'sump pit cover', 'sump cover'], 1, 'ea', 'one grate over the sump pit'),
        ('recall', ['smoke detector', 'photoelectric smoke detector', 'elevator recall smoke detector'], lambda p: p['stops'] + 1.0, 'ea',
         'one recall smoke detector in each elevator lobby plus one in the machine room or at the top of the hoistway',
         {'avoid': r'duct|beam|battery|residential|base only|tester|guard|cage'}),
        ('heat', ['heat detector', 'elevator heat detector', 'rate of rise heat detector'], 2, 'ea',
         'two heat detectors for shunt trip (machine room and top of the hoistway, where sprinklered)', {'avoid': r'tester|base only'}),
        ('shunt', ['shunt trip', 'shunt trip breaker', 'shunt trip disconnect'], 1, 'ea', 'one shunt trip on the mainline where the hoistway is sprinklered'),
        ('disconnect', ['elevator disconnect', 'fused disconnect', 'disconnect switch', 'safety switch'], 2, 'ea',
         'a fused mainline disconnect and a cab lighting disconnect', {'avoid': r'fuse only|fuses|cover|plug|cord|pull out|ac disconnect'}),
        ('conduit', ['emt conduit', 'conduit'], lambda p: p['feeder_ft'] + 15.0 * p['stops'], 'lf',
         'mainline feed {feeder_ft} ft + 15 ft per stop for the recall detectors and lobby devices', {'avoid': POWER_AVOID}),
        ('wire', ['thhn', 'building wire', 'thhn copper'], lambda p: 4.0 * p['feeder_ft'] * 1.1, 'lf',
         'three phase conductors and a ground the length of the feed + 10%', {'avoid': r'spool only|tracer|low voltage|cat|speaker|thermostat'}),
        ('anchor', ['wedge anchor', 'expansion anchor', 'concrete anchor', 'sleeve anchor'], None, 'ea',
         'two anchors per rail bracket, plus eight for the machine or power unit, controller and buffers',
         C(fast(lambda p: 2 * _brackets(p, p['rail_lines']) + 8.0), avoid=ANCHOR_AVOID)),
        ('pads', ['elevator pads', 'cab protection pads', 'elevator protection pads', 'elevator blanket'], 1, 'ea',
         'one set of protective pads for the cab while trades use the car', {'avoid': r'dock|carpet|furniture|knee'}),
        ('inspection', ['elevator inspection', 'elevator permit', 'state elevator inspection', 'elevator acceptance test'], 1, 'ea',
         'one permit and acceptance inspection per car'),
    ]


ELEVATOR_PARAMS = {
    'door_w': P(3.5, 'Entrance width', 'ft', (r"(\d(?:\.\d)?)\s*(?:'|ft)\s*(?:-\s*\d{1,2}\s*\"?\s*)?(?:wide )?(?:opening|entrance)",)),
    'bracket_ft': P(10, 'Rail bracket spacing', 'ft'),
    'feeder_ft': P(75, 'Mainline feed from the panel', 'ft'),
}

ELEVATOR_PRIMARY_AVOID = (r'door operator|hall station|car station|push button|lantern|position indicator|telephone|\bphone\b|'
                          r'bracket|\bclip\b|fishplate|ladder|buffer|bumper|sump|detector|disconnect|shunt|\bpads\b|blanket|'
                          r'inspection|permit|maint|service contract|modernization|governor|counterweight|machine beam|hoist beam|'
                          r'key switch|\bsigns?\b|plaque|fixture|recall|temporary|construction use|traveling cable')

RECIPES = [
    # ══ 14 conveying ═══════════════════════════════════════════════════════════════════════════════════════════════════
    R('re_elevator_hydraulic', 'Hydraulic elevator, {stops} stops: {elevator}', 'conveying', 'count',
      r'\belevator\b', [
          ('elevator', ['hydraulic elevator', 'holeless hydraulic elevator', 'passenger elevator', 'elevator', 'hydraulic passenger elevator',
                        'hydraulic freight elevator', 'elevator package'], 1, 'ea',
           'one elevator package per car', {'avoid': ELEVATOR_PRIMARY_AVOID + r'|traction|gearless|geared|\bmrl\b|machine[- ]room[- ]less|'
                                            r'dumbwaiter|escalator|platform lift|wheelchair lift|stair lift|lula|residential elevator|home elevator'}),
          ('jack', ['hydraulic jack', 'hydraulic cylinder', 'elevator jack', 'jack assembly', 'telescopic jack'], lambda p: p['jacks'], 'ea',
           '{jacks} jack and cylinder (one in-ground, two for holeless twin-post)',
           {'avoid': r'floor jack|bottle jack|pallet jack|screw jack|jack stand|jack hammer|jackhammer|phone jack|data jack|\bjack hole|casing|liner'}),
          ('power_unit', ['hydraulic power unit', 'elevator pump unit', 'hydraulic pump unit', 'power unit'], 1, 'ea',
           'one pump, motor, valve and tank unit in the machine room', {'avoid': r'sump|hydraulic oil|fluid'}),
          ('valve', ['elevator control valve', 'hydraulic control valve', 'pipe rupture valve', 'rupture valve'], 1, 'ea',
           'one rupture valve at the jack'),
          ('oil', ['hydraulic oil', 'elevator oil', 'hydraulic fluid', 'biodegradable hydraulic fluid'], lambda p: 40.0 + 1.5 * p['rise_ft'], 'gal',
           '40 gal for the tank and line plus 1.5 gal per ft of rise for the cylinder', {'avoid': r'motor oil|filter|absorb|spill|scavenger'}),
          ('oil_line', ['hydraulic oil line', 'oil line', 'hydraulic line', 'hydraulic hose', 'hydraulic pipe'], lambda p: p['line_ft'] * 1.1, 'lf',
           'oil line from the power unit to the jack, {line_ft} ft + 10%', {'avoid': r'drain|fuel|gas|fitting only|oil[- ]?water'}),
          ('sleeve', ['pipe sleeve', 'oil line sleeve', 'wall sleeve'], 1, 'ea', 'one sleeve where the oil line passes into the hoistway'),
          ('jack_hole', ['jack hole drilling', 'jack hole', 'cylinder hole drilling', 'well drilling elevator'], lambda p: p['rise_ft'] + 6.0, 'lf',
           'drilled hole for an in-ground jack: the rise + 6 ft below the pit floor (none for holeless)'),
          ('casing', ['cylinder casing', 'jack hole casing', 'well casing', 'pvc liner', 'cylinder liner'], lambda p: p['rise_ft'] + 6.0, 'lf',
           'PVC liner the depth of the jack hole (none for holeless)'),
          ('battery', ['battery lowering', 'emergency battery lowering', 'battery lowering device'], 1, 'ea',
           'one battery lowering device to bring the car down on power loss', {'avoid': r'battery only|aa|aaa|9v|smoke'}),
      ] + _elevator_common(), {
          'stops': stops(3), 'rise_ft': rise(24), 'pit_ft': P(5, 'Pit depth', 'ft', (r"(\d(?:\.\d)?)\s*(?:'|ft)\s*pit",)),
          'overhead_ft': P(13, 'Overhead (top landing to underside of roof)', 'ft'),
          'jacks': P(1, 'Jacks (2 for holeless twin-post)', 'ea', ((r'twin[- ]post|dual jack|two jacks?', 2),)),
          'line_ft': P(25, 'Oil line run', 'ft'), 'car_lines': P(2, 'Car rail lines', 'lines'), 'rail_lines': P(2, 'All rail lines', 'lines'),
          'buffers': P(2, 'Pit buffers', 'ea'), **ELEVATOR_PARAMS}),

    R('re_elevator_traction', 'Traction elevator, {stops} stops: {elevator}', 'conveying', 'count',
      r'traction elevator|gearless|geared elevator|machine[- ]room[- ]less|\bmrl\b|elevator.{0,30}\btraction\b|\btraction\b.{0,30}elevator', [
          ('elevator', ['traction elevator', 'gearless traction elevator', 'machine room less elevator', 'mrl elevator', 'geared traction elevator'],
           1, 'ea', 'one elevator package per car', {'avoid': ELEVATOR_PRIMARY_AVOID + r'|hydraulic|holeless|dumbwaiter|escalator|platform lift'}),
          ('machine', ['traction machine', 'gearless machine', 'hoist machine', 'elevator machine'], 1, 'ea',
           'one machine (motor, sheave and brake)', {'avoid': r'beam|room|pump|washing|ice'}),
          ('drive', ['elevator drive', 'variable frequency drive', 'vvvf drive', 'regenerative drive'], 1, 'ea', 'one motor drive per car',
           {'avoid': r'disk|drive shaft|driveway|screw'}),
          ('ropes', ['hoist rope', 'suspension rope', 'elevator wire rope', 'suspension belt', 'coated steel belt'],
           lambda p: p['ropes'] * (p['roping'] * _hoist(p) + 20.0), 'lf',
           '{ropes} ropes or belts, each {roping}:1 roping x the hoistway height + 20 ft for hitches', {'avoid': r'governor|halyard|rope light|clip|thimble'}),
          ('hitch', ['rope hitch', 'shackle', 'rope termination', 'belt termination'], lambda p: 2 * p['ropes'], 'ea', 'a termination at each end of every rope'),
          ('counterweight', ['counterweight', 'counterweight frame', 'counterweight filler weights'], 1, 'ea', 'one counterweight with its filler weights',
           {'avoid': r'rail|buffer|guard|screen'}),
          ('cwt_rail', ['counterweight rail', 'counterweight guide rail', 'cwt rail'], lambda p: 2 * _hoist(p) * 1.05, 'lf',
           'two counterweight rail lines the hoistway height + 5%'),
          ('cwt_guard', ['counterweight guard', 'counterweight screen', 'pit screen'], 1, 'ea', 'one counterweight guard in the pit'),
          ('governor', ['overspeed governor', 'governor', 'elevator governor'], 1, 'ea', 'one overspeed governor', {'avoid': r'rope|tension|sheave'}),
          ('gov_rope', ['governor rope'], lambda p: 2 * _hoist(p) + 10.0, 'lf', 'governor rope down and back the hoistway + 10 ft'),
          ('tension', ['governor tension sheave', 'tension sheave', 'governor tail sheave'], 1, 'ea', 'one tension sheave in the pit'),
          ('rope_brake', ['rope gripper', 'rope brake', 'emergency brake', 'ascending car overspeed'], 1, 'ea', 'one ascending car overspeed device where the machine lacks one'),
          ('hoist_beam', ['hoist beam', 'hoisting beam', 'machine beam', 'rigging beam'], lambda p: p['beam_ft'], 'lf',
           'one {beam_ft} ft beam over the hoistway for rigging and machine support', {'avoid': r'trolley|chain hoist|runway|crane'}),
          ('rescue', ['emergency rescue', 'automatic rescue', 'battery rescue', 'emergency power operation'], 1, 'ea',
           'one automatic rescue device to bring the car to a landing on power loss'),
      ] + _elevator_common(), {
          'stops': stops(5), 'rise_ft': rise(48), 'pit_ft': P(5, 'Pit depth', 'ft', (r"(\d(?:\.\d)?)\s*(?:'|ft)\s*pit",)),
          'overhead_ft': P(16, 'Overhead (top landing to underside of roof)', 'ft'), 'ropes': P(4, 'Ropes or belts', 'ea'),
          'roping': P(2, 'Roping (2 for 2:1)', 'x', (r'(\d)\s*:\s*1\s*rop',)), 'beam_ft': P(10, 'Hoist beam', 'ft'),
          'car_lines': P(2, 'Car rail lines', 'lines'), 'rail_lines': P(4, 'All rail lines (car and counterweight)', 'lines'),
          'buffers': P(2, 'Pit buffers', 'ea'), **ELEVATOR_PARAMS}),

    R('re_elevator_pit', 'Elevator pit and hoistway accessories: {ladder}', 'conveying', 'count',
      r'pit ladder|elevator pit|hoistway', [
          ('ladder', ['elevator pit ladder', 'pit ladder', 'pit ladder and bumper kit', 'galvanized pit ladder'], 1, 'ea',
           'one pit ladder per hoistway', {'avoid': r'roof|ship|extension|step ladder|fiberglass|dock|entrance|door|vent|beam|smoke'}),
          ('anchor', ['wedge anchor', 'expansion anchor', 'concrete anchor', 'sleeve anchor'], None, 'ea',
           'four anchors for the ladder, four for the sump grate frame', C(fast(8.0), avoid=ANCHOR_AVOID)),
          ('sump', ['elevator sump pump', 'oil-sensing sump pump', 'oil sensing sump pump', 'sump pump'], 1, 'ea',
           'one sump pump (oil-sensing where the pit drains to a sewer)', {'avoid': r'basin only|cover only|alarm only|sewage|ejector|pedestal'}),
          ('sump_cover', ['sump grate', 'sump pit cover', 'sump cover', 'trench grate'], 1, 'ea', 'one grate over a 24 x 24 sump'),
          ('discharge', ['pvc pipe 2', 'sch 40 pvc 2', 'pvc pipe'], lambda p: p['discharge_ft'], 'lf',
           'sump discharge to an oil interceptor or the storm system, {discharge_ft} ft', {'avoid': r'fitting|elbow|coupling|cement|primer|conduit'}),
          ('check', ['check valve', 'sump check valve'], 1, 'ea', 'one check valve on the discharge', {'avoid': r'backflow|double'}),
          ('light', ['pit light', 'elevator pit light', 'pit light with switch', 'vapor tight light'], lambda p: 1.0 + p['hoist_lights'], 'ea',
           'one pit light plus {hoist_lights} lights up the hoistway'),
          ('switch', ['light switch', 'single pole switch', 'toggle switch'], 1, 'ea', 'one light switch by the pit ladder',
           {'avoid': r'disconnect|key|dimmer|plate|transfer|pressure|float|limit'}),
          ('gfci', ['gfci receptacle', 'gfci', 'ground fault receptacle'], 1, 'ea', 'one GFCI receptacle in the pit', {'avoid': r'breaker|tester|plate'}),
          ('conduit', ['emt conduit', 'conduit'], lambda p: 25.0 + p['pit_ft'], 'lf', 'pit circuits from the hoistway wall: 25 ft + the pit depth {pit_ft} ft',
           {'avoid': POWER_AVOID}),
          ('waterproof', ['pit waterproofing', 'crystalline waterproofing', 'cementitious waterproofing', 'waterproofing'],
           lambda p: (p['pit_w'] * p['pit_d'] + 2 * (p['pit_w'] + p['pit_d']) * p['pit_ft']) * 1.1, 'sf',
           'pit floor + walls ({pit_w} x {pit_d} ft, {pit_ft} ft deep) + 10%', {'avoid': r'tape|primer only|deck|roof|membrane flashing'}),
          ('vent', ['hoistway vent', 'smoke vent', 'hoistway smoke vent', 'relief vent'], 1, 'ea', 'one vent at the top of the hoistway where the code asks'),
          ('beam', ['hoist beam', 'hoisting beam', 'rigging beam'], lambda p: p['pit_w'], 'lf', 'one rigging beam across the hoistway, {pit_w} ft',
           {'avoid': r'trolley|chain hoist|runway|crane'}),
          ('divider', ['hoistway divider', 'hoistway screen', 'divider screen'], 0, 'ea', 'between cars in a shared hoistway (set where needed)'),
      ], {'pit_ft': P(5, 'Pit depth', 'ft', (r"(\d(?:\.\d)?)\s*(?:'|ft)\s*pit",)), 'pit_w': P(8, 'Hoistway width', 'ft'),
          'pit_d': P(7, 'Hoistway depth', 'ft'), 'discharge_ft': P(30, 'Sump discharge run', 'ft'),
          'hoist_lights': P(0, 'Hoistway lights above the pit', 'ea')}),

    # a fuller version of assembly_recipes_c's wheelchair lift: gates, call stations, anchors and power
    R('rc_wheelchair_lift', 'Vertical platform lift, {stops} stops: {lift}', 'conveying', 'count',
      r'wheelchair lift|platform lift|vertical (?:platform )?lift|\bvpl\b|porch lift', [
          ('lift', ['vertical platform lift', 'wheelchair lift', 'platform lift', 'vpl'], 1, 'ea',
           'one lift (tower, platform, drive and controls)',
           {'avoid': r'scissor|boom|aerial|forklift|fork lift|liftgate|lift gate truck|tailgate|'
                     r'stair ?lift|chair lift|patient lift|ceiling lift|car lift|vehicle lift|pallet|table|lift station|lift truck'}),
          ('gate', ['platform lift gate', 'landing gate', 'lift gate', 'upper landing gate', 'landing door'], lambda p: p['stops'] - 1.0, 'ea',
           'one gate or door at every landing but the lowest (the platform door serves it)',
           {'avoid': BLDG_DOOR + r'|truck|tailgate|liftgate|fence|chain link|swing gate operator|baby|pet|elevator|hoistway', 'prefer': r'lift|landing|platform'}),
          ('platform_door', ['platform door', 'lower landing door', 'platform gate'], 1, 'ea', 'one door on the platform at the lowest landing',
           {'avoid': BLDG_DOOR + r'|elevator|hoistway'}),
          ('enclosure', ['lift enclosure', 'shaftway enclosure', 'platform lift enclosure', 'lift shaftway'], 0, 'ea',
           'a shaftway enclosure where the lift runs over 60 in. (set to 1 where needed)'),
          ('call', ['call station', 'call send station', 'landing call station'], lambda p: p['stops'], 'ea', 'one call/send station per landing',
           {'avoid': r'nurse|fire|pull station|intercom|card'}),
          ('ramp', ['threshold ramp', 'approach ramp', 'platform ramp'], 1, 'ea', 'one approach ramp onto the platform (none where the pit is recessed)'),
          ('pit_angle', ['pit angle', 'steel angle', 'curb angle'], lambda p: 2 * (p['plat_w'] + p['plat_l']) * 1.05, 'lf',
           'edge angle around a recessed {plat_w} x {plat_l} ft pit + 5%', {'avoid': r'dock|sill|shelf|lintel'}),
          ('anchor', ['wedge anchor', 'expansion anchor', 'concrete anchor', 'sleeve anchor'], None, 'ea',
           'four at the tower base, two at each wall bracket per landing', C(fast(lambda p: 4.0 + 2.0 * p['stops']), avoid=ANCHOR_AVOID)),
          ('disconnect', ['fused disconnect', 'disconnect switch', 'safety switch'], 1, 'ea', 'one lockable disconnect in sight of the lift',
           {'avoid': r'fuse only|fuses|cover|plug|pull out|ac disconnect'}),
          ('conduit', ['emt conduit 3/4', 'emt conduit', 'conduit'], lambda p: p['feeder_ft'], 'lf', 'dedicated circuit, {feeder_ft} ft',
           {'avoid': POWER_AVOID}),
          ('wire', ['thhn 10', 'thhn 12', 'thhn', 'building wire'], lambda p: 3.0 * p['feeder_ft'] * 1.1, 'lf', 'two conductors and a ground + 10%',
           {'avoid': r'tracer|low voltage|cat|speaker|thermostat'}),
          ('alarm', ['emergency alarm', 'lift alarm', 'emergency phone'], 1, 'ea', 'one emergency alarm or phone on the platform',
           {'avoid': r'smoke|fire|security|burglar|car alarm'}),
          ('inspection', ['lift inspection', 'elevator inspection', 'elevator permit', 'acceptance test'], 1, 'ea', 'one permit and acceptance inspection'),
      ], {'stops': stops(2), 'plat_w': P(3.5, 'Platform width', 'ft'), 'plat_l': P(5, 'Platform length', 'ft'),
          'feeder_ft': P(40, 'Circuit run', 'ft')}),

    # a fuller version of assembly_recipes_c's dumbwaiter (same stops parameter)
    R('rc_dumbwaiter', 'Dumbwaiter, {stops} stops: {dw}', 'conveying', 'count', r'dumbwaiter|dumb waiter', [
          ('dw', ['dumbwaiter', 'dumb waiter', 'electric dumbwaiter'], 1, 'ea', 'one dumbwaiter (car, machine and controller)',
           {'avoid': r'door|gate|rail|bracket|station|button|cable|interlock|inspection|permit|maint'}),
          ('door', ['dumbwaiter door', 'dumbwaiter hoistway door', 'dumbwaiter gate', 'bi-parting dumbwaiter door'], lambda p: p['stops'], 'ea',
           'one dumbwaiter door or gate with frame per stop', {'avoid': BLDG_DOOR + r'|elevator|passenger', 'prefer': r'dumbwaiter'}),
          ('interlock', ['door interlock', 'dumbwaiter interlock', 'hoistway door interlock'], lambda p: p['stops'], 'ea', 'one interlock per door'),
          ('rail', ['dumbwaiter rail', 'dumbwaiter guide rail', 'guide rail'], lambda p: 2 * ((p['stops'] - 1) * p['floor_ft'] + p['top_ft']) * 1.05, 'lf',
           'two rail lines the travel ((stops - 1) x {floor_ft} ft) + {top_ft} ft above the top stop + 5%',
           {'avoid': r'guardrail|guard rail|handrail|closet|drawer|curtain|shower|dock|counterweight|elevator'}),
          ('bracket', ['rail bracket', 'guide rail bracket'], lambda p: 2 * (math.ceil(((p['stops'] - 1) * p['floor_ft'] + p['top_ft']) / 8.0) + 1), 'ea',
           'one bracket per rail line every 8 ft, plus one at the top', {'avoid': r'handrail|shelf|grab'}),
          ('station', ['call send station', 'call station', 'dumbwaiter call station'], lambda p: p['stops'], 'ea', 'one call/send station per stop',
           {'avoid': r'nurse|fire|pull station|intercom'}),
          ('cable', ['traveling cable', 'travel cable', 'control cable'], lambda p: (p['stops'] - 1) * p['floor_ft'] + 20.0, 'lf',
           'traveling cable the travel + 20 ft', {'avoid': r'tv|coax|cat|speaker'}),
          ('anchor', ['wedge anchor', 'expansion anchor', 'concrete anchor', 'toggle bolt'], None, 'ea',
           'two anchors per rail bracket, plus four for the machine', C(fast(lambda p: 4.0 * (math.ceil(((p['stops'] - 1) * p['floor_ft'] + p['top_ft']) / 8.0) + 1) + 4.0), avoid=ANCHOR_AVOID)),
          ('disconnect', ['fused disconnect', 'disconnect switch', 'safety switch'], 1, 'ea', 'one lockable disconnect at the machine',
           {'avoid': r'fuse only|fuses|cover|plug|pull out|ac disconnect'}),
          ('conduit', ['emt conduit 3/4', 'emt conduit', 'conduit'], lambda p: 40.0 + 10.0 * p['stops'], 'lf', 'power feed 40 ft + 10 ft per stop',
           {'avoid': POWER_AVOID}),
          ('inspection', ['dumbwaiter inspection', 'elevator inspection', 'elevator permit'], 1, 'ea', 'one permit and acceptance inspection'),
      ], {'stops': P(2, 'Stops', 'ea', STOPS_READ), 'floor_ft': P(12, 'Floor to floor', 'ft'), 'top_ft': P(6, 'Above the top stop', 'ft')}),

    # a fuller version of assembly_recipes_c's escalator or moving walk
    R('rc_escalator_moving_walk', 'Escalator or moving walk, {rise_ft} ft rise: {unit}', 'conveying', 'count', r'escalator|moving walk', [
          ('unit', ['escalator', 'moving walk', 'moving walkway', 'escalator unit'], 1, 'ea', 'one unit (truss, steps, drive, balustrade)',
           {'avoid': r'comb|plate|handrail only|step only|cladding|deflector|barricade|light|inspection|maint|controller|truss support|pit'}),
          ('comb', ['comb plate', 'comb segment', 'escalator comb plate'], 2, 'ea', 'one comb plate set at the top and one at the bottom landing'),
          ('floor_plate', ['landing plate', 'floor plate', 'access cover', 'escalator floor plate'], 2, 'ea', 'one landing floor plate at each end',
           {'avoid': r'base plate|embed|wall plate|cover plate|switch|receptacle|kick'}),
          ('support', ['support angle', 'truss support angle', 'bearing angle', 'escalator support steel'], lambda p: 2 * p['width_ft'] * 1.1, 'lf',
           'a bearing angle at the top and bottom support across the {width_ft} ft wide truss + 10%', {'avoid': r'dock|sill|shelf|lintel'}),
          ('pad', ['bearing pad', 'elastomeric bearing pad', 'isolation pad'], 4, 'ea', 'two bearing pads at each support'),
          ('grout', ['non-shrink grout', 'nonshrink grout', 'grout'], None, 'lb', 'about 200 lb of non-shrink grout under the bearing plates',
           C(bags(200.0), avoid=r'tile|sanded|epoxy grout|masonry|cmu')),
          ('anchor', ['wedge anchor', 'anchor bolt', 'concrete anchor'], None, 'ea', 'four anchors at each support', C(fast(8.0), avoid=ANCHOR_AVOID)),
          ('cladding', ['escalator cladding', 'truss cladding', 'exterior cladding panel', 'metal cladding'],
           lambda p: (2.0 * p['rise_ft'] + 16.0) * (2 * 4.0 + p['width_ft']) * 1.1, 'sf',
           'sides and soffit of the truss (two 4 ft sides + {width_ft} ft soffit) along 2 x rise + 16 ft of landings, + 10%'),
          ('deflector', ['deflector', 'anti-slide device', 'deck barricade', 'baggage barrier'], lambda p: 2.0 + 2.0 * math.ceil(p['rise_ft'] / 10.0), 'ea',
           'a barrier at each upper end and anti-slide knobs about every 10 ft of rise on each deck'),
          ('guard', ['intersection guard', 'ceiling guard', 'triangle guard', 'snag guard'], 2, 'ea', 'a guard where the handrail meets a ceiling or floor edge'),
          ('lighting', ['comb light', 'step demarcation light', 'step gap light'], 2, 'ea', 'a light at each comb'),
          ('controller', ['escalator controller', 'escalator control panel'], 1, 'ea', 'one controller where not in the unit'),
          ('disconnect', ['fused disconnect', 'disconnect switch', 'safety switch'], 1, 'ea', 'one lockable mainline disconnect',
           {'avoid': r'fuse only|fuses|cover|plug|pull out|ac disconnect'}),
          ('conduit', ['emt conduit', 'conduit'], lambda p: p['feeder_ft'], 'lf', 'mainline feed, {feeder_ft} ft', {'avoid': POWER_AVOID}),
          ('wire', ['thhn', 'building wire'], lambda p: 4.0 * p['feeder_ft'] * 1.1, 'lf', 'three phase conductors and a ground + 10%',
           {'avoid': r'tracer|low voltage|cat|speaker|thermostat'}),
          ('pit_drain', ['pit drain', 'floor drain', 'area drain'], 1, 'ea', 'one drain in the lower pit', {'avoid': r'trench|roof|cover only'}),
          ('inspection', ['escalator inspection', 'elevator inspection', 'elevator permit'], 1, 'ea', 'one permit and acceptance inspection'),
      ], {'rise_ft': rise(15), 'width_ft': P(5, 'Truss width', 'ft'), 'feeder_ft': P(60, 'Mainline feed', 'ft')}),

    # ══ 10 specialties ═════════════════════════════════════════════════════════════════════════════════════════════════
    # a fuller version of assembly_recipes_c's toilet compartment (same stall_w parameter)
    R('rc_toilet_partition_hh', 'Toilet compartment, floor-anchored overhead braced: {door}', 'specialties', 'count',
      r'toilet partition|toilet compartment|restroom partition|\bstall door|partition door|toilet stall', [
          ('door', ['toilet partition door', 'toilet compartment door', 'partition door', 'stall door', 'phenolic partition door', 'hdpe partition door'], 1, 'ea',
           'one door per compartment',
           {'avoid': r'hinge|latch|keeper|stop|hook|bumper|pilaster|bracket|headrail|shoe|screw|urinal|' + BLDG_DOOR + '|' + ELEV}),
          ('panel', ['toilet partition panel', 'divider panel', 'partition panel', 'phenolic partition panel', 'hdpe partition panel'], 1, 'ea',
           'one divider panel per compartment (the row\'s last compartment closes at a wall)',
           {'avoid': r'door|pilaster|bracket|urinal|operable|wall protection|acoustic|fabric|electrical|insulated|solar|metal wall|siding'}),
          ('pilaster', ['toilet partition pilaster', 'partition pilaster', 'pilaster'], lambda p: (p['row'] + 1.0) / p['row'], 'ea',
           '{row} compartments in a row share pilasters: (row + 1) / row per compartment', {'avoid': r'shoe|bracket|brick|column wrap|mantel'}),
          ('shoe', ['pilaster shoe', 'stainless pilaster shoe'], lambda p: (p['row'] + 1.0) / p['row'], 'ea', 'one shoe per pilaster'),
          ('headrail', ['overhead brace headrail', 'partition headrail', 'headrail', 'aluminum headrail'], lambda p: p['stall_w'] / 12.0 * 1.05, 'lf',
           'headrail across the {stall_w} in compartment front + 5%', {'avoid': r'bracket|end cap|shade|blind|drapery|curtain'}),
          ('hr_bracket', ['headrail bracket', 'headrail end cap', 'headrail wall bracket'], lambda p: 2.0 / p['row'], 'ea', 'a wall bracket at each end of the row\'s headrail'),
          ('hinge', ['toilet partition hinge', 'partition hinge', 'wrap around hinge', 'gravity hinge', 'continuous partition hinge'], 1, 'ea',
           'one hinge set per door', {'avoid': r'butt|ball bearing|cabinet|concealed|piano|4-1/2|4\.5|spring hinge|gate hinge'}),
          ('latch', ['partition latch', 'slide latch', 'surface latch', 'toilet partition latch', 'occupancy indicator latch'], 1, 'ea',
           'one latch per door', {'avoid': r'gate latch|cabinet|passage|lockset|magnetic|keeper only'}),
          ('keeper', ['latch keeper', 'keeper', 'strike and keeper'], 1, 'ea', 'one keeper on the pilaster'),
          ('stop', ['partition door stop', 'emergency access stop', 'door stop and keeper'], 1, 'ea', 'one door stop per door',
           {'avoid': r'wall stop|floor stop|overhead stop|' + BLDG_DOOR}),
          ('hook', ['coat hook with bumper', 'coat hook', 'hook and bumper'], 1, 'ea', 'one coat hook with bumper per door',
           {'avoid': DOCK + '|' + ELEV + r'|robe hook double'}),
          ('bracket', ['partition bracket', 'u-bracket', 'panel bracket', 'continuous bracket', 'wall bracket'],
           lambda p: 6.0 + 6.0 / p['row'], 'ea', 'three brackets at each end of the divider panel, plus three at each wall end of the row',
           {'avoid': r'headrail|shelf|grab|rail bracket|tv|monitor|elevator|handrail'}),
          ('screw', ['tamper resistant screw', 'theft proof screw', 'sex bolt', 'through bolt', 'partition screw'], None, 'ea',
           'four tamper-resistant fasteners per bracket', C(fast(lambda p: 4.0 * (6.0 + 6.0 / p['row'])))),
          ('floor_anchor', ['floor anchor', 'drop-in anchor', 'expansion anchor', 'leveling bolt'], None, 'ea', 'two floor anchors and leveling bolts per pilaster',
           C(fast(lambda p: 2.0 * (p['row'] + 1.0) / p['row']), avoid=ANCHOR_AVOID)),
          ('wall_anchor', ['wall anchor', 'toggle bolt', 'sleeve anchor'], None, 'ea', 'two anchors per wall bracket and headrail bracket',
           C(fast(lambda p: 2.0 * (6.0 + 2.0) / p['row']), avoid=ANCHOR_AVOID)),
      ], {'stall_w': P(36, 'Stall width', 'in', (r'(\d{2})\s*(?:"|in(?:ch)?)\s*(?:wide|stall|compartment)',)),
          'row': P(3, 'Compartments in a row', 'ea', (r'(\d{1,2})\s*(?:compartments|stalls)\b',))}),

    # a fuller version of assembly_recipes_c's restroom accessory set (same stalls and lavs parameters)
    R('rc_restroom_accessories', 'Toilet accessories per room ({stalls} stalls, {lavs} lavs): {tp}', 'specialties', 'count',
      r'toilet (?:tissue|paper) dispenser|tissue dispenser|toilet accessor|restroom accessor', [
          ('tp', ['toilet tissue dispenser', 'toilet paper dispenser', 'tissue dispenser', 'double roll tissue dispenser'], lambda p: p['stalls'], 'ea',
           'one tissue dispenser per water closet', {'avoid': r'paper only|tissue only|case|roll of|rolls|refill|seat cover'}),
          ('grab42', ['grab bar 42', 'grab bar 42 in', 'stainless grab bar 42'], lambda p: p['ada'], 'ea', 'one 42 in side grab bar per accessible stall',
           {'prefer': r'42', 'avoid': r'\b(?:12|18|24|30|36|48)\s*(?:"|in\b)|flange|cover'}),
          ('grab36', ['grab bar 36', 'grab bar 36 in', 'stainless grab bar 36'], lambda p: p['ada'], 'ea', 'one 36 in rear grab bar per accessible stall',
           {'prefer': r'36', 'avoid': r'\b(?:12|18|24|30|42|48)\s*(?:"|in\b)|flange|cover'}),
          ('grab18', ['grab bar 18', 'vertical grab bar', 'grab bar 18 in'], lambda p: p['ada'], 'ea', 'one 18 in vertical grab bar per accessible stall',
           {'prefer': r'18', 'avoid': r'\b(?:24|30|36|42|48)\s*(?:"|in\b)|flange|cover'}),
          ('napkin', ['sanitary napkin disposal', 'napkin disposal', 'feminine hygiene disposal'], lambda p: p['napkins'], 'ea',
           '{napkins} napkin disposals (one per stall in women\'s and all-gender rooms)', {'avoid': r'vendor|liner|bag|refill'}),
          ('seat', ['seat cover dispenser', 'toilet seat cover dispenser'], lambda p: p['stalls'], 'ea', 'one seat cover dispenser per stall',
           {'avoid': r'refill|case|covers only'}),
          ('towel', ['paper towel dispenser', 'towel dispenser', 'hand dryer', 'roll towel dispenser'], lambda p: math.ceil(p['lavs'] / 2.0), 'ea',
           'one towel dispenser or hand dryer per two lavatories', {'avoid': r'refill|case|towels only|roll of'}),
          ('soap', ['soap dispenser', 'liquid soap dispenser', 'foam soap dispenser'], lambda p: p['lavs'], 'ea', 'one soap dispenser per lavatory',
           {'avoid': r'refill|cartridge|soap only|gallon|case'}),
          ('mirror', ['framed mirror', 'mirror 18x36', 'stainless frame mirror', 'mirror'], lambda p: p['lavs'], 'ea', 'one framed mirror per lavatory',
           {'avoid': r'tile|clip|mastic|adhesive|convex|security mirror|full wall|glazing'}),
          ('waste', ['waste receptacle', 'trash receptacle', 'recessed waste receptacle', 'waste bin'], 1, 'ea', 'one waste receptacle per room',
           {'avoid': r'liner|bag|exterior|site|outdoor|dumpster|sanitary napkin'}),
          ('changer', ['baby changing station', 'diaper changing station', 'changing station'], lambda p: p['changers'], 'ea',
           '{changers} baby changing station per room', {'avoid': r'liner|refill'}),
          ('shelf', ['utility shelf', 'stainless shelf', 'mop and broom holder'], 0, 'ea', 'shelf where shown (set per room)'),
          ('blocking', ['fire retardant blocking', 'fire treated blocking', 'wood blocking', '2x6 blocking'], None, 'lf',
           '2x blocking behind every grab bar (4 ft each) and wall-hung accessory (2 ft each)',
           C(lambda p, u, n: need(4.0 * 3 * p['ada'] + 2.0 * (2 * p['stalls'] + 2 * p['lavs'] + 2), 'lf')(p, u, n))),
          ('anchor', ['toggle bolt', 'wall anchor', 'hollow wall anchor', 'tamper resistant screw'], None, 'ea',
           'three anchors or screws per accessory (grab bar flanges take three each end)',
           C(fast(lambda p: 6.0 * 3 * p['ada'] + 3.0 * (3 * p['stalls'] + 3 * p['lavs'] + 2)), avoid=ANCHOR_AVOID)),
          ('sealant', ['silicone sealant', 'clear silicone', 'sealant'], None, 'ea', 'one tube per room at mirror and dispenser edges',
           C(tubes(1.0), avoid=r'firestop|butyl|roof|polyurethane|traffic')),
      ], {'stalls': P(2, 'Stalls per room', 'ea', (r'(\d)\s*(?:stall|wc|water closet)',)),
          'lavs': P(2, 'Lavatories per room', 'ea', (r'(\d)\s*(?:lav|sink)',)),
          'ada': P(1, 'Accessible stalls per room', 'ea'), 'napkins': P(2, 'Napkin disposals per room', 'ea'),
          'changers': P(1, 'Baby changing stations', 'ea')}),

    # a fuller version of assembly_recipes_c's lockers (same w parameter)
    R('rc_lockers_ss', 'Lockers with base and bench, per opening: {locker}', 'specialties', 'count', r'\blockers?\b', [
          ('locker', ['metal locker single tier', 'single tier locker', 'double tier locker', 'steel locker', 'athletic locker', 'locker', 'phenolic locker'],
           1, 'ea', 'one locker opening',
           {'avoid': r'\bbench|parcel|mail|room sign|hasp|padlock|combination lock|locker lock|number plate|end panel|filler|sloped top only'}),
          ('base', ['locker base', 'z-base', 'metal locker base', 'locker base closure'], lambda p: p['w'] / 12.0 * 1.02, 'lf', 'base under the locker width {w} in + 2%',
           {'avoid': r'cove|rubber|vinyl|wall base|bench'}),
          ('top', ['sloped top', 'locker sloped top', 'locker top', 'slope top'], lambda p: p['w'] / 12.0 * 1.02, 'lf', 'sloped top across the locker + 2%',
           {'avoid': r'counter|table|roof'}),
          ('end', ['locker end panel', 'finished end panel', 'end panel'], lambda p: 2.0 / p['row'], 'ea', 'two finished end panels per row of {row} lockers',
           {'avoid': r'cabinet|casework|counter'}),
          ('filler', ['locker filler', 'filler panel', 'locker trim'], lambda p: 1.0 / p['row'], 'ea', 'one filler or trim per row to the wall'),
          ('bench_top', ['locker room bench', 'locker bench', 'bench top', 'locker bench top'], lambda p: p['w'] / 12.0 * p['bench_share'], 'lf',
           'bench along {bench_share} of the locker run', {'avoid': r'pedestal|leg|base|lab|work ?bench|park|site|exterior|outdoor|memorial'}),
          ('pedestal', ['bench pedestal', 'locker bench pedestal', 'bench leg'], lambda p: p['w'] / 12.0 * p['bench_share'] / 4.0, 'ea',
           'one pedestal every 4 ft of bench'),
          ('number', ['locker number plate', 'number plate', 'locker number'], 1, 'ea', 'one number plate per locker'),
          ('lock', ['locker lock', 'built-in combination lock', 'combination lock', 'padlock hasp'], lambda p: p['locks'], 'ea',
           '{locks} built-in lock per locker (0 where owners bring padlocks)', {'avoid': r'vault|door|cylinder|mortise|lockset|time lock'}),
          ('gang_bolt', ['locker bolt', 'gang bolt', 'locker connecting bolt'], 4, 'ea', 'four bolts to gang each locker to the next'),
          ('wall_anchor', ['wall anchor', 'toggle bolt', 'sleeve anchor'], None, 'ea', 'two wall anchors at the top of each locker',
           C(fast(2.0), avoid=ANCHOR_AVOID)),
          ('floor_anchor', ['floor anchor', 'concrete anchor', 'wedge anchor', 'expansion anchor'], None, 'ea',
           'one floor anchor per locker base, plus four at each bench pedestal', C(fast(lambda p: 1.0 + 4.0 * p['w'] / 12.0 * p['bench_share'] / 4.0), avoid=ANCHOR_AVOID)),
      ], {'w': P(12, 'Locker width', 'in', (r'(\d{1,2})\s*(?:"|in(?:ch)?)\s*(?:wide|w)\b',)), 'row': P(8, 'Lockers per row', 'ea'),
          'bench_share': P(0.5, 'Bench share of locker run', 'x'), 'locks': P(0, 'Built-in locks per locker', 'ea')}),

    # a fuller version of assembly_recipes_c's fire extinguisher with cabinet
    R('rc_fire_extinguisher_cab', 'Fire extinguisher with cabinet: {ext}', 'specialties', 'count', r'fire extinguisher|\bextinguisher\b', [
          ('ext', ['fire extinguisher abc 10 lb', 'fire extinguisher abc', 'fire extinguisher', 'multipurpose dry chemical extinguisher'], 1, 'ea',
           'one extinguisher', {'avoid': r'cabinet|bracket|sign|tag|inspection|recharge|service|hydro|suppression system|hood|k[- ]class|wet chemical'}),
          ('cab', ['fire extinguisher cabinet', 'extinguisher cabinet', 'semi-recessed cabinet', 'fire rated extinguisher cabinet'], lambda p: p['cab_share'], 'ea',
           'one semi-recessed cabinet per extinguisher on {cab_share} of them (fire-rated in rated walls)', {'avoid': r'hose|valve|key|alarm only'}),
          ('bracket', ['extinguisher bracket', 'wall bracket extinguisher', 'extinguisher wall hook'], lambda p: 1.0 - p['cab_share'], 'ea',
           'a wall bracket for the extinguishers not in cabinets'),
          ('sign', ['extinguisher sign', 'fire extinguisher sign', 'location sign'], 1, 'ea', 'one location sign above each extinguisher',
           {'avoid': r'exit|room|ada|parking'}),
          ('tag', ['inspection tag', 'extinguisher tag'], 1, 'ea', 'one inspection tag'),
          ('blocking', ['fire retardant blocking', 'wood blocking', '2x4 blocking'], None, 'lf', '2x blocking at head and sill of a recessed cabinet: 4 ft',
           C(lambda p, u, n: need(4.0 * p['cab_share'], 'lf')(p, u, n))),
          ('screw', ['wall anchor', 'toggle bolt', 'drywall screw', 'wood screw'], None, 'ea', 'four screws or anchors per cabinet or bracket',
           C(fast(4.0), avoid=ANCHOR_AVOID)),
      ], {'cab_share': P(1, 'Share in cabinets (1 = all, 0 = brackets)', 'x')}),

    # a fuller version of assembly_recipes_c's room sign
    R('rc_signage_room', 'Room sign, tactile with braille: {sign}', 'specialties', 'count',
      r'room sign|ada sign|tactile sign|braille|room identification|restroom sign', [
          ('sign', ['ada room sign', 'tactile braille sign', 'room identification sign', 'room sign', 'restroom sign'], 1, 'ea',
           'one sign at the latch side of each door', {'avoid': r'tape|insert|adhesive|frame only|exit sign|led|illuminated|parking|traffic|street|monument|pylon'}),
          ('tape', ['mounting tape', 'vhb tape', 'double sided tape', 'foam tape'], None, 'ea', 'one set of tape strips per sign',
           C(lambda p, u, n: 1.0 if _u(u) in ('ea', '', 'set', 'kit') else need(1.5, 'lf')(p, u, n))),
          ('adhesive', ['silicone adhesive', 'sign adhesive', 'construction adhesive'], None, 'ea', 'a quarter tube per sign on rough or porous walls',
           C(tubes(0.25), avoid=r'firestop|butyl|roof')),
          ('insert', ['paper insert', 'sign insert', 'changeable insert', 'window insert'], lambda p: p['inserts'], 'ea',
           '{inserts} changeable insert per sign where the name changes'),
          ('glass_back', ['glass mounting kit', 'sign backer', 'backer plate'], 0, 'ea', 'a backer where a sign goes on glass (set where needed)'),
          ('screw', ['tamper resistant screw', 'sign screw', 'wall anchor'], None, 'ea', 'two screws where mechanically fastened',
           C(fast(lambda p: 2.0 * p['screwed']), avoid=ANCHOR_AVOID)),
      ], {'inserts': P(0, 'Changeable inserts per sign', 'ea'), 'screwed': P(0, 'Screwed as well as taped (1 = yes)', 'x')}),

    # a fuller version of assembly_recipes_c's corner guard (same height parameter)
    R('rc_corner_guard', 'Corner guard, {height} ft: {guard}', 'specialties', 'count', r'corner guard|corner protector|corner bead guard', [
          ('guard', ['corner guard 90 degree', 'surface mounted corner guard', 'vinyl corner guard', 'stainless corner guard', 'corner guard'],
           lambda p: p['height'] * 1.02, 'lf', 'one guard the height {height} ft + 2% trim',
           {'avoid': r'adhesive|cap|retainer|tape|bead\b|drywall|paper faced|plaster|tile edge|dock'}),
          ('retainer', ['corner guard retainer', 'aluminum retainer', 'retainer'], lambda p: p['height'], 'lf',
           'an aluminum retainer the height of a vinyl cover guard (none for stainless or adhesive-mount)', {'avoid': r'panel|channel z|wall protection|wire'}),
          ('cap', ['corner guard end cap', 'end cap', 'top cap'], 2, 'ea', 'top and bottom end caps', {'avoid': r'pipe|conduit|post|fence|headrail'}),
          ('adhesive', ['construction adhesive', 'panel adhesive', 'corner guard adhesive'], None, 'ea', 'one 28 oz tube per 3 guards',
           C(tubes(1.0 / 3.0), avoid=r'spray|floor|carpet|roof')),
          ('tape', ['vhb tape', 'double sided tape', 'mounting tape'], None, 'lf', 'two strips of tape along the height for tape-mounted guards',
           C(first(need(lambda p: 2.0 * p['height'], 'lf'), lambda p, u, n: None))),
          ('anchor', ['wall anchor', 'drywall anchor', 'tapcon', 'wood screw'], None, 'ea', 'one screw every 16 in, plus one',
           C(fast(lambda p: math.ceil(p['height'] * 12.0 / 16.0) + 1.0), avoid=ANCHOR_AVOID)),
      ], {'height': P(4, 'Guard height', 'ft', (r"(\d{1,2})\s*(?:ft|')\s*(?:high|tall|corner|h\b)", r"(\d{2})\s*(?:\"|in)\s*(?:high|h\b)"))}),

    # a fuller version of assembly_recipes_c's wall protection panel (same height and run parameters)
    R('rc_wall_protection', 'Wall protection panel, {height} ft high: {panel}', 'specialties', 'area',
      r'wall protection|impact resistant (?:wall )?panel|rigid sheet wall|wall panel hdpe|pvc wall protection', [
          ('panel', ['wall protection panel', 'impact resistant wall panel', 'rigid vinyl wall panel', 'vinyl wall panel', 'hdpe wall panel'], None, 'sf',
           'wall area + 8% cutting waste', C(first(need(1.08, 'sf'), need(lambda p: 1.08 / 32.0, 'ea')), avoid=r'adhesive|trim|cap|corner|divider|retainer|crash|rail')),
          ('top_cap', ['top cap trim', 'panel top cap', 'top cap', 'cap trim'], lambda p: 1.05 / p['height'], 'lf', 'a top cap along the run at {height} ft high, + 5%',
           {'avoid': r'post|fence|pipe|wall cap|roof|coping'}),
          ('divider', ['divider bar', 'panel divider', 'h-mold', 'joint trim'], lambda p: 1.0 / 4.0, 'lf',
           'a divider at every 4 ft panel joint, the panel height long: 0.25 LF per SF'),
          ('corner', ['inside corner trim', 'outside corner trim', 'corner trim'], lambda p: 2.0 / p['run'], 'lf',
           'two corners (inside or outside) per {run} ft run, the panel height long'),
          ('end', ['end trim', 'edge trim', 'j-trim'], lambda p: 2.0 / p['run'], 'lf', 'end trim at both ends of a {run} ft run'),
          ('adhesive', ['panel adhesive', 'wall protection adhesive', 'contact adhesive', 'construction adhesive'], None, 'ea',
           'one 28-30 oz tube per 32 SF (a 4 x 8 panel), or one gallon per 80 SF',
           C(first(tubes(1.0 / 32.0), need(1.0 / 80.0, 'gal')), avoid=r'spray|floor|carpet|roof')),
          ('sealant', ['silicone sealant', 'clear silicone', 'sealant'], None, 'ea', 'one tube per 50 SF at edges and trim',
           C(tubes(1.0 / 50.0), avoid=r'firestop|butyl|roof|traffic')),
      ], {'height': P(4, 'Panel height', 'ft', (r"(\d{1,2})\s*(?:ft|')\s*(?:high|tall|h\b)",)), 'run': P(20, 'Typical run', 'ft')}),

    R('re_crash_rail', 'Crash rail or handrail-bumper: {rail}', 'specialties', 'linear', r'crash rail|bumper rail|bumper guard|handrail[- /]bumper|rub rail|wall guard', [
          ('rail', ['crash rail', 'bumper rail', 'handrail bumper', 'wall guard', 'rub rail'], 1.03, 'lf', 'run length + 3% cuts',
           {'avoid': r'bracket|end cap|corner|retainer|dock|' + ELEV}),
          ('retainer', ['crash rail retainer', 'aluminum retainer', 'retainer'], 1.03, 'lf', 'a continuous retainer behind a vinyl cover + 3%',
           {'avoid': r'corner guard|panel|wire'}),
          ('bracket', ['crash rail bracket', 'rail bracket', 'handrail bracket'], lambda p: 12.0 / p['bracket_in'], 'ea', 'one bracket every {bracket_in} in',
           {'avoid': r'guide rail|elevator|shelf'}),
          ('end', ['end cap', 'return', 'end return'], lambda p: 2.0 / p['run'], 'ea', 'two end caps per {run} ft run', {'avoid': r'pipe|conduit|post|fence'}),
          ('corner', ['inside corner', 'outside corner', 'corner'], lambda p: 1.0 / p['run'], 'ea', 'one corner per {run} ft run',
           {'avoid': r'corner guard|bead|trim|cabinet'}),
          ('blocking', ['fire retardant blocking', 'wood blocking', '2x6 blocking'], 1.05, 'lf', 'continuous 2x blocking behind the rail + 5%'),
          ('anchor', ['wall anchor', 'toggle bolt', 'tapcon', 'wood screw'], None, 'ea', 'two screws per bracket',
           C(fast(lambda p: 2.0 * 12.0 / p['bracket_in']), avoid=ANCHOR_AVOID)),
      ], {'bracket_in': P(32, 'Bracket spacing', 'in'), 'run': P(20, 'Typical run', 'ft')}),

    # a fuller version of assembly_recipes_c's operable partition (same height parameter)
    R('rc_operable_partition', 'Operable partition, {height} ft high: {panel}', 'specialties', 'area',
      r'operable partition|operable wall|folding partition|accordion partition|movable wall|moveable wall', [
          ('panel', ['operable partition panel', 'operable partition', 'operable wall', 'folding partition', 'accordion partition'], 1.0, 'sf',
           'wall area (width x height)', {'avoid': r'track|hanger|seal|pocket|door|trim|steel|support|barrier|blanket'}),
          ('track', ['partition track', 'operable partition track', 'overhead track', 'ceiling track'], lambda p: 1.05 / p['height'], 'lf',
           'track along the top of a {height} ft wall, + 5% into the stack', {'avoid': r'shower|curtain|cubicle|drapery|garage|barn|sliding door|deflection|stud'}),
          ('steel', ['track support steel', 'support steel', 'unistrut', 'steel channel'], lambda p: 1.05 / p['height'], 'lf',
           'support steel above the track, its length + 5%', {'avoid': r'fitting|nut|clamp|spring|hanger'}),
          ('rod', ['threaded rod', 'hanger rod', 'all thread'], lambda p: p['plenum_ft'] / (p['rod_ft'] * p['height']), 'lf',
           'a {plenum_ft} ft rod at every {rod_ft} ft along the track', {'avoid': r'nut|coupling|clamp|anchor'}),
          ('barrier', ['sound barrier', 'acoustic blanket', 'plenum barrier', 'sound attenuation blanket'], lambda p: p['plenum_ft'] / p['height'] * 1.1, 'sf',
           'a sound barrier above the track, {plenum_ft} ft high, + 10% laps'),
          ('jamb', ['wall jamb', 'jamb channel', 'wall start jamb', 'wall end jamb'], lambda p: 2.0 / p['run'], 'lf', 'a wall jamb at both ends of a {run} ft run',
           {'avoid': BLDG_DOOR}),
          ('trim', ['ceiling trim', 'track trim', 'soffit trim'], lambda p: 2.0 / p['height'], 'lf', 'ceiling trim both sides of the track'),
          ('pocket', ['storage pocket', 'stack pocket', 'pocket door'], lambda p: 1.0 / (p['run'] * p['height']), 'ea', 'one stack pocket (with door) per run',
           {'avoid': r'frame kit|pocket door frame|hardware only|' + BLDG_DOOR}),
          ('pass_door', ['pass door', 'operable partition pass door'], lambda p: p['pass_doors'] / (p['run'] * p['height']), 'ea', '{pass_doors} pass door per run',
           {'avoid': BLDG_DOOR}),
          ('anchor', ['beam clamp', 'concrete anchor', 'wedge anchor', 'expansion anchor'], None, 'ea', 'one attachment at the top of every rod',
           C(fast(lambda p: 1.0 / (p['rod_ft'] * p['height'])), avoid=ANCHOR_AVOID)),
      ], {'height': P(10, 'Wall height', 'ft', (r"(\d{1,2})\s*(?:ft|')\s*(?:high|tall|h\b)",)), 'run': P(30, 'Partition run', 'ft'),
          'plenum_ft': P(3, 'Track to structure', 'ft'), 'rod_ft': P(3, 'Hanger spacing', 'ft'), 'pass_doors': P(0, 'Pass doors per run', 'ea')}),

    R('re_markerboard', 'Markerboard {w} x {h} ft: {board}', 'specialties', 'count',
      r'markerboard|marker board|whiteboard|white board|dry[- ]erase|chalkboard|tackboard|visual display', [
          ('board', ['porcelain steel markerboard', 'markerboard', 'whiteboard', 'dry erase board', 'chalkboard', 'tackboard', 'visual display board'], None, 'ea',
           'one board, {w} x {h} ft (or by the SF)',
           C(first(need(1.0, 'ea'), need(lambda p: p['w'] * p['h'], 'sf')), avoid=r'marker set|markers\b|eraser|cleaner|holder|paint|film|tape|map rail|hanging clip|z[- ]clip')),
          ('tray', ['marker tray', 'chalk tray', 'full length tray'], None, 'ea', 'a full-length marker tray (or one by the foot)',
           C(first(need(lambda p: p['w'], 'lf'), need(1.0, 'ea')))),
          ('map_rail', ['map rail', 'display rail', 'tack strip rail'], lambda p: p['w'], 'lf', 'a map rail the board width where shown',
           {'avoid': r'hook|clip|end stop'}),
          ('hook', ['map hook', 'display hook', 'map clip'], 2, 'ea', 'two map hooks per rail'),
          ('clip', ['z-clip', 'hanging clip', 'mounting clip', 'markerboard clip'], lambda p: p['w'] * 0.9, 'lf',
           'a hanging clip along the top, 90% of the board width', {'avoid': r'panel clip|ceiling|grid|hold down'}),
          ('screw', ['wall anchor', 'toggle bolt', 'drywall anchor', 'wood screw'], None, 'ea', 'a screw at every 16 in along the clip, plus two at the tray',
           C(fast(lambda p: math.ceil(p['w'] * 12.0 / 16.0) + 2.0), avoid=ANCHOR_AVOID)),
          ('adhesive', ['construction adhesive', 'panel adhesive', 'markerboard adhesive'], None, 'ea', 'one tube per board where it is set in adhesive too',
           C(tubes(1.0), avoid=r'spray|floor|carpet|roof')),
          ('blocking', ['fire retardant blocking', 'wood blocking', '2x6 blocking'], lambda p: p['w'] * 1.05, 'lf', 'continuous 2x blocking behind the hanging clip + 5%'),
      ], {'w': P(8, 'Board width', 'ft', (r"(\d{1,2})\s*(?:'|ft)?\s*[x×]\s*\d{1,2}\s*(?:'|ft)",)),
          'h': P(4, 'Board height', 'ft', (r"\d{1,2}\s*(?:'|ft)?\s*[x×]\s*(\d{1,2})\s*(?:'|ft)",))}),

    # ══ 11 equipment ═══════════════════════════════════════════════════════════════════════════════════════════════════
    # a fuller version of assembly_recipes_c's dock leveler
    R('rc_loading_dock_leveler', 'Dock leveler position: {leveler}', 'equipment', 'count',
      r'dock leveler|(?:pit|edge[- ]of[- ]dock|hydraulic|mechanical|air[- ]powered|vertical storing)\s+(?:dock\s+)?leveler', [
          ('leveler', ['dock leveler', 'hydraulic dock leveler', 'mechanical dock leveler', 'pit leveler', 'edge of dock leveler'], 1, 'ea',
           'one leveler per dock door',
           {'avoid': r'pit (?:frame|form|kit)|curb angle|bumper|seal|shelter|restraint|dock light|forklift|maint|service|dock plate|dock board|'
                     r'self[- ]level|floor leveler|leveling compound'}),
          ('curb', ['curb angle', 'pit curb angle', 'embedded curb angle', 'pit angle', 'steel angle'], lambda p: (2 * p['pit_l'] + p['pit_w']) * 1.05, 'lf',
           'curb angle on the two sides and front of a {pit_w} x {pit_l} ft pit + 5%', {'avoid': r'lintel|shelf|sill|elevator|platform lift'}),
          ('stud', ['headed stud', 'anchor stud', 'concrete anchor stud', 'weld stud'], lambda p: (2 * p['pit_l'] + p['pit_w']), 'ea',
           'one headed anchor stud per foot of curb angle'),
          ('bumper', ['dock bumper', 'laminated dock bumper', 'molded dock bumper', 'steel faced dock bumper'], 2, 'ea', 'two bumpers per door',
           {'avoid': ELEV + r'|wall|door bumper|corner|stall|partition|parking|wheel stop|car\b|bumper guard|bumper rail|handrail'}),
          ('bumper_anchor', ['wedge anchor', 'concrete anchor', 'dock bumper anchor', 'anchor bolt'], None, 'ea', 'four anchors per bumper',
           C(fast(8.0), avoid=ANCHOR_AVOID)),
          ('seal', ['dock seal', 'dock shelter', 'foam dock seal', 'truck shelter'], 1, 'ea', 'one seal or shelter per door', {'avoid': r'pad only|replacement pad|weatherstrip'}),
          ('seal_fastener', ['lag bolt', 'concrete screw', 'tapcon', 'masonry screw'], None, 'ea', 'eight lags or masonry screws for the seal frame',
           C(fast(8.0), avoid=ANCHOR_AVOID)),
          ('restraint', ['vehicle restraint', 'truck restraint', 'trailer restraint', 'dock lock'], 1, 'ea', 'one vehicle restraint per door',
           {'avoid': r'wheel chock|door lock|padlock'}),
          ('chock', ['wheel chock', 'trailer chock'], 0, 'ea', 'wheel chocks where there is no restraint (set to 1)'),
          ('light', ['dock light', 'led dock light', 'loading dock light'], 1, 'ea', 'one swing-arm dock light per door'),
          ('signal', ['communication light', 'dock signal light', 'traffic light', 'inside outside light'], 1, 'ea', 'one inside/outside signal light set per door',
           {'avoid': r'street|traffic signal pole|pedestrian'}),
          ('control', ['dock control panel', 'combination control panel', 'leveler control'], 1, 'ea', 'one control panel per door (leveler, restraint, door)'),
          ('disconnect', ['fused disconnect', 'disconnect switch', 'safety switch'], 1, 'ea', 'one disconnect per door', {'avoid': r'fuse only|fuses|cover|plug|pull out|ac disconnect'}),
          ('conduit', ['emt conduit 3/4', 'emt conduit', 'conduit'], lambda p: p['feeder_ft'], 'lf', 'power and controls, {feeder_ft} ft', {'avoid': POWER_AVOID}),
          ('wire', ['thhn 12', 'thhn', 'building wire'], lambda p: 4.0 * p['feeder_ft'] * 1.1, 'lf', 'power and control conductors + 10%',
           {'avoid': r'tracer|low voltage|cat|speaker|thermostat'}),
      ], {'pit_w': P(7, 'Pit width', 'ft', (r"(\d)\s*(?:'|ft)?\s*[x×]\s*\d{1,2}\s*(?:'|ft)",)),
          'pit_l': P(8, 'Pit length', 'ft', (r"\d\s*(?:'|ft)?\s*[x×]\s*(\d{1,2})\s*(?:'|ft)",)), 'feeder_ft': P(40, 'Power and control run', 'ft')}),

    # a fuller version of assembly_recipes_c's dock bumper and seal: for a door without a leveler
    R('rc_dock_bumper', 'Dock door bumpers and seal: {bumper}', 'specialties', 'count',
      r'dock bumper|loading dock bumper|laminated (?:rubber )?bumper|molded (?:rubber )?(?:dock )?bumper|steel[- ]faced bumper', [
          ('bumper', ['dock bumper', 'laminated dock bumper', 'molded dock bumper', 'steel faced dock bumper'], lambda p: p['bumpers'], 'ea',
           '{bumpers} bumpers per door', {'avoid': ELEV + r'|wall|door bumper|corner|stall|partition|parking|wheel stop|car\b|bumper guard|bumper rail|handrail'}),
          ('anchor', ['wedge anchor', 'concrete anchor', 'dock bumper anchor', 'anchor bolt'], None, 'ea', 'four anchors per bumper',
           C(fast(lambda p: 4.0 * p['bumpers']), avoid=ANCHOR_AVOID)),
          ('seal', ['dock seal', 'dock shelter', 'foam dock seal', 'truck shelter'], 1, 'ea', 'one seal or shelter per door', {'avoid': r'pad only|replacement pad|weatherstrip'}),
          ('seal_fastener', ['lag bolt', 'concrete screw', 'tapcon', 'masonry screw'], None, 'ea', 'eight lags or masonry screws for the seal frame',
           C(fast(8.0), avoid=ANCHOR_AVOID)),
          ('guide', ['wheel guide', 'truck wheel guide', 'trailer guide'], 2, 'ea', 'two wheel guides per door', {'avoid': r'rail|elevator'}),
          ('guide_anchor', ['concrete anchor', 'wedge anchor', 'expansion anchor'], None, 'ea', 'four anchors per wheel guide',
           C(fast(8.0), avoid=ANCHOR_AVOID)),
          ('light', ['dock light', 'led dock light', 'loading dock light'], 1, 'ea', 'one swing-arm dock light per door'),
          ('chock', ['wheel chock', 'trailer chock'], 1, 'ea', 'one wheel chock with chain per door'),
      ], {'bumpers': P(2, 'Bumpers per door', 'ea')}),

    # a fuller version of assembly_recipes_c's kitchen appliance set
    R('rc_residential_appliance_set', 'Kitchen appliance set: {range}', 'equipment', 'count',
      r'(?:electric|gas|induction|dual[- ]fuel|free[- ]?standing|slide[- ]in)\s+range\b|\brange\b.{0,20}\b(?:30|36)\s*(?:"|in\b)|\bcooking range\b', [
          ('range', ['electric range 30', 'electric range', 'gas range', 'freestanding range', 'slide-in range', 'range'], 1, 'ea', 'one range',
           {'avoid': r'hood|microwave|cord|receptacle|outlet|anti[- ]tip|bracket|backguard|griddle|commercial|restaurant|heavy duty|stock pot|filter|knob'}),
          ('anti_tip', ['anti-tip bracket', 'anti tip bracket', 'range anti-tip'], 1, 'ea', 'one anti-tip bracket with the range'),
          ('cord', ['range cord', '4 wire range cord', 'range power cord'], 1, 'ea', 'one 4-wire range cord (gas range: a gas connector instead)'),
          ('hood', ['range hood', 'over the range microwave', 'microwave hood', 'under cabinet hood', 'otr microwave'], 1, 'ea', 'one hood or over-the-range microwave',
           {'avoid': r'kitchen hood|exhaust hood type|type i|type ii|commercial|filter|duct|light bulb|liner'}),
          ('hood_duct', ['range hood duct', 'hood duct', '7 in duct', '6 in duct', 'rectangular hood duct'], lambda p: p['hood_duct_ft'] * 1.1, 'lf',
           'hood duct to the outside, {hood_duct_ft} ft + 10%', {'avoid': r'flex|dryer|insulation|tape|hanger|strap|grease|spiral'}),
          ('hood_cap', ['wall cap', 'roof jack', 'hood vent cap', 'exhaust wall cap'], 1, 'ea', 'one wall cap or roof jack with damper',
           {'avoid': r'dryer|chimney|flue'}),
          ('fridge', ['refrigerator', 'fridge', 'french door refrigerator', 'top freezer refrigerator'], 1, 'ea', 'one refrigerator',
           {'avoid': r'walk[- ]in|reach[- ]in|commercial|undercounter|wine|water line|ice maker kit|outlet box|filter'}),
          ('ice_line', ['ice maker kit', 'refrigerator water line', 'ice maker supply line', 'braided ice maker line'], 1, 'ea', 'one ice maker water line'),
          ('ice_box', ['ice maker outlet box', 'ice maker box', 'refrigerator outlet box'], 1, 'ea', 'one recessed valve box behind the refrigerator'),
          ('dw', ['dishwasher', 'residential dishwasher', 'built-in dishwasher'], 1, 'ea', 'one dishwasher',
           {'avoid': r'commercial|dish machine|warewash|install kit|supply|cord|elbow|bracket|air gap|detergent|rinse'}),
          ('dw_kit', ['dishwasher install kit', 'dishwasher installation kit', 'dishwasher elbow'], 1, 'ea', 'one install kit (3/8 elbow, supply)'),
          ('dw_supply', ['dishwasher supply line', 'braided dishwasher line', 'dishwasher connector'], 1, 'ea', 'one braided supply line'),
          ('dw_cord', ['dishwasher cord', 'dishwasher power cord', 'appliance cord'], 1, 'ea', 'one power cord (where not hard-wired)', {'avoid': r'range|dryer'}),
          ('air_gap', ['air gap', 'dishwasher air gap', 'dishwasher high loop'], 1, 'ea', 'one air gap or high-loop kit at the sink'),
          ('disposal', ['garbage disposal', 'food waste disposer', 'disposal', 'disposer'], 1, 'ea', 'one disposer',
           {'avoid': r'cord|flange|stopper|napkin|sanitary|commercial'}),
          ('disposal_cord', ['disposal cord', 'disposer cord', 'disposal power cord'], 1, 'ea', 'one disposer cord'),
      ], {'hood_duct_ft': P(10, 'Hood duct run', 'ft')}),

    R('re_refrigerator_install', 'Refrigerator with water line: {fridge}', 'equipment', 'count',
      r'\brefrigerator\b|\bfridge\b', [
          ('fridge', ['refrigerator', 'fridge', 'french door refrigerator', 'side by side refrigerator', 'top freezer refrigerator'], 1, 'ea', 'one refrigerator',
           {'avoid': r'walk[- ]in|reach[- ]in|commercial|undercounter|wine|water line|ice maker|outlet box|filter|coil|gasket|refrigerant'}),
          ('ice_line', ['ice maker kit', 'refrigerator water line', 'ice maker supply line', 'braided ice maker line'], 1, 'ea', 'one ice maker water line'),
          ('ice_box', ['ice maker outlet box', 'ice maker box', 'refrigerator outlet box'], 1, 'ea', 'one recessed valve box behind the refrigerator'),
          ('tube', ['pex 1/4', 'copper tubing 1/4', 'pex tubing 1/2', 'pex 1/2'], lambda p: p['line_ft'] * 1.1, 'lf', 'water line to the box, {line_ft} ft + 10%',
           {'avoid': r'fitting|elbow|coupling|crimp|clamp|tool'}),
          ('anti_tip', ['refrigerator anti-tip', 'anti-tip strap', 'anti tip bracket'], 0, 'ea', 'an anti-tip strap where specified'),
      ], {'line_ft': P(15, 'Water line run', 'ft')}),

    R('re_dishwasher_install', 'Dishwasher hookup: {dw}', 'equipment', 'count', r'\bdishwasher\b', [
          ('dw', ['dishwasher', 'residential dishwasher', 'built-in dishwasher', 'undercounter dishwasher'], 1, 'ea', 'one dishwasher',
           {'avoid': r'commercial|dish machine|warewash|door type|conveyor|install kit|supply|cord|elbow|bracket|air gap|detergent|rinse|booster'}),
          ('kit', ['dishwasher install kit', 'dishwasher installation kit', 'dishwasher elbow'], 1, 'ea', 'one install kit (3/8 x 3/4 elbow)'),
          ('supply', ['dishwasher supply line', 'braided dishwasher line', 'dishwasher connector'], 1, 'ea', 'one braided supply line'),
          ('valve', ['angle stop', 'dual outlet angle stop', 'angle valve', 'stop valve'], 1, 'ea', 'one dual-outlet stop under the sink',
           {'avoid': r'gas|check|ball valve 2|gate'}),
          ('cord', ['dishwasher cord', 'dishwasher power cord', 'appliance cord'], 1, 'ea', 'one power cord (where not hard-wired)', {'avoid': r'range|dryer'}),
          ('drain', ['dishwasher drain hose', 'drain hose extension', 'dishwasher tailpiece', 'branch tailpiece'], 1, 'ea', 'one drain tailpiece or hose extension'),
          ('air_gap', ['air gap', 'dishwasher air gap', 'dishwasher high loop'], 1, 'ea', 'one air gap or high-loop kit'),
          ('bracket', ['dishwasher mounting bracket', 'dishwasher bracket', 'side mount bracket'], 1, 'ea', 'one set of mounting brackets for stone tops'),
      ]),

    R('re_washer_dryer', 'Washer and dryer hookup: {washer}', 'equipment', 'count',
      r'(?:clothes|front[- ]load|top[- ]load|laundry|stackable)\s+washer|washing machine|washer\s*(?:and|&|/)\s*dryer', [
          ('washer', ['clothes washer', 'front load washer', 'top load washer', 'washing machine', 'washer'], 1, 'ea', 'one washer',
           {'avoid': r'pressure washer|plate washer|flat washer|lock washer|fender washer|dish|box|hose|pan|dryer only|parts washer|window'}),
          ('dryer', ['clothes dryer', 'electric dryer', 'gas dryer', 'dryer'], 1, 'ea', 'one dryer',
           {'avoid': r'hand dryer|hair dryer|vent|cord|box|duct|booster|air dryer|refrigerated|desiccant|sash|dryer sheet'}),
          ('box', ['washer outlet box', 'washing machine outlet box', 'laundry box'], 1, 'ea', 'one recessed washer box (valves and drain)'),
          ('hose', ['washer hose', 'washing machine hose', 'braided washer hose'], 2, 'ea', 'hot and cold fill hoses', {'avoid': r'garden|drain|dryer'}),
          ('pan', ['washer pan', 'washing machine pan', 'drain pan'], lambda p: p['pan'], 'ea', '{pan} drain pan where the laundry is over a finished room',
           {'avoid': r'water heater|condensate|ac|furnace|oil|paint'}),
          ('vent_duct', ['dryer vent duct', 'rigid dryer duct', '4 in dryer duct', 'dryer duct'], lambda p: p['vent_ft'] * 1.1, 'lf',
           'rigid 4 in duct to the outside, {vent_ft} ft + 10%', {'avoid': r'flex(?!ible metal)|foil|vinyl|cap|box|tape|clamp|periscope'}),
          ('elbow', ['4 in elbow', 'dryer vent elbow', 'dryer elbow'], lambda p: p['elbows'], 'ea', '{elbows} elbows on the vent run',
           {'avoid': r'\bcap\b|hood|\bbox\b|periscope|pvc|copper|conduit|emt|dwv|sch'}),
          ('vent_cap', ['dryer vent cap', 'dryer wall cap', 'dryer vent hood', 'dryer roof vent'], 1, 'ea', 'one vent cap with damper outside'),
          ('vent_box', ['dryer vent box', 'dryer box', 'recessed dryer box'], 1, 'ea', 'one recessed dryer box so the dryer sits back'),
          ('periscope', ['dryer periscope', 'periscope vent', 'dryer transition duct'], 1, 'ea', 'one transition from the dryer to the wall'),
          ('tape', ['foil tape', 'aluminum foil tape', 'hvac foil tape'], None, 'lf', 'foil tape at every joint (no screws in dryer duct)',
           C(first(need(lambda p: p['vent_ft'] / 5.0 * 1.5 + 3.0, 'lf'), lambda p, u, n: 1.0 / 0.25 if _u(u) in ('roll', 'ea', '') else None))),
          ('cord', ['dryer cord', '4 wire dryer cord', 'dryer power cord'], 1, 'ea', 'one 4-wire dryer cord (gas dryer: a gas connector instead)'),
      ], {'vent_ft': P(10, 'Dryer vent run', 'ft'), 'elbows': P(2, 'Elbows on the vent', 'ea'), 'pan': P(1, 'Washer pans', 'ea')}),

    R('re_foodservice_hookup', 'Foodservice equipment hookup: {equip}', 'equipment', 'count',
      r'\bfryer\b|griddle|char ?broil|combi oven|convection oven|\bsteamer\b|braising pan|tilting skillet|commercial range|restaurant range|'
      r'steam kettle|salamander|conveyor oven|deck oven|rotisserie|wok range|stock pot range', [
          ('equip', ['gas fryer', 'fryer', 'griddle', 'charbroiler', 'combi oven', 'convection oven', 'commercial range', 'steamer', 'braising pan', 'steam kettle'],
           1, 'ea', 'one piece of cooking equipment',
           {'avoid': r'connector|hose|quick disconnect|restraint|cable|valve|filter|caster|leg|oil|shortening|basket|cleaner|scraper|brush|liner|stand only|hood|suppression|thermometer'}),
          ('gas_hose', ['gas connector with quick disconnect', 'quick disconnect gas hose', 'commercial gas connector', 'gas hose'], 1, 'ea',
           'one coated gas connector with quick disconnect (for gas equipment)', {'avoid': r'appliance connector 1/2 in residential|dryer|range residential|regulator only|propane tank'}),
          ('restraint', ['restraining cable', 'restraint cable', 'restraining device', 'equipment restraint'], 1, 'ea', 'one restraining cable for equipment on casters'),
          ('gas_valve', ['gas shutoff valve', 'gas ball valve', 'gas cock', 'gas valve'], 1, 'ea', 'one shutoff ahead of the connector'),
          ('casters', ['swivel caster', 'caster set', 'locking caster'], lambda p: p['casters'], 'ea', '{casters} casters (set to 0 on legs)',
           {'avoid': r'chair|cart|bed|dock'}),
          ('water_filter', ['water filter', 'steamer water filter', 'water treatment cartridge'], lambda p: p['water'], 'ea',
           'a water filter on steam and combi equipment ({water} per piece)', {'avoid': r'refrigerator|pitcher|pool|refill'}),
          ('supply', ['braided supply line', 'supply hose', 'stainless supply line'], lambda p: p['water'], 'ea', 'a supply hose where the equipment takes water'),
          ('drain', ['indirect drain', 'drain pipe', 'copper pipe 3/4'], lambda p: p['water'] * p['drain_ft'], 'lf',
           'an indirect drain to the floor sink, {drain_ft} ft, where the equipment drains', {'avoid': r'fitting|elbow|floor drain|roof|cleanout|sewer'}),
          ('cord', ['cord and plug', 'equipment cord', 'power cord 3 wire'], lambda p: p['cords'], 'ea', '{cords} cord and plug for electric equipment',
           {'avoid': r'extension|range cord|dryer cord|dishwasher'}),
          ('anchor', ['concrete anchor', 'wedge anchor', 'expansion anchor'], None, 'ea', 'two anchors for the restraint eyebolt',
           C(fast(2.0), avoid=ANCHOR_AVOID)),
      ], {'casters': P(4, 'Casters per piece', 'ea'), 'water': P(0, 'Takes water and drains (1 = yes)', 'x', ((r'combi|steamer|kettle', 1),)),
          'drain_ft': P(6, 'Indirect drain run', 'ft'), 'cords': P(0, 'Electric (1 = yes)', 'x', ((r'electric', 1),))}),

    R('re_basketball_backstop', 'Basketball backstop: {backstop}', 'equipment', 'count',
      r'backstop|basketball (?:goal|system|unit|hoop)|ceiling[- ]suspended (?:basketball|backstop)', [
          ('backstop', ['ceiling suspended backstop', 'basketball backstop', 'wall mounted backstop', 'forward fold backstop', 'basketball goal system'], 1, 'ea',
           'one backstop structure', {'avoid': r'baseball|softball|chain link|fence|winch|strap|padding|pad\b|net only|rim only|backboard only|key switch|height adjuster'}),
          ('board', ['glass backboard', 'basketball backboard', 'backboard'], 1, 'ea', 'one backboard', {'avoid': r'padding|pad|edge|mount'}),
          ('goal', ['breakaway goal', 'basketball goal', 'basketball rim', 'breakaway rim'], 1, 'ea', 'one breakaway goal with net',
           {'avoid': r'system|backstop|portable|net only'}),
          ('pad', ['backboard padding', 'backboard edge padding', 'edge pad'], 1, 'ea', 'one set of backboard edge padding'),
          ('winch', ['backstop winch', 'electric winch', 'winch'], lambda p: p['winches'], 'ea', '{winches} electric winch to raise the backstop',
           {'avoid': r'trailer|boat|truck|atv|hand winch strap'}),
          ('switch', ['key switch', 'winch key switch', 'backstop key switch'], lambda p: p['winches'], 'ea', 'one key switch per winch'),
          ('safety', ['safety strap', 'backstop safety strap', 'safety belt', 'fall arrest device'], 1, 'ea', 'one safety strap or belt-arrest device'),
          ('adjuster', ['height adjuster', 'goal height adjuster'], lambda p: p['adjusters'], 'ea', 'a height adjuster where specified'),
          ('steel', ['support steel', 'unistrut', 'structural steel angle', 'steel pipe'], lambda p: p['steel_ft'], 'lf',
           'support steel between the roof joists, {steel_ft} ft', {'avoid': r'fitting|nut|clamp|spring|hanger|conduit'}),
          ('clamp', ['beam clamp', 'joist clamp', 'girder clamp'], 8, 'ea', 'eight beam clamps to hang the structure'),
          ('conduit', ['emt conduit 3/4', 'emt conduit', 'conduit'], lambda p: p['winches'] * p['feeder_ft'], 'lf', 'winch power and key switch, {feeder_ft} ft per winch',
           {'avoid': POWER_AVOID}),
          ('wire', ['thhn 12', 'thhn', 'building wire'], lambda p: p['winches'] * 4.0 * p['feeder_ft'] * 1.1, 'lf', 'power and switch conductors + 10%',
           {'avoid': r'tracer|low voltage|cat|speaker|thermostat'}),
      ], {'winches': P(1, 'Winches', 'ea', ((r'wall mount|wall-mount|stationary|fixed', 0),)), 'adjusters': P(0, 'Height adjusters', 'ea'),
          'steel_ft': P(20, 'Support steel', 'ft'), 'feeder_ft': P(50, 'Winch circuit run', 'ft')}),

    R('re_gym_wall_pad', 'Gym wall padding: {pad}', 'equipment', 'area', r'wall pad|gym pad|wall padding|gym(?:nasium)? padding|wall mat', [
          ('pad', ['gym wall pad', 'wall padding', 'wall pad', 'gymnasium wall pad'], None, 'sf', 'wall area + 3% (panels come in 2 ft widths)',
           C(first(need(1.03, 'sf'), need(lambda p: 1.03 / (2.0 * p['pad_h']), 'ea')), avoid=r'z[- ]clip|nailer|strip|cutout|backboard|edge pad|carpet|floor')),
          ('nailer', ['mounting strip', 'nailer strip', 'z-clip', 'wall pad mounting strip', '1x4 nailer'], lambda p: 2.0 / p['pad_h'] * 1.05, 'lf',
           'a mounting strip at the top and bottom of {pad_h} ft panels + 5%', {'avoid': r'panel clip|ceiling|grid'}),
          ('anchor', ['tapcon', 'concrete screw', 'masonry screw', 'wall anchor'], None, 'ea', 'one screw every 16 in along each strip',
           C(fast(lambda p: 2.0 / p['pad_h'] * 12.0 / 16.0), avoid=ANCHOR_AVOID)),
          ('cutout', ['outlet cutout', 'cutout', 'pad cutout'], lambda p: 1.0 / p['cut_sf'], 'ea', 'one cutout for a device per {cut_sf} SF'),
      ], {'pad_h': P(6, 'Pad height', 'ft', (r"(\d)\s*(?:'|ft)\s*(?:high|tall|h\b)", r"2\s*(?:'|ft)?\s*x\s*(\d)\s*(?:'|ft)")),
          'cut_sf': P(60, 'Wall per device cutout', 'SF')}),

    # ══ 12 furnishings ═════════════════════════════════════════════════════════════════════════════════════════════════
    # a fuller version of assembly_recipes_c's casework run (same wall_share parameter)
    R('rc_casework_run', 'Casework install per LF: {base}', 'casework', 'linear',
      r'plastic laminate base|laminate casework|\bplam\b.{0,20}cabinet|casework|base cabinet', [
          ('base', ['plastic laminate base cabinet', 'base cabinet', 'casework base cabinet', 'casework'], 1.0, 'lf', 'base cabinet the length of the run',
           {'avoid': r'wall cabinet|upper|countertop|counter top|filler|toe kick|end panel|scribe|shim|screw|\blab\b|epoxy'}),
          ('wall', ['wall cabinet', 'upper cabinet', 'plastic laminate wall cabinet'], lambda p: p['wall_share'], 'lf', 'wall cabinets over {wall_share} of the run',
           {'avoid': r'pull|hinge|knob|filler|rail|crown'}),
          ('top', ['plastic laminate countertop', 'laminate countertop', 'solid surface countertop', 'quartz countertop', 'countertop'], None, 'lf',
           'a 25 in top the length of the run + 5% for end cuts (by the LF or the SF)',
           C(first(need(1.05, 'lf'), need(25.0 / 12.0 * 1.05, 'sf')), avoid=r'adhesive|sealant|bracket|splash|seam|caulk|screw|epoxy resin|lab')),
          ('splash', ['backsplash', 'back splash', 'laminate backsplash'], 1.05, 'lf', 'a 4 in splash along the wall + 5%', {'avoid': r'tile|end splash'}),
          ('filler', ['filler strip', 'cabinet filler', 'plastic laminate filler'], lambda p: 2.0 * (2.875 + 2.5 * p['wall_share']) / p['run'] * 1.1, 'lf',
           'a filler at each end of a {run} ft run, base (34-1/2 in) and wall (30 in) height, + 10%'),
          ('scribe', ['scribe molding', 'scribe strip', 'scribe'], lambda p: (2.0 * (2.875 + 2.5 * p['wall_share']) + p['run'] * p['wall_share']) / p['run'] * 1.1, 'lf',
           'scribe at both wall ends and along the top of the wall cabinets + 10%', {'avoid': r'tool|saw'}),
          ('toe', ['toe kick', 'toekick', 'toe kick board'], 1.05, 'lf', 'a toe kick along the base where it is site-applied + 5%', {'avoid': r'heater|vent|grille'}),
          ('end', ['finished end panel', 'end panel', 'cabinet end panel'], lambda p: 2.0 / p['run'], 'ea', 'a finished end panel at each exposed end of a {run} ft run',
           {'avoid': r'locker|counter'}),
          ('rail', ['hanging rail', 'mounting rail', 'cabinet rail', 'french cleat'], lambda p: p['wall_share'] * 1.05, 'lf',
           'a hanging rail or ledger under the wall cabinets + 5%'),
          ('pull', ['cabinet pull', 'wire pull', 'cabinet handle', 'knob'], lambda p: 0.4 + 0.25 + 0.67 * p['wall_share'], 'ea',
           'a pull per door and drawer: 0.4 doors + 0.25 drawers per LF of base, 0.67 doors per LF of wall cabinet',
           {'avoid': r'door pull|push|pull station|pull box|wire pull(?:ing)?|fish tape|pull string|pull plate|lever|edge pull'}),
          ('hinge', ['concealed hinge', 'cabinet hinge', 'euro hinge'], lambda p: 2.0 * (0.4 + 0.67 * p['wall_share']), 'ea', 'two hinges per door',
           {'avoid': r'butt|door hinge|continuous|piano|partition|gate|4\.5|4-1/2'}),
          ('slide', ['drawer slide', 'full extension slide', 'drawer glide'], 0.25, 'ea', 'a pair of slides per drawer, 0.25 drawers per LF', {'avoid': r'pocket|door'}),
          ('screw', ['cabinet screw', 'cabinet installation screw', 'mounting screw'], None, 'ea',
           'two wall screws per 2 ft base cabinet, four per 2 ft wall cabinet, two joining screws per joint, + 10%',
           C(fast(lambda p: (1.0 + 2.0 * p['wall_share'] + 1.0) * 1.1), avoid=r'drywall|deck|roof|sheet metal|tek|concrete')),
          ('top_screw', ['countertop screw', 'pan head screw', 'wood screw'], None, 'ea', 'three screws per LF up through the cabinet corner blocks',
           C(fast(3.0), avoid=r'drywall|deck|roof|sheet metal|tek|concrete')),
          ('shims', ['shims', 'wood shims', 'composite shims'], None, 'ea', 'one bundle of shims per 12 LF',
           C(lambda p, u, n: 12.0 if _u(u) in ('ea', 'bundle', 'bdl', 'pack', 'box', '') else None)),
          ('caulk', ['silicone sealant', 'clear silicone', 'latex caulk', 'caulk'], None, 'ea', 'one tube per 10 LF at the splash and wall joints',
           C(tubes(0.1), avoid=r'firestop|butyl|roof|traffic|polyurethane')),
          ('adhesive', ['construction adhesive', 'panel adhesive'], None, 'ea', 'one tube per 20 LF for the splash',
           C(tubes(0.05), avoid=r'spray|floor|carpet|roof')),
      ], {'wall_share': P(0.5, 'Wall cabinet share of run', 'x'), 'run': P(12, 'Typical run between walls', 'ft')}),

    # a fuller version of assembly_recipes_c's window blind (same win_w and win_h parameters)
    R('rc_window_blind', 'Window shade or blind: {blind}', 'furnishings', 'area',
      r'window blind|roller shade|roller blind|horizontal blind|mini ?blind|vertical blind|window shade|window treatment|solar shade|blackout shade', [
          ('blind', ['roller shade', 'manual roller shade', 'horizontal blind', 'window blind', 'mini blind', 'window shade', 'solar shade'], None, 'sf',
           'window area, or one shade per {win_w} x {win_h} ft window',
           C(first(need(1.0, 'sf'), need(lambda p: 1.0 / (p['win_w'] * p['win_h']), 'ea')),
             avoid=r'bracket|fascia|valance|side channel|tensioner|cord cleat|wand only|fabric only|screw|hold down|remote only|motor only')),
          ('bracket', ['shade bracket', 'mounting bracket', 'blind bracket', 'headrail bracket'], lambda p: (2.0 + max(0.0, p['win_w'] - 6.0) / 4.0) / (p['win_w'] * p['win_h']), 'ea',
           'two brackets per shade, plus one for every 4 ft over 6 ft wide', {'avoid': r'grab|shelf|elevator|rail bracket|partition'}),
          ('fascia', ['fascia', 'valance', 'shade fascia', 'cassette'], lambda p: 1.02 / p['win_h'], 'lf', 'a fascia or valance across the window width + 2%',
           {'avoid': r'board|roof|soffit|siding|gutter|metal fascia|aluminum fascia panel'}),
          ('pocket', ['shade pocket', 'ceiling pocket', 'recessed shade pocket'], lambda p: p['pocket'] * 1.02 / p['win_h'], 'lf',
           'a ceiling pocket across the window where shades recess ({pocket} = yes)'),
          ('channel', ['side channel', 'light blocking side channel'], lambda p: p['channels'] * 2.0 / p['win_w'], 'lf',
           'side channels both sides of the window for blackout shades ({channels} = yes)'),
          ('tensioner', ['chain tensioner', 'cord tensioner', 'cord cleat', 'child safety device'], lambda p: 1.0 / (p['win_w'] * p['win_h']), 'ea',
           'one chain tensioner or cord cleat per shade'),
          ('hold_down', ['hold down bracket', 'bottom hold down'], lambda p: p['hold_downs'] / (p['win_w'] * p['win_h']), 'ea', '{hold_downs} hold-down brackets per shade on doors'),
          ('screw', ['mounting screw', 'wall anchor', 'drywall anchor', 'wood screw'], None, 'ea', 'two screws or anchors per bracket',
           C(fast(lambda p: 2.0 * (2.0 + max(0.0, p['win_w'] - 6.0) / 4.0) / (p['win_w'] * p['win_h'])), avoid=ANCHOR_AVOID)),
          ('blocking', ['wood blocking', 'fire retardant blocking', '2x4 blocking'], lambda p: p['blocking'] * 1.05 / p['win_h'], 'lf',
           'blocking across the head where the shade mounts to drywall ({blocking} = yes)'),
      ], {'win_w': P(4, 'Window width', 'ft', (r"(\d{1,2})\s*(?:'|ft)?\s*[x×]\s*\d{1,2}\s*(?:'|ft)",)),
          'win_h': P(5, 'Window height', 'ft', (r"\d{1,2}\s*(?:'|ft)?\s*[x×]\s*(\d{1,2})\s*(?:'|ft)",)),
          'pocket': P(0, 'Ceiling pocket (1 = yes)', 'x'), 'channels': P(0, 'Side channels (1 = yes)', 'x', ((r'blackout|room darkening', 1),)),
          'hold_downs': P(0, 'Hold-downs per shade', 'ea'), 'blocking': P(0, 'Head blocking (1 = yes)', 'x')}),

    # a fuller version of assembly_recipes_c's entrance mat (same side parameter, the typical mat area)
    R('rc_floor_mat', 'Entrance mat with frame: {mat}', 'furnishings', 'area',
      r'entrance mat|entry mat|walk[- ]off mat|recessed mat|entrance grid|entrance grille|foot grille|floor mat', [
          ('mat', ['recessed entrance mat', 'entrance mat', 'walk-off mat', 'entrance grid', 'foot grille', 'recessed mat'], None, 'sf',
           'mat area + 5% to fit the well (or one mat per {side} SF)',
           C(first(need(1.05, 'sf'), need(lambda p: 1.0 / p['side'], 'ea')), avoid=r'mat frame only|ramped edge|adhesive|tape|drain|anti[- ]fatigue|rubber floor|mouse|yoga')),
          ('frame', ['mat frame', 'recessed mat frame', 'aluminum mat frame', 'angle frame'], lambda p: 4.0 * math.sqrt(p['side']) / p['side'] * 1.05, 'lf',
           'frame around a {side} SF well: its perimeter / area + 5%', {'avoid': r'door|window|picture|bed|sign'}),
          ('anchor', ['frame anchor', 'concrete screw', 'tapcon', 'anchor clip'], None, 'ea', 'one anchor per foot of frame',
           C(fast(lambda p: 4.0 * math.sqrt(p['side']) / p['side']), avoid=ANCHOR_AVOID)),
          ('fill', ['leveling compound', 'patching compound', 'grout', 'non-shrink grout'], None, 'lb',
           'leveling under the frame and in the well: about 1 lb per SF',
           C(pack(lambda p: 50.0, 50, 'lb'), avoid=r'tile|sanded|epoxy grout|masonry|cmu')),
          ('drain', ['mat well drain', 'floor drain', 'area drain'], lambda p: p['drains'] / p['side'], 'ea', '{drains} drain in an exterior well'),
          ('edge', ['ramped edge', 'vinyl edge', 'mat edge', 'beveled edge'], lambda p: p['surface'] * 4.0 * math.sqrt(p['side']) / p['side'] * 1.05, 'lf',
           'a ramped edge all round a surface-applied mat ({surface} = surface mounted)'),
          ('adhesive', ['flooring adhesive', 'mat adhesive', 'carpet adhesive'], lambda p: p['surface'] / 100.0, 'gal', 'a gallon per 100 SF for a glued surface mat'),
      ], {'side': P(24, 'Mat area', 'SF', (r"(\d{1,2})\s*(?:'|ft)?\s*[x×]\s*\d{1,2}\s*(?:'|ft)",)),
          'drains': P(0, 'Drains per mat', 'ea'), 'surface': P(0, 'Surface mounted (1 = yes)', 'x', ((r'surface', 1),))}),

    R('re_site_bench', 'Site bench: {bench}', 'furnishings', 'count',
      r'(?:site|park|outdoor|exterior|memorial|backless|picnic)\s+bench|bench.{0,25}(?:surface mount|in[- ]ground|embed)|picnic table', [
          ('bench', ['site bench', 'park bench', 'outdoor bench', 'backless bench', 'picnic table'], 1, 'ea', 'one bench',
           {'avoid': r'locker|work ?bench|lab bench|grinder|vise|cushion|pad|anchor|kit|weight bench|bench mark|benchmark|bench top'}),
          ('anchor', ['stainless wedge anchor', 'wedge anchor', 'tamper resistant anchor', 'concrete anchor'], None, 'ea',
           'two anchors per leg on a surface-mounted bench', C(fast(lambda p: 2.0 * p['legs'] * (1.0 - p['embed'])), avoid=ANCHOR_AVOID)),
          ('nut', ['security nut', 'tamper resistant nut', 'tamper proof nut'], None, 'ea', 'a security nut on each anchor',
           C(fast(lambda p: 2.0 * p['legs'] * (1.0 - p['embed'])))),
          ('concrete', ['concrete mix 80 lb', 'concrete mix', 'fast setting concrete', 'post mix'], None, 'lb',
           'one 80 lb bag per embedded leg ({embed} = embedded)', C(bags(lambda p: 80.0 * p['legs'] * p['embed']), avoid=r'ready|truck|block|form')),
          ('pad', ['ready-mix concrete', 'concrete 3000'], lambda p: p['pad_sf'] * 0.33 / 27.0 * 1.1, 'cy', 'a 4 in pad of {pad_sf} SF + 10% where the bench has none',
           {'avoid': r'bag|mix 80|pump|block|form'}),
      ], {'legs': P(4, 'Legs or mounting feet', 'ea'), 'embed': P(0, 'Embedded legs (1 = yes)', 'x', ((r'in[- ]ground|embed', 1),)),
          'pad_sf': P(0, 'New concrete pad', 'SF')}),

    R('re_bike_rack', 'Bike rack: {rack}', 'furnishings', 'count', r'bike rack|bicycle rack|bike loop|bike hoop|inverted u rack|bike corral', [
          ('rack', ['bike rack', 'bicycle rack', 'inverted u bike rack', 'bike hoop'], 1, 'ea', 'one rack (each inverted U parks two bikes)',
           {'avoid': r'anchor|nut|kit|shelter|repair stand|car rack|hitch|roof rack|sign'}),
          ('anchor', ['stainless wedge anchor', 'wedge anchor', 'tamper resistant anchor', 'concrete anchor'], None, 'ea',
           'two anchors per flange on a surface-mounted rack', C(fast(lambda p: 2.0 * p['legs'] * (1.0 - p['embed'])), avoid=ANCHOR_AVOID)),
          ('nut', ['security nut', 'tamper resistant nut', 'tamper proof nut'], None, 'ea', 'a security nut on each anchor',
           C(fast(lambda p: 2.0 * p['legs'] * (1.0 - p['embed'])))),
          ('concrete', ['concrete mix 80 lb', 'concrete mix', 'fast setting concrete', 'post mix'], None, 'lb',
           'one 80 lb bag per embedded leg ({embed} = embedded)', C(bags(lambda p: 80.0 * p['legs'] * p['embed']), avoid=r'ready|truck|block|form')),
          ('sign', ['bike parking sign', 'bicycle parking sign'], lambda p: p['signs'], 'ea', '{signs} bike parking sign per rack area'),
      ], {'legs': P(2, 'Legs per rack', 'ea'), 'embed': P(0, 'Embedded (1 = yes)', 'x', ((r'in[- ]ground|embed', 1),)),
          'signs': P(0, 'Signs per rack', 'ea')}),

    R('re_site_receptacle', 'Site trash receptacle: {receptacle}', 'furnishings', 'count',
      r'(?:site|outdoor|exterior|park)\s+(?:trash|litter|waste) receptacle|litter receptacle|recycling receptacle', [
          ('receptacle', ['site trash receptacle', 'litter receptacle', 'outdoor waste receptacle', 'recycling receptacle'], 1, 'ea', 'one receptacle',
           {'avoid': r'liner|bag|lid only|anchor|dumpster|toilet|restroom|recessed'}),
          ('liner', ['receptacle liner', 'rigid liner', 'trash can liner'], 1, 'ea', 'one rigid liner', {'avoid': r'bag|roll|case'}),
          ('anchor', ['stainless wedge anchor', 'wedge anchor', 'tamper resistant anchor', 'concrete anchor'], None, 'ea', 'three or four anchors at the base',
           C(fast(4.0), avoid=ANCHOR_AVOID)),
      ]),
]
