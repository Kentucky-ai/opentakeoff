// The plumbing card's rows price from the company's list (plumbing trade check 2026-11-21: "Pipe hangers" and "Fittings
// allowance" went in as unpriced material with no labor, beside a library that had a clevis hanger and its labor), and the
// card's inputs ride on the condition (they were lost on reload).
import assert from "node:assert/strict";
import { planRowWrites, pipeRows, savedTradeInputs } from "../frontend/src/suites/trades/tradeSuites.js";

const items = [
  { id: "hm", category: "material", code: "RPD-HGR-CLV", name: "Clevis hanger w/ 3/8 rod, up to 2in", unit: "ea", unit_cost: 8.9 },
  { id: "hl", category: "labor", code: "RPD-HGR-CLV", name: "Clevis hanger w/ 3/8 rod, up to 2in", unit: "ea", unit_cost: 15.63 },
  { id: "em", category: "material", code: "RPD-FIT-ELB", name: "Copper 90 elbow 1/2in", unit: "ea", unit_cost: 1.65 },
  { id: "tm", category: "material", code: "RPD-FIT-TEE", name: "Copper tee 1/2in", unit: "ea", unit_cost: 2.4 },
  // a per-LF item that only mentions hangers (live library): not a hanger, its unit says so
  { id: "im", category: "material", code: "RPD-INS-SAD", name: "Inspect corridor piping, add insulation at hanger saddles", unit: "lf", unit_cost: 1.15 },
];
const cond = { id: "c", finish_tag: "RPD-CU-150", trade: "plumbing", buildup: [] };
const rows = pipeRows({ lf: 57.78, hangers: 8, hanger_every_ft: 8, fittings_allowance: 6, fittings_per_100_lf: 10 });
const plan = planRowWrites(cond, "plumbing", "plumbing_rollup", rows, items);
const hang = plan.add.find((r) => r.item === "Pipe hangers");
assert.equal(hang.cost_item_ref, "hm");
assert.equal(hang.cost_category, "material");
const labor = plan.add.find((r) => r.role === "labor");
assert.ok(labor, "the hanger's labor rides with it");
assert.deepEqual([labor.cost_item_ref, labor.manual_qty, labor.cost_category], ["hl", 8, "labor"]);
const fit = plan.add.find((r) => r.item === "Fittings allowance");
assert.equal(fit.cost_item_ref, undefined, "two fittings could be meant (elbow, tee): no guess, it stays to price");
// without a list nothing changes
assert.equal(planRowWrites(cond, "plumbing", "plumbing_rollup", rows).add.length, 2);
// saved inputs: the condition's own, the typing on top
assert.deepEqual(savedTradeInputs({ trade_inputs: { hanger_every_ft: "8" } }, { fittings_per_100_lf: "10" }),
  { hanger_every_ft: "8", fittings_per_100_lf: "10" });
assert.deepEqual(savedTradeInputs({}, {}), {});
// a row the card added before it priced: priced on the next Add, its labor added
const before = { ...cond, buildup: [{ key: "b1", item: "Pipe hangers", role: "material", manual_qty: 8, source: { suite: "plumbing", tool: "plumbing_rollup", row: "hangers" } }] };
const again = planRowWrites(before, "plumbing", "plumbing_rollup", rows.slice(0, 1), items);
assert.deepEqual(again.update.map((u) => [u.key, u.patch.cost_item_ref]), [["b1", "hm"]]);
assert.equal(again.add[0].cost_item_ref, "hl");
console.log("trade rows priced ok");
