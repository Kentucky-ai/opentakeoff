// Retest G2: on the Projects page a drop of only a .txt, a CSV or a fake zip silently opened the blank new-project page
// (onDrop handed an empty list on, so the "Plans need to be PDF files or a planset .zip." toast could never show); PDF +
// CSV + .txt lost the CSV and the .txt without a word; Add plans stored a .txt or a price CSV as an "attachment". Every
// drop is sorted (lib/projectsDrop.js): plans go on, price lists go to the price drop, the rest is named.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dropNotice, looksLikeZip, sortProjectsDrop } from "../frontend/src/lib/projectsDrop.js";

const ZIP = new Uint8Array([0x50, 0x4b, 3, 4]), TEXT = new Uint8Array([0x68, 0x69, 0x0a, 0x0a]);
const file = (name, bytes = new Uint8Array([0x25, 0x50, 0x44, 0x46])) => ({ name, slice: () => ({ arrayBuffer: async () => bytes.buffer }) });
const names = (l) => l.map((f) => f.name);

assert.equal(await looksLikeZip(file("set.zip", ZIP)), true);
assert.equal(await looksLikeZip(file("fake.zip", TEXT)), false);

const s = await sortProjectsDrop([file("A-101.pdf"), file("Fictional prices.csv"), file("Notes.txt"), file("fake.zip", TEXT), file("set.zip", ZIP)]);
assert.deepEqual(names(s.plans), ["A-101.pdf", "set.zip"]);
assert.deepEqual(names(s.prices), ["Fictional prices.csv"]);
assert.deepEqual(names(s.others), ["Notes.txt"]);
assert.deepEqual(names(s.badZips), ["fake.zip"]);
assert.equal((await sortProjectsDrop([file("job.otk")])).otk.name, "job.otk");

// what is said
const mixed = dropNotice(s);
assert.match(mixed, /^Left out of the plans:/);
assert.match(mixed, /fake\.zip: not a readable zip\./);
assert.match(mixed, /Notes\.txt: not a plan file\./);
assert.match(mixed, /Fictional prices\.csv: a price list, so it goes to the Library's price drop\./);
const none = dropNotice(await sortProjectsDrop([file("Notes.txt")]));
assert.match(none, /Notes\.txt: not a plan file\. Plans need to be PDF files or a planset \.zip\./);
assert.match(dropNotice(await sortProjectsDrop([file("fake.zip", TEXT)])), /not a readable zip\. Plans need to be PDF files/);
assert.equal(dropNotice(await sortProjectsDrop([file("A-101.pdf")])), "", "plans alone: nothing to say");

// the Projects page hands every file on and says what it left out; no plans opens nothing
const dash = readFileSync(new URL("../frontend/src/pages/Dashboard.jsx", import.meta.url), "utf8");
assert.match(dash, /onDrop: \(e\) => \{[^\n]*startWith\(\[\.\.\.e\.dataTransfer\.files\]\); \}/, "the page drop hands on every file");
const startWith = dash.slice(dash.indexOf("async function startWith("), dash.indexOf("const hasFiles"));
assert.match(startWith, /const sorted = await sortProjectsDrop\(list\);/);
assert.match(startWith, /if \(sorted\.prices\.length\) sendToPriceDrop\(sorted\.prices\);/);
assert.match(startWith, /if \(!sorted\.plans\.length\) \{[^}]*toast\(notice/);
assert.match(startWith, /if \(notice\) toast\(notice, \{ tone: "info"[^]*stashPlanFiles\(sorted\.plans\);\s*nav\("\/projects\/new"\)/, "plans go on, with what was left out said");
assert.match(dash, /<PriceDropHost projectId="" \/>/, "the price drop opens on the Projects page");

// Add plans (the sheets grid) takes plans only
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
const up = canvas.slice(canvas.indexOf("const uploadFirstPlans = async"), canvas.indexOf("const [loadNonce"));
assert.match(up, /const sorted = await sortProjectsDrop\(dropped\);/);
assert.match(up, /if \(sorted\.prices\.length\) sendToPriceDrop\(sorted\.prices\);/);
assert.match(up, /const files = sorted\.plans;\s*if \(!files\.length\) \{ setFirstUpload\(\{ msg: "", err: notice/);
assert.match(up, /api\.uploadDocuments\(id, files,/);
console.log("projects drop sorted: ok");
