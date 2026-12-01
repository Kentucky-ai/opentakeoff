// Ported from Kentucky AI research opentakeoff/web/src/lib/linear/network.ts @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
// Branches and joins between runs (plans/03-research/04-general-linear-
// takeoff-research.md §8). Pure, React-free, DOM-free; shared by the canvas
// and MCP.
//
// Runs on a sheet are separate shapes, but in the field they connect: a
// branch tees into a main, two runs butt end to end, a downspout leader
// drops off a gutter, two runs cross without connecting. This classifies
// those relationships from geometry at a stated tolerance, so an end that
// meets another run is not priced as a free end (no end cap where the gutter
// carries on), a tee is counted once, and a crossing is visible:
//   - end_join: an end of A within tol of an end of B;
//   - tee:      an end of A within tol of the INTERIOR of one of B's segments
//               (more than tol from B's own ends) — A branches into B;
//   - crossing: a segment of A properly intersects a segment of B away from
//               both runs' vertices.
// One record per relationship; `a`/`b` are ordered so the record is
// deterministic (end_join: lower id first; tee: the branch is `a`).
import type { RunEndKind } from "./types.ts";

export interface RunRef { id: string; pts: Array<[number, number]> }
export interface RunConnection {
  kind: "end_join" | "tee" | "crossing";
  a: { id: string; end?: "start" | "end"; seg?: number };
  b: { id: string; end?: "start" | "end"; seg?: number };
  at: [number, number];
}
export interface RunNetwork {
  connections: RunConnection[];
  /** Per run: the end kinds geometry implies ("joined"/"tee"), only for ends
   *  that meet something; an end not listed stays as the run itself says. */
  ends: Record<string, { start?: RunEndKind; end?: RunEndKind }>;
}

function projT(p: [number, number], a: [number, number], b: [number, number]): { t: number; d: number; q: [number, number] } {
  const dx = b[0] - a[0], dy = b[1] - a[1], l2 = dx * dx + dy * dy;
  let t = l2 ? ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2 : 0;
  t = Math.max(0, Math.min(1, t));
  const q: [number, number] = [a[0] + t * dx, a[1] + t * dy];
  return { t, d: Math.hypot(p[0] - q[0], p[1] - q[1]), q };
}

function segIntersect(p: [number, number], p2: [number, number], q: [number, number], q2: [number, number]): [number, number] | null {
  const r = [p2[0] - p[0], p2[1] - p[1]], s = [q2[0] - q[0], q2[1] - q[1]];
  const den = r[0] * s[1] - r[1] * s[0];
  if (Math.abs(den) < 1e-12) return null; // parallel/collinear: not a crossing
  const t = ((q[0] - p[0]) * s[1] - (q[1] - p[1]) * s[0]) / den;
  const u = ((q[0] - p[0]) * r[1] - (q[1] - p[1]) * r[0]) / den;
  if (t <= 0 || t >= 1 || u <= 0 || u >= 1) return null;
  return [p[0] + t * r[0], p[1] + t * r[1]];
}

/** Classify every join/tee/crossing among `runs` at `tolPx`. */
export function connectRuns(runs: RunRef[], tolPx: number): RunNetwork {
  const connections: RunConnection[] = [];
  const ends: RunNetwork["ends"] = {};
  const setEnd = (id: string, end: "start" | "end", kind: RunEndKind) => {
    const e = (ends[id] ??= {});
    // a tee is the stronger statement about an end than a butt join
    if (e[end] !== "tee") e[end] = kind;
  };
  const endPts = (r: RunRef) => [["start", r.pts[0]], ["end", r.pts[r.pts.length - 1]]] as const;
  const isClosed = (r: RunRef) => r.pts.length >= 4 && Math.hypot(r.pts[0][0] - r.pts[r.pts.length - 1][0], r.pts[0][1] - r.pts[r.pts.length - 1][1]) <= 0.5;
  const sorted = [...runs].filter((r) => r.pts.length >= 2).sort((x, y) => (x.id < y.id ? -1 : x.id > y.id ? 1 : 0));

  for (let i = 0; i < sorted.length; i++) {
    for (let j = 0; j < sorted.length; j++) {
      if (i === j) continue;
      const A = sorted[i], B = sorted[j];
      if (!isClosed(A)) {
        for (const [endName, ep] of endPts(A)) {
          // end_join (record once, from the lower-id side)
          let joined = false;
          for (const [bEnd, bp] of endPts(B)) {
            if (Math.hypot(ep[0] - bp[0], ep[1] - bp[1]) <= tolPx) {
              joined = true;
              setEnd(A.id, endName, "joined");
              if (i < j) connections.push({ kind: "end_join", a: { id: A.id, end: endName }, b: { id: B.id, end: bEnd }, at: [ep[0], ep[1]] });
            }
          }
          if (joined) continue;
          // tee: A's end on the interior of a B segment
          for (let k = 0; k < B.pts.length - 1; k++) {
            const pr = projT(ep, B.pts[k], B.pts[k + 1]);
            if (pr.d > tolPx) continue;
            const nearBEnd = !isClosed(B) && (Math.hypot(pr.q[0] - B.pts[0][0], pr.q[1] - B.pts[0][1]) <= tolPx
              || Math.hypot(pr.q[0] - B.pts[B.pts.length - 1][0], pr.q[1] - B.pts[B.pts.length - 1][1]) <= tolPx);
            if (nearBEnd) continue;
            setEnd(A.id, endName, "tee");
            connections.push({ kind: "tee", a: { id: A.id, end: endName }, b: { id: B.id, seg: k }, at: [+pr.q[0].toFixed(2), +pr.q[1].toFixed(2)] });
            break;
          }
        }
      }
      // crossings, once per unordered pair
      if (i < j) {
        for (let a = 0; a < A.pts.length - 1; a++) {
          for (let b = 0; b < B.pts.length - 1; b++) {
            const x = segIntersect(A.pts[a], A.pts[a + 1], B.pts[b], B.pts[b + 1]);
            if (!x) continue;
            const nearVertex = [A.pts[a], A.pts[a + 1], B.pts[b], B.pts[b + 1]].some((v) => Math.hypot(v[0] - x[0], v[1] - x[1]) <= tolPx);
            if (nearVertex) continue; // that is a join or tee, handled above
            connections.push({ kind: "crossing", a: { id: A.id, seg: a }, b: { id: B.id, seg: b }, at: [+x[0].toFixed(2), +x[1].toFixed(2)] });
          }
        }
      }
    }
  }
  return { connections, ends };
}

/** This run's share of the network: the connections it takes part in, and
 *  which of them it COUNTS for pricing so a relationship is priced once — the
 *  branch counts its tee, the lower id counts an end join or crossing. */
export function runConnections(net: RunNetwork, id: string): { kind: RunConnection["kind"]; counts: boolean; at: [number, number]; other: string }[] {
  const out: { kind: RunConnection["kind"]; counts: boolean; at: [number, number]; other: string }[] = [];
  for (const c of net.connections) {
    if (c.a.id === id) out.push({ kind: c.kind, counts: true, at: c.at, other: c.b.id });
    else if (c.b.id === id) out.push({ kind: c.kind, counts: false, at: c.at, other: c.a.id });
  }
  return out;
}

/** A copy of `run` whose ends reflect the network: an end that meets another
 *  run reads "joined"/"tee" unless the estimator stated that end explicitly. */
export function withNetworkEnds<T extends { ends?: { at: "start" | "end"; kind: RunEndKind; vertex: number; manual?: boolean }[] }>(run: T, ends: { start?: RunEndKind; end?: RunEndKind } | undefined): T {
  if (!ends || !run.ends) return run;
  return { ...run, ends: run.ends.map((e) => (!e.manual && ends[e.at] ? { ...e, kind: ends[e.at]! } : e)) };
}
