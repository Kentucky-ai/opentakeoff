// The Schedules dock opens as it was left, per project (live test r30, item 12b: it opened closed on every visit while
// the conditions rail and the Takeoffs panel came back as they were left). lib/schedulesDock.js remembers it per project.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { recallSchedulesOpen, rememberSchedulesOpen, schedulesOpenKey } from '../frontend/src/lib/schedulesDock.js';

const store = () => { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k), m }; };

const s = store();
assert.equal(recallSchedulesOpen('p_alpha', s), false, 'a project never opened starts closed');
rememberSchedulesOpen('p_alpha', true, s);
assert.equal(recallSchedulesOpen('p_alpha', s), true, 'opened on this project: it opens again');
assert.equal(recallSchedulesOpen('p_beta', s), false, 'another project keeps its own');
rememberSchedulesOpen('p_alpha', false, s);
assert.equal(recallSchedulesOpen('p_alpha', s), false, 'closed: it stays closed');
assert.equal(s.m.has(schedulesOpenKey('p_alpha')), false, 'closed leaves nothing behind');

// a storage that refuses (private mode) keeps the dock closed and never throws
const refusing = { getItem() { throw new Error('denied'); }, setItem() { throw new Error('denied'); }, removeItem() { throw new Error('denied'); } };
assert.equal(recallSchedulesOpen('p_alpha', refusing), false);
rememberSchedulesOpen('p_alpha', true, refusing);
assert.equal(recallSchedulesOpen('', s), false);

// the canvas uses it: the dock's open state comes from, and goes back to, the project's memory
const canvas = fs.readFileSync(new URL('../frontend/src/pages/TakeoffCanvas.jsx', import.meta.url), 'latin1');
assert.ok(canvas.includes('useState(() => recallSchedulesOpen(id))'));
assert.ok(canvas.includes('rememberSchedulesOpen(id, schedulesOpen)'));
console.log('schedules dock open per project: ok');
