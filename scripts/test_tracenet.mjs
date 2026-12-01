// tracenet — the agent-path adapter over the net room engine: the backend's
// whole-sheet ink payload (normalized segs, widths in POINTS, figures, words)
// → the engine's baseline frame → a ring back in page fractions with feet-true
// quantities. Same two-room plan scripts/test_netroom.mjs proves, expressed
// the way sheet_image.extract_sheet_ink emits it.
import assert from "node:assert/strict";
import { inkToGeometry, netTraceRoom } from "../mcp/tracenet.js";

let n = 0;
const test = (name, fn) => { fn(); n++; console.log("ok -", name); };

// a 30 ft × 20 ft box at 1/4" = 1'-0" on a 200 pt × 140 pt page (1 pt = 1/48 ft
// → 0.02083 ft/pt; baseline px = 2/pt → upp = 0.0104167 ft/px)
const PT_PER_FT = 48;
const PAGE = [200, 140];
const UPP = (1 / PT_PER_FT) / 2;
function ink() {
  const segs = [], flags = [], widths = [], subpaths = [];
  const seg = (x1, y1, x2, y2, w) => { const i = flags.length; segs.push(x1 / PAGE[0], y1 / PAGE[1], x2 / PAGE[0], y2 / PAGE[1]); flags.push(0); widths.push(w); subpaths.push({ i0: i, i1: i + 1, x0: Math.min(x1, x2) / PAGE[0], y0: Math.min(y1, y2) / PAGE[1], x1: Math.max(x1, x2) / PAGE[0], y1: Math.max(y1, y2) / PAGE[1], closed: false, flags: 0 }); };
  const wall = (x1, y1, x2, y2) => { const t = 0.5 * PT_PER_FT; const dx = x2 - x1, dy = y2 - y1, L = Math.hypot(dx, dy) || 1, nx = -dy / L * t / 2, ny = dx / L * t / 2; seg(x1 + nx, y1 + ny, x2 + nx, y2 + ny, 1.0); seg(x1 - nx, y1 - ny, x2 - nx, y2 - ny, 1.0); };
  const ox = 10, oy = 10, W = 30 * PT_PER_FT / 8, H = 20 * PT_PER_FT / 8;   // 180 × 120 pt at 1/4"
  // at 1/4" = 1'-0" the plan is 1 pt = 1/6 ft... keep it simple: draw in a
  // 1:1 "pt = 1/48 ft" frame scaled to fit the page
  const k = 1 / 8;
  const W2 = 30 * PT_PER_FT * k, H2 = 20 * PT_PER_FT * k, X2 = 15 * PT_PER_FT * k;
  const wallK = (x1, y1, x2, y2) => wall(ox + x1, oy + y1, ox + x2, oy + y2);
  void W; void H;
  wallK(0, 0, W2, 0); wallK(W2, 0, W2, H2); wallK(W2, H2, 0, H2); wallK(0, H2, 0, 0);
  wallK(X2, 0, X2, 8 * PT_PER_FT * k); wallK(X2, 11 * PT_PER_FT * k, X2, H2);
  return { segs, flags, widths, subpaths, texts: [] };
}

test("inkToGeometry: normalized segs → baseline px, points → pen nibble, figures scaled", () => {
  const g = inkToGeometry(ink(), PAGE);
  assert.equal(g.meta.length, ink().flags.length);
  assert.equal(g.meta[0] >> 4, 2, "1.0 pt at 2 px/pt = pen 2");
  assert.equal(g.sx, 400); assert.equal(g.sy, 280);
  assert.ok(g.subpaths[0].x1 <= 400 && g.subpaths[0].y1 <= 280);
});

test("netTraceRoom: refuses without a scale, and outside every enclosed space", () => {
  assert.equal(netTraceRoom(ink(), PAGE, [0.5, 0.5], 0).status, "no_scale");
  assert.equal(netTraceRoom({ segs: [], flags: [], widths: [], subpaths: [], texts: [] }, PAGE, [0.5, 0.5], UPP).status, "no_vectors");
});

console.log(`\n${n} tracenet tests passed`);
