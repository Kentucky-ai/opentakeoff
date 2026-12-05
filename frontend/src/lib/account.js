// The Kentucky AI account this app is signed in to (backend ka_account.py). The page never sees a token: sign-in runs in
// the system browser and comes back to the local server's /auth/callback; this module only reads the account's state.
//
// Freshness: the account and the company's extensions are asked again whenever the window regains focus (the person
// may have just signed in, or added something on the platform), and for a few minutes after a Marketplace link opens.
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { refreshKentuckyExtensions } from "../hooks/useKentuckyExtensions.js";
import { openPortal } from "./portal.js";

export { SIGN_IN_UNAVAILABLE, signInUnavailable } from "./signInStart.js";
import { startThenOpen } from "./signInStart.js";

const EMPTY = { loaded: false, state: "signed_out", profile: null, first_run: false, skipped: false, message: "" };
let current = EMPTY;
let pending = null;
const listeners = new Set();

function publish(next) {
  current = { ...EMPTY, ...next, loaded: true };
  for (const l of listeners) l(current);
  window.dispatchEvent(new CustomEvent("otp:account", { detail: current }));
}

export function getAccount() { return current; }

// An upload refused because the current Terms are not accepted yet (authToken.js): ask the account afresh so the Terms box
// shows (TermsAgreement.jsx), with the platform's required version.
if (typeof window !== "undefined") window.addEventListener("otp:terms-required", () => { refreshAccount(true); });

export function refreshAccount(fresh = false) {
  pending = api.account(fresh).then(publish, () => publish({ state: current.state, profile: current.profile }));
  return pending;
}

export function useAccount() {
  const [view, setView] = useState(current);
  useEffect(() => {
    listeners.add(setView);
    if (!pending) refreshAccount();
    else setView(current);
    return () => { listeners.delete(setView); };
  }, []);
  return view;
}

/** Open a URL outside the app: the system browser in the desktop shell, a new tab in a browser. */
export function openExternal(url) {
  const t = typeof window !== "undefined" ? window.__TAURI__ : null;
  const open = t?.opener?.openUrl || t?.shell?.open;
  if (open) return Promise.resolve(open(url));
  const w = window.open(url, "_blank", "noopener,noreferrer");
  return Promise.resolve(w);
}

let watchUntil = 0;
let watchTimer = null;
function watchForChanges(ms = 3 * 60_000) {
  watchUntil = Date.now() + ms;
  if (watchTimer) return;
  watchTimer = setInterval(() => {
    if (Date.now() > watchUntil) { clearInterval(watchTimer); watchTimer = null; return; }
    refreshAccount(); refreshNow();
  }, 5_000);
}

/** Sign in ("signin") or create an account ("create") on Kentucky AI with the native-app flow (ka_account.py, RFC 8252):
 *  the local server makes the authorize URL (PKCE, loopback callback), and it opens TOP-LEVEL — the system browser in
 *  the desktop shell, a new tab in a browser. Never in an embedded pane: the platform's sign-in page then answered a
 *  Django 403 "CSRF verification failed", its SameSite=Lax csrftoken not being sent cross-site (launch blocker
 *  2026-11-21), and with sign-in required at launch nobody could get in. The account refreshes while the person signs
 *  in, so the app moves on by itself when the browser comes back to /auth/callback. */
export async function startSignIn(intent = "signin", next = "") {
  const url = await startThenOpen((i) => api.accountStart(i === "create" ? "create" : "signin", next), openExternal,
    intent === "create" ? "create" : "signin");
  watchForChanges();
  return url;
}

/** Sign in or create an account IN THE APP (owner decision: no browser hop): opens the account card (FirstRunAccount.jsx) on
 *  the right side. ``next`` is a portal page (/ka/...) to open once signed in. Every "Sign in" in the app goes here; the
 *  browser sign-in (startSignIn) is only the card's fallback when the platform does not offer in-app sign-in yet. */
export function openSignIn(intent = "signin", next = "") {
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("otp:open-sign-in", { detail: { intent: intent === "create" ? "create" : "signin", next } }));
  return Promise.resolve();
}

export async function signOut() { publish(await api.accountSignOut()); refreshNow(); }
export async function continueWithoutAccount() { publish(await api.accountSkip()); }

/** Open a platform page (Add, Manage, Billing, Models, Train a model ...) in the portal pane: signed in already through a
 *  one-time portal login link. A person who may not add paid features gets the platform's "Ask <owner>" there. */
export async function openPlatform(next) {
  openPortal(next);
  return next;
}

let lastFocus = 0;
export function refreshNow() {
  return api.kentuckyRefresh().then(() => refreshKentuckyExtensions(), () => refreshKentuckyExtensions());
}

function onFocus() {
  if (document.visibilityState === "hidden") return;
  const now = Date.now();
  if (now - lastFocus < 2_000) return;
  lastFocus = now;
  refreshAccount(true);
  refreshNow();
  window.dispatchEvent(new CustomEvent("otp:marketplace-refresh"));
}

if (typeof window !== "undefined" && !window.__otpAccountFocus) {
  window.__otpAccountFocus = true;
  window.addEventListener("focus", onFocus);
  document.addEventListener("visibilitychange", onFocus);
}

/** The local app (sign-in available): AI runs through Kentucky AI and the app asks for no provider key. Not reactive; components
 *  that must re-render use useAccount().available. */
export const kentuckyApp = () => !!current.available;

export const SIGNED_IN = (a) => a.state === "signed_in" || a.state === "offline";
