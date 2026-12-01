#!/usr/bin/env node
// trace_baseline.mjs — blind re-trace of every committed room, scored.
//
// The Phase-0 ruler for the perception program: for each committed floor_area
// shape (human ink, or agent ink the estimator certified), seed the PRODUCTION
// vector tracer at the room's pole of inaccessibility and score the ring it
// returns against the committed polygon. This measures the flood pipeline as
// deployed — window ladder, layer-aware mask, door chords, snapping — on real
// sheets, which the synthetic eval_rooms corpus deliberately does not.
//
// Matching follows score_drive.mjs: a traced ring holding exactly the truth
// pole is a find; holding >=2 truth poles is a MERGE and a miss for all of
// them (under-segmentation is never a find). bbox IoU rides along as the
// conservative geometry number (same stance as eval_rooms polyIoU on real
// corpora). Never introduce a second area ruler: SF via 2 * units_per_px.
//
// Read-only against the backend. Point it at a SCRATCH COPY of a workspace
// backup, never the live workspace (CLAUDE.md: drive real projects on a COPY):
//   SPLINE_WORKSPACE=<scratch> ./.venv/bin/uvicorn main:app --port 8077
//   node mcp/scripts/trace_baseline.mjs --workspace <scratch> \
//     [--projects id1,id2] [--out <dir>] [--limit N]
//
// Outputs (to --out, default ./trace-baseline-out):
//   corpus.jsonl   one row per truth room: {project, sheet_id, shape_id,
//                  seed_norm, verts_norm, area_sf, calibrated} — the frozen
//                  ground-truth manifest (eval_rooms CORPUS FORMAT's fields,
//                  normalized coords instead of raster px).
//   results.jsonl  one row per room: trace status + verdict + IoU + area delta
//   summary.json / summary.md   aggregates per project and overall
// Env: SPLINE_URL (default http://localhost:8077), SPLINE_AGENT_TOKEN.
import { readdirSync, existsSync, mkdirSync, writeFileSync, appendFileSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { ringArea } from "../../frontend/src/lib/oneclick.js";

const BASE = (process.env.SPLINE_URL || "http://localhost:8077").replace(/\/+$/, "");
const TOKEN = (process.env.SPLINE_AGENT_TOKEN || "").trim();

const argv = process.argv.slice(2);
const opt = { workspace: null, projects: [], out: "trace-baseline-out", limit: 0, sample: 0, engine: "flood" };
for (let i = 0; i < argv.length; i++) {
  const a = argv[i];
  if (a === "--workspace") opt.workspace = argv[++i];
  else if (a === "--projects") opt.projects.push(...argv[++i].split(","));
  else if (a === "--out") opt.out = argv[++i];
  else if (a === "--limit") opt.limit = Number(argv[++i]);
  else if (a === "--sample") opt.sample = Number(argv[++i]);
  else if (a === "--engine") opt.engine = argv[++i];
  else { console.error(`unknown arg ${a}`); process.exit(2); }
}
if (!opt.workspace) { console.error("--workspace <scratch dir> required"); process.exit(2); }

// ── backend seam (same auth as score_drive, read-only) ──────────────────────
async function api(path, body, tries = 3) {
  for (let t = 1; ; t++) {
    try {
      const res = await fetch(BASE + path, {
        method: body ? "POST" : "GET",
        headers: { "X-Spline-Agent-Token": TOKEN, ...(body ? { "content-type": "application/json" } : {}) },
        body: body ? JSON.stringify(body) : undefined,
        signal: AbortSignal.timeout(180_000),
      });
      if (!res.ok) throw new Error(`${res.status} ${path}: ${(await res.text()).slice(0, 200)}`);
      return res.json();
    } catch (e) {
      // heavy CPU between fetches makes uvicorn drop the idle keep-alive socket
      const transient = /ECONNRESET|ECONNREFUSED|fetch failed|aborted/i.test(String(e?.cause || e));
      if (!transient || t >= tries) throw e;
      await new Promise((r) => setTimeout(r, 1500 * t));
    }
  }
}
async function probePagePt(pid, sheetId) {
  const q = new URLSearchParams({ sheet: sheetId, px: "200" });
  const res = await fetch(`${BASE}/api/projects/${encodeURIComponent(pid)}/canvas/sheet-image?${q}`, {
    headers: { "X-Spline-Agent-Token": TOKEN }, signal: AbortSignal.timeout(90_000),
  });
  if (!res.ok) throw new Error(`${res.status} probing sheet ${sheetId}`);
  await res.arrayBuffer();
  const pt = (res.headers.get("x-sheet-page-pt") || "").split(",").map(Number);
  if (pt.length !== 2 || !pt.every(Number.isFinite)) throw new Error(`no page_pt header for ${sheetId}`);
  return pt;
}

// ── geometry (pole/pip verbatim from score_drive.mjs — one methodology) ─────
const pip = (p, ring) => {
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
  return best;
}
const bboxIoU = (a, b) => {
  const bb = (p) => [Math.min(...p.map((q) => q[0])), Math.min(...p.map((q) => q[1])),
                     Math.max(...p.map((q) => q[0])), Math.max(...p.map((q) => q[1]))];
  const [ax0, ay0, ax1, ay1] = bb(a), [bx0, by0, bx1, by1] = bb(b);
  const ix = Math.max(0, Math.min(ax1, bx1) - Math.max(ax0, bx0));
  const iy = Math.max(0, Math.min(ay1, by1) - Math.max(ay0, by0));
  const inter = ix * iy;
  const union = (ax1 - ax0) * (ay1 - ay0) + (bx1 - bx0) * (by1 - by0) - inter;
  return union > 0 ? inter / union : 0;
};

// ── truth selection ─────────────────────────────────────────────────────────
// Committed ground truth = human ink, plus agent ink the estimator certified.
// Pending pencil (agent, reviewed:false) is a proposal, not truth.
const isTruth = (s) => !(s.origin?.actor === "agent:mcp" && s.origin?.reviewed === false);

function listProjects(ws) {
  const root = join(ws, "projects");
  return readdirSync(root, { withFileTypes: true })
    .filter((d) => d.isDirectory())
    .map((d) => d.name)
    .filter((id) => existsSync(join(root, id, "takeoff_canvas", "annotations.json"))
                 && existsSync(join(root, id, "source")));
}

// ── drive ───────────────────────────────────────────────────────────────────
mkdirSync(opt.out, { recursive: true });
const corpusPath = join(opt.out, "corpus.jsonl");
const resultsPath = join(opt.out, "results.jsonl");
writeFileSync(corpusPath, ""); writeFileSync(resultsPath, "");

const projects = opt.projects.length ? opt.projects : listProjects(opt.workspace);
const summary = { workspace: opt.workspace, base: BASE, projects: {}, overall: null };
const tally = () => ({ rooms: 0, found: 0, merged: 0, statusMiss: {}, geomMiss: 0, ious: [], areaErrs: [] });
const overall = tally();

for (const pid of projects) {
  let ann;
  try { ann = await api(`/api/projects/${encodeURIComponent(pid)}/canvas/annotations`); }
  catch (e) { console.error(`SKIP ${pid}: ${String(e).slice(0, 120)}`); continue; }
  const sheetMeta = new Map((ann.sheets || []).map((s) => [s.sheet_id, s]));
  const rooms = (ann.shapes || []).filter((s) =>
    (s.measure_role || "floor_area") === "floor_area" && (s.verts_norm || []).length >= 3 && isTruth(s));
  if (!rooms.length) continue;
  // --sample N: trace a deterministic every-kth spread per project (sorted by
  // sheet+id so the sample stratifies across sheets and reruns pick the same
  // rooms). ALL truth rooms still land in corpus.jsonl and still vote in the
  // merge check — sampling bounds the traces, never the ground truth.
  let traceIds = null;
  if (opt.sample && rooms.length > opt.sample) {
    const sorted = [...rooms].sort((a, b) => (a.sheet_id + a.id).localeCompare(b.sheet_id + b.id));
    const step = sorted.length / opt.sample;
    traceIds = new Set(Array.from({ length: opt.sample }, (_, k) => sorted[Math.floor(k * step)].id));
  }
  const t = tally();
  const frames = new Map();
  // truth poles per sheet, in page-pt space, for merge detection
  const bySheet = new Map();
  for (const s of rooms) {
    if (!bySheet.has(s.sheet_id)) bySheet.set(s.sheet_id, []);
    bySheet.get(s.sheet_id).push(s);
  }
  for (const [sid, list] of bySheet) {
    let pagePt;
    try { pagePt = await probePagePt(pid, sid); }
    catch (e) { console.error(`  SKIP sheet ${sid}: ${String(e).slice(0, 100)}`); continue; }
    frames.set(sid, pagePt);
    const [W, H] = pagePt;
    const upp = +(sheetMeta.get(sid)?.units_per_px || 0);
    const entries = list.map((s) => {
      const ringPt = s.verts_norm.map(([x, y]) => [x * W, y * H]);
      const p = pole(ringPt);
      return { s, ringPt, polePt: p, seedNorm: p ? [p[0] / W, p[1] / H] : null };
    });
    for (const e of entries) {
      if (!e.polePt) continue;   // degenerate ring — not a scoreable room
      const areaSf = upp ? ringArea(e.ringPt.map(([x, y]) => [x * 2 * upp, y * 2 * upp])) : null;
      const row = { project: pid, sheet_id: sid, shape_id: e.s.id, condition_id: e.s.condition_id,
                    seed_norm: e.seedNorm.map((v) => +v.toFixed(6)), verts_norm: e.s.verts_norm,
                    area_sf: areaSf === null ? null : +areaSf.toFixed(1), calibrated: !!upp };
      appendFileSync(corpusPath, JSON.stringify(row) + "\n");
      if (traceIds && !traceIds.has(e.s.id)) continue;
      t.rooms++; overall.rooms++;
      let res;
      try {
        res = await api(`/api/projects/${encodeURIComponent(pid)}/canvas/agent-trace-room`,
                        { sheet_id: sid, seed_norm: e.seedNorm, engine: opt.engine });
      } catch (err) {
        res = { status: "endpoint_error", error: String(err).slice(0, 200) };
      }
      const out = { project: pid, sheet_id: sid, shape_id: e.s.id, status: res.status,
                    engine: opt.engine, layered: !!res.layered, hatch_filtered: !!res.hatch_filtered,
                    door_chords: res.door_chords || 0,
                    ...(res.sam_iou !== undefined ? { sam_iou: res.sam_iou, snapped: !!res.snapped } : {}) };
      if (res.status === "ok" && (res.verts_norm || []).length >= 3) {
        out.verts_norm = res.verts_norm;   // post-hoc re-scoring + contact sheets
        const traced = res.verts_norm.map(([x, y]) => [x * W, y * H]);
        // merge check: the traced ring must hold THIS room's pole and no other's
        const polesHeld = entries.filter((o) => o.polePt && pip(o.polePt, traced));
        const holdsSelf = polesHeld.some((o) => o.s.id === e.s.id);
        out.iou = +bboxIoU(traced, e.ringPt).toFixed(4);
        const tracedArea = ringArea(traced), truthArea = ringArea(e.ringPt);
        out.area_pct = truthArea > 0 ? +(((tracedArea - truthArea) / truthArea) * 100).toFixed(1) : null;
        if (!holdsSelf) { out.verdict = "geomMiss"; t.geomMiss++; overall.geomMiss++; }
        else if (polesHeld.length >= 2) {
          out.verdict = "merge"; out.merged = polesHeld.filter((o) => o.s.id !== e.s.id).map((o) => o.s.id);
          t.merged++; overall.merged++;
        } else {
          out.verdict = "found"; t.found++; overall.found++;
          t.ious.push(out.iou); overall.ious.push(out.iou);
          if (out.area_pct !== null) { t.areaErrs.push(Math.abs(out.area_pct)); overall.areaErrs.push(Math.abs(out.area_pct)); }
        }
      } else {
        out.verdict = "statusMiss";
        t.statusMiss[res.status] = (t.statusMiss[res.status] || 0) + 1;
        overall.statusMiss[res.status] = (overall.statusMiss[res.status] || 0) + 1;
      }
      appendFileSync(resultsPath, JSON.stringify(out) + "\n");
      if (opt.limit && overall.rooms >= opt.limit) break;
    }
    if (opt.limit && overall.rooms >= opt.limit) break;
  }
  const agg = (x) => finish(x);
  summary.projects[pid] = agg(t);
  console.log(`${pid}: rooms ${t.rooms} recall ${summary.projects[pid].recall}% merges ${t.merged}`);
  if (opt.limit && overall.rooms >= opt.limit) break;
}

function finish(t) {
  const sorted = [...t.areaErrs].sort((a, b) => a - b);
  const iousS = [...t.ious].sort((a, b) => a - b);
  return {
    rooms: t.rooms, found: t.found,
    recall: t.rooms ? +((t.found / t.rooms) * 100).toFixed(1) : null,
    merged: t.merged, geomMiss: t.geomMiss, statusMiss: t.statusMiss,
    meanIoU: iousS.length ? +(iousS.reduce((a, b) => a + b, 0) / iousS.length).toFixed(4) : null,
    medianIoU: iousS.length ? +iousS[Math.floor(iousS.length / 2)].toFixed(4) : null,
    area_abs_pct: sorted.length
      ? { median: +sorted[Math.floor(sorted.length / 2)].toFixed(1), worst: +sorted[sorted.length - 1].toFixed(1) } : null,
  };
}
summary.overall = finish(overall);
writeFileSync(join(opt.out, "summary.json"), JSON.stringify(summary, null, 2));

const o = summary.overall;
const md = [
  `# Trace baseline — blind re-trace of committed rooms`,
  ``,
  `Workspace: \`${opt.workspace}\` · backend: ${BASE} · ${new Date().toISOString().slice(0, 10)}`,
  ``,
  `| metric | value |`,
  `|---|---|`,
  `| rooms | ${o.rooms} |`,
  `| found (clean) | ${o.found} (${o.recall}%) |`,
  `| merges (under-seg) | ${o.merged} |`,
  `| geometry miss (ring elsewhere) | ${o.geomMiss} |`,
  `| status misses | ${Object.entries(o.statusMiss).map(([k, v]) => `${k}:${v}`).join(" · ") || "—"} |`,
  `| mean / median bbox IoU (found) | ${o.meanIoU} / ${o.medianIoU} |`,
  `| abs area err %% (found) | median ${o.area_abs_pct?.median ?? "—"} · worst ${o.area_abs_pct?.worst ?? "—"} |`,
  ``,
  `Per-project: see summary.json. Per-room: results.jsonl. Ground truth manifest: corpus.jsonl.`,
].join("\n");
writeFileSync(join(opt.out, "summary.md"), md);
console.log("\n" + md);
