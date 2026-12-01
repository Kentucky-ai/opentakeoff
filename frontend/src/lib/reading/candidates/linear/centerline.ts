// Ported from Kentucky AI research opentakeoff/web/src/lib/linear/centerline.ts @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
// SHOULD THIS BE ON THE SHARED PATH? Yes (AUDIT-ME06). A double-line duct is
// two drawn rails; its physical length runs along the centerline between
// them, not along whichever rail was clicked. This reconstructs that
// centerline from a walked rail, for MCP trace_run and the canvas alike:
// every walked rail segment is paired with its parallel partner
// (findParallelPartner, the WP4.1 geometry), the partner must stay on one
// side of travel, and the rail is offset by half the measured width with
// mitred corners. Too little pairing, a partner that switches sides, or a
// walk that wrapped from one rail onto the other around an end cap is
// reported, never forced; the single-line reading stays the fallback.
import type { SegmentIndex } from './index.ts';
import { findParallelPartner } from './pair.ts';
import type { RunSize } from './types.ts';

export interface CenterlineReading {
  status: 'paired' | 'single_line';
  /** Why the single-line reading stands, or what still needs review. */
  reason?: string;
  points?: Array<[number, number]>;
  length_px?: number;
  /** The drawn width between rails (index px), and in inches at the sheet's scale. */
  width_px?: number;
  width_in?: number | null;
  /** Fraction of the walked length with a paired rail. */
  coverage: number;
  rails: { walked: number[]; partners: number[] };
  /** The read size disagrees with the drawn width (beyond 2 in or 15%). */
  size_conflict?: { label_in: number; drawn_in: number };
}

/** A walk "like this line" (a trade line traced by its look) is measured along
 *  the line clicked. Its candidates are every stroke drawn the same way, so a
 *  duct's partner-rail search pairs it with whatever parallel line of that
 *  look lies near (VA589 AE103's gutter, with an eave line 12.8 in off). A
 *  heavy trade line drawn as a shape already traces as its centerline
 *  (band.ts). The canvas and MCP trace_run both take this reading for such
 *  walks. */
export const LIKE_SEED_CENTERLINE: CenterlineReading = Object.freeze({
  status: 'single_line', coverage: 0, rails: { walked: [], partners: [] },
  reason: 'a line traced like the one clicked is measured along that line; a heavy line drawn as a shape is already measured on its centerline',
}) as CenterlineReading;

const MIN_COVERAGE = 0.8;
const MAX_WIDTH_FT = 8; // 96 in, the WP4.1 pair-search bound
const WIDTH_SPREAD = 0.15;

function segEnds(index: SegmentIndex, s: number): [number, number, number, number] {
  return [index.segs[s * 4], index.segs[s * 4 + 1], index.segs[s * 4 + 2], index.segs[s * 4 + 3]];
}

/** The walked rail's interval for each walk segment, by order or by geometry. */
function intervalSegs(points: Array<[number, number]>, segs: number[], index: SegmentIndex): Array<number | null> {
  if (segs.length === points.length - 1) return segs.slice();
  return points.slice(0, -1).map((a, i) => {
    const b = points[i + 1];
    const near = (x: number, y: number, p: [number, number]) => Math.hypot(p[0] - x, p[1] - y) <= 1e-3;
    return segs.find((s) => { const e = segEnds(index, s); return (near(e[0], e[1], a) && near(e[2], e[3], b)) || (near(e[0], e[1], b) && near(e[2], e[3], a)); }) ?? null;
  });
}

const labelWidthIn = (size: RunSize | null | undefined): number | null => {
  if (!size) return null;
  if (size.kind === 'rect') return size.w_in;
  if (size.kind === 'round') return size.d_in;
  if (size.kind === 'oval') return size.major_in;
  return null;
};

export function reconstructCenterline(index: SegmentIndex, points: Array<[number, number]>, segs: number[], pxPerFt: number,
  opts: { filter?: (seg: number) => boolean; size?: RunSize | null } = {}): CenterlineReading {
  const walked = intervalSegs(points, segs, index);
  // findParallelPartner bounds the offset at MAX_OFFSET_IN x its scale
  // argument, so it is given px per INCH here: a partner at most 96 in away
  // (the walker passes px per foot for its own looser twin check).
  const partners = walked.map((s) => (s == null ? null : findParallelPartner(index, s, pxPerFt / 12, opts.filter)));
  const rails = { walked: walked.filter((s): s is number => s != null), partners: partners.filter((s): s is number => s != null) };
  const lengths = points.slice(0, -1).map((a, i) => Math.hypot(points[i + 1][0] - a[0], points[i + 1][1] - a[1]));
  const total = lengths.reduce((n, l) => n + l, 0);
  const paired = lengths.reduce((n, l, i) => n + (partners[i] != null ? l : 0), 0);
  const coverage = total > 0 ? paired / total : 0;
  const single = (reason: string): CenterlineReading => ({ status: 'single_line', reason, coverage, rails });
  if (points.length < 2 || total <= 0) return single('no walked length');
  if (coverage < MIN_COVERAGE) return single(`only ${Math.round(coverage * 100)}% of the walked rail has a parallel partner`);
  const walkedSet = new Set(rails.walked);
  if (rails.partners.some((p) => walkedSet.has(p))) return single('the walk followed both rails (around an end cap or fillet); trace one rail');
  // Signed offset of each partner from its walked segment, relative to travel.
  const offsets = points.slice(0, -1).map((a, i) => {
    const p = partners[i];
    if (p == null) return null;
    const b = points[i + 1], len = lengths[i];
    const ux = (b[0] - a[0]) / len, uy = (b[1] - a[1]) / len;
    const e = segEnds(index, p);
    const mx = (e[0] + e[2]) / 2, my = (e[1] + e[3]) / 2;
    return (mx - a[0]) * uy - (my - a[1]) * ux; // >0: partner to the right of travel (screen y down)
  });
  const known = offsets.filter((o): o is number => o != null);
  if (!(known.every((o) => o > 0) || known.every((o) => o < 0))) return single('the paired rail switches sides along the walk');
  const widths = known.map(Math.abs).sort((a, b) => a - b);
  const width = widths[Math.floor(widths.length / 2)];
  if (pxPerFt > 0 && width / pxPerFt > MAX_WIDTH_FT) return single(`the parallel line is ${((width / pxPerFt) * 12).toFixed(0)} in away, wider than a duct`);
  if (widths[widths.length - 1] - widths[0] > width * WIDTH_SPREAD * 2) return single('the drawn width changes along the walk (a transition): review it as separate runs');
  const side = known[0] > 0 ? 1 : -1, h = width / 2;
  // Offset each interval toward its partner by half the width; join with mitres.
  const lines = points.slice(0, -1).map((a, i) => {
    const b = points[i + 1], len = lengths[i];
    const ux = (b[0] - a[0]) / len, uy = (b[1] - a[1]) / len;
    const nx = uy * side, ny = -ux * side; // the normal pointing at the partner
    return { a: [a[0] + nx * h, a[1] + ny * h] as [number, number], ux, uy };
  });
  const out: Array<[number, number]> = [lines[0].a];
  for (let i = 1; i < lines.length; i++) {
    const L1 = lines[i - 1], L2 = lines[i];
    const det = L1.ux * L2.uy - L1.uy * L2.ux;
    if (Math.abs(det) < 1e-9) { out.push(L2.a); continue; } // straight on: no corner
    const t = ((L2.a[0] - L1.a[0]) * L2.uy - (L2.a[1] - L1.a[1]) * L2.ux) / det;
    out.push([L1.a[0] + L1.ux * t, L1.a[1] + L1.uy * t]);
  }
  const last = points[points.length - 1], L = lines[lines.length - 1];
  out.push([last[0] + L.uy * side * h, last[1] - L.ux * side * h]);
  const length_px = out.slice(1).reduce((n, p, i) => n + Math.hypot(p[0] - out[i][0], p[1] - out[i][1]), 0);
  const width_in = pxPerFt > 0 ? +((width / pxPerFt) * 12).toFixed(2) : null;
  const label = labelWidthIn(opts.size);
  const conflict = label != null && width_in != null && Math.abs(label - width_in) > Math.max(2, label * WIDTH_SPREAD)
    ? { label_in: label, drawn_in: width_in } : undefined;
  return { status: 'paired', points: out, length_px, width_px: width, width_in, coverage, rails,
    ...(coverage < 1 ? { reason: `${Math.round((1 - coverage) * 100)}% of the walk had no partner and is offset at the measured width` } : {}),
    ...(conflict ? { size_conflict: conflict } : {}) };
}
