// Ported to OpenTakeoff Premium from Kevin Murphy's OpenTakeoff tile engine — knmurphy/opentakeoff
// feat/tile-patterning @db6faf4, web/src/lib/tileQA.ts (Apache-2.0; see NOTICE). Transpiled
// TypeScript → JavaScript with every comment kept; Premium changes are marked "Premium:".
// web/src/lib/tileQA.ts
//
// Multi-room batch QA aggregator (design §2.I, M5 Task 4): a 40-room job
// isn't audited one zoom at a time, so this walks every tiled floor shape
// once and returns a flat warning list the canvas/panel can render and
// click-to-focus into. Pure — no React/DOM. Mirrors computeTileTakeoff's
// own floor-shape filter (tileTakeoff.js) so a shape either both figures
// AND gets QA'd, or neither — but where computeTileTakeoff silently skips
// an unscaled sheet (no feet to figure with), this surfaces it as a
// warning instead: an unscaled room is exactly the kind of thing a batch
// audit exists to catch.
import { hasTileSetup } from "./tileSetup.js";
import { solveTileLayout } from "./tileSolve.js";
import { layoutWarning } from "./tilePatterns/index.js";
import { effectiveTileSetup } from "./tileGeometry/optimize.js";
import { fieldRingForBand } from "./tileEdges/band.js";
import { tx } from "../../../i18n/index.js";
// Average of a room's normalized vertices — a simple, deterministic focus
// target for a room-level (not per-cell) warning like `band_skipped`.
function centroidNorm(verts) {
    let sx = 0, sy = 0;
    for (const [nx, ny] of verts) {
        sx += nx;
        sy += ny;
    }
    return [sx / verts.length, sy / verts.length];
}
// tileWarnings(conditions, shapes, dimsFor, uppFor) → Warning[]
//
// dimsFor(sheetId) → sheet bitmap px dims | null, uppFor(sheetId) →
// feet-per-px | null — same contract as computeTileTakeoff. Only
// floor_area shapes on a condition carrying a usable tile_setup
// participate (hasTileSetup — the opt-in). Read byCond from
// computeTileTakeoff if you need condition totals; this walks classified
// cells per shape directly, which sidesteps the byShape.order/grout
// over-order footgun entirely (no purchase figures are read here).
export function tileWarnings(conditions, shapes, dimsFor, uppFor, layoutFor) {
    const warnings = [];
    const tileConds = (conditions || []).filter(hasTileSetup);
    if (!tileConds.length)
        return warnings;
    const condById = new Map(tileConds.map((c) => [c.id, c]));
    for (const s of shapes || []) {
        const isWall = s.measure_role === "surface_area";
        if (s.measure_role !== "floor_area" && !isWall)
            continue;
        const cond = condById.get(s.condition_id || "");
        if (!cond || !cond.tile_setup)
            continue;
        // A wall is an open run (2+ verts is a real straight wall); a floor
        // still needs 3 to bound any area at all — mirrors computeTileTakeoff's
        // own admission gate (tileTakeoff.js).
        if (!Array.isArray(s.verts_norm) || s.verts_norm.length < (isWall ? 2 : 3))
            continue;
        const finish_tag = cond.finish_tag || "";
        const sheet_id = s.sheet_id || "";
        const dims = dimsFor(s.sheet_id);
        const upp = uppFor(s.sheet_id);
        if (!dims || !(dims.w > 0) || !(dims.h > 0) || !(upp && upp > 0)) {
            warnings.push({
                condition_id: cond.id,
                shape_id: s.id,
                finish_tag,
                sheet_id,
                kind: "unscaled",
                detail: sheet_id
                    ? tx("Sheet \"{{sheet_id}}\" is unscaled; set its scale before this room's tile layout can be checked.", { sheet_id })
                    : tx("This room's sheet is unscaled; set its scale before the tile layout can be checked."),
            });
            continue;
        }
        const tile_setup = cond.tile_setup;
        const setupWarning = layoutWarning(tile_setup);
        if (setupWarning) {
            warnings.push({
                condition_id: cond.id,
                shape_id: s.id,
                finish_tag,
                sheet_id,
                kind: "layout",
                detail: setupWarning,
            });
        }
        if (s.stitch_crossing) {
            warnings.push({
                condition_id: cond.id,
                shape_id: s.id,
                finish_tag,
                sheet_id,
                kind: "seam_crossing",
                detail: tx("This room's tile layout crosses a sheet seam — stitching across sheets needs a human seam decision."),
            });
        }
        // Slice A: a wall's cells live in a strip-local elevation frame
        // (summarizeWallShape's unwrapped L×H run, tileTakeoff.js), not the
        // closed floor ring the rules below solve against — band/solve/
        // per-cell checks all assume a floor ring, so a wall stops here with
        // whatever generic warnings above (unscaled/layout/seam_crossing)
        // already applied. Elevation-specific QA is Slice B; this deliberately
        // admits and audits what's generically true rather than a floor-only
        // `continue` that drops the wall from the report entirely.
        if (isWall)
            continue;
        const ring_ft = s.verts_norm.map(([nx, ny]) => [nx * dims.w * upp, ny * dims.h * upp]);
        const holes_ft = (s.verts_norm_holes || []).map((hole) => hole.map(([nx, ny]) => [nx * dims.w * upp, ny * dims.h * upp]));
        // The SAME shared helper summarizeShape (tileTakeoff.js) calls — the
        // single source of the usable-band decision (band.ts) — so a configured
        // band whose geometry collapses (room too small) or whose width_ft is
        // not positive figures no field re-scope there and pushes a warning
        // that never leaves the condition card; surface both here too, so a
        // batch audit catches them without opening every room's panel. Passing
        // `fieldRing_ft` (not the raw `ring_ft`) into effectiveTileSetup and
        // solveTileLayout below is the FIX for the P1 finding: the audited grid
        // must be the SAME ring computeTileTakeoff's summarizeShape solves
        // against, or a banded room is audited on phantom band-annulus cells
        // the takeoff never orders.
        const bandCfg = s.tile_layout?.band;
        const { fieldRing_ft, rings, band, invalidWidth } = fieldRingForBand({ ring_ft, holes_ft, band: bandCfg });
        if (invalidWidth) {
            warnings.push({
                condition_id: cond.id,
                shape_id: s.id,
                finish_tag,
                sheet_id,
                kind: "band_skipped",
                detail: tx("Band width must be > 0 — band skipped."),
                at_norm: centroidNorm(s.verts_norm),
            });
        }
        else if (band && !rings) {
            warnings.push({
                condition_id: cond.id,
                shape_id: s.id,
                finish_tag,
                sheet_id,
                kind: "band_skipped",
                detail: tx("Band skipped: room too small for a {{width_ft}}ft band at {{offset_ft}}ft offset.", { width_ft: band.width_ft, offset_ft: band.offset_ft }),
                at_norm: centroidNorm(s.verts_norm),
            });
        }
        // Reuse the takeoff's already-solved layout (byShape.layout) when the
        // caller supplies it: the SAME effectiveTileSetup + solveTileLayout the
        // counts came from, so the audited grid stays byte-identical AND the
        // O(V^2) balanced-origin search runs ONCE per render, not again here. A
        // standalone caller (tests) omits layoutFor and this solves as before.
        const pre = layoutFor?.(s.id ?? "");
        const { config, classified, warnings: layoutWarnings } = pre ?? solveTileLayout({
            tile_setup: effectiveTileSetup({ tile_setup, tile_layout: s.tile_layout, ring_ft: fieldRing_ft, holes_ft }),
            ring_ft: fieldRing_ft,
            holes_ft,
        });
        // solveTileLayout's own warnings (currently just the same-size
        // assignment gate, tileSolve.ts) reach tileReportRows via
        // summarizeShape's warnings.push(...layout.warnings) already — but this
        // QA aggregator used to destructure only { config, classified } and
        // drop them, so a user painting a differently-sized SKU never saw the
        // warning on the LIVE canvas surface, only in an export. Room-level
        // (not per-cell), so it gets the same centroid focus target
        // band_skipped uses, not a per-quad at_norm.
        for (const detail of layoutWarnings || []) {
            warnings.push({
                condition_id: cond.id,
                shape_id: s.id,
                finish_tag,
                sheet_id,
                kind: "size_mismatch",
                detail,
                at_norm: centroidNorm(s.verts_norm),
            });
        }
        const halfW_in = config.w_in / 2;
        const halfH_in = config.h_in / 2;
        for (const c of classified) {
            if (c.cls === "cut" && c.cut && (c.cut.w_in < halfW_in || c.cut.h_in < halfH_in)) {
                warnings.push({
                    condition_id: cond.id,
                    shape_id: s.id,
                    finish_tag,
                    sheet_id,
                    kind: "sliver",
                    detail: tx("Cut tile {{w_in2}}in × {{h_in2}}in is under half the {{w_in3}}in × {{h_in3}}in tile — hard to cut cleanly, ugly at the grout line.", { w_in2: c.cut.w_in.toFixed(2), h_in2: c.cut.h_in.toFixed(2), w_in3: config.w_in, h_in3: config.h_in }),
                    at_norm: [c.quad.cx / upp / dims.w, c.quad.cy / upp / dims.h],
                });
            }
            else if (c.cls === "hole" && c.cut) {
                // classifyLayout never attaches `cut` to a "hole" cell today (a
                // tile fully swallowed by a hole reports cls:"hole" with no cut
                // metadata); this branch exists per design §2.I for the day a
                // hole-straddled tile carries its own cut dims, without inventing
                // that geometry here.
                warnings.push({
                    condition_id: cond.id,
                    shape_id: s.id,
                    finish_tag,
                    sheet_id,
                    kind: "hole_cut",
                    detail: tx("A hole straddles this tile; it will need a custom cut."),
                    at_norm: [c.quad.cx / upp / dims.w, c.quad.cy / upp / dims.h],
                });
            }
        }
    }
    return warnings;
}
