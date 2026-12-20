// The QA re-check of Spanish and German (2026-12-15), after the final walk (scripts/test_i18n_final_walk_es_de.mjs):
//   1. an import batch's stored name ("Library drop: a.csv + 4 more files") still printed in English in the Library's
//      header ("Last import"); every place that shows a batch name reads it through batchNameText;
//   2. the Add condition dialog's "priced" tag and its "e.g. LVT-1" placeholder were English;
//   3. "Lohnkosten hinzu…": the Estimate's cell box kept its cap (80 / 112 px) while lib/fitColumns.js grew its column
//      for the placeholder, so the box still clipped it;
//   4. the Estimate table carried the legacy grid's 900 px minimum and ran Total past the card at 1366 in every language;
//   5. the Library and setup indexes ended long Spanish names in an ellipsis ("Listas de precios e …");
//   6. unit costs printed "3.85" beside a quantity of "696,38": money and rates follow the app's language;
//   7. German said "Angebot" for both the bid proposal and a supplier's quote: a quote is a "Lieferantenangebot".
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
const nbsp = (s) => String(s).replace(/[  ]/g, " ");

const WANT = {
  es: { drop: "Carga en la biblioteca: a.csv y 4 archivos más", priced: "cotizado", lvt: "p. ej. LVT-1", p1: "p. ej. P-1",
    rate: "3,85", rate4: "0,125", rate1850: "1850,00", qty: "696,38", money: "3,85 US$", quoteWord: /cotizaci[oó]n/i, proposalWord: /propuesta/i },
  de: { drop: "Bibliotheks-Upload: a.csv und 4 weitere Dateien", priced: "kalkuliert", lvt: "z. B. LVT-1", p1: "z. B. P-1",
    rate: "3,85", rate4: "0,125", rate1850: "1.850,00", qty: "696,38", money: "3,85 $", quoteWord: /Lieferantenangebot|Nachunternehmerangebot/, proposalWord: /Angebot/ },
};

try {
  for (const code of ["es", "de"]) {
    const table = JSON.parse(read(`locales/${code}.json`));
    const w = WANT[code];
    vite.moduleGraph.invalidateAll();
    const { default: i18n, tx, appLocale } = await vite.ssrLoadModule("/src/i18n/index.js");
    i18n.addResourceBundle(code, "translation", table, true, true);
    await i18n.changeLanguage(code);

    // 1. batch names
    const stored = await vite.ssrLoadModule("/src/lib/storedWords.js");
    assert.equal(stored.batchNameText("Library drop: a.csv + 4 more files"), w.drop);
    assert.equal(stored.batchNameText("Library drop: a.csv + 4 more files (labor)"), tx("{{batch}} (labor)", { batch: w.drop }));

    // 2. the Add condition dialog's words; the price tag follows the language even when it changes after the module loaded
    const lib = await vite.ssrLoadModule("/src/lib/conditionLibrary.js");
    assert.equal(lib.PRICE_STATUS_LABEL.priced, w.priced, `${code}: the priced tag`);
    for (const s of ["needs", "sample", "missing", "none"]) assert.notEqual(lib.PRICE_STATUS_LABEL[s], { needs: "needs price", sample: "sample price", missing: "item missing", none: "no price" }[s], `${code}: ${s}`);
    assert.equal(tx("e.g. LVT-1"), w.lvt);
    assert.equal(tx("e.g. P-1"), w.p1);
    await i18n.changeLanguage("en");
    assert.equal(lib.PRICE_STATUS_LABEL.priced, "priced", "read when shown, not when the module loaded");
    await i18n.changeLanguage(code);
    assert.equal(lib.PRICE_STATUS_LABEL.priced, w.priced);

    // 6. a unit cost in the Estimate grid prints like the quantity beside it, and the cell reads its own text back
    const grid = await vite.ssrLoadModule("/src/lib/estimateGrid.js");
    const { parseAmountText } = await vite.ssrLoadModule("/src/lib/numericInput.js");
    assert.equal(grid.rateCellText(3.85), w.rate);
    assert.equal(grid.rateCellText(0.125), w.rate4);
    assert.equal(nbsp(grid.rateCellText(1850)), w.rate1850);
    assert.equal((696.38).toLocaleString(appLocale(), { maximumFractionDigits: 2 }), w.qty, "the quantity's own format, for comparison");
    for (const v of [3.85, 0.125, 1850, 12345.6789, 0.5]) assert.equal(parseAmountText(grid.rateCellText(v), { decimal: "," }), v, `${code}: ${grid.rateCellText(v)} reads back as ${v}`);
    // money said elsewhere in the app: the readiness offer, an edit flag, a sheet's price, the drop's AI cost, the guide
    const { formatMoney } = await vite.ssrLoadModule("/src/lib/displayFormat.js");
    assert.equal(nbsp(formatMoney(3.85)), w.money);
    const flags = await vite.ssrLoadModule("/src/lib/editFlags.js");
    assert.equal(nbsp(flags.flagValue(3.85, "unit_cost")), w.money, `${code}: an edit flag's price`);
    assert.equal(nbsp(flags.flagValue(0.125, "waste_pct")), `${(12.5).toLocaleString(appLocale())}%`);
    const price = await vite.ssrLoadModule("/src/lib/takeoffPrice.js");
    assert.ok(nbsp(price.sheetPrice(3.85)).includes(w.money), `${code}: ${price.sheetPrice(3.85)}`);
    assert.equal(nbsp(price.usdWords(3.85)), w.money);
    const stacks = await vite.ssrLoadModule("/src/lib/stacks.js");
    assert.equal(nbsp(stacks.smallMoney(3.85)), w.money);
    assert.equal(stacks.smallMoney(0.0062), `${(0.6).toLocaleString(appLocale())}¢`);
    const drop = await vite.ssrLoadModule("/src/lib/libraryDrop.js");
    assert.equal(nbsp(drop.aiCostText({ estimate_usd: 3.85 })), w.money);
    const guide = await vite.ssrLoadModule("/src/guide/logic.js");
    assert.equal(nbsp(guide.usd(3.85)), w.money);

    // 7. the bid proposal and a supplier's quote are two words
    const en = JSON.parse(read("locales/en.json"));
    // "proposal" also names a drawing model's proposals ("unreviewed proposals"); the bid proposal is "the/your/every proposal"
    const proposal = Object.keys(en).filter((k) => /\b(the|your|every|old|send|download|on|this project's)\s+proposal\b|^Proposal\b/i.test(k)
      && !/requirement|specification|unreviewed/i.test(k));
    const quotes = Object.keys(en).filter((k) => /\bquotes?\b/i.test(k) && !/\{\{quote\}\}|specification quote|quoted|to quote/i.test(k));
    assert.ok(proposal.length > 30 && quotes.length > 15, `${proposal.length} proposal / ${quotes.length} quote keys`);
    for (const k of proposal) {
      assert.match(table[k], w.proposalWord, `${code}: "${k}" names the proposal: ${table[k]}`);
      if (code === "es") assert.doesNotMatch(table[k], w.quoteWord, `es: "${k}" calls the proposal a quote: ${table[k]}`);
      if (code === "de") assert.doesNotMatch(table[k], /Lieferantenangebot/, `de: "${k}": ${table[k]}`);
    }
    for (const k of quotes) {
      assert.match(table[k], w.quoteWord, `${code}: "${k}" names the quote: ${table[k]}`);
      if (code === "es") assert.doesNotMatch(table[k], /propuesta/i, `es: "${k}" calls a quote the proposal: ${table[k]}`);
    }
    assert.equal(tx("Proposal"), code === "de" ? "Angebot" : "Propuesta");
    assert.equal(tx("Vendor quote"), code === "de" ? "Lieferantenangebot" : "Cotización de proveedor");
    const src = stored.sourceLabelText("Westbrook quote Q-118");
    assert.match(src, w.quoteWord, `${code}: the price source ${src}`);
    assert.ok(src.includes("Westbrook") && src.includes("Q-118"));
  }
} finally {
  await vite.close();
}

// 1. every place a batch name is shown reads it through batchNameText (the components need the app around them)
const library = read("pages/Library.jsx");
assert.match(library, /note: lastBatch \? batchNameText\(lastBatch\.name\) : ""/, "the Library header's Last import");
for (const f of ["components/library/ImportsSection.jsx", "components/library/ItemInspector.jsx", "components/CostImportWizard.jsx"]) {
  const s = read(f);
  for (const m of s.matchAll(/\{(?:b\.name|result\.batch_name|h\.batch_name|lastBatch\.name)\}/g)) assert.fail(`${f} prints ${m[0]} as stored`);
}
assert.doesNotMatch(library, /\blastBatch\.name\b(?!\))/);
// 2. the dialog's placeholder goes through tx()
assert.match(read("components/AddConditionDialog.jsx"), /placeholder=\{mode === "generic" \? tx\("e\.g\. P-1"\) : tx\("e\.g\. LVT-1"\)\}/);
// the inbox's message kinds ("Vendor quote") print in the language
assert.match(read("pages/Inbox.jsx"), /CATEGORY\[m\.triage\.category\] \? tx\(CATEGORY\[m\.triage\.category\]\)/);

// 3 and 4. the Estimate's layout: an empty cell's box is as wide as its grown column, and the table has its own minimum
const css = read("pages/project/workspace.css");
assert.match(css, /\.es2-table \.eg-cell-input:placeholder-shown \{ max-width: none; \}/, "the placeholder box grows with its column");
const min = /\.es2-table \{[^}]*min-width: calc\(([^)]*)\)/.exec(css);
assert.ok(min, "the Estimate table sets its own minimum");
const sum = min[1].split("+").reduce((a, b) => a + parseFloat(b), 0);
// the card's table area at 1366 px (the grid beside the 380 px Bid total card): 848 px; German grows Qty (Menge
// hinzufügen) by 60 px and Unit (EINHEIT) by 10 px (measured in the app at 1366), which must still fit
assert.ok(sum + 70 <= 848, `the Estimate table's minimum ${sum}px + the German growth fits 848px`);
const cols = /\.es2-table col\.es2-c-check \{ width: (\d+)px; \} \.es2-table col\.es2-c-qty \{ width: (\d+)px; \} \.es2-table col\.es2-c-unit \{ width: (\d+)px; \}\n\.es2-table col\.es2-c-mat \{ width: (\d+)px; \} \.es2-table col\.es2-c-lab \{ width: (\d+)px; \} \.es2-table col\.es2-c-total \{ width: (\d+)px; \}/.exec(css);
assert.ok(cols, "the column widths");
assert.ok(sum > cols.slice(1).reduce((a, b) => a + Number(b), 0) + 120, "the item keeps room of its own");

// 5. the indexes wrap a long name instead of an ellipsis
const set = fs.readFileSync(path.join(fe, "src/styles/set.css"), "utf8");
const label = /\n\.set-index-label \{([^}]*)\}/.exec(set)[1];
assert.doesNotMatch(label, /ellipsis|nowrap/, "the index label wraps");
assert.match(label, /white-space: normal/);

// 6. no money built with a fixed en-US format or toFixed in the places fixed here
for (const f of ["lib/bidLock.js", "lib/editFlags.js", "components/ReadinessPanel.jsx", "pages/project/MaterialsTab.jsx", "components/MaterialPicker.jsx",
  "lib/takeoffPrice.js", "lib/stacks.js", "lib/libraryDrop.js", "guide/logic.js", "components/ConditionLibraryPanel.jsx", "components/library/LibraryDrop.jsx",
  "lib/modelPrice.js", "pages/project/EstimateTab.jsx", "components/CanvasQualityLayer.jsx", "components/LibraryPicker.jsx"]) {
  const s = read(f);
  assert.doesNotMatch(s, /`\$\$\{[^`]*(toFixed|toLocaleString)\(/, `${f}: a dollar amount built by hand`);
  assert.doesNotMatch(s, /\$\$\{[a-z.]*(unit_cost|rate)\}/, `${f}: a raw price after a $`);
}
assert.doesNotMatch(read("lib/estimateGrid.js"), /rateCellText[^\n]*\n[^\n]*"en-US"/, "the grid's unit cost is not en-US");
console.log("es/de QA re-check: batch names, Add condition words, Estimate cells and width, index labels, money in the language, quote vs proposal");
