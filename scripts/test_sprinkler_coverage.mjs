import assert from "node:assert/strict";
import {
  HAZARD_CLASSES,
  buildLocalCoverage,
  extractSprinklerPoints,
  normalizeHazardClass,
  resolveCoverageData,
} from "../frontend/src/lib/sprinklerCoverage.js";

// 1. Hazard class normalization & NFPA 13 limits
assert.equal(normalizeHazardClass("LH"), "light_hazard");
assert.equal(normalizeHazardClass("OH2"), "ordinary_hazard");
assert.equal(normalizeHazardClass("EH"), "extra_hazard");
assert.equal(normalizeHazardClass("ESFR"), "esfr_ec_storage");
assert.equal(HAZARD_CLASSES.light_hazard.maxAreaSf, 225);
assert.equal(HAZARD_CLASSES.ordinary_hazard.maxAreaSf, 130);
assert.equal(HAZARD_CLASSES.extra_hazard.maxAreaSf, 100);
assert.equal(HAZARD_CLASSES.esfr_ec_storage.maxAreaSf, 196);

// 2. Live client-side bounded Voronoi coverage + cold-soldering (<6') + over-spacing (>max)
// 100 ft x 100 ft sheet: imgW=1000, imgH=1000, upp=0.1 ft/px
const pts = [
  [0.10, 0.10], // (10, 10) ft
  [0.14, 0.10], // (14, 10) ft -> 4 ft from head 0 (cold soldering!)
  [0.24, 0.10], // (24, 10) ft -> 10 ft from head 1 and 10 ft from head 3 (ok)
  [0.24, 0.20], // (24, 20) ft -> 10 ft below head 2 (ok)
  [0.60, 0.10], // (60, 10) ft -> 36 ft from head 2 (over-spaced > 15 ft & over-area!)
];
const cov = buildLocalCoverage(pts, { imgW: 1000, imgH: 1000, upp: 0.1, hazardClass: "light_hazard" });
assert.equal(cov.head_count, 5);
assert.equal(cov.cold_soldering_lt_6ft, 1);
assert.equal(cov.cold_soldering_pairs[0].dist_ft, 4);
assert.equal(cov.over_spaced_count, 1);
assert.equal(cov.polygons.length, 5);
assert.equal(cov.polygons[0].status, "cold_solder");
assert.equal(cov.polygons[1].status, "cold_solder");
assert.equal(cov.polygons[2].status, "ok");
assert.equal(cov.polygons[3].status, "ok");
assert.equal(cov.polygons[4].status, "over_spaced");
assert.ok(cov.coverage_sf.total_protected_sf > 0);
for (const p of cov.polygons) {
  assert.ok(p.verts_norm.length >= 3, "each Voronoi cell must have >= 3 vertices");
  assert.ok(p.radius_norm_x > 0 && p.radius_norm_y > 0, "each head must expose normalized reach radius");
}

// 3. Regular 10x10 ft grid (100 SF/head) fits Ordinary Hazard (130 SF) with 0 flags
const grid = [];
for (let r = 0; r < 3; r++) {
  for (let c = 0; c < 3; c++) {
    grid.push([0.2 + c * 0.1, 0.2 + r * 0.1]);
  }
}
const covGrid = buildLocalCoverage(grid, { imgW: 1000, imgH: 1000, upp: 0.1, hazardClass: "ordinary_hazard" });
assert.equal(covGrid.head_count, 9);
assert.equal(covGrid.cold_soldering_lt_6ft, 0);
assert.equal(covGrid.over_spaced_count, 0);
assert.equal(covGrid.over_area_count, 0);
// Center head (index 4) sits in a 10x10 ft Voronoi cell clipped to OH 6.43' circle (~97.9 SF)
assert.ok(covGrid.polygons[4].area_sf >= 95 && covGrid.polygons[4].area_sf <= 100.5, `expected ~98 SF center cell, got ${covGrid.polygons[4].area_sf}`);

// 4. Canvas shape extraction & demo exclusion
const conditions = [
  { id: "c1", trade: "fire_protection", name: "Sprinkler heads — Pendent" },
  { id: "c2", trade: "fire_protection", name: "Sprinkler heads (Demo)" },
  { id: "c3", trade: "electrical", name: "Duplex Receptacle" },
];
const shapes = [
  { id: "s1", sheet_id: "FP101#1", measure_role: "count", condition_id: "c1", verts_norm: [[0.2, 0.2]] },
  { id: "s2", sheet_id: "FP101#1", measure_role: "count", condition_id: "c1", verts_norm: [[0.3, 0.2]] },
  { id: "s3", sheet_id: "FP101#1", measure_role: "count", condition_id: "c2", verts_norm: [[0.4, 0.2]] }, // demo excluded
  { id: "s4", sheet_id: "FP101#1", measure_role: "count", condition_id: "c3", verts_norm: [[0.5, 0.2]] }, // electrical excluded
  { id: "s5", sheet_id: "FP102#1", measure_role: "count", condition_id: "c1", verts_norm: [[0.6, 0.2]] }, // other sheet excluded
];
const extracted = extractSprinklerPoints(shapes, conditions, "FP101#1");
assert.equal(extracted.length, 2);

// 5. resolveCoverageData recalculates when user switches hazard class on server polygons
const resolvedOh = resolveCoverageData({
  serverCoverage: covGrid,
  shapes: [],
  conditions: [],
  sheetId: "FP101#1",
  imgW: 1000,
  imgH: 1000,
  upp: 0.1,
  hazardClass: "ordinary_hazard",
});
assert.equal(resolvedOh, covGrid);

const resolvedEh = resolveCoverageData({
  serverCoverage: covGrid,
  shapes: [],
  conditions: [],
  sheetId: "FP101#1",
  imgW: 1000,
  imgH: 1000,
  upp: 0.1,
  hazardClass: "extra_hazard",
});
assert.equal(resolvedEh.hazard_class, "extra_hazard");
assert.equal(resolvedEh.limits.max_area_sf, 100);

console.log("Sprinkler coverage add-on checks passed (9-head Voronoi center = " + covGrid.polygons[4].area_sf + " SF, 0 flags)");
