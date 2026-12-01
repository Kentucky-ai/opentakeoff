// The Library items grid (redesign v2 §3.1): product rows, facets, search, staged edits → reviewed changes, impact,
// productivity both ways and margin ↔ markup.
import assert from 'node:assert/strict';
import { DEFAULT_VIEWS, cellProblem, facetCounts, facetsFromJSON, facetsToJSON, filterRows, hourRate, impactOf, impactWords, laborCost,
  loadViews, marginToMarkup, markupToMargin, material, productRows, productivityBoth, saveViews, stagedCount, stagedToChanges,
  wasteHint } from '../frontend/src/lib/libraryItems.js';

const now = Date.parse('2026-10-31T12:00:00Z');
const items = [
  { id: 'm1', name: 'Fictional board', code: 'GB-1', category: 'material', unit: 'sf', unit_cost: 0.6, suggested_waste: 10, vendor: 'Fictional supply', cost_code: 'dw', price_updated_at: '2026-10-30T00:00:00Z', aliases: ['gypsum'] },
  { id: 'l1', name: 'Fictional board', code: 'GB-1', category: 'labor', unit: 'sf', unit_cost: 0.55, hours_per_unit: 0.02, price_updated_at: '2026-09-01T00:00:00Z' },
  { id: 'm2', name: 'Fictional paint', code: 'PT-1', category: 'material', unit: 'gal', unit_cost: null, cost_code: 'pt' },
  { id: 'l2', name: 'Fictional demo labor', code: 'DM-1', category: 'labor', unit: 'ea', unit_cost: 65 },
  { id: 's1', name: 'Fictional scaffold sub', category: 'subcontract', unit: 'ls', unit_cost: 1200 },
];
const codes = [{ id: 'dw', code: '09 21', name: 'Gypsum board', trade: 'Drywall' }, { id: 'pt', code: '09 91', name: 'Painting', trade: 'Paint' }];
const rows = productRows(items, { tags: { m2: ['sample'], s1: ['lobby'] }, codes, now });
assert.equal(rows.length, 4, 'one row per product: the board and its labor twin are one row');
const board = rows.find((r) => r.code === 'GB-1');
assert.equal(board.labor.id, 'l1');
assert.equal(material(board), 0.6); assert.equal(laborCost(board), 0.55); assert.equal(board.hours, 0.02);
assert.equal(board.type, 'Material + labor'); assert.equal(board.trade, 'Drywall');
assert.deepEqual(board.statuses, ['changed', 'priced']);
const paint = rows.find((r) => r.code === 'PT-1');
assert.deepEqual(paint.statuses, ['needs', 'sample']);
const demo = rows.find((r) => r.code === 'DM-1');
assert.equal(demo.type, 'Labor'); assert.equal(material(demo), null); assert.equal(laborCost(demo), 65);
assert.equal(rows.find((r) => r.primary.id === 's1').type, 'Subcontract');
// labor from hours (concrete trade check 2026-11-21): a labor part with no price but hours × a labor class shows that
// derived rate and counts as priced, not "Needs price"
{
  const hr = productRows([{ id: 'm9', name: 'Fictional rebar', code: 'RB-4', category: 'material', unit: 'lf', unit_cost: 0.72 },
    { id: 'l9', name: 'Fictional rebar', code: 'RB-4', category: 'labor', unit: 'lf', unit_cost: null, hours_per_unit: 0.012,
      labor_class_id: 'rod', hour_rate: 0.528 }], { tags: {}, codes: [], now })[0];
  assert.equal(laborCost(hr), null); assert.equal(hourRate(hr), 0.528);
  assert.ok(!hr.statuses.includes('needs') && hr.statuses.includes('priced'));
  assert.equal(hourRate(board), null);
}

// facets and search
const counts = facetCounts(rows);
assert.deepEqual(counts.trade, [['Drywall', 1], ['Paint', 1], ['', 2]], 'blank values last');
assert.deepEqual(filterRows(rows, { facets: { status: ['needs'] } }).map((r) => r.code), ['PT-1']);
assert.deepEqual(filterRows(rows, { facets: { trade: new Set(['Drywall', 'Paint']), status: ['priced'] } }).map((r) => r.code), ['GB-1']);
assert.deepEqual(filterRows(rows, { query: 'gyps' }).map((r) => r.code), ['GB-1'], 'aliases are searched');
assert.deepEqual(filterRows(rows, { query: 'fictional supply' }).map((r) => r.code), ['GB-1'], 'supplier is searched');
assert.deepEqual(filterRows(rows, { query: 'pt-1' }).map((r) => r.code), ['PT-1'], 'codes are searched');
assert.deepEqual(filterRows(rows, { facets: { tag: ['lobby'] } }).length, 1);
assert.equal(DEFAULT_VIEWS[1].name, 'Needs price');
assert.deepEqual(facetsToJSON(facetsFromJSON({ status: ['needs'], trade: [] })), { status: ['needs'] });
const mem = new Map(); const storage = { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, v) };
saveViews(storage, [{ id: 'v1', name: 'Drywall', facets: { trade: ['Drywall'] } }]);
assert.equal(loadViews(storage)[0].name, 'Drywall');
assert.deepEqual(loadViews({ getItem: () => { throw new Error('blocked'); } }), [], 'blocked storage is empty, never a crash');

// staged edits: the name goes to both twins; a labor price on a row without labor creates its labor item
let next = 0;
const staged = new Map([[board.key, { name: 'Fictional board X', material: '0.66', waste: '10' }], [paint.key, { labor: '0.95' }]]);
assert.equal(stagedCount(rows, staged), 3, 'a cell typed back to its saved value is not a change');
const changes = stagedToChanges(rows, staged, () => `new${++next}`);
assert.deepEqual(changes, [
  { id: 'm1', fields: { name: 'Fictional board X', unit_cost: '0.66' } },
  { id: 'l1', fields: { name: 'Fictional board X' } },
  { id: 'new1', create: true, fields: { name: 'Fictional paint', code: 'PT-1', unit: 'gal', category: 'labor', unit_cost: '0.95' } },
]);
assert.equal(cellProblem('name', ' '), 'A name is required.');
assert.equal(cellProblem('waste', '120'), 'Waste is a percentage between 0 and 100.');
assert.equal(cellProblem('material', '-1'), 'Enter a number of 0 or more.');
assert.equal(cellProblem('material', ''), '', 'a blank price is "needs price", allowed');
assert.equal(wasteHint('0.1'), 10); assert.equal(wasteHint('10'), null);

// impact
const usage = { m1: { assemblies: [{ id: 'a1' }], conditions: [{ id: 'c1' }], projects: [{ id: 'p1' }, { id: 'p2' }] }, l1: { assemblies: [{ id: 'a1' }], conditions: [], projects: [{ id: 'p1' }] } };
const impact = impactOf(usage, ['m1', 'l1']);
assert.equal(impact.assemblies.length, 1); assert.equal(impact.projects.length, 2);
assert.equal(impactWords(impact), 'affects 1 assembly, 1 condition, 2 open estimates');
assert.equal(impactWords(impactOf(usage, ['zz'])), 'not used yet');

// productivity both ways, margin and markup
assert.equal(productivityBoth(40, 'sf'), '40 SF/crew-hr = 0.025 crew-hr/SF');
assert.equal(productivityBoth(0, 'sf'), '');
assert.equal(marginToMarkup(30), 42.86); assert.equal(markupToMargin(20), 16.67);
console.log('library items: ok');
