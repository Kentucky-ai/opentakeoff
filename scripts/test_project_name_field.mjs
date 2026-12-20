// The project's name is a field in the project panel and the project's Settings (live test 2026-12: it was not editable
// there; the rename pencil only showed on hover). Saved through the rename API and told to every open view
// (lib/projectName.js announceRename), so the canvas's top bar follows at once.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const fe = path.join(root, "frontend");
const read = (p) => fs.readFileSync(path.join(fe, p), "utf8");
const cache = path.join(fe, "node_modules/.cache");   // inside frontend/ so react and react-dom resolve
fs.mkdirSync(cache, { recursive: true });
const dir = fs.mkdtempSync(path.join(cache, "project-name-field-"));
const entry = path.join(dir, "entry.jsx");
fs.writeFileSync(entry, `import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import ProjectNameField, { nameToSave } from ${JSON.stringify(path.join(fe, "src/pages/project/ProjectNameField.jsx"))};
export { nameToSave };
export const field = (props) => renderToStaticMarkup(createElement(ProjectNameField, props));
`);
try {
  execFileSync(path.join(fe, "node_modules/.bin/rolldown"), [entry, "-f", "esm", "-o", path.join(dir, "out.mjs")], { cwd: fe, stdio: "pipe" });
  const { field, nameToSave } = await import(pathToFileURL(path.join(dir, "out.mjs")).href);

  assert.equal(nameToSave("  Maple  Clinic ", "Old name"), "Maple Clinic", "trimmed, inner spaces folded");
  assert.equal(nameToSave("", "Old name"), null, "an empty name saves nothing");
  assert.equal(nameToSave("   ", "Old name"), null);
  assert.equal(nameToSave("Old name ", "Old name"), null, "the same name saves nothing");
  assert.equal(nameToSave("x".repeat(300), "a").length, 200, "capped as the API caps it");

  const on = field({ id: "pj-name", name: "Fictional Clinic", onRename: async () => {} });
  assert.match(on, /<label for="pj-name">Project name<\/label>/, "a labelled field");
  assert.match(on, /<input id="pj-name" class="ot-input ot-input-sm"[^>]* value="Fictional Clinic"/, "the panel's own input, holding the name");
  assert.doesNotMatch(on, /disabled/, "editable for someone who can edit");
  assert.match(field({ id: "pj-name", name: "Fictional Clinic", onRename: null }), /disabled=""/, "read-only without a rename");
  assert.match(field({ id: "pj-name", name: "N", onRename: async () => {}, disabled: true }), /disabled=""/, "read-only seat");
} finally { fs.rmSync(dir, { recursive: true, force: true }); }

// both slide-in places carry the field, not a hover-only pencil
const panel = read("src/pages/project/ProjectPanel.jsx");
assert.match(panel, /<ProjectNameField id="pj-name"[^>]*onRename=\{onRename\}/, "the project panel has the name field");
assert.doesNotMatch(panel, /InlineName/, "no hover-only rename left in the panel");
const settings = read("src/pages/project/SettingsStage.jsx");
assert.match(settings, /<ProjectNameField id="ps-name"[^>]*onRename=\{onRename\}/, "Settings has the name field");
assert.doesNotMatch(settings, /InlineName/);

// the rename goes through the existing API and is announced; the canvas's top bar listens
const detail = read("src/pages/ProjectDetail.jsx");
assert.match(detail, /const renameProject = async \(name\) => \{[\s\S]{0,200}api\.renameProject\(id, name\)[\s\S]{0,200}announceRename\(id, named\)/);
assert.equal((detail.match(/onRename=\{canEdit \? renameProject : null\}/g) || []).length, 2, "panel and Settings share it");
const canvas = read("src/pages/TakeoffCanvas.jsx");
assert.match(canvas, /addEventListener\("otp-project-renamed", onRenamed\)[\s\S]{0,120}removeEventListener\("otp-project-renamed", onRenamed\)/);
console.log("project name field ok");
process.exit(0);   // react-dom/server leaves a handle open
