// Theme guard (UX sweep 20). Two things went wrong in dark mode and must not come back:
//   1. a stylesheet or component read var(--x) for a custom property nobody defines (--surface, --border, --accent ...): the
//      literal fallback applied in BOTH themes, so cards stayed white under dark-mode ink. Every var(--x) must name a token
//      that is declared somewhere (a CSS declaration, or a style object / setProperty in a component).
//   2. a literal background colour (hex, rgb(), hsl(), white, black) outside tokens.css, which ignores the theme. The ones that
//      are deliberate (media wells that must stay white like PDF pages, the always-dark canvas chrome, scrims, brand and trade
//      swatches) are listed in scripts/css_literal_background_allowlist.json; anything else must use a token, or be added there
//      on purpose, in review.
//   node scripts/test_css_tokens.mjs            check
//   node scripts/test_css_tokens.mjs --update   rewrite the allow-list from the current source (review the diff!)
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const SRC = path.join(ROOT, "frontend", "src");
const ALLOW = path.join(path.dirname(fileURLToPath(import.meta.url)), "css_literal_background_allowlist.json");
const files = [];
(function walk(d) {
  for (const e of fs.readdirSync(d, { withFileTypes: true })) {
    const p = path.join(d, e.name);
    if (e.isDirectory()) walk(p); else if (/\.(css|jsx?)$/.test(e.name)) files.push(p);
  }
})(SRC);
for (const f of fs.readdirSync(path.join(ROOT, "frontend", "public"))) if (/\.(css|js)$/.test(f)) files.push(path.join(ROOT, "frontend", "public", f));
const rel = (f) => path.relative(ROOT, f).replace(/\\/g, "/");
const read = (f) => fs.readFileSync(f, "utf8");
const noComments = (t, f) => (/\.css$/.test(f) ? t.replace(/\/\*[\s\S]*?\*\//g, "") : t.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`])\/\/[^\n]*/g, "$1"));

// ── 1. every var(--x) names a defined token ──────────────────────────────────────────────────────────
const defined = new Set(), used = new Map();
for (const f of files) {
  const t = noComments(read(f), f);
  for (const m of t.matchAll(/(?<![\w-])(--[A-Za-z][\w-]*)\s*:/g)) defined.add(m[1]);
  for (const m of t.matchAll(/["'`](--[A-Za-z][\w-]*)["'`]/g)) defined.add(m[1]);
  for (const m of t.matchAll(/var\(\s*(--[A-Za-z][\w-]*)/g)) { if (!used.has(m[1])) used.set(m[1], new Set()); used.get(m[1]).add(rel(f)); }
}
const undefinedTokens = [...used].filter(([k]) => !defined.has(k)).map(([k, v]) => `${k}  (read in ${[...v].slice(0, 3).join(", ")})`);
assert.deepEqual(undefinedTokens, [], "custom properties read but never defined (define them in frontend/src/styles/tokens.css for both themes, or use a real token):\n  " + undefinedTokens.join("\n  "));

// ── 2. no new literal background colour outside tokens.css ───────────────────────────────────────────
const LITERAL = /#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(|\bwhite\b|\bblack\b/;
const stripVar = (v) => { let out = "", depth = 0, i = 0; while (i < v.length) { if (v.startsWith("var(", i)) { depth = 1; i += 4; while (i < v.length && depth) { if (v[i] === "(") depth++; else if (v[i] === ")") depth--; i++; } } else out += v[i++]; } return out; };
const found = new Map();
const note = (f, decl) => { const k = `${rel(f)} :: ${decl.replace(/\s+/g, " ").trim()}`; found.set(k, (found.get(k) || 0) + 1); };
for (const f of files) {
  if (/tokens\.css$/.test(f) || /theme-init\.js$/.test(f)) continue;
  const t = noComments(read(f), f);
  if (/\.css$/.test(f)) {
    for (const m of t.matchAll(/(?:^|[;{\s])(background(?:-color)?)\s*:\s*([^;{}]+)/g)) if (LITERAL.test(stripVar(m[2]))) note(f, `${m[1]}: ${m[2].replace(/\s*!important\s*$/, "")}`);
  } else {
    for (const m of t.matchAll(/\b(background|backgroundColor)\s*:\s*(["'`])([^"'`\n]*)\2/g)) if (LITERAL.test(stripVar(m[3]))) note(f, `${m[1]}: ${m[3]}`);
  }
}
const sorted = Object.fromEntries([...found].sort(([a], [b]) => a.localeCompare(b)));
if (process.argv.includes("--update")) { fs.writeFileSync(ALLOW, JSON.stringify(sorted, null, 1) + "\n"); console.log(`allow-list rewritten: ${found.size} entries`); process.exit(0); }
const allow = JSON.parse(read(ALLOW));
const fresh = [...found].filter(([k, n]) => (allow[k] || 0) < n).map(([k]) => k);
assert.deepEqual(fresh, [], "a literal background colour ignores the theme (dark mode shows it as-is). Use a token from tokens.css (--paper-cream, --paper-bright, --paper-shadow, --surface, --c-*, a color-mix of them), or, if it is deliberate (a media well, always-dark chrome, a scrim, a swatch), add it to scripts/css_literal_background_allowlist.json:\n  " + fresh.join("\n  "));
console.log(`css tokens ok: ${defined.size} tokens defined, ${used.size} read, ${found.size} deliberate literal backgrounds`);
