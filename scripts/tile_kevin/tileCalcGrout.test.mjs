// Kevin N. Murphy's test — knmurphy/opentakeoff feat/tile-patterning @db6faf4, web/test/tileCalcGrout.test.ts
// (Apache-2.0; see frontend/src/lib/tile/NOTICE). Transpiled to JS against the Premium port; Premium edits are marked "Premium:".
import { test } from "node:test";
import assert from "node:assert/strict";
import { tileGroutBags } from "../../frontend/src/lib/tile/tileCalc/grout.js";
// Premium: OpenTakeoff coverage.js → Premium lib/buildup.js (same formula, snake_case params)
import { groutCoverageSfPerBag as g0, GROUT_DEFAULTS as G0 } from "../../frontend/src/lib/buildup.js";
const GROUT_DEFAULTS = { tileT: G0.tile_t_in, bagLbs: G0.bag_lbs };
const groutCoverageSfPerBag = (g) => g0({ tile_l_in: g.tileL, tile_w_in: g.tileW, tile_t_in: g.tileT, joint_in: g.joint, bag_lbs: g.bagLbs });
import { mintTileSetup } from "../../frontend/src/lib/tile/tileSetup.js";
test("tileGroutBags: derives sf/bag from the tile geometry (matches coverage.js)", () => {
    const ts = mintTileSetup();
    ts.skus[0].w_in = 12;
    ts.skus[0].h_in = 24;
    ts.joint.width_in = 0.125;
    const expectSf = groutCoverageSfPerBag({ tileL: 12, tileW: 24, tileT: GROUT_DEFAULTS.tileT, joint: 0.125, bagLbs: GROUT_DEFAULTS.bagLbs });
    const g = tileGroutBags({ tile_setup: ts, keptArea_sf: expectSf * 3 });
    assert.ok(Math.abs(g.sfPerBag - expectSf) < 1e-6);
    assert.equal(g.bags, 3);
});
test("tileGroutBags: smaller tile ⇒ more joint ⇒ fewer sf/bag ⇒ more bags", () => {
    const big = mintTileSetup();
    big.skus[0].w_in = 24;
    big.skus[0].h_in = 24;
    big.joint.width_in = 0.125;
    const small = mintTileSetup();
    small.skus[0].w_in = 2;
    small.skus[0].h_in = 2;
    small.joint.width_in = 0.125;
    const b = tileGroutBags({ tile_setup: big, keptArea_sf: 200 });
    const s = tileGroutBags({ tile_setup: small, keptArea_sf: 200 });
    assert.ok(s.bags > b.bags, "mosaic eats far more grout than large format");
});
