// Ported to OpenTakeoff Premium from Kevin Murphy's OpenTakeoff tile engine — knmurphy/opentakeoff
// feat/tile-patterning @db6faf4, web/src/lib/tilePatterns/index.ts (Apache-2.0; see NOTICE). Transpiled
// TypeScript → JavaScript with every comment kept; Premium changes are marked "Premium:".
// web/src/lib/tilePatterns/index.ts
import { register, registry, getPattern } from "./pattern.js";
import { gridGenerator } from "./grid.js";
import { brick50, brick33 } from "./offset.js";
import { diagonalGenerator } from "./diagonal.js";
import { herringboneGenerator } from "./herringbone.js";
import { basketweaveGenerator } from "./basketweave.js";
import { tx } from "../../../../i18n/index.js";
register(gridGenerator);
register(brick50);
register(brick33);
register(diagonalGenerator);
register(herringboneGenerator);
register(basketweaveGenerator);
export { registry, getPattern };
// Premium: types.ts (TypeScript types only) is not ported — plain JS has nothing to export from it.
// Herringbone is gap-free only for 2:1 tiles (design §3.1); every other
// pattern's layout tolerates arbitrary tile ratios, so this only ever
// warns for herringbone. (Premium: no longer so — see below.)
// Premium: herringbone.js now lays the classic lattice, which is gap-free for any plank ratio, and
// basketweave.js lays N planks per block — so the warning is about what each actually leaves: a
// square tile has no herringbone (it lays as a plain grid), and a basketweave plank whose ratio is
// not a whole number leaves the remainder as extra grout in every block. The 2:1 herringbone still
// draws no warning and the 1:1 one still does (Kevin's tests pin both).
export function layoutWarning(setup) {
    const s = setup?.skus?.[0];
    const ratio = s ? Math.max(s.w_in, s.h_in) / Math.min(s.w_in, s.h_in) : 0;
    if (setup?.pattern === "herringbone") {
        if (!(ratio >= 1.5))
            return tx("Herringbone needs a plank: with a square (or near-square) tile it lays as a plain grid.");
    }
    if (setup?.pattern === "basketweave" && ratio > 0) {
        const n = Math.max(1, Math.round(ratio));
        if (Math.abs(ratio - n) > 0.05)
            return tx("Basketweave lays {{n}} planks per block; this tile's {{v1}}:1 ratio leaves the difference as a wider joint in every block.", { n, v1: Math.round(ratio * 100) / 100 });
    }
    return null;
}
