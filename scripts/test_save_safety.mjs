// Save safety (2026-09-27) — docs/design/SAVE_SAFETY.md.
//   1. a submitted / won / lost bid's estimate never moves on its own (lib/bidLock.js,
//      lib/autosend.js `locked`, lib/suggestions.js sendStatus `locked`);
//   2. a roll-spec change reaches the estimate, without re-flagging every carpet condition at
//      deploy (lib/dirty.js rollSetupUnsent / withRollBaseline / sendFingerprint).
import assert from "node:assert/strict";
import { autoSendKey, autoSendDecision } from "../frontend/src/lib/autosend.js";
import {
  conditionFingerprint, dirtyConditionIds, stampCommitted, rollSetupUnsent, withRollBaseline, sendFingerprint,
} from "../frontend/src/lib/dirty.js";
import { sendStatus } from "../frontend/src/lib/suggestions.js";
import { isBidLocked, isLockedError, lockedSaveConfirm, lockedSaveReceipt, LOCKED_BID_STATUSES } from "../frontend/src/lib/bidLock.js";
import { mergeServerDoc } from "../frontend/src/lib/annReconcile.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };

// ── 1. submitted bid — estimate locked ───────────────────────────────────────
t("the lock reads the same statuses as pipeline.LOCKED_BID_STATUSES, plus submitted_at", () => {
  assert.deepEqual(LOCKED_BID_STATUSES, ["submitted", "won", "lost", "awarded"]);
  for (const s of ["submitted", "won", "lost", "awarded", "Submitted"]) assert.equal(isBidLocked({ status: s }), true, s);
  for (const s of ["intake", "parsed", "in_review", "exported", ""]) assert.equal(isBidLocked({ status: s }), false, s);
  // a submitted record whose status was later edited still carries the date
  assert.equal(isBidLocked({ status: "in_review", submitted_at: "2026-09-14" }), true);
  // not loaded yet → unknown (null), which every caller treats as locked
  assert.equal(isBidLocked(null), null);
});

const clear = { hydrated: true, key: "k", lastKey: "", committing: false, reconcileOpen: false, gesture: false, saveState: "saved" };
t("the auto-send never fires on a locked bid, nor before the record says it is open", () => {
  assert.equal(autoSendDecision({ ...clear, locked: true }).go, false);
  assert.match(autoSendDecision({ ...clear, locked: true }).why, /estimate locked/);
  // the canvas passes `bidLocked !== false`: unknown (null) holds exactly like locked
  assert.equal(autoSendDecision({ ...clear, locked: null !== false }).go, false);
  assert.equal(autoSendDecision({ ...clear, locked: false }).go, true);
  // callers that predate the flag keep their behaviour
  assert.equal(autoSendDecision(clear).go, true);
});

t("a locked bid's status bar never says Saving…, and names what is held back", () => {
  const s = sendStatus({ owed: 5, locked: true });
  assert.equal(s.tone, "locked");
  assert.equal(s.text, "Submitted bid — estimate locked · 5 changes not in it");
  assert.equal(s.action, null);            // no one-click button: it is in ⋯, behind a confirm
  assert.match(s.detail, /Save to estimate…/);
  assert.equal(sendStatus({ owed: 0, locked: true }).text, "Submitted bid — estimate locked");
  assert.equal(sendStatus({ owed: 5, locked: false }).text, "Takeoff changed, not in the estimate yet");   // open bids unchanged
});

t("the confirm says what will change, and that a snapshot comes first", () => {
  const change = { bid_total_before: 46521.65, bid_total_after: 12963.03, finishes_moved: 2,
    finishes: [{ finish: "CPT-1", before: 20000, after: 5000 }, { finish: "LVT-1", before: 9000, after: 3000 }] };
  const txt = lockedSaveConfirm(change, ["CPT-1", "LVT-1"], "2026-09-27");
  assert.match(txt, /SUBMITTED/);
  assert.match(txt, /frozen bid keeps its saved total/);
  assert.match(txt, /Working estimate total: \$46,521\.65 → \$12,963\.03 \(−\$33,558\.62\)/);
  assert.match(txt, /CPT-1: \$20,000\.00 → \$5,000\.00/);
  assert.match(txt, /Conditions not yet in the estimate: CPT-1, LVT-1/);
  assert.match(txt, /snapshot "Before save to estimate \(submitted bid\) — 2026-09-27"/);
  assert.match(lockedSaveReceipt(change, { name: "Before save to estimate (submitted bid) — 2026-09-27" }),
    /estimate \$46,521\.65 → \$12,963\.03 · snapshot "Before save to estimate/);
});

t("a 423 from the server reads as the lock, not a failure", () => {
  assert.equal(isLockedError({ status: 423 }), true);
  assert.equal(isLockedError({ status: 500, detail: { code: "bid_locked" } }), true);
  assert.equal(isLockedError({ status: 500, message: "boom" }), false);
  assert.equal(isLockedError(null), false);
});

// ── 2. roll setup reaches the estimate ───────────────────────────────────────
const RS = { roll_width_ft: 12, roll_length_ft: 0, seam_allowance_in: 2, wall_overage_in: 3, doorway_overage_in: 1,
  direction: "auto", price_unit: "sy", pattern_repeat_length_in: 0, pattern_repeat_width_in: 0,
  pattern_match: "straight", pattern_match_scope: "all" };
const shapes = [{ id: "s1", condition_id: "cpt5", sheet_id: "a.pdf#1", measure_role: "floor_area", computed: { area_sf: 180, perimeter_lf: 54 } }];
// a carpet condition exactly as production stores it today: stamped before this rule existed
const legacy = (() => {
  const c = { id: "cpt5", finish_tag: "CPT-5", flooring_type: "carpet", multiplier: 1, roll_setup: { ...RS } };
  return { ...c, committed_fp: conditionFingerprint(c, shapes), committed_at: "2026-09-25T12:00:00Z" };
})();
// what the panel's checkbox does: TakeoffsPanel set({ one_piece_to_roll_width }) → updateCond
const tick = (c, patch) => ({ ...c, ...withRollBaseline(c, { roll_setup: { ...(c.roll_setup || RS), ...patch } }) });

t("deploy: a carpet condition stamped before the rule does NOT read unsent (no mass re-send)", () => {
  assert.equal(rollSetupUnsent(legacy), false);
  assert.deepEqual([...dirtyConditionIds([legacy], shapes)], []);
});

t("ticking one-piece on a clean carpet condition marks it unsent, and changes the auto-send key", () => {
  const before = autoSendKey(dirtyConditionIds([legacy], shapes), [legacy], shapes);
  const ticked = tick(legacy, { one_piece_to_roll_width: true });
  assert.deepEqual(ticked.committed_roll_setup, RS, "the spec the estimate was figured on is the baseline");
  assert.equal(rollSetupUnsent(ticked), true);
  assert.deepEqual([...dirtyConditionIds([ticked], shapes)], ["cpt5"]);
  assert.notEqual(autoSendKey(dirtyConditionIds([ticked], shapes), [ticked], shapes), before);
});

t("drop / stagger, repeat and width changes all count; unticking back to the baseline does not", () => {
  for (const patch of [{ pattern_match: "drop", pattern_drop_fraction: 0.25 }, { pattern_match: "stagger", pattern_drop_fraction: 0.5 },
    { pattern_repeat_length_in: 140.6 }, { pattern_repeat_width_in: 72 }, { roll_width_ft: 15 }]) {
    assert.equal(rollSetupUnsent(tick(legacy, patch)), true, JSON.stringify(patch));
  }
  const back = tick(tick(legacy, { one_piece_to_roll_width: true }), { one_piece_to_roll_width: undefined });
  // the baseline was stamped once (first change) and not moved by the second
  assert.deepEqual(back.committed_roll_setup, RS);
  const noKey = { ...back, roll_setup: { ...RS } };
  assert.equal(rollSetupUnsent(noKey), false);
});

t("a spec set on a condition that never had one is owed too (baseline null)", () => {
  const bare = { ...legacy, roll_setup: undefined };
  delete bare.roll_setup;
  const set = tick(bare, { one_piece_to_roll_width: false });
  assert.equal(set.committed_roll_setup, null);
  assert.equal(rollSetupUnsent(set), true);
});

t("the commit's stamp clears it; the next change is owed again", () => {
  const ticked = tick(legacy, { one_piece_to_roll_width: true });
  const [sent] = stampCommitted([ticked], shapes, [{ cond_ids: ["cpt5"] }], "now");
  assert.equal(rollSetupUnsent(sent), false);
  assert.deepEqual([...dirtyConditionIds([sent], shapes)], []);
  const again = tick(sent, { direction: "ns" });
  assert.equal(rollSetupUnsent(again), true);
});

t("key order inside the spec is not a change; a colour edit never touches the baseline", () => {
  const reordered = { ...legacy, committed_roll_setup: { ...RS }, roll_setup: Object.fromEntries(Object.entries(RS).reverse()) };
  assert.equal(rollSetupUnsent(reordered), false);
  const recoloured = { ...legacy, ...withRollBaseline(legacy, { color: "#f00" }) };
  assert.equal("committed_roll_setup" in recoloured, false);
});

t("a condition with no spec and no baseline is never stamped with one by a commit", () => {
  const lvt = { id: "lvt", finish_tag: "LVT-1", flooring_type: "lvt" };
  const [sent] = stampCommitted([lvt], [{ ...shapes[0], condition_id: "lvt" }], [{ cond_ids: ["lvt"] }], "now");
  assert.equal("committed_roll_setup" in sent, false);
});

t("the send fingerprint carries the spec; the committed fingerprint does not (production stamps hold)", () => {
  const ticked = tick(legacy, { one_piece_to_roll_width: true });
  assert.equal(conditionFingerprint(ticked, shapes), conditionFingerprint(legacy, shapes));
  assert.notEqual(sendFingerprint(ticked, shapes), sendFingerprint(legacy, shapes));
});

t("a spec the agent changed (roll endpoint) arrives with its baseline, so the canvas reads it unsent", () => {
  const server = { conditions: [{ ...legacy, roll_setup: { ...RS, one_piece_to_roll_width: true }, roll_setup_revision: "r2", committed_roll_setup: { ...RS } }], shapes };
  const local = { conditions: [{ ...legacy, roll_setup_revision: "r1" }], shapes, markups: [] };
  const merged = mergeServerDoc(local, server, { shapes: new Set(["s1"]), conditions: new Set(["cpt5"]), markups: new Set() });
  const c = (merged.conditions || merged.doc?.conditions || []).find((x) => x.id === "cpt5");
  assert.ok(c, "merged doc keeps the condition");
  assert.deepEqual(c.committed_roll_setup, RS);
  assert.equal(rollSetupUnsent(c), true);
});

console.log(`save safety: ${pass} passed`);
