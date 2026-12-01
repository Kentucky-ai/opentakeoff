// Mechanism check for ringTidy — synthetic rings with known tidy answers.
// Run: node scripts/test_ringtidy.mjs   (exits non-zero on failure)
import { tidyRing, axisLockPoint, anchorFlags } from "../frontend/src/lib/ringTidy.js";
import { ringArea } from "../frontend/src/lib/oneclick.js";

let fails = 0;
const check = (name, ok, detail = "") => {
  console.log(`${ok ? "ok " : "FAIL"} ${name}${detail ? " — " + detail : ""}`);
  if (!ok) fails++;
};

// 1. Staircase square, corners on CAD endpoints: 100→~4 vertices, corners kept.
const corners = [[0, 0], [100, 0], [100, 100], [0, 100]];
const stair = [];
for (let k = 0; k < 4; k++) {
  const [ax, ay] = corners[k], [bx, by] = corners[(k + 1) % 4];
  for (let t = 0; t < 25; t++) {
    const u = t / 25;
    const x = ax + (bx - ax) * u, y = ay + (by - ay) * u;
    // ±0.6 px staircase wobble perpendicular to the wall
    stair.push(bx !== ax ? [x, y + (t % 2 ? 0.6 : -0.6)] : [x + (t % 2 ? 0.6 : -0.6), y]);
  }
}
const nearest = (x, y, d) => {
  let best = null, bd = d;
  for (const c of corners) { const dd = Math.hypot(c[0] - x, c[1] - y); if (dd <= bd) { bd = dd; best = c; } }
  return best;
};
const r1 = tidyRing(stair, { nearest });
check("staircase collapses", r1.changed && r1.ring.length <= 8, `${stair.length}→${r1.ring.length} verts`);
check("area preserved", Math.abs(ringArea(r1.ring) - 10000) / 10000 < 0.03,
      `area ${ringArea(r1.ring).toFixed(0)}`);
const hasCorner = (c) => r1.ring.some((p) => Math.hypot(p[0] - c[0], p[1] - c[1]) < 0.01);
check("CAD corners survive", corners.every(hasCorner));
check("walls are axis-true", r1.ring.every((p, i) => {
  const q = r1.ring[(i + 1) % r1.ring.length];
  return Math.abs(p[0] - q[0]) < 1e-9 || Math.abs(p[1] - q[1]) < 1e-9;
}));

// 2. Genuinely angled wall (45°) is NOT flattened.
const angled = [[0, 0], [100, 0], [100, 60], [40, 60], [0, 20]];   // 45° cut corner
const r2 = tidyRing(angled, { nearest: null });
const diag = r2.ring.some((p, i) => {
  const q = r2.ring[(i + 1) % r2.ring.length];
  const dx = Math.abs(p[0] - q[0]), dy = Math.abs(p[1] - q[1]);
  return dx > 5 && dy > 5;
});
check("45° wall survives", diag);
check("angled ring area holds", Math.abs(ringArea(r2.ring) - ringArea(angled)) / ringArea(angled) < 0.03);

// 3. Guardrail: degenerate/hostile input comes back unchanged.
const tiny = [[0, 0], [1, 0], [0, 1]];
const r3 = tidyRing(tiny, { nearest: null, minGapPx: 5 });   // collapse would degenerate it
check("never-worse fallback", r3.ring.length >= 3);

// 4. axisLockPoint: near-vertical drag locks x; near a square corner locks both.
const l1 = axisLockPoint([50.4, 80], [50, 0], null, 2);
check("drag locks to neighbor axis", l1.locked && l1.pt[0] === 50 && l1.pt[1] === 80);
const l2 = axisLockPoint([99.2, 0.7], [100, 50], [0, 0], 2);
check("corner locks both axes", l2.pt[0] === 100 && l2.pt[1] === 0);
const l3 = axisLockPoint([70, 80], [50, 0], null, 2);
check("far point unlocked", !l3.locked);

// 5. anchorFlags: only true within tolerance.
const f = anchorFlags([[0, 0.5], [50, 50]], nearest);
check("anchor flags respect tol", f[0] === true && f[1] === false);

process.exit(fails ? 1 : 0);
