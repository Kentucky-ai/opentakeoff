// repairMaterialGroups — a group must never name a build-up row that isn't there.
//
// `populateInto` resolved group item_ids through the merge keyMap with a `|| k`
// fallback, so a PRUNED recipe row left its group pointing at a key that no longer
// existed. The rail resolves item_ids and silently skips misses, so those rows
// rendered as nothing — no header, no warning, not in the bid. The fixture below
// is Leitchfield's ceramic tile verbatim: build-up p,q,r,s with groups naming t
// and u, which is how it lost Tile Base and Substrate Prep.
import assert from "node:assert/strict";
import { repairMaterialGroups } from "../frontend/src/lib/buildup.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };

const leitchfieldCT = {
  id: "cnd-msxc8jqu-o", finish_tag: "CT",
  buildup: ["p", "q", "r", "s"].map((k) => ({ key: `bld-msxc8js2-${k}`, item: k })),
  material_groups: [
    { id: "g1", name: "Thinset / Mortar", item_ids: ["bld-msxc8js2-r"], selected: "bld-msxc8js2-r" },
    { id: "g2", name: "Tile Base", item_ids: ["bld-msxc8js2-t"], selected: "bld-msxc8js2-t" },
    { id: "g3", name: "Substrate Prep", item_ids: ["bld-msxc8js2-u"], selected: "bld-msxc8js2-u" },
    { id: "g4", name: "Mixed", item_ids: ["bld-msxc8js2-q", "bld-msxc8js2-t"], selected: "bld-msxc8js2-t" },
  ],
};

t("a fully dangling group is dropped", () => {
  const out = repairMaterialGroups(leitchfieldCT);
  assert.deepEqual(out.material_groups.map((g) => g.name), ["Thinset / Mortar", "Mixed"]);
});

t("a dangling MEMBER is pruned, the group survives", () => {
  const g = repairMaterialGroups(leitchfieldCT).material_groups.find((x) => x.name === "Mixed");
  assert.deepEqual(g.item_ids, ["bld-msxc8js2-q"]);
});

t("a pruned selection falls back to a surviving row", () => {
  const g = repairMaterialGroups(leitchfieldCT).material_groups.find((x) => x.name === "Mixed");
  assert.equal(g.selected, "bld-msxc8js2-q");
});

t("the build-up itself is never touched", () => {
  assert.equal(repairMaterialGroups(leitchfieldCT).buildup, leitchfieldCT.buildup);
});

t("a clean condition comes back BY IDENTITY (repair can't look like an edit)", () => {
  const clean = { id: "c", buildup: [{ key: "b1" }], material_groups: [{ id: "g", item_ids: ["b1"], selected: "b1" }] };
  assert.equal(repairMaterialGroups(clean), clean);
});

t("idempotent — repairing a repaired condition changes nothing further", () => {
  const once = repairMaterialGroups(leitchfieldCT);
  assert.equal(repairMaterialGroups(once), once);
});

t("every group dangling → material_groups cleared, not left empty", () => {
  const out = repairMaterialGroups({ id: "c", buildup: [{ key: "b1" }],
    material_groups: [{ id: "g", item_ids: ["gone"], selected: "gone" }] });
  assert.equal(out.material_groups, undefined);
});

t("a condition with no groups passes straight through", () => {
  const c = { id: "c", buildup: [] };
  assert.equal(repairMaterialGroups(c), c);
  assert.equal(repairMaterialGroups(null), null);
});

console.log(`\ntest_repairgroups: ${pass} passed`);
