// "Drop your price list while I read": the wait while a plan set is read is the time to bring the prices in, so the price
// import is not a separate trip to the Library after measuring (TTV walk 2026-12-15: about 20 s, and a second drop when the
// half-done review was lost on a reload). While the plans are read, the canvas's reading bar (PlanIndexProgress strip and
// compact line), the reading screen's card (IndexingStage) and Foreman's card and chip offer it; it opens the Library's own
// drop (components/library/LibraryDrop.jsx useDropFlow, backend/library_drop.py) in a dialog over the canvas
// (components/PriceDropDialog.jsx). One importer: nothing here reads a file.
// Pure apart from the event and the storage it is handed: scripts/test_price_drop_offer.mjs pins it.

export const PRICE_DROP_OPEN = "ot:price-drop-open";
// the canvas root carries this attribute while the offer stands, so Foreman (guide/GuideHost.jsx) reads the same rule
export const PRICE_OFFER_ATTR = "data-price-offer";

/** Whether the price-list drop is offered: only while the plans are being read (planIndexStatus busy), to a person who
 *  can change the company Library (library can_edit: a member cannot import prices), and not while the drop dialog is
 *  already open. Hidden once the set is read, stopped, failed or locked, and while can_edit is not known yet. */
export function offersPriceDrop({ status = null, canEdit = false, open = false } = {}) {
  return !!status?.busy && !status?.locked && !status?.stopped && canEdit === true && !open;
}

/** The page's own offer button (components/PlanIndexProgress.jsx PriceDropOffer: the reading screen's card, the reading bar). */
export const PRICE_OFFER_BUTTON = "[data-price-drop-offer]";

/** Whether Foreman (his card's actions, his folded chip) offers the drop: while the canvas offers it, and only when no
 *  offer of the page's own is on screen. The reading panel owns the button while it shows it: the guide's copy made it
 *  show twice, on the chip and on the panel (retest H1). `doc` is the document (a stand-in in the tests). */
export function guideOffersPriceDrop(doc = globalThis.document) {
  try {
    if (!doc?.querySelector(`.cv-root[${PRICE_OFFER_ATTR}]`)) return false;
    for (const b of doc.querySelectorAll(PRICE_OFFER_BUTTON)) {
      if (b.closest?.("[data-guide-layer]")) continue;
      const r = b.getBoundingClientRect?.();
      if (r && r.width > 0 && r.height > 0) return false;
    }
    return true;
  } catch { return false; }
}

/** Open the drop dialog over the canvas (PriceDropDialog listens). */
export function openPriceDrop() {
  try { globalThis.dispatchEvent?.(new CustomEvent(PRICE_DROP_OPEN)); } catch { /* no window (tests) */ }
}

// Price lists dropped somewhere else (the blank canvas, live test r30 item 15) wait here for the drop dialog: it starts
// reading them as it opens, the same as dropping them on it. Held for this page only.
let held = [];
export function holdPriceFiles(files) { held = Array.from(files || []).filter(Boolean); }
export function takeHeldPriceFiles() { const out = held; held = []; return out; }
/** Hand price lists to the drop dialog and open it. */
export function sendToPriceDrop(files) { holdPriceFiles(files); openPriceDrop(); }

// The dialog stays open across a reload: this tab's sessionStorage names the project it was open on, so a reload in the
// middle of the review opens it again over the same canvas (the review itself comes back from the drop flow).
const OPEN_KEY = "ot.priceDrop.open";
export const priceDropKept = {
  get(store, projectId) {
    try { return !!projectId && store?.getItem(OPEN_KEY) === String(projectId); } catch { return false; }
  },
  set(store, projectId) {
    try { if (projectId) store?.setItem(OPEN_KEY, String(projectId)); else store?.removeItem(OPEN_KEY); } catch { /* storage blocked */ }
  },
};
