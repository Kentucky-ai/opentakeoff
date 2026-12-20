// Flooring suite, step 2 (frontend): the moved modules keep their old import paths through
// one-line re-export shims (same functions, by identity), and the condition-type picker offers the
// generic list when the suite is off and exactly today's flooring list when it is on.
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync, existsSync } from "node:fs";
import { join, relative, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "frontend", "src");
const SUITE = join(SRC, "suites", "flooring");
const walk = (d) => readdirSync(d).flatMap((n) => { const p = join(d, n); return statSync(p).isDirectory() ? walk(p) : [p]; });

// old path of a moved file: lib/ and components/ keep their name, tile/ was lib/tile/
const oldPath = (f) => {
  const rel = relative(SUITE, f).split("\\").join("/");
  return join(SRC, rel.startsWith("tile/") ? `lib/${rel}` : rel);
};

let shims = 0, identical = 0, names = 0;
for (const f of walk(SUITE).filter((p) => /\.(js|jsx)$/.test(p))) {
  const old = oldPath(f);
  if (/\.worker\.js$/.test(f)) { assert.ok(!existsSync(old), `${old}: a worker is loaded by URL, not re-exported`); continue; }
  assert.ok(existsSync(old), `missing shim at the old path: ${relative(SRC, old)}`);
  const body = readFileSync(old, "utf8");
  assert.ok(/export \* from "\.[^"]+";/.test(body) && body.split("\n").length <= 5, `${relative(SRC, old)} is not a one-line re-export shim`);
  shims++;
  if (f.endsWith(".jsx")) continue;                 // node cannot load JSX; the text check above is the pin
  const a = await import(pathToFileURL(old)), b = await import(pathToFileURL(f));
  assert.deepEqual(Object.keys(a).sort(), Object.keys(b).sort(), `${relative(SRC, old)}: shim exports differ`);
  for (const k of Object.keys(b)) { assert.equal(a[k], b[k], `${relative(SRC, old)}: ${k} is not the same binding`); names++; }
  identical++;
}
assert.ok(shims >= 40 && identical >= 30, `expected the whole moved set, saw ${shims} shims / ${identical} loadable`);

// the old homes hold no real code any more
for (const n of ["rollgoods", "membranes", "wallModel", "stairs", "transitions", "surround", "laborClasses"]) {
  assert.ok(readFileSync(join(SRC, "lib", `${n}.js`), "utf8").length < 400, `lib/${n}.js should be a shim`);
}
// the pdf tile-pyramid files are rendering, not flooring tile: they stay in core
for (const n of ["tiles", "tileCompositor", "tilePool"]) assert.ok(readFileSync(join(SRC, "lib", `${n}.js`), "utf8").length > 400, `lib/${n}.js is core`);

// the type picker
const { conditionTypeList, GENERIC_CONDITION_TYPES } = await import(pathToFileURL(join(SRC, "lib", "conditionTypes.js")));
const { FLOORING_TYPES } = await import(pathToFileURL(join(SRC, "lib", "laborClasses.js")));
assert.equal(conditionTypeList(true, FLOORING_TYPES, "lvt"), FLOORING_TYPES, "suite ON: exactly today's list (same array)");
assert.equal(conditionTypeList(true, FLOORING_TYPES, undefined), FLOORING_TYPES);
assert.deepEqual(conditionTypeList(false, FLOORING_TYPES, "unknown"), ["unknown", "other"], "suite OFF: generic list");
assert.deepEqual(conditionTypeList(false, FLOORING_TYPES, undefined), GENERIC_CONDITION_TYPES);
assert.deepEqual(conditionTypeList(false, FLOORING_TYPES, "lvt"), ["unknown", "other", "lvt"], "a condition typed while ON still shows its real type");
assert.ok(GENERIC_CONDITION_TYPES.every((t) => FLOORING_TYPES.includes(t)), "generic values are valid backend FlooringType members");
assert.ok(!GENERIC_CONDITION_TYPES.some((t) => ["carpet", "lvt", "ceramic", "base", "stairs", "transition"].includes(t)));

// Source reading is core. Paid reading requires picked pages and a configured reader;
// specialized canvas final review remains in its suite. Browser/API cases exercise execution.
{
  const projectDir = join(SRC, "pages", "project");
  // the project page is ProjectDetail.jsx plus the tab components it renders
  const pd = [join(SRC, "pages", "ProjectDetail.jsx"), ...readdirSync(projectDir).filter((f) => f.endsWith(".jsx")).map((f) => join(projectDir, f))].map((f) => readFileSync(f, "utf8")).join("\n"), tc = readFileSync(join(SRC, "pages", "TakeoffCanvas.jsx"), "utf8");
  // the generate() entry points (redesign v2: Try again, Read again, the Reading section's "Choose pages…", the ⋯ menu)
  const calls = pd.split("\n").filter((l) => /(onClick|onRead)=\{\(\) => generate\(\)\}/.test(l));
  assert.ok(calls.length >= 3, `expected the generate() buttons, saw ${calls.length}`);
  for (const l of calls) assert.ok(!/!flooringOn/.test(l), `general reading must not require Flooring: ${l.trim().slice(0, 90)}`);
  assert.ok(/canGenerate = docs\.length > 0 && !uploading && claudeReady && parserOn/.test(pd), "paid extraction requires its key and Parser; native indexing does not");
  assert.ok(/parseProject\(id, confirm, "extract", sheets\)/.test(pd), "the document action submits explicitly picked pages on every project");
  assert.ok(/purpose="read"/.test(pd), "general reading opens the shared sheet picker");
  // the project page's ⋯ menu (Re-read documents) went with its header (canvas first, 2026-12-09): reading again lives on
  // Documents, which takes the same supported-mode gate
  assert.ok(/<DocumentsStage [^\n]*\n?[^\n]*canGenerate=\{canGenerate\} generateWhy=\{generateWhy\} generate=\{generate\}/.test(pd), "Documents uses the same supported-mode gate");
  assert.ok(/\]\.filter\(\(it\) => flooringOn \|\| it\.id !== "final"\)/.test(tc), "the canvas Final review item must be hidden when the suite is off");
}

console.log(`✓ flooring suite UI: ${shims} shims (${identical} loadable, ${names} bindings identical), pdf-tile files stay core, picker ON/OFF lists`);
