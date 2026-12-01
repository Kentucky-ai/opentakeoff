import assert from 'node:assert/strict';
import {clusterSweepQuestions} from '../frontend/src/lib/sweepQuestions.mjs';
const rows=[{at:[0,0],score:.7,reason:'weak'},{at:[2,1],score:.9,reason:'strong',hold:'bounds'},{at:[30,0],score:.8,reason:'other',readings:2}];
const before=JSON.stringify(rows),result=clusterSweepQuestions(rows,[[0,0],[20,20]]);
assert.equal(result.length,2);assert.equal(result[0].reason,'strong');assert.equal(result[0].readings,2);assert.equal(result[0].hold,'bounds');assert.equal(result[1].readings,2);assert.equal(JSON.stringify(rows),before);
console.log('Review questions group alternatives, preserve strongest evidence and holds, and do not mutate input.');
