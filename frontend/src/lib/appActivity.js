// App activity: one window event per finished API call and per named user action, so anything that watches the app
// (an e2e run, an onboarding guide, the feedback widget) can tell what the person just DID without hooking into each
// component. Nothing here changes behaviour; with no listener the events go nowhere.
//
//   window event "ot:api"     detail { method, path, status, ok, ms }      every API request the app makes (api.js / uploads)
//   window event "ot:action"  detail { name, ...data }                     a named action (appAction below)
//
// `path` is the request path without the "/api" prefix and without the query string. Request and response BODIES are
// never put on an event: a listener learns only that a call happened and how it ended.

const now = () => (typeof performance !== "undefined" ? performance.now() : Date.now());

function emit(type, detail) {
  try { globalThis.dispatchEvent?.(new CustomEvent(type, { detail })); } catch { /* no window (Node tests) */ }
}

/** Note a finished API call. `url` may be absolute or start with /api. */
export function apiDone(method, url, status, startedAt) {
  let path = String(url || "");
  try { path = new URL(path, "http://x").pathname; } catch { path = path.split("?")[0]; }
  path = path.replace(/^\/api(?=\/)/, "");
  emit("ot:api", { method: String(method || "GET").toUpperCase(), path, status: Number(status) || 0,
    ok: status >= 200 && status < 300, ms: startedAt ? Math.round(now() - startedAt) : 0 });
}

export const apiStart = now;

/** Note a named action the person took ("scale-confirmed", "tool-armed", "language-changed", …). */
export function appAction(name, data = {}) {
  emit("ot:action", { ...data, name: String(name) });
}

/** Listen to both kinds; returns the unsubscribe. */
export function onAppActivity(handler) {
  const a = (e) => handler({ kind: "api", ...e.detail });
  const b = (e) => handler({ kind: "action", ...e.detail });
  globalThis.addEventListener?.("ot:api", a);
  globalThis.addEventListener?.("ot:action", b);
  return () => { globalThis.removeEventListener?.("ot:api", a); globalThis.removeEventListener?.("ot:action", b); };
}
