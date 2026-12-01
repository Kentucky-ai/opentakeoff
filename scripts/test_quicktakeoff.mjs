// lib/quickTakeoff.js — Quick takeoff mode: tag → condition, the live list, the exports.
import assert from "node:assert/strict";
import { isQuick, quickTabFilter, QUICK_PROJECT_TABS, resolveQuickTag, quickRows, qtyText, quickCsv, quickWorkbook } from "../frontend/src/lib/quickTakeoff.js";
import { conditionTotals, sheetTotals } from "../frontend/src/lib/totals.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };

const cond = (id, tag, over = {}) => ({ id, finish_tag: tag, color: "#c33", multiplier: 1, ...over });
const room = (id, c, sheet, sf) => ({ id, condition_id: c, sheet_id: sheet, measure_role: "floor_area", computed: { area_sf: sf, perimeter_lf: 4 * Math.sqrt(sf) } });
const line = (id, c, sheet, lf) => ({ id, condition_id: c, sheet_id: sheet, measure_role: "linear", computed: { perimeter_lf: lf } });

// ── the mode flag ────────────────────────────────────────────────────────────
t("Quick mode is retired: every project is Full, including ones saved as takeoff_mode:'quick'", () => {
  assert.equal(isQuick({}), false);
  assert.equal(isQuick({ takeoff_mode: "full" }), false);
  assert.equal(isQuick({ takeoff_mode: "quick" }), false);
  assert.equal(isQuick(null), false);
});
t("every project keeps every tab, even one saved as Quick", () => {
  const tabs = ["scope", "estimate", "bid", "rfis", "comps", "rfq", "po", "materials", "docs", "audit"].map((key) => ({ key }));
  assert.equal(tabs.filter(quickTabFilter({ takeoff_mode: "quick" })).length, tabs.length);
  assert.equal(tabs.filter(quickTabFilter({})).length, tabs.length);
  for (const k of ["estimate", "bid", "comps", "rfq", "po", "materials"]) assert.equal(QUICK_PROJECT_TABS.has(k), false);
});

// ── typing a tag ─────────────────────────────────────────────────────────────
t("a typed tag that already exists (by tag IDENTITY) arms it — no duplicate condition", () => {
  const cs = [cond("c1", "CPT-1"), cond("c2", "RB-1")];
  assert.deepEqual(resolveQuickTag("cpt 1", cs), { kind: "existing", id: "c1" });
  assert.deepEqual(resolveQuickTag("CPT1", cs), { kind: "existing", id: "c1" });
  assert.deepEqual(resolveQuickTag("  RB-1 ", cs), { kind: "existing", id: "c2" });
});
t("a new tag is minted with the estimator's spelling (display), trimmed", () => {
  assert.deepEqual(resolveQuickTag("  LVT-2  ", []), { kind: "new", tag: "LVT-2" });
  assert.deepEqual(resolveQuickTag("Base  Rubber", []), { kind: "new", tag: "Base Rubber" });
  assert.equal(resolveQuickTag("   ", []), null);
});

// ── the live list: tag · SF/LF/EA · per sheet and total ─────────────────────
const cs = [cond("c1", "CPT-1"), cond("c2", "RB-1"), cond("c3", "EMPTY")];
const shapes = [
  room("r1", "c1", "A.pdf#2", 200), room("r2", "c1", "A.pdf#2", 150), room("r3", "c1", "A.pdf#10", 100),
  room("r4", "c1", "A.pdf#2", 80), room("r5", "c1", "A.pdf#2", 120),
  { id: "d1", condition_id: "c1", sheet_id: "A.pdf#2", measure_role: "deduct", computed: { area_sf: 20 } },
  line("b1", "c2", "A.pdf#2", 96.5), line("b2", "c2", "A.pdf#10", 40),
  { id: "k1", condition_id: "c2", sheet_id: "A.pdf#2", measure_role: "count", computed: { count: 3 } },
];
t("5 rooms + base: per-sheet and total, deduct subtracts, counts count", () => {
  const rows = quickRows(cs, shapes);
  assert.deepEqual(rows.map((r) => r.tag), ["CPT-1", "RB-1"]);            // rail order; empty tags are not in the list
  const cpt = rows[0];
  assert.equal(cpt.total.sf, 630);                                          // 200+150+100+80+120−20
  assert.deepEqual(cpt.sheets.map((q) => [q.key, q.sf]), [["A.pdf#2", 530], ["A.pdf#10", 100]]);   // natural order
  assert.equal(rows[1].total.lf, 136.5);
  assert.equal(rows[1].total.ea, 3);
  assert.equal(cpt.shapes, 6);
});
t("the list agrees with the Full engine's numbers (lib/totals) — one set of summing rules", () => {
  const rows = quickRows(cs, shapes);
  const full = conditionTotals(cs, shapes);
  assert.equal(rows[0].total.sf, full.find((r) => r.id === "c1").floor_sf);
  assert.equal(rows[1].total.lf, full.find((r) => r.id === "c2").lf);
  const bySheet = sheetTotals(cs, shapes).filter((r) => r.id === "c1");
  for (const q of rows[0].sheets) assert.equal(q.sf, bySheet.find((r) => r.sheet_id === q.key).floor_sf);
});
t("a ×N multiplier carries (a Full condition viewed in Quick reads the same)", () => {
  const rows = quickRows([cond("c1", "CPT-1", { multiplier: 3 })], [room("r1", "c1", "A.pdf", 100)]);
  assert.equal(rows[0].total.sf, 300);
});
t("quantity text shows only the units a tag has", () => {
  assert.equal(qtyText({ sf: 1240.4, lf: 0, ea: 0 }), "1,240 SF");
  assert.equal(qtyText({ sf: 0, lf: 180, ea: 2 }), "180 LF · 2 EA");
  assert.equal(qtyText({ sf: 0, lf: 0, ea: 0 }), "—");
});

// ── export ───────────────────────────────────────────────────────────────────
t("CSV: a line per sheet, then the tag's TOTAL; commas quoted", () => {
  const csv = quickCsv(quickRows(cs, shapes), { projectName: "Kilwins, E-town", sheetLabel: (k) => ({ "A.pdf#2": "A1.1", "A.pdf#10": "A1.2" }[k] || k) });
  const lines = csv.trim().split("\n");
  assert.equal(lines[0], '"Quick takeoff — Kilwins, E-town"');
  assert.equal(lines[1], "Tag,Sheet,SF,LF,EA");
  assert.deepEqual(lines.slice(2), [
    "CPT-1,A1.1,530,,", "CPT-1,A1.2,100,,", "CPT-1,TOTAL,630,,",
    "RB-1,A1.1,,96.5,3", "RB-1,A1.2,,40,", "RB-1,TOTAL,,136.5,3",
  ]);
});
t("xlsx: Quantities + By sheet tabs from the same rows", () => {
  const wb = quickWorkbook(quickRows(cs, shapes));
  assert.deepEqual(wb.map((s) => s.name), ["Quantities", "By sheet"]);
  assert.equal(wb[0].rows.length, 3);                      // header + 2 tags
  assert.equal(wb[0].rows[1][1].v, 630);
  assert.equal(wb[1].rows.length, 5);                      // header + 4 (tag, sheet) lines
});

console.log(`\n${pass} passed`);
