// A schedule read sideways (rooms across, attributes down) keeps every printed row: two rows read alike, one after
// the other ("CL" twice in a finish schedule, live test 2026-12-15), are two columns of the view, not one. Codes are
// deduped only where conditions are made. Run: node scripts/test_schedule_view_repeated_rows.mjs
import assert from "node:assert/strict";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const { scheduleTableView } = await import(pathToFileURL(path.join(root, "frontend/src/lib/scheduleTableView.js")).href);

const cell = (text) => ({ text, bbox: [0, 0, 0.1, 0.1] });
const row = (name, a, b) => ({ key: name, cells: { ROOM: cell(name), "101": cell(a), "102": cell(b) } });
const table = { sheet: "fict.pdf#3", title: "ROOM FINISH SCHEDULE", headers: ["ROOM", "101", "102"],
  rows: [row("FLOOR", "LVT-1", "CPT-1"), row("CL", "GWB", "ACT-1"), row("CL", "9'-0\"", "8'-0\""), row("BASE", "RB-1", "RB-1")] };
const view = scheduleTableView(table);
assert.equal(view.transposed_view, true);
assert.deepEqual(view.headers, ["ROOM", "FLOOR", "CL", "CL 2", "BASE"], "the second CL row is its own column");
const r101 = view.rows.find((r) => r.key === "101");
assert.equal(r101.cells.CL.text, "GWB");
assert.equal(r101.cells["CL 2"].text, "9'-0\"", "and keeps its own value instead of overwriting the first");
const r102 = view.rows.find((r) => r.key === "102");
assert.equal(r102.cells.CL.text, "ACT-1");
assert.equal(r102.cells["CL 2"].text, "8'-0\"");

// a plain (row-per-mark) schedule keeps both repeated rows as they were read
const plain = scheduleTableView({ sheet: "fict.pdf#3", headers: ["MARK", "DESCRIPTION"],
  rows: [{ key: "CL", cells: { MARK: cell("CL"), DESCRIPTION: cell("CLEAR SEALER") } }, { key: "CL", cells: { MARK: cell("CL"), DESCRIPTION: cell("CLEAR SEALER") } }] });
assert.equal(plain.rows.length, 2);
console.log("  ✓ repeated schedule rows are all kept in the schedule view");
