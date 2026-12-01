import assert from 'node:assert/strict';
import { csvEsc } from '../frontend/src/lib/csv.js';
import { quickCsv, quickRows } from '../frontend/src/lib/quickTakeoff.js';
import { diffTakeoffs, diffToCsv } from '../frontend/src/lib/revisions.js';
for (const value of ['=1+1', '+1', '-1', '@SUM(A1)', '\t=1', '\r=1', '\n=1']) {
  const cell = csvEsc(value);
  assert.ok(cell.startsWith("'") || cell.startsWith(`"'`), value);
}
assert.equal(csvEsc(-12.5), '-12.5');
assert.equal(csvEsc(null), '');
assert.equal(csvEsc('a,"b"'), '"a,""b"""');
const label = '=HYPERLINK("https://example.com")';
const conditions = [{ id: 'c', finish_tag: label }];
const shapes = [{ id: 's', condition_id: 'c', sheet_id: '=1+1', measure_role: 'floor_area', computed: { area_sf: 100 } }];
const quick = quickCsv(quickRows(conditions, shapes));
assert.ok(quick.includes("'=HYPERLINK"));
assert.ok(quick.includes("'=1+1"));
const diff = diffTakeoffs({ conditions, shapes: [] }, { conditions, shapes });
assert.ok(diffToCsv(diff).includes("'=HYPERLINK"));
console.log('CSV formula guards: all green');
