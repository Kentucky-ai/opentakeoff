// lib/tabKeys.js: which tab an arrow / Home / End key moves to.
import assert from "node:assert/strict";
import { tabTarget } from "../frontend/src/lib/tabKeys.js";

assert.equal(tabTarget("ArrowRight", 0, 4), 1);
assert.equal(tabTarget("ArrowRight", 3, 4), 0);   // wraps
assert.equal(tabTarget("ArrowLeft", 0, 4), 3);    // wraps
assert.equal(tabTarget("ArrowLeft", 2, 4), 1);
assert.equal(tabTarget("Home", 2, 4), 0);
assert.equal(tabTarget("End", 0, 4), 3);
assert.equal(tabTarget("ArrowDown", 0, 3), null);       // horizontal list ignores up/down
assert.equal(tabTarget("ArrowDown", 0, 3, true), 1);    // vertical list uses them
assert.equal(tabTarget("ArrowRight", 0, 3, true), null);
assert.equal(tabTarget("a", 0, 3), null);
assert.equal(tabTarget("ArrowRight", 0, 0), null);
console.log("tab keys ok");
