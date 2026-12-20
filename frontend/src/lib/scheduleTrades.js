// Schedules by trade: which trade (and sub-trade) each schedule the plan index read belongs to, the person's own
// trades (the project's bid trades, else the company's "Trades you bid" from Settings / onboarding) as the default
// filter, and the facet list the Schedules panel's trade dropdown shows. Node-tested (scripts/test_schedule_trades.mjs).
//
// A schedule can belong to several trades: a room finish schedule is flooring (FLOOR, BASE), paint (WALLS) and
// ceilings (CEILING) at once, and a mechanical equipment schedule with MCA/MOCP columns is also the electrician's
// equipment connections. A schedule nothing recognises lands in "Other schedules" — never dropped — so a filter can
// always get back to every table. Reading is from the printed title first, then the column names, then the sheet's
// discipline letter (M-, P-, E-, FP-, S-...); none of it changes a table.
import { vocabularyTrades } from "./scheduleVocabulary.js";
import { tableTitleText } from "./scheduleBrowse.js";
import { scheduleFeatures } from "./scheduleTradeFeatures.js";
import { MODEL } from "./scheduleTradesModel.js";
import { tx } from "../i18n/index.js";

const norm = (s) => String(s ?? "").toUpperCase().replace(/[_]+/g, " ").replace(/\s+/g, " ").trim();

// The taxonomy. `aliases` are what a person types for the trade in Settings (trades_in_scope) or picks in onboarding
// (CompanySetup TRADES values); a sub's aliases select only that sub ("door hardware", "lighting").
export const TRADES = [
  { id: "flooring", label: tx("Flooring"), aliases: ["flooring", "floor", "floors", "floor covering", "carpet", "resilient", "resilient flooring", "tile", "ceramic tile", "lvt", "vct", "terrazzo", "epoxy flooring"],
    subs: [{ id: "finishes", label: tx("Floor finishes") }, { id: "base", label: tx("Base"), aliases: ["base", "rubber base", "wall base"] }] },
  { id: "paint", label: tx("Paint"), aliases: ["paint", "painting", "painter", "coatings", "wall finishes"],
    subs: [{ id: "finishes", label: tx("Wall & paint finishes") }] },
  { id: "wallcovering", label: tx("Wall covering"), aliases: ["wall covering", "wallcovering", "wallpaper", "vinyl wall covering"],
    subs: [{ id: "finishes", label: tx("Wall covering") }] },
  { id: "ceilings", label: tx("Ceilings"), aliases: ["acoustical ceiling", "acoustical ceilings", "ceiling", "ceilings", "act", "acoustical"],
    subs: [{ id: "finishes", label: tx("Ceiling finishes") }] },
  { id: "drywall", label: tx("Drywall & framing"), aliases: ["drywall", "gypsum board", "framing", "metal framing", "metal studs", "partitions", "interior framing"],
    subs: [{ id: "partitions", label: tx("Partition & wall types") }] },
  { id: "doors", label: tx("Doors & windows"), aliases: ["doors and windows", "doors & windows", "doors", "door", "windows", "openings", "hollow metal", "doors frames hardware", "glazing", "storefront"],
    subs: [{ id: "doors", label: tx("Doors & frames"), aliases: ["hollow metal", "wood doors", "doors only"] },
      { id: "hardware", label: tx("Door hardware"), aliases: ["door hardware", "hardware", "finish hardware"] },
      { id: "windows", label: tx("Windows & glazing"), aliases: ["glazing", "storefront", "curtain wall", "windows only"] }] },
  { id: "casework", label: tx("Casework & millwork"), aliases: ["casework", "millwork", "cabinets", "countertops", "architectural woodwork"],
    subs: [{ id: "casework", label: tx("Casework & millwork") }] },
  { id: "carpentry", label: tx("Finish carpentry"), aliases: ["wood base", "finish carpentry", "trim", "carpentry", "decking"],
    subs: [{ id: "trim", label: tx("Trim & wood base") }] },
  { id: "specialties", label: tx("Specialties"), aliases: ["specialties", "division 10"],
    subs: [{ id: "toilet", label: tx("Toilet partitions & accessories"), aliases: ["toilet partitions", "toilet accessories", "bath accessories"] },
      { id: "signage", label: tx("Signage"), aliases: ["signage", "signs"] },
      { id: "display", label: tx("Visual display boards"), aliases: ["visual display boards", "markerboards", "whiteboards", "tackboards"] },
      { id: "protection", label: tx("Wall protection & panels"), aliases: ["wall protection", "wall panels", "corner guards"] },
      { id: "lockers", label: tx("Lockers & storage"), aliases: ["lockers"] },
      { id: "fire-ext", label: tx("Fire extinguishers & cabinets"), aliases: ["fire extinguishers"] },
      { id: "furnishings", label: tx("Window treatments & furnishings"), aliases: ["window treatments", "window treatment", "blinds", "shades", "furnishings", "furniture"] },
      { id: "equipment", label: tx("Equipment & appliances"), aliases: ["food service", "kitchen equipment", "appliances", "equipment"] }] },
  { id: "mechanical", label: tx("Mechanical (HVAC)"), aliases: ["mechanical", "hvac", "sheet metal", "ductwork", "mechanical piping", "hydronics"],
    subs: [{ id: "air-handling", label: tx("Air handling & packaged units") },
      { id: "fans", label: tx("Fans") },
      { id: "air-distribution", label: tx("Air devices & dampers"), aliases: ["air distribution", "diffusers", "grilles"] },
      { id: "terminal", label: tx("VAV & terminal units") },
      { id: "plant", label: tx("Heating & cooling plant") },
      { id: "pumps", label: tx("Pumps & hydronics") },
      { id: "controls", label: tx("Controls"), aliases: ["controls", "temperature controls", "bas"] },
      { id: "other", label: tx("Other mechanical") }] },
  { id: "plumbing", label: tx("Plumbing"), aliases: ["plumbing", "plumber", "plumbing fixtures", "medical gas", "process piping"],
    subs: [{ id: "fixtures", label: tx("Plumbing fixtures") },
      { id: "equipment", label: tx("Water heaters & plumbing equipment") },
      { id: "drains", label: tx("Drains & specialties") },
      { id: "piping", label: tx("Piping, gas & valves") },
      { id: "other", label: tx("Other plumbing") }] },
  { id: "electrical", label: tx("Electrical"), aliases: ["electrical", "electrician", "electric", "power"],
    subs: [{ id: "lighting", label: tx("Lighting fixtures"), aliases: ["lighting", "light fixtures", "luminaires"] },
      { id: "lighting-controls", label: tx("Lighting controls") },
      { id: "distribution", label: tx("Panels & distribution"), aliases: ["power distribution", "switchgear"] },
      { id: "devices", label: tx("Devices") },
      { id: "connections", label: tx("Equipment connections") },
      { id: "low-voltage", label: tx("Low voltage & fire alarm"), aliases: ["low voltage", "data", "telecom", "telecommunications", "fire alarm", "security", "audio visual", "av"] },
      { id: "other", label: tx("Other electrical") }] },
  { id: "fire", label: tx("Fire protection"), aliases: ["fire protection", "fire sprinkler", "fire sprinklers", "sprinkler", "sprinklers", "fire suppression"],
    subs: [{ id: "sprinklers", label: tx("Sprinklers & fire protection") }] },
  { id: "structural", label: tx("Structural"), aliases: ["structural", "concrete", "steel", "structural steel", "rebar", "masonry", "foundations", "framing lumber", "wood framing"],
    subs: [{ id: "foundations", label: tx("Foundations & footings"), aliases: ["foundations"] },
      { id: "members", label: tx("Beams, columns, joists & lintels"), aliases: ["structural steel", "steel"] },
      { id: "concrete", label: tx("Concrete & reinforcing"), aliases: ["concrete", "rebar"] },
      { id: "masonry", label: tx("Masonry"), aliases: ["masonry", "cmu"] },
      { id: "other", label: tx("Other structural") }] },
  { id: "site", label: tx("Site & landscape"), aliases: ["civil", "site", "sitework", "landscape", "landscaping", "irrigation", "paving", "utilities"],
    subs: [{ id: "landscape", label: tx("Planting & irrigation"), aliases: ["landscape", "landscaping", "irrigation"] },
      { id: "civil", label: tx("Civil & utilities"), aliases: ["civil", "paving", "utilities", "storm"] }] },
  { id: "general", label: tx("General"), aliases: [],
    subs: [{ id: "rooms", label: tx("Rooms & areas") }, { id: "reference", label: tx("Indexes, legends & notes") }] },
  { id: "other", label: tx("Other schedules"), aliases: [], subs: [{ id: "unclassified", label: tx("Not recognised") }] },
];

const TRADE = new Map(TRADES.map((t) => [t.id, t]));
const key = (trade, sub) => `${trade}:${sub}`;
export const ALL_KEYS = TRADES.flatMap((t) => t.subs.map((s) => key(t.id, s.id)));

/** "flooring:base" → { trade, sub, tradeLabel, subLabel } (keyword facets "kw:<word>" too). */
export function categoryOf(k) {
  const [trade, sub] = String(k || "").split(":");
  if (trade === "kw") return { trade: k, sub, tradeLabel: sub, subLabel: sub };
  const t = TRADE.get(trade), s = t?.subs.find((x) => x.id === sub);
  return { trade, sub, tradeLabel: t?.label || trade, subLabel: s?.label || sub };
}

// ── the sheet's discipline letter ("M-101", "E2.1", "FP-101", "607-M-402", "1.M-203") ──────────────────────────
const DISCIPLINE = [
  [/^FP|^FS|^FX|^FD|^SP$|^F$/, "fire"], [/^FA$/, "electrical"],
  [/^(M|MH|MP|H|HV|SM)$/, "mechanical"], [/^(P|PL|PP)$/, "plumbing"], [/^(E|EL|EP|ES|SE|TN|TC|LV|LT)$/, "electrical"],
  [/^(S|SF|SD|SS)$/, "structural"], [/^(C|CS|CG|CU|L|LP|LI|LS)$/, "site"],
];
export function sheetDiscipline(label) {
  const m = norm(label).replace(/^\d{1,4}[-. ]?/, "").match(/^([A-Z]{1,3})(?=[-. ]?[A-Z]?\d)/);
  if (!m) return "";
  const exact = DISCIPLINE.find(([re]) => re.test(m[1]))?.[1];
  if (exact) return exact;
  // National CAD Standard sheet identifiers: the first letter is the discipline and the second a modifier (SB structural
  // basement/bridge, MD mechanical demolition, ED electrical demolition, PD plumbing demolition, CE/CL civil ...)
  if (m[1].length >= 2 && /^[MPESCF]$/.test(m[1][0]) && !/^(SP|FP|FS|FA|ES|EL|EP|SE|SS|SF|SD|SM|LP|LI|LS|CS|CG|CU)$/.test(m[1])) return DISCIPLINE.find(([re]) => re.test(m[1][0]))?.[1] || "";
  return "";
}

// ── title rules, most specific first. Each adds categories; a later rule only runs when nothing before matched,
// except the rules marked `also` (the electrical side of another trade's equipment). ───────────────────────────────
const REFERENCE_FIRST = /^INDEX\b|^SHEET SCHEDULE\b|\bINDEX (OF|TO)\b|\bINDEX\s*[-–:]|(DRAWING|SHEET|PLAN|DOCUMENT)( SET)? (INDEX|LIST)|\bINDEX$|LIST OF DRAWINGS|\bEGRESS\b|OCCUPANT LOAD|ABBREV|ACCESSIBILITY (DETAILS|REQUIREMENTS)|FAIR HOUSING|\bANSI\b|SPEC(IFICATION)? (ID|SECTION)S? LIST|TRAVEL DISTANCE|PATH OF (EGRESS )?TRAVEL|COMMON PATH|OCCUPANCY (CLASSIFICATION|SEPARATION)|CONSTRUCTION TYPE|\bCODE (ANALYSIS|SUMMARY|DATA|INFORMATION|INFO|REVIEW|COMPLIANCE|REQUIREMENTS|TABLES?)\b|^APPLICABLE CODES|PROJECT (SUMMARY|DATA|INFORMATION|INFO)\b|BUILDING (INFORMATION|DATA|SUMMARY)|(?:ROOM |SPACE )?PROGRAM (SCHEDULE|SUMMARY|AREAS?)/;
// Notes, keynotes, symbol legends, sequences of operation and code/site summaries are reference material: never a trade's
// schedule, whatever discipline word the title carries ("FIRE PROTECTION LEGEND", "STRUCTURAL GENERAL NOTES", "DOOR
// SCHEDULE NOTES"). A legend that IS a material or product list (FINISH, MATERIAL, COLOR, SIGNAGE, PLANT, WALL TYPE,
// FIXTURE, HARDWARE) is not caught here.
const NOTES_TITLE = /\bCOMMENTS$|(?:DOOR|ROOM FINISH|FINISH|WINDOW|HARDWARE|EQUIPMENT) (?:SCHEDULE )?REMARKS$|\bNOTES? (?:AND|&) (?:DRAWING|SHEET) (?:LIST|INDEX)$|^(?:GENERAL |SHEET |KEY |DEMOLITION |DEMO |CONSTRUCTION )?NOTES? ?[-–:]|SEQUENCES? OF OPERATIONS?|(?:^|\b)(?:GENERAL |SHEET |KEY ?|DEMOLITION |DEMO |CONSTRUCTION |FINISH |SCHEDULE |PLAN )?(?:KEY ?)?NOTES?(?: \(.*\))?(?: (?:CONT(?:INUED|'D)?\.?))?$|\bKEYNOTES?\b/;
// Reference that is never a trade's, whatever it names: a sequence of operation, parking and site data, zoning, accessibility summaries.
const REFERENCE_ONLY = /(?:IBC|IMC|IPC|IFC|IEBC|CBC|NFPA|ADA)\b.*\bTABLE(?!.*(?:CONCRETE|STEEL|MASONRY|SOIL|INSPECTION|FOUNDATION|FRAMING))|\bTABLE \d{3,4}\.\d(?!.*(?:CONCRETE|STEEL|MASONRY|SOIL|INSPECTION|FOUNDATION|FRAMING))|(?:PLUMBING|FIXTURE|OCCUPANT|EXIT|EGRESS) (?:COUNT|CALC(?:ULATIONS?)?)\b|ACCESSIBILITY (?:SCHEDULE|SUMMARY|CALC)|PARKING (?:SUMMARY|TABULATION|CALC)|SITE DATA|ZONING (?:DATA|SUMMARY)|\bGENERAL (?:REQUIREMENTS|INFORMATION)\b|FIRE RESISTANCE RATING|SCHEDULE OF ALTERNATES|^ALTERNATES?\b|BUILDING HEIGHTS AND AREAS|\(CHAPTER \d+\)|\bADA STANDARD|ADA .*DIAGRAMS?/;
const LEGEND_TITLE = /\bDESIGN (?:CRITERIA|DATA)\b|\bBUILDING CODES\b|\bLEGENDS?\b|\bABBREV[A-Z]*\b|\bSYMBOLS?\b|\b(?:ELECTRICAL|MECHANICAL|PLUMBING|FIRE|SITE|CIVIL|LIGHTING) KEY$|KEYED NOTES?/;
const PRODUCT_LEGEND = /\b(?:FOOTING|COLUMN|JOIST|BEAM|LINTEL|PIER|PILE|BASE PLATE)S? LEGEND$|LEGEND ?[-–:] ?(?:PARTITION|WALL|DOOR|WINDOW|CEILING|FINISH|MATERIAL|GLAZING|STOREFRONT|HARDWARE|FRAME)|PARTITION (?:TAGGING |TYPE )?(?:LEGEND|KEY)|(?:(?:DOORS?|WINDOWS?|PARTITION|CEILING|WALL|STOREFRONT|GLAZING|GLASS)(?: (?:SCHEDULE|TYPES?|ELEVATIONS?))? (?:LEGEND|KEY)(?: \(.*\))?$)|(?:FINISH|MATERIAL|COLOR|COLOUR|SIGN(?:AGE)?|PLANT(?:ING)?|WALL|PARTITION|DOORS?|WINDOWS?|FRAMES?|FIXTURE|HARDWARE|LUMINAIRE|PAINT|TILE|CARPET|CEILING|EQUIPMENT|CASEWORK|ACCESSORY|ACCESSORIES) (?:TYPES? )?(?:LEGEND|KEY)$/;
const TITLE_RULES = [
  // civil and survey tables first: "EROSION CONTROL", "ALIGNMENT DATA", "LAYOUT DATA" and quantity summaries are site work, whatever word they share with a trade
  [/EROSION|SEDIMENT|ALIGNMENT|LAYOUT DATA|BUILDING CORNER|SURVEY|(SUMMARY|ESTIMATE|TABULATION) OF QUANTITIES|ESTIMATED QUANTITIES|BID ITEM|CONTROL POINT|POINT OF INTEREST|BENCH ?MARK|COORDINATES?|CURVE TABLE|LINE TABLE/, ["site:civil"]],
  // a braced or shear wall's "PANEL" is wood structural sheathing, never an electrical panel nor a wall panel finish (live
  // 2026-12-14, a public ADU set: "BRACE WALL-WOOD STRUCTURAL PANEL (WSP)" was filed under Electrical)
  [/\bBRACED? WALLS?\b|WOOD STRUCTURAL PANEL|\bWSP\b|SHEAR ?WALL/, ["structural:members"]],
  [/ACCESSOR(Y|IES) (LEGEND|NOTES?|MOUNTING)|ACCESSORIES MOUNTING/, ["specialties:toilet"]],
  [/TOILET PARTITION|TOILET COMPARTMENT|TOILET (ROOM )?ACCESSOR|(BATH|WASH|REST|TOILET)( ?ROOM)? ACCESSOR|TOILET (AND|&) BATH|(?<!PLUMBING )(?<!PIPING )(?<!PIPE )\bACCESSOR(Y|IES) SCHEDULE/, ["specialties:toilet"]],
  [/(?<!EXIT )\bSIGN(AGE|S)?\b/, ["specialties:signage"]],
  [/MARKER ?BOARD|TACK ?BOARD|WHITE ?BOARD|CHALK ?BOARD|VISUAL DISPLAY/, ["specialties:display"]],
  [/CORNER GUARD|WALL PROTECTION|BUMPER|HANDRAIL SCHEDULE|WALL PANEL|METAL PANEL|\bFRP\b/, ["specialties:protection"]],
  [/\bLOCKERS?\b|SHELVING|STORAGE (UNIT|SYSTEM)/, ["specialties:lockers"]],
  [/FIRE EXTINGUISHER|\bFEC?\b SCHEDULE|\bF\.E\.C\./, ["specialties:fire-ext", "fire:sprinklers"]],
  [/MOUNTING (HEIGHTS?|LEGEND)|FOOD ?SERVICE|KITCHEN EQUIPMENT|(?<!NOTIFICATION )(?<!NOTIFICATION )APPLIANCES?(?! (CIRCUIT|CONTROL))|LAUNDRY EQUIPMENT|OWNER FURNISHED|\bOFCI\b|\bOFOI\b|FURNITURE|FF ?& ?E\b/, ["specialties:equipment"]],
  [/WINDOW TREATMENT|\bBLINDS?\b|\bSHADES?\b|DRAPER/, ["specialties:furnishings"]],   // Division 12 furnishings, not openings
  [/(DOOR )?HARDWARE|\bHDW\b|HARDWARE SET|KEYING/, ["doors:hardware"]],
  [/\bDOORS?\b|(?<!MOMENT )(?<!BRACED )(?<!STEEL )(?<!WOOD )(?<!STUD )(?<!LIGHT GAUGE )\bFRAMES?\b (TYPE|SCHEDULE|ELEVATION)|OPENING SCHEDULE|OVERHEAD DOOR|COILING/, ["doors:doors"]],
  [/WINDOW|GLAZING|STOREFRONT|CURTAIN ?WALL|\bGLASS\b|SKYLIGHT|MULLION/, ["doors:windows"]],
  [/LAB(ORATORY)? SERVICE|SERVICE FITTING|LAB(ORATORY)? FITTING/, ["plumbing:fixtures", "casework:casework"]],
  [/CASEWORK|MILLWORK|CABINET(?!.*HEATER)|COUNTER ?TOP|ARCHITECTURAL WOODWORK|FUME HOOD|BIOSAFETY|LAB(ORATORY)? (FURNITURE|BENCH|CASEWORK)/, ["casework:casework"]],
  [/WOOD BASE|FINISH CARPENTRY|(?<!FIXTURE )(?<!PLUMBING )\bTRIM\b SCHEDULE|WOOD TRIM/, ["carpentry:trim"]],
  [/PARTITION (TYPE|SCHEDULE|LEGEND|TAGGING)|^WALL (SCHEDULE|TYPES?)$|WALL (?:ASSEMBLY )?TYPE|WALL LEGEND|INTERIOR WALL|STUD (SCHEDULE|WALL)|GYPSUM|SHAFT ?WALL|RATED (WALL|ASSEMBL)|FURRING/, ["drywall:partitions"]],
  [/FLOOR TREATMENT/, ["flooring:finishes"]],
  [/WALL TREATMENT/, ["paint:finishes"]],
  [/WALL ?COVERING|WALLPAPER/, ["wallcovering:finishes"]],
  [/\bWALL (FINISH|MATERIAL)|WALL FINISHES/, ["paint:finishes", "wallcovering:finishes"]],
  [/\bPAINT|COATING|COL(OR|OUR) ?(SCHEDULE|LEGEND|KEY|LIST)/, ["paint:finishes"]],
  [/ACOUSTIC(AL)? (WALL |CEILING )?PANEL|CEILING(?! (SUPPLY|RETURN|EXHAUST|AIR|FANS?|DIFFUSERS?|LIGHT|LUMINAIRE|SPEAKER|PROJECTOR|MOUNT|GRILLE|REGISTER|RADIANT))|\bACT\b|ACOUSTICAL PANEL/, ["ceilings:finishes"]],
  [/FLOOR(ING)? (FINISH|PATTERN|TRANSITION|MATERIAL)|CARPET|RESILIENT|\bTILE\b|TERRAZZO|TRANSITION STRIP/, ["flooring:finishes"]],
  [/\bBASE (SCHEDULE|TYPE)|RUBBER BASE|WALL BASE/, ["flooring:base"]],
  // fire protection before plumbing/mechanical (a fire pump, a sprinkler head)
  [/FIRE ?STOP|(FIRE.?RESISTANT )?PENETRATIONS?|THROUGH.?PENETRATION|SPRINKLER|FIRE PROTECTION|STANDPIPE|FIRE PUMP|\bFDC\b|SUPPRESSION|CLEAN AGENT|FIRE SERVICE/, ["fire:sprinklers"]],
  [/FIRE ALARM|SMOKE DETECT|NOTIFICATION APPLIANCE/, ["electrical:low-voltage", "fire:sprinklers"]],   // fire alarm is the electrician's and the fire protection trade's,
  [/\bPEMB\b|METAL BUILDING|\bREACTIONS?\b|(LINE|POINT|SNOW|WIND|LATERAL|SEISMIC|DEAD|LIVE|UNIFORM|GRAVITY|FLOOR|ROOF) LOADS?\b|PRECAST|\bPLANKS?\b|HOLLOW.?CORE/, ["structural:members"]],
  // joints and cold-formed framing say CONTROL / FRAMING but are the structural engineer's
  [/CONTROL JOINT|EXPANSION JOINT|JOINT SCHEDULE/, ["structural:concrete"]],
  [/LIGHT.?GAU?GE|COLD.?FORMED|\bLGMF\b|METAL STUD (SCHEDULE|FRAMING)|STEEL STUD (SCHEDULE|FRAMING)/, ["structural:members"]],
  // medical gas outlets are plumbing, not electrical outlets
  [/MEDICAL GAS|\bMED GAS\b|NITROUS|OXYGEN OUTLET/, ["plumbing:equipment"]],
  [/CHEMICAL (POT )?FEED|POT FEEDER|SHOT FEEDER|WATER TREATMENT/, ["mechanical:pumps"]],
  [/WIRING|CONDUIT (AND|&) (WIRE|CONDUCTOR)|CONDUCTOR SCHEDULE|CABLE SCHEDULE|RACEWAY/, ["electrical:distribution"]],
  // electrical
  [/LIGHTING CONTROL|OCCUPANCY SENSOR|DIMMING|LIGHTING RELAY|DAYLIGHT/, ["electrical:lighting-controls"]],
  [/LIGHT(ING)? FIXTURE|LUMINAIRE|LIGHTING SCHEDULE|\bLIGHTING\b|\bLIGHT POLE|\bLAMPS?\b|EXIT SIGN/, ["electrical:lighting"]],
  [/PANEL ?BOARD|\bPANEL\b|SWITCHBOARD|SWITCHGEAR|TRANSFORMER|(?<!POT )(?<!CHEMICAL )FEEDER|(?<!AIR )(?<!WATER )DISTRIBUTION|BREAKER|DISCONNECT|\bMCC\b|MOTOR CONTROL CENTER|(?<!WATER )(?<!STEAM )(?<!HOT WATER )GENERATOR|TRANSFER SWITCH|\bATS\b|\bUPS\b|(?<!LINE )(?<!DEAD )(?<!LIVE )(?<!SNOW )(?<!WIND )(?<!OCCUPANCY )(?<!OCCUPANT )(?<!POINT )(?<!UNIFORM )(?<!GRAVITY )(?<!FLOOR )(?<!ROOF )(?<!LATERAL )(?<!SEISMIC )LOAD (CALC|SUMMARY|SCHEDULE)|ONE.?LINE(?! PIPE)|(ELECTRICAL|POWER) RISER|SERVICE ENTRANCE/, ["electrical:distribution"]],
  [/(EQUIPMENT|MECHANICAL|MOTOR|ELECTRICAL) CONNECTION|MOTOR SCHEDULE|POWER SCHEDULE|\bVFD\b|VARIABLE FREQUENCY|SURGE PROTECT/, ["electrical:connections"]],
  [/RECEPTACLE|WIRING DEVICE|(?<!AIR )(?<!DISTRIBUTION )(?<!TERMINAL )\bDEVICES?\b SCHEDULE|(?<!GAS )OUTLET SCHEDULE|FLOOR BOX|POKE.?THRU/, ["electrical:devices"]],
  [/(?<!ROOM |PROJECT |SITE |CODE |DESIGN |BUILDING |EQUIPMENT |PERFORMANCE |MOTOR |TEST |LOAD |AREA |WEATHER |SOIL |TECHNICAL |FAN |PUMP )\bDATA\b|TELECOM|COMMUNICATION|AUDIO|VIDEO|\bAV\b|SECURITY|ACCESS CONTROL|CCTV|CAMERA|NURSE CALL|INTERCOM|PAGING|LOW VOLTAGE|STRUCTURED CABLING|TECHNOLOGY|SOUND MASKING|PUBLIC ADDRESS|SPEAKER|MASS NOTIFICATION|CLOCK SYSTEM|\bWAPS?\b|WIRELESS/, ["electrical:low-voltage"]],
  // civil pipe and structure tables ("STORM STRUCTURE TABLE", "SANITARY SEWER PIPE SCHEDULE") are site work, not plumbing
  [/STORM (SEWER|DRAIN|PIPE|STRUCTURE|WATER)|SANITARY SEWER|SEWER (STRUCTURE|PIPE|TABLE|MAIN)|WATER MAIN|MANHOLE|CATCH BASIN|STRUCTURE (TABLE|SCHEDULE)|UTILITY (STRUCTURE|CROSSING)/, ["site:civil"]],
  // survey tables
  [/(AIR|EXHAUST|SUPPLY|VENTURI|PHOENIX|TERMINAL).{0,12}VALVE|VALVE.{0,12}(AIR|EXHAUST) /, ["mechanical:terminal"]],
  [/VALVE (AND|&) ACTUATOR|ACTUATOR SCHEDULE/, ["mechanical:controls", "electrical:connections"]],
  // control valves and hydronic piping are the mechanical contractor's
  [/CONTROL (VALVE|DAMPER)|VALVE SCHEDULE.*\bCV\b/, ["mechanical:controls"]],
  [/PIPE INSULATION|PIPING INSULATION/, ["mechanical:pumps", "plumbing:piping"]],
  [/HVAC PIP|MECHANICAL.*(PIP|VALVE)|MECHANICAL PIP|HYDRONIC PIP|CHILLED WATER|HEATING WATER|REFRIGERANT PIP|GLYCOL|PIPE INSULATION.*(CHW|HW|HYDRONIC)/, ["mechanical:pumps"]],
  // plumbing
  [/HOT WATER GENERATOR|\bBFP\b|\bRPZ\b|TEMPERING|WATER HEATER|\bWH\b|BOOSTER|BACKFLOW|GREASE|INTERCEPT|SUMP|EJECTOR|MIXING VALVE|THERMOSTATIC MIX|RECIRC|SOFTENER|REVERSE OSMOSIS|MEDICAL GAS|COMPRESSED AIR|VACUUM PUMP|EYE ?WASH|EMERGENCY SHOWER/, ["plumbing:equipment"]],
  [/PLUMBING FIXTURE|LAVATOR|WATER CLOSET|URINAL|\bSINKS?\b|FAUCET|DRINKING FOUNTAIN|\bEWC\b|BOTTLE FILL|\bSHOWERS?\b|MOP (BASIN|SINK)|SERVICE SINK/, ["plumbing:fixtures"]],
  [/\bDRAINS?\b|CLEAN ?OUT|HOSE BIBB|WALL HYDRANT|TRAP PRIMER|ROOF DRAIN|FLOOR DRAIN|TRENCH DRAIN|PLUMBING SPECIALT/, ["plumbing:drains"]],
  [/(?<!\d-)\bPIP(E|ING)\b|\bGAS\b(?!.?(HEAT|FIRED|FURNACE|BOILER)|\/?ELECTRIC)|\bVALVES?\b|DOMESTIC WATER|SANITARY|\bVENT\b/, ["plumbing:piping"]],
  // mechanical
  [/DEDICATED OUTDOOR AIR|OUTDOOR AIR UNIT|\bDOAU|\bDOAH|AIR HANDL|\bAHU|ROOF ?TOP UNIT|\bRTU|MAKE.?UP AIR|\bMAU\b|ENERGY RECOVERY|\bERV|\bHRV|\bDOAS|SPLIT SYSTEM|FAN COIL|\bFCU|HEAT PUMP|\bCRAC|COMPUTER ROOM|PACKAGED|DUCTLESS|MINI.?SPLIT|DEHUMIDIF|FURNACE|\bVRF\b|\bVRV\b/, ["mechanical:air-handling"]],
  [/\bVAV|TERMINAL UNIT|VARIABLE AIR|FAN POWERED|\bFPB\b|\bCAV\b|AIR VALVE|REHEAT/, ["mechanical:terminal"]],
  [/\bFANS?\b|EXHAUST|VENTILATOR/, ["mechanical:fans"]],
  [/DIFFUSER|GRILLE|REGISTER|AIR (DEVICE|DISTRIBUTION|INLET|OUTLET|TERMINAL)|LOUVER|DAMPER|\bGRD\b|\bSRG\b/, ["mechanical:air-distribution"]],
  [/BOILER|CHILLER|COOLING TOWER|HEAT EXCHANGER|CONDENS(ING|ER) UNIT|UNIT HEATER|CABINET (UNIT )?HEATER|BASEBOARD|RADIANT|FIN.?TUBE|EXPANSION TANK|AIR SEPARATOR|STEAM|CONDENSATE|HUMIDIFIER|\bCOILS?\b|DUCT HEATER|ELECTRIC HEATER|\bHEATERS?\b/, ["mechanical:plant"]],
  [/\bPUMPS?\b|HYDRONIC|GLYCOL|CHEMICAL FEED|STRAINER/, ["mechanical:pumps"]],
  [/(?<!ACCESS )(?<!EROSION )(?<!TRAFFIC )(?<!QUALITY )(?<!FIRE )(?<!SMOKE )(?<!INFECTION )(?<!PEST )(?<!DUST )CONTROLS?\b(?! JOINT)|SEQUENCE OF OPERATION|\bBAS\b|\bBMS\b|\bDDC\b|THERMOSTAT|SENSOR|POINTS LIST/, ["mechanical:controls"]],
  // structural
  [/FOOTING|FOUNDATION|\bPIERS?\b|\bPILES?\b|CAISSON|GRADE BEAM|PILE CAP/, ["structural:foundations"]],
  [/\bBEAMS?\b|\bCOLUMNS?\b|\bJOISTS?\b|LINTEL|\bHEADERS?\b|GIRDER|\bBRAC(E|ING)\b|TRUSS|\bPOSTS?\b|BASE PLATE|SHEAR WALL|HOLD.?DOWN|STEEL|MOMENT FRAME|ANCHOR BOLT|DECK(ING)? SCHEDULE|NAILING/, ["structural:members"]],
  [/REBAR|REINFORC|\bSLABS?\b|CONCRETE|POST.?TENSION|EMBED/, ["structural:concrete"]],
  [/MASONRY|\bCMU\b|BRICK|BOND BEAM|GROUT/, ["structural:masonry"]],
  [/STRUCTURAL|DESIGN LOADS|SPECIAL INSPECTION/, ["structural:other"]],
  // site
  [/PLANT(ING)?\b|\bTREES?\b|SHRUB|LANDSCAPE|IRRIGATION|SOD\b|SEED(ING)?\b|PERENNIAL|GROUNDCOVER/, ["site:landscape"]],
  [/PAVING|PAVEMENT|STORM|MANHOLE|CATCH BASIN|INLET (SCHEDULE|TABLE)|STRUCTURE (TABLE|SCHEDULE)|CURB|SITE |UTILITY|EARTHWORK|GRADING|HYDRANT SCHEDULE/, ["site:civil"]],
  // general
  [/ROOM (SCHEDULE|DATA|NAME|NUMBER|LIST)|SPACE (SCHEDULE|LIST)|AREA (SCHEDULE|TABULATION|SUMMARY)|OCCUPAN|SQUARE FOOTAGE|\bGSF\b/, ["general:rooms"]],
  [/SHEET INDEX|DRAWING INDEX|DRAWING LIST|ABBREVIATION|SYMBOL|LEGEND|REVISION|KEYNOTE|GENERAL NOTE|CODE (ANALYSIS|SUMMARY)|SCOPE OF WORK|PROJECT (DATA|INFORMATION)|ISSUE/, ["general:reference"]],
];

// Column-name signals, for titles that say only "SCHEDULE", "EQUIPMENT SCHEDULE" or "FIXTURE SCHEDULE".
const H = {
  hvac: /\bCFM\b|\bTONS?\b|\bMBH\b|\bESP\b|\bSEER\b|\bEER\b|\bIEER\b|\bCOP\b|\bHSPF\b|OUTSIDE AIR|\bOA\b|\bSA\b CFM|\bEAT\b|\bLAT\b|\bEWT\b|\bLWT\b|REFRIGERANT|STATIC PRESS|\bRPM\b|\bNECK\b|THROW/,
  plumbing: /\bCW\b|\bHW\b|\bWASTE\b|\bVENT\b|\bTRAP\b|\bGPF\b|\bGPM\b|FLUSH|\bCARRIER\b|\bTRIM\b|\bSUPPLY\b|STORAGE (GAL|CAP)|RECOVERY/,
  lighting: /\bLAMPS?\b|LUMEN|\bCCT\b|\bCRI\b|DRIVER|DIMMING|\bLED\b|MOUNTING|LENS|OPTIC|\bWATTS?\b|LUMINAIRE/,
  electricalLoad: /\bMCA\b|\bMOCP\b|\bFLA\b|\bMOP\b|\bVOLTS?\b|VOLTAGE|\bPHASE\b|\bPH\b|\bKW\b|\bKVA\b|\bAMPS?\b|\bHP\b|\bBHP\b|ELECTRIC INPUT|\bV\/PH|ELECTRICAL|MOTOR (DATA|VOLT|ELEC)|ELEC(TRICAL)? DATA/,
  panel: /\bCKT\b|CIRCUIT|\bPOLES?\b|BREAKER|\bTRIP\b|\bBUS\b|\bAIC\b|\bMAIN\b/,
  structural: /\bREINF|\bREBAR|\bBARS?\b|EMBED|BEARING|\bKIPS?\b|\bPSF\b|\bSPAN\b|\bW\d|\bHSS\b|\bL\d|STIRRUP|\bTOP\b|\bBOTTOM\b/,
  hardwareColumn: /\bHW\b|\bHDW\b|\bHDWR\b|HARDWARE|\bHW ?(SET|GROUP|GRP)\b/,
  equipmentOwner: /PROVIDED BY|FURNISHED BY|INSTALLED BY|SUPPLIED BY|FURN(ISHED)?\.? BY|INST(ALLED)?\.? BY|\bOFCI\b|\bOFOI\b|\bCFCI\b|\bCFOI\b|\bOFCO\b|\bNIC\b|\bOWNER\b/,
  door: /\bHW SET\b|\bHDW\b|HARDWARE|FRAME (TYPE|MAT)|\bLABEL\b|DOOR (TYPE|MAT)/,
};

// A room finish schedule (or finish legend) belongs to every finish trade a column names.
// A FLOOR column is a floor finish; "FLOOR AREA", "FLOOR LEVEL", "FLOOR NO." or "FLOOR LOAD" is not (FAA ATCT G102/G103:
// occupant-load tables with a FLOOR AREA column showed under the Flooring filter, founder test 2026-11-25).
const NOT_A_FINISH_FLOOR = /\b(?:FLOOR|FLR)\.?\s*(?:AREA|LEVEL|LVL|NO\b|NO\.|NUMBER|#|LOAD|LIVE|DEAD|ELEV|HEIGHT|HT\b|TO\b|PLAN|SQ|SF\b)/;
const FINISH_COLUMNS = [
  [{ test: (h) => /FLOOR|\bFLR\b|FLOORING/.test(h) && !NOT_A_FINISH_FLOOR.test(h) }, "flooring:finishes"], [/\bBASE\b/, "flooring:base"],
  [/\bWALLS?\b|NORTH|SOUTH|EAST|WEST|^[NSEW]$|WAINSCOT/, "paint:finishes"],
  [/CEILING|\bCLG\b|\bCEIL\b/, "ceilings:finishes"], [/MILLWORK|CASEWORK|COUNTER/, "casework:casework"], [/WINDOW TREATMENT|BLINDS|SHADES/, "specialties:furnishings"],
];
// A finish legend lists material codes in its rows (CPT-1, LVT-2, PT-3, WC-1, ACT-1...).
const FINISH_CODES = [
  [/^(CPT|CP|C|CT|LVT|LVP|VCT|SV|SDSV|SDV|RF|RT|SV|RES|RS|ET|EP|EPX|TZ|POR|PT?L|QT|SC|CONC|SEAL|RUB|WD|WF|FT|TR)\b/, "flooring:finishes"],
  [/^(RB|B|WB|VB|TB|SVB)\b/, "flooring:base"], [/^(WDB|WOOD)\b/, "carpentry:trim"],   // WB is wall base (rubber, vinyl) unless the table says wood
  [/^(P|PT|PNT|EP|PAINT)\b/, "paint:finishes"], [/^(WC|VWC|WCV|FWC)\b/, "wallcovering:finishes"],
  [/^(ACT|ACP|AC|CLG|GWB|GYP)\b/, "ceilings:finishes"], [/^(SS|PL|PLAM|LM|LAM|QZ|SSM)\b/, "casework:casework"],
];

// Titles that ARE a finish schedule or legend, whatever else they say ("FINISH LEGEND" is not a general legend).
const FINISH_TITLE = /COL(OR|OUR) ?(SCHEDULE|LEGEND|KEY|LIST)|ROOM FINISH|FINISH(ES)? (PLAN )?(SCHEDULE|LEGEND|KEY|MATRIX|LIST)|INTERIOR FINISH|MATERIALS? (LEGEND|SCHEDULE|KEY|LIST)|INTERIOR MATERIAL/;
const FINISH_TRADES = /^(flooring|paint|wallcovering|ceilings|carpentry):/;

// A finish table's trades: one per finish column it prints, and one per material-code family its rows list.
function finishCategories(table, headers, { codes = true } = {}) {
  const out = new Set();
  for (const h of headers) for (const [re, k] of FINISH_COLUMNS) if (re.test(h)) out.add(k);
  // Wallcovering only when the table itself says so: a WC-n code, a wall-covering material or product named in any cell or row key.
  const WALLCOVERING_TEXT = /\b(V?WC|FWC|WCV)[- ]?\d|WALL ?COVERING|WALLPAPER|VINYL WALL(?! BASE)|FABRIC.?WRAPPED/;
  if ((table?.rows || []).slice(0, 120).some((r) => WALLCOVERING_TEXT.test(norm(r?.key)) || Object.values(r?.cells || {}).some((c) => WALLCOVERING_TEXT.test(norm(c?.text))))) out.add("wallcovering:finishes");
  // A material/finish legend (no room column) that lists laminate, solid surface, quartz or casework products is the casework trade's too.
  if (!headers.some((h) => /\b(ROOM|RM|SPACE)\b/.test(h)) && (table?.rows || []).slice(0, 120).some((r) => Object.values(r?.cells || {}).some((c) => /PLASTIC LAMINATE|SOLID SURFAC|QUARTZ|COUNTER ?TOP|CASEWORK|MILLWORK/.test(norm(c?.text))))) out.add("casework:casework");
  // A BASE column is resilient base (the flooring trade's) unless the table says the base is wood or millwork.
  const woodBase = /\b(WOOD|MDF|MILLWORK|STAINED|HARDWOOD)\b(?! (?:MATCH|TO MATCH|EXTG|EXISTING))/;
  if (out.has("flooring:base") && (headers.some((h) => /\bBASE\b/.test(h) && woodBase.test(h)) || (table?.rows || []).slice(0, 80).some((r) => Object.entries(r?.cells || {}).some(([c, v]) => /\bBASE\b/.test(norm(c)) && woodBase.test(norm(v?.text))))))
    out.add("carpentry:trim");
  if (codes) for (const row of (table?.rows || []).slice(0, 80)) {
    const code = norm(row?.key).replace(/[-.\s]?\d.*$/, "");
    for (const [re, k] of FINISH_CODES) if (code && re.test(code)) { out.add(k); break; }
  }
  return out;
}

// A title that names its trade but no equipment ("PLUMBING EQUIPMENT SCHEDULE", "ELECTRICAL SCHEDULE") still belongs to it.
const TITLE_TRADE = [
  [/\b(PLUMBING)\b/, "plumbing:other"], [/\b(MECHANICAL|HVAC)\b/, "mechanical:other"], [/\bELECTRICAL\b/, "electrical:other"],
  [/\bSTRUCTURAL\b/, "structural:other"], [/\b(FIRE PROTECTION|SPRINKLER)\b/, "fire:sprinklers"], [/\bLANDSCAPE\b/, "site:landscape"],
  [/\b(CIVIL|SITE)\b/, "site:civil"],
];
// Equipment tags a schedule's rows print (AHU-1, WC-2, LP-3) say the trade when title and columns do not. `sure` families are
// unambiguous even against a different sheet letter; the others only count on that discipline's sheets or on none.
const ROW_FAMILIES = [
  { trade: "mechanical", sub: "other", sure: true, re: /^(AHU|RTU|VAV|FCU|CUH|UH|FPB|MAU|ERV|ERU|DOAS|HRU|VRF|CRAC|CRAH|BLR|HX|EF|SF|RF)$/ },
  { trade: "plumbing", sub: "other", sure: true, re: /^(WC|EWC|LAV|UR|WH|EWH|FD|DF|MS|HB|GI|WCO)$/ },
  { trade: "electrical", sub: "distribution", sure: true, re: /^(LP|PP|DP|MDP|RP|XFMR|ATS|GEN|MCC|SWBD|PNL)$/ },
  { trade: "structural", sub: "other", sure: false, re: /^(FTG|GB|MF|BF|SW|HD)$/ },
  { trade: "site", sub: "civil", sure: false, re: /^(MH|CB|FES|CI)$/ },
];
function rowFamily(table) {
  const keys = (table?.rows || []).map((r) => norm(r?.key)).filter(Boolean);
  if (!keys.length) return null;
  for (const f of ROW_FAMILIES) {
    const hit = keys.filter((k) => f.re.test(k.replace(/[-.\s]?\d+[A-Z]?$/, "")) && /\d/.test(k)).length;
    if (hit && hit / keys.length >= 0.6) return f;
  }
  return null;
}

/** Every trade category a schedule belongs to, as "trade:sub" keys — never empty.
 * @param {object} table a scheduleTableView table ({ title, headers, rows, kind, sheet })
 * @param {{ sheetLabel?: string }} [opts] the sheet's printed number ("M-101"), for its discipline letter */
export function classifySchedule(table, { sheetLabel = "" } = {}) {
  const title = norm(tableTitleText(table)).replace(/[\s:.;,]+$/, "");   // "PLUMBING GENERAL NOTES:" is the same table as "PLUMBING GENERAL NOTES"
  const headers = (table?.headers || []).map(norm);
  const headerText = headers.join(" | ");
  const discipline = sheetDiscipline(sheetLabel || table?.sheet_label || "");
  const out = new Set();
  const has = (re) => re.test(headerText);

  // A drawing index ("INDEX OF DRAWINGS", "INDEX - STRUCTURAL", "SHEET LIST") or a code table (egress, occupancy,
  // construction type) is reference whatever discipline it names: FAA ATCT G001's "INDEX - STRUCTURAL" was read as a
  // structural schedule and its 32 sheet numbers checked against the takeoff (founder test 2026-11-25).
  if ((REFERENCE_FIRST.test(title) && !(/\bLEGENDS?\b|\bNOTES?\b|SYMBOL|ABBREV/.test(title) && (TITLE_TRADE.some(([re]) => re.test(title)) || (!/(INDEX|DRAWING LIST)$/.test(title) && TITLE_RULES.some(([re]) => re.test(title)))))) || (REFERENCE_ONLY.test(title) && !/CONCRETE|STEEL|MASONRY|SOIL|INSPECTION|FOUNDATION|FRAMING/.test(title))) return ["general:reference"];
  // Notes, keynotes, sequences of operation and symbol legends: reference, and also the trade's own when the title names a trade
  // or the table is printed on that discipline's sheets (STRUCTURAL GENERAL NOTES, LANDSCAPE KEYNOTES, a plumbing sheet's notes,
  // LIGHTING LEGEND, HVAC LEGEND, PLUMBING SYMBOLS, FIRE ALARM LEGEND) — an estimator of that trade wants them to verify against.
  // Sheet-wide notes, abbreviations, code and egress tables and drawing indexes stay General only.
  const finishSymbols = false;   // (finish symbol/abbreviation legends stay with the finish legends: trade only)
  const typeLegend = /\b(?:DOORS?|WINDOWS?|PARTITION|CEILING|WALL|STOREFRONT|GLAZING|GLASS|FRAME|RCP|REFLECTED CEILING)(?: (?:SCHEDULE|TYPES?|TAG|ELEVATIONS?))? LEGEND$|LEGEND ?[-–:] ?(?:PARTITION|WALL|DOOR|WINDOW|CEILING|GLAZING|STOREFRONT)\b/.test(title);   // a door/wall/ceiling TYPE legend is that trade's own legend: trade + general
  const productLegend = (PRODUCT_LEGEND.test(title) && !finishSymbols && !typeLegend) || /SYMBOLS?.*\bSCHEDULE\b/.test(title) || (FINISH_TITLE.test(title) && !/ABBREV|SYMBOL/.test(title));
  const bare = /SEQUENCES? OF OPERATION/.test(title) ? title : (title.replace(/\s*\(.*\)\s*$/, "") || title);   // a parenthetical ("(ABBREVIATIONS, REFLECTED CEILING SYMBOLS)") lists contents, it does not name the trade
  if (NOTES_TITLE.test(title) || (LEGEND_TITLE.test(title) && !productLegend)) {
    let own = [...new Set(TITLE_RULES.filter(([re]) => re.test(bare)).flatMap(([, ks]) => ks))].filter((k) => !k.startsWith("general:"));
    if (own.length > 1) own = own.filter((k) => k !== "mechanical:controls");
    // a sequence of operation printed on an electrical, plumbing or fire sheet (or naming lighting/fire alarm) is not HVAC controls
    if (own.includes("mechanical:controls") && (/LIGHTING|FIRE ALARM|ELECTRICAL|SECURITY/.test(title) || (discipline && discipline !== "mechanical" && !/TEMPERATURE|HVAC|\bAIR\b|BUILDING AUTOMATION/.test(title)))) own = own.filter((k) => k !== "mechanical:controls");
    // "PIPING LEGEND - MECHANICAL", "MECHANICAL PIPING GENERAL NOTES", "EXHAUST VENTURI VALVE SCHEDULE NOTES": a piping or valve word is not the plumber's when the title names another trade
    const namedHere = TITLE_TRADE.filter(([re]) => re.test(title)).map(([, k]) => k.split(":")[0]);
    const plumbingWords = /PLUMBING|DOMESTIC|SANITARY|WASTE|\bGAS\b|FIXTURE/.test(title);
    if (!plumbingWords && namedHere.some((t) => t !== "plumbing")) own = own.filter((k) => !/^plumbing:(piping|drains)$/.test(k) || namedHere.includes("plumbing"));
    if (namedHere.some((t) => t !== "site")) own = own.filter((k) => k !== "site:civil" && k !== "site:landscape" || namedHere.includes("site"));   // "LIGHTING CONTROL SYMBOLS" is not an HVAC controls table
    const sheetTrade = (NOTES_TITLE.test(title) || LEGEND_TITLE.test(title) || /KEYED NOTES?/.test(title)) && discipline && !/^(?:\d{1,4}[-. ]?)?T[-. ]?\d/i.test(sheetLabel || table?.sheet_label || "") && TRADE.get(discipline)   // T- sheets are title sheets as often as telecom
      ? (discipline === "site" ? "site:civil" : `${discipline}:${TRADE.get(discipline).subs.some((x) => x.id === "other") ? "other" : TRADE.get(discipline).subs[0].id}`) : null;
    // finish notes and finish legends' notes belong to the finish trades (interior, not exterior)
    if ((/\bFINISH(ES)?\b.*\b(?:NOTES?|REMARKS)\b|\bNOTES?\b.*\bFINISH/.test(title) || finishSymbols) && !/EXTERIOR|KEYNOTE|LEGEND|SYMBOL/.test(title) && !own.some((k) => /^(flooring|paint|ceilings|wallcovering):/.test(k))) own.push("flooring:finishes", "paint:finishes", "ceilings:finishes");
    if (discipline === "mechanical" && own.includes("plumbing:piping") && (!/WATER|SANITARY|WASTE|STORM|GAS|DOMESTIC|PLUMBING|FIXTURE/.test(title) || /CHILLED|HEATING|HYDRONIC|GLYCOL|CONDENSER/.test(title))) own.push("mechanical:pumps");   // pipe symbols on an M sheet are the mechanical contractor's
    // every trade the title names ("LEGENDS - PLUMBING / FIRE PROTECTION") is a trade of the table, not just the first
    const extraNamed = TITLE_TRADE.filter(([re]) => re.test(title)).map(([, k]) => k).filter((k) => !own.some((o) => o.split(":")[0] === k.split(":")[0]));
    own.push(...extraNamed);
    if (/^(?:DOOR )?FRAME LEGEND$/.test(bare) && !own.length) own.push("doors:doors");
    if (/^(?:RCP|REFLECTED CEILING PLAN?) (?:LEGEND|KEY)$/.test(bare) && !own.length) own.push("ceilings:finishes");
    // an RCP (reflected ceiling plan) notes, keynote or legend table is the ceiling trade's as well
    if (/\bRCP\b|REFLECTED CEILING/.test(title) && !own.some((k) => k.startsWith("ceilings:")) && !/ELECTRICAL|LIGHTING/.test(title)) own.push("ceilings:finishes");
    // keynotes and notes whose own text names a trade's materials (two or more notes) are that trade's too: measured on the
    // benchmark's cell text (scripts/schedule_benchmark/CELLS_SPEC.md)
    if (!discipline || discipline === "") {
      const text = (table?.rows || []).slice(0, 80).map((r) => Object.values(r?.cells || {}).map((c) => norm(c?.text)).join(" "));
      const hits = (re) => text.filter((x) => re.test(x)).length;
      if (hits(/\b(ACOUSTICAL|ACT|GYP(SUM)? (BD|BOARD) (CLG|CEILING)|CEILING (TILE|GRID|PANEL)|SUSPENDED CEILING)\b/) >= 2 && !own.some((k) => k.startsWith("ceilings:"))) own.push("ceilings:finishes");
      if (hits(/\b(CASEWORK|CABINETS?|COUNTER ?TOPS?|MILLWORK)\b/) >= 2 && !own.some((k) => k.startsWith("casework:"))) own.push("casework:casework");
    }
    if (/\bMEP\b/.test(title) && !discipline) own.push("mechanical:other", "plumbing:other", "electrical:other");   // MEP notes on an architectural or general sheet are all three trades'; on an M, P or E sheet the sheet's trade is
    // no trade named and no discipline sheet: the title's own words (POWER SYMBOLS, ANCHOR ROD NOTES, EROSION CONTROL NOTES)
    if (!own.length && !sheetTrade) own.push(...vocabularyTrades(bare));
    // window blinds, shades and treatments are furnishings, not openings
    if (own.includes("specialties:furnishings")) { const i = own.indexOf("doors:windows"); if (i >= 0) own.splice(i, 1); }
    const named = own.length ? null : sheetTrade;
    // a notes table named for one trade but printed on another discipline's sheet ("MECHANICAL SCHEDULE KEY NOTES" on an E sheet) is both's
    const both = named && sheetTrade && named.split(":")[0] !== sheetTrade.split(":")[0] && NOTES_TITLE.test(title) && /^(mechanical|plumbing)$/.test(named.split(":")[0]) && discipline === "electrical" ? [sheetTrade] : [];
    return [...new Set([...own, ...(named ? [named] : []), ...both, "general:reference"])];
  }
  const titleHit = [...(TITLE_RULES.find(([re]) => re.test(title))?.[1] || [])];
  // The openings family: one table often covers doors, their hardware, windows or signs ("DOOR AND HARDWARE SCHEDULE",
  // "DOOR & WINDOW SCHEDULE", "DOOR SCHEDULE AND SIGNAGE"), and a door schedule with a hardware-set column is the hardware
  // supplier's table too. Door hardware alone is not a door schedule.
  if (/\bDOORS?\b/.test(title) && titleHit.includes("specialties:signage")) titleHit.push("doors:doors");
  if (/\b(DOORS?|OPENINGS?)\b.*(?:\bAND\b|&|\+).*\b(WINDOWS?|GLAZING|STOREFRONT)|\b(WINDOWS?|GLAZING|STOREFRONT)\b.*(?:\bAND\b|&|\+).*\bDOORS?\b/.test(title)) { titleHit.push("doors:doors", "doors:windows"); }
  if (/\b(DOORS?|OPENINGS?|FRAMES?)\b.*(?:\bAND\b|&|\+).*\b(HARDWARE|HDW)\b|\b(HARDWARE|HDW)\b.*(?:\bAND\b|&|\+).*\bDOORS?\b/.test(title)) titleHit.push("doors:doors", "doors:hardware");
  const uniq = [...new Set(titleHit)]; titleHit.length = 0; titleHit.push(...uniq);
  // "PLUMBING MATERIAL LIST" or "ELECTRICAL MATERIALS SCHEDULE" names its own trade: not a finish schedule (VA-GJ).
  const OTHER_DISCIPLINE = /\b(PLUMBING|MECHANICAL|HVAC|ELECTRICAL|STRUCTURAL|FIRE PROTECTION|SPRINKLER|CIVIL|SITE)\b/;
  // An untitled (or just "SCHEDULE") table that prints two or more finish columns beside a room column is a room finish schedule.
  // a casework (millwork) finish schedule lists casework finishes, not room finishes
  if (/\b(CASEWORK|MILLWORK|CABINET(RY)?)\b/.test(title) && /FINISH|COLOR|MATERIAL/.test(title) && titleHit.some((k) => k === "casework:casework")) return ["casework:casework"];
  const weakTitle = !title || /^(SCHEDULE|TABLE|SCHEDULES|FINISHES)$/.test(title);
  const roomFinishByColumns = weakTitle && !titleHit.length && headers.some((h) => /\b(ROOM|RM|SPACE)\b/.test(h)) && finishCategories(table, headers, { codes: false }).size >= 2;
  if (((FINISH_TITLE.test(title) || roomFinishByColumns) && !(OTHER_DISCIPLINE.test(title) && !/ROOM FINISH|INTERIOR FINISH/.test(title))) || (!titleHit.length && !OTHER_DISCIPLINE.test(title) && (table?.kind === "room-finish" || table?.kind === "finish"))) {
    finishCategories(table, headers).forEach((k) => out.add(k));
    titleHit.filter((k) => FINISH_TRADES.test(k)).forEach((k) => out.add(k));   // "PAINT FINISH SCHEDULE"
    // An EXTERIOR finish schedule (siding, metal panels, exterior paint) is never floors or ceilings (U1805: seven
    // exterior finish schedules showed under Flooring). It is the painter's when nothing else names it.
    if (/\bEXTERIOR\b/.test(title)) { out.delete("flooring:finishes"); out.delete("flooring:base"); out.delete("ceilings:finishes"); out.delete("carpentry:trim"); }
    // "MATERIAL SCHEDULE" with nothing in it, printed on an M-, P-, E- or S- sheet, is that discipline's material list, not room finishes.
    if (!out.size && discipline && !/FINISH|COL(OR|OUR)/.test(title)) { /* fall through to the discipline's own schedule below */ }
    else {
      if (!out.size) (/\bEXTERIOR\b|COL(OR|OUR)/.test(title) ? ["paint:finishes"] : ["flooring:finishes", "paint:finishes", "ceilings:finishes"]).forEach((k) => out.add(k));
      return [...out];
    }
  }
  titleHit.forEach((k) => out.add(k));
  // A room schedule that prints finish columns is every finish trade's schedule too.
  if (out.has("general:rooms")) finishCategories(table, headers, { codes: false }).forEach((k) => out.add(k));

  // "FIXTURE SCHEDULE" is plumbing on a P sheet and lighting on an E sheet: settle it from the columns, then the sheet.
  if (/FIXTURE/.test(title) && !/LIGHT|LUMINAIRE|PLUMBING/.test(title)) {
    out.delete("plumbing:fixtures"); out.delete("electrical:lighting");
    // "FIXTURE AND EQUIPMENT SCHEDULE" with owner/contractor furnished columns is the equipment list, not plumbing or lighting
    if (has(H.equipmentOwner) && !has(H.lighting) && !has(H.plumbing)) out.add("specialties:equipment");
    else if (has(H.lighting) && !has(H.plumbing)) out.add("electrical:lighting");
    else if (has(H.plumbing) && !has(H.lighting)) out.add("plumbing:fixtures");
    else if (discipline === "electrical") out.add("electrical:lighting");
    else if (discipline === "plumbing") out.add("plumbing:fixtures");
    else { out.add("plumbing:fixtures"); out.add("electrical:lighting"); }
  }
  // a sink schedule is set in casework as well as plumbing
  if (/\bSINKS?\b/.test(title) && !/PLUMBING FIXTURE/.test(title) && out.has("plumbing:fixtures")) out.add("casework:casework");
  // foodservice equipment is the specialties trade's; it is also the plumber's or electrician's only when the table carries connection columns
  if (/FOOD ?SERVICE|KITCHEN/.test(title) && out.has("specialties:equipment")) {
    if (/ELECTRICAL/.test(title) || (has(H.electricalLoad) && !/PLUMBING/.test(title))) out.add("electrical:connections");
    if (/PLUMBING/.test(title) || /\bWASTE\b|\bGAS\b|\bDRAIN\b|\bCW\b|\bHW\b|WATER/.test(headerText)) out.add("plumbing:equipment");
  }
  // A pump on a plumbing sheet (or with plumbing columns) is plumbing equipment.
  // With no sheet letter and only GPM/HEAD columns it is either trade's (a hydronic pump also prints GPM): both list it.
  if (out.has("mechanical:pumps")) {
    const domestic = /\bCW\b|\bHW\b|DOMESTIC|RECIRC|\bWASTE\b|STORAGE|\bPLUMBING\b/.test(headerText + " " + title);
    if (discipline === "plumbing" || (!discipline && domestic && !has(H.hvac))) { out.delete("mechanical:pumps"); out.add("plumbing:equipment"); }
    else if (!discipline && has(H.plumbing) && !has(H.hvac)) out.add("plumbing:equipment");
  }

  // A pipe table on a civil sheet is site utilities; hydronic piping on a mechanical sheet is the mechanical contractor's.
  if (discipline === "site" && (out.has("plumbing:piping") || out.has("plumbing:drains"))) { out.delete("plumbing:piping"); out.delete("plumbing:drains"); out.add("site:civil"); }
  if (discipline === "mechanical" && out.has("plumbing:piping") && (!/WATER|SANITARY|WASTE|STORM|GAS|DOMESTIC|PLUMBING|FIXTURE/.test(title) || /CHILLED|HEATING|HYDRONIC|GLYCOL|CONDENSER/.test(title))) out.add("mechanical:pumps");   // a piping table on an M sheet is both trades' to read
  // A door schedule that prints a hardware-set column is the hardware supplier's table too.
  if (out.has("doors:doors") && has(H.hardwareColumn)) out.add("doors:hardware");

  if (!out.size) {
    // Nothing in the title says a trade by name: the title's own discipline word, the columns, the rows' tags, the sheet.
    const namedAll = TITLE_TRADE.filter(([re]) => re.test(title));   // "MECHANICAL AND PLUMBING EQUIPMENT SCHEDULE" names two
    const named = namedAll[0];
    const family = named ? null : rowFamily(table);
    if (named) {
      namedAll.forEach(([, k]) => out.add(k));
      // "MECHANICAL EQUIPMENT SCHEDULE" printed on an electrical sheet is the electrician's connection schedule for that equipment
      if (discipline === "electrical" && !named[1].startsWith("electrical:")) out.add("electrical:connections");
    }
    else if (roomFinishByColumns) out.add("flooring:finishes");
    else if (has(H.hvac)) out.add("mechanical:other");
    else if (has(H.lighting)) out.add("electrical:lighting");
    else if (has(H.panel)) out.add("electrical:distribution");
    else if (has(H.door)) out.add("doors:doors");
    else if (has(H.plumbing) && discipline !== "mechanical") out.add("plumbing:other");
    else if (has(H.structural) && (discipline === "structural" || !discipline)) out.add("structural:other");
    else if (has(H.equipmentOwner)) out.add("specialties:equipment");
    else if (/EQUIPMENT (SCHEDULE|LIST)/.test(title) && !discipline) out.add("specialties:equipment");   // a plain equipment list on an A or G sheet is the owner/contractor equipment list
    else if (family && (!discipline || discipline === family.trade || family.sure)) out.add(`${family.trade}:${family.sub}`);
    else if (discipline) out.add(`${discipline}:${TRADE.get(discipline).subs.some((s) => s.id === "other") ? "other" : TRADE.get(discipline).subs[0].id}`);
  }

  // Mechanical and plumbing equipment carry the electrician's connection data (MCA, MOCP, volts/phase).
  const equipment = [...out].some((k) => /^(mechanical|plumbing|fire|specialties):(?!controls)/.test(k) && !/^specialties:(toilet|signage|display|protection|lockers|fire-ext|furnishings)$/.test(k));
  const powered = /\bFANS?\b|\bERV\b|\bHRV\b|\bBOILERS?\b|KICKSPACE HEATER|DUCT COIL|HEAT TRACE|AIR ROTATION|TRAP PRIMER|HEAT EXCHANGER|\bPUMPS?\b|WATER HEATER|\bEWH\b|AIR COMPRESSOR|AIR HANDL|\bAHU|ROOF ?TOP UNIT|\bRTU|MAKE.?UP AIR|HEAT PUMP|CONDENSING UNIT|FAN COIL|\bFCU|\bVRF\b|SPLIT SYSTEM|\bDOAS|ENERGY RECOVERY|CHILLER|(?<!GAS )(?<!GAS FIRED )(?<!FIRED )UNIT HEATER|ELECTRIC (WALL |HEAVY DUTY |FORCED )?(?:\w+ )*HEATERS?|HEATER SCHEDULE \(ELECTRIC\)|AIR CONDITIONING UNIT|DEDICATED OUTDOOR AIR/.test(title);   // compressors, fans and elements: the electrician wires them whatever columns the schedule prints
  if (equipment && ((powered && !/SCHEMATIC|DIAGRAM|SEQUENCE|NOTES|DETAIL|LEGEND|TERMINAL UNIT|\bVAV|\bTU\b|(?<!FAN )(?<!DUCT )(?<!ELECTRIC )\bCOILS?\b/.test(title)) || has(H.electricalLoad) || /\bELECTRIC(AL)? (WATER HEATER|HEATER|BOILER|UNIT HEATER|DUCT HEATER|FURNACE|STEAM)/.test(title))) out.add("electrical:connections");
  // equipment-list policy (KEYING.md): an equipment list is specialties; it is casework too only when its own rows list built-in
  // cabinetry, countertops, benches, casework or fume hoods
  if (out.has("specialties:equipment") && !out.has("casework:casework") && /EQUIPMENT|FF ?& ?E|FURNISH|OFCI|OFOI|PANTRY|KITCHEN/.test(title) && !/CASEWORK|MILLWORK|CABINET/.test(title)
    && (table?.rows || []).slice(0, 120).some((r) => /CASEWORK|CABINET|COUNTER ?TOP|SOLID SURFACE|LAB(ORATORY)? (BENCH|TABLE)|FUME HOOD|SINK BASE|WORK ?BENCH|BUILT.?IN/.test(`${norm(r?.key)} ${Object.values(r?.cells || {}).map((c) => norm(c?.text)).join(" ")}`))) out.add("casework:casework");
  // A tank, pump or heater table on a plumbing sheet is the plumber's too; an equipment-connection table on a P or M sheet is that trade's.
  // (a tank or heater on a P sheet is the plumber's, not the HVAC contractor's)
  if (discipline === "plumbing" && [...out].some((k) => /^mechanical:(plant|pumps|other)$/.test(k))) { ["mechanical:plant", "mechanical:pumps", "mechanical:other"].forEach((k) => out.delete(k)); out.add("plumbing:equipment"); }
  // a title that names plumbing wins over the sheet letter ("PLUMBING PUMP SCHEDULE", "PLUMBING EXPANSION TANK SCHEDULE" printed on an M sheet)
  if (/\bPLUMBING\b/.test(title) && [...out].some((k) => /^mechanical:(plant|pumps|other)$/.test(k)) && !/\bHVAC\b|MECHANICAL/.test(title)) { ["mechanical:plant", "mechanical:pumps", "mechanical:other"].forEach((k) => out.delete(k)); out.add("plumbing:equipment"); }
  // an equipment-connection table whose columns are fixtures and faucets is the plumber's (LAB EQUIPMENT CONNECTION SCHEDULES), not wiring
  if (out.has("electrical:connections") && /FAUCET|FIXTURE|\bCW\b|\bHW\b|WASTE|PIPE SIZE|\bPIPE\b|CONN(ECTION)? SIZE/.test(headerText) && !/MCA|MOCP|VOLT|AMPS|PHASE|\bKW\b/.test(headerText)) { out.delete("electrical:connections"); out.add("plumbing:equipment"); }
  // a stud "schedule" that prints section properties is the structural engineer's (curtain-wall studs, minimum stud properties)
  if ((out.has("drywall:partitions") || out.has("doors:windows")) && /MODULUS|MOMENT OF INERTIA|SECTION PROPERT|DEFLECTION/.test(`${headerText} ${title}`)) { out.delete("drywall:partitions"); out.delete("doors:windows"); out.add("structural:members"); }
  if ((discipline === "plumbing" || discipline === "mechanical") && out.has("electrical:connections") && ![...out].some((k) => /^(plumbing|mechanical):/.test(k))) out.add(discipline === "plumbing" ? "plumbing:equipment" : "mechanical:other");

  // The learned fallback (lib/scheduleTradesModel.js, a small transparent logistic regression): rules decide first. It speaks only
  // when no rule fired (the table would land in "Other schedules") or the table has no printed title, and only above the
  // probability threshold chosen by cross-validation on the keyed benchmark.
  // a commercial kitchen, grease, exhaust or range hood schedule is mechanical + specialties (foodservice equipment); electrical only with
  // connection columns (the generic column rule above)
  if (/\b(?:KITCHEN|COOKING|GREASE|EXHAUST|RANGE|TYPE [I1]+) HOODS?\b/.test(title) && /SCHEDULE|LIST|SCHEDULES$/.test(title) && !/FUME|NOTES|CALC/.test(title)) { out.add("specialties:equipment"); if (![...out].some((k) => k.startsWith("mechanical:"))) out.add("mechanical:other"); }
  // assembly tables are the type tables of their trade: wall assemblies are partitions, floor assemblies the floor finish (+ general)
  if (/\b(?:WALL|PARTITION|RATED)S? ASSEMBL(?:Y|IES)\b|^RATED ASSEMBLIES/.test(title) && !/SHEAR|STRUCTURAL/.test(title)) { out.add("drywall:partitions"); out.add("general:reference"); }
  if (/\bFLOOR ASSEMBL(?:Y|IES)\b/.test(title)) { out.add("flooring:finishes"); out.add("general:reference"); }
  if (/\b(?:ROOF|CEILING)\b.*\bASSEMBL(?:Y|IES)\b/.test(title) && out.has("ceilings:finishes")) out.add("general:reference");
  // domestic water tanks, acid neutralizers and grease interceptors are the plumber's wherever the sheet letter says M
  if (/DOMESTIC (?:HOT )?WATER|ACID NEUTRALI[ZS]|GREASE (?:TRAP|INTERCEPTOR)/.test(title)) { [...out].filter((k) => /^mechanical:(plant|pumps|other)$/.test(k)).forEach((k) => out.delete(k)); out.add("plumbing:equipment"); }
  // shear wall type/schedule tables are the structural trade's, not partitions
  if (out.has("drywall:partitions") && /SHEAR ?WALLS?/.test(title)) { out.delete("drywall:partitions"); out.add("structural:members"); }
  // an electric radiant ceiling panel schedule is a heating schedule (mechanical + electrical), not a ceiling finish
  if (/RADIANT (CEILING )?PANEL|CEILING (RADIANT|PANEL) HEAT|ELECTRIC .*CEILING PANEL/.test(title)) { out.delete("ceilings:finishes"); out.add("mechanical:other"); out.add("electrical:connections"); }
  // device and equipment mounting heights printed on an electrical sheet are the electrician's reference, not specialties
  if (discipline === "electrical" && /MOUNTING HEIGHTS?/.test(title) && out.has("specialties:equipment") && !/ACCESSOR|TOILET|ADA|ACCESSIBLE/.test(title)) { out.delete("specialties:equipment"); out.add("electrical:other"); out.add("general:reference"); }
  // an accessible fixtures and accessories mounting schedule lists the specialties' mounting heights, not plumbing or lighting
  if (/(ACCESSIBLE|ACCESSORIES).*MOUNTING|MOUNTING.*(ACCESSIBLE|ACCESSORIES)/.test(title) && out.has("specialties:equipment")) { [...out].filter((k) => /^(plumbing|electrical):/.test(k)).forEach((k) => out.delete(k)); }
  // a "WALL SCHEDULE" printed on a structural sheet lists shear or bearing walls, not partitions
  if (discipline === "structural" && out.has("drywall:partitions") && /^WALL (SCHEDULE|TYPES?)$/.test(title)) { out.delete("drywall:partitions"); out.add("structural:members"); }
  // a trade's SPECIFICATIONS table ("DOOR & FRAME SPECIFICATIONS", "CABINETRY SPECIFICATIONS") is its product list and also reference text
  const specTitle = title.replace(/\s*\((?:specification|specifications|.*(?:equipment|Division|spec).*)\)\s*$/i, "");
  if ((/\bSPECIFICATIONS?$/.test(specTitle) || /^SECTION \d{6}\b/.test(title) || /\b(?:PARTITION|WALL|DOOR|WINDOW|FRAME|GLAZING)S?(?: ASSEMBLY)?(?: (?:AND|&|\/) (?:FRAME|WINDOW|WALL|DOOR)S?(?: TYPES?)?)? TYPES?(?: SCHEDULE)?$/.test(specTitle)) && out.size && !out.has("general:reference") && ![...out].some((k) => k === "other:unclassified")) out.add("general:reference");
  if (!out.size || (!title && !out.has("general:reference"))) {
    const added = modelTrades(table, sheetLabel);
    if (added.length) { out.delete("other:unclassified"); added.forEach((k) => out.add(k)); }
  }
  if (!out.size) out.add("other:unclassified");
  return [...out];
}

// The sub-trade a model-added trade lands in (the generic one: the model knows the trade, not the sub-trade).
const MODEL_SUB = { flooring: "finishes", paint: "finishes", wallcovering: "finishes", ceilings: "finishes", drywall: "partitions", doors: "doors", casework: "casework",
  carpentry: "trim", specialties: "equipment", mechanical: "other", plumbing: "other", electrical: "other", fire: "sprinklers", structural: "other", site: "civil", general: "reference" };
/** Trades the fallback model gives a table, as "trade:sub" keys (empty when none clears the threshold). */
export function modelTrades(table, sheetLabel = "") {
  const feats = scheduleFeatures(table, sheetLabel);
  const score = { ...MODEL.bias };
  for (const f of feats) { const w = MODEL.w[f]; if (w) for (const t in w) score[t] = (score[t] || 0) + w[t]; }
  return Object.keys(score).filter((t) => MODEL_SUB[t] && 1 / (1 + Math.exp(-score[t])) >= MODEL.threshold).map((t) => `${t}:${MODEL_SUB[t]}`);
}

// ── the person's trades ─────────────────────────────────────────────────────────────────────────────────────────
const plain = (s) => String(s ?? "").toLowerCase().replace(/&/g, "and").replace(/[^a-z0-9]+/g, " ").trim();
const singular = (s) => s.replace(/ies$/, "y").replace(/(?<!s)s$/, "");

/** A trade a person wrote ("Plumbing", "door hardware", "concrete", "Fire Sprinklers") → the categories it selects.
 *  An exact trade or sub alias wins; then a trade whose label or alias is a word-match; a trade the taxonomy does not
 *  know becomes a keyword facet ("kw:<word>") that matches schedules naming it in their title or columns.
 *  "general" (General takeoff) selects nothing by itself: the caller treats it as "all". */
export function categoriesForTrade(trade) {
  const p = plain(trade);
  if (!p || p === "general" || p === "general takeoff") return [];
  const ps = singular(p);
  const same = (a) => { const x = plain(a); return x === p || singular(x) === ps; };
  for (const t of TRADES) for (const s of t.subs) if ((s.aliases || []).some(same)) return [key(t.id, s.id)];
  for (const t of TRADES) if (t.aliases.some(same) || same(t.label)) return t.subs.map((s) => key(t.id, s.id));
  // a word-level match: "commercial flooring", "HVAC service", "electrical contractor"
  const words = new Set(p.split(" ").flatMap((w) => [w, singular(w)]));
  for (const t of TRADES) if (t.aliases.some((a) => !a.includes(" ") && words.has(a))) return t.subs.map((s) => key(t.id, s.id));
  return [`kw:${p}`];
}

/** The person's trades → categories (deduplicated), and whether they asked for everything ("general"). */
export function categoriesForTrades(trades) {
  const list = (Array.isArray(trades) ? trades : []).map((t) => String(t ?? "").trim()).filter(Boolean);
  const keys = new Set();
  let general = false;
  for (const t of list) {
    const ks = categoriesForTrade(t);
    if (!ks.length) general = true;
    ks.forEach((k) => keys.add(k));
  }
  return { keys: [...keys], general: general && !keys.size };
}

/** The project's bid trades (its work packages), else the company's "Trades you bid". A project that bids only
 *  "general" falls through to the company's list. */
export function personTrades({ packages = [], company = [] } = {}) {
  const project = (packages || []).map((p) => p?.trade).filter((t) => t && plain(t) !== "general");
  return project.length ? project : (company || []).filter(Boolean);
}

/** Does a keyword facet ("kw:concrete") match a table? Title or column names, singular or plural. */
function keywordHit(table, word) {
  const w = plain(word), ws = singular(w);
  const text = ` ${plain([tableTitleText(table), ...(table?.headers || [])].join(" "))} `;
  return text.includes(` ${w} `) || text.includes(` ${ws} `) || text.includes(` ${ws}s `);
}

/** A table's categories plus any keyword facets it matches. */
export function tableCategories(table, { sheetLabel = "", keywords = [] } = {}) {
  const ks = classifySchedule(table, { sheetLabel });
  for (const k of keywords) if (keywordHit(table, k.slice(3))) ks.push(k);
  return ks;
}

/** The dropdown's facets: trades with their sub-trades and table counts, in taxonomy order, keyword facets last.
 *  Trades with no table are left out unless they are the person's own (shown with 0 so "why is Flooring empty?" has
 *  an answer). */
export function tradeFacets(categoriesByTable, mine = []) {
  const count = new Map();
  for (const ks of categoriesByTable.values()) for (const k of new Set(ks)) count.set(k, (count.get(k) || 0) + 1);
  const own = new Set(mine);
  const tableCount = (keys) => [...categoriesByTable.values()].filter((ks) => ks.some((k) => keys.includes(k))).length;
  const out = [];
  for (const t of TRADES) {
    const subs = t.subs.map((s) => ({ key: key(t.id, s.id), label: s.label, count: count.get(key(t.id, s.id)) || 0, mine: own.has(key(t.id, s.id)) }))
      .filter((s) => s.count || s.mine);
    if (!subs.length) continue;
    out.push({ id: t.id, label: t.label, subs, count: tableCount(subs.map((s) => s.key)), mine: subs.some((s) => s.mine) });
  }
  for (const k of mine.filter((k) => k.startsWith("kw:"))) {
    const word = k.slice(3), label = word.replace(/\b\w/g, (c) => c.toUpperCase());
    out.push({ id: k, label, keyword: true, subs: [{ key: k, label: tx("Schedules naming “{{word}}”", { word }), count: count.get(k) || 0, mine: true }], count: count.get(k) || 0, mine: true });
  }
  return out;
}

/** Keep a table when any of its categories is selected; `null` selection means every trade. */
export function tableInTrades(categories, selected) {
  if (!selected) return true;
  return categories.some((k) => selected.has(k));
}

/** The dropdown button's words: "All trades", "My trades · Flooring, Paint", "Flooring, Paint", "4 trades", "No trades". */
export function tradeSummary(selected, facets, { mineKeys = [] } = {}) {
  if (!selected) return tx("All trades");
  if (!selected.size) return tx("No trades");
  const present = new Set(facets.flatMap((f) => f.subs.map((s) => s.key)));
  const mine = mineKeys.filter((k) => present.has(k));
  const sameAsMine = mine.length > 0 && mine.length === selected.size && mine.every((k) => selected.has(k));
  const names = facets.filter((f) => f.subs.some((s) => selected.has(s.key))).map((f) => f.label);
  const list = `${names.slice(0, 2).join(", ")}${names.length > 2 ? ` +${names.length - 2}` : ""}`;
  if (sameAsMine) return tx("My trades · {{list}}", { list });
  return names.length <= 2 ? list || tx("No trades") : `${names.length} trades`;
}

/** The file name an export gets: one table's title, else "schedules-<n>". */
export function exportFileName(tables) {
  const list = Array.isArray(tables) ? tables : [];
  const slug = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60);
  if (list.length === 1) return `${slug(tableTitleText(list[0])) || "schedule"}.csv`;
  return `schedules-${list.length}.csv`;
}
