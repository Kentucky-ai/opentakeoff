#!/usr/bin/env node
// summarize_baseline.mjs — bucketed scoring for a trace_baseline run.
//
// The by_shape lesson (VIS-E-014 REVISED): a blended headline lies. Committed
// truth mixes four shapes a click-tracer must be judged on separately:
//   degenerate  < 5 SF or a sliver ring — capture noise, never scoreable
//   strip       long thin lane (aspect ≥ 5 AND short side < 6 ft) — linear
//               takeoff by another name; no click can select it (report, never
//               headline)
//   zone        > 1500 SF — an estimator traced a whole floor plate/corridor
//               net as ONE shape; a room answer is "wrong" against it by
//               design, so it gets its own bucket
//   room        everything else — THE headline bucket
// Uncalibrated sheets can't bucket by feet and land in `uncalibrated`.
//
// A "merge" whose swallowed partners are ALL degenerate re-grades as found —
// swallowing a zero-area sliver is not under-segmentation.
//
// Usage: node summarize_baseline.mjs <run-dir> [<run-dir-2> …]
//   One dir: bucketed scorecard. Two dirs: PAIRED comparison on the shape_ids
//   both runs traced (same workspace + same --sample → same rooms), the A/B
//   the sam2-vs-flood gate reads.
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { join, basename } from "node:path";

const dirs = process.argv.slice(2);
if (!dirs.length) { console.error("usage: summarize_baseline.mjs <run-dir> [run-dir-2]"); process.exit(2); }

const loadJsonl = (p) => existsSync(p)
  ? readFileSync(p, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l)) : [];

function bucketOf(c) {
  if (!c.calibrated) return "uncalibrated";
  if (c.area_sf === null || c.area_sf < 5) return "degenerate";
  const xs = c.verts_norm.map((v) => v[0]), ys = c.verts_norm.map((v) => v[1]);
  // page-fraction bbox → feet needs page pt; area_sf/extent gives an aspect
  // proxy instead: a strip's area ≈ length × width with width tiny, so
  // area/bboxDiag² collapses. Cheap, monotone, no second probe of the sheet.
  const w = Math.max(...xs) - Math.min(...xs), h = Math.max(...ys) - Math.min(...ys);
  const aspect = Math.max(w, h) / Math.max(1e-9, Math.min(w, h));
  if (aspect >= 5) return "strip";
  if (c.area_sf > 1500) return "zone";
  return "room";
}

function score(dir) {
  const corpus = new Map(loadJsonl(join(dir, "corpus.jsonl")).map((c) => [c.shape_id, c]));
  const results = loadJsonl(join(dir, "results.jsonl"));
  const rows = [];
  for (const r of results) {
    const c = corpus.get(r.shape_id);
    if (!c) continue;
    let verdict = r.verdict;
    if (verdict === "merge" && Array.isArray(r.merged) && r.merged.length
        && r.merged.every((id) => { const m = corpus.get(id); return m && bucketOf(m) === "degenerate"; })) {
      verdict = "found";   // swallowed only slivers — not under-segmentation
    }
    rows.push({ ...r, verdict, bucket: bucketOf(c), truth_sf: c.area_sf });
  }
  const buckets = {};
  for (const r of rows) {
    const b = (buckets[r.bucket] ||= { n: 0, found: 0, merge: 0, geomMiss: 0, statusMiss: 0,
                                       ious: [], areaErrs: [] });
    b.n++;
    if (r.verdict === "found") {
      b.found++;
      if (Number.isFinite(r.iou)) b.ious.push(r.iou);
      if (Number.isFinite(r.area_pct)) b.areaErrs.push(Math.abs(r.area_pct));
    } else if (r.verdict === "merge") b.merge++;
    else if (r.verdict === "geomMiss") b.geomMiss++;
    else b.statusMiss++;
  }
  const med = (a) => a.length ? [...a].sort((x, y) => x - y)[Math.floor(a.length / 2)] : null;
  const out = {};
  for (const [k, b] of Object.entries(buckets)) {
    out[k] = { n: b.n, recall: +((b.found / b.n) * 100).toFixed(1), merges: b.merge,
               geomMiss: b.geomMiss, statusMiss: b.statusMiss,
               medianIoU: med(b.ious) !== null ? +med(b.ious).toFixed(4) : null,
               medianAbsAreaPct: med(b.areaErrs) !== null ? +med(b.areaErrs).toFixed(1) : null,
               // the number an estimator feels: found AND within ±10% of truth
               usable: +(b.areaErrs.filter((e) => e <= 10).length / b.n * 100).toFixed(1) };
  }
  return { rows, buckets: out };
}

const runs = dirs.map((d) => ({ dir: d, name: basename(d), ...score(d) }));

const fmtBuckets = (b) => {
  const order = ["room", "zone", "strip", "degenerate", "uncalibrated"];
  const L = ["| bucket | n | recall | usable(±10%) | medIoU | med|area%| | merges | miss |",
             "|---|---|---|---|---|---|---|---|"];
  for (const k of order) {
    if (!b[k]) continue;
    const x = b[k];
    L.push(`| ${k} | ${x.n} | ${x.recall}% | ${x.usable}% | ${x.medianIoU ?? "—"} | ${x.medianAbsAreaPct ?? "—"} | ${x.merges} | ${x.geomMiss + x.statusMiss} |`);
  }
  return L;
};

if (runs.length === 1) {
  const r = runs[0];
  const md = [`# Bucketed scorecard — ${r.name}`, "", ...fmtBuckets(r.buckets), "",
              "Headline = the room bucket. usable = found AND |area err| ≤ 10%."].join("\n");
  writeFileSync(join(r.dir, "buckets.md"), md);
  console.log(md);
} else {
  // paired: only shape_ids present in BOTH runs, room bucket first
  const [A, B] = runs;
  const bIdx = new Map(B.rows.map((r) => [r.shape_id, r]));
  const paired = A.rows.map((a) => ({ a, b: bIdx.get(a.shape_id) })).filter((p) => p.b);
  const buckets = {};
  for (const { a, b } of paired) {
    const k = a.bucket;
    const s = (buckets[k] ||= { n: 0, aFound: 0, bFound: 0, aUsable: 0, bUsable: 0, flips: { aOnly: 0, bOnly: 0 } });
    s.n++;
    const usable = (r) => r.verdict === "found" && Number.isFinite(r.area_pct) && Math.abs(r.area_pct) <= 10;
    if (a.verdict === "found") s.aFound++;
    if (b.verdict === "found") s.bFound++;
    if (usable(a)) s.aUsable++;
    if (usable(b)) s.bUsable++;
    if (usable(a) && !usable(b)) s.flips.aOnly++;
    if (usable(b) && !usable(a)) s.flips.bOnly++;
  }
  const L = [`# Paired A/B — A=${A.name} vs B=${B.name} (${paired.length} shared rooms)`, "",
             "| bucket | n | A recall | B recall | A usable | B usable | A-only usable | B-only usable |",
             "|---|---|---|---|---|---|---|---|"];
  for (const k of ["room", "zone", "strip", "degenerate", "uncalibrated"]) {
    if (!buckets[k]) continue;
    const s = buckets[k];
    L.push(`| ${k} | ${s.n} | ${(s.aFound / s.n * 100).toFixed(1)}% | ${(s.bFound / s.n * 100).toFixed(1)}% | ${(s.aUsable / s.n * 100).toFixed(1)}% | ${(s.bUsable / s.n * 100).toFixed(1)}% | ${s.flips.aOnly} | ${s.flips.bOnly} |`);
  }
  L.push("", "usable = found AND |area err| ≤ 10%. The gate reads the room bucket.");
  const md = L.join("\n");
  writeFileSync(join(A.dir, `ab-vs-${B.name}.md`), md);
  console.log(md);
}
