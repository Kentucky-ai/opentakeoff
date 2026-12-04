// Doors and Windows are separate trades (review 2026-12-03): a Doors package opens only the Doors suite, a Windows
// package only Windows; the legacy combined Doors & windows package opens both (lib/tradeSuites.js).
import assert from 'node:assert/strict';
import { isDoorsTrade, isWindowsTrade, isWallsTrade } from '../frontend/src/lib/tradeSuites.js';
const doors = { trade: 'doors', label: 'Doors', suite_id: 'doors_windows' };
const windows = { trade: 'windows', label: 'Windows', suite_id: 'doors_windows' };
const legacy = { trade: 'doors_windows', label: 'Doors & windows', suite_id: 'doors_windows' };
assert.equal(isDoorsTrade(doors), true); assert.equal(isWindowsTrade(doors), false, 'a doors package never opens windows');
assert.equal(isWindowsTrade(windows), true); assert.equal(isDoorsTrade(windows), false, 'a windows package never opens doors');
assert.equal(isDoorsTrade(legacy), true); assert.equal(isWindowsTrade(legacy), true, 'the legacy combined trade opens both');
assert.equal(isDoorsTrade({ suite_id: 'doors_windows' }), true, 'a bare suite package (no trade, no label) keeps both');
assert.equal(isDoorsTrade({ trade: 'flooring', label: 'Flooring' }), false);
assert.equal(isWallsTrade({ trade: 'drywall', label: 'Drywall & framing' }), true);
assert.equal(isDoorsTrade(null), false);
console.log('trade suites split: ok');
