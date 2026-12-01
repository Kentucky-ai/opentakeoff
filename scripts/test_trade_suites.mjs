// The canvas half of the trade suites: the JS math gives the open-source app's numbers for the same inputs (the shared
// known-answer fixture the Python port replays too), the panel's rows are the backend's rows, and applying them twice
// never duplicates a row.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as m from "../frontend/src/suites/trades/suiteMath.js";
import { conditionSuite, figureCondition, pendingFor, planRowWrites, invalidInputs, roofEdgeSources, isMeasureOnly } from "../frontend/src/suites/trades/tradeSuites.js";

const fixture = JSON.parse(readFileSync(new URL("../backend/tests/fixtures/oss_trade_math_known_answers.json", import.meta.url), "utf8"));
const calls = {
  parsePitch: (c) => m.parsePitch(c.raw), roofQuantities: (c) => m.roofQuantities(c.inp), sidingQuantities: (c) => m.sidingQuantities(c.inp),
  soffitQuantities: (c) => m.soffitQuantities(c.inp), ceilingQuantities: (c) => m.ceilingQuantities(c.inp),
  parseCeilingModule: (c) => m.parseCeilingModule(c.text, c.metric), glazingOpening: (c) => m.glazingOpening(c.inp),
  electricalRollup: (c) => m.electricalRollup(c.inp), plumbingRollup: (c) => m.plumbingRollup(c.inp),
};

test("known answers: every open-source case gives the same output here", () => {
  let n = 0;
  for (const [fn, cases] of Object.entries(fixture.cases)) {
    for (const c of cases) { assert.deepEqual(JSON.parse(JSON.stringify(calls[fn](c))), c.out, `${fn} ${JSON.stringify(c.inp ?? c.raw ?? c.text)}`); n++; }
  }
  assert.ok(n >= 60, `${n} cases`);
});

const conds = [
  { id: "rf", finish_tag: "RF-FIELD", trade: "roofing" }, { id: "ea", finish_tag: "RF-EAVE" }, { id: "rk", finish_tag: "RF-RAKE" },
  { id: "rg", finish_tag: "RF-RIDGE" }, { id: "hp", finish_tag: "RF-HIP" }, { id: "vl", finish_tag: "RF-VALLEY" },
  { id: "act", finish_tag: "ACT-1", trade: "ceiling" }, { id: "sd", finish_tag: "SD-WALL" }, { id: "br", finish_tag: "E-BR" },
  { id: "cw", finish_tag: "P-CW-3/4", trade: "plumbing" }, { id: "sf", finish_tag: "SF-SOFFIT", trade: "siding" },
];
const L = (id, c, lf, extra = {}) => ({ id, condition_id: c, measure_role: "linear", computed: { perimeter_lf: lf, ...extra } });
const shapes = [
  { id: "f1", condition_id: "rf", measure_role: "floor_area", computed: { area_sf: 600 } },
  { id: "f2", condition_id: "rf", measure_role: "floor_area", computed: { area_sf: 400 }, origin: { reviewed: false } },
  L("e", "ea", 100), L("k", "rk", 40), L("r", "rg", 30), L("h", "hp", 20), L("v", "vl", 11.18, { plan_lf: 10 }),
  { id: "a1", condition_id: "act", measure_role: "floor_area", computed: { area_sf: 600, perimeter_lf: 100 } },
  L("b1", "br", 100, { plan_lf: 90, vertical_lf: 10 }), L("p1", "cw", 95),
];

test("the panel's roof rows are the backend's roof_accessories rows (tests/test_trade_suites_api.py)", () => {
  // the backend tool's figure includes the pending suggestion; the card does on request (include_pencil)
  const fig = figureCondition(conds[0], conds, shapes, { pitch: "6/12", ice_eave_ft: 3, include_pencil: true });
  const q = Object.fromEntries(fig.rows.map((r) => [r.row, r.qty]));
  assert.deepEqual(q, { covering: 12.86, underlayment: 1118.03, drip_edge: 144.72, starter: 100, ridge_cap: 51.21, valley: 10.61, ice_water: 300 });
  assert.equal(fig.sources.plan_sf.value, 1000);
  assert.equal(figureCondition(conds[0], conds, shapes, { pitch: "6/12", include_pencil: false }).quantities.plan_sf, 600);
  // by default the card figures ACCEPTED takeoff, as the estimate and the Takeoffs panel count it (doors trade check
  // 2026-11-21: a revision's carried suggestion doubled a storefront to 457.56 SF of glass on the card)
  assert.equal(figureCondition(conds[0], conds, shapes, { pitch: "6/12" }).quantities.plan_sf, 600);
  assert.equal(pendingFor(conds[0], shapes), 1);
});

test("a missing document input is asked for, never guessed", () => {
  assert.equal(figureCondition(conds[0], conds, shapes, {}).rows.length, 0);
  assert.match(figureCondition(conds[0], conds, shapes, {}).needs[0], /pitch/i);
  assert.match(figureCondition(conds[6], conds, shapes, {}).needs[0], /module/i);
  assert.match(figureCondition(conds[10], conds, shapes, {}).needs[0], /depth/i);
  assert.match(figureCondition(conds[7], conds, shapes, {}).needs[0], /set the sheet scale/);   // siding figures from outlines on the sheet scale (ringFt); none given, it asks
});

test("ceiling grid, electrical drops, plumbing hangers", () => {
  const act = Object.fromEntries(figureCondition(conds[6], conds, shapes, { module: "2x2", hanger_spacing_ft: 4 }).rows.map((r) => [r.row, r.qty]));
  assert.deepEqual(act, { tiles: 165, main_runners: 13, cross_tees_long: 75, cross_tees_short: 75, wall_angle: 100, hangers: 38 });
  const el = figureCondition(conds[8], conds, shapes, { strap_every_ft: 8 });
  assert.equal(el.quantities.runs[0].conduit_lf, 100, "a run's 10 ft drop is conduit");
  assert.equal(el.quantities.runs[0].wire_lf, 330);
  assert.ok(el.needs.some((n) => /stick/.test(n)) && !el.needs.some((n) => /Straps/.test(n)));
  const pl = figureCondition(conds[9], conds, shapes, { hanger_every_ft: 8, fittings_per_100_lf: 5, insulate: true });
  assert.deepEqual(pl.rows.map((r) => [r.row, r.qty]), [["hangers", 12], ["fittings", 5], ["insulation", 95]]);
});

test("applying rows twice updates them; the person's own rows are never matched", () => {
  const fig = figureCondition(conds[0], conds, shapes, { pitch: 6 });
  const first = planRowWrites(conds[0], "roofing", "roof_accessories", fig.rows);
  assert.equal(first.add.length, fig.rows.length);
  assert.ok(first.add.every((r) => r.basis === "manual" && r.source.suite === "roofing"));
  const cond = { ...conds[0], buildup: [...first.add.map((r, i) => ({ ...r, key: `k${i}` })), { key: "own", item: "Drip edge", basis: "manual", manual_qty: 1 }] };
  const again = planRowWrites(cond, "roofing", "roof_accessories", fig.rows);
  assert.deepEqual([again.add.length, again.update.length, again.same.length], [0, 0, fig.rows.length]);
  const more = planRowWrites(cond, "roofing", "roof_accessories", figureCondition(conds[0], conds, shapes, { pitch: 6, waste_pct: 12 }).rows);
  assert.deepEqual(more.update.map((u) => u.key), ["k0"]);
});

test("which suite a condition belongs to: the tag first, then the trade", () => {
  assert.equal(conditionSuite({ finish_tag: "RF-EAVE" }), "roofing");
  assert.equal(conditionSuite({ finish_tag: "act-2" }), "acoustical_ceilings");
  assert.equal(conditionSuite({ finish_tag: "C1", trade: "ceiling" }), "acoustical_ceilings");
  assert.equal(conditionSuite({ finish_tag: "PT-1" }), null);                 // paint is not plumbing
  assert.equal(conditionSuite({ finish_tag: "LVT-1", trade: "flooring" }), null);
});

test("a condition's xN multiplier reaches the roof, soffit and ceiling figures the panel writes (as totals.js does)", () => {
  const four = conds.map((c) => ({ ...c, multiplier: 4 }));
  const one = figureCondition(conds[0], conds, shapes, { pitch: "6/12" });
  const x4 = figureCondition(four[0], four, shapes, { pitch: "6/12" });
  assert.equal(x4.quantities.plan_sf, one.quantities.plan_sf * 4);
  assert.equal(x4.quantities.edges_plan_lf.eave, one.quantities.edges_plan_lf.eave * 4);
  assert.equal(x4.quantities.sloped_sf, Math.round(one.quantities.plan_sf * 4 * m.slopeFactor(6) * 100) / 100);
  const s1 = figureCondition(conds[10], conds, shapes, { overhang_in: 12 }), s4 = figureCondition(four[10], four, shapes, { overhang_in: 12 });
  assert.equal(s4.quantities.eave_soffit_sf, s1.quantities.eave_soffit_sf * 4);
  const c1 = figureCondition(conds[6], conds, shapes, { module: "2x2" }), c4 = figureCondition(four[6], four, shapes, { module: "2x2" });
  assert.equal(c4.quantities.wall_angle_lf, c1.quantities.wall_angle_lf * 4);
  assert.equal(c4.quantities.tiles, c1.quantities.tiles * 4);
});

test("typed inputs outside the Assistant routes' ranges become a named question, never a row (waste -50%, hanger every -5 ft)", () => {
  const rf = figureCondition(conds[0], conds, shapes, { pitch: "6/12", waste_pct: "-50" });
  assert.deepEqual(rf.rows, []); assert.match(rf.needs[0], /Waste %: "-50"/);
  assert.deepEqual(figureCondition(conds[0], conds, shapes, { pitch: "6/12", waste_pct: "500" }).rows, []);
  assert.match(figureCondition(conds[0], conds, shapes, { pitch: "60" }).needs[0], /Roof pitch "60" is not one/);
  const pl = figureCondition(conds[9], conds, shapes, { hanger_every_ft: "-5" });
  assert.deepEqual(pl.rows, []); assert.match(pl.needs[0], /Hanger spacing/);
  const el = figureCondition(conds[8], conds, shapes, { conductors: "2.5" });
  assert.deepEqual(el.rows, []); assert.match(el.needs[0], /whole number/);
  const ac = figureCondition(conds[6], conds, shapes, { module: "600x600" });
  assert.deepEqual(ac.rows, []); assert.match(ac.needs[0], /not a lay-in module.*Did you mean 600x600mm\?/);
  assert.match(figureCondition(conds[6], conds, shapes, { module: "24x48" }).needs[0], /Did you mean 24in x 48in\?/);
  assert.doesNotMatch(figureCondition(conds[6], conds, shapes, { module: "two by two" }).needs[0], /Did you mean/);
  assert.deepEqual(invalidInputs({ waste_pct: "10", hanger_spacing_ft: "4", module: "x" }), []);
  assert.equal(invalidInputs({ overhang_in: "0" }).length, 1);
});

test("the card's questions name its own fields, never the Assistant's parameter names", () => {
  const all = [
    figureCondition(conds[0], conds, shapes, { pitch: "6/12" }), figureCondition(conds[10], conds, shapes, { overhang_in: "12" }),
    figureCondition(conds[6], conds, shapes, { module: "2x2" }), figureCondition(conds[9], conds, shapes, {}),
  ];
  const needs = all.flatMap((r) => r.needs).join("\n");
  assert.doesNotMatch(needs, /ice_water|rake_overhang_in|hanger_spacing_ft|hanger_every_ft|\bpass\b/);
  assert.match(needs, /type "Ice & water at eaves, ft" above/);
  assert.match(needs, /type "Hanger spacing, ft" above/);
  assert.match(needs, /type "Rake soffit depth, in" above/);
});

test("a condition with its own finish row never gets a second covering line from the card", () => {
  const own = { key: "fin", role: "finish", item: "Architectural shingle", unit: "sq", basis: "area_sf", waste_pct: 0.1 };
  const withOwn = conds.map((c, i) => (i === 0 ? { ...c, buildup: [own] } : c));
  const fig = figureCondition(withOwn[0], withOwn, shapes, { pitch: "6/12" });
  const plan = planRowWrites(withOwn[0], "roofing", "roof_accessories", fig.rows);
  assert.deepEqual(plan.held.map((h) => h.row), ["covering"]);
  assert.match(plan.held[0].why, /Architectural shingle.*twice/);
  assert.ok(plan.add.length >= 4 && !plan.add.some((r) => r.role === "finish"));
  const bare = planRowWrites(conds[0], "roofing", "roof_accessories", fig.rows);
  assert.deepEqual(bare.held, []); assert.ok(bare.add.some((r) => r.role === "finish"));
});

test("a condition that names its trade keeps it: paint P-1 is not plumbing, storefront SF-1 is not soffit, flooring RF-1 is not a roof", () => {
  const suite = (finish_tag, trade) => conditionSuite({ finish_tag, ...(trade ? { trade } : {}) });
  assert.equal(suite("P-1", "paint"), null);
  assert.equal(suite("E-1", "concrete"), null);
  assert.equal(suite("SD-1", "drywall"), null);
  assert.equal(suite("RF-1", "flooring"), null);
  assert.equal(suite("P-3", "wall covering"), null);
  assert.equal(suite("SF-1", "glazing"), "glazing");
  assert.equal(suite("P-2", "plumbing"), "plumbing");
  assert.equal(suite("FA-1", "fire alarm"), "electrical");
  assert.equal(suite("LV-1", "low voltage"), "electrical");
  assert.equal(suite("SF-1", "siding"), "soffit_fascia");
  assert.equal(suite("RF-EAVE", "General"), "roofing");          // a General project's roof edge is still a roof edge
  assert.equal(suite("RF-EAVE"), "roofing");
  assert.equal(suite("X-1", "roofing"), "roofing");               // the trade alone still decides
  assert.equal(suite("ACT-1", "acoustical_ceilings"), "acoustical_ceilings");   // the registry's spelling of the trade
  assert.equal(suite("ACT-1", "Acoustical Ceiling"), "acoustical_ceilings");
  assert.equal(suite("RF-1", "roofs"), null);
});

test("a build-up row in 'Squares' converts SF to squares (600 SF is 6, not 600) and FT is LF", async () => {
  const { normUnit } = await import("../frontend/src/lib/buildup.js");
  const { buildupRowQty } = await import("../frontend/src/lib/totals.js");
  for (const [u, c] of [["SQ", "sq"], ["sq.", "sq"], ["Square", "sq"], ["SQUARES", "sq"], ["FT", "lf"], ["feet", "lf"], ["Lineal Ft", "lf"], ["LF", "lf"]]) assert.equal(normUnit(u), c, u);
  for (const unit of ["sq", "Squares", "SQ."]) assert.equal(buildupRowQty({ basis: "area_sf", unit }, { sf: 600 }).qty, 6, unit);
});

test("rows this suite wrote that the inputs no longer figure are named, not left silently in the build-up", () => {
  const withIce = figureCondition(conds[0], conds, shapes, { pitch: "6/12", ice_eave_ft: "3" });
  const written = planRowWrites(conds[0], "roofing", "roof_accessories", withIce.rows).add.map((r, i) => ({ ...r, key: `k${i}` }));
  const cond = { ...conds[0], buildup: written };
  const without = figureCondition(cond, conds, shapes, { pitch: "6/12" });
  const plan = planRowWrites(cond, "roofing", "roof_accessories", without.rows);
  assert.deepEqual(plan.stale.map((x) => x.item), ["Ice & water shield"]);
  assert.deepEqual(planRowWrites(cond, "roofing", "roof_accessories", withIce.rows).stale, []);
});

test("a row the condition already carries by name is held in the card, not added twice", () => {
  const own = { key: "de", role: "material", item: "Drip Edge", unit: "lf", basis: "perimeter_lf" };
  const cond = { ...conds[0], buildup: [own] };
  const plan = planRowWrites(cond, "roofing", "roof_accessories", figureCondition(cond, conds, shapes, { pitch: "6/12" }).rows);
  assert.deepEqual(plan.held.map((h) => h.row), ["drip_edge"]);
  assert.ok(!plan.add.some((r) => /drip edge/i.test(r.item)) && plan.add.some((r) => r.item === "Starter strip"));
});

test("a perimeter row on a slab offers the area shapes' outline, naming the shapes (never a silent guess)", async () => {
  const { slabOutlineOf, slabOutlinePatch } = await import("../frontend/src/lib/slabOutline.js");
  const slab = { id: "c", finish_tag: "CONC", multiplier: 1 };
  const area = (id, lf) => ({ id, condition_id: "c", measure_role: "floor_area", computed: { area_sf: 600, perimeter_lf: lf } });
  const o = slabOutlineOf(slab, [area("s1", 100), area("s2", 40), { id: "x", condition_id: "other", measure_role: "floor_area", computed: { perimeter_lf: 9 } }]);
  assert.deepEqual(o, { lf: 140, ids: ["s1", "s2"] });
  assert.equal(slabOutlineOf({ ...slab, multiplier: 2 }, [area("s1", 100)]).lf, 200);
  assert.equal(slabOutlineOf(slab, [area("s1", 100), { id: "r", condition_id: "c", measure_role: "linear", computed: { perimeter_lf: 5 } }]), null);
  assert.equal(slabOutlineOf(slab, []), null);
  const p = slabOutlinePatch(o, "lf");
  assert.equal(p.basis, "manual"); assert.equal(p.manual_qty, 140); assert.match(p.spec, /s1, s2/); assert.deepEqual(p.source.shape_ids, ["s1", "s2"]);
});

test("every place the canvas renders the trade card tells it the project is metric (the card is imperial-only and says so)", () => {
  for (const f of ["../frontend/src/pages/TakeoffCanvas.jsx", "../frontend/src/components/TakeoffsPanel.jsx"]) {
    const src = readFileSync(new URL(f, import.meta.url), "latin1");
    const sites = src.match(/<TradeQuantities[^>]*>/g) || [];
    assert.ok(sites.length >= 1 && sites.every((t) => /metric=\{units === "metric"\}/.test(t)), `${f}: ${sites.join(" | ")}`);
  }
  const card = readFileSync(new URL("../frontend/src/suites/trades/TradeQuantities.jsx", import.meta.url), "utf8");
  assert.match(card, /data-trade-imperial/); assert.match(card, /feet, inches, SF and LF/);
});

test("the card's Add is one undo step: the buildup history swaps the rows out and back, and the card uses it", async () => {
  const { buildupDiff, swapBuildup } = await import("../frontend/src/lib/suggestions.js");
  const before = [{ id: "rf", buildup: [{ key: "mine", item: "Nails" }] }];
  const after = [{ id: "rf", buildup: [{ key: "mine", item: "Nails" }, { key: "bld1", item: "Drip edge", manual_qty: 49 }, { key: "bld2", item: "Starter strip", manual_qty: 27 }] }];
  const d = buildupDiff(before, after);
  assert.deepEqual(swapBuildup(after, d.after, d.before).conds[0].buildup.map((r) => r.key), ["mine"]);
  assert.deepEqual(swapBuildup(before, d.before, d.after).conds[0].buildup.map((r) => r.key), ["mine", "bld1", "bld2"]);
  const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "latin1");
  assert.match(canvas, /const applyTradeRows = /); assert.match(canvas, /onApplyRows=\{applyTradeRows\}/); assert.match(canvas, /onApplyTradeRows: applyTradeRows/);
  assert.match(readFileSync(new URL("../frontend/src/suites/trades/TradeQuantities.jsx", import.meta.url), "utf8"), /if \(onApplyRows\) onApplyRows\(plan\)/);
});

// ── siding and glazing on the canvas (no Assistant): the same numbers the Assistant route gives for the same outlines ──
const ringOf = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
const sgRings = { wall: ringOf(0, 0, 30, 10), win: ringOf(20, 3, 23, 7), door: ringOf(10, 3, 13, 10), f1: ringOf(0, 0, 12, 8), f2: ringOf(20, 0, 26, 8) };
const sgConds = [{ id: "w", finish_tag: "SD-WALL", trade: "siding" }, { id: "o", finish_tag: "SD-OPEN", trade: "siding" }, { id: "osc", finish_tag: "SD-OSC", trade: "siding" }, { id: "g", finish_tag: "GL-SF1", trade: "glazing" }];
const sgShape = (id, c, role = "floor_area") => ({ id, condition_id: c, measure_role: role, sheet_id: "s" });
const sgShapes = [sgShape("wall", "w"), sgShape("win", "o"), sgShape("door", "o"), { id: "c1", condition_id: "osc", measure_role: "linear", computed: { perimeter_lf: 20 } }, sgShape("f1", "g"), sgShape("f2", "g")];
const sgCtx = { ringFt: (s) => sgRings[s.id] || null };

test("siding on the canvas: net SF, starter cut by the named door, trim, corners and pieces (same as the Assistant route's test job)", () => {
  const r = figureCondition(sgConds[0], sgConds, sgShapes, { doors: ["door"], exposure_in: "8", piece_length_ft: "12" }, sgCtx);
  const q = r.quantities;
  assert.deepEqual([q.gross_sf, q.openings_sf, q.net_sf, q.starter_lf, q.opening_trim_lf, q.pieces, q.outside_corner_lf], [300, 33, 267, 27, 31, 37, 20]);
  assert.deepEqual(Object.fromEntries(r.rows.map((x) => [x.row, x.qty])), { siding: 293.7, starter: 27, opening_trim: 31, outside_corner: 20 });
  assert.match(r.rows.find((x) => x.row === "siding").how, /37 lap pieces .* not a second line to price/);   // pieces ride the siding line, never a priced row
  assert.deepEqual(r.needs, []);
  const ask = figureCondition(sgConds[0], sgConds, sgShapes, {}, sgCtx).needs.join("\n");
  assert.match(ask, /Lap pieces need the exposure/); assert.match(ask, /stand on a wall's bottom line.*door/);
  assert.match(ask, /bottom line \(doors\?\): SD-OPEN opening 2\./, "the opening is named by its tag and drawing order, not its shape id");
  assert.deepEqual(figureCondition(sgConds[0], sgConds, sgShapes, {}, sgCtx).choices.doors.map((d) => d.name), ["SD-OPEN opening 1", "SD-OPEN opening 2"]);
  assert.match(figureCondition(sgConds[0], sgConds, sgShapes, {}, {}).needs[0], /set the sheet scale/);
  assert.match(figureCondition(sgConds[0], sgConds, sgShapes, { exposure_in: "-3" }, sgCtx).needs[0], /Lap exposure/);
  const x2 = figureCondition({ ...sgConds[0], multiplier: 2 }, sgConds, sgShapes, { doors: ["door"] }, sgCtx).quantities;
  assert.equal(x2.gross_sf, 600); assert.equal(x2.starter_lf, 54);
});

test("glazing on the canvas: lites, DLO glass, mullions, sealant per the grid typed; a frame with no grid is named, not guessed", () => {
  const r = figureCondition(sgConds[3], sgConds, sgShapes, { sightline_in: "2", grid: { f1: { bays: "3", rows: "2" } } }, sgCtx);
  const t = r.quantities;
  assert.deepEqual([t.frames, t.lites, t.glass_sf, t.mullion_lf, t.perimeter_lf, t.sealant_lf], [2, 7, 128.44, 28, 68, 136]);
  assert.deepEqual(Object.fromEntries(r.rows.map((x) => [x.row, x.qty])), { glass: 128.44, lites: 7, mullion: 28, frame_perimeter: 68, sealant: 136 });
  assert.match(r.needs.join("\n"), /1 frame\(s\) have no bays x rows: taken as 1 x 1 \(GL-SF1 frame 2\)/);
  // the card names frames by tag and drawing order, never by shape id (doors trade check 2026-11-21)
  assert.deepEqual(r.choices.frames.map((f) => [f.id, f.name]), [["f1", "GL-SF1 frame 1"], ["f2", "GL-SF1 frame 2"]]);
  assert.ok(!/\bf[12]\b/.test(r.needs.join("\n")), "no shape id in the card's notes");
  assert.match(figureCondition(sgConds[3], sgConds, sgShapes, {}, sgCtx).needs.join("\n"), /Sightline not given/);
  assert.match(figureCondition(sgConds[3], sgConds, sgShapes, { grid: { f1: { bays: "2.5", rows: "1" } } }, sgCtx).needs.join("\n"), /bays "2.5" is not a whole number/);
  assert.equal(figureCondition({ ...sgConds[3], multiplier: 5 }, sgConds, sgShapes, { grid: { f1: { bays: "3", rows: "2" } } }, sgCtx).quantities.lites, 35);
});

test("the canvas's trade card starts fresh for each condition: one condition's inputs never figure another's rows", () => {
  // trade check (electrical, 2026-11-21): a whip length typed on the troffers stayed in the card when the receptacles were
  // selected, so they showed "Fixture whips 84 LF" instead of boxes and plates. The card keeps its inputs in state, so
  // the one card the canvas renders for the active condition is keyed by that condition.
  const src = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
  const uses = [...src.matchAll(/<TradeQuantities\b[^>]*>/g)].map((x) => x[0]);
  assert.ok(uses.length >= 1);
  for (const u of uses) assert.match(u, /\bkey=\{`trade-\$\{aCond\.id\}`\}/, u.slice(0, 120));
  // its own key: the "Price with" picker beside it is keyed {aCond.id}, and two siblings with one key left stale
  // copies of the picker stacked in the condition's settings
  assert.match(src, /<ConditionAssemblyPicker key=\{aCond\.id\}/);
  // and why it matters: the same inputs on a receptacle make whips, not boxes
  const rec = { id: "rec", finish_tag: "E-REC-20", trade: "electrical" };
  const pts = [1, 2].map((i) => ({ id: `r${i}`, condition_id: "rec", measure_role: "count", computed: { count: 1 } }));
  assert.deepEqual(figureCondition(rec, [rec], pts, {}).rows.map((r) => r.row), ["boxes", "plates"]);
  assert.deepEqual(figureCondition(rec, [rec], pts, { whip_ft: "6" }).rows.map((r) => r.row), ["whips"]);
});

test("an area or volume condition under an electrical or plumbing tag gets no conduit / pipe card", () => {
  // trade check (electrical, 2026-11-21): E-TRENCH (CY) and E-TEMP (SF) showed "Conductors per set" and "Slack %"
  assert.equal(conditionSuite({ finish_tag: "E-TRENCH", trade: "electrical", measure_kind: "volume" }), null);
  assert.equal(conditionSuite({ finish_tag: "E-TEMP", trade: "electrical", measure_kind: "area" }), null);
  assert.equal(conditionSuite({ finish_tag: "P-SLAB", trade: "plumbing", measure_kind: "area" }), null);
  assert.equal(conditionSuite({ finish_tag: "E-EMT", trade: "electrical", measure_kind: "linear" }), "electrical");
  assert.equal(conditionSuite({ finish_tag: "E-REC", trade: "electrical", measure_kind: "count" }), "electrical");
  assert.equal(conditionSuite({ finish_tag: "E-BR" }), "electrical", "no measure kind yet: the card shows");
  assert.equal(conditionSuite({ finish_tag: "RF-FIELD", trade: "roofing", measure_kind: "area" }), "roofing", "roofs figure from areas");
});

// Roofing trade check 2026-11-21: a company measures its roof edges on its own priced conditions ("MR-310 Eave trim",
// "MR-320 Rake trim", "MR-300 Metal ridge cap"); the card read only RF-EAVE ... tags, so it figured no drip edge.
test("roof edges come from the company's own linear conditions, picked by name or by the estimator", () => {
  const conds = [
    { id: "f", finish_tag: "MR-200", trade: "roofing", measure_kind: "area", pitch_rise: 4 },
    { id: "e", finish_tag: "MR-310", measure_kind: "linear", buildup: [{ item: "Eave trim / drip" }] },
    { id: "r", finish_tag: "MR-320", measure_kind: "linear", buildup: [{ item: "Rake trim" }] },
    { id: "g", finish_tag: "MR-400", measure_kind: "linear", buildup: [{ item: "Remove and reinstall gutter along the eave" }] },
    { id: "v", finish_tag: "RF-150", measure_kind: "linear", buildup: [{ item: "Hip & ridge vent" }] },
    { id: "d", finish_tag: "MR-300", measure_kind: "linear", buildup: [{ item: "Metal ridge cap flashing" }] },
  ];
  const sh = (id, cid, c) => ({ id, condition_id: cid, measure_role: c.area_sf ? "floor_area" : "linear", computed: c });
  const shapes = [sh("s1", "f", { area_sf: 1000, plan_sf: 1000 }), sh("s2", "e", { perimeter_lf: 100 }), sh("s3", "r", { perimeter_lf: 20 }),
    sh("s4", "g", { perimeter_lf: 100 }), sh("s5", "d", { perimeter_lf: 50 })];
  const from = roofEdgeSources(conds);
  assert.deepEqual(Object.fromEntries(Object.entries(from).map(([k, c]) => [k, c?.finish_tag ?? null])),
    { eave: "MR-310", rake: "MR-320", ridge: "MR-300", hip: null, valley: null, wall: null });   // the gutter and the hip & ridge vent never count
  const q = figureCondition(conds[0], conds, shapes, {}).quantities;
  assert.equal(q.edges_plan_lf.eave, 100); assert.equal(q.edges_plan_lf.rake, 20); assert.equal(q.edges_plan_lf.ridge, 50);
  assert.equal(q.drip_edge_lf, +(100 + 20 * Math.sqrt(1 + 1 / 9)).toFixed(2));
  // an empty look-alike (a dismissed AI-RAKE) does not hide the measured MR-320
  const withEmpty = [...conds, { id: "ai", finish_tag: "AI-RAKE", measure_kind: "linear" }];
  assert.equal(roofEdgeSources(withEmpty, {}, shapes).rake.finish_tag, "MR-320");
  assert.equal(roofEdgeSources(withEmpty, {}).rake, null);
  // the estimator gives ANY linear condition a role (saved on it, wall included); "none on this roof" removes an edge
  const roled = conds.map((c) => (c.id === "g" ? { ...c, edge_role: "eave" } : c));
  const picked = figureCondition(roled[0], roled, shapes, { ridge_condition: "none" });
  assert.equal(roofEdgeSources(roled).eave.finish_tag, "MR-400");
  assert.equal(picked.quantities.edges_plan_lf.ridge, 0);
  const wall = [...conds, { id: "w", finish_tag: "X-9", measure_kind: "linear", edge_role: "wall" }];
  const fw = figureCondition(wall[0], wall, [...shapes, sh("s9", "w", { perimeter_lf: 30 })]);
  assert.deepEqual(fw.sources.wall, { condition: "X-9", value: 30 });
  // an edge kept only to feed the card is measure only; one with its own build-up is a priced line
  assert.equal(isMeasureOnly({ edge_role: "eave", buildup: [] }), true);
  assert.equal(isMeasureOnly({ buildup: [] }), false);
  assert.equal(isMeasureOnly({ edge_role: "eave", buildup: [{ item: "Eave edge", src: "document" }] }), true);    // a placeholder is not a price
  assert.equal(isMeasureOnly({ edge_role: "eave", buildup: [{ item: "Eave trim", cost_item_ref: "x" }] }), false);
});

test("siding feeders (openings, corner runs) are measure only unless priced (Pass 2)", async () => {
  const { isMeasureOnly, isSidingFeeder } = await import("../frontend/src/suites/trades/tradeSuites.js");
  assert.equal(isSidingFeeder({ trade: "siding", finish_tag: "SD-OSC" }), true);
  assert.equal(isSidingFeeder({ trade: "siding", finish_tag: "SD-WALL" }), false);
  assert.equal(isMeasureOnly({ trade: "siding", finish_tag: "SD-OPEN", buildup: [] }), true);
  assert.equal(isMeasureOnly({ trade: "siding", finish_tag: "SD-WALL" }), false);
  assert.equal(isMeasureOnly({ trade: "siding", finish_tag: "SD-OSC", buildup: [{ item: "Corner post", unit_cost: 4.1 }] }), false);
});
