// Ported to OpenTakeoff Premium from Kevin Murphy's OpenTakeoff tile engine — knmurphy/opentakeoff
// feat/tile-patterning @db6faf4, web/src/lib/tileCalc/tiles.ts (Apache-2.0; see NOTICE). Transpiled
// TypeScript → JavaScript with every comment kept; Premium changes are marked "Premium:".
function emptyCounts() {
    return { full: 0, cut: 0, corner: 0, hole: 0, safe: 0, keptArea_sf: 0 };
}
function accumulate(counts, c) {
    switch (c.cls) {
        case "full":
            counts.full += 1;
            break;
        case "cut":
            counts.cut += 1;
            break;
        case "corner":
            counts.corner += 1;
            break;
        case "hole":
            counts.hole += 1;
            break;
        case "out":
            break;
    }
    counts.keptArea_sf += c.areaKept_sf;
}
export function tileCounts(classified) {
    const counts = classified.reduce((acc, c) => {
        accumulate(acc, c);
        return acc;
    }, emptyCounts());
    counts.safe = counts.full + counts.cut + counts.corner;
    return counts;
}
export function countsBySku(classified) {
    const bySku = new Map();
    for (const c of classified) {
        const skuId = c.quad.skuId;
        let counts = bySku.get(skuId);
        if (!counts) {
            counts = emptyCounts();
            bySku.set(skuId, counts);
        }
        accumulate(counts, c);
    }
    for (const counts of bySku.values()) {
        counts.safe = counts.full + counts.cut + counts.corner;
    }
    return bySku;
}
