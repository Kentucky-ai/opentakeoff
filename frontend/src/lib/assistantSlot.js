// Assistant slot — the Shell's top bar registers a node for the Assistant's launcher, so the general way into the
// assistant sits with the bell, search and help instead of a tab floating over the right edge of every page. No node
// (the canvas, which has no Shell top bar and its own dock) ⇒ the launcher falls back to the right rail.
let node = null;
const subs = new Set();
export const setAssistantSlot = (n) => { if (n === node) return; node = n; subs.forEach((f) => f()); };
export const subscribeAssistantSlot = (f) => { subs.add(f); return () => subs.delete(f); };
export const getAssistantSlot = () => node;
