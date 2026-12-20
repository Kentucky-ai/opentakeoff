// The words a trade prints as on screen: the trade catalog's labels (backend/trade_catalog.py, kept in step by
// backend/tests/test_trade_words_parity.py). A condition's trade is an id ("doors_windows") that read as code in the
// Add condition dialog and the Takeoffs panel (doors trade check 2026-11-21). A typed trade outside the catalog prints
// as typed.
import { tx } from "../i18n/index.js";

// i18n: translate values
const TRADE_WORD_TABLE = {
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
  "general conditions": "General conditions",
  "equipment": "Equipment",
  "furnishings": "Furnishings",
  "special construction": "Special construction",
  "conveying": "Conveying",
};
export const TRADE_WORDS = Object.freeze(TRADE_WORD_TABLE);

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

// the catalogue's words by lower case, ids and labels alike ("drywall", "Drywall & Framing", "doors_windows")
const BY_LOWER = new Map([...Object.entries(TRADE_WORDS).map(([id, w]) => [id, w]), ...Object.values(TRADE_WORDS).map((w) => [w.toLowerCase(), w])]);

/** A trade or work package's label as it prints in the app's language (R13: "Flooring", "DRYWALL & FRAMING" stayed
 *  English in the canvas panel and the Estimate's trade tabs): a catalogue trade (by id or label, any case) reads
 *  through tx(); a name the company typed stays as typed. Display only: ids and stored labels never change. */
export function tradeLabelText(label) {
  const t = String(label ?? "").trim();
  const word = BY_LOWER.get(t.toLowerCase()) || BY_LOWER.get(t.toLowerCase().replace(/[_\s]+/g, " "));
  return word ? tx(word) : t;
}

/** What a trade field shows typed back to the trade it stores: a catalogue label as it prints (tradeLabelText, in the
 *  app's language) or in English is its trade id; anything else goes through tradeOfWord. The Library's assembly
 *  editor stored the picked label ("Mechanical / HVAC" saved as "mechanical / hvac", listed as "Mechanical / Hvac") and
 *  showed a recipe's id as typed ("flooring"), QA walk 2026-12-15. */
export function tradeOfLabelText(text) {
  const t = String(text ?? "").trim().toLowerCase();
  const id = t && Object.keys(TRADE_WORDS).find((k) => tradeLabelText(k).toLowerCase() === t);
  return tradeOfWord(id ? TRADE_WORDS[id] : text);
}
