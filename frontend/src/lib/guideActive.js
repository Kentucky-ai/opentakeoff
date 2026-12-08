// Is the setup guide (Foreman) walking someone through right now? The guide marks <html data-foreman="on"> while it
// runs (src/guide/GuideHost.jsx, not in the public build); pages read the mark so they can hold their own one-time
// cards (the canvas's Plan Indexer card) instead of covering the plan during the first takeoff. No guide: always off.
import { useEffect, useState } from "react";

const on = () => typeof document !== "undefined" && document.documentElement.dataset.foreman === "on";

export function useGuideActive() {
  const [active, setActive] = useState(on);
  useEffect(() => {
    const mo = new MutationObserver(() => setActive(on()));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-foreman"] });
    setActive(on());
    return () => mo.disconnect();
  }, []);
  return active;
}
