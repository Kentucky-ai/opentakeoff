// Trade vocabulary for titles no specific rule names: the words of the CSI MasterFormat divisions and sections (and the
// abbreviations drawings print) mapped to the trade that prices them. Weaker than TITLE_RULES: it is used only for notes,
// legends and keynotes with no named trade, and for schedules no rule recognised, so an unseen title still lands by its words.
// Each entry is [trade, sub, words]; words are matched against the upper-cased title.
export const TRADE_VOCABULARY = [
  // Division 26, 27, 28: electrical, communications, electronic safety and security
  ["electrical", "other", /\b(ELECTRIC(AL)?|POWER|LIGHTING|LUMINAIRES?|WIRING|CONDUIT|RACEWAYS?|PANELBOARDS?|SWITCHBOARDS?|SWITCHGEAR|TRANSFORMERS?|GROUNDING|CABLES?|CABLING|TELECOM(MUNICATIONS?)?|COMMUNICATIONS?|DATA|VOICE|SIGNAL|SECURITY|ACCESS CONTROL|CCTV|PAGING|CLOCK|NURSE CALL|AUDIO ?VISUAL|LOW[- ]VOLTAGE|SPECIAL SYSTEMS|DEVICES?)\b/],
  // Division 23: heating, ventilating and air conditioning
  ["mechanical", "other", /\b(HVAC|MECHANICAL|DUCT(WORK)?|VENTILATION|EXHAUST|BOILERS?|CHILLERS?|COOLING|HEATING|REFRIGERANT|DAMPERS?|DIFFUSERS?|GRILLES?|AIR (HANDLING|DISTRIBUTION|BALANCE)|TESTING AND BALANCING|TEST (AND|&) BALANCE|FUME HOODS?)\b/],
  // Division 22: plumbing
  ["plumbing", "other", /\b(PLUMBING|DOMESTIC (WATER|HOT)|SANITARY|WASTE|VENT PIPING|GAS PIPING|WATER HEATERS?|BACKFLOW|MEDICAL GAS|DRAINAGE|PIPING|PIPE (SIZING|SCHEDULE|MATERIAL))\b/],
  // Division 21: fire suppression
  ["fire", "sprinklers", /\b(FIRE (PROTECTION|SUPPRESSION|PUMP|SPRINKLERS?)|SPRINKLERS?|STANDPIPES?|HYDRAULIC|FDC|FIRESTOP(PING)?)\b/],
  // Divisions 03, 04, 05: concrete, masonry, metals
  ["structural", "other", /\b(STRUCTURAL|CONCRETE|REBAR|REINFORC(ING|EMENT)|MASONRY|CMU|STEEL|ANCHOR (ROD|BOLT)S?|FOUNDATIONS?|FOOTINGS?|PILES?|JOISTS?|DECKING|SHEAR WALLS?|SEISMIC|SLAB|SHORING|CANOPY ENGINEERING|LINTELS?|GIRDERS?)\b/],
  // Divisions 31, 32, 33: earthwork, exterior improvements, utilities (and Division 02 existing conditions)
  ["site", "civil", /\b(SITE|CIVIL|GRADING|EARTHWORK|EROSION|SEDIMENT|PAVING|PAVEMENT|STRIPING|CURBS?|STORM (SEWER|DRAIN)|UTILIT(Y|IES)|LANDSCAP(E|ING)|PLANTING|IRRIGATION|TURF|SEEDING|SOILS?|SURVEY|TAXIWAY|RUNWAY|BMP)\b/],
  // Division 06 40: architectural woodwork
  ["casework", "casework", /\b(CASEWORK|MILLWORK|CABINET(RY|S)?|COUNTER ?TOPS?|ARCHITECTURAL WOODWORK)\b/],
  // Division 09 20: gypsum board assemblies
  ["drywall", "partitions", /\b(GYPSUM|DRYWALL|PARTITIONS?|STUD(S)?|METAL FRAMING|FURRING)\b/],
  // Division 08: openings
  ["doors", "doors", /\b(DOORS?|FRAMES?|STOREFRONT|GLAZING|WINDOWS?|HARDWARE|CURTAIN ?WALL)\b/],
  // Division 10: specialties
  ["specialties", "equipment", /\b(TOILET ACCESSOR(Y|IES)|TOILET ROOM|WASHROOM|FOOD ?SERVICE|EQUIPMENT|FURNISH(INGS|ED)|FF ?& ?E|ACCESSORY|ACCESSORIES|SIGNAGE|LOCKERS?|FIRE EXTINGUISHERS?|CORNER GUARDS?|MARKER ?BOARDS?|FLAG ?POLES?)\b/],
  // Division 09 60-90: finishes
  ["flooring", "finishes", /\b(FLOORING|CARPET|RESILIENT|VINYL TILE|TERRAZZO|FLOOR PATTERN)\b/],
  ["ceilings", "finishes", /\b(CEILINGS?|ACOUSTICAL|RCP|SOFFITS?)\b/],
  ["paint", "finishes", /\b(PAINT(ING)?|COATINGS?)\b/],
];

// Up to two trades whose vocabulary the title uses; none when the title names several unrelated disciplines (then the title is general).
export function vocabularyTrades(title) {
  const hits = TRADE_VOCABULARY.filter(([, , re]) => re.test(title));
  return hits.length && hits.length <= 2 ? hits.map(([t, s]) => `${t}:${s}`) : [];
}
