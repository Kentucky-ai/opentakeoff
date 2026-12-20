// Archiving the only project (live test r30, item 12d) left an empty active list, which the Projects page read as a
// brand-new account: the first-run page, with no Archived toggle to get the job back. lib/projectsPage.js decides.
import assert from "node:assert/strict";
import fs from "node:fs";
import { projectsPageMode } from "../frontend/src/lib/projectsPage.js";

assert.equal(projectsPageMode({ loaded: false }), "loading");
// no active job and archived ones exist: the page itself, with its Archived toggle
assert.equal(projectsPageMode({ loaded: true, count: 0, hasArchived: true }), "list");
// no job at all: the first-run page
assert.equal(projectsPageMode({ loaded: true, count: 0, hasArchived: false }), "first");
// not asked yet whether archived jobs exist: wait, never flash the first-run page
assert.equal(projectsPageMode({ loaded: true, count: 0, hasArchived: null }), "loading");
// active jobs, the archived view, a load error or a damaged file: the page as before
assert.equal(projectsPageMode({ loaded: true, count: 2 }), "list");
assert.equal(projectsPageMode({ loaded: true, archivedView: true, count: 0 }), "list");
assert.equal(projectsPageMode({ loaded: true, count: 0, err: "offline" }), "list");
assert.equal(projectsPageMode({ loaded: true, count: 0, broken: 1 }), "list");

// the page uses it, asks for the archived list when no active job is left, and says so in the active list
const page = fs.readFileSync(new URL("../frontend/src/pages/Dashboard.jsx", import.meta.url), "utf8");
assert.match(page, /const brandNew = mode === "first";/);
assert.match(page, /api\.listProjects\(true\)\.then/);
assert.match(page, /all\.length === 0 && !archived \? <EmptyState icon="archive" title=\{tx\("No active projects"\)\}/);
assert.match(page, /if \(to\) setHasArchived\(true\);/, "archiving the last job keeps the page");
// the first-visit redirect to the blank canvas waits until it is known that nothing is archived
assert.match(page, /const firstLanding = [^\n]*hasArchived === false;/);
console.log("projects page mode: ok");
