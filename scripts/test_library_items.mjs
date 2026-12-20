// The Library items grid (redesign v2 §3.1): product rows, facets, search, staged edits → reviewed changes, impact,
// productivity both ways and margin ↔ markup.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { DEFAULT_VIEWS, clearOfBar, implausiblePrices, implausibleAsk, stagedPriceEdits, laborFromHours, sortRows, parseSort, nextSort, ariaSort, cellProblem, facetCounts, facetsFromJSON, facetsToJSON, filterRows, hourRate, impactOf, impactWords, laborCost,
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
// retest 5: after a labor rate is applied the inspector's Labor field said "no labor" while the grid said "$63.22 from
// hours": both read laborFromHours
{
  const applied = productRows([{ id: 'm8', name: 'Fictional door', code: 'DR-1', category: 'material', unit: 'ea', unit_cost: 412 },
    { id: 'l8', name: 'Fictional door', code: 'DR-1', category: 'labor', unit: 'ea', unit_cost: null, hours_per_unit: 1.5,
      labor_class_id: 'carp', hour_rate: 63.22 }], { tags: {}, codes: [], now })[0];
  assert.equal(laborFromHours(applied), 63.22);
  assert.equal(laborFromHours(board), null, 'a typed labor price is the price');
  assert.equal(laborFromHours(null), null);
  const insp = readFileSync(new URL('../frontend/src/components/library/ItemInspector.jsx', import.meta.url), 'utf8');
  assert.match(insp, /laborFromHours\(row\)/, 'the inspector reads the derived rate');
  assert.match(insp, /fromHours != null \? tx\("\{\{money\}\} from hours"/, 'its Labor field says "… from hours", not "no labor"');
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

// Live test 81: a huge Library price showed the raw server text "unit_cost must be a finite non-negative number", and a
// refused cell had only a red outline. The grid refuses past the Library's largest figure in words, says why under the
// cell, and an older server's refusal reads plainly.
{
  const { plainLibraryError, LIBRARY_MAX_NUMBER } = await import('../frontend/src/lib/libraryItems.js');
  assert.match(cellProblem('material', '99,999,999,999,999'), /too large/);
  assert.equal(cellProblem('material', String(LIBRARY_MAX_NUMBER)), '', 'the largest figure is allowed');
  assert.equal(cellProblem('material', '1e9'), 'Enter a number of 0 or more.', 'letters are refused with words');
  assert.equal(plainLibraryError('unit_cost must be a finite non-negative number'), 'Unit cost must be a number of 0 or more, and at most 1,000,000,000,000.');
  assert.equal(plainLibraryError('units_per_hour must be a finite positive number'), 'Units per hour must be a number more than 0, and at most 1,000,000,000,000.');
  assert.equal(plainLibraryError('unit_cost must use a decimal point and optional comma-separated thousands (got 1,5)'), 'Unit cost must use a decimal point and optional comma-separated thousands (got 1,5)');
  assert.equal(plainLibraryError('Unit cost is too large (got 1e15): the most it can be is 1,000,000,000,000'), 'Unit cost is too large (got 1e15): the most it can be is 1,000,000,000,000', 'plain words pass through');
  const { readFileSync } = await import('node:fs');
  const grid = readFileSync(new URL('../frontend/src/components/library/ItemsSection.jsx', import.meta.url), 'utf8');
  assert.match(grid, /\{problem && <span className="lib-cell-error" id=\{`lib-err-\$\{row\.key\}-\$\{column\}`\} role="alert">\{problem\}<\/span>\}/, 'the reason shows under the cell');
  assert.match(grid, /<span key=\{i\} className="lib-diff-err">\{plainLibraryError\(e\.message\)\}<\/span>/, 'review errors read plainly');
}

// bug 38: a price book's install hours. The Library keeps them on the item's labor twin (library_drop makes one); the
// row, the Labor column and the inspector read them from it, and a material item an older import left hours on shows
// them too (the inspector's save moves them onto a twin) — never "Labor hours / EA: not set" over a stored 1.5 h.
{
  const { inspectorDraft, itemHours } = await import('../frontend/src/lib/libraryItems.js');
  const door = { id: 'dm', code: 'DR-HM-3070', name: 'Fictional hollow metal door', category: 'material', unit: 'ea', unit_cost: 412 };
  const twin = { id: 'dl', code: 'DR-HM-3070', name: 'Fictional hollow metal door', category: 'labor', unit: 'ea', unit_cost: null,
    hours_per_unit: 1.5, labor_class_id: 'blend', hour_rate: 90 };
  const [row] = productRows([door, twin], { now });
  assert.equal(row.labor.id, 'dl', 'the imported twin rides on the material row');
  assert.equal(row.hours, 1.5);
  assert.equal(laborCost(row), null); assert.equal(hourRate(row), 90, 'the Labor column prices it: 1.5 h x the company rate');
  assert.deepEqual(row.statuses.filter((s) => s === 'needs'), [], 'priced from hours, not "Needs price"');
  assert.equal(inspectorDraft(row).hours, 1.5, 'the inspector shows the hours');
  const [legacy] = productRows([{ ...door, hours_per_unit: 1.5 }], { now });
  assert.equal(legacy.hours, 1.5, 'hours an older import left on the material item still show');
  assert.equal(inspectorDraft(legacy).hours, 1.5);
  assert.equal(itemHours({ ...door, hours_per_unit: 9 }, twin), 1.5, 'the twin is the source when there is one');
  assert.equal(inspectorDraft(null).hours, '');
  console.log('imported labor hours show on the row and in the inspector');
}

// R7: the drop saves a row's trade on the item ("doors"), often with no cost code; "Cost code and trade" read the cost
// code alone and said "None". The row, its Trade facet and the inspector show the stored trade (the server's
// trade_label, else the cost code's, else the item's own), and a cost code an older import wrote as its code text
// still selects that code.
{
  const { inspectorDraft, itemTrade } = await import('../frontend/src/lib/libraryItems.js');
  const codes = [{ id: 'c0811', code: '08 11 13', name: 'Hollow metal doors', trade: 'Doors' }];
  const door = { id: 'dm', code: 'DR-HM-3070', name: 'Fictional hollow metal door', category: 'material', unit: 'ea', unit_cost: 412, trade: 'doors' };
  assert.equal(itemTrade(door, []), 'Doors', 'the stored trade, with no cost code');
  assert.equal(itemTrade(door, [], [{ id: 'doors', label: 'Doors & hardware' }]), 'Doors & hardware', 'the catalog label when known');
  assert.equal(itemTrade({ ...door, trade_label: 'Doors' }, []), 'Doors', "the server's answer first");
  assert.equal(itemTrade({ ...door, trade: '', cost_code: 'c0811' }, codes), 'Doors', 'else the cost code names it');
  assert.equal(itemTrade({ id: 'x', name: 'y' }, codes), '');
  const [row] = productRows([door, { ...door, id: 'duct', code: 'DF-2412', name: 'Fictional duct', trade: 'mechanical' }], { codes, now });
  assert.equal(row.trade, 'Mechanical');
  assert.deepEqual(facetCounts(productRows([door], { codes, now })).trade, [['Doors', 1]], 'the Trade facet is not "None"');
  const [r2] = productRows([door], { codes, now });
  assert.equal(inspectorDraft(r2, codes).trade, 'Doors', 'the inspector shows it');
  const [r3] = productRows([{ ...door, cost_code: '08 11 13' }], { codes, now });
  assert.equal(inspectorDraft(r3, codes).cost_code, 'c0811', 'a code text selects its cost code');
  const src = (await import('node:fs')).readFileSync(new URL('../frontend/src/components/library/ItemInspector.jsx', import.meta.url), 'utf8');
  assert.match(src, /\{d\.trade && <small data-trade="">\{tx\("Trade: \{\{trade\}\}", \{ trade: d\.trade \}\)\}<\/small>\}/, 'shown under Cost code and trade');
  console.log('the stored trade shows on the row and in the inspector');
}

// retest 8: the column headers sort, with aria-sort
{
  assert.deepEqual(parseSort('material:desc'), { by: 'material', dir: 'desc' });
  assert.equal(parseSort('bogus:asc'), null); assert.equal(parseSort(''), null);
  assert.equal(nextSort(null, 'name'), 'name:asc');
  assert.equal(nextSort({ by: 'name', dir: 'asc' }, 'name'), 'name:desc');
  assert.equal(nextSort({ by: 'name', dir: 'desc' }, 'name'), '', 'a third click goes back to the Library order');
  assert.equal(nextSort({ by: 'name', dir: 'desc' }, 'code'), 'code:asc');
  assert.equal(ariaSort({ by: 'material', dir: 'asc' }, 'material'), 'ascending');
  assert.equal(ariaSort({ by: 'material', dir: 'desc' }, 'material'), 'descending');
  assert.equal(ariaSort({ by: 'material', dir: 'desc' }, 'labor'), 'none');
  const codes = (list) => list.map((r) => r.code ?? r.name);
  assert.deepEqual(codes(sortRows(rows, parseSort('material:asc'))).slice(0, 1), ['GB-1'], 'priced first');
  assert.equal(sortRows(rows, parseSort('material:asc')).at(-1).primary.category === 'labor' || material(sortRows(rows, parseSort('material:asc')).at(-1)) == null, true, 'blanks last');
  assert.equal(material(sortRows(rows, parseSort('material:desc')).at(-1)), null, 'blanks last when descending too');
  assert.deepEqual(sortRows(rows, parseSort('labor:desc')).map(laborCost).filter((v) => v != null), [65, 0.55]);
  assert.deepEqual(sortRows(rows, parseSort('name:asc')).map((r) => r.name), [...rows.map((r) => r.name)].sort((a, b) => a.localeCompare(b)));
  assert.equal(sortRows(rows, null), rows, 'no sort: the Library order as it is');
  const used = { [rows[2].key]: 3, [rows[0].key]: 1 };
  assert.deepEqual(sortRows(rows, parseSort('used:desc'), { usedCount: (r) => used[r.key] || 0 }).slice(0, 2).map((r) => r.key), [rows[2].key, rows[0].key]);
  const grid = readFileSync(new URL('../frontend/src/components/library/ItemsSection.jsx', import.meta.url), 'utf8');
  assert.match(grid, /aria-sort=\{ariaSort\(sort, c\)\}/, 'every header carries aria-sort');
  assert.match(grid, /className="lib-sort" data-fit-text="" onClick=\{\(\) => \{ setUrl\(\{ sort: nextSort\(sort, c\) \}\)/, 'a header click sorts');
  assert.match(readFileSync(new URL('../frontend/src/lib/fitColumns.js', import.meta.url), 'utf8'), /button:not\(\[data-fit-text\]\)/,
    'a header holding its sort button is still measured by its words');
  console.log('library items: headers sort');
}

// retest 10: the "1 unsaved change" bar floated over the edited row's Name cell; the row scrolls clear of it
{
  const bar = { top: 700, bottom: 744 };
  assert.equal(clearOfBar({ top: 690, bottom: 722 }, bar), 30, 'a row under the bar moves up by the overlap and a gap');
  assert.equal(clearOfBar({ top: 650, bottom: 690 }, bar), 0, 'a row clear of the bar stays');
  assert.equal(clearOfBar({ top: 760, bottom: 792 }, bar), 0, 'a row below the bar (the bar sits after the table) stays');
  assert.equal(clearOfBar({ top: 660, bottom: 694 }, bar), 2, 'closer than the gap counts as covered');
  assert.equal(clearOfBar(null, bar), 0);
  const grid = readFileSync(new URL('../frontend/src/components/library/ItemsSection.jsx', import.meta.url), 'utf8');
  assert.match(grid, /className="lib-bars" ref=\{barsRef\}/);
  assert.match(grid, /clearOfBar\(row\.getBoundingClientRect\(\), barsRef\.current\.getBoundingClientRect\(\)\)/);
  assert.match(readFileSync(new URL('../frontend/src/pages/Library.css', import.meta.url), 'utf8'), /\.lib-main:has\(\.lib-bars\) \{ scroll-padding-bottom: 96px; \}/);
  assert.match(readFileSync(new URL('../frontend/src/pages/Library.css', import.meta.url), 'utf8'), /@media \(min-width: 761px\) \{ \.lib-bars \{ bottom: -80px; \} \}/,
    'the bar sits at the pane edge, not 112 px up over the rows');
  console.log('library items: the unsaved-changes bar never covers the edited row');
}

// retest 12: a typed 12.345 was kept in the Library and shown there as $12.35; a Library unit price shows the decimals it
// was saved with, a derived rate (hours × a loaded rate) to the cent
{
  const { formatPrice } = await import('../frontend/src/lib/displayFormat.js');
  assert.equal(formatPrice(12.345), '$12.345');
  assert.equal(formatPrice(12.5), '$12.50');
  assert.equal(formatPrice(0.1234), '$0.1234');
  const grid = readFileSync(new URL('../frontend/src/components/library/ItemsSection.jsx', import.meta.url), 'utf8');
  assert.match(grid, /const money = \(v\) => formatPrice\(v, currency\);/, 'the grid, its review and the inspector show the saved decimals');
  assert.match(grid, /money\(cents\(fromHours\)\)/);
  assert.doesNotMatch(grid, /formatMoney\(/);
  const insp = readFileSync(new URL('../frontend/src/components/library/ItemInspector.jsx', import.meta.url), 'utf8');
  assert.match(insp, /money\(cents\(laborFromHours\(row\)\)\)/);
  console.log('library items: a unit price keeps the decimals it was saved with');
}

// retest 13: a hand edit 48.50 → 4,850 (inspector) or 52.75 → 5,275 (grid) asks before saving, as the Estimate does
{
  const money = (v) => `$${Number(v).toFixed(2)}`;
  const one = implausiblePrices([{ name: 'Fictional lockset', unit: 'ea', before: '48.50', after: '4,850' }]);
  assert.equal(one.length, 1); assert.equal(one[0].why, 'ratio'); assert.equal(one[0].ratio, 100);
  const ask = implausibleAsk(one, money);
  assert.equal(ask.title, 'Use $4850.00/EA?');
  assert.equal(ask.body, 'It was $48.50/EA — this is 100× that.');
  assert.equal(ask.cancelLabel, 'Keep editing', 'never blocks: confirming saves as typed');
  assert.equal(implausiblePrices([{ name: 'x', unit: 'ea', before: 48.5, after: 52 }]).length, 0, 'an ordinary change asks nothing');
  assert.equal(implausiblePrices([{ name: 'x', unit: 'ea', before: 48.5, after: '' }]).length, 0, 'clearing a price asks nothing');
  assert.equal(implausiblePrices([{ name: 'x', unit: 'ea', before: '', after: 52 }]).length, 0, 'a first price with nothing to compare');
  assert.equal(implausiblePrices([{ name: 'x', unit: 'sf', before: '', after: 25000 }])[0].why, 'rate', 'past what anything costs per SF');
  assert.equal(implausiblePrices([{ name: 'x', unit: 'ea', before: 48.5, after: 4.85 }])[0].why, 'ratio', 'a tenth asks too');
  // the grid: the staged price cells with what each was
  const staged = new Map([[board.key, { material: '60', name: 'Fictional board' }], [demo.key, { labor: '6500' }], [paint.key, { waste: '10' }]]);
  const edits = stagedPriceEdits(rows, staged);
  assert.deepEqual(edits.map((e) => [e.part, e.before, e.after]), [['material', 0.6, '60'], ['labor', 65, '6500']]);
  const many = implausiblePrices(edits);
  assert.equal(many.length, 2);
  assert.equal(implausibleAsk(many, money).title, 'Save 2 prices that look off?');
  const grid = readFileSync(new URL('../frontend/src/components/library/ItemsSection.jsx', import.meta.url), 'utf8');
  assert.match(grid, /const off = implausiblePrices\(stagedPriceEdits\(rows, staged\)\);\n\s*if \(off\.length && !\(await confirmDialog\(implausibleAsk\(off, money\)\)\)\)/);
  const insp = readFileSync(new URL('../frontend/src/components/library/ItemInspector.jsx', import.meta.url), 'utf8');
  assert.match(insp, /if \(off\.length && !\(await confirmDialog\(implausibleAsk\(off, money\)\)\)\) return;\n\s*setBusy\(true\)/, 'asked before the inspector saves');
  console.log('library items: an implausible hand-typed price asks before saving');
}

// an item with no unit reads "Material / unit" and "1 unit covers", never "Material / UNIT" (tester); a unit is in capitals
{
  const { unitWord } = await import('../frontend/src/lib/libraryItems.js');
  assert.equal(unitWord(''), 'unit');
  assert.equal(unitWord(null), 'unit');
  assert.equal(unitWord('  '), 'unit');
  assert.equal(unitWord('sf'), 'SF');
  console.log('unit word ok');
}
