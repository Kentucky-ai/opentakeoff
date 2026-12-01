// Node tests for the real polygon boolean subtract behind the Eraser/deduct
// tool (#140) — lib/cutout.js. Boundary-math cases the issue called out by
// name: a square condition with a square hole in the middle (the core case),
// a hole that touches the condition's edge (a notch, not an interior ring),
// and the ambiguous/degenerate cases that must fall back to the legacy
// independent-shape path rather than guess. No browser, no pdfjs.
// Run: node scripts/test_cutout.mjs   — exits non-zero on any failure.
import { findCutoutParent, subtractCutout, recomposeCutouts, eraseFrom, eraseAcross, clipRunOutside, eraseRunFrom } from "../frontend/src/lib/cutout.js";
import { polyWithHolesMetrics, closedMetrics, openLen } from "../frontend/src/lib/geometry.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const approx = (a, b, tol = 1e-6) => Math.abs(a - b) <= tol;

// 100×100 square, [0,0]..[100,100] — open ring (no repeated closing vertex,
// this canvas's convention throughout).
const SQUARE = [[0, 0], [100, 0], [100, 100], [0, 100]];
const FAR_SQUARE = [[500, 500], [600, 500], [600, 600], [500, 600]];

console.log("1. subtractCutout — square hole fully inside (the core case)");
{
  const hole = [[40, 40], [60, 40], [60, 60], [40, 60]];   // 20×20 = 400
  const r = subtractCutout(SQUARE, [], hole);
  ok(!!r, "resolves");
  ok(approx(r.area, 10000 - 400), "area nets the hole out (9600)", String(r?.area));
  ok(approx(r.perim, 400 + 80), "perimeter ADDS the hole's own boundary (480), not naive subtraction", String(r?.perim));
  ok(r.holes.length === 1, "exactly one hole ring stored");
  ok(closedMetrics(r.outer).area > 0 && r.outer.length >= 4, "outer ring is still a real, non-degenerate polygon");
  // the outer boundary is UNCHANGED (hole stayed fully interior) — same
  // area/perimeter as the pristine square regardless of turf's vertex order
  const outerAlone = closedMetrics(r.outer);
  ok(approx(outerAlone.area, 10000) && approx(outerAlone.perim, 400), "outer ring itself is untouched by an interior hole");
}

console.log("2. subtractCutout — hole touches the condition's edge (a notch, not a floating ring)");
{
  // half inside (x 90..100), half outside (x 100..110) the parent's right edge
  const hole = [[90, 40], [110, 40], [110, 60], [90, 60]];
  const r = subtractCutout(SQUARE, [], hole);
  ok(!!r, "resolves (doesn't bail just because the deduct crosses the boundary)");
  ok(approx(r.area, 10000 - 200), "only the OVERLAPPING 10×20 sliver (200 SF) is actually removed", String(r?.area));
  ok(r.holes.length === 0, "an edge-touching cut bites the OUTER ring — it is not a separate interior hole");
  ok(r.outer.length > SQUARE.length, "the outer ring gained vertices for the notch");
}

console.log("3. subtractCutout — degenerate results bail to null (caller falls back to the legacy path)");
{
  const covers = [[-10, -10], [110, -10], [110, 110], [-10, 110]];
  ok(subtractCutout(SQUARE, [], covers) === null, "a deduct that erases the whole parent → null, not a zero-area shape");
  const bisects = [[-10, 45], [110, 45], [110, 55], [-10, 55]];
  ok(subtractCutout(SQUARE, [], bisects) === null, "a deduct that splits the parent into two pieces (MultiPolygon) → null");
}

console.log("4. subtractCutout — composes against a parent that already carries a hole");
{
  const first = subtractCutout(SQUARE, [], [[10, 10], [20, 10], [20, 20], [10, 20]]);
  const second = subtractCutout(first.outer, first.holes, [[70, 70], [80, 70], [80, 80], [70, 80]]);
  ok(!!second, "a second cut against an already-holed parent still resolves");
  ok(second.holes.length === 2, "both holes present");
  ok(approx(second.area, 10000 - 100 - 100), "both cuts net out of area");
}

console.log("4b. subtractCutout — overlapping second cut never double-deducts the shared area");
{
  const first = subtractCutout(SQUARE, [], [[40, 40], [60, 40], [60, 60], [40, 60]]);   // 400 out
  // second cut overlaps the first hole's right half: 50..70 × 40..60 (400 gross,
  // 200 already inside hole #1) — only the NEW 200 nets out
  const second = subtractCutout(first.outer, first.holes, [[50, 40], [70, 40], [70, 60], [50, 60]]);
  ok(!!second, "overlapping second cut still resolves");
  ok(approx(second.area, 10000 - 400 - 200), "net area drops by the union (600), not the sum (800)", String(second?.area));
  ok(second.holes.length === 1, "the two overlapping cuts merged into ONE hole ring");
  // a cut fully INSIDE an existing hole is a no-op on the parent, not a failure
  const inside = subtractCutout(second.outer, second.holes, [[45, 45], [55, 45], [55, 55], [45, 55]]);
  ok(!!inside && approx(inside.area, second.area), "a cut swallowed by an existing hole resolves with zero net change");
}

console.log("5. findCutoutParent — unique / none / ambiguous");
{
  const hole = [[40, 40], [60, 40], [60, 60], [40, 60]];
  ok(findCutoutParent([{ id: "p1", ringPx: SQUARE }], hole) === "p1", "single touching candidate resolves");
  ok(findCutoutParent([{ id: "far", ringPx: FAR_SQUARE }], hole) === null, "no touching candidate → null (nothing to cut into)");
  ok(findCutoutParent([], hole) === null, "empty candidate list → null");
  ok(findCutoutParent([{ id: "p1", ringPx: SQUARE }, { id: "p2", ringPx: SQUARE }], hole) === null,
    "two candidates both touching → ambiguous, null (caller keeps the independent-shape path)");
  // a deduct that only PARTIALLY overlaps (edge case) still counts as touching
  const edgeHole = [[90, 40], [110, 40], [110, 60], [90, 60]];
  ok(findCutoutParent([{ id: "p1", ringPx: SQUARE }], edgeHole) === "p1", "partial edge overlap still resolves a unique parent");
}

console.log("6. polyWithHolesMetrics — the shared area/perimeter primitive (geometry.js)");
{
  const hole = [[40, 40], [60, 40], [60, 60], [40, 60]];
  const m = polyWithHolesMetrics(SQUARE, [hole]);
  ok(approx(m.area, 9600) && approx(m.perim, 480), "matches subtractCutout's own math");
  const none = polyWithHolesMetrics(SQUARE, []);
  ok(approx(none.area, 10000) && approx(none.perim, 400), "no holes → identical to closedMetrics (no-deduct regression case)");
}

console.log("7. recomposeCutouts — rebuilding a parent after one cut in a chain is deleted");
{
  const h1 = [[10, 10], [20, 10], [20, 20], [10, 20]];   // 100
  const h2 = [[70, 70], [80, 70], [80, 80], [70, 80]];   // 100
  // delete cut #1: pristine base minus the SURVIVING h2 only
  const r = recomposeCutouts(SQUARE, [], [h2]);
  ok(!!r, "rebuild resolves");
  ok(approx(r.area, 10000 - 100), "only the surviving cut nets out (9900)", String(r?.area));
  ok(r.holes.length === 1, "exactly the surviving hole remains");
  // deleting the LAST cut of the chain: zero surviving rings → the base itself
  const none = recomposeCutouts(SQUARE, [], []);
  ok(approx(none.area, 10000) && none.holes.length === 0, "zero surviving cuts → pristine base, fresh metrics");
  // three-cut chain, middle one deleted — both survivors re-subtract in order
  const h3 = [[40, 40], [50, 40], [50, 50], [40, 50]];   // 100
  const r3 = recomposeCutouts(SQUARE, [], [h1, h3]);
  ok(!!r3 && approx(r3.area, 10000 - 200) && r3.holes.length === 2, "middle-of-three delete keeps both survivors");
  // a surviving cut that bisects the base degenerates → null (caller falls
  // back to a plain delete; NEVER restores the pristine base over survivors)
  const bisects = [[-10, 45], [110, 45], [110, 55], [-10, 55]];
  ok(recomposeCutouts(SQUARE, [], [bisects]) === null, "degenerate re-subtract → null, not a guess");
}

console.log("8. eraseFrom — the eraser's per-parent verdicts (cut / erased / refused / untouched)");
{
  const hole = [[40, 40], [60, 40], [60, 60], [40, 60]];
  const cut = eraseFrom(SQUARE, [], hole);
  ok(cut?.kind === "cut" && approx(cut.area, 9600), "interior ring → cut with netted area");
  const covers = [[-10, -10], [110, -10], [110, 110], [-10, 110]];
  ok(eraseFrom(SQUARE, [], covers)?.kind === "erased", "ring covering the parent → erased (delete it), NOT a silent refusal");
  const bisects = [[-10, 45], [110, 45], [110, 55], [-10, 55]];
  ok(eraseFrom(SQUARE, [], bisects)?.kind === "refused", "a splitting cut → refused (parent left untouched)");
  ok(eraseFrom(SQUARE, [], [[500, 500], [510, 500], [510, 510], [500, 510]]) === null, "no touch → null (parent not in the gesture at all)");
  // eraser entirely inside an EXISTING hole nets zero — untouched, not a no-op patch
  const first = subtractCutout(SQUARE, [], [[40, 40], [60, 40], [60, 60], [40, 60]]);
  ok(eraseFrom(first.outer, first.holes, [[45, 45], [55, 45], [55, 55], [45, 55]]) === null, "swallowed by an existing hole → untouched");
}

console.log("9. eraseAcross — one gesture cuts EVERY touched parent (the old ambiguity fallback is gone)");
{
  const LEFT = SQUARE;                                                    // 0..100
  const RIGHT = [[120, 0], [220, 0], [220, 100], [120, 100]];             // 120..220
  const TINY = [[104, 40], [116, 40], [116, 60], [104, 60]];              // sits wholly in the gap band
  const parents = [
    { id: "L", outerPx: LEFT, holesPx: [] },
    { id: "R", outerPx: RIGHT, holesPx: [] },
    { id: "T", outerPx: TINY, holesPx: [] },
  ];
  // one wide eraser band spanning both rooms AND swallowing the tiny shape
  const band = [[80, 30], [160, 30], [160, 70], [80, 70]];
  const hits = eraseAcross(parents, band);
  const by = Object.fromEntries(hits.map((h) => [h.id, h]));
  ok(hits.length === 3, "all three touched parents report");
  ok(by.L?.kind === "cut" && approx(by.L.area, 10000 - 800), "left room notched (20×40 overlap out)", String(by.L?.area));
  ok(by.R?.kind === "cut" && approx(by.R.area, 10000 - 1600), "right room notched too — multi-parent, no overlay fallback", String(by.R?.area));
  ok(by.T?.kind === "erased", "the fully-covered shape is erased outright");
  // parents the ring never reaches simply don't appear
  const far = eraseAcross(parents, [[500, 500], [520, 500], [520, 520], [500, 520]]);
  ok(far.length === 0, "empty space → zero hits (the canvas mints NOTHING)");
}

console.log("10. clipRunOutside — the eraser on an OPEN run (wall tile is a run × height, not a polygon)");
{
  const RUN = [[0, 50], [200, 50]];                                       // a straight 200-px wall run
  // a) bite the tail off
  const tail = clipRunOutside(RUN, [[150, 30], [260, 30], [260, 70], [150, 70]]);
  ok(tail.length === 1 && approx(openLen(tail[0]), 150), "a cut at the end shortens the run to 150", JSON.stringify(tail));
  // b) the middle out — the run continues on the far side, as its own run
  const mid = clipRunOutside(RUN, [[80, 30], [120, 30], [120, 70], [80, 70]]);
  ok(mid.length === 2, "a cut through the middle leaves TWO runs", JSON.stringify(mid));
  ok(approx(openLen(mid[0]), 80) && approx(openLen(mid[1]), 80), "each piece measures what is left of it", JSON.stringify(mid.map(openLen)));
  ok(approx(mid[0][1][0], 80) && approx(mid[1][0][0], 120), "the new ends land ON the eraser's edges, not at the nearest vertex");
  // c) swallowed whole
  ok(clipRunOutside(RUN, [[-10, 30], [210, 30], [210, 70], [-10, 70]]).length === 0, "a ring over the whole run leaves nothing");
  // d) missed entirely — the run comes back untouched, same points
  const miss = clipRunOutside(RUN, [[0, 300], [50, 300], [50, 350], [0, 350]]);
  ok(miss.length === 1 && approx(openLen(miss[0]), 200), "a miss returns the run whole");
  // e) an L-shaped run cut at the corner — the cut crosses TWO segments
  const L = [[0, 0], [100, 0], [100, 100]];
  const corner = clipRunOutside(L, [[80, -20], [120, -20], [120, 20], [80, 20]]);
  ok(corner.length === 2, "cutting a corner out of an L leaves the two legs", JSON.stringify(corner));
  ok(approx(openLen(corner[0]) + openLen(corner[1]), 160), "and 40 px of run came off (80 + 80 of 200)", String(openLen(corner[0]) + openLen(corner[1])));
}

console.log("11. eraseRunFrom / eraseAcross — runs erase alongside areas in ONE gesture");
{
  const RUN = [[0, 50], [200, 50]];
  ok(eraseRunFrom(RUN, [[500, 500], [520, 500], [520, 520], [500, 520]]) === null, "no touch → null, exactly like an area");
  ok(eraseRunFrom(RUN, [[-10, 30], [210, 30], [210, 70], [-10, 70]])?.kind === "erased", "covered outright → erased");
  const cut = eraseRunFrom(RUN, [[80, 30], [120, 30], [120, 70], [80, 70]]);
  ok(cut?.kind === "cut" && cut.runs.length === 2 && approx(cut.len, 160), "a middle cut reports both survivors and the surviving length", String(cut?.len));
  // the mixed gesture: one band over a room AND a wall run
  const hits = eraseAcross([
    { id: "room", outerPx: SQUARE, holesPx: [] },
    { id: "wall", outerPx: [[0, 50], [200, 50]], run: true },
  ], [[40, 30], [60, 30], [60, 70], [40, 70]]);
  const by = Object.fromEntries(hits.map((h) => [h.id, h]));
  ok(hits.length === 2, "both the area and the run are in the gesture");
  ok(by.room?.kind === "cut" && !by.room.run, "the area still subtracts");
  ok(by.wall?.run && by.wall.runs?.length === 2 && approx(by.wall.len, 180), "the run clips — 20 px of wall came out of the middle", String(by.wall?.len));
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
