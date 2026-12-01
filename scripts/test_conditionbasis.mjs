// The basis a build-up row should read — lib/buildup.js conditionBasis/unitForBasis.
//
// The bug this pins : every basis in the app defaults to
// area_sf and every assembly in the library is floor-shaped, so a WALL TILE
// condition — whose only measure is wall SF, traced with the Surface tool —
// carried rows that read floor area, found none, and quantified NOTHING. Not
// the waterproofing the estimator added, not the tile, not the install labor.
// Run: node scripts/test_conditionbasis.mjs — exits non-zero on any failure.
import { conditionBasis, unitForBasis, basisUnit, BASIS_LABEL } from "../frontend/src/lib/buildup.js";
import { buildupRowQty, conditionTotals } from "../frontend/src/lib/totals.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

console.log("1. conditionBasis — a condition can only be measured in what its shapes measure");
{
  ok(conditionBasis({ sf: 0, wall: 347.8, lf: 0, ea: 0 }) === "wall_sf", "wall runs only → wall SF (the wall-tile case)");
  ok(conditionBasis({ sf: 0, wall: 0, lf: 287, ea: 0 }) === "perimeter_lf", "linear runs only → LF (base, transitions)");
  ok(conditionBasis({ sf: 0, wall: 0, lf: 0, ea: 12 }) === "count", "counts only → EA");
  ok(conditionBasis({ sf: 3966, wall: 0 }) === "area_sf", "floor only → floor SF");
  ok(conditionBasis({ sf: 100, wall: 347.8, lf: 50 }) === "area_sf",
    "floor WINS when a condition carries several — a working row is never re-pointed");
  ok(conditionBasis({}) === "area_sf" && conditionBasis(null) === "area_sf" && conditionBasis(undefined) === "area_sf",
    "an unmeasured condition keeps the old default (nothing is guessed off an empty condition)");
  // the panel spells the same numbers differently (visRow) — both must read
  ok(conditionBasis({ floor_sf: 0, wall_sf: 259 }) === "wall_sf", "reads the panel's visRow spelling too");
  ok(conditionBasis({ floor_sf: 1200, wall_sf: 259 }) === "area_sf", "…including its floor-wins case");
}

console.log("2. unitForBasis — a purchase unit is NEVER overwritten");
{
  ok(basisUnit("wall_sf") === "sf" && basisUnit("perimeter_lf") === "lf" && basisUnit("count") === "ea", "measure units per basis");
  ok(basisUnit("manual") === "" && basisUnit("seam_lf") === "", "manual/seam_lf impose NO unit — they are not a measure");
  ok(unitForBasis("manual", "lf") === "lf" && unitForBasis("manual", "tube") === "tube",
    "a manual row keeps its own unit — the JOLLY trim is LF of stated edge, not SF of wall");
  ok(unitForBasis("wall_sf", "sf") === "sf", "sf → sf");
  ok(unitForBasis("perimeter_lf", "sf") === "lf", "a row re-pointed at LF is counted in LF");
  ok(unitForBasis("wall_sf", "") === "sf", "an empty unit takes the measure's");
  for (const u of ["gal", "tube", "bag", "pail", "box", "qt"]) {
    ok(unitForBasis("wall_sf", u) === u, `${u} survives — coverage converts it; overwriting would order SF of adhesive`);
  }
  ok(unitForBasis("wall_sf", "GAL") === "GAL", "and case doesn't sneak one through");
}

console.log("3. the two summers agree — area_sf is the condition's TOTAL SF, as the commit writes it");
{
  // 40 LF of wall run x 8 ft = 320 SF of wall, no floor at all: the wall-tile case.
  // commit_annotations writes measure.area_sf = floor + wall + border, so the canvas
  // must preview an area_sf row off the same number or the rail and the bid disagree.
  const cond = { id: "c1", finish_tag: "WT-1", height_ft: 8, buildup: [
    { key: "b1", item: "Laticrete Hydro Ban", role: "membrane", basis: "area_sf", unit: "gal", coverage: 50 },
    { key: "b2", item: "Wall tile", role: "sundry", basis: "wall_sf", unit: "sf" },
    { key: "b3", item: "Schluter JOLLY", role: "trim", basis: "perimeter_lf", unit: "lf" },
  ] };
  const shapes = [{ id: "s1", condition_id: "c1", measure_role: "surface_area", height_ft: 8,
                    computed: { area_sf: 320, perimeter_lf: 40 } }];
  const [r] = conditionTotals([cond], shapes);
  ok(r.wall_sf === 320 && r.floor_sf === 0 && r.total_sf === 320, "the condition measures 320 SF of wall and no floor");
  const by = Object.fromEntries(r.materials.map((m) => [m.name, m]));
  ok(by["Laticrete Hydro Ban"].base_qty === 320,
    "an area_sf row reads the 320 SF of wall — the number the bid carries", String(by["Laticrete Hydro Ban"].base_qty));
  ok(by["Laticrete Hydro Ban"].qty === 7, "…and buys 7 gal at 50 sf/gal");
  ok(by["Wall tile"].base_qty === 320, "a wall_sf row reads the same 320");
  ok(by["Schluter JOLLY"].base_qty === null && by["Schluter JOLLY"].qty === 0,
    "an LF row on a condition with no linear run still reads nothing — and says so in the rail");
}

console.log("4. the row quantifies once its basis matches what it is handed");
{
  const wallOnly = { sf: 0, wall: 347.8, lf: 0, ea: 0 };   // sf: 0 = a caller that hands FLOOR only
  const floorRow = { item: "Laticrete Hydro Ban", basis: "area_sf", unit: "sf", waste_pct: 0 };
  ok(buildupRowQty(floorRow, wallOnly).qty === null, "no SF handed in → no quantity, never a guess");
  const fixed = { ...floorRow, basis: conditionBasis(wallOnly), unit: unitForBasis(conditionBasis(wallOnly), "sf") };
  ok(fixed.basis === "wall_sf" && buildupRowQty(fixed, wallOnly).qty === 347.8,
    "…and the whole 347.8 SF of wall once the row asks for the wall", JSON.stringify(buildupRowQty(fixed, wallOnly)));
  // a coverage row re-pointed the same way still buys whole units of its own package
  const glue = { item: "adhesive", basis: conditionBasis(wallOnly), unit: unitForBasis("wall_sf", "gal"), coverage: 150 };
  ok(glue.unit === "gal" && buildupRowQty(glue, wallOnly).qty === 3, "a gal row at 150 sf/gal buys 3 gal, not 347.8");
}

console.log("5. BASIS_LABEL — what the rail says when a row is asking the wrong question");
{
  ok(BASIS_LABEL.area_sf === "floor SF" && BASIS_LABEL.wall_sf === "wall SF" && BASIS_LABEL.perimeter_lf === "LF",
    "every basis the editor offers has a plain-English name");
  ok(Object.keys(BASIS_LABEL).length >= 5, "including seam_lf / count / manual");
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
