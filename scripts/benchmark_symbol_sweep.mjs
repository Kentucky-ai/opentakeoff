// node scripts/benchmark_symbol_sweep.mjs /private/path/manifest.json
// Private manifest = array of {file, sha256, page?:1, seed:[left,top,right,bottom],
// at:[[seedX,seedY], ...expectedCenters]}. The seed box is page-normalized.
// Centers are canvas pixels at 2x. Keep plans and manifests out of source control.
// The output is anonymous. A timeout, refusal or unanswered question earns no TP.
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { Worker, isMainThread, parentPort, workerData } from "node:worker_threads";
import assert from "node:assert/strict";
import { dirname, resolve } from "node:path";
import { performance } from "node:perf_hooks";
import { extractVectorGeometry } from "../frontend/src/lib/oneclick.js";
import { computeSweep } from "../frontend/src/lib/canvasSweep.ts";

async function load(row, root) {
  const pdf = await import("../frontend/node_modules/pdfjs-dist/legacy/build/pdf.mjs");
  const data = new Uint8Array(readFileSync(resolve(root, row.file)));
  assert.equal(createHash("sha256").update(data).digest("hex"), row.sha256, "PDF changed");
  const doc = await pdf.getDocument({ data, verbosity: 0 }).promise;
  try {
    const page = await doc.getPage(row.page || 1);
    const vp = page.getViewport({ scale: 2 });
    const { segs, meta, lum } = extractVectorGeometry(await page.getOperatorList(), vp.transform, pdf.OPS);
    const spans = [];
    for (const item of (await page.getTextContent()).items) {
      if (!item.str?.trim()) continue;
      const t = pdf.Util.transform(vp.transform, item.transform);
      const w = (item.width || 0) * vp.scale,
        h = (item.height || 0) * vp.scale || Math.hypot(t[2], t[3]);
      spans.push({ str: item.str, x0: t[4], y0: t[5] - h, x1: t[4] + w, y1: t[5] });
    }
    const [x, y, X, Y] = row.seed;
    assert(x >= 0 && x < X && X <= 1 && y >= 0 && y < Y && Y <= 1);
    const rect = [
      [x * vp.width - 2, y * vp.height - 2],
      [X * vp.width + 2, Y * vp.height + 2],
    ];
    return { engine: "v2", segs, meta, lum, spans, rect };
  } finally {
    await doc.destroy();
  }
}

function run(input) {
  return new Promise((resolve, reject) => {
    const worker = new Worker(new URL(import.meta.url), { workerData: input });
    const timer = setTimeout(() => {
      worker.terminate();
      resolve({ status: "timeout", ms: 30000, at: [] });
    }, 30000);
    worker.once("error", reject);
    worker.once("message", resolve);
    worker.once("exit", (code) => {
      clearTimeout(timer);
      if (code) reject(new Error("Worker failed"));
    });
  });
}

function score(found, expected) {
  const remaining = new Set(expected);
  for (const [x, y] of found) {
    let best = 4,
      nearest;
    for (const point of remaining) {
      const d = Math.hypot(x - point[0], y - point[1]);
      if (d < best) {
        best = d;
        nearest = point;
      }
    }
    if (nearest) remaining.delete(nearest);
  }
  const tp = expected.length - remaining.size;
  return { tp, fn: remaining.size, fp: found.length - tp };
}

if (!isMainThread) {
  const start = performance.now();
  const r = computeSweep(workerData);
  parentPort.postMessage({
    ms: Math.round(performance.now() - start),
    status: !r.ok ? "refused" : r.complete ? "complete" : "partial",
    held: r.questions?.length || 0,
    at: (r.matches || []).map((m) => m.at),
  });
} else {
  const path = process.argv[2];
  const manifest = readFileSync(path);
  const rows = JSON.parse(manifest);
  assert(Array.isArray(rows) && rows.length);
  let tp = 0,
    fp = 0,
    fn = 0;
  const times = [],
    statuses = {};
  for (const [index, row] of rows.entries()) {
    assert(row.at.length >= 1 && row.at.every((p) => p.length === 2 && p.every(Number.isFinite)));
    const { at, ...info } = await run(await load(row, dirname(path)));
    const stats = score(at, row.at.slice(1));
    tp += stats.tp;
    fp += stats.fp;
    fn += stats.fn;
    statuses[info.status] = (statuses[info.status] || 0) + 1;
    times.push(info.ms);
    console.log(JSON.stringify({ index, ...info, ...stats }));
  }
  times.sort((a, b) => a - b);
  const mid = Math.floor(times.length / 2);
  const medianMs = (times[mid] + times[Math.floor((times.length - 1) / 2)]) / 2;
  console.log(
    JSON.stringify({
      manifest: createHash("sha256").update(manifest).digest("hex"),
      sheets: rows.length,
      statuses,
      medianMs,
      tp,
      fp,
      fn,
      precision: tp / (tp + fp),
      recall: tp / (tp + fn),
      jaccard: tp / (tp + fn + fp),
    }),
  );
}
