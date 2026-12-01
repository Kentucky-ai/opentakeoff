// ── ringTidy — one geometry pass for rings people have to live with ────────
// A mask-derived ring (SAM or flood) carries dozens–hundreds of staircase
// vertices; hand-dragging them can't produce a straight wall. This lib is the
// shared answer, consumable from BOTH sides of the app (frontend/src/lib is
// the browser+node shared tier — mcp/ and scripts/ import from here):
//   anchorFlags   which vertices sit ON a CAD endpoint (the tracer already
//                 snapped them there; provenance isn't stored per-vertex, so
//                 it is re-derived by asking the snap grid)
//   tidyRing      consolidate collinear/micro-segment runs BETWEEN anchors,
//                 then Manhattan-lock near-axis runs — anchors never move
//   axisLockPoint live-drag helper: the dragged vertex locks to its
//                 neighbors' axes so edited walls stay straight
// Everything works in image px (panel-local); callers convert at their edges.
// Discipline inherited from snapVertices: never return something worse than
// the input — any degenerate or area-drifting result falls back to the input.
import { rdpOpen, rdpClosed, ringArea } from "./oneclick.js";

// The one canonical CAD-endpoint snap tolerance (image px). Canvas traceRing
// historically used 7 and the server tail 6 — unified here.
export const SNAP_TOL_PX = 7;

// A vertex within this of a CAD endpoint counts as anchored to it. Tight on
// purpose: anchors are vertices the snap tail ALREADY placed on an endpoint,
// not vertices that merely pass near one.
export const ANCHOR_TOL_PX = 1.25;

// A segment within this many degrees of horizontal/vertical is a wall the
// drafter meant straight; beyond it, a genuinely angled wall — left alone.
export const AXIS_TOL_DEG = 8;

// `nearest(x, y, maxDist) -> [x, y] | null` — the caller's snap-grid lookup
// (buildSnapGrid/nearestSnap in the browser, endpointIndex server-side).
export function anchorFlags(ring, nearest, tol = ANCHOR_TOL_PX) {
  if (!nearest) return ring.map(() => false);
  return ring.map(([x, y]) => {
    const hit = nearest(x, y, tol);
    return !!hit && Math.hypot(hit[0] - x, hit[1] - y) <= tol;
  });
}

// Consolidate: RDP each run between anchors (anchors are run endpoints, so
// they survive by construction); with no anchors at all, closed-ring RDP.
// Then collapse micro-segments, always keeping the anchor of a close pair.
function consolidate(ring, anchors, eps, minGapPx) {
  const n = ring.length;
  const anchorIdx = [];
  for (let i = 0; i < n; i++) if (anchors[i]) anchorIdx.push(i);
  let out, outAnchors;
  if (!anchorIdx.length) {
    out = rdpClosed(ring, eps);
    outAnchors = out.map(() => false);
  } else {
    out = []; outAnchors = [];
    for (let k = 0; k < anchorIdx.length; k++) {
      const a = anchorIdx[k], b = anchorIdx[(k + 1) % anchorIdx.length];
      const run = [];
      for (let i = a; ; i = (i + 1) % n) { run.push(ring[i]); if (i === b && run.length > 1) break; if (run.length > n + 1) break; }
      const simp = rdpOpen(run, eps);
      for (let j = 0; j < simp.length - 1; j++) {        // b opens the next run
        out.push(simp[j]); outAnchors.push(j === 0);
      }
    }
  }
  // micro-segment collapse — drop the non-anchor of any too-close pair
  const keep = out.map(() => true);
  for (let i = 0; i < out.length; i++) {
    if (!keep[i]) continue;
    const j = (i + 1) % out.length;
    if (!keep[j] || i === j) continue;
    if (Math.hypot(out[i][0] - out[j][0], out[i][1] - out[j][1]) <= minGapPx) {
      if (outAnchors[j] && !outAnchors[i]) keep[i] = false; else if (!outAnchors[j]) keep[j] = false;
    }
  }
  const ring2 = [], anchors2 = [];
  for (let i = 0; i < out.length; i++) if (keep[i]) { ring2.push(out[i].slice()); anchors2.push(outAnchors[i]); }
  return { ring: ring2, anchors: anchors2 };
}

// Manhattan pass: classify each segment against the ORIGINAL geometry (one
// stable read — no drift across iterations), then relax non-anchor endpoints
// so near-horizontal segments share a y and near-vertical segments share an
// x. An anchored endpoint donates its coordinate; two anchors on one segment
// pin it as drawn (the CAD knows better than the tolerance). A few
// Gauss-Seidel passes settle chains between anchors.
function orthogonalize(ring, anchors, axisTolDeg) {
  const n = ring.length;
  if (n < 3) return ring;
  const tol = Math.tan((axisTolDeg * Math.PI) / 180);
  const cls = new Array(n).fill(0);          // 0 none, 1 horizontal, 2 vertical
  for (let i = 0; i < n; i++) {
    const a = ring[i], b = ring[(i + 1) % n];
    const dx = Math.abs(b[0] - a[0]), dy = Math.abs(b[1] - a[1]);
    if (dx === 0 && dy === 0) continue;
    if (dy <= dx * tol) cls[i] = 1; else if (dx <= dy * tol) cls[i] = 2;
  }
  const out = ring.map((p) => p.slice());
  for (let pass = 0; pass < 4; pass++) {
    for (let i = 0; i < n; i++) {
      if (!cls[i]) continue;
      const j = (i + 1) % n;
      const ax = cls[i] === 1 ? 1 : 0;       // horizontal locks y (axis index 1)
      const c = ax ? 1 : 0;
      const A = out[i], B = out[j];
      if (anchors[i] && anchors[j]) continue;
      const target = anchors[i] ? A[c] : anchors[j] ? B[c] : (A[c] + B[c]) / 2;
      if (!anchors[i]) A[c] = target;
      if (!anchors[j]) B[c] = target;
    }
  }
  return out;
}

// The full pass. opts:
//   nearest        snap-grid lookup (null → no anchors; pure simplify+ortho)
//   eps            RDP tolerance, image px (default 1.5 — the mask-trace law)
//   minGapPx       micro-segment collapse distance (default 2, snapVertices')
//   axisTolDeg     Manhattan classification tolerance (default AXIS_TOL_DEG)
//   maxAreaDriftPct guardrail: result differing from the input by more area
//                  than this falls back to the input ring (default 3)
// Returns { ring, anchors, changed } — `changed` false means the input came
// back (already tidy, or the guardrail refused the result).
export function tidyRing(ring, opts = {}) {
  const { nearest = null, eps = 1.5, minGapPx = 2,
          axisTolDeg = AXIS_TOL_DEG, maxAreaDriftPct = 3,
          anchorTol = ANCHOR_TOL_PX } = opts;
  if (!Array.isArray(ring) || ring.length < 3)
    return { ring, anchors: (ring || []).map(() => false), changed: false };
  // Anchored vertices are also PULLED onto their endpoint — a freshly snapped
  // proposal is already there (no-op); a hand-dragged vertex that drifted a
  // hair off its corner comes home.
  const flags = [];
  const pulled = ring.map(([x, y]) => {
    const hit = nearest ? nearest(x, y, anchorTol) : null;
    if (hit && Math.hypot(hit[0] - x, hit[1] - y) <= anchorTol) { flags.push(true); return [hit[0], hit[1]]; }
    flags.push(false); return [x, y];
  });
  const c = consolidate(pulled, flags, eps, minGapPx);
  let tidy = c.ring.length >= 3 ? orthogonalize(c.ring, c.anchors, axisTolDeg) : ring;
  let anchors = c.ring.length >= 3 ? c.anchors : flags;
  const a0 = ringArea(ring), a1 = ringArea(tidy);
  const drift = a0 > 0 ? (Math.abs(a1 - a0) / a0) * 100 : 100;
  if (tidy.length < 3 || drift > maxAreaDriftPct)
    return { ring, anchors: flags, changed: false };
  const changed = tidy.length !== ring.length ||
    tidy.some((p, i) => p[0] !== ring[i][0] || p[1] !== ring[i][1]);
  return { ring: tidy, anchors, changed };
}

// Live-drag straightener: lock the dragged point onto its neighbors' axes so
// the two segments it carries stay straight as they were meant to be. Each
// axis locks independently to whichever neighbor is nearer on that axis
// (within tolPx) — near a corner both lock and the corner lands square.
// Callers pass tolPx in image px (screen tolerance ÷ zoom). Endpoint snap
// (osnap) wins upstream — call this only when no CAD endpoint claimed the
// point.
export function axisLockPoint(p, prev, next, tolPx) {
  const out = [p[0], p[1]];
  let locked = false;
  for (const c of [0, 1]) {
    let best = null;
    for (const nb of [prev, next]) {
      if (!nb) continue;
      const d = Math.abs(p[c] - nb[c]);
      if (d <= tolPx && (best === null || d < Math.abs(p[c] - best)))
        best = nb[c];
    }
    if (best !== null) { out[c] = best; locked = true; }
  }
  return { pt: out, locked };
}
