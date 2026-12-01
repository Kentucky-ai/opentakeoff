// lib/alternates.js — the bid-alternate picker, and the three places the canvas has to know
// an alternate exists: the unsent marker (lib/dirty.js), the base order report
// (lib/totals.js) and the shape patch whitelist (lib/shapeCommands.js).
import assert from "node:assert/strict";
import { altValue, altPatch, altOptions, altDescribe, altBadge, altSlug, altAmount } from "../frontend/src/lib/alternates.js";
import { conditionFingerprint, dirtyConditionIds, stampCommitted } from "../frontend/src/lib/dirty.js";
import { orderReport } from "../frontend/src/lib/totals.js";
import { applyShapeCommand, PATCH_FIELDS } from "../frontend/src/lib/shapeCommands.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };
const ALTS = [{ id: "alt-1", label: "ALT 1", kind: "add" }, { id: "alt-2", label: "ALT 2", kind: "deduct" }];

// ── the picker value round trip ─────────────────────────────────────────────
t("base item → empty value; empty value → both fields cleared", () => {
  assert.equal(altValue({}), "");
  assert.equal(altValue({ alternate: "", deduct_alternates: [] }), "");
  assert.deepEqual(altPatch(""), { alternate: "", deduct_alternates: [] });
});
t("only-in-an-alternate round trips", () => {
  assert.equal(altValue({ alternate: "alt-1" }), "add:alt-1");
  assert.deepEqual(altPatch("add:alt-1"), { alternate: "alt-1", deduct_alternates: [] });
});
t("a base row two alternates deduct keeps BOTH (the spec LVP two VE alternates replace)", () => {
  const v = altValue({ deduct_alternates: ["alt-1", "alt-2"] });
  assert.equal(v, "ded:alt-1+alt-2");
  assert.deepEqual(altPatch(v), { alternate: "", deduct_alternates: ["alt-1", "alt-2"] });
  // the picker shows that value as its own option instead of snapping to one of them
  const opts = altOptions(ALTS, v);
  assert.ok(opts.some((o) => o.value === v && o.label === "Base · ALT 1 + ALT 2 deduct it"));
});
t("an add membership wins over a stale deduct list", () => {
  assert.equal(altValue({ alternate: "alt-2", deduct_alternates: ["alt-1"] }), "add:alt-2");
});
t("a comma string (MCP patch) reads as a list", () => {
  assert.equal(altValue({ deduct_alternates: "alt-1, alt-2" }), "ded:alt-1+alt-2");
});
t("options: base, then add + deduct per alternate, in the registry's order", () => {
  const o = altOptions(ALTS);
  assert.deepEqual(o.map((x) => x.value), ["", "add:alt-1", "ded:alt-1", "add:alt-2", "ded:alt-2"]);
  assert.equal(o[1].label, "Only in ALT 1");
  assert.equal(o[4].label, "Base · ALT 2 deducts it");
});
t("an alternate deleted from the list still shows on the item that names it", () => {
  const o = altOptions(ALTS, "add:alt-9");
  assert.equal(o.at(-1).value, "add:alt-9");
  assert.equal(o.at(-1).label, "Only in alt-9");
});
t("descriptions and badges", () => {
  assert.equal(altDescribe(ALTS, ""), "Base bid");
  assert.equal(altDescribe(ALTS, "ded:alt-2"), "Base · ALT 2 deducts it");
  assert.equal(altBadge(ALTS, { alternate: "alt-1" }), "+ALT 1");
  assert.equal(altBadge(ALTS, { deduct_alternates: ["alt-1", "alt-2"] }), "−ALT 1 −ALT 2");
  assert.equal(altBadge(ALTS, {}), "");
});
t("slug mirrors the server's mint (display only)", () => {
  assert.equal(altSlug("ALT 1"), "alt-1");
  assert.equal(altSlug("VE Option 2"), "alt-ve-option-2");
  assert.equal(altSlug("  "), "alt");
});
t("amount reads the way the GC form does", () => {
  assert.equal(altAmount(1626.09), "ADD $1,626.09");
  assert.equal(altAmount(-586.68), "DEDUCT ($586.68)");
});

// ── the unsent marker: membership moves a quantity, so it is owed a send ─────
const shp = (id, cond, over = {}) => ({ id, condition_id: cond, sheet_id: "p.pdf#1", measure_role: "floor_area",
  computed: { area_sf: 100, perimeter_lf: 40 }, ...over });
const cond = (id, over = {}) => ({ id, finish_tag: id.toUpperCase(), flooring_type: "lvt", multiplier: 1, buildup: [], ...over });
t("no membership anywhere → the fingerprint is byte-identical to before alternates", () => {
  const c = cond("c1", { buildup: [{ key: "k", item: "Glue", role: "adhesive", unit: "pail", coverage: 1000 }] });
  const fp = conditionFingerprint(c, [shp("s1", "c1")]);
  assert.ok(!fp.includes("alt="));
});
t("assigning a shape / a row / the condition to an alternate marks it unsent", () => {
  const c = cond("c1", { buildup: [{ key: "k", item: "Glue", role: "adhesive" }] });
  const ss = [shp("s1", "c1")];
  const [stamped] = stampCommitted([c], ss, [{ cond_ids: ["c1"] }], "now");
  assert.equal(dirtyConditionIds([stamped], ss).size, 0);
  assert.equal(dirtyConditionIds([stamped], [shp("s1", "c1", { deduct_alternates: ["alt-2"] })]).size, 1);
  assert.equal(dirtyConditionIds([{ ...stamped, alternate: "alt-1" }], ss).size, 1);
  const rowAlt = { ...stamped, buildup: [{ key: "k", item: "Glue", role: "adhesive", alternate: "alt-1" }] };
  assert.equal(dirtyConditionIds([rowAlt], ss).size, 1);
});

// ── the base order report leaves an alternate-only row off the buy list ─────
t("order report: an alternate-only row is not on the base order", () => {
  const c = cond("c1", { buildup: [
    { key: "a", item: "Shaw 4200", role: "adhesive", unit: "pail", coverage: 800, deduct_alternates: ["alt-1"] },
    { key: "b", item: "ECO 399", role: "adhesive", unit: "pail", coverage: 1000, alternate: "alt-1" },
  ] });
  const rep = orderReport([c], [shp("s1", "c1", { computed: { area_sf: 1600 } })]);
  const names = rep.material.map((m) => m.name);
  assert.ok(names.includes("Shaw 4200"), "the base row stays — only its alternate deducts it");
  assert.ok(!names.includes("ECO 399"), "the VE adhesive is the alternate's, not the base order");
});

// ── the shape patch: membership is whitelisted and undoes exactly ───────────
t("shape patch sets and clears membership, geometry untouched, exact inverse", () => {
  assert.ok(PATCH_FIELDS.includes("alternate") && PATCH_FIELDS.includes("deduct_alternates"));
  const ss = [shp("s1", "c1")];
  const fwd = applyShapeCommand(ss, { type: "patch", id: "s1", set: { deduct_alternates: ["alt-2"] } });
  assert.deepEqual(fwd.shapes[0].deduct_alternates, ["alt-2"]);
  assert.deepEqual(fwd.shapes[0].computed, ss[0].computed);
  const back = applyShapeCommand(fwd.shapes, fwd.inverse);
  assert.ok(!("deduct_alternates" in back.shapes[0]), "undo removes the key it added");
});

console.log(`\ntest_alternates: ${pass} passed`);
