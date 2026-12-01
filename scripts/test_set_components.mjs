// components/set/setModel.js — the set foundation's pure helpers (redesign v2 §1): status marks ○ ◐ ● △ and their
// spoken words, sheet numbers, setup-checklist progress (an item ticks only when really done), delta wording, stamp
// tones, the revision-cloud outline, roving focus for the index and inspector tabs, readiness tone and the due-date
// countdown.
import assert from "node:assert/strict";
import {
  STATUSES, normalizeStatus, statusMeta, markCount, sheetNumber, checklistProgress, checklistSummary, deltaLabel,
  stampTone, cloudPath, cloudBulge, rovingIndex, readinessTone, daysUntil, countdownWords,
} from "../frontend/src/components/set/setModel.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };

t("four statuses, each with its drawing-index glyph and a tone", () => {
  assert.deepEqual(STATUSES, ["none", "progress", "done", "needs"]);
  assert.deepEqual(STATUSES.map((s) => statusMeta(s).glyph), ["○", "◐", "●", "△"]);
  assert.equal(statusMeta("needs").tone, "needs");
  assert.equal(statusMeta("done").tone, "accent");
});
t("any status word normalises; unknown never throws and reads as not started", () => {
  assert.equal(normalizeStatus("In_Progress"), "progress");
  assert.equal(normalizeStatus("complete"), "done");
  assert.equal(normalizeStatus("blocked"), "needs");
  assert.equal(normalizeStatus(undefined), "none");
  assert.equal(normalizeStatus({}), "none");
  assert.equal(normalizeStatus("whatever"), "none");
});
t("state is always in words: a needs mark says its count, others ignore it", () => {
  assert.equal(statusMeta("needs", 3).label, "Needs you: 3");
  assert.equal(statusMeta("needs").label, "Needs you");
  assert.equal(statusMeta("done", 3).label, "Done");
  assert.equal(statusMeta("needs", 0).count, null);
  assert.equal(markCount("4"), 4);
  assert.equal(markCount(-2), null);
  assert.equal(markCount(NaN), null);
});
t("sheet numbers read 00, 01 … 10; strings pass through (G-002)", () => {
  assert.equal(sheetNumber(0), "00");
  assert.equal(sheetNumber(3), "03");
  assert.equal(sheetNumber(12), "12");
  assert.equal(sheetNumber("G-002"), "G-002");
  assert.equal(sheetNumber(-1), "00");
});
t("checklist: an item counts only when done is strictly true; next is the first open item", () => {
  const items = [{ id: "a", done: true }, { id: "b", done: "yes" }, { id: "c", done: false, count: 23 }, { id: "d", done: true }];
  const p = checklistProgress(items);
  assert.equal(p.done, 2);
  assert.equal(p.total, 4);
  assert.equal(p.remaining, 2);
  assert.equal(p.fraction, 0.5);
  assert.equal(p.percent, 50);
  assert.equal(p.next.id, "b");
  assert.equal(p.complete, false);
  assert.equal(checklistSummary(items), "2 of 4 done");
});
t("checklist edge cases: empty, all done, junk input", () => {
  assert.deepEqual(checklistProgress([]), { done: 0, total: 0, remaining: 0, fraction: 0, percent: 0, next: null, complete: false });
  assert.equal(checklistProgress(null).total, 0);
  assert.equal(checklistProgress([null, { id: "x", done: true }]).total, 1);
  assert.equal(checklistSummary([]), "Nothing to set up");
  assert.equal(checklistSummary([{ done: true }, { done: true }]), "All 2 done");
  assert.equal(checklistSummary([{ done: true }]), "Done");
  assert.equal(checklistProgress([{ done: true }, { done: true }, { done: false }]).percent, 67);
});
t("delta words say what changed since review, never a bare 'updated'", () => {
  assert.equal(deltaLabel(2, ["takeoff moved 412 → 447 LF", "unit price changed"]),
    "Changed since reviewed: takeoff moved 412 → 447 LF; unit price changed");
  assert.equal(deltaLabel(1, "price changed", "sent"), "Changed since sent: price changed");
  assert.equal(deltaLabel(3), "Changed since reviewed: 3 changes");
  assert.equal(deltaLabel(1), "Changed since reviewed: 1 change");
  assert.equal(deltaLabel(null, ["  ", ""]), "Changed since reviewed");
});
t("stamps: teal for a decision in our favour, ink for sent, muted for lost; explicit tone wins", () => {
  assert.equal(stampTone("Reviewed"), "accent");
  assert.equal(stampTone("won"), "accent");
  assert.equal(stampTone("approved"), "accent");
  assert.equal(stampTone("sent"), "ink");
  assert.equal(stampTone("lost"), "muted");
  assert.equal(stampTone("lost", "needs"), "needs");
  assert.equal(stampTone("something"), "ink");
});
t("revision cloud: closed path of outward arcs whose ends land on the corners", () => {
  const d = cloudPath(180, 36, { pad: 8, scallop: 18 });
  assert.ok(d.startsWith("M8 8"));
  assert.ok(d.endsWith("Z"));
  const arcs = d.match(/A/g).length;
  assert.equal(arcs, 10 + 2 + 10 + 2);               // 180/18 = 10 per long edge, 36/18 = 2 per short edge
  for (const corner of ["188 8", "188 44", "8 44"]) assert.ok(d.includes(` ${corner}`), corner);
  assert.ok(/A\d+(\.\d+)? \d+(\.\d+)? 0 0 1 /.test(d), "sweep flag 1 (clockwise) so every arc bulges outward");
  assert.equal(cloudPath(0, 20), "");
  assert.equal(cloudPath(20, NaN), "");
  assert.equal(cloudPath(5, 5, { scallop: 18 }).match(/A/g).length, 4);   // a tiny box still closes, one arc per edge
});
t("cloud bulge: how far the scallops stand off — the pad must cover it", () => {
  const b = cloudBulge(18, 0.62);
  assert.ok(b > 4 && b < 5, String(b));
  assert.ok(cloudBulge(18, 0.5) > b, "a semicircle stands off further than a shallow arc");
});
t("roving focus wraps; Home/End jump; the other axis's arrows are ignored", () => {
  assert.equal(rovingIndex(0, "ArrowDown", 5), 1);
  assert.equal(rovingIndex(4, "ArrowDown", 5), 0);
  assert.equal(rovingIndex(0, "ArrowUp", 5), 4);
  assert.equal(rovingIndex(2, "Home", 5), 0);
  assert.equal(rovingIndex(2, "End", 5), 4);
  assert.equal(rovingIndex(2, "ArrowRight", 5), null);
  assert.equal(rovingIndex(1, "ArrowRight", 3, "horizontal"), 2);
  assert.equal(rovingIndex(0, "ArrowLeft", 3, "horizontal"), 2);
  assert.equal(rovingIndex(1, "ArrowDown", 3, "horizontal"), null);
  assert.equal(rovingIndex(-1, "ArrowDown", 3), 0);
  assert.equal(rovingIndex(0, "ArrowDown", 0), null);
  assert.equal(rovingIndex(0, "Enter", 3), null);
});
t("readiness tone: all checks pass → accent; any open → needs; none defined → muted", () => {
  assert.equal(readinessTone(7, 11), "needs");
  assert.equal(readinessTone(11, 11), "accent");
  assert.equal(readinessTone(0, 0), "muted");
});
t("due-date countdown in whole local days, in words", () => {
  const now = new Date(2026, 9, 31, 23, 50);
  assert.equal(daysUntil(new Date(2026, 10, 14, 0, 5), now), 14);
  assert.equal(daysUntil(new Date(2026, 9, 31, 8), now), 0);
  assert.equal(daysUntil(new Date(2026, 9, 29), now), -2);
  assert.equal(daysUntil("not a date", now), null);
  assert.equal(countdownWords(14), "in 14 days");
  assert.equal(countdownWords(1), "tomorrow");
  assert.equal(countdownWords(0), "today");
  assert.equal(countdownWords(-1), "1 day late");
  assert.equal(countdownWords(-3), "3 days late");
  assert.equal(countdownWords(null), "");
});

console.log(`\n${pass} passed`);
