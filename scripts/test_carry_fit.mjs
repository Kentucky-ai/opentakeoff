// node scripts/test_carry_fit.mjs — carrying takeoff across revisions, as the UI says it (research plan 0.4, 0.5, 1.8,
// 2.5, 2.6, 2.8; B04, B11, B15, B20, B30, B31, B40). The server half is backend/tests/test_revision_carry.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { carriedScaleOnly, carriedScaleWaiting, carrySummary, fitLabel, fitQuantity, fitTone, keepLabel, nameSheetsIn, numbered, shapeQty, withoutNumber } from "../frontend/src/lib/carryFit.js";
import { tileHeadline, tileQuantities } from "../frontend/src/lib/addendumReport.js";
import { countedShapes, diffTakeoffs } from "../frontend/src/lib/revisions.js";
import { carriedLabel, overlapRow, warningFor } from "../frontend/src/lib/quantityQa.js";
import { ledgerCsv, possibleNewText, reconMark, STATUS_LABEL } from "../frontend/src/lib/revisionLedger.js";
import { revisionReviewItems } from "../frontend/src/lib/revisionView.js";

let n = 0;
const sug = (computed, refit, extra = {}) => ({ id: "s1", sheet_id: "add1.pdf#2", condition_id: "flr", measure_role: "floor_area", computed,
  origin: { reviewed: false, proposal_id: "revision-check", flagged_for_revision: true, replaces_shape_id: "r104",
    carried: { from_sheet: "bid.pdf#3", to_sheet: "add1.pdf#2", before: { qty: 320, unit: "SF" } }, refit, ...extra } });

// ── fit states and the "Keep 416 SF (was 320)" line (2.6, B04) ──
const refit = sug({ area_sf: 416.0009 }, { state: "refit", before: { qty: 320, unit: "SF" } });
assert.equal(fitQuantity(refit), "416 SF (was 320)"); n++;
assert.equal(keepLabel(refit), "Keep 416 SF (was 320)"); n++;
assert.equal(fitLabel("refit"), "re-fitted to the new walls"); n++;
assert.equal(fitTone("refit"), "ok"); assert.equal(fitTone("uncertain"), "warn"); assert.equal(fitTone("new"), "new"); n++;
// an old outline never reads "320 → 320": it says re-measure (B40)
const lost = sug(undefined, { state: "lost", before: { qty: 320, unit: "SF" } });
assert.equal(fitQuantity(lost), "320 SF (old outline) → ? (re-measure)"); n++;
assert.equal(fitQuantity(sug(undefined, { state: "remeasure", before: { qty: 320, unit: "SF" } })), "320 SF (old outline) → ? (re-measure)"); n++;
assert.equal(fitQuantity(sug({ area_sf: 270 }, { state: "new" })), "270 SF new"); n++;
assert.equal(fitQuantity(sug({ count: 1 }, { state: "removed", before: { qty: 1, unit: "EA" } }, {})).startsWith("1"), true); n++;
assert.equal(fitQuantity(sug({ area_sf: 320.2 }, { state: "moved", before: { qty: 320, unit: "SF" } })), "320 SF"); n++;
// the Slip-sheet names sheets by number once, never by key (verify-a, H01/H02 replay)
assert.equal(numbered("A2.1 addendum_01 p.2", "A2.1"), "A2.1 addendum_01 p.2"); n++;
assert.equal(numbered("addendum_02 p.2", "A2.1"), "A2.1 addendum_02 p.2"); n++;
assert.equal(numbered("addendum_02 p.1", null), "addendum_02 p.1"); n++;
assert.equal(withoutNumber("A2.1 clinic_bid_set p.3", "A2.1"), "clinic_bid_set p.3"); n++;
assert.equal(withoutNumber("A2.1 · clinic_bid_set p.3", "A2.1"), "clinic_bid_set p.3"); n++;
assert.equal(nameSheetsIn("scale carried from bid.pdf#3 by Local estimator: its linework lies on bid.pdf#3's at the same size; bid.pdf too",
  ["bid.pdf", "bid.pdf#3"], (k) => (k === "bid.pdf" ? "A0.1 bid p.1" : "A2.1 bid p.3")),
  "scale carried from A2.1 bid p.3 by Local estimator: its linework lies on A2.1 bid p.3's at the same size; A0.1 bid p.1 too"); n++;
assert.equal(nameSheetsIn("bid.pdf#31", ["bid.pdf#3"], () => "X"), "bid.pdf#31"); n++;
// a carry's scale brings no "Scale changed" warning; confirming it (another method) still reports (H01-11, H03-B05)
const sig = (upp, origin) => JSON.stringify([upp, origin, undefined]);
assert.equal(carriedScaleOnly(new Set(["a.pdf#2"]), { "a.pdf#2": sig(undefined, undefined) }, { "a.pdf#2": sig(1 / 18, { method: "slip_sheet", confirmed: true }) }), true); n++;
assert.equal(carriedScaleOnly(new Set(["a.pdf#2"]), {}, { "a.pdf#2": sig(1 / 18, { method: "confirm_agent_scale", confirmed: true }) }), false); n++;
assert.equal(carriedScaleOnly(new Set(["a.pdf#2", "b.pdf"]), {}, { "a.pdf#2": sig(1 / 18, { method: "slip_sheet" }), "b.pdf": sig(1 / 48, { method: "standard_select" }) }), false); n++;
assert.equal(carriedScaleOnly(new Set(), {}, {}), false); n++;
// the automatic send waits for a carried scale nobody confirmed (the estimate refuses it), not for counts or suggestions
const origins = { "rev.pdf": { method: "slip_sheet", confirmed: false }, "bid.pdf": { confirmed: true } };
assert.equal(carriedScaleWaiting([{ sheet_id: "rev.pdf", measure_role: "floor_area", origin: { reviewed: true } }], origins), "rev.pdf"); n++;
assert.equal(carriedScaleWaiting([{ sheet_id: "rev.pdf", measure_role: "count" }, { sheet_id: "rev.pdf", measure_role: "floor_area", origin: { reviewed: false } }], origins), ""); n++;
assert.equal(carriedScaleWaiting([{ sheet_id: "rev.pdf#1", measure_role: "linear" }], origins), "rev.pdf"); n++;
assert.equal(carriedScaleWaiting([{ sheet_id: "rev.pdf", measure_role: "floor_area" }], { "rev.pdf": { method: "slip_sheet", confirmed: true } }), ""); n++;
assert.equal(carriedScaleWaiting([{ sheet_id: "x.pdf", measure_role: "floor_area" }], { "x.pdf": { actor: "agent", confirmed: false } }), ""); n++;
// a wall run is drawn in LF and priced in SF (height 9): never "16 LF (was 144)" (verify-a, H01 replay)
const wall = (computed, refit) => ({ ...sug(computed, refit), measure_role: "linear" });
assert.equal(fitQuantity(wall({ length_lf: 16 }, { state: "refit", before: { qty: 144, unit: "SF" }, before_measure: { qty: 16, unit: "LF" } })), "16 LF"); n++;
assert.equal(fitQuantity(wall({ length_lf: 22 }, { state: "refit", before: { qty: 144, unit: "SF" }, before_measure: { qty: 16, unit: "LF" } })), "22 LF (was 16)"); n++;
assert.equal(fitQuantity(wall({ length_lf: 16 }, { state: "refit", before: { qty: 144, unit: "SF" } })), "16 LF (was 144 SF)"); n++;
assert.equal(fitQuantity(wall({ length_lf: 16 }, { state: "lost", before: { qty: 144, unit: "SF" } })), "144 SF (old outline) → ? (re-measure)"); n++;
assert.deepEqual(shapeQty({ measure_role: "linear", computed: { perimeter_lf: 84 } }), { qty: 84, unit: "LF" }); n++;
// verify-b H05: the proposal is read in the priced unit of its "before" (fit.after from the server), never a run's LF
// beside its wall SF or a slab's SF beside its CY
const run9 = { ...sug({ perimeter_lf: 16 }, { state: "refit", before: { qty: 144, unit: "SF" }, after: { qty: 144, unit: "SF" } }), measure_role: "linear" };
assert.equal(fitQuantity(run9), "144 SF"); n++;
const slab = sug({ area_sf: 640 }, { state: "moved", before: { qty: 11.8518, unit: "CY" }, after: { qty: 11.8518, unit: "CY" } });
assert.equal(fitQuantity(slab), "11.85 CY"); n++;
assert.equal(fitQuantity(sug({ area_sf: 416 }, { state: "refit", before: { qty: 11.8518, unit: "CY" }, after: { qty: 7.7037, unit: "CY" } })), "7.7 CY (was 11.85)"); n++;
// a carry with no fit.after and no drawn quantity: the earlier unit is said ("16 LF (was 144 SF)", verify-a's rule below)
assert.equal(fitQuantity(sug(undefined, { state: "lost", before: { qty: 11.8518, unit: "CY" } })), "11.85 CY (old outline) → ? (re-measure)"); n++;
assert.equal(carrySummary({ moved: 4, fit: { refit: 2, new: 1, uncertain: 1 }, possible_new: 6, rebased: 2 }),
  "4 moved unchanged · 2 re-fitted · 1 new room · 1 to check · 6 possible new items · 2 waiting suggestions moved to the newest sheet"); n++;
assert.equal(carrySummary({ moved: 0, fit: {} }), ""); n++;

// ── Check after revision rows carry the fit (2.5) ──
const rows = revisionReviewItems([refit, { ...refit, id: "s2", origin: { ...refit.origin, refit: { state: "uncertain", why: "an edge is on no linework" } } }],
  [{ id: "flr", name: "FLR-1" }], { sheetId: "add1.pdf#2" });
assert.equal(rows.length, 2); n++;
const r1 = rows.find((r) => r.id === "s1");
assert.equal(r1.fit, "refit"); assert.equal(r1.qtyLine, "416 SF (was 320)"); assert.equal(r1.fitTone, "ok"); n++;
assert.equal(rows.find((r) => r.id === "s2").fitWhy, "an edge is on no linework"); n++;

// ── 0.5 / B11: the Revisions compare ignores suggestions nobody kept ──
const conds = [{ id: "flr", finish_tag: "FLR-1", multiplier: 1 }];
const room = { id: "r104", sheet_id: "bid.pdf#3", condition_id: "flr", measure_role: "floor_area", computed: { area_sf: 320 } };
const before = { conditions: conds, shapes: [room] };
const after = { conditions: conds, shapes: [room, sug({ area_sf: 416 }, { state: "refit" })] };
assert.equal(countedShapes(after.shapes).length, 1); n++;
const d = diffTakeoffs(before, after);
assert.equal(d.changed, 0, "a carry with nothing kept is no change"); n++;
assert.ok(d.conditions.every((c) => c.status === "unchanged")); n++;

// ── 0.4 / B20: carried suggestions are not AI drafts nor double counts ──
const ref = { tag: "FLR-1", sheet_label: "A2.1", revision_check: true, carried_from: "bid.pdf#3", ai: false };
assert.equal(carriedLabel(ref), "Carried from bid#3 · check after revision"); n++;
const row = overlapRow({ older: { ...ref, revision_check: false }, newer: ref, quantity: 96, unit: "SF" }, null);
assert.ok(!row.people.includes("AI draft") && row.people.includes("Carried from")); n++;
assert.equal(warningFor([{ status: "pending", newer: { shape_id: "x" }, quantity: 5, unit: "SF" }], ["x"]), null, "a pending pair warns of nothing"); n++;
const layer = readFileSync(new URL("../frontend/src/components/CanvasQualityLayer.jsx", import.meta.url), "utf8");
assert.match(layer, /!p\.newer\.revision_check && !p\.older\.revision_check/, "no Trim the newer for a carried suggestion"); n++;

// ── the ledger: per condition, possible new items, no false check mark (B15, B31) ──
assert.equal(possibleNewText([{ condition: "FIX-A", n: 4 }, { condition: "FIX-B", n: 2 }]), "6 possible new items (FIX-A 4, FIX-B 2) — not counted yet"); n++;
assert.equal(possibleNewText([]), ""); n++;
assert.equal(reconMark({ reconciles: true, possible_new: 4 }).mark, "⚠"); n++;
assert.equal(reconMark({ reconciles: true }).mark, "✓"); n++;
assert.equal(STATUS_LABEL().possible_new, "possible new items"); n++;
const csv = ledgerCsv({ base: "a", incoming: "b", entries: [], reconciliation: [
  { condition: "ROOF-1", unit: "SF", before: 5366.56, after: 5366.56, delta: 0, attributed: 0, unattributed: 0, reconciles: true, exposure: 0 },
  { condition: "VCT-1", unit: "SF", before: 640, after: 640, delta: 0, attributed: 0, unattributed: 0, reconciles: true, exposure: 0 },
  { condition: "FIX-A", unit: "EA", before: 32, after: 32, delta: 0, attributed: 0, unattributed: 0, reconciles: true, exposure: 0, possible_new: 4 }] });
assert.match(csv, /ROOF-1,SF,5366\.56/); assert.match(csv, /VCT-1,SF,640/); n++;
assert.match(csv, /FIX-A,EA,32,32,0,0,0,no,0,4/, "a count missing new items does not reconcile"); n++;

// ── 2.8 report tiles ──
assert.equal(tileHeadline({ changes: 3, outside_cloud: 1, takeoffs: 2, possible_new: 6 }), "3 changes · 1 outside any cloud · 2 takeoffs touched · 6 possible new items"); n++;
assert.equal(tileHeadline({ changes: 0 }), "no change found"); n++;
assert.equal(tileQuantities({ quantities: [{ condition: "FLR-1", unit: "SF", delta: 96 }, { condition: "FLR-1", unit: "SF", delta: -96.004 }] }), "FLR-1 +96 SF · FLR-1 −96 SF"); n++;

// ── 1.8 / B30: a carry is one canvas history step; the dialog can undo it ──
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(canvas, /e\.family === "carry"/); assert.match(canvas, /api\.slipSheetUndo\(id, e\.carryId\)/); n++;
assert.match(canvas, /"otp:carry-applied"/); n++;
const dlg = readFileSync(new URL("../frontend/src/components/SlipSheetDialog.jsx", import.meta.url), "utf8");
assert.match(dlg, /otp:carry-applied/); assert.match(dlg, /tx\("Undo carry"\)/); n++;

// ── i18n: the new words are in the catalogue ──
const en = JSON.parse(readFileSync(new URL("../frontend/src/locales/en.json", import.meta.url), "utf8"));
for (const k of ["re-fitted to the new walls", "Undo carry", "What changed, sheet by sheet", "Carried from {{from}} · check after revision",
  "{{qty}} {{unit}} (was {{before}})", "possible new items"]) {
  assert.ok(k in en, `${k} in en.json`); n++;
}
console.log(`carry fit: ${n} checks passed`);
