// Price source and age (docs/library-import/design.md §2): the label, the date, and when a price is Old.
import assert from 'node:assert/strict';
import { priceAge, shortDay } from '../frontend/src/lib/priceAge.js';

const today = '2026-12-10';
assert.equal(shortDay('2026-11-09', today), 'Nov 9');
assert.equal(shortDay('2025-11-09T10:00:00Z', today), 'Nov 9, 2025');
assert.equal(shortDay('', today), '');

// a quote: label and the document's date, not the import date
let r = priceAge({ source: { kind: 'quote', label: 'Northfork Lumber quote', as_of: '2026-11-09' }, price_updated_at: '2026-12-01T00:00:00Z' }, today);
assert.equal(r.label, 'Northfork Lumber quote, Nov 9');
assert.equal(r.asOf, '2026-11-09');
assert.equal(r.old, false);

// no source: "Set Mar 3" from price_updated_at; old when past the limit
r = priceAge({ price_updated_at: '2026-03-03T08:00:00Z' }, today);
assert.equal(r.label, 'Set Mar 3');
assert.equal(r.old, true);
assert.equal(r.why, 'stale');

// the 180-day limit is inclusive of the limit day and the company can change it
assert.equal(priceAge({ source: { label: 'A', as_of: '2026-06-13' } }, today).old, false);   // exactly 180 days
assert.equal(priceAge({ source: { label: 'A', as_of: '2026-06-12' } }, today).old, true);
assert.equal(priceAge({ source: { label: 'A', as_of: '2026-06-12' } }, today, 365).old, false);

// a quote past its valid-through date is old however new it is
r = priceAge({ source: { label: 'Ridgeline Supply quote', as_of: '2026-12-01', valid_until: '2026-12-09' } }, today);
assert.equal(r.old, true);
assert.equal(r.why, 'expired');
assert.equal(priceAge({ source: { label: 'Q', as_of: '2026-12-01', valid_until: '2026-12-10' } }, today).old, false);

// a label with no date, and nothing at all
assert.equal(priceAge({ source: { label: 'Typed on Mill Street' } }, today).label, 'Typed on Mill Street');
r = priceAge({}, today);
assert.equal(r.label, 'Not dated');
assert.equal(r.old, false);
assert.equal(priceAge(null, new Date(Date.UTC(2026, 11, 10))).old, false);
console.log('price age ok');
