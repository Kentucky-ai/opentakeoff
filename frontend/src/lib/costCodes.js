// Standard cost codes per trade (CSI MasterFormat division numbers with plain titles), and the order a cost-code picker
// lists codes in. Pure — no React, no DOM, no fetch (scripts/test_cost_codes.mjs).
//
// A company bids its own trades: a roofing + electrical company sees its roofing (Div 07) and electrical (Div 26) codes
// first, never Flooring first because the library happened to be seeded with it; codes of other trades sit behind
// "Other divisions". The standard codes are OFFERED (one click adds one to the company's cost codes), never added on
// their own.

/** trade id (backend/trade_catalog.py) → its standard codes: [code, title]. The first is the division heading. */
export const TRADE_CODE_SETS = {
  general: [["01 00 00", "General requirements"], ["01 50 00", "Temporary facilities and controls"]],
  concrete: [["03 00 00", "Concrete"], ["03 20 00", "Concrete reinforcing"], ["03 30 00", "Cast-in-place concrete"]],
  masonry: [["04 00 00", "Masonry"], ["04 21 00", "Clay unit masonry"], ["04 22 00", "Concrete unit masonry"]],
  "structural steel": [["05 00 00", "Metals"], ["05 12 00", "Structural steel framing"], ["05 50 00", "Metal fabrications"]],
  carpentry: [["06 10 00", "Rough carpentry"], ["06 16 00", "Sheathing"]],
  "wood base": [["06 20 00", "Finish carpentry"], ["06 22 00", "Millwork"]],
  casework: [["06 41 00", "Architectural wood casework"], ["12 36 00", "Countertops"]],
  roofing: [["07 00 00", "Thermal and moisture protection"], ["07 22 00", "Roof and deck insulation"], ["07 31 00", "Shingles and shakes"],
    ["07 54 00", "Thermoplastic membrane roofing"], ["07 62 00", "Sheet metal flashing and trim"], ["07 71 00", "Roof specialties"],
    ["07 72 00", "Roof accessories"]],
  waterproofing: [["07 10 00", "Dampproofing and waterproofing"], ["07 21 00", "Thermal insulation"], ["07 27 00", "Air barriers"],
    ["07 92 00", "Joint sealants"]],
  insulation: [["07 21 00", "Thermal insulation"], ["07 22 00", "Roof and deck insulation"], ["07 21 19", "Foamed-in-place insulation"]],
  doors: [["08 00 00", "Openings"], ["08 11 13", "Hollow metal doors and frames"], ["08 14 00", "Wood doors"], ["08 71 00", "Door hardware"]],
  windows: [["08 00 00", "Openings"], ["08 50 00", "Windows"], ["08 53 00", "Plastic windows"], ["08 54 00", "Composite windows"]],
  "doors and windows": [["08 00 00", "Openings"], ["08 11 13", "Hollow metal doors and frames"], ["08 14 00", "Wood doors"],
    ["08 50 00", "Windows"], ["08 71 00", "Door hardware"]],
  siding: [["07 46 00", "Siding"], ["07 62 00", "Sheet metal flashing and trim"]],
  glazing: [["08 41 00", "Entrances and storefronts"], ["08 44 00", "Curtain wall"], ["08 80 00", "Glazing"]],
  drywall: [["09 20 00", "Plaster and gypsum board"], ["09 21 16", "Gypsum board assemblies"], ["09 22 16", "Non-structural metal framing"]],
  flooring: [["09 60 00", "Flooring"], ["09 30 00", "Tiling"], ["09 65 00", "Resilient flooring"], ["09 68 00", "Carpeting"]],
  "acoustical ceiling": [["09 51 00", "Acoustical ceilings"], ["09 53 00", "Acoustical ceiling suspension"]],
  "wall covering": [["09 72 00", "Wall coverings"]],
  paint: [["09 90 00", "Painting and coating"], ["09 91 23", "Interior painting"], ["09 91 13", "Exterior painting"]],
  specialties: [["10 00 00", "Specialties"], ["10 21 13", "Toilet compartments"], ["10 28 00", "Toilet and bath accessories"],
    ["10 44 00", "Fire protection specialties"]],
  "fire sprinkler": [["21 00 00", "Fire suppression"], ["21 13 00", "Fire-suppression sprinkler systems"]],
  plumbing: [["22 00 00", "Plumbing"], ["22 11 00", "Facility water distribution"], ["22 13 00", "Facility sanitary sewerage"],
    ["22 40 00", "Plumbing fixtures"]],
  mechanical: [["23 00 00", "Heating, ventilating and air conditioning"], ["23 31 00", "HVAC ducts and casings"],
    ["23 37 00", "Air outlets and inlets"], ["23 36 00", "Air terminal units"]],
  electrical: [["26 00 00", "Electrical"], ["26 05 33", "Raceways and boxes"], ["26 05 19", "Low-voltage conductors and cables"],
    ["26 24 16", "Panelboards"], ["26 27 26", "Wiring devices"], ["26 51 00", "Interior lighting"]],
  "low voltage": [["27 00 00", "Communications"], ["27 10 00", "Structured cabling"], ["28 10 00", "Access control"]],
  "fire alarm": [["28 46 00", "Fire detection and alarm"]],
  sitework: [["31 00 00", "Earthwork"], ["32 12 00", "Flexible paving"], ["32 16 00", "Curbs and gutters"], ["33 00 00", "Utilities"]],
  landscaping: [["32 84 00", "Planting irrigation"], ["32 90 00", "Planting"]],
  demolition: [["02 41 00", "Demolition"], ["02 41 19", "Selective demolition"]],
  "general conditions": [["01 50 00", "Temporary facilities and controls"], ["01 52 00", "Construction facilities"],
    ["01 56 00", "Temporary barriers and enclosures"], ["01 74 00", "Cleaning and waste management"]],
  equipment: [["11 00 00", "Equipment"], ["11 40 00", "Foodservice equipment"], ["11 30 00", "Residential equipment"]],
  furnishings: [["12 00 00", "Furnishings"], ["12 20 00", "Window treatments"], ["12 48 00", "Rugs and mats"]],
  "special construction": [["13 00 00", "Special construction"], ["13 34 19", "Metal building systems"]],
  conveying: [["14 00 00", "Conveying equipment"], ["14 20 00", "Elevators"]],
};

const digits = (code) => String(code || "").replace(/\D+/g, "");
const lower = (s) => String(s ?? "").trim().toLowerCase();

/**
 * The trade a MasterFormat-style code ("26 27 26", "072600", "07-54-00") belongs to, or "": the trade whose standard
 * code shares the longest leading digits (at least the division plus one more digit, or a whole division that only
 * one trade uses). `among` limits the answer to those trades (e.g. the company's).
 */
export function tradeForCode(code, among = null) {
  const d = digits(code);
  if (d.length < 2) return "";
  const allowed = among ? new Set(among.map(lower)) : null;
  let best = "", bestLen = 0;
  const divisionTrades = new Set();
  for (const [trade, set] of Object.entries(TRADE_CODE_SETS)) {
    if (allowed && !allowed.has(trade)) continue;
    for (const [c] of set) {
      const cd = digits(c);
      if (cd.slice(0, 2) === d.slice(0, 2)) divisionTrades.add(trade);
      let n = 0;
      while (n < cd.length && n < d.length && cd[n] === d[n]) n += 1;
      // a heading "07 00 00" matches only its division, never "07 5…" more closely than a real roofing code
      const meaningful = cd.slice(2).replace(/0+$/, "").length ? n : Math.min(n, 2);
      if (meaningful >= 3 && meaningful > bestLen) { best = trade; bestLen = meaningful; }
    }
  }
  if (best) return best;
  return divisionTrades.size === 1 ? [...divisionTrades][0] : "";
}

/** The catalog trade id a saved cost code's `trade` names ("Electrical" → "electrical"), else its code's trade. */
export function codeTrade(row, catalog = []) {
  const t = lower(row?.trade);
  if (t) {
    const hit = (catalog || []).find((c) => [c.id, c.label, c.trade, c.package, ...(c.aliases || [])].some((v) => lower(v) === t));
    if (hit) return hit.id;
    if (TRADE_CODE_SETS[t]) return t;
    if (t === "painting") return "paint";
    if (t === "general conditions") return "general";
  }
  return tradeForCode(row?.code);
}

/**
 * What a cost-code picker lists, in order:
 *   mine     the company's cost codes that belong to its trades (by the company's trade order, then code)
 *   offered  standard codes of the company's trades not in the library yet ({code, name, trade}) — one click adds one
 *   other    every other cost code the library holds, behind "Other divisions"
 *   order    the company's trades (catalog ids) in its own order — one picker group each
 * `current` (the selected id) is always listed, wherever it belongs.
 */
export function costCodeGroups(codes = [], companyTrades = [], catalog = []) {
  const mineTrades = (companyTrades || []).map((t) => {
    const hit = (catalog || []).find((c) => [c.id, c.label, ...(c.aliases || [])].some((v) => lower(v) === lower(t)));
    return hit?.id || lower(t);
  }).filter(Boolean);
  const order = (t) => { const i = mineTrades.indexOf(t); return i < 0 ? 999 : i; };
  const byCode = (a, b) => String(a.code || a.name || "").localeCompare(String(b.code || b.name || ""), undefined, { numeric: true });
  const tagged = (codes || []).map((c) => ({ ...c, tradeId: codeTrade(c, catalog) }));
  const mine = tagged.filter((c) => mineTrades.includes(c.tradeId)).sort((a, b) => order(a.tradeId) - order(b.tradeId) || byCode(a, b));
  const other = tagged.filter((c) => !mineTrades.includes(c.tradeId)).sort(byCode);
  const have = new Set(tagged.map((c) => digits(c.code)).filter(Boolean));
  const offered = mineTrades.flatMap((t) => (TRADE_CODE_SETS[t] || []).filter(([code]) => !have.has(digits(code)))
    .map(([code, name]) => ({ code, name, trade: t })));
  return { mine, offered, other, order: mineTrades };
}

/** The cost-code row a picked standard code becomes (backend costbook cost_codes: name, code, parent_id, trade). */
export function standardCodeRow(offer, catalog = []) {
  const label = (catalog || []).find((c) => c.id === offer.trade)?.label || offer.trade;
  return { name: offer.name, code: offer.code, parent_id: "", trade: label };
}

/** "26 27 26 · Wiring devices"; a code that only repeats its name ("flooring" · Flooring) shows the name once. */
export const codeOptionLabel = (c) => {
  const code = String(c.code || "").trim();
  const name = String(c.name || "").trim();
  const echo = code && code.toLowerCase().replace(/[-_]+/g, " ") === name.toLowerCase();
  return [echo ? "" : code, name].filter(Boolean).join(" · ") || code;
};
