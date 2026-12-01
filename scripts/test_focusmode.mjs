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

const { getFocusMode, setFocusMode, toggleFocusMode, onFocusModeChange, isCompactViewport } =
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

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
