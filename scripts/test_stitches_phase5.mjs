// SPDX-License-Identifier: AGPL-3.0-only — includes code ported from OpenTakeoff (Kentucky AI and contributors); see THIRD-PARTY-NOTICES.md
// Phase 5 additions to lib/stitches.js beyond the ported OpenTakeoff suite: placement matching, the no-scale
// seam check (withheld, never a vacuous pass — a Premium fix), and plain arrays as the backend bridge sends them.
// Run: node scripts/test_stitches_phase5.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { checkSeamLinework, stitchPlacementsMatch, sanitizeStitches, pinnedFiles } from "../frontend/src/lib/stitches.js";

const members = [{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 80, dy: 0 }];
const dims = { A: { w: 100, h: 100 }, B: { w: 100, h: 100 } };

test("placement match ignores the offset origin and member order, not the geometry", () => {
  assert.equal(stitchPlacementsMatch({ members }, { members: [{ key: "B", dx: 90, dy: 5 }, { key: "A", dx: 10, dy: 5 }] }), true);
  assert.equal(stitchPlacementsMatch({ members }, { members: [{ key: "A", dx: 0, dy: 0 }, { key: "B", dx: 81, dy: 0 }] }), false);
  assert.equal(stitchPlacementsMatch({ members }, { members: [{ key: "A", dx: 0, dy: 0 }] }), false);
});

test("a seam check without a scale is withheld, not passed", () => {
  const r = checkSeamLinework(members, dims, { A: [70, 50, 95, 54.5], B: [5, 54.5, 30, 54.5] }, 0);
  const exact = checkSeamLinework(members, dims, { A: [70, 50, 95, 50], B: [5, 50, 30, 50] }, 0);
  assert.equal(exact.passed, false);
  assert.equal(exact.withheld, true);
  assert.ok(exact.withheld_reasons.some((s) => s.includes("No scale")));
  assert.equal(r.passed, false);
});

test("the backend's plain {segs, meta} arrays grade like typed arrays", () => {
  const upp = 1 / 18;
  const typed = checkSeamLinework(members, dims, { A: new Float32Array([70, 50, 95, 50]), B: new Float32Array([5, 50, 30, 50]) }, upp);
  const plain = checkSeamLinework(members, dims, { A: { segs: [70, 50, 95, 50], meta: [0] }, B: { segs: [5, 50, 30, 50], meta: null } }, upp);
  assert.equal(typed.passed, true);
  assert.deepEqual(plain, typed);
  // a curve chord (meta bit 1) never counts as a wall line
  const curve = checkSeamLinework(members, dims, { A: { segs: [70, 50, 95, 50], meta: [1] }, B: { segs: [5, 50, 30, 50], meta: [0] } }, upp);
  assert.equal(curve.sample_count, 0);
  assert.equal(curve.withheld, true);
});

test("sanitize keeps the alignment flag and seam check; pinnedFiles expands members", () => {
  const [st] = sanitizeStitches([{ id: "stitch:x", name: "S", members: [{ key: "a.pdf", dx: 0, dy: 0 }, { key: "b.pdf#2", dx: 9, dy: 0 }], aligned: true, seam_check: { passed: true } }], 4);
  assert.equal(st.aligned, true);
  assert.deepEqual(st.seam_check, { passed: true });
  assert.deepEqual([...pinnedFiles({ keys: ["stitch:x", "c.pdf#3"], stitchById: { "stitch:x": st } })].sort(), ["a.pdf", "b.pdf", "c.pdf"]);
});
