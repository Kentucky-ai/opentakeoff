// Back on the canvas from the Library (the price-list drop's "Look over your items") or the Estimate while the plans are
// read: the view comes back as it was left (lib/canvasView.js), and a scale check or calibrate clicked right after places
// its points under the view on screen, not under the one the last pointer move snapped in (live, a timed run: a 10'7"
// dimension measured 31'5", +196%, after the canvas was fitted again under a still pointer).
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const V = await import(pathToFileURL(path.join(root, "frontend/src/lib/canvasView.js")).href);
const canvas = fs.readFileSync(path.join(root, "frontend/src/pages/TakeoffCanvas.jsx"), "utf8");

const memStore = () => { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), m }; };

// 1. a zoomed view comes back exactly; a fit comes back as a fit for the window now
{
  const store = memStore();
  const key = V.viewKey("p1", ["A101.pdf"]);
  assert.equal(key, "p1|A101.pdf");
  assert.equal(V.viewKey("p1", []), "", "no sheet, no key");
  const zoom = { x: -443.5, y: -235.8, scale: 0.8077 };
  V.rememberView(store, key, { tf: zoom, fit: false, w: 2448, h: 1584 });
  const back = V.recallView(store, key, { w: 2448, h: 1584 });
  assert.deepEqual(back.tf, zoom);
  assert.equal(back.fit, false);
  const fitNow = { x: 20, y: 20, scale: 0.45 };
  assert.deepEqual(V.restoredTransform(back, fitNow), zoom, "a zoom stands, whatever the fit is now");
  V.rememberView(store, key, { tf: fitNow, fit: true, w: 2448, h: 1584 });
  const fitBack = V.recallView(store, key, { w: 2448, h: 1584 });
  const widerWindow = { x: 120, y: 20, scale: 0.5 };
  assert.deepEqual(V.restoredTransform(fitBack, widerWindow), widerWindow, "a fit is fitted again to the window as it is now");
  assert.equal(V.recallView(store, key, { w: 2448, h: 1700 }), null, "a sheet group of another size is not given an old view");
  assert.equal(V.recallView(store, V.viewKey("p1", ["A102.pdf"]), { w: 2448, h: 1584 }), null, "another sheet has its own view");
  assert.equal(V.recallView(null, key, { w: 2448, h: 1584 }).fit, true, "storage off: this page load still remembers");
  V.rememberView(store, key, { tf: { x: NaN, y: 0, scale: 1 }, w: 10, h: 10 });
  assert.equal(V.recallView(store, key, { w: 2448, h: 1584 }).fit, true, "a broken transform is never kept");
  assert.equal(V.isFit({ ...fitNow }, fitNow), true);
  assert.equal(V.isFit(zoom, fitNow), false);
  assert.equal(V.isFit(zoom, null), false);
}

// 2. the snap / angle aim of the last pointer move holds only for the view it was found in
{
  const tf = { x: 20, y: 20, scale: 0.45 };
  const stamp = { tf, left: 64, top: 90 };
  assert.equal(V.aimIsFresh(stamp, tf, { left: 64, top: 90 }), true, "same view, same canvas box: the snapped point is the one under the pointer");
  assert.equal(V.aimIsFresh(stamp, { ...tf }, { left: 64, top: 90 }), false, "the view was set again (fit, restore) with no move since");
  assert.equal(V.aimIsFresh(stamp, tf, { left: 364, top: 90 }), false, "the canvas moved (the reading list stepped aside)");
  assert.equal(V.aimIsFresh(null, tf, { left: 64, top: 90 }), false, "no move on this canvas yet");
}

// 3. a check across a view change: two clicks at the same dimension's ends, the first press after a fit with no move
//    since. With the stale snap the first point was the one found under the old view and the span came out ~3x.
{
  const toImage = (cx, cy, t) => [(cx - t.x) / t.scale, (cy - t.y) / t.scale];
  const oldTf = { x: -443.5, y: -235.8, scale: 0.8077 };   // where the pointer hovered (and snapped) before the fit
  const fitTf = { x: 20, y: 20, scale: 0.45 };
  const a = [200, 200], b = [380, 200];                      // image px: a 180 px span
  const screen = (q, t) => [q[0] * t.scale + t.x, q[1] * t.scale + t.y];
  const hoverOld = screen(a, fitTf);                         // the pointer rests where a now shows
  const staleSnap = toImage(hoverOld[0], hoverOld[1], oldTf);
  const stamp = { tf: oldTf, left: 0, top: 0 };
  const press = (pt, t) => (V.aimIsFresh(stamp, t, { left: 0, top: 0 }) ? staleSnap : toImage(pt[0], pt[1], t));
  const p0 = press(hoverOld, fitTf), p1 = toImage(...screen(b, fitTf), fitTf);
  assert.ok(Math.abs(Math.hypot(p1[0] - p0[0], p1[1] - p0[1]) - 180) < 1e-6, "the span is the dimension's, under the view on screen");
  const wrong = Math.hypot(p1[0] - staleSnap[0], p1[1] - staleSnap[1]);
  assert.ok(Math.abs(wrong - 180) > 50, "the stale aim would have measured something else");
}

// 4. the canvas uses it: the first render of a mount puts the remembered view back, the reading screen's end puts it back
//    too, the reading screen's framing is never remembered, the view is kept on leaving, and a press checks its aim
{
  assert.match(canvas, /if \(viewRestoredRef\.current \|\| !restoreView\(\)\) fitToView\(rw, rh\);/, "the render restores before it fits");
  assert.match(canvas, /saveViewNow\(\);\s+\/\/ the group being left/, "a group switch keeps the old group's view");
  assert.match(canvas, /if \(!g\.key \|\| walkOnRef\.current\) return;/, "the reading screen's framing is not the estimator's view");
  assert.match(canvas, /useEffect\(\(\) => \(\) => saveViewRef\.current\(\), \[\]\);/, "unmount keeps the view");
  assert.match(canvas, /if \(!restoreViewRef\.current\?\.\(\)\) fitViewRef\.current\?\.\(\);/, "the reading screen's end restores, else fits");
  assert.match(canvas, /const aimFresh = aimIsFresh\(aimStampRef\.current, tfRef\.current/, "a press checks that its aim is the view's");
  assert.match(canvas, /\(!rawCursor && aimFresh && snapOn && snapRef\.current\)/, "a stale snap is not placed");
  assert.match(canvas, /\(!rawCursor && aimFresh && \(angleOn \|\| e\.shiftKey\) && angleRef\.current\)/, "a stale angle lock is not placed (⇧ forces it with the guides off)");
  assert.match(canvas, /aimStampRef\.current = \{ tf: tfRef\.current, left: r\.left, top: r\.top \}/, "each move stamps its view");
}

console.log("ok - canvas view restore");

// A 400px edge with 20px of slope still falls inside the 4 degree polar tolerance.
{
  const { angleSnap } = await import(pathToFileURL(path.join(root, "frontend/src/lib/geometry.js")).href);
  const projected = (scale, dx, dy, shift = false) => {
    const end = [dx / scale, dy / scale];
    return V.areaGuide(angleSnap([0, 0], end, shift), end, scale, shift);
  };
  for (const scale of [0.25, 1, 4]) {
    assert.equal(projected(scale, 400, 20), null);
    assert.equal(projected(scale, 20, 400), null);
    assert.equal(projected(scale, 400, 420), null);
    assert.equal(projected(scale, 400, 4).deg, 0);
    assert.equal(projected(scale, 400, 4.1), null);
    assert.equal(projected(scale, 400, 20, true).deg, 0);
    assert.equal(projected(scale, 400, 120, true).deg, 0);
    assert.equal(projected(scale, 40, 4), null);
  }
  // Area and Deduct (an area's cut-out) share the 4 px guide (Michael 2026-12-18: Deduct kept the old 4-degree pull)
  assert.match(canvas, /if \(\(tool === "area" \|\| tool === "deduct"\) && lock\) \{[^\n]*\n\s*lock = areaGuide\(lock, cur, sc, e.shiftKey\)/);
  console.log("Area guide cursor distance and explicit Shift lock passed");
}
