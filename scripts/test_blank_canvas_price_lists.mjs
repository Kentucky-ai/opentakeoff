// A price list is not a plan (live test r30, item 15a): a CSV dropped on the blank new-project canvas made a project named
// after the CSV. The blank canvas sorts a drop (lib/projectStart.js sortBlankDrop): price lists never make or name a
// project, and go to the Library's price drop one click away (lib/priceDropOffer.js sendToPriceDrop: the files wait for
// components/PriceDropDialog.jsx, which reads them as if dropped on it).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { PRICE_LIST_FILE, sortBlankDrop, startWithPlans } from "../frontend/src/lib/projectStart.js";
import { PRICE_DROP_OPEN, holdPriceFiles, sendToPriceDrop, takeHeldPriceFiles } from "../frontend/src/lib/priceDropOffer.js";

const file = (name) => ({ name });
const names = (l) => l.map((f) => f.name);

// sorting a drop
for (const n of ["prices.csv", "Vendor Quote.XLSX", "book.xls", "b.xlsm", "c.ods", "d.tsv", "e.iif", "f.otprices"]) assert.ok(PRICE_LIST_FILE.test(n), n);
for (const n of ["A-101.pdf", "set.zip", "plan.dxf", "photo.jpg"]) assert.ok(!PRICE_LIST_FILE.test(n), n);
assert.deepEqual(sortBlankDrop([file("Fictional prices.csv")]), { plans: [], prices: [file("Fictional prices.csv")], others: [] });
const mixed = sortBlankDrop([file("A-101.pdf"), file("Fictional prices.csv")]);
assert.deepEqual([names(mixed.plans), names(mixed.prices)], [["A-101.pdf"], ["Fictional prices.csv"]]);

// a price list alone makes no project; with plans it never names one
const calls = [];
const api = {
  createProject: async (b) => { calls.push(["create", b.name]); return { id: "p-new", name: b.name }; },
  uploadDocuments: async (id, files) => { calls.push(["upload", names(files)]); },
  renameProject: async (id, name) => { calls.push(["rename", name]); return { id, name }; },
};
await assert.rejects(startWithPlans(api, [file("Fictional prices.csv")]), /no files/);
assert.deepEqual(calls, [], "nothing is made for a price list");
const p = await startWithPlans(api, [file("Fictional prices.csv"), file("A-101 Finish Plan.pdf")]);
assert.equal(p.name, "A-101 Finish Plan");
assert.deepEqual(calls.find((c) => c[0] === "upload")[1], ["A-101 Finish Plan.pdf"], "the price list is not uploaded as a plan");

// the price drop takes the files once
let opened = 0;
globalThis.addEventListener?.(PRICE_DROP_OPEN, () => { opened++; });
sendToPriceDrop([file("Fictional prices.csv")]);
assert.deepEqual(names(takeHeldPriceFiles()), ["Fictional prices.csv"]);
assert.deepEqual(takeHeldPriceFiles(), [], "taken once");
if (globalThis.addEventListener) assert.equal(opened, 1, "the dialog is asked to open");
holdPriceFiles(null);
assert.deepEqual(takeHeldPriceFiles(), []);

// the blank canvas and the pages around it use them
const blank = readFileSync(new URL("../frontend/src/components/CanvasState.jsx", import.meta.url), "utf8");
assert.match(blank, /const \{ plans, prices: lists, others: rest \} = sortBlankDrop\(list\);/);
assert.match(blank, /if \(plans\.length\) onUpload\(plans\);/, "only plans are uploaded");
assert.match(blank, /tx\("Drop plans \(PDF\) to start a project; price lists go to the Library\."\)/);
assert.match(blank, /onClick=\{\(\) => \{ sendToPriceDrop\(prices\); setPrices\(\[\]\); \}\}/);
const start = readFileSync(new URL("../frontend/src/pages/ProjectStart.jsx", import.meta.url), "utf8");
assert.match(start, /<PriceDropHost projectId="" \/>/, "the new-project page has the price drop too");
const dialog = readFileSync(new URL("../frontend/src/components/PriceDropDialog.jsx", import.meta.url), "utf8");
assert.match(dialog, /const files = takeHeldPriceFiles\(\);\s*if \(files\.length\) flow\.start\(files\);/);
// plans and a price list together (item 15b): the plans go up, and a toast says the price list was left out and offers it
assert.match(blank, /if \(plans\.length && lists\.length\) \{\s*toast\(tx\("Left out of the plans: \{\{names\}\}\. Price lists go to the Library\."/);
assert.match(blank, /action: \{ label: tx\("Send to the Library's price drop"\), onClick: \(\) => sendToPriceDrop\(lists\) \}/);
console.log("blank canvas price lists: ok");
