// Decision j (flooring trade check 2026-11-21): the supporting-material rows of a condition's build-up (item, spec, role,
// basis, unit, product, trowel, coverage, waste) had no accessible name — a screen reader read "edit text, combo box"
// row after row. Every input, select and textarea inside BuildupEditor carries an aria-label (or aria-labelledby) or
// sits inside a <label>. Parsed with the parser Vite ships (rolldown/parseAst), as test_ui_labels.mjs does.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const FILE = join(ROOT, "frontend", "src", "components", "TakeoffsPanel.jsx");
const { parseAst } = await import(join(ROOT, "frontend", "node_modules", "rolldown", "dist", "parse-ast-index.mjs"));
const src = readFileSync(FILE, "utf8");
const ast = parseAst(src, { lang: "jsx" });
const lineOf = (pos) => src.slice(0, pos).split("\n").length;

function* walk(node, parents = []) {
  if (!node || typeof node !== "object") return;
  if (Array.isArray(node)) { for (const n of node) yield* walk(n, parents); return; }
  if (typeof node.type === "string") yield [node, parents];
  for (const [k, v] of Object.entries(node)) if (k !== "parent" && v && typeof v === "object") yield* walk(v, typeof node.type === "string" ? [...parents, node] : parents);
}
const nameOf = (el) => el.openingElement?.name?.name;
const editor = [...walk(ast)].map(([n]) => n).find((n) => n.type === "FunctionDeclaration" && n.id?.name === "BuildupEditor");
assert.ok(editor, "BuildupEditor is in TakeoffsPanel.jsx");
const missing = [];
for (const [n, parents] of walk(editor)) {
  if (n.type !== "JSXElement" || !["input", "select", "textarea"].includes(nameOf(n))) continue;
  const attrs = (n.openingElement.attributes || []).map((a) => a.name?.name);
  if (attrs.includes("type") && n.openingElement.attributes.some((a) => a.name?.name === "type" && /hidden|checkbox/.test(a.value?.value || ""))
      && parents.some((p) => p.type === "JSXElement" && nameOf(p) === "label")) continue;
  if (attrs.includes("aria-label") || attrs.includes("aria-labelledby")) continue;
  if (parents.some((p) => p.type === "JSXElement" && nameOf(p) === "label")) continue;
  missing.push(`${nameOf(n)} at TakeoffsPanel.jsx:${lineOf(n.start)}`);
}
assert.deepEqual(missing, [], `build-up inputs with no accessible name:\n  ${missing.join("\n  ")}`);
console.log("buildup input names: every build-up input is named");
