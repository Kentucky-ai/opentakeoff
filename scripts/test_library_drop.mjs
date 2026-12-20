// The Library drop box's pure parts: accepted files, headline, fixes as server changes, trades, learned groups.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { DROP_ACCEPT, MAX_DROPPED, doneWords, isJunkPath, readDropped, aiCostText, costWithout, countsNote, fixChange, headlineOf, learnedGroups, lookFixes, lookItems, lookRows, needsLook, normalizeFix, plural, priceChange,
  categoryWord, foundOf, repeatedNames, resumeAs, rowFixes, rowsByTrade, splitDropped, useWith, withoutText } from '../frontend/src/lib/libraryDrop.js';

// files
const f = (name) => ({ name });
const { ok, skipped } = splitDropped([f('Prices.XLSX'), f('quote.pdf'), f('scan.HEIC'), f('pack.otprices'), f('notes.exe'), f('noext'), null]);
assert.deepEqual(ok.map((x) => x.file.name), ['Prices.XLSX', 'quote.pdf', 'scan.HEIC', 'pack.otprices']);
assert.equal(skipped.length, 2);
assert.ok(DROP_ACCEPT.includes('.tiff') && DROP_ACCEPT.includes('.otprices') && DROP_ACCEPT.startsWith('.xlsx'));
assert.deepEqual(splitDropped(undefined), { ok: [], skipped: [], junk: 0, over: 0 });

// headline
assert.deepEqual(headlineOf({ totals: { items: 412, trades: 6, need_look: 9, files: 5 } }), { items: 412, trades: 6, needLook: 9, files: 5 });
assert.deepEqual(headlineOf({ rows: [{ look: [{ why: 'x' }] }, {}], files: [{}] }), { items: 2, trades: 0, needLook: 1, files: 1 });
assert.equal(plural(1), ''); assert.equal(plural(0), 's'); assert.equal(plural(9), 's');
// a labor-rates file: 0 items and 4 rates is not "nothing reads as a price list" (the review says what it found)
const rates = { totals: { items: 0, trades: 0 }, rows: [], labor: [{ name: 'Carpenter', base_wage: 42 }, { name: 'Laborer', base_wage: 31 },
  { name: 'Foreman', base_wage: 51 }, { name: 'Apprentice', base_wage: 24 }, { name: 'Old', base_wage: 1, state: 'skip' }] };
assert.deepEqual(foundOf(rates), { items: 0, labor: 4, paid: 0, nothing: false });
assert.deepEqual(foundOf({ totals: { items: 0 }, rows: [], paid: [{ name: 'x' }] }), { items: 0, labor: 0, paid: 1, nothing: false });
assert.equal(foundOf({ totals: { items: 0 }, rows: [] }).nothing, true);
assert.equal(foundOf(null).nothing, true);

// fixes
assert.deepEqual(normalizeFix('use'), { action: 'use' });
assert.equal(normalizeFix({ nope: 1 }), null);
const row = { key: 'r1', name: 'Drywall 5/8', state: 'new' };
assert.deepEqual(fixChange(row, { action: 'use', item_id: 'abc', label: 'Same item' }), { key: 'r1', action: 'use', item_id: 'abc' });
assert.deepEqual(fixChange(row, 'new'), { key: 'r1', action: 'new' });
assert.equal(fixChange(row, null), null);
assert.deepEqual(priceChange(row, '$14.50'), { key: 'r1', unit_cost: 14.5 });
assert.deepEqual(priceChange(row, '1,250.50'), { key: 'r1', unit_cost: 1250.5 });
assert.deepEqual(priceChange(row, 'abc'), { error: true });
assert.deepEqual(priceChange(row, ''), { error: true });
assert.deepEqual(priceChange(row, '-3'), { error: true });

// need a look leaves out skipped rows
assert.deepEqual(lookRows({ rows: [{ key: 'a', look: [{}] }, { key: 'b', look: [{}], state: 'skip' }, { key: 'c', look: [] }] }).map((r) => r.key), ['a']);

// trades: the server's order, then others, then no trade
const drop = { totals: { by_trade: [{ trade: 'drywall', label: 'Drywall & framing', items: 2 }, { trade: 'electrical', label: 'Electrical', items: 1 }] },
  rows: [{ key: '1', trade: 'electrical' }, { key: '2', trade: 'drywall' }, { key: '3', trade: 'drywall' }, { key: '4', trade: 'paint' }, { key: '5' }, { key: '6', trade: 'drywall', state: 'skip' }] };
const groups = rowsByTrade(drop, 'Other');
assert.deepEqual(groups.map((g) => [g.label, g.rows.length]), [['Drywall & framing', 2], ['Electrical', 1], ['paint', 1], ['Other', 1]]);

// notes and learned groups
const words = { price: (n) => (n === 1 ? 'price' : 'prices'), labor: (n) => (n === 1 ? 'labor rate' : 'labor rates'), paid: () => 'paid prices' };
assert.equal(countsNote({ counts: { items: 48, labor: 1 } }, words), '48 prices, 1 labor rate');
assert.equal(countsNote({}, words), '');
const learned = { markups: [{ key: 'profit' }, { key: 'bond' }], labor_rates: [], inclusions: ['a'], exclusions: ['b', 'c'], terms: [], warranty: '1 year', outline: ['Scope', 'Pricing'] };
assert.deepEqual(learnedGroups(learned), [{ id: 'markups', count: 2 }, { id: 'wording', count: 4 }, { id: 'outline', count: 2 }]);
assert.deepEqual(learnedGroups(null), []);
assert.deepEqual(useWith({ markups: true }, 'labor', true), { markups: true, labor: true, wording: false, outline: false });
assert.deepEqual(useWith(null, 'outline', false), { markups: false, labor: false, wording: false, outline: false });

// AI cost
assert.equal(aiCostText({ estimate_usd: 0.002 }), '$0.002');
assert.equal(aiCostText({ estimate_usd: 0.1 }), '$0.10');
assert.equal(aiCostText({}), '');
// buttons come only from look.fixes, once each; cost carries the look's pct; use carries the matched item
const sell = { key: 's1', name: 'VAV box', file: 0, unit_cost: 1850, state: 'new', look: [{ why: 'sell_price', title: 'Price includes markup', text: 'x', pct: 15, fixes: ['cost', 'keep'] }, { why: 'x', fixes: ['keep', 'skip'] }] };
assert.deepEqual(lookFixes(sell).map((f) => f.action), ['cost', 'keep', 'skip']);
assert.equal(lookFixes(sell)[0].pct, 15);
const near = { key: 'm', name: 'Board', file: 1, match: { item_id: 'it9' }, look: [{ why: 'match', fixes: ['use', 'new'] }] };
assert.equal(lookFixes(near)[0].item_id, 'it9');
assert.deepEqual(fixChange(near, lookFixes(near)[0]), { key: 'm', action: 'use', item_id: 'it9' });
assert.deepEqual(fixChange(sell, lookFixes(sell)[0]), { key: 's1', action: 'cost' });
assert.equal(costWithout(115, 15), 100);
assert.equal(costWithout(null, 15), null);
assert.equal(needsLook({ look: [{}], looked: true }), false);
assert.equal(needsLook({ look: [{}] }), true);

// the same single reason is one group across files (each row names its file); a lone row stays a row
const rowOf = (key, file, why = 'sell_price') => ({ key, file, name: key, state: 'new', look: [{ why, title: 'Price includes markup', text: 't', pct: 15, fixes: ['cost', 'keep'] }] });
const gdrop = { files: [{ index: 0, name: 'bid_a.pdf' }, { index: 1, name: 'bid_b.pdf' }],
  rows: [rowOf('a', 0), rowOf('b', 0), rowOf('c', 1), rowOf('d', 0), { ...rowOf('e', 0), looked: true }, { ...rowOf('f', 0, 'no_unit'), look: [{ why: 'no_unit', title: 'No unit', fixes: ['keep', 'skip'] }] }] };
const items = lookItems(gdrop);
assert.deepEqual(items.map((i) => [i.kind, i.kind === 'group' ? i.rows.length : 1]), [['group', 4], ['row', 1]]);
assert.equal(items[0].fileName, '');
assert.equal(items[0].fileNames, true);
assert.deepEqual(items[0].rows.map((r) => r.fileName), ['bid_a.pdf', 'bid_a.pdf', 'bid_b.pdf', 'bid_a.pdf']);
assert.deepEqual(items[0].fixes.map((f) => f.action), ['cost', 'keep']);
assert.equal(items[0].pct, 15);
// a row with two reasons is never folded into a group whose buttons answer only one of them
const two = lookItems({ files: [], rows: [rowOf('p', 0), rowOf('q', 0), { ...rowOf('r', 0), look: [...rowOf('r', 0).look, { why: 'match', fixes: ['use', 'new'] }] }] });
assert.deepEqual(two.map((i) => [i.kind, i.kind === 'group' ? i.rows.length : 1]), [['group', 2], ['row', 1]]);
assert.deepEqual(two[0].fixes.map((f) => f.action), ['cost', 'keep']);
// "use" is never a group button
const ng = lookItems({ files: [], rows: [{ ...near, key: 'n1' }, { ...near, key: 'n2' }] })[0];
assert.deepEqual(ng.fixes.map((f) => f.action), ['new']);
// ... so each held "Close to X. Same item, or a new one?" row has its own Same item / Add as new buttons, with its own item
assert.deepEqual(ng.rows.map((r) => rowFixes(ng, r).map((f) => [f.action, f.item_id])), [[['use', 'it9'], ['new', undefined]], [['use', 'it9'], ['new', undefined]]]);
assert.deepEqual(fixChange(ng.rows[1], rowFixes(ng, ng.rows[1])[0]), { key: 'n2', action: 'use', item_id: 'it9' });
// a group whose buttons answer every row adds none per row
assert.deepEqual(items[0].rows.map((r) => rowFixes(items[0], r)), [[], [], [], []]);

// an open review comes back after a reload or in another browser (the drop is stored on the server); a done one does not
assert.equal(resumeAs({ id: 'd', status: 'ready', rows: [] }), 'review');
assert.equal(resumeAs({ id: 'd', status: 'reading' }), 'reading');
assert.equal(resumeAs({ id: 'd', status: 'accepted', rows: [{ key: 'a', look: [{ why: 'match' }] }] }), 'held');
assert.equal(resumeAs({ id: 'd', status: 'accepted', rows: [{ key: 'a', look: [{ why: 'match' }], looked: true }] }), '');
for (const status of ['cancelled', 'undone', 'failed']) assert.equal(resumeAs({ id: 'd', status, rows: [] }), '');
assert.equal(resumeAs(null), '');
assert.deepEqual(withoutText(['a'], 'b', false), ['a', 'b']);
assert.deepEqual(withoutText(['a', 'b'], 'b', true), ['a']);
const twins = [{ name: '6" stud', category: 'material' }, { name: '6" STUD', category: 'labor' }, { name: 'Tape', category: 'material' }, { name: 'Crane', category: 'equipment' }];
const rep = repeatedNames(twins);
assert.deepEqual(twins.map((r) => categoryWord(r, rep)), ['material', 'labor', '', 'equipment']);
assert.equal(categoryWord({ name: 'x' }), '');
// folders: hidden and system files are left out silently, relative paths are kept, the cap is 300
assert.equal(isJunkPath('Old Bids/.DS_Store'), true);
assert.equal(isJunkPath('Old Bids/~$bid.docx'), true);
assert.equal(isJunkPath('Quotes/Thumbs.db'), true);
assert.equal(isJunkPath('.hidden/a.pdf'), true);
assert.equal(isJunkPath('__MACOSX/Old Bids/a.pdf'), true);
assert.equal(isJunkPath('Old Bids/scan0017.pdf'), false);
const withPath = (name, path) => ({ file: { name }, path });
const mixed = splitDropped([withPath('scan0017.pdf', 'Old Bids/scan0017.pdf'), withPath('.DS_Store', 'Old Bids/.DS_Store'), withPath('~$a.docx', 'Old Bids/~$a.docx'), withPath('notes.exe', 'Old Bids/notes.exe')]);
assert.deepEqual(mixed.ok.map((e) => e.path), ['Old Bids/scan0017.pdf']);
assert.equal(mixed.junk, 2);
assert.equal(mixed.skipped.length, 1);
const many = splitDropped(Array.from({ length: MAX_DROPPED + 20 }, (_, i) => ({ name: `f${i}.pdf` })));
assert.equal(many.ok.length, MAX_DROPPED);
assert.equal(many.over, 20);
// reading a dragged folder tree through the entries API (fake entries)
const fileEntry = (name) => ({ isFile: true, isDirectory: false, name, file: (ok) => ok({ name }) });
const dirEntry = (name, kids) => { let given = false; return { isFile: false, isDirectory: true, name, createReader: () => ({ readEntries: (ok) => { if (given) ok([]); else { given = true; ok(kids); } } }) }; };
const tree = dirEntry('Price Lists', [fileEntry('a.xlsx'), fileEntry('.DS_Store'), dirEntry('2026', [fileEntry('b.csv')]), dirEntry('.git', [fileEntry('x.pdf')])]);
const dt = { items: [{ kind: 'file', webkitGetAsEntry: () => tree }, { kind: 'file', webkitGetAsEntry: () => fileEntry('lone.pdf') }], files: [] };
assert.deepEqual((await readDropped(dt)).map((e) => e.path), ['Price Lists/a.xlsx', 'Price Lists/2026/b.csv', 'lone.pdf']);
assert.deepEqual((await readDropped({ items: [], files: [{ name: 'p.pdf' }] })).map((e) => e.path), ['p.pdf']);
const wide = dirEntry('Big', Array.from({ length: 500 }, (_, i) => fileEntry(`f${i}.pdf`)));
assert((await readDropped({ items: [{ kind: 'file', webkitGetAsEntry: () => wide }] }, 300)).length <= 501);
console.log('library drop ok');

// retest 9: the done banner leads with what actually happened, never "Added 0 new items, updated 0 items."
{
  assert.deepEqual(doneWords({ added: 0, updated: 0, labor: 4 }), { head: 'Added 4 labor rates.', detail: '' });
  assert.deepEqual(doneWords({ added: 0, updated: 0, unchanged: 12 }), { head: 'Nothing changed.', detail: 'Same as your Library: 12 items' });
  assert.deepEqual(doneWords({ added: 3, updated: 0, unchanged: 1 }), { head: 'Added 3 new items.', detail: 'Same as your Library: 1 item' });
  assert.deepEqual(doneWords({ added: 0, updated: 2, labor: 1 }), { head: 'Updated 2 items.', detail: '1 labor rate' });
  assert.deepEqual(doneWords({ added: 1, updated: 2 }, 3), { head: 'Added 1 new item, updated 2 items.', detail: '3 rows waiting for a look' });
  assert.deepEqual(doneWords({ settings: ['markup_pct'] }), { head: 'Company defaults updated', detail: '' });
  assert.deepEqual(doneWords({}), { head: 'Nothing was added.', detail: '' });
  for (const w of [doneWords({ labor: 4 }), doneWords({ unchanged: 5 })]) assert.doesNotMatch(w.head + w.detail, /Added 0|updated 0|It is in your Library now/);
  const ui = readFileSync(new URL('../frontend/src/components/library/LibraryDrop.jsx', import.meta.url), 'utf8');
  assert.match(ui, /const words = doneWords\(done, held\)/, 'the done banner says doneWords');
  assert.doesNotMatch(ui, /It is in your Library now/);
  console.log('library drop: the done banner leads with what happened');
}

// a unit change on a matched item: the review's "Update from" names the saved unit, so a price per LB is never read
// as the same thing as a price per SF (tester 2026-12-16)
{
  const { beforePrice } = await import('../frontend/src/lib/libraryDrop.js');
  const money = (v) => `$${Number(v).toFixed(2)}`;
  assert.equal(beforePrice({ unit: 'sf', before: { unit_cost: 1.1, unit: 'lb' } }, money), '$1.10/lb');
  assert.equal(beforePrice({ unit: 'sf', before: { unit_cost: 1.1, unit: 'sf' } }, money), '$1.10');
  assert.equal(beforePrice({ unit: 'sf', before: { unit_cost: 1.1 } }, money), '$1.10');
  const ui = readFileSync(new URL('../frontend/src/components/library/LibraryDrop.jsx', import.meta.url), 'utf8');
  assert.match(ui, /price: beforePrice\(r, money\)/, 'the state cell names the saved unit');
  console.log('library drop: an update across units names the saved unit');
}
