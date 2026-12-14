// lib/sweepReview.js — the symbol count's one tally, per-match leave-out and plain reasons (UI rewrite 2026-10-30,
// audit #61): "7 found: 5 sure, 2 to check", a tile click can leave one match out, no "seed"/"segs"/"px"/% in the
// estimator's words.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { commitRows, commitCount, toggleMatch, toggleTag, answerQuestion, sweepTally, plainSweepReason, plainSweepRefusal, matchWord } from "../frontend/src/lib/sweepReview.js";
import { reviewedWork, discardLabel, worthConfirmingDiscard } from "../frontend/src/lib/sweepCommitTarget.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };
const sweep = (over = {}) => ({
  matches: [{ at: [1, 1] }, { at: [2, 2] }, { at: [3, 3] }, { at: [4, 4] }],
  withheld: [{ at: [5, 5], score: 0.71, reason: "matched 71% of the seed's linework (commit bar 92%) — missing the 31 px vertical" }, { at: [6, 6], score: 0.5 }],
  accepted: [], dismissed: [], excludedTags: [], seedCounted: true, ...over,
});

t("one tally: found = the boxed one + matches + questions; sure = what Keep writes unasked", () => {
  const s = sweepTally(sweep());
  assert.equal(s.text, "7 found: 5 sure, 2 to check");
  assert.equal(sweepTally(sweep({ accepted: [0] })).text, "7 found: 5 sure, 1 to check, 1 you added");
  assert.equal(sweepTally(sweep({ seedCounted: false, dismissed: [1] })).text, "6 found: 4 sure, 1 to check");
});
t("a match left out by its tile stays out of Keep, and comes back on a second click", () => {
  const s = toggleMatch(sweep(), 2);
  assert.deepEqual(s.removedMatches, [2]);
  assert.equal(commitRows(s).matches.length, 3);
  assert.equal(commitCount(s), 4);
  assert.equal(sweepTally(s).text, "7 found: 4 sure, 2 to check, 1 left out");
  assert.equal(commitCount(toggleMatch(s, 2)), 5);
});
t("reasons in plain words — never seed, segs, px or a percentage", () => {
  const plain = plainSweepReason(sweep().withheld[0].reason);
  assert.equal(plain, "Only part of it matches the one you boxed — a variant, or other lines cross it");
  for (const r of [plain, plainSweepReason("matches 80% of the seed under a 1.2× / 1.1× stretch and 4° shear (bar 1.15× / 3°)"),
    plainSweepReason("reproduces 90% of the seed but carries ~40% extra linework the seed lacks (bar 25%)"),
    plainSweepReason('the same outline without the seed\'s number "1" — look before counting it'),
    plainSweepReason("the same shape drawn in a different pen (lighter or darker) than the seed"),
    plainSweepReason("the same outline with a dark fill or shading the seed does not have"),
    plainSweepReason("the same shape drawn at 0.70x the seed's size"),
    plainSweepReason("")]) {
    assert.doesNotMatch(r, /seed|segs?\b|\bpx\b|%/);
  }
  assert.match(plainSweepReason('the marker geometry matches but carries no "W2" tag within its footprint'), /No tag next to it/);
  assert.equal(matchWord(0.9), "Close match"); assert.equal(matchWord(0.7), "Partial match"); assert.equal(matchWord(0.3), "Weak match");
});

t("the engine's refusals reach the estimator as what to do next", () => {
  assert.equal(plainSweepRefusal("No vector segments sit fully inside the seed rect — marquee tightly around one whole symbol instance (segments crossing the rect edge don't count as the symbol)."),
    "Nothing drawn sits wholly inside your box — box one whole symbol, a little larger than it.");
  assert.match(plainSweepRefusal("The seed rect holds 420 segments — that is a region, not one symbol instance. Marquee a single symbol."), /an area, not one symbol/);
  assert.doesNotMatch(plainSweepRefusal("something odd about the seed"), /seed/);
});

t("one source of truth: the panel's 'to check', the toast and the Dismiss wording all read the tally (screen recording 2026-12)", () => {
  // two questions, one answered, one match left out by its tag, the boxed one counted
  let s = sweep({ matches: [{ at: [1, 1], label: { label: "A" } }, { at: [2, 2], label: { label: "A" } }, { at: [3, 3], label: { label: "B" } }] });
  s = answerQuestion(toggleTag(s, "B"), "dismissed");
  const tally = sweepTally(s);
  assert.equal(tally.open, 1);
  assert.equal(tally.sure, 3);
  const w = reviewedWork(s);
  assert.equal(w.answers, s.withheld.length - tally.open, "answers = questions no longer to check");
  assert.equal(w.matches, tally.sure, "matches Dismiss would drop = the tally's sure");
  assert.equal(discardLabel(s), "Dismiss 3 matches + 1 answer");
  // the boxed one alone is no reviewed work: one Escape / one click still clears
  assert.equal(worthConfirmingDiscard(sweep({ matches: [], withheld: [] })), false);
  const panel = readFileSync(new URL("../frontend/src/components/SweepReviewPanel.jsx", import.meta.url), "utf8");
  assert.match(panel, /\{tally\.open\}\{" "\}\{tx\("to check"\)\}/, "the panel's to-check line is the tally's open count");
  assert.doesNotMatch(panel, /\{sweep\.withheld\.length\}\{" "\}\{tx\("to check"\)\}/);
  const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
  assert.doesNotMatch(canvas, /\{\{v1\}\} found: \{\{v2\}\} sure, \{\{length\}\} to check/, "the toast no longer counts on its own");
  assert.match(canvas, /const text = sweepTally\(staged\)\.text \+ notes;/, "the toast opens with the tally");
  assert.match(canvas, /const text = sweepTally\(sweepResult\)\.text \+ t\.notes;/, "and follows it as answers come in");
});
t("a new box never silently drops a reviewed sweep or a kept draft's answers", () => {
  const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
  const click = canvas.slice(canvas.indexOf('else if (tool === "sweep") {'), canvas.indexOf('else if ((tool === "image" || tool === "pin"))'));
  assert.ok(click.length > 200);
  assert.doesNotMatch(click, /if \(!sweepAnchor\) \{ setSweepResult\(null\); setSweepAnchor\(p\)/, "no one-line silent reset");
  assert.match(click, /if \(!sweepAnchor\) startSweepBox\(p\);/);
  const box = canvas.slice(canvas.indexOf("async function startSweepBox(p) {"), canvas.indexOf("// ── stitch align (OT #161 port)"));
  assert.match(box, /worthConfirmingDiscard\(sweepResult\)\) \{\s*const ok = await confirmDialog\([\s\S]{0,400}if \(!ok\) return;\s*clearSweep\(\);/, "a reviewed sweep is dropped only after the in-app confirm");
  assert.match(box, /draftAnswered\(kept\)\) \{\s*const ok = await confirmDialog\([\s\S]{0,500}if \(!ok\) \{[^}]*setSweepDraftReplace\(k\); return; \}\s*clearDraft\(/, "a kept draft with answers is replaced only after the confirm");
  assert.match(canvas, /data-sweep-draft-close/, "the Resume banner can be closed");
});
t("the numbered / lettered / size / fill / pen holds read in plain words", () => {
  assert.match(plainSweepReason('the same outline numbered "12" where the seed reads "3" — another keyed note or device in the same outline; count it under its own condition or confirm it is this one'), /numbered differently/);
  assert.match(plainSweepReason('the same outline lettered "EM" where the seed reads "WP" — another device in the same outline'), /lettered differently/);
  assert.match(plainSweepReason("the same outline without the seed's number \"3\" — another device in the same outline"), /without the number or letters/);
  assert.match(plainSweepReason("the same shape drawn at 1.25x the seed's size — a different size is usually a different symbol"), /different size/);
  assert.match(plainSweepReason("the same outline without the fill or shading the seed has — the plain version"), /filled or shaded differently/);
  assert.match(plainSweepReason("the same shape drawn in a different pen (lighter or darker) than the seed — existing vs new"), /lighter or darker/);
  for (const r of ['the same outline numbered "12" where the seed reads "3"', "the same shape drawn at 1.25x the seed's size"]) assert.doesNotMatch(plainSweepReason(r), /seed|segs?\b|\bpx\b|%/);
});

console.log(`\n${pass} passed`);
