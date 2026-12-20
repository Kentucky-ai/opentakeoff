// The Plan Indexer's read of an upload names its price (QA 2026-12-15: a 1-page upload was read at once and billed the $2.00
// minimum, and the drop screen named no price). Before the drop, the drop screen's line gives the platform's own rates
// (billing.indexer); as the read starts, the reading line gives this read's price (backend read_quote), or the free pages it
// uses. No price is made up: with no quote, or no prices, nothing is said.
// Run: node scripts/test_upload_read_price.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { indexerRateWords, readPriceWords } from "../frontend/src/lib/stacks.js";
import { planIndexStatus, progressWords } from "../frontend/src/lib/planIndexStatus.js";

const quote = (pages, usd, extra = {}) => ({ pages, usd, drawing_page_usd: "0.07", spec_page_usd: "0.04", min_job_usd: "2.50", minimum: Number(usd) === 2.5, ...extra });

// the read's price, from the quote the server sent (fictional prices: whatever the platform says is what is shown)
assert.equal(readPriceWords(quote(1, "2.50")), "$2.50, the minimum per upload");
assert.equal(readPriceWords(quote(64, "4.48")), "$4.48 for 64 pages");
assert.equal(readPriceWords(quote(1, "2.50", { free_pages_left: 37 })), "uses 1 free page");
assert.equal(readPriceWords(quote(12, "2.50", { free_pages_left: 37 })), "uses 12 free pages");
assert.equal(readPriceWords(quote(64, "4.48", { free_pages_left: 3 })), "uses your 3 free pages, then 7¢ a drawing page");
assert.equal(readPriceWords(null), "", "no quote: no price");
assert.equal(readPriceWords(quote(0, "2.50")), "", "nothing new to bill (a re-read of a read set): no price claimed");

// the drop screen's rates, from the billing answer's prices; none known, nothing said
assert.equal(indexerRateWords({ drawing_page_usd: "0.07", spec_page_usd: "0.04", min_job_usd: "2.50" }), "7¢ a drawing page, 4¢ a spec page, $2.50 minimum per upload");
assert.equal(indexerRateWords(null), "");

// as the read starts: the Plan Indexer's line carries the price
const reading = { state: "indexing", files: [{ name: "A.pdf" }], pages_total: 1, pages_new: 1, progress: { stage: "indexer", step: "drawings", done: 0, total: 0 },
  read_quote: quote(1, "2.50") };
const st = planIndexStatus(reading);
assert.equal(st.price, "$2.50, the minimum per upload");
assert.match(st.message, /This read: \$2\.50, the minimum per upload\./);
assert.ok(progressWords(st), "the busy line still says the stage");
// the free reader on this computer reads nothing billed: no price
const local = planIndexStatus({ ...reading, progress: { stage: "pages", done: 0, total: 1 } });
assert.equal(local.price, "");
assert.doesNotMatch(local.message, /This read/);

// the drop screen line (lib/billing.js indexerNote) and the reading line (PlanIndexProgress) show these words
const billing = readFileSync(new URL("../frontend/src/lib/billing.js", import.meta.url), "utf8");
assert.match(billing, /indexerRateWords\(billing\?\.indexer\)/);
const progress = readFileSync(new URL("../frontend/src/components/PlanIndexProgress.jsx", import.meta.url), "utf8");
assert.equal((progress.match(/status\.price/g) || []).length >= 3, true, "strip, compact and full lines carry the price");
const drop = readFileSync(new URL("../frontend/src/components/CanvasState.jsx", import.meta.url), "utf8");
assert.match(drop, /<span className="cv-drop-note">\{indexerNote\(billing\)\}<\/span>/, "the price line stays in view while the upload runs");

console.log("test_upload_read_price: ok");
