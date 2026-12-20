// QA re-check of the Estimate in German at 1366 (2026-12-15):
//   1. the grid (.es2-table) ran 48 px past its card once lib/fitColumns.js grew the number columns for German
//      ("Lohnkosten hinzufügen", "Material / Einheit"), so GESAMT (Total) was cut; a line's status ("Braucht eine Menge",
//      "Überprüfung erforderlich") ended in "Brau…" / "Über…" (the meta line was nowrap + overflow hidden). Total is now a
//      sticky column on the right, opaque in the row's own face (card, hover / selected tint, group band, header), with
//      an edge shadow while lines scroll under it (markScrollEdges → .eg-wrap[data-more]); the status wraps between words;
//   2. the Bid total card's labor chip ("Lohnkosten nicht bepreist auf 1 Linie" + "Mitarbeiterdurchschnitt 49,85 $/h")
//      was one nowrap line 464 px wide in a 340 px card, cut on both edges: it wraps inside the card;
//   3. the trade tab "Unassigned / project costs" (lib/estimateView.js) was a literal, English in every language.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fe = path.join(root, "frontend");
const read = (p) => fs.readFileSync(path.join(fe, "src", p), "utf8");
const css = read("pages/project/workspace.css");
const KEY = "Unassigned / project costs";

// ── 3. the tab label prints in the app's language, in every locale ──
const { createServer } = await import(path.join(fe, "node_modules/vite/dist/node/index.js"));
const vite = await createServer({ root: fe, configFile: false, logLevel: "silent", appType: "custom",
  server: { middlewareMode: true, hmr: false }, optimizeDeps: { noDiscovery: true, include: [] } });
try {
  const locales = fs.readdirSync(path.join(fe, "src/locales")).filter((f) => f.endsWith(".json")).map((f) => f.slice(0, -5));
  assert.equal(locales.length, 16, "en and the 15 languages");
  const en = JSON.parse(read("locales/en.json"));
  assert.equal(en[KEY], KEY, "the key is in en.json");
  const { default: i18n } = await vite.ssrLoadModule("/src/i18n/index.js");
  const { estimateView } = await vite.ssrLoadModule("/src/lib/estimateView.js");
  const { tradeLabelText } = await vite.ssrLoadModule("/src/lib/tradeWords.js");
  const priced = { lines: [{ id: "EL-1", item: "Dumpster", qty: 2, unit: "ea", extended: 1050 }] };   // no scope, no package
  for (const code of locales) {
    const table = JSON.parse(read(`locales/${code}.json`));
    if (code !== "en") {
      assert.ok(table[KEY] && table[KEY] !== KEY, `${code}: "${KEY}" is translated`);
      i18n.addResourceBundle(code, "translation", table, true, true);
    }
    await i18n.changeLanguage(code);
    const view = estimateView(priced, { scope_items: [] }, { work_packages: [] });
    const tab = view.packages.find((p) => p.id === "__unassigned");
    assert.ok(tab, `${code}: the unassigned tab`);
    assert.equal(tab.label, code === "en" ? KEY : table[KEY], `${code}: the tab reads in its language`);
    assert.equal(view.rows[0].package_label, tab.label);
    // the tabs row prints a label through tradeLabelText: the translated words pass through unchanged
    assert.equal(tradeLabelText(tab.label), tab.label, `${code}: the tabs row keeps it`);
  }
  assert.equal(JSON.parse(read("locales/de.json"))[KEY], "Nicht zugewiesen / Projektkosten");
  assert.doesNotMatch(read("lib/estimateView.js"), /\|\| "Unassigned \/ project costs"/, "no English literal left");

  // ── 1. which edges a sideways grid runs past (lib/fitColumns.js markScrollEdges) ──
  const { markScrollEdges } = await vite.ssrLoadModule("/src/lib/fitColumns.js");
  const wrap = (scrollLeft, clientWidth, scrollWidth) => {
    const a = new Set();
    return { scrollLeft, clientWidth, scrollWidth, hasAttribute: (n) => a.has(n), toggleAttribute: (n, on) => (on ? a.add(n) : a.delete(n)), a };
  };
  const de1366 = wrap(0, 848, 896);   // German at 1366: 48 px more than the card
  markScrollEdges(de1366);
  assert.deepEqual([...de1366.a].sort(), ["data-more"], "unscrolled: more to the right, nothing to the left");
  de1366.scrollLeft = 48; markScrollEdges(de1366);
  assert.deepEqual([...de1366.a].sort(), ["data-scrolled"], "scrolled to the end: Total casts no shadow");
  de1366.scrollLeft = 20; markScrollEdges(de1366);
  assert.deepEqual([...de1366.a].sort(), ["data-more", "data-scrolled"]);
  const fits = wrap(0, 922, 922); markScrollEdges(fits);
  assert.equal(fits.a.size, 0, "a grid that fits is marked with nothing");
  markScrollEdges(null);   // no grid yet: no throw
} finally {
  await vite.close();
}

// ── 1. the sticky Total, in the row's own face ──
const rule = (selector) => {
  const at = css.indexOf(selector + " {");
  assert.ok(at >= 0, `rule ${selector}`);
  return css.slice(at, css.indexOf("}", at) + 1);
};
assert.match(rule(".es2-table thead th:last-child, .es2-table tbody td.es2-total"), /position: sticky; right: 0; z-index: 1;/);
assert.match(rule(".es2-table thead th:last-child"), /z-index: 3/, "the header's Total stays over the column's cells");
const CARD = "var(--surface-pop, var(--paper-bright))";
assert.ok(rule(".es2-table tbody tr[data-estimate-line] > td.es2-total").includes(CARD), "a line's Total is the card");
const hover = rule('.es2-table tbody tr[data-estimate-line]:is(:hover, [aria-selected="true"]) > td.es2-total');
assert.ok(hover.includes("color-mix(in srgb, var(--cobalt) 5%, transparent)") && hover.includes(CARD), "hover / selected: the row's tint over the card");
assert.ok(css.includes(".es2-table tbody tr[data-estimate-line][aria-selected=\"true\"], .es2-table tbody tr[data-estimate-line]:hover { background: color-mix(in srgb, var(--cobalt) 5%, transparent); }"),
  "the tint the sticky cell repeats is the row's");
const band = rule(".es2-table tbody tr[data-group]:not(:hover) > td.es2-total");
assert.ok(band.includes("color-mix(in srgb, var(--ink) 3.5%, transparent)") && band.includes(CARD), "a group's Total: the group band over the card");
assert.match(css, /\.eg-table tbody tr\[data-group\]:hover > td,/, "a hovered group's band (var(--set-sheet), opaque) stays the shared rule");
assert.match(css, /\.eg-wrap\[data-more\] \.es2-table :is\(thead th:last-child, td\.es2-total\) \{ box-shadow: -8px 0 10px -8px/);
assert.match(css, /\.es2-table :is\(th, td\)\[data-check\] \{ left: auto; \}/, "the selection boxes scroll with the item");
assert.match(css, /\.eg-wrap\[data-scrolled\] \.es2-table :is\(td\.eg-item, th\.eg-item-h\) \{ box-shadow: none; clip-path: none; \}/);
// the sticky cells come after the rule that clears every cell of a hovered / selected line
const clear = css.indexOf('.es2-table tbody tr[data-estimate-line][aria-selected="true"] > td, .es2-table tbody tr[data-estimate-line]:hover > td { background: transparent; }');
assert.ok(clear > 0 && clear < css.indexOf(".es2-table tbody tr[data-estimate-line] > td.es2-total {"));
const wb = read("components/EstimateWorkbench.jsx");
assert.match(wb, /const onWrapScroll = \(e\) => markScrollEdges\(e\.currentTarget\);/);
assert.ok((wb.match(/markScrollEdges\(/g) || []).length >= 4, "marked on scroll, on resize and after each layout");
assert.match(wb, /<td data-num="" className="es2-total">\{amountCell\(col\)\}<\/td>/, "a line's Total cell");
assert.match(wb, /<td data-num="" className="es2-total">\{gtotal \? live\(gtotal\) : ""\}<\/td>/, "a group's Total cell");

// ── 1. a line's status wraps, never "Brau…" ──
assert.match(rule(".es2-meta:not([data-labor-offer])"), /flex-wrap: wrap;.*overflow: visible;/);
assert.match(rule(".es2-meta:not([data-labor-offer]) > span:not(.es2-pill)"), /flex: 0 1 auto; min-width: 0; white-space: normal; overflow-wrap: normal;/);

// ── 2. the Bid total card's chips wrap inside the card ──
const chip = rule(".es2-side > .es2-chips > .eg-chip");
for (const want of ["max-width: 100%", "height: auto", "min-height: 30px", "flex-wrap: wrap", "white-space: normal", "box-sizing: border-box"]) assert.ok(chip.includes(want), `chip: ${want}`);
assert.match(wb, /className="eg-chip is-change" role="status" data-testid="labor-unpriced"/, "the labor chip is a chip of the Bid total card");
console.log("estimate sticky Total, status wrap, labor chip wrap, unassigned tab label: ok");
