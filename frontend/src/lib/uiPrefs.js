// Interface choices kept on disk as well as in this browser (backend ui_prefs.py). The desktop app's page lives at
// http://127.0.0.1:<port>, and browser storage belongs to that exact address: when the port changed, a choice kept
// only here (Hide the tour and sample project) was lost and the sample came back. On start the page copies the
// saved choices into its storage; a choice made here before that existed is saved up once.
import { api } from "../api.js";

export const SYNCED_KEYS = ["otp:hide-tour", "spline_tour_seen"];
export const UI_PREFS_EVENT = "otp-ui-prefs";

function read(key) { try { return globalThis.localStorage?.getItem(key) ?? null; } catch { return null; } }
function write(key, value) {
  try {
    if (value == null) globalThis.localStorage?.removeItem(key);
    else globalThis.localStorage?.setItem(key, value);
  } catch { /* storage blocked */ }
}

export function saveUiPref(key, value) {
  if (!SYNCED_KEYS.includes(key)) return Promise.resolve(null);
  return api.saveUiPrefs({ [key]: value ?? null }).catch(() => null);   // offline or signed out: this browser keeps it
}

export async function syncUiPrefs() {
  let saved;
  try { saved = (await api.uiPrefs())?.prefs || {}; } catch { return false; }
  const up = {};
  let changed = false;
  for (const key of SYNCED_KEYS) {
    const here = read(key);
    if (key in saved) {
      if (here !== saved[key]) { write(key, saved[key]); changed = true; }
    } else if (here != null) up[key] = here;   // chosen in this browser before the choice was kept on disk
  }
  if (Object.keys(up).length) api.saveUiPrefs(up).catch(() => {});
  if (changed) { try { globalThis.dispatchEvent?.(new Event(UI_PREFS_EVENT)); } catch { /* no window */ } }
  return changed;
}
