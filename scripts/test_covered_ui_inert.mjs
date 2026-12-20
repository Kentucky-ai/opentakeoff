// UI that another layer covers leaves the Tab order (live test 2026-12-15): under the Estimate the canvas's ~50 controls
// (tools, the condition rows' Hide / Pin / Delete, the status bar, the dock) were Tab stops, and on /projects/start the
// sidebar and the top bar behind the full-bleed blank canvas were. Covered parts are `inert`; what is on screen is not.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const cv = read("pages/TakeoffCanvas.jsx");
const shell = read("components/Shell.jsx");

// the canvas: everything from under its top bar through the status bar sits in one inert wrapper while a page covers it
assert.match(cv, /const panelStage = onEstimate \? "estimate" : projectSheet;/);
const open = '<div data-canvas-covered={panelStage ? "" : undefined} inert={!!panelStage || undefined} style={{ display: "contents" }}>';
const at = cv.indexOf(open);
assert.ok(at > 0, "the covered wrapper");
assert.equal(cv.indexOf(open, at + 1), -1, "one wrapper");
const topbar = cv.indexOf("<div data-topbar ref={topbarRef}");
const toolRow = cv.indexOf("{/* ── TOOL ROW");
const body = cv.indexOf('<div className="cv-canvas-body"');
const footer = cv.indexOf("</footer>", cv.indexOf('className="ink-panel ticks cv-status"'));
const search = cv.indexOf("<PlanSearch open={planSearchOpen}");
assert.ok(topbar < at && at < toolRow && toolRow < body && body < footer, "the wrapper opens under the top bar, over the tools and the canvas body");
assert.match(cv.slice(footer, search), /^<\/footer>\n      <\/div>\n/, "and closes right after the status bar");
// the top bar (Canvas / Estimate tabs) is not inside it, and the dialogs the top bar opens over the Estimate are not either
assert.ok(search > footer && cv.indexOf("<ShortcutsOverlay") > footer && cv.indexOf("<CloudSyncDialog") > footer);
// the wrapper draws nothing: the canvas's column layout is unchanged
assert.doesNotMatch(read("styles/canvas.css"), /\.cv-root\s*>/, "no rule depends on the canvas root's direct children");

// the blank canvas of /projects/start lies over the shell's sidebar and top bar: both inert on that route only
assert.match(shell, /const coveredByPage = path === "\/projects\/start";/);
assert.match(shell, /<aside className=\{sidebarCls\} aria-label=\{tx\("Workspace navigation"\)\} id="ot-sidebar" inert=\{coveredByPage \|\| undefined\}>/);
assert.match(shell, /<header className="ot-topbar" inert=\{coveredByPage \|\| undefined\}>/);
assert.match(read("styles/canvas.css"), /\.cv-state \{ position: absolute; inset: 0;/, "the blank canvas is full-bleed");
assert.match(read("pages/ProjectStart.jsx"), /<BlankCanvas onUpload=\{onUpload\}/);
// the skip link still reaches the page
assert.match(shell, /<a href="#ot-main" className="ot-skip-link"/);
console.log("covered UI is inert: the canvas under the Estimate, the shell under the blank canvas");
