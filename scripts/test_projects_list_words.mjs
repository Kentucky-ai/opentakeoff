// Retest G13, four things the Projects list and a project's address said wrong:
//  a) the list's "X restored" / "X archived" toast, Undo and all, followed you into another project;
//  b) a deleted project's address said "404 · Not in this set";
//  c) a new project read "Setting up" on the list while its Settings said "New";
//  d) archiving a project deleted elsewhere showed the raw "project not found".
// Checked in the app with Playwright (the toast is gone once a project opens; the deleted row leaves the list with the
// words below; the address reads "404 · Project not found").
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { archiveError } from "../frontend/src/lib/projectsPage.js";
import { stageWord } from "../frontend/src/lib/projectNext.js";
import { STATUS } from "../frontend/src/lib/projectStatus.js";

// c
assert.equal(stageWord({ name: "Fictional", status: "intake" }), STATUS.intake[0]);
assert.equal(stageWord({ name: "Fictional", status: "parsed" }), "Setting up", "a later status keeps the stage word");
// d
const gone = Object.assign(new Error("project not found"), { status: 404 });
assert.equal(archiveError(gone, { name: "Doomed Annex" }), "Doomed Annex was deleted, so it's no longer in the list.");
assert.equal(archiveError(Object.assign(new Error("not allowed"), { status: 403 }), { name: "X" }), "not allowed");
const dash = readFileSync(new URL("../frontend/src/pages/Dashboard.jsx", import.meta.url), "utf8");
assert.match(dash, /if \(e2\?\.status === 404\) setProjects\(\(ps\) => Object\.assign\(\(ps \|\| \[\]\)\.filter\(\(x\) => x\.id !== p\.id\)/);
assert.match(dash, /toast\.error\(archiveError\(e2, p\), \{ key \}\);/);
// a
assert.match(dash, /useEffect\(\(\) => \(\) => \{ for \(const k of archiveToasts\.current\) clearToast\(k\); \}, \[\]\);/);
assert.match(dash, /archiveToasts\.current\.add\(key\);/);
// b
const nf = readFileSync(new URL("../frontend/src/pages/NotFound.jsx", import.meta.url), "utf8");
assert.match(nf, /if \(what === "project"\)[^]*tx\("404 · Project not found"\)[^]*tx\("This project isn't here"\)/);
const ws = readFileSync(new URL("../frontend/src/pages/ProjectWorkspace.jsx", import.meta.url), "utf8");
assert.match(ws, /return <NotFound what="project" \/>;/);
console.log("projects list words: ok");
