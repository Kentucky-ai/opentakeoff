// Ported to OpenTakeoff Premium from Kevin Murphy's OpenTakeoff tile engine — knmurphy/opentakeoff
// feat/tile-patterning @db6faf4, web/src/lib/tilePitch.ts (Apache-2.0; see NOTICE). Transpiled
// TypeScript → JavaScript with every comment kept; Premium changes are marked "Premium:".
// web/src/lib/tilePitch.ts
// The layout contract — one cell, three views (design §3.0). Grout never
// lives inside a pattern generator; the pitch↔face conversion lives here so
// the DRAWN field and the ORDERED quantity cannot drift. All feet.
export function nominalQuad(w, h) {
    return { w, h };
}
export function pitchCell(w, h, j) {
    return { w: w + j, h: h + j };
}
// One inset value shared by classification and rendering. Clamped so a fat
// joint relative to a tiny tile can never invert the face.
export function faceInset(w, h, j, eps = 0) {
    const want = Math.max(j / 2, eps * Math.min(w, h));
    return Math.min(want, 0.49 * Math.min(w, h));
}
export function installedFace(w, h, j, eps = 0) {
    const inset = faceInset(w, h, j, eps);
    return { w: w - 2 * inset, h: h - 2 * inset };
}
