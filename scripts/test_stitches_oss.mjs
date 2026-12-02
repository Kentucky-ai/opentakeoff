// SPDX-License-Identifier: AGPL-3.0-only — includes code ported from OpenTakeoff (Kentucky AI and contributors); see THIRD-PARTY-NOTICES.md
// Ported from OpenTakeoff web/test/stitches.test.ts (phase 5). Run: node scripts/test_stitches_oss.mjs
// Match-line stitching math + hydrate gates (lib/stitches.ts, #161 phase 1).
// The load-bearing contracts: the sanitize gate can never let a malformed
// stitch wedge hydrate (approvals precedent); offsets always normalize to a
// (0,0) min corner (verts_norm and extent depend on it); the seam split and
// the geometry merge keep hidden ink out of snap/mask inputs.
import { test } from "node:test";
import assert from "node:assert/strict";
import { isStitchKey, mintStitchId, sanitizeStitches, normalizeMembers, autoButt, stitchExtent, memberBoxes, memberAtPoint, alignMembers, seamClips, mergePoints, mergeSegs, stitchAlive, stitchLayoutSig, stitchPagePlan, memberEmbed, checkSeamLinework, computeMemberInkBounds } from "../frontend/src/lib/stitches.js";
const MAX = 4;
const dims = {
  A: {
    w: 100,
    h: 80
  },
  B: {
    w: 60,
    h: 80
  },
  C: {
    w: 40,
    h: 40
  }
};
test("keys: prefix discipline and minting", () => {
  assert.equal(isStitchKey("stitch:abc"), true);
  assert.equal(isStitchKey("plan.pdf#2"), false);
  assert.equal(isStitchKey(42), false);
  const id = mintStitchId();
  assert.ok(isStitchKey(id) && id.length > "stitch:".length);
});
test("sanitize: old payloads (no field) load as []", () => {
  assert.deepEqual(sanitizeStitches(undefined, MAX), []);
  assert.deepEqual(sanitizeStitches(null, MAX), []);
  assert.deepEqual(sanitizeStitches("nope", MAX), []);
});
test("sanitize: well-formed stitch passes, offsets normalized to (0,0)", () => {
  const out = sanitizeStitches([{
    id: "stitch:x",
    name: "L1",
    members: [{
      key: "a.pdf",
      dx: 10,
      dy: 5
    }, {
      key: "a.pdf#2",
      dx: 110,
      dy: 5
    }],
    created_at: "2026-08-01T00:00:00Z"
  }], MAX);
  assert.equal(out.length, 1);
  assert.deepEqual(out[0].members, [{
    key: "a.pdf",
    dx: 0,
    dy: 0
  }, {
    key: "a.pdf#2",
    dx: 100,
    dy: 0
  }]);
  assert.equal(out[0].created_at, "2026-08-01T00:00:00Z");
});
test("sanitize: drops malformed entries without wedging the rest", () => {
  const good = {
    id: "stitch:ok",
    name: "ok",
    members: [{
      key: "a",
      dx: 0,
      dy: 0
    }, {
      key: "b",
      dx: 1,
      dy: 0
    }]
  };
  const out = sanitizeStitches([
    null,
    7,
    [],
    {
      id: "not-a-stitch",
      members: good.members
    },
    {
      id: "stitch:one",
      members: [{
        key: "a",
        dx: 0,
        dy: 0
      }]
    },
    {
      id: "stitch:many",
      members: Array.from({ length: 5 }, (_, i) => ({
        key: `k${i}`,
        dx: i,
        dy: 0
      }))
    },
    {
      id: "stitch:nest",
      members: [{
        key: "stitch:inner",
        dx: 0,
        dy: 0
      }, {
        key: "b",
        dx: 1,
        dy: 0
      }]
    },
    {
      id: "stitch:dup",
      members: [{
        key: "a",
        dx: 0,
        dy: 0
      }, {
        key: "a",
        dx: 1,
        dy: 0
      }]
    },
    {
      id: "stitch:nan",
      members: [{
        key: "a",
        dx: NaN,
        dy: 0
      }, {
        key: "b",
        dx: 1,
        dy: 0
      }]
    },
    good,
    { ...good }
  ], MAX);
  assert.equal(out.length, 1);
  assert.equal(out[0].id, "stitch:ok");
});
test("sanitize: blank name falls back", () => {
  const out = sanitizeStitches([{
    id: "stitch:x",
    name: "  ",
    members: [{
      key: "a",
      dx: 0,
      dy: 0
    }, {
      key: "b",
      dx: 1,
      dy: 0
    }]
  }], MAX);
  assert.equal(out[0].name, "Stitched sheets");
});
test("normalizeMembers: no-op when already at origin (same content)", () => {
  const m = [{
    key: "a",
    dx: 0,
    dy: 0
  }, {
    key: "b",
    dx: 5,
    dy: 2
  }];
  assert.deepEqual(normalizeMembers(m), m);
});
test("autoButt: flush left-to-right, no gap", () => {
  assert.deepEqual(autoButt(["A", "B"], dims), [{
    key: "A",
    dx: 0,
    dy: 0
  }, {
    key: "B",
    dx: 100,
    dy: 0
  }]);
});
test("extent: bounding box over placed members", () => {
  const members = [{
    key: "A",
    dx: 0,
    dy: 0
  }, {
    key: "B",
    dx: 90,
    dy: 10
  }];
  assert.deepEqual(stitchExtent(members, dims), {
    w: 150,
    h: 90
  });
});
test("memberAtPoint: topmost wins inside overlap, nearest outside all", () => {
  const boxes = memberBoxes([{
    key: "A",
    dx: 0,
    dy: 0
  }, {
    key: "B",
    dx: 90,
    dy: 0
  }], dims);
  assert.equal(memberAtPoint(boxes, 95, 40), 1);
  assert.equal(memberAtPoint(boxes, 10, 40), 0);
  assert.equal(memberAtPoint(boxes, 200, 40), 1);
});
test("alignMembers: second click's member translates onto the anchor, then normalizes", () => {
  const members = [{
    key: "A",
    dx: 0,
    dy: 0
  }, {
    key: "B",
    dx: 100,
    dy: 0
  }];
  // match point: (98, 40) on A ≡ (105, 44) on B → B moves by (-7, -4)
  const r = alignMembers(members, dims, [98, 40], [105, 44]);
  assert.ok("members" in r);
  assert.equal(r.movedKey, "B");
  assert.deepEqual(r.members, [{
    key: "A",
    dx: 0,
    dy: 4
  }, {
    key: "B",
    dx: 93,
    dy: 0
  }]);
});
test("alignMembers: both clicks on one member is an error", () => {
  const members = [{
    key: "A",
    dx: 0,
    dy: 0
  }, {
    key: "B",
    dx: 100,
    dy: 0
  }];
  const r = alignMembers(members, dims, [10, 10], [20, 20]);
  assert.ok("error" in r);
});
test("seamClips: horizontal overlap splits at the midline", () => {
  const members = [{
    key: "A",
    dx: 0,
    dy: 0
  }, {
    key: "B",
    dx: 80,
    dy: 0
  }];
  const clips = seamClips(members, dims);
  assert.equal(clips[0].x1, 90);
  assert.equal(clips[1].x0, 90);
  assert.equal(clips[0].x0, 0);
  assert.equal(clips[1].x1, 140);
});
test("seamClips: butt fit (no overlap) leaves full boxes", () => {
  const clips = seamClips(autoButt(["A", "B"], dims), dims);
  assert.deepEqual(clips[0], {
    x0: 0,
    y0: 0,
    x1: 100,
    y1: 80
  });
  assert.deepEqual(clips[1], {
    x0: 100,
    y0: 0,
    x1: 160,
    y1: 80
  });
});
test("seamClips: vertical chains split on y", () => {
  const members = [{
    key: "A",
    dx: 0,
    dy: 0
  }, {
    key: "C",
    dx: 0,
    dy: 60
  }];
  const clips = seamClips(members, dims);
  assert.equal(clips[0].y1, 70);
  assert.equal(clips[1].y0, 70);
});
test("mergePoints: offsets into stitch space, drops hidden (clipped-out) endpoints", () => {
  const clip = {
    x0: 0,
    y0: 0,
    x1: 90,
    y1: 80
  };
  const pts = mergePoints([{
    points: [[10, 10], [95, 10]],
    dx: 0,
    dy: 0,
    clip
  }]);
  assert.deepEqual(pts, [[10, 10]]);
});
test("mergeSegs: midpoint ownership — kept whole, never cut (hatch row spans survive)", () => {
  // A's row [0..100] (mid 50 ∈ A's box) rides whole even though it pokes past
  // the seam at 90; B's copy of the same strip [80..140]→ stage (mid 110 ∈ B's
  // box) also rides whole. Neither is cut — the classifier sees true spans.
  const A = {
    segs: [
      0,
      5,
      100,
      5
    ],
    meta: [7],
    imageArea: 50,
    dx: 0,
    dy: 0,
    clip: {
      x0: 0,
      y0: 0,
      x1: 90,
      y1: 80
    }
  };
  const B = {
    segs: [
      0,
      5,
      60,
      5
    ],
    meta: [3],
    imageArea: 25,
    dx: 80,
    dy: 0,
    clip: {
      x0: 90,
      y0: 0,
      x1: 140,
      y1: 80
    }
  };
  const m = mergeSegs([A, B]);
  assert.deepEqual(m.segs, [
    0,
    5,
    100,
    5,
    80,
    5,
    140,
    5
  ]);
  assert.deepEqual([...m.meta], [7, 3]);
  assert.equal(m.imageArea, 75);
});
test("mergeSegs: hidden phantom content (midpoint past the seam) is excluded exactly once", () => {
  // The same physical wall drawn by BOTH members (a cropbox-split set): L's
  // copy has its stage midpoint in R's territory → dropped from L, kept by R.
  const wallOnL = {
    segs: [
      3e3,
      10,
      3100,
      10
    ],
    meta: [1],
    imageArea: 0,
    dx: 0,
    dy: 0,
    clip: {
      x0: 0,
      y0: 0,
      x1: 3024,
      y1: 100
    }
  };
  const wallOnR = {
    segs: [
      278.5,
      10,
      378.5,
      10
    ],
    meta: [1],
    imageArea: 0,
    dx: 2721.5,
    dy: 0,
    clip: {
      x0: 3024,
      y0: 0,
      x1: 6048,
      y1: 100
    }
  };
  const m = mergeSegs([wallOnL, wallOnR]);
  assert.equal(m.segs.length, 4);
  assert.deepEqual(m.segs, [
    3e3,
    10,
    3100,
    10
  ]);
});
test("stitchAlive: every member's FILE must remain in the working set", () => {
  const st = {
    id: "stitch:x",
    name: "x",
    members: [{
      key: "a.pdf",
      dx: 0,
      dy: 0
    }, {
      key: "a.pdf#2",
      dx: 1,
      dy: 0
    }]
  };
  assert.equal(stitchAlive(st, new Set(["a.pdf"])), true);
  assert.equal(stitchAlive(st, new Set(["b.pdf"])), false);
});
test("stitchLayoutSig: re-keys on offset changes, ignores non-stitch keys", () => {
  const st = [{
    id: "stitch:x",
    name: "x",
    members: [{
      key: "a",
      dx: 0,
      dy: 0
    }, {
      key: "b",
      dx: 10,
      dy: 0
    }]
  }];
  const s1 = stitchLayoutSig(["stitch:x", "plan.pdf"], st);
  const s2 = stitchLayoutSig(["stitch:x"], [{
    ...st[0],
    members: [{
      key: "a",
      dx: 0,
      dy: 0
    }, {
      key: "b",
      dx: 12,
      dy: 0
    }]
  }]);
  assert.notEqual(s1, s2);
  assert.equal(stitchLayoutSig(["plan.pdf"], st), "");
});
// ── marked-set composite page (#200) ────────────────────────────────────────
test("stitchPagePlan: extent + seam-clipped member boxes in one plan", () => {
  // A and B overlap 20px along x — the seam splits the overlap at its midline
  const members = [{
    key: "A",
    dx: 0,
    dy: 0
  }, {
    key: "B",
    dx: 80,
    dy: 0
  }];
  const { extent, members: plan } = stitchPagePlan(members, dims);
  assert.deepEqual(extent, {
    w: 140,
    h: 80
  });
  assert.equal(plan.length, 2);
  assert.deepEqual(plan[0], {
    key: "A",
    dx: 0,
    dy: 0,
    clip: {
      x0: 0,
      y0: 0,
      x1: 90,
      y1: 80
    }
  });
  assert.deepEqual(plan[1], {
    key: "B",
    dx: 80,
    dy: 0,
    clip: {
      x0: 90,
      y0: 0,
      x1: 140,
      y1: 80
    }
  });
});
test("memberEmbed: matrix agrees with the definition for an unrotated page", () => {
  // pdf.js viewport transform at scale 2, unrotated page 300×200pt:
  // vx = 2·ux, vy = 2·(200 − uy) → T = [2, 0, 0, −2, 0, 400]
  const T = [
    2,
    0,
    0,
    -2,
    0,
    400
  ];
  const m = {
    dx: 80,
    dy: 10,
    clip: {
      x0: 90,
      y0: 10,
      x1: 300,
      y1: 170
    }
  };
  const pageH = 250;
  const { bbox, matrix } = memberEmbed(T, m, pageH, 2);
  const [a, b, c, d, e, f] = matrix;
  const map = (ux, uy) => [a * ux + c * uy + e, b * ux + d * uy + f];
  // definition: page point = [(T(u).x + dx)/RS, pageH − (T(u).y + dy)/RS]
  const want = (ux, uy) => [(2 * ux + m.dx) / 2, pageH - (2 * (200 - uy) + m.dy) / 2];
  for (const [ux, uy] of [
    [0, 0],
    [300, 200],
    [123.4, 56.7]
  ]) {
    const got = map(ux, uy), w = want(ux, uy);
    assert.ok(Math.abs(got[0] - w[0]) < 1e-9 && Math.abs(got[1] - w[1]) < 1e-9, `${ux},${uy}: ${got} vs ${w}`);
  }
  // bbox: the seam box mapped back to user space — member-local visual px
  // (clip − offset) through T⁻¹: x0v=10 → ux=5, y span [0,160]v → uy [120,200]
  assert.deepEqual(bbox, {
    left: 5,
    bottom: 120,
    right: 110,
    top: 200
  });
});
test("memberEmbed: holds for a rotated (b,c ≠ 0) viewport transform", () => {
  // a 90°-rotated page's transform shape: vx = s·uy, vy = s·ux (one of the
  // quarter-turn forms) — the algebra must hold with a=d=0
  const s = 2, T = [
    0,
    s,
    s,
    0,
    0,
    0
  ];
  const m = {
    dx: 40,
    dy: 20,
    clip: {
      x0: 40,
      y0: 20,
      x1: 140,
      y1: 220
    }
  };
  const pageH = 300;
  const { bbox, matrix } = memberEmbed(T, m, pageH, s);
  const [a, b, c, d, e, f] = matrix;
  const map = (ux, uy) => [a * ux + c * uy + e, b * ux + d * uy + f];
  const want = (ux, uy) => [(s * uy + m.dx) / s, pageH - (s * ux + m.dy) / s];
  for (const [ux, uy] of [
    [0, 0],
    [70, 30],
    [12.5, 99]
  ]) {
    const got = map(ux, uy), w = want(ux, uy);
    assert.ok(Math.abs(got[0] - w[0]) < 1e-9 && Math.abs(got[1] - w[1]) < 1e-9, `${ux},${uy}: ${got} vs ${w}`);
  }
  // clip corners through T⁻¹: v=(0..100, 0..200) local → u=(v.y/s, v.x/s)
  assert.deepEqual(bbox, {
    left: 0,
    bottom: 0,
    right: 100,
    top: 50
  });
});
test("checkSeamLinework: collinear alignment, offsets, and rotation gates", () => {
  const members = [{
    key: "A",
    dx: 0,
    dy: 0
  }, {
    key: "B",
    dx: 80,
    dy: 0
  }];
  const testDims = {
    A: {
      w: 100,
      h: 100
    },
    B: {
      w: 100,
      h: 100
    }
  };
  const upp = .05555555555555555;
  // 1. Clean alignment
  const segsA = new Float32Array([
    70,
    50,
    95,
    50
  ]);
  const segsB = new Float32Array([
    5,
    50,
    30,
    50
  ]);
  const exact = checkSeamLinework(members, testDims, {
    A: segsA,
    B: segsB
  }, upp);
  assert.equal(exact.passed, true);
  assert.equal(exact.withheld, false);
  assert.equal(exact.max_in, 0);
  assert.equal(exact.median_in, 0);
  assert.equal(exact.leftover_rotation_deg, 0);
  assert.equal(exact.sample_count, 1);
  assert.equal(exact.withheld_reasons.length, 0);
  // 2. 3" displacement (4.5 px) -> withheld (exceeds 0.50" tolerance)
  const segsB_off = new Float32Array([
    5,
    54.5,
    30,
    54.5
  ]);
  const off = checkSeamLinework(members, testDims, {
    A: segsA,
    B: segsB_off
  }, upp);
  assert.equal(off.passed, false);
  assert.equal(off.withheld, true);
  assert.equal(off.max_in, 3);
  assert.equal(off.median_in, 3);
  assert.ok(off.withheld_reasons[0].includes("exceeds 0.50\" tolerance"));
  assert.equal(off.discrepancies.length, 1);
  assert.equal(off.discrepancies[0].at[0], 90);
  // 3. Rotation > 0.25 deg -> withheld
  // 25 px run with 2 px rise = atan2(2, 25) = ~4.57 degrees
  const segsB_rot = new Float32Array([
    5,
    50,
    30,
    52
  ]);
  const rot = checkSeamLinework(members, testDims, {
    A: segsA,
    B: segsB_rot
  }, upp);
  assert.equal(rot.passed, false);
  assert.equal(rot.withheld, true);
  assert.ok(rot.leftover_rotation_deg > .25);
  assert.ok(rot.withheld_reasons.some((r) => r.includes("Leftover rotation")));
  // 4. One wall 6" off among 25+ aligned walls -> true max_in catches it while p95_in/median_in stay 0
  const mTopBottom = [{
    key: "A",
    dx: 0,
    dy: 0
  }, {
    key: "B",
    dx: 0,
    dy: 150
  }];
  const dimsTopBottom = {
    A: {
      w: 1500,
      h: 300
    },
    B: {
      w: 1500,
      h: 300
    }
  };
  const segA25 = [];
  const segB25 = [];
  for (let i = 0; i < 25; i++) {
    const x = 100 + i * 35;
    segA25.push(x, 190, x, 260);
    segB25.push(x, 40, x, 110);
  }
  segA25.push(1200, 190, 1200, 260);
  segB25.push(1209, 40, 1209, 110);
  const singleOff = checkSeamLinework(mTopBottom, dimsTopBottom, {
    A: new Float32Array(segA25),
    B: new Float32Array(segB25)
  }, upp);
  assert.equal(singleOff.sample_count, 26);
  assert.equal(singleOff.median_in, 0);
  assert.equal(singleOff.p95_in, 0);
  assert.equal(singleOff.max_in, 6);
  assert.equal(singleOff.passed, false);
  assert.equal(singleOff.withheld, true);
  assert.ok(singleOff.withheld_reasons.some((r) => r.includes("max 6.00\"") && r.includes("exceeds 0.50\"")));
  // 5. Zero matched lines across seam -> passed: false, withheld: true, explicit message
  const zeroMatched = checkSeamLinework(members, testDims, {
    A: new Float32Array(),
    B: new Float32Array()
  }, upp);
  assert.equal(zeroMatched.sample_count, 0);
  assert.equal(zeroMatched.passed, false);
  assert.equal(zeroMatched.withheld, true);
  assert.ok(zeroMatched.withheld_reasons.some((r) => r.includes("No linework crossed the seam")));
  // 6. 3-member stitch: seam 1 aligned, seam 2 has 0 crossing lines -> withheld on missing seam 2
  const mThree = [
    {
      key: "A",
      dx: 0,
      dy: 0
    },
    {
      key: "B",
      dx: 80,
      dy: 0
    },
    {
      key: "C",
      dx: 180,
      dy: 0
    }
  ];
  const dimsThree = {
    A: {
      w: 100,
      h: 100
    },
    B: {
      w: 120,
      h: 100
    },
    C: {
      w: 100,
      h: 100
    }
  };
  const multi = checkSeamLinework(mThree, dimsThree, {
    A: new Float32Array([
      70,
      50,
      95,
      50
    ]),
    B: new Float32Array([
      -10,
      50,
      15,
      50
    ]),
    C: new Float32Array()
  }, upp);
  assert.equal(multi.passed, false);
  assert.equal(multi.withheld, true);
  assert.ok(multi.withheld_reasons.some((r) => r.includes("seam 2") && r.includes("B") && r.includes("C")));
});
test("mergeSegs: preserves optional lum, layerOf/layerIds, and remaps subpaths across seam clips", () => {
  const m1Subpaths = [{
    i0: 0,
    i1: 2,
    x0: 10,
    y0: 10,
    x1: 90,
    y1: 10,
    closed: true,
    flags: 0,
    fillLum: 0
  }, {
    i0: 2,
    i1: 4,
    x0: 95,
    y0: 20,
    x1: 120,
    y1: 20,
    closed: true,
    flags: 0,
    fillLum: 128
  }];
  const merged = mergeSegs([{
    segs: [
      10,
      10,
      50,
      10,
      50,
      10,
      90,
      10,
      95,
      20,
      105,
      20,
      105,
      20,
      120,
      20
    ],
    meta: [
      1,
      2,
      3,
      4
    ],
    lum: [
      0,
      50,
      100,
      150
    ],
    layerOf: [
      0,
      1,
      0,
      -1
    ],
    layerIds: ["walls", "grid"],
    subpaths: m1Subpaths,
    imageArea: 10,
    dx: 0,
    dy: 0,
    clip: {
      x0: 0,
      y0: 0,
      x1: 100,
      y1: 100
    }
  }, {
    segs: [
      20,
      30,
      40,
      30
    ],
    meta: [5],
    lum: [200],
    layerOf: [0],
    layerIds: ["walls"],
    subpaths: [{
      i0: 0,
      i1: 1,
      x0: 20,
      y0: 30,
      x1: 40,
      y1: 30,
      closed: false,
      flags: 0,
      fillLum: 0
    }],
    imageArea: 5,
    dx: 100,
    dy: 0,
    clip: {
      x0: 100,
      y0: 0,
      x1: 200,
      y1: 100
    }
  }]);
  assert.equal(merged.segs.length >> 2, 4);
  assert.deepEqual(Array.from(merged.lum), [
    0,
    50,
    100,
    200
  ]);
  assert.deepEqual(merged.layerIds, ["walls", "grid"]);
  assert.deepEqual(Array.from(merged.layerOf), [
    0,
    1,
    0,
    0
  ]);
  assert.equal(merged.subpaths.length, 3);
  assert.equal(merged.subpaths[0].i0, 0);
  assert.equal(merged.subpaths[0].i1, 2);
  assert.equal(merged.subpaths[0].closed, true);
  // Clipped second subpath only kept 1 of 2 segments -> marked unclosed
  assert.equal(merged.subpaths[1].i0, 2);
  assert.equal(merged.subpaths[1].i1, 3);
  assert.equal(merged.subpaths[1].closed, false);
  // Second member subpath translated +100 px in x
  assert.equal(merged.subpaths[2].i0, 3);
  assert.equal(merged.subpaths[2].i1, 4);
  assert.equal(merged.subpaths[2].x0, 120);
  assert.equal(merged.subpaths[2].x1, 140);
});

// ── #642 (OpenTakeoff PR #652): match lines held out of wall pairing; the seam
// sits where the linework meets ────────────────────────────────────────────
test("seamClips: explicit seams override default page overlap midline (#642)", () => {
  const members = [{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 80, dy: 0 }];
  const testDims = { A: { w: 100, h: 80 }, B: { w: 60, h: 80 } };
  // Default midpoint would be (80 + 100) / 2 = 90; explicit seam: 85
  const clips = seamClips(members, testDims, [85]);
  assert.equal(clips[0].x1, 85);
  assert.equal(clips[1].x0, 85);
  // the same through the options form, and through the page plan the marked set uses
  assert.equal(seamClips(members, testDims, { seams: [85] })[0].x1, 85);
  assert.equal(stitchPagePlan(members, testDims, { seams: [85] }).members[1].clip.x0, 85);
});

test("seamClips: inkBounds shifts seam to match line when sheet B draws nothing left of match line (#642)", () => {
  // A: [0..5000], B: [2050..7050]; page overlap [2050..5000], midline 3525.
  // B draws nothing left of its match line at local x 1200 (stitch 3250); A draws up to 3300.
  const members = [{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 2050, dy: 0 }];
  const testDims = { A: { w: 5000, h: 3000 }, B: { w: 5000, h: 3000 } };
  const inkBounds = { A: { x0: 200, y0: 200, x1: 3300, y1: 2800 }, B: { x0: 1200, y0: 200, x1: 4800, y1: 2800 } };
  const clips = seamClips(members, testDims, { inkBounds });
  assert.ok(clips[0].x1 <= 3300);
  assert.ok(clips[1].x0 >= 3250);
  assert.equal(clips[0].x1, clips[1].x0);
  // no ink bounds → the midline, exactly as before
  assert.equal(seamClips(members, testDims)[0].x1, 3525);
});

test("seamClips: a seam is always kept inside the page overlap; null / NaN seams fall back (#642)", () => {
  const members = [{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 80, dy: 0 }];
  const testDims = { A: { w: 100, h: 80 }, B: { w: 60, h: 80 } };
  assert.equal(seamClips(members, testDims, [10])[0].x1, 80);       // clamped up to the overlap's start
  assert.equal(seamClips(members, testDims, [500])[1].x0, 100);     // clamped down to its end
  for (const bad of [[null], [NaN], [Infinity], ["85"], []]) assert.equal(seamClips(members, testDims, bad)[0].x1, 90);
  // butt fit: nothing to split whatever the seam says
  const butt = autoButt(["A", "B"], dims);
  assert.deepEqual(seamClips(butt, dims, [50]), memberBoxes(butt, dims));
  // vertical chain uses y
  const v = [{ key: "A", dx: 0, dy: 0 }, { key: "C", dx: 0, dy: 70 }];
  const vd = { A: { w: 100, h: 80 }, C: { w: 100, h: 40 } };
  assert.equal(seamClips(v, vd, [74])[0].y1, 74);
  assert.equal(seamClips(v, vd, [74])[1].y0, 74);
});

test("computeMemberInkBounds: page-margin borders ignored, all-margin sheets fall back, empty members absent (#642)", () => {
  const d = { A: { w: 1000, h: 800 }, B: { w: 1000, h: 800 } };
  const border = [5, 5, 995, 5, 995, 5, 995, 795, 995, 795, 5, 795, 5, 795, 5, 5];
  const b = computeMemberInkBounds({ A: { segs: [...border, 200, 300, 600, 300] }, B: border, C: [] }, d);
  assert.deepEqual(b.A, { x0: 200, y0: 300, x1: 600, y1: 300 });
  assert.deepEqual(b.B, { x0: 5, y0: 5, x1: 995, y1: 795 });        // only margin ink: the border itself
  assert.equal(b.C, undefined);
  assert.deepEqual(computeMemberInkBounds({ A: [1, 2, NaN, 4, 10, 20, 30, 40] }, {}).A, { x0: 10, y0: 20, x1: 30, y1: 40 });
});

test("checkSeamLinework: match line graphic parallel to seam (with no counterpart or shifted 54 px along seam) is excluded from wall pairing (#642)", () => {
  const members = [{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 80, dy: 0 }];
  const testDims = { A: { w: 100, h: 100 }, B: { w: 100, h: 100 } };
  const upp = 0.05555555555555555; // 1/8" = 1'-0"
  const segsA = [
    70, 50, 95, 50, // crossing wall (matches B at 5, 50)
    90, 10, 90, 90, // match line graphic on Sheet A: length 80
  ];
  const segsB = [
    5, 50, 30, 50, // crossing wall (exact alignment with A's crossing wall)
    12, 64, 12, 94, // line on Sheet B: length 30, shifted 54 px along the seam in Y
  ];
  const result = checkSeamLinework(members, testDims, { A: new Float32Array(segsA), B: new Float32Array(segsB) }, upp);
  assert.equal(result.passed, true);
  assert.equal(result.withheld, false);
  assert.equal(result.max_in, 0); // only the real crossing wall paired
  assert.equal(result.sample_count, 1);
  assert.ok(Array.isArray(result.seam_coords));
  assert.equal(result.seam_coords.length, 1);
  assert.ok(result.seam_coords[0] >= 80 && result.seam_coords[0] <= 100, `seam inside the overlap (${result.seam_coords[0]})`);
});

test("checkSeamLinework: genuine displaced wall parallel to seam is detected and withheld (#642)", () => {
  const members = [{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 80, dy: 0 }];
  const testDims = { A: { w: 100, h: 100 }, B: { w: 100, h: 100 } };
  const upp = 0.05555555555555555; // 1.5 px = 1 inch
  const segsA = [70, 50, 95, 50, 90, 20, 90, 80];
  const segsB = [5, 50, 30, 50, 14.5, 20, 14.5, 80];   // +80 = 94.5: 4.5 px = 3" off
  const result = checkSeamLinework(members, testDims, { A: new Float32Array(segsA), B: new Float32Array(segsB) }, upp);
  assert.equal(result.passed, false);
  assert.equal(result.withheld, true);
  assert.equal(result.max_in, 3);
  assert.ok(result.withheld_reasons[0].includes('exceeds 0.50" tolerance'));
});

test("checkSeamLinework: seam_coords falls back to page overlap midline when a member has no linework (#642)", () => {
  const members = [{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 80, dy: 0 }];
  const testDims = { A: { w: 100, h: 100 }, B: { w: 100, h: 100 } };
  const result = checkSeamLinework(members, testDims, { A: new Float32Array([10, 10, 50, 10]) }, 0.05555555555555555);
  assert.equal(result.passed, false);
  assert.equal(result.withheld, true);
  assert.deepEqual(result.seam_coords, [90]);
  // a single member has no joint: no seams
  assert.deepEqual(checkSeamLinework([members[0]], testDims, {}, 0.05).seam_coords, []);
});

test("checkSeamLinework: an explicit seam stands, and grades the joint drawn there (#642)", () => {
  const members = [{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 80, dy: 0 }];
  const testDims = { A: { w: 100, h: 100 }, B: { w: 100, h: 100 } };
  const segs = { A: new Float32Array([70, 50, 95, 50]), B: new Float32Array([5, 50, 30, 50]) };
  assert.deepEqual(checkSeamLinework(members, testDims, segs, 0.0555, { seam_coord: 86 }).seam_coords, [86]);
  assert.deepEqual(checkSeamLinework(members, testDims, segs, 0.0555, { seams: [93] }).seam_coords, [93]);
});

test("checkSeamLinework: periodic dashes (grid lines) never pair (#642)", () => {
  const members = [{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 80, dy: 0 }];
  const testDims = { A: { w: 100, h: 200 }, B: { w: 100, h: 200 } };
  // a crossing wall, plus a dashed grid line along the seam whose dashes are shifted 2 px on B
  const dashesA = [], dashesB = [];
  for (let y = 20; y < 180; y += 30) { dashesA.push(90, y, 90, y + 12); dashesB.push(10, y + 2, 10, y + 14); }
  const r = checkSeamLinework(members, testDims, { A: [70, 100, 95, 100, ...dashesA], B: [5, 100, 30, 100, ...dashesB] }, 0.0555);
  assert.equal(r.sample_count, 1);
  assert.equal(r.max_in, 0);
  assert.equal(r.passed, true);
});

test("sanitizeStitches keeps a valid seams list and drops anything else (#642)", () => {
  const base = { id: "stitch:s", name: "S", members: [{ key: "a.pdf", dx: 0, dy: 0 }, { key: "b.pdf", dx: 90, dy: 0 }] };
  assert.deepEqual(sanitizeStitches([{ ...base, seams: [95.5] }], MAX)[0].seams, [95.5]);
  assert.deepEqual(sanitizeStitches([{ ...base, seams: [null] }], MAX)[0].seams, [null]);
  for (const bad of [[], [1, 2], ["95"], [NaN], [Infinity], "95", 95, null, { 0: 95 }]) {
    const out = sanitizeStitches([{ ...base, seams: bad }], MAX);
    assert.equal(out.length, 1, "a bad seams value never drops the stitch");
    assert.equal("seams" in out[0], false, `seams ${JSON.stringify(bad)} dropped`);
  }
});

test("stitchLayoutSig re-keys the render when the seam moves (#642)", () => {
  const st = { id: "stitch:x", members: [{ key: "a.pdf", dx: 0, dy: 0 }, { key: "b.pdf", dx: 90, dy: 0 }] };
  const a = stitchLayoutSig(["stitch:x"], [st]);
  const b = stitchLayoutSig(["stitch:x"], [{ ...st, seams: [95] }]);
  const c = stitchLayoutSig(["stitch:x"], [{ ...st, seams: [96] }]);
  assert.notEqual(a, b);
  assert.notEqual(b, c);
});

test("checkSeamLinework: on a large page overlap the verified seam sits where the linework meets, hiding no ink (#642)", () => {
  // A and B are 400 px sheets, B placed at 150: the pages overlap on [150, 400], midline 275.
  // A draws its walls up to the match line at 200 and a cross wall at 205 that B draws too;
  // B draws nothing left of the match line.
  const members = [{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 150, dy: 0 }];
  const testDims = { A: { w: 400, h: 300 }, B: { w: 400, h: 300 } };
  const A = [], B = [];
  for (const y of [60, 120, 180, 240]) { A.push(40, y, 200, y); B.push(50, y, 230, y); }
  A.push(205, 40, 205, 260); B.push(55, 40, 55, 260);
  const r = checkSeamLinework(members, testDims, { A, B }, 1 / 18);
  assert.equal(r.passed, true, r.note);
  assert.deepEqual(r.seam_coords, [200]);
  const clips = seamClips(members, testDims, r.seam_coords);
  assert.equal(clips[0].x1, 200);
  assert.equal(clips[1].x0, 200);
  // the old rule split at 275 and covered B's walls on [200, 275] with A's empty paper
  assert.equal(seamClips(members, testDims)[0].x1, 275);
});
