// A condition measured on the canvas whose condition prices nothing yet reads as what it is — measured, waiting on how
// to price it — not "Needs quantity" (trade check 2026-11-21: a measured 194.67 SF accent wall read "Needs quantity").
import assert from "node:assert/strict";
import { lineStatus } from "../frontend/src/lib/estimateGrid.js";
const measured = { needs_qty: true, qty: null, quantity_path: { rationale: "P-2: measured, but it has no build-up — build it from the documents on the canvas. Apply an assembly or type its build-up." } };
assert.equal(lineStatus(measured).label, "Measured — choose Price with on the canvas");
assert.equal(lineStatus(measured).tone, "warn");
const unmeasured = { needs_qty: true, qty: null, quantity_path: { rationale: "P-2: no takeoff yet — take it to the canvas." } };
assert.equal(lineStatus(unmeasured).label, "Needs quantity");
console.log("measured condition without a build-up: ok");
const { estimateRowIssue } = await import("../frontend/src/lib/estimatingWorkspace.js");
assert.equal(estimateRowIssue(measured), "Measured — needs a price");
assert.equal(estimateRowIssue(unmeasured), "Needs quantity");
console.log("estimating workspace wording: ok");
