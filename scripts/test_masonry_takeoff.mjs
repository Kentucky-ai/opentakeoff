// Masonry (CMU) estimate arithmetic: wall SF by height, openings deducted, blocks with waste, bond beam, lintels, rebar,
// grout, mortar, labor. Fictional building and fictional prices; every figure is also worked by hand below, so the
// assembly engine is held to the cent against plain arithmetic (pass 2, masonry lane).
import assert from "node:assert/strict";
import { testAssembly } from "../frontend/src/lib/assemblyCalc.js";

const cents = (x) => Math.round(x * 100) / 100;
// 50 x 30 ft footprint rectangle plus no returns: 160 LF of 8" CMU wall, 12 ft high; 2 doors 3x7 and 3 windows 4x4.
const env = { perimeter_lf: 160, height_ft: 12, opening_sf: 2 * 21 + 3 * 16, opening_lf: 2 * 3 + 3 * 4, bearing_ft: 2 * 5,
  bar_spacing_in: 48, block_len_in: 16 };
const book = {
  items: [{ id: "blk", name: "8x8x16 CMU", unit_cost: 2.35 }, { id: "bb", name: "8x8x16 bond beam block", unit_cost: 3.1 },
          { id: "lint", name: "8in lintel block", unit_cost: 3.4 }, { id: "bar", name: "#5 rebar", unit_cost: 0.82 },
          { id: "grout", name: "Grout", unit_cost: 165.0 }, { id: "mortar", name: "Mortar bag", unit_cost: 9.75 }],
  crews: [{ id: "mason", hourly_rate: 96.0 }],
  productivity: [{ id: "lay", crew_id: "mason", units_per_hour: 14 }] };
const asm = { measure_kind: "linear", components: [
  { key: "blocks", unit: "ea", basis: "formula", qty_formula: "perimeter_lf * height_ft - opening_sf", coverage: 0.888889, waste_pct: 0.05, cost_item_ref: "blk" },
  { key: "bond", unit: "ea", basis: "formula", qty_formula: "perimeter_lf * 12 / block_len_in", coverage: 1, waste_pct: 0.03, cost_item_ref: "bb" },
  { key: "lintel", unit: "ea", basis: "formula", qty_formula: "(opening_lf + bearing_ft) * 12 / block_len_in", coverage: 1, waste_pct: 0, cost_item_ref: "lint" },
  { key: "rebar", unit: "lf", basis: "formula", qty_formula: "perimeter_lf * 12 / bar_spacing_in * height_ft", waste_pct: 0.1, cost_item_ref: "bar" },
  { key: "grout", unit: "cy", basis: "formula", qty_formula: "(perimeter_lf * height_ft - opening_sf) * 0.0185", waste_pct: 0.05, cost_item_ref: "grout" },
  { key: "mortar", unit: "bag", basis: "formula", qty_formula: "(perimeter_lf * height_ft - opening_sf) / 0.888889 * 0.03", coverage: 1, waste_pct: 0, cost_item_ref: "mortar" },
  { key: "labor", unit: "hr", basis: "formula", qty_formula: "perimeter_lf * height_ft - opening_sf", waste_pct: 0, productivity_ref: "lay" }] };
const got = testAssembly(asm, env, book);
const by = Object.fromEntries(got.rows.map((r) => [r.component.key, r]));

// by hand
const gross = 160 * 12, net = gross - 90;                                  // 1920 gross, 1830 net SF
assert.equal(net, 1830);
const blocks = Math.ceil(net * 1.05 / 0.888889 - 1e-9);                    // 1830 x 1.05 = 1921.5 SF -> 2161.69 -> 2162
assert.equal(by.blocks.order, blocks); assert.equal(blocks, 2162);
assert.equal(cents(by.blocks.extended), cents(2162 * 2.35));               // $5,080.70
const bond = Math.ceil(160 * 12 / 16 * 1.03 - 1e-9);                       // 120 x 1.03 = 123.6 -> 124
assert.equal(by.bond.order, bond); assert.equal(cents(by.bond.extended), cents(124 * 3.1));
const lintel = Math.ceil((18 + 10) * 12 / 16 - 1e-9);                      // 28 LF -> 21 blocks
assert.equal(by.lintel.order, lintel); assert.equal(cents(by.lintel.extended), cents(21 * 3.4));
const rebarLf = 160 * 12 / 48 * 12 * 1.1;                                  // 40 bars x 12 ft x 1.10 = 528 LF
assert.ok(Math.abs(by.rebar.order - rebarLf) < 1e-6); assert.equal(cents(by.rebar.extended), cents(528 * 0.82));
const groutCy = net * 0.0185 * 1.05;                                       // 35.5466 CY
assert.ok(Math.abs(by.grout.order - groutCy) < 1e-6); assert.equal(cents(by.grout.extended), cents(groutCy * 165));
const bags = Math.ceil(net / 0.888889 * 0.03 - 1e-9);                      // 61.76 -> 62
assert.equal(by.mortar.order, bags); assert.equal(cents(by.mortar.extended), cents(62 * 9.75));
const labor = net / 14 * 96;                                               // 130.714 hr x $96 = $12,548.57
assert.equal(cents(by.labor.extended), cents(labor));
// direct total, to the cent, as the app rounds each line
const lines = [2162 * 2.35, 124 * 3.1, 21 * 3.4, 528 * 0.82, groutCy * 165, 62 * 9.75, labor].map(cents);
assert.equal(cents(got.total), cents(lines.reduce((a, b) => a + b, 0)));
console.log("masonry arithmetic ok: net SF", net, "blocks", blocks, "direct total $" + cents(got.total).toFixed(2));
