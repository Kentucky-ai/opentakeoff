// One priced estimate, everywhere it is shown. The project page re-prices after every estimate edit (pages/ProjectDetail.jsx
// setPriced); the canvas top bar's Estimate tab (components/CanvasEstimateLink.jsx) used to price on its own, on a 30 s
// poll and after canvas saves only, so after an edit in the Estimate it showed the old total for seconds, or $0 until a
// reload (live test 2026-12-14). The page now publishes each priced result it shows and the tab takes that same result
// at once. Pure apart from the window event; pinned by scripts/test_priced_feed.mjs.
import { amountGaps, placeholderSummary } from "./estimateGrid.js";

export const PRICED_EVENT = "otp:estimate-priced";

/** Tell everything showing this project's estimate total: here is the priced estimate now on screen. `null`: the
 *  priced estimate on screen went stale (the estimate moved: a condition deleted on the canvas and sent, its undo, a
 *  Bring in, any write the page re-reads the model after). The page re-prices it when it has lines; when it has none
 *  (the last condition deleted) it never does, and a send made through the live queue fires no otp:estimate-changed, so
 *  the stale notice is what tells the tab to read the total again (R4: the top bar kept the old total after a delete). */
export function publishPriced(projectId, pricing, target = typeof window !== "undefined" ? window : null) {
  if (!projectId || !target?.dispatchEvent) return false;
  try { target.dispatchEvent(new CustomEvent(PRICED_EVENT, { detail: { projectId, pricing: pricing || null, stale: !pricing } })); return true; } catch { return false; }
}

/** Listen for priced estimates of one project; returns the unsubscribe. `fn(pricing)`, or `fn(null)` for a stale one. */
export function subscribePriced(projectId, fn, target = typeof window !== "undefined" ? window : null) {
  if (!target?.addEventListener) return () => {};
  const on = (e) => { const d = e?.detail; if ((d?.pricing || d?.stale) && (!d.projectId || d.projectId === projectId)) fn(d.pricing || null); };
  target.addEventListener(PRICED_EVENT, on);
  return () => target.removeEventListener(PRICED_EVENT, on);
}

/** What the Estimate tab needs of a priced estimate (the same figure the Bid total card prints). `needs`: the lines that
 *  leave the bid Not priced — $1 placeholders, and lines without a price or a quantity (lib/estimateGrid.js amountGaps),
 *  the card's own count — so the tab says "Not priced · draft $X" whenever the card does (R2). */
export function estimateChip(p) {
  const placeholders = placeholderSummary(p).count;
  const { noPrice, noQty, noOwner } = amountGaps(p?.lines || []);
  return { total: p?.totals?.bid_total, currency: p?.currency || "USD", placeholders, needs: placeholders + noPrice + noQty + noOwner,
    lines: (p?.lines || []).length };
}

/** What the tab's amount slot shows: { kind: "loading" | "none" | "empty" | "draft" | "total", total, currency }. "draft"
 *  is the Bid total card's Not priced, with the priced part as a draft figure; "loading" until the first priced result
 *  has arrived (R3: a figure is never shown before it is known). */
export function estimateTabShows(state) {
  if (!state) return { kind: "loading" };
  if (state.error) return { kind: "none" };
  if (!state.lines) return { kind: "empty" };
  return { kind: state.needs || state.placeholders ? "draft" : "total", total: state.total || 0, currency: state.currency || "USD" };
}

/** The Estimate tab's feed: its own reads of the total and the page's published results, the newest winning.
 *  `read()` → a priced estimate; `show(chip)` puts it on the tab. A published result is taken at once and drops any read
 *  in flight (it started before the edit); a stale notice drops it too and reads again once things settle (`wait` ms). */
export function tabFeed({ read, show, wait = 600, setTimer = setTimeout, clearTimer = clearTimeout }) {
  let seq = 0, live = true, timer = 0;
  const readNow = () => {
    const mine = ++seq;
    return Promise.resolve().then(read)
      .then((p) => { if (live && mine === seq) show(estimateChip(p)); })
      .catch(() => { if (live && mine === seq) show({ error: true }); });
  };
  const soon = () => { clearTimer(timer); timer = setTimer(readNow, wait); };
  return {
    readNow, soon,
    published(p) { if (!live) return; seq++; if (p) show(estimateChip(p)); else soon(); },
    stop() { live = false; clearTimer(timer); },
  };
}
