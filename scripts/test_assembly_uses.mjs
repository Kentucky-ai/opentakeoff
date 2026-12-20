// Editing a Library assembly reaches the conditions that use it (live test 2026-12, #73): a stud factor changed from
// 0.10 to 0.12 was saved with only a "saved" toast while every project kept the old copy. A condition now records the
// version it was applied with, the save offers "Used in N projects — update them?", and a condition priced with an
// older version shows "Assembly changed" with Update.
import assert from "node:assert/strict";
import fs from "node:fs";
import { assemblyChanged, assemblyPatch, updateSummary, usesPrompt } from "../frontend/src/lib/assemblies.js";

const studs = { id: "asm1", name: "Fictional stud wall", trade: "drywall", measure_kind: "linear", revision: 3, params: {},
  components: [{ item: "Fictional stud", unit: "ea", basis: "formula", qty_formula: "perimeter_lf * 0.12", cost_item_ref: "stud" }] };

// Apply records the version it applied
const patch = assemblyPatch({ id: "c" }, studs);
assert.equal(patch.assembly_rev, 3, "the applied Library version rides on the condition");
assert.equal(assemblyPatch({ id: "c" }, { ...studs, revision: undefined }).assembly_rev, 1, "an assembly saved before versions is version 1");

// stale: the Library's version is newer than the one applied
assert.equal(assemblyChanged({ assembly_id: "asm1", assembly_rev: 2 }, [studs]), studs);
assert.equal(assemblyChanged({ assembly_id: "asm1", assembly_rev: 3 }, [studs]), null, "applied at the current version");
assert.equal(assemblyChanged({ assembly_id: "asm1" }, [studs]), studs, "applied before versions were kept: version 1");
assert.equal(assemblyChanged({ assembly_id: "asm1" }, [{ ...studs, revision: 1 }]), null);
assert.equal(assemblyChanged({ assembly_id: "list:stud", assembly_rev: 1 }, [studs]), null, "a price-list item has no Library version");
assert.equal(assemblyChanged({ assembly_id: "gone", assembly_rev: 1 }, [studs]), null, "a deleted assembly offers no update");
assert.equal(assemblyChanged({}, [studs]), null);
console.log("a condition knows when its Library assembly changed after it was applied");

// QA walk 2026-12-15: an assembly's waste changed 0 -> 12 % was updated and re-applied, and the condition kept 0 %. The
// assembly's own stated waste is stamped "condition" (so the company default leaves it); the next apply took that stamp
// for a waste typed on the condition. A row still at the assembly's waste follows it; one typed here stays.
{
  const tile = (waste, revision) => ({ id: "asm-t", name: "Fictional tile floor", trade: "flooring", measure_kind: "area", revision, params: {},
    components: [{ item: "Fictional tile", role: "finish", unit: "sf", basis: "area_sf", cost_item_ref: "tile", waste_pct: waste }] });
  const first = assemblyPatch({ id: "c" }, tile(0, 1));
  assert.deepEqual([first.buildup[0].waste_pct, first.buildup[0].waste_src, first.buildup[0].origin.waste_pct], [0, "condition", 0]);
  const updated = assemblyPatch({ id: "c", ...first }, tile(0.12, 2));
  assert.deepEqual([updated.buildup[0].waste_pct, updated.buildup[0].origin.waste_pct], [0.12, 0.12], "the assembly's new waste reaches the condition");
  // a waste typed on this condition (wasteEditPatch) survives the update
  const typed = { id: "c", ...updated, buildup: updated.buildup.map((r) => ({ ...r, waste_pct: 0.05, waste_src: "condition", waste_by: "" })) };
  assert.equal(assemblyPatch(typed, tile(0.15, 3)).buildup[0].waste_pct, 0.05, "the condition's own waste stays");
  // a condition stamped before the record (no origin.waste_pct) at 0 % from this assembly follows it too
  const legacy = { id: "c", buildup: [{ ...first.buildup[0], origin: { method: "company_assembly_v1", assembly_id: "asm-t", reviewed: true } }] };
  assert.equal(assemblyPatch(legacy, tile(0.12, 2)).buildup[0].waste_pct, 0.12);
  const legacyTyped = { id: "c", buildup: [{ ...legacy.buildup[0], waste_pct: 0.07 }] };
  assert.equal(assemblyPatch(legacyTyped, tile(0.12, 2)).buildup[0].waste_pct, 0.07, "a non-zero waste from before the record is kept");
  console.log("an assembly's changed waste reaches the conditions that use it; a waste typed there stays");
}

// the save's prompt
assert.equal(usesPrompt(null), null);
assert.equal(usesPrompt({ projects: 2, conditions: 3, stale: 0, by_project: [] }), null, "nothing older: nothing to ask");
const ask = usesPrompt({ projects: 3, conditions: 3, stale: 3, by_project: [
  { project_id: "p1", stale: 1, locked: false }, { project_id: "p2", stale: 1, locked: false }, { project_id: "s", stale: 1, locked: true }] });
assert.equal(ask.title, "Used in 3 projects — update them?");
assert.match(ask.body, /3 conditions are priced with a previous version\. 1 is a submitted bid and keeps its numbers\./);
assert.equal(ask.open, 2, "the submitted bid is not one Update moves");
assert.equal(usesPrompt({ projects: 1, conditions: 1, stale: 1, by_project: [{ stale: 1, locked: false }] }).title, "Used in 1 project — update it?");
console.log("saving says where the assembly is used and offers the update");

// the update's summary names what moved and what was skipped
assert.equal(updateSummary({ updated_conditions: 2, updated_projects: 2, skipped: [{ name: "Fictional sent bid" }], failed: [] }),
  "Updated 2 conditions in 2 projects · skipped 1 submitted: Fictional sent bid");
assert.equal(updateSummary({ updated_conditions: 0, updated_projects: 0, skipped: [], failed: [{ condition: "W-2", message: "Enter Height before applying the assembly." }] }),
  "Updated 0 conditions · 1 not updated: W-2 (Enter Height before applying the assembly.)");
console.log("Update says what it moved, what it skipped and why");

// the screens: the Library offers the update, its copy says what happens, the condition shows the badge
const panel = fs.readFileSync(new URL("../frontend/src/components/AssemblyLibraryPanel.jsx", import.meta.url), "utf8");
assert.match(panel, /libraryUpdateAssemblyUses\(draft\.id\)/, "Update them calls the update-all route");
assert.match(panel, /if \(result\.uses\) setUses\(result\.uses\)/, "the save's answer carries the uses");
assert.match(panel, /<UsesNotice uses=\{uses\}/);
assert.doesNotMatch(panel, /Apply one to a condition and the estimate follows\."\)/, "the old copy promised a follow that never happened");
assert.match(panel, /A condition keeps the version it was applied with/);
const picker = fs.readFileSync(new URL("../frontend/src/components/ConditionAssemblyPicker.jsx", import.meta.url), "utf8");
assert.match(picker, /const changed = assemblyChanged\(condition, rows \|\| \[\]\)/);
assert.match(picker, /className="ot-badge is-warning no-dot">\{tx\("Assembly changed"\)\}/);
assert.match(picker, /onClick=\{\(\) => apply\(changed\)\}>\{tx\("Update"\)\}/, "Update is the same Apply, with the Library's current version");
const api = fs.readFileSync(new URL("../frontend/src/api.js", import.meta.url), "utf8");
assert.match(api, /\/library\/templates\/assembly\/\$\{encodeURIComponent\(tid\)\}\/update-uses`, \{ method: "POST" \}/);
console.log("the Library offers Update; the condition shows Assembly changed");
