// Node tests for lib/editFlags.js — stale numeric edits flagged with both values (collab concurrent-edit protection).
// Run: node scripts/test_edit_flags.mjs — exits non-zero on failure.
import { fieldWord, flagValue, flagText, orderFlags, foldFlagOps, putBackEdit, keepLabel, putBackLabel } from "../frontend/src/lib/editFlags.js";

let failed = 0;
const ok = (cond, name, detail = "") => { if (cond) console.log(`  ✓ ${name}`); else { failed++; console.error(`  ✗ ${name} ${detail}`); } };
const eq = (a, b, name) => ok(JSON.stringify(a) === JSON.stringify(b), name, `\n    got  ${JSON.stringify(a)}\n    want ${JSON.stringify(b)}`);

const flag = { id: "f1", state: "open", target_kind: "addon", target_id: "a1", target_label: "Corridor GWB", field: "qty",
  base_value: 4210, theirs: 4480, theirs_by: "Dana Estimator", theirs_by_id: "dana", yours: 4500, yours_by: "Terry Jordan",
  yours_by_id: "terry", created_at: "2026-11-01T10:00:00Z" };

console.log("1. values and fields read like an estimator");
eq(fieldWord("qty"), "quantity", "qty");
eq(fieldWord("measure.area_sf"), "area", "nested leaf");
eq(fieldWord("labor_margin_pct"), "labor margin", "pct suffix dropped");
eq(flagValue(4480, "qty"), "4,480", "thousands");
eq(flagValue(12.5, "unit_cost"), "$12.50", "money");
eq(flagValue(0.1, "waste_pct"), "10%", "waste fraction");
eq(flagValue(null, "qty"), "blank", "blank");
eq(flagValue([[0, 0]], "verts_norm"), "a different outline", "geometry is never dumped raw");
eq(flagValue({ a: 1 }), "a different value", "objects are never dumped raw");

console.log("2. the stale editor reads who changed what while they edited");
const mine = flagText(flag, "terry");
eq(mine.headline, "Dana changed quantity on Corridor GWB 4,210 → 4,480 while you edited", "headline");
eq(mine.detail, "Yours, 4,500, was saved.", "detail");
ok(mine.mine, "involves me");
const theirs = flagText(flag, "dana");
eq(theirs.headline, "Terry saved quantity on Corridor GWB as 4,500 over your 4,480", "the overwritten person is told");
ok(/editing from 4,210/.test(theirs.detail), "from what");
const third = flagText(flag, "sam");
ok(/Terry saved quantity on Corridor GWB as 4,500 while Dana changed it 4,210 → 4,480/.test(third.headline) && !third.mine, "a third person");
const noBase = flagText({ ...flag, base_value: null }, "terry");
eq(noBase.headline, "Dana changed quantity on Corridor GWB 4,480 while you edited", "no base value: no arrow");
const shape = flagText({ ...flag, field: "verts_norm", theirs: [[0, 0]], yours: [[1, 1]], target_label: "CPT-1 area" }, "terry");
eq(shape.headline, "Dana reshaped CPT-1 area while you edited it", "outlines are described, not printed");

console.log("3. ordering and live folding");
const other = { ...flag, id: "f2", yours_by_id: "x", theirs_by_id: "y", created_at: "2026-11-01T11:00:00Z" };
const closed = { ...flag, id: "f3", state: "resolved" };
eq(orderFlags([other, flag, closed], "terry").map((f) => f.id), ["f1", "f2"], "mine first, resolved hidden");
eq(orderFlags([flag, other], "nobody").map((f) => f.id), ["f2", "f1"], "else newest first");
const folded = foldFlagOps([flag], [
  { kind: "edit_flag", id: "f9", op: "create", after: { ...other, id: undefined, state: "open" } },
  { kind: "edit_flag", id: "f1", op: "update", after: { state: "resolved", resolution: "keep", __unset_fields: [] } },
  { kind: "shape", id: "s", op: "update", after: {} },
]);
eq(folded.map((f) => [f.id, f.state]), [["f1", "resolved"], ["f9", "open"]], "creates and resolutions fold in; other kinds ignored");
ok(!("__unset_fields" in folded[0]), "wire bookkeeping stripped");

console.log("3b. every trade: a count reads as a count, a run as a length");
const pts = (n) => Array.from({ length: n }, (_, i) => [i / 10, 0]);
const cnt = { ...flag, field: "verts_norm", measure_role: "count", target_label: "EL-1 duplex receptacles", base_value: null, theirs: pts(14), yours: pts(12) };
eq(flagText(cnt, "terry").headline, "Dana changed count on EL-1 receptacles 14 while you edited".replace("EL-1 receptacles", "EL-1 duplex receptacles"), "a count flag names numbers, not outlines");
eq(keepLabel(cnt), "Keep 12", "keep the count");
eq(keepLabel({ ...flag, field: "verts_norm", measure_role: "linear", yours: pts(2) }), "Keep the saved outline", "a run keeps its outline");
eq(keepLabel({ ...flag, field: "qty", yours: 340 }), "Keep 340", "an lf quantity keeps its number");
eq(flagText({ ...flag, target_label: "3/4 in EMT conduit", base_value: 310, theirs: 325, yours: 340 }, "terry").headline, "Dana changed quantity on 3/4 in EMT conduit 310 → 325 while you edited", "a run (lf) on the estimate");

console.log("4. putting the other value back");
eq(putBackEdit(flag), { target: "addon_update", id: "a1", fields: { qty: 4480 } }, "an add-on number");
eq(putBackEdit({ ...flag, target_kind: "shape" }), null, "the canvas puts back by its own undo");
eq(putBackEdit({ ...flag, field: "measure.area_sf" }), null, "nested fields are not guessed");

// Regression (e2e canvas-live, live mode): a waste edit on a condition's materials (buildup rows, an array) read as
// "Robin reshaped LVT-1 … Check the outline · Keep the saved outline".
{
  const row = (w) => [{ key: "b1", item: "Synthetic finish", role: "finish", unit: "sf", waste_pct: w }];
  const mat = { id: "f9", state: "open", target_kind: "condition", target_id: "c1", target_label: "LVT-1", field: "buildup",
    base_value: row(0.14), theirs: row(0.3), theirs_by: "Robin Estimator", theirs_by_id: "robin", yours: row(0.2), yours_by: "Dana Owner", yours_by_id: "dana" };
  const t = flagText(mat, "dana");
  eq(t.headline, "Robin changed waste on LVT-1 (Synthetic finish) 14% → 30% while you edited", "a materials waste edit names the field and row");
  eq(t.detail, "Yours, 20%, was saved.", "and the saved value");
  ok(!/reshap|outline/.test(t.headline + t.detail), "never 'reshaped' / 'outline' for materials");
  eq(keepLabel(mat), "Keep 20%", "keep button names the value");
  const two = { ...mat, yours: [{ ...row(0.2)[0], unit: "sy" }] };
  eq(flagText(two, "dana").headline, "Robin changed the materials on LVT-1 while you edited them", "several row fields differ: the materials");
  eq(keepLabel(two), "Keep the saved materials", "keep the saved materials");
  const outline = { ...mat, field: "verts_norm", theirs: [[0, 0], [1, 1]], yours: [[0, 0], [2, 2]], base_value: null };
  eq(flagText(outline, "dana").headline, "Robin reshaped LVT-1 while you edited it", "geometry still reads as a reshape");
  eq(keepLabel(outline), "Keep the saved outline", "and keeps the outline");
  // the canvas can put the teammate's materials back (the old "Use stored values" choice)
  eq(putBackEdit(mat), { target: "condition_update", id: "c1", fields: { buildup: row(0.3) } }, "condition put-back carries their rows");
  eq(putBackLabel(mat), "30%", "Put back Robin's 30%");
  eq(putBackLabel(two), "materials", "Put back Robin's materials");
  eq(putBackEdit(outline), null, "geometry is put back by the canvas's undo");
  eq(putBackEdit({ ...mat, field: "params.rise_ft" }), null, "nested condition fields are not guessed");
}

// a typed scope quantity can be put back (estimate-live): through /scope-measure, its own measure field
{
  const area = { id: "f7", state: "open", target_kind: "scope_item", target_id: "s1", target_label: "LVT-1", field: "measure.area_sf",
    base_value: 10, theirs: 30, theirs_by: "Robin", yours: 25, yours_by: "Dana" };
  eq(putBackEdit(area), { target: "scope_measure", id: "s1", fields: { area_sf: 30 } }, "scope area put-back");
  eq(putBackEdit({ ...area, field: "perimeter_lf" }), { target: "scope_measure", id: "s1", fields: { perimeter_lf: 30 } }, "bare leaf too");
  eq(putBackEdit({ ...area, field: "measure.substrate", theirs: "wood" }), null, "only the numeric measure fields");
  eq(putBackLabel(area), "30", "Put back Robin's 30");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nedit flags ok");
