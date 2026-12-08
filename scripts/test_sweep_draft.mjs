// Node tests for lib/sweepDraft.js — a reviewed symbol sweep survives a
// reload as a per-browser draft: serialise / validate / expiry / source
// change, and storage wrappers that never throw.
// Run: node scripts/test_sweep_draft.mjs   — exits non-zero on any failure.
import { DRAFT_TTL_MS, DRAFT_MAX_CHARS, draftKey, validSweep, serialiseDraft, parseDraft, draftSummary,
  saveDraft, loadDraft, clearDraft, hideDraft, draftAnswered } from "../frontend/src/lib/sweepDraft.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

const memStore = () => {
  const m = new Map();
  return { m, getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) };
};
const throwing = { getItem() { throw new Error("SecurityError"); }, setItem() { throw new Error("QuotaExceeded"); }, removeItem() { throw new Error("nope"); } };

const KEY = "M-101.pdf#2";
const sweep = () => ({
  key: KEY, seed: { center: [10, 10] }, seedRect: [[0, 0], [20, 20]], seedCounted: true,
  matches: [{ at: [50, 50], score: 0.97 }, { at: [90, 50], score: 0.95, tagHint: "SD-3" }],
  withheld: [{ at: [130, 50], score: 0.8 }, { at: [170, 50], score: 0.8 }],
  accepted: [0], dismissed: [1], qIndex: 0, excludedTags: [], splitByTag: true, groupState: { SD3: { include: true, target: { kind: "new", name: "SD-3" } } },
});
const T0 = 1_760_000_000_000;
const args = { projectId: "p1", sheetKey: KEY, sha: "abc", now: T0 };

console.log("validSweep");
{
  ok(validSweep(sweep()), "a staged review is valid");
  ok(!validSweep(null) && !validSweep({}), "nothing / empty is not");
  ok(!validSweep({ ...sweep(), accepted: [5] }), "an answer pointing past the questions is not");
  ok(!validSweep({ ...sweep(), matches: [{ at: ["x", 1] }] }), "a match without a point is not");
  ok(!validSweep({ ...sweep(), seed: null }), "no seed is not");
}

console.log("serialise / parse round trip");
{
  const text = serialiseDraft({ ...args, sweep: sweep(), extra: { targetPick: { kind: "new", name: "SD-3 supply diffuser" } } });
  ok(typeof text === "string", "serialises");
  const r = parseDraft(text, args);
  ok(r.ok, "parses back", r.why);
  ok(r.ok && r.draft.sweep.accepted[0] === 0 && r.draft.sweep.dismissed[0] === 1, "answers survive");
  ok(r.ok && r.draft.sweep.groupState.SD3.target.name === "SD-3" && r.draft.sweep.splitByTag, "grouping state survives");
  ok(r.ok && r.draft.extra.targetPick.name === "SD-3 supply diffuser", "chosen target/name survives");
  ok(r.ok && r.draft.sweep.matches[1].tagHint === "SD-3", "hints survive");
  ok(serialiseDraft({ ...args, sweep: { ...sweep(), matches: [], accepted: [], dismissed: [] } }) === null, "nothing reviewed: nothing kept");
  ok(serialiseDraft({ ...args, sheetKey: "other.pdf", sweep: sweep() }) === null, "a review of another sheet is not filed under this one");
  const huge = { ...sweep(), matches: Array.from({ length: 20000 }, (_, i) => ({ at: [i, i], score: 0.9, pad: "x".repeat(40) })) };
  ok(serialiseDraft({ ...args, sweep: huge }) === null, `over ${DRAFT_MAX_CHARS} chars is not kept`);
}

console.log("parse refusals");
{
  const text = serialiseDraft({ ...args, sweep: sweep() });
  ok(parseDraft(null, args).why === "missing", "missing");
  ok(parseDraft("{nope", args).why === "corrupt", "corrupt JSON");
  ok(parseDraft(JSON.stringify({ v: 99 }), args).why === "corrupt", "unknown version");
  ok(parseDraft(text, { ...args, sha: "def" }).why === "source_changed", "the sheet's file changed (sha) → dropped");
  ok(parseDraft(text, { ...args, now: T0 + DRAFT_TTL_MS + 1 }).why === "expired", "older than 7 days → dropped");
  ok(parseDraft(text, { ...args, now: T0 + DRAFT_TTL_MS - 1000 }).ok, "just under 7 days still offered");
  ok(parseDraft(text, { ...args, projectId: "p2" }).why === "mismatch", "another project's draft is not offered");
  ok(parseDraft(text, { ...args, sheetKey: "M-101.pdf" }).why === "mismatch", "another sheet's draft is not offered");
}

console.log("storage wrappers");
{
  const st = memStore();
  ok(saveDraft(st, { ...args, sweep: sweep() }) && st.m.has(draftKey("p1", KEY)), "saved under project+sheet");
  ok(loadDraft(st, args)?.sweep.matches.length === 2, "loaded back");
  ok(loadDraft(st, { ...args, sha: "changed" }) === null && !st.m.has(draftKey("p1", KEY)), "a stale draft is removed on load");
  saveDraft(st, { ...args, sweep: sweep() });
  saveDraft(st, { ...args, sweep: { ...sweep(), matches: [], accepted: [], dismissed: [] } });
  ok(!st.m.has(draftKey("p1", KEY)), "saving an empty review clears the old draft");
  saveDraft(st, { ...args, sweep: sweep() });
  clearDraft(st, "p1", KEY);
  ok(!st.m.has(draftKey("p1", KEY)), "clearDraft removes it");
  let threw = false;
  try {
    ok(saveDraft(throwing, { ...args, sweep: sweep() }) === false, "a throwing setItem → false");
    ok(loadDraft(throwing, args) === null, "a throwing getItem → null");
    clearDraft(throwing, "p1", KEY);
    ok(saveDraft(null, { ...args, sweep: sweep() }) === false && loadDraft(null, args) === null, "no storage at all → quiet no-op");
  } catch { threw = true; }
  ok(!threw, "storage failures never throw");
}

console.log("another review's answers are kept, never overwritten (the screen recording, 2026-12)");
{
  const st = memStore();
  const old = { ...sweep(), reviewId: "a" };
  ok(saveDraft(st, { ...args, sweep: old }), "the first review's draft is saved");
  const fresh = { ...sweep(), reviewId: "b", accepted: [], dismissed: [] };
  ok(saveDraft(st, { ...args, sweep: fresh }) === false, "a new sweep of the same sheet does not write over it");
  ok(saveDraft(st, { ...args, sweep: { ...fresh, matches: [] } }) === false, "…nor clear it with an empty review");
  ok(draftAnswered(loadDraft(st, args)) === 2 && loadDraft(st, args).sweep.reviewId === "a", "the old answers are still there");
  ok(saveDraft(st, { ...args, sweep: { ...old, accepted: [0, 1], dismissed: [] } }), "the same review keeps saving");
  clearDraft(st, "p1", KEY);
  ok(saveDraft(st, { ...args, sweep: fresh }) && loadDraft(st, args).sweep.reviewId === "b", "once replaced (cleared), the new one saves");
}

console.log("hideDraft — the banner's close keeps the draft");
{
  const st = memStore();
  saveDraft(st, { ...args, sweep: sweep() });
  ok(hideDraft(st, "p1", KEY), "hidden");
  const d = loadDraft(st, { ...args, now: T0 + 1000 });
  ok(d && d.hidden === true && draftAnswered(d) === 2, "still loadable, answers intact, marked hidden");
  ok(parseDraft(st.getItem(draftKey("p1", KEY)), { ...args, now: T0 + DRAFT_TTL_MS + 1 }).why === "expired", "and it lasts as long as the draft did (7 days)");
  saveDraft(st, { ...args, sweep: sweep() });
  ok(!loadDraft(st, args).hidden, "resumed and saved again: offered again");
  ok(hideDraft(memStore(), "p1", KEY) === false && hideDraft(throwing, "p1", KEY) === false, "nothing to hide / no storage: false, never throws");
}

console.log("draftSummary");
ok(draftSummary({ sweep: sweep() }) === "Unfinished symbol sweep (2 matches, 2 answered)", draftSummary({ sweep: sweep() }));

console.log(failed ? `\n${failed} FAILED` : "\nall sweep draft tests passed");
process.exit(failed ? 1 : 0);
