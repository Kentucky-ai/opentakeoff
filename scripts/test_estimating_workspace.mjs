import assert from 'node:assert/strict';
import { estimateRowIssue, filterEstimateRows } from '../frontend/src/lib/estimatingWorkspace.js';
const rows = [
  { id:'known', item:'Coating', finish_tag:'P-1', qty:100, unit_price:0, extended:0, cost_category:'material', package_id:'paint' },
  { id:'qty', item:'Coating', qty:null, unit_price:2, extended:null, package_id:'paint' },
  { id:'price', item:'Labor', qty:100, unit_price:null, extended:null, cost_category:'labor', package_id:'paint' },
  { id:'other', item:'Owner equipment', qty:null, by_owner:true, cost_category:'equipment' },
  { id:'unresolved', item:'Unassigned supply', responsibility_pending:true },
];
const before = structuredClone(rows);
assert.equal(estimateRowIssue(rows[0]), '', 'explicit zero rates remain valid');
assert.equal(estimateRowIssue(rows[1]), 'Needs quantity');
assert.equal(estimateRowIssue({ ...rows[0], matched_by:'stub' }), 'Placeholder price');
assert.equal(estimateRowIssue({ ...rows[0], formula_issue:'missing input' }), 'Review formula');
assert.equal(estimateRowIssue({ ...rows[0], rate_issue:'missing link' }), 'Review rate');
assert.deepEqual(filterEstimateRows(rows, { issuesOnly:true }).map(r=>r.id), ['qty','price','unresolved']);
assert.deepEqual(filterEstimateRows(rows, { query:'p-1', packageId:'paint' }).map(r=>r.id), ['known']);
assert.deepEqual(filterEstimateRows(rows, { category:'labor', issuesOnly:true }).map(r=>r.id), ['price']);
assert.equal(filterEstimateRows(rows, { query:'no match' }).length, 0);
assert.deepEqual(rows, before, 'UI filters never alter quantities, costs or source rows');
console.log('Estimate workbench: missing inputs, explicit zero prices, responsibility and immutable filters passed.');
