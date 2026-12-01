// Order report — labor as installed (no waste), material as ordered (waste in,
// coverage and pack size applied), rounded ONCE on the job total.
import { orderReport, packOf, containersFor } from "../frontend/src/lib/totals.js";

let failed = 0;
const ok = (cond, msg) => { console.log(`  ${cond ? "✓" : "✗"} ${msg}`); if (!cond) failed++; };
const approx = (a, b, e = 0.01) => Math.abs(a - b) < e;
// the supporting adhesive's buy-list line (the finish lines are on the order too: decision e)
const glueOf = (rep) => rep.materialTotal.find((t) => t.role === "adhesive");

// one 1000 SF carpet condition at 10% waste + one 500 SF at 10%, sharing an adhesive
// that covers 250 SF/gal and ships in 4-gal pails.
const glue = { item: "Ultrabond ECO 399 (1 gal / 4 gal pail)", role: "adhesive", unit: "gal",
               basis: "area_sf", coverage: 250 };
const cond = (id, tag) => ({
  id, finish_tag: tag, multiplier: 1,
  buildup: [
    { item: "Carpet Tile Labor", role: "labor", unit: "sy", basis: "area_sf" },
    { item: "Shaw Whatever", role: "finish", unit: "sf", basis: "area_sf", waste_pct: 0.1 },
    { ...glue },
  ],
});
const shape = (id, cid, sf) => ({ id, sheet_id: "s1", condition_id: cid,
                                  measure_role: "floor_area", computed: { area_sf: sf } });
const conditions = [cond("a", "C1"), cond("b", "C2")];
const shapes = [shape("1", "a", 1000), shape("2", "b", 500)];
const r = orderReport(conditions, shapes, { supporting_waste: "finish" });   // the company saved "finish": the engine applies it too
const own = orderReport(conditions, shapes, { supporting_waste: "own" });
ok(glueOf(own).qty === 6, "opt-in own: supporting rows use their own waste (1500/250 = 6)");
ok(own.material.find((m) => m.role === "adhesive").basis_qty === 1000, "opt-in own: supporting basis stays net");
const rowWaste = structuredClone(conditions);
rowWaste[0].buildup[2].waste_pct = 0.2;
ok(glueOf(orderReport(rowWaste, shapes, { supporting_waste: "own" })).qty === 7, "each row's own waste is applied");

console.log("1. labor is what gets installed — no waste");
const lab = r.laborTotal[0];
ok(approx(lab.install, 1500), `installed 1500 SF, not 1650 (got ${lab.install})`);
ok(approx(lab.qty, 166.67), `1500/9 = 166.67 sy (got ${lab.qty})`);
ok(lab.measure === "SF" && lab.unit === "sy", "SF installed, priced by the yard");

console.log("2. material carries the condition's waste");
const c1 = r.material.find((m) => m.finish_tag === "C1" && m.role === "adhesive");
ok(approx(c1.basis_qty, 1100), `1000 + 10% = 1100 SF of glue coverage (got ${c1.basis_qty})`);

console.log("3. the buy list rounds ONCE, on the job total");
const buy = glueOf(r);
// 1650 SF / 250 = 6.6 gal -> 7 gal.  Per-condition first would be ceil(4.4)+ceil(2.2)
// = 5 + 3 = 8 gal, and 2 pails vs 2 — the error compounds with more rooms.
ok(buy.qty === 7, `1650/250 = 6.6 -> 7 gal (got ${buy.qty})`);
ok(buy.containers.count === 2, `7 gal out of 4-gal pails = 2 pails (got ${buy.containers?.count})`);
ok(buy.tags.join(",") === "C1,C2", "buy list names the finishes it covers");

console.log("4. pack size is read from the name, last size wins");
ok(packOf("Ultrabond ECO 399 (1 gal / 4 gal pail)").size === 4, "1 gal / 4 gal pail -> the pail");
ok(packOf("Ultrabond ECO 399 (4-gal pail)").size === 4, "hyphenated pail-native label -> the pail");
ok(packOf("Mapei Keraflex SG (44 lb bag)").container === "bag", "44 lb bag");
ok(packOf("Mapei ECO 811 (carpet-tile PSA)") === null, "no size in the parenthetical -> no pack");
ok(packOf("Roberts 7200-HP base adhesive") === null, "a part number is not a pack size");

console.log("5. a count-unit product needs no conversion");
// 12 rolls is already 12 things to buy; a pack in a different unit must not apply
ok(containersFor(12, "roll", null) === null, "no pack -> the unit IS the purchase unit");
ok(containersFor(9, "gal", { size: 4, unit: "gal", container: "pail" }).count === 3, "9 gal -> 3 pails");
ok(containersFor(9, "gal", { size: 25, unit: "lb", container: "bag" }) === null,
   "a lb pack never converts a gal quantity");

console.log("6. one product on two coverage rates converts per condition, then rounds once");
// A shop may run ECO 399 on carpet tile (250 sf/gal, nap roller) AND LVT (185, U-notch). Summing
// SF and dividing by one rate would price the whole job at whichever came first.
const mixed = [
  { id: "x", finish_tag: "CT", multiplier: 1, buildup: [
      { item: "Shaw X", role: "finish", unit: "sf", basis: "area_sf", waste_pct: 0 },
      { ...glue, coverage: 250 }] },
  { id: "y", finish_tag: "LV", multiplier: 1, buildup: [
      { item: "Shaw Y", role: "finish", unit: "sf", basis: "area_sf", waste_pct: 0 },
      { ...glue, coverage: 185 }] },
];
const mr = orderReport(mixed, [shape("1", "x", 1000), shape("2", "y", 1000)]);
const mb = glueOf(mr);
// 1000/250 = 4 gal + 1000/185 = 5.405 gal = 9.405 -> 10 gal, NOT 2000/250 = 8
ok(mb.qty === 10, `4 + 5.41 = 9.41 -> 10 gal (got ${mb.qty})`);
ok(mb.mixed_coverage === true, "the two rates are flagged, not silently merged");
ok(mb.containers.count === 3, `10 gal out of 4-gal pails = 3 pails (got ${mb.containers?.count})`);


console.log("5. by default the buy list and the estimate agree (the engine carries finish waste only once the company saves it)");
{
  const rebar = { item: "Rebar mesh", role: "material", unit: "sf", basis: "area_sf", waste_pct: 0.1 };
  const slab = { id: "s", finish_tag: "CONC", multiplier: 1, buildup: [{ role: "finish", item: "Fine finish", unit: "sf", basis: "area_sf", waste_pct: 0.05 }, rebar] };
  const sh = [{ id: "1", sheet_id: "s1", condition_id: "s", measure_role: "floor_area", computed: { area_sf: 600 } }];
  const byDefault = orderReport([slab], sh).material.find((m) => m.name === "Rebar mesh");
  ok(byDefault.qty === 660, `600 SF x the row's own 10% = 660 SF, as the estimate prices it (got ${byDefault.qty})`);
  ok(orderReport([slab], sh, { supporting_waste: "finish" }).material.find((m) => m.name === "Rebar mesh").qty === 693, "saved 'finish': 600 x 1.05 x 1.10 = 693");
}
console.log("7. the main finishes are on the order and the buy list (decision e, flooring trade check 2026-11-21)");
{
  // the sample run's 480 SY of carpet and 29 cartons of tile were in no order export
  const carpet = { id: "cp", finish_tag: "CPT-1", multiplier: 1, flooring_type: "carpet", buildup: [
    { item: "Broadloom, fictional line", role: "finish", unit: "sy", basis: "area_sf", waste_pct: 0.1 },
    { item: "Install broadloom", role: "labor", unit: "sy", basis: "area_sf" }] };
  const tile = { id: "pt", finish_tag: "PT-1", multiplier: 2, flooring_type: "porcelain", buildup: [
    { item: "Porcelain 12x24 (15.5 SF carton)", role: "finish", unit: "carton", basis: "area_sf", coverage: 15.5, waste_pct: 0.1 },
    { ...glue }] };
  const sh = [shape("1", "cp", 900), shape("2", "pt", 200)];
  const rep = orderReport([carpet, tile], sh);
  const fin = (tag) => rep.material.find((m) => m.finish_tag === tag && m.role === "finish");
  ok(approx(fin("CPT-1").qty, 110) && fin("CPT-1").unit === "sy", `900 SF + 10% = 110 SY of carpet (got ${fin("CPT-1")?.qty})`);
  ok(approx(fin("PT-1").qty, 28.39) && fin("PT-1").unit === "carton", `200 SF x2 + 10% = 440 SF / 15.5 = 28.39 cartons (got ${fin("PT-1")?.qty})`);
  ok(rep.materialTotal.some((t) => t.role === "finish" && t.unit === "carton" && t.qty === 29), "the buy list rounds the cartons once: 29");
  ok(!rep.material.some((m) => m.role === "labor"), "labor is still not ordered");
  // a roll-goods finish with a figured cut plan is ordered from the plan, once, not from its net area
  const plan = [{ condition_id: "cp", condition_ids: ["cp"], finish_tag: "CPT-1", order_qty: 120.5, order_unit: "sy" }];
  const viaPlan = orderReport([carpet, tile], sh, { rollRows: plan }).material.filter((m) => m.finish_tag === "CPT-1" && m.role === "finish");
  ok(viaPlan.length === 1 && viaPlan[0].qty === 120.5 && viaPlan[0].basis === "roll_plan", "a planned roll finish: one line, the cut plan's order");
}
console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
