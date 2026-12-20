// The in-app fixes from the 2026-12 desktop sessions:
//  * a sheet that will not open: sheet_open_failed {reason_code, attempt, pages} (a code, never the message or a file name),
//    counted per sheet across visits; after two failures in a row the canvas leads with Open another sheet and Replace
//    this file, Try again steps back;
//  * from a new condition to the first measurement: Add condition arms the condition's drawing tool and, once per session,
//    says to click on the plan; a click anywhere on a condition row picks it and arms its tool the same way (a selected
//    takeoff is moved instead);
//  * Settings cards fold from their head (aria-expanded, remembered per card); General is a plain line, not a chip; the
//    guide never scrolls the page while a form field (an open <select> list) has focus; the Primary trade select also
//    takes the input event.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const fe = path.join(root, "frontend");
const imp = (p) => import(pathToFileURL(path.join(fe, "src", p)).href);
const read = (p) => fs.readFileSync(path.join(root, p), "utf8");

// 1. failure kinds, the per-sheet count and the event's properties
{
  const F = await imp("lib/sheetOpenFailures.js");
  const cases = [
    ["PasswordException: No password given", "password"], ["Error: This file is encrypted", "password"],
    ["TypeError: Failed to fetch", "network"], ["NetworkError when attempting to fetch resource.", "network"],
    ["Request timed out", "timeout"], ["timeout of 30000ms exceeded", "timeout"],
    ["Canvas area exceeds the maximum", "too_large"], ["Out of memory", "too_large"], ["413 Payload Too Large", "too_large"],
    ["InvalidPDFException: Invalid PDF structure.", "damaged"], ["Bad XRef entry", "damaged"], ["The file is corrupt", "damaged"],
    ["Something odd", "other"], ["", "other"], [null, "other"], [new Error("Failed to fetch"), "network"],
  ];
  for (const [err, want] of cases) assert.equal(F.sheetFailureReason(err), want, String(err));
  assert.ok(cases.every(([, w]) => F.REASON_CODES.includes(w)));
  const f = F.createSheetFailures();
  assert.equal(f.fail("p|A.pdf"), 1); assert.equal(f.fail("p|A.pdf"), 2); assert.equal(f.fail("p|B.pdf"), 1, "per sheet");
  f.opened("p|A.pdf"); assert.equal(f.count("p|A.pdf"), 0, "an open resets it"); assert.equal(f.count("p|B.pdf"), 1);
  assert.equal(F.REPEAT_FAILURES, 2);
  assert.deepEqual(F.sheetOpenFailedProps(new Error("C:\\Users\\x\\Smith Residence.pdf: Invalid PDF structure"), 2, 14), { reason_code: "damaged", attempt: 2, pages: 14 });
  assert.deepEqual(F.sheetOpenFailedProps("", 0, undefined), { reason_code: "other", attempt: 1 }, "no pages when unknown");
  for (const v of Object.values(F.sheetOpenFailedProps("/home/x/plans.pdf failed to fetch", 3, 2))) assert.ok(typeof v === "number" || /^[a-z_]+$/.test(v), "codes and counts only");
}

// 2. the event is on both allowlists and its properties survive the sanitizer
{
  // lib/analytics.js is the Kentucky AI build's only (scripts/private_paths.txt); the relay's list is checked either way
  const A = fs.existsSync(path.join(fe, "src/lib/analytics.js")) ? await imp("lib/analytics.js") : null;
  if (A) {
    assert.ok(A.EVENTS.includes("sheet_open_failed"));
    assert.deepEqual(A.sanitize({ reason_code: "too_large", attempt: 2, pages: 40 }), { reason_code: "too_large", attempt: 2, pages: 40 });
    assert.match(read("frontend/src/lib/analytics.js"), /sheet_open_failed {7}a sheet did not open/, "in the catalog comment");   // public-build: optional (inside the exists check above)
  }
  assert.match(read("backend/app_events.py"), /"sheet_open_failed": \{"reason_code": \("too_large", "damaged", "password", "network", "timeout", "other"\), "attempt": INT, "pages": INT\}/);
  const canvas = read("frontend/src/pages/TakeoffCanvas.jsx");
  assert.match(canvas, /track\("sheet_open_failed", sheetOpenFailedProps\(err, attempt, /);
  assert.match(canvas, /if \(status === "ready"\) \{ sheetFailures\.opened\(key\); setOpenFailures\(0\); return; \}/);
  assert.match(canvas, /<CanvasState status=\{status\} err=\{err\} projectId=\{id\} failures=\{openFailures\}/);
}

// 3. the rendered pieces
const cache = path.join(fe, "node_modules/.cache");
fs.mkdirSync(cache, { recursive: true });
const dir = fs.mkdtempSync(path.join(cache, "first-measure-"));
const entry = path.join(dir, "entry.jsx");
const src = (p) => JSON.stringify(path.join(fe, "src", p));
fs.writeFileSync(entry, `import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { MemoryRouter } from "react-router";
import CanvasState from ${src("components/CanvasState.jsx")};
import SettingsCard from ${src("components/SettingsCard.jsx")};
import TradePicker from ${src("components/TradePicker.jsx")};
const wrap = (el) => renderToStaticMarkup(createElement(MemoryRouter, null, el));
export const state = (p) => wrap(createElement(CanvasState, { status: "error", err: "Invalid PDF structure", projectId: "p1", onRetry: () => {}, ...p }));
export const card = (p, kids = "Body") => wrap(createElement(SettingsCard, { id: "set-x", title: "Theme", sub: "Sub", ...p }, kids));
export { cardStartsOpen, rememberCard, CARD_STATE_KEY } from ${src("components/SettingsCard.jsx")};
export const picker = () => wrap(createElement(TradePicker, { trades: [{ id: "drywall", label: "Drywall" }], picked: [], onPicked: () => {} }));
`);
execFileSync(path.join(fe, "node_modules/.bin/rolldown"), [entry, "-f", "esm", "--moduleTypes", ".css=empty", "-o", path.join(dir, "out.mjs")], { cwd: fe, stdio: "pipe" });
const R = await import(pathToFileURL(path.join(dir, "out.mjs")).href);
try {
  // CanvasState: the first failure offers Try again; the second leads with the way out
  const once = R.state({ failures: 1, onGallery: () => {} });
  assert.match(once, /This sheet didn(’|'|&#x27;)t open/); assert.match(once, /damaged/);
  assert.match(once, /class="ot-btn ot-btn-primary"[^>]*>.*?Try again/);
  assert.doesNotMatch(once, /Replace this file|Open another sheet/);
  const twice = R.state({ failures: 2, onGallery: () => {} });
  assert.match(twice, /data-repeat-failure/); assert.match(twice, /still didn/);
  assert.match(twice, /damaged/, "the plain cause stays");
  assert.match(twice, /<button type="button" class="ot-btn ot-btn-primary">Open another sheet<\/button>/);
  assert.match(twice, /<a class="ot-btn" href="\/projects\/p1\/canvas#documents"[^>]*>Replace this file<\/a>/);
  assert.match(twice, /<button type="button" class="ot-btn ot-btn-ghost">.*?Try again<\/button>/, "Try again is secondary");
  assert.ok(twice.indexOf("Open another sheet") < twice.indexOf("Try again"));
  const noGallery = R.state({ failures: 3, onGallery: null });
  assert.doesNotMatch(noGallery, /Open another sheet/, "no button, and the help does not name it");
  assert.match(noGallery, /<a class="ot-btn ot-btn-primary" href="\/projects\/p1\/canvas#documents"/, "Replace leads when there is no other sheet");
  assert.doesNotMatch(R.state({ status: "ready", failures: 5 }), /./, "ready renders nothing");

  // Settings card: open by default, the head's title is the button, the body has its id
  const open = R.card({});
  assert.match(open, /<h2 id="set-x"><button type="button" class="st-card-toggle" aria-expanded="true" aria-controls="set-x-body"/);
  assert.match(open, /<div class="ot-card-body" id="set-x-body">Body<\/div>/);
  assert.match(open, /st-card-chev/); assert.match(open, /data-open=""/);
  const empty = R.card({}, null);
  assert.doesNotMatch(empty, /<button|st-card-chev|ot-card-body/, "a card with no body has nothing to fold");

  // General: a plain line, never a chip or a button
  const tp = R.picker();
  assert.match(tp, /<p class="trade-general-note"[^>]*>.*?General · included for every trade<\/p>/);
  assert.doesNotMatch(tp, /trade-chip-fixed|always on/);
  assert.equal((tp.match(/<button/g) || []).length, 1, "only the real trades are buttons");
} finally { fs.rmSync(dir, { recursive: true, force: true }); }

// 4. Settings card state: remembered per card, links open it, storage failures are harmless
{
  const store = new Map();
  globalThis.localStorage = { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)) };
  const { cardStartsOpen, rememberCard, CARD_STATE_KEY } = R;
  assert.equal(cardStartsOpen("set-theme"), true, "default open");
  rememberCard("set-theme", false);
  assert.deepEqual(JSON.parse(store.get(CARD_STATE_KEY)), { "set-theme": true });
  assert.equal(cardStartsOpen("set-theme"), false, "remembered folded");
  assert.equal(cardStartsOpen("set-theme", { closed: { "set-theme": true }, hash: "set-theme" }), true, "a link to it opens it");
  assert.equal(cardStartsOpen("set-theme", { closed: { "set-theme": true }, focus: "set-theme" }), true);
  assert.equal(cardStartsOpen("set-lang"), true, "per card");
  rememberCard("set-theme", true);
  assert.deepEqual(JSON.parse(store.get(CARD_STATE_KEY)), {});
  globalThis.localStorage = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("denied"); } };
  assert.doesNotThrow(() => rememberCard("set-theme", false));
  assert.equal(cardStartsOpen("set-theme"), true, "blocked storage: open");
  delete globalThis.localStorage;
  const settings = read("frontend/src/pages/Settings.jsx"), aa = read("frontend/src/components/AccountAiTab.jsx");
  assert.match(settings, /const Card = SettingsCard;/); assert.match(aa, /const Section = SettingsCard;/);
  const css = read("frontend/src/styles/platform.css");
  assert.match(css, /\.st-card > \.ot-card-body\[hidden\] \{ display: none; \}/, "a folded body is hidden whatever its display");
}

// 5. a new condition goes straight to drawing; a row click anywhere picks it
{
  const M = await imp("lib/firstMeasure.js");
  assert.equal(M.drawToolFor({ trade: "electrical", measure_kind: "count" }), "count");
  assert.equal(M.drawToolFor({ trade: "drywall", measure_kind: "linear" }), "linear");
  assert.equal(M.drawToolFor({ trade: "concrete", measure_kind: "volume" }), "area");
  assert.equal(M.drawToolFor({ flooring_type: "base" }), "linear", "the type's policy");
  assert.equal(M.drawToolFor({ flooring_type: "unknown" }), "area");
  assert.equal(M.drawToolFor({ flooring_type: "base" }, "area"), "linear", "a tool the policy forbids is never armed");
  assert.equal(M.drawToolFor({ flooring_type: "unknown" }, "rect"), "rect", "the tool used on it this session");
  assert.equal(M.drawToolFor(null), "");
  const mem = new Map();
  const store = { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, v) };
  const h = M.createDrawHint(store);
  assert.equal(h.take(), true); assert.equal(h.take(), false, "once");
  assert.equal(M.createDrawHint(store).take(), false, "once per session, not per canvas visit");
  const blocked = M.createDrawHint({ getItem: () => { throw new Error("x"); }, setItem: () => { throw new Error("x"); } });
  assert.equal(blocked.take(), true); assert.equal(blocked.take(), false, "blocked storage: once per page load");
  assert.equal(M.createDrawHint(null).take(), true);
  // rowPick: the row itself or its text picks; one of its own buttons does not (they do their own thing)
  const el = (tag, parent = null) => { const e = { tagName: tag, parent, closest(sel) { let n = this; while (n) { if (sel.split(",").some((s) => n.tagName === s.trim().toUpperCase())) return n; n = n.parent; } return null; }, contains(x) { let n = x; while (n) { if (n === this) return true; n = n.parent; } return false; } }; return e; };
  const row = el("DIV"), pickBtn = el("BUTTON", row), label = el("SPAN", pickBtn), eye = el("BUTTON", row), gap = el("SPAN", row);
  assert.equal(M.rowPick(row, row), true, "the row's padding");
  assert.equal(M.rowPick(gap, row), true);
  assert.equal(M.rowPick(label, row), false, "the name button picks on its own click");
  assert.equal(M.rowPick(eye, row), false, "the eye hides, it does not pick");
  const canvas = read("frontend/src/pages/TakeoffCanvas.jsx");
  // the arming lives in one helper every new-condition path calls (live test 66: Duplicate armed nothing)
  const add = canvas.slice(canvas.indexOf("function armNewCondition("), canvas.indexOf("function autoCondition("));
  assert.match(add, /setActiveCond\(c\.id\);[\s\S]*?const want = drawToolFor\(c, condToolRef\.current\.get\(c\.id\)\);[\s\S]*?if \(want && want !== tool\) setTool\(want\);/);
  assert.match(add, /const want = armNewCondition\(c, measure\);\n\s+if \(want && drawHint\.take\(\)\) toast\.info\(tx\("Click on the plan to start measuring"\), \{ key: "draw-hint"/);
  assert.match(add, /if \(readOnly\) return "";/, "a read-only seat arms nothing");
  // a single click on a row (anywhere outside its own buttons, or its name button / keyboard) picks AND arms (reversed
  // 2026-12-09 by the owner); a takeoff selected under Select is moved instead and nothing is armed
  assert.match(canvas, /onClick=\{\(e\) => \{ if \(rowPick\(e\.target, e\.currentTarget\)\) pickRow\(c\.id\); \}\}\n\s+className="cv-cond-row"/);
  assert.match(canvas, /<button type="button" aria-pressed=\{on\} data-cond-pick=""\n\s+onClick=\{\(\) => pickRow\(c\.id\)\}\n\s+onDoubleClick=\{\(\) => openConditionInPanel\(c\.id\)\}/, "the name button (and so the keyboard) picks; a double-click still opens the panel");
  const MT = ["area", "linear", "count", "rect"];
  assert.equal(M.rowPickAction({ tool: "select", measureTools: MT }), "arm", "a single click from Select arms the tool");
  assert.equal(M.rowPickAction({ tool: "area", measureTools: MT }), "arm", "another condition's tool swaps to this one's");
  assert.equal(M.rowPickAction({ tool: "select", selectedId: "s1", measureTools: MT }), "reassign", "a selected takeoff moves; nothing is armed");
  assert.equal(M.rowPickAction({ tool: "select", readOnly: true, measureTools: MT }), "pick");
  assert.equal(M.rowPickAction({ tool: "area", drafting: true, measureTools: MT }), "pick", "never under a shape mid-trace");
  assert.equal(M.rowPickAction({ tool: "calibrate", measureTools: MT }), "pick", "a deliberate mode is left alone");
  assert.equal(M.rowPickAction({ tool: "markup", measureTools: MT }), "pick");
  const pick = canvas.slice(canvas.indexOf("function pickRow("), canvas.indexOf("function reassignSelected("));
  assert.match(pick, /if \(act === "reassign"\) \{ reassignSelected\(condId\); setActiveCond\(condId\); return; \}/);
  assert.match(pick, /setActiveCond\(condId\);\n\s+if \(act !== "arm"\) return;/);
  assert.match(pick, /const want = drawToolFor\(cond, condToolRef\.current\.get\(condId\), recentRoleByCond\.get\(condId\)\);/);
  assert.match(pick, /if \(want !== tool\) setTool\(want\);\n\s+if \(drawHint\.take\(\)\) toast\.info\(tx\("Click on the plan to start measuring"\), \{ key: "draw-hint"/, "the same once-per-session hint");
  assert.doesNotMatch(pick, /clicks|e\.detail/, "a double-click's first click arms; its second changes nothing");
  // Esc (nothing half-drawn) and the Select tool still return to selecting
  assert.match(canvas, /if \(!hadDraft && tool !== "select"\) \{ toolViaRef\.current = "key"; setTool\("select"\); \}/);
  assert.match(canvas, /reversed on 2026-12-09 by the owner because replays showed\n\s+\/\/ users creating conditions and drawing nothing/);
  assert.equal(M.drawToolFor({ flooring_type: "unknown" }, "", "linear"), "linear", "the role its shapes were drawn in");
}

// 6. Primary trade: the guide never scrolls under an open list; the select takes input as well as change
if (fs.existsSync(path.join(fe, "src/guide/scrollGuard.js"))) {   // the setup guide is the Kentucky AI build's only
  const G = await imp("guide/scrollGuard.js");
  assert.equal(G.offScreen({ top: -400, bottom: 300 }, 800), false, "partly on screen (a tall trade picker): left where it is");
  assert.equal(G.offScreen({ top: -400, bottom: -10 }, 800), true);
  assert.equal(G.offScreen({ top: 900, bottom: 1000 }, 800), true);
  assert.equal(G.busy({ tagName: "SELECT" }), true); assert.equal(G.busy({ tagName: "INPUT" }), true);
  assert.equal(G.busy({ tagName: "BUTTON" }), false); assert.equal(G.busy(null), false);
  const host = read("frontend/src/guide/GuideHost.jsx");   // public-build: optional (inside the exists check above)
  assert.match(host, /&& !guideMayScroll\.busy\(\)\) \{\n\s+const r = hit\.el\.getBoundingClientRect\(\);\n\s+if \(guideMayScroll\.offScreen\(r, window\.innerHeight\)\)/);
}
{
  const ts = read("frontend/src/pages/Setup/TradesSheet.jsx");
  assert.match(ts, /<select id="g2-primary" className="ot-input" value=\{primary\} onChange=\{pickPrimary\} onInput=\{pickPrimary\}>/);
  assert.match(ts, /<option value="">\{tx\("Choose one"\)\}<\/option>/);
}
console.log("canvas first measure: ok");
process.exit(0);
