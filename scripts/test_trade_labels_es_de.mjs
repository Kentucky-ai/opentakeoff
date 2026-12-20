// Confirms, rendered, that the trade words read in Spanish and German (R13, "i18n: trade labels, the panel's All,
// Foreman's words…" added lib/tradeWords.js tradeLabelText): the Estimate's trade tabs (EstimateTabsRow, rendered), the
// Estimate's trade group names and its Show lines menu, the canvas rail's trade headings, and Foreman's trade label (the
// first-run "Main trade: …" line and the {{tradeLabel}} in his words). Found while confirming: the "Main trade" line
// printed the catalogue's English label, and the Show lines menu said "Por trade" / "Von trade" and "Needs review △".
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const fe = path.join(root, "frontend");
const read = (p) => fs.readFileSync(path.join(fe, "src", p), "utf8");
const cache = path.join(fe, "node_modules/.cache");
fs.mkdirSync(cache, { recursive: true });
const dir = fs.mkdtempSync(path.join(cache, "trade-labels-es-de-"));
const entry = path.join(dir, "entry.jsx");
const src = (p) => JSON.stringify(path.join(fe, "src", p));
fs.writeFileSync(entry, `import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { MemoryRouter } from "react-router";
import EstimateTabsRow from ${src("components/EstimateTabsRow.jsx")};
export { default as i18n } from ${src("i18n/index.js")};
export { tradeLabelText } from ${src("lib/tradeWords.js")};
export { groupByTrade } from ${src("lib/conditionTrades.js")};
export const tabs = (props) => renderToStaticMarkup(createElement(MemoryRouter, { initialEntries: ["/projects/p1"] }, createElement(EstimateTabsRow, props)));
`);
// the trade catalogue's labels (backend/trade_catalog.py, as the first-run trade ask lists them)
const catalog = [...fs.readFileSync(path.join(root, "backend/trade_catalog.py"), "utf8").matchAll(/^\s+Trade\("[^"]+", "([^"]+)"/gm)].map((m) => m[1]);
try {
  execFileSync(path.join(fe, "node_modules/.bin/rolldown"), [entry, "-f", "esm", "-o", path.join(dir, "out.mjs")], { cwd: fe, stdio: "pipe" });
  const { i18n, tabs, tradeLabelText, groupByTrade } = await import(pathToFileURL(path.join(dir, "out.mjs")).href);
  const packages = [{ id: "flooring", label: "Flooring", trade: "flooring" }, { id: "pkg-gwb", label: "Drywall & Framing", trade: "drywall" },
    { id: "pkg-doors", label: "Doors", trade: "doors" }, { id: "pkg-own", label: "Smith interiors scope", trade: "specialties" }];
  const want = {
    es: { Flooring: "Pisos", "Drywall & Framing": "Drywall y estructura", Doors: "Puertas", all: "Todos los oficios", main: "Oficio principal: Pisos" },
    de: { Flooring: "Bodenbeläge", "Drywall & Framing": "Trockenbau und Ständerwerk", Doors: "Türen", all: "Alle Gewerke", main: "Hauptgewerk: Bodenbeläge" },
  };
  assert.ok(catalog.length >= 30, `the catalogue's labels (${catalog.length})`);
  for (const code of ["es", "de"]) {
    const t = JSON.parse(read(`locales/${code}.json`));
    i18n.addResourceBundle(code, "translation", t, true, true);
    await i18n.changeLanguage(code);
    const w = want[code];
    // the Estimate's trade tabs, rendered
    const html = tabs({ trades: packages, tradeId: "flooring", onTrade: () => {}, pages: [] });
    for (const label of ["Flooring", "Drywall & Framing", "Doors"]) {
      assert.match(html, new RegExp(`>${w[label]}<`), `${code}: the tab ${label} reads ${w[label]}`);
      assert.doesNotMatch(html, new RegExp(`>${label.replace("&", "&amp;")}<`), `${code}: no English ${label} tab`);
    }
    assert.match(html, new RegExp(`>${w.all}<`), `${code}: All trades`);
    assert.match(html, />Smith interiors scope</, `${code}: a package the company named stays as typed`);
    // the Estimate's trade groups (EstimateWorkbench: groupBy "trade" names a group tradeLabelText(g.label)) and the rail
    for (const label of ["Flooring", "Drywall & Framing", "Doors"]) assert.equal(tradeLabelText(label), w[label], `${code}: the group ${label}`);
    const heads = Object.fromEntries(groupByTrade([{ id: "a", finish_tag: "LVT-1", flooring_type: "lvt", work_package_id: "flooring" },
      { id: "b", finish_tag: "GWB-1", trade: "drywall", work_package_id: "pkg-gwb" }], packages).map((g) => [g.key, g.label]));
    assert.equal(heads.flooring, w.Flooring); assert.equal(heads.drywall, w["Drywall & Framing"]);
    // Foreman's trade label: every catalogue label he can be given, and his "Main trade: …" line
    for (const label of catalog) assert.notEqual(tradeLabelText(label), label, `${code}: Foreman's trade label for ${label}`);
    assert.equal(i18n.t("Main trade: {{trade}}", { trade: tradeLabelText("Flooring") }), w.main);
    // the Show lines menu's words
    for (const k of ["By trade", "By cost code", "By area", "By sheet", "By condition", "Every line", "Needs review △", "Not reviewed", "Sample prices"])
      assert.ok(t[k] && t[k] !== k, `${code} translates ${k}`);
  }
  await i18n.changeLanguage("en");
  assert.match(tabs({ trades: packages, tradeId: "", onTrade: () => {}, pages: [] }), />Drywall &amp; framing</, "English: the catalogue's own words");
} finally { fs.rmSync(dir, { recursive: true, force: true }); }

// the display sites read through tradeLabelText / tx
const host = read("guide/GuideHost.jsx"), wb = read("components/EstimateWorkbench.jsx");
assert.match(host, /const main = picked\.length \? tradeLabelText\(catalog\.trades\.find\(\(t\) => t\.id === picked\[0\]\)\?\.label \|\| picked\[0\]\) : "";/,
  "Foreman's Main trade line");
assert.match(host, /tradeLabel: gs\?\.trade_label && gs\.trade_ids\?\.\[0\] === trade \? tradeLabelText\(gs\.trade_label\)/, "Foreman's {{tradeLabel}}");
assert.match(wb, /groupBy === "trade" \? tradeLabelText\(g\.label\)/, "the Estimate's trade group names");
assert.match(wb, /\["trade", \(\) => tx\("By trade"\)\]/);
assert.match(wb, /GROUPS\.map\(\(\[k, label\]\) => \(\{ label: label\(\),/, "the menu says the whole phrase, never By + an English word");
assert.doesNotMatch(wb, /\$\{tx\("By"\)\} \$\{label\.toLowerCase\(\)\}/);
console.log("trade labels in es and de: the Estimate's tabs and groups, the rail, Foreman's trade");
// the bundled page modules keep a timer of their own (the project summary poll): end the run once it has said so
process.exit(0);
