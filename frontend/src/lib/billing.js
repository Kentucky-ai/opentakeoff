// The company's card (GET /api/marketplace/billing, backend ka_account.billing): whether one is on file (null when not known:
// signed out, offline, the Marketplace closed, an older platform), the Plan Indexer's prices and a typical bid package's price.
// One shared answer for every caller, like the account hook. Nothing paid is started on its own while the platform says no card
// is on file; the surfaces say "Added — needs a card" and offer "Add a card", which opens the platform's card form (Billing with
// ?add_card=1: the form opens at once, no second "Add card" click) in the Marketplace pane and asks again every few seconds until
// the card is saved; then the person is brought back to where they were (lib/cardFlow.js).
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { openPortal } from "./portal.js";
import { refreshNow } from "./account.js";
import { track, setAccountProperties } from "./track.js";
import { ADD_CARD_PAGE, createCardFlow, dispatchResume, returnPath } from "./cardFlow.js";
import { toast } from "./toast.js";
import { tx } from "../i18n/index.js";
import { indexerRateWords } from "./stacks.js";

export const BILLING_PAGE = "/ka/billing/";
export { ADD_CARD_PAGE };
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
  if (typeof current.card_on_file === "boolean") setAccountProperties({ card_on_file: current.card_on_file });   // a super property of every event
  if (was !== true && current.card_on_file === true) {   // no card (or not known) -> a card on file
    if (was === false || flow.isOpen()) cardSavedNow();   // a card was saved (not merely a first answer after signing in)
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

// The add-a-card round trip (lib/cardFlow.js): opened `from` somewhere; card_added when the app learns the card was saved (from
// here or anywhere else), card_form_abandoned only when the form was closed without one (the Marketplace pane was left, or the
// app was closed), never on a timer.
const flow = createCardFlow((name, props) => track(name, props));
let openSeq = 0;   // bumped on every openAddCard call so an in-flight cardFormLeft() from an earlier leave cannot cancel a reopen
const onMarketplace = () => { try { return /^\/marketplace(\/|$)/.test(window.location.pathname); } catch { return false; } };
function goTo(path) {
  try { window.history.pushState({}, "", path); window.dispatchEvent(new window.PopStateEvent("popstate")); } catch { /* no window (tests) */ }
}
function cardSavedNow() {
  const { returnTo, retry, resume } = flow.cardSaved();
  stopWatching();
  // back to what the person was doing, if they are still on the card form (not if they already went elsewhere)
  if (returnTo && onMarketplace()) goTo(returnTo);
  // a safe action (asking again, re-reading a status) runs at once; a paid one is offered, never re-run on its own
  setTimeout(() => {
    if (retry) { try { Promise.resolve(retry()).catch(() => {}); } catch { /* the page shows its own state */ } }
    try {
      toast(tx("Card saved."), { tone: "positive", key: "card-saved",
        ...(resume ? { sticky: true, action: { label: resume.label || tx("Try again"), onClick: () => { try { dispatchResume(resume); } catch { /* its own errors */ } } } } : {}) });
    } catch { /* no toasts (tests) */ }
  }, 0);
}
/** The card form was left (the Marketplace page unmounted while it was open): one last fresh look, then abandoned if no card. */
export function cardFormLeft() {
  if (!flow.isOpen()) return Promise.resolve(false);
  const token = flow.token();
  const seq = openSeq;
  return refreshBilling(true).then((v) => {
    if (v?.card_on_file === true) return false;   // publish() already sent card_added
    if (openSeq !== seq || flow.token() !== token) return false;   // reopened before the check came back: never cancel the new flow
    stopWatching();
    return flow.closed(token);
  }, () => false);
}
try {
  // closing the app with the form open and no card saved
  window.addEventListener("pagehide", () => { if (flow.isOpen() && current.card_on_file !== true) flow.closed(); });
  // back from finishing in the browser (desktop "Open in browser"): ask at once instead of waiting for the next tick
  document.addEventListener("visibilitychange", () => { if (flow.isOpen() && document.visibilityState === "visible") refreshBilling(true); });
} catch { /* no window (tests) */ }

// a model run ended (lib/modelRunEvents.js MODEL_RUN_ENDED): it may have used a free AI takeoff, so the Run models pill and
// menu ask again, fresh (QA 2026-12-15: "2 left" stayed after the server said 1 left)
try { window.addEventListener("otp:model-run-ended", () => { refreshBilling(true).catch(() => {}); }); } catch { /* no window (tests) */ }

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

/** What is left of the starter allowance (owner 2026-12-10; billing.starter from the platform): kind "pages" | "model_sheets" |
 *  "questions". 0 with a card on file (nothing needs it), when used up, outside the starter countries, or on an older platform. */
export const freeLeft = (billing, kind) => {
  if (billing?.card_on_file !== false) return 0;
  const n = billing?.starter?.[kind]?.left;
  return Number.isInteger(n) && n > 0 ? n : 0;
};

/** No card and nothing free left for this kind: the feature asks for a card (never while unknown). */
export const cardFor = (billing, kind) => needsCard(billing) && freeLeft(billing, kind) <= 0;

/** The line under "Drop your plans" and on a set the Plan Indexer has not read: what is read free, and when the Plan Indexer
 *  runs (free pages left with no card, a card on file, or a card needed). */
export function indexerNote(billing) {
  const local = tx("Sheet numbers, printed scales and page text are read free on this computer.");
  const pages = freeLeft(billing, "pages");
  if (pages > 0) return `${local} ${tx("Your first {{n}} Plan Indexer pages are free, no card needed.", { n: pages.toLocaleString() })}`;
  // the price of the read an upload starts, before anything is dropped (QA 2026-12-15: a 1-page upload was billed the $2.00
  // minimum and the drop screen named no price), from the platform's own Plan Indexer prices
  const rate = indexerRateWords(billing?.indexer);
  if (billing?.card_on_file === true) return `${local} ${rate ? tx("The Plan Indexer adds titles, scales and schedules: {{rate}}.", { rate }) : tx("The Plan Indexer adds titles, scales and schedules.")}`;
  if (billing?.card_on_file === false) return `${local} ${tx("The Plan Indexer starts once a card is on file.")}`;
  return local;
}

/** Anything of the starter allowance left (any kind). */
export const anyFree = (billing) => ["pages", "model_sheets", "questions"].some((k) => freeLeft(billing, k) > 0);

let watching = null;
function stopWatching() { if (watching) { clearInterval(watching); watching = null; } }
/** Ask the platform again every few seconds (fresh) until a card is on file, for up to `ms` (30 minutes). Running out only stops
 *  the asking: it is not "abandoned" (the form may still be open; leaving it is what says so). */
export function watchForCard(ms = 30 * 60_000) {
  const until = Date.now() + ms;
  if (watching) return;
  watching = setInterval(() => {
    if (Date.now() > until) { stopWatching(); return; }
    if (document.visibilityState === "hidden") return;
    refreshBilling(true).then((v) => { if (v.card_on_file !== false) stopWatching(); });
  }, 4_000);
}

/** "Add a card": the platform's card form (/ka/billing/?add_card=1) in the Marketplace pane, then watch for the card. Once it is
 *  saved the person comes back to this page; `retry` (a safe action) runs then, `resume` ({label, event, detail} or {label, run}: a paid action) is offered. */
export function openAddCard(from, { retry = null, resume = null } = {}) {
  let returnTo = "";
  try { returnTo = returnPath(window.location); } catch { /* no window (tests) */ }
  openSeq += 1;
  flow.open(from, { returnTo, retry, resume });
  openPortal(ADD_CARD_PAGE);
  watchForCard();
}
