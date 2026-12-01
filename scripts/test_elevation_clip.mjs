// The 2D developed elevation cuts laid tile to each band (lib/wallElevationSvg.js + lib/pieceClip.js).
//
// The bug this guards (found recording the public demos, 2026-09-28): a wall stack with a herringbone
// field under a mosaic band drew its rotated pieces PAST the band's top and bottom edge. The band's
// own pieces were rotated <rect>s behind an SVG clip-path (the geometry still overhung; openings were
// only painted over in white), and the OTHER bands of the stack were drawn as unclipped upright boxes
// around each rotated plank. #380 fixed the same thing in 3D; this holds 2D and the tile report's JSON
// to the same cut. Hand-built geometry only — no client data.
import assert from "node:assert/strict";
import { buildWallModel, wallModelPayload } from "../frontend/src/lib/wallModel.js";
import { wallElevationSvg, wallElevationSheetHtml } from "../frontend/src/lib/wallElevationSvg.js";
import { seedTileSetup, figureTileJob, laidPieces } from "../frontend/src/lib/tile/tileJob.js";
import { clipRegion, clipPiece } from "../frontend/src/lib/pieceClip.js";

let n = 0;
const ok = (c, m) => { assert.ok(c, m); n++; };
const P = (x, y) => ({ x, y });

// a tub alcove's U (5' + 2'-6" returns), three bands: herringbone 0–4' with a window, a herringbone
// accent 4'–4'-6", a 12×24 field 4'-6"–6'
const U = [[0, 0], [0, 2.5], [5, 2.5], [5, 0]];
const LEN = 10;
const run = (id, condId, h, base, wall = {}) => ({ id, condId, sheet: "s1", pts: U.map(([x, y]) => P(x, y)), heightFt: h,
  wall: { ...(base ? { base_aff_ft: base } : {}), ...wall }, label: "", areaSf: LEN * h, vertsNorm: U.map(([x, y]) => [x / 100, y / 100]) });
const item = { hb: "Porcelain 3x12 herringbone", acc: "Porcelain 2x8 herringbone", top: "Porcelain 12x24" };
const conds = Object.entries(item).map(([id, it]) => ({ id, finish_tag: id.toUpperCase(), flooring_type: "porcelain", labor_class: "wall", multiplier: 1, wall_top: "exposed",
  buildup: [{ role: "finish", item: it, unit: "sf" }] })).map((c) => ({ ...c, tile_setup: seedTileSetup(c).tile_setup }));
const runs = [
  run("a", "hb", 4, 0, { openings: [{ id: "w1", kind: "window", u_ft: 3.5, width_ft: 2, sill_ft: 2, head_ft: 3.5 }] }),
  run("b", "acc", 0.5, 4),
  run("c", "top", 1.5, 4.5),
];
const ROOM = [P(0.01, 0.01), P(4.99, 0.01), P(4.99, 2.49), P(0.01, 2.49)];
const model = buildWallModel({ runs, conditions: conds, floorRingsBySheet: { s1: [ROOM] } });
const pay = wallModelPayload(model);
const job = figureTileJob({ conditions: conds, wall: pay });
// the canvas's tilesByWall (TakeoffCanvas): wall id → its laid strips
const tilesByWall = {};
for (const r of job.regions) if (r.kind === "wall" && !r.error && r.strip) (tilesByWall[r.strip.wallId] ||= []).push({ U0: r.strip.U0 || 0, pieces: r.pieces, part: r.strip.kind === "return" ? r.strip.label : "field", condId: r.condId, L: r.strip.L, H: r.strip.H, counts: r.counts, whole: r.whole, copies: r.copies });
const wallOf = (runId) => model.walls.find((w) => w.runIds.includes(runId));
const [wa, wb, wc] = ["a", "b", "c"].map(wallOf);
ok(model.walls.length === 3 && wa.stack && wa.stack.walls.length === 3, "three bands, one stack");
ok(job.regions.filter((r) => r.kind === "wall" && r.pieces?.some((p) => Math.abs(Math.sin(p.rot || 0)) > 0.3)).length >= 2, "both herringbone bands lay rotated planks");
ok(wa.faces.some((f) => (f.openings || []).length), "the window is on the herringbone band");

// ── SVG → the drawn piece outlines, in px, whatever form they were drawn in ──────────────────────
const attrs = (tag) => Object.fromEntries([...tag.matchAll(/([\w-]+)="([^"]*)"/g)].map((m) => [m[1], m[2]]));
function drawnPieces(svg) {
  const out = [];
  for (const [tag] of svg.matchAll(/<(?:rect|path)\b[^>]*data-piece="[^"]*"[^>]*>/g)) {
    const a = attrs(tag);
    if (tag.startsWith("<path")) {
      out.push(a.d.split("Z").filter((x) => x.trim()).map((sub) => sub.replace(/^M/, "").split("L").map((pt) => pt.trim().split(/\s+/).map(Number))));
    } else {
      const x = +a.x, y = +a.y, w = +a.width, h = +a.height;
      let ring = [[x, y], [x + w, y], [x + w, y + h], [x, y + h]];
      const rot = /rotate\(([-\d.]+) ([-\d.]+) ([-\d.]+)\)/.exec(a.transform || "");
      if (rot) {
        const t = (+rot[1] * Math.PI) / 180, cx = +rot[2], cy = +rot[3], c = Math.cos(t), s = Math.sin(t);
        ring = ring.map(([px, py]) => [cx + (px - cx) * c - (py - cy) * s, cy + (px - cx) * s + (py - cy) * c]);
      }
      out.push([ring]);
    }
  }
  return out;
}
const rectsOf = (svg, re) => [...svg.matchAll(re)].map(([tag]) => { const a = attrs(tag); return [+a.x, +a.y, +a.x + +a.width, +a.y + +a.height]; });
const TOL = 0.02;   // px — the SVG prints 2 decimals
const inRects = ([x, y], rects) => rects.some(([x0, y0, x1, y1]) => x >= x0 - TOL && x <= x1 + TOL && y >= y0 - TOL && y <= y1 + TOL);
const overlapArea = (rings, [x0, y0, x1, y1]) => {
  const rg = clipRegion([[x0 + TOL, y0 + TOL], [x1 - TOL, y0 + TOL], [x1 - TOL, y1 - TOL], [x0 + TOL, y1 - TOL]]);
  const area = (r) => Math.abs(r.reduce((s, [ax, ay], i) => { const [bx, by] = r[(i + 1) % r.length]; return s + ax * by - bx * ay; }, 0)) / 2;
  return rings.reduce((s, r) => s + clipPiece(r, rg).reduce((t, q) => t + area(q.poly), 0), 0);
};
const outside = (pieces, rects) => pieces.filter((rings) => rings.some((r) => r.some((pt) => !inRects(pt, rects))));

// ── each band's OWN pieces stay in its faces and out of its openings ─────────────────────────────
for (const w of [wa, wb, wc]) {
  const svg = wallElevationSvg(w, { tiles: tilesByWall[w.id].filter((t) => t.part === "field") });
  const faces = rectsOf(svg, /<rect\b[^>]*fill-opacity="\.16"[^>]*>/g);
  const pcs = drawnPieces(svg);
  ok(pcs.length > 0 && faces.length === w.faces.length, `${w.name}: pieces drawn over its ${faces.length} faces`);
  const bad = outside(pcs, faces);
  ok(bad.length === 0, `${w.name} (${conds.find((c) => c.id === w.faces[0].run.condId).finish_tag}): ${bad.length} of ${pcs.length} drawn pieces reach past the band's faces`);
  for (const o of rectsOf(svg, /<rect\b[^>]*data-opening="[^"]*"[^>]*>/g)) {
    const into = pcs.filter((rings) => overlapArea(rings, o) > 0.5);
    ok(into.length === 0, `${w.name}: ${into.length} pieces drawn into the window (it was painted over, not cut)`);
  }
}

// ── the stack's OTHER bands, drawn under this one, are cut to THEIR band ─────────────────────────
for (const w of [wa, wb, wc]) for (const m of [wa, wb, wc]) {
  if (m === w) continue;
  const svg = wallElevationSvg(w, { stackWalls: model.walls, stackTiles: { [m.id]: tilesByWall[m.id] } });
  const band = rectsOf(svg, new RegExp(`<rect\\b[^>]*data-stack-band="${m.id}"[^>]*>`, "g"));
  const pcs = drawnPieces(svg);
  ok(pcs.length > 0 && band.length === m.faces.length, `${w.name} draws ${m.name}'s pieces`);
  const bad = outside(pcs, band);
  ok(bad.length === 0, `${m.name} under ${w.name}: ${bad.length} of ${pcs.length} pieces hang past ${m.name}'s band (${m.baseAff}'–${m.baseAff + m.faces[0].h}' AFF)`);
}

// ── the printable sheet is the same drawing ──────────────────────────────────────────────────────
{
  const html = wallElevationSheetHtml(model, { tilesByWall });
  ok(!/clip-path=/.test(html) && !/<rect\b[^>]*data-piece/.test(html), "the printed sheet draws cut outlines, not rotated rects behind a clip-path");
  ok((html.match(/data-piece=/g) || []).length > 0, "…and draws the pieces");
}

// ── the tile report's JSON (laidPieces): rotated whole tiles + their cut parts ────────────────────
{
  const lp = laidPieces(job).filter((x) => x.kind === "wall" && x.part === "field");
  const hb = lp.find((x) => x.condition_id === "hb");
  ok(hb.pieces.some((p) => Math.abs(Math.sin(p.rot)) > 0.3), "wall pieces keep their laid rotation (was squared to rot 0)");
  ok(lp.every((x) => x.pieces.every((p) => p.parts?.length && p.parts.every((q) => q.poly.every(([u, v]) => u >= -1e-3 && u <= x.length_ft + 1e-3 && v >= -1e-3 && v <= x.height_ft + 1e-3)))), "every part sits inside its strip");
  const win = hb.holes_ft[0];
  const [u0, v0] = win[0], [u1, v1] = win[2];
  ok(hb.pieces.every((p) => p.parts.every((q) => overlapArea([q.poly], [u0, v0, u1, v1]) < 1e-6)), "no part reaches into the window");
}

console.log(`\ntest_elevation_clip: ${n} checks passed`);
