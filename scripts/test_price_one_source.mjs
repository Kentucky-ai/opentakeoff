// Prices come from one source and are rounded once (tester 2026-12-15: the Marketplace's banner and cards disagreed, "about
// 0.6¢ a question" vs "~0.5¢", "$4.36" vs "$4.33"). The app's figures are the platform's own prices: the Plan Indexer's from the
// billing answer (backend ka_stacks.indexer_prices), a stack's model from its listed per-1M-token rates; the bid package is
// priced by the backend from those (ka_stacks._job, tested in backend/tests/test_ka_stacks.py) and the card's breakdown is the
// same parts. "~0.5¢" and "$4.33" are the platform portal's own generic figure, shown in its pages, not the app's.
// Run: node scripts/test_price_one_source.mjs
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { indexerRateWords, money, questionWords, smallMoney, usdToCents } from "../frontend/src/lib/stacks.js";
import { questionUsd } from "../frontend/src/lib/modelPrice.js";

const SRC = fileURLToPath(new URL("../frontend/src/", import.meta.url));
const files = (dir, acc = []) => {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) { if (!["locales", "os", "node_modules"].includes(n)) files(p, acc); }
    else if (/\.(jsx?|mjs)$/.test(n)) acc.push(p);
  }
  return acc;
};
// no Plan Indexer price written into the copy: every one is the billing answer's (the drop screen, New project, Documents,
// Company setup's Services and the shelf all read the same prices)
for (const f of files(SRC)) {
  const code = readFileSync(f, "utf8");
  for (const m of code.matchAll(/(?:tx\(|k=\{?)"([^"]*)"/g)) {
    assert.doesNotMatch(m[1], /\d+¢ a (drawing|spec) page|\$\d+(\.\d\d)? minimum per upload/, `${f.slice(SRC.length)} writes a Plan Indexer price: ${m[1].slice(0, 80)}`);
  }
}
for (const f of ["pages/NewProject.jsx", "pages/project/DocsTab.jsx", "pages/Setup/ServicesStatus.jsx"]) {
  assert.match(readFileSync(join(SRC, f), "utf8"), /indexerRateWords\(/, `${f} names the platform's Plan Indexer prices`);
}
assert.equal(indexerRateWords({ drawing_page_usd: "0.04", spec_page_usd: "0.02", min_job_usd: "1.50" }), "4¢ a drawing page, 2¢ a spec page, $1.50 minimum per upload");
assert.equal(indexerRateWords(null), "");

// a question: the backend's question_usd (kept to the millionth) and the model rows' questionUsd read the same figure, rounded
// once where it is shown (0.00645 read 0.7¢ on the shelf when it was first rounded to 0.0065, and 0.6¢ in Account & AI)
assert.equal(questionWords({ items: [{ kind: "model", question_usd: "0.00624" }] }), "about 0.6¢ a question");
assert.equal(smallMoney("0.00624"), smallMoney(questionUsd({ pricing: { input_per_mtok_usd: "0.6", output_per_mtok_usd: "2.4" } })));

// the stack card's hover breakdown is the backend's priced parts, which add up to its headline
const shelf = readFileSync(join(SRC, "components/market/StackShelf.jsx"), "utf8");
assert.match(shelf, /stack\.job_parts\.map\(\(p\) => `\$\{p\.name\} \$\{money\(usdToCents\(p\.usd\)\)\}`\)/);
const parts = [{ name: "US model", usd: "0.23" }, { name: "Plan Indexer", usd: "4.20" }];
assert.equal(money(parts.reduce((a, p) => a + usdToCents(p.usd), 0)), money(usdToCents("4.43")));
const py = readFileSync(new URL("../backend/ka_stacks.py", import.meta.url), "utf8");
assert.match(py, /"job_parts": out, "job_source": "items"/, "the breakdown is the parts the headline sums");
console.log("price one source ok");
