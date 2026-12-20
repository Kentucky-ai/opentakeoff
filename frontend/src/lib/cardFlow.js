// The "Add a card" round trip, as pure state (no React, no fetch, no window): scripts/test_card_flow.mjs runs it under Node.
//
// Friction fix (analytics 2026-12-05..09: 0 of 16 people who met a paywall added a card): "Add a card" went to the platform's
// Billing page, which asked for a second "Add card" click before Stripe's form. The app now opens the form itself
// (ADD_CARD_PAGE: /ka/billing/?add_card=1, the platform opens the card form at once), and once the card is saved it brings the
// person back to the app page they were on and picks up what they were blocked on:
//   retry   a safe action (asking Kentucky AI again, re-reading a status): run at once on the way back;
//   resume  a paid action (running a model): never re-run on its own; offered as a one-click button ("Run HVAC now").
//
// Analytics (lib/track.js): card_form_opened {from} when the form opens; card_added {from} when the app learns the card was
// saved (whether or not the form was opened from here: "elsewhere"); card_form_abandoned {from} only when the form was closed
// without a card being saved (the person left the Billing pane or closed the app), never on a timer.

export const ADD_CARD_PAGE = "/ka/billing/?add_card=1";
const PLACE = /^[a-z_]{1,24}$/;

/** A place a click came from, or "other" (a click handler passes its event, not a place). */
export const placeOf = (from) => (typeof from === "string" && PLACE.test(from) ? from : "other");

/** An app page to come back to: a same-app path ("/projects/p1/canvas?sheet=A1#estimate"), never the Marketplace pane itself,
 *  another site or a protocol-relative address. "" when there is none. */
export function returnPath(loc) {
  if (!loc || typeof loc !== "object") return "";
  const path = String(loc.pathname || "");
  if (!path.startsWith("/") || path.startsWith("//") || path.includes("\\")) return "";
  if (path === "/marketplace" || path.startsWith("/marketplace/")) return "";
  const search = String(loc.search || "");
  const hash = String(loc.hash || "");
  const out = `${path}${search.startsWith("?") ? search : ""}${hash.startsWith("#") ? hash : ""}`;
  return /[\u0000-\u001f]/.test(out) ? "" : out;
}

/** Whether `resume` is a valid paid-action resume descriptor: either a mount-safe custom event ({label, event, detail})
 *  or a callback ({label, run}). Never run automatically when a card is saved — only when the person clicks the button. */
export const isResume = (r) => !!(r && typeof r === "object" && ((typeof r.event === "string" && r.event.length > 0) || typeof r.run === "function"));

/** Trigger a resume descriptor when the person explicitly clicks the toast button. Mount-safe `{event, detail}` dispatches
 *  a CustomEvent on `target` (default: window) so the freshly mounted panel handles it instead of a stale unmounted hook closure. */
export function dispatchResume(resume, target = globalThis.window) {
  if (!isResume(resume)) return false;
  if (typeof resume.event === "string" && resume.event) {
    if (!target || typeof target.dispatchEvent !== "function") return false;
    const Ev = target.CustomEvent || globalThis.CustomEvent;
    target.dispatchEvent(new Ev(resume.event, { detail: resume.detail || {}, cancelable: true }));
    return true;
  }
  resume.run();
  return true;
}

/** One card-form round trip. `track(name, props)` is lib/track.js (injected so this stays pure). */
export function createCardFlow(track = () => {}) {
  let form = null;          // { id, from, returnTo, retry, resume } while the form is open
  let nextId = 0;           // monotonic token for each open round trip (guards async leave-then-reopen)
  let addedSent = false;    // card_added is one event per card, whatever path learned of it
  const send = (name, props) => { try { track(name, props); } catch { /* analytics never breaks the flow */ } };
  return {
    /** The form opened from `from`. Opening it again while it is open keeps the first place and return path. */
    open(from, { returnTo = "", retry = null, resume = null } = {}) {
      const where = placeOf(from);
      if (form) {
        if (typeof retry === "function") form.retry = retry;
        if (isResume(resume)) form.resume = resume;
        return false;
      }
      form = { id: ++nextId, from: where, returnTo: typeof returnTo === "string" ? returnTo : "", retry: typeof retry === "function" ? retry : null,
        resume: isResume(resume) ? resume : null };
      addedSent = false;
      send("card_form_opened", { from: where });
      return true;
    },
    isOpen: () => !!form,
    token: () => form?.id || 0,
    from: () => form?.from || null,
    /** The app learned a card is on file now (it was not before). Returns where to go back to and what to pick up. */
    cardSaved() {
      const was = form;
      form = null;
      if (!addedSent) { addedSent = true; send("card_added", { from: was ? was.from : "elsewhere" }); }
      return { returnTo: was?.returnTo || "", retry: was?.retry || null, resume: was?.resume || null };
    },
    /** The form was closed with no card saved (left the pane, closed the app). Sends card_form_abandoned once.
     *  When `expectedToken` is given, ignores stale closes from an earlier open round trip. */
    closed(expectedToken) {
      if (!form) return false;
      if (expectedToken !== undefined && form.id !== expectedToken) return false;
      const { from } = form;
      form = null;
      send("card_form_abandoned", { from });
      return true;
    },
  };
}
