// Starting a Kentucky AI sign-in: ask the local server for the authorize URL, then open it in the system browser. The
// server checks the provider's discovery document first; when sign-in can't be found (the platform unreachable, its
// discovery 404s, or names another issuer) it answers 503 { code: "unavailable" } and nothing opens: no browser tab on
// a 404. The error carries retryIntent, so the page can offer Retry for the same "Sign in" or "Create an account".
export const SIGN_IN_UNAVAILABLE = "Kentucky AI sign-in isn't available right now. Everything free still works.";

export const signInUnavailable = (e) => e?.detail?.code === "unavailable" || e?.code === "unavailable";

function unavailable(intent, cause) {
  const e = cause instanceof Error ? cause : new Error(SIGN_IN_UNAVAILABLE);
  e.message = SIGN_IN_UNAVAILABLE;
  e.code = "unavailable";
  e.retryIntent = intent;
  return e;
}

/** start(intent) -> { authorize_url, desktop }; open(url) opens it. The browser opens only with an authorize URL in hand.
 *  In the desktop app (desktop: true) the URL goes to navigate(url) instead: a top-level navigation the shell turns into
 *  the system browser (desktop/src-tauri/src/shell.rs on_navigation). A window.open there comes after the await above,
 *  with no user gesture left, and WebKitGTK drops it: on Linux both buttons did nothing (opentakeoff#766). */
export async function startThenOpen(start, open, intent = "signin", navigate = null) {
  let reply;
  try {
    reply = await start(intent);
  } catch (e) {
    throw signInUnavailable(e) ? unavailable(intent, e) : e;
  }
  const url = reply?.authorize_url;
  if (typeof url !== "string" || !/^https?:\/\//.test(url)) throw unavailable(intent);
  if (reply.desktop === true && navigate) navigate(url);
  else await open(url);
  return url;
}
