// The canvas saves from an effect that re-runs when its dependencies change. Anything buildPayload() writes that is not a
// dependency is saved only when something ELSE changes afterwards: a sheet named with "Name it" and nothing else was
// never written, and was gone on reload (sweep-04). Every piece of state the payload carries must be in that list.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const src = readFileSync(new URL('../frontend/src/pages/TakeoffCanvas.jsx', import.meta.url), 'utf8');
const start = src.indexOf('const buildPayload = (');
const effect = src.indexOf('saveDataRef.current = payload;', start);
assert(start > 0 && effect > start, 'buildPayload and the autosave effect are where this test looks');
const deps = /\}, \[([^\]]*saveTick[^\]]*)\]\);/.exec(src.slice(effect, effect + 6000));
assert(deps, 'the autosave effect ends with its dependency list');
const list = new Set(deps[1].split(',').map((x) => x.trim()));
for (const name of ['units', 'scales', 'sheetCalibrations', 'fillAids', 'shapeLabels', 'shapes', 'markups', 'approvals', 'palette',
  'sheetGroup', 'lastGroup', 'openTabs', 'sheetLevels', 'sheetNames', 'stitches', 'layerOverrides', 'splitView', 'conditions']) {
  assert(list.has(name), `${name} is saved in the payload but is not a dependency of the autosave effect`);
}
console.log('Canvas autosave dependencies: passed');
