// Room recovery must not outrank the plain window ladder: a ring the ladder finds in a larger window is
// returned as is; the gap-seal recovery runs only once every window has failed. Runs with recovery ON.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
if (process.env.OTP_ROOMS_ENGINE !== "on") {
  const r = spawnSync(process.execPath, [new URL(import.meta.url).pathname], { env: { ...process.env, OTP_ROOMS_ENGINE: "on" }, stdio: "inherit" });
  process.exit(r.status ?? 1);
}
const { traceRoomVector } = await import("../mcp/tracevec.js");
const PAGE = [2000, 2000];   // large enough that the window ladder has room to grow
function room(gap) {   // a 200 pt square; `gap` pt of the top wall missing
  const s = [], P = (a, b, c, d) => s.push(a / 2000, b / 2000, c / 2000, d / 2000);
  if (gap > 0) { P(100, 100, 200 - gap / 2, 100); P(200 + gap / 2, 100, 300, 100); } else P(100, 100, 300, 100);
  P(300, 100, 300, 300); P(300, 300, 100, 300); P(100, 300, 100, 100);
  return { seg_count: s.length / 4, seg_total: s.length / 4, truncated: false, segs: s,
           flags: new Array(s.length / 4).fill(0), widths: new Array(s.length / 4).fill(0.96) };
}
const seed = [200 / 2000, 200 / 2000];

// 1. The first window sees a gap, a larger one the closed room: the plain ring wins, nothing is "recovered".
let calls = 0;
const plain = await traceRoomVector(async () => (calls++ === 0 ? room(3) : room(0)), PAGE, seed);
assert.equal(plain.status, "ok");
assert.equal(plain.reading_engine, undefined, "a plain ring from a later window must not be replaced by a recovered proposal");
assert.ok(calls >= 2, "the ladder grew the window first");

// 2. Every window has the gap: only now does recovery propose a ring, marked as a proposal.
const recovered = await traceRoomVector(async () => room(3), PAGE, seed);
assert.equal(recovered.status, "ok");
assert.equal(recovered.reading_engine, "master-plan-seals");
assert.equal(recovered.proposal, true);
console.log("room recovery runs after the window ladder, never before it");
