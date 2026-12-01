#!/usr/bin/env node
// Fails on hard-coded user-facing strings in the app's components: JSX text and copy attributes (title, placeholder,
// aria-label, alt, label) must go through the i18n layer — tx("…") or <Tx k="…" /> (frontend/src/i18n).
//
//   node scripts/check_i18n_strings.mjs                 every .jsx file under frontend/src
//   node scripts/check_i18n_strings.mjs --changed [ref] only files changed against ref (default: origin/main), for a PR
//   node scripts/check_i18n_strings.mjs file.jsx …      these files
//
// What is not copy and may stay literal: brand and product names, units of measure (SF, LF, ft…), symbols and
// punctuation, numbers, and placeholder examples of data (emails, URLs, dimensions). Anything else that really must stay
// English (a code sample, a keyboard key) takes an `// i18n-ignore` comment on the line before or the same line.
import { readFileSync } from "node:fs";
import { join, relative, resolve } from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { parseFile, sourceFiles, visit } from "./i18n_catalog.mjs";

const ROOT = join(fileURLToPath(new URL(".", import.meta.url)), "..");
const SRC = join(ROOT, "frontend", "src");
// Developer-only screens (the /dev/set design gallery) are not shipped copy.
const SKIP = [/[\\/]i18n[\\/]/, /[\\/]locales[\\/]/, /SetGallery\.jsx$/];
const COPY_ATTRS = new Set(["title", "placeholder", "aria-label", "alt", "label", "aria-description", "aria-roledescription", "aria-valuetext"]);
// Names, units and tokens that read the same in every language.
const KEEP = new Set(["OpenTakeoff", "OpenTakeoff Premium", "Kentucky AI", "Kentucky", "Claude", "ChatGPT", "Gemini", "Codex",
  "Cursor", "Bluebeam", "Excel", "QuickBooks", "Procore", "Sage", "Windows", "macOS", "Linux", "Outlook", "Gmail", "Microsoft",
  "Google", "Slack", "Dropbox", "OneDrive", "iCloud", "MCP", "AI", "API", "PDF", "DXF", "DWG", "CSV", "XLSX", "ZIP", "JSON", "URL",
  "ID", "OK", "SKU", "CSI", "RFI", "PO", "GC", "IFC", "BIM", "CAD", "OCR", "LLM", "SF", "LF", "SY", "EA", "CY", "CF", "LS", "HR",
  "ft", "in", "m", "mm", "cm", "yd", "sf", "lf", "sy", "ea", "cy", "ft²", "m²", "yd²", "ft³", "m³", "x", "×", "px", "pt", "Ctrl",
  "Cmd", "Shift", "Alt", "Esc", "Enter", "Tab", "Space", "Del", "Delete", "Backspace", "Home", "End", "PgUp", "PgDn", "AM", "PM",
  "USD", "EUR", "GBP", "CAD", "Q", "ft-in", "SQ FT", "LF/SF", "SF/LF", "dB", "kg", "lb", "lbs", "gal", "hr", "hrs", "h", "min",
  "s", "ms", "Hz", "V", "A", "W", "kW", "GB", "MB", "KB", "TB", "Teams", "Plan Indexer", "OIDC", "OAuth", "PKCE", "HTTP", "HTTPS", "SVG", "PNG", "JPG"]);

const letters = /\p{L}/u;
function isCopy(text) {
  const t = text.trim();
  if (!letters.test(t)) return false;
  if (KEEP.has(t)) return false;
  const words = t.split(/[\s·/,()–—-]+/).filter((w) => letters.test(w));
  if (words.length && words.every((w) => KEEP.has(w) || KEEP.has(w.replace(/[.:]$/, "")))) return false;
  if (/^[\p{L}]$/u.test(t)) return false;                                   // a single letter (a key cap, a grid line)
  if (/^[\d\s.,:;'"+\-*/×x%()#°]+[\p{L}]{0,3}[²³]?$/u.test(t)) return false;  // 12'6", 3/8", 24x48, 45°, 1.5 in
  if (/^[\w.+-]+@[\w.-]+$/.test(t) || /^(https?:|www\.|\/)/.test(t) || /^[\w-]+(\.[\w-]+)+$/.test(t)) return false;   // emails, URLs, domains, paths
  if (/^[A-Z]{1,3}-?\d+([.-]\d+)*$/.test(t)) return false;                   // sheet numbers: A101, A-101, FP1.1
  return true;
}
const cleanJSXText = (raw) => raw.split(/\r\n|\n|\r/).map((l, i, a) => {
  let s = l.replace(/\t/g, " ");
  if (i > 0) s = s.replace(/^ +/, "");
  if (i < a.length - 1) s = s.replace(/ +$/, "");
  return s;
}).filter(Boolean).join(" ");

export function checkFile(file, code = readFileSync(file, "utf8")) {
  const out = [];
  let ast;
  try { ast = parseFile(file, code); } catch (e) { return [`${relative(ROOT, file)}: does not parse (${e.message})`]; }
  const lines = code.split("\n");
  const ignored = (line) => /i18n-ignore/.test(lines[line - 1] || "") || /i18n-ignore/.test(lines[line - 2] || "");
  visit(ast.program, (n) => {
    if (n.type === "JSXText") {
      const text = cleanJSXText(n.value);
      if (isCopy(text) && !ignored(n.loc.start.line)) out.push(`${relative(ROOT, file)}:${n.loc.start.line}  text ${JSON.stringify(text.trim().slice(0, 80))}`);
    } else if (n.type === "JSXAttribute" && n.value && COPY_ATTRS.has(n.name.name)) {
      const v = n.value.type === "StringLiteral" ? n.value.value
        : n.value.type === "JSXExpressionContainer" && n.value.expression.type === "StringLiteral" ? n.value.expression.value : null;
      if (v != null && isCopy(v) && !ignored(n.loc.start.line)) out.push(`${relative(ROOT, file)}:${n.loc.start.line}  ${n.name.name}=${JSON.stringify(v.slice(0, 80))}`);
    }
  });
  return out;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const args = process.argv.slice(2);
  let files;
  const ci = args.indexOf("--changed");
  if (ci >= 0) {
    const ref = args[ci + 1] && !args[ci + 1].startsWith("-") ? args[ci + 1] : "origin/main";
    let names = [];
    try {
      const base = execFileSync("git", ["merge-base", ref, "HEAD"], { cwd: ROOT, encoding: "utf8" }).trim();
      names = execFileSync("git", ["diff", "--name-only", "--diff-filter=ACMR", base, "--", "frontend/src"], { cwd: ROOT, encoding: "utf8" }).split("\n");
      names.push(...execFileSync("git", ["ls-files", "--others", "--exclude-standard", "--", "frontend/src"], { cwd: ROOT, encoding: "utf8" }).split("\n"));
    } catch { names = []; }
    files = names.filter((f) => f.endsWith(".jsx")).map((f) => join(ROOT, f));
  } else {
    const named = args.filter((a) => !a.startsWith("-"));
    files = named.length ? named.map((f) => resolve(f)) : sourceFiles(SRC).filter((f) => f.endsWith(".jsx"));
  }
  files = files.filter((f) => !SKIP.some((re) => re.test(f)));
  const problems = files.flatMap((f) => checkFile(f));
  if (problems.length) {
    console.error(`✗ ${problems.length} hard-coded user-facing string(s) — wrap them in tx("…") or <Tx k="…" /> (frontend/src/i18n):`);
    for (const p of problems) console.error(`  ${p}`);
    process.exit(1);
  }
  console.log(`✓ i18n strings: ${files.length} component file(s), no hard-coded user-facing strings`);
}
