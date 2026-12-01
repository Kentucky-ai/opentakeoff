// New project (frontend/src/pages/NewProject.jsx): the company's trades arrive from GET /api/company/trade-packages after
// the page opens. Only a trade the person adds or removes keeps them out; typing the project name, GC or location does
// not. A form-wide onInputCapture marked any keystroke as a trade edit, so a project named before the trades arrived
// was created with General only (integration journey 2026-11-20: Flooring and Paint were dropped from the first bid).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("../frontend/src/pages/NewProject.jsx", import.meta.url), "utf8");
const marks = [...src.matchAll(/packageEdited\.current\s*=\s*true/g)].map((m) => src.slice(Math.max(0, src.lastIndexOf("\n", m.index)), m.index));
assert.ok(marks.length >= 2, "TradeChips add and remove still count as trade edits");
for (const line of marks) assert.match(line, /on(Add|Remove)=/, `only a trade add/remove marks the trades edited: ${line.trim().slice(0, 80)}`);
assert.doesNotMatch(src, /onInputCapture=\{[^}]*packageEdited/, "a keystroke anywhere in the form is not a trade edit");
assert.match(src, /if \(!packageEdited\.current && r\.company_packages\?\.length\) setPackages\(r\.company_packages\)/, "the company's trades apply when they arrive");
console.log("test_new_project_trades: ok");
