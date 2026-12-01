// Every number the Estimate prints reconciles, to the cent, and checks by hand (fix round F1 after the 2026-10-31
// end-to-end review; per-line pricing, e2e round 4): a line = its printed quantity × its unit cost at full precision, rounded once (the printed unit cost is display only); a group =
// Σ its lines; Material / Labor / Other = Σ line costs (handling is a markup step, never folded into Material); a line
// sells at its cost × (1 + handling) ÷ (1 − margin), to the cent, and a margin sells for the sum of its lines; every
// other markup is its rate × the printed base beside it; Markups = Σ markup steps; Material + Labor + Other + Markups =
// the Bid total; and the markup table's running total ends on exactly that Bid total. The drawer shows the engine's
// own figures — it never reads the client document's rows, and no step carries a "rounding, as on the proposal" cent.
// The fixture is the reviewer's roofing + electrical bid as backend pricing.price_model prices it
// (backend/tests/test_proposal_reconciliation.py builds the same model; backend/tests/test_screen_pennies.py runs this
// drawer code on 40 more estimates the real engine prices and checks them against hand arithmetic and the PDF).
import assert from "node:assert/strict";
import { addLineAmount, costTiles, rateText, ratePlaces, reconcileEstimate, shownLine, shownQty, toCents } from "../frontend/src/lib/estimateGrid.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log("ok  " + name); };

const e2e = {"lines": [{"id": "L1", "item": "Fictional TPO membrane 60 mil", "role": "finish", "unit": "sf", "qty": 5661.15, "unit_price": 1.85, "extended": 10473.13, "sell": 15260.85, "cost_category": "material", "finish_tag": "R-100"}, {"id": "L2", "item": "Fictional TPO membrane 60 mil", "role": "labor", "unit": "sf", "qty": 5146.5, "unit_price": 1.1, "extended": 5661.15, "sell": 8087.36, "cost_category": "labor", "finish_tag": "R-100"}, {"id": "L3", "item": "Fictional duplex receptacle 20A", "role": "finish", "unit": "ea", "qty": 5.0, "unit_price": 4.1, "extended": 20.5, "sell": 29.87, "cost_category": "material", "finish_tag": "E-100"}, {"id": "L4", "item": "Fictional duplex receptacle 20A", "role": "labor", "unit": "ea", "qty": 5.0, "unit_price": 31.5, "extended": 157.5, "sell": 225.0, "cost_category": "labor", "finish_tag": "E-100"}, {"id": "L5", "item": "Fictional EMT conduit 3/4in", "role": "finish", "unit": "lf", "qty": 101.71, "unit_price": 1.35, "extended": 137.31, "sell": 200.08, "cost_category": "material", "finish_tag": "E-200"}, {"id": "L6", "item": "Fictional EMT conduit 3/4in", "role": "labor", "unit": "lf", "qty": 96.87, "unit_price": 4.2, "extended": 406.85, "sell": 581.21, "cost_category": "labor", "finish_tag": "E-200"}],
  "totals": {"labor_cost": 6225.5, "material_cost": 10630.94, "hard_material_cost": 10843.56, "labor_margin_pct": 30.0, "material_margin_pct": 30.0, "labor_bid": 8893.57, "hard_material_bid": 15490.8, "material_bid": 15490.8, "tax_rate_pct": 6.0, "tax": 929.45, "freight_rate_pct": 2.0, "freight": 212.62, "overhead": 0.0, "contingency": 0.0, "bond": 0.0, "round_to": 0.0, "rounding_adj": 0.0, "cost": 17069.06, "bid_total": 25313.82, "travel_cost": 0.0, "by_category": {"labor": 6225.5, "material": 10630.94, "equipment": 0.0, "subcontract": 0.0, "other": 0.0, "travel": 0.0}, "pricing_engine": "legacy", "rounding": "per_line"}};
const cents = (v) => Math.round(v * 100);
const sum = (xs) => xs.reduce((n, x) => n + cents(x), 0);
// a percentage row's printed rate on its printed base, to the cent, half up
const figuredCents = (r) => Math.round(cents(r.base) * r.rate / 100 + 1e-9);
// a line's selling price by hand: cost × (1 + handling) ÷ (1 − margin), to the cent
const sellCents = (cost, handling, margin) => Math.round(cents(cost) * (1 + handling / 100) / (1 - margin / 100) + 1e-9);

t("the reviewer's bid: lines are qty × unit as printed, each line sells at its cost marked up, every step checks by hand", () => {
  const r = reconcileEstimate(e2e, { profit_pct: 0 });
  for (const l of e2e.lines) {
    const s = r.lines.get(l.id);
    assert.equal(cents(s.amount), Math.round(s.qty * 100 * s.rate * 10000 / 10000), `${l.id} ${s.qty} × ${s.rate}`);
    assert.equal(s.amount, l.extended);
    // the engine's selling price for the line is the contractor's own: labor ÷ 0.7, material × 1.02 ÷ 0.7
    assert.equal(cents(l.sell), l.role === "labor" ? sellCents(l.extended, 0, 30) : sellCents(l.extended, 2, 30), `${l.id} sells`);
  }
  assert.equal(r.material, 10630.94, "Material is the material lines, without the 2% handling");
  assert.equal(r.labor, 6225.5);
  assert.equal(r.other, 0);
  assert.equal(r.direct, 16856.44);
  assert.equal(r.total, 25313.82);
  assert.equal(cents(r.markups), sum(r.rows.map((x) => x.amount)), "Markups = Σ markup steps");
  assert.equal(cents(r.material) + cents(r.labor) + cents(r.other) + cents(r.markups), cents(r.total));
  assert.equal(r.rows.at(-1).running, 25313.82, "the running total ends on the Bid total");
  const by = Object.fromEntries(r.rows.map((x) => [x.id, x]));
  assert.equal(by.freight.amount, 212.62, "handling: 2% of $10,630.94 material, inside the markups");
  assert.ok(!r.rows.some((x) => x.id === "cents" || x.settle), "nothing to settle: the steps add up to the bid");
  assert.ok(!r.rows.some((x) => "toDocument" in x), "no step carries a cent moved from the proposal");
  // a margin sells for the sum of its lines' selling prices (the Labor / Materials rows on the proposal)
  assert.equal(cents(by.labor_margin.sells), sum(e2e.lines.filter((l) => l.role === "labor").map((l) => l.sell)));
  assert.equal(by.labor_margin.sells, 8893.57);
  assert.equal(cents(by.material_margin.sells), sum(e2e.lines.filter((l) => l.role !== "labor").map((l) => l.sell)));
  assert.equal(by.material_margin.base, 10843.56, "material $10,630.94 + its $212.62 handling");
  assert.equal(by.tax.base, by.material_margin.sells, "tax on the material sell printed above it");
  assert.equal(cents(by.tax.amount), figuredCents(by.tax), "6% of $15,490.80 = $929.448 → $929.45");
  // the footer reads the same figures
  const tiles = costTiles(e2e, { profit_pct: 0 });
  assert.deepEqual([tiles.material, tiles.labor, tiles.other, tiles.markups, tiles.total], [r.material, r.labor, r.other, r.markups, r.total]);
});

t("printed figures: exact cents math, 2–4 decimals on a unit cost", () => {
  assert.equal(shownQty(5661.1523), 5661.15);
  assert.equal(rateText(1.85), "1.85");
  assert.equal(rateText(0.125), "0.125");
  assert.equal(rateText(1.103333), "1.1033");
  assert.equal(ratePlaces(31.5), 2);
  // the amount is the printed quantity x the rate at full precision (not the 1.1033 the cell prints), rounded once (sweep 09)
  assert.equal(shownLine({ qty: 5661.1523, unit_price: 1.103333, extended: 6246.13 }).amount, toCents(5661.15 * 1.103333) / 100);
  assert.equal(shownLine({ qty: 5661.1523, unit_price: 1.103333, extended: 6246.13 }).amount, 6246.13);
  assert.equal(shownLine({ qty: 10, unit_price: 2, extended: 20, by_owner: true }).amount, null);
  assert.equal(shownLine({ qty: null, unit_price: null, extended: 12.5 }).amount, 12.5, "a lump amount keeps its engine figure");
  assert.equal(shownLine({ qty: -3, unit_price: 12.345, extended: -37.04 }).amount, -37.04, "a credit rounds half away from zero");
});

t("stack engine, travel and many lines: every identity holds for 300 random estimates", () => {
  let seed = 7;
  const rnd = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  for (let n = 0; n < 300; n++) {
    const lines = Array.from({ length: 1 + Math.floor(rnd() * 60) }, (_, i) => {
      const qty = Math.round(rnd() * 900000) / 100 + 0.004 * rnd(), price = Math.round(rnd() * 400000) / 10000;
      const cat = ["material", "labor", "equipment", "subcontract"][Math.floor(rnd() * 4)];
      return { id: `x${i}`, qty, unit_price: price, extended: Math.round(qty * price * 100) / 100, cost_category: cat, role: cat === "labor" ? "labor" : "finish" };
    });
    const raw = lines.reduce((m, l) => (m[l.cost_category] = (m[l.cost_category] || 0) + l.qty * l.unit_price, m), {});
    const travel = rnd() < 0.3 ? Math.round(rnd() * 90000) / 100 : 0;
    const cost = Object.values(raw).reduce((a, b) => a + b, 0) + travel;
    let running = cost;
    const steps = [["labor_margin", "margin", 0.3], ["overhead", "sell", 0.1], ["tax", "tax", 0.07], ["profit", "sell", 0.05]].map(([id, kind, rate]) => {
      const amount = running * rate; running += amount;
      return { id, name: id, kind, rate_pct: rate * 100, categories: ["labor", "material"], base: 0, amount: Math.round(amount * 100) / 100, total: Math.round(running * 100) / 100 };
    });
    const pricing = { lines, totals: { cost: Math.round(cost * 100) / 100, bid_total: Math.round(running * 100) / 100, markup_steps: steps,
      by_category: { ...Object.fromEntries(Object.entries(raw).map(([k, v]) => [k, Math.round(v * 100) / 100])), travel } } };
    const r = reconcileEstimate(pricing, {});
    const lineCents = [...r.lines.values()].reduce((a, s) => a + cents(s.amount || 0), 0);
    assert.equal(cents(r.direct), lineCents + cents(r.travel), "line costs = Σ printed lines (+ generated travel)");
    assert.equal(cents(r.material) + cents(r.labor) + cents(r.other), cents(r.direct));
    assert.equal(cents(r.markups), sum(r.rows.map((x) => x.amount)));
    assert.equal(cents(r.direct) + cents(r.markups), cents(r.total));
    assert.equal(cents(r.rows.at(-1).running), cents(pricing.totals.bid_total));
    for (const [id, s] of r.lines) {
      const l = lines.find((x) => x.id === id);
      assert.equal(cents(s.amount), Math.round(Number((BigInt(Math.round(s.qty * 100)) * BigInt(Math.round(s.rate * 10000)) + 5000n) / 10000n)), `${l.qty} × ${l.unit_price}`);
    }
  }
});

// ── per-line pricing (e2e round 4): every row figures from the printed figures beside it, nothing settles ──────────
// The reviewer's drawer said "−2¢ rounding, as on the proposal" beside labor $9,267.99 ÷ 0.7 printed as $13,239.97, and
// overhead 10% × $27,761.26 printed $2,776.12. The engine now prices each line and each step from printed figures
// (backend markup.py rollup). 300 random estimates priced that way, in cents: the drawer shows them as they are.
t("per-line pricing: 300 random estimates — every row is its rate on the printed base, margins sell for Σ lines, no rounding row", () => {
  let seed = 11;
  const rnd = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  const half = (x) => Math.sign(x) * Math.round(Math.abs(x) + 1e-9);
  for (let n = 0; n < 300; n++) {
    const lines = Array.from({ length: 1 + Math.floor(rnd() * 80) }, (_, i) => {
      const qty = Math.round(rnd() * 500000) / 100, price = Math.round(rnd() * 60000) / 10000;
      const cat = rnd() < 0.5 ? "material" : "labor";
      const s = shownLine({ qty, unit_price: price, extended: 0 });
      return { id: `x${i}`, qty, unit_price: price, extended: s.amount, cost_category: cat, role: cat === "labor" ? "labor" : "finish" };
    });
    const [h, lm, mm, tx, oh, pf] = [2, Math.round(rnd() * 40), Math.round(rnd() * 40), 6 + Math.round(rnd() * 3), 10, 5];
    const costOf = (cat) => lines.filter((l) => l.cost_category === cat).reduce((a, l) => a + cents(l.extended), 0);
    const mat = costOf("material"), lab = costOf("labor");
    const handling = half(mat * h / 100);
    const labSell = lines.filter((l) => l.role === "labor").reduce((a, l) => a + sellCents(l.extended, 0, lm), 0);
    const matSell = lines.filter((l) => l.role !== "labor").reduce((a, l) => a + sellCents(l.extended, h, mm), 0);
    const tax = half(matSell * tx / 100), overhead = half((mat + lab + handling) * oh / 100);
    const above = labSell + matSell + tax + overhead, profit = half(above * pf / 100);
    const ALL = ["labor", "material", "equipment", "subcontract", "other"];
    const d = (c) => c / 100;
    let run = mat + lab + handling;
    const step = (s, base, amount) => { run += s.kind === "cost" ? 0 : amount; return { ...s, base: d(base), amount: d(amount), total: d(run) }; };
    const steps = [
      step({ id: "freight", kind: "cost", name: "Materials handling", categories: ["material"], rate_pct: h, basis: "sell" }, mat, handling),
      step({ id: "labor_margin", kind: "margin", name: "Labor margin", categories: ["labor"], rate_pct: lm, basis: "sell" }, lab, labSell - lab),
      step({ id: "material_margin", kind: "margin", name: "Material margin", categories: ["material"], rate_pct: mm, basis: "sell" }, mat + handling, matSell - mat - handling),
      step({ id: "tax", kind: "tax", name: "Sales tax", categories: ["material"], rate_pct: tx, basis: "sell" }, matSell, tax),
      step({ id: "overhead", kind: "sell", name: "Overhead", categories: ALL, rate_pct: oh, basis: "cost" }, mat + lab + handling, overhead),
      step({ id: "profit", kind: "sell", name: "Profit", categories: [...ALL, "travel"], rate_pct: pf, basis: "total" }, above, profit),
    ];
    const bid = above + profit;
    const pricing = { lines, totals: { cost: d(mat + lab + handling), bid_total: d(bid), markup_steps: steps, rounding: "per_line",
      by_category: { material: d(mat), labor: d(lab), travel: 0 } } };
    const r = reconcileEstimate(pricing, {});
    const by = Object.fromEntries(r.rows.map((x) => [x.id, x]));
    assert.ok(!r.rows.some((x) => x.settle), `#${n} nothing settles`);
    for (const row of r.rows.filter((x) => x.kind !== "margin")) assert.equal(cents(row.amount), figuredCents(row), `#${n} ${row.id}: ${row.rate}% on ${row.base}`);
    assert.equal(cents(by.labor_margin.sells), labSell, `#${n} labor sells for Σ its lines`);
    assert.equal(cents(by.material_margin.sells), matSell, `#${n} material sells for Σ its lines`);
    assert.equal(by.labor_margin.base, r.labor, `#${n} labor margin on the Labor tile`);
    assert.equal(cents(by.material_margin.base), cents(r.material) + cents(by.freight.amount), `#${n} material + its handling`);
    assert.equal(by.tax.base, by.material_margin.sells, `#${n} tax on the material sell`);
    assert.equal(cents(by.overhead.base), cents(by.freight.running), `#${n} overhead on the direct cost printed above`);
    assert.equal(by.profit.base, by.overhead.running, `#${n} profit on the running total printed above it`);
    assert.equal(cents(r.rows.at(-1).running), bid);
    assert.equal(cents(r.direct) + sum(r.rows.map((x) => x.amount)), cents(r.total));
  }
});

// A bid priced before per-line pricing (a sent bid's saved totals) keeps its own figures: the cents its unrounded lines
// left are one "Line rounding" row, never moved onto a step. Set E as the engine priced it on 2026-10-31.
const county = {
  lines: [{"id":"EL-0001","role":"labor","qty":105.0,"unit_price":6.5,"extended":682.5,"cost_category":"labor"},{"id":"EL-0002","role":"finish","qty":945.01,"unit_price":3.25,"extended":3071.28,"cost_category":"material"},{"id":"EL-0003","role":"adhesive","unit_price":1.0,"cost_category":"material"},{"id":"EL-0004","role":"labor","qty":69.52,"unit_price":1.5,"extended":104.28,"cost_category":"labor"},{"id":"EL-0005","role":"base","qty":69.52,"unit_price":1.8,"extended":125.14,"cost_category":"material"},{"id":"EL-0006","role":"adhesive","unit_price":1.0,"cost_category":"material"},{"id":"EL-0007","role":"finish","qty":4.0,"cost_category":"material"},{"id":"EL-0008","role":"finish","qty":11.0,"cost_category":"material"},{"id":"EL-0009","role":"finish","qty":5.0,"unit_price":4.1,"extended":20.5,"cost_category":"material"},{"id":"EL-0010","role":"labor","qty":5.0,"unit_price":31.5,"extended":157.5,"cost_category":"labor"},{"id":"EL-0011","role":"labor","qty":58.87,"unit_price":1.5,"extended":88.3,"cost_category":"labor"},{"id":"EL-0012","role":"base","qty":58.87,"unit_price":1.0,"extended":58.87,"cost_category":"material"},{"id":"EL-0013","role":"adhesive","unit_price":1.0,"cost_category":"material"},{"id":"EL-0014","role":"finish","qty":4363.69,"unit_price":1.85,"extended":8072.83,"cost_category":"material"},{"id":"EL-0015","role":"labor","qty":3966.99,"unit_price":1.4,"extended":5553.79,"cost_category":"labor"},{"id":"EL-0016","role":"finish","qty":212.76,"unit_price":6.5,"extended":1382.94,"cost_category":"material"},{"id":"EL-0017","role":"labor","qty":202.63,"unit_price":4.25,"extended":861.18,"cost_category":"labor"},{"id":"EL-0018","role":"finish","qty":13.0,"unit_price":14.0,"extended":182.0,"cost_category":"material"},{"id":"EL-0019","role":"labor","qty":13.0,"unit_price":38.0,"extended":494.0,"cost_category":"labor"},{"id":"EL-0020","role":"finish","qty":66.61,"unit_price":1.1,"extended":73.27,"cost_category":"material"},{"id":"EL-0021","role":"labor","qty":60.55,"unit_price":3.2,"extended":193.76,"cost_category":"labor"}],
  totals: {"cost":21381.87,"bid_total":32237.67,"by_category":{"labor":8135.31,"material":12986.83,"equipment":0.0,"subcontract":0.0,"other":0.0,"travel":0.0},"markup_steps":[{"id":"freight","kind":"cost","name":"Materials handling","categories":["material"],"rate_pct":2.0,"basis":"sell","base":12986.83,"amount":259.74,"total":21381.87},{"id":"escalation","kind":"cost","name":"Escalation","categories":["labor","material","equipment","subcontract","other"],"rate_pct":0.0,"basis":"sell","base":21381.87,"amount":0.0,"total":21381.87},{"id":"labor_margin","kind":"margin","name":"Labor margin","categories":["labor"],"rate_pct":25.0,"basis":"sell","base":8135.31,"amount":2711.77,"total":24093.64},{"id":"equipment_margin","kind":"margin","name":"Equipment margin","categories":["equipment"],"rate_pct":0.0,"basis":"sell","base":0.0,"amount":0.0,"total":24093.64},{"id":"subcontract_margin","kind":"margin","name":"Subcontract margin","categories":["subcontract"],"rate_pct":0.0,"basis":"sell","base":0.0,"amount":0.0,"total":24093.64},{"id":"material_margin","kind":"margin","name":"Material margin","categories":["material"],"rate_pct":20.0,"basis":"sell","base":13246.56,"amount":3311.64,"total":27405.28},{"id":"tax","kind":"tax","name":"Sales tax","categories":["material"],"basis":"sell","rate_pct":7.0,"base":16558.2,"amount":1159.07,"total":28564.36},{"id":"overhead","kind":"sell","name":"Overhead","categories":["labor","material","equipment","subcontract","other"],"basis":"cost","rate_pct":10.0,"base":21381.87,"amount":2138.19,"total":30702.54},{"id":"contingency","kind":"sell","name":"Contingency","categories":["labor","material","equipment","subcontract","other"],"basis":"cost","rate_pct":0.0,"base":21381.87,"amount":0.0,"total":30702.54},{"id":"profit","kind":"sell","name":"Profit","categories":["labor","material","equipment","subcontract","other","travel"],"basis":"total","rate_pct":5.0,"base":30702.54,"amount":1535.13,"total":32237.67},{"id":"bond","kind":"sell","name":"Bond","categories":["labor","material","equipment","subcontract","other","travel"],"basis":"total","rate_pct":0.0,"base":32237.67,"amount":0.0,"total":32237.67},{"id":"round","kind":"round","name":"Round up","round_to":0.0,"categories":["labor","material","equipment","subcontract","other","travel"],"basis":"sell","base":32237.67,"amount":0.0,"total":32237.67}]},
};

t("a bid priced before per-line pricing: its own figures, the cents its lines left on one row, ending on its Bid total", () => {
  const r = reconcileEstimate(county, {});
  const by = Object.fromEntries(r.rows.map((x) => [x.id, x]));
  assert.equal(r.labor, 8135.32, "the Labor tile is the printed lines");
  for (const s of county.totals.markup_steps) assert.equal(by[s.id].amount, s.amount, `${s.id} keeps the saved amount`);
  assert.ok(!r.rows.some((x) => "toDocument" in x));
  const settle = r.rows.find((x) => x.settle);
  assert.ok(settle && Math.abs(settle.amount) <= 0.05, "the saved lines' rounding cents are a row of their own");
  assert.equal(r.rows.at(-1).running, 32237.67, "the running total ends on the Bid total");
  assert.equal(cents(r.direct) + sum(r.rows.map((x) => x.amount)), cents(r.total));
});

t("the reviewer's 30% margins — $6,801.15 labor sells for $9,715.93 (+$2,914.78)", () => {
  const lines = [{ id: "M", role: "finish", qty: 1, unit_price: 15378.87, extended: 15378.87, sell: 21969.81, cost_category: "material" },
    { id: "L", role: "labor", qty: 1, unit_price: 6801.15, extended: 6801.15, sell: 9715.93, cost_category: "labor" }];
  const steps = [
    { id: "labor_margin", kind: "margin", name: "Labor margin", categories: ["labor"], rate_pct: 30, basis: "sell", base: 6801.15, amount: 2914.78 },
    { id: "material_margin", kind: "margin", name: "Material margin", categories: ["material"], rate_pct: 30, basis: "sell", base: 15378.87, amount: 6590.94 },
    { id: "tax", kind: "tax", name: "Sales tax", categories: ["material"], basis: "sell", rate_pct: 6, base: 21969.81, amount: 1318.19 },
  ];
  const bid = 6801.15 + 15378.87 + 2914.78 + 6590.94 + 1318.19;
  const r = reconcileEstimate({ lines, totals: { bid_total: Math.round(bid * 100) / 100, markup_steps: steps, by_category: { travel: 0 }, rounding: "per_line" } }, {});
  const by = Object.fromEntries(r.rows.map((x) => [x.id, x]));
  assert.deepEqual([by.labor_margin.sells, by.labor_margin.amount], [9715.93, 2914.78]);
  assert.equal(cents(by.labor_margin.sells), sellCents(6801.15, 0, 30));
  assert.deepEqual([by.material_margin.sells, by.material_margin.amount], [21969.81, 6590.94]);
  assert.equal(by.tax.base, 21969.81, "6% of the material sell");
  assert.equal(cents(by.tax.amount), figuredCents(by.tax));
  assert.ok(!r.rows.some((x) => x.settle), "nothing to settle when the steps add up");
});

t("a round-up reaches the next multiple from the printed running total", () => {
  const lines = [{ id: "A", role: "finish", qty: 3, unit_price: 3.335, extended: 10.01, cost_category: "material" }];   // 3 × 3.335 = 10.005 → 10.01
  const steps = [{ id: "profit", kind: "sell", name: "Profit", categories: ["material"], basis: "total", rate_pct: 10, base: 10.01, amount: 1.0 },
    { id: "round", kind: "round", name: "Round up", round_to: 100, categories: ["material"], basis: "sell", base: 11.01, amount: 88.99 }];
  const r = reconcileEstimate({ lines, totals: { bid_total: 100, markup_steps: steps, by_category: { travel: 0 }, rounding: "per_line" } }, {});
  const by = Object.fromEntries(r.rows.map((x) => [x.id, x]));
  assert.equal(r.lines.get("A").amount, 10.01);
  assert.equal(by.profit.amount, 1.0, "10% of $10.01 = $1.001 → $1.00");
  assert.equal(by.round.amount, 88.99, "$11.01 up to $100");
  assert.equal(r.rows.at(-1).running, 100);
  assert.ok(!r.rows.some((x) => x.settle));
});

// e2e round 3 had the drawer borrow the client document's cents (priced-estimate `printed_breakdown`) and say so beside
// the step ("+1¢ rounding, as on the proposal"). Round 4: the engine's own figures are the document's, so the drawer
// reads none of the document's rows — with or without them it prints the same thing.
t("the drawer never borrows the document's cents: the same figures with or without its rows", () => {
  const printed = [{ label: "Labor", amount: 8893.57, section: "labor", step: null }, { label: "Materials", amount: 15490.8, section: "material", step: null },
    { label: "Sales tax (6% of materials)", amount: 929.45, section: null, step: "tax" }];
  assert.equal(sum(printed.map((r) => r.amount)), cents(e2e.totals.bid_total), "the document's rows add up to the bid");
  const own = reconcileEstimate(e2e, {});
  for (const doc of [printed, [{ ...printed[0], amount: 8899.58 }], null]) {
    assert.deepEqual(reconcileEstimate({ ...e2e, printed_breakdown: doc }, {}).rows, own.rows);
  }
  const by = Object.fromEntries(own.rows.map((x) => [x.id, x]));
  assert.equal(by.labor_margin.sells, printed[0].amount, "and they are the document's figures");
  assert.equal(by.material_margin.sells, printed[1].amount);
  assert.equal(by.tax.amount, printed[2].amount);
});

t("Add line's preview is the sum of the lines it adds, each to the cent", () => {
  // R-110 polyiso: 3,675.45 sf at $1.20 with 5% waste (3,859.22 sf → $4,631.06) and $0.45 labor ($1,653.95)
  assert.equal(addLineAmount({ qty: 3675.45, waste: 0.05, unitCost: 1.2, laborCost: 0.45 }), 6285.01);
  const lines = [shownLine({ qty: 3859.22, unit_price: 1.2, extended: 4631.06 }), shownLine({ qty: 3675.45, unit_price: 0.45, extended: 1653.95 })];
  assert.equal(sum(lines.map((l) => l.amount)), cents(6285.01));
  assert.equal(addLineAmount({ qty: 3, unitCost: 2.5 }), 7.5);
});

console.log(`${pass} passed`);
