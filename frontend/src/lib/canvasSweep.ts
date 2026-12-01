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

export interface CanvasSweepInput { segs: ArrayLike<number>; meta?: ArrayLike<number>; rect: [Pt, Pt]; lum?: unknown; spans: Span[]; variantGuard?: boolean; labels?: boolean; penGate?: boolean; sizes?: SweepSizes }

/** The pen gate's luminance tolerance: the same shape in a pen this much lighter or darker than the seed's (gray
 * existing vs black new, a screened demolition layer) is a question, not a match. */
export const PEN_GATE_TOL = 48;
/** Stroke luminance at or above this is white: invisible on the sheet. */
export const INVISIBLE_LUM = 250;
export type CanvasSweepOutput =
  | { ok: false; refusal: string }
  | { ok: true; seed: { center: Pt; segments: number; length_px: number; label: unknown; cropped?: { segments: number; share: number } }; matches: any[]; questions: any[]; complete: boolean; considered: number; dropped: number; transformCompetition?: unknown };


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

/** LETTERING (2026-10-22 corpus benchmark): a box with "WAP" in it and a box with "MM" are different devices; a circle
 * with "SP" (speaker) and one with "N" (nurse call) too. When the seed's own body holds a word of letters only (no
 * digits — "101", "M1", "C4" are numbering, never identity), a placement whose body reads other letters, or none,
 * is a question. Placements are read from the PDF text layer; a sheet with no text there is left as it was. */
function lettersIn(spans: Span[] | undefined, c: Pt, rx: number, ry: number): string[] {
  const out: string[] = [];
  for (const sp of spans || []) {
    const x = (sp.x0 + sp.x1) / 2, y = (sp.y0 + sp.y1) / 2;
    if (Math.abs(x - c[0]) <= rx && Math.abs(y - c[1]) <= ry) {
      const t = String((sp as any).str ?? (sp as any).text ?? "").toUpperCase().trim();
      if (t) out.push(t);
    }
  }
  return out;
}
function seedWord(spans: Span[] | undefined, rect: [Pt, Pt]): string | null {
  const c: Pt = [(rect[0][0] + rect[1][0]) / 2, (rect[0][1] + rect[1][1]) / 2];
  const ws = lettersIn(spans, c, (rect[1][0] - rect[0][0]) / 2, (rect[1][1] - rect[0][1]) / 2);
  const word = ws.join("").replace(/[^A-Z0-9$]/g, "");
  // letters are identity ("WAP", "SP"); so is a KEYED NOTE's one or two digits (a circle holding a 2 is not a circle holding
  // a 1). Longer numbers ("101", "M1", "C4") are numbering, never identity.
  return word && (/^[A-Z$]{1,6}$/.test(word) || /^[0-9]{1,2}$/.test(word)) ? word : null;
}

/** Matches at another size or with another fill → questions; questions on a committed match's own spot (the same
 * placement read again, or a symbol drawn twice in two pens) → dropped. fill: the seed's dark-fill perimeter and
 * ink length, and the target sheet's fill index (omitted without a meta/luminance channel). */
function reviewPlacements(matches: any[], withheld: any[], rect: [Pt, Pt],
  fill?: { seedFill: number; seedLen: number; target: FillIndex | null },
  letters?: { word: string | null; spans: Span[] | undefined }): { matches: any[]; withheld: any[] } {
  const rIn0 = Math.min(rect[1][0] - rect[0][0], rect[1][1] - rect[0][1]) / 2;
  const word = letters?.word && letters.spans?.length ? letters.word : null;
  const keep: any[] = [], held: any[] = [...withheld];
  const rIn = Math.min(rect[1][0] - rect[0][0], rect[1][1] - rect[0][1]) / 2;
  const seedFilled = fill ? fill.seedFill >= FILL_SHARE * fill.seedLen : false;
  for (const m of matches) {
    const k = sizeOf(m);
    if (k != null && Math.abs(k - 1) > SIZE_TOL) {
      held.push({ ...m, hold: "size", reason: `the same shape drawn at ${k.toFixed(2)}x the seed's size — a different size is usually a different symbol (another device, fixture size or scale); count it under its own condition or confirm it is this one` });
      continue;
    }
    if (fill?.target) {
      const f = fillNear(fill.target, m.at, rIn);
      const filled = f >= FILL_SHARE * fill.seedLen;
      if (filled !== seedFilled) {
        held.push({ ...m, hold: "fill", reason: filled
          ? "the same outline with a dark fill or shading the seed does not have — an emergency, GFCI, switched or existing variant; count it under its own condition or confirm it is this one"
          : "the same outline without the fill or shading the seed has — the plain version of the symbol; count it under its own condition or confirm it is this one" });
        continue;
      }
    }
    if (word) {
      const got = lettersIn(letters!.spans, m.at, rIn0, rIn0).join("").replace(/[^A-Z0-9$]/g, "");
      if (got !== word) {
        held.push({ ...m, hold: "lettering", reason: got
          ? `the same outline ${/^[0-9]/.test(got) ? "numbered" : "lettered"} "${got}" where the seed reads "${word}" — another ${/^[0-9]/.test(word) ? "keyed note or device" : "device"} in the same outline; count it under its own condition or confirm it is this one`
          : `the same outline without the seed's ${/^[0-9]/.test(word) ? "number" : "lettering"} "${word}" — another device in the same outline, or lettering drawn as linework; look before counting it` });
        continue;
      }
    }
    keep.push(m);
  }
  const r = Math.hypot(rect[1][0] - rect[0][0], rect[1][1] - rect[0][1]) / 2;
  const free = held.filter((w) => !keep.some((m) => Math.hypot(m.at[0] - w.at[0], m.at[1] - w.at[1]) < r));
  return { matches: keep, withheld: free };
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
    return cx >= rect[0][0] && cx <= rect[1][0] && cy >= rect[0][1] && cy <= rect[1][1];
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

export function computeCanvasSweep({ segs: segsIn, meta, rect, lum, spans, variantGuard = true, labels: readLabels = false, penGate = true, sizes = "auto" }: CanvasSweepInput): CanvasSweepOutput {
  const ink=symbolLinework(segsIn,meta,lum as ArrayLike<number> | undefined);
  segsIn=ink.segs;lum=ink.lum;
  const segs = segsIn as number[];
  let res: any, fp: any, seedName: any = null, offPenSuppressed = 0;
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
    const offPen = offPenQuestions((res.lum_gate?.at || []) as Pt[], res.matches.length);
    offPenSuppressed = offPen.suppressed;
    if (offPen.listed.length) {
      res = { ...res, withheld: [...res.withheld, ...offPen.listed.map((at) => ({ at, score: 1, rotation: 0, mirrored: false, hold: "pen",
        reason: OFFPEN_REASON }))] };
    }
    const fills = fillIndex(segsIn, ink.meta, lum as ArrayLike<number> | undefined);
    const seedAt: Pt = [(rect[0][0] + rect[1][0]) / 2, (rect[0][1] + rect[1][1]) / 2];
    res = { ...res, ...reviewPlacements(res.matches, res.withheld, rect, fills ? { target: fills, seedLen: fp.totalLen,
      seedFill: fillNear(fills, seedAt, Math.min(rect[1][0] - rect[0][0], rect[1][1] - rect[0][1]) / 2) } : undefined,
      { word: seedWord(spans, rect), spans }) };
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
  // One physical spot, ONE question: readings of one near-miss cluster at a quarter of the marquee diagonal, so the
  // review lane never draws stacked rings or lets two readings of one symbol both be accepted.
  const rawQ = res.withheld.map((w: any, i: number) => ({ ...w, label: L(1 + nM + i) }));
  const questions: any[] = clusterSweepQuestions(rawQ,rect).map((q: any)=>({...q,state:"open"}));
  return {
    ok: true,
    seed: { center: res.seed.center, segments: res.seed.segments, length_px: res.seed.length_px, label: L(0), ...(res.seed.cropped ? { cropped: res.seed.cropped } : {}) },
    matches: res.matches.map((m: any, i: number) => ({ ...m, label: L(1 + i) })),
    questions,
    complete: res.complete, considered: res.candidates.considered, dropped: res.candidates.dropped,
    ...(offPenSuppressed ? { off_pen_pattern: offPenSuppressed } : {}),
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
  try {
    const textBoxes = spans.map((sp) => [sp.x0, sp.y0, sp.x1, sp.y1]);
    const fp: any = fingerprintSymbol(ink.segs, rect, ink.lum as never, { textBoxes, meta: ink.meta } as never);
    assertDistinctiveSymbolSeed(fp);
    const fills = fillIndex(ink.segs, ink.meta, ink.lum);
    const seedFill = fills ? fillNear(fills, [(rect[0][0] + rect[1][0]) / 2, (rect[0][1] + rect[1][1]) / 2],
      Math.min(rect[1][0] - rect[0][0], rect[1][1] - rect[0][1]) / 2) : null;
    return { ok: true, fp, seedFill, seedWord: seedWord(spans, rect), seed: { center: [Math.round(fp.rawCenter[0] * 10) / 10, Math.round(fp.rawCenter[1] * 10) / 10],
      segments: fp.segments, length_px: Math.round(fp.totalLen * 10) / 10 } };
  } catch (e) {
    return { ok: false, refusal: String((e as Error)?.message || e) };
  }
}

export function computeCanvasSweepAcross({ fp, rect, target, source = false, variantGuard = true, penGate = true, seedFill, seedWord: word = null, sizes = "auto" }:
  { fp: any; rect: [Pt, Pt]; target: { segs: ArrayLike<number>; meta?: ArrayLike<number>; lum?: unknown; spans?: Span[] };
    source?: boolean; variantGuard?: boolean; penGate?: boolean; sizes?: SweepSizes; seedFill?: number | null; seedWord?: string | null }): CanvasSweepOutput | { ok: true; matches: any[]; questions: any[]; complete: boolean; considered: number; dropped: number } {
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
    const offPen = offPenQuestions((m.lum_gate?.at || []) as Pt[], m.matches.length);
    const withheld = [...m.withheld, ...offPen.listed.map((at) => ({ at, score: 1, rotation: 0, mirrored: false, hold: "pen",
      reason: OFFPEN_REASON }))];
    const fills = seedFill != null ? fillIndex(ink.segs, ink.meta, lum) : null;
    const reviewed = reviewPlacements(m.matches, withheld, rect,
      fills ? { target: fills, seedLen: fp.totalLen, seedFill: seedFill as number } : undefined,
      { word, spans: target.spans });
    const questions: any[] = clusterSweepQuestions(reviewed.withheld, rect).map((q: any) => ({ ...q, state: "open" }));
    return { ok: true, matches: reviewed.matches, questions, ...(offPen.suppressed ? { off_pen_pattern: offPen.suppressed } : {}), complete: m.complete, considered: m.candidates.considered, dropped: m.candidates.dropped };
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
    const out: any = computeCanvasSweepAcross({ fp: msg.fp, rect: msg.rect, source, seedFill: msg.seedFill, seedWord: msg.seedWord,
      target: { segs: msg.segs, meta: msg.meta, lum: msg.lum, spans: msg.spans || [] } });
    if (!out.ok) return out;
    return { ok: true, r: { sheets: [{ key: msg.key, matches: out.matches, withheld: out.questions, source,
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
