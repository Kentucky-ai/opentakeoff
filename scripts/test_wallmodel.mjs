// The shared WALL MODEL (lib/wallModel.js), its trim profiles (lib/wallProfiles.js) and the developed
// elevation (lib/wallElevationSvg.js). Hand-built geometry only — no client data in the repo. The
// document strings in the classify block are the kinds of sentence real sets carry (a plan note, a
// spec paragraph, a legend row), typed here, not copied from a client file.
import assert from "node:assert/strict";
import { buildWallModel, wallModelPayload, wallRunsFromShapes, floorRingsFromShapes, topOf } from "../frontend/src/lib/wallModel.js";
import { classifyMention, assignWallProfiles, stickPlan, SCHLUTER_STICK_FT, mentionTags, PROFILE_FAMILIES } from "../frontend/src/lib/wallProfiles.js";
import { wallElevationSvg, wallElevationSheetHtml } from "../frontend/src/lib/wallElevationSvg.js";
import { chainWallRuns, unwrapWallChain } from "../frontend/src/lib/membranes.js";

let n = 0;
const ok = (c, m) => { assert.ok(c, m); n++; };
const eq = (a, b, m) => { assert.deepEqual(a, b, m); n++; };
const near = (a, b, m, tol = 0.011) => { assert.ok(Math.abs(a - b) <= tol, `${m}: ${a} vs ${b}`); n++; };
const P = (x, y) => ({ x, y });
// verts_norm = plan feet ÷ 100 (a 100-ft sheet) — what a Decisions citation boxes on the canvas
const run = (id, condId, pts, h, extra = {}) => ({ id, condId, sheet: "s1", pts: pts.map(([x, y]) => P(x, y)), heightFt: h, wall: {}, label: "", areaSf: 0,
  vertsNorm: pts.map(([x, y]) => [x / 100, y / 100]), ...extra });
const cond = (id, tag, extra = {}) => ({ id, finish_tag: tag, flooring_type: "ceramic", labor_class: "wall", multiplier: 1, ...extra });
const rect = (x0, y0, x1, y1) => [P(x0, y0), P(x1, y0), P(x1, y1), P(x0, y1)];
const sumBy = (edges, kind) => edges.filter((e) => e.kind === kind).reduce((m, e) => m + e.lengthFt, 0);
const withArea = (r) => ({ ...r, areaSf: r.pts.slice(1).reduce((m, q, i) => m + Math.hypot(q.x - r.pts[i].x, q.y - r.pts[i].y), 0) * r.heightFt });

// ── stickPlan: a cut plan, never net ÷ stick ─────────────────────────────────────────────────
{
  near(SCHLUTER_STICK_FT, 8.2021, "the stick is 2.5 m = 8'2½\"", 1e-4);
  // a restroom's wainscot top: 5.6 / 9.65 / 5.6 / 4.95 / 1.4 = 27.2 LF. 9.65 > one stick → 8.202 + 1.448.
  // Best fit decreasing: [8.202] [5.6+1.448] [5.6+1.4] [4.95] = 4 sticks; ceil(27.2 / 8.202) = 4 too.
  const p = stickPlan([5.6, 1.4, 4.95, 5.6, 9.65]);
  eq([p.sticks, p.naiveSticks, p.spliced, p.pieces], [4, 4, 1, 6], "restroom top: 4 sticks, one splice");
  near(p.dropFt, 4 * SCHLUTER_STICK_FT - 27.2, "drop = 4 sticks − 27.2 LF");
  // two exposed ends at 8'-0" each take their own stick (8.0 + 8.0 > 8.2): the cut plan says 2,
  // net ÷ stick says ceil(16 / 8.202) = 2 as well — but 3 × 6' pieces need 3 sticks where ÷ says 3
  eq(stickPlan([8, 8]).sticks, 2, "two 8' ends = 2 sticks");
  eq([stickPlan([6, 6, 6]).sticks, stickPlan([6, 6, 6]).naiveSticks], [3, 3], "three 6' pieces = 3 sticks");
  // where the cut plan and the division part: 4 × 5' = 20 LF → ÷ says 3, the sticks say 4
  eq([stickPlan([5, 5, 5, 5]).sticks, stickPlan([5, 5, 5, 5]).naiveSticks], [4, 3], "4 × 5' pieces: 4 sticks, not ceil(20/8.2) = 3");
  // two 4' pieces share a stick
  eq(stickPlan([4, 4]).sticks, 1, "two 4' pieces share one stick");
  eq(stickPlan([]).sticks, 0, "nothing → nothing");
}

// ── classifyMention: which family, which edges, floor or wall ──────────────────────────────────
{
  const note = classifyMention("Provide clear anodized aluminum edge trim (Schluter 'Jolly') for full height of wall @ external corners & all locations where tile ends.");
  eq([note.family, note.floor, note.generic], ["JOLLY", false, false], "plan note: JOLLY, a wall sentence, specific");
  ok(note.targets.includes("outside_corner") && note.targets.includes("top_exposed") && note.targets.includes("exposed_end"), "…at external corners and where tile ends");
  eq(note.specs.finish, "CLEAR ANODIZED", "finish read");
  const legend = classifyMention("Porcelain Tile ; 6\"x18\" ; Restrooms, Stack bond, Use w/ Grout G-05, Schluter Jolly MBW Matte White 8mm A80MBW");
  eq([legend.family, legend.generic, legend.floor], ["JOLLY", true, false], "legend row: JOLLY, generic (no location words)");
  eq([legend.specs.size, legend.specs.code, legend.specs.finish], ["8 mm", "A80MBW", "MATTE WHITE"], "size / code / finish off the row");
  eq(classifyMention("2.10 ACCESSORIES A. Edging and Transition Strips for floor tile: Schluter Systems. 2. Miter corners"), null, "a manufacturer name with no family is not a mention");
  ok(classifyMention("CUT 12\"X24\" FLOOR TILE W/ BRUSHED NICKEL SCHLUTER STRIP CAP JOLLY").floor, "a cut floor-tile BASE cap is not a wall edge");
  ok(classifyMention("HARD SURFACE EDGE PROTECTION (SCHLUTER RENO-T OR EQUAL) TILE OR STONE FLOOR").floor, "RENO is a floor transition");
  const bull = classifyMention("ALL TRANSITIONS BETWEEN PORCELAIN WALL TILE AND PAINT SHALL BE MADE WITH A BULLNOSE TRIM ELEMENT THAT MATCHES TILE USED.");
  eq([bull.family, bull.floor, bull.targets.sort()], ["BULLNOSE", false, ["exposed_end", "top_exposed"]], "wall tile to paint → bullnose on exposed edges");
  const metal = classifyMention("K. Metal Edge Strips: Install where exposed edge of cut tile wainscot is exposed to painted wall above.");
  eq([metal.family, PROFILE_FAMILIES[metal.family].generic, metal.targets.sort()], ["METAL_EDGE", true, ["exposed_end", "top_exposed"]], "a metal edge with no product named");
  eq(classifyMention("EDGE PROTECTION (SCHLUTER QUADEC OR EQUAL)").family, "QUADEC", "QUADEC");
  const cove = classifyMention("CT-10 CERAMIC TILE BASE FIELD - PUBLIC RESTROOMS SCHLUTER DILEX-AHK COVE BASE BRUSHED CHROME");
  eq(cove.family, "DILEX-AHK", "DILEX-AHK before DILEX");
  eq(classifyMention("Schluter-JOLLY at outside corners").targets, ["outside_corner"], "JOLLY at outside corners → outside corners only");
  eq(classifyMention("KERDI-BOARD-SN shower niche 12\" x 28\" w/ frame").family, "KERDI-BOARD-SN", "a niche product");
  eq(classifyMention("KERDI-BOARD-SN shower niche 12\" x 28\" w/ frame").targets.length, 0, "…is not an edge profile");
}

// ── assignWallProfiles: override > tag-scoped > job-wide > decision ─────────────────────────────
{
  const need = [{ condId: "c1", tag: "WT-03", kinds: ["top_exposed", "outside_corner", "inside_corner"] }, { condId: "c2", tag: "WT-9", kinds: ["top_exposed"] }];
  const mentions = [
    { id: "m1", source: "finish_schedule", tag: "WT-03", text: "Porcelain tile, Schluter Jolly MBW 8mm A80MBW", ref: "legend WT-03" },
    { id: "m2", source: "spec", text: "Schluter-RONDEC at outside corners", ref: "09 30 00 2.4.B" },
    { id: "m3", source: "text", text: "CUT FLOOR TILE W/ SCHLUTER STRIP CAP JOLLY", row_text: "FTB-01", ref: "legend FTB-01" },
  ];
  const { byCond } = assignWallProfiles(need, mentions, {}, {}, ["WT-03", "WT-9", "FTB-01"]);
  eq([byCond.c1.top_exposed.family, byCond.c1.top_exposed.scope], ["JOLLY", "tag"], "WT-03 top: its own legend row");
  // WT-03 outside corners: its legend row is generic (tier 2) and beats the job-wide specific note (tier 3)
  eq(byCond.c1.outside_corner.family, "JOLLY", "a tag's own row beats a job-wide sentence");
  eq([byCond.c1.inside_corner.family, byCond.c1.inside_corner.source], ["SEALANT", "default"], "inside corners default to sealant, no decision");
  eq([byCond.c2.top_exposed.family, byCond.c2.top_exposed.source], [null, "decision"], "WT-9 top: nothing names it → decision (the base cap row is FTB-01's)");
  const { byCond: b2 } = assignWallProfiles([{ condId: "c2", tag: "WT-9", kinds: ["outside_corner"] }], mentions, {}, {}, ["WT-9", "WT-03", "FTB-01"]);
  eq([b2.c2.outside_corner.family, b2.c2.outside_corner.scope], ["RONDEC", "job"], "WT-9 outside corners: the job-wide spec sentence");
  // conflict: two families named job-wide for the same edge → decision citing both
  const { byCond: b3 } = assignWallProfiles([{ condId: "c", tag: "WT-1", kinds: ["outside_corner"] }],
    [{ text: "JOLLY at outside corners" }, { text: "QUADEC at external corners" }]);
  eq([b3.c.outside_corner.source, b3.c.outside_corner.conflict], ["decision", ["JOLLY", "QUADEC"]], "a conflict is a decision, both cited");
  // estimator override wins over everything
  const { byCond: b4 } = assignWallProfiles(need, mentions, { c1: { top_exposed: "RONDEC" } }, {}, []);
  eq([b4.c1.top_exposed.family, b4.c1.top_exposed.source], ["RONDEC", "estimator"], "the estimator's pick wins");
  // generic metal edge only → decision flagged genericOnly
  const { byCond: b5 } = assignWallProfiles([{ condId: "c", tag: "PT-1", kinds: ["top_exposed"] }], [{ text: "Metal Edge Strips: install where exposed edge of cut tile wainscot is exposed to painted wall above" }]);
  ok(b5.c.top_exposed.genericOnly && b5.c.top_exposed.source === "decision", "a spec that wants a metal edge but names none → decision");
  eq(mentionTags({ text: "USE W/ GROUT G-5 SCHLUTER JOLLY", row_text: "WT-04(C) | PORCELAIN TILE" }, ["WT-04(C)", "WT-03"]), ["WT04(C)"], "a legend row's tag scopes it");
}

// ── a U shower: three runs, a floor inside, exposed ends ─────────────────────────────────────
{
  // plan (ft): L (0,0)→(0,4), back (0,4)→(6,4), R (6,0)→(6,4); drawn as 3 separate runs, R drawn backwards
  const runs = [run("L", "c", [[0, 0], [0, 4]], 8), run("B", "c", [[0, 4], [6, 4]], 8), run("R", "c", [[6, 0], [6, 4]], 8)].map(withArea);
  const floor = { s1: [rect(0, 0, 6, 4)] };            // the pan inside the U
  const m = buildWallModel({ runs, conditions: [cond("c", "WT-1")], floorRingsBySheet: floor });
  eq(m.walls.length, 1, "three runs → one wall");
  const w = m.walls[0];
  eq([w.closed, w.faceFrom, w.faces.length, w.lengthFt], [false, "floor", 3, 14], "open, faces by the floor, 3 faces, 4+6+4");
  eq(w.joints.map((j) => j.kind), ["inside", "inside"], "two inside corners");
  eq([w.ends.start, w.ends.end, w.gap], ["exposed", "exposed", null], "ends exposed (6' apart but not in line with an end segment)");
  near(sumBy(w.edges, "inside_corner"), 16, "inside corners 2 × 8'");
  near(sumBy(w.edges, "exposed_end"), 16, "exposed ends 2 × 8'");
  near(sumBy(w.edges, "top_exposed"), 14, "top 14 LF (height unknown → exposed, carried)");
  near(sumBy(w.edges, "bottom_floor"), 14, "floor line 14 LF");
  near(w.faces.reduce((s, f) => s + f.tiledSf, 0), 112, "tiled 14 × 8");
  near(m.totals.measuredSf, 112, "the runs measure the same 112 SF");
  // no document → JOLLY carried with decisions for top and exposed ends, and the top-of-tile question
  eq(m.profiles.map((p) => [p.family, p.lf, p.carried]), [["JOLLY", 30, true]], "JOLLY 30 LF carried");
  eq(m.decisions.map((d) => d.edge_kind).sort(), ["exposed_end", "top", "top_exposed"], "3 decisions");
  const d = m.decisions.find((x) => x.edge_kind === "exposed_end");
  eq([d.body.carried, d.body.recommended, d.body.options[0].label], ["A", "A", "Schluter-JOLLY"], "option A carried + recommended");
  // #357 refuses a question with no citation at all: every wall decision cites the run on the canvas
  eq(d.body.citations[0].sheet_id, "s1", "cites the sheet");
  eq(d.body.citations[0].bbox_norm.map((v) => Math.round(v * 1000) / 1000), [0, 0, 0.08, 0.06], "…boxed around the run (padded 0.02)");
  ok(m.decisions.every((x) => x.body.citations.length >= 1 && x.body.options.length >= 2), "every decision is askable (cited, ≥ 2 options)");
  // matches lib/membranes.js on the same runs (the #364 corner rule)
  const [ch] = chainWallRuns(runs.map((r) => ({ ...r })));
  const un = unwrapWallChain(ch, floor.s1);
  eq([un.inside, un.outside, un.unknown], [2, 0, 0], "membranes.js reads the same two inside corners");
  near(un.lengthFt, w.lengthFt, "…and the same unwrapped length");
  // junctions: JOLLY has no inside-corner piece → the top's two inside turns are field-mitred
  eq(m.profiles[0].junctions.in_turn, 2, "two inside turns of the top trim");
  eq(Object.keys(m.profiles[0].pieceCounts).length, 0, "JOLLY sells no inside corner");
}

// ── a tub surround: the tub is not a floor region and the bedroom behind is ────────────────────
{
  const runs = [run("L", "c", [[0, 0], [0, 2.5]], 6.5, { label: "tub surround wall 1/3" }), run("B", "c", [[0, 2.5], [5, 2.5]], 6.5), run("R", "c", [[5, 2.5], [5, 0]], 6.5)];
  const floors = { s1: [rect(-10, 2.6, 20, 20), rect(-10, -10, 20, -0.1)] };  // rooms behind and in front, none inside the tub
  const m = buildWallModel({ runs, conditions: [cond("c", "WT-2")], floorRingsBySheet: floors });
  eq([m.walls[0].faceFrom, m.walls[0].joints.map((j) => j.kind)], ["surround", ["inside", "inside"]], "a tub surround is tiled inside its U");
  eq(m.walls[0].faces[0].bottom, "tub", "a tub run's bottom is the tub line");
  const flip = buildWallModel({ runs: runs.map((r, i) => (i === 0 ? { ...r, wall: { flip_face: true } } : r)), conditions: [cond("c", "WT-2")], floorRingsBySheet: floors });
  eq(flip.walls[0].joints.map((j) => j.kind), ["outside", "outside"], "the estimator's flip inverts every corner");
}

// ── a closed room with a header over the door (the tile above an opening, drawn as its own run) ─
{
  // room 10 × 8, run starts at the door jamb (10,5) and goes round to (10,8); header 3' tall over (10,5)-(10,8)
  const main = withArea(run("M", "c", [[10, 5], [10, 0], [0, 0], [0, 8], [10, 8]], 10));
  const header = withArea(run("H", "c", [[10, 4.9], [10, 8.1]], 3));
  const m = buildWallModel({ runs: [main, header], conditions: [cond("c", "WALL TILE - FLOOR TO CEILING")], floorRingsBySheet: { s1: [rect(0, 0, 10, 8)] } });
  eq(m.walls.length, 1, "the header joins the run into one wall");
  const w = m.walls[0];
  eq([w.closed, w.faces.length], [true, 5], "closed by the header, 5 faces");
  const hf = w.faces.find((f) => f.header);
  near(hf.len, 3, "the opening face spans the gap (3'), not the header's own 3.2'");
  eq(hf.openings.map((o) => [o.kind, o.inferred, o.sill, o.head]), [["door", "header_run", 0, 7]], "a door under the header, head = 10 − 3");
  eq(w.joints.map((j) => j.kind), ["inside", "inside", "inside", "inside", "flat"], "4 inside corners + the flat jamb joint");
  eq(w.faces.map((f) => f.top), ["ceiling", "ceiling", "ceiling", "ceiling", "ceiling"], "\"floor to ceiling\" → no top trim");
  near(sumBy(w.edges, "bottom_floor"), 33, "floor line = perimeter 36 − the 3' door");
  // opening_frame: door head 3 + both jambs 7 + 7 = 17; the corner at the door side only runs above the head
  near(sumBy(w.edges, "opening_frame"), 17, "door head + two jambs");
  near(sumBy(w.edges, "inside_corner"), 3 * 10 + 3, "3 full corners + 3' above the door in the 4th");
  near(hf.tiledSf, 9, "header face tiles 3 × 3");
  near(w.faces.reduce((s, f) => s + f.tiledSf, 0), 33 * 10 + 9, "tiled = runs minus door");
  eq(m.decisions.length, 0, "nothing to ask: no exposed edges");
  eq(m.profiles.length, 0, "no trim");
}

// ── a restroom traced wall by wall, two finishes, a door gap ───────────────────────────────────
{
  const runs = [
    run("A", "c3", [[0, 0], [0, 5.6]], 8), run("C", "c3", [[9.65, 0], [9.65, 5.6]], 8), run("D", "c3", [[0, 0], [9.65, 0]], 8),
    run("B1", "c4", [[0, 5.6], [4.95, 5.6]], 8), run("B2", "c4", [[8.25, 5.6], [9.65, 5.6]], 8),
  ].map(withArea);
  const conds = [cond("c3", "WT-03"), cond("c4", "WT-04(C)")];
  const m = buildWallModel({ runs, conditions: conds, floorRingsBySheet: { s1: [rect(0, 0, 9.65, 5.6)] },
    mentions: [{ id: "a", source: "finish_schedule", tag: "WT-03", text: "Schluter Jolly MBW 8mm A80MBW" }, { id: "b", source: "finish_schedule", tag: "WT-04(C)", text: "Schluter Jolly TSSG 8mm A80TSSG" }] });
  eq(m.walls.length, 1, "five runs, two conditions → one room");
  const w = m.walls[0];
  eq([w.closed, w.gap?.widthFt, w.ends.start, w.ends.end], [false, 3.3, "jamb", "jamb"], "a 3.3' door gap: both ends are jambs");
  eq(w.joints.filter((j) => j.kind === "inside").length, 4, "4 inside corners");
  near(sumBy(w.edges, "top_exposed"), 27.2, "top edge 5.6 + 9.65 + 5.6 + 4.95 + 1.4 = 27.2");
  eq(m.profiles.map((p) => [p.family, p.lf, p.sticks, p.sources]), [["JOLLY", 27.2, 4, ["document"]]], "JOLLY 27.2 LF from each tag's own row, 4 sticks");
  near(sumBy(w.edges, "opening_frame"), 16, "two jambs 8' — frames, no trim");
  eq(m.decisions.map((d) => d.edge_kind), ["top"], "only the top-of-tile question (8' could meet a ceiling)");
  eq(m.profiles[0].junctions.end, 2, "the top trim stops at the two jambs");
  // a single straight run is never its own door gap
  const one = buildWallModel({ runs: [withArea(run("X", "c3", [[0, 0], [4, 0]], 8))], conditions: conds });
  eq([one.walls[0].gap, one.walls[0].ends.start], [null, "exposed"], "a straight run has exposed ends, no gap");
}

// ── niche, bench, curb and a window on a shower; RONDEC pieces ────────────────────────────────
{
  const r = withArea(run("B", "c", [[0, 0], [5, 0]], 8));
  r.wall = {
    niches: [{ id: "n1", u_ft: 1, sill_ft: 4, width_ft: 1, height_ft: 2, depth_ft: 0.25 }],
    benches: [{ id: "b1", u_ft: 3, width_ft: 2, depth_ft: 1.25, height_ft: 1.5 }],
    openings: [{ id: "o1", kind: "window", u_ft: 3, width_ft: 1.5, sill_ft: 5, head_ft: 7 }],
    curbs: [{ id: "k1", length_ft: 3, height_ft: 0.5, depth_ft: 0.375 }],
    top: "ceiling",
  };
  const m = buildWallModel({ runs: [r], conditions: [cond("c", "WT-5")], mentions: [{ text: "Schluter-RONDEC at all exposed tile edges, niches, curbs and benches" }] });
  const w = m.walls[0], f = w.faces[0];
  near(f.nicheReturnSf, 2 * 0.25 * (1 + 2), "niche returns 2d(w+h) = 1.5 SF");
  near(f.openingsSf, 1.5 * 2, "window 1.5 × 2");
  // bench 2' long at the run's far end (u 3..5): the far end stands free (the run ends there, no inside corner)
  eq([f.benches[0].endL, f.benches[0].endR], ["free", "free"], "both bench ends free on a straight wall");
  near(f.benchSf, 2 * 1.25 + 2 * 1.5 + 2 * 1.25 * 1.5, "bench top + front + two ends");
  near(f.tiledSf, 40 - 3 + 1.5 + f.benchSf, "tiled = 40 − window + returns + bench");
  near(sumBy(w.edges, "niche_edge"), 6, "niche frame 2(w+h)");
  near(sumBy(w.edges, "opening_edge"), 2 * 2 + 2 * 1.5, "window edges");
  near(sumBy(w.edges, "curb_edge"), 6, "curb: two top arrises × 3'");
  near(w.curbs[0].sf, 3 * 0.375 + 2 * 3 * 0.5, "curb top + both faces");
  const rd = m.profiles.find((p) => p.family === "RONDEC");
  ok(rd && rd.sources.includes("document"), "RONDEC from the document");
  eq(rd.pieceCounts["RONDEC 2-leg outside corner (E2L/…)"], 4, "4 in-plane corners around the niche frame");
  eq(rd.pieceCounts["RONDEC outside corner (E/…)"], 2, "the bench's two free ends");
  near(m.totals.tiledSf, f.tiledSf + w.curbs[0].sf, "totals add the curb");
  const pay = wallModelPayload(m);
  eq(pay.walls[0].faces[0].strip.holes_ft.length, 2, "the tile engine's strip: the window and the niche are holes");
  eq(pay.walls[0].faces[0].strip.ring_ft, [[0, 0], [5, 0], [5, 8], [0, 8]], "…in a 5 × 8 ring");
  ok(!/price|cost|\$/i.test(JSON.stringify(pay)), "the payload is dollar-free");
  const svg = wallElevationSvg(w, { tagOf: () => "WT-5" });
  ok(svg.startsWith("<svg") && svg.includes('data-niche="1"') && svg.includes('data-bench="1"') && svg.includes('data-opening="window"'), "the elevation draws niche, bench, window");
  ok(svg.includes('data-profile="RONDEC"') && svg.includes("CURB"), "profile edges coloured, the curb developed");
  const html = wallElevationSheetHtml(m, { project: "t", tagOf: () => "WT-5" });
  ok(html.includes("<!doctype html>") && html.includes("sticks (cut plan)"), "printable sheet");
}

// ── features follow the run when the chain reverses it; stepped heights ──────────────────────
{
  // B is drawn right-to-left, so the chain reverses it; its opening at run-u 1..2 must land at wall-u 5..6
  const a = run("A", "c", [[0, 0], [4, 0]], 8), b = run("B", "c", [[7, 0], [4, 0]], 8);
  b.wall = { openings: [{ id: "o", kind: "door", u_ft: 1, width_ft: 1, sill_ft: 0, head_ft: 7 }] };
  const m = buildWallModel({ runs: [a, b], conditions: [cond("c", "WT")] });
  const o = m.walls[0].faces.flatMap((f) => f.openings || [])[0];
  near(o.u0, 5, "reversed run: opening starts at wall u 5"); near(o.u1, 6, "…and ends at 6");
  // the panel's inverse lands the same place: 1' into the reversed face, 1' wide → run u 1
  const { faceToRunU } = await import("../frontend/src/lib/wallModel.js");
  eq(faceToRunU(m.walls[0].faces[1], 1, 1), { shapeId: "B", u_ft: 1 }, "faceToRunU round-trips on a reversed run");
  eq(faceToRunU(m.walls[0].faces[0], 1.5, 1), { shapeId: "A", u_ft: 1.5 }, "…and on a forward one");
  // a 4' wainscot run continuing a 8' run in line: a flat joint with an exposed step above 4'
  const m2 = buildWallModel({ runs: [run("A", "c", [[0, 0], [4, 0]], 8), run("B", "c", [[4, 0], [8, 0]], 4)], conditions: [cond("c", "WT", { wall_top: "exposed" })] });
  const steps = m2.walls[0].edges.filter((e) => e.step);
  eq(steps.length, 1, "one step edge"); near(steps[0].lengthFt, 4, "4' tall step, exposed");
}

// ── shapes → runs (the canvas's own frame), and the top rule ──────────────────────────────────
{
  const shapes = [
    { id: "s", sheet_id: "p", condition_id: "c", measure_role: "surface_area", height_ft: 8, verts_norm: [[0.1, 0.1], [0.2, 0.1]], computed: { area_sf: 1 } },
    { id: "f", sheet_id: "p", condition_id: "fl", measure_role: "floor_area", verts_norm: [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]] },
  ];
  const geo = { p: { upp: 0.5, w: 100, h: 50 } };   // 100 px wide × 0.5 ft/px = 50 ft
  const runs = wallRunsFromShapes(shapes, [cond("c", "WT"), { id: "fl", finish_tag: "CT", flooring_type: "ceramic" }], geo);
  eq(runs.length, 1, "only the Surface run is a wall run");
  near(runs[0].pts[1].x - runs[0].pts[0].x, 5, "0.1 of 100 px × 0.5 = 5 ft");
  eq(Object.keys(floorRingsFromShapes(shapes, [cond("c", "WT"), { id: "fl", finish_tag: "CT" }], geo)), ["p"], "the floor ring is collected");
  eq(topOf({ label: "" }, { finish_tag: "WT-02 full height" }).top, "ceiling", "full height → ceiling");
  eq(topOf({ label: "wainscot 4'" }, { finish_tag: "WT" }).top, "exposed", "wainscot → exposed");
  eq(topOf({ label: "" }, { finish_tag: "WT" }).from, "unknown", "neither → unknown (carried exposed)");
  eq(topOf({ label: "", wall: { top: "ceiling" } }, { finish_tag: "WT wainscot" }).top, "ceiling", "the run's own setting wins");
}

// Assisted-wall opening geometry is shared by elevations/3D, not re-priced here.
{
  const c = { id: "dw", trade: "drywall", finish_tag: "TEST", drywall: { opening_min_sf: 0 } };
  const source = { id: "dw-run", sheet_id: "p", condition_id: "dw", measure_role: "surface_area", height_ft: 10,
    verts_norm: [[0, 0], [.1, 0]], computed: { area_sf: 79 },
    wall: { openings: [{ id: "stale-flooring", u_ft: 0, width_ft: 9, sill_ft: 0, head_ft: 9 }] },
    drywall_openings: [{ id: "door", start_ft: 2, width_ft: 3, sill_ft: 0, head_ft: 7 }] };
  const before = JSON.stringify(source);
  const geo = { p: { w: 1000, h: 1000, upp: .1 } };
  const make = shape => buildWallModel({ runs: wallRunsFromShapes([shape], [c], geo), conditions: [c] });
  let m = make(source), f = m.walls[0].faces[0];
  eq(f.openings.map(o => o.id), ["door"], "authored Drywall openings own this face, not stale Flooring openings");
  near(f.openingsSf, 21, "3x7 opening cuts 21 SF in elevation");
  near(f.tiledSf, 79, "physical face is 79 SF");
  near(m.walls[0].measuredSf, 79, "checked measurement is preserved");
  eq(JSON.stringify(source), before, "3D adaptation never mutates source annotations");
  m = make({ ...source, drywall_openings: [...source.drywall_openings,
    { id: "overlap", start_ft: 3, width_ft: 3, sill_ft: 0, head_ft: 7 }], computed: { area_sf: 72 } });
  near(m.walls[0].faces[0].openingsSf, 28, "overlapping openings deduct their union once");
  m = make({ ...source, verts_norm: [[0,0],[.05,0],[.05,.05]],
    drywall_openings: [{ id: "corner", start_ft: 4, width_ft: 3, sill_ft: 0, head_ft: 7 }] });
  eq(m.walls[0].faces.map(f => f.openings.length), [1,1], "developed opening crosses both corner faces");
  near(m.walls[0].faces.reduce((n,f) => n+f.openingsSf,0),21,"corner opening retains all 21 SF");
  m = make({ ...source, computed: { area_sf: 100 } });
  near(m.walls[0].measuredSf,100,"a threshold-exempt opening does not rewrite the measurement");
  near(m.walls[0].faces[0].tiledSf,79,"physical hole stays visible independently of deduction policy");
  m = make({ ...source, drywall_openings: [] });
  eq(m.walls[0].faces[0].openings,[],"cleared authored openings cannot resurrect stale wall openings");
}

console.log(`test_wallmodel: ${n} assertions passed`);
