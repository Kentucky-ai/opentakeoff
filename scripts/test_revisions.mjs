// Node tests for the revision compare (lib/revisions.js) — quantity-level
// diffing over the same totals math the Takeoffs panel and Excel export use.
// Run: node scripts/test_revisions.mjs   — exits non-zero on any failure.
import assert from "node:assert/strict";
import { diffTakeoffs, diffToCsv, revSheetLabel, COND_FIELDS, logicalSheetResolver } from "../frontend/src/lib/revisions.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const approx = (a, b, tol = 0.01) => Math.abs(a - b) <= tol;

const cond = (id, tag, extra = {}) => ({ id, finish_tag: tag, color: "#c96442", multiplier: 1, buildup: [], ...extra });
const shape = (id, cid, sf, sheet = "plan.pdf") => ({ id, sheet_id: sheet, condition_id: cid, measure_role: "floor_area", computed: { area_sf: sf, perimeter_lf: 40 } });
const take = (conditions, shapes) => ({ conditions, shapes, markups: [] });

console.log("1. identical takeoffs diff as unchanged with zero deltas");
{
  const t = take([cond("c1", "CT-1")], [shape("s1", "c1", 500)]);
  const d = diffTakeoffs(t, JSON.parse(JSON.stringify(t)));
  ok(d.changed === 0, "no conditions moved");
  ok(d.conditions.every((c) => c.status === "unchanged"), "all rows unchanged");
  ok(COND_FIELDS.every((f) => d.conditions[0].deltas[f] === 0), "zero deltas");
  ok(d.sheets.every((s) => s.status === "unchanged"), "sheets unchanged");
}

console.log("2. a waste-only edit moves the ordered quantity and nothing else");
{
  const a = take([cond("c1", "CT-1", { buildup: [{ key: "b", role: "finish", waste_pct: 0 }] })], [shape("s1", "c1", 1000)]);
  const b = take([cond("c1", "CT-1", { buildup: [{ key: "b", role: "finish", waste_pct: 0.10 }] })], [shape("s1", "c1", 1000)]);
  const d = diffTakeoffs(a, b);
  const row = d.conditions[0];
  ok(row.status === "changed", "row reports changed");
  ok(approx(row.deltas.total_sf, 0), "measured total unchanged");
  ok(approx(row.deltas.total_sf_net, 100), "ordered quantity moved by the waste");
  ok(approx(row.deltas.floor_sf, 0) && approx(row.deltas.lf, 0), "no other column moved");
}

console.log("3. added/removed conditions carry the full quantity as the delta");
{
  const a = take([cond("c1", "CT-1")], [shape("s1", "c1", 500)]);
  const b = take([cond("c1", "CT-1"), cond("c2", "LVT-1")], [shape("s1", "c1", 500), shape("s2", "c2", 300)]);
  const d = diffTakeoffs(a, b);
  const added = d.conditions.find((c) => c.finish_tag === "LVT-1");
  ok(added.status === "added" && approx(added.deltas.floor_sf, 300), "added with +300");
  const d2 = diffTakeoffs(b, a);
  const removed = d2.conditions.find((c) => c.finish_tag === "LVT-1");
  ok(removed.status === "removed" && approx(removed.deltas.floor_sf, -300), "removed with −300");
}

console.log("4. deleted-and-recreated condition pairs by finish_tag");
{
  const a = take([cond("old-uid", "CT-1")], [shape("s1", "old-uid", 500)]);
  const b = take([cond("new-uid", "CT-1")], [shape("s9", "new-uid", 520)]);
  const d = diffTakeoffs(a, b);
  ok(d.conditions.length === 1, "one paired row, not remove+add");
  ok(d.conditions[0].status === "changed" && approx(d.conditions[0].deltas.floor_sf, 20), "paired delta = +20");
}

console.log("5. duplicate finish_tags pair in order with distinct keys");
{
  const a = take([cond("a1", "CT-1"), cond("a2", "CT-1")], [shape("s1", "a1", 100), shape("s2", "a2", 200)]);
  const b = take([cond("b1", "CT-1"), cond("b2", "CT-1")], [shape("s3", "b1", 110), shape("s4", "b2", 200)]);
  const d = diffTakeoffs(a, b);
  ok(d.conditions.length === 2, "two rows");
  ok(new Set(d.conditions.map((c) => c.key)).size === 2, "distinct keys");
  ok(approx(d.conditions[0].deltas.floor_sf, 10) && approx(d.conditions[1].deltas.floor_sf, 0), "first-with-first pairing");
}

console.log("6. shapeless seeded conditions never fabricate an add/remove");
{
  const a = take([cond("c1", "CT-1")], [shape("s1", "c1", 500)]);
  const b = take([cond("c1", "CT-1"), cond("seed", "TBD")], [shape("s1", "c1", 500)]);
  const d = diffTakeoffs(a, b);
  ok(d.conditions.find((c) => c.finish_tag === "TBD").status === "unchanged", "seed diffs unchanged");
  ok(d.changed === 0, "nothing counted as moved");
}

console.log("7. sub-display drift reads unchanged; a visible move reads changed");
{
  const a = take([cond("c1", "CT-1")], [shape("s1", "c1", 500)]);
  const drift = take([cond("c1", "CT-1")], [shape("s1", "c1", 500.02)]);
  ok(diffTakeoffs(a, drift).changed === 0, "0.02 SF wobble is unchanged");
  const move = take([cond("c1", "CT-1")], [shape("s1", "c1", 500.2)]);
  ok(diffTakeoffs(a, move).changed === 1, "0.2 SF reads changed");
}

console.log("8. a shape moving between sheets shows as paired sheet deltas");
{
  const a = take([cond("c1", "CT-1")], [shape("s1", "c1", 500, "plan.pdf")]);
  const b = take([cond("c1", "CT-1")], [shape("s1", "c1", 500, "plan.pdf#2")]);
  const d = diffTakeoffs(a, b);
  const from = d.sheets.find((s) => s.sheet_id === "plan.pdf");
  const to = d.sheets.find((s) => s.sheet_id === "plan.pdf#2");
  ok(from.status === "removed" && to.status === "added", "sheet-level add/remove pair");
  ok(approx(from.deltas.floor_sf, -500) && approx(to.deltas.floor_sf, 500), "signed sheet deltas");
  ok(d.changed === 0, "condition level reads unchanged (same totals)");
}

console.log("9. buy-list deltas track the combined materials order");
{
  const bu = (cov) => [{ key: "f", role: "finish", waste_pct: 0 }, { key: "m", role: "adhesive", item: "Adhesive", unit: "pail", basis: "area_sf", coverage: cov, waste_pct: 0 }];
  const a = take([cond("c1", "CT-1", { buildup: bu(100) })], [shape("s1", "c1", 1200)]);
  const b = take([cond("c1", "CT-1", { buildup: bu(100) })], [shape("s1", "c1", 1400)]);
  const d = diffTakeoffs(a, b);
  const m = d.materials.find((x) => x.name === "Adhesive");
  ok(m.a_qty === 12 && m.b_qty === 14 && m.delta === 2, "12 pails → 14 pails (+2)", JSON.stringify(m));
  ok(m.status === "changed", "material reads changed");
}

console.log("10. orphan shapes (deleted condition) stay out of sheet deltas");
{
  const a = take([cond("c1", "CT-1")], [shape("s1", "c1", 500), shape("sX", "ghost", 999)]);
  const b = take([cond("c1", "CT-1")], [shape("s1", "c1", 500)]);
  const d = diffTakeoffs(a, b);
  ok(d.sheets.every((s) => s.status === "unchanged"), "orphan never shows as a sheet move");
}

console.log("11. revSheetLabel formats page keys");
ok(revSheetLabel("plan.pdf") === "plan", "page 1 = bare stem");
ok(revSheetLabel("plan.pdf#3") === "plan — p.3", "page 3 labeled");

console.log("12. diffToCsv carries statuses, deltas, sections, escapes; metric converts");
{
  const a = take([cond("c1", "CT, the first")], [shape("s1", "c1", 500)]);
  const b = take([cond("c1", "CT, the first")], [shape("s1", "c1", 600)]);
  const csv = diffToCsv(diffTakeoffs(a, b), { aName: "Base", bName: "Add 1", projectName: "Maple" });
  ok(csv.startsWith("# Maple — OpenTakeoff revision compare"), "project header");
  ok(csv.includes('"CT, the first"'), "comma-bearing tag quoted");
  ok(csv.includes("changed"), "status column");
  ok(csv.includes("Sheet,Status"), "per-sheet section");
  const mcsv = diffToCsv(diffTakeoffs(a, b), { units: "metric" });
  ok(mcsv.includes("m2") && !mcsv.includes("SY"), "metric units in headers");
  ok(mcsv.includes("9.29"), "100 SF delta → 9.29 m2");
}

console.log("13. revisions P0: per-sheet rows key on the LOGICAL sheet when a lineage map is given");
{
  // ink redrawn from the bid-set A601 onto Addendum 1's A601 (a renamed file)
  const a = take([cond("c1", "CPT-1")], [shape("s1", "c1", 500, "bid.pdf#12")]);
  const b = take([cond("c1", "CPT-1")], [shape("s2", "c1", 560, "ADD1.pdf#10")]);
  const plain = diffTakeoffs(a, b);
  ok(plain.sheets.length === 2 && plain.sheets.some((s) => s.status === "removed"), "without lineage: removed + added");
  const lineage = { "bid.pdf#12": { logical: "bid.pdf#12", superseded_by: "ADD1.pdf#10" },
                    "ADD1.pdf#10": { logical: "bid.pdf#12", revises: "bid.pdf#12", rev: 2 } };
  const d = diffTakeoffs(a, b, { logicalOf: logicalSheetResolver(lineage) });
  ok(d.sheets.length === 1, "one logical sheet row");
  ok(d.sheets[0].status === "changed" && approx(d.sheets[0].deltas.floor_sf, 60), "A601 changed by +60 SF");
  ok(d.sheets[0].sheet_id === "bid.pdf#12", "row keyed on the chain root");
  // the as-submitted baseline read back immediately: 0 changed
  const same = diffTakeoffs(b, JSON.parse(JSON.stringify(b)), { logicalOf: logicalSheetResolver(lineage) });
  ok(same.changed === 0 && same.sheets.every((s) => s.status === "unchanged"), "baseline vs current = 0 changed");
  ok(logicalSheetResolver(null)("x.pdf") === "x.pdf", "no lineage → identity");
}

// concrete trade check 2026-11-21: a revised slab and its added pads read only in SF ("SF ordered") — the CY moved shows
{
  const sq = (id, cid, x0, x1, sf) => ({ id, condition_id: cid, sheet_id: "S101.pdf", measure_role: "floor_area", verts_norm: [[x0, 0], [x1, 0], [x1, 1], [x0, 1]], computed: { area_sf: sf } });
  const conds = [{ id: "sog", finish_tag: "SOG-4", measure_kind: "volume", params: { depth_ft: 1 / 3 },
    buildup: [{ key: "r", role: "finish", item: "Fictional ready-mix", unit: "cy", basis: "volume_cy", waste_pct: 0.05 }] },
    { id: "pad", finish_tag: "F1", measure_kind: "volume", params: { depth_ft: 1.5 }, multiplier: 1, buildup: [] }];
  const a = { conditions: conds, shapes: [sq("s1", "sog", 0, .5, 2352), sq("p1", "pad", .6, .7, 64)] };
  const b = { conditions: conds, shapes: [sq("s1", "sog", 0, .5, 2512), sq("p1", "pad", .6, .7, 96)] };
  const d = diffTakeoffs(a, b);
  const by = Object.fromEntries(d.conditions.map((c) => [c.finish_tag, c]));
  assert.equal(by["SOG-4"].deltas.cy, 1.97);   // 2,512 x 4"/27 = 31.01 − 29.04
  assert.equal(by["F1"].deltas.cy, 1.77);      // 96 x 1.5/27 = 5.33 − 3.56
  assert.equal(by["SOG-4"].deltas.cy_net, 2.07);   // CY ordered, 5% waste: 32.56 − 30.49
  assert.equal(by["F1"].deltas.cy_net, 1.77);      // no waste on the pad: ordered = placed
  const csv = diffToCsv(d);
  assert.match(csv, /d CY,d CY ordered/);
  assert.match(csv.split("\n").find((l) => l.startsWith("SOG-4")), /,1\.97,2\.07,/);
  // a takeoff with no volume condition keeps its old columns
  const flat = diffToCsv(diffTakeoffs({ conditions: [{ id: "c", finish_tag: "CPT-1", buildup: [] }], shapes: [] }, { conditions: [{ id: "c", finish_tag: "CPT-1", buildup: [] }], shapes: [] }));
  assert.doesNotMatch(flat, /d CY/);
  console.log("revision compare: volume conditions report CY");
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
