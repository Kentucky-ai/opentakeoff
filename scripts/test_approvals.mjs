// Node tests for the approval-seal command layer (lib/approvals.js) — the
// pure apply dispatchApproval drives, and the second family riding the
// canvas's shared undo/redo stacks. Asserts the load-bearing invariants: every
// command's inverse restores the input array DEEP-EQUAL (order included),
// unknown types and unknown actors throw (the policy-table contract), the load
// gate drops junk without wedging the render loop, and the ink/pencil tally
// reaches the takeoff report.
//
// Ported from OpenTakeoff's approvals suite, adapted: no store round-trip here
// (this app persists through the annotations PUT, not IndexedDB — the payload
// shape is asserted as plain JSON instead), and the report-integration test is
// Premium-only, standing in for OT's marked-set cover assertion since this app
// writes no PDF.
// Run: node scripts/test_approvals.mjs   — exits non-zero on any failure.
import {
  applyApprovalCommand, sanitizeApprovals, approvalTally, approvalInk,
  APPROVAL_POLICY, APPROVAL_ACTORS, APPROVAL_R,
} from "../frontend/src/lib/approvals.js";
import { reportJson } from "../frontend/src/lib/totals.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
// Key-order-insensitive compare. `add` rebuilds a record as {id, ts, ...rest}
// to mint the two stamped fields, so a caller that supplied its own id/ts gets
// the same VALUES back in a different key order — deep-equal, not
// stringify-equal. OT's suite got this free from assert.deepEqual; this suite's eq
// is JSON.stringify, so the round-trip assertions (which compare objects
// carried through verbatim, order intact) keep using eq and only the re-spread
// case uses this.
const canon = (v) => (Array.isArray(v) ? v.map(canon)
  : v && typeof v === "object" ? Object.fromEntries(Object.keys(v).sort().map((k) => [k, canon(v[k])]))
  : v);
const deepEq = (a, b) => eq(canon(a), canon(b));
const throws = (fn, re, name) => {
  try { fn(); failed++; console.error(`  ✗ ${name} (did not throw)`); }
  catch (e) { ok(re.test(e.message), name, e.message); }
};

const seal = (over = {}) => ({
  id: "apr-a", actor: "estimator", ts: "2026-08-02T00:00:00.000Z",
  sheet_id: "plan.pdf#1", at: [0.5, 0.5], ...over,
});

console.log("add");
{
  const { approvals, inverse } = applyApprovalCommand([], {
    type: "add",
    approvals: [{ actor: "estimator", sheet_id: "plan.pdf#1", at: [0.25, 0.75], shape_id: "shp-1" }],
  });
  const a = approvals[0];
  ok(approvals.length === 1, "appends one record");
  ok(/^apr-/.test(a.id), "mints an apr- prefixed id", a.id);
  ok(!Number.isNaN(Date.parse(a.ts)), "mints a parseable ts", a.ts);
  ok(a.actor === "estimator" && a.shape_id === "shp-1", "caller fields carry through");
  ok(eq(a.at, [0.25, 0.75]), "the click point survives verbatim");
  ok(eq(inverse, { type: "delete", ids: [a.id] }), "inverse is the matching delete");

  const kept = applyApprovalCommand([], { type: "add", approvals: [seal()] });
  ok(deepEq(kept.approvals, [seal()]), "a caller-provided id/ts is kept verbatim (no re-mint)",
    JSON.stringify(kept.approvals));

  throws(() => applyApprovalCommand([], { type: "add", approvals: [{ actor: "intern", sheet_id: "p#1", at: [0, 0] }] }),
    /Unknown approval actor/, "refuses an unknown actor before anything mints");
  ok(eq(APPROVAL_ACTORS, ["estimator", "agent"]), "the actor set is exactly estimator + agent");

  const machine = applyApprovalCommand([], { type: "add", approvals: [{ actor: "agent", sheet_id: "plan.pdf#2", at: [0.1, 0.2] }] });
  ok(machine.approvals[0].actor === "agent", "agent verdicts are first-class records of the same family");
}

console.log("delete + the undo round-trip");
{
  const input = [seal({ id: "apr-a" }), seal({ id: "apr-b", actor: "agent" }), seal({ id: "apr-c" })];
  const del = applyApprovalCommand(input, { type: "delete", ids: ["apr-b"] });
  ok(eq(del.approvals.map((a) => a.id), ["apr-a", "apr-c"]), "removes the targeted record");
  const undo = applyApprovalCommand(del.approvals, del.inverse);
  ok(eq(undo.approvals, input), "a middle delete's inverse restores the ORIGINAL array, order included",
    JSON.stringify(undo.approvals.map((a) => a.id)));
  const redo = applyApprovalCommand(undo.approvals, undo.inverse);
  ok(eq(redo.approvals, del.approvals), "redo-of-undo lands exactly where the delete did");

  const one = [seal({ id: "apr-a" })];
  const add = applyApprovalCommand(one, { type: "add", approvals: [{ actor: "agent", sheet_id: "p#1", at: [0, 0] }] });
  ok(eq(applyApprovalCommand(add.approvals, add.inverse).approvals, one), "add → undo returns the input array");

  const frozen = JSON.stringify(one);
  applyApprovalCommand(one, { type: "add", approvals: [{ actor: "agent", sheet_id: "p#1", at: [0, 0] }] });
  applyApprovalCommand(one, { type: "delete", ids: ["apr-a"] });
  ok(JSON.stringify(one) === frozen, "input arrays are never mutated");
}

console.log("replace + the policy gate");
{
  const rep = applyApprovalCommand([seal()], { type: "replace", approvals: [seal({ id: "apr-z" })] });
  ok(eq(rep.approvals.map((a) => a.id), ["apr-z"]), "replace swaps the whole array");
  ok(rep.inverse === null, "replace is the hydrate non-edit — inverse null, never recorded");
  ok(eq(applyApprovalCommand([seal()], { type: "replace", approvals: undefined }).approvals, []), "a non-array replace loads as []");

  throws(() => applyApprovalCommand([], { type: "stamp" }), /Unknown approval command type/,
    "an unknown command type throws — APPROVAL_POLICY is the gate");
  ok(["add", "delete", "replace"].every((t) => t in APPROVAL_POLICY), "every dispatched type has a policy entry");
}

console.log("load gate");
{
  ok(eq(sanitizeApprovals(undefined), []), "undefined loads as []");
  ok(eq(sanitizeApprovals({ length: 2 }), []), "an array-like non-array loads as []");
  const good = seal({ future_field: "kept" });
  const out = sanitizeApprovals([
    good,
    null,
    "apr-x",
    seal({ id: "" }),                              // no id
    seal({ id: "apr-2", actor: "intern" }),        // unknown actor
    seal({ id: "apr-3", sheet_id: 7 }),            // bad sheet key
    seal({ id: "apr-4", at: [0.1] }),              // bad point
    seal({ id: "apr-5", at: [0.1, NaN] }),         // non-finite point
    seal({ actor: "agent" }),                      // duplicate id — first wins
  ]);
  ok(eq(out, [good]), "junk drops, the valid record survives with unknown fields intact", JSON.stringify(out));
}

console.log("tally + ink");
{
  ok(eq(approvalTally([]), { estimator: 0, agent: 0 }), "the tally is zero-filled");
  ok(eq(approvalTally(undefined), { estimator: 0, agent: 0 }), "a non-array tallies as zeroes");
  ok(eq(approvalTally([seal(), seal({ id: "apr-b", actor: "agent" }), seal({ id: "apr-c" })]),
    { estimator: 2, agent: 1 }), "counts by actor");
  for (const dark of [false, true]) {
    ok(approvalInk("estimator", dark) !== approvalInk("agent", dark),
      `the two actors read in DIFFERENT inks (${dark ? "dark" : "light"})`);
  }
  ok(APPROVAL_R > 0 && APPROVAL_R < 0.1, "a seal, not a poster");
}

console.log("payload + report");
{
  // the annotations doc is plain JSON over the wire — a seal must survive the
  // stringify/parse the PUT and the autosave put it through, unchanged
  const payload = { units: "imperial", shapes: [], markups: [], approvals: [seal(), seal({ id: "apr-b", actor: "agent" })] };
  ok(eq(JSON.parse(JSON.stringify(payload)).approvals, payload.approvals), "seals round-trip the annotations payload verbatim");

  const rep = reportJson({
    projectName: "Test", rows: [], bySheet: [], scaleInfo: [],
    approvals: [seal(), seal({ id: "apr-b", actor: "agent", shape_id: "shp-9" })],
    sheetLabel: (k) => `Sheet ${k}`,
  });
  ok(eq(rep.approvals.tally, { estimator: 1, agent: 1 }), "the report carries the ink/pencil split");
  ok(rep.approvals.register.length === 2, "the report carries a register row per seal");
  ok(rep.approvals.register[0].sheet === "Sheet plan.pdf#1", "register rows resolve the sheet display name");
  ok(rep.approvals.register[1].shape_id === "shp-9", "a shape-targeted seal reports what it approved");
  ok(rep.approvals.register[0].shape_id === null, "a sheet-point seal reports a null shape_id, not a missing key");

  const bare = reportJson({ projectName: "Test", rows: [], bySheet: [], scaleInfo: [] });
  ok(eq(bare.approvals, { tally: { estimator: 0, agent: 0 }, register: [] }),
    "a never-sealed project still emits the keys (no shape-shifting schema)", JSON.stringify(bare.approvals));
}

console.log(failed ? `\n${failed} FAILED` : "\nall passed");
process.exit(failed ? 1 : 0);
