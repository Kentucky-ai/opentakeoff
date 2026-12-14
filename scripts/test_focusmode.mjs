// Node tests for lib/focusMode.js — the canvas focus-mode store (localStorage
// + window-event broadcast, the spline_theme pattern) and the small-screen
// compaction breakpoint. Browser globals are shimmed with the platform's own
// EventTarget/CustomEvent so subscribe/broadcast is exercised for real.
// Run: node scripts/test_focusmode.mjs   — exits non-zero on any failure.

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

// ── shim the browser globals BEFORE importing the module ────────────────────
const store = new Map();
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
};
globalThis.window = new EventTarget();
window.dispatchEvent = EventTarget.prototype.dispatchEvent.bind(window);
window.addEventListener = EventTarget.prototype.addEventListener.bind(window);
window.removeEventListener = EventTarget.prototype.removeEventListener.bind(window);

const { getFocusMode, setFocusMode, toggleFocusMode, onFocusModeChange, isCompactViewport, focusTarget, focusTransform } =
  await import("../frontend/src/lib/focusMode.js");

console.log("1. isCompactViewport — the small-screen breakpoint (w < 1500 or h < 900)");
{
  ok(isCompactViewport(1440, 900) === true, "13\" laptop (1440 wide) compacts");
  ok(isCompactViewport(1512, 880) === true, "14\" MBP in-browser height (<900) compacts");
  ok(isCompactViewport(1920, 950) === false, "1080p external stays full chrome");
  ok(isCompactViewport(2560, 1440) === false, "big display stays full chrome");
  ok(isCompactViewport(1499, 2000) === true && isCompactViewport(1500, 899) === true, "either axis alone trips it");
  ok(isCompactViewport(1500, 900) === false, "exactly at the breakpoint = full chrome (strict <)");
}

console.log("2. focus mode — off by default, persists, round-trips");
{
  ok(getFocusMode() === false, "no stored value → off");
  setFocusMode(true);
  ok(getFocusMode() === true, "set(true) reads back on");
  ok(store.get("spline_canvas_focus") === "1", "persisted under spline_canvas_focus as \"1\"");
  setFocusMode(false);
  ok(getFocusMode() === false && store.get("spline_canvas_focus") === "0", "set(false) persists \"0\"");
  ok(toggleFocusMode() === true && getFocusMode() === true, "toggle returns and stores the new state");
  setFocusMode(false);
  store.set("spline_canvas_focus", "banana");
  ok(getFocusMode() === false, "junk stored value reads as off (only \"1\" is on)");
}

console.log("3. broadcast — subscribers hear every change; unsubscribe stops them");
{
  const seen = [];
  const off = onFocusModeChange((v) => seen.push(v));
  setFocusMode(true);
  setFocusMode(false);
  ok(JSON.stringify(seen) === "[true,false]", "subscriber saw [true, false]", JSON.stringify(seen));
  off();
  setFocusMode(true);
  ok(seen.length === 2, "unsubscribed listener hears nothing more");
  setFocusMode(false);
}

console.log("4. private mode — a throwing localStorage never breaks the toggle");
{
  const real = globalThis.localStorage;
  globalThis.localStorage = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); } };
  let heard = null;
  const off = onFocusModeChange((v) => { heard = v; });
  ok(getFocusMode() === false, "read failure → off, no throw");
  setFocusMode(true);   // must not throw; the event still fires (session-only behavior)
  ok(heard === true, "broadcast still fires when persistence is unavailable");
  off();
  globalThis.localStorage = real;
}

console.log("5. what Focus frames (OpenTakeoff #678): shape → markup → active condition → the whole sheet");
{
  const open = new Set(["A.pdf#1", "A.pdf#2"]);
  const shapes = [
    { id: "r1", sheet_id: "A.pdf#1", condition_id: "lvt", measure_role: "floor_area", verts_norm: [[0.1, 0.1], [0.3, 0.1], [0.3, 0.2], [0.1, 0.2]] },
    { id: "r2", sheet_id: "A.pdf#1", condition_id: "lvt", measure_role: "floor_area", verts_norm: [[0.6, 0.6], [0.8, 0.6], [0.8, 0.9]] },
    { id: "k1", sheet_id: "A.pdf#2", condition_id: "tree", measure_role: "count", verts_norm: [[0.5, 0.5]] },
    { id: "far", sheet_id: "B.pdf#1", condition_id: "lvt", measure_role: "floor_area", verts_norm: [[0, 0], [1, 1], [0, 1]] },
    { id: "bad", sheet_id: "A.pdf#1", condition_id: "lvt", measure_role: "linear", verts_norm: [[NaN, 0.2], [null, 1]] },
  ];
  const markups = [{ id: "m1", sheet_id: "A.pdf#2", type: "cloud", rect: [[0.4, 0.4], [0.5, 0.45]] }];
  const base = { shapes, markups, openSheets: open, activeCond: "lvt" };
  let t = focusTarget({ ...base, selectedIds: ["r1"], selectedMarkupId: "m1" });
  ok(t.kind === "shape" && t.items.length === 1 && t.items[0].box.join() === "0.1,0.1,0.3,0.2", "a selected shape wins over a markup and the condition");
  t = focusTarget({ ...base, selectedIds: ["k1"] });
  ok(t.kind === "shape" && Math.abs(t.items[0].box[0] - 0.48) < 1e-9 && Math.abs(t.items[0].box[2] - 0.52) < 1e-9, "a count gets 2% of the sheet around its point");
  t = focusTarget({ ...base, selectedIds: ["far"] });
  ok(t.kind === "condition" && t.items.length === 2, "a selection on a closed sheet falls through to the active condition (open sheets only, bad geometry skipped)");
  t = focusTarget({ ...base, selectedIds: [], selectedMarkupId: "m1" });
  ok(t.kind === "markup" && t.items[0].box.join() === "0.4,0.4,0.5,0.45", "the selected markup next");
  t = focusTarget({ ...base, hiddenConds: new Set(["lvt"]) });
  ok(t.kind === "sheet" && t.items.length === 0, "a hidden condition's work is not framed → the whole sheet");
  t = focusTarget({ ...base, activeCond: "" });
  ok(t.kind === "sheet", "nothing selected, no active condition → the whole sheet");
  ok(focusTarget().kind === "sheet", "no inputs at all → the whole sheet, no throw");

  const panels = [{ key: "A.pdf#1", xOffset: 0, img: { w: 2000, h: 1000 } }, { key: "A.pdf#2", xOffset: 2100, img: { w: 1000, h: 1000 } }];
  const fill = focusTransform({ kind: "shape", items: [{ sheet_id: "A.pdf#1", box: [0.1, 0.1, 0.3, 0.2] }] }, panels, 1200, 800, { maxScale: 6 });
  // the room is 400 × 100 stage px: it fills the width less the 48 px margin, centred
  ok(Math.abs(fill.scale - (1200 - 48) / 400) < 1e-9, "a shape fills the view", JSON.stringify(fill));
  ok(Math.abs(fill.x + 400 * fill.scale - 600) < 1e-6 && Math.abs(fill.y + 150 * fill.scale - 400) < 1e-6, "…centred on the shape");
  const cond = focusTransform({ kind: "condition", items: [{ sheet_id: "A.pdf#1", box: [0.1, 0.1, 0.11, 0.11] }] }, panels, 1200, 800);
  ok(cond.scale === 1.5, "the active condition's framing is capped at 1.5× (a lone count never slams to full zoom)");
  const mk = focusTransform({ kind: "markup", items: [{ sheet_id: "A.pdf#2", box: [0.4, 0.4, 0.5, 0.45] }] }, panels, 1200, 800);
  ok(Math.abs(mk.x + (2100 + 450) * mk.scale - 600) < 1e-6 && mk.scale <= 2.5, "a markup is centred on its own panel (xOffset counted), capped at 2.5×");
  ok(focusTransform({ kind: "shape", items: [{ sheet_id: "Z", box: [0, 0, 1, 1] }] }, panels, 1200, 800) === null, "an unsized / closed panel → null (the caller fits the sheet)");
  ok(focusTransform({ kind: "sheet", items: [] }, panels, 1200, 800) === null && focusTransform(fill, panels, 0, 800) === null, "nothing to frame or no view → null");
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
