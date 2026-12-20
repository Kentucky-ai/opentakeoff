// A condition's plain name, in words, from what it already carries: the schedule or legend words its row was made with
// (schedule_row.text: "Finish legend · LUXURY VINYL PLANK", "Door type A, 3'-0" x 6'-8""), else its main build-up item,
// else what its tag's letters plainly say (LVT: luxury vinyl tile, GWB: gypsum board), else its flooring type or trade.
// Retest 2026-12-16: the drawing hint read "Lvt · Area" and the rail listed bare codes (LVT, CPT, CT, GWB). Nothing is read
// or parsed here: the words are the condition's own (proposal_export / lib/proposalScope.js name it the same way).
import { TAG_KINDS, SPELLED, CODE_WORDS, clientWords, tagKey } from "./proposalScope.js";

const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
const MAIN_ROLES = ["finish", "base", "material"];
const SUPPORT = new Set(["adhesive", "primer", "trim", "sundry", "labor", "prep", "protection", "membrane", "sealant", "weld_rod",
  "self_leveler", "moisture_barrier", "transition", "grout", "mortar", "sealer", "underlayment", "cushion", "freight", "equipment", "attic_stock"]);

/** A code, not words: "LVT", "CPT-1", "GWB", "WALL-1" (no lower-case word in it). */
export const isCodeTag = (tag) => { const t = clean(tag); return !!t && !/[a-z]{2}/.test(t) && /^[A-Z]{1,8}(?:[- ]?\d+[A-Z]?)?$/.test(t); };

/** Sentence case: an all-caps schedule's words read as words ("LUXURY VINYL PLANK" → "Luxury vinyl plank"); a lower-case
 *  word gets its capital ("lvt" never reaches here: code words are spelled out first). */
export function sentence(s) {
  let t = clean(s);
  if (!t) return "";
  if (!/[a-z]/.test(t) && /[A-Z]{2}/.test(t)) t = t.toLowerCase();
  return t[0].toUpperCase() + t.slice(1);
}

function lettersKind(tag) {
  const m = tagKey(tag).match(/^([A-Z]+)\d*[A-Z]?$/);
  return m ? TAG_KINDS[m[1]] || SPELLED[m[1]] || "" : "";
}

function buildupName(c) {
  const rows = (c?.buildup || []).filter((r) => !r?.alternate && clean(r?.item));
  const role = (r) => String(r.role || "");
  const ordered = [...MAIN_ROLES.flatMap((x) => rows.filter((r) => role(r) === x)), ...rows.filter((r) => !MAIN_ROLES.includes(role(r)) && !SUPPORT.has(role(r)))];
  for (const r of ordered) {
    const name = clientWords(r.item);
    if (name && !isCodeTag(name) && tagKey(name) !== tagKey(c.finish_tag)) return name;
  }
  return "";
}

/** The plain name of condition `c`, sentence case, or "" when it carries no words of its own. */
export function conditionPlainName(c) {
  if (!c) return "";
  const row = c.schedule_row && typeof c.schedule_row === "object" ? c.schedule_row : null;
  const printed = clientWords(clean(row?.text).replace(/^[^·]*\b(?:legend|key)\s*·\s*/i, ""));
  if (printed && !isCodeTag(printed) && tagKey(printed) !== tagKey(c.finish_tag)) return sentence(printed);
  const item = buildupName(c);
  if (item) return sentence(item);
  const lettered = lettersKind(c.finish_tag);
  if (lettered) return sentence(lettered);
  const ft = String(c.flooring_type || "");
  if (ft && !["unknown", "other"].includes(ft)) return sentence(CODE_WORDS[ft.toLowerCase()] || ft.replace(/_/g, " "));
  const trade = String(c.trade || "").replace(/_/g, " ").replace(/^doors windows$/i, "doors & windows");
  return sentence(trade);
}

/** The name the rail shows beside a bare code ("LVT" → "Luxury vinyl tile"); "" for a tag already in words. */
export function codeSubtitle(c) {
  if (!c || !isCodeTag(c.finish_tag)) return "";
  const name = conditionPlainName(c);
  return name && tagKey(name) !== tagKey(c.finish_tag) ? name : "";
}
