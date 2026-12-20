// Node tests for lib/floatPanel.js — when a side panel's header drag floats or docks it, and keeping a floating panel
// on screen. Run: node scripts/test_float_panel.mjs — exits non-zero on any failure.
import { shouldUndock, inDockZone, clampFloat, undockRect, defaultFloat, resizeRect, screenTop, screenBottom, UNDOCK_PX, DOCK_ZONE, MIN_W, MIN_H, KEEP_VISIBLE } from "../frontend/src/lib/floatPanel.js";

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

console.log("never over the toolbars (live 2026-12-14: an Assistant left at the top came back over the canvas toolbar)");
{
  // a saved place at the very top, restored under a 52 px top bar and its 37 px sheet row
  const back = clampFloat({ x: 300, y: 0, w: 420, h: 900 }, 1440, 900, 89);
  ok(back.y === 89 && back.y + back.h <= 900, "a restored window starts under the toolbar and stays on screen", J(back));
  ok(clampFloat({ x: 300, y: 40, w: 420, h: 300 }, 1440, 900, 89).y === 89, "dragged up, it stops at the toolbar");
  // the canvas's tool strip along the bottom: a window over its span stands above it, moved up before it is shortened
  const strip = (x, w) => (x < 920 && x + w > 346 ? 802 : null);
  const up = clampFloat({ x: 400, y: 300, w: 340, h: 600 }, 1440, 900, 89, strip);
  ok(up.y + up.h <= 794 && up.h === 600, "over the tool strip it moves up, keeping its height", J(up));
  const tall = clampFloat({ x: 400, y: 0, w: 340, h: 900 }, 1440, 900, 89, strip);
  ok(tall.y === 89 && tall.y + tall.h <= 794, "too tall to fit: shortened between the bars", J(tall));
  const aside = clampFloat({ x: 1000, y: 300, w: 400, h: 600 }, 1440, 900, 89, strip);
  ok(aside.y === 300 && aside.h === 600, "beside the strip it is left where it is", J(aside));
  ok(J(clampFloat({ x: 10, y: 3000, w: 400, h: 400 }, 1600, 1000)) === J(clampFloat({ x: 10, y: 3000, w: 400, h: 400 }, 1600, 1000, 0, null)), "no toolbar: as before");
  ok(resizeRect({ x: 400, y: 200, w: 500, h: 500 }, "n", 0, -500, 1600, 1000, 89).y === 89, "resizing up stops at the toolbar");
  const box = (top, bottom, left = 0, right = 1440) => ({ getBoundingClientRect: () => ({ top, bottom, left, right, width: right - left, height: bottom - top }) });
  const doc = (els, tools = null) => ({ querySelectorAll: () => els, querySelector: () => tools });
  ok(screenTop(doc([box(52, 89, 64), box(0, 52, 64)])) === 89, "the top bar and the sheet row stacked under it");
  ok(screenTop(doc([box(0, 52), box(400, 430)])) === 52, "a bar further down the page is not the toolbar");
  ok(screenTop(null) === 0 && screenTop(doc([])) === 0, "no toolbar, no bound");
  ok(screenBottom(doc([], box(802, 858, 346, 920)))(400, 340) === 802 && screenBottom(doc([], box(802, 858, 346, 920)))(1000, 300) === null,
     "the tool strip bounds only a window over it");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall float panel checks passed");
