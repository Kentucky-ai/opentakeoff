// The one place API calls get their credentials: the same-origin session cookie (plus the legacy bearer in
// localStorage, if present).
import { apiDone, apiStart } from "./lib/appActivity.js";

export async function authHeaders() {
  try {
    const tok = localStorage.getItem("spline_token");
    return tok ? { Authorization: `Bearer ${tok}` } : {};
  } catch { return {}; }
}

// This tab's session id: every request carries it (X-OTP-Session-Id) and the server stamps the annotations writes it makes
// with it (backend writer_sessions.py), so a canvas knows its own server-side writes from another session's. A caller that
// sends its own (the live-sync channel) keeps it.
const newSession = () => {
  try { if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID(); } catch { /* not a secure context */ }
  return "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (c) => (Number(c) ^ (Math.random() * 16) >> (Number(c) / 4)).toString(16));
};
const TAB_SESSION = newSession();
export const tabSession = () => TAB_SESSION;

// fetch() with credentials.
export async function authedFetch(url, init = {}) {
  const started = apiStart();
  const res = await fetch(url, {
    ...init,
    credentials: init.credentials || "include",
    // A person's stale edit to a number saves and raises a review flag with both values (backend
    // collab/edit_flags.py) instead of failing; accepted quantities still answer 409 (compare-and-set).
    headers: { ...(await authHeaders()), "X-OTP-Stale-Edits": "flag", "X-OTP-Session-Id": TAB_SESSION, ...(init.headers || {}) },
  });
  apiDone(init.method, url, res.status, started);   // lib/appActivity.js: "ot:api", no bodies
  return res;
}
