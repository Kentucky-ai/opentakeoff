// node scripts/test_underlay_crop.mjs — the 3D plan underlay shows the drawn plan, not every plan on the page (demo
// 2026-11-21, H1.1 orbit: the second plan on the sheet floated beside the model).
import assert from "node:assert/strict";
import { underlayCrop, UNDERLAY_MARGIN_FT } from "../frontend/src/lib/scene3d.js";

const sheet = { widthPx: 5184, heightPx: 3456, upp: 1 / 18 };       // 288 ft × 192 ft at 1/8"
let n = 0;
const near = (a, b, msg) => { assert.ok(Math.abs(a - b) < 1e-9, `${msg}: ${a} vs ${b}`); n++; };
// nothing drawn: the whole page
assert.deepEqual(underlayCrop([], sheet), { x0: 0, y0: 0, x1: 1, y1: 1 }); n++;
// shapes on the left plan only: the crop stops well short of the right half
const left = [{ sheet_id: "H1.1", verts_norm: [[0.10, 0.20], [0.40, 0.20], [0.40, 0.70]] },
  { sheet_id: "H1.1", verts_norm: [[0.12, 0.65]] }, { sheet_id: "other", verts_norm: [[0.95, 0.95]] }];
const c = underlayCrop(left, sheet, "H1.1");
assert.ok(c.x1 < 0.5, `right edge ${c.x1}`); n++;
// margin = max(12 ft, 8% of the extent): x extent 0.30 × 288 = 86.4 ft -> 12 ft = 1/24 of the width
near(c.x0, 0.10 - UNDERLAY_MARGIN_FT / 288, "left margin");
near(c.x1, 0.40 + UNDERLAY_MARGIN_FT / 288, "right margin");
// y extent 0.50 × 192 = 96 ft -> 12 ft
near(c.y0, 0.20 - 12 / 192, "top margin");
// clamped to the page
const edge = underlayCrop([{ verts_norm: [[0, 0], [1, 1]] }], sheet);
assert.deepEqual(edge, { x0: 0, y0: 0, x1: 1, y1: 1 }); n++;
console.log(`test_underlay_crop: ${n} assertions passed`);
