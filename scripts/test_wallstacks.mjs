// WALL STACKS : a wall line carries a vertical stack of bands, each its own finish
// from / to AFF — the interior-design elevation kind: TL-2 0–48", a TL-4 band 48–54", TL-2 54–60",
// paint above. One model (lib/wallModel.js, `wall.base_aff_ft` shared with the surround builder) read by
// the elevation, the tile layout and the 3D view. Hand-built geometry only — no client data here.
import assert from "node:assert/strict";
import { buildWallModel, wallModelPayload, stackRuns } from "../frontend/src/lib/wallModel.js";
import { classifyMention } from "../frontend/src/lib/wallProfiles.js";
import { wallElevationSvg, wallElevationSheetHtml } from "../frontend/src/lib/wallElevationSvg.js";
import { seedTileSetup, figureTileJob, tileLayout3d } from "../frontend/src/lib/tile/tileJob.js";
import { buildWallLayer, faceBase } from "../frontend/src/lib/scene3dWalls.js";
import { piecePolygon, clipRegion, clipPiece } from "../frontend/src/lib/scene3dTile.js";
import { applyShapeCommand } from "../frontend/src/lib/shapeCommands.js";

let n = 0;
const ok = (c, m) => { assert.ok(c, m); n++; };
const eq = (a, b, m) => { assert.deepEqual(a, b, m); n++; };
const near = (a, b, m, tol = 0.011) => { assert.ok(Math.abs(a - b) <= tol, `${m}: ${a} vs ${b}`); n++; };
const P = (x, y) => ({ x, y });
// a toilet room's wet wall wrapped as a U (8' + 5' + 8'), one polyline
const U = [[0, 0], [0, 8], [5, 8], [5, 0]];
const LEN = 21;
const run = (id, condId, h, base = null, extra = {}) => ({ id, condId, sheet: "s1", pts: U.map(([x, y]) => P(x, y)), heightFt: h,
  wall: { ...(base != null ? { base_aff_ft: base } : {}), ...(extra.wall || {}) }, label: extra.label || "", areaSf: LEN * h, vertsNorm: U.map(([x, y]) => [x / 100, y / 100]) });
const cond = (id, tag, extra = {}) => ({ id, finish_tag: tag, flooring_type: "porcelain", labor_class: "wall", multiplier: 1, ...extra });
const conds = [cond("tl2", "TL-2", { wall_top: "exposed" }), cond("tl4", "TL-4", { wall_top: "exposed" })];
const ROOM = [P(0.01, 0.01), P(4.99, 0.01), P(4.99, 7.99), P(0.01, 7.99)];
const model = (runs, mentions = []) => buildWallModel({ runs, conditions: conds, floorRingsBySheet: { s1: [ROOM] }, mentions });
const sumK = (m, kind) => m.walls.flatMap((w) => w.edges).filter((e) => e.kind === kind).reduce((s, e) => s + e.lengthFt, 0);

// ── as traced before stacks: TL-2 4'-6" and TL-4 6" both from the floor on the same run ─────────
const legacy = model([run("a", "tl2", 4.5), run("b", "tl4", 0.5)]);
{
  eq(legacy.walls.length, 2, "coincident runs never chain into one out-and-back wall — one wall per band");
  eq(legacy.walls.map((w) => !!w.stack), [true, true], "…linked as one stack");
  ok(legacy.walls.every((w) => w.warnings.some((x) => x.code === "stack_overlap")), "both from the floor: the overlap is flagged on the model (the double count)");
  near(sumK(legacy, "top_exposed"), 2 * LEN, "…and both tops still read exposed (two trims — what the stack fixes)");
}

// ── the stack: TL-2 0–4', TL-4 4'–4'-6", TL-2 4'-6"–5' ───────────────────────────────────────────
const runs = [run("a", "tl2", 4), run("b", "tl4", 0.5, 4), run("c", "tl2", 0.5, 4.5)];
const m = model(runs);
{
  eq(m.walls.length, 3, "three bands, three walls");
  const st = m.walls[0].stack;
  eq(st.bands.map((b) => [b.tag, b.fromFt, b.toFt]), [["TL-2", 0, 4], ["TL-4", 4, 4.5], ["TL-2", 4.5, 5]], "the stack bottom-up, AFF");
  eq(st.topFt, 5, "the stack tops out at 5'-0\"");
  ok(m.walls.every((w) => !w.warnings.some((x) => x.code === "stack_overlap")), "no overlap once each band starts where the one below ends");
  const by = (id) => m.walls.find((w) => w.runIds.includes(id));
  eq([by("a").faces[0].bottom, by("b").faces[0].bottom, by("c").faces[0].bottom], ["floor", "band", "band"], "bottoms: floor, then band joints");
  eq([by("a").faces[0].top, by("b").faces[0].top, by("c").faces[0].top], ["band", "band", "exposed"], "only the top band has a top edge");
  near(sumK(m, "band_joint"), 2 * LEN, "two band joints the length of the wall");
  near(sumK(m, "top_exposed"), LEN, "ONE top trim (the stack's), not one per band");
  near(sumK(m, "bottom_floor"), LEN, "one floor line");
  ok(m.walls.flatMap((w) => w.edges).filter((e) => e.kind === "band_joint").every((e) => !e.profile), "a band joint gets no profile (and no sealant) when the documents name none");
  eq(m.profiles.map((p) => [p.family, p.lfByKind]), [["JOLLY", { top_exposed: LEN, exposed_end: 2 * 5 }]], "trim = the one top edge + the two open ends' full 5' (band by band), carried JOLLY");
  near(sumK(m, "inside_corner"), 2 * 5, "inside corners run the full 5' (summed band by band)");
  // SF per finish is length × height, untouched by a start height
  const sf = (tag) => m.walls.filter((w) => w.faces[0].cond.finish_tag === tag).reduce((s, w) => s + w.faces.reduce((t, f) => t + f.tiledSf, 0), 0);
  near(sf("TL-2"), LEN * 4.5, "TL-2 = 21 LF × 4'-6\" as before the stack");
  near(sf("TL-4"), LEN * 0.5, "TL-4 = 21 LF × 6\"");
  // the payload (MCP get_wall_model, the tile job)
  const pay = wallModelPayload(m);
  const pb = pay.walls.find((w) => w.run_ids.includes("b"));
  eq([pb.base_aff_ft, pb.faces[0].base_aff_ft, pb.faces[0].top_aff_ft, pb.stack.bands.length], [4, 4, 4.5, 3], "payload: the band's datum, its top AFF and the stack");
}

// ── start heights alone: a floating band has an exposed bottom; no stack when nothing coincides ──
{
  const f = model([run("x", "tl4", 0.5, 3)]);
  eq([f.walls[0].stack ?? null, f.walls[0].faces[0].bottom], [null, "exposed"], "a lone band at 3' AFF: no stack, an exposed bottom edge");
  ok(f.walls[0].edges.some((e) => e.kind === "bottom_exposed" && e.profile === "JOLLY"), "…trimmed (carried like any exposed tile edge)");
  const g = model([run("y", "tl2", 4)]);
  eq([g.walls[0].stack ?? null, g.walls[0].faces[0].bottom, g.walls[0].faces[0].baseAff], [null, "floor", 0], "an ordinary run is untouched");
  eq(stackRuns([{ id: "p", sheet: "s", pts: [P(0, 0), P(1, 0)], heightFt: 1, baseAff: 0, wall: {} }, { id: "q", sheet: "s", pts: [P(1, 0), P(0, 0)], heightFt: 1, baseAff: 1, wall: {} }]).length, 1, "a run traced the other way round is the same wall line");
}

// ── a band joint takes a profile only when a document says so ──────────────────────────────────
{
  const c = classifyMention("Schluter SCHIENE between wall tile types at the accent band");
  ok(c.targets.includes("band_joint") && !c.generic, "a SCHIENE 'between tile' sentence targets band joints");
  eq(classifyMention("Schluter JOLLY at all exposed tile edges").targets.includes("band_joint"), false, "a generic trim sentence does not reach band joints");
  const md = model(runs, [{ id: "d1", text: "Schluter SCHIENE between wall tile types at the accent band", ref: "09 30 00 3.4" }]);
  ok(md.walls.flatMap((w) => w.edges).filter((e) => e.kind === "band_joint").every((e) => e.profile === "SCHIENE" && e.profileSource === "document"), "…then every band joint is SCHIENE, from the document");
}

// ── the elevation draws the whole stack at its AFF ─────────────────────────────────────────────
{
  const w = m.walls.find((x) => x.runIds.includes("b"));
  const svg = wallElevationSvg(w, { stackWalls: m.walls, tagOf: (id) => conds.find((c) => c.id === id)?.finish_tag || id });
  eq((svg.match(/data-stack-band=/g) || []).length, 2 * 3, "the two other bands' faces are drawn with it (3 faces each)");
  ok(/data-aff="4"/.test(svg) && /data-aff="4\.5"/.test(svg) && /data-aff="5"/.test(svg) && />floor</.test(svg), "AFF ticks at every band boundary");
  ok(/data-stack-current/.test(svg) && /data-edge="band_joint"/.test(svg), "this band outlined; band joints drawn");
  const alone = wallElevationSvg(w, {});
  ok(!/data-stack-band/.test(alone), "without the stack walls a band draws alone (as before)");
  const plain = model([run("y", "tl2", 4)]);
  eq(wallElevationSvg(plain.walls[0], { stackWalls: plain.walls }), wallElevationSvg(plain.walls[0], {}), "a wall that is not a stack draws byte-identically");
  ok((wallElevationSheetHtml(m, {}).match(/data-stack-current/g) || []).length === 3, "the printed sheet draws each band's page with its stack");
}

// ── tile layout: each band laid on its own (TL-2 below AND above the TL-4 band) ─────────────────
{
  const tc = conds.map((c) => ({ ...c, buildup: [{ role: "finish", item: c.id === "tl4" ? "Porcelain 2x8 herringbone" : "Porcelain 12x24", unit: "sf" }] }))
    .map((c) => ({ ...c, tile_setup: seedTileSetup(c).tile_setup }));
  const pay = wallModelPayload(buildWallModel({ runs: [run("a", "tl2", 4), run("b", "tl4", 0.5, 4), run("c", "tl2", 0.5, 4.5)], conditions: tc, floorRingsBySheet: { s1: [ROOM] } }));
  const job = figureTileJob({ conditions: tc, wall: pay });
  const fields = job.regions.filter((r) => r.kind === "wall" && r.strip.kind === "field");
  eq(fields.map((r) => [r.condId, r.strip.H]).sort(), [["tl2", 0.5], ["tl2", 4], ["tl4", 0.5]], "three strips: TL-2 4', TL-4 6\", TL-2 6\" — laid separately");
  near(job.byCond.tl2.primary.netSf, LEN * 4.5, "TL-2 laid net = both of its bands");
  const upper = fields.find((r) => r.condId === "tl2" && r.strip.H === 0.5);
  ok(upper.counts.cut > 0 && upper.counts.full === 0, "the 6\" TL-2 band above the accent is all cut pieces off 12×24 (correct cuts, not a continuation of the lower band)");
  const t3 = tileLayout3d(job, tc);
  const bFace = pay.walls.find((w) => w.run_ids.includes("b")).faces[0].id;
  // the contract hands over WHOLE pieces (fix/herringbone-3d); the view cuts them to the band
  const vOf = (p) => piecePolygon(p).map(([, v]) => v);
  ok(t3.faces[bFace]?.pieces.length > 0 && t3.faces[bFace].pieces.every((p) => Math.min(...vOf(p)) < 0.5 - 1e-4 && Math.max(...vOf(p)) > 1e-4), "3D contract: the TL-4 band's pieces reach into its own 6\" (face-local v)");
  const bandFace = pay.walls.find((w) => w.run_ids.includes("b")).faces[0];
  const bandClip = clipRegion([[0, 0], [bandFace.width_ft, 0], [bandFace.width_ft, 0.5], [0, 0.5]]);
  ok(t3.faces[bFace].pieces.flatMap((p) => clipPiece(piecePolygon(p), bandClip)).every((q) => q.poly.every(([, v]) => v >= -1e-6 && v <= 0.5 + 1e-6)), "…and cut to the band, every drawn piece sits in its 6\"");
}

// ── 3D: each band stands at its own datum; no false double count ─────────────────────────────────
{
  const m3 = model([run("a", "tl2", 4), run("b", "tl4", 0.5, 4), run("c", "tl2", 0.5, 4.5)]);
  m3.walls.forEach((w) => { w.sheet_id = "s1"; });
  const b = m3.walls.find((w) => w.runIds.includes("b")).faces[0];
  eq([faceBase(b).base, faceBase(b).from], [4, "run"], "the TL-4 band stands at 4'-0\" (the run's base_aff_ft)");
  const L = buildWallLayer({ model: m3, sheetId: "s1", conditions: conds });
  ok(!L.notes.some((x) => /overlapping|counted twice/.test(x.text)), "no double-count note once the bands are stacked");
  const tl4q = L.quads.filter((q) => q.layer === "tile" && q.condId === "tl4");
  ok(tl4q.length && tl4q.every((q) => q.pts.every((p) => p[1] >= 4 - 1e-9 && p[1] <= 4.5 + 1e-9)), "TL-4 drawn between 4'-0\" and 4'-6\"");
  ok(!L.quads.some((q) => q.layer === "context" && (q.shapeId === "a" || q.shapeId === "b")), "no context wall drawn over a band that carries another");
  ok(L.quads.some((q) => q.layer === "context" && q.shapeId === "c"), "context (paint) above the stack's top band");
  const legacy3 = model([run("a", "tl2", 4.5), run("b", "tl4", 0.5)]);
  legacy3.walls.forEach((w) => { w.sheet_id = "s1"; });
  ok(buildWallLayer({ model: legacy3, sheetId: "s1", conditions: conds }).notes.some((x) => /counted twice/.test(x.text)), "as traced (both from the floor) it is still flagged — a real overlap");
}

// ── the stack command: ONE undo entry that patches runs and adds a band, exactly inverted ─────────
{
  const shapes = [{ id: "a", condition_id: "tl2", measure_role: "surface_area", height_ft: 4.5, computed: { area_sf: 94.5 } }, { id: "z", condition_id: "x" }];
  const cmd = { type: "stack", rows: [{ id: "a", set: { height_ft: 4, height_override: true, computed: { area_sf: 84 } } }],
    adds: [{ id: "a2", condition_id: "tl2", measure_role: "surface_area", height_ft: 0.5, height_override: true, wall: { base_aff_ft: 4.5 }, computed: { area_sf: 10.5 } }] };
  const r = applyShapeCommand(shapes, cmd);
  eq(r.shapes.map((s) => [s.id, s.height_ft ?? null, s.wall?.base_aff_ft ?? null]), [["a", 4, null], ["z", null, null], ["a2", 0.5, 4.5]], "split: the lower band re-heighted, the upper added");
  near(r.shapes.filter((s) => s.condition_id === "tl2").reduce((t, s) => t + s.computed.area_sf, 0), 94.5, "…the same total SF");
  const back = applyShapeCommand(r.shapes, r.inverse);
  eq(back.shapes, shapes, "undo restores the input exactly (height_override absent again, the band gone)");
  eq(applyShapeCommand(shapes, { type: "stack", rows: [{ id: "nope", set: { height_ft: 1 } }] }).inverse, null, "a command that matched nothing records nothing");
}

console.log(`test_wallstacks: ${n} checks passed`);
