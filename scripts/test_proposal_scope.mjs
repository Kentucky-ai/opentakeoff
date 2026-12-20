// lib/proposalScope.js: "Fill from the scope" names each finish by tag, product and rooms, and never adds the takeoff's
// UNASSIGNED FLOOR holding tag (proposal parity 2026-11-05). Fictional data.
import assert from "node:assert/strict";
import { fillFromText, scheduleNames, scopeLines, scopeText } from "../frontend/src/lib/proposalScope.js";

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
  "Sampleco Field Grey 12x24 tile: Lobby 101 and Corridor 102",
  "Demo Floors Oak Plank 7x48 luxury vinyl tile: Office 104",
  "4in rubber cove base, black",
]);
assert.equal(out.unassigned, 1);
assert.equal(scopeText({ finish_tag: "UNASSIGNED FLOOR" }, model), "");
// no schedule, no type: the tag's letters say what it is, never a bare code
assert.equal(scopeText({ finish_tag: "CPT-2" }, {}), "Carpet");
// live test #48 (fictional): "Fill from the scope" wrote "LVT lvt", "GWB WALL-1" and "GWB drywall" — tags and codes. A
// flooring code reads as words, a schedule row naming only a type code is no product, a trade condition is named by its
// item, and two conditions that read the same are added once.
const live = {
  finish_schedule: [{ tag: "GWB", description: "WALL-1" }],
  scope_items: [
    { id: "lvt", finish_tag: "LVT", flooring_type: "lvt" },
    { id: "gwb", finish_tag: "GWB" },
    { id: "w1", finish_tag: "WALL-1", trade: "drywall" },
    { id: "w2", finish_tag: "WALL-1", trade: "drywall" },
  ],
  estimate_lines: [
    { scope_item_ref: "lvt", item: "LVT", role: "finish" },
    { scope_item_ref: "gwb", item: "Gypsum board 5/8 in type X", role: "finish" },
    { scope_item_ref: "w1", item: "Wall framing, 3-5/8 in studs", role: "finish" },
    { scope_item_ref: "w1", item: "Framing labor", role: "labor" },
    { scope_item_ref: "w2", item: "Wall framing, 3-5/8 in studs", role: "finish" },
  ],
};
assert.deepEqual(scopeLines(live).lines, ["Luxury vinyl tile", "Gypsum board 5/8 in type X", "Wall framing, 3-5/8 in studs"]);
// a trade condition with no item line is left out: its trade's (work package's) name is never an inclusion (tester
// 2026-12-15: Fill from the scope printed "General" and "Doors" for unpriced conditions)
assert.equal(scopeText({ finish_tag: "D-1", trade: "doors_windows" }, {}), "");
// R8 (fictional): Inclusions printed "LVT Adhesive — not named in reviewed condition evidence" — the adhesive line, the
// takeoff's review note and the tag. One bullet names the finish: no note, no tag, never the adhesive.
const r8 = {
  scope_items: [{ id: "v", finish_tag: "VF2-WALL", flooring_type: "lvt" }],
  estimate_lines: [
    { scope_item_ref: "v", item: "Adhesive — not named in reviewed condition evidence", role: "adhesive" },
    { scope_item_ref: "v", item: "Sampleco Harbor plank 7x48 — not named in reviewed condition evidence", role: "finish" },
    { scope_item_ref: "v", item: "LVT install", role: "labor" },
  ],
};
assert.deepEqual(scopeLines(r8).lines, ["Sampleco Harbor plank 7x48"]);
// only supporting rows: the kind names it, never the adhesive
r8.estimate_lines = r8.estimate_lines.filter((l) => l.role !== "finish");
assert.deepEqual(scopeLines(r8).lines, ["Luxury vinyl tile"]);
// a drywall condition with no item line is left out, never "Drywall" or "WALL-1 drywall"
assert.equal(scopeText({ finish_tag: "WALL-1", trade: "drywall" }, {}), "");
// unpriced conditions (no estimate line priced, or none at all) are named by their main item like a priced one, from
// their estimate lines or their build-up; one nothing names is left out and listed, never its group's name
const unpriced = {
  scope_items: [
    { id: "g1", finish_tag: "GEN-1", trade: "general" },
    { id: "d1", finish_tag: "D-101", trade: "doors", buildup: [
      { item: "Door install", role: "labor" }, { item: "Hollow metal door 3070 18ga", role: "material" }] },
    { id: "d2", finish_tag: "D-102", trade: "doors" },
    { id: "d3", finish_tag: "D-103", trade: "doors", buildup: [{ item: "Alternate door", role: "material", alternate: "ALT-1" }] },
  ],
  estimate_lines: [{ scope_item_ref: "d2", item: "Wood door 3070 solid core", role: "finish", unit_price: null }],
};
const filled = scopeLines(unpriced);
assert.deepEqual(filled.lines, ["Hollow metal door 3070 18ga", "Wood door 3070 solid core"]);
assert.ok(!filled.lines.some((x) => /^(general|doors)$/i.test(x)), "never a group's name");
assert.deepEqual(filled.unnamed, ["GEN-1", "D-103"]);
// QA 2026-12-15 (fictional cottage): Fill from the scope listed the three flooring items only, no doors, windows or GWB
// (made from the schedules, priced or counted, but named by no item), and LVP read "luxury vinyl tile" where the finish
// legend prints LUXURY VINYL PLANK. The schedule's own words (the priced line's schedule_text) name each one.
const cottage = {
  scope_items: [
    { id: "dra", finish_tag: "DR-A 3-0x6-8", trade: "doors" },
    { id: "wn1", finish_tag: "WN-1", trade: "doors" },
    { id: "gwb", finish_tag: "GWB", trade: "drywall" },
    { id: "lvp", finish_tag: "LVP", flooring_type: "lvt", measure_by: [{ room: "Living" }] },
    { id: "lvp2", finish_tag: "LVP-2", flooring_type: "lvt" },
    { id: "cpt", finish_tag: "CPT", flooring_type: "carpet" },
  ],
  estimate_lines: [
    { scope_item_ref: "dra", item: "DR-A 3-0x6-8", role: "finish" }, { scope_item_ref: "wn1", item: "WN-1", role: "finish" },
    { scope_item_ref: "gwb", item: "GWB", role: "finish" }, { scope_item_ref: "lvp", item: "LVP", role: "finish" },
  ],
};
// (each priced: Fill from the scope lists what the price carries, retest 2026-12-16)
const priced = { lines: [
  { scope_item_ref: "dra", finish_tag: "DR-A 3-0x6-8", schedule_text: "Door · A · 3' - 0\" × 6' - 8\"", qty: 3, extended: 1350 },
  { scope_item_ref: "wn1", finish_tag: "WN-1", schedule_text: "Window · CASEMENT · 3' - 0\" × 4' - 0\"", qty: 1, extended: 600 },
  { scope_item_ref: "lvp", finish_tag: "LVP", schedule_text: "Finish legend · LUXURY VINYL PLANK", qty: 220, extended: 1100 },
  { scope_item_ref: "gwb", finish_tag: "GWB", qty: 900, extended: 2400 }, { scope_item_ref: "lvp2", finish_tag: "LVP-2", qty: 80, extended: 400 },
  { scope_item_ref: "cpt", finish_tag: "CPT", qty: 300, extended: 900 },
] };
assert.deepEqual(scheduleNames(priced), { dra: "Door · A · 3' - 0\" × 6' - 8\"", wn1: "Window · CASEMENT · 3' - 0\" × 4' - 0\"", lvp: "LUXURY VINYL PLANK" });
const cot = scopeLines(cottage, priced);
assert.deepEqual(cot.lines, ["Door · A · 3' - 0\" × 6' - 8\"", "Window · CASEMENT · 3' - 0\" × 4' - 0\"", "Gypsum board",
  "LUXURY VINYL PLANK: Living", "Luxury vinyl plank", "Carpet"], JSON.stringify(cot.lines));
assert.deepEqual(cot.unnamed, []);
assert.ok(!cot.lines.some((x) => /luxury vinyl tile/i.test(x)), "never the flooring type's guess over the legend or the tag");
// no legend words: the tag's letters, with or without a number, never the "lvt" code word's guess
assert.equal(scopeText({ finish_tag: "LVP", flooring_type: "lvt" }, {}), "Luxury vinyl plank");
assert.equal(scopeText({ finish_tag: "LVT-1", flooring_type: "lvt" }, {}), "Luxury vinyl tile");
// the inclusions field is filled with them (BidTab passes the priced estimate)
assert.equal(fillFromText("", cottage, priced).add.length, 6);
// Fill from the scope lists the priced scope, as its hint says ("Blank lists the priced scope") and the proposal's blank
// Inclusions do (proposal_export `carried`): retest 2026-12-16, unpriced conditions were listed
{
  const unpricedCpt = { lines: priced.lines.map((l) => (l.scope_item_ref === "cpt" ? { ...l, extended: null } : l.scope_item_ref === "gwb" ? { ...l, by_others: true } : l)) };
  const some = scopeLines(cottage, unpricedCpt).lines;
  assert.ok(!some.includes("Carpet"), "a condition with no dollar on its lines is not listed");
  assert.ok(!some.includes("Gypsum board"), "nor one carried only as work by others");
  assert.ok(some.includes("Luxury vinyl plank") && some.length === 4, JSON.stringify(some));
  assert.ok(!scopeLines(cottage, { lines: priced.lines.filter((l) => l.scope_item_ref !== "lvp2") }).lines.includes("Luxury vinyl plank"),
    "nor one with no line in the price at all");
}
// without the priced lines (an older client) the doors are left out as before, and listed
assert.deepEqual(scopeLines(cottage).unnamed, ["DR-A 3-0x6-8", "WN-1"]);
console.log("proposal scope ok");

// the real indexer's shape (QA 2026-12-15, still "Luxury vinyl tile"): the finish schedule row says only "LVT" (its
// material), the legend row LVP prints LUXURY VINYL PLANK; the condition has no schedule words of its own
{
  const { sameFinish, legendWords } = await import("../frontend/src/lib/proposalScope.js");
  assert.ok(sameFinish("LVT", "LVP") && sameFinish("LVT-1", "LVP-1") && !sameFinish("LVT-1", "LVP-2") && !sameFinish("LVT", "VCT"));
  assert.deepEqual(legendWords("LVT", { LVP: "LUXURY VINYL PLANK" }), { words: "LUXURY VINYL PLANK", others: [] });
  const indexed = (legend) => ({
    finish_schedule: [{ tag: "LVT", type: "resilient", description: "LVT", material: "LVT" }, ...legend],
    scope_items: [{ id: "s1", finish_tag: "LVT", flooring_type: "lvt", measure_by: [{ room: "Exam 104" }] }],
  });
  const m1 = indexed([{ tag: "LVP", description: "LUXURY VINYL PLANK" }]);
  assert.equal(scopeText(m1.scope_items[0], m1), "LUXURY VINYL PLANK: Exam 104");
  assert.deepEqual(fillFromText("", m1).add, ["LUXURY VINYL PLANK: Exam 104"]);
  // two plank finishes, neither plainly the LVT: the code word's "luxury vinyl tile" never contradicts them
  const m2 = indexed([{ tag: "LVP-1", description: "LUXURY VINYL PLANK" }, { tag: "LVP-2", description: "LUXURY VINYL PLANK HERRINGBONE" }]);
  assert.doesNotMatch(scopeText(m2.scope_items[0], m2), /tile/i);
  // the schedule's own words come first ("Luxury vinyl tile" printed on its row), and with no legend the code reads as before
  const m3 = { ...m1, finish_schedule: [{ tag: "LVT", description: "Luxury vinyl tile, 12x24" }, { tag: "LVP", description: "LUXURY VINYL PLANK" }] };
  assert.equal(scopeText(m3.scope_items[0], m3), "Luxury vinyl tile, 12x24: Exam 104");
  const m4 = indexed([]);
  assert.equal(scopeText(m4.scope_items[0], m4), "Luxury vinyl tile: Exam 104");
  console.log("proposal scope: legend words for the indexer's LVT ok");
}

// tester 2026-12-15 (the exported proposal): Fill from the scope wrote tags ("GWB"), the HVAC model's "(check)" marks and
// unsized ducts ("— Needs size") no price carried, and kept the lines for work left out as by others
{
  const { leftOut } = await import("../frontend/src/lib/proposalScope.js");
  const job = {
    scope_items: [
      { id: "g", finish_tag: "GWB", trade: "drywall" },
      { id: "c", finish_tag: "CT", flooring_type: "ceramic" },
      { id: "f", finish_tag: "Flex duct", trade: "mechanical" },
      { id: "n", finish_tag: "Supply duct — Needs size", trade: "mechanical" },
      { id: "x", finish_tag: "XQ-9" },
    ],
    estimate_lines: [
      { scope_item_ref: "g", item: "Gypsum board 5/8 in", role: "finish" },
      { scope_item_ref: "c", item: "Fictional ceramic tile", role: "finish" },
      { scope_item_ref: "f", item: "Flex duct (check)", role: "material" },
      { scope_item_ref: "n", item: "Supply duct", role: "material" },
    ],
  };
  const priced = { lines: [
    { scope_item_ref: "g", extended: null, by_others: true, left_out: true },
    { scope_item_ref: "c", extended: null, by_others: true, left_out: true },
    { scope_item_ref: "f", extended: 120 },
    { scope_item_ref: "n", extended: null },
  ] };
  assert.ok(leftOut(job.scope_items[0], priced) && leftOut(job.scope_items[3], priced) && !leftOut(job.scope_items[2], priced));
  const filled = fillFromText("Gypsum board 5/8 in\nOur own line", job, priced);
  assert.deepEqual(filled.list, ["Our own line", "Flex duct"]);
  assert.ok(!filled.list.some((x) => /GWB|\bCT\b|XQ-9|\(check\)|needs size/i.test(x)));
  assert.equal(scopeText(job.scope_items[4], job), "");           // nothing names it: left out, never its tag
  console.log("proposal scope: plain names, no left-out or unsized work ok");
}

{
  // retest 2026-12-16, item 3 (fictional): a CT condition of flooring type "ceramic" filled "Ceramic", no item a GC reads
  const job = { scope_items: [{ id: "ct", finish_tag: "CT", flooring_type: "ceramic" }, { id: "pt", finish_tag: "PT", flooring_type: "porcelain" }],
    estimate_lines: [{ scope_item_ref: "ct", item: "CT", role: "finish" }] };
  assert.deepEqual(scopeLines(job).lines, ["Ceramic tile", "Porcelain tile"]);
  console.log("proposal scope: a flooring type reads as its whole item ok");
}

{
  // retest 2026-12-16, item 5 (fictional): a trade condition named by its schedule's words never takes its trade's word
  // after them, as the server prints it (proposal_export scope_text)
  const m = { finish_schedule: [{ tag: "DR-A 3-0x6-8", type: "door", description: "Solid core wood door 3'-0 x 6'-8 flush" },
    { tag: "GWB-2", manufacturer: "Sampleco", product: "5/8 type X" }], scope_items: [] };
  assert.equal(scopeText({ id: "d", finish_tag: "DR-A 3-0x6-8", trade: "doors" }, m), "Solid core wood door 3'-0 x 6'-8 flush");
  assert.equal(scopeText({ id: "g", finish_tag: "GWB-2", trade: "drywall" }, m), "Sampleco 5/8 type X");
  console.log("proposal scope: a trade's word never follows its product ok");
}

{
  // retest 2026-12-16, item 9 (fictional): the scope named the carpet "Carpet tile" while the proposal's quantities named
  // its Library item "Carpet tile 24x24": one name per item, the item's, as the server prints it
  const job = { scope_items: [{ id: "c", finish_tag: "CPT", flooring_type: "carpet_tile" }, { id: "l", finish_tag: "LVT", flooring_type: "lvt" }],
    estimate_lines: [{ scope_item_ref: "c", item: "Carpet tile 24x24", role: "finish" }, { scope_item_ref: "l", item: "LVT", role: "finish" }] };
  assert.deepEqual(scopeLines(job).lines, ["Carpet tile 24x24", "Luxury vinyl tile"]);
  console.log("proposal scope: one name per item ok");
}
