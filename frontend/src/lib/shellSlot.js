// Shell slot — the takeoff canvas has no vertical px to spare, so on that route
// the Shell's own topbar row is dropped and its controls (workspace look, the
// new-build chip) render INTO the canvas's panel row instead. The canvas
// registers the DOM node; the Shell portals into it. No node (focus mode, a
// loading screen) ⇒ the Shell falls back to its floating chip.
let node = null;
const subs = new Set();
export const setShellSlot = (n) => { if (n === node) return; node = n; subs.forEach((f) => f()); };
export const subscribeShellSlot = (f) => { subs.add(f); return () => subs.delete(f); };
export const getShellSlot = () => node;
