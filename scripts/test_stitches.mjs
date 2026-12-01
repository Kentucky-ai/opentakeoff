// Node tests for the match-line stitching math + hydrate gates
// (lib/stitches.js, ported from OpenTakeoff #161/#200). The load-bearing
// contracts: the sanitize gate can never let a malformed stitch wedge hydrate
// (approvals precedent); offsets always normalize to a (0,0) min corner
// (verts_norm and extent depend on it); the seam split and the geometry merge
// keep hidden ink out of snap/mask inputs. No browser, no pdfjs.
// Run: node scripts/test_stitches.mjs   — exits non-zero on any failure.
import {
  isStitchKey, mintStitchId, sanitizeStitches, normalizeMembers, autoButt,
  stitchExtent, memberBoxes, memberAtPoint, alignMembers, seamClips,
  mergePoints, mergeSegs, stitchAlive, stitchLayoutSig, stitchPagePlan, stitchOfSheets,
} from "../frontend/src/lib/stitches.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const MAX = 4;
const dims = { A: { w: 100, h: 80 }, B: { w: 60, h: 80 }, C: { w: 40, h: 40 } };

console.log("1. keys — prefix discipline and minting");
{
  ok(isStitchKey("stitch:abc") === true, "stitch key recognized");
  ok(isStitchKey("plan.pdf#2") === false, "sheet key rejected");
  ok(isStitchKey(42) === false, "non-string rejected");
  const id = mintStitchId();
  ok(isStitchKey(id) && id.length > "stitch:".length, "minted id carries the prefix");
}

console.log("2. sanitize — the hydrate gate");
{
  ok(eq(sanitizeStitches(undefined, MAX), []), "missing field loads as []");
  ok(eq(sanitizeStitches(null, MAX), []), "null loads as []");
  ok(eq(sanitizeStitches("nope", MAX), []), "non-array loads as []");
  const out = sanitizeStitches([{ id: "stitch:x", name: "L1", members: [
    { key: "a.pdf", dx: 10, dy: 5 }, { key: "a.pdf#2", dx: 110, dy: 5 },
  ], created_at: "2026-08-01T00:00:00Z" }], MAX);
  ok(out.length === 1, "well-formed stitch passes");
  ok(eq(out[0].members, [{ key: "a.pdf", dx: 0, dy: 0 }, { key: "a.pdf#2", dx: 100, dy: 0 }]),
    "offsets normalized to a (0,0) min corner");
  const good = { id: "stitch:ok", name: "ok", members: [{ key: "a", dx: 0, dy: 0 }, { key: "b", dx: 1, dy: 0 }] };
  const gate = sanitizeStitches([
    null, 7, [],
    { id: "not-a-stitch", members: good.members },
    { id: "stitch:one", members: [{ key: "a", dx: 0, dy: 0 }] },
    { id: "stitch:many", members: Array.from({ length: 5 }, (_, i) => ({ key: `k${i}`, dx: i, dy: 0 })) },
    { id: "stitch:nest", members: [{ key: "stitch:inner", dx: 0, dy: 0 }, { key: "b", dx: 1, dy: 0 }] },
    { id: "stitch:dup", members: [{ key: "a", dx: 0, dy: 0 }, { key: "a", dx: 1, dy: 0 }] },
    { id: "stitch:nan", members: [{ key: "a", dx: NaN, dy: 0 }, { key: "b", dx: 1, dy: 0 }] },
    good,
    { ...good },
  ], MAX);
  ok(gate.length === 1 && gate[0].id === "stitch:ok",
    "malformed entries dropped (bad id, <2, >MAX, nesting, dup member, NaN, dup id) without wedging the rest");
  const blank = sanitizeStitches([{ id: "stitch:x", name: "  ", members: good.members }], MAX);
  ok(blank[0].name === "Stitched sheets", "blank name falls back");
}

console.log("3. layout — autoButt, extent, member routing");
{
  ok(eq(autoButt(["A", "B"], dims), [{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 100, dy: 0 }]),
    "autoButt: flush left-to-right, no gap");
  const members = [{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 90, dy: 10 }];
  ok(eq(stitchExtent(members, dims), { w: 150, h: 90 }), "extent bounds placed members");
  const boxes = memberBoxes([{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 90, dy: 0 }], dims);
  ok(memberAtPoint(boxes, 95, 40) === 1, "overlap strip routes to the topmost member");
  ok(memberAtPoint(boxes, 10, 40) === 0, "interior point routes to its member");
  ok(memberAtPoint(boxes, 200, 40) === 1, "off the row routes to the nearest member");
}

console.log("4. align — the two-click joiner");
{
  const members = [{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 100, dy: 0 }];
  const res = alignMembers(members, dims, [95, 40], [105, 42]);
  ok(!res.error, "cross-member align succeeds");
  ok(res.movedKey === "B", "the second-clicked member is the one that moves");
  const b = res.members.find((m) => m.key === "B");
  ok(Math.abs(b.dx - 90) < 1e-9 && Math.abs(b.dy - (-2 - Math.min(0, -2))) < 3,
    "moving member translated so the two points coincide (then re-normalized)");
  const same = alignMembers(members, dims, [10, 40], [20, 40]);
  ok(!!same.error, "both clicks on one member is an error (nothing to join)");
}

console.log("5. seamClips — overlap splits at the midline");
{
  const members = [{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 80, dy: 0 }];
  const clips = seamClips(members, dims);   // A ends 100, B starts 80 → seam 90
  ok(clips[0].x1 === 90 && clips[1].x0 === 90, "horizontal overlap splits at its midline");
  ok(clips[0].x0 === 0 && clips[1].x1 === 140, "outer edges untouched");
  const solo = seamClips([{ key: "A", dx: 0, dy: 0 }], dims);
  ok(solo[0].x1 === 100, "single member: clip = its box");
}

console.log("6. geometry merge — hidden ink stays out of snap/mask inputs");
{
  const clipA = { x0: 0, y0: 0, x1: 90, y1: 80 }, clipB = { x0: 90, y0: 0, x1: 140, y1: 80 };
  const pts = mergePoints([
    { points: [[10, 10], [95, 10]], dx: 0, dy: 0, clip: clipA },   // 95 is past A's seam → dropped
    { points: [[5, 10]], dx: 80, dy: 0, clip: clipB },             // lands at 85 < B's seam → dropped
  ]);
  ok(eq(pts, [[10, 10]]), "points past the seam are excluded per member");
  const merged = mergeSegs([
    { segs: [0, 10, 50, 10], dx: 0, dy: 0, clip: clipA },           // midpoint 25 → kept
    { segs: [85, 10, 99, 10], dx: 0, dy: 0, clip: clipA },          // midpoint 92 past seam → dropped
    { segs: [5, 20, 15, 20], meta: [7], imageArea: 100, dx: 80, dy: 0, clip: clipB },  // midpoint 90 → kept
  ]);
  ok(merged.segs.length === 8, "segment ownership is by midpoint, whole segments only");
  ok(eq([...merged.segs.slice(4)], [85, 20, 95, 20]), "kept segment offset into stitch space");
  ok(merged.meta[1] === 7 && merged.imageArea === 100, "meta bytes and imageArea ride the merge");
}

console.log("7. liveness + layout signature");
{
  const st = { id: "stitch:x", name: "x", members: [{ key: "a.pdf", dx: 0, dy: 0 }, { key: "b.pdf#2", dx: 1, dy: 0 }] };
  ok(stitchAlive(st, new Set(["a.pdf", "b.pdf"])) === true, "alive while every member file survives");
  ok(stitchAlive(st, new Set(["a.pdf"])) === false, "dead once a member file is gone");
  const sig1 = stitchLayoutSig(["stitch:x"], [st]);
  const moved = { ...st, members: [{ key: "a.pdf", dx: 0, dy: 0 }, { key: "b.pdf#2", dx: 2, dy: 0 }] };
  ok(sig1 !== stitchLayoutSig(["stitch:x"], [moved]), "re-aligning changes the signature (render re-keys)");
  ok(stitchLayoutSig(["plain.pdf"], [st]) === "", "plain groups contribute nothing");
}

console.log("8. stitchPagePlan — the marked-set composite layout");
{
  const members = [{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 80, dy: 0 }];
  const plan = stitchPagePlan(members, dims);
  ok(eq(plan.extent, { w: 140, h: 80 }), "extent = composite dims");
  ok(plan.members[0].clip.x1 === 90 && plan.members[1].clip.x0 === 90,
    "member clips carry the same seam rule as the canvas");
}

console.log("9. stitchOfSheets — Stitch on sheets that already have a stitch opens it (sweep-04)");
{
  const have = [{ id: "stitch:a", members: [{ key: "A.pdf", dx: 0, dy: 0 }, { key: "A.pdf#2", dx: 800, dy: 0 }] }];
  ok(stitchOfSheets(have, ["A.pdf#2", "A.pdf"])?.id === "stitch:a", "the same sheets in any order find their stitch");
  ok(stitchOfSheets(have, ["A.pdf", "A.pdf#2", "A.pdf#3"]) === undefined, "a different set is a different stitch");
  ok(stitchOfSheets(have, ["A.pdf", "B.pdf"]) === undefined, "one shared sheet is not the same stitch");
  ok(stitchOfSheets([], ["A.pdf", "A.pdf#2"]) === undefined, "no stitches yet");
}

if (failed) { console.error(`\n${failed} FAILED`); process.exit(1); }
console.log("\nall stitches tests passed");

