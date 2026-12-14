// Revision-aware upload, the plan set's revision state, addendum items and the picker's search (revisions plan 0.9,
// 1.1, 1.2, 1.3, 1.6; audit B06, B25, B26, B34, B49). Run: node scripts/test_revision_intake.mjs
import assert from "node:assert/strict";
import { NOT_DRAWINGS, REISSUE_SHARE, reissued, reissueSentence, guessFromName, prefillFor, offeredFiles, recordBlocker, beforeLabel } from "../frontend/src/lib/revisionIntake.js";
import { revChip, supersededRows, chainTip } from "../frontend/src/lib/planSetRevisions.js";
import { parseList, itemFromSuggestion, sameItems, progressSummary, progressLabel } from "../frontend/src/lib/addendumItems.js";
import { filterTargets, pageWords, suggestedPairs, sheetPageLabel, needsDecision } from "../frontend/src/lib/sheetLinkPicker.js";
import { supersededNotice } from "../frontend/src/lib/revisionView.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };

const check = { files: [
  { name: "revision_2_full_set.pdf", pages: 7, reused: 7, numbers: ["A0.1", "A1.1", "A2.1", "A2.2", "A5.1", "E1.1", "S1.1"] },
  { name: "notes.pdf", pages: 2, reused: 0, numbers: [] },
] };

t("an upload that re-uses sheet numbers is named with them; one that does not is not a revision", () => {
  const r = reissued(check);
  assert.deepEqual(r.files.map((f) => f.name), ["revision_2_full_set.pdf"]);
  assert.equal(r.reused, 7);
  assert.equal(reissueSentence(check), "7 of 7 sheets re-use numbers already in this project (A0.1, A1.1, A2.1, A2.2, A5.1, E1.1 …).");
  assert.equal(reissueSentence({ files: [{ name: "a.pdf", pages: 1, reused: 1, numbers: ["A2.1"] }] }), "Its sheet re-uses a number already in this project (A2.1).");
  assert.equal(reissueSentence({ files: [check.files[1]] }), "");
});

t("a file name says what it is: addendum, revision, ASI, bulletin and its number", () => {
  assert.deepEqual(guessFromName("addendum_02.pdf"), { kind: "addendum", number: "2" });
  assert.deepEqual(guessFromName("ADD1-DRAWINGS-2026-09-11.pdf"), { kind: "addendum", number: "1" });
  assert.deepEqual(guessFromName("revision_2_full_set.pdf"), { kind: "revision", number: "2" });
  assert.deepEqual(guessFromName("asi_01.pdf"), { kind: "asi", number: "1" });
  assert.deepEqual(guessFromName("Bulletin #3.pdf"), { kind: "bulletin", number: "3" });
  assert.deepEqual(guessFromName("large_set_60_rev.pdf"), { kind: "revision", number: "" });
  const p = prefillFor(["notes.pdf", "addendum_02.pdf"], new Date("2026-12-09T15:00:00Z"));
  assert.equal(p.kind, "addendum"); assert.equal(p.number, "2"); assert.deepEqual(p.files, ["notes.pdf", "addendum_02.pdf"]);
  assert.match(p.received, /^2026-12-0\d$/);
});

t("the Record form never offers the bid set, a recorded file or one added as new sheets; waiting files first (B25)", () => {
  const files = [{ name: "clinic_bid_set.pdf", base: true }, { name: "addendum_01.pdf", addendum_id: "addendum-1" },
    { name: "extra.pdf" }, { name: "sheets.pdf", revision_choice: "sheets" }, { name: "addendum_02.pdf", staged: true }];
  assert.deepEqual(offeredFiles(files).map((f) => f.name), ["addendum_02.pdf", "extra.pdf"]);
});

t("Record says why it is greyed; a record with no drawings is allowed (1.6)", () => {
  assert.match(recordBlocker({ files: [], description: "" }), /Tick the files/);
  assert.equal(recordBlocker({ files: ["a.pdf"] }), "");
  assert.equal(recordBlocker({ files: [], description: "Bid date moved to 12/18" }), "");
  assert.match(recordBlocker({ files: ["a.pdf"] }, { busy: true }), /Wait/);
  assert.equal(beforeLabel({ kind: "asi", number: "1" }, "ASI"), "ASI 1");
  assert.equal(beforeLabel({ kind: "addendum", number: "", label: "Addendum 2 (bid date)" }, "Addendum"), "Addendum 2 (bid date)");
});

t("a current re-issued sheet says its issue; superseded rows fold, in number order (B06)", () => {
  // the chip names the record that issued the sheet, never the chain count (bid = 1): "Rev 3 · Revision 2" contradicted
  // the sheet's revision table (rule changed on purpose, verify-a H01-05 replay); the count stays in the tooltip
  assert.equal(revChip({ sheet_id: "a.pdf#2", rev: 3, addendum_label: "Revision 2", addendum_date: "2026-12-04" }).text, "Revision 2, 12/4");
  assert.equal(revChip({ sheet_id: "a.pdf#2", rev: 2, addendum_label: "Addendum 1", addendum_date: "2026-11-16" }).text, "Addendum 1, 11/16");
  assert.match(revChip({ sheet_id: "a.pdf#2", rev: 3, addendum_label: "Revision 2", revises: "add2.pdf#2" }).title, /^Issue 3 of this sheet/);
  assert.equal(revChip({ sheet_id: "a.pdf#2", rev: 2 }).text, "Issue 2");
  assert.equal(revChip({ sheet_id: "a.pdf#4", rev: 1, addendum_label: "Addendum 2" }).text, "New in Addendum 2");
  // a sheet-number suggestion not confirmed yet is not a new sheet (H09 verify)
  assert.equal(revChip({ sheet_id: "r.pdf", rev: 1, addendum_label: "Revision 1", addendum_status: "suggested" }).text, "In Revision 1 · pairing to confirm");
  assert.equal(revChip({ sheet_id: "r.pdf#5", rev: 1, addendum_label: "Revision 1", addendum_status: "new" }).text, "New in Revision 1");
  assert.equal(revChip({ sheet_id: "bid.pdf", rev: 1 }), null);
  assert.equal(revChip({ sheet_id: "bid.pdf#3", superseded_by: "a.pdf", rev: 1, addendum_label: "x" }), null);
  const rows = [{ sheet_id: "b#2", sheet_no: "A2.1", superseded_by: "x" }, { sheet_id: "b", sheet_no: "A1.1", superseded_by: "y" },
    { sheet_id: "b#2", sheet_no: "A2.1", superseded_by: "x" }, { sheet_id: "c", sheet_no: "A0.1" }];
  assert.deepEqual(supersededRows(rows).map((s) => s.sheet_id), ["b", "b#2"]);
});

t("the banner and the plan set open the tip of a chain, not the next hop (B49)", () => {
  const lin = { "bid.pdf#3": { superseded_by: "add2.pdf#2" }, "add2.pdf#2": { superseded_by: "rev2.pdf#3" }, "rev2.pdf#3": {} };
  assert.equal(chainTip(lin, "bid.pdf#3"), "rev2.pdf#3");
  assert.equal(chainTip(lin, "add2.pdf#2"), "rev2.pdf#3");
  assert.equal(chainTip(lin, "rev2.pdf#3"), null);
  const sup = supersededNotice(lin, "bid.pdf#3", []);
  assert.equal(sup.by, "add2.pdf#2"); assert.equal(sup.current, "rev2.pdf#3");
});

t("picker search finds the sheet number as printed and the label it shows (B34)", () => {
  const targets = [{ sheet_id: "large_set_60.pdf#3", sheet_no: "A1.03" }, { sheet_id: "large_set_60.pdf#4", sheet_no: "A1.04" },
    { sheet_id: "clinic_bid_set.pdf#3", sheet_no: "A2.1" }, { sheet_id: "clinic_bid_set.pdf#5", sheet_no: "A-111" }];
  const ids = (q) => filterTargets(targets, q).map((x) => x.sheet_id);
  assert.deepEqual(ids("A1.03"), ["large_set_60.pdf#3"]);
  assert.deepEqual(ids("p.3"), ["large_set_60.pdf#3", "clinic_bid_set.pdf#3"]);
  assert.deepEqual(ids("large_set_60 p.3"), ["large_set_60.pdf#3"]);
  assert.deepEqual(ids("a111"), ["clinic_bid_set.pdf#5"]);
  assert.deepEqual(ids("A2.1"), ["clinic_bid_set.pdf#3"]);
  assert.equal(pageWords("clinic_bid_set.pdf"), "clinic_bid_set p.1");
  assert.equal(sheetPageLabel({ sheet_id: "addendum_02.pdf#2", sheet_no: "A2.1" }), "A2.1 · addendum_02 p.2");
});

t("suggested pairs are the ones one click confirms; a sketch needs no decision", () => {
  const rows = [{ sheet_id: "a", status: "suggested", candidates: [{ sheet_id: "b#3" }] }, { sheet_id: "c", status: "suggested", candidates: [] },
    { sheet_id: "d", status: "linked" }, { sheet_id: "e", status: "attached" }];
  assert.deepEqual(suggestedPairs(rows).map((r) => r.sheet_id), ["a"]);
  assert.equal(needsDecision(rows[3]), false);
});

t("items: lists, suggestions marked as such, change detection, progress words (1.6)", () => {
  assert.deepEqual(parseList("A2.1, A-111 ; 08 80 00,"), ["A2.1", "A-111", "08 80 00"]);
  const it = itemFromSuggestion({ id: "i1", kind: "drawing", sheets: ["A2.1"], text: "ITEM 1 - SHEET A2.1 REVISED" });
  assert.equal(it.source, "regex"); assert.equal(it.impacts_takeoff, true); assert.equal(it.priced, false);
  assert.equal(sameItems([it], [{ ...it }]), true);
  assert.equal(sameItems([it], [{ ...it, text: "x" }]), false);
  const steps = [{ step: "received", done: true }, { step: "read", done: true }, { step: "priced", done: false }, { step: "subs_notified", done: false }, { step: "acknowledged", done: false }];
  assert.equal(progressSummary(steps), "2 of 5 done · next: Priced");
  assert.equal(progressLabel("subs_notified"), "Subs notified");
});

t("a file re-issues sheets only when a meaningful share of its pages re-use live numbers; specs never do (F2)", () => {
  assert.equal(REISSUE_SHARE, 0.5);
  const one = { files: [{ name: "new_building.pdf", pages: 20, reused: 1, numbers: ["A0.1"] }] };
  assert.deepEqual(reissued(one).files, []);
  assert.equal(reissueSentence(one), "");
  const half = { files: [{ name: "add_2.pdf", pages: 4, reused: 2, numbers: ["A2.1", "A2.2"] }] };
  assert.deepEqual(reissued(half).files.map((f) => f.name), ["add_2.pdf"]);
  assert.ok(NOT_DRAWINGS.has("specification") && NOT_DRAWINGS.has("reference") && !NOT_DRAWINGS.has("drawing"));
});

console.log(`revisionIntake: ${pass} passed`);
