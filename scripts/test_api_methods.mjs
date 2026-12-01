// Guard: every method a frontend module calls on the API client exists on it.
//
// A merge once dropped getProjectChanges from api.js; the page called it inside a try/catch that
// swallows errors, so the polling fallback silently stopped and nothing failed until two browsers raced.
// Static, flat and dependency-free: collect the method names defined at the top level of the api object,
// then every `api.<name>(` / `baseApi.<name>(` call in files that import the client.
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SRC = join(ROOT, "frontend", "src");

function files(dir) {
  const out = [];
  for (const n of readdirSync(dir)) {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) out.push(...files(p));
    else if (/\.jsx?$/.test(n)) out.push(p);
  }
  return out;
}

export function definedMethods(code) {
  const start = code.indexOf("return {", code.indexOf("function makeApi"));
  assert.ok(start > 0, "api.js: makeApi object not found");
  const names = new Set();
  // top-level keys sit at exactly two-space indent inside the object
  for (const m of code.slice(start).matchAll(/^  ([A-Za-z0-9_]+):/gm)) names.add(m[1]);
  return names;
}

export function calledMethods(code) {
  if (!/from\s+["'][./]*\/?api\.js["']/.test(code)) return [];
  if (/\bconst api = \{/.test(code)) return [];   // a module that builds its own `api` object (liveSync) is not calling the client
  return [...code.matchAll(/\b(?:baseApi|api)\.([A-Za-z0-9_]+)\s*\(/g)].map((m) => m[1]);
}

assert.deepEqual([...definedMethods("function makeApi(s) {\n  return {\n  a: 1,\n  bee: () => 2,\n    nested: 3,\n  };\n}")], ["a", "bee"]);
assert.deepEqual(calledMethods(`import { api } from "../api.js"; api.one(); baseApi.two (1); other.three();`), ["one", "two"]);

const defined = definedMethods(readFileSync(join(SRC, "api.js"), "utf8"));
const extra = new Set();
let problems = 0;
for (const f of files(SRC)) {
  const missing = [...new Set(calledMethods(readFileSync(f, "utf8")))].filter((n) => !defined.has(n) && !extra.has(n));
  if (missing.length) { problems++; console.error(`✗ ${relative(ROOT, f)} calls API methods that api.js does not define: ${missing.join(", ")}`); }
}
assert.equal(problems, 0, `${problems} frontend module(s) call a missing API method`);
console.log(`✓ api methods: ${defined.size} defined, every call from a module importing api.js resolves`);
