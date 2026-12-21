// Symbol Sweep — deterministic repeated-symbol matching (pure, no DOM;
// node-testable, the sheets.ts/oneclick.ts precedent).
//
// Plan symbols — drains, thresholds, fixtures, transition markers — are
// repeated vector blocks: the same little cluster of segments stamped across
// the sheet. Given ONE example instance (a marquee around it), find every
// other placement of that same cluster from the linework alone. No ML, no
// vision, no guessing: a placement either reproduces the seed's segments
// within a pixel tolerance or it doesn't, and the score says exactly how much
// of the seed it reproduced.
//
// The pipeline:
//   1. FINGERPRINT — the segments fully inside the seed rect, expressed
//      relative to their length-weighted centroid. Fully-inside, not
//      intersecting: a marquee around a drain must not drag in the wall run
//      passing behind it.
//   2. CANDIDATES — constellation anchoring. Sheets run 100k+ segments, so a
//      naive O(n·m) scan of every position is out. Instead, up to
//      ANCHOR_COUNT seed segments of DISTINCT quantized length (rarest
//      sheet-wide first — a rare length prunes hardest) each vote: every
//      sheet segment of matching length proposes the centroid the symbol
//      would have if that segment were this anchor, per symmetry transform.
//      Several anchors, deliberately: a placement stays discoverable even
//      when one of its segments is drawn perturbed (the near-miss case whose
//      whole point is to be REPORTED). Junction anchors add proposals when an
//      export splits every corresponding target line into subpaths.
//   3. SCORE — for each candidate placement, each transformed seed segment is
//      checked both endpoint-to-endpoint and by oriented line-body coverage.
//      The latter treats one drawn line split into several collinear PDF paths
//      as the same ink. Score = length-weighted fraction of seed linework
//      covered — a long wall-side matching counts more than a tick mark.
//   4. CLASSIFY — score ≥ scoreHigh is a match; [scoreLow, scoreHigh) is a
//      WITHHELD near-match with a reason (a question the caller can answer
//      with a look, never a silent commit or a silent drop); below is not the
//      symbol. The seed's own location is reported separately and never
//      returned as a match.
//
// Symmetry: symbols rotate and flip on plans, so placements are searched
// under the square's symmetry group — 0/90/180/270 rotation × optional
// mirror — with both options ON by default and independently switchable.
//
// Work is CEILINGED and the ceiling is REPORTED: by default every proposed
// placement is scored (proposal enumeration is paid before the cap ever
// applied, so the cap only ever saved scoring time — #261 measured 19 of 62
// receptacles surviving a 20k cap that saved ~1 s), up to a hard ceiling for
// pathological sheets. `complete: false` plus candidates.dropped > 0 means
// some placements were never scored, and the caller is told rather than
// handed a silently truncated count (the sheet_context decimation doctrine).
//
// Phase 2 splits the pipeline at its natural seam: fingerprintSymbol (step 1)
// builds the centroid-relative fingerprint from ONE sheet's segments, and
// matchSymbol (steps 2–4) searches ANY sheet's segments for it — so a symbol
// marqueed on a detail or legend sheet can be counted across the plan sheets.
//
// Scale (#186). The fingerprint is size-true — translation plus the square
// symmetry group, no scaling — and the search stays that way: a scale SEARCH
// would trade exactness for guesses. But a detail sheet is drawn enlarged
// (1-1/2" = 1'-0" against a 1/8" plan is a 12× ratio), so a size-true search
// finds nothing there and, worse, finds it silently: no placement clears
// scoreLow, so zero matches with zero near-misses reads exactly like "that
// symbol isn't on these sheets." The fix is a STATED ratio, never a searched
// one — `opts.scale` is seed-sheet px per target-sheet px, which the caller
// computes from the two sheets' own committed scales (upp_seed / upp_target).
// One number, derived from data the estimator already stated. The endpoint
// test stays exactly as strict; tolerance rides the ratio only when the seed
// is being MAGNIFIED (its jitter magnifies with it), so scale ≤ 1 and the
// whole one-sheet surface are bit-for-bit unchanged.
//
// sweepSymbols composes the two on one sheet, unchanged.

import { dashChains, sheetDashChains } from "./symbolDash.ts";
import {
  fitAffine, decomposeAffine, affineWithinBounds, gatherCorrespondences, DEFAULT_AFFINE_BOUNDS,
} from "./symbolAffine.ts";
import { isEquipTag } from "./equiptags.ts";
import { LABEL_TOKEN_RE } from "./symbollabels.ts";

export type Point = [number, number];

/** Minimal text-run shape used only to decide which pages a SET-wide symbol
 * sweep may count. PDF exporters commonly split a visible sheet title into
 * several adjacent runs (for example "MECHANICAL" + "VENTILATION -" +
 * "BASEMENT PLAN - AREA 1"). The shared sheet graph intentionally classifies
 * each run independently; symbol sweep must not make an obvious plan vanish
 * merely because that title was fragmented by the exporter.
 *
 * This helper is deliberately narrower than a general sheet classifier. It
 * only vouches for a short, same-line title that STARTS with an AEC discipline
 * and contains PLAN. Cover/index protection remains the caller's job, and no
 * schedule/table classification passes through here. */
export interface SymbolSweepRoleSpan {
  str: string;
  x: number;
  y: number;
  w: number;
  h: number;
  rot?: number;
}

const SYMBOL_SWEEP_PLAN_TITLE_RE = /^(?:MECHANICAL|HVAC|DUCTWORK|PIPING|PLUMBING|ELECTRICAL|LIGHTING|POWER|SPRINKLER|FIRE PROTECTION|ARCHITECTURAL|FLOOR|CEILING|ROOF|SITE|EQUIPMENT)\b(?=.{0,80}\bPLAN\b)/;

function isSymbolSweepPlanTitle(text: string): boolean {
  const title = text
    .trim()
    .toUpperCase()
    .replace(/[\u2010-\u2015]/g, "-")
    .replace(/\s+/g, " ");
  return title.length >= 8 && title.length <= 96 && SYMBOL_SWEEP_PLAN_TITLE_RE.test(title);
}

export function hasSymbolSweepPlanTitle(spans: SymbolSweepRoleSpan[]): boolean {
  const runs = spans
    .filter((span) => span.str.trim() && Number.isFinite(span.x) && Number.isFinite(span.y)
      && Number.isFinite(span.w) && Number.isFinite(span.h) && span.h > 0)
    .map((span) => ({ ...span, str: span.str.trim(), rot: span.rot ?? 0 }));
  // Build only short, visually contiguous runs on one baseline. Starting the
  // regex at the discipline word prevents a sheet-list row such as
  // "M5.01  MECHANICAL FLOOR PLAN" from turning its index/cover into a plan.
  const ordered = [...runs].sort((a, b) => (a.rot - b.rot) || (a.y - b.y) || (a.x - b.x));
  for (let i = 0; i < ordered.length; i++) {
    const first = ordered[i];
    const previous = ordered[i - 1];
    const prefixedBySheetNumber = !!previous
      && previous.rot === first.rot
      && /^(?:[A-Z]{1,3}[-.]?)?\d{1,3}(?:\.\d{1,2})?[A-Z]?$/.test(previous.str.trim().toUpperCase())
      && Math.abs((previous.y + previous.h / 2) - (first.y + first.h / 2)) <= Math.max(3, Math.min(previous.h, first.h) * 0.65)
      && first.x - (previous.x + previous.w) <= Math.max(previous.h, first.h) * 8;
    if (prefixedBySheetNumber) continue;
    let text = first.str;
    if (isSymbolSweepPlanTitle(text)) return true;
    let right = first.x + first.w;
    const cy = first.y + first.h / 2;
    for (let j = i + 1; j < ordered.length && j <= i + 7; j++) {
      const next = ordered[j];
      if (next.rot !== first.rot) break;
      const nextCy = next.y + next.h / 2;
      if (Math.abs(nextCy - cy) > Math.max(3, Math.min(first.h, next.h) * 0.65)) break;
      const gap = next.x - right;
      if (gap < -Math.max(first.h, next.h) || gap > Math.max(first.h, next.h) * 8) break;
      text += ` ${next.str}`;
      right = Math.max(right, next.x + next.w);
      if (text.length > 96) break;
      if (isSymbolSweepPlanTitle(text)) return true;
    }
  }
  return false;
}

/** Conservative HVAC/BAS field-plan recovery for PDFs whose visible title is
 * outlined vector glyphs and therefore absent from the text layer. This is
 * evidence, not a project vocabulary: either a real MATCHLINE is accompanied
 * by several field annotations, or repeated equipment tags and flow values
 * are independently dispersed in both page axes. A schedule's aligned MARK
 * and CFM/GPM columns fail that dispersion test even when it contains dozens
 * of rows. */
export function hasSymbolSweepPlanEvidence(
  spans: SymbolSweepRoleSpan[],
  width: number,
  height: number,
): boolean {
  if (hasSymbolSweepPlanTitle(spans)) return true;
  if (!(width > 0 && height > 0)) return false;

  const normalized = spans.map((span) => ({
    ...span,
    text: span.str.trim().toUpperCase().replace(/\s+/g, " "),
  }));
  const fieldTags = normalized.filter((span) => /^[A-Z]{1,6}-[A-Z0-9]+(?:[.-][A-Z0-9]+)*$/.test(span.text));
  const flows = normalized.filter((span) => /\b\d[\d,.]*\s*(?:CFM|GPM)\b/.test(span.text));
  const hasMatchline = normalized.some((span) => /^MATCH\s*LINE$/.test(span.text));
  if (hasMatchline && fieldTags.length >= 2 && flows.length >= 4) return true;
  if (fieldTags.length < 6 || flows.length < 8) return false;

  const dispersed = (items: typeof normalized): boolean => {
    const xs = items.map((span) => span.x + span.w / 2);
    const ys = items.map((span) => span.y + span.h / 2);
    return Math.max(...xs) - Math.min(...xs) >= width * 0.20
      && Math.max(...ys) - Math.min(...ys) >= height * 0.20;
  };
  return dispersed(fieldTags) && dispersed(flows);
}

/** Phase 1 of docs/SYMBOL-SWEEP-AFFINE-GOAL.md §4.3 — bounds and toggles for
 * affine refinement/search. `enabled` stays false until Phase 5 flips the
 * default; every other field is meaningless while it is. */
export interface AffineOptions {
  enabled?: boolean;
  /** Default 1.5 — see symbolAffine.ts's `AffineBounds`. */
  maxStretch?: number;
  /** Default 10. */
  maxShearDeg?: number;
  /** Phase 2 — continuous-rotation candidate generation. Default true once
   * `affine.enabled`. */
  rotationSearch?: boolean;
  /** Phase 3 — two-segment-basis affine candidate generation (anisotropic
   * stretch/shear proposal, not just refinement of an already-proposed
   * placement). Default false: `symbol_sweep` itself never turns this on —
   * see docs/SYMBOL-SWEEP-AFFINE-GOAL.md §6. */
  scaleSearch?: boolean;
}

/** docs/SYMBOL-SWEEP-AFFINE-GOAL.md Phase 5 §4 — the ONE translation from
 * the tool-schema wire shape (`enabled`/`max_stretch`/`max_shear_deg`/
 * `scale_search`, snake_case, what a JSON-schema/zod tool input actually
 * carries) to `AffineOptions` (camelCase, what `matchSymbol`/`sweepSymbols`
 * take). Both the MCP `symbol_sweep`/`sweep_schedule_row` tools
 * (`mcp/src/tools.ts`) and the canvas agent tool (`web/src/lib/
 * agentTools.js`) call this SAME function rather than each writing their
 * own object-literal mapping — the "canvas and MCP cannot disagree"
 * doctrine enforced structurally (one shared translation can't drift out
 * of sync with itself) rather than by a test that merely checks two
 * independent copies still happen to agree. Returns undefined for
 * undefined input (an omitted `affine` wire field stays exactly that —
 * absent — never an object of defaults). */
export function affineOptionsFromWire(a: {
  enabled?: boolean; max_stretch?: number; max_shear_deg?: number; scale_search?: boolean;
} | undefined): AffineOptions | undefined {
  if (!a) return undefined;
  return { enabled: a.enabled, maxStretch: a.max_stretch, maxShearDeg: a.max_shear_deg, scaleSearch: a.scale_search };
}

/** The single affine wire default used by the MCP schemas, browser Agent and
 * corpus gates. Keeping the literal here prevents a UI/MCP default drift; the
 * Session also owns the omitted-option fallback for direct production calls. */
export const AFFINE_WIRE_DEFAULT = { enabled: true, max_stretch: 1.5, max_shear_deg: 10, scale_search: false } as const;

/** §4.1 — disclosed on a row whenever affine refinement (not the rigid
 * search) produced the kept placement. Absent on a row the rigid path
 * committed without refinement, so a same-as-today sweep produces
 * same-as-today rows. */
export interface SweepTransform {
  /** Degrees CW, image space (y down), [0, 360). Continuous. */
  rotation_deg: number;
  /** Scale along the seed's own x / y axes, AFTER the stated uniform ratio
   * (opts.scale) is divided out — 1.0 means "as drawn on the seed sheet". */
  scale_x: number;
  scale_y: number;
  /** Deviation from a right angle between the seed's axes, degrees. */
  shear_deg: number;
  mirrored: boolean;
  /** RMS residual of the fit, px, and the tolerance the re-score used. */
  rms_px: number;
  tol_px: number;
  /** How the placement was found: "rigid" (one of the 8 matrices, then
   * refined), "rotation" (Phase 2 basis), "affine" (Phase 3 basis). */
  via: "rigid" | "rotation" | "affine";
}

export interface SweepOptions {
  /** Also try 90/180/270 rotated placements (default true — symbols rotate on plans). */
  rotations?: boolean;
  /** Also try mirrored placements (default true). */
  mirror?: boolean;
  /** Phase 1+ of docs/SYMBOL-SWEEP-AFFINE-GOAL.md — off by default (byte-
   * for-byte the pre-affine rigid search when absent). See AffineOptions. */
  affine?: AffineOptions;
  /** Endpoint match tolerance, image px (default 2 — CAD jitter, not drift). */
  tolPx?: number;
  /** Commit bar: score ≥ this is a match (default 0.92). */
  scoreHigh?: number;
  /** Withhold floor: [scoreLow, scoreHigh) is a reported near-match (default 0.75). */
  scoreLow?: number;
  /** Whole-symbol mode: demote richer-variant placements (extra linework past
   * SWEEP_EXTRA_MAX) to withheld instead of matching them with disclosure.
   * Default false — the contained-seed workflow (#259) depends on supersets
   * matching. Stands down when counter-examples are in play. */
  variantGuard?: boolean;
  /** Cap on scored placements (default SWEEP_CANDIDATE_CEILING — every
   * proposal is scored unless the sheet is pathological). Overflow is
   * counted in candidates.dropped and flips `complete` false, never silent. */
  maxCandidates?: number;
  /** The sheet's per-segment stroke luminance (#260), aligned to `segs`.
   * Carried through on its own; it gates NOTHING unless `lumTol` is stated. */
  lum?: Uint8Array;
  /** Stated luminance tolerance, 0–255: a sheet segment only answers for a
   * seed segment when their stroke luminances are within it (#260, reported by
   * @FrankAtGHub). Opt-in and disclosed, in the spirit of `tolPx` — a hidden
   * color heuristic would silently drop a symbol somebody redrew in a
   * different pen. The case it exists for is a flattened export where a black
   * fixture outline and a grey ceiling grid are geometrically identical: 0 vs
   * 219 is not a near miss, so a tolerance of 32–64 separates them without
   * touching anti-aliasing wobble. Ignored when no `lum` is supplied. */
  lumTol?: number;
  /** Counter-examples: rects around instances you do NOT mean (#259, reported
   * by @FrankAtGHub). The same gesture as the seed — drag a box around the
   * thing that is not it — and the engine works out WHY it is not it. See
   * `buildNegative` for the two mechanics and how the mode is inferred. Read
   * against the segments handed to THIS call; for a sweep that crosses sheets,
   * build them once on the seed sheet and pass `negatives` instead. */
  exclude?: Array<[Point, Point]>;
  /** Counter-examples already read (canonical frame) — the cross-sheet form of
   * `exclude`, scaled with the fingerprint when a size ratio applies. */
  negatives?: SymbolNegative[];
  /** Phase 4 of docs/SYMBOL-SWEEP-AFFINE-GOAL.md — exclude exploded-text
   * clusters (a PDF exporter that turns text into vector strokes leaves a
   * dense cluster of short glyph-stroke segments, not one drawn symbol) from
   * the SHEET-side "extra linework" tally in `extraFor`, so a tag or label
   * drawn near a real instance never reads as a richer-variant suspect.
   * Default: on when `affine.enabled` is, off otherwise — an exploded-tag
   * false extra is exactly the kind of "changed symbol" noise this document
   * is about, so it rides the same opt-in as the rest of that work. See
   * `fingerprintSymbol`'s own `dropGlyphClusters` parameter for the SEED-side
   * counterpart (baked into the fingerprint at construction, not an option
   * here — a fingerprint is built once and reused across many sweeps). */
  dropGlyphClusters?: boolean;
  /** Phase E of docs/SYMBOL-SWEEP-CLEAN-CORPUS-GOAL.md — the PDF's OWN text
   * layer, `[x0,y0,x1,y1]` boxes in image px. Unlike `dropGlyphClusters`
   * (a geometric GUESS at what looks like exploded text), a text box is an
   * authoritative fact from the PDF itself — a segment whose BOTH endpoints
   * fall inside a text box (dilated by `2·tol`) is masked from the SHEET-
   * side "extra linework" tally unconditionally, independent of
   * `dropGlyphClusters` and applied BEFORE that geometric heuristic runs
   * (so real symbol geometry the heuristic might have kept is never
   * re-litigated once the text layer already explains it). See
   * `fingerprintSymbol`'s own `textBoxes` for the SEED-side counterpart. */
  textBoxes?: [number, number, number, number][];
  /** Per-segment flag bytes (the canvas's meta: curve / clip / fill-only bit 4), aligned with `segs`: lets seed cropping tell a lighter fill from a lighter stroked line. */
  meta?: ArrayLike<number>;
}

export interface SweepMatch {
  /** The placed symbol's centroid, image px. */
  at: Point;
  /** Length-weighted fraction of seed segments matched, 0..1. */
  score: number;
  /** Detected rotation, degrees CW in image space (y down): 0 | 90 | 180 | 270. */
  rotation: number;
  mirrored: boolean;
  /** SWEEP_EXTRA_MAX disclosure: present when the placement carries more than
   * the bar in UNMATCHED extra linework (fraction of the seed's total length)
   * — a richer-variant suspect. On a match row it says LOOK AT THIS ONE FIRST;
   * under variantGuard such placements demote to withheld instead. */
  extra?: number;
  /** Present only when affine refinement (§4.1) is the reason this row was
   * found/kept — see SweepTransform. */
  transform?: SweepTransform;
}

export interface SweepWithheld extends SweepMatch {
  reason: string;
  /** Present when the row CLEARED the score bar and is nonetheless withheld
   * for a reason that is not about score: `"bounds"` — the fitted transform
   * is outside the stated affine bounds (§4.2); `"density"` — a
   * widened-tolerance read within one symbol footprint of another accepted
   * match. Such a row is disclosed, but it is NOT a corroboration candidate
   * — see `LabelPlacementOptions.eligible` in symbollabels.ts. A degenerate
   * high-scoring fit was found, on the real corpus, competing for and
   * winning a real instance's own drawn tag (docs/SYMBOL-SWEEP-CLEAN-
   * CORPUS-GOAL.md §2, C1, 2026-09-11) — `hold` is what lets the label layer
   * tell that row apart from a genuine near-miss without a geometric gate
   * of its own.
   *
   * A `"extra"` hold (widened tolerance + substantial extra ink) was
   * SPECIFIED but never shipped, and a companion fix to `extraFor`'s own
   * coverage-tolerance check was tried and reverted too — both measured
   * directly against all 47 real cases first and abandoned for real,
   * corpus-proven reasons. See docs/SYMBOL-SWEEP-CLEAN-CORPUS-GOAL.md §3
   * Phase C's own outcome note and Finding for the numbers. */
  hold?: "bounds" | "density";
}

/** A placement a counter-example rejected (#259). Disclosed the way `withheld`
 * is — with the negative that did it and what it saw — because an exclusion is
 * a judgement and judgements get revised: everything needed to reinstate it by
 * hand is here, without re-running the sweep. */
export interface SweepRejected extends SweepMatch {
  /** Index into the `exclude` array — which counter-example rejected it. */
  by: number;
  /** "shape": the negative's extra linework is present here. "crossing": a
   * line the negative sits ON runs through this placement unbroken. */
  mode: "shape" | "crossing" | "lettering";
  /** Fraction of that negative's discriminating evidence found here, 0..1. */
  evidence: number;
  reason: string;
}

export interface SweepResult {
  seed: {
    /** Segments the fingerprint was built from (fully inside the rect). */
    segments: number;
    /** The seed instance's own centroid, image px — reported, never a match. */
    center: Point;
    /** Total seed linework length, image px. */
    length_px: number;
    /** The marquee caught other linework and the symbol was cropped (see SymbolFingerprint.cropped). */
    cropped?: { segments: number; share: number };
  };
  matches: SweepMatch[];
  withheld: SweepWithheld[];
  /** When affine matching is enabled, the same already-scored rigid proposals
   * classified independently before refinement. This is internal evidence for
   * the shared label layer: a drawing tag claimed by both models keeps the
   * simpler rigid location, while a genuinely rotation/stretch-only tag can
   * still retain the affine placement. No second geometric sweep is run. */
  rigid_baseline?: RigidSymbolBaseline;
  /** Work accounting: dropped > 0 means the candidate ceiling bit and some
   * placements were never scored — the caller must be told. */
  candidates: { considered: number; dropped: number };
  /** True when every proposed placement was scored — the count is a total.
   * False means the ceiling bit: the count is a FLOOR, not a total (#261). */
  complete: boolean;
  /** Placements a counter-example rejected (#259) — named, with which negative
   * did it and what it saw, so an exclusion can be revised without re-running
   * the sweep. Empty when no counter-example was given. */
  rejected: SweepRejected[];
  /** What each counter-example was read AS (#259), in `exclude` order: the
   * mechanic inferred from the rect's own contents, how much discriminating
   * linework it carries, and where the engine found the instance it aligned
   * to. A negative that read as nothing usable is reported null — silence
   * there would look like a negative that simply never fired. */
  negatives?: Array<{ mode: "shape" | "crossing"; segments: number; center: Point } | null>;
  /** The stated luminance gate and what it cost, when one was applied (#260):
   * every placement the geometry would have committed and the pen did not,
   * named — a rejection is a question answered, and the caller can look. */
  lum_gate?: { tol: number; seed_lum: number[]; rejected: number; at: Point[] };
}

export interface RigidSymbolBaseline {
  matches: SweepMatch[];
  withheld: SweepWithheld[];
  rejected: SweepRejected[];
}

export const SWEEP_TOL_PX = 2;
export const SWEEP_SCORE_HIGH = 0.92;
export const SWEEP_SCORE_LOW = 0.75;

/** Refuse an interactive marquee that is too weak to identify a physical
 * symbol. A one/two-stroke fragment (or a tiny open three-to-five-stroke
 * scribble) can occur hundreds of times in pipework, borders, dimensions and
 * text outlines while still scoring 1.000. That is not a low-confidence
 * count; it is an under-specified question, so make the caller include the
 * rest of the symbol. Kept separate from fingerprintSymbol because automatic
 * schedule anchoring legitimately probes partial local motifs internally. */
export function assertDistinctiveSymbolSeed(fp: SymbolFingerprint): void {
  if (fp.segments < 3) {
    throw new Error(`The seed contains only ${fp.segments} vector segment${fp.segments === 1 ? "" : "s"} — too little geometry to identify one physical symbol. Tighten the marquee around the complete symbol, including its body rather than a pipe, leader, border, or text fragment.`);
  }
  if (fp.segments > 5) return;

  // Endpoint topology, with the ordinary sweep tolerance as the node merge
  // radius. A triangle/square/bowtie remains a legitimate compact seed; an
  // open tick, corner, zigzag, or bit of lettering does not become an
  // identifier merely because it happens to contain three-to-five strokes.
  const nodes: Point[] = [];
  const nodeFor = (p: Point): number => {
    const found = nodes.findIndex((n) => Math.hypot(n[0] - p[0], n[1] - p[1]) <= SWEEP_TOL_PX);
    if (found >= 0) return found;
    nodes.push(p);
    return nodes.length - 1;
  };
  const edges = new Set<string>();
  for (const [ax, ay, bx, by] of fp.rel) {
    const a = nodeFor([ax, ay]), b = nodeFor([bx, by]);
    if (a === b) continue;
    edges.add(a < b ? `${a}:${b}` : `${b}:${a}`);
  }
  const adj = nodes.map(() => [] as number[]);
  for (const edge of edges) {
    const [a, b] = edge.split(":").map(Number);
    adj[a].push(b); adj[b].push(a);
  }
  let hasCycle = false;
  const seen = new Set<number>();
  const visit = (at: number, parent: number): void => {
    seen.add(at);
    for (const next of adj[at]) {
      if (next === parent) continue;
      if (seen.has(next)) { hasCycle = true; continue; }
      visit(next, at);
    }
  };
  for (let i = 0; i < nodes.length && !hasCycle; i++) if (!seen.has(i)) visit(i, -1);
  if (!hasCycle) {
    throw new Error(`The seed contains only ${fp.segments} open vector segments with no closed body — too generic for a trustworthy sheet-wide symbol count. Expand the marquee to include the complete symbol outline or another connected identifying feature.`);
  }
}
/** The richer-variant bar (field report: grilles / vents / registers
 * confused). Recall alone cannot tell a symbol from a RICHER variant: a
 * supply register is a grille plus louver lines, so against a grille seed it
 * reproduces 100% of the seed's linework and reads as a match. Extra ink is
 * measured as the fraction of the seed's total length found UNMATCHED inside
 * the placement's footprint (fully inside, so a background run crossing the
 * symbol never counts against it — and coincident duplicate ink matches the
 * seed, so fill-and-stroke pairs and abutting tiles never count either).
 *
 * Two modes, because the same geometry carries opposite intents:
 * — DISCLOSURE (default): matches stand — #259's contained-seed workflow
 *   (seed a bare sub-shape, count the richer symbols that contain it, then
 *   exclude what you don't mean) depends on supersets matching — but every
 *   match past this bar carries its measured `extra` fraction, so a mislabel
 *   is named on the row instead of hiding in the count.
 * — GUARD (variantGuard: true): a whole-symbol workflow — such placements
 *   demote to withheld with the variant reason, Spline's behavior (where
 *   this term shipped first). The guard stands down when counter-examples
 *   are in play: supplying negatives IS manual variant discrimination. */
export const SWEEP_EXTRA_MAX = 0.30;
/** Lettering gate (matchSymbol): a text box at least this wide (x the symbol's footprint), or this tall, is words. */
export const LETTERING_WIDTH = 0.8;
export const LETTERING_HEIGHT = 0.4;
/** A stroke this short (px) is a speck: stipple, sand, a screened tone — background when its pen is lighter than
 * the symbol's own strokes. */
export const SPECK_LEN = 3;
/** toleranceOnly: a widened fit within this share of the symbol's footprint, reproducing RELATIVE_JITTER_BASE at the
 * base tolerance, is drafting jitter on a large symbol, not a different one. */
export const RELATIVE_JITTER = 0.05;
export const RELATIVE_JITTER_BASE = 0.85;
/** A placement that needed a widened tolerance must still fit within this share of the footprint RMS (or the base
 * tolerance, whichever is larger): a fan coil seed "fitted" a run of restroom exhaust duct at 4.2 px RMS under a
 * ±6 px widening (Set K M212); hand-placed chairs fit at 1.8 px on a 111 px seed. */
export const RELATIVE_RMS = 0.025;
const PEN_SAME = 24;
const SCREEN_SPECK_FRAC = 0.15;

/** keepIdx without its screened-background pens: luminance groups (within PEN_SAME) whose median stroke is a speck
 * and that are lighter than a group of real strokes in the same seed. */
function dropScreenPens(keepIdx: number[], segs: number[], lum: ArrayLike<number>): number[] {
  const groups: Array<{ lum: number; idx: number[]; lens: number[] }> = [];
  for (const i of keepIdx) {
    const l = lum[i] ?? 0;
    let g = groups.find((x) => Math.abs(x.lum - l) <= PEN_SAME);
    if (!g) { g = { lum: l, idx: [], lens: [] }; groups.push(g); }
    g.idx.push(i); g.lens.push(segLen(segs, i));
  }
  if (groups.length < 2) return keepIdx;
  const med = (v: number[]): number => { const a = [...v].sort((x, y) => x - y); return a[a.length >> 1]; };
  const solid = groups.filter((g) => med(g.lens) >= SPECK_LEN);
  if (!solid.length) return keepIdx;
  const darkest = Math.min(...solid.map((g) => g.lum));
  const drop = new Set(groups.filter((g) => med(g.lens) < SPECK_LEN && g.lum > darkest + PEN_SAME).flatMap((g) => g.idx));
  return drop.size ? keepIdx.filter((i) => !drop.has(i)) : keepIdx;
}
/** keepIdx without BACKGROUND ink in a lighter pen lying outside the symbol (2026-10-22, corpus benchmark): a
 * marquee round a floor drain also holds the gray architectural circle behind it, round a troffer a gray ceiling-grid
 * stub. Strokes in a pen more than BACKGROUND_PEN lighter than the darkest pen, not lying within the darkest pen's
 * bounds, are the drawing behind the symbol; a lighter pen INSIDE it (a gray-filled fan coil, an emergency
 * fixture's shading) is the symbol's own. Kept whole unless the darkest pen alone holds 3+ strokes. */
function dropBackgroundPens(keepIdx: number[], segs: number[], lum: ArrayLike<number>, meta?: ArrayLike<number>): number[] {
  let darkest = Infinity;
  for (const i of keepIdx) if (segLen(segs, i) >= SPECK_LEN) darkest = Math.min(darkest, lum[i] ?? 0);
  if (!Number.isFinite(darkest)) return keepIdx;
  const dark = keepIdx.filter((i) => (lum[i] ?? 0) <= darkest + PEN_SAME);
  if (dark.length < 3 || dark.length === keepIdx.length) return keepIdx;
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const i of dark) {
    x0 = Math.min(x0, segs[i * 4], segs[i * 4 + 2]); x1 = Math.max(x1, segs[i * 4], segs[i * 4 + 2]);
    y0 = Math.min(y0, segs[i * 4 + 1], segs[i * 4 + 3]); y1 = Math.max(y1, segs[i * 4 + 1], segs[i * 4 + 3]);
  }
  const pad = SWEEP_TOL_PX;
  const inside = (x: number, y: number): boolean => x >= x0 - pad && x <= x1 + pad && y >= y0 - pad && y <= y1 + pad;
  // ...and a lighter stroke lying ALONG one of the darker strokes is a neighbour's edge drawn over the symbol (Office
  // RCP: the blue edge of the box below a 2x2 fixture, on the fixture's own bottom side)
  const along = (i: number): boolean => {
    const L = segLen(segs, i);
    if (L < 1) return false;
    const ux = (segs[i * 4 + 2] - segs[i * 4]) / L, uy = (segs[i * 4 + 3] - segs[i * 4 + 1]) / L;
    const mx = (segs[i * 4] + segs[i * 4 + 2]) / 2, my = (segs[i * 4 + 1] + segs[i * 4 + 3]) / 2;
    return dark.some((j) => {
      const Lj = segLen(segs, j);
      if (Lj < 1) return false;
      const jx = (segs[j * 4 + 2] - segs[j * 4]) / Lj, jy = (segs[j * 4 + 3] - segs[j * 4 + 1]) / Lj;
      if (Math.abs(jx * ux + jy * uy) < Math.cos((5 * Math.PI) / 180)) return false;
      return distToSeg(mx, my, segs[j * 4], segs[j * 4 + 1], segs[j * 4 + 2], segs[j * 4 + 3]) <= 1.5;
    });
  };
  // A lighter stroke inside the dark bounds is the symbol's own (a gray fan-coil fill, an emergency fixture's shading)
  // only when the lighter drawing it belongs to stays inside too. A wall box's corner or a room outline touching the
  // symbol's bounds runs on OUT of them: the lighter strokes joined end to end into one drawing, any piece of which
  // leaves the dark bounds, are the drawing behind the symbol (FP104 keyed note seeded beside a room's wall box).
  const light = keepIdx.filter((i) => (lum[i] ?? 0) > darkest + BACKGROUND_PEN);
  const parent = new Map<number, number>(light.map((i) => [i, i]));
  const find = (i: number): number => { while (parent.get(i) !== i) { parent.set(i, parent.get(parent.get(i)!)!); i = parent.get(i)!; } return i; };
  for (let a = 0; a < light.length; a++) for (let b = a + 1; b < light.length; b++) {
    const i = light[a], j = light[b];
    let joined = false;
    for (let e = 0; e < 2 && !joined; e++) for (let f = 0; f < 2 && !joined; f++) {
      joined = Math.hypot(segs[i * 4 + 2 * e] - segs[j * 4 + 2 * f], segs[i * 4 + 2 * e + 1] - segs[j * 4 + 2 * f + 1]) <= pad;
    }
    if (joined) parent.set(find(i), find(j));
  }
  // ...and a lighter STROKED line (not a fill) over a third of the symbol's size, drawn in another pen, is a line of the drawing
  // lying across the symbol (a wall box's edge touching a keyed-note circle), whatever its ends do
  const dx = x1 - x0, dy = y1 - y0, darkDiag = Math.hypot(dx, dy);
  const longLine = (i: number): boolean => !!meta && !((meta[i] || 0) & 4) && segLen(segs, i) >= LONG_LINE_SHARE * darkDiag;
  const leaves = new Set<number>();
  for (const i of light) if (longLine(i) || !(inside(segs[i * 4], segs[i * 4 + 1]) && inside(segs[i * 4 + 2], segs[i * 4 + 3])) || along(i)) leaves.add(find(i));
  const kept = keepIdx.filter((i) => (lum[i] ?? 0) <= darkest + BACKGROUND_PEN || !leaves.has(find(i)));
  return kept.length >= 3 ? kept : keepIdx;
}
/** Share of an instance's matched ink that must be in the seed's own pens for the pen gate to pass. */
const PEN_MAJORITY = 0.75;
/** Attached linework excused as context, at most this share of the symbol's own ink. */
const ATTACH_EXCUSE_MAX = 0.6;
/** Crossing ink (extraFor): a stroke crossing into a placement's box counts as the placement's own extra ink only while
 *  the part of it outside the box is at most this share of the symbol's footprint (electrical trade check 2026-11-21). */
const CROSSING_OVERHANG_MAX = 0.3;
/** |log stretch| past which a fitted placement is not even a question (2.1x / 0.47x). */
const STRETCH_NEVER = 0.75;
/** A near-miss lacking a whole separate part of the seed this big (share of its ink) is another object. */
const PART_ABSENT_SHARE = 0.1;
/** A seed stroke continuing straight on past the marquee: joined within this many px, on the same line. */
const RUN_ON_OFFSET = 0.75;
const RUN_ON_COS = Math.cos((3 * Math.PI) / 180);
/** ...is dropped only while the symbol keeps this share of its ink. */
const RUN_ON_KEEP = 0.4;
/** A pen this much lighter than the seed's darkest is another layer of the drawing (PEN_GATE_TOL's step). */
const BACKGROUND_PEN = 48;
/** Share of a seed marquee's ink left out of the fingerprint above which the canvas says the box caught other linework. */
export const CROPPED_SHARE = 0.1;
/** A lighter-pen stroked line this share of the symbol's diagonal or longer is the drawing across the symbol, not the symbol. */
const LONG_LINE_SHARE = 0.35;
/** Hard ceiling on scored placements. Proposals are fully enumerated before
 * this ever applies, so it bounds SCORING time only — measured ~1.6 s at 87.5k
 * on a 50k-segment sheet (#261), so the ceiling costs single-digit seconds at
 * worst. It exists for pathological sheets, not as a tuning knob: small dense
 * device symbols (short, common segment lengths — most of an electrical sheet)
 * legitimately propose ~90k placements, and the old 20k default silently hid
 * 43 of 62 receptacles behind a plausible-looking count. */
export const SWEEP_CANDIDATE_CEILING = 250000;
/** Seed points probed per placement when the proposals exceed the ceiling. */
const PROBE_POINTS = 8;
/** Distinct-length anchors used for candidate generation. Three means a
 * placement survives discovery even with one perturbed segment — the
 * near-miss band exists to be populated, and a single anchor would hide
 * exactly the placements it is supposed to report. */
export const ANCHOR_COUNT = 3;
/** Seed segments shorter than this (px) are dropped from the fingerprint —
 * sub-pixel specks can't be matched at any honest tolerance. */
const MIN_SEG_LEN = 0.5;
/** A marquee holding more segments than this is not one symbol instance. */
const MAX_SEED_SEGS = 2000;
/** Stated size ratios outside this band say the two sheets disagree by more
 * than any real drawing set does — 64× is already past a full-size detail
 * against a 1/16" plan — so the likelier reading is a wrong `set_scale` on one
 * of them than a genuine ratio. Refused rather than swept. */
export const SWEEP_MIN_SCALE = 1 / 64;
export const SWEEP_MAX_SCALE = 64;
/** A scaled-down symbol must still be this many tolerance balls across, or
 * "matching" degenerates: every tolerance ball covers the whole symbol and
 * anything scores. The refusal is the honest answer — the detail is drawn too
 * large relative to the plan for its linework to survive the trip. */
const MIN_FOOTPRINT_TOLS = 6;

interface Xform { rotation: number; mirrored: boolean; m: [number, number, number, number]; }

/** The symmetry transforms to search, deterministic order: unmirrored
 * rotations first, 0° first — ties in dedupe resolve toward the plainest
 * reading. Matrices act on centroid-relative coords in image space (y down);
 * rotation is CW degrees in that frame. */
function transformsFor(rotations: boolean, mirror: boolean): Xform[] {
  const rots: [number, [number, number, number, number]][] = [
    [0, [1, 0, 0, 1]], [90, [0, -1, 1, 0]], [180, [-1, 0, 0, -1]], [270, [0, 1, -1, 0]],
  ];
  const use = rotations ? rots : rots.slice(0, 1);
  const out: Xform[] = use.map(([rotation, m]) => ({ rotation, mirrored: false, m }));
  if (mirror) {
    // reflect x, then rotate: m' = R · diag(-1, 1)
    for (const [rotation, m] of use) out.push({ rotation, mirrored: true, m: [-m[0], m[1], -m[2], m[3]] });
  }
  return out;
}

const apply = (m: [number, number, number, number], x: number, y: number): Point =>
  [m[0] * x + m[1] * y, m[2] * x + m[3] * y];

/** m ∘ t — apply t first, then m. Both are orthogonal 2×2s from transformsFor. */
const compose = (m: [number, number, number, number], t: [number, number, number, number]): [number, number, number, number] =>
  [m[0] * t[0] + m[1] * t[2], m[0] * t[1] + m[1] * t[3], m[2] * t[0] + m[3] * t[2], m[2] * t[1] + m[3] * t[3]];

// Each immutable grid answers the same cell neighborhood many times while
// scoring nearby placements. Bound both cell count and retained indices;
// callers keep their own scratch arrays and cannot mutate cached answers.
class NeighborhoodCache {
  private rows = new Map<number, Map<number, number[]>>();
  private cells = 0;
  private indices = 0;
  get(x: number, y: number): number[] | undefined { return this.rows.get(x)?.get(y); }
  put(x: number, y: number, values: number[]): void {
    if (values.length > 262144) return;
    if (this.cells >= 4096 || this.indices + values.length > 262144) {
      this.rows.clear(); this.cells = 0; this.indices = 0;
    }
    let row = this.rows.get(x);
    if (!row) { row = new Map(); this.rows.set(x, row); }
    row.set(y, values.slice()); this.cells++; this.indices += values.length;
  }
}

/** Endpoint spatial hash over the sheet's segments: cell → segment indices
 * with an endpoint in that cell. Cell size ≥ 2×tol so a tolerance ball around
 * any query point is covered by the 3×3 cell neighborhood. */
export class EndpointGrid {
  private cells = new Map<number, number[]>();
  private neighborhoods = new NeighborhoodCache();
  private cell: number;
  private segs: number[];
  constructor(segs: number[], tol: number) {
    this.segs = segs;
    this.cell = Math.max(2 * tol, 4);
    const n = segs.length >> 2;
    for (let i = 0; i < n; i++) {
      this.add(segs[i * 4], segs[i * 4 + 1], i);
      this.add(segs[i * 4 + 2], segs[i * 4 + 3], i);
    }
  }
  private key(cx: number, cy: number): number { return cx * 73856093 ^ cy * 19349663; }
  /** Segment indices with an endpoint anywhere in the rect (deduped) — the
   * SWEEP_EXTRA_MAX footprint query; any segment FULLY inside the rect
   * necessarily has both endpoints in covered cells. */
  nearRect(x0: number, y0: number, x1: number, y1: number): Set<number> {
    const out = new Set<number>();
    const c0x = Math.floor(x0 / this.cell), c1x = Math.floor(x1 / this.cell);
    const c0y = Math.floor(y0 / this.cell), c1y = Math.floor(y1 / this.cell);
    for (let cy = c0y; cy <= c1y; cy++) for (let cx = c0x; cx <= c1x; cx++) {
      const a = this.cells.get(this.key(cx, cy));
      if (a) for (const i of a) out.add(i);
    }
    return out;
  }
  private add(x: number, y: number, i: number): void {
    const k = this.key(Math.floor(x / this.cell), Math.floor(y / this.cell));
    const a = this.cells.get(k);
    if (a) { if (a[a.length - 1] !== i) a.push(i); } else this.cells.set(k, [i]);
  }
  /** Indices of segments with an endpoint within one cell of (x, y). */
  near(x: number, y: number, out: number[]): number[] {
    out.length = 0;
    const cx = Math.floor(x / this.cell), cy = Math.floor(y / this.cell);
    const cached = this.neighborhoods.get(cx, cy);
    if (cached) { for (const i of cached) out.push(i); return out; }
    for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
      const a = this.cells.get(this.key(cx + dx, cy + dy));
      if (a) for (const i of a) out.push(i);
    }
    this.neighborhoods.put(cx, cy, out);
    return out;
  }
}

const segLen = (segs: number[], i: number): number =>
  Math.hypot(segs[i * 4 + 2] - segs[i * 4], segs[i * 4 + 3] - segs[i * 4 + 1]);

/** Immutable-sheet acceleration shared by every fingerprint swept against the
 * same extracted geometry. A project takeoff can call matchSymbol hundreds of
 * times per plan sheet; rebuilding the length histogram and endpoint hash for
 * every equipment row is identical O(sheet segments) work each time.
 *
 * Geometry arrays are immutable after extraction and identity-stable in both
 * the browser and MCP Session. Weak keys release the index with the geometry,
 * so this adds no document-lifetime leak. Endpoint grids depend on tolerance
 * (cross-scale sweeps can change it); cap variants per sheet so pathological
 * scale metadata cannot grow an unbounded cache. */
interface SheetMatchIndex {
  lengths: Float64Array;
  lenBucket: Map<number, number[]>;
  endpointGrids: Map<number, EndpointGrid>;
  junctionIndexes: Map<number, Junction[]>;
}

interface Junction { x: number; y: number; dirs: number[] }

const undirectedAngle = (dy: number, dx: number): number => {
  let a = Math.atan2(dy, dx) % Math.PI;
  if (a < 0) a += Math.PI;
  return a;
};

const angleDelta = (a: number, b: number): number => {
  const d = Math.abs(a - b);
  return Math.min(d, Math.PI - d);
};

/** Phase 4 of docs/SYMBOL-SWEEP-AFFINE-GOAL.md — exploded-text detection. A
 * PDF exporter that turns text into vector strokes leaves a dense cluster of
 * individually-short segments (one per glyph stroke) rather than one drawn
 * symbol. Marks entries as glyph-cluster ink when they form a group of at
 * least MIN_GLYPH_CLUSTER segments, each no longer than `4·tol` (a tick mark
 * or hardware feature this short but ALONE never reaches the cluster size;
 * a real symbol's own strokes are typically longer than this), whose union
 * bounding box is small relative to `refDiag` (a whole symbol's own
 * footprint diagonal — a label sits inside a small corner of it, it doesn't
 * span it), and whose directions are genuinely varied (glyph strokes go many
 * ways; a hardware feature made of near-parallel short segments does not).
 * `pts` is `[ax, ay, bx, by]` per entry, any coordinate frame (centroid-
 * relative or absolute — this is purely geometric); returns a same-length,
 * same-order mask. Pure: never mutates `pts`, never throws. */
const MIN_GLYPH_CLUSTER = 6;
const GLYPH_CLUSTER_MIN_DIRS = 3;
function glyphClusterMask(
  pts: ReadonlyArray<readonly [number, number, number, number]>, tol: number, refDiag: number,
): boolean[] {
  const n = pts.length;
  const mask = new Array<boolean>(n).fill(false);
  const shortMax = 4 * tol;
  const short: number[] = [];
  for (let i = 0; i < n; i++) {
    const [ax, ay, bx, by] = pts[i];
    if (Math.hypot(bx - ax, by - ay) <= shortMax) short.push(i);
  }
  if (short.length < MIN_GLYPH_CLUSTER) return mask;
  // Union-find over the SHORT subset only — a long structural line never
  // participates in a glyph cluster regardless of proximity to one.
  const parent = short.map((_, k) => k);
  const find = (x: number): number => {
    while (parent[x] !== x) { parent[x] = parent[parent[x]]; x = parent[x]; }
    return x;
  };
  const union = (a: number, b: number): void => {
    const ra = find(a), rb = find(b);
    if (ra !== rb) parent[ra] = rb;
  };
  const link = Math.max(4 * tol, 4); // small letter-to-letter gap, not a search radius
  // Exact spatial broad phase for the old all-pairs test below. Two segments
  // can link only when at least one endpoint pair is within `link`; with a
  // cell width of `link`, such endpoints must occupy the same or an adjacent
  // cell. Candidate segment indices are sorted before the unchanged distance
  // predicate runs, preserving the quadratic implementation's `(a,b)` order
  // and therefore its deterministic union/group output while avoiding O(n²)
  // work on dense CAD sheets.
  const endpointCells = new Map<string, number[]>();
  const cell = (v: number): number => Math.floor(v / link);
  const addEndpoint = (segmentIndex: number, x: number, y: number): void => {
    const key = `${cell(x)}:${cell(y)}`;
    const entries = endpointCells.get(key);
    if (entries) entries.push(segmentIndex);
    else endpointCells.set(key, [segmentIndex]);
  };
  for (let k = 0; k < short.length; k++) {
    const [ax, ay, bx, by] = pts[short[k]];
    addEndpoint(k, ax, ay);
    addEndpoint(k, bx, by);
  }
  for (let a = 0; a < short.length; a++) {
    const [ax0, ay0, ax1, ay1] = pts[short[a]];
    const nearby = new Set<number>();
    for (const [x, y] of [[ax0, ay0], [ax1, ay1]] as const) {
      const cx = cell(x), cy = cell(y);
      for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
        for (const b of endpointCells.get(`${cx + dx}:${cy + dy}`) || []) {
          if (b > a) nearby.add(b);
        }
      }
    }
    for (const b of [...nearby].sort((x, y) => x - y)) {
      const [bx0, by0, bx1, by1] = pts[short[b]];
      const d = Math.min(
        Math.hypot(ax0 - bx0, ay0 - by0), Math.hypot(ax0 - bx1, ay0 - by1),
        Math.hypot(ax1 - bx0, ay1 - by0), Math.hypot(ax1 - bx1, ay1 - by1),
      );
      if (d <= link) union(a, b);
    }
  }
  const groups = new Map<number, number[]>();
  for (let k = 0; k < short.length; k++) {
    const r = find(k);
    const arr = groups.get(r);
    if (arr) arr.push(k); else groups.set(r, [k]);
  }
  for (const idxs of groups.values()) {
    if (idxs.length < MIN_GLYPH_CLUSTER) continue;
    let bx0 = Infinity, by0 = Infinity, bx1 = -Infinity, by1 = -Infinity;
    const dirs: number[] = [];
    for (const k of idxs) {
      const [ax, ay, bx, by] = pts[short[k]];
      bx0 = Math.min(bx0, ax, bx); by0 = Math.min(by0, ay, by);
      bx1 = Math.max(bx1, ax, bx); by1 = Math.max(by1, ay, by);
      const a = undirectedAngle(by - ay, bx - ax);
      if (!dirs.some((d) => angleDelta(d, a) <= (15 * Math.PI) / 180)) dirs.push(a);
    }
    const longSide = Math.max(bx1 - bx0, by1 - by0);
    if (longSide >= 0.25 * refDiag) continue; // spans too much to be a label
    if (dirs.length < GLYPH_CLUSTER_MIN_DIRS) continue; // too uniform to be text
    for (const k of idxs) mask[short[k]] = true;
  }
  return mask;
}

/** Phase E of docs/SYMBOL-SWEEP-CLEAN-CORPUS-GOAL.md — mask a segment whose
 * BOTH endpoints fall inside ANY of the given text boxes, each dilated by
 * `2·tol`. Unlike `glyphClusterMask` (a geometric GUESS from stroke shape
 * alone), this reads an authoritative fact the PDF's own text layer
 * already states — no cluster size or direction-diversity heuristic
 * involved. It still shares `glyphClusterMask`'s own `shortMax = 4·tol`
 * length cap, though: a real HVAC/BAS symbol is routinely drawn with its
 * tag lettering placed literally inside the symbol's own outline (e.g. an
 * "AI" callout inside a diamond body), so a text box can legitimately
 * overlap — and, without a length cap, incorrectly swallow — the symbol's
 * own long structural edges. Only a segment short enough to plausibly BE
 * glyph ink itself is eligible for text-box exclusion; a long edge is
 * never dropped no matter how completely a text box covers it.
 *
 * A length cap alone is not enough, though: a small symbol's own CURVED
 * body (a circle/bubble rendered as many short polyline chords, e.g. a
 * thermostat bubble) is made entirely of short segments too, and a tag
 * lettered inside that body (very common — "T" centered in a thermostat
 * bubble, "AI" inside a diamond) produces a text box whose OWN footprint
 * is a large fraction of the whole symbol's footprint, not a small
 * label-sized region off to one side. Confirmed directly on real corpus
 * data (case 42's thermostat bubble): a 33-segment seed dropped to 9
 * segments — the length cap alone did not stop most of the circle's own
 * arc chords, which happened to sit inside the dilated "T" text box too,
 * from being swept away alongside the glyph. So, mirroring
 * `glyphClusterMask`'s OWN `longSide >= 0.25 * refDiag` "spans too much to
 * be a label" guard, a text box is only trusted for exclusion when ITS
 * OWN dilated footprint is small relative to the whole symbol
 * (`refDiag`, the seed/local-window's own bbox diagonal) — a box that
 * covers a large share of the symbol is far more likely to be sitting
 * over the symbol's own real structure than to BE a small applied label.
 * `pts` and `boxes` share one coordinate frame (both absolute or both
 * centroid-relative — caller's choice, consistently). Pure: never
 * mutates its inputs, never throws. Empty/absent `boxes` returns an
 * all-false mask, same shape contract as `glyphClusterMask`. */
/** A text box up to this share of the symbol's diagonal holds glyph outlines (strokes wholly inside it). */
const GLYPH_BOX_SHARE = 0.65;
function textBoxMask(
  pts: ReadonlyArray<readonly [number, number, number, number]>,
  boxes: ReadonlyArray<readonly [number, number, number, number]> | undefined,
  tol: number,
  refDiag: number,
): boolean[] {
  const mask = new Array<boolean>(pts.length).fill(false);
  if (!boxes || !boxes.length) return mask;
  const shortMax = 4 * tol;
  const d = 2 * tol;
  const all = boxes.map(([x0, y0, x1, y1]) => [x0 - d, y0 - d, x1 + d, y1 + d] as const);
  // a box spanning too much of the symbol is more likely to be sitting
  // over real structure than to be a small applied label — same
  // fraction glyphClusterMask already uses for its own cluster bbox.
  const dilated = all.filter(([bx0, by0, bx1, by1]) => Math.max(bx1 - bx0, by1 - by0) < 0.25 * refDiag);
  // the letter inside a lettered circle (a junction box's "J", a thermostat's "T") nearly fills it: its font box is
  // most of the ring's diameter
  const glyphBoxes = boxes.filter(([bx0, by0, bx1, by1]) => Math.max(bx1 - bx0, by1 - by0) < GLYPH_BOX_SHARE * refDiag)
    .map(([x0, y0, x1, y1]) => [x0 - tol / 2, y0 - tol / 2, x1 + tol / 2, y1 + tol / 2] as const);
  if (!glyphBoxes.length) return mask;
  const inAnyBox = (x: number, y: number): boolean =>
    dilated.some(([bx0, by0, bx1, by1]) => x >= bx0 && x <= bx1 && y >= by0 && y <= by1);
  // a stroke wholly inside one small text box is that text's own glyph outline, whatever its length (a glyph drawn
  // in sub-pixel pieces arrives chord-joined: a "J" stem 6 px long); a symbol's edge passing a label leaves the box
  const inOneBox = (ax: number, ay: number, bx: number, by: number): boolean =>
    glyphBoxes.some(([x0, y0, x1, y1]) => Math.min(ax, bx) >= x0 && Math.max(ax, bx) <= x1 && Math.min(ay, by) >= y0 && Math.max(ay, by) <= y1);
  // ...counted by connected piece: a ring passing through the box's corner joins strokes outside it and stays
  const inside = pts.map(([ax, ay, bx, by]) => inOneBox(ax, ay, bx, by));
  const parent = pts.map((_, i) => i);
  const find = (i: number): number => { while (parent[i] !== i) i = parent[i] = parent[parent[i]]; return i; };
  const ends = new Map<string, number>();
  const q = 0.3;
  for (let i = 0; i < pts.length; i++) {
    for (const [x, y] of [[pts[i][0], pts[i][1]], [pts[i][2], pts[i][3]]]) {
      const kx = Math.round(x / q), ky = Math.round(y / q);
      for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
        const j = ends.get(`${kx + dx}:${ky + dy}`);
        if (j !== undefined) parent[find(i)] = find(j);
      }
      ends.set(`${kx}:${ky}`, i);
    }
  }
  const leaves = new Set<number>();
  for (let i = 0; i < pts.length; i++) if (!inside[i]) leaves.add(find(i));
  for (let i = 0; i < pts.length; i++) {
    const [ax, ay, bx, by] = pts[i];
    if (inside[i] && !leaves.has(find(i))) { mask[i] = true; continue; }
    if (Math.hypot(bx - ax, by - ay) > shortMax) continue; // never a symbol's own long edge
    if (inAnyBox(ax, ay) && inAnyBox(bx, by)) mask[i] = true;
  }
  return mask;
}

/** Endpoint junctions clustered at the stated matching tolerance. Original
 * CAD corners survive when every side is split into multiple PDF paths, so
 * their incident direction signatures complement whole-segment anchors. */
function buildJunctions(segs: number[], tol: number): Junction[] {
  const q = Math.max(tol, 0.5);
  const buckets = new Map<string, { sx: number; sy: number; n: number; dirs: number[] }>();
  const add = (x: number, y: number, dx: number, dy: number): void => {
    const key = `${Math.round(x / q)}:${Math.round(y / q)}`;
    let b = buckets.get(key);
    if (!b) { b = { sx: 0, sy: 0, n: 0, dirs: [] }; buckets.set(key, b); }
    b.sx += x; b.sy += y; b.n++;
    const a = undirectedAngle(dy, dx);
    if (!b.dirs.some((old) => angleDelta(old, a) <= 0.04)) b.dirs.push(a);
  };
  for (let i = 0; i < (segs.length >> 2); i++) {
    const ax = segs[i * 4], ay = segs[i * 4 + 1], bx = segs[i * 4 + 2], by = segs[i * 4 + 3];
    const dx = bx - ax, dy = by - ay;
    if (Math.hypot(dx, dy) < MIN_SEG_LEN) continue;
    add(ax, ay, dx, dy); add(bx, by, dx, dy);
  }
  return [...buckets.values()].map((b) => ({ x: b.sx / b.n, y: b.sy / b.n, dirs: b.dirs.sort((a, c) => a - c) }));
}

const MAX_TOLERANCE_INDEXES_PER_SHEET = 8;
const sheetMatchIndexes = new WeakMap<number[], SheetMatchIndex>();

function sheetMatchIndex(segs: number[], tol: number): SheetMatchIndex & { grid: EndpointGrid } {
  let cached = sheetMatchIndexes.get(segs);
  if (!cached) {
    const n = segs.length >> 2;
    const lengths = new Float64Array(n);
    const lenBucket = new Map<number, number[]>();
    for (let i = 0; i < n; i++) {
      const length = segLen(segs, i);
      lengths[i] = length;
      const bucket = Math.round(length);
      const entries = lenBucket.get(bucket);
      if (entries) entries.push(i);
      else lenBucket.set(bucket, [i]);
    }
    cached = { lengths, lenBucket, endpointGrids: new Map(), junctionIndexes: new Map() };
    sheetMatchIndexes.set(segs, cached);
  }
  let grid = cached.endpointGrids.get(tol);
  if (!grid) {
    grid = new EndpointGrid(segs, tol);
    if (cached.endpointGrids.size < MAX_TOLERANCE_INDEXES_PER_SHEET) {
      cached.endpointGrids.set(tol, grid);
    }
  }
  return { ...cached, grid };
}

function sheetJunctions(segs: number[], tol: number): Junction[] {
  const idx = sheetMatchIndex(segs, tol);
  let out = idx.junctionIndexes.get(tol);
  if (!out) {
    out = buildJunctions(segs, tol);
    if (idx.junctionIndexes.size < MAX_TOLERANCE_INDEXES_PER_SHEET) idx.junctionIndexes.set(tol, out);
  }
  return out;
}

/** A symbol's fingerprint, detached from the sheet it was marqueed on:
 * centroid-relative segments plus the diagnostics every consumer reports.
 * Pure data — matchSymbol can run it against any sheet's segments. */
export interface SymbolFingerprint {
  /** Centroid-relative seed segments: [ax, ay, bx, by, len] per entry. */
  rel: number[][];
  /** Total seed linework length, px. */
  totalLen: number;
  /** Seed segment count. */
  segments: number;
  /** The seed instance's own length-weighted centroid, SOURCE-sheet image px
   * — meaningful only on the sheet the fingerprint was built from. */
  center: Point;
  /** Diagonal of the seed's tight bbox, px — the symbol's physical footprint.
   * Half of it is the shadow-suppression radius: two REAL instances can never
   * sit closer without physically overlapping. */
  footprint: number;
  /** Tallest text-layer box centred inside the seed (its own lettering: a "J" in a box), px — placements whose own
   * lettering is this size are not lettering-gated (matchSymbol). Absent when the seed holds no text. */
  labelH?: number;
  /** Per-rel-entry stroke luminance, 0–255, when the caller handed in the
   * sheet's `lum` channel (#260). Only consulted when a luminance tolerance is
   * STATED — see MatchOptions.lumTol. */
  lum?: number[];
  /** Seed segments that fell below MIN_SEG_LEN when the fingerprint was scaled
   * down to a target sheet — detail that cannot survive the trip and is
   * excluded from the score rather than depressing it. Present only on a
   * scaled fingerprint, and only when something was actually dropped: the
   * caller discloses it, because "matched 100% of what was left" is a
   * different claim from "matched 100% of the symbol". */
  subPixelDropped?: number;
  /** Phase 4 of docs/SYMBOL-SWEEP-AFFINE-GOAL.md — segments excluded from
   * `rel`/`totalLen` because `fingerprintSymbol` judged them an exploded-text
   * cluster (a tag or label drawn inside the seed rect, not the symbol
   * itself) rather than real symbol linework. Present only when
   * `dropGlyphClusters` was passed AND something was actually dropped —
   * same "disclose only what happened" convention as `subPixelDropped`. */
  droppedGlyphSegments?: number;
  /** The box caught other linework (a grid line, a wall, a label) and the symbol was cropped: present only when at
   * least CROPPED_SHARE of the marquee's ink (by length) was left out of the fingerprint. */
  cropped?: { segments: number; share: number };
  /** The seed marquee's OWN length-weighted centroid computed from EVERY
   * segment inside the rect, before any `dropGlyphClusters` filtering —
   * always present, and identical to `center` when nothing was dropped.
   * `center` (used for matching internals: `rel`'s own origin,
   * `excludeCenter` self-suppression) is deliberately filtered, because a
   * dropped cluster should not skew the shape used for correspondence
   * matching. But a filtered center is the wrong anchor for "where does
   * this instance sit for label lookup" — found 2026-09-11 (see
   * docs/SYMBOL-SWEEP-AFFINE-GOAL.md Findings): on a real symbol,
   * `glyphClusterMask` dropped part of the symbol's own genuine geometry
   * (not incidental text), shifting `center` ~4px and attaching the seed
   * to a NEIGHBORING symbol's drawn tag instead of its own. Callers doing
   * nearby-label lookup for the seed itself should use `rawCenter`, not
   * `center`. */
  rawCenter: Point;
}

export interface SymbolMatchResult {
  matches: SweepMatch[];
  withheld: SweepWithheld[];
  /** Classified rigid evidence captured from this same candidate/scoring
   * pass. Present only when affine matching was enabled. It is deliberately
   * not a second `matchSymbol` result: candidates/work accounting still
   * belongs to the one complete search reported by this object. */
  rigid_baseline?: RigidSymbolBaseline;
  candidates: { considered: number; dropped: number };
  /** True when every proposed placement was scored — the count is a total.
   * False means the ceiling bit: the count is a FLOOR, not a total (#261). */
  complete: boolean;
  /** Present ONLY when a stated ratio ≠ 1 was applied (#186), so a same-scale
   * result is the same object it always was. What the ratio cost, so the
   * caller can disclose it: the searched-for symbol's size on the target
   * sheet, how many seed segments went sub-pixel getting there, and the
   * tolerance the endpoints were actually tested at. */
  scaled?: { ratio: number; segments: number; sub_pixel_dropped: number; footprint_px: number; tol_px: number };
  /** Placements a counter-example rejected (#259) — named, with the negative
   * that did it and what it saw, so an exclusion can be revised without
   * re-running the sweep. Empty when no counter-example was given. */
  rejected: SweepRejected[];
  /** What each counter-example was read as, in `exclude` order (#259) — the
   * mechanic inferred from the rect's own contents. null means the rect held
   * nothing usable, which is a report, not a silence. */
  negatives?: Array<{ mode: "shape" | "crossing"; segments: number; center: Point } | null>;
  /** Present ONLY when a luminance tolerance was stated and the sheet supplied
   * the channel (#260). What the gate was and what it cost: the seed's own
   * luminance band, and how many placements it pulled under the commit bar —
   * a stated gate that removes 152 matches has to say so. */
  lum_gate?: { tol: number; seed_lum: number[]; rejected: number; at: Point[] };
}

export interface MatchOptions extends SweepOptions {
  /** Suppress placements within half a footprint of this point — the seed's
   * own location when matching the sheet it was marqueed on. Omit when the
   * fingerprint came from a DIFFERENT sheet: there is no seed here to shadow. */
  excludeCenter?: Point;
  /** Stated seed→target size ratio: seed-sheet image px per target-sheet image
   * px, i.e. `upp_seed / upp_target` (#186). Default 1 — the same-scale case,
   * bit-for-bit the pre-#186 search. A symbol marqueed on a 1-1/2" = 1'-0"
   * detail and swept across a 1/8" plan passes ~1/12. NEVER searched: the
   * caller states it from two committed scales or doesn't sweep across them. */
  scale?: number;
  /** Richer-variant bar (default SWEEP_EXTRA_MAX): a high-recall placement
   * whose footprint carries more than this fraction of unmatched extra
   * linework demotes to withheld with the variant reason. */
  extraMax?: number;
  /** Optional exact search windows for callers whose result can only use
   * placements near known points (schedule-row evaluation is one such
   * caller: a counted marker must claim that row's own drawn tag).
   *
   * This is a work bound, not a scoring heuristic. Candidate centroids
   * outside every window are omitted before scoring; candidates inside are
   * generated and scored identically to an unrestricted sweep. Normal
   * interactive symbol_sweep calls leave this unset and retain the complete
   * whole-sheet search. */
  candidateRegions?: Array<{ center: Point; radius: number }>;
  /** Optional work bound for AFFINE recovery only. Rigid candidates still
   * search the full `candidateRegions` scope (the whole sheet when that is
   * unset); continuous-rotation/stretch proposals and refinement run only
   * near these known identity anchors. `sweep_schedule_row` uses the row's
   * exact plan-tag occurrences because affine geometry outside them cannot
   * affect installed quantity. Interactive symbol_sweep leaves this unset. */
  affineCandidateRegions?: Array<{ center: Point; radius: number }>;
}

/** A fingerprint resized by a stated ratio, for matching against a sheet drawn
 * at a different scale (#186). Pure and separately testable.
 *
 * Sub-pixel casualties are real and are dropped, not carried: a seed segment
 * that scales below MIN_SEG_LEN cannot be matched at any honest tolerance, so
 * leaving it in `totalLen` would permanently depress every score on that sheet
 * and push real instances under the commit bar. `totalLen` is recomputed over
 * the survivors and the count of the fallen rides `subPixelDropped` — the
 * score stays a truthful fraction of what was actually searched for, and the
 * caller can say so. */
export function scaleFingerprint(fp: SymbolFingerprint, k: number): SymbolFingerprint {
  if (!Number.isFinite(k) || !(k > 0)) {
    throw new Error(`Size ratio must be a positive, finite number (seed-sheet px per target-sheet px) — got ${k}.`);
  }
  if (k === 1) return fp;
  if (k < SWEEP_MIN_SCALE || k > SWEEP_MAX_SCALE) {
    throw new Error(`Size ratio ${k.toFixed(4)} is outside the sane band (${SWEEP_MIN_SCALE} – ${SWEEP_MAX_SCALE}) — that is a larger disagreement than any real sheet pair, so the likelier cause is a wrong scale on one of the two sheets. Check set_scale on both before sweeping across them.`);
  }
  const rel: number[][] = [];
  const lum: number[] = [];
  let totalLen = 0;
  let subPixelDropped = 0;
  for (let i = 0; i < fp.rel.length; i++) {
    const r = fp.rel[i];
    const len = r[4] * k;
    if (len < MIN_SEG_LEN) { subPixelDropped++; continue; }
    rel.push([r[0] * k, r[1] * k, r[2] * k, r[3] * k, len]);
    if (fp.lum) lum.push(fp.lum[i]);
    totalLen += len;
  }
  if (!rel.length) {
    throw new Error(`At a ${k.toFixed(4)} size ratio every segment of this symbol falls below ${MIN_SEG_LEN} px on the target sheet — there is no linework left to match. Marquee an instance drawn on the target sheet itself.`);
  }
  return {
    rel,
    totalLen,
    segments: rel.length,
    center: fp.center,
    rawCenter: fp.rawCenter,
    footprint: fp.footprint * k,
    ...(fp.labelH ? { labelH: fp.labelH * k } : {}),
    ...(fp.lum ? { lum } : {}),
    ...(subPixelDropped ? { subPixelDropped } : {}),
  };
}

/** Step 1 alone: the segments fully inside the seed rect, expressed relative
 * to their length-weighted centroid. Throws the same instructive refusals
 * sweepSymbols always has (empty marquee, region-sized marquee).
 *
 * `dropGlyphClusters` (Phase 4 of docs/SYMBOL-SWEEP-AFFINE-GOAL.md, default
 * off — a caller opts in explicitly, same convention as every other affine
 * knob): a marquee that catches a nearby tag or label along with the symbol
 * gets that label's exploded-text strokes excluded from `rel`/`totalLen`
 * before anything else is computed from them, so a DIFFERENT instance
 * without that exact label text is never penalized for lacking ink that was
 * never really "the symbol" to begin with. Baked in at construction time
 * (not a `matchSymbol` option) because a fingerprint is built once and
 * reused across many sweeps — there is no later point where re-deciding
 * this would make sense. */
export function fingerprintSymbol(
  segs: number[], seedRect: [Point, Point], lum?: Uint8Array,
  opts?: { dropGlyphClusters?: boolean; textBoxes?: [number, number, number, number][]; meta?: ArrayLike<number> },
): SymbolFingerprint {
  const rx0 = Math.min(seedRect[0][0], seedRect[1][0]), rx1 = Math.max(seedRect[0][0], seedRect[1][0]);
  const ry0 = Math.min(seedRect[0][1], seedRect[1][1]), ry1 = Math.max(seedRect[0][1], seedRect[1][1]);

  const inside = (x: number, y: number): boolean => x >= rx0 && x <= rx1 && y >= ry0 && y <= ry1;
  const seedIdx: number[] = [];
  // A fully-contained segment necessarily has an endpoint in one of the
  // rectangle's endpoint-index cells. Query that immutable sheet index
  // instead of rescanning 100k+ segments for every pad/anchor attempt in a
  // schedule-row evaluation. Sort to retain the original segment-order
  // fingerprint exactly.
  const candidates = [...sheetMatchIndex(segs, SWEEP_TOL_PX).grid.nearRect(rx0, ry0, rx1, ry1)].sort((a, b) => a - b);
  for (const i of candidates) {
    if (inside(segs[i * 4], segs[i * 4 + 1]) && inside(segs[i * 4 + 2], segs[i * 4 + 3]) && segLen(segs, i) >= MIN_SEG_LEN) {
      seedIdx.push(i);
    }
  }
  if (!seedIdx.length) {
    throw new Error("No vector segments sit fully inside the seed rect — marquee tightly around one whole symbol instance (segments crossing the rect edge don't count as the symbol).");
  }
  if (seedIdx.length > MAX_SEED_SEGS) {
    throw new Error(`The seed rect holds ${seedIdx.length} segments — that is a region, not one symbol instance. Marquee a single symbol.`);
  }

  // Glyph-cluster exclusion runs against the WHOLE marqueed instance's own
  // raw bbox diagonal (computed here, before any filtering) — using a
  // POST-filter footprint as the "is this small relative to the symbol"
  // reference would be circular.
  let keepIdx = seedIdx;
  let droppedGlyphSegments = 0;
  // `rawDiag` stays keyed to the ORIGINAL unfiltered `seedIdx`, never any
  // filtered subset — the anti-circularity reasoning below holds
  // regardless of how many segments either filter has already excluded,
  // and both the text-box and geometric-cluster heuristics share this
  // SAME reference so a box/cluster is judged against the whole symbol,
  // not against what the other filter already removed.
  let rbx0 = Infinity, rby0 = Infinity, rbx1 = -Infinity, rby1 = -Infinity;
  for (const i of seedIdx) {
    rbx0 = Math.min(rbx0, segs[i * 4], segs[i * 4 + 2]); rby0 = Math.min(rby0, segs[i * 4 + 1], segs[i * 4 + 3]);
    rbx1 = Math.max(rbx1, segs[i * 4], segs[i * 4 + 2]); rby1 = Math.max(rby1, segs[i * 4 + 1], segs[i * 4 + 3]);
  }
  const rawDiag = Math.hypot(rbx1 - rbx0, rby1 - rby0);
  // Phase E of docs/SYMBOL-SWEEP-CLEAN-CORPUS-GOAL.md — text-layer exclusion
  // runs FIRST and unconditionally whenever `textBoxes` is given, entirely
  // independent of `dropGlyphClusters`: an authoritative fact from the
  // PDF's own text layer needs no geometric heuristic to trust it. Segments
  // it explains are removed from consideration before the (optional,
  // riskier) geometric heuristic below ever re-litigates them.
  if (opts?.textBoxes?.length) {
    const pts = keepIdx.map((i) => [segs[i * 4], segs[i * 4 + 1], segs[i * 4 + 2], segs[i * 4 + 3]] as const);
    const tmask = textBoxMask(pts, opts.textBoxes, SWEEP_TOL_PX, rawDiag);
    const kept = keepIdx.filter((_, k) => !tmask[k]);
    // Same never-empty safety net as the geometric heuristic below.
    if (kept.length) {
      droppedGlyphSegments += keepIdx.length - kept.length;
      keepIdx = kept;
    }
  }
  // LINES THAT RUN ON PAST THE MARQUEE (2026-10-22 corpus benchmark): a ceiling grid through a 2x2 fixture, the duct
  // wall a sidewall grille sits on, the pipe through a floor drain — a seed stroke that continues straight on (the
  // same line, joined end to end) beyond the marquee is a piece of a longer line drawn across the symbol, not the
  // symbol. Instances elsewhere carry that line at another place or not at all, so the RCP fixture seed's grid stubs
  // left 48 of 61 fixtures at 82% "missing" them. Dropped when the symbol keeps 3+ strokes and most of its ink.
  {
    const grid = sheetMatchIndex(segs, SWEEP_TOL_PX).grid;
    const pad = 0.75;
    const outside = (x: number, y: number): boolean => x < rx0 - pad || x > rx1 + pad || y < ry0 - pad || y > ry1 + pad;
    const scratchRun: number[] = [];
    const runsOn = (i0: number): boolean => {
      const L0 = segLen(segs, i0);
      if (L0 < 1) return false;
      const ux = (segs[i0 * 4 + 2] - segs[i0 * 4]) / L0, uy = (segs[i0 * 4 + 3] - segs[i0 * 4 + 1]) / L0;
      const ox = segs[i0 * 4], oy = segs[i0 * 4 + 1];
      const onLine = (x: number, y: number): boolean => Math.abs((x - ox) * uy - (y - oy) * ux) <= RUN_ON_OFFSET;
      const seen = new Set<number>([i0]);
      const queue = [i0];
      while (queue.length && seen.size < 64) {
        const i = queue.pop()!;
        for (let e = 0; e < 2; e++) {
          const px = segs[i * 4 + 2 * e], py = segs[i * 4 + 2 * e + 1];
          for (const j of grid.near(px, py, scratchRun)) {
            if (seen.has(j)) continue;
            const Lj = segLen(segs, j);
            if (Lj < 0.5) continue;
            const jx = (segs[j * 4 + 2] - segs[j * 4]) / Lj, jy = (segs[j * 4 + 3] - segs[j * 4 + 1]) / Lj;
            if (Math.abs(jx * ux + jy * uy) < RUN_ON_COS) continue;
            const ax = segs[j * 4], ay = segs[j * 4 + 1], bx = segs[j * 4 + 2], by = segs[j * 4 + 3];
            const touches = Math.hypot(ax - px, ay - py) <= RUN_ON_OFFSET || Math.hypot(bx - px, by - py) <= RUN_ON_OFFSET;
            if (!touches || !onLine(ax, ay) || !onLine(bx, by)) continue;
            if (outside(ax, ay) || outside(bx, by)) return true;
            seen.add(j); queue.push(j);
          }
        }
      }
      return false;
    };
    let total = 0, kept = 0;
    const keep2: number[] = [];
    for (const i of keepIdx) {
      const L = segLen(segs, i); total += L;
      if (!runsOn(i)) { keep2.push(i); kept += L; }
    }
    if (keep2.length >= 3 && keep2.length < keepIdx.length && kept >= RUN_ON_KEEP * total) {
      droppedGlyphSegments += keepIdx.length - keep2.length;
      keepIdx = keep2;
    }
  }
  // SCREENED BACKGROUND (2026-10-22, Reid Hall E1.0): a marquee on a stippled area holds the stipple too — 36 gray
  // specks against the receptacle's 12 black strokes — and a fingerprint carrying them matched the real receptacles
  // only under a 0.64x stretch. A pen made of specks, lighter than a pen of real strokes in the same seed, is the
  // background, not the symbol. Without a luminance channel nothing changes.
  if (lum && lum.length && keepIdx.length) {
    const kept = dropBackgroundPens(dropScreenPens(keepIdx, segs, lum), segs, lum, opts?.meta);
    if (kept.length && kept.length < keepIdx.length) {
      droppedGlyphSegments += keepIdx.length - kept.length;
      keepIdx = kept;
    }
  }
  if (opts?.dropGlyphClusters) {
    const pts = keepIdx.map((i) => [segs[i * 4], segs[i * 4 + 1], segs[i * 4 + 2], segs[i * 4 + 3]] as const);
    const mask = glyphClusterMask(pts, SWEEP_TOL_PX, rawDiag);
    const kept = keepIdx.filter((_, k) => !mask[k]);
    // Never leave zero segments to fingerprint (a marquee that is ENTIRELY
    // a label, not a symbol, is a marquee mistake — not this filter's call
    // to make into a thrown error) — fall back to the unfiltered set.
    if (kept.length) {
      droppedGlyphSegments += keepIdx.length - kept.length;
      keepIdx = kept;
    }
  }

  let totalLen = 0, cxw = 0, cyw = 0;
  for (const i of keepIdx) {
    const L = segLen(segs, i);
    totalLen += L;
    cxw += ((segs[i * 4] + segs[i * 4 + 2]) / 2) * L;
    cyw += ((segs[i * 4 + 1] + segs[i * 4 + 3]) / 2) * L;
  }
  const seedCx = cxw / totalLen, seedCy = cyw / totalLen;
  // rawCenter: the SAME length-weighted centroid, but over the full,
  // UNFILTERED seedIdx — see SymbolFingerprint.rawCenter's own doc comment
  // for why this must stay independent of keepIdx. Recomputed from scratch
  // (not reused from the keepIdx loop above) rather than skipped when
  // keepIdx === seedIdx, so this is one code path either way, not two.
  let rawTotalLen = 0, rawCxw = 0, rawCyw = 0;
  for (const i of seedIdx) {
    const L = segLen(segs, i);
    rawTotalLen += L;
    rawCxw += ((segs[i * 4] + segs[i * 4 + 2]) / 2) * L;
    rawCyw += ((segs[i * 4 + 1] + segs[i * 4 + 3]) / 2) * L;
  }
  const rawCenter: Point = [rawCxw / rawTotalLen, rawCyw / rawTotalLen];
  // centroid-relative seed segments: [ax, ay, bx, by, len] per entry
  const rel = keepIdx.map((i) => [
    segs[i * 4] - seedCx, segs[i * 4 + 1] - seedCy,
    segs[i * 4 + 2] - seedCx, segs[i * 4 + 3] - seedCy,
    segLen(segs, i),
  ]);
  // the symbol's own footprint (tight bbox over the KEPT seed segments,
  // i.e. the symbol itself once a glyph cluster is excluded) — the
  // shadow-suppression radius in matchSymbol is half its diagonal
  let sbx0 = Infinity, sby0 = Infinity, sbx1 = -Infinity, sby1 = -Infinity;
  for (const i of keepIdx) {
    sbx0 = Math.min(sbx0, segs[i * 4], segs[i * 4 + 2]); sby0 = Math.min(sby0, segs[i * 4 + 1], segs[i * 4 + 3]);
    sbx1 = Math.max(sbx1, segs[i * 4], segs[i * 4 + 2]); sby1 = Math.max(sby1, segs[i * 4 + 1], segs[i * 4 + 3]);
  }
  let labelH = 0;
  for (const b of opts?.textBoxes || []) {
    const cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2;
    if (inside(cx, cy)) labelH = Math.max(labelH, b[3] - b[1]);
  }
  return {
    rel,
    totalLen,
    segments: keepIdx.length,
    center: [seedCx, seedCy],
    rawCenter,
    footprint: Math.hypot(sbx1 - sbx0, sby1 - sby0),
    ...(labelH ? { labelH } : {}),
    ...(lum && lum.length ? { lum: keepIdx.map((i) => lum[i] ?? 0) } : {}),
    ...(droppedGlyphSegments ? { droppedGlyphSegments } : {}),
    ...(rawTotalLen > 0 && (rawTotalLen - totalLen) / rawTotalLen >= CROPPED_SHARE
      ? { cropped: { segments: seedIdx.length - keepIdx.length, share: Math.round(((rawTotalLen - totalLen) / rawTotalLen) * 100) / 100 } } : {}),
  };
}

// ── counter-examples ────────────────────────────────────────────────────────
// #259, reported by @FrankAtGHub, from counting a wall-mounted data outlet on
// an electrical set: the flush-floor variant of the same device is the SAME
// TRIANGLE inside a square, so it contains the wall symbol by drafting
// convention and matches on every sheet drawn that way. Asking drafting
// offices to stop reusing generic shapes is not a remedy — the matcher has to
// absorb the ambiguity.
//
// A negative is one more marquee: drag a box around the thing you do not mean.
// The caller never chooses a mechanism; the rect's own contents decide which
// of the two applies, because both are the same gesture to the person doing
// it.
//
//   SHAPE — the negative holds extra linework the positive does not (the
//   square around the flush outlet, the letter inside a keynote triangle).
//   The discriminator is local, so it fingerprints exactly like a positive.
//
//   CROSSING — the negative holds NO extra contained linework; what
//   distinguishes it is a line that passes THROUGH it. This mode exists
//   because `fingerprintSymbol` admits only segments FULLY INSIDE the rect,
//   which structurally excludes background structure — background structure
//   is long by nature. Frank's measured case: a 2×4 ceiling fixture on a 2 ft
//   grid, where two empty tiles reproduce the fixture's outline exactly. The
//   empty tile still has the grid line running through its middle at 337 px;
//   the real fixture, drawn over the grid, BREAKS it. A clean presence/absence
//   discriminator that no contained fingerprint can express.
//
// Both are expressed in the POSITIVE's canonical frame, so a rejection applies
// under every rotation and mirror the sweep searches.

/** Evidence bar: a placement is rejected when this fraction of the negative's
 * discriminating linework (by length) is present at it. Half is the honest
 * reading of "the negative explains this placement at least as well" — a
 * lookalike carries the whole feature or none of it, and demanding all of it
 * would let one clipped segment reinstate a phantom. */
export const EXCLUDE_EVIDENCE_BAR = 0.5;

/** A negative resized for a target sheet drawn at another scale (#186's rule
 * applied to #259's counter-examples): sub-pixel casualties are dropped rather
 * than carried, so the evidence fraction stays a truthful fraction of what was
 * actually searched for. */
export function scaleNegative(neg: SymbolNegative, k: number): SymbolNegative {
  if (k === 1) return neg;
  const rel: number[][] = [];
  for (const r of neg.rel) {
    const len = r[4] * k;
    if (len < MIN_SEG_LEN) continue;
    rel.push([r[0] * k, r[1] * k, r[2] * k, r[3] * k, len]);
  }
  return { mode: neg.mode, rel, totalLen: rel.reduce((t, r) => t + r[4], 0), center: neg.center };
}

export interface SymbolNegative {
  mode: "shape" | "crossing";
  /** Discriminating segments in the POSITIVE's canonical frame:
   * [ax, ay, bx, by, len] — contained extras (shape) or rect-clipped
   * crossings (crossing). */
  rel: number[][];
  totalLen: number;
  /** The negative instance's own centroid on the seed sheet — reported so a
   * caller can show what it read. */
  center: Point;
}

/** Cell index over segment BODIES — the endpoint hash cannot answer "is a
 * long line running through here", because a 337 px grid line's endpoints are
 * nowhere near the symbol it crosses. Built lazily, and only when a crossing
 * negative is in play. */
export class BodyGrid {
  private cells = new Map<number, number[]>();
  private neighborhoods = new NeighborhoodCache();
  private segs: number[];
  private cell: number;
  private seen: Uint32Array;
  private epoch = 0;
  constructor(segs: number[], cell: number) {
    this.segs = segs;
    this.cell = cell;
    const n = segs.length >> 2;
    this.seen = new Uint32Array(n);
    for (let i = 0; i < n; i++) {
      const ax = segs[i * 4], ay = segs[i * 4 + 1], bx = segs[i * 4 + 2], by = segs[i * 4 + 3];
      const steps = Math.max(1, Math.ceil(Math.hypot(bx - ax, by - ay) / cell));
      let last = -1;
      for (let k = 0; k <= steps; k++) {
        const t = k / steps;
        const key = this.key(Math.floor((ax + (bx - ax) * t) / cell), Math.floor((ay + (by - ay) * t) / cell));
        if (key === last) continue;
        last = key;
        const a = this.cells.get(key);
        if (a) { if (a[a.length - 1] !== i) a.push(i); } else this.cells.set(key, [i]);
      }
    }
  }
  private key(cx: number, cy: number): number { return cx * 73856093 ^ cy * 19349663; }
  /** Segment indices whose body passes through the cell holding (x, y) or any neighbour. */
  near(x: number, y: number, out: number[] = []): number[] {
    out.length = 0;
    const cx = Math.floor(x / this.cell), cy = Math.floor(y / this.cell);
    const cached = this.neighborhoods.get(cx, cy);
    if (cached) { for (const i of cached) out.push(i); return out; }
    this.epoch = (this.epoch + 1) >>> 0;
    if (!this.epoch) { this.seen.fill(0); this.epoch = 1; }
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
      const a = this.cells.get(this.key(cx + dx, cy + dy));
      if (a) for (const i of a) if (this.seen[i] !== this.epoch) {
        this.seen[i] = this.epoch;
        out.push(i);
      }
    }
    this.neighborhoods.put(cx, cy, out);
    return out;
  }
  private viewScratch: number[] = [];
  /** near()'s answer without the copy into a caller's array — the cached neighborhood itself, READ-ONLY and valid only
   * until the next query of this grid (scoreAt's per-sample loop). */
  view(x: number, y: number): readonly number[] {
    const cached = this.neighborhoods.get(Math.floor(x / this.cell), Math.floor(y / this.cell));
    return cached ?? this.near(x, y, this.viewScratch);
  }
}

/** distToSeg(...) > tol, decided on squared distances, falling back to distToSeg itself within rounding of the
 * boundary — the same verdict as the plain comparison, without its square root in the common case. */
function fartherThan(px: number, py: number, ax: number, ay: number, bx: number, by: number, tol: number, tol2: number): boolean {
  const dx = bx - ax, dy = by - ay;
  const L2 = dx * dx + dy * dy;
  const t = L2 ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / L2)) : 0;
  const ex = px - (ax + t * dx), ey = py - (ay + t * dy);
  const d2 = ex * ex + ey * ey;
  if (d2 > tol2 * (1 + 1e-9)) return true;
  if (d2 < tol2 * (1 - 1e-9)) return false;
  return Math.hypot(ex, ey) > tol;
}

/** Direction bins of an InkMask: 32 over 180°, one bit each. */
const INK_BINS = 32;
const INK_BIN_W = Math.PI / INK_BINS;
/** An InkMask keeps at most this many cells; a larger sheet coarsens its cell instead (still a bound, only looser). */
const INK_MAX_CELLS = 1 << 23;

/** A conservative raster of "could a stroke be matched here?" for scoreAt's fixed tolerance.
 *
 * `dir[cell]` has bit b set when some sheet segment of non-zero length, with direction in bin b, passes within `tol` of
 * SOME point of that cell; `end[cell]` is 1 when some segment endpoint lies within `tol` of some point of it. Both are
 * supersets — rasterised from boxes that contain every point within `tol` of the ink — so a clear bit PROVES no segment
 * can answer there: a body sample is covered only by a segment within `tol` and inside the six-degree direction gate,
 * an endpoint correspondence only by endpoints within `tol` of both ends. scoreAt reads it to skip samples nothing can
 * cover and to bound a placement's best possible score before scoring it; neither ever changes a score it returns at or
 * above its floor. Built once per sheet geometry and tolerance (WeakMap, like sheetMatchIndex). */
export class InkMask {
  readonly dir: Uint32Array;
  readonly end: Uint8Array;
  readonly ox: number;
  readonly oy: number;
  readonly cell: number;
  readonly w: number;
  readonly h: number;
  constructor(segs: number[], lengths: Float64Array, tol: number) {
    const n = segs.length >> 2;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (let i = 0; i < 4 * n; i += 2) {
      const x = segs[i], y = segs[i + 1];
      if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
    }
    if (!n) { x0 = y0 = 0; x1 = y1 = 1; }
    const pad = tol + 1;
    this.ox = x0 - pad; this.oy = y0 - pad;
    const spanX = x1 - x0 + 2 * pad, spanY = y1 - y0 + 2 * pad;
    let cell = Math.max(tol, 1);
    while (Math.ceil(spanX / cell) * Math.ceil(spanY / cell) > INK_MAX_CELLS) cell *= 2;
    this.cell = cell;
    this.w = Math.ceil(spanX / cell) + 1; this.h = Math.ceil(spanY / cell) + 1;
    this.dir = new Uint32Array(this.w * this.h);
    this.end = new Uint8Array(this.w * this.h);
    const eps = 1e-6 * Math.max(1, tol);
    const r = tol + eps;
    for (let i = 0; i < n; i++) {
      const ax = segs[i * 4], ay = segs[i * 4 + 1], bx = segs[i * 4 + 2], by = segs[i * 4 + 3];
      this.markEnd(ax, ay, r); this.markEnd(bx, by, r);
      if (!lengths[i]) continue;
      const dx = bx - ax, dy = by - ay;
      let th = Math.atan2(dy, dx);
      if (th < 0) th += Math.PI;
      if (th >= Math.PI) th -= Math.PI;
      const bit = (1 << Math.min(INK_BINS - 1, Math.floor(th / INK_BIN_W))) >>> 0;
      // walk the major axis a cell column (row) at a time: every point within r of the segment lies in the column's
      // span widened by r, at a minor coordinate within r of the segment's own minor range over that widened span
      const steep = Math.abs(dy) > Math.abs(dx);
      const pa = steep ? ay : ax, qa = steep ? ax : ay, dp = steep ? dy : dx, dq = steep ? dx : dy;
      const po = steep ? this.oy : this.ox, qo = steep ? this.ox : this.oy;
      const c0 = Math.floor((Math.min(pa, pa + dp) - r - po) / cell), c1 = Math.floor((Math.max(pa, pa + dp) + r - po) / cell);
      for (let c = c0; c <= c1; c++) {
        const lo = po + c * cell - r, hi = po + (c + 1) * cell + r;
        let u0 = (lo - pa) / dp, u1 = (hi - pa) / dp;
        if (u0 > u1) { const t = u0; u0 = u1; u1 = t; }
        if (u0 < 0) u0 = 0; if (u1 > 1) u1 = 1;
        if (u0 > u1) continue;
        const qA = qa + dq * u0, qB = qa + dq * u1;
        const r0 = Math.floor((Math.min(qA, qB) - r - qo) / cell), r1 = Math.floor((Math.max(qA, qB) + r - qo) / cell);
        for (let q = r0; q <= r1; q++) {
          const idx = steep ? this.at(q, c) : this.at(c, q);
          if (idx >= 0) this.dir[idx] |= bit;
        }
      }
    }
  }
  private at(cx: number, cy: number): number {
    return cx < 0 || cy < 0 || cx >= this.w || cy >= this.h ? -1 : cy * this.w + cx;
  }
  private markEnd(x: number, y: number, r: number): void {
    const cx0 = Math.floor((x - r - this.ox) / this.cell), cx1 = Math.floor((x + r - this.ox) / this.cell);
    const cy0 = Math.floor((y - r - this.oy) / this.cell), cy1 = Math.floor((y + r - this.oy) / this.cell);
    for (let cy = cy0; cy <= cy1; cy++) for (let cx = cx0; cx <= cx1; cx++) {
      const idx = this.at(cx, cy);
      if (idx >= 0) this.end[idx] = 1;
    }
  }
  /** Direction bits of the ink that could lie within tol of (x, y); 0 off the raster. */
  dirAt(x: number, y: number): number {
    const idx = this.at(Math.floor((x - this.ox) / this.cell), Math.floor((y - this.oy) / this.cell));
    return idx < 0 ? 0 : this.dir[idx];
  }
  /** Could some segment endpoint lie within tol of (x, y)? */
  endAt(x: number, y: number): boolean {
    const idx = this.at(Math.floor((x - this.ox) / this.cell), Math.floor((y - this.oy) / this.cell));
    return idx >= 0 && this.end[idx] === 1;
  }
  /** The direction bins a stroke along (dx, dy) could be covered from: the six-degree gate, widened half a degree. */
  static gateBits(dx: number, dy: number): number {
    if (!dx && !dy) return 0;
    let th = Math.atan2(dy, dx);
    if (th < 0) th += Math.PI;
    const half = Math.PI / 30 + Math.PI / 360;
    const b0 = Math.floor((th - half) / INK_BIN_W), b1 = Math.floor((th + half) / INK_BIN_W);
    let bits = 0;
    for (let b = b0; b <= b1; b++) bits |= 1 << (((b % INK_BINS) + INK_BINS) % INK_BINS);
    return bits >>> 0;
  }
}

const inkMasks = new WeakMap<number[], Map<number, InkMask>>();
function sheetInkMask(segs: number[], lengths: Float64Array, tol: number): InkMask {
  let byTol = inkMasks.get(segs);
  if (!byTol) { byTol = new Map(); inkMasks.set(segs, byTol); }
  let mask = byTol.get(tol);
  if (!mask) {
    mask = new InkMask(segs, lengths, tol);
    if (byTol.size >= 2) byTol.clear();
    byTol.set(tol, mask);
  }
  return mask;
}

/** Clip a segment to a rect (Liang–Barsky), or null when it misses. */
function clipToRect(ax: number, ay: number, bx: number, by: number, x0: number, y0: number, x1: number, y1: number): [number, number, number, number] | null {
  let t0 = 0, t1 = 1;
  const dx = bx - ax, dy = by - ay;
  const p = [-dx, dx, -dy, dy];
  const q = [ax - x0, x1 - ax, ay - y0, y1 - ay];
  for (let k = 0; k < 4; k++) {
    if (p[k] === 0) { if (q[k] < 0) return null; continue; }
    const r = q[k] / p[k];
    if (p[k] < 0) { if (r > t1) return null; if (r > t0) t0 = r; }
    else { if (r < t0) return null; if (r < t1) t1 = r; }
  }
  return [ax + t0 * dx, ay + t0 * dy, ax + t1 * dx, ay + t1 * dy];
}

/** Distance from (px,py) to the segment (ax,ay)-(bx,by). */
function distToSeg(px: number, py: number, ax: number, ay: number, bx: number, by: number): number {
  const dx = bx - ax, dy = by - ay;
  const L2 = dx * dx + dy * dy;
  const t = L2 ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / L2)) : 0;
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

/**
 * Read one counter-example rect into a negative, in the positive's frame.
 *
 * Alignment first: the negative is an instance of the positive PLUS whatever
 * makes it not one, so the positive is located inside the rect (best scoring
 * placement whose centroid lands there) and everything is expressed relative
 * to THAT placement. Without this step a negative marqueed at a different
 * rotation, or a few px off-centre, would describe geometry that never lines
 * up with a candidate.
 *
 * Returns null when the rect holds no recognisable instance of the positive
 * (nothing to subtract from — the caller refuses rather than guessing) or when
 * it holds no discriminating geometry at all (a negative identical to the
 * positive would reject every real match).
 */
export function buildNegative(fp: SymbolFingerprint, segs: number[], rect: [Point, Point], opts: MatchOptions = {}): SymbolNegative | null {
  const tol = opts.tolPx ?? SWEEP_TOL_PX;
  const rx0 = Math.min(rect[0][0], rect[1][0]), rx1 = Math.max(rect[0][0], rect[1][0]);
  const ry0 = Math.min(rect[0][1], rect[1][1]), ry1 = Math.max(rect[0][1], rect[1][1]);
  const pad = fp.footprint + 4 * tol;
  // work against the rect's neighbourhood only: alignment is a local question
  const localIdx: number[] = [];
  const local: number[] = [];
  const n = segs.length >> 2;
  for (let i = 0; i < n; i++) {
    const ax = segs[i * 4], ay = segs[i * 4 + 1], bx = segs[i * 4 + 2], by = segs[i * 4 + 3];
    if (Math.max(ax, bx) < rx0 - pad || Math.min(ax, bx) > rx1 + pad) continue;
    if (Math.max(ay, by) < ry0 - pad || Math.min(ay, by) > ry1 + pad) continue;
    localIdx.push(i);
    local.push(ax, ay, bx, by);
  }
  if (!local.length) return null;

  // align: score the positive against the neighbourhood and keep the best
  // placement centred inside the rect
  const aligned = matchSymbol(fp, local, {
    rotations: opts.rotations ?? true,
    mirror: opts.mirror ?? true,
    tolPx: tol,
    scoreHigh: 1.01,          // classify nothing; we only want the scored list
    scoreLow: 0.5,
  });
  const inRect = aligned.withheld.filter((w) => w.at[0] >= rx0 && w.at[0] <= rx1 && w.at[1] >= ry0 && w.at[1] <= ry1);
  if (!inRect.length) return null;
  const best = inRect.reduce((a, b) => (b.score > a.score ? b : a));
  const xf = transformsFor(opts.rotations ?? true, opts.mirror ?? true)
    .find((x) => x.rotation === best.rotation && x.mirrored === best.mirrored);
  if (!xf) return null;
  // canonical frame: undo the negative instance's own placement. The
  // transforms are orthogonal, so the inverse is the transpose.
  const inv: [number, number, number, number] = [xf.m[0], xf.m[2], xf.m[1], xf.m[3]];
  const toCanon = (x: number, y: number): Point => apply(inv, x - best.at[0], y - best.at[1]);

  // which local segments the positive already explains at that placement
  const explained = new Set<number>();
  for (const r of fp.rel) {
    const a = apply(xf.m, r[0], r[1]);
    const b = apply(xf.m, r[2], r[3]);
    const ax = a[0] + best.at[0], ay = a[1] + best.at[1], bx = b[0] + best.at[0], by = b[1] + best.at[1];
    for (let k = 0; k < localIdx.length; k++) {
      const px = local[k * 4], py = local[k * 4 + 1], qx = local[k * 4 + 2], qy = local[k * 4 + 3];
      const hit = (Math.hypot(px - ax, py - ay) <= tol && Math.hypot(qx - bx, qy - by) <= tol)
        || (Math.hypot(qx - ax, qy - ay) <= tol && Math.hypot(px - bx, py - by) <= tol);
      // no break: EVERY local segment the positive explains is explained.
      // Drafting duplicates coincident linework constantly — adjacent ceiling
      // tiles each draw the edge they share — and stopping at the first hit
      // would leave the twin looking like extra evidence, which flips the
      // inferred mode and turns a background line into a "shape" negative.
      if (hit) explained.add(k);
    }
  }

  const inside = (x: number, y: number): boolean => x >= rx0 && x <= rx1 && y >= ry0 && y <= ry1;
  const extras: number[][] = [];
  const crossings: number[][] = [];
  for (let k = 0; k < localIdx.length; k++) {
    if (explained.has(k)) continue;
    const ax = local[k * 4], ay = local[k * 4 + 1], bx = local[k * 4 + 2], by = local[k * 4 + 3];
    const L = Math.hypot(bx - ax, by - ay);
    if (L < MIN_SEG_LEN) continue;
    if (inside(ax, ay) && inside(bx, by)) {
      const a = toCanon(ax, ay), b = toCanon(bx, by);
      extras.push([a[0], a[1], b[0], b[1], L]);
    } else {
      const c = clipToRect(ax, ay, bx, by, rx0, ry0, rx1, ry1);
      // a crossing must genuinely PASS THROUGH: a stub poking into the rect is
      // an alignment artifact, not background structure
      if (c && Math.hypot(c[2] - c[0], c[3] - c[1]) >= 2 * tol && L > fp.footprint) {
        const a = toCanon(c[0], c[1]), b = toCanon(c[2], c[3]);
        crossings.push([a[0], a[1], b[0], b[1], Math.hypot(c[2] - c[0], c[3] - c[1])]);
      }
    }
  }
  // Contained extras win where they exist: they are local evidence, and a
  // symbol that carries its own distinguishing mark should not be judged by
  // what happens to run past it.
  const rel = extras.length ? extras : crossings;
  if (!rel.length) return null;
  return {
    mode: extras.length ? "shape" : "crossing",
    rel,
    totalLen: rel.reduce((t, r) => t + r[4], 0),
    center: [Math.round(best.at[0] * 10) / 10, Math.round(best.at[1] * 10) / 10],
  };
}

/** One physical placement, one entry (#293). A dense symbol proposes the same
 * instance from many anchor pairs at centers spread wider than the merge
 * radius, so clustering keeps the old walking semantics — an entry follows
 * the best-scoring proposal of its neighborhood — but that walk could END
 * with two entries on the same peak: each walker absorbed its own chain, and
 * nothing re-checked the pairwise invariant after a move. Measured on a real
 * plumbing sheet as one floor drain committed twice, 0.2 px apart (0.921 and
 * 0.925), the two markers stacked into what renders as a single ×. The final
 * pass restores the invariant greedily by score — greedy never moves a
 * position, so it cannot re-break what it enforces. Exported for the tests:
 * the failure is a property of proposal ORDER, which drawn-ink fixtures
 * cannot pin down deterministically. */
export function mergeProposals<T extends { at: Point; score: number; xf: number; rotation: number; mirrored: boolean }>(scored: T[], mergeR: number): T[] {
  const kept: T[] = [];
  for (const s of scored) {
    const twinIdx = kept.findIndex((k) => Math.hypot(k.at[0] - s.at[0], k.at[1] - s.at[1]) <= mergeR);
    if (twinIdx < 0) { kept.push({ ...s }); continue; }
    const twin = kept[twinIdx];
    if (s.score > twin.score || (s.score === twin.score && s.xf < twin.xf)) {
      // A whole-object REPLACE, not a field-by-field copy: T is generic, and
      // a caller (Phase 1's `Scored`, for one) can carry extra mutable
      // fields (`transform`, `mAt`, `boundsFailed`) beyond the five named
      // here. Copying only those five would let the LOSING candidate's
      // stale extra fields survive onto the winner's xf — an inconsistent
      // hybrid row that discloses one placement's transform under another's
      // identity. The winner's own full data replaces the slot outright.
      kept[twinIdx] = { ...s };
    }
  }
  const byBest = [...kept].sort((a, b) =>
    b.score - a.score || a.xf - b.xf || a.at[1] - b.at[1] || a.at[0] - b.at[0]);
  const out: T[] = [];
  for (const s of byBest) {
    if (out.some((k) => Math.hypot(k.at[0] - s.at[0], k.at[1] - s.at[1]) <= mergeR)) continue;
    out.push(s);
  }
  return out;
}

/** Equivalent affine readings can move farther than endpoint tolerance.
 * Use the shorter ink dimension, not the diagonal: long thin symbols may
 * genuinely sit close beside each other. */
export function placementMergeRadius(rel: number[][], tol: number, affine: boolean): number {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const r of rel) {
    x0 = Math.min(x0, r[0], r[2]); y0 = Math.min(y0, r[1], r[3]);
    x1 = Math.max(x1, r[0], r[2]); y1 = Math.max(y1, r[1], r[3]);
  }
  const shortSide = rel.length ? Math.min(x1 - x0, y1 - y0) : 0;
  return Math.max(3 * tol, 4, affine ? shortSide / 4 : 0);
}

/** Steps 2–4 against ANY sheet's segments: constellation candidates, scoring,
 * classification. Anchor rarity is judged per TARGET sheet — the same seed
 * prunes differently on sheets with different length histograms, which is the
 * point of rarity-first anchors. */
export function matchSymbol(fp: SymbolFingerprint, segs: number[], opts: MatchOptions = {}): SymbolMatchResult {
  const scale = opts.scale ?? 1;
  // The seed's own drawn jitter is magnified along with the seed, so tolerance
  // follows the ratio UP and never down: the target sheet's jitter is its own
  // and does not shrink because the fingerprint did. max(1, scale) also makes
  // every scale ≤ 1 path — including the whole one-sheet surface — take the
  // identical tolerance it took before #186.
  const tol = (opts.tolPx ?? SWEEP_TOL_PX) * Math.max(1, scale);
  const scoreHigh = opts.scoreHigh ?? SWEEP_SCORE_HIGH;
  const scoreLow = opts.scoreLow ?? SWEEP_SCORE_LOW;
  const maxCandidates = opts.maxCandidates ?? SWEEP_CANDIDATE_CEILING;
  const xforms = transformsFor(opts.rotations ?? true, opts.mirror ?? true);
  // The rigid count, captured before Phase 2 (below) may append continuous-
  // rotation entries — consensus (§4c) deliberately keeps testing only the
  // ORIGINAL rigid symmetry group, not every voted continuous rotation, so
  // its own cost stays exactly what it was before this feature existed.
  const rigidXformCount = xforms.length;
  // opts.affine — off by default; every existing caller and the whole
  // rigid-only sweep is unaffected until a caller opts in. See
  // docs/SYMBOL-SWEEP-AFFINE-GOAL.md for what each piece implements.
  const affineOpts = opts.affine;
  const affineOn = affineOpts?.enabled === true;
  const affineBounds = affineOn
    ? { maxStretch: affineOpts!.maxStretch ?? DEFAULT_AFFINE_BOUNDS.maxStretch, maxShearDeg: affineOpts!.maxShearDeg ?? DEFAULT_AFFINE_BOUNDS.maxShearDeg }
    : DEFAULT_AFFINE_BOUNDS;
  // Phase 4 of docs/SYMBOL-SWEEP-AFFINE-GOAL.md — used to default to
  // following `affine.enabled`. Changed 2026-09-11 (see the goal doc's own
  // Findings) after a controlled full-corpus run measured this heuristic
  // as the LARGER of two confirmed causes behind a real, widespread
  // corpus regression (79% of 667 excess phantom matches across 12 real
  // cases) — it fires on 40% of this corpus's own seeds, and no example
  // in the whole corpus shows it behaving conservatively. Now OFF by
  // default, independent of `affine.enabled`, until the heuristic itself
  // is redesigned; a caller can still explicitly opt in either way.
  const dropGlyphOn = opts.dropGlyphClusters ?? false;
  const n = segs.length >> 2;
  if (scale !== 1 && opts.excludeCenter) {
    throw new Error("excludeCenter is a point on the SEED sheet and means nothing on a target sheet at a different scale — omit it when sweeping across sheets (there is no seed there to shadow).");
  }
  const fpS = scale === 1 ? fp : scaleFingerprint(fp, scale);
  // Only the scaling trip is guarded. A caller who widens tolPx on a same-scale
  // sweep is making a deliberate, long-standing choice about ITS OWN sheet and
  // is not owed a refusal; a symbol that shrank into the tolerance did not
  // choose anything, and its "matches" would be noise.
  if (scale !== 1 && fpS.footprint < MIN_FOOTPRINT_TOLS * tol) {
    throw new Error(`At a ${scale.toFixed(4)} size ratio this symbol is ${fpS.footprint.toFixed(1)} px across on the target sheet — inside the ${tol.toFixed(1)} px matching tolerance, where every placement scores alike and a "match" means nothing. The seed is drawn too large relative to the target for its linework to survive the trip: marquee an instance on the target sheet itself, or count the tag text with sweep_schedule_row.`);
  }
  const { rel, totalLen } = fpS;
  // the seed's separate parts: strokes joined end to end within the tolerance (a fixture's square, its lamp)
  const seedParts = (() => {
    const n = rel.length, parent = Array.from({ length: n }, (_, i) => i);
    const find = (i: number): number => { while (parent[i] !== i) { parent[i] = parent[parent[i]]; i = parent[i]; } return i; };
    const pts = rel.map((r) => [[r[0], r[1]], [r[2], r[3]]]);
    for (let a = 0; a < n; a++) for (let b = a + 1; b < n; b++) {
      if (pts[a].some((p) => pts[b].some((q) => Math.hypot(p[0] - q[0], p[1] - q[1]) <= Math.max(tol, 1)))) parent[find(a)] = find(b);
    }
    const ids = new Map<number, number>(), of = new Int32Array(n);
    for (let i = 0; i < n; i++) { const r = find(i); if (!ids.has(r)) ids.set(r, ids.size); of[i] = ids.get(r)!; }
    return { count: ids.size, of };
  })();

  // ── 2. candidates ──────────────────────────────────────────────────────────
  // Sheet-wide immutable indexes are shared across every schedule-row sweep
  // in this document; see sheetMatchIndex's lifetime and tolerance contract.
  const { lengths, lenBucket, grid } = sheetMatchIndex(segs, tol);
  // SCREEN SPECKS. A short stroke in a pen the seed does not draw with is screen texture (stipple, sand, a gray
  // tone): it never anchors a proposal nor counts as a richer variant's extra ink. Reid Hall E1.0, 2026-10-22: a
  // receptacle's 4 px chords anchored on every stipple mark — 1.75M proposals, the 250k work cap reached, and the
  // classroom's receptacles silently dropped with the rest. Off-pen strokes up to SCREEN_SPECK_FRAC of the symbol
  // (at least SPECK_LEN, at most twice it) qualify; real strokes of any pen still anchor and still count.
  const sheetLum = opts.lum;
  const seedPens = fpS.lum && fpS.lum.length && sheetLum && sheetLum.length ? [...new Set(fpS.lum)] : null;
  const screenSpeck = Math.min(2 * SPECK_LEN, Math.max(SPECK_LEN, SCREEN_SPECK_FRAC * fpS.footprint));
  const isScreenSpeck = (j: number): boolean =>
    !!seedPens && lengths[j] < screenSpeck
    && seedPens.every((l) => Math.abs(((sheetLum as ArrayLike<number>)[j] ?? 0) - l) > PEN_SAME);
  const regions = opts.candidateRegions?.filter((r) =>
    Number.isFinite(r.center[0]) && Number.isFinite(r.center[1]) && Number.isFinite(r.radius) && r.radius >= 0);
  const affineRegionsSpecified = Array.isArray(opts.affineCandidateRegions);
  const affineRegions = opts.affineCandidateRegions?.filter((r) =>
    Number.isFinite(r.center[0]) && Number.isFinite(r.center[1]) && Number.isFinite(r.radius) && r.radius >= 0);
  // If a candidate centroid is inside a requested region, every one of its
  // anchor endpoints must be inside this expanded box. Querying the endpoint
  // index up front avoids walking the sheet-wide length bucket for every
  // anchor while remaining complete for all centroids the caller requested.
  let regionSegments: Set<number> | null = null;
  if (regions?.length) {
    regionSegments = new Set<number>();
    let maxRelRadius = 0;
    for (const r of rel) {
      maxRelRadius = Math.max(maxRelRadius, Math.hypot(r[0], r[1]), Math.hypot(r[2], r[3]));
    }
    for (const region of regions) {
      const reach = region.radius + maxRelRadius + 2 * tol;
      for (const i of grid.nearRect(
        region.center[0] - reach, region.center[1] - reach,
        region.center[0] + reach, region.center[1] + reach,
      )) regionSegments.add(i);
    }
  }
  let focusedLenBucket: Map<number, number[]> | null = null;
  if (regionSegments) {
    focusedLenBucket = new Map<number, number[]>();
    for (const i of regionSegments) {
      const bucket = Math.round(lengths[i]);
      const entries = focusedLenBucket.get(bucket);
      if (entries) entries.push(i);
      else focusedLenBucket.set(bucket, [i]);
    }
  }
  const activeLenBucket = focusedLenBucket ?? lenBucket;
  let affineFocusedLenBucket: Map<number, number[]> | null = affineRegionsSpecified ? new Map() : null;
  if (affineRegions?.length && affineFocusedLenBucket) {
    const affineRegionSegments = new Set<number>();
    let maxRelRadius = 0;
    for (const r of rel) {
      maxRelRadius = Math.max(maxRelRadius, Math.hypot(r[0], r[1]), Math.hypot(r[2], r[3]));
    }
    for (const region of affineRegions) {
      const reach = region.radius + maxRelRadius + 2 * tol;
      for (const i of grid.nearRect(
        region.center[0] - reach, region.center[1] - reach,
        region.center[0] + reach, region.center[1] + reach,
      )) affineRegionSegments.add(i);
    }
    for (const i of affineRegionSegments) {
      const bucket = Math.round(lengths[i]);
      const entries = affineFocusedLenBucket.get(bucket);
      if (entries) entries.push(i);
      else affineFocusedLenBucket.set(bucket, [i]);
    }
  }
  const affineActiveLenBucket = affineFocusedLenBucket ?? activeLenBucket;
  const insideRequestedRegion = (x: number, y: number): boolean =>
    !regions?.length || regions.some((r) => {
      const dx = x - r.center[0], dy = y - r.center[1];
      return dx * dx + dy * dy <= r.radius * r.radius;
    });
  const insideAffineRegion = (x: number, y: number): boolean =>
    !affineRegionsSpecified || !!affineRegions?.some((r) => {
      const dx = x - r.center[0], dy = y - r.center[1];
      return dx * dx + dy * dy <= r.radius * r.radius;
    });
  const bucketBandFrom = (bucket: Map<number, number[]>, L: number): number[] => {
    // every sheet segment with |len − L| ≤ 2·tol (both endpoints off by tol
    // can stretch/shrink the drawn length by up to 2·tol)
    const out: number[] = [];
    for (let b = Math.floor(L - 2 * tol); b <= Math.ceil(L + 2 * tol); b++) {
      const a = bucket.get(b);
      if (a) for (const i of a) {
        if (Math.abs(lengths[i] - L) <= 2 * tol && !isScreenSpeck(i)) out.push(i);
      }
    }
    return out;
  };
  const bucketBand = (L: number): number[] => bucketBandFrom(activeLenBucket, L);
  const affineBucketBand = (L: number): number[] => bucketBandFrom(affineActiveLenBucket, L);

  // anchor selection: rarest DISTINCT quantized lengths first (rarity prunes
  // hardest), longest first on ties so structure beats tick marks
  const byLenQ = new Map<number, { relIdx: number; len: number; rarity: number }>();
  for (let k = 0; k < rel.length; k++) {
    const L = rel[k][4];
    const q = Math.round(L);
    if (!byLenQ.has(q)) byLenQ.set(q, { relIdx: k, len: L, rarity: bucketBand(L).length });
  }
  const anchors = [...byLenQ.values()]
    .sort((a, b) => a.rarity - b.rarity || b.len - a.len || a.relIdx - b.relIdx)
    .slice(0, ANCHOR_COUNT);

  // Each (anchor, transform, matching sheet segment, endpoint pairing)
  // proposes ONE candidate centroid. Both endpoint mappings must agree on the
  // centroid within tolerance, or the sheet segment merely shares a length.
  type Cand = { tx: number; ty: number; xf: number; residual: number };
  const proposalMap = new Map<string, Cand>();
  const quant = Math.max(tol, 1);
  const propose = (tx: number, ty: number, xf: number, residual: number): void => {
    if (!insideRequestedRegion(tx, ty)) return;
    const key = `${xf}:${Math.round(tx / quant)}:${Math.round(ty / quant)}`;
    const old = proposalMap.get(key);
    if (!old || residual < old.residual || (residual === old.residual && (ty < old.ty || (ty === old.ty && tx < old.tx)))) {
      proposalMap.set(key, { tx, ty, xf, residual });
    }
  };
  const proposeAffine = (tx: number, ty: number, xf: number, residual: number): void => {
    if (!insideAffineRegion(tx, ty)) return;
    propose(tx, ty, xf, residual);
  };
  for (let xi = 0; xi < xforms.length; xi++) {
    const { m } = xforms[xi];
    for (const anc of anchors) {
      const r = rel[anc.relIdx];
      const A = apply(m, r[0], r[1]);
      const B = apply(m, r[2], r[3]);
      for (const j of bucketBand(anc.len)) {
        const px = segs[j * 4], py = segs[j * 4 + 1], qx = segs[j * 4 + 2], qy = segs[j * 4 + 3];
        // pairing 1: (p, q) = (A, B); pairing 2: reversed
        for (const [ax, ay, bx, by] of [[A[0], A[1], B[0], B[1]], [B[0], B[1], A[0], A[1]]] as const) {
          const c1x = px - ax, c1y = py - ay;
          const c2x = qx - bx, c2y = qy - by;
          if (Math.abs(c1x - c2x) > 2 * tol || Math.abs(c1y - c2y) > 2 * tol) continue;
          const tx = (c1x + c2x) / 2, ty = (c1y + c2y) / 2;
          propose(tx, ty, xi, Math.hypot(c1x - c2x, c1y - c2y));
        }
      }
    }
  }

  // Whole-segment anchors disappear when a target export splits every drawn
  // side into subpaths. Junction direction signatures survive that export.
  // Use the two most structured seed junctions and require every incident
  // direction to occur at a target junction before it may vote.
  const seedFlat = rel.flatMap((r) => [r[0], r[1], r[2], r[3]]);
  const seedJunctions = buildJunctions(seedFlat, tol)
    .filter((j) => j.dirs.length >= 2)
    .sort((a, b) => b.dirs.length - a.dirs.length || Math.hypot(b.x, b.y) - Math.hypot(a.x, a.y) || a.y - b.y || a.x - b.x)
    .slice(0, 2);
  if (seedJunctions.length) {
    const targets = sheetJunctions(segs, tol);
    const angleTol = Math.PI / 12;
    for (let xi = 0; xi < xforms.length; xi++) {
      const { m } = xforms[xi];
      for (const sj of seedJunctions) {
        const anchor = apply(m, sj.x, sj.y);
        const dirs = sj.dirs.map((a) => {
          const v = apply(m, Math.cos(a), Math.sin(a));
          return undirectedAngle(v[1], v[0]);
        });
        for (const tj of targets) {
          if (tj.dirs.length < dirs.length) continue;
          // The target junction fixes the candidate centroid exactly for this
          // transformed seed junction.  Reject centroids outside the caller's
          // exact tag window before comparing direction signatures.  `propose`
          // applies the same predicate below, so this only moves an existing
          // rejection earlier; it cannot change matches, scores, or bboxes.
          const tx = tj.x - anchor[0], ty = tj.y - anchor[1];
          if (!insideRequestedRegion(tx, ty)) continue;
          const unused = new Set(tj.dirs.map((_, i) => i));
          let residual = 0, compatible = true;
          for (const a of dirs) {
            let best = -1, bestD = Infinity;
            for (const k of unused) {
              const d = angleDelta(a, tj.dirs[k]);
              if (d < bestD) { bestD = d; best = k; }
            }
            if (best < 0 || bestD > angleTol) { compatible = false; break; }
            unused.delete(best); residual += bestD;
          }
          if (compatible) propose(tx, ty, xi, residual);
        }
      }
    }
  }

  // ── 2b. continuous rotation (Phase 2 of docs/SYMBOL-SWEEP-AFFINE-GOAL.md) ──
  // The rigid loop above only ever tries 8 fixed matrices, so a symbol
  // rotated off those 90° multiples produces ZERO candidates — not a low
  // score, silence (see symbolsweep.ts's own header and the goal doc's §1).
  // This closes that gap the way geometric hashing does: an anchor segment's
  // OWN direction, paired against a same-length sheet segment's direction,
  // fixes a continuous rotation θ exactly (no search) — propose it, but
  // VOTE before scoring it (a second, independent anchor must land on the
  // same θ/mirror/center) so a lone coincidental length match never costs a
  // score() call. Off by default; only runs when opts.affine.enabled and
  // opts.affine.rotationSearch (default true once affine is on) and
  // opts.rotations (a caller who explicitly disabled rotation search keeps
  // meaning that, exactly as today).
  if (affineOn && (affineOpts?.rotationSearch ?? true) && (opts.rotations ?? true)) {
    type RotBucket = { thetaDeg: number; mirror: boolean; tx: number; ty: number; anchors: Set<number> };
    const rotBuckets = new Map<string, RotBucket>();
    const mirrorChoices: readonly boolean[] = (opts.mirror ?? true) ? [false, true] : [false];
    for (const anc of anchors) {
      const r = rel[anc.relIdx];
      for (const j of affineBucketBand(anc.len)) {
        const px = segs[j * 4], py = segs[j * 4 + 1], qx = segs[j * 4 + 2], qy = segs[j * 4 + 3];
        // both sheet-segment directions — the undirected-endpoint symmetry
        // the rigid loop's two pairings already express
        for (const [sx0, sy0, sx1, sy1] of [[px, py, qx, qy], [qx, qy, px, py]] as const) {
          const sheetAngle = Math.atan2(sy1 - sy0, sx1 - sx0);
          for (const mirror of mirrorChoices) {
            const ax = mirror ? -r[0] : r[0], ay = r[1];
            const bx = mirror ? -r[2] : r[2], by = r[3];
            const localAngle = Math.atan2(by - ay, bx - ax);
            const theta = sheetAngle - localAngle;
            const c = Math.cos(theta), s = Math.sin(theta);
            const m: [number, number, number, number] = mirror ? [-c, -s, -s, c] : [c, -s, s, c];
            const A = apply(m, r[0], r[1]);
            const tx = sx0 - A[0], ty = sy0 - A[1];
            if (!insideRequestedRegion(tx, ty) || !insideAffineRegion(tx, ty)) continue;
            let thetaDeg = (theta * 180) / Math.PI;
            thetaDeg = ((thetaDeg % 360) + 360) % 360;
            // Within 6° of a rigid 0/90/180/270 multiple is already covered,
            // exactly and more cheaply, by the rigid loop above — skip it
            // here rather than propose a redundant near-duplicate.
            const nearestRigid = Math.round(thetaDeg / 90) * 90;
            if (Math.abs(thetaDeg - nearestRigid) < 6) continue;
            const key = `${Math.round(thetaDeg / 6)}:${mirror}:${Math.round(tx / quant)}:${Math.round(ty / quant)}`;
            let b = rotBuckets.get(key);
            if (!b) { b = { thetaDeg, mirror, tx, ty, anchors: new Set() }; rotBuckets.set(key, b); }
            b.anchors.add(anc.relIdx);
          }
        }
      }
    }
    // The vote counts NEIGHBOURING buckets too: two anchors of one placement estimate θ and the centre a little
    // differently, and a symbol at exactly 45° (45/6 = 7.5) put its two sides' votes in buckets 7 and 8 — every
    // 45° troffer and receptacle on a plan went unproposed (2026-10-22 corpus benchmark). A placement is proposed
    // once, from the bucket holding the most of its neighbourhood's anchors.
    const neighbourVotes = new Map<string, Set<number>>();
    const keyParts = (k: string): [number, string, number, number] => {
      const [t, m, x, y] = k.split(":"); return [+t, m, +x, +y];
    };
    for (const k of rotBuckets.keys()) {
      const [t, mk, x, y] = keyParts(k);
      const all = new Set<number>();
      for (let dt = -1; dt <= 1; dt++) for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
        const nb = rotBuckets.get(`${t + dt}:${mk}:${x + dx}:${y + dy}`);
        if (nb) for (const a of nb.anchors) all.add(a);
      }
      neighbourVotes.set(k, all);
    }
    for (const [k, b] of rotBuckets.entries()) {
      const votes = neighbourVotes.get(k)!;
      if (votes.size < 2) continue; // the vote: a lone anchor never scores
      // proposed once per neighbourhood: skip when a neighbour holds more of its own anchors (ties: the smaller key)
      const [t, mk, x, y] = keyParts(k);
      let dominated = false;
      for (let dt = -1; dt <= 1 && !dominated; dt++) for (let dx = -1; dx <= 1 && !dominated; dx++) for (let dy = -1; dy <= 1 && !dominated; dy++) {
        if (!dt && !dx && !dy) continue;
        const nk = `${t + dt}:${mk}:${x + dx}:${y + dy}`;
        const nb = rotBuckets.get(nk);
        if (nb && (nb.anchors.size > b.anchors.size || (nb.anchors.size === b.anchors.size && nk < k))) dominated = true;
      }
      if (dominated) continue;
      const th = (b.thetaDeg * Math.PI) / 180, c = Math.cos(th), s = Math.sin(th);
      const m: [number, number, number, number] = b.mirror ? [-c, -s, -s, c] : [c, -s, s, c];
      const xi = xforms.length;
      xforms.push({ rotation: Math.round(b.thetaDeg * 10) / 10, mirrored: b.mirror, m });
      proposeAffine(b.tx, b.ty, xi, 0);
    }
  }
  // §4.1's `via` disclosure — which mechanism actually found a placement —
  // reads this boundary: xf < rigidXformCount is "rigid", rigidXformCount
  // <= xf < rotationXformCount is Phase 2's "rotation" basis, xf >=
  // rotationXformCount is Phase 3's "affine" basis (captured here, after
  // Phase 2's own appends and before Phase 3's).
  const rotationXformCount = xforms.length;

  // ── 2c. two-segment-basis affine (Phase 3 of docs/SYMBOL-SWEEP-AFFINE-GOAL.md) ──
  // Phase 2 only ever proposes a SIMILARITY transform: one segment's own
  // direction+length fixes a rotation and a single implicit uniform scale,
  // never anisotropic stretch or shear — those need a SECOND, non-parallel
  // correspondence to become fixable at all (one segment can't tell "rotated
  // 12°" from "rotated 12° AND stretched 1.3× on y"). Two non-parallel seed
  // segments (a "basis pair") fix the full 6-DOF affine: find the first
  // basis segment's sheet correspondent under a RATIO BAND (not the rigid/
  // similarity search's tight ±2·tol bucketBand — a genuinely stretched
  // basis segment is drawn a stated factor longer or shorter, by design),
  // use that single-segment match's rough isotropic-scale similarity guess
  // to PREDICT where the second basis segment should land, rect-search near
  // that prediction for its real sheet correspondent (never an independent
  // re-search — that would be O(candidatesA × candidatesB)), and fit the
  // full affine from those 4 points. Same discipline as Phase 2: VOTE (a
  // third, independent seed segment must also be consistent with the fitted
  // affine) before it ever reaches score(). Off by default; only runs when
  // opts.affine.scaleSearch (a caller opts in explicitly — §6: symbol_sweep
  // itself never does).
  if (affineOn && (affineOpts?.scaleSearch ?? false) && (opts.rotations ?? true)) {
    // Basis pairs need ANGULAR diversity, which is a different criterion
    // than the shared `anchors` array's RARITY-only cap: a symbol stretched
    // on only one axis leaves every segment on the OTHER axis unchanged, so
    // those segments still coincidentally length-match the seed elsewhere on
    // the sheet, inflating their observed rarity and pushing them out of the
    // top-ANCHOR_COUNT `anchors` cut entirely — every surviving anchor ends
    // up parallel, and no pair would ever clear the ≥20° check (found via a
    // real x-only-stretch test, not by inspection — see the Finding). Pull
    // basis CANDIDATES from a wider pool of the rarest DISTINCT lengths
    // (`byLenQ` already has all of them; just don't slice to ANCHOR_COUNT),
    // then pick up to K=3 PAIRS from that pool — the rarity-then-length sort
    // order is unchanged, only the cut point is wider — preferring the
    // pairs with the lowest combined rarity so the more expensive inner
    // search below still only ever runs for a bounded few.
    const basisPool = [...byLenQ.values()]
      .sort((a, b) => a.rarity - b.rarity || b.len - a.len || a.relIdx - b.relIdx)
      .slice(0, 6);
    const basisPairs: Array<[(typeof basisPool)[number], (typeof basisPool)[number]]> = [];
    for (let i = 0; i < basisPool.length; i++) {
      for (let j = i + 1; j < basisPool.length; j++) {
        const ra = rel[basisPool[i].relIdx], rb = rel[basisPool[j].relIdx];
        const angA = undirectedAngle(ra[3] - ra[1], ra[2] - ra[0]);
        const angB = undirectedAngle(rb[3] - rb[1], rb[2] - rb[0]);
        if (angleDelta(angA, angB) >= (20 * Math.PI) / 180) {
          basisPairs.push([basisPool[i], basisPool[j]]);
        }
      }
    }
    basisPairs.sort((a, b) => (a[0].rarity + a[1].rarity) - (b[0].rarity + b[1].rarity));
    basisPairs.length = Math.min(basisPairs.length, 3);
    if (basisPairs.length) {
      const maxStretch = affineBounds.maxStretch;
      const mirrorChoices3: readonly boolean[] = (opts.mirror ?? true) ? [false, true] : [false];
      // every sheet segment whose length is within the STATED stretch bound
      // of the seed segment's own length — deliberately wider than
      // bucketBand, and capped: a very short seed segment's ratio band can
      // span a dense length neighborhood on a busy sheet, and this is a
      // per-basis-pair search, not a per-anchor one like bucketBand's.
      const ratioBand = (L: number): number[] => {
        const lo = L / maxStretch, hi = L * maxStretch;
        const out: number[] = [];
        for (let b = Math.floor(lo); b <= Math.ceil(hi) && out.length < 64; b++) {
          const a = affineActiveLenBucket.get(b);
          if (a) for (const i of a) {
            if (lengths[i] >= lo && lengths[i] <= hi) { out.push(i); if (out.length >= 64) break; }
          }
        }
        return out;
      };
      // Nearest sheet endpoint to a query point within `margin`, or null.
      // Broad-phase via the tol-keyed `grid`'s own nearRect (cell size is
      // independent of the margin requested — it just visits more cells).
      const nearestEndpoint = (px: number, py: number, margin: number): [number, number] | null => {
        let best: [number, number] | null = null, bestD = Infinity;
        for (const j of grid.nearRect(px - margin, py - margin, px + margin, py + margin)) {
          for (const [ex, ey] of [[segs[j * 4], segs[j * 4 + 1]], [segs[j * 4 + 2], segs[j * 4 + 3]]] as const) {
            const d = Math.hypot(ex - px, ey - py);
            if (d <= margin && d < bestD) { bestD = d; best = [ex, ey]; }
          }
        }
        return best;
      };
      type StretchBucket = { m: [number, number, number, number]; tx: number; ty: number; rotation: number; mirrored: boolean; rms: number };
      const stretchBuckets = new Map<string, StretchBucket>();
      // ratioBand(A's own length) is keyed to the STATED bound — deliberately
      // narrower than the margin-based rect search used for B below (§3
      // Phase 3's own scope: it need not find every stretch, only what the
      // bound admits, PLUS enough past it to still WITHHELD-disclose a near-
      // miss). Which of the pair sits on the actually-stretched axis is
      // unknown ahead of time — an anisotropic stretch leaves the OTHER
      // axis's segments unchanged, so if the stretched one is tried as A
      // first, ratioBand may miss its real correspondent (or only find the
      // seed's own unstretched twin) even though B's margin-based search
      // would have found it easily. Try BOTH role assignments per pair
      // rather than gambling on the rarity-driven ordering picking the
      // right one — this is a fixed ×2 over an already-bounded (≤3 pairs)
      // search, not a combinatorial blowup.
      for (const basePair of basisPairs) for (const [ancA, ancB] of [basePair, [basePair[1], basePair[0]]] as const) {
        const rA = rel[ancA.relIdx], rB = rel[ancB.relIdx];
        for (const j of ratioBand(rA[4])) {
          const px = segs[j * 4], py = segs[j * 4 + 1], qx = segs[j * 4 + 2], qy = segs[j * 4 + 3];
          for (const mirror of mirrorChoices3) {
            const ax0 = mirror ? -rA[0] : rA[0], ay0 = rA[1];
            const ax1 = mirror ? -rA[2] : rA[2], ay1 = rA[3];
            const localLen = Math.hypot(ax1 - ax0, ay1 - ay0);
            if (localLen < 1e-6) continue;
            const localAngle = Math.atan2(ay1 - ay0, ax1 - ax0);
            for (const [sx0, sy0, sx1, sy1] of [[px, py, qx, qy], [qx, qy, px, py]] as const) {
              const sheetLen = Math.hypot(sx1 - sx0, sy1 - sy0);
              if (sheetLen < 1e-6) continue;
              const theta = Math.atan2(sy1 - sy0, sx1 - sx0) - localAngle;
              const roughScale = sheetLen / localLen;
              const c = Math.cos(theta) * roughScale, s = Math.sin(theta) * roughScale;
              const roughM: [number, number, number, number] = mirror ? [-c, -s, -s, c] : [c, -s, s, c];
              const Aq = apply(roughM, rA[0], rA[1]);
              const roughTx = sx0 - Aq[0], roughTy = sy0 - Aq[1];
              // predict B under the rough ISOTROPIC guess, then rect-search
              // for its real sheet correspondent — a single segment can't
              // fix anisotropic scale, so this guess is only trusted enough
              // to aim the second search, never taken as the final fit.
              const margin = Math.max(6 * tol, fpS.footprint * (maxStretch - 1) + 2 * tol);
              const Bp0 = apply(roughM, rB[0], rB[1]);
              const Bp1 = apply(roughM, rB[2], rB[3]);
              const q0 = nearestEndpoint(Bp0[0] + roughTx, Bp0[1] + roughTy, margin);
              const q1 = nearestEndpoint(Bp1[0] + roughTx, Bp1[1] + roughTy, margin);
              if (!q0 || !q1 || Math.hypot(q0[0] - q1[0], q0[1] - q1[1]) < 1e-6) continue;
              const fit = fitAffine([
                [rA[0], rA[1], sx0, sy0], [rA[2], rA[3], sx1, sy1],
                [rB[0], rB[1], q0[0], q0[1]], [rB[2], rB[3], q1[0], q1[1]],
              ]);
              if (!fit) continue;
              const decomp = decomposeAffine(fit.m);
              // Cheap prune: reject only clearly degenerate fits. Real
              // bounds enforcement (§2.3) happens downstream once this
              // candidate is refined against the FULL correspondence set —
              // duplicating the exact bound here would just re-run work
              // refine() (already wired for every xf ≥ rigidXformCount) does
              // properly, against more evidence than 4 points give it.
              const sanityLo = 1 / (maxStretch * 3), sanityHi = maxStretch * 3;
              if (!Number.isFinite(decomp.scale_x) || !Number.isFinite(decomp.scale_y)
                || decomp.scale_x < sanityLo || decomp.scale_x > sanityHi
                || decomp.scale_y < sanityLo || decomp.scale_y > sanityHi) continue;
              if (!insideRequestedRegion(fit.tx, fit.ty) || !insideAffineRegion(fit.tx, fit.ty)) continue;
              // The vote: a third, independent seed segment must also land
              // near a real sheet endpoint pair under this fitted affine —
              // mirrors Phase 2's ≥2-anchor vote, extended to a 3rd segment
              // here since the basis pair itself already spent 2 fixing the
              // transform (there's nothing left to "agree" with otherwise).
              const voteTol = Math.max(3 * tol, 6);
              let voted = false;
              for (let k = 0; k < rel.length && !voted; k++) {
                if (k === ancA.relIdx || k === ancB.relIdx) continue;
                const r = rel[k];
                const va = apply(fit.m, r[0], r[1]), vb = apply(fit.m, r[2], r[3]);
                if (nearestEndpoint(va[0] + fit.tx, va[1] + fit.ty, voteTol)
                  && nearestEndpoint(vb[0] + fit.tx, vb[1] + fit.ty, voteTol)) voted = true;
              }
              if (!voted) continue;
              const key = `${Math.round(fit.tx / quant)}:${Math.round(fit.ty / quant)}`;
              const prior = stretchBuckets.get(key);
              if (!prior || fit.rms < prior.rms) {
                stretchBuckets.set(key, { m: fit.m, tx: fit.tx, ty: fit.ty, rotation: decomp.rotation_deg, mirrored: decomp.mirrored, rms: fit.rms });
              }
            }
          }
        }
      }
      for (const b of stretchBuckets.values()) {
        const xi = xforms.length;
        xforms.push({ rotation: b.rotation, mirrored: b.mirrored, m: b.m });
        proposeAffine(b.tx, b.ty, xi, 0);
      }
    }
  }

  const proposals = [...proposalMap.values()];

  // Deterministic scoring order (reading order, then transform preference),
  // so the cap — when it bites — always drops the same placements and the
  // dropped count means the same thing run to run.
  proposals.sort((a, b) => a.ty - b.ty || a.tx - b.tx || a.xf - b.xf);
  const considered = Math.min(proposals.length, maxCandidates);
  const dropped = proposals.length - considered;

  // ── 3. score ───────────────────────────────────────────────────────────────
  const scratch: number[] = [];
  const bodyScratch: number[] = [];
  // scoring walks the seed's strokes LONGEST FIRST: a lost placement loses its score soonest that way (a filled disc's
  // 185 short chords made a dense sprinkler sheet score 90% of each lost placement before giving up). Scores are
  // sums, so the order changes only when the early exit fires, never a result.
  const scoreOrder = rel.map((_, k) => k).sort((a, b) => rel[b][4] - rel[a][4] || a - b);
  const relTail = new Float64Array(rel.length + 1);       // seed length from the o-th stroke in scoreOrder to the end
  for (let o = rel.length - 1; o >= 0; o--) relTail[o] = relTail[o + 1] + rel[scoreOrder[o]][4];
  const tol2 = tol * tol;
  const near = (x1: number, y1: number, x2: number, y2: number): boolean =>
    (x1 - x2) * (x1 - x2) + (y1 - y2) * (y1 - y2) <= tol2;
  // #260 — the stated luminance gate. Live only when the caller supplied the
  // sheet's channel AND a tolerance: a sheet segment answers for a seed
  // segment only if their stroke luminances are within it. Off by default, so
  // every existing sweep scores exactly as it did.
  const lumTol = opts.lumTol;
  const lumGate = sheetLum && sheetLum.length && fpS.lum && typeof lumTol === "number" && lumTol >= 0 && lumTol < 255;
  const lumOk = (j: number, k: number): boolean =>
    !lumGate || Math.abs((sheetLum as Uint8Array)[j] - (fpS.lum as number[])[k]) <= (lumTol as number);
  const body = new BodyGrid(segs, Math.max(2 * tol, 4));
  // OVER THE CEILING (2026-10-22 corpus benchmark): a bare ring seed has one stroke length, and a dense power plan
  // proposed 460k placements for it; scored in reading order, the ceiling silently cut every junction box below the
  // middle of the sheet. Past the ceiling the placements kept are the ones whose ink is there at all — each is
  // probed at a few spread points of the seed (any stroke within tolerance) — and only the barest are dropped.
  if (proposals.length > maxCandidates) {
    const probes = scoreOrder.slice(0, Math.min(rel.length, PROBE_POINTS)).map((k) => [(rel[k][0] + rel[k][2]) / 2, (rel[k][1] + rel[k][3]) / 2]);
    const probeScratch: number[] = [];
    const quick = proposals.map((c) => {
      const m = xforms[c.xf].m;
      let hits = 0;
      for (const [x0, y0] of probes) {
        const [x, y] = apply(m, x0, y0);
        const X = x + c.tx, Y = y + c.ty;
        for (const j of body.near(X, Y, probeScratch)) {
          if (distToSeg(X, Y, segs[j * 4], segs[j * 4 + 1], segs[j * 4 + 2], segs[j * 4 + 3]) <= tol) { hits++; break; }
        }
      }
      return hits;
    });
    const rank = proposals.map((_, i) => i).sort((a, b) => quick[b] - quick[a] || a - b);
    const keep = new Set(rank.slice(0, maxCandidates));
    const kept = proposals.filter((_, i) => keep.has(i));
    for (let i = 0; i < kept.length; i++) proposals[i] = kept[i];
    proposals.length = kept.length;
  }
  // DASHED SEEDS (symbolDash.ts): a seed stroke in a dash chain may be covered across another instance's dash gaps
  const relDash = dashChains(rel.flatMap((r) => [r[0], r[1], r[2], r[3]])).isDash;
  const bridgeSegs = relDash.some((v) => v) ? sheetDashChains(segs).bridges : null;
  const bridgeBody = bridgeSegs && bridgeSegs.length ? new BodyGrid(bridgeSegs, Math.max(6 * tol, 4)) : null;
  const bridgeScratch: number[] = [];
  // the seed's OWN gap bridges: another instance's dashes fall in the seed's gaps, and are its linework, not extra
  const relBridges = (() => {
    if (!relDash.some((v) => v)) return [] as number[][];
    const b = dashChains(rel.flatMap((r) => [r[0], r[1], r[2], r[3]])).bridges, out: number[][] = [];
    for (let i = 0; i + 3 < b.length; i += 4) out.push([b[i], b[i + 1], b[i + 2], b[i + 3]]);
    return out;
  })();
  const sheetIsDash = relBridges.length ? sheetDashChains(segs).isDash : null;
  const onBridge = (k: number, x: number, y: number, sdx: number, sdy: number, sLen: number, tolAt: number): boolean => {
    if (!bridgeBody || !relDash[k] || !sLen) return false;
    const bs = bridgeSegs as number[];
    for (const j of bridgeBody.near(x, y, bridgeScratch)) {
      const px = bs[j * 4], py = bs[j * 4 + 1], qx = bs[j * 4 + 2], qy = bs[j * 4 + 3];
      const tdx = qx - px, tdy = qy - py, tLen = Math.hypot(tdx, tdy);
      if (!tLen || Math.abs((sdx * tdx + sdy * tdy) / (sLen * tLen)) < angleCos) continue;
      if (distToSeg(x, y, px, py, qx, qy) <= tolAt) return true;
    }
    return false;
  };
  // Line-body equivalence is for export segmentation, not shape morphing.
  // Six degrees admits drafting jitter while keeping a visibly different
  // diagonal in the near-match lane (the synthetic 7.4° variant contract).
  const angleCos = Math.cos(Math.PI / 30);
  // `detail`, when given, is filled with each seed segment's OWN matched
  // fraction (0..1, index-aligned with `rel`) — Phase 4 of docs/SYMBOL-
  // SWEEP-AFFINE-GOAL.md's missing-stroke disclosure reads this to name
  // which segments are responsible for a near-miss, without a second pass
  // over the geometry: scoreAt already computes this per segment, this
  // just keeps it instead of discarding it into the running `matched` sum.
  // `floor` (the main loop's rigid proposals only): stop once the seed length still unscored cannot lift the score to
  // it — the caller drops such a proposal unseen, so the exact value below the floor is never read (2026-10-22: most
  // proposals on a dense sheet; 60% of a Precise sweep's time was spent finishing scores that were already lost).
  // The ink raster (InkMask): a clear bit proves no sheet segment can answer for a sample or an endpoint pair, so
  // scoreAt skips those lookups outright, and a floored score is first BOUNDED from the raster alone — each stroke at
  // most its endpoint pair's full length, else its share of samples the raster leaves open — and dropped unscored
  // when even that bound is lost. Exact: every score at or above the floor is computed exactly as before.
  const ink = sheetInkMask(segs, lengths, tol);
  const strokeBound = new Float64Array(rel.length + 1);   // the bound's tail, from the o-th stroke in scoreOrder
  // a hair of slack so a bound summed in another order than the score can never round below it
  const boundSlack = 1e-9 * totalLen;
  const boundAt = (m: [number, number, number, number], tx: number, ty: number): number => {
    for (let o = rel.length - 1; o >= 0; o--) {
      const k = scoreOrder[o], r = rel[k];
      const a = apply(m, r[0], r[1]);
      const b = apply(m, r[2], r[3]);
      const ax = a[0] + tx, ay = a[1] + ty, bx = b[0] + tx, by = b[1] + ty;
      const sdx = bx - ax, sdy = by - ay;
      let ub: number;
      if ((ink.endAt(ax, ay) && ink.endAt(bx, by)) || (bridgeBody && relDash[k] && (sdx || sdy))) ub = r[4];
      else {
        const gate = InkMask.gateBits(sdx, sdy);
        const steps = Math.max(1, Math.ceil(r[4] / Math.max(tol, 1)));
        let open = 0;
        if (gate) for (let si = 0; si <= steps; si++) {
          const f = si / steps;
          if (ink.dirAt(ax + sdx * f, ay + sdy * f) & gate) open++;
        }
        ub = r[4] * open / (steps + 1);
      }
      strokeBound[o] = strokeBound[o + 1] + Math.min(r[4], ub);
    }
    return strokeBound[0];
  };
  const scoreAt = (m: [number, number, number, number], tx: number, ty: number, ungated?: { v: number }, detail?: number[], floor?: number): number => {
    let matched = 0, matchedAny = 0;
    const lose = floor != null && !detail ? floor * totalLen : -1;
    if (lose >= 0) {
      const best = boundAt(m, tx, ty);
      // lost before a single lookup: the caller drops a score below its floor unread
      if (best + boundSlack < lose) {
        if (ungated) ungated.v = best / totalLen;
        return best / totalLen;
      }
    }
    for (let o = 0; o < rel.length; o++) {
      const k = scoreOrder[o];
      // with the luminance gate the ungated score must also be lost (it is never below the gated one): below the
      // floor it is below scoreHigh too, which is all the caller reads it for
      if (lose >= 0 && (ungated ? matchedAny : matched) + Math.min(relTail[o], strokeBound[o] + boundSlack) < lose) {
        if (ungated) ungated.v = matchedAny / totalLen;
        return matched / totalLen;
      }
      const r = rel[k];
      const a = apply(m, r[0], r[1]);
      const b = apply(m, r[2], r[3]);
      const ax = a[0] + tx, ay = a[1] + ty, bx = b[0] + tx, by = b[1] + ty;
      let hit = false, hitAny = false;
      if (ink.endAt(ax, ay) && ink.endAt(bx, by)) for (const j of grid.near(ax, ay, scratch)) {
        const px = segs[j * 4], py = segs[j * 4 + 1], qx = segs[j * 4 + 2], qy = segs[j * 4 + 3];
        if ((near(px, py, ax, ay) && near(qx, qy, bx, by)) || (near(qx, qy, ax, ay) && near(px, py, bx, by))) {
          hitAny = true;
          if (lumOk(j, k)) { hit = true; break; }
        }
      }
      // Full endpoint correspondence already contributes the segment's entire
      // length in both channels. Body sampling cannot increase that score.
      if (hit) {
        matched += r[4]; matchedAny += r[4];
        if (detail) detail[k] = 1;
        continue;
      }
      // Oriented line-body coverage: one seed line may be represented by
      // several collinear target paths. Sampling apportions the seed line's
      // own length, while the direction gate prevents an incidental crossing
      // from answering for the line it crosses.
      const sdx = bx - ax, sdy = by - ay, sLen = Math.hypot(sdx, sdy);
      const steps = Math.max(1, Math.ceil(r[4] / Math.max(tol, 1)));
      const gate = InkMask.gateBits(sdx, sdy);
      let covered = 0, coveredAny = 0;
      for (let si = 0; si <= steps; si++) {
        const f = si / steps, x = ax + sdx * f, y = ay + sdy * f;
        let sample = false, sampleAny = false;
        if (ink.dirAt(x, y) & gate) for (const j of body.view(x, y)) {
          const px = segs[j * 4], py = segs[j * 4 + 1], qx = segs[j * 4 + 2], qy = segs[j * 4 + 3];
          // Immutable sheet lengths were computed with the same Math.hypot
          // in sheetMatchIndex. Reuse them in this per-sample hot loop.
          const tdx = qx - px, tdy = qy - py, tLen = lengths[j];
          if (!sLen || !tLen || Math.abs((sdx * tdx + sdy * tdy) / (sLen * tLen)) < angleCos) continue;
          if (fartherThan(x, y, px, py, qx, qy, tol, tol2)) continue;
          sampleAny = true;
          if (lumOk(j, k)) { sample = true; break; }
        }
        if (!sample && onBridge(k, x, y, sdx, sdy, sLen, tol)) { sample = true; sampleAny = true; }
        if (sample) covered++;
        if (sampleAny) coveredAny++;
      }
      const ownFrac = Math.max(hit ? 1 : 0, covered / (steps + 1));
      matched += ownFrac * r[4];
      matchedAny += Math.max(hitAny ? r[4] : 0, r[4] * coveredAny / (steps + 1));
      if (detail) detail[k] = ownFrac;
    }
    if (ungated) ungated.v = matchedAny / totalLen;
    return matched / totalLen;
  };

  // ── 3b. affine refinement (Phase 1 of docs/SYMBOL-SWEEP-AFFINE-GOAL.md) ────
  // opts.affine is off by default (byte-for-byte the rigid search when
  // absent — nothing below this comment runs). When on: for a placement the
  // rigid search already proposed but scored below scoreHigh, gather
  // correspondences near that rigid guess, fit the ACTUAL affine transform,
  // and re-score at the fit — never touching a placement already ≥
  // scoreHigh under the rigid path (monotone: refinement can only raise a
  // near-miss, never revisit a committed match). affineOpts/affineOn/
  // affineBounds are computed earlier (right after `xforms`) so Phase 2's
  // candidate generation can use them too.
  // §3's own radius is 6·tol for gatherCorrespondences and the re-score
  // tolerance never exceeds 3·tol (§2.4) — a spatial index built for 3·tol
  // cells covers both reliably without disturbing the shared, tol-keyed
  // `grid`/`body` the rigid path uses everywhere else.
  const wideTol = 3 * tol;
  const wideGrid = affineOn ? new EndpointGrid(segs, wideTol) : null;
  const wideBody = affineOn ? new BodyGrid(segs, Math.max(2 * wideTol, 4)) : null;
  /** scoreAt's exact logic, parameterised by tolerance and spatial index —
   * needed only because the fitted matrix's residual-adaptive tolerance
   * (§2.4) can exceed the rigid search's fixed `tol`. */
  const scoreAtTol = (
    m: [number, number, number, number], tx: number, ty: number, tolAt: number, gridAt: EndpointGrid, bodyAt: BodyGrid,
  ): number => {
    const tol2At = tolAt * tolAt;
    const nearAt = (x1: number, y1: number, x2: number, y2: number): boolean =>
      (x1 - x2) * (x1 - x2) + (y1 - y2) * (y1 - y2) <= tol2At;
    let matched = 0;
    for (let k = 0; k < rel.length; k++) {
      const r = rel[k];
      const a = apply(m, r[0], r[1]);
      const b = apply(m, r[2], r[3]);
      const ax = a[0] + tx, ay = a[1] + ty, bx = b[0] + tx, by = b[1] + ty;
      let hit = false;
      for (const j of gridAt.near(ax, ay, scratch)) {
        const px = segs[j * 4], py = segs[j * 4 + 1], qx = segs[j * 4 + 2], qy = segs[j * 4 + 3];
        // the pen gate holds for a refit as for the rigid score: an off-pen look-alike never becomes a match by
        // being refitted (Las Vegas FP101, 2026-10-22: black new heads committed against a gray existing seed)
        if (((nearAt(px, py, ax, ay) && nearAt(qx, qy, bx, by)) || (nearAt(qx, qy, ax, ay) && nearAt(px, py, bx, by))) && lumOk(j, k)) { hit = true; break; }
      }
      if (hit) { matched += r[4]; continue; }
      const sdx = bx - ax, sdy = by - ay, sLen = Math.hypot(sdx, sdy);
      const steps = Math.max(1, Math.ceil(r[4] / Math.max(tolAt, 1)));
      let covered = 0;
      for (let si = 0; si <= steps; si++) {
        const f = si / steps, x = ax + sdx * f, y = ay + sdy * f;
        let sample = false;
        for (const j of bodyAt.near(x, y, bodyScratch)) {
          const px = segs[j * 4], py = segs[j * 4 + 1], qx = segs[j * 4 + 2], qy = segs[j * 4 + 3];
          const tdx = qx - px, tdy = qy - py, tLen = lengths[j];
          if (!sLen || !tLen || Math.abs((sdx * tdx + sdy * tdy) / (sLen * tLen)) < angleCos) continue;
          if (distToSeg(x, y, px, py, qx, qy) > tolAt || !lumOk(j, k)) continue;
          sample = true; break;
        }
        if (!sample && onBridge(k, x, y, sdx, sdy, sLen, tolAt)) sample = true;
        if (sample) covered++;
      }
      matched += Math.max(hit ? r[4] : 0, r[4] * covered / (steps + 1));
    }
    return matched / totalLen;
  };
  /** For a rigid-search placement scoring below scoreHigh, try to do
   * better with the ACTUAL affine transform near it. Returns null when
   * refinement can't run (correspondences too few/ambiguous/collinear —
   * §2.1's own refusal) or doesn't beat the rigid score; never throws. */
  const refine = (
    rigidM: [number, number, number, number], tx: number, ty: number, via: SweepTransform["via"],
  ): { at: Point; score: number; baseScore: number; m: [number, number, number, number]; transform: SweepTransform } | null => {
    if (!affineOn) return null;
    const corr = gatherCorrespondences(rel, rigidM, tx, ty, segs, wideGrid!, 6 * tol);
    const fit = fitAffine(corr);
    if (!fit) return null;
    const decomp = decomposeAffine(fit.m);
    const tolFit = Math.min(Math.max(3 * fit.rms, tol), 3 * tol);
    const score = scoreAtTol(fit.m, fit.tx, fit.ty, tolFit, wideGrid!, wideBody!);
    // A larger tolerance is useful discovery evidence, but it must not be
    // confused with a transform actually reproducing the symbol. Re-score
    // the fitted matrix at the original tolerance whenever widening changed
    // the verdict; the label layer may corroborate the resulting review row,
    // but unlabeled tolerance-only fits never become autonomous counts.
    const baseScore = tolFit > tol && score >= scoreHigh
      ? scoreAt(fit.m, fit.tx, fit.ty)
      : score;
    return {
      at: [fit.tx, fit.ty],
      score,
      baseScore,
      m: fit.m,
      transform: {
        rotation_deg: decomp.rotation_deg, scale_x: decomp.scale_x, scale_y: decomp.scale_y,
        shear_deg: decomp.shear_deg, mirrored: decomp.mirrored,
        rms_px: Math.round(fit.rms * 100) / 100, tol_px: Math.round(tolFit * 100) / 100, via,
      },
    };
  };

  // ── 4. classify + dedupe ───────────────────────────────────────────────────
  // One physical placement can be proposed by several anchors and — for a
  // symmetric symbol — several transforms; centers agree within ~tol, so a
  // small merge radius collapses them to the best score (earliest transform
  // on ties: the plainest reading wins deterministically).
  type Scored = SweepMatch & { xf: number; boundsFailed?: boolean; baseScore?: number; mAt?: [number, number, number, number] };
  const scored: Scored[] = [];
  // Preserve the unrefined reading of every rigid proposal while it is
  // already hot in this loop. Affine refinement can move a proposal onto a
  // neighboring repeated symbol; the source tag layer needs the original
  // nested-model reading to arbitrate that conflict. Capturing it here costs
  // no second scoreAt call and no second sheet traversal.
  const rigidScored: Scored[] = [];
  const ungated = { v: 0 };
  // Placements the geometry alone would have COMMITTED and the stated
  // luminance gate did not — the gate's cost, collected as placements rather
  // than tallied as proposals: one physical spot is proposed by several
  // anchors and transforms, and a count that says 16 for 8 phantoms is a
  // count nobody can check against the sheet.
  const lumOut: Point[] = [];
  const proposalFloor = Math.min(scoreLow, 0.45);
  for (let k = 0; k < considered; k++) {
    const c = proposals[k];
    let score = scoreAt(xforms[c.xf].m, c.tx, c.ty, lumGate ? ungated : undefined, undefined,
      c.xf < rigidXformCount ? proposalFloor : undefined);
    // the pen gate is a MAJORITY test: an instance whose ink is mostly in the seed's pen is in that pen though a
    // stroke or two of it lies under another pen's line (Las Vegas FP101, 2026-10-22: gray existing heads with a
    // lighter pipe drawn over their stem came back as "a different pen"); one mostly in another pen is not
    if (lumGate && ungated.v >= scoreHigh && score < scoreHigh) {
      if (score >= PEN_MAJORITY * ungated.v) score = ungated.v;
      else lumOut.push([c.tx, c.ty]);
    }
    // Refinement runs for (a) any RIGID-search placement scoring below
    // scoreHigh — a committed rigid match is never revisited, so this stays
    // strictly monotone for the original 8-matrix path — and (b) EVERY
    // dynamically-generated candidate (Phase 2 continuous rotation, Phase 3
    // two-segment-basis affine) regardless of its raw score: a single
    // anchor's angle is "only accurate to a couple of degrees" (§3 Phase 2
    // step 4) and a 4-point basis fit is deliberately rough (§3 Phase 3) —
    // disclosed values must come from the FULL-correspondence fit, not
    // either raw estimate. A dynamic row is new by construction — replacing
    // its transform with the fit's is never a regression, so it accepts a
    // tying score too, not only a strictly higher one.
    const isDynamicCandidate = c.xf >= rigidXformCount;
    // The rigid path's own gate is UNCHANGED: a raw score below the floor
    // is dropped immediately, exactly as before Phase 2/3 existed — never
    // call refine() for a rigid candidate this poor (same cost, same result).
    if (!isDynamicCandidate && score < proposalFloor) continue;
    // §4.1's `via` — which mechanism actually produced this candidate's OWN
    // guess matrix, before refinement improves on it. A rigid candidate
    // refined into a better fit is still "rigid" provenance (the guess that
    // located it was one of the 8 fixed matrices); Phase 2/3 candidates
    // report their own basis.
    const baseRow: Scored = { at: [c.tx, c.ty], score, rotation: xforms[c.xf].rotation, mirrored: xforms[c.xf].mirrored, xf: c.xf };
    if (!isDynamicCandidate) rigidScored.push(baseRow);
    const via: SweepTransform["via"] = c.xf < rigidXformCount ? "rigid" : c.xf < rotationXformCount ? "rotation" : "affine";
    const affineAllowed = isDynamicCandidate || insideAffineRegion(c.tx, c.ty);
    const refined = affineAllowed && (score < scoreHigh || isDynamicCandidate)
      ? refine(xforms[c.xf].m, c.tx, c.ty, via)
      : null;
    const accept = refined && (isDynamicCandidate ? refined.score >= score : refined.score > score);
    // A dynamic candidate's OWN guess matrix (a single anchor's rotation
    // estimate, or Phase 3's 4-point basis fit) can score below even the
    // PROPOSAL floor at the fixed rigid tolerance while still being a real
    // placement — that's exactly what refinement against the FULL
    // correspondence set is for. Gate it on the BETTER of the two scores so
    // a rough guess never forecloses refinement's own verdict.
    if (isDynamicCandidate) {
      const gateScore = accept ? refined!.score : score;
      if (gateScore < proposalFloor) continue;
    }
    const row: Scored = { ...baseRow };
    if (accept) {
      const withinBounds = affineWithinBounds(
        { rotation_deg: refined!.transform.rotation_deg, scale_x: refined!.transform.scale_x, scale_y: refined!.transform.scale_y, shear_deg: refined!.transform.shear_deg, mirrored: refined!.transform.mirrored },
        affineBounds, opts.scale ?? 1,
      );
      row.at = refined!.at;
      row.score = refined!.score;
      row.baseScore = refined!.baseScore;
      row.transform = refined!.transform;
      row.mAt = refined!.m;
      // A fit whose numbers are outside the stated bounds is disclosed
      // (the caller gets the transform and can judge it) but must never
      // silently become a match on the strength of a score the bounds
      // check itself says not to trust — §3 Phase 1 step 3. This used to
      // gate on `refined!.score >= scoreHigh` too, on the assumption that a
      // sub-scoreHigh row could only ever reach the plain, disclosed
      // near-miss `withheld` branch below — but `LABEL_CORROBORATION_SCORE_
      // LOW` (symbollabels.ts) lets a row as weak as 0.45 get promoted on a
      // drawn tag's word alone, entirely independent of this score gate.
      // Confirmed on real corpus data (docs/SYMBOL-SWEEP-CLEAN-CORPUS-
      // GOAL.md's Phase F Finding, case `23`): a candidate scoring 0.854
      // with `scale_y: 0.49, shear_deg: -30.3°` (both far outside
      // `affineBounds`) got promoted via its leader-attached tag because
      // this gate never even evaluated it. `boundsFailed` (and the
      // `hold: "bounds"` / corroboration-ineligibility it produces
      // downstream) must apply to every out-of-bounds refined fit, not only
      // ones already at scoreHigh — the corroboration path is exactly the
      // second, independent route into `matches` this guard exists to close.
      if (!withinBounds) row.boundsFailed = true;
    }
    scored.push(row);
  }
  // One physical placement can cast transform-equivalent peaks a little
  // farther apart than two tolerances when the seed centroid is eccentric.
  // The White Sturgeon tank array measured 4.3-5.4 px separations at tol=2:
  // 23 real non-seed tanks became 37 rows under the old 4 px radius. Three
  // tolerances collapses those same-ink readings while remaining far below
  // the 25 px abutting-real-instance separation locked by sweepCoalesce.
  const mergeR = Math.max(3 * tol, 4);
  // Shadow suppression. A partially-symmetric symbol reads ALMOST as itself
  // under the wrong transform — square + diagonal without the stub — at a
  // center offset by up to the centroid's eccentricity. Those readings are
  // not questions: the instance is already counted (or is the seed itself).
  // Two REAL instances can never sit within half a symbol diagonal of each
  // other without physically overlapping, so anything that close to the seed
  // or to an accepted match is the same ink read sideways, and listing it as
  // withheld would bury the real near-misses in symmetry noise.
  const suppressR = Math.max(mergeR, fpS.footprint / 2);
  // A symmetric variant can cast one reading from each side of its true
  // center (the real CD-1 simpler block does exactly this). When two or more
  // provisional readings occupy one non-overlap footprint, their median is a
  // transform-independent center hypothesis. Score it under every allowed
  // transform; this adds one placement hypothesis, never a label or a count.
  const ex = opts.excludeCenter;
  const placementSurvivors = (input: Scored[]): Scored[] => {
    const preliminary = mergeProposals(input, mergeR);
    const consensus: Scored[] = [];
    const superseded = new Set<Scored>();
    // Upstream #738: a reading that only reaches its score under affine refinement's widened tolerance
    // (tol_px > tol, base score below scoreHigh) is not evidence of where the placement is. A double-outline
    // symbol casts two such readings ~3 px either side of the true centre, 6.3 px apart (just over mergeR = 6);
    // the 3 px one used to satisfy the consensus skip below, so the median hypothesis, which scores 1.0 at base
    // tolerance, was never tried. Widened-only readings neither block the consensus nor outlive it.
    const widenedOnly = (s: Scored): boolean =>
      !!s.transform && s.transform.tol_px > tol && (s.baseScore ?? s.score) < scoreHigh;
    const visited = new Set<number>();
    for (let root = 0; root < preliminary.length; root++) {
      if (visited.has(root)) continue;
      // Fixed-radius around the best remaining reading, not transitive
      // connectivity: a chain of unrelated low-score plan marks must not walk
      // the cluster across a dense room.
      const cluster: Scored[] = [preliminary[root]];
      visited.add(root);
      for (let j = root + 1; j < preliminary.length; j++) {
        if (visited.has(j)) continue;
        if (Math.hypot(preliminary[root].at[0] - preliminary[j].at[0], preliminary[root].at[1] - preliminary[j].at[1]) <= suppressR) {
          visited.add(j); cluster.push(preliminary[j]);
        }
      }
      if (cluster.length < 2) continue;
      const xs = cluster.map((s) => s.at[0]).sort((a, b) => a - b);
      const ys = cluster.map((s) => s.at[1]).sort((a, b) => a - b);
      const mid = (a: number[]): number => a.length % 2 ? a[a.length >> 1] : (a[a.length / 2 - 1] + a[a.length / 2]) / 2;
      const tx = mid(xs), ty = mid(ys);
      if (cluster.some((s) => !widenedOnly(s) && Math.hypot(s.at[0] - tx, s.at[1] - ty) <= mergeR)) continue;
      let best: Scored | null = null;
      // Only the ORIGINAL rigid symmetry group here, not every Phase 2 voted
      // continuous rotation — this hypothesis test's own cost stays exactly
      // what it was before that feature existed (see rigidXformCount).
      for (let xi = 0; xi < rigidXformCount; xi++) {
        const score = scoreAt(xforms[xi].m, tx, ty);
        if (score < proposalFloor) continue;
        const row: Scored = { at: [tx, ty], score, rotation: xforms[xi].rotation, mirrored: xforms[xi].mirrored, xf: xi };
        if (!best || row.score > best.score || (row.score === best.score && row.xf < best.xf)) best = row;
      }
      if (best) {
        consensus.push(best);
        // a consensus that clears scoreHigh supersedes the cluster's widened-only readings (#738); below it, nothing
        if (best.score >= scoreHigh) for (const s of cluster) if (widenedOnly(s)) superseded.add(s);
      }
    }
    const kept = mergeProposals([...preliminary.filter((s) => !superseded.has(s)), ...consensus], mergeR).filter((s) => s.score >= scoreLow);
    return ex ? kept.filter((s) => Math.hypot(s.at[0] - ex[0], s.at[1] - ex[1]) > suppressR) : kept;
  };
  const away = placementSurvivors(scored);
  const rigidAway = affineOn ? placementSurvivors(rigidScored) : null;

  // one physical spot per entry, seed shadow excluded, reading order — the
  // same treatment matches and withheld get, so the numbers are comparable
  const lumRejectedAt: Point[] = [];
  for (const p of lumOut) {
    if (ex && Math.hypot(p[0] - ex[0], p[1] - ex[1]) <= suppressR) continue;
    if (lumRejectedAt.some((q) => Math.hypot(q[0] - p[0], q[1] - p[1]) <= mergeR)) continue;
    lumRejectedAt.push([Math.round(p[0] * 10) / 10, Math.round(p[1] * 10) / 10]);
  }
  lumRejectedAt.sort((a, b) => a[1] - b[1] || a[0] - b[0]);

  // ── 4b. counter-examples (#259) ───────────────────────────────────────────
  // Read each negative rect once, then test every surviving placement against
  // it. Rejection is disclosed, never silent: a placement that the geometry
  // accepted and a negative refused is the most interesting thing the sweep
  // has to say.
  // A counter-example's discriminating linework is expressed in the POSITIVE's
  // canonical frame — but a symbol that maps onto ITSELF under a rotation or a
  // mirror has no single canonical frame, and the transform a match reports is
  // then arbitrary among its equivalents (the merge keeps the earliest on a
  // tie). A square seed is the extreme case: eight transforms, one shape. So
  // the negative is tested under every transform that maps the SEED onto
  // itself, and the best reading wins. Without this, a rotated instance of the
  // very thing you excluded comes back counted, which is the same miscount the
  // issue is about, wearing a different hat.
  const selfSym: Array<[number, number, number, number]> = [];
  {
    const relPts = rel.map((r) => [r[0], r[1], r[2], r[3], r[4]] as const);
    const hasSeg = (ax: number, ay: number, bx: number, by: number): boolean =>
      relPts.some((q) =>
        (Math.hypot(q[0] - ax, q[1] - ay) <= tol && Math.hypot(q[2] - bx, q[3] - by) <= tol)
        || (Math.hypot(q[2] - ax, q[3] - ay) <= tol && Math.hypot(q[0] - bx, q[1] - by) <= tol));
    for (const xf of xforms) {
      let same = true;
      for (const r of relPts) {
        const a = apply(xf.m, r[0], r[1]);
        const b = apply(xf.m, r[2], r[3]);
        if (!hasSeg(a[0], a[1], b[0], b[1])) { same = false; break; }
      }
      if (same) selfSym.push(xf.m);
    }
    if (!selfSym.length) selfSym.push([1, 0, 0, 1]);
  }

  const negRects = opts.exclude || [];
  const negatives: Array<SymbolNegative | null> = opts.negatives
    ? opts.negatives.map((neg) => (scale === 1 ? neg : scaleNegative(neg, scale)))
    : negRects.map((r) => buildNegative(fp, segs, r, { ...opts, exclude: undefined, negatives: undefined }));
  const liveNegs = negatives.filter((neg): neg is SymbolNegative => !!neg);
  const needsBody = liveNegs.some((neg) => neg.mode === "crossing");
  const crossingBody = needsBody ? new BodyGrid(segs, Math.max(32, fpS.footprint)) : null;
  // how much of a negative's discriminating linework is present at a placement
  const evidenceOne = (neg: SymbolNegative, m: [number, number, number, number], tx: number, ty: number): number => {
    let found = 0;
    for (const r of neg.rel) {
      const a = apply(m, r[0], r[1]);
      const b = apply(m, r[2], r[3]);
      const ax = a[0] + tx, ay = a[1] + ty, bx = b[0] + tx, by = b[1] + ty;
      if (neg.mode === "shape") {
        // the extra mark itself, endpoint-matched exactly like the positive
        let hit = false;
        for (const j of grid.near(ax, ay, scratch)) {
          const px = segs[j * 4], py = segs[j * 4 + 1], qx = segs[j * 4 + 2], qy = segs[j * 4 + 3];
          if ((near(px, py, ax, ay) && near(qx, qy, bx, by)) || (near(qx, qy, ax, ay) && near(px, py, bx, by))) { hit = true; break; }
        }
        if (hit) found += r[4];
      } else {
        // the line that passes through: present when ONE sheet segment covers
        // the whole chord. A broken line — the fixture drawn over the grid —
        // has no such segment, which is the whole discriminator.
        let covered = false;
        for (const j of crossingBody!.near((ax + bx) / 2, (ay + by) / 2)) {
          const px = segs[j * 4], py = segs[j * 4 + 1], qx = segs[j * 4 + 2], qy = segs[j * 4 + 3];
          if (distToSeg(ax, ay, px, py, qx, qy) <= tol && distToSeg(bx, by, px, py, qx, qy) <= tol) { covered = true; break; }
        }
        if (covered) found += r[4];
      }
    }
    return neg.totalLen ? found / neg.totalLen : 0;
  };
  /** The best reading across the seed's own symmetry group (see selfSym). */
  const evidenceAt = (neg: SymbolNegative, m: [number, number, number, number], tx: number, ty: number): number => {
    let best = 0;
    for (const t of selfSym) {
      best = Math.max(best, evidenceOne(neg, compose(m, t), tx, ty));
      if (best >= 1) break;
    }
    return best;
  };
  // docs/SYMBOL-SWEEP-CLEAN-CORPUS-GOAL.md Phase E follow-up — every
  // candidate's own `.at` (`s.at`/`sc.at`, everywhere above and below) is
  // the fitted transform's translation, which maps `rel`'s own origin:
  // `fp.center`. `fp.center` is the FILTERED (textBoxMask/dropGlyphClusters)
  // centroid, deliberately — see `SymbolFingerprint.rawCenter`'s own doc
  // comment — so dropped ink cannot skew the SHAPE used for correspondence.
  // But that leaves every candidate's DISCLOSED position anchored to the
  // filtered centroid too, while ground truth (and the seed's own reported
  // position — `sweepLabels`/`session.ts` already use `fp.rawCenter` for
  // exactly this reason) is authored against the symbol's real, full-body
  // visual center. Confirmed on real corpus data (case 38's 1001-segment
  // pump assembly): a match landed 2.22px off — just past a 2px tolerance —
  // purely from this centroid offset, never a genuine localization error.
  // The fix carries the SAME fixed offset (rawCenter − center, in the
  // seed's own pre-transform frame) through each candidate's own fitted
  // rotation/scale and adds it to that candidate's translation — there is
  // no independent "raw" correspondence to re-derive per candidate, so this
  // is the best available estimate of where the symbol's full-body center
  // would sit. A no-op whenever nothing was filtered: `rawCenter === center`
  // exactly whenever `droppedGlyphSegments` is unset, so every pre-Phase-E
  // behavior (and every internal distance/suppression check below, which
  // deliberately keeps using the UNCORRECTED `s.at`/`sc.at` for self-
  // consistency within the filtered frame) is byte-for-byte unaffected.
  const centerOffset: Point = [fp.rawCenter[0] - fp.center[0], fp.rawCenter[1] - fp.center[1]];
  const hasCenterOffset = centerOffset[0] !== 0 || centerOffset[1] !== 0;
  const disclosedAt = (s: { at: Point; xf: number; mAt?: [number, number, number, number] }): Point => {
    if (!hasCenterOffset) return s.at;
    const m = s.mAt ?? xforms[s.xf].m;
    const d = apply(m, centerOffset[0], centerOffset[1]);
    return [s.at[0] + d[0], s.at[1] + d[1]];
  };
  const applyNegatives = (input: Scored[]): { survivors: Scored[]; rejected: SweepRejected[] } => {
    const rejected: SweepRejected[] = [];
    const survivors: Scored[] = [];
    for (const sc of input) {
      let killed: { by: number; neg: SymbolNegative; ev: number } | null = null;
      for (let bi = 0; bi < negatives.length; bi++) {
        const neg = negatives[bi];
        if (!neg) continue;
        // §3 Phase 1 step 4 — a refined placement's counter-example evidence
        // is read under the FITTED matrix, not the nearest rigid one: the
        // negative's canonical-frame linework must land where the placement
        // actually is, and for a refined row that is `mAt`, not `xforms[xf]`.
        const ev = evidenceAt(neg, sc.mAt ?? xforms[sc.xf].m, sc.at[0], sc.at[1]);
        if (ev >= EXCLUDE_EVIDENCE_BAR && (!killed || ev > killed.ev)) killed = { by: bi, neg, ev };
      }
      if (killed) {
        const at = disclosedAt(sc);
        rejected.push({
          at: [Math.round(at[0] * 10) / 10, Math.round(at[1] * 10) / 10] as Point,
          score: Math.round(sc.score * 1000) / 1000,
          rotation: sc.rotation,
          mirrored: sc.mirrored,
          by: killed.by,
          mode: killed.neg.mode,
          evidence: Math.round(killed.ev * 1000) / 1000,
          reason: killed.neg.mode === "shape"
            ? `matched the seed at ${Math.round(sc.score * 100)}%, but ${Math.round(killed.ev * 100)}% of counter-example ${killed.by + 1}'s extra linework is here too — the negative explains this placement at least as well`
            : `matched the seed at ${Math.round(sc.score * 100)}%, but the line counter-example ${killed.by + 1} sits on runs through this placement UNBROKEN (${Math.round(killed.ev * 100)}% of it) — a real instance drawn over it would break it`,
        });
        continue;
      }
      survivors.push(sc);
    }
    return { survivors, rejected };
  };
  const { survivors, rejected } = applyNegatives(away);
  const rigidNegativeResult = rigidAway ? applyNegatives(rigidAway) : null;

  // ── 4c. precision (SWEEP_EXTRA_MAX): extra ink the seed lacks ──────────────
  // Only high-recall survivors need the check (it decides match vs withheld,
  // never resurrects a low scorer, and negatives have already had their say).
  // A sheet segment counts as EXTRA only if it sits FULLY inside the
  // placement's transformed seed bbox (pad tol) AND matches no transformed
  // seed segment: fully-inside excludes background runs crossing the symbol,
  // no-seed-match excludes coincident duplicate ink and abutting tiles.
  // Two modes (see SWEEP_EXTRA_MAX): DISCLOSURE by default — supersets match,
  // because #259's contained-seed workflow (seed a bare square every drain
  // CONTAINS, then exclude the decoys) depends on exactly that — with the
  // extra fraction named on any match past the bar. GUARD under variantGuard —
  // the whole-symbol workflow, where a superset is a mislabel suspect and
  // demotes to withheld. The guard stands down when counter-examples are in
  // play: bringing negatives IS taking manual control of variant
  // discrimination, and it is how a contained-seed caller who ALSO wants the
  // guard's semantics expresses which supersets they mean.
  const manual = (opts.exclude?.length ?? 0) + (opts.negatives?.length ?? 0) > 0;
  const extraBar = opts.extraMax ?? SWEEP_EXTRA_MAX;
  const guardOn = opts.variantGuard === true && !manual;
  const relBBoxByXf = new Map<number, [number, number, number, number]>();
  const relBBoxFor = (xi: number): [number, number, number, number] => {
    let bb = relBBoxByXf.get(xi);
    if (bb) return bb;
    const { m } = xforms[xi];
    bb = [Infinity, Infinity, -Infinity, -Infinity];
    for (const r of rel) {
      const a = apply(m, r[0], r[1]), b = apply(m, r[2], r[3]);
      bb[0] = Math.min(bb[0], a[0], b[0]); bb[1] = Math.min(bb[1], a[1], b[1]);
      bb[2] = Math.max(bb[2], a[0], b[0]); bb[3] = Math.max(bb[3], a[1], b[1]);
    }
    relBBoxByXf.set(xi, bb);
    return bb;
  };
  const relBBoxAt = (m: [number, number, number, number]): [number, number, number, number] => {
    const bb: [number, number, number, number] = [Infinity, Infinity, -Infinity, -Infinity];
    for (const r of rel) {
      const a = apply(m, r[0], r[1]), b = apply(m, r[2], r[3]);
      bb[0] = Math.min(bb[0], a[0], b[0]); bb[1] = Math.min(bb[1], a[1], b[1]);
      bb[2] = Math.max(bb[2], a[0], b[0]); bb[3] = Math.max(bb[3], a[1], b[1]);
    }
    return bb;
  };
  // A LINE DRAWN THROUGH an instance (the branch pipe through a sprinkler head, a wall, a duct side, a grid line) is
  // a stroke that continues straight on, joined end to end, past the placement's footprint: it is not the "extra
  // linework" of a richer variant — the seed drops such strokes too (fingerprintSymbol). 2026-10-22 corpus benchmark.
  const runScratch: number[] = [];
  const runsThrough = (j0: number, x0: number, y0: number, x1: number, y1: number): boolean => {
    const L0 = lengths[j0];
    if (L0 < 1) return false;
    const ux = (segs[j0 * 4 + 2] - segs[j0 * 4]) / L0, uy = (segs[j0 * 4 + 3] - segs[j0 * 4 + 1]) / L0;
    const ox = segs[j0 * 4], oy = segs[j0 * 4 + 1];
    const onLine = (x: number, y: number): boolean => Math.abs((x - ox) * uy - (y - oy) * ux) <= RUN_ON_OFFSET;
    const out = (x: number, y: number): boolean => x < x0 || x > x1 || y < y0 || y > y1;
    const seen = new Set<number>([j0]);
    const queue = [j0];
    while (queue.length && seen.size < 64) {
      const i = queue.pop()!;
      for (let e = 0; e < 2; e++) {
        const px = segs[i * 4 + 2 * e], py = segs[i * 4 + 2 * e + 1];
        for (const j of grid.near(px, py, runScratch)) {
          if (seen.has(j) || lengths[j] < 0.5) continue;
          const jx = (segs[j * 4 + 2] - segs[j * 4]) / lengths[j], jy = (segs[j * 4 + 3] - segs[j * 4 + 1]) / lengths[j];
          if (Math.abs(jx * ux + jy * uy) < RUN_ON_COS) continue;
          const ax = segs[j * 4], ay = segs[j * 4 + 1], bx = segs[j * 4 + 2], by = segs[j * 4 + 3];
          if (!(Math.hypot(ax - px, ay - py) <= RUN_ON_OFFSET || Math.hypot(bx - px, by - py) <= RUN_ON_OFFSET)) continue;
          if (!onLine(ax, ay) || !onLine(bx, by)) continue;
          if (out(ax, ay) || out(bx, by)) return true;
          seen.add(j); queue.push(j);
        }
      }
    }
    return false;
  };
  const extraFor = (s: Scored): number => {
    // A refined row's kept placement is the FITTED matrix, not the nearest
    // rigid one — using the rigid xf here would compute extra-ink against
    // linework the symbol isn't actually drawn over. relBBoxFor's per-xf
    // cache only applies to the 8 shared rigid matrices; a fitted matrix is
    // per-instance and computed fresh (cheap — one pass over `rel`).
    const m = s.mAt ?? xforms[s.xf].m;
    const bb = s.mAt ? relBBoxAt(s.mAt) : relBBoxFor(s.xf);
    // A refined placement is scored against its disclosed residual tolerance.
    // Rechecking its local ink at the smaller rigid tolerance falsely calls
    // the very endpoint jitter that the fit already explained "extra" (the
    // paired roof-drain corpus case reproduced this with a 100% fit). Use the
    // placement's actual tolerance for COVERAGE only; candidate proposal and
    // scoring remain at their existing tolerances, and genuinely distinct
    // linework farther away still contributes to the richer-variant guard.
    const placementTol = Math.max(tol, s.transform?.tol_px ?? tol);
    const placementTol2 = placementTol * placementTol;
    const nearPlacement = (x1: number, y1: number, x2: number, y2: number): boolean =>
      (x1 - x2) * (x1 - x2) + (y1 - y2) * (y1 - y2) <= placementTol2;
    const bx0 = bb[0] + s.at[0] - placementTol, by0 = bb[1] + s.at[1] - placementTol;
    const bx1 = bb[2] + s.at[0] + placementTol, by1 = bb[3] + s.at[1] + placementTol;
    const placed = rel.map((r) => {
      const a = apply(m, r[0], r[1]), b = apply(m, r[2], r[3]);
      return [a[0] + s.at[0], a[1] + s.at[1], b[0] + s.at[0], b[1] + s.at[1]] as const;
    });
    const candIdx: number[] = [];
    for (const j of grid.nearRect(bx0, by0, bx1, by1)) {
      const px = segs[j * 4], py = segs[j * 4 + 1], qx = segs[j * 4 + 2], qy = segs[j * 4 + 3];
      if (px < bx0 || px > bx1 || py < by0 || py > by1 || qx < bx0 || qx > bx1 || qy < by0 || qy > by1) continue;
      candIdx.push(j);
    }
    // Phase 4 of docs/SYMBOL-SWEEP-AFFINE-GOAL.md — a label or tag drawn near
    // a real instance is exploded text, not the symbol; an exploded-text
    // cluster in this local window never counts toward "extra linework",
    // covered or not (it is extremely unlikely to overlap `placed` anyway).
    let glyphMask: boolean[] | null = null;
    // Phase E of docs/SYMBOL-SWEEP-CLEAN-CORPUS-GOAL.md — the SHEET-side
    // counterpart of fingerprintSymbol's own text-layer exclusion: applies
    // unconditionally whenever `opts.textBoxes` is given, independent of
    // `dropGlyphOn`, for the same reason (an authoritative fact needs no
    // geometric heuristic to trust).
    let textMask: boolean[] | null = null;
    if ((dropGlyphOn || opts.textBoxes?.length) && candIdx.length) {
      const pts = candIdx.map((j) => [segs[j * 4], segs[j * 4 + 1], segs[j * 4 + 2], segs[j * 4 + 3]] as const);
      const localDiag = Math.max(bx1 - bx0, by1 - by0);
      if (opts.textBoxes?.length) textMask = textBoxMask(pts, opts.textBoxes, placementTol, localDiag);
      if (dropGlyphOn) glyphMask = glyphClusterMask(pts, placementTol, localDiag);
    }
    let extraLen = 0;
    const uncovered: number[] = [];
    for (let ci = 0; ci < candIdx.length; ci++) {
      if (glyphMask?.[ci] || textMask?.[ci]) continue;
      const j = candIdx[ci];
      if (isScreenSpeck(j)) continue;
      const px = segs[j * 4], py = segs[j * 4 + 1], qx = segs[j * 4 + 2], qy = segs[j * 4 + 3];
      let covered = false;
      for (const t of placed) {
        // Both endpoints on the placed seed segment's endpoints IS that
        // segment, whatever its angle: a 3 px arc chord with 0.8 px drafting
        // jitter swings tens of degrees, and gating it on direction counted a
        // jittered drain's own circle as "extra" ink. Direction only gates the
        // looser lies-along-it reading below.
        if ((nearPlacement(px, py, t[0], t[1]) && nearPlacement(qx, qy, t[2], t[3]))
          || (nearPlacement(qx, qy, t[0], t[1]) && nearPlacement(px, py, t[2], t[3]))) { covered = true; break; }
        const sdx = t[2] - t[0], sdy = t[3] - t[1], tdx = qx - px, tdy = qy - py;
        const sLen = Math.hypot(sdx, sdy), tLen = Math.hypot(tdx, tdy);
        if (!sLen || !tLen || Math.abs((sdx * tdx + sdy * tdy) / (sLen * tLen)) < angleCos) continue;
        if (distToSeg(px, py, t[0], t[1], t[2], t[3]) <= placementTol && distToSeg(qx, qy, t[0], t[1], t[2], t[3]) <= placementTol) { covered = true; break; }
      }
      if (!covered && sheetIsDash?.[j]) {
        // a sheet dash along the seed's dashed line, across one of its gaps (any dash phase)
        const along = [...placed.filter((_, k) => relDash[k]), ...relBridges.map((r) => {
          const a = apply(m, r[0], r[1]), b = apply(m, r[2], r[3]);
          return [a[0] + s.at[0], a[1] + s.at[1], b[0] + s.at[0], b[1] + s.at[1]] as const;
        })];
        const tdx = qx - px, tdy = qy - py, tLen = Math.hypot(tdx, tdy);
        const onLine = (x: number, y: number): boolean => along.some((t) => {
          const sdx = t[2] - t[0], sdy = t[3] - t[1], sLen = Math.hypot(sdx, sdy);
          return !!sLen && !!tLen && Math.abs((sdx * tdx + sdy * tdy) / (sLen * tLen)) >= angleCos
            && distToSeg(x, y, t[0], t[1], t[2], t[3]) <= placementTol;
        });
        covered = onLine(px, py) && onLine(qx, qy);
      }
      if (!covered && runsThrough(j, bx0, by0, bx1, by1)) covered = true;
      if (!covered) uncovered.push(j);
    }
    // CROSSING INK (owner decision 2026-11-21, electrical trade check on a real E-sheet): a richer variant's extra strokes
    // need not sit FULLY inside the seed's footprint. A quad receptacle is the duplex's circle and bars plus two crossing
    // bars that reach 1.4 pt past the duplex's box, and a systems device is an arc with a stem and ticks poking out of
    // it: both read as SURE duplexes (28 of 70 on E-104). A short stroke of the symbol's own scale (no longer than its
    // footprint) that crosses into the box, matches no seed stroke, and is not a line running through it (a wall, a
    // pipe) adds the part of it inside the box to the extra ink. Text and specks stay out, as above.
    let crossingLen = 0;
    {
      const fullyIn = new Set(candIdx);
      const maxLen = fpS.footprint;
      const clip = (ax: number, ay: number, cx: number, cy: number): [number, number, number, number] | null => {
        let t0 = 0, t1 = 1;
        const dx = cx - ax, dy = cy - ay;
        for (const [p, q] of [[-dx, ax - bx0], [dx, bx1 - ax], [-dy, ay - by0], [dy, by1 - ay]] as const) {
          if (p === 0) { if (q < 0) return null; continue; }
          const r = q / p;
          if (p < 0) { if (r > t1) return null; if (r > t0) t0 = r; } else { if (r < t0) return null; if (r < t1) t1 = r; }
        }
        return [ax + t0 * dx, ay + t0 * dy, ax + t1 * dx, ay + t1 * dy];
      };
      const crossing: number[] = [];
      const parts: [number, number, number, number][] = [];
      for (const j of grid.nearRect(bx0, by0, bx1, by1)) {
        if (fullyIn.has(j) || lengths[j] > maxLen || lengths[j] < 0.5 || isScreenSpeck(j)) continue;
        const part = clip(segs[j * 4], segs[j * 4 + 1], segs[j * 4 + 2], segs[j * 4 + 3]);
        if (!part || Math.hypot(part[2] - part[0], part[3] - part[1]) < placementTol) continue;
        // the variant's own stroke overhangs the box a little (a quad's crossing bars: 1.4 pt); a neighbour's edge or a
        // line the symbol sits on lies mostly outside it, and is the drawing around the symbol, not its content
        if (lengths[j] - Math.hypot(part[2] - part[0], part[3] - part[1]) > CROSSING_OVERHANG_MAX * fpS.footprint) continue;
        const [px, py, qx, qy] = part;
        const tdx = qx - px, tdy = qy - py, tLen = Math.hypot(tdx, tdy);
        const covered = placed.some((t) => {
          const sdx = t[2] - t[0], sdy = t[3] - t[1], sLen = Math.hypot(sdx, sdy);
          return !!sLen && Math.abs((sdx * tdx + sdy * tdy) / (sLen * tLen)) >= angleCos
            && distToSeg(px, py, t[0], t[1], t[2], t[3]) <= placementTol && distToSeg(qx, qy, t[0], t[1], t[2], t[3]) <= placementTol;
        });
        if (covered || runsThrough(j, bx0, by0, bx1, by1)) continue;
        // a variant's own stroke ends free past the box (the quad's bars); a stroke whose outside end joins more ink out
        // there is the edge of a neighbour drawn against the symbol (a systems box stacked on another), not its content
        let joined = false;
        for (let e = 0; e < 2 && !joined; e++) {
          const ex = segs[j * 4 + 2 * e], ey = segs[j * 4 + 2 * e + 1];
          if (ex >= bx0 && ex <= bx1 && ey >= by0 && ey <= by1) continue;
          for (const k of grid.near(ex, ey, runScratch)) {
            if (k === j || lengths[k] < 0.5) continue;
            const ax = segs[k * 4], ay = segs[k * 4 + 1], cx = segs[k * 4 + 2], cy = segs[k * 4 + 3];
            const touches = nearPlacement(ax, ay, ex, ey) || nearPlacement(cx, cy, ex, ey);
            const outside = ax < bx0 || ax > bx1 || ay < by0 || ay > by1 || cx < bx0 || cx > bx1 || cy < by0 || cy > by1;
            if (touches && outside) { joined = true; break; }
          }
        }
        if (joined) continue;
        crossing.push(j); parts.push(part);
      }
      if (crossing.length) {
        const pts = crossing.map((j) => [segs[j * 4], segs[j * 4 + 1], segs[j * 4 + 2], segs[j * 4 + 3]] as const);
        const localDiag = Math.max(bx1 - bx0, by1 - by0);
        const tm = opts.textBoxes?.length ? textBoxMask(pts, opts.textBoxes, placementTol, localDiag) : null;
        const gm = dropGlyphOn ? glyphClusterMask(pts, placementTol, localDiag) : null;
        parts.forEach((pt, k) => { if (!(tm?.[k] || gm?.[k])) crossingLen += Math.hypot(pt[2] - pt[0], pt[3] - pt[1]); });
      }
    }
    // ATTACHED LINEWORK (2026-10-22 corpus benchmark): uncovered ink joined, through other uncovered ink, to a stroke
    // that leaves the footprint is the drawing the instance sits on — a pipe ending in a cap at a sprinkler head, a
    // neighbour's box touching an outlet, a wall return — not a richer variant's own content. The walk never passes
    // through the symbol's matched strokes, so a variant's extra stroke on its outline still counts.
    const U = new Set(uncovered);
    const outsideBox = (k: number): boolean => {
      const ax = segs[k * 4], ay = segs[k * 4 + 1], cx = segs[k * 4 + 2], cy = segs[k * 4 + 3];
      return ax < bx0 || ax > bx1 || ay < by0 || ay > by1 || cx < bx0 || cx > bx1 || cy < by0 || cy > by1;
    };
    const attached = new Set<number>(), cleared = new Set<number>();
    for (const j0 of uncovered) {
      if (attached.has(j0) || cleared.has(j0)) continue;
      const comp = [j0], seen = new Set<number>([j0]);
      let hit = false;
      for (let qi = 0; qi < comp.length && comp.length < 200; qi++) {
        const i = comp[qi];
        for (let e = 0; e < 2; e++) {
          const px = segs[i * 4 + 2 * e], py = segs[i * 4 + 2 * e + 1];
          for (const k of grid.near(px, py, runScratch)) {
            if (seen.has(k)) continue;
            const ax = segs[k * 4], ay = segs[k * 4 + 1], cx = segs[k * 4 + 2], cy = segs[k * 4 + 3];
            if (!(nearPlacement(ax, ay, px, py) || nearPlacement(cx, cy, px, py))) continue;
            if (outsideBox(k)) { hit = true; continue; }
            if (U.has(k)) { seen.add(k); comp.push(k); }
          }
        }
      }
      for (const k of comp) (hit ? attached : cleared).add(k);
    }
    // ...within reason: a spot where attached ink outweighs ATTACH_EXCUSE_MAX of the symbol is clutter (a valve stack
    // whose crossing pipes happen to draw the seed's square), and all of it counts
    let attachedLen = 0;
    for (const j of attached) attachedLen += segLen(segs, j);
    const excuse = attachedLen <= ATTACH_EXCUSE_MAX * totalLen;
    for (const j of uncovered) if (!(excuse && attached.has(j))) extraLen += segLen(segs, j);
    return (extraLen + crossingLen) / totalLen;
  };
  const pct = (v: number): number => Math.round(v * 1000) / 1000;
  const row = (s: Scored): SweepMatch => {
    const at = disclosedAt(s);
    return {
      at: [Math.round(at[0] * 10) / 10, Math.round(at[1] * 10) / 10] as Point,
      score: pct(s.score),
      rotation: s.rotation,
      mirrored: s.mirrored,
      ...(s.transform ? { transform: s.transform } : {}),
    };
  };
  const order = (a: SweepMatch, b: SweepMatch): number =>
    a.at[1] - b.at[1] || a.at[0] - b.at[0] || a.rotation - b.rotation || Number(a.mirrored) - Number(b.mirrored);
  const classifySurvivors = (input: Scored[]): { matches: SweepMatch[]; withheld: SweepWithheld[] } => {
    const extraOf = new Map<Scored, number>();
    for (const s of input) if (s.score >= scoreHigh) extraOf.set(s, extraFor(s));

    // Physical-plausibility check for a refined placement that only clears
    // scoreHigh under the widened tolerance (docs/SYMBOL-SWEEP-AFFINE-GOAL.md's
    // Findings, 2026-09-11: Root Cause #1). Two genuinely distinct instances of
    // the SAME symbol cannot sit within half the symbol's own bbox diagonal of
    // each other without physically overlapping — the exact principle already
    // stated and used above for shadow suppression (`suppressR`).
    const densitySuspect = new Set<Scored>();
    for (const s of input) {
      if (!(s.transform && s.transform.tol_px > tol && s.score >= scoreHigh && !s.boundsFailed)) continue;
      for (const other of input) {
        if (other === s || other.score < scoreHigh || other.boundsFailed) continue;
        if (Math.hypot(other.at[0] - s.at[0], other.at[1] - s.at[1]) <= suppressR) { densitySuspect.add(s); break; }
      }
    }

    const matches: SweepMatch[] = [];
    const withheld: SweepWithheld[] = [];
    const toleranceOnly = (s: Scored): boolean => {
      if (!s.transform || s.transform.tol_px <= tol || (s.baseScore ?? s.score) >= scoreHigh) return false;
      // SIZE-RELATIVE JITTER (2026-10-22, Reid Hall A101): drafting jitter scales with the symbol. A chair placed by
      // hand around a rotated table fits a 111 px seed at 1.8 px RMS — 97% at ±5.5 px, 88% at the base ±2 px — and
      // every one of the 15 came back a question. A widened tolerance within RELATIVE_JITTER of the symbol's own size,
      // with the base fit still RELATIVE_JITTER_BASE, is the same symbol; small symbols (a 30 px receptacle allows
      // 1.5 px, under the base) never qualify, so a small variant's detail can never hide in the widening.
      if (s.transform.tol_px <= RELATIVE_JITTER * fpS.footprint && (s.baseScore ?? 0) >= RELATIVE_JITTER_BASE) return false;
      // Upstream #765: a fit the stretch only explains under the widened tolerance is not explained by it. The stretch
      // exemption below needs the same base fit as the jitter one: a copy missing a nested outline fit its outer
      // outline alone at 1.16x, 100% at the widened 6 px and 52% at the base 2 px, and passed as a match.
      if ((s.baseScore ?? 0) < RELATIVE_JITTER_BASE) return true;
      const angleDeltaDeg = Math.abs((((s.transform.rotation_deg - s.rotation + 180) % 360) + 360) % 360 - 180);
      // A materially rotated/stretched fit may legitimately need more room
      // for export jitter (the isolated 3° positive fixture is the boundary
      // control). Near the originating rigid matrix, however, widening—not
      // transformation—is what changed the verdict.
      return angleDeltaDeg <= 2
        && Math.abs(s.transform.scale_x - 1) <= 0.05
        && Math.abs(s.transform.scale_y - 1) <= 0.05
        && Math.abs(s.transform.shear_deg) <= 2
        && s.transform.mirrored === s.mirrored;
    };
    const automaticAffineExtraBar = Math.max(0.5, 1.5 * extraBar);
    const richerAffineVariant = (s: Scored): boolean =>
      !!s.transform && !manual && (extraOf.get(s) ?? 0) > automaticAffineExtraBar;
    const looseFit = (s: Scored): boolean =>
      !!s.transform && s.transform.tol_px > tol && (s.baseScore ?? s.score) < scoreHigh
      && s.transform.rms_px > Math.max(tol, RELATIVE_RMS * fpS.footprint);
    const isMatch = (s: Scored): boolean =>
      s.score >= scoreHigh
      && !s.boundsFailed
      && !looseFit(s)
      && !densitySuspect.has(s)
      && !toleranceOnly(s)
      && !richerAffineVariant(s)
      && (!guardOn || (extraOf.get(s) ?? 0) <= extraBar);
    for (const s of input) {
      if (!isMatch(s)) continue;
      const ev = extraOf.get(s) ?? 0;
      // disclosure: a match carrying substantial extra ink is a variant SUSPECT
      // — named on the row so it is looked at first, never hidden in the count
      matches.push(ev > extraBar ? { ...row(s), extra: pct(ev) } : row(s));
    }
    for (const s of input) {
      if (isMatch(s)) continue;
      // A density-suspect row is ALWAYS within suppressR of the accepted match
      // that made it suspect (that's the condition), so it must be disclosed
      // here, before the general "shadow of an already-counted match" skip.
      if (densitySuspect.has(s)) {
        const t = s.transform!;
        withheld.push({
          ...row(s),
          hold: "density",
          reason: `matches ${Math.round(s.score * 100)}% of the seed only under a widened tolerance (±${t.tol_px} px vs the base ±${tol} px, fitted at ${t.rotation_deg}° / ${t.scale_x}×,${t.scale_y}×) AND sits within one symbol's own footprint (${Math.round(suppressR)} px) of another accepted match — two genuine instances of the same symbol cannot be this close without overlapping. This reads as noise from the same contaminated area, not a second real instance; view_sheet here and confirm before counting either reading`,
        });
        continue;
      }
      if (matches.some((m) => Math.hypot(m.at[0] - s.at[0], m.at[1] - s.at[1]) <= suppressR)) continue;
      if (s.boundsFailed && s.transform) {
        const t = s.transform;
        // distortion past ~2x / ~0.47x on an axis is never the symbol (2026-10-22 corpus benchmark: 0 of 61 such
        // questions were real instances) — not asked about
        if (Math.max(Math.abs(Math.log(Math.abs(t.scale_x) || 1)), Math.abs(Math.log(Math.abs(t.scale_y) || 1))) > STRETCH_NEVER) continue;
        withheld.push({
          ...row(s),
          hold: "bounds",
          reason: `matches ${Math.round(s.score * 100)}% of the seed under a ${t.scale_x}× / ${t.scale_y}× stretch and ${t.shear_deg}° shear (bar ${affineBounds.maxStretch}× / ${affineBounds.maxShearDeg}°) — that much distortion may be a different device drawn to look alike; view_sheet here and confirm, or raise affine.max_stretch if this drawing set genuinely stretches its symbols`,
        });
        continue;
      }
      if (looseFit(s) && s.transform) {
        const t = s.transform;
        withheld.push({
          ...row(s),
          reason: `matches ${Math.round(s.score * 100)}% only under a tolerance widened to ±${t.tol_px} px, and the fit is loose (${t.rms_px} px RMS against ±${Math.round(Math.max(tol, RELATIVE_RMS * fpS.footprint) * 10) / 10} px for a symbol this size) — linework that roughly traces the seed's outline, not a drawn instance of it; look before counting it`,
        });
        continue;
      }
      if (toleranceOnly(s) && s.transform) {
        const t = s.transform;
        withheld.push({
          ...row(s),
          reason: `matches ${Math.round(s.score * 100)}% only after widening endpoint tolerance to ±${t.tol_px} px; the fitted transform reproduces ${Math.round((s.baseScore ?? 0) * 100)}% at the stated base ±${tol} px — useful discovery evidence, but not an autonomous count without a corroborating drawing tag`,
        });
        continue;
      }
      if (s.score >= scoreHigh) {
        const ev = extraOf.get(s) ?? 0;
        withheld.push({
          ...row(s), extra: pct(ev),
          reason: s.transform && ev > automaticAffineExtraBar
            ? `reproduces ${Math.round(s.score * 100)}% of the seed only after affine refinement and carries ~${Math.round(ev * 100)}% extra linework the seed lacks (automatic affine bar ${Math.round(automaticAffineExtraBar * 100)}%) — a changed/richer assembly is review evidence, not an autonomous count; look before accepting it or provide a counter-example to state the intended variant`
            : `reproduces ${Math.round(s.score * 100)}% of the seed but carries ~${Math.round(ev * 100)}% extra linework the seed lacks (bar ${Math.round(extraBar * 100)}%) — under variant_guard a richer variant (a different grille/register/fixture type) is a question, not a count; look before counting it. If you meant to seed a contained sub-shape and count the richer symbols, drop variant_guard or pass a counter-example around the variant you DON'T mean`,
        });
        continue;
      }
      const detail: number[] = [];
      scoreAt(s.mAt ?? xforms[s.xf].m, s.at[0], s.at[1], undefined, detail);
      const orientationOf = (ax: number, ay: number, bx: number, by: number): "horizontal" | "vertical" | "diagonal" => {
        const angDeg = (undirectedAngle(by - ay, bx - ax) * 180) / Math.PI;
        if (Math.min(angDeg, Math.abs(180 - angDeg)) <= 5) return "horizontal";
        if (Math.abs(angDeg - 90) <= 5) return "vertical";
        return "diagonal";
      };
      const missing = rel
        .map((r, k) => ({ ax: r[0], ay: r[1], bx: r[2], by: r[3], len: r[4], frac: detail[k] ?? 0 }))
        .filter((x) => x.frac < 0.5)
        .sort((a, b) => b.len - a.len || b.frac - a.frac)
        .slice(0, 3);
      // A WHOLE PART ABSENT (2026-10-22 corpus benchmark): an empty ceiling-grid tile is a 2x2 fixture's square
      // without its lamp, a bare box a WAP without its body — 889 such "questions" on one RCP. A seed of two or more
      // separate parts whose near-miss lacks an entire part carrying PART_ABSENT_SHARE of the ink is another
      // object, not an overlapped instance: it is not asked about.
      if (seedParts.count >= 2) {
        const got = new Float64Array(seedParts.count), all = new Float64Array(seedParts.count);
        rel.forEach((r, k) => { all[seedParts.of[k]] += r[4]; got[seedParts.of[k]] += r[4] * (detail[k] ?? 0); });
        let absent = false;
        for (let c = 0; c < seedParts.count; c++) if (all[c] >= PART_ABSENT_SHARE * totalLen && got[c] < 0.25 * all[c]) absent = true;
        if (absent) continue;
      }
      const missingPct = Math.max(0, 100 - Math.round(s.score * 100));
      const missingText = missing.length
        ? `; missing ${missing.map((x) => `the ${Math.round(x.len)} px ${orientationOf(x.ax, x.ay, x.bx, x.by)}`).join(" and ")} (${missingPct}% of linework)`
        : "";
      withheld.push({ ...row(s), reason: `matched ${Math.round(s.score * 100)}% of the seed's linework (commit bar ${Math.round(scoreHigh * 100)}%)${missingText} — likely a variant or an overlapped instance; look before counting it` });
    }
    // Final accepted placements only: changing the discovery merge radius
    // would also change consensus hypotheses and introduce new candidates.
    // ITD M1.0 has two same-fixture readings 7 px apart at base tol=2.
    const finalRadius = placementMergeRadius(fpS.rel, tol, affineOn);
    const uniqueMatches: SweepMatch[] = [];
    for (const match of [...matches].sort((a,b)=>b.score-a.score || a.rotation-b.rotation)) {
      if (!uniqueMatches.some(other=>Math.hypot(other.at[0]-match.at[0],other.at[1]-match.at[1])<=finalRadius)) uniqueMatches.push(match);
    }
    uniqueMatches.sort(order);
    withheld.sort(order);
    return { matches:uniqueMatches, withheld };
  };
  const classified = classifySurvivors(survivors);
  // LETTERING IS NOT A SYMBOL (2026-10-22). A placement centred inside a text-layer box that is wider than the
  // symbol, or whose letters stand LETTERING_HEIGHT of the symbol tall, is lettering: USDA E-101's keyed notes are
  // drawn as filled glyph outlines (a filled "O" reads as a ceiling receptacle), and its "C4" fixture tags put a
  // stroked C where a circle is looked for — 132 review questions on one sheet, all lettering. The seed's own
  // lettering (a "J" inside a box) is exempt at its own size. Never a silent drop: listed in rejected.
  const letterBoxes = opts.textBoxes || [];
  const ownLabel = fpS.labelH ? fpS.labelH * 1.3 : 0;
  const lettering = (at: Point): boolean => {
    for (const b of letterBoxes) {
      const pad = 0.15 * (b[3] - b[1]);
      if (at[0] < b[0] - pad || at[0] > b[2] + pad || at[1] < b[1] - pad || at[1] > b[3] + pad) continue;
      const h = b[3] - b[1], w = b[2] - b[0];
      if (ownLabel && h <= ownLabel) continue;
      if (w >= LETTERING_WIDTH * fpS.footprint || h >= LETTERING_HEIGHT * fpS.footprint) return true;
    }
    return false;
  };
  const letterRejects: SweepRejected[] = [];
  const keepOff = <T extends SweepMatch>(list: T[]): T[] => list.filter((m) => {
    if (!letterBoxes.length || !lettering(m.at)) return true;
    letterRejects.push({ at: m.at, score: m.score, rotation: m.rotation, mirrored: m.mirrored, by: -1, mode: "lettering",
      evidence: 1, reason: "centred on text-layer lettering (a word wider than the symbol, or letters as tall as it) — not a symbol" });
    return false;
  });
  const matches = keepOff(classified.matches);
  const withheld = keepOff(classified.withheld);
  rejected.push(...letterRejects);
  const rigidBaseline = rigidNegativeResult ? {
    ...classifySurvivors(rigidNegativeResult.survivors),
    rejected: rigidNegativeResult.rejected.sort(order),
  } : null;
  rejected.sort(order);

  return {
    matches,
    withheld,
    ...(rigidBaseline ? { rigid_baseline: rigidBaseline } : {}),
    rejected,
    ...(negatives.length ? { negatives: negatives.map((neg) => (neg ? { mode: neg.mode, segments: neg.rel.length, center: neg.center } : null)) } : {}),
    candidates: { considered, dropped },
    complete: dropped === 0,
    ...(lumGate ? { lum_gate: {
      tol: lumTol as number,
      seed_lum: [...new Set(fpS.lum as number[])].sort((a, b) => a - b),
      rejected: lumRejectedAt.length,
      at: lumRejectedAt,
    } } : {}),
    ...(scale === 1 ? {} : {
      scaled: {
        ratio: Math.round(scale * 1e6) / 1e6,
        segments: fpS.segments,
        sub_pixel_dropped: fpS.subPixelDropped ?? 0,
        footprint_px: Math.round(fpS.footprint * 10) / 10,
        tol_px: Math.round(tol * 100) / 100,
      },
    }),
  };
}

/** The one-sheet sweep, unchanged: fingerprint the marquee, match the same
 * sheet, suppress the seed's own location. */
export function sweepSymbols(segs: number[], seedRect: [Point, Point], opts: SweepOptions = {}): SweepResult {
  // docs/SYMBOL-SWEEP-CLEAN-CORPUS-GOAL.md Phase E — `textBoxes` threaded
  // into the SEED-side fingerprint too, not just the sheet-side match below,
  // so a caller's text layer excludes tag strokes from the seed's own `rel`
  // the same way an external fingerprintSymbol({textBoxes}) call would.
  // `dropGlyphClusters` is deliberately NOT threaded here (pre-existing
  // behavior, unchanged) — this helper's own seed is always geometry-only
  // unless a caller builds its own fingerprint and calls matchSymbol
  // directly, same as before this phase.
  const fp = fingerprintSymbol(segs, seedRect, opts.lum, { textBoxes: opts.textBoxes, meta: opts.meta });
  const m = matchSymbol(fp, segs, { ...opts, excludeCenter: fp.center });
  return {
    seed: {
      segments: fp.segments,
      // The disclosed/label anchor is the full marquee's visual center; the
      // filtered center remains the internal correspondence origin and the
      // excludeCenter used above. This mirrors Session.symbolSweep exactly.
      center: [Math.round(fp.rawCenter[0] * 10) / 10, Math.round(fp.rawCenter[1] * 10) / 10],
      length_px: Math.round(fp.totalLen * 10) / 10,
      ...(fp.cropped ? { cropped: fp.cropped } : {}),
    },
    matches: m.matches,
    withheld: m.withheld,
    ...(m.rigid_baseline ? { rigid_baseline: m.rigid_baseline } : {}),
    rejected: m.rejected,
    ...(m.negatives ? { negatives: m.negatives } : {}),
    candidates: m.candidates,
    complete: m.complete,
    ...(m.lum_gate ? { lum_gate: m.lum_gate } : {}),
  };
}

// ── reference-shape-seeded matching (maturity plan Phase 2, #HVAC-3) ──────
// Every match above needs a human (or agent) to marquee ONE real instance
// first, every time, on every sheet. This is the missing "propose a
// hypothesis without a seed" path — for symbols whose SHAPE is standardized
// enough across real firms' drawings to be worth a small hand-authored
// reference fingerprint (see web/src/lib/hvacRefShapes.ts for the actual
// shapes and the real corpus evidence behind each one; this module stays
// domain-agnostic, same as fingerprintSymbol/matchSymbol above — it works
// for any reference shape, HVAC or not).
//
// Scale is the real design problem a reference shape has that a marqueed
// seed never does: a seed comes from the SAME sheet it searches (or a
// stated seed/target upp ratio, #186 above), but a hand-authored reference
// shape has no sheet of its own. The established, already-tested precedent
// (sweepRatio: seed.upp / target.upp — a symbol's PIXEL size scales with
// the sheet's own real-world scale, not printed-page-size-invariant) is
// reused here, not re-decided: a reference shape states its own notional
// real-world size (inches), and the caller supplies the TARGET sheet's own
// committed upp (feet per image px) to convert it into that sheet's actual
// pixel space before fingerprinting — never guessed, never searched across
// scales. No committed scale on the target, no match attempt: refused with
// a named reason, the same discipline every scale-dependent tool in this
// codebase already holds to.
export interface RefShape {
  /** Human name — carried straight through as the result's own label. */
  name: string;
  /** Segments in real-world INCHES (a notional reference size for this
   * symbol family — flat [ax,ay,bx,by, ...], the same layout `segs` always
   * uses elsewhere in this module), NOT image px. Converted to the target
   * sheet's own px space using its committed upp before matching. */
  segsIn: number[];
}

export interface LibraryMatch {
  name: string;
  result: SymbolMatchResult;
}

/** Every reference shape in `library`, matched against `segs` — the target
 * sheet's own vector geometry, in that sheet's own image px. `targetUpp` is
 * the target sheet's committed feet-per-px (ctx.uppFor's own convention);
 * null/undefined REFUSES rather than guessing a scale (mirrors matchSymbol's
 * own no-scale-assumed doctrine, one level up). Each reference shape goes
 * through the EXACT SAME scoring/refusal machinery matchSymbol already has
 * — a match is a match, a near-miss is withheld with a reason, nothing is
 * ever asserted from a weak score. `opts.excludeCenter` is never meaningful
 * here (a reference shape has no seed instance of its own to shadow) and is
 * silently ignored if passed. */
export function matchAgainstLibrary(
  segs: number[], library: RefShape[], targetUpp: number | null | undefined, opts: MatchOptions = {},
): LibraryMatch[] {
  if (!targetUpp) {
    throw new Error("No committed scale on this sheet — a reference shape's real-world size cannot be converted to this sheet's pixels without one. Set the scale first, or marquee a real instance and use symbol_sweep instead.");
  }
  const pxPerIn = 1 / (targetUpp * 12);   // targetUpp: real feet per image px
  const { excludeCenter: _ignored, ...rest } = opts;
  const out: LibraryMatch[] = [];
  const footprints: number[] = [];   // parallel to `out` — each shape's own bbox diagonal, px
  const segCounts: number[] = [];    // parallel to `out` — each shape's own segment count
  for (const ref of library) {
    const segsPx = ref.segsIn.map((v) => v * pxPerIn);
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (let i = 0; i < segsPx.length; i += 4) {
      x0 = Math.min(x0, segsPx[i], segsPx[i + 2]); x1 = Math.max(x1, segsPx[i], segsPx[i + 2]);
      y0 = Math.min(y0, segsPx[i + 1], segsPx[i + 3]); y1 = Math.max(y1, segsPx[i + 1], segsPx[i + 3]);
    }
    const fp = fingerprintSymbol(segsPx, [[x0, y0], [x1, y1]]);
    out.push({ name: ref.name, result: matchSymbol(fp, segs, rest) });
    footprints.push(fp.footprint);
    segCounts.push(fp.segments);
  }
  // Cross-shape disambiguation (#259's own class of problem, in a library
  // with no marqueed sheet to draw a counter-example on): a reference shape
  // that is a literal SUBSET of another library shape (real, measured case:
  // a 2-way control valve's own body is exactly a 3-way's body minus its
  // third leg) scores a clean 1.0 match wherever the LARGER shape is
  // actually drawn — extra ink around a smaller seed never lowers its own
  // score. Demoted here, not in matchSymbol itself: only meaningful when
  // multiple library shapes are compared in the same call. A strictly
  // smaller shape's match is demoted to withheld whenever a strictly LARGER
  // shape (more segments) has its own CLEAN MATCH (never its withheld —a
  // withheld near-miss is the larger shape's own honest "this isn't me",
  // real evidence a location is the SMALLER shape, not grounds to doubt
  // it; using withheld here was a real, measured bug caught before this
  // shipped, see the git history) within the smaller shape's own footprint
  // of the same point — never silently dropped, always naming which
  // larger shape did it.
  for (let i = 0; i < out.length; i++) {
    for (let j = 0; j < out.length; j++) {
      if (i === j || segCounts[i] >= segCounts[j]) continue;
      const smaller = out[i], larger = out[j];
      if (!larger.result.matches.length) continue;
      const tol = footprints[i];
      const kept: SweepMatch[] = [];
      for (const m of smaller.result.matches) {
        const hit = larger.result.matches.find((lm) => Math.hypot(lm.at[0] - m.at[0], lm.at[1] - m.at[1]) <= tol);
        if (hit) {
          smaller.result.withheld.push({ ...m, reason: `a larger reference shape ("${larger.name}") also matches this same location — this instance is very likely a "${larger.name}", not a "${smaller.name}"; view_sheet here and confirm before trusting either` });
        } else {
          kept.push(m);
        }
      }
      smaller.result.matches = kept;
    }
  }
  return out;
}

// ── sweep_schedule_row's engine (maturity plan Phase 3, #HVAC-crossscale) ──
// A schedule row names a tag, not a symbol — the marker has to be found
// FROM the tag's own drawn occurrence(s), corroborated before it's trusted,
// then swept across a whole plan set that may not be drawn at one scale.
// This was real, working logic in the MCP server (mcp/src/session.ts) the
// browser's own port explicitly did NOT carry over (documented in its own
// code comment) — extracted here so canvas and MCP call the identical
// pure engine instead of two implementations that can silently drift, the
// same "canvas and MCP cannot disagree" doctrine fingerprintSymbol/
// matchSymbol above already keep. Both callers still own everything
// session-shaped: resolving the row, walking their own sheet list,
// deciding what to commit. This owns only the geometry.

/** One drawn occurrence of a tag's text on a sheet — the shape both the MCP
 * server's session.ts and the browser's TakeoffCanvas.jsx already compute
 * identically from their own span sources, just never shared as one type. */
export interface TagOcc {
  cx: number;
  cy: number;
  /** The text span's own height, image px — the pad-ladder step size and the
   * match-radius floor both ride this, never a fixed constant, so a tiny
   * tag and a huge one both get a proportionate footprint. */
  h: number;
  bbox: [number, number, number, number];
}

/** A minimal positioned text span — the shape both sweep_schedule_row's own
 * occOf (MCP session.ts and the browser's TakeoffCanvas.jsx) already carry;
 * kept local so this module never has to import either side's own richer
 * span type. */
export interface FlatSpan { str: string; x0: number; y0: number; x1: number; y1: number }

/**
 * Read an explicit drafting multiplier attached to one tag callout.
 * "TYP 8" means the tagged symbol represents eight installed instances.
 * The annotation must be a standalone span immediately above or below the
 * tag and horizontally aligned with it; unrelated plan notes are ignored.
 */
export function typicalCountMultiplier(
  spans: FlatSpan[],
  tagBox: [number, number, number, number],
): number {
  const [x0, y0, x1, y1] = tagBox;
  const tagCx = (x0 + x1) / 2;
  const tagH = Math.max(1, y1 - y0);
  for (const span of spans) {
    const match = span.str.trim().match(/^TYP(?:ICAL)?\.?\s*(?:X\s*)?(\d{1,3})$/i);
    if (!match) continue;
    const count = Number(match[1]);
    if (!Number.isInteger(count) || count < 2 || count > 100) continue;
    const spanCx = (span.x0 + span.x1) / 2;
    const spanH = Math.max(1, span.y1 - span.y0);
    const verticalGap = Math.max(0, span.y0 - y1, y0 - span.y1);
    const horizontalOverlap = Math.min(x1, span.x1) - Math.max(x0, span.x0);
    const aligned = horizontalOverlap >= 0
      || Math.abs(spanCx - tagCx) <= Math.max(x1 - x0, span.x1 - span.x0) * 0.75;
    if (aligned && verticalGap <= Math.max(tagH, spanH) * 1.5) return count;
  }
  return 1;
}

/** A single span LONGER than the key — the schedule's own bare key with more
 * text appended in the SAME PDF text run (a circuit/panel reference, an
 * inverter tag, …), never split across separate spans at all. Real,
 * confirmed live — county-eoc-bidset.pdf#54's own LUMINAIRE plan draws
 * every "R1" fixture as ONE PDF text run reading "R1 /C-11", "R1 /INV-2", …
 * (23 of them; occOf's own exact match sees none, since none is bare "R1",
 * and fragmentedTagOcc's join-fragments search can never fire either, since
 * a starting fragment there must be SHORTER than the key). A real token
 * boundary is required right after the key so "R1" can never absorb "R10"
 * or "R1A". The remainder must then start with "/" or whitespace — the
 * measured compound-label delimiter ("R1 /C-11", "E1/C-2") — so a dotted
 * numeric sheet number ("P1.01", "S3.1", "M1.21") is never a compound
 * instance of the short key. Matching those let a structural or title-block
 * sheet steal sweep_schedule_row's own most-occs anchor.
 *
 * Unlike fragmentedTagOcc's own join search (which risks stitching
 * unrelated short spans together, and so stays gated to "only when the
 * exact match found nothing"), a match here is a single already-complete
 * span — it can never coincide with an exact match's own span (that
 * requires equality, this requires strictly-longer), so `occOf` merges this
 * in ALONGSIDE the exact match unconditionally: a sheet can legitimately
 * carry both a bare, unrelated coincidental "R1" elsewhere AND this row's
 * own real compound-labeled instances, and both are real occurrences of
 * whatever anchors on this sheet right now (county-eoc-bidset.pdf#54's
 * own "P1" — one bare span plus three "P1 /C-11"-style compound spans, all
 * four real). */
export function compoundTagOcc(spans: FlatSpan[], key: string): TagOcc[] {
  const upper = (s: string) => s.trim().toUpperCase();
  const keyUpper = upper(key);
  if (!keyUpper) return [];
  const out: TagOcc[] = [];
  for (const sp of spans) {
    const t = upper(sp.str);
    if (t.length <= keyUpper.length || !t.startsWith(keyUpper)) continue;
    const rest = t.slice(keyUpper.length);
    // Token boundary so "R1" never absorbs "R10" or "R1A".
    if (/[A-Z0-9]/.test(rest[0])) continue;
    // A compound instance continues with a delimiter then more text in the
    // SAME run — circuit/panel/inverter labels ("R1 /C-11", "E1/C-2"). A
    // dotted numeric suffix is a sheet number ("P1.01", "S3.1", "M1.21"),
    // not this key's instance. Without this, a short luminaire/fixture key
    // matches every "S3.1"/"P1.01" title-block or structural sheet number
    // on the set, and the plan sheet with the MOST such false hits becomes
    // sweep_schedule_row's own anchor (most-occs wins) — fingerprinting
    // title-block/grid furniture instead of the real device.
    if (!/^[\s/]/.test(rest)) continue;
    out.push({ cx: (sp.x0 + sp.x1) / 2, cy: (sp.y0 + sp.y1) / 2, h: Math.max(sp.y1 - sp.y0, 6), bbox: [sp.x0, sp.y0, sp.x1, sp.y1] });
  }
  return out;
}

/**
 * The key-free cousin of `compoundTagOcc` above (tagIndex.ts §3.3 WP2): a
 * SET-WIDE census does not have a schedule row's own key to test a run
 * against, so it needs its own way to recognize the SAME real compound
 * shape ("R1 /C-11", "E1/C-2") from the run alone. The run's LEAD — its
 * text up to the first delimiter (a slash or whitespace) — is the mark;
 * it is accepted only when that lead independently passes `isEquipTag` or
 * `LABEL_TOKEN_RE` (the same two shapes labelTokens/equiptags already
 * trust), exactly mirroring `compoundTagOcc`'s own two guards: a real
 * token boundary right after the lead (here: a delimiter must exist at
 * all) and a delimiter shape that is not a dotted numeric sheet-number
 * suffix ("P1.01", "S3.1", "M1.21" never split at their own decimal point
 * — there is no whitespace/slash there for the lead regex to find in the
 * first place, and a lead followed by " .5" is rejected explicitly below,
 * for the same reason compoundTagOcc's own delimiter check exists: a short
 * key must never be credited with a sheet-number fragment as if it were a
 * compound instance). Returns the lead (the tag identity), or null.
 */
export function compoundRunLeadTag(str: string): string | null {
  const t = (str || "").trim().toUpperCase().replace(/[‐-―−]/g, "-");
  if (!t) return null;
  const m = t.match(/^([A-Z0-9-]+)([\s/].*)$/);
  if (!m) return null;
  const [, lead, restRaw] = m;
  if (!(isEquipTag(lead) || LABEL_TOKEN_RE.test(lead))) return null;
  const rest = restRaw.replace(/^[\s/]+/, "");
  if (!rest) return null;
  // dotted numeric suffix (sheet number) is never a compound instance
  if (/^\.\d/.test(rest)) return null;
  if (!/^[A-Z0-9]/.test(rest)) return null;
  return lead;
}

/**
 * Recover the common two-run form of a one-hyphen tag when the PDF omits
 * the printed hyphen from text extraction ("SCHWP" + "M1"). Both sides
 * must exactly equal the key's two components and sit adjacently on one
 * baseline; this never performs a fuzzy prefix chain.
 */
export function splitHyphenTagOcc(spans: FlatSpan[], key: string): TagOcc[] {
  const parts = key.trim().toUpperCase().split("-");
  // Structural scope: long equipment-family stem plus an alphanumeric
  // unit suffix (SCHWP-M1, PCHWP-MT1). Short generic tags such as TP-2 or
  // US-1 already use fragmentedTagOcc's proven conservative path; admitting
  // them here recreates dense plumbing-sheet cross-joins.
  if (parts.length !== 2 || parts[0].length < 5
    || !/[A-Z]/.test(parts[1]) || !/\d/.test(parts[1])) return [];
  const upper = (value: string) => value.trim().toUpperCase();
  const out: TagOcc[] = [];
  for (const left of spans.filter((span) => upper(span.str) === parts[0])) {
    const h = Math.max(left.y1 - left.y0, 6);
    const right = spans
      .filter((span) =>
        upper(span.str) === parts[1]
        && (
          (Math.abs(span.y0 - left.y0) <= h * 0.4
            && span.x0 >= left.x1 - 1
            && span.x0 - left.x1 <= h * 2)
          // Rotated/stacked pump tags often extract the unit suffix on the
          // line immediately above or below the long family stem.
          || (Math.abs((span.x0 + span.x1) / 2 - (left.x0 + left.x1) / 2) <= h * 4
            && Math.max(0, span.y0 - left.y1, left.y0 - span.y1) <= h * 2)
        ))
      .sort((a, b) =>
        Math.hypot(a.x0 - left.x1, a.y0 - left.y0)
        - Math.hypot(b.x0 - left.x1, b.y0 - left.y0))[0];
    if (!right) continue;
    out.push({
      cx: (left.x0 + right.x1) / 2,
      cy: (Math.min(left.y0, right.y0) + Math.max(left.y1, right.y1)) / 2,
      h: Math.max(left.y1, right.y1) - Math.min(left.y0, right.y0),
      bbox: [left.x0, Math.min(left.y0, right.y0), right.x1, Math.max(left.y1, right.y1)],
    });
  }
  return out;
}

/** What an index built for a spans array checks before it is reused. The
 * arrays these readers take are a sheet's text, read-only once built; its
 * length and its first, middle and last runs stand for it. */
function spansStamp(spans: FlatSpan[]): string {
  const at = (i: number) => { const sp = spans[i]; return sp ? `${sp.str}\u0000${sp.x0},${sp.y0}` : ""; };
  return `${spans.length}\u0001${at(0)}\u0001${at(spans.length >> 1)}\u0001${at(spans.length - 1)}`;
}

/** The spans ordered by their top (y0), for a lookup of every span whose top
 * lies in a band, built once per spans array. */
interface SpanTopIndex { stamp: string; order: number[]; tops: number[] }
const spanTopIndexCache = new WeakMap<FlatSpan[], SpanTopIndex>();
function spanTopIndex(spans: FlatSpan[]): SpanTopIndex {
  const cached = spanTopIndexCache.get(spans);
  const stamp = spansStamp(spans);
  if (cached?.stamp === stamp) return cached;
  // A span with no finite top passes no band test; it is left out of the order.
  const order = spans.map((_, i) => i).filter((i) => Number.isFinite(spans[i].y0)).sort((a, b) => spans[a].y0 - spans[b].y0 || a - b);
  const index: SpanTopIndex = { stamp, order, tops: order.map((i) => spans[i].y0) };
  spanTopIndexCache.set(spans, index);
  return index;
}
/** The indexes of the spans whose y0 is strictly between lo and hi. */
function spansWithTopBetween(index: SpanTopIndex, lo: number, hi: number): number[] {
  const { order, tops } = index;
  let a = 0, b = tops.length;
  while (a < b) { const m = (a + b) >> 1; if (tops[m] <= lo) a = m + 1; else b = m; }
  const out: number[] = [];
  for (let k = a; k < tops.length && tops[k] < hi; k++) out.push(order[k]);
  return out;
}

/** Each span's text as fragmentedTagOcc reads it (trimmed, upper case, a
 * leading gang count "(6) " dropped) and without its hyphens, and the spans
 * by that hyphen-free text, built once per spans array. */
interface CalloutTextIndex { stamp: string; ups: string[]; byStrip: Map<string, number[]> }
const calloutTextIndexCache = new WeakMap<FlatSpan[], CalloutTextIndex>();
function calloutTextIndex(spans: FlatSpan[]): CalloutTextIndex {
  const cached = calloutTextIndexCache.get(spans);
  const stamp = spansStamp(spans);
  if (cached?.stamp === stamp) return cached;
  // Parenthesized gang counts belong to the placement callout, not the
  // schedule mark itself: "(6) LD" + "-" + "1" is one LD-1 occurrence.
  const ups = spans.map((sp) => sp.str.trim().toUpperCase().replace(/^\(\d+\)\s*/, ""));
  const byStrip = new Map<string, number[]>();
  ups.forEach((t, i) => { const k = t.replace(/-/g, ""); const bucket = byStrip.get(k); if (bucket) bucket.push(i); else byStrip.set(k, [i]); });
  const index: CalloutTextIndex = { stamp, ups, byStrip };
  calloutTextIndexCache.set(spans, index);
  return index;
}

/** Whether `sp` continues a tag's run `cur` (of height `h`) on the same row
 * or the next line, fragmentedTagOcc's two shapes. A function of its own, not
 * one made at each step: tsx names each function made at run time, and the
 * takeoff takes this step for every start of every tag on every plan sheet
 * (011_IL's takeoff: 0.11 s). */
function continuesTag(sp: FlatSpan, cur: FlatSpan, h: number): boolean {
  const sameRow = Math.abs(sp.y0 - cur.y0) < h * 0.4 && sp.x0 >= cur.x0 - 1 && sp.x0 - cur.x1 < h * 1.5;
  const nextLine = Math.abs(sp.y0 - cur.y1) < h * 0.6 && Math.abs((sp.x0 + sp.x1) / 2 - (cur.x0 + cur.x1) / 2) < h * 1.5;
  return sameRow || nextLine;
}

/** sweep_schedule_row's own tag-occurrence match (`occOf` in both
 * session.ts and TakeoffCanvas.jsx) requires the FULL tag text to appear as
 * ONE literal span — but a real drawn tag is routinely split across
 * MULTIPLE runs, and the split shape itself varies by firm: measured live,
 * the real Bessemer sample draws "SR-1" as three same-row adjacent runs
 * ("SR", "-", "1"), while a real itd-d1-lab hexagon tag bubble draws "EF-1"
 * as TWO runs stacked on separate lines ("EF" over "1"), with no hyphen run
 * anywhere at all. Both real shapes defeated occOf's own exact-match
 * before this fix, and — confirmed live — this is the actual reason
 * sweep_schedule_row refuses "not drawn on any plan sheet" for tags that
 * ARE genuinely drawn (SR-1/SR-2/TG-1/TG-2 on Bessemer; the entire real
 * equipment tag set on itd-d1-lab).
 *
 * This is a FALLBACK, tried only when the exact single-span match (and
 * compoundTagOcc above, occOf's own doctrine) already found nothing — it
 * can only ever ADD a way to succeed, never change an already-passing case.
 * Starting from a span whose own text is a real (hyphen-insensitive) PREFIX
 * of the key and SHORTER than it, it extends a bounded chain (same-row
 * adjacent, or the next line directly below — the two real shapes measured)
 * until the accumulated text exactly reconstructs the key
 * (hyphen-insensitive) or the chain runs out — never a sheet-wide text
 * search, never a fuzzy match. */
export function fragmentedTagOcc(spans: FlatSpan[], key: string): TagOcc[] {
  const stripHy = (s: string) => s.replace(/-/g, "");
  const targetStripped = stripHy(key);
  if (!targetStripped) return [];
  const { ups, byStrip } = calloutTextIndex(spans);
  const out: TagOcc[] = [];
  // A start: a non-empty run, shorter than the key, whose hyphen-free text
  // begins the key's (a lone "-" included), in array order.
  const startIndexes: number[] = [];
  for (let k = 0; k <= targetStripped.length; k++) {
    for (const i of byStrip.get(targetStripped.slice(0, k)) ?? []) if (ups[i].length > 0 && ups[i].length < key.length) startIndexes.push(i);
  }
  if (!startIndexes.length) return out;
  startIndexes.sort((a, b) => a - b);
  const tops = spanTopIndex(spans);
  // The first span, in array order, on the same row or the next line: only a
  // span whose top lies within the two bands those tests allow can pass them.
  const following = (cur: FlatSpan, h: number): number => {
    let first = -1;
    // The bands are a shade wider than the tests (which `continuesTag`
    // applies exactly), so no rounding at their edges leaves a span out.
    for (const i of spansWithTopBetween(tops, cur.y0 - h * 0.4 - 1e-3, cur.y0 + h * 0.4 + 1e-3)) {
      if ((first < 0 || i < first) && spans[i] !== cur && continuesTag(spans[i], cur, h)) first = i;
    }
    for (const i of spansWithTopBetween(tops, cur.y1 - h * 0.6 - 1e-3, cur.y1 + h * 0.6 + 1e-3)) {
      if ((first < 0 || i < first) && spans[i] !== cur && continuesTag(spans[i], cur, h)) first = i;
    }
    return first;
  };
  for (const si of startIndexes) {
    const start = spans[si];
    let text = ups[si];
    let x0 = start.x0, y0 = start.y0, x1 = start.x1, y1 = start.y1;
    let cur = start;
    let ok = stripHy(text) === targetStripped;
    for (let guard = 0; !ok && stripHy(text).length < targetStripped.length && guard < 4; guard++) {
      const h = Math.max(cur.y1 - cur.y0, 6);
      const ni = following(cur, h);
      if (ni < 0) break;
      const next = spans[ni];
      const candidate = text + ups[ni];
      if (!targetStripped.startsWith(stripHy(candidate))) break;
      text = candidate;
      x0 = Math.min(x0, next.x0); y0 = Math.min(y0, next.y0); x1 = Math.max(x1, next.x1); y1 = Math.max(y1, next.y1);
      cur = next;
      ok = stripHy(text) === targetStripped;
    }
    if (ok) out.push({ cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, h: Math.max(y1 - y0, 6), bbox: [x0, y0, x1, y1] });
  }
  return out;
}

/**
 * Complete missed same-row fragments only after four ordinary occurrences
 * prove this page's family convention. The legacy extractor intentionally
 * keeps PDF content-stream order; dense labels can put an overlapping room
 * word before the adjacent "-" or suffix. Under a four-hit quorum, retry
 * with nearest viable continuations while preserving every prefix check.
 */
export function familyQuorumFragmentedTagOcc(spans: FlatSpan[], key: string): TagOcc[] {
  const base = fragmentedTagOcc(spans, key);
  if (base.length < 4) return base;
  const stripHy = (s: string) => s.replace(/-/g, "");
  const target = stripHy(key);
  const upper = (s: string) => s.trim().toUpperCase().replace(/^\(\d+\)\s*/, "");
  const recovered: TagOcc[] = [];
  for (const start of spans) {
    let text = upper(start.str);
    if (!text || text.length >= key.length || !target.startsWith(stripHy(text))) continue;
    let x0 = start.x0, y0 = start.y0, x1 = start.x1, y1 = start.y1;
    let cur = start;
    const used = new Set<FlatSpan>([start]);
    for (let guard = 0; stripHy(text).length < target.length && guard < 4; guard++) {
      const h = Math.max(cur.y1 - cur.y0, 6);
      const candidates = spans.filter((span) => {
        if (used.has(span)) return false;
        const candidate = text + upper(span.str);
        if (!target.startsWith(stripHy(candidate))) return false;
        return Math.abs(span.y0 - cur.y0) < h * 0.4
          && span.x0 >= cur.x0 - 1
          && span.x0 - cur.x1 < h * 1.5;
      }).sort((a, b) => Math.abs(a.x0 - cur.x1) - Math.abs(b.x0 - cur.x1));
      const next = candidates[0];
      if (!next) break;
      used.add(next);
      text += upper(next.str);
      x0 = Math.min(x0, next.x0); y0 = Math.min(y0, next.y0);
      x1 = Math.max(x1, next.x1); y1 = Math.max(y1, next.y1);
      cur = next;
    }
    if (stripHy(text) === target) {
      recovered.push({ cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, h: Math.max(y1 - y0, 6), bbox: [x0, y0, x1, y1] });
    }
  }
  const merged = [...base];
  for (const occurrence of recovered) {
    if (!merged.some((existing) =>
      Math.hypot(existing.cx - occurrence.cx, existing.cy - occurrence.cy) <= Math.max(existing.h, occurrence.h))) {
      merged.push(occurrence);
    }
  }
  return merged;
}

/** Each span's text as the chain readers compare it (trimmed, upper case)
 * and without its hyphens, and the spans by that hyphen-free text, built
 * once per spans array. A sheet's spans are read for hundreds of marks
 * (every schedule key's landmarks, every row's views); comparing them by
 * lookup, not by re-reading every span at every hop, returns the same
 * occurrences. */
interface SpanTextIndex { stamp: string; ups: string[]; strips: string[]; byStrip: Map<string, number[]> }
const spanTextIndexCache = new WeakMap<FlatSpan[], SpanTextIndex>();
function spanTextIndex(spans: FlatSpan[]): SpanTextIndex {
  const cached = spanTextIndexCache.get(spans);
  const stamp = spansStamp(spans);
  if (cached?.stamp === stamp) return cached;
  const ups = spans.map((sp) => sp.str.trim().toUpperCase());
  const strips = ups.map((t) => t.replace(/-/g, ""));
  const byStrip = new Map<string, number[]>();
  strips.forEach((t, i) => { const bucket = byStrip.get(t); if (bucket) bucket.push(i); else byStrip.set(t, [i]); });
  const index: SpanTextIndex = { stamp, ups, strips, byStrip };
  spanTextIndexCache.set(spans, index);
  return index;
}

/** A SEPARATE, DEEPER same-row fragment chain for a real shape
 * fragmentedTagOcc's own 4-hop, first-array-order chain cannot reach: a
 * multi-segment hyphenated abbreviation tag split across SIX or more
 * same-row runs. Real, confirmed live — navfac-cherry-point-atc's own
 * pump/valve tag set draws "CV-CHW-BP-M" as SEVEN separate same-row runs
 * ("CV","-","CHW","-","BP","-","M", six hops) and "SHHWP-M1"/"SCHWP-M1"-
 * style pump tags as three ("SHHWP","-","M1", two hops) — both past what
 * fragmentedTagOcc's own conservative budget (chosen for the two originally
 * -measured shapes: Bessemer's 3-run "SR-1", itd-d1-lab's 2-run stacked
 * "EF-1") was ever sized for.
 *
 * This is deliberately its OWN function, never a parameter on
 * fragmentedTagOcc's own loop, and never invoked unless fragmentedTagOcc's
 * own (unmodified) search ALREADY found nothing — occOf's own third
 * fallback tier, after exact/compound AND fragmentedTagOcc. Two real,
 * measured dangers this owns instead of fragmentedTagOcc, kept OUT of that
 * shared function entirely:
 *
 * 1. Simply raising fragmentedTagOcc's own hop budget is safe on its own
 *    (measured: zero raw-match change across itd-d1-lab-mechanical.pdf's
 *    entire real 29-sheet set, 110 real tags × 29 sheets, hop budget 4
 *    through 20, first-array-order selection unchanged) — the real danger
 *    is touching fragmentedTagOcc's own CANDIDATE-SELECTION step. Even a
 *    well-motivated "prefer same-row, nearest by distance" reselection
 *    (this function's own algorithm) measurably reshuffles which real
 *    physical instance's fragments get linked to which chain on
 *    itd-d1-lab's own densely-packed plumbing sheets (#22/#23/#25 — a
 *    dozen-plus real, independently-tagged fixtures within a few hundred
 *    px of each other): TP-2 alone went from 15 to 23 raw candidate
 *    matches, with 15 other (tag, sheet) pairs changing and one brand-new
 *    false completion (LS-1, a real cross-sheet redundant-view risk
 *    documented live against WC-1/US-2 on this exact sheet pair). A prior
 *    attempt at this exact fix (2026-08-28) applied a nearest-not-first
 *    reselection directly to fragmentedTagOcc itself and, even in its most
 *    conservative form, silently regressed itd-d1-lab (98.3% -> 93.1%
 *    exact) — correctly reverted rather than shipped.
 * 2. This function's own nearest-by-distance reselection is therefore never
 *    allowed anywhere NEAR fragmentedTagOcc's own call graph or itd-d1-
 *    lab's own tag vocabulary: every real tag in every one of this
 *    project's real corpus keys (itd-d1-lab, bessemer, federal-mech,
 *    county-eoc, bldg5406-hvac-demo) has zero or one hyphen — never
 *    two — so gating this function to keys with >=2 hyphens (a real,
 *    general property of the tag's OWN naming convention, not a
 *    corpus-specific hardcode) makes it STRUCTURALLY inapplicable to any
 *    of those real tags, not merely empirically safe: it can never even be
 *    reached for a 0- or 1-hyphen key, regardless of what fragmentedTagOcc
 *    finds or fails to find. Confirmed live: with this gate, this function
 *    produces zero matches anywhere in itd-d1-lab-mechanical.pdf's real
 *    29-sheet set for any of its 110 real keys (none has >=2 hyphens) —
 *    the gate closes before this function's own search logic ever runs,
 *    not merely because fragmentedTagOcc happens to already succeed there.
 *
 * SAME-ROW ONLY (no next-line jump — that stacked-bubble shape is
 * fragmentedTagOcc's own nextLine branch's territory, already handled),
 * nearest-by-x-distance among same-row candidates (the real disambiguator
 * PDF content-stream order structurally can't be: CV-CHW-BP-M's own real
 * "CV" start has a coincidental word — "AS", part of unrelated nearby duct
 * text — positioned directly below it that the content stream happens to
 * list BEFORE the correct same-row "-" neighbor; first-array-order picks
 * the wrong one and the chain breaks at hop 0). Hop budget sized to the
 * deepest real shape measured (CV-CHW-BP-M's six hops) with headroom. */
export function deepHyphenChainTagOcc(spans: FlatSpan[], key: string): TagOcc[] {
  if ((key.match(/-/g) ?? []).length < 2) return []; // structural gate — see header
  const HOP_BUDGET = 10;
  const stripHy = (s: string) => s.replace(/-/g, "");
  const targetStripped = stripHy(key);
  if (!targetStripped) return [];
  const { ups, strips, byStrip } = spanTextIndex(spans);
  // The spans whose hyphen-free text continues the chain's: a prefix of what
  // is left of the key's (the empty text of a "-" or blank run included), in
  // array order, as a scan of every span would meet them.
  const continuations = new Map<number, number[]>();
  const continuing = (have: number): number[] => {
    let found = continuations.get(have);
    if (found) return found;
    const rest = targetStripped.slice(have);
    found = [];
    for (let k = 0; k <= rest.length; k++) {
      const bucket = byStrip.get(rest.slice(0, k));
      if (bucket) found.push(...bucket);
    }
    found.sort((a, b) => a - b);
    continuations.set(have, found);
    return found;
  };
  const starts: number[] = [];
  for (let k = 1; k <= targetStripped.length; k++) {
    for (const i of byStrip.get(targetStripped.slice(0, k)) ?? []) if (ups[i].length < key.length) starts.push(i);
  }
  starts.sort((a, b) => a - b);
  const out: TagOcc[] = [];
  for (const si of starts) {
    const start = spans[si];
    let have = strips[si];
    let x0 = start.x0, y0 = start.y0, x1 = start.x1, y1 = start.y1;
    let cur = start;
    const used = new Set<FlatSpan>([start]);
    let ok = have === targetStripped;
    for (let guard = 0; !ok && have.length < targetStripped.length && guard < HOP_BUDGET; guard++) {
      const h = Math.max(cur.y1 - cur.y0, 6);
      let next: FlatSpan | null = null, nextIndex = -1, bestD = Infinity;
      for (const i of continuing(have.length)) {
        const sp = spans[i];
        if (used.has(sp)) continue;
        const sameRow = Math.abs(sp.y0 - cur.y0) < h * 0.4 && sp.x0 >= cur.x0 - 1 && sp.x0 - cur.x1 < h * 1.5;
        const sameColumn = Math.abs(sp.x0 - cur.x0) < h * 0.4
          && ((sp.y1 <= cur.y1 + 1 && cur.y0 - sp.y1 < h * 1.5)
            || (sp.y0 >= cur.y0 - 1 && sp.y0 - cur.y1 < h * 1.5));
        if (!sameRow && !sameColumn) continue;
        const dx = (sp.x0 + sp.x1) / 2 - (cur.x0 + cur.x1) / 2;
        const dy = (sp.y0 + sp.y1) / 2 - (cur.y0 + cur.y1) / 2;
        const d = dx * dx + dy * dy;
        if (d < bestD) { bestD = d; next = sp; nextIndex = i; }
      }
      if (!next) break;
      have += strips[nextIndex];
      x0 = Math.min(x0, next.x0); y0 = Math.min(y0, next.y0); x1 = Math.max(x1, next.x1); y1 = Math.max(y1, next.y1);
      cur = next;
      used.add(next);
      ok = have === targetStripped;
    }
    if (ok) out.push({
      cx: (x0 + x1) / 2,
      cy: (y0 + y1) / 2,
      h: Math.max(Math.min(x1 - x0, y1 - y0), 6),
      bbox: [x0, y0, x1, y1],
    });
  }
  return out;
}

/**
 * Recover a tag whose family prefix was emitted as vector outlines while its
 * suffix remained searchable text. This is deliberately family-corroborated:
 * at least four distinct complete sibling tags must establish the local
 * convention, and exactly one same-sized bare suffix must sit near two of
 * those siblings. A page's ordinary detail/dimension numeral cannot satisfy
 * that shape by itself.
 */
export function familySuffixTagOcc(spans: FlatSpan[], key: string): TagOcc[] {
  const target = key.trim().toUpperCase().replace(/\s+/g, "");
  const match = target.match(/^([A-Z][A-Z0-9-]*-)(\d+[A-Z]?)$/);
  if (!match) return [];
  const [, stem, suffix] = match;
  const normalize = (text: string) => text.trim().toUpperCase().replace(/\s+/g, "");
  const siblingPattern = new RegExp(`^${stem.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(\\d+[A-Z]?)$`);
  const siblings = spans.flatMap((span) => {
    const sibling = normalize(span.str).match(siblingPattern);
    return sibling && sibling[1] !== suffix ? [{ span, suffix: sibling[1] }] : [];
  });
  if (new Set(siblings.map((entry) => entry.suffix)).size < 4) return [];
  const heights = siblings.map(({ span }) => Math.max(span.y1 - span.y0, 1)).sort((a, b) => a - b);
  const medianH = heights[Math.floor(heights.length / 2)];
  const candidates = spans.filter((span) => {
    if (normalize(span.str) !== suffix) return false;
    const h = Math.max(span.y1 - span.y0, 1);
    // A CAD font can outline the missing prefix at a different rotation,
    // leaving the searchable suffix with roughly half the sibling run's
    // reported axis-aligned height.
    if (h < medianH * 0.4 || h > medianH * 1.6) return false;
    const cx = (span.x0 + span.x1) / 2, cy = (span.y0 + span.y1) / 2;
    const nearby = siblings.filter(({ span: sibling }) => {
      const sx = (sibling.x0 + sibling.x1) / 2, sy = (sibling.y0 + sibling.y1) / 2;
      return Math.hypot(cx - sx, cy - sy) <= medianH * 25;
    });
    return nearby.length >= 2;
  });
  if (candidates.length !== 1) return [];
  const span = candidates[0];
  return [{
    cx: (span.x0 + span.x1) / 2,
    cy: (span.y0 + span.y1) / 2,
    h: Math.max(span.y1 - span.y0, 6),
    bbox: [span.x0, span.y0, span.x1, span.y1],
  }];
}

/** The seed→target size ratio for a cross-sheet sweep (#186): seed-sheet
 * image px per target-sheet image px, exactly `upp_seed / upp_target` —
 * both sheets' own committed scales, no search and no guess.
 *
 * `known: false` means at least one of the two sheets has no scale set. The
 * sweep can still run at 1.0 (same-size drafting is the norm across the
 * plan sheets of one set) but the caller MUST disclose the assumption: an
 * unknown ratio and a zero count are otherwise indistinguishable from "the
 * symbol isn't there" — the exact silent wrong answer #186 exists to kill. */
export function sweepRatio(seed: { upp: number | null | undefined }, target: { upp: number | null | undefined }): { scale: number; known: boolean } {
  if (seed === target) return { scale: 1, known: true };
  if (seed.upp && target.upp) return { scale: seed.upp / target.upp, known: true };
  return { scale: 1, known: false };
}

/** A candidate fingerprint degenerate enough to recur at every tagged mark —
 * a bare underline or leader stroke, not a real device symbol. Matching on
 * it would count tags' furniture, not devices; widen the pad instead. */
const MIN_MARKER_SEGMENTS = 3;

/** Step 3 of sweep_schedule_row: anchor a fingerprint on the tag's own drawn
 * occurrence and corroborate it — recur at a SECOND occurrence — before it
 * is trusted. A deterministic pad ladder (1×/2×/3× the tag's own text
 * height) around the tag's bbox, widening until a real marker's worth of
 * linework (≥3 segments) is captured; each candidate is corroborated by
 * probing the corroborator's own geometry (resized by `corroRatio` when the
 * two sheets are drawn at different scales — #186, never searched, always
 * the caller's own stated ratio) for a match landing on one of the
 * corroborator's other occurrences of the tag.
 *
 * `corro: null` means the tag is drawn exactly once anywhere in the set —
 * the FIRST pad that captures real marker geometry (≥3 segments) is
 * accepted uncorroborated (`corroborated: false` in the result), which is
 * weaker evidence and the caller should disclose it, not silently trust it
 * the same as a corroborated anchor.
 *
 * Returns null when no pad ever produces a fingerprint that's both
 * non-degenerate AND (when a corroborator exists) recurs there — "no
 * repeatable marker geometry", the caller's cue to refuse and suggest a
 * manual symbol_sweep instead of guessing from text alone. */
export function corroborateFingerprint(
  anchorSegs: number[],
  anchorDims: { w: number; h: number },
  anchor: TagOcc,
  corro: { segs: number[]; occ: TagOcc[]; ratio: { scale: number; known: boolean } } | null,
  opts: MatchOptions = {},
): { fp: SymbolFingerprint; anchorRect: [Point, Point]; corroborated: boolean } | null {
  const cX = (v: number) => Math.max(0, Math.min(v, anchorDims.w));
  const cY = (v: number) => Math.max(0, Math.min(v, anchorDims.h));
  for (const padK of [1, 2, 3]) {
    const pad = padK * anchor.h;
    const rect: [Point, Point] = [
      [cX(anchor.bbox[0] - pad), cY(anchor.bbox[1] - pad)],
      [cX(anchor.bbox[2] + pad), cY(anchor.bbox[3] + pad)],
    ];
    let cand: SymbolFingerprint;
    try {
      cand = fingerprintSymbol(anchorSegs, rect);
    } catch (e) {
      // nothing fully inside yet → widen; a region-sized grab → bigger pads only get worse
      if (e instanceof Error && /region, not one symbol/.test(e.message)) break;
      continue;
    }
    if (cand.segments < MIN_MARKER_SEGMENTS) continue;
    if (!corro) return { fp: cand, anchorRect: rect, corroborated: false };
    let probe: SymbolMatchResult;
    try {
      probe = matchSymbol(cand, corro.segs, { ...opts, ...(corro.ratio.scale === 1 ? {} : { scale: corro.ratio.scale }) });
    } catch {
      continue; // this pad's fingerprint can't survive the trip (too small once scaled) — a wider pad may
    }
    const pr = (probe.scaled ? probe.scaled.footprint_px : cand.footprint) / 2 + anchor.h;
    if (corro.occ.some((o) => probe.matches.some((m) => Math.hypot(m.at[0] - o.cx, m.at[1] - o.cy) <= pr))) {
      return { fp: cand, anchorRect: rect, corroborated: true };
    }
  }
  return null;
}

export interface SweepSheetMatch extends SweepMatch {
  /** The tag-text evidence bbox that put this match IN the count — a match
   * counts only when the row's own tag sits inside its footprint. */
  tag_at: [number, number, number, number];
}
export interface SweepSheetResult {
  matches: SweepSheetMatch[];
  /** A matching marker whose footprint carries a SIBLING row's tag, not this
   * one's — that mark belongs to the sibling, disclosed with which tag. */
  excluded: Array<{ at: Point; tag: string }>;
  withheld: SweepWithheld[];
  /** A drawn occurrence of the tag with no matching marker geometry nearby —
   * disclosed, never counted: the tag is there, the symbol isn't. */
  text_only: Array<{ at: Point }>;
  candidates: { considered: number; dropped: number };
  complete: boolean;
  scaled?: NonNullable<SymbolMatchResult["scaled"]>;
  /** Present only for an affine-enabled sweep whose nested rigid evidence
   * changed or corroborated the disposition. Exact plan-tag bboxes, not
   * cross-model centroid proximity, are the arbitration identity. */
  model_arbitration?: {
    rigid_preferred: number;
    affine_added: number;
  };
}

interface TaggedSweepDisposition {
  matches: SweepSheetMatch[];
  excluded: Array<{ at: Point; tag: string }>;
  withheld: SweepWithheld[];
}

const tagBoxKey = (box: [number, number, number, number]): string =>
  box.map((value) => Math.round(value * 10) / 10).join(",");

/** Nested rigid/affine arbitration for schedule-row sweeps.
 *
 * The exact PDF tag bbox is the stable identity key. If both models claim
 * the same drawn tag, retain the simpler rigid location; this prevents an
 * affine refinement that fitted a neighboring repeated symbol from moving
 * an otherwise-correct installed placement. An affine-only tag claim is
 * still retained, which is how a genuinely rotated/stretched instance adds
 * recall. Geometry without this row's tag is review evidence in both models,
 * never installed quantity. */
export function arbitrateTaggedSweepModels(
  rigid: TaggedSweepDisposition,
  affine: TaggedSweepDisposition,
  footprint: number,
): TaggedSweepDisposition & { rigid_preferred: number; affine_added: number } {
  const matches = [...rigid.matches];
  const claimed = new Set(matches.map((match) => tagBoxKey(match.tag_at)));
  const mergeR = Math.max(4, footprint / 2);
  let rigidPreferred = 0;
  let affineAdded = 0;

  for (const match of affine.matches) {
    const key = tagBoxKey(match.tag_at);
    if (claimed.has(key)) {
      rigidPreferred++;
      continue;
    }
    matches.push(match);
    claimed.add(key);
    affineAdded++;
  }

  const withheld = [...rigid.withheld];
  for (const row of affine.withheld) {
    if (withheld.some((candidate) =>
      Math.hypot(candidate.at[0] - row.at[0], candidate.at[1] - row.at[1]) <= mergeR)) continue;
    // A model's alternate/near reading beside an occurrence that the final
    // count already owns is not a second review item for the same device.
    if (matches.some((match) =>
      Math.hypot(match.at[0] - row.at[0], match.at[1] - row.at[1]) <= mergeR)) continue;
    withheld.push(row);
  }

  const excluded = [...rigid.excluded];
  for (const row of affine.excluded) {
    if (excluded.some((candidate) => candidate.tag === row.tag
      && Math.hypot(candidate.at[0] - row.at[0], candidate.at[1] - row.at[1]) <= mergeR)) continue;
    excluded.push(row);
  }

  const byPos = (a: { at: Point }, b: { at: Point }) =>
    a.at[1] - b.at[1] || a.at[0] - b.at[0];
  matches.sort(byPos);
  withheld.sort(byPos);
  excluded.sort(byPos);
  return {
    matches,
    withheld,
    excluded,
    rigid_preferred: rigidPreferred,
    affine_added: affineAdded,
  };
}

/** Step 4 of sweep_schedule_row, for ONE sheet: sweep it for the corroborated
 * fingerprint (resized by `ratio` when this sheet is drawn at a different
 * scale than the anchor — #186) and classify every match against this
 * sheet's own drawn tag occurrences (`occ`) and every SIBLING row's
 * occurrences (`siblingOcc`, from every OTHER schedule row in the set) —
 * geometry alone is never identity, because drafting reuses one bubble
 * shape across many tags. Five outcomes, every one disclosed: a confident
 * match whose footprint carries this row's own tag COUNTS; a confident
 * match carrying a sibling's tag is EXCLUDED (named); a confident match
 * carrying no tag is WITHHELD as a question; matchSymbol's own near-matches
 * (`res.withheld`, the score-band between scoreLow/scoreHigh) are carried
 * through as WITHHELD too, with the tag-adjacency noted when one is drawn
 * beside it; a tag occurrence with no matching geometry nearby at all is
 * TEXT_ONLY. `tag` is the row's own canonical key, used only to word the
 * withheld/text_only reasons — it never gates what counts. */
export function classifySweepMatches(
  tag: string,
  fp: SymbolFingerprint,
  sheetSegs: number[],
  ratio: { scale: number; known: boolean },
  occ: TagOcc[],
  siblingOcc: Array<{ key: string; cx: number; cy: number }>,
  anchorH: number,
  opts: MatchOptions = {},
): SweepSheetResult {
  const footprint = fp.footprint * ratio.scale;
  const R = footprint / 2 + anchorH;
  const res = matchSymbol(fp, sheetSegs, {
    ...opts,
    ...(ratio.scale === 1 ? {} : { scale: ratio.scale }),
    // Schedule-row installed quantity can only use geometry that claims one
    // of this row's exact plan-tag boxes. Keep rigid whole-sheet discovery
    // for unlabeled/sibling audit, but bound the more expensive affine
    // recovery to those identity neighborhoods.
    affineCandidateRegions: opts.affineCandidateRegions
      ?? occ.map((o) => ({ center: [o.cx, o.cy] as Point, radius: R })),
  });
  const classify = (
    rawMatches: SweepMatch[],
    rawWithheld: SweepWithheld[],
  ): TaggedSweepDisposition => {
    const matches: SweepSheetMatch[] = [];
    const excluded: Array<{ at: Point; tag: string }> = [];
    const withheld: SweepWithheld[] = [];
    // Pass 1: find every match's nearest occurrence (if any) within R,
    // without committing yet. One real drawn instance has exactly one
    // leader/tag — two raw centroids claiming the same source box can never
    // manufacture two installed devices.
    const claims: Array<{ m: SweepMatch; oi: number }> = [];
    const unclaimed: SweepMatch[] = [];
    for (const m of rawMatches) {
      let oi = -1;
      for (let k = 0; k < occ.length; k++) {
        if (Math.hypot(m.at[0] - occ[k].cx, m.at[1] - occ[k].cy) <= R) { oi = k; break; }
      }
      if (oi >= 0) claims.push({ m, oi }); else unclaimed.push(m);
    }
    const bestForOcc = new Map<number, SweepMatch>();
    for (const { m, oi } of claims) {
      const cur = bestForOcc.get(oi);
      if (!cur || m.score > cur.score) bestForOcc.set(oi, m);
    }
    for (const { m, oi } of claims) {
      if (bestForOcc.get(oi) === m) {
        matches.push({ ...m, tag_at: occ[oi].bbox });
        continue;
      }
      withheld.push({ ...m, reason: `the marker geometry matches near the "${tag}" tag, but a closer/better-scoring match already claims this same occurrence — most likely this instance's own leader-line or label furniture read a second time, not a second device; look before counting it` });
    }
    for (const m of unclaimed) {
      const sib = siblingOcc.find((sp) => Math.hypot(m.at[0] - sp.cx, m.at[1] - sp.cy) <= R);
      if (sib) { excluded.push({ at: m.at, tag: sib.key }); continue; }
      withheld.push({ ...m, reason: `the marker geometry matches but carries no "${tag}" tag within its footprint — an unlabeled instance or a shared marker shape; look before counting it` });
    }
    // matchSymbol's own near-matches remain questions. Exact nearby tag text
    // is noted but does not by itself promote sub-threshold geometry here.
    for (const w of rawWithheld) {
      const near = occ.some((o) => Math.hypot(w.at[0] - o.cx, w.at[1] - o.cy) <= R);
      withheld.push(near ? { ...w, reason: `${w.reason} — and the "${tag}" tag is drawn beside it` } : w);
    }
    return { matches, excluded, withheld };
  };

  const affineDisposition = classify(res.matches, res.withheld);
  let disposition = affineDisposition;
  let modelArbitration: SweepSheetResult["model_arbitration"];
  if (res.rigid_baseline) {
    const rigidDisposition = classify(res.rigid_baseline.matches, res.rigid_baseline.withheld);
    const arbitration = arbitrateTaggedSweepModels(
      rigidDisposition,
      affineDisposition,
      res.scaled ? res.scaled.footprint_px : fp.footprint,
    );
    disposition = arbitration;
    if (arbitration.rigid_preferred || arbitration.affine_added) {
      modelArbitration = {
        rigid_preferred: arbitration.rigid_preferred,
        affine_added: arbitration.affine_added,
      };
    }
  }
  const { matches, excluded, withheld } = disposition;
  const byPos = (a: { at: Point }, b: { at: Point }) => a.at[1] - b.at[1] || a.at[0] - b.at[0];
  matches.sort(byPos); excluded.sort(byPos); withheld.sort(byPos);
  // An occurrence sitting at (or right beside) opts.excludeCenter is the
  // seed's own shadow: matchSymbol suppresses it from res.matches AND
  // res.withheld before we ever see it (it's already counted — as the seed
  // — not an unexplained gap), so it must not fall through to text_only.
  const ex = opts.excludeCenter;
  const matchedBoxes = new Set(matches.map((match) => tagBoxKey(match.tag_at)));
  const text_only = occ
    .filter((o) => !matchedBoxes.has(tagBoxKey(o.bbox))
      && !withheld.some((w) => Math.hypot(w.at[0] - o.cx, w.at[1] - o.cy) <= R)
      && !(ex && Math.hypot(o.cx - ex[0], o.cy - ex[1]) <= R))
    .map((o) => ({ at: [Math.round(o.cx * 10) / 10, Math.round(o.cy * 10) / 10] as Point }));
  return {
    matches, excluded, withheld, text_only,
    candidates: res.candidates, complete: res.complete,
    ...(res.scaled ? { scaled: res.scaled } : {}),
    ...(modelArbitration ? { model_arbitration: modelArbitration } : {}),
  };
}

// ── same-tag corroborator discipline gate ───────────────────────────────────
// sweep_schedule_row: a tag's OTHER occurrence, on a different plan sheet, is
// only real corroborating evidence for the SAME symbol's own linework when
// it's a plausible second DRAWN INSTANCE of that symbol — real case found on
// itd-d1-lab (HUM-1, DFC-1): the tag's only other drawn occurrence anywhere
// sat on a different trade's own "enlarged" plan of the same room (a
// plumbing sheet's callout at the unit's water/condensate connection), which
// by the IDENTICAL doctrine the cross-discipline redundant-view collapse
// below already establishes is a reference to the SAME single physical
// device for another trade's own drawing — never a second occurrence of the
// mechanical symbol's own linework. Requiring it to recur there manufactured
// a false "linework does not recur" refusal on a tag that was genuinely,
// correctly, singly installed. `disciplineOfSheetNumber` is the identical
// first-token-of-the-sheet-number read `dedupeCrossDisciplineRoomViews`'s own
// caller and layers.ts's DISCIPLINES table already trust — extracted here so
// both the corroborator gate and the redundant-view collapse share one read,
// never two that could silently drift.
export function disciplineOfSheetNumber(sheetNumber: string | number | null | undefined): string | null {
  // Some sheet-number fixtures/graphs carry a bare numeric page ordinal
  // rather than a printed discipline-prefixed designation ("M101") — a
  // number has no discipline prefix to find, never a crash to throw.
  const m = /^[A-Z]{1,3}/.exec(String(sheetNumber ?? "").trim().toUpperCase());
  return m ? m[0] : null;
}

/** Among same-tag corroborator candidates (already sorted by the caller's
 * own preference — most occurrences first, ties by sheet order), pick the
 * first one that shares the anchor sheet's own AIA discipline — real
 * corroborating evidence, a plausible second drawn instance of the same
 * symbol. Returns null when the anchor's discipline IS known but no
 * candidate shares it: the caller's cue to treat the tag as having no
 * same-tag corroborator at all (same as a tag drawn exactly once anywhere),
 * falling through to cross-tag/uncorroborated handling rather than refusing
 * on a cross-discipline reference that was never going to recur. When the
 * anchor's own discipline can't be read at all (never guessed — no
 * classifiable sheet number), there is no cross-discipline distinction to
 * safely draw, so the caller's first candidate is returned unchanged — the
 * prior any-sheet behavior, exactly as before this gate existed. */
export function pickSameDisciplineCorroborator<T>(
  anchorSheetNumber: string | null | undefined,
  candidates: T[],
  sheetNumberOf: (c: T) => string | null | undefined,
): T | null {
  if (!candidates.length) return null;
  const anchorDisc = disciplineOfSheetNumber(anchorSheetNumber);
  if (!anchorDisc) return candidates[0];
  return candidates.find((c) => disciplineOfSheetNumber(sheetNumberOf(c)) === anchorDisc) ?? null;
}

// ── cross-sheet redundant room-view dedup ───────────────────────────────────
// A real, common drafting convention: two DIFFERENT SHEETS each draw their
// OWN "enlarged"/purpose-specific plan of the SAME physical room, redrawing
// whatever equipment sits in it for that sheet's own reference. A schedule
// row's tag drawn once on each sheet's own view of the SAME room is the SAME
// physical device, not one install per sheet — sweep_schedule_row's
// per-sheet fingerprint search has no way to know that on its own, since
// each sheet's tag occurrence independently clears the match bar on its own
// linework. This is a GENERIC pattern (any tag, any set that uses this
// convention), not specific to any one project, sheet, or tag — no
// filename/page/tag is named here. Two shapes of it are both real,
// confirmed corpus cases: CROSS-discipline (the original AC-1 bug — an
// M-series sheet and a P-series sheet both redrawing one physical device)
// and SAME-discipline-different-sheet (itd-d1-lab-mechanical.pdf's WC-1/
// S-2/US-2: P1.0 "PLUMBING FOUNDATION PLAN" underground rough-in and P2.0
// "PLUMBING FLOOR PLAN" above-floor fixture layout both redraw the SAME
// physical fixture at near-pixel-identical page coordinates) — collapseGroup
// (below) groups by SHEET, a strict generalization of grouping by discipline
// that catches both shapes identically; see its own comment for why this is
// provably backward-compatible with every discipline-keyed case.
//
// The signal used: the two occurrences sit in the SAME named/numbered room
// (via the existing room-tag reader, sheetgraph.ts's roomTags — the identical
// "digit(s) drawn near a bubble" pattern already trusted for room-finish
// takeoffs). `discipline` (M/P/E/… the standard "M3.0"/"P4.0" convention,
// read the same first-token-of-the-sheet-number way layers.ts's DISCIPLINES
// table reads a CAD layer name) is still required to be READABLE at all
// before an instance enters dedup — an instance on a sheet with no
// classifiable AIA-style sheet number is never guessed into this — but is no
// longer itself the collapse key. Two genuinely SEPARATE installed units
// sharing one tag would ordinarily sit in different rooms — that is what
// makes them separate installs — so "same room, same tag, different sheet"
// is a narrow, specific shape, not a general "trust the first count"
// heuristic.
//
// Never applied when: the two occurrences share a SHEET (a real repeat on
// one sheet's own drawing is a genuine separate-install signal, not a
// redrawn reference — left alone); no room can be confidently attributed to
// an occurrence (never guessed — see maxDist below); or only one sheet
// is represented in a room (nothing to collapse against). The kept count for
// a duplicated room is the LARGEST single-sheet count seen there — never
// the SUM (double/triple-counts the redundant views, the actual AC-1 bug)
// and never the smallest (a partial crop that only shows some of a room's
// real units must never silently undercut a fuller sibling view).
export interface RoomCandidate { tag: string; name: string; bbox: [number, number, number, number] }
export interface RoomSweepInstance<Id> {
  id: Id;
  sheet: string;
  /** Full title-block sheet number, when available. Paired discipline
   * overlays commonly share its numeric view suffix (MH121 / MP121). */
  sheetNumber?: string | null;
  /** Explicit building level parsed from the graph-classified plan title.
   * Distinct known levels are never duplicate views of one installation. */
  level?: string | null;
  /** Leading AIA discipline letters off the sheet's own title-block sheet
   *  number ("M3.0" → "M"); null when no sheet number was read — an
   *  attribution never guessed, so the instance never enters the dedup. */
  discipline: string | null;
  at: Point;
  /** The centre of the occurrence's own tag text, when known. Overlays of
   * one floor print a unit's tag where it was (040_IL's piping plans and
   * ventilation plan print SS-1 within 4 px of each other) while the matched
   * symbol geometry may be anchored at another point of the unit, up to
   * 120 px away; either position registers the redraw (AS-100). */
  tagAt?: Point;
  /** This occurrence's own sheet's rooms (sheetgraph.ts's roomTags output)
   *  and its full page size, so "nearest room" can be bounded to a plausible
   *  fraction of the sheet rather than ever crediting a room that merely
   *  happens to be the closest number ON A SHEET with no room genuinely near
   *  the mark (an unrelated title-block digit or grid bubble, e.g.). */
  rooms: RoomCandidate[];
  sheetWidthPx: number;
  sheetHeightPx: number;
  /** The sheet's place in the set: the earlier sheet keeps a redraw that
   * trade and count leave tied (AS-104). */
  ord?: number;
  /** Read only under the row's printed spelling (AS-107): a sheet whose
   * instances are all so read keeps a redraw only where no other can. */
  printed?: boolean;
}
export interface RedundantRoomView<Id> {
  id: Id;
  sheet: string;
  room: string;
  /** The discipline (and one of its sheets) whose count this duplicates. */
  keptDiscipline: string;
  keptSheet: string;
}

export interface TaggedViewLandmark {
  tag: string;
  at: Point;
}

export interface TaggedViewCaption {
  text: string;
  at: Point;
}

export interface TagClaimCoverage {
  claimed: number;
  rawMatches: number;
  segments: number;
}

/**
 * Rank fingerprints by evidence tied to the requested tag, not by generic
 * geometric hit count. More distinct claimed tag occurrences wins; equal
 * coverage prefers fewer unclaimed geometric hits, then the richer shape.
 */
export function prefersTagClaimCoverage(candidate: TagClaimCoverage, current: TagClaimCoverage | null): boolean {
  if (!current) return true;
  if (candidate.claimed !== current.claimed) return candidate.claimed > current.claimed;
  if (candidate.rawMatches !== current.rawMatches) return candidate.rawMatches < current.rawMatches;
  return candidate.segments > current.segments;
}

/**
 * Schedules whose marks identify individually numbered equipment rather
 * than repeatable type symbols. Repeated appearances of one such mark are
 * plan/section/detail references to the same scheduled unit.
 */
export function isIndividuallyMarkedEquipmentSchedule(title: string): boolean {
  const squashed = title.toUpperCase().replace(/[^A-Z0-9]/g, "");
  return /(?:AIRHANDLING|DEDICATEDOUT(?:SIDE|DOOR)AIR|FANCOIL|ENERGYRECOVERY|ROOFTOP|CONDENSINGUNIT|HEATPUMP|PUMP|BOILER|CHILLER|UNITHEATER|DEHUMIDIFIER|EXHAUSTFAN)/.test(squashed)
    && !/(?:DIFFUSER|GRILLE|REGISTER|FIXTURE|LUMINAIRE)/.test(squashed);
}

/**
 * Collapse repeated plan views drawn side-by-side on one sheet.
 *
 * Room attribution cannot distinguish these because both views may omit room
 * labels entirely. Instead, require a strong sheet-intrinsic registration
 * signal: at least four distinct schedule tags must occur exactly once in
 * each page half and retain the same coordinate on the orthogonal axis. This
 * is the characteristic shape of two system-specific overlays of one floor
 * plan (for example duct and piping), while ordinary repeated type marks are
 * excluded from the evidence because they occur more than once per half.
 *
 * Once that registration is proven, keep the larger count from either view,
 * never the sum and never the smaller partial view. Repeats within one view
 * remain untouched. Vertical and horizontal layouts are both supported.
 */
export function dedupeAlignedSameSheetViews<Id>(
  instances: Array<{ id: Id; at: Point }>,
  landmarks: TaggedViewLandmark[],
  sheetWidthPx: number,
  sheetHeightPx: number,
  captions: TaggedViewCaption[] = [],
): Id[] {
  if (instances.length < 2 || landmarks.length < 8) return [];

  type Axis = "vertical" | "horizontal";
  const captionKind = (text: string): "duct" | "pipe" | null =>
    /\bDUCT\b/i.test(text) ? "duct" : /\b(?:PIPE|PIPING)\b/i.test(text) ? "pipe" : null;
  const captionStem = (text: string): string =>
    text.toUpperCase().replace(/\b(?:DUCT|PIPE|PIPING)\b/g, "").replace(/[^A-Z0-9]+/g, " ").trim();
  let captionPair: [TaggedViewCaption, TaggedViewCaption] | null = null;
  for (const first of captions) {
    for (const second of captions) {
      if (first === second
        || !/\bENLARGED\s+PLANS?\b/i.test(first.text)
        || !/\bENLARGED\s+PLANS?\b/i.test(second.text)
        || captionKind(first.text) === null
        || captionKind(second.text) === null
        || captionKind(first.text) === captionKind(second.text)
        || captionStem(first.text) !== captionStem(second.text)) continue;
      captionPair = [first, second];
      break;
    }
    if (captionPair) break;
  }
  const captionAxis: Axis | null = captionPair
    ? Math.abs(captionPair[0].at[0] - captionPair[1].at[0]) >= Math.abs(captionPair[0].at[1] - captionPair[1].at[1])
      ? "vertical" : "horizontal"
    : null;
  const splitFor = (axis: Axis): number => captionPair && captionAxis === axis
    ? ((axis === "vertical" ? captionPair[0].at[0] + captionPair[1].at[0] : captionPair[0].at[1] + captionPair[1].at[1]) / 2)
    : (axis === "vertical" ? sheetWidthPx / 2 : sheetHeightPx / 2);
  const support = (axis: Axis): { aligned: number; paired: number } => {
    const byTag = new Map<string, TaggedViewLandmark[]>();
    for (const landmark of landmarks) {
      const tag = landmark.tag.trim().toUpperCase();
      const group = byTag.get(tag);
      if (group) group.push(landmark); else byTag.set(tag, [landmark]);
    }
    const split = splitFor(axis);
    const orthogonalTolerance = (axis === "vertical" ? sheetHeightPx : sheetWidthPx) * 0.03;
    let aligned = 0, paired = 0;
    for (const group of byTag.values()) {
      const first = group.filter((p) => (axis === "vertical" ? p.at[0] : p.at[1]) < split);
      const second = group.filter((p) => (axis === "vertical" ? p.at[0] : p.at[1]) >= split);
      if (first.length !== 1 || second.length !== 1) continue;
      paired++;
      const orthogonalDelta = Math.abs(
        (axis === "vertical" ? first[0].at[1] : first[0].at[0])
        - (axis === "vertical" ? second[0].at[1] : second[0].at[0]),
      );
      if (orthogonalDelta <= orthogonalTolerance) aligned++;
    }
    return { aligned, paired };
  };

  const verticalSupport = support("vertical");
  const horizontalSupport = support("horizontal");
  const axis: Axis = captionAxis ?? (verticalSupport.aligned >= horizontalSupport.aligned ? "vertical" : "horizontal");
  const evidence = axis === "vertical" ? verticalSupport : horizontalSupport;
  const split = splitFor(axis);
  if (evidence.aligned < 4 && !(captionPair && evidence.paired >= 4 && evidence.aligned >= 2)) return [];

  const first = instances.filter((p) => (axis === "vertical" ? p.at[0] : p.at[1]) < split);
  const second = instances.filter((p) => (axis === "vertical" ? p.at[0] : p.at[1]) >= split);
  if (!first.length || !second.length) return [];
  // Deterministic tie: retain the first (left/top) view.
  return (first.length >= second.length ? second : first).map((p) => p.id);
}

/** Fraction of the sheet's own diagonal a room's label must sit within to be
 * credited to a nearby occurrence — generous enough for a real "enlarged"
 * partial-sheet plan (which crops tightly around the one room it shows),
 * tight enough to reject an unrelated title-block/revision digit clear
 * across a full floor-plan sheet. */
const ROOM_ATTRIBUTION_MAX_DIAGONAL_FRAC = 0.2;

/** Shared "collapse a group of same-tag, multi-SHEET instances" decision —
 * keep the SHEET with the MOST occurrences in the group (never the sum,
 * never the fewest — the doctrine both the room-keyed and the
 * coordinate-keyed grouping below share); ties broken alphabetically by
 * sheet for full determinism. Returns nothing when the group is
 * single-sheet — a real repeat WITHIN one sheet's own drawing is a genuine
 * separate-install signal, never collapsed (test: "same tag, same room,
 * SAME discipline — a real repeat within one trade").
 *
 * Grouped by SHEET, not by discipline (2026-08-28, itd-d1-lab-mechanical.pdf
 * WC-1/S-2/US-2 shape): discipline was the original, narrower proxy this was
 * built against (the real AC-1 bug — an M-series sheet and a P-series sheet
 * both redrawing one physical device for their own trade's reference), but
 * the SAME redundant-view pattern also occurs WITHIN one discipline — real,
 * measured case: itd-d1-lab-mechanical.pdf's P1.0 "PLUMBING FOUNDATION PLAN"
 * (underground waste/vent rough-in coordination) and P2.0 "PLUMBING FLOOR
 * PLAN" (above-floor domestic water) both draw the SAME physical fixture
 * (WC-1 in "Rest. 102") at near-pixel-identical page coordinates (~7px
 * apart, RENDER_SCALE=2) — two different-PURPOSE plumbing plans of the
 * identical footprint, not two installed toilets. `discipline` remains the
 * ELIGIBILITY gate one level up (an instance with no readable AIA discipline
 * still never enters dedup at all — unchanged), but the actual collapse
 * key is the sheet itself, a strict generalization: every existing
 * cross-discipline case already had each discipline confined to its own
 * single sheet, so grouping by sheet reproduces every prior result exactly
 * (verified: all pre-existing dedupeCrossDisciplineRoomViews tests pass
 * unchanged) while additionally catching this same-discipline,
 * different-sheet shape the discipline-keyed grouping structurally could
 * not see. `keptDiscipline` is still reported (read off the kept sheet's own
 * instances) so callers/tests that care which TRADE view survived keep
 * working unchanged. */
function collapseGroup<Id, A extends { discipline: string | null; sheet: string; id: Id; ord?: number; printed?: boolean }>(
  group: A[], describeRoom: (kept: A) => string, ownTrade: string | null = null,
): RedundantRoomView<Id>[] {
  const levels = new Set(group.flatMap((entry) => {
    const level = (entry as A & { level?: string | null }).level;
    return level ? [level] : [];
  }));
  if (levels.size > 1) return [];
  const bySheet = new Map<string, A[]>();
  for (const a of group) {
    const arr = bySheet.get(a.sheet);
    if (arr) arr.push(a); else bySheet.set(a.sheet, [a]);
  }
  if (bySheet.size < 2) return [];
  // The unit's own trade's view keeps the redraw (AS-104), then a view read
  // under the sweep's own key (AS-107), then the view drawing it most, then
  // the earlier sheet; a sheet's key string (where "#24" sorted before "#6")
  // decides only what page order cannot.
  const otherTrade = (arr: A[]): number => ownTrade && arr[0].discipline?.[0] !== ownTrade ? 1 : 0;
  const printedOnly = (arr: A[]): number => arr.every((a) => a.printed) ? 1 : 0;
  const ordOf = (arr: A[]): number => arr[0].ord ?? Number.MAX_SAFE_INTEGER;
  const [keptSheet, keptGroup] = [...bySheet.entries()].sort(([sa, a], [sb, b]) =>
    otherTrade(a) - otherTrade(b) || printedOnly(a) - printedOnly(b) || b.length - a.length
    || ordOf(a) - ordOf(b) || sa.localeCompare(sb))[0];
  const keptDisc = keptGroup[0].discipline!;
  const out: RedundantRoomView<Id>[] = [];
  for (const [sheet, arr] of bySheet) {
    if (sheet === keptSheet) continue;
    for (const a of arr) out.push({ id: a.id, sheet: a.sheet, room: describeRoom(a), keptDiscipline: keptDisc, keptSheet });
  }
  return out;
}

/** How close (image px, same RENDER_SCALE throughout this pipeline, so a
 * real cross-sheet px distance is meaningful without a scale conversion) two
 * cross-discipline matches with NO attributable room must sit to be trusted
 * as the same physical device redrawn — not a room-sized radius (that would
 * risk crediting two genuinely different nearby devices), a tight one: real,
 * measured case (itd-d1-lab-mechanical.pdf's LEF-1, an exhaust fan serving a
 * building-wide riser with no room number drawn anywhere near it on EITHER
 * its M2.0 or P3.0 "enlarged" view) sits 9.2px apart. */
const COORD_ATTRIBUTION_MAX_PX = 40;

export function planLevelOfTitle(title: string): string | null {
  const text = title.trim().toUpperCase();
  const numbered = text.match(/\b(FIRST|SECOND|THIRD|FOURTH|FIFTH|\d+(?:ST|ND|RD|TH)?)\s+(?:FLOOR|LEVEL)\b/)
    || text.match(/\bLEVEL\s+(FIRST|SECOND|THIRD|FOURTH|FIFTH|\d+)\b/);
  if (numbered) {
    const aliases: Record<string, string> = {
      FIRST: "1", SECOND: "2", THIRD: "3", FOURTH: "4", FIFTH: "5",
    };
    return aliases[numbered[1]] || numbered[1].replace(/(?:ST|ND|RD|TH)$/, "");
  }
  if (/\bROOF\s+PLAN\b/.test(text)) return "ROOF";
  if (/\bBASEMENT\s+PLAN\b/.test(text)) return "BASEMENT";
  return null;
}

/** How far apart two cross-sheet occurrences sit: their matched geometry, or
 * their own tag text where both are known (AS-100), whichever is nearer. */
function redrawDistance<Id>(a: RoomSweepInstance<Id>, b: RoomSweepInstance<Id>): number {
  const byGeometry = Math.hypot(a.at[0] - b.at[0], a.at[1] - b.at[1]);
  return a.tagAt && b.tagAt ? Math.min(byGeometry, Math.hypot(a.tagAt[0] - b.tagAt[0], a.tagAt[1] - b.tagAt[1])) : byGeometry;
}

/** One view of an individually marked unit the sweep verified: its sheet's
 * trade (the discipline letter of its sheet number), whether its mark there
 * touches a room sensor's ring (AS-105), its geometry score, its page order. */
export interface IndividualView { trade: string | null; sensorLabel?: boolean; printed?: boolean; score: number; ord: number }

/** The view an individually marked unit counts on, of the views the sweep
 * verified: its own trade's sheet (AS-104), then a view whose mark does not
 * touch a room sensor's ring (AS-105: a thermostat lettered with the unit it
 * serves stands where the sensor is, as 004_MO's floor plans letter each
 * rooftop unit at its thermostat), then the best geometry, then the earlier
 * page. It only chooses among the unit's verified views, so it never changes
 * how many units a row counts. */
export function keptIndividualView<V extends IndividualView>(views: V[], ownTrade: string | null): V | undefined {
  const otherTrade = (view: V): number => ownTrade && view.trade !== ownTrade ? 1 : 0;
  return views.slice().sort((a, b) => otherTrade(a) - otherTrade(b)
    || (a.sensorLabel ? 1 : 0) - (b.sensorLabel ? 1 : 0)
    || (a.printed ? 1 : 0) - (b.printed ? 1 : 0)
    || b.score - a.score || a.ord - b.ord)[0];
}

export function dedupeCrossDisciplineRoomViews<Id>(instances: RoomSweepInstance<Id>[], ownTrade: string | null = null): RedundantRoomView<Id>[] {
  type Attributed = RoomSweepInstance<Id> & { room: RoomCandidate };
  const attributed: Attributed[] = [];
  const unattributed: RoomSweepInstance<Id>[] = [];
  const sheetPair = (a: string, b: string): string => a < b ? `${a}\0${b}` : `${b}\0${a}`;
  const differentKnownLevels = (a: RoomSweepInstance<Id>, b: RoomSweepInstance<Id>): boolean =>
    !!a.level && !!b.level && a.level !== b.level;
  const tightPairCounts = new Map<string, number>();
  for (let i = 0; i < instances.length; i++) {
    for (let j = i + 1; j < instances.length; j++) {
      if (instances[i].sheet === instances[j].sheet
        || differentKnownLevels(instances[i], instances[j])
        || redrawDistance(instances[i], instances[j]) > 30) continue;
      const key = sheetPair(instances[i].sheet, instances[j].sheet);
      tightPairCounts.set(key, (tightPairCounts.get(key) || 0) + 1);
    }
  }
  for (const inst of instances) {
    if (!inst.discipline) continue; // no discipline read at all — never enters either path
    let best: RoomCandidate | null = null, bestD = Infinity;
    if (inst.rooms.length) {
      const maxDist = ROOM_ATTRIBUTION_MAX_DIAGONAL_FRAC * Math.hypot(inst.sheetWidthPx, inst.sheetHeightPx);
      for (const r of inst.rooms) {
        const cx = (r.bbox[0] + r.bbox[2]) / 2, cy = (r.bbox[1] + r.bbox[3]) / 2;
        const d = Math.hypot(inst.at[0] - cx, inst.at[1] - cy);
        if (d < bestD) { bestD = d; best = r; }
      }
      if (!best || bestD > maxDist) best = null;
      // A bare one/two-digit token with no room name is weak enough to be a
      // keynote, detail number, or duct size. It must not collapse two
      // different plan sheets merely because both nearest-token reads happen
      // to say "12"; named rooms and conventional 3+ digit room tags retain
      // the existing attribution path.
      if (best && !best.name.trim() && /^\d{1,2}$/.test(best.tag.trim())) best = null;
    }
    if (best) attributed.push({ ...inst, room: best });
    else unattributed.push(inst); // no room credited — try coordinate proximity below, never guessed either way
  }
  const byRoom = new Map<string, Attributed[]>();
  for (const a of attributed) {
    const key = `${a.room.tag.trim().toUpperCase()}|${a.room.name.trim().toUpperCase()}`;
    const arr = byRoom.get(key);
    if (arr) arr.push(a); else byRoom.set(key, [a]);
  }
  const out: RedundantRoomView<Id>[] = [];
  for (const group of byRoom.values()) {
    out.push(...collapseGroup<Id, Attributed>(group, (a) => `${a.room.name ? `${a.room.name} ` : ""}${a.room.tag}`.trim(), ownTrade));
  }

  // Asymmetric attribution fallback: one drawing can carry a readable room
  // label while its registered counterpart omits it. A tight same-location
  // cross-sheet pair is still the same redraw; requiring both sides to be
  // either attributed or unattributed strands exactly this mixed case.
  const roomRedundant = new Set(out.map((entry) => entry.id));
  const mixed = [
    ...attributed.filter((entry) => !roomRedundant.has(entry.id)),
    ...unattributed,
  ];
  const mixedParent = Array.from({ length: mixed.length }, (_, i) => i);
  const mixedRoot = (i: number): number =>
    mixedParent[i] === i ? i : (mixedParent[i] = mixedRoot(mixedParent[i]));
  const attributedIds = new Set(attributed.map((entry) => entry.id));
  for (let i = 0; i < mixed.length; i++) {
    for (let j = i + 1; j < mixed.length; j++) {
      const distance = redrawDistance(mixed[i], mixed[j]);
      const asymmetric = attributedIds.has(mixed[i].id) !== attributedIds.has(mixed[j].id);
      // Extremely tight registration overrides contradictory nearest-room
      // reads only when another pair independently registers the same two
      // sheets. One coincidentally aligned device on different floors is
      // not enough evidence that the drawings are redundant overlays.
      const registeredPair = (tightPairCounts.get(sheetPair(mixed[i].sheet, mixed[j].sheet)) || 0) >= 2;
      if (mixed[i].sheet === mixed[j].sheet
        || differentKnownLevels(mixed[i], mixed[j])
        || !((distance <= 30 && registeredPair) || (asymmetric && distance <= COORD_ATTRIBUTION_MAX_PX))) continue;
      const ri = mixedRoot(i), rj = mixedRoot(j);
      if (ri !== rj) mixedParent[ri] = rj;
    }
  }
  const mixedClusters = new Map<number, RoomSweepInstance<Id>[]>();
  for (let i = 0; i < mixed.length; i++) {
    const r = mixedRoot(i);
    const arr = mixedClusters.get(r);
    if (arr) arr.push(mixed[i]); else mixedClusters.set(r, [mixed[i]]);
  }
  const mixedHandled = new Set<Id>();
  for (const cluster of mixedClusters.values()) {
    if (cluster.length < 2) continue;
    cluster.forEach((entry) => mixedHandled.add(entry.id));
    out.push(...collapseGroup<Id, RoomSweepInstance<Id>>(cluster, () => "(one view has no readable room — same-location redraw)", ownTrade));
  }

  // Coordinate-proximity fallback — ONLY for instances no room could be
  // credited to at all (never overrides a real room attribution above).
  // Simple connected-components clustering: two instances within
  // COORD_ATTRIBUTION_MAX_PX of each other join one cluster (transitively —
  // A near B near C clusters all three, same as the real drafting case
  // would produce for a 3+-discipline redraw), then the identical
  // multi-discipline collapse doctrine applies per cluster.
  const proximityCandidates = unattributed.filter((entry) => !mixedHandled.has(entry.id));
  const n = proximityCandidates.length;
  const parent = Array.from({ length: n }, (_, i) => i);
  const find = (i: number): number => (parent[i] === i ? i : (parent[i] = find(parent[i])));
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      if (!differentKnownLevels(proximityCandidates[i], proximityCandidates[j])
        && redrawDistance(proximityCandidates[i], proximityCandidates[j]) <= COORD_ATTRIBUTION_MAX_PX) {
        const ri = find(i), rj = find(j);
        if (ri !== rj) parent[ri] = rj;
      }
    }
  }
  const clusters = new Map<number, RoomSweepInstance<Id>[]>();
  for (let i = 0; i < n; i++) {
    const r = find(i);
    const arr = clusters.get(r);
    if (arr) arr.push(proximityCandidates[i]); else clusters.set(r, [proximityCandidates[i]]);
  }
  for (const cluster of clusters.values()) {
    out.push(...collapseGroup<Id, RoomSweepInstance<Id>>(cluster, () => "(no room drawn nearby — same-location redraw)", ownTrade));
  }

  // Paired discipline-overlay fallback. AIA sheet series commonly preserve
  // the numeric plan/view identity while changing only the discipline
  // letters (MH121 / MP121). When the same tag also lands within 5% of the
  // page diagonal on those paired sheets, registration is stronger than a
  // missing or noisy room label. This is not a suffix-only collapse.
  const alreadyRedundant = new Set(out.map((entry) => entry.id));
  const viewStem = (sheetNumber: string | null | undefined): string | null => {
    const m = /^[A-Z]{1,3}[- ]?(.+)$/.exec((sheetNumber || "").trim().toUpperCase());
    return m?.[1]?.replace(/[^A-Z0-9]/g, "") || null;
  };
  const byViewStem = new Map<string, RoomSweepInstance<Id>[]>();
  for (const inst of instances) {
    if (!inst.discipline || alreadyRedundant.has(inst.id)) continue;
    const stem = viewStem(inst.sheetNumber);
    if (!stem) continue;
    const arr = byViewStem.get(stem);
    if (arr) arr.push(inst); else byViewStem.set(stem, [inst]);
  }
  for (const group of byViewStem.values()) {
    if (new Set(group.map((entry) => entry.sheet)).size < 2) continue;
    const parent = Array.from({ length: group.length }, (_, i) => i);
    const root = (i: number): number => parent[i] === i ? i : (parent[i] = root(parent[i]));
    for (let i = 0; i < group.length; i++) {
      for (let j = i + 1; j < group.length; j++) {
        if (group[i].sheet === group[j].sheet) continue;
        const maxDist = Math.min(
          Math.hypot(group[i].sheetWidthPx, group[i].sheetHeightPx),
          Math.hypot(group[j].sheetWidthPx, group[j].sheetHeightPx),
        ) * 0.05;
        if (Math.hypot(group[i].at[0] - group[j].at[0], group[i].at[1] - group[j].at[1]) > maxDist) continue;
        const ri = root(i), rj = root(j);
        if (ri !== rj) parent[ri] = rj;
      }
    }
    const registered = new Map<number, RoomSweepInstance<Id>[]>();
    for (let i = 0; i < group.length; i++) {
      const r = root(i);
      const arr = registered.get(r);
      if (arr) arr.push(group[i]); else registered.set(r, [group[i]]);
    }
    for (const cluster of registered.values()) {
      const collapsed = collapseGroup<Id, RoomSweepInstance<Id>>(cluster, () => "(paired discipline-overlay sheets)", ownTrade);
      for (const entry of collapsed) {
        if (!alreadyRedundant.has(entry.id)) {
          alreadyRedundant.add(entry.id);
          out.push(entry);
        }
      }
    }
  }
  return out;
}
