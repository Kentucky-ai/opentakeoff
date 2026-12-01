#!/usr/bin/env node
// score_drive.mjs — the accuracy ruler for agent takeoff drives.
//
// Compares an agent's proposed shapes against a human ground-truth takeoff and
// prints a scorecard: room-level recall (found / missed / merged / extra),
// per-room area error, and per-condition quantity APE with a pass/fail line.
// "95% accurate" becomes a number you can measure per drive instead of a vibe.
//
// Two protocols, one flag apart:
//   Blind drive  — agent drew under its own TEST condition, truth lives in the
//                  real condition:   score_drive.mjs <pid> --truth CPT-01 --agent TEST-CPT-01
//   In-place     — agent proposed into the SAME condition (pencil); agent shapes
//                  are origin.actor === "agent:mcp", truth is everything else:
//                                    score_drive.mjs <pid> --truth CPT-01
//   Review grade — after the estimator reviews on canvas, grade each agent shape
//                  against its own frozen proposal (accepted unchanged / moved by
//                  how much / reassigned / still pending):
//                                    score_drive.mjs <pid> --review CPT-01
//                  (Rejections are deletions — they vanish from the annotation
//                  doc and land as capture tombstones, so run --review BEFORE
//                  deleting rejects, or read the rejection count from capture.)
//
// Matching (adapted from the corpusScore methodology in
// docs/ROOM_DETECTION_EVAL_RESEARCH.md, with one estimator-native change):
// each truth ring's pole of inaccessibility is tested against agent rings —
// an agent ring holding exactly one pole is a CLEAN find, >=2 poles is a MERGE
// (never credits a find). An unassigned agent ring whose own pole sits inside
// exactly one truth ring is a PARTIAL (a legitimate rectangle-decomposition of
// an L-room); area comparison per truth room uses the SUM of its clean+partial
// agent rings so decomposition scores fairly. Merges and true extras never
// earn credit. Poles, not centroids — a centroid lands outside concave rooms.
//
// Quantities reuse the canvas ruler exactly: ringArea (shoelace) on
// verts_norm x page_pt, feet via ft/pt = 2 * units_per_px (see trace.js
// ringQuantities). Never introduce a second ruler.
//
// Read-only: this script never writes anything to the backend.
//
// Env: SPLINE_URL (default http://localhost:8000), SPLINE_AGENT_TOKEN.
// Options: --truth <tag|id[,..]> (required)  --agent <tag|id[,..]>
//          --truth-ink (truth = reviewed shapes only)  --tol <pct, default 5>
//          --json
import { ringArea } from "../../frontend/src/lib/oneclick.js";
import { flattenCurve } from "../../frontend/src/lib/curve.js";

const BASE = (process.env.SPLINE_URL || "http://localhost:8000").replace(/\/+$/, "");
const TOKEN = (process.env.SPLINE_AGENT_TOKEN || "").trim();

// ── args ─────────────────────────────────────────────────────────────────────
const argv = process.argv.slice(2);
const pid = argv[0] && !argv[0].startsWith("--") ? argv[0] : null;
const opt = { truth: [], agent: [], review: [], tol: 5, json: false, truthInk: false };
for (let i = 1; i < argv.length; i++) {
  const a = argv[i];
  if (a === "--truth") opt.truth.push(...argv[++i].split(","));
  else if (a === "--agent") opt.agent.push(...argv[++i].split(","));
  else if (a === "--review") opt.review.push(...argv[++i].split(","));
  else if (a === "--tol") opt.tol = Number(argv[++i]);
  else if (a === "--truth-ink") opt.truthInk = true;
  else if (a === "--json") opt.json = true;
  else { console.error(`unknown arg ${a}`); process.exit(2); }
}
if (!pid || (!opt.truth.length && !opt.review.length)) {
  console.error("usage: score_drive.mjs <project_id> (--truth <tag|cond_id> [--agent <tag|cond_id>] [--truth-ink] | --review <tag|cond_id>) [--tol 5] [--json]");
  process.exit(2);
}

// ── backend (same auth seam as server.js, read-only) ────────────────────────
async function api(path) {
  const res = await fetch(BASE + path, {
    headers: { "X-Spline-Agent-Token": TOKEN }, signal: AbortSignal.timeout(30_000),
  });
  if (!res.ok) throw new Error(`${res.status} GET ${path}: ${(await res.text()).slice(0, 300)}`);
  return res.json();
}
async function probePagePt(sheetId) {
  const q = new URLSearchParams({ sheet: sheetId, px: "200" });
  const res = await fetch(`${BASE}/api/projects/${encodeURIComponent(pid)}/canvas/sheet-image?${q}`, {
    headers: { "X-Spline-Agent-Token": TOKEN }, signal: AbortSignal.timeout(90_000),
  });
  if (!res.ok) throw new Error(`${res.status} probing sheet ${sheetId}`);
  await res.arrayBuffer();
  const pt = (res.headers.get("x-sheet-page-pt") || "").split(",").map(Number);
  if (pt.length !== 2 || !pt.every(Number.isFinite)) throw new Error(`no page_pt header for sheet ${sheetId}`);
  return pt;
}

// ── geometry ────────────────────────────────────────────────────────────────
const pip = (p, ring) => {           // ray-cast point-in-polygon
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i], [xj, yj] = ring[j];
    if (yi > p[1] !== yj > p[1] && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
};
const distToSeg = (p, a, b) => {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const t = dx || dy ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy))) : 0;
  return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
};
const edgeDist = (p, ring) => {
  let d = Infinity;
  for (let i = 0; i < ring.length; i++) d = Math.min(d, distToSeg(p, ring[i], ring[(i + 1) % ring.length]));
  return d;
};
// Pole of inaccessibility: coarse grid over the bbox keeping interior points by
// max edge distance, one refinement pass around the winner. Always strictly
// inside; robust where a centroid is not (L-shaped bedrooms).
function pole(ring) {
  const xs = ring.map((v) => v[0]), ys = ring.map((v) => v[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  let best = null, bestD = -1;
  const scan = (ax, ay, bx, by, n) => {
    const sx = (bx - ax) / n, sy = (by - ay) / n;
    for (let i = 0; i <= n; i++) for (let j = 0; j <= n; j++) {
      const p = [ax + i * sx, ay + j * sy];
      if (!pip(p, ring)) continue;
      const d = edgeDist(p, ring);
      if (d > bestD) { bestD = d; best = p; }
    }
  };
  scan(x0, y0, x1, y1, 32);
  if (best) {
    const rx = (x1 - x0) / 32, ry = (y1 - y0) / 32;
    scan(best[0] - rx, best[1] - ry, best[0] + rx, best[1] + ry, 8);
  }
  return best;   // null = degenerate ring
}
const polylineLen = (pts) => {
  let l = 0;
  for (let i = 1; i < pts.length; i++) l += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
  return l;
};

// ── load + partition ────────────────────────────────────────────────────────
const ann = await api(`/api/projects/${encodeURIComponent(pid)}/canvas/annotations`);
const conds = ann.conditions || [];
const findCond = (key) => conds.filter((c) =>
  c.id === key || String(c.tag || c.finish_tag || c.name || "").toLowerCase() === key.toLowerCase());
const resolve = (keys, label) => {
  const out = keys.flatMap(findCond);
  if (!out.length) {
    console.error(`no ${label} condition matched ${keys.join(",")} — tags present: ${conds.map((c) => c.tag || c.finish_tag || c.id).join(", ")}`);
    process.exit(2);
  }
  return out;
};
const isAgentShape = (s) => s.origin?.actor === "agent:mcp";
const shapes = ann.shapes || [];

// ── per-sheet frames (probe once per sheet; ft via 2 * units_per_px) ─────────
const sheetMeta = new Map((ann.sheets || []).map((s) => [s.sheet_id, s]));
const frames = new Map();   // sheet_id -> {pagePt, ftPerPt|null}
async function buildFrames(list) {
  for (const sid of new Set(list.map((s) => s.sheet_id))) {
    if (frames.has(sid)) continue;
    const pagePt = await probePagePt(sid);
    const upp = sheetMeta.get(sid)?.units_per_px;
    frames.set(sid, { pagePt, ftPerPt: upp ? 2 * upp : null });
  }
}
const role = (s) => s.measure_role || "floor_area";
const vertsToPt = (sid, verts, curvedLinear) => {
  const { pagePt: [W, H] } = frames.get(sid);
  const pts = (verts || []).map(([x, y]) => [x * W, y * H]);
  return curvedLinear ? flattenCurve(pts) : pts;
};
const scaleFt = (sid, pts) => {
  const f = frames.get(sid).ftPerPt;
  return f ? pts.map(([x, y]) => [x * f, y * f]) : pts;
};
const toPt = (s) => vertsToPt(s.sheet_id, s.verts_norm, s.curved && role(s) === "linear");
const areaOfVerts = (sid, verts) =>
  (verts || []).length >= 3 ? ringArea(scaleFt(sid, vertsToPt(sid, verts, false))) : 0;
const areaOf = (s) => areaOfVerts(s.sheet_id, s.verts_norm);   // SF when calibrated, pt² otherwise (same ruler both sides)
const lenOfVerts = (sid, verts, curved) => polylineLen(scaleFt(sid, vertsToPt(sid, verts, curved)));
const lenOf = (s) => lenOfVerts(s.sheet_id, s.verts_norm, !!s.curved);
// one geometry quantity per role, for proposal-vs-final deltas
const qtyOf = (sid, r, verts, curved) =>
  r === "floor_area" || r === "deduct" ? areaOfVerts(sid, verts)
    : r === "linear" ? lenOfVerts(sid, verts, curved) : null;

// ── review mode: grade agent shapes against their own frozen proposals ───────
if (opt.review.length) {
  const revConds = resolve(opt.review, "review");
  const revIds = new Set(revConds.map((c) => c.id));
  const mine = shapes.filter((s) => isAgentShape(s)
    && (revIds.has(s.condition_id) || revIds.has(s.origin?.proposed_condition_id)));
  if (!mine.length) { console.error("no agent:mcp shapes in that condition"); process.exit(2); }
  await buildFrames(mine);
  const pending = mine.filter((s) => s.origin?.reviewed === false);
  const accepted = mine.filter((s) => s.origin?.reviewed === true);
  const graded = accepted.map((s) => {
    const o = s.origin || {};
    const reassigned = !!(o.proposed_condition_id && o.proposed_condition_id !== s.condition_id);
    const movedGeom = Array.isArray(o.proposed_verts_norm)
      && JSON.stringify(o.proposed_verts_norm) !== JSON.stringify(s.verts_norm);
    let deltaPct = null;
    if (movedGeom) {
      const was = qtyOf(s.sheet_id, role(s), o.proposed_verts_norm, !!s.curved);
      const now = qtyOf(s.sheet_id, role(s), s.verts_norm, !!s.curved);
      if (was && was > 0 && now !== null) deltaPct = ((now - was) / was) * 100;
    }
    return { s, reassigned, movedGeom, deltaPct };
  });
  const cleanN = graded.filter((g) => !g.movedGeom && !g.reassigned).length;
  const movedG = graded.filter((g) => g.movedGeom);
  const withinTol = graded.filter((g) => !g.reassigned
    && (!g.movedGeom || (g.deltaPct !== null && Math.abs(g.deltaPct) <= opt.tol)));
  const deltas = movedG.map((g) => Math.abs(g.deltaPct)).filter((d) => Number.isFinite(d)).sort((a, b) => a - b);
  const acc = accepted.length ? +(withinTol.length / accepted.length * 100).toFixed(1) : null;
  const out = {
    project: pid, conditions: revConds.map((c) => c.tag || c.id),
    agent_shapes: mine.length, pending: pending.length, accepted: accepted.length,
    accepted_unchanged: cleanN, accepted_moved: movedG.length,
    reassigned: graded.filter((g) => g.reassigned).length,
    moved_abs_qty_pct: deltas.length
      ? { median: +deltas[Math.floor(deltas.length / 2)].toFixed(1), worst: +deltas[deltas.length - 1].toFixed(1) } : null,
    acceptance_accuracy_pct: acc, tolerance_pct: opt.tol,
    note: "rejected proposals are deletions — invisible here; count them from capture ai_proposal tombstones",
    verdict: acc === null ? "PENDING" : acc >= 95 ? "PASS" : "FAIL",
  };
  if (opt.json) { console.log(JSON.stringify(out, null, 2)); process.exit(out.verdict === "PASS" ? 0 : 1); }
  console.log(`Review grade — ${pid} ${out.conditions.join("+")}`);
  console.log(`agent shapes ${out.agent_shapes} | pending ${out.pending} | accepted ${out.accepted} (unchanged ${out.accepted_unchanged}, moved ${out.accepted_moved}, reassigned ${out.reassigned})`);
  if (out.moved_abs_qty_pct) console.log(`moved-quantity delta  median ${out.moved_abs_qty_pct.median}% | worst ${out.moved_abs_qty_pct.worst}%`);
  console.log(acc === null
    ? "VERDICT: PENDING — nothing reviewed yet; accept/correct on canvas, then rerun"
    : `acceptance accuracy ${acc}% (accepted within ±${opt.tol}% of proposal) — VERDICT: ${out.verdict} (target ≥95%)`);
  console.log(`note: ${out.note}`);
  process.exit(out.verdict === "PASS" ? 0 : 1);
}

const truthConds = resolve(opt.truth, "truth");
const agentConds = opt.agent.length ? resolve(opt.agent, "agent") : truthConds;
const truthIds = new Set(truthConds.map((c) => c.id));
const agentIds = new Set(agentConds.map((c) => c.id));
let truthShapes, agentShapes;
if (opt.agent.length) {
  truthShapes = shapes.filter((s) => truthIds.has(s.condition_id));
  agentShapes = shapes.filter((s) => agentIds.has(s.condition_id));
} else {   // in-place: split one condition by actor
  const pool = shapes.filter((s) => truthIds.has(s.condition_id));
  agentShapes = pool.filter(isAgentShape);
  truthShapes = pool.filter((s) => !isAgentShape(s));
}
if (opt.truthInk) truthShapes = truthShapes.filter((s) => s.origin?.reviewed !== false);
if (!truthShapes.length || !agentShapes.length) {
  console.error(`nothing to score — truth shapes: ${truthShapes.length}, agent shapes: ${agentShapes.length}`);
  if (!truthShapes.length && agentShapes.length)
    console.error("hint: everything in that condition is agent pencil — use --review to grade it against its frozen proposals, or --agent TEST-<tag> to compare cross-condition against a human takeoff");
  process.exit(2);
}

await buildFrames([...truthShapes, ...agentShapes]);
const calibrated = [...frames.values()].every((fr) => fr.ftPerPt);
const U = calibrated ? "SF" : "pt²", UL = calibrated ? "LF" : "pt";

// ── room matching (floor_area only, per sheet) ──────────────────────────────
const tRooms = truthShapes.filter((s) => role(s) === "floor_area" && (s.verts_norm || []).length >= 3)
  .map((s, i) => ({ i, s, ring: toPt(s), pole: pole(toPt(s)), area: areaOf(s), assigned: [] }));
const aRooms = agentShapes.filter((s) => role(s) === "floor_area" && (s.verts_norm || []).length >= 3)
  .map((s, i) => ({ i, s, ring: toPt(s), area: areaOf(s), match: null }));

const merges = [], extras = [];
for (const a of aRooms) {
  const holds = tRooms.filter((t) => t.s.sheet_id === a.s.sheet_id && t.pole && pip(t.pole, a.ring));
  if (holds.length === 1) { a.match = "clean"; holds[0].assigned.push(a); }
  else if (holds.length >= 2) { a.match = "merge"; merges.push({ a, swallowed: holds }); }
}
for (const a of aRooms.filter((x) => !x.match)) {   // partial: decomposed-rectangle credit
  const p = pole(a.ring);
  const within = p ? tRooms.filter((t) => t.s.sheet_id === a.s.sheet_id && pip(p, t.ring)) : [];
  if (within.length === 1) { a.match = "partial"; within[0].assigned.push(a); }
  else { a.match = "extra"; extras.push(a); }
}
const found = tRooms.filter((t) => t.assigned.length);
const missed = tRooms.filter((t) => !t.assigned.length);
const areaErrs = found.filter((t) => t.area > 0)
  .map((t) => ({ t, pct: ((t.assigned.reduce((s, a) => s + a.area, 0) - t.area) / t.area) * 100 }));
const absSorted = areaErrs.map((e) => Math.abs(e.pct)).sort((x, y) => x - y);
const median = absSorted.length ? absSorted[Math.floor(absSorted.length / 2)] : null;
const mean = absSorted.length ? absSorted.reduce((a, b) => a + b, 0) / absSorted.length : null;
const worst = areaErrs.length ? areaErrs.reduce((w, e) => (Math.abs(e.pct) > Math.abs(w.pct) ? e : w)) : null;

// ── quantity rollups per role ───────────────────────────────────────────────
const net = (set) => {
  const q = { area: 0, linear: 0, count: 0, surface: 0 };
  for (const s of set) {
    const r = role(s);
    if (r === "floor_area") q.area += areaOf(s);
    else if (r === "deduct") q.area -= areaOf(s);
    else if (r === "linear") q.linear += lenOf(s);
    else if (r === "count") q.count += 1;
    else if (r === "surface_area") q.surface += 1;   // counted, not scored (canvas owns the SF math)
  }
  return q;
};
const T = net(truthShapes), A = net(agentShapes);
const ape = (t, a) => (t > 0 ? Math.abs(a - t) / t * 100 : null);
const rows = [
  { name: `net area (${U})`, t: T.area, a: A.area, ape: ape(T.area, A.area) },
  { name: `linear (${UL})`, t: T.linear, a: A.linear, ape: ape(T.linear, A.linear) },
  { name: "count (ea)", t: T.count, a: A.count, ape: ape(T.count, A.count) },
].filter((r) => r.t > 0 || r.a > 0);
const scoredRows = rows.filter((r) => r.ape !== null);
const pass = scoredRows.length > 0 && scoredRows.every((r) => r.ape <= opt.tol) && merges.length === 0;

// ── report ──────────────────────────────────────────────────────────────────
const lbl = (x) => x.s.label || x.s.id;
const result = {
  project: pid,
  truth: { conditions: truthConds.map((c) => c.tag || c.id), shapes: truthShapes.length },
  agent: { conditions: opt.agent.length ? agentConds.map((c) => c.tag || c.id) : ["actor agent:mcp (in-place)"], shapes: agentShapes.length },
  calibrated,
  rooms: {
    truth: tRooms.length, found: found.length, missed: missed.map(lbl),
    merges: merges.map((m) => ({ agent: lbl(m.a), swallowed: m.swallowed.map(lbl) })),
    extras: extras.map(lbl),
    recall: tRooms.length ? +(found.length / tRooms.length * 100).toFixed(1) : null,
  },
  room_area_abs_pct: areaErrs.length ? {
    median: +median.toFixed(1), mean: +mean.toFixed(1),
    worst: { pct: +worst.pct.toFixed(1), room: lbl(worst.t) },
  } : null,
  quantities: rows.map((r) => ({ ...r, t: +r.t.toFixed(1), a: +r.a.toFixed(1), ape: r.ape === null ? null : +r.ape.toFixed(1) })),
  surface_area_shapes: T.surface || A.surface ? { truth: T.surface, agent: A.surface, note: "not scored — canvas owns surface SF math" } : undefined,
  tolerance_pct: opt.tol,
  verdict: pass ? "PASS" : "FAIL",
};
if (opt.json) { console.log(JSON.stringify(result, null, 2)); process.exit(pass ? 0 : 1); }

const L = [];
L.push(`OpenTakeoff drive scorecard — ${pid}${calibrated ? "" : "  (UNCALIBRATED sheets: relative units, % still valid)"}`);
L.push(`truth ${result.truth.conditions.join("+")} (${truthShapes.length} shapes)  vs  agent ${result.agent.conditions.join("+")} (${agentShapes.length} shapes)`);
L.push(`ROOMS  truth ${tRooms.length} | found ${found.length} (recall ${result.rooms.recall ?? "—"}%) | missed ${missed.length}${missed.length ? ` [${result.rooms.missed.join(", ")}]` : ""} | merges ${merges.length} | extras ${extras.length}${extras.length ? ` [${result.rooms.extras.join(", ")}]` : ""}`);
for (const m of result.rooms.merges) L.push(`  MERGE ${m.agent} swallowed [${m.swallowed.join(", ")}] — flood/trace escaped an opening`);
if (result.room_area_abs_pct) L.push(`AREA/room  median ${result.room_area_abs_pct.median}% | mean ${result.room_area_abs_pct.mean}% | worst ${result.room_area_abs_pct.worst.pct}% (${result.room_area_abs_pct.worst.room})`);
for (const r of result.quantities) L.push(`QTY ${r.name}  truth ${r.t} | agent ${r.a} | APE ${r.ape ?? "—"}%${r.ape !== null ? (r.ape <= opt.tol ? "  PASS" : "  FAIL") : ""}`);
if (result.surface_area_shapes) L.push(`surface_area shapes present (truth ${T.surface} / agent ${A.surface}) — not scored`);
L.push(`VERDICT: ${result.verdict}  (tol ±${opt.tol}%, merges must be 0)`);
console.log(L.join("\n"));
process.exit(pass ? 0 : 1);
