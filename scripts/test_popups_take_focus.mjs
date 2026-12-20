// Keyboard on the top bar's and the tool bar's popups (W23): the Language menu's Home / End did nothing, and Tab from its
// last language left the open menu for the page's body; the Notifications panel and the More tools tray opened without
// taking focus (it stayed on their buttons, the panel being at the end of the page). Now: Home / End jump to the ends,
// Tab closes the menu back onto its button, and each popup puts focus on its first control when its button opens it,
// handing it back to the button on Esc.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { POPUP_FIRST, focusPopup } from "../frontend/src/lib/popupFocus.js";

// focusPopup: the first control, else the popup itself, once it is in the page (a frame later)
const focused = [];
const node = (name, kids = []) => ({ name, focus: () => focused.push(name), querySelector: (q) => (q === POPUP_FIRST ? kids[0] || null : null) });
let frame = null;
focusPopup(() => node("panel", [node("Mark all read")]), (fn) => { frame = fn; });
assert.deepEqual(focused, [], "not before the frame");
frame();
assert.deepEqual(focused.splice(0), ["Mark all read"]);
focusPopup(() => node("panel"), (fn) => fn());
assert.deepEqual(focused.splice(0), ["panel"], "no control: the popup");
focusPopup(() => null, (fn) => fn());
assert.deepEqual(focused, [], "closed again before the frame: nothing");

const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "latin1");
const lang = src("components/LanguageMenu.jsx");
assert.match(lang, /const next = tabTarget\(e\.key, items\.indexOf\(document\.activeElement\), items\.length, true\);/, "arrows, Home and End");
assert.match(lang, /if \(e\.key === "Tab"\) \{ e\.preventDefault\(\); setOpen\(false\); ref\.current\?\.querySelector\("button"\)\?\.focus\(\); return; \}/);
const bell = src("components/NotificationBell.jsx");
assert.match(bell, /focusPopup\(\(\) => panelRef\.current\);/);
assert.match(bell, /if \(e\.key === "Escape"\) \{ setOpen\(false\); if \(panelRef\.current\?\.contains\(document\.activeElement\)\) ref\.current\?\.querySelector\("button"\)\?\.focus\(\); \}/);
assert.match(bell, /<section\s+ref=\{panelRef\}\s+id="otp-notifications"\s+tabIndex=\{-1\}/);
const canvas = src("pages/TakeoffCanvas.jsx");
assert.match(canvas, /onClick=\{\(\) => setRailWide\(\(v\) => \{ if \(!v\) focusPopup\(\(\) => document\.getElementById\("cv-tool-tray"\)\); return !v; \}\)\}/);
assert.match(canvas, /const onKey = \(e\) => \{ if \(e\.key === "Escape"\) \{ const inTray = !!document\.getElementById\("cv-tool-tray"\)\?\.contains\(document\.activeElement\); setRailWide\(false\);/);
console.log("popups take focus: ok");
