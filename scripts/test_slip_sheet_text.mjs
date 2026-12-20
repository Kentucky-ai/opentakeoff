// Node tests for the Slip-sheet dialog's words (frontend/src/lib/slipSheetText.js) and the record words verify-b added to
// lib/revisionText.js: every count has its own singular and plural sentence in English, Spanish, French and German (no
// English "s" glued on), the server's English reasons and notes are translated, sheet labels never print raw keys, the
// money view says the server's record label in the reader's language, and Delete record's sentence has its plurals.
// Run: node scripts/test_slip_sheet_text.mjs — exits non-zero on any failure.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import i18n from "../frontend/src/i18n/index.js";
import { canCarry, markupsText, movedText, pairsText, reasonText, resultNoteText, rowNumber, rowReasonText, runText, scaleNoteText, skippedText, sourceText } from "../frontend/src/lib/slipSheetText.js";
import { labelText, noteText, removedText } from "../frontend/src/lib/revisionText.js";
import { warningText } from "../frontend/src/lib/addendumMoney.js";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const load = (code) => JSON.parse(fs.readFileSync(path.join(root, "frontend/src/locales", `${code}.json`), "utf8"));
let n = 0;
const t = (name, fn) => { fn(); n++; console.log(`  ✓ ${name}`); };

await i18n.changeLanguage("en");
t("counts: one and many are their own sentences", () => {
  assert.equal(pairsText(1, 1), "1 pair · 1 takeoff to carry");
  assert.equal(pairsText(3, 6), "3 pairs · 6 takeoffs to carry");
  assert.equal(movedText(1, 1), "1 takeoff moved onto the new sheets; 1 crosses changed linework and waits in Check after revision.");
  assert.equal(movedText(0, 2), "0 takeoffs moved onto the new sheets; 2 cross changed linework and wait in Check after revision.");
  assert.equal(markupsText(1, 0), "1 markup moved with them.");
  assert.equal(markupsText(3, 1), "3 markups moved with them; 1 on changed linework is flagged to check.");
  assert.equal(runText("A2.1 · clinic_bid_set p.3", "vector", 1), "from A2.1 · clinic_bid_set p.3 · vector compare · 1 changed region");
  assert.equal(runText("p.3", "raster", 4), "from p.3 · pixel compare · 4 changed regions");
  assert.equal(skippedText([{ reason: "a suggestion still waiting for review" }]), "1 left where it was (a suggestion still waiting for review)");
  assert.equal(skippedText([{ reason: "no geometry" }, { reason: "no geometry" }]), "2 left where they were (no geometry)");
  assert.equal(skippedText([]), "");
});
t("how a pair was made", () => {
  assert.equal(sourceText("addendum"), "addendum link");
  assert.equal(sourceText("addendum", { confirmed: false }), "addendum link · unconfirmed");
  assert.equal(sourceText("plan_index"), "Plan Indexer");
  assert.equal(sourceText("addendum", { auto: false }), "by hand");
});
t("server reasons and notes pass through in English, unknown ones unchanged", () => {
  assert.equal(reasonText("no earlier sheet numbered A2.2"), "no earlier sheet numbered A2.2");
  assert.equal(reasonText("something new"), "something new");
  const note = "scale carried from A2.1 · clinic_bid_set p.3 by Local estimator: its linework lies on A2.1 · clinic_bid_set p.3's at the same size, so the same scale holds";
  assert.equal(scaleNoteText(note), note);
  assert.equal(scaleNoteText("scale carried from p.2 — the new sheet is drawn at 1.015× the earlier one: confirm it on the sheet"),
    "scale carried from p.2 — the new sheet is drawn at 1.015× the earlier one: confirm it on the sheet");
  assert.equal(noteText("1 text change (retyped, moved, added or removed text) read from the sheets' text: each is listed with its region"),
    "1 text change (retyped, moved, added or removed text) read from the sheets' text: it is listed with its region");
  assert.ok(resultNoteText("Shapes that cross changed linework are suggestions, x").startsWith("Shapes that cross"));
});
t("a numbered sheet is never 'no sheet number read' (P3 slip-sheet)", () => {
  // the number the app already has (the row's, else the sheet index's / page label's) is shown and said
  assert.equal(rowNumber({ incoming: "ADD1.pdf", sheet_no: null }, () => "A101"), "A101");
  assert.equal(rowNumber({ incoming: "ADD1.pdf", sheet_no: "A102" }, () => "A101"), "A102");
  assert.equal(rowNumber({ incoming: "ADD1.pdf", sheet_no: null }), "");
  for (const r of ["no sheet number read on this computer (a scan, or no title block) — pair it by hand",
    "no sheet number read in the title block — pair it by hand", "the Plan Indexer has not read this file — pair it by hand"]) {
    const said = rowReasonText(r, "A101");
    assert.ok(!/no sheet number/.test(said) && said.includes("A101"), said);
    assert.equal(rowReasonText(r, ""), reasonText(r));
  }
  assert.equal(rowReasonText("no earlier sheet numbered A101", "A101"), reasonText("no earlier sheet numbered A101"));
});

t("Carry is off with nothing to carry (P3 slip-sheet)", () => {
  const ok = { busy: false, checking: false, pairs: 1, dupes: 0, takeoffs: 3 };
  assert.equal(canCarry(ok), true);
  assert.equal(canCarry({ ...ok, takeoffs: 0 }), false);
  assert.equal(canCarry({ ...ok, pairs: 0 }), false);
  assert.equal(canCarry({ ...ok, dupes: 1 }), false);
  assert.equal(canCarry({ ...ok, busy: true }), false);
  assert.equal(canCarry({ ...ok, checking: true }), false);
});

t("Delete record's sentence and the money view's labels", () => {
  assert.equal(removedText("Addendum 3", null), "Removed Addendum 3.");
  assert.equal(removedText("Addendum 1", { moved_back: 1, markups_moved_back: 0, suggestions_removed: 2 }),
    "Removed Addendum 1. Back where they were: 1 takeoff, 0 markups; 2 review flags cleared.");
  assert.equal(removedText("ASI 001", { moved_back: 2, markups_moved_back: 1, suggestions_removed: 1, kept_suggestions_left: 1 }),
    "Removed ASI 001. Back where they were: 2 takeoffs, 1 markup; 1 review flag cleared; 1 you kept stays on the new sheet.");
  assert.equal(labelText("Addendum 3"), "Addendum 3");
  assert.equal(labelText("Bid date moved"), "Bid date moved");
  assert.equal(warningText({ code: "unsent_canvas", count: 1, tags: ["VCT-1"] }), "1 canvas change is not in the estimate yet (VCT-1).");
  assert.equal(warningText({ code: "unsent_canvas", count: 2, tags: ["VCT-1", "SV-1"] }), "2 canvas changes are not in the estimate yet (VCT-1, SV-1).");
  assert.ok(warningText({ code: "unsent_canvas", count: 1, tags: ["VCT-1"], locked: true }).startsWith("Submitted bid: 1 canvas change is not"));
});

// ── es / fr / de: translated, the singular and the plural their own sentences, no English left ──
const ENGLISH = /\b(takeoffs?|pairs?|to carry|moved onto|changed regions?|markups?|left where|addendum link|by hand|unconfirmed|scale carried|review flags?|cleared|canvas changes?|is not in the estimate|Removed|Addendum)\b/;
for (const code of ["es", "fr", "de"]) {
  i18n.addResourceBundle(code, "translation", load(code), true, true);
  await i18n.changeLanguage(code);
  t(`${code}: every Slip-sheet sentence is translated`, () => {
    const said = [pairsText(1, 1), pairsText(2, 3), movedText(1, 1), movedText(2, 2), markupsText(1, 0), markupsText(2, 1),
      runText("A2.1", "vector", 1), runText("A2.1", "vector", 2), skippedText([{ reason: "no geometry" }]),
      skippedText([{ reason: "no geometry" }, {}]), sourceText("addendum", { confirmed: false }), sourceText("addendum", { auto: false }),
      scaleNoteText("scale carried from A2.1 by Local estimator: its linework lies on A2.1's at the same size, so the same scale holds"),
      reasonText("no sheet number read on this computer (a scan, or no title block) — pair it by hand"),
      rowReasonText("no sheet number read in the title block — pair it by hand", "A101"),
      removedText("X", { moved_back: 1, markups_moved_back: 2, suggestions_removed: 1 }),
      warningText({ code: "unsent_canvas", count: 1, tags: ["VCT-1"] }), warningText({ code: "unsent_canvas", count: 2, tags: ["VCT-1"] })];
    for (const s of said) assert.ok(!ENGLISH.test(s), `${code}: "${s}" is English`);
    assert.notEqual(pairsText(1, 1), pairsText(2, 2).replace(/2/g, "1"), `${code}: the singular is its own sentence`);
    assert.notEqual(labelText("Addendum 3"), "Addendum 3", `${code}: the server's label is said in ${code}`);
  });
}
await i18n.changeLanguage("en");
console.log(`slip-sheet words: ${n} groups ok`);
