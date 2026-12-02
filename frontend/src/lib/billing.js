// The company's card (GET /api/marketplace/billing, backend ka_account.billing): whether one is on file (null when not known:
// signed out, offline, the Marketplace closed, an older platform), the Plan Indexer's prices and a typical bid package's price.
// One shared answer for every caller, like the account hook. Nothing paid is started on its own while the platform says no card
// is on file; the surfaces say "Added — needs a card" and offer "Add a card", which opens the platform's Billing page in the
// Marketplace pane and asks again every few seconds until the card is saved.
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { openPortal } from "./portal.js";
import { refreshNow } from "./account.js";

export const BILLING_PAGE = "/ka/billing/";
export const CARD_ADDED = "spline:card-added";
const EMPTY = { loaded: false, card_on_file: null, indexer: null, job_usd: "" };
let current = EMPTY;
let pending = null;
const listeners = new Set();

function publish(view) {
  const v = view && typeof view === "object" ? view : {};
  const was = current.loaded ? current.card_on_file : true;   // the first answer is not a change
  current = { ...EMPTY, ...v, loaded: true, card_on_file: typeof v.card_on_file === "boolean" ? v.card_on_file : null };
  for (const l of listeners) l(current);
  if (was !== true && current.card_on_file === true) {   // no card (or not known) -> a card on file
    refreshNow();   // the features run now: the app asks Kentucky AI again
    // and the plan-set status at once (hooks/usePlanIndex), so "Add a card" gives way to the Plan Indexer reading
    try { window.dispatchEvent(new Event(CARD_ADDED)); } catch { /* no window (tests) */ }
  }
  return current;
}

// Another person signed in, or no one is: the last answer was someone else's card and "may add a card" (e2e 2026-12-02: a
// member saw the owner's "Add a card" after the owner signed out). Ask again for whoever is signed in now.
let person;
try {
  window.addEventListener("otp:account", (e) => {
    const a = e.detail || {};
    const who = `${a.state}|${a.profile?.email || a.profile?.sub || a.profile?.name || ""}`;
    if (person !== undefined && who !== person && current.loaded) refreshBilling(true);
    person = who;
  });
} catch { /* no window (tests) */ }

/** The last answer, without asking again. */
export const billingNow = () => current;

export function refreshBilling(fresh = false) {
  pending = api.marketplaceBilling(fresh).then(publish, () => publish({}));
  return pending;
}

export function useBilling() {
  const [view, setView] = useState(current);
  useEffect(() => {
    listeners.add(setView);
    if (!pending) refreshBilling();
    else setView(current);
    return () => { listeners.delete(setView); };
  }, []);
  return view;
}

/** True only when the platform said there is no card (never while unknown). */
export const needsCard = (billing) => billing?.card_on_file === false;

let watching = null;
/** Ask the platform again every few seconds (fresh) until a card is on file, for up to ten minutes. */
export function watchForCard(ms = 10 * 60_000) {
  const until = Date.now() + ms;
  if (watching) return;
  watching = setInterval(() => {
    if (Date.now() > until) { clearInterval(watching); watching = null; return; }
    if (document.visibilityState === "hidden") return;
    refreshBilling(true).then((v) => { if (v.card_on_file !== false && watching) { clearInterval(watching); watching = null; } });
  }, 4_000);
}

/** "Add a card": the platform's Billing page in the Marketplace pane, then watch for the card. */
export function openAddCard() {
  openPortal(BILLING_PAGE);
  watchForCard();
}
