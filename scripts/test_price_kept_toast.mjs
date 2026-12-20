// node scripts/test_price_kept_toast.mjs — "Keep the old price" stays the default in the price check, but throwing a
// typed price away says "price not changed" with an Undo that applies it (demo 2026-11-21).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const src = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
let n = 0;
assert.match(src, /cancelLabel: tx\("Keep the old price"\)/); n++;
const body = src.slice(src.indexOf("async function commitRate"), src.indexOf("async function priceLooksRight"));
assert.match(body, /price not changed/); n++;
assert.match(body, /label: tx\("Undo"\), onClick: \(\) =>\s*attempt\(`\$\{row\.id\}:rate`, \(\) => onRate\(kind, row\.item, (?:toStoredRate\(row, value\)|value)/); n++;
console.log(`test_price_kept_toast: ${n} assertions passed`);
