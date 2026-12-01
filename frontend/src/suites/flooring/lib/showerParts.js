// SHOWER / TUB SURROUND PARTS — the Schluter bill of materials for every surround on the job,
// read off the shared wall model (lib/wallModel.js) instead of re-deriving the wall.
//
// Based on the Tread shower prototype (Kentucky-ai/tread, tread-standalone-app @8fc808c):
// schluterSystem.js (showerSystemParts — tray, drain, board or membrane, KERDI-BAND LF, KERECK
// corners, seals, curb, benches, thin-set) and schluterCatalog.js (codes, coverage, sizes). Its
// domain rules are kept and cited line by line. What changed:
//   * The wall comes from the model: inside corners, the tub / pan line, niche rims, curb and
//     bench arrises are the model's EDGES (the same list the elevation draws and the trim
//     profiles price), so the band, the corners and the trim can never describe different walls.
//   * Trim is #367's profile assignment — the family from the documents first, else a Decision —
//     with the stick CUT PLAN and the corner / end pieces the family actually sells (Tread had one
//     "trim LF" figure per surround).
//   * Nothing is guessed, and the parts FOLLOW WHAT THE BID ALREADY CARRIES.
//     The waterproofing SYSTEM (and product) is, in order: the estimator's pick → the condition's
//     own build-up row → the PROJECT's own build-up rows anywhere in the job for that scope (a
//     surround / wall-tile condition's membrane row, e.g. a liquid membrane named on a unit
//     wall-tile condition) → what the documents name (cited) → the playbook standard (KERDI fabric)
//     carried as option A of a Decision. The project's rows beat the playbook.
//   * LIQUID-applied membranes are a system of their own: gallons = SF ÷ coverage (the project's
//     row first, else the cited product data sheet), plus the pre-treat band at corners and coves
//     where the product's data sheet calls for it; reinforcing fabric only where the data sheet
//     requires it or the bid / documents name it. The parts list switches by system (no
//     KERDI-BAND / KERECK / KERDI-SEAL / ALL-SET on a liquid job). Nothing is invented: no coverage
//     → the gallons wait on the data sheet and say so.
//   * A prefab (tray, curb, bench, niche insert, shelf) is listed only when the documents or the
//     estimator name it.
//   * No prices. Codes, coverage and quantities only; the catalog feed prices them in the app.
//   * Job-wide rounding: rolls, packs and bags are bought once for the job (CLAUDE.md
//     "containers round ONCE across the job"), not once per shower.
//
// Pure. scripts/test_showerparts.mjs.
import { EDGE_KINDS, familyLabel, familyBuysSticks, stickPlan, SCHLUTER_STICK_FT, PROFILE_FAMILIES } from "./wallProfiles.js";
import { guessMembranePreset, membranePreset } from "./membranes.js";
import { penetrationsOf, SURROUND_KINDS } from "./surround.js";

// ── catalog: codes + coverage / sizes (Schluter USA 2026-04-01 list via Tread; no prices) ──────
// where the codes below come from — printed on the installer sheet as the catalog's own citation
export const PARTS_CODE_SOURCE = "Schluter USA 2026-04-01 list";
const kerdi200 = membranePreset("kerdi_200");
// KERDI 200 in the 39" width Tread used (the roll engine's preset carries every size)
export const KERDI_ROLLS = (kerdi200?.rolls || []).filter((r) => r.width_in === 39).map((r) => ({ code: r.code, desc: `KERDI 200 membrane ${r.label || r.code}`, cov: r.sf }));
export const KERDI_BAND = [
  { code: "KEBA100/125/5M", desc: "KERDI-BAND 5\" × 16'5\"", cov: 16 + 5 / 12 },
  { code: "KEBA100/125/10M", desc: "KERDI-BAND 5\" × 32'10\"", cov: 32 + 10 / 12 },
  { code: "KEBA100/125", desc: "KERDI-BAND 5\" × 98'5\"", cov: 98 + 5 / 12 },
  { code: "KEBA100/125/300", desc: "KERDI-BAND 5\" × 984'", cov: 984 },
];
export const KERDI_BOARD_WALL = { code: "KB1212202440", desc: "KERDI-BOARD 1/2\" × 48\" × 96\"", cov: 32 };
export const KERDI_BOARD_2IN = { code: "KB506252440", desc: "KERDI-BOARD 2\" × 24-1/2\" × 96\" (custom bench / curb)", cov: 16.3 };
export const KERECK = {
  inside: { code: "KERECK/FI2", desc: "KERDI-KERECK inside corner 90° (2-pack)", per: 2 },
  outside: { code: "KERECK/FA2", desc: "KERDI-KERECK outside corner 90° (2-pack)", per: 2 },
  bench135: { code: "KERSB135KLR", desc: "KERDI-KERECK 135° bench corner kit (L+R)", per: 1 },
};
export const KERDI_SEAL = {
  valve: { code: "KMSMV235/114", desc: "KERDI-SEAL-MV mixing-valve seal 4-1/2\"" },
  pipe: { code: "KMS172/12", desc: "KERDI-SEAL-PS pipe seal 1/2\"" },
};
export const SET_BOND = { code: "SETA50G", desc: "Schluter ALL-SET thin-set to bond the KERDI (50 lb bag)", coverageSf: 50 };
export const KERDI_CURB = [
  { code: "KBSC115150970", desc: "KERDI-BOARD-SC curb 38\" × 6\" × 4-1/2\"", len_in: 38 },
  { code: "KBSC1151501220", desc: "KERDI-BOARD-SC curb 48\" × 6\" × 4-1/2\"", len_in: 48 },
  { code: "KBSC1151501524", desc: "KERDI-BOARD-SC curb 60\" × 6\" × 4-1/2\"", len_in: 60 },
];
export const KERDI_BENCH = [
  { code: "KBSB410TA", desc: "KERDI-BOARD-SB bench 16\" × 16\" triangular", w_in: 16, d_in: 16, h_in: 20, shape: "corner" },
  { code: "KBSB610TA", desc: "KERDI-BOARD-SB bench 24\" × 24\" triangular", w_in: 24, d_in: 24, h_in: 20, shape: "corner" },
  { code: "KBSB290970RA", desc: "KERDI-BOARD-SB bench 11-1/2\" × 38\" rectangular", w_in: 38, d_in: 11.5, h_in: 20, shape: "rect" },
  { code: "KBSB4101220RA", desc: "KERDI-BOARD-SB bench 16\" × 48\" rectangular", w_in: 48, d_in: 16, h_in: 20, shape: "rect" },
];
export const KERDI_TRAYS = {
  center: [[36, 36, "KST915BF"], [38, 38, "KST965BF"], [48, 48, "KST1220BF"], [38, 60, "KST965/1525"], [48, 60, "KST1220/1525"], [48, 72, "KST1220/1830"], [60, 60, "KST1525"], [72, 72, "KST1830"]],
  offset: [[38, 60, "KST965/1525S"]],
  "linear-center": [[39, 39, "KSLT1000"], [48, 48, "KSLT1220"], [55, 55, "KSLT1395"]],
  "linear-perimeter": [[39, 39, "KSLT1000S"], [48, 48, "KSLT1220S"], [36, 55, "KSLT915/1395S"], [55, 55, "KSLT1395S"], [36, 72, "KSLT915/1830S"], [38, 76, "KSLT965/1930S"]],
};
export const KERDI_DRAIN_POINT = { code: "KD2FLKABS", desc: "KERDI-DRAIN flange kit 2\" ABS (grate finish per the documents)" };
export const KERDI_LINE_LENGTHS_IN = [20, 24, 28, 32, 36, 40, 44, 48, 52, 56, 60, 64, 68, 72];

const r2 = (v) => Math.round((Number(v) || 0) * 100) / 100;
const pos = (v) => Math.max(0, Number(v) || 0);

/** Fewest rolls covering `need`, then the least left over — Tread picked the cheapest; the
 *  catalog carries no price, so the choice is by quantity. Returns [{ ...roll, qty }]. */
export function coverRolls(need, rolls) {
  if (!(need > 1e-9) || !rolls.length) return [];
  const bySize = rolls.slice().sort((a, b) => a.cov - b.cov);
  const one = bySize.find((r) => r.cov + 1e-9 >= need);
  if (one) return [{ ...one, qty: 1 }];
  const big = bySize[bySize.length - 1];
  const n = Math.floor(need / big.cov);
  const rem = need - n * big.cov;
  if (!(rem > 1e-9)) return [{ ...big, qty: n }];
  // the remainder: one more big roll, or k of one smaller size, or k of a size + the smallest
  // roll covering what is left — the least left over wins, then the fewest rolls
  const opts = [[{ r: big, k: 1 }]];
  for (const s of bySize.slice(0, -1)) {
    opts.push([{ r: s, k: Math.ceil(rem / s.cov - 1e-9) }]);
    const k = Math.floor(rem / s.cov), left = rem - k * s.cov;
    const t = bySize.find((x) => x.cov + 1e-9 >= left);
    if (k > 0 && left > 1e-9 && t) opts.push([{ r: s, k }, { r: t, k: 1 }]);
  }
  // each extra roll has to save at least a smallest roll's worth of material to be worth buying
  // (46 × 16'5" band rolls to save 230 LF over one more 984' roll is not an order anyone places)
  const pen = bySize[0].cov;
  const cost = (o) => o.reduce((m, x) => m + x.k * x.r.cov, 0) - rem + pen * o.reduce((m, x) => m + x.k, 0);
  opts.sort((a, b) => cost(a) - cost(b));
  const merged = new Map();
  if (n) merged.set(big.code, { ...big, qty: n });
  for (const { r, k } of opts[0]) merged.set(r.code, { ...r, qty: (merged.get(r.code)?.qty || 0) + k });
  return [...merged.values()].sort((a, b) => b.cov - a.cov);
}
export function pickTray(wIn, dIn, drain = "center") {
  const list = (KERDI_TRAYS[drain] || KERDI_TRAYS.center).map(([w, h, code]) => ({ w, h, code }));
  const fits = (t) => (wIn <= t.w + 0.01 && dIn <= t.h + 0.01) || (wIn <= t.h + 0.01 && dIn <= t.w + 0.01);
  const ok = list.sort((a, b) => a.w * a.h - b.w * b.h).find(fits);
  return ok ? { ...ok, desc: `KERDI-SHOWER tray ${ok.w}" × ${ok.h}"` } : { ...list[list.length - 1], desc: "KERDI-SHOWER tray (largest stock)", note: "the shower is larger than the biggest stock tray — field-build the pan" };
}
export function pickCurb(lenIn) {
  const ok = KERDI_CURB.find((c) => c.len_in >= lenIn - 0.01);
  return ok ? { ...ok } : { ...KERDI_CURB[KERDI_CURB.length - 1], note: "opening wider than 60\" — two curbs or field-build" };
}

// ── the documents: which waterproofing system / prefab each mention names ─────────────────────
const MENTION_RULES = [
  ["niche", /KERDI[-\s]?BOARD[-\s]?SN|DESIGN[-\s]?NICHE|KERDI[-\s]?BOARD[-\s]?NICHE/],
  ["bench", /KERDI[-\s]?BOARD[-\s]?SB/],
  ["curb", /KERDI[-\s]?BOARD[-\s]?SC/],
  ["tray", /KERDI[-\s]?SHOWER[-\s]?(?:TRAY|T|ST|LT|LTS|SC)?\b|KERDI[-\s]?TRAY/],
  ["drain_linear", /KERDI[-\s]?LINE/],
  ["drain_point", /KERDI[-\s]?DRAIN/],
  ["board", /KERDI[-\s]?BOARD(?![-\s]?(?:SN|SB|SC|ZSA|NICHE))/],
  ["band", /KERDI[-\s]?BAND/],
  ["kereck", /KERECK/],
  ["seal", /KERDI[-\s]?SEAL/],
  ["membrane", /\bKERDI(?:[-\s]?200|[-\s]?DS)?\b(?![-\s]?(?:BOARD|BAND|DRAIN|LINE|SHOWER|SEAL|FIX|KERECK|TRAY))/],
  ["liquid", /AQUA[\s-]?DEFENSE|HYDRO[\s-]?BAN|REDGARD|RED[\s-]GARD|MAPELASTIC|LIQUID[-\s]APPLIED (?:WATERPROOF|MEMBRANE)|FLUID[-\s]APPLIED (?:WATERPROOF|MEMBRANE)/],
  ["backer", /CEMENTITIOUS BACKER|CEMENT(?:ITIOUS)? (?:BACKER )?BOARD|\bC\.?B\.?U\.?\b|DUROCK|HARDIBACKER|WONDERBOARD/],
  ["shelf", /SCHL[UÜ]TER[^.;|]{0,40}SHELF|SHELF[-\s]?[ENW]\b|CORNER SHELF[^.;|]{0,20}WAVE|WAVE[^.;|]{0,20}CORNER SHELF/],
];
const up = (s) => String(s || "").toUpperCase().replace(/[’`]/g, "'");
/** One document sentence → the shower-system parts it names ([] when none). */
export function classifyPartMention(text) {
  const t = up(text);
  return MENTION_RULES.filter(([, re]) => re.test(t)).map(([k]) => k);
}
// ── liquid-applied membranes: what each product's own data sheet says (cited, never invented) ──
// Only products whose data sheet has been read are listed; any other liquid product takes its
// coverage from the project's own build-up row, else its gallons wait on the data sheet.
export const LIQUID_PRODUCTS = [
  { key: "aquadefense", re: /AQUA[\s-]?DEFENSE/i, name: "MAPEI Mapelastic AquaDefense",
    // "Packaging and Approximate Coverage — Pail: 1 U.S. gal. … 60 sq. ft. (5.57 m2) [Coverage (per 2 coats)]"
    coverageSfPerGal: 60, coats: 2,
    // "Pre-treat cracks, corners and coves (floor/wall intersections) — Apply Mapelastic AquaDefense liquid
    //  6" (15 cm) on both sides of cracks, corners and coves … Apply a second coat" (then the main area,
    //  "including previously coated areas", gets its two coats)
    pretreatWidthFt: 1,
    // "MAPEI's Reinforcing Fabric is available but optional for use on coves, corners and field application."
    fabric: "optional",
    pailsGal: [1, 3.5, 5],
    cite: "MAPEI Mapelastic AquaDefense technical data sheet, edition June 9, 2025 (MK 3002103): coverage 60 sq. ft. per U.S. gal. per 2 coats; pre-treat corners and coves 6\" each side, two coats; Reinforcing Fabric optional; pails 1 / 3.5 / 5 gal" },
];
export const liquidProductOf = (text) => LIQUID_PRODUCTS.find((p) => p.re.test(String(text || ""))) || null;
// a reinforcement for a LIQUID membrane (never a carpet seam tape or a KERDI-BAND — those are other systems)
const FABRIC_RE = /REINFORCING FABRIC|MAPEBAND|WATERPROOF(?:ING)?[\s-]+(?:FABRIC|MESH|BAND)|MEMBRANE (?:FABRIC|MESH)|(?:AQUA[\s-]?DEFENSE|REDGARD|RED[\s-]GARD|HYDRO[\s-]?BAN|MAPELASTIC)[^|;]{0,30}(?:FABRIC|MESH|BAND)/i;

const SYSTEM_OF = { membrane: "KERDI", board: "KERDI-BOARD", liquid: "LIQUID", backer: "BACKER" };
export const SYSTEMS = {
  KERDI: { label: "Schluter KERDI membrane (sheet)", waterproof: true, schluter: true },
  "KERDI-BOARD": { label: "Schluter KERDI-BOARD (waterproof board)", waterproof: true, schluter: true },
  LIQUID: { label: "Liquid-applied waterproofing membrane", waterproof: true, schluter: false },
  NONE: { label: "No membrane — backer + bond coat as drawn", waterproof: false, schluter: false },
};

// a waterproofing build-up row → its system (null for a labor row or anything that names none)
const WP_ROW_RE = /KERDI|WATERPROOF|AQUA[\s-]?DEFENSE|REDGARD|RED[\s-]GARD|HYDRO[\s-]?BAN|MAPELASTIC|LIQUID[-\s]APPLIED/i;
export function systemOfRow(row) {
  const item = row?.item || "";
  if (!row || row.role === "labor") return null;
  if (/KERDI[-\s]?BOARD/i.test(item)) return "KERDI-BOARD";
  if (guessMembranePreset(item) === "kerdi_200" || /KERDI(?![-\s]?BOARD)/i.test(item)) return "KERDI";
  if (classifyPartMention(item).includes("liquid") || liquidProductOf(item)) return "LIQUID";
  return null;
}
// a condition's waterproofing rows the estimator stands behind (a pencil row not yet accepted is not the estimator's answer)
function wpRows(cond) {
  return (cond?.buildup || []).filter((b) => b && !(b.origin?.reviewed === false && b.origin?.op === "add")
    && (b.role === "membrane" || b.roll_profile || WP_ROW_RE.test(b.item || "")) && systemOfRow(b));
}
const SURROUND_SCOPE_RE = /\bTUB\b|SHOWER|SURROUND|ALCOVE/i;
const WALL_TILE_CLASSES = new Set(["wall", "wall_tile", "thin_brick"]);
// the liquid product a row names: coverage from the ROW first (what the bid carries), else the data sheet
function liquidOf(row, extra = {}) {
  const tds = liquidProductOf(row?.item);
  const rowCov = Number(row?.coverage) > 0 && /^(gal|gallon|gallons)$/i.test(String(row?.unit || "gal")) ? Number(row.coverage) : null;
  const cov = rowCov || tds?.coverageSfPerGal || null;
  const from = rowCov ? `the build-up row's coverage (${rowCov} SF/gal${tds && tds.coverageSfPerGal === rowCov ? ` — the data sheet's ${tds.coverageSfPerGal} SF/gal for ${tds.coats} coats` : tds ? `; the data sheet says ${tds.coverageSfPerGal} SF/gal for ${tds.coats} coats` : ""})`
    : tds ? `the data sheet (${tds.coverageSfPerGal} SF/gal for ${tds.coats} coats)` : "";
  return { item: row?.item || "", name: tds?.name || row?.item || "Liquid-applied membrane", coverage: cov, coverageFrom: from, coats: tds?.coats || null,
    pretreatWidthFt: tds?.pretreatWidthFt || 0, fabric: tds?.fabric || null, pailsGal: tds?.pailsGal || null, tdsCite: tds?.cite || "", ...extra };
}

// the waterproofing system one condition's surrounds use, and where that answer came from:
// estimator → this condition's rows → the project's rows for that scope → documents → playbook (a Decision)
function systemFor(cond, surrounds, mentions, conditions = []) {
  const own = surrounds.map((s) => s.spec?.waterproofing).find(Boolean);
  if (own && SYSTEMS[own]) return { system: own, source: "estimator", cites: [] };
  for (const row of wpRows(cond)) {
    const sys = systemOfRow(row);
    return { system: sys, source: "buildup", cites: [{ ref: `build-up row "${row.item}"` }], ...(sys === "LIQUID" ? { product: liquidOf(row) } : {}) };
  }
  // the PROJECT's own rows for that scope (the parts follow what the bid already carries):
  // surround conditions first, then any wall-tile condition; one system across them is the answer,
  // two different ones are a conflict for the Decision
  const others = (conditions || []).filter((c) => c && c.id !== cond?.id);
  const tiers = [others.filter((c) => SURROUND_SCOPE_RE.test(`${c.finish_tag || ""} ${c.name || ""}`)),
    others.filter((c) => WALL_TILE_CLASSES.has(c.labor_class || "") && !SURROUND_SCOPE_RE.test(`${c.finish_tag || ""} ${c.name || ""}`))];
  for (const tier of tiers) {
    const found = new Map();
    for (const c of tier) for (const row of wpRows(c)) {
      const sys = systemOfRow(row);
      if (!found.has(sys)) found.set(sys, { row, cond: c });
    }
    if (found.size === 1) {
      const [[sys, { row, cond: c }]] = [...found];
      return { system: sys, source: "project", cites: [{ ref: `the bid's own build-up row "${row.item}" on ${c.finish_tag || c.id}` }], ...(sys === "LIQUID" ? { product: liquidOf(row, { onTag: c.finish_tag || c.id }) } : {}) };
    }
    if (found.size > 1) return { system: null, source: "decision", conflict: [...found.keys()], fromRows: [...found.values()], backer: [], cites: [...found.values()].map(({ row, cond: c }) => ({ ref: `build-up row "${row.item}" on ${c.finish_tag || c.id}` })) };
  }
  const named = new Map();
  for (const m of mentions) for (const k of m.parts) if (SYSTEM_OF[k]) {
    if (!named.has(SYSTEM_OF[k])) named.set(SYSTEM_OF[k], []);
    named.get(SYSTEM_OF[k]).push(m);
  }
  const waterproof = [...named.keys()].filter((k) => k !== "BACKER");
  if (waterproof.length === 1) {
    const m0 = named.get(waterproof[0])[0];
    return { system: waterproof[0], source: "document", cites: named.get(waterproof[0]), ...(waterproof[0] === "LIQUID" ? { product: liquidOf({ item: `${m0.text || ""}` }) } : {}) };
  }
  return { system: null, source: "decision", conflict: waterproof.length > 1 ? waterproof : null, backer: named.get("BACKER") || [], cites: [...named.values()].flat() };
}
export const SYSTEM_SOURCE_LABEL = { estimator: "the estimator's pick", buildup: "this condition's build-up", project: "the bid's own build-up rows", document: "the documents", decision: "the playbook standard (carried — a decision)" };

// an edge's LF on one wall, by kind (× nothing — per copy)
const lfOf = (w, kinds, pred = () => true) => w.edges.filter((e) => kinds.includes(e.kind) && pred(e)).reduce((n, e) => n + e.lengthFt, 0);

/**
 * The whole job's surround parts.
 *   model:      buildWallModel(...) output
 *   conditions: canvas conditions (build-up rows name a system; multiplier = copies)
 *   mentions:   GET /canvas/wall-profile-sources mentions (the documents)
 *   onlyWalls:  optional wall ids to limit to (the builder previews one)
 * → { surrounds: [...], lines: [...], decisions: [...], trims: [...], systems: {condId: …} }
 * A wall is a surround when the builder made it (wall.surround) or its tag / label says
 * tub / shower / surround (a hand-traced U).
 */
export function surroundParts({ model, conditions = [], mentions = [], onlyWalls = null, bandWastePct = 10 }) {
  const cById = new Map((conditions || []).map((c) => [c.id, c]));
  const docs = (mentions || []).map((m) => ({ ...m, parts: classifyPartMention(`${m.text || ""} ${m.row_text || ""}`) })).filter((m) => m.parts.length);
  const SURROUND_RE = /\bTUB\b|SHOWER|SURROUND/i;
  const walls = (model?.walls || []).filter((w) => (!onlyWalls || onlyWalls.includes(w.id))
    && (w.surround || SURROUND_RE.test(`${w.label} ${w.faces.map((f) => f.cond?.finish_tag || "").join(" ")}`)));
  const surrounds = [];
  const byCond = new Map();
  for (const w of walls) {
    const f0 = w.faces[0];
    const condId = f0?.run.condId;
    const spec = w.surround || { kind: /SHOWER/i.test(`${w.label} ${f0?.cond?.finish_tag || ""}`) ? "shower" : "tub" };
    const copies = f0?.copies || 1;
    const s = { wall: w, spec, copies, condId };
    surrounds.push(s);
    if (!byCond.has(condId)) byCond.set(condId, []);
    byCond.get(condId).push(s);
  }
  // one system per condition (a condition is one finish: one waterproofing answer); conditions the
  // documents leave open in the SAME way share one question (every unit type's tub asks once)
  const systems = {};
  const decisions = [];
  const groups = new Map();
  const cite = (m) => ({ ...(m.sheet_id ? { sheet_id: m.sheet_id } : {}), ...(m.bbox_norm ? { bbox_norm: m.bbox_norm } : {}), text: String(m.text || "").slice(0, 240), ref: m.ref || "" });
  for (const [condId, list] of byCond) {
    const cond = cById.get(condId);
    const res = systemFor(cond, list, docs, conditions);
    systems[condId] = res;
    if (res.source !== "decision") continue;
    const key = `${(res.conflict || []).join("/")}|${(res.backer || []).map((m) => m.id || m.ref).join(",")}`;
    if (!groups.has(key)) groups.set(key, { res, conds: [], sf: 0 });
    const g = groups.get(key);
    g.conds.push(condId);
    g.sf += list.reduce((n, s) => n + s.wall.faces.reduce((m, f) => m + f.tiledSf, 0) * s.copies, 0);
    systems[condId] = { ...res, system: "KERDI", carried: true };
  }
  for (const g of groups.values()) {
    const { res } = g;
    const tags = g.conds.map((c) => cById.get(c)?.finish_tag || c);
    const why = res.conflict ? `${res.fromRows ? "The bid's own build-up rows carry" : "The documents name"} ${res.conflict.map((k) => SYSTEMS[k].label).join(" and ")}.`
      : res.backer.length ? "The documents show a cementitious backer and name no waterproofing membrane, and no build-up row on the job carries one."
        : "No build-up row on the job, spec section, legend or detail names a waterproofing system for these surrounds.";
    decisions.push({
      id: `surround-wp:${g.conds.join(",")}`, kind: "waterproofing", conditions: g.conds, sf: r2(g.sf),
      body: {
        title: `Waterproofing behind the surround tile — ${tags.length > 3 ? `${tags.slice(0, 3).join(", ")} +${tags.length - 3}` : tags.join(", ")}`,
        context: `${why} ${r2(g.sf)} SF of surround tile on ${tags.join(", ")} (all copies). Carried: KERDI fabric as the default — change it here if the documents or your company's standard say otherwise.`,
        options: [
          { key: "A", label: SYSTEMS.KERDI.label, detail: "carried default for surround tile", citations: (res.fromRows || []).filter((x) => systemOfRow(x.row) === "KERDI").map((x) => ({ ref: `build-up row "${x.row.item}" on ${x.cond.finish_tag || x.cond.id}` })) },
          { key: "B", label: SYSTEMS.LIQUID.label, detail: "", citations: [...(res.fromRows || []).filter((x) => systemOfRow(x.row) === "LIQUID").map((x) => ({ ref: `build-up row "${x.row.item}" on ${x.cond.finish_tag || x.cond.id}` })), ...docs.filter((m) => m.parts.includes("liquid")).slice(0, 3).map(cite)] },
          { key: "C", label: SYSTEMS["KERDI-BOARD"].label, detail: "board in place of the backer", citations: docs.filter((m) => m.parts.includes("board")).slice(0, 3).map(cite) },
          { key: "D", label: SYSTEMS.NONE.label, detail: "the drawings' backer, no membrane", citations: res.backer.slice(0, 3).map(cite) },
        ],
        citations: res.cites.slice(0, 4).map(cite), recommended: "A", carried: "A", audience: "estimator", rank: 0, relates_to: { conditions: g.conds },
      },
    });
  }
  const docHas = (k) => docs.filter((m) => m.parts.includes(k));

  // ── per surround ──
  const jobNeed = { membraneSf: 0, bandLf: 0, boardPanels: 0, kereckIn: 0, kereckOut: 0, bench135: 0, valves: 0, pipes: 0, bondSf: 0, liquid: {} };
  // a reinforcing fabric the bid itself carries (any condition's row) — listed with a liquid system
  const fabricRows = (conditions || []).flatMap((c) => (c.buildup || []).filter((b) => b && b.role !== "labor" && FABRIC_RE.test(b.item || "")));
  const jobLines = [];
  const push = (arr, line) => { if (line.qty > 0) arr.push(line); };
  for (const s of surrounds) {
    const { wall: w, spec, copies } = s;
    const sys = systems[s.condId] || { system: null };
    const sysDef = SYSTEMS[sys.system] || null;
    const carried = !!sys.carried;
    const faceSf = w.faces.reduce((n, f) => n + f.tiledSf, 0);
    const curbSf = w.curbs.reduce((n, c) => n + (c.sf || 0), 0);
    const ponySf = (w.ponies || []).reduce((n, p) => n + p.sf.total, 0);
    const wallSf = faceSf + curbSf + ponySf;
    const H = Math.max(...w.faces.map((f) => f.h));
    // band LF, component by component (Tread's rule, off the model's edges)
    const band = {
      pan: lfOf(w, ["bottom_tub", "bottom_floor"]),                                   // the tub / pan joint
      corners: lfOf(w, ["inside_corner"]),                                              // every inside corner, full height
      niches: w.faces.reduce((n, f) => n + (f.niches || []).reduce((m, x) => m + (x.w > 0 && x.h > 0 ? 2 * (x.w + x.h) : 0), 0), 0),
      curb: w.curbs.reduce((n, c) => n + (c.lengthFt > 0 ? c.lengthFt + 2 * c.heightFt : 0), 0),
      benches: w.faces.reduce((n, f) => n + (f.benches || []).reduce((m, b) => {
        if (!(b.w > 0)) return m;
        if (b.product) return m + 2 * b.w + 2 * b.h;                                    // prefab: its contact seams
        if (b.corner) return m + 2 * Math.hypot(b.w, b.d) + 2 * b.h;
        return m + (2 * b.w + 2 * b.d + 2 * b.h) + (b.w + 2 * b.h);                    // custom box joints + wall/pan seam
      }, 0), 0),
      ponies: (w.ponies || []).reduce((n, p) => n + 2 * p.lengthFt + p.ends.filter((e) => e !== "butt").length * p.heightFt, 0),
      seams: 0,
    };
    if (sys.system === "KERDI-BOARD") {
      const run = w.lengthFt;
      band.seams = Math.floor(run / 4) * H + (H > 8 ? run : 0);                         // 4'-wide panels; a course joint over 8'
    }
    const bandNet = sysDef?.schluter ? Object.values(band).reduce((n, v) => n + v, 0) : 0;
    const insideCorners = w.joints.filter((j) => j.kind === "inside").length;
    let outside = 0;
    outside += w.curbs.filter((c) => c.sf).length * 2;
    for (const f of w.faces) for (const b of f.benches || []) { if (b.corner) continue; outside += b.product ? 1 : 2; }
    for (const p of w.ponies || []) outside += 1 + (p.dryFace ? 1 : 0);
    const bench135 = w.faces.reduce((n, f) => n + (f.benches || []).filter((b) => b.corner && b.product).length, 0);
    const pen = penetrationsOf(spec);
    const lines = [];
    let liquid = null;
    const src = sys.source === "decision" ? "decision" : sys.source;
    if (sysDef?.schluter) {
      if (sys.system === "KERDI") push(lines, { group: "Walls", code: "KERDI200", desc: "KERDI 200 membrane (+10% lap, Tread)", qty: r2(wallSf * 1.1), unit: "sf", source: src, carried });
      if (sys.system === "KERDI-BOARD") push(lines, { group: "Walls", code: KERDI_BOARD_WALL.code, desc: KERDI_BOARD_WALL.desc, qty: Math.ceil((wallSf - 1e-6) / KERDI_BOARD_WALL.cov), unit: "panel", source: src, carried });
      push(lines, { group: "Band", code: "KERDI-BAND", desc: `KERDI-BAND 5" — ${Object.entries(band).filter(([, v]) => v > 0.01).map(([k, v]) => `${k} ${r2(v)}`).join(" + ")} LF`, qty: r2(bandNet), unit: "lf", source: src, carried });
      push(lines, { group: "Corners", code: KERECK.inside.code, desc: "KERECK inside corners (pieces)", qty: insideCorners, unit: "ea", source: src, carried });
      push(lines, { group: "Corners", code: KERECK.outside.code, desc: "KERECK outside corners (pieces)", qty: outside, unit: "ea", source: src, carried });
      push(lines, { group: "Corners", code: KERECK.bench135.code, desc: KERECK.bench135.desc, qty: bench135, unit: "kit", source: src, carried });
      push(lines, { group: "Seals", code: KERDI_SEAL.valve.code, desc: KERDI_SEAL.valve.desc, qty: pen.valves, unit: "ea", source: pen.derived ? "derived" : "estimator", carried, note: pen.derived ? (spec.kind === "tub" ? "a tub: 1 valve" : "1 valve") : "" });
      push(lines, { group: "Seals", code: KERDI_SEAL.pipe.code, desc: KERDI_SEAL.pipe.desc, qty: pen.pipes, unit: "ea", source: pen.derived ? "derived" : "estimator", carried, note: pen.derived ? (spec.kind === "tub" ? "a tub: shower arm + spout" : "shower arm") : "" });
    } else if (sys.system === "LIQUID") {
      // a liquid membrane: the whole tiled area, plus the pre-treat band at every change of plane
      // (the model's own edges: the tub / pan line = the cove, inside corners, niche rims, curb,
      // bench and pony seams) where the product's data sheet calls for one; gallons by coverage
      const prod = sys.product || liquidOf({ item: "" });
      const planeLf = band.pan + band.corners + band.niches + band.curb + band.benches + band.ponies;
      const pretreatSf = prod.pretreatWidthFt ? planeLf * prod.pretreatWidthFt : 0;
      const gal = prod.coverage ? (wallSf + pretreatSf) / prod.coverage : null;
      liquid = { prod, planeLf, pretreatSf, gal };
      push(lines, { group: "Walls", code: "", desc: `${prod.name} — ${r2(wallSf)} SF${prod.coats ? `, ${prod.coats} coats` : ""}`, qty: gal != null ? r2(gal) : r2(wallSf), unit: gal != null ? "gal" : "sf", source: src, carried,
        note: gal != null ? `÷ ${prod.coverageFrom}` : "coverage not stated on the bid's row and no data sheet on file — gallons wait on the product data sheet" });
      if (pretreatSf > 0) push(lines, { group: "Pre-treat", code: "", desc: `${prod.name} pre-treat at corners and coves — ${r2(planeLf)} LF × ${r2(prod.pretreatWidthFt * 12)}" wide`, qty: gal != null ? r2(pretreatSf / prod.coverage) : r2(pretreatSf), unit: gal != null ? "gal" : "sf", source: "data sheet", carried, note: prod.tdsCite });
      const fabricNamed = fabricRows.length || docs.some((m) => FABRIC_RE.test(m.text || ""));
      if (prod.fabric === "required" || fabricNamed) push(lines, { group: "Fabric", code: "", desc: `${fabricRows[0]?.item || "Reinforcing fabric"} at changes of plane (corners and coves)`, qty: r2(planeLf), unit: "lf", source: fabricRows.length ? "project" : prod.fabric === "required" ? "data sheet" : "document", carried });
    }
    // prefab parts — only where the documents or the estimator name them
    if (spec.kind === "shower" && spec.pan?.kind === "tile" && (docHas("tray").length || spec.pan?.product)) {
      const wIn = pos(spec.back_ft) * 12, dIn = pos(spec.fixture?.depth_ft || spec.left_ft || spec.right_ft) * 12;
      const tray = pickTray(wIn, dIn, spec.drain || "center");
      push(lines, { group: "Pan", code: tray.code, desc: tray.desc, qty: 1, unit: "ea", source: spec.pan?.product ? "estimator" : "document", note: tray.note || "" });
      const linear = String(spec.drain || "").startsWith("linear");
      if (linear || docHas("drain_linear").length) {
        const L = KERDI_LINE_LENGTHS_IN.filter((x) => x <= wIn + 0.01).pop() || KERDI_LINE_LENGTHS_IN[0];
        push(lines, { group: "Drain", code: `KL1AR19EB${L * 2.5}`, desc: `KERDI-LINE ${L}" linear drain`, qty: 1, unit: "ea", source: "document" });
      } else push(lines, { group: "Drain", code: KERDI_DRAIN_POINT.code, desc: KERDI_DRAIN_POINT.desc, qty: 1, unit: "ea", source: docHas("drain_point").length ? "document" : "estimator" });
    }
    for (const c of w.curbs) if (c.sf && (c.product || docHas("curb").length)) {
      const pc = pickCurb(c.lengthFt * 12);
      push(lines, { group: "Curb", code: pc.code, desc: pc.desc, qty: 1, unit: "ea", source: c.product ? "estimator" : "document", note: pc.note || "" });
    }
    for (const f of w.faces) for (const b of f.benches || []) if (b.product) {
      const std = KERDI_BENCH.find((x) => x.code === b.product);
      push(lines, { group: "Bench", code: std?.code || b.product, desc: std?.desc || b.product, qty: 1, unit: "ea", source: "estimator" });
    } else if (b.w > 0 && sysDef?.schluter && !b.corner) {
      const boardSf = b.w * b.d + b.w * b.h + 2 * b.d * b.h;
      push(lines, { group: "Bench", code: KERDI_BOARD_2IN.code, desc: `${KERDI_BOARD_2IN.desc} — custom bench ${r2(boardSf)} SF`, qty: Math.ceil(boardSf / KERDI_BOARD_2IN.cov - 1e-9), unit: "panel", source: src, carried });
    }
    for (const f of w.faces) for (const n of f.niches || []) if (n.product || docHas("niche").length) {
      push(lines, { group: "Niche", code: n.product || "KERDI-BOARD-SN", desc: `niche insert ${r2(n.w * 12)}" × ${r2(n.h * 12)}" (size per the documents)`, qty: 1, unit: "ea", source: n.product ? "estimator" : "document" });
    }
    for (const a of spec.accessories || []) push(lines, { group: "Accessory", code: a.code || "", desc: a.label || "", qty: pos(a.qty) || 1, unit: "ea", source: a.source ? "document" : "estimator", note: a.note || a.source || "" });
    const bondSf = sysDef?.schluter ? (sys.system === "KERDI" ? wallSf : 0) + bandNet * (5 / 12) : 0;
    surrounds[surrounds.indexOf(s)] = { ...s, name: w.name, kind: spec.kind, sheet: w.sheet_id, tiledSf: r2(wallSf), heightFt: r2(H), runFt: r2(w.lengthFt),
      band: Object.fromEntries(Object.entries(band).map(([k, v]) => [k, r2(v)])), bandLf: r2(bandNet), insideCorners, outsideCorners: outside, system: sys.system, systemSource: sys.source, carried, lines,
      ...(liquid ? { liquid: { product: liquid.prod.name, item: liquid.prod.item, coverage: liquid.prod.coverage, coverageFrom: liquid.prod.coverageFrom, planeLf: r2(liquid.planeLf), pretreatSf: r2(liquid.pretreatSf), gal: liquid.gal != null ? r2(liquid.gal) : null } } : {}),
      systemCites: sys.cites || [] };
    if (liquid) {
      const k = liquid.prod.name;
      const j = (jobNeed.liquid[k] ||= { prod: liquid.prod, sf: 0, pretreatSf: 0, gal: 0, planeLf: 0, source: sys.source, carried, fabricLf: 0 });
      j.sf += wallSf * copies; j.pretreatSf += liquid.pretreatSf * copies; j.planeLf += liquid.planeLf * copies;
      if (liquid.gal != null) j.gal += liquid.gal * copies; else j.gal = null;
    }
    // job need, × copies
    if (sys.system === "KERDI") jobNeed.membraneSf += wallSf * 1.1 * copies;
    if (sys.system === "KERDI-BOARD") jobNeed.boardPanels += Math.ceil((wallSf - 1e-6) / KERDI_BOARD_WALL.cov) * copies;
    jobNeed.bandLf += bandNet * copies;
    if (sysDef?.schluter) {
      jobNeed.kereckIn += insideCorners * copies; jobNeed.kereckOut += outside * copies; jobNeed.bench135 += bench135 * copies;
      jobNeed.valves += pen.valves * copies; jobNeed.pipes += pen.pipes * copies;
    }
    jobNeed.bondSf += bondSf * copies;
    for (const l of lines) if (["Pan", "Drain", "Curb", "Bench", "Niche", "Accessory", "Fabric"].includes(l.group))
      jobLines.push({ ...l, qty: r2(l.qty * copies) });
  }

  // ── the job's order: rolls / packs / bags bought once ──
  const anyCarried = surrounds.some((s) => s.carried);
  const kerdiSrc = surrounds.find((s) => s.system === "KERDI" || s.system === "KERDI-BOARD")?.systemSource || "";
  const order = [];
  for (const r of coverRolls(jobNeed.membraneSf, KERDI_ROLLS)) order.push({ group: "Walls", code: r.code, desc: `${r.desc} (${r.cov} SF)`, qty: r.qty, unit: "roll", source: kerdiSrc, carried: anyCarried, need: `${r2(jobNeed.membraneSf)} SF incl. 10% lap` });
  if (jobNeed.boardPanels) order.push({ group: "Walls", code: KERDI_BOARD_WALL.code, desc: KERDI_BOARD_WALL.desc, qty: jobNeed.boardPanels, unit: "panel", source: kerdiSrc, carried: anyCarried });
  const bandOrder = jobNeed.bandLf * (1 + bandWastePct / 100);
  for (const r of coverRolls(bandOrder, KERDI_BAND)) order.push({ group: "Band", code: r.code, desc: r.desc, qty: r.qty, unit: "roll", source: kerdiSrc, carried: anyCarried, need: `${r2(jobNeed.bandLf)} LF + ${bandWastePct}%` });
  if (jobNeed.kereckIn) order.push({ group: "Corners", code: KERECK.inside.code, desc: KERECK.inside.desc, qty: Math.ceil(jobNeed.kereckIn / 2), unit: "pack", source: kerdiSrc, carried: anyCarried, need: `${jobNeed.kereckIn} corners` });
  if (jobNeed.kereckOut) order.push({ group: "Corners", code: KERECK.outside.code, desc: KERECK.outside.desc, qty: Math.ceil(jobNeed.kereckOut / 2), unit: "pack", source: kerdiSrc, carried: anyCarried, need: `${jobNeed.kereckOut} corners` });
  if (jobNeed.bench135) order.push({ group: "Corners", code: KERECK.bench135.code, desc: KERECK.bench135.desc, qty: jobNeed.bench135, unit: "kit", source: kerdiSrc, carried: anyCarried });
  if (jobNeed.valves) order.push({ group: "Seals", code: KERDI_SEAL.valve.code, desc: KERDI_SEAL.valve.desc, qty: jobNeed.valves, unit: "ea", source: "derived", carried: anyCarried });
  if (jobNeed.pipes) order.push({ group: "Seals", code: KERDI_SEAL.pipe.code, desc: KERDI_SEAL.pipe.desc, qty: jobNeed.pipes, unit: "ea", source: "derived", carried: anyCarried });
  if (jobNeed.bondSf > 0) order.push({ group: "Thin-set", code: SET_BOND.code, desc: SET_BOND.desc, qty: Math.ceil(jobNeed.bondSf / SET_BOND.coverageSf - 1e-9), unit: "bag", source: kerdiSrc, carried: anyCarried, need: `${r2(jobNeed.bondSf)} SF of bond` });
  // liquid membranes: gallons bought once for the job (the data sheet's pails when it lists them)
  for (const j of Object.values(jobNeed.liquid)) {
    const totalSf = j.sf + j.pretreatSf;
    if (j.gal != null) {
      const gal = Math.ceil(j.gal - 1e-9);
      const pails = j.prod.pailsGal ? coverRolls(j.gal, j.prod.pailsGal.map((g) => ({ code: `${g} gal`, cov: g }))) : [];
      order.push({ group: "Walls", code: "", desc: `${j.prod.name} — liquid waterproofing, ${j.prod.coats ? `${j.prod.coats} coats` : "as carried"}`, qty: gal, unit: "gal", source: j.source, carried: j.carried,
        need: `${r2(j.sf)} SF + ${r2(j.pretreatSf)} SF pre-treat (${r2(j.planeLf)} LF of corners and coves) = ${r2(totalSf)} SF ÷ ${j.prod.coverageFrom}${pails.length ? ` · pails: ${pails.map((x) => `${x.qty} × ${x.code}`).join(" + ")}` : ""}` });
    } else order.push({ group: "Walls", code: "", desc: `${j.prod.name} — liquid waterproofing`, qty: r2(totalSf), unit: "sf", source: j.source, carried: j.carried, need: "coverage not stated — gallons wait on the product data sheet" });
  }
  // prefab / accessory lines, summed by code
  const byCode = new Map();
  for (const l of jobLines) {
    const k = `${l.group}|${l.code}|${l.desc}`;
    if (!byCode.has(k)) byCode.set(k, { ...l, qty: 0 });
    byCode.get(k).qty = r2(byCode.get(k).qty + l.qty);
  }
  order.push(...byCode.values());

  // ── trim: the model's profile families on these walls, sticks as a job-wide cut plan ──
  const fam = new Map();
  for (const s of surrounds) for (const e of s.wall.edges) {
    if (!EDGE_KINDS[e.kind]?.trim || !e.profile || e.profile === "SEALANT") continue;
    if (!fam.has(e.profile)) fam.set(e.profile, { family: e.profile, label: familyLabel(e.profile), lf: 0, pieces: [], byKind: {}, carried: false, sources: new Set() });
    const t = fam.get(e.profile);
    t.lf += e.lengthFt * s.copies;
    t.byKind[e.kind] = (t.byKind[e.kind] || 0) + e.lengthFt * s.copies;
    for (let i = 0; i < s.copies; i++) t.pieces.push(e.lengthFt);
    if (e.carried) t.carried = true;
    if (e.profileSource) t.sources.add(e.profileSource);
  }
  const trims = [...fam.values()].map((t) => {
    const plan = familyBuysSticks(t.family) ? stickPlan(t.pieces, SCHLUTER_STICK_FT) : null;
    const junctions = { in_turn: 0, out_turn: 0, inplane: 0, end: 0 };
    for (const s of surrounds) for (const j of s.wall.junctions || []) if (j.family === t.family) junctions[j.kind] += j.copies;
    const def = PROFILE_FAMILIES[t.family] || {};
    const pieces = {};
    let mitred = 0;
    for (const [k, n] of Object.entries(junctions)) { if (!n) continue; if (def.pieces?.[k]) pieces[def.pieces[k]] = (pieces[def.pieces[k]] || 0) + n; else mitred += n; }
    return { family: t.family, label: t.label, lf: r2(t.lf), byKind: Object.fromEntries(Object.entries(t.byKind).map(([k, v]) => [k, r2(v)])),
      sticks: plan ? plan.sticks : null, naiveSticks: plan ? plan.naiveSticks : null, dropLf: plan ? r2(plan.dropFt) : null, spliced: plan ? plan.spliced : 0,
      cornerPieces: pieces, fieldMitres: mitred, carried: t.carried, sources: [...t.sources] };
  }).sort((a, b) => b.lf - a.lf);
  for (const t of trims) order.push({ group: "Trim", code: t.family, desc: `${t.label} — ${t.lf} LF, cut plan`, qty: t.sticks ?? t.lf, unit: t.sticks != null ? "stick" : "lf", source: t.sources.join("/") || "", carried: t.carried,
    need: t.sticks != null ? `ceil(LF ÷ 8'2½") = ${t.naiveSticks}; drop ${t.dropLf} LF` : "" });

  const totals = {
    surrounds: surrounds.reduce((n, s) => n + s.copies, 0),
    tiledSf: r2(surrounds.reduce((n, s) => n + s.tiledSf * s.copies, 0)),
    bandLf: r2(jobNeed.bandLf), membraneSf: r2(jobNeed.membraneSf), trimLf: r2(trims.reduce((n, t) => n + t.lf, 0)),
    liquidGal: Object.values(jobNeed.liquid).reduce((n, j) => (j.gal == null || n == null ? null : n + j.gal), 0) != null ? r2(Object.values(jobNeed.liquid).reduce((n, j) => n + (j.gal || 0), 0)) : null,
  };
  return { surrounds, order, trims, decisions, systems, totals };
}

/** Human label of a surround kind (for the parts table). */
export const kindLabel = (k) => SURROUND_KINDS[k]?.label || k || "surround";
