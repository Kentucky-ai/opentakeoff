// Node tests for the revisions UI package's words (plan 0.7 / 1.6 / 1.7 / 3.4 / 3.5): plurals for n = 1 and n = 2 in
// English, Spanish and German (B42, B37), record labels and snapshot names said from the kind and number, the gallery's
// issue chip and pairing tooltip (B48), cloud hints on a misaligned pair, the compare notes, the picker summary, the
// schedule-change rows and what follows them, the bid-day checklist and the change documents' money state.
// Run: node scripts/test_revision_ui.mjs — exits non-zero on any failure.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import i18n from "../frontend/src/i18n/index.js";
import { hintText, issueChip, kindWord, labelText, matchByText, noteText, recordLabel, recordPagesText, regionCountText, snapshotName, takeoffs } from "../frontend/src/lib/revisionText.js";
import { reasonText } from "../frontend/src/lib/slipSheetText.js";
import { changeText, doorFollowText, finishFollowText, otherText } from "../frontend/src/lib/scheduleChanges.js";
import { bidDayChecklist, moneyStateText } from "../frontend/src/lib/bidDayChecklist.js";
import { pickerSummary } from "../frontend/src/lib/sheetLinkPicker.js";
import { commitTotals } from "../frontend/src/lib/autosend.js";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const load = (code) => JSON.parse(fs.readFileSync(path.join(root, "frontend/src/locales", `${code}.json`), "utf8"));
let n = 0;
const t = (name, fn) => { fn(); n++; console.log(`  ✓ ${name}`); };

// ── English ──
t("record summary plurals (B42)", () => {
  assert.equal(recordPagesText({ pages: 1, linked: 1, confirmed: 1, new: 0, document: 1 }), "1 page · 1 linked (1 confirmed) · 0 new · 1 document page");
  assert.equal(recordPagesText({ pages: 2, linked: 0, confirmed: 0, new: 2, unlinked: 1, document: 2 }), "2 pages · 0 linked (0 confirmed) · 2 new · 1 supersedes nothing · 2 document pages");
  assert.equal(recordPagesText({ pages: 3, unlinked: 2 }).includes("2 supersede nothing"), true);
});
t("takeoff and line counts", () => {
  assert.equal(takeoffs(1), "1 takeoff");
  assert.equal(takeoffs(2), "2 takeoffs");
  assert.equal(regionCountText({ segment_count: 1 }, "vector"), "1 changed line");
  assert.equal(regionCountText({ segment_count: 2 }, "vector"), "2 changed lines");
  assert.equal(regionCountText({ segment_count: 1 }, "raster"), "1 changed pixel");
});
t("record labels and snapshot names from the kind and number", () => {
  assert.equal(recordLabel({ kind: "asi", number: "001", label: "ASI 001" }), "ASI 001");
  assert.equal(recordLabel({ kind: "addendum", number: "2", label: "Addendum 2" }), "Addendum 2");
  assert.equal(recordLabel({ kind: "addendum", number: "2", label: "Bid date moved" }), "Bid date moved");
  assert.equal(snapshotName("Before Revision 2 (auto)"), "Before Revision 2 (auto)");
  assert.equal(snapshotName("My own snapshot"), "My own snapshot");
  assert.equal(kindWord("pco"), "PCO");
});
t("gallery issue chip and pairing tooltip (B48)", () => {
  assert.equal(issueChip({ addendum_label: "Addendum 1", rev: 2 }), "Add 1");
  assert.equal(issueChip({ addendum_label: "Revision 2", rev: 3 }), "Rev 2");
  assert.equal(issueChip({ addendum_label: "ASI 001", rev: 2 }), "ASI 001");
  assert.equal(issueChip({ rev: 2 }), "rev 2");
  assert.equal(matchByText("manual"), "paired by hand");
  assert.equal(matchByText("sheet_number (open-source reader)"), "suggested by sheet number");
  assert.equal(matchByText("sheet_number (open-source reader)", { confirmed: true }), "suggested by sheet number, confirmed");
  assert.equal(matchByText("sheet_no"), "matched by sheet number");
});
t("a cloud on a misaligned pair is never 'nothing changed inside'", () => {
  const empty = { kind: "cloud", empty: true, region_ids: [] };
  assert.equal(hintText(empty), "nothing changed inside — check it on the sheet");
  assert.match(hintText(empty, "misaligned"), /^not checked/);
  assert.match(hintText({ kind: "cloud", empty: false, unchecked: true, region_ids: [] }), /^not checked/);
  assert.equal(hintText({ kind: "cloud", region_ids: ["a"] }), "1 change inside");
  assert.equal(hintText({ kind: "cloud", region_ids: ["a", "b"] }), "2 changes inside");
});
t("compare notes said in the reader's words", () => {
  assert.equal(noteText("1 revision cloud (Δ1) shown as a hint, not counted as changed lines"), "1 revision cloud shown as a hint, not counted as changed lines (Δ1)");
  assert.equal(noteText("3 revision clouds (Δ2) shown as hints, not counted as changed lines; 1 change outside any cloud, listed first"),
    "3 revision clouds shown as hints, not counted as changed lines (Δ2); 1 change outside any cloud, listed first");
  assert.equal(noteText("2 schedule changes read row by row"), "2 schedule changes read row by row");
  assert.equal(noteText("something new the server says"), "something new the server says");
});
t("picker summary (B37: was English-only)", () => {
  assert.equal(pickerSummary([{ status: "linked", match: { confirmed: true } }]), "1 page · 1 paired · all decided");
  assert.equal(pickerSummary([{ status: "new" }, { status: "unlinked" }]), "2 pages · 1 new sheet · 1 replaces nothing · all decided");
});
t("autosend receipt: LF for linear items only (B43)", () => {
  assert.deepEqual(commitTotals([{ area_sf: 320, perimeter_lf: 72 }, { area_sf: 320, perimeter_lf: 72 }]), { sf: 640, lf: 0, ea: 0, cy: 0 });
});
t("schedule changes and what follows (3.4)", () => {
  assert.equal(changeText("room_finish", { type: "cell", key: "104", column: "FLOOR", before: "VCT-1", after: "LVT-1" }), "104 FLOOR VCT-1 → LVT-1");
  assert.equal(changeText("door", { type: "row_added", key: "112B", cells: { "HDW SET": "HW-2" } }), "Door 112B added · HDW SET HW-2");
  assert.equal(changeText("door", { type: "cell", key: "106", column: "HDW SET", before: "HW-3", after: "HW-5" }), "Door 106 HDW SET HW-3 → HW-5");
  const ch = { type: "cell", key: "104", column: "FLOOR", before: "VCT-1", after: "LVT-1",
    follow: { room: "104", shape_ids: ["a"], qty: 416, unit: "SF", from_condition: "VCT-1", to_exists: false } };
  assert.equal(finishFollowText(ch), "416 SF of VCT-1 in room 104 (1 takeoff)");
  assert.equal(finishFollowText({ ...ch, follow: { ...ch.follow, shape_ids: [], to_exists: true } }), "no VCT-1 takeoff left in room 104");
  assert.equal(doorFollowText({ doors: 1, hardware: { "HW-2": 1, "HW-3": -1, "HW-5": 1 } }), "Follows: +1 door · HW-2 +1 · HW-3 −1 · HW-5 +1");
  assert.equal(doorFollowText({ doors: -2, hardware: {} }), "Follows: −2 doors");
  assert.equal(otherText({ title: "PLUMBING FIXTURE SCHEDULE", rows_changed: 1 }), "PLUMBING FIXTURE SCHEDULE: 1 row changed");
  assert.equal(otherText({ title: null, rows_changed: 3 }), "A schedule: 3 rows changed");
});
t("bid-day checklist (1.6)", () => {
  const rec = (id, number, over = {}) => ({ id, kind: "addendum", number, label: `Addendum ${number}`, ack: "pending", phase: "bidding",
    progress: [{ step: "received", done: true }, { step: "read", done: false }, { step: "priced", done: false }, { step: "subs_notified", done: false }, { step: "acknowledged", done: false }], ...over });
  assert.equal(bidDayChecklist({ addenda: [], numbering: { missing: [], mail_only: [] } }), null);
  const done = (r) => ({ ...r, ack: "acknowledged", progress: r.progress.map((p) => ({ ...p, done: true })) });
  const rows = bidDayChecklist({ addenda: [done(rec("a1", "1", { received: "2026-12-14" })), rec("a3", "3", { received: "2026-12-16" })],
    numbering: { missing: [{ word: "Addendum", missing: [2] }], mail_only: [] } }, { bidDue: "2026-12-17" });
  const by = Object.fromEntries(rows.map((r) => [r.key, r]));
  assert.equal(by.numbering.ok, false); assert.match(by.numbering.detail, /Addendum 2/);
  assert.equal(by.acknowledged.ok, false); assert.equal(by.acknowledged.blocking, true); assert.equal(by.acknowledged.detail, "not yet: Addendum 3");
  assert.equal(by.read.detail, "not yet: Addendum 3");
  assert.equal(by.late.detail, "Addendum 1 3 days before the bid · Addendum 3 1 day before the bid");
  // a post-award ASI needs no acknowledgement on a bid
  assert.equal(bidDayChecklist({ addenda: [{ ...rec("s1", "1"), kind: "asi", ack: "not_required", phase: "post_award" }], numbering: {} }), null);
  assert.equal(moneyStateText("directed_unpriced"), "directed, not yet priced");
});

t("server reasons, scale notes and the text-change note in the reader's words (H07 verify)", () => {
  assert.equal(reasonText("marked a new sheet"), "marked a new sheet");
  assert.equal(reasonText("no prior sheet numbered A2.2"), "no earlier sheet numbered A2.2");
  assert.equal(reasonText("no prior sheet numbered A1.1 — read by the free open-source reader: confirm the pair"), "no earlier sheet numbered A1.1 — read on this computer: confirm the pair");
  assert.equal(reasonText("something new"), "something new");
  assert.equal(noteText("12 text changes (retyped, moved, added or removed text) read from the sheets' text: each is listed with its region"),
    "12 text changes (retyped, moved, added or removed text) read from the sheets' text: each is listed with its region");
  assert.equal(labelText("Addendum 1"), "Addendum 1");
});

// ── Spanish and German: the singular and the plural are their own sentences ──
for (const code of ["es", "de"]) {
  const table = load(code);
  i18n.addResourceBundle(code, "translation", table, true, true);
  await i18n.changeLanguage(code);
  t(`${code}: n = 1 and n = 2 are translated, no English plural glued on`, () => {
    for (const s of [takeoffs(1), takeoffs(2), hintText({ kind: "cloud", region_ids: ["a"] }), hintText({ kind: "cloud", region_ids: ["a", "b"] }),
      recordPagesText({ pages: 1, document: 1 }), recordPagesText({ pages: 2, document: 2 }), regionCountText({ segment_count: 1 }, "vector"),
      regionCountText({ segment_count: 2 }, "vector"), doorFollowText({ doors: 1, hardware: {} }), doorFollowText({ doors: 2, hardware: {} }),
      issueChip({ addendum_label: "Addendum 1" }), matchByText("manual"), otherText({ title: "X", rows_changed: 1 }),
      reasonText("marked a new sheet"), reasonText("no prior sheet numbered A2.2"), reasonText("marked a new sheet by Local estimator"),
      noteText("12 text changes (retyped, moved, added or removed text) read from the sheets' text: each is listed with its region"),
      noteText("1 text change (retyped, moved, added or removed text) read from the sheets' text: each is listed with its region")]) {
      assert.ok(!/\b(takeoffs?|changes inside|change inside|pages?|document pages?|changed lines?|doors?|row changed|paired by hand|marked a new sheet|no earlier sheet|pair it by hand|scale carried|text changes?)\b/.test(s), `${code}: "${s}" is English`);
    }
    assert.notEqual(recordLabel({ kind: "addendum", number: "2", label: "Addendum 2" }), "Addendum 2");
    assert.notEqual(labelText("Addendum 1"), "Addendum 1");
  });
}
await i18n.changeLanguage("en");
console.log(`revision ui words: ${n} groups ok`);
