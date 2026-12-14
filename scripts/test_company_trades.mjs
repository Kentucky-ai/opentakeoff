// lib/companyTrades.js — a trade's settings show only to a company that does that trade.
import assert from "node:assert/strict";
import { companyDoes } from "../frontend/src/lib/companyTrades.js";

assert.equal(companyDoes({ trades_in_scope: [] }, "tile"), false);                 // not picked yet: none shown
assert.equal(companyDoes({}, "flooring"), false);
assert.equal(companyDoes({ trades_in_scope: ["drywall", "paint"] }, "tile"), false);
assert.equal(companyDoes({ trades_in_scope: ["drywall", "paint"] }, "flooring"), false);
assert.equal(companyDoes({ trades_in_scope: ["flooring"] }, "tile"), true);       // flooring covers tile
assert.equal(companyDoes({ trades_in_scope: ["Ceramic Tile"] }, "tile"), true);
assert.equal(companyDoes({ trades_in_scope: ["ceramic_tile"] }, "flooring"), true);
assert.equal(companyDoes({ trades_in_scope: ["carpet"] }, "tile"), false);          // carpet is flooring, not tile
assert.equal(companyDoes({ trades_in_scope: ["electrical"] }, "electrical"), true);
console.log("company trades ok");
