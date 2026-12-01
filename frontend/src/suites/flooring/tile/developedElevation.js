// Ported to OpenTakeoff Premium from Kevin Murphy's OpenTakeoff tile engine — knmurphy/opentakeoff
// feat/tile-patterning @db6faf4, web/src/lib/developedElevation.ts (Apache-2.0; see NOTICE). Transpiled
// TypeScript → JavaScript with every comment kept; Premium changes are marked "Premium:".
import { tx } from "../../../i18n/index.js";
const DEFAULT_GAP_FT = 0.5;
export function developedElevationLayout(args) {
    const { tiles, foldsU, foldKinds, width_ft, height_ft } = args;
    const gap_ft = args.gap_ft ?? DEFAULT_GAP_FT;
    // Segment boundaries: [0, ...foldsU, width_ft]. foldsU is ascending,
    // interior (per the brief — not re-sorted/de-duped here).
    const boundaries = [0, ...foldsU, width_ft];
    const panelCount = boundaries.length - 1;
    const panels = [];
    for (let i = 0; i < panelCount; i++) {
        const b0 = boundaries[i];
        const b1 = boundaries[i + 1];
        const segWidth_ft = b1 - b0;
        const xOffset = b0 + i * gap_ft;
        panels.push({ index: i, label: tx("Wall {{v1}}", { v1: i + 1 }), xOffset, segWidth_ft, tiles: [] });
    }
    // CLIP-AND-SPLIT (Task 2 v2): intersect each tile's u-range
    // [t.x, t.x+t.w] against EVERY segment's own [b0, b1], keeping only the
    // pieces with positive width. A tile fully inside one segment yields
    // exactly one piece there (unchanged width); a tile straddling a fold
    // yields one piece per segment it overlaps, each already clamped to that
    // segment's own [0, segWidth_ft] once re-keyed panel-local (x - b0) — so
    // "panel-local x always within [0, segWidth_ft], x+w <= segWidth_ft"
    // holds by construction, not by a downstream guard. A post-clip sliver
    // under ~1e-6 ft (float drift at an exact boundary, e.g. reset mode's
    // sub-strips landing exactly on a fold u_ft) is dropped rather than kept
    // as a near-zero-width rect.
    const SLIVER_EPS_FT = 1e-6;
    for (const t of tiles) {
        const t0 = t.x;
        const t1 = t.x + t.w;
        for (let i = 0; i < panelCount; i++) {
            const b0 = boundaries[i];
            const b1 = boundaries[i + 1];
            const x0 = Math.max(t0, b0);
            const x1 = Math.min(t1, b1);
            const w = x1 - x0;
            if (w <= SLIVER_EPS_FT)
                continue;
            panels[i].tiles.push({ ...t, x: x0 - b0, w });
        }
    }
    // breaks[k] sits at the gap CENTER between panel k and panel k+1: panel
    // k+1's own xOffset minus half a gap (equivalently B[k+1] + k*gap_ft +
    // gap_ft/2 — the same value, since panel k+1's xOffset is
    // B[k+1] + (k+1)*gap_ft).
    const breaks = foldsU.map((_, k) => ({
        x: boundaries[k + 1] + k * gap_ft + gap_ft / 2,
        kind: foldKinds[k],
    }));
    const total_width_ft = width_ft + (panelCount - 1) * gap_ft;
    return { panels, breaks, total_width_ft, height_ft };
}
// developedViewBox — Task 2 v2's small pure helper: the SVG viewBox (in the
// SAME units the caller's `layout` is expressed in — feet, or a renderer's
// already-scaled px, either works since this is unit-agnostic) covering
// every panel's tiles (offset into the laid-out frame by `panel.xOffset`),
// every break line, PLUS `margin` on all four sides for label space (the
// same role `PAD` played around the old flat-strip viewBox — "Wall N"
// labels beneath each panel, inside/outside markers above each break).
// A panel contributes its own [xOffset, xOffset+segWidth_ft] extent even
// with zero tiles (an unfigured/degenerate wall segment still needs its
// label+break-line space) — computed via min/max of BOTH endpoints, not an
// ordering assumption, so a pathological negative segWidth_ft (foldsU
// carrying a u past width_ft — a caller bug upstream, not this module's to
// validate) still yields a well-formed box instead of silently shrinking
// past its sibling panels. Always returns a finite, non-negative-size box,
// even for an empty `panels` array — falls back to a zero-width slice at
// x=0 (still margin-padded) rather than +-Infinity.
export function developedViewBox(layout, margin) {
    let minX = Infinity;
    let maxX = -Infinity;
    let minY = 0; // the floor line, y=0, is always in frame even with no tiles
    let maxY = Math.max(0, layout.height_ft || 0);
    for (const p of layout.panels) {
        const segMin = Math.min(p.xOffset, p.xOffset + p.segWidth_ft);
        const segMax = Math.max(p.xOffset, p.xOffset + p.segWidth_ft);
        if (segMin < minX)
            minX = segMin;
        if (segMax > maxX)
            maxX = segMax;
        for (const t of p.tiles) {
            const x0 = p.xOffset + t.x;
            const x1 = x0 + t.w;
            if (x0 < minX)
                minX = x0;
            if (x1 > maxX)
                maxX = x1;
            if (t.y < minY)
                minY = t.y;
            if (t.y + t.h > maxY)
                maxY = t.y + t.h;
        }
    }
    for (const b of layout.breaks) {
        if (b.x < minX)
            minX = b.x;
        if (b.x > maxX)
            maxX = b.x;
    }
    if (!Number.isFinite(minX) || !Number.isFinite(maxX) || minX > maxX) {
        minX = 0;
        maxX = 0;
    }
    return {
        x: minX - margin,
        y: minY - margin,
        width: (maxX - minX) + margin * 2,
        height: (maxY - minY) + margin * 2,
    };
}
