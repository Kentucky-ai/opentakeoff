// The reading screen boxes each sheet's tables WHILE the Plan Indexer reads the set, and closes the moment the read ends
// (owner 2026-12-16: the step-through after the read added 25-30 s on a 40-sheet set).
//
// Behind a platform switch the job's progress carries each page's table boxes as its table read comes back; the backend
// keeps them (plan_indexer_client.merge_live) and GET /plan-index/marks lists them per sheet with the order they arrived
// in (plan_marks.live_marks: {live: {sheet: [bbox]}, live_order: [sheet]}). The walk (lib/indexWalk.js) steps onto each
// such sheet in arrival order: its scan passes once, its boxes pop, its row turns read. A sheet read with no tables ([])
// just turns read, with no dwell. When the read ends the screen closes at once: no step-through of sheets not shown yet,
// no dwell waited on. With no live boxes at all (switch off, an older platform) it keeps the scan and grey rows during the
// read and closes at the read's end, also with no replay.
import assert from "node:assert/strict";
import fs from "node:fs";
import { indexWalk, marksCount, walkMove, walkPhase } from "../frontend/src/lib/indexWalk.js";

const order = ["A.pdf", "A.pdf#2", "A.pdf#3", "A.pdf#4", "A.pdf#5", "A.pdf#6"];
const box = (y) => [0.1, y, 0.5, y + 0.2];
// the marks as usePlanMarks holds them: nothing from the indexer's final pages yet, the live boxes growing poll by poll
const polls = [
  { live: {}, liveOrder: [] },
  { live: { "A.pdf#4": [box(0.1), box(0.5)] }, liveOrder: ["A.pdf#4"] },
  { live: { "A.pdf#4": [box(0.1), box(0.5)], "A.pdf": [], "A.pdf#2": [box(0.3)] }, liveOrder: ["A.pdf#4", "A.pdf", "A.pdf#2"] },
  { live: { "A.pdf#4": [box(0.1), box(0.5)], "A.pdf": [], "A.pdf#2": [box(0.3)], "A.pdf#5": [] },
    liveOrder: ["A.pdf#4", "A.pdf", "A.pdf#2", "A.pdf#5"] },
];
const marksAt = (n) => ({ sheets: {}, readIndexer: new Set(), ...polls[n] });

// Run the walk the way TakeoffCanvas does, poll by poll: rebuild from the marks (keeping i and seen), then take every
// move the machine gives until it waits; record each sheet it dwelt on.
function during(f, marks, trail) {
  f = { ...indexWalk(order, marks, { reading: true, i: f?.i || 0, seen: f?.seen || [] }), auto: true };
  for (let n = 0; n < 40; n += 1) {
    const m = walkMove(f, { over: false });
    if (m.do !== "step") return f;
    const cur = f.spots[f.i];
    if (m.dwell) trail.push({ at: cur.sheet_id, boxes: cur.hl.length, phase: walkPhase(f) });
    for (const key of m.seen) assert.ok(f.spots.find((s) => s.sheet_id === key && !s.reading), `${key} read before it came back`);
    f = { ...f, i: m.i, seen: m.seen };
  }
  throw new Error("the walk never settled");
}

// 1. boxes appear before the read ends, in arrival order; an empty page turns read with no dwell
{
  const trail = [];
  let f = null;
  f = during(f, marksAt(0), trail);
  assert.equal(walkPhase(f), "reading", "nothing back yet: the scan loops, every row grey");
  assert.ok(f.spots.every((s) => s.reading && !s.hl.length));
  f = during(f, marksAt(1), trail);
  assert.deepEqual(trail.map((t) => t.at), ["A.pdf#4"], "the first sheet back is boxed at once, mid-read");
  assert.equal(trail[0].boxes, 2);
  assert.equal(trail[0].phase, "stepping");
  assert.deepEqual(f.seen, ["A.pdf#4"], "its row reads read");
  f = during(f, marksAt(2), trail);
  assert.deepEqual(trail.map((t) => t.at), ["A.pdf#4", "A.pdf#2"], "then the next one with tables; the empty one is not dwelt on");
  assert.ok(f.seen.includes("A.pdf"), "a page read with no tables turns read");
  assert.deepEqual(f.seen, ["A.pdf#4", "A.pdf", "A.pdf#2"], "rows turn read in the order the pages came back");
  f = during(f, marksAt(3), trail);
  assert.equal(trail.length, 2, "an empty page never takes a dwell");
  assert.ok(f.seen.includes("A.pdf#5"));
  const quiet = f.spots.find((s) => s.sheet_id === "A.pdf");
  assert.equal(quiet.reading, false);
  assert.equal(quiet.ref, "no tables on this sheet");
  const boxed = f.spots.find((s) => s.sheet_id === "A.pdf#4");
  assert.deepEqual(boxed.kinds, ["schedule", "schedule"], "live boxes are drawn as tables");
  // live boxes are raw per-page tables (detail blocks, calc tables...): only the set-level pass makes them schedules, so
  // nothing counts them (coordinator's 43-sheet run: "199 schedules" mid-read, 52 in the finished index)
  assert.equal(boxed.ref, "", "no schedule count from live boxes");
  assert.deepEqual(boxed.read, [], "the card's running total counts nothing from live boxes");
  assert.doesNotMatch(boxed.ref, /schedule/);
  // the sheets not back yet stay grey
  for (const key of ["A.pdf#3", "A.pdf#6"]) assert.equal(f.spots.find((s) => s.sheet_id === key).reading, true, key);

  // 2. the read ends: it closes straight away, with sheets not shown yet and on a sheet mid-dwell
  const end = { ...indexWalk(order, { ...marksAt(3), readIndexer: new Set(order), sheets: {} }, { reading: false, i: f.i, seen: f.seen }), auto: true };
  assert.deepEqual(walkMove(end, { over: true, failed: false }), { do: "close" }, "no step-through after the read");
  const midDwell = { ...indexWalk(order, marksAt(2), { reading: true, i: 1, seen: ["A.pdf#4", "A.pdf"] }), auto: true };
  assert.equal(walkMove(midDwell, { over: false }).do, "step", "on A.pdf#2, its dwell running");
  assert.deepEqual(walkMove(midDwell, { over: true }), { do: "close" }, "the read's end does not wait on a dwell");
}

// 3. no live boxes ever (switch off, an older platform): scan and grey rows during the read, closed at its end, no replay
{
  const reading = { ...indexWalk(order, { sheets: {}, readIndexer: new Set() }, { reading: true }), auto: true };
  assert.equal(walkPhase(reading), "reading");
  assert.deepEqual(walkMove(reading, { over: false }), { do: "wait" });
  const sheets = Object.fromEntries(order.map((k) => [k, [{ kind: "schedule", label: "DOOR SCHEDULE", bbox: box(0.1) }]]));
  const done = { ...indexWalk(order, { sheets, readIndexer: new Set(order) }, { reading: false }), auto: true };
  assert.deepEqual(walkMove(done, { over: true, failed: false }), { do: "close" }, "the final result is not replayed");
  // marks with no live field at all (an older backend) are the same as none
  assert.deepEqual(indexWalk(order, { sheets: {}, readIndexer: new Set() }, { reading: true }).spots.map((s) => s.reading), order.map(() => true));
}

// 4. the indexer's own final pages win over the live boxes for a sheet both have
{
  const sheets = { "A.pdf#4": [{ kind: "sheet_no", label: "A601", bbox: [0.9, 0.9, 1, 1] }, { kind: "schedule", label: "DOOR SCHEDULE", bbox: box(0.6) }] };
  const f = indexWalk(order, { sheets, readIndexer: new Set(["A.pdf#4"]), ...polls[1] }, { reading: true });
  const s = f.spots.find((x) => x.sheet_id === "A.pdf#4");
  assert.deepEqual(s.hl, [box(0.6)]);
  assert.deepEqual(s.names, ["DOOR SCHEDULE"]);
}

// 4b. the running total on the card counts what each spot says it read (spot.read), never the drawn boxes (spot.kinds)
{
  const stage = fs.readFileSync(new URL("../frontend/src/components/IndexingStage.jsx", import.meta.url), "utf8");
  assert.match(stage, /const kinds = s\.read \|\| \[\];/, "setTotals reads spot.read only");
  const sheets = { "A.pdf#3": [{ kind: "schedule", label: "DOOR SCHEDULE", bbox: box(0.6) }] };
  const f = indexWalk(order, { sheets, readIndexer: new Set(["A.pdf#3"]), ...polls[3] }, { reading: true });
  const counted = f.spots.flatMap((s) => s.read).filter((k) => k === "schedule").length;
  assert.equal(counted, 1, "only the final pages' schedule is counted; the live boxes on four sheets are not");
  assert.equal(f.spots.find((s) => s.sheet_id === "A.pdf#3").ref, "1 schedule", "final pages keep their count");
}

// 5. the canvas rebuilds the walk when either the final pages or the live boxes grow
assert.notEqual(marksCount(marksAt(1)), marksCount(marksAt(2)));
assert.notEqual(marksCount({ readIndexer: new Set(["A.pdf"]) }), marksCount({ readIndexer: new Set() }));
assert.equal(marksCount({}), marksCount({ readIndexer: new Set(), liveOrder: [] }));

// 6. the canvas: the read's end closes it, nothing waits for the final boxes; the marks carry the live boxes
const canvas = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(canvas, /const move = walkMove\(f, \{ over, failed: readFailed\(planIndex\) \}\);/);
assert.doesNotMatch(canvas, /walkSettled|WALK_MARKS_WAIT_MS/, "no wait for the final marks after the read");
assert.match(canvas, /marksCount\(readMarks\)/, "the walk is rebuilt as live boxes come in");
const pm = fs.readFileSync(new URL("../frontend/src/components/PageMarks.jsx", import.meta.url), "utf8");
assert.match(pm, /live: got\.live \|\| \{\}, liveOrder: got\.live_order \|\| \[\]/);

console.log("index walk live: ok");
