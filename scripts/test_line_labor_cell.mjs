// Labor per unit on a takeoff material line (live test 2026-12-14 #37), and Tab from its material price going to that
// labor field instead of the group header's hidden "Mark all reviewed" (#36). The backend half: backend/tests/
// test_line_labor_rate.py (pricing.line_labor_rows).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { costColumn } from "../frontend/src/lib/estimateGrid.js";

const wb = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
// the grid's own pairRows (a .jsx module node cannot import), run as written
const pairSrc = wb.slice(wb.indexOf("export function pairRows"), wb.indexOf("const norm = (s)")).replace("export function", "function");
const pairRows = new Function("costColumn", `${pairSrc}; return pairRows;`)(costColumn);
// the material row's empty Labor / unit cell is a typed cell when the line may take labor
assert.match(wb, /canAddLabor\(row\) \? <Cell format=\{rateCellText\} value=\{null\} grid=\{\[r, COLS\.labor\]\}/);
assert.match(wb, /const COLS = \{ qty: 0, rate: 1, labor: 2 \}/);
const can = wb.slice(wb.indexOf("const canAddLabor = (row) =>"), wb.indexOf("async function commitLineLabor"));
for (const need of ["!row.addon", "!row._twin", "row.finish_tag", "row.scope_item_ref", 'rateKind(row, method) === "material"', "!o.labor_of"])
  assert.ok(can.includes(need), `canAddLabor checks ${need}`);
// it writes the labor rate the pricer reads: labor_override scoped to the line's condition, named for its item
const commit = wb.slice(wb.indexOf("async function commitLineLabor"), wb.indexOf("// Bulk pricing for onboarding"));
assert.match(commit, /onRate\("labor", row\.item, (?:toStoredRate\(row, value\)|value), row\.finish_tag, value === 0\)/);
assert.match(commit, /label: tx\("Undo"\), onClick: \(\) => onRate\("labor", row\.item, 0, row\.finish_tag, false\)/, "Undo clears it");
// Tab walks the typed cells in order
const keys = wb.slice(wb.indexOf("function onGridKey"), wb.indexOf("const checkedRows"));
assert.match(keys, /e\.key === "Tab"/);
assert.match(keys, /order\[order\.indexOf\(t\) \+ \(e\.shiftKey \? -1 : 1\)\]/);
assert.match(keys, /\[0, 1, 2\]\.map/, "arrows reach the labor column too");

// the labor line the backend adds (same condition and item) is shown as the material's Labor sub-line
const rows = pairRows([
  { id: "EL1", finish_tag: "FL-1", item: "Fictional floor item", role: "finish", cost_category: "material" },
  { id: "EL1-LAB", finish_tag: "FL-1", item: "Fictional floor item", role: "labor", cost_category: "labor", labor_of: "s1::fictional floor item::finish" },
]);
assert.deepEqual(rows.map((r) => [r.id, !!r._twin, !!r._sub]), [["EL1", true, false], ["EL1-LAB", false, true]]);
console.log("line labor cell: ok");
