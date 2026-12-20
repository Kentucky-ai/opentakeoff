// The final-walk QA report's Spanish and German leftovers (2026-12-15), loaded in each language the way the app loads
// them (the language first, then the modules whose labels are read at import):
//   1. still English: the Library's saved-view tabs and filter chips (Trade, Cost type…, "Material + labor"), the
//      Templates tabs, price-source labels the server stores in English ("Typed on an estimate", "Westbrook quote
//      Q-118"), import batch names ("Library drop: a.csv + 4 more files"), the Estimate's markup steps ("Materials
//      handling", "Material margin") and their words, Pricing rules, and the Add condition dialog's measures (AREA SF)
//      and trade words (Flooring, the GENERAL / DOORS chips);
//   2. truncation: the Library and Estimate grids' number columns grow to the language's words (lib/fitColumns.js) and
//      their headers wrap between words;
//   3. wrong words: "26 Element kalkulierens" (an English "s" glued after the German), "Bauherr" for the account
//      owner's role, "48 Punkte" for price-book items.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fe = path.join(root, "frontend");
const read = (p) => fs.readFileSync(path.join(fe, "src", p), "utf8");
const { createServer } = await import(path.join(fe, "node_modules/vite/dist/node/index.js"));
const vite = await createServer({ root: fe, configFile: false, logLevel: "silent", appType: "custom",
  server: { middlewareMode: true, hmr: false }, optimizeDeps: { noDiscovery: true, include: [] } });

// what each language must print (whole sentences: the number sits inside the translation)
const WANT = {
  es: { price26: "Cotizar 26 artículos", price1: "Cotizar 1 artículo", items48: "48 artículos", owner: "Propietario", buildingOwner: "Propietario del edificio",
    typed: "Escrito en una estimación", drop: "Carga en la biblioteca: a.csv y 4 archivos más", drop1: "Carga en la biblioteca: a.csv y 1 archivo más",
    handling: "Manejo de materiales", margin: "Margen de material", area: "Área", flooring: "Pisos", general: "General", doors: "Puertas" },
  de: { price26: "26 Positionen kalkulieren", price1: "1 Position kalkulieren", items48: "48 Positionen", owner: "Inhaber", buildingOwner: "Bauherr",
    typed: "In einer Kalkulation eingegeben", drop: "Bibliotheks-Upload: a.csv und 4 weitere Dateien", drop1: "Bibliotheks-Upload: a.csv und 1 weitere Datei",
    handling: "Materialtransport", margin: "Materialmarge", area: "Fläche", flooring: "Bodenbeläge", general: "Allgemein", doors: "Türen" },
};
// English a label may keep in a language (the word is the same there)
const SAME = { es: new Set(["Material", "General", "Total"]), de: new Set(["Material", "Status", "Code", "Name", "Handling", "Linear"]) };

try {
  for (const code of ["es", "de"]) {
    const table = JSON.parse(read(`locales/${code}.json`));
    const w = WANT[code];
    vite.moduleGraph.invalidateAll();   // the modules read their labels at import: load them again in this language
    const { default: i18n, tx } = await vite.ssrLoadModule("/src/i18n/index.js");
    i18n.addResourceBundle(code, "translation", table, true, true);
    await i18n.changeLanguage(code);
    const notEnglish = (label, words, en) => {
      assert.ok(typeof words === "string" && words.trim(), `${code}: ${label} is empty`);
      if (!SAME[code].has(en)) assert.notEqual(words, en, `${code}: ${label} is still English: ${words}`);
    };

    // 1. the Library's tabs and chips
    const items = await vite.ssrLoadModule("/src/lib/libraryItems.js");
    const viewsEn = { all: "All items", needs: "Needs price", sample: "Sample prices", changed: "Changed recently" };
    for (const v of items.DEFAULT_VIEWS) notEnglish(`the ${v.id} view tab`, v.name, viewsEn[v.id]);
    const facetsEn = { trade: "Trade", type: "Cost type", cost_code: "Cost code", vendor: "Supplier", status: "Status", tag: "Tags" };
    for (const [facet, name] of items.FACETS) notEnglish(`the ${facet} filter`, name, facetsEn[facet]);
    const rows = items.productRows([
      { id: "m1", name: "Fictional tile", code: "FT-1", category: "material", unit: "sf", unit_cost: 0.42 },
      { id: "l1", name: "Fictional tile", code: "FT-1", category: "labor", unit: "sf", unit_cost: 3.1 },
      { id: "m2", name: "Fictional base", category: "material", unit: "lf", unit_cost: 1.85, source: { kind: "estimate", label: "Typed on an estimate", as_of: "2026-12-10" } },
    ], { now: new Date("2026-12-15").getTime() });
    const tile = rows.find((r) => r.code === "FT-1"), base = rows.find((r) => r.key === "m2");
    assert.doesNotMatch(tile.type, /labor/, `${code}: the Cost type chip reads ${tile.type}`);
    assert.equal(tile.type, tx("{{type}} + labor", { type: table.Material }), `${code}: Material + labor`);
    assert.ok(base.age.label.startsWith(w.typed), `${code}: the price source reads ${base.age.label}`);
    const nav = await vite.ssrLoadModule("/src/lib/libraryNav.js");
    const tabsEn = { proposal: "Proposal", estimate: "Estimate", bidsheets: "Bid sheets", letterhead: "Letterhead" };
    for (const [k, name] of nav.TEMPLATE_TABS) if (tabsEn[k]) notEnglish(`the ${k} template tab`, name, tabsEn[k]);
    for (const k of ["proposal", "estimate", "rfi"]) assert.doesNotMatch(nav.SECTION_LABELS[k], / template$/, `${code}: ${nav.SECTION_LABELS[k]}`);
    notEnglish("the Imports index entry", nav.LIBRARY_INDEX.find((e) => e.id === "imports").brief, "Imports");

    // price sources and batch names the server stores in English
    const stored = await vite.ssrLoadModule("/src/lib/storedWords.js");
    assert.equal(stored.sourceLabelText("Typed on an estimate"), w.typed);
    for (const label of ["Typed in the Library", "Price pack", "Typed on Fictional clinic", "Westbrook quote Q-118", "Westbrook quote",
      "Northfork invoice 4471", "Old bid Fictional school", "Bid tab Fictional school, low bid", "Paid Northfork"]) {
      const shown = stored.sourceLabelText(label);
      assert.notEqual(shown, label, `${code}: the price source ${label} stays English`);
      for (const part of ["Westbrook", "Northfork", "Q-118", "4471", "Fictional clinic", "Fictional school"]) if (label.includes(part)) assert.ok(shown.includes(part), `${code}: ${shown} keeps ${part}`);
    }
    assert.equal(stored.sourceLabelText("Northfork Lumber price list"), "Northfork Lumber price list", "a file's own name stays as written");
    assert.equal(stored.batchNameText("Library drop: a.csv + 4 more files"), w.drop);
    assert.equal(stored.batchNameText("Library drop: a.csv + 1 more file"), w.drop1);
    assert.notEqual(stored.batchNameText("Library drop: a.csv (labor)"), "Library drop: a.csv (labor)");
    assert.notEqual(stored.batchNameText("Library drop"), "Library drop");
    assert.equal(stored.batchNameText("door_price_book.csv"), "door_price_book.csv");

    // the Estimate's markup steps (Bid total card and Markups panel) and Pricing rules
    const grid = await vite.ssrLoadModule("/src/lib/estimateGrid.js");
    assert.equal(grid.stepName({ name: "Materials handling" }), w.handling);
    assert.equal(grid.stepName({ name: "Material margin" }), w.margin);
    for (const n of ["Labor margin", "Escalation", "Equipment margin", "Subcontract margin", "Sales tax", "Overhead", "Contingency", "Bond", "Profit", "Round up", "Line rounding"])
      notEnglish(`the step ${n}`, grid.stepName({ name: n }), n);
    assert.equal(grid.stepName({ name: "Fictional county tax" }), "Fictional county tax", "a step the company named stays as named");
    const stack = await vite.ssrLoadModule("/src/components/MarkupStack.jsx");
    const money = (n) => `$${n}`;
    const words = stack.stepWords({ kind: "margin", base: 100, sells: 125, rate: 20, categories: ["material"] }, money);
    assert.doesNotMatch(`${words.main} ${words.then}`, /\b(on|sells for|line by line|material cost)\b/, `${code}: ${words.main} ${words.then}`);
    assert.doesNotMatch(stack.stepWords({ kind: "cost", base: 50, categories: ["material", "labor"] }, money).main, /\b(of|and|cost)\b/);
    assert.doesNotMatch(stack.stepWords({ kind: "sell", base: null, running: null }, money).main, /Applies once priced/);
    const rules = await vite.ssrLoadModule("/src/components/library/PricingRules.jsx");
    assert.equal(rules.STACK[0].name, w.handling);
    for (const s of rules.STACK) assert.doesNotMatch(`${s.on} ${s.how}`, /\b(On|cost|margin|bid|labor)\b/, `${code}: Pricing rules ${s.name}: ${s.on} ${s.how}`);

    // the Add condition dialog: the measure (AREA SF) and the trade words (Flooring, the GENERAL / DOORS chips)
    assert.equal(tx("Area"), w.area);
    for (const m of ["Linear", "Count", "Volume", "area × depth"]) assert.ok(table[m], `${code}: ${m}`);
    const trades = await vite.ssrLoadModule("/src/lib/tradeWords.js");
    assert.equal(trades.tradeLabelText(trades.tradeWord("flooring")), w.flooring);
    assert.equal(trades.tradeLabelText(trades.tradeWord("general")), w.general);
    assert.equal(trades.tradeLabelText(trades.tradeWord("doors")), w.doors);

    // 3. whole-sentence plurals and the right words
    assert.equal(tx("Price {{n}} items", { n: 26 }), w.price26);
    assert.equal(tx("Price 1 item"), w.price1);
    assert.equal(tx("{{n}} items", { n: 48 }), w.items48);
    assert.equal(tx("Owner"), w.owner, `${code}: the account owner's role`);
    assert.equal(tx("Building owner"), w.buildingOwner, `${code}: a contact who owns the building`);
    const who = await vite.ssrLoadModule("/src/lib/signedInAs.js");
    assert.equal(who.companyRole("owner"), w.owner);
  }
} finally {
  await vite.close();
}

// the display sites read through these (source checks: the components need the app around them to render)
const library = read("pages/Library.jsx"), contacts = read("pages/Contacts.jsx"), dialog = read("components/AddConditionDialog.jsx");
assert.doesNotMatch(library, /<Tx k=\{"Price <0\/> item"\}[^\n]*\{needs === 1 \? "" : "s"\}/, "no English s glued after the translated button");
assert.match(library, /tx\("Price 1 item"\) : tx\("Price \{\{n\}\} items"/);
assert.match(contacts, /owner: tx\("Building owner"\)/, "a contact's kind is the building owner, not the account owner");
assert.match(dialog, /const chipWord = \(t\) => \{ const w = tradeLabelText\(tradeWord\(t\)\)/, "the other-trade chips print in the language");
assert.match(dialog, /const tradeLabel = tradeLabelText\(/, "Your <trade> conditions prints the trade in the language");
assert.match(dialog, /const MEASURE_WORDS = \{ area: tx\("Area"\), linear: tx\("Linear"\), count: tx\("Count"\), volume: tx\("Volume"\) \};/, "AREA SF prints its measure in the language");
assert.match(dialog, /\{measureWord\(m\)\} <span className="cv-add-unit">/);
assert.doesNotMatch(read("lib/conditionDefaults.js"), /i18n/, "the measure table stays English: the MCP engines import it");
assert.match(read("components/library/ItemsSection.jsx"), /facet === "trade" && v \? tradeLabelText\(v\) : v \|\| tx\("None"\)/);
for (const f of ["components/library/ImportsSection.jsx", "components/library/ItemInspector.jsx", "components/CostImportWizard.jsx"]) assert.match(read(f), /batchNameText\(/, f);
assert.match(read("components/MarkupStack.jsx"), /const name = stepName\(r\);/);

// 2. truncation: the grids size their number columns to the language and wrap their headers between words
const { columnGrowth } = await import(path.join(fe, "src/lib/fitColumns.js"));
assert.deepEqual(columnGrowth(4, [{ column: 1, overflow: 11.2 }, { column: 1, overflow: 3 }, { column: 3, overflow: -4 }, { column: 9, overflow: 50 }]), [0, 12, 0, 0]);
const items = read("components/library/ItemsSection.jsx"), wb = read("components/EstimateWorkbench.jsx");
assert.match(items, /fitColumns\(tableRef\.current\)/);
assert.match(items, /<col style=\{\{ width: 82 \}\} data-fit="" \/>/, "the Library's Material and Labor columns fit their words");
assert.match(items, /<col className="lib-col-waste" style=\{\{ width: 74 \}\} data-fit="" \/>/, "the Library's Waste column fits Desperdicio");
assert.match(items, /<col data-min="80" data-pane-min="140" \/>/, "the name column keeps its room");
assert.match(wb, /fitColumns\(table\)/);
assert.match(wb, /<col className="es2-c-lab" data-fit="" \/>/, "the Estimate's labor column fits Lohnkosten hinzufügen");
assert.match(read("pages/project/workspace.css"), /\.es2-table thead th \{[^}]*white-space: normal;/);
assert.match(read("pages/Library.css"), /\.lib2 \.lib-grid th \{ white-space: normal;/);
console.log("es/de final walk: Library tabs and chips, price sources, batch names, markup steps, Add condition words, plurals, column widths");
