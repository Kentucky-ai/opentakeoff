// node scripts/test_addendum_money.mjs — the money and the acknowledgement of addenda, as the UI shows them
// (research plan 0.2, 0.6, 3.1, 3.6; B07, B21-B24). The server half is backend/tests/test_addenda_money.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { ackLine, ackState, namesRecord, pendingAcks, recordNames, withoutRecord } from "../frontend/src/lib/addendaAck.js";
import { addendaLag, parseAddendaIncluded, recordedAddendumNumbers } from "../frontend/src/lib/addendaIncluded.js";
import { blockingWarnings, buckets, categoryLabel, formatQty, headlineParts, qtyText, reconciliationParts, sheetsText,
  signedMoney, signedQty, unitLabel, warningText, ROW_LIMIT } from "../frontend/src/lib/addendumMoney.js";

let n = 0;
const MINUS = "−";

// ── acknowledgement: whole token, the bid-form line ──
const a1 = { kind: "addendum", number: "1", label: "Addendum 1", date: "2026-11-16" };
const a10 = { kind: "addendum", number: "10", label: "Addendum 10" };
assert.equal(ackLine(a1), "Addendum No. 1 dated 2026-11-16"); n++;
assert.equal(ackLine({ kind: "asi", number: "001", label: "ASI 001" }), "ASI No. 001"); n++;
for (const line of ["Addendum No. 1 dated 2026-11-16", "ADDENDUM #1", "Addendum 1 — 2026-11-16", "Add. 1", "addendum  1."]) {
  assert.ok(namesRecord(line, a1), line); n++;
}
for (const line of ["Addendum 10", "Addendum 1.2", "Addendum 11 dated 2026-11-16", "Addenda 1-3", ""]) {
  assert.ok(!namesRecord(line, a1), line); n++;
}
assert.equal(ackState(a1, ["Addendum 10"]), "pending", "Addendum 10 does not acknowledge Addendum 1"); n++;
assert.equal(ackState(a10, ["Addendum 10"]), "acknowledged"); n++;
assert.equal(ackState({ ...a1, ack: "acknowledged" }, []), "acknowledged", "the server's answer wins"); n++;
assert.equal(ackState({ kind: "asi", number: "1", label: "ASI 1" }, []), "not_required"); n++;
assert.deepEqual(withoutRecord(["Addendum 10", "Addendum 1", "Typed"], a1), ["Addendum 10", "Typed"], "unticking 1 leaves 10"); n++;
assert.deepEqual(pendingAcks([a1, a10], ["Addendum 10"]).map((r) => r.label), ["Addendum 1"]); n++;
assert.ok(recordNames(a1).includes("Addendum No. 1")); n++;

// ── quantities and money as people read them (B21, B24) ──
assert.equal(formatQty(100.80000000000001), "100.8"); n++;
assert.equal(formatQty(2341.158896), "2,341.16"); n++;
assert.equal(formatQty(96), "96"); n++;
assert.equal(formatQty(-105.6), `${MINUS}105.6`); n++;
assert.equal(formatQty(null), "—"); n++;
assert.equal(qtyText(100.8, "sf"), "100.8 SF"); n++;
assert.equal(signedQty(162, "sf"), "+162 SF"); n++;
assert.equal(signedQty(-105.6, "sf"), `${MINUS}105.6 SF`); n++;
assert.equal(signedMoney(327.6), "+$327.60"); n++;
assert.equal(signedMoney(-644.16), `${MINUS}$644.16`); n++;
assert.equal(signedMoney(0.001), "$0.00"); n++;
assert.equal(unitLabel("lf"), "LF"); n++;
assert.equal(categoryLabel({ category: "labor" }), "Labor"); n++;
assert.equal(categoryLabel({ category: "material" }), "Material"); n++;

// ── the headline counts the rows; buckets; Show all ──
const rows = Array.from({ length: 63 }, (_, i) => ({ item: `Row ${i}`, attributed: i < 55 ? "this_addendum" : "other_sheets", delta_direct: 1 }));
const view = { currency: "USD", lines: rows, counts: { lines: 63, this_addendum: 55, unattributed: 8, measures: 4 },
  totals: { this_addendum: { delta_sell: 4812.4, delta_direct: 3960, by_category: { labor: 2110, material: 1850, equipment: 0 } } } };
const h = headlineParts(view);
assert.equal(h.sell, "+$4,812.40"); assert.equal(h.direct, "+$3,960.00"); n++;
assert.equal(h.categories, "labor +$2,110.00, material +$1,850.00"); n++;
assert.equal(h.lines, 55); assert.equal(h.allLines, 63); assert.equal(h.measures, 4); n++;
let b = buckets(view);
assert.equal(b.mine.length, ROW_LIMIT); assert.equal(b.other.length, 8); assert.equal(b.hidden, 5); n++;
b = buckets(view, { all: true });
assert.equal(b.mine.length + b.other.length, 63, "every row reachable"); assert.equal(b.hidden, 0); n++;

// ── warnings and blocking ──
const ws = [{ code: "pending_suggestions", count: 7 }, { code: "takeoff_on_replaced", count: 7 }, { code: "unsent_canvas", count: 1, tags: ["VCT-1"], locked: true }];
assert.match(warningText(ws[0]), /7 suggestions are pending/); n++;
assert.match(warningText(ws[1]), /7 takeoffs still count on sheets this addendum replaced/); n++;
assert.match(warningText(ws[2]), /Save to estimate/); n++;
assert.match(warningText({ code: "asi_notify" }), /notify the Architect/); n++;
assert.deepEqual(blockingWarnings({ warnings: ws }).map((w) => w.code), ["pending_suggestions", "unsent_canvas"]); n++;
assert.equal(sheetsText({ sheets: [{ label: "A2.1", rev: 2 }, { label: "A5.1", rev: 1 }] }), "A2.1 (rev 2), A5.1"); n++;

// ── reconciliation ──
const r = reconciliationParts({ baseline: 8200, addenda: -600, unattributed: 0, since_last_window: 0, current: 7600, chained: true });
assert.equal(r.baseline, "$8,200.00"); assert.equal(r.addenda, `${MINUS}$600.00`); assert.equal(r.current, "$7,600.00"); assert.ok(r.balances); n++;

// ── sub quotes: "Addenda included" (3.6), the same vectors as the backend ──
const VECTORS = [["Addenda 1-2 included", [1, 2]], ["Addenda 1 thru 3", [1, 2, 3]], ["Add. #1, #2, #3", [1, 2, 3]],
  ["Price includes addenda 1 through 3.", [1, 2, 3]], ["Addendum No. 2 acknowledged", [2]],
  ["Our bid includes Addendum 1 and Addendum 2", [1, 2]], ["Addenda Nos. 1 and 2", [1, 2]], ["add 2 coats of paint", []],
  ["Base bid $12,500 for 3 rooms", []]];
for (const [text, numbers] of VECTORS) { assert.deepEqual(parseAddendaIncluded(text).numbers, numbers, text); n++; }
assert.deepEqual(addendaLag("Addenda 1-2 included", [1, 2, 3]).missing, [3], "Addendum 3 not confirmed"); n++;
assert.deepEqual(addendaLag("Addenda 1 thru 3", [1, 2, 3]).missing, []); n++;
assert.equal(addendaLag("", [1]).stated, false); n++;
assert.deepEqual(recordedAddendumNumbers([{ kind: "addendum", number: "2" }, { kind: "asi", number: "1" }, { number: "1" }]), [1, 2]); n++;

// ── the UI wiring: every header through tx(), the AddendaPanel edit is the mount ──
const read = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const comp = read("components/AddendumMoney.jsx");
for (const h of ["Item", "Role", "Sheets", "Before", "After", "Qty change", "Unit price (bid)", "Direct cost change"]) {
  assert.ok(comp.includes(`tx("${h}")`), `${h} goes through tx`); n++;
}
assert.doesNotMatch(comp, /\.slice\(0, 50\)/, "no silent 50-row cap"); n++;
const panel = read("components/AddendaPanel.jsx");
assert.match(panel, /<AddendumMoney projectId=\{projectId\} record=\{rec\}/); n++;
assert.doesNotMatch(panel, /function AddendumChanges/); n++;
const en = JSON.parse(readFileSync(new URL("../frontend/src/locales/en.json", import.meta.url), "utf8"));
for (const lang of ["es", "de"]) {
  const cat = JSON.parse(readFileSync(new URL(`../frontend/src/locales/${lang}.json`, import.meta.url), "utf8"));
  for (const k of ["Unit price (bid)", "Direct cost change", "Change since", "Acknowledge on proposal", "Other changes since recording"]) {
    assert.ok(k in en, `${k} in en.json`); assert.ok(cat[k] && cat[k] !== k, `${k} translated in ${lang}`); n++;
  }
}
console.log(`addendum money: ${n} checks passed`);
