// "Hide the tour and sample project" (Settings → My account). Kept in this browser: it hides the Take-the-tour menu
// item, the first-visit tour and the sample project (demo-tour) in the project list. Storage can be blocked
// (private windows); the tour then simply shows.
export const SAMPLE_PROJECT_ID = "demo-tour";
const KEY = "otp:hide-tour";
const EVENT = "otp-tour-pref";

export function tourHidden() {
  try { return globalThis.localStorage?.getItem(KEY) === "1"; } catch { return false; }
}

export function setTourHidden(hidden) {
  try {
    if (hidden) globalThis.localStorage?.setItem(KEY, "1");
    else globalThis.localStorage?.removeItem(KEY);
  } catch { /* storage blocked */ }
  try { globalThis.dispatchEvent?.(new Event(EVENT)); } catch { /* no window (tests) */ }
}

export function onTourPref(handler) {
  globalThis.addEventListener?.(EVENT, handler);
  return () => globalThis.removeEventListener?.(EVENT, handler);
}
