// drawStyles / draftOutline / ringSelfIntersects — port of OpenTakeoff #337's
// node tests (knmurphy). The contracts that bite: Drafting Table IS today's
// look (every literal asserted AS A LITERAL, never computed from the module —
// regressing the default is the top risk), drawDashFor must be FALSY for solid
// (never "" / []), dark resolution deep-merges without mutating the source
// tables, and the persistence layer never throws (stubbed-localStorage idiom).
import assert from "node:assert/strict";
import {
  DRAW_STYLES, DRAW_STYLE_IDS, DEFAULT_DRAW_STYLE, resolveDrawStyle,
  markerPath, drawDashFor, rgbaFromHex, getDrawStyle, setDrawStyle,
} from "../frontend/src/lib/drawStyles.js";
import { getDraftOutline, setDraftOutline, onDraftOutlineChange, initDraftOutline } from "../frontend/src/lib/draftOutline.js";
import { starPath, segsIntersect, ringSelfIntersects } from "../frontend/src/lib/geometry.js";

let n = 0;
const test = (name, fn) => { fn(); n++; console.log("ok -", name); };

const isNum = (v) => typeof v === "number" && Number.isFinite(v);
const isStr = (v) => typeof v === "string" && v.length > 0;
const isBool = (v) => typeof v === "boolean";
const isHex = (v) => typeof v === "string" && /^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.test(v);
const numOrNull = (v) => v === null || isNum(v);
const dashOrNull = (v) => v === null || (Array.isArray(v) && v.length > 0 && v.every(isNum));
const oneOf = (...vals) => (v) => vals.includes(v);

test("four styles in picker order, drafting the default", () => {
  assert.deepEqual(DRAW_STYLE_IDS, ["contemporary", "precision", "drafting", "siteglass"]);
  assert.equal(DEFAULT_DRAW_STYLE, "drafting");
  for (const id of DRAW_STYLE_IDS) assert.ok(DRAW_STYLES[id].label, `${id} has a label`);
});

const SCHEMA = {
  "label": isStr, "accent": isHex,
  "draft.width": isNum, "draft.lineWidth": isNum, "draft.dash": dashOrNull,
  "draft.fillMode": oneOf("condition", "tint", "none"), "draft.tintAlpha": numOrNull,
  "lastSegWidth": numOrNull,
  "rubber.width": isNum, "rubber.lockWidth": isNum, "rubber.opacity": isNum, "rubber.dash": dashOrNull,
  "rubber.lockColor": (v) => v === null || isHex(v),
  "closePreview": (v) => v === null || (!!v && isNum(v.width) && dashOrNull(v.dash) && v.dash !== null),
  "invalidColor": (v) => v === null || isHex(v),
  "vertex.shape": oneOf("star", "dot", "square", "none"), "vertex.r": isNum, "vertex.lastR": isNum, "vertex.casing": isBool,
  "casing": (v) => v === false || (!!v && isNum(v.width) && isStr(v.color)),
  "edgeLabels": oneOf(false, "all", "last2"),
  "selection.color": isHex, "selection.width": isNum,
  "selection.handleShape": oneOf("diamond", "square", "dot"), "selection.handleFill": oneOf("paper", "hollow"),
  "chip.font": oneOf("mono", "sans"), "chip.chrome": oneOf("paper", "glass", "panelDark", "panelCream"),
  "chip.anchor": oneOf("cursor", "lastVertex"),
  "chip.bg": isStr, "chip.fg": isStr, "chip.border": isStr, "chip.warnBg": isStr, "chip.warnFg": isStr, "chip.warnBorder": isStr,
  "crosshair": oneOf("hairline", "none"), "aimMark": oneOf("star", "square", "ring", "dot"), "aimMarkColor": isHex,
  "symbol.seed": isHex, "symbol.question": isHex,
  "dark": (v) => !!v && typeof v === "object" && !Array.isArray(v),
};
const get = (o, path) => path.split(".").reduce((v, k) => (v == null ? undefined : v[k]), o);

test("every theme spells out every token path with the right type", () => {
  for (const id of DRAW_STYLE_IDS) for (const [path, check] of Object.entries(SCHEMA)) {
    const v = get(DRAW_STYLES[id], path);
    assert.notEqual(v, undefined, `${id}.${path} must be spelled out`);
    assert.ok(check(v), `${id}.${path} has the wrong shape: ${JSON.stringify(v)}`);
  }
});

test("drafting: every token pinned to today's literal", () => {
  const d = DRAW_STYLES.drafting;
  assert.equal(d.accent, "#1f3fc7");
  assert.equal(d.draft.width, 2); assert.equal(d.draft.lineWidth, 2.5); assert.equal(d.draft.dash, null);
  assert.equal(d.draft.fillMode, "condition"); assert.equal(d.draft.tintAlpha, null);
  assert.equal(d.lastSegWidth, 3.5);
  assert.equal(d.rubber.width, 1.5); assert.equal(d.rubber.lockWidth, 3); assert.equal(d.rubber.opacity, 0.85);
  assert.equal(d.rubber.dash, null); assert.equal(d.rubber.lockColor, null);
  assert.equal(d.closePreview, null); assert.equal(d.invalidColor, null);
  assert.equal(d.vertex.shape, "star"); assert.equal(d.vertex.r, 3); assert.equal(d.vertex.lastR, 4.5); assert.equal(d.vertex.casing, false);
  assert.equal(d.casing, false); assert.equal(d.edgeLabels, false);
  assert.equal(d.selection.color, "#1f3fc7"); assert.equal(d.selection.width, 4);
  assert.equal(d.selection.handleShape, "diamond"); assert.equal(d.selection.handleFill, "paper");
  assert.equal(d.chip.font, "mono"); assert.equal(d.chip.chrome, "paper"); assert.equal(d.chip.anchor, "cursor");
  assert.equal(d.chip.bg, "var(--paper-bright)"); assert.equal(d.chip.fg, "var(--ink)"); assert.equal(d.chip.border, "var(--ink)");
  assert.equal(d.chip.warnBg, "var(--c-warning)"); assert.equal(d.chip.warnFg, "var(--paper-bright)"); assert.equal(d.chip.warnBorder, "var(--c-warning)");
  assert.equal(d.crosshair, "hairline"); assert.equal(d.aimMark, "star"); assert.equal(d.aimMarkColor, "#1f3fc7");
  assert.deepEqual(d.dark, {});
});

test("resolveDrawStyle: unknown id falls back to drafting", () => {
  for (const bad of ["wobble", "", undefined, null]) {
    const t = resolveDrawStyle(bad, false);
    assert.equal(t.accent, "#1f3fc7"); assert.equal(t.vertex.shape, "star"); assert.equal(t.label, DRAW_STYLES.drafting.label);
  }
});

test("resolveDrawStyle: dark deltas deep-merge (siblings survive)", () => {
  const sg = resolveDrawStyle("siteglass", true);
  assert.equal(sg.casing.color, "#0b0e14"); assert.equal(sg.casing.width, 4.5);
  const pr = resolveDrawStyle("precision", true);
  assert.equal(pr.aimMarkColor, "#e5e7eb"); assert.equal(pr.accent, "#3b6ce7");
  assert.equal(resolveDrawStyle("contemporary", true).accent, "#2ec927");
});

test("resolveDrawStyle: never mutates DRAW_STYLES", () => {
  const sg = resolveDrawStyle("siteglass", true);
  sg.casing.color = "MUTATED"; sg.accent = "MUTATED"; sg.rubber.width = 999;
  assert.equal(DRAW_STYLES.siteglass.casing.color, "#fff");
  assert.equal(DRAW_STYLES.siteglass.accent, "#1f3fc7");
  assert.equal(DRAW_STYLES.siteglass.rubber.width, 2);
  assert.equal(DRAW_STYLES.siteglass.dark.casing.color, "#0b0e14");
  const dl = resolveDrawStyle("drafting", false);
  dl.vertex.r = 999; dl.selection.color = "MUTATED";
  assert.equal(DRAW_STYLES.drafting.vertex.r, 3); assert.equal(DRAW_STYLES.drafting.selection.color, "#1f3fc7");
});

test("resolveDrawStyle: derived strings precomputed", () => {
  const d = resolveDrawStyle("drafting", false);
  assert.equal(d._hairline, "rgba(31, 63, 199, 0.55)");
  assert.equal(d._aimGlow, "rgba(31, 63, 199, 0.6)");
  assert.equal(d._hairlineLock.background, "rgba(31, 63, 199, 0.85)");
  assert.ok(d._hairlineLock.boxShadow.includes("rgba(31, 63, 199, 0.5)"));
  assert.ok(d._hairlineLock.boxShadowBase.includes("rgba(31, 63, 199, 0.3)"));
  for (const id of DRAW_STYLE_IDS) for (const dark of [false, true]) {
    const t = resolveDrawStyle(id, dark);
    for (const s of [t._hairline, t._aimGlow, t._hairlineLock.background, t._hairlineLock.boxShadow, t._hairlineLock.boxShadowBase]) assert.ok(isStr(s), `${id} dark=${dark}`);
  }
});

test("markerPath: star delegates to starPath, none is null, others are closed paths", () => {
  assert.equal(markerPath("star", 10, 20, 4.5), starPath(10, 20, 4.5));
  assert.equal(markerPath("none", 10, 20, 4.5), null);
  const seen = new Set();
  for (const shape of ["dot", "square", "diamond"]) {
    const p = markerPath(shape, 10, 20, 4);
    assert.match(p, /^M/); assert.match(p, /Z\s*$/); seen.add(p);
  }
  assert.equal(seen.size, 3);
  assert.equal(markerPath("square", 0, 0, 2), "M-2,-2 L2,-2 L2,2 L-2,2 Z");
  assert.equal(markerPath("diamond", 0, 0, 3), "M0,-3 L3,0 L0,3 L-3,0 Z");
});

test("drawDashFor: screen-relative; solid is FALSY (undefined)", () => {
  assert.equal(drawDashFor([6, 4], 1), "6 4");
  assert.equal(drawDashFor([6, 4], 2), "3 2");
  assert.equal(drawDashFor([2, 5], 4), "0.5 1.25");
  assert.equal(drawDashFor([6, 4], 0), "6 4");
  for (const solid of [null, [], undefined]) assert.equal(drawDashFor(solid, 2), undefined);
});

test("rgbaFromHex: pinned format; malformed input never throws", () => {
  assert.equal(rgbaFromHex("#1f3fc7", 0.55), "rgba(31, 63, 199, 0.55)");
  assert.equal(rgbaFromHex("#2ec927", 1), "rgba(46, 201, 39, 1)");
  assert.equal(rgbaFromHex("#fff", 0.5), "rgba(255, 255, 255, 0.5)");
  const shape = /^rgba\(\d+, \d+, \d+, [\d.]+\)$/;
  for (const bad of ["garbage", "#12", "#xyzxyz", "", undefined, null]) assert.match(rgbaFromHex(bad, 0.5), shape);
  assert.match(rgbaFromHex("#1f3fc7", NaN), shape);
});

// ── persistence (stubbed globalThis.localStorage) ───────────────────────────
function stubStore() {
  const store = new Map();
  globalThis.localStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => void store.set(k, String(v)),
    removeItem: (k) => void store.delete(k),
  };
  return store;
}
const unstub = () => { delete globalThis.localStorage; };

test("getDrawStyle: garbage falls back to drafting; a real value reads back; setDrawStyle round-trips", () => {
  const store = stubStore();
  try {
    store.set("spline_draw_style", "neon-vaporwave");
    assert.equal(getDrawStyle(), "drafting");
    store.set("spline_draw_style", "precision");
    assert.equal(getDrawStyle(), "precision");
    setDrawStyle("contemporary");
    assert.equal(store.get("spline_draw_style"), "contemporary");
    assert.equal(getDrawStyle(), "contemporary");
  } finally { unstub(); }
});

test("persistence never throws: quota setItem, throwing getItem, no localStorage at all", () => {
  globalThis.localStorage = {
    getItem: () => { throw new Error("denied"); },
    setItem: () => { throw new Error("QuotaExceededError"); },
    removeItem: () => {},
  };
  try {
    assert.doesNotThrow(() => setDrawStyle("siteglass"));
    assert.equal(getDrawStyle(), "drafting");
  } finally { unstub(); }
  assert.equal(typeof globalThis.localStorage, "undefined");
  assert.equal(getDrawStyle(), "drafting");
  assert.doesNotThrow(() => setDrawStyle("precision"));
});

// ── draftOutline ────────────────────────────────────────────────────────────
const OKEY = "spline_draft_outline";
test("draftOutline: default false; round-trips as explicit '1'/'0'; garbage reads false", () => {
  assert.equal(getDraftOutline(), false);   // no localStorage at all
  const store = stubStore();
  try {
    assert.equal(getDraftOutline(), false);
    setDraftOutline(true); assert.equal(getDraftOutline(), true); assert.equal(store.get(OKEY), "1");
    setDraftOutline(false); assert.equal(getDraftOutline(), false); assert.equal(store.get(OKEY), "0");
    for (const bad of ["true", "yes", "on", "2", "", "banana"]) { store.set(OKEY, bad); assert.equal(getDraftOutline(), false); }
  } finally { unstub(); }
});

test("draftOutline: setDraftOutline broadcasts; a cross-tab storage event re-broadcasts (key-gated, value-whitelisted)", () => {
  const win = new EventTarget();
  globalThis.window = win;
  const store = stubStore();
  try {
    const seen = [];
    const off = onDraftOutlineChange((v) => seen.push(v));
    setDraftOutline(true);
    assert.deepEqual(seen, [true]);
    initDraftOutline();
    const ev = new Event("storage"); ev.key = OKEY; ev.newValue = "0";
    win.dispatchEvent(ev);
    assert.deepEqual(seen, [true, false]);
    const junk = new Event("storage"); junk.key = OKEY; junk.newValue = "banana";
    win.dispatchEvent(junk);
    const other = new Event("storage"); other.key = "spline_theme"; other.newValue = "1";
    win.dispatchEvent(other);
    assert.deepEqual(seen, [true, false], "junk and foreign keys are ignored");
    off();
    setDraftOutline(true);
    assert.deepEqual(seen, [true, false], "unsubscribed");
  } finally { unstub(); delete globalThis.window; }
});

// ── segsIntersect / ringSelfIntersects (the invalidColor recolor's predicate)
test("segsIntersect: straddle true + symmetric; disjoint false; collinear overlap true; collinear gap false", () => {
  assert.equal(segsIntersect([0, 0], [4, 4], [0, 4], [4, 0]), true);
  assert.equal(segsIntersect([0, 4], [4, 0], [0, 0], [4, 4]), true);
  assert.equal(segsIntersect([0, 0], [1, 0], [0, 5], [1, 5]), false);
  assert.equal(segsIntersect([0, 0], [2, 0], [3, -1], [3, 1]), false);
  assert.equal(segsIntersect([0, 0], [4, 0], [2, 0], [6, 0]), true);
  assert.equal(segsIntersect([3, 0], [3, 4], [3, 2], [3, 6]), true);
  assert.equal(segsIntersect([0, 0], [4, 4], [2, 2], [6, 6]), true);
  assert.equal(segsIntersect([0, 0], [2, 0], [4, 0], [6, 0]), false);
  assert.equal(segsIntersect([3, 0], [3, 2], [3, 4], [3, 6]), false);
});

test("segsIntersect: shared endpoints are NOT crossings; a T-touch on the interior IS", () => {
  assert.equal(segsIntersect([0, 0], [2, 0], [2, 0], [4, 0]), false);
  assert.equal(segsIntersect([0, 0], [4, 0], [0, 0], [0, 4]), false);
  assert.equal(segsIntersect([0, 0], [4, 0], [4, 0], [4, 4]), false);
  assert.equal(segsIntersect([0, 0], [4, 0], [2, 0], [2, 3]), true);
  assert.equal(segsIntersect([2, 0], [2, 3], [0, 0], [4, 0]), true);
});

test("ringSelfIntersects: <4 verts never; square/L-shape no; bowtie yes; spike on a non-adjacent edge yes", () => {
  assert.equal(ringSelfIntersects([]), false);
  assert.equal(ringSelfIntersects([[0, 0], [1, 0]]), false);
  assert.equal(ringSelfIntersects([[0, 0], [1, 0], [0, 1]]), false);
  assert.equal(ringSelfIntersects("nope"), false);
  assert.equal(ringSelfIntersects([[0, 0], [4, 0], [4, 4], [0, 4]]), false);
  assert.equal(ringSelfIntersects([[0, 0], [4, 0], [4, 2], [2, 2], [2, 4], [0, 4]]), false);
  assert.equal(ringSelfIntersects([[0, 0], [4, 4], [4, 0], [0, 4]]), true);
  assert.equal(ringSelfIntersects([[0, 0], [4, 0], [2, 0], [2, 4]]), true);
});

console.log(`\n${n} drawstyles tests passed`);
