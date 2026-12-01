// The company waste default moved: the Markups step offers it to saved conditions still at the old one (Apply / Leave as is).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const src = readFileSync(new URL("../frontend/src/pages/Setup/MarkupsSheet.jsx", import.meta.url), "utf8");
assert.match(src, /api\.libraryWasteDefaultCount\(from\)/);
assert.match(src, /if \(count > 0\) \{ setWasteOffer\(\{ from, to, count \}\); setBusy\(false\); return; \}/, "the sheet waits for the answer when conditions qualify");
assert.match(src, /Apply <0\/>% waste to the <1\/> condition[\s\S]{0,200}c=\{\[wasteOffer\.to, wasteOffer\.count/);
assert.match(src, /Leave as is/);
assert.match(src, /libraryWasteDefaultUndo\(r\.ids, o\.from, o\.to\)/, "one Undo");
const api = readFileSync(new URL("../frontend/src/api.js", import.meta.url), "utf8");
for (const n of ["libraryWasteDefaultCount", "libraryWasteDefaultApply", "libraryWasteDefaultUndo"]) assert.match(api, new RegExp(n));
console.log("waste default offer: all checks passed");
