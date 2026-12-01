// Ported to OpenTakeoff Premium from Kevin Murphy's OpenTakeoff tile engine — knmurphy/opentakeoff
// feat/tile-patterning @db6faf4, web/src/lib/tilePatterns/diagonal.ts (Apache-2.0; see NOTICE). Transpiled
// TypeScript → JavaScript with every comment kept; Premium changes are marked "Premium:".
import { gridGenerator } from "./grid.js";
import { genBoundsForRotation, rotateQuadsAboutOrigin } from "./pattern.js";
import { degToRad } from "../tileUnits.js";
export const diagonalGenerator = {
    name: "diagonal",
    generate(input) {
        // Diagonal is "grid, rotated" — the original special case the shared
        // rotation contract (pattern.ts) generalizes. It still defaults to 45°
        // (the classic diagonal look) when rotation_deg is unset/zero, but an
        // explicit rotation_deg now overrides that default like every other
        // generator.
        const rotDeg = input.rotation_deg || 45;
        const angle = degToRad(rotDeg);
        // generate over the rotation-correct generation bounds (pattern.ts) so
        // the rotated lattice still fully covers the room from any origin
        const big = genBoundsForRotation(input.bounds, input.origin, angle);
        const flat = gridGenerator.generate({ ...input, bounds: big, rotation_deg: 0 });
        return rotateQuadsAboutOrigin(flat, input.origin, angle);
    },
};
