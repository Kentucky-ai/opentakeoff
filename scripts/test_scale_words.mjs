import assert from "node:assert/strict";
import { scaleCell, scaleUnconfirmed, scaleWords } from "../frontend/src/lib/scaleWords.js";

assert.equal(scaleWords({ label: '1/4" = 1\'-0"', set_by: "hand" }), '1/4" = 1\'-0" · set by hand');
assert.equal(scaleWords({ label: '1/8" = 1\'-0"', multi: true }), '1/8" = 1\'-0" +');
assert.equal(scaleWords(null), ""); assert.equal(scaleWords({}), "");

// live 2026-12-14: Documents listed a read scale with no sign it was only a suggestion. Marked as the canvas chip is.
const read = { label: '1/4" = 1\'-0"', set_by: "printed", confirmed: false };
assert.equal(scaleUnconfirmed(read), true);
assert.deepEqual(scaleCell(read), { text: '1/4" = 1\'-0"', unconfirmed: true, mark: "unconfirmed", title: "Scale not confirmed — open Scale to confirm it" });
// confirmed on the canvas, or no word from the route: no mark (never guessed)
assert.deepEqual(scaleCell({ ...read, confirmed: true }), { text: '1/4" = 1\'-0"', unconfirmed: false, mark: "", title: "" });
assert.equal(scaleUnconfirmed({ label: '1/4" = 1\'-0"' }), false);
assert.equal(scaleUnconfirmed(null), false); assert.equal(scaleUnconfirmed({ confirmed: false }), false);
// an agent's or carried scale is not "set by hand" while unconfirmed
assert.equal(scaleWords({ label: '1/8" = 1\'-0"', set_by: "hand", confirmed: false }), '1/8" = 1\'-0"');
assert.equal(scaleWords({ label: '1/8" = 1\'-0"', set_by: "hand", confirmed: true }), '1/8" = 1\'-0" · set by hand');

// every Documents scale cell renders the mark
import { readFileSync } from "node:fs";
const docs = readFileSync(new URL("../frontend/src/pages/project/DocsTab.jsx", import.meta.url), "utf8");
assert.equal((docs.match(/<ScaleText scale=\{s(?:heet)?\.scale\} \/>/g) || []).length, 3, "the sheet list, the cards and the index table mark it");
assert.doesNotMatch(docs, /scaleWords\(s(?:heet)?\.scale\)/, "no scale cell prints the bare words");
console.log("scale words: ok");
