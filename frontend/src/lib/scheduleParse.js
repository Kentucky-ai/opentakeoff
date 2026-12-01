// Finish/material-schedule → conditions importer (the "Import from schedule"
// marquee feature). PURE and pdfjs-free on purpose: it takes already-positioned
// text tokens and returns normalized rows, so the SAME parser serves both paths —
//   • vector plans: tokens come from the page text layer (sheets.extractRegionText)
//   • scanned plans: tokens come from the gated backend schedule reader, which
//     returns ScheduleRow[] directly (lib/scheduleScan normalizes them).
// The dialog approves rows; rowToSeed() maps an approved row to a condition seed
// the canvas instantiates. Kept here (not in the canvas) so the column math is
// testable — the sheets.js / oneclick.js precedent.
//
// Token: { str, x, y, h }. Category: "floor"|"base"|"wall"|"transition"|"ceiling"|"other".
// ScheduleRow: {
//   finish_tag,     // CODE cell, e.g. "CPT-1"
//   section,        // raw section header it fell under, e.g. "FLOORING"
//   category,       // section → category; drives default color + the checkbox
//   description,    // MATERIAL/PRODUCT cell
//   manufacturer,   // MANUFACTURER cell
//   style,          // STYLE cell
//   spec_color,     // COLOR cell (the spec'd color, e.g. "1408 HIGH ROLLER")
//   size,           // SIZE cell
//   suggested,      // default-checked in the dialog (ceiling/other start off)
// }
import { inferFlooringType } from "./buildup.js";

// Section header text → category. A flooring tool cares about floor/base/wall
// (+ transitions); ceilings and millwork are parsed but start UNCHECKED so the
// estimator never has to hunt them down — they can still opt one in per-row.
const SECTION_CATEGORY = {
  FLOORING: "floor", FLOOR: "floor",
  BASE: "base", BASES: "base", WALLBASE: "base",
  WALLS: "wall", WALL: "wall",
  MISC: "transition", TRANSITIONS: "transition", TRANSITION: "transition", TRIM: "transition",
  MILLWORK: "other",
  CEILINGS: "ceiling", CEILING: "ceiling",
};
const SUGGESTED = {
  floor: true, base: true, wall: true, transition: true, ceiling: false, other: false,
};

// The seven schedule columns, in order. We anchor bands off whichever header
// tokens we find (empty cells emit no token, so anchoring to the header — not to
// the nearest data word — is what keeps blank cells from stealing a neighbour).
const COLUMNS = ["CODE", "MATERIAL", "MANUFACTURER", "STYLE", "COLOR", "SIZE", "REMARKS"];

// A finish code: 1–4 caps, optional "-" + alphanumerics (CPT-1, PT-2, RB-1,
// ACT-1, PLAM-2, RES-W), or a lone letter (C = concrete sealer). Section words
// are caps too, so the caller checks those first.
const CODE_RE = /^[A-Z]{1,4}(-[A-Z0-9]{1,4})?$/;

const norm = (s) => (s || "").trim().toUpperCase();
const sectionKey = (s) => norm(s).replace(/[^A-Z]/g, "");
const categorySection = (s) => sectionKey(s).replace(/(?:FINISH)?SCHEDULE$/, "").replace(/^INTERIOR/, "");
const headerColumn = (s) => {
  const key = sectionKey(s);
  if (["CODE", "TAG", "MARK", "FINISHCODE", "FINISHTAG"].includes(key)) return "CODE";
  if (["MATERIAL", "PRODUCT", "PRODUCTDESCRIPTION", "DESCRIPTION"].includes(key)) return "MATERIAL";
  return COLUMNS.find(c => key === c || key.startsWith(c.slice(0, 5))) || null;
};

// Cluster tokens into visual rows by y, then order each row left→right. A row's
// y is the running average so a tall cell doesn't split. tolFrac scales the gap
// test to the text height so it works at any raster/zoom.
function clusterRows(tokens) {
  const toks = [...tokens].filter((t) => t.str && t.str.trim()).sort((a, b) => a.y - b.y || a.x - b.x);
  const rows = [];
  let cur = [];
  let cy = 0;
  for (const t of toks) {
    const tol = Math.max(t.h * 0.6, 4);
    if (cur.length && Math.abs(t.y - cy) > tol) { rows.push(cur); cur = []; }
    cur.push(t);
    cy = cur.reduce((s, w) => s + w.y, 0) / cur.length;
  }
  if (cur.length) rows.push(cur);
  return rows.map((r) => r.sort((a, b) => a.x - b.x));
}

const cx = (t) => t.x + 0; // x is the left edge; header cells left-align, so left edge anchors best

// Find the header row and return its column anchors (x of each found header
// token, sorted). Requires CODE plus one of MANUFACTURER/COLOR so we don't
// mistake a data row for the header.
function findAnchors(rows) {
  for (const r of rows) {
    const ups = r.map((t) => headerColumn(t.str));
    const hasCode = ups.includes("CODE");
    const hasAnchor = ups.includes("MANUFACTURER") || ups.includes("COLOR");
    if (!hasCode || !hasAnchor) continue;
    const anchors = [];
    for (const t of r) {
      const col = headerColumn(t.str);
      if (col) anchors.push({ col, x: cx(t) });
    }
    // de-dupe (a wrapped header can repeat) keeping the leftmost, need ≥3 to band
    const seen = new Set();
    const uniq = anchors.filter((a) => (seen.has(a.col) ? false : (seen.add(a.col), true))).sort((a, b) => a.x - b.x);
    if (uniq.length >= 3) return uniq;
  }
  return null;
}

// Which column a token's x falls in: nearest-anchor with fixed midpoint bounds.
function columnFor(x, anchors) {
  let best = anchors[0];
  for (const a of anchors) if (Math.abs(a.x - x) < Math.abs(best.x - x)) best = a;
  return best.col;
}

/**
 * Parse positioned tokens (already cropped to the marquee region) into rows.
 * Returns [] when no header/section structure is found — the caller shows
 * "no schedule detected here" rather than inventing rows.
 */
export function parseSchedule(tokens) {
  const rows = clusterRows(tokens);
  const anchors = findAnchors(rows);
  if (!anchors) return [];

  let section = null;
  const out = [];
  for (const r of rows) {
    const first = r[0];
    const joined = r.map((t) => t.str).join(" ").trim();
    const key = categorySection(joined);
    // a lone-ish section header row
    if (SECTION_CATEGORY[key] && joined.length < 40) { section = key; continue; }
    // Wrapped descriptions remain attached to their code, using the same
    // header bands. Header repetitions and non-table notes never become items.
    if (r.some(t => headerColumn(t.str) === "CODE") && r.some(t => headerColumn(t.str) === "MANUFACTURER")) continue;
    // data rows need a section and a code-shaped first cell
    const codeTok = norm(first.str).replace(/[^A-Z0-9-]/g, "");
    if (!section) continue;
    if (!CODE_RE.test(codeTok) || columnFor(cx(first), anchors) !== "CODE") {
      const previous = out.at(-1);
      if (previous && previous.section === section && columnFor(cx(first), anchors) !== "CODE") {
        const fields = { MATERIAL: "description", MANUFACTURER: "manufacturer", STYLE: "style", COLOR: "spec_color", SIZE: "size" };
        for (const t of r) {
          const field = fields[columnFor(cx(t), anchors)];
          if (field) previous[field] = [previous[field], t.str.trim()].filter(Boolean).join(" ");
        }
      }
      continue;
    }

    const cells = { CODE: [], MATERIAL: [], MANUFACTURER: [], STYLE: [], COLOR: [], SIZE: [], REMARKS: [] };
    for (const t of r) cells[columnFor(cx(t), anchors)].push(t.str.trim());
    const category = SECTION_CATEGORY[section] ?? "other";
    out.push({
      finish_tag: codeTok,
      section,
      category,
      description: cells.MATERIAL.join(" ").trim(),
      manufacturer: cells.MANUFACTURER.join(" ").trim(),
      style: cells.STYLE.join(" ").trim(),
      spec_color: cells.COLOR.join(" ").trim(),
      size: cells.SIZE.join(" ").trim(),
      suggested: SUGGESTED[category],
    });
  }
  return out;
}

// Default line/fill palette when the canvas doesn't pass its own — mirrors the
// canvas PALETTE order; the estimator can recolor after.
const FALLBACK_PALETTE = ["#c96442", "#2f7d54", "#2563eb", "#9333ea", "#b8860b", "#0d9488", "#be185d", "#1f2937", "#dc2626", "#0891b2"];
// Category → default hatch so an imported floor reads like a floor and a base
// like a base without the estimator touching the appearance editor. Hatch ids
// are the app's HATCHES vocabulary (TakeoffCanvas).
const CAT_HATCH = { floor: "solid", base: "horiz", wall: "grid", transition: "vert", ceiling: "solid", other: "solid" };

// Keep the explicit schedule category and description when adopting a finish.
// In particular, a base must not fall back to an area-based unknown finish.
// Ceiling/other rows remain unclassified; a tile ceiling is not floor tile.
export function scheduleFlooringType(row) {
  if (row.category === "base") return "base";
  if (row.category === "transition") return "transition";
  if (row.category !== "floor" && row.category !== "wall") return "unknown";
  return inferFlooringType(row.description) || inferFlooringType(row.finish_tag) || "unknown";
}

/**
 * Map an approved row to a condition seed (no ids — the canvas mints
 * those, mirroring its addCondition shape). Deliberately NO waste and NO
 * materials fabrication: waste lives in build-up-row fractions the
 * estimator sets, never a guessed default. The product spec (mfr/style/color/
 * size/description) rides an additive `spec` object — inert to pricing/commit,
 * complementing the crossrefByTag schedule panel.
 */
export function rowToSeed(row, index, palette = FALLBACK_PALETTE) {
  const color = palette[index % palette.length] || FALLBACK_PALETTE[0];
  return {
    finish_tag: row.finish_tag,
    color,
    hatch: CAT_HATCH[row.category],
    flooring_type: scheduleFlooringType(row),
    substrate: "",
    spec: { manufacturer: row.manufacturer, style: row.style, color: row.spec_color, size: row.size, description: row.description },
    category: row.category,
  };
}
