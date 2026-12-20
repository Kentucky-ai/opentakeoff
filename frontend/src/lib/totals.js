import { weightRow } from "./steelWeight.js";
import { csvEsc } from "./csv.js";
// Role-aware takeoff totaling — the same rules the canvas HUD/Takeoffs panel and
// the backend commit endpoint apply, in one importable place so the Excel export
// and the revision compare can never disagree with the screen:
//
//   floor_area    → adds to floor SF
//   deduct        → subtracts from floor SF
//   surface_area  → adds to wall SF (a wall trace: LF × height) — never base LF
//   linear        → adds to LF, and (if it computed an area) border SF
//   count         → adds to EA
//   multiplier    → × N identical units, applied to every quantity
//
// Waste is the estimator's own, per build-up row (stored as a FRACTION, 0.10):
// the finish row's waste is the condition's ordering waste (drives the *_net
// columns); supporting rows carry their waste inside their own quantity.
//
// `shape.computed` already holds the per-shape numbers (computed at draw time
// against that sheet's scale), so totaling is pure arithmetic — no scale here.
//
// Below the frozen math lives the report/export layer (grouped rows, CSV,
// report JSON) — additive only; it consumes the math functions, never edits
// them. Imports stay pdfjs-free (units.js and shapeLabels.js are leaves) so
// node tests load this module without a browser.

import { areaVal, areaUnit, lenVal, lenUnit } from "./units.js";
import { shapeLabelValue } from "./shapeLabels.js";
import { normUnit } from "./buildup.js";
import { approvalTally } from "./approvals.js";
import { baseTagOf } from "./variants.js";
import { safeFilename } from "./downloadFilename.js";
import { volumeFromArea } from "./genericConditions.js";

const round2 = (n) => Math.round((n + Number.EPSILON) * 100) / 100;

// #140 — a shape's signed contribution to floor SF. A deduct shape carrying
// `cuts_shape_id` was reconciled at commit time into a REAL polygon boolean
// subtract against its parent (lib/cutout.js): the parent's own
// computed.area_sf already nets the hole out, so counting the deduct's own
// area_sf again here would double-subtract the same cut. Its own area_sf
// stays at face value (the shape's own measured area) for display purposes
// (the hover label, the correction-rule heuristics) — this is the ONE place
// that decides whether it ALSO counts toward the aggregate, so every summer
// (this file's conditionTotals/sheetTotals, and the canvas's rail/zone/
// active-condition totals) reads the same rule instead of re-deriving the
// deduct sign locally. Mirrored in Python at backend/main.py's
// commit_annotations (the two must agree — same shape, two summers).
export function shapeFloorDelta(s) {
  const role = s.measure_role;
  const a = s.computed?.area_sf || 0;
  if (role === "floor_area") return a;
  if (role === "deduct") return s.cuts_shape_id ? 0 : -a;
  return 0;
}

// base units per purchase unit when a component prices in a different unit than
// its basis (carpet labor priced per SY off an area_sf scope) — mirrors
// engines/takeoff.py _UNIT_PER_BASE. The canvas imports this from here.
export const UNIT_PER_BASE = { "area_sf|sy": 9, "wall_sf|sy": 9, "stair_sf|sy": 9, "landing_sf|sy": 9,
  "area_sf|m2": 10.763910416709722, "wall_sf|m2": 10.763910416709722, "perimeter_lf|m": 3.280839895013123, "volume_cy|cf": 0.037037037037037035, "volume_cy|m3": 1.3079506193143922,
  "area_sf|sq": 100, "wall_sf|sq": 100 };   // a roofing / siding square is 100 SF
// ALWAYS go through this, never index UNIT_PER_BASE directly: the lookup is keyed
// on the canonical unit spelling, and a raw `row.unit` is whatever someone typed
// ("SQ YD", "sq. yds."). A missed key silently skips the ÷9 — 900 SF of broadloom
// would order as 900 SY.
export const unitConv = (basis, unit, newUnits = false) => !newUnits && ["m", "m2"].includes(normUnit(unit))
  ? 0 : UNIT_PER_BASE[`${basis}|${normUnit(unit)}`] || 0;

// Whole purchase packs: remove arithmetic noise at positive integers only.
// Tiny positive demand still buys a pack; real overages must never round away.
// Mirrors engines/takeoff.py _purchase_ceil.
export function purchaseCeil(value) {
  const nearest = Math.round(value);
  if (nearest > 0 && Math.abs(value - nearest) <= 4 * Number.EPSILON * Math.max(1, Math.abs(value))) value = nearest;
  return Math.ceil(value);
}

const STAIR_BASIS = new Set(["steps", "treads", "risers", "nosing_lf", "stair_sf", "landing_sf", "stringer_lf"]);
// One supporting-material row → its order quantity, off this condition's own
// quantities. Mirrors the canvas buildupQty / engines/takeoff.py _component_qty
// (unit convert → seam → waste → coverage, whole units when coverage is set).
// `sf` is the condition's TOTAL square feet — floor (deduct-adjusted) + wall +
// border — because that is exactly what commit_annotations writes into the scope
// item's measure.area_sf, and the engine reads a basis off that measure by name.
// The canvas used to preview an area_sf row off the FLOOR alone: on a wall-tile
// condition the rail said "— needs a measure" while the same row priced the full
// wall SF in the bid, and nothing reconciled the two. Two summers, one answer
// (backend/main.py commit_annotations is the other half — they must agree).
const VOLUME_WEIGHT_UNITS = new Set(["ton", "tons", "tn", "lb", "lbs", "gal", "cy", "cf", "m3"]);
export function unitDimensionClash(basis, unit) {
  const u = normUnit(unit);
  if (["area_sf", "wall_sf", "stair_sf", "landing_sf"].includes(basis) && ["lf", "m"].includes(u)) return true;
  if (basis === "perimeter_lf" && ["sf", "sy", "sq", "m2"].includes(u)) return true;
  if (!VOLUME_WEIGHT_UNITS.has(u)) return false;
  if (basis === "volume_cy") return !["cy", "cf", "m3"].includes(u);
  return ["area_sf", "wall_sf", "perimeter_lf", "stair_sf", "landing_sf", "count"].includes(basis);
}
export function buildupRowQty(row, { sf = 0, wall = 0, lf = 0, ea = 0, seam = 0, cy = 0, stair = null, newUnits = false, cond = null }) {
  const basis = row.basis || "area_sf";
  // a ton / lb row on a run or a count is a WEIGHT (lb/ft x LF, lb each x count), or nothing without one (lib/steelWeight.js)
  const wr = weightRow(row, cond, { lf, ea });
  if (wr.is) return wr.base == null ? { base: null, qty: null } : { base: wr.base, qty: wr.base, eff: wr.base };
  // seam_lf is the figured roll-layout seam length (weld rod / seam tape) — 0 until the
  // condition's roll spec is set, and then it reads "needs a measure" rather than guessing
  // stair bases (steps, nosing_lf, stair_sf …) read the condition's figured stairs (lib/stairs.js)
  let base = basis === "perimeter_lf" ? lf : basis === "wall_sf" ? wall
    : basis === "seam_lf" ? seam
    : STAIR_BASIS.has(basis) ? (Number(stair?.[basis]) || 0)
    : basis === "volume_cy" ? cy
    : basis === "count" ? ea : basis === "manual" || basis === "formula" ? null : sf;
  if (base == null || !(base > 0)) return { base: null, qty: null };
  const cov = Number(row.coverage) || 0;
  // a coverage is BASE units per purchase unit, so it already converts — converting first
  // divided a 2% SY attic row (coverage 450 SF/SY) by 9 twice (engines/takeoff.py, same fix)
  const conv = cov ? 0 : unitConv(basis, row.unit, newUnits);
  if (conv) base = base / conv;
  // a volume or weight unit off an area, length or count basis needs a coverage (SF per ton) or a depth: 18,800 SF of
  // asphalt priced per ton read 18,800 tons (Pass 2 landscaping). the engine flags the same rows (engines/takeoff.py purchase_unit_gap).
  else if (!cov && unitDimensionClash(basis, row.unit)) return { base: null, qty: null };
  let eff = base;
  if (row.seam_factor) eff *= 1 + Number(row.seam_factor);
  eff *= 1 + (Number(row.waste_pct) || 0);
  // `eff` is the un-rounded demand in the BASIS measure (SF of glue coverage, LF of base),
  // before coverage turns it into purchase units. The order report sums it across conditions
  // and rounds ONCE on the job total — rounding per condition first and then adding buys a
  // whole extra pail for every room that needed a splash.
  return { base: round2(base), qty: cov ? purchaseCeil(eff / cov) : round2(eff), eff };
}

// Pack size baked into a product name — "Ultrabond ECO 399 (1 gal / 4 gal pail)" ships in
// 4-gal pails, so 10 gal of it is 3 pails to buy. Only read from a parenthetical, and only
// the LAST size in it: "1 gal / 4 gal pail" lists the small container first, and the pail is
// what gets ordered. A name with no pack needs none — its unit already IS the purchase unit
// (a tube, a roll, a bag), so the quantity is the count.
// [\s-]* — pail-native labels hyphenate the size ("4-gal pail")
const PACK_IN_NAME = /(\d+(?:\.\d+)?)[\s-]*(gal|lb|kg|oz)\b\s*([a-z]+)?/gi;

export function packOf(name = "") {
  const paren = String(name).match(/\(([^)]*)\)/);
  if (!paren) return null;
  const found = [...paren[1].matchAll(PACK_IN_NAME)];
  if (!found.length) return null;
  const [, size, unit, container] = found[found.length - 1];
  const n = Number(size);
  return n > 0 ? { size: n, unit: unit.toLowerCase(), container: (container || unit).toLowerCase() } : null;
}

// How many containers to buy for `qty` of `unit`. Only converts when the pack is measured in
// the same unit as the quantity (10 gal out of 4-gal pails); a tube/roll/bag quantity is
// already a count and is returned as-is.
export function containersFor(qty, unit, pack) {
  if (!(qty > 0)) return null;
  if (!pack || normUnit(pack.unit) !== normUnit(unit)) return null;
  return { count: purchaseCeil(qty / pack.size), pack };
}

// The order report. Two questions the takeoff tabs do not answer:
//
//   LABOR is what gets installed, so it carries NO waste — the measured area, in SF, plus
//   the same quantity in the unit the line is actually priced in (carpet labor is sold by
//   the yard). Waste is material you buy and cut off; nobody lays it.
//
//   MATERIAL and SUNDRY are what gets bought, so they carry the waste the estimator set on
//   the condition. `buildupRowQty` runs a supporting row off the BASE area and applies only
//   that row's own waste — which is zero on every adhesive — so a 10%-waste carpet job was
//   ordering glue for the un-wasted area. Here the basis is grossed up first, then coverage
//   and pack size turn it into "3 pails", which is what actually goes on a PO.
export function orderReport(conditions, shapes, { supporting_waste = "own", newUnits = false, rollRows = null } = {}) {
  const rows = conditionTotals(conditions, shapes, { newUnits }).filter((r) => r.shape_count > 0);
  const condById = new Map(conditions.map((c) => [c.id, c]));
  const labor = [], material = [];
  // decision e (flooring trade check 2026-11-21): the order and its buy list carry the MAIN finish too (480 SY of
  // carpet, 29 cartons of tile were in no order export). A roll-goods condition with a figured cut plan is ordered from
  // the plan (rollReportRows: one row per family, ×N nested), once; every other finish line from its own row.
  const planOf = new Map();
  for (const p of rollRows || []) for (const id of p.condition_ids || [p.condition_id]) planOf.set(id, p);
  const planned = new Set();
  for (const r of rows) {
    const c = condById.get(r.id);
    const p = planOf.get(r.id);
    if (!p || planned.has(p) || !(p.order_qty > 0)) continue;
    planned.add(p);
    const fin = (c?.buildup || []).find((b) => b && b.role === "finish" && !b.alternate);
    material.push({ finish_tag: p.finish_tag || r.finish_tag, name: fin?.item || p.finish_tag || r.finish_tag, role: "finish",
      unit: p.order_unit || "", basis: "roll_plan", coverage: 0, waste_pct: 0, basis_qty: p.order_qty, qty: p.order_qty,
      eff: p.order_qty });
  }
  for (const r of rows) {
    const c = condById.get(r.id);
    const w = 1 + (r.waste_pct || 0) / 100;
    for (const b of (c?.buildup || [])) {
      if (!b || !(b.item || b.role)) continue;
      if (b.role === "finish" && planOf.has(r.id)) continue;   // ordered from its cut plan above
      // a row that exists only in a bid alternate is not on the base order (lib/alternates.js)
      if (b.alternate) continue;
      const isLabor = b.role === "labor";
      // labor: as installed. material: as ordered. attic stock: as INSTALLED too — it is a
      // percentage of what goes down, never of the wasted order (AtticStockReq)
      // the finish line carries its own waste (it IS the condition's waste), so it is never scaled again
      const scale = isLabor || b.role === "attic_stock" || b.role === "finish" || supporting_waste !== "finish" ? 1 : w;
      const { base, qty, eff } = buildupRowQty(b, {
        sf: r.total_sf * scale, wall: r.wall_sf * scale, lf: r.lf * scale, ea: r.ea,
        newUnits: newUnits || !!c.trade, cy: (() => { const v = volumeFromArea(r.floor_sf || 0, c.params?.depth_ft, c.parameter_metadata?.depth_ft); return v == null ? null : v * scale; })(),
        stair: r.stair ? Object.fromEntries(Object.entries(r.stair).map(([k, v]) => [k, v * scale])) : null, cond: c,
      });
      if (qty == null) continue;
      const name = b.item || b.role;
      const cov = Number(b.coverage) || 0;
      if (isLabor) {
        // What actually gets installed, in the measure the takeoff was taken in — base is
        // run in linear feet, so reporting it as SF would be a number that means nothing.
        const bs = b.basis || "area_sf";
        const install = round2(bs === "perimeter_lf" ? r.lf : bs === "wall_sf" ? r.wall_sf
          : bs === "count" ? r.ea : r.total_sf);
        labor.push({ finish_tag: r.finish_tag, name, unit: b.unit || "", basis: bs,
          install, measure: bs === "perimeter_lf" ? "LF" : bs === "count" ? "EA" : "SF",
          qty: round2(base), eff });
      } else {
        material.push({ finish_tag: r.finish_tag, name, role: b.role || "", unit: b.unit || "",
          basis: b.basis || "area_sf", coverage: cov, waste_pct: supporting_waste === "finish" && b.role !== "finish" ? (r.waste_pct || 0) : round2(((1 + (Number(b.waste_pct) || 0)) * scale - 1) * 100),
          basis_qty: round2(base), qty: round2(cov ? eff / cov : eff), eff });
      }
    }
  }
  // Combined: labor by line item, material by product. The buy list rounds ONCE, on the job
  // total — coverage and pack size applied to the summed demand, not to each condition.
  const roll = (list, seed, amount) => {
    const by = new Map();
    for (const x of list) {
      // A shared label does not turn gallons into pails, SY into SF, or
      // different installation measures into a meaningful subtotal.
      const k = JSON.stringify([x.name.trim().toLowerCase().replace(/\s+/g, " "), normUnit(x.unit), x.measure || ""]);
      if (!by.has(k)) by.set(k, seed(x));
      const t = by.get(k);
      t.raw += amount(x);
      if (x.install != null) { t.install = round2((t.install || 0) + x.install); t.measure = x.measure; }
      if (!t.tags.includes(x.finish_tag)) t.tags.push(x.finish_tag);
      if (x.coverage && t.coverage && x.coverage !== t.coverage) t.mixed_coverage = true;
    }
    return [...by.values()];
  };
  const laborTotal = roll(labor, (x) => ({ name: x.name, unit: x.unit, raw: 0, install: 0,
    measure: x.measure, tags: [] }), (x) => x.eff)
    .map(({ raw, ...t }) => ({ ...t, qty: round2(raw) }));
  // Accumulate PURCHASE units, not basis units. One product can sit on two coverage rates —
  // ECO 399 is 250 sf/gal under a carpet-tile nap roller and 185 under the resilient U-notch
  // — and summing SF to divide by one of them would price the whole job at whichever
  // condition happened to be seen first. Convert per condition, sum, then round ONCE.
  const materialTotal = roll(material, (x) => ({ name: x.name, unit: x.unit, role: x.role,
    coverage: x.coverage, pack: packOf(x.name), raw: 0, tags: [] }),
    (x) => (x.coverage ? x.eff / x.coverage : x.eff))
    .map(({ raw, ...t }) => {
      const qty = t.coverage ? purchaseCeil(raw) : round2(raw);
      return { ...t, qty, containers: containersFor(qty, t.unit, t.pack) };
    });
  return { labor, material, laborTotal, materialTotal };
}

// Voided sheets (the same rule as the estimate commit, backend/voided.py): takeoff on a voided sheet stays on the sheet
// but is not counted. One registry, set by the canvas from the server's answer, read by every total below, so the
// canvas and the estimate never disagree.
let VOIDED = new Set();
const canonSheet = (id) => { const s = String(id ?? "").trim(); return s.endsWith("#1") ? s.slice(0, -2) : s; };
export function setVoidedSheets(keys) { VOIDED = new Set([...(keys || [])].map(canonSheet)); }
export const isVoidedSheet = (id) => VOIDED.size > 0 && VOIDED.has(canonSheet(id));
export const countingShapes = (shapes) => (VOIDED.size ? (shapes || []).filter((s) => !isVoidedSheet(s?.sheet_id)) : shapes);

export function conditionTotals(conditions, shapes, { newUnits = false } = {}) {
  shapes = countingShapes(shapes);
  return conditions.map((c) => {
    const mult = c.multiplier || 1;
    const finishRow = (c.buildup || []).find((r) => r.role === "finish");
    const wasteFrac = Math.max(0, Number(finishRow?.waste_pct) || 0);
    const w = 1 + wasteFrac;
    const cs = shapes.filter((s) => s.condition_id === c.id);
    let floor = 0, wall = 0, border = 0, lf = 0, ea = 0;
    const stair = {};
    for (const s of cs) {
      const cp = s.computed || {};
      // a stair flight / landing region carries its figured stairs (lib/stairs.js)
      if ((s.measure_role || "floor_area") === "floor_area" && cp.stair) for (const k of STAIR_BASIS) stair[k] = (stair[k] || 0) + (Number(cp.stair[k]) || 0);
      switch (s.measure_role) {
        case "deduct":
        case "floor_area": floor += shapeFloorDelta(s); break;
        case "surface_area": wall += cp.area_sf || 0; break;
        case "linear": lf += cp.perimeter_lf || 0; border += cp.area_sf || 0; break;
        case "count": ea += cp.count || 1; break;
        default: break;
      }
    }
    floor *= mult; wall *= mult; border *= mult; lf *= mult; ea *= mult;
    for (const k of Object.keys(stair)) stair[k] = round2(stair[k] * mult);
    const total = floor + wall + border;
    // supporting materials: each row's qty off THIS condition's quantities, its
    // own waste already inside (see buildupRowQty). area_sf basis = the
    // condition's TOTAL SF (floor + wall + border) — what the commit writes into
    // measure.area_sf and what the engine prices off.
    const materials = (c.buildup || []).filter((r) => r && r.role !== "finish" && (r.item || r.role)).map((r) => {
      const { base, qty } = buildupRowQty(r, { sf: total, wall, lf, ea, stair, cond: c, newUnits: newUnits || !!c.trade, cy: volumeFromArea(floor, c.params?.depth_ft, c.parameter_metadata?.depth_ft) });
      return {
        name: r.item || r.role, role: r.role || "", unit: r.unit || "",
        basis: r.basis || "area_sf", coverage: Number(r.coverage) || 0,
        seam_factor: Number(r.seam_factor) || 0,
        waste_pct: round2((Number(r.waste_pct) || 0) * 100),
        base_qty: base, qty: qty == null ? 0 : qty,
      };
    });
    return {
      id: c.id, finish_tag: c.finish_tag, color: c.color, fill: c.fill, hatch: c.hatch,
      multiplier: mult, waste_pct: round2(wasteFrac * 100), shape_count: cs.length,
      floor_sf: round2(floor), wall_sf: round2(wall), border_sf: round2(border),
      lf: round2(lf), ea,
      ...(Object.keys(stair).length ? { stair } : {}),
      total_sf: round2(total),
      // a volume condition's CY (footprint x depth, multiplier in): what a revision of a slab or footing moved
      cy: c.measure_kind === "volume" ? round2(volumeFromArea(floor, c.params?.depth_ft, c.parameter_metadata?.depth_ft) || 0) : 0,
      // ...and the CY ordered: that pour with its waste (the "CY ordered" a revision compare shows)
      cy_net: c.measure_kind === "volume" ? round2((volumeFromArea(floor, c.params?.depth_ft, c.parameter_metadata?.depth_ft) || 0) * w) : 0,
      // waste-adjusted (order quantities; EA never wastes)
      floor_sf_net: round2(floor * w), wall_sf_net: round2(wall * w),
      border_sf_net: round2(border * w), lf_net: round2(lf * w),
      total_sf_net: round2(total * w),
      sy_net: round2((total * w) / 9),
      materials,
    };
  });
}

// Per-sheet base quantities: where the takeoff lives in the drawing set, one
// row per (sheet, condition) that actually has shapes. BASE measured numbers
// only — no multiplier, no waste: those are ordering concerns and apply at
// condition level (conditionTotals). This is for reconciling sheet by sheet.
export function sheetTotals(conditions, shapes) {
  shapes = countingShapes(shapes);
  const condById = new Map(conditions.map((c) => [c.id, c]));
  const acc = new Map();   // sheet_id \x00 condition_id -> row
  for (const s of shapes) {
    const c = condById.get(s.condition_id);
    if (!c || !s.sheet_id) continue;
    const key = `${s.sheet_id}\x00${c.id}`;
    let row = acc.get(key);
    if (!row) { row = { sheet_id: s.sheet_id, id: c.id, finish_tag: c.finish_tag, floor_sf: 0, wall_sf: 0, border_sf: 0, lf: 0, ea: 0 }; acc.set(key, row); }
    const cp = s.computed || {};
    switch (s.measure_role) {
      case "deduct":
      case "floor_area": row.floor_sf += shapeFloorDelta(s); break;
      case "surface_area": row.wall_sf += cp.area_sf || 0; break;
      case "linear": row.lf += cp.perimeter_lf || 0; row.border_sf += cp.area_sf || 0; break;
      case "count": row.ea += cp.count || 1; break;
      default: break;
    }
  }
  const condOrder = new Map(conditions.map((c, i) => [c.id, i]));
  return [...acc.values()]
    .map((r) => ({ ...r, floor_sf: round2(r.floor_sf), wall_sf: round2(r.wall_sf), border_sf: round2(r.border_sf), lf: round2(r.lf) }))
    .sort((a, b) => a.sheet_id.localeCompare(b.sheet_id) || condOrder.get(a.id) - condOrder.get(b.id));
}

// Combined buy list: same-named materials summed across all conditions (each
// condition is rounded to whole units first, then summed — you order per condition).
// A condition's materials that are BOUGHT: its labor rows (installed, not ordered — the Labor tab and the order report
// list them) are left out of the materials lists and the buy list (flooring trade check 2026-11-21: "Install carpet
// tile 682.58 sf" was printed under "Material (combined)").
export const supportingMaterials = (row) => (row?.materials || []).filter((m) => m.role !== "labor");

export function materialsSummary(rows) {
  const map = new Map();
  for (const r of rows) for (const m of supportingMaterials(r)) {
    const key = `${m.name}\x00${m.unit}`;
    const cur = map.get(key) || { name: m.name, unit: m.unit, qty: 0 };
    cur.qty += m.qty;
    map.set(key, cur);
  }
  return [...map.values()].map((x) => ({ ...x, qty: round2(x.qty) }));
}

export function grandTotals(rows) {
  const sum = (k) => rows.reduce((n, r) => n + (r[k] || 0), 0);
  return {
    total_sf: round2(sum("total_sf")), total_sf_net: round2(sum("total_sf_net")),
    lf: round2(sum("lf")), lf_net: round2(sum("lf_net")),
    ea: sum("ea"), sy_net: round2(sum("sy_net")),
  };
}

// ─── Report/export layer (additive — everything above is frozen) ────────────

// Sheet-key comparator: file name (localeCompare) then page number — the
// `file` / `file#page` key convention (page 1 = bare file name; pages 2+ =
// "name#page", split on the LAST '#' and only when the tail is numeric, since
// file names may contain '#'). Local, pdfjs-free twin of sheets.js
// parseSheetKey so this module stays a leaf; keep the two in lockstep.
export function compareSheetKeys(a, b) {
  const parse = (key) => {
    const i = key.lastIndexOf("#");
    if (i > 0 && /^\d+$/.test(key.slice(i + 1))) return { file: key.slice(0, i), page: parseInt(key.slice(i + 1), 10) };
    return { file: key, page: 1 };
  };
  const pa = parse(String(a)), pb = parse(String(b));
  return pa.file.localeCompare(pb.file) || pa.page - pb.page;
}

// Sheet-grouped ORDERED quantities for the Takeoffs panel's group-by-sheet
// view — deliberately different from sheetTotals above (base quantities):
// each group's rows are conditionTotals restricted to that sheet's shapes, so
// waste and ×N apply per slice and every column keeps its ungrouped meaning.
// Returns [{ sheet_id, rows }] in canonical file→page order; a condition
// traced on N sheets appears in N groups and the per-group sums reconcile to
// the ungrouped condition row.
//   - Rows carry per-slice materials with per-slice ceil — display only,
//     never aggregate (summing per-slice ceils overstates the buy; the
//     combined materials summary stays computed ungrouped).
//   - Negative slices (a deduct on a different sheet than its positive area)
//     are returned as-is, never clamped.
//   - Empty groups dropped: orphan shapes (dead condition_id) can make a
//     sheet all-orphan, mirroring the sheetTotals guard; shapes without a
//     sheet_id are skipped the same way sheetTotals skips them.
export function sheetGroupedRows(conditions, shapes) {
  shapes = countingShapes(shapes);
  const bySheet = new Map();        // sheet_id → that sheet's shapes
  for (const s of shapes) {
    if (!s.sheet_id) continue;
    let arr = bySheet.get(s.sheet_id);
    if (!arr) { arr = []; bySheet.set(s.sheet_id, arr); }
    arr.push(s);
  }
  const order = [...bySheet.keys()].sort((ka, kb) => compareSheetKeys(String(ka), String(kb)));
  return order.map((sheet_id) => ({
    sheet_id,
    rows: conditionTotals(conditions, bySheet.get(sheet_id)).filter((r) => r.shape_count > 0),
  })).filter((g) => g.rows.length);
}

// Label-grouped ORDERED quantities for the group-by-label view — the
// shape-level analogue of sheetGroupedRows: bucket shapes by shape.label
// (absent → the "Unlabeled" bucket), then conditionTotals per bucket so waste
// and ×N apply per slice and every column keeps its ungrouped meaning. A
// condition that spans labels appears in each of its buckets — the slice math
// splits it for free, and the per-bucket sums reconcile to the ungrouped row.
// Returns [{ value, label, rows }] ordered vocabulary-first (in the project's
// stored order) → ad-hoc values (sorted) → Unlabeled last (value null, so a
// renderer can style it as the unassigned bucket). Same per-slice materials
// caveat as sheetGroupedRows. Empty buckets dropped.
export function labelGroupedRows(conditions, shapes, shapeLabels = []) {
  shapes = countingShapes(shapes);
  const byLabel = new Map();        // label value → that bucket's shapes ("" key = Unlabeled)
  for (const s of shapes) {
    const v = shapeLabelValue(s);   // "" when unassigned
    let arr = byLabel.get(v);
    if (!arr) { arr = []; byLabel.set(v, arr); }
    arr.push(s);
  }
  const vocab = (Array.isArray(shapeLabels) ? shapeLabels : []).filter((v) => byLabel.has(v));
  const adhoc = [...byLabel.keys()].filter((v) => v && !vocab.includes(v)).sort();
  const order = [...vocab, ...adhoc, ...(byLabel.has("") ? [""] : [])];   // Unlabeled always last
  return order.map((v) => ({
    value: v || null,               // null = Unlabeled
    label: v || "Unlabeled",
    rows: conditionTotals(conditions, byLabel.get(v)).filter((r) => r.shape_count > 0),
  })).filter((g) => g.rows.length);
}

// Family-grouped ORDERED quantities — the condition-level analogue of
// sheetGroupedRows/labelGroupedRows, for a finish measured as several variants
// (sheet vinyl on the 1st floor + the 2nd floor, one family, different sealers).
// Each group is one family's conditionTotals rows plus a `subtotal` row summing
// the quantity columns, so the sheet can show per-floor lines AND the number for
// the scope as a whole.
//   - Grouping is by `family_id`; a condition without one is its own group of
//     size 1, so a caller can render every condition through this one shape.
//   - Group order and row order both follow `conditions` (canonical — the 1–9
//     hotkeys are positional and the payload serializes it).
//   - The subtotal sums quantities ONLY. Materials are deliberately absent: each
//     variant's rows are its own (that IS the feature), and per-row ceils don't
//     add — the combined buy stays materialsSummary over the ungrouped rows.
//   - Rows with no shapes are dropped, matching the other grouped views; a
//     family whose variants are all unmeasured drops out entirely.
export function familyGroupedRows(conditions, shapes) {
  const rowsById = new Map(conditionTotals(conditions, shapes).map((r) => [r.id, r]));
  const groups = new Map();
  for (const c of conditions) {
    const row = rowsById.get(c.id);
    if (!row || row.shape_count <= 0) continue;
    const key = c.family_id || `solo:${c.id}`;
    if (!groups.has(key)) {
      groups.set(key, { family_id: c.family_id || null, name: baseTagOf(c.finish_tag), rows: [] });
    }
    groups.get(key).rows.push(row);
  }
  const sum = (rows, f) => round2(rows.reduce((n, r) => n + (Number(r[f]) || 0), 0));
  return [...groups.values()].map((g) => ({
    ...g,
    subtotal: {
      finish_tag: `${g.name} total`,
      variants: g.rows.length,
      shape_count: g.rows.reduce((n, r) => n + r.shape_count, 0),
      floor_sf: sum(g.rows, "floor_sf"), wall_sf: sum(g.rows, "wall_sf"),
      border_sf: sum(g.rows, "border_sf"), lf: sum(g.rows, "lf"),
      ea: g.rows.reduce((n, r) => n + (Number(r.ea) || 0), 0),
      total_sf: sum(g.rows, "total_sf"),
      floor_sf_net: sum(g.rows, "floor_sf_net"), wall_sf_net: sum(g.rows, "wall_sf_net"),
      border_sf_net: sum(g.rows, "border_sf_net"), lf_net: sum(g.rows, "lf_net"),
      total_sf_net: sum(g.rows, "total_sf_net"), sy_net: sum(g.rows, "sy_net"),
    },
  }));
}

// Derived metric (a common takeoff-tool convention): vertical wall SF = floor-area perimeters × the
// condition's height. Display-only (never in condition rows or the CSV): a
// floor perimeter includes door openings and shared walls, so this is a
// read-it-yourself ceiling estimate, not an order quantity.
export function verticalWallSf(shapes, conditionId, heightFt, multiplier = 1) {
  shapes = countingShapes(shapes);
  const h = Number(heightFt) || 0;
  if (h <= 0) return 0;
  const perim = shapes
    .filter((s) => s.condition_id === conditionId && s.measure_role === "floor_area")
    .reduce((n, s) => n + (s.computed?.perimeter_lf || 0), 0);
  return round2(perim * h * (multiplier || 1));
}

// CSV cell escaping, local so this module stays a leaf. Formula-injection
// guard: STRING cells starting `=` `+` `-` `@` or a tab get a leading `'` so
// spreadsheet apps render them as text instead of executing them — the same
// reasoning as xlsx.js writing every string as an inline string. The typeof
// check runs BEFORE the String() coercion so numbers pass through untouched
// (a -12.5 deduct cell must stay -12.5, not become '-12.5). The prefix is
// applied BEFORE the quote test, so a formula-shaped cell that also contains
// a comma/quote gets the prefixed text quoted as a whole.
export { csvEsc } from "./csv.js";

// The base-quantities footnote under the CSV's by-sheet section. The
// sheetTotals rows are base (unmultiplied, unwasted) by design, so the note is
// unconditional whenever the section is emitted — same wording family as the
// xlsx "By sheet" tab. Changing a character here changes the CSV golden.
export const BY_SHEET_BASE_NOTE =
  "By-sheet rows show measured (base) quantities; multiplier and waste apply at condition level";

// CSV: one row per condition with the SAME columns as the xlsx Summary tab
// (Finish / Shapes / Multiplier / Waste % / Floor / Wall / Border / Total /
// LF / EA / the two net columns / SY-unless-metric), then a TOTAL row, then
// data-gated sections: supporting materials (quantities only — exports
// NEVER carry dollars), per-sheet base quantities (sheetTotals rows), and —
// only when some shape is labeled — per-label ordered quantities. Metric
// display converts through areaVal/lenVal at serialization (round2 after
// conversion); internal feet are untouched and imperial output is unconverted.
/**
 * @param {any[]} rows conditionTotals() rows (shapeless conditions filtered out)
 * @param {{projectName?: string, units?: "imperial"|"metric",
 *   bySheet?: any[]|null, sheetLabel?: ((sheetId: any) => string)|null,
 *   byLabel?: Array<{value: string|null, rows: any[]}>|null}} [opts]
 *   bySheet = sheetTotals() rows; byLabel = labelGroupedRows() result — pass
 *   null/empty to omit either section (a label-less project's CSV must stay
 *   byte-free of the by-label section).
 * @returns {string}
 */
export function totalsToCsv(rows, { projectName = "", units = "imperial", bySheet = null, sheetLabel = null, byLabel = null, rollRows = null } = {}) {
  const M = units === "metric";
  const AU = areaUnit(units), LU = lenUnit(units);
  const av = (v) => (M ? round2(areaVal(Number(v) || 0, units)) : v);
  const lv = (v) => (M ? round2(lenVal(Number(v) || 0, units)) : v);
  // roll-goods columns (port of OT #136's report seam): appended ONLY when a
  // condition actually figured a roll layout, so a roll-less project's CSV is
  // byte-identical. No TOTAL cells — order footage across different roll
  // widths doesn't sum into one meaningful number.
  const roll = Array.isArray(rollRows) && rollRows.length ? new Map(rollRows.map((r) => [r.condition_id, r])) : null;
  const header = ["Condition", "Shapes", "Multiplier", "Waste %", `Area ${AU}`, `Wall ${AU}`, `Border ${AU}`,
    `Total ${AU}`, LU, "EA", `Total ${AU} (w/ waste)`, `${LU} (w/ waste)`, ...(M ? [] : ["SY (w/ waste)"]),
    ...(roll ? [`Roll Order ${LU}`, "Rolls"] : [])];
  const lines = [header.map(csvEsc).join(",")];
  for (const r of rows) {
    const rr = roll ? roll.get(r.id) : null;
    lines.push([r.finish_tag, r.shape_count, r.multiplier, r.waste_pct,
      av(r.floor_sf), av(r.wall_sf), av(r.border_sf), av(r.total_sf), lv(r.lf), r.ea,
      av(r.total_sf_net), lv(r.lf_net), ...(M ? [] : [r.sy_net]),
      ...(roll ? [rr ? lv(rr.order_lf) : "", rr ? rr.rolls : ""] : [])].map(csvEsc).join(","));
  }
  // TOTAL row mirrors the xlsx Summary total: "TOTAL" under Finish, grand
  // totals where they exist, blank otherwise (floor/wall/border don't total —
  // total_sf is their sum).
  const g = grandTotals(rows);
  lines.push(["TOTAL", "", "", "", "", "", "", av(g.total_sf), lv(g.lf), g.ea,
    av(g.total_sf_net), lv(g.lf_net), ...(M ? [] : [g.sy_net]),
    ...(roll ? ["", ""] : [])].map(csvEsc).join(","));

  // supporting materials — per condition, then the combined buy list.
  // Quantities/coverage only, straight off the build-up rows: NO price fields
  // exist on these rows and none may ever be added to an export. Coverage
  // rates deliberately stay as entered (SF/LF-based) in metric mode, matching
  // the xlsx Materials tab.
  const basisLabel = (b) => (b === "perimeter_lf" ? LU : b === "count" ? "EA" : b === "wall_sf" ? `Wall ${AU}` : AU);
  const perCond = [];
  for (const r of rows) for (const m of supportingMaterials(r)) {
    perCond.push([r.finish_tag, m.name, m.role, m.qty, m.unit,
      m.coverage ? `1 ${m.unit || "unit"} / ${m.coverage} ${basisLabel(m.basis)}` : "—", m.waste_pct]);
  }
  if (perCond.length) {
    lines.push("");
    lines.push(["Condition", "Material", "Role", "Qty", "Unit", "Coverage", "Waste %"].map(csvEsc).join(","));
    for (const row of perCond) lines.push(row.map(csvEsc).join(","));
    lines.push("");
    lines.push(["Material (combined)", "Qty", "Unit"].map(csvEsc).join(","));
    for (const s of materialsSummary(rows)) lines.push([s.name, s.qty, s.unit].map(csvEsc).join(","));
  }

  // per-sheet base quantities (sheetTotals rows — already rounded). The raw
  // persistent sheet id always rides along because display labels are
  // session-volatile.
  if (bySheet && bySheet.length) {
    lines.push("");
    lines.push(["Sheet", "Sheet ID", "Condition", `Area ${AU}`, `Wall ${AU}`, `Border ${AU}`, LU, "EA"].map(csvEsc).join(","));
    for (const r of bySheet) {
      const label = sheetLabel ? sheetLabel(r.sheet_id) : r.sheet_id;
      lines.push([label, r.sheet_id, r.finish_tag, av(r.floor_sf), av(r.wall_sf), av(r.border_sf), lv(r.lf), r.ea].map(csvEsc).join(","));
    }
    lines.push("# " + BY_SHEET_BASE_NOTE);
  }

  // per-label ORDERED quantities (waste/×N applied per bucket), matching the
  // panel's group-by-label view; only emitted when a byLabel result is passed
  // (some shape is labeled), so a label-less project's CSV stays byte-identical.
  if (byLabel && byLabel.length) {
    lines.push("");
    lines.push(["Label", "Condition", `Area ${AU}`, `Wall ${AU}`, `Border ${AU}`, LU, "EA"].map(csvEsc).join(","));
    for (const gp of byLabel) {
      const name = gp.value || "Unlabeled";
      for (const row of gp.rows) lines.push([name, row.finish_tag, av(row.floor_sf), av(row.wall_sf), av(row.border_sf), lv(row.lf), row.ea].map(csvEsc).join(","));
    }
  }

  const title = projectName ? `# ${projectName} — OpenTakeoff report\n` : "";
  return title + lines.join("\n") + "\n";
}

// Report JSON envelope — schema spline.takeoff_report.v1. Extracted pure so
// the key set is testable (scripts/test_totals_export.mjs pins it; schema
// drift fails there). v1 is additive-only: new keys APPEND after the existing
// ones and every key is always emitted — empty arrays, never conditionally
// absent — so the shape stays deterministic for downstream parsers. All
// quantities are RAW internal feet (SF/LF/SY keys); `units` says so and
// `display_units` records what the exporting user was reading. Quantities
// only, end to end — no dollar/price fields anywhere in this envelope.
//   - sheets[] is the union of the scale store and the level store, in
//     canonical file→page order. units_per_px is feet per baseline-render
//     pixel — stable because stored scales are always baseline-normalized
//     (the render-invariant rule), but an app-internal figure; null when the
//     sheet has a level and no scale yet.
/**
 * @param {{projectName?: string, rows?: any[], bySheet?: any[],
 *   scaleInfo?: Array<{sheet_id: any, units_per_px?: number}>,
 *   sheetLevels?: Record<string, string>, markups?: any[],
 *   sheetLabel?: ((sheetId: any) => string)|null, shapeLabels?: string[],
 *   byLabel?: Array<{value: string|null, rows: any[]}>, displayUnits?: string}} args
 */
export function reportJson({ projectName = "", rows = [], bySheet = [], scaleInfo = [], sheetLevels = {}, markups = [], approvals = [], sheetLabel = null, shapeLabels = [], byLabel = [], displayUnits = "imperial", rollGoods = [] }) {
  const label = (id) => (sheetLabel ? sheetLabel(id) : id);
  const levels = sheetLevels && typeof sheetLevels === "object" ? sheetLevels : {};
  const uppByKey = new Map();
  for (const si of (Array.isArray(scaleInfo) ? scaleInfo : [])) {
    if (si && si.sheet_id != null) uppByKey.set(si.sheet_id, si.units_per_px ?? null);
  }
  const sheetKeys = [...new Set([...uppByKey.keys(), ...Object.keys(levels)])]
    .sort((a, b) => compareSheetKeys(String(a), String(b)));
  return {
    schema: "spline.takeoff_report.v1",
    project_name: projectName || null,
    generated_with: "OpenTakeoff",
    sheets: sheetKeys.map((k) => ({ sheet_id: k, sheet: label(k), units_per_px: uppByKey.get(k) ?? null, level: levels[k] ?? null })),
    conditions: rows,
    // sheetTotals rows: BASE quantities (no ×N, no waste), one per
    // sheet×condition, with the display name added beside the raw id
    by_sheet: (Array.isArray(bySheet) ? bySheet : []).map((r) => ({ ...r, sheet: label(r.sheet_id) })),
    totals: grandTotals(rows),
    materials: materialsSummary(rows),
    // full markup register (dollar-free by construction: type/where/text).
    // rfi_id is deliberately omitted — this export carries no RFI register to
    // resolve it against.
    markups: (Array.isArray(markups) ? markups : []).map((m) => ({ type: m.type, sheet_id: m.sheet_id, sheet: label(m.sheet_id), text: m.text || "", id: m.id ?? null })),
    // shape-level phase/area labels: shape_labels is the project vocabulary;
    // by_label is the group-by-label breakdown — ORDERED per-bucket quantities
    // (waste/×N applied), unlike the BASE by_sheet reference above.
    shape_labels: (Array.isArray(shapeLabels) ? shapeLabels : []).filter((v) => typeof v === "string" && v.trim()),
    by_label: (Array.isArray(byLabel) ? byLabel : []).map((gp) => ({
      label: gp.value ?? null,   // null = Unlabeled
      rows: (gp.rows || []).map((r) => ({ id: r.id, finish_tag: r.finish_tag, floor_sf: r.floor_sf, wall_sf: r.wall_sf, border_sf: r.border_sf, lf: r.lf, ea: r.ea, total_sf: r.total_sf, total_sf_net: r.total_sf_net })),
    })),
    units: "imperial (SF/LF — raw internal values)",
    display_units: displayUnits === "metric" ? "metric" : "imperial",
    // roll_goods APPENDS last (additive-only v1; port of OT #136): one row per
    // roll-goods condition — the figured order (order_lf / rolls / order_qty
    // in the condition's sell unit, ×N applied like every reported quantity)
    // beside the measured quantities the conditions[] rows carry. Always
    // emitted; empty for projects with no roll-goods conditions, so every
    // prior export round-trips byte-identically except this one key.
    roll_goods: Array.isArray(rollGoods) ? rollGoods : [],
    // approval seals (lib/approvals.js) — OpenTakeoff burns this split onto the
    // marked-set cover; this app writes no PDF, so the report IS the deliverable
    // that carries it. `tally` is the ink/pencil split for the whole export
    // (how much a human APPROVED vs what an agent merely marked); the register
    // resolves each seal to its sheet and, when it targets one, its shape.
    // Always emitted, zero-filled — a never-sealed project round-trips with
    // the same keys rather than a shape-shifting schema.
    approvals: {
      tally: approvalTally(approvals),
      register: (Array.isArray(approvals) ? approvals : []).map((a) => ({
        id: a.id ?? null, actor: a.actor, sheet_id: a.sheet_id, sheet: label(a.sheet_id),
        shape_id: a.shape_id ?? null, ts: a.ts ?? null,
      })),
    },
  };
}

export function downloadText(filename, text, type = "text/plain") {
  const blob = new Blob([text], { type });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = safeFilename(filename);
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Per-condition quantities for the Takeoffs panel rows (the open sheets, or the whole project with `sheets` null):
 *  accepted takeoff only, as the estimate counts it; `pending` is how many unreviewed suggestions (an AI proposal, a
 *  revision's carried takeoff) wait on the condition. Counting them made a carried 219 SF read 438 SF here while the
 *  Conditions list and the estimate said 219 (doors trade check 2026-11-21). */
export function conditionRows(conditions, shapes, sheets = null, stairOf = null) {
  const keySet = sheets ? new Set(sheets) : null;
  const byCond = new Map();
  for (const s of shapes || []) {
    if (keySet && !keySet.has(s.sheet_id)) continue;
    const a = byCond.get(s.condition_id);
    if (a) a.push(s); else byCond.set(s.condition_id, [s]);
  }
  const m = new Map();
  for (const c of conditions || []) {
    const all = byCond.get(c.id) || [];
    const cs = all.filter((s) => s?.origin?.reviewed !== false && !isVoidedSheet(s?.sheet_id));
    const mult = c.multiplier || 1;
    m.set(c.id, {
      id: c.id,
      floor_sf: cs.reduce((n, s) => n + shapeFloorDelta(s), 0) * mult,
      lf: cs.reduce((n, s) => n + (s.measure_role === "linear" ? (s.computed?.perimeter_lf || 0) : 0), 0) * mult,
      ea: cs.reduce((n, s) => n + (s.measure_role === "count" ? (s.computed?.count || 1) : 0), 0) * mult,
      wall_sf: cs.reduce((n, s) => n + (s.measure_role === "surface_area" ? (s.computed?.area_sf || 0) : 0), 0) * mult,
      ...(stairOf ? { stair: stairOf(cs, mult) } : {}),
      shape_count: cs.length,
      pending: all.filter((s) => s?.origin?.reviewed === false).length,
    });
  }
  return m;
}
