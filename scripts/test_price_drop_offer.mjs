// node scripts/test_price_drop_offer.mjs — "Drop your price list while I read" (lib/priceDropOffer.js): the wait while a
// plan set is read is when the price list comes in, so it is offered only while the plans are being read, to a person who
// can change the Library, and it opens the Library's own drop over the canvas (no second importer). The review that
// survives a reload: scripts/test_library_drop_review_kept.mjs; in the app: e2e/price-drop-while-reading.mjs.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { PRICE_OFFER_ATTR, PRICE_OFFER_BUTTON, guideOffersPriceDrop, offersPriceDrop, priceDropKept } from "../frontend/src/lib/priceDropOffer.js";
import { planIndexStatus } from "../frontend/src/lib/planIndexStatus.js";

let n = 0;
const files = [{ name: "A101.pdf", pages: 12 }];
const index = (state, extra = {}) => ({ state, files, pages_total: 12, pages_read: state === "ready" ? 12 : 3, ...extra });
const status = (i) => planIndexStatus(i);

// 1. shown while the plans are being read (the Plan Indexer, or the free reader on this computer), to a Library editor
assert.equal(offersPriceDrop({ status: status(index("indexing", { progress: { stage: "indexer", step: "drawings" } })), canEdit: true }), true); n++;
assert.equal(offersPriceDrop({ status: status(index("indexing", { progress: { stage: "pages", done: 3, total: 12 } })), canEdit: true }), true); n++;
assert.equal(offersPriceDrop({ status: status(index("stale")), canEdit: true }), true, "a set read again after an upload"); n++;

// 2. hidden otherwise: read, stopped, failed, locked, nothing uploaded, no status yet
for (const st of ["ready", "stopped", "error", "unavailable", "reconnecting"]) {
  assert.equal(offersPriceDrop({ status: status(index(st)), canEdit: true }), false, st); n++;
}
assert.equal(offersPriceDrop({ status: status({ state: "locked", locked: { code: "paid_feature_locked" }, files }), canEdit: true }), false, "locked"); n++;
assert.equal(offersPriceDrop({ status: status({ state: "empty" }), canEdit: true }), false, "no plans"); n++;
assert.equal(offersPriceDrop({ status: null, canEdit: true }), false); n++;
assert.equal(offersPriceDrop(), false); n++;
// …to a person who cannot change the Library, or before that is known; and while the dialog is already open
const busy = status(index("indexing", { progress: { stage: "indexer", step: "drawings" } }));
assert.equal(offersPriceDrop({ status: busy, canEdit: false }), false, "a member cannot import prices"); n++;
assert.equal(offersPriceDrop({ status: busy, canEdit: null }), false, "not known yet"); n++;
assert.equal(offersPriceDrop({ status: busy, canEdit: true, open: true }), false, "the dialog is open"); n++;

// 3. the dialog's open state is this tab's, per project: a reload reopens it over the same canvas only
const mem = () => { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) }; };
const s = mem();
assert.equal(priceDropKept.get(s, "p1"), false); n++;
priceDropKept.set(s, "p1");
assert.equal(priceDropKept.get(s, "p1"), true); n++;
assert.equal(priceDropKept.get(s, "p2"), false, "another project's canvas does not open it"); n++;
priceDropKept.set(s, null);
assert.equal(priceDropKept.get(s, "p1"), false, "closed: a reload does not reopen it"); n++;
const blocked = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("blocked"); }, removeItem: () => { throw new Error("blocked"); } };
assert.equal(priceDropKept.get(blocked, "p1"), false); priceDropKept.set(blocked, "p1"); n++;

// 4. where it is offered: the canvas computes the rule once and the reading bar, the reading screen and Foreman read it
const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const canvas = src("pages/TakeoffCanvas.jsx");
assert.match(canvas, /const priceOffer = !readOnly && offersPriceDrop\(\{ status: indexStatus, canEdit: priceCanEdit, open: priceDropOpen \}\);/); n++;
assert.match(canvas, /data-price-offer=\{priceOffer \? "" : undefined\}/); n++;
assert.equal(PRICE_OFFER_ATTR, "data-price-offer"); n++;
assert.equal((canvas.match(/<PlanIndexProgress index=\{planIndex\} strip quietWhenReady onOpen=\{\(\) => setView\("gallery"\)\} priceOffer=\{priceOffer\} \/>/g) || []).length, 2, "both reading-bar places"); n++;
assert.match(canvas, /<IndexingStage [^\n]*priceOffer=\{priceOffer\}/); n++;
assert.match(canvas, /<PriceDropHost projectId=\{id\} onCanEdit=\{setPriceCanEdit\} onOpenChange=\{setPriceDropOpen\} \/>/); n++;
const bar = src("components/PlanIndexProgress.jsx");
assert.equal((bar.match(/<PriceDropOffer show=\{priceOffer && status\.busy\}/g) || []).length, 2, "the strip and the compact line"); n++;
assert.match(bar, /onClick=\{openPriceDrop\}[^>]*>\{tx\("Drop your price list while I read"\)\}/); n++;
assert.match(src("components/IndexingStage.jsx"), /<PriceDropOffer show=\{priceOffer && focus\.reading\} \/>/); n++;
const guide = src("guide/GuideHost.jsx");
assert.match(guide, /if \(\(!step\.kind \|\| step\.kind === "say"\) && away !== "chip" && guideOffersPriceDrop\(\)\) actions\.push\(\{ label: tx\("Drop your price list while I read"\), onClick: openPriceDrop \}\)/, "Foreman's card, never on a step with its own panel"); n++;
assert.match(guide, /const prices = guideOffersPriceDrop\(\) \? \{ later: tx\("Drop your price list while I read"\), onLater: openPriceDrop \}/, "Foreman's chip"); n++;
assert.doesNotMatch(guide, /PRICE_OFFER_ATTR/, "Foreman reads the offer through guideOffersPriceDrop only"); n++;

// 4b. once across Foreman and the page (retest H1: it showed on the chip and on the reading panel while reading): the
// reading panel or bar owns the button while one of its own is on screen; Foreman offers it only when none is
assert.equal(PRICE_OFFER_BUTTON, "[data-price-drop-offer]"); n++;
assert.match(bar, /data-price-drop-offer=""/, "the page's button carries the mark"); n++;
const el = (w, inGuide = false) => ({ closest: (q) => (q === "[data-guide-layer]" && inGuide ? {} : null), getBoundingClientRect: () => ({ width: w, height: w ? 28 : 0 }) });
const doc = (offered, buttons) => ({
  querySelector: (q) => (q === `.cv-root[${PRICE_OFFER_ATTR}]` && offered ? {} : null),
  querySelectorAll: (q) => (q === PRICE_OFFER_BUTTON ? buttons : []),
});
assert.equal(guideOffersPriceDrop(doc(true, [])), true, "no reading panel on screen: Foreman offers it"); n++;
assert.equal(guideOffersPriceDrop(doc(true, [el(220)])), false, "the reading panel shows it: Foreman leaves it to the panel"); n++;
assert.equal(guideOffersPriceDrop(doc(true, [el(0)])), true, "a hidden panel button does not count"); n++;
assert.equal(guideOffersPriceDrop(doc(true, [el(220, true)])), true, "Foreman's own button does not count"); n++;
assert.equal(guideOffersPriceDrop(doc(false, [])), false, "not offered: neither"); n++;
assert.equal(guideOffersPriceDrop(null), false); n++;

// 5. the dialog is the Library's own drop: its flow and its view, no upload or reading of its own
const dialog = src("components/PriceDropDialog.jsx");
assert.match(dialog, /import LibraryDrop, \{ useDropFlow \} from "\.\/library\/LibraryDrop\.jsx";/); n++;
assert.match(dialog, /const flow = useDropFlow\(/); n++;
assert.match(dialog, /<LibraryDrop flow=\{flow\} layout="flow"/); n++;
assert.doesNotMatch(dialog, /libraryIntakeUpload|libraryDrop\(|libraryDropAccept|costbookPut|libraryDropRows/, "no importer of its own"); n++;
// labor rates are offered: the dialog never prices a condition or an estimate line with them
assert.deepEqual([...new Set(dialog.match(/\bapi\.\w+\(/g))].sort(), ["api.getSettings(", "api.library("], "it only asks who can edit, and the currency"); n++;
assert.doesNotMatch(dialog, /labor_item_id|laborItemFor|labor_classes/); n++;

console.log(`price drop offer: ${n} checks passed`);
