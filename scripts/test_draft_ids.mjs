// Library › Add item: one client id per draft, reused by every save attempt (a retry after a lost response upserts the
// same item instead of minting a duplicate). frontend/src/lib/draftIds.js
import assert from 'node:assert/strict';
import { draftIds, newDraftIds } from '../frontend/src/lib/draftIds.js';

let n = 0;
const mint = () => `id${++n}`;
const held = newDraftIds();
const first = draftIds(null, held, mint);
const retry = draftIds(null, held, mint);
assert.deepEqual(retry, first, 'a retry of the same new draft reuses its ids');
assert.notEqual(first.primary, first.labor, 'the material item and its labor twin get their own ids');
assert.equal(n, 2, 'minted once per draft, not per attempt');
const other = draftIds(null, newDraftIds(), mint);
assert.notEqual(other.primary, first.primary, 'another new draft gets new ids');
const saved = { primary: { id: 'm1' }, labor: { id: 'l1' } };
assert.deepEqual(draftIds(saved, newDraftIds(), mint), { primary: 'm1', labor: 'l1' }, 'a saved row keeps its own ids');
const noTwin = draftIds({ primary: { id: 'm2' } }, held, mint);
assert.equal(noTwin.primary, 'm2');
assert.equal(draftIds({ primary: { id: 'm2' } }, held, mint).labor, noTwin.labor, 'a labor twin added on retry keeps one id');
console.log('draft ids: ok');
