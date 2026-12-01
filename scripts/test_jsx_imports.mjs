// Guard: every frontend module imports what it uses (save safety, 2026-09-27).
//
// Vite does not flag an undefined identifier — it builds, ships, and throws only when the line
// runs. That is how TakeoffsPanel.jsx called groutCoverageSfPerBag without importing it, and
// picking a grout product from the Sourcebook threw (on main too). An ESLint no-undef pass
// found it; this is the same check for the class that matters here, with no new dependency:
// parse every file under frontend/src with the parser Vite already ships (rolldown/parseAst),
// and fail when a file REFERENCES a name that some frontend module exports but the file never
// declares or imports. Scope is deliberately flat (a name declared anywhere in the file counts),
// so it can only miss, never cry wolf on a shadowed local.
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SRC = join(ROOT, "frontend", "src");
const { parseAst } = await import(join(ROOT, "frontend", "node_modules", "rolldown", "dist", "parse-ast-index.mjs"));

function files(dir) {
  const out = [];
  for (const n of readdirSync(dir)) {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) out.push(...files(p));
    else if (/\.(jsx?|mjs)$/.test(n) && !/\.worker\.js$/.test(n)) out.push(p);
  }
  return out;
}

function walk(node, visit, parent = null, key = "") {
  if (!node || typeof node.type !== "string") return;
  visit(node, parent, key);
  for (const k of Object.keys(node)) {
    if (k === "type" || k === "start" || k === "end") continue;
    const v = node[k];
    if (Array.isArray(v)) for (const c of v) walk(c, visit, node, k);
    else if (v && typeof v === "object" && typeof v.type === "string") walk(v, visit, node, k);
  }
}

function patternNames(p, out) {
  if (!p) return;
  if (p.type === "Identifier") out.add(p.name);
  else if (p.type === "ObjectPattern") for (const q of p.properties) patternNames(q.type === "RestElement" ? q.argument : q.value, out);
  else if (p.type === "ArrayPattern") for (const q of p.elements) patternNames(q, out);
  else if (p.type === "AssignmentPattern") patternNames(p.left, out);
  else if (p.type === "RestElement") patternNames(p.argument, out);
}

/** { declared, refs, exported } for one module's source. */
export function scan(code) {
  const ast = parseAst(code, { lang: "jsx" });
  const declared = new Set(), refs = new Set(), exported = new Set();
  walk(ast, (n, parent, key) => {
    switch (n.type) {
      case "ImportSpecifier": case "ImportDefaultSpecifier": case "ImportNamespaceSpecifier":
        declared.add(n.local.name); break;
      case "FunctionDeclaration": case "FunctionExpression": case "ArrowFunctionExpression":
        if (n.id) declared.add(n.id.name);
        for (const p of n.params || []) patternNames(p, declared);
        break;
      case "ClassDeclaration": case "ClassExpression":
        if (n.id) declared.add(n.id.name); break;
      case "VariableDeclarator": patternNames(n.id, declared); break;
      case "CatchClause": patternNames(n.param, declared); break;
      case "ExportNamedDeclaration": {
        const d = n.declaration;
        if (d?.id) exported.add(d.id.name);
        if (d?.declarations) for (const v of d.declarations) patternNames(v.id, exported);
        for (const s of n.specifiers || []) exported.add(s.exported.name ?? s.exported.value);
        break;
      }
      case "Identifier": {
        // Import attribute keys name metadata, not runtime bindings.
        if (parent?.type === "ImportAttribute" && key === "key") break;
        if (parent?.type === "MemberExpression" && key === "property" && !parent.computed) break;
        if ((parent?.type === "Property" || parent?.type === "MethodDefinition" || parent?.type === "PropertyDefinition")
            && key === "key" && !parent.computed) break;
        if (parent && /^(Labeled|Break|Continue)Statement$/.test(parent.type)) break;
        if (parent?.type === "ExportSpecifier" || parent?.type === "ImportSpecifier") break;
        refs.add(n.name); break;
      }
      case "JSXOpeningElement": {
        let nm = n.name;
        while (nm.type === "JSXMemberExpression") nm = nm.object;
        if (nm.type === "JSXIdentifier" && /^[A-Z]/.test(nm.name)) refs.add(nm.name);
        break;
      }
      default: break;
    }
  });
  return { declared, refs, exported };
}

/** Names a module uses that the frontend exports somewhere but this module never binds. */
export function missingImports(code, exportedAnywhere) {
  const { declared, refs } = scan(code);
  return [...refs].filter((r) => exportedAnywhere.has(r) && !declared.has(r)).sort();
}

const all = files(SRC);
const scans = new Map(all.map((f) => [f, readFileSync(f, "utf8")]));
const exportedAnywhere = new Set();
for (const code of scans.values()) for (const e of scan(code).exported) exportedAnywhere.add(e);

// the checker catches the exact bug it exists for (the pre-fix TakeoffsPanel shape)…
assert.deepEqual(missingImports(
  `import { GROUT_DEFAULTS } from "../lib/buildup.js";\nexport function pick(g) { return Math.round(groutCoverageSfPerBag(g || GROUT_DEFAULTS)); }`,
  new Set(["groutCoverageSfPerBag", "GROUT_DEFAULTS"])), ["groutCoverageSfPerBag"]);
// …and is quiet on an import, a local, a property, an object key and a shadowing param
assert.deepEqual(missingImports(
  `import { a } from "./x.js"; const b = 1; function f(c) { return a + b + c + o.d + ({ e: 1 }).e; }`,
  new Set(["a", "b", "c", "d", "e"])), []);


// A name a file uses but declares, imports and receives from no global at all (a merge once dropped
// `user` from a destructuring and the whole Project page threw on render — Vite builds that happily).
// Scope stays flat, so it can only miss. Globals are Node's plus the browser names this app touches.
const BROWSER = new Set(["window", "document", "navigator", "localStorage", "sessionStorage", "location", "history", "fetch",
  "XMLHttpRequest", "FormData", "URL", "URLSearchParams", "Blob", "File", "FileReader", "Image", "Audio", "HTMLElement", "Element",
  "Node", "Event", "CustomEvent", "KeyboardEvent", "MouseEvent", "ResizeObserver", "IntersectionObserver", "MutationObserver",
  "requestAnimationFrame", "cancelAnimationFrame", "getComputedStyle", "matchMedia", "performance", "crypto", "alert", "confirm",
  "prompt", "atob", "btoa", "structuredClone", "createImageBitmap", "OffscreenCanvas", "ImageData", "Worker", "BroadcastChannel",
  "MediaRecorder", "EventSource", "WebSocket", "AbortController", "TextDecoder", "TextEncoder", "DOMParser", "XMLSerializer",
  "Path2D", "DOMMatrix", "DOMPoint", "DOMRect", "MessageChannel", "indexedDB", "caches", "screen", "queueMicrotask", "setTimeout",
  "clearTimeout", "setInterval", "clearInterval", "process", "SpeechRecognition", "webkitSpeechRecognition", "SpeechSynthesisUtterance",
  "Notification", "ClipboardItem", "Option", "SVGElement", "HTMLCanvasElement", "CSS", "DataTransfer", "DragEvent", "PointerEvent",
  "WheelEvent", "TouchEvent", "FocusEvent", "InputEvent", "Range", "Selection", "Response", "Request", "Headers", "ReadableStream",
  "CompressionStream", "DecompressionStream", "VideoFrame", "AudioContext", "webkitAudioContext", "self", "meta", "import", "arguments"]);
const GLOBALS = new Set([...Object.getOwnPropertyNames(globalThis), ...BROWSER]);
export function undeclared(code) {
  const { declared, refs } = scan(code);
  return [...refs].filter((r) => !declared.has(r) && !GLOBALS.has(r)).sort();
}
assert.deepEqual(undeclared(`export function P({ id }) { const { roster } = useAuth(); return roster + id + user.name; }\nfunction useAuth() { return {}; }`), ["user"]);
assert.deepEqual(undeclared(`import { a } from "./x.js"; export const f = (b) => a + b + window.x + Math.max(1, 2);`), []);

assert.deepEqual(undeclared(`import grammar from "./grammar.json" with {type:"json"}; export const value = grammar;`), []);
assert.deepEqual(undeclared(`import grammar from "./grammar.json" with {type:"json"}; export const value = missing;`), ["missing"]);

let problems = 0;
for (const [f, code] of scans) {
  const miss = missingImports(code, exportedAnywhere);
  if (miss.length) { problems++; console.error(`✗ ${relative(ROOT, f)} uses without importing: ${miss.join(", ")}`); }
}
assert.equal(problems, 0, `${problems} frontend module(s) use an exported name they never import`);
let undefinedNames = 0;
for (const [f, code] of scans) {
  const names = undeclared(code);
  if (names.length) { undefinedNames++; console.error(`✗ ${relative(ROOT, f)} uses undeclared names: ${names.join(", ")}`); }
}
assert.equal(undefinedNames, 0, `${undefinedNames} frontend module(s) use a name that is declared nowhere`);
console.log(`✓ jsx imports: ${all.length} frontend modules, ${exportedAnywhere.size} exported names — every use is imported or declared`);
