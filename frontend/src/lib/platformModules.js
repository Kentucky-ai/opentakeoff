// Modules the Kentucky AI platform serves to this app at runtime (backend/app_modules_api.py): the loader.
//
// Some of the app's parts are not in this repository. Once the person is signed in to Kentucky AI and has accepted its current Terms,
// the platform serves them as scripts. For a module NAME this file asks the app's own server for the platform's manifest
// (GET /api/app/modules/NAME: the server asks the platform with the sign-in it already has, checks the answer and keeps it), and only
// when the answer says to load it (signed in, the Terms accepted, and the script's origin already in this page's
// Content-Security-Policy) adds <script type="module" src=… integrity=… crossorigin> from the platform's origin. The browser runs the
// script only when its bytes match the integrity hash. The script registers itself on window.__otModules[NAME] and fires
// "ot-module-ready"; the loader hands it the manifest's config (configure()) and returns it. What a module exports is its own business:
// lib/moduleHost.js is what the app lends it (React, the router, the app's API client, translations, ...).
//
// Never throws: any failure (not offered, offline, blocked, a hash that does not match, a slow platform) is { ok: false, reason }, and the
// app carries on without the module. product analytics keep their own loader (lib/track.js), which predates this one.

export const MODULES_GLOBAL = "__otModules";
export const MODULE_READY_EVENT = "ot-module-ready";
export const LOAD_TIMEOUT_MS = 20000;
const NAME = /^[a-z][a-z0-9-]{0,31}$/;

/** The manifest answer is usable: load, ready (CSP), an http(s) URL, an SRI hash and a config object. */
export function usableAnswer(a) {
  return !!(a && a.load === true && a.ready === true && typeof a.url === "string" && /^https?:\/\//.test(a.url)
    && typeof a.integrity === "string" && /^sha(256|384|512)-[A-Za-z0-9+/=]+$/.test(a.integrity) && a.config && typeof a.config === "object");
}

// A module that is this person's but arrived after this page was served (load, not ready: its hosts were not in this page's
// Content-Security-Policy, which the server builds from the answer it keeps) runs from the next page load. Two moments bring that about,
// and both happen with nothing on the page yet: the first launch after an update (no kept answer) and signing in on the welcome card
// (the answer is asked for only then). At those moments the page reloads itself once; anywhere else it waits for the next launch.
export const RELOAD_KEY = "ot-modules-reloaded";
export const QUIET_MS = 15000;   // "nothing on the page yet": this long after the page loaded or the account changed
const quiet = { born: Date.now(), account: 0, lastKey: null };
if (typeof window !== "undefined") {
  try {
    window.addEventListener("otp:account", (ev) => {
      try {
        const a = ev?.detail || {};
        if (a.loaded === false) return;
        const key = `${a.state || ""}:${a.profile?.user_id || ""}`;
        if (quiet.lastKey !== null && key !== quiet.lastKey) quiet.account = Date.now();
        quiet.lastKey = key;
      } catch { /* never */ }
    });
  } catch { /* never */ }
}

/** Reload the page once (per window) when ANSWER is a module for this person that this page cannot run yet, and nothing is on the page
 *  yet (QUIET_MS after it loaded or the account changed). True when it reloads. */
export function reloadForModule(answer, o = {}) {
  try {
    if (!(answer && answer.load === true && answer.ready === false)) return false;
    const now = o.now ?? Date.now();
    const born = o.born ?? quiet.born;
    const account = o.account ?? quiet.account;
    if (now - born > QUIET_MS && !(account && now - account <= QUIET_MS)) return false;
    const win = o.window ?? (typeof window !== "undefined" ? window : null);
    const store = o.session ?? win?.sessionStorage;
    if (!win || !store || store.getItem(RELOAD_KEY)) return false;
    store.setItem(RELOAD_KEY, String(now));
    win.location.reload();
    return true;
  } catch { return false; }
}

const authHeaders = (storage) => {
  try { const tok = storage?.getItem("spline_token"); if (tok) return { Authorization: `Bearer ${tok}` }; } catch { /* no storage */ }
  return {};
};

const env = (o = {}) => {
  const win = o.window ?? (typeof window !== "undefined" ? window : null);
  return {
    win,
    doc: o.document ?? (typeof document !== "undefined" ? document : null),
    fetch: o.fetch ?? (typeof fetch === "function" ? (...a) => fetch(...a) : null),   // never e.fetch(...): a page's fetch needs its own `this`
    storage: o.storage ?? (() => { try { return win?.localStorage ?? null; } catch { return null; } })(),
    timeoutMs: o.timeoutMs ?? LOAD_TIMEOUT_MS,
  };
};

const loads = new Map();   // name -> Promise of the result (one ask per name until forgotten)

/** Ask the server for NAME's manifest: the answer, or null. */
export async function askManifest(name, o = {}) {
  const e = env(o);
  if (!NAME.test(String(name)) || !e.fetch) return null;
  try {
    const r = await e.fetch(`/api/app/modules/${name}`, { credentials: "include", headers: authHeaders(e.storage) });
    return r && r.ok ? await r.json() : null;
  } catch { return null; }
}

function registered(win, name) {
  try { const m = win?.[MODULES_GLOBAL]?.[name]; return m && typeof m === "object" ? m : null; } catch { return null; }
}

function addScript(name, answer, e) {
  return new Promise((resolve) => {
    let settled = false;
    let timer = null;
    const finish = (mod, reason) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      try { e.win.removeEventListener(MODULE_READY_EVENT, onReady); } catch { /* never */ }
      resolve(mod ? { ok: true, module: mod } : { ok: false, reason });
    };
    const check = (reason) => finish(registered(e.win, name), reason);
    const onReady = (ev) => { if (!ev?.detail?.name || ev.detail.name === name) check("not_registered"); };
    try {
      e.win.addEventListener(MODULE_READY_EVENT, onReady);
      const s = e.doc.createElement("script");
      s.type = "module";
      s.src = answer.url;
      s.integrity = answer.integrity;
      s.crossOrigin = "anonymous";
      s.referrerPolicy = "no-referrer";
      s.async = true;
      s.dataset.otModule = name;
      s.onload = () => check("not_registered");   // the module registered itself before its load event
      s.onerror = () => finish(null, "failed");   // offline, blocked, or the bytes did not match the integrity hash
      timer = setTimeout(() => finish(null, "timeout"), e.timeoutMs);
      (e.doc.head || e.doc.documentElement).appendChild(s);
    } catch { finish(null, "failed"); }
  });
}

/** Load the platform's module NAME: { ok: true, module, answer } or { ok: false, reason }. Asked once per name (forget() to ask again). */
export function loadPlatformModule(name, o = {}) {
  if (!loads.has(name)) loads.set(name, (async () => {
    const e = env(o);
    if (!e.win || !e.doc) return { ok: false, reason: "no_page" };
    const answer = await askManifest(name, o);
    if (!usableAnswer(answer)) {
      if (reloadForModule(answer, o)) return { ok: false, reason: "reloading" };
      return { ok: false, reason: answer?.load === true ? "not_ready" : (answer?.reason || "unavailable") };
    }
    const got = registered(e.win, name) ? { ok: true, module: registered(e.win, name) } : await addScript(name, answer, e);
    if (!got.ok) return got;
    try { got.module.configure?.(answer.config); } catch { return { ok: false, reason: "failed" }; }
    return { ok: true, module: got.module, answer };
  })().catch(() => ({ ok: false, reason: "failed" })));
  return loads.get(name);
}

/** Ask again next time (the account changed: another person, signed in or out). */
export function forgetPlatformModule(name) {
  if (name === undefined) loads.clear(); else loads.delete(name);
}
