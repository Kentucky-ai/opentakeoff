import assert from "node:assert/strict";
import { scaleWords } from "../frontend/src/lib/scaleWords.js";

assert.equal(scaleWords({ label: '1/4" = 1\'-0"', set_by: "hand" }), '1/4" = 1\'-0" · set by hand');
assert.equal(scaleWords({ label: '1/8" = 1\'-0"', multi: true }), '1/8" = 1\'-0" +');
assert.equal(scaleWords(null), ""); assert.equal(scaleWords({}), "");
console.log("scale words: ok");
