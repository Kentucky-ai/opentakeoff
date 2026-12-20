// First-run copy must not promise what is paid (AGENTS.md: reading plan content is the Plan Indexer, a paid
// add-on) and the overview's "not yet" count must name what it counts.
import fs from "node:fs";
import assert from "node:assert/strict";

const np = fs.readFileSync(new URL("../frontend/src/pages/NewProject.jsx", import.meta.url), "utf8");
assert.ok(!/Both are free, without AI/.test(np), "New project must not call plan reading free");
// the price is the platform's own (the billing answer's Plan Indexer prices), never written into the copy (tester 2026-12-15)
assert.ok(/(?:The|Add the) Plan Indexer \(\{\{rate\}\}\)/.test(np) && /indexerRateWords\(useBilling\(\)\?\.indexer\)/.test(np),
  "New project names the Plan Indexer and its price, so nobody thinks it is free");
assert.ok(!/5¢ a drawing page/.test(np), "no price written into the copy");
assert.ok(!/read by the Plan Indexer, without AI/.test(np), "no unconditional 'read by the Plan Indexer'");

const home = fs.readFileSync(new URL("../frontend/src/pages/project/HomeTab.jsx", import.meta.url), "utf8");
assert.ok(!/\$\{notYet\.length\} once the estimate has lines/.test(home), "a bare number reads as '5 once the estimate has lines'");
assert.ok(/plural\(notYet\.length, "check"\)\} once the estimate has lines/.test(home));
console.log("ok  first-run copy\n1 passed");
