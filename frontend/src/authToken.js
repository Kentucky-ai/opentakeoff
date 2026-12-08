// The one place API calls get their credentials: the same-origin session cookie (plus the legacy bearer in
// localStorage, if present).
import { apiDone, apiStart } from "./lib/appActivity.js";

export async function authHeaders() {
  try {
    const tok = localStorage.getItem("spline_token");
    return tok ? { Authorization: `Bearer ${tok}` } : {};
  } catch { return {}; }
}

// fetch() with credentials.
export async function authedFetch(url, init = {}) {
  const started = apiStart();
  const res = await fetch(url, {
    ...init,
    credentials: init.credentials || "include",
    // A person's stale edit to a number saves and raises a review flag with both values (backend
    // collab/edit_flags.py) instead of failing; accepted quantities still answer 409 (compare-and-set).
    headers: { ...(await authHeaders()), "X-OTP-Stale-Edits": "flag", ...(init.headers || {}) },
  });
  apiDone(init.method, url, res.status, started);   // lib/appActivity.js: "ot:api", no bodies
  return res;
}
