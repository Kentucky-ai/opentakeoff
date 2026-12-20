"""What is this file, and which trade is this item? Rules only, no model (library_drop).

File kinds, in the order they are tried (the first that fits wins; each answer keeps the words that decided it, so the
person can see why):

    pack            a price pack a colleague shared from this app (.otprices)
    qb_items        QuickBooks Products and Services export
    qb_purchases    QuickBooks "Purchases by Vendor / Product Detail" report
    takeoff         another product's measured quantities with no prices (Bluebeam Markups List, PlanSwift, OST)
    labor           a labor rate sheet (craft, wage, burden, fringe)
    invoice         a supplier invoice
    quote           a supplier quote
    bid             an old bid, proposal or estimate the company sent
    catalog         another estimating product's cost catalog (cost code, cost type, unit cost)
    prices          any other price sheet
    unknown         nothing above fits (a model may read it, on request)

Trades are the app's own trade catalog (trade_catalog.TRADES ids), never CSI lists (research.md: CSI's license bars
shipping them). An item's trade comes from its words and abbreviations, then its unit, then the sheet's name, then the
file's main trade.
"""
from __future__ import annotations

import re
from functools import lru_cache

import trade_catalog

KIND_LABELS = {
    'pack': 'Price pack from a colleague', 'qb_items': 'QuickBooks items', 'qb_purchases': 'QuickBooks purchases',
    'takeoff': 'Quantities from another product', 'labor': 'Labor rates', 'invoice': 'Invoice', 'quote': 'Supplier quote',
    'bid': 'Old bid', 'bid_tab': 'Bid tabulation', 'catalog': 'Cost catalog', 'prices': 'Price sheet', 'unknown': 'Not sure what this is',
}


def _norm(text) -> str:
    return re.sub(r'[^a-z0-9/#%$&]+', ' ', str(text or '').lower()).strip()


def _has(words, text) -> list:
    return [w for w in words if re.search(r'(?<![a-z0-9])' + re.escape(w) + r'(?![a-z0-9])', text)]


QB_ITEM_HEADERS = ('product service name', 'product service', 'sales price rate', 'sales price', 'purchase cost',
                   'income account', 'expense account', 'sales description', 'purchase description', 'qty on hand',
                   'quantity on hand', 'item name', 'item type')
QB_PURCHASE_HEADERS = ('transaction type', 'num', 'memo description', 'product service', 'qty', 'rate', 'amount',
                       'balance', 'vendor')
MEASURE_HEADERS = ('subject', 'page label', 'measurement', 'length', 'area', 'count', 'layer', 'space', 'author',
                   'takeoff quantity', 'measured quantity', 'quantity', 'qty')
PRICE_HEADERS = ('unit price', 'unit cost', 'price', 'cost', 'mat l', 'material', 'labor', 'net price', 'list price',
                 'price each', 'cost each', 'rate', 'each', '$')
LABOR_HEADERS = ('craft', 'classification', 'base wage', 'wage', 'burden', 'fringe', 'loaded rate', 'hourly rate',
                 'rate hr', 'rate per hour', 'day rate', 'crew', 'labor class', 'journeyman', 'foreman', 'apprentice')
CATALOG_HEADERS = ('cost code', 'cost type', 'unit cost', 'unit price', 'taxable', 'matlcostrate', 'lbrbasecostrate',
                   'catalog number', 'phase code')
INVOICE_WORDS = ('invoice', 'invoice #', 'invoice no', 'invoice number', 'invoice date', 'bill to', 'remit to', 'amount due',
                 'balance due', 'due date', 'terms net', 'net 30', 'packing slip', 'ship date', 'po #', 'po number')
QUOTE_WORDS = ('quote', 'quotation', 'quote #', 'quote no', 'quote number', 'valid through', 'valid until', 'quote valid',
               'expires', 'pricing valid', 'prices good', 'estimate #', 'ship to', 'sold to', 'salesperson', 'fob')
BID_WORDS = ('proposal', 'bid proposal', 'we propose', 'we are pleased', 'scope of work', 'scope of work', 'inclusions',
             'exclusions', 'qualifications', 'clarifications', 'base bid', 'alternate', 'alternates', 'overhead', 'profit',
             'bond', 'acceptance', 'accepted by', 'sincerely', 'respectfully submitted', 'general contractor', 'project',
             'addendum', 'addenda', 'this proposal', 'price is valid', 'unit prices')


def sort_table(headers, *, sheet='', filename='', title='') -> tuple[str, list]:
    """A sheet's kind from its header row (and the rows above it: `title`). Returns (kind, the words that decided)."""
    head = ' | '.join(_norm(h) for h in headers if h not in (None, ''))
    above = _norm(title) + ' ' + _norm(sheet) + ' ' + _norm(filename)
    qb = _has(QB_ITEM_HEADERS, head.replace('/', ' '))    # "Product/Service" is "product service"
    if len(qb) >= 2 and ('product service name' in qb or 'sales price rate' in qb or 'purchase cost' in qb or 'income account' in qb):
        return 'qb_items', qb
    if re.search(r'(?:^| \| )type(?: \||$)', head) and re.search(r'(?:^| \| )item(?: \||$)', head) and \
            _has(('cost', 'price', 'sales price', 'purchase cost'), head) and (
                _has(('description', 'qty on hand', 'u m', 'u/m', 'preferred vendor'), head) or re.search(r'\bitem list\b', above)):
        return 'qb_items', ['item', 'type']           # QuickBooks Desktop's Item List (Item, Description, Type, Cost, Price)
    if 'product service' in qb and re.search(r'(?:^| \| )type(?: \||$)', head) and _has(('cost', 'price', 'rate', 'sales price'), head):
        return 'qb_items', qb + ['type']            # QuickBooks Online's short Products and Services export
    if re.search(r'purchases by (vendor|product|item)|expenses by vendor|transaction list by vendor', above):
        return 'qb_purchases', ['purchases by vendor' if 'vendor' in above else 'purchases by product']
    if len(_has(('transaction type', 'num', 'memo description'), head)) >= 2 and _has(('rate', 'amount'), head):
        return 'qb_purchases', _has(QB_PURCHASE_HEADERS, head)
    prices = _has(PRICE_HEADERS, head)
    measures = _has(MEASURE_HEADERS, head)
    if len(measures) >= 3 and ('subject' in measures or 'page label' in measures or 'measurement' in measures) and not \
            _has(('unit price', 'unit cost', 'price each', 'cost each', 'price', 'cost'), head):
        return 'takeoff', measures
    labor = _has(LABOR_HEADERS, head)
    if len(labor) >= 2 and _has(('wage', 'base wage', 'burden', 'fringe', 'loaded rate', 'hourly rate', 'rate hr',
                                 'rate per hour', 'day rate'), head) and not _has(('uom', 'u m', 'unit', 'description'), head):
        return 'labor', labor
    catalog = _has(CATALOG_HEADERS, head)
    if len(catalog) >= 2 and ('cost code' in catalog or 'cost type' in catalog or 'matlcostrate' in catalog):
        return 'catalog', catalog
    if prices:
        return 'prices', prices
    if labor:
        return 'labor', labor
    return 'unknown', []


def sort_document(text: str, filename: str = '') -> tuple[str, list]:
    """A document's kind from its text (the first pages) and name."""
    top = _norm(text[:6000])
    name = _norm(filename)
    scores = {}
    found = {}
    for kind, words, title in (('invoice', INVOICE_WORDS, r'^\W*(?:\S+\s+){0,12}invoice\b'),
                               ('quote', QUOTE_WORDS, r'^\W*(?:\S+\s+){0,12}(?:quote|quotation)\b'),
                               ('bid', BID_WORDS, r'^\W*(?:\S+\s+){0,30}(?:proposal|bid)\b')):
        hits = _has(words, top)
        found[kind] = hits
        scores[kind] = len(hits) + (3 if re.search(title, top) else 0) + (3 if _has([kind, 'quotation' if kind == 'quote'
                                                                                         else kind], name) else 0)
    if scores['bid'] >= 4 and _has(('exclusions', 'inclusions', 'scope of work', 'overhead', 'profit', 'we propose',
                                    'qualifications', 'this proposal'), top):
        scores['bid'] += 2
    if _has(('amount due', 'balance due', 'remit to', 'invoice date', 'invoice number', 'invoice #', 'invoice no'), top):
        scores['invoice'] += 3
    if _has(('valid through', 'valid until', 'quote valid', 'quotation'), top):
        scores['quote'] += 2
    kind = max(scores, key=lambda k: (scores[k], k == 'bid'))
    if scores[kind] < 3:
        return 'unknown', []
    return kind, found[kind][:6]


# ── trades ────────────────────────────────────────────────────────────────────────────────────────────────────────
# (trade id, weight, pattern). Weight 3: says the trade by itself; 2: strong; 1: a hint.
_LEX = [
    ('drywall', 3, r'gypsum board|gwb|gyp\.? ?b(?:oar)?d|drywall|sheetrock|shaft ?liner|type x|densglass|dens glass|cement board|durock'),
    ('drywall', 3, r'metal stud|mtl\.? stud|steel stud|stud track|deflection track|hat channel|furring channel|resilient channel|corner ?bead|j[- ]bead|l[- ]bead|control joint|tape (?:and|&) (?:finish|float)|\btrk\b|partition type|\bpartitions?\b|\bcrc\b|cold[- ]rolled channel|self[- ]drill|drywall screw|paper tape|mesh tape|\bap compound|all[- ]purpose compound|cement bd|glass mat|joint compound|level [45] finish|\bl[45]\b'),
    ('drywall', 2, r'\b\d{1,2} ?ga\b.*\b(?:stud|track)|\b(?:stud|track)\b.*\b\d{1,2} ?ga\b|\bframing\b|\bstuds?\b|\btrack\b|\bmud\b|\bhanging\b|\bhang\b|\btaping\b|\bbead\b|\bsoffit framing'),
    ('acoustical ceiling', 3, r'\bact\b|acoustical|acoustic (?:ceiling|tile)|ceiling tile|ceiling grid|lay[- ]in|t[- ]?bar|main tee|cross tee|wall angle|hanger wire|suspension system|\bacp\b'),
    ('flooring', 3, r'\blvt\b|\blvp\b|\bvct\b|luxury vinyl|vinyl composition|carpet|broadloom|sheet vinyl|rubber (?:base|tile|floor)|vinyl base|cove base|wall base|ceramic tile|porcelain|quarry tile|floor tile|terrazzo|epoxy floor|resilient|stair nosing|entry mat|matting|walk[- ]off|transition strip|reducer|thinset|floor prep|self[- ]level|underlayment pad|carpet pad|hardwood floor|laminate floor|polished concrete'),
    ('flooring', 1, r'\bgrout\b|\btile\b|\bflooring\b|\bfloor\b'),
    ('flooring', 3, r'\bporc(?:elain)?\b|\bmarble\b|\btravertine\b|\bmosaic\b|\bslate tile|\bstone tile|\bcer(?:amic)?\b|'
                    r'\blht\b|large (?:and )?heavy tile|crack isolation|anti-?fracture|tile (?:leveling|spacer|edge|trim)|'
                    r'\bschluter|uncoupling membrane|\bmod(?:ified)? thinset|\bgrout sealer|stone sealer'),
    ('paint', 3, r'\bpaint|primer|\bprime\b|latex|eggshell|semi[- ]gloss|satin finish|flat finish|epoxy coating|\bstain\b|varnish|flat white|ceiling flat|\bcoats?\b|\bptg\b|caulk (?:and|&) paint|\bsw \d|block filler'),
    ('wall covering', 3, r'wall ?cover|\bvwc\b|wallpaper|vinyl wall|fabric wrapped|wall fabric'),
    ('doors', 3, r'hollow metal|\bhm\b|\bhmf?\b|door|\bdrs?\b|frame|hinge|lockset|lock set|mortise lock|cylindrical lock|deadbolt|exit device|panic|closer|kick ?plate|push plate|\bpull\b|threshold|weather ?strip|gasket|astragal|flush bolt|door stop|wall stop|floor stop|silencer|coordinator|lever|\bhdwr\b|hardware|key(?:ing)?\b|\bic core|cylinder|overhead door|coiling|roll[- ]up|access door|auto(?:matic)? operator'),
    # a frame by its code (FR-WD-SPLIT) or its type (split, knock down, welded, a door's frame): doors (live test
    # 2026-12-15: FR-WD-SPLIT said no trade and took a flooring file's, and "wood split frame" lost Doors as framing)
    ('doors', 5, r'^fr[- ](?=[a-z0-9])|split (?:jamb )?frames?\b|(?:kd|knock ?down|welded|split|hm|hollow metal|wd|door) frames?\b|'
                 r'frames?,? (?:hm|hollow metal|wood|wd|kd|knock ?down|welded|split)\b|\bframes?\b[^,]*\b(?:kd|knock ?down|welded|split jamb)\b'),
    ('windows', 3, r'\bwindows?\b|vinyl window|window unit|double hung|casement|sliding window'),
    # a window by its code (WN-AL-3040, WIN-1): an HVAC file's window took the file's trade (live test 2026-12-15)
    ('windows', 5, r'^(?:wn|win|wdw)[- ](?=[a-z0-9])'),
    ('glazing', 3, r'storefront|curtain ?wall|\bigu\b|insulated glass|low[- ]e|tempered|laminated glass|\bglass\b|glazing|mirror'),
    ('casework', 3, r'casework|millwork|cabinet|countertop|counter top|plam|plastic laminate|solid surface|quartz top|vanity top'),
    ('wood base', 2, r'wood base|baseboard|crown mold|chair rail|casing|finish carpentry|wood trim'),
    ('carpentry', 3, r'\b2x\d{1,2}\b|\b4x4\b|\b6x6\b|lumber|\bspf\b|\bdf\b|douglas fir|hem[- ]fir|\bsyp\b|plywood|\bcdx\b|\bosb\b|sheathing|advantech|\blvl\b|\bpsl\b|glulam|i[- ]joist|\btji\b|truss|blocking|nailer|sill plate|top plate|rafter|joist|header|\bmbf\b|board feet|pressure treated|\bptd?\b lumber|\bkd\b|stud grade|\bnails?\b|\b\d{1,2}d (?:common|sinker|box)|framing (?:nail|connector)|hurricane tie|joist hanger'),
    ('roofing', 3, r'roof(?!top)|shingle|modified bitumen|mod bit|\btpo\b|\bepdm\b|built[- ]up|standing seam|r[- ]panel|coping|gravel stop|edge metal|gutter|downspout|scupper|ice (?:and|&) water|underlayment|\bfelt\b|ridge vent|drip edge'),
    ('insulation', 3, r'insulation|\bbatt|\br-?\d{2}\b|mineral wool|rock ?wool|spray foam|polyiso|\bxps\b|\beps\b|rigid insul|sound attenuation|\bsafb\b'),
    ('waterproofing', 3, r'\bslnt\b|fld appl|\bwp memb|\bprot bd|term bar|drainage comp|backer rod|bond breaker|'
                         r'air barrier|\bsa flash|'
                         r'waterproof|dampproof|sealant|caulk|backer rod|firestop|fire stop|intumescent|air barrier|vapor (?:barrier|retarder)|house ?wrap|\bwrb\b|bentonite|expansion joint|joint sealant'),
    ('siding', 3, r'siding|fiber cement|hardi|soffit panel|fascia|lap board|vinyl soffit|metal wall panel|\bacm\b|\bmcm\b'),
    ('concrete', 3, r'concrete|\bconc\b|ready[- ]?mix|\b\d{4} ?psi\b|slab on grade|\bsog\b|footing|\bftg\b|foundation|grade beam|pier|rebar|reinforc|#[3-9] bar|grade 60|welded wire|\bwwf\b|\bwwm\b|dowel|formwork|\bforms?\b|form ply|sonotube|curing|vapor barrier under slab|anchor bolt|shotcrete|precast|tilt[- ]up|pump(?:ing)? truck|concrete pump|finish(?:ing)? slab|broom finish|trowel'),
    ('masonry', 3, r'\bcmu\b|masonry|\bblock\b|brick|mortar|\bgrout(?:ing)? (?:cells|cmu|block)|coarse grout|grout, coarse|masonry grout|bond beam|lintel block|joint reinforc|ladder wire|truss wire|veneer tie|cast stone|stone veneer|\b8x8x16\b|\b12x8x16\b|split[- ]face'),
    ('structural steel', 3, r'structural steel|wide flange|\bw\d{1,2}x\d{2,3}\b|\bhss\b|tube steel|steel (?:beam|column|joist|deck)|bar joist|metal deck|roof deck|base plate|embed plate|shelf angle|misc(?:ellaneous)? (?:metal|iron|steel)|handrail|guardrail|railing|steel stair|bollard|grating'),
    ('electrical', 3, r'\bemt\b|\bimc\b|\brmc\b|rigid conduit|conduit|\bflex\b|\bfmc\b|liquid ?tight|\bmc cable|\bmc\b|\bac cable|romex|\bnm-?b\b|\bthhn\b|\bthwn\b|\bxhhw\b|\bawg\b|\b1[0-4]/[234]\b|junction box|1900 box|wall ?plate|device plate|j[- ]?box|pull box|handy box|device box|outlet box|\b4 ?(?:in|") ?sq|cover plate|receptacle|\brecpt?\b|duplex|\bgfci?\b|switch|dimmer|occupancy sensor|photocell|panelboard|\bpanel\b|switchboard|transformer|\bxfmr\b|disconnect|breaker|\bats\b|generator|luminaire|light fixture|troffer|\bled\b|downlight|high bay|exit sign|emergency light|wallpack|lighting|cable tray|wiremold|raceway|unistrut|strut|ground rod|grounding|\bwire\b|connector|coupling|locknut|bushing|lb fitting|conduit body|electrical'),
    ('low voltage', 3, r'\bcat ?6a?\b|\bcat ?5e\b|data (?:cable|outlet|drop)|patch (?:panel|cord)|\brj45\b|fiber optic|\bwap\b|access point|cctv|camera|\bnvr\b|access control|card reader|door contact|request to exit|electric strike|mag ?lock|intercom|paging|speaker|audio visual|projector|j[- ]hook|ladder rack'),
    ('fire alarm', 3, r'fire alarm|\bfacp\b|smoke detector|heat detector|pull station|horn ?strobe|\bstrobe\b|notification appliance|duct detector|monitor module|control module'),
    ('fire sprinkler', 3, r'sprinkler|pendent|upright head|sidewall head|concealed head|\besfr\b|standpipe|\bfdc\b|fire department connection|fire pump|jockey pump|flow switch|tamper switch|dry pipe|preaction|deluge|grooved coupling|fire line|sch(?:edule)? 10 black'),
    ('plumbing', 3, r'plumb|\bdwv\b|\babs\b|cast iron|no[- ]hub|hubless|soil pipe|sanitary|\bvent\b|copper (?:pipe|tube)|type [lmk] copper|\btype [lmk]\b|press ?fit|\bcpvc\b|\bpex\b|manifold|domestic water|water heater|tankless|expansion tank|\bprv\b|backflow|\brpz\b|ball valve|gate valve|check valve|water closet|toilet|lavatory|\blav\b|\bsinks?\b|urinal|elbow|wrought|sweat|\bfittings?\b|\btubing\b|floor drain|roof drain|cleanout|hose bibb|wall hydrant|shower|\btub\b|faucet|flush valve|carrier|p[- ]trap|interceptor|sump pump|ejector|gas pipe|black iron|mixing valve|eyewash|\bpvc\b.*(?:dwv|pipe|sch)'),
    ('mechanical', 3, r'hvac|\brtu\b|rooftop unit|\bahu\b|air handler|\bfcu\b|fan coil|\bvav\b|diffuser|grille|register|louver|damper|\bduct|ductwork|spiral|sheet metal|exhaust fan|inline fan|chiller|boiler|cooling tower|\bmbh\b|condensing unit|mini[- ]?split|ductless|\bvrf\b|heat pump|furnace|unit heater|fin tube|\bddc\b|thermostat|test (?:and|&) balance|refrigerant|line set|condensate|\berv\b|\bhrv\b|kitchen hood|reheat|test,? adjust|balanc|commissioning|start[- ]?up|hydronic|make[- ]up air|\bdoas\b|\btons?\b.*(?:unit|ac|cool)|mechanical'),
    ('sitework', 3, r'excavat|backfill|\bfill\b|structural fill|subgrade|subbase|base course|aggregate base|crushed (?:stone|aggregate)|#57|gravel|clearing|grubbing|topsoil|grading|fine grade|haul|dewater|manhole|shoring|trench|erosion|silt fence|inlet protection|rip ?rap|geotextile|geogrid|asphalt|paving|\bhma\b|hot mix|bituminous|milling|overlay|tack coat|curb|gutter pan|sidewalk|ada ramp|truncated dome|detectable warning|striping|pavement mark|wheel stop|chain link|\bfence|retaining wall|water main|ductile iron|\bc900\b|\bsdr\b|hdpe|hydrant|manhole|storm (?:sewer|drain|pipe)|sanitary sewer|\brcp\b|catch basin|culvert|headwall|duct bank|handhole|\bbcy\b|\blcy\b'),
    ('landscaping', 3, r'landscap|\bsod\b|hydroseed|\bseed\b|mulch|\btrees?\b|shrub|planting|irrigation|drip line'),
    ('specialties', 3, r'toilet partition|toilet accessor|grab bar|paper towel|soap dispenser|toilet paper|tissue dispenser|napkin|coat hook|signage|\bsign\b|plaque|locker|fire extinguisher|\bfec?\b|corner guard|wall protection|crash rail|flagpole|mailbox|markerboard|whiteboard|tackboard|bulletin board|operable partition|knox box|visual display'),
    ('general', 3, r'scissor lift|boom lift|\blift rental|dumpster|permit|allowance|\blaborer\b|clean ?up|temporary|temp (?:power|toilet|fence)|mobilization|supervision|superintendent|project manager|general conditions|\bfreight\b|delivery|equipment rental'),
    ('conveying', 3, r'elevator|escalator|wheelchair lift|platform lift|dumbwaiter|hoistway|cab interior'),
    ('equipment', 3, r'food ?service|walk[- ]in cooler|walk[- ]in freezer|reach[- ]in|range hood|dishwasher|refrigerator|ice machine|'
                     r'kitchen equipment|appliance|loading dock|dock leveler|basketball|backstop|lab(?:oratory)? equipment'),
    ('furnishings', 3, r'roller shade|window shade|blinds?\b|window treatment|entrance mat|walk[- ]off mat|furniture|'
                       r'site furnishing|bike rack|bench(?:es)?\b'),
    # specific phrases that settle a word several trades share ("pull", "elbow", "pipe", "coil", "drain")
    ('electrical', 5, r'pull box|junction box|wire pull|pull(?:ing)? (?:in|wire|string|line)|\bthhn\b|\bthwn\b|panelboard|breaker|'
                      r'receptacle|disconnect switch|light fixture|troffer|wire nut'),
    ('mechanical', 5, r'duct(?:work)? (?:elbow|fitting|tee|transition|reducer)|(?:hot water|chilled water|heating|cooling|reheat) coil|'
                      r'\bvav\b|air handler|fan coil|unit heater|condensing unit|refrigerant|thermostats?\b'),
    # resilient stair finishes (QA re-check 2026-12-15: "Stair tread rubber" read no trade and was left to a model)
    ('flooring', 5, r'stair (?:treads?|nosings?|risers?)\b|(?:rubber|vinyl|resilient) (?:stair )?(?:treads?|nosings?|risers?)\b|'
                    r'treads? (?:rubber|vinyl)\b|tread (?:and|&) riser'),
    ('plumbing', 5, r'roof drain|floor drain|area drain|trench drain|gas (?:valve|cock|pipe|piping|meter)|black (?:iron|steel) pipe|'
                    r'galvanized (?:steel )?pipe|pipe hanger|split ring|clevis hanger|water closet|lavatory|urinal|mop sink|'
                    r'backflow|water heater|\bp[- ]?trap\b|cleanout'),
    ('fire sprinkler', 6, r'sprinkler|\bfdc\b|standpipe'),
    ('fire sprinkler', 5, r'flow switch|tamper switch|grooved (?:coupling|tee|elbow|90|45|cap|reducer|valve|check|butterfly)|\bos ?& ?y\b|'
                          r'test (?:&|and) drain|thread-?o-?let|flex(?:ible)? (?:sprinkler )?drop|sch(?:edule)? ?10\b|\bsprig|'
                          r'alarm (?:check )?valve|riser check|inspector.?s test|dry valve|fire (?:line|service) (?:valve|main)'),
    ('plumbing', 5, r'(?:pipe )?thread sealant|pipe dope|teflon tape|ptfe tape|thread tape'),
    ('drywall', 4, r'\bgypsum\b|\bgyp\b'),
    ('carpentry', 4, r'\bcarpenters?\b|rough carpentry'),
    ('sitework', 4, r'unsuitable|rock excavation|\bsoil\b|\btrench\b'),
    ('special construction', 3, r'pre[- ]engineered (?:metal )?building|metal building system|steel building'),
    ('demolition', 3, r'\bdemo\b|demolition|remove existing|removal of|haul off debris|dumpster|saw ?cut'),
]
_LEX_RE = [(trade, weight, re.compile(r'(?<![a-z0-9])(?:' + pattern + r')', re.I)) for trade, weight, pattern in _LEX]
# unit hints (weight 1)
_UNIT_HINT = {'cy': ('concrete', 'sitework'), 'sq': ('roofing',), 'mbf': ('carpentry',), 'bf': ('carpentry',),
              'sy': ('flooring', 'sitework'), 'ton': ('sitework', 'mechanical')}
# context corrections: word -> (only when this also appears, else this trade instead)
_SHEET_ALIASES = {t.id: (t.id, t.label.lower(), *t.aliases) for t in trade_catalog.TRADES if not t.legacy}


@lru_cache(maxsize=20000)
def _trade_scores(text, unit='') -> tuple:
    return tuple(_trade_scores_raw(text, unit).items())


def trade_scores(text, unit='') -> dict:
    return dict(_trade_scores(str(text or ''), str(unit or '')))


def _trade_scores_raw(text, unit='') -> dict:
    t = str(text or '').lower()
    scores = {}
    for trade, weight, rx in _LEX_RE:
        hits = len(rx.findall(t))
        if hits:
            scores[trade] = scores.get(trade, 0) + weight * min(hits, 3)
    for trade in _UNIT_HINT.get(str(unit or '').lower(), ()):
        if trade in scores:
            scores[trade] += 1
    # context: a "stud" with gauge is drywall framing, a "2x4 stud" is carpentry; "2x4" with LED/troffer is electrical
    if 'carpentry' in scores and 'electrical' in scores and re.search(r'\b(led|troffer|fixture|luminaire)\b', t):
        scores.pop('carpentry')
    if 'acoustical ceiling' in scores and 'electrical' in scores and re.search(r'\b(led|troffer|fixture|luminaire)\b', t):
        scores.pop('acoustical ceiling')
    if 'doors' in scores and re.search(r'\b(frame|framing)\b', t) and not re.search(r'\b(door|hm|hollow metal|dr|knock ?down|kd|welded|split)\b|^fr\b', t):
        scores.pop('doors')
    if 'electrical' in scores and re.search(r'acoustic|fabric wrapped|wall panel|slat|ceiling panel|\bfelt\b|fiberglass panel|'
                                            r'tackable|wood panel|panel adhesive|z-?clip', t) and not re.search(r'panelboard|breaker|\bvolt|\bamp', t):
        scores.pop('electrical')                     # an acoustical or wood wall panel, not an electrical panel
        scores['acoustical ceiling'] = scores.get('acoustical ceiling', 0) + 3
    if 'flooring' in scores and re.search(r'\bstair\b|\btreads?\b', t) and re.search(r'\b(oak|pine|poplar|maple|wood|stringer)\b', t) \
            and not re.search(r'rubber|vinyl|resilient|\blvt\b|carpet', t):
        scores.pop('flooring')                       # an oak stair tread is carpentry
        scores['carpentry'] = scores.get('carpentry', 0) + 5
    # a door or a window with a louver or a transfer grille is a door or a window (live test 2026-12-15: they tied with
    # Mechanical, were left open and listed under Mechanical / HVAC); an access door in a duct stays a tie
    for opening, word in (('doors', r'\bdoors?\b'), ('windows', r'\bwindows?\b')):
        if opening in scores and 'mechanical' in scores and re.search(word, t) \
                and not re.search(r'\bduct|diffuser|damper|air handler|\bahu\b|\brtu\b', t):
            scores[opening] = max(scores[opening], scores['mechanical']) + 3
    if 'electrical' in scores and 'mechanical' in scores and re.search(r'\bduct', t):
        scores.pop('electrical')
    if 'acoustical ceiling' in scores and 'mechanical' in scores and re.search(r'\b(diffuser|grille|register)', t):
        scores.pop('acoustical ceiling')
    if 'carpentry' in scores and re.search(r'welded wire|\bwwf\b|wire mesh', t):
        scores.pop('carpentry')
    if 'roofing' in scores and 'sitework' in scores and re.search(r'\bcurb\b', t):
        scores.pop('roofing')
    if 'roofing' in scores and re.search(r'\bapron\b|valley gutter|\bpv.?m.?t\b|pavement|\bconc\b|concrete', t):
        scores.pop('roofing')                        # a concrete apron and valley gutter is paving, not a roof gutter
        scores['sitework'] = scores.get('sitework', 0) + 3
    if 'paint' in scores and re.search(r'asphalt|bituminous|tack coat|prime coat', t):
        scores.pop('paint')                          # an asphalt prime coat is paving
        scores['sitework'] = scores.get('sitework', 0) + 3
    if 'sitework' in scores and 'concrete' in scores and re.search(r'manhole|catch basin|culvert', t):
        scores['sitework'] += 3
    if 'paint' in scores and len(scores) > 1 and re.search(r'^\s*(paint|prime|stain)\b', t):
        scores['paint'] += 8
    if 'plumbing' in scores and 'electrical' in scores and re.search(r'\b(pvc conduit|conduit)\b', t):
        scores.pop('plumbing')
    if 'mechanical' in scores and 'plumbing' in scores and re.search(r'\b(water|plumb|dwv|sanitary|lav|sink|toilet)\b', t):
        scores['plumbing'] += 2
    if 'concrete' in scores and 'masonry' in scores and re.search(r'\b(cmu|block|brick|mortar)\b', t):
        scores['masonry'] += 3
    if 'flooring' in scores and 'concrete' in scores and re.search(r'\b(polished|sealed|epoxy floor)\b', t):
        scores['flooring'] += 2
    if 'sitework' in scores and 'concrete' in scores and re.search(r'\b(curb|sidewalk|paving|asphalt)\b', t):
        scores['sitework'] += 2
    return scores


_LABEL_RE = [(trade, re.compile(r'(?<![a-z0-9])(' + '|'.join(sorted((re.escape(re.sub(r'[^a-z0-9 ]+', ' ', n).strip())
                                                                       for n in names if re.sub(r'[^a-z0-9 ]+', ' ', n).strip()),
                                                                      key=len, reverse=True)) + r')(?![a-z0-9])'))
             for trade, names in _SHEET_ALIASES.items()]


@lru_cache(maxsize=4096)
def trade_from_label(text) -> str:
    """A sheet, section or file name that names a trade ("Doors-HW", "PAINT", "Div 09 Finishes - Flooring")."""
    t = re.sub(r'[^a-z0-9 ]+', ' ', str(text or '').lower())
    best, length = '', 0
    for trade, rx in _LABEL_RE:
        for m in rx.finditer(t):
            if len(m.group(1)) > length:
                best, length = trade, len(m.group(1))
    if best:
        return best
    scores = trade_scores(text)
    if scores:
        top = max(scores, key=scores.get)
        if scores[top] >= 3:
            return top
    return ''


def trade_for(name, unit='', *, section='', sheet='', fallback='') -> str:
    """The trade of one item: its own words first, then its section heading, the sheet's name and the file's trade."""
    scores = trade_scores(name, unit)
    if scores:
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        top, value = ranked[0]
        if len(ranked) == 1 or value > ranked[1][1]:
            return top
        for hint in (section, sheet):
            hinted = trade_from_label(hint)
            if hinted in (t for t, v in ranked if v == value):
                return hinted
        return top
    for hint in (section, sheet):
        hinted = trade_from_label(hint)
        if hinted:
            return hinted
    return fallback


_OPENING_WORD = (('windows', re.compile(r'\bwindows?\b|^(?:wn|win|wdw)[- ](?=[a-z0-9])', re.I)),
                 ('doors', re.compile(r'\bdoors?\b|^(?:dr|fr)[- ](?=[a-z0-9])', re.I)))
_HVAC_PART = re.compile(r'\bduct|diffuser|damper|air handler|\bahu\b|\brtu\b|\ba/?c\b|air condition|\bbtu|\bfan\b|'
                        r'heat pump|access door|\bunit heater', re.I)


def opening_of(name) -> str:
    """'windows' or 'doors' when a line names a window or a door by its own word or code ("Aluminum window 3040 fixed",
    "WN-AL-3040", "Door with louver"), and is not an HVAC part ("Window AC unit", "Access door for duct"); else ''.
    The word settles the trade whatever company dropped the file (retest 11: an HVAC company's windows were filed
    under Mechanical / HVAC, the word "window" being too weak to leave the company's own trade)."""
    t = str(name or '').strip()
    if not t or _HVAC_PART.search(t):
        return ''
    for trade, rx in _OPENING_WORD:
        if rx.search(t):
            return trade
    return ''


def trade_label(trade_id) -> str:
    return trade_catalog.label_for(trade_id) if trade_id else 'Other'
