// Where two finishes meet — the shared-boundary geometry behind derive_transitions.
//
// Port of OpenTakeoff's web/src/lib/transitions.ts, with one deliberate change:
// that engine works in image px and converts at the end, while this app's shapes
// are normalized 0..1 and its scale is `units_per_px`, so here the rings are
// converted to FEET once up front and every tolerance is stated in feet. Same
// rules, fewer unit hops.
//
// THE CATCH, stated up front, because it decides what the tool returns:
// flood-traced rooms DO NOT SHARE EDGES. A trace fills to the wall linework, so
// two rooms across a partition are separated by the wall's thickness — four to
// eight inches of nothing. Testing for a shared edge finds exactly zero
// transitions on a real planset. What is actually there is PROXIMITY, and it
// comes in two flavours that mean completely different things to an estimator:
//
//   butt joint      the rings run together inside ONE open space — a lobby that
//                   changes from carpet to tile with no wall between them. The
//                   transition IS that run, and it is proposable.
//
//   wall-separated  the rings run parallel across a partition. The rooms are
//                   adjacent; the transition is NOT the whole shared wall. It is
//                   a threshold, in the doorway, and nothing in the trace record
//                   says where the doorway is. Proposing 34 LF of threshold
//                   because two rooms share 34 LF of wall would be a wrong bid
//                   with a machine's confidence behind it.
//
// So both are measured and neither is conflated with the other: wall-separated
// runs come back as questions, with their length, their gap, and a point to
// look at. The app's own doctrine — ask rather than guess when a label is
// ambiguous, because a wrong link is a silently wrong bid.

// Below this the two boundaries are the same line, not two lines close together
// (feet — a nanometre; no drafted geometry lands here without being coincident).
const COINCIDENT_FT = 1e-9;

/** Closed ring → its segments, wrapping last vertex back to first. */
function segments(ring) {
  const out = [];
  for (let i = 0; i < ring.length; i++) out.push([ring[i], ring[(i + 1) % ring.length]]);
  return out;
}

/** Closest point on one segment to p, and the distance to it. */
function nearestOnSeg(p, a, b) {
  const vx = b[0] - a[0], vy = b[1] - a[1];
  const len2 = vx * vx + vy * vy;
  const t = len2 > 0 ? Math.max(0, Math.min(1, ((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / len2)) : 0;
  const at = [a[0] + vx * t, a[1] + vy * t];
  return { d: Math.hypot(p[0] - at[0], p[1] - at[1]), at };
}

/** Closest point on a ring's BOUNDARY (not its interior), and the distance. */
export function nearestOnRing(p, ring) {
  let best = { d: Infinity, at: p };
  for (const [a, b] of segments(ring)) {
    const hit = nearestOnSeg(p, a, b);
    if (hit.d < best.d) best = hit;
  }
  return best;
}

/** Walk a closed ring at a fixed step, returning the sample points in order. */
/** More samples than any real ring walk could want — the refuse-don't-spin cap. */
const SAMPLE_BUDGET = 1_000_000;

export function sampleRing(ring, step) {
  // A non-positive step is not a finer walk — step=0 makes n = Infinity and
  // the per-segment loop below never terminates (the tab, or the MCP call,
  // hangs). In-tree callers clamp their step, but this is exported API:
  // refuse, don't spin. (OT #351 parity; NaN and negatives refuse too.)
  if (!(step > 0)) return [];
  const out = [];
  for (const [a, b] of segments(ring)) {
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (!(len > 0)) continue;
    const n = Math.max(1, Math.ceil(len / step));
    // Two more roads past the step guard reach the same hang (OT #352 parity):
    // a subnormal step (Number.MIN_VALUE passes `> 0`, then len / step
    // overflows to Infinity) and a segment long enough — even FINITELY — to
    // want more samples than any real plan walk (a quarter-foot walk of a
    // full sheet is ~1e3; finite is not bounded). Either way this is garbage
    // input, not a finer walk: refuse the whole ring — partial sampling would
    // silently mis-measure. The budget is cumulative across segments.
    if (!Number.isFinite(n) || out.length + n > SAMPLE_BUDGET) return [];
    for (let k = 0; k < n; k++) {
      const t = k / n;
      out.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]);
    }
  }
  return out;
}

function median(xs) {
  if (!xs.length) return Infinity;
  const s = [...xs].sort((p, q) => p - q);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

/**
 * Every run of ring A's boundary that runs alongside ring B. All coordinates
 * and tolerances in FEET.
 *
 * Two rules earn their keep here, and both were found by tests rather than by
 * reasoning:
 *
 * PERPENDICULARITY. Distance alone says "close to B", which is not "running
 * ALONGSIDE B", and the difference is every corner on the plan. Walk A's top
 * wall toward the corner where B begins and the last foot of it is within a
 * wall's thickness of B's corner VERTEX — near, but pointing straight AT it.
 * Left in, that tail lengthens every run by the gap tolerance at both ends (a
 * 4 LF joint measured as 6) and invents 2 LF runs where two rooms merely clip
 * corners diagonally. Two boundaries run together when the direction from A to
 * B is perpendicular to the way A is heading: |cos| <= 0.5.
 *
 * MEDIAN, not mean. One sample pinching to zero where two walls corner into
 * each other must not turn a wall-separated run into a butt joint, and a mean
 * lets it.
 *
 * A's boundary is closed, so a run crossing the ring's start vertex is stitched
 * back into one — "a 3 LF and a 9 LF transition" on one piece of floor is not
 * what is there.
 */
export function sharedRuns(ringA, ringB, opts) {
  if (!ringA || !ringB || ringA.length < 3 || ringB.length < 3) return [];
  const { step_ft, touch_ft, max_gap_ft, min_len_ft } = opts;
  const samples = sampleRing(ringA, step_ft);
  if (samples.length < 2) return [];
  const near = samples.map((p) => nearestOnRing(p, ringB));
  const dists = near.map((h) => h.d);

  const alongside = samples.map((p, i) => {
    if (dists[i] > max_gap_ft) return false;
    const prev = samples[(i - 1 + samples.length) % samples.length];
    const next = samples[(i + 1) % samples.length];
    const tx = next[0] - prev[0], ty = next[1] - prev[1];
    const tl = Math.hypot(tx, ty);
    const dx = near[i].at[0] - p[0], dy = near[i].at[1] - p[1];
    const dl = Math.hypot(dx, dy);
    if (tl === 0) return false;
    // COINCIDENT, not "exactly zero". Two rings that share an edge project onto
    // each other at a distance of ~1e-16 rather than 0, and at that magnitude
    // the direction vector is pure rounding noise — its angle to the tangent is
    // effectively random, so an exact `=== 0` test rejects a scattering of
    // samples along a perfectly good joint and shatters one 13 LF run into
    // three. There is nothing to reject when the boundaries are touching: the
    // perpendicularity rule exists to catch a nearest point AHEAD of the walk,
    // and a coincident point is not ahead of anything.
    if (dl < COINCIDENT_FT) return true;
    return Math.abs((tx * dx + ty * dy) / (tl * dl)) <= 0.5;
  });

  // A run is one stretch of alongside samples — cut where the gap STEPS. Two
  // rooms that share a wall and a doorway in it are a wall apart along the
  // wall and touching across the doorway, and the doorway is the transition an
  // estimator draws; one median-gap run withheld the whole stretch, doorway
  // included. The cut is a STEP in the gap (half a wall to nothing between two
  // neighbouring samples), never a drift: rings that pinch together at one end
  // converge a hair per sample, and the median still calls that a wall (the
  // "ONE outlier" contract below is untouched).
  const klass = (i) => (dists[i] <= touch_ft ? "butt" : "wall");
  const stepAt = (i, j) => Math.abs(dists[i] - dists[j]) > 2 * touch_ft && klass(i) !== klass(j);
  const raw = [];
  let start = -1;
  for (let i = 0; i < samples.length; i++) {
    if (alongside[i] && start < 0) start = i;
    else if (start >= 0 && (!alongside[i] || stepAt(i - 1, i))) {
      raw.push({ from: start, to: i - 1 });
      start = alongside[i] ? i : -1;
    }
  }
  if (start >= 0) raw.push({ from: start, to: samples.length - 1 });
  if (raw.length > 1) {
    const first = raw[0], last = raw[raw.length - 1];
    if (first.from === 0 && last.to === samples.length - 1 && !stepAt(samples.length - 1, 0)) {
      raw.pop();
      raw[0] = { from: last.from, to: first.to + samples.length };
    }
  }
  for (const r of raw) {
    const idx = [];
    for (let i = r.from; i <= r.to; i++) idx.push(i % samples.length);
    r.kind = median(idx.map((i) => dists[i])) <= touch_ft ? "butt" : "wall";
  }

  // ── endpoint refinement (parity with OpenTakeoff #350) ─────────────────────
  // A run's first and last samples are merely the outermost samples that PASSED
  // the alongside test — the true boundary endpoint lies between each of them
  // and its rejected neighbour, up to a full step away. Summing only the
  // samples undercuts every partial joint by as much as 2 × step_ft, and a
  // real joint sitting just over min_len_ft measures under it and silently
  // VANISHES from the takeoff — the wrong-in-either-direction failure the
  // header warns about, in the direction nobody sees.
  //
  // sampleRing emits every segment's own start, so consecutive samples always
  // lie on ONE ring segment: the chord between a boundary sample and its
  // rejected neighbour IS the perimeter, and the flip point can be bisected on
  // it exactly. The predicate mirrors the sampling one with the tangent taken
  // from the chord (identical on a straight edge; at a corner the
  // perpendicularity rule refuses the adjacent edge, verified on OT's
  // corner-termination probe). Bisection keeps the conservative side of the
  // flip, so refinement can shrink an end to the sample itself but never
  // invent length past the true boundary.
  const alongsideAt = (p, tangent, kind) => {
    const hit = nearestOnRing(p, ringB);
    if (hit.d > max_gap_ft) return false;
    if (kind && (hit.d <= touch_ft ? "butt" : "wall") !== kind) return false;   // the run's own class only
    const dx = hit.at[0] - p[0], dy = hit.at[1] - p[1];
    const dl = Math.hypot(dx, dy);
    if (dl < COINCIDENT_FT) return true;
    const tl = Math.hypot(tangent[0], tangent[1]);
    if (tl === 0) return false;
    return Math.abs((tangent[0] * dx + tangent[1] * dy) / (tl * dl)) <= 0.5;
  };
  const refineEnd = (inside, outside, kind) => {
    const t = [outside[0] - inside[0], outside[1] - inside[1]];
    let lo = 0, hi = 1;   // t along inside→outside; lo passes, hi fails
    for (let k = 0; k < 24; k++) {
      const mid = (lo + hi) / 2;
      if (alongsideAt([inside[0] + t[0] * mid, inside[1] + t[1] * mid], t, kind)) lo = mid; else hi = mid;
    }
    return [inside[0] + t[0] * lo, inside[1] + t[1] * lo];
  };

  const runs = [];
  for (const r of raw) {
    const idx = [];
    for (let i = r.from; i <= r.to; i++) idx.push(i % samples.length);
    const path = idx.map((i) => samples[i]);
    // Open ends only: a run covering every sample wraps the whole ring and has
    // no rejected neighbour to refine toward. An aligned joint refines to the
    // sample itself and the epsilon guard adds no duplicate vertex.
    if (idx.length < samples.length) {
      const before = samples[(((r.from - 1) % samples.length) + samples.length) % samples.length];
      const after = samples[(r.to + 1) % samples.length];
      const head = refineEnd(path[0], before, r.kind);
      const tail = refineEnd(path[path.length - 1], after, r.kind);
      if (Math.hypot(head[0] - path[0][0], head[1] - path[0][1]) > 1e-9) path.unshift(head);
      if (Math.hypot(tail[0] - path[path.length - 1][0], tail[1] - path[path.length - 1][1]) > 1e-9) path.push(tail);
    }
    let length_ft = 0;
    for (let i = 1; i < path.length; i++) {
      length_ft += Math.hypot(path[i][0] - path[i - 1][0], path[i][1] - path[i - 1][1]);
    }
    if (length_ft < min_len_ft) continue;
    const gap_ft = median(idx.map((i) => dists[i]));
    const mid = path[path.length >> 1];
    runs.push({ kind: r.kind, path, length_ft, gap_ft, at: [mid[0], mid[1]] });
  }
  return runs;
}
