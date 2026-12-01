import assert from 'node:assert/strict';
import { inchWords, runSizeWords, tickedTotals, fittingWords, tickedFittings, runBreakdown, systemConditions, systemFamily, systemWords, takenBy, lineElbows } from '../frontend/src/lib/runSizes.js';

// sizes read the way the drawing writes them
assert.equal(inchWords(0.75), '3/4');
assert.equal(inchWords(1.5), '1-1/2');
assert.equal(inchWords(2), '2');
assert.equal(inchWords(2.3), '2.3');
assert.equal(runSizeWords('pipe:0.75'), '3/4"');
assert.equal(runSizeWords('conduit:1.25'), '1-1/4"');
assert.equal(runSizeWords('rect:24x12'), '24x12');
assert.equal(runSizeWords('round:16'), '16" round');
assert.equal(runSizeWords('unsized'), 'unsized');
// totals over the ticked runs only, largest first
assert.deepEqual(tickedTotals([{ on: true, lf_by_size: { 'pipe:0.75': 50 } }, { on: false, lf_by_size: { 'pipe:0.75': 20 } },
                                { on: true, lf_by_size: { 'pipe:1': 10, 'pipe:0.75': 5 } }]), [['pipe:0.75', 55], ['pipe:1', 10]]);
// fittings counted the way an estimator says them, over the ticked runs
assert.equal(fittingWords({ elbows: 2, tees: 1 }), '2 elbows · 1 tee');
assert.equal(fittingWords({ elbows: 1, tees: 0 }), '1 elbow');
assert.equal(fittingWords({ elbows: 0, tees: 0 }), '');
assert.equal(fittingWords(undefined), '');
assert.deepEqual(tickedFittings([{ on: true, fittings: { tees: 1, elbows: 2 } }, { on: false, fittings: { tees: 5, elbows: 5 } }, { on: true }]),
                 { tees: 1, elbows: 2 });
// a condition's traced runs by system and size, hand-drawn ones counted apart
const shp = (cond, lf, origin) => ({ condition_id: cond, measure_role: 'linear', computed: { perimeter_lf: lf }, origin });
const bd = runBreakdown([shp('c1', 50, { system: 'CW', size: 'pipe:0.75', fittings: { elbows: 1, tees: 0 } }),
                         shp('c1', 20, { system: 'CW', size: 'pipe:1' }), shp('c1', 10, { system: 'CW', size: 'pipe:0.75' }),
                         shp('c1', 99, { method: 'manual' }), shp('c2', 5, { system: 'HW', size: 'pipe:0.5' })], 'c1');
assert.deepEqual(bd.rows.map((r) => [r.system, r.size, r.lf, r.runs]), [['CW', 'pipe:0.75', 60, 2], ['CW', 'pipe:1', 20, 1]]);
assert.deepEqual(bd.fittings, { tees: 0, elbows: 1 });
assert.equal(bd.other, 99);                                   // the hand-drawn line, so the rows add up
assert.equal(runBreakdown([shp('c1', 9, { method: 'manual' })], 'c1'), null);
// accept by system: each system to the condition naming it, the rest to the active one
const conds = [{ id: 'a', finish_tag: 'CW-1' }, { id: 'b', finish_tag: 'HW 3/4' }, { id: 'c', finish_tag: 'SAN' }, { id: 'd', finish_tag: 'PIPE' }];
assert.deepEqual(systemConditions([{ on: true, system: 'CW' }, { on: true, system: 'HW' }, { on: false, system: 'SAN' },
                                   { on: true, system: 'G' }, { on: true, system: null }], conds, 'd'),
                 { CW: 'a', HW: 'b', G: null, '': 'd' });
// one sanitary system read SS off a tag and SSWR off a layer: one family, named for the word with the most LF
assert.equal(systemFamily('sswr'), 'SAN'); assert.equal(systemFamily('DCW'), 'CW'); assert.equal(systemFamily('V'), 'V');
const san = [{ on: true, system: 'SS', total_lf: 8.5 }, { on: true, system: 'SS', total_lf: 7.3 }, { on: true, system: 'SSWR', total_lf: 5.5 }];
assert.deepEqual(systemConditions(san, [], 'd'), { SAN: null });
assert.deepEqual(systemWords(san), { SAN: 'SS' });
assert.deepEqual(systemWords([{ on: true, system: 'SS', total_lf: 2 }, { on: true, system: 'SSWR', total_lf: 30, system_source: 'layer name' }]), { SAN: 'SS' });
assert.deepEqual(systemConditions(san, [{ id: 's', finish_tag: 'SAN-4' }, { id: 'd', finish_tag: 'PIPE' }], 'd'), { SAN: 's' });
// a run already committed on this sheet is taken by that condition; another sheet's shape or a crossing line is not
const run = { runs: [{ points_norm: [[0.1, 0.1], [0.5, 0.1], [0.5, 0.3]] }] };
const drawn = { sheet_id: 'P1', measure_role: 'linear', condition_id: 'c1', verts_norm: [[0.1, 0.1005], [0.5, 0.1], [0.5, 0.3]] };
assert.equal(takenBy(run, [drawn], 'P1'), 'c1');
assert.equal(takenBy(run, [drawn], 'P2'), null);
assert.equal(takenBy(run, [{ ...drawn, verts_norm: [[0.3, 0.0], [0.3, 0.5]] }], 'P1'), null);
assert.equal(takenBy(run, [{ ...drawn, verts_norm: [[0.1, 0.1], [0.5, 0.1]] }], 'P1'), null);   // half of it: not taken
// a hand-drawn line's elbows: corners turning past 30 degrees, a slight kink is none
assert.equal(lineElbows([[0, 0], [0.5, 0], [0.5, 0.5], [1, 0.5]]), 2);
assert.equal(lineElbows([[0, 0], [0.5, 0], [1, 0.05]]), 0);
assert.equal(lineElbows([[0, 0], [1, 0]]), 0);
console.log('run sizes: drawing words, ticked totals, fittings, runs by size and accept by system passed');
