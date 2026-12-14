// The words a trade prints as on screen: the trade catalog's labels (backend/trade_catalog.py, kept in step by
// backend/tests/test_trade_words_parity.py). A condition's trade is an id ("doors_windows") that read as code in the
// Add condition dialog and the Takeoffs panel (doors trade check 2026-11-21). A typed trade outside the catalog prints
// as typed.
export const TRADE_WORDS = Object.freeze({
  "general": "General",
  "flooring": "Flooring",
  "drywall": "Drywall & framing",
  "paint": "Paint",
  "acoustical ceiling": "Acoustical ceiling",
  "wall covering": "Wall covering",
  "doors": "Doors",
  "windows": "Windows",
  "doors and windows": "Doors & windows",
  "doors_windows": "Doors & windows",
  "casework": "Casework & millwork",
  "wood base": "Finish carpentry",
  "roofing": "Roofing",
  "waterproofing": "Waterproofing & insulation",
  "insulation": "Insulation",
  "concrete": "Concrete",
  "masonry": "Masonry",
  "structural steel": "Structural steel",
  "carpentry": "Rough carpentry & framing",
  "electrical": "Electrical",
  "low voltage": "Low voltage",
  "fire alarm": "Fire alarm",
  "plumbing": "Plumbing",
  "mechanical": "Mechanical / HVAC",
  "fire sprinkler": "Fire sprinkler",
  "sitework": "Site & civil",
  "landscaping": "Landscaping",
  "glazing": "Glazing & storefront",
  "siding": "Siding, soffit & fascia",
  "specialties": "Specialties",
  "demolition": "Demolition",
});

/** "doors_windows" → "Doors & windows"; a trade nobody catalogued stays as typed. */
export function tradeWord(trade) {
  const t = String(trade ?? "").trim();
  return TRADE_WORDS[t.toLowerCase()] || t;
}

/** What the person typed or picked, back to the trade id a condition stores: a catalog label ("Doors & windows") is
 *  its package trade ("doors_windows"); an id stays; anything else is a typed trade, kept lower-case. */
export function tradeOfWord(text) {
  const t = String(text ?? "").trim().toLowerCase();
  const ids = Object.keys(TRADE_WORDS).filter((id) => id === t || TRADE_WORDS[id].toLowerCase() === t);
  if (!ids.length) return t;
  const label = TRADE_WORDS[ids[0]];
  const all = Object.keys(TRADE_WORDS).filter((id) => TRADE_WORDS[id] === label);
  return all.find((id) => id.includes("_")) || (ids.includes(t) ? t : all[0]);
}
