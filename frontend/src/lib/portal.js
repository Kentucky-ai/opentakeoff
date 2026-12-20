// The Kentucky AI portal inside the app. The Marketplace route has no marketplace of its own: it shows the platform's
// pages (/ka/ ... Marketplace, My models, training, hosting, billing, team) in a pane, as a child webview in the
// desktop app and an iframe in a browser. Everything here is pure (no React, no fetch) so scripts/test_portal_pane.mjs
// runs it under Node: which page to open, the commands the page sends the desktop shell, and which state the pane is in.

export const PORTAL_HOME = "/ka/";
/** The path the page navigates to for a shell command (desktop/src-tauri/src/portal.rs COMMAND_PATH). */
export const COMMAND_PATH = "/__otp_desktop/portal";
export const UNREACHABLE = "Kentucky AI can't be reached. Everything free still works.";
export const FINISH_IN_BROWSER = "Finish in your browser, then come back.";

/** A page of the portal and nothing else: "/ka/..." with no second host, scheme or backslash in it. */
export function validNext(next) {
  return typeof next === "string" && (next === "/ka" || next.startsWith("/ka/")) && !next.includes("\\") && !next.includes("//") && !/[\u0000-\u001f]/.test(next);
}

/** Which portal page a link wants: an explicit `next`, else the extension or models page `want` names, else home. */
// the extensions the platform gives a page of their own (/ka/extensions/<id>/); the others (Cloud Backup, job-mail
// ingestion) are added from the portal's Extensions list, the page_url the platform names for them (platform e2e
// 2026-11-24: "Add Cloud Backup" and "Add job-mail ingestion" opened /ka/extensions/cloud-backup/, a 404)
export const EXTENSION_PAGES = new Set(["plan-indexer", "teams"]);
export const EXTENSIONS_LIST = "/ka/#extensions";

export function portalNext({ next, want } = {}) {
  if (validNext(next)) return next;
  if (want === "models") return "/ka/models/";
  if (typeof want === "string" && EXTENSION_PAGES.has(want)) return `/ka/extensions/${want}/`;
  if (typeof want === "string" && /^[a-z0-9-]{1,40}$/.test(want)) return EXTENSIONS_LIST;
  return PORTAL_HOME;
}

/** The app route that shows a portal page: sign in, create an account, or a page of the portal. */
export function portalHref(next, intent) {
  const q = new URLSearchParams();
  if (intent === "signin" || intent === "create") q.set("intent", intent);
  if (validNext(next)) q.set("next", next);   // signing in from a portal page returns to that page
  const s = q.toString();
  return `/marketplace${s ? `?${s}` : ""}`;
}

/** The sign-in the Marketplace starts by itself on opening ("signin" | "create"), or "" for none. Signed out on a fresh
 *  install it opens the sign-in, as before; once the person has signed out (`signedOutByUser`, the server's
 *  signed_out_by_user) it starts none, not even for an old ?intent= link: only pressing Sign in signs the app back in
 *  (bug 2026-12-16: opening /marketplace after a sign-out signed the app in again as whoever the browser was signed in as). */
export function paneSignIn({ signedIn, state, intent, signedOutByUser } = {}) {
  if (signedIn || state === "not_allowed" || signedOutByUser) return "";
  return intent === "create" ? "create" : "signin";
}

/** Go to the pane (an SPA navigation, no page load). */
export function openPortal(next, intent) {
  if (intent === "signin" || intent === "create") {
    // signing in is never a pane page: the native-app flow opens top-level (lib/account.js startSignIn; launch blocker
    // 2026-11-21, the platform's CSRF check refused its sign-in form inside the pane)
    import("./account.js").then((m) => m.startSignIn(intent, validNext(next) ? next : "")).catch(() => {});
    return null;
  }
  const href = portalHref(next, intent);
  window.history.pushState({}, "", href);
  window.dispatchEvent(new window.PopStateEvent("popstate"));
  return href;
}

// ---- app mode: the portal shown for an estimator (platform kentucky/app_mode.py). Every address the pane opens carries
// ?app=opentakeoff with the app's theme and language; the portal keeps app mode for the session, so its pages stay in it (only
// Explore models, My models, Team and Billing; no developer pages; the app's theme and language). "Open in browser" opens the
// normal portal: ?app=off.
export const APP_MODE = "opentakeoff";
/** The platform's own featured-stack shelf inside the pane is switched off (?shelf=off): the app shows its Stack Shelf above the
 *  pane (components/market/StackShelf.jsx), so there is one shelf, not two. Always sent, also once the app's shelf is dismissed:
 *  the app's shelf is the one (founder, 2026-11-30). */
export const SHELF_OFF = "off";

/** `url` (a path or an absolute address) with `params` set in its query, the #hash kept last; empty values are left out. */
export function withQuery(url, params = {}) {
  const s = String(url);
  const at = s.indexOf("#");
  const hash = at >= 0 ? s.slice(at) : "";
  const base = at >= 0 ? s.slice(0, at) : s;
  const qAt = base.indexOf("?");
  const q = new URLSearchParams(qAt >= 0 ? base.slice(qAt + 1) : "");
  for (const [k, v] of Object.entries(params)) if (v) q.set(k, v);
  const query = q.toString();
  return `${qAt >= 0 ? base.slice(0, qAt) : base}${query ? `?${query}` : ""}${hash}`;
}

/** What the pane asks the app's server for (POST /api/portal/open): the page, in app mode, in the app's theme and language. */
export function openBody(next, { theme, lang } = {}) {
  const body = { next, app: APP_MODE, shelf: SHELF_OFF };
  if (theme === "light" || theme === "dark") body.theme = theme;
  if (lang) body.lang = lang;
  return body;
}

/** The pane's address when there is no signed-in link (the portal's own page): in app mode, the app's theme and language. */
export function paneUrl(origin, next, { theme, lang } = {}) {
  return withQuery(`${origin || ""}${validNext(next) ? next : PORTAL_HOME}`, { app: APP_MODE, shelf: SHELF_OFF, theme: theme === "light" || theme === "dark" ? theme : "", lang });
}

/** "Open in browser": the normal portal (?app=off leaves app mode), at the page the pane was opened on. */
export function browserUrl(origin, next) {
  return withQuery(`${origin || ""}${validNext(next) ? next : PORTAL_HOME}`, { app: "off" });
}

/** "light" | "dark" from the app's theme, for the portal's ?theme=. */
export function themeOf(doc) {
  const set = doc?.documentElement?.getAttribute?.("data-theme");
  if (set === "dark" || set === "light") return set;
  return doc?.defaultView?.matchMedia?.("(prefers-color-scheme: dark)")?.matches ? "dark" : "light";
}

const num = (n) => String(Math.round(Number(n) * 100) / 100);

/** The shell command as a URL on the app's own origin (the shell cancels the navigation and acts on it). */
export function commandUrl(op, params = {}) {
  const q = new URLSearchParams({ op });
  for (const [k, v] of Object.entries(params)) {
    if (v == null || v === false) continue;
    q.set(k, v === true ? "1" : typeof v === "number" ? num(v) : String(v));
  }
  return `${COMMAND_PATH}?${q}`;
}

/** The pane's box for the shell, with the page's own viewport (`view`: the window, innerWidth x innerHeight). The shell
 *  places the pane in the app webview's frame, which on macOS starts above the page (the page is inset under the title
 *  bar): the viewport lets it see that inset (desktop/src-tauri/src/portal.rs in_view). */
export const rectParams = (r, view) => {
  const box = { x: r.left, y: r.top, w: r.width, h: r.height };
  if (view && view.innerWidth > 0 && view.innerHeight > 0) { box.vw = view.innerWidth; box.vh = view.innerHeight; }
  return box;
};

/** A proof from the app's server (POST /api/portal/open `proof`) that the shell may hand to the platform: url-safe, 32-128
 *  characters (portal.rs valid_proof). Anything else is not sent. */
export const validProof = (p) => typeof p === "string" && /^[A-Za-z0-9_-]{32,128}$/.test(p);

/**
 * What the pane shows.
 *   loading      waiting for the platform check or the address
 *   unavailable  this copy has no Kentucky AI sign-in at all (a server that cannot sign in)
 *   unreachable  the platform can't be reached (Retry); everything free still works
 *   frame-blocked  a browser that the platform won't be framed in: a button opens the portal in a new tab
 *   pane         the portal, in a child webview (desktop) or an iframe (browser)
 */
export function paneState({ info, error, url, desktop }) {
  if (error) return { kind: "unreachable", message: error };
  if (!info) return { kind: "loading" };
  if (info.available === false) return { kind: "unavailable" };
  if (!info.reachable) return { kind: "unreachable", message: UNREACHABLE };
  if (!desktop && info.frameable === false) return { kind: "frame-blocked" };
  if (!url) return { kind: "loading" };
  return { kind: "pane", mode: desktop ? "webview" : "iframe" };
}

/** What an event from the pane means for the page: the desktop shell's `otp:portal` detail {state}. (A browser's iframe is
 *  cross-origin and silent: the page polls the account while signing in, and reacts to the frame's load event.) */
export function paneEvent(raw) {
  const state = raw?.state ?? "";
  if (state === "external") return { external: true };
  if (state === "signed-in-return") return { signedIn: true };
  if (state === "loaded") return { loaded: true };
  if (state === "error") return { failed: String(raw?.url || "The portal could not be shown.") };
  return {};
}

/** The pane's own history, so the bar's Back steps back inside the portal only and is off on its first page (the
 *  desktop shell's Back is the portal's history.back(), which did nothing there; a browser's history.back() stepped out
 *  of the frame into the app's history). `stack`: the pages loaded, newest last. A load after Back pops; a load of the page
 *  already on top (Reload) changes nothing; any other load pushes. A browser frame reports no address (""): each load
 *  counts. -> the next stack */
export function paneHistory(stack = [], { url = "", back = false } = {}) {
  const s = Array.isArray(stack) ? stack : [];
  if (back) return s.length > 1 ? s.slice(0, -1) : s;
  if (url && s.length && s[s.length - 1] === url) return s;
  return [...s, url].slice(-50);
}

/** Where "Return to …" on the Marketplace goes: the app page the person came from. Only an app path ("/…", never another
 *  host or the Marketplace itself); a canvas returns without its one-shot query (?sheet=, ?ai_takeoff=…: the canvas
 *  reopens on the sheet last viewed). -> { path, kind: canvas | project | projects | settings | library | page } */
export function returnTarget(path) {
  const p = typeof path === "string" ? path : "";
  if (!p.startsWith("/") || p.startsWith("//") || p.includes("\\") || /^\/marketplace(?:[/?#]|$)/.test(p)) return { path: "/", kind: "projects" };
  const bare = p.split(/[?#]/)[0];
  if (/^\/projects\/[^/]+\/canvas\/?$/.test(bare)) return { path: bare, kind: "canvas" };
  if (/^\/projects\/[^/]+\/?$/.test(bare) && bare !== "/projects/new" && bare !== "/projects/start") return { path: p, kind: "project" };
  if (bare === "/" || bare === "/projects") return { path: p, kind: "projects" };
  if (bare === "/settings") return { path: p, kind: "settings" };
  if (bare === "/library") return { path: p, kind: "library" };
  return { path: p, kind: "page" };
}

// The app page last shown before the Marketplace (the Shell notes every route; the Marketplace's "Return to …" reads it).
// Kept for the tab's session: a reload of the Marketplace still knows where the person came from.
const RETURN_KEY = "otp.marketplace.from";
let lastAppRoute = "";
export function noteAppRoute(path) {
  if (typeof path !== "string" || !path.startsWith("/") || /^\/marketplace(?:[/?#]|$)/.test(path)) return;
  lastAppRoute = path;
  try { globalThis.sessionStorage?.setItem(RETURN_KEY, path); } catch { /* this page load only */ }
}
export function appRouteBefore() {
  if (lastAppRoute) return lastAppRoute;
  try { return globalThis.sessionStorage?.getItem(RETURN_KEY) || ""; } catch { return ""; }
}
