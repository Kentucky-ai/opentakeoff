// lib/sweepReview.js — the symbol count's one tally, per-match leave-out and plain reasons (UI rewrite 2026-10-30,
// audit #61): "7 found: 5 sure, 2 to check", a tile click can leave one match out, no "seed"/"segs"/"px"/% in the
// estimator's words.
import assert from "node:assert/strict";
import { commitRows, commitCount, toggleMatch, sweepTally, plainSweepReason, plainSweepRefusal, matchWord } from "../frontend/src/lib/sweepReview.js";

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
    plainSweepReason("reproduces 90% of the seed but carries ~40% extra linework the seed lacks (bar 25%)"), plainSweepReason("")]) {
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

console.log(`\n${pass} passed`);
