// THE WALL MODEL — one shared, pure description of every tiled wall on a job: faces, openings,
// niches, curbs, benches, corners and the EDGES that need a finished edge, unwrapped into a
// developed elevation (feet). Wall tile, membranes and Schluter profiles all read it.
//
// Decisions carried: Q7-A 2D developed elevations first (accurate and
// printable for installers; 3D later), Q8-A profiles from the documents else a Decision
// (lib/wallProfiles.js), Q9-A ONE shared wall model that OpenTakeoff can host later and that a
// tile engine (Kevin Murphy's wall-tile patterning) and a shower builder (the Tread
// prototype's niches / curbs / benches) can plug into. docs/design/wall-model-p1.md has the contract.
//
// INPUT is what the canvas already draws: Surface runs (measure_role "surface_area" — a polyline
// in plan × a height, lib/shapeMetrics.js). The model adds nothing to how a run measures; it
// reads the run, plus an optional `shape.wall` block the estimator fills in the Wall elevations
// panel:
//   shape.wall = {
//     openings: [{ id, kind: "door"|"window"|"opening", u_ft, width_ft, sill_ft, head_ft }],
//     niches:   [{ id, u_ft, sill_ft, width_ft, height_ft, depth_ft }],
//     benches:  [{ id, u_ft, width_ft, depth_ft, height_ft, ends?: ["auto"|"free"|"butt", …] }],
//     curbs:    [{ id, length_ft?, height_ft, depth_ft, ends?: "butt"|"free" }],
//     top?: "ceiling"|"exposed", bottom?: "floor"|"tub"|"none", ends?: [start, end] ("exposed"|"jamb"|"butt"),
//     seg_heights?: [ft per raw segment], header?: false   (false = never read this run as a header)
//     — written by the shower / tub surround builder (lib/surround.js, the Tread shower
//       wizard ported onto this model) —
//     base_aff_ft?: where the tile band starts above the finished floor (a tub rim, a counter, or a
//                   band in a WALL STACK) — v = 0 on the band is this datum; quantities are
//                   unchanged by it (the run's SF is still its length × its height)
//     benches[].shape?: "rect" (default) | "corner" (a triangular corner bench: legs width × depth)
//     ponies:   [{ id, side, length_ft, height_ft, thickness_ft, dry_face, cap, ends: [start, far] }]
//               pony / knee walls: the wet face is always tiled; dry face, cap and each end
//               (butt|open|tile) are the estimator's (Tread partialGeom — its corner enumeration)
//     surround?: the builder's own record (kind, fixture, drain, waterproofing…) — passed through
//   }
// u_ft is measured along THE RUN from its first vertex (so it survives chaining / reversal).
//
// WALL STACKS: a wall line can carry a vertical STACK of bands, each its own
// finish from/to AFF — an interior-design elevation "Typical Wall – Toilet Wet Wall": TL-2 0–48", a TL-4
// herringbone band 48–54", TL-2 54–60", PT-6 above. Each band is a Surface run of its own condition
// traced on the SAME polyline (a copy), with `wall.base_aff_ft` = where it starts; it ends at start +
// its height. Runs whose polylines coincide are one STACK: they never chain into each other (each band
// is its own wall, W# per band, linked by `wall.stack`), a band sitting on another has a BAND JOINT
// at its bottom (tile to tile — no profile unless the documents call for one) and the band under it
// has no top edge; a band starting above the floor with nothing under it has an exposed bottom edge.
// Two bands of one stack that overlap in height are flagged (the double count the 3D view used to
// report for a TL-4 band under TL-2). Nothing here moves a quantity: SF stays length × height.
//
// What the model infers, always flagged as inferred:
//   * CHAINS — runs on one sheet whose ends meet within 3" are one wall, across conditions and
//     heights (a restroom traced as four runs, WT-03 on three walls and WT-04 on the fourth, is one
//     room). lib/membranes.js chains per condition for a membrane row; this chains the physical wall.
//   * HEADERS — a short straight run whose two ends land on the ends of TALLER runs is the tile
//     above an opening (e.g. a 3.41' × 3' run over a door): the gap becomes an opening face
//     with a door-type opening under the header.
//   * DOOR GAPS — an open chain whose two ends are ≤ 12' apart and in line with an end segment is
//     a room with its door gap: both ends are jambs (a restroom).
//   * CORNERS — inside / outside by the side of the wall the floor is on (a floor region on the
//     sheet), else by a run turning ≥ 180° one way, else NOT guessed (lib/membranes.js P8 rule).
//   * TOP — "floor to ceiling" / "full height" in the tag or run label → meets the ceiling;
//     "wainscot" → exposed; else unknown, carried as EXPOSED (trim counted) with a decision.

import { wallRunsFromShapes, runSegments } from "../../../lib/wallGeometry.js";
import { unionRectangleArea } from "../../../lib/wallSurface.js";
export { wallRunsFromShapes } from "../../../lib/wallGeometry.js";
import { membraneRows } from "./membranes.js";
import { assignWallProfiles, EDGE_KINDS, PROFILE_FAMILIES, stickPlan, SCHLUTER_STICK_FT, familyBuysSticks, familyLabel, classifyMention } from "./wallProfiles.js";

export const WALL_MODEL_SCHEMA = "spline.wall_model.v1";
export const CHAIN_TOL_FT = 0.25;
const HEADER_TOL_FT = 0.6;
const COLLINEAR_DEG = 2;
const GAP_MAX_FT = 12;
const GAP_INLINE_DEG = 8;

const STACK_TOL_FT = CHAIN_TOL_FT;       // two runs whose every vertex agrees within 3" are one wall line
const BAND_TOL_FT = 0.02;                // a band starts where another ends within 1/4"
const WALL_CLASSES = new Set(["wall", "thin_brick", "wall_tile"]);
const TILE_TYPES = new Set(["ceramic", "porcelain", "stone", "tile", "mosaic", "glass"]);

const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
const r2 = (v) => Math.round(v * 100) / 100;
const deg = (rad) => (rad * 180) / Math.PI;
const ftIn = (v) => { const t = Math.round((Number(v) || 0) * 12 * 4) / 4; const f = Math.floor(t / 12 + 1e-9), i = Math.round((t - f * 12) * 4) / 4; return i ? `${f}'-${i}"` : `${f}'-0"`; };
const fmtBand = (r) => (r ? `${ftIn(r.baseAff)}–${ftIn(r.baseAff + r.heightFt)}` : "");
function turnOf(ax, ay, bx, by) { return Math.atan2(ax * by - ay * bx, ax * bx + ay * by); }
function pointInRing(p, ring) {
  let c = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const a = ring[i], b = ring[j];
    if ((a.y > p.y) !== (b.y > p.y) && p.x < ((b.x - a.x) * (p.y - a.y)) / (b.y - a.y) + a.x) c = !c;
  }
  return c;
}
export const isTileCondition = (c) => !!c && (!c.trade || String(c.trade).toLowerCase() === "flooring") && (TILE_TYPES.has(String(c.flooring_type || "").toLowerCase()) || (c.flooring_type === "terrazzo" && c.labor_class === "precast") || WALL_CLASSES.has(c.labor_class || ""));

// ── inputs off the canvas document ──────────────────────────────────────────────────────────
// sheetGeo: { [sheet_id]: { upp, w, h } } — units-per-px and the logical page size the canvas
// normalizes against (pdf.js viewport at RENDER_SCALE 2 = page points × 2).
// every FLOOR region on a sheet (any non-wall condition): where the room is, for corner kinds
export function floorRingsFromShapes(shapes, conditions, sheetGeo) {
  const cById = new Map((conditions || []).map((c) => [c.id, c]));
  const out = {};
  for (const s of shapes || []) {
    if ((s.measure_role || "floor_area") !== "floor_area") continue;
    const c = cById.get(s.condition_id), g = sheetGeo?.[s.sheet_id];
    if (!c || WALL_CLASSES.has(c.labor_class || "") || !g || !(g.upp > 0) || !(g.w > 0)) continue;
    const ring = (s.verts_norm || []).map(([x, y]) => ({ x: x * g.w * g.upp, y: y * g.h * g.upp }));
    if (ring.length >= 3) (out[s.sheet_id] ||= []).push(ring);
  }
  return out;
}

// ── geometry helpers ────────────────────────────────────────────────────────────────────────
// a run that is one straight line → its two ends, else null
function straightEnds(pts) {
  const a = pts[0], b = pts[pts.length - 1], L = dist(a, b);
  if (!(L > 0.05)) return null;
  for (const p of pts) {
    const off = Math.abs((b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x)) / L;
    if (off > 0.1) return null;
  }
  return [a, b];
}
// a run's segments, raw indices kept (features and seg_heights key on them)
const flipSeg = (s) => ({ ...s, a: s.b, b: s.a, runU0: s.runU1, runU1: s.runU0 });
function reverseChain(ch) { return { ...ch, segs: ch.segs.slice().reverse().map(flipSeg) }; }
const chainStart = (ch) => ch.segs[0].a;
const chainEnd = (ch) => ch.segs[ch.segs.length - 1].b;

// ── 0. wall stacks: runs traced on the same polyline are one wall line of stacked bands ─────────
function coincident(a, b) {
  if (a.pts.length !== b.pts.length) return false;
  const n = a.pts.length;
  let fw = true, bw = true;
  for (let i = 0; i < n && (fw || bw); i++) {
    if (fw && dist(a.pts[i], b.pts[i]) > STACK_TOL_FT) fw = false;
    if (bw && dist(a.pts[i], b.pts[n - 1 - i]) > STACK_TOL_FT) bw = false;
  }
  return fw || bw;
}
/** Group one sheet's runs into STACKS (≥ 2 coincident runs) and mark each member: run.stack =
 *  { id, members, below, above, overlaps } — below / above = the member band this one sits on /
 *  carries (its top meets the other's start), overlaps = members sharing some height with it. */
export function stackRuns(runs) {
  const parent = new Map(runs.map((r) => [r.id, r.id]));
  const find = (x) => { while (parent.get(x) !== x) { parent.set(x, parent.get(parent.get(x))); x = parent.get(x); } return x; };
  for (let i = 0; i < runs.length; i++) for (let j = i + 1; j < runs.length; j++) {
    if (runs[i].sheet === runs[j].sheet && coincident(runs[i], runs[j])) parent.set(find(runs[j].id), find(runs[i].id));
  }
  const groups = new Map();
  for (const r of runs) { const k = find(r.id); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(r); }
  const out = [];
  for (const [k, members] of groups) {
    if (members.length < 2) continue;
    const id = `stack:${k}`;
    for (const r of members) {
      const lo = r.baseAff, hi = r.baseAff + r.heightFt;
      const others = members.filter((m) => m !== r);
      r.stack = {
        id, members: members.map((m) => m.id),
        below: others.find((m) => Math.abs(m.baseAff + m.heightFt - lo) <= BAND_TOL_FT && lo > BAND_TOL_FT)?.id || null,
        above: others.find((m) => Math.abs(m.baseAff - hi) <= BAND_TOL_FT)?.id || null,
        overlaps: others.filter((m) => Math.min(hi, m.baseAff + m.heightFt) - Math.max(lo, m.baseAff) > BAND_TOL_FT).map((m) => m.id),
      };
    }
    out.push({ id, members });
  }
  return out;
}
const sameStack = (a, b) => !!(a.stack && b.stack && a.stack.id === b.stack.id);

// ── 1. headers: a short straight run across the gap between two taller runs' ends ─────────────
function findHeaders(runs) {
  const headers = new Map();
  for (const R of runs) {
    if (R.wall?.header === false || R.stack) continue;       // a band of a stack is never a header
    const ends = straightEnds(R.pts);
    if (!ends) continue;
    const match = (p) => {
      let best = null;
      for (const X of runs) {
        if (X === R || X.sheet !== R.sheet || !(X.heightFt > R.heightFt + 0.05) || sameStack(X, R)) continue;
        for (const q of [X.pts[0], X.pts[X.pts.length - 1]]) {
          const d = dist(p, q);
          if (d <= HEADER_TOL_FT && (!best || d < best.d)) best = { d, run: X, pt: q };
        }
      }
      return best;
    };
    const m0 = match(ends[0]), m1 = match(ends[1]);
    if (m0 && m1 && !(m0.run === m1.run && dist(m0.pt, m1.pt) < 1e-6)) headers.set(R.id, { run: R, m0, m1 });
  }
  return headers;
}

// ── 2. chains: runs whose ends meet (any condition, any height) ─────────────────────────────
function chainRuns(runs) {
  const left = runs.map((r) => ({ run: r, segs: runSegments(r) })).filter((x) => x.segs.length);
  const chains = [];
  while (left.length) {
    const first = left.shift();
    let ch = { segs: first.segs.slice() };
    for (let grown = true; grown;) {
      grown = false;
      for (let i = 0; i < left.length; i++) {
        const it = left[i];
        if (it.run.sheet !== first.run.sheet) continue;
        // bands of one stack are separate walls; runs chain only at the same start height
        if (ch.segs.some((sg) => sameStack(sg.run, it.run)) || Math.abs((it.run.baseAff || 0) - (first.run.baseAff || 0)) > BAND_TOL_FT) continue;
        const e = chainEnd(ch), s = chainStart(ch);
        const rs = it.segs[0].a, re = it.segs[it.segs.length - 1].b;
        let add = null;
        if (dist(e, rs) <= CHAIN_TOL_FT) add = { segs: it.segs, atEnd: true };
        else if (dist(e, re) <= CHAIN_TOL_FT) add = { segs: it.segs.slice().reverse().map(flipSeg), atEnd: true };
        else if (dist(s, re) <= CHAIN_TOL_FT) add = { segs: it.segs, atEnd: false };
        else if (dist(s, rs) <= CHAIN_TOL_FT) add = { segs: it.segs.slice().reverse().map(flipSeg), atEnd: false };
        if (!add) continue;
        ch.segs = add.atEnd ? ch.segs.concat(add.segs) : add.segs.concat(ch.segs);
        left.splice(i, 1); grown = true; break;
      }
    }
    chains.push(ch);
  }
  return chains;
}

// ── 3. a header joins / closes the chains whose ends it spans ─────────────────────────────
function applyHeaders(chains, headers) {
  for (const hd of headers.values()) {
    const ends = [];
    chains.forEach((ch, ci) => {
      ends.push({ ci, at: "start", pt: chainStart(ch) });
      ends.push({ ci, at: "end", pt: chainEnd(ch) });
    });
    const near = (p) => ends.filter((e) => dist(e.pt, p) <= HEADER_TOL_FT).sort((x, y) => dist(x.pt, p) - dist(y.pt, p))[0];
    const e0 = near(hd.m0.pt), e1 = near(hd.m1.pt);
    if (!e0 || !e1 || (e0.ci === e1.ci && e0.at === e1.at)) { hd.orphan = true; continue; }
    const H = hd.run;
    const mk = (a, b, hFace) => ({ run: H, raw: 0, a, b, len: dist(a, b), runU0: 0, runU1: dist(H.pts[0], H.pts[H.pts.length - 1]), h: hFace, header: true });
    if (e0.ci === e1.ci) {
      // one chain, both of its ends: the header closes the loop
      const ch = chains[e0.ci];
      const hFace = Math.max(ch.segs[0].h, ch.segs[ch.segs.length - 1].h);
      ch.segs.push(mk(chainEnd(ch), chainStart(ch), hFace));
      ch.closedByHeader = true;
      hd.used = true;
    } else {
      let A = chains[e0.ci], B = chains[e1.ci];
      if (e0.at === "start") A = reverseChain(A);
      if (e1.at === "end") B = reverseChain(B);
      const hFace = Math.max(A.segs[A.segs.length - 1].h, B.segs[0].h);
      const joined = { segs: [...A.segs, mk(chainEnd(A), chainStart(B), hFace), ...B.segs] };
      const keep = chains.filter((_, i) => i !== e0.ci && i !== e1.ci);
      chains.length = 0; chains.push(joined, ...keep);
      hd.used = true;
    }
  }
  return chains;
}

// ── 4. which side of the wall is the tiled face (votes over segments, lib/membranes.js rule) ──
const SURROUND_RE = /\bTUB\b|SHOWER|SURROUND|ALCOVE/i;
function turnSum(segs, closed) {
  let sum = 0;
  const n = segs.length;
  for (let i = closed ? 0 : 1; i < n; i++) {
    const p = segs[(i - 1 + n) % n], q = segs[i];
    const t = turnOf(p.b.x - p.a.x, p.b.y - p.a.y, q.b.x - q.a.x, q.b.y - q.a.y);
    if (Math.abs(deg(t)) >= COLLINEAR_DEG) sum += t;
  }
  return sum;
}
function faceSideOf(segs, closed, floorRings, surround) {
  // a tub / shower SURROUND is tiled inside its U — the floor test reads it backwards when the
  // tub itself is not a floor region and the rooms around it are
  if (surround && !closed) {
    const sum = turnSum(segs, closed);
    if (Math.abs(sum) >= Math.PI - 0.2) return { side: Math.sign(sum), from: "surround" };
  }
  let vote = 0;
  for (const s of segs) {
    const L = s.len; if (!(L > 0)) continue;
    const mx = (s.a.x + s.b.x) / 2, my = (s.a.y + s.b.y) / 2, nx = -(s.b.y - s.a.y) / L, ny = (s.b.x - s.a.x) / L;
    const off = Math.min(0.5, L / 4);
    const inP = floorRings.some((r) => pointInRing({ x: mx + nx * off, y: my + ny * off }, r));
    const inM = floorRings.some((r) => pointInRing({ x: mx - nx * off, y: my - ny * off }, r));
    if (inP !== inM) vote += inP ? 1 : -1;
  }
  if (vote) return { side: Math.sign(vote), from: "floor" };
  const sum = turnSum(segs, closed);
  if (Math.abs(sum) >= Math.PI - 1e-3) return { side: Math.sign(sum), from: "turns" };
  return { side: 0, from: "unknown" };
}

const TOP_CEILING_RE = /FLOOR\s*TO\s*CEILING|FULL[\s-]*HEIGHT|TO\s*(?:THE\s*)?CEILING|FLR\.?\s*TO\s*CLG|\bF\.?T\.?C\.?\b/i;
const TOP_EXPOSED_RE = /WAINSCOT/i;
// the top edge's kind and where that answer came from
export function topOf(run, cond) {
  const own = run.wall?.top || cond?.wall_top;
  if (own === "ceiling" || own === "exposed") return { top: own, from: run.wall?.top ? "run" : "condition" };
  const text = `${cond?.finish_tag || ""} ${run.label || ""} ${cond?.name || ""}`;
  if (TOP_CEILING_RE.test(text)) return { top: "ceiling", from: "text" };
  if (TOP_EXPOSED_RE.test(text)) return { top: "exposed", from: "text" };
  return { top: "exposed", from: "unknown" };
}

// ── 5. faces, joints, edges ──────────────────────────────────────────────────────────────
function buildWall(ch, ctx, idx) {
  const { cById, floorRingsBySheet } = ctx;
  let segs = ch.segs;
  const sheet = segs[0].run.sheet;
  const closed = !!ch.closedByHeader || (segs.length >= 3 && dist(chainStart(ch), chainEnd(ch)) <= CHAIN_TOL_FT);
  // faces: consecutive collinear segments of the same run and height are one face
  const faces = [];
  for (const s of segs) {
    const f = faces[faces.length - 1];
    const ls = f ? f.segs[f.segs.length - 1] : null;
    const t = ls ? turnOf(ls.b.x - ls.a.x, ls.b.y - ls.a.y, s.b.x - s.a.x, s.b.y - s.a.y) : 0;
    if (f && f.run === s.run && Math.abs(f.h - s.h) < 1e-6 && !s.header && !f.header && Math.abs(deg(t)) < COLLINEAR_DEG) {
      f.segs.push(s); f.b = s.b; f.len += s.len;
    } else faces.push({ segs: [s], a: s.a, b: s.b, len: s.len, run: s.run, h: s.h, header: !!s.header });
  }
  // a closed loop's last face may continue its first (drawn starting mid-wall)
  const texts = [...new Set(segs.map((x) => x.run))].map((r) => `${r.label} ${cById.get(r.condId)?.finish_tag || ""}`).join(" ");
  let fs = faceSideOf(segs, closed, floorRingsBySheet[sheet] || [], SURROUND_RE.test(texts));
  // the estimator's flip (the elevation labels every corner IN / OUT so a wrong side shows)
  if (segs.some((x) => x.run.wall?.flip_face) && fs.side) fs = { side: -fs.side, from: `${fs.from}, flipped` };
  let u = 0;
  const id = `wall:${segs[0].run.id}`;
  faces.forEach((f, i) => {
    f.id = `${id}:f${i + 1}`; f.index = i; f.u0 = u; f.u1 = u + f.len; u = f.u1;
    f.cond = cById.get(f.run.condId) || null;
    const tp = topOf(f.run, f.cond);
    f.top = tp.top; f.topFrom = tp.from;
    // the tile band's datum above the finished floor (a tub rim at 1'-6", a band in a stack) — drawing only
    f.baseAff = Math.max(0, Number(f.run.wall?.base_aff_ft) || 0);
    // the bottom: the run's own word, else a BAND JOINT when it sits on another band of its stack,
    // else (starting above the floor with nothing under it) an EXPOSED bottom edge, else as before
    const st = f.run.stack;
    f.bottom = f.run.wall?.bottom || (st?.below ? "band" : null)
      || (f.baseAff > BAND_TOL_FT && !f.cond?.wall_bottom ? "exposed" : null)
      || f.cond?.wall_bottom || (/\bTUB\b/i.test(`${f.run.label} ${f.cond?.finish_tag || ""}`) ? "tub"
        // a backsplash stands on a counter, not the floor: no floor edge, and the 3D sets it on the
        // counter (scene3dWalls faceBase: 3'-0" assumed and flagged until the run states its base)
        : /BACK\s*SPLASH|\bSPLASH\b/i.test(`${f.run.label} ${f.cond?.finish_tag || ""} ${f.cond?.name || ""}`) ? "none" : "floor");
    // a band carrying another band on top: no top edge (the joint is the upper band's bottom)
    if (st?.above && !f.run.wall?.top) { f.top = "band"; f.topFrom = "stack"; }
    f.v0Aff = f.baseAff; f.v1Aff = f.baseAff + f.h;
  });
  const lengthFt = u;
  // joints between faces (and last → first on a loop)
  const joints = [];
  const jointAt = (fa, fb, uAt) => {
    const sa = fa.segs[fa.segs.length - 1], sb = fb.segs[0];
    const t = turnOf(sa.b.x - sa.a.x, sa.b.y - sa.a.y, sb.b.x - sb.a.x, sb.b.y - sb.a.y);
    const flat = Math.abs(deg(t)) < COLLINEAR_DEG;
    const kind = flat ? "flat" : !fs.side ? "unknown" : Math.sign(t) === fs.side ? "inside" : "outside";
    joints.push({ u: uAt, from: fa.id, to: fb.id, kind, turnDeg: r2(deg(t)), fa, fb });
  };
  for (let i = 0; i + 1 < faces.length; i++) jointAt(faces[i], faces[i + 1], faces[i].u1);
  if (closed && faces.length > 1) jointAt(faces[faces.length - 1], faces[0], lengthFt);
  // open ends: jamb (a door gap), exposed, or butt — an estimator override on the end run wins
  const ends = { start: null, end: null };
  let gap = null;
  if (!closed) {
    const s0 = segs[0], sN = segs[segs.length - 1];
    const ovr = (seg, atStart) => {
      const e = seg.run.wall?.ends; if (!Array.isArray(e)) return null;
      // the chain start is the run's vertex 0 when the segment runs forward
      const forward = seg.runU1 >= seg.runU0;
      return (atStart ? (forward ? e[0] : e[1]) : (forward ? e[1] : e[0])) || null;
    };
    const A = chainStart(ch), B = chainEnd(ch), g = dist(A, B);
    const inline = (seg) => {
      const d1x = seg.b.x - seg.a.x, d1y = seg.b.y - seg.a.y, t = Math.abs(deg(turnOf(d1x, d1y, B.x - A.x, B.y - A.y)));
      return Math.min(t, 180 - t) <= GAP_INLINE_DEG;
    };
    // a door gap is a ROOM traced around to its door: at least two corners, the ends in line
    const corners = joints.filter((j) => j.kind !== "flat").length;
    const isGap = corners >= 2 && g > 1 && g <= GAP_MAX_FT && (inline(s0) || inline(sN));
    if (isGap) gap = { widthFt: r2(g), inferred: "door_gap" };
    ends.start = ovr(s0, true) || (isGap ? "jamb" : "exposed");
    ends.end = ovr(sN, false) || (isGap ? "jamb" : "exposed");
  }
  // features (run-local u → wall u → the face that holds them)
  const wallUofRun = (run, uRun) => {
    for (const s of segs) {
      if (s.run !== run || s.header) continue;
      const lo = Math.min(s.runU0, s.runU1), hi = Math.max(s.runU0, s.runU1);
      if (uRun < lo - 1e-6 || uRun > hi + 1e-6) continue;
      const faceOf = faces.find((f) => f.segs.includes(s));
      const before = faceOf.segs.slice(0, faceOf.segs.indexOf(s)).reduce((n, x) => n + x.len, 0);
      const t = (uRun - s.runU0) / (s.runU1 - s.runU0 || 1);
      return faceOf.u0 + before + t * s.len;
    }
    return null;
  };
  const place = (run, list, kind) => {
    for (const x of list || []) {
      const w = Number(x.width_ft) || 0, u0r = Number(x.u_ft) || 0;
      const p = wallUofRun(run, u0r), q = wallUofRun(run, u0r + w);
      if (p == null) continue;
      const a = q == null ? p : Math.min(p, q), b = q == null ? p + w : Math.max(p, q);
      if (kind === "openings") {
        // Developed openings may cross a corner or a height/condition face.
        for (const face of faces) {
          const lo = Math.max(face.u0, a), hi = Math.min(face.u1, b);
          if (hi > lo) (face.openings ||= []).push({ ...x, u0: lo, u1: hi });
        }
        continue;
      }
      const face = faces.find((f) => a >= f.u0 - 1e-6 && a < f.u1 - 1e-6) || faces.find((f) => Math.abs(a - f.u1) < 1e-6);
      if (!face) continue;
      (face[kind] ||= []).push({ ...x, u0: Math.max(face.u0, a), u1: Math.min(face.u1, b) });
    }
  };
  const runsInChain = [...new Set(segs.map((s) => s.run))];
  for (const run of runsInChain) {
    const W = run.wall || {};
    place(run, W.openings, "openings");
    place(run, W.niches, "niches");
    place(run, W.benches, "benches");
  }
  // header faces: the gap under the header is an opening (door-type unless the run says otherwise)
  for (const f of faces) {
    if (!f.header) continue;
    const hH = f.run.heightFt;
    (f.openings ||= []).push({ id: `inf:${f.run.id}`, kind: f.run.wall?.opening_kind || "door", u0: f.u0, u1: f.u1,
      sill_ft: 0, head_ft: r2(Math.max(0, f.h - hH)), inferred: "header_run", header_run_lf: r2(dist(f.run.pts[0], f.run.pts[f.run.pts.length - 1])) });
  }
  const curbs = [];
  for (const run of runsInChain) for (const c of run.wall?.curbs || []) {
    const L = Number(c.length_ft) > 0 ? Number(c.length_ft) : gap ? 0 : (!closed ? dist(chainStart(ch), chainEnd(ch)) : 0);
    curbs.push({ ...c, lengthFt: r2(L), heightFt: Number(c.height_ft) || 0, depthFt: Number(c.depth_ft) || 0, condId: run.condId, run });
  }

  // ── edges (developed coords: u along the wall, v up from the floor) ──
  const edges = [];
  let en = 0;
  const edge = (face, kind, u0, v0, u1, v1, extra = {}) => {
    const len = Math.hypot(u1 - u0, v1 - v0);
    if (!(len > 0.01)) return null;
    const e = { id: `${face ? face.id : id}:e${++en}`, face: face ? face.id : null, condId: face ? face.run.condId : extra.condId, kind, u0, v0, u1, v1, lengthFt: len, ...extra };
    edges.push(e); return e;
  };
  // an interval [a,b] minus a list of [lo,hi] cuts
  const minus = (a, b, cuts) => {
    let parts = [[a, b]];
    for (const [lo, hi] of cuts) parts = parts.flatMap(([p, q]) => (hi <= p || lo >= q ? [[p, q]] : [[p, lo], [hi, q]].filter(([x, y]) => y - x > 0.01)));
    return parts;
  };
  for (const f of faces) {
    const ops = (f.openings || []).map((o) => ({ ...o, sill: Math.max(0, Number(o.sill_ft) || 0), head: Math.min(f.h, Number(o.head_ft) || 0) })).filter((o) => o.head > o.sill && o.u1 > o.u0);
    f.openings = ops;
    // bottom (floor / tub line) minus the doors that reach the floor
    if (f.bottom !== "none") for (const [p, q] of minus(f.u0, f.u1, ops.filter((o) => o.sill <= 0.01).map((o) => [o.u0, o.u1])))
      edge(f, f.bottom === "tub" ? "bottom_tub" : f.bottom === "band" ? "band_joint" : f.bottom === "exposed" ? "bottom_exposed" : "bottom_floor", p, 0, q, 0);
    // top minus the openings that reach the top (none where another band of the stack starts)
    if (f.top !== "band") for (const [p, q] of minus(f.u0, f.u1, ops.filter((o) => o.head >= f.h - 0.01).map((o) => [o.u0, o.u1])))
      edge(f, f.top === "ceiling" ? "top_ceiling" : "top_exposed", p, f.h, q, f.h, f.topFrom === "unknown" && f.top === "exposed" ? { assumed: "top" } : {});
    // openings: a door dies into its frame; a window / cased opening shows a tile edge
    for (const o of ops) {
      // both jambs, always — at a face edge the jamb is where the NEXT face's tile stops at the
      // frame (the corner / end edge there is cut around the opening, so nothing counts twice)
      const k = o.kind === "door" ? "opening_frame" : "opening_edge";
      edge(f, k, o.u0, o.sill, o.u0, o.head, { opening: o.id });
      edge(f, k, o.u1, o.sill, o.u1, o.head, { opening: o.id });
      if (o.head < f.h - 0.01) edge(f, k, o.u0, o.head, o.u1, o.head, { opening: o.id });
      if (o.sill > 0.01) edge(f, k, o.u0, o.sill, o.u1, o.sill, { opening: o.id });
    }
    // niches: the frame is an outside edge (trim), the box's corners are inside corners
    for (const n of f.niches || []) {
      const w = n.u1 - n.u0, sill = Number(n.sill_ft) || 0, h = Number(n.height_ft) || 0, d = Number(n.depth_ft) || 0;
      n.sill = sill; n.h = h; n.d = d; n.w = w;
      if (!(w > 0 && h > 0)) continue;
      edge(f, "niche_edge", n.u0, sill, n.u1, sill, { niche: n.id }); edge(f, "niche_edge", n.u0, sill + h, n.u1, sill + h, { niche: n.id });
      edge(f, "niche_edge", n.u0, sill, n.u0, sill + h, { niche: n.id }); edge(f, "niche_edge", n.u1, sill, n.u1, sill + h, { niche: n.id });
      if (d > 0) edges.push({ id: `${f.id}:e${++en}`, face: f.id, condId: f.run.condId, kind: "niche_inside", u0: n.u0, v0: sill, u1: n.u1, v1: sill, lengthFt: 2 * (w + h) + 4 * d, niche: n.id, drawn: false });
    }
    // benches: the tiled top, front and free ends; the top-front arris and free-end arrises are edges
    for (const b of f.benches || []) {
      const w = b.u1 - b.u0, d = Number(b.depth_ft) || 0, h = Number(b.height_ft) || 0;
      if (!(w > 0 && d > 0 && h > 0)) continue;
      // a CORNER (triangular) bench sits in an inside corner: both legs on walls, so it tiles its
      // top triangle and its hypotenuse face, and its one arris is the hypotenuse's top edge
      // (Tread's KERDI-BOARD-SB triangular prefab — its benchGeom rule, with a bench-face fix)
      if (b.shape === "corner") {
        b.w = w; b.d = d; b.h = h; b.corner = true; b.endL = "butt"; b.endR = "butt";
        const hyp = Math.hypot(w, d);
        edges.push({ id: `${f.id}:e${++en}`, face: f.id, condId: f.run.condId, kind: "bench_edge", u0: b.u0, v0: h, u1: b.u1, v1: h, lengthFt: hyp, bench: b.id, drawn: false });
        continue;
      }
      // an end is BUTT when it sits against an inside corner (the next wall), else it stands free
      const endKind = (i, atFaceEdge, joint) => {
        const e = b.ends?.[i];
        if (e === "free" || e === "butt") return e;
        return atFaceEdge && joint && joint.kind === "inside" ? "butt" : "free";
      };
      const jL = joints.find((j) => Math.abs(j.u - f.u0) < 1e-6 && j.to === f.id) || (closed && f.index === 0 ? joints.find((j) => j.to === f.id) : null);
      const jR = joints.find((j) => Math.abs(j.u - f.u1) < 1e-6 && j.from === f.id);
      b.endL = endKind(0, b.u0 <= f.u0 + 0.25, jL); b.endR = endKind(1, b.u1 >= f.u1 - 0.25, jR);
      b.w = w; b.d = d; b.h = h;
      edge(f, "bench_edge", b.u0, h, b.u1, h, { bench: b.id });
      if (b.endL === "free") { edge(f, "bench_edge", b.u0, 0, b.u0, h, { bench: b.id }); edges.push({ id: `${f.id}:e${++en}`, face: f.id, condId: f.run.condId, kind: "bench_edge", u0: b.u0, v0: h, u1: b.u0, v1: h, lengthFt: d, bench: b.id, drawn: false }); }
      if (b.endR === "free") { edge(f, "bench_edge", b.u1, 0, b.u1, h, { bench: b.id }); edges.push({ id: `${f.id}:e${++en}`, face: f.id, condId: f.run.condId, kind: "bench_edge", u0: b.u1, v0: h, u1: b.u1, v1: h, lengthFt: d, bench: b.id, drawn: false }); }
    }
  }
  // joints: corner edges up to the lower face's height, less any opening that touches the joint;
  // the taller face's side above a lower EXPOSED top is an exposed step edge
  const openAt = (f, uAt) => (f.openings || []).filter((o) => Math.abs(o.u0 - uAt) < 0.06 || Math.abs(o.u1 - uAt) < 0.06);
  for (const j of joints) {
    const lo = Math.min(j.fa.h, j.fb.h), hi = Math.max(j.fa.h, j.fb.h);
    const cuts = [...openAt(j.fa, j.fa.u1), ...openAt(j.fb, j.fb.u0)].map((o) => [o.sill, o.head]);
    if (j.kind !== "flat") {
      const k = j.kind === "inside" ? "inside_corner" : j.kind === "outside" ? "outside_corner" : "unknown_corner";
      for (const [p, q] of minus(0, lo, cuts)) {
        const e = edge(j.fa, k, j.u, p, j.u, q, { joint: true });
        if (e) { e.faces = [j.fa.id, j.fb.id]; j.edge = j.edge || e.id; }
      }
    }
    if (hi - lo > 0.01) {
      const lower = j.fa.h < j.fb.h ? j.fa : j.fb, taller = lower === j.fa ? j.fb : j.fa;
      if (lower.top !== "ceiling") edge(taller, "exposed_end", j.u, lo, j.u, hi, { step: true });
    }
  }
  if (!closed) {
    const f0 = faces[0], fN = faces[faces.length - 1];
    const endEdge = (f, uAt, kind) => {
      const cuts = openAt(f, uAt).map((o) => [o.sill, o.head]);
      if (kind === "butt") return;
      for (const [p, q] of minus(0, f.h, cuts)) edge(f, kind === "jamb" ? "opening_frame" : "exposed_end", uAt, p, uAt, q, { end: uAt === f.u0 ? "start" : "end" });
    };
    endEdge(f0, f0.u0, ends.start);
    endEdge(fN, fN.u1, ends.end);
  }
  // curbs (a solid on the floor across the opening): top + both faces tiled, two top arrises
  for (const c of curbs) {
    if (!(c.lengthFt > 0 && c.heightFt > 0 && c.depthFt > 0)) continue;
    c.id ||= `curb:${c.run.id}`;
    const f = faces.find((x) => x.run === c.run) || faces[0];
    const L = c.lengthFt;
    edges.push({ id: `${id}:e${++en}`, face: null, condId: c.condId, kind: "curb_edge", u0: 0, v0: c.heightFt, u1: L, v1: c.heightFt, lengthFt: L, curb: c.id, drawn: false });
    edges.push({ id: `${id}:e${++en}`, face: null, condId: c.condId, kind: "curb_edge", u0: 0, v0: c.heightFt, u1: L, v1: c.heightFt, lengthFt: L, curb: c.id, drawn: false });
    c.freeEnds = c.ends === "free" ? 2 : 0;
    if (c.freeEnds) for (let i = 0; i < 2; i++) edges.push({ id: `${id}:e${++en}`, face: null, condId: c.condId, kind: "curb_edge", u0: 0, v0: 0, u1: 0, v1: c.heightFt, lengthFt: c.heightFt + c.depthFt, curb: c.id, drawn: false });
    c.sf = r2(L * c.depthFt + 2 * L * c.heightFt + (c.freeEnds ? 2 * c.depthFt * c.heightFt : 0));
    c.face = f.id;
  }
  // pony / knee walls (a solid standing in the shower, like a curb): tiled faces + every outside
  // corner that has tile on either of its two faces (Tread partialGeom, feet)
  const ponies = [];
  for (const run of runsInChain) for (const pw of run.wall?.ponies || []) {
    const g = ponyGeom(pw);
    if (!g.valid) continue;
    const pid = pw.id || `pony:${run.id}:${ponies.length}`;
    for (const c of g.corners) edges.push({ id: `${id}:e${++en}`, face: null, condId: run.condId, kind: c.kind, u0: 0, v0: 0, u1: 0, v1: 0, lengthFt: c.lengthFt, pony: pid, corner: c.id, drawn: false });
    ponies.push({ ...pw, id: pid, ...g, condId: run.condId, run });
  }
  // ── areas per face ──
  for (const f of faces) {
    f.grossSf = f.len * f.h;
    f.openingsSf = unionRectangleArea((f.openings || []).map(o => [o.u0, o.sill, o.u1, o.head]));
    f.nicheReturnSf = (f.niches || []).reduce((n, x) => n + (x.w > 0 && x.h > 0 ? 2 * (x.d || 0) * (x.w + x.h) : 0), 0);
    f.benchSf = (f.benches || []).reduce((n, b) => n + (!(b.w > 0) ? 0
      : b.corner ? (b.w * b.d) / 2 + Math.hypot(b.w, b.d) * b.h
        : b.w * b.d + b.w * b.h + ((b.endL === "free") + (b.endR === "free")) * b.d * b.h), 0);
    f.tiledSf = f.grossSf - f.openingsSf + f.nicheReturnSf + f.benchSf;
    f.copies = Math.max(1, Math.round(Number(f.cond?.multiplier) || 1));
    f.membrane = f.cond ? membraneRows(f.cond).map((r) => r.item || "") : [];
  }
  // ── membrane band on this wall (lib/membranes.js D4-A: inside corners × H, the foot unless the
  // floor membrane on the sheet bands it) — drawn on the elevation, never re-priced here ──
  const footByFloor = ctx.floorBandSheets.has(sheet);
  const band = [];
  for (const e of edges) {
    const f = faces.find((x) => x.id === e.face);
    if (!f || !f.membrane.length || e.drawn === false) continue;
    if (e.kind === "inside_corner") {
      const other = faces.find((x) => x.id === (e.faces || [])[1]);
      if (other && other.membrane.length) band.push({ ...e, bandKind: "corner" });
    } else if (e.kind === "bottom_floor" && !footByFloor) band.push({ ...e, bandKind: "foot" });
  }
  const measuredSf = runsInChain.reduce((n, r) => n + r.areaSf, 0);
  const warnings = [];
  if (joints.some((j) => j.kind === "unknown")) warnings.push({ code: "corner_side_unknown", message: `${joints.filter((j) => j.kind === "unknown").length} corner(s) of unknown kind — no floor region on the sheet says which side the tile is on, so inside/outside is not guessed` });
  for (const f of faces) if (f.header) warnings.push({ code: "opening_inferred", message: `an opening ${r2(f.len)}' wide under the ${r2(f.run.heightFt)}' run "${f.run.label || f.run.id}" was read from the header run (tile above it only) — set its real sill/head if it is a window` });
  if (gap) warnings.push({ code: "door_gap", message: `a ${gap.widthFt}' gap between the run's two ends reads as a doorway — both ends are jambs (set an end to exposed if not)` });
  const stackRun = runsInChain.find((r) => r.stack);
  const ovl = stackRun ? runsInChain.flatMap((r) => (r.stack?.overlaps || []).map((o) => [r, o])) : [];
  const differentTrades = ([r, o]) => {
    const a = cById.get(r.condId)?.trade, b = cById.get(ctx.runById.get(o)?.condId)?.trade;
    return a && b && String(a).toLowerCase() !== String(b).toLowerCase();
  };
  const sameScope = ovl.filter(pair => !differentTrades(pair));
  if (ovl.some(differentTrades)) warnings.push({ code: "trade_layers", message: "Different explicit trades share this physical wall line. Their quantities remain separate; combined model totals sum trade faces, not unique physical wall area. No material thickness is inferred." });
  if (sameScope.length) warnings.push({ code: "stack_overlap", message: `bands overlap on this wall line: ${[...new Set(sameScope.map(([r, o]) => `${cById.get(r.condId)?.finish_tag || r.condId} ${fmtBand(r)} and ${cById.get(ctx.runById.get(o)?.condId)?.finish_tag || o} ${fmtBand(ctx.runById.get(o))}`))].join("; ")} — set where each band starts (▥ Wall elevations → stack) or that height is counted twice` });
  return {
    id, index: idx, sheet_id: sheet, closed, faceSide: fs.side, faceFrom: fs.from, lengthFt, heightFt: Math.max(...faces.map((f) => f.h)),
    faces, joints, ends, gap, curbs, ponies, edges, band, runIds: runsInChain.map((r) => r.id), measuredSf, warnings,
    // the wall line's STACK (null when this wall is a single band): filled once every wall is built
    stackId: stackRun?.stack.id || null, baseAff: faces[0]?.baseAff || 0,
    // the builder's record (lib/surround.js) and the chain's plan polyline (feet) — what a 3D
    // view needs to stand the tub / pan in the alcove the tile wraps
    surround: runsInChain.map((r) => r.wall?.surround).find((x) => x && typeof x === "object") || null,
    planPts: [chainStart(ch), ...segs.map((s) => s.b)],
    pending: runsInChain.some((r) => r.pending),
    label: runsInChain.map((r) => r.label).filter(Boolean)[0] || "",
  };
}

// ── pony / knee walls (Tread's partialGeom, in feet) ──────────────────────────
// A knee wall on the shower front or a side that stops short of the ceiling. Its WET face is
// always tiled; the DRY face, the CAP and each END are choices (a quartz cap, a painted dry face
// behind the glass). Each end is butt (dies into a wall: an inside corner, no tile, no trim),
// open (stands free, not tiled — the wet face's tile still ends there, so that corner IS trimmed)
// or tile (tiled across the thickness). The rule for trim: every OUTSIDE corner with tile on one
// or more of its two faces takes trim — enumerated, never summed, so the LF and a 3D view's trim
// beads come off one list. Kinds map onto the model's: an arris between two TILED faces is an
// outside corner, a tile edge against an untiled face is a top / exposed end.
export function ponyGeom(pw = {}) {
  const L = Math.max(0, Number(pw.length_ft) || 0), h = Math.max(0, Number(pw.height_ft) || 0);
  const t = Math.max(0, Number(pw.thickness_ft) || 0) || 4 / 12;
  const dry = pw.dry_face ?? true, cap = pw.cap ?? true;
  const endOf = (e) => (e === "butt" || e === "open" || e === "tile" ? e : "tile");
  const ends = [endOf(pw.ends?.[0]), endOf(pw.ends?.[1])];
  const valid = L > 0 && h > 0;
  const nTiled = ends.filter((e) => e === "tile").length;
  const sf = valid ? { wet: L * h, dry: dry ? L * h : 0, cap: cap ? L * t : 0, ends: nTiled * t * h } : { wet: 0, dry: 0, cap: 0, ends: 0 };
  sf.total = sf.wet + sf.dry + sf.cap + sf.ends;
  const corners = [];
  if (valid) {
    corners.push({ id: "cap-wet", kind: cap ? "outside_corner" : "top_exposed", lengthFt: L });
    if (dry || cap) corners.push({ id: "cap-dry", kind: dry && cap ? "outside_corner" : "top_exposed", lengthFt: L });
    ends.forEach((e, i) => {
      if (e === "butt") return;
      const tiled = e === "tile", w = i === 0 ? "start" : "far";
      corners.push({ id: `${w}-wet`, kind: tiled ? "outside_corner" : "exposed_end", lengthFt: h });
      if (dry || tiled) corners.push({ id: `${w}-dry`, kind: dry && tiled ? "outside_corner" : "exposed_end", lengthFt: h });
      if (cap || tiled) corners.push({ id: `${w}-cap`, kind: cap && tiled ? "outside_corner" : "top_exposed", lengthFt: t });
    });
  }
  return { valid, lengthFt: L, heightFt: h, thicknessFt: t, dryFace: dry, cap, ends, sf, corners, trimLf: corners.reduce((n, c) => n + c.lengthFt, 0) };
}

// junction pieces a family's trim runs need on one wall (× copies of the face they sit on)
function junctionsOf(wall, cById) {
  const out = [];  // { family, kind: in_turn|out_turn|inplane|end, copies, at }
  const trimmed = (e) => e && e.profile && e.profile !== "SEALANT";
  const byFace = (fid, kind, pred = () => true) => wall.edges.filter((e) => e.face === fid && e.kind === kind && pred(e));
  // wainscot top turning a corner
  for (const j of wall.joints) {
    if (j.kind !== "inside" && j.kind !== "outside") continue;
    const ta = byFace(j.fa.id, "top_exposed", (e) => Math.abs(e.u1 - j.u) < 0.02)[0];
    const tb = byFace(j.fb.id, "top_exposed", (e) => Math.abs(e.u0 - (j.u === wall.lengthFt && wall.closed ? 0 : j.u)) < 0.02)[0];
    if (trimmed(ta) && trimmed(tb) && ta.profile === tb.profile && Math.abs(j.fa.h - j.fb.h) < 0.01)
      out.push({ family: ta.profile, kind: j.kind === "inside" ? "in_turn" : "out_turn", copies: j.fa.copies, at: `top @ ${r2(j.u)}'` });
    else if (j.kind === "outside") {
      // a vertical outside-corner trim meeting a top trim in the plane
      const c = wall.edges.find((e) => e.kind === "outside_corner" && Math.abs(e.u0 - j.u) < 0.02);
      if (trimmed(c) && (trimmed(ta) || trimmed(tb))) out.push({ family: c.profile, kind: "inplane", copies: j.fa.copies, at: `corner top @ ${r2(j.u)}'` });
    }
  }
  // wainscot top meeting an exposed end / step: an in-plane corner; at a jamb: a free end
  for (const e of wall.edges) {
    if (!trimmed(e) || e.kind !== "top_exposed") continue;
    for (const uEnd of [e.u0, e.u1]) {
      const vert = wall.edges.find((x) => (x.kind === "exposed_end") && Math.abs(x.u0 - uEnd) < 0.02 && Math.abs(Math.max(x.v0, x.v1) - e.v0) < 0.02);
      const frame = wall.edges.find((x) => x.kind === "opening_frame" && Math.abs(x.u0 - uEnd) < 0.02 && Math.abs(x.u1 - uEnd) < 0.02);
      const f = wall.faces.find((x) => x.id === e.face);
      if (vert && trimmed(vert)) out.push({ family: e.profile, kind: "inplane", copies: f.copies, at: `top/end @ ${r2(uEnd)}'` });
      else if (frame || (wall.ends.start === "jamb" && Math.abs(uEnd) < 0.02) || (wall.ends.end === "jamb" && Math.abs(uEnd - wall.lengthFt) < 0.02))
        out.push({ family: e.profile, kind: "end", copies: f.copies, at: `top at a frame @ ${r2(uEnd)}'` });
    }
  }
  for (const f of wall.faces) {
    for (const n of f.niches || []) {
      const ne = wall.edges.find((e) => e.niche === n.id && e.kind === "niche_edge");
      if (trimmed(ne)) out.push({ family: ne.profile, kind: "inplane", copies: f.copies * 4, at: `niche ${n.id}` });
    }
    for (const b of f.benches || []) {
      const be = wall.edges.find((e) => e.bench === b.id && e.kind === "bench_edge");
      const free = (b.endL === "free") + (b.endR === "free");
      if (trimmed(be) && free) out.push({ family: be.profile, kind: "out_turn", copies: f.copies * free, at: `bench ${b.id}` });
    }
  }
  for (const c of wall.curbs) {
    const ce = wall.edges.find((e) => e.curb === c.id);
    if (trimmed(ce) && c.freeEnds) out.push({ family: ce.profile, kind: "out_turn", copies: 2 * c.freeEnds * Math.max(1, Math.round(Number(cById.get(c.condId)?.multiplier) || 1)), at: `curb ${c.id}` });
  }
  return out;
}

const TRIM_ROLE_RE = /\bTRIM\b|PROFILE|EDGE|SCHLUTER/i;
// a build-up row that already names a profile family (the estimator's / recipe's carry)
function buildupHint(cond) {
  for (const b of cond?.buildup || []) {
    if (!b || !(b.role === "trim" || TRIM_ROLE_RE.test(b.item || ""))) continue;
    const c = classifyMention(b.item || "");
    if (c && !PROFILE_FAMILIES[c.family]?.generic && !PROFILE_FAMILIES[c.family]?.product && !PROFILE_FAMILIES[c.family]?.floorOnly) return { family: c.family, row: b.key, item: b.item };
  }
  return null;
}

/**
 * The whole job's wall model.
 *   runs:              wallRunsFromShapes(...)
 *   conditions:        the canvas conditions
 *   floorRingsBySheet: floorRingsFromShapes(...)
 *   mentions:          profile mentions from the documents (GET /canvas/wall-profile-sources)
 *   floorBandSheets:   sheets where a FLOOR membrane already bands the floor/wall line
 *   stickFt:           the profile stick (default 2.5 m)
 */
export function buildWallModel({ runs, conditions, floorRingsBySheet = {}, mentions = [], floorBandSheets = new Set(), stickFt = SCHLUTER_STICK_FT }) {
  const cById = new Map((conditions || []).map((c) => [c.id, c]));
  const bySheet = new Map();
  for (const r of runs || []) { if (!bySheet.has(r.sheet)) bySheet.set(r.sheet, []); bySheet.get(r.sheet).push(r); }
  const walls = [];
  const ctx = { cById, floorRingsBySheet, floorBandSheets: floorBandSheets instanceof Set ? floorBandSheets : new Set(floorBandSheets), runById: new Map((runs || []).map((r) => [r.id, r])) };
  for (const r of runs || []) { delete r.stack; r.baseAff = Math.max(0, Number(r.wall?.base_aff_ft) || 0); }
  const stacks = [];
  for (const [, sheetRuns] of bySheet) stacks.push(...stackRuns(sheetRuns));
  for (const [, sheetRuns] of bySheet) {
    const headers = findHeaders(sheetRuns);
    const plain = sheetRuns.filter((r) => !headers.has(r.id));
    const chains = applyHeaders(chainRuns(plain), headers);
    // an orphan header (it spans nothing) is an ordinary wall run after all
    for (const hd of headers.values()) if (!hd.used) chains.push(...chainRuns([hd.run]));
    for (const ch of chains) walls.push(buildWall(ch, ctx, walls.length));
  }
  walls.forEach((w, i) => { w.index = i; w.name = `W${i + 1}`; });
  // each stack: its bands bottom-up (wall, finish, from / to AFF, SF) on every member wall
  for (const st of stacks) {
    const members = walls.filter((w) => w.stackId === st.id);
    const bands = members.flatMap((w) => [...new Set(w.faces.map((f) => f.run))].map((r) => ({ wallId: w.id, wallName: w.name, runId: r.id, condId: r.condId,
      tag: cById.get(r.condId)?.finish_tag || "", fromFt: r2(r.baseAff), toFt: r2(r.baseAff + r.heightFt), heightFt: r2(r.heightFt), sf: r2(r.areaSf),
      set: Number(r.wall?.base_aff_ft) > 0 || r.wall?.base_aff_ft === 0 })))
      .sort((a, b) => a.fromFt - b.fromFt || a.toFt - b.toFt);
    const rec = { id: st.id, walls: members.map((w) => w.id), bands, overlap: members.some((w) => w.warnings.some((x) => x.code === "stack_overlap")),
      topFt: r2(Math.max(0, ...bands.map((b) => b.toFt))) };
    for (const w of members) w.stack = rec;
  }

  // ── profiles: resolve every (condition, edge kind) present, then stamp the edges ──
  const needBy = new Map();
  for (const w of walls) for (const e of w.edges) {
    const c = cById.get(e.condId);
    if (!c || !isTileCondition(c) || !(e.kind in EDGE_KINDS)) continue;
    if (!needBy.has(c.id)) needBy.set(c.id, { condId: c.id, tag: c.finish_tag || "", kinds: new Set() });
    needBy.get(c.id).kinds.add(e.kind);
  }
  const need = [...needBy.values()];
  const overrides = Object.fromEntries((conditions || []).filter((c) => c.wall_profiles && typeof c.wall_profiles === "object").map((c) => [c.id, c.wall_profiles]));
  const hints = Object.fromEntries((conditions || []).map((c) => [c.id, buildupHint(c)]).filter(([, h]) => h));
  const jobTags = [...(conditions || []).map((c) => c.finish_tag), ...(mentions || []).map((m) => m.tag)].filter(Boolean);
  const { byCond, classified } = assignWallProfiles(need, mentions, overrides, hints, jobTags);
  const carriedFor = (condId, kind, res) => {
    if (res.family) return res.family;
    if (res.conflict?.length) return res.conflict[0];
    return hints[condId]?.family || "JOLLY";
  };
  for (const w of walls) for (const e of w.edges) {
    const res = byCond[e.condId]?.[e.kind];
    if (!res) continue;
    if (!res.family && res.source === "none") continue;   // a band joint the documents name no profile for: grout, nothing bought
    e.profile = carriedFor(e.condId, e.kind, res);
    e.profileSource = res.source;
    if (res.source === "decision") e.carried = true;
  }

  // ── decisions (cited multiple choice for #357's raise_decision) ──
  const decisions = [];
  // the canvas evidence: each WALL's runs of that condition, boxed together (≤ 3 walls)
  const runCite = (condId) => {
    const out = [];
    for (const w of walls) {
      if (out.length >= 3) break;
      const rs = [...new Set(w.faces.filter((f) => f.run.condId === condId && f.run.vertsNorm).map((f) => f.run))];
      if (!rs.length) continue;
      const vs = rs.flatMap((r) => r.vertsNorm), xs = vs.map((v) => v[0]), ys = vs.map((v) => v[1]);
      const pad = 0.02;
      out.push({ sheet_id: w.sheet_id, shape_ids: rs.map((r) => r.id),
        bbox_norm: [Math.max(0, Math.min(...xs) - pad), Math.max(0, Math.min(...ys) - pad), Math.min(1, Math.max(...xs) + pad), Math.min(1, Math.max(...ys) + pad)],
        ref: `canvas ${w.name}: ${rs.map((r) => r.label).filter(Boolean)[0] || `${rs.length} run${rs.length === 1 ? "" : "s"}`}` });
    }
    return out;
  };
  const docCite = (m) => ({ ...(m.sheet_id ? { sheet_id: m.sheet_id } : {}), ...(m.bbox_norm ? { bbox_norm: m.bbox_norm } : {}), ...(m.highlights ? { highlights: m.highlights } : {}), text: String(m.text || "").slice(0, 300), ref: m.ref || "" });
  const groups = new Map();
  for (const n of need) for (const kind of n.kinds) {
    const res = byCond[n.condId]?.[kind];
    if (!res || res.source !== "decision") continue;
    const k = `${kind}|${(res.conflict || []).join("/")}|${res.genericOnly ? "g" : ""}|${hints[n.condId]?.family || ""}`;
    if (!groups.has(k)) groups.set(k, { kind, res, conds: [], carried: carriedFor(n.condId, kind, res) });
    groups.get(k).conds.push(n.condId);
  }
  for (const g of groups.values()) {
    const tags = g.conds.map((c) => cById.get(c)?.finish_tag || c);
    const copiesOf = (w, e) => w.faces.find((f) => f.id === e.face)?.copies || Math.max(1, Math.round(Number(cById.get(e.condId)?.multiplier) || 1));
    const lf = walls.reduce((n, w) => n + w.edges.filter((e) => g.conds.includes(e.condId) && e.kind === g.kind).reduce((m, e) => m + e.lengthFt * copiesOf(w, e), 0), 0);
    const fams = [g.carried, ...(g.res.conflict || []), "JOLLY", "RONDEC", "BULLNOSE"].filter((f, i, a) => a.indexOf(f) === i).slice(0, 4);
    const hint = hints[g.conds[0]];
    const options = fams.map((f, i) => ({
      key: "ABCD"[i], label: familyLabel(f),
      detail: f === hint?.family ? `the build-up already carries "${hint.item}"` : f === "JOLLY" ? "the standard edge trim (carried)" : f === "BULLNOSE" ? "finished-edge tile pieces instead of a metal profile (piece count follows the tile)" : "",
      citations: (g.res.citations || []).filter((m) => m.family === f).map(docCite),
    }));
    const why = g.res.conflict ? `The documents name ${g.res.conflict.map(familyLabel).join(" and ")} for the same edge.`
      : g.res.genericOnly ? "The documents call for a metal edge here but name no product."
        : "No spec section, legend or schedule row on this job names a profile for this edge.";
    decisions.push({
      id: `wall-trim:${g.kind}:${g.conds.join(",")}`, edge_kind: g.kind, conditions: g.conds, lf: r2(lf),
      body: {
        title: `Trim at the ${EDGE_KINDS[g.kind].plural} — ${tags.join(", ")}`,
        context: `${why} ${r2(lf)} LF of ${EDGE_KINDS[g.kind].label} on ${tags.join(", ")} (all copies). Carried: ${familyLabel(g.carried)}.`,
        options, citations: [...runCite(g.conds[0]), ...(g.res.citations || []).slice(0, 4).map(docCite)],
        recommended: "A", carried: "A", audience: "estimator", rank: 0, relates_to: { conditions: g.conds },
      },
    });
  }
  // the top of the tile: unknown → carried exposed
  const topByCond = new Map();
  for (const w of walls) for (const f of w.faces) if (f.topFrom === "unknown" && isTileCondition(f.cond)) {
    if (!topByCond.has(f.run.condId)) topByCond.set(f.run.condId, { lf: 0, h: new Set() });
    const t = topByCond.get(f.run.condId); t.lf += f.len * f.copies; t.h.add(r2(f.h));
  }
  // one question per set of heights (every 8' shower asks once, not once per unit type)
  const topGroups = new Map();
  for (const [condId, t] of topByCond) {
    const k = [...t.h].sort((a, b) => b - a).join(",");
    if (!topGroups.has(k)) topGroups.set(k, { conds: [], lf: 0, h: [...t.h].sort((a, b) => b - a) });
    const g = topGroups.get(k); g.conds.push(condId); g.lf += t.lf;
  }
  for (const [, g] of topGroups) {
    const tags = g.conds.map((c) => cById.get(c)?.finish_tag || c);
    decisions.push({
      id: `wall-top:${g.conds.join(",")}`, edge_kind: "top", conditions: g.conds, lf: r2(g.lf),
      body: {
        title: `Top of the wall tile at ${g.h.map((h) => `${h}'`).join(" / ")} (${tags.join(", ")}): an exposed edge or at the ceiling?`,
        context: `Neither the tags nor the run labels say "floor to ceiling", "full height" or "wainscot". Carried as an exposed edge, so ${r2(g.lf)} LF of top trim is counted (never short).`,
        options: [
          { key: "A", label: "Exposed top edge — trim it", detail: "wainscot / tile stops below the ceiling", citations: [] },
          { key: "B", label: "Tile meets the ceiling — no top trim", detail: "full height", citations: [] },
        ],
        citations: g.conds.slice(0, 3).flatMap((c) => runCite(c).slice(0, 1)), recommended: "A", carried: "A", audience: "estimator", rank: 0, relates_to: { conditions: g.conds },
      },
    });
  }

  // money at stake ≈ LF of trim the answer moves: rank 1 = most
  decisions.slice().sort((a, b) => b.lf - a.lf).forEach((d, i) => { d.body.rank = i + 1; });

  // ── quantities per family: LF, stick cut plan, junction pieces ──
  const fam = new Map();
  const famRow = (f) => {
    if (!fam.has(f)) fam.set(f, { family: f, label: familyLabel(f), lf: 0, pieces: [], edgesByKind: {}, conditions: new Set(), junctions: { in_turn: 0, out_turn: 0, inplane: 0, end: 0 }, sources: new Set(), carried: false });
    return fam.get(f);
  };
  for (const w of walls) {
    for (const e of w.edges) {
      if (!e.profile || e.profile === "SEALANT") continue;
      const f = w.faces.find((x) => x.id === e.face);
      const copies = f ? f.copies : Math.max(1, Math.round(Number(cById.get(e.condId)?.multiplier) || 1));
      const row = famRow(e.profile);
      row.lf += e.lengthFt * copies;
      row.edgesByKind[e.kind] = (row.edgesByKind[e.kind] || 0) + e.lengthFt * copies;
      for (let i = 0; i < copies; i++) row.pieces.push(e.lengthFt);
      row.conditions.add(cById.get(e.condId)?.finish_tag || e.condId);
      row.sources.add(e.profileSource);
      if (e.carried) row.carried = true;
    }
    w.junctions = junctionsOf(w, cById);
    for (const j of w.junctions) famRow(j.family).junctions[j.kind] += j.copies;
  }
  const profiles = [...fam.values()].map((row) => {
    const def = PROFILE_FAMILIES[row.family] || {};
    const sticks = familyBuysSticks(row.family) ? stickPlan(row.pieces, stickFt) : null;
    const pieceCounts = {};
    let mitered = 0;
    for (const [k, n] of Object.entries(row.junctions)) {
      if (!n) continue;
      if (def.pieces?.[k]) pieceCounts[def.pieces[k]] = (pieceCounts[def.pieces[k]] || 0) + n;
      else mitered += n;
    }
    return { family: row.family, label: row.label, lf: r2(row.lf), lfByKind: Object.fromEntries(Object.entries(row.edgesByKind).map(([k, v]) => [k, r2(v)])),
      pieces: row.pieces.length, sticks: sticks ? sticks.sticks : null, naiveSticks: sticks ? sticks.naiveSticks : null, dropLf: sticks ? r2(sticks.dropFt) : null,
      spliced: sticks ? sticks.spliced : 0, stickFt: sticks ? stickFt : null, junctions: row.junctions, pieceCounts, fieldJoints: mitered,
      conditions: [...row.conditions], sources: [...row.sources], carried: row.carried };
  }).sort((a, b) => b.lf - a.lf);

  const totals = { grossSf: 0, openingsSf: 0, nicheReturnSf: 0, benchSf: 0, curbSf: 0, ponySf: 0, tiledSf: 0, measuredSf: 0, bandLf: 0, trimLf: 0 };
  for (const w of walls) {
    for (const f of w.faces) {
      totals.grossSf += f.grossSf * f.copies; totals.openingsSf += f.openingsSf * f.copies; totals.nicheReturnSf += f.nicheReturnSf * f.copies;
      totals.benchSf += f.benchSf * f.copies; totals.tiledSf += f.tiledSf * f.copies;
    }
    for (const c of w.curbs) totals.curbSf += (c.sf || 0) * Math.max(1, Math.round(Number(cById.get(c.condId)?.multiplier) || 1));
    for (const p of w.ponies || []) totals.ponySf += p.sf.total * Math.max(1, Math.round(Number(cById.get(p.condId)?.multiplier) || 1));
    const copies0 = w.faces[0]?.copies || 1;
    totals.measuredSf += w.measuredSf * copies0;
    w.bandLf = r2(w.band.reduce((n, e) => n + e.lengthFt, 0));
    totals.bandLf += w.bandLf * copies0;
  }
  totals.tiledSf += totals.curbSf + totals.ponySf;
  totals.trimLf = profiles.filter((p) => familyBuysSticks(p.family) || p.family === "BULLNOSE").reduce((n, p) => n + p.lf, 0);
  for (const k of Object.keys(totals)) totals[k] = r2(totals[k]);
  return {
    schema: WALL_MODEL_SCHEMA, units: "ft", stickFt, walls, profiles, resolutions: byCond, decisions, totals,
    mentions: classified.map((m) => ({ family: m.family, variant: m.variant, targets: m.targets, generic: m.generic, tags: m.tags, source: m.source, ref: m.ref, sheet_id: m.sheet_id, text: String(m.text || "").slice(0, 240), specs: m.specs })),
    warnings: walls.flatMap((w) => w.warnings.map((x) => ({ ...x, wall: w.id }))),
  };
}

// ── the JSON contract (what the MCP tool returns and what an engine plugs into) ──────────────
// Snake-case, feet, no functions / cycles. A face's `strip` is exactly what a tile engine lays:
// the developed rectangle, its holes (openings; a niche back is re-tiled so it is a hole whose
// returns are ADDED faces), and the fold lines at its ends.
export function wallModelPayload(model) {
  const faceOut = (f) => ({
    id: f.id, index: f.index, condition_id: f.run.condId, finish_tag: f.cond?.finish_tag || "", shape_id: f.run.id,
    u0_ft: r2(f.u0), u1_ft: r2(f.u1), width_ft: r2(f.len), height_ft: r2(f.h), top: f.top, top_from: f.topFrom, bottom: f.bottom,
    plan: { a: { x: r2(f.a.x), y: r2(f.a.y) }, b: { x: r2(f.b.x), y: r2(f.b.y) } }, header: f.header || undefined,
    openings: (f.openings || []).map((o) => ({ id: o.id, kind: o.kind, u0_ft: r2(o.u0), u1_ft: r2(o.u1), sill_ft: r2(o.sill), head_ft: r2(o.head), ...(o.inferred ? { inferred: o.inferred } : {}) })),
    niches: (f.niches || []).map((n) => ({ id: n.id, u0_ft: r2(n.u0), u1_ft: r2(n.u1), sill_ft: r2(n.sill || 0), height_ft: r2(n.h || 0), depth_ft: r2(n.d || 0) })),
    benches: (f.benches || []).map((b) => ({ id: b.id, u0_ft: r2(b.u0), u1_ft: r2(b.u1), depth_ft: r2(b.d || 0), height_ft: r2(b.h || 0), ends: [b.endL, b.endR], ...(b.corner ? { shape: "corner" } : {}) })),
    base_aff_ft: r2(f.baseAff || 0), top_aff_ft: r2((f.baseAff || 0) + f.h),
    // the run's own tile-corner option (lib/tile/tileJob.js): "wrap" | "reset", only when set
    ...(f.run.wall?.tile_corners === "wrap" || f.run.wall?.tile_corners === "reset" ? { tile_corners: f.run.wall.tile_corners } : {}),
    copies: f.copies, gross_sf: r2(f.grossSf), openings_sf: r2(f.openingsSf), niche_return_sf: r2(f.nicheReturnSf), bench_sf: r2(f.benchSf), tiled_sf: r2(f.tiledSf),
    membrane: f.membrane,
    strip: { ring_ft: [[0, 0], [r2(f.len), 0], [r2(f.len), r2(f.h)], [0, r2(f.h)]],
      holes_ft: [...(f.openings || []).map((o) => [[r2(o.u0 - f.u0), r2(o.sill)], [r2(o.u1 - f.u0), r2(o.sill)], [r2(o.u1 - f.u0), r2(o.head)], [r2(o.u0 - f.u0), r2(o.head)]]),
        ...(f.niches || []).filter((n) => n.w > 0 && n.h > 0).map((n) => [[r2(n.u0 - f.u0), r2(n.sill)], [r2(n.u1 - f.u0), r2(n.sill)], [r2(n.u1 - f.u0), r2(n.sill + n.h)], [r2(n.u0 - f.u0), r2(n.sill + n.h)]])] },
  });
  return {
    schema: model.schema, units: "ft", stick_ft: r2(model.stickFt * 10000) / 10000,
    walls: model.walls.map((w) => ({
      id: w.id, name: w.name, sheet_id: w.sheet_id, label: w.label, closed: w.closed, length_ft: r2(w.lengthFt), height_ft: r2(w.heightFt),
      face_side: w.faceSide, face_side_from: w.faceFrom, run_ids: w.runIds, pending: w.pending || undefined,
      ends: w.closed ? null : w.ends, gap: w.gap,
      base_aff_ft: r2(w.baseAff || 0),
      stack: w.stack ? { id: w.stack.id, walls: w.stack.walls, overlap: w.stack.overlap, top_ft: w.stack.topFt,
        bands: w.stack.bands.map((b) => ({ wall_id: b.wallId, run_id: b.runId, condition_id: b.condId, finish_tag: b.tag, from_ft: b.fromFt, to_ft: b.toFt, sf: b.sf })) } : null,
      joints: w.joints.map((j) => ({ u_ft: r2(j.u), kind: j.kind, turn_deg: j.turnDeg, from: j.from, to: j.to })),
      faces: w.faces.map(faceOut),
      curbs: w.curbs.filter((c) => c.sf).map((c) => ({ id: c.id, condition_id: c.condId, length_ft: c.lengthFt, height_ft: c.heightFt, depth_ft: c.depthFt, free_ends: c.freeEnds, tiled_sf: c.sf })),
      ponies: (w.ponies || []).map((p) => ({ id: p.id, condition_id: p.condId, side: p.side || "front", length_ft: r2(p.lengthFt), height_ft: r2(p.heightFt), thickness_ft: r2(p.thicknessFt),
        dry_face: p.dryFace, cap: p.cap, ends: p.ends, tiled_sf: r2(p.sf.total), trim_lf: r2(p.trimLf) })),
      // the surround builder's record + the alcove in plan (feet) for a 3D view: the tub / pan
      // stands in the polygon the chain's vertices close (lib/surround.js surroundPayload)
      surround: w.surround ? surroundPayload(w) : null,
      edges: w.edges.map((e) => ({ id: e.id, face: e.face, condition_id: e.condId, kind: e.kind, trim: !!EDGE_KINDS[e.kind]?.trim, length_ft: r2(e.lengthFt),
        u0_ft: r2(e.u0), v0_ft: r2(e.v0), u1_ft: r2(e.u1), v1_ft: r2(e.v1), profile: e.profile || null, profile_source: e.profileSource || null,
        ...(e.carried ? { carried: true } : {}), ...(e.assumed ? { assumed: e.assumed } : {}) })),
      junctions: w.junctions, band_lf: w.bandLf, measured_sf: r2(w.measuredSf),
      tiled_sf: r2(w.faces.reduce((n, f) => n + f.tiledSf, 0)), warnings: w.warnings,
    })),
    profiles: model.profiles.map((p) => ({ family: p.family, label: p.label, lf: p.lf, lf_by_kind: p.lfByKind, pieces: p.pieces, sticks: p.sticks, naive_sticks: p.naiveSticks,
      drop_lf: p.dropLf, spliced: p.spliced, stick_ft: p.stickFt ? r2(p.stickFt * 10000) / 10000 : null, junctions: p.junctions, piece_counts: p.pieceCounts,
      field_joints: p.fieldJoints, conditions: p.conditions, sources: p.sources, carried: p.carried })),
    decisions: model.decisions, totals: model.totals, mentions: model.mentions, warnings: model.warnings,
  };
}

// The surround block of the JSON contract: what the builder recorded (kind, fixture, pan,
// datums) and the alcove's plan polygon in feet (the chain closed across its open side).
function surroundPayload(w) {
  const s = w.surround || {};
  const num = (v) => (Number.isFinite(Number(v)) ? r2(Number(v)) : null);
  return {
    kind: s.kind || null, base_aff_ft: num(s.base_aff_ft), top_aff_ft: num(s.top_aff_ft),
    fixture: s.fixture && typeof s.fixture === "object" ? { label: s.fixture.label || "", length_ft: num(s.fixture.length_ft), depth_ft: num(s.fixture.depth_ft),
      height_ft: num(s.fixture.height_ft), source: s.fixture.source || "" } : null,
    pan: s.pan && typeof s.pan === "object" ? { kind: s.pan.kind || null, height_ft: num(s.pan.height_ft) } : null,
    drain: s.drain || null,
    alcove_ring_ft: w.closed ? null : (w.planPts || []).map((p) => [r2(p.x), r2(p.y)]),
  };
}

// The panel's inverse: a position on a FACE (feet from the face's start, a feature `width` wide)
// → the run that owns the face and the run-local u the feature is stored at (shape.wall).
export function faceToRunU(face, dFt, widthFt = 0) {
  const s0 = face.segs[0];
  const forward = s0.runU1 >= s0.runU0;
  const u = forward ? s0.runU0 + dFt : s0.runU0 - dFt - widthFt;
  return { shapeId: face.run.id, u_ft: Math.round(Math.max(0, u) * 1000) / 1000 };
}

// Sheets where a FLOOR membrane already bands the floor/wall line (lib/membranes.js D4-A: the
// floor owns the plane change, so the wall's foot is not banded twice).
export function floorBandSheetsOf(shapes, conditions) {
  const cById = new Map((conditions || []).map((c) => [c.id, c]));
  const out = new Set();
  for (const s of shapes || []) {
    const c = cById.get(s.condition_id);
    if ((s.measure_role || "floor_area") !== "floor_area" || !c || WALL_CLASSES.has(c.labor_class || "")) continue;
    if (membraneRows(c).some((r) => r.roll_profile?.band_at_walls)) out.add(s.sheet_id);
  }
  return out;
}
// The whole model straight off a canvas document — what the MCP tool and the replay script call.
export function wallModelFromDoc({ shapes, conditions, sheetGeo, mentions = [] }) {
  return buildWallModel({
    runs: wallRunsFromShapes(shapes, conditions, sheetGeo), conditions,
    floorRingsBySheet: floorRingsFromShapes(shapes, conditions, sheetGeo), mentions,
    floorBandSheets: floorBandSheetsOf(shapes, conditions),
  });
}
