import { deviceSeed, findDevices } from "./deviceSweep.js";
import { compactSeed, compactSearch } from "./compactSymbols.js";
import {inlineQuestions,learnLegend} from "./reading/symbolExtras.mjs";
import {clusterSweepQuestions} from "./sweepQuestions.mjs";
// The canvas Symbol tool's sweep. computeSweep is the entry the worker and the in-thread fallback share: it runs
// the engine the request names — "v2" (OpenTakeoff's precise matcher, what the canvas Symbol tool always sweeps with)
// or "v1" (this app's older matcher, kept for callers that name it or name no engine) — and, for v2, the cross-sheet match.
// computeCanvasSweep below is the v2 sweep as one pure computation: the seed's fingerprint, the shared matcher (with
// its nested rigid baseline) and the review lane's one-question-per-spot clustering. It is GEOMETRY ONLY by default:
// the PDF's text layer masks tag strokes out of the linework, but no drawn tag is read, attached to a placement, or
// allowed to promote/demote one — a nearby "VAV-3" must never make an AHU glyph a VAV. `labels: true` restores the
// label layer and rigid/affine label arbitration for research callers. It runs in symbolsweep.worker.ts so a dense sheet's sweep (measured 5-7 s on a 10k-38k segment plan with
// the default affine refinement) never blocks the page; when Workers are unavailable the canvas calls it in-thread.
// This app's default rides along: richer variants (extra linework past SWEEP_EXTRA_MAX) are questions, never silent
// matches — `variantGuard: false` gives OpenTakeoff's contained-seed behaviour.
import { sweepSymbols, matchSymbol, SWEEP_TOL_PX, fingerprintSymbol, assertDistinctiveSymbolSeed, affineOptionsFromWire, AFFINE_WIRE_DEFAULT } from "./symbolsweep.ts";
import { sweepSymbols as sweepSymbolsDefault, sweepAcrossSheets } from "./symbolsweep.js";
import { labelPlacements, reconcileSweepLabels, positionMatchesToClosestReading, arbitrateAffineAgainstRigidLabels, sweepTransformCompetition,
  LABEL_CORROBORATION_SCORE_LOW } from "./symbollabels.ts";

type Pt = [number, number];
type Span = { x0: number; y0: number; x1: number; y1: number; [k: string]: unknown };

// PDF.js already applies the font size to item width and height. Follow
// the baseline and the up vector so rotated letters stay in their device.
export function sweepSpan(str: string, t: ArrayLike<number>, w: number, h: number): Span {
  const advance = Math.hypot(t[0], t[1]), up = Math.hypot(t[2], t[3]);
  const dx = advance ? w * t[0] / advance : w, dy = advance ? w * t[1] / advance : 0;
  const ux = up ? h * t[2] / up : 0, uy = up ? h * t[3] / up : -h;
  return { str,
    x0: t[4] + Math.min(0, dx) + Math.min(0, ux), x1: t[4] + Math.max(0, dx) + Math.max(0, ux),
    y0: t[5] + Math.min(0, dy) + Math.min(0, uy), y1: t[5] + Math.max(0, dy) + Math.max(0, uy) };
}

export interface CanvasSweepInput { segs: ArrayLike<number>; meta?: ArrayLike<number>; rect: [Pt, Pt]; lum?: unknown; spans: Span[]; variantGuard?: boolean; labels?: boolean; penGate?: boolean; sizes?: SweepSizes }

/** The pen gate's luminance tolerance: the same shape in a pen this much lighter or darker than the seed's (gray
 * existing vs black new, a screened demolition layer) is a question, not a match. */
export const PEN_GATE_TOL = 48;
/** Stroke luminance at or above this is white: invisible on the sheet. */
export const INVISIBLE_LUM = 250;
export type FilteredLetteringSummary = { count: number; seed: string; labels: Record<string, number> };
export type CanvasSweepOutput =
  | { ok: false; refusal: string }
  | { ok: true; seed: { center: Pt; segments: number; length_px: number; label: unknown; word?: string; cropped?: { segments: number; share: number } }; matches: any[]; questions: any[]; complete: boolean; considered: number; dropped: number; off_pen_pattern?: number; fill_pattern?: number; filtered_lettering?: FilteredLetteringSummary; filtered_interior?: number; suppressed_low_confidence?: number; transformCompetition?: unknown };


/** The seed at the sizes a plan draws one symbol at (parity with backend/seed_sweep.py, same ratios and rules). A roof curb,
 * a floor drain or a cabinet is drawn to the unit's own size (USDA AE121: curbs at 3'-1", 2'-9" and 2'-9" — the first is
 * 1.12x the others), so a marquee on one finds only itself at 1:1. "off": 1:1 only; "auto" (default): the short ladder;
 * "all": the long ladder (the person asked for other sizes). Every ratio runs with every gate (the same options as the
 * 1:1 sweep); a placement at another size counts only as a full match whose unmatched extra linework is at most
 * SIZE_EXTRA_MAX (server: 90% of the local ink explained), clear of every placement already found. A plain circle is
 * swept at 1:1 only (at another size it is every bubble on the sheet). */
export type SweepSizes = "off" | "auto" | "all";
export const SIZE_LADDER = [0.85, 0.9, 1.1, 1.15] as const;
export const SIZE_LADDER_ALL = [0.8, 0.85, 0.9, 0.95, 1.05, 1.1, 1.15, 1.2, 1.25] as const;
export const SIZE_EXTRA_MAX = 0.1;
/** A size step of 10% must move the symbol's far edge by more than twice the match tolerance, or the ladder cannot tell
 * one size from the next and would count a different-size symbol (a 0.7x duplex, 26 px across, passes at 0.85): below this
 * footprint (diagonal, px) the ladder stands down and the "a different size is a question" rule (SIZE_TOL) stands. */
export const SIZES_MIN_FOOTPRINT = 60;
/** ...and the seed must be a real symbol, not a box: with fewer strokes than this (a room's or a rectangle's outline: 7
 * segments on the demo finish plan) every similar rectangle a size or two off would be a "size variant". */
export const SIZES_MIN_SEGMENTS = 24;

/** backend/electrical_symbols.plain_circle over the fingerprint's centroid-relative segments. */
export function plainCircle(rel: number[][], tol = 0.08): boolean {
  if (rel.length < 6) return false;
  const xs: number[] = [], ys: number[] = [];
  for (const [ax, ay, bx, by] of rel) { xs.push(ax, bx); ys.push(ay, by); }
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const w = x1 - x0, h = y1 - y0;
  if (Math.min(w, h) <= 0 || Math.abs(w - h) > tol * Math.max(w, h)) return false;
  const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, R = (w + h) / 4;
  let rMax = 0, mMax = 0;
  for (const [ax, ay, bx, by] of rel) {
    rMax = Math.max(rMax, Math.abs(Math.hypot(ax - cx, ay - cy) - R), Math.abs(Math.hypot(bx - cx, by - cy) - R));
    mMax = Math.max(mMax, Math.abs(Math.hypot((ax + bx) / 2 - cx, (ay + by) / 2 - cy) - R));
  }
  return rMax <= tol * R && mMax <= 1.5 * tol * R;
}

/** The ladder's extra matches for one sheet: `have` is every placement the 1:1 sweep found (matches, near-misses, the
 * seed), `opts` the 1:1 sweep's own matchSymbol options. */
export function sizeVariantMatches(fp: any, segs: number[], opts: Record<string, unknown>, have: Pt[], sizes: SweepSizes = "auto"): any[] {
  if (sizes === "off" || fp.footprint < SIZES_MIN_FOOTPRINT || fp.segments < SIZES_MIN_SEGMENTS || plainCircle(fp.rel)) return [];
  const ladder = sizes === "all" ? SIZE_LADDER_ALL : SIZE_LADDER;
  const out: any[] = [];
  const seen: Pt[] = [...have];
  for (const k of ladder) {
    // matchSymbol multiplies the fingerprint by opts.scale: a sheet symbol k times the seed's is swept at scale k
    let m: any;
    // matchSymbol widens the tolerance when the seed is magnified (its jitter magnifies with it); a size variant is another
    // drawn symbol, not a magnified copy, so the tolerance stays the 1:1 one (a 0.7x symbol must not pass at 0.85)
    const tolPx = ((opts.tolPx as number | undefined) ?? SWEEP_TOL_PX) / Math.max(1, k);
    try { m = matchSymbol(fp, segs, { ...opts, tolPx, scale: k } as never); } catch { continue; }
    for (const hit of m.matches as any[]) {
      if ((hit.extra ?? 0) > SIZE_EXTRA_MAX) continue;
      if (seen.some((a) => Math.hypot(a[0] - hit.at[0], a[1] - hit.at[1]) < Math.max(6, 0.5 * fp.footprint * Math.min(1, k)))) continue;
      seen.push(hit.at);
      out.push({ ...hit, scale: k });
    }
  }
  return out;
}

/** Strokes shorter than this (px) that continue one another end to start, in one pen, are one flattened curve. */
const MICRO_LEN = 1;
const MICRO_JOIN = 0.05;
/** A flattened curve spans at least this many px corner to corner; smaller chains are specks, kept as drawn. */
const MICRO_MIN_EXTENT = 4;
/** Chord tolerance (px) for a flattened curve: well inside every matching tolerance. */
const MICRO_EPS = 0.2;

/** Douglas-Peucker over a flat [x0,y0,x1,y1,...] point chain. */
function simplifyChain(p: number[], eps: number): number[] {
  const n=p.length/2, keep=new Uint8Array(n); keep[0]=keep[n-1]=1;
  const stack: [number,number][]=[[0,n-1]];
  while(stack.length){
    const [a,b]=stack.pop() as [number,number];
    const ax=p[2*a],ay=p[2*a+1],dx=p[2*b]-ax,dy=p[2*b+1]-ay,L=Math.hypot(dx,dy);
    let best=-1,far=eps;
    for(let k=a+1;k<b;k++){
      const d=L?Math.abs((p[2*k]-ax)*dy-(p[2*k+1]-ay)*dx)/L:Math.hypot(p[2*k]-ax,p[2*k+1]-ay);
      if(d>far){far=d;best=k;}
    }
    if(best>=0){keep[best]=1;stack.push([a,best],[best,b]);}
  }
  const out: number[]=[];
  for(let k=0;k<n;k++)if(keep[k])out.push(p[2*k],p[2*k+1]);
  return out;
}

export function symbolLinework(segs: ArrayLike<number>, meta?: ArrayLike<number>, lum?: ArrayLike<number>) {
  const ink: number[]=[], flags: number[]=[], light: number[]=[];
  let chain: number[]=[], chainF=0, chainL: number|undefined;
  const flush=()=>{
    if(!chain.length)return;
    // a chain smaller than MICRO_MIN_EXTENT is a speck-sized mark (a hanger rod's 2 px circle), finer than any
    // matching tolerance: left in its pieces, as drawn — joined, its chords became the seed's rarest strokes and
    // displaced the outline as matching anchors
    let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
    for(let k=0;k+1<chain.length;k+=2){x0=Math.min(x0,chain[k]);x1=Math.max(x1,chain[k]);y0=Math.min(y0,chain[k+1]);y1=Math.max(y1,chain[k+1]);}
    const pts=chain.length>4&&Math.hypot(x1-x0,y1-y0)>=MICRO_MIN_EXTENT?simplifyChain(chain,MICRO_EPS):null;
    if(!pts){
      for(let k=0;k+3<chain.length;k+=2){ink.push(chain[k],chain[k+1],chain[k+2],chain[k+3]);flags.push(chainF);if(lum)light.push(chainL as number);}
      chain=[];return;
    }
    for(let k=0;k+3<pts.length;k+=2){ink.push(pts[k],pts[k+1],pts[k+2],pts[k+3]);flags.push(chainF);if(lum)light.push(chainL as number);}
    chain=[];
  };
  for(let i=0;i+3<segs.length;i+=4) {
    const n=i/4;
    // Clip-only paths are invisible. The backend already excludes them;
    // allowing them into the manual fingerprint creates phantom variants.
    if(((meta?.[n]||0)&2) || (segs[i]===segs[i+2]&&segs[i+1]===segs[i+3]))continue;
    // white ink prints nothing on the paper: a text mask's border (the white box behind a tag's lettering) is not
    // part of any symbol, on the seed or on the sheet (2026-10-22 corpus benchmark: 4 of a keynote hexagon's 10 seed
    // strokes were its invisible mask, and instances whose mask had 3 sides fell to questions)
    if(lum && (lum[n] ?? 0) >= INVISIBLE_LUM)continue;
    // MICRO CHAINS: a curve flattened into a run of sub-pixel pieces (a thermostat's ring in 236 strokes of 0.2-0.5 px)
    // is one polyline, chord-simplified here; piece by piece most of it fell under the matcher's minimum stroke length
    // and the seed kept a fifth of its ring
    const len=Math.hypot(segs[i+2]-segs[i],segs[i+3]-segs[i+1]);
    const f=meta?.[n]||0, l=lum?.[n];
    if(len<MICRO_LEN && chain.length && chainF===f && chainL===l
      && Math.hypot(chain[chain.length-2]-segs[i],chain[chain.length-1]-segs[i+1])<=MICRO_JOIN){
      chain.push(segs[i+2],segs[i+3]);continue;
    }
    flush();
    if(len<MICRO_LEN){chain=[segs[i],segs[i+1],segs[i+2],segs[i+3]];chainF=f;chainL=l;continue;}
    ink.push(segs[i],segs[i+1],segs[i+2],segs[i+3]);
    flags.push(f);if(lum)light.push(l as number);
  }
  flush();
  return {segs:ink,meta:flags,...(lum?{lum:light}:{})};
}

/** A placement fitted at another overall size than the seed (the geometric mean of its fitted axis scales off 1 by
 * more than this) is a question, never a match: a smaller circle with other lettering is a nurse-call station, not
 * the speaker seeded (2026-10-22 corpus benchmark, Northport T101.1). Squash and skew alone (one axis) still match. */
export const SIZE_TOL = 0.15;
/** Off-pen look-alikes this many times the matches (and at least OFFPEN_FLOOR) are a background pattern drawn in
 * another pen — a gray ceiling grid under a troffer seed returned 915 "different pen" questions (2026-10-22 corpus
 * benchmark) — not devices to review one by one: they are counted, not listed. A demolition plan's 44 gray existing
 * receptacles beside 25 new ones stay questions. */
const OFFPEN_RATIO = 3;
const OFFPEN_FLOOR = 60;
function offPenQuestions(offPen: Pt[], nMatches: number): { listed: Pt[]; suppressed: number } {
  return offPen.length > Math.max(OFFPEN_FLOOR, OFFPEN_RATIO * nMatches)
    ? { listed: [], suppressed: offPen.length } : { listed: offPen, suppressed: 0 };
}
const OFFPEN_REASON = "the same shape drawn in a different pen (lighter or darker) than the seed — existing vs new, demolition, or another system; count it under its own condition or confirm it belongs to this one";

function sizeOf(m: any): number | null {
  const t = m?.transform;
  return t && Number.isFinite(t.scale_x) && Number.isFinite(t.scale_y) ? Math.sqrt(Math.abs(t.scale_x * t.scale_y)) : null;
}

/** FILL (2026-10-22 corpus benchmark): an emergency troffer is the plain troffer with a shaded half, a GFCI or
 * switched receptacle the plain one with a filled half — the outlines are identical, only the fill differs. Fills
 * arrive as fill-only paths (SEG_FILLONLY) whose outline the matcher sees as ordinary strokes. The perimeter of DARK
 * fill (luminance under FILL_DARK; a near-white fill prints like no fill) within a placement's footprint is compared
 * with the seed's: fill where the seed has none, or none where the seed is filled, is a question. */
const SEG_FILLONLY = 4;
const FILL_DARK = 200;
export const FILL_SHARE = 0.18;     // dark fill perimeter, as a share of the seed's ink, that makes a symbol "filled"

export type FillIndex = { mid: Float64Array; len: Float64Array };
export function fillIndex(segs: ArrayLike<number>, meta?: ArrayLike<number>, lum?: ArrayLike<number>): FillIndex | null {
  if (!meta || !lum) return null;
  const mid: number[] = [], len: number[] = [];
  // One fill is ONE perimeter: the same outline painted twice (a fill and its stroked copy, or the same path emitted
  // twice by the PDF reader) must not count twice, or the browser's PDF reading (once) and the server's (twice) put a
  // GFCI's filled half on opposite sides of the share. Endpoints rounded to 0.1 px, either direction.
  const seen = new Set<string>();
  for (let n = 0, i = 0; i + 3 < segs.length; i += 4, n++) {
    if (!((meta[n] || 0) & SEG_FILLONLY) || (lum[n] ?? 255) >= FILL_DARK) continue;
    const a = `${Math.round(segs[i] * 10)},${Math.round(segs[i + 1] * 10)}`, b = `${Math.round(segs[i + 2] * 10)},${Math.round(segs[i + 3] * 10)}`;
    const key = a < b ? `${a}|${b}` : `${b}|${a}`;
    if (seen.has(key)) continue;
    seen.add(key);
    mid.push((segs[i] + segs[i + 2]) / 2, (segs[i + 1] + segs[i + 3]) / 2);
    len.push(Math.hypot(segs[i + 2] - segs[i], segs[i + 3] - segs[i + 1]));
  }
  return len.length ? { mid: Float64Array.from(mid), len: Float64Array.from(len) } : { mid: new Float64Array(0), len: new Float64Array(0) };
}
export function fillNear(ix: FillIndex, at: Pt, r: number): number {
  let t = 0;
  for (let k = 0; k < ix.len.length; k++) if (Math.hypot(ix.mid[2 * k] - at[0], ix.mid[2 * k + 1] - at[1]) <= r) t += ix.len[k];
  return t;
}

/** Maximum low-confidence questions returned to the review panel on noisy sheets: keeps the strongest near-misses
 * at the top and discloses any suppressed tail instead of forcing an estimator to click through 100+ weak hits. */
export const MAX_REVIEW_QUESTIONS = 40;
/** Pattern-flood thresholds for blank/fill look-alikes (mirrors OFFPEN_RATIO / OFFPEN_FLOOR). */
const FILL_FLOOD_RATIO = 3;
const FILL_FLOOD_FLOOR = 40;
const BLANK_LETTERING_RATIO = 3;
const BLANK_LETTERING_FLOOR = 40;

/** Extreme affine distortion bounds for review questions: a circle squashed to 0.5x width or sheared 18 deg is
 * another shape altogether (an oval door tag or wall corner), never a near-miss worth asking about. */
const BOUNDS_MIN_SCALE = 0.75;
const BOUNDS_MAX_SCALE = 1.33;
const BOUNDS_MAX_SHEAR_DEG = 12;

type RawSpanBox = { str: string; cx: number; cy: number; h: number };

/** LETTERING & KEYED-NOTE IDENTITY: a box with "WAP" vs "MM", a keyed-note bubble holding "1" vs "2"/"3"/"4"/"5",
 * or a stacked detail/section bubble holding "1 / A-502" vs "2 / A-502" are DIFFERENT symbols in the same outline.
 * Reading spans in deterministic visual order (top-to-bottom lines, left-to-right within each line) handles both
 * single-token tags ("1", "12", "1A", "WAP") and two-line callout bubbles ("1/A300C", "1/A502", "1/A1201") while
 * leaving sequential 3-digit numbering ("101", "102", "103A") untouched as non-identity. */
function spansInBox(spans: Span[] | undefined, c: Pt, rx: number, ry: number): RawSpanBox[] {
  const out: RawSpanBox[] = [];
  for (const sp of spans || []) {
    const cx = (sp.x0 + sp.x1) / 2, cy = (sp.y0 + sp.y1) / 2;
    if (Math.abs(cx - c[0]) <= rx && Math.abs(cy - c[1]) <= ry) {
      const str = String((sp as any).str ?? (sp as any).text ?? "").toUpperCase().trim();
      if (str) out.push({ str, cx, cy, h: Math.max(1, Math.abs(sp.y1 - sp.y0)) });
    }
  }
  return out;
}

function formatInteriorLines(items: RawSpanBox[]): string[] {
  if (!items.length) return [];
  const sorted = [...items].sort((a, b) => a.cy - b.cy || a.cx - b.cx);
  const lines: RawSpanBox[][] = [];
  for (const it of sorted) {
    const cur = lines[lines.length - 1];
    if (cur) {
      const avgY = cur.reduce((s, r) => s + r.cy, 0) / cur.length;
      const avgH = cur.reduce((s, r) => s + r.h, 0) / cur.length;
      if (Math.abs(it.cy - avgY) <= Math.max(4, 0.45 * avgH)) {
        cur.push(it);
        continue;
      }
    }
    lines.push([it]);
  }
  return lines
    .map((ln) => ln.sort((a, b) => a.cx - b.cx).map((r) => r.str).join("").replace(/[^A-Z0-9$]/g, ""))
    .filter(Boolean);
}

export function interiorTextAt(spans: Span[] | undefined, c: Pt, rx: number, ry: number): string {
  const lines = formatInteriorLines(spansInBox(spans, c, rx, ry));
  return lines.join("/");
}

export function seedWord(spans: Span[] | undefined, rect: [Pt, Pt]): string | null {
  const c: Pt = [(rect[0][0] + rect[1][0]) / 2, (rect[0][1] + rect[1][1]) / 2];
  const lines = formatInteriorLines(spansInBox(spans, c, Math.abs(rect[1][0] - rect[0][0]) / 2, Math.abs(rect[1][1] - rect[0][1]) / 2));
  if (!lines.length) return null;
  if (lines.length === 1) {
    const word = lines[0];
    // Letters ("WAP", "SP", "$") and 1-2 digit keynote/bubble numbers ("1", "2", "12", "1A") are identity.
    // Longer numbers ("101", "103A") and mixed fixture codes ("M1", "C4") are numbering, never identity.
    return (/^[A-Z$]{1,6}$/.test(word) || /^[0-9]{1,2}[A-Z]?$/.test(word)) ? word : null;
  }
  if (lines.length === 2) {
    const [top, bot] = lines;
    const shortTag = (s: string) => /^[0-9]{1,2}[A-Z]?$/.test(s) || /^[A-Z]{1,3}$/.test(s);
    const combined = `${top}/${bot}`;
    // Stacked detail/section/elevation bubble ("1/A300C", "1/A502", "1/A1201", "A/A301"): one short callout index
    // plus a compact second line (sheet/detail ref).
    if ((shortTag(top) || shortTag(bot)) && top.length + bot.length <= 12) return combined;
  }
  return null;
}

type InteriorCore = {
  core: number[][];         // centroid-relative [ax, ay, bx, by, len] segments of the strictly-interior glyph
  outer: number[][];        // centroid-relative [ax, ay, bx, by, len] segments of the enclosing outer frame
  coreLen: number;
  innerBox: [number, number, number, number];  // [x0, y0, x1, y1] inner window in seed-centroid coords
  outerDiag: number;
};

/** Detect a framed symbol containing a disconnected stroked interior glyph (e.g. an AutoCAD SHX digit "1" drawn
 * as vector lines inside a circle/hexagon/box with no PDF text layer). When outer strokes enclose >= 50% of ink
 * and strictly-interior disconnected strokes carry 4%–48% of ink, candidates must match BOTH the interior glyph's
 * recall AND its interior precision independently of the outer frame, so stroked (2)/(3)/(4)/(5) cannot ride the
 * outer circle's ~84% score into matches or questions. */
function extractInteriorCore(fp: any): InteriorCore | null {
  const rel: number[][] | undefined = fp?.rel;
  if (!rel || rel.length < 6 || !(fp.totalLen > 0)) return null;
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const s of rel) {
    x0 = Math.min(x0, s[0], s[2]); x1 = Math.max(x1, s[0], s[2]);
    y0 = Math.min(y0, s[1], s[3]); y1 = Math.max(y1, s[1], s[3]);
  }
  const w = x1 - x0, h = y1 - y0;
  if (w < 8 || h < 8) return null;
  // Connected components over seed segments (endpoint join tolerance 1.5 px)
  const n = rel.length;
  const parent = new Int32Array(n);
  for (let i = 0; i < n; i++) parent[i] = i;
  const find = (a: number): number => { while (parent[a] !== a) { parent[a] = parent[parent[a]]; a = parent[a]; } return a; };
  const unite = (a: number, b: number) => { const ra = find(a), rb = find(b); if (ra !== rb) parent[ra] = rb; };
  const joinTol2 = 1.5 * 1.5;
  for (let i = 0; i < n; i++) {
    const a = rel[i];
    for (let j = i + 1; j < n; j++) {
      const b = rel[j];
      const d00 = (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2;
      const d01 = (a[0] - b[2]) ** 2 + (a[1] - b[3]) ** 2;
      const d10 = (a[2] - b[0]) ** 2 + (a[3] - b[1]) ** 2;
      const d11 = (a[2] - b[2]) ** 2 + (a[3] - b[3]) ** 2;
      if (d00 <= joinTol2 || d01 <= joinTol2 || d10 <= joinTol2 || d11 <= joinTol2) unite(i, j);
    }
  }
  const comps = new Map<number, number[]>();
  for (let i = 0; i < n; i++) {
    const r = find(i);
    const arr = comps.get(r);
    if (arr) arr.push(i); else comps.set(r, [i]);
  }
  if (comps.size < 2) return null;
  const mx = 0.14 * w, my = 0.14 * h;
  const ix0 = x0 + mx, ix1 = x1 - mx, iy0 = y0 + my, iy1 = y1 - my;
  const core: number[][] = [];
  const outer: number[][] = [];
  let coreLen = 0, outerLen = 0;
  let ox0 = Infinity, oy0 = Infinity, ox1 = -Infinity, oy1 = -Infinity;
  let cx0 = Infinity, cy0 = Infinity, cx1 = -Infinity, cy1 = -Infinity;
  for (const idxs of comps.values()) {
    let strictlyIn = true, cLen = 0;
    for (const k of idxs) {
      const s = rel[k];
      cLen += s[4];
      if (s[0] < ix0 || s[0] > ix1 || s[2] < ix0 || s[2] > ix1 || s[1] < iy0 || s[1] > iy1 || s[3] < iy0 || s[3] > iy1) {
        strictlyIn = false;
      }
    }
    if (strictlyIn) {
      coreLen += cLen;
      for (const k of idxs) {
        const s = rel[k];
        core.push(s);
        cx0 = Math.min(cx0, s[0], s[2]); cx1 = Math.max(cx1, s[0], s[2]);
        cy0 = Math.min(cy0, s[1], s[3]); cy1 = Math.max(cy1, s[1], s[3]);
      }
    } else {
      outerLen += cLen;
      for (const k of idxs) {
        const s = rel[k];
        outer.push(s);
        ox0 = Math.min(ox0, s[0], s[2]); ox1 = Math.max(ox1, s[0], s[2]);
        oy0 = Math.min(oy0, s[1], s[3]); oy1 = Math.max(oy1, s[1], s[3]);
      }
    }
  }
  if (!core.length || outerLen < 0.50 * fp.totalLen || coreLen < 0.04 * fp.totalLen || coreLen > 0.48 * fp.totalLen) return null;
  // Outer component(s) must genuinely enclose the interior component(s)
  if (!(ox0 < cx0 && ox1 > cx1 && oy0 < cy0 && oy1 > cy1)) return null;
  return { core, outer, coreLen, innerBox: [ix0, iy0, ix1, iy1], outerDiag: Math.hypot(w, h) };
}

function candidateMatrix(m: any): [number, number, number, number] {
  const s = typeof m?.scale === "number" && Number.isFinite(m.scale) ? m.scale : 1;
  const t = m?.transform;
  if (t && Number.isFinite(t.rotation_deg) && Number.isFinite(t.scale_x) && Number.isFinite(t.scale_y)) {
    const rad = (t.rotation_deg * Math.PI) / 180;
    const cos = Math.cos(rad), sin = Math.sin(rad);
    const sh = Math.tan(((t.shear_deg || 0) * Math.PI) / 180);
    const mx = t.mirrored ? -1 : 1;
    // R * [[1, sh], [0, 1]] * diag(scale_x * mx, scale_y) * s
    const a00 = s * t.scale_x * mx;
    const a01 = s * t.scale_y * sh;
    const a11 = s * t.scale_y;
    return [cos * a00, cos * a01 - sin * a11, sin * a00, sin * a01 + cos * a11];
  }
  const rad = ((m?.rotation || 0) * Math.PI) / 180;
  const cos = Math.cos(rad), sin = Math.sin(rad);
  const mx = m?.mirrored ? -1 : 1;
  return [cos * mx * s, -sin * s, sin * mx * s, cos * s];
}

function ptSegDist(px: number, py: number, ax: number, ay: number, bx: number, by: number): number {
  const dx = bx - ax, dy = by - ay, l2 = dx * dx + dy * dy;
  if (l2 <= 1e-9) return Math.hypot(px - ax, py - ay);
  const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / l2));
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

function buildSegBucket(segs: ArrayLike<number>, cell: number) {
  const cells = new Map<number, number[]>();
  const key = (cx: number, cy: number) => cx * 73856093 ^ cy * 19349663;
  const n = segs.length >> 2;
  for (let i = 0; i < n; i++) {
    const ax = segs[i * 4], ay = segs[i * 4 + 1], bx = segs[i * 4 + 2], by = segs[i * 4 + 3];
    const x0 = Math.floor(Math.min(ax, bx) / cell), x1 = Math.floor(Math.max(ax, bx) / cell);
    const y0 = Math.floor(Math.min(ay, by) / cell), y1 = Math.floor(Math.max(ay, by) / cell);
    // Skip very long spanning lines from per-cell flood (they are walls/runs, never interior glyph strokes)
    if ((x1 - x0 + 1) * (y1 - y0 + 1) > 25) continue;
    for (let cy = y0; cy <= y1; cy++) for (let cx = x0; cx <= x1; cx++) {
      const k = key(cx, cy);
      const a = cells.get(k);
      if (a) a.push(i); else cells.set(k, [i]);
    }
  }
  return { cells, cell, key };
}

function evaluateInteriorCore(
  core: InteriorCore,
  segs: ArrayLike<number>,
  bucket: ReturnType<typeof buildSegBucket>,
  m: any,
): { recall: number; extra: number } {
  const [m00, m01, m10, m11] = candidateMatrix(m);
  const cx = m.at[0], cy = m.at[1];
  const det = m00 * m11 - m01 * m10;
  if (Math.abs(det) < 1e-6) return { recall: 1, extra: 0 };
  const inv00 = m11 / det, inv01 = -m01 / det, inv10 = -m10 / det, inv11 = m00 / det;
  const xf = (x: number, y: number): Pt => [cx + m00 * x + m01 * y, cy + m10 * x + m11 * y];
  const inv = (x: number, y: number): Pt => {
    const dx = x - cx, dy = y - cy;
    return [inv00 * dx + inv01 * dy, inv10 * dx + inv11 * dy];
  };
  const [ix0, iy0, ix1, iy1] = core.innerBox;
  const corners = [xf(ix0, iy0), xf(ix1, iy0), xf(ix1, iy1), xf(ix0, iy1)];
  const pad = 4;
  const bx0 = Math.min(...corners.map((p) => p[0])) - pad;
  const bx1 = Math.max(...corners.map((p) => p[0])) + pad;
  const by0 = Math.min(...corners.map((p) => p[1])) - pad;
  const by1 = Math.max(...corners.map((p) => p[1])) + pad;
  const localIdx = new Set<number>();
  const gx0 = Math.floor(bx0 / bucket.cell), gx1 = Math.floor(bx1 / bucket.cell);
  const gy0 = Math.floor(by0 / bucket.cell), gy1 = Math.floor(by1 / bucket.cell);
  for (let gy = gy0; gy <= gy1; gy++) for (let gx = gx0; gx <= gx1; gx++) {
    const a = bucket.cells.get(bucket.key(gx, gy));
    if (a) for (const idx of a) localIdx.add(idx);
  }
  const sheetInCore: [number, number, number, number, number][] = [];
  const maxGlyphLen = 0.85 * core.outerDiag * Math.sqrt(Math.abs(det));
  const margin = 1.5;
  for (const idx of localIdx) {
    const ax = segs[idx * 4], ay = segs[idx * 4 + 1], bx = segs[idx * 4 + 2], by = segs[idx * 4 + 3];
    const L = Math.hypot(bx - ax, by - ay);
    if (L < 0.5 || L > maxGlyphLen) continue;
    const pa = inv(ax, ay), pb = inv(bx, by);
    if (pa[0] >= ix0 - margin && pa[0] <= ix1 + margin && pa[1] >= iy0 - margin && pa[1] <= iy1 + margin
      && pb[0] >= ix0 - margin && pb[0] <= ix1 + margin && pb[1] >= iy0 - margin && pb[1] <= iy1 + margin) {
      sheetInCore.push([ax, ay, bx, by, L]);
    }
  }
  const scale = Math.max(1, Math.sqrt(Math.abs(det)));
  const outerTol = 2.6 * scale;
  const xCore = core.core.map((s) => {
    const a = xf(s[0], s[1]), b = xf(s[2], s[3]);
    return [a[0], a[1], b[0], b[1], Math.hypot(b[0] - a[0], b[1] - a[1])] as const;
  });
  const xOuter = core.outer.map((s) => {
    const a = xf(s[0], s[1]), b = xf(s[2], s[3]);
    return [a[0], a[1], b[0], b[1], Math.hypot(b[0] - a[0], b[1] - a[1])] as const;
  });
  let kx0 = Infinity, ky0 = Infinity, kx1 = -Infinity, ky1 = -Infinity;
  for (const s of xCore) {
    kx0 = Math.min(kx0, s[0], s[2]); kx1 = Math.max(kx1, s[0], s[2]);
    ky0 = Math.min(ky0, s[1], s[3]); ky1 = Math.max(ky1, s[1], s[3]);
  }
  const coreDiag = Math.max(4, Math.hypot(kx1 - kx0, ky1 - ky0));
  // Interior digits/glyphs are small (8-20 px); use a tight glyph-proportional tolerance + stroke orientation check
  // so stroked "2"/"3"/"4"/"5" never pass against a stroked "1" inside the same circle.
  const coreTol = Math.min(2.0 * scale, Math.max(1.1 * scale, 0.11 * coreDiag));
  const coveredFrac = (
    seg: readonly [number, number, number, number, number],
    against: readonly (readonly [number, number, number, number, number])[],
    tolPx: number,
    checkAngle: boolean,
  ) => {
    if (!against.length) return 0;
    const [ax, ay, bx, by, L] = seg;
    const ux = L > 1e-6 ? (bx - ax) / L : 0, uy = L > 1e-6 ? (by - ay) / L : 0;
    let hits = 0;
    const samples = [0.1, 0.3, 0.5, 0.7, 0.9];
    for (const t of samples) {
      const px = ax + (bx - ax) * t, py = ay + (by - ay) * t;
      for (const o of against) {
        if (ptSegDist(px, py, o[0], o[1], o[2], o[3]) > tolPx) continue;
        if (checkAngle && L >= 2 && o[4] >= 2) {
          const ox = (o[2] - o[0]) / o[4], oy = (o[3] - o[1]) / o[4];
          if (Math.abs(ux * ox + uy * oy) < 0.82) continue;
        }
        hits++;
        break;
      }
    }
    return hits / samples.length;
  };
  // Exclude strokes that belong to the symbol's own outer frame (e.g. a circle rim inside the bbox when a tail protrudes)
  const coreOnlySheet = sheetInCore.filter((s) => coveredFrac(s, xOuter, outerTol, false) < 0.65);
  // Rigid placements can be quantized up to ±SWEEP_TOL_PX (2 px) from the exact centroid; align the interior glyph's
  // centroid to the candidate's interior ink (clamped to ±2.2 px) before scoring at the tight glyph tolerance.
  let alignedCore = xCore;
  if (!m.transform && coreOnlySheet.length && xCore.length) {
    const centroidOf = (arr: readonly (readonly [number, number, number, number, number])[]) => {
      let sx = 0, sy = 0, sw = 0;
      for (const s of arr) { sx += ((s[0] + s[2]) / 2) * s[4]; sy += ((s[1] + s[3]) / 2) * s[4]; sw += s[4]; }
      return sw > 0 ? [sx / sw, sy / sw] : [0, 0];
    };
    const [cx0, cy0] = centroidOf(xCore), [cx1, cy1] = centroidOf(coreOnlySheet);
    let dx = cx1 - cx0, dy = cy1 - cy0;
    const d = Math.hypot(dx, dy), maxShift = 2.2 * scale;
    if (d > maxShift && d > 1e-6) { dx *= maxShift / d; dy *= maxShift / d; }
    if (Math.hypot(dx, dy) > 0.05) {
      alignedCore = xCore.map((s) => [s[0] + dx, s[1] + dy, s[2] + dx, s[3] + dy, s[4]] as const);
    }
  }
  let recNum = 0, recDen = 0;
  for (const s of alignedCore) { recDen += s[4]; recNum += s[4] * coveredFrac(s, coreOnlySheet, coreTol, true); }
  const recall = recDen > 0 ? recNum / recDen : 1;
  let extNum = 0, extDen = 0;
  for (const s of coreOnlySheet) { extDen += s[4]; extNum += s[4] * (1 - coveredFrac(s, alignedCore, coreTol, true)); }
  const extra = extDen > 0 ? extNum / extDen : 0;
  return { recall, extra };
}

function extremeBounds(q: any): boolean {
  if (q?.hold !== "bounds" || !q.transform) return false;
  const sx = Math.abs(q.transform.scale_x || 1), sy = Math.abs(q.transform.scale_y || 1);
  const sh = Math.abs(q.transform.shear_deg || 0);
  return sx < BOUNDS_MIN_SCALE || sx > BOUNDS_MAX_SCALE || sy < BOUNDS_MIN_SCALE || sy > BOUNDS_MAX_SCALE || sh > BOUNDS_MAX_SHEAR_DEG;
}

function questionRank(q: any): number {
  const s = Number.isFinite(q?.score) ? Number(q.score) : 0;
  const extra = Number.isFinite(q?.extra) ? Number(q.extra) : 0;
  let tier = 0;
  if (q?.hold === "bounds" || q?.hold === "density") tier = -2;
  else if (extra > 0.5) tier = -1.5;
  else if (q?.hold === "pen" || q?.hold === "fill" || q?.hold === "size" || q?.hold === "lettering") tier = -0.3;
  else if (q?.transform?.tol_px && q.transform.tol_px >= 4) tier = -1;
  return tier + s - 0.4 * extra;
}

type ReviewSummary = {
  matches: any[];
  withheld: any[];
  filtered_lettering?: FilteredLetteringSummary;
  filtered_interior?: number;
  fill_pattern?: number;
  suppressed_low_confidence?: number;
};

/** Matches at another size or with another fill → questions; conflicting interior text ("2" when seed is "1",
 * "MM" when seed is "WAP", "2/A300C" when seed is "1/A300C") or conflicting stroked interior glyphs → rejected
 * cleanly (disclosed in summary counts rather than flooding the review queue with 100+ wrong bubbles). */
function reviewPlacements(
  matches: any[],
  withheld: any[],
  rect: [Pt, Pt],
  fill?: { seedFill: number; seedLen: number; target: FillIndex | null },
  letters?: { word: string | null; spans: Span[] | undefined; fpCenter?: Pt; textOffset?: Pt; rx?: number; ry?: number },
  interior?: { core: InteriorCore; segs: ArrayLike<number> },
): ReviewSummary {
  const rectRx = Math.abs(rect[1][0] - rect[0][0]) / 2;
  const rectRy = Math.abs(rect[1][1] - rect[0][1]) / 2;
  const rIn = Math.min(rectRx, rectRy);
  const word = letters?.word || null;
  const keep: any[] = [], held: any[] = [];
  const fillHeld: any[] = [], blankHeld: any[] = [];
  const seedFilled = fill ? fill.seedFill >= FILL_SHARE * fill.seedLen : false;
  const filteredLabels: Record<string, number> = {};
  let filteredLetterCount = 0;
  let filteredInteriorCount = 0;
  let suppressedNoise = 0;

  const lookupText = (m: any): string => {
    const [m00, m01, m10, m11] = candidateMatrix(m);
    const off = letters?.textOffset || [0, 0];
    const cx = m.at[0] + m00 * off[0] + m01 * off[1];
    const cy = m.at[1] + m10 * off[0] + m11 * off[1];
    const rot = Math.abs(Math.round((m?.transform?.rotation_deg ?? m?.rotation ?? 0) / 90)) % 2;
    const baseRx = letters?.rx ?? rectRx;
    const baseRy = letters?.ry ?? rectRy;
    const rx = (rot ? baseRy : baseRx) + 1.5;
    const ry = (rot ? baseRx : baseRy) + 1.5;
    return interiorTextAt(letters!.spans, [cx, cy], rx, ry);
  };

  const recordWrongLabel = (got: string) => {
    filteredLetterCount++;
    filteredLabels[got] = (filteredLabels[got] || 0) + 1;
  };

  const segBucket = interior ? buildSegBucket(interior.segs, Math.max(16, Math.round(interior.core.outerDiag))) : null;

  for (const m of matches) {
    if (word) {
      const got = lookupText(m);
      if (got && got !== word) {
        recordWrongLabel(got);
        continue;
      }
      if (!got) {
        blankHeld.push({ ...m, hold: "lettering", reason: `the same outline without the seed's ${/^[0-9]/.test(word) ? "number" : "lettering"} "${word}" — another device in the same outline, or lettering drawn as linework; look before counting it` });
        continue;
      }
    } else if (interior && segBucket) {
      const ic = evaluateInteriorCore(interior.core, interior.segs, segBucket, m);
      if (ic.recall < 0.72 || ic.extra > 0.30) {
        filteredInteriorCount++;
        continue;
      }
      if (ic.recall < 0.85 || ic.extra > 0.22) {
        held.push({ ...m, hold: "interior", reason: "the same outer outline with slightly different interior detail — look before counting it" });
        continue;
      }
    }
    const k = sizeOf(m);
    if (k != null && Math.abs(k - 1) > SIZE_TOL) {
      held.push({ ...m, hold: "size", reason: `the same shape drawn at ${k.toFixed(2)}x the seed's size — a different size is usually a different symbol (another device, fixture size or scale); count it under its own condition or confirm it is this one` });
      continue;
    }
    if (fill?.target) {
      const f = fillNear(fill.target, m.at, rIn);
      const filled = f >= FILL_SHARE * fill.seedLen;
      if (filled !== seedFilled) {
        fillHeld.push({ ...m, hold: "fill", reason: filled
          ? "the same outline with a dark fill or shading the seed does not have — an emergency, GFCI, switched or existing variant; count it under its own condition or confirm it is this one"
          : "the same outline without the fill or shading the seed has — the plain version of the symbol; count it under its own condition or confirm it is this one" });
        continue;
      }
    }
    keep.push(m);
  }

  for (const w of withheld) {
    if (extremeBounds(w)) {
      suppressedNoise++;
      continue;
    }
    if (word) {
      const got = lookupText(w);
      if (got && got !== word) {
        recordWrongLabel(got);
        continue;
      }
    } else if (interior && segBucket) {
      const ic = evaluateInteriorCore(interior.core, interior.segs, segBucket, w);
      if (ic.recall < 0.72 || ic.extra > 0.30) {
        filteredInteriorCount++;
        continue;
      }
    }
    held.push(w);
  }

  let fillPatternSuppressed = 0;
  if (fillHeld.length > Math.max(FILL_FLOOD_FLOOR, FILL_FLOOD_RATIO * keep.length)) {
    fillPatternSuppressed = fillHeld.length;
  } else {
    held.push(...fillHeld);
  }

  if (blankHeld.length > Math.max(BLANK_LETTERING_FLOOR, BLANK_LETTERING_RATIO * keep.length)) {
    suppressedNoise += blankHeld.length;
  } else {
    held.push(...blankHeld);
  }

  const r = Math.hypot(rect[1][0] - rect[0][0], rect[1][1] - rect[0][1]) / 2;
  let free = held.filter((w) => !keep.some((m) => Math.hypot(m.at[0] - w.at[0], m.at[1] - w.at[1]) < r));
  // Drop ultra-noisy loose/heavy-extra hits when we already have confident matches
  if (keep.length >= 2) {
    const pruned: any[] = [];
    for (const q of free) {
      const heavyExtra = (q.extra ?? 0) > 0.75 && !q.hold;
      const veryLoose = (q.transform?.tol_px ?? 0) >= 4 && (q.score ?? 0) < 0.95;
      if (heavyExtra || veryLoose) { suppressedNoise++; continue; }
      pruned.push(q);
    }
    free = pruned;
  }
  return {
    matches: keep,
    withheld: free,
    ...(filteredLetterCount ? { filtered_lettering: { count: filteredLetterCount, seed: word as string, labels: filteredLabels } } : {}),
    ...(filteredInteriorCount ? { filtered_interior: filteredInteriorCount } : {}),
    ...(fillPatternSuppressed ? { fill_pattern: fillPatternSuppressed } : {}),
    ...(suppressedNoise ? { suppressed_low_confidence: suppressedNoise } : {}),
  };
}

function seedLetterContext(spans: Span[] | undefined, rect: [Pt, Pt], fp: any, wordOverride?: string | null) {
  const word = wordOverride !== undefined ? wordOverride : seedWord(spans, rect);
  const rc: Pt = [(rect[0][0] + rect[1][0]) / 2, (rect[0][1] + rect[1][1]) / 2];
  const rectRx = Math.abs(rect[1][0] - rect[0][0]) / 2;
  const rectRy = Math.abs(rect[1][1] - rect[0][1]) / 2;
  let textOffset: Pt = [0, 0];
  let rx = rectRx, ry = rectRy;
  if (fp?.center) {
    textOffset = [rc[0] - fp.center[0], rc[1] - fp.center[1]];
    if (fp.rel?.length) {
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (const s of fp.rel) {
        x0 = Math.min(x0, s[0], s[2]); x1 = Math.max(x1, s[0], s[2]);
        y0 = Math.min(y0, s[1], s[3]); y1 = Math.max(y1, s[1], s[3]);
      }
      if (Number.isFinite(x0) && x1 > x0 && y1 > y0) {
        rx = Math.min(rectRx, Math.max((x1 - x0) / 2, 6));
        ry = Math.min(rectRy, Math.max((y1 - y0) / 2, 6));
      }
    }
    const items = wordOverride === undefined ? spansInBox(spans, rc, rectRx, rectRy) : [];
    if (items.length) {
      const tcx = items.reduce((s, r) => s + r.cx, 0) / items.length;
      const tcy = items.reduce((s, r) => s + r.cy, 0) / items.length;
      textOffset = [tcx - fp.center[0], tcy - fp.center[1]];
    }
  }
  return { word, spans, fpCenter: fp?.center as Pt | undefined, textOffset, rx, ry };
}

function finalizeQuestions(rawQ: any[], rect: [Pt, Pt], priorSuppressed = 0): { questions: any[]; suppressed: number } {
  const clustered = clusterSweepQuestions(rawQ, rect);
  clustered.sort((a: any, b: any) => questionRank(b) - questionRank(a));
  let suppressed = priorSuppressed;
  let kept = clustered;
  if (clustered.length > MAX_REVIEW_QUESTIONS) {
    suppressed += clustered.length - MAX_REVIEW_QUESTIONS;
    kept = clustered.slice(0, MAX_REVIEW_QUESTIONS);
  }
  return { questions: kept.map((q: any) => ({ ...q, state: "open" })), suppressed };
}

/** TEXT SYMBOLS (2026-10-22 corpus benchmark, Hurlburt E5): a "$" switch drawn as the font character "S" over a
 * stroked bar has no linework to fingerprint — the marquee holds one short text run. Its instances are the other
 * runs reading the same key (the run, plus a subscript run written just below-right of it: "S" + "3") at the same
 * letter height (±25%); "S3" and "SP" are other devices. Used only when the geometry seed is refused. */
function textKey(spans: Span[], sp: Span): string {
  const t = (x: Span): string => String((x as any).str ?? (x as any).text ?? "").trim().toUpperCase();
  const h = sp.y1 - sp.y0;
  const sub = spans.find((o) => o !== sp && t(o).length <= 2 && o.x0 >= sp.x1 - 0.3 * h && o.x0 <= sp.x1 + 0.8 * h
    && o.y0 >= sp.y0 + 0.3 * h && o.y0 <= sp.y1 + 0.3 * h && (o.y1 - o.y0) < 0.9 * h);
  return t(sp) + (sub ? "_" + t(sub) : "");
}
export function textSymbolSweep(spans: Span[], rect: [Pt, Pt], targetSpans: Span[] = spans): CanvasSweepOutput | null {
  const t = (x: Span): string => String((x as any).str ?? (x as any).text ?? "").trim();
  const inRect = (x: Span): boolean => {
    const cx = (x.x0 + x.x1) / 2, cy = (x.y0 + x.y1) / 2;
    return cx >= Math.min(rect[0][0],rect[1][0]) && cx <= Math.max(rect[0][0],rect[1][0]) && cy >= Math.min(rect[0][1],rect[1][1]) && cy <= Math.max(rect[0][1],rect[1][1]);
  };
  const own = spans.filter((x) => inRect(x) && t(x));
  // the seed's main run: the tallest in the marquee, 1-3 characters
  const seed = [...own].sort((a, b) => (b.y1 - b.y0) - (a.y1 - a.y0))[0];
  if (!seed || t(seed).replace(/\s/g, "").length > 3) return null;
  const key = textKey(spans, seed), h = seed.y1 - seed.y0;
  const at = (x: Span): Pt => [(x.x0 + x.x1) / 2, (x.y0 + x.y1) / 2];
  const matches = targetSpans.filter((x) => x !== seed && Math.abs((x.y1 - x.y0) - h) <= 0.25 * h && t(x).toUpperCase() === t(seed).toUpperCase()
    && textKey(targetSpans, x) === key).map((x) => ({ at: at(x), score: 1, rotation: 0, mirrored: false, method: "text" }));
  if (!matches.length && targetSpans === spans) return null;
  return { ok: true, seed: { center: at(seed), segments: 0, length_px: 0, label: null }, matches, questions: [],
    complete: true, considered: matches.length, dropped: 0, text_symbol: key } as any;
}

// Dense CAD sheets with repeated small devices can exhaust the worker's time
// budget just generating endpoint proposals. Compare complete stroke groups
// first. Never replace the general matcher for a label-led or custom search.
function repeatedDevices(seed: any, target: any, rect: [Pt, Pt], source: boolean) {
  const result = compactSearch(seed, target, source);
  if (!result) return null;
  const matches: any[] = [],
    held: any[] = [];
  let detailQuestions = 0;
  const r = seed.size * 0.42;
  const fillThreshold = FILL_SHARE * seed.length;
  const seedFilled = seed.fill >= fillThreshold;
  const spans = target.spans || [];
  const cell = Math.max(2, seed.size / 3);
  const seen = new Map<string, Pt[]>();
  for (const hit of result.hits.sort((a, b) => Number(a.offPen) - Number(b.offPen) || b.score - a.score)) {
    const { at, rotation, mirrored, score, scale, offPen, fill } = hit;
    const col = Math.floor(at[0] / cell),
      line = Math.floor(at[1] / cell);
    let duplicate = false;
    for (let i = -1; i <= 1; i++)
      for (let j = -1; j <= 1; j++) {
        if (seen.get([col + i, line + j].join())?.some(([x, y]) => Math.hypot(at[0] - x, at[1] - y) < cell))
          duplicate = true;
      }
    if (duplicate) continue;
    const row = { at, rotation, mirrored, score, scale, method: "compact" };
    let reason = "",
      hold = "";
    if (offPen) {
      reason = OFFPEN_REASON;
      hold = "pen";
    } else if (hit.differentWeight) {
      reason = "the same outline drawn with a different line weight";
      hold = "pen";
    } else if (Math.abs(scale - 1) > SIZE_TOL) {
      reason = `the same shape drawn at ${scale.toFixed(2)}x the seed's size`;
      hold = "size";
    } else if (
      hit.shaded !== seed.shaded ||
      (fill >= fillThreshold) !== seedFilled
    ) {
      reason = "different fill or shading the seed does not share";
      hold = "fill";
    } else if (score < 0.92 && !hit.discMatch && !hit.ringMatch) {
      reason = "the same outer outline with slightly different interior detail";
      hold = "interior";
    } else if (interiorTextAt(spans, at, r, r)) {
      reason = "the same outer outline with slightly different interior detail — text inside";
      hold = "lettering";
    }
    if (!reason && (hit.differentCenter || hit.mixedHatch)) {
      reason = hit.differentCenter
        ? "the small mark in the center differs from the selected symbol"
        : "the interior has additional heavy linework";
      hold = "interior";
      detailQuestions++;
    }
    if (!reason) matches.push(row);
    else held.push({ ...row, hold, reason });
    const key = [col, line].join();
    if (!seen.has(key)) seen.set(key, []);
    seen.get(key)!.push(at as Pt);
  }
  // A sparse collection is still cheap enough for the full affine matcher.
  // A verified look-alike still establishes repetition. Retrying the
  // unfiltered matcher would silently count the variants we just held.
  if (matches.length + detailQuestions < 8) return null;
  matches.sort((a, b) => a.at[1] - b.at[1] || a.at[0] - b.at[0]);
  const otherPens = held.filter((q) => q.hold === "pen");
  const hidden = offPenQuestions(
    otherPens.map((q) => q.at),
    matches.length,
  ).suppressed;
  const { questions, suppressed } = finalizeQuestions(hidden ? held.filter((q) => q.hold !== "pen") : held, rect);
  return {
    ok: true as const,
    seed: { center: seed.center as Pt, segments: seed.segments, length_px: seed.length, label: null },
    ...(hidden ? { off_pen_pattern: hidden } : {}),
    matches,
    questions,
    considered: result.considered,
    dropped: result.dropped,
    complete: !result.dropped,
    ...(suppressed ? { suppressed_low_confidence: suppressed } : {}),
  };
}

// Dense plans often use the same block at different angles, with different
// wires and leaders attached. Verify the whole block in its own orientation.
// Keep the general affine matcher for sparse or ambiguous proposals.
function repeatedBlocks(seed: any, target: any, rect: [Pt, Pt], source: boolean, only = false) {
  const result = findDevices(seed, target, source);
  if (!result) return null;
  const matches: any[] = [], held: any[] = [];
  const labels: Record<string, number> = {};
  let filtered = 0;
  for (const hit of result.hits) {
    const { at, rotation, mirrored, score, scale, method } = hit;
    const row = { at, rotation, mirrored, score, scale, method };
    // Check lettering inside the rotated selection. Its bounding rectangle
    // otherwise picks up external fixture codes at the corners.
    const angle = rotation * Math.PI / 180;
    const c = Math.cos(angle), s = Math.sin(angle);
    const letters = spansInBox(target.spans, at, hit.rx, hit.ry).filter(({ cx, cy }) => {
      const x = cx - at[0], y = cy - at[1];
      const inset = seed.word ? 1 : 0.82;
      return Math.abs(x*c + y*s) <= seed.rx*inset && Math.abs(y*c - x*s) <= seed.ry*inset;
    });
    const text = formatInteriorLines(letters).join("/");
    if (seed.word && text && text !== seed.word) {
      labels[text] = (labels[text] || 0) + 1;
      filtered++;
    } else if (text !== (seed.word || "")) {
      held.push({ ...row, hold: "lettering", reason: "the lettering inside the symbol differs or is missing" });
    } else if (hit.offPen || hit.differentWeight) {
      held.push({ ...row, hold: "pen", reason: OFFPEN_REASON });
    } else if (hit.shaded !== seed.shaded) {
      held.push({ ...row, hold: "fill", reason: "different shading inside the symbol" });
    } else if (score < 0.92) {
      held.push({ ...row, hold: "interior", reason: "the internal strokes differ from the selected symbol" });
    } else matches.push(row);
  }
  // A legend search may have just one instance on the target sheet.
  // Prefer a verified fit after removing a crossing over retrying the
  // unfiltered box, including when the only copy needs a pen review.
  const overlap = (matches.length > 0 || held.some((h) => h.hold === "pen" && h.score >= 0.98)) &&
    result.hits.some((h) => (seed.cropped || h.cropped) && h.score >= 0.98);
  if (!only && !seed.outlet && !overlap &&
      (target.segs.length < 20000 || matches.length < (source ? 3 : 2))) return null;
  matches.sort((a, b) => a.at[1] - b.at[1] || a.at[0] - b.at[0]);
  const { questions, suppressed } = finalizeQuestions(held, rect);
  return {
    ok: true as const,
    seed: { center: seed.center as Pt, segments: seed.lines.length, length_px: seed.length, label: null,
      ...(seed.word ? { word: seed.word } : {}), ...(seed.cropped ? { cropped: seed.cropped } : {}) },
    matches, questions, considered: result.considered, dropped: 0, complete: true,
    ...(filtered ? { filtered_lettering: { count: filtered, seed: seed.word, labels } } : {}),
    ...(suppressed ? { suppressed_low_confidence: suppressed } : {}),
  };
}

function repeatedSearch(block: any, compact: any, target: any, rect: [Pt, Pt], source: boolean, only = false) {
  if (block?.paired || block?.triangle || block?.cropped || only || target.segs.length < 20000) return repeatedBlocks(block, target, rect, source, only);
  // A tiny mark made of hundreds of chords needs the compact profile
  // or the full affine fallback. A partial block fit can miss its rim.
  if (compact?.size < 20 && compact.segments >= 100) return repeatedDevices(compact, target, rect, source);
  // A small outline with significant internal bars needs the same
  // orientation and variant checks as its larger plotted equivalent.
  if (compact && !compact.disc && !compact.rings && block && block.size >= 24 &&
      block.lines.length >= 4 && block.lines.length < 100 && block.anchor.len >= block.size * 0.32) {
    const exact = repeatedBlocks(block, target, rect, source);
    if (exact) return exact;
    return repeatedDevices(compact, target, rect, source);
  }
  return repeatedDevices(compact, target, rect, source) || repeatedBlocks(block, target, rect, source);
}

export function computeCanvasSweep({ segs: segsIn, meta, rect, lum, spans, variantGuard = true, labels: readLabels = false, penGate = true, sizes = "auto" }: CanvasSweepInput): CanvasSweepOutput {
  if (variantGuard && !readLabels && penGate && sizes === "auto" && segsIn?.length) {
    const raw={segs:segsIn,meta,lum,rect,spans};
    const word = seedWord(spans, rect);
    const block = deviceSeed(raw, word);
    const fast = repeatedSearch(block, word || segsIn.length < 20000 ? null : compactSeed(raw), raw, rect, true);
    if(fast)return fast;
  }
  const ink=symbolLinework(segsIn,meta,lum as ArrayLike<number> | undefined);
  segsIn=ink.segs;lum=ink.lum;
  const segs = segsIn as number[];
  let res: any, fp: any, seedName: any = null, offPenSuppressed = 0;
  let reviewMeta: Omit<ReviewSummary, "matches" | "withheld"> = {};
  let detectedWord: string | null = null;
  try {
    // spans before the seed fingerprint, so the PDF's own text layer keeps exploded-tag strokes out of the seed too
    const textBoxes = spans.map((sp) => [sp.x0, sp.y0, sp.x1, sp.y1]);
    fp = fingerprintSymbol(segs, rect, lum as never, { textBoxes, meta: ink.meta } as never);
    assertDistinctiveSymbolSeed(fp);
    seedName = readLabels ? labelPlacements([fp.rawCenter], spans as never, segs, lum as never, { scores: [1], symbolInkLengthPx: fp.totalLen } as never)[0] || null : null;
    // the shared matcher carries its nested rigid baseline in this same pass; the label layer below resolves the two
    // PEN GATE (2026-10-22, Reid Hall E1.0, a demolition plan): a black receptacle seed matched every gray existing
    // receptacle too — the same block in another pen is another scope (existing to remain, new, demolished). With the
    // sheet's luminance, a placement only counts in the seed's own pens; the same shape in another pen comes back as
    // a review question below, never silently counted or silently dropped.
    const gate = penGate && lum ? { lumTol: PEN_GATE_TOL } : {};
    res = sweepSymbols(segs, rect, { meta: ink.meta, ...(lum ? { lum } : {}), ...gate, ...(seedName ? { scoreLow: LABEL_CORROBORATION_SCORE_LOW } : {}), affine: affineOptionsFromWire(AFFINE_WIRE_DEFAULT), textBoxes, variantGuard } as never);
    {
      const sizeOpts = { meta: ink.meta, ...(lum ? { lum } : {}), ...gate, affine: affineOptionsFromWire(AFFINE_WIRE_DEFAULT), textBoxes, variantGuard };
      const sized = sizeVariantMatches(fp, segs, sizeOpts, [res.seed.center, ...res.matches.map((m: any) => m.at), ...res.withheld.map((w: any) => w.at)], sizes);
      if (sized.length) res = { ...res, matches: [...res.matches, ...sized] };
    }
    const fills = fillIndex(segsIn, ink.meta, lum as ArrayLike<number> | undefined);
    const seedAt: Pt = [(rect[0][0] + rect[1][0]) / 2, (rect[0][1] + rect[1][1]) / 2];
    const letterCtx = seedLetterContext(spans, rect, fp);
    detectedWord = letterCtx.word;
    const core = !letterCtx.word ? extractInteriorCore(fp) : null;
    const reviewed = reviewPlacements(
      res.matches,
      res.withheld,
      rect,
      fills ? { target: fills, seedLen: fp.totalLen, seedFill: fillNear(fills, seedAt, Math.min(Math.abs(rect[1][0] - rect[0][0]), Math.abs(rect[1][1] - rect[0][1])) / 2) } : undefined,
      letterCtx,
      core ? { core, segs } : undefined,
    );
    // Filter off-pen placements AFTER reviewPlacements so offPenQuestions compares against true surviving matches
    // (not hundreds of already-rejected different-lettering / different-fill shapes) and drops wrong-label off-pen bubbles.
    const rawOffPen = ((res.lum_gate?.at || []) as Pt[]).filter((at) => {
      if (!letterCtx.word || !spans?.length) return true;
      const got = interiorTextAt(spans, [at[0] + letterCtx.textOffset[0], at[1] + letterCtx.textOffset[1]], letterCtx.rx + 1.5, letterCtx.ry + 1.5);
      if (got && got !== letterCtx.word) {
        if (!reviewed.filtered_lettering) reviewed.filtered_lettering = { count: 0, seed: letterCtx.word, labels: {} };
        reviewed.filtered_lettering.count++;
        reviewed.filtered_lettering.labels[got] = (reviewed.filtered_lettering.labels[got] || 0) + 1;
        return false;
      }
      return true;
    });
    const offPen = offPenQuestions(rawOffPen, reviewed.matches.length);
    offPenSuppressed = offPen.suppressed;
    const rDedup = Math.hypot(rect[1][0] - rect[0][0], rect[1][1] - rect[0][1]) / 2;
    const offPenKept = offPen.listed
      .filter((at) => !reviewed.matches.some((m: any) => Math.hypot(m.at[0] - at[0], m.at[1] - at[1]) < rDedup))
      .map((at) => ({ at, score: 1, rotation: 0, mirrored: false, hold: "pen", reason: OFFPEN_REASON }));
    res = { ...res, matches: reviewed.matches, withheld: [...reviewed.withheld, ...offPenKept] };
    reviewMeta = {
      ...(reviewed.filtered_lettering ? { filtered_lettering: reviewed.filtered_lettering } : {}),
      ...(reviewed.filtered_interior ? { filtered_interior: reviewed.filtered_interior } : {}),
      ...(reviewed.fill_pattern ? { fill_pattern: reviewed.fill_pattern } : {}),
      ...(reviewed.suppressed_low_confidence ? { suppressed_low_confidence: reviewed.suppressed_low_confidence } : {}),
    };
  } catch (e) {
    // every throw out of fingerprintSymbol/assertDistinctiveSymbolSeed/sweepSymbols is a refusal, stated as one —
    // unless the seed is a TEXT symbol (a "$" switch whose S is a font character): then the sheet's text is swept
    const viaText = textSymbolSweep(spans, rect);
    if (viaText) return viaText;
    return { ok: false, refusal: String((e as Error)?.message || e) };
  }
  let labels: any[] = [];
  if (readLabels) try {
    labels = labelPlacements(
      [res.seed.center, ...res.matches.map((m: any) => m.at), ...res.withheld.map((w: any) => w.at)],
      spans as never, segs, lum as never, {
        preferredLabel: seedName?.label, preferredFamily: seedName?.family,
        scores: [1, ...res.matches.map((m: any) => m.score), ...res.withheld.map((w: any) => w.score)],
        eligible: [true, ...res.matches.map(() => true), ...res.withheld.map((w: any) => !w.hold)],
        symbolInkLengthPx: res.seed.length_px,
      } as never,
    );
  } catch { labels = []; }
  const seedLabel = seedName || labels[0] || null;
  const rawMatchCount = res.matches.length;
  const affineCorrected: any = reconcileSweepLabels(
    seedLabel,
    res.matches, res.matches.map((_: unknown, i: number) => labels[1 + i] || null),
    res.withheld, res.withheld.map((_: unknown, i: number) => labels[1 + rawMatchCount + i] || null),
  );
  let corrected: any = affineCorrected;
  let positioned: any = positionMatchesToClosestReading(corrected.matches, corrected.matchLabels, corrected.withheld, corrected.withheldLabels, fp.footprint);
  let transformCompetition: unknown = null;
  if (res.rigid_baseline && seedLabel) {
    const rigidRaw = res.rigid_baseline;
    const rigidLabels: any[] = labelPlacements(
      [res.seed.center, ...rigidRaw.matches.map((m: any) => m.at), ...rigidRaw.withheld.map((w: any) => w.at)],
      spans as never, segs, lum as never, {
        preferredLabel: seedLabel.label, preferredFamily: seedLabel.family,
        scores: [1, ...rigidRaw.matches.map((m: any) => m.score), ...rigidRaw.withheld.map((w: any) => w.score)],
        eligible: [true, ...rigidRaw.matches.map(() => true), ...rigidRaw.withheld.map((w: any) => !w.hold)],
        symbolInkLengthPx: res.seed.length_px,
      } as never,
    );
    const rigidCorrected = reconcileSweepLabels(
      seedLabel,
      rigidRaw.matches, rigidRaw.matches.map((_: unknown, i: number) => rigidLabels[1 + i] || null),
      rigidRaw.withheld, rigidRaw.withheld.map((_: unknown, i: number) => rigidLabels[1 + rigidRaw.matches.length + i] || null),
    );
    const arbitration: any = arbitrateAffineAgainstRigidLabels(seedLabel, rigidCorrected, affineCorrected, fp.footprint);
    corrected = arbitration;
    positioned = { matches: arbitration.matches, withheld: arbitration.withheld, withheldLabels: arbitration.withheldLabels };
    transformCompetition = sweepTransformCompetition(rigidCorrected, affineCorrected, arbitration);
  }
  res = { ...res, matches: positioned.matches, withheld: positioned.withheld };
  labels = [seedLabel, ...corrected.matchLabels, ...positioned.withheldLabels];
  const L = (i: number) => labels[i] || null;
  const nM = res.matches.length;
  // One physical spot, ONE question: readings of one near-miss cluster at a quarter of the marquee diagonal, ranked
  // strongest-first and capped so noisy sheets never dump 100+ low-confidence hits onto the estimator.
  const rawQ = res.withheld.map((w: any, i: number) => ({ ...w, label: L(1 + nM + i) }));
  const { questions, suppressed } = finalizeQuestions(rawQ, rect, reviewMeta.suppressed_low_confidence || 0);
  return {
    ok: true,
    seed: { center: res.seed.center, segments: res.seed.segments, length_px: res.seed.length_px, label: L(0), ...(detectedWord ? { word: detectedWord } : {}), ...(res.seed.cropped ? { cropped: res.seed.cropped } : {}) },
    matches: res.matches.map((m: any, i: number) => ({ ...m, label: L(1 + i) })),
    questions,
    complete: res.complete, considered: res.candidates.considered, dropped: res.candidates.dropped,
    ...(offPenSuppressed ? { off_pen_pattern: offPenSuppressed } : {}),
    ...(reviewMeta.fill_pattern ? { fill_pattern: reviewMeta.fill_pattern } : {}),
    ...(reviewMeta.filtered_lettering ? { filtered_lettering: reviewMeta.filtered_lettering } : {}),
    ...(reviewMeta.filtered_interior ? { filtered_interior: reviewMeta.filtered_interior } : {}),
    ...(suppressed ? { suppressed_low_confidence: suppressed } : {}),
    ...(transformCompetition ? { transformCompetition } : {}),
  };
}

/** The Symbol tool's Precise sweep from a seed on one sheet across OTHER sheets (the agent's symbol_sweep with
 * sheet_ids / scope "all"): the seed is fingerprinted once, exactly as computeCanvasSweep fingerprints it, and each
 * target sheet is matched with the same options — the same affine default, text-layer masking, variant guard and pen
 * gate (an off-pen look-alike is a question), and the same one-question-per-spot clustering. Geometry only: no tag is
 * read. Sheets drawn at another scale are not resized here (the caller says so). */
export function canvasSeed({ segs: segsIn, meta, rect, lum, spans }: CanvasSweepInput):
  { ok: true; fp: any; seedFill: number | null; seedWord: string | null; seed: { center: Pt; segments: number; length_px: number } } | { ok: false; refusal: string } {
  const ink = symbolLinework(segsIn, meta, lum as ArrayLike<number> | undefined);
  const block = deviceSeed({ segs: segsIn, meta, rect, lum, spans }, seedWord(spans, rect));
  try {
    const textBoxes = spans.map((sp) => [sp.x0, sp.y0, sp.x1, sp.y1]);
    const fp: any = fingerprintSymbol(ink.segs, rect, ink.lum as never, { textBoxes, meta: ink.meta } as never);
    assertDistinctiveSymbolSeed(fp);
    const fills = fillIndex(ink.segs, ink.meta, ink.lum);
    const seedFill = fills ? fillNear(fills, [(rect[0][0] + rect[1][0]) / 2, (rect[0][1] + rect[1][1]) / 2],
      Math.min(Math.abs(rect[1][0] - rect[0][0]), Math.abs(rect[1][1] - rect[0][1])) / 2) : null;
    const ctx=seedLetterContext(spans,rect,fp);
    fp.block = block;
    fp.seedLetterOffset=ctx.textOffset;
    if(!ctx.word) fp.compact=compactSeed({segs:segsIn,meta,lum,rect});
    return { ok: true, fp, seedFill, seedWord: ctx.word, seed: { center: [Math.round(fp.rawCenter[0] * 10) / 10, Math.round(fp.rawCenter[1] * 10) / 10],
      segments: fp.segments, length_px: Math.round(fp.totalLen * 10) / 10 } };
  } catch (e) {
    // A complete framed device or screened fixture may survive even when
    // the general fingerprint retained only a couple of overlay strokes.
    if (block && (block.outlet || (block.cropped && block.lines.length >= 5) || (segsIn.length >= 20000 && (block.frame || block.triangle || (block.lines.length >= 12 && block.pen > PEN_GATE_TOL))))) {
      return { ok: true, fp: { block, blockOnly: true }, seedFill: null, seedWord: block.word,
        seed: { center: block.center as Pt, segments: block.lines.length, length_px: block.length } };
    }
    return { ok: false, refusal: String((e as Error)?.message || e) };
  }
}

export function computeCanvasSweepAcross({ fp, rect, target, source = false, variantGuard = true, penGate = true, seedFill, seedWord: word = null, sizes = "auto" }:
  { fp: any; rect: [Pt, Pt]; target: { segs: ArrayLike<number>; meta?: ArrayLike<number>; lum?: unknown; spans?: Span[] };
    source?: boolean; variantGuard?: boolean; penGate?: boolean; sizes?: SweepSizes; seedFill?: number | null; seedWord?: string | null }): CanvasSweepOutput | { ok: true; matches: any[]; questions: any[]; complete: boolean; considered: number; dropped: number } {
  if ((target.segs.length >= 20000 || fp?.block) && variantGuard && penGate && sizes === "auto") {
    const block = word && word !== fp?.block?.word ? null : fp?.block;
    const fast = repeatedSearch(block, word ? null : fp?.compact, target, rect, source, fp?.blockOnly);
    if (fast) return fast;
  }
  if (fp?.blockOnly) return { ok: false, refusal: "Could not verify this symbol on the sheet." };
  const ink = symbolLinework(target.segs, target.meta, target.lum as ArrayLike<number> | undefined);
  try {
    const textBoxes = (target.spans || []).map((sp) => [sp.x0, sp.y0, sp.x1, sp.y1]);
    const lum = ink.lum;
    const gate = penGate && lum && fp.lum ? { lumTol: PEN_GATE_TOL } : {};
    const m: any = matchSymbol(fp, ink.segs, { ...(lum ? { lum } : {}), ...gate, affine: affineOptionsFromWire(AFFINE_WIRE_DEFAULT),
      textBoxes, variantGuard, ...(source ? { excludeCenter: fp.center } : {}) } as never);
    const sized = sizeVariantMatches(fp, ink.segs as number[], { ...(lum ? { lum } : {}), ...gate, affine: affineOptionsFromWire(AFFINE_WIRE_DEFAULT), textBoxes, variantGuard },
      [...(source ? [fp.center as Pt] : []), ...m.matches.map((x: any) => x.at), ...m.withheld.map((x: any) => x.at)], sizes);
    if (sized.length) m.matches = [...m.matches, ...sized];
    const fills = seedFill != null ? fillIndex(ink.segs, ink.meta, lum) : null;
    const letterCtx = seedLetterContext(target.spans, rect, fp, word);
    if (fp.seedLetterOffset) letterCtx.textOffset = fp.seedLetterOffset;
    const core = !letterCtx.word ? extractInteriorCore(fp) : null;
    const reviewed = reviewPlacements(
      m.matches,
      m.withheld,
      rect,
      fills ? { target: fills, seedLen: fp.totalLen, seedFill: seedFill as number } : undefined,
      letterCtx,
      core ? { core, segs: ink.segs } : undefined,
    );
    const rawOffPen = ((m.lum_gate?.at || []) as Pt[]).filter((at) => {
      if (!letterCtx.word || !target.spans?.length) return true;
      const got = interiorTextAt(target.spans, [at[0] + letterCtx.textOffset[0], at[1] + letterCtx.textOffset[1]], letterCtx.rx + 1.5, letterCtx.ry + 1.5);
      if (got && got !== letterCtx.word) {
        if (!reviewed.filtered_lettering) reviewed.filtered_lettering = { count: 0, seed: letterCtx.word, labels: {} };
        reviewed.filtered_lettering.count++;
        reviewed.filtered_lettering.labels[got] = (reviewed.filtered_lettering.labels[got] || 0) + 1;
        return false;
      }
      return true;
    });
    const offPen = offPenQuestions(rawOffPen, reviewed.matches.length);
    const rDedup = Math.hypot(rect[1][0] - rect[0][0], rect[1][1] - rect[0][1]) / 2;
    const offPenKept = offPen.listed
      .filter((at) => !reviewed.matches.some((x: any) => Math.hypot(x.at[0] - at[0], x.at[1] - at[1]) < rDedup))
      .map((at) => ({ at, score: 1, rotation: 0, mirrored: false, hold: "pen", reason: OFFPEN_REASON }));
    const { questions, suppressed } = finalizeQuestions([...reviewed.withheld, ...offPenKept], rect, reviewed.suppressed_low_confidence || 0);
    return {
      ok: true,
      matches: reviewed.matches,
      questions,
      ...(offPen.suppressed ? { off_pen_pattern: offPen.suppressed } : {}),
      ...(reviewed.fill_pattern ? { fill_pattern: reviewed.fill_pattern } : {}),
      ...(reviewed.filtered_lettering ? { filtered_lettering: reviewed.filtered_lettering } : {}),
      ...(reviewed.filtered_interior ? { filtered_interior: reviewed.filtered_interior } : {}),
      ...(suppressed ? { suppressed_low_confidence: suppressed } : {}),
      complete: m.complete,
      considered: m.candidates.considered,
      dropped: m.candidates.dropped,
    };
  } catch (e) {
    return { ok: false, refusal: String((e as Error)?.message || e) };
  }
}

/** One request, either engine. engine "v1" (default) = symbolsweep.js's matcher, called exactly as the canvas always
 * did (`sweepSymbols(segs, rect)`); "v2" = computeCanvasSweep; kind "across" = one target sheet of a v2 cross-sheet
 * count (the fingerprint was taken on the main thread — it is cheap; the match is the slow part). */
export function computeSweepBase(msg: any): any {
  if (msg.kind === "across" && msg.canvas) {
    // the Symbol tool's count on all sheets, with the same rules as the single sweep and the agent's sweep
    const source = msg.key === msg.sourceKey;
    if (msg.textSource && !msg.spans?.length) return {ok:false,refusal:"No text layer to check this text symbol"};
    const out: any = msg.textSource ? textSymbolSweep(msg.textSource,msg.rect,msg.spans) : computeCanvasSweepAcross({ fp: msg.fp, rect: msg.rect, source, seedFill: msg.seedFill, seedWord: msg.seedWord,
      target: { segs: msg.segs, meta: msg.meta, lum: msg.lum, spans: msg.spans || [] } });
    if (!out) return {ok:false,refusal:"Could not read the text symbol"};
    if (!out.ok) return out;
    return { ok: true, r: { sheets: [{ key: msg.key, matches: out.matches, withheld: out.questions, source,
      suppressed: (out.off_pen_pattern || 0) + (out.fill_pattern || 0) + (out.suppressed_low_confidence || 0),
      candidates: { considered: out.considered, dropped: out.dropped }, complete: out.complete }] } };
  }
  if (msg.kind === "across") {
    try {
      const opts = { ...(msg.affine ? { affine: affineOptionsFromWire(AFFINE_WIRE_DEFAULT) } : {}), sourceKey: msg.sourceKey };
      return { ok: true, r: sweepAcrossSheets(msg.fp, [{ key: msg.key, segs: msg.segs }], opts) };
    } catch (e) { return { ok: false, refusal: String((e as Error)?.message || e) }; }
  }
  if (msg.engine === "v2") return computeCanvasSweep({ segs: msg.segs, meta:msg.meta, rect: msg.rect, lum: msg.lum, spans: msg.spans || [], labels: msg.labels === true, ...(msg.sizes ? { sizes: msg.sizes } : {}) });
  try { return { ok: true, r: sweepSymbolsDefault(msg.segs, msg.rect) }; }
  catch (e) { return { ok: false, refusal: String((e as Error)?.message || e) }; }   // the engine's refusals are already instructive
}

export function computeSweep(msg: any): any {
  const out = computeSweepBase(msg);
  if (msg.symbolLegend !== 'on' || !out.ok || msg.kind === 'across') return out;
  try {
    const source = {segs:msg.segs as number[],meta:msg.meta};
    const questions = inlineQuestions(source,source,msg.rect,{excludeCenter:out.seed?.center || out.r?.seed?.center});
    const known = out.r?.matches || out.matches || [];
    const extra = questions.filter((question: any) => !known.some((match: any) =>
      Math.hypot(match.at[0]-question.at[0],match.at[1]-question.at[1])<6));
    // Manual counting only consumes the placements and inline questions. A
    // whole-plan legend read can take minutes on dense electrical sheets; it
    // belongs to the explicit legend workflow, never the click-to-count path.
    if (msg.includeLegend !== false) out.legend = learnLegend(msg.segs,msg.spans || []);
    if (out.r) out.r.withheld = [...(out.r.withheld || []),...extra.map((question: any)=>({...question,hold:true}))];
    else out.questions = [...(out.questions || []),...extra.map((question: any)=>({...question,hold:true}))];
  } catch { out.extras_error = 'symbol extras unavailable; existing matcher retained'; }
  return out;
}
