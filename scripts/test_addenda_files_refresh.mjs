// The Addenda form's "Files this addendum delivered" follows the project's files (frontend AddendaPanel filesVersion):
// a sheet uploaded from Documents was missing from the list until a reload (doors trade check 2026-11-21). And the
// Add condition dialog's library section names the trade it was handed (tradeWord), never an undefined name.
import assert from "node:assert/strict";
import fs from "node:fs";
const read = (p) => fs.readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const panel = read("components/AddendaPanel.jsx"), docs = read("pages/project/DocsTab.jsx");
assert.match(panel, /useEffect\(\(\) => \{ refresh\(\); \}, \[filesVersion\]\)/, "the panel re-reads the files when they change");
assert.match(docs, /<AddendaPanel[^>]*filesVersion=\{docs\.map/, "Documents hands the panel its files' version");
const dlg = read("components/AddConditionDialog.jsx");
const section = dlg.slice(dlg.indexOf("function LibrarySection("));
assert.ok(!/\btradeWord\b/.test(section) || /function LibrarySection\(\{[^}]*\btradeWord\b/.test(section), "LibrarySection receives tradeWord");
console.log("addenda files refresh ok");
