// Ported to OpenTakeoff Premium from Kevin Murphy's OpenTakeoff tile engine — knmurphy/opentakeoff
// feat/tile-patterning @db6faf4, web/src/lib/tilePatterns/herringbone.ts (Apache-2.0; see NOTICE). Transpiled
// TypeScript → JavaScript with every comment kept; Premium changes are marked "Premium:".
import { genBoundsForRotation, rotateQuadsAboutOrigin } from "./pattern.js";
import { degToRad } from "../tileUnits.js";
// Herringbone is interlock-derived (design §3.1): a repeating period cell of
// 2 vertical planks (long axis along y) plus a stacked pair of horizontal
// planks (long axis along x) — the classic "T-joint" contact where a
// perpendicular plank's capped end butts against the middle of another
// plank's long edge. Adjacent period cells alternate a half-period stagger
// row to row, producing the diagonal chevron look.
//
// This used to be grown by a 6-offset BFS flood fill with a SAT overlap
// veto (still the mental model above), but that discovery graph is
// over-connected: composing offsets over multiple hops reaches genuinely
// overlapping candidates (not just near-duplicates) for positions far from
// the seed, and the BFS's first-come-first-served accept/reject order then
// starves large regions of the room, undercounting coverage by ~40% for a
// realistic room (verified by raster sampling — the gap fraction grows with
// distance from the seed, the signature of this kind of path-order
// artifact, not a numerical-precision issue). A period cell placed by
// closed-form arithmetic can't suffer that: every period tiles the plane
// exactly once by construction, so coverage is complete regardless of room
// size or how far `origin`/the room sit from the pattern's own anchor.
//
// The weave's own phasing now honors the free `origin` too — the band/
// column ranges and the period-cell anchor are all offset by `origin`
// before the closed-form arithmetic runs, so the whole lattice translates
// rigidly with it (byte-identical to the old anchored-at-[0,0] output when
// `origin` is [0,0]). rotation_deg is still honored separately via the
// same shared whole-pattern post-rotation as every other generator
// (pattern.ts): the assembled interlock is spun about `origin` after it's
// built, over an expanded generation bound so a rotated pattern still
// covers every corner of the room. The sliver-avoidance optimizer
// (tileGeometry/optimize.ts) doesn't search over this phase yet — it just
// picks up whatever `origin` it's given.
// Premium: the period-cell lattice above is only a herringbone in name. Its band is one LONG plank
// tall and holds either one vertical plank or a stacked PAIR of horizontal planks, so it tiles only
// when long === 2 × short — and even then the half-period stagger lays a checkerboard of vertical
// pairs and horizontal pairs (a basketweave), not a zigzag. A 3×12 (4:1) plank left half of every
// horizontal slot empty: the Premium demo sheet measured 0.65 coverage (0.29 of the floor a gap wider
// than a joint) and the order was short by the same share, because a gap is never a tile. Replaced
// with the classic herringbone lattice, which tiles for ANY plank ratio (docs/design/TILE_LAYOUT.md,
// "Herringbone, basketweave and the 3D view"):
//
//   one H plank cell  [0, pL] × [0, pS]            (pL = long + joint, pS = short + joint)
//   one V plank cell  [pL, pL + pS] × [pS − pL, pS] (its long edge against the H plank's end)
//   lattice a = (pS, pS) — the next pair up the zigzag; b = (pL, −pL) — the next zigzag
//
// |a × b| = 2·pL·pS = the H cell + the V cell, and neighbours only touch, so the cells partition the
// plane with one joint between every pair of planks (each plank is centred in its cell, joint/2 all
// round, the same symmetric margin grid.ts uses). The contract Kevin's tests pin is kept: planks at
// rot 0 and π/2 (folded by normalizeRot, the same (w, h)-order correction), a rigid translation by
// `origin`, the shared whole-pattern rotation, and four p roles per cell (H, V on an even step of
// a, H, V on an odd one — PLANK_ARITY.herringbone = 4). The origin optimizer still ignores the phase.
export const herringboneGenerator = {
    name: "herringbone",
    generate(input) {
        const { w_ft, h_ft, joint_ft, origin, skuId } = input;
        const angle = degToRad(input.rotation_deg || 0);
        const bounds = angle === 0 ? input.bounds : genBoundsForRotation(input.bounds, origin, angle);
        const long = Math.max(w_ft, h_ft), short = Math.min(w_ft, h_ft);
        const orientAdjust = w_ft >= h_ft ? 0 : Math.PI / 2;
        const pS = short + joint_ft, pL = long + joint_ft;
        if (!(pS > 0) || !(pL > 0))
            return [];
        const rotH = normalizeRot(orientAdjust);
        const rotV = normalizeRot(Math.PI / 2 + orientAdjust);
        const pad = long + short;
        const loX = bounds.minX - pad, hiX = bounds.maxX + pad;
        const loY = bounds.minY - pad, hiY = bounds.maxY + pad;
        const [ox, oy] = origin;
        // lattice coordinates of the padded bounds' corners: x − ox = k·pS + m·pL, y − oy = k·pS − m·pL
        let kLo = Infinity, kHi = -Infinity, mLo = Infinity, mHi = -Infinity;
        for (const [x, y] of [[loX, loY], [hiX, loY], [hiX, hiY], [loX, hiY]]) {
            const dx = x - ox, dy = y - oy;
            const k = (dx + dy) / (2 * pS), m = (dx - dy) / (2 * pL);
            kLo = Math.min(kLo, k); kHi = Math.max(kHi, k); mLo = Math.min(mLo, m); mHi = Math.max(mHi, m);
        }
        const inside = (cx, cy) => cx >= loX && cx <= hiX && cy >= loY && cy <= hiY;
        const out = [];
        for (let m = Math.floor(mLo) - 1; m <= Math.ceil(mHi) + 1; m++) {
            for (let k = Math.floor(kLo) - 1; k <= Math.ceil(kHi) + 1; k++) {
                const bx = ox + k * pS + m * pL, by = oy + k * pS - m * pL;
                const odd = ((k % 2) + 2) % 2, i = Math.floor(k / 2);
                const hx = bx + pL / 2, hy = by + pS / 2;
                if (inside(hx, hy))
                    out.push({ cx: hx, cy: hy, w: w_ft, h: h_ft, rot: rotH, skuId, cell: { i, j: m, p: odd ? 2 : 0 } });
                const vx = bx + pL + pS / 2, vy = by + pS - pL / 2;
                if (inside(vx, vy))
                    out.push({ cx: vx, cy: vy, w: w_ft, h: h_ft, rot: rotV, skuId, cell: { i, j: m, p: odd ? 3 : 1 } });
            }
        }
        out.sort((a, b) => a.cy - b.cy || a.cx - b.cx || a.rot - b.rot);
        return angle === 0 ? out : rotateQuadsAboutOrigin(out, origin, angle);
    },
};
function normalizeRot(rot) {
    // A rectangle is identical under a 180deg turn; folding to [0, pi) keeps
    // the two true herringbone orientations (0 and pi/2) distinct.
    return ((rot % Math.PI) + Math.PI) % Math.PI;
}
