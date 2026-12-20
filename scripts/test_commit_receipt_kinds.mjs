// The save receipt counts doors and windows each by name and says plainly which conditions it updated rather than added
// (retest 2026-12-16: "estimate now 16 EA · 8 merged into existing scope items" mixed doors and windows, and "merged"
// read as nothing a person knows).
import fs from "node:fs";
import assert from "node:assert/strict";
import { countParts, updatedNote, committedKind } from "../frontend/src/lib/autosend.js";

const conditions = [{ id: "d1", trade: "doors" }, { id: "w1", trade: "windows" }, { id: "x", trade: "electrical" }];
const committed = [
  { finish_tag: "DR-A 3-0x6-8", cond_ids: ["d1"], count: 5, reconciled: true },
  { finish_tag: "DR-B 2-8x6-8", cond_ids: [], count: 3, reconciled: true },
  { finish_tag: "WN-SLIDER 4-0x3-0", cond_ids: ["w1"], count: 6, reconciled: true },
  { finish_tag: "WN 3040", cond_ids: [], count: 2, reconciled: false },
  { finish_tag: "E-1", cond_ids: ["x"], count: 4, reconciled: true },
  { finish_tag: "LVT", cond_ids: [], area_sf: 300, count: 0, reconciled: false },
];
assert.equal(committedKind(committed[0], conditions), "door");
assert.equal(committedKind(committed[3], conditions), "window", "a window by its tag");
assert.equal(committedKind(committed[4], conditions), "");
assert.deepEqual(countParts(committed, conditions), ["8 doors", "8 windows", "4 EA"], "doors, windows and the rest, never one 16 EA");
assert.deepEqual(countParts([{ finish_tag: "DR-A", count: 1 }]), ["1 door"]);
const note = updatedNote(committed, conditions);
assert.equal(note, "4 conditions were already in the estimate and were updated (2 for doors, 1 for windows, 1 other)", note);
assert(!/merged/.test(note), "no \"merged\"");
assert.equal(updatedNote([{ finish_tag: "LVT", reconciled: true }]), "1 condition was already in the estimate and was updated");
assert.equal(updatedNote([{ finish_tag: "LVT", reconciled: false }]), "", "nothing updated, nothing said");

const src = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert(!/merged into existing scope item/.test(src), "the canvas receipt no longer says \"merged into existing scope items\"");
assert(/countParts\(r\.committed, conditions/.test(src) && /updatedNote\(r\.committed, conditions\)/.test(src), "the receipt uses both");
console.log("commit receipt kinds: ok");
