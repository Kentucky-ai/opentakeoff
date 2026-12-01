// TILE IN 3D — the data contract a tile layout engine hands the 3D view, and the stand-in the
// view draws until one does.
//
// The laid pieces come later from the tile-layout branch (Kevin Murphy's tile engine ported to
// this app, feat/tile-layout). The 3D view never lays tile itself: it draws what an engine laid, or
// — with no layout — the finish colour with a GROUT GRID at the size and joint the documents
// state (condition.tile_spec, backend doc_conditions.tile_spec). Both paths share one frame per
// surface, so the grid and the pieces land in the same place.
//
// CONTRACT  spline.tile_layout.v1 (feet throughout)
//   {
//     schema: "spline.tile_layout.v1",
//     floors: { [shapeId]: { joint_in?, grout_color?, pieces: [Piece] } },
//         plan feet in the SHEET frame the roll plan uses: x right, y DOWN from the page's top-left
//         (verts_norm × page px × units_per_px) — the same numbers lib/rollgoods.js lays lanes in.
//     faces:  { [faceId]:  { joint_in?, grout_color?, pieces: [Piece] } },
//         faceId is the wall model's face id (lib/wallModel.js, "wall:<runId>:f<n>"); piece coords are
//         the face's DEVELOPED frame: s feet from the face's start (model u − face.u0), v feet up from
//         the face's bottom (the floor, the tub rim, the counter) — wallModelPayload's `strip`.
//   }
//   Pieces arrive WHOLE (a rotated plank stays rotated, a tile across a room edge or a fold is the
//   whole tile): the VIEW clips each one to the surface it draws on — a floor to its ring minus its
//   holes and claimed deducts, a wall face to its rectangle minus its openings and niche mouths —
//   so a herringbone, basketweave or diagonal field ends at the wall exactly as the canvas's clip
//   path shows it (clipPiece, lib/pieceClip.js). A piece left with nothing inside is not drawn.
//   Piece = { poly: [[a, b], …] }                 an outline (convex or not; a cut L-piece is fine)
//         | { cx, cy, w, h, rot? }                Kevin's TileQuad (tilePatterns/types.ts): centre,
//                                                 size in feet, rotation in radians
//         + optional { cls: "full"|"cut"|"corner", sku, color }
//   A piece is the TILE, not tile+joint: the grout is what shows between pieces (the view paints
//   the surface in the grout colour behind them).
// Nothing here prices anything; pieces are drawn, never counted.
import { PROFILE_COLORS } from "./wallElevationSvg.js";
// piece outlines and the cut to a surface live in lib/pieceClip.js (shared with the 2D developed
// elevation, lib/wallElevationSvg.js); re-exported here for the 3D view's callers
import { piecePolygon, clipRegion, clipPiece } from "../../../lib/pieceClip.js";
export { piecePolygon, clipRegion, clipPiece };

export const TILE_LAYOUT_SCHEMA = "spline.tile_layout.v1";
export const DEFAULT_JOINT_IN = 1 / 8;       // GROUT_DEFAULTS' 1/8" — the same assumption the doc parser carries
export { PROFILE_COLORS };

const GROUT_WORDS = [
  [/BRIGHT\s*WHITE|\bWHITE\b|SNOW|ARCTIC/i, "#f1f0ec"],
  [/CHARCOAL|DARK\s*GR[AE]Y|GRAPHITE|SLATE|IRON/i, "#4d5157"],
  [/\bBLACK\b|ONYX|EBONY/i, "#26272a"],
  [/LIGHT\s*GR[AE]Y|PEARL|SILVER|MIST|FROST/i, "#cbcdcf"],
  [/GR[AE]Y|PEWTER|STONE|DOVE/i, "#9fa3a7"],
  [/BONE|BEIGE|ALMOND|SAND|BISCUIT|IVORY|LINEN|CREAM|TAN|KHAKI/i, "#d9cdb4"],
  [/BROWN|MOCHA|COCOA|WALNUT|ESPRESSO|CHOCOLATE/i, "#7a5c45"],
];
export const DEFAULT_GROUT_COLOR = "#b8b4ab";   // a warm mid grey, labelled assumed

// The grout colour a document names, in words, as a swatch — else the default, flagged.
export function groutColorOf(text) {
  const t = String(text || "");
  for (const [re, hex] of GROUT_WORDS) if (re.test(t)) return { color: hex, stated: true, text: t };
  return { color: DEFAULT_GROUT_COLOR, stated: false, text: t };
}

const val = (f) => (f && typeof f === "object" && "value" in f ? f.value : f);

/**
 * A condition's grout grid from its tile_spec, or null when no size is stated.
 *   { wFt, hFt, jointFt, pattern: "stacked"|"running", patternText, grout:{color, stated},
 *     jointStated, sizeText, cite }
 * Wall faces lay w along the wall and h up it; floors lay w along x (east) and h along y.
 * Only stacked and running bond draw as a grid; any other stated pattern (herringbone, basket…)
 * draws stacked and says so — the laid pieces come from the tile engine, never from here.
 */
const SIZE_RE = /(\d+(?:\.\d+)?)\s*["”]?\s*[xX×]\s*(\d+(?:\.\d+)?)\s*["”]?/;
// no size in the documents: the estimator's own finish row may name one ("… 12x24 vertical
// offset") — used, and labelled as the build-up's, never as the documents'
function buildupSize(cond) {
  const fin = (cond?.buildup || []).find((r) => r && r.role === "finish" && SIZE_RE.test(String(r.item || "")));
  if (!fin) return null;
  const m = String(fin.item).match(SIZE_RE);
  const grout = (cond.buildup || []).find((r) => r?.grout && Number(r.grout.joint_in) > 0);
  return { w: Number(m[1]), h: Number(m[2]), joint: grout ? Number(grout.grout.joint_in) : null, pattern: String(fin.item).replace(SIZE_RE, " ").match(/OFFSET|RUNNING|BRICK|STACK|HERRINGBONE|BASKET/i)?.[0] || "", item: fin.item };
}
export function tileGridOf(cond) {
  if (cond?.trade && cond.trade !== "flooring") return null;
  const ts = cond?.tile_spec;
  const nom = val(ts?.nominal);
  let w = Number(nom?.w_in), h = Number(nom?.h_in), from = "documents";
  let jIn = Number(val(ts?.joint_in)), ptext = String(val(ts?.pattern) || "");
  if (!(w > 0) || !(h > 0)) {
    const b = buildupSize(cond);
    if (!b) return null;
    w = b.w; h = b.h; from = `build-up ("${b.item}")`;
    if (!(jIn > 0) && b.joint > 0) jIn = b.joint;
    if (!ptext) ptext = b.pattern;
  }
  // "horizontal stack" / "vertical offset": the long side runs that way, whatever order the size was written in
  if (/HORIZ/i.test(ptext) && h > w) [w, h] = [h, w];
  else if (/VERT/i.test(ptext) && w > h) [w, h] = [h, w];
  const joint = jIn > 0 ? jIn : DEFAULT_JOINT_IN;
  const running = /RUNNING|OFFSET|BRICK|1\s*\/\s*[23]|THIRD|HALF/i.test(ptext);
  const grout = groutColorOf(val(ts?.grout_color));
  return {
    wFt: w / 12, hFt: h / 12, jointFt: joint / 12, jointIn: joint,
    pattern: running ? "running" : "stacked", patternText: ptext || "stacked (none stated)",
    patternApprox: !!ptext && !running && !/STACK|GRID|STRAIGHT/i.test(ptext),
    grout, jointStated: jIn > 0 && ts?.joint_in?.status !== "assumed", from,
    sizeText: `${fmtIn(w)}×${fmtIn(h)}`, cite: ts?.nominal?.cite || null,
  };
}
function fmtIn(v) { return `${Math.round(v * 100) / 100}"`; }

// The layout for one surface, normalized: { pieces:[{poly, holes?, cls, color}], laid, jointIn, grout }
// or null. With a `clip` region (clipRegion) every piece is cut to it and a piece wholly outside is
// dropped; `laid` is the number of pieces the engine handed over (a clipped piece can split in two).
export function surfaceLayout(layout, kind, id, clip = null) {
  if (!layout || layout.schema !== TILE_LAYOUT_SCHEMA) return null;
  const e = layout[kind === "face" ? "faces" : "floors"]?.[id];
  if (!e || !Array.isArray(e.pieces) || !e.pieces.length) return null;
  const pieces = [];
  let laid = 0;
  for (const p of e.pieces) {
    const poly = piecePolygon(p);
    if (!poly || !poly.every(([a, b]) => Number.isFinite(a) && Number.isFinite(b))) continue;
    const meta = { cls: p.cls || "full", color: p.color || null, sku: p.sku || null };
    const parts = clip ? clipPiece(poly, clip) : [{ poly }];
    if (parts.length) laid++;
    for (const q of parts) pieces.push({ ...q, ...meta });
  }
  if (!pieces.length) return null;
  return { pieces, laid, jointIn: Number(e.joint_in) > 0 ? Number(e.joint_in) : null, grout: groutColorOf(e.grout_color) };
}

// Problems with a handed-over layout, in words (never thrown — the view draws what it can).
export function tileLayoutWarnings(layout, { faceIds = new Set(), shapeIds = new Set() } = {}) {
  const out = [];
  if (!layout) return out;
  if (layout.schema !== TILE_LAYOUT_SCHEMA) { out.push(`tile layout schema "${layout.schema}" is not ${TILE_LAYOUT_SCHEMA} — ignored`); return out; }
  for (const id of Object.keys(layout.faces || {})) if (!faceIds.has(id)) out.push(`tile layout names face ${id}, which the wall model does not have`);
  for (const id of Object.keys(layout.floors || {})) if (!shapeIds.has(id)) out.push(`tile layout names floor ${id}, which is not on this sheet`);
  return out;
}
