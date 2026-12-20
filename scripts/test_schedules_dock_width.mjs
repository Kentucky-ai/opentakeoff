// The Schedules dock keeps its width per project, as it keeps its open state (retest 2026-12-16: dragged to 921 px, it
// came back at 720 after a reload). lib/schedulesDock.js remembers it; PlanSchedules starts from it.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { recallSchedulesWidth, rememberSchedulesWidth, schedulesWidthKey } from '../frontend/src/lib/schedulesDock.js';
import { clampSchedules } from '../frontend/src/lib/rightDock.js';

const store = () => { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k), m }; };
const s = store();
assert.equal(recallSchedulesWidth('p_alpha', s), null, 'never dragged: the default width');
rememberSchedulesWidth('p_alpha', 921, s);
assert.equal(recallSchedulesWidth('p_alpha', s), 921, 'dragged to 921: 921 after a reload');
assert.equal(clampSchedules(recallSchedulesWidth('p_alpha', s), 1600), 921, 'shown at that width where the window allows it');
assert.equal(recallSchedulesWidth('p_beta', s), null, 'another project keeps its own');
assert.equal(s.m.get(schedulesWidthKey('p_alpha')), '921');
rememberSchedulesWidth('p_alpha', 'x', s);
assert.equal(recallSchedulesWidth('p_alpha', s), 921, 'nonsense is not kept');
const refusing = { getItem() { throw new Error('denied'); }, setItem() { throw new Error('denied'); } };
assert.equal(recallSchedulesWidth('p_alpha', refusing), null);
rememberSchedulesWidth('p_alpha', 900, refusing);

const panel = fs.readFileSync(new URL('../frontend/src/components/PlanSchedules.jsx', import.meta.url), 'utf8');
assert.ok(panel.includes('useState(() => recallSchedulesWidth(projectId))'), 'the dock starts at the remembered width');
assert.ok(/const resize = value => \{[^}]*rememberSchedulesWidth\(projectId, w\)/.test(panel), 'a drag or arrow key remembers it');
console.log('schedules dock width per project: ok');
