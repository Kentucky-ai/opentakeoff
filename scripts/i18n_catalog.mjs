#!/usr/bin/env node
// The app's message catalogue (frontend/src/locales). Keys are the English text, so the catalogue is read from the code:
// every tx("…") call, every <Tx k="…" />, the nouns given to the plural(n, "sheet") helpers, and the string values of an
// object literal whose declaration carries a "// i18n: translate values" comment (a label table read through tx() at render).
//
//   node scripts/i18n_catalog.mjs            report: keys in the code, and per language what is missing or stale
//   node scripts/i18n_catalog.mjs --write    rewrite locales/en.json from the code (the list a translator starts from)
//   node scripts/i18n_catalog.mjs --prune    drop each language's entries for strings the code no longer has
//   node scripts/i18n_catalog.mjs --check    exit 1 unless en.json matches the code and every language's entries are well
//                                             formed: the same {{placeholders}} and <0>tags</0> as the English, tags
//                                             properly nested, no key en.json lacks. A language missing keys is only a
//                                             warning with a count (the app shows those in English), except the
//                                             languages in STRICT_COMPLETE, which must have every key.
//   node scripts/i18n_catalog.mjs --todo es  print the keys es.json lacks, as a JSON object to translate
//
// Adding a language: an empty locales/<code>.json ({}) and its name in LANGUAGE_NAMES (i18n/index.js); the app offers it
// in Settings (i18n/load.js finds every file in locales/). scripts/i18n_sync.py fills it (machine translation, or
// --export-missing / --import batches for a translator); see docs/I18N.md.
import { readFileSync, readdirSync, writeFileSync, existsSync } from "node:fs";
import { join, relative, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SRC = join(ROOT, "frontend", "src");
const LOCALES = join(SRC, "locales");
const require = createRequire(join(ROOT, "frontend", "package.json"));
const { parse } = require("@babel/parser");

export function sourceFiles(dir = SRC, acc = []) {
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    const p = join(dir, e.name);
    if (e.isDirectory()) { if (!["locales", "node_modules"].includes(e.name)) sourceFiles(p, acc); }
    else if (/\.(jsx?|mjs)$/.test(e.name) && !/\.worker\.js$/.test(e.name)) acc.push(p);
  }
  return acc;
}

export function parseFile(file, code = readFileSync(file, "utf8")) {
  return parse(code, { sourceType: "module", plugins: ["jsx", "topLevelAwait"], errorRecovery: true });
}

function visit(node, fn) {
  if (!node || typeof node.type !== "string") return;
  fn(node);
  for (const k of Object.keys(node)) {
    if (k === "loc" || k === "extra" || k === "leadingComments" || k === "trailingComments") continue;
    const v = node[k];
    if (Array.isArray(v)) for (const x of v) { if (x && typeof x.type === "string") visit(x, fn); }
    else if (v && typeof v.type === "string") visit(v, fn);
  }
}
export { visit };

const literal = (n) => !n ? null : n.type === "StringLiteral" ? n.value
  : n.type === "TemplateLiteral" && n.expressions.length === 0 ? n.quasis[0].value.cooked
  : n.type === "JSXExpressionContainer" ? literal(n.expression) : null;

/** Every key the code asks for: Map key -> [files]. */
export function collectKeys(files = sourceFiles()) {
  const keys = new Map();
  const add = (k, f) => { if (k == null || k === "") return; if (!keys.has(k)) keys.set(k, new Set()); keys.get(k).add(relative(SRC, f)); };
  for (const f of files) {
    if (f.includes(`${join("src", "i18n")}`)) continue;
    let ast;
    try { ast = parseFile(f); } catch { continue; }
    visit(ast.program, (n) => {
      if (n.type === "CallExpression") {
        const c = n.callee;
        const name = c.type === "Identifier" ? c.name : c.type === "MemberExpression" && !c.computed ? c.property.name : "";
        if (name === "tx") add(literal(n.arguments[0]), f);
        if (/^plural$/.test(name) && n.arguments.length >= 2) {
          const one = literal(n.arguments[1]);
          if (one != null) { add(one, f); add(literal(n.arguments[2]) ?? `${one}s`, f); }
        }
      } else if ((n.type === "VariableDeclaration" || n.type === "ExportNamedDeclaration")
                 && (n.leadingComments || []).some((c) => /i18n: translate values/.test(c.value))) {
        const decl = n.type === "ExportNamedDeclaration" ? n.declaration : n;
        for (const d of decl?.declarations || []) {
          if (d.init?.type !== "ObjectExpression") continue;
          for (const prop of d.init.properties) if (prop.type === "ObjectProperty") add(literal(prop.value), f);
        }
      } else if (n.type === "JSXOpeningElement" && n.name.type === "JSXIdentifier" && n.name.name === "Tx") {
        const k = n.attributes.find((a) => a.type === "JSXAttribute" && a.name.name === "k");
        if (k) add(literal(k.value), f);
      }
    });
  }
  return keys;
}

export const placeholders = (s) => [...new Set([...String(s).matchAll(/\{\{\s*([\w.]+)\s*\}\}/g)].map((m) => m[1]))].sort();   // a value may repeat
export const tags = (s) => [...String(s).matchAll(/<\/?\d+\/?>/g)].map((m) => m[0]).sort();

/** Languages that must stay complete (they shipped complete); any other language may miss keys (they show in English). */
export const STRICT_COMPLETE = ["es", "fr"];

/** "<0> is never closed" and the like, or null when the numbered tags nest properly. */
export function nestingProblem(s) {
  const stack = [];
  for (const m of String(s).matchAll(/<(\/?)(\d+)(\/?)>/g)) {
    if (m[3]) continue;
    if (m[1]) { if (stack.pop() !== m[2]) return `</${m[2]}> closes nothing open`; }
    else stack.push(m[2]);
  }
  return stack.length ? `<${stack.at(-1)}> is never closed` : null;
}

export function readLocale(code) {
  return JSON.parse(readFileSync(join(LOCALES, `${code}.json`), "utf8"));
}
export const localeCodes = () => readdirSync(LOCALES).filter((f) => f.endsWith(".json")).map((f) => f.slice(0, -5)).sort();

/** i18next's plural suffixes: "<key>_one", "_few", "_many"… A language file may carry the forms its language has
 *  (Intl.PluralRules) beside a key the code passes a count with (tx(key, { count })). */
export const PLURAL_FORM = /^([\s\S]+)_(zero|one|two|few|many|other)$/;
export function pluralForms(code) {
  try { return new Intl.PluralRules(code).resolvedOptions().pluralCategories; } catch { return []; }
}

/** One language's table against the English keys: `missing` (absent or empty: shown in English), `stale` (keys en.json
 *  lacks) and `problems` (malformed entries: placeholders or tags differ, tags badly nested). */
export function checkLocale(code, englishKeys, table = readLocale(code)) {
  const problems = [];
  const english = new Set(englishKeys);
  const missing = englishKeys.filter((k) => typeof table[k] !== "string" || !table[k].trim());
  // a plural form ("<key>_few"): one of the language's own categories, next to a key the code has (lib/vocabulary.js plural)
  const forms = pluralForms(code);
  const formOf = (k) => { const m = PLURAL_FORM.exec(k); return m && english.has(m[1]) && forms.includes(m[2]) ? m[1] : null; };
  const stale = Object.keys(table).filter((k) => !english.has(k) && !formOf(k));
  for (const k of [...englishKeys, ...Object.keys(table).filter((x) => formOf(x))]) {
    const v = table[k];
    if (v === undefined || (typeof v === "string" && !v.trim())) continue;
    if (typeof v !== "string") { problems.push(`${code}: not a string for ${JSON.stringify(k)}`); continue; }
    // A translation must keep every named placeholder and add none. The positional {{v1}}… values the extractor made
    // are English grammar (a plural "s", "is"/"are") that another language may express differently, so they may be dropped.
    const want = placeholders(formOf(k) ?? k), have = placeholders(v);
    if (have.some((p) => !want.includes(p)) || want.some((p) => !/^v\d+$/.test(p) && !have.includes(p))) problems.push(`${code}: placeholders differ in ${JSON.stringify(k)} → ${JSON.stringify(v)}`);
    if (tags(v).join() !== tags(formOf(k) ?? k).join()) problems.push(`${code}: tags differ in ${JSON.stringify(k)} → ${JSON.stringify(v)}`);
    else if (nestingProblem(v) && !nestingProblem(k)) problems.push(`${code}: broken tags (${nestingProblem(v)}) in ${JSON.stringify(k)} → ${JSON.stringify(v)}`);
  }
  for (const k of stale.slice(0, 50)) problems.push(`${code}: key not in en.json: ${JSON.stringify(k)}`);
  return { missing, stale, problems };
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const args = process.argv.slice(2);
  const keys = collectKeys();
  const sorted = [...keys.keys()].sort((a, b) => a.localeCompare(b, "en"));
  const english = Object.fromEntries(sorted.map((k) => [k, k]));
  if (args.includes("--write")) {
    writeFileSync(join(LOCALES, "en.json"), JSON.stringify(english, null, 1) + "\n");
    console.log(`en.json: ${sorted.length} keys`);
  }
  if (args.includes("--prune")) {
    // drop every language's entries for strings the code no longer has (the public build: private screens' strings go)
    for (const code of localeCodes().filter((c) => c !== "en")) {
      const table = readLocale(code);
      const kept = Object.fromEntries(Object.entries(table).filter(([k]) => keys.has(k) || (PLURAL_FORM.test(k) && keys.has(PLURAL_FORM.exec(k)[1]))));
      if (Object.keys(kept).length !== Object.keys(table).length) writeFileSync(join(LOCALES, `${code}.json`), JSON.stringify(kept, null, 1) + "\n");
    }
  }
  const todo = args.indexOf("--todo");
  if (todo >= 0) {
    const code = args[todo + 1];
    const table = existsSync(join(LOCALES, `${code}.json`)) ? readLocale(code) : {};
    console.log(JSON.stringify(Object.fromEntries(sorted.filter((k) => !(k in table)).map((k) => [k, ""])), null, 1));
    process.exit(0);
  }
  let bad = 0;
  const en = existsSync(join(LOCALES, "en.json")) ? readLocale("en") : {};
  const enKeys = Object.keys(en);
  const notInEn = sorted.filter((k) => !(k in en)), gone = enKeys.filter((k) => !keys.has(k));
  if (notInEn.length || gone.length) {
    bad++;
    console.error(`en.json is out of date: ${notInEn.length} new key(s), ${gone.length} unused (run node scripts/i18n_catalog.mjs --write)`);
    for (const k of notInEn.slice(0, 20)) console.error(`  + ${JSON.stringify(k)}  (${[...keys.get(k)].join(", ")})`);
    for (const k of gone.slice(0, 20)) console.error(`  - ${JSON.stringify(k)}`);
  }
  for (const code of localeCodes().filter((c) => c !== "en")) {
    const { missing, stale, problems } = checkLocale(code, sorted);
    const strict = STRICT_COMPLETE.includes(code);
    console.log(`${code}: ${sorted.length - missing.length}/${sorted.length} translated, ${stale.length} stale, ${problems.length} problem(s)`);
    if (problems.length || (strict && missing.length)) bad++;
    if (missing.length && !strict) console.log(`  warning: ${code} misses ${missing.length} translation(s); they show in English (python scripts/i18n_sync.py)`);
    if (strict) for (const k of missing.slice(0, 10)) console.error(`  missing in ${code}: ${JSON.stringify(k)}`);
    for (const p of problems.slice(0, 20)) console.error(`  ${p}`);
  }
  console.log(`${sorted.length} keys in the code`);
  if (args.includes("--check") && bad) process.exit(1);
}
