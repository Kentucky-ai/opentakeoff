// The waste ladder — layout → this condition → mine → company (lib/waste.js).
//
// The rule under test: a NEW condition takes its estimator's default (else the company's)
// on its primary row, roll goods take the layout rung at 0, the estimator's own number is
// never overwritten, and a condition minted before the ladder existed is never touched —
// an existing bid must not re-price because a default was introduced.
// Mirrors backend/tests/test_waste_rules.py case for case (apply_to_condition).
import assert from "node:assert/strict";
import { wasteStamp, applyWasteDefault, applyWasteDefaults, wasteEditPatch, wasteSourceOf, patternWasteOf, wasteFraction } from "../frontend/src/lib/waste.js";

let n = 0;
const t = (name, fn) => { fn(); n++; };

const lvt = (row = {}, extra = {}) => ({
  id: "cnd-1", finish_tag: "LVP-01", flooring_type: "lvt",
  buildup: [
    { key: "f", item: "LVP-01", role: "finish", unit: "sf", basis: "area_sf", waste_pct: 0, src: "recipe", ...row },
    { key: "a", item: "Ultrabond ECO 399 (4-gal pail)", role: "adhesive", unit: "pail", basis: "area_sf", coverage: 1000, waste_pct: 0 },
  ],
  ...extra,
});
const MINE = { name: "Pat Manager", default_waste_pct: 8, company_default_waste_pct: 8, effective_waste_pct: 8, source: "estimator", by: "Pat Manager" };
const OTHER = { name: "Sam Estimator", default_waste_pct: 10, company_default_waste_pct: 8, effective_waste_pct: 10, source: "estimator", by: "Sam Estimator" };
const COMPANY = { name: "Olive Owner", default_waste_pct: null, company_default_waste_pct: 8, effective_waste_pct: 8, source: "company", by: "" };
const fin = (c) => c.buildup.find((r) => r.role === "finish" || r.role === "base");

t("stamp: my default wins over the company's, as a fraction", () => {
  assert.deepEqual(wasteStamp(MINE), { pct: 0.08, source: "estimator", by: "Pat Manager" });
  assert.deepEqual(wasteStamp(OTHER), { pct: 0.1, source: "estimator", by: "Sam Estimator" });
  assert.deepEqual(wasteStamp(COMPANY), { pct: 0.08, source: "company", by: "" });
  assert.equal(wasteStamp({ ...MINE, effective_waste_pct: 8.5 }).pct, 0.085);
});

t("stamp: prefs never loaded → no stamp (mint exactly as before, never a guessed number)", () => {
  assert.equal(wasteStamp(null), null);
  assert.equal(wasteStamp(undefined), null);
});

t("a condition minted BEFORE the ladder is never touched — its 0% stays 0%", () => {
  const legacy = lvt();                       // no waste_default
  assert.equal(applyWasteDefault(legacy), legacy);
  const legacy10 = lvt({ waste_pct: 0.1 });
  assert.equal(applyWasteDefault(legacy10), legacy10);
  const all = [legacy, legacy10];
  assert.equal(applyWasteDefaults(all), all, "same array back — no setState, no save");
});

t("a new condition's finish row takes the stamp: value, source and whose", () => {
  const c = applyWasteDefault(lvt({}, { waste_default: wasteStamp(MINE) }));
  assert.equal(fin(c).waste_pct, 0.08);
  assert.equal(fin(c).waste_src, "estimator");
  assert.equal(fin(c).waste_by, "Pat Manager");
  assert.equal(c.buildup[1].waste_pct, 0, "supporting rows are not the finish waste");
  const again = applyWasteDefault(c);
  assert.equal(again, c, "idempotent — a second pass changes nothing");
});

t("company rung when the estimator has none of their own", () => {
  const c = applyWasteDefault(lvt({}, { waste_default: wasteStamp(COMPANY) }));
  assert.equal(fin(c).waste_pct, 0.08);
  assert.equal(fin(c).waste_src, "company");
});

t("the estimator's own number on the condition is never overwritten", () => {
  const typed = lvt(wasteEditPatch(0.15), { waste_default: wasteStamp(MINE) });
  assert.equal(applyWasteDefault(typed), typed);
  const zero = lvt(wasteEditPatch(0), { waste_default: wasteStamp(MINE) });
  assert.equal(applyWasteDefault(zero), zero, "a deliberate 0% (owner-furnished) stays 0%");
});

t("a sourceless non-zero waste (a play, an accepted agent row) is kept and marked this condition", () => {
  const c = applyWasteDefault(lvt({ waste_pct: 0.1 }, { waste_default: wasteStamp(MINE) }));
  assert.equal(fin(c).waste_pct, 0.1);
  assert.equal(fin(c).waste_src, "condition");
});

t("roll goods: the layout rung at 0 — the cut plan is the waste", () => {
  const cpt = { id: "c2", finish_tag: "CPT-01", flooring_type: "carpet", waste_default: wasteStamp(MINE),
    buildup: [{ key: "f", role: "finish", item: "CPT-01", unit: "sy", basis: "area_sf", waste_pct: 0 }] };
  const c = applyWasteDefault(cpt);
  assert.equal(fin(c).waste_pct, 0);
  assert.equal(fin(c).waste_src, "layout");
  assert.equal(wasteSourceOf(c).level, "layout");
});

t("retyped LVT → sheet vinyl drops to layout; back to LVT takes the default again", () => {
  let c = applyWasteDefault(lvt({}, { waste_default: wasteStamp(OTHER) }));
  assert.equal(fin(c).waste_pct, 0.1);
  c = applyWasteDefault({ ...c, flooring_type: "sheet_vinyl" });
  assert.deepEqual([fin(c).waste_pct, fin(c).waste_src], [0, "layout"]);
  c = applyWasteDefault({ ...c, flooring_type: "lvt" });
  assert.deepEqual([fin(c).waste_pct, fin(c).waste_src, fin(c).waste_by], [0.1, "estimator", "Sam Estimator"]);
});

t("base: the default rides the BASE row (its primary material); transitions get none", () => {
  const base = { id: "b", finish_tag: "RB-1", flooring_type: "base", waste_default: wasteStamp(MINE),
    buildup: [{ key: "b1", role: "base", item: "Roppe 4in", unit: "lf", basis: "perimeter_lf", waste_pct: 0 }] };
  assert.equal(fin(applyWasteDefault(base)).waste_pct, 0.08);
  const tr = { id: "t", finish_tag: "TR-1", flooring_type: "transition", waste_default: wasteStamp(MINE),
    buildup: [{ key: "t1", role: "transition", item: "Schluter RENO-TK", unit: "lf", basis: "perimeter_lf", waste_pct: 0 }] };
  assert.equal(applyWasteDefault(tr), tr, "sticks: the drop is the waste");
});

t("counts take no default waste: 32 bolts stay 32 (a % typed on the condition still applies)", () => {
  const bolts = { id: "ab", finish_tag: "AB-1", measure_kind: "count", waste_default: wasteStamp(MINE),
    buildup: [{ key: "a1", role: "finish", item: "Fictional anchor bolt", unit: "ea", basis: "count", waste_pct: 0 }] };
  assert.equal(applyWasteDefault(bolts), bolts);
  const each = { ...bolts, measure_kind: "each" };
  assert.equal(applyWasteDefault(each), each);
});

t("no primary row yet → untouched until populate mints one", () => {
  const bare = { id: "x", finish_tag: "LVP-9", flooring_type: "lvt", waste_default: wasteStamp(MINE), buildup: [] };
  assert.equal(applyWasteDefault(bare), bare);
});

t("chip: mine / someone else's / company / this condition / legacy", () => {
  const m = applyWasteDefault(lvt({}, { waste_default: wasteStamp(MINE) }));
  assert.deepEqual([wasteSourceOf(m, "Pat Manager").level, wasteSourceOf(m, "Pat Manager").label], ["estimator", "mine"]);
  assert.equal(wasteSourceOf(m, "Sam Estimator").label, "Pat's");
  assert.equal(wasteSourceOf(m, "Pat Manager").pct, 8);
  const co = applyWasteDefault(lvt({}, { waste_default: wasteStamp(COMPANY) }));
  assert.equal(wasteSourceOf(co).label, "company");
  const own = lvt(wasteEditPatch(0.12));
  assert.deepEqual([wasteSourceOf(own).level, wasteSourceOf(own).pct], ["condition", 12]);
  const legacy = lvt({ waste_pct: 0.1 });
  assert.equal(wasteSourceOf(legacy).level, "condition");
  assert.match(wasteSourceOf(legacy).title, /before waste defaults existed/);
});

t("pattern waste (2026-09-27): a patterned carpet's layout rung carries the 10% Decision", () => {
  const cpt = { id: "c", finish_tag: "CPT-3", flooring_type: "carpet", roll_setup: { pattern_repeat_length_in: 140.6, pattern_repeat_width_in: 72 },
    buildup: [{ key: "f", role: "finish", item: "Broadloom", unit: "sy", basis: "area_sf", waste_pct: 0 }] };
  const on = { modes: { pattern_waste: "decision" }, pattern: [] };
  // not raised yet: carried A (10% on the cut plan)
  let ws = wasteSourceOf(cpt, "", on);
  assert.deepEqual([ws.level, ws.label, ws.pct], ["layout", "layout + 10% (decision)", 10]);
  assert.match(ws.title, /never a flat allowance/);
  // raised, open → carried A; decided B → off; decided C → on the net
  const q = (status, choice, base) => ({ modes: { pattern_waste: "decision" }, pattern: [{ finish_tag: "CPT-3", condition_tags: ["CPT-3"], question_id: "Q-1", raised: true, status, choice, base }] });
  assert.match(wasteSourceOf(cpt, "", q("open", "A", "cut_plan")).title, /carried A — the Decision is open/);
  assert.equal(wasteSourceOf(cpt, "", q("decided", "B", null)).label, "layout · 10% off (decision)");
  assert.equal(wasteSourceOf(cpt, "", q("decided", "C", "net")).label, "layout + 10% of net (decision)");
  assert.equal(patternWasteOf(cpt, q("decided", "C", "net")).questionId, "Q-1");
  // a twin's tag finds its family's Decision through condition_tags
  const twin = { ...cpt, finish_tag: "CPT-5 — IL 1BR" };
  const fam = { modes: { pattern_waste: "decision" }, pattern: [{ finish_tag: "CPT-5", condition_tags: ["CPT-5 — IL 1BR"], raised: true, status: "decided", choice: "B", base: null }] };
  assert.equal(patternWasteOf(twin, fam).finishTag, "CPT-5");
  // the rule off (an old project), no repeat, not roll goods → the plain layout rung
  assert.equal(wasteSourceOf(cpt, "", { modes: { pattern_waste: "off" } }).label, "layout");
  assert.equal(wasteSourceOf(cpt).label, "layout");
  assert.equal(wasteSourceOf({ ...cpt, roll_setup: { pattern_repeat_length_in: 0 } }, "", on).label, "layout");
  assert.equal(patternWasteOf({ ...cpt, flooring_type: "lvt" }, on), null);
});

// a typed waste over 100% is refused (null), as the libraries refuse it (flooring trade check 2026-11-21: 500% was taken)
t("typed waste over 100% is refused; 0-100 is a fraction; blank and negative read 0", () => {
  assert.equal(wasteFraction("500"), null);
  assert.equal(wasteFraction("100.5"), null);
  assert.equal(wasteFraction("100"), 1);
  assert.equal(wasteFraction("8"), 0.08);
  assert.equal(wasteFraction(""), 0);
  assert.equal(wasteFraction("-3"), 0);
  assert.equal(wasteFraction(12.5), 0.125);
});

console.log(`test_waste: ${n} passed`);

// a typed waste percent is refused out of range, never clamped (plumbing trade check 2026-11-21)
{
  const { parseWastePct } = await import("../frontend/src/lib/waste.js");
  assert.deepEqual(parseWastePct("5"), { fraction: 0.05 });
  assert.deepEqual(parseWastePct("0"), { fraction: 0 });
  assert.deepEqual(parseWastePct("100"), { fraction: 1 });
  assert.ok(parseWastePct("-10").error, "negative is refused, not saved as 0");
  assert.ok(parseWastePct("500").error, "over 100 is refused");
  assert.ok(parseWastePct("abc").error);
  assert.deepEqual(parseWastePct(""), { pending: true });
  assert.deepEqual(parseWastePct("-"), { pending: true });
}
// a counted item takes no default waste: 7 doors are 7, not 7.7 (trade check 2026-11-21); a typed waste still wins
{
  const { applyWasteDefault, wasteSourceOf } = await import("../frontend/src/lib/waste.js");
  const door = { measure_kind: "count", flooring_type: "unknown", waste_default: { pct: 0.1, source: "company" },
    buildup: [{ item: "Door and frame", role: "finish", cost_category: "material", basis: "count", waste_pct: 0.1, waste_src: "company" }] };
  const got = applyWasteDefault(door);
  if (got.buildup[0].waste_pct !== 0 || got.buildup[0].waste_src !== "count") throw new Error("a count condition keeps no company waste");
  const typed = { ...door, buildup: [{ ...door.buildup[0], waste_pct: 0.05, waste_src: "condition" }] };
  if (applyWasteDefault(typed) !== typed) throw new Error("a typed waste on a count stays");
  const area = { ...door, measure_kind: "area", buildup: [{ ...door.buildup[0], basis: "area_sf", waste_pct: 0, waste_src: "" }] };
  if (applyWasteDefault(area).buildup[0].waste_pct !== 0.1) throw new Error("an area condition still takes the company default");
  console.log("counts take no default waste: ok");
}
