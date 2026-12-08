// Node tests for lib/sweepTagHint.js — tag SUGGESTIONS around swept symbols.
// The rule under test is "prefer saying nothing over a wrong guess": one clear
// short code within a tight radius, else no hint; grouping is a partition of
// exactly what Commit writes; a grouped commit validates every group first.
// Run: node scripts/test_sweep_tag_hint.mjs   — exits non-zero on any failure.
import { NO_TAG, asTag, indexSpans, tagNear, annotateTagHints, hintedTarget, commitEntries, groupByTag,
  defaultGroupState, planGroupedCommit } from "../frontend/src/lib/sweepTagHint.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

// a 40 px symbol; text boxes in the same image px
const SEED = [[100, 100], [140, 140]];
const span = (str, x, y, w = 24, h = 10) => ({ str, x0: x, y0: y, x1: x + w, y1: y + h });

console.log("asTag");
{
  for (const t of ["SD-3", "RG-1", "EF-2", "SD3A", "(SD-3)", "sd-3,"]) ok(!!asTag(t), `${t} is a tag`);
  for (const t of ["101", "12x12", "4'-0\"", "400", "CFM", "A1.01", "A.1", "SUPPLY", "SD-3000", ""]) ok(!asTag(t), `${JSON.stringify(t)} is not a tag`);
  // numbers-only type tags split too (the screen recording, 2026-12): "3" and "3A" are two types, "12" a third
  for (const t of ["3", "12", "3A", "(3)"]) ok(!!asTag(t), `${t} is a tag`);
  ok(asTag("3") !== asTag("3A"), "3 and 3A are different tags");
  for (const t of ["3.5", "1/2", "123"]) ok(!asTag(t), `${JSON.stringify(t)} is not a tag`);
}

console.log("tagNear — the four fixtures");
{
  const at = [120, 120];
  // one clear tag just right of the symbol
  const one = indexSpans([span("SD-3", 145, 115), span("12x12", 145, 128)]);
  ok(tagNear(one, at, SEED) === "SD-3", "one clear tag → that tag", String(tagNear(one, at, SEED)));
  // two competing tags at the same distance: say nothing
  const two = indexSpans([span("SD-3", 145, 115), span("SD-4", 70, 115)]);
  ok(tagNear(two, at, SEED) === null, "two competing tags → no hint");
  // the same tag twice is still one tag
  const dup = indexSpans([span("SD-3", 145, 115), span("SD-3", 70, 115)]);
  ok(tagNear(dup, at, SEED) === "SD-3", "the same tag twice → that tag");
  // none
  const none = indexSpans([span("SUPPLY", 145, 115), span("400 CFM", 145, 128)]);
  ok(tagNear(none, at, SEED) === null, "no tag-shaped text → no hint");
  // far away: a tag 3 symbol sizes off is someone else's
  const far = indexSpans([span("SD-3", 260, 115)]);
  ok(tagNear(far, at, SEED) === null, "far-away tag → no hint");
  // reach is from the box edge, not the centre: a long span overlapping the radius counts
  const wide = indexSpans([span("EF-2", 175, 115, 120)]);
  ok(tagNear(wide, at, SEED) === "EF-2", "a span whose near edge is in range counts");
  ok(tagNear(one, at, null) === null && tagNear(null, at, SEED) === null, "no seed box / no index → no hint");
  // multi-token span: only the tag-shaped token
  const multi = indexSpans([span("SD-3 400 CFM", 145, 115, 70)]);
  ok(tagNear(multi, at, SEED) === "SD-3", "the tag token out of a longer span");
}

const sweep = () => ({
  key: "M-101.pdf", seedRect: SEED, seed: { center: [120, 120] }, seedCounted: true,
  matches: [{ at: [320, 120] }, { at: [520, 120] }, { at: [720, 120] }, { at: [920, 120] }],
  withheld: [{ at: [1120, 120], reason: "extra ink" }], accepted: [0], dismissed: [], excludedTags: [],
});
const spans = [
  span("SD-3", 145, 115), span("SD-3", 345, 115), span("SD-4", 545, 115),
  span("SD-3", 745, 115), span("SD-4", 690, 115),          // 720 has two competing tags
  span("SD-4", 1145, 115),                                   // the accepted question
];

console.log("annotateTagHints");
const s = annotateTagHints(sweep(), spans);
{
  ok(s.seedTagHint === "SD-3", "seed hint", String(s.seedTagHint));
  ok(s.matches.map((m) => m.tagHint).join(",") === "SD-3,SD-4,,", "per-match hints (ambiguous / tagless → null)", s.matches.map((m) => m.tagHint).join(","));
  ok(s.withheld[0].tagHint === "SD-4", "questions get hints too");
  ok(s.matches[0].at === sweep().matches[0].at || s.matches[0].at[0] === 320, "rows keep their own fields");
  ok(annotateTagHints(sweep(), []).seedTagHint === null, "no text layer → no hints");
}

const CONDS = [
  { id: "c1", finish_tag: "SD 3", trade: "mechanical", measure_kind: "count", params: {} },
  { id: "c2", finish_tag: "LVT-1", flooring_type: "lvt" },
  { id: "c3", finish_tag: "SD-9", trade: "mechanical", measure_kind: "area", params: {} },
];

console.log("hintedTarget");
{
  const t = hintedTarget("SD-3", CONDS, null);
  ok(t?.kind === "existing" && t.id === "c1" && t.suggested === "SD-3", "an existing count condition of that tag is preselected (tag identity)", JSON.stringify(t));
  const fb = { kind: "existing", id: "cX" };
  ok(hintedTarget("SD-4", CONDS, fb) === fb, "no matching condition: the active default stands");
  const n = hintedTarget("SD-4", CONDS, null);
  ok(n?.kind === "new" && n.name === "SD-4" && n.suggested === "SD-4", "nothing else: New count prefilled, marked suggested");
  ok(hintedTarget(null, CONDS, null) === null, "no hint, no guess");
  ok(hintedTarget("SD-9", CONDS, null)?.kind === "new", "an area-only condition of that tag is never preselected");
}

console.log("commitEntries / groupByTag");
{
  const e = commitEntries(s);
  ok(e.length === 6 && e[0].seed, "seed first, 4 matches, 1 accepted question", String(e.length));
  const g = groupByTag(e);
  ok(g.map((x) => `${x.tag || "-"}:${x.rows.length}`).join(" ") === "SD-3:2 SD-4:2 -:2", g.map((x) => `${x.tag || "-"}:${x.rows.length}`).join(" "));
  ok(g[g.length - 1].key === NO_TAG, "No clear tag always last");
  ok(g.reduce((n, x) => n + x.rows.length, 0) === e.length, "grouping neither adds nor drops a marker");
  const noSeed = commitEntries({ ...s, seedCounted: false });
  ok(noSeed.length === 5 && !noSeed[0].seed, "seed left out stays out");
}

console.log("defaultGroupState / planGroupedCommit");
{
  const g = groupByTag(commitEntries(s));
  const [sd3, sd4, none] = g;
  ok(defaultGroupState(sd3, CONDS).target.id === "c1", "tagged group → existing count condition of that tag");
  ok(defaultGroupState(sd4, CONDS).target.kind === "new" && defaultGroupState(sd4, CONDS).target.name === "SD-4", "tagged group → suggested new name");
  ok(defaultGroupState(none, CONDS).target === null, "No clear tag → the main target");
  const blocked = planGroupedCommit(g, {}, null, CONDS);
  ok(!blocked.ok && /^No clear tag:/.test(blocked.hint), "no main target and an untagged group: refused, naming the group", blocked.hint);
  const main = { kind: "existing", id: "c1" };
  const p = planGroupedCommit(g, {}, main, CONDS);
  ok(p.ok && p.plan.length === 3, "every group resolves");
  ok(p.ok && p.plan[2].resolved.cond?.id === "c1", "untagged group follows the main target");
  const skip = planGroupedCommit(g, { [NO_TAG]: { include: false, target: null } }, null, CONDS);
  ok(skip.ok && skip.plan.length === 2, "unticking the untagged group needs no main target");
  const bad = planGroupedCommit(g, { [sd4.key]: { include: true, target: { kind: "existing", id: "c2" } } }, main, CONDS);
  ok(!bad.ok && /^SD-4:/.test(bad.hint), "a group pointed at an area-only condition is refused", bad.hint);
  const off = Object.fromEntries(g.map((x) => [x.key, { include: false, target: null }]));
  ok(!planGroupedCommit(g, off, main, CONDS).ok, "everything unticked is refused");
}

// HVAC pass 2 (2026-11-21): one symbol serves S1-S4; signed out there is no text read, so the split can't run. Say so
// instead of offering a checkbox that quietly finds "No clear tag" everywhere.
{
  const { splitByTagNote } = await import("../frontend/src/lib/sweepTagHint.js");
  ok(splitByTagNote(true) === "Same symbol, several types: split by tag needs the Plan Indexer.", "locked: the note names the Plan Indexer", splitByTagNote(true));
  ok(splitByTagNote(false) === null, "unlocked: no note, the split checkbox stays");
}

console.log(failed ? `\n${failed} FAILED` : "\nall sweep tag hint tests passed");
process.exit(failed ? 1 : 0);
