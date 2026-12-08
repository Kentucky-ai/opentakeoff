// Node tests for lib/proposalReview.js — listing a sheet's pending AI proposals for review in the chat, with flags
// taken from each proposal's own record. Run: node scripts/test_proposal_review.mjs — exits non-zero on any failure.
import { proposalFlags, proposalItems, proposalSummary, proposalGroups, requestProposals, keepChipTarget, keepAllTarget, docSheetLabel } from "../frontend/src/lib/proposalReview.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const J = (x) => JSON.stringify(x);

const conditions = [{ id: "c1", finish_tag: "CPT-1" }, { id: "c2", finish_tag: "RB-1" }, { id: "c3", finish_tag: "D" }];
const shapes = [
  { id: "a", sheet_id: "p.pdf", condition_id: "c1", origin: { reviewed: false, method: "mcp_agent_v1" }, computed: { area_sf: 120.5, perimeter_lf: 44 }, label: "101 Office" },
  { id: "b", sheet_id: "p.pdf", condition_id: "c1", origin: { reviewed: false, raster_traced: true }, computed: { area_sf: 80 } },
  { id: "c", sheet_id: "p.pdf", condition_id: "c2", measure_role: "linear", origin: { reviewed: false, trace: { confidence: 0.4 } }, computed: { perimeter_lf: 30, area_sf: 0 } },
  { id: "d", sheet_id: "p.pdf#2", condition_id: "c3", measure_role: "count", origin: { reviewed: false, sweep: { score: 0.9, accepted_from_withheld: true } } },
  { id: "e", sheet_id: "p.pdf", condition_id: "c1", origin: { reviewed: true }, computed: { area_sf: 999 } },
  { id: "f", sheet_id: "p.pdf", condition_id: "c1", computed: { area_sf: 5 } },
];

console.log("flags come from the proposal's own record");
ok(J(proposalFlags({ raster_traced: true, trace: { confidence: 0.2 } })) === J(["Traced from the image, not the drawing's lines", "Weak line trace"]), "raster + weak trace");
ok(proposalFlags({ trace: { confidence: 0.9 }, sweep: { score: 0.7 } }).length === 0, "strong matches raise nothing");

console.log("items");
const items = proposalItems(shapes, conditions, { sheetId: "p.pdf#1", labelOf: (s) => s.toUpperCase() });
ok(J(items.map((i) => i.id)) === J(["a", "b", "c"]), "only pending proposals on the sheet (page one either way)", J(items.map((i) => i.id)));
ok(items[0].qty === 120.5 && items[0].unit === "SF" && items[0].tag === "CPT-1" && items[0].band === "proposed" && items[0].sheet === "P.PDF", "area in SF, tag, band", J(items[0]));
ok(items[2].qty === 30 && items[2].unit === "LF" && items[2].band === "review", "a linear run in LF, flagged", J(items[2]));
const every = proposalItems(shapes, conditions);
ok(every.length === 4 && every[3].unit === "EA" && every[3].band === "review", "all sheets when none is named; a count is EA", J(every[3]));

console.log("summary");
const sum = proposalSummary(items);
ok(sum.total === 3 && sum.flagged === 2 && sum.unflagged === 1 && sum.byUnit.SF === 200.5 && sum.byUnit.LF === 30, "totals per unit and band", J(sum));

console.log("groups (audit #62: rows by condition, a subtotal per group, never units summed together)");
const groups = proposalGroups(every);
ok(J(groups.map((g) => [g.tag, g.items.length, g.unit, g.qty, g.flagged])) === J([["CPT-1", 2, "SF", 200.5, 1], ["RB-1", 1, "LF", 30, 1], ["D", 1, "EA", 1, 1]]), "one group per condition", J(groups));
ok(proposalGroups([{ condition_id: "x", tag: "X", qty: 5, unit: "SF", band: "proposed" }, { condition_id: "x", tag: "X", qty: 2, unit: "LF", band: "proposed" }])[0].mixed === true, "a group whose rows mix units says so instead of adding them");

console.log("no canvas open");
ok(requestProposals("p1", "list") === null, "outside a browser (or with no canvas mounted) the card falls back to opening the sheet");

console.log("keep chips run the canvas Keep (live 2026-11-05: 'Keep the TL3 shape' was refused by the model)");
const chipItems = [{ id: "s1", tag: "TL3", band: "review" }, { id: "s2", tag: "TL2", band: "proposed" },
  { id: "s3", tag: "D", band: "proposed" }, { id: "s4", tag: "D", band: "review" }];
ok(J(keepChipTarget("Keep the TL3 shape", chipItems)) === J({ ids: ["s1"], tag: "TL3", flaggedLeft: 0 }), "a named condition keeps its own, flagged included");
ok(J(keepChipTarget("Keep these 22 suggestions", chipItems).ids) === J(["s2", "s3"]), "an unnamed keep keeps the unflagged ones");
ok(keepChipTarget("Keep everything", chipItems).flaggedLeft === 2, "and says how many flagged stay");
ok(keepChipTarget("Don't keep TL3", chipItems) === null && keepChipTarget("Price TL2 at $4/SF", chipItems) === null, "other chips still go to the chat");
ok(keepChipTarget("Keep TL3-A", [{ id: "x", tag: "TL3", band: "proposed" }]).tag === "", "a tag inside another tag is not a match");

// "Keep the A610 faces" with no canvas open: the chip names a sheet, so exactly that sheet's suggestions (run D 2026-11-06)
const doc = { sheets: [{ sheet_id: "set.pdf#9", sheet_number: "A610" }, { sheet_id: "set.pdf#3", sheet_number: "A110" }],
  conditions: [{ id: "w1", finish_tag: "WT-1" }, { id: "w2", finish_tag: "WT-2" }],
  shapes: [{ id: "f1", sheet_id: "set.pdf#9", condition_id: "w1", origin: { reviewed: false }, computed: { area_sf: 80 } },
    { id: "f2", sheet_id: "set.pdf#9", condition_id: "w2", origin: { reviewed: false, raster_traced: true }, computed: { area_sf: 40 } },
    { id: "r1", sheet_id: "set.pdf#3", condition_id: "w1", origin: { reviewed: false }, computed: { perimeter_lf: 30 } }] };
const docItems = proposalItems(doc.shapes, doc.conditions, { labelOf: docSheetLabel(doc) });
ok(J(keepChipTarget("Keep the A610 faces", docItems).ids) === J(["f1", "f2"]), "a named sheet keeps that sheet's suggestions, flagged included");
ok(J(keepChipTarget("Keep WT-1 on A610", docItems).ids) === J(["f1"]), "a sheet and a tag narrow together");
ok(keepChipTarget("Keep the A6100 faces", docItems).ids.length === 2, "a sheet inside another number is not a match");

console.log("keep all (Estimate tab, run result card)");
ok(J(keepAllTarget(every)) === J({ ids: ["a"], tag: "", flaggedLeft: 3 }), "every unflagged suggestion; flagged ones stay", J(keepAllTarget(every)));
ok(J(keepAllTarget(every, ["p.pdf#1"]).ids) === J(["a"]) && keepAllTarget(every, ["p.pdf"]).flaggedLeft === 2, "only the named sheets (page one either way)");
ok(keepAllTarget(every, ["p.pdf#2"]).ids.length === 0 && keepAllTarget(every, ["p.pdf#2"]).flaggedLeft === 1, "a sheet of flagged ones only keeps nothing");
ok(keepAllTarget([], ["p.pdf"]).ids.length === 0, "nothing to keep");

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall proposal review checks passed");
