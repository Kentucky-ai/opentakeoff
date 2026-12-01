// mcp/vectors.js distillRuns — the wall-run distiller behind get_sheet_vectors.
//
// THE FIXTURE HERE IS THE TWIN PIN: backend/tests/test_assistant_tools.py runs the
// SAME synthetic room through agent_tools._view_sheet_vectors and asserts the SAME
// rows. If one side changes shape, both tests change in the same commit or the
// surfaces have forked. page 1000x800 pt, ft_per_pt 0.1 (10 pt per foot).
import { strict as assert } from "node:assert";
import { distillRuns } from "../mcp/vectors.js";

const FIXTURE = {
  sheet: "A-101.pdf#1",
  crop: [0, 0, 1, 1],
  page_pt: [1000, 800],
  ft_per_pt: 0.1,
  units_per_px: 0.05,
  truncated: false,
  // flat normalized segs — see each row's comment for the pt-space reading
  segs: [
    0.1, 0.2, 0.2, 0.2,      // h top, piece 1 (y=160pt, x 100→200)
    0.2, 0.2, 0.3, 0.2,      // h top, piece 2 (collinear — must MERGE with piece 1)
    0.1, 0.4, 0.3, 0.4,      // h bottom (y=320pt, x 100→300, 200pt = 20.0 ft)
    0.1, 0.2, 0.1, 0.4,      // v left  (x=100pt, y 160→320, 160pt = 16.0 ft)
    0.3, 0.2, 0.3, 0.4,      // v right
    0.15, 0.25, 0.15, 0.35,  // hairline hatch (w 0.24 — dropped at min_width_pt .5)
    0.12, 0.2, 0.125, 0.2,   // 5-pt tick (dropped: < 1 ft)
    0.1, 0.2, 0.2, 0.3,      // diagonal (100x80pt → 128.1pt = 12.8 ft)
    0.5, 0.5, 0.6, 0.5,      // curve chunk (flag 1 — counted, not merged)
    0.7, 0.5, 0.8, 0.5,      // fill-only (flag 4 — an unpaired fill edge: dropped_nonstroke)
  ],
  flags: [0, 0, 0, 0, 0, 0, 0, 0, 1, 4],
  widths: [0.96, 0.96, 0.96, 0.96, 0.96, 0.24, 0.96, 0.96, 0.96, 0.96],
};

const out = distillRuns(FIXTURE, { min_width_pt: 0.5 });

// collinear pieces merged; every coordinate is the endpoint's own value
assert.equal(out.runs, [
  "h,0.20000,0.10000,0.30000,20.0,0.96",
  "h,0.40000,0.10000,0.30000,20.0,0.96",
  "v,0.10000,0.20000,0.40000,16.0,0.96",
  "v,0.30000,0.20000,0.40000,16.0,0.96",
].join("\n"));
assert.equal(out.diagonals, "0.10000,0.20000,0.20000,0.30000,12.8,0.96");
assert.deepEqual(out.counts, {
  curve: 1, dropped_thin: 1, dropped_short: 1, dropped_nonstroke: 1, from_fill: 0, h: 2, v: 2, d: 1,
});
assert.equal(out.capped, false);
assert.ok(out.curve_note.includes("1 curved"));
assert.equal(out.columns, "axis,fixed,from,to,len_ft,w_pt");

// a truncated payload is REFUSED, never partially used
assert.throws(() => distillRuns({ ...FIXTURE, truncated: true, seg_total: 141000 }),
  /truncated|leaking polygon/);

// uncalibrated: geometry intact, len_ft empty, note says so
const uncal = distillRuns({ ...FIXTURE, ft_per_pt: 0, units_per_px: null }, { min_width_pt: 0.5 });
assert.ok(uncal.runs.includes("h,0.20000,0.10000,0.30000,,0.96"));
assert.ok(uncal.note.includes("not calibrated"));

// the cap keeps the LONGEST runs and says so
const capped = distillRuns(FIXTURE, { min_width_pt: 0.5, max_runs: 20 });
assert.equal(capped.capped, false);   // 5 runs, under the 20 floor — no cap
const many = {
  ...FIXTURE,
  segs: Array.from({ length: 30 }, (_, i) => [0.1, 0.05 + i * 0.02, 0.9, 0.05 + i * 0.02]).flat(),
  flags: Array(30).fill(0),
  widths: Array(30).fill(0.96),
};
const hit = distillRuns(many, { max_runs: 20 });
assert.equal(hit.capped, true);
assert.equal(hit.runs.split("\n").length, 20);

// walls just under the width filter are named, not dropped in silence (flooring trade check 2026-11-21: set 011 at 0.48 pt).
// The twin pin: backend/tests/test_assistant_tools.py asserts the same note.
const thin = distillRuns({ ...FIXTURE, widths: [0.48, 0.48, 0.48, 0.48, 0.48, 0.24, 0.48, 0.48, 0.96, 0.96] }, { min_width_pt: 0.5 });
assert.equal(thin.runs, "");
assert.equal(thin.thin_note, "strokes up to 0.48 pt were dropped as thinner than min_width_pt 0.5: walls on this sheet may be " +
  "drawn that thin. Call again with min_width_pt 0.48.");
assert.equal(out.thin_note, undefined);   // a 0.24 hairline under 0.5 is not a wall

console.log("vectors ok — merge, filters, feet, refusal, cap");

// A Revit-style roof plan draws its eave as a 0.24-pt FILLED sliver (roofing trade check 2026-11-21): the two filled
// edges are one line, their centerline with the 0.24-pt gap as its width, kept under a width floor. A poché fill's edges
// (50 pt apart) and a clip path are not lines. Same fixture and answer as backend/tests/test_assistant_tools.py (parity).
{
  const sliver = { page_pt: [1000, 800], ft_per_pt: 0.1, truncated: false,
    segs: [0.1, 0.5, 0.6, 0.5,  0.1, 0.5003, 0.6, 0.5003,  0.1, 0.2, 0.6, 0.2,  0.7, 0.1, 0.9, 0.1,  0.7, 0.1625, 0.9, 0.1625,
           0.2, 0.1, 0.2, 0.4,  0.2006, 0.1, 0.2006, 0.4],
    flags: [4, 4, 2, 4, 4, 4, 4], widths: [0, 0, 0, 0, 0, 0, 0] };
  const o = distillRuns(sliver, { min_width_pt: 0.5 });
  assert.equal(o.runs, "h,0.50000,0.10000,0.60000,50.0,0.24\nv,0.20050,0.10000,0.40000,24.0,0.60");
  assert.deepEqual([o.counts.from_fill, o.counts.dropped_nonstroke], [2, 3]);
}
