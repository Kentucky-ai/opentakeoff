// A condition named by a finish code (LVT, CPT-1) priced from the Library item of that code, when the Library plainly
// has it (time-to-value 2026-12-15: the finish schedule's LVT, CPT, CT and GWB came unpriced although the Library had
// LVT-1 and CPT-1, and the estimator priced each by hand, once picking "Carpet adhesive" under "Carpet tile").
//
// The rule (backend schedule_assemblies.code_item says the same):
//   * an item or assembly whose code is the condition's code (LVT-1 and LVT-1, any case, dashes and spaces ignored);
//   * else the ONE item or assembly of its tag family whose number does not differ (lib/proposalScope.js sameFinish, as
//     the legend words: LVT and LVP are luxury vinyl, LVT and LVT-1 one finish, LVT-1 and LVP-2 never);
//   * several candidates, or one sold in a unit the condition is not measured in (a carpet item by the EA on an area),
//     are an offer, never a guess; nothing at all is null.
// What it attaches is the material alone: labor stays an offer (founder rule: labor rates are offered, never applied by
// themselves). Kept free of the translator and of the page, so scripts/test_library_code_price.mjs runs it in Node.
import { listAssembly, LIST_PREFIX } from "./assemblies.js";
import { sameFinish, tagKey } from "./proposalScope.js";

const UNIT_FAMILY = { sf: "area", sy: "area", sq: "area", m2: "area", lf: "linear", m: "linear", ea: "count", each: "count",
  cy: "volume", cf: "volume", m3: "volume" };
const MEASURE_FAMILY = { area: "area", linear: "linear", count: "count", each: "count", volume: "volume" };
// a code, not words: LVT-1, CPT, GWB-2, PT1 (the shape sameFinish reads)
const CODE = /^[A-Z]{1,6}\d{0,4}[A-Z]?$/;

/** The code an item or assembly goes by: its code, else a name that is only a code ("LVT-1"); "" for anything else. */
export function codeOf(x) {
  const code = String(x?.code || "").trim();
  if (code && CODE.test(tagKey(code))) return code;
  // a name is a code only as one printed in capitals ("LVT-1", "GWB"), never a word ("Carpet")
  const name = String(x?.name || "").trim();
  return NAME_CODE.test(name) ? name : "";
}
const NAME_CODE = /^[A-Z]{1,6}(?:[-.]?\d{1,4}[A-Z]?)?$/;

/** The measure a Library candidate prices in: an item's unit family, an assembly's measure kind; "" when not known. */
export function unitFamily(x) {
  if (x?.components) return MEASURE_FAMILY[String(x.measure_kind || "").toLowerCase()] || "";
  return UNIT_FAMILY[String(x?.unit || "").trim().toLowerCase()] || "";
}

/**
 * The Library's price for a finish code on a condition measured as `measure` (area | linear | count).
 * `items`: the costbook's items; `assemblies`: the company assemblies (each with components).
 * → { pick: { kind: "item" | "assembly", x, how: "code" | "family" } }
 *   | { offer: [candidates], why: "several" | "unit" }
 *   | null (nothing in the Library goes by this code or its family)
 */
export function libraryCodeMatch(code, measure, items = [], assemblies = []) {
  const k = tagKey(code);
  if (!k || !CODE.test(k)) return null;
  const pool = [
    ...(assemblies || []).filter((a) => a?.id && a.components?.length).map((x) => ({ kind: "assembly", x })),
    // the material a condition is priced with: never a labor item (labor is offered, not applied)
    ...(items || []).filter((i) => i?.id && i.category !== "labor").map((x) => ({ kind: "item", x })),
  ].map((c) => ({ ...c, code: codeOf(c.x) })).filter((c) => c.code);
  const exact = pool.filter((c) => tagKey(c.code) === k);
  const found = exact.length ? exact : pool.filter((c) => sameFinish(code, c.code));
  if (!found.length) return null;
  const how = exact.length ? "code" : "family";
  if (found.length > 1) return { offer: found.map((c) => ({ ...c, how })), why: "several" };
  const [one] = found;
  const want = MEASURE_FAMILY[String(measure || "").toLowerCase()] || "";
  const unit = unitFamily(one.x);
  if (!want || !unit || unit !== want) return { offer: [{ ...one, how }], why: "unit" };
  return { pick: { kind: one.kind, x: one.x, how } };
}

/** The assembly a pick prices the condition with: an assembly as it is, a price-list item as its material alone (no
 *  labor: lib/assemblies.js listAssembly with laborId ""). */
export function pickAssembly(pick, items = [], condition = {}) {
  if (!pick) return null;
  return pick.kind === "assembly" ? pick.x : listAssembly(pick.x, items, condition, { laborId: "" });
}

/** "LVT-1 $4.25/SF": what a pick prices at, for the message after it (the item's code and unit cost). */
export function pickPriceText(pick, money = (n) => `$${Number(n).toFixed(2)}`) {
  if (!pick) return "";
  const x = pick.x, code = codeOf(x) || x.name || "";
  if (pick.kind === "assembly") return code;
  return x.unit_cost == null || x.unit_cost === "" ? code : `${code} ${money(Number(x.unit_cost))}/${String(x.unit || "ea").toUpperCase()}`;
}

/** Does a condition still wait for a price: nothing applied, and no row of its build-up priced (a cost item or a typed
 *  cost). A row a trade card measured is no price. */
export function waitsForPrice(c) {
  if (!c || c.assembly_id) return false;
  return !(c.buildup || []).some((r) => r && !r.alternate && (r.cost_item_ref || (r.unit_cost != null && r.unit_cost !== "")));
}

/** The measure a condition is priced by: its own measure kind; a flooring base run is linear, any other floor an area. */
export function priceMeasure(c) {
  if (c?.measure_kind) return String(c.measure_kind);
  return c?.flooring_type === "base" ? "linear" : "area";
}

/** The fields a library price changes on a condition, as they stand: what Undo puts back. */
export function priceFields(c) {
  return { assembly_id: c?.assembly_id, assembly_name: c?.assembly_name, assembly_rev: c?.assembly_rev, buildup: c?.buildup || [],
    trade: c?.trade, measure_kind: c?.measure_kind, params: c?.params, parameter_metadata: c?.parameter_metadata };
}

/** Undo of a library price: the condition's fields put back, unless it was priced with something else since. */
export function undoPrice(c, before, assemblyId) {
  if (!c || c.assembly_id !== assemblyId) return c;
  const out = { ...c };
  for (const [k, v] of Object.entries(before || {})) { if (v === undefined) delete out[k]; else out[k] = v; }
  return out;
}

// ── a line read by what it is (live test 2026-12-15: "Round spiral duct 8in", flex duct, a 24x24 diffuser and door
// types with their very Library item all read "needs a price": the offer matched a finish code only). What a line or a
// Library item is: its kind (round duct, a door …), its size (8in, 24x24; a door's 3068 or 3-0x6-8 as inches; a board's
// 5/8) and its type words (wood or hollow metal, solid or hollow core). The schedule's own code prices (backend
// schedule_assemblies.code_item, the Yes that makes a room finish condition) stay by code: this reads a condition that
// exists, and only offers.
const KINDS = [
  // hardware first: a lockset or a closer is no door, and one hardware item never prices another by its kind
  ["hardware", /\b(?:hardware|hdwr|lockset|locksets|hinges?|closers?|latchset|exit device|panic)\b/],
  ["flex_duct", /\bflex(?:ible)?\b[^.]*\bducts?\b|\bducts?\b[^.]*\bflex(?:ible)?\b/],
  ["round_duct", /\b(?:round|spiral)\b[^.]*\bducts?\b|\bducts?\b[^.]*\b(?:round|spiral)\b/],
  ["rect_duct", /\brect(?:angular)?\b[^.]*\bducts?\b|\bducts?\b[^.]*\brect(?:angular)?\b/],
  ["diffuser", /\bdiffusers?\b/],
  ["grille", /\bgrilles?\b/],
  ["register", /\bregisters?\b/],
  ["damper", /\bdampers?\b/],
  ["frame", /\bframes?\b|^fr\b/],
  ["window", /\b(?:windows?|wdw)\b/],
  ["door", /\bdoors?\b|^dr\b/],
  ["ceramic_tile", /\b(?:ceramic|porcelain)\s+tiles?\b|^ct\b|\bct\d*\b/],
  ["gypsum_board", /\b(?:gwb\d*|gyp(?:sum)?\.?\s+(?:wall)?board|gypsum|drywall|sheetrock)\b/],
];
const OPENINGS = new Set(["door", "window", "frame"]);
const HVAC = new Set(["flex_duct", "round_duct", "rect_duct", "diffuser", "grille", "register", "damper"]);
// a kind whose items differ by size: a line of it with no size, or an item of another size, is never priced by it
const SIZED = new Set([...OPENINGS, ...HVAC]);
// type words: two of one group that differ (a wood door, a hollow metal one) are two things
const TYPE_GROUPS = [
  [["wood", /\b(?:wood|wd)\b/], ["hm", /\b(?:hm|hollow metal|steel|stl)\b/], ["alum", /\b(?:al|alum|aluminum|aluminium)\b/],
    ["vinyl", /\bvinyl\b/], ["frp", /\b(?:frp|fiberglass)\b/]],
  [["sc", /\b(?:sc|solid core)\b/], ["hc", /\b(?:hc|hollow core)\b/]],
  [["fixed", /\bfixed\b/], ["casement", /\bcasement\b/], ["slider", /\b(?:slider|sliding)\b/], ["dh", /\b(?:dh|double hung)\b/],
    ["sh", /\b(?:sh|single hung)\b/], ["awning", /\bawning\b/]],
  [["split", /\bsplit\b/], ["welded", /\bwelded\b/], ["kd", /\b(?:kd|knock ?down)\b/]],
  [["type_x", /\btype\s*x\b/], ["mr", /\b(?:mr|moisture resistant|green ?board)\b/], ["abuse", /\babuse\b/]],
];

const lineText = (s) => String(s || "").toLowerCase().replace(/[‐-―]/g, "-").replace(/[’′]/g, "'").replace(/[”″]/g, '"');
// a code's parts read as words: DR-WD-3068 is "dr wd 3068"
const asWords = (s) => lineText(s).replace(/[-_/]+/g, " ").replace(/\s+/g, " ").trim();

// a door or window size as width x height in inches: 3068, 3-0x6-8, 3'-0" x 7'-0", 36x84
function openingSize(raw) {
  const t = lineText(raw);
  const fi = String.raw`(\d{1,2})\s*(?:'\s*-?\s*|-\s*)(\d{1,2})?\s*"?`;
  let m = t.match(new RegExp(`${fi}\\s*[x×]\\s*${fi}`));
  if (m) return `${+m[1] * 12 + +(m[2] || 0)}x${+m[3] * 12 + +(m[4] || 0)}`;
  m = t.match(/\b(\d{2,3})\s*"?\s*[x×]\s*(\d{2,3})\b/);
  if (m && +m[1] >= 18 && +m[2] >= 18) return `${+m[1]}x${+m[2]}`;
  m = t.match(/(?:^|\D)(\d)(\d)(\d)(\d)(?!\d)/);
  if (m) return `${+m[1] * 12 + +m[2]}x${+m[3] * 12 + +m[4]}`;
  return "";
}
// an HVAC size: a face or a duct WxH (either way round: a 12x10 duct is a 10x12 one turned), else a round diameter
function hvacSize(raw) {
  const t = lineText(raw);
  let m = t.match(/(\d{1,3})\s*"?\s*[x×]\s*(\d{1,3})\b/);
  if (m) return [+m[1], +m[2]].sort((a, b) => a - b).join("x");
  m = t.match(/(?:ø\s*|dia\.?\s*)(\d{1,2})\b|\b(\d{1,2})\s*(?:"|in\b|inch\b|-inch\b|in\.|ø|dia\b|diameter\b)/);
  return m ? `${+(m[1] || m[2])}in` : "";
}
// a board's thickness, a tile's face: an optional size (5/8, 12x24)
function finishSize(raw, kind) {
  const t = lineText(raw);
  if (kind === "gypsum_board") { const m = t.match(/\b(1\/4|3\/8|1\/2|5\/8|3\/4)\s*(?:"|in\b)?/); return m ? m[1] : ""; }
  const m = t.match(/(\d{1,2})\s*"?\s*[x×]\s*(\d{1,2})\b/);
  return m ? [+m[1], +m[2]].sort((a, b) => a - b).join("x") : "";
}

/** What a line or a Library item is, from its words: { kind, size, types } (kind "" when it says no kind it can be priced
 *  by). `parts`: its texts (a code, a name, a schedule row's words). */
export function lineKind(...parts) {
  const raw = parts.filter(Boolean).map(String).join(" · ");
  const w = asWords(raw);
  const hit = KINDS.find(([, re]) => re.test(w));
  let kind = hit && hit[0] !== "hardware" ? hit[0] : "";
  if (!kind && /\bducts?\b/.test(w)) {
    // a duct named by its system and its printed size (the HVAC model's "Supply duct 8"Ø", "Outside air duct 30x10"): its
    // size says round or rectangular (retest 2026-12-16: round duct was never offered its Library price)
    const s = hvacSize(raw);
    kind = !s ? "" : s.endsWith("in") ? "round_duct" : "rect_duct";
  }
  if (!kind) return { kind: "", size: "", types: {} };
  const size = OPENINGS.has(kind) ? openingSize(raw) : HVAC.has(kind) ? hvacSize(raw) : finishSize(raw, kind);
  const types = {};
  TYPE_GROUPS.forEach((group, i) => { const t = group.find(([, re]) => re.test(w)); if (t) types[i] = t[0]; });
  return { kind, size, types };
}

/** The texts a condition is read by: its tag, its name and description, the schedule row it came from. */
export const conditionTexts = (c) => [c?.finish_tag, c?.name, c?.description, c?.schedule_row?.text].filter(Boolean);
const itemTexts = (x) => [x?.code, x?.name, x?.description].filter(Boolean);

/**
 * The Library's price for a line by what it is (lineKind): the items and assemblies of the same kind, the same size (a
 * sized kind needs one on both sides) and no type word against it, ranked by the type words they share. One at the top is
 * the pick; several are an offer; another unit is an offer. → same shape as libraryCodeMatch, or { none, kind, size }
 * when nothing fits a line of a known kind, or null when the line says no kind.
 */
export function libraryKindMatch(texts, measure, items = [], assemblies = []) {
  const want = lineKind(...texts);
  if (!want.kind) return null;
  if (SIZED.has(want.kind) && !want.size) return { none: true, kind: want.kind, size: "" };
  const pool = [
    ...(assemblies || []).filter((a) => a?.id && a.components?.length).map((x) => ({ kind: "assembly", x })),
    // a price offer is a price: an item with no unit cost offers none; never a labor item
    ...(items || []).filter((i) => i?.id && i.category !== "labor" && i.unit_cost != null && i.unit_cost !== "").map((x) => ({ kind: "item", x })),
  ];
  const scored = [];
  for (const c of pool) {
    const have = lineKind(...itemTexts(c.x));
    if (have.kind !== want.kind) continue;
    if (SIZED.has(want.kind) ? have.size !== want.size : (want.size && have.size && have.size !== want.size)) continue;
    const clash = Object.keys(want.types).some((g) => have.types[g] && have.types[g] !== want.types[g]);
    if (clash) continue;
    const shared = Object.keys(want.types).filter((g) => have.types[g] === want.types[g]).length;
    scored.push({ ...c, code: codeOf(c.x), how: "kind", score: shared * 2 + (want.size && have.size === want.size ? 1 : 0) });
  }
  if (!scored.length) return { none: true, kind: want.kind, size: want.size };
  const top = Math.max(...scored.map((c) => c.score));
  const best = scored.filter((c) => c.score === top);
  if (best.length > 1) return { offer: best.map(({ score, ...c }) => c), why: "several" };
  const { score, ...one } = best[0];
  const fam = MEASURE_FAMILY[String(measure || "").toLowerCase()] || "";
  const unit = unitFamily(one.x);
  if (!fam || !unit || unit !== fam) return { offer: [one], why: "unit" };
  return { pick: { kind: one.kind, x: one.x, how: "kind" } };
}

/** A condition's Library price: by its code first (libraryCodeMatch), else by what it is (libraryKindMatch). */
export function libraryLineMatch(c, items = [], assemblies = []) {
  const measure = priceMeasure(c);
  const byCode = c?.finish_tag ? libraryCodeMatch(c.finish_tag, measure, items, assemblies) : null;
  if (byCode) return byCode;
  return libraryKindMatch(conditionTexts(c), measure, items, assemblies);
}

/**
 * Why a condition waiting for a price has no one-click offer: { why: "none", kind, size } (nothing in the Library fits a
 * line of a known kind), { why: "several", n } (pick one), { why: "unit", unit } (the one that fits is sold in another
 * unit); null when it is offered, priced, or says nothing the Library could be matched by.
 */
export function libraryOfferWhy(c, items = [], assemblies = []) {
  if (!waitsForPrice(c)) return null;
  const m = libraryLineMatch(c, items, assemblies);
  if (!m || m.pick) return null;
  if (m.none) return { why: "none", kind: m.kind, size: m.size };
  if (m.why === "several") return { why: "several", n: m.offer.length };
  return { why: "unit", unit: String(m.offer[0]?.x?.unit || "").toUpperCase() };
}

/**
 * Price files dropped after the conditions exist: each condition that waits for a price and that the Library now
 * prices plainly, by its code or by what it is (libraryLineMatch, measured as the condition is). → [{ condition, pick }]
 * in the conditions' order; offers (several, a unit mismatch) are left for the condition's Price with.
 */
export function libraryPriceOffer(conditions = [], items = [], assemblies = []) {
  const out = [];
  for (const c of conditions || []) {
    if (!waitsForPrice(c)) continue;
    const m = libraryLineMatch(c, items, assemblies);
    if (m?.pick) out.push({ condition: c, pick: m.pick });
  }
  return out;
}

/** The "Price with" value a pick or a candidate is listed under (an item "list:<id>", an assembly its id). */
export const pickValue = (p) => (p.kind === "assembly" ? p.x.id : `${LIST_PREFIX}${p.x.id}`);

const WORD_STOP = new Set(["the", "and", "for", "with", "per", "each", "fictional", "type", "new"]);
const wordsOf = (s) => new Set(asWords(s).split(/[^a-z0-9]+/).filter((w) => w.length >= 3 && !WORD_STOP.has(w)));

/**
 * "Use a company price" in the order that fits an estimate line (tester 2026-12-15: HVAC items came first for a door
 * line): by what the line is (lineKind: kind, size, type words), its code, the words it shares, and its trade. Ties keep
 * the Library's order. `row`: the line ({ item, description, finish_tag, schedule_text, trade }); `items`: the candidates;
 * `tradeOf(item)`: an item's trade ("" when not known). → the items, best first. It only orders: nothing is chosen.
 */
export function rankForLine(row, items = [], tradeOf = (x) => x?.trade || "") {
  const texts = [row?.finish_tag, row?.item, row?.description, row?.schedule_text].filter(Boolean);
  const want = lineKind(...texts), tag = tagKey(row?.finish_tag), said = wordsOf(texts.join(" ")), trade = String(row?.trade || "").toLowerCase();
  const score = (x) => {
    const have = lineKind(...itemTexts(x));
    let s = 0;
    if (want.kind && have.kind) {
      if (want.kind !== have.kind) s -= 4;
      else {
        s += 10;
        if (want.size && have.size) s += want.size === have.size ? 5 : -3;
        for (const g of Object.keys(want.types)) if (have.types[g]) s += have.types[g] === want.types[g] ? 2 : -2;
      }
    }
    if (tag && x?.code && tagKey(x.code) === tag) s += 12;
    for (const w of wordsOf(`${x?.code || ""} ${x?.name || ""}`)) if (said.has(w)) s += 1;
    const t = String(tradeOf(x) || "").toLowerCase();
    if (trade && t) s += t === trade ? 3 : -3;
    return s;
  };
  return (items || []).map((x, i) => ({ x, i, s: score(x) })).sort((a, b) => b.s - a.s || a.i - b.i).map((r) => r.x);
}
