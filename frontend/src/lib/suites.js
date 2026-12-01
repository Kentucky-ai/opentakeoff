// Which trade suites this company has on for the trades it bids (backend/product.py "suites"). A tiny store so any
// component can ask `useSuite("flooring")` without prop-drilling, and Settings can flip it live.
//
// Unknown (not loaded yet, or a response without a list) is OFF for every suite: nothing of a trade the company did not
// pick shows, not even while loading (owner 2026-10-31: "Why do we show them flooring at all if they didn't select
// flooring?"). A project's own Flooring package still opens its tools on that project (projectPackages.suiteOn).
import { useSyncExternalStore } from "react";

let on = null;                    // null = unknown → nothing on
const listeners = new Set();

export function setSuites(names) {
  const next = Array.isArray(names) ? new Set(names) : null;
  on = next;
  listeners.forEach((l) => l());
}

export const isSuiteOn = (name) => on !== null && on.has(name);

const subscribe = (l) => { listeners.add(l); return () => listeners.delete(l); };

export function useSuite(name) {
  return useSyncExternalStore(subscribe, () => isSuiteOn(name), () => false);
}

export function useSuites() {
  return useSyncExternalStore(subscribe, () => on, () => null);
}
