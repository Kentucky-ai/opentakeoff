// The HVAC card's readers (frontend/src/lib/hvacResult.js): a failed download is said in words, never as the route's
// JSON body (live 2026-12-14: `{"detail":"the PDF output is not available for this HVAC job"}` shown as it came), and a
// download the server says it cannot make is not offered.
import assert from "node:assert/strict";
import * as H from "../frontend/src/lib/hvacResult.js";

// B18 — download errors and offered outputs
assert.equal(H.responseErrorText(404, '{"detail":"the PDF output is not available for this HVAC job"}'),
  "The PDF output is not available for this HVAC job");
assert.equal(H.responseErrorText(402, '{"detail":{"code":"paid_feature_locked","message":"Add a card to run this model"}}'),
  "Add a card to run this model");
assert.doesNotMatch(H.responseErrorText(500, '{"detail":{}}'), /[{}]/);
assert.doesNotMatch(H.responseErrorText(502, "<html><body>Bad gateway</body></html>"), /</);
assert.equal(H.responseErrorText(503, "", "fallback words"), "fallback words");
assert.equal(H.outputOffered({ outputs: { csv: true, pdf: false } }, "pdf"), false);
assert.equal(H.outputOffered({ outputs: { csv: true, pdf: false } }, "csv"), true);
assert.equal(H.outputOffered({ state: "done" }, "pdf"), true, "an answer without outputs offers both");

console.log("hvac result ok");

// B19 — a finished answer without totals is read again, one with them is shown as it is
assert.equal(H.needsTotals({ state: "done", job_id: "hv_1", progress_pct: 100 }), true);
assert.equal(H.needsTotals({ state: "done", object_count: 12, duct_lf: 468.1 }), false);
assert.equal(H.needsTotals({ state: "running" }), false);
console.log("hvac totals ok");

// B20a — Add to sheet reflects the added state and a finished sheet can be run again (the card's own source)
import fs from "node:fs";
const panel = fs.readFileSync(new URL("../frontend/src/components/HvacModelPanel.jsx", import.meta.url), "utf8");
assert.match(panel, /disabled=\{adding \|\| \(checkScale && !countsOnly\) \|\| \(!!status\?\.added && !addHeld\)\}/, "Add to sheet is not clickable once the job is on the sheet (unless runs it held can be added)");
assert.match(panel, /adding \? tx\("Adding to the sheet…"\) : addLabel\(status, scaleConfirmed\)/, "the button says it was added (lib/hvacResult.addLabel)");
assert.match(panel, /if \(res\?\.added\) hm\.markAdded\(/, "a successful add marks the card added at once");
assert.match(panel, /\{done && \([\s\S]{0,200}data-testid="hvac-run-again"/, "a finished sheet offers Run again");
console.log("hvac add state ok");

// B20c — objects the model found that did not land are counted with why; repeats of a second pass are not a problem
assert.equal(H.notAddedText({ not_added: {} }), "");
assert.equal(H.notAddedText({ not_added: { "already on the sheet": 12 } }), "");
assert.equal(H.notAddedText({ not_added: { "the model sent no line to draw it": 1 } }), "1 item was not added: 1 the model sent no line to draw it.");
assert.equal(H.notAddedText({ not_added: { "its line has no length": 1, "the model sent no line to draw it": 2, "already on the sheet": 3 } }),
  "3 items were not added: 2 the model sent no line to draw it; 1 its line has no length.");
assert.match(panel, /const missing = notAddedText\(res\)/, "the Add to sheet toast says what was not added");
console.log("hvac not added ok");

// B20b — a run the HVAC model measured along a drawn curve keeps the model's length through every recompute
const { computeShapeMetrics, runLengthFactor } = await import("../frontend/src/lib/shapeMetrics.js");
const flex = { measure_role: "linear", verts_norm: [[0.1, 0.1], [0.1, 0.2]], origin: { hvac: { length_factor: 2.1 } } };
const chord = computeShapeMetrics({ ...flex, origin: {} }, { w: 1000, h: 1000 }, 0.05, {});
const along = computeShapeMetrics(flex, { w: 1000, h: 1000 }, 0.05, {});
assert.equal(chord.perimeter_lf, 5);
assert.equal(along.perimeter_lf, 10.5);
assert.equal(along.plan_lf, 5);
assert.equal(runLengthFactor({ origin: { hvac: { length_factor: 9 } } }), 1, "an implausible factor is ignored");
assert.equal(runLengthFactor({ origin: { hvac: {} } }), 1);
assert.deepEqual(Object.keys(chord).sort(), ["area_sf", "perimeter_lf"], "a run without one measures as before, byte for byte");
console.log("hvac flex length ok");

// Final-walk QA (M-106) — runs an add held for the sheet's unconfirmed scale are offered again once it is confirmed
const heldStatus = { state: "done", added: true, held_count: 105, held_ready: false };
assert.equal(H.heldReady(heldStatus, false), false, "still unconfirmed: nothing to add");
assert.equal(H.addLabel(heldStatus, false), "Added to sheet");
assert.match(H.heldNote(heldStatus, false), /105 runs wait for this sheet's scale to be confirmed/);
assert.equal(H.heldReady({ ...heldStatus, held_ready: true }, false), true, "the server says the scale is confirmed");
assert.equal(H.heldReady(heldStatus, true), true, "the canvas has it confirmed before the server read it");
assert.equal(H.addLabel({ ...heldStatus, held_ready: true }), "Add 105 duct runs");
assert.equal(H.addLabel({ ...heldStatus, held_ready: true, held_count: 1 }), "Add 1 duct run");
assert.equal(H.addLabel({ ...heldStatus, held_ready: true, held_pipe: true }), "Add 105 duct and pipe runs");
assert.equal(H.heldNote({ ...heldStatus, held_ready: true }), "", "no waiting note once they can be added");
const rerun = { ...heldStatus, held_rerun: true };
assert.equal(H.heldReady(rerun, true), false, "a scale changed since the run is not added at the old scale");
assert.match(H.heldNote(rerun, true), /Run the sheet again/);
assert.equal(H.addLabel({ state: "done", added: false }), "Add to sheet");
assert.equal(H.addLabel({ state: "done", added: true, held_count: 0 }, true), "Added to sheet");
assert.match(panel, /markAdded\(hm\.status\?\.job_id, Number\(res\.held_count\) \|\| 0\)/, "an add that lands the held runs clears them");
console.log("hvac held runs ok");

// B22 — a locked run shows only the lock (bug 2026-12-15: "Ready to find ductwork on this sheet" sat above the add-a-card
// message): the card's state choice, and a refusal for money in any status reaches it as the lock (backend
// hvac_model._raise: PAID_CODES), never as a looked-up sheet "ready to run" with the refusal's words under it
import { modelLockOf } from "../frontend/src/lib/modelLock.js";
import { checkFailed } from "../frontend/src/lib/modelCheck.js";
const ready = { state: "not_started", sheet_id: "a.pdf", scale_set: true };
const cardLock = { code: "paid_feature_locked", feature: "hosted_models", reason: "payment_required", message: "Add a card first to run this model." };
assert.equal(H.hvacCardState({ locked: cardLock, status: ready }), "locked", "a lock wins over the ready sheet it was refused on");
assert.equal(H.hvacCardState({ locked: cardLock, status: null, error: "" }), "locked");
assert.equal(H.hvacCardState({ locked: cardLock, status: { state: "done" }, error: "boom" }), "locked", "only the lock, whatever else is known");
assert.equal(H.hvacCardState({ locked: null, status: ready }), "status");
assert.equal(H.hvacCardState({ locked: null, status: null, error: "Could not reach the HVAC model" }), "status");
assert.equal(H.hvacCardState({}), "checking");
// what the server now answers for the refusal (402 paid_feature_locked) is read as the lock, on a run and on a look
const refused = Object.assign(new Error("Add a card first to run this model."), { status: 402, detail: cardLock, paidFeature: cardLock });
assert.equal(modelLockOf(refused)?.reason, "payment_required");
assert.equal(H.hvacCardState({ locked: modelLockOf(refused), status: ready }), "locked");
// the old answer (a 409 with only words) was no lock: a look turned it into the ready line with those words under it
const old = Object.assign(new Error("Add a card first to run this model."), { status: 409, detail: "Add a card first to run this model." });
assert.equal(modelLockOf(old), null);
assert.equal(checkFailed(old, "").state, "not_started", "why the card read \"Ready to find ductwork\" above the card words");
// the card renders from the state choice: the lock returns alone, the status block only for "status"
assert.match(panel, /if \(hvacCardState\(hm\) === 'locked'\) return <PaidFeatureLocked/);
assert.match(panel, /\{hvacCardState\(hm\) === 'status' \? \(/);
console.log("hvac locked card ok");

// Live test 2026-12-15 (item 10a) — the card's duct length says how much is flex: "416 ft" against 450 LF on the estimate
assert.equal(H.ductText({ duct_lf: 416.2, flex_lf: 34 }), "416 ft rigid + 34 ft flex duct");
assert.equal(H.ductText({ duct_lf: 416.2, flex_lf: 0 }), "416 ft of duct");
assert.equal(H.ductText({ duct_lf: 416.2, flex_lf: 33.69 }), "416 ft rigid + 33.69 ft flex duct", "the flex as the Flex duct condition shows it");
assert.equal(H.ductText({ duct_lf: 416.2 }), "416 ft of duct", "an answer with no flex reads as before");
assert.match(panel, /\{ductText\(status\)\}/, "the card's summary line uses it");
console.log("hvac flex on the card ok");

// Live test 2026-12-15 (item 10b) — the card and the Add to sheet toast count the same rows in the same words
const byKind = { runs: 150, grilles: 40, equipment: 8, fittings: 25, accessories: 5, total: 228 };
assert.equal(H.kindsText(byKind), "150 duct and pipe runs · 40 grilles, registers and diffusers · 8 pieces of equipment · 25 fittings · 5 dampers, valves and risers");
assert.equal(H.kindsText({ runs: 1, grilles: 0 }), "1 duct or pipe run", "a kind with none is left out");
assert.equal(H.addedText({ proposed_count: 228, review_count: 0, by_kind: byKind }),
  `Added 228 suggested items to the sheet: ${H.kindsText(byKind)}. Review and Keep them.`);
assert.equal(H.addedText({ proposed_count: 3, review_count: 1 }), "Added 3 suggested items to the sheet. 1 are marked to check — review and Keep them.");
assert.match(panel, /kindsText\(status\.items_by_kind\)/, "the card counts what the add will place");
assert.match(panel, /const added = addedText\(res\)/, "the toast counts what it placed, the same way");
console.log("hvac card and toast counts ok");

// Live test 2026-12-15 (item 10c) — the toast says the add's own totals, takeoffs and conditions
assert.equal(H.addedText({ proposed_count: 228, review_count: 0, conditions_count: 21, new_conditions_count: 21 }),
  "Added 228 suggested items to the sheet. Under 21 conditions (21 new). Review and Keep them.");
assert.equal(H.addedText({ proposed_count: 2, conditions_count: 1, new_conditions_count: 0 }),
  "Added 2 suggested items to the sheet. Under 1 condition (0 new). Review and Keep them.");
console.log("hvac add totals ok");

// Live test 2026-12-15 (item 10e) — Run again that changes nothing says why
assert.match(H.rerunNote({ state: "done", job_id: "hv_1", reused: true }, "hv_1"), /already run at this scale/);
assert.match(H.rerunNote({ state: "done", job_id: "hv_1" }, "hv_1"), /not charged again/, "the same job back is a reuse too");
assert.equal(H.rerunNote({ state: "done", job_id: "hv_2" }, "hv_1"), "", "a new run's results are news of their own");
assert.equal(H.rerunNote({ state: "running", job_id: "hv_2" }, "hv_1"), "", "a running card shows it is running");
assert.match(panel, /if \(submit\) setRerun\(rerunNote\(result, priorJob\)\)/);
assert.match(panel, /data-testid="hvac-rerun-note"/);
console.log("hvac run again ok");

// Live test 2026-12-15 (item 10f) — the card says the free sheet used and what the next one costs, from the billing data
const done = { state: "done", charged_usd: 0 };
assert.equal(H.costNote(done, 1, { granted: 3, left: 2 }), "This sheet used a free sheet. 2 free sheets left.");
assert.equal(H.costNote(done, 1, null), "This sheet used a free sheet. The next sheet costs $1.00.");
assert.equal(H.costNote(done, 2.5, null), "This sheet used a free sheet. The next sheet costs $2.50.", "the listed price, never one written here");
assert.equal(H.costNote({ state: "done", charged_usd: 1 }, 1, null), "This sheet cost $1.00. The next sheet costs $1.00.");
assert.equal(H.costNote({ state: "done" }, 1, null), "The next sheet costs $1.00.", "an older answer with no charge: the next price");
assert.equal(H.costNote({ state: "done", charged_usd: 0, reused: true }, 1, null), "", "a reused run says so on its own");
assert.equal(H.costNote({ state: "done" }, undefined, null), "", "nothing known: nothing said");
assert.match(panel, /costNote\(status, added\.prices\?\.hvac, freeModelSheets\(billing\)\)/);
assert.match(panel, /refreshBilling\(true\)/, "the free sheets left are read again after a run");
console.log("hvac cost line ok");

// The HVAC chip stays on the top bar for a sheet with a finished run, also after a reload (retest 2026-12-16: it was gone
// after a reload: the card looked at the sheet only when opened, and the chip showed only while open or running)
assert.equal(H.hvacChipShown({ done: true }), true);
assert.equal(H.hvacChipShown({ open: false, active: false, done: false }), false);
assert.equal(H.hvacChipShown({ active: true }), true);
assert.equal(H.hvacLooks({ added: true, sheet: "A1.pdf" }), true, "a company with the model looks at the sheet on its own");
assert.equal(H.hvacLooks({ added: false, sheet: "A1.pdf" }), false, "no model added: no request");
assert.equal(H.hvacLooks({ open: true }), true);
{
  const panelSrc = (await import("node:fs")).readFileSync(new URL("../frontend/src/components/HvacModelPanel.jsx", import.meta.url), "utf8");
  assert.match(panelSrc, /enabled: hvacLooks\(\{ open, autoRun: wantAutoRun, added: !!addedModels\.hvac, sheet \}\)/);
  assert.match(panelSrc, /if \(!hvacChipShown\(\{ open, active, done \}\)\) return card \|\| null;/);
}
console.log("hvac chip after reload ok");

assert.match(panel, /data-testid="hvac-scale-warning"/);
assert.match(panel, /data-testid="hvac-length-check"/);
assert.match(panel, /Add counts only/);
assert.match(panel, /status\.pipe_lf/);
assert.equal(H.hvacEvidence(null), "");
assert.match(H.hvacEvidence({ schedule: { basis: "nearby_tag", mark: "D-7", sheet: "M6", specs: { FACE: "24x24" } } }), /D-7 · M6\nFACE 24x24/);
assert.match(H.hvacEvidence({ legend: { code: "CD", description: "Condensate drain", sheet: "M0" } }), /CD · Condensate drain · M0/);
assert.match(panel, /otp:canvas-frame/);

assert.equal(H.kindsText({ equipment: 1 }), "1 piece of equipment");
