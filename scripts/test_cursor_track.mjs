import assert from "node:assert/strict";
import { createCursorTrack, IDLE_FADE_MS, IDLE_GONE_MS } from "../frontend/src/lib/cursorTrack.js";

const near = (a, b, eps = 1e-9) => Math.abs(a - b) <= eps;

// first point: shown where it is
const track = createCursorTrack();
assert.equal(track.sample(0), null);
track.push([0.1, 0.1], 0, "A101");
assert.deepEqual(track.sample(0), [0.1, 0.1]);

// the next point 100 ms later animates over ~100 ms instead of jumping
track.push([0.2, 0.1], 100, "A101");
assert.ok(track.moving(150) && !track.moving(250));
const start = track.sample(100), mid = track.sample(150), end = track.sample(200);
assert.deepEqual(start, [0.1, 0.1], "starts from where it was");
assert.ok(mid[0] > 0.1 && mid[0] < 0.2, `moves between, got ${mid}`);
assert.ok(near(end[0], 0.2) && near(end[1], 0.1), "arrives");

// monotone along a straight run: no overshoot or back-steps
const run = createCursorTrack();
run.push([0, 0.5], 0, "A101");
for (let i = 1; i <= 5; i++) run.push([i * 0.04, 0.5], i * 100, "A101");
let last = -1;
for (let t = 100; t <= 700; t += 10) {
  const [x, y] = run.sample(t);
  assert.ok(x >= last - 1e-9, `monotone at ${t}: ${x} < ${last}`);
  assert.ok(near(y, 0.5, 1e-6));
  last = x;
}
assert.ok(near(last, 0.2));

// a turn is smooth (spline) yet stays inside the segment's box (no wild overshoot)
const turn = createCursorTrack();
turn.push([0.1, 0.1], 0, "A101"); turn.push([0.2, 0.1], 100, "A101"); turn.push([0.2, 0.2], 200, "A101");
for (let t = 200; t <= 320; t += 5) {
  const [x, y] = turn.sample(t);
  assert.ok(x <= 0.211 && y >= 0.089 && y <= 0.211, `bounded at ${t}: ${x},${y}`);
}

// zoom/pan independence: positions are sheet coordinates (0..1); the renderer projects them
assert.ok(turn.sample(400).every((v) => v >= 0 && v <= 1));

// a long jump or a sheet change snaps
const jump = createCursorTrack();
jump.push([0.1, 0.1], 0, "A101"); jump.push([0.9, 0.9], 100, "A101");
assert.deepEqual(jump.sample(101), [0.9, 0.9]);
jump.push([0.5, 0.5], 200, "A102");
assert.deepEqual(jump.sample(201), [0.5, 0.5]);
assert.equal(jump.sheet, "A102");

// a backlog never builds: a burst of points keeps the cursor at most two segments behind
const burst = createCursorTrack();
burst.push([0.1, 0.1], 0, "A101");
for (let i = 1; i <= 20; i++) burst.push([0.1 + i * 0.005, 0.1], 100 + i, "A101");
assert.ok(!burst.moving(1000), "settles promptly");
assert.ok(near(burst.sample(1000)[0], 0.2));

// idle fade: full while moving, fades after IDLE_FADE_MS, gone by IDLE_GONE_MS; heartbeats don't count as moves
const idle = createCursorTrack();
assert.equal(idle.opacity(0), 0);
idle.push([0.3, 0.3], 0, "A101");
assert.equal(idle.opacity(IDLE_FADE_MS), 1);
idle.push([0.3, 0.3], 3000, "A101");   // same place: a heartbeat
const fading = idle.opacity((IDLE_FADE_MS + IDLE_GONE_MS) / 2);
assert.ok(fading > 0 && fading < 1);
assert.equal(idle.opacity(IDLE_GONE_MS + 1), 0);
idle.push([0.31, 0.3], IDLE_GONE_MS + 10, "A101");
assert.equal(idle.opacity(IDLE_GONE_MS + 20), 1, "moving again brings it back");

// junk is ignored
idle.push([NaN, 0.1], 20000, "A101");
idle.push(null, 20000, "A101");
assert.ok(idle.sample(20001).every(Number.isFinite));
console.log("Cursor track: eased spline segments timed to arrivals, monotone runs, bounded turns, snap on jump/sheet change, no backlog, idle fade passed");
