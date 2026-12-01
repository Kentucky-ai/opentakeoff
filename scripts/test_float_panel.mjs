// Node tests for lib/floatPanel.js — when a side panel's header drag floats or docks it, and keeping a floating panel
// on screen. Run: node scripts/test_float_panel.mjs — exits non-zero on any failure.
import { shouldUndock, inDockZone, clampFloat, undockRect, defaultFloat, resizeRect, UNDOCK_PX, DOCK_ZONE, MIN_W, MIN_H, KEEP_VISIBLE } from "../frontend/src/lib/floatPanel.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const J = (x) => JSON.stringify(x);

console.log("undock and dock");
ok(!shouldUndock({ x: 1300, y: 20 }, { x: 1300 - UNDOCK_PX + 1, y: 25 }), "a small wiggle on the header stays docked");
ok(shouldUndock({ x: 1300, y: 20 }, { x: 1300 - UNDOCK_PX, y: 20 }), "dragging off the side floats it");
ok(shouldUndock({ x: 1300, y: 20 }, { x: 1300, y: 20 + UNDOCK_PX }), "dragging down floats it too");
ok(inDockZone(1600 - DOCK_ZONE, 1600) && !inDockZone(1600 - DOCK_ZONE - 1, 1600), "only the right-edge strip docks");

console.log("on screen");
const c = clampFloat({ x: 5000, y: -50, w: 9000, h: 10 }, 1600, 1000);
ok(c.w === 1584 && c.h === 260 && c.y === 0 && c.x === 1600 - KEEP_VISIBLE, "never larger than the window; header reachable", J(c));
ok(clampFloat({ x: -5000, y: 3000, w: 100, h: 400 }, 1600, 1000).x === KEEP_VISIBLE - MIN_W, "dragged off the left: some of it stays grabbable");
ok(clampFloat({ x: 10, y: 3000, w: 400, h: 400 }, 1600, 1000).y === 600, "the window never hangs below the screen");

console.log("landing");
const r = undockRect({ x: 1180, y: 0, w: 420, h: 1000 }, { x: 1250, y: 20 }, { x: 900, y: 300 }, 1600, 1000);
ok(r.w === 420 && r.h === 750 && r.x === 830 && r.y === 250, "lands under the pointer (kept on screen), keeping where it was grabbed", J(r));
const d = defaultFloat(1600, 1000);
ok(d.x + d.w < 1600 && d.y > 0, "the Float button puts it near the right, clear of the rail", J(d));

console.log("edge resize");
{
  const r = { x: 400, y: 200, w: 500, h: 500 };
  ok(J(resizeRect(r, "e", 100, 0, 1600, 1000)) === J({ x: 400, y: 200, w: 600, h: 500 }), "right edge grows the width only");
  ok(J(resizeRect(r, "w", -100, 0, 1600, 1000)) === J({ x: 300, y: 200, w: 600, h: 500 }), "left edge moves x and keeps the right edge");
  ok(J(resizeRect(r, "nw", 400, 400, 1600, 1000)) === J({ x: 560, y: 440, w: MIN_W, h: MIN_H }), "never below the minimum size; the far corner stays put");
  ok(J(resizeRect(r, "se", 5000, 5000, 1600, 1000)) === J({ x: 400, y: 200, w: 1200, h: 800 }), "never past the screen edge");
  ok(J(resizeRect(r, "n", 0, -500, 1600, 1000)) === J({ x: 400, y: 0, w: 500, h: 700 }), "never above the top of the screen");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall float panel checks passed");
