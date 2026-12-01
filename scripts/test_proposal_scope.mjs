// lib/proposalScope.js: "Fill from the scope" names each finish by tag, product and rooms, and never adds the takeoff's
// UNASSIGNED FLOOR holding tag (proposal parity 2026-11-05). Fictional data.
import assert from "node:assert/strict";
import { scopeLines, scopeText } from "../frontend/src/lib/proposalScope.js";

const model = {
  finish_schedule: [
    { tag: "TL1", type: "tile", manufacturer: "Sampleco", product: "Field Grey", size: "12x24", location: "Lobby, corridors" },
    { tag: "RB1", type: "base", description: "4in rubber cove base, black" },
  ],
  products: [{ id: "p1", manufacturer: "Demo Floors", name: "Oak Plank 7x48" }],
  rooms: [{ id: "r1", name: "Office", number: "104" }],
  scope_items: [
    { finish_tag: "TL1", flooring_type: "unknown", measure_by: [{ room: "Lobby 101" }, { room: "Corridor 102" }, { room: "Unassigned" }] },
    { finish_tag: "LVT1", product_ref: "p1", room_ids: ["r1"] },
    { finish_tag: "UNASSIGNED FLOOR" },
    { finish_tag: "RB1", flooring_type: "base" },
    { finish_tag: "CPT9", excluded: true },
  ],
};
const out = scopeLines(model);
assert.deepEqual(out.lines, [
  "TL1 Sampleco Field Grey 12x24 tile: Lobby 101 and Corridor 102",
  "LVT1 Demo Floors Oak Plank 7x48 luxury vinyl tile: Office 104",
  "RB1 4in rubber cove base, black",
]);
assert.equal(out.unassigned, 1);
assert.equal(scopeText({ finish_tag: "UNASSIGNED FLOOR" }, model), "");
// no schedule, no type: the tag's letters say what it is, never a bare code
assert.equal(scopeText({ finish_tag: "CPT-2" }, {}), "CPT-2 carpet");
console.log("proposal scope ok");
