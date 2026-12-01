// THE TILE JOB — Kevin Murphy's tile engine (the ported files beside this one) plugged into
// this app's own models. This file is the app's; the engine it drives is Kevin's (knmurphy/opentakeoff
// feat/tile-patterning @db6faf4, Apache-2.0 — see NOTICE and docs/design/TILE_LAYOUT.md).
//
// What it adds on top of the engine (every item is "carried" in the PR):
//   * OPT-IN per condition. A condition lays tile only when it carries a usable `tile_setup` whose
//     `enabled` is not false (Kevin's P1 seeded CT-1 default-on). Nothing here runs otherwise.
//   * INPUTS FROM THE DOCUMENTS. Size / joint / pattern seed from #368's cited `tile_spec`, else
//     from the finish row's own text. A joint the documents never state is CARRIED at 1/8" and
//     raised as a Decision (#357) — never a silent default. An unknown or unsupported pattern is
//     an error chip, never a throw and never a silent grid.
//   * FLOORS are the condition's floor shapes (plus holes and free deducts); WALLS are the shared
//     wall model's faces (#367 `wallModelPayload`): the developed strip, its openings and niche
//     backs as holes, the folds between faces, and the niche returns / bench / curb faces as their
//     own small strips — so a surround's niche is laid, not guessed.
//   * WASTE FROM THE LAYOUT: whole tiles for every full piece and every cut, offcuts reused
//     (Kevin's guillotine pool) within a room or across the job for one product, ×N units nested
//     as N copies. That order is the LAYOUT rung of #365's waste ladder — no % on top (Kevin's
//     ×1.15 × 1.05/1.10 margin stack is not used). The order is stated in TILES and SF only: NO
//     carton quantities until the vendor / supplier quotes come back (the quote
//     gives the carton size, and the app records no quoted carton size yet), and never a "carton size
//     needed" flag.
//   * CORNERS ARE AN OPTION: "wrap the pattern around corners" or "lay each wall
//     on its own", per condition (wrap carried) with a per-run override (shape.wall.tile_corners); the
//     job lays every folded strip BOTH ways so the panel shows both wastes.
//   * FAST, OFF-THREAD, NEVER A CRASH. The balanced origin search is a coordinate descent with a
//     time budget and an LRU memo (Kevin's full |X|×|Y| grid measured 663 ms on a 13-vertex room);
//     the canvas runs the whole job in a Web Worker (tileLayout.worker.js). Every per-room solve is
//     guarded: a failure is an error on that room, the rest of the job still figures.
//
// Pure — no React, no DOM, no fetch — so node tests, the worker and a replay script share it.

import { hasTileSetup, primaryUsableSku, tileConfig } from "./tileSetup.js";
import { solveTileLayout } from "./tileSolve.js";
import { tileCounts } from "./tileCalc/tiles.js";
import { cutSheet } from "./tileCalc/cutsheet.js";
import { reusePlan } from "./tileCalc/reuse.js";
import { fieldRingForBand, ringCornerCount } from "./tileEdges/band.js";
import { getPattern, layoutWarning } from "./tilePatterns/index.js";
import { installedFace } from "./tilePitch.js";
import { piecePolygon, clipRegion, clipPiece } from "../../../lib/pieceClip.js";
import { tx } from "../../../i18n/index.js";

export const TILE_JOB_SCHEMA = "spline.tile_job.v1";
export const DEFAULT_JOINT_IN = 0.125;
export const COMPANY_WASTE_PCT = 0.08;
// the engine's generators — anything else is an error chip, never a silent grid
export const TILE_PATTERNS = {
  grid: "Straight / stacked", brick_50: "Offset 1/2 (running bond)", brick_33: "Offset 1/3",
  diagonal: "Diagonal (45°)", herringbone: "Herringbone", basketweave: "Basketweave",
};
// #368 tile_spec pattern words → engine pattern (+ wall orientation). Words with no generator yet
// (chevron, ashlar, versailles, multi-direction, monolithic, quarter turn) map to themselves and
// read as "no generator" — the estimator picks one, the engine never guesses.
const SPEC_PATTERN = {
  stacked: ["grid", null], stack_horizontal: ["grid", "horizontal"], stack_vertical: ["grid", "vertical"],
  brick_50: ["brick_50", null], brick_33: ["brick_33", null], herringbone: ["herringbone", null],
  basketweave: ["basketweave", null], diagonal: ["diagonal", null],
};
const ORIGIN_HONORING = new Set(["grid", "brick_50", "brick_33", "diagonal"]);
const r2 = (v) => Math.round((Number(v) || 0) * 100) / 100;
const r4 = (v) => Math.round((Number(v) || 0) * 1e4) / 1e4;

// ── inputs: is a condition opted in, and what does it lay ─────────────────────────────────────
export const isLayoutOn = (cond) => hasTileSetup(cond) && cond.tile_setup.enabled !== false;

// A W × H size in a schedule cell / row text: 12x24, 12" x 24", 3 x 16, 17 11/16" x 35 13/32",
// 60x60 cm. Refuses an impossible fraction (7 9/8") rather than reading 8 1/8 — the backend's
// doc_conditions._inches rule, mirrored.
const FRAC = /^(?:(\d+)[\s-]+(\d+)\s*\/\s*(\d+)|(\d+)\s*\/\s*(\d+)|(\d+(?:\.\d+)?))$/;
function inches(tok) {
  const m = FRAC.exec(String(tok || "").trim().replace(/["”″]$/, "").trim());
  if (!m) return null;
  if (m[1]) { const n = +m[2], d = +m[3]; return d && n < d ? +m[1] + n / d : null; }
  if (m[4]) { const n = +m[4], d = +m[5]; return d && n < d ? n / d : null; }
  return +m[6];
}
const SIZE = /(\d+(?:\.\d+)?(?:\s*[- ]\s*\d+\s*\/\s*\d+)?|\d+\s*\/\s*\d+)\s*(?:["”″]|in\b|inch)?\s*[x×X]\s*(\d+(?:\.\d+)?(?:\s*[- ]\s*\d+\s*\/\s*\d+)?|\d+\s*\/\s*\d+)\s*(["”″]|in\b|inch|cm|mm)?/;
// A bare side over this (inches) is not a tile: 600x600 is millimetres, 24x48 inches — the text must say which.
const MAX_BARE_SIDE_IN = 96;
const DIM = "(\\d+(?:\\.\\d+)?(?:\\s*[- ]\\s*\\d+\\s*\\/\\s*\\d+)?|\\d+\\s*\\/\\s*\\d+)";
const THIRD_DIM = new RegExp(`^\\s*[x×X]\\s*${DIM}\\s*(["”″]|in\\b|inch|cm|mm)?`);
export function parseTileSize(text) {
  const src = String(text || "");
  const m = SIZE.exec(src);
  if (!m) return null;
  let a = inches(m[1]), b = inches(m[2]), unit = (m[3] || "").toLowerCase(), quote = m[0].trim();
  // "3/8 x 12 x 24": thickness first. A first side under an inch followed by a third dimension is the thickness.
  const third = a > 0 && a < 1 ? THIRD_DIM.exec(src.slice(m.index + m[0].length)) : null;
  if (third) {
    const c = inches(third[1]);
    a = b; b = c; unit = (third[2] || "").toLowerCase(); quote = `${m[0]}${third[0]}`.trim();
  }
  if (!(a > 0) || !(b > 0)) return { refused: true, quote };
  // no unit on a 600 x 600 or 24 x 96+: inches or millimetres? Asked, never guessed.
  if (!unit && Math.max(a, b) > MAX_BARE_SIDE_IN) return { refused: true, reason: "unit", quote };
  const k = { cm: 1 / 2.54, mm: 1 / 25.4 }[unit] || 1;
  return { w_in: r4(a * k), h_in: r4(b * k), quote };
}
const JOINT_WORDS = /(\d+\s*\/\s*\d+|\d*\.\d+)\s*(?:["”″]|in(?:ch)?)?\s*(?:wide\s+)?(?:grout\s+)?joint/i;

let _seq = 0;
const newSkuId = () => `sku-${Date.now().toString(36)}${(_seq++).toString(36)}`;

/** The tile_setup a condition gets when the estimator turns layout ON: size / joint / pattern from
 *  the documents first (#368 tile_spec on the condition, each field cited), else the finish row's
 *  own text, else typed later. Returns { tile_setup, missing: [...fields the estimator must give] }.
 *  Never invents a size: without one the setup is minted with no usable SKU and the panel asks. */
export function seedTileSetup(cond, { rowText = "", wall = null } = {}) {
  const spec = cond?.tile_spec && typeof cond.tile_spec === "object" ? cond.tile_spec : {};
  const row = (cond?.buildup || []).find((r) => r.role === "finish") || null;
  const text = rowText || [row?.item, row?.spec, cond?.name].filter(Boolean).join(" · ");
  const sources = {};
  let size = null;
  const nominal = spec.actual?.value || spec.nominal?.value;
  if (nominal && nominal.w_in > 0 && nominal.h_in > 0) {
    size = { w_in: nominal.w_in, h_in: nominal.h_in };
    const s = spec.actual?.value ? spec.actual : spec.nominal;
    sources.size = { status: s.status || "stated", cite: s.cite || null, from: "tile_spec" };
  } else {
    const p = parseTileSize(text);
    if (p && !p.refused) { size = { w_in: p.w_in, h_in: p.h_in }; sources.size = { status: "stated", cite: { ref: row ? "finish row" : "condition name", quote: p.quote }, from: "row" }; }
    else if (p?.refused) sources.size = { status: "refused", cite: { ref: "finish row", quote: p.quote }, ...(p.reason ? { reason: p.reason } : {}),
      note: p.reason === "unit" ? tx("\"{{quote}}\" has no unit (inches or millimetres?) — refused, not guessed; type the size with its unit", { quote: p.quote })
        : tx("a dimension is not a valid fraction — refused, not guessed") };
  }
  // joint: stated (tile_spec or the row) else CARRIED 1/8" — and the question is raised by the job
  let joint = null;
  if (spec.joint_in?.value > 0 && spec.joint_in.status === "stated") { joint = spec.joint_in.value; sources.joint = { status: "stated", cite: spec.joint_in.cite || null, from: "tile_spec" }; }
  else {
    const j = JOINT_WORDS.exec(text);
    const v = j ? inches(j[1]) : null;
    if (v > 0) { joint = v; sources.joint = { status: "stated", cite: { ref: "finish row", quote: j[0] }, from: "row" }; }
  }
  if (!joint) { joint = DEFAULT_JOINT_IN; sources.joint = { status: "assumed", note: tx("no joint width stated in the schedule, legend or spec — carried at 1/8\" (a question is raised)") }; }
  // pattern + wall orientation
  let pattern = "grid", orientation = null;
  const pv = spec.pattern?.value;
  if (pv) {
    const [p, o] = SPEC_PATTERN[pv] || [pv, null];
    pattern = p; orientation = o;
    sources.pattern = { status: "stated", cite: spec.pattern.cite || null, from: "tile_spec" };
  } else {
    const t = text.toLowerCase();
    const hit = [["herringbone", "herringbone"], ["basketweave", "basketweave"], ["diagonal", "diagonal"], ["1/3 offset", "brick_33"], ["third offset", "brick_33"],
      ["33% offset", "brick_33"], ["1/2 offset", "brick_50"], ["50% offset", "brick_50"], ["running bond", "brick_50"], ["brick", "brick_50"], ["offset", "brick_50"],
      ["stack", "grid"], ["grid", "grid"]].find(([w]) => t.includes(w));
    if (hit && hit[0] === "offset") {
      // "offset" with no fraction: the documents say offset, not how much — 1/2 is carried and the
      // fraction is a Decision (a side over 18" is where ANSI A108.02 limits the offset)
      pattern = "brick_50";
      sources.pattern = { status: "assumed", kind: "offset_fraction", cite: { ref: "finish row", quote: "offset" }, note: tx("the documents say offset but not the fraction — 1/2 carried (a question is raised)") };
    } else if (hit) { pattern = hit[1]; sources.pattern = { status: "stated", cite: { ref: "finish row", quote: hit[0] }, from: "row" }; }
    else sources.pattern = { status: "assumed", note: tx("no pattern stated — carried straight/stacked (a question is raised)") };
    if (/\bvertical\b/.test(t)) orientation = "vertical";
    else if (/\bhorizontal\b/.test(t)) orientation = "horizontal";
  }
  if (orientation) sources.orientation = { status: sources.pattern.status === "assumed" ? "stated" : sources.pattern.status, cite: sources.pattern.cite || null };
  const long = size ? Math.max(size.w_in, size.h_in) : 0, short = size ? Math.min(size.w_in, size.h_in) : 0;
  const tile_setup = {
    enabled: true,
    pattern,
    origin: [0, 0],
    rotation_deg: 0,
    edge_strategy: "balanced",
    // w_in is the LONG side, laid along the room's x / the wall's U; orientation "vertical" turns the
    // whole pattern 90° on a wall (long side up; an offset then staggers its columns up the wall)
    skus: size ? [{ id: newSkuId(), name: row?.item || cond?.finish_tag || "Tile", w_in: long, h_in: short, color: cond?.color || "#8a8f98" }] : [],
    joint: { width_in: joint },
    ...(orientation ? { orientation } : {}),
    reuse: { scope: "room", sliver_threshold_in: 2, kerf_in: 0.125 },
    // corners: wrap the pattern around them (carried) or lay each wall on its own — the estimator's
    // option per condition, overridable per run; the panel shows both wastes
    wall_corner_mode: "wrap",
    sources: { ...sources, corners: { status: "carried", note: tx("wrap the pattern around corners — carried; \"lay each wall on its own\" is one select away and the panel shows both wastes") } },
  };
  const missing = size ? [] : ["size"];
  return { tile_setup, missing, wall };
}

/** The engine's TileSetup for a condition plus what is wrong with it. Never throws.
 *  { setup, errors: [{code, message}], chips: [{kind, text}] } — an error means no layout. */
export function resolveTileSetup(cond) {
  const ts = cond?.tile_setup;
  const errors = [], chips = [];
  if (!ts || typeof ts !== "object" || Array.isArray(ts)) return { setup: null, errors: [{ code: "off", message: tx("tile layout is off for this condition") }], chips };
  const sku = primaryUsableSku(ts);
  if (!sku) errors.push({ code: "size", message: tx("tile size needed — the documents gave none this engine could read; type it (e.g. 12 x 24)") });
  const pattern = String(ts.pattern || "grid");
  if (!getPattern(pattern)) errors.push({ code: "unknown_pattern", message: tx("no layout generator for \"{{pattern}}\" — pick straight, offset, diagonal, herringbone or basketweave", { pattern }) });
  const joint = Number(ts.joint?.width_in);
  if (!(joint >= 0) || joint > 1) errors.push({ code: "joint", message: tx("grout joint {{width_in}} in is not a joint width", { width_in: ts.joint?.width_in }) });
  const lw = layoutWarning(ts);
  if (lw) chips.push({ kind: "warn", text: lw });
  const src = ts.sources || {};
  if (src.joint?.status === "assumed") chips.push({ kind: "assumed", code: "joint", text: tx("joint 1/8\" ASSUMED — no document states it (question)", {  }) });
  if (src.pattern?.status === "assumed") chips.push({ kind: "assumed", code: "pattern", text: src.pattern.kind === "offset_fraction" ? tx("offset 1/2 ASSUMED — the documents say offset, not the fraction (question)") : tx("pattern ASSUMED straight/stacked — no document states it (question)") });
  if (src.size?.status === "refused") chips.push({ kind: "error", text: tx("size \"{{quote}}\" refused — {{v1}}", { quote: src.size.cite?.quote, v1: src.size.reason === "unit" ? tx("no unit stated (inches or millimetres?); type the size with its unit") : tx("not a valid fraction") }) });
  // the engine's view: vertical orientation = the whole pattern turned 90° on a wall (a vertical
  // offset runs its columns up the wall, offset by half a tile height)
  const setup = { ...ts, pattern, joint: { width_in: joint >= 0 ? joint : DEFAULT_JOINT_IN } };
  return { setup: errors.length ? null : setup, errors, chips };
}

// ── geometry helpers ──────────────────────────────────────────────────────────────────────────
function ringArea(r) {
  let a = 0;
  for (let i = 0, j = r.length - 1; i < r.length; j = i++) a += (r[j][0] + r[i][0]) * (r[j][1] - r[i][1]);
  return Math.abs(a) / 2;
}
function bboxOf(r) {
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const [x, y] of r) { if (x < minX) minX = x; if (y < minY) minY = y; if (x > maxX) maxX = x; if (y > maxY) maxY = y; }
  return { minX, minY, maxX, maxY };
}
const modp = (v, p) => (p > 0 ? ((v % p) + p) % p : 0);
function centerOffset(min, max, pitch) {
  const span = max - min;
  if (!(span > 0) || !(pitch > 0)) return 0;
  const n = Math.ceil(span / pitch - 1e-9);
  return modp(min - (n * pitch - span) / 2, pitch);
}
const dedupe = (vals) => [...new Map(vals.map((v) => [v.toFixed(6), v])).values()];
const nowMs = () => (typeof performance !== "undefined" && performance.now ? performance.now() : Date.now());

// ── the ORIGIN search (this app's): same objective as Kevin's optimizeOrigin — no sub-half-tile
// slivers first, then balanced cuts on opposite walls — but (1) a coordinate descent over the
// edge-aligned candidates (x with y fixed, y with the best x, x again: |X|+|Y|+|X| solves, not
// |X|×|Y|), (2) a time budget that keeps the best so far, (3) the balance term reads which side a
// cut OVERHANGS (Kevin's own origin.ts notes the edge-coincidence test is vacuous for a real cut), and
// (4) an LRU memo so a reload or an unrelated edit never searches again.
const ORIGIN_MEMO = new Map();
const MEMO_MAX = 600;
function memoGet(k) { const v = ORIGIN_MEMO.get(k); if (v) { ORIGIN_MEMO.delete(k); ORIGIN_MEMO.set(k, v); } return v; }
function memoSet(k, v) { ORIGIN_MEMO.set(k, v); if (ORIGIN_MEMO.size > MEMO_MAX) ORIGIN_MEMO.delete(ORIGIN_MEMO.keys().next().value); }
export const clearOriginMemo = () => ORIGIN_MEMO.clear();

// a cut's kept width along the plan's x and y (the tile's own frame turned by its rotation)
function cutXY(c) {
  const s = Math.abs(Math.sin(c.quad.rot || 0));
  return s > 0.7 ? [c.cut.h_in, c.cut.w_in, c.quad.h * 12, c.quad.w * 12] : [c.cut.w_in, c.cut.h_in, c.quad.w * 12, c.quad.h * 12];
}
export function layoutScore(classified, box, axes = "xy") {
  let slivers = 0, lx = 0, hx = 0, ly = 0, hy = 0;
  const E = 1e-3;
  for (const c of classified) {
    if ((c.cls !== "cut" && c.cls !== "corner") || !c.cut) continue;
    const [cx, cy, fx, fy] = cutXY(c);
    const s = Math.abs(Math.sin(c.quad.rot || 0)), axisAligned = s < 1e-6 || s > 1 - 1e-6;
    const hw = (s > 0.7 ? c.quad.h : c.quad.w) / 2, hh = (s > 0.7 ? c.quad.w : c.quad.h) / 2;
    const xCut = cx > 0.1 && cx < fx - 0.3, yCut = cy > 0.1 && cy < fy - 0.3;
    if ((axes.includes("x") && xCut && cx < 0.5 * fx) || (axes.includes("y") && yCut && cy < 0.5 * fy)) slivers++;
    if (!axisAligned) continue;
    if (xCut) { if (c.quad.cx - hw < box.minX - E) lx += cx; if (c.quad.cx + hw > box.maxX + E) hx += cx; }
    if (yCut) { if (c.quad.cy - hh < box.minY - E) ly += cy; if (c.quad.cy + hh > box.maxY + E) hy += cy; }
  }
  const balance = (axes.includes("x") ? Math.abs(lx - hx) : 0) + (axes.includes("y") ? Math.abs(ly - hy) : 0);
  return { score: slivers * 1000 + balance, slivers, balance };
}

// The analytic proxy: for every axis-parallel edge of the ring and its holes, the kept width of the
// tile column / row it cuts (per row phase of an offset pattern), scored like layoutScore — slivers
// under half a tile first, then the low-side vs high-side imbalance — weighted by how many tiles run
// along that edge. Non-axis edges are ignored (the real solve settles those).
function proxyScore(ring, holes, ox, oy, pX, pY, cfg) {
  const rot = Math.abs(Math.sin(((cfg.rotation_deg || 0) * Math.PI) / 180)) > 0.7;
  const tw = (rot ? cfg.h_in : cfg.w_in) / 12, th = (rot ? cfg.w_in : cfg.h_in) / 12, j = cfg.joint_in / 12;
  const phases = cfg.pattern === "brick_50" ? [0, 0.5] : cfg.pattern === "brick_33" ? [0, 1 / 3, 2 / 3] : [0];
  let slivers = 0, lx = 0, hx = 0, ly = 0, hy = 0;
  const rings = [ring, ...holes];
  const sa = (r) => { let a = 0; for (let i = 0, k = r.length - 1; i < r.length; k = i++) a += (r[k][0] * r[i][1] - r[i][0] * r[k][1]); return a; };
  rings.forEach((r, ri) => {
    const ccw = sa(r) > 0 === (ri === 0);          // interior on the LEFT of each edge when true
    for (let i = 0; i < r.length; i++) {
      const a = r[i], b = r[(i + 1) % r.length], dx = b[0] - a[0], dy = b[1] - a[1];
      const len = Math.hypot(dx, dy);
      if (len < 1e-6) continue;
      const nx = ccw ? -dy : dy, ny = ccw ? dx : -dx;   // inward normal
      if (Math.abs(dx) < 1e-6) {                          // vertical wall at x = a.x
        const along = Math.max(1, len / pY);
        for (const ph of phases) {
          const m = modp(a[0] - ox - ph * pX, pX);
          if (m < 1e-6 || pX - m < 1e-6) continue;
          const kept = (nx > 0 ? pX - m : m) - j / 2;
          const w = along / phases.length;
          if (kept > 0 && kept < 0.5 * tw) slivers += w;
          if (nx > 0) lx += kept * 12 * w; else hx += kept * 12 * w;
        }
      } else if (Math.abs(dy) < 1e-6) {                   // horizontal wall at y = a.y
        const along = Math.max(1, len / pX);
        const m = modp(a[1] - oy, pY);
        if (m < 1e-6 || pY - m < 1e-6) continue;
        const kept = (ny > 0 ? pY - m : m) - j / 2;
        if (kept > 0 && kept < 0.5 * th) slivers += along;
        if (ny > 0) ly += kept * 12 * along; else hy += kept * 12 * along;
      }
    }
  });
  return slivers * 1000 + Math.abs(lx - hx) + Math.abs(ly - hy);
}

/** Balanced origin for a floor ring. { origin, slivers, solves, ms, budgetHit, memo } */
export function searchOrigin(setup, ring, holes = [], { budgetMs = 180 } = {}) {
  const cfg = tileConfig(setup);
  const key = JSON.stringify([ring.map(([x, y]) => [r4(x), r4(y)]), holes.map((h) => h.map(([x, y]) => [r4(x), r4(y)])), cfg.w_in, cfg.h_in, cfg.joint_in, cfg.pattern, cfg.rotation_deg]);
  const hit = memoGet(key);
  if (hit) return { ...hit, memo: true, ms: 0, solves: 0 };
  const t0 = nowMs();
  const box = bboxOf(ring);
  if (!ORIGIN_HONORING.has(cfg.pattern)) {
    const out = { origin: Array.isArray(setup.origin) ? setup.origin : [0, 0], slivers: null, solves: 0, ms: 0, budgetHit: false, skipped: cfg.pattern };
    memoSet(key, out);
    return out;
  }
  const rot = Math.abs(Math.sin(((cfg.rotation_deg || 0) * Math.PI) / 180)) > 0.7;
  const pX = ((rot ? cfg.h_in : cfg.w_in) + cfg.joint_in) / 12, pY = ((rot ? cfg.w_in : cfg.h_in) + cfg.joint_in) / 12;
  const xs = dedupe([centerOffset(box.minX, box.maxX, pX), 0, ...ring.map(([x]) => modp(x, pX))]);
  const ys = dedupe([centerOffset(box.minY, box.maxY, pY), 0, ...ring.map(([, y]) => modp(y, pY))]);
  let solves = 0, budgetHit = false, slowest = 0;
  const evalAt = (o) => {
    solves++;
    const t = nowMs();
    const { classified } = solveTileLayout({ tile_setup: { ...setup, origin: o }, ring_ft: ring, holes_ft: holes });
    slowest = Math.max(slowest, nowMs() - t);
    return layoutScore(classified, box);
  };
  // the budget is honored BEFORE a solve starts: stop when the next one would run past it
  const overBudget = () => nowMs() - t0 + slowest > budgetMs;
  // AXIS-ALIGNED stack / offset (the common case): rank every candidate pair with an ANALYTIC proxy
  // — the piece each wall keeps is the wall's position mod the pitch, per row phase — and solve the
  // best few for real first. Then a coordinate descent from the best (x, then y, then x) while the
  // budget lasts. The pick is always a real solve's score, never the proxy's.
  const quarter = Math.abs(Math.sin(((cfg.rotation_deg || 0) * Math.PI) / 90)) < 1e-6 && cfg.pattern !== "diagonal";
  let best = null, proxied = 0;
  const seen = new Set();
  const tryAt = (o) => {
    const k = `${o[0].toFixed(6)},${o[1].toFixed(6)}`;
    if (seen.has(k)) return;
    seen.add(k);
    const sc = evalAt(o);
    if (!best || sc.score < best.score - 1e-9) best = { origin: o, ...sc };
  };
  if (quarter) {
    const ranked = [];
    for (const x of xs) for (const y of ys) ranked.push({ o: [x, y], p: proxyScore(ring, holes, x, y, pX, pY, cfg) });
    ranked.sort((a, b) => a.p - b.p);
    proxied = ranked.length;
    for (const cand of [{ o: [xs[0], ys[0]] }, ...ranked.slice(0, 6)]) { if (best && overBudget()) { budgetHit = true; break; } tryAt(cand.o); }
  } else tryAt([xs[0], ys[0]]);
  const pass = (axis, list) => {
    for (const v of list) {
      if (overBudget()) { budgetHit = true; return; }
      tryAt(axis === "x" ? [v, best.origin[1]] : [best.origin[0], v]);
    }
  };
  pass("x", xs); pass("y", ys); pass("x", xs);
  const out = { origin: best.origin, slivers: best.slivers, balance: r2(best.balance), solves, ms: Math.round(nowMs() - t0), budgetHit, ...(proxied ? { proxy: proxied } : {}) };
  memoSet(key, out);
  return out;
}

/** Balanced U origin for a wall strip: V is pinned to the band's bottom (floor or tub rim — a full
 *  course sits there, the cut goes to the top), U is centered/balanced. Orientation-aware: a
 *  pattern turned 90° has its U pitch on the tile's other side (Kevin's wall origin assumed 0°). */
export function searchWallOrigin(setup, L, H, holes = []) {
  const cfg = tileConfig(setup);
  const key = JSON.stringify(["w", r4(L), r4(H), holes.map((h) => h.map(([x, y]) => [r4(x), r4(y)])), cfg.w_in, cfg.h_in, cfg.joint_in, cfg.pattern, cfg.rotation_deg]);
  const hit = memoGet(key);
  if (hit) return { ...hit, memo: true };
  const ring = [[0, 0], [L, 0], [L, H], [0, H]];
  if (!ORIGIN_HONORING.has(cfg.pattern) && cfg.pattern !== "herringbone" && cfg.pattern !== "basketweave") return { origin: [0, 0], solves: 0 };
  const rot = Math.abs(Math.sin(((cfg.rotation_deg || 0) * Math.PI) / 180)) > 0.7;
  const pU = ((rot ? cfg.h_in : cfg.w_in) + cfg.joint_in) / 12;
  const us = dedupe([centerOffset(0, L, pU), 0, modp(L, pU), modp(L / 2, pU)]);
  let best = null, solves = 0;
  for (const u of us) {
    solves++;
    const { classified } = solveTileLayout({ tile_setup: { ...setup, origin: [u, 0] }, ring_ft: ring, holes_ft: holes });
    const s = layoutScore(classified, { minX: 0, maxX: L, minY: 0, maxY: H }, "x");
    if (!best || s.score < best.score - 1e-9) best = { origin: [u, 0], ...s };
  }
  const out = { origin: best.origin, slivers: best.slivers, solves };
  memoSet(key, out);
  return out;
}

// ── one piece of geometry laid ──────────────────────────────────────────────────────────────
// A laid region: its classified cells, counts, cut list and the pieces a drawing (or the 3D view)
// needs. `frame` says what x/y mean: plan feet (a floor) or wall u/v feet (a strip).
function summarize(layout, { netSf, copies, frame }) {
  const counts = tileCounts(layout.classified);
  const cuts = cutSheet(layout.classified);
  const joint_ft = (layout.config.joint_in || 0) / 12;
  const pieces = [];
  for (const c of layout.classified) {
    if (c.cls === "out" || c.cls === "hole") continue;
    const inset = installedFace(c.quad.w, c.quad.h, joint_ft);
    pieces.push({ cx: r4(c.quad.cx), cy: r4(c.quad.cy), w: r4(inset.w), h: r4(inset.h), nw: r4(c.quad.w), nh: r4(c.quad.h), rot: r4(c.quad.rot || 0), cls: c.cls, sku: c.quad.skuId,
      ...(c.cut ? { cut_in: [r2(c.cut.w_in), r2(c.cut.h_in)], ...(c.cut.lShaped ? { l: true } : {}) } : {}) });
  }
  return { counts, cuts, pieces, netSf, copies, frame, warnings: layout.warnings || [] };
}

/** Lay one floor region. room = { id, condId, ring: [[x,y] ft], holes, copies, tile_layout?, areaSf? } */
export function layFloor(room, setup, opts = {}) {
  const t0 = nowMs();
  const holes = room.holes || [];
  const bandCfg = room.tile_layout?.band || setup.band || null;
  const fb = fieldRingForBand({ ring_ft: room.ring, holes_ft: holes, band: bandCfg });
  const warnings = [];
  let band = null;
  if (fb.invalidWidth) warnings.push("Band width must be > 0 — band skipped.");
  else if (fb.band && !fb.rings) warnings.push(`Band skipped: room too small for a ${fb.band.width_ft}' band at ${fb.band.offset_ft}' offset.`);
  else if (fb.band && fb.rings) {
    const bsku = (setup.skus || []).find((s) => s.id === fb.band.sku_id) || primaryUsableSku(setup);
    const len = Math.max(Number(bsku?.w_in) || 0, Number(bsku?.h_in) || 0) / 12;
    let lf = 0; const o = fb.rings.outer;
    for (let i = 0; i < o.length; i++) { const a = o[i], b = o[(i + 1) % o.length]; lf += Math.hypot(b[0] - a[0], b[1] - a[1]); }
    if (len > 0) band = { netSf: Math.max(0, clipRegion(o, holes).geom().getArea() - clipRegion(fb.rings.inner, holes).geom().getArea()), sku: bsku.id, lf: r2(lf), tiles: Math.ceil(lf / len), corners: ringCornerCount(o), outer: o, inner: fb.rings.inner };
  }
  const ring = fb.fieldRing_ft;
  const pinned = Array.isArray(room.tile_layout?.origin) ? room.tile_layout.origin : null;
  const rotation_deg = room.tile_layout?.rotation != null ? Number(room.tile_layout.rotation) || 0 : Number(setup.rotation_deg) || 0;
  let origin = pinned || setup.origin || [0, 0], search = null;
  const solveSetup = { ...setup, rotation_deg };
  if (!pinned && setup.edge_strategy === "balanced") {
    search = searchOrigin(solveSetup, ring, holes, { budgetMs: opts.budgetMs ?? 180 });
    origin = search.origin;
  }
  const layout = solveTileLayout({ tile_setup: { ...solveSetup, origin }, ring_ft: ring, holes_ft: holes });
  if (layout.error) return { id: room.id, error: layout.error };
  const netSf = band ? clipRegion(ring, holes).geom().getArea() : Math.max(0, ringArea(room.ring) - holes.reduce((n, h) => n + ringArea(h), 0));
  const out = summarize(layout, { netSf, copies: room.copies || 1, frame: "plan_ft" });
  out.warnings = [...warnings, ...out.warnings];
  return { id: room.id, kind: "floor", condId: room.condId, sheet: room.sheet, origin: origin.map(r4), pinned: !!pinned, search, band, classified: layout.classified, ...out, ms: Math.round(nowMs() - t0) };
}

// ── walls: the shared wall model's faces → strips ─────────────────────────────────────────────
/** Strips to lay, off `wallModelPayload(model)` (plain JSON, feet): consecutive faces of one
 *  condition at one height and bottom are ONE strip (a pattern wraps the corner between them),
 *  plus each niche back + returns, bench and curb as its own small strip. */
export function wallStrips(payload, isOn = () => true) {
  const strips = [];
  for (const w of payload?.walls || []) {
    const faces = w.faces || [];
    let i = 0;
    while (i < faces.length) {
      const f0 = faces[i];
      if (!isOn(f0.condition_id)) { i++; continue; }
      const group = [f0];
      let j = i + 1;
      // a run's own corner option (shape.wall.tile_corners) splits the strip where it changes
      while (j < faces.length && faces[j].condition_id === f0.condition_id && Math.abs(faces[j].height_ft - f0.height_ft) < 1e-6 && faces[j].bottom === f0.bottom
        && (faces[j].tile_corners || null) === (f0.tile_corners || null)) { group.push(faces[j]); j++; }
      const U0 = group[0].u0_ft, L = group.reduce((n, f) => n + f.width_ft, 0), H = f0.height_ft;
      const holes = [], folds = [];
      for (const f of group) {
        for (const o of f.openings || []) if (o.head_ft > o.sill_ft) holes.push({ kind: "opening", r: [[o.u0_ft - U0, o.sill_ft], [o.u1_ft - U0, o.sill_ft], [o.u1_ft - U0, o.head_ft], [o.u0_ft - U0, o.head_ft]] });
        for (const n of f.niches || []) if (n.height_ft > 0 && n.u1_ft > n.u0_ft) holes.push({ kind: "niche", r: [[n.u0_ft - U0, n.sill_ft], [n.u1_ft - U0, n.sill_ft], [n.u1_ft - U0, n.sill_ft + n.height_ft], [n.u0_ft - U0, n.sill_ft + n.height_ft]] });
      }
      for (const jn of w.joints || []) {
        const k = group.findIndex((f) => f.id === jn.from);
        if (k < 0 || k === group.length - 1 || group[k + 1].id !== jn.to || jn.kind === "flat") continue;
        folds.push({ u_ft: r4(jn.u_ft - U0), kind: jn.kind === "outside" ? "outside" : "inside", unknown: jn.kind === "unknown", vertexIndex: folds.length + 1 });
      }
      const copies = f0.copies || 1;
      strips.push({ id: `${w.id}:${group.map((f) => f.index + 1).join("-")}`, kind: "field", wallId: w.id, wallName: w.name, sheet: w.sheet_id, condId: f0.condition_id,
        faceIds: group.map((f) => f.id), faces: group.map((f) => ({ id: f.id, u0: r4(f.u0_ft - U0), u1: r4(f.u1_ft - U0), plan: f.plan, shape_id: f.shape_id })),
        U0: r4(U0), L: r4(L), H: r4(H), bottom: f0.bottom, top: f0.top, holes, folds, copies, cornerMode: f0.tile_corners === "wrap" || f0.tile_corners === "reset" ? f0.tile_corners : null });
      // niche back + four returns, bench faces — small strips of the same finish
      for (const f of group) {
        for (const n of f.niches || []) {
          const nw = n.u1_ft - n.u0_ft, nh = n.height_ft, d = n.depth_ft || 0;
          if (!(nw > 0 && nh > 0)) continue;
          const sub = [[tx("niche back"), nw, nh, 1]];
          if (d > 0) sub.push(["niche jambs", d, nh, 2], ["niche sill + head", nw, d, 2]);
          for (const [nm, a, b, k] of sub) strips.push({ id: `${f.id}:${n.id}:${nm}`, kind: "return", label: nm, wallId: w.id, wallName: w.name, sheet: w.sheet_id, condId: f.condition_id, faceIds: [f.id], L: r4(a), H: r4(b), holes: [], folds: [], copies: copies * k, bottom: "none" });
        }
        for (const b of f.benches || []) {
          const bw = b.u1_ft - b.u0_ft, d = b.depth_ft || 0, h = b.height_ft || 0;
          if (!(bw > 0 && d > 0 && h > 0)) continue;
          const free = (b.ends || []).filter((e) => e === "free").length;
          const sub = [[tx("bench top"), bw, d, 1], [tx("bench front"), bw, h, 1]];
          if (free) sub.push(["bench ends", d, h, free]);
          for (const [nm, a, bb, k] of sub) strips.push({ id: `${f.id}:${b.id}:${nm}`, kind: "return", label: nm, wallId: w.id, wallName: w.name, sheet: w.sheet_id, condId: f.condition_id, faceIds: [f.id], L: r4(a), H: r4(bb), holes: [], folds: [], copies: copies * k, bottom: "none" });
        }
      }
      i = j;
    }
    for (const c of w.curbs || []) {
      if (!isOn(c.condition_id) || !(c.length_ft > 0 && c.height_ft > 0 && c.depth_ft > 0)) continue;
      const face = faces.find((f) => f.condition_id === c.condition_id) || faces[0];
      const copies = face?.copies || 1;
      const sub = [[tx("curb faces"), c.length_ft, c.height_ft, 2], [tx("curb top"), c.length_ft, c.depth_ft, 1]];
      if (c.free_ends) sub.push(["curb ends", c.depth_ft, c.height_ft, c.free_ends]);
      for (const [nm, a, b, k] of sub) strips.push({ id: `${w.id}:${c.id}:${nm}`, kind: "return", label: nm, wallId: w.id, wallName: w.name, sheet: w.sheet_id, condId: c.condition_id, faceIds: [], L: r4(a), H: r4(b), holes: [], folds: [], copies: copies * k, bottom: "floor" });
    }
  }
  return strips;
}

/** Lay one wall strip: V pinned to the bottom, U balanced; WRAP lays one continuous strip and a
 *  tile across a fold is cut there (one tile, both pieces used — Kevin's wrap), RESET lays each
 *  face on its own. Vertical orientation turns the pattern 90°. The mode is `force` (the job's
 *  both-ways comparison), else the run's own option, else the condition's, else wrap (carried). */
export const cornerModeOf = (strip, setup) => (strip?.cornerMode === "wrap" || strip?.cornerMode === "reset" ? strip.cornerMode
  : setup?.wall_corner_mode === "reset" ? "reset" : "wrap");
export function layStrip(strip, setup, force = null) {
  const t0 = nowMs();
  const rotation_deg = (Number(setup.rotation_deg) || 0) + (setup.orientation === "vertical" ? 90 : 0);
  const base = { ...setup, rotation_deg };
  const mode = force === "wrap" || force === "reset" ? force : cornerModeOf(strip, setup);
  const holes = strip.holes.map((h) => h.r);
  const segs = mode === "reset" && strip.folds.length ? [0, ...strip.folds.map((f) => f.u_ft), strip.L].slice(1).map((b, k, a) => [k === 0 ? 0 : a[k - 1], b]) : [[0, strip.L]];
  const classified = [], origins = [];
  for (const [a, b] of segs) {
    const L = b - a;
    if (!(L > 1e-6) || !(strip.H > 1e-6)) continue;
    const segHoles = holes.map((h) => h.map(([x, y]) => [x - a, y])).filter((h) => h.some(([x]) => x > 0 && x < L) || h.every(([x]) => x >= 0 && x <= L));
    const o = searchWallOrigin(base, L, strip.H, segHoles);
    origins.push(o.origin);
    const lay = solveTileLayout({ tile_setup: { ...base, origin: o.origin }, ring_ft: [[0, 0], [L, 0], [L, strip.H], [0, strip.H]], holes_ft: segHoles });
    if (lay.error) return { id: strip.id, error: lay.error };
    for (const c of lay.classified) classified.push(a ? { ...c, quad: { ...c.quad, cx: c.quad.cx + a } } : c);
  }
  // WRAP: a tile across a fold (inside or outside) is cut there — one tile yields both pieces
  let foldCuts = 0;
  if (mode === "wrap") {
    for (const f of strip.folds) {
      for (let k = 0; k < classified.length; k++) {
        const c = classified[k];
        if (c.cls !== "full" && c.cls !== "cut") continue;
        const s = Math.abs(Math.sin(c.quad.rot || 0)), hw = (s > 0.7 ? c.quad.h : c.quad.w) / 2;
        if (f.u_ft > c.quad.cx - hw + 1e-6 && f.u_ft < c.quad.cx + hw - 1e-6) { classified[k] = { ...c, cls: "corner", fold: f.kind }; foldCuts++; }
      }
    }
  }
  const holesSf = holes.reduce((n, h) => n + ringArea(h), 0);
  const netSf = Math.max(0, strip.L * strip.H - holesSf);
  const out = summarize({ classified, config: tileConfig(base), warnings: [] }, { netSf, copies: strip.copies || 1, frame: "wall_ft" });
  return { id: strip.id, kind: "wall", strip, mode, origins, foldCuts, classified, ...out, ms: Math.round(nowMs() - t0) };
}

// ── ordering: whole tiles (the LAYOUT rung) ───────────────────────────────────────────────────
// Product identity for the offcut pool: the finish row's product_key, else its exact item text
// (case/space-insensitive), else the condition's tag — plus the tile size. Never fuzzy (the
// container-rounding rule, WASTE_AND_CONTAINERS.md §2).
// NO CARTONS: the order is tiles and SF until the vendor / supplier quotes come
// back — the quote gives the carton size. The app records no quoted carton size (the per-project
// finish_price_overrides are a price per unit only), so no carton count is figured from a finish
// row's coverage or a SKU's per_box, and nothing asks for one.
export function productKeyOf(cond, sku) {
  const row = (cond?.buildup || []).find((r) => r.role === "finish") || null;
  const id = row?.product_key || String(row?.item || "").trim().toLowerCase().replace(/\s+/g, " ") || String(cond?.finish_tag || cond?.id || "").trim().toLowerCase();
  const a = Math.min(sku.w_in, sku.h_in), b = Math.max(sku.w_in, sku.h_in);
  return `${id}|${r4(a)}x${r4(b)}${(cond?.tile_setup?.skus?.length || 0) > 1 ? `|sku:${sku.id}` : ""}`;
}

// one region's classified cells, grouped by SKU
function cellsBySku(res) {
  const m = new Map();
  for (const c of res.classified || []) {
    if (c.cls === "out" || c.cls === "hole") continue;
    if (!m.has(c.quad.skuId)) m.set(c.quad.skuId, []);
    m.get(c.quad.skuId).push(c);
  }
  return m;
}

/**
 * THE JOB: every opted-in condition's floors and walls laid, pooled per product, ordered.
 *   conditions: canvas conditions (only opted-in ones lay)
 *   rooms:      floor regions [{ id, condId, sheet, ring, holes, copies, tile_layout }]
 *   wall:       wallModelPayload(model) or null
 * Returns { schema, byCond, products, regions, plans, decisions, perf }.
 */
export function figureTileJob({ conditions, rooms = [], wall = null, measuredByCond = {}, shapeNorms = {}, budgetMs = 180 } = {}) {
  const t0 = nowMs();
  const cById = new Map((conditions || []).map((c) => [c.id, c]));
  const setups = new Map(), byCond = {};
  for (const c of conditions || []) {
    if (!isLayoutOn(c)) continue;
    const r = resolveTileSetup(c);
    byCond[c.id] = { condId: c.id, tag: c.finish_tag || "", errors: r.errors, chips: r.chips, regions: [], skus: {}, ms: 0 };
    if (r.setup) setups.set(c.id, r.setup);
  }
  const regions = [];
  const guard = (fn, id, condId) => {
    try { return fn(); } catch (e) { return { id, condId, error: { code: "solve_failed", message: String(e?.message || e).slice(0, 200) } }; }
  };
  for (const room of rooms) {
    const setup = setups.get(room.condId);
    if (!setup) continue;
    const res = guard(() => layFloor(room, setup, { budgetMs }), room.id, room.condId);
    res.condId = room.condId;
    regions.push(res);
  }
  const strips = wall ? wallStrips(wall, (cid) => setups.has(cid)) : [];
  for (const s of strips) {
    const res = guard(() => layStrip(s, setups.get(s.condId)), s.id, s.condId);
    res.condId = s.condId;
    if (!res.strip) res.strip = s;
    regions.push(res);
  }
  // ── pool per product, reuse per the condition's scope ──
  const products = {};
  for (const res of regions) {
    const agg = byCond[res.condId];
    if (!agg) continue;
    agg.regions.push(res.id);
    if (res.error) { agg.errors.push({ code: res.error.code, message: `${res.kind === "wall" ? res.strip?.wallName || "wall" : "room"} ${res.id}: ${res.error.message}` }); continue; }
    agg.ms += res.ms || 0;
    const cond = cById.get(res.condId), setup = setups.get(res.condId);
    for (const [skuId, cells] of cellsBySku(res)) {
      const sku = (setup.skus || []).find((s) => s.id === skuId) || primaryUsableSku(setup);
      const pk = productKeyOf(cond, sku);
      const p = (products[pk] ||= { key: pk, name: sku.name || cond.finish_tag, w_in: sku.w_in, h_in: sku.h_in, tileSf: (sku.w_in * sku.h_in) / 144,
        pattern: setup.pattern, scope: setup.reuse?.scope || "room", conds: new Set(), regions: [], counts: { full: 0, cut: 0, corner: 0 }, netSf: 0, jobCells: [] });
      p.conds.add(res.condId);
      const n = res.copies || 1;
      const cnt = tileCounts(cells);
      p.counts.full += cnt.full * n; p.counts.cut += cnt.cut * n; p.counts.corner += cnt.corner * n;
      const share = (res.classified.filter((c) => c.cls !== "out" && c.cls !== "hole").length || 1);
      const netShare = (res.netSf || 0) * (cells.length / share);
      p.netSf += netShare * n;
      const reuseOn = setup.reuse?.scope !== "none";
      const one = reuseOn ? reusePlan({ classified: cells, sku, pattern: setup.pattern, sliver_threshold_in: setup.reuse?.sliver_threshold_in, kerf_in: setup.reuse?.kerf_in })
        : { wholeTiles: cnt.safe, offcutsUsed: 0, scrapped: 0 };
      p.regions.push({ id: res.id, condId: res.condId, copies: n, safe: cnt.safe, whole: one.wholeTiles, reused: one.offcutsUsed, netSf: netShare, downgraded: one.downgraded });
      res.whole = (res.whole || 0) + one.wholeTiles;
      res.reused = (res.reused || 0) + (one.offcutsUsed || 0);
      if (setup.reuse?.scope === "job") for (let k = 0; k < n; k++) p.jobCells.push(...cells);
      const ac = (agg.skus[skuId] ||= { skuId, product: pk, full: 0, cut: 0, corner: 0, safe: 0, whole: 0, netSf: 0 });
      ac.full += cnt.full * n; ac.cut += cnt.cut * n; ac.corner += cnt.corner * n; ac.safe += cnt.safe * n; ac.whole += one.wholeTiles * n; ac.netSf += netShare * n;
    }
    if (res.band) {
      const sku = (setup.skus || []).find((s) => s.id === res.band.sku) || primaryUsableSku(setup);
      const ac = (agg.skus[sku.id] ||= { skuId: sku.id, product: productKeyOf(cond, sku), full: 0, cut: 0, corner: 0, safe: 0, whole: 0, netSf: 0 });
      ac.netSf += (res.band.netSf || 0) * (res.copies || 1);
      ac.band = (ac.band || 0) + res.band.tiles * (res.copies || 1); ac.whole += res.band.tiles * (res.copies || 1); ac.safe += res.band.tiles * (res.copies || 1);
    }
  }
  // JOB-scope reuse: one pool per product across every region (×N copies nested), apportioned back
  // to the regions by their straight-cut share (largest remainder — the containers rule)
  for (const p of Object.values(products)) {
    p.safe = p.counts.full + p.counts.cut + p.counts.corner;
    p.whole = p.regions.reduce((n, r) => n + r.whole * r.copies, 0);
    p.reused = p.regions.reduce((n, r) => n + r.reused * r.copies, 0);
    if (p.scope === "job" && p.jobCells.length) {
      const sku = { w_in: p.w_in, h_in: p.h_in };
      const plan = reusePlan({ classified: p.jobCells, sku, pattern: p.pattern });
      if (!plan.downgraded && plan.wholeTiles < p.whole) {
        const saved = p.whole - plan.wholeTiles;
        p.jobSaved = saved;
        p.whole = plan.wholeTiles; p.reused = plan.offcutsUsed;
      }
    }
    delete p.jobCells;
    p.conds = [...p.conds];
    p.orderSf = r2(p.whole * p.tileSf);
    p.netSf = r2(p.netSf);
    p.wastePct = p.netSf > 0 ? r4(p.orderSf / p.netSf - 1) : 0;
    p.safeWastePct = p.netSf > 0 ? r4((p.safe * p.tileSf) / p.netSf - 1) : 0;
    p.company = { pct: COMPANY_WASTE_PCT, sf: r2(p.netSf * (1 + COMPANY_WASTE_PCT)), pieces: Math.ceil((p.netSf * (1 + COMPANY_WASTE_PCT)) / p.tileSf) };
  }
  // per condition: its order = its regions' whole tiles (job-scope savings apportioned by share)
  for (const agg of Object.values(byCond)) {
    for (const ac of Object.values(agg.skus)) {
      const p = products[ac.product];
      if (p?.jobSaved) {
        if (!p.savingsByCond) {
          const demand = p.conds.map(cid => ({ cid, need: p.regions.filter(r => r.condId === cid).reduce((n, r) => n + r.whole * r.copies, 0) }));
          const total = demand.reduce((n, r) => n + r.need, 0);
          for (const r of demand) { r.share = p.jobSaved * r.need / total; r.saved = Math.floor(r.share); }
          const left = p.jobSaved - demand.reduce((n, r) => n + r.saved, 0);
          [...demand].sort((a,b) => (b.share - b.saved) - (a.share - a.saved)).slice(0,left).forEach(r => r.saved++);
          p.savingsByCond = Object.fromEntries(demand.map(r => [r.cid, r.saved]));
        }
        ac.whole = Math.max(0, ac.whole - (p.savingsByCond[agg.condId] || 0));
      }
      const sku = setups.get(agg.condId)?.skus?.find((s) => s.id === ac.skuId) || primaryUsableSku(setups.get(agg.condId) || {}) || { w_in: 12, h_in: 12 };
      ac.tileSf = (sku.w_in * sku.h_in) / 144;
      ac.orderSf = r2(ac.whole * ac.tileSf);
      ac.netSf = r2(ac.netSf);
      // two honest ratios: the ORDER vs the net (SF of tile per SF of wall/floor — what the estimate's
      // line and the company 8% both speak), and the CUT waste (the joints cover area no tile is bought
      // for, so tiles laid × their pitch is the floor they could cover: bought ÷ that − 1)
      ac.wastePct = ac.netSf > 0 ? r4(ac.orderSf / ac.netSf - 1) : 0;
      const j = Number(setups.get(agg.condId)?.joint?.width_in) || 0;
      ac.pitchSf = ((sku.w_in + j) * (sku.h_in + j)) / 144;
      ac.cutWastePct = ac.netSf > 0 ? r4((ac.whole * ac.pitchSf) / ac.netSf - 1) : 0;
    }
    const prim = setups.get(agg.condId) ? primaryUsableSku(setups.get(agg.condId)) : null;
    agg.primary = prim ? agg.skus[prim.id] || null : null;
    agg.ms = Math.round(agg.ms);
  }
  cornersBothWays(byCond, regions, setups, guard);
  const plans = tilePlans(byCond, cById, measuredByCond);
  const decisions = tileDecisions(byCond, cById, rooms, regions, shapeNorms);
  return { schema: TILE_JOB_SCHEMA, byCond, products, regions, plans, decisions, perf: { ms: Math.round(nowMs() - t0), regions: regions.length, memo: ORIGIN_MEMO.size } };
}

// ── corners both ways ("wrap the pattern around corners" vs "lay each wall on
// its own" is an OPTION, and the estimator sees what each costs). Only a strip with a fold differs,
// so each folded strip is laid again in the other mode; the condition's primary tile is re-counted
// with its own reuse rule (room scope — job-wide pooling is not re-run for the comparison, and the
// panel says so). agg.corners = { mode, overrides, folded, wrap:{pieces,orderSf,wastePct}, reset:{…} }.
function cornersBothWays(byCond, regions, setups, guard) {
  const primWhole = (r, setup, sku) => {
    const cells = cellsBySku(r).get(sku.id) || [];
    if (!cells.length) return 0;
    if (setup.reuse?.scope === "none") return tileCounts(cells).safe;
    return reusePlan({ classified: cells, sku, pattern: setup.pattern, sliver_threshold_in: setup.reuse?.sliver_threshold_in, kerf_in: setup.reuse?.kerf_in }).wholeTiles;
  };
  for (const agg of Object.values(byCond)) {
    const setup = setups.get(agg.condId), p = agg.primary;
    if (!setup || !p) continue;
    const sku = primaryUsableSku(setup);
    const walls = regions.filter((r) => r.condId === agg.condId && r.kind === "wall" && !r.error && r.strip?.kind === "field");
    const delta = { wrap: 0, reset: 0 };
    let folded = 0;
    for (const r of walls) {
      if (!r.strip.folds?.length) continue;
      folded++;
      const other = r.mode === "wrap" ? "reset" : "wrap";
      const alt = guard(() => layStrip(r.strip, setup, other), r.id, r.condId);
      if (alt.error) continue;
      delta[other] += (primWhole(alt, setup, sku) - primWhole(r, setup, sku)) * (r.copies || 1);
    }
    const mk = (m) => {
      const pieces = Math.max(0, p.whole + delta[m]);
      const orderSf = r2(pieces * p.tileSf);
      return { pieces, orderSf, wastePct: p.netSf > 0 ? r4(orderSf / p.netSf - 1) : 0 };
    };
    agg.corners = { mode: setup.wall_corner_mode === "reset" ? "reset" : "wrap", overrides: walls.filter((r) => r.strip.cornerMode).length,
      walls: walls.length, folded, jobPool: setup.reuse?.scope === "job", wrap: mk("wrap"), reset: mk("reset") };
  }
}

// ── the commit payload: one plan per opted-in condition ───────────────────────────────────────
// The backend trusts a plan only while the condition's tile_setup equals `setup` and its committed
// area equals `measured_sf` (the roll_plans rule) — anything else prices the net + the row's waste
// and SAYS so. `order_sf` / `order_pieces` are the field tile's whole tiles off the layout.
function tilePlans(byCond, cById, measuredByCond) {
  const out = [];
  for (const agg of Object.values(byCond)) {
    const c = cById.get(agg.condId);
    const p = agg.primary;
    out.push({
      cond_ids: [agg.condId], setup: c?.tile_setup || null,
      state: agg.errors.length ? "error" : p ? "figured" : "empty",
      note: agg.errors.map((e) => e.message).join("; "),
      // the SF the commit books for this condition (floor + wall shape areas × N): what the backend
      // checks the plan against before the finish line prices it
      measured_sf: r2(measuredByCond[agg.condId] || 0),
      net_sf: p ? p.netSf : 0, order_pieces: p ? p.whole : 0, order_sf: p ? p.orderSf : 0, safe_pieces: p ? p.safe : 0,
      pieces: p ? { full: p.full, cut: p.cut, corner: p.corner } : null,
      waste_pct: p ? p.wastePct : null, tile_sf: p ? r4(p.tileSf) : null,
      sku_orders: Object.values(agg.skus).map(s => ({ sku_id: s.skuId, name: (c?.tile_setup?.skus || []).find(k => k.id === s.skuId)?.name || s.skuId,
        order_sf: s.orderSf, pieces: s.whole, net_sf: s.netSf, counts:{full:s.full,cut:s.cut,corner:s.corner} })),
      others: Object.values(agg.skus).filter((s) => s !== p).map((s) => ({ sku: s.skuId, pieces: s.whole, order_sf: s.orderSf })),
    });
  }
  return out;
}
export const tilePlanPayload = (pl) => pl;

// ── Decisions (#357 raise_decision bodies): what the documents left open ───────────────────────
function tileDecisions(byCond, cById, rooms, regions, shapeNorms = {}) {
  const out = [];
  const citeFor = (condId) => {
    const r = rooms.find((x) => x.condId === condId && x.vertsNorm && x.sheet);
    if (r) {
      const xs = r.vertsNorm.map((v) => v[0]), ys = r.vertsNorm.map((v) => v[1]), pad = 0.02;
      return [{ sheet_id: r.sheet, shape_ids: [r.id], bbox_norm: [Math.max(0, Math.min(...xs) - pad), Math.max(0, Math.min(...ys) - pad), Math.min(1, Math.max(...xs) + pad), Math.min(1, Math.max(...ys) + pad)], ref: `canvas: ${r.name || r.id}` }];
    }
    const s = regions.find((x) => x.condId === condId && x.strip?.faces?.length);
    if (s) {
      const ids = [...new Set(s.strip.faces.map((f) => f.shape_id).filter(Boolean))];
      const vs = ids.flatMap((id) => shapeNorms[id] || []);
      const pad = 0.02;
      const box = vs.length ? [Math.max(0, Math.min(...vs.map((v) => v[0])) - pad), Math.max(0, Math.min(...vs.map((v) => v[1])) - pad),
        Math.min(1, Math.max(...vs.map((v) => v[0])) + pad), Math.min(1, Math.max(...vs.map((v) => v[1])) + pad)] : null;
      return [{ sheet_id: s.strip.sheet, ...(box ? { bbox_norm: box } : {}), ref: `canvas ${s.strip.wallName || "wall"}`, shape_ids: ids }];
    }
    return [];
  };
  const docCite = (src) => (src?.cite ? [{ ref: src.cite.ref || "finish schedule", text: String(src.cite.quote || "").slice(0, 200) }] : []);
  const jointBy = new Map(), patBy = new Map();
  for (const agg of Object.values(byCond)) {
    const c = cById.get(agg.condId), src = c?.tile_setup?.sources || {};
    if (src.joint?.status === "assumed") jointBy.set(agg.condId, c);
    if (src.pattern?.status === "assumed") patBy.set(agg.condId, c);
  }
  if (jointBy.size) {
    const conds = [...jointBy.keys()], tags = [...jointBy.values()].map((c) => c.finish_tag || c.id);
    out.push({ id: `tile-joint:${conds.join(",")}`, kind: "joint", conditions: conds, body: {
      title: tx("Grout joint width for {{tags2}} — the documents state none", { tags2: tags.join(", ") }),
      context: `No finish-schedule row, legend or 09 30 00 paragraph states a joint width for ${tags.join(", ")}. The tile layout, the grout bags and the cut sizes are figured at 1/8" (carried) until this is answered; a proposal clarification says so.`,
      options: [
        { key: "A", label: tx("1/8\" joint (carried)"), detail: tx("the common rectified-porcelain joint; the app's grout default"), citations: [] },
        { key: "B", label: "1/16\" joint", detail: tx("tight joint for rectified tile — ask the rep's TDS minimum"), citations: [] },
        { key: "C", label: "3/16\" joint", detail: tx("non-rectified or handmade tile"), citations: [] },
        { key: "D", label: tx("Ask the architect"), detail: tx("RFI: joint width and grout type"), citations: [] },
      ],
      citations: conds.flatMap((cid) => citeFor(cid)).slice(0, 4), recommended: "A", carried: "A", audience: "estimator", rank: 0, relates_to: { conditions: conds },
    } });
  }
  const fracBy = new Map([...patBy].filter(([, c]) => c.tile_setup?.sources?.pattern?.kind === "offset_fraction"));
  for (const k of fracBy.keys()) patBy.delete(k);
  if (fracBy.size) {
    const conds = [...fracBy.keys()], tags = [...fracBy.values()].map((c) => c.finish_tag || c.id);
    const big = [...fracBy.values()].some((c) => Math.max(...(c.tile_setup?.skus || []).map((s) => Math.max(s.w_in, s.h_in)), 0) > 18);
    out.push({ id: `tile-offset:${conds.join(",")}`, kind: "offset", conditions: conds, body: {
      title: tx("Offset fraction for {{tags2}} — the documents say \"offset\" but not how much", { tags2: tags.join(", ") }),
      context: `The finish schedule calls ${tags.join(", ")} an offset pattern without a fraction. Laid at a 1/2 offset (carried).${big ? " A tile with a side over 18\" is where ANSI A108.02 limits the offset (commonly 1/3 or less) because of warpage — check the manufacturer's TDS." : ""}`,
      options: [
        { key: "A", label: tx("1/2 offset (carried)"), detail: "", citations: [] },
        { key: "B", label: "1/3 offset", detail: big ? tx("the large-format limit — ANSI A108.02 / the tile's TDS") : "", citations: [] },
        { key: "C", label: tx("Ask the designer"), detail: "", citations: [] },
      ],
      citations: conds.flatMap((cid) => [...citeFor(cid), ...docCite(cById.get(cid)?.tile_setup?.sources?.pattern)]).slice(0, 4), recommended: "A", carried: "A", audience: "estimator", rank: 0, relates_to: { conditions: conds },
    } });
  }
  if (patBy.size) {
    const conds = [...patBy.keys()], tags = [...patBy.values()].map((c) => c.finish_tag || c.id);
    out.push({ id: `tile-pattern:${conds.join(",")}`, kind: "pattern", conditions: conds, body: {
      title: tx("Tile pattern for {{tags2}} — the documents state none", { tags2: tags.join(", ") }),
      context: `No schedule row, legend or elevation note names a pattern for ${tags.join(", ")}. Laid straight/stacked (carried); an offset or herringbone changes the cuts and the waste.`,
      options: [
        { key: "A", label: tx("Straight / stacked (carried)"), detail: "", citations: [] },
        { key: "B", label: tx("Offset 1/3"), detail: tx("large format (a side ≥ 18\"): ANSI A108.02 limits the offset — check the spec"), citations: [] },
        { key: "C", label: tx("Offset 1/2 (running bond)"), detail: "", citations: [] },
        { key: "D", label: tx("Ask the designer"), detail: "", citations: [] },
      ],
      citations: conds.flatMap((cid) => [...citeFor(cid), ...docCite(cById.get(cid)?.tile_setup?.sources?.size)]).slice(0, 4), recommended: "A", carried: "A", audience: "estimator", rank: 0, relates_to: { conditions: conds },
    } });
  }
  return out;
}

// ── laid pieces for the 3D view (feat/3d-view) and any other renderer ─────────────────────────
/** One entry per laid floor region or wall strip, installed faces only (the joint is the gap):
 *   floor: { kind:"floor", id, condition_id, sheet_id, frame:"plan_ft", copies, ring_ft, holes_ft,
 *            pieces:[{cx,cy,w,h,rot,cls,sku,cut_in?}] }  — clip each piece to ring_ft minus holes
 *   wall:  { kind:"wall", id, wall_id, condition_id, sheet_id, frame:"wall_ft", copies, length_ft,
 *            height_ft, bottom, faces:[{id,u0,u1,plan:{a,b}}], holes_ft, folds,
 *            pieces:[{cx,cy,w,h,rot,cls,sku,parts}] }  — cx = u along the wall from the strip start,
 *            cy = v up from the band's bottom line (floor, or the tub rim); a face maps u∈[u0,u1]
 *            onto its plan segment a→b. cx/cy/w/h/rot are the WHOLE tile at its laid rotation (a
 *            herringbone plank stays at 45°); parts:[{poly,holes?}] is that tile cut to the strip —
 *            [0,L]×[0,H] minus its openings and niche mouths (lib/pieceClip.js, the cut the 2D and
 *            3D elevations draw). A piece with nothing left inside the strip is not listed. */
export function laidPieces(job, rooms = []) {
  const byId = new Map(rooms.map((r) => [r.id, r]));
  return (job?.regions || []).filter((r) => !r.error).map((r) => {
    if (r.kind === "floor") {
      const room = byId.get(r.id) || {};
      return { kind: "floor", id: r.id, condition_id: r.condId, sheet_id: room.sheet || r.sheet, frame: "plan_ft", copies: r.copies, ring_ft: room.ring || null, holes_ft: room.holes || [], pieces: r.pieces };
    }
    const s = r.strip;
    const L = s.L, H = s.H;
    // (this used to square each piece into the upright box around it, clipped to the strip — a 45°
    // herringbone plank came out as an overlapping axis-aligned box that ignored the openings)
    const region = clipRegion([[0, 0], [L, 0], [L, H], [0, H]], s.holes.map((h) => h.r));
    const rr = (ring) => ring.map(([u, v]) => [r4(u), r4(v)]);
    const pieces = r.pieces.map((p) => {
      const poly = piecePolygon(p);
      const parts = poly ? clipPiece(poly, region) : [];
      if (!parts.length) return null;
      return { cx: r4(p.cx), cy: r4(p.cy), w: r4(p.w), h: r4(p.h), rot: p.rot || 0, cls: p.cls, sku: p.sku,
        parts: parts.map((q) => (q.holes ? { poly: rr(q.poly), holes: q.holes.map(rr) } : { poly: rr(q.poly) })) };
    }).filter(Boolean);
    return { kind: "wall", id: r.id, wall_id: s.wallId, condition_id: r.condId, sheet_id: s.sheet, frame: "wall_ft", copies: r.copies, part: s.kind === "return" ? s.label : "field",
      length_ft: L, height_ft: H, bottom: s.bottom, u0_ft: s.U0 ?? null, faces: s.faces || [], holes_ft: s.holes.map((h) => h.r), folds: s.folds, pieces };
  });
}

// ── inputs off the canvas document (the canvas memo, the worker and the replay script share) ──
/** Floor regions of opted-in conditions, in plan feet. sheetGeo: { [sheet_id]: { upp, w, h } }.
 *  A free deduct of the same condition inside a region is its hole (the rollPlan rule). */
export function tileRoomsFromShapes(shapes, conditions, sheetGeo) {
  const on = new Map((conditions || []).filter(isLayoutOn).map((c) => [c.id, c]));
  if (!on.size) return { rooms: [], waiting: [] };
  const inRing = (r, [px, py]) => {
    let c = false;
    for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
      const [ax, ay] = r[i], [bx, by] = r[j];
      if ((ay > py) !== (by > py) && px < ((bx - ax) * (py - ay)) / (by - ay) + ax) c = !c;
    }
    return c;
  };
  const deducts = (shapes || []).filter((s) => s.measure_role === "deduct" && !s.cuts_shape_id && (s.verts_norm || []).length >= 3 && on.has(s.condition_id));
  const rooms = [], waiting = new Set(), claimed = new Set();
  for (const s of shapes || []) {
    if ((s.measure_role || "floor_area") !== "floor_area") continue;
    const c = on.get(s.condition_id);
    if (!c) continue;
    const g = sheetGeo?.[s.sheet_id];
    if (!g || !(g.upp > 0) || !(g.w > 0)) { waiting.add(s.sheet_id); continue; }
    const toFt = (v) => v.map(([x, y]) => [x * g.w * g.upp, y * g.h * g.upp]);
    const ring = toFt(s.verts_norm || []);
    if (ring.length < 3) continue;
    const holes = (s.verts_norm_holes || []).map(toFt);
    let deductSf = 0;
    for (const d of deducts) {
      if (claimed.has(d.id) || d.condition_id !== s.condition_id || d.sheet_id !== s.sheet_id) continue;
      const cen = [d.verts_norm.reduce((n, p) => n + p[0], 0) / d.verts_norm.length, d.verts_norm.reduce((n, p) => n + p[1], 0) / d.verts_norm.length];
      if (!inRing(s.verts_norm, cen)) continue;
      claimed.add(d.id); holes.push(toFt(d.verts_norm)); deductSf += Number(d.computed?.area_sf) || 0;
    }
    rooms.push({ id: s.id, condId: c.id, sheet: s.sheet_id, name: s.label || "", ring, holes, copies: Math.max(1, Math.round(Number(c.multiplier) || 1)),
      areaSf: Math.max(0, (Number(s.computed?.area_sf) || 0) - deductSf), tile_layout: s.tile_layout || null, vertsNorm: s.verts_norm });
  }
  return { rooms, waiting: [...waiting] };
}

/** The SF the commit books per opted-in condition: floor areas less deducts, plus wall runs, × N. */
export function measuredSfByCond(shapes, conditions) {
  const on = new Map((conditions || []).filter(isLayoutOn).map((c) => [c.id, c]));
  const out = {};
  for (const s of shapes || []) {
    const c = on.get(s.condition_id);
    if (!c) continue;
    const role = s.measure_role || "floor_area", a = Number(s.computed?.area_sf) || 0;
    const n = Math.max(1, Math.round(Number(c.multiplier) || 1));
    if (role === "floor_area" || role === "surface_area") out[c.id] = (out[c.id] || 0) + a * n;
    else if (role === "deduct") out[c.id] = (out[c.id] || 0) - a * n;
  }
  return out;
}

/** A stable signature of everything a job reads — the canvas re-posts to the worker only when it
 *  moves (pan, zoom, selection and unrelated conditions never re-figure). */
export function tileJobSig({ conditions, rooms, wall }) {
  const on = (conditions || []).filter(isLayoutOn).map((c) => [c.id, c.tile_setup, c.multiplier || 1, (c.buildup || []).filter((r) => r.role === "finish").map((r) => [r.item, r.unit, r.coverage, r.product_key])]);
  if (!on.length) return "";
  const ids = new Set(on.map((x) => x[0]));
  const rs = (rooms || []).map((r) => [r.id, r.condId, r.ring.map(([x, y]) => [r4(x), r4(y)]), (r.holes || []).length, r.copies, r.tile_layout || null]);
  const ws = (wall?.walls || []).map((w) => [w.id, (w.faces || []).filter((f) => ids.has(f.condition_id)).map((f) => [f.id, f.condition_id, f.u0_ft, f.u1_ft, f.height_ft, f.bottom, f.copies, f.openings, f.niches, f.benches, f.tile_corners || null]), (w.joints || []).map((j) => [j.u_ft, j.kind]), w.curbs]);
  return JSON.stringify([on, rs, ws]);
}

// ── the 3D view's contract (feat/3d-view lib/scene3dTile.js: spline.tile_layout.v1) ────────────
// floors: { [shapeId]: { joint_in, grout_color?, pieces } } — plan feet in the sheet frame (x right,
//         y down, verts_norm × page px × units_per_px), the frame the rooms were laid in.
// faces:  { [faceId]:  { joint_in, grout_color?, pieces } } — the wall model's face id; s = feet from
//         the face's start, v = feet up from its bottom (floor / tub rim / counter).
// A piece is the TILE (nominal w × h — the grout is the gap the view paints behind), WHOLE and at its
// laid rotation: { cx, cy, w, h, rot?, cls, sku, color? }. A wall face lists every piece that reaches
// into it (a plank across a fold is on both faces); a floor lists the room's pieces. The view cuts
// each to its surface (scene3dTile.js clipPiece: the room ring minus holes / the face minus its
// openings), the same edge the canvas's clip path draws. Returns null when nothing is laid.
export const TILE_LAYOUT_3D_SCHEMA = "spline.tile_layout.v1";
export function tileLayout3d(job, conditions = []) {
  if (!job?.regions?.length) return null;
  const cById = new Map((conditions || []).map((c) => [c.id, c]));
  const meta = (condId) => {
    const c = cById.get(condId), ts = c?.tile_setup;
    const gc = c?.tile_spec?.grout_color?.value;
    return { joint_in: Number(ts?.joint?.width_in) || DEFAULT_JOINT_IN, ...(gc ? { grout_color: gc } : {}) };
  };
  const out = { schema: TILE_LAYOUT_3D_SCHEMA, floors: {}, faces: {} };
  for (const r of job.regions) {
    if (r.error || !r.pieces) continue;
    if (r.kind === "floor") {
      out.floors[r.id] = { ...meta(r.condId), pieces: r.pieces.map((p) => ({ cx: p.cx, cy: p.cy, w: p.nw ?? p.w, h: p.nh ?? p.h, ...(p.rot ? { rot: p.rot } : {}), cls: p.cls, sku: p.sku })) };
      continue;
    }
    const st = r.strip;
    if (!st || st.kind !== "field") continue;
    for (const f of st.faces || []) {
      // every piece that reaches into this face, WHOLE and still rotated, in the face's own s: the
      // view cuts it to the face (and its openings). The old axis-aligned box — the piece's w/h
      // swapped when it stood near 90° and clipped to [u0,u1] — drew a 45° (diagonal, a turned
      // herringbone) plank as the upright box around it: overlapping squares, a broken lattice.
      const pieces = [];
      for (const p of r.pieces) {
        const w = p.nw ?? p.w, h = p.nh ?? p.h, rot = p.rot || 0;
        const c = Math.abs(Math.cos(rot)), s = Math.abs(Math.sin(rot));
        const hx = (w * c + h * s) / 2, hy = (w * s + h * c) / 2;
        if (p.cx + hx <= f.u0 + 1e-4 || p.cx - hx >= f.u1 - 1e-4 || p.cy + hy <= 1e-4 || p.cy - hy >= st.H - 1e-4) continue;
        pieces.push({ cx: r4(p.cx - f.u0), cy: r4(p.cy), w: r4(w), h: r4(h), ...(rot ? { rot } : {}), cls: p.cls, sku: p.sku });
      }
      (out.faces[f.id] ||= { ...meta(r.condId), pieces: [] }).pieces.push(...pieces);
    }
  }
  return out;
}
