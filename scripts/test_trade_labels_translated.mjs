// R13 (es and de, seen in the app): the canvas Conditions panel's trade headings ("Flooring", "DRYWALL & FRAMING"), its
// "All" filter and the Estimate's trade tabs stayed English: they print work-package labels from server data. They now
// read through tx() on the trade catalogue's words (lib/tradeWords.js tradeLabelText) at display time, ids untouched; a
// name the company typed stays as typed. The German Projects row buttons keep their full words (wrapping), never "Zeichenflä…".
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import i18n from "../frontend/src/i18n/index.js";
import { tradeLabelText, TRADE_WORDS } from "../frontend/src/lib/tradeWords.js";
import { groupByTrade, tradeLabel } from "../frontend/src/lib/conditionTrades.js";
import { hiddenWork } from "../frontend/src/lib/conditionLens.js";

const read = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const locales = ["de", "es", "fr", "hi", "it", "ja", "ko", "ms", "nl", "pl", "pt-BR", "ru", "ta", "vi", "zh-Hans"];
// every catalogue word and "All" is translated in every language
for (const code of locales) {
  const t = JSON.parse(read(`locales/${code}.json`));
  for (const w of [...new Set(Object.values(TRADE_WORDS)), "All"]) assert.ok(typeof t[w] === "string" && t[w].trim(), `${code} translates ${JSON.stringify(w)}`);
}

const packages = [
  { id: "general", label: "General", trade: "general" },
  { id: "flooring", label: "Flooring", trade: "flooring" },
  { id: "pkg-gwb", label: "Drywall & Framing", trade: "drywall" },
  { id: "pkg-own", label: "Smith interiors scope", trade: "specialties" },
];
const conds = [
  { id: "a", finish_tag: "LVT-1", flooring_type: "lvt", work_package_id: "flooring" },
  { id: "b", finish_tag: "GWB-1", trade: "drywall", work_package_id: "pkg-gwb" },
  { id: "c", finish_tag: "SP-1", trade: "specialties", work_package_id: "pkg-own" },
];
// English stays English
assert.equal(tradeLabelText("Drywall & Framing"), "Drywall & framing");
assert.equal(tradeLabelText("doors_windows"), "Doors & windows");
assert.equal(tradeLabelText("Smith interiors scope"), "Smith interiors scope");
assert.equal(tradeLabelText(""), "");

for (const code of ["de", "es"]) {
  const t = JSON.parse(read(`locales/${code}.json`));
  i18n.addResourceBundle(code, "translation", t, true, true);
  await i18n.changeLanguage(code);
  assert.equal(tradeLabelText("Flooring"), t["Flooring"]);
  assert.equal(tradeLabelText("Drywall & Framing"), t["Drywall & framing"], "any case of a catalogue label");
  assert.equal(tradeLabelText("DRYWALL & FRAMING"), t["Drywall & framing"]);
  assert.equal(tradeLabelText("drywall"), t["Drywall & framing"], "a trade id");
  assert.equal(tradeLabelText("Smith interiors scope"), "Smith interiors scope", "a typed name stays as typed");
  // the rail's headers
  const heads = Object.fromEntries(groupByTrade(conds, packages).map((g) => [g.key, g.label]));
  assert.equal(heads.flooring, t["Flooring"]);
  assert.equal(heads.drywall, t["Drywall & framing"]);
  assert.equal(tradeLabel("framing", []), t["Framing"]);
  // "3 new in …" on the filter
  const w = hiddenWork(conds, [], { lensOn: true, activePackageId: "flooring", arrived: ["b"], packages });
  assert.equal(w.find((x) => x.packageId === "pkg-gwb").label, t["Drywall & framing"]);
  assert.notEqual(t["Drywall & framing"], "Drywall & framing");
}
await i18n.changeLanguage("en");

// display sites read through it; ids and stored labels untouched
const canvas = read("pages/TakeoffCanvas.jsx");
assert.match(canvas, /\[\["suite", suiteLabel\], \["all", tx\("All"\)\]\]/, "the panel's All filter is translated");
assert.match(canvas, /const suiteLabel = tradeLabelText\(/);
assert.match(read("components/EstimateTabsRow.jsx"), /label: tradeLabelText\(t\.label\)/, "the Estimate's trade tabs");
assert.match(read("components/EstimateWorkbench.jsx"), /groupBy === "trade" \? tradeLabelText\(g\.label\)/, "the Estimate's trade groups");
assert.match(read("components/WorkPackageSwitcher.jsx"), /const catalogWord = tradeLabelText/, "the bottom Trade picker");

// the Projects row's Canvas / Estimate buttons keep their full words: no ellipsis, they wrap (hyphenated where allowed)
const css = read("styles/platform.css");
const rule = css.match(/\.pf-next-label \{[^}]*\}/g) || [];
assert.ok(rule.length, "the label rule exists");
for (const r of rule) assert.doesNotMatch(r, /text-overflow:\s*ellipsis|white-space:\s*nowrap/, `no truncation: ${r}`);
assert.ok(rule.some((r) => /white-space:\s*normal/.test(r) && /hyphens:\s*auto/.test(r)), "the words wrap, hyphenated");
// …and where the page has room (1200 px and wider) the column fits both on one line
assert.match(css, /@media \(min-width: 1200px\) \{ \.pf-projects \.set-table col:last-child \{ width: 300px !important; \} \}/);
console.log("trade labels translated: ok");
