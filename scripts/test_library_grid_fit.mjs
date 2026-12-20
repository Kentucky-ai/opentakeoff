// Retest 6: the Library items grid was 984 px wide in an 828 px pane (Price source cut, Used in off-screen). The grid
// fits its pane first (the name column gives back to its data-min, then the wrapping Price source column to its
// data-give) and only what is left scrolls; other grids keep scrolling by what their columns grew.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { settleWidths } from '../frontend/src/lib/fitColumns.js';

// the Library grid at an 828 px pane (Supplier hidden under 980): check, code, name (flex), unit, material, labor, waste,
// supplier, price source, used in
const cols = [
  { base: 40 }, { base: 90, fit: true, give: 84 }, { base: 0, min: 80, paneMin: 140, room: 158 }, { base: 50, fit: true }, { base: 82, fit: true },
  { base: 82, fit: true }, { base: 74, fit: true }, { base: 150, hidden: true, give: 100 }, { base: 168, give: 100 }, { base: 84, fit: true },
].map((c) => ({ hidden: false, fit: false, min: null, room: 0, give: null, ...c }));
const grow = [0, 77, 0, 6, 18, 8, 0, 0, 0, 0];      // seen at 1100 px: long codes, "$12.345", placeholders      // "$63.22 from hours" in Labor, a long price in Material, a long code

// before: the name column kept its 158 px and the grid scrolled 984 px wide
const old = settleWidths(cols, grow);
assert.ok(old.min > 828, 'without a pane the grid grows by what the columns grew');

const fit = settleWidths(cols, grow, { avail: 828 });
const sum = fit.widths.reduce((s, w, i) => s + (cols[i].hidden || cols[i].min != null ? 0 : w ?? cols[i].base), 0) + 140;
assert.ok(sum <= 828, `the grid fits its 828 px pane with the name at its pane minimum (${sum})`);
assert.ok(fit.min <= 828);
assert.equal(fit.widths[4], 82 + 19, 'grown number columns keep what their words need');
assert.ok(fit.widths[8] >= 100 && fit.widths[8] < 168, 'Price source wraps narrower, never under its data-give');
assert.ok(fit.widths[1] == null || fit.widths[1] >= 84, 'the code column gives last, never under its data-give');
assert.equal(fit.widths[9], null, 'Used in keeps its width');
assert.equal(fit.widths[7], null, 'a hidden column is left as it is');

// nothing to give back: a wide pane changes nothing, a tiny one scrolls with every column at its floor
assert.deepEqual(settleWidths(cols, grow.map(() => 0), { avail: 1200 }), { widths: cols.map(() => null), min: 0 });
const tiny = settleWidths(cols, grow, { avail: 500 });
assert.equal(tiny.widths[8], 100); assert.equal(tiny.widths[1], 84);
assert.ok(tiny.min > 500, 'what cannot fit scrolls sideways');

const items = readFileSync(new URL('../frontend/src/components/library/ItemsSection.jsx', import.meta.url), 'utf8');
assert.match(items, /className="set-table lib-grid" data-fixed="" data-fit-pane=""/);
assert.match(items, /<col className="lib-col-updated" style=\{\{ width: 168 \}\} data-give="100" \/>/);
assert.match(items, /<col data-min="80" data-pane-min="140" \/>/, 'the name keeps a readable width before anything gives');
assert.match(items, /new ResizeObserver/, 'sized again when the pane changes width');
console.log('library grid fit: ok');
