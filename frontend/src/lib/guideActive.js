// Is the setup guide walking someone through right now? The guide marks <html data-guide-active="on"> while it runs
// (setGuideActive: the guide compiled into a private build, or the module the Kentucky AI platform serves, which gets it through
// lib/moduleHost.js); pages read the mark so they can hold their own one-time cards (the canvas's Plan Indexer card) instead of
// covering the plan during the first takeoff. No guide: always off.
import { useEffect, useState } from "react";

const ATTR = "guideActive";   // data-guide-active
const on = () => typeof document !== "undefined" && document.documentElement.dataset[ATTR] === "on";

/** The guide says whether it is running (true) or not (false). */
export function setGuideActive(active) {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  if (active) root.dataset[ATTR] = "on"; else delete root.dataset[ATTR];
}

export function useGuideActive() {
  const [active, setActive] = useState(on);
  useEffect(() => {
    const mo = new MutationObserver(() => setActive(on()));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-guide-active"] });
    setActive(on());
    return () => mo.disconnect();
  }, []);
  return active;
}
