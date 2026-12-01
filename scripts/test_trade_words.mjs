// A trade prints as the catalog labels it, and the label typed or picked back stores the trade id
// (frontend/src/lib/tradeWords.js; parity with the catalog: backend/tests/test_trade_words_parity.py).
import assert from "node:assert/strict";
import { tradeOfWord, tradeWord } from "../frontend/src/lib/tradeWords.js";

assert.equal(tradeWord("doors_windows"), "Doors & windows");
assert.equal(tradeWord("glazing"), "Glazing & storefront");
assert.equal(tradeWord("Ductwork insulation"), "Ductwork insulation");   // typed, not catalogued: as typed
assert.equal(tradeOfWord("Doors & windows"), "doors_windows");
assert.equal(tradeOfWord("doors_windows"), "doors_windows");
assert.equal(tradeOfWord("Glazing & storefront"), "glazing");
assert.equal(tradeOfWord("acoustical ceiling"), "acoustical ceiling");
assert.equal(tradeOfWord("Fire "), "fire");
console.log("trade words ok");
