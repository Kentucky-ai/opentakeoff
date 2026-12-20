// Trades tester 2026-12-16: F-1 (a Flooring area, 731.59 sf) sat in Paint's package, so the server left it out of the bid
// ("Who supplies this is not set", no price), while the Estimate said "Every line has a quantity and a price" and
// "100% priced", and Readiness ticked "No unpriced or placeholder lines"; only a separate "1 blocking" said otherwise.
// A line left out of the bid because who supplies it is not set has no price: the % priced, the Bid total card, the
// Estimate tab and the readiness check count it as one, and say why ("1 line not in the bid: who supplies it is not set").
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { amountGapWords, amountGaps, lineAmountGap, needWords, pricedShare, pricedShareWords } from "../frontend/src/lib/estimateGrid.js";
import { bidTotalState, estimateNeeds, readinessChecks, readinessSummary, stageStatuses } from "../frontend/src/lib/projectWorkspace.js";
import { estimateChip, estimateTabShows } from "../frontend/src/lib/pricedFeed.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log("ok  " + name); };
const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");

// the tester's estimate: a priced paint line, and F-1 left out as the server prices it (package_cost_policy: unresolved)
const paint = { id: "1", line_key: "k1", item: "Paint", finish_tag: "P-1", role: "finish", unit: "sf", qty: 410, unit_price: 0.85, extended: 348.5, matched_by: "override" };
const f1 = { id: "2", line_key: "k2", item: "Fictional sheet vinyl", finish_tag: "F-1", role: "finish", unit: "sf", qty: 731.59,
  unit_price: null, extended: null, matched_by: "scope_unresolved", responsibility_pending: true, scope_ownership: "unresolved", work_package_id: "paint" };
const pricing = { lines: [paint, f1], totals: { cost: 348.5, bid_total: 420 } };
// the server's gate for it (proposal_export issue "responsibility")
const gate = { blockers: [{ key: "responsibility", severity: "block", label: "Who furnishes it", detail: "1 component has unresolved responsibility and is not in the priced total. Resolve their scope ownership before bidding.", fix: { tab: "estimate" } }], warnings: [] };

t("% priced counts a line left out of the bid as not priced, and says why", () => {
  const share = pricedShare(pricing.lines);
  assert.equal(share.total, 2);
  assert.equal(share.priced, 1);
  assert.equal(share.pct, 50, "never 100% with a line out of the bid");
  assert.equal(share.unresolved, 1);
  assert.equal(pricedShareWords(share), "50% priced · 1 line not in the bid: who supplies it is not set");
  assert.equal(pricedShare([paint]).pct, 100);
  assert.equal(pricedShare([paint]).unresolved, 0);
});

t("the Bid total card and the Estimate tab say Not priced, never 'Every line has a quantity and a price'", () => {
  assert.equal(lineAmountGap(f1), "no_owner");
  assert.deepEqual(amountGaps(pricing.lines), { noPrice: 0, noQty: 0, noOwner: 1 });
  assert.equal(needWords(0, 0, 1), "1 line not in the bid: who supplies it is not set");
  assert.equal(needWords(1, 0, 2), "1 line still needs a price · 2 lines not in the bid: who supplies them is not set");
  assert.equal(amountGapWords({ noOwner: 1 }), "1 line not in the bid: who supplies it is not set");
  const w = src("components/EstimateWorkbench.jsx");
  assert.match(w, /const needPriceN = placeholders\.count \+ gaps\.noPrice \+ gaps\.noQty \+ gaps\.noOwner;/);
  assert.match(w, /needWords\(needPriceN - gaps\.noQty - gaps\.noOwner, gaps\.noQty, gaps\.noOwner\)/);
  const chip = estimateChip(pricing);
  assert.equal(chip.needs, 1);
  assert.equal(estimateTabShows(chip).kind, "draft");
  const total = bidTotalState(pricing);
  assert.equal(total.noOwner, 1);
  assert.equal(total.state, "draft");
  assert.equal(total.priced, false);
  // the Overview's Estimate tile says why it reads Not priced
  assert.match(src("pages/project/HomeTab.jsx"), /total\?\.noOwner > 0 && notInBidWords\(total\.noOwner\)/);
});

t("Readiness: 'No unpriced or placeholder lines' is open, one blocking item, the same words as the Estimate", () => {
  const checks = readinessChecks({ project: {}, model: null, pricing, gate });
  const priced = checks.find((c) => c.id === "priced");
  assert.equal(priced.done, false);
  assert.equal(priced.blocking, true);
  assert.equal(priced.count, 1);
  assert.equal(priced.detail, "1 line not in the bid: who supplies it is not set");
  assert.deepEqual(priced.gate, ["responsibility"], "the server's item is this check, never a second blocker for the same line");
  assert.equal(checks.filter((c) => c.id === "gate:responsibility").length, 0);
  const sum = readinessSummary(checks);
  assert.equal(checks.filter((c) => !c.done && c.blocking).length, sum.blocking);
  // before the gate has answered it is open as well
  assert.equal(readinessChecks({ project: {}, model: null, pricing }).find((c) => c.id === "priced").done, false);
  // resolved: the line prices, and the check ticks
  const fixed = { ...pricing, lines: [paint, { ...f1, responsibility_pending: false, scope_ownership: "contractor", matched_by: "override", unit_price: 3.1, extended: 2267.93 }] };
  assert.equal(readinessChecks({ project: {}, model: null, pricing: fixed }).find((c) => c.id === "priced").done, true);
});

t("the Estimate stage's needs count holds it too", () => {
  assert.equal(estimateNeeds(pricing.lines), 1);
  assert.equal(stageStatuses({ pricing, checks: [] }).estimate.status, "needs");
  assert.equal(stageStatuses({ pricing, checks: [], flagged: new Set() }).estimate.count, 1);
});

console.log(`\n${pass} unresolved-line tests passed`);
