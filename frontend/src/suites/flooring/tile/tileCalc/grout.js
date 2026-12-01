// Ported to OpenTakeoff Premium from Kevin Murphy's OpenTakeoff tile engine — knmurphy/opentakeoff
// feat/tile-patterning @db6faf4, web/src/lib/tileCalc/grout.ts (Apache-2.0; see NOTICE). Transpiled
// TypeScript → JavaScript with every comment kept; Premium changes are marked "Premium:".
// web/src/lib/tileCalc/grout.ts
//
// Grout bags derived from the layout's tile geometry (design §3.3), not a
// lumped SF constant: the coverage.js formula's (L+W)/(L·W) term IS
// joint-length-per-SF, so bags scale with the actual tile/joint dims.
// Premium: OpenTakeoff's coverage.js is Premium's lib/buildup.js — the SAME Mapei imperial formula
// (density 8.33), keyed snake_case (tile_l_in / tile_w_in / tile_t_in / joint_in / bag_lbs), so the
// layout's bags and the build-up grout row can never disagree.
import { groutCoverageSfPerBag as splineGroutCoverage, GROUT_DEFAULTS as SPLINE_GROUT } from "../../../../lib/buildup.js";
const GROUT_DEFAULTS = { tileT: SPLINE_GROUT.tile_t_in, bagLbs: SPLINE_GROUT.bag_lbs };
const groutCoverageSfPerBag = (g) => splineGroutCoverage({ tile_l_in: g.tileL, tile_w_in: g.tileW, tile_t_in: g.tileT, joint_in: g.joint, bag_lbs: g.bagLbs });
const groutNote = (g) => tx("{{tileL}}×{{tileW}}×{{tileT}}\" tile @ {{joint}}\" joint, {{bagLbs}} lb bags", { tileL: g.tileL, tileW: g.tileW, tileT: g.tileT, joint: g.joint, bagLbs: g.bagLbs });
import { tileConfig, primaryUsableSku } from "../tileSetup.js";
import { tx } from "../../../../i18n/index.js";
export function tileGroutBags(args) {
    const { tile_setup, keptArea_sf, bagLbs } = args;
    const cfg = tileConfig(tile_setup);
    const primarySku = primaryUsableSku(tile_setup);
    const tileT = primarySku?.thickness_in ?? GROUT_DEFAULTS.tileT;
    const grout = {
        tileL: cfg.w_in,
        tileW: cfg.h_in,
        tileT,
        joint: cfg.joint_in,
        bagLbs: bagLbs ?? GROUT_DEFAULTS.bagLbs,
    };
    const sfPerBag = groutCoverageSfPerBag(grout);
    const bags = sfPerBag > 0 ? Math.ceil(keptArea_sf / sfPerBag) : 0;
    return { bags, sfPerBag, joint_in: cfg.joint_in, note: groutNote(grout) };
}
