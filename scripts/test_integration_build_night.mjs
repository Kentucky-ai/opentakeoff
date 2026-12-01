// Cross-feature checks for the 2026-09-27 build-night integration — the canvas side of the
// seams between PRs that were each tested alone (the backend side is
// backend/tests/test_integration_build_night.py):
//   (a) #368 document rows × #365 waste ladder on a CANVAS-minted condition;
//   (c) #368 placeholder + Decision × #357 Decisions × #366 Keep / Dismiss;
//   (d) #369 Quick tag → Full: minted through the same core, then Build from documents
//       (#368) and the waste pass (#365) behave exactly as on a Full-born condition.
// Run: node scripts/test_integration_build_night.mjs — exits non-zero on any failure.
import assert from "node:assert/strict";
import { docRowsToBuildup, applyDocPlan, sourceChip } from "../frontend/src/lib/docSources.js";
import { wasteStamp, applyWasteDefaults, wasteSourceOf } from "../frontend/src/lib/waste.js";
import { acceptAllBuildup, dismissBuildupRow, pendingBuildupKeys } from "../frontend/src/lib/buildupAccept.js";
import { suggestionSummary, keepAllLabel } from "../frontend/src/lib/suggestions.js";
import { resolveQuickTag, quickRows, isQuick, QUICK_PROJECT_TABS } from "../frontend/src/lib/quickTakeoff.js";
import { conditionFingerprint, dirtyConditionIds, stampCommitted } from "../frontend/src/lib/dirty.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };
let n = 0;
const mintKey = () => `bld-t${++n}`;

// what POST /conditions/doc-buildup returns for an LVT tag whose schedule row names the
// product and whose documents name no adhesive, with the estimator's play offered (#368's shape)
const docComponents = () => ([
  { key: "bld-fin", item: "Patcraft - Rematerial", role: "finish", unit: "sf", basis: "area_sf", src: "document",
    waste_pct: 0, spec: "Willow", source: { kind: "schedule", ref: "A601 · LVT-1", sheet_label: "A601", sheet_id: "plans.pdf#3",
      bbox_norm: [0.1, 0.1, 0.4, 0.12] } },
  { key: "bld-lab", item: "LVT labor", role: "labor", unit: "sf", basis: "area_sf", src: "labor", waste_pct: 0,
    source: { kind: "labor", ref: "rate table" } },
  { key: "bld-adh", item: "Adhesive — not named by the documents", role: "adhesive", unit: "pail", basis: "manual",
    src: "decision", needs_product: true, need: "adhesive", waste_pct: 0,
    source: { kind: "decision", ref: "LVT-1: adhesive", decision: "q-adh" },
    origin: { method: "documents_v1", actor: "spline:documents", reviewed: false, op: "patch",
      patch: { item: "Mapei Ultrabond ECO 399", unit: "pail", coverage: 1000, waste_pct: 0.05, src: "play",
        needs_product: false, source: { kind: "playbook", ref: "playbook: LVT standard" } } } },
]);

// the condition mintCondition makes (TakeoffCanvas) — the same fields, the #365 stamp from
// GET /api/me/prefs for the estimator (seeded at 8, source "estimator")
const stamp = { effective_waste_pct: 8, source: "estimator", by: "Pat Manager" };
const minted = (tag, ft = "lvt") => ({ id: `cnd-${tag}`, finish_tag: tag, color: "#c33", fill: "#c33", hatch: "grid",
  multiplier: 1, flooring_type: ft, substrate: "", ...(wasteStamp(stamp) ? { waste_default: wasteStamp(stamp) } : {}) });
const populate = (cond) => ({ ...cond, buildup: docRowsToBuildup(docComponents(), mintKey) });   // populateInto's rows

// ── (a) canvas mint × documents × waste ─────────────────────────────────────
t("(a) a canvas-minted condition built from the documents: the schedule row takes MY 8%, the placeholder does not", () => {
  const [c] = applyWasteDefaults([populate(minted("LVT-1"))]);
  const fin = c.buildup.find((r) => r.key === "bld-fin");
  assert.deepEqual([fin.waste_pct, fin.waste_src, fin.waste_by], [0.08, "estimator", "Pat Manager"]);
  assert.equal(sourceChip(fin).label, "Sched A601");                  // #368 chip still reads the citation
  const adh = c.buildup.find((r) => r.key === "bld-adh");
  assert.equal(adh.waste_pct, 0); assert.equal(adh.waste_src, undefined);
  assert.equal(wasteSourceOf(c, "Pat Manager").label, "mine");
  assert.equal(applyWasteDefaults([c])[0], c);                         // idempotent — the effect cannot loop
});

// ── (c) placeholder Decision × Keep / Dismiss ───────────────────────────────
t("(c) the play riding a placeholder is ONE suggested material — counted in Keep all, job-wide", () => {
  const conds = applyWasteDefaults([populate(minted("LVT-1")), populate(minted("LVT-2"))]);
  const sum = suggestionSummary([], conds);
  assert.equal(sum.rows, 2);
  assert.equal(keepAllLabel(sum), "Keep all 2 suggestions (2 materials)");
});
t("(c) Keep applies the play to the placeholder (no longer needs a product) and leaves the waste stamp alone", () => {
  const conds = applyWasteDefaults([populate(minted("LVT-1"))]);
  const { conds: kept, accepted } = acceptAllBuildup(conds, { mintKey, now: "2026-09-27T20:00:00Z" });
  assert.equal(accepted, 1);
  const c = kept[0];
  const adh = c.buildup.find((r) => r.key === "bld-adh");
  assert.equal(adh.item, "Mapei Ultrabond ECO 399");
  assert.equal(adh.needs_product, false);
  assert.equal(adh.origin.reviewed, true);
  assert.equal(sourceChip(adh).kind, "playbook");
  const fin = c.buildup.find((r) => r.key === "bld-fin");
  assert.deepEqual([fin.waste_pct, fin.waste_src], [0.08, "estimator"]);
  assert.equal(pendingBuildupKeys(c).length, 0);
  // NB the Decision itself is not answered by a Keep (#357: only a person answers, on the
  // Decisions tab) — it stays open, carrying option A, which is this same play.
});
t("(c) Dismiss keeps the placeholder as the Decision's hold — reviewed, patch dropped, no tombstone", () => {
  const conds = [populate(minted("LVT-1"))];
  const r = dismissBuildupRow(conds, "cnd-LVT-1", "bld-adh", { now: "2026-09-27T20:00:00Z" });
  assert.equal(r.dismissed, true);
  assert.deepEqual(r.tombstones, []);                                   // a patch is never tombstoned
  const adh = r.conds[0].buildup.find((x) => x.key === "bld-adh");
  assert.equal(adh.needs_product, true);
  assert.equal(adh.origin.reviewed, true);
  assert.equal(adh.origin.patch, undefined);
  assert.equal(adh.origin.dismissed_ts, "2026-09-27T20:00:00Z");
  assert.equal(sourceChip(adh).kind, "decision");                      // still opens the Decisions tab
});
t("(c) a documents REBUILD (pencil) is a suggestion too, and Keep of its primary patch keeps the stamp", () => {
  const [c0] = applyWasteDefaults([populate(minted("LVT-1"))]);
  const plan = { patch: [{ key: "bld-fin", fields: { item: "Patcraft - Rematerial II", src: "document" } }], add: [], remove: [] };
  const c1 = applyDocPlan({ ...c0, buildup: c0.buildup.map((r) => (r.key === "bld-adh" ? { ...r, origin: { ...r.origin, reviewed: true } } : r)) },
    plan, { now: "2026-09-27T20:01:00Z" });
  assert.equal(suggestionSummary([], [c1]).rows, 1);
  const { conds } = acceptAllBuildup([c1], { mintKey });
  const fin = conds[0].buildup.find((r) => r.key === "bld-fin");
  assert.equal(fin.item, "Patcraft - Rematerial II");
  assert.deepEqual([fin.waste_pct, fin.waste_src, fin.waste_by], [0.08, "estimator", "Pat Manager"]);
});

// ── (d) Quick → Full ─────────────────────────────────────────────────────────
t("(d) a Quick tag is minted once (tag identity) and carries the waste stamp from birth", () => {
  const conds = [];
  const r = resolveQuickTag(" lvt 1 ", conds);
  assert.deepEqual(r, { kind: "new", tag: "lvt 1" });
  const c = minted(r.tag);
  conds.push(c);
  assert.deepEqual(resolveQuickTag("LVT-1", conds), { kind: "existing", id: c.id });
  assert.deepEqual(c.waste_default, { pct: 0.08, source: "estimator", by: "Pat Manager" });
  assert.equal(c.buildup, undefined);                                   // Quick populates nothing
  // Quick's list is quantities only; the empty build-up prices nothing yet
  const rows = quickRows(conds, [{ id: "s1", condition_id: c.id, sheet_id: "A.pdf#2", measure_role: "floor_area", computed: { area_sf: 100, perimeter_lf: 40 } }]);
  assert.equal(rows[0].total.sf, 100);
});
t("(d) switched to Full, Build from documents on that condition gives the doc rows AND the stamp", () => {
  const quickBorn = minted("lvt 1");
  const [c] = applyWasteDefaults([populate(quickBorn)]);
  assert.equal(c.id, quickBorn.id);                                     // same condition: nothing re-minted
  const fin = c.buildup.find((r) => r.role === "finish");
  assert.deepEqual([fin.src, fin.waste_pct, fin.waste_src], ["document", 0.08, "estimator"]);
  assert.ok(c.buildup.some((r) => r.needs_product));                    // the Decision placeholder arrived with it
});
t("(d) Quick mode is retired; its tab whitelist still leaves Decisions out", () => {
  assert.equal(isQuick({ takeoff_mode: "quick" }), false);
  assert.equal(QUICK_PROJECT_TABS.has("decisions"), false);
});

// ── (e) #363/#364 figure-as-rolls × #366 auto-save ──────────────────────────
// Found driving the integrated app on a job copy: "⟲ figure as rolls" on a KERDI row left
// the condition reading SAVED, so the auto-send (the only save path once #366 retired the Send
// button) never fired and the estimate kept pricing the coverage row (2 rolls, no cut plan).
t("(e) figuring a membrane row as rolls makes the condition owe a save; a row without a profile is unchanged", () => {
  const kerdi = { key: "k", item: "Schluter KERDI 200 (108 SF roll)", role: "membrane", unit: "roll", basis: "wall_sf", coverage: 108, waste_pct: 0.1 };
  const cond = { id: "tl4", finish_tag: "TL-4", flooring_type: "porcelain", buildup: [kerdi] };
  const shapes = [{ id: "w1", condition_id: "tl4", measure_role: "surface_area", sheet_id: "A.pdf#3", computed: { area_sf: 102.15 } }];
  const [stamped] = stampCommitted([cond], shapes, [{ cond_ids: ["tl4"] }], "2026-09-27T20:00:00Z");
  assert.equal(dirtyConditionIds([stamped], shapes).size, 0);
  const figured = { ...stamped, buildup: [{ ...kerdi, roll_profile: { preset: "kerdi_200", overlap_in: 2, max_splices_per_drop: 1 } }] };
  assert.equal(dirtyConditionIds([figured], shapes).has("tl4"), true);
  const [again] = stampCommitted([figured], shapes, [{ cond_ids: ["tl4"] }], "2026-09-27T20:01:00Z");
  const spliceOff = { ...again, buildup: [{ ...again.buildup[0], roll_profile: { ...again.buildup[0].roll_profile, max_splices_per_drop: 0 } }] };
  assert.equal(dirtyConditionIds([spliceOff], shapes).has("tl4"), true);            // a profile edit moves the number too
  const reordered = { ...again, buildup: [{ ...again.buildup[0], roll_profile: { max_splices_per_drop: 1, overlap_in: 2, preset: "kerdi_200" } }] };
  assert.equal(dirtyConditionIds([reordered], shapes).size, 0);                       // key order is not a change
  // no profile → the fingerprint is byte-for-byte what main stamped (no mass re-send on deploy)
  assert.equal(conditionFingerprint(cond, shapes).includes("rp="), false);
});

console.log(`test_integration_build_night: ${pass} passed`);
