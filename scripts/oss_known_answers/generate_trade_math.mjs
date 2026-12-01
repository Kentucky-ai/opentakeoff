// Known answers for the trade-suite math, produced by the OPEN-SOURCE app's own code (web/src/lib/suiteMath.ts).
//
//   OT_DIR=/path/to/opentakeoff node scripts/oss_known_answers/generate_trade_math.mjs
//
// writes backend/tests/fixtures/oss_trade_math_known_answers.json: every case's inputs and the open-source output.
// Premium's ports (backend/suites/trade_math.py, frontend/src/suites/trades/suiteMath.js) must give the same numbers
// for the same inputs: tests/test_trade_math.py and scripts/test_trade_suites.mjs replay the file. Regenerate only
// from an unchanged open-source checkout, and say which commit in the commit message.
import { writeFileSync } from "node:fs";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const ot = process.env.OT_DIR || "/tmp/oss";
const m = await import(pathToFileURL(resolve(ot, "web/src/lib/suiteMath.ts")).href);

const rect = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];

const pitch = ["6/12", "4:12", "8 in 12", "6in12", "0.25in12", 7, "2", 0, "0", "1/4 per ft", '1/4" per foot', "2%",
  "22.5 deg", "22.5°", "1:48", "1/4:12", "flat", "1/4", "steep", -2, 50, "90 deg", "3/8 per ft", "12/12", "45 deg",
  "1.5%", "10.5/12", "  5 / 12 ", "1 in 4"];

const roof = [
  { pitch: 6, plan_sf: 1000, edges: { eave: 100, rake: 40, ridge: 30, hip: 20, valley: 10 }, ice_water: { eave_ft: 3 } },
  { pitch: 4, plan_sf: 500, edges: { eave: 50, rake: 20, ridge: 25, hip: 0, valley: 0 } },
  { pitch: 4, plan_sf: 500, edges: { eave: 50, rake: 20, ridge: 25, hip: 0, valley: 0 }, waste_pct: 7 },
  { pitch: 9, plan_sf: 2412.5, edges: { eave: 180.25, rake: 0, ridge: 61.4, hip: 88.2, valley: 22.7 }, ice_water: { eave_ft: 6, valley_ft: 3 } },
  { pitch: 0.25, plan_sf: 5703.97, edges: { eave: 326.75, rake: 0, ridge: 0, hip: 0, valley: 0 } },
  { pitch: 12, plan_sf: 1200, edges: { eave: 80, rake: 60, ridge: 40, hip: 0, valley: 0 }, waste_pct: 12.5, ice_water: { eave_ft: 3 } },
];

const siding = [
  { walls: [{ id: "w", ring: rect(0, 0, 30, 10), sheet: "A" }],
    openings: [{ id: "win", ring: rect(20, 3, 23, 7), sides: 4, sheet: "A" }, { id: "door", ring: rect(10, 3, 13, 10), sides: 3, sheet: "A" }],
    outside_corner_lf: 20, exposure_in: 8, piece_length_ft: 12 },
  { walls: [{ id: "wall", ring: rect(10, 10, 40, 20), sheet: "A" }, { id: "gable", ring: [[10, 10], [40, 10], [25, 2.5]], sheet: "A" }],
    openings: [], exposure_in: 4, piece_length_ft: 12 },
  { walls: [{ id: "wall_plus_gable", ring: [[10, 20], [40, 20], [40, 10], [25, 2.5], [10, 10]], sheet: "A" }], openings: [],
    exposure_in: 4, piece_length_ft: 12 },
  { walls: [{ id: "fl1", ring: rect(0, 10, 30, 20), sheet: "A" }, { id: "fl2", ring: rect(0, 0, 30, 10), sheet: "A" }], openings: [] },
  { walls: [{ id: "w30", ring: rect(0, 0, 30, 10), sheet: "A" }, { id: "w10", ring: rect(10, 5, 20, 10), sheet: "A" }], openings: [] },
  { walls: [{ id: "n", ring: rect(0, 0, 42.5, 9.25), sheet: "A201" }, { id: "s", ring: rect(0, 0, 42.5, 9.25), sheet: "A202" }],
    openings: [{ id: "d1", ring: rect(5, 2.25, 8, 9.25), sides: 3, sheet: "A201" }, { id: "w1", ring: rect(15, 3, 18.5, 7), sides: 4, sheet: "A202" }],
    inside_corner_lf: 9.25, outside_corner_lf: 37, waste_pct: 12, exposure_in: 7, piece_length_ft: 12 },
];

const soffit = [
  { eave_lf: 100, rake_plan_lf: 40, overhang_in: 12, rake_overhang_in: 6, pitch: 6, outside_corners: 4,
    vent: { attic_sf: 1500, ratio: 150, nfa_in2_per_lf: 9 } },
  { eave_lf: 180.25, rake_plan_lf: 0, overhang_in: 18, waste_pct: 5 },
  { eave_lf: 64, rake_plan_lf: 52, overhang_in: 16, vent: { attic_sf: 1800, ratio: 300, intake_share: 0.6 } },
];

const ceilings = [
  { area_sf: 600, perimeter_lf: 100, module_w_ft: 2, module_l_ft: 2, hanger_spacing_ft: 4 },
  { area_sf: 600, perimeter_lf: 100, module_w_ft: 2, module_l_ft: 4, waste_pct: 5, main_piece_ft: 10 },
  { area_sf: 500, perimeter_lf: 100, module_w_ft: 2, module_l_ft: 2 },
  { area_sf: 601, perimeter_lf: 0, module_w_ft: 2, module_l_ft: 2 },
  { area_sf: 1834.6, perimeter_lf: 212.4, module_w_ft: 2, module_l_ft: 4, hanger_spacing_ft: 4 },
];
const modules = [["2x2", false], ["2' x 4'", false], ["4×2", false], ["600x1200", true], ["600x600", true], ["two by two", false], ["24 x 48", false]];
for (const [t, metric] of [["600x600", true], ["600x1200", true]]) {
  const mod = m.parseCeilingModule(t, metric);
  ceilings.push({ area_sf: 600, perimeter_lf: 100, module_w_ft: mod.w_ft, module_l_ft: mod.l_ft });
}

const glazing = [
  { id: "f", ring: rect(0, 0, 12, 8), bays: 3, rows: 2, sightline_in: 2, sealant_sides: 2 },
  { id: "sf2", ring: rect(3, 1, 23.5, 11), bays: 5, rows: 3, sightline_in: 2.5, sealant_sides: 1 },
  { id: "tight", ring: rect(0, 0, 1, 1), bays: 4, rows: 4, sightline_in: 4, sealant_sides: 2 },
];

const electrical = [
  { runs: [{ tag: "E-BR", conduit_lf: 100, conductors: 3, sets: 1, slack_pct: 10 }],
    devices: [{ tag: "E-DUP", ea: 12 }], fixtures: [{ tag: "E-FIX-A", ea: 8, whip_ft: 6 }], coupling_every_ft: 10, strap_every_ft: 8 },
  { runs: [{ tag: "E-BR-20A", conduit_lf: 412.37, conductors: 3, sets: 2, slack_pct: 15 }, { tag: "E-FEED-P1", conduit_lf: 85.5, conductors: 4, sets: 1, slack_pct: 5 }],
    devices: [{ tag: "E-DUP", ea: 41 }, { tag: "E-SW", ea: 17 }], fixtures: [{ tag: "E-FIX-A", ea: 36, whip_ft: 6 }, { tag: "E-FIX-B", ea: 4, whip_ft: 8.5 }],
    coupling_every_ft: 10, strap_every_ft: 10 },
];

const plumbing = [
  { fixtures: [{ tag: "P-WC1", counted: 4, schedule_qty: 4 }, { tag: "P-LAV1", counted: 3, schedule_qty: 4 }, { tag: "P-MOP", counted: 0, schedule_qty: 2 }, { tag: "P-DF", counted: 1 }],
    pipes: [{ tag: "P-CW-3/4", lf: 95, hanger_every_ft: 8, fittings_per_100_lf: 5, insulate: true }, { tag: "P-SAN-4", lf: 40 }] },
  { fixtures: [], pipes: [{ tag: "P-HW-1/2", lf: 212.75, hanger_every_ft: 6, insulate: true }] },
];

const cases = {
  parsePitch: pitch.map((raw) => ({ raw, out: m.parsePitch(raw) })),
  roofQuantities: roof.map((inp) => ({ inp, out: m.roofQuantities(inp) })),
  sidingQuantities: siding.map((inp) => ({ inp, out: m.sidingQuantities(inp) })),
  soffitQuantities: soffit.map((inp) => ({ inp, out: m.soffitQuantities(inp) })),
  ceilingQuantities: ceilings.map((inp) => ({ inp, out: m.ceilingQuantities(inp) })),
  parseCeilingModule: modules.map(([text, metric]) => ({ text, metric, out: m.parseCeilingModule(text, metric) })),
  glazingOpening: glazing.map((inp) => ({ inp, out: m.glazingOpening(inp) })),
  electricalRollup: electrical.map((inp) => ({ inp, out: m.electricalRollup(inp) })),
  plumbingRollup: plumbing.map((inp) => ({ inp, out: m.plumbingRollup(inp) })),
};
const out = resolve(here, "../../backend/tests/fixtures/oss_trade_math_known_answers.json");
writeFileSync(out, JSON.stringify({ source: "Kentucky-ai/opentakeoff web/src/lib/suiteMath.ts", cases }, null, 1) + "\n");
console.log("wrote", out);
