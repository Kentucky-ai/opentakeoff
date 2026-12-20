// The canvas top bar's Estimate total takes the priced estimate the Estimate panel shows, the moment it lands
// (live test 2026-12-14 #35: stale for seconds after an edit, $0 until a reload) — lib/pricedFeed.js.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { PRICED_EVENT, estimateChip, estimateTabShows, publishPriced, subscribePriced, tabFeed } from "../frontend/src/lib/pricedFeed.js";

const bus = new EventTarget();
const seen = [];
const off = subscribePriced("p1", (p) => seen.push(p), bus);
const priced = { currency: "USD", totals: { bid_total: 1234.5 }, lines: [{ id: "a", matched_by: "library", qty: 1, unit_price: 2, extended: 2 }, { id: "b", matched_by: "override", qty: 1, unit_price: 3, extended: 3 }] };
assert.equal(publishPriced("p1", priced, bus), true);
assert.equal(seen.length, 1, "the subscriber gets the published result synchronously, no poll, no timer");
assert.equal(seen[0], priced, "the same object the panel shows, never re-priced");
publishPriced("p2", { totals: { bid_total: 9 }, lines: [] }, bus);
assert.equal(seen.length, 1, "another project's estimate is not this tab's");
// R4: a cleared pricing (the estimate moved: a condition deleted and sent, its undo) is published as stale, so the tab
// reads the total again even when the page never re-prices (no lines left) or the send went through the live queue
assert.equal(publishPriced("p1", null, bus), true);
assert.equal(seen.length, 2);
assert.equal(seen[1], null, "the subscriber hears the stale notice as null");
off();
publishPriced("p1", priced, bus);
assert.equal(seen.length, 2, "unsubscribed");

assert.deepEqual(estimateChip(priced), { total: 1234.5, currency: "USD", placeholders: 0, needs: 0, lines: 2 });
assert.equal(estimateChip({ totals: { bid_total: 3 }, lines: [{ matched_by: "stub" }] }).placeholders, 1, "a $1 placeholder still reads not priced");
assert.equal(PRICED_EVENT, "otp:estimate-priced");

// wiring: the project page publishes every priced result it accepts, and the tab listens to it
const detail = readFileSync(new URL("../frontend/src/pages/ProjectDetail.jsx", import.meta.url), "utf8");
assert.match(detail, /setPricedState\(value\); publishPriced\(projectIdRef\.current, value\);/, "ProjectDetail.setPriced publishes what it shows, a cleared one too");
const tab = readFileSync(new URL("../frontend/src/components/CanvasEstimateLink.jsx", import.meta.url), "utf8");
assert.match(tab, /subscribePriced\(projectId,/, "the Estimate tab takes the published result");
assert.match(tab, /subscribePriced\(projectId, feed\.published\)/, "through the feed, which drops a read already in flight");
assert.match(tab, /window\.addEventListener\("otp:estimate-changed", changed\)/);
// R2: while a line still needs a price or a quantity the Bid total card reads "Not priced · draft $X"; the top bar showed
// the plain total. The chip carries the card's own count (placeholders + lines without a price or a quantity).
{
  const lines = [{ id: "a", qty: 10, unit_price: 2, extended: 20, matched_by: "library" },
    { id: "b", qty: 0, unit_price: 3, extended: 0, matched_by: "library" },
    { id: "c", qty: 5, unit_price: null, extended: null }];
  const chip = estimateChip({ currency: "USD", totals: { bid_total: 26 }, lines });
  assert.equal(chip.needs, 2, "a line at 0 and a line without a price");
  assert.deepEqual(estimateTabShows(chip), { kind: "draft", total: 26, currency: "USD" });
  assert.equal(estimateTabShows(estimateChip({ totals: { bid_total: 20 }, lines: [lines[0]] })).kind, "total");
  assert.equal(estimateTabShows(estimateChip({ totals: { bid_total: 3 }, lines: [{ matched_by: "stub", qty: 1, unit_price: 1, extended: 1 }] })).kind, "draft", "a $1 placeholder too");
  assert.equal(estimateTabShows(estimateChip({ no_estimate: true, lines: [], totals: null })).kind, "empty");
  assert.equal(estimateTabShows(null).kind, "loading", "R3: nothing read yet is loading, never a figure");
  assert.equal(estimateTabShows({ error: true }).kind, "none");
  // tester 2026-12-15: the tab's text ran together as "Not priceddraft $X" (the " · " was CSS only) and was cut to
  // "Not priced · draft…" at 1440 px. The separator is in the words, in every language, and the tab says it short
  // ("Not priced · $X"), the whole of it ("Not priced · draft $X") in its title.
  assert.match(tab, /shows\.kind === "draft" \? <><span className="cv-est-long"><Tx k=\{"Not priced<0> · <1\/><\/0>"\}/, "the tab says it short, the separator in the text (a bare amount at 1024 px: test_estimate_tab_compact.mjs)");
  assert.match(tab, /warn \? tx\("Not priced · draft \{\{amount\}\}", \{ amount \}\)/, "and all of it in the title");
  assert.match(tab, /data-warn=\{warn \? "" : undefined\}/);
  const canvasCss = readFileSync(new URL("../frontend/src/styles/canvas.css", import.meta.url), "utf8");
  assert.doesNotMatch(canvasCss, /\.cv-est-draft::before/, "no separator drawn by CSS alone");
  assert.match(canvasCss, /\.cv-tabs:has\(\.cv-tab-est\[data-state="draft"\]\) \.cv-tab-label \{ width: auto;/, "the tab words give the amount room");
  const { readdirSync } = await import("node:fs");
  const dir = new URL("../frontend/src/locales/", import.meta.url);
  for (const f of readdirSync(dir).filter((x) => x.endsWith(".json"))) {
    const cat = JSON.parse(readFileSync(new URL(f, dir), "utf8"));
    const short = cat["Not priced<0> · <1/></0>"], long = cat["Not priced · draft {{amount}}"];
    assert.ok(short && long, `${f}: the tab's words are translated`);
    const text = short.replace(/<1\/>/g, "$9").replace(/<\/?\d+>/g, "");
    assert.match(text, /\S\s+·\s+\$9$/, `${f}: "${text}" keeps a real separator before the amount`);
    assert.ok(long.includes("{{amount}}"), f);
  }
  // the card: the draft figure on its own small line, never run into the words ("Not priceddraft$X")
  const card = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
  assert.match(card, /<small className="es2-total-draft" \/>/);
  assert.match(card, /es2-total-v\$\{totalShows === "draft" \? " is-unpriced" : ""\}/);
  const css = readFileSync(new URL("../frontend/src/pages/project/workspace.css", import.meta.url), "utf8");
  assert.match(css, /\.es2-total-v \.es2-total-draft \{ display: block;/);
  assert.match(css, /\.es2-total-v\.is-unpriced \{ color: var\(--set-needs\); \}/);
}
// R3: every load flashed $0.00 for half a second before the real total. The card and the tab show a loading state
// until the priced result for the model on screen has arrived.
{
  const { bidTotalShows } = await import("../frontend/src/lib/estimateGrid.js");
  assert.equal(bidTotalShows({ rows: 0, hasRows: true, current: false }), "loading", "the model has lines, no priced result yet");
  assert.equal(bidTotalShows({ rows: 0, pricedBusy: true }), "loading", "a pricing in flight");
  assert.equal(bidTotalShows({ rows: 3, current: false }), "loading", "stale figures are not the total");
  assert.equal(bidTotalShows({ rows: 0, hasRows: false, current: false }), "empty", "nothing to price: $0.00 and Nothing measured yet");
  assert.equal(bidTotalShows({ rows: 3, current: false, priceError: "boom" }), "total", "a failed pricing shows its error, not a spinner");
  assert.equal(bidTotalShows({ rows: 3, current: true, needs: 1 }), "draft");
  assert.equal(bidTotalShows({ rows: 3, current: true }), "total");
  const card = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
  assert.match(card, /const totalShows = bidTotalShows\(\{ rows: view\.rows\.length, needs: needPriceN, current: !!priced, pricedBusy, priceError, hasRows: hasEstimateRows\(model\) \}\)/);
  assert.match(card, /totalShows === "loading" \? <b className="es2-total-v" role="status" aria-busy="true"/);
  assert.doesNotMatch(card, /\{!view\.rows\.length \? money\(0\)/, "the $0.00 is only for an estimate with nothing in it");
  assert.match(tab, /shows\.kind === "loading" \? <span className="skeleton cv-est-skel"/);
}
// R4 (tester): after deleting a condition the top bar kept the old total until a reload while the Estimate was right.
// The tab's feed, driven by hand: a delete sent from the Estimate (live queue: no otp:estimate-changed) that leaves the
// estimate with no lines (so the page never re-prices) reaches the tab only as the page's stale notice.
{
  const timers = [];
  const server = { p: { currency: "USD", totals: { bid_total: 500 }, lines: [{ id: "a", qty: 1, unit_price: 500, extended: 500, matched_by: "library" }] } };
  const shown = [];
  let release = null;
  const feed = tabFeed({ read: () => server.p, show: (c) => shown.push(c), setTimer: (fn) => { timers.push(fn); return timers.length; }, clearTimer: (i) => { if (i) timers[i - 1] = null; } });
  const flush = () => new Promise((r) => setTimeout(r, 0));
  await feed.readNow(); await flush();
  assert.equal(shown.at(-1).total, 500);
  // the condition is deleted and its removal sent: nothing lands on the tab by itself
  server.p = { no_estimate: false, currency: "USD", totals: { bid_total: 0 }, lines: [] };
  const off2 = subscribePriced("p9", feed.published, bus);
  publishPriced("p9", null, bus);   // the page cleared its priced estimate (setPriced(null)) after the send
  assert.equal(shown.length, 1, "the stale notice does not show a figure itself");
  assert.equal(timers.filter(Boolean).length, 1, "it reads again once things settle");
  timers.filter(Boolean).at(-1)(); await flush();
  assert.equal(estimateTabShows(shown.at(-1)).kind, "empty", "the tab follows the delete: no lines yet");
  // undo: the page re-prices and publishes; a read already in flight (started before) never lands over it
  server.p = { currency: "USD", totals: { bid_total: 500 }, lines: [{ id: "a", qty: 1, unit_price: 500, extended: 500, matched_by: "library" }] };
  const slow = tabFeed({ read: () => new Promise((r) => { release = r; }), show: (c) => shown.push(c), setTimer: () => 0, clearTimer: () => {} });
  const inflight = slow.readNow(); await flush();
  slow.published(server.p);
  assert.equal(shown.at(-1).total, 500, "the published result shows at once");
  release({ currency: "USD", totals: { bid_total: 0 }, lines: [] }); await inflight;
  assert.equal(shown.at(-1).total, 500, "the older read is dropped");
  off2(); feed.stop(); slow.stop();
}
// tester 2026-12-15: after a delete and its Undo on the canvas, the top bar and the Estimate kept the post-delete total.
// A canvas send answers with the estimate it left, priced (backend _priced_after_send); api.js hands that to the
// otp:estimate-changed it fires, and the tab takes it at once instead of reading again after a settle.
{
  const { estimateMovedDetail } = await import("../frontend/src/api.js");
  const pricedNow = { currency: "USD", totals: { bid_total: 1729.62 }, lines: [{ id: "a", qty: 220, unit_price: 4, extended: 880, matched_by: "library" }] };
  assert.deepEqual(estimateMovedDetail("p1", { ok: true, committed: [], priced: pricedNow, model_rev: 7 }),
    { projectId: "p1", source: "canvas", priced: pricedNow, modelRev: 7 });
  assert.deepEqual(estimateMovedDetail("p1", { ok: true }), { projectId: "p1", source: "canvas" }, "an autosave carries no priced estimate");
  assert.deepEqual(estimateMovedDetail("p1", undefined), { projectId: "p1", source: "canvas" });
  const api = readFileSync(new URL("../frontend/src/api.js", import.meta.url), "utf8");
  assert.match(api, /new CustomEvent\("otp:estimate-changed", \{ detail: estimateMovedDetail\(projectId, out\) \}\)/);
  assert.match(tab, /if \(e\.detail\?\.priced\) feed\.published\(e\.detail\.priced\);\s*else feed\.soon\(\);/, "the tab takes a send's priced result at once");
  const shown = [];
  const timers = [];
  const feed = tabFeed({ read: () => ({ currency: "USD", totals: { bid_total: 1288.11 }, lines: [{ id: "a" }] }), show: (c) => shown.push(c), setTimer: (fn) => { timers.push(fn); return timers.length; }, clearTimer: () => {} });
  feed.soon();   // the autosave just before the send asked for a read
  feed.published(estimateMovedDetail("p1", { priced: pricedNow }).priced);
  assert.equal(shown.at(-1).total, 1729.62, "the send's total shows at once, no settle");
  feed.stop();
}
console.log("priced feed: ok");
