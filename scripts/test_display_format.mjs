import assert from 'node:assert/strict';
import { formatMoney, formatUnitMoney } from '../frontend/src/lib/displayFormat.js';
import { measureVal, measureInput, volumeVal, volumeUnit, volumeInputToCy } from '../frontend/src/lib/units.js';
assert.equal(formatMoney(1200, 'USD'), '$1,200.00');
assert.equal(formatMoney(null, 'EUR'), '—');
assert.equal(formatMoney(Infinity), '—');
assert.match(formatMoney(12.34, 'GBP'), /£12.34/);
// negatives print in the accounting/standard form with a real minus: "−$41.50", never "$-41.50" (2026-10-31)
assert.equal(formatMoney(-41.5), '\u2212$41.50');
assert.equal(formatMoney(-1234.5, 'USD'), '\u2212$1,234.50');
assert.equal(formatUnitMoney(-0.125, 'USD', 3), '\u2212$0.125');
assert.match(formatMoney(-12.34, 'GBP'), /^\u2212£12.34$/);
assert.ok(!formatMoney(-5).includes('$-') && !formatMoney(-5).includes('-'));
assert.equal(volumeUnit('metric'), 'm³');
assert.equal(volumeVal(1, 'metric'), 0.764554857984);
assert.equal(volumeInputToCy(volumeVal(2, 'metric'), 'metric'), 2);
for (const field of ['area_sf', 'wall_sf', 'perimeter_lf', 'joint_lf', 'volume_cy']) {
  const metric = measureVal(100, field, 'metric');
  assert.ok(Math.abs(measureInput(metric, field, 'metric') - 100) < 1e-10);
  assert.equal(measureVal(100, field, 'imperial'), 100);
}
console.log('currency and metric display: round trip quantities, volume and unchanged USD formatting passed');
const { buildupRowQty, unitConv } = await import('../frontend/src/lib/totals.js');
const { normUnit } = await import('../frontend/src/lib/buildup.js');
assert.equal(normUnit('cubic yards'), 'cy');
assert.equal(normUnit('m³'), 'm3');
assert.equal(buildupRowQty({ basis: 'volume_cy', unit: 'cubic feet' }, { cy: 1 }).qty, 27);
assert.equal(buildupRowQty({ basis: 'volume_cy', unit: 'cubic feet', coverage: .25 }, { cy: 1 }).qty, 4);
assert.equal(buildupRowQty({ basis: 'formula', unit: 'sf', qty_formula: 'area_sf * 2' }, { sf: 10 }).qty, null);
assert.ok(Math.abs(10 / unitConv('perimeter_lf', 'meter', true) - 3.048) < 1e-10);
console.log('generic quote units: volume and metric bases converted once; formulas never guessed as area in browser previews');

assert.equal(unitConv("area_sf", "m²"), 0); // existing flooring only converts after opt-in
assert.equal(measureVal(10, "count", "metric"), 10);
assert.equal(measureInput(10, "count", "metric"), 10);

// a 20 % markup is saved as the exact 16.666667 % margin; tables print it as people read it (trade check 2026-11-21)
{
  const { formatRate } = await import('../frontend/src/lib/displayFormat.js');
  assert.equal(formatRate(16.666667), '16.67');
  assert.equal(formatRate(20), '20');
  assert.equal(formatRate('6.5'), '6.5');
  assert.equal(formatRate(null), '');
  console.log('rates print to 2 decimals');
}

{
  const { fileSizeLabel } = await import('../frontend/src/lib/displayFormat.js');
  assert.equal(fileSizeLabel(0), '0 KB', 'a 0-byte file says 0 KB, not "1 KB"');
  assert.equal(fileSizeLabel(30), '< 1 KB');
  assert.equal(fileSizeLabel(40000), '39 KB');
  assert.equal(fileSizeLabel(1170872), '1.1 MB');
  console.log('file sizes: empty says 0 KB');
}
