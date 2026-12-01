// Regression: the read-only OWNER seat's canvas is view-only. Pure rules in lib/readOnlySeat.js,
// wiring pinned against TakeoffCanvas.jsx (the owner used to get live drawing tools whose autosave 403'd).
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { READ_ONLY_TOOLS, READ_ONLY_HINT, PANEL_WRITE_HANDLERS, READ_ONLY_SHAPE_COMMANDS, lockPanelHandlers, toolAllowedFor } from '../frontend/src/lib/readOnlySeat.js';

for (const t of ['area', 'rect', 'linear', 'count', 'oneclick', 'trace', 'surface', 'deduct', 'deduct-rect', 'highlight', 'cloud', 'callout', 'text', 'dimension', 'pin', 'stamp', 'approve', 'sweep', 'calibrate', 'schedule', 'annotation', 'stitch-align'])
  assert.equal(toolAllowedFor(true, t), false, `${t} is off on a read-only seat`);
for (const t of ['select', 'check', 'zone']) assert.equal(toolAllowedFor(true, t), true, `${t} stays (view / readout)`);
assert.equal(toolAllowedFor(false, 'area'), true, 'a normal seat is untouched');
assert.deepEqual([...READ_ONLY_TOOLS].sort(), ['check', 'runpick', 'runpoint', 'select', 'zone']);
assert.match(READ_ONLY_HINT, /Read-only seat/);

// only loading/syncing may replace shapes; every user edit command is refused
for (const c of ['add', 'delete', 'geom', 'patch', 'erase', 'cutout', 'reassign', 'label', 'review', 'stack', 'wall', 'surround', 'rollcut'])
  assert.equal(READ_ONLY_SHAPE_COMMANDS.has(c), false, `${c} is an edit`);
assert.deepEqual([...READ_ONLY_SHAPE_COMMANDS].sort(), ['replace', 'sync']);

// panel handlers: writers refused, viewers untouched
const calls = [];
const handlers = Object.fromEntries([...PANEL_WRITE_HANDLERS, 'onSetActive', 'onActivate', 'onLocate', 'onToggleHidden', 'onOpenSource', 'sheetLabel'].map((k) => [k, () => calls.push(k)]));
const locked = lockPanelHandlers(handlers, () => calls.push('refused'));
for (const k of PANEL_WRITE_HANDLERS) locked[k]();
assert.deepEqual([...new Set(calls)], ['refused']);
calls.length = 0;
for (const k of ['onSetActive', 'onActivate', 'onLocate', 'onToggleHidden', 'onOpenSource']) locked[k]();
assert.deepEqual(calls, ['onSetActive', 'onActivate', 'onLocate', 'onToggleHidden', 'onOpenSource']);

// every writer the canvas hands the panel is on the refuse list (a new handler must be classified)
const src = fs.readFileSync(new URL('../frontend/src/pages/TakeoffCanvas.jsx', import.meta.url), 'utf8');
const block = src.match(/panelHandlersRef\.current = \{([\s\S]*?)\n  \};/)[1];
const names = [...block.matchAll(/\b(on[A-Z]\w+)\s*:/g)].map((m) => m[1]);
const viewOnly = new Set(['onSetActive', 'onToggleHidden', 'onActivate', 'onLocate', 'onOpenSource', 'onRefreshPlays', 'onRefreshMatLib', 'onToggleCollapse', 'onHoldGesture', 'onPanelPrefs', 'onEditConditionSettings']);   // opens the rail's settings, which are inert on a read-only seat
for (const n of names) assert.ok(viewOnly.has(n) || PANEL_WRITE_HANDLERS.includes(n), `panel handler ${n} must be classified in lib/readOnlySeat.js (writer) or here (view-only)`);

// wiring
assert.match(src, /const readOnly = !!isOwner/, 'the seat comes from the auth context role');
assert.match(src, /toolAllowedFor\(readOnlyRef\.current, t\)/, 'setTool refuses drawing tools');
assert.match(src, /if \(readOnlyRef\.current\) \{ saveDataRef\.current = null; return; \}/, 'no autosave on a read-only seat');
assert.match(src, /if \(!sessionBoot \|\| sessionBoot\.id !== id \|\| !roleKnown \|\| readOnly\) return;\n    capture\.startSession/, 'no capture event stream (a POST) on a read-only seat, and none before the seat role is known');
assert.match(src, /if \(readOnlyRef\.current\) return "saved";/, 'a read-only seat never saves, whenever its role was learned');
assert.match(src, /readOnlyRef\.current && !READ_ONLY_SHAPE_COMMANDS\.has\(cmd\.type\)/, 'dispatchShape refuses edits');
assert.match(src, /locked: bidLocked !== false \|\| readOnly/, 'no auto-send (a POST) on a read-only seat');
assert.match(src, /data-read-only-seat/, 'the seat says why it cannot draw');
console.log('read-only seat: all green');
