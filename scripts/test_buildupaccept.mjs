// Accept all — an agent's pencil on build-up rows, accepted in one click, without
// ever duplicating a row (lib/buildupAccept.js).
//
// Why: 283 proposed rows should not take 283 clicks, as long as nothing is
// duplicated. Accept-all runs the SAME per-row accept once per row (origin
// kept + flipped reviewed, patch applied, remove tombstoned, family seam on a parent,
// markRowLocal on a twin), parents first so a twin's own patch wins, and never re-bases
// a family (the 2026-09-23 doubling).
// Run: node scripts/test_buildupaccept.mjs — exits non-zero on any failure.
import assert from "node:assert/strict";
import { acceptAllBuildup, acceptBuildupRow, pendingBuildupCount, pendingBuildupKeys } from "../frontend/src/lib/buildupAccept.js";
import { applyWasteDefault } from "../frontend/src/lib/waste.js";
import { mintTwin, rowIdentity } from "../frontend/src/lib/variants.js";

let seq = 0;
const mint = (p) => `${p}-${String(++seq).padStart(2, "0")}`;
const NOW = "2026-09-24T12:00:00.000Z";
const pencil = (op, patch) => ({ source: "agent", reviewed: false, op, ...(patch ? { patch } : {}), ts: "2026-09-24T09:00:00Z" });
let n = 0;
const t = (name, fn) => { seq = 0; fn(); n++; console.log(`  ✓ ${name}`); };

// A family: parent + two floor twins minted the real way, then the agent's pencils.
function family() {
  const parent = {
    id: "cnd-p", finish_tag: "Sheet Vinyl", flooring_type: "sheet_vinyl", multiplier: 1,
    buildup: [
      { key: "bld-a", item: "6' roll goods", role: "finish", unit: "sf", basis: "area_sf", waste_pct: 0.08 },
      { key: "bld-b", item: "skim/patch", role: "prep", unit: "bag", basis: "area_sf", waste_pct: 0 },
      { key: "bld-c", item: "epoxy MVB", role: "moisture_barrier", unit: "gal", basis: "area_sf", waste_pct: 0.05 },
      { key: "bld-d", item: "sheet-vinyl adhesive", role: "adhesive", unit: "gal", basis: "area_sf", waste_pct: 0 },
    ],
  };
  const { twin: t1, parentPatch } = mintTwin(parent, { label: "2nd Floor", mintId: mint, mintKey: mint });
  const p = { ...parent, ...parentPatch };
  const { twin: t2 } = mintTwin(p, { label: "3rd Floor", mintId: mint, mintKey: mint });
  const copyOf = (tw, originKey) => tw.buildup.find((r) => r.origin_key === originKey);
  // parent pencils: patch prep waste, add a weld rod, remove the MVB
  p.buildup = p.buildup.map((r) =>
    r.key === "bld-b" ? { ...r, origin: pencil("patch", { waste_pct: 0.1 }) }
    : r.key === "bld-c" ? { ...r, origin: pencil("remove") } : r);
  p.buildup.push({ key: "bld-e", item: "heat-weld rod", role: "weld_rod", unit: "lf", basis: "seam_lf", waste_pct: 0, origin: pencil("add") });
  // twin 1: its OWN pencil patch on the inherited prep row (must win over the parent's)
  const t1b = copyOf(t1, "bld-b").key;
  t1.buildup = t1.buildup.map((r) => r.key === t1b ? { ...r, origin: pencil("patch", { waste_pct: 0.25 }) } : r);
  // twin 1 also got the SAME weld rod proposed straight onto it (no link) — the doubling trap
  t1.buildup.push({ key: "bld-t1e", item: "Heat-weld  rod", role: "weld_rod", unit: "lf", basis: "seam_lf", waste_pct: 0, origin: pencil("add") });
  // twin 2 already carries a weld rod as ink, link lost — the other doubling trap
  t2.buildup.push({ key: "bld-t2e", item: "heat-weld rod", role: "weld_rod", unit: "lf", basis: "seam_lf", waste_pct: 0.02 });
  // twin 2's pending patch on its inherited MVB copy — the parent removes that row
  const t2c = copyOf(t2, "bld-c").key;
  t2.buildup = t2.buildup.map((r) => r.key === t2c ? { ...r, origin: pencil("patch", { waste_pct: 0.2 }) } : r);
  // twins listed BEFORE the parent, so a naive in-order loop would get the order wrong
  return { conds: [t1, t2, p], t1b, t2c, T1ID: t1.id, T2ID: t2.id };
}

const identityDupes = (conds) => {
  const out = [];
  for (const c of conds) {
    const seen = new Map();
    for (const r of c.buildup || []) {
      const id = rowIdentity(r);
      if (seen.has(id)) out.push(`${c.id}: ${id}`);
      seen.set(id, r.key);
    }
  }
  return out;
};

console.log("accept all — a parent with two twins");
seq = 0;
const { conds: start, t1b, t2c, T1ID, T2ID } = family();
const pendingBefore = pendingBuildupCount(start);
const res = acceptAllBuildup(start, { mintKey: mint, now: NOW });
const byId = (cs, id) => cs.find((c) => c.id === id);
const [T1, T2, P] = [T1ID, T2ID, "cnd-p"].map((id) => byId(res.conds, id));

t("setup: 6 pencils across the family (parent 3, twin-1 2, twin-2 1)", () => {
  assert.equal(pendingBefore, 6);
  assert.ok(T1 && T2 && P, "twin ids as minted");
});
t("(a) zero pending rows after Accept all", () => {
  assert.equal(pendingBuildupCount(res.conds), 0);
  assert.equal(res.accepted, 5, "the twin-2 MVB pencil went with the parent's removal — 5 accepted, 1 moot");
});
t("(b) no condition carries two rows with the same identity", () => {
  assert.deepEqual(identityDupes(res.conds), []);
  // the weld rod exists exactly once per condition
  for (const c of res.conds) assert.equal(c.buildup.filter((r) => rowIdentity(r) === "weld_rod|heat-weld rod").length, 1, c.id);
});
t("(c) the twin's own patch wins over the parent's propagated one", () => {
  assert.equal(P.buildup.find((r) => r.key === "bld-b").waste_pct, 0.1);
  const own = T1.buildup.find((r) => r.key === t1b);
  assert.equal(own.waste_pct, 0.25);
  assert.equal(own.inherited, false, "an accepted edit on a twin makes the row the twin's own (markRowLocal)");
  // the other twin followed the family
  assert.equal(T2.buildup.find((r) => r.origin_key === "bld-b").waste_pct, 0.1);
});
t("(d) the removed row is tombstoned and absent from every twin", () => {
  for (const c of res.conds) assert.ok(!c.buildup.some((r) => rowIdentity(r) === "moisture_barrier|epoxy mvb"), c.id);
  const tombKeys = res.tombstones.map((x) => `${x.cond_id}|${x.key}`);
  assert.ok(tombKeys.includes("cnd-p|bld-c"), "parent row tombstoned");
  assert.ok(tombKeys.includes(`${T2ID}|${t2c}`), "twin copy tombstoned");
  assert.ok(res.tombstones.every((x) => x.actor === "human:accept"));
});
t("origins are KEPT and flipped reviewed:true (never stripped)", () => {
  const accepted = res.conds.flatMap((c) => c.buildup).filter((r) => r.origin);
  assert.ok(accepted.length >= 4);
  assert.ok(accepted.every((r) => r.origin.reviewed === true && r.origin.accepted_ts === NOW && !("patch" in r.origin)));
});
t("the accepted add reached the twin that lacked it, re-linked where it existed", () => {
  const t1rod = T1.buildup.find((r) => rowIdentity(r) === "weld_rod|heat-weld rod");
  const t2rod = T2.buildup.find((r) => rowIdentity(r) === "weld_rod|heat-weld rod");
  assert.equal(t1rod.key, "bld-t1e", "twin 1 kept its own proposed row, no second copy");
  assert.equal(t2rod.key, "bld-t2e", "twin 2 kept its ink row");
  assert.equal(t2rod.waste_pct, 0.02, "and its own values");
  assert.equal(t2rod.origin_key, "bld-e", "link re-attached to the parent row");
});
t("(e) running Accept all a second time is a no-op", () => {
  const again = acceptAllBuildup(res.conds, { mintKey: mint, now: "2026-09-25T00:00:00.000Z" });
  assert.equal(again.accepted, 0);
  assert.equal(again.tombstones.length, 0);
  assert.equal(again.conds, res.conds, "same array back — nothing rewritten");
  assert.deepEqual(JSON.parse(JSON.stringify(again.conds)), JSON.parse(JSON.stringify(res.conds)));
});
t("the input is never mutated", () => {
  const fresh = family().conds;   // seq reset by t() → same ids as the top-level family
  assert.deepEqual(JSON.parse(JSON.stringify(start)), JSON.parse(JSON.stringify(fresh)));
});

console.log("accept all — scoped, and one row at a time agrees");
t("condIds scopes it to the active condition", () => {
  const { conds, T1ID: a, T2ID: b } = family();
  const r = acceptAllBuildup(conds, { condIds: [a], mintKey: mint, now: NOW });
  assert.equal(pendingBuildupKeys(byId(r.conds, a)).length, 0);
  assert.equal(pendingBuildupKeys(byId(r.conds, "cnd-p")).length, 3, "parent untouched");
  assert.equal(pendingBuildupKeys(byId(r.conds, b)).length, 1, "other twin untouched");
});
t("accept-all == accepting each row by hand, parents first", () => {
  seq = 200;
  const fa = family(), a = fa.conds;
  seq = 200;
  const b = family().conds;
  const all = acceptAllBuildup(a, { mintKey: (() => { let s = 300; return (p) => `${p}-x${++s}`; })(), now: NOW });
  const mk = (() => { let s = 300; return (p) => `${p}-x${++s}`; })();
  let cs = b;
  for (const id of ["cnd-p", fa.T1ID, fa.T2ID]) {
    for (const key of pendingBuildupKeys(cs.find((c) => c.id === id))) cs = acceptBuildupRow(cs, id, key, { mintKey: mk, now: NOW }).conds;
  }
  assert.deepEqual(all.conds, cs);
});
t("a non-pending key is refused, state unchanged", () => {
  const { conds } = family();
  const r = acceptBuildupRow(conds, "cnd-p", "bld-a", { mintKey: mint, now: NOW });
  assert.equal(r.accepted, false);
  assert.equal(r.conds, conds);
});
t("a lone condition (no family) accepts in place", () => {
  const lone = [{ id: "c1", buildup: [
    { key: "k1", item: "pad", role: "pad", origin: pencil("patch", { waste_pct: 0.05 }) },
    { key: "k2", item: "tack", role: "tack_strip", origin: pencil("remove") },
    { key: "k3", item: "seam tape", role: "seam_tape", origin: pencil("add") },
  ] }];
  const r = acceptAllBuildup(lone, { mintKey: mint, now: NOW });
  assert.deepEqual(r.conds[0].buildup.map((x) => x.key), ["k1", "k3"]);
  assert.equal(r.conds[0].buildup[0].waste_pct, 0.05);
  assert.deepEqual(r.tombstones.map((x) => x.key), ["k2"]);
});

for (const pct of [0, 0.10]) t(`accepted waste ${pct} survives a different company default`, () => {
  const cond = { id: "floor", flooring_type: "lvt", waste_default: { pct: 0.08, source: "company" },
    buildup: [{ key: "finish", role: "finish", item: "LVT", waste_pct: 0.08, waste_src: "company",
      origin: pencil("patch", { waste_pct: pct }) }] };
  const accepted = acceptBuildupRow([cond], "floor", "finish", { now: NOW }).conds[0];
  const normalized = applyWasteDefault(accepted);
  assert.equal(normalized.buildup[0].waste_pct, pct);
  assert.equal(normalized.buildup[0].waste_src, "condition");
});
console.log(`\nall green — ${n} checks`);
