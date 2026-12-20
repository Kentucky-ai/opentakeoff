// The toast after the estimate takes the canvas's changes (tester report W8 on 90d2dcfa9): D-1 and G-1 were deleted on
// the canvas, the Estimate sent the deletion, and the toast read "2 conditions brought into the estimate: D-1, G-1".
// A deleted condition leaves the estimate, and the toast says so; only conditions really brought in are named as such.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { sendToastText } from "../frontend/src/lib/dirty.js";

assert.equal(sendToastText([{ tag: "D-1", removed: true }, { tag: "G-1", removed: true }]),
  "D-1, G-1 were deleted on the canvas: their quantities leave the estimate.");
assert.equal(sendToastText([{ tag: "F-1" }]), "1 condition brought into the estimate: F-1. Review the changed lines.");
assert.equal(sendToastText([{ tag: "F-1" }, { tag: "D-1", removed: true }]),
  "1 condition brought into the estimate: F-1. Review the changed lines. D-1 was deleted on the canvas: its quantities leave the estimate.");
assert.equal(sendToastText([], ["P-1", "P-2"]), "2 conditions brought into the estimate: P-1, P-2. Review the changed lines.",
  "Bring in (forced) names the items it was given");

const src = readFileSync(new URL("../frontend/src/pages/ProjectDetail.jsx", import.meta.url), "utf8");
const send = src.slice(src.indexOf("const sendUnsent = async"), src.indexOf("// the Estimate never prices quantities"));
assert.match(send, /toast\.success\(sendToastText\(unsent, opts\?\.tags\)/, "the toast says what happened to each");
console.log("send toast words: ok");
