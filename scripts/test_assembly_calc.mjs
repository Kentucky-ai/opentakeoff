// The assembly editor's simple forms and test calculator (redesign v2 §3.4).
import assert from 'node:assert/strict';
import { inputUnitFor, applyForm, draftProblems, formOf, inputsFor, namesIn, testAssembly, testComponent, testInputNames, typedFormula } from '../frontend/src/lib/assemblyCalc.js';

// forms round-trip through the component fields the engine stores
for (const [form, opts] of [['per', { measure: 'area_sf', factor: 1 }], ['per', { measure: 'area_sf', factor: 1.05 }], ['wall', { sides: true, layers: true }],
  ['wall', {}], ['spacing', { param: 'spacing_in' }], ['fixed', {}]]) {
  const c = applyForm(form, opts);
  const back = formOf(c, 'area_sf');
  assert.equal(back.form, form, JSON.stringify(c));
}
assert.equal(formOf(applyForm('per', { measure: 'perimeter_lf', factor: 2 })).factor, 2);
assert.equal(formOf({ basis: 'formula', qty_formula: 'wall_sf * sides * layers / (sheet_width_ft * sheet_length_ft)' }).form, 'custom');
assert.deepEqual(Object.keys(inputsFor('wall', { sides: true })), ['height_ft', 'sides']);
assert.equal(inputsFor('wall').height_ft.unit, 'ft');
assert.deepEqual(namesIn('perimeter_lf * height_ft * ceil(layers)'), ['perimeter_lf', 'height_ft', 'layers']);

// the calculator: waste, coverage, purchase rounding, cost per measured unit
const book = { items: [{ id: 'paint', name: 'Fictional paint', unit: 'gal', unit_cost: 30 }, { id: 'board', name: 'Fictional board', unit: 'sheet', unit_cost: 12 }], equipment: [], crews: [{ id: 'c', hourly_rate: 60 }], productivity: [{ id: 'p', crew_id: 'c', units_per_hour: 120 }] };
const paint = { item: 'Paint', unit: 'gal', basis: 'formula', qty_formula: 'area_sf * coats', coverage: 350, waste_pct: 0.1, cost_item_ref: 'paint' };
const t = testComponent(paint, { area_sf: 1000, coats: 2 }, book);
assert.equal(t.net, 2000); assert.ok(Math.abs(t.qty - 2200) < 1e-9);
assert.equal(t.order, 7, '2,200 SF ÷ 350 SF/gal = 6.29 → 7 gal'); assert.ok(t.rounded); assert.equal(t.extended, 210);
assert.match(testComponent(paint, { area_sf: 1000 }, book).problem, /coats/, 'a missing input is named, never guessed');
const labor = { item: 'Paint labor', unit: 'sf', basis: 'area_sf', productivity_ref: 'p', cost_category: 'labor' };
const all = testAssembly({ measure_kind: 'area', components: [paint, labor] }, { area_sf: 1000, coats: 2 }, book);
assert.equal(all.total, 210 + 500, 'labor 1,000 SF × $60 ÷ 120 SF/hr');
assert.equal(all.perUnit, 0.71);
const sheets = testComponent({ item: 'Board', unit: 'sheet', basis: 'formula', qty_formula: 'wall_sf / 32', cost_item_ref: 'board' }, { wall_sf: 1000 }, book);
assert.equal(sheets.order, 32, 'sheets round up: 31.25 → 32');
assert.deepEqual(draftProblems({ name: '', trade: '', components: [] }), ['Name the assembly.', 'Choose its trade.', 'Add at least one component.']);
assert.deepEqual(draftProblems({ name: 'A', trade: 'paint', components: [{ item: 'x', unit: 'gal', basis: 'formula', qty_formula: '' }] }), ['Component 1 needs its formula.']);
// a typed input's unit from its role: never a plain number for a height (the labor formula failed its dimension
// check and the estimate line got no quantity); unknown roles are asked, never guessed
assert.deepEqual(inputUnitFor('input_1', 'Wall height'), { unit: 'ft', dimension: 'length' });
assert.deepEqual(inputUnitFor('height_ft', ''), { unit: 'ft', dimension: 'length' });
assert.deepEqual(inputUnitFor('depth', 'Slab depth'), { unit: 'ft', dimension: 'length' });
assert.deepEqual(inputUnitFor('input_3', 'Board area'), { unit: 'ft2', dimension: 'area' });
assert.deepEqual(inputUnitFor('spacing_in', 'Stud spacing'), { unit: 'in', dimension: 'length' });
assert.deepEqual(inputUnitFor('coats', 'Number of coats'), { unit: '1', dimension: 'scalar' });
assert.deepEqual(inputUnitFor('factor', 'Waste factor'), { unit: '1', dimension: 'scalar' });
assert.equal(inputUnitFor('input_2', 'Input 2'), null, 'nothing says what it is: ask');
assert.deepEqual(draftProblems({ name: 'A', trade: 'paint', components: [{ item: 'x', unit: 'gal', basis: 'per' }],
  parameter_definitions: { input_2: { label: 'Input 2', unit: '', dimension: '' } } }), ['Choose a unit for Input 2.'], 'an unchosen unit blocks Save');
console.log('assembly calc: ok');

// Sweep-03: the Spacing form asks for a plain number of inches (a length typed in inches is refused by the estimate, so
// every condition that used the old form read "needs quantity"), and one piece per spacing rounds up to whole pieces.
{
  const c = applyForm('spacing', {});
  assert.equal(c.qty_formula, 'perimeter_lf * 12 / spacing');
  assert.equal(c.coverage, 1, 'whole pieces');
  assert.deepEqual(inputsFor('spacing'), { spacing: { label: 'Spacing (inches)', dimension: 'scalar', unit: '1', required: true } });
  assert.equal(formOf(c, 'perimeter_lf').form, 'spacing');
  const studs = testComponent({ item: 'Stud', unit: 'ea', ...c }, { perimeter_lf: 40, spacing: 16 }, { items: [] });
  assert.equal(studs.net, 30, '40 LF at 16 in = 30 pieces'); assert.equal(studs.order, 30);
  assert.equal(testComponent({ item: 'Stud', unit: 'ea', ...c }, { perimeter_lf: 40.8, spacing: 16 }, { items: [] }).order, 31, '30.6 rounds up to 31');
  // an input stated as a length in inches can never price: the draft says so before it is saved
  const probs = draftProblems({ name: 'A', trade: 'framing', components: [{ item: 'x', unit: 'ea', basis: 'per' }],
    parameter_definitions: { spacing_in: { label: 'Spacing', dimension: 'length', unit: 'in' } } });
  assert.match(probs[0], /Spacing is a length \(in\)/);
}
console.log('assembly spacing form: ok');

// drywall trade check 2026-11-21: a recipe's area component retyped as a length formula kept the recipe's "area"
// dimension, and the library refused the save ("quantity formula result has an incompatible dimension")
{
  const recipe = { item: 'Installed drywall board', unit: 'sf', basis: 'formula', qty_formula: 'wall_sf * sides * layers',
    formula_dimension: 'area', formula_unit: 'ft2' };
  const retyped = { ...recipe, unit: 'lf', ...typedFormula('perimeter_lf * 7.5') };
  assert.equal(retyped.qty_formula, 'perimeter_lf * 7.5');
  assert.equal(retyped.formula_dimension, null);
  assert.equal(retyped.formula_unit, null);
  assert.equal(retyped.basis, 'formula');
}
console.log('typed formula drops the recipe dimension: ok');

{
  // drywall trade test (coordinator 3): an area assembly's test asks for the perimeter too, so a component priced per LF
  // of the room's outline (ACT wall angle) can be tried before a project prices it
  const act = { measure_kind: 'area', components: [{ item: 'Tile', basis: 'area_sf' }] };
  assert.deepEqual(testInputNames(act), ['area_sf', 'perimeter_lf']);
  const withAngle = { measure_kind: 'area', components: [{ item: 'Tile', basis: 'area_sf' }, { item: 'Angle', basis: 'perimeter_lf' }] };
  assert.deepEqual(testInputNames(withAngle), ['area_sf', 'perimeter_lf'], 'once, not twice');
  const r = testAssembly(withAngle, { area_sf: 100, perimeter_lf: 40 }, {});
  assert.equal(r.rows[1].net, 40);
  assert.deepEqual(testInputNames({ measure_kind: 'linear', components: [{ basis: 'formula', qty_formula: 'perimeter_lf * height_ft' }] }),
    ['perimeter_lf', 'height_ft'], 'a linear assembly is unchanged');
}
console.log('area assembly test asks for the perimeter: ok');

// R5: "Measured as" Area → Length kept "of the measured area (SF)" components, still said "Complete." and their quantity
// became 0 on a condition. A component that reads a quantity the new measure does not measure is flagged "needs a new
// basis" (Save waits for it, the test names it instead of pricing it); nothing is re-based by a guess; a basis both
// measures carry stays; a blank first line follows the measure.
{
  const { basisMismatch, remeasure } = await import('../frontend/src/lib/assemblyCalc.js');
  const area = { name: 'Fictional carpet', trade: 'flooring', measure_kind: 'area', components: [
    { item: 'Carpet', unit: 'sf', basis: 'area_sf', cost_category: 'material' },
    { item: 'Pad', unit: 'sf', basis: 'formula', qty_formula: 'area_sf * 1.05' },
    { item: 'Base', unit: 'lf', basis: 'perimeter_lf' },
    { item: 'Seam kit', unit: 'ea', basis: 'manual', manual_qty: 2 }] };
  assert.deepEqual(draftProblems(area), [], 'complete as an area');
  const linear = { ...area, ...remeasure(area, 'linear') };
  assert.equal(linear.measure_kind, 'linear');
  assert.deepEqual(linear.components, area.components, 'no basis is guessed: a per-SF factor needs a height to be per-LF');
  assert.deepEqual(linear.components.map((c) => basisMismatch(c, 'linear')), [['area_sf'], ['area_sf'], [], []]);
  const problems = draftProblems(linear);
  assert.equal(problems.length, 2, 'not "Complete."');
  assert.equal(problems[0], 'Component 1 needs a new basis: it reads the measured area (SF), and the assembly is measured as a length (LF).');
  assert.match(problems[1], /^Component 2 needs a new basis/);
  const t = testAssembly(linear, { perimeter_lf: 100, area_sf: 100 }, {});
  assert.deepEqual(t.rows.map((r) => [r.net, r.problem || '']), [[null, 'needs a new basis'], [null, 'needs a new basis'], [100, ''], [2, '']],
    'never a silent quantity: the test names them');
  assert.equal(t.rows.filter((r) => r.problem === 'needs a new basis').length, 2);
  assert.ok(!testInputNames(linear).includes('area_sf'), 'a length does not ask for an area');
  // back to Area: nothing was lost
  assert.deepEqual(draftProblems({ ...linear, ...remeasure(linear, 'area') }), []);
  // count and each are one measure; a count on an area is flagged
  assert.deepEqual(basisMismatch({ basis: 'count' }, 'each'), []);
  assert.deepEqual(basisMismatch({ basis: 'count' }, 'area'), ['count']);
  // the new draft's untouched first line follows the measure
  const fresh = { measure_kind: 'area', components: [{ item: '', unit: 'sf', basis: 'area_sf', cost_category: 'material', role: 'finish', waste_pct: 0 }] };
  assert.deepEqual(remeasure(fresh, 'linear').components[0], { ...fresh.components[0], basis: 'perimeter_lf', unit: 'lf' });
  const src = (await import('node:fs')).readFileSync(new URL('../frontend/src/components/AssemblyLibraryPanel.jsx', import.meta.url), 'utf8');
  assert.match(src, /onChange=\{\(e\) => setDraft\(\(d\) => \(\{ \.\.\.d, \.\.\.remeasure\(d, e\.target\.value\) \}\)\)\}/, 'Measured as goes through remeasure');
  assert.match(src, /basisMismatch\(c, kind\)\.length > 0 && <p className="lib-asm-say" role="note" data-needs-basis="">/, 'each component says it needs a new basis');
}
console.log('a changed measure flags each component that needs a new basis: ok');
