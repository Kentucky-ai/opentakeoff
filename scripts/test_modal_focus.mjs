// lib/modalFocus.js: where Tab goes inside an open modal (wrap at both ends, pull a stray focus in, empty dialog keeps focus).
import assert from "node:assert/strict";
import { nextFocus } from "../frontend/src/lib/modalFocus.js";

const a = ["a", "b", "c"];
assert.equal(nextFocus(a, 0, false), null);      // middle stops are the browser's
assert.equal(nextFocus(a, 1, true), null);
assert.equal(nextFocus(a, 2, false), "a");       // Tab off the last stop wraps to the first
assert.equal(nextFocus(a, 0, true), "c");        // Shift+Tab off the first wraps to the last
assert.equal(nextFocus(a, -1, false), "a");      // focus outside the dialog is pulled in
assert.equal(nextFocus(a, -1, true), "c");
assert.equal(nextFocus([], -1, false), "none");  // nothing focusable: stay put
assert.equal(nextFocus(["x"], 0, false), "x");   // a single stop keeps focus on itself
assert.equal(nextFocus(["x"], 0, true), "x");
console.log("modal focus ok");
