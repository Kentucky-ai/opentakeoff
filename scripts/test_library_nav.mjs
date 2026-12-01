// Library index ("the spec book", redesign v2 §3): section keys, index entries, counts / △ marks, setup step targets
// and query strings. Updated deliberately for the redesign: the index is Items · Labor · Equipment · Assemblies ·
// Conditions · Cost codes · Price lists & imports · Pricing rules · Templates, and every older ?tab= key still opens.
import assert from 'node:assert/strict';
import { COSTBOOK_SECTIONS, LIBRARY_INDEX, LIBRARY_SECTIONS, LIBRARY_UTILITIES, SECTION_LABELS, TEMPLATE_TABS, indexEntry,
  itemsNeedingYou, librarySection, sectionSearch, sectionStatus, setupProgress, stepSection, templateTab } from '../frontend/src/lib/libraryNav.js';

assert.deepEqual(LIBRARY_INDEX.map((s) => s.label), ['Items', 'Labor', 'Equipment', 'Assemblies', 'Conditions', 'Cost codes',
  'Price lists & imports', 'Pricing rules', 'Templates']);
assert.deepEqual(LIBRARY_INDEX.map((s) => s.number), ['01', '02', '03', '04', '05', '06', '07', '08', '09']);
assert.deepEqual(LIBRARY_UTILITIES.map((s) => s.id), ['setup']);

// Every ?tab= key that existed before the redesign still opens: it lights up its index entry.
const legacy = ['setup', 'cost_items', 'labor_crews', 'equipment', 'cost_codes', 'taxes', 'assembly', 'conditions', 'bidsheets', 'estimate', 'proposal', 'rfi', 'letterhead'];
for (const key of legacy) { assert.equal(librarySection(key), key); assert.ok(SECTION_LABELS[key], key); assert.ok(LIBRARY_SECTIONS.includes(key)); }
assert.equal(indexEntry('taxes'), 'pricing', 'tax jurisdictions live in Pricing rules');
for (const [key] of TEMPLATE_TABS) { assert.equal(indexEntry(key), 'templates'); assert.equal(templateTab(key), key); }
assert.equal(templateTab('templates'), 'proposal');
assert.equal(indexEntry('cost_items'), 'cost_items');
for (const bad of [null, '', 'nope', 'map', '__proto__']) assert.equal(librarySection(bad), 'cost_items', 'unknown keys open Items, the home');
assert.deepEqual(Object.keys(COSTBOOK_SECTIONS), ['cost_items', 'labor_crews', 'equipment', 'cost_codes', 'taxes']);

const steps = [
  { id: 'rates', done: false, href: '/library?tab=cost_items' },
  { id: 'labor', done: false, optional: true, href: '/library?tab=labor_crews' },
  { id: 'assemblies', done: true, optional: true, href: '/library?tab=assembly' },
  { id: 'company', done: true, href: '/settings#company' },
  { id: 'outputs', done: true, optional: true, href: '/library?tab=proposal' },
];
assert.deepEqual(setupProgress(steps), { done: 3, total: 5, next: steps[0] });
assert.deepEqual(setupProgress(undefined), { done: 0, total: 0, next: null });
assert.equal(setupProgress(steps.map(s => s.optional ? s : { ...s, done: true })).next, null, 'optional steps are never "next"');

// Nothing is claimed while the data behind a status is still loading.
for (const key of [...LIBRARY_INDEX.map((s) => s.id), 'setup']) assert.equal(sectionStatus(key, {}), null, `${key} shows no status before data`);

const setup = { steps, counts: { items: 0, labor_classes: 2, crews: 1, productivity: 0, equipment: 0, cost_codes: 7, taxes: 0 } };
assert.deepEqual(sectionStatus('setup', { setup }), { count: null, needs: 0, text: '3 of 5', tone: 'todo' });
assert.equal(sectionStatus('setup', { setup: { steps: steps.map(s => ({ ...s, done: true })) } }).text, 'Ready');

// Rates: setup's counts until the costbook arrives, then the costbook itself.
assert.equal(sectionStatus('cost_items', { setup }).tone, 'todo', 'items are the one required list');
assert.equal(sectionStatus('labor_crews', { setup }).count, 3, 'labor sums classes, crews and productivity');
const book = { items: [{ id: 'a', unit_cost: 2 }, { id: 'b', unit_cost: null }, { id: 'c', unit_cost: 4 }], labor_classes: [], crews: [],
  productivity: [], equipment: [{ id: 'e' }], cost_codes: [], taxes: [], item_tags: { c: ['sample'] } };
assert.equal(itemsNeedingYou(book), 2, 'no price, or a sample price');
assert.deepEqual(sectionStatus('cost_items', { setup, book }), { count: 3, needs: 2, text: '2 need you', tone: 'todo' });
assert.deepEqual(sectionStatus('labor_crews', { setup, book }), { count: 0, needs: 0, text: 'Not set up', tone: 'none' }, 'the loaded costbook wins');
assert.equal(sectionStatus('equipment', { book }).count, 1);
assert.equal(sectionStatus('conditions', { conditions: { conditions: [{ id: 1 }, { id: 2 }] } }).count, 2);
assert.equal(sectionStatus('imports', { batches: [{ id: 1 }, { id: 2, rolled_back_at: 'x' }] }).count, 1, 'rolled-back batches do not count');

// Templates: custom documents counted; a missing letterhead needs you.
const lib = {
  bidsheets: [{ id: 'builtin', builtin: true }],
  templates: { estimate: [{ id: 'builtin', builtin: true }], proposal: [{ id: 'builtin', builtin: true }, { id: 'p1' }, { id: 'p2' }], rfi: [{ id: 'builtin', builtin: true }], assembly: [{ id: 'builtin', builtin: true }] },
  letterhead: { logo: false },
};
assert.equal(sectionStatus('templates', { lib, setup }).count, 2);
assert.equal(sectionStatus('templates', { lib, setup }).needs, 0, 'company details print the letterhead');
assert.equal(sectionStatus('templates', { lib, setup: { steps: steps.map(s => s.id === 'company' ? { ...s, done: false } : s) } }).needs, 1);
assert.equal(sectionStatus('assembly', { lib }).count, 0, 'built-in assemblies are not company assemblies');
assert.equal(sectionStatus('assembly', { lib: { ...lib, templates: { ...lib.templates, assembly: [{ id: 'x' }] } } }).count, 1);

// Step hrefs from the backend: Library hrefs switch in place, anything else leaves the page.
assert.equal(stepSection('/library?tab=cost_items'), 'cost_items');
assert.equal(stepSection('/library?project=p1&tab=assembly'), 'assembly');
assert.equal(stepSection('/library?tab=proposal#top'), 'proposal');
assert.equal(stepSection('/library'), 'cost_items');
assert.equal(stepSection('/library?tab=unknown'), 'cost_items', 'same fallback as the page');
assert.equal(stepSection('/settings#company'), null);
assert.equal(stepSection(undefined), null);

// Switching keeps ?project, drops the bid-sheet mapping view, and an open item belongs to Items only.
assert.equal(sectionSearch('?project=p1&tab=setup', 'taxes'), '?project=p1&tab=taxes');
assert.equal(sectionSearch(new URLSearchParams('tab=bidsheets&map=abc'), 'rfi'), '?tab=rfi');
assert.equal(sectionSearch('?tab=cost_items&item=abc', 'cost_items'), '?tab=cost_items&item=abc');
assert.equal(sectionSearch('?tab=cost_items&item=abc', 'assembly'), '?tab=assembly');
console.log('library nav: ok');
