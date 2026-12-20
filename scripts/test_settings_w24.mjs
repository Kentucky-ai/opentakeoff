// W24 Settings (tester round on 90d2dcfa9). Fictional company.
// - the tax hint pointed to "Library › Taxes", which does not exist: tax jurisdictions live in Library › Pricing rules
// - "Show a $1.00 placeholder price" wrote $ for a CAD company: the placeholder is said in the company's currency
// - the time zone stayed Eastern for Canada: a region that spans several zones (and no province on file) presets none, and
//   the person picks one; a region with one zone presets it; a time zone the company saved is kept
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { REGIONS, TIME_ZONES, timeZoneFor } from "../frontend/src/lib/setupModel.js";

for (const r of REGIONS) {
  assert.doesNotMatch(r.taxNote, /Library › Taxes/, `${r.id}: no "Library › Taxes"`);
  if (/add a tax/i.test(r.taxNote)) assert.match(r.taxNote, /Library › Pricing rules/, `${r.id}: points where taxes live`);
}
const rules = readFileSync(new URL("../frontend/src/components/library/PricingRules.jsx", import.meta.url), "utf8");
assert.match(rules, /title=\{tx\("Pricing rules"\)\}/); assert.match(rules, /kinds=\{\["taxes"\]\}/, "tax jurisdictions are on Pricing rules");

const more = readFileSync(new URL("../frontend/src/pages/Setup/MoreSettings.jsx", import.meta.url), "utf8");
assert.doesNotMatch(more, /\$1\.00 placeholder|A \$1 placeholder/, "no $ written for every currency");
assert.match(more, /formatMoney\(1, d\.currency \|\| s\?\.currency \|\| "USD"\)/, "the placeholder in the company's currency");

// time zone
assert.equal(timeZoneFor({ company_region: "ca", time_zone: "America/New_York" }, false), "", "Canada, never chosen: none preset");
assert.equal(timeZoneFor({ company_region: "ca", time_zone: "America/Vancouver" }, true), "America/Vancouver", "a saved zone is kept");
assert.equal(timeZoneFor({ company_region: "uk", time_zone: "America/New_York" }, false), "Europe/London");
assert.equal(timeZoneFor({ company_region: "us", time_zone: "America/New_York" }, false), "America/New_York", "the US as before");
assert.equal(timeZoneFor({ time_zone: "America/New_York" }, false), "America/New_York", "no region yet: as before");
assert.equal(timeZoneFor({}, true), "America/New_York");
for (const r of REGIONS) { const z = timeZoneFor({ company_region: r.id }, false); assert.ok(z === "" || TIME_ZONES.some(([v]) => v === z), `${r.id}: a listed zone or none`); }
assert.match(more, /timeZoneFor\(s, saved\)/, "the sheet opens on it");
assert.match(more, /\["", tx\("Choose your time zone"\)\]/, "and asks when none is preset");
assert.match(more, /if \(!tzSaved && d\.time_zone && !\("time_zone" in body\)\) body\.time_zone = d\.time_zone;/, "a preset zone is saved with the sheet");
console.log("settings W24 ok");
