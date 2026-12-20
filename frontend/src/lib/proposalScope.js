// "Fill from the scope" (BidTab.jsx): each live finish as the estimator's own proposals write it — manufacturer /
// product (else the condition's main item) and the rooms it goes in — the same words the server prints (proposal_export.scope_text). Before 2026-11-05 it
// added bare codes ("TL1", "UNASSIGNED FLOOR", "RB1 — base"); a takeoff's holding tag is never client scope.
export const TAG_KINDS = {
  CPT: "carpet", CT: "ceramic tile", TL: "tile", T: "tile", PT: "porcelain tile", PTL: "porcelain tile", WT: "wall tile",
  QT: "quarry tile", LVT: "luxury vinyl tile", LVP: "luxury vinyl plank", VCT: "vinyl composition tile", SV: "sheet vinyl",
  RF: "resilient flooring", RES: "resilient flooring", RB: "resilient base", VB: "vinyl base", TB: "tile base",
  WB: "wall base", TR: "transition", RT: "rubber tile", RS: "rubber sheet", WD: "wood flooring", EP: "epoxy flooring",
  SC: "sealed concrete",
};
// a trade code that is the material's common abbreviation ("GWB", "GWB-2": gypsum board), for a condition nothing else names
export const SPELLED = { GWB: "gypsum board", GYP: "gypsum board" };
const MAX_ROOMS = 10;
// a flooring type's code words, as the server prints them (proposal_export._FLOORING_CODE_WORDS): "lvt" is never client words
export const CODE_WORDS = { lvt: "luxury vinyl tile", vct: "vinyl composition tile", lvp: "luxury vinyl plank" };
// a flooring type that is only the item's first word: "Ceramic" alone is no item (retest 2026-12-16, item 3;
// proposal_export._FLOORING_TYPE_WORDS)
const TYPE_WORDS = { ceramic: "ceramic tile", porcelain: "porcelain tile" };
// a trade key as words ("doors_windows" → "doors & windows"), lower case as the scope line reads
const tradeWords = (t) => clean(String(t || "").replace(/_/g, " ")).replace(/^doors windows$/i, "doors & windows").toLowerCase();
// a code, not words: "WALL-1", "GWB", "LVT1" (live test #48 printed "GWB WALL-1" and "LVT lvt" as client scope)
const isCode = (s, tags) => { const t = clean(s); return !!t && (/^[A-Z]{1,6}(?:[- ]?\d+[A-Z]?)?$/.test(t) || tags.has(tagKey(t))); };
// an evidence/review note the takeoff writes for the estimator, never client words (R8: Inclusions printed "LVT Adhesive —
// not named in reviewed condition evidence"); proposal_export.client_words
export const clientWords = (s) => clean(String(s || "")
  .replace(/\s*[-–—]+\s*not named in reviewed condition evidence\s*$/i, "")
  .replace(/\s*[-–—]\s*(?:product not scheduled|sealer product not named).*$/i, "")
  .replace(/\s*\((?:[^()]*(?:not scheduled|no spec|implied by|not named)[^()]*)\)/gi, "")
  .replace(/\s*\(check\)/gi, "")).replace(/^[\s\-–—]+|[\s\-–—]+$/g, "");
// a condition's main item is its finish or material line, never a supporting row (proposal_export.MAIN_ROLES / SUPPORT_ROLES)
const MAIN_ROLES = ["finish", "base", "material"];
const SUPPORT_ROLES = new Set(["adhesive", "primer", "trim", "sundry", "labor", "prep", "protection", "membrane", "sealant",
  "weld_rod", "self_leveler", "moisture_barrier", "transition", "grout", "mortar", "sealer", "underlayment", "cushion",
  "freight", "equipment", "attic_stock"]);
// the condition's own item, as its estimate lines and build-up name it (an unpriced condition is named like a priced
// one: tester 2026-12-15, "General" and "Doors" printed for unpriced conditions): its finish line, else a base/material
// line, else a line that is no supporting row ("GWB" → "Gypsum board 5/8 in type X"); never a line named only by a tag
// or a code, never its adhesive, primer or trim, never a review note (proposal_export.main_item over the same rows)
function itemName(item, model, tags) {
  const own = [...(model?.estimate_lines || []).filter((l) => item.id && l.scope_item_ref === item.id),
    ...(item.buildup || []).filter((r) => !r.alternate)].filter((l) => clean(l.item));
  const role = (l) => String(l.role || "");
  const rows = [...MAIN_ROLES.flatMap((r) => own.filter((l) => role(l) === r)),
    ...own.filter((l) => !MAIN_ROLES.includes(role(l)) && !SUPPORT_ROLES.has(role(l)))];
  for (const r of rows) {
    const name = clientWords(r.item);
    if (name && !isCode(name, tags) && (tagKey(name) !== tagKey(item.finish_tag) || (wordy(item.finish_tag) && !codedLabel(item.finish_tag, tags)))) return name;
  }
  return "";
}

/** A tag that is a code with a duplicate's or a floor's label after it ("A-1 — Verify6 Twin", "G-1 — 2nd Floor"): lower-case
 *  letters, but no words of an item (proposal_export.coded_label; live check of c95e4050c). */
export function codedLabel(tag, tags = new Set()) {
  const t = clean(tag);
  const base = t.split(/\s+[—–]\s+|\s+-\s+/)[0].trim();
  return !!base && base !== t && isCode(base, tags);
}

// a condition named in words ("Flex duct", "Supply duct 8\"Ø": the HVAC model's, or a person's), not a code: its item
// may read the same (proposal_export.wordy)
const wordy = (tag) => /[a-z]{2}/.test(String(tag || ""));
export const tagKey = (tag) => String(tag || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
export const isUnassigned = (tag) => tagKey(tag).startsWith("UNASSIGNED");
const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();

function words(list) {
  if (list.length <= 1) return list[0] || "";
  return `${list.slice(0, -1).join(", ")} and ${list[list.length - 1]}`;
}

function scheduleProduct(row) {
  if (!row) return "";
  const parts = [];
  for (const f of ["manufacturer", "product", "color", "size"]) {
    const t = clean(row[f]);
    if (t && !parts.join(" ").toLowerCase().includes(t.toLowerCase())) parts.push(t);
  }
  return parts.join(" ") || clean(row.description);
}

// The words a drawing schedule prints for a condition Yes made from its row (the priced line's ``schedule_text``,
// backend main._with_schedule_text): a door type's "Door · A · 3' - 0" × 6' - 8"", the finish legend's "LUXURY VINYL
// PLANK" for LVP. A legend's own name before them ("Finish legend · …") says nothing of the work.
const printedName = (text) => clientWords(clean(text).replace(/^[^·]*\b(?:legend|key)\s*·\s*/i, ""));

// the luxury vinyl tag family: a finish schedule's "LVT" and the legend's "LVP" (LUXURY VINYL PLANK) are one finish
const LV_FAMILY = new Set(["LV", "LVT", "LVP", "LVF", "LVS", "LVR"]);
const codeParts = (tag) => { const m = tagKey(tag).match(/^([A-Z]+)(\d*)[A-Z]?$/); return m ? [m[1], m[2]] : null; };
/** Two finish codes that plainly name the same finish: the same code, or one tag family (LVT and LVP: luxury vinyl; LVT
 *  and LVT-1) whose numbers do not differ (proposal_export.same_finish). */
export function sameFinish(code, other) {
  const a = codeParts(code), b = codeParts(other);
  if (!a || !b) return false;
  const fam = (l) => (LV_FAMILY.has(l) ? "LV" : l);
  return fam(a[0]) === fam(b[0]) && (!a[1] || !b[1] || a[1] === b[1]);
}
/** The words a legend or schedule row prints for a finish code ({code key: words}), by its own code, else by the one
 *  finish of its tag family; {words, others}: others are the family's words when no one of them is it
 *  (proposal_export.legend_words). */
export function legendWords(code, named) {
  const k = tagKey(code);
  if (named[k]) return { words: named[k], others: [] };
  const hits = [...new Set(Object.entries(named).filter(([key, w]) => w && sameFinish(code, key)).map(([, w]) => w))];
  return hits.length === 1 ? { words: hits[0], others: [] } : { words: "", others: hits };
}
// a kind guessed from a code word ("luxury vinyl tile" for LVT) that the drawings' own words for its family do not say
const contradicts = (kind, others) => {
  const last = (clean(kind).split(" ").pop() || "").toLowerCase();
  return !!(others.length && last && !others.some((o) => String(o).toLowerCase().includes(last)));
};

/** {scope item id: the words its schedule prints}, from the priced lines (an estimate line of a condition made from a
 *  schedule row carries them). */
export function scheduleNames(priced) {
  const out = {};
  for (const l of priced?.lines || []) {
    const t = printedName(l?.schedule_text);
    if (t && l.scope_item_ref && !out[l.scope_item_ref]) out[l.scope_item_ref] = t;
  }
  return out;
}

/** The scope line for one scope item of `model`, or "" for one that is excluded, untagged or UNASSIGNED. `printed`: the
 *  words its drawing schedule prints for it (scheduleNames), the name it goes by when no product does. */
export function scopeText(item, model, printed = "") {
  const tag = clean(item?.finish_tag);
  if (!tag || item.excluded || isUnassigned(tag)) return "";
  const key = tagKey(tag);
  const row = (model?.finish_schedule || []).find((r) => tagKey(r.tag) === key);
  const prod = item.product_ref && (model?.products || []).find((p) => p.id === item.product_ref);
  const tags = new Set((model?.scope_items || []).filter((s) => !wordy(s.finish_tag)).map((s) => tagKey(s.finish_tag)).filter(Boolean));
  let product = prod ? clean(`${prod.manufacturer || ""} ${prod.name || ""}`) : "";
  if (!product || tagKey(product) === key) product = scheduleProduct(row);
  if (isCode(product, tags)) product = "";
  // the schedule's or legend's own words name it (QA 2026-12-15: doors, windows and GWB were left out with no item to
  // name them, and LVP printed as "luxury vinyl tile", the flooring type's expanded guess, where the legend says plank)
  let named = !product && printed && !isCode(printed, tags) ? printed : "";
  // nothing of its own row or its schedule's: the legend's words for the same finish (the indexer's schedule row says
  // "LVT", the legend under LVP prints LUXURY VINYL PLANK: QA 2026-12-15 still printed "Luxury vinyl tile")
  let legendOthers = [];
  if (!product && !named) {
    const legend = {};
    for (const r of model?.finish_schedule || []) {
      const w = clientWords(scheduleProduct(r)), k = tagKey(r.tag);
      if (k && w && !isCode(w, tags) && !(k in legend)) legend[k] = w;
    }
    ({ words: named, others: legendOthers } = legendWords(tag, legend));
  }
  if (named) product = named;
  const floorType = item.flooring_type && !["unknown", "other"].includes(item.flooring_type) ? item.flooring_type.replace(/_/g, " ") : "";
  const flooring = TYPE_WORDS[floorType.toLowerCase()] || floorType;
  // a flooring type's code word is a guess at the tag ("lvt" for every vinyl): the tag's own letters say more (LVP-1 plank)
  const tagged = (() => { const m = key.match(/^([A-Z]+)\d/); return (m && TAG_KINDS[m[1]]) || ""; })();
  const spelled = SPELLED[key.replace(/\d+[A-Z]?$/, "")] || "";
  const coded = CODE_WORDS[flooring.toLowerCase()];
  // with or without a number ("LVP", "LVP-2"), as proposal_export._letters_kind reads it
  const lettered = coded ? (TAG_KINDS[(key.match(/^([A-Z]+)\d*[A-Z]?$/) || [])[1]] || "") : "";
  let kind = named ? "" : item.trade ? tradeWords(item.trade) : (lettered && lettered !== coded ? lettered : coded || flooring);
  if (!kind && !named) {
    kind = clean(row?.type).replace(/-/g, " ");
    if (!kind) kind = tagged;
    if (["other", "unknown"].includes(kind) || isCode(kind, tags)) kind = "";
  }
  kind = CODE_WORDS[kind.toLowerCase()] || kind;
  if (contradicts(kind, legendOthers)) kind = "";   // "luxury vinyl tile" from the code where the legend says plank
  // no product: the condition's item names the work ("GWB Gypsum board 5/8 in"), never the bare trade ("GWB drywall")
  // (a trade's word or a flooring code's says less than the item; a finer kind such as "carpet tile" still reads)
  const name = product || !(item.trade || CODE_WORDS[flooring.toLowerCase()] || !kind) ? "" : itemName(item, model, tags);
  if (name) { product = name; kind = ""; }
  // the condition's own item names its kind more fully ("Carpet tile 24x24" for carpet tile): the item, as the proposal's
  // quantities and amounts name it (retest 2026-12-16, item 9; proposal_export `fuller`)
  if (!product && kind && !item.trade) {
    const own = itemName(item, model, tags);
    if (own && own.toLowerCase() !== kind.toLowerCase() && own.toLowerCase().includes(kind.toLowerCase())) { product = own; kind = ""; }
  }
  if (!product && item.trade && spelled) { product = spelled; kind = ""; }
  // a trade's word is no kind to add to its product ("Solid core wood door 3'-0 x 6'-8 flush doors": retest 2026-12-16)
  if (product && item.trade) kind = "";
  // a trade condition nothing names is left out: its kind is the trade's (work package's) name, and a group's name
  // ("General", "Doors") is never an inclusion (the pre-flight says why: proposal_export unnamed_scope)
  if (!product && item.trade) return "";
  const rooms = [];
  for (const b of item.measure_by || []) {
    const r = clean(b.room);
    if (r && r.toLowerCase() !== "unassigned" && !rooms.includes(r)) rooms.push(r);
  }
  if (!rooms.length) {
    for (const id of item.room_ids || []) {
      const r = (model?.rooms || []).find((x) => x.id === id);
      const label = r ? clean(`${r.name || ""} ${r.number || ""}`) : "";
      if (label && !rooms.includes(label)) rooms.push(label);
    }
  }
  const shown = rooms.slice(0, MAX_ROOMS);
  const areas = rooms.length ? words(rooms.length > MAX_ROOMS ? [...shown, `${rooms.length - MAX_ROOMS} more`] : shown) : clean(row?.location);
  let what = clientWords(product || kind);
  if (product && kind && !product.toLowerCase().includes(kind.toLowerCase())) what = clientWords(`${product} ${kind}`);
  // the client reads the work, never the condition's tag (R8: "VF2-WALL Drywall & framing", "WALL-1 drywall"; tester
  // 2026-12-15: "GWB", "Flex (check)"): nothing names it, it is left out and listed (proposal_export.scope_text)
  if (!what) return "";
  const head = what[0].toUpperCase() + what.slice(1);
  return areas ? `${head}: ${areas}` : head;
}

// a duct the HVAC model could not size (hvac_model.condition_name: "Supply duct — Needs size")
const NEEDS_SIZE = /\bneeds\s+size\b/i;
/** The price leaves the scope item out (proposal_export conditions' left_out): every one of its priced lines is left out
 *  as work by others, or it is an unsized duct ("Needs size") nothing prices. Never an inclusion (tester 2026-12-15:
 *  GWB and CT left out as by others still filled Inclusions, with "— Needs size" lines no price carried). */
export function leftOut(item, priced) {
  const own = (priced?.lines || []).filter((l) => item?.id && l.scope_item_ref === item.id);
  const carried = own.some((l) => !l.by_others && Number(l.extended) > 0);
  if (own.length && own.every((l) => l.by_others || l.left_out)) return true;
  return NEEDS_SIZE.test(String(item?.finish_tag || "")) && !carried;
}

/** {lines, unassigned, unnamed, out}: the scope lines to add, how many UNASSIGNED conditions were left out (they block the
 *  client copy), and the tags of the conditions no item names (left out, never their trade's name), and
 *  the words of the scope lines the price leaves out (leftOut), lower case. */
export function scopeLines(model, priced = null) {
  const live = (model?.scope_items || []).filter((s) => !s.excluded && clean(s.finish_tag));
  // with a price, only what it carries (a dollar on one of the item's own lines, not by others), as the proposal's blank
  // Inclusions list it (proposal_export `carried`; retest 2026-12-16: Fill from the scope listed unpriced conditions)
  const carried = (s) => !priced || (priced.lines || []).some((l) => l?.scope_item_ref === s.id && !l.by_others
    && !l.responsibility_pending && typeof l.extended === "number" && l.extended > 0);
  const items = live.filter((s) => !leftOut(s, priced) && (isUnassigned(s.finish_tag) || carried(s)));
  const printed = scheduleNames(priced);
  const text = (s) => scopeText(s, model, printed[s.id] || "");
  return {
    out: [...new Set(live.filter((s) => leftOut(s, priced)).map((s) => headOf(text(s))).filter(Boolean))],
    lines: [...new Map(items.map(text).filter(Boolean).map((x) => [x.toLowerCase(), x])).values()],
    unassigned: items.filter((s) => isUnassigned(s.finish_tag)).length,
    unnamed: [...new Set(items.filter((s) => !isUnassigned(s.finish_tag) && !text(s)).map((s) => clean(s.finish_tag)))],
  };
}

const headOf = (line) => String(line || "").split(":")[0].trim().toLowerCase();   // "Gypsum board: Office 101" → its work
const listLines = (text) => String(text || "").split("\n").map((x) => x.trim()).filter(Boolean);   // BidTab splitLines
/** Fill from the scope against the inclusions field's CURRENT text (tester 2026-12-15: after the field was cleared it
 *  said "Every scope item is already on the list" — it compared with the list as last saved, not what the field held).
 *  {list, add, unchanged, typed, unassigned, unnamed}: the list to save (the field's own lines, less any line for the
 *  takeoff's UNASSIGNED FLOOR holding tag, then the scope lines not on it), what it adds, whether there is nothing to do,
 *  and the field's lines as they were (what Undo puts back). */
export function fillFromText(text, model, priced = null) {
  const typed = listLines(text);
  const { lines, unassigned, unnamed, out } = scopeLines(model, priced);
  // a line for work the price leaves out goes (proposal_export drops it from the printed Inclusions too)
  const keep = typed.filter((x) => !isUnassigned(String(x).split(" — ")[0]) && !out.includes(headOf(x)));
  const have = new Set(keep.map((x) => x.toLowerCase()));
  const add = lines.filter((x) => !have.has(x.toLowerCase()));
  return { list: [...keep, ...add], add, unchanged: !add.length && keep.length === typed.length, typed, unassigned, unnamed };
}
