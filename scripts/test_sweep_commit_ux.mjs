// Node tests for lib/sweepCommitTarget.js — where a reviewed symbol sweep
// lands and when discarding it needs a second Escape. Live report
// (2026-10-18): Commit refused for want of a condition, Escape then threw
// away 42 matches and 46 answered questions.
// Run: node scripts/test_sweep_commit_ux.mjs   — exits non-zero on any failure.
import { countableConditions, defaultTarget, resolveTarget, newCountInput, reviewedWork,
  worthConfirmingDiscard, discardLabel, countedMessage } from "../frontend/src/lib/sweepCommitTarget.js";
import { roleAllowed } from "../frontend/src/lib/measurePolicy.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

const LVT = { id: "c1", finish_tag: "LVT-1", flooring_type: "lvt" };
const BASE = { id: "c2", finish_tag: "CWB-1", flooring_type: "base" };
const CPT = { id: "c3", finish_tag: "CT-1", flooring_type: "ceramic" };
const SD = { id: "c4", finish_tag: "SD-3", trade: "mechanical", measure_kind: "count", params: {} };
const PAINT = { id: "c5", finish_tag: "PT-1", trade: "paint", measure_kind: "area", params: {} };
const OTHER_PKG = { id: "c6", finish_tag: "EF-2", trade: "mechanical", measure_kind: "count", params: {}, work_package_id: "wp-b" };
const all = [LVT, BASE, CPT, SD, PAINT, OTHER_PKG];

console.log("countableConditions");
{
  const ids = countableConditions(all).map((c) => c.id);
  ok(!ids.includes("c1") && !ids.includes("c2") && !ids.includes("c5"), "area/linear-only conditions are not offered", ids.join(","));
  ok(ids[0] === "c4", "explicit count conditions first", ids.join(","));
  ok(ids.includes("c3"), "an unrestricted flooring type stays countable (measure policy)");
  ok(!countableConditions(all, "wp-a").some((c) => c.id === "c6"), "another work package's condition is not offered");
  ok(countableConditions(all, "wp-b").some((c) => c.id === "c6"), "this package's condition is offered");
  // Pass 2 steel: a column count made under "structural steel" (work package structural-steel) while the active package
  // is still General. The estimator activated it on the rail; the sweep panel said "Choose a condition" and listed none.
  ok(countableConditions(all, "wp-a", "c6").some((c) => c.id === "c6"), "the ACTIVE condition is offered whatever its package");
  ok(!countableConditions(all, "wp-a", "c4").some((c) => c.id === "c6"), "naming another active condition does not open the other package");
  ok(!countableConditions(all, "wp-a", "c1").some((c) => c.id === "c1"), "an active area-only condition is still not offered (measure policy)");
}

console.log("defaultTarget");
{
  ok(defaultTarget(all, "c4")?.id === "c4", "active count condition is the default");
  ok(defaultTarget(all, "c1") === null, "active LVT (area-only) is no default — never a silent guess");
  ok(defaultTarget(all, "") === null, "no active condition, no default");
  ok(defaultTarget(all, "c6", "wp-a")?.id === "c6", "an active count condition in another work package is still the default");
  ok(defaultTarget(all, "c1", "wp-a") === null, "…but an active area-only one is not");
}

console.log("resolveTarget");
{
  ok(!resolveTarget(null, all).ok && resolveTarget(null, all).hint, "no target: refused with a hint");
  const e = resolveTarget({ kind: "existing", id: "c4" }, all);
  ok(e.ok && e.kind === "existing" && e.cond === SD, "existing count condition resolves");
  const lvt = resolveTarget({ kind: "existing", id: "c1" }, all);
  ok(!lvt.ok && /SF only/.test(lvt.hint), "area-only condition refused with its policy sentence", lvt.hint);
  ok(!resolveTarget({ kind: "existing", id: "gone" }, all).ok, "a deleted condition is refused");
  ok(!resolveTarget({ kind: "new", name: "   " }, all).ok, "blank new name refused");
  const n = resolveTarget({ kind: "new", name: "  SD-4 supply diffuser " }, all);
  ok(n.ok && n.kind === "new" && n.name === "SD-4 supply diffuser", "new name trimmed and minted");
  const dup = resolveTarget({ kind: "new", name: "sd 3" }, all);
  ok(dup.ok && dup.kind === "existing" && dup.cond === SD, "typed name of an existing count condition reuses it (tag identity)");
  const clash = resolveTarget({ kind: "new", name: "lvt1" }, all);
  ok(!clash.ok && /Pick another name/.test(clash.hint), "typed name of an area-only condition refused, not minted beside it", clash.hint);
  ok(!resolveTarget({ kind: "new", name: "x".repeat(121) }, all).ok, "over-long name refused");
}

console.log("newCountInput");
{
  const g = newCountInput("flooring", "wp-a");
  ok(g.trade === "general" && g.measure_kind === "count" && g.work_package_id === "wp-a", "flooring package mints a general count", JSON.stringify(g));
  ok(newCountInput("Electrical").trade === "electrical", "package trade carried, lower-cased");
  ok(newCountInput("").trade === "general", "no package → general");
  ok(roleAllowed({ finish_tag: "SD-3", ...g }, "count"), "the minted shape's own policy allows count");
  ok(!roleAllowed({ finish_tag: "SD-3", ...g }, "floor_area"), "…and only count");
}

console.log("discard guard");
{
  const empty = { matches: [], withheld: [{}, {}], accepted: [], dismissed: [] };
  ok(!worthConfirmingDiscard(empty), "nothing matched, nothing answered: one Escape clears (today's behaviour)");
  ok(!worthConfirmingDiscard(null), "no sweep: nothing to confirm");
  const reviewed = { matches: Array(11).fill({}), withheld: Array(46).fill({}), accepted: Array(30).fill(0).map((_, i) => i), dismissed: Array(16).fill(0).map((_, i) => 30 + i) };
  ok(worthConfirmingDiscard(reviewed), "matches + answers: confirm first");
  ok(worthConfirmingDiscard({ ...empty, dismissed: [0] }), "a single answer is worth confirming");
  const w = reviewedWork(reviewed);
  ok(w.matches === 11 && w.answers === 46, "counts matches and answers", JSON.stringify(w));
  ok(discardLabel(reviewed) === "Dismiss 11 matches + 46 answers", discardLabel(reviewed));
  ok(discardLabel(empty) === "Dismiss", "nothing reviewed: plain Dismiss");
  ok(discardLabel({ ...empty, matches: [{}] }) === "Dismiss 1 match", "singular");
  const across = { rows: [{ matches: [{}, {}] }, { matches: Array(20).fill({}) }] };
  ok(reviewedWork(reviewed, across).matches === 22, "cross-sheet list counts every sheet's matches");
}

console.log("countedMessage");
ok(countedMessage(42, "SD-3 supply diffuser") === "Counted 42 to SD-3 supply diffuser (⌘Z undoes).", countedMessage(42, "SD-3 supply diffuser"));

console.log(failed ? `\n${failed} FAILED` : "\nall sweep commit ux tests passed");
process.exit(failed ? 1 : 0);

// live 2026-10-21, public demo: CPTT-1 (carpet tile, type "unknown") was the active condition and a symbol sweep
// counted mechanical equipment into it. A floor finish is never a count target; the panel asks instead.
{
  const cptt = { id: "c9", finish_tag: "CPTT-1", flooring_type: "unknown" };
  ok(defaultTarget([cptt], "c9") === null, "an untyped floor finish is not the sweep's default target");
  ok(!resolveTarget({ kind: "existing", id: "c9" }, [cptt]).ok, "nor can it be picked as one");
}
