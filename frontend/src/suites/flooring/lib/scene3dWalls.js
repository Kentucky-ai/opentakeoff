// WALLS IN 3D — the shared wall model (lib/wallModel.js) stood up in world feet.
//
// Kevin Murphy's 3D view (lib/scene3d.js) drew a Surface run as a 1"-thick ribbon from 0 to its
// height: no openings, no side, no trim. This reads the wall model instead — the SAME faces,
// openings, niches, benches, curbs, corners and trim edges the Wall elevations panel draws and the
// profile quantities are counted from — so what the estimator sees in 3D is what is priced:
//   * each FACE at its real height on the side the tile is on (the model's faceSide), from its
//     real bottom (floor, tub rim, counter), with its openings cut out;
//   * NICHES recessed into the wall with their four returns and back; BENCHES standing out of it;
//     CURBS across the open side of a shower;
//   * wainscot vs full height: a wainscot's exposed top carries its trim and the untiled wall above
//     it shows as a faint context wall to the ceiling; a full-height face meets the ceiling line;
//   * every trim EDGE as a bar along the edge it finishes, in its profile family's colour
//     (lib/wallElevationSvg.js PROFILE_COLORS — the elevation's own palette); sealant joints as lines;
//   * the MEMBRANE: each figured drop (lib/membranes.js) folded around the wall's corners, its end
//     splices, and the KERDI-BAND strips at inside corners and the foot;
//   * the TILE: laid pieces when a tile layout hands them over (lib/scene3dTile.js contract), else
//     the finish colour with a grout grid at the stated size and joint.
// Context (tub, counter, the wall above a wainscot) is drawn for reading only and says so.
//
// Pure — world-space primitives out (quads, bars, lines, polys), no three import. World frame is
// lib/scene3d.js's fixed one: [x_ft, up_ft, +y_ft].
import { EDGE_KINDS, familyLabel } from "./wallProfiles.js";
import { PROFILE_COLORS } from "./wallElevationSvg.js";
import { tileGridOf, surfaceLayout, clipRegion } from "./scene3dTile.js";
import { ftIn, bboxGrid } from "../../../lib/scene3d.js";
import { tx } from "../../../i18n/index.js";

export const TILE_OFF_FT = 1 / 96;          // the tile face sits 1/8" proud of the traced wall line
export const TRIM_HALF_FT = 1 / 24;         // trims drawn 1" square so they read at room scale (not to scale)
export const OVERLAY_OFF_FT = 1 / 64;       // membrane / band overlays sit just in front of the tile
export const TUB_RIM_FT = 1.5;              // a tub surround's tile starts at the rim: 1'-6" unless the run says
export const COUNTER_FT = 3;                // a backsplash starts at the counter: 3'-0" unless the run says
export const NOMINAL_CEILING_FT = 8;        // context wall above a wainscot when no full-height face says where the ceiling is
export const KERDI_BAND_FT = 5 / 12;        // KERDI-BAND 5" (the membrane plan's own band)
export const TUB_DEPTH_FT = 2.5;            // a tub drawn against a single back wall: 30" deep, assumed
export const CONTEXT_COLOR = "#c9ccd1";
export const SEALANT_COLOR = "#5b6472";
export const MEMBRANE_COLOR = "#f28c28";
export const BAND_COLOR = "#c25e0f";
export const TRIM_FALLBACK_COLOR = "#c2410c";
const SPLASH_RE = /BACK\s*SPLASH|\bSPLASH\b|\bB\.?S\.?\b/i;
const r2 = (v) => Math.round(v * 100) / 100;
// ── the frame of one face: plan origin, along-wall unit t, tile-side unit n ──────────────────
export function faceFrame(f, side) {
  const dx = f.b.x - f.a.x, dy = f.b.y - f.a.y, L = Math.hypot(dx, dy) || 1;
  const t = [dx / L, dy / L];
  const left = [-dy / L, dx / L];                       // wallModel faceSideOf's "+1" side
  const s = side === -1 ? -1 : 1;
  return { o: [f.a.x, f.a.y], t, n: [left[0] * s, left[1] * s], len: L, sideKnown: side === 1 || side === -1 };
}
// (s along the face, v up from its bottom, off toward the tiled side) → world [x, up, y]
export function atFrame(fr, base, s, v, off = 0) {
  return [fr.o[0] + fr.t[0] * s + fr.n[0] * off, base + v, fr.o[1] + fr.t[1] * s + fr.n[1] * off];
}

// Where a face's bottom is, above the floor — the wall model's datum when the run states one
// (`wall.base_aff_ft`: the surround builder's rim / the start of a band in a WALL STACK — ONE model
// with #376 and the stack, 2026-09-28; `base_ft` is read as its earlier spelling), a tub rim /
// counter by the model's `bottom` and the tag (assumed, flagged), else the floor.
export function faceBase(f) {
  const w = f.run?.wall || {};
  const key = w.base_aff_ft != null && w.base_aff_ft !== "" ? "base_aff_ft" : "base_ft";
  const own = Number(w[key]);
  if (Number.isFinite(own) && own >= 0 && w[key] !== "" && w[key] != null) return { base: own, from: "run", what: f.bottom === "tub" ? tx("tub rim") : f.bottom === "band" ? tx("band under it") : own > 0 ? (f.run?.stack ? tx("band start") : tx("counter / sill")) : "floor" };
  if (f.bottom === "tub") return { base: TUB_RIM_FT, from: "assumed", what: tx("tub rim") };
  const text = `${f.cond?.finish_tag || ""} ${f.run?.label || ""} ${f.cond?.name || ""}`;
  if (f.bottom === "none" && SPLASH_RE.test(text)) return { base: COUNTER_FT, from: "assumed", what: "counter" };
  if (SPLASH_RE.test(text) && f.bottom !== "floor") return { base: COUNTER_FT, from: "assumed", what: "counter" };
  return { base: 0, from: "floor", what: "floor" };
}

// the face rectangle [0,len]×[0,h] minus rectangular holes → disjoint rectangles (grid cells merged
// along s). Exact for the model's rectangular openings / niches; no triangulator involved.
export function rectsMinusHoles(len, h, holes) {
  const hs = holes.map(([a, b, c, d]) => [Math.max(0, a), Math.max(0, b), Math.min(len, c), Math.min(h, d)]).filter(([a, b, c, d]) => c - a > 1e-6 && d - b > 1e-6);
  if (!hs.length) return [[0, 0, len, h]];
  const S = [...new Set([0, len, ...hs.flatMap(([a, , c]) => [a, c])])].sort((p, q) => p - q);
  const V = [...new Set([0, h, ...hs.flatMap(([, b, , d]) => [b, d])])].sort((p, q) => p - q);
  const out = [];
  for (let j = 0; j + 1 < V.length; j++) {
    let run = null;
    for (let i = 0; i + 1 < S.length; i++) {
      const cs = (S[i] + S[i + 1]) / 2, cv = (V[j] + V[j + 1]) / 2;
      const holed = hs.some(([a, b, c, d]) => cs > a && cs < c && cv > b && cv < d);
      if (!holed) { if (run) run[2] = S[i + 1]; else run = [S[i], V[j], S[i + 1], V[j + 1]]; }
      else if (run) { out.push(run); run = null; }
    }
    if (run) out.push(run);
  }
  return out;
}

/**
 * The walls of ONE sheet in 3D.
 *   model        buildWallModel(...) (the canvas memo's wallModel)
 *   sheetId      the sheet on screen
 *   conditions   canvas conditions
 *   membranePlans   figureMembranePlans(...) (the canvas memo's membranePlan.plans) — optional
 *   membraneChains  { [itemId "wall:<runId>"]: { pts:[{x,y}], closed, runIds } } — the membrane
 *                   plan's own chains on this sheet (chainWallRuns), optional
 *   tileLayout   spline.tile_layout.v1 — optional
 *   floorTopBySheetPt(x, y) → the floor top under a plan point (from the slabs), optional
 * Returns { quads, bars, lines, pieces, info: Map, elevations, notes, runIds:Set, faceIds:Set }.
 */
export function buildWallLayer({ model, sheetId, conditions = [], membranePlans = [], membraneChains = {}, tileLayout = null, floorTopAt = null }) {
  const quads = [], bars = [], lines = [], pieces = [], notes = [], elevations = [];
  const info = new Map();
  const runIds = new Set(), faceIds = new Set();
  const cById = new Map((conditions || []).map((c) => [c.id, c]));
  const noted = new Set();
  const note = (kind, text) => { if (!noted.has(kind + text)) { noted.add(kind + text); notes.push({ kind, tag: "", text }); } };
  const walls = (model?.walls || []).filter((w) => w.sheet_id === sheetId);
  if (!walls.length) return { quads, bars, lines, pieces, info, elevations, notes, runIds, faceIds };

  // where the ceiling is for the context wall above a wainscot: the tallest full-height face here
  let ceiling = 0;
  for (const w of walls) for (const f of w.faces) if (f.top === "ceiling") ceiling = Math.max(ceiling, faceBase(f).base + f.h);
  const ceilingFrom = ceiling > 0 ? "the tallest full-height face on the sheet" : "nominal";
  if (!(ceiling > 0)) ceiling = NOMINAL_CEILING_FT;

  const quad = (q) => quads.push(q);
  const frameOfFace = new Map();
  for (const w of walls) {
    for (const r of w.runIds || []) runIds.add(r);
    if (!w.faceSide) note("side", `${w.name}: the tile side is not known (no floor region beside it and the run does not turn one way) — drawn on one side; the elevation panel's "flip" sets it`);
    for (const f of w.faces) {
      faceIds.add(f.id);
      const fr = faceFrame(f, w.faceSide);
      const { base, from: baseFrom, what: baseWhat } = faceBase(f);
      // a face standing on a raised floor (a stacked slab) starts on its top
      const floorZ = floorTopAt ? (floorTopAt(f.a.x + fr.n[0] * 0.3 + fr.t[0] * f.len / 2, f.a.y + fr.n[1] * 0.3 + fr.t[1] * f.len / 2) || 0) : 0;
      const b0 = base + (baseWhat === "floor" ? floorZ : 0);
      frameOfFace.set(f.id, { fr, base: b0, f, w });
      if (baseFrom === "assumed") note(`base-${baseWhat}`, `${f.cond?.finish_tag || "wall tile"}: the tile starts at the ${baseWhat}, carried at ${ftIn(baseWhat === "tub rim" ? TUB_RIM_FT : COUNTER_FT)} (set the run's base to the drawn height)`);
      const cond = f.cond || cById.get(f.run.condId) || {};
      const color = cond.color || "#8a8f98";
      const pickId = `face:${f.id}`;
      const holes = [
        ...(f.openings || []).map((o) => [o.u0 - f.u0, o.sill, o.u1 - f.u0, o.head]),
        ...(f.niches || []).filter((n) => n.w > 0 && n.h > 0).map((n) => [n.u0 - f.u0, n.sill, n.u1 - f.u0, n.sill + n.h]),
      ];
      // laid pieces cut to THIS face: its rectangle minus its openings and niche mouths (a plank across
      // a fold or past the top is the whole tile in the contract; the face shows only its own part)
      const laid = tileLayout?.faces?.[f.id] ? surfaceLayout(tileLayout, "face", f.id,
        clipRegion([[0, 0], [f.len, 0], [f.len, f.h], [0, f.h]], holes.map(([a, b, c, d]) => [[a, b], [c, b], [c, d], [a, d]]))) : null;
      // which way the tile LOOKS (the back of the wall renders as plain wall, never as tile); a
      // wall whose side is unknown stays two-sided
      const N = [fr.n[0], 0, fr.n[1]], T = [fr.t[0], 0, fr.t[1]], twoSided = !fr.sideKnown;
      const neg = (v) => v.map((x) => -x || 0);
      const grid = laid ? null : tileGridOf(cond);
      for (const [s0, v0, s1, v1] of rectsMinusHoles(f.len, f.h, holes)) {
        quad({ pickId, shapeId: f.run.id, condId: f.run.condId, layer: "tile", color: laid ? readableGrout(laid.grout.color, color) : color, grid: grid ? f.run.condId : null, n: N, twoSided,
          pts: [atFrame(fr, b0, s0, v0, TILE_OFF_FT), atFrame(fr, b0, s1, v0, TILE_OFF_FT), atFrame(fr, b0, s1, v1, TILE_OFF_FT), atFrame(fr, b0, s0, v1, TILE_OFF_FT)],
          uv: [[s0, v0], [s1, v0], [s1, v1], [s0, v1]] });
      }
      if (laid) {
        for (const p of laid.pieces) {
          pieces.push({ pickId, shapeId: f.run.id, condId: f.run.condId, color: p.color || (p.cls === "full" ? color : shade(color, -0.12)),
            poly3: p.poly.map(([s, v]) => atFrame(fr, b0, s, v, TILE_OFF_FT + 1 / 384)),
            ...(p.holes ? { holes3: p.holes.map((h) => h.map(([s, v]) => atFrame(fr, b0, s, v, TILE_OFF_FT + 1 / 384))) } : {}) });
        }
      }
      // context: the wall under a raised bottom, and above an exposed (wainscot) top
      // (a band of a WALL STACK has its neighbours drawn as tile, not as context wall)
      if (b0 > 0.01 && f.bottom !== "band") quad({ pickId: null, shapeId: f.run.id, condId: f.run.condId, layer: "context", color: CONTEXT_COLOR,
        pts: [atFrame(fr, 0, 0, 0, 0), atFrame(fr, 0, f.len, 0, 0), atFrame(fr, 0, f.len, b0, 0), atFrame(fr, 0, 0, b0, 0)] });
      if ((!cond.trade || cond.trade === "flooring") && f.top !== "ceiling" && f.top !== "band" && ceiling > b0 + f.h + 0.05) quad({ pickId: null, shapeId: f.run.id, condId: f.run.condId, layer: "context", color: CONTEXT_COLOR,
        pts: [atFrame(fr, b0, 0, f.h, 0), atFrame(fr, b0, f.len, f.h, 0), atFrame(fr, 0, f.len, ceiling, 0), atFrame(fr, 0, 0, ceiling, 0)] });
      // niches: recessed — back and four returns, tiled
      for (const n of f.niches || []) {
        if (!(n.w > 0 && n.h > 0)) continue;
        const d = n.d > 0 ? n.d : 3.5 / 12;   // a niche with no depth set is drawn 3½" (a stud-bay niche), flagged on its chip
        const s0 = n.u0 - f.u0, s1 = n.u1 - f.u0, v0 = n.sill, v1 = n.sill + n.h, back = TILE_OFF_FT - d;
        const nid = `niche:${f.id}:${n.id}`;
        const P = (s, v, off) => atFrame(fr, b0, s, v, off);
        const nq = (pts, uv, n) => quad({ pickId: nid, shapeId: f.run.id, condId: f.run.condId, layer: "tile", color, grid: grid ? f.run.condId : null, pts, uv, n, twoSided });
        nq([P(s0, v0, back), P(s1, v0, back), P(s1, v1, back), P(s0, v1, back)], [[s0, v0], [s1, v0], [s1, v1], [s0, v1]], N);                 // back
        nq([P(s0, v0, TILE_OFF_FT), P(s1, v0, TILE_OFF_FT), P(s1, v0, back), P(s0, v0, back)], [[s0, 0], [s1, 0], [s1, d], [s0, d]], [0, 1, 0]); // sill
        nq([P(s0, v1, TILE_OFF_FT), P(s1, v1, TILE_OFF_FT), P(s1, v1, back), P(s0, v1, back)], [[s0, 0], [s1, 0], [s1, d], [s0, d]], [0, -1, 0]); // head
        nq([P(s0, v0, TILE_OFF_FT), P(s0, v1, TILE_OFF_FT), P(s0, v1, back), P(s0, v0, back)], [[0, v0], [0, v1], [d, v1], [d, v0]], T);        // jamb
        nq([P(s1, v0, TILE_OFF_FT), P(s1, v1, TILE_OFF_FT), P(s1, v1, back), P(s1, v0, back)], [[0, v0], [0, v1], [d, v1], [d, v0]], neg(T));   // jamb
        info.set(nid, { title: tx("Niche — {{v1}}", { v1: cond.finish_tag || "" }), rows: [["Opening", `${ftIn(n.w)} × ${ftIn(n.h)}`], ["Depth", `${ftIn(d)}${n.d > 0 ? "" : " (not set — drawn 3½\")"}`],
          ["Sill", `${ftIn(n.sill)} above the ${baseWhat}`], ["Returns (tiled)", `${r2(2 * d * (n.w + n.h))} SF`], ["Back", `${r2(n.w * n.h)} SF (re-tiled)`], ["Face", `${w.name} face ${f.index + 1}`]],
          source: `wall model niche ${n.id} on run ${f.run.id}`, shapeId: f.run.id });
      }
      // benches: a box out of the wall on the tiled side
      for (const bn of f.benches || []) {
        if (!(bn.w > 0 && bn.d > 0 && bn.h > 0)) continue;
        const s0 = bn.u0 - f.u0, s1 = bn.u1 - f.u0, o0 = TILE_OFF_FT, o1 = TILE_OFF_FT + bn.d;
        const bid = `bench:${f.id}:${bn.id}`;
        const P = (s, v, off) => atFrame(fr, b0, s, v, off);
        const bq = (pts, uv, n) => quad({ pickId: bid, shapeId: f.run.id, condId: f.run.condId, layer: "tile", color, grid: grid ? f.run.condId : null, pts, uv, n, twoSided });
        bq([P(s0, bn.h, o0), P(s1, bn.h, o0), P(s1, bn.h, o1), P(s0, bn.h, o1)], [[s0, 0], [s1, 0], [s1, bn.d], [s0, bn.d]], [0, 1, 0]); // top
        bq([P(s0, 0, o1), P(s1, 0, o1), P(s1, bn.h, o1), P(s0, bn.h, o1)], [[s0, 0], [s1, 0], [s1, bn.h], [s0, bn.h]], N);             // front
        bq([P(s0, 0, o0), P(s0, 0, o1), P(s0, bn.h, o1), P(s0, bn.h, o0)], [[0, 0], [bn.d, 0], [bn.d, bn.h], [0, bn.h]], neg(T));      // end L
        bq([P(s1, 0, o0), P(s1, 0, o1), P(s1, bn.h, o1), P(s1, bn.h, o0)], [[0, 0], [bn.d, 0], [bn.d, bn.h], [0, bn.h]], T);           // end R
        info.set(bid, { title: tx("Bench — {{v1}}", { v1: cond.finish_tag || "" }), rows: [["Size", `${ftIn(bn.w)} W × ${ftIn(bn.d)} D × ${ftIn(bn.h)} H`], ["Ends", `${bn.endL} / ${bn.endR}`],
          ["Tiled", `${r2(bn.w * bn.d + bn.w * bn.h + ((bn.endL === "free") + (bn.endR === "free")) * bn.d * bn.h)} SF (top + front + free ends)`], ["Face", `${w.name} face ${f.index + 1}`]],
          source: `wall model bench ${bn.id} on run ${f.run.id}`, shapeId: f.run.id });
      }
      // the face's own chip
      const copies = f.copies || 1;
      const lay = laid ? `${laid.laid} laid pieces (tile layout)` : grid ? `grout grid ${grid.sizeText} · ${Math.round(grid.jointIn * 1000) / 1000}" joint${grid.jointStated ? "" : " (assumed)"} · ${grid.pattern}${grid.patternApprox ? ` (stated "${grid.patternText}" — drawn as a grid)` : ""} · size from ${grid.from === "documents" ? "the documents" : "the build-up"}${grid.grout.stated ? ` · grout ${grid.grout.text}` : ""}` : "finish colour (no tile size stated)";
      info.set(pickId, {
        title: tx("{{v1}} — {{name}} face {{v2}}{{v3}}", { v1: cond.finish_tag || tx("wall tile"), name: w.name, v2: f.index + 1, v3: f.run.label ? ` · ${f.run.label}` : "" }),
        rows: [
          ["Face", `${ftIn(f.len)} W × ${ftIn(f.h)} H`],
          ["Bottom", baseWhat === "floor" ? "the floor" : `${baseWhat} at ${ftIn(base)} AFF${baseFrom === "assumed" ? " (assumed)" : " (set on the run)"}`],
          ...(w.stack ? [["Wall stack", w.stack.bands.map((b) => `${b.tag} ${ftIn(b.fromFt)}–${ftIn(b.toFt)}`).join(" · ")]] : []),
          ["Top", `${cond.trade && cond.trade !== "flooring" ? "drawn scope limit" : f.top === "ceiling" ? "meets the ceiling" : f.top === "band" ? "the next band of the stack (a band joint, no trim)" : "exposed (wainscot) — trimmed"} at ${ftIn((baseWhat === "floor" ? 0 : base) + f.h)} AFF · from ${f.topFrom}`],
          ["Gross", `${r2(f.grossSf)} SF`],
          ...(f.openingsSf ? [["Openings", `−${r2(f.openingsSf)} SF (${f.openings.length})`]] : []),
          ...(f.nicheReturnSf ? [["Niche returns", `+${r2(f.nicheReturnSf)} SF`]] : []),
          ...(f.benchSf ? [["Bench", `+${r2(f.benchSf)} SF`]] : []),
          [cond.trade && cond.trade !== "flooring" ? "Face area" : "Tiled", `${r2(f.tiledSf)} SF${copies > 1 ? ` × ${copies} = ${r2(f.tiledSf * copies)} SF` : ""}`],
          ["Run", `${r2(f.run.areaSf)} SF measured on ${f.run.id}${f.run.pending ? " (pencil)" : ""}`],
          ...(f.membrane?.length ? [["Membrane", f.membrane.join(", ")]] : []),
          [cond.trade && cond.trade !== "flooring" ? "Appearance" : "Tile", cond.trade && cond.trade !== "flooring" ? "schematic finish colour" : lay],
        ],
        source: `wall model ${w.id} · face ${f.id} · side from ${w.faceFrom}`, shapeId: f.run.id,
      });
      elevations.push({ id: f.id, wall: w.name, label: `${w.name}·${f.index + 1} ${cond.finish_tag || ""}${f.run.label ? ` ${f.run.label}` : ""}`.trim(),
        center: atFrame(fr, b0, f.len / 2, f.h / 2, 0), normal: [fr.n[0], 0, fr.n[1]], width: f.len, height: f.h });
    }

    // ── tub / counter context under the faces that sit on them ──
    const tubFaces = w.faces.filter((f) => f.bottom === "tub");
    if (tubFaces.length) {
      const main = tubFaces.slice().sort((a, b) => b.len - a.len)[0];
      const { fr, base } = frameOfFace.get(main.id);
      let sMin = Infinity, sMax = -Infinity, dMax = 0;
      for (const f of tubFaces) for (const p of [f.a, f.b]) {
        const rx = p.x - fr.o[0], ry = p.y - fr.o[1];
        const s = rx * fr.t[0] + ry * fr.t[1], d = rx * fr.n[0] + ry * fr.n[1];
        sMin = Math.min(sMin, s); sMax = Math.max(sMax, s); dMax = Math.max(dMax, d);
      }
      const depth = dMax > 1 ? dMax : TUB_DEPTH_FT;
      const tid = `tub:${w.id}`;
      boxQuads(quad, fr, 0, sMin, sMax, 0, depth, 0, base, { pickId: tid, shapeId: main.run.id, condId: main.run.condId, layer: "context", color: "#f3f3f1" });
      info.set(tid, { title: tx("Tub (context — not a quantity)"), rows: [["Rim", `${ftIn(base)} AFF`], ["Footprint", `${ftIn(sMax - sMin)} × ${ftIn(depth)}${dMax > 1 ? "" : " (depth assumed)"}`]],
        source: `drawn under ${w.name}'s tub-bottom faces`, shapeId: main.run.id });
    }
    for (const f of w.faces) {
      const { fr, base } = frameOfFace.get(f.id);
      // a band of a WALL STACK, or one floating above painted wall, stands on no counter
      if (!(base > 0.5) || f.bottom === "tub" || f.bottom === "band" || f.bottom === "exposed" || f.run?.stack) continue;
      const cid = `counter:${f.id}`;
      boxQuads(quad, fr, 0, 0, f.len, 0, 2, Math.max(0, base - 0.125), base, { pickId: cid, shapeId: f.run.id, condId: f.run.condId, layer: "context", color: "#d8d2c4" });
      info.set(cid, { title: tx("Counter (context — not a quantity)"), rows: [["Top", `${ftIn(base)} AFF`], ["Depth", "2'-0\" (drawn)"]], source: `drawn under ${w.name} face ${f.index + 1}`, shapeId: f.run.id });
    }

    // ── curbs across the open side ──
    for (const c of w.curbs || []) {
      if (!(c.lengthFt > 0 && c.heightFt > 0 && c.depthFt > 0) || w.closed) continue;
      const A = w.faces[w.faces.length - 1].b, B = w.faces[0].a;
      const gap = Math.hypot(B.x - A.x, B.y - A.y);
      if (!(gap > 0.5)) continue;
      const cfr = { o: [A.x, A.y], t: [(B.x - A.x) / gap, (B.y - A.y) / gap], n: [-(B.y - A.y) / gap, (B.x - A.x) / gap] };
      const L = Math.min(c.lengthFt, gap), s0 = (gap - L) / 2;
      const cond = cById.get(c.condId) || {};
      const kid = `curb:${w.id}:${c.id}`;
      boxQuads(quad, cfr, 0, s0, s0 + L, -c.depthFt / 2, c.depthFt / 2, 0, c.heightFt, { pickId: kid, shapeId: c.run?.id, condId: c.condId, layer: "tile", color: cond.color || "#8a8f98", grid: tileGridOf(cond) ? c.condId : null });
      const prof = (w.edges || []).find((e) => e.curb === c.id)?.profile;
      if (prof && prof !== "SEALANT") for (const side of [-1, 1]) {
        bars.push({ pickId: kid, shapeId: c.run?.id, condId: c.condId, family: prof, color: PROFILE_COLORS[prof] || TRIM_FALLBACK_COLOR,
          a: atFrame(cfr, 0, s0, c.heightFt, (side * c.depthFt) / 2), b: atFrame(cfr, 0, s0 + L, c.heightFt, (side * c.depthFt) / 2), half: TRIM_HALF_FT });
      }
      info.set(kid, { title: tx("Curb — {{v1}}", { v1: cond.finish_tag || "" }), rows: [["Size", `${ftIn(c.lengthFt)} L × ${ftIn(c.depthFt)} D × ${ftIn(c.heightFt)} H`], ["Tiled", `${r2(c.sf)} SF (top + both faces${c.freeEnds ? " + ends" : ""})`],
        ...(prof ? [["Top arrises", `${familyLabel(prof)} × 2`]] : [])], source: `wall model curb on ${w.name}, across its open side`, shapeId: c.run?.id });
    }

    // ── edges: trims as bars in the profile's colour, sealant joints as lines ──
    for (const e of w.edges || []) {
      if (e.drawn === false || !e.face) continue;
      const fx = frameOfFace.get(e.face);
      if (!fx) continue;
      const { fr, base, f } = fx;
      const bench = e.bench ? (f.benches || []).find((b) => b.id === e.bench) : null;
      const off = TILE_OFF_FT + (bench ? bench.d : 0);
      const A = atFrame(fr, base, e.u0 - f.u0, e.v0, off), B = atFrame(fr, base, e.u1 - f.u0, e.v1, off);
      const fam = e.profile;
      const def = EDGE_KINDS[e.kind] || { label: e.kind };
      if (fam && fam !== "SEALANT") {
        const eid = `edge:${e.id}`;
        bars.push({ pickId: eid, shapeId: f.run.id, condId: e.condId, family: fam, color: PROFILE_COLORS[fam] || TRIM_FALLBACK_COLOR, a: A, b: B, n: [fr.n[0], 0, fr.n[1]], half: TRIM_HALF_FT });
        const copies = f.copies || 1;
        info.set(eid, { title: `${familyLabel(fam)} — ${def.label}`, rows: [["Edge", `${def.label} on ${w.name} face ${f.index + 1}`], ["Length", `${r2(e.lengthFt)} LF${copies > 1 ? ` × ${copies} = ${r2(e.lengthFt * copies)} LF` : ""}`],
          ["Profile from", `${e.profileSource || "—"}${e.carried ? " — carried (a decision is open)" : ""}`], ["Condition", cById.get(e.condId)?.finish_tag || e.condId]],
          source: `wall model edge ${e.id}`, shapeId: f.run.id });
      } else {
        lines.push({ shapeId: f.run.id, condId: e.condId, layer: "sealant", color: SEALANT_COLOR, a: A, b: B });
      }
    }

    // ── KERDI-BAND strips (the membrane plan's band rule, as the model draws it) ──
    for (const e of w.band || []) {
      const fx = frameOfFace.get(e.face);
      if (!fx) continue;
      const { fr, base, f } = fx;
      const half = KERDI_BAND_FT / 2, off = TILE_OFF_FT + OVERLAY_OFF_FT;
      const bandId = `band:${e.id}`;
      const bq = (fr2, b2, s0, v0, s1, v1, sid) => quad({ pickId: bandId, shapeId: sid, condId: e.condId, layer: "membrane", color: BAND_COLOR,
        pts: [atFrame(fr2, b2, s0, v0, off), atFrame(fr2, b2, s1, v0, off), atFrame(fr2, b2, s1, v1, off), atFrame(fr2, b2, s0, v1, off)] });
      if (e.bandKind === "corner") {
        const other = frameOfFace.get((e.faces || [])[1]);
        bq(fr, base, Math.max(0, f.len - half), e.v0, f.len, e.v1, f.run.id);
        if (other) bq(other.fr, other.base, 0, e.v0, Math.min(other.f.len, half), e.v1, other.f.run.id);
      } else {
        bq(fr, base, e.u0 - f.u0, 0, e.u1 - f.u0, half, f.run.id);
      }
      info.set(bandId, { title: tx("Seam band — {{v1}}", { v1: e.bandKind === "corner" ? tx("inside corner") : tx("floor / wall line") }), rows: [["Length", `${r2(e.lengthFt)} LF`], ["Width", "5\""]],
        source: `wall model band on ${w.name} (membranes D4-A)`, shapeId: f.run.id });
    }
  }

  // ── two finishes traced on the same wall line over the same heights (a tile base run under a
  // wainscot run, both from the floor): the 3D shows the overlap and says so — it is the plan-vs-
  // elevation double scope the estimate would otherwise carry silently. Never re-priced here. ──
  const fl = [...frameOfFace.values()].map((x) => ({ ...x, bbox: [Math.min(x.f.a.x, x.f.b.x) - 0.2, Math.min(x.f.a.y, x.f.b.y) - 0.2, Math.max(x.f.a.x, x.f.b.x) + 0.2, Math.max(x.f.a.y, x.f.b.y) + 0.2] }));
  const fgrid = bboxGrid(fl);
  const overlapBy = new Map();
  for (const A of fl) for (const B of fgrid.queryBox(A.bbox)) {
    if (B === A || A.f.run.id >= B.f.run.id || A.f.run.condId === B.f.run.condId) continue;
    if (Math.abs(A.fr.t[0] * B.fr.t[1] - A.fr.t[1] * B.fr.t[0]) > 0.02) continue;
    const off = Math.abs((B.f.a.x - A.fr.o[0]) * A.fr.n[0] + (B.f.a.y - A.fr.o[1]) * A.fr.n[1]);
    if (off > 0.1) continue;
    const pr = (p) => (p.x - A.fr.o[0]) * A.fr.t[0] + (p.y - A.fr.o[1]) * A.fr.t[1];
    const lo = Math.max(0, Math.min(pr(B.f.a), pr(B.f.b))), hi = Math.min(A.f.len, Math.max(pr(B.f.a), pr(B.f.b)));
    const vlo = Math.max(A.base, B.base), vhi = Math.min(A.base + A.f.h, B.base + B.f.h);
    if (!(hi - lo > 0.5 && vhi - vlo > 0.05)) continue;
    const [lowF, highF] = A.f.h <= B.f.h ? [A, B] : [B, A];
    const k = `${lowF.f.cond?.finish_tag || lowF.f.run.condId} under ${highF.f.cond?.finish_tag || highF.f.run.condId}`;
    const layered = Boolean(A.f.cond?.trade && B.f.cond?.trade && A.f.cond.trade !== B.f.cond.trade);
    const o = overlapBy.get(k) || { lf: 0, lowIds: new Set(), h: lowF.f.h, layered };
    o.lf += hi - lo; o.lowIds.add(lowF.f.id); overlapBy.set(k, o);
  }
  for (const [k, o] of overlapBy) {
    // the lower face is drawn a hair prouder so both stay visible (no z-fight)
    if (o.layered) note(`trade-layers-${k}`, `${k}: different trade surfaces share ${Math.round(o.lf * 10) / 10} LF of wall. Their quantities remain separate; 3D offsets are schematic, not material thickness.`);
    else note(`overlap-${k}`, `${k}: both traced on the same wall line over the same heights (the lower one ${ftIn(o.h)} high) for ${Math.round(o.lf * 10) / 10} LF — shown overlapping. If the lower one is the base under the tile, that stretch is counted twice — or, if they are bands of one wall stack, set where each starts (▥ Wall elevations → Wall stack); 3D does not change a quantity.`);
  }
  const overlapLow = new Set([...overlapBy.values()].flatMap((o) => [...o.lowIds]));
  for (const q of quads) {
    if (q.layer !== "tile" || !q.pickId?.startsWith("face:") || !overlapLow.has(q.pickId.slice(5))) continue;
    const { fr } = frameOfFace.get(q.pickId.slice(5));
    q.pts = q.pts.map(([x, y, z]) => [x + fr.n[0] / 96, y, z + fr.n[1] / 96]);
    q.overlap = true;
  }

  // ── the membrane drops on the walls (figured by lib/membranes.js; drawn, never re-figured) ──
  const faceList = [...frameOfFace.values()];
  const sideAlong = (a, b, runSet) => {
    // the tile side of the wall-model face this chain segment lies on (same run, collinear, overlapping)
    const dx = b.x - a.x, dy = b.y - a.y, L = Math.hypot(dx, dy) || 1;
    for (const { f, fr } of faceList) {
      if (!runSet.has(f.run.id)) continue;
      const cross = Math.abs(fr.t[0] * dy - fr.t[1] * dx) / L;
      if (cross > 0.02) continue;
      const off = Math.abs((a.x - fr.o[0]) * fr.n[0] + (a.y - fr.o[1]) * fr.n[1]);
      if (off > 0.1) continue;
      return { n: fr.n, base: frameOfFace.get(f.id).base };
    }
    return { n: [-dy / L, dx / L], base: 0, unknown: true };
  };
  for (const plan of membranePlans || []) {
    const color = /DITRA/i.test(plan.rowItem || "") ? "#e3a21a" : MEMBRANE_COLOR;
    for (const st of plan.layout?.strips || []) {
      if (st.copy) continue;
      const itemId = String(st.srcId).split("~")[0];
      const ch = membraneChains[itemId];
      if (!ch || !ch.pts?.length) continue;
      const pts = ch.pts, n = pts.length, closed = !!ch.closed, runSet = new Set(ch.runIds || []);
      const segs = [];
      let acc = 0;
      for (let i = 0; i < (closed ? n : n - 1); i++) {
        const a = pts[i], b = pts[(i + 1) % n], L = Math.hypot(b.x - a.x, b.y - a.y);
        if (!(L > 1e-6)) continue;
        segs.push({ a, b, u0: acc, u1: acc + L, L, ...sideAlong(a, b, runSet) });
        acc += L;
      }
      const Ltot = acc, H = Number(ch.heightFt) || 0;
      const runLo = st.runMin + (st.minOverageFt || 0), runHi = st.runMax - (st.maxOverageFt || 0);
      const [u0, u1, v0, v1] = st.laneAxis === "x" ? [st.coverMin, st.coverMax, runLo, runHi] : [runLo, runHi, st.coverMin, st.coverMax];
      const U0 = Math.max(0, u0), U1 = Math.min(Ltot, u1), V0 = Math.max(0, v0), V1 = H > 0 ? Math.min(H, v1) : v1;
      if (!(U1 > U0 && V1 > V0)) continue;
      const mid = `mem:${plan.key}:${st.id}`;
      const at = (sg, u, v) => {
        const k = (u - sg.u0) / sg.L;
        const x = sg.a.x + (sg.b.x - sg.a.x) * k, y = sg.a.y + (sg.b.y - sg.a.y) * k, off = TILE_OFF_FT + OVERLAY_OFF_FT;
        return [x + sg.n[0] * off, sg.base + v, y + sg.n[1] * off];
      };
      for (const sg of segs) {
        const a = Math.max(U0, sg.u0), b = Math.min(U1, sg.u1);
        if (!(b > a + 1e-6)) continue;
        quad({ pickId: mid, shapeId: ch.runIds?.[0], condId: plan.conditionId, layer: "membrane", color, opacity: 0.42,
          pts: [at(sg, a, V0), at(sg, b, V0), at(sg, b, V1), at(sg, a, V1)] });
      }
      // lane edges (the seams between drops) and the end splices
      const edgeLine = (ua, va, ub, vb, kind) => {
        for (const sg of segs) {
          if (Math.abs(ua - ub) < 1e-9) { if (ua >= sg.u0 - 1e-6 && ua <= sg.u1 + 1e-6) { lines.push({ shapeId: ch.runIds?.[0], condId: plan.conditionId, layer: "membrane", kind, color: kind === "splice" ? "#7a2e00" : "#9a4a10", a: at(sg, ua, va), b: at(sg, ub, vb) }); break; } continue; }
          const a = Math.max(Math.min(ua, ub), sg.u0), b = Math.min(Math.max(ua, ub), sg.u1);
          if (b > a + 1e-6) lines.push({ shapeId: ch.runIds?.[0], condId: plan.conditionId, layer: "membrane", kind, color: kind === "splice" ? "#7a2e00" : "#9a4a10", a: at(sg, a, va), b: at(sg, b, vb) });
        }
      };
      if (st.laneAxis === "x") { edgeLine(U0, V0, U0, V1, "seam"); edgeLine(U1, V0, U1, V1, "seam"); }
      else { edgeLine(U0, V0, U1, V0, "seam"); edgeLine(U0, V1, U1, V1, "seam"); }
      for (const sp of st.splices || []) {
        const p = st.runMin + sp.atFt;
        if (st.laneAxis === "x") { if (p > V0 && p < V1) edgeLine(U0, p, U1, p, "splice"); }
        else if (p > U0 && p < U1) edgeLine(p, V0, p, V1, "splice");
      }
      info.set(mid, { title: tx("{{v1}} — drop {{v2}}/{{laneCount}}", { v1: plan.rowItem || "Membrane", v2: st.laneIndex + 1, laneCount: st.laneCount }), rows: [
        ["Drop", `${ftIn(Math.max(0, st.laneMax - st.laneMin))} wide × ${ftIn(Math.max(0, st.runMax - st.runMin))} cut`],
        ["Laid", st.laneAxis === "x" ? "vertical drops" : "horizontal courses (folded at the corners)"],
        ["Splices", (st.splices || []).length ? (st.splices || []).map((s) => `at ${ftIn(s.atFt)}`).join(", ") : "none"],
        ["Plan", `${plan.rolls?.map((x) => `${x.count}×${x.label || x.code}`).join(" + ") || ""} · ${r2(plan.orderSf || 0)} SF ordered`]],
        source: `membrane plan ${plan.key} · strip ${st.id}`, shapeId: ch.runIds?.[0] });
    }
  }
  if (ceilingFrom === "nominal" && walls.some((w) => w.faces.some((f) => {
    const c = cById.get(f.run.condId) || {};
    return (!c.trade || c.trade === "flooring") && f.top !== "ceiling" && f.top !== "band" && ceiling > faceBase(f).base + f.h + 0.05;
  }))) note("ceiling", `the wall above a wainscot is drawn to a nominal ${NOMINAL_CEILING_FT}'-0" ceiling (context only)`);
  for (const id of overlapLow) {
    const inf = info.get(`face:${id}`);
    if (inf) inf.rows.push(["Overlap", "another finish is traced on this same wall line over these heights — see the note"]);
  }
  return { quads, bars, lines, pieces, info, elevations, notes, runIds, faceIds, overlaps: [...overlapBy].map(([k, o]) => ({ what: k, lf: Math.round(o.lf * 100) / 100 })) };
}

// an axis box in a face frame → its 5 visible quads (no bottom): s ∈ [s0,s1], off ∈ [o0,o1], v ∈ [v0,v1]
function boxQuads(push, fr, base, s0, s1, o0, o1, v0, v1, props) {
  const P = (s, v, o) => atFrame(fr, base, s, v, o);
  const n = [fr.n[0], 0, fr.n[1]], t = [fr.t[0], 0, fr.t[1]];
  const q = (pts, uv, nn) => push({ ...props, pts, uv, n: nn });
  q([P(s0, v1, o0), P(s1, v1, o0), P(s1, v1, o1), P(s0, v1, o1)], [[s0, o0], [s1, o0], [s1, o1], [s0, o1]], [0, 1, 0]);   // top
  q([P(s0, v0, o1), P(s1, v0, o1), P(s1, v1, o1), P(s0, v1, o1)], [[s0, v0], [s1, v0], [s1, v1], [s0, v1]], n);           // front
  q([P(s0, v0, o0), P(s1, v0, o0), P(s1, v1, o0), P(s0, v1, o0)], [[s0, v0], [s1, v0], [s1, v1], [s0, v1]], n.map((x) => -x || 0)); // back
  q([P(s0, v0, o0), P(s0, v0, o1), P(s0, v1, o1), P(s0, v1, o0)], [[o0, v0], [o1, v0], [o1, v1], [o0, v1]], t.map((x) => -x || 0)); // end
  q([P(s1, v0, o0), P(s1, v0, o1), P(s1, v1, o1), P(s1, v1, o0)], [[o0, v0], [o1, v0], [o1, v1], [o0, v1]], t);           // end
}

// a hex colour lightened (+) or darkened (−) by k
export function shade(hex, k) {
  const n = parseInt(String(hex || "#888888").slice(1), 16);
  const ch = (v) => Math.max(0, Math.min(255, Math.round(k >= 0 ? v + (255 - v) * k : v * (1 + k))));
  const r = ch((n >> 16) & 255), g = ch((n >> 8) & 255), b = ch(n & 255);
  return `#${((r << 16) | (g << 8) | b).toString(16).padStart(6, "0")}`;
}

// the grout drawn behind laid pieces: its own colour, a shade darker when it is as light as the tile
// (the joints would vanish at room scale) — the chip still names the stated colour
export function readableGrout(grout, tile) {
  const lum = (hex) => { const n = parseInt(String(hex || "#888888").slice(1), 16); return (0.2126 * ((n >> 16) & 255) + 0.7152 * ((n >> 8) & 255) + 0.0722 * (n & 255)) / 255; };
  return Math.abs(lum(grout) - lum(tile)) < 0.15 ? shade(grout, -0.38) : grout;
}
