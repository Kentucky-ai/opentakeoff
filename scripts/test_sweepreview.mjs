// Node tests for lib/sweepReview.js — the symbol-sweep review state the bar,
// the review panel and commitSweep all read. What Commit writes must be the
// number the button shows, whatever the estimator untick, accepted or skipped.
// Run: node scripts/test_sweepreview.mjs   — exits non-zero on any failure.
import { NO_LABEL, commitRows, commitCount, answerQuestion, nextOpen, toggleQuestion, toggleTag, tagGroups,
  questionState, matchTag, fromWorker, markCounted, alreadyCounted, sweepTally, symbolRadius, notYetCounted,
  isLowConfidenceQuestion, dismissAllOpen, dismissLowConfidenceOpen, onlyTag, sweepFilterSummary } from "../frontend/src/lib/sweepReview.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

const L = (label) => ({ label, via: "adjacent", distance_px: 10 });
const at = (x) => ({ at: [x, 0], score: 1, rotation: 0, mirrored: false });
const base = () => ({
  matches: [{ ...at(10), label: L("P-7") }, { ...at(20), label: L("P-7") }, { ...at(30), label: L("P-6") }, at(40)],
  withheld: [{ ...at(50), score: 0.8 }, { ...at(60), score: 0.8 }, { ...at(70), score: 0.8 }],
  accepted: [], dismissed: [], qIndex: 0, excludedTags: [], seedCounted: true,
});

console.log("commit arithmetic");
{
  const s = base();
  ok(commitCount(s) === 5, "seed + every match, no questions", String(commitCount(s)));
  const off = toggleTag(s, "P-6");
  ok(commitCount(off) === 4 && commitRows(off).excluded === 1, "an untick'd label leaves its matches out");
  const off2 = toggleTag(off, NO_LABEL);
  ok(commitCount(off2) === 3, "'no label' is a tag like any other");
  ok(commitCount(toggleTag(off, "P-6")) === 5, "ticking it again brings them back");
  ok(commitCount({ ...s, seedCounted: false }) === 4, "seed left out");
  const acc = answerQuestion(s, "accepted");
  ok(commitCount(acc) === 6 && commitRows(acc).accepted[0] === s.withheld[0], "an accepted question commits");
  const dis = answerQuestion(s, "dismissed");
  ok(commitCount(dis) === 5, "a dismissed question does not");
}

console.log("walking the questions");
{
  let s = base();
  s = answerQuestion(s, "accepted");
  ok(s.qIndex === 1 && questionState(s, 0) === "accepted", "accept moves to the next open question");
  s = answerQuestion(s, "dismissed");
  ok(s.qIndex === 2 && questionState(s, 1) === "dismissed", "dismiss moves on too");
  ok(nextOpen(s, 2, 1) === 2 && nextOpen(s, 2, -1) === 2, "with one open question left, the walk stays on it");
  s = answerQuestion(s, "accepted");
  ok(questionState(s, 2) === "accepted" && s.qIndex === 2, "the last answer leaves the index where it was");
  ok(answerQuestion(s, "dismissed") === s, "an answered question is not re-answered by the keyboard");
  const w = base();
  ok(nextOpen(w, 0, -1) === 2 && nextOpen(w, 2, 1) === 0, "←/→ wrap around");
}

console.log("clicking a ring");
{
  let s = toggleQuestion(base(), 1);
  ok(questionState(s, 1) === "accepted" && s.qIndex === 1, "a click accepts and selects");
  s = toggleQuestion(s, 1);
  ok(questionState(s, 1) === "open", "a second click takes it back");
  s = toggleQuestion(answerQuestion({ ...base(), qIndex: 2 }, "dismissed"), 2);
  ok(questionState(s, 2) === "accepted", "a dismissed one comes back as accepted, never both");
}

console.log("label groups");
{
  const g = tagGroups(base());
  ok(g[0].tag === "P-7" && g[0].n === 2 && g.length === 3, "largest group first", JSON.stringify(g));
  // the exact-block path carries only the aligned labels array
  const exact = { ...base(), matches: [at(1), at(2)], labels: [L("FD"), L("FD"), null] };
  ok(matchTag(exact, 0) === "FD" && matchTag(exact, 1) === NO_LABEL, "the aligned labels array names exact-path matches");
}

console.log("fromWorker");
{
  const r = fromWorker({
    ok: true, seed: { center: [1, 2], segments: 6, length_px: 120, label: L("P-7") },
    matches: [{ ...at(10), label: L("P-7") }], questions: [{ ...at(20), label: null, readings: 2, state: "open" }],
    complete: false, considered: 900, dropped: 12,
  });
  ok(r.labels[0].label === "P-7" && r.labels[1].label === "P-7" && r.labels[2] === null, "labels aligned");
  ok(r.complete === false && r.candidates.dropped === 12 && r.candidates.considered === 900, "an incomplete count stays incomplete");
  ok(r.withheld[0].readings === 2 && !("state" in r.withheld[0]), "readings kept, worker state dropped");
}

console.log("already counted (e2e 2026-11-20: hand counts, then a sweep, then the bid gate held three double counts)");
{
  // six fixtures: the boxed one at x=0 and five matches; three of the six already carry a count marker (any condition)
  const s0 = { seed: { center: [0, 0] }, matches: [10, 20, 30, 40, 50].map(at), withheld: [{ ...at(60), score: 0.8 }],
    accepted: [], dismissed: [], qIndex: 0, excludedTags: [], seedCounted: true };
  const marks = [[0.5, 0.3], [20.2, -0.4], [49.6, 0.2], [400, 400]];        // on the seed, match 1 and match 4; one elsewhere
  const s = markCounted(s0, marks, symbolRadius([[-2, -2], [2, 2]]));
  ok(JSON.stringify(s.counted) === JSON.stringify({ seed: true, matches: [1, 4], withheld: [] }), "the seed and two matches are on existing markers");
  ok(alreadyCounted(s) === 3 && commitCount(s) === 3, "6 found, 3 already counted, Keep writes 3", `${alreadyCounted(s)} ${commitCount(s)}`);
  const r = commitRows(s);
  ok(!r.seed && r.matches.map((m) => m.at[0]).join() === "10,30,40", "the boxed one and the counted matches are left out");
  const t = sweepTally(s);
  ok(t.found === 7 && t.counted === 3 && /3 already counted/.test(t.text), "the tally says so", t.text);
  const again = { ...s, recount: true };
  ok(commitCount(again) === 6 && commitRows(again).seed && !/already counted/.test(sweepTally(again).text) && sweepTally(again).counted === 3,
    "count them again: all six, the option still offered");
  const acc = markCounted({ ...s0, withheld: [{ ...at(60), score: 0.8 }], accepted: [0] }, [[60, 0]], 2);
  ok(alreadyCounted(acc) === 1 && commitRows(acc).accepted.length === 0, "an accepted near-match already counted is left out too");
  ok(markCounted(s0, [], 2).counted.matches.length === 0 && commitCount(markCounted(s0, [], 2)) === 6, "nothing counted yet: everything kept");
  ok(symbolRadius(null) === 8 && symbolRadius([[0, 0], [1, 1]]) === 4 && symbolRadius([[0, 0], [30, 10]]) === 15, "radius: half the boxed symbol's larger side, at least 4 px");
  ok(notYetCounted([at(10), at(20)], [[20, 1]], 2).map((m) => m.at[0]).join() === "10", "cross-sheet: per sheet, the counted ones drop");
}

console.log("bulk review controls & filter summary");
{
  const s0 = {
    ...base(),
    withheld: [
      { ...at(50), score: 0.90 },                    // close match
      { ...at(60), score: 0.78 },                    // low confidence (<0.85)
      { ...at(70), score: 0.93, hold: "bounds" },    // low confidence (bounds)
      { ...at(80), score: 0.95, extra: 0.55 },       // low confidence (heavy extra)
    ],
    accepted: [0],
  };
  ok(!isLowConfidenceQuestion(s0.withheld[0]) && isLowConfidenceQuestion(s0.withheld[1]) && isLowConfidenceQuestion(s0.withheld[2]) && isLowConfidenceQuestion(s0.withheld[3]),
    "classifies close vs low-confidence questions");
  const sLow = dismissLowConfidenceOpen({ ...s0, accepted: [] });
  ok(questionState(sLow, 0) === "open" && questionState(sLow, 1) === "dismissed" && questionState(sLow, 2) === "dismissed" && questionState(sLow, 3) === "dismissed",
    "dismissLowConfidenceOpen dismisses only low-confidence items and leaves close match open");
  const sAll = dismissAllOpen(s0);
  ok(questionState(sAll, 0) === "accepted" && questionState(sAll, 1) === "dismissed" && questionState(sAll, 2) === "dismissed" && questionState(sAll, 3) === "dismissed",
    "dismissAllOpen dismisses all open items while preserving already-accepted ones");
  const sOnly = onlyTag(base(), "P-7");
  ok(commitCount(sOnly) === 3 && sOnly.excludedTags.includes("P-6") && sOnly.excludedTags.includes(NO_LABEL),
    "onlyTag isolates one drawn tag in a single click");
  const r = fromWorker({
    ok: true, seed: { center: [1, 2], segments: 6, length_px: 120, word: "1", label: null },
    matches: [at(10)], questions: [], complete: true, considered: 100, dropped: 0,
    filtered_lettering: { count: 12, seed: "1", labels: { "2": 5, "3": 4, "4": 3 } },
    filtered_interior: 2, suppressed_low_confidence: 80,
  });
  const notes = sweepFilterSummary(r);
  ok(notes.length === 3 && /12/.test(notes[0]) && /\(2, 3, 4\)/.test(notes[0]) && /2/.test(notes[1]) && /80/.test(notes[2]),
    "sweepFilterSummary produces clear plain-English lines", JSON.stringify(notes));
}

console.log(failed ? `\n${failed} FAILED` : "\nall sweepreview tests passed");
process.exit(failed ? 1 : 0);
