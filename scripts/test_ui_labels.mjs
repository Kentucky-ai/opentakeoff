// Guard: the app's FIXED chrome names no product family, no person and no company (2026-09-28,
// found recording public demos: "Trims (Schluter)", "KERDI-BAND LF", the "based on Kevin Murphy's…"
// credit lines, a hard-coded company name in the sidebar chip).
//
// A product name belongs where it comes from DATA — the project's own documents and build-up rows,
// and the product catalogs a row is picked from (lib/wallProfiles.js, lib/showerParts.js,
// lib/membranes.js). Credits live on the About page (pages/About.jsx), the ported files' headers and
// NOTICE, and the commits. The company name is the workspace's company setting (lib/companyName.js).
//
// Parses every frontend module with the parser Vite already ships (rolldown/parseAst — the same
// no-new-dependency route test_jsx_imports.mjs takes) and checks every string literal, template
// chunk and JSX text: comments never count. What is allowed is listed below, each with its reason.
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SRC = join(ROOT, "frontend", "src");
const { parseAst } = await import(join(ROOT, "frontend", "node_modules", "rolldown", "dist", "parse-ast-index.mjs"));

const NAMES = /schl[uü]ter|kerdi|ditra|\bjolly\b|dilex|quadec|rondec|mapei|mapelastic|aquadefense|laticrete|redgard|hydro ?ban|daltile|mohawk|tarkett|patcraft|\broppe\b|johnsonite|traxx|protexx|armstrong|wakol|keraflex|ultracolor|tandus|\bshaw\b|\bmsi\b|\bbona\b|kevin|murphy/i;
// data, not chrome: the product catalogs a build-up row is picked from
const CATALOG_FILES = new Set(["suites/flooring/lib/wallProfiles.js", "suites/flooring/lib/showerParts.js", "suites/flooring/lib/membranes.js"]);
const ALLOWED = [
  ["pages/About.jsx", /.*/, "the credits page — where authorship lives"],
  ["lib/shapeCommands.js", /.*/, "COMMAND_POLICY: developer notes on the undo commands, never rendered"],
  ["components/MaterialPicker.jsx", /^(msi|schluter)$/, "a catalog row's source id, read off its vendor field (data), never rendered"],
  ["components/TakeoffsPanel.jsx", /^kerdi_200$/, "a membrane catalog preset KEY (lib/membranes.js), not a label"],
  ["suites/flooring/lib/wallElevationSvg.js", /^DILEX-[A-Z]+$/, "trim-profile catalog keys for the elevation's colour legend (the legend prints familyLabel, catalog data)"],
  ["suites/flooring/lib/wallModel.js", /^(JOLLY|RONDEC)$/, "trim-family catalog keys; the Decision shows familyLabel() (catalog data)"],
];
const allowed = (file, text) => ALLOWED.some(([f, re]) => f === file && re.test(text.trim()));

function files(dir) {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    return statSync(p).isDirectory() ? files(p) : /\.(jsx?|ts)$/.test(n) ? [p] : [];
  });
}
const lineOf = (src, i) => src.slice(0, i).split("\n").length;
const hits = [];
let scanned = 0, strings = 0;
for (const f of files(SRC)) {
  const rel = relative(SRC, f).split("\\").join("/");
  const src = readFileSync(f, "utf8");
  scanned++;
  if (CATALOG_FILES.has(rel) || !NAMES.test(src)) continue;
  const ast = parseAst(src, { lang: f.endsWith(".ts") ? "ts" : "jsx" }, f);
  const walk = (n) => {
    if (!n || typeof n !== "object") return;
    if (Array.isArray(n)) { n.forEach(walk); return; }
    const text = n.type === "Literal" && typeof n.value === "string" ? n.value
      : n.type === "TemplateElement" ? (n.value?.cooked ?? n.value?.raw)
      : n.type === "JSXText" ? n.value : null;
    if (text != null) {
      strings++;
      if (NAMES.test(text) && !allowed(rel, text)) hits.push(`${rel}:${lineOf(src, n.start)}  ${text.replace(/\s+/g, " ").trim().slice(0, 120)}`);
    }
    for (const k in n) if (n[k] && typeof n[k] === "object") walk(n[k]);
  };
  walk(ast);
}
assert.ok(scanned > 150, `scanned ${scanned} frontend modules`);
assert.deepEqual(hits, [], `fixed UI strings name a product, a person or a company — make the label generic (a product name comes from the project's rows or a catalog), or credit it on the About page:\n  ${hits.join("\n  ")}`);

// the pieces that replaced them
const shell = readFileSync(join(SRC, "components", "Shell.jsx"), "utf8");
assert.ok(/useCompanyName\(\)/.test(shell) && /companyName \|\| prod\.tenant \|\| `\$\{prod\.name\} workspace`/.test(shell), "the sidebar chip reads the company setting");
const about = readFileSync(join(SRC, "pages", "About.jsx"), "utf8");
// The Apache-licensed tile engine's author is credited on the About page with its NOTICE;
// in-house work is credited to the company, never to a named employee.
assert.ok(/Kevin N\. Murphy/.test(about) && /NOTICE\?raw/.test(about), "the credits and the tile engine's NOTICE live on the About page");
assert.ok(/path="\/about"/.test(readFileSync(join(SRC, "main.jsx"), "utf8")), "the About page is routed");
assert.ok(readFileSync(join(SRC, "suites", "flooring", "tile", "NOTICE"), "utf8").includes("Kevin N. Murphy"), "the Apache NOTICE is untouched");

console.log(`✓ ui labels: ${scanned} frontend modules, ${strings} strings checked — no product, person or company name in fixed chrome (${ALLOWED.length} allowed data/credit entries)`);
