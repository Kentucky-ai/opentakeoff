// SHOWER / TUB SURROUND BUILDER — the guided editor for a wet wall, writing INTO the shared wall
// model (lib/wallModel.js), never a parallel one.
//
// Based on the Tread shower prototype (Kentucky-ai/tread, branch tread-standalone-app @8fc808c):
// its surfaces.js shower / tub / backsplash spec (back run + left/right returns, tiled band
// height and base, niches, curbs, benches, pony walls with per-end states), SurfaceWizard.jsx's
// guided steps, and schluterSystem.js's Kerdi bill of materials (lib/showerParts.js). What
// changed on the way in, and why:
//   * One model. A surround compiles into ONE Surface run (a polyline in plan × a height) plus
//     its `shape.wall` block — the same niches / benches / curbs / top / bottom / ends the Wall
//     elevations panel edits — so the wall model's faces, corners, trim edges, profiles, stick
//     plan and decisions all apply to it unchanged. Tread kept a separate `surfaces[]` list.
//   * Placed on the plan. Tread measured a surround off a sketched room; this app's plans are
//     drawn to scale, so the builder starts from the BACK WALL the estimator traced (two clicks
//     with the Surface tool) and grows the returns off its ends from the fixture's depth.
//   * Any return angle. Tread's returns were always 90° (scope 06 S3); here each return carries
//     its own interior angle, so a neo-angle (135°) shower is the same spec.
//   * Datums, not a height. A tub surround's tile runs from the tub rim to a height AFF (e.g.
//     1'-6" rim → 7'-4" AFF), so the spec carries base_aff_ft / top_aff_ft
//     and the run's height is their difference; the elevation labels both datums.
//   * Bench faces tile (a fix to Tread's surfaceMetrics: top + front + each free end, the
//     triangular prefab's top + hypotenuse) — the wall model counts them.
//   * No prices, and no product is guessed: a fixture, a niche insert or a waterproofing system
//     is named from the documents (with the citation) or typed by the estimator; otherwise the
//     parts list raises a decision (lib/showerParts.js).
//
// Units: FEET everywhere (the wall model's), feet-inches only at the UI's edge.
// Pure — no React, no DOM, no network. scripts/test_surround.mjs.

export const SURROUND_SCHEMA = 1;

// Starting points only — the drawings replace every one of them. Tread's defaults: backsplash
// 18" band on a 36" counter, shower 96" from the floor, tub 60" band over a 20" deck.
export const SURROUND_KINDS = {
  tub: { label: "Tub surround", base_aff_ft: 20 / 12, top_aff_ft: 80 / 12, bottom: "tub", returns: true },
  shower: { label: "Shower surround", base_aff_ft: 0, top_aff_ft: 8, bottom: "floor", returns: true },
  // a backsplash turns corners (an L or U counter), so it keeps its returns like the others
  backsplash: { label: "Backsplash", base_aff_ft: 3, top_aff_ft: 4.5, bottom: "none", returns: true },
};
export const DRAIN_TYPES = [
  { id: "center", label: "Center point drain" },
  { id: "offset", label: "Offset point drain" },
  { id: "linear-center", label: "Linear drain — center" },
  { id: "linear-perimeter", label: "Linear drain — at the wall" },
];
export const PONY_END_STATES = [
  { id: "butt", label: "Butts wall", hint: "Dies into the wall beside it — an inside corner: no tile, no trim." },
  { id: "open", label: "Open, no tile", hint: "Stands free, finished in drywall or glass. The wet face's tile still needs an edge here." },
  { id: "tile", label: "Tiled", hint: "Stands free and is tiled across the wall's thickness." },
];

const num = (v) => (Number.isFinite(Number(v)) ? Number(v) : 0);
const pos = (v) => Math.max(0, num(v));
const r3 = (v) => Math.round(v * 1000) / 1000;
let _n = 0;
export const newId = (p) => `${p}-${Date.now().toString(36)}${(_n++).toString(36)}`;

/** A fresh spec of one kind. `fixture` (tub / shower pan) is null until the documents or the
 *  estimator name it — its depth is what the returns default to. */
export function blankSurround(kind = "tub") {
  const k = SURROUND_KINDS[kind] || SURROUND_KINDS.tub;
  return {
    v: SURROUND_SCHEMA, kind: SURROUND_KINDS[kind] ? kind : "tub",
    fixture: null,
    back_ft: 0, left_ft: 0, right_ft: 0, left_deg: 90, right_deg: 90,
    base_aff_ft: k.base_aff_ft, top_aff_ft: k.top_aff_ft, top: "exposed",
    ends: ["exposed", "exposed"],
    pan: kind === "shower" ? { kind: "tile", height_ft: 0 } : null,
    curb: null, niches: [], benches: [], ponies: [],
    drain: kind === "shower" ? "center" : null,
    waterproofing: null,          // null = from the documents, else a decision (lib/showerParts.js)
    valves: null, pipes: null,    // null = derived from the kind (a tub: valve + arm + spout)
    accessories: [],
  };
}

// ── plan geometry ────────────────────────────────────────────────────────────────────────────
// geo: { upp, w, h } — units-per-px and the sheet's logical page size (verts_norm × (w, h) = px).
const toFt = ([nx, ny], g) => ({ x: nx * g.w * g.upp, y: ny * g.h * g.upp });
const toNorm = (p, g) => [r3((p.x / g.upp / g.w) * 1e6) / 1e6, r3((p.y / g.upp / g.h) * 1e6) / 1e6];
const sub = (a, b) => ({ x: a.x - b.x, y: a.y - b.y });
const add = (a, b) => ({ x: a.x + b.x, y: a.y + b.y });
const mul = (a, k) => ({ x: a.x * k, y: a.y * k });
const len = (a) => Math.hypot(a.x, a.y);
const dot = (a, b) => a.x * b.x + a.y * b.y;
const unit = (a) => { const L = len(a) || 1; return { x: a.x / L, y: a.y / L }; };

/**
 * The plan points (feet) of a surround on its back wall.
 *   A, B   the back wall's two ends as traced (feet); side = +1 / −1: which side of A→B the
 *          room (the alcove's open side) is on — +1 is the left-hand normal (−dy, dx) in the
 *          page's y-down frame.
 * Returns { pts, left, right, back } where pts run LEFT RETURN FRONT → back-left → back-right →
 * RIGHT RETURN FRONT as the estimator sees them from inside the shower, so the developed
 * elevation reads left to right the way an installer stands in it.
 */
export function surroundPlan(spec, A, B, side = 1) {
  let a = A, b = B;
  const d0 = unit(sub(b, a));
  let n = mul({ x: -d0.y, y: d0.x }, side >= 0 ? 1 : -1);
  // viewer inside the alcove faces −n; in a y-down frame their right hand is (n.y, −n.x)
  const right = { x: n.y, y: -n.x };
  if (dot(sub(b, a), right) < 0) { const t = a; a = b; b = t; }
  const d = unit(sub(b, a));
  const back = pos(spec.back_ft) > 0 ? pos(spec.back_ft) : len(sub(b, a));
  b = add(a, mul(d, back));
  const L = SURROUND_KINDS[spec.kind]?.returns === false ? 0 : pos(spec.left_ft);
  const R = SURROUND_KINDS[spec.kind]?.returns === false ? 0 : pos(spec.right_ft);
  const rad = (deg) => ((num(deg) || 90) * Math.PI) / 180;
  // interior angle θ between the back wall and a return: AA' = n·sinθ + d·cosθ (90° = square)
  const tl = rad(spec.left_deg), tr = rad(spec.right_deg);
  const Ap = add(a, add(mul(n, Math.sin(tl) * L), mul(d, Math.cos(tl) * L)));
  const Bp = add(b, add(mul(n, Math.sin(tr) * R), mul(d, -Math.cos(tr) * R)));
  const pts = [...(L > 0 ? [Ap] : []), a, b, ...(R > 0 ? [Bp] : [])];
  return { pts, a, b, n, d, back, left: L, right: R, frontFt: len(sub(R > 0 ? Bp : b, L > 0 ? Ap : a)) };
}

// the run-local u (feet from vertex 0) where each wall of the surround starts
export function wallStarts(spec, plan) {
  return { left: 0, back: plan.left, right: plan.left + plan.back };
}
const wallLen = (plan, wall) => (wall === "left" ? plan.left : wall === "right" ? plan.right : plan.back);

/**
 * Compile a spec onto its back wall → what the canvas writes on the ONE Surface run:
 *   { verts_norm, height_ft, height_override: true, wall, lengthFt, areaSf, warnings }
 * anchor: { a:[nx,ny], b:[nx,ny], side } in the sheet's normalized frame; geo: { upp, w, h }.
 * `wall` keeps any block keys the builder does not own (openings, seg_heights, flip_face…).
 */
export function compileSurround(spec, anchor, geo, prevWall = {}) {
  const warnings = [];
  const A = toFt(anchor.a, geo), B = toFt(anchor.b, geo);
  const plan = surroundPlan(spec, A, B, anchor.side);
  const base = pos(spec.base_aff_ft), top = pos(spec.top_aff_ft);
  const h = Math.max(0, top - base);
  if (!(h > 0)) warnings.push({ code: "height", message: "the tile top must be above its base" });
  const starts = wallStarts(spec, plan);
  const at = (wall, x) => {
    const w = SURROUND_KINDS[spec.kind]?.returns === false ? "back" : (wall === "left" || wall === "right" ? wall : "back");
    const L = wallLen(plan, w);
    return { u: starts[w] + Math.min(Math.max(0, pos(x)), Math.max(0, L)), L, w };
  };
  const niches = (spec.niches || []).map((x) => {
    const p = at(x.wall, x.at_ft), w = pos(x.width_ft);
    if (p.u - starts[p.w] + w > p.L + 1e-6) warnings.push({ code: "niche_fit", message: `niche ${x.id} runs past the end of the ${p.w} wall` });
    const sill = pos(x.sill_aff_ft) - base;
    if (sill < 0 || sill + pos(x.height_ft) > h + 1e-6) warnings.push({ code: "niche_band", message: `niche ${x.id} is outside the tiled band` });
    return { id: x.id, u_ft: r3(p.u), sill_ft: r3(Math.max(0, sill)), width_ft: w, height_ft: pos(x.height_ft), depth_ft: pos(x.depth_ft),
      ...(x.product ? { product: x.product } : {}) };
  });
  const benches = (spec.benches || []).map((x) => {
    const p = at(x.wall, x.at_ft);
    // a bench sits on the floor / pan: its height is measured from the tile's base
    const out = { id: x.id, u_ft: r3(p.u), width_ft: pos(x.width_ft), depth_ft: pos(x.depth_ft), height_ft: Math.max(0, pos(x.height_ft) - base) };
    if (x.shape === "corner") out.shape = "corner";
    if (x.product) out.product = x.product;
    if (Array.isArray(x.ends)) out.ends = x.ends;
    return out;
  });
  const curbs = spec.kind === "shower" && spec.curb && pos(spec.curb.height_ft) > 0 && pos(spec.curb.depth_ft) > 0
    ? [{ id: spec.curb.id || "curb", length_ft: r3(pos(spec.curb.length_ft) || plan.frontFt), height_ft: pos(spec.curb.height_ft), depth_ft: pos(spec.curb.depth_ft),
      ends: plan.left > 0 && plan.right > 0 ? "butt" : "free", ...(spec.curb.product ? { product: spec.curb.product } : {}) }]
    : [];
  // pony walls: ends default from what sits there (Tread's rule) — a FRONT pony's ends butt a
  // return when it reaches one; a SIDE pony's back end butts the back wall, its front end is open
  const ponies = (spec.ponies || []).map((pw) => {
    const isSide = pw.side === "left" || pw.side === "right";
    const full = isSide ? pos(spec.fixture?.depth_ft) || pos(isSide && pw.side === "left" ? plan.left : plan.right) : plan.frontFt;
    const off = pos(pw.at_ft), want = pos(pw.length_ft);
    const L = full > 0 ? Math.min(want || full, Math.max(0, full - off)) : want;
    const atStart = off <= 0.02, atFar = full > 0 && off + L >= full - 0.02;
    const startButt = isSide ? atStart : atStart && plan.left > 0;
    const farButt = isSide ? false : atFar && plan.right > 0;
    const endOf = (e, butt) => (e === "butt" || e === "open" || e === "tile" ? e : butt ? "butt" : "tile");
    return { id: pw.id, side: pw.side || "front", length_ft: r3(L), height_ft: Math.max(0, pos(pw.height_ft) - base), thickness_ft: pos(pw.thickness_ft) || 4 / 12,
      dry_face: pw.dry_face ?? true, cap: pw.cap ?? true, ends: [endOf(pw.ends?.[0], startButt), endOf(pw.ends?.[1], farButt)] };
  });
  // the block the wall model reads. Keys the builder owns are rewritten; the rest survive.
  const owned = new Set(["niches", "benches", "curbs", "ponies", "top", "bottom", "ends", "base_aff_ft", "surround", "seg_heights"]);
  const keep = Object.fromEntries(Object.entries(prevWall || {}).filter(([k]) => !owned.has(k)));
  const bottom = spec.kind === "tub" ? "tub"
    : spec.kind === "shower" ? (spec.pan?.kind === "prefab" ? "tub" : "floor")
      : "none";
  const wall = {
    ...keep,
    ...(niches.length ? { niches } : {}), ...(benches.length ? { benches } : {}), ...(curbs.length ? { curbs } : {}), ...(ponies.length ? { ponies } : {}),
    top: spec.top === "ceiling" ? "ceiling" : "exposed",
    bottom,
    ends: [spec.ends?.[0] || "exposed", spec.ends?.[1] || "exposed"],
    base_aff_ft: base,
    surround: { ...spec, back_ft: r3(plan.back), left_ft: r3(plan.left), right_ft: r3(plan.right), side: anchor.side >= 0 ? 1 : -1 },
  };
  const verts_norm = plan.pts.map((p) => toNorm(p, geo));
  const lengthFt = plan.left + plan.back + plan.right;
  return { verts_norm, height_ft: h, height_override: true, wall, lengthFt, areaSf: Math.round(lengthFt * h * 100) / 100, plan, warnings };
}

/**
 * Read a Surface run back into the builder: its spec (the builder's own record when it made the
 * run, else inferred from the polyline) and the anchor (the back wall + side).
 *   A 2-point run is a back wall with nothing built on it yet.
 *   A 3–4 point run the builder made reads its returns off its own record.
 *   Any other run (a U the estimator traced by hand, like a tub alcove) reads the longest
 *   segment as the back wall and its neighbours as the returns — angles measured, never assumed.
 */
export function surroundFromRun(shape, geo, cond) {
  const pts = (shape.verts_norm || []).map((v) => toFt(v, geo));
  const W = shape.wall || {};
  const rec = W.surround && typeof W.surround === "object" ? W.surround : null;
  const kindGuess = /SHOWER/i.test(`${shape.label || ""} ${cond?.finish_tag || ""}`) ? "shower"
    : /BACKSPLASH/i.test(`${shape.label || ""} ${cond?.finish_tag || ""}`) ? "backsplash" : "tub";
  const spec = { ...blankSurround(rec?.kind || kindGuess), ...(rec || {}) };
  if (pts.length < 2) return { spec, anchor: null, warnings: [{ code: "short", message: "a surround needs a traced back wall (2 points)" }] };
  let iA, iB;
  if (rec && pts.length >= 2) {
    iA = pos(rec.left_ft) > 0 ? 1 : 0; iB = iA + 1;
  } else {
    let best = -1, bi = 0;
    for (let i = 0; i + 1 < pts.length; i++) { const L = len(sub(pts[i + 1], pts[i])); if (L > best) { best = L; bi = i; } }
    iA = bi; iB = bi + 1;
  }
  if (iB >= pts.length) { iA = 0; iB = 1; }
  const A = pts[iA], B = pts[iB];
  const d = unit(sub(B, A)), n0 = { x: -d.y, y: d.x };
  // which side the returns stand on: the return's own direction when there is one, else the record
  let side = rec?.side >= 0 ? 1 : rec?.side < 0 ? -1 : 1;
  const Ap = iA > 0 ? pts[iA - 1] : null, Bp = iB + 1 < pts.length ? pts[iB + 1] : null;
  const probe = Ap ? sub(Ap, A) : Bp ? sub(Bp, B) : null;
  if (probe && Math.abs(dot(probe, n0)) > 1e-6) side = dot(probe, n0) > 0 ? 1 : -1;
  if (!rec) {
    const angle = (ret, from, along) => {
      if (!ret) return 90;
      const v = unit(sub(ret, from));
      return Math.round((Math.acos(Math.max(-1, Math.min(1, dot(v, along)))) * 180) / Math.PI);
    };
    spec.back_ft = r3(len(sub(B, A)));
    spec.left_ft = Ap ? r3(len(sub(Ap, A))) : 0;
    spec.right_ft = Bp ? r3(len(sub(Bp, B))) : 0;
    spec.left_deg = angle(Ap, A, d);
    spec.right_deg = angle(Bp, B, mul(d, -1));
    const h = shape.height_override === true ? num(shape.height_ft) : num(shape.height_ft) || num(cond?.height_ft);
    // the run's own datum when it states one; else a tub starts at its rim and a backsplash on
    // its counter (the kind's default), a shower on the floor
    const stated = W.base_aff_ft != null && W.base_aff_ft !== "" && Number.isFinite(Number(W.base_aff_ft));
    spec.base_aff_ft = stated && (pos(W.base_aff_ft) > 0 || spec.kind === "backsplash") ? pos(W.base_aff_ft)
      : spec.kind === "shower" ? 0 : spec.base_aff_ft;
    spec.top_aff_ft = r3(spec.base_aff_ft + h);
    if (W.top === "ceiling") spec.top = "ceiling";
  } else {
    spec.back_ft = r3(len(sub(B, A)));
  }
  // the traced ORDER may be right-to-left as seen from inside: surroundPlan swaps it, so the
  // anchor keeps the traced order and the side
  const anchor = { a: shape.verts_norm[iA], b: shape.verts_norm[iB], side };
  // features back from the block (run-local u → the builder's wall + offset). Only the builder's
  // own record carries them in its terms; a hand-traced run keeps what the panel wrote.
  if (rec) {
    spec.niches = rec.niches || [];
    spec.benches = rec.benches || [];
  }
  return { spec, anchor, warnings: [] };
}

/** One-line summary for a list row: "Tub surround 10'-4" × 5'-10" (rim 1'-6" → 7'-4" AFF)". */
export function surroundSummary(spec, fmt = (v) => `${Math.round(v * 100) / 100}'`) {
  const k = SURROUND_KINDS[spec.kind] || SURROUND_KINDS.tub;
  const run = pos(spec.left_ft) + pos(spec.back_ft) + pos(spec.right_ft);
  return `${k.label} ${fmt(run)} × ${fmt(pos(spec.top_aff_ft) - pos(spec.base_aff_ft))} (${fmt(pos(spec.base_aff_ft))} → ${fmt(pos(spec.top_aff_ft))} AFF)`;
}

/** The plumbing penetrations a surround carries when nothing says otherwise: a shower = one valve
 *  + one shower arm; a tub adds the spout. Flagged "derived" wherever it is used. */
export function penetrationsOf(spec) {
  const v = spec.valves == null ? (spec.kind === "backsplash" ? 0 : 1) : pos(spec.valves);
  const p = spec.pipes == null ? (spec.kind === "tub" ? 2 : spec.kind === "shower" ? 1 : 0) : pos(spec.pipes);
  return { valves: v, pipes: p, derived: spec.valves == null || spec.pipes == null };
}
