// "Hide the tour and sample project" (Settings → My account). Kept in this browser and on disk (lib/uiPrefs.js), so it
// holds when the desktop app's address changes: it hides the Take-the-tour menu
// item, the first-visit tour and the sample project (demo-tour) in the project list. Storage can be blocked
// (private windows); the tour then simply shows.
import { saveUiPref, UI_PREFS_EVENT } from "./uiPrefs.js";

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
  saveUiPref(KEY, hidden ? "1" : null);
  try { globalThis.dispatchEvent?.(new Event(EVENT)); } catch { /* no window (tests) */ }
}

export function onTourPref(handler) {
  globalThis.addEventListener?.(EVENT, handler);
  globalThis.addEventListener?.(UI_PREFS_EVENT, handler);   // the saved choice arrived from disk
  return () => { globalThis.removeEventListener?.(EVENT, handler); globalThis.removeEventListener?.(UI_PREFS_EVENT, handler); };
}
