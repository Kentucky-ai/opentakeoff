// The shower / tub SURROUND BUILDER (lib/surround.js) writing into the shared wall model
// (lib/wallModel.js), and its Schluter parts list (lib/showerParts.js). Based on the
// Tread prototype (Kentucky-ai/tread tread-standalone-app @8fc808c). Hand-built geometry only — no client
// data in the repo. The cross-checks against Tread are its own demo shower (scope 06: 58.8" back,
// two 36" returns, 84" tall, 36" pan, 4.5×6 curb, 14×24×3.5 niche, 24" triangular bench), whose
// numbers its surfaceMetrics / showerSystemParts produce once the bench fix is in.
import assert from "node:assert/strict";
import { blankSurround, compileSurround, surroundFromRun, surroundPlan, penetrationsOf } from "../frontend/src/lib/surround.js";
import { buildWallModel, wallRunsFromShapes, wallModelPayload, ponyGeom } from "../frontend/src/lib/wallModel.js";
import { surroundParts, classifyPartMention, coverRolls, KERDI_BAND, pickTray, pickCurb, liquidProductOf, systemOfRow } from "../frontend/src/lib/showerParts.js";
import { wallElevationSvg } from "../frontend/src/lib/wallElevationSvg.js";

let n = 0;
const ok = (c, m) => { assert.ok(c, m); n++; };
const eq = (a, b, m) => { assert.deepEqual(a, b, m); n++; };
const near = (a, b, m, tol = 0.011) => { assert.ok(Math.abs(a - b) <= tol, `${m}: ${a} vs ${b}`); n++; };
const geo = { upp: 0.1, w: 1000, h: 1000 };          // a 100' × 100' sheet: verts_norm × 100 = feet
const G = { S: geo };
const cond = (id, tag, extra = {}) => ({ id, finish_tag: tag, flooring_type: "ceramic", labor_class: "wall", multiplier: 1, ...extra });
const shapeOf = (id, condId, c, extra = {}) => ({ id, sheet_id: "S", condition_id: condId, measure_role: "surface_area", verts_norm: c.verts_norm,
  height_ft: c.height_ft, height_override: true, wall: c.wall, computed: { area_sf: c.areaSf, perimeter_lf: c.lengthFt }, ...extra });
const modelOf = (shapes, conds, mentions = []) => buildWallModel({ runs: wallRunsFromShapes(shapes, conds, G), conditions: conds, mentions });
const IN = (x) => x / 12;

// ── plan: the U grows off the traced back wall, left → right as seen from inside ──────────────
{
  const spec = { ...blankSurround("tub"), left_ft: IN(32), right_ft: IN(32), base_aff_ft: 1.5, top_aff_ft: IN(88) };
  // back wall along y = 20', x 20 → 25; the room is on the +y side (side +1 = (−dy, dx) = (0, 1))
  const p = surroundPlan(spec, { x: 20, y: 20 }, { x: 25, y: 20 }, 1);
  eq(p.pts.map((q) => [Math.round(q.x * 100) / 100, Math.round(q.y * 100) / 100]), [[20, 22.67], [20, 20], [25, 20], [25, 22.67]], "returns stand on the room side, square");
  // the same wall traced right-to-left reads the same way from inside (left return first)
  const q = surroundPlan(spec, { x: 25, y: 20 }, { x: 20, y: 20 }, -1);
  eq(q.pts.map((r) => [Math.round(r.x * 100) / 100, Math.round(r.y * 100) / 100]), [[20, 22.67], [20, 20], [25, 20], [25, 22.67]], "a reversed trace compiles to the same U");
  // a neo-angle return (135°) splays away from the back wall
  const neo = surroundPlan({ ...spec, left_deg: 135, right_deg: 135 }, { x: 20, y: 20 }, { x: 25, y: 20 }, 1);
  near(neo.pts[0].x, 20 - IN(32) * Math.SQRT1_2, "135° left return runs out and away", 0.01);
  near(neo.frontFt, 5 + 2 * IN(32) * Math.SQRT1_2, "…so the opening is wider than the back", 0.01);
  // a backsplash keeps its returns (an L / U counter) — dropping them cut a traced L to one leg
  eq(surroundPlan({ ...blankSurround("backsplash"), left_ft: 2, right_ft: 2 }, { x: 0, y: 0 }, { x: 8, y: 0 }, 1).pts.length, 4, "backsplash: an L / U keeps its returns");
  eq(surroundPlan(blankSurround("backsplash"), { x: 0, y: 0 }, { x: 8, y: 0 }, 1).pts.length, 2, "…a straight one is one plane");
}

// ── compile: ONE Surface run + its shape.wall; the height is top AFF − base AFF ───────────────
const tubSpec = { ...blankSurround("tub"), fixture: { label: "60 × 32 tub", length_ft: 5, depth_ft: IN(32), height_ft: 1.5, source: "typed" },
  left_ft: IN(32), right_ft: IN(32), base_aff_ft: 1.5, top_aff_ft: IN(88) };
const anchor = { a: [0.2, 0.2], b: [0.25, 0.2], side: 1 };
{
  const c = compileSurround(tubSpec, anchor, geo);
  near(c.height_ft, IN(70), "tub rim 1'-6\" to 7'-4\" AFF = 5'-10\" of tile");
  near(c.lengthFt, 5 + 2 * IN(32), "run = 2'-8\" + 5' + 2'-8\" = 10'-4\"");
  near(c.areaSf, 60.28, "LF × height = 60.28 SF — the Surface run measures exactly what it always did");
  eq([c.wall.bottom, c.wall.top, c.wall.ends, c.wall.base_aff_ft], ["tub", "exposed", ["exposed", "exposed"], 1.5], "tub line at the bottom, exposed top and return fronts, datum 1'-6\"");
  eq(c.wall.surround.kind, "tub", "the builder's own record rides on the block");
  const kept = compileSurround(tubSpec, anchor, geo, { openings: [{ id: "w1", kind: "window", u_ft: 6, width_ft: 2, sill_ft: 3, head_ft: 5 }], flip_face: true, niches: [{ id: "old" }] });
  ok(kept.wall.openings?.length === 1 && kept.wall.flip_face === true, "keys the builder does not own survive a recompile (openings, flip)");
  ok(!kept.wall.niches, "…keys it owns are rewritten from the spec");
}

// ── the wall model reads it: three faces, two inside corners, trim on the exposed edges ──────
{
  const c = compileSurround(tubSpec, anchor, geo);
  const conds = [cond("c1", "UNIT-WT TUB", { multiplier: 198 })];
  const m = modelOf([shapeOf("s1", "c1", c)], conds);
  const w = m.walls[0];
  eq(w.faces.map((f) => Math.round(f.len * 100) / 100), [2.67, 5, 2.67], "faces: left return, back, right return");
  eq(w.joints.map((j) => j.kind), ["inside", "inside"], "both corners read INSIDE (the surround rule)");
  eq(w.faceFrom, "surround", "…by the surround (tiled inside its U)");
  near(w.faces.reduce((s, f) => s + f.tiledSf, 0), 60.28, "tiled 60.28 SF a tub");
  const byKind = (k) => w.edges.filter((e) => e.kind === k).reduce((s, e) => s + e.lengthFt, 0);
  near(byKind("top_exposed"), 5 + 2 * IN(32), "top edge 10'-4\"");
  near(byKind("exposed_end"), 2 * IN(70), "two return fronts × 5'-10\"");
  near(byKind("bottom_tub"), 5 + 2 * IN(32), "the tub line 10'-4\" (sealant)");
  near(byKind("inside_corner"), 2 * IN(70), "two inside corners × 5'-10\" (sealant)");
  const jolly = m.profiles.find((p) => p.family === "JOLLY");
  near(jolly.lf, 198 * (5 + 2 * IN(32) + 2 * IN(70)), "JOLLY carried on 198 tubs: 22.0 LF each");
  ok(jolly.sticks > jolly.naiveSticks, `the cut plan buys ${jolly.sticks} sticks where LF ÷ stick says ${jolly.naiveSticks}`);
  const pl = wallModelPayload(m).walls[0];
  eq(pl.faces.map((f) => f.base_aff_ft), [1.5, 1.5, 1.5], "payload: every face carries its datum");
  eq(pl.surround.kind, "tub", "payload: the surround block for a 3D view");
  eq(pl.surround.alcove_ring_ft.length, 4, "…with the alcove's plan polygon (feet)");
  const svg = wallElevationSvg(w, { tagOf: () => "UNIT-WT TUB" });
  ok(svg.includes("AFF"), "the elevation labels the AFF datums");
  ok(svg.includes("data-fixture"), "…and draws the fixture under the tile band");
  // reading it back
  const back = surroundFromRun(shapeOf("s1", "c1", c), geo, conds[0]);
  eq([back.spec.kind, Math.round(back.spec.back_ft * 100) / 100, Math.round(back.spec.left_ft * 100) / 100], ["tub", 5, 2.67], "surroundFromRun reads its own record back");
  eq(back.anchor.side, 1, "…and the side");
}

// ── a hand-traced U (no builder record) reads back with MEASURED angles ─────────────────────
{
  const shape = { id: "h1", sheet_id: "S", condition_id: "c1", measure_role: "surface_area", verts_norm: [[0.1, 0.13], [0.1, 0.1], [0.15, 0.1], [0.15, 0.13]], height_ft: 7, computed: {} };
  const r = surroundFromRun(shape, geo, cond("c1", "WT SHOWER"));
  eq([r.spec.kind, r.spec.back_ft, r.spec.left_ft, r.spec.right_ft, r.spec.left_deg, r.spec.right_deg], ["shower", 5, 3, 3, 90, 90], "a traced U: longest segment = back, neighbours = returns, angles measured");
  near(r.spec.top_aff_ft - r.spec.base_aff_ft, 7, "height kept");
}

// ── a hand-traced L backsplash (no builder record, no datum) ─────────────────────────────────
{
  const shape = { id: "b1", sheet_id: "S", condition_id: "c1", measure_role: "surface_area", label: "UNIT KIT BACKSPLASH", verts_norm: [[0.15, 0.13], [0.1, 0.13], [0.1, 0.1]], height_ft: 1.5, computed: {} };
  const r = surroundFromRun(shape, geo, cond("c1", "CT-1"));
  eq(r.spec.kind, "backsplash", "the label names it a backsplash");
  eq([r.spec.base_aff_ft, r.spec.top_aff_ft], [3, 4.5], "…it starts on the 3'-0\" counter, not the floor, and keeps its 1'-6\" band");
  const c = compileSurround(r.spec, r.anchor, geo);
  eq(c.verts_norm.length, 3, "applying it keeps both legs of the L");
  near(c.lengthFt, 5 + 3, "…the full run");
  eq([c.wall.base_aff_ft, c.wall.bottom, c.height_ft], [3, "none", 1.5], "…and writes the counter datum and the band height");
  const stated = surroundFromRun({ ...shape, wall: { base_aff_ft: 3.5 } }, geo, cond("c1", "CT-1"));
  eq([stated.spec.base_aff_ft, stated.spec.top_aff_ft], [3.5, 5], "a run's own base wins");
  const m = modelOf([shape], [cond("c1", "CT-1")]);
  eq(m.walls[0].faces.map((f) => f.bottom), ["none", "none"], "a backsplash run stands on a counter: bottom none");
  ok(!m.walls[0].edges.some((e) => e.kind === "bottom_floor"), "…so it carries no floor edge");
}

// ── Tread's demo shower, rebuilt on the model: its numbers, bench fixed ─────────────────────
const demo = {
  ...blankSurround("shower"), back_ft: IN(58.8), left_ft: IN(36), right_ft: IN(36), base_aff_ft: 0, top_aff_ft: IN(84),
  fixture: { label: "36\" pan", length_ft: IN(58.8), depth_ft: IN(36), height_ft: 0, source: "typed" },
  pan: { kind: "tile", height_ft: 0, product: "KERDI-SHOWER" }, drain: "linear-perimeter",
  curb: { height_ft: IN(4.5), depth_ft: IN(6) },
  niches: [{ id: "n1", wall: "back", at_ft: IN(20), sill_aff_ft: 4, width_ft: IN(14), height_ft: IN(24), depth_ft: IN(3.5) }],
  benches: [{ id: "b1", wall: "back", at_ft: 0, shape: "corner", width_ft: 2, depth_ft: 2, height_ft: IN(20), product: "KBSB610TA" }],
  waterproofing: "KERDI-BOARD",
};
{
  const a = { a: [0.4, 0.4], b: [0.4 + IN(58.8) / 100, 0.4], side: 1 };
  const c = compileSurround(demo, a, geo);
  const conds = [cond("c9", "SHOWER WT")];
  const m = modelOf([shapeOf("d1", "c9", c)], conds);
  const w = m.walls[0];
  const wallsSf = ((58.8 + 72) * 84) / 144, nicheSf = (2 * 3.5 * (14 + 24)) / 144, curbSf = (58.8 * 6 + 2 * 58.8 * 4.5) / 144;
  const benchSf = (24 * 24) / 2 / 144 + (Math.hypot(24, 24) * 20) / 144;
  near(wallsSf + nicheSf + curbSf, 84.27, "Tread's surfaceMetrics on the demo shower (no bench): 84.27 SF");
  near(w.faces.reduce((s, f) => s + f.tiledSf, 0) + w.curbs.reduce((s, x) => s + x.sf, 0), 90.99, "the wall model: 90.99 SF — Tread's 84.27 + the corner bench's 6.71 (S1 fix)", 0.02);
  near(w.faces.reduce((s, f) => s + f.benchSf, 0), benchSf, "corner bench = top triangle + hypotenuse face");
  const parts = surroundParts({ model: m, conditions: conds });
  const s = parts.surrounds[0];
  near(s.bandLf, 58.22, "KERDI-BAND 58.2 LF — Tread's 698.6\" (pan joint + board seams + corners + niche + curb + bench), off the model's edges", 0.02);
  eq(s.band.seams, 14, "board seams: floor(10.9' / 4') × 7'");
  const codes = s.lines.map((l) => l.code);
  ok(codes.includes("KB1212202440") && s.lines.find((l) => l.code === "KB1212202440").qty === 3, "3 × KERDI-BOARD 48×96, as Tread");
  ok(codes.includes("KSLT915/1830S") && codes.includes("KL1AR19EB140"), "tray KSLT915/1830S + KERDI-LINE 56\", as Tread");
  ok(codes.includes("KBSB610TA") && codes.includes("KERSB135KLR"), "the prefab triangular bench + its 135° kit");
  eq(s.lines.find((l) => l.code === "KERECK/FI2").qty, 2, "two inside corners");
  eq(s.lines.find((l) => l.code === "KERECK/FA2").qty, 2, "the curb's two outside corners");
  const band = parts.order.filter((l) => l.group === "Band");
  eq(band.map((l) => [l.code, l.qty]), [["KEBA100/125", 1]], "one 98'5\" band roll for 58.2 LF + 10%");
  ok(!parts.decisions.length, "the estimator picked the system: no decision");
}

// ── pony walls: Tread's corner enumeration, in feet ─────────────────────────────────────────
{
  const g = ponyGeom({ length_ft: 3, height_ft: 3.5, thickness_ft: IN(4), dry_face: true, cap: true, ends: ["butt", "tile"] });
  near(g.sf.total, 3 * 3.5 * 2 + 3 * IN(4) + IN(4) * 3.5, "wet + dry + cap + the one tiled end");
  eq(g.corners.map((c) => `${c.id}:${c.kind}`), ["cap-wet:outside_corner", "cap-dry:outside_corner", "far-wet:outside_corner", "far-dry:outside_corner", "far-cap:outside_corner"], "a butt end has no corners; the tiled end has three");
  const glass = ponyGeom({ length_ft: 3, height_ft: 3.5, dry_face: false, cap: false, ends: ["open", "butt"] });
  eq(glass.corners.map((c) => `${c.id}:${c.kind}`), ["cap-wet:top_exposed", "start-wet:exposed_end"], "stone cap, painted dry face, open end: only the wet face's tile edges");
  const c = compileSurround({ ...demo, ponies: [{ id: "p1", side: "front", height_ft: 3.5, thickness_ft: IN(4), at_ft: 0, length_ft: 2 }] }, { a: [0.4, 0.4], b: [0.4 + IN(58.8) / 100, 0.4], side: 1 }, geo);
  eq(c.wall.ponies[0].ends, ["butt", "tile"], "a front pony at the left return butts it; its far end stands free (tiled)");
  const m = modelOf([shapeOf("d2", "c9", c)], [cond("c9", "SHOWER WT")]);
  ok(m.walls[0].edges.some((e) => e.pony === "p1" && e.kind === "outside_corner"), "pony corners are model edges (trim + profiles)");
  ok(m.totals.ponySf > 0 && m.totals.tiledSf > m.totals.grossSf, "pony SF is in the tiled total");
}

// ── documents: the system comes from them, cited — or it is a decision ───────────────────────
{
  eq(classifyPartMention("Install Schluter KERDI waterproofing membrane at all shower walls"), ["membrane"], "KERDI membrane");
  eq(classifyPartMention("KERDI-BOARD-SN niche 12 x 28"), ["niche"], "a niche insert is not wall board");
  eq(classifyPartMention("1/2\" CEMENTITIOUS BACKER UNIT, BOND COAT, TILE"), ["backer"], "a backer detail");
  eq(classifyPartMention("Mapei Mapelastic AquaDefense at wet walls"), ["liquid"], "liquid-applied");
  ok(classifyPartMention("SOAP DISH | SCHLUTER SYSTEMS | CORNER SHELF, WAVE").includes("shelf"), "a Schluter shelf named in an accessory schedule");
  const c = compileSurround(tubSpec, anchor, geo);
  const conds = [cond("c1", "UNIT-WT TUB")];
  const m = modelOf([shapeOf("s1", "c1", c)], conds);
  const backer = [{ id: "d1", text: "TILE ON 1/2\" CEMENTITIOUS BACKER UNIT W/ BOND COAT", ref: "A3.12 detail", sheet_id: "S" }];
  const p1 = surroundParts({ model: m, conditions: conds, mentions: backer });
  eq(p1.decisions.length, 1, "backer only → a decision");
  eq([p1.decisions[0].body.carried, p1.decisions[0].body.options[0].label], ["A", "Schluter KERDI membrane (sheet)"], "…option A = the playbook's KERDI standard, carried");
  eq(p1.decisions[0].body.options[3].citations.length, 1, "…option D cites the backer detail");
  ok(p1.order.every((l) => l.group === "Trim" || l.carried), "every KERDI line says it is carried");
  const p2 = surroundParts({ model: m, conditions: conds, mentions: [{ id: "d2", text: "Schluter KERDI membrane behind all tub surround tile", ref: "09 30 00 2.3" }] });
  eq([p2.decisions.length, p2.surrounds[0].system, p2.surrounds[0].systemSource], [0, "KERDI", "document"], "a spec that names KERDI → document, no decision");
  const withRow = [cond("c1", "UNIT-WT TUB", { buildup: [{ key: "r1", item: "Mapei Mapelastic AquaDefense", role: "membrane", unit: "gal", basis: "wall_sf" }] })];
  const p3 = surroundParts({ model: modelOf([shapeOf("s1", "c1", c)], withRow), conditions: withRow });
  eq([p3.surrounds[0].system, p3.surrounds[0].systemSource], ["LIQUID", "buildup"], "the condition's own build-up row wins over the documents");
  ok(!p3.order.some((l) => /KEBA|KERECK/.test(l.code)), "a liquid system orders no KERDI-BAND / KERECK");
  const both = surroundParts({ model: m, conditions: conds, mentions: [...backer, { id: "d3", text: "RedGard at tub walls", ref: "note 4" }, { id: "d4", text: "KERDI at showers", ref: "note 5" }] });
  eq(both.decisions[0].body.context.startsWith("The documents name"), true, "two systems named → a conflict decision");
  // prefab parts only when named
  ok(!p2.order.some((l) => ["Pan", "Drain", "Curb", "Bench", "Niche"].includes(l.group)), "no tray, drain, curb, bench or niche insert unless the documents / estimator name one");
  // penetrations: derived, and said so
  eq(penetrationsOf(tubSpec), { valves: 1, pipes: 2, derived: true }, "a tub: valve + arm + spout (derived)");
  eq(penetrationsOf({ ...tubSpec, valves: 1, pipes: 1 }).derived, false, "typed counts are not derived");
}

// ── the parts follow WHAT THE BID ALREADY CARRIES : the project's own rows beat
// the playbook; a liquid membrane is its own system (gallons by coverage, pre-treat per its data sheet) ──
{
  const c = compileSurround(tubSpec, anchor, geo);
  const aqua = { key: "aq", item: "Mapelastic Aquadefense (waterproofing)", role: "membrane", unit: "gal", basis: "wall_sf", coverage: 60 };
  // C&W's shape: the builder's per-type tub condition has no rows; the job's UNIT-WT surround condition carries AquaDefense
  const conds = [cond("t1", "UNIT-WT TUB S1", { multiplier: 18 }), cond("wt", "UNIT-WT (tub/shower surround)", { buildup: [aqua, { key: "l", item: "Waterproofing labor", role: "labor", unit: "sf" }] })];
  const m = modelOf([shapeOf("s1", "t1", c)], conds);
  const p = surroundParts({ model: m, conditions: conds, mentions: [{ id: "b", text: "TILE ON 1/2\" CEMENTITIOUS BACKER UNIT", ref: "A3.12" }] });
  const s0 = p.surrounds[0];
  eq([s0.system, s0.systemSource, p.decisions.length], ["LIQUID", "project", 0], "the bid's own AquaDefense row beats the playbook — no KERDI decision");
  ok(/Mapelastic Aquadefense.*UNIT-WT \(tub\/shower surround\)/.test(s0.systemCites[0].ref), "…cited to the row and the condition that carries it");
  eq(systemOfRow({ item: "Waterproofing labor", role: "labor" }), null, "a labor row names no system");
  const planeLf = s0.band.pan + s0.band.corners;
  near(s0.liquid.planeLf, planeLf, "pre-treat runs the model's changes of plane: tub line + inside corners", 0.01);
  near(s0.liquid.pretreatSf, planeLf * 1, "…6\" each side = 12\" wide (the AquaDefense data sheet)", 0.01);
  near(s0.liquid.gal, (s0.tiledSf + planeLf) / 60, "gallons = (tiled SF + pre-treat SF) ÷ the row's 60 SF/gal", 0.01);
  ok(/60 SF\/gal — the data sheet's 60 SF\/gal for 2 coats/.test(s0.liquid.coverageFrom), "the row's coverage, checked against the data sheet (60 per 2 coats)");
  ok(!p.order.some((l) => /KEBA|KERECK|KMS|SETA|KERDI200/.test(l.code)) && !s0.lines.some((l) => /KERDI/.test(l.desc)), "no KERDI-BAND, KERECK, KERDI-SEAL, ALL-SET or KERDI on a liquid job");
  const wall = p.order.find((l) => l.group === "Walls");
  eq([wall.unit, wall.qty], ["gal", Math.ceil(18 * (s0.tiledSf + planeLf) / 60 - 1e-9)], "the job buys whole gallons once (×18)");
  ok(/pails: /.test(wall.need), "…with the data sheet's pail sizes");
  ok(!p.order.some((l) => l.group === "Fabric"), "reinforcing fabric is optional on AquaDefense's data sheet — not listed unless the bid names it");
  const seam = [...conds, cond("cp", "CPT-1", { labor_class: "broadloom", buildup: [{ key: "st", item: "Carpet seam tape", role: "sundry", unit: "lf" }] })];
  ok(!surroundParts({ model: modelOf([shapeOf("s1", "t1", c)], seam), conditions: seam }).order.some((l) => l.group === "Fabric"), "a carpet seam tape on the bid is not a membrane fabric");
  const withFab = [...conds, cond("x", "MISC", { buildup: [{ key: "f", item: "MAPEI Reinforcing Fabric 6\"", role: "sundry", unit: "lf" }] })];
  const pf = surroundParts({ model: modelOf([shapeOf("s1", "t1", c)], withFab), conditions: withFab });
  near(pf.order.find((l) => l.group === "Fabric").qty, 18 * planeLf, "a fabric the bid carries is listed at the changes of plane", 0.1);
  // the data sheet's coverage when the row has none; no coverage anywhere → SF, never an invented gallon
  const noCov = [cond("t1", "UNIT-WT TUB S1"), cond("wt", "UNIT-WT surround", { buildup: [{ ...aqua, coverage: undefined }] })];
  const pn = surroundParts({ model: modelOf([shapeOf("s1", "t1", c)], noCov), conditions: noCov });
  ok(/the data sheet \(60 SF\/gal for 2 coats\)/.test(pn.surrounds[0].liquid.coverageFrom), "no row coverage → the cited data sheet's");
  const red = [cond("t1", "UNIT-WT TUB S1"), cond("wt", "UNIT-WT surround", { buildup: [{ key: "r", item: "Custom RedGard waterproofing", role: "membrane", unit: "gal" }] })];
  const pr = surroundParts({ model: modelOf([shapeOf("s1", "t1", c)], red), conditions: red });
  eq([pr.surrounds[0].system, pr.surrounds[0].liquid.gal, pr.order.find((l) => l.group === "Walls").unit], ["LIQUID", null, "sf"], "a liquid with no coverage on file → SF, gallons wait on the data sheet");
  eq(liquidProductOf("Mapei Mapelastic AquaDefense").coats, 2, "AquaDefense: 2 coats per its data sheet");
  // two systems carried on the bid's rows → the Decision, each option cited to its row
  const two = [cond("t1", "UNIT-WT TUB S1"), cond("a", "TUB WT", { buildup: [aqua] }), cond("b", "SHOWER WT", { buildup: [{ key: "k", item: "Schluter KERDI 200", role: "membrane", unit: "roll" }] })];
  const p2 = surroundParts({ model: modelOf([shapeOf("s1", "t1", c)], two), conditions: two });
  eq([p2.decisions.length, p2.decisions[0].body.context.startsWith("The bid's own build-up rows carry")], [1, true], "two systems on the bid's rows → a conflict Decision");
  ok(p2.decisions[0].body.options[1].citations.some((x) => /Aquadefense/.test(x.ref)), "…option B cites the AquaDefense row");
  // the estimator's pick still wins over everything
  const pick = compileSurround({ ...tubSpec, waterproofing: "KERDI" }, anchor, geo);
  const pp = surroundParts({ model: modelOf([shapeOf("s1", "t1", pick)], conds), conditions: conds });
  eq([pp.surrounds[0].system, pp.surrounds[0].systemSource], ["KERDI", "estimator"], "the estimator's pick beats the bid's rows");
}

// ── a legend block that DESCRIBES a schedule row takes that row's scope (C&W ID 7.1 TR-2) ────
{
  // the words are the kind a trim legend carries; the clubhouse cove must not reach the unit tubs
  const row = { id: "fs1", source: "finish_schedule", tag: "TR-2", ref: "ID 7.1 TR-2",
    text: "Aluminum cove profile (Schluter-Dilex-AHK) ; GC to verify size & end cap or outside/inside corner accessories ; Wall inside corners or wall-to-floor base transitions" };
  const block = { id: "t1", source: "text", ref: "ID 7.1 p10",
    text: "SCHLUTER-DILEX-AHK ALUMINUM COVE PROFILE FOR WALL INSIDE CORNERS OR WALL TO FLOOR BASE TRANSITIONS NOTE: GC TO VERIFY SIZE & END CAP OR OUTSIDE/INSIDE CORNER ACCESSORIES" };
  const note = { id: "t2", source: "text", ref: "plan note 24", text: "Schluter DILEX-AHK at all wall inside corners" };
  const c = compileSurround(tubSpec, anchor, geo);
  const conds = [cond("c1", "UNIT-WT TUB")];
  const m1 = modelOf([shapeOf("s1", "c1", c)], conds, [row, block]);
  eq(m1.resolutions.c1.inside_corner.family, "SEALANT", "the TR-2 legend description stays TR-2's: unit tub inside corners are sealant");
  const m2 = modelOf([shapeOf("s1", "c1", c)], conds, [row, block, note]);
  eq(m2.resolutions.c1.inside_corner.family, "DILEX-AHK", "…a genuinely job-wide note still applies");
}

// ── one waterproofing question for every condition the documents leave open the same way ─────
{
  const c1 = compileSurround(tubSpec, anchor, geo), c2 = compileSurround({ ...tubSpec }, { a: [0.5, 0.5], b: [0.55, 0.5], side: 1 }, geo);
  const conds = [cond("t1", "UNIT-WT TUB S1", { multiplier: 18 }), cond("t2", "UNIT-WT TUB A1", { multiplier: 66 })];
  const m = modelOf([shapeOf("a", "t1", c1), shapeOf("b", "t2", c2)], conds);
  const p = surroundParts({ model: m, conditions: conds });
  eq([p.decisions.length, p.decisions[0].conditions], [1, ["t1", "t2"]], "two tub types, one question");
  near(p.decisions[0].sf, 84 * (5 + 64 / 12) * (70 / 12), "…sized on every copy", 0.02);
}

// ── rolls without prices: fewest rolls, then the least left over ────────────────────────────
{
  eq(coverRolls(20, KERDI_BAND).map((r) => [r.code, r.qty]), [["KEBA100/125/10M", 1]], "20 LF → one 32'10\" roll");
  // 1,100 LF: one 984' roll leaves 116 LF — 98'5" + 32'10" (15 LF over) beats a second 984' (868 over)
  eq(coverRolls(1100, KERDI_BAND).map((r) => [r.code, r.qty]), [["KEBA100/125/300", 1], ["KEBA100/125", 1], ["KEBA100/125/10M", 1]], "1,100 LF → 984' + 98'5\" + 32'10\"");
  eq(coverRolls(0, KERDI_BAND), [], "nothing → nothing");
  eq(pickTray(58.8, 36, "linear-perimeter").code, "KSLT915/1830S", "tray pick as Tread");
  eq(pickCurb(58.8).code, "KBSC1151501524", "curb pick as Tread");
  ok(pickCurb(70).note, "wider than 60\" says so");
}

console.log(`surround / showerParts: ${n} checks passed`);
