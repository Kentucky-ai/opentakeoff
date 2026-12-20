// lib/dirty.js — does the rail know when work hasn't reached the bid?
//
// The bug this guards: the canvas autosaves, the commit is separate, and nothing
// said so. Leitchfield traced three conditions and committed none of them; UPS
// went out with 10% waste sitting in the rail. Both looked saved.
import assert from "node:assert/strict";
import { conditionFingerprint, dirtyConditionIds, stampCommitted } from "../frontend/src/lib/dirty.js";

const shp = (id, cond, over = {}) => ({
  id, condition_id: cond, sheet_id: "p.pdf#1", measure_role: "floor_area",
  computed: { area_sf: 100, perimeter_lf: 40 }, ...over,
});
const cond = (over = {}) => ({ id: "c1", finish_tag: "CPT-1", flooring_type: "carpet_tile", multiplier: 1, ...over });

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };

// ── fingerprint: stable, and sensitive to exactly what moves a number ────────
t("same input → same fingerprint", () => {
  const c = cond(), s = [shp("s1", "c1")];
  assert.equal(conditionFingerprint(c, s), conditionFingerprint(c, s));
});

t("shape ORDER is not a quantity", () => {
  const c = cond(), a = [shp("s1", "c1"), shp("s2", "c1")];
  assert.equal(conditionFingerprint(c, a), conditionFingerprint(c, [a[1], a[0]]));
});

t("another condition's shapes don't count", () => {
  const c = cond();
  assert.equal(conditionFingerprint(c, [shp("s1", "c1")]),
               conditionFingerprint(c, [shp("s1", "c1"), shp("s9", "OTHER")]));
});

t("cosmetics do NOT dirty a condition", () => {
  const base = cond(), s = [shp("s1", "c1")];
  for (const over of [{ color: "#f00" }, { fill: "#0f0" }, { hatch: "vert" }, { hidden: true }])
    assert.equal(conditionFingerprint({ ...base, ...over }, s), conditionFingerprint(base, s),
      `cosmetic ${JSON.stringify(over)} must not read as unsent work`);
});

t("a changed area DOES dirty it", () => {
  const c = cond();
  assert.notEqual(conditionFingerprint(c, [shp("s1", "c1")]),
                  conditionFingerprint(c, [shp("s1", "c1", { computed: { area_sf: 101, perimeter_lf: 40 } })]));
});

t("waste typed in the rail dirties it — the UPS case", () => {
  const s = [shp("s1", "c1")];
  const before = cond({ buildup: [{ key: "b1", item: "Glue", basis: "area_sf", waste_pct: 0 }] });
  const after = cond({ buildup: [{ key: "b1", item: "Glue", basis: "area_sf", waste_pct: 0.1 }] });
  assert.notEqual(conditionFingerprint(before, s), conditionFingerprint(after, s));
});

t("multiplier, height and labor_class move the number", () => {
  const s = [shp("s1", "c1")];
  for (const over of [{ multiplier: 2 }, { height_ft: 9 }, { labor_class: "wall" }])
    assert.notEqual(conditionFingerprint(cond(over), s), conditionFingerprint(cond(), s),
      `${JSON.stringify(over)} must read as unsent work`);
});

t("answering the reconcile dialog dirties it", () => {
  const s = [shp("s1", "c1")];
  assert.notEqual(conditionFingerprint(cond({ scope_item_id: "SI-a" }), s), conditionFingerprint(cond(), s));
});

t("null area and zero area are different", () => {
  const c = cond();
  assert.notEqual(
    conditionFingerprint(c, [shp("s1", "c1", { computed: { area_sf: null } })]),
    conditionFingerprint(c, [shp("s1", "c1", { computed: { area_sf: 0 } })]));
});

// ── dirty set ────────────────────────────────────────────────────────────────
t("traced but never committed reads UNSENT — the Leitchfield case", () => {
  assert.deepEqual([...dirtyConditionIds([cond()], [shp("s1", "c1")])], ["c1"]);
});

t("a condition with no shapes is not unsent", () => {
  assert.equal(dirtyConditionIds([cond()], []).size, 0);
});

t("committed then untouched reads clean", () => {
  const s = [shp("s1", "c1")];
  const [c] = stampCommitted([cond()], s, [{ cond_ids: ["c1"] }], "T");
  assert.equal(dirtyConditionIds([c], s).size, 0);
});

t("committed then edited reads unsent again", () => {
  const s = [shp("s1", "c1")];
  const [c] = stampCommitted([cond()], s, [{ cond_ids: ["c1"] }], "T");
  const s2 = [shp("s1", "c1", { computed: { area_sf: 250, perimeter_lf: 40 } })];
  assert.deepEqual([...dirtyConditionIds([c], s2)], ["c1"]);
});

// ── stamp: only what the server said it took ─────────────────────────────────
t("a condition the server SKIPPED keeps reading unsent", () => {
  const s = [shp("s1", "c1"), shp("s2", "c2")];
  const out = stampCommitted([cond(), cond({ id: "c2", finish_tag: "RB-1" })], s, [{ cond_ids: ["c1"] }], "T");
  assert.deepEqual([...dirtyConditionIds(out, s)], ["c2"]);
});

t("two conditions on one scope item both clear", () => {
  const s = [shp("s1", "c1"), shp("s2", "c2")];
  const conds = [cond(), cond({ id: "c2" })];
  const out = stampCommitted(conds, s, [{ finish_tag: "CPT-1", cond_ids: ["c1", "c2"] }], "T");
  assert.equal(dirtyConditionIds(out, s).size, 0);
});

t("older backend without cond_ids falls back to tag, not to nothing", () => {
  const s = [shp("s1", "c1")];
  const out = stampCommitted([cond()], s, [{ finish_tag: "CPT-1" }], "T");
  assert.equal(dirtyConditionIds(out, s).size, 0);
});

t("an empty commit clears nothing", () => {
  const s = [shp("s1", "c1")];
  assert.deepEqual([...dirtyConditionIds(stampCommitted([cond()], s, [], "T"), s)], ["c1"]);
});



t('pending-only geometry stays out of unsent quantities until human Keep',()=>{
  const c=cond(),pending=[shp('p','c1',{origin:{reviewed:false}})];
  assert.equal(conditionFingerprint(c,pending),conditionFingerprint(c,[]));
  assert.equal(dirtyConditionIds([c],pending).size,0);
  assert.deepEqual([...dirtyConditionIds([c],[{...pending[0],origin:{reviewed:true}}])],['c1']);
});
t('pending build-up additions do not move the committed number until Keep',()=>{
  const shapes=[shp('s','c1')],row={key:'p',item:'Install',role:'labor',unit:'ea',basis:'count',origin:{op:'add',reviewed:false}};
  const c=cond({buildup:[row]}),base=cond({buildup:[]});
  assert.equal(conditionFingerprint(c,shapes),conditionFingerprint(base,shapes));
  assert.notEqual(conditionFingerprint({...c,buildup:[{...row,origin:{op:'add',reviewed:true}}]},shapes),conditionFingerprint(base,shapes));
});
t('returning all work to pending dirties once; acknowledged empty projection stays clean',()=>{
  const accepted=[shp('s','c1')],pending=[{...accepted[0],origin:{reviewed:false}}];
  const [c]=stampCommitted([cond()],accepted,[{cond_ids:['c1']}],'first');
  assert.deepEqual([...dirtyConditionIds([c],pending)],['c1']);
  assert.deepEqual([...dirtyConditionIds([c],[])],['c1']);
  const [clean]=stampCommitted([c],pending,[{cond_ids:['c1'],cleared:true}],'empty');
  assert.equal(dirtyConditionIds([clean],pending).size,0);
});

console.log(`\ntest_dirty: ${pass} passed`);

// a roof edge role moves the edge in or out of the bid, so setting one is a change owed to the estimate (2026-11-21);
// a condition without one fingerprints exactly as before
{
  const edge = { id: "e", finish_tag: "RF-EAVE", trade: "roofing", measure_kind: "linear" };
  const before = conditionFingerprint(edge, []);
  assert.ok(!before.includes("role="));
  assert.notEqual(conditionFingerprint({ ...edge, edge_role: "eave", measure_only: true }, []), before);
  assert.notEqual(conditionFingerprint({ ...edge, edge_role: "eave", measure_only: true }, []), conditionFingerprint({ ...edge, edge_role: "eave" }, []));
  console.log("edge role fingerprint ok");
}

// a siding feeder with no priced row reads as changed once, so an estimate made before the rule brings the feeder out of the bid
{
  const { conditionFingerprint } = await import("../frontend/src/lib/dirty.js");
  const a = conditionFingerprint({ id: "o", trade: "siding", finish_tag: "SD-OPEN" }, []);
  const b = conditionFingerprint({ id: "o", trade: "siding", finish_tag: "SD-OPEN", buildup: [{ unit_cost: 4 }] }, []);
  const w = conditionFingerprint({ id: "w", trade: "siding", finish_tag: "SD-WALL" }, []);
  assert.match(a, /\|sdfeed\|/); assert.doesNotMatch(b, /sdfeed/); assert.doesNotMatch(w, /sdfeed/);
}

// the Sitework card's section lines (EW-EG / EW-FG) follow the same rule (suites/sitework.is_feeder)
{
  const { conditionFingerprint } = await import("../frontend/src/lib/dirty.js");
  assert.match(conditionFingerprint({ id: "e", trade: "sitework", finish_tag: "EW-EG" }, []), /\|swfeed\|/);
  assert.match(conditionFingerprint({ id: "e", finish_tag: "ew-fg" }, []), /\|swfeed\|/);
  assert.doesNotMatch(conditionFingerprint({ id: "e", trade: "sitework", finish_tag: "EW-EG", buildup: [{ unit_cost: 4 }] }, []), /swfeed/);
  assert.doesNotMatch(conditionFingerprint({ id: "c", trade: "sitework", finish_tag: "EW-CUT" }, []), /swfeed/);
  assert.doesNotMatch(conditionFingerprint({ id: "e", trade: "electrical", finish_tag: "EW-EG" }, []), /swfeed/);
}

// a condition the Schedules panel's Yes made (schedule_row) is an estimate line with nothing drawn: it is owed to the
// estimate until sent, so the auto-send carries it (QA 2026-12-15: the Estimate showed 0 lines after Yes until the first
// shape was measured). Once sent it reads clean; a plain empty condition and a plan-only one never read unsent.
{
  const sched = { id: "d1", finish_tag: "DR-A 3-0x6-8", trade: "doors_windows", measure_kind: "count",
    schedule_row: { title: "DOOR SCHEDULE", row_id: "s1:1", marks: ["1", "3", "5"], qty: 3, qty_from: "schedule" } };
  assert.ok(dirtyConditionIds([sched], []).has("d1"));
  const sent = stampCommitted([sched], [], [{ cond_ids: ["d1"] }], "2026-12-15T00:00:00Z");
  assert.equal(dirtyConditionIds(sent, []).size, 0);
  assert.equal(dirtyConditionIds([{ id: "e", finish_tag: "CPT-1" }], []).size, 0);
  assert.equal(dirtyConditionIds([{ ...sched, not_priced: true }], []).size, 0);
  assert.equal(dirtyConditionIds([{ ...sched, finish_tag: "" }], []).size, 0);
  pass++; console.log("  ok  a schedule condition with nothing drawn is owed to the estimate");
}
