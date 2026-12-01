// Smooth teammate cursors (perfect-cursors' idea, reimplemented small; perfect-cursors is MIT, Steve Ruiz).
// Presence arrives at most every 100 ms; drawing each frame where it lands makes a cursor hop. Instead every new
// point starts an animated segment from the previous one, timed to the gap between the two arrivals, and the path
// runs along a Catmull-Rom spline through the recent points so turns read as curves, not corners. Points are in
// SHEET coordinates (0..1 of the sheet), so the track is correct under any zoom or pan; the caller projects it.
// A long jump (another part of the sheet) snaps instead of sweeping across the drawing.

export const IDLE_FADE_MS = 6000;     // a still cursor starts to fade after this…
export const IDLE_GONE_MS = 12000;    // …and is fully faded by this
const MIN_SEGMENT = 40, MAX_SEGMENT = 300, SNAP_DISTANCE = 0.25;

function catmull(p0, p1, p2, p3, t) {
  const t2 = t * t, t3 = t2 * t;
  return [0, 1].map((i) => 0.5 * ((2 * p1[i]) + (-p0[i] + p2[i]) * t + (2 * p0[i] - 5 * p1[i] + 4 * p2[i] - p3[i]) * t2 + (-p0[i] + 3 * p1[i] - 3 * p2[i] + p3[i]) * t3));
}

export function createCursorTrack() {
  let points = [], segments = [], lastArrival = null, lastMove = null, sheet = null;
  return {
    /** A new presence point for this person at time `t` (ms). A sheet change starts a fresh track. */
    push(point, t, sheetId = null) {
      if (!point || !point.every(Number.isFinite)) return;
      const previous = points.at(-1);
      if (sheetId !== sheet || !previous || Math.hypot(point[0] - previous[0], point[1] - previous[1]) > SNAP_DISTANCE) {
        sheet = sheetId; points = [point]; segments = []; lastArrival = t; lastMove = t;
        return;
      }
      if (point[0] === previous[0] && point[1] === previous[1]) { lastArrival = t; return; }   // heartbeat: same place
      const duration = Math.min(MAX_SEGMENT, Math.max(MIN_SEGMENT, t - (lastArrival ?? t)));
      points = [...points.slice(-3), point];
      const start = Math.max(t, segments.at(-1)?.end ?? t);
      const n = points.length;
      segments.push({ start, end: start + duration, p0: points[Math.max(0, n - 3)], p1: points[n - 2], p2: points[n - 1], p3: points[n - 1] });
      // a backlog never builds up: skip ahead so the cursor is at most two segments behind
      while (segments.length > 2) segments.shift();
      lastArrival = t; lastMove = t;
    },
    /** Where to draw the cursor at time `t`. */
    sample(t) {
      if (!points.length) return null;
      while (segments.length && segments[0].end <= t) {
        if (segments.length === 1) { const done = segments[0]; segments = []; return done.p2; }
        segments.shift();
      }
      const seg = segments[0];
      if (!seg) return points.at(-1);
      if (t <= seg.start) return seg.p1;
      const raw = (t - seg.start) / (seg.end - seg.start);
      const eased = raw < 0.5 ? 2 * raw * raw : 1 - (-2 * raw + 2) ** 2 / 2;   // ease in-out
      const curve = catmull(seg.p0, seg.p1, seg.p2, seg.p3, eased);
      // a spline can overshoot on a sharp reversal; keep it within the segment's box
      return [0, 1].map((i) => Math.min(Math.max(curve[i], Math.min(seg.p1[i], seg.p2[i]) - 0.01), Math.max(seg.p1[i], seg.p2[i]) + 0.01));
    },
    /** 1 while moving, easing to 0 after IDLE_FADE_MS still; never below 0. */
    opacity(t) {
      if (lastMove == null) return 0;
      const still = t - lastMove;
      if (still <= IDLE_FADE_MS) return 1;
      return Math.max(0, 1 - (still - IDLE_FADE_MS) / (IDLE_GONE_MS - IDLE_FADE_MS));
    },
    /** True while a segment is still animating (the renderer keeps its frame loop only while needed). */
    moving(t) { return segments.some((s) => s.end > t); },
    get sheet() { return sheet; },
  };
}

