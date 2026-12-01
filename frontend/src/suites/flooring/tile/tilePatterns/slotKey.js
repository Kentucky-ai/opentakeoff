// Ported to OpenTakeoff Premium from Kevin Murphy's OpenTakeoff tile engine — knmurphy/opentakeoff
// feat/tile-patterning @db6faf4, web/src/lib/tilePatterns/slotKey.ts (Apache-2.0; see NOTICE). Transpiled
// TypeScript → JavaScript with every comment kept; Premium changes are marked "Premium:".
// floored mod; raw `%` mis-keys negatives (see offset.ts's rowShift, its
// other consumer, for the concrete bug this avoids).
export const fmod = (n, m) => ((n % m) + m) % m;
export function slotKey(cell, unit) {
    const base = `${fmod(cell.i, unit.w)}_${fmod(cell.j, unit.h)}`;
    return cell.p == null ? base : `${base}_${cell.p}`;
}
export const PLANK_ARITY = {
    grid: 1, brick_50: 1, brick_33: 1, diagonal: 1, herringbone: 4, basketweave: 2,
};
