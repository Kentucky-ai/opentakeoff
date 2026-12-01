// liveCounter.js (OT #360 port) — the pure half of the floating live counter:
// row shaping over conditionTotals() output in the project's display units,
// quantity formatting, and the viewport clamp for the persisted position.
// Storage helpers are try/catch wrappers around localStorage and are
// exercised live, not here (node has no localStorage).
// Run: node scripts/test_livecounter.mjs   — exits non-zero on any failure.
import { counterRows, fmtQty, clampPos } from "../frontend/src/lib/liveCounter.js";
import { conditionTotals } from "../frontend/src/lib/totals.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name}${detail ? ` — ${detail}` : ""}`); }
};
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// Rows come from the ONE quantity computer — build them the real way rather
// than hand-rolling total rows a schema drift would silently invalidate.
const conds = [
  { id: "c1", finish_tag: "CPT-1", color: "#a33", multiplier: 1, buildup: [{ role: "finish", waste_pct: 0.08 }] },
  { id: "c2", finish_tag: "RB-1", color: "#3a3", multiplier: 1 },
  { id: "c3", finish_tag: "GRD", color: "#33a", multiplier: 1 },
  { id: "c4", finish_tag: "empty", color: "#999", multiplier: 1 },
];
const shapes = [
  { id: "s1", sheet_id: "p#1", condition_id: "c1", measure_role: "floor_area", computed: { area_sf: 1200.5 } },
  { id: "s2", sheet_id: "p#1", condition_id: "c1", measure_role: "deduct", computed: { area_sf: 200.5 } },
  { id: "s3", sheet_id: "p#1", condition_id: "c2", measure_role: "linear", computed: { perimeter_lf: 84.25 } },
  { id: "s4", sheet_id: "p#1", condition_id: "c3", measure_role: "count", computed: { count: 1 } },
  { id: "s5", sheet_id: "p#1", condition_id: "c3", measure_role: "count", computed: { count: 1 } },
];
const totals = conditionTotals(conds, shapes);
const rows = counterRows(totals, "c2");

ok(eq(rows.map((r) => r.id), ["c1", "c2", "c3"]), "counterRows: only conditions carrying shapes appear", JSON.stringify(rows.map((r) => r.id)));
const c1 = rows.find((r) => r.id === "c1");
ok(eq(c1.qtys, [{ qty: 1000, unit: "SF" }]), "counterRows: measured quantities, not order quantities (no waste)", JSON.stringify(c1.qtys));
ok(totals.find((t) => t.id === "c1").total_sf_net === 1080, "totals sanity: the order quantity DOES carry waste (1080)", String(totals.find((t) => t.id === "c1").total_sf_net));
ok(eq(rows.find((r) => r.id === "c2").qtys, [{ qty: 84.25, unit: "LF" }]), "counterRows: LF lands under LF");
ok(eq(rows.find((r) => r.id === "c3").qtys, [{ qty: 2, unit: "EA" }]), "counterRows: EA counts");
ok(eq(rows.map((r) => r.active), [false, true, false]), "counterRows: the active flag follows the id");

// metric display units — a Premium addition over the OT widget
const m = counterRows(totals, "c1", "metric");
ok(eq(m.find((r) => r.id === "c1").qtys, [{ qty: 92.9, unit: "m²" }]), "counterRows: metric reads m² (1000 SF → 92.9)", JSON.stringify(m.find((r) => r.id === "c1").qtys));
ok(eq(m.find((r) => r.id === "c2").qtys, [{ qty: 25.68, unit: "m" }]), "counterRows: metric reads m (84.25 LF → 25.68)", JSON.stringify(m.find((r) => r.id === "c2").qtys));
ok(eq(m.find((r) => r.id === "c3").qtys, [{ qty: 2, unit: "EA" }]), "counterRows: EA is unit-free");

// multiplier applies (it is a measured quantity — 2 identical floors)
const x2 = counterRows(conditionTotals([{ ...conds[0], multiplier: 2 }], shapes.slice(0, 2)), "c1");
ok(eq(x2[0].qtys, [{ qty: 2000, unit: "SF" }]), "counterRows: multiplier rides the measured number", JSON.stringify(x2[0].qtys));

ok(fmtQty(1234.5) === "1,234.5", "fmtQty: thousands separators");
ok(fmtQty(1000) === "1,000", "fmtQty: trailing zeros trimmed");
ok(fmtQty(84.256) === "84.26", "fmtQty: ≤2 decimals");
ok(fmtQty(undefined) === "0", "fmtQty: undefined → 0");

const p = clampPos({ x: 5000, y: -300 }, { w: 220, h: 160 }, 1440, 900);
ok(p.x <= 1400 && p.y >= 8, "clampPos: an off-screen saved position comes back reachable", JSON.stringify(p));
ok(eq(clampPos({ x: 300, y: 200 }, { w: 220, h: 160 }, 1440, 900), { x: 300, y: 200 }), "clampPos: a sane position passes through untouched");

if (failed) { console.error(`${failed} failed`); process.exit(1); }
console.log("test_livecounter: all green");
