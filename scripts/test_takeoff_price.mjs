// The AI takeoff menu says what each run costs before it runs (live e2e: no price and no "free" wording on the menu).
// Run: node scripts/test_takeoff_price.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { freeLeftLine, freeModelSheets, sheetPrice } from "../frontend/src/lib/takeoffPrice.js";

assert.equal(sheetPrice("1.50", false), "1 sheet · $1.50");
assert.equal(sheetPrice(2, false), "1 sheet · $2.00");
assert.equal(sheetPrice("0.00", false), "1 sheet · free", "a model the catalogue lists at $0 says free");
assert.equal(sheetPrice("1.50", true), "1 sheet · free", "a free starter sheet says free");
assert.equal(sheetPrice(undefined, false), "");
assert.equal(sheetPrice(null, false), "");
assert.equal(sheetPrice("n/a", false), "");

// the starter allowance (billing.starter, what the platform sends now) is read, not only the older first_model_sheets
assert.deepEqual(freeModelSheets({ card_on_file: false, starter: { model_sheets: { granted: 2, left: 1 } } }), { granted: 2, left: 1 });
assert.deepEqual(freeModelSheets({ first_model_sheets: { granted: 3, used: 1, left: 2 } }), { granted: 3, left: 2 });
assert.equal(freeModelSheets({ card_on_file: true, starter: { model_sheets: { granted: 2, left: 2 } } }), null, "a card on file: no starter line");
assert.equal(freeModelSheets({ card_on_file: false, starter: { model_sheets: { granted: 2, left: 0 } } }), null);
assert.equal(freeModelSheets(null), null);
assert.equal(freeLeftLine(freeModelSheets({ card_on_file: false, starter: { model_sheets: { granted: 2, left: 1 } } })), "First 2 sheets free: 1 left.");

const menu = readFileSync(new URL("../frontend/src/components/RunModelsButton.jsx", import.meta.url), "utf8");
assert.match(menu, /freeLeftLine\(freeModelSheets\(billing\)\)/, "the menu reads the free sheets from either field");
assert.match(menu, /modelRunWords\(added\.prices\?\.\[id\]/, "each entry says its per-sheet price");
console.log("model price ok");

// AI page reads and the drawing models' own panels say the real price, never "est. $0.00" or only "billed per use" (live test
// 2026-12-14: Floors & Rooms and "Read 1 page" said "billed per use"; the Documents card said "est. $0.00")
import { modelRunWords, readPriceWords, usdWords } from "../frontend/src/lib/takeoffPrice.js";
assert.equal(usdWords(0.004), "under 1¢");
assert.equal(usdWords(0.023), "2¢");
assert.equal(usdWords(3.1), "$3.10");
const one = readPriceWords({ pages: 1, price: { known: true, usd: 0.0235, per_page_usd: 0.0235 } });
assert.equal(one.text, "about 2¢ for 1 page");
assert.equal(one.button, "Read 1 page · about 2¢");
assert.equal(readPriceWords({ pages: 40, price: { known: true, usd: 0.6 } }).text, "about 60¢ for 40 pages");
const tiny = readPriceWords({ pages: 1, price: { known: true, usd: 0.0005 } });
assert.equal(tiny.text, "under 1¢ for 1 page", "a tiny read is never $0.00");
const unknown = readPriceWords({ pages: 3, est_cost_usd: 0.0, price: { known: false } });
assert.equal(unknown.known, false);
assert.doesNotMatch(unknown.text, /\$0\.00/);
assert.match(unknown.text, /not listed/);
assert.equal(unknown.button, "Read 3 pages");
assert.equal(readPriceWords(null, 2).button, "Read 2 pages", "no answer yet: no price made up");
assert.equal(modelRunWords("1.00", null), "1 sheet · $1.00");
assert.equal(modelRunWords("1.00", { granted: 2, left: 1 }), "1 sheet · free");
assert.match(modelRunWords(undefined, null), /No price is listed/);
for (const f of ["FloorModelPanel.jsx", "HvacModelPanel.jsx"]) {
  const src = readFileSync(new URL(`../frontend/src/components/${f}`, import.meta.url), "utf8");
  assert.match(src, /modelRunWords\(added\.prices\?\.(floors|hvac), freeModelSheets\(billing\)\)/, `${f} says the run's price`);
}
const docs = readFileSync(new URL("../frontend/src/pages/project/DocsTab.jsx", import.meta.url), "utf8");
assert.match(docs, /readPriceWords\(estimate\)/, "the Documents card reads the listed price");
assert.doesNotMatch(docs, /est\. \{\{usd\}\}/, "no est. $0.00 from the internal guess");
const picker = readFileSync(new URL("../frontend/src/components/assistant/SheetPicker.jsx", import.meta.url), "utf8");
assert.match(picker, /api\.parseEstimate\(projectId, picked\.map/, "the picker asks what the picked pages cost");
assert.match(picker, /price\.button/, "the Read button carries the price");
console.log("read price ok");

// The add-a-card card for a model run says the model's listed price (retest 2026-12-16: "billed at the model's price"
// with no "$1 per sheet"), from GET ka/added-models prices, never a price written in the app
import { modelPriceWords } from "../frontend/src/lib/takeoffPrice.js";
assert.equal(modelPriceWords({ floors: "1.00", hvac: "2.50" }, "floors"), "$1.00 per sheet");
assert.equal(modelPriceWords({ windows: "1.00", walls: "1.00" }), "$1.00 per sheet", "one price for every listed model");
assert.equal(modelPriceWords({ windows: "1.00", hvac: "2.50" }), "from $1.00 per sheet");
assert.equal(modelPriceWords({ floors: "0" }, "floors"), "", "a model listed free says no price here");
assert.equal(modelPriceWords({}, "floors"), "");
assert.equal(modelPriceWords(null), "");
const card = readFileSync(new URL("../frontend/src/components/AddCardCard.jsx", import.meta.url), "utf8");
assert.match(card, /modelPriceWords\(added\.prices, model\)/);
assert.match(card, /each sheet is billed at \{\{price\}\}/);
assert.doesNotMatch(card, /\$1(\.00)? per sheet/, "no price written in the card");
const lock = readFileSync(new URL("../frontend/src/components/PaidFeatureLocked.jsx", import.meta.url), "utf8");
assert.match(lock, /model=\{detail\?\.model \|\| model\}/);
console.log("add-a-card model price ok");

// A model already run on this sheet: the menu says it opens free, not the price of a new run (retest 2026-12-16: Floors
// said "1 sheet · $1.00" on a sheet that had already run; opening it shows the finished run, nothing is charged)
import { sheetRunWords } from "../frontend/src/lib/takeoffPrice.js";
assert.equal(sheetRunWords({ state: "done", job_id: "j1" }), "Already run on this sheet · free to open");
assert.equal(sheetRunWords({ state: "running" }), "Running on this sheet · free to open");
assert.equal(sheetRunWords({ state: "not_started" }), "");
assert.equal(sheetRunWords(null), "");
assert.match(menu, /ranHere\(id\) \|\| modelRunWords\(added\.prices\?\.\[id\]/);
assert.match(menu, /api\.floorCvStatus/);
assert.match(menu, /api\.hvacStatus/);
console.log("already-run menu line ok");
