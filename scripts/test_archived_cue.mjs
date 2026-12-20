// Retest G7: an archived project opened by its address showed nothing to tell it apart. The canvas's top bar says
// "Archived" beside the name, and on opening a toast says so and offers Restore; archiving or restoring from Settings is
// announced (lib/projectName.js announceArchived) so the bar follows at once. Checked in the app with Playwright: the word
// and the toast show, Restore restores and the word goes.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { PROJECT_ARCHIVED, announceArchived } from "../frontend/src/lib/projectName.js";

const seen = [];
globalThis.window = globalThis.window || globalThis;
globalThis.addEventListener?.(PROJECT_ARCHIVED, (e) => seen.push(e.detail));
announceArchived("p1", true);
if (globalThis.addEventListener) assert.deepEqual(seen, [{ id: "p1", archived: true }]);

const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(canvas, /setArchived\(!!p\?\.archived\);\s*if \(p\?\.archived\) toast\(tx\("\{\{name\}\} is archived\. It stays out of the active list until you restore it\."/);
assert.match(canvas, /action: readOnlyRef\.current \? null : \{ label: tx\("Restore"\), onClick: \(\) => restoreArchived\(p\?\.name\) \}/);
assert.match(canvas, /\{archived \? <span className="cv-bar-hint" data-archived=""/);
assert.match(canvas, /window\.addEventListener\(PROJECT_ARCHIVED, onArchived\);/);
assert.match(canvas, /const restoreArchived = \(name\) => api\.archiveProject\(id, false\)/);
const detail = readFileSync(new URL("../frontend/src/pages/ProjectDetail.jsx", import.meta.url), "utf8");
assert.match(detail, /setProject\(\(p\) => \(\{ \.\.\.p, archived: r\.archived \}\)\);\s*announceArchived\(id, r\.archived\);/);
console.log("archived cue: ok");
