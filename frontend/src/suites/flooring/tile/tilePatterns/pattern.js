// Ported to OpenTakeoff Premium from Kevin Murphy's OpenTakeoff tile engine — knmurphy/opentakeoff
// feat/tile-patterning @db6faf4, web/src/lib/tilePatterns/pattern.ts (Apache-2.0; see NOTICE). Transpiled
// TypeScript → JavaScript with every comment kept; Premium changes are marked "Premium:".
export const registry = new Map();
export function register(g) { registry.set(g.name, g); }
export function getPattern(name) {
    // Premium: an unknown name returns undefined instead of throwing (Kevin's P2, reachable from a
    // typed or imported pattern); the caller (tileSolve) turns it into an error the panel shows.
    return registry.get(name);
}
// Shared rotation contract (P1 fix, design §3.1 follow-up): every generator
// — axis-aligned (grid/offset/diagonal) and interlock-derived
// (herringbone/basketweave) alike — honors `rotation_deg` the same way: lay
// the pattern out normally about the room, then spin the WHOLE assembled
// quad set by `angleRad` about the layout origin (diagonal.ts pioneered this
// for its fixed 45°; this generalizes it to an arbitrary angle for every
// generator, with 5 real callsites, so it lives here rather than being
// duplicated per file).
export function rotateQuadsAboutOrigin(quads, origin, angleRad) {
    const [ox, oy] = origin;
    const ca = Math.cos(angleRad), sa = Math.sin(angleRad);
    return quads.map((q) => {
        const dx = q.cx - ox, dy = q.cy - oy;
        return { ...q, cx: ox + dx * ca - dy * sa, cy: oy + dx * sa + dy * ca, rot: q.rot + angleRad };
    });
}
// Generation bounds for a rotated lattice: the region an AXIS-ALIGNED
// generator must fill so that rotating its output by `angleRad` about
// `origin` still covers the whole room. Rotate the room bbox's 4 corners
// by -angleRad about `origin` (the inverse of the rotation the generator
// will apply afterward) and take their axis-aligned bbox. Every point of
// `bounds` maps into this region under the +angleRad rotation about
// `origin`, so generating over it and then rotating +angleRad guarantees
// full coverage — regardless of where `origin` sits relative to `bounds`
// (a room corner, not just its center, per the P1 coverage-bug fix).
// Replaces the old grow-by-diagonal `expandBoundsForRotation`, which
// assumed the pivot was the bbox center and under-covered (and
// over-generated) whenever it wasn't.
export function genBoundsForRotation(bounds, origin, angleRad) {
    const [ox, oy] = origin;
    const ca = Math.cos(angleRad), sa = Math.sin(angleRad);
    const corners = [
        [bounds.minX, bounds.minY], [bounds.maxX, bounds.minY],
        [bounds.maxX, bounds.maxY], [bounds.minX, bounds.maxY],
    ];
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const [x, y] of corners) {
        const dx = x - ox, dy = y - oy;
        // inverse rotation: apply -angleRad
        const rx = ox + dx * ca + dy * sa;
        const ry = oy - dx * sa + dy * ca;
        if (rx < minX)
            minX = rx;
        if (rx > maxX)
            maxX = rx;
        if (ry < minY)
            minY = ry;
        if (ry > maxY)
            maxY = ry;
    }
    return { minX, minY, maxX, maxY };
}
