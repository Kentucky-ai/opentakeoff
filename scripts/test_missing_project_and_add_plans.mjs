// Live test 82: /projects/<missing>/canvas showed the canvas shell ("project not found · Try again", a live Add
// condition) instead of the app's 404 page, and a project with a plan set had no Add plans control outside Addenda.
// Run: node scripts/test_missing_project_and_add_plans.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const read = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");

const ws = read("pages/ProjectWorkspace.jsx");
assert.match(ws, /import NotFound from "\.\/NotFound\.jsx";/);
assert.match(ws, /api\.getProject\(id\)\.then\(\(\) => \{ if \(live\) setMissing\(""\); \}\)\.catch\(\(e\) => \{ if \(live && e\?\.status === 404\) setMissing\(id\); \}\);/,
  "only a 404 is a missing project");
assert.match(ws, /if \(missing && missing === id\) return <NotFound(?: what="project")? \/>;/);
// every hook runs before that return (the rules of hooks)
const tail = ws.slice(ws.indexOf("if (missing && missing === id) return <NotFound"));
assert.doesNotMatch(tail, /\buse(State|Effect|LayoutEffect|Ref)\(/);

const gallery = read("components/SheetGallery.jsx");
assert.match(gallery, /\{onAddPlans && \(\n\s+<label data-add-plans/);
assert.match(gallery, /if \(files\.length\) onAddPlans\(files\);/);
const canvas = read("pages/TakeoffCanvas.jsx");
assert.match(canvas, /onAddPlans=\{readOnly \? null : uploadFirstPlans\} addPlansNote=\{firstUpload\.err \|\| firstUpload\.msg\}/,
  "the gallery uses the canvas's own upload path; a read-only seat gets none");
console.log("missing project 404 and Add plans in the sheets grid passed");
