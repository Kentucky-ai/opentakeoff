// setInterval for background refreshes that only matter to someone looking: a hidden tab skips its ticks
// and refreshes once as soon as it is shown again. A tab left open overnight then sends nothing, which is
// what lets an idle workspace sleep. Returns the stop function.
export function pollWhileVisible(fn, ms) {
  const hidden = () => typeof document !== "undefined" && document.hidden;
  const timer = setInterval(() => { if (!hidden()) fn(); }, ms);
  const onVisible = () => { if (!hidden()) fn(); };
  if (typeof document !== "undefined") document.addEventListener("visibilitychange", onVisible);
  return () => {
    clearInterval(timer);
    if (typeof document !== "undefined") document.removeEventListener("visibilitychange", onVisible);
  };
}
