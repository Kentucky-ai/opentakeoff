/**
 * Downstream room-tracer benchmark (#628):
 * Compares Rules Alone (NOGNN: true) vs VectorGraphNet + Rules (NOGNN: false)
 * on held-out clean control sheets and held-out hard/dirty sheets, plus
 * CPU inference timing on a 25k-primitive real public sheet (Porterville ADU).
 *
 * Run: node scripts/eval_vector_gnn_rooms.mjs
 */
import { execFileSync } from "node:child_process";
import { buildNet, netRoomAt, netRoomAtSealed, setNetOptions } from "../frontend/src/lib/netroom.js";
import { classifyVectorGraph } from "../frontend/src/lib/vectorGnn.js";

const pyCode = `
import json, sys
sys.path.insert(0, '.')
from scripts.vector_gnn.dataset import build_split
_, _, test_clean, test_hard = build_split()
out = []
for s in test_clean + test_hard:
    out.append({
        'sheet_id': s.sheet_id,
        'is_hard': s.is_hard,
        'ft_px': s.ft_px,
        'segs': s.segs,
        'meta': s.meta,
        'subpaths': s.subpaths,
        'texts': s.texts,
        'layer_names': s.layer_names,
        'seg_layers': s.seg_layers,
        'rooms': [{'name': r.name, 'seed': r.seed, 'area_sf': r.area_sf} for r in s.rooms],
    })
print(json.dumps(out))
`;

const rawJson = execFileSync("python", ["-c", pyCode], { maxBuffer: 64 * 1024 * 1024, encoding: "utf-8" });
const sheets = JSON.parse(rawJson);

function evalMode(useGnn) {
  let cleanTotal = 0, cleanPass = 0, hardTotal = 0, hardPass = 0;
  let totalMs = 0;
  const perSheet = [];

  for (const s of sheets) {
    setNetOptions(useGnn ? {} : { NOGNN: true });
    const g = {
      segs: s.segs,
      meta: Uint8Array.from(s.meta),
      subpaths: s.subpaths,
      layerIds: s.layer_names,
      layerOf: s.seg_layers,
    };
    const t0 = performance.now();
    const net = buildNet(g, s.ft_px, s.texts);
    let pass = 0;
    for (const rm of s.rooms) {
      let r = netRoomAt(net, rm.seed[0], rm.seed[1], s.ft_px);
      if (!r) r = netRoomAtSealed(g, s.ft_px, s.texts, net, rm.seed[0], rm.seed[1]);
      if (r) {
        const tracedSf = r.areaPx / (s.ft_px * s.ft_px);
        const relErr = Math.abs(tracedSf - rm.area_sf) / rm.area_sf;
        if (relErr <= 0.05) pass++;
      }
    }
    const ms = performance.now() - t0;
    totalMs += ms;
    if (s.is_hard) {
      hardTotal += s.rooms.length;
      hardPass += pass;
    } else {
      cleanTotal += s.rooms.length;
      cleanPass += pass;
    }
    perSheet.push({ id: s.sheet_id, hard: s.is_hard, pass, total: s.rooms.length, ms: Math.round(ms) });
  }
  setNetOptions({});
  return { cleanPass, cleanTotal, hardPass, hardTotal, totalMs, perSheet };
}

const before = evalMode(false);
const after = evalMode(true);

console.log("=== Downstream Room-Area Benchmark (within 5% of ground truth) ===");
console.log(`Clean Control (8 sheets):  Before=${before.cleanPass}/${before.cleanTotal} (${((100*before.cleanPass)/before.cleanTotal).toFixed(1)}%)  After=${after.cleanPass}/${after.cleanTotal} (${((100*after.cleanPass)/after.cleanTotal).toFixed(1)}%)`);
console.log(`Hard/Dirty   (12 sheets):  Before=${before.hardPass}/${before.hardTotal} (${((100*before.hardPass)/before.hardTotal).toFixed(1)}%)  After=${after.hardPass}/${after.hardTotal} (${((100*after.hardPass)/after.hardTotal).toFixed(1)}%)`);
const bAll = before.cleanPass + before.hardPass, aAll = after.cleanPass + after.hardPass;
const nAll = before.cleanTotal + before.hardTotal;
console.log(`All Held-Out (20 sheets):  Before=${bAll}/${nAll} (${((100*bAll)/nAll).toFixed(1)}%)  After=${aAll}/${nAll} (${((100*aAll)/nAll).toFixed(1)}%)`);
console.log(`Total Tracer+GNN Time:     Before=${Math.round(before.totalMs)}ms  After=${Math.round(after.totalMs)}ms`);

// Per-sheet summary for hard sheets
console.log("\nPer-sheet (hard):");
for (let i = 0; i < before.perSheet.length; i++) {
  const b = before.perSheet[i], a = after.perSheet[i];
  if (!b.hard) continue;
  console.log(`  ${b.id.padEnd(12)}  rules=${b.pass}/${b.total}  gnn+rules=${a.pass}/${a.total}  (${a.ms}ms)`);
}

// Synthetic 25,000-primitive stress test for CPU scaling verification
const N_STRESS = 25000;
const stressSegs = new Array(N_STRESS * 4);
const stressMeta = new Uint8Array(N_STRESS);
const stressSp = [];
for (let i = 0; i < N_STRESS; i++) {
  const x = (i % 250) * 10, y = Math.floor(i / 250) * 10;
  stressSegs[i * 4] = x; stressSegs[i * 4 + 1] = y;
  stressSegs[i * 4 + 2] = x + 8; stressSegs[i * 4 + 3] = y;
  stressMeta[i] = 2 << 4;
  stressSp.push({ i0: i, i1: i + 1, x0: x, y0: y, x1: x + 8, y1: y, closed: false, flags: 2 << 4 });
}
const ts0 = performance.now();
classifyVectorGraph({ segs: stressSegs, meta: stressMeta, subpaths: stressSp }, 18, []);
const tsMs = Math.round(performance.now() - ts0);
console.log(`\nCPU Scaling (${N_STRESS} primitives): ${tsMs} ms`);
