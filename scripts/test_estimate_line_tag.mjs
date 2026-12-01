// An estimate line shows its condition's whole tag: "EP-1 L1" … "EP-1 L4" must not all read "EP-1" (trade check
// 2026-11-21: four shower-layout conditions showed as four identical lines).
import assert from "node:assert/strict";
import { lineTagLabel } from "../frontend/src/lib/estimateView.js";
assert.equal(lineTagLabel({ finish_tag: "EP-1 L1", item: "Waterborne epoxy" }), "EP-1 L1");
assert.notEqual(lineTagLabel({ finish_tag: "EP-1 L1", item: "x" }), lineTagLabel({ finish_tag: "EP-1 L2", item: "x" }));
assert.equal(lineTagLabel({ finish_tag: "PT-2", item: "Paint" }), "PT-2");
assert.equal(lineTagLabel({ finish_tag: "Sundries", item: "Sundries" }), null, "a tag that is the item's own name adds nothing");
assert.equal(lineTagLabel({ item: "Labor" }), null);
console.log("estimate line tag: ok");
