// Node tests for the correction-rule engine (lib/rules.js) — one correction,
// fifty rooms. Pure geometry over synthetic ring/segment data (no PDF, no
// DOM). Ported from OpenTakeoff #88's suite, adapted to this repo's plain-JS
// libs and script-runner harness.
// Run: node scripts/test_rules.mjs   — exits non-zero on any failure.
import { buildMask } from "../frontend/src/lib/oneclick.js";
import {
  ringContains, ringCentroid, defaultMaxAreaSf, detectCandidateRule,
  buildRuleFromSeed, findEnclosedRegions, applyRuleToProject,
  SEED_MAX_SF, RULE_MIN_CAP_SF,
} from "../frontend/src/lib/rules.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

// closed rectangle as flat boundary segments (image px)
const rectSegs = (x0, y0, x1, y1) => [
  x0, y0, x1, y0,
  x1, y0, x1, y1,
  x1, y1, x0, y1,
  x0, y1, x0, y0,
];
const rectRing = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
const norm = (ring, w, h) => ring.map(([x, y]) => [x / w, y / h]);

// ── the synthetic sheet ──────────────────────────────────────────────────────
// 1000×800 img px, upp 0.1 ft/px (so 40 px = 4 ft). Two rooms:
//   A (50,50)-(450,750)  with column a  (200,300)-(240,340)
//   B (550,50)-(950,750) with column b  (700,300)-(740,340)
//     and an OPEN box     (800,500)-(840,540) — bottom wall missing, so its
//     interior connects to the room field and must never be proposed.
const IMG_W = 1000, IMG_H = 800, UPP = 0.1;
const segs = [
  ...rectSegs(50, 50, 450, 750),
  ...rectSegs(200, 300, 240, 340),
  ...rectSegs(550, 50, 950, 750),
  ...rectSegs(700, 300, 740, 340),
  800, 500, 840, 500,   // open box: top, left, right — no bottom
  800, 500, 800, 540,
  840, 500, 840, 540,
];
const mask = buildMask(segs, IMG_W, IMG_H);   // no meta: everything hard, deterministic

const roomA = { id: "shp-roomA", sheet_id: "S1", condition_id: "C1", measure_role: "floor_area", verts_norm: norm(rectRing(50, 50, 450, 750), IMG_W, IMG_H), computed: { area_sf: 2800 } };
const roomB = { id: "shp-roomB", sheet_id: "S1", condition_id: "C1", measure_role: "floor_area", verts_norm: norm(rectRing(550, 50, 950, 750), IMG_W, IMG_H), computed: { area_sf: 2800 } };
// the estimator's correction: a deduct hand-drawn over column a (slightly loose)
const seedDeduct = { id: "shp-seed", sheet_id: "S1", condition_id: "C1", measure_role: "deduct", verts_norm: norm(rectRing(198, 298, 242, 342), IMG_W, IMG_H), computed: { area_sf: 19.4 } };

const sheetData = new Map([["S1", { mask, upp: UPP, imgW: IMG_W, imgH: IMG_H }]]);
const mkRule = () => buildRuleFromSeed(seedDeduct, detectCandidateRule([roomA, roomB, seedDeduct], seedDeduct), "CPT-1", { id: "rule-1", now: "2026-07-25T00:00:00.000Z" });

console.log("ringContains");
{
  const outer = rectRing(0, 0, 100, 100);
  ok(ringContains(outer, rectRing(20, 20, 40, 40)) === true, "full containment true");
  ok(ringContains(outer, rectRing(80, 80, 120, 120)) === false, "overlap false");
  ok(ringContains(outer, rectRing(200, 200, 220, 220)) === false, "outside false");
}

console.log("defaultMaxAreaSf");
{
  ok(defaultMaxAreaSf(4) === RULE_MIN_CAP_SF, "floors at 25 SF");
  ok(defaultMaxAreaSf(26) === 30 && defaultMaxAreaSf(61) === 65, "rounds bigger seeds up to 5");
}

console.log("detectCandidateRule");
{
  const hit = detectCandidateRule([roomA, roomB, seedDeduct], seedDeduct);
  ok(!!hit && hit.container_shape_id === "shp-roomA", "deduct inside same-condition room fires");
  ok(hit.max_area_sf === RULE_MIN_CAP_SF && hit.seed_area_sf === 19.4, "cap derived from the seed");
  const otherCond = { ...seedDeduct, id: "d2", condition_id: "C2" };
  ok(detectCandidateRule([roomA, otherCond], otherCond) === null, "different condition stays silent");
  const otherSheet = { ...seedDeduct, id: "d3", sheet_id: "S9" };
  ok(detectCandidateRule([roomA, otherSheet], otherSheet) === null, "different sheet stays silent");
  const straddle = { ...seedDeduct, id: "d4", verts_norm: norm(rectRing(430, 300, 470, 340), IMG_W, IMG_H) };
  ok(detectCandidateRule([roomA, straddle], straddle) === null, "straddling the room edge stays silent");
  const huge = { ...seedDeduct, id: "d5", verts_norm: norm(rectRing(100, 100, 400, 500), IMG_W, IMG_H), computed: { area_sf: SEED_MAX_SF + 1 } };
  ok(detectCandidateRule([roomA, huge], huge) === null, "room-scale deduct stays silent");
  ok(detectCandidateRule([roomA, seedDeduct], roomA) === null, "non-deduct stays silent");
}

console.log("buildRuleFromSeed");
{
  const rule = mkRule();
  ok(rule.seed_shape_id === "shp-seed" && rule.seed_condition_id === "C1", "traceable to seed + condition");
  ok(rule.predicate.kind === "enclosed_subpolygon_deduct" && rule.predicate.max_area_sf === 25, "deterministic predicate");
  ok(/under 25 SF/.test(rule.label) && /CPT-1/.test(rule.label), "plain-language label");
  ok(rule.active === true && rule.applied_to.length === 0, "starts active with an empty audit trail");
}

console.log("findEnclosedRegions");
{
  const maxCells = Math.floor(25 / (UPP / mask.ws) ** 2);
  const found = findEnclosedRegions(mask, rectRing(550, 50, 950, 750), maxCells);
  ok(found.length === 1, "exactly the column island (field + open box skipped)", `got ${found.length}`);
  const c = ringCentroid(found[0] || [[0, 0]]);
  ok(c[0] > 700 && c[0] < 740 && c[1] > 300 && c[1] < 340, "centroid sits in column b", `got ${c}`);
}

console.log("applyRuleToProject");
{
  const rule = mkRule();
  const candidates = applyRuleToProject(rule, [roomA, roomB, seedDeduct], sheetData);
  ok(candidates.length === 1, "propagates to the other room only (seeded one deduped)", `got ${candidates.length}`);
  const c = candidates[0] || {};
  ok(c.container_shape_id === "shp-roomB" && c.sheet_id === "S1", "candidate carries its container");
  ok(c.area_sf > 10 && c.area_sf <= 25, "column-sized under the cap", `got ${c.area_sf}`);

  const committed = { id: "shp-propagated", sheet_id: "S1", condition_id: "C1", measure_role: "deduct", verts_norm: c.verts_norm, computed: { area_sf: c.area_sf } };
  const second = applyRuleToProject(rule, [roomA, roomB, seedDeduct, committed], sheetData);
  ok(second.length === 0, "idempotent — accepted candidates never re-propose", `got ${second.length}`);

  ok(applyRuleToProject({ ...rule, active: false }, [roomA, roomB], sheetData).length === 0, "inactive rule does nothing");
  ok(applyRuleToProject({ ...rule, predicate: { kind: "layer_snap", max_area_sf: 25 } }, [roomA, roomB], sheetData).length === 0, "unknown predicate kind does nothing");

  const elsewhere = { ...roomB, id: "shp-roomC", sheet_id: "S2" };
  ok(applyRuleToProject(rule, [roomA, roomB, elsewhere, seedDeduct], sheetData).length === 1, "sheets without data are skipped, not crashed on");
}

if (failed) { console.error(`\n${failed} failure(s)`); process.exit(1); }
console.log("\nall rules tests passed");
