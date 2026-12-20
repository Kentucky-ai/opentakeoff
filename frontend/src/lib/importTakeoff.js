// Import an OpenTakeoff takeoff export ("opentakeoff.takeoff_canvas.v1") into
// a Premium project — the cross-app half of the agent handoff. A field agent
// (or anyone) runs the free OpenTakeoff MCP against the same plan PDF, exports
// the takeoff JSON, and this lands it on the Premium canvas as PENCIL: every
// imported shape arrives origin.reviewed:false, so it rides the exact review
// flow binder and MCP proposals already share (dashed → Accept → ink, with
// corrections banked). Nothing here writes state — the canvas resolves the
// plan (mintCondition for new tags, dispatchShape add) so condition minting
// stays on the one shared path CLAUDE.md mandates.
//
// Ground rules, mirrored from the OT-side importer where they apply:
//   • the ESTIMATOR'S project wins — imported conditions join existing ones by
//     tag identity (normTag, never ==), and nothing existing is touched;
//   • re-import is idempotent — the export's shape ids are preserved, so a
//     shape already landed (pencil or accepted ink) is skipped, never duped;
//   • quantities are recomputed HERE, against this project's own dims and
//     scale — the file's computed numbers are some other session's scale and
//     are deliberately ignored.
// Premium-specific bound: shapes land only on sheets that are OPEN and SCALED
// (quantities are stored at draw time, so a sheet we can't measure against
// would bank zeros into totals). Everything else is skipped with a count the
// banner reports — open the sheet and import the same file again to land the
// rest; idempotency makes the second pass additive.

import { normTag } from "./tags.js";
import { ringArea } from "./oneclick.js";
import { closedMetrics, openLen } from "./geometry.js";
import { flattenCurve } from "./curve.js";

const OT_SCHEMA = "opentakeoff.takeoff_canvas.v1";
// v1 exports carry exactly these roles; anything else (a future schema rev) is
// counted, not guessed at.
const ROLES = new Set(["floor_area", "deduct", "linear"]);

// A plan file (a PDF, a zip, a drawing, a picture) picked for Import takeoff is plans, not a takeoff export: it goes to the
// plans upload, whose refusal reads "This file isn't a readable PDF" for a text file renamed .pdf (live test 80), never
// "that file is not valid JSON".
const PLANS_FILE = /\.(pdf|zip|dxf|dwg|png|jpe?g|tiff?)$/i;
export const isPlansFile = (file) => PLANS_FILE.test(String(file?.name || ""));

/** Parse + gate an import file's text. Throws banner-ready copy — "Couldn't…"
 * is the commit-message danger convention, so the failure sticks on screen. */
export function parseTakeoffImport(text) {
  let doc;
  try {
    doc = JSON.parse(text);
  } catch {
    throw new Error("Couldn't import takeoff: that file is not valid JSON.");
  }
  if (!doc || typeof doc !== "object" || Array.isArray(doc) || doc.schema !== OT_SCHEMA) {
    throw new Error(`Couldn't import takeoff: not an OpenTakeoff export (expected schema "${OT_SCHEMA}").`);
  }
  return doc;
}

const arr = (v) => (Array.isArray(v) ? v : []);
const validVerts = (verts, min) =>
  Array.isArray(verts) && verts.length >= min && verts.every((v) =>
    Array.isArray(v) && v.length === 2 && v.every((c) => typeof c === "number" && c >= 0 && c <= 1));

/**
 * Turn a parsed OT doc into an executable plan against the current canvas.
 * Pure: state in via ctx, plan out; the canvas mints and dispatches.
 *
 * @param {object} doc  a doc parseTakeoffImport accepted
 * @param {{
 *   conditions: Array<{id: string, finish_tag: string, thickness_in?: number|string}>,
 *   panelFor: (sheetId: string) => ({ w: number, h: number, upp: number|null } | null),
 *   existingShapeIds: Set<string>,
 * }} ctx
 * @returns {{
 *   mintTags: string[],
 *   shapes: Array<{id: string, sheet_id: string, tag: string, measure_role: string,
 *     verts_norm: number[][], curved?: boolean, label?: string, source_method?: string,
 *     source_actor?: string}>,
 *   note: {matched: number, minted: number, skipped_existing: number,
 *     skipped_closed: string[], skipped_unscaled: string[], skipped_invalid: number},
 * }}
 */
export function planTakeoffImport(doc, ctx) {
  const byTag = new Map(ctx.conditions.map((c) => [normTag(c.finish_tag), c]));
  const otConds = new Map(arr(doc.conditions).filter((c) => c && typeof c === "object" && c.id).map((c) => [c.id, c]));

  const mintTags = [];
  const mintSeen = new Set();
  const shapes = [];
  let matchedConds = new Set(), skippedExisting = 0, skippedInvalid = 0;
  const skippedClosed = new Set(), skippedUnscaled = new Set();

  for (const s of arr(doc.shapes)) {
    if (!s || typeof s !== "object" || typeof s.id !== "string" || typeof s.sheet_id !== "string") { skippedInvalid++; continue; }
    if (ctx.existingShapeIds.has(s.id)) { skippedExisting++; continue; }
    const role = s.measure_role || "floor_area";
    const cond = otConds.get(s.condition_id);
    const tag = String(cond?.finish_tag || "").trim();
    if (!ROLES.has(role) || !tag || !validVerts(s.verts_norm, role === "linear" ? 2 : 3)) { skippedInvalid++; continue; }
    const panel = ctx.panelFor(s.sheet_id);
    if (!panel) { skippedClosed.add(s.sheet_id); continue; }
    if (!panel.upp) { skippedUnscaled.add(s.sheet_id); continue; }
    const k = normTag(tag);
    if (byTag.has(k)) matchedConds.add(k);
    else if (!mintSeen.has(k)) { mintSeen.add(k); mintTags.push(tag); }
    shapes.push({
      id: s.id, sheet_id: s.sheet_id, tag, measure_role: role,
      verts_norm: s.verts_norm.map((v) => [v[0], v[1]]),
      ...(role === "linear" && s.curved ? { curved: true } : {}),
      ...(typeof s.label === "string" && s.label ? { label: s.label } : {}),
      ...(s.origin?.method ? { source_method: String(s.origin.method) } : {}),
      ...(s.origin?.actor ? { source_actor: String(s.origin.actor) } : {}),
    });
  }
  return {
    mintTags, shapes,
    note: {
      matched: matchedConds.size, minted: mintTags.length,
      skipped_existing: skippedExisting,
      skipped_closed: [...skippedClosed], skipped_unscaled: [...skippedUnscaled],
      skipped_invalid: skippedInvalid,
    },
  };
}

/** Recompute a planned shape's stored quantities against THIS project's panel
 * dims + scale — commitPoly/commitLinear math, one place. `thicknessIn` is the
 * resolved condition's border thickness (LF × T/12 SF), 0 for fresh mints. */
export function computeImported(shape, panel, thicknessIn = 0) {
  const pts = shape.verts_norm.map(([nx, ny]) => [nx * panel.w, ny * panel.h]);
  if (shape.measure_role === "linear") {
    const LF = openLen(shape.curved ? flattenCurve(pts) : pts) * panel.upp;
    const tIn = Number(thicknessIn) || 0;
    return { perimeter_lf: +LF.toFixed(2), area_sf: tIn > 0 ? +((LF * tIn) / 12).toFixed(2) : 0 };
  }
  return {
    area_sf: +(ringArea(pts) * panel.upp * panel.upp).toFixed(2),
    perimeter_lf: +(closedMetrics(pts).perim * panel.upp).toFixed(2),
  };
}
