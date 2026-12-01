// Library › Items › Review changes: a lost commit response offers a retry of the same reviewed preview.
import assert from 'node:assert/strict';
import { commitFailure } from '../frontend/src/lib/reviewCommit.js';

const lost = commitFailure(new TypeError('Failed to fetch'));
assert.equal(lost.retry, true, 'no response: the save can be retried');
assert.equal(lost.unconfirmed, true);
assert.match(lost.message, /not confirmed/);
assert.doesNotMatch(lost.message, /Failed to fetch/, 'the raw transport error is not the message');
assert.equal(commitFailure(Object.assign(new Error('Bad gateway'), { status: 502 })).retry, true, 'a server error is unconfirmed too');
const stale = commitFailure(Object.assign(new Error('costbook changed; keep your draft and review again'), { status: 409 }));
assert.deepEqual([stale.retry, stale.unconfirmed, stale.message], [false, false, 'costbook changed; keep your draft and review again']);
assert.equal(commitFailure(Object.assign(new Error('admins only'), { status: 403 })).retry, false);
console.log('review commit: ok');
