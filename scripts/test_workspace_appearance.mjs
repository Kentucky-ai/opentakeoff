import assert from 'node:assert/strict';
import { normalizeAppearance, getAppearance, setAppearance } from '../frontend/src/lib/workspaceAppearance.js';
import { previewPixelWidth, previewViewport } from '../frontend/src/lib/sheetPreview.js';
const values = new Map();
globalThis.localStorage = { getItem: k => values.get(k) ?? null, setItem: (k,v) => values.set(k,v) };
globalThis.window = new EventTarget();
assert.equal(getAppearance(), 'graphite');
for (const value of ['light','hud','graphite']) { setAppearance(value); assert.equal(getAppearance(),value); }
assert.equal(normalizeAppearance('unexpected'), 'graphite');
assert.equal(normalizeAppearance('classic'), 'graphite');   // retired look falls back to the OS
globalThis.localStorage.setItem = () => { throw new Error('storage denied'); };
setAppearance('light'); assert.equal(getAppearance(),'light');
// With nothing stored the look follows the OS; "system" unpins a stored choice.
values.clear();
globalThis.localStorage = { getItem: k => values.get(k) ?? null, setItem: (k,v) => values.set(k,v), removeItem: k => values.delete(k) };
let osDark = false;
globalThis.matchMedia = () => ({ get matches() { return osDark; }, addEventListener() {}, removeEventListener() {} });
setAppearance('system'); assert.equal(getAppearance(), 'light');
osDark = true; assert.equal(getAppearance(), 'graphite');
setAppearance('hud'); osDark = false; assert.equal(getAppearance(), 'hud');
setAppearance('system'); assert.equal(values.has('spline.workspace-look.v1'), false); assert.equal(getAppearance(), 'light');
assert.equal(previewPixelWidth(640,2),1280);
assert.equal(previewPixelWidth(1600,3),2400);
assert.equal(previewPixelWidth(NaN,NaN),640);
const page = { getViewport: ({scale}) => ({width:1200*scale,height:100000*scale}) };
const vp = previewViewport(page,2400);
assert.ok(vp.width * vp.height <= 6000001);
console.log('Workspace preferences and bounded high-resolution preview: 17 checks passed');
