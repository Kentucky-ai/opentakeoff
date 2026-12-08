// Product analytics, as the app's components see it: the only module they import for it.
//
// The analytics code itself is not in the open-source app. It reaches the app one of two ways:
//  * the Kentucky AI build may compile it in (lib/analytics.js through an optional glob, the way Shell.jsx reaches the setup guide). The glob is
//    eager, so the module is there from the start and every call below goes straight to it;
//  * otherwise (the open-source app, which is what people install) the Kentucky AI platform serves it at runtime, like its other paid
//    parts: this file asks the app's own server for the platform's module manifest (GET /api/app/modules/analytics; backend
//    app_modules_api.py, which asks the platform with the sign-in it already has). Only when the server says to load it (signed in, the
//    current Kentucky AI Terms accepted, and the hosts it needs already in this page's Content-Security-Policy) does this file add
//    <script type="module" src=… integrity=…> from the platform's origin, wait for window.__otAnalytics and hand it the server's answer
//    (configure()); the module checks the same rules again before it sends anything.
// Until that is settled, calls wait in a short queue (at most MAX_WAITING); then they go to exactly one place: the platform's module
// when it is running, else the relay below. Nothing is ever sent by both. Outside a page (the Node test scripts) import.meta.glob and
// window do not exist: the shim is then the relay, not a crash. Nothing here throws into the app.
import { reloadForModule } from "./platformModules.js";
const MODULE = (() => { try { return Object.values(import.meta.glob("./analytics.js", { eager: true }))[0] || null; } catch { return null; } })();   // public-build: optional

const GLOBAL = "__otAnalytics";
const READY_EVENT = "ot-analytics-ready";
const MANIFEST_URL = "/api/app/modules/analytics";
const MAX_WAITING = 100;
const LOAD_TIMEOUT_MS = 20000;
const inPage = typeof window !== "undefined" && typeof document !== "undefined";

const authHeaders = (extra = {}) => {
  let headers = { ...extra };
  try { const tok = localStorage.getItem("spline_token"); if (tok) headers = { ...headers, Authorization: `Bearer ${tok}` }; } catch { /* no storage */ }
  return headers;
};

// The relay (no analytics module running): each track() goes to the app's own server (POST /api/app/activity), which keeps only the
// names and properties on its fixed list (backend/app_events.py ACTIVITY), queues them while "What OpenTakeoff sends" is on, and sends
// them to the Kentucky AI platform with the sign-in it already has. No analytics library and no analytics key are in this app.
const relay = (name, props) => {
  if (typeof name !== "string" || typeof fetch !== "function") return;
  try {
    const body = JSON.stringify({ event: name, props: props && typeof props === "object" && !Array.isArray(props) ? props : {} });
    fetch("/api/app/activity", { method: "POST", credentials: "include", headers: authHeaders({ "Content-Type": "application/json" }), body, keepalive: true }).catch(() => {});
  } catch { /* analytics never breaks the app */ }
};

// ── the platform's module, loaded at runtime ────────────────────────────────────────────────────────────────────────────────────
const remote = {
  mode: inPage && !MODULE ? "pending" : "relay",   // pending (deciding) | module (the platform's module runs) | relay
  api: null,              // window.__otAnalytics once loaded
  waiting: [],            // [name, props] while pending
  account: null,          // the latest setAccountProperties() / setContext(), handed over when the module starts
  context: undefined,
  flagListeners: new Map(),   // cb -> the module's unsubscribe (null until it runs)
  loading: null,          // the script being added (one at a time)
  lastKey: null,          // who/what the last manifest was asked for (account events repeat)
  timer: null,
};

const sinkTrack = (name, props) => {
  if (remote.mode === "module" && remote.api) { try { remote.api.track(name, props); } catch { /* never */ } return; }
  if (remote.mode === "pending") { if (remote.waiting.length < MAX_WAITING) remote.waiting.push([name, props]); return; }
  relay(name, props);
};

function settle(mode) {
  try {
    remote.mode = mode;
    if (remote.timer) { clearTimeout(remote.timer); remote.timer = null; }
    const waiting = remote.waiting.splice(0);
    for (const [name, props] of waiting) sinkTrack(name, props);
  } catch { /* never */ }
}

function startModule(api, answer) {
  try {
    remote.api = api;
    api.configure({ config: answer.config, consent: answer.consent, base: answer.base, person: answer.person });
    if (remote.account) api.setAccountProperties?.(remote.account);
    if (remote.context !== undefined) api.setContext?.(remote.context);
    for (const [cb, off] of remote.flagListeners) if (!off) remote.flagListeners.set(cb, api.onFeatureFlags?.(cb) || null);
    settle("module");
  } catch { settle("relay"); }
}

/** The manifest answer is usable: load (signed in, Terms accepted, CSP ready), an https or platform URL and an SRI hash. */
export function usableAnswer(a) {
  return !!(a && a.load === true && a.ready === true && typeof a.url === "string" && /^https?:\/\//.test(a.url)
    && typeof a.integrity === "string" && /^sha(256|384|512)-[A-Za-z0-9+/=]+$/.test(a.integrity) && a.config && typeof a.config === "object");
}

function addScript(answer) {
  const existing = window[GLOBAL];
  if (existing && typeof existing.configure === "function") { startModule(existing, answer); return; }
  if (remote.loading) return;
  const done = (ok) => {
    try { window.removeEventListener(READY_EVENT, onReady); } catch { /* never */ }
    remote.loading = null;
    const api = window[GLOBAL];
    if (ok && api && typeof api.configure === "function") startModule(api, answer);
    else if (remote.mode !== "module") settle("relay");
  };
  const onReady = () => done(true);
  try {
    window.addEventListener(READY_EVENT, onReady);
    const s = document.createElement("script");
    s.type = "module";
    s.src = answer.url;
    s.integrity = answer.integrity;
    s.crossOrigin = "anonymous";
    s.referrerPolicy = "no-referrer";
    s.async = true;
    s.onload = () => done(true);     // the module registered itself before its load event
    s.onerror = () => done(false);   // offline, blocked, or the bytes did not match the integrity hash
    remote.loading = s;
    (document.head || document.documentElement).appendChild(s);
  } catch { done(false); }
}

function onAnswer(answer) {
  if (usableAnswer(answer)) {
    if (remote.mode === "module" && remote.api) { startModule(remote.api, answer); return; }   // a change (consent, person): reconfigure
    addScript(answer);
    return;
  }
  // this person's, but this page was served before the answer (first launch after an update, or just signed in): reload once while the
  // page is still empty (lib/platformModules.js); otherwise the next launch runs it
  if (!remote.api && reloadForModule(answer)) return;
  // not (or no longer) for this person: a running module is told to stop and forget them; steps go to the relay
  if (remote.api) { try { remote.api.configure({ config: null }); remote.api.reset?.(); } catch { /* never */ } }
  settle("relay");
}

function askManifest() {
  if (typeof fetch !== "function") { settle("relay"); return; }
  try {
    fetch(MANIFEST_URL, { credentials: "include", headers: authHeaders() })
      .then((r) => (r && r.ok ? r.json() : null))
      .then((a) => onAnswer(a), () => onAnswer(null));
  } catch { settle("relay"); }
}

if (remote.mode === "pending") {
  try {
    remote.timer = setTimeout(() => { if (remote.mode === "pending") settle("relay"); }, LOAD_TIMEOUT_MS);
    askManifest();
    // ask again when the account or the "What OpenTakeoff sends" choice changes (sign-in, sign-out, another person)
    window.addEventListener("otp:account", (e) => {
      try {
        const a = e?.detail || {};
        const key = `${a.state || ""}:${a.profile?.user_id || ""}`;
        if (a.loaded === false || key === remote.lastKey) return;
        const first = remote.lastKey === null;
        remote.lastKey = key;
        if (!first) askManifest();
      } catch { /* never */ }
    });
    window.addEventListener("otp:usage-choice", () => askManifest());
  } catch { settle("relay"); }
}

// ── the API components use ──────────────────────────────────────────────────────────────────────────────────────────────────────
const onceRun = new Set();
const ONCE_KEY = "ot-activity-once";
const sendOnce = (persistent) => (key, name, props) => {
  const k = String(key ?? name);
  if (onceRun.has(k)) return false;
  if (persistent) {
    try {
      const seen = JSON.parse(localStorage.getItem(ONCE_KEY) || "[]");
      const list = Array.isArray(seen) ? seen : [];
      if (list.includes(k)) { onceRun.add(k); return false; }
      localStorage.setItem(ONCE_KEY, JSON.stringify([...list, k].slice(-500)));
    } catch { /* no storage: once per run */ }
  }
  onceRun.add(k);
  sinkTrack(name, props);
  return true;
};
const indexedHere = new Set();   // projects the page learned are indexed (a local fact: ids never leave the app)
const localBucket = (n) => {
  const v = Math.floor(Number(n));
  if (!Number.isFinite(v) || v < 1) return "0";
  return v === 1 ? "1" : v <= 5 ? "2-5" : v <= 10 ? "6-10" : v <= 25 ? "11-25" : "26+";
};

const forward = (name, fallback) => (...args) => {
  try {
    const fn = MODULE?.[name];
    return typeof fn === "function" ? fn(...args) : fallback;
  } catch { return fallback; }   // analytics never breaks the app
};
/** A call for the platform's module: made when it runs, else the fallback (or `early`, which keeps it for when it starts). */
const viaRemote = (name, fallback, early) => (...args) => {
  try {
    if (remote.mode === "module" && typeof remote.api?.[name] === "function") return remote.api[name](...args);
    return early ? early(...args) : fallback;
  } catch { return fallback; }
};

/** Whether the analytics module is compiled into this build (false in the open-source app, which may load it from the platform). */
export const analyticsAvailable = !!MODULE;

/** Record one allowlisted event (ids, counts, kinds, booleans; never names or text). */
export const track = MODULE ? forward("track") : sinkTrack;
/** track() at most once per key per app run. Returns whether it fired. */
export const trackOnce = MODULE ? forward("trackOnce", false) : sendOnce(false);
/** Like trackOnce, remembered across launches. */
export const trackOncePersistent = MODULE ? forward("trackOncePersistent", false) : sendOnce(true);
/** Error tracking (an error and a few safe properties). */
export const captureException = MODULE ? forward("captureException") : viaRemote("captureException");
/** The signed-in company's facts (company_id, role, card_on_file). */
export const setAccountProperties = MODULE ? forward("setAccountProperties")
  : viaRemote("setAccountProperties", undefined, (props) => { remote.account = { ...(remote.account || {}), ...(props || {}) }; });
/** What is open now (is_practice_project); null clears it. */
export const setContext = MODULE ? forward("setContext") : viaRemote("setContext", undefined, (props) => { remote.context = props ?? null; });
/** The page learned whether a project's plan set is indexed (a local fact; ids are never sent). */
export const noteIndexed = MODULE ? forward("noteIndexed") : (projectId, indexed) => {
  if (indexed) indexedHere.add(String(projectId)); else indexedHere.delete(String(projectId));
  if (remote.mode === "module") { try { remote.api?.noteIndexed?.(projectId, indexed); } catch { /* never */ } }
};
/** Whether a project's plan set is indexed, as noted above. */
export const isIndexed = MODULE ? forward("isIndexed", false) : (projectId) => indexedHere.has(String(projectId));
/** Experiments: false when analytics are off or absent. */
export const isFeatureEnabled = MODULE ? forward("isFeatureEnabled", false) : viaRemote("isFeatureEnabled", false);
/** Run cb when feature flags load; returns an unsubscribe. */
export const onFeatureFlags = MODULE ? forward("onFeatureFlags", () => {}) : (cb) => {
  if (typeof cb !== "function") return () => {};
  let off = null;
  try { if (remote.mode === "module" && remote.api?.onFeatureFlags) off = remote.api.onFeatureFlags(cb) || null; } catch { /* never */ }
  remote.flagListeners.set(cb, off);
  return () => { try { (remote.flagListeners.get(cb) || (() => {}))(); } catch { /* never */ } remote.flagListeners.delete(cb); };
};

/** A count as a coarse bucket ("1", "2-5", "6-10", "11-25", "26+"); only ever a property of track(). */
export const bucket = MODULE ? forward("bucket", "0") : localBucket;
/** A route as a template (ids replaced by :id, no query or hash); only ever a property of captureException(). */
export const cleanPath = MODULE ? forward("cleanPath", "") : viaRemote("cleanPath", "");

/** Tests and diagnostics: where track() goes now (pending | module | relay) and how many calls wait. */
export const analyticsRoute = () => ({ mode: MODULE ? "compiled" : remote.mode, waiting: remote.waiting.length });

// Once per launch: app_opened with the whole days since the last launch on this machine (a compiled-in module does its own). It waits
// with the rest until the route is settled, so it is sent once, by the module or by the relay.
if (!MODULE && inPage) {
  try {
    const KEY = "ot-last-open", now = Date.now();
    let last = null;
    try { last = Number(localStorage.getItem(KEY)) || null; localStorage.setItem(KEY, String(now)); } catch { /* no storage */ }
    sinkTrack("app_opened", last ? { days_since_last_open: Math.max(0, Math.floor((now - last) / 86400000)) } : {});
  } catch { /* never */ }
}
