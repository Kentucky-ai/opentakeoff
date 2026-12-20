// "Set markups and tax" says the defaults that price every estimate until the company sets its own (retest 2026-12-16:
// the check read To do while 30% / 30% / 2% applied in the bid total). The backend sends them (company_setup
// default_markups); the checklist says them in the app's language, and the item links to the Markups sheet.
import assert from "node:assert/strict";
import { checklistItems, defaultMarkupsWords } from "../frontend/src/lib/setupModel.js";

const defaults = { labor_margin_pct: 30, material_margin_pct: 30, freight_rate_pct: 2, tax_rate_pct: 0 };
assert.equal(defaultMarkupsWords(defaults), "Using the default markups: 30% labor margin, 30% material margin, 2% freight, no sales tax");
assert.equal(defaultMarkupsWords({ tax_rate_pct: 6.5, bond_pct: 1.5 }), "Using the default markups: 1.5% bond, 6.5% sales tax");
assert.equal(defaultMarkupsWords(null), "");
const view = { checklist: [
  { id: "markups", label: "Set markups and tax", done: false, detail: "Using the default markups: …", defaults, sheet: "markups" },
  { id: "labor", label: "Set labor rates", done: false, detail: "Wage and burden, or one blended rate", sheet: "labor" },
] };
const [m, l] = checklistItems(view, { firstRun: true });
assert.equal(m.detail, defaultMarkupsWords(defaults), "the check says the defaults in use");
assert.equal(m.href, "/setup/markups", "and links to where they are set");
assert.equal(l.detail, "Wage and burden, or one blended rate");
assert.equal(checklistItems({ checklist: [{ ...view.checklist[0], done: true }] })[0].detail, undefined, "done: nothing more to say");
console.log("setup default markups: ok");
