// Ported to OpenTakeoff Premium from Kevin Murphy's OpenTakeoff tile engine — knmurphy/opentakeoff
// feat/tile-patterning @db6faf4, web/src/lib/tileCalc/order.ts (Apache-2.0; see NOTICE). Transpiled
// TypeScript → JavaScript with every comment kept; Premium changes are marked "Premium:".
export const PATTERN_WASTE = {
    grid: 0.10,
    brick_50: 0.10,
    brick_33: 0.10,
    diagonal: 0.15,
    herringbone: 0.15,
    basketweave: 0.12,
};
// Large-format bump: min dim >= 15in OR max dim >= 24in => more breakage risk
// during handling/cutting (stone/large-format, design §2.D).
export function materialWasteMultiplier(sku) {
    const w = Number(sku.w_in) || 0;
    const h = Number(sku.h_in) || 0;
    const min = Math.min(w, h);
    const max = Math.max(w, h);
    return min >= 15 || max >= 24 ? 1.15 : 1.0;
}
export function orderTiles(args) {
    const { safeCount, sku, breakage_pct, attic_pct } = args;
    const figured = Math.ceil(safeCount * materialWasteMultiplier(sku));
    const breakage = breakage_pct ?? 0.05;
    const attic = attic_pct ?? 0;
    const withMargin = Math.ceil(figured * (1 + breakage) + figured * attic);
    // A non-positive per_box (0, negative, or a garbage import value) would
    // otherwise ceil to Infinity or a negative box count (MCP edit_condition /
    // import_takeoff both accept untrusted per_box values) — fall back to
    // sold-each (1 per "box") instead of propagating the bad value.
    const perBox = typeof sku.per_box === "number" && sku.per_box > 0 ? sku.per_box : 1;
    const boxes = Math.ceil(withMargin / perBox);
    return { figured, withMargin, boxes, perBox, dyeLots: 1 };
}
