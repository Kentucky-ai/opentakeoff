// One-Click Area — v1 geometry core (pure JS, no DOM; node-testable).
//
// Click inside a room → flood-fill bounded by the plan's vector linework →
// traced polygon, vertices snapped. The pipeline:
//   extractVectorGeometry  PDF op list → line segments + snap endpoints (image px)
//   buildMask              segments → downscaled 1-bit boundary raster
//   floodRegion            seed → bounded region (or "leak"/"tiny"/"boundary")
//   traceRegion            region → outer contour → RDP-simplified polygon (image px)
//
// Design constraints (CLOSEOUT_2026-06-11 §5): raster flood-fill bounded by the
// vector linework already extracted for snap; vertices snapped; the caller owns
// the propose → review → Create gate. Text never blocks fills (glyphs are showText
// ops, not constructPath). A single-pixel Bresenham barrier is 8-connected, which
// provably blocks the 4-connected scanline fill — no dilation, so the boundary
// sits ~half a mask px inside the drawn line (sub-inch at plan scales).
//
// Hatch (2026-07-05): hatch/poché strokes are constructPath linework too, so a
// naive mask traps the fill between hatch lines. The cure is a TIERED mask —
// walls plot bit 1, segments classified as hatch (regular runs of overlapping
// parallel rows — classifyHatchSegs) plot bit 2 — plus an escalating flood:
// the primary pass treats both as barrier (bit-identical to the original), and
// when it comes back trapped (tiny/boundary), predominantly hatch-bounded (a
// tile-grid cell), or MODERATELY hatch-bounded (a hatch-lined room — OT #32),
// a second pass re-floods with hatch transparent. The moderate tier is the only
// one bounded: it accepts the re-flood only if the area growth stays within a cap
// (grow-but-verify). If the escalated pass leaks, stays tiny, or balloons, the
// primary result stands — a misclassified wall can never make the tool worse
// than the strict mask.

export const MASK_MAX_DIM = 3000;   // working raster cap (Uint8 ≈ 6–7 MB)
// Below any real finished space (a broom closet is ~10 SF). One copy, three
// consumers: the detect_rooms drive's withhold floor (mcp/detect.js re-exports
// it), and — via minRoomCells — the calibrated sub-room escalation tier in
// floodRegion (canvas one-click and the vector tracer both pass it).
export const MIN_ROOM_SF = 5;

/** MIN_ROOM_SF converted to mask cells, or 0 when the sheet is uncalibrated.
 *  One mask cell's side = unitsPerPx/ws ft: 1 mask px = 1/ws image px, the
 *  image renders at the canvas's own 2 px/pt, and unitsPerPx is ft per canvas
 *  px at that same baseline. */
export function minRoomCells(unitsPerPx, ws) {
  if (!unitsPerPx || !ws) return 0;
  const cellFt = unitsPerPx / ws;
  return Math.ceil(MIN_ROOM_SF / (cellFt * cellFt));
}
const LEAK_FRACTION = 0.30;         // fill > 30% of the sheet ⇒ not an enclosed space
const TINY_PX = 30;                 // fill < 30 mask px ⇒ landed in dense linework
const MIN_THICK = 4;                // region bbox thinner than 4 mask px ⇒ hatch sliver, not a room
const CURVE_STEPS = 8;              // chords per bezier (door swings stay closed)
export const GAP_BRIDGE_MAX = 2;    // mask px — leak recovery seals drafting pinholes (≤ ~2r px), never doorways

// segment meta bits (extractVectorGeometry emits, classifyHatchSegs consumes)
export const SEG_CURVE = 1;         // bezier chord — never classified as hatch (door swings close gaps)
export const SEG_CLIP = 2;          // clip-only path (endPath) — invisible ink, never a wall
export const SEG_FILLONLY = 4;      // filled-not-stroked path (solid poché — outlines are never hatch)
// meta high nibble = device line width, ceil'd and capped at 15 (0 = hairline)

// hatch classification — a family is many similar-angle rows, regularly pitched,
// stacking tangentially; walls don't do that (see classifyHatchSegs)
export const HATCH_ANGLE_TOL = 2;      // deg — CAD hatch angle jitter is ≪ 1°
export const HATCH_MIN_RUN = 10;       // rows — fewer evenly-spaced parallels is plausibly walls
export const HATCH_MAX_PITCH = 24;     // mask px — keeps room-scale rhythm (demising walls) hard
export const HATCH_PITCH_TOL = 0.35;   // regularity band around the median pitch
export const HATCH_MIN_REGULAR = 0.7;  // fraction of gaps that must sit inside the band
export const HATCH_OVERLAP_FRAC = 0.5; // successive rows must overlap tangentially this much
export const ROW_EPS = 1.5;            // mask px — collinear/dashed pieces merge into one row
export const WIDE_PROTECT_RATIO = 2;   // heavier-pen member of a hairline family stays hard (wall overprint)
export const SPAN_PROTECT_RATIO = 3;   // a row spanning ≫ the run's median row is a wall riding the rhythm, not hatch
// Crossed-lattice tier (#653): a 2'×2' lay-in ceiling grid pitches at 2 ft,
// which at plan scales sits above HATCH_MAX_PITCH (1/4" on a 36" sheet: ~42
// mask px), so every grid line stayed hard and a click inside a reflected
// ceiling plan trapped in one tile. With the sheet calibrated, a family pitched
// up to this cap softens ONLY where it sits exactly on its lattice and a
// perpendicular lattice of the same pen runs through it (see
// classifyHatchSegs); a parallel rhythm with nothing crossing it — the
// demising walls the narrow cap protects — stays hard. 40/18 ft = 2.22 ft: the
// 2 ft module plus raster slop. Feet-true only, so buildMask passes it only
// when the sheet is calibrated (opts.ftPerPx); a 3 ft or 4 ft bay grid stays
// hard.
export const HATCH_LATTICE_MAX_PITCH_FT = 40 / 18;
export const LATTICE_MIN_RUN = 4;      // rows — a lattice run needs fewer rows: the crossing is the evidence
export const LATTICE_MIN_CROSSINGS = 2; // perpendicular lattice rows that must cross a stroke
export const HATCH_BOUND_FRAC = 0.7;   // ≥ this soft-bounded fraction ⇒ PREDOMINANTLY hatch (tile-grid cell): escalate unbounded
export const HATCH_ESCALATE_FRAC = 0.35; // MODERATE band [this, HATCH_BOUND_FRAC): grow-but-verify escalation (OT #32 — real hatch-lined rooms top out ~0.63, so 0.70 alone never fired). This is the Balanced-preset value; see escalationParams.
export const HATCH_GROWTH_MAX = 2.5;     // grow-but-verify cap: reject a walls-only escalation that balloons past this × the strict area (a misclassified wall would leak or overgrow). Balanced-preset value.

// Fill sensitivity — a single 0..1 knob the estimator can dial per drawing to
// trade spill-resistance against reach (the constants above are calibrated on one
// sheet/one CAD style; other plans hatch differently). It tunes ONLY the moderate
// escalation tier: how eagerly a hatch-bounded fill escalates (escalateFrac) and
// how much area growth that escalation may add (growthMax). The trapped and
// predominantly-soft tiers stay unbounded at every setting, so lowering
// sensitivity never regresses tile-grid recovery — it only narrows the moderate
// band, and at Strict it empties (reproducing the pre-moderate-tier behavior).
export const SENS_STRICT = 0;
export const SENS_BALANCED = 0.5;      // default: the calibrated (0.35, 2.5) pair
export const SENS_AGGRESSIVE = 1;
// Notch detents interpolated piecewise-linearly: [sensitivity, escalateFrac, growthMax].
const SENS_ANCHORS = [
  [SENS_STRICT, HATCH_BOUND_FRAC, 1.5],                     // moderate band empties (escalateFrac == HATCH_BOUND_FRAC) ⇒ pre-moderate-tier
  [SENS_BALANCED, HATCH_ESCALATE_FRAC, HATCH_GROWTH_MAX],   // calibrated on the sample plan (OT #32)
  [SENS_AGGRESSIVE, 0.20, 4.0],                            // cross more hatch, tolerate more growth
];
export function escalationParams(sensitivity) {
  const s = Math.max(0, Math.min(1, Number.isFinite(sensitivity) ? sensitivity : SENS_BALANCED));
  let a = SENS_ANCHORS[0], b = SENS_ANCHORS[SENS_ANCHORS.length - 1];
  for (let i = 1; i < SENS_ANCHORS.length; i++) { if (s <= SENS_ANCHORS[i][0]) { a = SENS_ANCHORS[i - 1]; b = SENS_ANCHORS[i]; break; } }
  const t = b[0] === a[0] ? 0 : (s - a[0]) / (b[0] - a[0]);
  return { escalateFrac: a[1] + (b[1] - a[1]) * t, growthMax: a[2] + (b[2] - a[2]) * t };
}

// ── 1. op-list walk ────────────────────────────────────────────────────────
// Same transform composition as the original snap extractor (save/restore/
// transform/constructPath), now also emitting SEGMENTS for the boundary mask
// plus one META byte per segment: curve/clip/fill bits + the device line width
// in the high nibble (setLineWidth / setGState "LW", scaled by the CTM). Form
// XObjects push/pop their matrix so hatch living inside a form lands where it
// draws. Also emits imageArea: total placed image area in device px² (scan/photo
// underlay detection — the raster-fallback trigger). `transform` is
// viewport.transform; OPS is pdfjs's op-code table (passed in so this module
// never imports pdfjs — node tests hand it a stub).
/** Rec. 709 luminance of a pdf.js stroke-color arg list, 0–255 (OT #260).
 *  Accepts the components as three args, one array or one typed array —
 *  pdf.js has emitted all three shapes across versions — and anything else
 *  returns null (the caller keeps its state). Rec. 709 rather than a plain
 *  mean so a green annotation layer does not read as light as a yellow one. */
export function strokeLuminance(args) {
  const first = args?.[0];
  const a = Array.isArray(first) || (ArrayBuffer.isView(first) && !(first instanceof DataView)) ? first : args;
  if (!a || a.length < 3) return null;
  const [r, g, b] = [a[0], a[1], a[2]].map((v) => (typeof v === "number" && Number.isFinite(v) ? v : NaN));
  if (Number.isNaN(r) || Number.isNaN(g) || Number.isNaN(b)) return null;
  // pdf.js emits 0–255; a 0–1 triple that reached here unscaled would read as
  // black — all three ≤ 1 is the darkest corner of the cube either way
  const k = r <= 1 && g <= 1 && b <= 1 ? 255 : 1;
  return Math.max(0, Math.min(255, Math.round((0.2126 * r + 0.7152 * g + 0.0722 * b) * k)));
}

export function extractVectorGeometry(opList, transform, OPS) {
  const points = [];
  const segs = [];
  const metaArr = [];
  // LUM (OT #260 port): per-segment STROKE luminance, 0–255, 1:1 with meta.
  // What lets the symbol label layer tell a thin grey leader from a black wall
  // (a one-pen sheet never chases leaders) and lets a sweep state a pen gate.
  // Additive: the flood and eval_rooms never read it.
  const lumArr = [];
  // SUBPATHS (OT #330 port): the drawn FIGURE per segment as a contiguous index
  // range + bbox + closed + paint flags — what makes path-level facts available
  // to the net engine's ink classifiers (lib/ink.js) at all. Additive: the
  // flood never reads it, so the mask path is byte-identical. A figure that
  // contributed no segment (a lone moveTo, a degenerate rect) is dropped.
  const subpaths = [];
  let sp = null;
  const sealSub = () => { if (sp && sp.i1 > sp.i0) subpaths.push(sp); sp = null; };
  const openSub = (flags, at) => {
    sealSub();
    const k = metaArr.length;
    sp = { i0: k, i1: k, x0: at[0], y0: at[1], x1: at[0], y1: at[1], closed: false, flags, fillLum: 0 };
  };
  const closeSub = () => { if (sp) sp.closed = true; };
  // every segment push goes through this, so a subpath's range and bbox can
  // never drift from what actually landed in segs
  const noteSeg = (a, b) => {
    if (!sp) return;
    sp.i1 = metaArr.length;
    if (a[0] < sp.x0) sp.x0 = a[0]; if (a[0] > sp.x1) sp.x1 = a[0];
    if (a[1] < sp.y0) sp.y0 = a[1]; if (a[1] > sp.y1) sp.y1 = a[1];
    if (b[0] < sp.x0) sp.x0 = b[0]; if (b[0] > sp.x1) sp.x1 = b[0];
    if (b[1] < sp.y0) sp.y0 = b[1]; if (b[1] > sp.y1) sp.y1 = b[1];
  };
  let imageArea = 0;
  let m = transform.slice();
  let lw = 1;                          // graphics-state line width (user space)
  // graphics-state stroke luminance: PDF's initial stroke colour is black, so
  // 0 is the right default; a pattern stroke states no single colour and
  // keeps whatever the state carried
  let lum = 0;
  // graphics-state FILL luminance (initial fill colour is black too). A fill-only path has no stroke: what it paints
  // is its fill, so that is the luminance it carries — the same rule backend/sheet_image.py applies ("filled-only
  // paths use their actual fill"). Reading the stroke state instead made every white knockout under a symbol (a text
  // mask, a symbol's white disc) a dark filled path with a black outline in the browser, and a GFCI's real filled
  // half indistinguishable from the plain duplex's.
  let fillLum = 0;
  const stack = [];
  // Form-XObject identity (symbol counting): pdf.js inlines a form's ops
  // between paintFormXObjectBegin/End on EVERY placement, and the inlined
  // coordinates are the form's own content stream — byte-identical across
  // placements of the same block. Hashing the span (fn codes + raw args;
  // the Begin's /Matrix and bbox are form-invariant too) therefore gives an
  // EXACT placement-invariant identity: two spans share an id iff they are
  // the same CAD block. Placement variance lives entirely in the CTM ops
  // BEFORE the Begin, which are outside the span. Emitted as `forms`:
  // {id, i0, i1 (segment index range), x0..y1 (device-px bbox), depth}.
  // Purely additive — segs/meta/subpaths are untouched, so the flood mask
  // and eval_rooms stay byte-identical.
  const forms = [];
  const formStack = [];
  const HB = new DataView(new ArrayBuffer(8));
  const mix = (h, i32) => Math.imul(h ^ i32, 16777619);
  const mixNum = (h, v) => {
    HB.setFloat64(0, v);
    return mix(mix(h, HB.getInt32(0)), HB.getInt32(4));
  };
  const mixVal = (h, v, depth) => {
    if (typeof v === "number") return mixNum(h, v);
    if (typeof v === "string") { for (let k = 0; k < v.length; k++) h = mix(h, v.charCodeAt(k)); return h; }
    if (typeof v === "boolean") return mix(h, v ? 1 : 2);
    if (v == null) return mix(h, 3);
    if (depth < 2 && (Array.isArray(v) || ArrayBuffer.isView(v))) {
      for (let k = 0; k < v.length; k++) h = mixVal(h, v[k], depth + 1);
      return h;
    }
    return mix(h, 5);                 // dicts / images: presence only
  };
  const foldOp = (fn, args) => {
    for (const f of formStack) {
      f.h = mix(f.h, fn);
      if (args) for (let k = 0; k < args.length; k++) f.h = mixVal(f.h, args[k], 0);
    }
  };
  // Marked-content / Optional Content (port of OpenTakeoff #85): a purely
  // SEQUENTIAL stack — not graphics state, so save/restore never touches it,
  // and a Form XObject with /OC arrives as its own begin/end pair around the
  // form's ops (the worker emits them), so the linear walk covers page content
  // and forms alike. Every begin pushes (−1 for non-OC marked content — it
  // still nests); every end pops; a segment is attributed to the NEAREST
  // enclosing OC layer. An unlayered sheet emits an empty table and all −1.
  const layerIds = [];
  const layerIdxById = new Map();
  const layerOfArr = [];
  const mcStack = [];
  let curLayer = -1;
  const layerIdxFor = (id) => {
    let k = layerIdxById.get(id);
    if (k === undefined) { k = layerIds.length; layerIds.push(id); layerIdxById.set(id, k); }
    return k;
  };
  const mul = (a, b) => [a[0] * b[0] + a[2] * b[1], a[1] * b[0] + a[3] * b[1], a[0] * b[2] + a[2] * b[3], a[1] * b[2] + a[3] * b[3], a[0] * b[4] + a[2] * b[5] + a[4], a[1] * b[4] + a[3] * b[5] + a[5]];
  const tx = (x, y) => [m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]];
  const fns = opList.fnArray, A = opList.argsArray;
  // the paint op FOLLOWS its path in the op stream (clip ops may sit between):
  // endPath = clip-only (invisible), fill/eoFill = filled-not-stroked
  // PDF.js can flush a path between moveTo and lineTo (or mid-curve)
  // at an operator-list chunk boundary. Adjacent chunks share one pen,
  // current point and paint operation. A paint ends the continuation.
  let lastChunk = -1, cur = null, start = null;
  const paintFlags = (i) => {
    if (i > lastChunk) {
      lastChunk = i;
      while (lastChunk + 1 < fns.length && fns[lastChunk + 1] === OPS.constructPath) lastChunk++;
    }
    i = lastChunk;
    for (let j = i + 1; j < fns.length && j <= i + 3; j++) {
      const f = fns[j];
      if (f === OPS.clip || f === OPS.eoClip) continue;
      if (f === OPS.endPath) return SEG_CLIP;
      if (f === OPS.fill || f === OPS.eoFill) return SEG_FILLONLY;
      break;                            // stroke / fillStroke / anything else
    }
    return 0;
  };
  for (let i = 0; i < fns.length; i++) {
    const fn = fns[i], args = A[i];
    // a Begin opens its span before folding, so its own (form-invariant)
    // /Matrix + bbox args join the hash; every op folds into every OPEN span,
    // so nesting works: an outer block's hash covers its sub-blocks verbatim
    if (fn === OPS.paintFormXObjectBegin) formStack.push({ h: 0x811c9dc5 | 0, i0: metaArr.length, depth: formStack.length });
    if (formStack.length) foldOp(fn, args);
    if (fn === OPS.save) stack.push([m.slice(), lw, lum, fillLum]);
    else if (fn === OPS.restore) { if (stack.length) { const s = stack.pop(); m = s[0]; lw = s[1]; lum = s[2]; fillLum = s[3]; } }
    else if (fn === OPS.transform) m = mul(m, args);
    else if (fn === OPS.setLineWidth) lw = args[0];
    else if (fn === OPS.setGState) { for (const pr of args[0] || []) if (pr && pr[0] === "LW") lw = pr[1]; }
    else if (fn === OPS.setStrokeRGBColor && args) { const L = strokeLuminance(args); if (L !== null) lum = L; }
    else if (fn === OPS.setFillRGBColor && args) { const L = strokeLuminance(args); if (L !== null) fillLum = L; }
    else if (fn === OPS.paintFormXObjectBegin) { stack.push([m.slice(), lw, lum, fillLum]); if (args && args[0]) m = mul(m, args[0]); }
    else if (fn === OPS.paintFormXObjectEnd) {
      if (stack.length) { const s = stack.pop(); m = s[0]; lw = s[1]; lum = s[2]; fillLum = s[3]; }
      const f = formStack.pop();
      // a form that drew no linework (text-only labels, image stamps) is not
      // a countable symbol — emit nothing for it
      if (f && metaArr.length > f.i0) {
        let bx0 = Infinity, by0 = Infinity, bx1 = -Infinity, by1 = -Infinity;
        for (let k = f.i0 * 4; k < metaArr.length * 4; k += 2) {
          const x = segs[k], y = segs[k + 1];
          if (x < bx0) bx0 = x; if (x > bx1) bx1 = x;
          if (y < by0) by0 = y; if (y > by1) by1 = y;
        }
        // the segment count rides in the id as a cheap second discriminator
        // against 32-bit hash collisions
        forms.push({
          id: `${(f.h >>> 0).toString(36)}:${metaArr.length - f.i0}`,
          i0: f.i0, i1: metaArr.length, x0: bx0, y0: by0, x1: bx1, y1: by1, depth: f.depth,
        });
      }
    }
    else if (fn === OPS.beginMarkedContent) { mcStack.push(-1); }
    else if (fn === OPS.beginMarkedContentProps) {
      // worker emits ["OC", data] where data is {type:"OCG", id}, an OCMD
      // ({ids, policy} / {expression}) or null. Attribute to a SINGLE stated
      // group only — a multi-group OCMD or an expression is a visibility rule,
      // not an authorship claim, and misattributing it would poison the roles.
      const data = args && args[0] === "OC" ? args[1] : null;
      let li = -1;
      if (data && typeof data === "object") {
        if (typeof data.id === "string" && data.id) li = layerIdxFor(data.id);
        else if (Array.isArray(data.ids) && data.ids.length === 1 && typeof data.ids[0] === "string" && data.ids[0]) li = layerIdxFor(data.ids[0]);
      }
      mcStack.push(li);
      if (li >= 0) curLayer = li;
    }
    else if (fn === OPS.endMarkedContent) {
      if (mcStack.length) {
        mcStack.pop();
        curLayer = -1;
        for (let k = mcStack.length - 1; k >= 0; k--) if (mcStack[k] >= 0) { curLayer = mcStack[k]; break; }
      }
    }
    else if (fn === OPS.paintImageXObject || fn === OPS.paintImageXObjectRepeat
      || fn === OPS.paintInlineImageXObject || fn === OPS.paintInlineImageXObjectGroup
      || fn === OPS.paintImageMaskXObject || fn === OPS.paintImageMaskXObjectGroup
      || fn === OPS.paintImageMaskXObjectRepeat) {
      // the CTM maps the image's unit square onto the placed rect — |det| is its
      // device-px area. Summed per sheet, it flags scan wrappers / photo underlays
      // (a plan-area scan covers most of the sheet; logos and stamps are ≪ 2%).
      imageArea += Math.abs(m[0] * m[3] - m[1] * m[2]);
    }
    else if (fn === OPS.constructPath) {
      const devW = Math.min(15, Math.max(0, Math.ceil((lw || 0) * Math.sqrt(Math.abs(m[0] * m[3] - m[1] * m[2])))));
      const flags = paintFlags(i) | (devW << 4);
      const ops = args[0], co = args[1];
      let c = 0;
      if (fns[i - 1] !== OPS.constructPath) { cur = null; start = null; }
      const pathLayer = curLayer;   // one path = one marked-content scope (#85 port)
      const pathLum = (flags & SEG_FILLONLY) ? fillLum : lum;   // a filled-not-stroked path is its fill; the colour cannot change mid-path
      const visit = (p) => { points.push(p); };
      const lineTo = (p) => { if (cur) { segs.push(cur[0], cur[1], p[0], p[1]); metaArr.push(flags); lumArr.push(pathLum); layerOfArr.push(pathLayer); noteSeg(cur, p); } cur = p; visit(p); };
      for (const op of ops) {
        if (op === OPS.moveTo) { cur = tx(co[c], co[c + 1]); start = cur; openSub(flags, cur); visit(cur); c += 2; }
        else if (op === OPS.lineTo) { lineTo(tx(co[c], co[c + 1])); c += 2; }
        else if (op === OPS.curveTo || op === OPS.curveTo2 || op === OPS.curveTo3) {
          // cubic bezier, sampled as chords; control points transform first
          // (affine maps commute with bezier interpolation)
          let p1, p2, p3;
          if (op === OPS.curveTo) { p1 = tx(co[c], co[c + 1]); p2 = tx(co[c + 2], co[c + 3]); p3 = tx(co[c + 4], co[c + 5]); c += 6; }
          else if (op === OPS.curveTo2) { p1 = cur; p2 = tx(co[c], co[c + 1]); p3 = tx(co[c + 2], co[c + 3]); c += 4; }
          else { p1 = tx(co[c], co[c + 1]); p2 = p3 = tx(co[c + 2], co[c + 3]); c += 4; }
          const p0 = cur || p1;
          // A curve op with NO current point (a path whose op stream opens
          // with curveTo2 — spec-invalid but real CAD exporters emit it;
          // Everett Station A-1.1 wedged One-Click on exactly this) has no
          // chord origin: p1 = cur = null for curveTo2, so p0 is null. Treat
          // the curve's endpoint as an implicit moveTo and emit no chords —
          // ONE degenerate path must never throw away the whole sheet's
          // vector index (the canvas caches the failure as sheet stats).
          if (!p0) { cur = p3; start = start || p3; visit(p3); continue; }
          for (let k = 1; k <= CURVE_STEPS; k++) {
            const t = k / CURVE_STEPS, u = 1 - t;
            const q = [
              u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
              u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1],
            ];
            if (cur) { segs.push(cur[0], cur[1], q[0], q[1]); metaArr.push(flags | SEG_CURVE); lumArr.push(pathLum); layerOfArr.push(pathLayer); noteSeg(cur, q); }
            cur = q;
          }
          visit(p3);
        }
        else if (op === OPS.closePath) { if (cur && start) { segs.push(cur[0], cur[1], start[0], start[1]); metaArr.push(flags); lumArr.push(pathLum); layerOfArr.push(pathLayer); noteSeg(cur, start); closeSub(); cur = start; } }
        else if (op === OPS.rectangle) {
          const x = co[c], y = co[c + 1], w = co[c + 2], h = co[c + 3]; c += 4;
          const q = [tx(x, y), tx(x + w, y), tx(x + w, y + h), tx(x, y + h)];
          openSub(flags, q[0]);                       // a rect is its own figure
          for (let k = 0; k < 4; k++) { const a = q[k], b = q[(k + 1) % 4]; segs.push(a[0], a[1], b[0], b[1]); metaArr.push(flags); lumArr.push(pathLum); layerOfArr.push(pathLayer); noteSeg(a, b); visit(a); }
          closeSub();
          cur = q[0]; start = q[0];
        }
      }
    }
  }
  sealSub();
  // layerOf/layerIds (#85 port): per-segment index into layerIds (−1 = outside
  // any Optional Content Group). The id→name/visibility mapping is the
  // CALLER's (getOptionalContentConfig on the document proxy) — this module
  // never resolves it, which is what keeps it pure.
  return { points, segs, meta: Uint8Array.from(metaArr), lum: Uint8Array.from(lumArr), imageArea, layerOf: Int32Array.from(layerOfArr), layerIds, subpaths, forms };
}

// ── 2. hatch classification ────────────────────────────────────────────────
// A hatch family is what walls never are: MANY same-angle rows (collinear
// pieces merged), REGULARLY pitched at fill scale, each row OVERLAPPING the
// next tangentially (hatch stacks; scattered parallel walls don't). Marks
// suspected hatch segments soft (1). Curve chords are exempt (door swings must
// keep closing gaps); clip-only paths are soft outright (invisible ink). Two
// wall guards inside a family: the EXTREMAL rows stay hard (tile/hatch edges
// coincide with walls), and heavier-pen members stay hard (wall overprint).
// A row sitting OFF the run's rhythm (both neighbouring gaps outside the pitch
// band) stays hard too: that is a same-pen wall line riding inside the pattern
// (a partition between two hatched rooms), not a hatch row.
//
// latticeCapPx (mask px, optional, > 0 arms it): the crossed-lattice tier. A
// second search, over LANES of rows pitched up to this cap, holds a row
// PENDING when it sits exactly on its lattice (onLattice); a pending stroke
// softens only when at least LATTICE_MIN_CROSSINGS rows of a perpendicular
// pending family drawn with the same pen run straight THROUGH it (a grid line
// ending ON a wall is not a crossing). Rows the narrow pass softened stay
// soft. Without it (0, the default) the result is exactly the single-cap pass.
export function classifyHatchSegs(segs, meta, ws, latticeCapPx = 0) {
  const n = segs.length >> 2;
  const soft = new Uint8Array(n);
  if (!meta || !n) return soft;
  const cand = [];
  for (let i = 0; i < n; i++) {
    const mt = meta[i];
    if (mt & SEG_CURVE) continue;
    if (mt & SEG_CLIP) { soft[i] = 1; continue; }
    // Filled-not-stroked outlines bound SOLID ink (wall poché). Their short
    // 0°/90° edges ride a tile grid's rhythm and would classify as hatch — but
    // making them transparent lets the escalated fill cross a solid black band
    // (the leak that turned hatched-room clicks into "dense linework" guards).
    // Hatch itself is stroked linework, so exempting fills costs nothing.
    if (mt & SEG_FILLONLY) continue;
    const x1 = segs[i * 4] * ws, y1 = segs[i * 4 + 1] * ws, x2 = segs[i * 4 + 2] * ws, y2 = segs[i * 4 + 3] * ws;
    const dx = x2 - x1, dy = y2 - y1;
    const len = Math.hypot(dx, dy);
    if (len < 0.75) continue;                    // sub-cell specks can't form rows
    let ang = Math.atan2(dy, dx) * 180 / Math.PI; // fold to [0,180): direction-free
    if (ang < 0) ang += 180; if (ang >= 180) ang -= 180;
    cand.push({ i, ang, x1, y1, x2, y2, w: meta[i] >> 4 });
  }
  if (cand.length < HATCH_MIN_RUN) return soft;
  cand.sort((a, b) => a.ang - b.ang);
  // sweep into angle clusters; a near-0° cluster merges with a near-180° one
  const clusters = [];
  let cl = [cand[0]];
  for (let k = 1; k < cand.length; k++) {
    if (cand[k].ang - cand[k - 1].ang <= HATCH_ANGLE_TOL) cl.push(cand[k]);
    else { clusters.push(cl); cl = [cand[k]]; }
  }
  clusters.push(cl);
  if (clusters.length > 1) {
    const first = clusters[0], last = clusters[clusters.length - 1];
    if (first[0].ang < HATCH_ANGLE_TOL && last[last.length - 1].ang > 180 - HATCH_ANGLE_TOL) {
      for (const s of last) s.ang -= 180;        // fold across the seam for the mean
      clusters[0] = last.concat(first);
      clusters.pop();
    }
  }
  const median = (arr) => { const a = arr.slice().sort((x, y) => x - y); return a[a.length >> 1]; };
  const lattice = Number.isFinite(latticeCapPx) && latticeCapPx > 0;
  const pending = lattice ? new Uint8Array(n) : null;
  const families = [];                                  // lattice families: axes + pending pieces sorted by d
  // a row whose gaps to BOTH neighbours fall outside the pitch band is off the
  // pattern's rhythm — a wall line riding the run, never hatch
  const offRhythm = (rows, k, med) =>
    Math.abs(rows[k].d - rows[k - 1].d - med) > med * HATCH_PITCH_TOL &&
    Math.abs(rows[k + 1].d - rows[k].d - med) > med * HATCH_PITCH_TOL;
  // the crossed-lattice tier asks more of a row than the band does: rows at
  // exactly ±p and a third at ±2p (interior), or — the last row before the
  // bounding wall, whose gap to the wall is shorter than p — three rows at
  // p, 2p, 3p on the other side (clipped edge). CAD grids are exact, so a
  // row's tolerance is ROW_EPS; a wall face a fraction of a module off the
  // pattern never qualifies.
  const onLattice = (R, k, p) => {
    const at = (m) => {
      const want = R[k].d + m * p;
      let lo = 0, hi = R.length - 1;
      while (lo <= hi) {
        const mid = (lo + hi) >> 1;
        if (Math.abs(R[mid].d - want) <= ROW_EPS) return true;
        if (R[mid].d < want) lo = mid + 1; else hi = mid - 1;
      }
      return false;
    };
    const pUp = R[k + 1].d - R[k].d, pDn = R[k].d - R[k - 1].d;
    if (at(1) && at(-1) && (at(2) || at(-2))) return true;
    return (at(1) && at(2) && at(3) && pDn <= p + ROW_EPS) || (at(-1) && at(-2) && at(-3) && pUp <= p + ROW_EPS);
  };
  for (const members of clusters) {
    if (members.length < (lattice ? LATTICE_MIN_RUN : HATCH_MIN_RUN)) continue;
    let sum = 0; for (const s of members) sum += s.ang;
    const th = (sum / members.length) * Math.PI / 180;
    const dxu = Math.cos(th), dyu = Math.sin(th);      // along the family
    const nxu = -dyu, nyu = dxu;                        // across it
    const rowsIn = members.map((s) => ({
      s,
      d: ((s.x1 + s.x2) / 2) * nxu + ((s.y1 + s.y2) / 2) * nyu,
      t0: Math.min(s.x1 * dxu + s.y1 * dyu, s.x2 * dxu + s.y2 * dyu),
      t1: Math.max(s.x1 * dxu + s.y1 * dyu, s.x2 * dxu + s.y2 * dyu),
    })).sort((a, b) => a.d - b.d);
    // collinear/dashed pieces at the same offset merge into one ROW
    const rows = [];
    let row = { d: rowsIn[0].d, t0: rowsIn[0].t0, t1: rowsIn[0].t1, segs: [rowsIn[0].s] };
    for (let k = 1; k < rowsIn.length; k++) {
      const r = rowsIn[k];
      if (r.d - row.d <= ROW_EPS) { row.t0 = Math.min(row.t0, r.t0); row.t1 = Math.max(row.t1, r.t1); row.segs.push(r.s); }
      else { rows.push(row); row = { d: r.d, t0: r.t0, t1: r.t1, segs: [r.s] }; }
    }
    rows.push(row);
    // judge one lane of rows (see runs below): regular pitch, guards, soften
    const fam = { ang: 0, dxu, dyu, nxu, nyu, pieces: [] };
    const flushRun = (R) => {                           // one lane's rows, in d order
      const a = 0, b = R.length - 1;
      const gaps = [];
      for (let k = a + 1; k <= b; k++) gaps.push(R[k].d - R[k - 1].d);
      const med = median(gaps);
      if (!med) return;
      // the lattice pass: feet-true cap; rows the narrow pass already
      // softened are left as they are (see the piece loop below)
      if (tier === "lattice" && med > latticeCapPx) return;
      let reg = 0; for (const g of gaps) if (Math.abs(g - med) <= med * HATCH_PITCH_TOL) reg++;
      if (reg / gaps.length < HATCH_MIN_REGULAR) return;
      const widths = [];
      for (let k = a; k <= b; k++) for (const s of R[k].segs) widths.push(s.w);
      const modalW = Math.max(1, median(widths));
      // hatch rows span a room; a wall at the family's angle spans the wing.
      // A row much longer than the run's median is a wall riding the pattern's
      // rhythm — softening it would let the escalated fill breach the room.
      const spans = [];
      for (let k = a; k <= b; k++) spans.push(R[k].t1 - R[k].t0);
      const medSpan = Math.max(1, median(spans));
      for (let k = a + 1; k < b; k++) {                 // extremal rows stay hard
        if (R[k].t1 - R[k].t0 > SPAN_PROTECT_RATIO * medSpan) continue;
        if (offRhythm(R, k, med)) continue;
        if (tier === "lattice" && !onLattice(R, k, med)) continue;
        for (const s of R[k].segs)
          if (s.w < WIDE_PROTECT_RATIO * modalW) {
            if (tier === "lattice") {
              // every lattice row can CROSS another family; only rows the
              // narrow pass left hard are pending promotion themselves
              if (!soft[s.i]) pending[s.i] = 1;
              fam.pieces.push({ i: s.i, row: R[k], d: R[k].d, w: s.w, t0: Math.min(s.x1 * dxu + s.y1 * dyu, s.x2 * dxu + s.y2 * dyu), t1: Math.max(s.x1 * dxu + s.y1 * dyu, s.x2 * dxu + s.y2 * dyu) });
            } else soft[s.i] = 1;
          }
      }
    };
    // The narrow pass takes maximal RUNS of consecutive rows — pitched within
    // the cap AND each stacking tangentially on the one before.
    const runs = (cap, minRun) => {
      let a = 0;
      for (let k = 1; k <= rows.length; k++) {
        const brk = k === rows.length || rows[k].d - rows[k - 1].d > cap || (() => {
          const ov = Math.min(rows[k].t1, rows[k - 1].t1) - Math.max(rows[k].t0, rows[k - 1].t0);
          return ov < HATCH_OVERLAP_FRAC * Math.min(rows[k].t1 - rows[k].t0, rows[k - 1].t1 - rows[k - 1].t0);
        })();
        if (brk) { if (k - a >= minRun) flushRun(rows.slice(a, k)); a = k; }
      }
    };
    // The lattice pass takes LANES instead: a row that does not stack on its
    // d-neighbour may still continue an earlier lane it does stack on. Two
    // rooms gridded side by side, out of phase (each grid laid out from its
    // own wall), interleave in d (A, B, A, B…) and never overlap their
    // neighbour — as consecutive runs neither room ever formed one. A row
    // stacking on several lanes (a wall spanning both rooms) joins each. Lanes
    // are looser than runs, which is why only the lattice pass uses them: its
    // rows must also sit exactly on the lattice and be crossed by another.
    const lanes = (cap, minRun) => {
      const stacks = (r, q) => Math.min(r.t1, q.t1) - Math.max(r.t0, q.t0) >= HATCH_OVERLAP_FRAC * Math.min(r.t1 - r.t0, q.t1 - q.t0);
      const all = [];
      let open = [];
      for (let k = 0; k < rows.length; k++) {
        const r = rows[k];
        open = open.filter((L) => r.d - L[L.length - 1].d <= cap);
        let joined = false;
        for (const L of open) if (stacks(r, L[L.length - 1])) { L.push(r); joined = true; }
        if (joined) continue;
        // a new lane opens on the row(s) just before it that it stacks on —
        // the wall the second room's grid starts from closes that lane too
        let j = k - 1;
        while (j >= 0 && r.d - rows[j].d <= cap) j--;
        const L = [];
        for (let q = j + 1; q < k; q++) if (stacks(r, rows[q])) L.push(rows[q]);
        L.push(r);
        all.push(L); open.push(L);
      }
      for (const L of all) if (L.length >= minRun) flushRun(L);
    };
    let tier = "hatch";
    runs(HATCH_MAX_PITCH, HATCH_MIN_RUN);
    if (lattice) {
      tier = "lattice";
      fam.ang = sum / members.length;
      lanes(latticeCapPx, LATTICE_MIN_RUN);
      if (fam.pieces.length) { fam.pieces.sort((p, q) => p.d - q.d); families.push(fam); }
    }
  }
  if (lattice && families.length > 1) {
    // a pending stroke softens when ≥ LATTICE_MIN_CROSSINGS rows of a
    // perpendicular lattice family, same pen, run straight through it —
    // strictly inside the stroke's own span, and extending past it on both
    // sides (a grid row that merely ENDS on a wall does not count)
    const M = 1;                                        // mask px — a crossing, not a touch
    const promote = [];
    for (const A of families) for (const pa of A.pieces) {
      const i = pa.i;
      if (!pending[i]) continue;
      const x1 = segs[i * 4] * ws, y1 = segs[i * 4 + 1] * ws, x2 = segs[i * 4 + 2] * ws, y2 = segs[i * 4 + 3] * ws;
      let crossings = 0;
      for (const B of families) {
        if (B === A) continue;
        const dAng = Math.abs(((A.ang - B.ang) % 180 + 180) % 180 - 90);
        if (dAng > HATCH_ANGLE_TOL) continue;
        const da = x1 * B.nxu + y1 * B.nyu, db = x2 * B.nxu + y2 * B.nyu;
        const d0 = Math.min(da, db) + M, d1 = Math.max(da, db) - M;
        const t = ((x1 + x2) / 2) * B.dxu + ((y1 + y2) / 2) * B.dyu;
        const P = B.pieces;
        let lo = 0, hi = P.length;
        while (lo < hi) { const mid = (lo + hi) >> 1; if (P[mid].d < d0) lo = mid + 1; else hi = mid; }
        let lastRow = -1;
        for (let r = lo; r < P.length && P[r].d <= d1; r++) {
          const p = P[r];
          if (p.row === lastRow || p.w !== pa.w || !(p.t0 < t - M && p.t1 > t + M)) continue;
          lastRow = p.row;
          if (++crossings >= LATTICE_MIN_CROSSINGS) break;
        }
        if (crossings >= LATTICE_MIN_CROSSINGS) break;
      }
      if (crossings >= LATTICE_MIN_CROSSINGS) promote.push(i);
    }
    for (const i of promote) soft[i] = 1;               // decided on the pending state alone, so order-free
  }
  return soft;
}

// ── 2b. wall-weight tier (#98) ─────────────────────────────────────────────
// The failure this fixes, from a live drive on the PF A1.0 equipment plan
// (59,813 paths): the width histogram is bimodal — ~72k segments at ≤0.24pt
// (equipment, fixtures, furniture) against ~63k at 0.96pt (walls). The mask
// treats every stroke as a barrier, so a flood seeded in the room traps inside
// a treadmill instead of finding the room.
//
// Fix: the pen tells you what is structure. Segments strictly lighter than the
// sheet's dominant pen become SOFT (bit 2, exactly like hatch), and the
// existing escalating grow-but-verify flood does the rest — no new fill logic,
// no new failure mode, because a softened wall that actually mattered shows up
// as a leak and gets rejected.
//
// Self-gating on evidence, so a clean plan is untouched: if almost everything
// is at the dominant weight there is no lighter class to soften and this is a
// no-op. Two guards borrowed from the hatch classifier, for the same reasons:
// curves (door swings) and filled poché outlines are never softened, and a
// segment far LONGER than its peers stays hard — a long hairline is a demising
// line doing a wall's job, not equipment.
// The invariant this rests on: drafters draw walls with the HEAVIEST pen on the
// sheet. Not the most common one — on an equipment-dense plan the walls are a
// small minority by count (the live sheet: 63k wall segments against 72k
// hairlines), which is precisely the case this tier exists for. So the
// structural class is the top width present, subject to it being real rather
// than one stray segment.
//
// Walls are a BAND, not one width (seen on a church plan set): CMW draws
// 0.96pt partitions under a 1.44pt envelope, and "strictly lighter than the
// heaviest pen" softened every partition on the sheet — the walls-only
// re-flood then leaked and the strict tile-cell result stood at ~1 SF. The
// softening floor is the DOMINANT light class (here the 0.48pt whole-floor
// tile hatch, thousands of segments): anything between it and the heaviest
// pen is wall-family ink and stays hard. On a sheet whose dominant light
// class sits directly under the wall pen, this is byte-identical to the old
// rule.
export const WALL_MODE_MIN_SHARE = 0.02;   // …and not a lone title-block border
export const WALL_MODE_MIN_COUNT = 8;
export const WALL_SOFT_MIN_SHARE = 0.25;   // engage only when the light class is really a class
// Deliberately loose. An equipment plan really can be ~90% hairlines, so a
// tight ceiling here refuses to engage exactly where the tier is needed. The
// thing that actually protects against softening real walls is not this number
// — it is the escalating flood's grow-but-verify cap downstream: a softened
// wall that mattered produces a leak, and a leak is REJECTED. Over-softening
// costs a refusal, never a wrong quantity. This only catches the degenerate
// case where a stray heavy class would soften literally everything.
export const WALL_SOFT_MAX_SHARE = 0.97;
export const WALL_SPAN_PROTECT = 3;        // × median soft length — a long hairline stays hard
// Span-protect yields to CROWDING: a whole-floor tile hatch
// draws courses as long as the room — every course tripped span-protect and
// stayed hard, fencing the flood inside one tile cell. A long light segment
// riding a pattern rhythm has same-angle neighbours at pattern offsets on
// BOTH sides — it's interior to a field. A wall face also has parallels (its
// partner face, chase studs, casework against it) but they all sit on ONE
// side, the cavity side; the room side is clear. Requiring both sides is what
// lets the tile courses soften without ever softening a sound-wall face
// (softening those sent the flood into the wall cavity — the jagged-edge
// autopsy on this same sheet). Field-edge courses stay hard by the same
// one-sided logic, matching the hatch classifier's extremal-row doctrine.
export const WALL_CROWD_NEIGHBORS = 1;     // parallel neighbours needed PER SIDE
export const WALL_CROWD_ANGLE_TOL = 2;     // deg — same jitter budget as hatch
export const WALL_CROWD_OVERLAP = 0.5;     // tangential overlap ≥ this × the neighbour's span

export function classifyWallWeight(segs, meta, ws) {
  const n = segs.length >> 2;
  const soft = new Uint8Array(n);
  if (!meta || !n) return soft;
  const cand = [];
  const hist = new Array(16).fill(0);
  for (let i = 0; i < n; i++) {
    const mt = meta[i];
    if (mt & (SEG_CURVE | SEG_CLIP | SEG_FILLONLY)) continue;   // same exemptions as hatch
    const w = mt >> 4;
    const x1 = segs[i * 4] * ws, y1 = segs[i * 4 + 1] * ws;
    const x2 = segs[i * 4 + 2] * ws, y2 = segs[i * 4 + 3] * ws;
    const len = Math.hypot(x2 - x1, y2 - y1);
    if (len < 0.75) continue;                                    // sub-cell specks bound nothing
    let ang = Math.atan2(y2 - y1, x2 - x1) * 180 / Math.PI;
    if (ang < 0) ang += 180; if (ang >= 180) ang -= 180;
    cand.push({ i, w, len, ang, mx: (x1 + x2) / 2, my: (y1 + y2) / 2, x1, y1, x2, y2 });
    hist[w]++;
  }
  if (cand.length < HATCH_MIN_RUN) return soft;
  let wallW = -1;
  for (let w = 15; w >= 0; w--) {
    if (hist[w] >= WALL_MODE_MIN_COUNT && hist[w] / cand.length >= WALL_MODE_MIN_SHARE) { wallW = w; break; }
  }
  if (wallW <= 0) return soft;                                   // no heavier class to be lighter than
  // the wall band's floor: the dominant light class caps the softening
  let domLight = 0, domCount = -1;
  for (let w = 0; w < wallW; w++) if (hist[w] > domCount) { domCount = hist[w]; domLight = w; }
  const lighter = cand.filter((c) => c.w <= domLight);
  const share = lighter.length / cand.length;
  // clean sheet (nothing meaningfully lighter) or a fluke heavy class (nearly
  // everything is lighter, so the "walls" would be what we soften): no-op
  if (share < WALL_SOFT_MIN_SHARE || share > WALL_SOFT_MAX_SHARE) return soft;
  const lens = lighter.map((c) => c.len).sort((a, b) => a - b);
  const medLen = Math.max(1, lens[lens.length >> 1]);
  // a long light seg is a demising line UNLESS it's riding a pattern rhythm —
  // same-angle neighbours at pattern offsets on BOTH sides
  const crowded = (c) => {
    const th = c.ang * Math.PI / 180;
    const dxu = Math.cos(th), dyu = Math.sin(th), nxu = -dyu, nyu = dxu;
    const cT0 = Math.min(c.x1 * dxu + c.y1 * dyu, c.x2 * dxu + c.y2 * dyu);
    const cT1 = Math.max(c.x1 * dxu + c.y1 * dyu, c.x2 * dxu + c.y2 * dyu);
    let above = 0, below = 0;
    for (const o of lighter) {
      if (o === c) continue;
      let dAng = Math.abs(o.ang - c.ang); if (dAng > 90) dAng = 180 - dAng;
      if (dAng > WALL_CROWD_ANGLE_TOL) continue;
      const off = (o.mx - c.mx) * nxu + (o.my - c.my) * nyu;
      const mag = Math.abs(off);
      if (mag < 0.75 || mag > HATCH_MAX_PITCH) continue;
      const oT0 = Math.min(o.x1 * dxu + o.y1 * dyu, o.x2 * dxu + o.y2 * dyu);
      const oT1 = Math.max(o.x1 * dxu + o.y1 * dyu, o.x2 * dxu + o.y2 * dyu);
      const ov = Math.min(cT1, oT1) - Math.max(cT0, oT0);
      if (ov < WALL_CROWD_OVERLAP * (oT1 - oT0)) continue;
      if (off > 0) above++; else below++;
      if (above >= WALL_CROWD_NEIGHBORS && below >= WALL_CROWD_NEIGHBORS) return true;
    }
    return false;
  };
  for (const c of lighter) {
    if (c.len <= WALL_SPAN_PROTECT * medLen || crowded(c)) soft[c.i] = 1;
  }
  return soft;
}

// ── 2c. door-chord synthesis (#98) ─────────────────────────────────────────
// The second live failure: door swings don't seal. Flattened bezier chords only
// bound an opening when the arc happens to span jamb to jamb; real plans leave
// a gap, so the flood walks out through the doorway and swallows the corridor
// (one live trace took the whole tanning wing through open cell doorways).
//
// Fix: read the opening geometrically and draw the barrier the drafter implied.
// A doorway is a GAP IN A WALL — so the two jambs are free ends (nothing
// continues past them), they sit a door's width apart, and the walls they
// belong to are collinear with the gap between them. That last condition is
// what keeps this from stitching a 3-ft alcove shut: two free ends facing each
// other across a room are not collinear with their own walls.
//
// The caller supplies the door-width range in mask px, because only the caller
// knows the drawing scale. No calibration, no synthesis — guessing what three
// feet is would be worse than leaving the doorway open, since an invented
// barrier carves real floor area off the takeoff silently.
export const DOOR_MIN_FT = 2.0;         // a 2'-0" door is the narrowest worth sealing
export const DOOR_MAX_FT = 4.5;         // past this it is an opening, not a door — and sealing an
                                        // opening invents floor area that isn't there
export const DOOR_FREE_END_EPS = 1.5;   // mask px — endpoints closer than this are a chained joint
export const DOOR_COLLINEAR_COS = 0.87; // ≈30° — chord must continue the wall line
export const DOOR_MAX_CHORDS = 400;     // blowup guard on pathological sheets

/**
 * Door-width range in IMAGE px from the sheet's calibration (feet per image px).
 * ONE definition, shared by the canvas and the MCP tracer, so the two can never
 * seal different doorways. Returns null uncalibrated — without a scale we don't
 * know what three feet is, and an invented barrier silently carves real floor
 * area out of the takeoff. Leaving the doorway open is the honest failure.
 */
export function doorChordOpts(ftPerPx) {
  if (!(ftPerPx > 0)) return null;
  return { minGapPx: DOOR_MIN_FT / ftPerPx, maxGapPx: DOOR_MAX_FT / ftPerPx };
}

export function synthesizeDoorChords(segs, meta, ws, opts = {}) {
  const { minGapPx = 0, maxGapPx = 0, requireSwing = true } = opts;
  const out = { segs: [], meta: [] };
  const n = segs.length >> 2;
  if (!n || !(maxGapPx > minGapPx) || !(maxGapPx > 0)) return out;

  // free ends of hard, straight linework, each carrying the direction its wall
  // runs AWAY from the end (that is the line the doorway interrupts)
  const ends = [];
  const curveMids = [];
  for (let i = 0; i < n; i++) {
    const mt = meta ? meta[i] : 0;
    const ax = segs[i * 4] * ws, ay = segs[i * 4 + 1] * ws;
    const bx = segs[i * 4 + 2] * ws, by = segs[i * 4 + 3] * ws;
    if (mt & SEG_CURVE) { curveMids.push([(ax + bx) / 2, (ay + by) / 2]); continue; }
    if (mt & SEG_CLIP) continue;
    const len = Math.hypot(bx - ax, by - ay);
    if (len < 1) continue;
    const w = mt >> 4;
    ends.push({ x: ax, y: ay, dx: (bx - ax) / len, dy: (by - ay) / len, w });
    ends.push({ x: bx, y: by, dx: (ax - bx) / len, dy: (ay - by) / len, w });
  }
  if (!ends.length) return out;

  const cell = Math.max(1, maxGapPx);
  const grid = new Map();
  const key = (x, y) => `${Math.floor(x / cell)},${Math.floor(y / cell)}`;
  for (let k = 0; k < ends.length; k++) {
    const kk = key(ends[k].x, ends[k].y);
    let b = grid.get(kk);
    if (!b) grid.set(kk, (b = []));
    b.push(k);
  }
  const near = (x, y, r) => {
    const hits = [];
    const cx = Math.floor(x / cell), cy = Math.floor(y / cell);
    const rr = Math.max(1, Math.ceil(r / cell));
    for (let dx = -rr; dx <= rr; dx++) for (let dy = -rr; dy <= rr; dy++)
      for (const k of grid.get(`${cx + dx},${cy + dy}`) || []) hits.push(k);
    return hits;
  };
  // an endpoint that another segment continues from is a joint, not a jamb
  const isFree = (k) => {
    const e = ends[k];
    for (const j of near(e.x, e.y, DOOR_FREE_END_EPS)) {
      if (j === k || (j >> 1) === (k >> 1)) continue;            // itself / its own other end
      if (Math.hypot(ends[j].x - e.x, ends[j].y - e.y) <= DOOR_FREE_END_EPS) return false;
    }
    return true;
  };
  const swingNear = (mx, my) => {
    if (!requireSwing) return true;
    for (const [cxm, cym] of curveMids) if (Math.hypot(cxm - mx, cym - my) <= maxGapPx) return true;
    return false;
  };

  const free = [];
  for (let k = 0; k < ends.length; k++) if (isFree(k)) free.push(k);
  const seen = new Set();
  for (const k of free) {
    if (out.segs.length >= DOOR_MAX_CHORDS * 4) break;
    const a = ends[k];
    for (const j of near(a.x, a.y, maxGapPx)) {
      if (j <= k || (j >> 1) === (k >> 1)) continue;
      const b = ends[j];
      const gx = b.x - a.x, gy = b.y - a.y;
      const gap = Math.hypot(gx, gy);
      if (gap < minGapPx || gap > maxGapPx) continue;
      if (!isFree(j)) continue;
      const ux = gx / gap, uy = gy / gap;
      // the chord has to CONTINUE both walls: each jamb's wall runs back along
      // the gap line, away from the opening
      if (-(a.dx * ux + a.dy * uy) < DOOR_COLLINEAR_COS) continue;
      if ((b.dx * ux + b.dy * uy) < DOOR_COLLINEAR_COS) continue;
      const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
      if (!swingNear(mx, my)) continue;
      const id = `${Math.round(mx)},${Math.round(my)}`;
      if (seen.has(id)) continue;
      seen.add(id);
      // emitted in the caller's segment space (buildMask re-applies ws)
      out.segs.push(a.x / ws, a.y / ws, b.x / ws, b.y / ws);
      out.meta.push((Math.max(a.w, b.w) & 15) << 4);   // hard, at the jambs' pen weight
    }
  }
  return out;
}

/** Ring-level door correction (#229, shared by the canvas traceRing and the
 * agent vector tier — ONE threshold rule): drop traced vertices that hug stated DOOR ink
 * (role 7 — swing arcs, leaves, frames) and join the survivors. The surviving
 * neighbors sit on the wall faces at the jambs, so the crossing lands straight
 * at the THRESHOLD — where flooring actually stops — instead of following the
 * symbolic swing. Ring-level on purpose: skipping door ink in the MASK opened
 * the wall cavity (the arc also plugs the poché mouth; measured on the A120
 * restroom as thin cavity slivers), and a watertight mask plus a straightened
 * ring gets the right number without ever risking a leak. Works uncalibrated —
 * no chord sizing needed. */
export function straightenDoorRuns(ring, segsPx, roles, meta, tol = 4) {
  if (!roles || !ring || ring.length < 4) return { ring, straightened: 0 };
  // CURVE-flagged door segs only — the swing ARC is the symbolic geometry a
  // ring must not follow. Straight door ink (leaves, frames, HEADERS) stays
  // out of scope: a header line grazing a wall corner was clipping the corner
  // diagonally when any door-hugging vertex qualified (seen on the A120
  // re-shoot before this guard).
  const doorSegs = [];
  for (let i = 0, si = 0; i + 3 < segsPx.length; i += 4, si++) {
    if (roles[si] === 7 && meta && (meta[si] & 1)) doorSegs.push([segsPx[i], segsPx[i + 1], segsPx[i + 2], segsPx[i + 3]]);
  }
  if (!doorSegs.length) return { ring, straightened: 0 };
  const t2 = tol * tol;
  const nearDoor = ([x, y]) => doorSegs.some(([ax, ay, bx, by]) => {
    const vx = bx - ax, vy = by - ay;
    const L2 = vx * vx + vy * vy || 1;
    let t = ((x - ax) * vx + (y - ay) * vy) / L2;
    t = t < 0 ? 0 : t > 1 ? 1 : t;
    const dx = x - (ax + vx * t), dy = y - (ay + vy * t);
    return dx * dx + dy * dy <= t2;
  });
  const kept = ring.filter((p) => !nearDoor(p));
  return kept.length >= 3 && kept.length < ring.length
    ? { ring: kept, straightened: ring.length - kept.length }
    : { ring, straightened: 0 };
}

// ── 3. boundary mask ───────────────────────────────────────────────────────
// Segments (image px) → Uint8Array raster at ws = maskDim/imageDim. Single-px
// Bresenham; coincident endpoints round to the same cell so chained walls stay
// continuous. Without meta the mask is bit-identical to the original (every
// cell 1). With meta, wall cells carry bit 1 and suspected-hatch cells bit 2 —
// a cell crossed by both keeps bit 1, so hard always wins.
//
// opts.roles (#85 port, optional): one code per ORIGINAL segment from a sheet
// whose PDF layers STATE what the ink is (lib/layers.js) — a short-circuit
// over the heuristics, never a replacement:
//   boundary(1) / structure(4) → hard, no classifyHatchSegs/wallWeight vote;
//   finish-pattern(2) / annotation(3) / demolition(5) / hidden(6) → not
//     plotted at all — the file says this ink is not a wall (a hidden layer
//     is excluded whatever its name, or a demolished wall traces as real);
//   door(7) → hard, exactly like boundary. Tried and reverted: skipping
//     the swing arcs (letting chords seal instead) opened the WALL CAVITY —
//     the arc also plugs the poché mouth at the inner face, and the freed
//     flood ran the cavity as thin slivers (measured on the A120 restroom).
//     The swing-vs-threshold correction is a RING-level pass instead:
//     tracevec straightens door-hugging vertex runs jamb-to-jamb, so the
//     mask stays watertight and the crossing lands at the threshold;
//   unknown(0) → exactly today's path.
// Synthesized door chords sit PAST the roles array (they're appended after
// the original segs) and read as unknown — chords are hard by construction.
// Null/absent roles is bit-identical to the pre-port mask.
export function buildMask(segs, imgW, imgH, maxDim = MASK_MAX_DIM, meta = null, opts = {}) {
  const ws = Math.min(1, maxDim / Math.max(imgW, imgH, 1));
  const mw = Math.max(2, Math.ceil(imgW * ws)), mh = Math.max(2, Math.ceil(imgH * ws));
  const mask = new Uint8Array(mw * mh);
  // #98: door chords first — synthesized barriers are ordinary hard segments
  // from here on, so nothing downstream needs to know they were inferred.
  // With stated roles, synthesis sees ONLY the ink that will actually plot:
  // pattern/annotation/demolition/hidden ends are not wall jambs, and letting
  // them pair minted spurious diagonal chords across corners the moment the
  // layered mask freed them (417 "chords" on the A120 restroom window, one of
  // them clipping the room's corner). Chords continue WALLS.
  let chords = { segs: [], meta: [] };
  if (meta && opts.doorChords) {
    // the caller states the door-width range in IMAGE px (it knows the drawing
    // scale, not the mask downsample); convert once, here
    const d = opts.doorChords;
    let chordSegs = segs, chordMeta = meta;
    const preRoles = opts.roles || null;
    if (preRoles) {
      chordSegs = []; chordMeta = [];
      for (let i = 0, si = 0; i + 3 < segs.length; i += 4, si++) {
        const role = si < preRoles.length ? preRoles[si] : 0;
        if (role === 2 || role === 3 || role === 5 || role === 6) continue;
        chordSegs.push(segs[i], segs[i + 1], segs[i + 2], segs[i + 3]);
        chordMeta.push(meta[si]);
      }
      chordMeta = Uint8Array.from(chordMeta);
    }
    chords = synthesizeDoorChords(chordSegs, chordMeta, ws, {
      ...d, minGapPx: (d.minGapPx || 0) * ws, maxGapPx: (d.maxGapPx || 0) * ws,
    });
  }
  if (chords.segs.length) {
    segs = Array.from(segs).concat(chords.segs);   // segs may be a typed array
    const m2 = new Uint8Array(meta.length + chords.meta.length);
    m2.set(meta); m2.set(chords.meta, meta.length);
    meta = m2;
  }
  // #653: the crossed-lattice tier is feet-true, so it runs only when the
  // caller states the calibration (opts.ftPerPx = feet per IMAGE px, the
  // canvas's units_per_px); mask px per ft = ws / ftPerPx.
  const ftPerPx = Number(opts.ftPerPx);
  const latticeCapPx = ftPerPx > 0 && Number.isFinite(ftPerPx) ? HATCH_LATTICE_MAX_PITCH_FT * ws / ftPerPx : 0;
  const soft = meta ? classifyHatchSegs(segs, meta, ws, latticeCapPx) : null;
  // #98 wall-weight: a second, independent reason a segment can be soft. OR'd
  // rather than replacing — a segment softened for either reason is soft, and
  // the same escalating flood decides whether crossing it was justified.
  if (soft && meta && opts.wallWeight !== false) {
    const light = classifyWallWeight(segs, meta, ws);
    for (let i = 0; i < soft.length; i++) if (light[i]) soft[i] = 1;
  }
  const roles = opts.roles || null;
  let softCount = 0;
  for (let i = 0, si = 0; i + 3 < segs.length; i += 4, si++) {
    const role = roles && si < roles.length ? roles[si] : 0;
    if (role === 2 || role === 3 || role === 5 || role === 6) continue;  // stated non-boundary ink — not plotted
    const v = role === 1 || role === 4 || role === 7 ? 1 : soft && soft[si] ? 2 : 1;   // stated boundary/structure/door: hard, no heuristic vote
    if (v === 2) softCount++;
    let x0 = Math.round(segs[i] * ws), y0 = Math.round(segs[i + 1] * ws);
    const x1 = Math.round(segs[i + 2] * ws), y1 = Math.round(segs[i + 3] * ws);
    const dx = Math.abs(x1 - x0), dy = -Math.abs(y1 - y0);
    const sx = x0 < x1 ? 1 : -1, sy = y0 < y1 ? 1 : -1;
    let e = dx + dy;
    for (;;) {
      if (x0 >= 0 && y0 >= 0 && x0 < mw && y0 < mh) mask[y0 * mw + x0] |= v;
      if (x0 === x1 && y0 === y1) break;
      const e2 = 2 * e;
      if (e2 >= dy) { e += dy; x0 += sx; }
      if (e2 <= dx) { e += dx; y0 += sy; }
    }
  }
  return { mask, mw, mh, ws, softCount, chordCount: chords.segs.length >> 2 };
}

// ── 4. flood fill ──────────────────────────────────────────────────────────
// Scanline fill from an image-px seed. Returns {status, region?, count?}:
//   ok        bounded region (Uint8Array marks, same dims as mask);
//             hatchFiltered:true when the hatch-transparent pass produced it
//   boundary  seed sits on linework even after a small nudge search
//   tiny      < TINY_PX cells — dense linework void too small to be a room
//   leak      fill reached the sheet edge or exceeded LEAK_FRACTION of the sheet
// `barrier` picks which mask bits block: 3 = walls + hatch (the strict original
// behavior), 1 = walls only. hardHits/softHits count blocking encounters so the
// caller can tell a wall-bounded region from a hatch-bounded one.
function floodPass(maskObj, ix, iy, barrier) {
  const { mask, mw, mh, ws } = maskObj;
  let sx = Math.round(ix * ws), sy = Math.round(iy * ws);
  if (sx < 0 || sy < 0 || sx >= mw || sy >= mh) return { status: "boundary" };
  if (mask[sy * mw + sx] & barrier) {
    // nudge: nearest open cell within 3 px (clicks often land on hatch lines)
    let found = null;
    for (let r = 1; r <= 3 && !found; r++) {
      for (let dy = -r; dy <= r && !found; dy++) for (let dx = -r; dx <= r; dx++) {
        const nx = sx + dx, ny = sy + dy;
        if (nx >= 0 && ny >= 0 && nx < mw && ny < mh && !(mask[ny * mw + nx] & barrier)) { found = [nx, ny]; break; }
      }
    }
    if (!found) return { status: "boundary" };
    sx = found[0]; sy = found[1];
  }
  const region = new Uint8Array(mw * mh);
  const cap = Math.floor(mw * mh * LEAK_FRACTION);
  let count = 0, leaked = false, hardHits = 0, softHits = 0;
  let bx0 = sx, bx1 = sx, by0 = sy, by1 = sy;
  const stack = [[sx, sy]];
  while (stack.length) {
    const [px, py] = stack.pop();
    let x0 = px;
    while (x0 > 0 && !(mask[py * mw + x0 - 1] & barrier) && !region[py * mw + x0 - 1]) x0--;
    if (x0 > 0 && (mask[py * mw + x0 - 1] & barrier)) (mask[py * mw + x0 - 1] & 1) ? hardHits++ : softHits++;
    let x1 = px;
    while (x1 < mw - 1 && !(mask[py * mw + x1 + 1] & barrier) && !region[py * mw + x1 + 1]) x1++;
    if (x1 < mw - 1 && (mask[py * mw + x1 + 1] & barrier)) (mask[py * mw + x1 + 1] & 1) ? hardHits++ : softHits++;
    if (x0 === 0 || x1 === mw - 1 || py === 0 || py === mh - 1) leaked = true;
    if (x0 < bx0) bx0 = x0; if (x1 > bx1) bx1 = x1; if (py < by0) by0 = py; if (py > by1) by1 = py;
    let upOpen = false, downOpen = false;
    for (let x = x0; x <= x1; x++) {
      const idx = py * mw + x;
      if (region[idx]) { upOpen = downOpen = false; continue; }
      region[idx] = 1; count++;
      if (py > 0) {
        const u = idx - mw;
        if (!(mask[u] & barrier) && !region[u]) { if (!upOpen) { stack.push([x, py - 1]); upOpen = true; } }
        else { if (mask[u] & barrier) (mask[u] & 1) ? hardHits++ : softHits++; upOpen = false; }
      }
      if (py < mh - 1) {
        const d = idx + mw;
        if (!(mask[d] & barrier) && !region[d]) { if (!downOpen) { stack.push([x, py + 1]); downOpen = true; } }
        else { if (mask[d] & barrier) (mask[d] & 1) ? hardHits++ : softHits++; downOpen = false; }
      }
    }
    if (count > cap) return { status: "leak" };
  }
  if (leaked) return { status: "leak" };
  // hatch/text slivers: plenty of cells but no room-like thickness
  if (count < TINY_PX || bx1 - bx0 + 1 < MIN_THICK || by1 - by0 + 1 < MIN_THICK) return { status: "tiny", count };
  return { status: "ok", region, count, mw, mh, ws, hardHits, softHits };
}

// ── gap bridging (leak recovery) ───────────────────────────────────────────
// A room whose walls don't quite meet — a hairline drafting gap where two
// wall runs stop short of each other, or a jamb drawn a pixel shy of the
// wall — floods straight through the pinhole and dies as a "leak": the
// engine calls a plainly enclosed space not-a-room and the estimator is left
// tracing it by hand. Sealing is a hard-bit (wall) box dilation: radius r
// closes gaps up to ~2r px in MASK space, and with GAP_BRIDGE_MAX = 2 only
// pinholes ≤ ~4-5 px ever seal. A real doorway is tens of mask px wide at
// any plausible drawing scale, so it keeps leaking at every radius and an
// open floor plan is never fenced into a fake room. The traced ring sits
// ≤ r px inside the true wall line; snapVertices pulls the corners back onto
// true endpoints, and the rescue rides provenance (`gapBridged` →
// origin.gap_bridged_px) rather than passing itself off as a clean fill.
// (Ported from the OpenTakeoff sibling engine, 2026-07-27.)

/** Box-dilate the HARD (wall) bit by Chebyshev radius r — separable
 *  two-pass, O(n·r). Soft (hatch) bits copy through untouched: hatch is
 *  transparent at the walls-only barrier, so it never causes a leak, and
 *  growing it would only skew the escalation tiers' soft/hard hit counts. */
export function dilateHard(maskObj, r) {
  const { mask, mw, mh, ws, softCount } = maskObj;
  const horiz = new Uint8Array(mask);
  for (let y = 0; y < mh; y++) {
    const row = y * mw;
    for (let x = 0; x < mw; x++) {
      if (mask[row + x] & 1) {
        const x1 = Math.min(mw - 1, x + r);
        for (let i = Math.max(0, x - r); i <= x1; i++) horiz[row + i] |= 1;
      }
    }
  }
  const out = new Uint8Array(horiz);
  for (let y = 0; y < mh; y++) {
    const row = y * mw;
    for (let x = 0; x < mw; x++) {
      if (horiz[row + x] & 1) {
        const y1 = Math.min(mh - 1, y + r);
        for (let j = Math.max(0, y - r); j <= y1; j++) out[j * mw + x] |= 1;
      }
    }
  }
  return { mask: out, mw, mh, ws, softCount };
}

// The escalating fill. Pass 1 is the strict mask (walls + hatch — exactly the
// original behavior; masks with no soft cells never go further). When the strict
// pass is bounded by hatch, re-flood with hatch transparent (pass 2). Three tiers
// keyed off how much of the strict fill's boundary is soft (hatch) vs hard (wall):
//   • trapped (tiny/boundary): strict found no room — escalate UNBOUNDED (any
//     clean re-flood beats nothing).
//   • predominantly soft (≥ HATCH_BOUND_FRAC, e.g. a lone tile-grid cell): the
//     strict fill is a sliver of the real room — escalate UNBOUNDED.
//   • moderate ([HATCH_ESCALATE_FRAC, HATCH_BOUND_FRAC)): where real hatch-lined
//     rooms sit (OT #32 measured max ~0.63, so the 0.70 gate never fired).
//     Escalate GROW-BUT-VERIFY: accept walls-only only if it stays a clean "ok"
//     AND grows the area ≤ HATCH_GROWTH_MAX×. A misclassified wall then either
//     leaks or balloons and is discarded — the escalation can never do worse
//     than the strict pass.
//   • lightly soft (< escalateFrac) or a leak: strict result stands
//     (removing linework only leaks more).
// `sensitivity` (0..1) dials the moderate tier's escalateFrac/growthMax via
// escalationParams; the default is the calibrated Balanced preset.
//
// `minRoomPx` (optional, mask cells): the calibrated sub-room tier. A whole-floor tile hatch traps the strict pass inside
// ONE tile cell — a clean, bounded, ~1 SF "ok" whose boundary can read
// moderately-hard (a door header or casework edge caps one side), so the
// grow-but-verify cap rejects the ~80× escalation to the real room and the
// tile cell SHIPS as the answer. When the caller knows the scale, it knows a
// region below any real finished space cannot be a room: a strict fill under
// minRoomPx escalates UNBOUNDED, exactly like the trapped tier — and the
// escalated pass still has to come back clean ("ok", walls-only) to be
// accepted, so a genuine sliver room never gets replaced by a leak.
export function floodRegion(maskObj, ix, iy, sensitivity = SENS_BALANCED, minRoomPx = 0) {
  const attempt = (m) => {
    const r1 = floodPass(m, ix, iy, 3);
    if (!m.softCount) return r1;
    if (r1.status === "leak") return r1;
    const { escalateFrac, growthMax } = escalationParams(sensitivity);
    let growthCap = Infinity;                            // unbounded unless we're in the moderate band
    if (r1.status === "ok" && !(minRoomPx && r1.count < minRoomPx)) {
      const blocks = (r1.hardHits || 0) + (r1.softHits || 0);
      const softFrac = blocks ? (r1.softHits || 0) / blocks : 0;
      if (softFrac < escalateFrac) return r1;            // lightly hatch-bounded ⇒ strict is right
      if (softFrac < HATCH_BOUND_FRAC) growthCap = growthMax; // moderate ⇒ grow-but-verify
    }
    const r2 = floodPass(m, ix, iy, 1);
    if (r2.status === "ok" && (r1.status !== "ok" || r2.count <= r1.count * growthCap)) {
      r2.hatchFiltered = true;
      return r2;
    }
    return r1;
  };
  const subRoom = (r) =>       // calibrated and still smaller than any real room ⇒ not a room
    minRoomPx && r.status === "ok" && r.count < minRoomPx ? { status: "tiny", count: r.count } : r;
  const r = subRoom(attempt(maskObj));
  if (r.status !== "leak") return r;
  // Leak recovery (see the gap-bridging block above): seal hairline wall gaps
  // and rerun the whole ladder. The first radius that yields a clean fill
  // wins; a real opening keeps leaking at every radius, so the original leak
  // stands and bridging can never do worse than the un-bridged result.
  for (let br = 1; br <= GAP_BRIDGE_MAX; br++) {
    const rb = subRoom(attempt(dilateHard(maskObj, br)));
    if (rb.status === "ok") { rb.gapBridged = br; return rb; }
  }
  return r;
}

// Bounding box of a bounded flood region in IMAGE px — the box-prompt seed for
// the sam2 tier's large-room retry (a point prompt fragments sparse-fill rooms
// ≥~600 SF; the flood's enclosure knows the extent the decoder can't infer).
export function floodRegionBBox(reg) {
  const { region, mw, mh, ws } = reg;
  let bx0 = mw, by0 = mh, bx1 = -1, by1 = -1;
  for (let y = 0; y < mh; y++) {
    const row = y * mw;
    for (let x = 0; x < mw; x++) if (region[row + x]) {
      if (x < bx0) bx0 = x;
      if (x > bx1) bx1 = x;
      if (y < by0) by0 = y;
      if (y > by1) by1 = y;
    }
  }
  if (bx1 < 0) return null;
  return [bx0 / ws, by0 / ws, (bx1 + 1) / ws, (by1 + 1) / ws];
}

// ── 5. contour trace + simplify ────────────────────────────────────────────
// Moore-neighbor trace of the region's OUTER boundary (interior islands —
// columns — are carved separately via negative clicks), then closed-ring RDP.
// Returns image-px vertices.
export function traceRegion(reg, epsMaskPx = 1.5) {
  const { region, mw, mh, ws } = reg;
  let s = -1;
  for (let i = 0; i < region.length; i++) if (region[i]) { s = i; break; }
  if (s < 0) return [];
  const sx = s % mw, sy = (s / mw) | 0;
  const at = (x, y) => x >= 0 && y >= 0 && x < mw && y < mh && region[y * mw + x];
  // Moore neighborhood, clockwise from W
  const N = [[-1, 0], [-1, -1], [0, -1], [1, -1], [1, 0], [1, 1], [0, 1], [-1, 1]];
  const pts = [];
  let cx = sx, cy = sy, dir = 6;          // entered heading south (came from the open row above)
  const maxSteps = mw * mh * 4;
  for (let step = 0; step < maxSteps; step++) {
    pts.push([cx, cy]);
    let found = false;
    for (let k = 0; k < 8; k++) {
      const d = (dir + 6 + k) % 8;        // start search 90° counter-clockwise of arrival
      const nx = cx + N[d][0], ny = cy + N[d][1];
      if (at(nx, ny)) { cx = nx; cy = ny; dir = d; found = true; break; }
    }
    if (!found) break;                     // isolated pixel
    if (cx === sx && cy === sy && pts.length > 2) break;
  }
  const ring = rdpClosed(pts, epsMaskPx);
  return ring.map(([x, y]) => [x / ws, y / ws]);
}

function perpDist(p, a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const L = Math.hypot(dx, dy);
  if (!L) return Math.hypot(p[0] - a[0], p[1] - a[1]);
  return Math.abs(dy * p[0] - dx * p[1] + b[0] * a[1] - b[1] * a[0]) / L;
}
export function rdpOpen(pts, eps) {
  if (pts.length < 3) return pts.slice();
  let imax = 0, dmax = -1;
  const a = pts[0], b = pts[pts.length - 1];
  for (let i = 1; i < pts.length - 1; i++) { const d = perpDist(pts[i], a, b); if (d > dmax) { dmax = d; imax = i; } }
  if (dmax <= eps) return [a, b];
  const left = rdpOpen(pts.slice(0, imax + 1), eps);
  const right = rdpOpen(pts.slice(imax), eps);
  return left.slice(0, -1).concat(right);
}
// Closed ring: anchor at the two mutually-farthest-ish points (first vertex and
// the vertex farthest from it), simplify each half, rejoin.
export function rdpClosed(pts, eps) {
  if (pts.length < 4) return pts.slice();
  let split = 0, dmax = -1;
  for (let i = 1; i < pts.length; i++) {
    const d = (pts[i][0] - pts[0][0]) ** 2 + (pts[i][1] - pts[0][1]) ** 2;
    if (d > dmax) { dmax = d; split = i; }
  }
  const h1 = rdpOpen(pts.slice(0, split + 1), eps);
  const h2 = rdpOpen(pts.slice(split).concat([pts[0]]), eps);
  const ring = h1.slice(0, -1).concat(h2.slice(0, -1));
  return ring.length >= 3 ? ring : pts.slice();
}

// ── 6. vertex snap + cleanup ───────────────────────────────────────────────
// Pull traced corners onto true PDF endpoints (the ruling: "vertices snapped").
// `nearest(x, y, maxDist)` is the caller's snap-grid lookup. Collapses any
// post-snap duplicates; refuses a snap set that would degenerate the ring.
export function snapVertices(poly, nearest, tolPx = 6, minGapPx = 2) {
  const snapped = poly.map(([x, y]) => {
    const hit = nearest(x, y, tolPx);
    return hit ? [hit[0], hit[1]] : [x, y];
  });
  const out = [];
  for (const p of snapped) {
    const prev = out[out.length - 1];
    if (!prev || Math.hypot(p[0] - prev[0], p[1] - prev[1]) > minGapPx) out.push(p);
  }
  while (out.length > 1 && Math.hypot(out[0][0] - out[out.length - 1][0], out[0][1] - out[out.length - 1][1]) <= minGapPx) out.pop();
  return out.length >= 3 ? out : poly;
}

// ── 7. region context (training capture) ─────────────────────────────────────
// Filter the page's already-extracted vector linework + PDF text to ONE region's
// bbox, normalized to 0–1 in the panel-image frame — the SAME frame as verts_norm
// (both derive from the viewport at the panel's render scale). These ride on the
// takeoff capture so every region stores the vector+text it sits on (the strongest
// signal for a vectored plan) without duplicating pixels. Stays pdfjs-free.
function inBox(x, y, b, m) { return x >= b[0] - m && x <= b[2] + m && y >= b[1] - m && y <= b[3] + m; }

// segs: flat [x1,y1,x2,y2,…] in image px (as extractVectorGeometry returns).
// Returns flat normalized segs whose midpoint OR either endpoint lands in the
// region; capped (segments, not numbers) and rounded to 4 dp.
export function segsInBox(segs, bbox, dims, cap = 1500) {
  const out = [];
  const w = dims.w || 1, h = dims.h || 1, r = (n) => Math.round(n * 1e4) / 1e4;
  for (let i = 0; i + 3 < segs.length && out.length < cap * 4; i += 4) {
    const ax = segs[i] / w, ay = segs[i + 1] / h, bx = segs[i + 2] / w, by = segs[i + 3] / h;
    if (inBox(ax, ay, bbox, 0) || inBox(bx, by, bbox, 0) || inBox((ax + bx) / 2, (ay + by) / 2, bbox, 0)) {
      out.push(r(ax), r(ay), r(bx), r(by));
    }
  }
  return out;
}

// items: pdfjs getTextContent().items ({str, transform:[a,b,c,d,e,f]}). vt is the
// viewport.transform at the SAME scale the segs were extracted at. Maps each text
// origin to device px (apply vt to the item's translation), normalizes, and keeps
// those inside the region (+small margin — labels often sit on/near a wall).
export function textSpansInBox(items, vt, bbox, dims, margin = 0.01) {
  const out = [];
  const w = dims.w || 1, h = dims.h || 1, r = (n) => Math.round(n * 1e4) / 1e4;
  for (const it of items || []) {
    const t = (it.str || "").trim(); if (!t) continue;
    const m = it.transform; if (!m) continue;
    const dx = vt[0] * m[4] + vt[2] * m[5] + vt[4];   // viewport.transform applied to the text origin
    const dy = vt[1] * m[4] + vt[3] * m[5] + vt[5];
    const nx = dx / w, ny = dy / h;
    if (inBox(nx, ny, bbox, margin)) out.push({ t, x: r(nx), y: r(ny) });
  }
  return out;
}

// Shoelace in whatever px the ring is in (caller multiplies by upp²).
export function ringArea(pts) {
  let a = 0;
  for (let i = 0; i < pts.length; i++) {
    const [x1, y1] = pts[i], [x2, y2] = pts[(i + 1) % pts.length];
    a += x1 * y2 - x2 * y1;
  }
  return Math.abs(a) / 2;
}
