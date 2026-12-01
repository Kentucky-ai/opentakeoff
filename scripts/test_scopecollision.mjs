// Two conditions, one scope item — lib/scopeCollision.js.
//
// The case this pins: "CT" and "CT — CT shower" both carried
// the same scope_item_id, the commit kept plain CT's build-up because it met it
// first, and the shower's waterproofing never reached the estimate. That is FIXED
// in the commit now (`_merge_buildups`): a row only some conditions carry merges in
// and rides its own carriers' measure. So it is no longer a warning.
//
// What this file guards is what the merge still settles for him: a row two
// conditions BOTH carry, with different waste, coverage, or spec'd product. The
// keeper's numbers win, and that is money.
// Run: node scripts/test_scopecollision.mjs — exits non-zero on any failure.
import { scopeCollisions, collisionFix } from "../frontend/src/lib/scopeCollision.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const shape = (id, cid) => ({ id, condition_id: cid, measure_role: "surface_area", computed: { area_sf: 100, perimeter_lf: 10 } });

console.log("1. the Leitchfield case — a unique row is no longer a warning, it merges");
{
  const conds = [
    { id: "c1", finish_tag: "CT", scope_item_id: "SI-589e942e00", buildup: [
      { role: "labor", item: "Tile labor" }, { role: "finish", item: "Ceramic Tile (wall)", waste_pct: 0.07 },
      { role: "sundry", item: "Keraflex SG (44 lb bag)", coverage: 53 }] },
    { id: "c2", finish_tag: "CT — CT shower", scope_item_id: "SI-589e942e00", buildup: [
      { role: "labor", item: "Tile labor" }, { role: "finish", item: "Ceramic Tile (wall)", waste_pct: 0.07 },
      { role: "sundry", item: "Keraflex SG (44 lb bag)", coverage: 53 },
      { role: "membrane", item: "Mapelastic Aquadefense (1 gal / 3.5 gal / 5 gal)", waste_pct: 0.07 }] },
  ];
  ok(scopeCollisions(conds, [shape("s1", "c1"), shape("s2", "c2")]).length === 0,
    "the waterproofing survives the merge — nothing to warn about");
}

console.log("2. a shared row at two different numbers IS reported");
{
  const conds = [
    { id: "c1", finish_tag: "CT", scope_item_id: "SI-1", buildup: [{ role: "finish", item: "Tile", waste_pct: 0.07 }] },
    { id: "c2", finish_tag: "CT — shower", scope_item_id: "SI-1", buildup: [{ role: "finish", item: "Tile", waste_pct: 0.10 }] },
  ];
  const hits = scopeCollisions(conds, [shape("s1", "c1"), shape("s2", "c2")]);
  ok(hits.length === 1, "the conflict is found");
  ok(hits[0].by === "link", "and named for what caused it — a shared LINK, not a shared tag");
  ok(hits[0].winner.finish_tag === "CT", "plain CT is the keeper (its shape comes first — the commit's own order)");
  const c = hits[0].losers[0].conflicts[0];
  ok(c.item === "Tile" && c.field === "waste" && c.kept === "7%" && c.lost === "10%",
    "the row, the field, and both numbers are named", JSON.stringify(c));
  ok(/own scope item/.test(collisionFix(hits[0])), "the fix for a linked collision is one click");
}

console.log("3. coverage and the spec'd product conflict the same way");
{
  const conds = [
    { id: "c1", finish_tag: "CT", scope_item_id: "SI-1", buildup: [
      { role: "sundry", item: "Mortar", coverage: 53, product_key: "mapei/keraflex_sg" }] },
    { id: "c2", finish_tag: "CT — shower", scope_item_id: "SI-1", buildup: [
      { role: "sundry", item: "Mortar", coverage: 70, product_key: "mapei/kerabond" }] },
  ];
  const fields = scopeCollisions(conds, [shape("s1", "c1"), shape("s2", "c2")])[0].losers[0].conflicts.map((c) => c.field);
  ok(fields.join() === "coverage,product", "both are reported, in field order", fields.join());
}

console.log("4. what is NOT reported");
{
  const same = [
    { id: "c1", finish_tag: "CT", scope_item_id: "SI-1", buildup: [{ role: "finish", item: "Tile", waste_pct: 0.07 }] },
    { id: "c2", finish_tag: "CT — 2nd floor", scope_item_id: "SI-1", buildup: [{ role: "finish", item: "Tile", waste_pct: 0.07 }] },
  ];
  ok(scopeCollisions(same, [shape("s1", "c1"), shape("s2", "c2")]).length === 0,
    "identical rows → nothing decided for him (the ordinary twin)");
  const halfSpecd = [
    { id: "c1", finish_tag: "CT", scope_item_id: "SI-1", buildup: [{ role: "finish", item: "Tile", product_key: "" }] },
    { id: "c2", finish_tag: "CT — shower", scope_item_id: "SI-1", buildup: [{ role: "finish", item: "Tile", product_key: "msi/arterra" }] },
  ];
  ok(scopeCollisions(halfSpecd, [shape("s1", "c1"), shape("s2", "c2")]).length === 0,
    "an unspec'd row against a spec'd one is not a conflict — nothing was overwritten with something");
  const unmeasured = [
    { id: "c1", finish_tag: "CT", scope_item_id: "SI-1", buildup: [{ role: "finish", item: "Tile", waste_pct: 0.07 }] },
    { id: "c2", finish_tag: "CT — shower", scope_item_id: "SI-1", buildup: [{ role: "finish", item: "Tile", waste_pct: 0.10 }] },
  ];
  ok(scopeCollisions(unmeasured, [shape("s1", "c1")]).length === 0,
    "a condition with NO shapes commits nothing and cannot collide");
  ok(scopeCollisions([{ id: "c1", finish_tag: "CT", buildup: [] }], [shape("s1", "c1")]).length === 0, "one condition alone");
  ok(scopeCollisions([], []).length === 0 && scopeCollisions().length === 0, "empty / missing input is safe");
}

console.log("5. the TAG collision — same name, no explicit link");
{
  const conds = [
    { id: "c1", finish_tag: "WT-1", buildup: [{ role: "finish", item: "Tile", waste_pct: 0.08 }] },
    { id: "c2", finish_tag: " wt-1 ", buildup: [{ role: "finish", item: "Tile", waste_pct: 0.12 }] },
  ];
  const hits = scopeCollisions(conds, [shape("s1", "c1"), shape("s2", "c2")]);
  ok(hits.length === 1 && hits[0].by === "tag", "tag IDENTITY collides through spelling and whitespace");
  ok(/Name the variant/.test(collisionFix(hits[0])), "and the fix is a naming decision, which is the estimator's");
}

console.log("6. an empty build-up never keeps — the commit prefers a non-empty one");
{
  const conds = [
    { id: "c1", finish_tag: "CT", scope_item_id: "SI-1", buildup: [] },
    { id: "c2", finish_tag: "CT — shower", scope_item_id: "SI-1", buildup: [{ role: "membrane", item: "Hydro Ban", waste_pct: 0.07 }] },
  ];
  ok(scopeCollisions(conds, [shape("s1", "c1"), shape("s2", "c2")]).length === 0,
    "the empty one is skipped and the shower's rows are the keeper's — nothing conflicts");
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
