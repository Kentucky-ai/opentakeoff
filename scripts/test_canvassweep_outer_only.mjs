// Upstream #765: Symbol Sweep must not count a copy that is missing a nested outline. A double-outline seed (outer
// and inner stadium 4 px apart) matched an outer-only copy at 0.52 base score once the tolerance widened to 6 px,
// and the stretch exemption in toleranceOnly let it through as a match.
// Driven through computeCanvasSweep, the entry the worker calls.
// Run: node scripts/test_canvassweep_outer_only.mjs   — exits non-zero on any failure.
import { computeCanvasSweep } from "../frontend/src/lib/canvasSweep.ts";

const CY = 200;
const COPIES = [100, 400, 600, 800, 1000];
const SEED = [[86, 124], [114, 276]];
const CHOPS = [["whole", 0], ["6", 6], ["12", 12], ["18", 18], ["24", 24], ["30", 30], ["40", 40], ["50", 50]];

// one straight run from (x0,y0) to (x1,y1), cut into pieces no longer than `chop` (0 = a single segment)
function run(out, x0, y0, x1, y1, chop) {
  const len = Math.hypot(x1 - x0, y1 - y0);
  const n = chop > 0 ? Math.ceil(len / chop) : 1;
  for (let i = 0; i < n; i++) {
    const a = i / n, b = (i + 1) / n;
    out.push(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a, x0 + (x1 - x0) * b, y0 + (y1 - y0) * b);
  }
}

// a vertical stadium centred (cx, CY): overall width `w`, overall height `len`, semicircular ends (8-step polylines);
// the two long sides are cut into `chop` px pieces.
function stadium(cx, w, len, chop) {
  const out = [], r = w / 2, y0 = CY - len / 2 + r, y1 = CY + len / 2 - r;
  run(out, cx - r, y0, cx - r, y1, chop);
  run(out, cx + r, y0, cx + r, y1, chop);
  const arc = (cy, sign) => {
    for (let i = 0; i < 8; i++) {
      const a = Math.PI * i / 8, b = Math.PI * (i + 1) / 8;
      out.push(cx - r * Math.cos(a), cy + sign * r * Math.sin(a), cx - r * Math.cos(b), cy + sign * r * Math.sin(b));
    }
  };
  arc(y0, -1);
  arc(y1, 1);
  return out;
}

const doubleOutline = (x, c) => [...stadium(x, 16, 140, c), ...stadium(x, 8, 132, c)];

function sweep(chop, outerOnlyAt) {
  const segs = [];
  for (const x of COPIES) segs.push(...(x === outerOnlyAt ? stadium(x, 16, 140, chop) : doubleOutline(x, chop)));
  return computeCanvasSweep({ segs, rect: SEED, spans: [] });
}

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (!cond) { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

for (const [label, c] of CHOPS) {
  const out = sweep(c, 600);
  ok(out.ok, `outer-only chop ${label}: the seed sweeps`, out.refusal || "");
  const at = (out.matches || []).map((m) => m.at);
  ok(!at.some((p) => Math.abs(p[0] - 600) < 30), `outer-only chop ${label}: no match near x = 600`, JSON.stringify(at));
  ok(out.matches?.length === 3 && [400, 800, 1000].every((x) => at.some((p) => Math.abs(p[0] - x) < 30)),
    `outer-only chop ${label}: exactly three matches at 400, 800, 1000`, JSON.stringify(at));

  const ctl = sweep(c);
  ok(ctl.ok, `control chop ${label}: the seed sweeps`, ctl.refusal || "");
  ok(ctl.matches?.length === 4, `control chop ${label}: four copies counted`, `got ${ctl.matches?.length}`);
  ok((ctl.matches || []).some((m) => Math.abs(m.at[0] - 600) < 30), `control chop ${label}: a match at x = 600`,
    JSON.stringify((ctl.matches || []).map((m) => m.at)));
}

if (failed) { console.error(`${failed} check(s) failed`); process.exit(1); }
console.log(`ok: outer-only copy at x = 600 is not counted (3/4) and the full fixture counts 4/4 at chop sizes ${CHOPS.map((x) => x[0]).join(", ")}`);
