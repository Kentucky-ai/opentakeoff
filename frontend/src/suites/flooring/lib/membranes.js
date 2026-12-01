// SHEET MEMBRANES on the roll engine: KERDI / KERDI-DS / DITRA / DITRA-XL / DITRA-PS /
// DITRA-HEAT (and any sheet membrane sold as narrow rolls) figured as a CUT PLAN, not a coverage
// row. Roll engine phase P7, FLOORS (01-roll-engine.md §2.3-F, §6a: "generalize rollgoods.js,
// don't fork it").
//
// Before this, a membrane was a build-up row with a coverage: ceil(area ÷ 323) rolls. That
// rounds the AREA to whole rolls, but a 3'3" roll is not bought by area. It is bought by the
// drops you can cut from it: lanes 3'3" wide (less the 2" lap on Kerdi), each as long as the
// room is in that direction. On a small wet area that difference is large in both directions.
//
// A MEMBRANE PROFILE rides the build-up ROW (`row.roll_profile`), because a membrane is a support
// row of a tile condition (rule 17), never the condition's finish:
//   { preset, rolls: [{ code, width_in, length_ft, sf, label }], seam_treatment: overlap | butt |
//     butt_band, overlap_in, band_at_walls, edge_in, direction, max_splices_per_drop: 0 | 1,
//     splice_treatment: lap | butt | butt_band }
// Quantities and units only — `code` is the SKU identity, never a price (the dollar-free
// roll_setup contract holds here too; prices join at the estimate layer).
//
// The figuring REUSES lib/rollgoods.js end to end: layoutRingStrips (lanes, capacity, bands),
// computeRollLayout (per-room direction + skyline nesting across rooms and ×N units, multi-roll
// with no cut spanning two rolls), seamLfForStrips (seam LF). What is membrane-specific lives
// here and nowhere else:
//   * the config: roll width from the profile, seam allowance = overlap ÷ 2 (two pieces overlap by
//     twice the allowance, TakeoffsPanel's seam note), edge = 0 (a floor sheet stops at the wall;
//     the plane change is banded), no pattern;
//   * the direction objective: LEAST ROLL AREA, not fewest lanes (directionObjective "area" in
//     computeRollLayout) — a 2" lap costs almost nothing, so seams are not what a membrane saves;
//   * STOCK ROLLS: the layout is packed against each stock length the profile lists, each physical
//     roll is then bought as the SHORTEST stock length that holds what was cut from it, and the
//     candidate ordering the fewest square feet wins, then the fewest rolls (decision D5-A: least SF,
//     prices never enter the engine). Every width the profile lists is tried the same way;
//   * END SPLICES (decision D6-B): a sheet membrane can be end-joined
//     in the field — a KERDI drop laps 2" (or butts under KERDI-BAND), a DITRA drop butts — so a
//     membrane profile allows ONE end splice per drop (`max_splices_per_drop: 1`, the preset
//     default). The drops are then also laid on ONE endless roll and that footage is cut into stock
//     rolls where it is cheapest (splicedStockRolls); the no-splice packing stays a candidate, so
//     allowing a splice never orders more. A splice is its own count and LF, never a seam. Carpet and
//     sheet vinyl never splice: lib/rollgoods.js has no splice at all, and `0` keeps a profile on the
//     never-spliced packing;
//   * FULL PIECES ("only when it saves a whole roll… we wouldn't typically install
//     tiny pieces, we want to install as full as possible"): a profile minted from a preset carries
//     `splice_rule: "full_pieces"` — the drops are laid whole on the FEWEST rolls (then least SF), and
//     a splice is taken ONLY when it takes a whole roll off that; otherwise the full-piece plan and
//     its waste stand. A spliced piece shorter than the roll is wide is a SHORT piece (a patch, not
//     a sheet): a tie-break against it, and named in the readout. A stored profile WITHOUT `splice_rule` was
//     figured before this rule and keeps "least_sf" (D5-A: least SF first) — forward only, the same
//     way a condition without `waste_default` keeps its stored waste;
//   * FLOOR PROTECTION rides the same engine: Traxx ProTexx HD board and ProTexx CP carpet film are
//     sold as narrow rolls laid in drops over the floor, butted and taped (presets below);
//   * OUTPUTS: rolls to order by size, SF ordered vs net (waste %), lap vs butt seam LF, end splices
//     (count + LF), and the KERDI-BAND LF (butt seams when banded + butt+band splices + the
//     floor/wall plane change when band_at_walls, decision D4-A). The band row buys that LF +10% then whole rolls (the consumables rule) —
//     it is an ordinary build-up row on basis band_lf; the sheet itself is a cut plan, so it
//     never gets a waste % on top.

import { computeRollLayout, assignDefaultCutPositions, seamLfForStrips, stripCutLenFt } from "./rollgoods.js";
import { baseTagOf } from "../../../lib/variants.js";

const EPS = 1e-6;

// ── roll sizes (Schluter-Systems USA price list 2026-04-01, backend/data/schluter_catalog.json:
// the size text in each item's description, e.g. KERDI200/7M "3' 3" x 23' = 75 SF"; codes are SKU
// identity, the catalog's prices never leave that gitignored feed). Nominal SF is the catalog's.
const r = (code, width_in, length_ft, sf, label) => ({ code, width_in, length_ft, sf, label });
export const MEMBRANE_PRESETS = [
  { key: "kerdi_200", label: "KERDI 200 waterproofing", seam_treatment: "overlap", overlap_in: 2, band_at_walls: true, splice_treatment: "lap",
    rolls: [r("KERDI200/5M", 39, 16 + 5 / 12, 54, `3'3" × 16'5"`), r("KERDI200/7M", 39, 23, 75, `3'3" × 23'`),
      r("KERDI200/10M", 39, 33, 108, `3'3" × 33'`), r("KERDI200/20M", 39, 66, 215, `3'3" × 66'`),
      r("KERDI200", 39, 98 + 5 / 12, 323, `3'3" × 98'5"`),
      r("KERDI200200/15M", 79, 49 + 2.5 / 12, 323, `6'7" × 49'2½"`), r("KERDI200200", 79, 98 + 5 / 12, 646, `6'7" × 98'5"`)] },
  { key: "kerdi_ds", label: "KERDI-DS vapor-retarding waterproofing", seam_treatment: "overlap", overlap_in: 2, band_at_walls: true, splice_treatment: "lap",
    rolls: [r("KERDI-DS", 39, 98 + 5 / 12, 323, `3'3" × 98'5"`)] },
  { key: "ditra", label: "DITRA uncoupling", seam_treatment: "butt", overlap_in: 0, band_at_walls: false, splice_treatment: "butt",
    rolls: [r("DITRA5M", 39, 16 + 5 / 12, 54, `3'3" × 16'5"`), r("DITRA150", 39, 45.75, 150, `3'3" × 45'9"`),
      r("DITRA30M", 39, 98 + 5 / 12, 323, `3'3" × 98'5"`)] },
  { key: "ditra_xl", label: "DITRA-XL uncoupling", seam_treatment: "butt", overlap_in: 0, band_at_walls: false, splice_treatment: "butt",
    rolls: [r("DITRA-XL/175", 39, 53.25, 175, `3'3" × 53'3"`)] },
  { key: "ditra_ps", label: "DITRA-PS (peel & stick)", seam_treatment: "butt", overlap_in: 0, band_at_walls: false, splice_treatment: "butt",
    rolls: [r("DITRAPS110", 38.75, 34 + 0.75 / 12, 110, `3'2¾" × 34'¾"`), r("DITRAPS25M", 38.75, 83 + 4 / 12, 269, `3'2¾" × 83'4"`)] },
  { key: "ditra_heat", label: "DITRA-HEAT", seam_treatment: "butt", overlap_in: 0, band_at_walls: false, splice_treatment: "butt",
    rolls: [r("DH512M", 38.625, 41 + 10.75 / 12, 134.5, `3'2⅝" × 41'10¾"`)] },
  { key: "ditra_heat_ps", label: "DITRA-HEAT-PS", seam_treatment: "butt", overlap_in: 0, band_at_walls: false, splice_treatment: "butt",
    rolls: [r("DHPS512M", 39, 41 + 1 / 12, 134.5, `3'3" × 41'1"`)] },
  { key: "ditra_heat_duo", label: "DITRA-HEAT-DUO", seam_treatment: "butt", overlap_in: 0, band_at_walls: false, splice_treatment: "butt",
    rolls: [r("DHD810M", 38.625, 33 + 6.5 / 12, 108, `3'2⅝" × 33'6½"`)] },
  { key: "ditra_heat_duo_ps", label: "DITRA-HEAT-DUO-PS", seam_treatment: "butt", overlap_in: 0, band_at_walls: false, splice_treatment: "butt",
    rolls: [r("DHDPS810M", 39, 33, 108, `3'3" × 33'`)] },
  // FLOOR PROTECTION: sizes and SKUs copied from accepted estimate rows, never guessed — "Traxx ProTexx
  // HD 42mm surface protection 38" x 100' roll (TRAPSP-4238)" at 316.7 SF/roll, "Traxx ProTexx CP
  // Carpet Mask 24" x 200' carpet film (TRAPCP-24200)" at 400 SF/roll. One size
  // each is the only size bought. Board and film are butted and taped, never lapped or banded. The
  // thinner ProTexx MD / LT rolls get NO preset: the thinner rolls are not used.
  { key: "protexx_hd", label: "Floor protection — Traxx ProTexx HD", seam_treatment: "butt", overlap_in: 0, band_at_walls: false, splice_treatment: "butt",
    rolls: [r("TRAPSP-4238", 38, 100, 316.7, `38" × 100'`)] },
  { key: "protexx_cp", label: "Carpet film — Traxx ProTexx CP", seam_treatment: "butt", overlap_in: 0, band_at_walls: false, splice_treatment: "butt",
    rolls: [r("TRAPCP-24200", 24, 200, 400, `24" × 200'`)] },
];
// How a spliced drop is chosen (`roll_profile.splice_rule`):
//   full_pieces  whole drops on the fewest rolls; splice ONLY when it takes a whole roll off that
//                (every profile minted from a preset since 2026-09-27);
//   least_sf     D5-A/D6-B as first built: least SF first, a splice wins on any SF saving (a stored
//                profile that does not say — it was figured this way and keeps its number).
export const SPLICE_RULES = ["full_pieces", "least_sf"];
export function spliceRuleOf(profile) {
  return SPLICE_RULES.includes(profile?.splice_rule) ? profile.splice_rule : "least_sf";
}
// The shortest piece a splice may leave, in feet: the profile's `min_piece_in`, else the roll's
// width. A piece shorter than the sheet is wide is a patch — the "tiny piece" nobody installs; at one
// width it is still a square sheet a setter can lay flat and lap/butt like any other drop.
export function minPieceFtOf(profile, widthIn) {
  const v = Number(profile?.min_piece_in);
  return (Number.isFinite(v) && v >= 0 ? v : Number(widthIn) || 0) / 12;
}
// KERDI-BAND (the band row's purchase unit — LF per roll): 5" × 16'5" / 32'10" / 98'5" / 984'
// (KEBA100/125/5M, /10M, KEBA100/125, /300). The band row carries one as its coverage.
export const KERDI_BAND_ROLLS_LF = [16 + 5 / 12, 32 + 10 / 12, 98 + 5 / 12, 984];
// The build-up row the membrane plan's "+ band row" button adds — CATALOG data, like the presets
// above: the product lives here, never in the panel's chrome (the button and its title are generic).
export const BAND_ROW = {
  item: `Schluter KERDI-BAND 5" (98'5" roll)`, role: "membrane", unit: "roll", basis: "band_lf",
  coverage: Math.round(KERDI_BAND_ROLLS_LF[2] * 1000) / 1000, waste_pct: 0.1, sundry: true, spec: "", roll_lf_text: "98'5″",
};
export const SEAM_TREATMENTS = ["overlap", "butt", "butt_band"];
// how an END SPLICE is made (D6-B): lap = the next roll's piece laps over by the profile's lap
// (KERDI 2"); butt = butted, nothing over it (DITRA); butt_band = butted with KERDI-BAND over it
export const SPLICE_TREATMENTS = ["lap", "butt", "butt_band"];

export function membranePreset(key) { return MEMBRANE_PRESETS.find((p) => p.key === key) || null; }
// Which preset a row's name reads as — only to PRE-FILL the profile when the estimator ticks "figure as
// rolls"; the stored profile is what figures. Longest names first (DITRA-HEAT-DUO-PS before DITRA).
export function guessMembranePreset(item) {
  const s = String(item || "").toUpperCase().replace(/[\s_]+/g, "-");
  // floor protection: only the rolls in use (HD board, CP carpet film) — never ProTexx MD / LT
  if (/TRAPSP-?4238|PROTEXX-?HD/.test(s)) return "protexx_hd";
  if (/TRAPCP|PROTEXX-?CP|CARPET-?MASK/.test(s)) return "protexx_cp";
  if (/DITRA-?HEAT-?DUO-?PS/.test(s)) return "ditra_heat_duo_ps";
  if (/DITRA-?HEAT-?DUO/.test(s)) return "ditra_heat_duo";
  if (/DITRA-?HEAT-?PS/.test(s)) return "ditra_heat_ps";
  if (/DITRA-?HEAT/.test(s)) return "ditra_heat";
  if (/DITRA-?PS/.test(s)) return "ditra_ps";
  if (/DITRA-?XL/.test(s)) return "ditra_xl";
  if (/DITRA/.test(s)) return "ditra";
  if (/KERDI-?DS/.test(s)) return "kerdi_ds";
  if (/KERDI/.test(s) && !/BAND|KERECK|FIX|BOARD|DRAIN/.test(s)) return "kerdi_200";
  return null;
}
// A fresh profile from a preset: every stock size of the product, its seam method, band rule.
export function membraneProfileFromPreset(key) {
  const p = membranePreset(key) || MEMBRANE_PRESETS[0];
  return { preset: p.key, rolls: p.rolls.map((x) => ({ ...x })), seam_treatment: p.seam_treatment,
    overlap_in: p.overlap_in, band_at_walls: p.band_at_walls, edge_in: 0, direction: "auto",
    max_splices_per_drop: 1, splice_treatment: p.splice_treatment || "lap", splice_rule: "full_pieces" };
}
// End splices a drop may take (D6-B): the profile's own `max_splices_per_drop` (0 or 1 — a value
// above 1 reads as 1: one end joint per drop is the rule, the packer never makes two); a profile
// that does not say reads 1 when it is a membrane preset, else 0 (a custom sheet is never spliced
// unless the estimator says so).
export function maxSplicesOf(profile) {
  const v = profile?.max_splices_per_drop;
  if (typeof v === "number" && Number.isFinite(v)) return v >= 1 ? 1 : 0;
  return membranePreset(profile?.preset) ? 1 : 0;
}
// How a splice is made: the profile's `splice_treatment`, else what its seams do (overlap → lap).
export function spliceTreatmentOf(profile) {
  if (SPLICE_TREATMENTS.includes(profile?.splice_treatment)) return profile.splice_treatment;
  return profile?.seam_treatment === "butt" ? "butt" : profile?.seam_treatment === "butt_band" ? "butt_band" : "lap";
}
// The length a LAP splice adds to the piece on the next roll: the profile's lap (KERDI 2"); a
// lapped splice on a profile whose seams butt (overlap_in 0) laps Schluter's 2".
export function spliceLapFt(profile) {
  if (spliceTreatmentOf(profile) !== "lap") return 0;
  const o = Number(profile?.overlap_in);
  return (o > 0 ? o : 2) / 12;
}
// The rolls a stored profile lists, sanitized (a bad size is dropped, never guessed).
export function profileRolls(profile) {
  return (Array.isArray(profile?.rolls) ? profile.rolls : [])
    .map((x) => ({ code: String(x.code || ""), width_in: Number(x.width_in), length_ft: Number(x.length_ft),
      sf: Number(x.sf) > 0 ? Number(x.sf) : Math.round((Number(x.width_in) / 12) * Number(x.length_ft) * 100) / 100,
      label: x.label || `${ftIn(Number(x.width_in) / 12)} × ${ftIn(Number(x.length_ft))}` }))
    .filter((x) => x.width_in > 0 && x.length_ft > 0);
}
export function ftIn(ft) {
  let f = Math.floor(ft + EPS), i = Math.round((ft - f) * 12 * 2) / 2;
  if (i >= 12) { f += 1; i = 0; }
  return i ? `${f}'${String(i).replace(".5", "½")}"` : `${f}'`;
}

// The rollgoods config a profile lays lanes with, at one roll width.
export function membraneConfig(profile, widthIn, packLenFt) {
  const seam = SEAM_TREATMENTS.includes(profile?.seam_treatment) ? profile.seam_treatment : "overlap";
  const overlap = seam === "overlap" ? Math.max(0, Number(profile?.overlap_in) || 0) : 0;
  const edge = Math.max(0, Number(profile?.edge_in) || 0);
  return {
    rollWidthFt: widthIn / 12, rollLengthFt: packLenFt || 0,
    seamAllowanceIn: overlap / 2, wallOverageIn: edge, doorwayOverageIn: edge,
    direction: profile?.direction === "ns" || profile?.direction === "ew" ? profile.direction : "auto",
    patternRepeatLengthIn: 0, patternRepeatWidthIn: 0, patternMatch: "straight", patternMatchScope: "all",
    onePieceToRollWidth: true,
    // least roll area first (not fewest lanes) — see computeRollLayout
    directionObjective: "area",
  };
}

function ringPerimeterFt(ring) {
  let p = 0;
  for (let i = 0; i < ring.length; i++) { const a = ring[i], b = ring[(i + 1) % ring.length]; p += Math.hypot(b.x - a.x, b.y - a.y); }
  return p;
}

// STOCK ROLLS for one nested layout. `strips` were nested against `packLenFt` (their rollIndex
// says which physical roll each came off). Every roll but the last is full of cuts and is bought
// as the SHORTEST stock length that holds what was cut from it. The LAST roll is where the tail
// lands, so its cuts are re-nested against each SHORTER stock length too (recursively, so a tail
// can itself split): a 17-drop tail that half-fills a 98'5" roll can be a 66' + a 23'. The cheapest
// in SF wins, then the fewest rolls. A drop longer than every stock length (never on a floor this
// engine has seen) takes whole longest rolls and flags `oversize` — this packing never splices (the
// spliced packing is splicedStockRolls below).
function downsize(group, usedFt, asc) {
  const hit = asc.find((x) => x.length_ft >= usedFt - EPS);
  if (hit) return { picks: [{ stock: hit, usedFt, cuts: group.length }], oversize: false };
  const longest = asc[asc.length - 1];
  const n = Math.ceil(usedFt / longest.length_ft - EPS);
  return { picks: Array.from({ length: n }, () => ({ stock: longest, usedFt: usedFt / n, cuts: group.length })), oversize: true };
}
function packRolls(strips, packLenFt, widthFt, asc) {
  const own = strips.map((s) => ({ ...s }));
  assignDefaultCutPositions(own, widthFt, null, packLenFt);
  const byRoll = new Map();
  for (const s of own) { const k = s.rollIndex || 0; if (!byRoll.has(k)) byRoll.set(k, []); byRoll.get(k).push(s); }
  const idx = [...byRoll.keys()].sort((a, b) => a - b);
  const used = (k) => byRoll.get(k).reduce((m, s) => Math.max(m, (s.cutX || 0) - k * packLenFt + stripCutLenFt(s)), 0);
  const picks = [];
  let oversize = false;
  for (const k of idx.slice(0, -1)) { const d = downsize(byRoll.get(k), used(k), asc); picks.push(...d.picks); oversize = oversize || d.oversize; }
  const lastK = idx[idx.length - 1];
  const tail = byRoll.get(lastK);
  let best = downsize(tail, used(lastK), asc);
  const cost = (ps) => ps.reduce((n, p) => n + p.stock.sf, 0);
  const longestCut = Math.max(...tail.map(stripCutLenFt));
  for (const L2 of [...new Set(asc.map((x) => x.length_ft))].filter((L) => L < packLenFt - EPS && L >= longestCut - EPS).sort((a, b) => b - a)) {
    const sub = packRolls(tail.map((s) => ({ ...s, cutX: null, cutY: null, rollIndex: 0 })), L2, widthFt, asc);
    if (cost(sub.picks) < cost(best.picks) - EPS || (Math.abs(cost(sub.picks) - cost(best.picks)) <= EPS && sub.picks.length < best.picks.length)) best = sub;
  }
  picks.push(...best.picks);
  return { picks, oversize: oversize || best.oversize };
}
export function stockRollsFor(strips, packLenFt, stock) {
  const asc = stock.slice().sort((a, b) => a.length_ft - b.length_ft || a.sf - b.sf);
  const widthFt = (stock[0]?.width_in || 0) / 12;
  const { picks, oversize } = strips.length ? packRolls(strips, packLenFt, widthFt, asc) : { picks: [], oversize: false };
  const byCode = new Map();
  for (const p of picks) {
    const k = `${p.stock.code}|${p.stock.width_in}|${p.stock.length_ft}`;
    if (!byCode.has(k)) byCode.set(k, { ...p.stock, count: 0 });
    byCode.get(k).count++;
  }
  const rolls = [...byCode.values()].sort((a, b) => b.length_ft - a.length_ft);
  return { rolls, picks, oversize,
    orderSf: rolls.reduce((n, x) => n + x.sf * x.count, 0),
    orderLf: rolls.reduce((n, x) => n + x.length_ft * x.count, 0),
    rollCount: picks.length };
}

// SPLICED STOCK ROLLS (D6-B: one end splice per drop). `strips` were nested on ONE ENDLESS roll
// (computeRollLayout at rollLengthFt 0), so each drop is an interval [cutX, cutX + cut] of one
// continuous footage T. That footage is cut into stock rolls: a boundary b between two rolls
// SPLICES every drop it falls strictly inside (side-by-side narrow drops each take their own).
//   * a LAP splice (lapFt > 0) starts the next roll lapFt before b, only when b splices a drop;
//   * one splice per drop: every drop a boundary p splices must END before the next boundary;
//   * the next boundary is the roll's full end (on a 1/100 ft grid, rounded down), or the last
//     point at or before it that splices nothing, or the last drop start before it — and, when a
//     minimum piece is set, the point that leaves the spliced drops' tails exactly that long.
// Least SF, then fewest rolls, then fewest splicing boundaries (DP over the boundary, memoized).
// Options (all off by default — the D6-B call is byte-for-byte what it was):
//   rank        the order plans are weighed in: "sf" (the above, default), "rolls" (fewest rolls
//               first — the full-piece plan) or "splices" (fewest splices first — a splice that
//               takes a roll off the full pieces); see `better` below;
//   rollBudget  at most this many rolls (the full-piece search asks "can a splice do it in k?");
//   minPieceFt  a spliced piece shorter than this is a SHORT piece: on a tie in SF, rolls and splices
//               the plan with fewer short pieces wins (and a boundary that leaves the tails exactly
//               this long is also tried);
//   longPieces  after that, the plan whose shortest spliced piece is longer;
//   noSplice    only boundaries that splice nothing — whole drops on every roll, but the roll SIZES
//               still mixed freely (the full-piece search: 98'5" + 2 × 66' where the one-length
//               packing only tried 3 × 66' + 33').
// Returns the stockRollsFor shape plus splices / spliceLf / boundaries / shortestPieceFt, with every
// strip tagged rollIndex (the roll its cut starts on) and `splices: [{ atFt, widthFt, lapFt }]` (atFt
// = from the cut's start), plus shortPieces (spliced pieces under minPieceFt); null when no plan exists
// (a drop longer than two of the longest rolls, or none within the budget).
const GRID_FT = 0.01;
export function splicedStockRolls(strips, stock, opts = {}) {
  const solver = splicedSolver(strips, stock, opts);
  return solver ? solver.plan(opts.rollBudget ?? Infinity) : null;
}
// The same search, reusable across roll budgets (one memo): { plan(budget) } — each plan() call
// re-tags the strips, so the LAST call is the plan the strips describe.
export function splicedSolver(strips, stock, { lapFt = 0, minPieceFt = 0, longPieces = false, noSplice = false, rank = "sf" } = {}) {
  if (!strips.length || !stock.length) return null;
  const iv = strips.map((s) => ({ s, a: s.cutX || 0, b: (s.cutX || 0) + stripCutLenFt(s), w: s.laneMax - s.laneMin }));
  const T = iv.reduce((m, x) => Math.max(m, x.b), 0);
  const byA = iv.slice().sort((x, y) => x.a - y.a);
  const as = byA.map((x) => x.a);
  const prefMaxB = [];
  byA.forEach((x, i) => { prefMaxB[i] = Math.max(i ? prefMaxB[i - 1] : -Infinity, x.b); });
  const firstAtOrAfter = (v) => { let lo = 0, hi = as.length; while (lo < hi) { const m = (lo + hi) >> 1; if (as[m] < v) lo = m + 1; else hi = m; } return lo; };
  // the furthest end of any drop that p falls strictly inside (−∞ when p splices nothing)
  const crossEnd = (p) => { const k = firstAtOrAfter(p - EPS); const mb = k ? prefMaxB[k - 1] : -Infinity; return mb > p + EPS ? mb : -Infinity; };
  const crosses = (p) => p > EPS && p < T - EPS && crossEnd(p) > -Infinity;
  const clean = [...new Set(iv.flatMap((x) => [x.a, x.b]))].filter((v) => !crosses(v)).sort((x, y) => x - y);
  const lastAtOrBefore = (arr, v) => { let lo = 0, hi = arr.length; while (lo < hi) { const m = (lo + hi) >> 1; if (arr[m] <= v + EPS) lo = m + 1; else hi = m; } return lo ? arr[lo - 1] : null; };
  // the shortest piece boundary b leaves on the drops it splices (Infinity when it splices none)
  const shortestAt = (b) => {
    let m = Infinity;
    for (let i = 0; i < byA.length && byA[i].a < b - EPS; i++) if (byA[i].b > b + EPS) m = Math.min(m, b - byA[i].a, byA[i].b - b);
    return m;
  };
  // one candidate per stock length (the least SF of that length, the first listed on a tie)
  const lens = [];
  for (const x of stock.slice().sort((p, q) => p.length_ft - q.length_ft || p.sf - q.sf)) if (!lens.some((y) => Math.abs(y.length_ft - x.length_ft) < EPS)) lens.push(x);
  // the pieces boundary b leaves that are SHORT (under minPieceFt) — 0 when no minimum is set
  const shortAt = (b) => {
    if (!(minPieceFt > 0)) return 0;
    let n = 0;
    for (let i = 0; i < byA.length && byA[i].a < b - EPS; i++) if (byA[i].b > b + EPS) n += (b - byA[i].a < minPieceFt - EPS) + (byA[i].b - b < minPieceFt - EPS);
    return n;
  };
  // the ranking (lexicographic; the last two are 0 / off unless a minimum piece is set):
  //   "sf"       least SF, fewest rolls, fewest splices, fewest short pieces (D6-B; the default)
  //   "rolls"    fewest rolls, least SF, fewest splices, fewest short pieces (full pieces, rule a)
  //   "splices"  fewest splices, least SF, fewest short pieces, fewest rolls (full pieces, rule b —
  //              asked with a roll budget one under the full-piece plan)
  // then, with longPieces, the longer shortest piece
  const cmpSf = (x, y) => (Math.abs(x.sf - y.sf) > EPS ? x.sf - y.sf : 0);
  const keys = {
    sf: [cmpSf, (x, y) => x.rolls - y.rolls, (x, y) => x.spl - y.spl, (x, y) => x.short - y.short],
    rolls: [(x, y) => x.rolls - y.rolls, cmpSf, (x, y) => x.spl - y.spl, (x, y) => x.short - y.short],
    splices: [(x, y) => x.spl - y.spl, cmpSf, (x, y) => x.short - y.short, (x, y) => x.rolls - y.rolls],
  }[rank] || null;
  if (!keys) throw new Error(`splicedSolver: unknown rank ${rank}`);
  const better = (x, y) => {
    if (!y) return true;
    for (const k of keys) { const d = k(x, y); if (d) return d < 0; }
    return longPieces && x.piece > y.piece + EPS;
  };
  const memo = new Map();
  const solve = (p, k) => {
    if (!(k >= 1)) return null;
    const key = `${Math.round(p * 1e6)}|${k === Infinity ? "inf" : k}`;
    if (memo.has(key)) return memo.get(key);
    memo.set(key, null);                                   // a cycle can't happen (b > p); guards anyway
    const cross = crosses(p), ce = cross ? crossEnd(p) : -Infinity;
    const start = cross ? p - lapFt : p;
    let res = null;
    for (const st of lens) {
      const end = start + st.length_ft;
      if (ce > end + EPS) continue;                        // the drop spliced at p would need a 2nd splice
      if (end >= T - EPS) {
        const c = { sf: st.sf, rolls: 1, spl: 0, short: 0, piece: Infinity, st, start, b: T, next: null };
        if (better(c, res)) res = c;
        continue;
      }
      const full = Math.floor(end / GRID_FT + EPS) * GRID_FT;
      const bs = [full, lastAtOrBefore(clean, end), lastAtOrBefore(as, end)];
      // full pieces: the point that leaves the tails of the drops `full` would splice exactly one
      // minimum piece long (the full end would leave a scrap on the next roll)
      if (minPieceFt > 0 && crosses(full)) {
        let t = Infinity;
        for (let i = 0; i < byA.length && byA[i].a < full - EPS; i++) if (byA[i].b > full + EPS) t = Math.min(t, byA[i].b - minPieceFt);
        if (Number.isFinite(t)) bs.push(Math.floor(t / GRID_FT + EPS) * GRID_FT);
      }
      const seen = new Set();
      for (const b of bs) {
        if (b == null || b <= p + GRID_FT / 2 || b > end + EPS || ce > b + EPS) continue;
        const kb = Math.round(b * 1e6); if (seen.has(kb)) continue; seen.add(kb);
        const spliced = crosses(b);
        if (spliced && noSplice) continue;
        const piece = spliced ? shortestAt(b) : Infinity;
        const r = solve(b, k - 1);
        if (!r) continue;
        const c = { sf: st.sf + r.sf, rolls: 1 + r.rolls, spl: (spliced ? 1 : 0) + r.spl, short: (spliced ? shortAt(b) : 0) + r.short,
          piece: Math.min(piece, r.piece), st, start, b, next: r };
        if (better(c, res)) res = c;
      }
    }
    memo.set(key, res);
    return res;
  };
  const plan = (budget = Infinity) => {
    const top = solve(0, budget);
    if (!top) return null;
    const seq = [];
    for (let c = top; c; c = c.next) seq.push(c);
    const boundaries = seq.slice(0, -1).map((c) => c.b);
    let splices = 0, spliceLf = 0;
    for (const x of iv) {
      x.s.rollIndex = boundaries.filter((b) => b <= x.a + EPS).length;
      x.s.splices = boundaries.filter((b) => b > x.a + EPS && b < x.b - EPS)
        .map((b) => ({ atFt: Math.round((b - x.a) * 1e4) / 1e4, widthFt: x.w, lapFt }));
      splices += x.s.splices.length;
      spliceLf += x.s.splices.length * x.w;
    }
    // cuts per roll: every drop that starts on it, plus the one it finishes (a spliced drop's 2nd piece)
    const picks = seq.map((c, k) => ({ stock: c.st, usedFt: c.b - c.start,
      cuts: iv.filter((x) => x.s.rollIndex === k || (x.s.splices.length && x.s.rollIndex === k - 1)).length }));
    const byCode = new Map();
    for (const p of picks) {
      const k = `${p.stock.code}|${p.stock.width_in}|${p.stock.length_ft}`;
      if (!byCode.has(k)) byCode.set(k, { ...p.stock, count: 0 });
      byCode.get(k).count++;
    }
    const rolls = [...byCode.values()].sort((a, b) => b.length_ft - a.length_ft);
    return { rolls, picks, oversize: false, spliced: true, splices, spliceLf: Math.round(spliceLf * 100) / 100, boundaries,
      shortestPieceFt: Number.isFinite(top.piece) ? Math.round(top.piece * 1e4) / 1e4 : null, shortPieces: top.short,
      orderSf: rolls.reduce((n, x) => n + x.sf * x.count, 0),
      orderLf: rolls.reduce((n, x) => n + x.length_ft * x.count, 0),
      rollCount: picks.length };
  };
  return { plan };
}

// One membrane over a set of floor rooms: every width × every stock length as the pack length,
// the cheapest in SF wins (then fewest rolls; a tie keeps the wider-first, longer-first candidate
// met first — deterministic). items: computeRollLayout items ({ id, name, ring (ft), copies }).
// When the profile allows an end splice (maxSplicesOf ≥ 1), each width is ALSO laid on one endless
// roll and cut into stock rolls with splices (splicedStockRolls). Which plan wins depends on the
// profile's splice rule (spliceRuleOf):
//   least_sf     the spliced plan wins on less SF, or the same SF on fewer rolls — a tie keeps the
//                never-spliced plan (D5-A/D6-B as first built; a profile that does not say);
//   full_pieces  "only when it saves a whole roll… we want to install as full
//                as possible". Per roll WIDTH (a roll count only compares within one width — a
//                6'7" roll is two 3'3" rolls of material):
//                (a) the FULL-PIECE plan: every drop whole (zero splices), over any mix of stock
//                    lengths — the one-length packings and the endless layout cut only between
//                    whole drops. FEWEST ROLLS, then least SF (then the packing met first).
//                (b) a SPLICED plan is taken only when it uses FEWER ROLLS than (a): the least-
//                    splices plan in at most (a)'s rolls − 1 — fewest splices, then least SF, then
//                    fewest SHORT pieces (under minPieceFtOf the profile — the roll's width), then
//                    fewest rolls, then the longer shortest piece. Buying more SF to save a roll is
//                    allowed; the same roll count never splices.
//                Across widths: least SF, then fewer splices, then the narrower roll (met first).
//                A width whose drops can't be cut whole at all (`oversize`) takes the splice it
//                needs: fewest rolls, then fewest splices, then least SF.
// In both rules a spliced plan always beats an `oversize` one (a drop longer than every roll needs
// that joint). The winner carries `spliceRule`, and under full_pieces with splices allowed
// `fullPiece` (the zero-splice plan it was weighed against) so the readout can say what the splice
// saved, or why there is none.
export function figureMembraneLayout(items, profile) {
  const stock = profileRolls(profile);
  if (!stock.length || !items.length) return null;
  const maxSplices = maxSplicesOf(profile), lapFt = spliceLapFt(profile), rule = spliceRuleOf(profile);
  const widths = [...new Set(stock.map((x) => x.width_in))].sort((a, b) => a - b);
  const candidates = [];
  let best = null;
  const beats = (cand, cur) => !cur || cand.orderSf < cur.orderSf - EPS
    || (Math.abs(cand.orderSf - cur.orderSf) <= EPS && cand.rollCount < cur.rollCount);
  const endless = new Map();     // width → the endless-roll layout (the spliced packings share it)
  const endlessOf = (w) => {
    if (!endless.has(w)) endless.set(w, computeRollLayout(items.map((it) => ({ ...it, config: undefined })), membraneConfig(profile, w, 0)));
    return endless.get(w);
  };
  const packsByW = new Map();    // width → its one-length packings (full_pieces weighs them per width)
  for (const w of widths) {
    const ofW = stock.filter((x) => x.width_in === w);
    const lens = [...new Set(ofW.map((x) => x.length_ft))].sort((a, b) => b - a);
    packsByW.set(w, []);
    for (const L of lens) {
      const layout = computeRollLayout(items.map((it) => ({ ...it, config: undefined })), membraneConfig(profile, w, L));
      // a pack length shorter than the longest drop only splits it; skip unless it is all we have
      if (layout.strips.some((s) => s.overRoll) && L !== lens[0]) continue;
      const st = stockRollsFor(layout.strips, L, ofW);
      const cand = { widthIn: w, packLenFt: L, layout, ...st, spliced: false, splices: 0, spliceLf: 0 };
      candidates.push({ widthIn: w, packLenFt: L, orderSf: st.orderSf, rollCount: st.rollCount, rolls: st.rolls.map((x) => `${x.count}×${x.code}`) });
      packsByW.get(w).push(cand);
      if (beats(cand, best)) best = cand;
    }
    if (maxSplices >= 1 && rule === "least_sf") {
      const layout = endlessOf(w);
      const st = splicedStockRolls(layout.strips, ofW, { lapFt });
      if (st) {
        const cand = { widthIn: w, packLenFt: 0, layout, ...st };
        candidates.push({ widthIn: w, packLenFt: 0, spliced: true, splices: st.splices, orderSf: st.orderSf, rollCount: st.rollCount, rolls: st.rolls.map((x) => `${x.count}×${x.code}`) });
        // a spliced plan always beats an `oversize` one (a drop longer than every roll can't be cut
        // without a joint — the splice IS that joint, one per drop); else least SF, then fewest rolls
        if (!best || (best.oversize && !cand.oversize) || (!!best.oversize === !!cand.oversize && beats(cand, best))) best = cand;
      }
    }
  }
  if (rule === "full_pieces") best = fullPiecesPick({ widths, stock, packsByW, endlessOf, maxSplices, lapFt, profile, candidates }) || best;
  if (!best) return null;
  const { retag, ...out } = best;
  if (retag) retag();            // the endless strips carry the tags of the LAST plan() call: the winner's
  return { ...out, spliceRule: rule, candidates };
}
// full_pieces (see figureMembraneLayout): (a) per width, then (b), then across widths.
function fullPiecesPick({ widths, stock, packsByW, endlessOf, maxSplices, lapFt, profile, candidates }) {
  const note = (w, st, extra) => candidates.push({ widthIn: w, packLenFt: 0, ...extra, splices: st.splices, orderSf: st.orderSf, rollCount: st.rollCount, rolls: st.rolls.map((x) => `${x.count}×${x.code}`) });
  // (a) zero splices: a plan that can cut every drop wins over one that can't; then fewest rolls,
  // then least SF; a tie keeps the plan met first (the one-length packings, longest first)
  const wholeBeats = (x, y) => !y || (!!y.oversize && !x.oversize)
    || (!!x.oversize === !!y.oversize && (x.rollCount < y.rollCount || (x.rollCount === y.rollCount && x.orderSf < y.orderSf - EPS)));
  // across widths: a plan that cuts every drop, then least SF, then fewer splices, then the first met
  const widthBeats = (x, y) => !y || (!!y.oversize && !x.oversize)
    || (!!x.oversize === !!y.oversize && (x.orderSf < y.orderSf - EPS || (Math.abs(x.orderSf - y.orderSf) <= EPS && x.splices < y.splices)));
  let pick = null;
  for (const w of widths) {
    const ofW = stock.filter((x) => x.width_in === w);
    const layout = endlessOf(w);
    let full = null;
    for (const c of packsByW.get(w) || []) if (wholeBeats(c, full)) full = c;
    // any size mix: the endless layout cut only where no drop crosses — every roll holds whole drops
    // (98'5" + 2 × 66' where the one-length packing only tried 3 × 66' + 33')
    const zsv = splicedSolver(layout.strips, ofW, { lapFt: 0, noSplice: true, rank: "rolls" });
    const zs = zsv && zsv.plan();
    if (zs) {
      note(w, zs, { fullPieces: true });
      if (wholeBeats(zs, full)) full = { widthIn: w, packLenFt: 0, layout, ...zs, spliced: false, splices: 0, spliceLf: 0, retag: () => zsv.plan() };
    }
    if (!full) continue;
    let win = full;
    if (maxSplices >= 1) {
      const minPieceFt = minPieceFtOf(profile, w);
      const budget = full.oversize ? Infinity : full.rollCount - 1;
      const sv = budget >= 1 ? splicedSolver(layout.strips, ofW, { lapFt, minPieceFt, longPieces: true, rank: full.oversize ? "rolls" : "splices" }) : null;
      const st = sv && sv.plan(budget);
      if (st) {
        note(w, st, { spliced: true, budget: Number.isFinite(budget) ? budget : null });
        // (b) it saves a whole roll (the budget guarantees it), or it is the only way to cut a drop
        if (full.oversize || st.rollCount < full.rollCount) win = { widthIn: w, packLenFt: 0, layout, ...st, retag: () => sv.plan(budget) };
      }
      win = { ...win, fullPiece: { orderSf: full.orderSf, rollCount: full.rollCount,
        rolls: full.rolls.map((x) => ({ code: x.code, label: x.label, sf: x.sf, count: x.count })), oversize: !!full.oversize } };
    }
    if (widthBeats(win, pick)) pick = win;
  }
  return pick;
}

// Normalized row identity — the backend's `_row_identity` (main.py): role + item, lowercased and
// whitespace-collapsed. The commit matches a plan to the merged build-up row by it.
export function membraneRowIdentity(row) {
  const n = (v) => String(v || "").toLowerCase().split(/\s+/).filter(Boolean).join(" ");
  return `${n(row?.role)}|${n(row?.item)}`;
}
const isPendingAdd = (row) => row?.origin?.reviewed === false && row?.origin?.op === "add";
// The rows of a condition that figure as membrane rolls.
export function membraneRows(cond) {
  return (cond?.buildup || []).filter((b) => b && b.roll_profile && typeof b.roll_profile === "object" && !isPendingAdd(b));
}
const WALL_CLASSES = new Set(["wall", "thin_brick"]);   // engines/takeoff.py WALL_LABOR_CLASSES

// ── WALLS (roll engine P8): Surface runs unwrapped, corners read off the run ─────────────────
// A wall is traced as a Surface RUN — a polyline along the wall in plan, × a height. A membrane
// on it is a flat sheet folded at the corners, so the run is UNWRAPPED to an L × H strip (L = the
// run's length, collinear vertices collapsed) and laid exactly like a floor ring: vertical drops
// fold around a corner, horizontal courses run along the wall, least roll area picks.
//
// Runs that share an endpoint (same condition, sheet and height, ends within CHAIN_TOL_FT) are one
// wall — a shower's left, back and right runs are one U — so their corners are read too.
// Each interior vertex is a VERTICAL CORNER, and whether it is INSIDE or OUTSIDE depends on
// which side of the run the tiled face is:
//   1. a floor region on the same sheet: the side of the run that a point just off its middle
//      lands inside a floor region is the room — the face (votes over every segment);
//   2. else a run that turns ≥ 180° all one way wraps a room on its turning side;
//   3. else the face is NOT GUESSED: the corners are counted as "unknown kind" and flagged.
// A corner that turns toward the face is an inside corner, away from it an outside corner.
const CHAIN_TOL_FT = 0.25;
const COLLINEAR_DEG = 2;
const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
function pointInRing(p, ring) {
  let c = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const a = ring[i], b = ring[j];
    if ((a.y > p.y) !== (b.y > p.y) && p.x < ((b.x - a.x) * (p.y - a.y)) / (b.y - a.y) + a.x) c = !c;
  }
  return c;
}
// Runs → chains: [{ runs:[run…], pts:[{x,y}…] (collinear collapsed), closed }]. Deterministic:
// runs are walked in input order; a chain grows at its end, then at its start.
export function chainWallRuns(runs, tolFt = CHAIN_TOL_FT) {
  const left = runs.filter((r) => r && r.pts && r.pts.length >= 2).map((r) => ({ ...r, pts: r.pts.map((q) => ({ x: q.x, y: q.y })) }));
  const same = (a, b) => a.condId === b.condId && a.sheet === b.sheet && Math.abs((a.heightFt || 0) - (b.heightFt || 0)) < 1e-6;
  const chains = [];
  while (left.length) {
    const first = left.shift();
    const ch = { runs: [first], pts: first.pts.slice() };
    for (let grown = true; grown;) {
      grown = false;
      for (let i = 0; i < left.length; i++) {
        const r = left[i];
        if (!same(first, r)) continue;
        const end = ch.pts[ch.pts.length - 1], start = ch.pts[0];
        const rs = r.pts[0], re = r.pts[r.pts.length - 1];
        let add = null, atEnd = true;
        if (dist(end, rs) <= tolFt) add = r.pts.slice(1);
        else if (dist(end, re) <= tolFt) add = r.pts.slice(0, -1).reverse();
        else if (dist(start, re) <= tolFt) { add = r.pts.slice(0, -1); atEnd = false; }
        else if (dist(start, rs) <= tolFt) { add = r.pts.slice(1).reverse(); atEnd = false; }
        if (!add) continue;
        ch.pts = atEnd ? ch.pts.concat(add) : add.concat(ch.pts);
        if (atEnd) ch.runs.push(r); else ch.runs.unshift(r);
        left.splice(i, 1); grown = true; break;
      }
    }
    chains.push(ch);
  }
  for (const ch of chains) {
    // drop repeated points, then collinear vertices (a run traced in pieces along one wall)
    let pts = ch.pts.filter((q, i) => i === 0 || dist(q, ch.pts[i - 1]) > 1e-6);
    ch.closed = pts.length >= 4 && dist(pts[0], pts[pts.length - 1]) <= tolFt;
    if (ch.closed) pts = pts.slice(0, -1);
    const turn = (a, b, c) => {
      const ux = b.x - a.x, uy = b.y - a.y, vx = c.x - b.x, vy = c.y - b.y;
      return Math.atan2(ux * vy - uy * vx, ux * vx + uy * vy);
    };
    for (let changed = true; changed && pts.length > 2;) {
      changed = false;
      const n = pts.length;
      for (let i = ch.closed ? 0 : 1; i < (ch.closed ? n : n - 1); i++) {
        const t = turn(pts[(i - 1 + n) % n], pts[i], pts[(i + 1) % n]);
        if (Math.abs(t) < (COLLINEAR_DEG * Math.PI) / 180) { pts.splice(i, 1); changed = true; break; }
      }
    }
    ch.pts = pts;
  }
  return chains;
}
// One chain → its unwrapped strip and corners. floorRings: [ring…] on the chain's sheet.
export function unwrapWallChain(ch, floorRings = []) {
  const pts = ch.pts, n = pts.length, closed = !!ch.closed;
  const segs = [];
  for (let i = 0; i < (closed ? n : n - 1); i++) segs.push([pts[i], pts[(i + 1) % n]]);
  const lengthFt = segs.reduce((m, [a, b]) => m + dist(a, b), 0);
  // side +1 = where cross(segment, point − a) > 0; a turn with cross > 0 turns toward side +1
  const turns = [];
  for (let i = closed ? 0 : 1; i < (closed ? n : n - 1); i++) {
    const a = pts[(i - 1 + n) % n], b = pts[i], c = pts[(i + 1) % n];
    const ux = b.x - a.x, uy = b.y - a.y, vx = c.x - b.x, vy = c.y - b.y;
    turns.push(Math.atan2(ux * vy - uy * vx, ux * vx + uy * vy));
  }
  let face = 0, faceFrom = "unknown";
  let vote = 0;
  for (const [a, b] of segs) {
    const L = dist(a, b); if (!(L > 0)) continue;
    const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2, nx = -(b.y - a.y) / L, ny = (b.x - a.x) / L; // +1 side normal
    const off = Math.min(0.5, L / 4);
    const pPlus = { x: mx + nx * off, y: my + ny * off }, pMinus = { x: mx - nx * off, y: my - ny * off };
    const inPlus = floorRings.some((r) => pointInRing(pPlus, r)), inMinus = floorRings.some((r) => pointInRing(pMinus, r));
    if (inPlus !== inMinus) vote += inPlus ? 1 : -1;
  }
  if (vote) { face = Math.sign(vote); faceFrom = "floor"; }
  else {
    const sum = turns.reduce((m, t) => m + t, 0);
    if (Math.abs(sum) >= Math.PI - 1e-3) { face = Math.sign(sum); faceFrom = "turns"; }
  }
  let inside = 0, outside = 0, unknown = 0;
  for (const t of turns) {
    if (!face) unknown++;
    else if (Math.sign(t) === face) inside++;
    else outside++;
  }
  return { lengthFt, turns, inside, outside, unknown, faceFrom, closed };
}

/**
 * Every membrane row on the job, figured ONCE (the membrane twin of figureRollPlans).
 *
 * rooms: the canvas REGIONS — [{ id, condId, name, ring (FEET), areaSf, sheet }], the same shape the
 * roll plan reads. A condition's region feeds each of its rows that carries a roll_profile. On a
 * wall-class condition a region is a wall FACE drawn on an elevation — already flat, laid as-is
 * (the commit files it as wall SF).
 * walls (P8): the Surface RUNS — [{ id, condId, name, pts (FEET, plan), heightFt, areaSf, sheet }],
 * chained and unwrapped to L × H strips (see chainWallRuns / unwrapWallChain).
 * floorRingsBySheet: { [sheet]: [ring…] } — every floor region on a sheet, any condition: where the
 * room is, for inside vs outside corners.
 *
 * Grouping: condition FAMILY (family_id, else the condition) × row identity (role + item) × the
 * profile itself — one product nested on one set of rolls, so every room, wall and ×N unit shares
 * the offcuts. A twin whose profile differs is its own plan.
 *
 * KERDI-BAND (D4-A): butt seams when banded; with band_at_walls, a FLOOR plan bands its rooms'
 * perimeter (the floor/wall plane change) and a WALL plan bands every vertical INSIDE corner × H,
 * plus the wall's foot (L) — unless a floor membrane on the same sheet already bands that plane
 * change (the floor owns it; never banded twice).
 */
export function figureMembranePlans(conditions, rooms, walls = [], floorRingsBySheet = {}) {
  const byId = new Map((conditions || []).map((c) => [c.id, c]));
  const pos = new Map((conditions || []).map((c, i) => [c.id, i]));
  const roomsByCond = new Map(), runsByCond = new Map();
  for (const rm of rooms || []) {
    if (!rm || !rm.ring || rm.ring.length < 3) continue;
    if (!roomsByCond.has(rm.condId)) roomsByCond.set(rm.condId, []);
    roomsByCond.get(rm.condId).push(rm);
  }
  for (const w of walls || []) {
    if (!w || !w.pts || w.pts.length < 2 || !(Number(w.heightFt) > 0)) continue;
    if (!runsByCond.has(w.condId)) runsByCond.set(w.condId, []);
    runsByCond.get(w.condId).push(w);
  }
  const groups = new Map();
  for (const c of conditions || []) {
    const rms = roomsByCond.get(c.id) || [], runs = runsByCond.get(c.id) || [];
    if (!rms.length && !runs.length) continue;
    for (const row of membraneRows(c)) {
      const ident = membraneRowIdentity(row);
      const key = `${c.family_id || `solo:${c.id}`}|${ident}|${JSON.stringify(row.roll_profile)}`;
      if (!groups.has(key)) groups.set(key, { key, familyId: c.family_id || null, ident, row, profile: row.roll_profile, conds: [] });
      groups.get(key).conds.push({ cond: c, row, rooms: rms, runs, wallClass: WALL_CLASSES.has(c.labor_class || "") });
    }
  }
  // the floor owns the floor/wall plane change: sheets where a FLOOR membrane bands its perimeter
  const floorBandSheets = new Set();
  for (const g of groups.values()) {
    if (!g.profile.band_at_walls) continue;
    for (const x of g.conds) if (!x.wallClass) for (const rm of x.rooms) if (rm.sheet) floorBandSheets.add(rm.sheet);
  }
  const plans = [];
  for (const g of groups.values()) {
    g.conds.sort((a, b) => pos.get(a.cond.id) - pos.get(b.cond.id));
    const condIds = g.conds.map((x) => x.cond.id);
    const condOfItem = new Map();
    const items = [];
    let netSf = 0, perimeterLf = 0, wallLf = 0, inside = 0, outside = 0, unknown = 0, floorLineLf = 0;
    const bandWallByCond = {}, perimByCond = {};
    const walls = [];
    for (const { cond, rooms: rms, runs, wallClass } of g.conds) {
      const copies = Math.max(1, Math.round(Number(cond.multiplier) || 1));
      const mult = Number(cond.multiplier) || 1;
      for (const rm of rms) {
        condOfItem.set(rm.id, cond.id);
        items.push({ id: rm.id, name: rm.name || "", ring: rm.ring, copies });
        netSf += (Number(rm.areaSf) || 0) * mult;
        // a wall-class region is a wall face on an elevation: no floor perimeter to band
        if (!wallClass) {
          const p = ringPerimeterFt(rm.ring) * copies;
          perimeterLf += p;
          perimByCond[cond.id] = (perimByCond[cond.id] || 0) + p;
        }
      }
      for (const ch of chainWallRuns(runs)) {
        const h = Number(ch.runs[0].heightFt);
        const un = unwrapWallChain(ch, floorRingsBySheet[ch.runs[0].sheet] || []);
        if (!(un.lengthFt > 0)) continue;
        const id = `wall:${ch.runs[0].id}`;
        condOfItem.set(id, cond.id);
        items.push({ id, name: ch.runs.map((r) => r.name).filter(Boolean)[0] || "wall", ring: rect0(un.lengthFt, h), copies });
        netSf += ch.runs.reduce((m, r) => m + (Number(r.areaSf) || 0), 0) * mult;
        wallLf += un.lengthFt * copies;
        inside += un.inside * copies; outside += un.outside * copies; unknown += un.unknown * copies;
        const ownsFoot = !floorBandSheets.has(ch.runs[0].sheet);
        const foot = ownsFoot ? un.lengthFt * copies : 0;
        floorLineLf += foot;
        bandWallByCond[cond.id] = (bandWallByCond[cond.id] || 0) + un.inside * h * copies + foot;
        walls.push({ id, runIds: ch.runs.map((r) => r.id), lengthFt: un.lengthFt, heightFt: h, copies, inside: un.inside,
          outside: un.outside, unknown: un.unknown, faceFrom: un.faceFrom, closed: un.closed, footBanded: ownsFoot });
      }
    }
    const fig = figureMembraneLayout(items, g.profile);
    if (!fig) continue;
    const strips = fig.layout.strips;
    const seamTotal = seamLfForStrips(strips);
    const seam = SEAM_TREATMENTS.includes(g.profile.seam_treatment) ? g.profile.seam_treatment : "overlap";
    const lapSeamLf = seam === "overlap" ? seamTotal : 0;
    const buttSeamLf = seam === "overlap" ? 0 : seamTotal;
    // END SPLICES (D6-B): their own count and LF (the width of each spliced drop), never a seam;
    // a butt + band splice is banded, a lap or a plain butt is not
    const spliceHow = spliceTreatmentOf(g.profile);
    const spliceLfOf = (ss) => ss.reduce((m, s) => m + (s.splices || []).reduce((k, x) => k + x.widthFt, 0), 0);
    // band LF per condition (the commit sums it into the measure a band row reads): the butt seams
    // of that condition's cuts when banded, its butt + band splices, plus its plane changes and
    // inside corners (band_at_walls)
    const bandLfByCond = {}, spliceLfByCond = {};
    for (const cid of condIds) {
      const mine = strips.filter((s) => condOfItem.get(String(s.srcId).split("~")[0]) === cid);
      const spl = spliceLfOf(mine);
      if (spl > 0) spliceLfByCond[cid] = Math.round(spl * 100) / 100;
      const b = (seam === "butt_band" ? seamLfForStrips(mine) : 0) + (spliceHow === "butt_band" ? spl : 0)
        + (g.profile.band_at_walls ? (perimByCond[cid] || 0) + (bandWallByCond[cid] || 0) : 0);
      if (b > 0) bandLfByCond[cid] = Math.round(b * 100) / 100;
    }
    const bandLf = Object.values(bandLfByCond).reduce((n, v) => n + v, 0);
    const anchor = byId.get(condIds[0]);
    const warnings = [];
    if (unknown > 0) warnings.push({ code: "corner_side_unknown", message: `${unknown} wall corner${unknown === 1 ? "" : "s"} of unknown kind — no floor region on the sheet says which side the tiled face is, so inside/outside (and its band) is not guessed` });
    plans.push({
      key: g.key, familyId: g.familyId, condIds, conditionId: condIds[0], ident: g.ident,
      finishTag: baseTagOf(anchor.finish_tag || anchor.id), rowRole: g.row.role || "", rowItem: g.row.item || "",
      rowKeyByCond: Object.fromEntries(g.conds.map((x) => [x.cond.id, x.row.key])),
      profile: g.profile, profiles: Object.fromEntries(g.conds.map((x) => [x.cond.id, x.row.roll_profile])),
      seamTreatment: seam, widthIn: fig.widthIn, packLenFt: fig.packLenFt,
      rolls: fig.rolls, rollCount: fig.rollCount, picks: fig.picks, oversize: fig.oversize,
      orderSf: fig.orderSf, orderLf: fig.orderLf, netSf,
      wastePct: netSf > 0 ? fig.orderSf / netSf - 1 : null,
      cutLf: strips.reduce((n, s) => n + stripCutLenFt(s), 0),
      lapSeamLf, buttSeamLf, perimeterLf, bandLf, bandLfByCond,
      maxSplices: maxSplicesOf(g.profile), spliceTreatment: spliceHow, splices: fig.splices || 0,
      spliceLf: Math.round(spliceLfOf(strips) * 100) / 100, spliceLfByCond,
      // the splice RULE the plan was chosen by, and (full_pieces) the full-piece plan it was weighed
      // against + the short pieces its splices leave (under the roll width)
      spliceRule: fig.spliceRule, fullPiece: fig.fullPiece || null,
      shortPieces: fig.shortPieces || 0, shortestPieceFt: fig.shortestPieceFt ?? null,
      wallLf, floorLineLf, insideCorners: inside, outsideCorners: outside, unknownCorners: unknown, walls, warnings,
      cuts: strips.length, rooms: items.length, roomCopies: items.reduce((n, it) => n + it.copies, 0),
      directions: fig.layout.directions, layout: fig.layout, candidates: fig.candidates,
    });
  }
  return plans;
}
const rect0 = (w, h) => [{ x: 0, y: 0 }, { x: w, y: 0 }, { x: w, y: h }, { x: 0, y: h }];

// One line of words for the row readout and the reports.
export function membranePlanSummary(plan) {
  const n = (v, d = 0) => (Math.round(v * 10 ** d) / 10 ** d).toLocaleString("en-US");
  const rolls = plan.rolls.map((x) => `${x.count} × ${x.label} (${n(x.sf)} SF)`).join(" + ");
  return `${rolls} = ${n(plan.orderSf)} SF · net ${n(plan.netSf)} SF${plan.wastePct != null ? ` (+${n(plan.wastePct * 100, 1)}%)` : ""}`
    + (plan.splices ? ` · ${plan.splices} end splice${plan.splices === 1 ? "" : "s"}` : "");
}
// The end-splice line in words (readout, report, estimate note): "2 end splices · 6.33 LF lapped 2″".
export function membraneSpliceLine(plan) {
  if (!plan?.splices) {
    if (plan && plan.maxSplices === 0) return "no end splices (never spliced)";
    // full pieces: say so — and what a splice would have bought, when it would have bought nothing
    if (plan?.spliceRule === "full_pieces") return "no end splices — full pieces (a splice would not take a roll off the order)";
    return "no end splices";
  }
  const r2 = (v) => Math.round(v * 100) / 100;
  const how = plan.spliceTreatment === "butt_band" ? "butted under KERDI-BAND" : plan.spliceTreatment === "butt" ? "butted, no band"
    : `lapped ${r2((plan.layout?.strips || []).find((s) => s.splices?.length)?.splices[0].lapFt * 12 || 2)}″`;
  const fp = plan.spliceRule === "full_pieces" && plan.fullPiece
    ? ` — saves ${plan.fullPiece.rollCount - plan.rollCount} roll${plan.fullPiece.rollCount - plan.rollCount === 1 ? "" : "s"} over full pieces (${plan.fullPiece.rollCount} rolls, ${r2(plan.fullPiece.orderSf).toLocaleString("en-US")} SF)`
      + (plan.shortPieces ? ` · ${plan.shortPieces} short piece${plan.shortPieces === 1 ? "" : "s"} (shortest ${ftIn(plan.shortestPieceFt || 0)})` : "")
    : "";
  return `${plan.splices} end splice${plan.splices === 1 ? "" : "s"} · ${r2(plan.spliceLf).toLocaleString("en-US")} LF ${how}${fp}`;
}

// What the canvas SENDS (top-level `membrane_plans`, the roll_plans convention): the commit checks
// it against the conditions it names and writes it onto the measure; the estimate prints one line
// per stock size. Snake-case, quantities only.
export function membranePlanPayload(plan) {
  const r2 = (v) => Math.round(v * 100) / 100;
  return {
    key: plan.key, cond_ids: plan.condIds, role: plan.rowRole, item: plan.rowItem, profiles: plan.profiles,
    seam_treatment: plan.seamTreatment, width_in: plan.widthIn,
    rolls: plan.rolls.map((x) => ({ code: x.code, width_in: x.width_in, length_ft: Math.round(x.length_ft * 10000) / 10000, sf: x.sf, label: x.label, count: x.count })),
    order_sf: r2(plan.orderSf), order_lf: r2(plan.orderLf), cut_lf: r2(plan.cutLf), net_sf: r2(plan.netSf),
    lap_seam_lf: r2(plan.lapSeamLf), butt_seam_lf: r2(plan.buttSeamLf), perimeter_lf: r2(plan.perimeterLf),
    band_lf: r2(plan.bandLf), band_lf_by_cond: plan.bandLfByCond,
    max_splices_per_drop: plan.maxSplices, splice_treatment: plan.spliceTreatment, splices: plan.splices, splice_lf: r2(plan.spliceLf),
    // the splice rule (additive, only when the profile states one — a legacy plan's payload is unchanged)
    ...(plan.profile?.splice_rule ? { splice_rule: plan.spliceRule } : {}),
    ...(plan.fullPiece ? { full_piece: { order_sf: r2(plan.fullPiece.orderSf), roll_count: plan.fullPiece.rollCount } } : {}),
    ...(plan.shortPieces ? { short_pieces: plan.shortPieces } : {}),
    // walls (P8) — additive, only when the plan has walls
    ...(plan.wallLf > 0 ? { wall_lf: r2(plan.wallLf), inside_corners: plan.insideCorners, outside_corners: plan.outsideCorners,
      ...(plan.unknownCorners ? { unknown_corners: plan.unknownCorners } : {}) } : {}),
    cuts: plan.cuts, rooms: plan.rooms, room_copies: plan.roomCopies, ...(plan.oversize ? { oversize: true } : {}),
  };
}
