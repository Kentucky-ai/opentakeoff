// The one place API calls get their credentials: the same-origin session cookie (plus the legacy bearer in
// localStorage, if present).

export async function authHeaders() {
  try {
    const tok = localStorage.getItem("spline_token");
    return tok ? { Authorization: `Bearer ${tok}` } : {};
  } catch { return {}; }
}

// fetch() with credentials.
export async function authedFetch(url, init = {}) {
  const res = await fetch(url, {
    ...init,
    credentials: init.credentials || "include",
    // A person's stale edit to a number saves and raises a review flag with both values (backend
    // collab/edit_flags.py) instead of failing; accepted quantities still answer 409 (compare-and-set).
    headers: { ...(await authHeaders()), "X-OTP-Stale-Edits": "flag", ...(init.headers || {}) },
  });
  if (res.status === 409 || res.status === 403) noteTermsRequired(res);
  return res;
}

// Nothing is sent to Kentucky AI before the current Terms are accepted (backend ka_terms.require_accepted answers 409
// terms_required on every upload path). Any call refused that way asks the account afresh, so the Terms box shows
// (TermsAgreement.jsx), or the account card when no one is signed in (sign_in_required), instead of the action failing silently.
function noteTermsRequired(res) {
  res.clone().json().then((b) => {
    const code = b?.detail?.code || b?.error?.code;
    if (["terms_required", "terms_not_accepted", "sign_in_required"].includes(code) && typeof window !== "undefined") window.dispatchEvent(new CustomEvent("otp:terms-required"));
  }).catch(() => {});
}
