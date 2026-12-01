// Ported to OpenTakeoff Premium from Kevin Murphy's OpenTakeoff tile engine — knmurphy/opentakeoff
// feat/tile-patterning @db6faf4, web/src/lib/tilePatterns/basketweave.ts (Apache-2.0; see NOTICE). Transpiled
// TypeScript → JavaScript with every comment kept; Premium changes are marked "Premium:".
import { genBoundsForRotation, rotateQuadsAboutOrigin } from "./pattern.js";
import { degToRad } from "../tileUnits.js";
// Basketweave is interlock-derived (design §3.1). It lays a checkerboard of
// square-ish blocks, alternating a horizontal pair (two rot-0 planks
// stacked) and a vertical pair (two rot-90 planks side by side) — the
// classic subway/parquet basketweave look. Each block's footprint is
// nominal w x w (the plank's long dimension), which tiles cleanly for the
// common 2:1 plank ratio; other ratios still produce a deterministic
// alternating weave. The weave's own phasing now honors the free `origin`
// too — the block range and each block's anchor are offset by `origin`
// before the checkerboard is laid out, so the whole weave translates
// rigidly with it (byte-identical to the old anchored-at-[0,0] output when
// `origin` is [0,0]). rotation_deg is still honored separately via the
// same shared whole-pattern post-rotation as every other generator
// (pattern.ts): the assembled weave is spun about `origin` after it's
// built, over an expanded generation bound so a rotated pattern still
// covers every corner of the room.
export const basketweaveGenerator = {
    name: "basketweave",
    generate(input) {
        const { w_ft, h_ft, joint_ft, origin, skuId } = input;
        const angle = degToRad(input.rotation_deg || 0);
        const bounds = angle === 0 ? input.bounds : genBoundsForRotation(input.bounds, origin, angle);
        // Same (w, h)-order hazard as herringbone.ts: a block's footprint is
        // long x long (two short-side members, each long, paired side by side
        // to span long) and its stride must equal that same long — not
        // whichever of (w, h) happens to be named `w`. The pre-fix bug used
        // `block = w` and `pairGap = h + joint` unconditionally, which is only
        // correct when w is the long side; for a SKU that names its short
        // side first (w=1ft, h=2ft), block collapsed to the SHORT dimension
        // while pairs kept their long-dimension footprint, so blocks tiled at
        // half their true stride and heavily overlapped (5,796 quads / 10,294
        // sf over a 2,580 sf room instead of ~1,290 planks at ~full coverage).
        // Canonicalize to (long, short) for the block geometry, then correct
        // the emitted rot by the same +90° adjustment as herringbone whenever
        // w is actually the short side (a long x short box at rot=θ is the
        // same rectangle as the real w x h box at rot=θ+π/2 in that case).
        const long = Math.max(w_ft, h_ft), short = Math.min(w_ft, h_ft);
        const orientAdjust = w_ft >= h_ft ? 0 : Math.PI / 2;
        // Premium: a block is N planks, not always two. Kevin's pair spans long only when long ===
        // 2 × short, so a 3×12 (4:1) plank left half of every block empty (the demo sheet measured
        // 0.50 coverage) and the joint between blocks was never reserved (a pair with a joint is
        // 2·short + joint across, wider than its long-wide block, so neighbours overlapped by it).
        // N = round(long / short) planks side by side, the block pitch the larger of the plank's
        // long pitch and N short pitches, planks centred in it at the short pitch — identical to
        // Kevin's output for 2:1, joint-0 inputs (the tests pin that), gap-free for any N:1.
        // A ratio that is not a whole number (4.5:1) leaves the difference as extra grout in each
        // block; layoutWarning says so. p stays within PLANK_ARITY.basketweave (plank index mod 2).
        const N = Math.max(1, Math.round(long / short));
        const block = Math.max(long + joint_ft, N * (short + joint_ft));
        const pitch = short + joint_ft;
        const [ox, oy] = origin;
        const startI = Math.floor((bounds.minX - ox) / block) - 1;
        const endI = Math.ceil((bounds.maxX - ox) / block) + 1;
        const startJ = Math.floor((bounds.minY - oy) / block) - 1;
        const endJ = Math.ceil((bounds.maxY - oy) / block) + 1;
        const out = [];
        for (let i = startI; i <= endI; i++) {
            for (let j = startJ; j <= endJ; j++) {
                const bx = (i + 0.5) * block + ox, by = (j + 0.5) * block + oy;
                const horizontal = ((i + j) % 2 + 2) % 2 === 0;
                const rot = horizontal ? orientAdjust : Math.PI / 2 + orientAdjust;
                for (let k = 0; k < N; k++) {
                    const off = (k - (N - 1) / 2) * pitch;
                    out.push(horizontal
                        ? { cx: bx, cy: by + off, w: w_ft, h: h_ft, rot, skuId, cell: { i, j, p: k % 2 } }
                        : { cx: bx + off, cy: by, w: w_ft, h: h_ft, rot, skuId, cell: { i, j, p: k % 2 } });
                }
            }
        }
        return angle === 0 ? out : rotateQuadsAboutOrigin(out, origin, angle);
    },
};
