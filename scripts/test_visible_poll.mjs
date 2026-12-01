import assert from 'node:assert/strict';

// A fake document and clock: ticks while hidden send nothing; showing the tab refreshes once at once.
const listeners = new Set();
globalThis.document = {hidden: false, addEventListener: (_e, fn) => listeners.add(fn), removeEventListener: (_e, fn) => listeners.delete(fn)};
let tick = null;
globalThis.setInterval = (fn) => { tick = fn; return 1; };
globalThis.clearInterval = () => { tick = null; };
const {pollWhileVisible} = await import('../frontend/src/lib/visiblePoll.js');

let calls = 0;
const stop = pollWhileVisible(() => calls++, 15000);
tick(); tick();
assert.equal(calls, 2, 'a shown tab polls');
document.hidden = true;
for (const fn of listeners) fn();
tick(); tick(); tick();
assert.equal(calls, 2, 'a hidden tab sends nothing');
document.hidden = false;
for (const fn of listeners) fn();
assert.equal(calls, 3, 'showing the tab refreshes at once');
stop();
assert.equal(tick, null);
assert.equal(listeners.size, 0, 'stop removes the listener');
console.log('visible poll: hidden tabs stay quiet, shown tabs refresh');
