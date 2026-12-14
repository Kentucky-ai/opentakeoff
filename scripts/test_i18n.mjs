// Language switching (frontend/src/i18n): every key in every language, no hard-coded copy, the markup-in-a-sentence
// parser, the language chooser, the MCP server and backend never pulling the translator in (their output stays English),
// and a few screens rendered server-side in Spanish and French.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fe = path.join(root, "frontend");
const run = (script, ...args) => execFileSync(process.execPath, [path.join(root, "scripts", script), ...args], { cwd: root, encoding: "utf8" });

// 1. every key the code uses is in en.json; Spanish and French have every key; every language's entries are well formed
// (same named placeholders and tags, tags nested, no key en.json lacks). A newer language may miss keys: a warning.
const report = run("i18n_catalog.mjs", "--check");
assert.match(report, /es: (\d+)\/\1 translated, 0 stale, 0 problem/, report);
assert.match(report, /fr: (\d+)\/\1 translated, 0 stale, 0 problem/, report);
const en = JSON.parse(fs.readFileSync(path.join(fe, "src/locales/en.json"), "utf8"));
const codes = fs.readdirSync(path.join(fe, "src/locales")).filter((f) => f.endsWith(".json")).map((f) => f.slice(0, -5));
for (const code of ["pt-BR", "hi", "ru", "de", "pl", "vi", "zh-Hans", "ja", "ko", "it"]) assert.ok(codes.includes(code), `no locales/${code}.json`);
const { checkLocale, STRICT_COMPLETE, nestingProblem } = await import("./i18n_catalog.mjs");
for (const code of codes.filter((c) => c !== "en")) {
  const table = JSON.parse(fs.readFileSync(path.join(fe, `src/locales/${code}.json`), "utf8"));
  const { missing, problems } = checkLocale(code, Object.keys(en), table);
  assert.deepEqual(problems, [], `${code}.json has malformed entries`);
  if (STRICT_COMPLETE.includes(code)) assert.deepEqual(missing, [], `${code}.json misses ${missing.length} key(s)`);
  assert.match(report, new RegExp(`${code}: \\d+/${Object.keys(en).length} translated`), `${code} not in the report`);
}
// the check itself: missing is only counted, malformed entries and keys English lacks are problems
const keys = ["Save", "Open <0>Settings</0>", "{{count_}} sheets", "{{v1}} sheet{{v2}}"];
const lenient = checkLocale("xx", keys, { Save: "Speichern", "{{count_}} sheets": "" });
assert.equal(lenient.missing.length, 3);
assert.deepEqual(lenient.problems, []);
const bad = checkLocale("xx", keys, { "Open <0>Settings</0>": "<0>Einstellungen öffnen", "{{count_}} sheets": "{{n}} Blätter", "Gone": "Weg", "{{v1}} sheet{{v2}}": "Blatt" });
assert.equal(bad.problems.length, 3, bad.problems.join("\n"));
assert.ok(bad.problems.some((p) => /tags differ/.test(p)) && bad.problems.some((p) => /placeholders differ/.test(p)) && bad.problems.some((p) => /not in en.json/.test(p)));
assert.equal(nestingProblem("<1>a</1><0>b</0>"), null);
assert.match(checkLocale("xx", ["<0>a</0> <1>b</1>"], { "<0>a</0> <1>b</1>": "<0>a<1></0>b</1>" }).problems[0], /broken tags/);

// 2. no hard-coded user-facing copy in JSX
run("check_i18n_strings.mjs");

// 3. the translator: English needs no file, a missing key falls back to the English text, values interpolate unescaped
const { default: i18n, tx, pickLanguage, appLocale, isEnglish, formatNumber, formatCurrency } = await import("../frontend/src/i18n/index.js");
assert.equal(tx("Save"), "Save");
assert.equal(tx("Saved {{name}} to your library.", { name: "R&D <tile>" }), "Saved R&D <tile> to your library.");
assert.equal(appLocale(), "en-US");
assert.equal(isEnglish(), true);
assert.equal(pickLanguage(["es-MX"], ["en", "es", "fr"]), "es");
assert.equal(pickLanguage(["de", "fr-CA"], ["en", "es", "fr"]), "fr");
assert.equal(pickLanguage(["de-DE"], ["en", "es", "fr"]), "en");
assert.equal(pickLanguage([""], ["en", "es", "fr"]), "en");
// regional and script variants: Brazilian Portuguese and Simplified Chinese answer their whole language
const ALL = ["en", "de", "es", "fr", "hi", "it", "ja", "ko", "pl", "pt-BR", "ru", "vi", "zh-Hans"];
for (const [want, got] of [[["pt-BR"], "pt-BR"], [["pt-br"], "pt-BR"], [["pt"], "pt-BR"], [["pt-PT"], "pt-BR"], [["pt_BR"], "pt-BR"],
  [["zh-CN"], "zh-Hans"], [["zh"], "zh-Hans"], [["zh-Hans"], "zh-Hans"], [["zh-hans-CN"], "zh-Hans"], [["zh-SG"], "zh-Hans"],
  [["de-AT"], "de"], [["ja-JP"], "ja"], [["ko-KR"], "ko"], [["hi-IN"], "hi"], [["ru-RU"], "ru"], [["pl-PL"], "pl"], [["vi-VN"], "vi"],
  [["it-CH"], "it"], [["sv-SE", "pt-BR"], "pt-BR"], [["sv-SE"], "en"]]) assert.equal(pickLanguage(want, ALL), got, want.join());
const { canonicalLanguage, languageName, LANGUAGE_NAMES } = await import("../frontend/src/i18n/index.js");
assert.equal(canonicalLanguage("pt-br", ALL), "pt-BR");
assert.equal(canonicalLanguage("ZH-HANS", ALL), "zh-Hans");
assert.equal(canonicalLanguage("pt", ALL), null);
// the picker names every language in its own words
for (const code of ALL) assert.ok(LANGUAGE_NAMES[code], `no native name for ${code}`);
assert.equal(languageName("pt-BR"), "Português (Brasil)");
assert.equal(languageName("zh-Hans"), "简体中文");
assert.equal(languageName("de"), "Deutsch");

// a missing or empty translation shows the English (i18next fallbackLng + returnEmptyString: false)
i18n.addResourceBundle("de", "translation", { Save: "Speichern", Cancel: "" }, true, true);
await i18n.changeLanguage("de");
assert.equal(tx("Save"), "Speichern");
assert.equal(tx("Cancel"), "Cancel");
assert.equal(tx("Not translated yet {{n}}", { n: 2 }), "Not translated yet 2");
await i18n.changeLanguage("en");

// 4. the MCP server and the backend import frontend modules for their numbers and tool output; none of those may reach
// the translator (an agent's tool results and the API stay English whatever the person picked)
const seeds = [];
const walk = (d) => { for (const e of fs.readdirSync(d, { withFileTypes: true })) { const p = path.join(d, e.name); if (e.isDirectory()) { if (e.name !== "node_modules") walk(p); } else if (/\.(m?js|ts|cjs)$/.test(e.name)) seeds.push(p); } };
for (const d of ["mcp", "backend"]) if (fs.existsSync(path.join(root, d))) walk(path.join(root, d));
const seen = new Set();
const importRe = /(?:import|export)\s[^'"]*?from\s*["']([^"']+)["']|import\(\s*["']([^"']+)["']\s*\)|import\s*["']([^"']+)["']/g;
const visit = (f) => {
  if (seen.has(f) || !fs.existsSync(f)) return;
  seen.add(f);
  for (const m of fs.readFileSync(f, "utf8").matchAll(importRe)) {
    const s = m[1] || m[2] || m[3];
    if (!s.startsWith(".")) continue;
    let t = path.resolve(path.dirname(f), s);
    if (!fs.existsSync(t)) for (const ext of [".js", ".mjs", ".ts"]) if (fs.existsSync(t + ext)) { t += ext; break; }
    visit(t);
  }
};
seeds.forEach(visit);
const shared = [...seen].filter((f) => f.includes(`${path.sep}frontend${path.sep}src${path.sep}`));
const leaks = shared.filter((f) => f.includes(`${path.sep}i18n${path.sep}`));
assert.deepEqual(leaks.map((f) => path.relative(root, f)), [], "the MCP/backend closure reaches the translator");

// 5. a few screens, rendered in Spanish and French
const { createServer } = await import(path.join(fe, "node_modules/vite/dist/node/index.js"));
const vite = await createServer({ root: fe, configFile: false, logLevel: "silent", appType: "custom",
  server: { middlewareMode: true, hmr: false }, optimizeDeps: { noDiscovery: true, include: [] } });
try {
  const requireFe = createRequire(path.join(fe, "package.json"));
  const { renderToString } = requireFe("react-dom/server");
  const React = requireFe("react");
  const ssrI18n = (await vite.ssrLoadModule("/src/i18n/index.js")).default;

  // <Tx>: numbered tags wrap the given elements, self-closing ones take values; a translation may reorder them
  const { Tx, parseTx } = await vite.ssrLoadModule("/src/i18n/Tx.jsx");
  assert.ok(JSON.stringify(parseTx("Open <0>Settings</0> and <1/> it.")).includes("Settings"));
  const txHtml = renderToString(React.createElement(Tx, { k: "Open <0>Settings</0>, then <1/>.", c: [React.createElement("b"), "go"] }));
  assert.equal(txHtml.replace(/<!-- -->/g, ""), "Open <b>Settings</b>, then go.");
  const screens = [
    ["/src/components/LanguagePicker.jsx", {}, ["Language", "Browser language"]],
    ["/src/components/ListMore.jsx", { total: 40, shown: 10, onLimit: () => {} }, ["Show all"]],
    ["/src/components/ConfirmDeleteProjectDialog.jsx", { project: { name: "Clinic" }, onClose: () => {}, onConfirm: () => {} }, []],
  ];
  for (const code of ["es", "fr"]) {
    const table = JSON.parse(fs.readFileSync(path.join(fe, `src/locales/${code}.json`), "utf8"));
    ssrI18n.addResourceBundle(code, "translation", table, true, true);
    await ssrI18n.changeLanguage(code);
    for (const [file, props, english] of screens) {
      const mod = await vite.ssrLoadModule(file);
      const html = renderToString(React.createElement(mod.default, props));
      assert.ok(html.length > 0, `${file} rendered nothing in ${code}`);
      for (const word of english) {
        assert.ok(html.includes(table[word]), `${file} in ${code} lacks “${table[word]}”`);
        assert.ok(!html.includes(`>${word}<`), `${file} in ${code} still shows “${word}”`);
      }
    }
    // the setup sheet index (lib/setupModel.js) labels its merged price sheet through tx (it once stayed English)
    const setup = await vite.ssrLoadModule("/src/lib/setupModel.js");
    const priceRow = setup.sheetIndexItems({ sheets: [{ id: "cost_data", status: "none" }, { id: "import", status: "done" }] }).find((r) => r.id === "cost_data");
    assert.equal(priceRow.label, table["Cost data & import"], `the setup index's price sheet label is not translated in ${code}`);
    // the assistant's step labels (lib/assistantTurns.js STEP, kept English for the backend's parity test) show translated
    const turns = await vite.ssrLoadModule("/src/lib/assistantTurns.js");
    assert.equal(turns.stepLabel("trace_room"), table["Tracing a room"]);
    assert.equal(turns.stepLabel("one_click"), table["Tracing a room"]);
    assert.equal(turns.stepLabel("edit_annotation"), table["Editing a note"]);
    assert.equal(turns.STEP.trace_room, "Tracing a room");
    // the Kentucky AI company role in Settings › Account & AI (lib/signedInAs.js companyRole) reads in the language (it showed "owner")
    const who = await vite.ssrLoadModule("/src/lib/signedInAs.js");
    for (const [role, word] of [["owner", "Owner"], ["admin", "Admin"], ["member", "Member"]]) {
      assert.equal(who.companyRole(role), table[word], `the ${role} role is not translated in ${code}`);
    }
    // numbers and money follow the language; units do not
    const idx = await vite.ssrLoadModule("/src/i18n/index.js");
    assert.equal(idx.appLocale(), code);
    assert.equal(idx.formatNumber(1234.5), new Intl.NumberFormat(code).format(1234.5));
    assert.ok(/1[\s  .]?234,50/.test(idx.formatCurrency(1234.5, "USD")), idx.formatCurrency(1234.5, "USD"));
  }
  await ssrI18n.changeLanguage("en");
} finally {
  await vite.close();
}
assert.equal(i18n.language, "en");
void formatNumber; void formatCurrency;
console.log("i18n ok");
