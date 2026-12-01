// trace.js core — synthetic room: white field, 4-px black walls, a text-like
// island inside. Seed inside → ok ring hugging the interior; seed in the open
// field → escapes the window. Exits nonzero on any mismatch.
import { PNG } from "pngjs";
import { traceOnCrop, ringQuantities } from "../trace.js";

const W = 900, H = 700;
const png = new PNG({ width: W, height: H });
png.data.fill(255);
const ink = (x, y) => { const i = (y * W + x) * 4; png.data[i] = png.data[i + 1] = png.data[i + 2] = 0; };
// room walls: rect (150,150)-(600,450), 4 px — interior <30% of the window
// (a room bigger than the window legitimately floods as 'leak'; the real
// retry ladder answers that by growing the window)
for (let t = 0; t < 4; t++) {
  for (let x = 150; x <= 600; x++) { ink(x, 150 + t); ink(x, 450 - t); }
  for (let y = 150; y <= 450; y++) { ink(150 + t, y); ink(600 - t, y); }
}
// a label island in the middle
for (let y = 290; y < 310; y++) for (let x = 350; x < 410; x++) ink(x, y);
const buf = PNG.sync.write(png);

// crop covers page fractions [0.1,0.1]-[0.55,0.45] of a notional page
const crop = [0.1, 0.1, 0.55, 0.45];
const seedNorm = [0.1 + (250 / W) * 0.45, 0.1 + (250 / H) * 0.35]; // px (250,250) — inside
const r = traceOnCrop(buf, crop, seedNorm);
if (r.status !== "ok") { console.error("expected ok, got", r.status); process.exit(1); }
const xs = r.verts_norm.map((v) => v[0]), ys = r.verts_norm.map((v) => v[1]);
const bx = [Math.min(...xs), Math.max(...xs)], by = [Math.min(...ys), Math.max(...ys)];
// interior walls at px 154..596 x, 154..446 y → norm
const ex = [0.1 + (154 / W) * 0.45, 0.1 + (596 / W) * 0.45];
const ey = [0.1 + (154 / H) * 0.35, 0.1 + (446 / H) * 0.35];
const near = (a, b, tol) => Math.abs(a - b) < tol;
if (!(near(bx[0], ex[0], 0.01) && near(bx[1], ex[1], 0.01) && near(by[0], ey[0], 0.01) && near(by[1], ey[1], 0.01))) {
  console.error("ring bbox off:", bx, by, "expected", ex, ey); process.exit(1);
}
// quantities: page 1000x1000pt, upp such that ft/pt = 1/9 (1/8" scale) → upp = 1/18
const q = ringQuantities(r.verts_norm, [1000, 1000], 1 / 18);
// room interior ≈ (0.45*592/900*1000)pt wide × (0.35*392/700*1000)pt tall → ft /9
const wFt = (0.45 * (442 / 900) * 1000) / 9, hFt = (0.35 * (292 / 700) * 1000) / 9;
if (Math.abs(q.area_sf - wFt * hFt) / (wFt * hFt) > 0.05) {
  console.error("area off:", q.area_sf, "expected ~", (wFt * hFt).toFixed(1)); process.exit(1);
}
// seed in the open field outside the room → ring escapes the crop window
const r2 = traceOnCrop(buf, crop, [0.1 + (60 / W) * 0.45, 0.1 + (60 / H) * 0.35]);
if (r2.status !== "escaped" && r2.status !== "leak") { console.error("expected escape/leak, got", r2.status); process.exit(1); }
console.log(`trace ok — ${r.verts_norm.length} verts, ${q.area_sf} SF (expected ~${(wFt * hFt).toFixed(1)}), open-field seed → ${r2.status}`);
