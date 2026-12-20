import assert from 'node:assert/strict';
import { evidenceBox, evidenceFocus, evidenceWalk, scheduleCitations, turnCitations, citedText, sameCitationRow } from '../frontend/src/lib/planEvidence.js';
import { applyEvent, fromStored, turnLinks, newTurn } from '../frontend/src/lib/assistantTurns.js';

const table = { sheet: 'plans.pdf#2', region: [.1, .1, .8, .7], parts: [{ sheet: 'plans.pdf#3', region: [.2, .2, .9, .8] }] };
const row = { key: 'RA-1', sheet: 'plans.pdf#3', cells: {
  MARK: { text: 'RA-1', bbox: [.2, .3, .3, .35] },
  QTY: { text: '2', bbox: [.7, .3, .8, .35] },
  NOTE: { text: 'Source elsewhere', sheet: 'plans.pdf#2', bbox: [.1, .5, .4, .6] },
} };
const targets = scheduleCitations(table, row);
assert.deepEqual(targets.map(c => [c.sheet, c.bbox]), [
  ['plans.pdf#3', [.2, .3, .8, .35]], ['plans.pdf#2', [.1, .5, .4, .6]],
]);
const focused = evidenceFocus(targets, 'Row RA-1', 'Schedule');
assert.equal(focused.spots[0].sheet_id, 'plans.pdf#3');
assert.deepEqual(focused.spots[0].hl, [[.2, .3, .8, .35]]);
assert(focused.spots[0].box[1] < .3 && focused.spots[0].box[3] > .35);
assert.deepEqual(evidenceFocus(scheduleCitations(table)).spots.map(s => s.sheet_id), ['plans.pdf#2', 'plans.pdf#3']);
assert.equal(evidenceFocus([...scheduleCitations(table), ...scheduleCitations(table)]).spots.length, 2);
assert.equal(scheduleCitations(table, row, 'QTY')[0].sheet, 'plans.pdf#3');
assert.equal(evidenceFocus([{ sheet: 'plans.pdf', bbox: [20, 30, 40, 50] }]), null);
for (const box of [[0, 0, 0, 1], [0, 0, NaN, 1], [-1, 0, 1, 1], [0, 0, 1, Infinity]]) assert.equal(evidenceBox(box), null);
const cite = { project_id: 'p', sheet_id: 'plans.pdf#3', bbox_norm: [.2, .3, .8, .35], row_key: 'RA-1', column: 'QTY', text: '2' };
let turn = applyEvent(newTurn(), { kind: 'tool', tool: 'query_table' });
turn = applyEvent(turn, { kind: 'done_tool', tool: 'query_table', ok: true, link: { kind: 'citations', citations: [cite, cite] } });
assert.deepEqual(turnCitations(turn), [cite]);
assert.deepEqual(turnCitations(fromStored(turn)), [cite]);
assert.deepEqual(turnLinks(turn), []);
const text = 'RA-1 has 2 units; RA-10 has 2. ra-1 is cited.';
const linked = citedText(text, [cite]);
assert.equal(linked.map(s => s.text).join(''), text);
assert.deepEqual(linked.filter(s => s.cite).map(s => s.text), ['RA-1', 'ra-1']);
assert.equal(citedText('There are 2 units.', [cite]).filter(s => s.cite).length, 0);
console.log('Plan evidence: continuation sheets, exact source boxes, retained citations and identity links passed');

const versionA = { ...cite, source_sha256: 'a'.repeat(64), row_evidence_id: 'row_'+'c'.repeat(64) };
const versionB = { ...versionA, source_sha256: 'b'.repeat(64) };
assert.equal(sameCitationRow(versionA, versionB), false);
assert.equal(sameCitationRow(versionA, { ...versionA, row_evidence_id: 'row_'+'d'.repeat(64) }), false);
assert.equal(sameCitationRow(versionA, { ...versionA, column: 'MARK' }), true);
const versions = {...turn, steps: [{link: {kind:'citations', citations:[versionA,versionB,versionA]}}]};
assert.deepEqual(turnCitations(versions), [versionA,versionB]);
assert.deepEqual(turnCitations(fromStored(versions)), [versionA,versionB]);
console.log('Source-version citation deduplication and row grouping passed');

// Live 2026-10-21: every schedule and assistant source opened alone ("evidence 1/1"), so ◀ ▶ did nothing.
const tables = [
  { title: 'DOOR SCHEDULE', citations: [{ sheet: 'plans.pdf#29', bbox: [.1, .1, .5, .4] }] },
  { title: 'NO SOURCE', citations: [{ sheet: 'plans.pdf#30', bbox: [20, 30, 40, 50] }] },
  { title: 'ROOM FINISH SCHEDULE', citations: [{ sheet: 'plans.pdf#27', bbox: [.2, .2, .6, .5] }] },
];
const walk = evidenceWalk(tables, 2, 'Schedule');
assert.equal(walk.spots.length, 2);
assert.equal(walk.i, 1);
assert.equal(walk.title, 'ROOM FINISH SCHEDULE');
assert.deepEqual(walk.spots.map(s => [s.sheet_id, s.title]), [['plans.pdf#29', 'DOOR SCHEDULE'], ['plans.pdf#27', 'ROOM FINISH SCHEDULE']]);
assert.equal(evidenceWalk([{ title: 'x', citations: [] }]), null);
const { encodeFocus, decodeFocus } = await import('../frontend/src/lib/decisionFocus.js');
assert.deepEqual(decodeFocus(encodeFocus(walk)).spots.map(s => s.title), ['DOOR SCHEDULE', 'ROOM FINISH SCHEDULE']);
console.log('Evidence walk: several sources step in one bar, each with its own title, through a shared link');

// Identical printed values remain separate, even after skipping a row with no box.
const cellWalk = evidenceWalk([0, 1, 2].map(ri => ({
  citations: ri === 1 ? [] : scheduleCitations(table, row, 'MARK'),
  scheduleCell: { table: 3, ri, column: 'MARK', tag: 'RA-1' },
})), 2, 'Schedule');
assert.deepEqual(cellWalk.spots.map(s => s.scheduleCell.ri), [0, 2]);
assert.equal(cellWalk.i, 1);
