// lib/autosend.js — does the canvas send for the estimator, and only when it should?
import assert from "node:assert/strict";
import { autoSendKey, autoSendDecision, autoSendReceipt, commitTotals, AUTO_SEND_SETTLE_MS, leaveSendFingerprints } from "../frontend/src/lib/autosend.js";
import { conditionFingerprint } from "../frontend/src/lib/dirty.js";
import { dirtyConditionIds, stampCommitted } from "../frontend/src/lib/dirty.js";

const shp = (id, cond, over = {}) => ({
  id, condition_id: cond, sheet_id: "p.pdf#1", measure_role: "floor_area",
  computed: { area_sf: 100, perimeter_lf: 40 }, ...over,
});
const cond = (id, over = {}) => ({ id, finish_tag: id.toUpperCase(), flooring_type: "carpet_tile", multiplier: 1, ...over });

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };
const clear = { hydrated: true, key: "k", lastKey: "", committing: false, reconcileOpen: false, gesture: false, saveState: "saved" };

// ── the key: "this exact unsent work" ───────────────────────────────────────
t("no unsent work → empty key", () => {
  const cs = [cond("c1")], ss = [shp("s1", "c1")];
  const stamped = stampCommitted(cs, ss, [{ cond_ids: ["c1"] }], "now");
  assert.equal(autoSendKey(dirtyConditionIds(stamped, ss), stamped, ss), "");
});

t("a traced room changes the key; a colour change does not", () => {
  const cs = [cond("c1")], ss = [shp("s1", "c1")];
  const k1 = autoSendKey(dirtyConditionIds(cs, ss), cs, ss);
  const k2 = autoSendKey(dirtyConditionIds(cs, [...ss, shp("s2", "c1")]), cs, [...ss, shp("s2", "c1")]);
  assert.notEqual(k1, k2);
  const recoloured = [{ ...cs[0], color: "#f00" }];
  assert.equal(autoSendKey(dirtyConditionIds(recoloured, ss), recoloured, ss), k1);
});

t("key is order-independent across conditions", () => {
  const cs = [cond("c1"), cond("c2")], ss = [shp("s1", "c1"), shp("s2", "c2")];
  const a = autoSendKey(new Set(["c1", "c2"]), cs, ss), b = autoSendKey(new Set(["c2", "c1"]), cs, ss);
  assert.equal(a, b);
});

t("deleting a condition already in the estimate is unsent work until the next send", () => {
  const cs = [cond("c1"), cond("c2")], ss = [shp("s1", "c1"), shp("s2", "c2")];
  const stamped = stampCommitted(cs, ss, [{ cond_ids: ["c1", "c2"] }], "now");
  const left = stamped.filter((c) => c.id !== "c2"), shapesLeft = ss.filter((s) => s.condition_id !== "c2");
  assert.equal(autoSendKey(dirtyConditionIds(left, shapesLeft), left, shapesLeft), "", "nothing dirty on the survivors");
  const key = autoSendKey(dirtyConditionIds(left, shapesLeft), left, shapesLeft, ["c2"]);
  assert.equal(key, "c2:removed");
  assert.equal(autoSendDecision({ ...clear, key }).go, true);
  assert.equal(autoSendKey(new Set(), stamped, ss, ["c2"]), "", "an undone delete is not unsent");
});

// ── the decision: every gate holds, and clears ──────────────────────────────
t("clear → go", () => assert.equal(autoSendDecision(clear).go, true));
t("nothing unsent → no", () => assert.equal(autoSendDecision({ ...clear, key: "" }).go, false));
t("same key as the last attempt → no (held/failed work waits for an edit or the button)", () =>
  assert.equal(autoSendDecision({ ...clear, lastKey: "k" }).go, false));
t("a new key after a held attempt → go again", () =>
  assert.equal(autoSendDecision({ ...clear, key: "k2", lastKey: "k" }).go, true));
t("not hydrated → no", () => assert.equal(autoSendDecision({ ...clear, hydrated: false }).go, false));
t("send in flight → no", () => assert.equal(autoSendDecision({ ...clear, committing: true }).go, false));
t("reconcile question open → no", () => assert.equal(autoSendDecision({ ...clear, reconcileOpen: true }).go, false));
t("autosave in flight → no; idle/saved → go", () => {
  assert.equal(autoSendDecision({ ...clear, saveState: "saving" }).go, false);
  assert.equal(autoSendDecision({ ...clear, saveState: "idle" }).go, true);
});
t("drag/pan/marquee live → no", () => assert.equal(autoSendDecision({ ...clear, gesture: true }).go, false));
t("a hidden tab is not a gate (occluded windows read as hidden on macOS)", () => assert.equal(autoSendDecision({ ...clear, visible: false }).go, true));
t("settle window batches a run of rooms (seconds, not ms)", () => assert.ok(AUTO_SEND_SETTLE_MS >= 3000 && AUTO_SEND_SETTLE_MS <= 30000));

// ── the receipt names what moved ────────────────────────────────────────────
t("receipt names the moved conditions and where the estimate now stands", () => {
  assert.equal(autoSendReceipt(["CPT1", "TX-07"], "61,504 SF · 1,738 LF"), "Saved to estimate — CPT1, TX-07 · estimate now 61,504 SF · 1,738 LF");
});
t("receipt caps a long list", () => {
  assert.equal(autoSendReceipt(["A", "B", "C", "D", "E"], ""), "Saved to estimate — A, B, C +2 more");
});

// the receipt counts a volume condition in CY, not its footprint area (a slab read "estimate now 100 SF")
// (rule changed by revisions plan 0.7 / B43: LF counts linear items only, so the slab's outline is not "40 LF")
assert.deepEqual(commitTotals([{ area_sf: 100, perimeter_lf: 40, count: 0, volume_cy: 1.85 }, { area_sf: 250, perimeter_lf: 0, count: 3 }]),
  { sf: 250, lf: 0, ea: 3, cy: 1.85 });
// B43: two rooms (area, with their perimeters) and a wall base run (linear) → "640 SF · 30 LF", never "640 SF · 144 LF"
assert.deepEqual(commitTotals([{ area_sf: 320, perimeter_lf: 72, count: 0 }, { area_sf: 320, perimeter_lf: 72, count: 0 }]),
  { sf: 640, lf: 0, ea: 0, cy: 0 });
assert.deepEqual(commitTotals([{ area_sf: 640, perimeter_lf: 144, count: 0 }, { area_sf: null, perimeter_lf: 30, count: 0 }]),
  { sf: 640, lf: 30, ea: 0, cy: 0 });
assert.deepEqual(commitTotals([]), { sf: 0, lf: 0, ea: 0, cy: 0 });
assert.deepEqual(commitTotals([{ area_sf: null, perimeter_lf: null, count: 0, volume_cy: null }]), { sf: 0, lf: 0, ea: 0, cy: 0 });
console.log(`\n${pass} passed`);

// leaving the canvas inside the settle still sends (concrete trade check 2026-11-21: a bolt counted, the canvas left at
// once, and the estimate kept 16 bolts while the takeoff had 20)
{
  const cond = { id: "c1", finish_tag: "GRC-050", buildup: [] };
  const shapes = [{ id: "s1", condition_id: "c1", measure_role: "count", computed: { count: 1 } }];
  const sent = { ...cond, committed_fp: conditionFingerprint(cond, shapes) };
  const more = [...shapes, { id: "s2", condition_id: "c1", measure_role: "count", computed: { count: 1 } }];
  const base = { hydrated: true, readOnly: false, locked: false, collab: false, gesture: false };
  const fps = leaveSendFingerprints({ ...base, conditions: [sent], shapes: more });
  if (!fps || fps.c1 !== conditionFingerprint(sent, more)) throw new Error("an unsent change is sent on leave with its fingerprint");
  if (leaveSendFingerprints({ ...base, conditions: [sent], shapes }) !== null) throw new Error("nothing unsent, nothing sent");
  for (const k of ["readOnly", "collab", "gesture"]) if (leaveSendFingerprints({ ...base, [k]: true, conditions: [sent], shapes: more }) !== null) throw new Error(`no send when ${k}`);
  if (leaveSendFingerprints({ ...base, locked: true, conditions: [sent], shapes: more }) !== null) throw new Error("a submitted bid never moves");
  if (leaveSendFingerprints({ ...base, locked: null, conditions: [sent], shapes: more }) !== null) throw new Error("unknown lock = locked");
  if (leaveSendFingerprints({ ...base, hydrated: false, conditions: [sent], shapes: more }) !== null) throw new Error("not loaded, nothing sent");
  console.log("leave send: unsent conditions go with their fingerprints, never from a locked/read-only/shared/half-drawn canvas");
}
