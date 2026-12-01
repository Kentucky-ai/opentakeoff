// The Add condition dialog's "Your <trade> conditions" list (doors trade check 2026-11-21): with seven of thirty saved
// conditions already on the job, the collapsed list showed those seven greyed "on this job" rows and only one you could
// add; and the other-trade chips were CSS-capitalized ("Doors & Windows") instead of the catalog label.
import assert from "node:assert/strict";
import fs from "node:fs";
import { shownLibraryRows } from "../frontend/src/lib/conditionLibrary.js";

const rows = [
  { id: "a", tag: "AL-1", onJob: true }, { id: "b", tag: "F1", onJob: true }, { id: "c", tag: "F2", onJob: true },
  { id: "d", tag: "HM-1", onJob: false, tagTakenBy: "paint" },
  ...Array.from({ length: 10 }, (_, i) => ({ id: `h${i}`, tag: `HW-0${i}`, onJob: false, tagTakenBy: "" })),
];
const shown = shownLibraryRows(rows, { limit: 8 });
assert.equal(shown.length, 8);
assert.deepEqual(shown.map((e) => e.id), ["h0", "h1", "h2", "h3", "h4", "h5", "h6", "h7"], "rows you can still add come first, in saved order");
const all = shownLibraryRows(rows, { showAll: true, limit: 8 });
assert.deepEqual(all.slice(-4).map((e) => e.id), ["a", "b", "c", "d"], "on-the-job and tag-taken rows last, still listed");
assert.equal(all.length, rows.length);

const css = fs.readFileSync(new URL("../frontend/src/styles/canvas.css", import.meta.url), "utf8");
const chip = css.match(/\.cv-lib-chip\s*\{[^}]*\}/)[0];
assert.ok(!/text-transform/.test(chip), "a trade chip prints the catalog label as written");
const dlg = fs.readFileSync(new URL("../frontend/src/components/AddConditionDialog.jsx", import.meta.url), "utf8");
assert.match(dlg, /\{chipWord\(t\.trade\)\} · \{t\.count\}/, "the chip prints chipWord (catalog label, typed trades capitalized first letter)");
console.log("library rows shown: ok");
