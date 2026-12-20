// node scripts/test_bulk_price.mjs — onboarding: select lines and set one price with one confirm; an empty estimate
// offers "Import a price list (CSV)" (demo 2026-11-21).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const src = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
let n = 0;
const fn = src.slice(src.indexOf("async function setBulk"), src.indexOf("const review = (rowsToMark"));
assert.equal((fn.match(/confirmDialog\(/g) || []).length, 1, "one confirm for the batch"); n++;
assert.match(fn, /for \(const \[r, kind\] of before\) await attempt\(`\$\{r\.id\}:rate`, \(\) => onRate\(kind, r\.item, (?:toStoredRate\(r, value\)|value)/); n++;
assert.match(fn, /label: tx\("Undo"\)/); n++;
assert.match(src, /data-testid="bulk-set-price"/); n++;
assert.match(src, /to="\/library\?import=items" data-testid="import-price-list"[^>]*>.*Import a price list \(CSV\)/); n++;
console.log(`test_bulk_price: ${n} assertions passed`);
