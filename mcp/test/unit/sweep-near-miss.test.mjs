// A drawn-symbol sweep with no tags: shape-matcher near-misses with a tight rigid fit are placed as pencil, the rest held.
import test from "node:test";
import assert from "node:assert/strict";
import {placeNearMisses} from "../../symbols.js";

const fit = (rms) => ({rotation_deg: 0, scale_x: 1, scale_y: 1, mirrored: true, rms_px: rms, tol_px: 5.8});

test("a mirrored instance matching 87% under a tight fit is placed, flagged as a near miss", () => {
  const row = placeNearMisses({matches: [], withheld: [{at: [1, 1], score: 0.87, transform: fit(1.9), reason: "variant?"}]});
  assert.equal(row.matches.length, 1);
  assert.equal(row.matches[0].near_miss, true);
  assert.equal(row.withheld.length, 0);
});

test("low scores, loose fits, inline motifs and gated holds stay held", () => {
  const withheld = [
    {at: [1, 1], score: 0.76, transform: fit(4.1)},                  // a different fixture at 76%
    {at: [2, 2], score: 0.9, transform: fit(7.0)},                   // fit outside tolerance
    {at: [3, 3], score: 0.91, hold: "inline"},                       // inline-motif score: not comparable
    {at: [4, 4], score: 1.0, transform: fit(2.3), hold: "density"},  // a gate held it
  ];
  const row = placeNearMisses({matches: [], withheld});
  assert.equal(row.matches.length, 0);
  assert.equal(row.withheld.length, 4);
});
