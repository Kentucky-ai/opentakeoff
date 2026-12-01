import { readFileSync } from "node:fs";
const lib = process.argv[2];
const { conditionTotals } = await import(lib + "/totals.js");
const { priceEstimate } = await import(lib + "/estimate.js");
const docs = JSON.parse(readFileSync(0, "utf8"));
const out = docs.map((doc) => {
  const rows = conditionTotals(doc.conditions || [], doc.shapes || [], null);
  const est = priceEstimate({ rows, conditions: doc.conditions || [], settings: doc.estimate_settings || null });
  return { total: est.total, material: est.material, labor: est.labor, tax: est.tax, overhead: est.overhead, profit: est.profit,
    lines: est.lines.map((l) => [l.id, l.unit, l.material_qty, l.labor_qty, l.material_cost, l.labor_cost, l.materials_cost, l.materials_labor_cost, l.missing.length]) };
});
console.log(JSON.stringify(out));
