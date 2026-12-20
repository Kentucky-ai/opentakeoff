// Esc on a project page's drawer (the Proposal over the canvas) did nothing while focus was in one of its fields (W23):
// the drawer's Esc skipped every input. A field that uses Esc itself (reverting a draft) still has it (it prevents the
// default); otherwise Esc leaves the field first (its blur saves what was typed) and then closes the drawer.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { sheetEscape } from "../frontend/src/lib/projectNav.js";

assert.equal(sheetEscape({ key: "Escape" }), "close");
assert.equal(sheetEscape({ key: "Escape", inField: true }), "leave-field-and-close", "W23: from a field too");
assert.equal(sheetEscape({ key: "Escape", inField: true, defaultPrevented: true }), null, "a field's own Esc wins");
assert.equal(sheetEscape({ key: "Escape", otherOpen: true }), null, "a drawer, menu or dialog over it closes first");
assert.equal(sheetEscape({ key: "Enter", inField: true }), null);

const src = readFileSync(new URL("../frontend/src/pages/ProjectDetail.jsx", import.meta.url), "utf8");
assert.match(src, /const what = sheetEscape\(\{ key: e\.key, defaultPrevented: e\.defaultPrevented, otherOpen: !!document\.querySelector\(/);
assert.match(src, /if \(what === "leave-field-and-close"\) e\.target\.blur\(\);/);
console.log("sheet Esc from a field: ok");
