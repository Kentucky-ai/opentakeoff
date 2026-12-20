// Retest G16: a deep link to a page past the end of its file (?sheet=set.pdf#99 on a 6-page set) opened a phantom tab
// and a "No sheet" picker, and the address and the restored tabs brought it back after a reload. The canvas now refuses
// such a key where a link is opened (openSheetKeyRef) and in the liveness pass over restored tabs, both through
// lastSheetLive (file present and page within its page count). Checked in the app with Playwright: the link opens the
// set's first sheet, the address is rewritten to it, and a reload stays there.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
const live = /const lastSheetLive = \(key\) => \{([^]*?)\n  \};/.exec(src);
assert.ok(live, "lastSheetLive is where it was");
assert.match(live[1], /return !pages \|\| t\.page <= pages \? key : "";/);
const open = src.slice(src.indexOf("openSheetKeyRef.current = (raw) => {"), src.indexOf("openSheets([key], false);"));
assert.match(open, /if \(!lastSheetLive\(key\)\) \{[^]*?toast\(tx\("That link names page \{\{page\}\} of \{\{file\}\}, which has \{\{pages\}\} pages\. Opened the plan set instead\."[^]*?return false;\s*\}/);
assert.match(src, /: names\.has\(parseSheetKey\(k\)\.file\) && !!lastSheetLive\(k\)\);/, "restored tabs past the end are dropped");

// the same rule, run on a 6-page file
const parse = (k) => { const m = /^(.*?)(?:#(\d+))?$/.exec(k); return { file: m[1], page: m[2] ? Number(m[2]) : 1 }; };
const sheets = [{ name: "set6.pdf", pages: 6 }];
const lastSheetLive = (key) => { const t = parse(key); const s = sheets.find((x) => x.name === t.file); if (!s) return ""; const pages = s.pages; return !pages || t.page <= pages ? key : ""; };
assert.equal(lastSheetLive("set6.pdf#99"), "");
assert.equal(lastSheetLive("set6.pdf#6"), "set6.pdf#6");
assert.equal(lastSheetLive("set6.pdf"), "set6.pdf");
assert.equal(lastSheetLive("gone.pdf"), "");
console.log("deep link past the end: ok");
