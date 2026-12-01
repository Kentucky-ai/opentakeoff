// Ported to OpenTakeoff Premium from Kevin Murphy's OpenTakeoff tile engine — knmurphy/opentakeoff
// feat/tile-patterning @db6faf4, web/src/lib/tileSetup.ts (Apache-2.0; see NOTICE). Transpiled
// TypeScript → JavaScript with every comment kept; Premium changes are marked "Premium:".
// Tile-patterning opt-in on a condition (#tile). Mirrors the roll-goods
// opt-in (lib/rollTakeoff.js): presence of a usable tile_setup === opted in.
// A condition is trade-agnostic; tile is an object ON the condition, not a
// type. Runtime guard, no load-time sanitizer — corrupt payloads read as
// opted OUT (the hasRollSetup posture).
import { slotKey } from "./tilePatterns/slotKey.js";
const usableSku = (s) => {
    if (!s || typeof s !== "object" || Array.isArray(s))
        return false;
    return "w_in" in s && "h_in" in s && Number(s.w_in) > 0 && Number(s.h_in) > 0;
};
// The condition's FIELD sku — the first usable SKU (positive w×h), or
// undefined when none is. The SOLE usable-SKU resolver: tileConfig, the
// solve's skuId, and the takeoff's order/grout/band all route through it so
// they can never disagree about which SKU the field is tiled in.
export function primaryUsableSku(setup) {
    return (setup.skus || []).find(usableSku);
}
// The per-quad SKU resolver: a solved quad's `cell` (slotKey.ts's raw
// lattice index) plus the condition's `assignment` decide which SKU tiles
// that ONE quad. This is the sole multi-SKU field resolver — tileSolve.ts
// calls it once per generated quad, right after generate() and before
// classifyLayout, to turn the generator's single default skuId into a
// per-cell one.
//
// The default is the EXACT chain the pre-assignment solve always used
// (tileSolve.ts:55, historically): primaryUsableSku(...)?.id, falling back
// to the raw first entry, falling back to the literal "sku". Every miss —
// no assignment, no cell (rotation/plank generators only stamp `cell` when
// the generator provides one; absence is defensive, not a real path today),
// an unmapped slot, or a slot naming a SKU no longer in `skus` — resolves
// to that SAME default, never a dangling id and never a placeholder color.
export function assignedSkuId(tile_setup, cell) {
    const fallback = primaryUsableSku(tile_setup)?.id ?? tile_setup.skus?.[0]?.id ?? "sku";
    const assignment = tile_setup.assignment;
    if (!assignment || cell == null)
        return fallback;
    const id = assignment.slots?.[slotKey(cell, assignment.unit)];
    if (!id)
        return fallback;
    const sku = (tile_setup.skus || []).find((s) => s.id === id);
    return sku && usableSku(sku) ? id : fallback;
}
// A condition is tile iff it carries a tile_setup with at least one usable SKU.
export function hasTileSetup(c) {
    if (!c || typeof c !== "object" || !("tile_setup" in c))
        return false;
    const ts = c.tile_setup;
    return !!ts && typeof ts === "object" && !Array.isArray(ts) &&
        "skus" in ts && Array.isArray(ts.skus) && ts.skus.some(usableSku);
}
let seq = 0;
const skuId = () => `sku${++seq}`;
export function mintTileSetup() {
    return {
        pattern: "grid",
        origin: [0, 0],
        rotation_deg: 0,
        edge_strategy: "balanced",
        skus: [{ id: skuId(), name: "Tile 1", w_in: 12, h_in: 24, color: "#9333ea" }],
        joint: { width_in: 0.125 },
        // Wall-only settings — inert on the floor path (nothing reads them for a
        // floor_area shape), so defaulting them here doesn't change floor
        // behavior. `purchase.breakage_pct` is deliberately NOT defaulted here:
        // it's a live floor input (tileCalc/order.ts falls back to 0.05 when
        // absent) and TileSetup carries no wall/floor discriminator, so minting
        // it here would silently change every floor condition's material
        // overage too. Wall overage is threaded explicitly by the wall
        // orchestration path instead (see summarizeWallShape).
        wall_corner_mode: "wrap",
        wall_edge_finish: "profile",
    };
}
export function tileConfig(ts) {
    const s = primaryUsableSku(ts) ?? ts.skus?.[0];
    return {
        w_in: Math.max(0.25, Number(s?.w_in) || 12),
        h_in: Math.max(0.25, Number(s?.h_in) || 12),
        joint_in: Math.max(0, Number(ts.joint?.width_in) || 0),
        pattern: ts.pattern || "grid",
        origin: (Array.isArray(ts.origin) ? ts.origin : [0, 0]),
        rotation_deg: Number(ts.rotation_deg) || 0,
    };
}
