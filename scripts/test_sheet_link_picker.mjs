// lib/sheetLinkPicker.js — the free addendum flow's picker states: what is decided, what is left, which earlier sheets
// are taken, and the one-line hints. Run: node scripts/test_sheet_link_picker.mjs
import assert from "node:assert/strict";
import { needsDecision, undecided, nextUndecided, pickerSummary, targetsFor, filterTargets, pageHint, AUTO_MATCH_NOTE } from "../frontend/src/lib/sheetLinkPicker.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };
const row = (id, status, extra = {}) => ({ sheet_id: id, status, ...extra });
const targets = [{ sheet_id: "bid.pdf", sheet_no: "A101", title: "FLOOR PLAN" }, { sheet_id: "bid.pdf#2", sheet_no: "A102", title: "ENLARGED PLAN" }, { sheet_id: "bid.pdf#3", sheet_no: null }];

t("signed out every drawing page starts undecided; documents need no decision", () => {
  const rows = [row("a.pdf", "unread"), row("a.pdf#2", "unread"), row("a.pdf#3", "document")];
  assert.deepEqual(undecided(rows).map((r) => r.sheet_id), ["a.pdf", "a.pdf#2"]);
  assert.equal(needsDecision(rows[2]), false);
  assert.equal(pickerSummary(rows), "2 pages · 2 left to pair");
});

t("linked, new and replaces-nothing are decided; suggested and ambiguous are not", () => {
  for (const st of ["linked", "new", "unlinked"]) assert.equal(needsDecision(row("x", st)), false, st);
  for (const st of ["unread", "suggested", "ambiguous"]) assert.equal(needsDecision(row("x", st)), true, st);
});

t("the summary counts paired (and those to review), new sheets and what is left", () => {
  const rows = [row("a", "linked", { match: { confirmed: true } }), row("b", "linked", { match: { confirmed: false } }), row("c", "new"), row("d", "unread"), row("e", "document")];
  assert.equal(pickerSummary(rows), "4 pages · 2 paired (1 to review) · 1 new sheet · 1 left to pair");
  assert.equal(pickerSummary([row("a", "new")]), "1 page · 1 new sheet · all decided");
  assert.equal(pickerSummary([]), "0 pages · all decided");
  // suggested by the free sheet numbers: said as such, not "left to pair" (H09 verify)
  assert.equal(pickerSummary([row("a", "suggested"), row("b", "suggested")]), "2 pages · 2 suggested by sheet number: confirm them · nothing else to pair");
  assert.equal(pickerSummary([row("a", "suggested"), row("b", "unread")]), "2 pages · 1 suggested by sheet number: confirm it · 1 left to pair");
});

t("after a decision the picker moves to the next page left, wrapping, and stops at none", () => {
  const rows = [row("a", "unread"), row("b", "linked"), row("c", "unread"), row("d", "new")];
  assert.equal(nextUndecided(rows, "a").sheet_id, "c");
  assert.equal(nextUndecided(rows, "c").sheet_id, "a");
  assert.equal(nextUndecided([row("a", "linked"), row("b", "new")], "a"), null);
  assert.equal(nextUndecided([], "a"), null);
});

t("an earlier sheet another page already replaces is marked taken; the page's own pick and hints are not", () => {
  const rows = [row("a", "linked", { revises: "bid.pdf" }), row("b", "unread", { candidates: [{ sheet_id: "bid.pdf#2" }] }), row("c", "linked", { revises: "bid.pdf#3" })];
  const forB = targetsFor(rows, targets, rows[1]);
  assert.deepEqual(forB.map((x) => [x.sheet_id, x.takenBy, x.suggested]), [["bid.pdf", "a", false], ["bid.pdf#2", null, true], ["bid.pdf#3", "c", false]]);
  const forA = targetsFor(rows, targets, rows[0]);
  assert.equal(forA[0].takenBy, null);
  assert.equal(forA[0].current, true);
});

t("typing narrows the earlier sheets by number, title or file and page", () => {
  assert.deepEqual(filterTargets(targets, "a102").map((x) => x.sheet_id), ["bid.pdf#2"]);
  assert.deepEqual(filterTargets(targets, "floor").map((x) => x.sheet_id), ["bid.pdf"]);
  assert.deepEqual(filterTargets(targets, "#3").map((x) => x.sheet_id), ["bid.pdf#3"]);
  assert.equal(filterTargets(targets, "  ").length, 3);
  assert.equal(filterTargets(null, "x").length, 0);
});

t("each state has its one-line hint, and the locked note says hand pairing works without the indexer", () => {
  assert.equal(pageHint(row("a", "unread")), "Pick the sheet it replaces, or mark it new");
  assert.equal(pageHint(row("a", "linked", { match: { confirmed: false } })), "Paired — check it");
  assert.equal(pageHint(row("a", "linked", { match: { confirmed: true } })), "Paired");
  assert.equal(pageHint(row("a", "new")), "New sheet");
  assert.match(AUTO_MATCH_NOTE, /by hand without it/);
});

console.log(`sheetLinkPicker: ${pass} passed`);
