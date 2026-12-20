// "Build from your prices": defaults, picks, trade groups and the bid note.
import assert from 'node:assert/strict';
import { bidNote, buildPicks, byTrade, chosenCounts, conditionDefault, initialChoices, offered, proposalDefault, savedCounts } from '../frontend/src/lib/libraryBuild.js';

const a1 = { id: 'a1', name: 'Wall 3-5/8', trade: 'drywall', complete: true, cost_per_unit: 28.29, unit: 'lf', params: { height: { value: 10 }, spacing: { value: 16 } } };
const a2 = { id: 'a2', name: 'Ceiling', trade: 'drywall', complete: false, cost_per_unit: null, params: {} };
const a3 = { id: 'a3', name: 'Panel', trade: 'electrical', complete: true, cost_per_unit: null, params: {} };
const build = { assemblies: [a1, a2, a3], trades: [{ trade: 'electrical', label: 'Electrical', assemblies: 1 }, { trade: 'drywall', label: 'Drywall', assemblies: 2 }],
  conditions: [{ item_id: 'i1', price_status: 'priced', existing_id: '' }, { item_id: 'i2', price_status: 'needs', existing_id: '' }, { item_id: 'i3', price_status: 'priced', existing_id: 'c9' }] };

assert.equal(proposalDefault(a1), true);
assert.equal(proposalDefault(a2), false);
assert.equal(proposalDefault(a3), false);
assert.equal(conditionDefault(build.conditions[0]), true);
assert.equal(conditionDefault(build.conditions[1]), false);
assert.equal(conditionDefault(build.conditions[2]), false);
const ch = initialChoices(build);
assert.deepEqual([...ch.assemblies], ['a1']);
assert.deepEqual([...ch.conditions], ['i1']);
assert.deepEqual(offered(build), { assemblies: 3, conditions: 2 });
assert.deepEqual(chosenCounts(ch), { assemblies: 1, conditions: 1 });
assert.deepEqual(byTrade(build).map((g) => [g.label, g.items.length]), [['Electrical', 1], ['Drywall', 2]]);

// picks carry a changed name and changed parameters only
ch.names.a1 = '  Wall, my name '; ch.params.a1 = { height: '12', spacing: '16' };
assert.deepEqual(buildPicks(build, ch), [{ assembly_id: 'a1', name: 'Wall, my name', params: { height: 12 } }, { item_id: 'i1' }]);
ch.names.a1 = 'Wall 3-5/8'; ch.params.a1 = { height: '' };
assert.deepEqual(buildPicks(build, ch), [{ assembly_id: 'a1' }, { item_id: 'i1' }]);
ch.assemblies.add('a2');
assert.equal(buildPicks(build, ch).length, 3);

// bid note
assert.deepEqual(bidNote({ cost_per_unit: 31.47, unit: 'lf', from_bid: { unit_cost: 21.4, unit: 'lf', difference_pct: 32 } }), { bid: 21.4, unit: 'lf', pct: 32, dir: 'under' });
assert.equal(bidNote({ cost_per_unit: 10, from_bid: { unit_cost: 15 } }).dir, 'over');
assert.equal(bidNote({ cost_per_unit: null, from_bid: { unit_cost: 15, difference_pct: -20 } }).dir, 'over');
assert.equal(bidNote({}), null);

assert.deepEqual(savedCounts({ saved: [{ kind: 'assembly' }, { kind: 'assembly' }, { kind: 'condition' }], conditions: { created: 5, updated: 1, unchanged: 2 } }), { assemblies: 2, conditions: 6 });
console.log('library build ok');
