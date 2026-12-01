import assert from 'node:assert/strict';
import { buildLineIndex } from '../frontend/src/lib/linetrace/lineTrace.js';
import { traceLineProposal } from '../frontend/src/lib/reading/linearCandidates.mjs';

// A short heavy tick overlays the longer line under the same click. The
// matching-stroke reader retries the underlying line after the tick stops.
const index = buildLineIndex([0, 50, 100, 50, 40, 50, 45, 50], Uint8Array.from([32, 64]));
const point = [42, 50], options = { ppf: 10, exemplar: true };
const off = traceLineProposal(index, point, { ...options, mode: 'off' });
const shadow = traceLineProposal(index, point, { ...options, mode: 'shadow' });
const on = traceLineProposal(index, point, { ...options, mode: 'on' });
const primary = value => Object.fromEntries(Object.entries(value)
  .filter(([k]) => !['reading', 'reading_proposal'].includes(k)));
assert.deepEqual(primary(shadow), off);
assert.deepEqual(primary(on), off);
assert.equal(shadow.reading_proposal, undefined);
assert.equal(on.reading_proposal.length_px, 100);
assert.equal(on.reading_proposal.proposal, true);

// A long annotation stroke must not re-enter through exemplar preparation.
const excluded = buildLineIndex([0, 50, 300, 50, 20, 50, 60, 50],
  Uint8Array.from([32, 32]), Uint8Array.from([2, 0]));
const before = { segs: [...excluded.segs], meta: [...excluded.meta] };
const read = traceLineProposal(excluded, [40, 50], { ...options, mode: 'on' });
assert.equal(read.reading_proposal.length_px, 40);
assert.deepEqual({ segs: [...excluded.segs], meta: [...excluded.meta] }, before);

// The native seed uses the same screen-distance rule as the primary reader.
const near = buildLineIndex([0, 50, 100, 50], Uint8Array.from([32]));
assert.ok(traceLineProposal(near, [30, 59], { mode: 'on', zoom: 1 }).reading_proposal);
assert.equal(traceLineProposal(near, [30, 59], { mode: 'on', zoom: 2 }).reading.status, 'no_seed');
const empty = buildLineIndex([20, 50, 20, 50], Uint8Array.from([32]));
const zero = traceLineProposal(empty, [20, 50], { mode: 'on', exemplar: true });
assert.equal(zero.reading_proposal, undefined);
assert.equal(zero.reading.reason, 'empty_trace');
console.log('line proposals: explicit exemplar retry, exclusion, immutable primary and shadow, scaled seed reach PASS');

// End picks trim only the separate proposal. A bad pick cannot silently
// become a shorter or unrelated proposal; the primary receipt stays exact.
const bounded = buildLineIndex([0,50,100,50,100,50,100,100], Uint8Array.from([32,32]));
const boundedOptions = {ppf:10,exemplar:true,until:[[80,50]],mode:'on'};
const boundedRead = traceLineProposal(bounded,[40,50],boundedOptions);
assert.equal(boundedRead.reading_proposal.length_px,80);
assert.equal(boundedRead.reading_proposal.guided,true);
const bothEnds = traceLineProposal(bounded,[40,50],{...boundedOptions,through:[[30,50],[60,50]],until:[[20,50],[80,50]]});
assert.equal(bothEnds.reading_proposal.length_px,60);
assert.equal(bothEnds.reading_proposal.stops.backward.reason,'until');
assert.equal(bothEnds.reading_proposal.stops.forward.reason,'until');
assert.deepEqual(primary(bothEnds),primary(boundedRead));
assert.equal(boundedRead.reading_proposal.stops.forward.reason,'until');
assert.deepEqual(primary(boundedRead),traceLineProposal(bounded,[40,50],{mode:'off',ppf:10}));
const shadowBounded = traceLineProposal(bounded,[40,50],{...boundedOptions,mode:'shadow'});
assert.equal(shadowBounded.reading_proposal,undefined);
assert.deepEqual(primary(shadowBounded),primary(boundedRead));
const miss = traceLineProposal(bounded,[40,50],{...boundedOptions,until:[[80,200]]});
assert.equal(miss.reading.reason,'until_off_line');
assert.equal(miss.reading.pick_index,0);
assert.equal(miss.reading_proposal,undefined);
const disconnected = buildLineIndex([0,50,100,50,200,50,300,50],Uint8Array.from([32,32]));
const joinMiss = traceLineProposal(disconnected,[40,50],{mode:'on',through:[[250,50]]});
assert.equal(joinMiss.reading.reason,'through_unjoined');
assert.equal(joinMiss.reading_proposal,undefined);
const invalid = traceLineProposal(bounded,[40,50],{...boundedOptions,until:[[NaN,50]]});
assert.equal(invalid.reading.reason,'invalid_picks');
assert.equal(invalid.reading_proposal,undefined);
console.log('guided line picks: bounded proposal, named misses, no disconnected joins, immutable primary/shadow PASS');

// Two nearby faces of the same long straight element: preparation prefers
// the slightly longer face, but the user clicked the already complete one.
const faces = buildLineIndex([0,50,100,50,-1,51,101,51],Uint8Array.from([32,32]));
const faceRead = traceLineProposal(faces,[40,50],{mode:'on',exemplar:true,ppf:10});
assert.equal(faceRead.reading_proposal.engine,'premium_linear');
assert.equal(faceRead.reading_proposal.selection_reason,'preserved_clicked_stroke');
assert.deepEqual(faceRead.reading_proposal.points,faceRead.points);
assert.equal(faceRead.reading_proposal.length_px,faceRead.length_px);
assert.equal(on.reading_proposal.length_px,100); // the heavy-tick recovery still wins
console.log('nearby parallel faces: preserve the complete clicked stroke, retain longer collinear recovery PASS');
